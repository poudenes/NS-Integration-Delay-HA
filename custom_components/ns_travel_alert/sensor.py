"""Sensors per route: status and delay."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NSTravelAlertConfigEntry
from .const import (
    ALL_STATUSES,
    ATTR_SEND_NOTIFICATION,
    CONF_CALENDAR,
    CONF_CHECK_MODE,
    CONF_FROM_STATION,
    CONF_MINUTES_BEFORE,
    CONF_NOTIFY_TARGETS,
    CONF_TO_STATION,
    SERVICE_CHECK_ROUTE,
)
from .entity import RouteEntity
from .schedule import MODE_EVERY


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NSTravelAlertConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors for every route."""
    manager = entry.runtime_data
    for subentry_id in manager.routes:
        async_add_entities(
            [
                RouteStatusSensor(manager, subentry_id),
                RouteDelaySensor(manager, subentry_id),
            ],
            config_subentry_id=subentry_id,
        )

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_CHECK_ROUTE,
        {vol.Optional(ATTR_SEND_NOTIFICATION, default=False): bool},
        "async_check_route",
    )


class RouteStatusSensor(RouteEntity, SensorEntity):
    """ok / delayed / disrupted / cancelled / unknown / error."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ALL_STATUSES

    def __init__(self, manager, subentry_id: str) -> None:
        super().__init__(manager, subentry_id, "status")

    @property
    def native_value(self) -> str | None:
        result = self.route.result
        return result.status if result else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        route = self.route
        cfg = route.cfg
        attrs: dict[str, Any] = {
            "from_station": cfg[CONF_FROM_STATION],
            "to_station": cfg[CONF_TO_STATION],
            "calendar": cfg[CONF_CALENDAR],
            "minutes_before": cfg[CONF_MINUTES_BEFORE],
            "check_mode": cfg.get(CONF_CHECK_MODE, MODE_EVERY),
            "notify_targets": cfg.get(CONF_NOTIFY_TARGETS, []),
        }
        if route.next_event:
            attrs["next_appointment"] = route.next_event.summary
            attrs["next_appointment_time"] = route.next_event.anchor.isoformat()
            attrs["next_check"] = route.next_event.trigger_at.isoformat()
        if route.active_event:
            attrs["current_appointment"] = route.active_event.summary
            attrs["current_appointment_time"] = route.active_event.anchor.isoformat()
        if route.result:
            data = route.result.as_dict()
            attrs["checked_at"] = data["checked_at"]
            attrs["max_delay"] = data["max_delay"]
            attrs["messages"] = data["messages"]
            attrs["trips"] = data["trips"]
            if data["error"]:
                attrs["error"] = data["error"]
        return attrs

    async def async_check_route(self, send_notification: bool = False) -> None:
        """Service handler: check this route right now."""
        await self.manager.async_check_route(
            self.subentry_id,
            notify=False,
            event=self.route.active_event,
            force_notify=send_notification,
        )


class RouteDelaySensor(RouteEntity, SensorEntity):
    """Largest delay in minutes among the checked trains."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, manager, subentry_id: str) -> None:
        super().__init__(manager, subentry_id, "delay")

    @property
    def native_value(self) -> int | None:
        result = self.route.result
        if result is None or not result.trips:
            return None
        return result.max_delay
