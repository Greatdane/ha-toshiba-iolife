"""Decode a Toshiba IoLIFE microwave / steam oven range (0xBF) status body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables. The unit of the remaining time
is not stated in the tables; seconds is our assumption.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/BF.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Cooking state, b[19] bits 2-4. 0 has no name in the app; we call it idle.
STATE = {0: "idle", 1: "finished", 3: "error", 4: "cooking", 5: "cooking", 7: "process_finished"}
ACTIVE_STATES = {"cooking", "paused"}

STATE_OPTIONS = ["off", "idle", "cooking", "paused", "process_finished", "finished", "error", "other"]


def query_body() -> bytes:
    return b"\x00"


@dataclass
class OvenStatus:
    state: str
    state_raw: int
    menu_code: int
    door_open: bool
    water_supply_needed: bool
    high_temperature: bool
    remaining_s: int
    error: int
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def decode(body: bytes) -> OvenStatus:
    if len(body) < 24 or body[0] != 0x00:
        raise ValueError("not a 0xBF status body")
    raw = (body[19] >> 2) & 0x07
    state = STATE.get(raw, "other")
    if body[19] & 0x02 and state == "cooking":
        state = "paused"
    return OvenStatus(
        state=state,
        state_raw=raw,
        menu_code=(body[4] << 8) | body[5],
        door_open=bool(body[19] & 0x01),
        water_supply_needed=bool(body[21] & 0x04),
        high_temperature=bool(body[21] & 0x01),
        remaining_s=body[22] | (body[23] << 8),
        error=body[15] | (body[16] << 8),
        body=bytes(body),
    )
