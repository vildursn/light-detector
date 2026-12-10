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
