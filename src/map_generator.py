"""
Interactive map generator for Last Curb parking system.
Creates Folium maps with real-time parking spot status.
"""

import folium
from folium import plugins
import json
from datetime import datetime
from typing import List, Dict
from collections import defaultdict
import base64
import logging

import config
import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class MapGenerator:
    """
    Generates interactive HTML maps showing parking spot status.
    """

    def __init__(self):
        """Initialize map generator."""
        self.map = None

    def get_camera_status(self, camera_id: str) -> Dict:
        """
        Get aggregated status for a camera's parking spots.

        Args:
            camera_id: Camera identifier

        Returns:
            Dict with camera status summary
        """
        spots = db.get_spots_for_camera(camera_id, active_only=True)

        if not spots:
            return None

        # Get current state for each spot
        spot_states = []

        for spot in spots:
            state = db.get_current_state(spot['id'])
            since = db.get_state_since_time(spot['id'])

            spot_states.append({
                'spot_id': spot['id'],
                'state': state or 'OPEN',
                'since': since,
                'center': (spot['center_x'], spot['center_y']),
                'turnover_rate': spot.get('turnover_rate', 0)
            })

        # Count spots by state
        open_count = sum(1 for s in spot_states if s['state'] == 'OPEN')
        occupied_count = sum(1 for s in spot_states if s['state'] == 'OCCUPIED')
        stale_count = sum(1 for s in spot_states if s['state'] == 'STALE')

        # Calculate average turnover
        avg_turnover = sum(s['turnover_rate'] for s in spot_states) / len(spot_states)

        return {
            'camera_id': camera_id,
            'total_spots': len(spots),
            'open': open_count,
            'occupied': occupied_count,
            'stale': stale_count,
            'avg_turnover': avg_turnover,
            'spots': spot_states
        }

    def determine_marker_color(self, camera_status: Dict) -> str:
        """
        Determine marker color based on camera status.

        Args:
            camera_status: Camera status dict

        Returns:
            Color name for marker
        """
        if camera_status['open'] > 0:
            # Has open spots
            return config.COLOR_OPEN_SPOTS

        elif camera_status['stale'] == camera_status['total_spots']:
            # All spots are stale
            return config.COLOR_STALE

        elif camera_status['avg_turnover'] >= config.HIGH_TURNOVER_THRESHOLD:
            # All occupied but high turnover (spots open frequently)
            return config.COLOR_ALL_OCCUPIED_HIGH_TURNOVER

        else:
            # All occupied, low turnover
            return config.COLOR_ALL_OCCUPIED_LOW_TURNOVER

    def create_popup_html(self, camera: Dict, camera_status: Dict) -> str:
        """
        Create HTML content for camera marker popup.

        Args:
            camera: Camera dict from database
            camera_status: Camera status dict

        Returns:
            HTML string for popup
        """
        # Get camera image URL
        image_url = camera.get('image_url', '')

        html = f"""
        <div style="font-family: Arial, sans-serif; width: 400px;">
            <h3 style="margin: 0 0 10px 0;">{camera['name']}</h3>

            <div style="margin: 10px 0;">
                <img src="{image_url}"
                     style="width: 100%; max-width: 400px; border: 2px solid #ccc; border-radius: 5px;"
                     onerror="this.onerror=null; this.src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNDAwIiBoZWlnaHQ9IjMwMCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48cmVjdCB3aWR0aD0iNDAwIiBoZWlnaHQ9IjMwMCIgZmlsbD0iI2VlZSIvPjx0ZXh0IHg9IjUwJSIgeT0iNTAlIiBmb250LWZhbWlseT0iQXJpYWwiIGZvbnQtc2l6ZT0iMTYiIGZpbGw9IiM5OTkiIHRleHQtYW5jaG9yPSJtaWRkbGUiIGR5PSIuM2VtIj5DYW1lcmEgaW1hZ2UgdW5hdmFpbGFibGU8L3RleHQ+PC9zdmc+';"
                     alt="Camera feed">
            </div>

            <p style="margin: 5px 0;">
                <b>Area:</b> {camera['area']}<br>
                <b>Total spots:</b> {camera_status['total_spots']}<br>
                <b>Open:</b> <span style="color: green;">{camera_status['open']}</span><br>
                <b>Occupied:</b> <span style="color: red;">{camera_status['occupied']}</span><br>
                <b>Stale (24h+):</b> <span style="color: gray;">{camera_status['stale']}</span><br>
                <b>Avg turnover:</b> {camera_status['avg_turnover']:.1f}/day
            </p>

            <hr style="margin: 10px 0;">

            <h4 style="margin: 10px 0;">Spot Details:</h4>
            <div style="max-height: 200px; overflow-y: auto;">
        """

        for spot in camera_status['spots']:
            state = spot['state']
            color = {
                'OPEN': 'green',
                'OCCUPIED': 'red',
                'STALE': 'gray'
            }.get(state, 'black')

            # Calculate how long in current state
            if spot['since']:
                try:
                    since_time = datetime.fromisoformat(spot['since'])
                    now = datetime.utcnow()
                    duration = now - since_time

                    hours = duration.total_seconds() / 3600

                    if hours < 1:
                        duration_str = f"{int(duration.total_seconds() / 60)}m"
                    elif hours < 24:
                        duration_str = f"{int(hours)}h"
                    else:
                        duration_str = f"{int(hours / 24)}d"

                except:
                    duration_str = "?"
            else:
                duration_str = "?"

            html += f"""
                <div style="margin: 5px 0; padding: 5px; background-color: #f0f0f0; border-radius: 3px;">
                    <b>Spot {spot['spot_id']}:</b>
                    <span style="color: {color}; font-weight: bold;">{state}</span>
                    ({duration_str})
                </div>
            """

        html += """
            </div>
        </div>
        """

        return html

    def generate_map(self, output_path: str = None) -> str:
        """
        Generate interactive HTML map.

        Args:
            output_path: Path to save HTML file. If None, uses config.MAP_PATH

        Returns:
            Path to generated HTML file
        """
        output_path = output_path or config.MAP_PATH

        logger.info("Generating map...")

        # Create base map
        self.map = folium.Map(
            location=[config.MAP_CENTER_LAT, config.MAP_CENTER_LON],
            zoom_start=config.MAP_ZOOM,
            tiles='OpenStreetMap'
        )

        # Get all active cameras
        cameras = db.get_active_cameras()

        if not cameras:
            logger.warning("No active cameras found")

        marker_count = 0

        for camera in cameras:
            # Get status for this camera
            camera_status = self.get_camera_status(camera['camera_id'])

            if camera_status is None:
                # No spots for this camera
                continue

            # Determine marker color
            color = self.determine_marker_color(camera_status)

            # Create popup HTML
            popup_html = self.create_popup_html(camera, camera_status)

            # Add marker
            folium.Marker(
                location=[camera['latitude'], camera['longitude']],
                popup=folium.Popup(popup_html, max_width=450),
                tooltip=f"{camera['name']} ({camera_status['open']} open)",
                icon=folium.Icon(color=color, icon='info-sign')
            ).add_to(self.map)

            marker_count += 1

        # Add legend
        legend_html = self._create_legend_html()
        self.map.get_root().html.add_child(folium.Element(legend_html))

        # Add refresh meta tag (auto-reload every 5 minutes)
        refresh_html = '<meta http-equiv="refresh" content="300">'
        self.map.get_root().html.add_child(folium.Element(refresh_html))

        # Save map
        self.map.save(str(output_path))

        logger.info(f"Map generated with {marker_count} cameras")
        logger.info(f"Saved to: {output_path}")

        return str(output_path)

    def _create_legend_html(self) -> str:
        """Create HTML for map legend."""
        return """
        <div style="
            position: fixed;
            bottom: 50px;
            left: 50px;
            width: 200px;
            background-color: white;
            border: 2px solid gray;
            border-radius: 5px;
            padding: 10px;
            font-family: Arial, sans-serif;
            font-size: 12px;
            z-index: 9999;
        ">
            <h4 style="margin: 0 0 10px 0;">Legend</h4>
            <div style="margin: 5px 0;">
                <span style="color: green; font-size: 16px;">●</span>
                <b>Green:</b> Open spots available
            </div>
            <div style="margin: 5px 0;">
                <span style="color: orange; font-size: 16px;">●</span>
                <b>Orange:</b> All occupied (high turnover)
            </div>
            <div style="margin: 5px 0;">
                <span style="color: red; font-size: 16px;">●</span>
                <b>Red:</b> All occupied (low turnover)
            </div>
            <div style="margin: 5px 0;">
                <span style="color: gray; font-size: 16px;">●</span>
                <b>Gray:</b> All stale (24h+)
            </div>
        </div>
        """

    def generate_status_json(self, output_path: str = None) -> str:
        """
        Generate JSON file with current spot statuses.
        This can be polled by frontend JavaScript for live updates.

        Args:
            output_path: Path to save JSON file. If None, uses config.SPOT_STATUS_JSON

        Returns:
            Path to generated JSON file
        """
        output_path = output_path or config.SPOT_STATUS_JSON

        logger.info("Generating status JSON...")

        # Get all active cameras
        cameras = db.get_active_cameras()

        camera_data = []

        for camera in cameras:
            camera_status = self.get_camera_status(camera['camera_id'])

            if camera_status is None:
                continue

            camera_data.append({
                'camera_id': camera['camera_id'],
                'name': camera['name'],
                'area': camera['area'],
                'latitude': camera['latitude'],
                'longitude': camera['longitude'],
                'spots': camera_status['spots'],
                'open_count': camera_status['open'],
                'total_count': camera_status['total_spots']
            })

        # Build complete status object
        status = {
            'updated_at': datetime.utcnow().isoformat(),
            'cameras': camera_data
        }

        # Write JSON
        with open(output_path, 'w') as f:
            json.dump(status, f, indent=2)

        logger.info(f"Status JSON saved to: {output_path}")

        return str(output_path)

    def generate_summary_stats(self) -> Dict:
        """
        Generate summary statistics across all cameras.

        Returns:
            Dict with summary stats
        """
        cameras = db.get_active_cameras()

        total_spots = 0
        total_open = 0
        total_occupied = 0
        total_stale = 0

        for camera in cameras:
            camera_status = self.get_camera_status(camera['camera_id'])

            if camera_status:
                total_spots += camera_status['total_spots']
                total_open += camera_status['open']
                total_occupied += camera_status['occupied']
                total_stale += camera_status['stale']

        return {
            'total_cameras': len(cameras),
            'total_spots': total_spots,
            'open': total_open,
            'occupied': total_occupied,
            'stale': total_stale,
            'open_percentage': (total_open / total_spots * 100) if total_spots > 0 else 0
        }


def main():
    """CLI interface for map generator."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Generate interactive parking map"
    )

    parser.add_argument(
        '--output',
        type=str,
        help='Output path for HTML map'
    )

    parser.add_argument(
        '--json',
        action='store_true',
        help='Also generate JSON status file'
    )

    parser.add_argument(
        '--stats',
        action='store_true',
        help='Print summary statistics'
    )

    args = parser.parse_args()

    # Initialize database
    db.init_db()

    # Create generator
    generator = MapGenerator()

    # Generate map
    map_path = generator.generate_map(args.output)
    print(f"Map generated: {map_path}")

    # Generate JSON if requested
    if args.json:
        json_path = generator.generate_status_json()
        print(f"JSON generated: {json_path}")

    # Print statistics if requested
    if args.stats:
        stats = generator.generate_summary_stats()

        print(f"\n{'='*60}")
        print("Summary Statistics")
        print(f"{'='*60}")
        print(f"Total cameras: {stats['total_cameras']}")
        print(f"Total spots: {stats['total_spots']}")
        print(f"Open: {stats['open']} ({stats['open_percentage']:.1f}%)")
        print(f"Occupied: {stats['occupied']}")
        print(f"Stale: {stats['stale']}")
        print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
