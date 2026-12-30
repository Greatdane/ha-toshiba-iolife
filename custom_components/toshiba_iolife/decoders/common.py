"""Helpers shared by the decoders and the air conditioner control bodies. No Home Assistant imports."""

from __future__ import annotations

from dataclasses import dataclass


def placeholder(raw: bytes) -> bool:
    """True when every byte is 0xEE or every byte is 0xFF.

    Appliances send these while a value is not known yet. Seen on a real washer: EE EE EE EE as
    the remaining time on the first reading after pressing start.
    """
    return len(raw) > 0 and (all(b == 0xEE for b in raw) or all(b == 0xFF for b in raw))


def u16le(body: bytes, i: int) -> int | None:
    raw = body[i:i + 2]
    return None if len(raw) < 2 or placeholder(raw) else int.from_bytes(raw, "little")


def u16be(body: bytes, i: int) -> int | None:
    raw = body[i:i + 2]
    return None if len(raw) < 2 or placeholder(raw) else int.from_bytes(raw, "big")


def byte(value: int) -> int | None:
    """A single-byte count or time: 0xFF means not set."""
    return None if value == 0xFF else value


def hour_minute(hour: int | None, minute: int | None) -> tuple[int | None, int | None]:
    """A wall-clock time, or (None, None) when either part is out of range."""
    if hour is None or minute is None or not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None, None
    return hour, minute


@dataclass(frozen=True)
class Command:
    """One control body, ready to be sent as message type 0x0002 by api.IoLifeClient.

    Only the air conditioner (ac.py) builds these. `description` is for the log (no IDs or
    credentials).
    """

    device_type: int
    body: bytes
    description: str
