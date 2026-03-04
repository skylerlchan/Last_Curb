import os
import cv2
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

image_path = os.path.join(BASE_DIR, 'data', '2.jpg')  # Update to your target image
RESIZED_WIDTH = 800

# === Load and Resize ===
original_img = cv2.imread(image_path)
h0, w0 = original_img.shape[:2]
scale = RESIZED_WIDTH / w0
resized_img = cv2.resize(original_img, (RESIZED_WIDTH, int(h0 * scale)))
clone = resized_img.copy()

points_scaled = []

def click_handler(event, x, y, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        cv2.circle(resized_img, (x, y), 5, (0, 255, 0), -1)
        points_scaled.append((x, y))
        cv2.imshow("Click Center of Each Spot", resized_img)

cv2.namedWindow("Click Center of Each Spot")
cv2.setMouseCallback("Click Center of Each Spot", click_handler)

print("🖱️ Click once per parking spot center. Press 'q' to finish, 'r' to reset.")
while True:
    cv2.imshow("Click Center of Each Spot", resized_img)
    key = cv2.waitKey(1) & 0xFF
    if key == ord('q'):
        break
    elif key == ord('r'):
        resized_img = clone.copy()
        points_scaled = []

cv2.destroyAllWindows()

# === Rescale points to original image ===
points_original = [
    (int(x / scale), int(y / scale)) for (x, y) in points_scaled
]

# === Save points ===
with open(os.path.join(BASE_DIR, "data", "parking_points.json"), "w") as f:
    json.dump(points_original, f)

print(f"✅ Saved {len(points_original)} spot centers to parking_points.json")
