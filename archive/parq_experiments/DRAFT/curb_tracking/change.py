import cv2
import numpy as np
import os
from tqdm import tqdm

# === Config ===
FRAME1_DIR = "nyc_traffic_images/frame_1"
FRAME2_DIR = "nyc_traffic_images/frame_2"
OUTPUT_DIR = "change_detections_f1_f2"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# === Get shared image names ===
filenames = sorted([f for f in os.listdir(FRAME1_DIR) if f.endswith((".jpg", ".png"))])
print(f"🔍 Found {len(filenames)} images to compare between frame_1 and frame_2...\n")

for fname in tqdm(filenames):
    try:
        img1_path = os.path.join(FRAME1_DIR, fname)
        img2_path = os.path.join(FRAME2_DIR, fname)

        img1 = cv2.imread(img1_path)
        img2 = cv2.imread(img2_path)

        if img1 is None or img2 is None:
            raise Exception("Image not found or unreadable")

        # Resize to match dimensions
        if img1.shape != img2.shape:
            img2 = cv2.resize(img2, (img1.shape[1], img1.shape[0]))

        # Convert to grayscale
        gray1 = cv2.cvtColor(img1, cv2.COLOR_BGR2GRAY)
        gray2 = cv2.cvtColor(img2, cv2.COLOR_BGR2GRAY)

        # Compute difference mask
        diff = cv2.absdiff(gray1, gray2)
        # Use a higher threshold (ignore small pixel changes)
        _, mask = cv2.threshold(diff, 60, 255, cv2.THRESH_BINARY)

        # Dilate for visibility
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.dilate(mask, kernel, iterations=2)

        # Overlay mask on frame 2
        result = img2.copy()
        result[mask > 0] = [0, 0, 255]  # Mark changes in red

        # Save output
        out_path = os.path.join(OUTPUT_DIR, f"diff_{fname}")
        cv2.imwrite(out_path, result)

    except Exception as e:
        print(f"❌ Error on {fname}: {e}")
