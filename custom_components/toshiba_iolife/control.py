"""Control entity descriptions (opt-in control mode).

Nothing here is used in read-only mode: the control platforms add no entities unless the
client was created with control enabled. Entities marked `heating` (cooking programs, rice
cooker timer) are only created when heating is allowed too.

Every command here is untested by me. The AC's power, mode, target temperature, fan, swing, eco
and purifier frames match what meitetu/Custom_Iolife_controller tested on a RAS-G221E8P.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import time
from typing import Any

from homeassistant.components.button import ButtonEntityDescription
from homeassistant.components.number import NumberEntityDescription, NumberMode
from homeassistant.components.select import SelectEntityDescription
from homeassistant.components.switch import SwitchEntityDescription
from homeassistant.components.time import TimeEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.util import dt as dt_util

from .decoders import ac, bf, ca, db, ea, t51
from .decoders.common import Command

UNIQUE_INFIX = "control"


@dataclass(frozen=True, kw_only=True)
class ControlSwitchDescription(SwitchEntityDescription):
    is_on: Callable[[Any], bool | None]
    command: Callable[[Any, bool], Command]
    heating: bool = False


@dataclass(frozen=True, kw_only=True)
class ControlSelectDescription(SelectEntityDescription):
    current: Callable[[Any], str | None]
    command: Callable[[Any, str], Command]
    heating: bool = False


@dataclass(frozen=True, kw_only=True)
class ControlNumberDescription(NumberEntityDescription):
    # value from the status, or None for a local value (part of a program sent by a button).
    value: Callable[[Any], float | None] | None = None
    command: Callable[[Any, int], Command] | None = None
    default: int = 0
    heating: bool = False


@dataclass(frozen=True, kw_only=True)
class ControlButtonDescription(ButtonEntityDescription):
    # Called with the status and this appliance's local program values.
    command: Callable[[Any, dict[str, int]], Command]
    heating: bool = False


@dataclass(frozen=True, kw_only=True)
class ControlTimeDescription(TimeEntityDescription):
    value: Callable[[Any], time | None]
    command: Callable[[Any, time], Command]
    heating: bool = False


def _time(hour: int | None, minute: int | None) -> time | None:
    return None if hour is None or minute is None else time(hour, minute)


# --- Washers (0xDB drum washer-dryer, 0xDA top-load) -----------------------------------------

# Switch name -> status attribute.
_WASHER_FLAG_ATTR = {"child_lock": "lock"}
_WASHER_ENABLED = ("child_lock", "buzzer")


def _washer(device_type: int) -> dict[Platform, tuple]:
    flags = db.DA_SETTING_FLAGS if device_type == 0xDA else db.DB_SETTING_FLAGS
    courses = [n for c, n in (db.DA_PROGRAM if device_type == 0xDA else db.PROGRAM).items() if c]
    courses = list(dict.fromkeys(courses))

    def switch(name: str) -> ControlSwitchDescription:
        attr = _WASHER_FLAG_ATTR.get(name, name)
        return ControlSwitchDescription(
            key=f"washer_{name}", entity_registry_enabled_default=name in _WASHER_ENABLED,
            entity_category=EntityCategory.CONFIG,
            is_on=lambda s, a=attr: getattr(s, a),
            command=lambda s, on, n=name: db.set_flag(s, n, on, device_type))

    def button(key: str, name: str) -> ControlButtonDescription:
        return ControlButtonDescription(key=key, command=lambda s, _p, n=name: db.command(s, n, device_type))

    def adjust(name: str, top: int) -> ControlNumberDescription:
        return ControlNumberDescription(
            key=f"washer_{name}", native_min_value=0, native_max_value=top, native_step=1,
            mode=NumberMode.BOX, entity_category=EntityCategory.CONFIG, entity_registry_enabled_default=False,
            value=lambda s, n=name: getattr(s, n), command=lambda s, v, n=name: db.set_adjust(s, n, v, device_type))

    return {
        Platform.SWITCH: tuple(switch(n) for n in flags),
        Platform.SELECT: (
            ControlSelectDescription(
                key="washer_mode", options=list(db.MODE_CODES),
                current=lambda s: s.mode if s.mode in db.MODE_CODES else None,
                command=lambda s, o: db.set_mode(s, o, device_type)),
            ControlSelectDescription(
                key="washer_course", options=courses,
                current=lambda s: (db.DA_PROGRAM if device_type == 0xDA else db.PROGRAM).get(s.program_raw)
                if s.program_raw else None,
                command=lambda s, o: db.set_course(s, o, device_type)),
            ControlSelectDescription(
                key="washer_default_dry", options=list(db.DEFAULT_DRY_CODES),
                entity_category=EntityCategory.CONFIG, entity_registry_enabled_default=False,
                current=lambda s: s.default_dry if s.default_dry in db.DEFAULT_DRY_CODES else None,
                command=lambda s, o: db.set_default_dry(s, o, device_type)),
        ),
        Platform.NUMBER: (adjust("dry_finish_adjust", 7), adjust("spin_rotate_adjust", 3)),
        Platform.BUTTON: (
            button("washer_start", "reservation_start"),
            button("washer_pause", "temporary_stop"),
            button("washer_cancel_timer", "reservation_cancel"),
            button("washer_finish", "finish"),
        ),
        Platform.TIME: (
            ControlTimeDescription(
                key="washer_timer_end",
                value=lambda s: _time(s.finish_hour, s.finish_minute),
                command=lambda s, t: db.set_timer(s, t.hour, t.minute, device_type)),
        ),
    }


# --- Air conditioner (0xAC) ------------------------------------------------------------------

_AC_ENABLED = ("eco", "purifier")


def _ac_switch_state(name: str) -> Callable[[ac.AcStatus], bool | None]:
    flag = ac.SWITCHES[name][1]
    if flag in ("eco", "purifier"):
        return lambda s: getattr(s, flag)
    return lambda s: s.flags.get(flag)


_AC: dict[Platform, tuple] = {
    Platform.CLIMATE: ("air_conditioner",),
    Platform.SWITCH: tuple(
        ControlSwitchDescription(
            key=f"ac_{name}", entity_registry_enabled_default=name in _AC_ENABLED,
            is_on=_ac_switch_state(name), command=lambda _s, on, n=name: ac.switch(n, on))
        for name in ac.SWITCHES),
    Platform.NUMBER: (
        ControlNumberDescription(
            key="ac_target_humidity", native_min_value=0, native_max_value=100, native_step=1,
            native_unit_of_measurement="%", mode=NumberMode.BOX, entity_registry_enabled_default=False,
            value=lambda s: s.target_humidity, command=lambda _s, v: ac.target_humidity(v)),
    ),
    Platform.BUTTON: (
        ControlButtonDescription(key="ac_filter_reset", entity_category=EntityCategory.CONFIG,
                                 entity_registry_enabled_default=False,
                                 command=lambda _s, _p: ac.filter_reset()),
    ),
}


# --- Refrigerator (0xCA) ---------------------------------------------------------------------

_FRIDGE_DISABLED = ("demo_mode", "auto_open_door", "force_defrost", "ice_tray_cleaning")

_CA: dict[Platform, tuple] = {
    Platform.SWITCH: tuple(
        ControlSwitchDescription(
            key=f"fridge_{name}", entity_registry_enabled_default=name not in _FRIDGE_DISABLED,
            entity_category=EntityCategory.CONFIG,
            is_on=(lambda s: s.eco) if name == "eco" else (lambda s, n=name: s.flags.get(n)),
            command=lambda s, on, n=name: ca.set_setting(s, n, on))
        for name in ca.SETTINGS if name != "setting_initialization"),
    Platform.SELECT: (
        ControlSelectDescription(
            key="fridge_cooling_mode", options=list(ca.COOLING_CODES),
            current=lambda s: s.cooling if s.cooling in ca.COOLING_CODES else None,
            command=lambda _s, o: ca.set_cooling(o)),
        ControlSelectDescription(
            key="fridge_ice_making_mode", options=list(ca.ICE_MODE_CODES),
            current=lambda s: s.ice_mode if s.ice_mode in ca.ICE_MODE_CODES else None,
            command=lambda _s, o: ca.set_ice_mode(o)),
    ),
    Platform.BUTTON: (
        ControlButtonDescription(
            key="fridge_reset_settings", entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=False,
            command=lambda s, _p: ca.set_setting(s, "setting_initialization", True)),
    ),
}


# --- Microwave / steam oven (0xBF) -----------------------------------------------------------

def _oven_setting(name: str, top: int) -> ControlNumberDescription:
    return ControlNumberDescription(
        key=f"oven_{name}", native_min_value=0, native_max_value=top, native_step=1, mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG, entity_registry_enabled_default=False,
        value=lambda s: getattr(s, name), command=lambda s, v: bf.set_setting(s, name, v))


def _program(key: str, top: int, default: int = 0) -> ControlNumberDescription:
    """A local value of the cooking program; nothing is sent until the button is pressed."""
    return ControlNumberDescription(
        key=f"oven_program_{key}", native_min_value=0, native_max_value=top, native_step=1,
        mode=NumberMode.BOX, default=default, heating=True)


def _send_program(s: bf.OvenStatus, p: dict[str, int]) -> Command:
    return bf.cooking_program(
        s, menu_code=p.get("menu_code", 0x8001), recipe_number=p.get("recipe_number", 0),
        cooking_time=p.get("cooking_time", 0), temp_or_power=p.get("temp_or_power", 0),
        cooking_strength=p.get("cooking_strength", 0))


_BF: dict[Platform, tuple] = {
    Platform.NUMBER: (
        _oven_setting("screen_setting", 0x0F),
        _oven_setting("new_menu_announcement", 0x03),
        _oven_setting("finish_adjustment_memory", 0x03),
        _program("menu_code", 0xFFFE, 0x8001),
        _program("recipe_number", 0xFFFE),
        _program("cooking_time", 0xFFFE),
        _program("temp_or_power", 0xFFFE),
        _program("cooking_strength", 0xFFFE),
    ),
    Platform.BUTTON: (
        ControlButtonDescription(key="oven_send_program", command=_send_program, heating=True),
    ),
}


# --- Rice cooker (0xEA) ----------------------------------------------------------------------

_EA: dict[Platform, tuple] = {
    Platform.NUMBER: (
        ControlNumberDescription(
            key="rice_water_hardness_level", native_min_value=0, native_max_value=0x7E, native_step=1,
            mode=NumberMode.BOX, entity_category=EntityCategory.CONFIG, entity_registry_enabled_default=False,
            value=lambda s: s.water_hardness if s.water_hardness_select == "level" else None,
            command=lambda _s, v: ea.set_water_hardness_level(v)),
    ),
    Platform.TIME: (
        ControlTimeDescription(
            key="rice_cooking_end_time", heating=True,
            value=lambda s: _time(s.finish_hour, s.finish_minute) if s.state in ea.TIMED_STATES else None,
            command=lambda _s, t: ea.set_end_time(t.hour, t.minute)),
    ),
}


# --- Type 0x51 sensor ------------------------------------------------------------------------

_T51: dict[Platform, tuple] = {
    Platform.BUTTON: (
        ControlButtonDescription(key="sensor_sync_clock", entity_category=EntityCategory.CONFIG,
                                 command=lambda _s, _p: t51.set_clock(dt_util.now())),
        ControlButtonDescription(key="sensor_take_photo", entity_registry_enabled_default=False,
                                 command=lambda _s, _p: t51.take_photo()),
    ),
}

CONTROLS: dict[str, dict[Platform, tuple]] = {
    "0xDB": _washer(0xDB), "0xDA": _washer(0xDA), "0xAC": _AC, "0xCA": _CA, "0xBF": _BF, "0xEA": _EA,
    "0x51": _T51,
}
CONTROL_PLATFORMS = [Platform.BUTTON, Platform.CLIMATE, Platform.NUMBER, Platform.SELECT, Platform.SWITCH,
                     Platform.TIME]


def descriptions(type_key: str, platform: Platform, heating: bool) -> tuple:
    """Control descriptions of one platform for a type; heating ones only when allowed."""
    found = CONTROLS.get(type_key, {}).get(platform, ())
    return tuple(d for d in found if heating or not getattr(d, "heating", False))


def unique_id(appliance_id: str, key: str) -> str:
    return f"{appliance_id}_{UNIQUE_INFIX}_{key}"


def expected_unique_ids(coordinator) -> set[str]:
    """Unique IDs of every control entity the current options create (empty when read-only)."""
    if not coordinator.control_enabled:
        return set()
    out = set()
    for aid, kind in coordinator.types.items():
        for platform in CONTROL_PLATFORMS:
            for d in descriptions(kind.key, platform, coordinator.heating_enabled):
                out.add(unique_id(aid, d if isinstance(d, str) else d.key))
    return out
