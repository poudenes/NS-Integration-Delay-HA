"""Constants for the NS Travel Alert integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "ns_travel_alert"

# Config entry data
CONF_API_KEY: Final = "api_key"

# Route subentry data
SUBENTRY_TYPE_ROUTE: Final = "route"
CONF_FROM_STATION: Final = "from_station"
CONF_TO_STATION: Final = "to_station"
CONF_CALENDAR: Final = "calendar"
CONF_MINUTES_BEFORE: Final = "minutes_before"
CONF_NOTIFY_TARGETS: Final = "notify_targets"
CONF_DELAY_THRESHOLD: Final = "delay_threshold"
CONF_KEYWORD: Final = "keyword"
CONF_NOTIFY_WHEN_OK: Final = "notify_when_ok"
CONF_TRIPS_TO_CHECK: Final = "trips_to_check"
CONF_CHECK_MODE: Final = "check_mode"
CONF_KEEP_CHECKING: Final = "keep_checking"

DEFAULT_MINUTES_BEFORE: Final = 60
DEFAULT_DELAY_THRESHOLD: Final = 3
DEFAULT_TRIPS_TO_CHECK: Final = 3

# How often the calendars are scanned for upcoming appointments.
SCAN_INTERVAL_SECONDS: Final = 60

# Route status values (also used as sensor states)
from .ns_api import (  # noqa: E402
    STATUS_CANCELLED,
    STATUS_DELAYED,
    STATUS_DISRUPTED,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_UNKNOWN,
)

ALL_STATUSES: Final = [
    STATUS_OK,
    STATUS_DELAYED,
    STATUS_DISRUPTED,
    STATUS_CANCELLED,
    STATUS_UNKNOWN,
    STATUS_ERROR,
]

SERVICE_CHECK_ROUTE: Final = "check_route"
ATTR_SEND_NOTIFICATION: Final = "send_notification"

SIGNAL_ROUTE_UPDATED: Final = f"{DOMAIN}_route_updated"
