import cv2
import numpy as np
import pytest

from tests.conftest import GREEN, RED, WHITE, make_frame


@pytest.mark.parametrize(
    ("bgr", "expected"),
    [(RED, "red"), (GREEN, "green"), (WHITE, "white")],
)
def test_dot_detected_with_right_colour(analyzer, bgr, expected):
    detections = analyzer.analyze(make_frame(bgr))
    assert [d.color for d in detections] == [expected]


def test_bearing_of_centred_dot_is_zero(analyzer):
    (det,) = analyzer.analyze(make_frame(RED, center=(320, 240)))
    assert det.bearing == pytest.approx(0.0, abs=1.0)


def test_bearing_right_of_centre_is_positive(analyzer):
    (det,) = analyzer.analyze(make_frame(RED, center=(480, 240)))
    assert det.bearing == pytest.approx(22.5, abs=1.0)


def test_noise_gives_no_false_positives(analyzer):
    rng = np.random.default_rng(0)
    frame = np.clip(rng.normal(30, 25, (480, 640, 3)), 0, 255).astype(np.uint8)
    assert analyzer.analyze(frame) == []


def test_dark_frame_gives_no_detections(analyzer):
    assert analyzer.analyze(np.full((480, 640, 3), 20, np.uint8)) == []


def test_one_pixel_radius_light_is_missed(analyzer):
    # Documents current behaviour: a 1px-radius light falls below min_blob_area / morphological opening.
    assert analyzer.analyze(make_frame(RED, radius=1)) == []


@pytest.mark.parametrize("bgr", [(0, 128, 255), (255, 0, 0)], ids=["orange", "blue"])
def test_non_navigation_colours_are_unknown(analyzer, bgr):
    detections = analyzer.analyze(make_frame(bgr))
    assert [d.color for d in detections] == ["unknown"]


@pytest.mark.parametrize(("halo", "expected"), [(RED, "red"), (GREEN, "green")])
def test_overexposed_core_with_coloured_halo_keeps_halo_colour(analyzer, halo, expected):
    frame = make_frame(halo, radius=7)
    cv2.circle(frame, (320, 240), 5, WHITE, -1)
    assert [d.color for d in analyzer.analyze(frame)] == [expected]


def test_white_light_beside_green_halo_stays_white(analyzer):
    frame = np.full((480, 640, 3), 20, np.uint8)
    cv2.circle(frame, (320, 200), 3, WHITE, -1)
    cv2.circle(frame, (320, 214), 3, WHITE, -1)
    cv2.circle(frame, (320, 214), 6, (40, 130, 30), 2)
    colors = {round(d.bbox[1] + d.bbox[3] / 2): d.color for d in analyzer.analyze(frame)}
    assert colors[200] == "white"
