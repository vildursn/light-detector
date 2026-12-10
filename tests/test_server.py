import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from alerts.logger import Logger
from alerts.tracker import LightTracker
from analysis.opencv_analyzer import OpenCVAnalyzer
from analysis.proxy import AnalyzerProxy
from config import Config
from tests.conftest import RED, make_frame
from web.server import create_app


class FakeAlarm:
    def __init__(self):
        self.active = False
        self.acked = 0

    def alert(self, light):
        self.active = True

    def acknowledge(self):
        self.acked += 1
        self.active = False


def jpeg(image) -> bytes:
    return cv2.imencode(".jpg", image)[1].tobytes()


def make_client(tmp_path, token=None, max_body_bytes=5_000_000, alarm=None, config=None):
    config = config or Config()
    analyzer = OpenCVAnalyzer(config)
    app = create_app(AnalyzerProxy(analyzer), analyzer, None, Logger(str(tmp_path / "d.db")),
                     tracker=LightTracker(config), alarm=alarm, token=token, max_body_bytes=max_body_bytes,
                     config=config)
    return TestClient(app)


def test_analyze_detects_light(tmp_path):
    with make_client(tmp_path) as client:
        res = client.post("/api/analyze", content=jpeg(make_frame(RED)))
    assert res.status_code == 200
    assert [d["color"] for d in res.json()["detections"]] == ["red"]


def test_analyze_rejects_invalid_image(tmp_path):
    with make_client(tmp_path) as client:
        assert client.post("/api/analyze", content=b"nope").status_code == 400


def test_analyze_size_cap(tmp_path):
    with make_client(tmp_path, max_body_bytes=100) as client:
        assert client.post("/api/analyze", content=b"x" * 101).status_code == 413


@pytest.mark.parametrize("method,path", [
    ("post", "/api/analyze"),
    ("post", "/api/playback"),
    ("post", "/api/analyzer"),
    ("post", "/api/alarm/ack"),
    ("get", "/api/config"),
    ("post", "/api/config"),
])
def test_token_required(tmp_path, method, path):
    with make_client(tmp_path, token="s3cret") as client:
        assert getattr(client, method)(path).status_code == 401
        res = getattr(client, method)(path, headers={"Authorization": "Bearer wrong"})
        assert res.status_code == 401


def test_token_accepted(tmp_path):
    headers = {"Authorization": "Bearer s3cret"}
    with make_client(tmp_path, token="s3cret") as client:
        res = client.post("/api/analyze", content=jpeg(make_frame(RED)), headers=headers)
        assert res.status_code == 200
        assert client.get("/api/status").json()["auth_required"] is True


def test_alarm_ack(tmp_path):
    alarm = FakeAlarm()
    with make_client(tmp_path, alarm=alarm) as client:
        client.post("/api/analyze", content=jpeg(np.zeros((10, 10, 3), np.uint8)))
        alarm.active = True
        assert client.get("/api/status").json()["alarm_active"] is True
        assert client.post("/api/alarm/ack").status_code == 200
        assert alarm.acked == 1
        assert client.get("/api/status").json()["alarm_active"] is False


def test_ws_requires_token(tmp_path):
    with make_client(tmp_path, token="s3cret") as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws?token=wrong"):
                pass
        assert exc.value.code == 1008
        with client.websocket_connect("/ws?token=s3cret"):
            pass


def test_run_web_pipeline_updates_real_tracker(tmp_path, monkeypatch):
    import web.server as server
    from camera.base import Frame

    class Source:
        released = False

        def frames(self):
            for i in range(30):
                yield Frame(make_frame(RED), i * 0.1)

        def release(self):
            self.released = True

    captured = {}
    monkeypatch.setattr(server, "create_app", lambda *a, **kw: captured.update(kw))
    monkeypatch.setattr(server.uvicorn, "run", lambda *a, **kw: None)
    monkeypatch.setattr(server, "_loop", None)
    analyzer = OpenCVAnalyzer(Config())
    alerts = []
    tracker = LightTracker(Config())
    server.run_web(Source(), AnalyzerProxy(analyzer), analyzer, None, Logger(str(tmp_path / "d.db")),
                   tracker=tracker, alarm=type("A", (), {"alert": lambda self, light: alerts.append(light)})())
    captured["pipeline_thread"]()
    assert len(alerts) == 1
    assert len(tracker._lights) == 1


def test_get_config_lists_options_with_metadata(tmp_path):
    with make_client(tmp_path) as client:
        body = client.get("/api/config").json()
    options = {o["key"]: o for o in body["options"]}
    fov = options["camera_fov"]
    assert (fov["group"], fov["type"], fov["unit"]) == ("Detection", "float", "deg")
    assert (fov["default"], fov["value"]) == (90.0, 90.0)
    assert fov["min"] < fov["max"] and fov["label"] and fov["help"]
    assert options["cluster_suppression"]["type"] == "bool"
    assert {"analyzer", "mqtt_password", "mqtt_host"}.isdisjoint(options)
    assert body["mqtt"]["enabled"] is False and "password" not in str(body["mqtt"]).lower()


def test_post_config_applies_live_to_tracker_and_analyzer(tmp_path):
    config = Config()
    with make_client(tmp_path, config=config) as client:
        res = client.post("/api/config", json={"track_bearing_tolerance": 1.5, "cluster_suppression": True,
                                               "min_circularity": 0.5})
        assert res.status_code == 200
        assert {o["key"]: o["value"] for o in res.json()["options"]}["track_bearing_tolerance"] == 1.5
    assert (config.track_bearing_tolerance, config.cluster_suppression, config.min_circularity) == (1.5, True, 0.5)


@pytest.mark.parametrize(("tolerance", "second_alerts"), [(7.0, 0), (0.1, 1)])
def test_post_config_changes_tracker_behaviour(tmp_path, tolerance, second_alerts):
    with make_client(tmp_path) as client:
        client.post("/api/config", json={"track_bearing_tolerance": tolerance, "confirm_after_seconds": 0})
        first = client.post("/api/analyze", content=jpeg(make_frame(RED, center=(320, 240)))).json()
        second = client.post("/api/analyze", content=jpeg(make_frame(RED, center=(330, 240)))).json()
    assert len(first["alerts"]) == 1
    assert len(second["alerts"]) == second_alerts


def test_post_config_min_confidence_filters_detections(tmp_path):
    with make_client(tmp_path) as client:
        client.post("/api/config", json={"min_confidence": 1.0})
        res = client.post("/api/analyze", content=jpeg(make_frame(RED, radius=3)))
    assert res.json()["detections"] == []


@pytest.mark.parametrize("body", [
    {"nope": 1},
    {"camera_fov": "wide"},
    {"camera_fov": 0},
    {"camera_fov": 1e9},
    {"min_blob_area": 2.5},
    {"cluster_suppression": 1},
    {"mqtt_host": "evil"},
    {"analyzer": "yolo"},
    [1, 2],
])
def test_post_config_rejects_invalid_and_changes_nothing(tmp_path, body):
    config = Config()
    with make_client(tmp_path, config=config) as client:
        res = client.post("/api/config", json=body if isinstance(body, list) else {"min_confidence": 0.5, **body})
    assert res.status_code == 400
    assert config == Config()


def test_post_config_rejects_bad_json(tmp_path):
    with make_client(tmp_path) as client:
        assert client.post("/api/config", content=b"{", headers={"content-type": "application/json"}).status_code == 400


def test_post_config_token_accepted(tmp_path):
    with make_client(tmp_path, token="s3cret") as client:
        res = client.post("/api/config", json={"camera_fov": 70}, headers={"Authorization": "Bearer s3cret"})
    assert res.status_code == 200
