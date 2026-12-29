"""Decode a Toshiba IoLIFE microwave / steam oven range (0xBF) status body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables. The unit of the remaining time
is not stated in the tables; seconds is my assumption.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/BF.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Cooking state, b[19] bits 2-4. 0 has no name in the app; I call it idle.
STATE = {0: "idle", 1: "finished", 3: "error", 4: "cooking", 5: "cooking", 7: "process_finished"}
ACTIVE_STATES = {"cooking", "paused"}

STATE_OPTIONS = ["off", "idle", "cooking", "paused", "process_finished", "finished", "error", "other"]

# Menu codes 0x8001-0x8010 are manual menus: bytes 6-13 then hold two time / temperature-or-power
# pairs. For any other menu, bytes 6-7 hold a cooking strength.
MANUAL_MENUS = range(0x8001, 0x8011)

# Single-bit flags: attribute -> (byte, mask). Bytes 24-27 are None in shorter replies.
FLAGS: dict[str, tuple[int, int]] = {
    "paused": (19, 0x02), "display_ready": (19, 0x20), "demo": (19, 0x40), "recipe_ready": (19, 0x80),
    "setting_high_temperature": (20, 0x01), "cooking_high_temperature": (20, 0x02),
    "ferment_high_temperature": (20, 0x04), "low_temp_steam_high_temperature": (20, 0x08),
    "caution_high_temperature": (21, 0x01), "caution_cooling": (21, 0x02),
    "remaining_time_shown": (21, 0x08), "finish_change": (21, 0x10),
    "remaining_time_finish_change": (21, 0x20), "temperature_finish_change": (21, 0x40),
    "operation_sound": (24, 0x01), "completion_sound": (24, 0x02), "alarm_sound": (24, 0x04),
    "light_door_open": (25, 0x01), "light_preheating": (25, 0x02), "light_cooking": (25, 0x04),
}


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
    recipe_number: int = 0
    process_number: int = 0
    manual_menu: bool = False
    cooking_time_1: int | None = None
    cooking_time_2: int | None = None
    temp_or_power_1: int | None = None
    temp_or_power_2: int | None = None
    cooking_strength: int | None = None
    screen_setting: int = 0
    new_menu_announcement: int = 0
    finish_adjustment_memory: int = 0
    screen_type: int = 0
    screen_level: int = 0
    lcd_brightness: int | None = None
    screen_background: int | None = None
    flags: dict[str, bool | None] = field(default_factory=dict)
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def _u16be(body: bytes, i: int) -> int:
    return (body[i] << 8) | body[i + 1]


def decode(body: bytes) -> OvenStatus:
    if len(body) < 24 or body[0] != 0x00:
        raise ValueError("not a 0xBF status body")
    raw = (body[19] >> 2) & 0x07
    state = STATE.get(raw, "other")
    if body[19] & 0x02 and state == "cooking":
        state = "paused"
    menu = _u16be(body, 4)
    manual = menu in MANUAL_MENUS
    return OvenStatus(
        state=state,
        state_raw=raw,
        menu_code=menu,
        door_open=bool(body[19] & 0x01),
        water_supply_needed=bool(body[21] & 0x04),
        high_temperature=bool(body[21] & 0x01),
        remaining_s=body[22] | (body[23] << 8),
        error=body[15] | (body[16] << 8),
        recipe_number=_u16be(body, 1),
        process_number=body[3],
        manual_menu=manual,
        cooking_time_1=_u16be(body, 6) if manual else None,
        cooking_time_2=_u16be(body, 8) if manual else None,
        temp_or_power_1=_u16be(body, 10) if manual else None,
        temp_or_power_2=_u16be(body, 12) if manual else None,
        cooking_strength=None if manual else _u16be(body, 6),
        screen_setting=body[14] & 0x0F,
        new_menu_announcement=(body[14] >> 4) & 0x03,
        finish_adjustment_memory=(body[14] >> 6) & 0x03,
        screen_type=body[17],
        screen_level=body[18],
        lcd_brightness=body[26] if len(body) > 26 else None,
        screen_background=body[27] if len(body) > 27 else None,
        flags={k: bool(body[i] & m) if i < len(body) else None for k, (i, m) in FLAGS.items()},
        body=bytes(body),
    )
