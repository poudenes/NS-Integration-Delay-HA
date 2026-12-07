"""Watches calendars and checks NS routes before appointments."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CONF_API_KEY,
    CONF_CALENDAR,
    CONF_CHECK_MODE,
    CONF_DELAY_THRESHOLD,
    CONF_FROM_STATION,
    CONF_KEYWORD,
    CONF_MINUTES_BEFORE,
    CONF_NOTIFY_TARGETS,
    CONF_KEEP_CHECKING,
    CONF_NOTIFY_WHEN_OK,
    CONF_TO_STATION,
    CONF_TRIPS_TO_CHECK,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_MINUTES_BEFORE,
    DEFAULT_TRIPS_TO_CHECK,
    DOMAIN,
    SCAN_INTERVAL_SECONDS,
    SIGNAL_ROUTE_UPDATED,
    STATUS_CANCELLED,
    STATUS_DELAYED,
    STATUS_DISRUPTED,
    STATUS_ERROR,
    SUBENTRY_TYPE_ROUTE,
)
from .ns_api import (
    NSApiClient,
    NSApiError,
    NSAuthError,
    RouteResult,
    analyse_trips,
    build_notification,
    notification_language,
)
from .schedule import MODE_EVERY, CalendarItem, CheckMoment, check_moments

_LOGGER = logging.getLogger(__name__)

# While inside the "minutes before" window, re-check the route this often so a
# disruption that appears later still gets reported.
RECHECK_INTERVAL = timedelta(minutes=5)
# Without "keep checking", the single check may still run this long after its
# moment (e.g. Home Assistant was restarting). Later than that, nothing is sent.
SINGLE_CHECK_GRACE = timedelta(minutes=10)


# Kept as a name for readability: a moment at which a route is checked.
UpcomingEvent = CheckMoment


@dataclass
class RouteState:
    """Runtime state of one route."""

    subentry: ConfigSubentry
    result: RouteResult | None = None
    active_event: UpcomingEvent | None = None
    next_event: UpcomingEvent | None = None
    last_check: datetime | None = None
    # event key -> status that was last pushed to the phone(s)
    notified: dict[str, str] = field(default_factory=dict)
    # event key -> event start, for pruning
    seen: dict[str, datetime] = field(default_factory=dict)

    @property
    def cfg(self) -> dict[str, Any]:
        return dict(self.subentry.data)

    @property
    def name(self) -> str:
        return self.subentry.title


class NSTravelAlertManager:
    """Owns all routes of one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.client = NSApiClient(
            async_get_clientsession(hass), entry.data[CONF_API_KEY]
        )
        self.routes: dict[str, RouteState] = {
            subentry_id: RouteState(subentry)
            for subentry_id, subentry in entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_TYPE_ROUTE
        }
        self._unsub = None
        self._running = False

    async def async_start(self) -> None:
        """Begin scanning calendars."""
        self._unsub = async_track_time_interval(
            self.hass, self._async_tick, timedelta(seconds=SCAN_INTERVAL_SECONDS)
        )
        self.entry.async_create_background_task(
            self.hass, self._async_tick(dt_util.now()), f"{DOMAIN} first scan"
        )

    @callback
    def async_stop(self) -> None:
        """Stop scanning."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    # ------------------------------------------------------------------ scan

    async def _async_tick(self, _now: datetime) -> None:
        if self._running:
            return
        self._running = True
        try:
            for subentry_id, state in self.routes.items():
                try:
                    await self._async_process_route(subentry_id, state)
                except ConfigEntryAuthFailed:
                    self.entry.async_start_reauth(self.hass)
                    return
                except Exception:
                    _LOGGER.exception("Error while processing route %s", state.name)
        finally:
            self._running = False

    async def _async_process_route(self, subentry_id: str, state: RouteState) -> None:
        cfg = state.cfg
        now = dt_util.now()
        minutes_before = int(cfg.get(CONF_MINUTES_BEFORE, DEFAULT_MINUTES_BEFORE))
        # Whole days (today + tomorrow), so "first"/"last appointment of the
        # day" also sees appointments that already started.
        day_start = dt_util.start_of_local_day(now)
        items = await self._async_get_events(
            cfg[CONF_CALENDAR],
            day_start,
            day_start + timedelta(days=2),
            cfg.get(CONF_KEYWORD) or "",
        )
        events = check_moments(
            items, cfg.get(CONF_CHECK_MODE, MODE_EVERY), minutes_before
        )

        # Forget old events.
        for key, start in list(state.seen.items()):
            if start < now - timedelta(days=1):
                state.seen.pop(key, None)
                state.notified.pop(key, None)

        active = next((e for e in events if e.trigger_at <= now < e.anchor), None)
        upcoming = next((e for e in events if e.trigger_at > now), None)
        changed = (
            state.next_event != upcoming
            or (state.active_event and state.active_event != active)
        )
        state.next_event = upcoming
        state.active_event = active

        if active is not None:
            state.seen[active.key] = active.anchor
            # First check for this appointment: always. After that only when
            # the route is set to keep checking until the check moment.
            keep_checking = bool(cfg.get(CONF_KEEP_CHECKING, False))
            if active.key not in state.notified:
                due = keep_checking or now - active.trigger_at <= SINGLE_CHECK_GRACE
            else:
                due = keep_checking and (
                    state.last_check is None
                    or now - state.last_check >= RECHECK_INTERVAL
                )
            if due:
                await self.async_check_route(subentry_id, notify=True, event=active)
                return
        if changed:
            async_dispatcher_send(self.hass, f"{SIGNAL_ROUTE_UPDATED}_{subentry_id}")

    async def _async_get_events(
        self,
        calendar: str,
        start: datetime,
        end: datetime,
        keyword: str,
    ) -> list[CalendarItem]:
        try:
            response = await self.hass.services.async_call(
                "calendar",
                "get_events",
                {
                    "entity_id": calendar,
                    "start_date_time": start.isoformat(),
                    "end_date_time": end.isoformat(),
                },
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not read calendar %s: %s", calendar, err)
            return []

        raw_events = ((response or {}).get(calendar) or {}).get("events") or []
        keyword_l = keyword.lower()
        events: list[CalendarItem] = []
        for raw in raw_events:
            start_raw, end_raw = raw.get("start"), raw.get("end")
            # All-day events have no time; there is no train to catch.
            if not isinstance(start_raw, str) or "T" not in start_raw:
                continue
            ev_start = dt_util.parse_datetime(start_raw)
            ev_end = dt_util.parse_datetime(end_raw) if isinstance(end_raw, str) else None
            if ev_start is None:
                continue
            ev_start = dt_util.as_local(ev_start)
            ev_end = dt_util.as_local(ev_end) if ev_end else ev_start
            summary = raw.get("summary") or ""
            if keyword_l:
                haystack = " ".join(
                    str(raw.get(k) or "") for k in ("summary", "description", "location")
                ).lower()
                if keyword_l not in haystack:
                    continue
            events.append(CalendarItem(summary=summary, start=ev_start, end=ev_end))
        return events

    # ----------------------------------------------------------------- check

    async def async_check_route(
        self,
        subentry_id: str,
        *,
        notify: bool,
        event: UpcomingEvent | None = None,
        force_notify: bool = False,
    ) -> RouteResult:
        """Query NS for a route, update sensors and notify when needed."""
        state = self.routes[subentry_id]
        cfg = state.cfg
        now = dt_util.now()
        try:
            payload = await self.client.get_trips(
                cfg[CONF_FROM_STATION],
                cfg[CONF_TO_STATION],
                now,
                notification_language(self.hass.config.language),
            )
            result = analyse_trips(
                payload,
                now,
                int(cfg.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD)),
                int(cfg.get(CONF_TRIPS_TO_CHECK, DEFAULT_TRIPS_TO_CHECK)),
            )
        except NSAuthError as err:
            state.result = RouteResult(
                status=STATUS_ERROR, checked_at=now.isoformat(), error=str(err)
            )
            async_dispatcher_send(self.hass, f"{SIGNAL_ROUTE_UPDATED}_{subentry_id}")
            raise ConfigEntryAuthFailed(str(err)) from err
        except NSApiError as err:
            _LOGGER.warning("Route %s check failed: %s", state.name, err)
            result = RouteResult(
                status=STATUS_ERROR, checked_at=now.isoformat(), error=str(err)
            )

        state.result = result
        state.last_check = now
        async_dispatcher_send(self.hass, f"{SIGNAL_ROUTE_UPDATED}_{subentry_id}")

        if force_notify:
            await self._async_notify(state, result, event)
        elif notify and event is not None:
            await self._async_maybe_notify(state, result, event)
        return result

    async def _async_maybe_notify(
        self, state: RouteState, result: RouteResult, event: UpcomingEvent
    ) -> None:
        previous = state.notified.get(event.key)
        if result.status == STATUS_ERROR:
            # Don't spam about API hiccups; a later re-check will try again.
            return
        if previous is None:
            send = result.has_issue or bool(state.cfg.get(CONF_NOTIFY_WHEN_OK))
        else:
            # Status changed since the last push (new disruption, or resolved).
            send = result.status != previous and (
                result.has_issue
                or previous in (STATUS_DELAYED, STATUS_DISRUPTED, STATUS_CANCELLED)
            )
        state.notified[event.key] = result.status
        if send:
            await self._async_notify(state, result, event)

    async def _async_notify(
        self, state: RouteState, result: RouteResult, event: UpcomingEvent | None
    ) -> None:
        title, message = build_notification(
            state.name,
            result,
            event.summary if event else None,
            event.anchor if event else None,
            event_is_end=bool(event and event.is_end),
            lang=notification_language(self.hass.config.language),
        )
        data: dict[str, Any] = {
            "tag": f"{DOMAIN}_{state.subentry.subentry_id}",
            "group": DOMAIN,
        }
        if result.has_issue:
            # iOS: break through focus modes. Android: deliver immediately.
            data["push"] = {"interruption-level": "time-sensitive"}
            data["priority"] = "high"
            data["ttl"] = 0
        for target in state.cfg.get(CONF_NOTIFY_TARGETS, []):
            target = target.removeprefix("notify.")
            if not self.hass.services.has_service("notify", target):
                _LOGGER.warning(
                    "Route %s: notify service notify.%s does not exist",
                    state.name,
                    target,
                )
                continue
            try:
                await self.hass.services.async_call(
                    "notify",
                    target,
                    {"title": title, "message": message, "data": data},
                    blocking=True,
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify %s: %s", target, err)
