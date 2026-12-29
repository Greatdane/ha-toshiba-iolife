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
from .decoders import ac, bf, ca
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


def _flag(key: str, value: Callable[[Any], bool | None], device_class: BinarySensorDeviceClass | None = None,
          *, enabled: bool = False, diagnostic: bool = True) -> IoLifeBinaryDescription:
    """A setting echo or rarely useful flag; disabled by default unless `enabled`."""
    return IoLifeBinaryDescription(
        key=key, device_class=device_class, entity_registry_enabled_default=enabled,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None, value=value)


_P = BinarySensorDeviceClass.PROBLEM
_HEAT = BinarySensorDeviceClass.HEAT

# Extra washer flags from the app's tables (both washer types; all disabled by default).
_WASHER_EXTRA: tuple[IoLifeBinaryDescription, ...] = (
    _flag("ufb", lambda s: s.ufb),
    _flag("child_lock", lambda s: s.lock),
    _flag("tub_auto_clean", lambda s: s.tub_auto_clean),
    _flag("buzzer", lambda s: s.buzzer),
    _flag("rinse_mode", lambda s: s.rinse_mode),
    _flag("low_noise", lambda s: s.low_noise),
    _flag("energy_saving", lambda s: s.energy_saving),
    _flag("hot_water_fifteen", lambda s: s.hot_water_fifteen),
    _flag("fungus_protect", lambda s: s.fungus_protect),
    _flag("drain_bubble_protect", lambda s: s.drain_bubble_protect),
    _flag("tub_hot", lambda s: s.tub_hot, _HEAT),
    _flag("water_hot", lambda s: s.water_hot, _HEAT),
    _flag("water_in_tub", lambda s: s.water_in_tub, BinarySensorDeviceClass.MOISTURE),
    _flag("over_capacity", lambda s: s.over_capacity, _P),
    _flag("drain_filter_care", lambda s: s.drain_filter_care, _P),
    _flag("detergent_auto", lambda s: s.detergent_auto),
    _flag("softener_auto", lambda s: s.softener_auto),
)


def _ac(key: str, device_class: BinarySensorDeviceClass | None = None) -> IoLifeBinaryDescription:
    return _flag(f"ac_{key}", lambda s: s.flags[key], device_class)


def _bits(prefix: str, key: str, device_class: BinarySensorDeviceClass | None = None,
          **kwargs: Any) -> IoLifeBinaryDescription:
    return _flag(f"{prefix}{key}", lambda s: s.flags[key], device_class, **kwargs)


BINARY_SENSORS: dict[str, tuple[IoLifeBinaryDescription, ...]] = {
    "0xDB": _WASHER + _WASHER_EXTRA + (_flag("moisturized_fine_finish", lambda s: s.moisturized_fine_finish),),
    "0xDA": _WASHER + _WASHER_EXTRA + (_flag("rinse_once", lambda s: s.rinse_once),),
    "0xAC": (
        IoLifeBinaryDescription(key="power", device_class=BinarySensorDeviceClass.POWER,
                                value=lambda s: s.power),
        IoLifeBinaryDescription(key="filter", device_class=BinarySensorDeviceClass.PROBLEM,
                                entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.filter_clean),
        _flag("eco", lambda s: s.eco),
        _flag("on_timer", lambda s: s.on_timer),
        _flag("off_timer", lambda s: s.off_timer),
        *(_ac(k, _P if k == "filter_full" else None) for k in ac.FLAGS),
    ),
    "0xCA": (
        _door("fridge_door", lambda s: s.fridge_door_open),
        _door("freezer_door", lambda s: s.freezer_door_open),
        _door("ice_door", lambda s: s.ice_door_open),
        _door("vegetable_door", lambda s: s.vegetable_door_open),
        _flag("eco", lambda s: s.eco),
        *(_bits("fridge_", k) for k in ca.FLAGS),
    ),
    "0xBF": (
        _running(lambda s: s.running),
        _door("door", lambda s: s.door_open),
        IoLifeBinaryDescription(key="water_supply", device_class=BinarySensorDeviceClass.PROBLEM,
                                value=lambda s: s.water_supply_needed),
        _bits("oven_", "caution_high_temperature", _HEAT, enabled=True, diagnostic=False),
        _bits("oven_", "caution_cooling", enabled=True, diagnostic=False),
        *(_bits("oven_", k) for k in bf.FLAGS if not k.startswith("caution_")),
    ),
    "0xEA": (
        _running(lambda s: s.running),
        IoLifeBinaryDescription(key="keep_warm_exceeded", device_class=BinarySensorDeviceClass.PROBLEM,
                                entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.keep_warm_exceeded),
        _flag("accepts_commands", lambda s: s.accepts_commands),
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
