"""Decode a Toshiba IoLIFE rice cooker (0xEA) status body.

EXPERIMENTAL: untested, from the app's decoder tables. Times are BCD.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/EA.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import Command, byte, hour_minute, u16le

STATE = {1: "stop", 2: "error", 3: "reserved", 4: "soak", 5: "rice_cooking", 6: "steam",
         7: "keep_warm", 8: "heat_cleaning", 10: "cooking", 12: "auto_cooking", 19: "reserved_app"}
ACTIVE_STATES = {"soak", "rice_cooking", "steam", "heat_cleaning", "cooking", "auto_cooking"}
# States with a meaningful end time (cooking, or a timer set to finish later).
TIMED_STATES = ACTIVE_STATES | {"reserved", "reserved_app"}

STATE_OPTIONS = ["off", *STATE.values(), "other"]
WATER_HARDNESS_OPTIONS = ["level", "value"]
# Rice "brands" 0x13 and 0x14 use bytes 6-7 as cooking time and temperature; every other brand
# uses them as cooking method and rice hardness.
TIME_TEMPERATURE_BRANDS = (0x13, 0x14)


def query_body() -> bytes:
    return b"\x00"


def _bcd(b: int) -> int | None:
    hi, lo = b >> 4, b & 0x0F
    return None if hi > 9 or lo > 9 else hi * 10 + lo


@dataclass
class RiceCookerStatus:
    state: str
    state_raw: int
    course: int
    remaining_s: int | None
    finish_hour: int | None
    finish_minute: int | None
    keep_warm_exceeded: bool
    error: int | None
    recipe_code: int | None = 0
    rice_brand: int | None = 0
    cooking_time: int | None = None
    cooking_temperature: int | None = None
    cooking_method: int | None = None
    rice_hardness: int | None = None
    water_hardness_select: str = "level"
    water_hardness: int = 0
    soak_time: int | None = 0
    pump_time_correction_1: int = 0
    pump_time_correction_2: int = 0
    process_time_correction_1: int = 0
    process_time_correction_2: int = 0
    additional_correction_1: int = 0
    additional_correction_2: int = 0
    accepts_commands: bool | None = None
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def decode(body: bytes) -> RiceCookerStatus:
    if len(body) < 25 or body[0] != 0x00:
        raise ValueError("not a 0xEA status body")
    h, m, s = _bcd(body[22]), _bcd(body[21]), _bcd(body[20])
    valid = None not in (h, m, s) and m <= 59 and s <= 59
    remaining = h * 3600 + m * 60 + s if valid else None
    # End time: b[15] = hour, b[14] = minute; 0xFF in the hour byte means not set.
    fh, fm = hour_minute(_bcd(body[15]), _bcd(body[14]))
    brand = u16le(body, 4)
    timed = brand in TIME_TEMPERATURE_BRANDS
    by_value = bool(body[8] & 0x80)
    return RiceCookerStatus(
        state=STATE.get(body[23], "other"),
        state_raw=body[23],
        course=body[16],
        remaining_s=remaining,
        finish_hour=fh,
        finish_minute=fm,
        keep_warm_exceeded=bool(body[24] & 0x40),
        error=u16le(body, 18),
        recipe_code=u16le(body, 2),
        rice_brand=brand,
        cooking_time=byte(body[6]) if timed else None,
        cooking_temperature=byte(body[7]) if timed else None,
        cooking_method=None if timed else byte(body[6]),
        rice_hardness=None if timed else byte(body[7]),
        water_hardness_select="value" if by_value else "level",
        water_hardness=body[9] if by_value else body[8] & 0x7F,
        soak_time=byte(body[10]),
        pump_time_correction_1=body[11] & 0x0F,
        pump_time_correction_2=body[11] >> 4,
        process_time_correction_1=body[12] & 0x0F,
        process_time_correction_2=body[12] >> 4,
        additional_correction_1=body[13] & 0x0F,
        additional_correction_2=body[13] >> 4,
        accepts_commands=bool(body[25] & 0x80) if len(body) > 25 else None,
        body=bytes(body),
    )


# --- Control (opt-in, untested) ---------------------------------------------------------------
# From the app's newest rice cooker decoder: a 32-byte body. Byte 1 is the "set mode": 0x01 rice
# variety / cooking settings, 0x02 history, 0x11 water hardness, 0x21 timer end time. Bytes
# 2-3 are 0x0000 and every other byte is "no change" unless the set mode uses it.

CONTROL_LEN = 32
SET_WATER_HARDNESS, SET_END_TIME = 0x11, 0x21


def _base(set_mode: int) -> bytearray:
    b = bytearray([0xFF] * CONTROL_LEN)
    b[0], b[1], b[2], b[3] = 0x00, set_mode, 0x00, 0x00
    return b


def _to_bcd(value: int) -> int:
    return (value // 10) << 4 | value % 10


def set_water_hardness_level(level: int) -> Command:
    """Water hardness as a level (byte 8, bit 7 clear); byte 9 unused."""
    if not 0 <= level <= 0x7E:
        raise ValueError("out of range")
    b = _base(SET_WATER_HARDNESS)
    b[8] = level
    return Command(0xEA, bytes(b), f"set water hardness level {level}")


def set_end_time(hour: int, minute: int) -> Command:
    """Timer: finish cooking at hour:minute (BCD in bytes 15 / 14). HEATING: schedules cooking."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("invalid time")
    b = _base(SET_END_TIME)
    b[14], b[15] = _to_bcd(minute), _to_bcd(hour)
    return Command(0xEA, bytes(b), f"set cooking end time {hour:02d}:{minute:02d}", heating=True)
