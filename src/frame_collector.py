"""
Frame collection daemon for Last Curb parking system.
Continuously captures frames from monitored cameras and logs detections.
"""

import time
import cv2
import numpy as np
import requests
from io import BytesIO
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging

import config
import db
from yolo_detector import YOLODetector

# Configure logging
logging.basicConfig(
    level=logging.INFO if config.DEBUG else logging.WARNING,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class FrameCollector:
    """
    Daemon that continuously captures frames from monitored cameras.
    For each frame: fetch image -> run YOLO -> log detections to database.
    """

    def __init__(self, detector: YOLODetector = None):
        """
        Initialize frame collector.

        Args:
            detector: YOLO detector instance. If None, will create one.
        """
        self.detector = detector or YOLODetector()
        self.cameras = []
        self.round_count = 0

        # Statistics
        self.stats = {
            'total_rounds': 0,
            'total_frames': 0,
            'total_detections': 0,
            'failed_fetches': 0
        }

    def load_cameras(self):
        """Load list of cameras to monitor from database."""
        self.cameras = db.get_active_cameras()
        logger.info(f"Loaded {len(self.cameras)} active cameras")
        return self.cameras

    def fetch_camera_frame(self, camera: Dict) -> Optional[tuple]:
        """
        Fetch a single frame from a camera.

        Args:
            camera: Camera dict from database

        Returns:
            Tuple of (camera_id, image, timestamp) or None if failed
        """
        camera_id = camera['camera_id']
        url = config.CAMERA_IMAGE_TEMPLATE.format(camera_id=camera_id)

        try:
            response = requests.get(url, timeout=10)

            if response.status_code != 200:
                logger.warning(f"Camera {camera_id}: HTTP {response.status_code}")
                return None

            # Decode image
            img_bytes = np.frombuffer(BytesIO(response.content).read(), np.uint8)
            image = cv2.imdecode(img_bytes, cv2.IMREAD_COLOR)

            if image is None:
                logger.warning(f"Camera {camera_id}: Failed to decode image")
                return None

            timestamp = datetime.utcnow().isoformat()
            return (camera_id, image, timestamp)

        except requests.Timeout:
            logger.warning(f"Camera {camera_id}: Timeout")
            return None

        except Exception as e:
            logger.warning(f"Camera {camera_id}: {type(e).__name__}: {e}")
            return None

    def save_frame(self, camera_id: str, timestamp: str, image: np.ndarray) -> str:
        """
        Save frame to disk.

        Args:
            camera_id: Camera identifier
            timestamp: ISO timestamp
            image: Image array

        Returns:
            Path to saved frame
        """
        # Create camera directory
        camera_dir = config.FRAMES_DIR / camera_id
        camera_dir.mkdir(parents=True, exist_ok=True)

        # Generate filename from timestamp (replace colons for Windows compatibility)
        filename = timestamp.replace(':', '-') + '.jpg'
        frame_path = camera_dir / filename

        # Save image
        cv2.imwrite(str(frame_path), image)

        return str(frame_path)

    def process_frame(self, camera_id: str, image: np.ndarray,
                     timestamp: str, frame_path: str) -> int:
        """
        Run YOLO detection on frame and log results to database.

        Args:
            camera_id: Camera identifier
            image: Image array
            timestamp: ISO timestamp
            frame_path: Path where frame is saved

        Returns:
            Number of detections logged
        """
        # Run YOLO detection
        detections = self.detector.detect_cars(image)

        # Log each detection to database
        for detection in detections:
            db.insert_detection(
                camera_id=camera_id,
                timestamp=timestamp,
                detection=detection,
                frame_path=frame_path
            )

        if config.DEBUG and detections:
            logger.info(f"Camera {camera_id}: {len(detections)} cars detected")

        return len(detections)

    def save_annotated_frame(self, camera_id: str, image: np.ndarray,
                           detections: List[Dict], timestamp: str):
        """
        Save annotated frame with detection boxes (optional, for debugging).

        Args:
            camera_id: Camera identifier
            image: Original image
            detections: List of detections
            timestamp: Timestamp string
        """
        if not config.SAVE_ANNOTATED_FRAMES:
            return

        annotated = self.detector.annotate_image(image, detections)

        filename = f"{camera_id}_{timestamp.replace(':', '-')}.jpg"
        output_path = config.ANNOTATED_OUTPUT_DIR / filename

        cv2.imwrite(str(output_path), annotated)

        if config.DEBUG:
            logger.debug(f"Saved annotated frame: {output_path}")

    def collect_one_round(self):
        """
        Collect frames from all monitored cameras (one round).
        Uses thread pool for parallel image fetching.
        """
        self.round_count += 1
        round_start = time.time()

        logger.info(f"\n{'='*60}")
        logger.info(f"Round {self.round_count} starting...")
        logger.info(f"{'='*60}")

        # Reload cameras (in case new ones were added)
        self.load_cameras()

        if not self.cameras:
            logger.warning("No active cameras to monitor!")
            return

        # Fetch frames in parallel
        frames_fetched = 0
        total_detections = 0

        with ThreadPoolExecutor(max_workers=config.FETCH_WORKERS) as executor:
            # Submit fetch tasks
            fetch_futures = {
                executor.submit(self.fetch_camera_frame, camera): camera
                for camera in self.cameras
            }

            # Process results as they complete
            for future in as_completed(fetch_futures):
                camera = fetch_futures[future]

                try:
                    result = future.result()

                    if result is None:
                        self.stats['failed_fetches'] += 1
                        continue

                    camera_id, image, timestamp = result

                    # Save frame
                    frame_path = self.save_frame(camera_id, timestamp, image)
                    frames_fetched += 1

                    # Process detections
                    num_detections = self.process_frame(
                        camera_id, image, timestamp, frame_path
                    )
                    total_detections += num_detections

                    # Optionally save annotated frame
                    if config.SAVE_ANNOTATED_FRAMES and num_detections > 0:
                        detections = self.detector.detect_cars(image)
                        self.save_annotated_frame(
                            camera_id, image, detections, timestamp
                        )

                except Exception as e:
                    logger.error(f"Error processing {camera['name']}: {e}")
                    self.stats['failed_fetches'] += 1

        # Update statistics
        self.stats['total_rounds'] += 1
        self.stats['total_frames'] += frames_fetched
        self.stats['total_detections'] += total_detections

        # Log round summary
        elapsed = time.time() - round_start
        logger.info(f"\nRound {self.round_count} complete:")
        logger.info(f"  Frames collected: {frames_fetched}/{len(self.cameras)}")
        logger.info(f"  Total detections: {total_detections}")
        logger.info(f"  Time elapsed: {elapsed:.1f}s")

        return frames_fetched, total_detections

    def cleanup_old_frames(self):
        """Delete frames older than retention period."""
        cutoff_date = datetime.utcnow() - timedelta(days=config.FRAME_RETENTION_DAYS)

        deleted_count = 0

        # Iterate through camera directories
        for camera_dir in config.FRAMES_DIR.iterdir():
            if not camera_dir.is_dir():
                continue

            # Check each frame
            for frame_file in camera_dir.glob('*.jpg'):
                try:
                    # Parse timestamp from filename
                    timestamp_str = frame_file.stem.replace('-', ':')
                    frame_time = datetime.fromisoformat(timestamp_str)

                    if frame_time < cutoff_date:
                        frame_file.unlink()
                        deleted_count += 1

                except Exception as e:
                    logger.debug(f"Could not process {frame_file}: {e}")

        if deleted_count > 0:
            logger.info(f"Cleaned up {deleted_count} old frames")

        # Also cleanup old detections from database
        db_deleted = db.cleanup_old_detections(config.FRAME_RETENTION_DAYS)
        if db_deleted > 0:
            logger.info(f"Cleaned up {db_deleted} old detections from database")

    def run_forever(self, interval_sec: int = None):
        """
        Run collection loop indefinitely.

        Args:
            interval_sec: Seconds between collection rounds. Defaults to config.FRAME_INTERVAL_SEC
        """
        interval_sec = interval_sec or config.FRAME_INTERVAL_SEC

        logger.info(f"Starting frame collector daemon")
        logger.info(f"Collection interval: {interval_sec}s ({interval_sec/60:.1f} minutes)")

        try:
            while True:
                loop_start = time.time()

                # Collect one round
                self.collect_one_round()

                # Periodically cleanup old frames (every 10 rounds)
                if self.round_count % 10 == 0:
                    self.cleanup_old_frames()

                # Print overall statistics
                if self.round_count % 10 == 0:
                    self.print_statistics()

                # Calculate sleep time
                elapsed = time.time() - loop_start
                sleep_time = max(0, interval_sec - elapsed)

                if sleep_time > 0:
                    logger.info(f"Sleeping for {sleep_time:.1f}s until next round...\n")
                    time.sleep(sleep_time)
                else:
                    logger.warning(f"Round took longer than interval! ({elapsed:.1f}s > {interval_sec}s)")

        except KeyboardInterrupt:
            logger.info("\n\nStopping frame collector (Ctrl+C pressed)")
            self.print_statistics()

        except Exception as e:
            logger.error(f"Fatal error in collection loop: {e}")
            raise

    def run_n_rounds(self, n: int, interval_sec: int = None):
        """
        Run a fixed number of collection rounds (for testing).

        Args:
            n: Number of rounds to run
            interval_sec: Seconds between rounds
        """
        interval_sec = interval_sec or config.FRAME_INTERVAL_SEC

        logger.info(f"Running {n} collection rounds")

        for i in range(n):
            self.collect_one_round()

            if i < n - 1:  # Don't sleep after last round
                logger.info(f"Sleeping {interval_sec}s...")
                time.sleep(interval_sec)

        self.print_statistics()

    def print_statistics(self):
        """Print collection statistics."""
        print(f"\n{'='*60}")
        print("Collection Statistics")
        print(f"{'='*60}")
        print(f"Total rounds: {self.stats['total_rounds']}")
        print(f"Total frames: {self.stats['total_frames']}")
        print(f"Total detections: {self.stats['total_detections']}")
        print(f"Failed fetches: {self.stats['failed_fetches']}")

        if self.stats['total_frames'] > 0:
            avg_detections = self.stats['total_detections'] / self.stats['total_frames']
            print(f"Avg detections/frame: {avg_detections:.2f}")

        print(f"{'='*60}\n")


def main():
    """CLI interface for frame collector."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Frame collection daemon for Last Curb parking system"
    )

    parser.add_argument(
        '--rounds',
        type=int,
        help='Run a fixed number of rounds (for testing). If not specified, runs forever.'
    )

    parser.add_argument(
        '--interval',
        type=int,
        default=config.FRAME_INTERVAL_SEC,
        help=f'Seconds between collection rounds (default: {config.FRAME_INTERVAL_SEC})'
    )

    parser.add_argument(
        '--debug',
        action='store_true',
        help='Enable debug logging'
    )

    args = parser.parse_args()

    if args.debug:
        logger.setLevel(logging.DEBUG)
        config.DEBUG = True

    # Initialize database
    db.init_db()

    # Create detector
    detector = YOLODetector()

    # Create collector
    collector = FrameCollector(detector)

    # Run
    if args.rounds:
        collector.run_n_rounds(args.rounds, args.interval)
    else:
        collector.run_forever(args.interval)


if __name__ == "__main__":
    main()
