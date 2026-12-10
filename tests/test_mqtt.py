import json

from alerts.mqtt import MqttPublisher, MqttTracker
from alerts.tracker import LightTracker
from analysis.base import Detection
from config import Config


class FakeClient:
    def __init__(self):
        self.published = []
        self.stopped = False

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, json.loads(payload), qos, retain))

    def loop_stop(self):
        self.stopped = True

    def disconnect(self):
        pass


def make(off_delay=10.0):
    cfg = Config(light_gone_after_seconds=5.0, mqtt_off_delay_seconds=off_delay)
    client = FakeClient()
    tracker = MqttTracker(LightTracker(cfg), MqttPublisher(cfg, client))
    return tracker, client


DET = [Detection(bearing=12.0, color="red", confidence=1.0, bbox=(0, 0, 4, 4))]


def states(client):
    return [p[1]["state"] for p in client.published]


def test_on_then_delayed_off():
    tracker, client = make()
    for i in range(30):
        tracker.update(DET, timestamp=i * 0.1)
    assert states(client) == ["ON"]
    topic, payload, qos, retain = client.published[0]
    assert topic == "light-detector/light/1" and retain and qos == 1
    assert payload["color"] == "red" and payload["bearing"] == 12.0

    tracker.update([], timestamp=2.9 + 5.0)  # tracker drops the light
    assert states(client) == ["ON"]
    tracker.update([], timestamp=2.9 + 14.9)
    assert states(client) == ["ON"]
    tracker.update([], timestamp=2.9 + 15.1)
    assert states(client) == ["ON", "OFF"]
    tracker.update([], timestamp=100.0)
    assert states(client) == ["ON", "OFF"]


def test_unconfirmed_light_publishes_nothing():
    tracker, client = make()
    tracker.update(DET, timestamp=0.0)
    tracker.update([], timestamp=30.0)
    assert client.published == []


def test_close_flushes_off_and_stops():
    tracker, client = make()
    for i in range(30):
        tracker.update(DET, timestamp=i * 0.1)
    tracker.close()
    assert states(client) == ["ON", "OFF"]
    assert client.stopped
