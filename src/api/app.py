"""
Last Curb API Server
Flask REST API with WebSocket support for real-time parking spot updates
"""
import os
from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from flask_socketio import SocketIO
import io

# Import services
from spot_service import get_all_spots, get_spot_by_id, get_system_stats, get_spot_status_path
from camera_service import get_camera_image, get_spot_overlay_image, get_camera_info
from file_watcher import SpotStatusWatcher
from websocket_handler import WebSocketHandler


# Initialize Flask app
app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'
CORS(app)

# Initialize Socket.IO with eventlet
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

# Initialize WebSocket handler
ws_handler = WebSocketHandler(socketio)

# Initialize file watcher
spot_status_file = get_spot_status_path()
file_watcher = SpotStatusWatcher(spot_status_file, ws_handler.handle_file_changes)


# ============================================================
# REST API Endpoints
# ============================================================

@app.route('/')
def index():
    """API root - show available endpoints"""
    return jsonify({
        'service': 'Last Curb Parking API',
        'version': '1.0.0',
        'endpoints': {
            'GET /api/spots': 'Get all parking spots (optional: ?lat=X&lng=Y&radius=5000)',
            'GET /api/spots/:id': 'Get detailed spot information',
            'GET /api/cameras/:id/image': 'Get camera feed (proxied)',
            'GET /api/cameras/:id/spot-overlay': 'Get camera feed with spots highlighted',
            'GET /api/cameras/:id/info': 'Get camera metadata',
            'GET /api/stats': 'Get system statistics',
            'GET /health': 'Health check'
        },
        'websocket': {
            'url': 'ws://localhost:5000',
            'events': {
                'client->server': ['join'],
                'server->client': ['initial_data', 'spot_update', 'new_spot', 'spot_deactivated']
            }
        }
    })


@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({
        'status': 'healthy',
        'connected_clients': ws_handler.get_client_count()
    })


@app.route('/api/spots')
def get_spots():
    """
    Get all parking spots

    Query parameters:
        lat (float): User latitude
        lng (float): User longitude
        radius (int): Search radius in meters (default: no limit)

    Returns:
        JSON array of spots with distance from user location
    """
    try:
        # Parse query parameters
        lat = request.args.get('lat', type=float)
        lng = request.args.get('lng', type=float)
        radius = request.args.get('radius', type=int)

        # Get spots
        result = get_all_spots(user_lat=lat, user_lon=lng, radius_meters=radius)

        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/spots/<int:spot_id>')
def get_spot(spot_id):
    """
    Get detailed information about a specific spot

    Args:
        spot_id: Spot ID

    Returns:
        JSON object with spot details and history
    """
    try:
        spot = get_spot_by_id(spot_id)

        if spot:
            return jsonify(spot)
        else:
            return jsonify({'error': f'Spot {spot_id} not found'}), 404

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/cameras/<camera_id>/image')
def get_camera_feed(camera_id):
    """
    Get camera feed (proxied from NYC API with caching)

    Args:
        camera_id: Camera UUID

    Returns:
        JPEG image
    """
    try:
        image_bytes = get_camera_image(camera_id)

        if image_bytes:
            return send_file(
                io.BytesIO(image_bytes),
                mimetype='image/jpeg',
                as_attachment=False,
                download_name=f'camera_{camera_id}.jpg'
            )
        else:
            return jsonify({'error': 'Failed to fetch camera image'}), 404

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/cameras/<camera_id>/spot-overlay')
def get_camera_overlay(camera_id):
    """
    Get camera feed with parking spots highlighted

    Args:
        camera_id: Camera UUID

    Query parameters:
        spot_id (int): Specific spot to highlight (optional)

    Returns:
        JPEG image with overlays
    """
    try:
        spot_id = request.args.get('spot_id', type=int)

        image_bytes = get_spot_overlay_image(camera_id, spot_id)

        if image_bytes:
            return send_file(
                io.BytesIO(image_bytes),
                mimetype='image/jpeg',
                as_attachment=False,
                download_name=f'camera_{camera_id}_overlay.jpg'
            )
        else:
            return jsonify({'error': 'Failed to generate overlay'}), 404

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/cameras/<camera_id>/info')
def get_camera(camera_id):
    """
    Get camera metadata

    Args:
        camera_id: Camera UUID

    Returns:
        JSON object with camera info
    """
    try:
        camera = get_camera_info(camera_id)

        if camera:
            return jsonify(camera)
        else:
            return jsonify({'error': f'Camera {camera_id} not found'}), 404

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/stats')
def get_stats():
    """
    Get system-wide statistics

    Returns:
        JSON object with system stats
    """
    try:
        stats = get_system_stats()
        return jsonify(stats)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# Error Handlers
# ============================================================

@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors"""
    return jsonify({'error': 'Endpoint not found'}), 404


@app.errorhandler(500)
def internal_error(error):
    """Handle 500 errors"""
    return jsonify({'error': 'Internal server error'}), 500


# ============================================================
# Application Startup
# ============================================================

def start_server():
    """Start the Flask server with WebSocket support"""
    # Start file watcher
    file_watcher.start()

    print("=" * 60)
    print("Last Curb API Server Starting")
    print("=" * 60)
    print(f"REST API: http://localhost:5000")
    print(f"WebSocket: ws://localhost:5000")
    print(f"Watching: {spot_status_file}")
    print("=" * 60)

    try:
        # Run with eventlet for WebSocket support
        # Use PORT from environment variable (Railway) or default to 5000
        port = int(os.environ.get('PORT', 5000))
        socketio.run(app, host='0.0.0.0', port=port, debug=True, use_reloader=False)
    except KeyboardInterrupt:
        print("\nShutting down...")
        file_watcher.stop()


if __name__ == '__main__':
    start_server()
