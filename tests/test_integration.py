"""Tests for the Toshiba IoLIFE integration against a fake cloud."""

from __future__ import annotations

from datetime import timedelta

from homeassistant import config_entries
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.toshiba_iolife import api
from custom_components.toshiba_iolife.const import DOMAIN
from custom_components.toshiba_iolife.decoders.db import decode

from .conftest import APPLIANCE_ID, DRYING, FINISHED_DOOR, RECALC, SOFT_KEEP

CREDS = {CONF_EMAIL: "user@example.com", CONF_PASSWORD: "pw"}


def test_query_frame_matches_tested_frame() -> None:
    assert api.query_frame(0xDB).hex() == "55aacc330f0001db000000000000030000e687"


def test_decode_real_cycle() -> None:
    d = decode(bytes.fromhex(DRYING))
    assert (d.state, d.stage, d.program, d.mode, d.remaining_s) == ("drying", "dry", "standard", "dry", 797)
    assert d.running and not d.door_open and not d.remaining_recalculating
    assert decode(bytes.fromhex(RECALC)).remaining_recalculating
    s = decode(bytes.fromhex(SOFT_KEEP))
    assert (s.state, s.stage, s.running) == ("soft_keep", "soft_keep", False)
    f = decode(bytes.fromhex(FINISHED_DOOR))
    assert (f.state, f.door_open, f.stages_pending) == ("finished", True, [])


async def test_config_flow(hass: HomeAssistant, cloud) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    cloud.password_ok = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["errors"] == {"base": "invalid_auth"}
    cloud.password_ok = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == CREDS


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_entities_through_a_cycle(hass: HomeAssistant, cloud) -> None:
    await _setup(hass)
    # Only the washer is set up, not the unsupported 0xFC appliance.
    assert hass.states.get("sensor.washer_status").state == "drying"
    assert hass.states.get("sensor.washer_current_stage").state == "dry"
    assert hass.states.get("sensor.washer_time_remaining").state == "14"
    assert hass.states.get("sensor.washer_course").state == "standard"
    assert hass.states.get("binary_sensor.washer_running").state == "on"
    assert hass.states.get("binary_sensor.washer_door").state == "off"
    assert hass.states.get("sensor.washer_finish_time").state not in ("unknown", "unavailable")
    assert "experimental" not in hass.states.get("sensor.washer_status").attributes
    assert set(cloud.sent_to) == {APPLIANCE_ID}

    cloud.body = SOFT_KEEP
    await _tick(hass)
    assert hass.states.get("sensor.washer_status").state == "soft_keep"
    assert hass.states.get("binary_sensor.washer_running").state == "off"
    assert hass.states.get("sensor.washer_time_remaining").state == "0"

    cloud.body = FINISHED_DOOR
    await _tick(hass)
    assert hass.states.get("sensor.washer_status").state == "finished"
    assert hass.states.get("binary_sensor.washer_door").state == "on"

    cloud.body = None  # washer powers itself off
    await _tick(hass)
    assert hass.states.get("sensor.washer_status").state == "off"
    assert hass.states.get("binary_sensor.washer_door").state == "unavailable"

    # Every frame sent was a status query (message type 0x0003).
    assert cloud.sent_frames and all(int.from_bytes(f[14:16], "little") == 0x0003 for f in cloud.sent_frames)
    assert all(f.hex() == "55aacc330f0001db000000000000030000e687" for f in cloud.sent_frames)


async def test_session_expiry_relogs_in(hass: HomeAssistant, cloud) -> None:
    """A session that expires long after the last login is simply renewed."""
    entry = await _setup(hass)
    assert cloud.logins == 1
    entry.runtime_data._last_login = dt_util.utcnow() - timedelta(hours=2)
    cloud.body = SOFT_KEEP
    cloud.expire_next_send = True
    await _tick(hass)
    assert cloud.logins == 2
    assert hass.states.get("sensor.washer_status").state == "soft_keep"


async def test_session_taken_backs_off(hass: HomeAssistant, cloud, caplog) -> None:
    """If another login keeps taking the session, the integration pauses instead of fighting."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    cloud.expire_always = True
    sends_before = len(cloud.sent_frames)
    for _ in range(10):
        await _tick(hass)
    # One send hits the expired session; no re-login storm and no further sends while paused.
    assert cloud.logins == 1
    assert len(cloud.sent_frames) == sends_before + 1
    assert coordinator._backoff_until is not None
    assert "taken by another login" in caplog.text
    # After the pause, a clean poll resets the backoff.
    cloud.expire_always = False
    coordinator._backoff_until = dt_util.utcnow() - timedelta(seconds=1)
    await _tick(hass)
    assert cloud.logins == 2
    assert coordinator._backoff_until is None and coordinator._backoff_step == 0
    assert hass.states.get("sensor.washer_status").state == "drying"


async def test_persistent_expiry_limits_logins(hass: HomeAssistant, cloud) -> None:
    """Even when renewals keep failing, at most one login happens per poll cycle."""
    entry = await _setup(hass)
    cloud.expire_always = True
    for _ in range(5):
        entry.runtime_data._last_login = dt_util.utcnow() - timedelta(hours=2)
        entry.runtime_data._backoff_until = None
        await _tick(hass)
    assert cloud.logins <= 1 + 5


async def test_busy_login_does_not_start_reauth(hass: HomeAssistant, cloud) -> None:
    """A 9999 'busy' reply on login is temporary, not a wrong password."""
    entry = await _setup(hass)
    entry.runtime_data._last_login = dt_util.utcnow() - timedelta(hours=2)
    cloud.login_code = "9999"
    cloud.expire_next_send = True
    for _ in range(4):
        await _tick(hass)
    assert not any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


async def test_bad_password_during_polling_reauths_after_retries(hass: HomeAssistant, cloud) -> None:
    entry = await _setup(hass)
    cloud.password_ok = False
    for i in range(3):
        entry.runtime_data._last_login = dt_util.utcnow() - timedelta(hours=2)
        cloud.expire_next_send = True
        await _tick(hass)
        reauth = any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())
        assert reauth == (i == 2)


async def test_title_masks_email(hass: HomeAssistant, cloud) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["title"] == "Toshiba IoLIFE (u***@example.com)"


async def test_diagnostics_only_allowed_fields(hass: HomeAssistant, cloud) -> None:
    from custom_components.toshiba_iolife.diagnostics import async_get_config_entry_diagnostics

    entry = await _setup(hass)
    entry.runtime_data.appliances[next(iter(entry.runtime_data.appliances))].raw.update(
        {"userId": "U1", "homegroupId": "H1", "sn": "SERIAL", "place": "home", "name": "Washer"})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diag)
    for secret in ("U1", "H1", "SERIAL", "user@example.com", "pw", "123456789012345"):
        assert secret not in text
    assert diag["appliances"][0]["appliance"]["modelName"] == "TW-127XP4L"


async def test_capture_option_off(hass: HomeAssistant, cloud) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com", options={"capture": False})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    import os
    assert not os.path.exists(hass.config.path("toshiba_iolife_capture.csv"))


def test_reply_validation() -> None:
    from .conftest import reply_for, DATA_KEY

    raw = api.from_csv(api.aes_decrypt(reply_for(DRYING), DATA_KEY))
    assert api.body_from_reply(raw, 0xDB) == bytes.fromhex(DRYING)
    assert api.body_from_reply(raw, 0xAC) is None  # wrong device type
    bad = bytearray(raw)
    bad[40 + 20] ^= 0xFF  # corrupt a body byte -> CRC mismatch
    assert api.body_from_reply(bytes(bad), 0xDB) is None


async def test_bad_password_starts_reauth(hass: HomeAssistant, cloud) -> None:
    cloud.password_ok = False
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_transient_errors_keep_last_state(hass: HomeAssistant, cloud) -> None:
    """Relay timeouts (plain-text reply) keep the last reading for a few polls, then go unavailable."""
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

    await _setup(hass)

    async def timeout(method, url, data):
        return AiohttpClientMockResponse(method, url, text="The upstream server is timing out")

    cloud.mock.clear_requests()
    cloud.mock.post(cloud._url("appliance/transparent/send"), side_effect=timeout)
    for _ in range(4):
        await _tick(hass)
        assert hass.states.get("sensor.washer_status").state == "drying"
    await _tick(hass)
    assert hass.states.get("sensor.washer_status").state == "unavailable"
    assert hass.states.get("binary_sensor.washer_door").state == "unavailable"


async def test_capture_file_records_changes(hass: HomeAssistant, cloud) -> None:
    await _setup(hass)
    cloud.body = SOFT_KEEP
    await _tick(hass)
    await _tick(hass)  # unchanged: not recorded again
    lines = open(hass.config.path("toshiba_iolife_capture.csv"), encoding="utf-8").read().splitlines()
    assert lines[0].startswith("time,") and len(lines) == 3
    assert lines[-1].endswith(SOFT_KEEP)


def test_remaining_time_placeholder_is_unknown() -> None:
    """Real washer, first reading after pressing start: remaining time is EE EE EE EE."""
    body = bytes.fromhex("00ff0201380e003a0d0e030300000f4000420e02000050eeeeeeee0000000e03030e0300aaaac3c36363190a0e7b6d")
    d = decode(body)
    assert (d.state, d.remaining_s, d.program) == ("washing", None, "standard")
    assert decode(bytes.fromhex(DRYING)).remaining_s == 797


def test_drum_washer_uses_shared_course_table() -> None:
    """TW-127XP2R(W), "double wash & dry" (course 19), shared by its owner."""
    body = bytes.fromhex("00ff0113060d002b09a103f10400002000013e02000002eeeeeeee0000000e03030e03000101333300000a0a3e8b4c")
    d = decode(body)
    assert (d.program, d.mode, d.remaining_s) == ("auto_twice_wash", "wash_dry", None)
    assert decode(bytes.fromhex(DRYING)).program == "standard"
