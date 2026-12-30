"""Toshiba IoLIFE integration (read-only by default, opt-in control)."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IoLifeAuthError, IoLifeClient, IoLifeError
from .const import control_allowed
from .control import CONTROL_PLATFORMS, LEGACY_CONTROL_DOMAINS, UNIQUE_INFIX, expected_unique_ids
from .coordinator import IoLifeConfigEntry, IoLifeCoordinator
from .decoders import lookup

_LOGGER = logging.getLogger(__name__)

READ_PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


def _platforms(entry: IoLifeConfigEntry) -> list[Platform]:
    return READ_PLATFORMS + (CONTROL_PLATFORMS if control_allowed(entry.options) else [])


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry) -> bool:
    allow_control = control_allowed(entry.options)
    client = IoLifeClient(async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD],
                          allow_control=allow_control)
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
    _remove_stale_control_entities(hass, entry, coordinator)
    if allow_control:
        _LOGGER.warning("Toshiba IoLIFE control mode is on (air conditioner only). The commands were "
                        "verified by another project on one model only and are untested on others.")
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _remove_stale_control_entities(hass: HomeAssistant, entry: IoLifeConfigEntry,
                                   coordinator: IoLifeCoordinator) -> None:
    """Remove control entities that the current options and version no longer create.

    Covers going back to read-only, and upgrades from 0.4.x, which also had washer, fridge, oven,
    rice cooker and 0x51 controls and more air conditioner controls (on platforms that no longer
    exist here, such as button, number, select and time).
    """
    keep = expected_unique_ids(coordinator)
    registry = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (ent.domain in LEGACY_CONTROL_DOMAINS and f"_{UNIQUE_INFIX}_" in ent.unique_id
                and ent.unique_id not in keep):
            registry.async_remove(ent.entity_id)


async def _async_options_updated(hass: HomeAssistant, entry: IoLifeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IoLifeConfigEntry) -> bool:
    # Unload the platforms that were set up, even if the options changed since.
    platforms = READ_PLATFORMS + (CONTROL_PLATFORMS if entry.runtime_data.control_enabled else [])
    return await hass.config_entries.async_unload_platforms(entry, platforms)
