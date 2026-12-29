"""Decode a Toshiba IoLIFE type 0x51 (battery sensor with camera trigger) base body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables; the exact product is unknown.
The app queries it with body 00 (its default "base" function type). Temperature and light
are raw values: the app shows them without a scale. Bytes 1-6 carry the device clock.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/51.md).
No Home Assistant imports.
"""

from __future__ import annotations

import datetime as dt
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
    # Device clock (local wall time, no time zone), None when the bytes are not a valid date.
    clock: dt.datetime | None = None
    body: bytes = field(repr=False, default=b"")

    @property
    def state(self) -> str:
        return self.battery


def _clock(body: bytes) -> dt.datetime | None:
    try:
        return dt.datetime(body[5] | (body[6] << 8), body[4], body[3], body[2], body[1])
    except ValueError:
        return None


def decode(body: bytes) -> SensorStatus:
    if len(body) < 12 or body[0] != 0x00:
        raise ValueError("not a 0x51 base body")
    return SensorStatus(
        battery=BATTERY.get(body[11], "other"),
        battery_raw=body[11],
        temperature_raw=body[7] | (body[8] << 8),
        light_raw=body[9] | (body[10] << 8),
        clock=_clock(body),
        body=bytes(body),
    )
