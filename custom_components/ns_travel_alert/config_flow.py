"""Config flow for NS Travel Alert.

The main entry holds the NS API key. Every route (A → B + calendar + minutes
before + who gets notified) is a config *subentry*, so routes can be added,
changed and removed from the integration page via "Route toevoegen".
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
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
    SUBENTRY_TYPE_ROUTE,
)
from .ns_api import NSApiClient, NSApiError, NSAuthError, NSInvalidStationError
from .schedule import CHECK_MODES, MODE_EVERY

_LOGGER = logging.getLogger(__name__)

# Used only to validate the API key.
_TEST_FROM = "ASD"
_TEST_TO = "UT"


async def _validate(
    hass: HomeAssistant, api_key: str, from_station: str, to_station: str
) -> str | None:
    """Return an error key, or None when the request works."""
    client = NSApiClient(async_get_clientsession(hass), api_key)
    try:
        await client.get_trips(from_station, to_station, dt_util.now())
    except NSAuthError:
        return "invalid_auth"
    except NSInvalidStationError:
        return "invalid_station"
    except NSApiError:
        _LOGGER.exception("Error talking to NS API")
        return "cannot_connect"
    return None


class NSTravelAlertConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the API key step."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Routes are subentries."""
        return {SUBENTRY_TYPE_ROUTE: RouteSubentryFlowHandler}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the NS API key."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error = await _validate(self.hass, api_key, _TEST_FROM, _TEST_TO)
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title="NS Reisalarm", data={CONF_API_KEY: api_key}
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication when the key stops working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new API key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error = await _validate(self.hass, api_key, _TEST_FROM, _TEST_TO)
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates={CONF_API_KEY: api_key}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            errors=errors,
        )


def _mobile_app_targets(hass: HomeAssistant) -> list[str]:
    """All notify.mobile_app_* services (one per phone with the HA app)."""
    services = hass.services.async_services_for_domain("notify")
    return sorted(name for name in services if name.startswith("mobile_app_"))


def _route_schema(hass: HomeAssistant, defaults: dict[str, Any]) -> vol.Schema:
    targets = _mobile_app_targets(hass)
    for existing in defaults.get(CONF_NOTIFY_TARGETS, []):
        if existing not in targets:
            targets.append(existing)

    return vol.Schema(
        {
            vol.Required(
                CONF_FROM_STATION, default=defaults.get(CONF_FROM_STATION, "")
            ): TextSelector(),
            vol.Required(
                CONF_TO_STATION, default=defaults.get(CONF_TO_STATION, "")
            ): TextSelector(),
            vol.Required(
                CONF_CALENDAR, default=defaults.get(CONF_CALENDAR, vol.UNDEFINED)
            ): EntitySelector(EntitySelectorConfig(domain="calendar")),
            vol.Required(
                CONF_CHECK_MODE, default=defaults.get(CONF_CHECK_MODE, MODE_EVERY)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=CHECK_MODES,
                    translation_key=CONF_CHECK_MODE,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_MINUTES_BEFORE,
                default=defaults.get(CONF_MINUTES_BEFORE, DEFAULT_MINUTES_BEFORE),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=5,
                    max=720,
                    step=5,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_NOTIFY_TARGETS, default=defaults.get(CONF_NOTIFY_TARGETS, [])
            ): SelectSelector(
                SelectSelectorConfig(
                    options=targets,
                    multiple=True,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_KEYWORD, default=defaults.get(CONF_KEYWORD, "")
            ): TextSelector(),
            vol.Required(
                CONF_DELAY_THRESHOLD,
                default=defaults.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1, max=60, step=1, unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_TRIPS_TO_CHECK,
                default=defaults.get(CONF_TRIPS_TO_CHECK, DEFAULT_TRIPS_TO_CHECK),
            ): NumberSelector(
                NumberSelectorConfig(min=1, max=6, step=1, mode=NumberSelectorMode.BOX)
            ),
            vol.Required(
                CONF_KEEP_CHECKING, default=defaults.get(CONF_KEEP_CHECKING, False)
            ): BooleanSelector(),
            vol.Required(
                CONF_NOTIFY_WHEN_OK, default=defaults.get(CONF_NOTIFY_WHEN_OK, False)
            ): BooleanSelector(),
        }
    )


def _normalise(user_input: dict[str, Any]) -> dict[str, Any]:
    data = dict(user_input)
    data[CONF_FROM_STATION] = data[CONF_FROM_STATION].strip().upper()
    data[CONF_TO_STATION] = data[CONF_TO_STATION].strip().upper()
    data[CONF_MINUTES_BEFORE] = int(data[CONF_MINUTES_BEFORE])
    data[CONF_DELAY_THRESHOLD] = int(data[CONF_DELAY_THRESHOLD])
    data[CONF_TRIPS_TO_CHECK] = int(data[CONF_TRIPS_TO_CHECK])
    data[CONF_KEYWORD] = (data.get(CONF_KEYWORD) or "").strip()
    data[CONF_NOTIFY_TARGETS] = [
        t.removeprefix("notify.").strip() for t in data[CONF_NOTIFY_TARGETS] if t
    ]
    return data


def _route_title(data: dict[str, Any]) -> str:
    return f"{data[CONF_FROM_STATION]} → {data[CONF_TO_STATION]}"


class RouteSubentryFlowHandler(ConfigSubentryFlow):
    """Add or change a route."""

    async def _handle(
        self, user_input: dict[str, Any] | None, step_id: str, defaults: dict[str, Any]
    ) -> SubentryFlowResult | tuple[dict[str, Any], None] | None:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _normalise(user_input)
            if data[CONF_FROM_STATION] == data[CONF_TO_STATION]:
                errors["base"] = "same_station"
            elif not data[CONF_NOTIFY_TARGETS]:
                errors[CONF_NOTIFY_TARGETS] = "no_targets"
            else:
                entry = self._get_entry()
                error = await _validate(
                    self.hass,
                    entry.data[CONF_API_KEY],
                    data[CONF_FROM_STATION],
                    data[CONF_TO_STATION],
                )
                if error:
                    errors["base"] = error
                else:
                    return data, None  # type: ignore[return-value]
            defaults = {**defaults, **user_input}

        return self.async_show_form(
            step_id=step_id,
            data_schema=_route_schema(self.hass, defaults),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Create a new route."""
        result = await self._handle(user_input, "user", {})
        if isinstance(result, tuple):
            data = result[0]
            return self.async_create_entry(title=_route_title(data), data=data)
        return result  # type: ignore[return-value]

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change an existing route."""
        subentry = self._get_reconfigure_subentry()
        result = await self._handle(user_input, "reconfigure", dict(subentry.data))
        if isinstance(result, tuple):
            data = result[0]
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=_route_title(data), data=data
            )
        return result  # type: ignore[return-value]
