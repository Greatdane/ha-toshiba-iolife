"""Decode a Toshiba IoLIFE type 0x51 (battery sensor with camera trigger) base body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables; the exact product is unknown.
The app queries it with body 00 (its default "base" function type). Temperature and light
are raw values: the app shows them without a scale.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/51.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BATTERY = {0x01: "normal", 0x02: "low", 0x04: "replace", 0x08: "high", 0x10: "high_exception",
           0x20: "low_exception"}
BATTERY_OPTIONS = [*BATTERY.values(), "other"]


def query_body() -> bytes:
    return b"\x00"


@dataclass
class SensorStatus:
    battery: str
    battery_raw: int
    temperature_raw: int
    light_raw: int
    body: bytes = field(repr=False, default=b"")

    @property
    def state(self) -> str:
        return self.battery


def decode(body: bytes) -> SensorStatus:
    if len(body) < 12 or body[0] != 0x00:
        raise ValueError("not a 0x51 base body")
    return SensorStatus(
        battery=BATTERY.get(body[11], "other"),
        battery_raw=body[11],
        temperature_raw=body[7] | (body[8] << 8),
        light_raw=body[9] | (body[10] << 8),
        body=bytes(body),
    )
