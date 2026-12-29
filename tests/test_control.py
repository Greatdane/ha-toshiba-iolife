"""Tests for the opt-in control mode and its safeguards (against the fake cloud; nothing is sent
to a real appliance)."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.toshiba_iolife import api
from custom_components.toshiba_iolife.const import DOMAIN
from custom_components.toshiba_iolife.control import CONTROL_PLATFORMS
from custom_components.toshiba_iolife.decoders import ac, bf, ca, db, ea, t51
from custom_components.toshiba_iolife.entity import IoLifeEntity

from .conftest import APPLIANCE_ID, DRYING, SOFT_KEEP
from .test_all_fields import FRIDGE_FULL, OVEN_FULL, RICE_FULL
from .test_experimental import AC_COOL, SENSOR51

CREDS = {"email": "user@example.com", "password": "pw"}
CONTROL = {"capture": False, "control_mode": "allow_control", "allow_heating": False}
HEATING = {**CONTROL, "allow_heating": True}
CONTROL_DOMAINS = {str(p) for p in CONTROL_PLATFORMS}


@pytest.fixture
def enable_all():
    with patch.object(IoLifeEntity, "_attr_entity_registry_enabled_default", True, create=True):
        yield


def _add_all(cloud) -> None:
    cloud.add("1001", "0xAC", "Aircon", AC_COOL)
    cloud.add("1002", "0xCA", "Fridge", FRIDGE_FULL)
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    cloud.add("1004", "0xEA", "Rice cooker", RICE_FULL)
    cloud.add("1005", "0xDA", "Top loader", SOFT_KEEP)
    cloud.add("1006", "0x51", "Sensor", SENSOR51)


async def _setup(hass: HomeAssistant, options: dict | None = None) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com", options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _types(cloud) -> set[int]:
    return {int.from_bytes(f[14:16], "little") for f in cloud.sent_frames}


def _controls(cloud) -> list[tuple[str, bytes]]:
    """(appliance id, body) of every control frame (message type 0x0002) sent."""
    return [(to, f[16:-2]) for to, f in zip(cloud.sent_to, cloud.sent_frames, strict=True)
            if int.from_bytes(f[14:16], "little") == 0x0002]


def _control_entities(hass: HomeAssistant) -> list[str]:
    return [s.entity_id for s in hass.states.async_all() if s.domain in CONTROL_DOMAINS]


async def _operate_everything(hass: HomeAssistant) -> list[str]:
    """Use every control entity once. Returns the entity IDs whose command was refused."""
    refused = []
    calls = {
        "button": [("press", {})],
        "switch": [("turn_on", {}), ("turn_off", {})],
        "number": [("set_value", {"value": 1})],
        "time": [("set_value", {"time": "07:30:00"})],
        "climate": [("set_hvac_mode", {"hvac_mode": "cool"}), ("set_temperature", {"temperature": 24.5}),
                    ("set_fan_mode", {"fan_mode": "auto"}), ("set_swing_mode", {"swing_mode": "both"}),
                    ("turn_off", {})],
    }
    for entity_id in _control_entities(hass):
        domain = entity_id.split(".")[0]
        todo = calls.get(domain) or [("select_option", {"option": hass.states.get(entity_id).attributes["options"][0]})]
        for service, data in todo:
            try:
                await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)
            except HomeAssistantError:
                refused.append(entity_id)
    return refused


async def test_read_only_by_default(hass: HomeAssistant, cloud, enable_all, caplog) -> None:
    """No options (every install before 0.4.0): no control entities, and nothing but 0x0003 is sent."""
    _add_all(cloud)
    entry = await _setup(hass, {"capture": True})
    assert _control_entities(hass) == []
    coordinator = entry.runtime_data
    assert not coordinator.control_enabled and not coordinator.heating_enabled
    # Even called directly, the client refuses every control command and sends nothing.
    before = len(cloud.sent_frames)
    for cmd in (ac.power(True), db.command(coordinator._states[APPLIANCE_ID].status, "temporary_stop"),
                ca.set_cooling("normal"), t51.take_photo()):
        with pytest.raises(api.IoLifeControlDisabled):
            await coordinator.client.send_control("1001", cmd.device_type, cmd.body)
        with pytest.raises(HomeAssistantError):
            await coordinator.async_send_command("1001", cmd)
    assert len(cloud.sent_frames) == before
    assert _types(cloud) == {0x0003}
    assert "Control command" not in caplog.text


async def test_options_flow_needs_confirmation(hass: HomeAssistant, cloud) -> None:
    entry = await _setup(hass)
    flows = hass.config_entries.options

    async def submit(data: dict) -> dict:
        result = await flows.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        return await flows.async_configure(result["flow_id"], data)

    # Without ticking "I understand", control stays off.
    result = await submit({"capture": True, "control_mode": "allow_control"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm_control"
    result = await flows.async_configure(result["flow_id"], {"confirm": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["control_mode"] == "read_only" and entry.options["allow_heating"] is False
    await hass.async_block_till_done()
    assert not entry.runtime_data.control_enabled

    # The heating option is not offered while control is off, and cannot be smuggled in.
    result = await flows.async_init(entry.entry_id)
    assert "allow_heating" not in [str(k) for k in result["data_schema"].schema]
    with pytest.raises(InvalidData):
        await flows.async_configure(result["flow_id"], {"capture": True, "control_mode": "allow_control",
                                                        "allow_heating": True})
    result = await submit({"capture": True, "control_mode": "allow_control"})
    result = await flows.async_configure(result["flow_id"], {"confirm": True})
    assert entry.options == {"capture": True, "control_mode": "allow_control", "allow_heating": False}
    await hass.async_block_till_done()
    assert entry.runtime_data.control_enabled and not entry.runtime_data.heating_enabled

    # Heating needs its own confirmation.
    result = await submit({"capture": True, "control_mode": "allow_control", "allow_heating": True})
    assert result["step_id"] == "confirm_heating"
    result = await flows.async_configure(result["flow_id"], {"confirm": False})
    assert entry.options["allow_heating"] is False
    result = await submit({"capture": True, "control_mode": "allow_control", "allow_heating": True})
    result = await flows.async_configure(result["flow_id"], {"confirm": True})
    assert entry.options["allow_heating"] is True
    await hass.async_block_till_done()
    assert entry.runtime_data.heating_enabled

    # Back to read-only turns heating off too.
    result = await submit({"capture": True, "control_mode": "read_only", "allow_heating": True})
    assert entry.options == {"capture": True, "control_mode": "read_only", "allow_heating": False}
    await hass.async_block_till_done()
    assert not entry.runtime_data.control_enabled


async def test_control_without_heating(hass: HomeAssistant, cloud, enable_all, caplog) -> None:
    """Control on, heating off: no heating entities, and no heating frame can be sent."""
    _add_all(cloud)  # the drum washer is drying (mode dry)
    entry = await _setup(hass, CONTROL)
    entities = _control_entities(hass)
    assert "climate.aircon_air_conditioner" in entities and "button.washer_start_cycle" in entities
    assert "button.oven_send_cooking_program_heating" not in entities
    assert "time.rice_cooker_cooking_end_time_heating" not in entities
    assert not any("cooking_program" in e for e in entities)
    assert hass.states.get("switch.washer_child_lock").attributes["untested_control"] is True

    refused = await _operate_everything(hass)
    # Both washers are in dry mode: starting or timing a drying cycle is a heating command, refused.
    assert set(refused) == {"button.washer_start_cycle", "time.washer_timer_end_time",
                            "button.top_loader_start_cycle", "time.top_loader_timer_end_time"}
    sent = _controls(cloud)
    assert sent and {to for to, _ in sent} == {APPLIANCE_ID, "1001", "1002", "1003", "1004", "1005", "1006"}
    for to, body in sent:
        if to == "1003":  # oven: settings only, never a cooking program
            assert body[1:14] == b"\xff" * 13
        if to == "1004":  # rice cooker: water hardness only
            assert body[1] == 0x11
        if to in (APPLIANCE_ID, "1005"):
            assert not api.is_heating_command(0xDB, body)
    assert "Control command to Washer (drum washer-dryer): set child_lock on" in caplog.text
    assert entry.runtime_data.client.allow_heating is False


async def test_heating_client_guard_is_independent(hass: HomeAssistant, cloud) -> None:
    """A heating body is refused even if the caller does not flag it as heating."""
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    cloud.add("1004", "0xEA", "Rice cooker", RICE_FULL)
    entry = await _setup(hass, CONTROL)
    client = entry.runtime_data.client
    oven = bf.decode(bytes.fromhex(OVEN_FULL))
    washer = db.decode(bytes.fromhex(DRYING))
    for device, aid, body in ((0xBF, "1003", bf.cooking_program(oven, menu_code=0x8001).body),
                              (0xEA, "1004", ea.set_end_time(18, 30).body),
                              (0xDB, APPLIANCE_ID, db.command(washer, "reservation_start").body)):
        with pytest.raises(api.IoLifeControlDisabled):
            await client.send_control(aid, device, body, heating=False)
    assert 0x0002 not in _types(cloud)


async def test_heating_allowed(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    cloud.add("1004", "0xEA", "Rice cooker", RICE_FULL)
    await _setup(hass, HEATING)
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.oven_cooking_program_temperature_or_power_raw", "value": 200}, blocking=True)
    assert _controls(cloud) == []  # program values are local
    await hass.services.async_call("button", "press", {"entity_id": "button.oven_send_cooking_program_heating"},
                                   blocking=True)
    await hass.services.async_call("time", "set_value", {
        "entity_id": "time.rice_cooker_cooking_end_time_heating", "time": "18:30:00"}, blocking=True)
    (_, oven), (_, rice) = _controls(cloud)
    assert oven[4:6] == b"\x80\x01" and oven[10:12] == (200).to_bytes(2, "big") and len(oven) == 28
    assert (rice[1], rice[14], rice[15]) == (0x21, 0x30, 0x18)
    await hass.services.async_call("button", "press", {"entity_id": "button.washer_start_cycle"}, blocking=True)
    assert _controls(cloud)[-1][1][1] == 0x04


async def test_command_refreshes_status(hass: HomeAssistant, cloud) -> None:
    await _setup(hass, CONTROL)
    cloud.body = SOFT_KEEP
    await hass.services.async_call("button", "press", {"entity_id": "button.washer_pause_cycle"}, blocking=True)
    types = [int.from_bytes(f[14:16], "little") for f in cloud.sent_frames]
    assert types[-2:] == [0x0002, 0x0003]
    assert hass.states.get("sensor.washer_status").state == "soft_keep"


async def test_back_to_read_only_removes_control_entities(hass: HomeAssistant, cloud) -> None:
    entry = await _setup(hass, CONTROL)
    registry = er.async_get(hass)
    assert registry.async_get("switch.washer_child_lock") is not None
    hass.config_entries.async_update_entry(entry, options={"capture": False, "control_mode": "read_only"})
    await hass.async_block_till_done()
    assert registry.async_get("switch.washer_child_lock") is None
    assert registry.async_get("sensor.washer_status") is not None
    assert _control_entities(hass) == []


async def test_options_change_refuses_before_reload(hass: HomeAssistant, cloud) -> None:
    """Turning control (or heating) off takes effect at once, not only after the reload."""
    entry = await _setup(hass, HEATING)
    old = entry.runtime_data
    status = old.data[APPLIANCE_ID].status
    assert old.control_enabled and old.heating_enabled
    hass.config_entries.async_update_entry(entry, options=CONTROL)  # heating off; reload not run yet
    with pytest.raises(HomeAssistantError, match="heating"):
        await old.async_send_command(APPLIANCE_ID, db.command(status, "reservation_start"))
    hass.config_entries.async_update_entry(entry, options={"capture": False})  # back to read-only
    with pytest.raises(HomeAssistantError, match="read-only"):
        await old.async_send_command(APPLIANCE_ID, db.command(status, "temporary_stop"))
    await hass.async_block_till_done()
    assert 0x0002 not in _types(cloud)
    assert not entry.runtime_data.control_enabled and _control_entities(hass) == []


async def test_nothing_is_sent_on_setup_reload_or_restore(hass: HomeAssistant, cloud, enable_all) -> None:
    """Control and heating on: setting up, restoring values and reloading send status queries only."""
    _add_all(cloud)
    entry = await _setup(hass, HEATING)
    number = "number.oven_cooking_program_cooking_time_raw"
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 90}, blocking=True)
    for _ in range(2):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(number).state == "90"  # restored locally
    assert len(_control_entities(hass)) > 60
    assert _types(cloud) == {0x0003}
    # A change of options (which reloads) sends nothing either.
    hass.config_entries.async_update_entry(entry, options=CONTROL)
    await hass.async_block_till_done()
    assert hass.states.get(number) is None
    assert _types(cloud) == {0x0003}


async def test_send_errors_are_raised_and_not_repeated(hass: HomeAssistant, cloud) -> None:
    entry = await _setup(hass, CONTROL)
    press = ("button", "press", {"entity_id": "button.washer_pause_cycle"})
    # The appliance went offline since the last poll: one attempt, then an error.
    cloud.body = None
    with pytest.raises(HomeAssistantError, match="offline"):
        await hass.services.async_call(*press, blocking=True)
    assert len(_controls(cloud)) == 1
    # Now the washer is known to be off: its control entities are unavailable and send nothing.
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("button.washer_pause_cycle").state == "unavailable"
    await hass.services.async_call(*press, blocking=True)
    assert len(_controls(cloud)) == 1
    # A session that keeps expiring: the command is sent again once after logging in, no more.
    cloud.body = DRYING
    await entry.runtime_data.async_refresh()
    cloud.expire_always = True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(*press, blocking=True)
    assert len(_controls(cloud)) == 3


async def test_stale_status_or_wrong_appliance_is_refused(hass: HomeAssistant, cloud) -> None:
    cloud.add("1001", "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    coordinator = entry.runtime_data
    status = coordinator.data[APPLIANCE_ID].status
    with pytest.raises(HomeAssistantError, match="does not match"):
        await coordinator.async_send_command("1001", db.command(status, "temporary_stop"))
    with pytest.raises(HomeAssistantError, match="does not match"):
        await coordinator.async_send_command("42", ac.power(False))
    # A failed poll keeps the last status for a while; commands built from it must not be sent.
    coordinator._states[APPLIANCE_ID].failures = 1
    with pytest.raises(HomeAssistantError, match="not current"):
        await coordinator.async_send_command(APPLIANCE_ID, db.set_flag(status, "buzzer", True))
    assert 0x0002 not in _types(cloud)


async def test_logs_and_diagnostics_carry_no_ids(hass: HomeAssistant, cloud, caplog) -> None:
    from custom_components.toshiba_iolife.diagnostics import async_get_config_entry_diagnostics

    entry = await _setup(hass, CONTROL)
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.washer_buzzer"}, blocking=True)
    assert "Control command to Washer" in caplog.text and "control mode is on" in caplog.text
    for secret in (APPLIANCE_ID, CREDS["email"], CREDS["password"] + " ", "S1"):
        assert secret not in caplog.text.replace("MockConfigEntry", "")
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["control"] == {"control_enabled": True, "heating_enabled": False}
    assert APPLIANCE_ID not in str(diag) and CREDS["email"] not in str(diag)


async def test_confirm_step_alone_enables_nothing(hass: HomeAssistant, cloud) -> None:
    """A confirmation without a pending choice (or with a non-boolean answer) leaves read-only."""
    from custom_components.toshiba_iolife.config_flow import IoLifeOptionsFlow

    for step in ("async_step_confirm_control", "async_step_confirm_heating"):
        flow = IoLifeOptionsFlow()
        flow.hass = hass
        result = await getattr(flow, step)({"confirm": True})
        assert result["data"].get("control_mode", "read_only") == "read_only"
        assert not result["data"].get("allow_heating")
    flow = IoLifeOptionsFlow()
    flow.hass = hass
    flow._pending = {"capture": True, "control_mode": "allow_control", "allow_heating": False}
    result = await flow.async_step_confirm_control({"confirm": "yes"})
    assert result["data"]["control_mode"] == "read_only"


def test_options_helpers_default_to_read_only() -> None:
    from custom_components.toshiba_iolife.const import control_allowed, heating_allowed

    for options in ({}, {"capture": True}, {"control_mode": "read_only", "allow_heating": True},
                    {"control_mode": True}, {"control_mode": "ALLOW_CONTROL"}, {"allow_heating": True}):
        assert not control_allowed(options) and not heating_allowed(options), options
    assert control_allowed({"control_mode": "allow_control"})
    assert not heating_allowed({"control_mode": "allow_control", "allow_heating": "true"})
    client = api.IoLifeClient(None, "e", "p", allow_heating=True)
    assert not client.allow_control and not client.allow_heating


def test_washer_start_is_heating_unless_plain_wash() -> None:
    """Only a start in wash mode is known not to dry; every other start needs the heating option."""
    base = bytes.fromhex(DRYING)

    def status(mode: int) -> db.WasherStatus:
        return db.decode(base[:2] + bytes([mode]) + base[3:])

    for mode in (0, 1, 3, 4, 5, 0xFF):
        for name in ("reservation_start", "reservation_fix"):
            cmd = db.command(status(mode), name)
            assert cmd.heating and api.is_heating_command(0xDB, cmd.body), (mode, name)
        assert db.set_timer(status(mode), 7, 0, 0xDA).heating
        for name in ("temporary_stop", "reservation_cancel", "finish"):
            cmd = db.command(status(mode), name)
            assert not cmd.heating and not api.is_heating_command(0xDB, cmd.body), (mode, name)
        assert not api.is_heating_command(0xDB, db.set_flag(status(mode), "buzzer", True).body)
    for name in ("reservation_start", "reservation_fix"):
        assert not db.command(status(2), name).heating
    assert not api.is_heating_command(0xDA, db.set_timer(status(2), 7, 0, 0xDA).body)
    # Unknown command codes and truncated bodies count as heating.
    body = bytearray(db.command(status(1), "temporary_stop").body)
    body[1] = 0x09
    assert api.is_heating_command(0xDB, bytes(body)) and api.is_heating_command(0xDB, b"\x00\x04")
    assert api.is_heating_command(0xBF, b"\x00") and api.is_heating_command(0xEA, b"\x00")


def test_real_washer_bodies_build_sane_commands() -> None:
    """Bodies read from a real washer (before start with the door open, and washing)."""
    for hexbody in (
            "00ff0200180f00380d0e030300000f4000420e000000017c1400000100000e03030e0300aaaac3c36363190a007c6d",
            "00ff0201380e003b0d0e030300000f4000420e030000502d0d00000000000e03030e0300aaaac3c36363190a0e7b6d"):
        s = db.decode(bytes.fromhex(hexbody))
        assert s.mode == "wash" and s.remaining_s in (5244, 3373)
        start = db.command(s, "reservation_start")
        assert not start.heating and len(start.body) == 47
        assert start.body[18:38] == b"\xff" * 20 and start.body[44:] == b"\xff" * 3
        lock = db.set_flag(s, "child_lock", True).body
        assert (lock[1], lock[15], lock[16], lock[17]) == (0x00, 0x41, 0x00, 0x42)
        assert (lock[38], lock[39]) == (0xC0, 0xC0) and lock[40:44] == s.body[40:44]


# --- Control bodies --------------------------------------------------------------------------

def test_ac_frames_match_tested_format() -> None:
    cmd = ac.power(True, "cool")
    body = cmd.body
    assert body[:10] == bytes.fromhex("b002" "01000101" "02000102")
    assert 1 <= body[10] <= 254 and body[11] == ac.crc8_854(body[:11]) and len(body) == 12
    assert ac.target_temperature(24.5).body[2:6] == bytes.fromhex("03000131")
    assert ac.fan("auto").body[2:6] == bytes.fromhex("06000166")  # meitetu: 0x66, not the app's 0x00
    assert ac.swing(True, False).body[1:10] == bytes.fromhex("02" "08000101" "09000100")
    with pytest.raises(ValueError):
        ac.target_temperature(31)
    frame = api._frame(0xAC, body, api.CONTROL)
    assert frame[14:16] == b"\x02\x00" and frame[7] == 0xAC


def test_washer_bodies() -> None:
    status = db.decode(bytes.fromhex(DRYING))
    pause = db.command(status, "temporary_stop").body
    assert len(pause) == 47 and pause[0] == 0 and pause[1] == 0x01
    assert pause[2:15] == status.body[2:15] and pause[18:38] == b"\xff" * 20 and pause[44:] == b"\xff" * 3
    assert not db.command(status, "temporary_stop").heating
    assert db.command(status, "reservation_start").heating  # drum washer is in dry mode
    lock = db.set_flag(status, "child_lock", True).body
    assert lock[15] == (status.body[15] & 0x7F) | 0x01 and lock[1] == 0
    dosing = db.set_flag(status, "detergent_auto", True).body
    assert dosing[1] == 0x07 and dosing[38] & 0x80
    wash = db.decode(bytes.fromhex(DRYING)[:2] + b"\x02" + bytes.fromhex(DRYING)[3:])
    assert not db.command(wash, "reservation_start").heating
    timer = db.set_timer(status, 21, 15).body
    assert (timer[1], timer[4], timer[5]) == (0x05, 15, 21)
    assert db.set_course(status, "fast").body[3] == 0x03
    assert db.set_adjust(status, "spin_rotate_adjust", 2).body[16] & 0x18 == 0x10


def test_other_bodies() -> None:
    fridge = ca.decode(bytes.fromhex(FRIDGE_FULL))
    lock = ca.set_setting(fridge, "lock", False).body
    assert len(lock) == 13 and lock[6] == fridge.body[6] & 0x3E and lock[1] == 0xFF and lock[2] == 0xFF
    assert ca.set_setting(fridge, "setting_initialization", True).body[6] & 0x40
    assert ca.set_cooling("quick_freezing").body[2] == 1 and ca.set_ice_mode("off").body[5] == 2
    oven = bf.decode(bytes.fromhex(OVEN_FULL))
    setting = bf.set_setting(oven, "screen_setting", 7).body
    assert setting[1:14] == b"\xff" * 13 and setting[14] == (3 << 6) | (1 << 4) | 7
    assert not api.is_heating_command(0xBF, setting) and api.is_heating_command(0xBF, bf.cooking_program(
        oven, menu_code=0x0005, cooking_strength=3).body)
    water = ea.set_water_hardness_level(5).body
    assert (water[1], water[8], water[9], len(water)) == (0x11, 5, 0xFF, 32)
    assert not api.is_heating_command(0xEA, water)
    clock = t51.set_clock(datetime(2026, 12, 29, 8, 30)).body
    assert clock[:7] == bytes([0, 30, 8, 29, 12, 0xEA, 0x07])


# --- Placeholder values ----------------------------------------------------------------------

def _p(body_hex: str, values: dict[int, int]) -> bytes:
    b = bytearray.fromhex(body_hex)
    for i, v in values.items():
        b[i] = v
    return bytes(b)


def test_placeholders_are_unknown() -> None:
    w = db.decode(_p(DRYING, {4: 0xEE, 5: 0xEE, 9: 0xFF, 20: 0xFF, 21: 0xFF, 45: 0xFF}))
    assert (w.finish_hour, w.finish_minute, w.wash_time_min, w.error) == (None, None, None, None)
    assert w.reservation_earliest_hour is None  # 31
    assert db.decode(_p(DRYING, {5: 24})).finish_hour is None
    a = ac.decode(_p(AC_COOL, {4: 0xFF, 5: 0xFF, 6: 0xFF, 23: 0xFF}))
    assert (a.target_temperature, a.on_timer, a.on_timer_min, a.error) == (None, True, None, None)
    f = ca.decode(_p(FRIDGE_FULL, {3: 0xFF, 9: 0xFF, 10: 0xFF, 15: 0xEE, 16: 0xEE, 17: 0xFF}))
    assert (f.fridge_setting, f.power_raw, f.room_temperature, f.timer_raw) == (None, None, None, None)
    assert ca.decode(_p(FRIDGE_FULL, {15: 0xFF, 16: 0x7F})).room_temperature is None
    o = bf.decode(_p(OVEN_FULL, {22: 0xEE, 23: 0xEE, 15: 0xFF, 16: 0xFF, 1: 0xFF, 2: 0xFF}))
    assert (o.remaining_s, o.error, o.recipe_number) == (None, None, None)
    r = ea.decode(_p(RICE_FULL, {21: 0x75, 15: 0x25, 18: 0xFF, 19: 0xFF, 10: 0xFF}))
    assert (r.remaining_s, r.finish_hour, r.finish_minute, r.error, r.soak_time) == (None, None, None, None, None)
    assert ea.decode(_p(RICE_FULL, {14: 0x60})).finish_hour is None  # minute 60
    s = t51.decode(_p(SENSOR51, {7: 0xFF, 8: 0xFF, 9: 0xEE, 10: 0xEE}))
    assert (s.temperature_raw, s.light_raw) == (None, None)
