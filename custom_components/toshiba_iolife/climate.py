"""Climate entity for the Toshiba IoLIFE air conditioner (opt-in control mode only).

Power, HVAC mode, target temperature, fan and swing use the property frames that
meitetu/Custom_Iolife_controller tested on a RAS-G221E8P. I have not tested them myself.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    SWING_BOTH,
    SWING_HORIZONTAL,
    SWING_OFF,
    SWING_VERTICAL,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .control import descriptions
from .coordinator import IoLifeConfigEntry
from .decoders import ac
from .entity import IoLifeControlEntity

PARALLEL_UPDATES = 1

FAN_QUIET = "quiet"
# Home Assistant fan mode <-> decoder fan name.
_FAN = {FAN_AUTO: "auto", FAN_HIGH: "high", FAN_MEDIUM: "mid", FAN_LOW: "low", FAN_QUIET: "mute"}
_FAN_BACK = {v: k for k, v in _FAN.items()}
# Home Assistant HVAC mode <-> decoder mode. Smart dry reads as dry; setting dry sends plain dry.
_MODE = {HVACMode.AUTO: "auto", HVACMode.COOL: "cool", HVACMode.DRY: "dry", HVACMode.HEAT: "heat",
         HVACMode.FAN_ONLY: "fan"}
_MODE_BACK = {**{v: k for k, v in _MODE.items()}, "smart_dry": HVACMode.DRY}


async def async_setup_entry(hass: HomeAssistant, entry: IoLifeConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    if not c.control_enabled:
        return
    async_add_entities(IoLifeClimate(c, aid, key) for aid, kind in c.types.items()
                       for key in descriptions(kind.key, Platform.CLIMATE, c.heating_enabled))


class IoLifeClimate(IoLifeControlEntity, ClimateEntity):
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = ac.TARGET_MIN
    _attr_max_temp = ac.TARGET_MAX
    _attr_target_temperature_step = 0.5
    _attr_hvac_modes = [HVACMode.OFF, *_MODE]
    _attr_fan_modes = list(_FAN)
    _attr_swing_modes = [SWING_OFF, SWING_VERTICAL, SWING_HORIZONTAL, SWING_BOTH]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF)

    @property
    def hvac_mode(self) -> HVACMode | None:
        s = self.status
        if s is None:
            return None
        return _MODE_BACK.get(s.mode) if s.power else HVACMode.OFF

    @property
    def current_temperature(self) -> float | None:
        s = self.status
        return None if s is None else s.indoor_temperature

    @property
    def current_humidity(self) -> float | None:
        s = self.status
        return None if s is None else s.indoor_humidity

    @property
    def target_temperature(self) -> float | None:
        s = self.status
        return None if s is None else s.target_temperature

    @property
    def fan_mode(self) -> str | None:
        s = self.status
        return None if s is None else _FAN_BACK.get(s.fan_speed)

    @property
    def swing_mode(self) -> str | None:
        s = self.status
        if s is None:
            return None
        ud, lr = bool(s.values.get("swing_ud")), bool(s.values.get("swing_lr"))
        return {(False, False): SWING_OFF, (True, False): SWING_VERTICAL,
                (False, True): SWING_HORIZONTAL, (True, True): SWING_BOTH}[(ud, lr)]

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._send(ac.power(False))
        else:
            await self._send(ac.power(True, _MODE[hvac_mode]))

    async def async_turn_on(self) -> None:
        await self._send(ac.power(True))

    async def async_turn_off(self) -> None:
        await self._send(ac.power(False))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)
        if (value := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._send(ac.target_temperature(float(value)))

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._send(ac.fan(_FAN[fan_mode]))

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self._send(ac.swing(swing_mode in (SWING_VERTICAL, SWING_BOTH),
                                  swing_mode in (SWING_HORIZONTAL, SWING_BOTH)))
