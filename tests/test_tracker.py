import math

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


def test_colour_flicker_keeps_single_track(tracker):
    for color in ["red", "unknown", "red", "white"]:
        tracker.update([det(10, color)])
    assert len(tracker._lights) == 1


def test_detection_matches_nearest_track(tracker):
    tracker.update([det(10), det(16)])
    tracker.update([det(15)])
    near, far = sorted(tracker._lights, key=lambda t: t.bearing)
    assert far.bearing == 15
    assert near.bearing == 10


def test_time_comes_from_frame_not_wall_clock(monkeypatch):
    def forbidden():
        raise AssertionError("wall clock used")

    monkeypatch.setattr(tracker_module.time, "time", forbidden)
    LightTracker(Config()).update([det(10)], 5.0)


def test_single_frame_dropout_does_not_reset_confirmation(tracker, clock):
    tracker.update([det(10)])
    clock.now += 1
    tracker.update([])
    clock.now += 1
    assert len(tracker.update([det(10)])) == 1


def test_long_gap_restarts_confirmation(tracker, clock):
    tracker.update([det(10)])
    clock.now += 3
    assert tracker.update([det(10)]) == []
    clock.now += 1
    assert tracker.update([det(10)]) == []
    clock.now += Config().confirm_after_seconds
    assert len(tracker.update([det(10)])) == 1


def test_two_simultaneous_lights_not_merged(tracker):
    tracker.update([det(10, "red"), det(13, "red")])
    tracker.update([det(10, "red"), det(13, "red")])
    assert sorted(t.bearing for t in tracker._lights) == [10, 13]


def test_track_colour_is_majority_vote(tracker):
    for color in ["red", "white", "red", "white", "red"]:
        tracker.update([det(10, color)])
    assert tracker._lights[0].color == "red"


def test_unknown_alone_creates_no_track(tracker, clock):
    tracker.update([det(10, "unknown")])
    clock.now += 10
    assert tracker.update([det(10, "unknown")]) == []
    assert tracker._lights == []


def test_unknown_keeps_existing_track_alive(tracker, clock):
    tracker.update([det(10, "red")])
    clock.now += 1
    tracker.update([det(10, "unknown")])
    clock.now += 1
    assert [t.color for t in tracker.update([det(10, "unknown")])] == ["red"]


def run_frames(tracker, clock, frames, seconds=3.0, fps=10):
    for _ in range(int(seconds * fps)):
        tracker.update(frames)
        clock.now += 1 / fps
    return tracker._lights


@pytest.mark.parametrize("spacing", [0.4, 1.0, 2.0, 3.0])
def test_red_green_white_of_one_vessel_stay_separate(tracker, clock, spacing):
    lights = run_frames(tracker, clock, [det(10 - spacing, "red"), det(10, "white"), det(10 + spacing, "green")])
    assert sorted(light.color for light in lights) == ["green", "red", "white"]


def test_masthead_at_same_bearing_as_sidelight_is_separate(tracker, clock):
    lights = run_frames(tracker, clock, [det(10, "green"), det(10, "white")])
    assert sorted(light.color for light in lights) == ["green", "white"]


def test_masthead_keeps_own_track_when_sidelight_drops_out(tracker, clock):
    run_frames(tracker, clock, [det(10, "red"), det(10.5, "white")])
    lights = run_frames(tracker, clock, [det(10.5, "white")], seconds=0.5)
    assert sorted(light.color for light in lights) == ["red", "white"]


def test_colour_noise_on_one_light_is_one_track(tracker, clock):
    for color in ["red", "red", "white", "red", "green", "red", "red"]:
        tracker.update([det(10, color)])
        clock.now += 0.1
    assert [light.color for light in tracker._lights] == ["red"]


def test_clashing_colour_beyond_min_separation_is_new_track(tracker, clock):
    tracker.update([det(10, "red")])
    tracker.update([det(10.5, "green")])
    assert len(tracker._lights) == 2


def shore(n=12, start=-15.0, step=1.0):
    return [det(start + i * step, "white") for i in range(n)]


def test_static_cluster_raises_no_alerts(clock):
    tracker = LightTracker(Config(cluster_suppression=True))
    confirmed = []
    for _ in range(50):
        confirmed += tracker.update(shore())
        clock.now += 0.2
    assert confirmed == []


def test_cluster_suppression_is_off_by_default(tracker, clock):
    confirmed = []
    for _ in range(50):
        confirmed += tracker.update(shore())
        clock.now += 0.2
    assert len(confirmed) == 12


def test_isolated_light_near_cluster_still_alerts(clock):
    tracker = LightTracker(Config(cluster_suppression=True))
    confirmed = []
    for _ in range(50):
        confirmed += tracker.update(shore() + [det(-40, "green")])
        clock.now += 0.2
    assert [light.color for light in confirmed] == ["green"]


def test_small_group_is_not_a_cluster(clock):
    tracker = LightTracker(Config(cluster_suppression=True))
    confirmed = []
    for _ in range(20):
        confirmed += tracker.update(shore(n=5))
        clock.now += 0.2
    assert len(confirmed) == 5


def test_cluster_member_that_moves_is_released(clock):
    tracker = LightTracker(Config(cluster_suppression=True))
    confirmed = []
    for i in range(100):
        confirmed += tracker.update(shore(step=0.5) + [det(-9.0 + 0.05 * i, "white")])
        clock.now += 0.2
    assert len(confirmed) == 1


def test_camera_sway_does_not_release_cluster(clock):
    tracker = LightTracker(Config(cluster_suppression=True))
    confirmed = []
    for i in range(100):
        offset = 1.5 * math.sin(i * 0.05)
        confirmed += tracker.update([det(d.bearing + offset, "white") for d in shore()])
        clock.now += 0.2
    assert confirmed == []


def test_light_returning_after_long_gap_keeps_track_and_single_confirm(tracker, clock):
    confirmed = []
    for lit_for, dark_for in [(3.0, 8.0), (3.0, 8.0), (3.0, 0.0)]:
        for _ in range(int(lit_for * 10)):
            confirmed += tracker.update([det(10, "white")])
            clock.now += 0.1
        for _ in range(int(dark_for * 10)):
            tracker.update([])
            clock.now += 0.1
    assert len(confirmed) == 1
    assert {light.id for light in confirmed} == {1}
    assert len(tracker._lights) == 1


def test_light_not_revived_after_revive_window(clock):
    tracker = LightTracker(Config(light_revive_seconds=10.0))
    tracker.update([det(10)])
    clock.now += 20
    tracker.update([])
    clock.now += 20
    tracker.update([det(10)])
    assert [light.id for light in tracker._lights] == [2]


def test_revived_light_is_reported(tracker, clock):
    tracker.update([det(10)])
    clock.now += 8
    tracker.update([])
    assert len(tracker.gone) == 1
    clock.now += 2
    tracker.update([det(10)])
    assert [light.id for light in tracker.revived] == [1]


def test_revival_does_not_cross_colours(tracker, clock):
    tracker.update([det(10, "red")])
    clock.now += 8
    tracker.update([])
    clock.now += 2
    tracker.update([det(12, "green")])
    assert [light.color for light in tracker._lights] == ["green"]
