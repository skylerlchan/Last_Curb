"""
Image comparison module using SSIM (Structural Similarity Index).
Provides secondary verification for parking spot occupancy beyond YOLO.
"""

import cv2
import numpy as np
from typing import Tuple, Optional
from skimage.metrics import structural_similarity as ssim
import logging

import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ImageComparator:
    """
    Compares images using SSIM to detect changes in parking spots.
    More robust than pixel difference - handles lighting changes well.
    """

    def __init__(self, padding: int = None, threshold: float = None):
        """
        Initialize image comparator.

        Args:
            padding: Pixels to pad around spot region
            threshold: SSIM threshold for determining similarity (0-1)
        """
        self.padding = padding or config.SPOT_CROP_PADDING
        self.threshold = threshold or config.SSIM_CHANGE_THRESHOLD

    def crop_spot_region(self, image: np.ndarray, center_x: float, center_y: float,
                        width: float, height: float) -> np.ndarray:
        """
        Crop the spot region from a full frame.

        Args:
            image: Full camera frame
            center_x: Spot center X coordinate
            center_y: Spot center Y coordinate
            width: Expected spot width
            height: Expected spot height

        Returns:
            Cropped region as numpy array
        """
        # Calculate crop bounds with padding
        x1 = max(0, int(center_x - width/2 - self.padding))
        y1 = max(0, int(center_y - height/2 - self.padding))
        x2 = min(image.shape[1], int(center_x + width/2 + self.padding))
        y2 = min(image.shape[0], int(center_y + height/2 + self.padding))

        # Crop
        crop = image[y1:y2, x1:x2]

        return crop

    def compare_crops(self, crop1: np.ndarray, crop2: np.ndarray) -> float:
        """
        Compare two image crops using SSIM.

        Args:
            crop1: First image crop
            crop2: Second image crop (reference)

        Returns:
            SSIM score (0-1). Higher = more similar.
        """
        # Ensure both images are same size
        if crop1.shape != crop2.shape:
            # Resize crop1 to match crop2
            crop1 = cv2.resize(crop1, (crop2.shape[1], crop2.shape[0]))

        # Convert to grayscale for SSIM
        if len(crop1.shape) == 3:
            gray1 = cv2.cvtColor(crop1, cv2.COLOR_BGR2GRAY)
        else:
            gray1 = crop1

        if len(crop2.shape) == 3:
            gray2 = cv2.cvtColor(crop2, cv2.COLOR_BGR2GRAY)
        else:
            gray2 = crop2

        # Compute SSIM
        try:
            score = ssim(gray1, gray2, data_range=255)
        except Exception as e:
            logger.warning(f"SSIM computation failed: {e}")
            # Fallback to pixel difference if SSIM fails
            score = 1.0 - np.mean(np.abs(gray1.astype(float) - gray2.astype(float))) / 255.0

        return float(score)

    def is_similar_to_reference(self, current_crop: np.ndarray,
                               reference_crop: np.ndarray) -> bool:
        """
        Check if current crop is similar to reference (empty) crop.

        Args:
            current_crop: Current spot image
            reference_crop: Reference empty spot image

        Returns:
            True if images are similar (spot likely empty), False otherwise
        """
        score = self.compare_crops(current_crop, reference_crop)
        return score > self.threshold

    def load_reference_frame(self, frame_path: str) -> np.ndarray:
        """
        Load a reference frame from disk.

        Args:
            frame_path: Path to reference frame image

        Returns:
            Loaded image
        """
        image = cv2.imread(frame_path)

        if image is None:
            raise ValueError(f"Could not load reference frame: {frame_path}")

        return image

    def crop_from_path(self, frame_path: str, crop_coords: Tuple[int, int, int, int]) -> np.ndarray:
        """
        Load an image and extract a crop using stored coordinates.

        Args:
            frame_path: Path to frame image
            crop_coords: (x1, y1, x2, y2) crop coordinates

        Returns:
            Cropped image
        """
        image = cv2.imread(frame_path)

        if image is None:
            raise ValueError(f"Could not load image: {frame_path}")

        x1, y1, x2, y2 = crop_coords
        crop = image[y1:y2, x1:x2]

        return crop

    def check_spot_occupancy(self, current_image: np.ndarray, spot: dict,
                            reference_crop: np.ndarray) -> Tuple[bool, float]:
        """
        Check if a spot is occupied by comparing to reference.

        Args:
            current_image: Current full camera frame
            spot: Spot dict with center_x, center_y, avg_bbox_w, avg_bbox_h
            reference_crop: Reference empty spot crop

        Returns:
            Tuple of (is_empty, ssim_score)
        """
        # Crop current spot region
        current_crop = self.crop_spot_region(
            current_image,
            spot['center_x'],
            spot['center_y'],
            spot['avg_bbox_w'],
            spot['avg_bbox_h']
        )

        # Compare to reference
        ssim_score = self.compare_crops(current_crop, reference_crop)

        # Spot is empty if similar to reference
        is_empty = ssim_score > self.threshold

        return is_empty, ssim_score

    def find_reference_frame_for_spot(self, spot_id: int) -> Optional[Tuple[np.ndarray, Tuple]]:
        """
        Load the reference frame crop for a spot from database.

        Args:
            spot_id: Spot identifier

        Returns:
            Tuple of (reference_crop, crop_coords) or None if not found
        """
        import db

        ref_frame = db.get_reference_frame(spot_id)

        if ref_frame is None:
            return None

        # Load the full frame
        image = cv2.imread(ref_frame['frame_path'])

        if image is None:
            logger.warning(f"Reference frame not found: {ref_frame['frame_path']}")
            return None

        # Extract crop coordinates
        crop_coords = (
            ref_frame['crop_x1'],
            ref_frame['crop_y1'],
            ref_frame['crop_x2'],
            ref_frame['crop_y2']
        )

        # Crop the reference region
        x1, y1, x2, y2 = crop_coords
        crop = image[y1:y2, x1:x2]

        return crop, crop_coords

    def create_reference_frame_for_spot(self, spot_id: int, camera_id: str,
                                       lookback_frames: int = 100) -> bool:
        """
        Create a reference "empty" frame for a spot by finding a frame
        where the spot appears to be empty.

        Args:
            spot_id: Spot identifier
            camera_id: Camera identifier
            lookback_frames: How many recent frames to check

        Returns:
            True if reference frame was created, False otherwise
        """
        import db
        from datetime import datetime, timedelta

        # Get spot info
        spot = db.get_spot_by_id(spot_id)
        if spot is None:
            logger.error(f"Spot {spot_id} not found")
            return False

        # Query recent detections for this camera
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(hours=24)  # Look back 24 hours

        detections = db.get_detections_in_timerange(
            camera_id,
            start_time.isoformat(),
            end_time.isoformat()
        )

        if not detections:
            logger.warning(f"No recent detections for camera {camera_id}")
            return False

        # Group detections by timestamp (frame)
        from collections import defaultdict
        frames = defaultdict(list)

        for det in detections:
            frames[det['timestamp']].append(det)

        # Find a frame where the spot region has no detections
        spot_cx, spot_cy = spot['center_x'], spot['center_y']
        spot_w, spot_h = spot['avg_bbox_w'], spot['avg_bbox_h']

        def point_in_spot(det):
            """Check if detection center is near spot center."""
            dist = np.sqrt(
                (det['center_x'] - spot_cx)**2 +
                (det['center_y'] - spot_cy)**2
            )
            return dist < max(spot_w, spot_h) / 2

        # Find empty frames
        for timestamp, frame_dets in sorted(frames.items())[::-1]:  # Recent first
            # Check if any detection overlaps this spot
            overlaps = [det for det in frame_dets if point_in_spot(det)]

            if not overlaps:
                # This frame shows spot as empty
                # Load the frame
                if frame_dets:
                    frame_path = frame_dets[0]['frame_path']
                    image = cv2.imread(frame_path)

                    if image is not None:
                        # Compute crop coordinates
                        x1 = max(0, int(spot_cx - spot_w/2 - self.padding))
                        y1 = max(0, int(spot_cy - spot_h/2 - self.padding))
                        x2 = min(image.shape[1], int(spot_cx + spot_w/2 + self.padding))
                        y2 = min(image.shape[0], int(spot_cy + spot_h/2 + self.padding))

                        # Save reference frame info to database
                        db.insert_reference_frame(
                            spot_id=spot_id,
                            frame_path=frame_path,
                            crop_coords=(x1, y1, x2, y2),
                            captured_at=timestamp
                        )

                        logger.info(f"Created reference frame for spot {spot_id}")
                        return True

        logger.warning(f"Could not find empty frame for spot {spot_id}")
        return False


def test_comparator():
    """Test the image comparator."""
    import db

    db.init_db()

    # Create comparator
    comparator = ImageComparator()

    # Get a spot
    spots = db.get_all_active_spots()

    if not spots:
        print("No active spots found. Run spot discovery first.")
        return

    spot = spots[0]
    print(f"Testing comparator on spot {spot['id']}")

    # Try to find reference frame
    result = comparator.find_reference_frame_for_spot(spot['id'])

    if result is None:
        print("No reference frame found. Creating one...")
        success = comparator.create_reference_frame_for_spot(
            spot['id'],
            spot['camera_id']
        )

        if success:
            result = comparator.find_reference_frame_for_spot(spot['id'])
        else:
            print("Failed to create reference frame")
            return

    ref_crop, crop_coords = result
    print(f"Reference crop shape: {ref_crop.shape}")

    # Fetch current frame
    from camera_selector import fetch_camera_image

    current_image = fetch_camera_image(spot['camera_id'])

    if current_image is None:
        print("Could not fetch current image")
        return

    # Check occupancy
    is_empty, ssim_score = comparator.check_spot_occupancy(
        current_image, spot, ref_crop
    )

    print(f"SSIM score: {ssim_score:.3f}")
    print(f"Spot is {'EMPTY' if is_empty else 'OCCUPIED'}")


if __name__ == "__main__":
    test_comparator()
