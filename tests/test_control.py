"""Tests for the opt-in control mode and its safeguards (against the fake cloud; nothing is sent
to a real appliance). Control covers only the air conditioner's verified writes."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelector
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.toshiba_iolife import api
from custom_components.toshiba_iolife.const import DOMAIN
from custom_components.toshiba_iolife.control import CONTROLS, LEGACY_CONTROL_DOMAINS
from custom_components.toshiba_iolife.decoders import ac, db
from custom_components.toshiba_iolife.decoders.common import Command
from custom_components.toshiba_iolife.entity import IoLifeEntity

from .conftest import APPLIANCE_ID, DRYING, SOFT_KEEP
from .test_all_fields import FRIDGE_FULL, OVEN_FULL, RICE_FULL
from .test_experimental import AC_COOL, SENSOR51

CREDS = {"email": "user@example.com", "password": "pw"}
CONTROL = {"capture": False, "control_mode": "allow_control"}
AC_ID = "1001"
CLIMATE = "climate.aircon_air_conditioner"
ECO = "switch.aircon_eco"


@pytest.fixture
def enable_all():
    with patch.object(IoLifeEntity, "_attr_entity_registry_enabled_default", True, create=True):
        yield


def _add_all(cloud) -> None:
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    cloud.add("1002", "0xCA", "Fridge", FRIDGE_FULL)
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    cloud.add("1004", "0xEA", "Rice cooker", RICE_FULL)
    cloud.add("1005", "0xDA", "Top loader", SOFT_KEEP)
    cloud.add("1006", "0x51", "Sensor", SENSOR51)


async def _setup(hass: HomeAssistant, options: dict | None = None,
                 entry: MockConfigEntry | None = None) -> MockConfigEntry:
    if entry is None:
        entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com", options=options or {})
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _types(cloud) -> set[int]:
    return {int.from_bytes(f[14:16], "little") for f in cloud.sent_frames}


def _controls(cloud) -> list[tuple[str, bytes, int]]:
    """(appliance id, body, device type) of every control frame (message type 0x0002) sent."""
    return [(to, f[16:-2], f[7]) for to, f in zip(cloud.sent_to, cloud.sent_frames, strict=True)
            if int.from_bytes(f[14:16], "little") == 0x0002]


def _control_entities(hass: HomeAssistant) -> list[str]:
    return sorted(s.entity_id for s in hass.states.async_all() if s.domain in LEGACY_CONTROL_DOMAINS)


async def test_read_only_by_default(hass: HomeAssistant, cloud, enable_all, caplog) -> None:
    """No options (every install before 0.4.0): no control entities, and nothing but 0x0003 is sent."""
    _add_all(cloud)
    entry = await _setup(hass, {"capture": True})
    assert _control_entities(hass) == []
    coordinator = entry.runtime_data
    assert not coordinator.control_enabled
    # Even called directly, the client refuses every control command and sends nothing.
    before = len(cloud.sent_frames)
    for cmd in (ac.power(True), ac.switch("eco", True), ac.target_temperature(22)):
        with pytest.raises(api.IoLifeControlDisabled):
            await coordinator.client.send_control(AC_ID, cmd.device_type, cmd.body)
        with pytest.raises(HomeAssistantError):
            await coordinator.async_send_command(AC_ID, cmd)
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
    assert entry.options == {"capture": True, "control_mode": "read_only"}
    await hass.async_block_till_done()
    assert not entry.runtime_data.control_enabled

    # The heating option of 0.4.x is gone and cannot be smuggled in.
    result = await flows.async_init(entry.entry_id)
    assert [str(k) for k in result["data_schema"].schema] == ["capture", "control_mode"]
    with pytest.raises(InvalidData):
        await flows.async_configure(result["flow_id"], {"capture": True, "control_mode": "allow_control",
                                                        "allow_heating": True})
    result = await submit({"capture": True, "control_mode": "allow_control"})
    result = await flows.async_configure(result["flow_id"], {"confirm": True})
    assert entry.options == {"capture": True, "control_mode": "allow_control"}
    await hass.async_block_till_done()
    assert entry.runtime_data.control_enabled

    # Back to read-only needs no confirmation.
    result = await submit({"capture": True, "control_mode": "read_only"})
    assert entry.options == {"capture": True, "control_mode": "read_only"}
    await hass.async_block_till_done()
    assert not entry.runtime_data.control_enabled


async def test_control_mode_is_air_conditioner_only(hass: HomeAssistant, cloud, enable_all, caplog) -> None:
    """Control on: only the AC climate entity and its eco and purifier switches exist, and every
    frame sent is an AC property frame."""
    _add_all(cloud)
    entry = await _setup(hass, CONTROL)
    assert _control_entities(hass) == [CLIMATE, ECO, "switch.aircon_purifier"]
    assert hass.states.get(ECO).state == "on"  # AC_COOL has eco on
    assert hass.states.get(ECO).attributes["untested_control"] is True
    calls = [("climate", "set_hvac_mode", {"hvac_mode": "cool"}), ("climate", "set_temperature", {"temperature": 24.5}),
             ("climate", "set_fan_mode", {"fan_mode": "auto"}), ("climate", "set_swing_mode", {"swing_mode": "both"}),
             ("climate", "turn_off", {}), ("climate", "turn_on", {}),
             ("switch", "turn_on", {"entity_id": ECO}), ("switch", "turn_off", {"entity_id": "switch.aircon_purifier"})]
    for domain, service, data in calls:
        await hass.services.async_call(domain, service, {"entity_id": CLIMATE, **data}, blocking=True)
    sent = _controls(cloud)
    assert len(sent) == len(calls)
    for to, body, device in sent:
        assert (to, device) == (AC_ID, 0xAC)
        assert body[0] == 0xB0 and body[-1] == ac.crc8_854(body[:-1])
        props = {body[2 + 4 * i] for i in range(body[1])}
        assert props <= {0x01, 0x02, 0x03, 0x06, 0x08, 0x09, 0x0D, 0x0E}
    assert "Control command to Aircon (air conditioner): eco on" in caplog.text
    assert "control mode is on (air conditioner only)" in caplog.text
    assert entry.runtime_data.control_enabled


async def test_client_refuses_other_types(hass: HomeAssistant, cloud) -> None:
    """With control on, the client still refuses any device type other than the AC."""
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    entry = await _setup(hass, CONTROL)
    coordinator = entry.runtime_data
    for device, aid in ((0xDB, APPLIANCE_ID), (0xDA, APPLIANCE_ID), (0xBF, "1003"), (0xCA, "1003"),
                        (0xEA, "1003"), (0x51, "1003")):
        with pytest.raises(api.IoLifeControlDisabled, match="air conditioner"):
            await coordinator.client.send_control(aid, device, b"\x00" * 13)
    with pytest.raises(HomeAssistantError):
        await coordinator.async_send_command(APPLIANCE_ID, Command(0xDB, b"\x00" * 47, "test"))
    assert 0x0002 not in _types(cloud)


async def test_command_refreshes_status(hass: HomeAssistant, cloud) -> None:
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    await _setup(hass, CONTROL)
    cloud.body = SOFT_KEEP
    await hass.services.async_call("switch", "turn_off", {"entity_id": ECO}, blocking=True)
    types = [int.from_bytes(f[14:16], "little") for f in cloud.sent_frames]
    assert types[-3:] == [0x0002, 0x0003, 0x0003]  # then both appliances are polled
    assert hass.states.get("sensor.washer_status").state == "soft_keep"


async def test_back_to_read_only_removes_control_entities(hass: HomeAssistant, cloud) -> None:
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    registry = er.async_get(hass)
    assert registry.async_get(ECO) is not None and registry.async_get(CLIMATE) is not None
    hass.config_entries.async_update_entry(entry, options={"capture": False, "control_mode": "read_only"})
    await hass.async_block_till_done()
    assert registry.async_get(ECO) is None and registry.async_get(CLIMATE) is None
    assert registry.async_get("sensor.aircon_mode") is not None
    assert _control_entities(hass) == []


async def test_upgrade_from_0_4_removes_old_control_entities(hass: HomeAssistant, cloud) -> None:
    """A 0.4.x entry with control (and heating) on, and its control entities in the registry: the
    controls that no longer exist are removed on setup; the AC ones keep their IDs."""
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com",
                            options={**CONTROL, "allow_heating": True})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    def old(domain: str, aid: str, key: str) -> str:
        return registry.async_get_or_create(domain, DOMAIN, f"{aid}_control_{key}", config_entry=entry,
                                            suggested_object_id=f"old_{aid}_{key}").entity_id

    removed = [old("switch", APPLIANCE_ID, "washer_child_lock"), old("button", APPLIANCE_ID, "washer_start"),
               old("select", APPLIANCE_ID, "washer_course"), old("time", APPLIANCE_ID, "washer_timer_end"),
               old("number", "1003", "oven_program_menu_code"), old("button", "1003", "oven_send_program"),
               old("switch", AC_ID, "ac_dry_clean"), old("number", AC_ID, "ac_target_humidity"),
               old("button", AC_ID, "ac_filter_reset")]
    kept = [old("switch", AC_ID, "ac_eco"), old("climate", AC_ID, "air_conditioner")]
    await _setup(hass, entry=entry)
    for entity_id in removed:
        assert registry.async_get(entity_id) is None, entity_id
    for entity_id in kept:
        assert registry.async_get(entity_id) is not None, entity_id
    assert registry.async_get(kept[0]).unique_id == f"{AC_ID}_control_ac_eco"
    assert hass.states.get(kept[0]).state == "on"
    # The stored heating option is ignored, and read entities are untouched.
    assert entry.runtime_data.control_enabled and not hasattr(entry.runtime_data.client, "allow_heating")
    assert hass.states.get("sensor.washer_status").state == "drying"
    assert _types(cloud) == {0x0003}


async def test_upgrade_read_only_removes_old_control_entities(hass: HomeAssistant, cloud) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com", options={"capture": True})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    lock = registry.async_get_or_create("switch", DOMAIN, f"{APPLIANCE_ID}_control_washer_child_lock",
                                        config_entry=entry).entity_id
    await _setup(hass, entry=entry)
    assert registry.async_get(lock) is None
    assert registry.async_get("sensor.washer_status") is not None


async def test_options_change_refuses_before_reload(hass: HomeAssistant, cloud) -> None:
    """Turning control off takes effect at once, not only after the reload."""
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    old = entry.runtime_data
    assert old.control_enabled
    hass.config_entries.async_update_entry(entry, options={"capture": False})  # back to read-only
    with pytest.raises(HomeAssistantError, match="read-only"):
        await old.async_send_command(AC_ID, ac.power(False))
    await hass.async_block_till_done()
    assert 0x0002 not in _types(cloud)
    assert not entry.runtime_data.control_enabled and _control_entities(hass) == []


async def test_nothing_is_sent_on_setup_or_reload(hass: HomeAssistant, cloud, enable_all) -> None:
    _add_all(cloud)
    entry = await _setup(hass, CONTROL)
    for _ in range(2):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert len(_control_entities(hass)) == 3
    assert _types(cloud) == {0x0003}
    hass.config_entries.async_update_entry(entry, options={**CONTROL, "capture": True})
    await hass.async_block_till_done()
    assert _types(cloud) == {0x0003}


async def test_send_errors_are_raised_and_not_repeated(hass: HomeAssistant, cloud) -> None:
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    turn_on = ("switch", "turn_on", {"entity_id": ECO})
    # The appliance went offline since the last poll: one attempt, then an error.
    cloud.bodies[AC_ID] = None
    with pytest.raises(HomeAssistantError, match="offline"):
        await hass.services.async_call(*turn_on, blocking=True)
    assert len(_controls(cloud)) == 1
    # Now the AC is known to be off: its control entities are unavailable and send nothing.
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ECO).state == "unavailable"
    await hass.services.async_call(*turn_on, blocking=True)
    assert len(_controls(cloud)) == 1
    # A session that keeps expiring: the command is sent again once after logging in, no more.
    cloud.bodies[AC_ID] = AC_COOL
    await entry.runtime_data.async_refresh()
    cloud.expire_always = True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(*turn_on, blocking=True)
    assert len(_controls(cloud)) == 3


async def test_stale_status_or_wrong_appliance_is_refused(hass: HomeAssistant, cloud) -> None:
    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError, match="does not match"):
        await coordinator.async_send_command(APPLIANCE_ID, ac.power(False))  # the washer
    with pytest.raises(HomeAssistantError, match="does not match"):
        await coordinator.async_send_command("42", ac.power(False))
    # A failed poll keeps the last status for a while; never send to an appliance that did not answer.
    coordinator._states[AC_ID].failures = 1
    with pytest.raises(HomeAssistantError, match="not current"):
        await coordinator.async_send_command(AC_ID, ac.switch("eco", True))
    assert 0x0002 not in _types(cloud)


async def test_logs_and_diagnostics_carry_no_ids(hass: HomeAssistant, cloud, caplog) -> None:
    from custom_components.toshiba_iolife.diagnostics import async_get_config_entry_diagnostics

    cloud.add(AC_ID, "0xAC", "Aircon", AC_COOL)
    entry = await _setup(hass, CONTROL)
    await hass.services.async_call("switch", "turn_on", {"entity_id": ECO}, blocking=True)
    assert "Control command to Aircon" in caplog.text and "control mode is on" in caplog.text
    for secret in (APPLIANCE_ID, CREDS["email"], CREDS["password"] + " ", "S1"):
        assert secret not in caplog.text.replace("MockConfigEntry", "")
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["control"] == {"control_enabled": True}
    assert APPLIANCE_ID not in str(diag) and CREDS["email"] not in str(diag)


async def test_confirm_step_alone_enables_nothing(hass: HomeAssistant, cloud) -> None:
    """A confirmation without a pending choice (or with a non-boolean answer) leaves read-only."""
    from custom_components.toshiba_iolife.config_flow import IoLifeOptionsFlow

    flow = IoLifeOptionsFlow()
    flow.hass = hass
    result = await flow.async_step_confirm_control({"confirm": True})
    assert result["data"].get("control_mode", "read_only") == "read_only"
    flow = IoLifeOptionsFlow()
    flow.hass = hass
    flow._pending = {"capture": True, "control_mode": "allow_control"}
    result = await flow.async_step_confirm_control({"confirm": "yes"})
    assert result["data"]["control_mode"] == "read_only"


def test_options_helpers_default_to_read_only() -> None:
    from custom_components.toshiba_iolife.const import control_allowed

    for options in ({}, {"capture": True}, {"control_mode": "read_only", "allow_heating": True},
                    {"control_mode": True}, {"control_mode": "ALLOW_CONTROL"}, {"allow_heating": True}):
        assert not control_allowed(options), options
    assert control_allowed({"control_mode": "allow_control"})
    assert not api.IoLifeClient(None, "e", "p").allow_control


async def test_password_fields_are_password_selectors(hass: HomeAssistant, cloud) -> None:
    def selectors(result) -> dict[str, dict]:
        return {str(k): v.config for k, v in result["data_schema"].schema.items() if isinstance(v, TextSelector)}

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    fields = selectors(result)
    assert fields["password"]["type"] == "password" and fields["email"]["type"] == "email"

    entry = await _setup(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    assert selectors(result)["password"]["type"] == "password"


# --- Control bodies --------------------------------------------------------------------------

def test_ac_frames_match_tested_format() -> None:
    cmd = ac.power(True, "cool")
    body = cmd.body
    assert body[:10] == bytes.fromhex("b002" "01000101" "02000102")
    assert 1 <= body[10] <= 254 and body[11] == ac.crc8_854(body[:11]) and len(body) == 12
    assert ac.target_temperature(24.5).body[2:6] == bytes.fromhex("03000131")
    assert ac.fan("auto").body[2:6] == bytes.fromhex("06000166")  # meitetu: 0x66, not the app's 0x00
    assert ac.swing(True, False).body[1:10] == bytes.fromhex("02" "08000101" "09000100")
    assert ac.switch("eco", True).body[1:6] == bytes.fromhex("01" "0d000101")
    assert ac.switch("purifier", False).body[1:6] == bytes.fromhex("01" "0e000100")
    with pytest.raises(ValueError):
        ac.target_temperature(31)
    with pytest.raises(KeyError):
        ac.switch("dry_clean", True)  # only the verified switches can be built
    frame = api._frame(0xAC, body, api.CONTROL)
    assert frame[14:16] == b"\x02\x00" and frame[7] == 0xAC


def test_only_air_conditioner_controls_exist() -> None:
    assert set(CONTROLS) == {"0xAC"}
    assert {d if isinstance(d, str) else d.key for descs in CONTROLS["0xAC"].values() for d in descs} == {
        "air_conditioner", "ac_eco", "ac_purifier"}
    assert set(ac.SWITCHES) == {"eco", "purifier"}


def test_real_washer_bodies_decode() -> None:
    """Bodies read from a real washer (before start with the door open, and washing)."""
    for hexbody in (
            "00ff0200180f00380d0e030300000f4000420e000000017c1400000100000e03030e0300aaaac3c36363190a007c6d",
            "00ff0201380e003b0d0e030300000f4000420e030000502d0d00000000000e03030e0300aaaac3c36363190a0e7b6d"):
        s = db.decode(bytes.fromhex(hexbody))
        assert s.mode == "wash" and s.remaining_s in (5244, 3373)


# --- Placeholder values ----------------------------------------------------------------------

def _p(body_hex: str, values: dict[int, int]) -> bytes:
    b = bytearray.fromhex(body_hex)
    for i, v in values.items():
        b[i] = v
    return bytes(b)


def test_placeholders_are_unknown() -> None:
    from custom_components.toshiba_iolife.decoders import bf, ca, ea, t51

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
