"""Numbers for Toshiba IoLIFE appliances (opt-in control mode only; untested).

Most send a setting. The oven's "program" numbers are local: they hold the values of a cooking
program and send nothing until the "Send cooking program" button is pressed.
"""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, RestoreNumber
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import ControlNumberDescription, descriptions
from .coordinator import IoLifeConfigEntry
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    entities: list[NumberEntity] = []
    for aid, kind in c.types.items():
        for d in descriptions(kind.key, Platform.NUMBER, c.heating_enabled):
            entities.append(IoLifeNumber(c, aid, d) if d.command else IoLifeProgramNumber(c, aid, d))
    async_add_entities(entities)


class IoLifeNumber(IoLifeControlEntity, NumberEntity):
    entity_description: ControlNumberDescription

    def __init__(self, coordinator, appliance_id: str, description: ControlNumberDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        s = self.status
        return None if s is None or self.entity_description.value is None else self.entity_description.value(s)

    async def async_set_native_value(self, value: float) -> None:
        await self._send(self.entity_description.command(self.status, int(value)))


class IoLifeProgramNumber(IoLifeControlEntity, RestoreNumber):
    """A local value of a cooking program. Changing it sends nothing."""

    entity_description: ControlNumberDescription
    needs_status = False

    def __init__(self, coordinator, appliance_id: str, description: ControlNumberDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description
        self._name = description.key.removeprefix("oven_program_")
        self._program = coordinator.programs[appliance_id]
        self._program.setdefault(self._name, description.default)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self._program[self._name] = int(last.native_value)

    @property
    def native_value(self) -> float:
        return self._program[self._name]

    async def async_set_native_value(self, value: float) -> None:
        self._program[self._name] = int(value)
        self.async_write_ha_state()
