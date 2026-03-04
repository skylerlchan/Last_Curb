import os
import time
import requests
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

CAMERA_API = "https://webcams.nyctmc.org/api/cameras"
HEADERS = {"User-Agent": "Mozilla/5.0"}
ROOT_DIR = "nyc_traffic_images"
os.makedirs(ROOT_DIR, exist_ok=True)

# Fetch camera list once
print("🔄 Fetching camera list...")
cameras = requests.get(CAMERA_API, headers=HEADERS).json()
print(f"✅ Found {len(cameras)} cameras.")

def download_camera_image(cam, save_dir, retries=2):
    cam_id = cam['id']
    img_url = f"https://webcams.nyctmc.org/api/cameras/{cam_id}/image"
    file_path = os.path.join(save_dir, f"{cam_id}.jpg")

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

# Run continuously every 15 seconds
print("\n🚀 Starting 15-second interval capture...\n")
frame_count = 0
try:
    while True:
        timestamp = datetime.now().strftime("%H-%M-%S")
        folder_name = f"night_{timestamp}"
        frame_dir = os.path.join(ROOT_DIR, folder_name)
        os.makedirs(frame_dir, exist_ok=True)

        print(f"\n📸 Frame {frame_count+1}: {folder_name} | {datetime.now().strftime('%H:%M:%S')}")
        frame_start = time.time()

        success = 0
        with ThreadPoolExecutor(max_workers=50) as executor:
            futures = [executor.submit(download_camera_image, cam, frame_dir) for cam in cameras]
            for f in as_completed(futures):
                if f.result():
                    success += 1

        duration = time.time() - frame_start
        print(f"✅ Downloaded {success}/{len(cameras)} images in {duration:.1f}s")

        frame_count += 1
        wait_time = max(0, 15 - duration)
        time.sleep(wait_time)

except KeyboardInterrupt:
    print("\n🛑 Interrupted by user. Exiting capture loop.")
