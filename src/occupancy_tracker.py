"""
Occupancy tracker with per-spot state machines.
Tracks OPEN, OCCUPIED, and STALE states for each parking spot.
"""

import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple, List
from enum import Enum
import logging

import config
import db
from yolo_detector import YOLODetector
from image_comparator import ImageComparator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SpotState(str, Enum):
    """Enumeration of possible spot states."""
    OPEN = "OPEN"
    OCCUPIED = "OCCUPIED"
    STALE = "STALE"


class OccupancyTracker:
    """
    Tracks occupancy state for all discovered parking spots.
    Maintains a state machine per spot: OPEN <-> OCCUPIED <-> STALE
    """

    def __init__(self, detector: YOLODetector = None,
                 comparator: ImageComparator = None,
                 alert_callback=None):
        """
        Initialize occupancy tracker.

        Args:
            detector: YOLO detector instance
            comparator: Image comparator instance
            alert_callback: Function to call when spot opens (signature: callback(spot_id, timestamp))
        """
        self.detector = detector or YOLODetector()
        self.comparator = comparator or ImageComparator()
        self.alert_callback = alert_callback

        # In-memory state cache (backed by database)
        self.spot_states: Dict[int, SpotState] = {}  # spot_id -> current state
        self.occupied_since: Dict[int, str] = {}  # spot_id -> ISO timestamp when occupation started
        self.empty_streak: Dict[int, int] = {}  # spot_id -> consecutive empty frame count

        # Reference frame cache
        self.reference_crops: Dict[int, np.ndarray] = {}  # spot_id -> reference crop image

        # Statistics
        self.stats = {
            'frames_processed': 0,
            'state_changes': 0,
            'alerts_sent': 0
        }

    def load_spot_states(self):
        """Load current state for all spots from database."""
        logger.info("Loading spot states from database...")

        all_spots = db.get_all_active_spots()

        for spot in all_spots:
            spot_id = spot['id']

            # Get current state from state_log
            current_state = db.get_current_state(spot_id)

            if current_state is None:
                # No state logged yet, initialize as OPEN
                self.spot_states[spot_id] = SpotState.OPEN
                self.empty_streak[spot_id] = 0
            else:
                self.spot_states[spot_id] = SpotState(current_state)

                # If occupied, get timestamp when occupation started
                if current_state in (SpotState.OCCUPIED, SpotState.STALE):
                    occupied_time = db.get_state_since_time(spot_id)
                    if occupied_time:
                        self.occupied_since[spot_id] = occupied_time

                self.empty_streak[spot_id] = 0

        logger.info(f"Loaded state for {len(self.spot_states)} spots")

    def load_reference_frames(self):
        """Load reference empty frames for all spots."""
        logger.info("Loading reference frames...")

        loaded = 0

        for spot_id in self.spot_states.keys():
            result = self.comparator.find_reference_frame_for_spot(spot_id)

            if result is not None:
                ref_crop, _ = result
                self.reference_crops[spot_id] = ref_crop
                loaded += 1

        logger.info(f"Loaded {loaded}/{len(self.spot_states)} reference frames")

    def check_spot_with_yolo(self, spot: Dict, detections: List[Dict]) -> Tuple[bool, Optional[float]]:
        """
        Check if a spot is occupied based on YOLO detections.

        Args:
            spot: Spot dict with center_x, center_y, avg_bbox_w, avg_bbox_h
            detections: List of all car detections in frame

        Returns:
            Tuple of (is_occupied, confidence)
        """
        spot_cx = spot['center_x']
        spot_cy = spot['center_y']
        spot_radius = max(spot['avg_bbox_w'], spot['avg_bbox_h']) / 2

        # Check if any detection overlaps this spot
        for detection in detections:
            det_cx, det_cy = detection['center']

            # Calculate distance from detection center to spot center
            dist = np.sqrt((det_cx - spot_cx)**2 + (det_cy - spot_cy)**2)

            # If detection is within spot radius, spot is occupied
            if dist < spot_radius:
                return True, detection['confidence']

        # No overlapping detection
        return False, None

    def check_spot_with_ssim(self, spot_id: int, image: np.ndarray, spot: Dict) -> Tuple[bool, Optional[float]]:
        """
        Check if a spot is occupied based on SSIM comparison.

        Args:
            spot_id: Spot identifier
            image: Current camera frame
            spot: Spot dict

        Returns:
            Tuple of (is_empty, ssim_score)
        """
        # Get reference frame
        ref_crop = self.reference_crops.get(spot_id)

        if ref_crop is None:
            # No reference frame available
            return None, None

        # Compare current frame to reference
        is_empty, ssim_score = self.comparator.check_spot_occupancy(
            image, spot, ref_crop
        )

        return is_empty, ssim_score

    def fuse_detections(self, yolo_occupied: bool, yolo_conf: Optional[float],
                       ssim_empty: Optional[bool], ssim_score: Optional[float]) -> Tuple[bool, str]:
        """
        Fuse YOLO and SSIM signals to determine final occupancy.

        Args:
            yolo_occupied: YOLO says spot is occupied
            yolo_conf: YOLO confidence score
            ssim_empty: SSIM says spot looks empty (similar to reference)
            ssim_score: SSIM similarity score

        Returns:
            Tuple of (is_occupied, decision_method)
        """
        # Decision logic:
        # | YOLO     | SSIM     | Decision  | Method          |
        # |----------|----------|-----------|-----------------|
        # | Occupied | Empty    | Occupied  | yolo_only       |
        # | Occupied | Occupied | Occupied  | both_agree      |
        # | Empty    | Occupied | Occupied  | ssim_caught     |
        # | Empty    | Empty    | Open      | both_agree      |

        if ssim_empty is None:
            # No SSIM data, rely on YOLO only
            return yolo_occupied, "yolo_only"

        if yolo_occupied and not ssim_empty:
            # Both agree: occupied
            return True, "both_agree"

        if yolo_occupied and ssim_empty:
            # YOLO sees car, but image looks empty
            # Trust YOLO (might be a shadow/artifact that SSIM ignores)
            return True, "yolo_override"

        if not yolo_occupied and not ssim_empty:
            # YOLO missed car, but SSIM sees change
            # Trust SSIM (YOLO missed detection)
            return True, "ssim_caught"

        if not yolo_occupied and ssim_empty:
            # Both agree: empty
            return False, "both_agree"

        # Fallback
        return yolo_occupied, "yolo_fallback"

    def update_spot(self, spot_id: int, spot: Dict, is_occupied: bool,
                   timestamp: str, yolo_conf: Optional[float],
                   ssim_score: Optional[float]):
        """
        Update state machine for a single spot.

        Args:
            spot_id: Spot identifier
            spot: Spot dict
            is_occupied: Whether spot is currently occupied
            timestamp: ISO timestamp
            yolo_conf: YOLO confidence (if detection exists)
            ssim_score: SSIM score (if available)
        """
        current_state = self.spot_states.get(spot_id, SpotState.OPEN)

        # Log observation
        db.insert_observation(
            spot_id=spot_id,
            timestamp=timestamp,
            is_occupied=is_occupied,
            yolo_confidence=yolo_conf,
            ssim_score=ssim_score
        )

        # Update state machine
        if is_occupied:
            # Reset empty streak
            self.empty_streak[spot_id] = 0

            if current_state == SpotState.OPEN:
                # Transition: OPEN -> OCCUPIED
                self._transition(spot_id, SpotState.OPEN, SpotState.OCCUPIED, timestamp)
                self.occupied_since[spot_id] = timestamp

            elif current_state == SpotState.OCCUPIED:
                # Check if should transition to STALE
                occupied_time = datetime.fromisoformat(self.occupied_since[spot_id])
                current_time = datetime.fromisoformat(timestamp)
                hours_occupied = (current_time - occupied_time).total_seconds() / 3600

                if hours_occupied >= config.STALE_THRESHOLD_HOURS:
                    # Transition: OCCUPIED -> STALE
                    self._transition(spot_id, SpotState.OCCUPIED, SpotState.STALE, timestamp)

        else:  # Spot is empty
            # Increment empty streak
            self.empty_streak[spot_id] = self.empty_streak.get(spot_id, 0) + 1

            if current_state in (SpotState.OCCUPIED, SpotState.STALE):
                # Check if confirmed open
                if self.empty_streak[spot_id] >= config.OPEN_CONFIRM_FRAMES:
                    # Transition: OCCUPIED/STALE -> OPEN
                    self._transition(spot_id, current_state, SpotState.OPEN, timestamp)

                    # Clear occupation tracking
                    self.occupied_since.pop(spot_id, None)

                    # Trigger alert
                    if self.alert_callback:
                        self.alert_callback(spot_id, timestamp)

    def _transition(self, spot_id: int, old_state: SpotState,
                   new_state: SpotState, timestamp: str):
        """
        Perform a state transition.

        Args:
            spot_id: Spot identifier
            old_state: Previous state
            new_state: New state
            timestamp: ISO timestamp
        """
        logger.info(f"Spot {spot_id}: {old_state} -> {new_state}")

        # Update in-memory state
        self.spot_states[spot_id] = new_state

        # Log to database
        notified = (old_state in (SpotState.OCCUPIED, SpotState.STALE) and
                   new_state == SpotState.OPEN)

        db.log_state_change(
            spot_id=spot_id,
            old_state=old_state.value,
            new_state=new_state.value,
            timestamp=timestamp,
            notified=notified
        )

        # Update statistics
        self.stats['state_changes'] += 1

        if notified:
            self.stats['alerts_sent'] += 1

    def update_camera(self, camera_id: str, image: np.ndarray, timestamp: str):
        """
        Update all spots for a camera.

        Args:
            camera_id: Camera identifier
            image: Current camera frame
            timestamp: ISO timestamp
        """
        # Get spots for this camera
        spots = db.get_spots_for_camera(camera_id, active_only=True)

        if not spots:
            logger.debug(f"No active spots for camera {camera_id}")
            return

        # Run YOLO detection once for entire frame
        detections = self.detector.detect_cars(image)

        # Check each spot
        for spot in spots:
            spot_id = spot['id']

            # Check with YOLO
            yolo_occupied, yolo_conf = self.check_spot_with_yolo(spot, detections)

            # Check with SSIM
            ssim_empty, ssim_score = self.check_spot_with_ssim(spot_id, image, spot)

            # Fuse detections
            is_occupied, method = self.fuse_detections(
                yolo_occupied, yolo_conf,
                ssim_empty, ssim_score
            )

            # Update spot state
            self.update_spot(
                spot_id, spot, is_occupied,
                timestamp, yolo_conf, ssim_score
            )

        # Update statistics
        self.stats['frames_processed'] += 1

    def get_spot_status(self, spot_id: int) -> Dict:
        """
        Get current status of a spot.

        Args:
            spot_id: Spot identifier

        Returns:
            Dict with status information
        """
        spot = db.get_spot_by_id(spot_id)

        if spot is None:
            return None

        state = self.spot_states.get(spot_id, SpotState.OPEN)
        since = None

        if state == SpotState.OPEN:
            since = db.get_state_since_time(spot_id)
        elif state in (SpotState.OCCUPIED, SpotState.STALE):
            since = self.occupied_since.get(spot_id)

        return {
            'spot_id': spot_id,
            'camera_id': spot['camera_id'],
            'state': state.value,
            'since': since,
            'center': (spot['center_x'], spot['center_y'])
        }

    def get_all_spot_statuses(self) -> List[Dict]:
        """Get status for all spots."""
        return [
            self.get_spot_status(spot_id)
            for spot_id in self.spot_states.keys()
        ]

    def print_statistics(self):
        """Print tracker statistics."""
        print(f"\n{'='*60}")
        print("Occupancy Tracker Statistics")
        print(f"{'='*60}")
        print(f"Frames processed: {self.stats['frames_processed']}")
        print(f"State changes: {self.stats['state_changes']}")
        print(f"Alerts sent: {self.stats['alerts_sent']}")
        print(f"Tracked spots: {len(self.spot_states)}")

        # Count spots by state
        state_counts = {state: 0 for state in SpotState}
        for state in self.spot_states.values():
            state_counts[state] += 1

        print(f"\nSpots by state:")
        for state, count in state_counts.items():
            print(f"  {state.value}: {count}")

        print(f"{'='*60}\n")


def test_tracker():
    """Test the occupancy tracker."""
    from camera_selector import fetch_camera_image

    db.init_db()

    # Create tracker
    detector = YOLODetector()
    comparator = ImageComparator()

    def alert_callback(spot_id, timestamp):
        print(f"\n🚨 ALERT: Spot {spot_id} opened at {timestamp}")

    tracker = OccupancyTracker(detector, comparator, alert_callback)

    # Load states and reference frames
    tracker.load_spot_states()
    tracker.load_reference_frames()

    # Get a camera to test
    cameras = db.get_active_cameras()

    if not cameras:
        print("No active cameras found")
        return

    camera = cameras[0]
    camera_id = camera['camera_id']

    print(f"Testing tracker on camera: {camera['name']}")

    # Fetch current frame
    image = fetch_camera_image(camera_id)

    if image is None:
        print("Could not fetch image")
        return

    # Update tracker
    timestamp = datetime.utcnow().isoformat()
    tracker.update_camera(camera_id, image, timestamp)

    # Print statuses
    print("\nSpot statuses:")
    spots = db.get_spots_for_camera(camera_id)
    for spot in spots:
        status = tracker.get_spot_status(spot['id'])
        print(f"  Spot {spot['id']}: {status['state']}")

    tracker.print_statistics()


if __name__ == "__main__":
    test_tracker()
