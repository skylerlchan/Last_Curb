import os
import time
import requests
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CAMERA_API = "https://webcams.nyctmc.org/api/cameras"
HEADERS = {"User-Agent": "Mozilla/5.0"}
ROOT_DIR = os.path.join(BASE_DIR, "output", "nyc_traffic_images")
os.makedirs(ROOT_DIR, exist_ok=True)

# Fetch camera list once
cameras = requests.get(CAMERA_API, headers=HEADERS).json()

def download_camera_image(cam, frame_id, retries=2):
    cam_id = cam['id']
    img_url = f"https://webcams.nyctmc.org/api/cameras/{cam_id}/image"
    frame_dir = os.path.join(ROOT_DIR, f"frame_{frame_id}")
    os.makedirs(frame_dir, exist_ok=True)
    file_path = os.path.join(frame_dir, f"{cam_id}.jpg")

    for attempt in range(retries):
        try:
            r = requests.get(img_url, headers=HEADERS, timeout=(3, 7))
            if r.status_code == 200:
                with open(file_path, 'wb') as f:
                    f.write(r.content)
                return cam_id
        except Exception:
            time.sleep(0.5)
    return None

# Run 5 rounds of downloads
for frame_id in range(1, 6):
    print(f"\n📸 Frame {frame_id} | {datetime.now().strftime('%H:%M:%S')}")
    frame_start = time.time()

    success = 0
    with ThreadPoolExecutor(max_workers=50) as executor:
        futures = [executor.submit(download_camera_image, cam, frame_id) for cam in cameras]
        for f in as_completed(futures):
            if f.result():
                success += 1

    duration = time.time() - frame_start
    print(f"✅ Downloaded {success}/{len(cameras)} images in {duration:.1f}s for frame {frame_id}")

    if frame_id < 5:
        time.sleep(300 - duration)  # Stay synced to 5-min interval

print("\n🏁 Done collecting all 5 sets.")
