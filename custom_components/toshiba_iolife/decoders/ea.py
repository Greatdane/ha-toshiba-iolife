"""Decode a Toshiba IoLIFE rice cooker (0xEA) status body.

EXPERIMENTAL: untested, from the app's decoder tables. Times are BCD.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/EA.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

STATE = {1: "stop", 2: "error", 3: "reserved", 4: "soak", 5: "rice_cooking", 6: "steam",
         7: "keep_warm", 8: "heat_cleaning", 10: "cooking", 12: "auto_cooking", 19: "reserved_app"}
ACTIVE_STATES = {"soak", "rice_cooking", "steam", "heat_cleaning", "cooking", "auto_cooking"}
# States with a meaningful end time (cooking, or a timer set to finish later).
TIMED_STATES = ACTIVE_STATES | {"reserved", "reserved_app"}

STATE_OPTIONS = ["off", *STATE.values(), "other"]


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
    error: int
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def decode(body: bytes) -> RiceCookerStatus:
    if len(body) < 25 or body[0] != 0x00:
        raise ValueError("not a 0xEA status body")
    h, m, s = _bcd(body[22]), _bcd(body[21]), _bcd(body[20])
    remaining = None if None in (h, m, s) else h * 3600 + m * 60 + s
    # End time: b[15] = hour, b[14] = minute; 0xFF in the hour byte means not set.
    fh, fm = (None, None) if body[15] == 0xFF else (_bcd(body[15]), _bcd(body[14]))
    return RiceCookerStatus(
        state=STATE.get(body[23], "other"),
        state_raw=body[23],
        course=body[16],
        remaining_s=remaining,
        finish_hour=fh,
        finish_minute=fm,
        keep_warm_exceeded=bool(body[24] & 0x40),
        error=body[18] | (body[19] << 8),
        body=bytes(body),
    )
