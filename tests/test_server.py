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


def make_client(tmp_path, token=None, max_body_bytes=5_000_000, alarm=None):
    analyzer = OpenCVAnalyzer(Config())
    app = create_app(AnalyzerProxy(analyzer), analyzer, None, Logger(str(tmp_path / "d.db")),
                     tracker=LightTracker(Config()), alarm=alarm, token=token, max_body_bytes=max_body_bytes)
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
