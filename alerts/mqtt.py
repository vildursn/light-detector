import json
import time
from typing import Any, Dict, List, Optional

from alerts.tracker import LightTracker, TrackedLight


def create_client(config) -> Any:
    try:
        import paho.mqtt.client as mqtt
    except ImportError as e:
        raise SystemExit("MQTT enabled but paho-mqtt is missing: pip install 'light-detector[mqtt]'") from e
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if config.mqtt_username:
        client.username_pw_set(config.mqtt_username, config.mqtt_password)
    client.connect_async(config.mqtt_host, config.mqtt_port)
    client.loop_start()
    return client


class MqttPublisher:
    """Publishes retained ON when a light is confirmed and OFF once it has been gone for mqtt_off_delay_seconds."""

    def __init__(self, config, client) -> None:
        self._client = client
        self._prefix = config.mqtt_topic_prefix
        self._delay = config.mqtt_off_delay_seconds
        self._pending_off: Dict[int, float] = {}
        self._active: Dict[int, TrackedLight] = {}

    def confirmed(self, light: TrackedLight) -> None:
        self._pending_off.pop(light.id, None)
        self._active[light.id] = light
        self._publish(light, "ON")

    def gone(self, light: TrackedLight, now: float) -> None:
        if light.id in self._active:
            self._pending_off[light.id] = now + self._delay

    def poll(self, now: float) -> None:
        for light_id, due in list(self._pending_off.items()):
            if now >= due:
                del self._pending_off[light_id]
                self._publish(self._active.pop(light_id), "OFF")

    def close(self) -> None:
        for light_id in list(self._active):
            self._pending_off.pop(light_id, None)
            self._publish(self._active.pop(light_id), "OFF")
        self._client.loop_stop()
        self._client.disconnect()

    def _publish(self, light: TrackedLight, state: str) -> None:
        payload = {"state": state, "id": light.id, "color": light.color, "bearing": round(light.bearing, 1),
                   "flash": light.flash, "period": light.flash_period, "group": light.flash_group}
        self._client.publish(f"{self._prefix}/light/{light.id}", json.dumps(payload), qos=1, retain=True)


class MqttTracker:
    """Wraps a LightTracker and mirrors its confirmed/gone events to MQTT."""

    def __init__(self, tracker: LightTracker, publisher: MqttPublisher) -> None:
        self._tracker = tracker
        self._publisher = publisher

    def update(self, detections, timestamp: Optional[float] = None) -> List[TrackedLight]:
        now = time.time() if timestamp is None else timestamp
        confirmed = self._tracker.update(detections, timestamp=now)
        for light in confirmed + [light for light in self._tracker.revived if light.alert_sent]:
            self._publisher.confirmed(light)
        for light in self._tracker.gone:
            self._publisher.gone(light, now)
        self._publisher.poll(now)
        return confirmed

    def close(self) -> None:
        self._publisher.close()
