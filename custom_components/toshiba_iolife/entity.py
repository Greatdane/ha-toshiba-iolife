"""Base entity for Toshiba IoLIFE appliances."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .control import unique_id
from .coordinator import ApplianceState, IoLifeCoordinator
from .decoders.common import Command


class IoLifeEntity(CoordinatorEntity[IoLifeCoordinator]):
    _attr_has_entity_name = True
    # Entities that only make sense while the appliance is on.
    needs_status = True

    def __init__(self, coordinator: IoLifeCoordinator, appliance_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.appliance_id = appliance_id
        appliance = coordinator.appliances[appliance_id]
        self._attr_unique_id = f"{appliance_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, appliance_id)},
            manufacturer=MANUFACTURER,
            model=appliance.model,
            name=appliance.name,
        )

    @property
    def appliance_state(self) -> ApplianceState:
        return self.coordinator.data[self.appliance_id]

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if self.needs_status:
            return self.appliance_state.status is not None
        return True


class IoLifeControlEntity(IoLifeEntity):
    """Base of every control entity (opt-in control mode only, air conditioner only). Not tested by me."""

    _unrecorded_attributes = frozenset({"untested_control"})

    def __init__(self, coordinator: IoLifeCoordinator, appliance_id: str, key: str) -> None:
        super().__init__(coordinator, appliance_id, key)
        self._attr_unique_id = unique_id(appliance_id, key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"untested_control": True}

    @property
    def status(self) -> Any:
        return self.appliance_state.status

    async def _send(self, command: Command) -> None:
        await self.coordinator.async_send_command(self.appliance_id, command)
