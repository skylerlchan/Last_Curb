"""
Spot Service - Business logic for querying and processing parking spot data
"""
import sqlite3
import json
import os
from datetime import datetime, timedelta
from math import radians, cos, sin, asin, sqrt
from typing import List, Dict, Optional


def haversine(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """
    Calculate the great circle distance between two points on Earth (in meters)

    Args:
        lon1, lat1: First point coordinates
        lon2, lat2: Second point coordinates

    Returns:
        Distance in meters
    """
    # Convert decimal degrees to radians
    lon1, lat1, lon2, lat2 = map(radians, [lon1, lat1, lon2, lat2])

    # Haversine formula
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a))
    r = 6371000  # Radius of earth in meters
    return c * r


def get_db_path():
    """Get the path to the database"""
    # Assuming API is in src/api/ and database is in data/
    api_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(api_dir))
    return os.path.join(project_root, 'data', 'lastcurb.db')


def get_spot_status_path():
    """Get the path to spot_status.json"""
    api_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(api_dir))
    return os.path.join(project_root, 'output', 'spot_status.json')


def get_all_spots(user_lat: Optional[float] = None, user_lon: Optional[float] = None,
                  radius_meters: Optional[int] = None) -> Dict:
    """
    Get all active parking spots with current status

    Args:
        user_lat: User's latitude (optional, for distance calculation)
        user_lon: User's longitude (optional, for distance calculation)
        radius_meters: Filter spots within this radius (optional, requires user location)

    Returns:
        Dictionary with spots array and metadata
    """
    db_path = get_db_path()

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Query spots with camera info and latest state
        query = """
        SELECT
            s.id,
            s.camera_id,
            s.center_x,
            s.center_y,
            s.avg_bbox_w,
            s.avg_bbox_h,
            s.turnover_rate,
            s.discovered_at,
            c.name as camera_name,
            c.latitude,
            c.longitude,
            c.area,
            c.image_url
        FROM spots s
        JOIN monitored_cameras c ON s.camera_id = c.camera_id
        WHERE s.is_active = 1 AND c.is_active = 1
        ORDER BY s.id
        """

        cursor.execute(query)
        spots_data = cursor.fetchall()

        spots = []
        for row in spots_data:
            # Get latest state from state_log
            cursor.execute("""
                SELECT new_state, changed_at
                FROM state_log
                WHERE spot_id = ?
                ORDER BY changed_at DESC
                LIMIT 1
            """, (row['id'],))

            state_row = cursor.fetchone()
            current_state = state_row['new_state'] if state_row else 'UNKNOWN'
            since = state_row['changed_at'] if state_row else row['discovered_at']

            # Calculate distance if user location provided
            distance_meters = None
            if user_lat is not None and user_lon is not None:
                distance_meters = haversine(user_lon, user_lat, row['longitude'], row['latitude'])

            # Filter by radius if specified
            if radius_meters and distance_meters and distance_meters > radius_meters:
                continue

            # Calculate duration in current state
            since_dt = datetime.fromisoformat(since.replace('Z', '+00:00'))
            duration_minutes = int((datetime.now() - since_dt).total_seconds() / 60)

            spot = {
                'id': row['id'],
                'camera_id': row['camera_id'],
                'camera_name': row['camera_name'],
                'area': row['area'],
                'latitude': row['latitude'],
                'longitude': row['longitude'],
                'state': current_state,
                'since': since,
                'turnover_rate': round(row['turnover_rate'], 2) if row['turnover_rate'] else 0,
                'duration_minutes': duration_minutes,
                'center': [row['center_x'], row['center_y']],
                'bbox': [row['avg_bbox_w'], row['avg_bbox_h']]
            }

            if distance_meters is not None:
                spot['distance_meters'] = int(distance_meters)

            spots.append(spot)

        # Sort by distance if user location provided
        if user_lat is not None and user_lon is not None:
            spots.sort(key=lambda x: x.get('distance_meters', float('inf')))

        conn.close()

        return {
            'spots': spots,
            'updated_at': datetime.now().isoformat(),
            'total_count': len(spots),
            'open_count': sum(1 for s in spots if s['state'] == 'OPEN')
        }

    except Exception as e:
        print(f"Error fetching spots: {e}")
        return {'spots': [], 'updated_at': datetime.now().isoformat(), 'error': str(e)}


def get_spot_by_id(spot_id: int) -> Optional[Dict]:
    """
    Get detailed information about a specific spot

    Args:
        spot_id: Spot ID

    Returns:
        Spot details including historical data
    """
    db_path = get_db_path()

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Get spot details
        cursor.execute("""
            SELECT
                s.*,
                c.name as camera_name,
                c.latitude,
                c.longitude,
                c.area,
                c.image_url
            FROM spots s
            JOIN monitored_cameras c ON s.camera_id = c.camera_id
            WHERE s.id = ?
        """, (spot_id,))

        row = cursor.fetchone()
        if not row:
            conn.close()
            return None

        # Get state history (last 24 hours)
        cursor.execute("""
            SELECT old_state, new_state, changed_at
            FROM state_log
            WHERE spot_id = ? AND changed_at >= datetime('now', '-1 day')
            ORDER BY changed_at DESC
            LIMIT 50
        """, (spot_id,))

        state_history = [dict(h) for h in cursor.fetchall()]

        # Get recent observations
        cursor.execute("""
            SELECT timestamp, is_occupied, yolo_confidence, ssim_score
            FROM observations
            WHERE spot_id = ? AND timestamp >= datetime('now', '-6 hours')
            ORDER BY timestamp DESC
            LIMIT 100
        """, (spot_id,))

        observations = [dict(o) for o in cursor.fetchall()]

        # Calculate occupancy rate (last 24 hours)
        cursor.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN is_occupied = 1 THEN 1 ELSE 0 END) as occupied
            FROM observations
            WHERE spot_id = ? AND timestamp >= datetime('now', '-1 day')
        """, (spot_id,))

        stats = cursor.fetchone()
        occupancy_rate = (stats['occupied'] / stats['total'] * 100) if stats['total'] > 0 else 0

        conn.close()

        # Build response
        current_state = state_history[0]['new_state'] if state_history else 'UNKNOWN'
        since = state_history[0]['changed_at'] if state_history else row['discovered_at']
        since_dt = datetime.fromisoformat(since.replace('Z', '+00:00'))
        duration_minutes = int((datetime.now() - since_dt).total_seconds() / 60)

        return {
            'id': row['id'],
            'camera_id': row['camera_id'],
            'camera_name': row['camera_name'],
            'area': row['area'],
            'latitude': row['latitude'],
            'longitude': row['longitude'],
            'state': current_state,
            'since': since,
            'duration_minutes': duration_minutes,
            'turnover_rate': round(row['turnover_rate'], 2) if row['turnover_rate'] else 0,
            'center': [row['center_x'], row['center_y']],
            'bbox': [row['avg_bbox_width'], row['avg_bbox_height']],
            'occupancy_rate_24h': round(occupancy_rate, 1),
            'state_history': state_history[:10],  # Last 10 state changes
            'observations_count': len(observations),
            'discovered_at': row['discovered_at']
        }

    except Exception as e:
        print(f"Error fetching spot {spot_id}: {e}")
        return None


def get_system_stats() -> Dict:
    """
    Get system-wide statistics

    Returns:
        Dictionary with system stats
    """
    db_path = get_db_path()

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Count spots by state
        cursor.execute("""
            SELECT
                (SELECT COUNT(*) FROM spots WHERE is_active = 1) as total_spots,
                (SELECT COUNT(DISTINCT camera_id) FROM spots WHERE is_active = 1) as monitored_cameras,
                (SELECT COUNT(*) FROM detections WHERE timestamp >= datetime('now', '-1 day')) as detections_24h,
                (SELECT COUNT(*) FROM observations WHERE timestamp >= datetime('now', '-1 day')) as observations_24h
        """)

        stats = dict(cursor.fetchone())

        # Get state counts
        cursor.execute("""
            SELECT s.id,
                   (SELECT new_state FROM state_log WHERE spot_id = s.id ORDER BY changed_at DESC LIMIT 1) as state
            FROM spots s
            WHERE s.is_active = 1
        """)

        states = [row['state'] for row in cursor.fetchall()]
        state_counts = {
            'OPEN': states.count('OPEN'),
            'OCCUPIED': states.count('OCCUPIED'),
            'STALE': states.count('STALE'),
            'UNKNOWN': states.count(None)
        }

        # Average turnover
        cursor.execute("SELECT AVG(turnover_rate) as avg_turnover FROM spots WHERE is_active = 1")
        avg_turnover = cursor.fetchone()['avg_turnover'] or 0

        conn.close()

        return {
            'total_spots': stats['total_spots'],
            'monitored_cameras': stats['monitored_cameras'],
            'detections_24h': stats['detections_24h'],
            'observations_24h': stats['observations_24h'],
            'state_counts': state_counts,
            'avg_turnover_rate': round(avg_turnover, 2),
            'updated_at': datetime.now().isoformat()
        }

    except Exception as e:
        print(f"Error fetching stats: {e}")
        return {'error': str(e)}
