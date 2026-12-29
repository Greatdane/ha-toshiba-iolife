"""Decode a Toshiba IoLIFE refrigerator (0xCA) base status body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/CA.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

COOLING = {0: "normal", 1: "quick_freezing", 2: "vegetables", 3: "vegetables_drying", 4: "chilled",
           5: "thawing", 6: "rough_heat_removal", 7: "cool_cooking", 8: "timer", 9: "frozen_rice"}
ICE_MAKING = {0: "running", 1: "water_shortage", 2: "ice_full", 3: "stop"}
ICE_MODE = {0: "normal", 1: "quick", 2: "off"}

COOLING_OPTIONS = [*COOLING.values(), "other"]
ICE_MAKING_OPTIONS = [*ICE_MAKING.values(), "other"]
ICE_MODE_OPTIONS = [*ICE_MODE.values(), "other"]

# Single-bit flags of the base body: attribute -> (byte, mask).
FLAGS: dict[str, tuple[int, int]] = {
    "power_saving": (1, 0x01), "power_saving_out": (1, 0x02), "power_low_temp": (1, 0x04),
    "vegetable_sterilization": (1, 0x08), "power_saving_auto": (1, 0x10), "uv_blue_led": (1, 0x20),
    "power_saving_auto_plus": (1, 0x40), "low_power_cooling": (1, 0x80),
    "lock": (6, 0x01), "auto_open_door": (6, 0x04), "demo_mode": (6, 0x08),
    "force_defrost": (6, 0x10), "ice_tray_cleaning": (6, 0x20), "setting_initialization": (6, 0x40),
    # Defrost status byte, as three flags.
    "defrost_moisture": (7, 0x01), "defrost_precool": (7, 0x02), "defrosting": (7, 0x04),
}


def query_body() -> bytes:
    return b"\x00"


@dataclass
class FridgeStatus:
    cooling: str
    cooling_raw: int
    fridge_setting: int
    freezer_setting: int
    ice_making: str
    fridge_door_open: bool
    freezer_door_open: bool
    ice_door_open: bool
    vegetable_door_open: bool
    eco: bool
    room_temperature: float | None
    error: int | None
    ice_mode: str = "normal"
    flags: dict[str, bool] = field(default_factory=dict)
    power_raw: int | None = None
    daily_energy_raw: int | None = None
    timer_raw: int | None = None
    body: bytes = field(repr=False, default=b"")

    @property
    def state(self) -> str:
        return self.cooling


def _u16(body: bytes, i: int) -> int:
    return body[i] | (body[i + 1] << 8)


def decode(body: bytes) -> FridgeStatus:
    if len(body) < 9 or body[0] != 0x00:
        raise ValueError("not a 0xCA base status body")
    error = None
    if len(body) > 14 and (body[13], body[14]) != (0xFF, 0xFF):
        error = _u16(body, 13)
    room = None
    if len(body) > 16:
        raw = _u16(body, 15)
        # The app shows this unscaled; signed tenths of a degree is my assumption.
        room = (raw - 0x10000 if raw & 0x8000 else raw) / 10
    return FridgeStatus(
        cooling=COOLING.get(body[2], "other"),
        cooling_raw=body[2],
        fridge_setting=body[3],
        freezer_setting=body[4],
        ice_making=ICE_MAKING.get(body[5] >> 4, "other"),
        fridge_door_open=bool(body[8] & 0x01),
        freezer_door_open=bool(body[8] & 0x02),
        ice_door_open=bool(body[8] & 0x04),
        vegetable_door_open=bool(body[8] & 0x08),
        eco=bool(body[6] & 0x02),
        room_temperature=room,
        error=error,
        ice_mode=ICE_MODE.get(body[5] & 0x0F, "other"),
        flags={k: bool(body[i] & m) for k, (i, m) in FLAGS.items()},
        power_raw=_u16(body, 9) if len(body) > 10 else None,
        daily_energy_raw=_u16(body, 11) if len(body) > 12 else None,
        timer_raw=body[17] if len(body) > 17 else None,
        body=bytes(body),
    )
