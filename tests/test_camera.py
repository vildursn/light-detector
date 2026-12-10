import cv2
import numpy as np
import pytest

from camera import video_file, webcam


class FakeCapture:
    instances: list["FakeCapture"] = []

    def __init__(self, script):
        self.script = list(script)
        self.released = False
        FakeCapture.instances.append(self)

    def isOpened(self):
        return True

    def read(self):
        ok = self.script.pop(0) if self.script else False
        return (True, np.zeros((2, 2, 3), np.uint8)) if ok else (False, None)

    def get(self, prop):
        return 25.0

    def set(self, prop, value):
        pass

    def release(self):
        self.released = True


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    FakeCapture.instances = []
    monkeypatch.setattr(webcam.time, "sleep", lambda s: None)
    monkeypatch.setattr(video_file.time, "sleep", lambda s: None)


def test_webcam_recovers_after_reconnect(monkeypatch):
    scripts = iter([[True, False, False, False], [True]])
    monkeypatch.setattr(cv2, "VideoCapture", lambda index: FakeCapture(next(scripts)))
    frames = webcam.WebcamAdapter().frames()
    next(frames)
    next(frames)
    assert len(FakeCapture.instances) == 2
    assert FakeCapture.instances[0].released


def test_webcam_gives_up_after_bounded_failures(monkeypatch):
    monkeypatch.setattr(cv2, "VideoCapture", lambda index: FakeCapture([]))
    with pytest.raises(RuntimeError):
        next(webcam.WebcamAdapter().frames())


def test_looping_empty_video_terminates(monkeypatch):
    monkeypatch.setattr(cv2, "VideoCapture", lambda path: FakeCapture([]))
    assert list(video_file.VideoFileAdapter("x.mp4", loop=True).frames()) == []


def test_looping_video_rewinds(monkeypatch):
    cap = FakeCapture([True, False, True, False, False])
    monkeypatch.setattr(cv2, "VideoCapture", lambda path: cap)
    assert len(list(video_file.VideoFileAdapter("x.mp4", loop=True).frames())) == 2
