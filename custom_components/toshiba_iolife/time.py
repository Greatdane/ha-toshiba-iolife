"""Time entities for Toshiba IoLIFE appliances (opt-in control mode only; untested)."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import ControlTimeDescription, descriptions
from .coordinator import IoLifeConfigEntry
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    async_add_entities(IoLifeTime(c, aid, d) for aid, kind in c.types.items()
                       for d in descriptions(kind.key, Platform.TIME, c.heating_enabled))


class IoLifeTime(IoLifeControlEntity, TimeEntity):
    entity_description: ControlTimeDescription

    def __init__(self, coordinator, appliance_id: str, description: ControlTimeDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> time | None:
        s = self.status
        return None if s is None else self.entity_description.value(s)

    async def async_set_value(self, value: time) -> None:
        await self._send(self.entity_description.command(self.status, value))
