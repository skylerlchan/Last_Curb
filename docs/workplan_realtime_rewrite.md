# Real-Time Parking Detection Rewrite - Implementation Workplan

**Created:** February 24, 2026 at 12:21 PM

---

## Overview

Rewrite Last Curb from a stateless single-snapshot detector into a temporal learning system that:

1. Automatically discovers where parking spots exist by observing car patterns over 7 days
2. Tracks occupancy state per spot in real time with a state machine
3. Uses both YOLO and image comparison (SSIM) for reliable change detection
4. Alerts when spots open up
5. Identifies stale/unmoved cars vs active turnover spots

The rewrite preserves the existing YOLO + NYC camera API foundation but replaces manual labeling and CSV-based storage with automated discovery, SQLite persistence, and continuous monitoring.

---

## Architecture Diagram

```
                         NYC Traffic Camera API (~200 cameras)
                                      |
                                      v
                    +----------------------------------+
                    |      FrameCollector (daemon)     |
                    |  Captures frames every 5 min     |
                    |  Stores to data/frames/{cam}/    |
                    +----------------------------------+
                                      |
                          +-----------+-----------+
                          |                       |
                          v                       v
               +------------------+    +---------------------+
               |   YOLODetector   |    |  ImageComparator    |
               |  Runs inference  |    |  SSIM crop compare  |
               |  Returns bboxes  |    |  Confirms changes   |
               +------------------+    +---------------------+
                          |                       |
                          v                       v
                    +----------------------------------+
                    |       DetectionLogger            |
                    |  Logs every detection to SQLite  |
                    |  (camera, bbox, center, time)    |
                    +----------------------------------+
                                      |
                    +-----------------+-----------------+
                    |                                   |
                    v                                   v
         +-------------------+              +---------------------+
         |  SpotDiscovery    |              |  OccupancyTracker   |
         |  DBSCAN cluster   |              |  State machine per  |
         |  Run after 7 days |              |  discovered spot    |
         |  Finds spot locs  |              |  OPEN/OCCUPIED/STALE|
         +-------------------+              +---------------------+
                    |                                   |
                    v                                   v
         +-------------------+              +---------------------+
         |  spots table      |              |  AlertSystem        |
         |  in SQLite        |              |  OCCUPIED->OPEN     |
         +-------------------+              |  triggers alert     |
                                            +---------------------+
                                                        |
                                                        v
                                            +---------------------+
                                            |   MapGenerator      |
                                            |   Folium live map   |
                                            |   + API endpoint    |
                                            +---------------------+
```

---

## Project Structure After Rewrite

```
Last_Curb/
  src/
    config.py                  # All constants, paths, thresholds
    db.py                      # SQLite schema setup + query helpers
    frame_collector.py         # Daemon that captures frames on interval
    yolo_detector.py           # YOLO wrapper (extracted from ParqSpotChecker)
    image_comparator.py        # SSIM-based crop comparison
    detection_logger.py        # Logs YOLO detections to SQLite
    spot_discovery.py          # DBSCAN clustering to find spot locations
    occupancy_tracker.py       # Per-spot state machine
    alert_system.py            # Notifications when spots open
    map_generator.py           # Folium map with live status
    main.py                    # Orchestrator - ties everything together
    camera_selector.py         # Utility to pick cameras with curbside views
  data/
    lastcurb.db                # SQLite database (created at runtime)
    frames/                    # Collected frames organized by camera
    nyc_cameras_full.csv       # Existing camera list (unchanged)
  models/
    yolov8m.pt                 # Existing model (unchanged)
  output/
    annotated_output/          # Annotated detection images
    nyc_open_spots_map.html    # Generated map
  archive/                     # Existing archive (unchanged)
  docs/
    workplan_realtime_rewrite.md
```

---

## Phase 1: Foundation - Config, Database, and YOLO Extraction

**Goal:** Set up shared infrastructure that every other module depends on.

### Step 1.1: Create `src/config.py`

Central config file. Every tunable parameter lives here, not scattered across files.

```python
# Key constants to define:
BASE_DIR              # Project root (derived from __file__)
DB_PATH               # data/lastcurb.db
FRAMES_DIR            # data/frames/
CAMERA_CSV            # data/nyc_cameras_full.csv
MODEL_PATH            # models/yolov8m.pt
OUTPUT_DIR            # output/annotated_output/
MAP_PATH              # output/nyc_open_spots_map.html

CAMERA_API_BASE       # "https://webcams.nyctmc.org/api/cameras"
FRAME_INTERVAL_SEC    # 300 (5 minutes)
YOLO_CONF_THRESHOLD   # 0.4
YOLO_CAR_CLASS        # 2 (COCO class for car)

# Spot discovery
DBSCAN_EPS            # 25 (pixel radius to consider same spot cluster)
DBSCAN_MIN_SAMPLES    # 10 (min detections to qualify as a real spot)
LEARNING_DAYS         # 7

# Occupancy tracker
OPEN_CONFIRM_FRAMES   # 3 (consecutive empty frames to confirm spot opened)
STALE_THRESHOLD_HOURS # 24 (hours before car is considered "stale"/unmoved)

# Image comparator
SSIM_CHANGE_THRESHOLD # 0.85 (below this = significant change in crop)
SPOT_CROP_PADDING     # 15 (pixels to pad around spot center for crop)

# Alert
ALERT_COOLDOWN_SEC    # 300 (don't re-alert same spot within 5 min)
```

**Why this matters:** Right now thresholds are hardcoded in function bodies. When tuning the system (and you will need to tune it), having everything in one place prevents bugs from inconsistent values.

### Step 1.2: Create `src/db.py`

SQLite database with the following schema. SQLite is chosen over CSV because:
- Temporal queries (GROUP BY time windows) are critical for this system
- Need atomic writes from concurrent threads (frame collection + detection)
- Need indexed lookups by camera_id and timestamp

```sql
-- Raw YOLO detections from every frame
CREATE TABLE detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,          -- ISO 8601
    bbox_x1 REAL NOT NULL,
    bbox_y1 REAL NOT NULL,
    bbox_x2 REAL NOT NULL,
    bbox_y2 REAL NOT NULL,
    center_x REAL NOT NULL,           -- (x1+x2)/2
    center_y REAL NOT NULL,           -- (y1+y2)/2
    confidence REAL NOT NULL,
    frame_path TEXT                    -- path to saved frame image
);
CREATE INDEX idx_detections_camera ON detections(camera_id);
CREATE INDEX idx_detections_time ON detections(timestamp);

-- Discovered parking spots (populated after learning phase)
CREATE TABLE spots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    center_x REAL NOT NULL,
    center_y REAL NOT NULL,
    avg_bbox_w REAL,                  -- average car width at this spot
    avg_bbox_h REAL,                  -- average car height at this spot
    discovered_at TEXT NOT NULL,
    turnover_rate REAL,               -- avg cars/day during learning
    is_active INTEGER DEFAULT 1       -- can be deactivated if spot proves bad
);
CREATE INDEX idx_spots_camera ON spots(camera_id);

-- Per-spot occupancy observations (one row per check per spot)
CREATE TABLE observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spot_id INTEGER NOT NULL REFERENCES spots(id),
    timestamp TEXT NOT NULL,
    is_occupied INTEGER NOT NULL,     -- 0 or 1
    yolo_confidence REAL,             -- confidence of the car detection (NULL if open)
    ssim_score REAL,                  -- SSIM vs reference empty frame
    UNIQUE(spot_id, timestamp)
);
CREATE INDEX idx_obs_spot ON observations(spot_id);
CREATE INDEX idx_obs_time ON observations(timestamp);

-- State transition log (the history of OPEN/OCCUPIED/STALE changes)
CREATE TABLE state_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spot_id INTEGER NOT NULL REFERENCES spots(id),
    old_state TEXT,
    new_state TEXT NOT NULL,          -- 'OPEN', 'OCCUPIED', 'STALE'
    changed_at TEXT NOT NULL,
    notified INTEGER DEFAULT 0        -- 1 if alert was sent
);
CREATE INDEX idx_state_spot ON state_log(spot_id);

-- Reference "empty" images per spot (for SSIM comparison)
CREATE TABLE reference_frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spot_id INTEGER NOT NULL REFERENCES spots(id),
    frame_path TEXT NOT NULL,
    crop_x1 INTEGER, crop_y1 INTEGER,
    crop_x2 INTEGER, crop_y2 INTEGER,
    captured_at TEXT NOT NULL
);

-- Camera metadata cache (which cameras we're actively monitoring)
CREATE TABLE monitored_cameras (
    camera_id TEXT PRIMARY KEY,
    name TEXT,
    latitude REAL,
    longitude REAL,
    area TEXT,
    added_at TEXT NOT NULL,
    is_active INTEGER DEFAULT 1
);
```

The `db.py` module should expose:
- `init_db()` - Creates tables if they don't exist
- `get_connection()` - Returns a connection with WAL mode enabled (for concurrent reads/writes)
- Helper functions: `insert_detection()`, `insert_observation()`, `log_state_change()`, `get_spot_state()`, etc.

**WAL mode is critical** because the frame collector writes detections while the occupancy tracker reads them simultaneously. Without WAL mode, SQLite would lock on concurrent access.

### Step 1.3: Create `src/yolo_detector.py`

Extract YOLO logic from `ParqSpotChecker` into a standalone stateless module. The current `ParqSpotChecker` mixes YOLO detection, image fetching, manual labeling UI, CSV I/O, and visualization into one class. That needs to be decomposed.

```python
class YOLODetector:
    """Stateless YOLO wrapper. Load once, call detect() many times."""

    def __init__(self, model_path=config.MODEL_PATH, conf_threshold=config.YOLO_CONF_THRESHOLD):
        self.model = YOLO(model_path)
        self.conf_threshold = conf_threshold

    def detect_cars(self, image: np.ndarray) -> list[dict]:
        """
        Returns list of dicts:
        {
            'bbox': (x1, y1, x2, y2),
            'center': (cx, cy),
            'confidence': float,
            'width': float,
            'height': float
        }
        """
```

This is a simple refactor, but it makes the detector reusable across the collector, tracker, and any future modules.

---

## Phase 2: Frame Collection Daemon

**Goal:** Continuously capture and process frames from selected cameras.

### Step 2.1: Create `src/camera_selector.py`

Not all 200+ NYC cameras show curbside parking. Many are highway cameras, bridge cameras, or tunnel cameras. This utility helps filter to useful cameras.

Approach:
1. Load `nyc_cameras_full.csv`
2. Filter to `isOnline == true`
3. Optionally filter by `area` (e.g., Manhattan, Brooklyn)
4. Provide a CLI mode where you can quickly preview a camera's current image and mark it as "has curbside parking" or "skip" -- similar to existing `batch_mvp.py` but just for camera selection, not spot labeling
5. Save selected camera IDs to the `monitored_cameras` table

This is a one-time setup step. The existing 6 hardcoded camera IDs from `auto_map_checker.py` can be the initial set.

### Step 2.2: Create `src/frame_collector.py`

This replaces `collect_all_cameras.py`. Key differences:
- Runs indefinitely (not just 5 rounds)
- Only collects from monitored cameras (not all 200+)
- Runs YOLO on each frame immediately after capture and logs detections to SQLite
- Saves frames to `data/frames/{camera_id}/{timestamp}.jpg`
- Handles errors gracefully (camera offline, network timeout) without crashing

```python
class FrameCollector:
    def __init__(self, detector: YOLODetector):
        self.detector = detector
        self.cameras = load_monitored_cameras()  # from db

    def collect_one_round(self):
        """Fetch frame from each camera, run YOLO, log detections."""
        for camera_id in self.cameras:
            try:
                img = fetch_image(camera_id)
                timestamp = datetime.utcnow().isoformat()
                frame_path = save_frame(camera_id, timestamp, img)
                cars = self.detector.detect_cars(img)
                for car in cars:
                    insert_detection(camera_id, timestamp, car, frame_path)
            except Exception as e:
                log.warning(f"Camera {camera_id} failed: {e}")
                continue

    def run_forever(self, interval_sec=config.FRAME_INTERVAL_SEC):
        """Main loop. Call this to start the daemon."""
        while True:
            round_start = time.time()
            self.collect_one_round()
            elapsed = time.time() - round_start
            sleep_time = max(0, interval_sec - elapsed)
            time.sleep(sleep_time)
```

**Threading consideration:** Use `ThreadPoolExecutor` for fetching images in parallel (like the existing `collect_all_cameras.py` does with 50 workers), but run YOLO inference sequentially since the GPU is the bottleneck. Alternatively, if monitoring <20 cameras, sequential fetch is fast enough and simpler.

**Frame storage policy:** Frames accumulate at ~288/day/camera (every 5 min). For 20 cameras that's ~5,760 frames/day. At ~50KB per JPEG, that's ~280MB/day or ~2GB/week. This is manageable, but include a cleanup function that deletes frames older than `LEARNING_DAYS + 1` to prevent unbounded growth.

### Step 2.3: Testing the collector

Before moving to Phase 3, verify the collector works:
1. Add 3-5 cameras to `monitored_cameras`
2. Run the collector for ~30 minutes (6 frames per camera)
3. Query SQLite to verify detections are being logged correctly
4. Check that frame images are saved and non-corrupt
5. Verify detection center_x/center_y values look reasonable (not all zeros, not out of image bounds)

This is a critical checkpoint. If detection logging is wrong, everything downstream fails.

---

## Phase 3: Spot Discovery (Automated Labeling)

**Goal:** Replace manual click-labeling with automatic spot discovery from temporal data.

### Step 3.1: Create `src/spot_discovery.py`

After the collector has run for 7 days, you have thousands of car detection center-points per camera. Cars that are just driving through will produce scattered, non-repeating points. Cars parked in real spots will produce tight clusters of points at the same locations.

Algorithm:

```
For each camera_id:
    1. Query all detections from past LEARNING_DAYS
    2. Extract (center_x, center_y) as a 2D point cloud
    3. Run DBSCAN(eps=DBSCAN_EPS, min_samples=DBSCAN_MIN_SAMPLES) on the points
    4. Each cluster = a candidate parking spot
    5. For each cluster:
       a. Compute centroid = spot center
       b. Compute average bbox width/height = expected car size at this spot
       c. Compute turnover_rate = (number of distinct "sessions") / LEARNING_DAYS
          - A "session" = consecutive frames where the spot is occupied,
            separated by gaps where it's empty
       d. Filter out clusters that are ALWAYS occupied (probably not parking,
          might be a permanent fixture like a bus stop shelter or bollard)
       e. Filter out clusters with <2 turnovers in the week (never changes =
          abandoned car or not actually a parking spot)
    6. Insert surviving clusters into `spots` table
```

**Why DBSCAN and not K-Means:** K-Means requires knowing how many spots to expect. DBSCAN finds clusters of arbitrary shape and count based on density, which is exactly what we need -- we don't know how many spots each camera has.

**Parameter tuning:**
- `eps=25` pixels: This is the "same spot" radius. Two car centers within 25px are the same spot. This accounts for slightly different parking positions within the same spot. May need adjustment based on camera zoom levels.
- `min_samples=10`: At 288 frames/day over 7 days, a real spot should have a car in it hundreds of times. Setting min to 10 is very permissive and catches even rarely-used spots. If you get too many false spots, increase this to 50+.

**Edge case - camera angle drift:** Some NYC traffic cameras occasionally shift angle slightly (wind, maintenance). This would smear point clusters. Mitigation: Before clustering, check that the camera's field of view hasn't shifted dramatically by comparing frame similarity across the week. If a camera's background changed significantly, flag it for manual review.

### Step 3.2: Reference frame capture

After spots are discovered, the system needs a "this is what this spot looks like when empty" reference image for SSIM comparison.

For each discovered spot:
1. Look through the detection history for timestamps where that spot region had NO car detection
2. From those timestamps, load the corresponding saved frame
3. Crop the spot region (center +/- padding) from that frame
4. Save as the reference "empty" crop in `reference_frames` table

If a spot was never observed empty during the learning period (very popular spot), use the frame where that spot had the lowest YOLO confidence detection -- it's the "most likely empty" candidate. Or flag the spot as "no reference available" and rely solely on YOLO for that spot.

### Step 3.3: Validation before going live

After discovery, generate a visual report for each camera:
- The camera's latest frame with discovered spot centers overlaid as numbered circles
- A mini-heatmap showing detection density
- Stats per spot: turnover rate, average occupancy %, time-of-day pattern

This lets you visually verify spots make sense before the system starts alerting. If spot #4 is clearly in the middle of the road, you can mark it `is_active = 0` in the database.

---

## Phase 4: Image Comparator

**Goal:** Secondary verification layer to catch YOLO false positives/negatives.

### Step 4.1: Create `src/image_comparator.py`

YOLO is good but not perfect. At night, in rain, or with unusual vehicles, it can miss cars or hallucinate them. The image comparator provides a second opinion.

```python
class ImageComparator:
    def __init__(self, padding=config.SPOT_CROP_PADDING):
        self.padding = padding

    def crop_spot(self, image: np.ndarray, center_x: int, center_y: int,
                  width: int, height: int) -> np.ndarray:
        """Crop the spot region from a full frame."""
        x1 = max(0, int(center_x - width/2 - self.padding))
        y1 = max(0, int(center_y - height/2 - self.padding))
        x2 = min(image.shape[1], int(center_x + width/2 + self.padding))
        y2 = min(image.shape[0], int(center_y + height/2 + self.padding))
        return image[y1:y2, x1:x2]

    def compare(self, current_crop: np.ndarray, reference_crop: np.ndarray) -> float:
        """
        Returns SSIM score between 0 and 1.
        - Close to 1.0 = images are very similar (spot looks same as reference)
        - Below SSIM_CHANGE_THRESHOLD = significant change
        """
        # Convert to grayscale for SSIM
        gray_current = cv2.cvtColor(current_crop, cv2.COLOR_BGR2GRAY)
        gray_ref = cv2.cvtColor(reference_crop, cv2.COLOR_BGR2GRAY)
        # Resize to match if needed
        if gray_current.shape != gray_ref.shape:
            gray_current = cv2.resize(gray_current,
                                       (gray_ref.shape[1], gray_ref.shape[0]))
        score = ssim(gray_current, gray_ref)
        return score

    def is_spot_empty(self, current_crop, reference_crop) -> bool:
        """True if current crop looks like the empty reference."""
        return self.compare(current_crop, reference_crop) > config.SSIM_CHANGE_THRESHOLD
```

**Why SSIM over pixel difference:** The existing `change.py` in archive uses `cv2.absdiff` which is brittle -- lighting changes, shadows, and compression artifacts all trigger false positives. SSIM (Structural Similarity Index) is designed to match human perception and handles gradual lighting changes much better.

**Dependency:** `scikit-image` for `skimage.metrics.structural_similarity`. Add to requirements.

### Step 4.2: Decision fusion logic

When checking if a spot is occupied, combine both signals:

| YOLO says | SSIM says | Decision | Confidence |
|-----------|-----------|----------|------------|
| Car present | Crop differs from empty ref | OCCUPIED | High |
| Car present | Crop matches empty ref | OCCUPIED (trust YOLO) | Medium - log for review |
| No car | Crop differs from empty ref | OCCUPIED (YOLO missed it) | Medium |
| No car | Crop matches empty ref | OPEN | High |

The second row (YOLO sees car, but image looks empty) likely means YOLO detected a shadow or artifact. Log these for tuning.

The third row (no YOLO detection, but image doesn't match empty) is important -- this catches cars YOLO missed due to occlusion or unusual angle.

---

## Phase 5: Occupancy Tracker (State Machine)

**Goal:** Track each spot's state over time and detect transitions.

### Step 5.1: Create `src/occupancy_tracker.py`

Each spot maintains a state: `OPEN`, `OCCUPIED`, or `STALE`.

```python
class SpotState:
    OPEN = "OPEN"
    OCCUPIED = "OCCUPIED"
    STALE = "STALE"

class OccupancyTracker:
    def __init__(self, detector: YOLODetector, comparator: ImageComparator):
        self.detector = detector
        self.comparator = comparator
        # In-memory state cache, backed by SQLite
        self.spot_states = {}   # spot_id -> SpotState
        self.occupied_since = {} # spot_id -> datetime (when current occupation started)
        self.empty_streak = {}   # spot_id -> int (consecutive empty frames)

    def update(self, camera_id: str, image: np.ndarray, timestamp: str):
        """Called every frame. Runs detection and updates all spots for this camera."""
        cars = self.detector.detect_cars(image)
        spots = get_spots_for_camera(camera_id)  # from db

        for spot in spots:
            is_occupied_yolo = self._check_yolo(spot, cars)
            is_occupied_ssim = self._check_ssim(spot, image)
            is_occupied = self._fuse_decisions(is_occupied_yolo, is_occupied_ssim)

            # Log observation
            insert_observation(spot['id'], timestamp, is_occupied, ...)

            # Update state machine
            self._update_state(spot['id'], is_occupied, timestamp)

    def _update_state(self, spot_id: int, is_occupied: bool, timestamp: str):
        current_state = self.spot_states.get(spot_id, SpotState.OPEN)

        if is_occupied:
            self.empty_streak[spot_id] = 0

            if current_state == SpotState.OPEN:
                # Car just arrived
                self._transition(spot_id, SpotState.OPEN, SpotState.OCCUPIED, timestamp)
                self.occupied_since[spot_id] = timestamp

            elif current_state == SpotState.OCCUPIED:
                # Check for stale
                hours_occupied = (parse(timestamp) - parse(self.occupied_since[spot_id])).total_seconds() / 3600
                if hours_occupied >= config.STALE_THRESHOLD_HOURS:
                    self._transition(spot_id, SpotState.OCCUPIED, SpotState.STALE, timestamp)

        else:  # not occupied
            self.empty_streak[spot_id] = self.empty_streak.get(spot_id, 0) + 1

            if current_state in (SpotState.OCCUPIED, SpotState.STALE):
                if self.empty_streak[spot_id] >= config.OPEN_CONFIRM_FRAMES:
                    # Spot confirmed open
                    self._transition(spot_id, current_state, SpotState.OPEN, timestamp)
                    self.occupied_since.pop(spot_id, None)

    def _transition(self, spot_id, old_state, new_state, timestamp):
        self.spot_states[spot_id] = new_state
        log_state_change(spot_id, old_state, new_state, timestamp)

        if old_state in (SpotState.OCCUPIED, SpotState.STALE) and new_state == SpotState.OPEN:
            alert_system.notify_spot_opened(spot_id, timestamp)
```

**Why require 3 consecutive empty frames (OPEN_CONFIRM_FRAMES=3)?** A single frame might miss a car due to a momentary YOLO failure or a truck briefly blocking the view. Requiring 3 consecutive "empty" readings (~15 minutes at 5-min intervals) gives high confidence the car actually left. This trades latency for accuracy -- you'll know about the open spot 15 minutes after the car leaves, not instantly, but you won't get false alerts.

**Stale detection:** If a spot has been continuously occupied for 24+ hours, it transitions to `STALE`. This is useful because:
- Stale spots aren't worth alerting on (the car isn't leaving anytime soon)
- You can filter the map to show only high-turnover spots
- Stale cars might indicate abandoned vehicles or long-term permit parking

### Step 5.2: State recovery on restart

If the system crashes and restarts, it needs to recover each spot's state from the database rather than starting from a blank slate. On startup:

1. For each active spot, query the most recent `state_log` entry to get current state
2. If state is `OCCUPIED`, query the most recent `OCCUPIED` transition timestamp to populate `occupied_since`
3. Set `empty_streak` to 0 (conservative -- assume occupied until proven otherwise)

---

## Phase 6: Alert System

**Goal:** Notify when a spot opens up.

### Step 6.1: Create `src/alert_system.py`

Start simple and make it extensible:

```python
class AlertSystem:
    def __init__(self):
        self.last_alert_time = {}  # spot_id -> datetime

    def notify_spot_opened(self, spot_id: int, timestamp: str):
        # Cooldown check
        last = self.last_alert_time.get(spot_id)
        if last and (parse(timestamp) - last).total_seconds() < config.ALERT_COOLDOWN_SEC:
            return

        spot = get_spot_by_id(spot_id)
        camera = get_camera(spot['camera_id'])

        message = {
            'event': 'SPOT_OPENED',
            'spot_id': spot_id,
            'camera': camera['name'],
            'lat': camera['latitude'],
            'lon': camera['longitude'],
            'opened_at': timestamp
        }

        self._dispatch(message)
        self.last_alert_time[spot_id] = parse(timestamp)

    def _dispatch(self, message: dict):
        # Phase 1: Just log to console + write to a JSON lines file
        print(f"[ALERT] {message}")
        with open(config.ALERT_LOG_PATH, 'a') as f:
            f.write(json.dumps(message) + '\n')

        # Phase 2 (future): webhook, websocket push, SMS via Twilio, etc.
```

**Cooldown is important:** Without it, if YOLO flickers between detecting/not detecting a car at the boundary, you'd get rapid-fire alerts for the same spot. 5-minute cooldown prevents this.

---

## Phase 7: Map Generator and Dashboard

**Goal:** Visual interface showing real-time spot status.

### Step 7.1: Upgrade `src/map_generator.py`

Build on the existing `auto_map_checker.py` Folium map but add:

1. **Color-coded markers per camera:**
   - Green = has open spots right now
   - Yellow = all spots occupied but has high turnover (spots open frequently)
   - Red = all spots occupied, low turnover
   - Gray = stale (all spots occupied 24+ hours)

2. **Popup content per camera:**
   - Latest annotated frame image (with spot overlays)
   - Table showing each spot: ID, current state, how long in that state
   - Spot-level color coding (green circle = open, red = taken, gray = stale)

3. **Auto-refresh:** Add JavaScript to the HTML that reloads the map data every 5 minutes. The simplest approach is a meta refresh tag. A better approach (if you want smooth updates) is to have the map load spot data from a JSON file that gets regenerated each cycle, and use JS fetch() to poll it.

### Step 7.2: Create summary JSON endpoint

Generate a `output/spot_status.json` file on every update cycle:

```json
{
    "updated_at": "2026-02-24T12:30:00Z",
    "cameras": [
        {
            "camera_id": "0ff11926-...",
            "name": "Broadway @ 45 St",
            "lat": 40.757953,
            "lon": -73.98549,
            "spots": [
                {"id": 1, "state": "OPEN", "since": "2026-02-24T12:15:00Z"},
                {"id": 2, "state": "OCCUPIED", "since": "2026-02-24T11:00:00Z"},
                {"id": 3, "state": "STALE", "since": "2026-02-23T08:00:00Z"}
            ],
            "open_count": 1,
            "total_count": 3
        }
    ]
}
```

This JSON file is what a future API server would serve, and what the map's JavaScript can poll for live updates.

---

## Phase 8: Main Orchestrator

**Goal:** Single entry point that runs everything.

### Step 8.1: Create `src/main.py`

Two modes of operation:

**Mode 1: Learning** (`python main.py --mode learn`)
- Runs FrameCollector only
- Collects frames and logs detections for `LEARNING_DAYS`
- On completion (or manually triggered with `--discover`), runs SpotDiscovery
- Outputs validation report

**Mode 2: Monitor** (`python main.py --mode monitor`)
- Loads discovered spots from database
- Runs FrameCollector + OccupancyTracker + AlertSystem + MapGenerator in a loop
- Each cycle: fetch frames -> detect cars -> update spot states -> check alerts -> regenerate map

**Mode 3: Hybrid** (`python main.py --mode hybrid`)
- Runs monitoring AND continues collecting detection data
- Periodically re-runs spot discovery (e.g., weekly) to find new spots or remove spots that are no longer valid (construction, new signs, etc.)

```python
def main():
    args = parse_args()
    init_db()
    detector = YOLODetector()

    if args.mode == 'learn':
        collector = FrameCollector(detector)
        collector.run_forever()  # Ctrl+C to stop

    elif args.mode == 'discover':
        discovery = SpotDiscovery()
        discovery.run()
        discovery.generate_report()

    elif args.mode == 'monitor':
        comparator = ImageComparator()
        tracker = OccupancyTracker(detector, comparator)
        alerts = AlertSystem()
        map_gen = MapGenerator()

        while True:
            for camera_id in get_active_cameras():
                img = fetch_image(camera_id)
                timestamp = datetime.utcnow().isoformat()
                tracker.update(camera_id, img, timestamp)

            map_gen.generate()
            time.sleep(config.FRAME_INTERVAL_SEC)
```

---

## Implementation Order and Dependencies

Build in this exact order. Each step depends on the ones above it.

```
Step 1.1  config.py              (no dependencies)
Step 1.2  db.py                  (depends on config)
Step 1.3  yolo_detector.py       (depends on config)
  |
  v
Step 2.1  camera_selector.py     (depends on db, config)
Step 2.2  frame_collector.py     (depends on yolo_detector, db)
Step 2.3  TEST: run collector    (integration test)
  |
  v
Step 3.1  spot_discovery.py      (depends on db)
Step 3.2  reference frames       (depends on spot_discovery, db)
Step 3.3  TEST: validate spots   (visual inspection)
  |
  v
Step 4.1  image_comparator.py    (depends on config)
Step 4.2  decision fusion        (integrated into occupancy_tracker)
  |
  v
Step 5.1  occupancy_tracker.py   (depends on yolo_detector, image_comparator, db)
Step 5.2  state recovery         (part of occupancy_tracker)
  |
  v
Step 6.1  alert_system.py        (depends on db)
  |
  v
Step 7.1  map_generator.py       (depends on db)
Step 7.2  spot_status.json       (part of map_generator)
  |
  v
Step 8.1  main.py                (depends on everything)
```

---

## Python Dependencies to Add

```
# Existing (already used)
ultralytics
opencv-python
pandas
numpy
requests
folium

# New
scikit-image          # for SSIM (structural_similarity)
scikit-learn          # for DBSCAN clustering
python-dateutil       # for flexible timestamp parsing
```

SQLite is built into Python's standard library -- no install needed.

---

## Risk Factors and Mitigations

### Risk: Camera images are too low resolution for reliable YOLO detection
**Mitigation:** The existing system already works with these cameras at 0.3-0.5 confidence threshold. The temporal approach makes it more forgiving -- a single missed detection doesn't matter if the car is detected in 90% of frames.

### Risk: DBSCAN parameters produce too many / too few spot clusters
**Mitigation:** Start with `eps=25, min_samples=10` and generate the visual validation report (Step 3.3). Adjust parameters per-camera if needed -- some cameras are zoomed in (larger eps) vs zoomed out (smaller eps). Could auto-tune eps based on average detected car size per camera.

### Risk: Night / bad weather degrades detection quality
**Mitigation:** SSIM comparison layer catches cases where YOLO fails. Also, parking patterns are more predictable at night (residential streets fill up in evening, empty in morning), so even with lower per-frame accuracy, the temporal averaging smooths out errors.

### Risk: Camera goes offline or shifts angle
**Mitigation:** Frame collector already handles offline cameras (skip + continue). For angle shifts: compare background regions (not parking areas) between frames using SSIM. If the background suddenly looks different, flag the camera for re-learning.

### Risk: 7-day learning period is too long for initial testing
**Mitigation:** For development, use `LEARNING_DAYS=1` and `DBSCAN_MIN_SAMPLES=3`. You can get rough spot discovery from even a few hours of data. Use the full 7 days for production accuracy.

---

## Quick-Start for Development

1. Build Phase 1 (config, db, yolo_detector)
2. Seed `monitored_cameras` with the 6 existing camera IDs from `auto_map_checker.py`
3. Run frame_collector with `FRAME_INTERVAL_SEC=60` (1 min instead of 5) for rapid data accumulation during dev
4. After ~2 hours of collection, run spot_discovery with `LEARNING_DAYS=0.08` (~2 hours) and `DBSCAN_MIN_SAMPLES=3`
5. Visually validate discovered spots
6. Build remaining phases against real data
