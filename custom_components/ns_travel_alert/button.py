"""'Check now' button per route."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NSTravelAlertConfigEntry
from .entity import RouteEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NSTravelAlertConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a button for every route."""
    manager = entry.runtime_data
    for subentry_id in manager.routes:
        async_add_entities(
            [CheckRouteButton(manager, subentry_id)], config_subentry_id=subentry_id
        )


class CheckRouteButton(RouteEntity, ButtonEntity):
    """Check the route now and push the result to the configured phones."""

    def __init__(self, manager, subentry_id: str) -> None:
        super().__init__(manager, subentry_id, "check_now")

    async def async_press(self) -> None:
        await self.manager.async_check_route(
            self.subentry_id,
            notify=False,
            event=self.route.active_event,
            force_notify=True,
        )
