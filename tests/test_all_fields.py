"""Tests for the full field set (most of it disabled by default).

Bodies are synthetic, built from the field maps in toshiba-iolife-protocol/specs, except where a
test says it uses the real captured washer reply.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.toshiba_iolife.const import DOMAIN
from custom_components.toshiba_iolife.decoders import ac, bf, ca, db, ea, t51
from custom_components.toshiba_iolife.entity import IoLifeEntity

from .conftest import DRYING
from .test_experimental import AC_COOL, FRIDGE, OVEN, RICE, SENSOR51, _assert_read_only, _body

CREDS = {"email": "user@example.com", "password": "pw"}


def _patch(body_hex: str, values: dict[int, int]) -> str:
    b = bytearray.fromhex(body_hex)
    for i, v in values.items():
        b[i] = v
    return b.hex()


# Air conditioner, long (28-byte) reply with most extra bits set.
AC_FULL = _body(28, {0: 0xC0, 1: 0x01, 2: 0x23, 3: 0x50, 4: 0xB0, 5: 0x82, 6: 0x1E, 7: 0x7F, 9: 55,
                     10: 45, 11: 0x34, 12: 0x64, 13: 0x64, 14: 0x4C, 16: 0x85, 17: 0x25, 18: 0x13,
                     19: 0x10, 20: 0x20, 21: 0x0B, 24: 0xC9, 25: 0x14, 26: 0x81, 27: 0xA0})
# Fridge: power saving + auto, quick ice, ice full, lock + eco, defrosting, power 300, energy 258.
FRIDGE_FULL = _patch(FRIDGE, {1: 0x11, 5: 0x21, 6: 0x03, 7: 0x04, 9: 0x2C, 10: 0x01, 11: 0x02,
                              12: 0x01, 17: 5})
# Oven, manual menu 0x8001: time 1 = 258, temperature 1 = 200, sounds and lights.
OVEN_FULL = _patch(OVEN, {1: 0x01, 2: 0x02, 3: 4, 6: 0x01, 7: 0x02, 10: 0x00, 11: 0xC8, 14: 0xD5,
                          17: 2, 18: 3, 20: 0x02, 21: 0x07, 24: 0x02, 25: 0x04, 26: 7, 27: 1})
# Rice cooker: brand 0x13 (time / temperature brand), water hardness given as a value.
RICE_FULL = _patch(RICE, {2: 0x02, 3: 0x01, 4: 0x13, 6: 40, 7: 90, 8: 0x85, 9: 120, 10: 30,
                          11: 0x21, 12: 0x43, 13: 0x65, 25: 0x80})
# Type 0x51 with its clock at 2026-12-29 08:30.
SENSOR51_FULL = _patch(SENSOR51, {1: 30, 2: 8, 3: 29, 4: 12, 5: 0xEA, 6: 0x07})
# Washer settings: wash time 2 h, child lock + buzzer, water in tub + tub hot, auto detergent.
WASHER_SETTINGS = _patch(DRYING, {1: 0x02, 9: 0x82, 13: 0x82, 15: 0x45, 16: 0x2B, 27: 0x28,
                                  28: 0x05, 38: 0x93})

# Default-enabled washer entities before 0.3.0; these must not change.
WASHER_DEFAULT = {
    "sensor.washer_status", "sensor.washer_current_stage", "sensor.washer_time_remaining",
    "sensor.washer_finish_time", "sensor.washer_course", "sensor.washer_mode", "sensor.washer_error_code",
    "binary_sensor.washer_running", "binary_sensor.washer_door",
    "binary_sensor.washer_recalculating_time_remaining", "binary_sensor.washer_drain_filter_needs_cleaning",
    "binary_sensor.washer_dryer_filter_needs_cleaning",
}


@pytest.fixture
def enable_all():
    """Create every entity enabled, including the ones disabled by default."""
    with patch.object(IoLifeEntity, "_attr_entity_registry_enabled_default", True, create=True):
        yield


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=CREDS, unique_id="user@example.com")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)


def _s(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    assert st is not None, entity_id
    return st.state


async def test_washer_defaults_unchanged(hass: HomeAssistant, cloud) -> None:
    await _setup(hass)
    washer = {s.entity_id for s in hass.states.async_all() if "washer_" in s.entity_id}
    assert washer == WASHER_DEFAULT
    reg = er.async_get(hass)
    for entity_id in WASHER_DEFAULT:
        unique = reg.async_get(entity_id).unique_id
        assert unique.startswith("123456789012345_"), unique
    # New entities exist in the registry but are disabled.
    clock = reg.async_get("sensor.washer_appliance_clock")
    assert clock is not None and clock.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_washer_all_fields_real_reply(hass: HomeAssistant, cloud, enable_all) -> None:
    """The real captured drying reply, with every entity enabled."""
    await _setup(hass)
    assert _s(hass, "sensor.washer_status") == "drying"
    assert _s(hass, "sensor.washer_course_code") == "1"
    assert _s(hass, "sensor.washer_last_command") == "none"
    assert _s(hass, "sensor.washer_machine_status") == "pop_up"
    assert _s(hass, "sensor.washer_appliance_clock") == "20:15:00"
    assert _s(hass, "sensor.washer_default_drying") == "power_saving"
    assert _s(hass, "sensor.washer_stages_at_start") == "dry, soft_keep"
    assert _s(hass, "sensor.washer_detergent_level_raw") == "1"
    assert _s(hass, "sensor.washer_earliest_timer_end_hour") == "21"
    assert _s(hass, "sensor.washer_earliest_timer_end_minute_raw") == "5"
    assert _s(hass, "binary_sensor.washer_moisturised_finish") == "on"
    assert _s(hass, "binary_sensor.washer_15_minute_hot_water") == "on"
    assert _s(hass, "binary_sensor.washer_child_lock") == "off"

    cloud.body = WASHER_SETTINGS
    await _tick(hass)
    assert _s(hass, "sensor.washer_last_command") == "reservation_fix"
    assert _s(hass, "sensor.washer_wash_time_setting") == "120"
    assert _s(hass, "sensor.washer_wash_and_rinse_steps") == "wash_to_rinse"
    assert _s(hass, "binary_sensor.washer_ultra_fine_bubbles") == "on"
    assert _s(hass, "binary_sensor.washer_child_lock") == "on"
    assert _s(hass, "binary_sensor.washer_buzzer") == "on"
    assert _s(hass, "binary_sensor.washer_water_in_tub") == "on"
    assert _s(hass, "binary_sensor.washer_tub_hot") == "on"
    assert _s(hass, "binary_sensor.washer_drain_filter_care") == "on"
    assert _s(hass, "binary_sensor.washer_auto_detergent_dosing") == "on"
    assert _s(hass, "sensor.washer_dry_finish_adjustment_raw") == "3"
    assert _s(hass, "sensor.washer_spin_speed_adjustment_raw") == "1"
    assert _s(hass, "sensor.washer_app_course_number") == "1"
    _assert_read_only(cloud)


async def test_top_load_washer_course_table(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1005", "0xDA", "Top loader", _patch(DRYING, {3: 0x31, 15: 0x80, 28: 0xC0}))
    cloud.body = _patch(DRYING, {3: 0x31})
    await _setup(hass)
    assert _s(hass, "sensor.top_loader_course") == "hot_wash"
    assert _s(hass, "sensor.washer_course") == "other"  # not in the drum washer's course list
    assert _s(hass, "sensor.top_loader_sub_model_raw") == "3"
    assert _s(hass, "binary_sensor.top_loader_single_rinse") == "on"
    assert hass.states.get("binary_sensor.top_loader_moisturised_finish") is None
    assert hass.states.get("binary_sensor.washer_single_rinse") is None


async def test_air_conditioner_all_fields(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1001", "0xAC", "Aircon", AC_FULL)
    await _setup(hass)
    assert _s(hass, "sensor.aircon_mode") == "cool"
    assert _s(hass, "sensor.aircon_operating_mode") == "dry"
    assert _s(hass, "sensor.aircon_target_humidity") == "55"
    assert _s(hass, "binary_sensor.aircon_on_timer") == "on"
    assert _s(hass, "sensor.aircon_on_timer_time") == "150"
    assert _s(hass, "binary_sensor.aircon_off_timer") == "off"
    assert _s(hass, "sensor.aircon_off_timer_time") == "unknown"
    assert _s(hass, "sensor.aircon_vertical_swing_raw") == "3"
    assert _s(hass, "sensor.aircon_horizontal_swing_raw") == "4"
    assert _s(hass, "sensor.aircon_dehumidify_level_raw") == "5"
    assert _s(hass, "sensor.aircon_area_raw") == "3"
    assert _s(hass, "sensor.aircon_wind_radar_raw") == "1"
    assert _s(hass, "binary_sensor.aircon_eco") == "on"
    assert _s(hass, "binary_sensor.aircon_internal_drying") == "on"
    assert _s(hass, "binary_sensor.aircon_filter_full") == "on"
    assert _s(hass, "binary_sensor.aircon_circulation_fan") == "on"
    assert _s(hass, "binary_sensor.aircon_defrosting") == "on"
    assert _s(hass, "binary_sensor.aircon_radar_area_a1") == "on"
    assert _s(hass, "binary_sensor.aircon_radar_area_c2") == "on"
    assert _s(hass, "binary_sensor.aircon_radar_area_b1") == "off"
    assert _s(hass, "binary_sensor.aircon_ai_eco") == "on"
    assert _s(hass, "binary_sensor.aircon_preheating") == "on"
    _assert_read_only(cloud)


async def test_refrigerator_all_fields(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1002", "0xCA", "Fridge", FRIDGE_FULL)
    await _setup(hass)
    assert _s(hass, "sensor.fridge_ice_maker") == "ice_full"
    assert _s(hass, "sensor.fridge_ice_making_mode") == "quick"
    assert _s(hass, "sensor.fridge_fridge_setting_raw") == "3"
    assert _s(hass, "sensor.fridge_power_raw") == "300"
    assert _s(hass, "sensor.fridge_daily_energy_raw") == "258"
    assert _s(hass, "sensor.fridge_timer_raw") == "5"
    assert _s(hass, "binary_sensor.fridge_power_saving") == "on"
    assert _s(hass, "binary_sensor.fridge_auto_power_saving") == "on"
    assert _s(hass, "binary_sensor.fridge_control_lock") == "on"
    assert _s(hass, "binary_sensor.fridge_eco") == "on"
    assert _s(hass, "binary_sensor.fridge_defrosting") == "on"
    assert _s(hass, "binary_sensor.fridge_pre_cooling") == "off"
    _assert_read_only(cloud)


async def test_oven_all_fields(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    await _setup(hass)
    assert _s(hass, "sensor.oven_menu_code") == str(0x8001)
    assert _s(hass, "sensor.oven_recipe_number") == "258"
    assert _s(hass, "sensor.oven_step_number") == "4"
    assert _s(hass, "sensor.oven_cooking_time_1_raw") == "258"
    assert _s(hass, "sensor.oven_temperature_or_power_1_raw") == "200"
    assert _s(hass, "sensor.oven_cooking_strength_raw") == "unknown"  # manual menu
    assert _s(hass, "sensor.oven_screen_setting_raw") == "5"
    assert _s(hass, "sensor.oven_new_menu_announcement_raw") == "1"
    assert _s(hass, "sensor.oven_finish_adjustment_memory_raw") == "3"
    assert _s(hass, "sensor.oven_display_brightness_raw") == "7"
    assert _s(hass, "binary_sensor.oven_hot_inside") == "on"
    assert _s(hass, "binary_sensor.oven_cooling_down") == "on"
    assert _s(hass, "binary_sensor.oven_high_temperature_cooking") == "on"
    assert _s(hass, "binary_sensor.oven_completion_sound") == "on"
    assert _s(hass, "binary_sensor.oven_light_while_cooking") == "on"
    assert _s(hass, "binary_sensor.oven_key_sound") == "off"
    _assert_read_only(cloud)


async def test_oven_main_flags_enabled_by_default(hass: HomeAssistant, cloud) -> None:
    cloud.add("1003", "0xBF", "Oven", OVEN_FULL)
    await _setup(hass)
    assert _s(hass, "binary_sensor.oven_hot_inside") == "on"
    assert hass.states.get("binary_sensor.oven_key_sound") is None


async def test_rice_cooker_all_fields(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1004", "0xEA", "Rice cooker", RICE_FULL)
    await _setup(hass)
    assert _s(hass, "sensor.rice_cooker_recipe_code") == "258"
    assert _s(hass, "sensor.rice_cooker_rice_variety_raw") == "19"
    assert _s(hass, "sensor.rice_cooker_cooking_time_setting_raw") == "40"
    assert _s(hass, "sensor.rice_cooker_cooking_temperature_setting_raw") == "90"
    assert _s(hass, "sensor.rice_cooker_cooking_method_raw") == "unknown"
    assert _s(hass, "sensor.rice_cooker_water_hardness_input") == "value"
    assert _s(hass, "sensor.rice_cooker_water_hardness_raw") == "120"
    assert _s(hass, "sensor.rice_cooker_pump_time_correction_2_raw") == "2"
    assert _s(hass, "sensor.rice_cooker_additional_correction_1_raw") == "5"
    assert _s(hass, "sensor.rice_cooker_course_code") == "1"
    assert _s(hass, "binary_sensor.rice_cooker_accepts_app_commands") == "on"
    _assert_read_only(cloud)


async def test_type_51_clock(hass: HomeAssistant, cloud, enable_all) -> None:
    cloud.add("1006", "0x51", "Sensor", SENSOR51_FULL)
    await _setup(hass)
    clock = dt_util.as_local(dt_util.parse_datetime(_s(hass, "sensor.sensor_device_clock")))
    assert (clock.year, clock.month, clock.day, clock.hour, clock.minute) == (2026, 12, 29, 8, 30)
    _assert_read_only(cloud)


def test_washer_decoder_fields() -> None:
    d = db.decode(bytes.fromhex(WASHER_SETTINGS))
    assert db.wash_minutes(0x8C) == 720 and db.wash_minutes(0x81) == 60 and db.wash_minutes(45) == 45
    assert db.wash_minutes(0x80) == 0x80  # only 0x81-0x8C are hours
    assert d.wash_time_min == 120 and d.ufb and d.wash_rinse == "wash_to_rinse"
    assert d.lock and d.buzzer and d.hot_water_fifteen and not d.tub_auto_clean
    assert (d.dry_finish_adjust, d.spin_rotate_adjust, d.fungus_protect) == (3, 1, True)
    assert d.tub_hot and d.water_in_tub and not d.water_hot and not d.door_open
    assert d.drain_filter_care and d.app_course_number == 1 and d.sub_model == 0
    # b[38] = 0x93: level 3 (low nibble), note 1 (bits 4-6), auto dosing on (bit 7).
    assert (d.detergent_level, d.detergent_level_note, d.detergent_auto) == (3, 1, True)
    # b[45] = 0xAD: hour 21 (bits 3-7), minute code 5 (bits 0-2).
    assert (d.reservation_earliest_hour, d.reservation_earliest_min_code) == (21, 5)
    assert (d.reservation_latest_hour, d.reservation_latest_min_code) == (20, 1)
    assert db.decode(bytes.fromhex(_patch(DRYING, {8: 25}))).clock is None
    assert db.decode(bytes.fromhex(_patch(DRYING, {1: 0x09}))).command == "none"
    assert db.DA_PROGRAM[0x89] == "soak_2" and 0x89 not in db.PROGRAM


def test_ac_decoder_fields() -> None:
    d = ac.decode(bytes.fromhex(AC_FULL))
    assert d.real_mode == "dry" and d.target_humidity == 55
    assert (d.on_timer, d.on_timer_min, d.off_timer, d.off_timer_min) == (True, 150, False, None)
    assert d.values["fan_percent"] == 0x50
    assert d.values["high_temp_monitor_status"] == 5 and d.flags["filter_full"] is True
    assert d.values["air_monitor_status"] == 0 and d.flags["air_monitor"] is True
    assert d.values["new_no_wind_sense"] == 0 and d.values["area"] == 3
    # A 24-byte reply has no bytes 24-27: those fields are unknown, not False.
    short = ac.decode(bytes.fromhex(AC_FULL)[:24])
    assert short.flags["ai_eco"] is None and short.values["area"] is None
    assert short.flags["energy_save"] is True and short.error == 0
    # A 17-byte reply (the minimum) still decodes; later fields are unknown.
    minimal = ac.decode(bytes.fromhex(AC_COOL)[:17])
    assert minimal.flags["timer_daily"] is None and minimal.off_timer is False


def test_fridge_decoder_fields() -> None:
    d = ca.decode(bytes.fromhex(FRIDGE_FULL))
    assert d.ice_mode == "quick" and d.ice_making == "ice_full"
    assert d.flags["power_saving"] and d.flags["power_saving_auto"] and not d.flags["power_saving_out"]
    assert d.flags["lock"] and d.eco and d.flags["defrosting"] and not d.flags["defrost_moisture"]
    assert (d.power_raw, d.daily_energy_raw, d.timer_raw) == (300, 258, 5)
    short = ca.decode(bytes.fromhex(FRIDGE_FULL)[:9])
    assert (short.power_raw, short.daily_energy_raw, short.timer_raw, short.error) == (None, None, None, None)


def test_oven_decoder_fields() -> None:
    d = bf.decode(bytes.fromhex(OVEN_FULL))
    # Recipe and menu numbers are big-endian; remaining time and error code are little-endian.
    assert d.recipe_number == 0x0102 and d.menu_code == 0x8001 and d.remaining_s == 300
    assert d.manual_menu and (d.cooking_time_1, d.temp_or_power_1, d.cooking_strength) == (258, 200, None)
    auto = bf.decode(bytes.fromhex(_patch(OVEN_FULL, {4: 0x00, 5: 0x05})))
    assert not auto.manual_menu and auto.cooking_strength == 258 and auto.cooking_time_1 is None
    assert bf.decode(bytes.fromhex(_patch(OVEN_FULL, {5: 0x11}))).manual_menu is False  # 0x8011
    assert (d.screen_setting, d.new_menu_announcement, d.finish_adjustment_memory) == (5, 1, 3)
    short = bf.decode(bytes.fromhex(OVEN_FULL)[:24])
    assert short.flags["alarm_sound"] is None and short.lcd_brightness is None
    assert short.flags["caution_high_temperature"] is True


def test_rice_cooker_decoder_fields() -> None:
    d = ea.decode(bytes.fromhex(RICE_FULL))
    assert (d.rice_brand, d.cooking_time, d.cooking_temperature) == (0x13, 40, 90)
    assert (d.cooking_method, d.rice_hardness) == (None, None)
    assert (d.water_hardness_select, d.water_hardness) == ("value", 120)
    assert (d.process_time_correction_1, d.process_time_correction_2) == (3, 4)
    other = ea.decode(bytes.fromhex(_patch(RICE_FULL, {4: 0x01, 8: 0x05})))
    assert (other.cooking_method, other.rice_hardness, other.cooking_time) == (40, 90, None)
    assert (other.water_hardness_select, other.water_hardness) == ("level", 5)
    assert ea.decode(bytes.fromhex(RICE_FULL)[:25]).accepts_commands is None


def test_type_51_decoder_clock() -> None:
    d = t51.decode(bytes.fromhex(SENSOR51_FULL))
    assert d.clock is not None and (d.clock.year, d.clock.month, d.clock.hour) == (2026, 12, 8)
    assert t51.decode(bytes.fromhex(SENSOR51)).clock is None  # all zero: not a date
