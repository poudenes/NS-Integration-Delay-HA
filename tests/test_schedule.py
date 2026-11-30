"""Tests for choosing check moments (run: python3 -m pytest tests)."""

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location(
    "schedule",
    Path(__file__).parents[1] / "custom_components/ns_travel_alert/schedule.py",
)
schedule = importlib.util.module_from_spec(_spec)
sys.modules["schedule"] = schedule
_spec.loader.exec_module(schedule)

TZ = timezone(timedelta(hours=1))


def _at(day, h, m=0):
    return datetime(2026, 12, day, h, m, tzinfo=TZ)


ITEMS = [
    # Out of order on purpose.
    schedule.CalendarItem("Lunchoverleg", _at(1, 14), _at(1, 15)),
    schedule.CalendarItem("Workshop", _at(1, 10), _at(1, 13)),
    schedule.CalendarItem("Klant", _at(2, 9), _at(2, 17)),
    schedule.CalendarItem("Borrel", _at(2, 11), _at(2, 12)),
]


def test_every_appointment():
    moments = schedule.check_moments(ITEMS, "every", 60)
    assert [(m.summary, m.trigger_at.hour) for m in moments] == [
        ("Workshop", 9),
        ("Lunchoverleg", 13),
        ("Klant", 8),
        ("Borrel", 10),
    ]


def test_first_of_day_uses_start():
    moments = schedule.check_moments(ITEMS, "first", 60)
    assert [(m.summary, m.anchor, m.trigger_at) for m in moments] == [
        ("Workshop", _at(1, 10), _at(1, 9)),
        ("Klant", _at(2, 9), _at(2, 8)),
    ]
    assert not moments[0].is_end


def test_last_of_day_uses_latest_end():
    moments = schedule.check_moments(ITEMS, "last", 30)
    # Day 2: "Klant" ends at 17:00, later than "Borrel" which starts later.
    assert [(m.summary, m.anchor, m.trigger_at) for m in moments] == [
        ("Lunchoverleg", _at(1, 15), _at(1, 14, 30)),
        ("Klant", _at(2, 17), _at(2, 16, 30)),
    ]
    assert moments[0].is_end


def test_keys_differ_per_mode():
    a = schedule.check_moments(ITEMS[:1], "every", 60)[0].key
    b = schedule.check_moments(ITEMS[:1], "first", 60)[0].key
    assert a != b


def test_empty():
    assert schedule.check_moments([], "last", 60) == []
