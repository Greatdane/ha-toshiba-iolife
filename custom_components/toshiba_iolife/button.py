"""Buttons for Toshiba IoLIFE appliances (opt-in control mode only; untested).

Tip: add `confirmation:` to dashboard buttons that start, stop or cook.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import ControlButtonDescription, descriptions
from .coordinator import IoLifeConfigEntry
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    async_add_entities(IoLifeButton(c, aid, d) for aid, kind in c.types.items()
                       for d in descriptions(kind.key, Platform.BUTTON, c.heating_enabled))


class IoLifeButton(IoLifeControlEntity, ButtonEntity):
    entity_description: ControlButtonDescription

    def __init__(self, coordinator, appliance_id: str, description: ControlButtonDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self._send(self.entity_description.command(self.status, self.coordinator.programs[self.appliance_id]))
