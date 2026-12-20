"""CSV cells that Excel would evaluate as a formula (=, +, -, @, tab, CR at the start)
get a leading apostrophe.  The JSON next to each CSV keeps the original value."""
from __future__ import annotations

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(FORMULA_START) else s


def row(values) -> list[str]:
    return [cell(v) for v in values]
