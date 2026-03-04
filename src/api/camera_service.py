"""
Camera Service - Image proxy, caching, and overlay generation
"""
import requests
import sqlite3
import io
import os
from datetime import datetime, timedelta
from PIL import Image, ImageDraw
from functools import lru_cache
from typing import Optional, Tuple


# LRU cache for camera images (max 50 images)
@lru_cache(maxsize=50)
def _fetch_camera_image_cached(camera_id: str, cache_key: str) -> Optional[bytes]:
    """
    Fetch camera image with caching
    Cache key includes timestamp to enable time-based cache invalidation

    Args:
        camera_id: Camera UUID
        cache_key: Cache key (includes timestamp for invalidation)

    Returns:
        Image bytes or None
    """
    url = f"https://webcams.nyctmc.org/api/cameras/{camera_id}/image"

    try:
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            return response.content
        return None
    except Exception as e:
        print(f"Error fetching camera {camera_id}: {e}")
        return None


def get_camera_image(camera_id: str) -> Optional[bytes]:
    """
    Get camera image with 30-second caching

    Args:
        camera_id: Camera UUID

    Returns:
        JPEG image bytes or None
    """
    # Create cache key with 30-second granularity
    current_time = datetime.now()
    cache_timestamp = current_time.replace(second=current_time.second // 30 * 30, microsecond=0)
    cache_key = cache_timestamp.isoformat()

    return _fetch_camera_image_cached(camera_id, cache_key)


def get_db_path():
    """Get the path to the database"""
    api_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(api_dir))
    return os.path.join(project_root, 'data', 'lastcurb.db')


def get_spot_overlay_image(camera_id: str, spot_id: Optional[int] = None) -> Optional[bytes]:
    """
    Get camera image with parking spot(s) highlighted

    Args:
        camera_id: Camera UUID
        spot_id: Specific spot to highlight (optional, highlights all if None)

    Returns:
        JPEG image with overlay or None
    """
    # Fetch base image
    image_bytes = get_camera_image(camera_id)
    if not image_bytes:
        return None

    try:
        # Open image
        image = Image.open(io.BytesIO(image_bytes))
        draw = ImageDraw.Draw(image)

        # Query spots for this camera
        db_path = get_db_path()
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        if spot_id:
            # Single spot
            cursor.execute("""
                SELECT s.id, s.center_x, s.center_y, s.avg_bbox_w, s.avg_bbox_h,
                       (SELECT new_state FROM state_log WHERE spot_id = s.id ORDER BY changed_at DESC LIMIT 1) as state
                FROM spots s
                WHERE s.id = ? AND s.camera_id = ? AND s.is_active = 1
            """, (spot_id, camera_id))
        else:
            # All spots for this camera
            cursor.execute("""
                SELECT s.id, s.center_x, s.center_y, s.avg_bbox_w, s.avg_bbox_h,
                       (SELECT new_state FROM state_log WHERE spot_id = s.id ORDER BY changed_at DESC LIMIT 1) as state
                FROM spots s
                WHERE s.camera_id = ? AND s.is_active = 1
            """, (camera_id,))

        spots = cursor.fetchall()
        conn.close()

        # Draw boxes for each spot
        for spot in spots:
            center_x, center_y = spot['center_x'], spot['center_y']
            width, height = spot['avg_bbox_w'], spot['avg_bbox_h']
            state = spot['state'] or 'UNKNOWN'

            # Calculate bounding box
            x1 = int(center_x - width / 2)
            y1 = int(center_y - height / 2)
            x2 = int(center_x + width / 2)
            y2 = int(center_y + height / 2)

            # Color based on state
            color_map = {
                'OPEN': '#00D084',     # Green
                'OCCUPIED': '#FF3B30', # Red
                'STALE': '#999999',    # Gray
                'UNKNOWN': '#FFB800'   # Amber
            }
            color = color_map.get(state, '#FFB800')

            # Draw rectangle
            draw.rectangle([x1, y1, x2, y2], outline=color, width=3)

            # Draw center point
            circle_radius = 5
            draw.ellipse([center_x - circle_radius, center_y - circle_radius,
                         center_x + circle_radius, center_y + circle_radius],
                        fill=color, outline='white', width=2)

            # Draw label
            label = f"#{spot['id']} {state}"
            # Note: PIL doesn't have easy text with background, so we'll just draw text
            draw.text((x1, y1 - 20), label, fill=color)

        # Convert back to bytes
        output = io.BytesIO()
        image.save(output, format='JPEG', quality=85)
        return output.getvalue()

    except Exception as e:
        print(f"Error creating overlay for camera {camera_id}: {e}")
        return image_bytes  # Return original image on error


def get_camera_info(camera_id: str) -> Optional[dict]:
    """
    Get camera metadata from database

    Args:
        camera_id: Camera UUID

    Returns:
        Camera info dictionary or None
    """
    db_path = get_db_path()

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        cursor.execute("""
            SELECT camera_id, name, latitude, longitude, area, image_url, is_active
            FROM monitored_cameras
            WHERE camera_id = ?
        """, (camera_id,))

        row = cursor.fetchone()
        conn.close()

        if row:
            return dict(row)
        return None

    except Exception as e:
        print(f"Error fetching camera info {camera_id}: {e}")
        return None
