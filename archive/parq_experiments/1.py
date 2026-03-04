from PIL import Image
import cv2
import numpy as np
import matplotlib.pyplot as plt

# Load and display the image
image_path = "1.jpg"
image = Image.open(image_path)
image_cv = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

# Resize for quicker processing
resized = cv2.resize(image_cv, (800, 600))

# Convert to grayscale and apply thresholding for parking line detection
gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
blurred = cv2.GaussianBlur(gray, (5, 5), 0)
edges = cv2.Canny(blurred, 50, 150)

# Find contours which might represent cars
contours, _ = cv2.findContours(edges.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

# Draw contours and count objects that may represent parked cars
output = resized.copy()
car_count = 0
for cnt in contours:
    x, y, w, h = cv2.boundingRect(cnt)
    if 40 < w < 150 and 40 < h < 150:  # approximate size of a car in the image
        cv2.rectangle(output, (x, y), (x + w, y + h), (0, 255, 0), 2)
        car_count += 1

# Assume there are 20 striped spots based on visual estimation
estimated_total_spots = 20
open_spots = estimated_total_spots - car_count

# Show image with rectangles drawn
plt.figure(figsize=(10, 6))
plt.imshow(cv2.cvtColor(output, cv2.COLOR_BGR2RGB))
plt.title(f"Estimated Open Spots: {open_spots}")
plt.axis('off')
plt.show()

open_spots, car_count, estimated_total_spots
