"""End-to-end check against a real (in-process) Home Assistant.

Not part of the pytest suite: it needs the ``homeassistant`` package.

    python -m venv .venv && .venv/bin/pip install homeassistant
    .venv/bin/python tests/manual/ha_e2e.py

A fake calendar, a fake phone (notify service) and a stubbed NS API are used;
the real config flow, subentry flow, scheduler, sensors and button run.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]

from homeassistant import loader  # noqa: E402
from homeassistant.bootstrap import async_load_base_functionality  # noqa: E402
from homeassistant.components.calendar import CalendarEntity, CalendarEvent  # noqa: E402
from homeassistant.components.calendar.const import DATA_COMPONENT  # noqa: E402
from homeassistant.config_entries import SOURCE_USER, ConfigEntries  # noqa: E402
from homeassistant.core import CoreState, HomeAssistant, ServiceCall  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402

logging.basicConfig(level=logging.ERROR)
FAILURES: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("  PASS " if cond else "  FAIL ") + what)
    if not cond:
        FAILURES.append(what)


class FakeCal(CalendarEntity):
    _attr_name = "Werk"
    _attr_unique_id = "werk"

    def __init__(self) -> None:
        self.items: list[CalendarEvent] = []

    @property
    def event(self):
        return None

    async def async_get_events(self, hass, start, end):
        return list(self.items)


class Env:
    """One Home Assistant instance with the integration and one route."""

    def __init__(self, lang: str = "nl") -> None:
        self.lang = lang
        self.delay = 0
        self.ns_calls: list[str] = []
        self.sent: list[dict] = []
        self.cal = FakeCal()
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "custom_components").mkdir()
        (self.dir / "custom_components" / "ns_travel_alert").symlink_to(
            ROOT / "custom_components" / "ns_travel_alert"
        )
        self._patches = []

    def _trips(self):
        now = dt_util.now()
        dep = now + timedelta(minutes=8)
        fmt = "%Y-%m-%dT%H:%M:%S%z"
        d = timedelta(minutes=self.delay)
        return {"trips": [{"status": "NORMAL", "transfers": 0, "legs": [{
            "name": "IC", "product": {"displayName": "NS Intercity"}, "cancelled": False,
            "origin": {"plannedDateTime": dep.strftime(fmt), "actualDateTime": (dep + d).strftime(fmt), "plannedTrack": "2"},
            "destination": {"plannedDateTime": (dep + timedelta(minutes=19)).strftime(fmt),
                            "actualDateTime": (dep + timedelta(minutes=19) + d).strftime(fmt)},
        }]}]}

    async def start(self) -> None:
        env = self

        async def fake_get_trips(_client, a, b, when, lang="nl"):
            env.ns_calls.append(lang)
            return env._trips()

        self._patches = [
            patch("custom_components.ns_travel_alert.ns_api.NSApiClient.get_trips", fake_get_trips),
            # Key/station validation is not counted as a route check.
            patch("custom_components.ns_travel_alert.config_flow._validate", AsyncMock(return_value=None)),
            patch("custom_components.ns_travel_alert.monitor.async_get_clientsession"),
        ]
        sys.path.insert(0, str(self.dir))
        for p in self._patches:
            p.start()

        hass = self.hass = HomeAssistant(str(self.dir))
        hass.config.skip_pip = True
        hass.config.language = self.lang
        await hass.config.async_set_time_zone("Europe/Amsterdam")
        loader.async_setup(hass)
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        await async_load_base_functionality(hass)
        hass.http = MagicMock()
        hass.config.components.update({"http", "frontend", "websocket_api"})
        hass.set_state(CoreState.running)
        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, "calendar", {})
        await hass.data[DATA_COMPONENT].async_add_entities([self.cal])

        async def fake_notify(call: ServiceCall):
            env.sent.append(dict(call.data))

        hass.services.async_register("notify", "mobile_app_phone", fake_notify)

        r = await hass.config_entries.flow.async_init("ns_travel_alert", context={"source": SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"api_key": "abc"})
        assert r["type"] == "create_entry", r
        self.entry = hass.config_entries.async_entries("ns_travel_alert")[0]
        await hass.async_block_till_done()

    async def add_route(self, **overrides) -> dict:
        data = {
            "from_station": "asdz", "to_station": "ut", "calendar": "calendar.werk",
            "check_mode": "every", "minutes_before": 90, "notify_targets": ["mobile_app_phone"],
            "keyword": "", "delay_threshold": 3, "trips_to_check": 2,
            "keep_checking": False, "notify_when_ok": False, **overrides,
        }
        flows = self.hass.config_entries.subentries
        r = await flows.async_init((self.entry.entry_id, "route"), context={"source": SOURCE_USER})
        r = await flows.async_configure(r["flow_id"], data)
        await self.settle()
        return r

    async def settle(self) -> None:
        await self.hass.async_block_till_done()
        await asyncio.sleep(0.2)
        await self.hass.async_block_till_done()

    def eid(self, key: str) -> str:
        """Entity id by unique id (names depend on the HA language)."""
        from homeassistant.helpers import entity_registry as er

        sub_id = next(iter(self.entry.subentries))
        domain = "button" if key == "check_now" else "sensor"
        return er.async_get(self.hass).async_get_entity_id(domain, "ns_travel_alert", f"{sub_id}_{key}")

    @property
    def mgr(self):
        return self.entry.runtime_data

    @property
    def route(self):
        return next(iter(self.mgr.routes.values()))

    async def tick(self, minutes_later: int = 0) -> None:
        """Run one scheduler pass, pretending the last check was N minutes ago."""
        if minutes_later and self.route.last_check:
            self.route.last_check -= timedelta(minutes=minutes_later)
        await self.mgr._async_tick(dt_util.now())
        await self.hass.async_block_till_done()

    def event(self, starts_in: int, minutes: int = 60, summary: str = "Overleg") -> None:
        start = dt_util.now() + timedelta(minutes=starts_in)
        self.cal.items.append(CalendarEvent(start=start, end=start + timedelta(minutes=minutes), summary=summary))

    async def stop(self) -> None:
        await self.hass.async_stop(force=True)
        for p in self._patches:
            p.stop()
        sys.path.remove(str(self.dir))
        shutil.rmtree(self.dir, ignore_errors=True)


async def scenario_delay_appears_later(keep_checking: bool) -> None:
    print(f"\nDelay appears after the check (keep_checking={keep_checking})")
    env = Env()
    await env.start()
    env.event(starts_in=89)  # check moment (90 min before) was 1 minute ago
    await env.add_route(keep_checking=keep_checking)
    check(len(env.ns_calls) == 1, "checked once at the check moment")
    check(env.sent == [], "no notification: no delay")
    env.delay = 6
    await env.tick(minutes_later=6)
    await env.tick(minutes_later=6)
    if keep_checking:
        check(len(env.ns_calls) == 3, "re-checked every 5 minutes")
        check(len(env.sent) == 1 and "Vertraging" in env.sent[0]["title"], "notified about the new delay once")
    else:
        check(len(env.ns_calls) == 1, "no re-checks after the check moment")
        check(env.sent == [], "no late notification")
    await env.stop()


async def scenario_restart_after_check_moment(keep_checking: bool) -> None:
    print(f"\nHome Assistant starts 30 min after the check moment (keep_checking={keep_checking})")
    env = Env()
    await env.start()
    env.delay = 6
    env.event(starts_in=60)  # check moment (90 min before) was 30 minutes ago
    await env.add_route(keep_checking=keep_checking)
    if keep_checking:
        check(len(env.ns_calls) == 1 and len(env.sent) == 1, "checked and notified")
    else:
        check(env.ns_calls == [] and env.sent == [], "too late: no check, no notification")
    await env.stop()


async def scenario_full_flow() -> None:
    print("\nFull flow: last appointment, recovery, button, action, reconfigure")
    env = Env()
    await env.start()
    env.delay = 6
    now = dt_util.now()
    env.cal.items += [
        CalendarEvent(start=now - timedelta(hours=3), end=now - timedelta(hours=1), summary="Ochtend kantoor"),
        CalendarEvent(start=now - timedelta(minutes=30), end=now + timedelta(minutes=55), summary="Middag kantoor"),
        CalendarEvent(start=now.date(), end=now.date() + timedelta(days=1), summary="Hele dag"),
    ]
    r = await env.add_route(check_mode="last", minutes_before=60, keyword="kantoor", keep_checking=True)
    check(r["type"] == "create_entry" and r["title"] == "ASDZ → UT", "route created as ASDZ → UT")
    status = env.hass.states.get(env.eid("status"))
    check(status.state == "delayed", "status sensor is delayed")
    check(status.attributes.get("current_appointment") == "Middag kantoor", "picked the last appointment")
    check(env.hass.states.get(env.eid("delay")).state == "6", "delay sensor is 6")
    check(len(env.sent) == 1 and env.sent[0]["message"].startswith("Laatste afspraak: Middag kantoor eindigt om"),
          "notification mentions the end of the last appointment")
    check(env.sent[0]["data"].get("priority") == "high", "high priority push")

    env.delay = 0
    await env.tick(minutes_later=6)
    check(len(env.sent) == 2 and "Geen problemen" in env.sent[1]["title"], "resolved notification")
    await env.tick()
    check(len(env.sent) == 2, "no duplicate within 5 minutes")

    await env.hass.services.async_call("button", "press", {"entity_id": env.eid("check_now")}, blocking=True)
    check(len(env.sent) == 3, "button sends a notification")
    await env.hass.services.async_call(
        "ns_travel_alert", "check_route", {"entity_id": env.eid("status")}, blocking=True
    )
    check(len(env.sent) == 3, "action without send_notification sends nothing")

    flows = env.hass.config_entries.subentries
    sub_id, sub = next(iter(env.entry.subentries.items()))
    r = await flows.async_init((env.entry.entry_id, "route"), context={"source": "reconfigure", "subentry_id": sub_id})
    r = await flows.async_configure(r["flow_id"], {**sub.data, "to_station": "ASDZ"})
    check(r["type"] == "form" and r["errors"] == {"base": "same_station"}, "same station rejected")
    r = await flows.async_configure(r["flow_id"], {**sub.data, "minutes_before": 45})
    await env.settle()
    check(r["reason"] == "reconfigure_successful" and env.entry.subentries[sub_id].data["minutes_before"] == 45,
          "reconfigure saved")
    await env.stop()


async def scenario_english() -> None:
    print("\nHome Assistant in English")
    env = Env(lang="en")
    await env.start()
    env.delay = 6
    env.event(starts_in=89)
    await env.add_route()
    check(len(env.sent) == 1 and env.sent[0]["title"] == "🚆 Delay: ASDZ → UT", "English title")
    check("departure +6" in env.sent[0]["message"], "English trip line")
    check(env.ns_calls[-1] == "en", "NS asked for English")
    await env.stop()


async def main() -> None:
    await scenario_delay_appears_later(keep_checking=False)
    await scenario_delay_appears_later(keep_checking=True)
    await scenario_restart_after_check_moment(keep_checking=False)
    await scenario_restart_after_check_moment(keep_checking=True)
    await scenario_full_flow()
    await scenario_english()
    print(f"\n{'ALL PASSED' if not FAILURES else f'{len(FAILURES)} FAILED'}")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    asyncio.run(main())
