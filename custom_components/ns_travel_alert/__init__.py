"""NS Travel Alert: warn about train delays before calendar appointments."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .monitor import NSTravelAlertManager

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]

type NSTravelAlertConfigEntry = ConfigEntry[NSTravelAlertManager]


async def async_setup_entry(hass: HomeAssistant, entry: NSTravelAlertConfigEntry) -> bool:
    """Set up from a config entry."""
    manager = NSTravelAlertManager(hass, entry)
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await manager.async_start()
    entry.async_on_unload(manager.async_stop)
    # Adding/changing/removing a route (subentry) reloads the integration.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: NSTravelAlertConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: NSTravelAlertConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
