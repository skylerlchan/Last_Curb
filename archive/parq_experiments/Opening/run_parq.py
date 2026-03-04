from ParqSpotChecker import ParqSpotChecker

camera_id = "6a5f91d8-042f-4678-a722-2c3c560dedf2"
checker = ParqSpotChecker(camera_id=camera_id, folder="Opening")

checker.fetch_live_image()
checker.run_yolo()
checker.load_parking_points("Opening/parking_points.csv")
open_count, total = checker.check_open_spots()
checker.save_annotated_image()
checker.show_result(f"🅿️ Open: {open_count} / {total}")
