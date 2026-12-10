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


def classify_flash(transitions: List[Transition], now: float, config) -> Tuple[str, Optional[float], int]:
    """Return (character, period_s, flashes_per_group). Character is Fl, Iso, Oc, F (fixed) or unknown."""
    if not transitions:
        return "unknown", None, 1
    ivs = _intervals(transitions + [(now, transitions[-1][1])], config.flash_min_gap_seconds)
    if len(ivs) == 1 and ivs[0][0]:
        return ("F", None, 1) if ivs[0][1] >= config.flash_fixed_after_seconds else ("unknown", None, 1)
    # drop the first interval (start time unknown) and the open last one
    closed = ivs[1:-1]
    lit = [d for s, d in closed if s]
    dark = [d for s, d in closed if not s]
    cycles = min(len(lit), len(dark))
    if cycles < config.flash_min_cycles:
        return "unknown", None, 1
    lit, dark = lit[-cycles:], dark[-cycles:]
    periods = [a + b for a, b in zip(lit, dark, strict=True)]
    period = mean(periods)
    if pstdev(periods) / period > config.flash_max_period_cv:
        group = _group_flash(closed, config)
        return ("Fl", group[0], group[1]) if group else ("unknown", None, 1)
    ratio = mean(lit) / mean(dark)
    if abs(ratio - 1.0) <= config.flash_iso_tolerance:
        return "Iso", period, 1
    return ("Fl" if ratio < 1.0 else "Oc"), period, 1


def _group_flash(closed: List[Tuple[bool, float]], config) -> Optional[Tuple[float, int]]:
    """Fl(n): n flashes separated by short dark gaps, groups separated by a much longer gap."""
    while closed and not closed[0][0]:
        closed = closed[1:]
    lit = [d for s, d in closed if s]
    dark = [d for s, d in closed if not s]
    pairs = min(len(lit), len(dark))
    if pairs < 3:
        return None
    ordered = sorted(dark[:pairs])
    ratio, cut = max((b / a, i) for i, (a, b) in enumerate(zip(ordered, ordered[1:], strict=False)))
    if ratio < config.flash_group_gap_ratio:
        return None
    threshold = (ordered[cut] + ordered[cut + 1]) / 2
    breaks = [i for i in range(pairs) if dark[i] > threshold]
    if len(breaks) < config.flash_min_cycles + 1:
        return None
    sizes = {b - a for a, b in zip(breaks, breaks[1:], strict=False)}
    periods = [sum(lit[a + 1:b + 1]) + sum(dark[a + 1:b + 1]) for a, b in zip(breaks, breaks[1:], strict=False)]
    period = mean(periods)
    if len(sizes) != 1 or pstdev(periods) / period > config.flash_max_period_cv:
        return None
    (size,) = sizes
    return (period, size) if size >= 2 else None
