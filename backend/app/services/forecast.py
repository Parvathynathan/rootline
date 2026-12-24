"""Estimates when a reading will cross its limit, by following the change that is under way.

Plain arithmetic with no model, so the same readings always give the same answer. It is built to stay
quiet when unsure: the change must be steady, have covered a real part of the distance to the limit, and
not be settling short of it. It is never projected further ahead than REACH times the readings behind it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

REACH = 6
BUCKETS = 64      # averages kept per trend window
SETTLED = 3       # averages dropped to ask the same question a moment earlier
MIN_BUCKETS = 8   # fewer than this is not a trend


@dataclass
class Projection:
    eta_s: float      # seconds from the newest reading until the limit
    slope: float      # change per second
    level: float      # fitted value at the newest reading
    basis_s: float    # length of trend it rests on
    fit: float        # 0 to 1, how closely the readings follow the line


def _line(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Least squares: slope, value at the last point, r squared."""
    n = len(pts)
    mt, mv = sum(t for t, _ in pts) / n, sum(v for _, v in pts) / n
    stt = sum((t - mt) ** 2 for t, _ in pts)
    stv = sum((t - mt) * (v - mv) for t, v in pts)
    svv = sum((v - mv) ** 2 for _, v in pts)
    if stt == 0 or svv == 0:
        return 0.0, mv, 0.0
    slope = stv / stt
    return slope, mv + slope * (pts[-1][0] - mt), stv * stv / (stt * svv)


def project(points: list[tuple[float, float]], limit: float, op: str, window_s: float, horizon_s: float,
            min_change: float = 0, holding: bool = False) -> Projection | None:
    """points: (seconds, average), oldest first. `holding` keeps an existing warning on weaker evidence, so it does not flicker."""
    found = _project(points, limit, op, window_s, horizon_s, min_change, holding)
    # A new warning must also have been true a moment ago, so one lucky line through the noise is not enough.
    if found and not holding and _project(points[:-SETTLED], limit, op, window_s, horizon_s, min_change, True) is None:
        return None
    return found


def _project(points, limit, op, window_s, horizon_s, min_change, holding) -> Projection | None:
    if len(points) < MIN_BUCKETS:
        return None
    sign = 1 if op == ">" else -1
    # Work upwards towards the limit whichever side it is on.
    pts = [(t, v * sign) for t, v in points]
    top, end = limit * sign, pts[-1][0]
    need_fit, need_share, need_rest = (0.5, 0.1, 1.0) if holding else (0.9, 0.2, 1.4)

    # Where the change began: the last time the reading was still within a tenth of its lowest point.
    # The calm before that says nothing about how fast it is going now.
    low = min(v for _, v in pts)
    base = low + 0.1 * (sum(v for _, v in pts[-3:]) / 3 - low)
    onset = max((i for i, (_, v) in enumerate(pts) if v <= base), default=0)
    pts = pts[onset:]
    basis = end - pts[0][0]
    if len(pts) < MIN_BUCKETS or basis < window_s / 7:
        return None
    slope, level, fit = _line(pts)
    if slope <= 0 or fit < need_fit or level - pts[0][1] < max((top - pts[0][1]) * need_share, min_change):
        return None

    half = len(pts) // 2
    early, late = _line(pts[:half])[0], _line(pts[half:])[0]
    if late <= 0:
        return None
    if early > late:
        # Slowing down. A reading that settles after a load change loses speed at a constant rate; carrying
        # that on gives the distance it still has in it. If that falls short of the limit, all is well.
        fade = math.log(early / late) / (basis / 2)
        if late * math.exp(-fade * basis / 4) / fade < (top - level) * need_rest:
            return None
    speed = slope if 0.7 < late / slope < 1.3 else late
    eta = max(0.0, (top - level) / speed)
    if eta > min(horizon_s, REACH * basis) * (1.5 if holding else 1):
        return None
    return Projection(eta, speed * sign, level * sign, basis, fit)


def about(seconds: float) -> str:
    m = seconds / 60
    if m < 1.5:
        return "about a minute"
    if m < 10:
        return f"about {m:.0f} min"
    if m < 60:
        return f"about {5 * round(m / 5)} min"
    h = m / 60
    return f"about {round(h * 2) / 2:g} h" if h < 24 else f"about {h / 24:.0f} days"
