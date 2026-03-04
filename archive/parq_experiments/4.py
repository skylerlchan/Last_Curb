import cv2
import json
from ultralytics import YOLO
import matplotlib.pyplot as plt

# === CONFIG ===
image_path = '2.jpg'

points_path = 'parking_points.json'

# === Load image and YOLO model ===
img = cv2.imread(image_path)
model = YOLO('yolov8n.pt')  # You can use yolov8s.pt or yolov8m.pt for better accuracy

# === Run detection ===
results = model(img)
car_boxes = []
for box in results[0].boxes.data.cpu().numpy():
    x1, y1, x2, y2, _, cls = box
    if int(cls) == 2:  # class 2 = car in COCO
        car_boxes.append((x1, y1, x2, y2))

# === Load manual parking points ===
with open(points_path, 'r') as f:
    parking_points = json.load(f)

# === Helper function: point in box ===
def point_inside_box(pt, box):
    x, y = pt
    x1, y1, x2, y2 = box
    return x1 <= x <= x2 and y1 <= y <= y2

# === Analyze and annotate ===
open_spots = 0
for idx, pt in enumerate(parking_points):
    occupied = any(point_inside_box(pt, box) for box in car_boxes)
    color = (0, 255, 0) if not occupied else (0, 0, 255)
    label = f"{idx+1}: {'Open' if not occupied else 'Taken'}"
    if not occupied:
        open_spots += 1
    cv2.circle(img, pt, 8, color, -1)
    cv2.putText(img, label, (pt[0]+5, pt[1]-5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

# === Show and save output ===
cv2.imwrite("output_labeled.jpg", img)

plt.figure(figsize=(12, 8))
plt.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
plt.title(f"Open Spots: {open_spots} / {len(parking_points)}")
plt.axis('off')
plt.show()
