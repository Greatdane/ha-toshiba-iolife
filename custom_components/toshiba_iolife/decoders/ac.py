"""Decode a Toshiba IoLIFE air conditioner (0xAC) full-state reply (body id 0xC0).

EXPERIMENTAL: not tested by me. The base layout matches the table that
meitetu/Custom_Iolife_controller verified on a RAS-G221E8P; every other field is from the
app's tables only. Fields in bytes 17-27 are None when the reply is too short to carry them.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/AC.md).
No Home Assistant imports.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

MODE = {1: "auto", 2: "cool", 3: "dry", 4: "heat", 5: "fan", 6: "smart_dry"}
# 0x00 is "auto" in the app's table; the tested unit reports 0x66 for auto.
FAN = {0x00: "auto", 0x66: "auto", 0x50: "high", 0x3C: "mid", 0x14: "low", 0x01: "mute"}

STATE_OPTIONS = ["off", *MODE.values(), "other"]
FAN_OPTIONS = ["auto", "high", "mid", "low", "mute", "other"]
REAL_MODE_OPTIONS = ["none", *MODE.values(), "other"]


def crc8_854(data: bytes) -> int:
    """CRC-8 (Dallas/Maxim, reflected polynomial 0x8C) used inside AC bodies."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8C if crc & 1 else crc >> 1
    return crc


def query_body() -> bytes:
    """Full-state status query: 41 81 00 FF, 16 zero bytes, a random byte, CRC-8."""
    body = bytes([0x41, 0x81, 0x00, 0xFF]) + bytes(16) + bytes([random.randint(1, 254)])  # noqa: S311
    return body + bytes([crc8_854(body)])


# Single-bit flags: attribute -> (byte, mask). Bytes 24-27 only exist in long replies.
FLAGS: dict[str, tuple[int, int]] = {
    "purifier": (16, 0x02), "dry_clean": (16, 0x04), "cool_hot_sense": (16, 0x08),
    "clean_manual": (16, 0x10), "clean_auto": (16, 0x20), "ai_study": (16, 0x40),
    "high_temp_monitor": (17, 0x10), "filter_full": (17, 0x20),
    "circle_fan": (18, 0x10), "eco_power_saving": (18, 0x20),
    "energy_save": (21, 0x01), "comfort_airflow": (21, 0x10), "dash_heating": (21, 0x20),
    "timer_daily": (21, 0x40), "timer_remote": (21, 0x80),
    "quick_mode": (24, 0x01), "air_monitor": (24, 0x08),
    "radar_area_c3": (25, 0x01), "radar": (25, 0x02), "defrost": (25, 0x10), "way_out": (25, 0x20),
    "air_clean_status": (25, 0x40), "air_clean": (25, 0x80),
    "radar_area_a1": (26, 0x01), "radar_area_a2": (26, 0x02), "radar_area_a3": (26, 0x04),
    "radar_area_b1": (26, 0x08), "radar_area_b2": (26, 0x10), "radar_area_b3": (26, 0x20),
    "radar_area_c1": (26, 0x40), "radar_area_c2": (26, 0x80),
    "uvc": (27, 0x01), "weak_cool": (27, 0x02), "high_temperature_wind": (27, 0x04),
    "manual_defrost": (27, 0x08), "preheat_setting": (27, 0x10), "preheat_working": (27, 0x20),
    "swing_louver_remove": (27, 0x40), "ai_eco": (27, 0x80),
}
# Multi-bit raw values: attribute -> (byte, mask, shift).
FIELDS: dict[str, tuple[int, int, int]] = {
    "fan_percent": (3, 0x7F, 0), "swing_lr": (11, 0x0F, 0), "swing_ud": (11, 0xF0, 4),
    "rate_select": (12, 0xFF, 0), "high_temp_monitor_status": (17, 0x0F, 0),
    "no_wind_sense": (18, 0x0F, 0), "deflector_ud": (19, 0xFF, 0), "deflector_lr": (20, 0xFF, 0),
    "dehumidify": (21, 0x0E, 1), "air_monitor_status": (24, 0x06, 1),
    "new_no_wind_sense": (24, 0x30, 4), "area": (24, 0xC0, 6), "wind_radar": (25, 0x0C, 2),
}
# The app reads bytes 24-27 only from replies of at least 28 bytes.
_LONG = 28


@dataclass
class AcStatus:
    power: bool
    mode: str
    mode_raw: int
    target_temperature: float
    indoor_temperature: float | None
    outdoor_temperature: float | None
    indoor_humidity: int | None
    fan_speed: str
    fan_raw: int
    eco: bool
    purifier: bool
    filter_clean: bool
    error: int | None
    real_mode: str = "none"
    target_humidity: int | None = None
    on_timer: bool | None = None
    on_timer_min: int | None = None
    off_timer: bool | None = None
    off_timer_min: int | None = None
    flags: dict[str, bool | None] = field(default_factory=dict)
    values: dict[str, int | None] = field(default_factory=dict)
    body: bytes = field(repr=False, default=b"")

    @property
    def state(self) -> str:
        return self.mode if self.power else "off"


def _temperature(base: int, tenths: int) -> float | None:
    # Below zero the tenths digit is subtracted (as in Midea's AC protocol and meitetu's tested
    # code); the app's decoder table adds it. Deliberate deviation, untested on real hardware.
    if base == 0xFF:
        return None
    whole = (base - 50) / 2
    return round(whole - tenths / 10 if whole < 0 else whole + tenths / 10, 1)


def _available(body: bytes, i: int) -> bool:
    return i < len(body) and (i < 24 or len(body) >= _LONG)


def _timer(body: bytes, hi: int) -> tuple[bool | None, int | None]:
    """On/off timer: bit 7 of the hour byte is the switch; minutes = (hour & 0x7F) * 60 + minute."""
    if hi + 1 >= len(body):
        return None, None
    on = bool(body[hi] & 0x80)
    return on, ((body[hi] & 0x7F) * 60 + body[hi + 1]) if on else None


def decode(body: bytes) -> AcStatus:
    if len(body) < 17 or body[0] != 0xC0:
        raise ValueError("not a 0xAC full-state (0xC0) body")
    power = bool(body[1] & 0x01)
    outdoor = _temperature(body[14], body[15] >> 4)
    # The tested unit sends 0x32 (0.0 C) for the outdoor sensor while switched off.
    if body[14] == 0x32 and not power:
        outdoor = None
    humidity = body[10]
    on_timer, on_min = _timer(body, 5)
    off_timer, off_min = _timer(body, 7)
    real = body[2] & 0x0F
    return AcStatus(
        power=power,
        mode=MODE.get(body[2] >> 4, "other"),
        mode_raw=body[2],
        target_temperature=(body[4] & 0x7F) / 2,
        indoor_temperature=_temperature(body[13], body[15] & 0x0F),
        outdoor_temperature=outdoor,
        indoor_humidity=humidity if 0 < humidity <= 100 else None,
        fan_speed=FAN.get(body[3] & 0x7F, "other"),
        fan_raw=body[3] & 0x7F,
        eco=bool(body[16] & 0x01),
        purifier=bool(body[16] & 0x02),
        filter_clean=bool(body[16] & 0x80),
        error=body[23] if len(body) > 23 else None,
        real_mode="none" if real == 0 else MODE.get(real, "other"),
        target_humidity=body[9] if 0 < body[9] <= 100 else None,
        on_timer=on_timer,
        on_timer_min=on_min,
        off_timer=off_timer,
        off_timer_min=off_min,
        flags={k: bool(body[i] & m) if _available(body, i) else None for k, (i, m) in FLAGS.items()},
        values={k: (body[i] & m) >> s if _available(body, i) else None for k, (i, m, s) in FIELDS.items()},
        body=bytes(body),
    )
