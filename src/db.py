"""
Database module for Last Curb parking detection system.
Handles SQLite schema, connections, and data access functions.
"""

import sqlite3
from datetime import datetime
from typing import Optional, List, Dict, Any
from contextlib import contextmanager
import config


def init_db():
    """
    Initialize the database schema if it doesn't exist.
    Creates all necessary tables with proper indexes.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Raw YOLO detections from every frame
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS detections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            camera_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            bbox_x1 REAL NOT NULL,
            bbox_y1 REAL NOT NULL,
            bbox_x2 REAL NOT NULL,
            bbox_y2 REAL NOT NULL,
            center_x REAL NOT NULL,
            center_y REAL NOT NULL,
            confidence REAL NOT NULL,
            frame_path TEXT
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_detections_camera
        ON detections(camera_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_detections_time
        ON detections(timestamp)
    """)

    # Discovered parking spots
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS spots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            camera_id TEXT NOT NULL,
            center_x REAL NOT NULL,
            center_y REAL NOT NULL,
            avg_bbox_w REAL,
            avg_bbox_h REAL,
            discovered_at TEXT NOT NULL,
            turnover_rate REAL,
            is_active INTEGER DEFAULT 1
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_spots_camera
        ON spots(camera_id)
    """)

    # Per-spot occupancy observations
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spot_id INTEGER NOT NULL REFERENCES spots(id),
            timestamp TEXT NOT NULL,
            is_occupied INTEGER NOT NULL,
            yolo_confidence REAL,
            ssim_score REAL,
            UNIQUE(spot_id, timestamp)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_obs_spot
        ON observations(spot_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_obs_time
        ON observations(timestamp)
    """)

    # State transition log
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS state_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spot_id INTEGER NOT NULL REFERENCES spots(id),
            old_state TEXT,
            new_state TEXT NOT NULL,
            changed_at TEXT NOT NULL,
            notified INTEGER DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_state_spot
        ON state_log(spot_id)
    """)

    # Reference empty frames per spot
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS reference_frames (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spot_id INTEGER NOT NULL REFERENCES spots(id),
            frame_path TEXT NOT NULL,
            crop_x1 INTEGER,
            crop_y1 INTEGER,
            crop_x2 INTEGER,
            crop_y2 INTEGER,
            captured_at TEXT NOT NULL
        )
    """)

    # Monitored cameras metadata
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS monitored_cameras (
            camera_id TEXT PRIMARY KEY,
            name TEXT,
            latitude REAL,
            longitude REAL,
            area TEXT,
            image_url TEXT,
            added_at TEXT NOT NULL,
            is_active INTEGER DEFAULT 1
        )
    """)

    conn.commit()
    conn.close()
    print(f"Database initialized at {config.DB_PATH}")


def get_connection() -> sqlite3.Connection:
    """
    Get a database connection with WAL mode enabled for concurrent access.
    WAL mode allows simultaneous reads and writes.
    """
    conn = sqlite3.Connection(config.DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row  # Access columns by name
    return conn


@contextmanager
def get_cursor():
    """Context manager for database operations."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        yield cursor
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()


# ============================================================================
# Detection Functions
# ============================================================================

def insert_detection(camera_id: str, timestamp: str, detection: Dict[str, Any],
                    frame_path: Optional[str] = None) -> int:
    """
    Insert a YOLO detection into the database.

    Args:
        camera_id: Camera identifier
        timestamp: ISO 8601 timestamp
        detection: Dict with keys 'bbox', 'center', 'confidence'
        frame_path: Path to the saved frame image

    Returns:
        ID of inserted detection
    """
    with get_cursor() as cursor:
        cursor.execute("""
            INSERT INTO detections
            (camera_id, timestamp, bbox_x1, bbox_y1, bbox_x2, bbox_y2,
             center_x, center_y, confidence, frame_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            camera_id,
            timestamp,
            detection['bbox'][0],
            detection['bbox'][1],
            detection['bbox'][2],
            detection['bbox'][3],
            detection['center'][0],
            detection['center'][1],
            detection['confidence'],
            frame_path
        ))
        return cursor.lastrowid


def get_detections_in_timerange(camera_id: str, start_time: str,
                                end_time: str) -> List[Dict[str, Any]]:
    """Get all detections for a camera within a time range."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM detections
            WHERE camera_id = ? AND timestamp >= ? AND timestamp <= ?
            ORDER BY timestamp
        """, (camera_id, start_time, end_time))
        return [dict(row) for row in cursor.fetchall()]


# ============================================================================
# Spot Functions
# ============================================================================

def insert_spot(camera_id: str, center_x: float, center_y: float,
                avg_bbox_w: float, avg_bbox_h: float,
                turnover_rate: float) -> int:
    """
    Insert a discovered parking spot.

    Returns:
        ID of inserted spot
    """
    timestamp = datetime.utcnow().isoformat()
    with get_cursor() as cursor:
        cursor.execute("""
            INSERT INTO spots
            (camera_id, center_x, center_y, avg_bbox_w, avg_bbox_h,
             discovered_at, turnover_rate)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (camera_id, center_x, center_y, avg_bbox_w, avg_bbox_h,
              timestamp, turnover_rate))
        return cursor.lastrowid


def get_spot_by_id(spot_id: int) -> Optional[Dict[str, Any]]:
    """Get a spot by its ID."""
    with get_cursor() as cursor:
        cursor.execute("SELECT * FROM spots WHERE id = ?", (spot_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_spots_for_camera(camera_id: str, active_only: bool = True) -> List[Dict[str, Any]]:
    """Get all spots for a specific camera."""
    with get_cursor() as cursor:
        if active_only:
            cursor.execute("""
                SELECT * FROM spots
                WHERE camera_id = ? AND is_active = 1
            """, (camera_id,))
        else:
            cursor.execute("""
                SELECT * FROM spots
                WHERE camera_id = ?
            """, (camera_id,))
        return [dict(row) for row in cursor.fetchall()]


def get_all_active_spots() -> List[Dict[str, Any]]:
    """Get all active spots across all cameras."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM spots WHERE is_active = 1
        """)
        return [dict(row) for row in cursor.fetchall()]


def deactivate_spot(spot_id: int):
    """Mark a spot as inactive."""
    with get_cursor() as cursor:
        cursor.execute("""
            UPDATE spots SET is_active = 0 WHERE id = ?
        """, (spot_id,))


# ============================================================================
# Observation Functions
# ============================================================================

def insert_observation(spot_id: int, timestamp: str, is_occupied: bool,
                      yolo_confidence: Optional[float] = None,
                      ssim_score: Optional[float] = None):
    """Insert an occupancy observation for a spot."""
    with get_cursor() as cursor:
        try:
            cursor.execute("""
                INSERT INTO observations
                (spot_id, timestamp, is_occupied, yolo_confidence, ssim_score)
                VALUES (?, ?, ?, ?, ?)
            """, (spot_id, timestamp, int(is_occupied), yolo_confidence, ssim_score))
        except sqlite3.IntegrityError:
            # Duplicate timestamp for this spot, update instead
            cursor.execute("""
                UPDATE observations
                SET is_occupied = ?, yolo_confidence = ?, ssim_score = ?
                WHERE spot_id = ? AND timestamp = ?
            """, (int(is_occupied), yolo_confidence, ssim_score, spot_id, timestamp))


def get_latest_observation(spot_id: int) -> Optional[Dict[str, Any]]:
    """Get the most recent observation for a spot."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM observations
            WHERE spot_id = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """, (spot_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_observations_in_timerange(spot_id: int, start_time: str,
                                 end_time: str) -> List[Dict[str, Any]]:
    """Get observations for a spot within a time range."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM observations
            WHERE spot_id = ? AND timestamp >= ? AND timestamp <= ?
            ORDER BY timestamp
        """, (spot_id, start_time, end_time))
        return [dict(row) for row in cursor.fetchall()]


# ============================================================================
# State Log Functions
# ============================================================================

def log_state_change(spot_id: int, old_state: Optional[str],
                    new_state: str, timestamp: str, notified: bool = False):
    """Log a state transition for a spot."""
    with get_cursor() as cursor:
        cursor.execute("""
            INSERT INTO state_log
            (spot_id, old_state, new_state, changed_at, notified)
            VALUES (?, ?, ?, ?, ?)
        """, (spot_id, old_state, new_state, timestamp, int(notified)))


def get_current_state(spot_id: int) -> Optional[str]:
    """Get the current state of a spot from state_log."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT new_state FROM state_log
            WHERE spot_id = ?
            ORDER BY changed_at DESC
            LIMIT 1
        """, (spot_id,))
        row = cursor.fetchone()
        return row['new_state'] if row else None


def get_state_since_time(spot_id: int) -> Optional[str]:
    """Get the timestamp when the spot entered its current state."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT changed_at FROM state_log
            WHERE spot_id = ?
            ORDER BY changed_at DESC
            LIMIT 1
        """, (spot_id,))
        row = cursor.fetchone()
        return row['changed_at'] if row else None


# ============================================================================
# Reference Frame Functions
# ============================================================================

def insert_reference_frame(spot_id: int, frame_path: str,
                          crop_coords: tuple, captured_at: str):
    """Insert a reference empty frame for a spot."""
    with get_cursor() as cursor:
        cursor.execute("""
            INSERT INTO reference_frames
            (spot_id, frame_path, crop_x1, crop_y1, crop_x2, crop_y2, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (spot_id, frame_path, *crop_coords, captured_at))


def get_reference_frame(spot_id: int) -> Optional[Dict[str, Any]]:
    """Get the reference empty frame for a spot."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM reference_frames
            WHERE spot_id = ?
            ORDER BY captured_at DESC
            LIMIT 1
        """, (spot_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


# ============================================================================
# Camera Functions
# ============================================================================

def add_monitored_camera(camera_id: str, name: str, latitude: float,
                        longitude: float, area: str, image_url: str = None):
    """Add a camera to the monitored cameras list."""
    timestamp = datetime.utcnow().isoformat()
    with get_cursor() as cursor:
        try:
            cursor.execute("""
                INSERT INTO monitored_cameras
                (camera_id, name, latitude, longitude, area, image_url, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (camera_id, name, latitude, longitude, area, image_url, timestamp))
        except sqlite3.IntegrityError:
            # Camera already exists, update it
            cursor.execute("""
                UPDATE monitored_cameras
                SET name = ?, latitude = ?, longitude = ?, area = ?, image_url = ?
                WHERE camera_id = ?
            """, (name, latitude, longitude, area, image_url, camera_id))


def get_active_cameras() -> List[Dict[str, Any]]:
    """Get all active monitored cameras."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM monitored_cameras WHERE is_active = 1
        """)
        return [dict(row) for row in cursor.fetchall()]


def get_cameras_with_spots() -> List[Dict[str, Any]]:
    """Get only cameras that have discovered spots."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT DISTINCT mc.*
            FROM monitored_cameras mc
            INNER JOIN spots s ON mc.camera_id = s.camera_id
            WHERE mc.is_active = 1 AND s.is_active = 1
        """)
        return [dict(row) for row in cursor.fetchall()]


def get_camera(camera_id: str) -> Optional[Dict[str, Any]]:
    """Get camera metadata by ID."""
    with get_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM monitored_cameras WHERE camera_id = ?
        """, (camera_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def deactivate_camera(camera_id: str):
    """Mark a camera as inactive."""
    with get_cursor() as cursor:
        cursor.execute("""
            UPDATE monitored_cameras SET is_active = 0 WHERE camera_id = ?
        """, (camera_id,))


# ============================================================================
# Cleanup Functions
# ============================================================================

def cleanup_old_detections(days_to_keep: int = config.FRAME_RETENTION_DAYS):
    """Delete detections older than specified days."""
    cutoff_date = datetime.utcnow()
    cutoff_date = cutoff_date.replace(day=cutoff_date.day - days_to_keep)
    cutoff_iso = cutoff_date.isoformat()

    with get_cursor() as cursor:
        cursor.execute("""
            DELETE FROM detections WHERE timestamp < ?
        """, (cutoff_iso,))
        deleted = cursor.rowcount

    return deleted
