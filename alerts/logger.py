import sqlite3
import threading
from datetime import datetime

from analysis.base import Detection


class Logger:
    def __init__(self, db_path: str = "detections.db"):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS detections (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                bearing   REAL,
                color     TEXT,
                confidence REAL
            )
        """)
        self._conn.commit()

    def log(self, detection: Detection) -> None:
        ts = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute(
                "INSERT INTO detections (timestamp, bearing, color, confidence) VALUES (?, ?, ?, ?)",
                (ts, detection.bearing, detection.color, detection.confidence),
            )
            self._conn.commit()
        print(f"[{ts}] bearing={detection.bearing:+.1f}°  color={detection.color}  conf={detection.confidence:.2f}")

    def log_event(self, light) -> None:
        ts = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute(
                "INSERT INTO detections (timestamp, bearing, color, confidence) VALUES (?, ?, ?, ?)",
                (ts, light.bearing, light.color, 1.0),
            )
            self._conn.commit()
        extra = ""
        if light.flash != "unknown":
            group = f"({light.flash_group})" if light.flash_group > 1 else ""
            period = f" period={light.flash_period:.1f}s" if light.flash_period else ""
            extra = f"  flash={light.flash}{group}{period}"
        print(f"[{ts}] CONFIRMED  bearing={light.bearing:+.1f}°  color={light.color}{extra}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()
