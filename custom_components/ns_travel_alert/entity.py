"""Base entity for NS Travel Alert routes."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_ROUTE_UPDATED
from .monitor import NSTravelAlertManager, RouteState


class RouteEntity(Entity):
    """An entity that belongs to one route (one device per route)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: NSTravelAlertManager, subentry_id: str, key: str) -> None:
        self.manager = manager
        self.subentry_id = subentry_id
        self._attr_unique_id = f"{subentry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry_id)},
            name=self.route.name,
            manufacturer="NS",
            model="Reisalarm route",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def route(self) -> RouteState:
        return self.manager.routes[self.subentry_id]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_ROUTE_UPDATED}_{self.subentry_id}",
                self.async_write_ha_state,
            )
        )
