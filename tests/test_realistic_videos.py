import json

import cv2

from tools.make_realistic_videos import FPS, SCENES, generate


def test_generator_writes_short_clips_with_expectations(tmp_path):
    paths = generate(tmp_path, duration=2.0)
    assert {p.stem for p in paths} == set(SCENES)
    for path in paths:
        cap = cv2.VideoCapture(str(path))
        assert (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))) == (1280, 720)
        assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 2 * FPS
        spec = json.loads(path.with_suffix(".json").read_text())
        assert spec["expected"] and all(e["path"] for e in spec["expected"])


def test_generation_is_deterministic(tmp_path):
    a = generate(tmp_path / "a", ["camera_motion"], 1.0)[0].read_bytes()
    b = generate(tmp_path / "b", ["camera_motion"], 1.0)[0].read_bytes()
    assert a == b
