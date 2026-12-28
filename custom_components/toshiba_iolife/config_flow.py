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

from .api import IoLifeAuthError, IoLifeClient, IoLifeError
from .const import CONF_CAPTURE, DOMAIN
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


class IoLifeOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_CAPTURE, True)
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema({vol.Required(CONF_CAPTURE, default=current): bool}))
