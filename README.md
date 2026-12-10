# light-detector

Autonomous night watch system for sailboats. Detects navigation lights (red, green, white) from a camera feed and raises an alarm. Runs on Raspberry Pi; web UI is accessible from any browser on the same local network.

## Setup

```bash
pip install -r requirements.txt
```

> **Safety:** this is a hobby project and not a replacement for a proper lookout. Never rely on it alone for collision avoidance.

## Usage

**Terminal only (video file):**
```bash
python3 main.py                        # uses test_video.mp4 by default
python3 main.py path/to/video.mp4
```

**Terminal only (webcam):**
```bash
python3 main.py --webcam
```

**Web UI (video file):**
```bash
python3 main.py --web
python3 main.py --web path/to/video.mp4
```

**Web UI (webcam):**
```bash
python3 main.py --web --webcam
```

Open `http://localhost:8000` in a browser. On the same local network, replace `localhost` with the machine's IP address (e.g. `http://192.168.1.42:8000`).

**Custom port:**
```bash
python3 main.py --web --port 9000
```

## Android app

A standalone Android app is available — no server needed, detection runs fully on-device.

**Install:**

1. Go to the [latest release](../../releases/latest) and download `light-detector.apk`
2. Open the file on your Android phone or tablet
3. If prompted, allow *Install from unknown sources* (one-time)
4. Tap **Install**

The app works on phones and tablets in any orientation.

**Build from source** (requires a free [Expo](https://expo.dev) account):

```bash
cd mobile
npm install -g eas-cli
eas login
eas build --platform android --profile preview
```

EAS builds in the cloud — no Android Studio needed. When the build finishes, download the `.apk` from the link it prints and attach it to a GitHub release.

## Phone camera

The web UI has a **Camera** button that lets any device with a browser use its own camera as the video source — frames are sent to the server for analysis and detections are overlaid live.

Works on Mac and Android over plain HTTP. iPhone requires HTTPS.

**iPhone via Tailscale (recommended):**

1. Install [Tailscale](https://tailscale.com) on Mac and iPhone, log in with the same account
2. Enable HTTPS at [login.tailscale.com/admin/dns](https://login.tailscale.com/admin/dns)
3. Generate a cert:
   ```bash
   tailscale cert $(tailscale status --json | python3 -c \
     "import sys,json; d=json.load(sys.stdin); print(d['Self']['DNSName'].rstrip('.'))")
   ```
4. Start the server with the cert:
   ```bash
   python3 main.py --web --ssl-cert <hostname>.crt --ssl-key <hostname>.key
   ```
5. Open `https://<hostname>:8000` on iPhone → tap **Camera**

**Quick test (requires internet):**
```bash
# Terminal 1
python3 main.py --web

# Terminal 2
ssh -R 80:localhost:8000 localhost.run
```

Opens a temporary `https://...localhost.run` URL — works on iPhone without any setup.

## Test video

Generate a 20-second test video with lights appearing briefly at various bearings:
```bash
python3 create_test_video.py
```

## Architecture

Three modular layers — any can be swapped independently:

| Layer | Protocol | Implementations |
|---|---|---|
| Camera | `CameraSource` | `VideoFileAdapter`, `WebcamAdapter` |
| Analysis | `Analyzer` | `OpenCVAnalyzer`, `YOLOAnalyzer` (optional) |
| Output | — | `Logger` (SQLite), `AudioAlarm`, web UI (FastAPI + WebSocket) |

Detections are logged to `detections.db`.

## Configuration

Defaults and units are documented in `config.py`. Override them with a TOML file (`--config path.toml`, see `config.example.toml`) and/or CLI flags; flags win over the file:

| Setting | Default | Description |
|---|---|---|
| `camera_fov` | `90.0` | Camera horizontal field of view in degrees |
| `heading_offset` | `0.0` | Degrees offset from bow (0 = camera points forward) |
| `brightness_threshold` | `200` | Pixel brightness cutoff (0–255) |
| `min_confidence` | `0.10` | Discard detections below this confidence |
| `track_min_separation` | `0.3` | Degrees; a detection of a clashing colour (red/green/white) is only merged into a nearby track within this, otherwise it is a separate light |
| `confirm_after_seconds` | `2.0` | Seconds a light must be visible before alerting |
| `alert_cooldown_seconds` | `60.0` | Minimum seconds between re-alerts for the same light |
| `analyzer` | `"opencv"` | `"opencv"` or `"yolo"` |

```bash
python main.py test_video.mp4 --config config.example.toml --fov 70 --heading-offset 15
```

Flags: `--fov`, `--heading-offset`, `--brightness-threshold`, `--min-confidence`, `--bearing-tolerance`, `--confirm-after`, `--gone-after`, `--miss-tolerance`, `--alert-cooldown`. Any other `Config` field can be set in the TOML file; unknown keys are rejected.

### Web settings

With `--web`, the Settings button opens a panel with every adjustable option (detection, tracking, suppression, flash, alarm), grouped, with units, help text, the current value and a per-option Reset to default. Changes apply live to the running analyzer and tracker, are validated (unknown keys, wrong types and out-of-range values are rejected) and are not written to the config file or kept after a restart. The same is available as `GET`/`POST /api/config` (POST takes a JSON object of option values; both need the token if one is set). MQTT settings are shown read-only. The panel is built from the metadata on the `Config` fields in `config.py`, so a new option shows up when it is declared with `_opt(...)`.

### Static light clusters

Tracked lights chained together with gaps of at most `cluster_max_gap` degrees form a group; a group of `cluster_min_lights` or more (shore lights, a marina) raises no alerts as long as every member keeps its position relative to the group centre within `cluster_static_tolerance` degrees. Because positions are relative to the group, camera sway does not matter. A member that moves relative to the group is released and alerts normally. Tradeoffs: a vessel at anchor, or stern-on and moving with the rest of a fleet, inside such a group stays silent, and a dense group that really is moving as one block looks static. Off by default; set `cluster_suppression = true` to enable it (otherwise every light alerts).

### Flash character

Each tracked light's on/off history is classified IALA E-110 style as `Fl` (dark longer than lit), `Iso` (equal), `Oc` (lit longer than dark) or `F` (continuously lit), and shown in the log and web UI. It needs `flash_min_cycles` (3) complete cycles, otherwise it is `unknown`. Group flashes `Fl(n)` (n flashes, then a gap at least `flash_group_gap_ratio` times longer than the gaps within a group) are reported as `Fl` with `flash_group = n` and the full group period; they need `flash_min_cycles` complete groups. A light that shrinks for at least `flash_fade_seconds` before vanishing (fog, haze) is treated as fading, not flashing, so it stays `F`; a real flash with a slower decay than that is misread the same way. Informational only: it never affects alerts. Lights dark for longer than `light_gone_after_seconds` are dropped as tracks, so raise that for slow flashers. A gone light that reappears within `light_revive_seconds` (30, 0 = off) at a compatible bearing and colour is the same track: it keeps its history and does not confirm again, but a different light appearing at the same spot inside that window is merged into it.

### MQTT

`pip install -e ".[mqtt]"`, then set `mqtt_enabled = true` (plus `mqtt_host`, `mqtt_port`, `mqtt_username`, `mqtt_password`, `mqtt_topic_prefix`) in the config file. Off by default. Each confirmed light publishes a retained JSON `{"state": "ON", ...}` to `<prefix>/light/<id>`; once the tracker drops it, `OFF` follows after `mqtt_off_delay_seconds`. Remaining lights are set to `OFF` on exit.

## Development

```bash
pip install -e ".[dev]"      # add ,yolo for the optional YOLO analyzer
ruff check .
mypy .
pytest
```
