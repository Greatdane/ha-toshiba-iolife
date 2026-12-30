"""Per-type status decoders for Toshiba IoLIFE appliances.

Each supported type has a device type byte, a status query body (sent as message type
0x0003 by api.query_frame) and a decode(body) function. Only ac.py also builds control bodies
(common.Command), for the opt-in control mode and only the air conditioner writes verified by
another project; only api.IoLifeClient turns them into frames, and only when control was
enabled when the client was created.
Only 0xDB has been tested on real hardware; every other type is experimental.
No Home Assistant imports.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import ac, bf, ca, db, ea, t51


def _washer_query() -> bytes:
    return b"\x00"


@dataclass(frozen=True)
class ApplianceType:
    key: str  # as in the cloud's appliance list, e.g. "0xDB"
    device_type: int
    label: str
    experimental: bool
    query_body: Callable[[], bytes]
    decode: Callable[[bytes], Any]


TYPES: dict[str, ApplianceType] = {t.key: t for t in (
    ApplianceType("0xDB", 0xDB, "drum washer-dryer", False, _washer_query, db.decode),
    ApplianceType("0xDA", 0xDA, "top-load washer", True, _washer_query, db.decode),
    ApplianceType("0xAC", 0xAC, "air conditioner", True, ac.query_body, ac.decode),
    ApplianceType("0xCA", 0xCA, "refrigerator", True, ca.query_body, ca.decode),
    ApplianceType("0xBF", 0xBF, "microwave oven", True, bf.query_body, bf.decode),
    ApplianceType("0xEA", 0xEA, "rice cooker", True, ea.query_body, ea.decode),
    ApplianceType("0x51", 0x51, "battery sensor", True, t51.query_body, t51.decode),
)}

_BY_BYTE = {t.device_type: t for t in TYPES.values()}


def lookup(type_str: str | None) -> ApplianceType | None:
    """Find the decoder for a cloud type string such as "0xDB" (case-insensitive)."""
    try:
        return _BY_BYTE.get(int(str(type_str), 16))
    except (TypeError, ValueError):
        return None
