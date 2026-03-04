"""
Central configuration file for Last Curb real-time parking detection system.
All tunable parameters and paths are defined here.
"""

import os
from pathlib import Path

# ============================================================================
# Paths
# ============================================================================

# Project root (parent of src/)
BASE_DIR = Path(__file__).parent.parent

# Data paths
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "lastcurb.db"
FRAMES_DIR = DATA_DIR / "frames"
CAMERA_CSV = DATA_DIR / "nyc_cameras_full.csv"

# Model path
MODELS_DIR = BASE_DIR / "models"
MODEL_PATH = MODELS_DIR / "yolov8m.pt"

# Output paths
OUTPUT_DIR = BASE_DIR / "output"
ANNOTATED_OUTPUT_DIR = OUTPUT_DIR / "annotated_output"
MAP_PATH = OUTPUT_DIR / "nyc_open_spots_map.html"
SPOT_STATUS_JSON = OUTPUT_DIR / "spot_status.json"
ALERT_LOG_PATH = OUTPUT_DIR / "alerts.jsonl"

# Ensure directories exist
FRAMES_DIR.mkdir(parents=True, exist_ok=True)
ANNOTATED_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ============================================================================
# NYC Camera API
# ============================================================================

CAMERA_API_BASE = "https://webcams.nyctmc.org/api/cameras"
CAMERA_IMAGE_TEMPLATE = "https://webcams.nyctmc.org/api/cameras/{camera_id}/image"

# ============================================================================
# Frame Collection
# ============================================================================

# Interval between frame captures (seconds)
FRAME_INTERVAL_SEC = 300  # 5 minutes

# Number of worker threads for parallel image fetching
FETCH_WORKERS = 10

# Frame retention policy (days)
FRAME_RETENTION_DAYS = 8  # Keep LEARNING_DAYS + 1

# ============================================================================
# YOLO Detection
# ============================================================================

# Confidence threshold for detections
YOLO_CONF_THRESHOLD = 0.4

# COCO class ID for cars (YOLO uses COCO dataset labels)
YOLO_CAR_CLASS = 2

# Other vehicle classes that might occupy parking spots
YOLO_VEHICLE_CLASSES = [2, 3, 5, 7]  # car, motorcycle, bus, truck

# ============================================================================
# Spot Discovery (DBSCAN Clustering)
# ============================================================================

# DBSCAN epsilon: maximum distance (pixels) between points in same cluster
# Points within this radius are considered the "same parking spot"
DBSCAN_EPS = 25

# DBSCAN minimum samples: minimum detections required to form a cluster
# Filters out noise and one-off detections
DBSCAN_MIN_SAMPLES = 10

# Learning period duration (days)
LEARNING_DAYS = 7

# Minimum turnover events during learning to qualify as active spot
# Prevents detecting abandoned cars or permanent fixtures as spots
MIN_TURNOVER_EVENTS = 2

# Maximum occupancy rate during learning (0-1)
# Spots occupied >95% of time are likely not parking (bus stops, etc.)
MAX_OCCUPANCY_RATE = 0.95

# ============================================================================
# Occupancy Tracking
# ============================================================================

# Number of consecutive empty frames required to confirm spot is OPEN
# Prevents false positives from momentary detection failures
OPEN_CONFIRM_FRAMES = 3

# Hours of continuous occupancy before marking as STALE
STALE_THRESHOLD_HOURS = 24

# ============================================================================
# Image Comparison (SSIM)
# ============================================================================

# SSIM threshold for determining if spot changed
# Values > threshold indicate similarity (no change)
# Values < threshold indicate change (car arrived/left)
SSIM_CHANGE_THRESHOLD = 0.85

# Padding around spot bounding box for crop comparison (pixels)
SPOT_CROP_PADDING = 15

# ============================================================================
# Alert System
# ============================================================================

# Cooldown period between alerts for same spot (seconds)
# Prevents spam from flickering detections
ALERT_COOLDOWN_SEC = 300  # 5 minutes

# ============================================================================
# Map Generation
# ============================================================================

# Default map center (NYC)
MAP_CENTER_LAT = 40.7580
MAP_CENTER_LON = -73.9855
MAP_ZOOM = 13

# Marker colors by status
COLOR_OPEN_SPOTS = "green"
COLOR_ALL_OCCUPIED_HIGH_TURNOVER = "orange"
COLOR_ALL_OCCUPIED_LOW_TURNOVER = "red"
COLOR_STALE = "gray"

# High turnover threshold (spots opening per day)
HIGH_TURNOVER_THRESHOLD = 5.0

# ============================================================================
# Development / Debug Settings
# ============================================================================

# Enable verbose logging
DEBUG = False

# Save annotated frames with detection boxes
SAVE_ANNOTATED_FRAMES = True

# Log all YOLO detections (warning: creates large logs)
LOG_ALL_DETECTIONS = False
