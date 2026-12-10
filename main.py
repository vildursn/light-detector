import argparse
import atexit
import sys
import threading

from alerts.audio_alarm import AudioAlarm
from alerts.logger import Logger
from alerts.mqtt import MqttPublisher, MqttTracker, create_client
from alerts.tracker import LightTracker
from analysis.opencv_analyzer import OpenCVAnalyzer
from analysis.proxy import AnalyzerProxy
from analysis.yolo_analyzer import YOLOAnalyzer
from camera.base import CameraSource
from camera.video_file import VideoFileAdapter
from config import load_config
from pipeline import run


def _ack_on_enter(alarm: AudioAlarm) -> None:
    while sys.stdin.readline():
        alarm.acknowledge()

CONFIG_FLAGS = [
    ("fov", "camera_fov", float),
    ("heading-offset", "heading_offset", float),
    ("brightness-threshold", "brightness_threshold", int),
    ("min-confidence", "min_confidence", float),
    ("bearing-tolerance", "track_bearing_tolerance", float),
    ("confirm-after", "confirm_after_seconds", float),
    ("gone-after", "light_gone_after_seconds", float),
    ("miss-tolerance", "miss_tolerance_seconds", float),
    ("alert-cooldown", "alert_cooldown_seconds", float),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Sailboat night light detector")
    parser.add_argument("video", nargs="?", default="test_video.mp4", help="Video file path")
    parser.add_argument("--webcam", action="store_true", help="Use webcam instead of video file")
    parser.add_argument("--web", action="store_true", help="Start web UI")
    parser.add_argument("--port", type=int, default=8000, help="Web UI port (default 8000)")
    parser.add_argument("--host", default="127.0.0.1", help="Web UI bind address (default 127.0.0.1; 0.0.0.0 for LAN)")
    parser.add_argument("--token", help="Bearer token for control/analyze endpoints (or env LIGHT_DETECTOR_TOKEN)")
    parser.add_argument("--no-loop", action="store_true", help="Play video file once instead of looping")
    parser.add_argument("--analyzer", choices=["opencv", "yolo"], default="opencv", help="Starting analyzer")
    parser.add_argument("--ssl-cert", metavar="CERT", help="TLS certificate file (enables HTTPS)")
    parser.add_argument("--ssl-key",  metavar="KEY",  help="TLS private key file")
    parser.add_argument("--config", metavar="TOML", help="TOML config file (see config.example.toml)")
    for flag, key, kind in CONFIG_FLAGS:
        parser.add_argument(f"--{flag}", dest=key, type=kind, help=f"override config {key}")
    args = parser.parse_args()

    try:
        config = load_config(args.config, {key: getattr(args, key) for _, key, _ in CONFIG_FLAGS})
    except (OSError, ValueError) as e:
        parser.error(str(e))

    source: CameraSource
    if args.webcam:
        from camera.webcam import WebcamAdapter
        source = WebcamAdapter()
        source_name = "webcam"
    else:
        source = VideoFileAdapter(args.video, loop=not args.no_loop)
        source_name = args.video

    opencv_analyzer = OpenCVAnalyzer(config)
    yolo_analyzer = YOLOAnalyzer(config) if YOLOAnalyzer.available else None

    initial = yolo_analyzer if (args.analyzer == "yolo" and yolo_analyzer) else opencv_analyzer
    proxy = AnalyzerProxy(initial)

    light_tracker = LightTracker(config)
    tracker: LightTracker | MqttTracker = light_tracker
    if config.mqtt_enabled:
        tracker = MqttTracker(light_tracker, MqttPublisher(config, create_client(config)))
        atexit.register(tracker.close)
    logger = Logger()
    cli_ack = not args.web and sys.stdin.isatty()
    alarm = AudioAlarm(hint="ALARM - press Enter to acknowledge" if cli_ack else None)
    if cli_ack:
        threading.Thread(target=_ack_on_enter, args=(alarm,), daemon=True).start()

    if args.web:
        from web.server import run_web
        scheme = "https" if args.ssl_cert else "http"
        print(f"Source: {source_name}  →  {scheme}://{args.host}:{args.port}")
        if not YOLOAnalyzer.available:
            print("YOLO unavailable (pip install ultralytics to enable)")
        run_web(source, proxy, opencv_analyzer, yolo_analyzer, logger,
                tracker=tracker, min_confidence=config.min_confidence,
                is_live=args.webcam, port=args.port, alarm=alarm,
                ssl_certfile=args.ssl_cert, ssl_keyfile=args.ssl_key,
                host=args.host, token=args.token, config=config)
    else:
        print(f"Source: {source_name}  analyzer={proxy.name()}  min_conf={config.min_confidence}")
        run(source, proxy, logger, tracker=tracker, min_confidence=config.min_confidence, on_alert=alarm.alert)
        print("Done.")


if __name__ == "__main__":
    main()
