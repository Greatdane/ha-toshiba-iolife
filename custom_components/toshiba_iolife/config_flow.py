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
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import IoLifeAuthError, IoLifeClient, IoLifeError
from .const import (
    CONF_CAPTURE,
    CONF_CONTROL_MODE,
    CONTROL_MODES,
    DOMAIN,
    MODE_ALLOW_CONTROL,
    MODE_READ_ONLY,
    control_allowed,
)
from .decoders import lookup

_LOGGER = logging.getLogger(__name__)


def _mask(email: str) -> str:
    """Shorten the email for the entry title, which Home Assistant writes to its logs."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}" if domain else f"{email[:1]}***"


_EMAIL = TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username"))
_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password"))
SCHEMA = vol.Schema({vol.Required(CONF_EMAIL): _EMAIL, vol.Required(CONF_PASSWORD): _PASSWORD})
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD})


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
                                    data_schema=REAUTH_SCHEMA,
                                    description_placeholders={"email": entry.data[CONF_EMAIL]},
                                    errors=errors)


CONF_CONFIRM = "confirm"
_CONFIRM_SCHEMA = vol.Schema({vol.Required(CONF_CONFIRM, default=False): bool})


class IoLifeOptionsFlow(OptionsFlow):
    """Options: capture file and control mode (default read-only).

    Turning control on needs a separate confirmation step with an "I understand" checkbox.
    Without it the integration stays read-only.
    """

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        was_control = control_allowed(options)
        if user_input is not None:
            control = user_input.get(CONF_CONTROL_MODE) == MODE_ALLOW_CONTROL
            # Saving replaces all options, so an "allow_heating" key left by 0.4.x is dropped here.
            self._pending = {CONF_CAPTURE: user_input[CONF_CAPTURE],
                             CONF_CONTROL_MODE: MODE_ALLOW_CONTROL if control else MODE_READ_ONLY}
            if control and not was_control:
                return await self.async_step_confirm_control()
            return self.async_create_entry(data=self._pending)
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required(CONF_CAPTURE, default=options.get(CONF_CAPTURE, True)): bool,
            vol.Required(CONF_CONTROL_MODE, default=MODE_ALLOW_CONTROL if was_control else MODE_READ_ONLY):
                SelectSelector(SelectSelectorConfig(options=CONTROL_MODES, translation_key=CONF_CONTROL_MODE,
                                                    mode=SelectSelectorMode.LIST)),
        }))

    async def async_step_confirm_control(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="confirm_control", data_schema=_CONFIRM_SCHEMA)
        if user_input.get(CONF_CONFIRM) is not True:
            self._pending[CONF_CONTROL_MODE] = MODE_READ_ONLY
        return self.async_create_entry(data=self._pending)
