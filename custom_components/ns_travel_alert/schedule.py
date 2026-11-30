"""Pick the moments at which a route must be checked.

No Home Assistant imports, so it can be tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

MODE_EVERY = "every"  # X minutes before the start of every appointment
MODE_FIRST = "first"  # X minutes before the start of the first appointment of the day
MODE_LAST = "last"  # X minutes before the end of the last appointment of the day
CHECK_MODES = [MODE_EVERY, MODE_FIRST, MODE_LAST]


@dataclass(frozen=True)
class CalendarItem:
    """A timed calendar appointment (local time)."""

    summary: str
    start: datetime
    end: datetime


@dataclass(frozen=True)
class CheckMoment:
    """When to check, and for which appointment."""

    key: str
    summary: str
    anchor: datetime  # start (every/first) or end (last) of the appointment
    trigger_at: datetime
    mode: str

    @property
    def is_end(self) -> bool:
        """True when the anchor is the end of an appointment."""
        return self.mode == MODE_LAST


def _day(item: CalendarItem) -> date:
    return item.start.date()


def check_moments(
    items: list[CalendarItem], mode: str, minutes_before: int
) -> list[CheckMoment]:
    """Return the check moments, sorted by anchor time."""
    before = timedelta(minutes=minutes_before)
    chosen: list[tuple[CalendarItem, datetime]] = []

    if mode == MODE_EVERY:
        chosen = [(item, item.start) for item in items]
    else:
        per_day: dict[date, list[CalendarItem]] = {}
        for item in items:
            per_day.setdefault(_day(item), []).append(item)
        for day_items in per_day.values():
            if mode == MODE_FIRST:
                item = min(day_items, key=lambda i: (i.start, i.end))
                chosen.append((item, item.start))
            else:  # MODE_LAST
                item = max(day_items, key=lambda i: (i.end, i.start))
                chosen.append((item, item.end))

    moments = [
        CheckMoment(
            key=f"{mode}|{item.summary}|{anchor.isoformat()}",
            summary=item.summary,
            anchor=anchor,
            trigger_at=anchor - before,
            mode=mode,
        )
        for item, anchor in chosen
    ]
    moments.sort(key=lambda m: m.anchor)
    return moments
