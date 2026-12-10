import cv2
import numpy as np
import pytest

from analysis.color_classifier import classify_color
from tests.conftest import GREEN, RED, WHITE


def patch(bgr):
    return np.full((5, 5, 3), bgr, np.uint8)


@pytest.mark.parametrize(
    ("bgr", "expected"),
    [
        (RED, "red"),
        (GREEN, "green"),
        (WHITE, "white"),
        ((0, 128, 255), "unknown"),
        ((255, 0, 0), "unknown"),
        ((0, 0, 0), "unknown"),
    ],
)
def test_classify_color(bgr, expected):
    assert classify_color(patch(bgr)) == expected


def test_red_wraps_around_hue_axis():
    magenta_red = patch((60, 0, 255))
    assert classify_color(magenta_red) == "red"


def test_empty_roi_is_unknown():
    assert classify_color(np.empty((0, 0, 3), np.uint8)) == "unknown"


def haloed(core_bgr, halo_bgr):
    img = np.full((41, 41, 3), 20, np.uint8)
    cv2.circle(img, (20, 20), 11, halo_bgr, -1)
    cv2.circle(img, (20, 20), 9, core_bgr, -1)
    return img


@pytest.mark.parametrize(("halo", "expected"), [((0, 0, 255), "red"), ((0, 255, 0), "green")])
def test_saturated_white_core_with_coloured_halo(halo, expected):
    assert classify_color(haloed(WHITE, halo)) == expected


def test_white_core_with_dark_surround_stays_white():
    assert classify_color(haloed(WHITE, (20, 20, 20))) == "white"


def test_dim_colour_below_value_floor_is_ignored():
    assert classify_color(haloed(WHITE, (0, 0, 60))) == "white"
