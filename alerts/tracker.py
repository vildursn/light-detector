import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from alerts.flash import Transition, classify_flash
from analysis.base import Detection

_MAX_TRANSITIONS = 80
_AREA_WINDOW = 2.0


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
    flash_group: int = 1
    areas: List[Tuple[float, float]] = field(default_factory=list)  # (time, blob area) over the last _AREA_WINDOW
    faded: bool = False
    clustered: bool = False  # part of a dense group of tracks; rel_* span its offset from the group centre
    rel_min: float = math.inf
    rel_max: float = -math.inf


class LightTracker:
    def __init__(self, config):
        self._config = config
        self._lights: List[TrackedLight] = []
        self._next_id = 1
        self._dormant: List[TrackedLight] = []
        self.gone: List[TrackedLight] = []
        self.revived: List[TrackedLight] = []

    def update(self, detections: List[Detection], timestamp: Optional[float] = None) -> List[TrackedLight]:
        """Update tracker with detections from one frame. Returns newly confirmed lights."""
        now = time.time() if timestamp is None else timestamp

        matched: List[TrackedLight] = []
        assignment = self._assign(detections, self._lights)
        self._revive(detections, assignment)
        for i, det in enumerate(detections):
            match = assignment.get(i)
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
            match.faded = False
            match.areas = [(t, a) for t, a in match.areas if now - t <= _AREA_WINDOW]
            match.areas.append((now, det.bbox[2] * det.bbox[3]))
            if det.color != "unknown":
                match.votes[det.color] = match.votes.get(det.color, 0) + 1
                match.color = max(match.votes, key=lambda c: match.votes[c])

        for light in self._lights:
            lit = light in matched
            if not lit and light.transitions[-1][1] and not light.faded:
                light.faded = self._fading(light)
            if not light.faded and light.transitions[-1][1] != lit:
                light.transitions.append((now, lit))
                del light.transitions[:-_MAX_TRANSITIONS]
            light.flash, light.flash_period, light.flash_group = classify_flash(light.transitions, now, self._config)

        self.gone = [light for light in self._lights if now - light.last_seen >= self._config.light_gone_after_seconds]
        self._lights = [light for light in self._lights if light not in self.gone]
        self._dormant = [
            light for light in self._dormant + self.gone if now - light.last_seen < self._config.light_revive_seconds
        ]

        self._update_clusters()

        confirmed = []
        for light in self._lights:
            if self._suppressed(light):
                continue
            age = now - light.first_seen
            if not light.alert_sent and age >= self._config.confirm_after_seconds:
                light.alert_sent = True
                light.last_alert = now
                confirmed.append(light)
            elif light.alert_sent and now - light.last_alert >= self._config.alert_cooldown_seconds:
                light.last_alert = now
                confirmed.append(light)

        return confirmed

    def _fading(self, light: TrackedLight) -> bool:
        """True if the blob shrank gradually before vanishing: a fade into fog, not a flash going dark."""
        peak = max((a for _, a in light.areas), default=0.0)
        ramp_start = max((t for t, a in light.areas if a >= 0.8 * peak), default=light.last_seen)
        return light.last_seen - ramp_start >= self._config.flash_fade_seconds

    def _update_clusters(self) -> None:
        cfg = self._config
        for light in self._lights:
            light.clustered = False
        if cfg.cluster_suppression:
            self._mark_clusters()
        for light in self._lights:
            if not light.clustered:
                light.rel_min, light.rel_max = math.inf, -math.inf

    def _mark_clusters(self) -> None:
        cfg = self._config
        group: List[TrackedLight] = []
        for light in sorted(self._lights, key=lambda x: x.bearing) + [None]:
            if group and (light is None or light.bearing - group[-1].bearing > cfg.cluster_max_gap):
                if len(group) >= cfg.cluster_min_lights:
                    centre = sum(m.bearing for m in group) / len(group)
                    for m in group:
                        m.clustered = True
                        m.rel_min = min(m.rel_min, m.bearing - centre)
                        m.rel_max = max(m.rel_max, m.bearing - centre)
                group = []
            if light is not None:
                group.append(light)

    def _suppressed(self, light: TrackedLight) -> bool:
        return light.clustered and light.rel_max - light.rel_min <= self._config.cluster_static_tolerance

    def _revive(self, detections: List[Detection], assignment: Dict[int, TrackedLight]) -> None:
        """Unmatched detections re-adopt a recently gone light, so its history and confirmed state survive long gaps."""
        self.revived = []
        rest = [i for i in range(len(detections)) if i not in assignment]
        if not rest or not self._dormant:
            return
        for k, light in self._assign([detections[i] for i in rest], self._dormant).items():
            assignment[rest[k]] = light
            self._dormant.remove(light)
            self._lights.append(light)
            self.revived.append(light)

    def _assign(self, detections: List[Detection], lights: List[TrackedLight]) -> Dict[int, TrackedLight]:
        """Greedy one-to-one matching. A colour clash only matches within track_min_separation (classifier noise)."""
        tol, min_sep = self._config.track_bearing_tolerance, self._config.track_min_separation
        pairs = []
        for i, det in enumerate(detections):
            for light in lights:
                dist = abs(light.bearing - det.bearing)
                if dist > tol:
                    continue
                same = det.color in ("unknown", light.color)
                if same or dist <= min_sep:
                    pairs.append((not same, dist, i, light))
        assignment: Dict[int, TrackedLight] = {}
        used = set()
        for _, _, i, light in sorted(pairs, key=lambda p: p[:3]):
            if i not in assignment and id(light) not in used:
                assignment[i] = light
                used.add(id(light))
        return assignment
