import asyncio
import hmac
import json
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from config import apply_config, config_schema
from render import annotate

_loop: asyncio.AbstractEventLoop | None = None
_pause_event = threading.Event()
_pause_event.set()  # start in playing state
_step_forward_event = threading.Event()
_step_back_event = threading.Event()
_is_live: bool = False


class _ConnectionManager:
    def __init__(self):
        self._connections: list[WebSocket] = []
        self._lock = threading.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        with self._lock:
            self._connections.append(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        with self._lock:
            try:
                self._connections.remove(ws)
            except ValueError:
                pass

    def _snapshot(self) -> list[WebSocket]:
        with self._lock:
            return list(self._connections)

    async def broadcast_bytes(self, data: bytes) -> None:
        dead = []
        for ws in self._snapshot():
            try:
                await ws.send_bytes(data)
            except Exception:
                dead.append(ws)
        with self._lock:
            for ws in dead:
                try:
                    self._connections.remove(ws)
                except ValueError:
                    pass

    async def broadcast_text(self, text: str) -> None:
        dead = []
        for ws in self._snapshot():
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        with self._lock:
            for ws in dead:
                try:
                    self._connections.remove(ws)
                except ValueError:
                    pass


_manager = _ConnectionManager()

MAX_BODY_BYTES = 5_000_000
TOKEN_ENV = "LIGHT_DETECTOR_TOKEN"


class _LockedTracker:
    def __init__(self, tracker):
        self._tracker = tracker
        self._lock = threading.Lock()

    def update(self, detections, timestamp=None):
        with self._lock:
            return self._tracker.update(detections, timestamp)


def _on_frame(image, detections) -> None:
    if _loop is None:
        return
    annotated = annotate(image, detections)
    _, jpeg = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])
    asyncio.run_coroutine_threadsafe(_manager.broadcast_bytes(jpeg.tobytes()), _loop)


def _on_alert(light) -> None:
    if _loop is None:
        return
    msg = json.dumps({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "bearing": round(light.bearing, 1),
        "color": light.color,
        "flash": light.flash,
        "confidence": 1.0,
    })
    asyncio.run_coroutine_threadsafe(_manager.broadcast_text(msg), _loop)


def create_app(
    proxy, opencv_analyzer, yolo_analyzer, logger, tracker=None, min_confidence: float = 0.0,
    is_live: bool = False, alarm=None, token: str | None = None, max_body_bytes: int = MAX_BODY_BYTES,
    pipeline_thread=None, config=None,
) -> FastAPI:
    global _is_live
    _is_live = is_live
    _pause_event.set()  # always start playing

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        global _loop
        _loop = asyncio.get_running_loop()
        if pipeline_thread is not None:
            threading.Thread(target=pipeline_thread, daemon=True).start()
        yield

    app = FastAPI(lifespan=lifespan)

    def require_token(request: Request) -> None:
        if not token:
            return
        header = request.headers.get("authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(supplied.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="unauthorized")

    auth = [Depends(require_token)]

    def ws_authorized(ws: WebSocket) -> bool:
        if not token:
            return True
        supplied = ws.query_params.get("token", "")
        return hmac.compare_digest(supplied.encode(), token.encode())

    @app.get("/")
    def index() -> HTMLResponse:
        html = (Path(__file__).parent / "static" / "index.html").read_text()
        return HTMLResponse(html)

    @app.get("/api/status")
    def status() -> JSONResponse:
        from analysis.yolo_analyzer import YOLOAnalyzer
        return JSONResponse({
            "analyzer": "yolo" if "YOLO" in proxy.name() else "opencv",
            "yolo_available": YOLOAnalyzer.available,
            "paused": not _pause_event.is_set(),
            "is_live": _is_live,
            "alarm_active": alarm is not None and alarm.active,
            "auth_required": bool(token),
        })

    @app.post("/api/playback", dependencies=auth)
    async def playback(request: Request) -> JSONResponse:
        if _is_live:
            return JSONResponse({"error": "cannot pause a live source"}, status_code=400)
        body = await request.json()
        action = body.get("action")
        if action == "play":
            _pause_event.set()
        elif action == "pause":
            _pause_event.clear()
        elif action == "toggle":
            if _pause_event.is_set():
                _pause_event.clear()
            else:
                _pause_event.set()
        elif action == "step_forward":
            _pause_event.clear()  # ensure paused first
            _step_forward_event.set()
        elif action == "step_back":
            _pause_event.clear()
            _step_back_event.set()
        return JSONResponse({"paused": not _pause_event.is_set()})

    @app.post("/api/analyzer", dependencies=auth)
    async def set_analyzer(request: Request) -> JSONResponse:
        body = await request.json()
        choice = body.get("type")
        if choice == "yolo":
            if yolo_analyzer is None:
                return JSONResponse({"error": "YOLO not available — run: pip install ultralytics"}, status_code=400)
            proxy.set(yolo_analyzer)
        elif choice == "opencv":
            proxy.set(opencv_analyzer)
        else:
            return JSONResponse({"error": "unknown type"}, status_code=400)
        return JSONResponse({"analyzer": choice})

    def _settings() -> dict:
        return {
            "options": config_schema(config),
            "mqtt": {"enabled": config.mqtt_enabled, "host": config.mqtt_host, "port": config.mqtt_port,
                     "topic_prefix": config.mqtt_topic_prefix, "off_delay_seconds": config.mqtt_off_delay_seconds},
        }

    if config is not None:
        @app.get("/api/config", dependencies=auth)
        def get_config() -> JSONResponse:
            return JSONResponse(_settings())

        @app.post("/api/config", dependencies=auth)
        async def set_config(request: Request) -> JSONResponse:
            try:
                body = await request.json()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return JSONResponse({"error": "expected a JSON object of option values"}, status_code=400)
            try:
                apply_config(config, body)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            return JSONResponse(_settings())

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        if not ws_authorized(ws):
            await ws.close(code=1008)
            return
        await _manager.connect(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            await _manager.disconnect(ws)

    @app.post("/api/alarm/ack", dependencies=auth)
    async def acknowledge_alarm() -> JSONResponse:
        if alarm is not None:
            alarm.acknowledge()
        return JSONResponse({"alarm_active": False})

    def _analyze(body: bytes) -> tuple[dict, int]:
        arr = np.frombuffer(body, np.uint8)
        image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if image is None:
            return {"error": "invalid image"}, 400

        detections = proxy.analyze(image)
        threshold = config.min_confidence if config is not None else min_confidence
        if threshold > 0:
            detections = [d for d in detections if d.confidence >= threshold]

        confirmed_alerts = []
        if tracker is not None:
            for light in tracker.update(detections):
                logger.log_event(light)
                if alarm is not None:
                    alarm.alert(light)
                ts = datetime.now().isoformat(timespec="seconds")
                confirmed_alerts.append({
                    "ts": ts, "bearing": round(light.bearing, 1), "color": light.color, "flash": light.flash,
                })

        return {
            "detections": [
                {
                    "bearing": round(d.bearing, 1),
                    "color": d.color,
                    "confidence": round(d.confidence, 2),
                    "bbox": {"x": d.bbox[0], "y": d.bbox[1], "w": d.bbox[2], "h": d.bbox[3]},
                }
                for d in detections
            ],
            "alerts": confirmed_alerts,
        }, 200

    @app.post("/api/analyze", dependencies=auth)
    async def analyze_frame(request: Request) -> JSONResponse:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > max_body_bytes:
            return JSONResponse({"error": "payload too large"}, status_code=413)
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > max_body_bytes:
                return JSONResponse({"error": "payload too large"}, status_code=413)
            chunks.append(chunk)

        payload, code = await run_in_threadpool(_analyze, b"".join(chunks))
        return JSONResponse(payload, status_code=code)

    return app


def run_web(
    source, proxy, opencv_analyzer, yolo_analyzer, logger, tracker=None, min_confidence: float = 0.0,
    is_live: bool = False, port: int = 8000, alarm=None,
    ssl_certfile: str | None = None, ssl_keyfile: str | None = None,
    host: str = "127.0.0.1", token: str | None = None, config=None,
) -> None:
    token = token or os.environ.get(TOKEN_ENV)
    locked_tracker = _LockedTracker(tracker) if tracker is not None else None

    def _on_alert_combined(light):
        _on_alert(light)
        if alarm is not None:
            alarm.alert(light)

    def pipeline_thread():
        from pipeline import run
        run(source, proxy, logger,
            on_frame=_on_frame,
            on_alert=_on_alert_combined if tracker else None,
            tracker=locked_tracker,
            min_confidence=min_confidence,
            config=config,
            pause_event=None if is_live else _pause_event,
            step_forward_event=None if is_live else _step_forward_event,
            step_back_event=None if is_live else _step_back_event)

    app = create_app(proxy, opencv_analyzer, yolo_analyzer, logger, tracker=locked_tracker,
                     min_confidence=min_confidence, is_live=is_live, alarm=alarm, token=token,
                     pipeline_thread=pipeline_thread, config=config)
    uvicorn.run(app, host=host, port=port, log_level="warning",
                ssl_certfile=ssl_certfile, ssl_keyfile=ssl_keyfile)
