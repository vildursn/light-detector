import argparse
import json
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

from alerts.tracker import LightTracker, TrackedLight
from analysis.opencv_analyzer import OpenCVAnalyzer
from camera.base import Frame
from config import Config
from pipeline import run

BEARING_TOL = 2.0


class _FileSource:
    def __init__(self, path: Path):
        self._cap = cv2.VideoCapture(str(path))
        self._fps = self._cap.get(cv2.CAP_PROP_FPS)

    def frames(self) -> Iterator[Frame]:
        i = 0
        while True:
            ok, image = self._cap.read()
            if not ok:
                return
            yield Frame(image=image, timestamp=i / self._fps)
            i += 1

    def release(self) -> None:
        self._cap.release()


class _NullLogger:
    def log(self, detection) -> None: ...
    def log_event(self, light) -> None: ...
    def close(self) -> None: ...


def run_video(path: Path, config: Config) -> list[dict]:
    tracker = LightTracker(config)
    events: list[tuple[float, TrackedLight, float, str]] = []
    clock = [0.0]
    seen_flash: dict[int, str] = {}

    def on_frame(image, detections) -> None:
        clock[0] += 1
        for _, light, _, _ in events:
            if light.flash != "unknown":
                seen_flash[light.id] = light.flash

    fps = cv2.VideoCapture(str(path)).get(cv2.CAP_PROP_FPS)

    def on_alert(light: TrackedLight) -> None:
        events.append((clock[0] / fps, light, light.bearing, light.color))

    run(_FileSource(path), OpenCVAnalyzer(config), _NullLogger(), on_frame=on_frame, on_alert=on_alert,  # type: ignore[arg-type]
        tracker=tracker, min_confidence=config.min_confidence)
    return [
        {"t": t, "id": light.id, "color": color, "bearing": bearing, "flash": seen_flash.get(light.id, "unknown")}
        for t, light, bearing, color in events
    ]


def score(spec: dict, events: list[dict], gone_after: float) -> dict:
    unclaimed = list(events)
    rows, tp, fn, dups = [], 0, 0, 0
    fp: list[str] = []
    flash_ok = flash_n = 0
    for exp in spec["expected"]:
        ts, los, his = zip(*exp["path"], strict=True)
        t0, t1 = exp["t"][0], exp["t"][1] + gone_after
        inside = [
            e for e in unclaimed
            if t0 <= e["t"] <= t1
            and np.interp(e["t"], ts, los) - BEARING_TOL <= e["bearing"] <= np.interp(e["t"], ts, his) + BEARING_TOL
        ]
        if exp["kind"] == "ignore":
            for e in inside:
                fp.append(f"{exp['id']}: reported {e['color']} at {e['bearing']:+.1f} t={e['t']:.1f}")
                unclaimed.remove(e)
            rows.append(f"  ignore  {exp['id']:<16} reported {len(inside)}x")
            continue
        good = [e for e in inside if exp["color"] in ("any", e["color"])]
        for e in inside:
            unclaimed.remove(e)
        for e in inside:
            if e not in good:
                fp.append(f"{exp['id']}: wrong colour {e['color']} (want {exp['color']}) t={e['t']:.1f}")
        if good:
            tp += 1
            dups += len(good) - 1
            flash_n += 1
            flash_ok += good[0]["flash"] == exp["flash"]
            rows.append(f"  OK      {exp['id']:<16} {exp['color']:<6} first confirm t={good[0]['t']:.1f}s (window {exp['t'][0]:.0f}-{exp['t'][1]:.0f})"
                        f" flash={good[0]['flash']} want {exp['flash']}" + (f" dups={len(good) - 1}" if len(good) > 1 else ""))
        else:
            fn += 1
            rows.append(f"  MISSED  {exp['id']:<16} {exp['color']:<6} bearing {min(los):+.1f}..{max(his):+.1f}")
    fp += [f"spurious {e['color']} at {e['bearing']:+.1f} t={e['t']:.1f}" for e in unclaimed]
    prec = tp / (tp + len(fp)) if tp + len(fp) else 1.0
    rec = tp / (tp + fn) if tp + fn else 1.0
    return {"rows": rows, "tp": tp, "fn": fn, "fp": fp, "dups": dups, "precision": prec, "recall": rec,
            "flash": f"{flash_ok}/{flash_n}"}


def main() -> None:
    p = argparse.ArgumentParser(description="Run the analyzer+tracker over generated videos and compare with expected events")
    p.add_argument("videos", nargs="*", default=["videos"], help="video files or directories")
    a = p.parse_args()
    paths: list[Path] = []
    for v in map(Path, a.videos):
        paths += sorted(v.glob("*.mp4")) if v.is_dir() else [v]
    config = Config()
    tot = {"tp": 0, "fn": 0, "fp": 0}
    for path in paths:
        spec = json.loads(path.with_suffix(".json").read_text())
        res = score(spec, run_video(path, config), config.light_gone_after_seconds)
        print(f"{path.stem}: precision={res['precision']:.2f} recall={res['recall']:.2f} "
              f"TP={res['tp']} FN={res['fn']} FP={len(res['fp'])} dups={res['dups']} flash_ok={res['flash']}")
        print("\n".join(res["rows"]))
        for f in res["fp"]:
            print(f"  FP      {f}")
        tot["tp"] += res["tp"]
        tot["fn"] += res["fn"]
        tot["fp"] += len(res["fp"])
    tp, fn, fp = tot["tp"], tot["fn"], tot["fp"]
    print(f"TOTAL precision={tp / max(tp + fp, 1):.2f} recall={tp / max(tp + fn, 1):.2f} TP={tp} FN={fn} FP={fp}")


if __name__ == "__main__":
    main()
