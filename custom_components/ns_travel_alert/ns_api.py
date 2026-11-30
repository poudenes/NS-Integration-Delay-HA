"""NS Reisinformatie API client and trip analysis.

This module deliberately has no Home Assistant imports so the analysis logic
can be tested on its own.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

API_BASE = "https://gateway.apiportal.ns.nl/reisinformatie-api/api"
TRIPS_URL = f"{API_BASE}/v3/trips"
REQUEST_TIMEOUT = 20

STATUS_OK = "ok"
STATUS_DELAYED = "delayed"
STATUS_DISRUPTED = "disrupted"
STATUS_CANCELLED = "cancelled"
STATUS_UNKNOWN = "unknown"
STATUS_ERROR = "error"

# Higher = worse. Used to pick the overall route status.
STATUS_SEVERITY = {
    STATUS_OK: 0,
    STATUS_UNKNOWN: 1,
    STATUS_DELAYED: 2,
    STATUS_DISRUPTED: 3,
    STATUS_CANCELLED: 4,
    STATUS_ERROR: 5,
}

# NS trip "status" values that mean something is wrong on the route.
_DISRUPTED_TRIP_STATUSES = {
    "DISRUPTION",
    "ALTERNATIVE_TRANSPORT",
    "CHANGE_NOT_POSSIBLE",
    "MAINTENANCE",
    "UNCERTAIN",
    "REPLACEMENT",
}
_CANCELLED_TRIP_STATUSES = {"CANCELLED"}
_DISRUPTION_MESSAGE_TYPES = {"DISRUPTION", "MAINTENANCE", "CALAMITY"}


class NSApiError(Exception):
    """Generic NS API error."""


class NSAuthError(NSApiError):
    """The API key was rejected."""


class NSInvalidStationError(NSApiError):
    """The station code was not accepted."""


@dataclass
class TripInfo:
    """Summary of one trip (possibly with transfers)."""

    departure_planned: str | None
    departure_actual: str | None
    arrival_planned: str | None
    arrival_actual: str | None
    departure_delay: int
    arrival_delay: int
    departure_track: str | None
    train: str | None
    transfers: int
    status: str
    ns_status: str | None
    cancelled: bool
    messages: list[str] = field(default_factory=list)


@dataclass
class RouteResult:
    """Outcome of a route check."""

    status: str
    trips: list[TripInfo] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    checked_at: str | None = None
    error: str | None = None

    @property
    def max_delay(self) -> int:
        """Largest delay (minutes) of all checked trips."""
        return max(
            (max(t.departure_delay, t.arrival_delay) for t in self.trips), default=0
        )

    @property
    def has_issue(self) -> bool:
        """Whether this result is worth warning about."""
        return self.status in (STATUS_DELAYED, STATUS_DISRUPTED, STATUS_CANCELLED)

    def as_dict(self) -> dict[str, Any]:
        """Serialisable representation (for sensor attributes)."""
        data = asdict(self)
        data["max_delay"] = self.max_delay
        return data


def parse_ns_datetime(value: str | None) -> datetime | None:
    """Parse NS timestamps like ``2026-11-30T15:52:00+0100``."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        pass
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        _LOGGER.debug("Could not parse NS datetime %s", value)
        return None


def _delay_minutes(planned: str | None, actual: str | None) -> int:
    p, a = parse_ns_datetime(planned), parse_ns_datetime(actual)
    if p is None or a is None:
        return 0
    return max(0, round((a - p).total_seconds() / 60))


def _message_text(msg: dict[str, Any]) -> str | None:
    for key in ("head", "text", "lead"):
        if text := msg.get(key):
            return str(text).strip()
    return None


def _add_unique(target: list[str], text: str | None) -> None:
    if text and text not in target:
        target.append(text)


def analyse_trip(trip: dict[str, Any], delay_threshold: int) -> TripInfo:
    """Classify a single NS trip."""
    legs: list[dict[str, Any]] = trip.get("legs") or []
    first = legs[0] if legs else {}
    last = legs[-1] if legs else {}
    origin = first.get("origin") or {}
    destination = last.get("destination") or {}

    ns_status = trip.get("status")
    cancelled = ns_status in _CANCELLED_TRIP_STATUSES or any(
        leg.get("cancelled") for leg in legs
    )

    messages: list[str] = []
    disruption = ns_status in _DISRUPTED_TRIP_STATUSES
    for msg in trip.get("messages") or []:
        _add_unique(messages, _message_text(msg))
        if str(msg.get("type", "")).upper() in _DISRUPTION_MESSAGE_TYPES:
            disruption = True
    if primary := trip.get("primaryMessage"):
        inner = primary.get("message") or {}
        _add_unique(messages, primary.get("title") or _message_text(inner))
    for leg in legs:
        for msg in leg.get("messages") or []:
            _add_unique(messages, _message_text(msg))
        if leg.get("partCancellation") or leg.get("alternativeTransport"):
            disruption = True
        if leg.get("cancelled") and not cancelled:
            cancelled = True

    dep_delay = _delay_minutes(origin.get("plannedDateTime"), origin.get("actualDateTime"))
    arr_delay = _delay_minutes(
        destination.get("plannedDateTime"), destination.get("actualDateTime")
    )

    if cancelled:
        status = STATUS_CANCELLED
    elif disruption:
        status = STATUS_DISRUPTED
    elif max(dep_delay, arr_delay) >= delay_threshold:
        status = STATUS_DELAYED
    else:
        status = STATUS_OK

    product = first.get("product") or {}
    train = product.get("displayName") or first.get("name")

    return TripInfo(
        departure_planned=origin.get("plannedDateTime"),
        departure_actual=origin.get("actualDateTime"),
        arrival_planned=destination.get("plannedDateTime"),
        arrival_actual=destination.get("actualDateTime"),
        departure_delay=dep_delay,
        arrival_delay=arr_delay,
        departure_track=origin.get("actualTrack") or origin.get("plannedTrack"),
        train=train,
        transfers=int(trip.get("transfers") or max(0, len(legs) - 1)),
        status=status,
        ns_status=ns_status,
        cancelled=cancelled,
        messages=messages,
    )


def analyse_trips(
    payload: dict[str, Any],
    now: datetime,
    delay_threshold: int,
    trips_to_check: int,
) -> RouteResult:
    """Turn an NS ``/v3/trips`` response into a :class:`RouteResult`."""
    trips: list[TripInfo] = []
    for raw in payload.get("trips") or []:
        info = analyse_trip(raw, delay_threshold)
        dep = parse_ns_datetime(info.departure_actual or info.departure_planned)
        # Skip trains that have already left.
        if dep is not None and dep < now:
            continue
        trips.append(info)
        if len(trips) >= trips_to_check:
            break

    if not trips:
        return RouteResult(
            status=STATUS_UNKNOWN,
            checked_at=now.isoformat(),
            error=NO_TRIPS_ERROR,
        )

    status = max((t.status for t in trips), key=STATUS_SEVERITY.__getitem__)
    messages: list[str] = []
    for trip in trips:
        for msg in trip.messages:
            _add_unique(messages, msg)
    return RouteResult(
        status=status, trips=trips, messages=messages, checked_at=now.isoformat()
    )


def _hhmm(value: str | None) -> str:
    parsed = parse_ns_datetime(value)
    return parsed.strftime("%H:%M") if parsed else "?"


NO_TRIPS_ERROR = "No trips found"

TEXTS: dict[str, dict[str, str]] = {
    "nl": {
        STATUS_OK: "Geen problemen",
        STATUS_DELAYED: "Vertraging",
        STATUS_DISRUPTED: "Verstoring",
        STATUS_CANCELLED: "Rit vervalt",
        STATUS_UNKNOWN: "Onbekend",
        STATUS_ERROR: "Fout",
        "cancelled": "vervalt",
        "departure": "vertrek",
        "arrival": "aankomst",
        "track": "spoor",
        "transfers": "{n}x overstap",
        "appointment": "Afspraak",
        "last_appointment": "Laatste afspraak",
        "at": "om",
        "ends_at": "eindigt om",
        "no_trips": "Geen reismogelijkheden gevonden",
    },
    "en": {
        STATUS_OK: "No problems",
        STATUS_DELAYED: "Delay",
        STATUS_DISRUPTED: "Disruption",
        STATUS_CANCELLED: "Train cancelled",
        STATUS_UNKNOWN: "Unknown",
        STATUS_ERROR: "Error",
        "cancelled": "cancelled",
        "departure": "departure",
        "arrival": "arrival",
        "track": "platform",
        "transfers": "{n} transfer(s)",
        "appointment": "Appointment",
        "last_appointment": "Last appointment",
        "at": "at",
        "ends_at": "ends at",
        "no_trips": "No trips found",
    },
}


def notification_language(ha_language: str | None) -> str:
    """Dutch when Home Assistant is set to Dutch, English otherwise."""
    return "nl" if (ha_language or "").lower().startswith("nl") else "en"


def _t(lang: str, key: str) -> str:
    return TEXTS.get(lang, TEXTS["en"]).get(key, key)


def status_label(status: str, lang: str = "nl") -> str:
    """Label for a status in the given language."""
    return _t(lang, status)


def format_trip_line(trip: TripInfo, lang: str = "nl") -> str:
    """One line per trip, e.g. ``09:12 → 09:40 (vertrek +5), spoor 4``."""
    line = f"{_hhmm(trip.departure_planned)} → {_hhmm(trip.arrival_planned)}"
    if trip.cancelled:
        line += f" ❌ {_t(lang, 'cancelled')}"
    else:
        if trip.departure_delay:
            line += f" ({_t(lang, 'departure')} +{trip.departure_delay})"
        if trip.arrival_delay and trip.arrival_delay != trip.departure_delay:
            line += f" ({_t(lang, 'arrival')} +{trip.arrival_delay})"
        if trip.departure_track:
            line += f", {_t(lang, 'track')} {trip.departure_track}"
        if trip.transfers:
            line += ", " + _t(lang, "transfers").format(n=trip.transfers)
    if trip.status == STATUS_DISRUPTED:
        line += " ⚠️"
    return line


def build_notification(
    route_name: str,
    result: RouteResult,
    event_summary: str | None,
    event_start: datetime | None,
    event_is_end: bool = False,
    lang: str = "nl",
) -> tuple[str, str]:
    """Build (title, message) for a push notification."""
    icon = "✅" if result.status == STATUS_OK else "🚆"
    title = f"{icon} {status_label(result.status, lang)}: {route_name}"
    lines: list[str] = []
    if event_summary:
        word = _t(lang, "ends_at" if event_is_end else "at")
        when = f" {word} {event_start.strftime('%H:%M')}" if event_start else ""
        label = _t(lang, "last_appointment" if event_is_end else "appointment")
        lines.append(f"{label}: {event_summary}{when}")
    if result.error:
        lines.append(_t(lang, "no_trips") if result.error == NO_TRIPS_ERROR else result.error)
    lines.extend(format_trip_line(t, lang) for t in result.trips)
    lines.extend(result.messages[:3])
    return title, "\n".join(lines)


class NSApiClient:
    """Minimal async client for the NS Reisinformatie API."""

    def __init__(self, session: Any, api_key: str) -> None:
        self._session = session
        self._api_key = api_key

    async def get_trips(
        self, from_station: str, to_station: str, when: datetime, lang: str = "nl"
    ) -> dict[str, Any]:
        """Fetch trip advice departing from ``when``."""
        params = {
            "fromStation": from_station,
            "toStation": to_station,
            "dateTime": when.isoformat(timespec="seconds"),
            "searchForArrival": "false",
            "lang": lang,
        }
        headers = {"Ocp-Apim-Subscription-Key": self._api_key}
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                resp = await self._session.get(
                    TRIPS_URL, params=params, headers=headers
                )
                if resp.status in (401, 403):
                    raise NSAuthError("API key rejected by NS")
                if resp.status in (400, 404, 422):
                    body = await resp.text()
                    raise NSInvalidStationError(
                        f"NS rejected route {from_station}-{to_station}: {body[:200]}"
                    )
                if resp.status >= 400:
                    raise NSApiError(f"NS API returned HTTP {resp.status}")
                return await resp.json()
        except NSApiError:
            raise
        except (TimeoutError, OSError) as err:
            raise NSApiError(f"Could not reach NS API: {err}") from err
        except Exception as err:  # aiohttp.ClientError and JSON errors
            raise NSApiError(f"NS API request failed: {err}") from err
