"""
File Watcher - Monitor spot_status.json for changes and broadcast via WebSocket
"""
import os
import json
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from datetime import datetime
from typing import Callable, Dict, Optional


class SpotStatusWatcher(FileSystemEventHandler):
    """Watch spot_status.json for changes"""

    def __init__(self, file_path: str, on_change_callback: Callable[[Dict], None]):
        """
        Initialize watcher

        Args:
            file_path: Path to spot_status.json
            on_change_callback: Function to call when file changes
        """
        self.file_path = file_path
        self.on_change_callback = on_change_callback
        self.last_data = self._load_file()
        self.observer = None

    def _load_file(self) -> Optional[Dict]:
        """Load and parse JSON file"""
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r') as f:
                    return json.load(f)
        except Exception as e:
            print(f"Error loading {self.file_path}: {e}")
        return None

    def on_modified(self, event):
        """Handle file modification events"""
        if event.src_path == self.file_path or os.path.basename(event.src_path) == 'spot_status.json':
            print(f"Detected change in spot_status.json at {datetime.now().isoformat()}")
            new_data = self._load_file()

            if new_data and self.last_data:
                changes = self._detect_changes(self.last_data, new_data)
                if changes:
                    self.on_change_callback(changes)

            self.last_data = new_data

    def _detect_changes(self, old_data: Dict, new_data: Dict) -> Dict:
        """
        Detect what changed between old and new data

        Args:
            old_data: Previous spot status
            new_data: New spot status

        Returns:
            Dictionary of changes
        """
        changes = {
            'spot_updates': [],
            'new_spots': [],
            'deactivated_spots': [],
            'timestamp': new_data.get('updated_at', datetime.now().isoformat())
        }

        # Build spot maps by ID
        old_spots_by_id = {}
        for camera in old_data.get('cameras', []):
            for spot in camera.get('spots', []):
                spot_data = {**spot, 'camera': camera}
                old_spots_by_id[spot['spot_id']] = spot_data

        new_spots_by_id = {}
        for camera in new_data.get('cameras', []):
            for spot in camera.get('spots', []):
                spot_data = {**spot, 'camera': camera}
                new_spots_by_id[spot['spot_id']] = spot_data

        # Detect spot updates
        for spot_id, new_spot in new_spots_by_id.items():
            if spot_id in old_spots_by_id:
                old_spot = old_spots_by_id[spot_id]
                # Check if state changed
                if old_spot['state'] != new_spot['state']:
                    changes['spot_updates'].append({
                        'spot_id': spot_id,
                        'camera_id': new_spot['camera']['camera_id'],
                        'camera_name': new_spot['camera']['name'],
                        'old_state': old_spot['state'],
                        'new_state': new_spot['state'],
                        'since': new_spot.get('since'),
                        'latitude': new_spot['camera']['latitude'],
                        'longitude': new_spot['camera']['longitude'],
                        'area': new_spot['camera']['area']
                    })
            else:
                # New spot
                changes['new_spots'].append({
                    'spot_id': spot_id,
                    'camera_id': new_spot['camera']['camera_id'],
                    'camera_name': new_spot['camera']['name'],
                    'state': new_spot['state'],
                    'since': new_spot.get('since'),
                    'latitude': new_spot['camera']['latitude'],
                    'longitude': new_spot['camera']['longitude'],
                    'area': new_spot['camera']['area'],
                    'turnover_rate': new_spot.get('turnover_rate', 0)
                })

        # Detect deactivated spots
        for spot_id in old_spots_by_id:
            if spot_id not in new_spots_by_id:
                changes['deactivated_spots'].append({
                    'spot_id': spot_id,
                    'camera_id': old_spots_by_id[spot_id]['camera']['camera_id']
                })

        return changes

    def start(self):
        """Start watching the file"""
        watch_dir = os.path.dirname(self.file_path)
        if not os.path.exists(watch_dir):
            print(f"Warning: Watch directory {watch_dir} does not exist")
            return

        self.observer = Observer()
        self.observer.schedule(self, watch_dir, recursive=False)
        self.observer.start()
        print(f"Started watching {self.file_path}")

    def stop(self):
        """Stop watching the file"""
        if self.observer:
            self.observer.stop()
            self.observer.join()
            print("Stopped file watcher")
