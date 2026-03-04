import os
import csv
from ParqSpotChecker import ParqSpotChecker

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# === Load only online camera UUIDs from full NYC CSV ===
def load_online_camera_ids(csv_path):
    camera_ids = []
    with open(csv_path, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row["isOnline"].strip().lower() == "true":
                camera_ids.append(row["uuid"])
    return camera_ids

camera_ids = load_online_camera_ids(os.path.join(BASE_DIR, "data", "nyc_cameras_full.csv"))

all_open_points = []
skipped_cameras = []
errored_cameras = []

for camera_id in camera_ids:
    print(f"\n📸 Processing camera: {camera_id}")
    try:
        checker = ParqSpotChecker(camera_id=camera_id, conf_thresh=0.3)
        checker.fetch_live_image()
        checker.run_yolo()

        print("🖱️  Label open spots or press 's' then Enter to skip.")
        user_input = input("Press Enter to label or 's' to skip: ").strip().lower()
        if user_input == "s":
            skipped_cameras.append(camera_id)
            print(f"⏭️  Skipped {camera_id}")
            continue

        checker.draw_yolo_boxes("Click Open Spots (Avoid Cars)")
        points = checker.manual_label_open_spots()

        for (x, y) in points:
            all_open_points.append((camera_id, x, y))

    except Exception as e:
        print(f"⚠️ Error processing {camera_id}: {e}")
        errored_cameras.append(camera_id)

# === Save collected points ===
with open(os.path.join(BASE_DIR, "data", "manual_open_spots.csv"), "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["image_id", "x", "y"])
    writer.writerows(all_open_points)

# === Save skipped ===
with open(os.path.join(BASE_DIR, "output", "skipped_cameras.csv"), "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["camera_id"])
    for cam in skipped_cameras:
        writer.writerow([cam])

# === Save errors ===
with open(os.path.join(BASE_DIR, "output", "errored_cameras.csv"), "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["camera_id"])
    for cam in errored_cameras:
        writer.writerow([cam])

# === Summary ===
print(f"\n✅ Saved {len(all_open_points)} points to manual_open_spots.csv")
print(f"⏭️ Skipped {len(skipped_cameras)} cameras → skipped_cameras.csv")
print(f"❌ Failed on {len(errored_cameras)} cameras → errored_cameras.csv")
