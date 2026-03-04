"""
Alert system for Last Curb parking system.
Sends notifications when parking spots open up.
"""

import json
from datetime import datetime
from typing import Dict, Optional
from pathlib import Path
import logging

import config
import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AlertSystem:
    """
    Manages alerts when parking spots open up.
    Includes cooldown mechanism to prevent spam.
    """

    def __init__(self):
        """Initialize alert system."""
        self.last_alert_time: Dict[int, datetime] = {}  # spot_id -> last alert timestamp

        # Ensure alert log file exists
        config.ALERT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

        self.stats = {
            'total_alerts': 0,
            'cooldown_blocks': 0
        }

    def should_alert(self, spot_id: int, timestamp: str) -> bool:
        """
        Check if enough time has passed since last alert for this spot.

        Args:
            spot_id: Spot identifier
            timestamp: Current ISO timestamp

        Returns:
            True if alert should be sent, False if in cooldown period
        """
        last_alert = self.last_alert_time.get(spot_id)

        if last_alert is None:
            return True

        current_time = datetime.fromisoformat(timestamp)
        time_since_last = (current_time - last_alert).total_seconds()

        return time_since_last >= config.ALERT_COOLDOWN_SEC

    def notify_spot_opened(self, spot_id: int, timestamp: str):
        """
        Send alert that a spot has opened.

        Args:
            spot_id: Spot identifier
            timestamp: ISO timestamp when spot opened
        """
        # Check cooldown
        if not self.should_alert(spot_id, timestamp):
            logger.debug(f"Spot {spot_id} alert blocked by cooldown")
            self.stats['cooldown_blocks'] += 1
            return

        # Get spot and camera info
        spot = db.get_spot_by_id(spot_id)
        if spot is None:
            logger.error(f"Cannot alert for unknown spot {spot_id}")
            return

        camera = db.get_camera(spot['camera_id'])
        if camera is None:
            logger.error(f"Cannot get camera info for spot {spot_id}")
            return

        # Build alert message
        alert_data = {
            'event': 'SPOT_OPENED',
            'spot_id': spot_id,
            'camera_id': camera['camera_id'],
            'camera_name': camera['name'],
            'area': camera['area'],
            'latitude': camera['latitude'],
            'longitude': camera['longitude'],
            'spot_center': (spot['center_x'], spot['center_y']),
            'opened_at': timestamp
        }

        # Dispatch alert
        self._dispatch(alert_data)

        # Update last alert time
        self.last_alert_time[spot_id] = datetime.fromisoformat(timestamp)

        # Update statistics
        self.stats['total_alerts'] += 1

    def _dispatch(self, alert_data: Dict):
        """
        Dispatch alert through configured channels.

        Args:
            alert_data: Alert message dictionary
        """
        # Channel 1: Console output
        self._console_alert(alert_data)

        # Channel 2: JSON log file
        self._log_alert(alert_data)

        # Future channels:
        # - Webhook POST
        # - WebSocket push
        # - SMS via Twilio
        # - Email
        # - Push notification

    def _console_alert(self, alert_data: Dict):
        """Print alert to console."""
        print(f"\n{'='*60}")
        print(f"[ALERT] PARKING SPOT OPENED")
        print(f"{'='*60}")
        print(f"Location: {alert_data['camera_name']}")
        print(f"Area: {alert_data['area']}")
        print(f"Coordinates: ({alert_data['latitude']:.4f}, {alert_data['longitude']:.4f})")
        print(f"Spot ID: {alert_data['spot_id']}")
        print(f"Opened at: {alert_data['opened_at']}")
        print(f"{'='*60}\n")

    def _log_alert(self, alert_data: Dict):
        """Append alert to JSON lines log file."""
        try:
            with open(config.ALERT_LOG_PATH, 'a') as f:
                f.write(json.dumps(alert_data) + '\n')

            logger.debug(f"Alert logged to {config.ALERT_LOG_PATH}")

        except Exception as e:
            logger.error(f"Failed to log alert: {e}")

    def get_recent_alerts(self, hours: int = 24) -> list:
        """
        Get alerts from the last N hours.

        Args:
            hours: Hours to look back

        Returns:
            List of alert dicts
        """
        cutoff_time = datetime.utcnow() - timedelta(hours=hours)

        if not config.ALERT_LOG_PATH.exists():
            return []

        recent_alerts = []

        try:
            with open(config.ALERT_LOG_PATH, 'r') as f:
                for line in f:
                    try:
                        alert = json.loads(line.strip())
                        alert_time = datetime.fromisoformat(alert['opened_at'])

                        if alert_time >= cutoff_time:
                            recent_alerts.append(alert)

                    except (json.JSONDecodeError, KeyError, ValueError):
                        continue

        except Exception as e:
            logger.error(f"Failed to read alert log: {e}")

        return recent_alerts

    def print_statistics(self):
        """Print alert statistics."""
        print(f"\n{'='*60}")
        print("Alert System Statistics")
        print(f"{'='*60}")
        print(f"Total alerts sent: {self.stats['total_alerts']}")
        print(f"Cooldown blocks: {self.stats['cooldown_blocks']}")
        print(f"{'='*60}\n")


class WebhookAlertSystem(AlertSystem):
    """
    Alert system with webhook support.
    Sends HTTP POST to a configured endpoint when spots open.
    """

    def __init__(self, webhook_url: str):
        """
        Initialize webhook alert system.

        Args:
            webhook_url: URL to POST alerts to
        """
        super().__init__()
        self.webhook_url = webhook_url

    def _dispatch(self, alert_data: Dict):
        """Dispatch alert with webhook support."""
        # Call parent dispatch (console + log)
        super()._dispatch(alert_data)

        # Add webhook dispatch
        self._webhook_alert(alert_data)

    def _webhook_alert(self, alert_data: Dict):
        """Send alert via webhook POST."""
        import requests

        try:
            response = requests.post(
                self.webhook_url,
                json=alert_data,
                timeout=5
            )

            if response.status_code == 200:
                logger.info(f"Webhook alert sent successfully")
            else:
                logger.warning(f"Webhook returned status {response.status_code}")

        except requests.Timeout:
            logger.error(f"Webhook timeout")

        except Exception as e:
            logger.error(f"Webhook error: {e}")


class EmailAlertSystem(AlertSystem):
    """
    Alert system with email support.
    Sends email when spots open.
    """

    def __init__(self, smtp_config: Dict):
        """
        Initialize email alert system.

        Args:
            smtp_config: Dict with keys: host, port, username, password, to_addresses
        """
        super().__init__()
        self.smtp_config = smtp_config

    def _dispatch(self, alert_data: Dict):
        """Dispatch alert with email support."""
        # Call parent dispatch (console + log)
        super()._dispatch(alert_data)

        # Add email dispatch
        self._email_alert(alert_data)

    def _email_alert(self, alert_data: Dict):
        """Send alert via email."""
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart

        try:
            # Build email
            msg = MIMEMultipart()
            msg['From'] = self.smtp_config['username']
            msg['To'] = ', '.join(self.smtp_config['to_addresses'])
            msg['Subject'] = f"Parking Spot Opened - {alert_data['camera_name']}"

            body = f"""
A parking spot has opened up!

Location: {alert_data['camera_name']}
Area: {alert_data['area']}
Coordinates: {alert_data['latitude']:.4f}, {alert_data['longitude']:.4f}
Opened at: {alert_data['opened_at']}

View on map: https://www.google.com/maps?q={alert_data['latitude']},{alert_data['longitude']}
"""

            msg.attach(MIMEText(body, 'plain'))

            # Send email
            with smtplib.SMTP(self.smtp_config['host'], self.smtp_config['port']) as server:
                server.starttls()
                server.login(self.smtp_config['username'], self.smtp_config['password'])
                server.send_message(msg)

            logger.info(f"Email alert sent successfully")

        except Exception as e:
            logger.error(f"Email error: {e}")


def test_alert_system():
    """Test the alert system."""
    db.init_db()

    # Create alert system
    alerts = AlertSystem()

    # Get a test spot
    spots = db.get_all_active_spots()

    if not spots:
        print("No active spots found. Run spot discovery first.")
        return

    spot = spots[0]
    print(f"Testing alert system with spot {spot['id']}")

    # Send test alert
    timestamp = datetime.utcnow().isoformat()
    alerts.notify_spot_opened(spot['id'], timestamp)

    # Print statistics
    alerts.print_statistics()

    # Read recent alerts
    recent = alerts.get_recent_alerts(hours=1)
    print(f"\nRecent alerts (last 1 hour): {len(recent)}")


if __name__ == "__main__":
    from datetime import timedelta  # Import needed for get_recent_alerts
    test_alert_system()
