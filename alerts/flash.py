from statistics import mean, pstdev
from typing import List, Optional, Tuple

Transition = Tuple[float, bool]  # (timestamp, lit) recorded whenever a track's lit state changes


def _intervals(transitions: List[Transition], min_gap: float) -> List[Tuple[bool, float]]:
    """Closed (lit, duration) intervals; dark gaps shorter than min_gap are treated as dropouts and merged."""
    out: List[Tuple[bool, float]] = []
    for (t0, lit), (t1, _) in zip(transitions, transitions[1:], strict=False):
        d = t1 - t0
        if not lit and d < min_gap and out and out[-1][0]:
            out[-1] = (True, out[-1][1] + d)
        elif out and out[-1][0] == lit:
            out[-1] = (lit, out[-1][1] + d)
        else:
            out.append((lit, d))
    return out


def classify_flash(transitions: List[Transition], now: float, config) -> Tuple[str, Optional[float]]:
    """Return (character, period_s). Character is Fl, Iso, Oc, F (fixed) or unknown."""
    if not transitions:
        return "unknown", None
    ivs = _intervals(transitions + [(now, transitions[-1][1])], config.flash_min_gap_seconds)
    if len(ivs) == 1 and ivs[0][0]:
        return ("F", None) if ivs[0][1] >= config.flash_fixed_after_seconds else ("unknown", None)
    # drop the first interval (start time unknown) and the open last one
    closed = ivs[1:-1]
    lit = [d for s, d in closed if s]
    dark = [d for s, d in closed if not s]
    cycles = min(len(lit), len(dark))
    if cycles < config.flash_min_cycles:
        return "unknown", None
    lit, dark = lit[-cycles:], dark[-cycles:]
    periods = [a + b for a, b in zip(lit, dark, strict=True)]
    period = mean(periods)
    if pstdev(periods) / period > config.flash_max_period_cv:
        return "unknown", None
    ratio = mean(lit) / mean(dark)
    if abs(ratio - 1.0) <= config.flash_iso_tolerance:
        return "Iso", period
    return ("Fl" if ratio < 1.0 else "Oc"), period
