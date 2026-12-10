import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Mapping


@dataclass
class Config:
    camera_fov: float = 90.0        # horizontal field of view, degrees
    heading_offset: float = 0.0     # degrees, positive = clockwise; 0 = camera points to bow
    brightness_threshold: int = 200  # used only when adaptive_threshold is False
    min_blob_area: int = 5
    max_blob_area: int = 5000
    min_circularity: float = 0.3    # 0=any shape, 1=perfect circle; rejects streaks/reflections
    morph_open_size: int = 3        # morphological opening kernel (removes isolated noise pixels)
    analyzer: str = "opencv"        # "opencv" | "yolo"
    min_confidence: float = 0.10    # detections below this are discarded

    # Light tracking / deduplication
    track_bearing_tolerance: float = 7.0    # degrees: two detections are the same light if within this
    track_min_separation: float = 0.3       # degrees: a colour-clashing detection closer than this is the same light
    confirm_after_seconds: float = 2.0      # seconds: must be seen this long before triggering an alert
    light_gone_after_seconds: float = 5.0   # seconds: not seen for this long → considered gone
    light_revive_seconds: float = 30.0      # seconds: a gone light that reappears within this keeps its track (0 = off)
    miss_tolerance_seconds: float = 2.0     # seconds: gaps shorter than this do not restart confirmation
    alert_cooldown_seconds: float = 60.0    # seconds: min time between re-alerts for the same persistent light

    # Static cluster suppression: a dense group of lights that keep their positions relative to each other
    # (shore lights, a marina) raises no alerts. A vessel at anchor inside such a group is suppressed too.
    cluster_suppression: bool = False
    cluster_min_lights: int = 6             # tracked lights chained together to count as a cluster
    cluster_max_gap: float = 4.0            # degrees: lights closer than this are chained into one group
    cluster_static_tolerance: float = 1.0   # degrees: a member moving more than this relative to its group is released

    # Flash character (IALA E-110 style); informational only, never affects alerts
    flash_min_cycles: int = 3               # complete lit+dark cycles required before classifying
    flash_min_gap_seconds: float = 0.2      # seconds: dark gaps shorter than this are dropouts, not flashes
    flash_fixed_after_seconds: float = 10.0  # seconds continuously lit before calling it fixed
    flash_iso_tolerance: float = 0.2        # lit/dark ratio within 1 +/- this is Iso
    flash_fade_seconds: float = 0.5         # shrinking this long before vanishing = fade, not a flash
    flash_group_gap_ratio: float = 2.0      # Fl(n): gap between groups vs gaps within a group
    flash_max_period_cv: float = 0.25       # period std/mean above this is too irregular to classify

    # MQTT output (needs the `mqtt` extra)
    mqtt_enabled: bool = False
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_topic_prefix: str = "light-detector"
    mqtt_off_delay_seconds: float = 10.0    # seconds a gone light stays ON before OFF is published

    # Adaptive thresholding
    adaptive_threshold: bool = True
    adaptive_margin: int = 80       # required brightness above background median
    min_threshold: int = 120        # floor — keeps sensitivity in very dark scenes
    max_threshold: int = 245        # ceiling — avoids matching pure overexposure

    # Glare filtering
    glare_filter: bool = True
    glare_value_min: int = 252      # HSV-V cutoff for blown-out pixels
    glare_min_area: int = 300       # blobs larger than this are glare, not lights
    glare_dilate_px: int = 25       # expand glare mask to suppress halos


def load_config(path: str | Path | None = None, overrides: Mapping[str, Any] | None = None) -> Config:
    values: dict[str, Any] = {}
    if path is not None:
        with open(path, "rb") as f:
            values.update(tomllib.load(f))
    values.update({k: v for k, v in (overrides or {}).items() if v is not None})
    types: dict[str, Any] = {f.name: f.type for f in fields(Config)}
    unknown = sorted(set(values) - set(types))
    if unknown:
        raise ValueError(f"unknown config keys: {', '.join(unknown)}")
    for key, value in values.items():
        expected = types[key]
        if expected is float and isinstance(value, int) and not isinstance(value, bool):
            values[key] = value = float(value)
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            raise ValueError(f"config key {key!r} must be {expected.__name__}, got {value!r}")
    return Config(**values)
