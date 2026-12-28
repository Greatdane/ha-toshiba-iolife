"""Decode a Toshiba IoLIFE drum washer-dryer (0xDB) status body.

Tested on one machine (TW-127XP4L). The top-load washer (0xDA) uses the same layout.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (docs/washer-0xDB.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MODE = {0: "none", 1: "wash_dry", 2: "wash", 3: "dry", 4: "clean_care", 5: "care"}
PROGRAM = {0: "none", 1: "standard", 2: "tub_clean", 3: "fast", 4: "careful", 5: "sixty_wash",
           6: "blanket", 7: "delicate", 8: "tub_clean_dry", 9: "memory", 10: "sterilization",
           11: "mute", 12: "soft", 13: "delicate_dryer"}
STATE = {0: "before_start", 1: "washing", 2: "washing", 3: "washing", 4: "rinsing", 5: "spinning",
         6: "spinning", 7: "finished", 10: "finished", 11: "finished", 12: "standby", 13: "standby",
         14: "accepting_settings", 16: "drying", 17: "drying", 18: "drying", 19: "finished",
         20: "soft_keep", 32: "mould_protect", 33: "tub_clean", 48: "finished", 100: "paused"}
STAGES = {0x02: "wash", 0x04: "rinse", 0x08: "spin", 0x10: "dry", 0x20: "soft_keep"}

# States in which a cycle is in progress.
ACTIVE_STATES = {"washing", "rinsing", "spinning", "drying", "mould_protect", "tub_clean", "paused"}

STATE_OPTIONS = ["off", *dict.fromkeys(STATE.values()), "other"]
MODE_OPTIONS = list(MODE.values())
PROGRAM_OPTIONS = [*PROGRAM.values(), "other"]


@dataclass
class WasherStatus:
    state: str
    state_raw: int
    stage: str | None
    stages_pending: list[str]
    mode: str
    program: str
    remaining_s: int
    finish_hour: int
    finish_minute: int
    door_open: bool
    remaining_recalculating: bool
    drain_filter_clean: bool
    dryer_filter_clean: bool
    water_in_tub: bool
    over_capacity: bool
    error: int
    machine_status: int
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def decode(body: bytes) -> WasherStatus:
    if len(body) < 47 or body[0] != 0x00:
        raise ValueError("not a 0xDB status body")
    pending = [name for bit, name in STAGES.items() if body[18] & bit]
    state = STATE.get(body[19], "other")
    return WasherStatus(
        state=state,
        state_raw=body[19],
        stage=pending[0] if pending and state in ACTIVE_STATES | {"soft_keep"} else None,
        stages_pending=pending,
        mode=MODE.get(body[2], "none"),
        program=PROGRAM.get(body[3], "other"),
        remaining_s=int.from_bytes(body[23:27], "little"),
        finish_hour=body[5],
        finish_minute=body[4],
        door_open=bool(body[27] & 0x01),
        remaining_recalculating=bool(body[27] & 0x02),
        drain_filter_clean=bool(body[27] & 0x04),
        dryer_filter_clean=bool(body[28] & 0x02),
        water_in_tub=bool(body[27] & 0x20),
        over_capacity=bool(body[27] & 0x40),
        error=body[20] | (body[21] << 8),
        machine_status=body[22],
        body=bytes(body),
    )
