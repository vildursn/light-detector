import pytest

from alerts.tracker import LightTracker
from analysis.base import Detection
from config import Config


def run_pattern(lit_s, dark_s, cycles, fps=10, cfg=None, lead_dark=0.0):
    cfg = cfg or Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=10.0, color="white", confidence=1.0, bbox=(0, 0, 4, 4))]
    t = 0.0
    seq = [(True, lit_s), (False, dark_s)] * cycles + [(True, lit_s)]
    for lit, dur in seq:
        for _ in range(round(dur * fps)):
            tracker.update(det if lit else [], timestamp=t)
            t += 1 / fps
    return tracker._lights[0]


@pytest.mark.parametrize(
    "lit,dark,expected",
    [(1.0, 4.0, "Fl"), (2.0, 2.0, "Iso"), (4.0, 1.0, "Oc")],
)
def test_classification(lit, dark, expected):
    light = run_pattern(lit, dark, cycles=5)
    assert light.flash == expected
    assert light.flash_period == pytest.approx(lit + dark, abs=0.3)


def test_too_few_cycles_unknown():
    assert run_pattern(1.0, 4.0, cycles=2).flash == "unknown"


def test_fixed_after_long_continuous():
    cfg = Config(light_gone_after_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=0.0, color="red", confidence=1.0, bbox=(0, 0, 4, 4))]
    for i in range(150):
        tracker.update(det, timestamp=i * 0.1)
        if i == 50:
            assert tracker._lights[0].flash == "unknown"
    assert tracker._lights[0].flash == "F"


def test_brief_dropouts_not_flicker():
    cfg = Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=0.0, color="red", confidence=1.0, bbox=(0, 0, 4, 4))]
    for i in range(300):
        tracker.update([] if i % 20 == 5 else det, timestamp=i * 0.1)
    assert tracker._lights[0].flash == "F"


def test_irregular_is_unknown():
    cfg = Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=0.0, color="red", confidence=1.0, bbox=(0, 0, 4, 4))]
    t = 0.0
    pattern = [(True, 1), (False, 1), (True, 3), (False, 7), (True, 1), (False, 2), (True, 6), (False, 1), (True, 1)]
    for lit, dur in pattern:
        for _ in range(int(dur * 10)):
            tracker.update(det if lit else [], timestamp=t)
            t += 0.1
    assert tracker._lights[0].flash == "unknown"


def test_alert_criteria_unchanged_by_flash():
    cfg = Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=0.0, color="red", confidence=1.0, bbox=(0, 0, 4, 4))]
    confirmed = [tracker.update(det, timestamp=i * 0.1) for i in range(30)]
    assert sum(len(c) for c in confirmed) == 1


def run_sequence(seq, fps=10, area=4):
    cfg = Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    det = [Detection(bearing=10.0, color="white", confidence=1.0, bbox=(0, 0, area, area))]
    t = 0.0
    for lit, dur in seq:
        for _ in range(round(dur * fps)):
            tracker.update(det if lit else [], timestamp=t)
            t += 1 / fps
    return tracker._lights[0]


@pytest.mark.parametrize("n", [2, 3, 4])
def test_group_flash(n):
    group = [(True, 0.5), (False, 1.0)] * (n - 1) + [(True, 0.5), (False, 6.0)]
    light = run_sequence(group * 6 + [(True, 0.5)])
    assert (light.flash, light.flash_group) == ("Fl", n)
    assert light.flash_period == pytest.approx(0.5 * n + (n - 1) + 6.0, abs=0.3)


def test_group_flash_needs_enough_groups():
    group = [(True, 0.5), (False, 1.0), (True, 0.5), (False, 6.0)]
    assert run_sequence(group * 2 + [(True, 0.5)]).flash == "unknown"


def test_single_flash_has_group_of_one():
    assert run_pattern(1.0, 4.0, cycles=5).flash_group == 1


def test_irregular_pattern_without_groups_stays_unknown():
    seq = [(True, 0.5), (False, 1.0), (True, 0.5), (False, 2.4), (True, 0.5), (False, 1.3), (True, 0.5), (False, 3.0)]
    assert run_sequence(seq * 3 + [(True, 0.5)]).flash == "unknown"


def test_slow_fades_in_fog_are_not_flashes():
    cfg = Config(light_gone_after_seconds=60.0, miss_tolerance_seconds=60.0)
    tracker = LightTracker(cfg)
    t = 0.0
    for _ in range(6):
        for area in (100, 90, 80, 70, 60, 50, 40, 30, 20, 10):
            tracker.update([Detection(10.0, "red", 1.0, (0, 0, area, 1))], timestamp=t)
            t += 0.3
        for _ in range(30):
            tracker.update([], timestamp=t)
            t += 0.1
        for _ in range(30):
            tracker.update([Detection(10.0, "red", 1.0, (0, 0, 100, 1))], timestamp=t)
            t += 0.1
    assert tracker._lights[0].flash == "F"


def test_abrupt_loss_is_still_a_flash_edge():
    light = run_pattern(1.0, 4.0, cycles=5)
    assert light.flash == "Fl"
