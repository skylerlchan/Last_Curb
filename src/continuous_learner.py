"""
Continuous learning system for Last Curb.
Adapts to changing urban landscapes by continuously updating spot knowledge.
"""

import time
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import numpy as np

import config
import db
from spot_discovery import SpotDiscovery

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ContinuousLearner:
    """
    Continuously learns and adapts parking spot knowledge.

    Capabilities:
    - Discovers new spots as they appear
    - Detects when spots become unavailable (construction, no parking signs)
    - Updates spot characteristics (size, turnover) as they change
    - Prunes dead spots automatically
    """

    def __init__(self, rediscovery_interval_hours: int = 168):  # 7 days default
        """
        Initialize continuous learner.

        Args:
            rediscovery_interval_hours: How often to re-run spot discovery (hours)
        """
        self.rediscovery_interval = timedelta(hours=rediscovery_interval_hours)
        self.last_discovery = {}  # camera_id -> datetime

        self.spot_discovery = SpotDiscovery()

        # Statistics
        self.stats = {
            'discoveries_run': 0,
            'new_spots_found': 0,
            'spots_deactivated': 0,
            'spots_updated': 0
        }

    def should_rediscover(self, camera_id: str) -> bool:
        """Check if it's time to re-run discovery for a camera."""
        last = self.last_discovery.get(camera_id)

        if last is None:
            return True

        elapsed = datetime.utcnow() - last
        return elapsed >= self.rediscovery_interval

    def discover_and_merge(self, camera_id: str) -> Dict:
        """
        Run spot discovery and intelligently merge with existing spots.

        Returns:
            Dict with keys: new_spots, updated_spots, deactivated_spots
        """
        logger.info(f"Running continuous discovery for camera {camera_id}")

        # Get existing spots
        existing_spots = db.get_spots_for_camera(camera_id, active_only=False)
        existing_map = {spot['id']: spot for spot in existing_spots}

        # Discover new spots from recent data
        new_candidates = self.spot_discovery.discover_spots_for_camera(camera_id)

        if not new_candidates:
            logger.info("No new candidates found")
            return {
                'new_spots': [],
                'updated_spots': [],
                'deactivated_spots': []
            }

        # Match new candidates to existing spots
        new_spots = []
        updated_spots = []
        matched_existing = set()

        for candidate in new_candidates:
            # Find if this candidate matches an existing spot
            match = self._find_matching_spot(candidate, existing_spots)

            if match:
                # Update existing spot characteristics
                matched_existing.add(match['id'])

                if self._should_update_spot(match, candidate):
                    self._update_spot_characteristics(match['id'], candidate)
                    updated_spots.append(match['id'])
                    logger.info(f"Updated spot {match['id']}")

            else:
                # This is a genuinely new spot!
                spot_id = db.insert_spot(
                    camera_id=candidate['camera_id'],
                    center_x=candidate['center_x'],
                    center_y=candidate['center_y'],
                    avg_bbox_w=candidate['avg_width'],
                    avg_bbox_h=candidate['avg_height'],
                    turnover_rate=candidate['turnover_rate']
                )
                new_spots.append(spot_id)
                logger.info(f"Discovered NEW spot {spot_id} at ({candidate['center_x']:.0f}, {candidate['center_y']:.0f})")

        # Check for spots that should be deactivated
        deactivated_spots = []

        for spot_id, spot in existing_map.items():
            if spot['is_active'] == 0:
                continue  # Already inactive

            if spot_id not in matched_existing:
                # Spot not found in new discovery - might be gone
                if self._confirm_spot_gone(spot):
                    db.deactivate_spot(spot_id)
                    deactivated_spots.append(spot_id)
                    logger.warning(f"Deactivated spot {spot_id} - no longer detected")

        # Update statistics
        self.stats['discoveries_run'] += 1
        self.stats['new_spots_found'] += len(new_spots)
        self.stats['spots_deactivated'] += len(deactivated_spots)
        self.stats['spots_updated'] += len(updated_spots)

        # Mark this discovery time
        self.last_discovery[camera_id] = datetime.utcnow()

        return {
            'new_spots': new_spots,
            'updated_spots': updated_spots,
            'deactivated_spots': deactivated_spots
        }

    def _find_matching_spot(self, candidate: Dict, existing_spots: List[Dict],
                           threshold_pixels: float = 30) -> Optional[Dict]:
        """
        Find if a candidate matches an existing spot.

        Args:
            candidate: New candidate spot
            existing_spots: List of existing spots
            threshold_pixels: Maximum distance to consider a match

        Returns:
            Matching spot dict or None
        """
        cx, cy = candidate['center_x'], candidate['center_y']

        for spot in existing_spots:
            dist = np.sqrt((spot['center_x'] - cx)**2 + (spot['center_y'] - cy)**2)

            if dist < threshold_pixels:
                return spot

        return None

    def _should_update_spot(self, existing: Dict, candidate: Dict) -> bool:
        """
        Determine if spot characteristics have changed enough to warrant update.
        """
        # Check if center moved significantly
        center_moved = np.sqrt(
            (existing['center_x'] - candidate['center_x'])**2 +
            (existing['center_y'] - candidate['center_y'])**2
        )

        # Check if size changed significantly
        size_changed = abs(existing['avg_bbox_w'] - candidate['avg_width']) > 10 or \
                      abs(existing['avg_bbox_h'] - candidate['avg_height']) > 10

        # Check if turnover rate changed significantly
        turnover_changed = abs(existing.get('turnover_rate', 0) - candidate['turnover_rate']) > 2.0

        return center_moved > 5 or size_changed or turnover_changed

    def _update_spot_characteristics(self, spot_id: int, new_data: Dict):
        """Update spot characteristics with new observations."""
        conn = db.get_connection()
        cursor = conn.cursor()

        # Use exponential moving average to blend old and new
        # Weight new data at 30% (responsive but not too jumpy)
        alpha = 0.3

        cursor.execute("""
            UPDATE spots
            SET center_x = center_x * ? + ? * ?,
                center_y = center_y * ? + ? * ?,
                avg_bbox_w = avg_bbox_w * ? + ? * ?,
                avg_bbox_h = avg_bbox_h * ? + ? * ?,
                turnover_rate = turnover_rate * ? + ? * ?
            WHERE id = ?
        """, (
            1-alpha, new_data['center_x'], alpha,
            1-alpha, new_data['center_y'], alpha,
            1-alpha, new_data['avg_width'], alpha,
            1-alpha, new_data['avg_height'], alpha,
            1-alpha, new_data['turnover_rate'], alpha,
            spot_id
        ))

        conn.commit()
        conn.close()

    def _confirm_spot_gone(self, spot: Dict) -> bool:
        """
        Verify that a spot has truly disappeared.
        Check recent detection history to confirm.
        """
        # Get detections near this spot in last 7 days
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=7)

        conn = db.get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT COUNT(*) FROM detections
            WHERE camera_id = ?
            AND timestamp >= ?
            AND timestamp <= ?
            AND ABS(center_x - ?) < 50
            AND ABS(center_y - ?) < 50
        """, (
            spot['camera_id'],
            start_time.isoformat(),
            end_time.isoformat(),
            spot['center_x'],
            spot['center_y']
        ))

        recent_detections = cursor.fetchone()[0]
        conn.close()

        # If very few detections in the last week, spot is probably gone
        return recent_detections < 5

    def update_all_cameras(self):
        """Run discovery update for all cameras that need it."""
        cameras = db.get_active_cameras()

        results_summary = {
            'cameras_checked': 0,
            'cameras_updated': 0,
            'total_new_spots': 0,
            'total_updated_spots': 0,
            'total_deactivated_spots': 0
        }

        for camera in cameras:
            camera_id = camera['camera_id']

            if self.should_rediscover(camera_id):
                results_summary['cameras_checked'] += 1

                try:
                    results = self.discover_and_merge(camera_id)

                    if any([results['new_spots'], results['updated_spots'], results['deactivated_spots']]):
                        results_summary['cameras_updated'] += 1
                        results_summary['total_new_spots'] += len(results['new_spots'])
                        results_summary['total_updated_spots'] += len(results['updated_spots'])
                        results_summary['total_deactivated_spots'] += len(results['deactivated_spots'])

                except Exception as e:
                    logger.error(f"Error updating camera {camera_id}: {e}")

        return results_summary

    def print_statistics(self):
        """Print learning statistics."""
        print(f"\n{'='*60}")
        print("Continuous Learning Statistics")
        print(f"{'='*60}")
        print(f"Discovery runs: {self.stats['discoveries_run']}")
        print(f"New spots found: {self.stats['new_spots_found']}")
        print(f"Spots updated: {self.stats['spots_updated']}")
        print(f"Spots deactivated: {self.stats['spots_deactivated']}")
        print(f"{'='*60}\n")


def test_continuous_learning():
    """Test the continuous learner."""
    db.init_db()

    learner = ContinuousLearner(rediscovery_interval_hours=24)  # Daily rediscovery for testing

    # Get a camera to test
    cameras = db.get_active_cameras()
    if not cameras:
        print("No cameras found")
        return

    camera = cameras[0]
    camera_id = camera['camera_id']

    print(f"Testing continuous learning on camera: {camera['name']}")
    print(f"Should rediscover: {learner.should_rediscover(camera_id)}")

    # Run discovery
    results = learner.discover_and_merge(camera_id)

    print(f"\nResults:")
    print(f"  New spots: {len(results['new_spots'])}")
    print(f"  Updated spots: {len(results['updated_spots'])}")
    print(f"  Deactivated spots: {len(results['deactivated_spots'])}")

    learner.print_statistics()


if __name__ == "__main__":
    test_continuous_learning()
