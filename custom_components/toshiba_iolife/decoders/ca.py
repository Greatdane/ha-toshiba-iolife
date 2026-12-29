"""Decode a Toshiba IoLIFE refrigerator (0xCA) base status body (body id 0x00).

EXPERIMENTAL: untested, from the app's decoder tables.
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (specs/CA.md).
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import Command, bit, byte, placeholder, u16le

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
    fridge_setting: int | None
    freezer_setting: int | None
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


# Room temperatures beyond this (in either direction) are placeholders, not readings.
MAX_ROOM_C = 60


def _room(body: bytes) -> float | None:
    raw = body[15:17]
    if placeholder(raw) or raw in (b"\xff\x7f", b"\x00\x80"):
        return None
    value = int.from_bytes(raw, "little", signed=True) / 10
    return value if abs(value) <= MAX_ROOM_C else None


def decode(body: bytes) -> FridgeStatus:
    if len(body) < 9 or body[0] != 0x00:
        raise ValueError("not a 0xCA base status body")
    error = u16le(body, 13) if len(body) > 14 else None
    # The app shows the room temperature unscaled; signed tenths of a degree is my assumption.
    room = _room(body) if len(body) > 16 else None
    return FridgeStatus(
        cooling=COOLING.get(body[2], "other"),
        cooling_raw=body[2],
        fridge_setting=byte(body[3]),
        freezer_setting=byte(body[4]),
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
        power_raw=u16le(body, 9) if len(body) > 10 else None,
        daily_energy_raw=u16le(body, 11) if len(body) > 12 else None,
        timer_raw=byte(body[17]) if len(body) > 17 else None,
        body=bytes(body),
    )


# --- Control (opt-in, untested) ---------------------------------------------------------------
# From the app's newest fridge decoder: a 13-byte base body (byte 0 = 0x00), 0xFF = "no change"
# for each byte. When one setting bit of byte 1 or 6 is sent, the app writes 0 for every other
# bit of that byte, so I fill them from the current status instead (apart from the
# settings-reset bit, which is never echoed).

CONTROL_LEN = 13
COOLING_CODES = {name: code for code, name in COOLING.items()}
ICE_MODE_CODES = {name: code for code, name in ICE_MODE.items()}
# Settings the app writes: name -> (byte, mask). All of byte 1 is settings.
SETTINGS: dict[str, tuple[int, int]] = {**{k: v for k, v in FLAGS.items() if v[0] in (1, 6)}, "eco": (6, 0x02)}
_ECHO_MASK = {1: 0xFF, 6: 0x3F}


def _base() -> bytearray:
    b = bytearray([0xFF] * CONTROL_LEN)
    b[0] = 0x00
    return b


def set_setting(status: FridgeStatus, name: str, on: bool) -> Command:
    i, mask = SETTINGS[name]
    b = _base()
    b[i] = bit(status.body[i] & _ECHO_MASK[i], mask, on)
    return Command(0xCA, bytes(b), f"set {name} {'on' if on else 'off'}")


def set_cooling(cooling: str) -> Command:
    b = _base()
    b[2] = COOLING_CODES[cooling]
    return Command(0xCA, bytes(b), f"set cooling mode {cooling}")


def set_ice_mode(mode: str) -> Command:
    b = _base()
    b[5] = ICE_MODE_CODES[mode]
    return Command(0xCA, bytes(b), f"set ice making {mode}")
