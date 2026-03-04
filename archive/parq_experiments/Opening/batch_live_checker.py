import os
import cv2
import pandas as pd
import numpy as np
import requests
from ultralytics import YOLO
from io import BytesIO

# === CONFIG ===
CSV_PATH = "manual_open_spots.csv"  # NEW CSV with manually labeled open spots
MODEL_PATH = "yolov8m.pt"           # Change if needed
SAVE_IMAGES = False                 # Set True to save results

# === Load YOLO model
model = YOLO(MODEL_PATH)

# === Load parking spot definitions
df = pd.read_csv(CSV_PATH)

# === Updated camera IDs
camera_ids = [
    "0ff11926-fcf0-4e3b-8aea-ffc0ea4f2228",
    "1c51b3ec-3d29-4025-928d-4e182e7c0bd5",
    "6a5f91d8-042f-4678-a722-2c3c560dedf2",
    "547cd268-58f9-4a84-a235-dbaa0432d79a",
    "74707723-013b-4bf1-9a8b-c209dbf71984",
    "f5c6fd9c-8e5b-4c3c-8c3e-31233678f15b"
]

# === Helper Functions ===
def fetch_image(camera_id):
    url = f"https://webcams.nyctmc.org/api/cameras/{camera_id}/image"
    r = requests.get(url)
    if r.status_code != 200:
        raise Exception(f"❌ Failed to fetch image: {camera_id}")
    img_bytes = np.frombuffer(BytesIO(r.content).read(), np.uint8)
    return cv2.imdecode(img_bytes, cv2.IMREAD_COLOR)

def point_in_box(point, box):
    x, y = point
    x1, y1, x2, y2 = box
    return x1 <= x <= x2 and y1 <= y <= y2

def check_open_spots(camera_id, img, spots):
    results = model(img)
    car_boxes = []
    for box in results[0].boxes.data.cpu().numpy():
        x1, y1, x2, y2, conf, cls = box
        if int(cls) == 2:  # Class 2 = car in COCO
            car_boxes.append((x1, y1, x2, y2))

    statuses = []
    img_copy = img.copy()
    for i, pt in enumerate(spots):
        is_taken = any(point_in_box(pt, b) for b in car_boxes)
        status = "Taken" if is_taken else "Open"
        statuses.append((i + 1, status))
        color = (0, 0, 255) if is_taken else (0, 255, 0)
        cv2.circle(img_copy, pt, 6, color, -1)
        cv2.putText(img_copy, f"{i+1}: {status}", (pt[0]+5, pt[1]-5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
    return statuses, img_copy

# === Main Loop ===
for camera_id in camera_ids:
    print(f"\n📸 Camera: {camera_id}")
    try:
        # Extract spots for this camera only
        spots = df[df['image_id'] == camera_id][['x', 'y']].values.tolist()
        if not spots:
            print(f"⚠️ No spot data for camera {camera_id}")
            continue

        img = fetch_image(camera_id)
        status_list, annotated_img = check_open_spots(camera_id, img, spots)

        open_count = sum(1 for _, s in status_list if s == "Open")
        for idx, status in status_list:
            print(f"Spot {idx}: {status}")
        print(f"✅ Open: {open_count} / {len(status_list)}")
        print("-" * 30)

        if SAVE_IMAGES:
            os.makedirs("annotated_output", exist_ok=True)
            out_path = f"annotated_output/{camera_id}.jpg"
            cv2.imwrite(out_path, annotated_img)
            print(f"💾 Saved: {out_path}")
        else:
            window_title = f"Camera {camera_id} - Open: {open_count}"
            cv2.imshow(window_title, annotated_img)
            cv2.waitKey(0)
            cv2.destroyWindow(window_title)

    except Exception as e:
        print(f"⚠️ Skipping {camera_id}: {e}")
