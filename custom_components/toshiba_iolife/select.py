"""Selects for Toshiba IoLIFE appliances (opt-in control mode only; untested)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import ControlSelectDescription, descriptions
from .coordinator import IoLifeConfigEntry
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    async_add_entities(IoLifeSelect(c, aid, d) for aid, kind in c.types.items()
                       for d in descriptions(kind.key, Platform.SELECT, c.heating_enabled))


class IoLifeSelect(IoLifeControlEntity, SelectEntity):
    entity_description: ControlSelectDescription

    def __init__(self, coordinator, appliance_id: str, description: ControlSelectDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        s = self.status
        return None if s is None else self.entity_description.current(s)

    async def async_select_option(self, option: str) -> None:
        await self._send(self.entity_description.command(self.status, option))
