"""Binary sensors for Toshiba IoLIFE appliances (read-only).

Only the 0xDB drum washer is tested; every other type is experimental.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import IoLifeConfigEntry
from .entity import IoLifeEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class IoLifeBinaryDescription(BinarySensorEntityDescription):
    value: Callable[[Any], bool]


def _door(key: str, value: Callable[[Any], bool]) -> IoLifeBinaryDescription:
    return IoLifeBinaryDescription(key=key, device_class=BinarySensorDeviceClass.DOOR, value=value)


def _running(value: Callable[[Any], bool]) -> IoLifeBinaryDescription:
    return IoLifeBinaryDescription(key="running", device_class=BinarySensorDeviceClass.RUNNING, value=value)


_WASHER: tuple[IoLifeBinaryDescription, ...] = (
    _running(lambda s: s.running),
    _door("door", lambda s: s.door_open),
    IoLifeBinaryDescription(key="remaining_recalculating", entity_category=EntityCategory.DIAGNOSTIC,
                            value=lambda s: s.remaining_recalculating),
    IoLifeBinaryDescription(key="drain_filter", device_class=BinarySensorDeviceClass.PROBLEM,
                            entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.drain_filter_clean),
    IoLifeBinaryDescription(key="dryer_filter", device_class=BinarySensorDeviceClass.PROBLEM,
                            entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.dryer_filter_clean),
)

BINARY_SENSORS: dict[str, tuple[IoLifeBinaryDescription, ...]] = {
    "0xDB": _WASHER,
    "0xDA": _WASHER,
    "0xAC": (
        IoLifeBinaryDescription(key="power", device_class=BinarySensorDeviceClass.POWER,
                                value=lambda s: s.power),
        IoLifeBinaryDescription(key="filter", device_class=BinarySensorDeviceClass.PROBLEM,
                                entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.filter_clean),
    ),
    "0xCA": (
        _door("fridge_door", lambda s: s.fridge_door_open),
        _door("freezer_door", lambda s: s.freezer_door_open),
        _door("ice_door", lambda s: s.ice_door_open),
        _door("vegetable_door", lambda s: s.vegetable_door_open),
    ),
    "0xBF": (
        _running(lambda s: s.running),
        _door("door", lambda s: s.door_open),
        IoLifeBinaryDescription(key="water_supply", device_class=BinarySensorDeviceClass.PROBLEM,
                                value=lambda s: s.water_supply_needed),
    ),
    "0xEA": (
        _running(lambda s: s.running),
        IoLifeBinaryDescription(key="keep_warm_exceeded", device_class=BinarySensorDeviceClass.PROBLEM,
                                entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.keep_warm_exceeded),
    ),
    "0x51": (),
}


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(IoLifeBinarySensor(coordinator, aid, d)
                       for aid, kind in coordinator.types.items() for d in BINARY_SENSORS[kind.key])


class IoLifeBinarySensor(IoLifeEntity, BinarySensorEntity):
    entity_description: IoLifeBinaryDescription

    def __init__(self, coordinator, appliance_id: str, description: IoLifeBinaryDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        s = self.appliance_state.status
        return None if s is None else self.entity_description.value(s)
