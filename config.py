from dataclasses import dataclass


@dataclass
class Config:
    camera_fov: float = 90.0        # horizontal field of view in degrees
    heading_offset: float = 0.0     # degrees: 0 = camera points to bow
    brightness_threshold: int = 200  # used only when adaptive_threshold is False
    min_blob_area: int = 5
    max_blob_area: int = 5000
    min_circularity: float = 0.3    # 0=any shape, 1=perfect circle; rejects streaks/reflections
    morph_open_size: int = 3        # morphological opening kernel (removes isolated noise pixels)
    analyzer: str = "opencv"        # "opencv" | "yolo"
    min_confidence: float = 0.10    # detections below this are discarded

    # Light tracking / deduplication
    track_bearing_tolerance: float = 7.0    # degrees — two detections are the same light if within this
    confirm_after_seconds: float = 2.0      # must be seen this long before triggering an alert
    light_gone_after_seconds: float = 5.0   # not seen for this long → considered gone
    miss_tolerance_seconds: float = 2.0     # gaps shorter than this do not restart confirmation
    alert_cooldown_seconds: float = 60.0    # min time between re-alerts for the same persistent light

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
