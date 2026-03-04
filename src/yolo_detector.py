"""
YOLO-based vehicle detector for Last Curb parking system.
Stateless wrapper around YOLOv8 for detecting cars in images.
"""

import numpy as np
from typing import List, Dict, Any
from ultralytics import YOLO
import config


class YOLODetector:
    """
    Stateless YOLO wrapper for vehicle detection.
    Load once, call detect() many times.
    """

    def __init__(self, model_path: str = None, conf_threshold: float = None):
        """
        Initialize YOLO detector.

        Args:
            model_path: Path to YOLO model weights. Defaults to config.MODEL_PATH
            conf_threshold: Confidence threshold for detections. Defaults to config.YOLO_CONF_THRESHOLD
        """
        self.model_path = model_path or str(config.MODEL_PATH)
        self.conf_threshold = conf_threshold or config.YOLO_CONF_THRESHOLD

        # Load YOLO model
        print(f"Loading YOLO model from {self.model_path}...")
        self.model = YOLO(self.model_path)
        print(f"YOLO model loaded. Confidence threshold: {self.conf_threshold}")

    def detect_cars(self, image: np.ndarray, include_all_vehicles: bool = False) -> List[Dict[str, Any]]:
        """
        Detect cars in an image.

        Args:
            image: Input image as numpy array (BGR format from cv2)
            include_all_vehicles: If True, detect all vehicle types (car, truck, bus, motorcycle).
                                 If False, only detect cars (class 2).

        Returns:
            List of detection dictionaries with keys:
                - bbox: (x1, y1, x2, y2) bounding box coordinates
                - center: (cx, cy) center point
                - confidence: detection confidence score
                - width: bounding box width
                - height: bounding box height
                - class_id: COCO class ID
        """
        # Run YOLO inference
        results = self.model(image, verbose=False)

        detections = []

        # Process detections from first result (single image)
        for box in results[0].boxes.data.cpu().numpy():
            x1, y1, x2, y2, conf, cls = box
            cls = int(cls)

            # Filter by class and confidence
            if include_all_vehicles:
                # Accept any vehicle class
                if cls not in config.YOLO_VEHICLE_CLASSES:
                    continue
            else:
                # Only accept cars (class 2)
                if cls != config.YOLO_CAR_CLASS:
                    continue

            if conf < self.conf_threshold:
                continue

            # Calculate center and dimensions
            cx = (x1 + x2) / 2
            cy = (y1 + y2) / 2
            width = x2 - x1
            height = y2 - y1

            detection = {
                'bbox': (float(x1), float(y1), float(x2), float(y2)),
                'center': (float(cx), float(cy)),
                'confidence': float(conf),
                'width': float(width),
                'height': float(height),
                'class_id': cls
            }

            detections.append(detection)

        return detections

    def detect_at_point(self, image: np.ndarray, point: tuple,
                       tolerance: float = 0) -> Dict[str, Any]:
        """
        Check if there's a car detection at a specific point.

        Args:
            image: Input image
            point: (x, y) coordinates to check
            tolerance: Padding around point (pixels). If 0, point must be inside bbox.
                      If >0, point can be within tolerance pixels of bbox.

        Returns:
            Detection dict if found, None otherwise
        """
        detections = self.detect_cars(image)
        x, y = point

        for detection in detections:
            x1, y1, x2, y2 = detection['bbox']

            # Expand bbox by tolerance
            x1 -= tolerance
            y1 -= tolerance
            x2 += tolerance
            y2 += tolerance

            # Check if point is inside expanded bbox
            if x1 <= x <= x2 and y1 <= y <= y2:
                return detection

        return None

    def annotate_image(self, image: np.ndarray, detections: List[Dict[str, Any]] = None,
                      draw_boxes: bool = True, draw_centers: bool = False,
                      draw_confidence: bool = True) -> np.ndarray:
        """
        Draw detection boxes and labels on an image.

        Args:
            image: Input image
            detections: List of detections. If None, will run detection on image.
            draw_boxes: Draw bounding boxes
            draw_centers: Draw center points
            draw_confidence: Draw confidence scores

        Returns:
            Annotated image (copy, original unchanged)
        """
        import cv2

        if detections is None:
            detections = self.detect_cars(image)

        annotated = image.copy()

        for detection in detections:
            x1, y1, x2, y2 = detection['bbox']
            conf = detection['confidence']

            # Draw bounding box
            if draw_boxes:
                cv2.rectangle(annotated,
                            (int(x1), int(y1)),
                            (int(x2), int(y2)),
                            (0, 255, 0), 2)

            # Draw center point
            if draw_centers:
                cx, cy = detection['center']
                cv2.circle(annotated, (int(cx), int(cy)), 5, (0, 0, 255), -1)

            # Draw confidence label
            if draw_confidence:
                label = f"{conf:.2f}"
                cv2.putText(annotated, label,
                          (int(x1), int(y1) - 5),
                          cv2.FONT_HERSHEY_SIMPLEX,
                          0.5, (0, 255, 0), 2)

        return annotated

    def get_detection_count(self, image: np.ndarray) -> int:
        """Get the number of car detections in an image."""
        return len(self.detect_cars(image))


def test_detector():
    """Test function for the detector."""
    import cv2
    import requests
    from io import BytesIO

    # Load detector
    detector = YOLODetector()

    # Fetch a test image from NYC camera
    test_camera_id = "0ff11926-cf14-4c95-92da-43977bd9e2da"
    url = f"https://webcams.nyctmc.org/api/cameras/{test_camera_id}/image"

    print(f"Fetching test image from {url}...")
    response = requests.get(url)
    img_bytes = np.frombuffer(BytesIO(response.content).read(), np.uint8)
    image = cv2.imdecode(img_bytes, cv2.IMREAD_COLOR)

    print(f"Image shape: {image.shape}")

    # Run detection
    print("Running YOLO detection...")
    detections = detector.detect_cars(image)

    print(f"Found {len(detections)} cars:")
    for i, det in enumerate(detections):
        print(f"  Car {i+1}: center={det['center']}, conf={det['confidence']:.3f}")

    # Create annotated image
    annotated = detector.annotate_image(image, detections)

    # Save result
    output_path = config.ANNOTATED_OUTPUT_DIR / "yolo_test.jpg"
    cv2.imwrite(str(output_path), annotated)
    print(f"Saved annotated image to {output_path}")


if __name__ == "__main__":
    test_detector()
