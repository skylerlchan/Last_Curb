import cv2
import pandas as pd
import requests
from io import BytesIO
import numpy as np
from ultralytics import YOLO
import matplotlib.pyplot as plt

# === CONFIG ===
camera_id = '6a5f91d8-042f-4678-a722-2c3c560dedf2'
csv_path = 'Opening/parking_points.csv'
model_path = 'yolov8m.pt'  # Use 'yolov8l.pt' for better accuracy if needed
output_image_path = f"Opening/{camera_id}_live_output.jpg"
confidence_threshold = 0.5  # only count car if YOLO is >= this confident

# === Fetch live image from NYC camera API ===
image_url = f"https://webcams.nyctmc.org/api/cameras/{camera_id}/image"
response = requests.get(image_url)
if response.status_code != 200:
    raise Exception(f"❌ Failed to fetch image from {image_url}")
image_bytes = BytesIO(response.content)
img_array = np.frombuffer(image_bytes.read(), np.uint8)
img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

# === Load YOLOv8 model ===
model = YOLO(model_path)

# === Detect cars ===
results = model(img)
car_boxes = []
for box in results[0].boxes.data.cpu().numpy():
    x1, y1, x2, y2, conf, cls = box
    if int(cls) == 2 and conf >= confidence_threshold:  # class 2 = car
        car_boxes.append((x1, y1, x2, y2, conf))

# === Load parking points for this camera ===
df = pd.read_csv(csv_path)
df_cam = df[df['image_id'] == camera_id]
parking_points = df_cam[['x', 'y']].values.tolist()

# === Helper: is point inside car box? ===
def point_inside_box(pt, box):
    x, y = pt
    x1, y1, x2, y2, _ = box
    return x1 <= x <= x2 and y1 <= y <= y2

# === Analyze ===
open_spots = 0
for idx, pt in enumerate(parking_points):
    matching_box = next((b for b in car_boxes if point_inside_box(pt, b)), None)
    occupied = matching_box is not None
    color = (0, 255, 0) if not occupied else (0, 0, 255)
    label = f"{idx+1}: {'Open' if not occupied else 'Taken'}"

    # Optionally include confidence
    if occupied:
        conf_score = matching_box[4]
        label += f" ({conf_score:.2f})"
    else:
        open_spots += 1

    cv2.circle(img, pt, 8, color, -1)
    cv2.putText(img, label, (pt[0] + 5, pt[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

# === Save and Show Output ===
cv2.imwrite(output_image_path, img)
print(f"✅ Saved annotated image to: {output_image_path}")

plt.figure(figsize=(12, 8))
plt.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
plt.title(f"🅿️ Open Spots: {open_spots} / {len(parking_points)}")
plt.axis('off')
plt.show()
