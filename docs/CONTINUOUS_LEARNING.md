# Continuous Learning System

## Overview

The **Continuous Learning** system allows Last Curb to automatically adapt to changing urban landscapes without manual intervention. Cities are dynamic - construction changes parking availability, new spots appear, old spots become unavailable. This system ensures your parking data stays current.

## The Problem

Traditional parking detection systems have a **learn once, deploy forever** model:

```
Learn (7 days) → Deploy → [Data becomes stale over time]
```

**Issues:**
- New spots aren't discovered
- Construction blocks old spots but system doesn't know
- Spot characteristics change (e.g., compact car spot → full-size)
- Temporary changes (event parking, street closures) confuse the system

## The Solution

Continuous learning runs **discover + monitor simultaneously**:

```
Learn (7 days) → Deploy with Continuous Learning
                      ↓
    Monitor spots ← → Re-discover weekly → Merge changes
         ↓                                      ↓
    Track real-time              New spots, updated spots,
    occupancy                    deactivated spots
```

## How It Works

### 1. **Continuous Data Collection**

While monitoring, the system continues collecting detection data:
- Every frame is logged to database
- Detection history builds up naturally
- No separate "learning mode" needed

### 2. **Periodic Rediscovery**

Every 7 days (configurable), for each camera:
- Runs DBSCAN clustering on recent detection data
- Discovers what spots exist *right now*
- Compares to existing spot knowledge

### 3. **Intelligent Merging**

The system doesn't just replace old spots - it intelligently merges:

**New Spots:**
- If a candidate spot is >30 pixels from any existing spot → New spot discovered!
- Automatically added to monitoring
- Alerts start working immediately

**Updated Spots:**
- If spot center moved >5 pixels → Update location
- If spot size changed >10 pixels → Update dimensions
- If turnover rate changed >2 events/day → Update rate
- Uses exponential moving average (30% new data, 70% old) for smooth adaptation

**Deactivated Spots:**
- If existing spot not found in new discovery → Verify it's gone
- Check last 7 days: <5 detections nearby? → Deactivate
- Keeps historical data but stops monitoring

### 4. **Change Detection Examples**

**Construction Starts:**
```
Week 1: Spot discovered at (100, 150)
Week 3: Construction begins, no detections for 7 days
Week 4: Continuous learner checks, sees <5 detections
Result: Spot deactivated automatically
```

**New Spot Appears:**
```
Week 1: Parallel parking only
Week 2: New angled parking spots added
Week 3: Continuous learner discovers new cluster at (200, 180)
Result: New spot added, monitoring starts
```

**Spot Characteristics Change:**
```
Week 1: Spot avg size 40x30 (compact)
Week 4: Larger vehicles start parking, size becomes 50x35
Week 5: Continuous learner updates: 0.7 * 40x30 + 0.3 * 50x35
Result: Spot dimensions gradually adapt
```

## Usage

### Enable Continuous Learning

```bash
# Standard monitoring (spots never change)
python main.py --mode monitor

# Continuous learning (adapts to city changes)
python main.py --mode monitor --continuous-learn
```

### Configuration

Edit [src/config.py](../src/config.py):

```python
# How often to re-run spot discovery
REDISCOVERY_INTERVAL_HOURS = 168  # 7 days

# Matching threshold for existing spots
SPOT_MATCH_THRESHOLD_PIXELS = 30

# Exponential moving average weight for updates
SPOT_UPDATE_ALPHA = 0.3  # 30% new, 70% old
```

### Monitoring Continuous Learning

The system logs all changes:

```
📚 Continuous Learning Update:
  New spots discovered: 2
  Spots updated: 1
  Spots deactivated: 1
```

**Statistics printed every 10 rounds:**
```
Continuous Learning Statistics
Discovery runs: 4
New spots found: 7
Spots updated: 12
Spots deactivated: 3
```

## Architecture

### Data Flow

```
┌─────────────────────────────────────────────────────────┐
│                  Monitoring Loop                        │
│                                                         │
│  Every 5 minutes:                                       │
│  1. Fetch frames                                        │
│  2. Run YOLO detection                                  │
│  3. Log detections to database ← [Builds history]       │
│  4. Update spot occupancy                               │
│  5. Generate alerts                                     │
│                                                         │
│  Every 10 rounds:                                       │
│  6. Check if rediscovery needed ← [Continuous Learning] │
│                                                         │
└─────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────┐
│              Continuous Learner                         │
│                                                         │
│  For each camera needing update:                        │
│  1. Query recent detections (last 7 days)               │
│  2. Run DBSCAN clustering                               │
│  3. Match candidates to existing spots                  │
│  4. Create new spots                                    │
│  5. Update existing spots (EMA)                         │
│  6. Deactivate missing spots                            │
│  7. Reload tracker state                                │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

### Class: `ContinuousLearner`

**Key Methods:**

- `should_rediscover(camera_id)` - Check if it's time to re-run discovery
- `discover_and_merge(camera_id)` - Run discovery and intelligently merge
- `_find_matching_spot(candidate, existing_spots)` - Match new to old spots
- `_should_update_spot(existing, candidate)` - Determine if update needed
- `_update_spot_characteristics(spot_id, new_data)` - Update with EMA
- `_confirm_spot_gone(spot)` - Verify spot truly disappeared
- `update_all_cameras()` - Check all cameras for updates

## Performance Impact

**Memory:**
- Minimal: ~1 MB for learner state
- Detection data already stored for monitoring

**CPU:**
- Discovery runs once per week per camera
- Takes ~2-3 seconds per camera
- Non-blocking: doesn't delay monitoring

**Database:**
- Reads: Query detections from last 7 days
- Writes: Insert new spots, update existing spots
- Minimal impact: Uses indexes efficiently

**Monitoring Latency:**
- Discovery runs in background
- No impact on real-time tracking
- Spot reloading takes <1 second

## Best Practices

### 1. **Start with Standard Mode**

Run standard monitoring for 2-4 weeks first:
```bash
python main.py --mode monitor
```

This establishes baseline spot knowledge before enabling adaptation.

### 2. **Enable Continuous Learning**

After baseline established:
```bash
python main.py --mode monitor --continuous-learn
```

### 3. **Monitor the Logs**

Watch for:
- Unexpected new spots (might be temporary parking)
- Mass deactivations (check camera online/offline)
- Spot position drift (camera angle may have shifted)

### 4. **Tune Rediscovery Interval**

Adjust based on your city:
- **Stable areas:** 14-30 days
- **Construction zones:** 3-7 days
- **Event-heavy areas:** 7 days

### 5. **Review Changes**

Periodically check:
```bash
python main.py --mode status
```

Verify spot counts match reality.

## Edge Cases

### Camera Angle Shift

**Problem:** Camera shifts due to wind/maintenance → all spots appear to move

**Detection:** Many spots update simultaneously

**Mitigation:** System uses EMA (30% new, 70% old) so gradual shifts are handled smoothly. Sudden shifts require manual review.

### Temporary Events

**Problem:** Street fair blocks parking for 1 day → spots deactivated incorrectly

**Mitigation:** Deactivation requires <5 detections over 7 days, so single-day events don't trigger it.

### New Construction

**Problem:** Parking lot demolished → spots need immediate deactivation

**Benefit:** Continuous learning detects within 7 days and deactivates automatically!

### Seasonal Patterns

**Problem:** Winter: cars bigger (snow), Summer: bikes in bike lanes

**Benefit:** Spot dimensions update via EMA to adapt to seasonal vehicle size changes.

## Comparison: Standard vs Continuous Learning

| Scenario | Standard Mode | Continuous Learning |
|----------|--------------|-------------------|
| New spot appears | Never detected | Discovered within 7 days |
| Construction blocks spot | Keeps alerting (false positives) | Deactivated within 7 days |
| Spot shifts 10 pixels | Wrong location forever | Updates smoothly |
| Camera angle changes | All spots wrong | Gradually corrects |
| Seasonal vehicle changes | Mismatched sizes | Adapts dimensions |
| Temporary street closure | Confusing state changes | Ignores (uses 7-day history) |

## Statistics Tracking

The continuous learner maintains statistics accessible via:

```python
from continuous_learner import ContinuousLearner

learner = ContinuousLearner()
# ... after running ...
learner.print_statistics()
```

**Output:**
```
Continuous Learning Statistics
Discovery runs: 52        # Once per week for a year
New spots found: 23       # 23 new spots appeared
Spots updated: 147        # 147 spot updates
Spots deactivated: 8      # 8 spots became unavailable
```

## Testing Continuous Learning

### Quick Test

```bash
# Collect data for 1 hour
python main.py --mode learn --interval 60 --rounds 60

# Enable continuous learning with short interval (for testing)
python -c "
from continuous_learner import ContinuousLearner
learner = ContinuousLearner(rediscovery_interval_hours=1)  # 1 hour for testing
summary = learner.update_all_cameras()
print(summary)
"
```

### Simulating Changes

1. **Add a new spot:** Park a car in a new location for several detection cycles
2. **Remove a spot:** Block a spot with a barrier
3. **Move a spot:** Shift parking lines (if possible)
4. **Run continuous learning:** Should detect all changes!

## Future Enhancements

### 1. **Change Confidence Scoring**

Track how confident we are in each change:
- High confidence: Many detections support change
- Low confidence: Borderline cases

### 2. **Predictive Adaptation**

Learn patterns:
- Construction typically lasts 3-6 months
- Event parking patterns
- Seasonal trends

### 3. **Manual Review Interface**

Flag uncertain changes for human review:
- "Spot moved 50 pixels - review needed"
- "10 spots deactivated at once - camera issue?"

### 4. **Change Notifications**

Alert operators about significant changes:
- Email: "3 new spots discovered on Main St"
- Dashboard: "Spot #42 deactivated - construction detected"

### 5. **Historical Analysis**

Track spot lifecycle:
- When was spot created?
- How many times has it been updated?
- Average lifetime of spots in this area?

## Conclusion

Continuous learning transforms Last Curb from a **static snapshot** into a **living system** that adapts to your city's ever-changing landscape. Enable it with a single flag and never worry about stale parking data again.

```bash
python main.py --mode monitor --continuous-learn
```

**The city changes. Your parking system should too.** 🚗→🏗️→🚕
