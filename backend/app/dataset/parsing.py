"""Pure helpers that derive extra columns from raw dataset values.

Derived values never replace the original ones: the raw `name` and
`open_hours` are stored unchanged next to what we derive from them.
"""

from __future__ import annotations

import re
from datetime import time

_PAREN = re.compile(r"\s*\(([^()]*)\)\s*$")


def split_dish_name(name: str) -> tuple[str, str | None]:
    """'Fish Fry (Coastal) (Combo)' -> ('Fish Fry', 'Coastal, Combo').

    Only trailing parenthesised groups are treated as variants.
    """
    variants: list[str] = []
    base = name.strip()
    while True:
        m = _PAREN.search(base)
        if not m or m.start() == 0:
            break
        variants.insert(0, m.group(1).strip())
        base = base[: m.start()].rstrip()
    return base, (", ".join(variants) if variants else None)


def parse_open_hours(value: str) -> tuple[time, time, bool]:
    """'18:00-02:00' -> (18:00, 02:00, overnight=True)."""
    start_s, end_s = value.split("-")
    start = _parse_hhmm(start_s)
    end = _parse_hhmm(end_s)
    return start, end, end <= start


def _parse_hhmm(s: str) -> time:
    hh, mm = s.strip().split(":")
    return time(int(hh) % 24, int(mm))


def is_within_hours(now: time, opens_at: time, closes_at: time) -> bool:
    """True if `now` falls inside the window, handling windows past midnight."""
    if opens_at == closes_at:
        return True
    if opens_at < closes_at:
        return opens_at <= now < closes_at
    return now >= opens_at or now < closes_at
