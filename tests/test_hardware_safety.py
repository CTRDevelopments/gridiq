"""Comprehensive pytest suite for GridIQ v0.7.4 baseline, adapter & safety invariants."""

from __future__ import annotations

from pathlib import Path
import types
from typing import Any

try:
    import pytest
except ImportError:  # pragma: no cover
    pytest = types.SimpleNamespace(
        fixture=lambda fn: fn,
        mark=types.SimpleNamespace(asyncio=lambda fn: fn),
    )

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_registry import RegistryEntry

from custom_components.gridiq.adapters.base import (
    InverterIntent,
    InverterIntentType,
)
from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import (
    VaillantEBUSDHeatPumpAdapter,
)
from custom_components.gridiq.adapters.inverters.victron_modbus import (
    VictronModbusInverterAdapter,
)
from custom_components.gridiq.const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EBUSD_OPERATING_MODE_ENTITY,
    CONF_EBUSD_PREFIX,
    CONF_EBUSD_ROOM_SETPOINT_ENTITY,
    CONF_ENABLE_EV,
    CONF_ENABLE_HEAT_PUMP,
    CONF_EV1_CONTROL,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_POWER,
    CONF_EV_STATUS_ENTITY,
    CONF_GRID_POWER,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_SLAVE_ID,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HEATPUMP_BACKEND,
    CONF_HOME_POWER,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_INVERTER_BACKEND,
    CONF_MIN_SOC_ENTITY,
    CONF_MODBUS_HUB,
    CONF_OUTDOOR_TEMP,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_VEBUS_SLAVE_ID,
    EV_BACKEND_GENERIC,
    EV_CONTROL_GRIDIQ,
    HEATPUMP_BACKEND_GENERIC,
    HEATPUMP_BACKEND_VAILLANT_EBUSD,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    REG_MIN_SOC,
)
from custom_components.gridiq.coordinator import GridIQCoordinator
from custom_components.gridiq.engines.dispatcher import (
    async_execute_dispatch,
    async_restore_inverter_baseline,
)
from custom_components.gridiq.engines.ev_engine import async_run_ev_controller
from custom_components.gridiq.engines.inverter_adapter import (
    async_execute_inverter_intent,
    capture_inverter_baseline,
)
from custom_components.gridiq.engines.thermal_engine import (
    async_begin_decay_test,
    async_complete_decay_test,
    async_emitter_test,
    async_handback_mpc,
    async_run_mpc,
    async_step_response_test,
)
from custom_components.gridiq.storage import GridIQStorage


def _make_coordinator(hass: Any, config: dict[str, Any]) -> GridIQCoordinator:
    storage = GridIQStorage(hass)
    entry = ConfigEntry(entry_id="test_hub", data=config, options={})
    return GridIQCoordinator(hass, entry, storage)


# =============================================================================
# 1. VICTRON MODBUS READABLE MIN SOC & NEVER-WRITE-UNTIL-READ GUARD
# =============================================================================


def test_victron_modbus_min_soc_discovery_and_read_scaling(fake_hass: Any) -> None:
    """Victron Modbus exposes CONF_MIN_SOC_ENTITY, discovers Reg 2901, and scales % vs 0.1%."""
    adapter = VictronModbusInverterAdapter()
    assert CONF_MIN_SOC_ENTITY in adapter.field_keys({})

    fake_hass._entity_registry.entities["sensor.victron_ess_minimum_soc_2901"] = RegistryEntry(
        entity_id="sensor.victron_ess_minimum_soc_2901",
        platform="modbus",
        unique_id="victron_2901",
    )
    found = adapter.discover(fake_hass)
    assert found[CONF_MIN_SOC_ENTITY] == "sensor.victron_ess_minimum_soc_2901"

    # Raw 0.1% Modbus register scale (800 -> 80.0%)
    fake_hass.states.set("sensor.victron_ess_minimum_soc_2901", "800")
    assert adapter.read_min_soc(fake_hass, found) == 80.0

    # Percentage scale (25 -> 25.0%)
    fake_hass.states.set(
        "sensor.victron_ess_minimum_soc_2901", "25", {"unit_of_measurement": "%"}
    )
    assert adapter.read_min_soc(fake_hass, found) == 25.0

    # Unavailable -> None
    fake_hass.states.set("sensor.victron_ess_minimum_soc_2901", "unavailable")
    assert adapter.read_min_soc(fake_hass, found) is None


@pytest.mark.asyncio
async def test_dispatcher_never_writes_min_soc_until_original_is_read(fake_hass: Any) -> None:
    """Dispatcher must never write Reg 2901 Min SoC when original_min_soc_pct cannot be read."""
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS,
        CONF_MODBUS_HUB: "victron",
        CONF_GX_SLAVE_ID: 100,
        CONF_VEBUS_SLAVE_ID: 227,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_PV_DAILY: "sensor.pv_daily",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_MIN_SOC_ENTITY: "sensor.victron_ess_minimum_soc_2901",
    }
    fake_hass.states.set("sensor.batt_soc", "65")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "500")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("sensor.victron_ess_minimum_soc_2901", "unavailable")

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(coord)

    min_soc_writes = [
        c for c in fake_hass.services.calls if c[2].get("address") == REG_MIN_SOC
    ]
    assert min_soc_writes == []
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None

    # Once readable (300 -> 30.0%), baseline is captured and Min SoC writes unlock
    fake_hass.states.set("sensor.victron_ess_minimum_soc_2901", "300")
    await async_execute_dispatch(coord)

    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 30.0
    min_soc_writes_after = [
        c for c in fake_hass.services.calls if c[2].get("address") == REG_MIN_SOC
    ]
    assert len(min_soc_writes_after) >= 1


# =============================================================================
# 2. FRESH BASELINE ON RE-ACTIVATION & SAFE STOP / UNLOAD / REMOVAL
# =============================================================================


@pytest.mark.asyncio
async def test_fresh_baseline_on_reactivation_and_stop_protects_manual_settings(
    fake_hass: Any,
) -> None:
    """Stop restores & clears baseline; manual changes while stopped are preserved & re-captured on Auto."""
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_PV_DAILY: "sensor.pv_daily",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
    }
    fake_hass.states.set("sensor.batt_soc", "50")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )

    def _apply_call(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if service == "set_value" and eid:
            st = fake_hass.states.get(eid)
            fake_hass.states.set(eid, data["value"], st.attributes if st else {})
        elif service == "select_option" and eid:
            st = fake_hass.states.get(eid)
            fake_hass.states.set(eid, data["option"], st.attributes if st else {})

    fake_hass.services.on_call = _apply_call
    coord = _make_coordinator(fake_hass, cfg)

    # 1. Active dispatch captures original 20% baseline
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0

    # 2. Switch to Stop -> restores 20% and clears saved baseline
    coord.controls["dispatcher_enable"] = False
    coord.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord)

    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert coord._kill_switch_parked is True

    # 3. User manually sets 80% storm prep and VE.Bus = off while stopped
    fake_hass.states.set("number.gx_min_soc", "80", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "off",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )

    # Removing/unloading while stopped must NOT overwrite manual storm-prep settings
    await coord.async_restore_hardware_on_unload(is_removal=True)
    assert fake_hass.states.get("number.gx_min_soc").state == "80"
    assert fake_hass.states.get("select.gx_vebus_mode").state == "off"

    # 4. User taps Auto -> captures fresh 80% baseline
    coord.controls["dispatcher_enable"] = True
    coord.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 80.0


def test_capture_inverter_baseline_preserves_zero_power_limits(fake_hass: Any) -> None:
    """A pre-existing 0 W / 0 kW charge or discharge limit must be captured (not skipped)."""
    cfg = {
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.chg_limit",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.dis_limit",
    }
    fake_hass.states.set("number.chg_limit", "0")
    fake_hass.states.set("number.dis_limit", "0.0")
    coord = _make_coordinator(fake_hass, cfg)

    baseline, changed = capture_inverter_baseline(coord)
    assert changed is True
    assert baseline["original_charge_limit"] == 0.0
    assert baseline["original_discharge_limit"] == 0.0


@pytest.mark.asyncio
async def test_only_modified_restore_skips_untouched_entities(fake_hass: Any) -> None:
    """Unload/removal restore only writes back entities that GridIQ actually modified."""
    cfg = {
        CONF_INVERTER_BACKEND: "generic_manual",
        CONF_MIN_SOC_ENTITY: "number.min_soc",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.chg_lim",
    }
    fake_hass.states.set("number.min_soc", "15", {"min": 10, "max": 100})
    fake_hass.states.set(
        "number.chg_lim", "5000", {"min": 0, "max": 10000, "unit_of_measurement": "W"}
    )

    def _apply_num(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if service == "set_value" and eid:
            st = fake_hass.states.get(eid)
            fake_hass.states.set(eid, data["value"], st.attributes if st else {})

    fake_hass.services.on_call = _apply_num

    coord = _make_coordinator(fake_hass, cfg)
    capture_inverter_baseline(coord)

    await async_execute_inverter_intent(
        coord,
        InverterIntent(intent=InverterIntentType.HOLD_BATTERY, target_soc_pct=80.0),
    )
    assert coord.storage.get_modified_inverter_fields() == {
        "grid_setpoint",
        "work_mode",
        "min_soc",
    }

    fake_hass.services.calls.clear()
    await async_restore_inverter_baseline(
        coord, reason="Unloaded", clear_baseline=True, only_modified=True
    )

    written_eids = [c[2].get("entity_id") for c in fake_hass.services.calls]
    assert "number.min_soc" in written_eids
    assert "number.chg_lim" not in written_eids


# =============================================================================
# 3. VAILLANT EBUSD READBACK MAPPING & NO-GUESS GUARD
# =============================================================================


@pytest.mark.asyncio
async def test_vaillant_ebusd_no_guess_refuses_mpc_and_calibration_without_baseline(
    fake_hass: Any,
) -> None:
    """Vaillant eBUSd never guesses 'auto' or 21°C and refuses MPC/calibration if unreadable."""
    adapter = VaillantEBUSDHeatPumpAdapter()
    assert CONF_EBUSD_OPERATING_MODE_ENTITY in adapter.field_keys({})
    assert CONF_EBUSD_ROOM_SETPOINT_ENTITY in adapter.field_keys({})

    cfg = {
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_VAILLANT_EBUSD,
        CONF_EBUSD_PREFIX: "ebusd",
        CONF_EBUSD_OPERATING_MODE_ENTITY: "select.ebusd_hc1manualopmode",
        CONF_EBUSD_ROOM_SETPOINT_ENTITY: "number.ebusd_hc1daytemp",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.ebusd_flowtempdesired",
    }
    fake_hass.states.set("select.ebusd_hc1manualopmode", "unavailable")
    fake_hass.states.set("number.ebusd_hc1daytemp", "unavailable")
    fake_hass.states.set("number.ebusd_flowtempdesired", "unavailable")

    snap = adapter.read_baseline(fake_hass, cfg)
    assert snap["original_hvac_mode"] is None
    assert snap["original_target_temp"] is None
    assert snap["original_flow_setpoint"] is None

    coord = _make_coordinator(fake_hass, {**cfg, CONF_ENABLE_HEAT_PUMP: True})
    coord.controls["mpc_master_switch"] = True

    await async_run_mpc(coord)
    assert fake_hass.services.calls == []
    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is False
    assert coord.data["active_target_attrs"]["decision_reason_code"] == "baseline_unavailable"

    await async_begin_decay_test(coord, immediate=True)
    await async_step_response_test(coord)
    await async_emitter_test(coord)
    assert fake_hass.services.calls == []
    assert coord.storage.get_calibration_test()["active"] is False


# =============================================================================
# 4. VERIFIED HEAT PUMP RESTORE WITH RETRY & SETPOINT RESTORE WHEN OFF
# =============================================================================


@pytest.mark.asyncio
async def test_heatpump_restore_verifies_readback_retains_on_failure_and_restores_setpoint_when_off(
    fake_hass: Any,
) -> None:
    """HP restore checks availability, restores setpoint even when mode='off', and retries until verified."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "off",
        {
            "temperature": 19.5,
            "hvac_modes": ["off", "heat", "auto"],
            "min_temp": 5.0,
            "max_temp": 30.0,
        },
    )

    coord = _make_coordinator(fake_hass, cfg)

    # Start decay test -> captures mode='off', target_temp=19.5
    await async_begin_decay_test(coord, immediate=True)
    cal = coord.storage.get_calibration_test()
    assert cal["active"] is True
    assert cal["original_hvac_mode"] == "off"
    assert cal["original_target_temp"] == 19.5

    # Entity goes unavailable when decay test tries to finish -> must retain restore_pending
    fake_hass.states.set("climate.hp_zone1", "unavailable")
    await async_complete_decay_test(coord)
    assert coord.storage.get_calibration_test()["active"] is True
    assert coord.storage.get_calibration_test()["restore_pending"] is True

    # Entity comes back online and applies service calls
    fake_hass.states.set(
        "climate.hp_zone1",
        "off",
        {
            "temperature": 5.0,
            "hvac_modes": ["off", "heat", "auto"],
            "min_temp": 5.0,
            "max_temp": 30.0,
        },
    )

    def _apply_climate(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        st = fake_hass.states.get(eid)
        if not st:
            return
        attrs = dict(st.attributes)
        state_val = st.state
        if service == "set_temperature":
            attrs["temperature"] = data["temperature"]
        elif service == "set_hvac_mode":
            state_val = data["hvac_mode"]
        fake_hass.states.set(eid, state_val, attrs)

    fake_hass.services.on_call = _apply_climate

    # Next MPC tick retries pending calibration restore and verifies readback
    await async_run_mpc(coord)
    assert coord.storage.get_calibration_test()["active"] is False
    restored_st = fake_hass.states.get("climate.hp_zone1")
    assert restored_st.state == "off"
    assert restored_st.attributes["temperature"] == 19.5


@pytest.mark.asyncio
async def test_handback_mpc_retains_baseline_and_retries_until_verified(
    fake_hass: Any,
) -> None:
    """MPC handback keeps heatpump_baseline in storage if entity is unavailable and retries on next tick."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 20.5, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is True

    # Entity becomes unavailable when user turns MPC off
    fake_hass.states.set("climate.hp_zone1", "unavailable")
    coord.controls["mpc_master_switch"] = False
    await async_handback_mpc(coord)

    hp_base = coord.storage.get_heatpump_baseline()
    assert hp_base["mpc_has_written"] is True
    assert hp_base["handback_pending"] is True

    # Entity returns online and accepts restore
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 21.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )

    def _apply_climate(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        st = fake_hass.states.get(eid)
        if not st:
            return
        attrs = dict(st.attributes)
        state_val = st.state
        if service == "set_temperature":
            attrs["temperature"] = data["temperature"]
        elif service == "set_hvac_mode":
            state_val = data["hvac_mode"]
        fake_hass.states.set(eid, state_val, attrs)

    fake_hass.services.on_call = _apply_climate
    await async_run_mpc(coord)

    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is False
    assert fake_hass.states.get("climate.hp_zone1").attributes["temperature"] == 20.5


# =============================================================================
# 5. EV SOLAR GUARD, DECOUPLING & FRONTEND ESCAPING
# =============================================================================


@pytest.mark.asyncio
async def test_ev_solar_excess_blocked_when_house_battery_soc_missing(
    fake_hass: Any,
) -> None:
    """Missing house battery SoC must not default to 50% and trigger Solar Excess EV charging."""
    cfg = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_GENERIC,
        CONF_EV_STATUS_ENTITY: "sensor.ev_status",
        CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
        CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
        CONF_EV_POWER: "sensor.ev_power",
        CONF_BATTERY_SOC: "sensor.house_batt_soc",
        CONF_PV_POWER: "sensor.pv_power",
        CONF_HOME_POWER: "sensor.home_power",
        CONF_EV1_NAME: "Test EV",
        CONF_EV1_CONTROL: EV_CONTROL_GRIDIQ,
        CONF_EV1_PLUGGED_ENTITY: "binary_sensor.ev_plugged",
    }
    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("switch.ev_charge", "off")
    fake_hass.states.set("number.ev_amps", "16", {"min": 6, "max": 32})
    fake_hass.states.set("sensor.ev_power", "0")
    fake_hass.states.set("binary_sensor.ev_plugged", "on")
    fake_hass.states.set("sensor.pv_power", "6000")
    fake_hass.states.set("sensor.home_power", "500")
    fake_hass.states.set("sensor.house_batt_soc", "unavailable")

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ev_mode"] = "Solar Excess"
    coord.controls["ev_solar_buffer_soc"] = 50.0

    attrs = await async_run_ev_controller(coord)
    assert attrs["target_amps"] == 0
    assert coord.data["ev_status"] == "Waiting for Solar"
    assert "unavailable" in attrs["reason"]


def test_engines_decoupled_from_brand_ids_and_frontend_escaped() -> None:
    """Verify dispatcher & thermal_engine have zero hardcoded brand IDs and JS escapes dynamic strings."""
    cc_dir = Path(__file__).resolve().parent.parent / "custom_components" / "gridiq"
    disp_txt = (cc_dir / "engines" / "dispatcher.py").read_text(encoding="utf-8")
    therm_txt = (cc_dir / "engines" / "thermal_engine.py").read_text(encoding="utf-8")
    js_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    assert "_VICTRON_BACKENDS" not in disp_txt
    assert "INVERTER_BACKEND_" not in disp_txt
    assert "HEATPUMP_BACKEND_" not in therm_txt

    expected_opt = (
        '<option value="${this._escHtml(opt)}" '
        "${opt === solarEst.current ? 'selected' : ''}>"
        '${this._escHtml(opt)}</option>'
    )
    assert expected_opt in js_txt
    assert "${segDir !== 'idle' ? ` · ${this._escHtml(segDir)}` : ''}" in js_txt


# =============================================================================
# 6. FINAL HARDENING: SOLAX HOLD GUARD, SAFE_PARK VE.BUS, VAILLANT VALUE VERIFY
# =============================================================================


@pytest.mark.asyncio
async def test_solax_hold_battery_skips_min_soc_when_none(fake_hass: Any) -> None:
    """SolaX Work-Mode HOLD_BATTERY must not fall back to 100% when target_soc_pct is None."""
    from custom_components.gridiq.adapters.inverters.solax_modbus import (
        SolaxModbusInverterAdapter,
    )
    from custom_components.gridiq.const import (
        CONF_SOLAX_CONTROL_METHOD,
        CONF_WORK_MODE_ENTITY,
        SOLAX_CTRL_WORK_MODE,
    )

    cfg = {
        CONF_SOLAX_CONTROL_METHOD: SOLAX_CTRL_WORK_MODE,
        CONF_WORK_MODE_ENTITY: "select.solax_work_mode",
        CONF_MIN_SOC_ENTITY: "number.solax_min_soc",
    }
    fake_hass.states.set(
        "select.solax_work_mode",
        "Self Use Mode",
        {"options": ["Self Use Mode", "Back Up Mode", "Force Time Use"]},
    )
    fake_hass.states.set("number.solax_min_soc", "unavailable", {"min": 10, "max": 100})

    adapter = SolaxModbusInverterAdapter()
    await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.HOLD_BATTERY, target_soc_pct=None),
    )

    min_soc_calls = [
        c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.solax_min_soc"
    ]
    assert min_soc_calls == []


@pytest.mark.asyncio
async def test_victron_safe_park_does_not_overwrite_untouched_vebus_mode(
    fake_hass: Any,
) -> None:
    """SAFE_PARK must not force VE.Bus to On if GridIQ never modified VE.Bus mode."""
    from custom_components.gridiq.adapters.inverters.victron_gx import (
        VictronGXInverterAdapter,
    )

    cfg = {
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
    }
    fake_hass.states.set("number.gx_grid_setpoint", "500", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "30", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "off",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )

    adapter = VictronGXInverterAdapter()
    await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.SAFE_PARK, target_soc_pct=20.0),
    )

    vebus_calls = [
        c for c in fake_hass.services.calls if c[2].get("entity_id") == "select.gx_vebus_mode"
    ]
    assert vebus_calls == []


@pytest.mark.asyncio
async def test_vaillant_requires_mode_for_step_and_verifies_restored_values(
    fake_hass: Any,
) -> None:
    """Vaillant refuses Step/Decay without readable mode and verifies readback values on restore."""
    from custom_components.gridiq.adapters.base import (
        HeatPumpIntent,
        HeatPumpIntentType,
    )

    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_VAILLANT_EBUSD,
        CONF_EBUSD_PREFIX: "ebusd",
        CONF_EBUSD_OPERATING_MODE_ENTITY: "select.ebusd_hc1manualopmode",
        CONF_EBUSD_ROOM_SETPOINT_ENTITY: "number.ebusd_hc1daytemp",
    }
    # Temp is readable, but mode is unavailable -> Step & Decay must refuse
    fake_hass.states.set("select.ebusd_hc1manualopmode", "unavailable")
    fake_hass.states.set("number.ebusd_hc1daytemp", "20.5")

    coord = _make_coordinator(fake_hass, cfg)
    await async_step_response_test(coord)
    await async_begin_decay_test(coord, immediate=True)
    assert fake_hass.services.calls == []
    assert coord.storage.get_calibration_test()["active"] is False

    # Restore verification fails if readback still reports old values after MQTT publish
    fake_hass.states.set("select.ebusd_hc1manualopmode", "manual")
    fake_hass.states.set("number.ebusd_hc1daytemp", "30.0")

    adapter = VaillantEBUSDHeatPumpAdapter()
    intent = HeatPumpIntent(
        intent=HeatPumpIntentType.RESUME_AUTO,
        restore_hvac_mode="auto",
        target_temp_c=20.5,
    )
    outcome_unverified = await adapter.async_execute_intent(fake_hass, cfg, intent)
    assert outcome_unverified.applied is False
    assert outcome_unverified.reason_code == "restore_verification_failed"

    # Once eBUSd echoes restored values back, restore verifies cleanly
    fake_hass.states.set("select.ebusd_hc1manualopmode", "auto")
    fake_hass.states.set("number.ebusd_hc1daytemp", "20.5")
    outcome_ok = await adapter.async_execute_intent(fake_hass, cfg, intent)
    assert outcome_ok.applied is True
