"""
Camera selector utility for Last Curb parking system.
Helps filter NYC traffic cameras to find ones with curbside parking views.
"""

import pandas as pd
import requests
import cv2
import numpy as np
from io import BytesIO
from typing import List, Dict, Optional
import config
import db


def load_camera_list() -> pd.DataFrame:
    """Load the NYC camera list from CSV."""
    try:
        cameras_df = pd.read_csv(config.CAMERA_CSV, encoding='utf-8')
    except UnicodeDecodeError:
        # Try with latin-1 encoding if utf-8 fails
        cameras_df = pd.read_csv(config.CAMERA_CSV, encoding='latin-1')
    print(f"Loaded {len(cameras_df)} cameras from {config.CAMERA_CSV}")
    return cameras_df


def filter_online_cameras(cameras_df: pd.DataFrame) -> pd.DataFrame:
    """Filter to only online cameras."""
    if 'isOnline' in cameras_df.columns:
        online = cameras_df[cameras_df['isOnline'] == True].copy()
    else:
        # If no isOnline column, assume all are online
        online = cameras_df.copy()

    print(f"Found {len(online)} online cameras")
    return online


def filter_by_area(cameras_df: pd.DataFrame, areas: List[str]) -> pd.DataFrame:
    """
    Filter cameras by area/borough.

    Args:
        cameras_df: Camera dataframe
        areas: List of area names (e.g., ['Manhattan', 'Brooklyn'])
    """
    if 'area' in cameras_df.columns:
        filtered = cameras_df[cameras_df['area'].isin(areas)].copy()
    elif 'borough' in cameras_df.columns:
        filtered = cameras_df[cameras_df['borough'].isin(areas)].copy()
    else:
        print("Warning: No area/borough column found, returning all cameras")
        return cameras_df

    print(f"Filtered to {len(filtered)} cameras in areas: {areas}")
    return filtered


def fetch_camera_image(camera_id: str) -> Optional[np.ndarray]:
    """
    Fetch current image from a camera.

    Args:
        camera_id: Camera identifier

    Returns:
        Image as numpy array, or None if fetch failed
    """
    url = config.CAMERA_IMAGE_TEMPLATE.format(camera_id=camera_id)

    try:
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            print(f"Failed to fetch {camera_id}: HTTP {response.status_code}")
            return None

        img_bytes = np.frombuffer(BytesIO(response.content).read(), np.uint8)
        image = cv2.imdecode(img_bytes, cv2.IMREAD_COLOR)

        if image is None:
            print(f"Failed to decode image for {camera_id}")
            return None

        return image

    except Exception as e:
        print(f"Error fetching {camera_id}: {e}")
        return None


def preview_camera_interactive(camera_row: pd.Series) -> bool:
    """
    Show a camera image and ask user if it has curbside parking.

    Args:
        camera_row: Row from cameras dataframe

    Returns:
        True if user marks as having curbside parking, False otherwise
    """
    camera_id = camera_row.get('uuid', camera_row.get('id', camera_row.get('camera_id')))
    name = camera_row.get('name', 'Unknown')

    print(f"\n{'='*60}")
    print(f"Camera: {name}")
    print(f"ID: {camera_id}")
    if 'area' in camera_row:
        print(f"Area: {camera_row['area']}")
    print(f"{'='*60}")

    # Fetch image
    image = fetch_camera_image(camera_id)

    if image is None:
        print("Could not fetch image for this camera.")
        response = input("Skip this camera? (y/n): ").strip().lower()
        return response != 'y'

    # Display image
    h, w = image.shape[:2]
    scale = 800 / w
    resized = cv2.resize(image, (800, int(h * scale)))

    cv2.imshow(f"Camera: {name}", resized)
    print("\nLook at the image window.")
    print("Does this camera show CURBSIDE PARKING?")
    print("  y = Yes, has curbside parking (add to monitoring)")
    print("  n = No, skip this camera")
    print("  q = Quit selection process")

    while True:
        key = cv2.waitKey(0) & 0xFF

        if key == ord('y'):
            cv2.destroyAllWindows()
            return True
        elif key == ord('n'):
            cv2.destroyAllWindows()
            return False
        elif key == ord('q'):
            cv2.destroyAllWindows()
            raise KeyboardInterrupt("User quit selection")
        else:
            print("Press 'y' (yes), 'n' (no), or 'q' (quit)")


def select_cameras_interactive(cameras_df: pd.DataFrame, max_cameras: int = None):
    """
    Interactively select cameras with curbside parking views.

    Args:
        cameras_df: Dataframe of cameras to review
        max_cameras: Optional limit on how many to review
    """
    db.init_db()

    selected = []
    count = 0

    print(f"\nStarting interactive camera selection...")
    print(f"Will review {len(cameras_df)} cameras")

    if max_cameras:
        cameras_df = cameras_df.head(max_cameras)

    for idx, row in cameras_df.iterrows():
        count += 1

        try:
            has_parking = preview_camera_interactive(row)

            if has_parking:
                camera_id = row.get('uuid', row.get('id', row.get('camera_id')))
                name = row.get('name', 'Unknown')
                lat = row.get('latitude', row.get('lat', 0))
                lon = row.get('longitude', row.get('lon', 0))
                area = row.get('area', row.get('borough', 'Unknown'))

                # Add to database
                db.add_monitored_camera(camera_id, name, lat, lon, area)
                selected.append(camera_id)
                print(f"✅ Added camera: {name}")

        except KeyboardInterrupt:
            print("\n\nSelection process stopped by user.")
            break

    print(f"\n{'='*60}")
    print(f"Selection complete!")
    print(f"Reviewed: {count} cameras")
    print(f"Selected: {len(selected)} cameras with curbside parking")
    print(f"{'='*60}")

    return selected


def seed_from_existing_cameras():
    """
    Seed the monitored_cameras table with cameras from auto_map_checker.py.
    These are known-good cameras that were manually verified.
    """
    # Camera IDs from the original auto_map_checker.py
    known_cameras = [
        "0ff11926-cf14-4c95-92da-43977bd9e2da",  # Broadway @ 45 St
        "da7c87c3-0a74-41c0-8f2e-0c511f12f3cb",  # 1 Av @ 42 St
        "f2c5b42f-38a8-43e9-af28-f7a7b20def81",  # 5 Av @ W 34 St
        "8af4f67d-7b9d-455e-b533-bc3d0a0c1e3c",  # Park Av South @ E 17 St
        "5c9bb759-1d4a-4e48-841b-3e3f3aeed5b5",  # 2 Av @ E Houston St
        "a0dd2f16-84c9-4e93-b3f7-7c3e2c0b0d7f",  # 9 Av @ W 14 St
    ]

    db.init_db()

    # Load camera list to get metadata
    cameras_df = load_camera_list()

    added = 0
    for camera_id in known_cameras:
        # Find camera in dataframe (column might be 'uuid', 'id', or 'camera_id')
        camera_row = cameras_df[
            (cameras_df.get('uuid', pd.Series(dtype=str)) == camera_id) |
            (cameras_df.get('id', pd.Series(dtype=str)) == camera_id) |
            (cameras_df.get('camera_id', pd.Series(dtype=str)) == camera_id)
        ]

        if len(camera_row) > 0:
            row = camera_row.iloc[0]
            name = row.get('name', 'Unknown')
            lat = row.get('latitude', row.get('lat', 0))
            lon = row.get('longitude', row.get('lon', 0))
            area = row.get('area', row.get('borough', 'Manhattan'))

            db.add_monitored_camera(camera_id, name, lat, lon, area)
            print(f"✅ Added: {name}")
            added += 1
        else:
            print(f"⚠️  Camera {camera_id} not found in camera list")

    print(f"\nSeeded {added} known cameras")


def list_monitored_cameras():
    """Print all currently monitored cameras."""
    cameras = db.get_active_cameras()

    if not cameras:
        print("No cameras are currently being monitored.")
        return

    print(f"\n{'='*60}")
    print(f"Monitored Cameras ({len(cameras)})")
    print(f"{'='*60}")

    for cam in cameras:
        print(f"\nID: {cam['camera_id']}")
        print(f"Name: {cam['name']}")
        print(f"Area: {cam['area']}")
        print(f"Location: ({cam['latitude']}, {cam['longitude']})")
        print(f"Added: {cam['added_at']}")


def main():
    """CLI interface for camera selection."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Select NYC traffic cameras with curbside parking views"
    )

    parser.add_argument(
        '--seed',
        action='store_true',
        help='Seed database with known good cameras from auto_map_checker.py'
    )

    parser.add_argument(
        '--interactive',
        action='store_true',
        help='Interactively review and select cameras'
    )

    parser.add_argument(
        '--list',
        action='store_true',
        help='List currently monitored cameras'
    )

    parser.add_argument(
        '--area',
        nargs='+',
        help='Filter to specific areas (e.g., --area Manhattan Brooklyn)'
    )

    parser.add_argument(
        '--max',
        type=int,
        help='Maximum number of cameras to review in interactive mode'
    )

    args = parser.parse_args()

    if args.seed:
        print("Seeding database with known cameras...")
        seed_from_existing_cameras()

    if args.list:
        list_monitored_cameras()

    if args.interactive:
        cameras_df = load_camera_list()
        cameras_df = filter_online_cameras(cameras_df)

        if args.area:
            cameras_df = filter_by_area(cameras_df, args.area)

        select_cameras_interactive(cameras_df, max_cameras=args.max)


if __name__ == "__main__":
    main()
