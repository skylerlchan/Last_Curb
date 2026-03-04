import csv
from ParqSpotChecker import ParqSpotChecker

camera_ids = [
    "0ff11926-fcf0-4e3b-8aea-ffc0ea4f2228",
    "1c51b3ec-3d29-4025-928d-4e182e7c0bd5",
    "6a5f91d8-042f-4678-a722-2c3c560dedf2",
    "547cd268-58f9-4a84-a235-dbaa0432d79a",
    "74707723-013b-4bf1-9a8b-c209dbf71984",
    "f5c6fd9c-8e5b-4c3c-8c3e-31233678f15b"
]

# Will store all (image_id, x, y) triples here
all_open_points = []

for camera_id in camera_ids:
    print(f"\n📸 Processing camera: {camera_id}")
    try:
        checker = ParqSpotChecker(camera_id=camera_id, folder="Opening", conf_thresh=0.3)
        checker.fetch_live_image()
        checker.run_yolo()

        checker.draw_yolo_boxes("Click Open Spots (Avoid Cars)")
        points = checker.manual_label_open_spots()

        for (x, y) in points:
            all_open_points.append((camera_id, x, y))

    except Exception as e:
        print(f"⚠️ Skipping camera {camera_id} due to error: {e}")

# Save all collected points to a new CSV file
output_csv = "manual_open_spots.csv"
with open(output_csv, "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["image_id", "x", "y"])  # Header
    writer.writerows(all_open_points)

print(f"\n✅ All open spot points saved to {output_csv}")
