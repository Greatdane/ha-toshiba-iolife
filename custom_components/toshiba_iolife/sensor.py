"""Sensors for Toshiba IoLIFE appliances (read-only).

Only the 0xDB drum washer is tested; every other type is experimental.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import IoLifeConfigEntry
from .decoders import ac, bf, ca, db, ea, t51
from .entity import IoLifeEntity

PARALLEL_UPDATES = 0


def _clock(hour: int | None, minute: int | None) -> datetime | None:
    """Next occurrence of a wall-clock time reported by the appliance."""
    if hour is None or minute is None or hour > 23 or minute > 59:
        return None
    now = dt_util.now()
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if at < now - timedelta(hours=1):
        at += timedelta(days=1)
    return at


def _washer_finish(s: db.WasherStatus) -> datetime | None:
    return _clock(s.finish_hour, s.finish_minute) if s.running else None


def _minutes(seconds: int | None) -> int | None:
    return None if seconds is None else math.ceil(seconds / 60)


@dataclass(frozen=True, kw_only=True)
class IoLifeSensorDescription(SensorEntityDescription):
    value: Callable[[Any], Any]


@dataclass(frozen=True, kw_only=True)
class IoLifeMainDescription(SensorEntityDescription):
    """The main (state) entity of a type; it carries the raw body and experimental flag."""

    value: Callable[[Any], str]
    # State shown when the cloud reports the appliance as off (errorCode 1307); None -> unavailable.
    offline_value: str | None = None
    attrs: Callable[[Any], dict[str, Any]] = field(default=lambda s: {})


def _temp(key: str, value: Callable[[Any], Any]) -> IoLifeSensorDescription:
    return IoLifeSensorDescription(
        key=key, device_class=SensorDeviceClass.TEMPERATURE, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS, value=value)


def _error(value: Callable[[Any], Any]) -> IoLifeSensorDescription:
    return IoLifeSensorDescription(key="error_code", entity_category=EntityCategory.DIAGNOSTIC, value=value)


_WASHER_MAIN = IoLifeMainDescription(
    key="state", device_class=SensorDeviceClass.ENUM, options=db.STATE_OPTIONS,
    value=lambda s: s.state, offline_value="off",
    attrs=lambda s: {"state_code": s.state_raw, "stages_pending": s.stages_pending,
                     "machine_status": s.machine_status, "raw": s.body.hex()})

_WASHER_SENSORS: tuple[IoLifeSensorDescription, ...] = (
    IoLifeSensorDescription(
        key="stage", device_class=SensorDeviceClass.ENUM,
        options=[*db.STAGES.values(), "none"], value=lambda s: s.stage or "none"),
    IoLifeSensorDescription(
        key="remaining_time", device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda s: math.ceil(s.remaining_s / 60) if s.running else 0),
    IoLifeSensorDescription(
        key="finish_time", device_class=SensorDeviceClass.TIMESTAMP, value=_washer_finish),
    IoLifeSensorDescription(
        key="course", device_class=SensorDeviceClass.ENUM, options=db.PROGRAM_OPTIONS,
        value=lambda s: s.program),
    IoLifeSensorDescription(
        key="mode", device_class=SensorDeviceClass.ENUM, options=db.MODE_OPTIONS, value=lambda s: s.mode),
    _error(lambda s: s.error),
)

MAIN: dict[str, IoLifeMainDescription] = {
    "0xDB": _WASHER_MAIN,
    # Top-load washer: same layout as 0xDB; its course table is longer, so add the raw course code.
    "0xDA": IoLifeMainDescription(
        key="state", device_class=SensorDeviceClass.ENUM, options=db.STATE_OPTIONS,
        value=lambda s: s.state, offline_value="off",
        attrs=lambda s: {**_WASHER_MAIN.attrs(s), "course_code": s.body[3]}),
    "0xAC": IoLifeMainDescription(
        key="ac_mode", device_class=SensorDeviceClass.ENUM, options=ac.STATE_OPTIONS,
        value=lambda s: s.state,
        attrs=lambda s: {"mode_code": s.mode_raw, "fan_code": s.fan_raw, "eco": s.eco,
                         "purifier": s.purifier}),
    "0xCA": IoLifeMainDescription(
        key="cooling_mode", device_class=SensorDeviceClass.ENUM, options=ca.COOLING_OPTIONS,
        value=lambda s: s.cooling,
        attrs=lambda s: {"cooling_code": s.cooling_raw, "fridge_setting": s.fridge_setting,
                         "freezer_setting": s.freezer_setting, "eco": s.eco}),
    "0xBF": IoLifeMainDescription(
        key="oven_state", device_class=SensorDeviceClass.ENUM, options=bf.STATE_OPTIONS,
        value=lambda s: s.state, offline_value="off",
        attrs=lambda s: {"state_code": s.state_raw, "menu_code": s.menu_code,
                         "high_temperature": s.high_temperature}),
    "0xEA": IoLifeMainDescription(
        key="rice_cooker_state", device_class=SensorDeviceClass.ENUM, options=ea.STATE_OPTIONS,
        value=lambda s: s.state, offline_value="off",
        attrs=lambda s: {"state_code": s.state_raw, "course_code": s.course}),
    "0x51": IoLifeMainDescription(
        key="battery_status", device_class=SensorDeviceClass.ENUM, options=t51.BATTERY_OPTIONS,
        value=lambda s: s.battery, attrs=lambda s: {"battery_code": s.battery_raw}),
}

SENSORS: dict[str, tuple[IoLifeSensorDescription, ...]] = {
    "0xDB": _WASHER_SENSORS,
    "0xDA": _WASHER_SENSORS,
    "0xAC": (
        _temp("target_temperature", lambda s: s.target_temperature),
        _temp("indoor_temperature", lambda s: s.indoor_temperature),
        _temp("outdoor_temperature", lambda s: s.outdoor_temperature),
        IoLifeSensorDescription(
            key="indoor_humidity", device_class=SensorDeviceClass.HUMIDITY,
            state_class=SensorStateClass.MEASUREMENT, native_unit_of_measurement=PERCENTAGE,
            value=lambda s: s.indoor_humidity),
        IoLifeSensorDescription(
            key="fan_speed", device_class=SensorDeviceClass.ENUM, options=ac.FAN_OPTIONS,
            value=lambda s: s.fan_speed),
        _error(lambda s: s.error),
    ),
    "0xCA": (
        _temp("room_temperature", lambda s: s.room_temperature),
        IoLifeSensorDescription(
            key="ice_maker", device_class=SensorDeviceClass.ENUM, options=ca.ICE_MAKING_OPTIONS,
            value=lambda s: s.ice_making),
        _error(lambda s: s.error),
    ),
    "0xBF": (
        IoLifeSensorDescription(
            key="remaining_time", device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.SECONDS, value=lambda s: s.remaining_s),
        _error(lambda s: s.error),
    ),
    "0xEA": (
        IoLifeSensorDescription(
            key="remaining_time", device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.MINUTES, value=lambda s: _minutes(s.remaining_s)),
        IoLifeSensorDescription(
            key="finish_time", device_class=SensorDeviceClass.TIMESTAMP,
            value=lambda s: _clock(s.finish_hour, s.finish_minute) if s.state in ea.TIMED_STATES else None),
        _error(lambda s: s.error),
    ),
    "0x51": (
        IoLifeSensorDescription(
            key="temperature_raw", entity_category=EntityCategory.DIAGNOSTIC,
            state_class=SensorStateClass.MEASUREMENT, value=lambda s: s.temperature_raw),
        IoLifeSensorDescription(
            key="light_raw", entity_category=EntityCategory.DIAGNOSTIC,
            state_class=SensorStateClass.MEASUREMENT, value=lambda s: s.light_raw),
    ),
}


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    for aid, kind in coordinator.types.items():
        entities.append(IoLifeMainSensor(coordinator, aid, MAIN[kind.key]))
        entities += [IoLifeSensor(coordinator, aid, d) for d in SENSORS[kind.key]]
    async_add_entities(entities)


class IoLifeMainSensor(IoLifeEntity, SensorEntity):
    """Main state of an appliance, e.g. the washer's off / washing / drying / finished."""
    _unrecorded_attributes = frozenset({"raw", "stages_pending", "experimental"})

    entity_description: IoLifeMainDescription
    needs_status = False

    def __init__(self, coordinator, appliance_id: str, description: IoLifeMainDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description
        self._experimental = coordinator.types[appliance_id].experimental

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        st = self.appliance_state
        return st.status is not None or (st.offline and self.entity_description.offline_value is not None)

    @property
    def native_value(self) -> str | None:
        s = self.appliance_state.status
        return self.entity_description.offline_value if s is None else self.entity_description.value(s)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self.appliance_state.status
        attrs: dict[str, Any] = {}
        if self._experimental:
            attrs["experimental"] = True
        if s is not None:
            attrs |= self.entity_description.attrs(s)
            attrs.setdefault("raw", s.body.hex())
        return attrs


class IoLifeSensor(IoLifeEntity, SensorEntity):
    entity_description: IoLifeSensorDescription

    def __init__(self, coordinator, appliance_id: str, description: IoLifeSensorDescription) -> None:
        super().__init__(coordinator, appliance_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        s = self.appliance_state.status
        return None if s is None else self.entity_description.value(s)
