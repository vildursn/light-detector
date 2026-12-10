import time
from typing import Iterator

import cv2

from camera.base import Frame

_MAX_FAILURES = 10
_RECONNECT_AFTER = 3
_MAX_BACKOFF = 2.0


class WebcamAdapter:
    def __init__(self, index: int = 0):
        self._index = index
        self._cap = cv2.VideoCapture(index)
        if not self._cap.isOpened():
            raise ValueError(f"Cannot open webcam {index}")

    def _reconnect(self) -> None:
        self._cap.release()
        self._cap = cv2.VideoCapture(self._index)

    def frames(self) -> Iterator[Frame]:
        failures = 0
        while True:
            ret, image = self._cap.read()
            if ret:
                failures = 0
                yield Frame(image=image, timestamp=time.time())
                continue
            failures += 1
            if failures >= _MAX_FAILURES:
                raise RuntimeError(f"Webcam {self._index} stopped delivering frames")
            time.sleep(min(0.1 * 2 ** (failures - 1), _MAX_BACKOFF))
            if failures >= _RECONNECT_AFTER:
                self._reconnect()

    def release(self) -> None:
        self._cap.release()
