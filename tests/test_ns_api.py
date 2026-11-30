"""Tests for the HA-independent trip analysis (run: python3 -m pytest tests)."""

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location(
    "ns_api",
    Path(__file__).parents[1] / "custom_components/ns_travel_alert/ns_api.py",
)
ns_api = importlib.util.module_from_spec(_spec)
sys.modules["ns_api"] = ns_api  # dataclasses need the module registered
_spec.loader.exec_module(ns_api)

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 30, 8, 50, tzinfo=TZ)


def _ts(h, m):
    return f"2026-11-30T{h:02d}:{m:02d}:00+0100"


def _trip(dep, arr, dep_actual=None, arr_actual=None, status="NORMAL", **extra):
    leg = {
        "name": "NS Intercity 1234",
        "product": {"displayName": "NS Intercity"},
        "cancelled": extra.pop("cancelled", False),
        "origin": {"plannedDateTime": _ts(*dep), "actualDateTime": _ts(*(dep_actual or dep)), "plannedTrack": "2"},
        "destination": {"plannedDateTime": _ts(*arr), "actualDateTime": _ts(*(arr_actual or arr))},
    }
    return {"status": status, "transfers": 0, "legs": [leg], **extra}


def test_parse_ns_datetime_without_colon():
    assert ns_api.parse_ns_datetime("2026-11-30T08:58:00+0100") == datetime(2026, 11, 30, 8, 58, tzinfo=TZ)


def test_all_ok():
    r = ns_api.analyse_trips({"trips": [_trip((8, 58), (9, 17)), _trip((9, 13), (9, 32))]}, NOW, 3, 2)
    assert r.status == "ok" and len(r.trips) == 2 and not r.has_issue


def test_delay_over_threshold():
    r = ns_api.analyse_trips({"trips": [_trip((8, 58), (9, 17), (9, 4), (9, 23))]}, NOW, 3, 2)
    assert r.status == "delayed" and r.max_delay == 6


def test_delay_below_threshold_is_ok():
    r = ns_api.analyse_trips({"trips": [_trip((8, 58), (9, 17), (9, 0), (9, 19))]}, NOW, 3, 2)
    assert r.status == "ok" and r.max_delay == 2


def test_worst_status_wins_and_departed_trains_skipped():
    trips = [
        _trip((8, 40), (8, 59), status="CANCELLED"),  # already left
        _trip((8, 58), (9, 17)),
        _trip((9, 13), (9, 32), cancelled=True),
    ]
    r = ns_api.analyse_trips({"trips": trips}, NOW, 3, 2)
    assert [t.departure_planned for t in r.trips] == [_ts(8, 58), _ts(9, 13)]
    assert r.status == "cancelled"


def test_disruption_message():
    t = _trip((8, 58), (9, 17), messages=[{"head": "Seinstoring Amsterdam Zuid", "type": "DISRUPTION"}])
    r = ns_api.analyse_trips({"trips": [t]}, NOW, 3, 2)
    assert r.status == "disrupted" and r.messages == ["Seinstoring Amsterdam Zuid"]


def test_no_trips_unknown():
    r = ns_api.analyse_trips({"trips": []}, NOW, 3, 2)
    assert r.status == "unknown" and r.error


def test_notification_text():
    r = ns_api.analyse_trips({"trips": [_trip((8, 58), (9, 17), (9, 4), (9, 23))]}, NOW, 3, 2)
    title, msg = ns_api.build_notification("ASDZ → UT", r, "Overleg", datetime(2026, 11, 30, 10, 0, tzinfo=TZ))
    assert title == "🚆 Vertraging: ASDZ → UT"
    assert msg.splitlines() == ["Afspraak: Overleg om 10:00", "08:58 → 09:17 (vertrek +6), spoor 2"]


def test_notification_text_english():
    r = ns_api.analyse_trips({"trips": [_trip((8, 58), (9, 17), (9, 4), (9, 23))]}, NOW, 3, 2)
    title, msg = ns_api.build_notification(
        "UT → ASDZ", r, "Meeting", datetime(2026, 11, 30, 15, 0, tzinfo=TZ), event_is_end=True, lang="en"
    )
    assert title == "🚆 Delay: UT → ASDZ"
    assert msg.splitlines() == ["Last appointment: Meeting ends at 15:00", "08:58 → 09:17 (departure +6), platform 2"]


def test_notification_language():
    assert ns_api.notification_language("nl") == "nl"
    assert ns_api.notification_language("nl-BE") == "nl"
    assert ns_api.notification_language("en") == "en"
    assert ns_api.notification_language("de") == "en"
    assert ns_api.notification_language(None) == "en"


def test_no_trips_translated():
    r = ns_api.analyse_trips({"trips": []}, NOW, 3, 2)
    assert ns_api.build_notification("A → B", r, None, None, lang="nl")[1] == "Geen reismogelijkheden gevonden"
    assert ns_api.build_notification("A → B", r, None, None, lang="en")[1] == "No trips found"
