import pytest

from alerts import tracker as tracker_module
from alerts.tracker import LightTracker
from analysis.base import Detection
from config import Config


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(tracker_module.time, "time", c)
    return c


@pytest.fixture
def tracker(clock):
    return LightTracker(Config())


def det(bearing, color="red"):
    return Detection(bearing=bearing, color=color, confidence=1.0, bbox=(0, 0, 1, 1))


def test_light_confirmed_after_confirm_window(tracker, clock):
    assert tracker.update([det(10)]) == []
    clock.now += Config().confirm_after_seconds
    confirmed = tracker.update([det(10)])
    assert [light.color for light in confirmed] == ["red"]


def test_confirmed_light_not_repeated_within_cooldown(tracker, clock):
    tracker.update([det(10)])
    clock.now += 2
    assert len(tracker.update([det(10)])) == 1
    clock.now += 1
    assert tracker.update([det(10)]) == []


def test_light_realerted_after_cooldown(tracker, clock):
    tracker.update([det(10)])
    clock.now += 2
    assert len(tracker.update([det(10)])) == 1
    for _ in range(14):
        clock.now += 4
        assert tracker.update([det(10)]) == []
    clock.now += 4
    assert len(tracker.update([det(10)])) == 1


def test_detections_within_tolerance_are_one_light(tracker):
    tracker.update([det(10)])
    tracker.update([det(14)])
    assert len(tracker._lights) == 1


def test_detections_beyond_tolerance_are_separate_lights(tracker):
    tracker.update([det(10), det(30)])
    assert len(tracker._lights) == 2


def test_different_colours_at_same_bearing_are_separate_lights(tracker):
    tracker.update([det(10, "red"), det(10, "green")])
    assert len(tracker._lights) == 2


def test_light_dropped_after_gone_window(tracker, clock):
    tracker.update([det(10)])
    clock.now += Config().light_gone_after_seconds
    tracker.update([])
    assert tracker._lights == []


def test_unseen_light_within_gone_window_is_kept(tracker, clock):
    tracker.update([det(10)])
    clock.now += Config().light_gone_after_seconds - 1
    tracker.update([])
    assert len(tracker._lights) == 1


@pytest.mark.xfail(reason="colour flicker splits one physical light into several tracks", strict=True)
def test_colour_flicker_keeps_single_track(tracker):
    for color in ["red", "unknown", "red", "white"]:
        tracker.update([det(10, color)])
    assert len(tracker._lights) == 1


@pytest.mark.xfail(reason="match is first within tolerance, not nearest", strict=True)
def test_detection_matches_nearest_track(tracker):
    tracker.update([det(10), det(16)])
    tracker.update([det(15)])
    near, far = sorted(tracker._lights, key=lambda t: t.bearing)
    assert far.bearing == 15
    assert near.bearing == 10


@pytest.mark.xfail(reason="tracker uses wall-clock time.time(); timestamps should come from the frame", strict=True)
def test_time_comes_from_frame_not_wall_clock(monkeypatch):
    def forbidden():
        raise AssertionError("wall clock used")

    monkeypatch.setattr(tracker_module.time, "time", forbidden)
    LightTracker(Config()).update([det(10)])
