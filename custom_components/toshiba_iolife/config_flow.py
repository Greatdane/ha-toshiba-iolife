"""Config flow for Toshiba IoLIFE."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .api import IoLifeAuthError, IoLifeClient, IoLifeError
from .const import (
    CONF_ALLOW_HEATING,
    CONF_CAPTURE,
    CONF_CONTROL_MODE,
    CONTROL_MODES,
    DOMAIN,
    MODE_ALLOW_CONTROL,
    MODE_READ_ONLY,
    control_allowed,
    heating_allowed,
)
from .decoders import lookup

_LOGGER = logging.getLogger(__name__)


def _mask(email: str) -> str:
    """Shorten the email for the entry title, which Home Assistant writes to its logs."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}" if domain else f"{email[:1]}***"


SCHEMA = vol.Schema({vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str})


class IoLifeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return IoLifeOptionsFlow()

    async def _validate(self, email: str, password: str) -> tuple[dict[str, str], int]:
        client = IoLifeClient(async_get_clientsession(self.hass), email, password)
        try:
            await client.login()
            found = [a for a in await client.appliances() if lookup(a.type) is not None]
        except IoLifeAuthError:
            return {"base": "invalid_auth"}, 0
        except IoLifeError:
            return {"base": "cannot_connect"}, 0
        except Exception:  # noqa: BLE001 - show a form error instead of a crash
            _LOGGER.exception("Unexpected error while signing in to IoLIFE")
            return {"base": "unknown"}, 0
        if not found:
            return {"base": "no_appliances"}, 0
        return {}, len(found)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            errors, _ = await self._validate(email, user_input[CONF_PASSWORD])
            if not errors:
                return self.async_create_entry(title=f"Toshiba IoLIFE ({_mask(email)})",
                                               data={CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]})
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, _ = await self._validate(entry.data[CONF_EMAIL], user_input[CONF_PASSWORD])
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]})
        return self.async_show_form(step_id="reauth_confirm",
                                    data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
                                    description_placeholders={"email": entry.data[CONF_EMAIL]},
                                    errors=errors)


CONF_CONFIRM = "confirm"
_CONFIRM_SCHEMA = vol.Schema({vol.Required(CONF_CONFIRM, default=False): bool})


class IoLifeOptionsFlow(OptionsFlow):
    """Options: capture file, control mode (default read-only) and heating commands.

    Turning control on, and turning heating on, each need a separate confirmation step with an
    "I understand" checkbox. Without it the setting stays off.
    """

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        was_control, was_heating = control_allowed(options), heating_allowed(options)
        if user_input is not None:
            control = user_input.get(CONF_CONTROL_MODE) == MODE_ALLOW_CONTROL
            # Heating can only be chosen once control is on (the field is hidden otherwise).
            heating = control and was_control and user_input.get(CONF_ALLOW_HEATING) is True
            self._pending = {CONF_CAPTURE: user_input[CONF_CAPTURE],
                             CONF_CONTROL_MODE: MODE_ALLOW_CONTROL if control else MODE_READ_ONLY,
                             CONF_ALLOW_HEATING: heating}
            if control and not was_control:
                self._pending[CONF_ALLOW_HEATING] = False
                return await self.async_step_confirm_control()
            if heating and not was_heating:
                return await self.async_step_confirm_heating()
            return self.async_create_entry(data=self._pending)
        fields: dict[Any, Any] = {
            vol.Required(CONF_CAPTURE, default=options.get(CONF_CAPTURE, True)): bool,
            vol.Required(CONF_CONTROL_MODE, default=MODE_ALLOW_CONTROL if was_control else MODE_READ_ONLY):
                SelectSelector(SelectSelectorConfig(options=CONTROL_MODES, translation_key=CONF_CONTROL_MODE,
                                                    mode=SelectSelectorMode.LIST)),
        }
        if was_control:
            fields[vol.Required(CONF_ALLOW_HEATING, default=was_heating)] = bool
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))

    async def async_step_confirm_control(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="confirm_control", data_schema=_CONFIRM_SCHEMA)
        if user_input.get(CONF_CONFIRM) is not True:
            self._pending[CONF_CONTROL_MODE] = MODE_READ_ONLY
            self._pending[CONF_ALLOW_HEATING] = False
        return self.async_create_entry(data=self._pending)

    async def async_step_confirm_heating(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="confirm_heating", data_schema=_CONFIRM_SCHEMA)
        if user_input.get(CONF_CONFIRM) is not True:
            self._pending[CONF_ALLOW_HEATING] = False
        return self.async_create_entry(data=self._pending)
