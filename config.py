import math
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping


def _opt(default: Any, group: str, label: str, help: str, unit: str = "", min: float | None = None,
         max: float | None = None) -> Any:
    """A Config field the web settings panel can show and change live."""
    return field(default=default, metadata={"group": group, "label": label, "help": help, "unit": unit,
                                            "min": min, "max": max})


@dataclass
class Config:
    camera_fov: float = _opt(90.0, "Detection", "Camera field of view", "Horizontal field of view of the camera.",
                             "deg", 1, 360)
    heading_offset: float = _opt(0.0, "Detection", "Heading offset", "Positive = clockwise; 0 = camera points to bow.",
                                 "deg", -180, 180)
    brightness_threshold: int = _opt(200, "Detection", "Brightness threshold",
                                     "Fixed pixel brightness cutoff, used only when adaptive threshold is off.",
                                     "", 0, 255)
    min_blob_area: int = _opt(5, "Detection", "Min blob area", "Smaller blobs are ignored.", "px", 1, 100000)
    max_blob_area: int = _opt(5000, "Detection", "Max blob area", "Larger blobs are ignored.", "px", 1, 1000000)
    min_circularity: float = _opt(0.3, "Detection", "Min circularity",
                                  "0 = any shape, 1 = perfect circle; rejects streaks and reflections.", "", 0, 1)
    morph_open_size: int = _opt(3, "Detection", "Noise filter size",
                                "Morphological opening kernel; removes isolated noise pixels (1 = off).", "px", 1, 25)
    analyzer: str = "opencv"        # "opencv" | "yolo"
    min_confidence: float = _opt(0.10, "Detection", "Min confidence", "Detections below this are discarded.", "", 0, 1)

    track_bearing_tolerance: float = _opt(7.0, "Tracking", "Bearing tolerance",
                                          "Two detections are the same light if within this.", "deg", 0.1, 90)
    track_min_separation: float = _opt(0.3, "Tracking", "Min separation",
                                       "A colour-clashing detection closer than this is the same light.", "deg", 0, 10)
    confirm_after_seconds: float = _opt(2.0, "Tracking", "Confirm after",
                                        "A light must be seen this long before it raises an alert.", "s", 0, 600)
    light_gone_after_seconds: float = _opt(5.0, "Tracking", "Gone after",
                                           "Not seen for this long, the light is considered gone.", "s", 0.1, 3600)
    light_revive_seconds: float = _opt(30.0, "Tracking", "Revive window",
                                       "A gone light that reappears within this keeps its track (0 = off).",
                                       "s", 0, 3600)
    miss_tolerance_seconds: float = _opt(2.0, "Tracking", "Miss tolerance",
                                         "Gaps shorter than this do not restart confirmation.", "s", 0, 600)
    alert_cooldown_seconds: float = _opt(60.0, "Alarm", "Re-alert cooldown",
                                         "Minimum time between re-alerts for the same persistent light.", "s", 0, 86400)

    cluster_suppression: bool = _opt(False, "Suppression", "Suppress static clusters",
                                     "No alerts for dense groups of lights that keep their relative positions (shore "
                                     "lights). A vessel at anchor inside such a group is suppressed too.")
    cluster_min_lights: int = _opt(6, "Suppression", "Min lights in cluster",
                                   "Tracked lights chained together needed to count as a cluster.", "", 2, 1000)
    cluster_max_gap: float = _opt(4.0, "Suppression", "Max gap in cluster",
                                  "Lights closer than this are chained into one group.", "deg", 0.1, 90)
    cluster_static_tolerance: float = _opt(1.0, "Suppression", "Static tolerance",
                                           "A member moving more than this relative to its group is released.",
                                           "deg", 0, 90)

    flash_min_cycles: int = _opt(3, "Flash", "Min cycles", "Complete lit+dark cycles required before classifying.",
                                 "", 1, 20)
    flash_min_gap_seconds: float = _opt(0.2, "Flash", "Min dark gap",
                                        "Dark gaps shorter than this are dropouts, not flashes.", "s", 0, 10)
    flash_fixed_after_seconds: float = _opt(10.0, "Flash", "Fixed after",
                                            "Continuous lit time before calling a light fixed (F).", "s", 0, 3600)
    flash_iso_tolerance: float = _opt(0.2, "Flash", "Iso tolerance", "Lit/dark ratio within 1 +/- this is Iso.",
                                      "", 0, 1)
    flash_fade_seconds: float = _opt(0.5, "Flash", "Fade time",
                                     "Shrinking this long before vanishing = fade (fog), not a flash.", "s", 0, 60)
    flash_group_gap_ratio: float = _opt(2.0, "Flash", "Group gap ratio",
                                        "Fl(n): gap between groups vs gaps within a group.", "x", 1, 100)
    flash_max_period_cv: float = _opt(0.25, "Flash", "Max period variation",
                                      "Period std/mean above this is too irregular to classify.", "", 0, 5)

    # MQTT output (needs the `mqtt` extra)
    mqtt_enabled: bool = False
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_topic_prefix: str = "light-detector"
    mqtt_off_delay_seconds: float = 10.0    # seconds a gone light stays ON before OFF is published

    adaptive_threshold: bool = _opt(True, "Detection", "Adaptive threshold",
                                    "Threshold follows the background brightness.")
    adaptive_margin: int = _opt(80, "Detection", "Adaptive margin", "Required brightness above background median.",
                                "", 0, 255)
    min_threshold: int = _opt(120, "Detection", "Min threshold", "Adaptive floor; keeps sensitivity in dark scenes.",
                              "", 0, 255)
    max_threshold: int = _opt(245, "Detection", "Max threshold", "Adaptive ceiling; avoids matching overexposure.",
                              "", 0, 255)

    glare_filter: bool = _opt(True, "Detection", "Glare filter", "Suppress large blown-out regions.")
    glare_value_min: int = _opt(252, "Detection", "Glare brightness", "HSV-V cutoff for blown-out pixels.", "", 0, 255)
    glare_min_area: int = _opt(300, "Detection", "Glare min area", "Blobs larger than this are glare, not lights.",
                               "px", 1, 1000000)
    glare_dilate_px: int = _opt(25, "Detection", "Glare dilation", "Expand the glare mask to suppress halos.",
                                "px", 0, 200)


def _check(values: dict[str, Any]) -> None:
    """Coerce ints to floats in place; raise ValueError on unknown keys, wrong types or out-of-range values."""
    meta = {f.name: f for f in fields(Config)}
    unknown = sorted(set(values) - set(meta))
    if unknown:
        raise ValueError(f"unknown config keys: {', '.join(unknown)}")
    for key, value in values.items():
        expected: Any = meta[key].type
        if expected is float and isinstance(value, int) and not isinstance(value, bool):
            values[key] = value = float(value)
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            raise ValueError(f"config key {key!r} must be {expected.__name__}, got {value!r}")
        lo, hi = meta[key].metadata.get("min"), meta[key].metadata.get("max")
        if expected in (int, float) and not (
            math.isfinite(value) and (lo is None or value >= lo) and (hi is None or value <= hi)
        ):
            raise ValueError(f"config key {key!r} must be between {lo} and {hi}, got {value!r}")


def config_schema(config: Config) -> list[dict[str, Any]]:
    """Adjustable options with metadata, current value and default, for the settings UI."""
    return [
        {"key": f.name, "type": getattr(f.type, "__name__", ""), "default": f.default,
         "value": getattr(config, f.name), **f.metadata}
        for f in fields(Config) if "group" in f.metadata
    ]


def apply_config(config: Config, updates: Mapping[str, Any]) -> None:
    """Validate then set adjustable options on a live Config; all or nothing."""
    values = dict(updates)
    known = Config.__dataclass_fields__
    fixed = sorted(k for k in values if k in known and "group" not in known[k].metadata)
    if fixed:
        raise ValueError(f"not adjustable at runtime: {', '.join(fixed)}")
    _check(values)
    for key, value in values.items():
        setattr(config, key, value)


def load_config(path: str | Path | None = None, overrides: Mapping[str, Any] | None = None) -> Config:
    values: dict[str, Any] = {}
    if path is not None:
        with open(path, "rb") as f:
            values.update(tomllib.load(f))
    values.update({k: v for k, v in (overrides or {}).items() if v is not None})
    _check(values)
    return Config(**values)
