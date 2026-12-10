import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from alerts.flash import Transition, classify_flash
from analysis.base import Detection

_MAX_TRANSITIONS = 40


@dataclass(eq=False)
class TrackedLight:
    id: int
    color: str
    bearing: float
    first_seen: float
    last_seen: float
    alert_sent: bool = False
    last_alert: float = 0.0
    votes: Dict[str, int] = field(default_factory=dict)
    transitions: List[Transition] = field(default_factory=list)
    flash: str = "unknown"
    flash_period: Optional[float] = None


class LightTracker:
    def __init__(self, config):
        self._config = config
        self._lights: List[TrackedLight] = []
        self._next_id = 1
        self.gone: List[TrackedLight] = []

    def update(self, detections: List[Detection], timestamp: Optional[float] = None) -> List[TrackedLight]:
        """Update tracker with detections from one frame. Returns newly confirmed lights."""
        now = time.time() if timestamp is None else timestamp

        matched: List[TrackedLight] = []
        for det in detections:
            match = self._find_match(det, matched)
            if match is None:
                if det.color == "unknown":
                    continue
                match = TrackedLight(
                    id=self._next_id, color=det.color, bearing=det.bearing, first_seen=now, last_seen=now,
                )
                self._next_id += 1
                match.transitions.append((now, True))
                self._lights.append(match)
            elif now - match.last_seen > self._config.miss_tolerance_seconds and not match.alert_sent:
                match.first_seen = now
            matched.append(match)
            match.last_seen = now
            match.bearing = det.bearing
            if det.color != "unknown":
                match.votes[det.color] = match.votes.get(det.color, 0) + 1
                match.color = max(match.votes, key=lambda c: match.votes[c])

        for light in self._lights:
            lit = light in matched
            if light.transitions[-1][1] != lit:
                light.transitions.append((now, lit))
                del light.transitions[:-_MAX_TRANSITIONS]
            light.flash, light.flash_period = classify_flash(light.transitions, now, self._config)

        self.gone = [light for light in self._lights if now - light.last_seen >= self._config.light_gone_after_seconds]
        self._lights = [light for light in self._lights if light not in self.gone]

        confirmed = []
        for light in self._lights:
            age = now - light.first_seen
            if not light.alert_sent and age >= self._config.confirm_after_seconds:
                light.alert_sent = True
                light.last_alert = now
                confirmed.append(light)
            elif light.alert_sent and now - light.last_alert >= self._config.alert_cooldown_seconds:
                light.last_alert = now
                confirmed.append(light)

        return confirmed

    def _find_match(self, detection: Detection, taken: List[TrackedLight]) -> Optional[TrackedLight]:
        tol = self._config.track_bearing_tolerance
        candidates = [
            light for light in self._lights
            if light not in taken and abs(light.bearing - detection.bearing) <= tol
        ]
        return min(candidates, key=lambda light: abs(light.bearing - detection.bearing), default=None)
