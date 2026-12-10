import cv2
import numpy as np
import pytest

from analysis.opencv_analyzer import OpenCVAnalyzer
from config import Config

RED = (0, 0, 255)
GREEN = (0, 255, 0)
WHITE = (255, 255, 255)


def make_frame(color, radius=4, center=(320, 240), background=20, size=(480, 640)):
    frame = np.full((*size, 3), background, np.uint8)
    cv2.circle(frame, center, radius, color, -1)
    return frame


@pytest.fixture
def analyzer():
    return OpenCVAnalyzer(Config())
