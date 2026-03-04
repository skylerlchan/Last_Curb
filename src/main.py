"""
Main orchestrator for Last Curb real-time parking detection system.
Coordinates all components: collection, discovery, tracking, and alerting.
"""

import argparse
import time
import logging
from datetime import datetime
from typing import Optional

import config
import db
from yolo_detector import YOLODetector
from image_comparator import ImageComparator
from frame_collector import FrameCollector
from spot_discovery import SpotDiscovery
from occupancy_tracker import OccupancyTracker
from alert_system import AlertSystem
from map_generator import MapGenerator
from camera_selector import seed_from_existing_cameras, list_monitored_cameras

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class LastCurb:
    """
    Main application controller for Last Curb parking system.
    """

    def __init__(self):
        """Initialize Last Curb system."""
        logger.info("Initializing Last Curb parking detection system...")

        # Initialize database
        db.init_db()

        # Create core components
        self.detector = YOLODetector()
        self.comparator = ImageComparator()
        self.alert_system = AlertSystem()
        self.map_generator = MapGenerator()

        # Components that will be initialized as needed
        self.frame_collector: Optional[FrameCollector] = None
        self.spot_discovery: Optional[SpotDiscovery] = None
        self.occupancy_tracker: Optional[OccupancyTracker] = None

        logger.info("System initialized")

    def mode_learn(self, interval_sec: int = None, rounds: int = None):
        """
        Learning mode: Collect frames and log detections.

        Args:
            interval_sec: Seconds between collection rounds
            rounds: If specified, run fixed number of rounds. Otherwise run forever.
        """
        logger.info("="*60)
        logger.info("LEARNING MODE")
        logger.info("="*60)
        logger.info(f"Collecting frames every {interval_sec or config.FRAME_INTERVAL_SEC}s")
        logger.info(f"Learning period: {config.LEARNING_DAYS} days")
        logger.info("Press Ctrl+C to stop")
        logger.info("="*60)

        # Create frame collector
        self.frame_collector = FrameCollector(self.detector)

        # Run collection
        if rounds:
            self.frame_collector.run_n_rounds(rounds, interval_sec)
        else:
            self.frame_collector.run_forever(interval_sec)

    def mode_discover(self, camera_id: Optional[str] = None,
                     eps: float = None, min_samples: int = None,
                     learning_days: int = None):
        """
        Discovery mode: Analyze collected data to find parking spots.

        Args:
            camera_id: Specific camera to process (optional)
            eps: DBSCAN epsilon parameter
            min_samples: DBSCAN min_samples parameter
            learning_days: Days of history to analyze
        """
        logger.info("="*60)
        logger.info("SPOT DISCOVERY MODE")
        logger.info("="*60)

        # Create spot discovery
        self.spot_discovery = SpotDiscovery(
            eps=eps,
            min_samples=min_samples,
            learning_days=learning_days
        )

        # Run discovery
        camera_ids = [camera_id] if camera_id else None
        self.spot_discovery.run(
            camera_ids=camera_ids,
            save_to_db=True,
            generate_visualizations=True
        )

        # Create reference frames for discovered spots
        logger.info("\nCreating reference frames for spots...")
        spots = db.get_all_active_spots()

        for spot in spots:
            self.comparator.create_reference_frame_for_spot(
                spot['id'],
                spot['camera_id']
            )

        logger.info("Discovery complete!")

    def mode_monitor(self, interval_sec: int = None, continuous_learn: bool = False):
        """
        Monitoring mode: Track spot occupancy and send alerts.

        Args:
            interval_sec: Seconds between check cycles
            continuous_learn: If True, also continuously update spot knowledge
        """
        interval_sec = interval_sec or config.FRAME_INTERVAL_SEC

        mode_name = "HYBRID MONITORING + LEARNING" if continuous_learn else "MONITORING MODE"

        logger.info("="*60)
        logger.info(mode_name)
        logger.info("="*60)
        logger.info(f"Checking spots every {interval_sec}s")
        if continuous_learn:
            logger.info("Continuous learning: ENABLED")
            logger.info("  - Spots auto-discovered weekly")
            logger.info("  - Adapts to city changes")
        logger.info("Press Ctrl+C to stop")
        logger.info("="*60)

        # Create occupancy tracker with alert callback
        def alert_callback(spot_id, timestamp):
            self.alert_system.notify_spot_opened(spot_id, timestamp)

        self.occupancy_tracker = OccupancyTracker(
            self.detector,
            self.comparator,
            alert_callback=alert_callback
        )

        # Load spot states and reference frames
        self.occupancy_tracker.load_spot_states()
        self.occupancy_tracker.load_reference_frames()

        # Initialize continuous learner if enabled
        continuous_learner = None
        if continuous_learn:
            from continuous_learner import ContinuousLearner
            continuous_learner = ContinuousLearner(rediscovery_interval_hours=168)  # Weekly
            logger.info("Continuous learner initialized")

        # Get list of cameras to monitor (only those with discovered spots)
        cameras = db.get_cameras_with_spots()

        if not cameras:
            logger.error("No cameras with discovered spots! Run spot discovery first.")
            return

        logger.info(f"Monitoring {len(cameras)} cameras with discovered spots")

        # Main monitoring loop
        try:
            round_num = 0

            while True:
                round_num += 1
                loop_start = time.time()

                logger.info(f"\n{'='*60}")
                logger.info(f"Monitoring round {round_num}")
                logger.info(f"{'='*60}")

                # Process each camera
                for camera in cameras:
                    camera_id = camera['camera_id']

                    try:
                        # Fetch current frame
                        from camera_selector import fetch_camera_image
                        image = fetch_camera_image(camera_id)

                        if image is None:
                            logger.warning(f"Could not fetch image for {camera['name']}")
                            continue

                        # Update tracker
                        timestamp = datetime.utcnow().isoformat()
                        self.occupancy_tracker.update_camera(camera_id, image, timestamp)

                    except Exception as e:
                        logger.error(f"Error processing {camera['name']}: {e}")

                # Generate updated map
                try:
                    self.map_generator.generate_map()
                    self.map_generator.generate_status_json()
                except Exception as e:
                    logger.error(f"Error generating map: {e}")

                # Run continuous learning update (check if rediscovery needed)
                if continuous_learner and round_num % 10 == 0:  # Check every 10 rounds
                    try:
                        summary = continuous_learner.update_all_cameras()

                        if summary['cameras_updated'] > 0:
                            logger.info(f"\n📚 Continuous Learning Update:")
                            logger.info(f"  New spots discovered: {summary['total_new_spots']}")
                            logger.info(f"  Spots updated: {summary['total_updated_spots']}")
                            logger.info(f"  Spots deactivated: {summary['total_deactivated_spots']}")

                            # Reload spots in tracker
                            self.occupancy_tracker.load_spot_states()
                            self.occupancy_tracker.load_reference_frames()

                    except Exception as e:
                        logger.error(f"Continuous learning error: {e}")

                # Print statistics every 10 rounds
                if round_num % 10 == 0:
                    self.occupancy_tracker.print_statistics()
                    self.alert_system.print_statistics()

                    if continuous_learner:
                        continuous_learner.print_statistics()

                    stats = self.map_generator.generate_summary_stats()
                    logger.info(f"\nOpen spots: {stats['open']}/{stats['total_spots']} "
                              f"({stats['open_percentage']:.1f}%)")

                # Sleep until next cycle
                elapsed = time.time() - loop_start
                sleep_time = max(0, interval_sec - elapsed)

                if sleep_time > 0:
                    logger.info(f"Sleeping {sleep_time:.1f}s until next round...\n")
                    time.sleep(sleep_time)

        except KeyboardInterrupt:
            logger.info("\n\nStopping monitor (Ctrl+C pressed)")
            self.occupancy_tracker.print_statistics()
            self.alert_system.print_statistics()

    def mode_status(self):
        """Status mode: Show current system state."""
        logger.info("="*60)
        logger.info("SYSTEM STATUS")
        logger.info("="*60)

        # Camera status
        cameras = db.get_active_cameras()
        logger.info(f"\nActive cameras: {len(cameras)}")

        for cam in cameras:
            logger.info(f"  - {cam['name']} ({cam['area']})")

        # Spot status
        spots = db.get_all_active_spots()
        logger.info(f"\nDiscovered spots: {len(spots)}")

        if spots:
            by_camera = {}
            for spot in spots:
                by_camera.setdefault(spot['camera_id'], []).append(spot)

            for camera_id, camera_spots in by_camera.items():
                camera = db.get_camera(camera_id)
                logger.info(f"  - {camera['name']}: {len(camera_spots)} spots")

        # Current occupancy
        if spots:
            logger.info("\nCurrent occupancy:")

            open_count = 0
            occupied_count = 0
            stale_count = 0

            for spot in spots:
                state = db.get_current_state(spot['id'])

                if state == 'OPEN':
                    open_count += 1
                elif state == 'STALE':
                    stale_count += 1
                else:
                    occupied_count += 1

            logger.info(f"  Open: {open_count}")
            logger.info(f"  Occupied: {occupied_count}")
            logger.info(f"  Stale: {stale_count}")

        logger.info(f"\n{'='*60}")

    def mode_setup(self):
        """Setup mode: Initialize system with cameras."""
        logger.info("="*60)
        logger.info("SYSTEM SETUP")
        logger.info("="*60)

        logger.info("\nSeeding database with known cameras...")
        seed_from_existing_cameras()

        logger.info("\nCurrent monitored cameras:")
        list_monitored_cameras()

        logger.info("\nSetup complete!")
        logger.info("\nNext steps:")
        logger.info("  1. Run learning mode: python main.py --mode learn")
        logger.info(f"  2. Wait {config.LEARNING_DAYS} days (or use shorter learning period for testing)")
        logger.info("  3. Run discovery: python main.py --mode discover")
        logger.info("  4. Start monitoring: python main.py --mode monitor")
        logger.info("\nTip: Use --continuous-learn for adaptive monitoring:")
        logger.info("  python main.py --mode monitor --continuous-learn")
        logger.info("  This continuously adapts to city changes (construction, new spots, etc.)")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Last Curb - Real-time parking spot detection system",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Initial setup
  python main.py --mode setup

  # Learning mode (collect data)
  python main.py --mode learn

  # Learning mode for testing (1 min intervals, 10 rounds)
  python main.py --mode learn --interval 60 --rounds 10

  # Discover spots after learning
  python main.py --mode discover

  # Discover with custom parameters
  python main.py --mode discover --eps 30 --min-samples 15 --days 3

  # Start monitoring
  python main.py --mode monitor

  # Start monitoring with continuous learning (adapts to city changes)
  python main.py --mode monitor --continuous-learn

  # Check system status
  python main.py --mode status
"""
    )

    parser.add_argument(
        '--mode',
        choices=['setup', 'learn', 'discover', 'monitor', 'status'],
        required=True,
        help='Operation mode'
    )

    parser.add_argument(
        '--continuous-learn',
        action='store_true',
        help='Enable continuous learning in monitor mode (adapts to city changes)'
    )

    parser.add_argument(
        '--interval',
        type=int,
        help=f'Seconds between cycles (default: {config.FRAME_INTERVAL_SEC})'
    )

    parser.add_argument(
        '--rounds',
        type=int,
        help='Number of rounds to run (learn mode only, default: run forever)'
    )

    parser.add_argument(
        '--camera',
        type=str,
        help='Specific camera ID to process (discover mode)'
    )

    parser.add_argument(
        '--eps',
        type=float,
        help=f'DBSCAN epsilon parameter (default: {config.DBSCAN_EPS})'
    )

    parser.add_argument(
        '--min-samples',
        type=int,
        help=f'DBSCAN min_samples parameter (default: {config.DBSCAN_MIN_SAMPLES})'
    )

    parser.add_argument(
        '--days',
        type=int,
        help=f'Days of history to analyze (default: {config.LEARNING_DAYS})'
    )

    parser.add_argument(
        '--debug',
        action='store_true',
        help='Enable debug logging'
    )

    args = parser.parse_args()

    # Set debug mode
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
        config.DEBUG = True

    # Create application
    app = LastCurb()

    # Run selected mode
    if args.mode == 'setup':
        app.mode_setup()

    elif args.mode == 'learn':
        app.mode_learn(
            interval_sec=args.interval,
            rounds=args.rounds
        )

    elif args.mode == 'discover':
        app.mode_discover(
            camera_id=args.camera,
            eps=args.eps,
            min_samples=args.min_samples,
            learning_days=args.days
        )

    elif args.mode == 'monitor':
        app.mode_monitor(
            interval_sec=args.interval,
            continuous_learn=args.continuous_learn
        )

    elif args.mode == 'status':
        app.mode_status()


if __name__ == "__main__":
    main()
