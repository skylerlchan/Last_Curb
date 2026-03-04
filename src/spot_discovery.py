"""
Automatic parking spot discovery using DBSCAN clustering.
Analyzes temporal car detection data to find recurring parking locations.
"""

import numpy as np
import cv2
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional
from sklearn.cluster import DBSCAN
from collections import defaultdict
import logging

import config
import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SpotDiscovery:
    """
    Discovers parking spots by clustering car detection center points.
    Cars parked in the same spot will create tight clusters in position space.
    """

    def __init__(self, eps: float = None, min_samples: int = None,
                 learning_days: int = None):
        """
        Initialize spot discovery.

        Args:
            eps: DBSCAN epsilon (max distance between points in cluster)
            min_samples: Minimum points to form a cluster
            learning_days: Days of history to analyze
        """
        self.eps = eps or config.DBSCAN_EPS
        self.min_samples = min_samples or config.DBSCAN_MIN_SAMPLES
        self.learning_days = learning_days or config.LEARNING_DAYS

        self.discovered_spots = []

    def get_learning_timerange(self) -> Tuple[str, str]:
        """Get ISO timestamp range for learning period."""
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=self.learning_days)

        return start_time.isoformat(), end_time.isoformat()

    def fetch_detections(self, camera_id: str) -> List[Dict]:
        """Fetch all detections for a camera during learning period."""
        start_time, end_time = self.get_learning_timerange()

        detections = db.get_detections_in_timerange(
            camera_id, start_time, end_time
        )

        logger.info(f"Camera {camera_id}: Loaded {len(detections)} detections")
        return detections

    def cluster_detections(self, detections: List[Dict]) -> Tuple[np.ndarray, np.ndarray]:
        """
        Cluster detection center points using DBSCAN.

        Args:
            detections: List of detection dicts

        Returns:
            Tuple of (points array, cluster labels)
        """
        if not detections:
            return np.array([]), np.array([])

        # Extract center points
        points = np.array([
            [det['center_x'], det['center_y']]
            for det in detections
        ])

        # Run DBSCAN
        clustering = DBSCAN(eps=self.eps, min_samples=self.min_samples)
        labels = clustering.fit_predict(points)

        n_clusters = len(set(labels)) - (1 if -1 in labels else 0)
        n_noise = list(labels).count(-1)

        logger.info(f"DBSCAN found {n_clusters} clusters, {n_noise} noise points")

        return points, labels

    def analyze_cluster(self, cluster_points: np.ndarray,
                       cluster_detections: List[Dict]) -> Dict:
        """
        Analyze a single cluster to extract spot characteristics.

        Args:
            cluster_points: (N, 2) array of center points in this cluster
            cluster_detections: List of detection dicts in this cluster

        Returns:
            Dict with spot characteristics
        """
        # Compute spot center (centroid of cluster)
        center_x = float(np.mean(cluster_points[:, 0]))
        center_y = float(np.mean(cluster_points[:, 1]))

        # Compute average bounding box dimensions
        widths = [det['bbox_x2'] - det['bbox_x1'] for det in cluster_detections]
        heights = [det['bbox_y2'] - det['bbox_y1'] for det in cluster_detections]

        avg_width = float(np.mean(widths))
        avg_height = float(np.mean(heights))

        # Compute turnover rate (how many distinct occupancy sessions)
        turnover_events = self.count_turnover_events(cluster_detections)
        turnover_rate = turnover_events / self.learning_days

        # Compute occupancy rate
        timestamps = [det['timestamp'] for det in cluster_detections]
        occupancy_rate = self.compute_occupancy_rate(timestamps)

        return {
            'center_x': center_x,
            'center_y': center_y,
            'avg_width': avg_width,
            'avg_height': avg_height,
            'turnover_events': turnover_events,
            'turnover_rate': turnover_rate,
            'occupancy_rate': occupancy_rate,
            'total_detections': len(cluster_detections)
        }

    def count_turnover_events(self, detections: List[Dict]) -> int:
        """
        Count distinct occupancy sessions (turnover events).
        A "session" is a continuous period of occupation separated by gaps.

        Args:
            detections: List of detections sorted by timestamp

        Returns:
            Number of distinct sessions
        """
        if not detections:
            return 0

        # Sort by timestamp
        sorted_dets = sorted(detections, key=lambda d: d['timestamp'])

        # Count gaps (periods with no detection) as session boundaries
        sessions = 1
        gap_threshold_hours = 1  # If no detection for >1 hour, consider it a new session

        for i in range(1, len(sorted_dets)):
            prev_time = datetime.fromisoformat(sorted_dets[i-1]['timestamp'])
            curr_time = datetime.fromisoformat(sorted_dets[i]['timestamp'])

            gap_hours = (curr_time - prev_time).total_seconds() / 3600

            if gap_hours > gap_threshold_hours:
                sessions += 1

        return sessions

    def compute_occupancy_rate(self, timestamps: List[str]) -> float:
        """
        Compute what fraction of time the spot was occupied.

        Args:
            timestamps: List of detection timestamps

        Returns:
            Occupancy rate (0-1)
        """
        if not timestamps:
            return 0.0

        # Total time span of learning period
        start_time, end_time = self.get_learning_timerange()
        total_seconds = (
            datetime.fromisoformat(end_time) -
            datetime.fromisoformat(start_time)
        ).total_seconds()

        # Estimate occupied time (number of detections * frame interval)
        occupied_seconds = len(timestamps) * config.FRAME_INTERVAL_SEC

        return min(1.0, occupied_seconds / total_seconds)

    def filter_valid_spots(self, spot_candidates: List[Dict]) -> List[Dict]:
        """
        Filter out invalid spot candidates.

        Criteria:
        - Must have minimum turnover (not a permanently parked car)
        - Must not be always occupied (not a bus stop or fixture)

        Args:
            spot_candidates: List of candidate spot dicts

        Returns:
            Filtered list of valid spots
        """
        valid_spots = []

        for spot in spot_candidates:
            # Filter: Minimum turnover
            if spot['turnover_events'] < config.MIN_TURNOVER_EVENTS:
                logger.debug(f"Rejected spot: insufficient turnover ({spot['turnover_events']} events)")
                continue

            # Filter: Not always occupied
            if spot['occupancy_rate'] > config.MAX_OCCUPANCY_RATE:
                logger.debug(f"Rejected spot: always occupied ({spot['occupancy_rate']:.1%})")
                continue

            valid_spots.append(spot)

        return valid_spots

    def discover_spots_for_camera(self, camera_id: str) -> List[Dict]:
        """
        Discover parking spots for a single camera.

        Args:
            camera_id: Camera identifier

        Returns:
            List of discovered spot dicts
        """
        logger.info(f"\n{'='*60}")
        logger.info(f"Discovering spots for camera: {camera_id}")
        logger.info(f"{'='*60}")

        # Fetch detections
        detections = self.fetch_detections(camera_id)

        if not detections:
            logger.warning(f"No detections found for camera {camera_id}")
            return []

        # Cluster detection points
        points, labels = self.cluster_detections(detections)

        if len(points) == 0:
            return []

        # Analyze each cluster
        spot_candidates = []

        unique_labels = set(labels)
        unique_labels.discard(-1)  # Remove noise label

        for label in unique_labels:
            # Get points and detections in this cluster
            cluster_mask = labels == label
            cluster_points = points[cluster_mask]
            cluster_detections = [
                det for det, in_cluster in zip(detections, cluster_mask)
                if in_cluster
            ]

            # Analyze cluster
            spot_info = self.analyze_cluster(cluster_points, cluster_detections)
            spot_info['camera_id'] = camera_id
            spot_info['cluster_label'] = int(label)

            spot_candidates.append(spot_info)

        logger.info(f"Found {len(spot_candidates)} spot candidates")

        # Filter to valid spots
        valid_spots = self.filter_valid_spots(spot_candidates)

        logger.info(f"Filtered to {len(valid_spots)} valid spots")

        return valid_spots

    def save_spots_to_db(self, spots: List[Dict]):
        """Save discovered spots to database."""
        for spot in spots:
            spot_id = db.insert_spot(
                camera_id=spot['camera_id'],
                center_x=spot['center_x'],
                center_y=spot['center_y'],
                avg_bbox_w=spot['avg_width'],
                avg_bbox_h=spot['avg_height'],
                turnover_rate=spot['turnover_rate']
            )

            logger.info(f"Saved spot {spot_id}: center=({spot['center_x']:.0f}, {spot['center_y']:.0f}), "
                       f"turnover={spot['turnover_rate']:.2f}/day")

    def generate_visualization(self, camera_id: str, spots: List[Dict],
                              output_path: str = None):
        """
        Generate a visualization of discovered spots overlaid on camera image.

        Args:
            camera_id: Camera identifier
            spots: List of discovered spots
            output_path: Where to save image. If None, auto-generates path.
        """
        # Fetch latest frame for this camera
        from camera_selector import fetch_camera_image

        image = fetch_camera_image(camera_id)

        if image is None:
            logger.warning(f"Could not fetch image for visualization")
            return

        # Draw spots
        for i, spot in enumerate(spots):
            cx, cy = int(spot['center_x']), int(spot['center_y'])
            w, h = int(spot['avg_width']), int(spot['avg_height'])

            # Draw spot region
            x1 = cx - w // 2
            y1 = cy - h // 2
            x2 = cx + w // 2
            y2 = cy + h // 2

            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 0), 2)

            # Draw center point
            cv2.circle(image, (cx, cy), 5, (0, 0, 255), -1)

            # Draw label
            label = f"Spot {i+1}"
            cv2.putText(image, label, (cx + 10, cy - 10),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)

        # Save
        if output_path is None:
            output_path = config.OUTPUT_DIR / f"spots_{camera_id}.jpg"

        cv2.imwrite(str(output_path), image)
        logger.info(f"Saved visualization to {output_path}")

    def generate_report(self, all_spots: Dict[str, List[Dict]]):
        """
        Generate a text report of discovered spots.

        Args:
            all_spots: Dict mapping camera_id to list of spots
        """
        report_path = config.OUTPUT_DIR / "spot_discovery_report.txt"

        with open(report_path, 'w') as f:
            f.write("="*60 + "\n")
            f.write("Parking Spot Discovery Report\n")
            f.write(f"Generated: {datetime.utcnow().isoformat()}\n")
            f.write("="*60 + "\n\n")

            f.write(f"Learning period: {self.learning_days} days\n")
            f.write(f"DBSCAN parameters: eps={self.eps}, min_samples={self.min_samples}\n\n")

            total_spots = sum(len(spots) for spots in all_spots.values())
            f.write(f"Total cameras analyzed: {len(all_spots)}\n")
            f.write(f"Total spots discovered: {total_spots}\n\n")

            f.write("="*60 + "\n\n")

            for camera_id, spots in all_spots.items():
                camera = db.get_camera(camera_id)
                camera_name = camera['name'] if camera else camera_id

                f.write(f"Camera: {camera_name}\n")
                f.write(f"ID: {camera_id}\n")
                f.write(f"Spots found: {len(spots)}\n\n")

                for i, spot in enumerate(spots):
                    f.write(f"  Spot {i+1}:\n")
                    f.write(f"    Center: ({spot['center_x']:.0f}, {spot['center_y']:.0f})\n")
                    f.write(f"    Avg size: {spot['avg_width']:.0f} x {spot['avg_height']:.0f}\n")
                    f.write(f"    Turnover: {spot['turnover_rate']:.2f} events/day\n")
                    f.write(f"    Occupancy: {spot['occupancy_rate']:.1%}\n")
                    f.write(f"    Detections: {spot['total_detections']}\n\n")

                f.write("-"*60 + "\n\n")

        logger.info(f"Report saved to {report_path}")

    def run(self, camera_ids: List[str] = None, save_to_db: bool = True,
            generate_visualizations: bool = True):
        """
        Run spot discovery for all cameras.

        Args:
            camera_ids: List of camera IDs to process. If None, processes all active cameras.
            save_to_db: Whether to save discovered spots to database
            generate_visualizations: Whether to generate visualization images
        """
        logger.info("Starting spot discovery...")

        # Get cameras to process
        if camera_ids is None:
            cameras = db.get_active_cameras()
            camera_ids = [cam['camera_id'] for cam in cameras]

        logger.info(f"Processing {len(camera_ids)} cameras")

        # Discover spots for each camera
        all_spots = {}

        for camera_id in camera_ids:
            spots = self.discover_spots_for_camera(camera_id)

            if spots:
                all_spots[camera_id] = spots

                if save_to_db:
                    self.save_spots_to_db(spots)

                if generate_visualizations:
                    self.generate_visualization(camera_id, spots)

        # Generate report
        self.generate_report(all_spots)

        logger.info("\nSpot discovery complete!")
        logger.info(f"Total spots discovered: {sum(len(spots) for spots in all_spots.values())}")

        return all_spots


def main():
    """CLI interface for spot discovery."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Discover parking spots from temporal detection data"
    )

    parser.add_argument(
        '--camera',
        type=str,
        help='Process specific camera ID (optional)'
    )

    parser.add_argument(
        '--days',
        type=int,
        default=config.LEARNING_DAYS,
        help=f'Days of history to analyze (default: {config.LEARNING_DAYS})'
    )

    parser.add_argument(
        '--eps',
        type=float,
        default=config.DBSCAN_EPS,
        help=f'DBSCAN epsilon parameter (default: {config.DBSCAN_EPS})'
    )

    parser.add_argument(
        '--min-samples',
        type=int,
        default=config.DBSCAN_MIN_SAMPLES,
        help=f'DBSCAN min_samples parameter (default: {config.DBSCAN_MIN_SAMPLES})'
    )

    parser.add_argument(
        '--no-save',
        action='store_true',
        help='Do not save spots to database (dry run)'
    )

    parser.add_argument(
        '--no-viz',
        action='store_true',
        help='Do not generate visualization images'
    )

    args = parser.parse_args()

    # Initialize database
    db.init_db()

    # Create discovery instance
    discovery = SpotDiscovery(
        eps=args.eps,
        min_samples=args.min_samples,
        learning_days=args.days
    )

    # Run discovery
    camera_ids = [args.camera] if args.camera else None

    discovery.run(
        camera_ids=camera_ids,
        save_to_db=not args.no_save,
        generate_visualizations=not args.no_viz
    )


if __name__ == "__main__":
    main()
