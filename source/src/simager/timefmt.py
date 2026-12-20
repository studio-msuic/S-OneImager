"""Elapsed / remaining times and finish clock for the screens: past 24 hours, negative or absurd values included."""
from __future__ import annotations

import math
import time


def fmt_hms(sec) -> str:
    try:
        sec = float(sec)
    except (TypeError, ValueError):
        return "-"
    if math.isnan(sec) or math.isinf(sec):
        return "-"
    sec = max(0, int(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def fmt_finish(sec, now: float | None = None) -> str:
    """Local clock time ``sec`` seconds from now; the date is added when it is not today."""
    now = time.time() if now is None else now
    try:
        sec = float(sec)
        if math.isnan(sec) or math.isinf(sec):
            return "-"
        t = time.localtime(now + max(0.0, sec))
        today = time.localtime(now)
    except (TypeError, ValueError, OverflowError, OSError):
        return "-"
    if (t.tm_year, t.tm_yday) == (today.tm_year, today.tm_yday):
        return time.strftime("%H:%M:%S", t)
    return time.strftime("%Y-%m-%d %H:%M:%S", t)
