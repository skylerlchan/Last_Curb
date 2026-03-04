"""
WebSocket Handler - Socket.IO event handlers and broadcast logic
"""
from flask_socketio import SocketIO, emit
from typing import Dict


class WebSocketHandler:
    """Manages WebSocket connections and broadcasts"""

    def __init__(self, socketio: SocketIO):
        """
        Initialize WebSocket handler

        Args:
            socketio: Flask-SocketIO instance
        """
        self.socketio = socketio
        self.connected_clients = set()

        # Register event handlers
        socketio.on_event('connect', self.handle_connect)
        socketio.on_event('disconnect', self.handle_disconnect)
        socketio.on_event('join', self.handle_join)

    def handle_connect(self):
        """Handle client connection"""
        from flask import request
        client_id = request.sid
        self.connected_clients.add(client_id)
        print(f"Client connected: {client_id} (Total: {len(self.connected_clients)})")

    def handle_disconnect(self):
        """Handle client disconnection"""
        from flask import request
        client_id = request.sid
        if client_id in self.connected_clients:
            self.connected_clients.remove(client_id)
        print(f"Client disconnected: {client_id} (Total: {len(self.connected_clients)})")

    def handle_join(self):
        """
        Handle client join request
        Client is requesting initial spot data
        """
        from flask import request
        print(f"Client joined: {request.sid}")

        # Import here to avoid circular import
        from spot_service import get_all_spots

        # Send current spot list to the joining client
        spots_data = get_all_spots()
        emit('initial_data', spots_data)
        print(f"Sent initial data to {request.sid}: {spots_data.get('total_count', 0)} spots")

    def broadcast_spot_update(self, spot_id: int, camera_id: str, camera_name: str,
                             old_state: str, new_state: str, since: str,
                             latitude: float, longitude: float, area: str):
        """
        Broadcast spot state change to all connected clients

        Args:
            spot_id: Spot ID
            camera_id: Camera UUID
            camera_name: Camera location name
            old_state: Previous state
            new_state: New state
            since: Timestamp of state change
            latitude: Camera latitude
            longitude: Camera longitude
            area: Area/borough
        """
        data = {
            'spot_id': spot_id,
            'camera_id': camera_id,
            'camera_name': camera_name,
            'old_state': old_state,
            'new_state': new_state,
            'since': since,
            'latitude': latitude,
            'longitude': longitude,
            'area': area
        }

        self.socketio.emit('spot_update', data)
        print(f"Broadcasted spot update: Spot #{spot_id} {old_state} → {new_state}")

    def broadcast_new_spot(self, spot_id: int, camera_id: str, camera_name: str,
                          state: str, since: str, latitude: float, longitude: float,
                          area: str, turnover_rate: float):
        """
        Broadcast new spot discovery to all connected clients

        Args:
            spot_id: Spot ID
            camera_id: Camera UUID
            camera_name: Camera location name
            state: Initial state
            since: Discovery timestamp
            latitude: Camera latitude
            longitude: Camera longitude
            area: Area/borough
            turnover_rate: Turnover rate
        """
        data = {
            'spot_id': spot_id,
            'camera_id': camera_id,
            'camera_name': camera_name,
            'state': state,
            'since': since,
            'latitude': latitude,
            'longitude': longitude,
            'area': area,
            'turnover_rate': turnover_rate
        }

        self.socketio.emit('new_spot', data)
        print(f"Broadcasted new spot: Spot #{spot_id} at {camera_name}")

    def broadcast_spot_deactivated(self, spot_id: int, camera_id: str, reason: str = 'deactivated'):
        """
        Broadcast spot deactivation to all connected clients

        Args:
            spot_id: Spot ID
            camera_id: Camera UUID
            reason: Reason for deactivation
        """
        data = {
            'spot_id': spot_id,
            'camera_id': camera_id,
            'reason': reason
        }

        self.socketio.emit('spot_deactivated', data)
        print(f"Broadcasted spot deactivation: Spot #{spot_id}")

    def handle_file_changes(self, changes: Dict):
        """
        Handle changes detected by file watcher and broadcast to clients

        Args:
            changes: Dictionary with spot_updates, new_spots, deactivated_spots
        """
        # Broadcast spot updates
        for update in changes.get('spot_updates', []):
            self.broadcast_spot_update(
                spot_id=update['spot_id'],
                camera_id=update['camera_id'],
                camera_name=update['camera_name'],
                old_state=update['old_state'],
                new_state=update['new_state'],
                since=update['since'],
                latitude=update['latitude'],
                longitude=update['longitude'],
                area=update['area']
            )

        # Broadcast new spots
        for new_spot in changes.get('new_spots', []):
            self.broadcast_new_spot(
                spot_id=new_spot['spot_id'],
                camera_id=new_spot['camera_id'],
                camera_name=new_spot['camera_name'],
                state=new_spot['state'],
                since=new_spot['since'],
                latitude=new_spot['latitude'],
                longitude=new_spot['longitude'],
                area=new_spot['area'],
                turnover_rate=new_spot['turnover_rate']
            )

        # Broadcast deactivations
        for deactivated in changes.get('deactivated_spots', []):
            self.broadcast_spot_deactivated(
                spot_id=deactivated['spot_id'],
                camera_id=deactivated['camera_id']
            )

        print(f"Processed changes: {len(changes.get('spot_updates', []))} updates, "
              f"{len(changes.get('new_spots', []))} new, "
              f"{len(changes.get('deactivated_spots', []))} deactivated")

    def get_client_count(self) -> int:
        """Get number of connected clients"""
        return len(self.connected_clients)
