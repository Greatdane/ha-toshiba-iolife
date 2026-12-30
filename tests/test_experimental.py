"""Tests for the experimental (untested on hardware) appliance types.

The status bodies here are synthetic, built from the field maps in toshiba-iolife-protocol/specs.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.toshiba_iolife import api
from custom_components.toshiba_iolife.binary_sensor import BINARY_SENSORS
from custom_components.toshiba_iolife.const import DOMAIN
from custom_components.toshiba_iolife.decoders import TYPES, ac, ca, ea, lookup
from custom_components.toshiba_iolife.sensor import MAIN, SENSORS

from .conftest import APPLIANCE_ID, DRYING

CREDS = {"email": "user@example.com", "password": "pw"}
PKG = Path(__file__).parents[1] / "custom_components" / "toshiba_iolife"


def _body(length: int, values: dict[int, int]) -> str:
    b = bytearray(length)
    for i, v in values.items():
        b[i] = v
    return b.hex()


# Air conditioner, body id 0xC0: power on, cool, fan high, target 24.0, humidity 45 %,
# indoor 25.0 (0x64), outdoor 13.6 (0x4C, tenths 6 in the high nibble of b[15]), eco + filter flag.
AC_COOL = _body(28, {0: 0xC0, 1: 0x01, 2: 0x22, 3: 0x50, 4: 0xB0, 5: 0x7F, 7: 0x7F, 10: 45,
                     11: 0x11, 13: 0x64, 14: 0x4C, 15: 0x60, 16: 0x81, 23: 0x00})
# Switched off (power bit clear); idle outdoor sensor reads 0x32.
AC_OFF = _body(28, {0: 0xC0, 2: 0x22, 3: 0x66, 4: 0xB0, 10: 45, 13: 0x64, 14: 0x32, 15: 0x00})
# Fridge: quick freezing, ice full, eco, fridge + ice doors open, no error, room 23.5 C.
FRIDGE = _body(18, {0: 0x00, 2: 0x01, 3: 3, 4: 2, 5: 0x20, 6: 0x02, 8: 0x05, 13: 0xFF, 14: 0xFF,
                    15: 235, 16: 0})
# Oven: cooking (state 4 in b[19] bits 2-4), add water, 300 time units remaining.
OVEN = _body(28, {0: 0x00, 4: 0x80, 5: 0x01, 19: 0x10, 21: 0x04, 22: 0x2C, 23: 0x01})
# Rice cooker: cooking rice, ends 18:30, 0 h 42 min 15 s remaining (all BCD).
RICE = _body(26, {0: 0x00, 14: 0x30, 15: 0x18, 16: 1, 20: 0x15, 21: 0x42, 22: 0x00, 23: 0x05})
# Type 0x51: temperature 300 (raw), light 16 (raw), battery low.
SENSOR51 = _body(12, {0: 0x00, 7: 0x2C, 8: 0x01, 9: 0x10, 11: 0x02})


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)


def _state(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    assert st is not None, entity_id
    return st.state


def _assert_read_only(cloud) -> None:
    """Every frame sent is a valid status query (message type 0x0003) with the type's query body."""
    assert cloud.sent_frames
    for frame in cloud.sent_frames:
        assert frame[:4] == b"\x55\xAA\xCC\x33"
        assert int.from_bytes(frame[14:16], "little") == 0x0003
        assert int.from_bytes(frame[-2:], "little") == api.crc16_ccitt(frame[:-2])
        body = frame[16:-2]
        if frame[7] == 0xAC:
            assert len(body) == 22 and body[:4] == bytes.fromhex("418100ff") and body[4:20] == bytes(16)
            assert 1 <= body[20] <= 254 and body[21] == ac.crc8_854(body[:21])
        else:
            assert body == b"\x00"


def _experimental(hass: HomeAssistant, entity_id: str, body_hex: str) -> None:
    attrs = hass.states.get(entity_id).attributes
    assert attrs["experimental"] is True
    assert attrs["raw"] == body_hex


async def test_air_conditioner(hass: HomeAssistant, cloud, caplog) -> None:
    cloud.add("1001", "0xAC", "Aircon", AC_COOL)
    await _setup(hass)
    assert "Aircon (air conditioner, type 0xAC) is supported only experimentally" in caplog.text
    assert _state(hass, "sensor.aircon_mode") == "cool"
    _experimental(hass, "sensor.aircon_mode", AC_COOL)
    assert _state(hass, "sensor.aircon_target_temperature") == "24.0"
    assert _state(hass, "sensor.aircon_indoor_temperature") == "25.0"
    assert _state(hass, "sensor.aircon_outdoor_temperature") == "13.6"
    assert _state(hass, "sensor.aircon_indoor_humidity") == "45"
    assert _state(hass, "sensor.aircon_fan_speed") == "high"
    assert _state(hass, "binary_sensor.aircon_power") == "on"
    assert _state(hass, "binary_sensor.aircon_filter_needs_cleaning") == "on"
    assert _state(hass, "sensor.aircon_error_code") == "0"
    # The washer keeps working next to it.
    assert _state(hass, "sensor.washer_status") == "drying"

    cloud.bodies["1001"] = AC_OFF
    await _tick(hass)
    assert _state(hass, "sensor.aircon_mode") == "off"
    assert _state(hass, "binary_sensor.aircon_power") == "off"
    assert _state(hass, "sensor.aircon_outdoor_temperature") == "unknown"
    assert _state(hass, "sensor.aircon_fan_speed") == "auto"

    # Unplugged / offline: no "off" state can be inferred for an AC, so it is unavailable.
    cloud.bodies["1001"] = None
    await _tick(hass)
    assert _state(hass, "sensor.aircon_mode") == "unavailable"
    _assert_read_only(cloud)
    assert any(f[7] == 0xAC for f in cloud.sent_frames)


async def test_refrigerator(hass: HomeAssistant, cloud) -> None:
    cloud.add("1002", "0xCA", "Fridge", FRIDGE)
    await _setup(hass)
    assert _state(hass, "sensor.fridge_cooling_mode") == "quick_freezing"
    _experimental(hass, "sensor.fridge_cooling_mode", FRIDGE)
    assert hass.states.get("sensor.fridge_cooling_mode").attributes["fridge_setting"] == 3
    assert _state(hass, "sensor.fridge_room_temperature") == "23.5"
    assert _state(hass, "sensor.fridge_ice_maker") == "ice_full"
    assert _state(hass, "binary_sensor.fridge_fridge_door") == "on"
    assert _state(hass, "binary_sensor.fridge_freezer_door") == "off"
    assert _state(hass, "binary_sensor.fridge_ice_compartment_door") == "on"
    assert _state(hass, "binary_sensor.fridge_vegetable_drawer") == "off"
    assert _state(hass, "sensor.fridge_error_code") == "unknown"  # FF FF = no error code
    _assert_read_only(cloud)


async def test_oven(hass: HomeAssistant, cloud) -> None:
    cloud.add("1003", "0xBF", "Oven", OVEN)
    await _setup(hass)
    assert _state(hass, "sensor.oven_status") == "cooking"
    _experimental(hass, "sensor.oven_status", OVEN)
    assert hass.states.get("sensor.oven_status").attributes["menu_code"] == 0x8001
    assert _state(hass, "sensor.oven_time_remaining") == "300"
    assert _state(hass, "binary_sensor.oven_running") == "on"
    assert _state(hass, "binary_sensor.oven_door") == "off"
    assert _state(hass, "binary_sensor.oven_water_tank_needs_refilling") == "on"

    cloud.bodies["1003"] = None  # display off / not connected
    await _tick(hass)
    assert _state(hass, "sensor.oven_status") == "off"
    assert hass.states.get("sensor.oven_status").attributes["experimental"] is True
    assert _state(hass, "binary_sensor.oven_door") == "unavailable"
    _assert_read_only(cloud)


async def test_rice_cooker(hass: HomeAssistant, cloud) -> None:
    cloud.add("1004", "0xEA", "Rice cooker", RICE)
    await _setup(hass)
    assert _state(hass, "sensor.rice_cooker_status") == "rice_cooking"
    _experimental(hass, "sensor.rice_cooker_status", RICE)
    assert _state(hass, "sensor.rice_cooker_time_remaining") == "43"
    finish = dt_util.parse_datetime(_state(hass, "sensor.rice_cooker_finish_time"))
    local = dt_util.as_local(finish)
    assert (local.hour, local.minute) == (18, 30)
    assert _state(hass, "binary_sensor.rice_cooker_running") == "on"
    _assert_read_only(cloud)


async def test_top_load_washer(hass: HomeAssistant, cloud) -> None:
    cloud.add("1005", "0xDA", "Top loader", DRYING)
    await _setup(hass)
    assert _state(hass, "sensor.top_loader_status") == "drying"
    _experimental(hass, "sensor.top_loader_status", DRYING)
    assert hass.states.get("sensor.top_loader_status").attributes["course_code"] == 1
    assert _state(hass, "sensor.top_loader_time_remaining") == "14"
    assert _state(hass, "binary_sensor.top_loader_door") == "off"
    _assert_read_only(cloud)
    assert {f[7] for f in cloud.sent_frames} == {0xDB, 0xDA}


async def test_type_51_sensor(hass: HomeAssistant, cloud) -> None:
    cloud.add("1006", "0x51", "Sensor", SENSOR51)
    await _setup(hass)
    assert _state(hass, "sensor.sensor_battery") == "low"
    _experimental(hass, "sensor.sensor_battery", SENSOR51)
    assert _state(hass, "sensor.sensor_temperature_raw") == "300"
    assert _state(hass, "sensor.sensor_light_raw") == "16"
    _assert_read_only(cloud)


async def test_undecodable_reply_does_not_break_setup(hass: HomeAssistant, cloud) -> None:
    # An AC that answers with something that is not a 0xC0 body, and a fridge with a short body.
    cloud.add("1001", "0xAC", "Aircon", "b1020100000101")
    cloud.add("1002", "0xCA", "Fridge", "0001")
    cloud.body = None  # and the washer is off
    entry = await _setup(hass)
    assert entry.state.name == "LOADED"
    assert _state(hass, "sensor.aircon_mode") == "unavailable"
    assert _state(hass, "sensor.aircon_indoor_temperature") == "unavailable"
    assert _state(hass, "sensor.fridge_cooling_mode") == "unavailable"
    assert _state(hass, "sensor.washer_status") == "off"
    for _ in range(5):
        await _tick(hass)
    assert _state(hass, "sensor.aircon_mode") == "unavailable"
    cloud.bodies["1001"] = AC_COOL
    await _tick(hass)
    assert _state(hass, "sensor.aircon_mode") == "cool"
    _assert_read_only(cloud)


async def test_capture_file_records_all_types(hass: HomeAssistant, cloud) -> None:
    cloud.add("1001", "0xAC", "Aircon", AC_COOL)
    cloud.add("1004", "0xEA", "Rice cooker", RICE)
    await _setup(hass)
    lines = Path(hass.config.path("toshiba_iolife_capture.csv")).read_text(encoding="utf-8").splitlines()
    assert lines[0] == "time,type,model,state,remaining_s,body_hex"
    rows = {line.split(",")[1]: line.split(",") for line in lines[1:]}
    assert rows["0xAC"][3:] == ["cool", "", AC_COOL]
    assert rows["0xEA"][3:] == ["rice_cooking", "2535", RICE]
    assert rows["0xDB"][3] == "drying"


async def test_config_flow_accepts_any_supported_type(hass: HomeAssistant, cloud) -> None:
    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResultType

    cloud.appliances = [a for a in cloud.appliances if a["id"] != APPLIANCE_ID]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["errors"] == {"base": "no_appliances"}  # only the unsupported 0xFC is left
    cloud.add("1004", "0xea", "Rice cooker", RICE)  # case-insensitive type
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.CREATE_ENTRY


def test_decoder_edge_cases() -> None:
    assert lookup("0xdb").key == "0xDB" and lookup("0xFC") is None and lookup(None) is None
    # Fridge room temperature is signed tenths.
    body = bytearray.fromhex(FRIDGE)
    body[15:17] = (0x10000 - 105).to_bytes(2, "little")
    assert ca.decode(bytes(body)).room_temperature == -10.5
    # Rice cooker without an end time (hour byte 0xFF).
    body = bytearray.fromhex(RICE)
    body[15] = 0xFF
    assert ea.decode(bytes(body)).finish_hour is None
    # AC negative outdoor temperature: (0x2B - 50) / 2 = -3.5, tenths 2 -> -3.7.
    body = bytearray.fromhex(AC_COOL)
    body[14], body[15] = 0x2B, 0x20
    assert ac.decode(bytes(body)).outdoor_temperature == -3.7
    for kind in TYPES.values():
        with pytest.raises((ValueError, IndexError)):
            kind.decode(b"\x7e")


def test_only_status_queries_exist() -> None:
    """Read-only guard: frames are built only in api.py, and the only control frame is built in
    IoLifeClient.send_control after its allow_control and air-conditioner-only checks."""
    import ast

    for path in PKG.rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        if path.name != "api.py":
            assert "\\x55\\xAA\\xCC\\x33" not in src and "_frame(" not in src, path
            assert "CONTROL_REPLY" not in src and "api.CONTROL" not in src, path
    tree = ast.parse((PKG / "api.py").read_text(encoding="utf-8"))
    control_builders = [
        fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
        for call in ast.walk(fn) if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "_frame"
        and any(isinstance(a, ast.Name) and a.id == "CONTROL" for a in call.args)]
    assert [fn.name for fn in control_builders] == ["send_control"]
    first = control_builders[0].body[1]  # after the docstring
    assert isinstance(first, ast.If) and "_allow_control" in ast.unparse(first.test)
    assert isinstance(first.body[0], ast.Raise)
    second = control_builders[0].body[2]  # then: air conditioner only
    assert isinstance(second, ast.If) and "CONTROL_TYPES" in ast.unparse(second.test)
    assert isinstance(second.body[0], ast.Raise) and api.CONTROL_TYPES == (0xAC,)
    # Control bodies are built only by the air conditioner module.
    for path in (PKG / "decoders").glob("*.py"):
        builds = "Command(" in path.read_text(encoding="utf-8").replace("class Command(", "")
        assert builds == (path.name == "ac.py"), path
    frame = api.query_frame(0xAC, ac.query_body())
    assert int.from_bytes(frame[14:16], "little") == 0x0003


def test_translations_cover_all_entities() -> None:
    strings = json.loads((PKG / "strings.json").read_text(encoding="utf-8"))
    assert strings == json.loads((PKG / "translations" / "en.json").read_text(encoding="utf-8"))
    sensors, binaries = strings["entity"]["sensor"], strings["entity"]["binary_sensor"]
    assert set(MAIN) == set(SENSORS) == set(BINARY_SENSORS) == set(TYPES)
    for key in TYPES:
        for d in (MAIN[key], *SENSORS[key]):
            assert d.key in sensors, d.key
            for option in d.options or []:
                assert option in sensors[d.key]["state"], (d.key, option)
        for d in BINARY_SENSORS[key]:
            assert d.key in binaries, d.key
    from custom_components.toshiba_iolife.control import CONTROLS

    for key, platforms in CONTROLS.items():
        for platform, descs in platforms.items():
            table = strings["entity"][str(platform)]
            for d in descs:
                k = d if isinstance(d, str) else d.key
                assert k in table and table[k]["name"], (platform, k)
                for option in getattr(d, "options", None) or []:
                    assert option in table[k]["state"], (k, option)


def test_every_query_frame_is_a_status_query() -> None:
    """Executable read-only check: every frame the integration can build is message type 0x0003."""
    for kind in TYPES.values():
        for _ in range(5):
            frame = api.query_frame(kind.device_type, kind.query_body())
            assert frame[14:16] == b"\x03\x00", kind.key
            assert frame[7] == kind.device_type


async def test_wrong_password_with_several_appliances_counts_once_per_cycle(hass: HomeAssistant, cloud) -> None:
    """With several appliances, a failed re-login is attempted once per cycle, not per appliance."""
    cloud.add("1001", "0xAC", "Aircon", AC_COOL)
    cloud.add("1002", "0xAC", "Aircon 2", AC_COOL)
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    assert len(coordinator.appliances) >= 2
    cloud.password_ok = False
    for i in range(3):
        coordinator._last_login = dt_util.utcnow() - timedelta(hours=2)
        cloud.expire_next_send = True
        await _tick(hass)
        reauth = any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())
        assert reauth == (i == 2)
