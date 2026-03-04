# Last Curb - Real-Time Parking Detection System

An intelligent parking spot detection system that automatically discovers and monitors curbside parking availability using NYC traffic cameras, YOLO object detection, and temporal pattern analysis.

## Overview

Last Curb transforms static traffic camera images into a real-time parking availability service. Instead of manually labeling parking spots, the system learns where spots exist by observing car patterns over time, then continuously monitors those spots and alerts when they become available.

### Key Features

- **Automatic Spot Discovery**: Uses DBSCAN clustering on temporal car detection data to automatically find parking spots
- **Continuous Learning** ⭐: Adapts to changing city landscapes - discovers new spots, detects when spots become unavailable, updates spot characteristics as they change
- **Real-Time Monitoring**: Tracks occupancy state for each spot with a state machine (OPEN/OCCUPIED/STALE)
- **Dual Detection System**: Combines YOLO object detection with SSIM image comparison for robust accuracy
- **Smart Alerts**: Notifies when spots open up, with cooldown to prevent spam
- **Interactive Map**: Live Folium map showing parking availability across the city
- **Temporal Intelligence**: Identifies stale cars (24h+ occupation) and distinguishes high-turnover vs low-turnover spots

## Architecture

```
NYC Traffic Camera API (~200 cameras)
           |
           v
    FrameCollector (daemon)
    Captures frames every 5 min
           |
    +------+------+
    |             |
YOLODetector  ImageComparator
    |             |
    v             v
DetectionLogger → SQLite
           |
    +------+------+
    |             |
SpotDiscovery  OccupancyTracker
(DBSCAN)       (State Machine)
    |             |
    v             v
spots table   AlertSystem
                  |
                  v
            MapGenerator
         (Live Folium Map)
```

## Installation

1. **Clone the repository**

```bash
cd Last_Curb
```

2. **Install dependencies**

```bash
pip install -r requirements.txt
```

3. **Verify YOLO model**

Ensure `models/yolov8m.pt` exists. If not, it will be downloaded automatically on first run.

## Quick Start

### 1. Initial Setup

Seed the database with known-good cameras:

```bash
cd src
python main.py --mode setup
```

This adds 6 pre-verified cameras that show curbside parking.

### 2. Learning Mode

Collect frames and detections for 7 days:

```bash
python main.py --mode learn
```

For testing with shorter intervals:

```bash
python main.py --mode learn --interval 60 --rounds 100
```

This collects 100 frames at 1-minute intervals (~1.5 hours).

### 3. Spot Discovery

After collecting data, discover parking spots:

```bash
python main.py --mode discover
```

For testing with shorter learning period:

```bash
python main.py --mode discover --days 0.1 --min-samples 5
```

This analyzes ~2.4 hours of data with relaxed parameters.

### 4. Monitoring Mode

Start real-time monitoring:

```bash
python main.py --mode monitor
```

The system will:
- Check all spots every 5 minutes
- Send alerts when spots open
- Update the interactive map at `output/nyc_open_spots_map.html`
- Log status to `output/spot_status.json`

### 5. Enable Continuous Learning (Optional but Recommended)

For systems that adapt to city changes automatically:

```bash
python main.py --mode monitor --continuous-learn
```

This enables:
- ✅ **Auto-discovery of new spots** (construction zones, new parking areas)
- ✅ **Auto-deactivation of unavailable spots** (construction, no parking signs)
- ✅ **Spot characteristic updates** (size changes, turnover rate adjustments)
- ✅ **Weekly re-discovery** runs automatically in background

See [CONTINUOUS_LEARNING.md](docs/CONTINUOUS_LEARNING.md) for details.

### 6. Check Status

View current system state:

```bash
python main.py --mode status
```

## Project Structure

```
Last_Curb/
  src/
    config.py              # Configuration constants
    db.py                  # SQLite database schema and queries
    yolo_detector.py       # YOLO wrapper for car detection
    image_comparator.py    # SSIM-based image comparison
    frame_collector.py     # Frame capture daemon
    spot_discovery.py      # DBSCAN spot clustering
    occupancy_tracker.py   # Per-spot state machine
    alert_system.py        # Notification system
    map_generator.py       # Folium map generator
    camera_selector.py     # Camera filtering utility
    main.py                # Main orchestrator

  data/
    lastcurb.db            # SQLite database (created at runtime)
    frames/                # Captured frames organized by camera
    nyc_cameras_full.csv   # NYC camera list

  models/
    yolov8m.pt             # YOLO model weights

  output/
    nyc_open_spots_map.html      # Interactive map
    spot_status.json              # Current spot status (for API)
    alerts.jsonl                  # Alert log
    spot_discovery_report.txt     # Discovery analysis
    annotated_output/             # Annotated detection images

  docs/
    workplan_realtime_rewrite.md  # Implementation workplan
```

## Configuration

All parameters are centralized in [src/config.py](src/config.py):

**Key Settings:**

- `FRAME_INTERVAL_SEC`: Time between frame captures (default: 300 = 5 min)
- `LEARNING_DAYS`: Days of data for spot discovery (default: 7)
- `DBSCAN_EPS`: Clustering radius in pixels (default: 25)
- `DBSCAN_MIN_SAMPLES`: Minimum detections to form a spot (default: 10)
- `OPEN_CONFIRM_FRAMES`: Consecutive empty frames to confirm spot is open (default: 3)
- `STALE_THRESHOLD_HOURS`: Hours before marking spot as stale (default: 24)
- `SSIM_CHANGE_THRESHOLD`: Image similarity threshold (default: 0.85)
- `ALERT_COOLDOWN_SEC`: Cooldown between alerts for same spot (default: 300)

## How It Works

### 1. Spot Discovery

The system uses **DBSCAN clustering** on car detection center points to automatically discover parking spots:

- Cars parked in the same spot create tight clusters in (x, y) space
- Drive-through traffic creates scattered, non-repeating points
- Parameters:
  - `eps=25`: Points within 25 pixels are considered the same spot
  - `min_samples=10`: Minimum 10 detections to qualify as a spot

**Filtering:**
- Rejects spots with <2 turnover events (abandoned cars)
- Rejects spots occupied >95% of time (bus stops, fixtures)

### 2. Occupancy Tracking

Each spot maintains a state machine:

```
    OPEN ←→ OCCUPIED → STALE
```

**Transitions:**
- `OPEN → OCCUPIED`: Car detected at spot
- `OCCUPIED → STALE`: Continuously occupied for 24+ hours
- `OCCUPIED/STALE → OPEN`: 3 consecutive empty frames (15 min)

### 3. Detection Fusion

Combines YOLO and SSIM for robust detection:

| YOLO     | SSIM     | Decision  | Reason                |
|----------|----------|-----------|-----------------------|
| Car      | Changed  | Occupied  | Both agree            |
| Car      | Empty    | Occupied  | Trust YOLO            |
| Empty    | Changed  | Occupied  | YOLO missed car       |
| Empty    | Empty    | Open      | Both agree            |

This handles:
- YOLO false negatives (occlusion, unusual angles)
- YOLO false positives (shadows, artifacts)
- Lighting changes (SSIM handles this well)

## Advanced Usage

### Camera Selection

Add more cameras interactively:

```bash
cd src
python camera_selector.py --interactive --area Manhattan --max 20
```

List monitored cameras:

```bash
python camera_selector.py --list
```

### Individual Module Testing

Test YOLO detector:

```bash
python yolo_detector.py
```

Test spot discovery:

```bash
python spot_discovery.py --camera <camera_id> --days 1
```

Test image comparator:

```bash
python image_comparator.py
```

Test occupancy tracker:

```bash
python occupancy_tracker.py
```

### Custom Alert Systems

The alert system is extensible. See [src/alert_system.py](src/alert_system.py) for webhook and email implementations.

## Database Schema

SQLite database with 8 tables:

- `detections`: Raw YOLO detections (bbox, confidence, timestamp)
- `spots`: Discovered parking spots (center, avg dimensions, turnover rate)
- `observations`: Per-spot occupancy checks (is_occupied, yolo_conf, ssim_score)
- `state_log`: State transition history (OPEN/OCCUPIED/STALE changes)
- `reference_frames`: Empty spot reference images for SSIM
- `monitored_cameras`: Active camera metadata
- Additional indexes for fast temporal queries

## Performance

**Collection:**
- ~10-20 cameras: ~30-60 seconds per round
- Frame size: ~50KB per JPEG
- Storage: ~280MB/day for 20 cameras

**Discovery:**
- Processes 7 days of data for 6 cameras in ~2-3 minutes
- DBSCAN scales O(n log n) with YOLO detections

**Monitoring:**
- ~5-10 seconds per camera
- Real-time state updates
- Map regeneration: <1 second

## Troubleshooting

**No spots discovered:**
- Ensure learning mode ran for sufficient time
- Try reducing `--min-samples` parameter
- Check that cameras show actual curbside parking (not highways)

**False positives (spots always occupied):**
- Increase `MAX_OCCUPANCY_RATE` in config
- Increase `MIN_TURNOVER_EVENTS` in config

**False negatives (spots never occupied):**
- Lower `DBSCAN_MIN_SAMPLES` parameter
- Lower `OPEN_CONFIRM_FRAMES` for faster state changes

**YOLO missing cars:**
- Lower `YOLO_CONF_THRESHOLD` (may increase false positives)
- The SSIM layer should catch most YOLO misses

**Camera offline:**
- System automatically skips offline cameras and continues
- Check camera status at https://webcams.nyctmc.org/

## Future Enhancements

- [ ] REST API for spot status
- [ ] WebSocket live updates
- [ ] SMS/Push notification support
- [ ] Historical occupancy charts
- [ ] Predictive availability (ML on temporal patterns)
- [ ] User-specific area subscriptions
- [ ] Mobile app
- [ ] Multi-city support

## Dependencies

- **ultralytics**: YOLOv8 object detection
- **opencv-python**: Image processing
- **scikit-image**: SSIM structural similarity
- **scikit-learn**: DBSCAN clustering
- **folium**: Interactive maps
- **pandas**: Data processing
- **requests**: API calls

See [requirements.txt](requirements.txt) for full list.

## License

[Your License Here]

## Credits

Built on NYC DOT's public traffic camera API.
YOLO model from Ultralytics.

## Contact

[Your Contact Info]
