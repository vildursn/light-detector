import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

W, H, FPS = 1280, 720, 30
HORIZON = 330
FOV = 90.0

RED = (30, 30, 255)
GREEN = (80, 255, 60)
WHITE = (255, 250, 245)
AMBER = (40, 150, 255)


@dataclass
class Track:
    id: str
    color: str
    bgr: tuple
    x: Callable[[float], float]
    y: Callable[[float], float]
    r: Callable[[float], float]
    on: Callable[[float], float]
    t0: float
    t1: float
    flash: str = "F"
    expect: str = "confirm"
    group: str = ""
    note: str = ""


@dataclass
class Scene:
    duration: float
    tracks: list[Track]
    stars: int = 0
    planet: tuple | None = None
    reflect: bool = False
    spray: int = 0
    motion: bool = False
    gain: Callable[[float], float] = lambda t: 1.0
    haze: Callable[[float], float] = lambda t: 0.0
    pad_px: float = 4.0
    notes: str = ""


def const(v: float) -> Callable[[float], float]:
    return lambda t: v


def smooth(t: float, a: float, b: float) -> float:
    return float(np.clip((t - a) / (b - a), 0.0, 1.0))


def square(segments: list[tuple[float, bool]]) -> Callable[[float], float]:
    total = sum(d for d, _ in segments)

    def on(t: float) -> float:
        p = t % total
        for d, lit in segments:
            if p < d:
                return min(1.0, p / 0.08, (d - p) / 0.08) if lit else 0.0
            p -= d
        return 0.0

    return on


def sprite(layer: np.ndarray, x: float, y: float, bgr: tuple, r: float, level: float) -> None:
    if level <= 0.003:
        return
    r = max(r, 0.7)
    sigma = r * 2.6 + 2.0
    half = int(sigma * 4)
    x0, x1 = max(0, int(x) - half), min(W, int(x) + half + 1)
    y0, y1 = max(0, int(y) - half), min(H, int(y) + half + 1)
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    d2 = (xx - x) ** 2 + (yy - y) ** 2
    core = 3.0 * np.exp(-d2 / (2 * (r * 0.6) ** 2))
    halo = 0.3 * np.exp(-d2 / (2 * sigma**2))
    val = ((core + halo) * level)[..., None] * (np.array(bgr, np.float32) / 255.0)
    bleed = np.clip(val - 1.0, 0, None).sum(-1, keepdims=True) * 0.6
    layer[y0:y1, x0:x1] += val + bleed


def make_base(rng: np.random.Generator, scene: Scene) -> tuple[np.ndarray, np.ndarray]:
    ys = np.arange(H, dtype=np.float32)[:, None]
    sky = 0.016 + 0.035 * np.clip(ys / HORIZON, 0, 1) ** 2
    sea = 0.075 * np.clip(1 - (ys - HORIZON) / (H - HORIZON), 0, 1) ** 1.5 + 0.012
    lum = np.where(ys < HORIZON, sky, sea).astype(np.float32)
    base = np.repeat(np.repeat(lum, W, axis=1)[..., None], 3, axis=2) * np.array([1.25, 1.0, 0.8], np.float32)
    base[HORIZON - 1 : HORIZON + 1] += 0.025
    ripple = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 6) * 0.05
    ripple[:HORIZON] = 0
    for _ in range(scene.stars):
        sx, sy = int(rng.integers(0, W)), int(rng.integers(0, HORIZON - 15))
        base[sy, sx] = float(rng.uniform(0.3, 0.9))
    if scene.planet:
        px, py, pr = scene.planet
        cv2.circle(base, (px, py), pr, (0.75, 0.9, 1.0), -1, cv2.LINE_AA)
    return base, ripple


def render(scene: Scene, path: Path, seed: int) -> None:
    rng = np.random.default_rng(seed)
    base, ripple = make_base(rng, scene)
    pool = [rng.normal(0, 0.012, (H, W, 3)).astype(np.float32) for _ in range(4)]
    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), FPS, (W, H))
    for i in range(int(scene.duration * FPS)):
        t = i / FPS
        f = base + np.roll(ripple, int(t * 25), axis=1)[..., None] * np.array([0.8, 1.0, 0.7], np.float32)
        for tr in scene.tracks:
            if not tr.t0 <= t <= tr.t1:
                continue
            lvl, x, y, r = tr.on(t), tr.x(t), tr.y(t), tr.r(t)
            sprite(f, x, y, tr.bgr, r, lvl)
            if scene.reflect and lvl > 0.05:
                for j in range(1, 22):
                    ry = max(y, HORIZON) + 8 + j * 9
                    rx = x + 5 * math.sin(ry * 0.045 + t * 2.7) + 3 * math.sin(ry * 0.13 - t * 4.1)
                    sprite(f, rx, ry, tr.bgr, r * 0.5, 0.45 * lvl * math.exp(-j / 9) * (0.6 + 0.4 * math.sin(j + t * 6)))
        for _ in range(scene.spray):
            sx, sy = int(rng.integers(0, W)), int(rng.integers(HORIZON + 20, H))
            f[sy, sx] += rng.uniform(0.2, 0.8)
            if rng.random() < 0.3:
                f[sy, min(sx + 1, W - 1)] += 0.3
        if scene.motion:
            ang = 2.0 * math.sin(2 * math.pi * t / 6.0)
            dx, dy = 8 * math.sin(2 * math.pi * t / 7.3), 14 * math.sin(2 * math.pi * t / 4.3)
            m = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
            m[:, 2] += np.array([dx, dy])
            f = cv2.warpAffine(f, m, (W, H), borderMode=cv2.BORDER_REPLICATE)
        f += scene.haze(t)
        f += np.roll(pool[i % 4], int(rng.integers(0, W)), axis=1)
        f *= scene.gain(t)
        out.write((np.clip(f, 0, 1) * 255).astype(np.uint8))
    out.release()


def expectations(name: str, scene: Scene) -> dict:
    groups: dict[str, list[Track]] = {}
    for tr in scene.tracks:
        groups.setdefault(tr.group or tr.id, []).append(tr)
    out = []
    for key, trs in groups.items():
        t0, t1 = min(t.t0 for t in trs), max(t.t1 for t in trs)
        path = []
        for t in np.arange(t0, t1 + 0.5, 0.5):
            xs = [tr.x(float(t)) for tr in trs if tr.t0 <= t <= tr.t1]
            if xs:
                path.append([float(t), ((min(xs) - scene.pad_px) / W - 0.5) * FOV, ((max(xs) + scene.pad_px) / W - 0.5) * FOV])
        colors = {tr.color for tr in trs}
        out.append({"id": key, "color": colors.pop() if len(colors) == 1 else "any", "flash": trs[0].flash,
                    "kind": trs[0].expect, "t": [t0, t1], "path": path, "note": trs[0].note})
    return {"video": f"{name}.mp4", "fps": FPS, "fov": FOV, "notes": scene.notes, "expected": out}


def approaching(d: float) -> Scene:
    def s(t: float) -> float:
        return 0.5 + 7.0 * (t / d) ** 2

    def xc(t: float) -> float:
        return 700 + 1.2 * t

    def bright(t: float) -> float:
        return 0.45 + 0.55 * smooth(t, 0, d * 0.5)

    return Scene(d, [
        Track("red", "red", RED, lambda t: xc(t) - 5 * s(t), lambda t: HORIZON - 2, lambda t: 1.0 + 0.9 * s(t), bright, 0, d),
        Track("green", "green", GREEN, lambda t: xc(t) + 5 * s(t), lambda t: HORIZON - 2, lambda t: 1.0 + 0.9 * s(t), bright, 0, d),
        Track("masthead", "white", WHITE, xc, lambda t: HORIZON - 2 - 6 * s(t), lambda t: 1.0 + 0.8 * s(t), bright, 0, d),
    ], notes="sidelight separation grows to ~5 deg; masthead overlaps sidelights in bearing", pad_px=4)


def crossing(d: float) -> Scene:
    a0, a1 = 0.05 * d, 0.95 * d
    return Scene(d, [
        Track("A_green", "green", GREEN, lambda t: 80 + 1100 * (t - a0) / (a1 - a0), const(HORIZON - 6), const(2.5), const(1.0), a0, a1),
        Track("A_masthead", "white", WHITE, lambda t: 80 + 1100 * (t - a0) / (a1 - a0), const(HORIZON - 20), const(2.2), const(1.0), a0, a1),
        Track("B_red", "red", RED, lambda t: 1150 - 700 * (t - a0) / (a1 - a0), const(HORIZON + 14), const(3.5), const(1.0), a0, a1),
        Track("B_masthead", "white", WHITE, lambda t: 1150 - 700 * (t - a0) / (a1 - a0), const(HORIZON - 4), const(3.0), const(1.0), a0, a1),
    ], notes="constant-speed crossers; mastheads share bearing with their sidelight", pad_px=6)


def buoys(d: float) -> Scene:
    fl3 = square([(0.5, True), (1.0, False), (0.5, True), (1.0, False), (0.5, True), (6.5, False)])
    fl5 = square([(1.0, True), (4.0, False)])
    iso = square([(2.0, True), (2.0, False)])
    rng = np.random.default_rng(7)
    shore = []
    for k in range(26):
        col, bgr = ("amber", AMBER) if k % 3 == 0 else ("white", WHITE)
        sx = float(rng.uniform(420, 660))
        sy = float(rng.uniform(HORIZON - 8, HORIZON - 1))
        tw = float(rng.uniform(0.8, 1.0))
        shore.append(Track(f"shore{k}", col, bgr, const(sx), const(sy), const(float(rng.uniform(1.0, 1.8))), const(tw), 0, d,
                           expect="ignore", group="shore_cluster", note="fixed shore lights; should not be reported as nav lights"))
    return Scene(d, [
        Track("white_Fl3", "white", WHITE, const(250), lambda t: HORIZON + 40 + 2 * math.sin(t * 1.3), const(2.8), fl3, 0, d, flash="Fl"),
        Track("green_Fl5", "green", GREEN, const(900), lambda t: HORIZON + 70 + 3 * math.sin(t * 1.1), const(3.2), fl5, 0, d, flash="Fl"),
        Track("white_Iso4", "white", WHITE, const(1120), lambda t: HORIZON + 22 + 2 * math.sin(t * 0.9), const(2.2), iso, 0, d, flash="Iso"),
        *shore,
    ], notes="Fl(3) group flashing is not an IALA char the classifier knows; expected flash 'Fl' is the closest")


def reflections(d: float) -> Scene:
    return Scene(d, [
        Track("anchored_white", "white", WHITE, const(640), const(HORIZON - 6), const(3.0), const(1.0), 0, d),
        Track("green", "green", GREEN, const(330), const(HORIZON - 3), const(2.5), const(1.0), 0, d),
        Track("planet", "white", WHITE, const(980), const(110), const(0.7), const(0.0), 0, d, expect="ignore",
              note="planet drawn into the base image; steady white point in the sky"),
    ], stars=160, planet=(980, 110, 2), reflect=True, spray=45, pad_px=18,
        notes="reflection streaks below the lights, 1px stars, sea spray speckles")


def camera_motion(d: float) -> Scene:
    return Scene(d, [
        Track("red", "red", RED, const(500), const(HORIZON - 3), const(3.0), const(1.0), 0, d),
        Track("green", "green", GREEN, const(780), const(HORIZON - 3), const(3.0), const(1.0), 0, d),
        Track("white", "white", WHITE, const(1000), const(HORIZON - 8), const(2.6), const(1.0), 0, d),
    ], motion=True, spray=15, pad_px=40,
        gain=lambda t: 1.0 + 0.35 * math.sin(2 * math.pi * t / 9) + (0.3 if (t % 14) > 11 else 0.0),
        notes="roll +-2deg, pitch +-14px, sway +-8px, exposure gain 0.65-1.65")


def fog(d: float) -> Scene:
    rng = np.random.default_rng(11)
    drops: dict[str, set[int]] = {}
    for key in ("red", "white", "green"):
        s: set[int] = set()
        t = float(rng.uniform(2, 5))
        while t < d:
            n = int(rng.integers(1, 4))
            s.update(range(int(t * FPS), int(t * FPS) + n))
            t += float(rng.uniform(2.5, 6))
        drops[key] = s

    def lit(key: str, period: float, phase: float) -> Callable[[float], float]:
        def on(t: float) -> float:
            if int(t * FPS) in drops[key]:
                return 0.0
            return float(np.clip(0.55 + 0.6 * math.sin(2 * math.pi * t / period + phase), 0.0, 1.0)) * smooth(t, 0, 3)

        return on

    return Scene(d, [
        Track("red", "red", RED, const(300), const(HORIZON - 4), const(3.0), lit("red", 16, 0.5), 0, d),
        Track("white", "white", WHITE, const(640), const(HORIZON - 4), const(3.0), lit("white", 20, 2.0), 0, d),
        Track("green", "green", GREEN, const(1000), const(HORIZON - 4), const(3.0), lit("green", 13, 4.0), 0, d),
    ], haze=lambda t: 0.03 + 0.02 * math.sin(t / 5), pad_px=3,
        notes="slow fades (can drop below threshold for seconds) plus 1-3 frame dropouts every 2.5-6 s")


SCENES: dict[str, tuple[Callable[[float], Scene], float]] = {
    "approaching_vessel": (approaching, 45),
    "crossing_vessel": (crossing, 40),
    "buoy_flashing": (buoys, 60),
    "water_reflections": (reflections, 40),
    "camera_motion": (camera_motion, 40),
    "fog_dropouts": (fog, 45),
}


def generate(out_dir: Path, names: list[str] | None = None, duration: float | None = None, seed: int = 1) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in names or list(SCENES):
        build, default_d = SCENES[name]
        scene = build(duration or default_d)
        path = out_dir / f"{name}.mp4"
        render(scene, path, seed)
        path.with_suffix(".json").write_text(json.dumps(expectations(name, scene), indent=2))
        paths.append(path)
    return paths


def main() -> None:
    p = argparse.ArgumentParser(description="Generate realistic night-sea test videos")
    p.add_argument("--out", default="videos")
    p.add_argument("--only", nargs="*", choices=list(SCENES))
    p.add_argument("--duration", type=float, help="override duration (seconds)")
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    for path in generate(Path(a.out), a.only, a.duration, a.seed):
        print(path.resolve())


if __name__ == "__main__":
    main()
