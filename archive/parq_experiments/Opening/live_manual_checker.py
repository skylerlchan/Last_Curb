import cv2
import pandas as pd
import requests
import os
import numpy as np
from io import BytesIO
from ultralytics import YOLO

# === CONFIG ===
camera_id = '6a5f91d8-042f-4678-a722-2c3c560dedf2'
model_path = 'yolov8m.pt'
csv_output = 'parking_points.csv'
conf_threshold = 0.5  # YOLO confidence threshold
RESIZED_WIDTH = 800

# === STEP 1: Fetch live image ===
image_url = f"https://webcams.nyctmc.org/api/cameras/{camera_id}/image"
response = requests.get(image_url)
if response.status_code != 200:
    raise Exception(f"❌ Could not fetch live image from: {image_url}")
image_bytes = BytesIO(response.content)
img_array = np.frombuffer(image_bytes.read(), np.uint8)
original_img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

# === STEP 2: Run YOLO detection ===
model = YOLO(model_path)
results = model(original_img)

# === STEP 3: Draw YOLO boxes with confidence ===
img_yolo = original_img.copy()
for box in results[0].boxes.data.cpu().numpy():
    x1, y1, x2, y2, conf, cls = box
    if int(cls) == 2 and conf >= conf_threshold:  # class 2 = car
        x1, y1, x2, y2 = map(int, [x1, y1, x2, y2])
        cv2.rectangle(img_yolo, (x1, y1), (x2, y2), (0, 0, 255), 2)
        cv2.putText(img_yolo, f"Car {conf:.2f}", (x1, y1 - 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)

# === STEP 4: Resize for click interface ===
h0, w0 = img_yolo.shape[:2]
scale = RESIZED_WIDTH / w0
resized_img = cv2.resize(img_yolo, (RESIZED_WIDTH, int(h0 * scale)))
clone = resized_img.copy()
points_scaled = []

# === STEP 5: Click Handler ===
def click_handler(event, x, y, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        cv2.circle(resized_img, (x, y), 5, (0, 255, 0), -1)
        points_scaled.append((x, y))
        cv2.imshow("Click Open Parking Spots (YOLO Shown)", resized_img)

cv2.namedWindow("Click Open Parking Spots (YOLO Shown)")
cv2.setMouseCallback("Click Open Parking Spots (YOLO Shown)", click_handler)

print("📸 Live view from camera")
print("🚗 Red = YOLO-detected cars with confidence")
print("🟢 Click open spots YOLO missed. Press 'q' to save, 'r' to reset.")

while True:
    cv2.imshow("Click Open Parking Spots (YOLO Shown)", resized_img)
    key = cv2.waitKey(1) & 0xFF
    if key == ord('q'):
        break
    elif key == ord('r'):
        resized_img = clone.copy()
        points_scaled = []

cv2.destroyAllWindows()
# === STEP 6: Save clicked points to Opening/parking_points.csv ===
points_original = [(int(x / scale), int(y / scale)) for (x, y) in points_scaled]
image_id = camera_id

csv_output = os.path.join("Opening", "parking_points.csv")
os.makedirs(os.path.dirname(csv_output), exist_ok=True)

df_new = pd.DataFrame(points_original, columns=['x', 'y'])
df_new.insert(0, 'image_id', image_id)

if os.path.exists(csv_output):
    df_existing = pd.read_csv(csv_output)
    df_combined = pd.concat([df_existing, df_new], ignore_index=True)
else:
    df_combined = df_new

df_combined.to_csv(csv_output, index=False)
print(f"✅ Saved {len(df_new)} new points to {csv_output}")
