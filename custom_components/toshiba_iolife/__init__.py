"""Toshiba IoLIFE (read-only) integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IoLifeAuthError, IoLifeClient, IoLifeError
from .decoders import lookup
from .coordinator import IoLifeConfigEntry, IoLifeCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry) -> bool:
    client = IoLifeClient(async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])
    try:
        await client.login()
        appliances = [a for a in await client.appliances() if lookup(a.type) is not None]
    except IoLifeAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except IoLifeError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = IoLifeCoordinator(hass, entry, client, appliances)
    coordinator.mark_logged_in()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: IoLifeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IoLifeConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
