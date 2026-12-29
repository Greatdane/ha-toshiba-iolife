"""Polling coordinator for Toshiba IoLIFE appliances."""

from __future__ import annotations

import csv
import logging
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Appliance,
    IoLifeAuthError,
    IoLifeClient,
    IoLifeControlDisabled,
    IoLifeError,
    IoLifeOffline,
    IoLifeSessionExpired,
    is_heating_command,
)
from .const import (
    AUTH_FAILURES_BEFORE_REAUTH,
    CAPTURE_FILE,
    CAPTURE_MAX_BYTES,
    CONF_CAPTURE,
    DOMAIN,
    MAX_FAILURES,
    SCAN_INTERVAL,
    SESSION_BACKOFF,
    SESSION_STOLEN_WINDOW,
    control_allowed,
    heating_allowed,
)
from .decoders import ApplianceType, lookup
from .decoders.common import Command

_LOGGER = logging.getLogger(__name__)


@dataclass
class ApplianceState:
    online: bool = False
    # True only after the cloud reported the appliance as switched off / not connected (1307).
    offline: bool = False
    # Decoded status (type-specific dataclass from .decoders), None when not available.
    status: Any = None
    failures: int = 0
    last_error: str | None = None


type IoLifeConfigEntry = ConfigEntry[IoLifeCoordinator]


class IoLifeCoordinator(DataUpdateCoordinator[dict[str, ApplianceState]]):
    """Polls every supported appliance on the account once a minute.

    Polling sends status queries only. Control commands go through async_send_command, which
    works only when the client was created with control enabled.
    """

    config_entry: IoLifeConfigEntry

    def __init__(self, hass: HomeAssistant, entry: IoLifeConfigEntry, client: IoLifeClient,
                 appliances: list[Appliance]) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL)
        self.client = client
        self.types: dict[str, ApplianceType] = {}
        for a in appliances:
            if (kind := lookup(a.type)) is not None:
                self.types[a.id] = kind
        self.appliances = {a.id: a for a in appliances if a.id in self.types}
        self._states: dict[str, ApplianceState] = {aid: ApplianceState() for aid in self.appliances}
        # Values of local "program" number entities (oven cooking program), per appliance.
        self.programs: dict[str, dict[str, int]] = {aid: {} for aid in self.appliances}
        self._capture = Path(hass.config.path(CAPTURE_FILE))
        self._last_login: datetime | None = None
        self._auth_failures = 0
        self._backoff_step = 0
        self._backoff_until: datetime | None = None
        for aid, a in self.appliances.items():
            kind = self.types[aid]
            if kind.experimental:
                _LOGGER.warning(
                    "%s (%s, type %s) is supported only experimentally: its decoder comes from the "
                    "app's tables and has not been tested on real hardware. Values may be wrong. "
                    "Please report issues and share %s", a.name, kind.label, kind.key, CAPTURE_FILE)

    @property
    def control_enabled(self) -> bool:
        return self.client.allow_control

    @property
    def heating_enabled(self) -> bool:
        return self.client.allow_heating

    def _control_now(self) -> tuple[bool, bool]:
        """(control, heating) allowed right now: by the client and by the current options.

        The options are checked too, so a command is refused from the moment control is turned
        off, even before the integration has reloaded with a read-only client.
        """
        options = self.config_entry.options
        return (self.control_enabled and control_allowed(options),
                self.heating_enabled and heating_allowed(options))

    async def async_send_command(self, appliance_id: str, command: Command) -> None:
        """Send one control command, log it, then refresh the status of all appliances."""
        control, heating_ok = self._control_now()
        heating = command.heating or is_heating_command(command.device_type, command.body)
        if not control or (heating and not heating_ok):
            # Refused before anything is logged as sent; the client would refuse it too.
            raise HomeAssistantError("Toshiba IoLIFE: command refused: "
                                     + ("heating commands are not enabled" if control
                                        else "control is not enabled (read-only mode)"))
        appliance = self.appliances.get(appliance_id)
        if appliance is None or self.types[appliance_id].device_type != command.device_type:
            raise HomeAssistantError("Toshiba IoLIFE: command refused: it does not match the appliance")
        state = self._states[appliance_id]
        if state.status is None or state.failures:
            # Many commands repeat the last status back to the appliance; never do that with an
            # old one, and never send to an appliance that did not answer the last status query.
            raise HomeAssistantError(f"Toshiba IoLIFE: command refused: the status of {appliance.name} "
                                     "is not current. Try again after the next update")
        _LOGGER.warning("Control command to %s (%s): %s%s", appliance.name, self.types[appliance_id].label,
                        command.description, " [heating]" if heating else "")
        try:
            try:
                await self.client.send_control(appliance_id, command.device_type, command.body,
                                               heating=command.heating)
            except IoLifeSessionExpired:
                # Not delivered: log in again and send it once more.
                await self._login()
                await self.client.send_control(appliance_id, command.device_type, command.body,
                                               heating=command.heating)
        except IoLifeControlDisabled as err:
            raise HomeAssistantError(f"Toshiba IoLIFE: command refused: {err}") from err
        except IoLifeOffline as err:
            raise HomeAssistantError(f"Toshiba IoLIFE: {appliance.name} is offline") from err
        except IoLifeError as err:
            raise HomeAssistantError(f"Toshiba IoLIFE: command failed: {err}") from err
        await self.async_refresh()

    def mark_logged_in(self) -> None:
        """Record a login done outside the coordinator (during setup)."""
        self._last_login = dt_util.utcnow()

    async def _login(self) -> None:
        """Log in. Bad credentials only start reauth after several attempts in a row."""
        try:
            await self.client.login()
        except IoLifeAuthError as err:
            self._auth_failures += 1
            if self._auth_failures >= AUTH_FAILURES_BEFORE_REAUTH:
                raise ConfigEntryAuthFailed(str(err)) from err
            raise
        self._auth_failures = 0
        self._last_login = dt_util.utcnow()

    def _session_lost(self) -> None:
        """The session was invalidated. If that happened soon after logging in, another device
        (usually the IoLIFE app on the same account) is using it: back off instead of fighting."""
        now = dt_util.utcnow()
        if self._last_login and now - self._last_login < SESSION_STOLEN_WINDOW:
            delay = SESSION_BACKOFF[min(self._backoff_step, len(SESSION_BACKOFF) - 1)]
            self._backoff_step += 1
            self._backoff_until = now + delay
            _LOGGER.warning(
                "IoLIFE session was taken by another login on the same account (the phone app?). "
                "Pausing for %s. Use a separate IoLIFE account for Home Assistant to avoid this.", delay)
        else:
            _LOGGER.info("IoLIFE session expired; logging in again")

    async def _async_update_data(self) -> dict[str, ApplianceState]:
        now = dt_util.utcnow()
        if self._backoff_until and now < self._backoff_until:
            raise UpdateFailed("paused: the IoLIFE session is in use by another login")
        relogged = False
        if not self.client.logged_in:
            try:
                await self._login()
                relogged = True
            except IoLifeError as err:
                return self._all_failed(f"login failed: {err}")
        for aid, appliance in self.appliances.items():
            st = self._states[aid]
            kind = self.types[aid]
            try:
                try:
                    body = await self.client.status_body(appliance.id, kind.device_type, kind.query_body())
                except IoLifeSessionExpired:
                    if relogged:
                        # Expired again within one cycle: stop here rather than loop.
                        self._session_lost()
                        return self._all_failed("session lost again")
                    self._session_lost()
                    if self._backoff_until and self._backoff_until > dt_util.utcnow():
                        return self._all_failed("session in use by another login")
                    try:
                        await self._login()
                    except IoLifeError as err:
                        # One login attempt per cycle, whatever the number of appliances.
                        return self._all_failed(f"login failed: {err}")
                    relogged = True
                    body = await self.client.status_body(appliance.id, kind.device_type, kind.query_body())
            except IoLifeOffline:
                st.online, st.offline, st.status, st.failures, st.last_error = False, True, None, 0, None
                continue
            except IoLifeSessionExpired:
                self._session_lost()
                return self._all_failed("session lost again")
            except IoLifeError as err:
                self._failed(appliance, st, str(err))
                continue
            try:
                status = kind.decode(body)
            except (ValueError, IndexError, KeyError, TypeError) as err:
                # Unknown or undecodable reply: never fatal, the entities stay unavailable.
                self._failed(appliance, st, f"could not decode reply {body.hex()}: {err}")
                continue
            if self.config_entry.options.get(CONF_CAPTURE, True) and (
                    st.status is None or st.status.body != status.body):
                await self.hass.async_add_executor_job(self._record, appliance, status)
            st.online, st.offline, st.status, st.failures, st.last_error = True, False, status, 0, None
        if any(s.failures == 0 for s in self._states.values()):
            # A clean poll: the session belongs to this integration again.
            self._backoff_step, self._backoff_until = 0, None
        if self._states and all(s.failures >= MAX_FAILURES for s in self._states.values()):
            raise UpdateFailed(next(iter(self._states.values())).last_error or "all polls failed")
        return self._states

    def _all_failed(self, err: str) -> dict[str, ApplianceState]:
        for aid, appliance in self.appliances.items():
            self._failed(appliance, self._states[aid], err)
        if self._states and all(s.failures >= MAX_FAILURES for s in self._states.values()):
            raise UpdateFailed(err)
        return self._states

    @staticmethod
    def _failed(appliance: Appliance, st: ApplianceState, err: str) -> None:
        st.failures += 1
        st.last_error = err
        _LOGGER.debug("%s: poll failed (%s in a row): %s", appliance.name, st.failures, err)
        if st.failures >= MAX_FAILURES:
            st.online, st.offline, st.status = False, False, None

    def _record(self, appliance: Appliance, status: Any) -> None:
        """Append changed status bodies to a CSV in the config folder, for decoding new states."""
        try:
            if self._capture.exists() and self._capture.stat().st_size > CAPTURE_MAX_BYTES:
                self._capture.replace(self._capture.with_suffix(".csv.old"))
            new = not self._capture.exists()
            with self._capture.open("a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "type", "model", "state", "remaining_s", "body_hex"])
                model = str(appliance.model or "")
                if model[:1] in ("=", "+", "-", "@"):
                    model = "'" + model  # keep spreadsheets from treating it as a formula
                w.writerow([dt_util.now().isoformat(timespec="seconds"), appliance.type, model, status.state,
                            _or_blank(getattr(status, "remaining_s", None)), status.body.hex()])
        except OSError as err:
            _LOGGER.debug("could not write %s: %s", self._capture, err)


def _or_blank(value: Any) -> str:
    return "" if value is None else str(value)
