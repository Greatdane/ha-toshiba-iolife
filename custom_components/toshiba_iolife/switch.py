"""Air conditioner eco and purifier switches (opt-in control mode only).

The frames match what meitetu/Custom_Iolife_controller tested on a RAS-G221E8P. I have not
tested them myself.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import ControlSwitchDescription, descriptions
from .coordinator import IoLifeConfigEntry
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    async_add_entities(IoLifeSwitch(c, aid, d) for aid, kind in c.types.items()
                       for d in descriptions(kind.key, Platform.SWITCH))


class IoLifeSwitch(IoLifeControlEntity, SwitchEntity):
    entity_description: ControlSwitchDescription

    def __init__(self, coordinator, appliance_id: str, description: ControlSwitchDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        s = self.status
        return None if s is None else self.entity_description.is_on(s)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._send(self.entity_description.command(self.status, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send(self.entity_description.command(self.status, False))
