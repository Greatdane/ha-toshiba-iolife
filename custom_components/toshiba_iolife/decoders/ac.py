"""Decode a Toshiba IoLIFE air conditioner (0xAC) full-state reply (body id 0xC0).

EXPERIMENTAL: not tested by us. The base layout matches the table that
meitetu/Custom_Iolife_controller verified on a RAS-G221E8P.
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


def decode(body: bytes) -> AcStatus:
    if len(body) < 17 or body[0] != 0xC0:
        raise ValueError("not a 0xAC full-state (0xC0) body")
    power = bool(body[1] & 0x01)
    outdoor = _temperature(body[14], body[15] >> 4)
    # The tested unit sends 0x32 (0.0 C) for the outdoor sensor while switched off.
    if body[14] == 0x32 and not power:
        outdoor = None
    humidity = body[10]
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
        body=bytes(body),
    )
