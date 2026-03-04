"""
Create visualizations of the Last Curb parking detection system.
"""

import matplotlib.pyplot as plt
import matplotlib.patches as patches
import numpy as np
import cv2
from datetime import datetime
import db
import json

def visualize_detection_heatmap(camera_id: str, output_path: str = None):
    """Create a heatmap showing where cars were detected."""
    db.init_db()

    # Get all detections for this camera
    conn = db.get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT center_x, center_y, bbox_x1, bbox_y1, bbox_x2, bbox_y2, timestamp
        FROM detections
        WHERE camera_id = ?
        ORDER BY timestamp
    """, (camera_id,))

    detections = cursor.fetchall()

    if not detections:
        print(f"No detections found for camera {camera_id}")
        return

    print(f"Found {len(detections)} detections")

    # Get camera frame to overlay on
    cursor.execute("""
        SELECT frame_path FROM detections
        WHERE camera_id = ?
        LIMIT 1
    """, (camera_id,))

    frame_path = cursor.fetchone()[0]
    image = cv2.imread(frame_path)
    image_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    # Create figure
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 6))

    # Left plot: All detection boxes
    ax1.imshow(image_rgb)
    ax1.set_title(f'All Detections (n={len(detections)})', fontsize=14, fontweight='bold')

    colors = plt.cm.rainbow(np.linspace(0, 1, len(detections)))

    for i, (cx, cy, x1, y1, x2, y2, ts) in enumerate(detections):
        rect = patches.Rectangle(
            (x1, y1), x2-x1, y2-y1,
            linewidth=2, edgecolor=colors[i], facecolor='none', alpha=0.6
        )
        ax1.add_patch(rect)
        ax1.plot(cx, cy, 'o', color=colors[i], markersize=8)

    ax1.axis('off')

    # Right plot: Heatmap of detection centers
    ax2.imshow(image_rgb, alpha=0.5)
    ax2.set_title('Detection Density Heatmap', fontsize=14, fontweight='bold')

    centers_x = [d[0] for d in detections]
    centers_y = [d[1] for d in detections]

    # Create 2D histogram
    heatmap, xedges, yedges = np.histogram2d(
        centers_x, centers_y,
        bins=[20, 15],
        range=[[0, image.shape[1]], [0, image.shape[0]]]
    )

    extent = [xedges[0], xedges[-1], yedges[-1], yedges[0]]
    im = ax2.imshow(heatmap.T, extent=extent, cmap='hot', alpha=0.7, interpolation='bilinear')

    # Mark discovered spot
    spots = db.get_spots_for_camera(camera_id)
    for spot in spots:
        ax2.plot(spot['center_x'], spot['center_y'], 'g*', markersize=20,
                markeredgecolor='white', markeredgewidth=2)
        ax2.text(spot['center_x'], spot['center_y'] - 20, f"Spot {spot['id']}",
                color='white', fontsize=12, fontweight='bold',
                ha='center', bbox=dict(boxstyle='round', facecolor='green', alpha=0.8))

    plt.colorbar(im, ax=ax2, label='Detection Count')
    ax2.axis('off')

    plt.tight_layout()

    if output_path is None:
        output_path = '../output/detection_visualization.png'

    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"Saved visualization to {output_path}")

    conn.close()
    return output_path


def create_system_diagram(output_path: str = None):
    """Create a visual diagram showing system status."""
    db.init_db()

    # Gather statistics
    conn = db.get_connection()
    cursor = conn.cursor()

    cursor.execute('SELECT COUNT(*) FROM monitored_cameras WHERE is_active = 1')
    num_cameras = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM spots WHERE is_active = 1')
    num_spots = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM detections')
    num_detections = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM observations')
    num_observations = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM state_log')
    num_state_changes = cursor.fetchone()[0]

    # Get spot states
    cursor.execute("""
        SELECT new_state, COUNT(*)
        FROM (
            SELECT spot_id, new_state,
                   ROW_NUMBER() OVER (PARTITION BY spot_id ORDER BY changed_at DESC) as rn
            FROM state_log
        )
        WHERE rn = 1
        GROUP BY new_state
    """)

    state_counts = dict(cursor.fetchall())

    conn.close()

    # Create visualization
    fig, ax = plt.subplots(figsize=(12, 8))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.axis('off')

    # Title
    ax.text(5, 9.5, 'Last Curb System Status',
            fontsize=24, fontweight='bold', ha='center')
    ax.text(5, 9, f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
            fontsize=12, ha='center', style='italic')

    # Data pipeline flow
    flow_y = 7.5
    boxes = [
        ('NYC Cameras', num_cameras, 1),
        ('Detections', num_detections, 3),
        ('Discovered Spots', num_spots, 5),
        ('Observations', num_observations, 7),
        ('State Changes', num_state_changes, 9)
    ]

    for label, count, x in boxes:
        # Box
        rect = patches.FancyBboxPatch(
            (x-0.4, flow_y-0.3), 0.8, 0.6,
            boxstyle="round,pad=0.1",
            edgecolor='steelblue', facecolor='lightblue', linewidth=2
        )
        ax.add_patch(rect)

        # Label
        ax.text(x, flow_y + 0.1, label, ha='center', fontsize=11, fontweight='bold')
        ax.text(x, flow_y - 0.1, str(count), ha='center', fontsize=14, fontweight='bold')

        # Arrow
        if x < 9:
            ax.annotate('', xy=(x+0.6, flow_y), xytext=(x+0.4, flow_y),
                       arrowprops=dict(arrowstyle='->', lw=2, color='steelblue'))

    # Spot status breakdown
    status_y = 5.5
    ax.text(5, status_y + 0.8, 'Current Spot Status',
            fontsize=16, fontweight='bold', ha='center')

    statuses = [
        ('OPEN', state_counts.get('OPEN', 0), 'green'),
        ('OCCUPIED', state_counts.get('OCCUPIED', 0), 'red'),
        ('STALE', state_counts.get('STALE', 0), 'gray')
    ]

    bar_x = 2.5
    bar_width = 1.2
    max_count = max([s[1] for s in statuses]) if statuses else 1

    for i, (label, count, color) in enumerate(statuses):
        x = bar_x + i * 1.8
        height = (count / max(max_count, 1)) * 2

        # Bar
        rect = patches.Rectangle(
            (x, status_y - 2), bar_width, height,
            facecolor=color, edgecolor='black', linewidth=2, alpha=0.7
        )
        ax.add_patch(rect)

        # Label
        ax.text(x + bar_width/2, status_y - 2.5, label,
                ha='center', fontsize=11, fontweight='bold')
        ax.text(x + bar_width/2, status_y - 2 + height + 0.2, str(count),
                ha='center', fontsize=14, fontweight='bold')

    # System info
    info_y = 1.5
    info_text = f"""
    System Information:
    • Cameras monitored: {num_cameras}
    • Total detections collected: {num_detections}
    • Parking spots discovered: {num_spots}
    • Occupancy observations: {num_observations}
    • State transitions logged: {num_state_changes}
    """

    ax.text(5, info_y, info_text, ha='center', fontsize=11,
            bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5),
            family='monospace')

    plt.tight_layout()

    if output_path is None:
        output_path = '../output/system_status_diagram.png'

    plt.savefig(output_path, dpi=150, bbox_inches='tight', facecolor='white')
    print(f"Saved system diagram to {output_path}")

    return output_path


def show_annotated_frame(camera_id: str, output_path: str = None):
    """Display an annotated frame with detections and spot overlay."""
    db.init_db()

    # Get latest frame with detections
    conn = db.get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT frame_path, timestamp
        FROM detections
        WHERE camera_id = ?
        ORDER BY timestamp DESC
        LIMIT 1
    """, (camera_id,))

    result = cursor.fetchone()
    if not result:
        print("No frames found")
        return

    frame_path, timestamp = result

    # Get detections for this frame
    cursor.execute("""
        SELECT bbox_x1, bbox_y1, bbox_x2, bbox_y2, center_x, center_y, confidence
        FROM detections
        WHERE camera_id = ? AND timestamp = ?
    """, (camera_id, timestamp))

    detections = cursor.fetchall()

    # Get spots for this camera
    spots = db.get_spots_for_camera(camera_id)

    conn.close()

    # Load image
    image = cv2.imread(frame_path)
    image_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    # Create figure
    fig, ax = plt.subplots(figsize=(14, 10))
    ax.imshow(image_rgb)

    # Draw detection boxes
    for x1, y1, x2, y2, cx, cy, conf in detections:
        rect = patches.Rectangle(
            (x1, y1), x2-x1, y2-y1,
            linewidth=2, edgecolor='lime', facecolor='none'
        )
        ax.add_patch(rect)

        # Confidence label
        ax.text(x1, y1-5, f'{conf:.2f}', color='lime', fontsize=10,
                fontweight='bold', bbox=dict(boxstyle='round', facecolor='black', alpha=0.7))

    # Draw spot markers
    for spot in spots:
        # Spot region box
        x1 = spot['center_x'] - spot['avg_bbox_w']/2
        y1 = spot['center_y'] - spot['avg_bbox_h']/2
        x2 = spot['center_x'] + spot['avg_bbox_w']/2
        y2 = spot['center_y'] + spot['avg_bbox_h']/2

        rect = patches.Rectangle(
            (x1, y1), x2-x1, y2-y1,
            linewidth=3, edgecolor='yellow', facecolor='none', linestyle='--'
        )
        ax.add_patch(rect)

        # Spot marker
        ax.plot(spot['center_x'], spot['center_y'], 'r*', markersize=20,
                markeredgecolor='white', markeredgewidth=2)

        # Spot label
        ax.text(spot['center_x'], spot['center_y'] - 30, f"SPOT {spot['id']}",
                color='white', fontsize=14, fontweight='bold', ha='center',
                bbox=dict(boxstyle='round', facecolor='red', alpha=0.8))

    # Title
    camera = db.get_camera(camera_id)
    title = f"{camera['name']} - {len(detections)} car(s) detected"
    ax.set_title(title, fontsize=16, fontweight='bold', pad=20)

    # Legend
    legend_elements = [
        patches.Patch(facecolor='none', edgecolor='lime', linewidth=2, label='Car Detection'),
        patches.Patch(facecolor='none', edgecolor='yellow', linewidth=2, linestyle='--', label='Parking Spot'),
    ]
    ax.legend(handles=legend_elements, loc='upper right', fontsize=12)

    ax.axis('off')
    plt.tight_layout()

    if output_path is None:
        output_path = '../output/annotated_frame_detailed.png'

    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"Saved annotated frame to {output_path}")

    return output_path


if __name__ == "__main__":
    print("Creating visualizations...\n")

    # Get camera ID
    db.init_db()
    cameras = db.get_active_cameras()
    camera_id = cameras[0]['camera_id']

    print(f"Camera: {cameras[0]['name']}\n")

    # Generate visualizations
    print("1. Detection heatmap...")
    visualize_detection_heatmap(camera_id)

    print("\n2. System status diagram...")
    create_system_diagram()

    print("\n3. Annotated frame...")
    show_annotated_frame(camera_id)

    print("\n✓ All visualizations complete!")
    print("\nGenerated files:")
    print("  - output/detection_visualization.png")
    print("  - output/system_status_diagram.png")
    print("  - output/annotated_frame_detailed.png")
