"""Control entity descriptions (opt-in control mode).

Nothing here is used in read-only mode: the control platforms add no entities unless the
client was created with control enabled.

Only the air conditioner (0xAC) can be controlled, and only with the writes that
meitetu/Custom_Iolife_controller verified on a RAS-G221E8P: power, HVAC mode, target
temperature, fan and swing (climate entity), and eco and purifier (switches). I have not tested
them myself, and they are untested on other models.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntityDescription
from homeassistant.const import Platform

from .decoders import ac
from .decoders.common import Command

UNIQUE_INFIX = "control"


@dataclass(frozen=True, kw_only=True)
class ControlSwitchDescription(SwitchEntityDescription):
    is_on: Callable[[Any], bool | None]
    command: Callable[[Any, bool], Command]


_AC: dict[Platform, tuple] = {
    Platform.CLIMATE: ("air_conditioner",),
    Platform.SWITCH: tuple(
        ControlSwitchDescription(
            key=f"ac_{name}", is_on=lambda s, n=name: getattr(s, n),
            command=lambda _s, on, n=name: ac.switch(n, on))
        for name in ac.SWITCHES),
}

CONTROLS: dict[str, dict[Platform, tuple]] = {"0xAC": _AC}
CONTROL_PLATFORMS = [Platform.CLIMATE, Platform.SWITCH]
# Every platform that held control entities in an earlier version (0.4.x also had buttons,
# numbers, selects and times). Leftover entities on these are removed from the registry on setup.
LEGACY_CONTROL_DOMAINS = frozenset({"button", "climate", "number", "select", "switch", "time"})


def descriptions(type_key: str, platform: Platform) -> tuple:
    """Control descriptions of one platform for a type."""
    return CONTROLS.get(type_key, {}).get(platform, ())


def unique_id(appliance_id: str, key: str) -> str:
    return f"{appliance_id}_{UNIQUE_INFIX}_{key}"


def expected_unique_ids(coordinator) -> set[str]:
    """Unique IDs of every control entity the current options create (empty when read-only)."""
    if not coordinator.control_enabled:
        return set()
    out = set()
    for aid, kind in coordinator.types.items():
        for platform in CONTROL_PLATFORMS:
            for d in descriptions(kind.key, platform):
                out.add(unique_id(aid, d if isinstance(d, str) else d.key))
    return out
