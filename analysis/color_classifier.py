import cv2
import numpy as np

SAT_FLOOR = 80
VAL_FLOOR = 80
MIN_COLOR_FRACTION = 0.2


def classify_color(roi: np.ndarray) -> str:
    """Classify a light from a patch covering its core and surrounding ring.

    Overexposed cores read as white, so saturated red/green pixels anywhere in
    the patch win over white once they are a meaningful share of the bright pixels.
    """
    if roi.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

    red1 = cv2.inRange(hsv, (0, SAT_FLOOR, VAL_FLOOR), (10, 255, 255))
    red2 = cv2.inRange(hsv, (160, SAT_FLOOR, VAL_FLOOR), (180, 255, 255))
    green = cv2.inRange(hsv, (40, SAT_FLOOR, VAL_FLOOR), (90, 255, 255))
    white = cv2.inRange(hsv, (0, 0, 180), (180, 50, 255))

    red_count = cv2.countNonZero(red1) + cv2.countNonZero(red2)
    green_count = cv2.countNonZero(green)
    white_count = cv2.countNonZero(white)

    color, color_count = ("red", red_count) if red_count >= green_count else ("green", green_count)
    if color_count > 0 and color_count >= MIN_COLOR_FRACTION * (color_count + white_count):
        return color
    return "white" if white_count > 0 else "unknown"
