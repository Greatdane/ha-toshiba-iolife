"""Sensors for Toshiba IoLIFE appliances (read-only).

Only the 0xDB drum washer is tested; every other type is experimental.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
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
        value=lambda s: (None if s.remaining_s is None else math.ceil(s.remaining_s / 60)) if s.running else 0),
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

def _raw(key: str, value: Callable[[Any], Any], *, unit: str | None = None,
         measurement: bool = False) -> IoLifeSensorDescription:
    """A raw or rarely useful value: diagnostic and disabled by default."""
    return IoLifeSensorDescription(
        key=key, entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False,
        native_unit_of_measurement=unit, state_class=SensorStateClass.MEASUREMENT if measurement else None,
        value=value)


def _enum(key: str, options: list[str], value: Callable[[Any], Any]) -> IoLifeSensorDescription:
    """A coded value with a known list of names: diagnostic and disabled by default."""
    return IoLifeSensorDescription(
        key=key, device_class=SensorDeviceClass.ENUM, options=options,
        entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False, value=value)


def _setting_minutes(key: str, value: Callable[[Any], Any]) -> IoLifeSensorDescription:
    return IoLifeSensorDescription(
        key=key, device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.MINUTES,
        entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False, value=value)


def _local(when: datetime | None) -> datetime | None:
    """Attach Home Assistant's time zone to a wall-clock time reported by an appliance."""
    return None if when is None else when.replace(tzinfo=dt_util.get_default_time_zone())


def _stages(stages: list[str]) -> str:
    return ", ".join(stages) if stages else "none"


# Extra washer fields from the app's tables (both washer types; all disabled by default).
_WASHER_EXTRA: tuple[IoLifeSensorDescription, ...] = (
    _raw("course_code", lambda s: s.program_raw),
    _enum("washer_command", db.COMMAND_OPTIONS, lambda s: s.command),
    _enum("machine_status", db.MACHINE_STATUS_OPTIONS, lambda s: s.machine_status_name),
    _raw("washer_clock", lambda s: s.clock),
    _setting_minutes("wash_time_setting", lambda s: s.wash_time_min),
    _raw("rinse_setting_raw", lambda s: s.rinse_raw),
    _raw("spin_setting_raw", lambda s: s.spin_time_raw),
    _raw("dry_setting_raw", lambda s: s.dry_raw),
    _enum("wash_rinse", db.WASH_RINSE_OPTIONS, lambda s: s.wash_rinse),
    _raw("water_temperature_setting_raw", lambda s: s.temperature_raw),
    _raw("dry_finish_adjust_raw", lambda s: s.dry_finish_adjust),
    _raw("spin_speed_adjust_raw", lambda s: s.spin_rotate_adjust),
    _enum("default_dry", db.DEFAULT_DRY_OPTIONS, lambda s: s.default_dry),
    _raw("app_course_number", lambda s: s.app_course_number),
    _raw("reservation_mode_raw", lambda s: s.reservation_mode),
    _raw("op_wash_time_raw", lambda s: s.op_wash_time),
    _raw("op_wash_rinses_raw", lambda s: s.op_wash_rinses),
    _raw("op_wash_spin_time_raw", lambda s: s.op_wash_spin_time),
    _raw("op_wash_dry_time_raw", lambda s: s.op_wash_dry_time),
    _raw("op_wash_dry_rinses_raw", lambda s: s.op_wash_dry_rinses),
    _raw("op_wash_dry_spin_time_raw", lambda s: s.op_wash_dry_spin_time),
    _raw("op_wash_dry_dry_set_raw", lambda s: s.op_wash_dry_dry_set),
    _raw("op_dry_dry_set_raw", lambda s: s.op_dry_dry_set),
    _raw("detergent_level_raw", lambda s: s.detergent_level),
    _raw("detergent_level_note_raw", lambda s: s.detergent_level_note),
    _raw("softener_level_raw", lambda s: s.softener_level),
    _raw("softener_level_note_raw", lambda s: s.softener_level_note),
    _raw("detergent_name_raw", lambda s: s.detergent_name),
    _raw("softener_name_raw", lambda s: s.softener_name),
    _raw("detergent_amount_raw", lambda s: s.detergent_amount),
    _raw("softener_amount_raw", lambda s: s.softener_amount),
    _raw("stages_at_start", lambda s: _stages(s.stages_at_start)),
    _raw("reservation_earliest_hour", lambda s: s.reservation_earliest_hour),
    _raw("reservation_earliest_minute_raw", lambda s: s.reservation_earliest_min_code),
    _raw("reservation_latest_hour", lambda s: s.reservation_latest_hour),
    _raw("reservation_latest_minute_raw", lambda s: s.reservation_latest_min_code),
)

# Top-load washer: same fields, its own (longer) course table, plus the sub-model number.
_TOP_LOAD_SENSORS: tuple[IoLifeSensorDescription, ...] = tuple(
    replace(d, options=db.DA_PROGRAM_OPTIONS, value=lambda s: db.DA_PROGRAM.get(s.program_raw, "other"))
    if d.key == "course" else d for d in _WASHER_SENSORS
) + _WASHER_EXTRA + (_raw("sub_model_raw", lambda s: s.sub_model),)


def _ac_value(key: str) -> IoLifeSensorDescription:
    return _raw(f"ac_{key}", lambda s: s.values[key])


def _oven(key: str, attr: str) -> IoLifeSensorDescription:
    return _raw(key, lambda s: getattr(s, attr))


SENSORS: dict[str, tuple[IoLifeSensorDescription, ...]] = {
    "0xDB": _WASHER_SENSORS + _WASHER_EXTRA,
    "0xDA": _TOP_LOAD_SENSORS,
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
        IoLifeSensorDescription(
            key="target_humidity", device_class=SensorDeviceClass.HUMIDITY,
            native_unit_of_measurement=PERCENTAGE, entity_registry_enabled_default=False,
            value=lambda s: s.target_humidity),
        _enum("ac_real_mode", ac.REAL_MODE_OPTIONS, lambda s: s.real_mode),
        _setting_minutes("on_timer_time", lambda s: s.on_timer_min),
        _setting_minutes("off_timer_time", lambda s: s.off_timer_min),
        *(_ac_value(k) for k in ac.FIELDS),
    ),
    "0xCA": (
        _temp("room_temperature", lambda s: s.room_temperature),
        IoLifeSensorDescription(
            key="ice_maker", device_class=SensorDeviceClass.ENUM, options=ca.ICE_MAKING_OPTIONS,
            value=lambda s: s.ice_making),
        _error(lambda s: s.error),
        _enum("ice_making_mode", ca.ICE_MODE_OPTIONS, lambda s: s.ice_mode),
        _raw("fridge_setting_raw", lambda s: s.fridge_setting),
        _raw("freezer_setting_raw", lambda s: s.freezer_setting),
        _raw("power_raw", lambda s: s.power_raw, measurement=True),
        _raw("daily_energy_raw", lambda s: s.daily_energy_raw, measurement=True),
        _raw("fridge_timer_raw", lambda s: s.timer_raw),
    ),
    "0xBF": (
        IoLifeSensorDescription(
            key="remaining_time", device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.SECONDS, value=lambda s: s.remaining_s),
        _error(lambda s: s.error),
        _oven("menu_code", "menu_code"),
        _oven("recipe_number", "recipe_number"),
        _oven("process_number", "process_number"),
        _oven("cooking_time_1_raw", "cooking_time_1"),
        _oven("cooking_time_2_raw", "cooking_time_2"),
        _oven("temp_or_power_1_raw", "temp_or_power_1"),
        _oven("temp_or_power_2_raw", "temp_or_power_2"),
        _oven("cooking_strength_raw", "cooking_strength"),
        _oven("screen_setting_raw", "screen_setting"),
        _oven("new_menu_announcement_raw", "new_menu_announcement"),
        _oven("finish_adjustment_memory_raw", "finish_adjustment_memory"),
        _oven("screen_type_raw", "screen_type"),
        _oven("screen_level_raw", "screen_level"),
        _oven("lcd_brightness_raw", "lcd_brightness"),
        _oven("screen_background_raw", "screen_background"),
    ),
    "0xEA": (
        IoLifeSensorDescription(
            key="remaining_time", device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.MINUTES, value=lambda s: _minutes(s.remaining_s)),
        IoLifeSensorDescription(
            key="finish_time", device_class=SensorDeviceClass.TIMESTAMP,
            value=lambda s: _clock(s.finish_hour, s.finish_minute) if s.state in ea.TIMED_STATES else None),
        _error(lambda s: s.error),
        _raw("course_code", lambda s: s.course),
        _raw("recipe_code", lambda s: s.recipe_code),
        _raw("rice_brand_raw", lambda s: s.rice_brand),
        _raw("cooking_time_setting_raw", lambda s: s.cooking_time),
        _raw("cooking_temperature_setting_raw", lambda s: s.cooking_temperature),
        _raw("cooking_method_raw", lambda s: s.cooking_method),
        _raw("rice_hardness_raw", lambda s: s.rice_hardness),
        _enum("water_hardness_input", ea.WATER_HARDNESS_OPTIONS, lambda s: s.water_hardness_select),
        _raw("water_hardness_raw", lambda s: s.water_hardness),
        _raw("soak_time_raw", lambda s: s.soak_time),
        _raw("pump_time_correction_1_raw", lambda s: s.pump_time_correction_1),
        _raw("pump_time_correction_2_raw", lambda s: s.pump_time_correction_2),
        _raw("process_time_correction_1_raw", lambda s: s.process_time_correction_1),
        _raw("process_time_correction_2_raw", lambda s: s.process_time_correction_2),
        _raw("additional_correction_1_raw", lambda s: s.additional_correction_1),
        _raw("additional_correction_2_raw", lambda s: s.additional_correction_2),
    ),
    "0x51": (
        IoLifeSensorDescription(
            key="temperature_raw", entity_category=EntityCategory.DIAGNOSTIC,
            state_class=SensorStateClass.MEASUREMENT, value=lambda s: s.temperature_raw),
        IoLifeSensorDescription(
            key="light_raw", entity_category=EntityCategory.DIAGNOSTIC,
            state_class=SensorStateClass.MEASUREMENT, value=lambda s: s.light_raw),
        IoLifeSensorDescription(
            key="device_clock", device_class=SensorDeviceClass.TIMESTAMP,
            entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False,
            value=lambda s: _local(s.clock)),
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
