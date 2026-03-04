# STEP 1: Install Dependencies
# Run this in your environment (e.g., Colab, Jetson Nano, or local machine)

# STEP 2: Import Libraries
from ultralytics import YOLO
import cv2
import matplotlib.pyplot as plt

# STEP 3: Load Pretrained YOLOv8 Model
model = YOLO('yolov8n.pt')  # Small model for real-time detection (YOLOv8 nano)

# STEP 4: Run Detection on Your Image
image_path = '8.jpg'

results = model(image_path)

# STEP 5: Show Results
results[0].show()  # Opens annotated image
results[0].save(filename='output.jpg')  # Save annotated result

# STEP 6: Count 'car' Objects Only (COCO class 2)
cars = [box for box in results[0].boxes.data.cpu().numpy() if int(box[5]) == 2]

# STEP 7: Estimate Open Parking Spots
print(f"🚗 Cars detected: {len(cars)}")
