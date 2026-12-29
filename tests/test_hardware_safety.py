"""Comprehensive pytest suite covering GridIQ hardware safety, baselines, restore & security invariants."""

from __future__ import annotations

import datetime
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

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_registry import RegistryEntry

from custom_components.gridiq.adapters.base import (
    HeatPumpIntent,
    HeatPumpIntentType,
    InverterIntent,
    InverterIntentType,
)
from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import (
    VaillantEBUSDHeatPumpAdapter,
)
from custom_components.gridiq.adapters.inverters.solax_modbus import (
    SolaxModbusInverterAdapter,
)
from custom_components.gridiq.adapters.inverters.victron_gx import (
    VictronGXInverterAdapter,
)
from custom_components.gridiq.adapters.inverters.victron_modbus import (
    VictronModbusInverterAdapter,
)
from custom_components.gridiq.config_flow import (
    _thermal_schema,
    _unified_inverter_schema,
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
    CONF_HP_HEATING_CURVE_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_INVERTER_BACKEND,
    CONF_MIN_SOC_ENTITY,
    CONF_MODBUS_HUB,
    CONF_OUTDOOR_TEMP,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_SOLAX_CONTROL_METHOD,
    CONF_SOLAX_RC_DURATION_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SOLAX_RC_TRIGGER_ENTITY,
    CONF_VEBUS_SLAVE_ID,
    CONF_WORK_MODE_ENTITY,
    EV_BACKEND_GENERIC,
    EV_CONTROL_GRIDIQ,
    HEATPUMP_BACKEND_GENERIC,
    HEATPUMP_BACKEND_VAILLANT_EBUSD,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    REG_MIN_SOC,
    SOLAX_CTRL_MODE1,
    SOLAX_CTRL_WORK_MODE,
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
    async_cancel_calibration_test,
    async_complete_decay_test,
    async_emitter_test,
    async_handback_mpc,
    async_recover_calibration_test,
    async_run_mpc,
    async_step_response_test,
)
from custom_components.gridiq.storage import GridIQStorage


def _make_coordinator(
    hass: Any, config: dict[str, Any], storage: GridIQStorage | None = None
) -> GridIQCoordinator:
    store = storage if storage is not None else GridIQStorage(hass)
    entry = ConfigEntry(entry_id="test_hub", data=config, options={})
    return GridIQCoordinator(hass, entry, store)


def _install_state_applying_services(hass: Any) -> None:
    """Update FakeHass states when number/select/climate services are called."""

    def _apply(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if not eid:
            return
        st = hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if service == "set_value":
            hass.states.set(eid, data["value"], attrs)
        elif service == "select_option":
            hass.states.set(eid, data["option"], attrs)
        elif service == "set_temperature":
            attrs["temperature"] = data["temperature"]
            hass.states.set(eid, st.state if st else "heat", attrs)
        elif service == "set_hvac_mode":
            hass.states.set(eid, data["hvac_mode"], attrs)

    hass.services.on_call = _apply


# =============================================================================
# 1. BATTERY RESERVE PROTECTION, UNREADABLE MIN SOC & MODBUS REG 2901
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


@pytest.mark.asyncio
async def test_unavailable_min_soc_on_first_dispatch_never_poisons_baseline(
    fake_hass: Any,
) -> None:
    """An unavailable Min SoC on dispatch #1 must not write 10% and poison dispatch #2's baseline."""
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
    fake_hass.states.set("sensor.batt_soc", "70")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    await async_execute_dispatch(coord)

    min_soc_calls = [
        c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.gx_min_soc"
    ]
    assert min_soc_calls == []
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None

    # Entity comes online at user's real 40% reserve -> dispatch #2 captures 40%, never 10%
    fake_hass.states.set("number.gx_min_soc", "40", {"min": 10, "max": 100})
    await async_execute_dispatch(coord)

    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 40.0
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 40.0


@pytest.mark.asyncio
async def test_original_battery_reserve_never_lowered_and_restored_on_unload_and_removal(
    fake_hass: Any,
) -> None:
    """User's pre-existing 40% reserve is never lowered to 10%/20% and is restored on unload/removal."""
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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "40", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["min_target_soc"] = 20.0  # Default, not explicitly lowered
    await async_execute_dispatch(coord)

    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 40.0
    assert float(fake_hass.states.get("number.gx_min_soc").state) >= 40.0

    # Force Charge temporarily raises Min SoC to 100%
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    # Active unload restores original 40%
    await coord.async_restore_hardware_on_unload(is_removal=False)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 40.0

    # Re-enter Force Charge then remove integration -> restores 40% and clears baseline
    await async_execute_dispatch(coord)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0
    await coord.async_restore_hardware_on_unload(is_removal=True)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 40.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None


@pytest.mark.asyncio
async def test_dispatcher_skips_with_zero_writes_when_battery_soc_unavailable(
    fake_hass: Any,
) -> None:
    """Unavailable battery SoC must skip dispatch completely with zero inverter writes."""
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
    fake_hass.states.set("sensor.batt_soc", "unavailable")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "35", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )

    coord = _make_coordinator(fake_hass, cfg)
    await async_execute_dispatch(coord)

    assert fake_hass.services.calls == []
    assert coord.data["target_export_attrs"]["decision_reason_code"] == "battery_soc_unavailable"
    assert coord.data["target_export_kw"] == 0.0


# =============================================================================
# 2. STOP PERSISTENCE ACROSS RESTART, FRESH BASELINES & MODIFIED-ONLY RESTORE
# =============================================================================


@pytest.mark.asyncio
async def test_stop_mode_persists_across_restart_and_writes_nothing_at_startup(
    fake_hass: Any,
) -> None:
    """Stop mode and manual storm-prep / VE.Bus Off must survive restarts with zero startup writes."""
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
    fake_hass.states.set("sensor.batt_soc", "75")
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
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)
    await async_execute_dispatch(coord1)

    # User selects Stop, then manually sets 80% storm reserve and VE.Bus = off
    coord1.controls["dispatcher_enable"] = False
    coord1.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord1)
    fake_hass.states.set("number.gx_min_soc", "80", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "off",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )

    # Simulate HA restart: new coordinator loads persisted storage from disk
    fake_hass.services.calls.clear()
    await storage.async_load()
    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    assert coord2.controls["dispatcher_enable"] is False
    assert coord2.controls["ess_mode"] == "Stop"
    assert coord2._kill_switch_parked is True

    await async_execute_dispatch(coord2)
    assert fake_hass.services.calls == []
    assert fake_hass.states.get("number.gx_min_soc").state == "80"
    assert fake_hass.states.get("select.gx_vebus_mode").state == "off"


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
    _install_state_applying_services(fake_hass)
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
async def test_charge_and_discharge_power_limits_restored_after_forced_slot_and_stop(
    fake_hass: Any,
) -> None:
    """Charge/discharge limits throttled in a forced slot are restored on Self-Use and Stop."""
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
        CONF_WORK_MODE_ENTITY: "select.inv_mode",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.chg_limit",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.dis_limit",
    }
    fake_hass.states.set(
        "select.inv_mode",
        "Self Use",
        {"options": ["Self Use", "Backup", "Force Charge", "Force Discharge"]},
    )
    fake_hass.states.set(
        "number.chg_limit", "5000", {"min": 0, "max": 10000, "unit_of_measurement": "W"}
    )
    fake_hass.states.set(
        "number.dis_limit", "4000", {"min": 0, "max": 10000, "unit_of_measurement": "W"}
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    baseline, _ = capture_inverter_baseline(coord)
    assert baseline["original_charge_limit"] == 5000.0
    assert baseline["original_discharge_limit"] == 4000.0

    # Throttled 2 kW charge slot sets charge limit to 2000 W
    await async_execute_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=2.0,
            restore_charge_limit=baseline["original_charge_limit"],
            restore_discharge_limit=baseline["original_discharge_limit"],
        ),
    )
    assert float(fake_hass.states.get("number.chg_limit").state) == 2000.0

    # Slot ends -> SELF_USE restores charge limit back to 5000 W
    await async_execute_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.SELF_USE,
            restore_charge_limit=baseline["original_charge_limit"],
            restore_discharge_limit=baseline["original_discharge_limit"],
        ),
    )
    assert float(fake_hass.states.get("number.chg_limit").state) == 5000.0

    # Throttled 2 kW export slot sets discharge limit to 2000 W -> Stop restores 4000 W
    await async_execute_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=2.0,
            restore_charge_limit=baseline["original_charge_limit"],
            restore_discharge_limit=baseline["original_discharge_limit"],
        ),
    )
    assert float(fake_hass.states.get("number.dis_limit").state) == 2000.0

    await async_restore_inverter_baseline(coord, reason="Stopped", clear_baseline=True, only_modified=True)
    assert float(fake_hass.states.get("number.dis_limit").state) == 4000.0


@pytest.mark.asyncio
async def test_only_modified_restore_skips_untouched_entities(fake_hass: Any) -> None:
    """Unload/removal restore only writes back entities that GridIQ actually modified."""
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
        CONF_MIN_SOC_ENTITY: "number.min_soc",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.chg_lim",
    }
    fake_hass.states.set("number.min_soc", "15", {"min": 10, "max": 100})
    fake_hass.states.set(
        "number.chg_lim", "5000", {"min": 0, "max": 10000, "unit_of_measurement": "W"}
    )
    _install_state_applying_services(fake_hass)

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


@pytest.mark.asyncio
async def test_victron_safe_park_does_not_overwrite_untouched_vebus_mode(
    fake_hass: Any,
) -> None:
    """SAFE_PARK must not force VE.Bus to On if GridIQ never modified VE.Bus mode."""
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


# =============================================================================
# 3. SOLAX FULL-RATE CHARGING & HOLD GUARD
# =============================================================================


@pytest.mark.asyncio
async def test_solax_full_rate_charge_never_sends_zero_watts(fake_hass: Any) -> None:
    """Full-rate FORCE_CHARGE (target_power_kw=None) sends max_charge_rate_kw in Mode 1 and leaves limit intact in Work Mode."""
    adapter = SolaxModbusInverterAdapter()
    _install_state_applying_services(fake_hass)

    # Mode 1 RAM
    cfg_m1 = {
        CONF_SOLAX_CONTROL_METHOD: SOLAX_CTRL_MODE1,
        CONF_SOLAX_RC_MODE_ENTITY: "select.solax_rc_mode",
        CONF_SOLAX_RC_POWER_ENTITY: "number.solax_rc_power",
        CONF_SOLAX_RC_DURATION_ENTITY: "number.solax_rc_dur",
        CONF_SOLAX_RC_TRIGGER_ENTITY: "button.solax_rc_trigger",
    }
    fake_hass.states.set(
        "select.solax_rc_mode",
        "Disabled",
        {"options": ["Disabled", "Enabled Battery Control", "Enabled Grid Control"]},
    )
    fake_hass.states.set("number.solax_rc_power", "0", {"min": -10000, "max": 10000})
    fake_hass.states.set("number.solax_rc_dur", "0", {"min": 0, "max": 3600})

    await adapter.async_execute_intent(
        fake_hass,
        cfg_m1,
        InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=None,
            max_charge_rate_kw=6.0,
        ),
    )
    assert float(fake_hass.states.get("number.solax_rc_power").state) == 6000.0

    # Work Mode
    fake_hass.services.calls.clear()
    cfg_wm = {
        CONF_SOLAX_CONTROL_METHOD: SOLAX_CTRL_WORK_MODE,
        CONF_WORK_MODE_ENTITY: "select.solax_work_mode",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.solax_chg_limit",
    }
    fake_hass.states.set(
        "select.solax_work_mode",
        "Self Use Mode",
        {"options": ["Self Use Mode", "Back Up Mode", "Force Time Use"]},
    )
    fake_hass.states.set(
        "number.solax_chg_limit", "5000", {"min": 0, "max": 10000, "unit_of_measurement": "W"}
    )

    await adapter.async_execute_intent(
        fake_hass,
        cfg_wm,
        InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=None,
            max_charge_rate_kw=6.0,
            restore_charge_limit=5000.0,
        ),
    )
    assert float(fake_hass.states.get("number.solax_chg_limit").state) == 5000.0


@pytest.mark.asyncio
async def test_solax_hold_battery_skips_min_soc_when_none(fake_hass: Any) -> None:
    """SolaX Work-Mode HOLD_BATTERY must not fall back to 100% when target_soc_pct is None."""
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


# =============================================================================
# 4. HEAT PUMP MPC SILENCE, VAILLANT NO-GUESS & VERIFIED CALIBRATION RESTORE
# =============================================================================


@pytest.mark.asyncio
async def test_mpc_off_writes_nothing_and_hands_back_once(fake_hass: Any) -> None:
    """With MPC off, async_run_mpc writes nothing; turning MPC off restores saved settings once."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.hp_flow_target",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "off",
        {"temperature": 19.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    fake_hass.states.set("number.hp_flow_target", "34.0", {"min": 15.0, "max": 60.0})
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    assert coord.controls["mpc_master_switch"] is False

    # Repeated ticks with MPC off must write nothing and leave thermostat off
    await async_run_mpc(coord)
    await async_run_mpc(coord)
    assert fake_hass.services.calls == []
    assert fake_hass.states.get("climate.hp_zone1").state == "off"

    # Turn MPC on -> saves original 34.0°C flow & mode='off', then writes MPC flow
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is True
    assert len(fake_hass.services.calls) >= 1

    # Turn MPC off -> hands back once, clears baseline; next tick writes nothing
    fake_hass.services.calls.clear()
    coord.controls["mpc_master_switch"] = False
    await async_handback_mpc(coord)
    assert float(fake_hass.states.get("number.hp_flow_target").state) == 34.0
    assert fake_hass.states.get("climate.hp_zone1").state == "off"
    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is False

    fake_hass.services.calls.clear()
    await async_run_mpc(coord)
    assert fake_hass.services.calls == []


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


@pytest.mark.asyncio
async def test_vaillant_requires_mode_for_step_and_verifies_restored_values(
    fake_hass: Any,
) -> None:
    """Vaillant refuses Step/Decay without readable mode and verifies readback values on restore."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_VAILLANT_EBUSD,
        CONF_EBUSD_PREFIX: "ebusd",
        CONF_EBUSD_OPERATING_MODE_ENTITY: "select.ebusd_hc1manualopmode",
        CONF_EBUSD_ROOM_SETPOINT_ENTITY: "number.ebusd_hc1daytemp",
    }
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


@pytest.mark.asyncio
async def test_calibration_step_and_decay_persist_across_restart_and_cancel_restores(
    fake_hass: Any,
) -> None:
    """Step test sets deadline + restores on cancel; expired test recovers & restores after restart."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "6.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 20.5, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)

    # Start step test -> boosts to 30°C and persists original 20.5°C + deadline
    await async_step_response_test(coord1)
    cal = storage.get_calibration_test()
    assert cal["active"] is True
    assert cal["test_type"] == "step"
    assert cal["ends_at"] is not None
    assert cal["original_target_temp"] == 20.5
    assert fake_hass.states.get("climate.hp_zone1").attributes["temperature"] == 30.0

    # Cancel restores original 20.5°C immediately
    await async_cancel_calibration_test(coord1, reason="user_cancelled")
    assert storage.get_calibration_test()["active"] is False
    assert fake_hass.states.get("climate.hp_zone1").attributes["temperature"] == 20.5

    # Simulate restart after an expired step test while climate entity is initially unavailable
    await async_step_response_test(coord1)
    storage.get_calibration_test()["ends_at"] = (
        datetime.datetime(2026, 12, 14, 12, 0, 0).isoformat()
    )
    await storage.async_save()

    fake_hass.states.set("climate.hp_zone1", "unavailable")
    await storage.async_load()
    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    scheduled_delays: list[float] = []
    coord2.schedule_calibration_deadline = lambda delay: scheduled_delays.append(float(delay))  # type: ignore[method-assign]

    await async_recover_calibration_test(coord2)
    assert storage.get_calibration_test()["active"] is True
    assert storage.get_calibration_test()["restore_pending"] is True
    assert scheduled_delays == [60.0]

    # Entity comes back online -> recovery retry restores 20.5°C and clears test
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 30.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    await async_recover_calibration_test(coord2)
    assert storage.get_calibration_test()["active"] is False
    assert fake_hass.states.get("climate.hp_zone1").attributes["temperature"] == 20.5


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
    _install_state_applying_services(fake_hass)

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
    _install_state_applying_services(fake_hass)
    await async_run_mpc(coord)

    assert coord.storage.get_heatpump_baseline()["mpc_has_written"] is False
    assert fake_hass.states.get("climate.hp_zone1").attributes["temperature"] == 20.5


# =============================================================================
# 5. EV SOLAR GUARD, CONFIG FLOW, ADMIN SERVICES, DECOUPLING & XSS ESCAPING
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


def test_config_flow_exposes_modbus_min_soc_and_ebusd_readback_fields() -> None:
    """Config Flow schemas must expose Modbus Min SoC and Vaillant eBUSd readback entities."""
    modbus_schema = _unified_inverter_schema(
        {CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS}, is_options=False
    )
    modbus_keys = {getattr(k, "schema", k) for k in modbus_schema.schema}
    assert CONF_MIN_SOC_ENTITY in modbus_keys

    ebusd_schema = _thermal_schema(
        {CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_VAILLANT_EBUSD}, is_options=False
    )
    ebusd_keys = {getattr(k, "schema", k) for k in ebusd_schema.schema}
    assert CONF_EBUSD_OPERATING_MODE_ENTITY in ebusd_keys
    assert CONF_EBUSD_ROOM_SETPOINT_ENTITY in ebusd_keys
    assert CONF_HP_FLOW_SETPOINT_ENTITY in ebusd_keys
    assert CONF_HP_HEATING_CURVE_ENTITY in ebusd_keys


def test_seed_services_registered_as_admin_with_validation_schemas(
    fake_hass: Any,
) -> None:
    """All seed_* services require admin registration and reject HTML/XSS date payloads."""
    import custom_components.gridiq as gridiq_init

    # Reject HTML/XSS strings in _validate_safe_date
    assert gridiq_init._validate_safe_date("2026-12-14") == "2026-12-14"
    for bad in ("<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "2026;DROP"):
        raised = False
        try:
            gridiq_init._validate_safe_date(bad)
        except vol.Invalid:
            raised = True
        assert raised, f"_validate_safe_date failed to reject {bad!r}"

    # Verify service registration routes seed_* strictly through async_register_admin_service
    registered_std: dict[str, Any] = {}
    registered_admin: dict[str, Any] = {}

    fake_hass.services.async_register = (
        lambda domain, name, handler, schema=None: registered_std.setdefault(name, schema)
    )
    orig_admin_reg = gridiq_init.ha_service.async_register_admin_service
    try:
        gridiq_init.ha_service.async_register_admin_service = (
            lambda hass, domain, name, handler, schema=None: registered_admin.__setitem__(
                name, schema
            )
        )
        fake_hass.data["gridiq"] = {}
        gridiq_init._async_register_services(fake_hass)
    finally:
        gridiq_init.ha_service.async_register_admin_service = orig_admin_reg

    for srv in ("seed_models", "seed_load_profile", "seed_calibration_history"):
        assert srv not in registered_std
        assert srv in registered_admin
        assert registered_admin[srv] is not None


def test_engines_decoupled_from_brand_ids_and_frontend_escaped() -> None:
    """Verify engines have zero hardcoded brand IDs and all frontend cards escape dynamic strings."""
    cc_dir = Path(__file__).resolve().parent.parent / "custom_components" / "gridiq"
    disp_txt = (cc_dir / "engines" / "dispatcher.py").read_text(encoding="utf-8")
    therm_txt = (cc_dir / "engines" / "thermal_engine.py").read_text(encoding="utf-8")
    energy_js = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    thermal_js = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")

    # Engine decoupling
    assert "_VICTRON_BACKENDS" not in disp_txt
    assert "INVERTER_BACKEND_" not in disp_txt
    assert "HEATPUMP_BACKEND_" not in therm_txt

    # Energy card escaping (calendar title, dispatcher summary, solar options, segDir)
    assert "this._escHtml(liveEv.title)" in energy_js
    assert "this._escHtml(decisionSummary)" in energy_js
    assert "this._escHtml(brain.headline)" in energy_js
    assert (
        '<option value="${this._escHtml(opt)}" '
        "${opt === solarEst.current ? 'selected' : ''}>"
        '${this._escHtml(opt)}</option>'
    ) in energy_js
    assert "${segDir !== 'idle' ? ` · ${this._escHtml(segDir)}` : ''}" in energy_js

    # Thermal card escaping (room names & calibration history runs)
    assert "this._escHtml(rm.name)" in thermal_js
    assert "this._escHtml(r.date || '—')" in thermal_js
    assert "this._escHtml(r.tau ?? '—')" in thermal_js
    assert "this._escHtml(r.measured_gamma ?? '—')" in thermal_js


def test_all_native_entities_are_manufacturer_agnostic_and_migrate_legacy_ids(
    fake_hass: Any,
) -> None:
    """No native entity key or display name may contain manufacturer/supplier brand names."""
    import ast
    import custom_components.gridiq as gridiq_init

    cc_dir = Path(__file__).resolve().parent.parent / "custom_components" / "gridiq"
    forbidden = ("victron", "modbus", "vaillant", "ebusd", "eddi", "octopus", "iog", "solax")
    checked_count = 0

    for fname in ("sensor.py", "select.py", "switch.py", "number.py", "button.py"):
        tree = ast.parse((cc_dir / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.endswith("Description"):
                kw = {
                    k.arg: k.value.value
                    for k in node.keywords
                    if k.arg in ("key", "name") and isinstance(k.value, ast.Constant)
                }
                if kw:
                    checked_count += 1
                    blob = f"{kw.get('key', '')} {kw.get('name', '')}".lower()
                    for brand in forbidden:
                        assert brand not in blob, (
                            f"Brand token {brand!r} found in {fname}: {kw!r}"
                        )

    assert checked_count >= 50

    # Verify automatic legacy unique_id migration runs cleanly without duplicating entities
    reg = fake_hass._entity_registry
    migrated: dict[str, str] = {}
    reg.entities["sensor.gridiq_victron_modbus_export_register"] = RegistryEntry(
        entity_id="sensor.gridiq_victron_modbus_export_register",
        platform="gridiq",
        unique_id="test_hub_modbus_export_register",
    )
    reg.async_get_entity_id = lambda domain, platform, uid: next(
        (eid for eid, e in reg.entities.items() if e.domain == domain and e.unique_id == uid),
        None,
    )
    reg.async_update_entity = lambda eid, new_unique_id=None: migrated.__setitem__(
        eid, str(new_unique_id)
    )
    entry = ConfigEntry(entry_id="test_hub", data={}, options={})
    gridiq_init._migrate_legacy_entity_unique_ids(fake_hass, entry)
    assert (
        migrated["sensor.gridiq_victron_modbus_export_register"]
        == "test_hub_inverter_dispatch_command"
    )


def test_thermal_sensor_recovery_and_porsche_make_label(fake_hass: Any) -> None:
    """Thermal sensor recovery triggers forecast refresh and Porsche label uses Make (Integrations)."""
    from homeassistant.core import Event, State
    from custom_components.gridiq.adapters.vehicles.porsche import PorscheVehicleAdapter

    assert PorscheVehicleAdapter.display_name == "Porsche (Porsche Connect / My Porsche)"

    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_INDOOR_TEMP: "sensor.average_house_temperature",
        CONF_OUTDOOR_TEMP: "sensor.front_outdoor_temperature",
    }
    coord = _make_coordinator(fake_hass, cfg)
    coord.data["predicted_hp_attrs"] = {
        "indoor_temp_modelled": True,
        "outdoor_temp_modelled": True,
    }
    fake_hass._tasks.clear()

    ev = Event(
        {
            "entity_id": "sensor.average_house_temperature",
            "old_state": State("sensor.average_house_temperature", "unknown"),
            "new_state": State("sensor.average_house_temperature", "20.4"),
        }
    )
    coord._handle_thermal_sensor_ready(ev)
    assert len(fake_hass._tasks) == 1
    fake_hass._tasks[0].close()


# =============================================================================
# 6. V0.7.6 RESTORE VERIFICATION, RETRY, UNLOAD CLEAR & MPC MODIFIED-ONLY HANDBACK
# =============================================================================


@pytest.mark.asyncio
async def test_stop_retains_baseline_and_retries_when_inverter_offline_then_verifies(
    fake_hass: Any,
) -> None:
    """Stop must NOT clear saved baseline when inverter is offline; retries via @callback until readback matches."""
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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "40", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 40.0
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    # Inverter goes offline when user selects Stop
    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "unavailable", {"min": -32000, "max": 32000})
    coord.controls["dispatcher_enable"] = False
    coord.controls["ess_mode"] = "Stop"

    scheduled_callbacks: list[Any] = []
    import custom_components.gridiq.engines.dispatcher as disp_mod

    orig_call_later = disp_mod.async_call_later

    def _capture_call_later(_hass: Any, _delay: float, action: Any) -> Any:
        scheduled_callbacks.append(action)
        return lambda: None

    disp_mod.async_call_later = _capture_call_later
    try:
        await async_execute_dispatch(coord)
    finally:
        disp_mod.async_call_later = orig_call_later

    base_after_fail = coord.storage.get_inverter_baseline()
    assert base_after_fail["original_min_soc_pct"] == 40.0
    assert "min_soc" in coord.storage.get_modified_inverter_fields()
    assert base_after_fail["restore_pending"] is True
    assert coord._kill_switch_parked is False
    assert len(scheduled_callbacks) == 1
    assert getattr(scheduled_callbacks[0], "_hass_callback", False) is True

    # Even if user toggles Auto before restore completes, saved 40% is NOT overwritten by 100%
    fake_hass.states.set("number.gx_min_soc", "100", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "3000", {"min": -32000, "max": 32000})
    coord.controls["dispatcher_enable"] = True
    coord.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 40.0

    # Now user presses Stop while inverter is online -> restores 40% & 0W, confirms readback, clears baseline
    coord.controls["dispatcher_enable"] = False
    coord.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 40.0
    assert float(fake_hass.states.get("number.gx_grid_setpoint").state) == 0.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert coord.storage.get_inverter_baseline()["restore_pending"] is False
    assert coord.storage.get_modified_inverter_fields() == set()
    assert coord._kill_switch_parked is True


@pytest.mark.asyncio
async def test_victron_modbus_partial_failure_marks_fields_before_write_and_verifies_min_soc(
    fake_hass: Any,
) -> None:
    """Fields are marked before writing; Victron Modbus checks both setpoint and Min SoC + readback."""
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS,
        CONF_MODBUS_HUB: "victron",
        CONF_GX_SLAVE_ID: 100,
        CONF_VEBUS_SLAVE_ID: 227,
        CONF_MIN_SOC_ENTITY: "sensor.victron_ess_min_soc",
    }
    fake_hass.states.set("sensor.victron_ess_min_soc", "25", {"unit_of_measurement": "%"})
    coord = _make_coordinator(fake_hass, cfg)
    capture_inverter_baseline(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 25.0

    def _fail_setpoint(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "modbus" and service == "write_register":
            if data.get("address") == 2700:
                raise RuntimeError("setpoint write timeout")
            if data.get("address") == REG_MIN_SOC:
                fake_hass.states.set(
                    "sensor.victron_ess_min_soc",
                    str(data["value"] / 10.0),
                    {"unit_of_measurement": "%"},
                )

    fake_hass.services.on_call = (_fail_setpoint)
    outcome = await async_execute_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=3.0,
            target_soc_pct=100.0,
        ),
    )
    assert outcome.applied is False
    assert "min_soc" in coord.storage.get_modified_inverter_fields()
    assert float(fake_hass.states.get("sensor.victron_ess_min_soc").state) == 100.0

    def _fail_min_soc(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "modbus" and service == "write_register":
            if data.get("address") == REG_MIN_SOC:
                raise RuntimeError("min_soc write failed")

    fake_hass.services.on_call = (_fail_min_soc)
    res_fail = await async_restore_inverter_baseline(
        coord, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_fail is not None and res_fail.applied is False
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 25.0
    assert coord.storage.get_inverter_baseline()["restore_pending"] is True

    def _apply_modbus(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "modbus" and service == "write_register" and data.get("address") == REG_MIN_SOC:
            fake_hass.states.set(
                "sensor.victron_ess_min_soc",
                str(data["value"] / 10.0),
                {"unit_of_measurement": "%"},
            )

    fake_hass.services.on_call = (_apply_modbus)
    res_ok = await async_restore_inverter_baseline(
        coord, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_ok is not None and res_ok.applied is True
    assert float(fake_hass.states.get("sensor.victron_ess_min_soc").state) == 25.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert coord.storage.get_modified_inverter_fields() == set()


@pytest.mark.asyncio
async def test_unload_clears_saved_baseline_so_manual_changes_while_disabled_are_preserved(
    fake_hass: Any,
) -> None:
    """Confirmed restore on unload clears saved baseline & modified_fields so later removal/Stop never reverts user's manual change."""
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
    fake_hass.states.set("sensor.batt_soc", "60")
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
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)
    coord1.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord1)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    await coord1.async_restore_hardware_on_unload(is_removal=False)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert storage.get_modified_inverter_fields() == set()

    fake_hass.states.set("number.gx_min_soc", "50", {"min": 10, "max": 100})
    fake_hass.services.calls.clear()

    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    await coord2.async_restore_hardware_on_unload(is_removal=True)
    assert fake_hass.services.calls == []
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 50.0

    coord2.controls["dispatcher_enable"] = False
    coord2.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord2)
    assert fake_hass.services.calls == []
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 50.0


@pytest.mark.asyncio
async def test_mpc_flow_handback_never_overwrites_untouched_thermostat_or_curve_and_retry_is_callback(
    fake_hass: Any,
) -> None:
    """Flow-control MPC only writes flow setpoint; handback & reload never re-enable a thermostat turned off by user, and retry uses @callback."""
    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.hp_flow_target",
        CONF_HP_HEATING_CURVE_ENTITY: "number.hp_curve",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 21.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    fake_hass.states.set("number.hp_flow_target", "34.0", {"min": 15.0, "max": 60.0})
    fake_hass.states.set("number.hp_curve", "0.5", {"min": 0.1, "max": 1.5})
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    assert coord.storage.get_modified_heatpump_fields() == {"flow_setpoint"}

    fake_hass.states.set(
        "climate.hp_zone1",
        "off",
        {"temperature": 18.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    fake_hass.states.set("number.hp_curve", "0.4", {"min": 0.1, "max": 1.5})
    fake_hass.services.calls.clear()

    await coord.async_restore_hardware_on_unload(is_removal=False)
    called_eids = [c[2].get("entity_id") for c in fake_hass.services.calls]
    assert "number.hp_flow_target" in called_eids
    assert "climate.hp_zone1" not in called_eids
    assert "number.hp_curve" not in called_eids
    assert fake_hass.states.get("climate.hp_zone1").state == "off"
    assert float(fake_hass.states.get("number.hp_curve").state) == 0.4
    assert float(fake_hass.states.get("number.hp_flow_target").state) == 34.0

    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    fake_hass.states.set("number.hp_flow_target", "unavailable", {"min": 15.0, "max": 60.0})
    coord.controls["mpc_master_switch"] = False

    mpc_callbacks: list[Any] = []
    import custom_components.gridiq.engines.thermal_engine as th_mod

    orig_th_call_later = th_mod.async_call_later

    def _capture_th_call_later(_hass: Any, _delay: float, action: Any) -> Any:
        mpc_callbacks.append(action)
        return lambda: None

    th_mod.async_call_later = _capture_th_call_later
    try:
        await async_handback_mpc(coord)
    finally:
        th_mod.async_call_later = orig_th_call_later

    assert len(mpc_callbacks) == 1
    assert getattr(mpc_callbacks[0], "_hass_callback", False) is True


# =============================================================================
# 7. V0.7.7 DELAYED READBACK, 3-WAY LAST-WRITTEN CHECK, MANUAL CANCEL & SOLAX FIX
# =============================================================================


def _install_delayed_state_services(
    hass: Any, *, apply_on_poll: int = 2
) -> tuple[list[tuple[str, str, dict[str, Any]]], list[dict[str, Any]]]:
    """Record service calls WITHOUT updating hass.states immediately; flush pending updates via returned queue."""
    pending: list[dict[str, Any]] = []
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def _record(domain: str, service: str, data: dict[str, Any]) -> None:
        calls.append((domain, service, dict(data)))
        pending.append({"domain": domain, "service": service, "data": dict(data), "remaining": apply_on_poll})

    hass.services.on_call = _record
    return calls, pending


def _flush_pending_once(hass: Any, pending: list[dict[str, Any]]) -> None:
    """Decrement delay ticks on pending simulated device replies and apply those reaching 0."""
    still: list[dict[str, Any]] = []
    for item in pending:
        item["remaining"] -= 1
        if item["remaining"] > 0:
            still.append(item)
            continue
        data = item["data"]
        service = item["service"]
        domain = item["domain"]
        if domain == "modbus" and service == "write_register":
            if data.get("address") == REG_MIN_SOC:
                st = hass.states.get("sensor.victron_ess_min_soc")
                attrs = dict(st.attributes) if st else {}
                val = data["value"] / 10.0 if attrs.get("unit_of_measurement") == "%" else data["value"]
                hass.states.set("sensor.victron_ess_min_soc", str(val), attrs)
            continue
        eid = data.get("entity_id")
        if not eid:
            continue
        st = hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if service == "set_value":
            hass.states.set(eid, str(data["value"]), attrs)
        elif service == "select_option":
            hass.states.set(eid, str(data["option"]), attrs)
        elif service == "set_temperature":
            attrs["temperature"] = data["temperature"]
            hass.states.set(eid, st.state if st else "heat", attrs)
        elif service == "set_hvac_mode":
            hass.states.set(eid, str(data["hvac_mode"]), attrs)
    pending[:] = still


@pytest.mark.asyncio
async def test_victron_gx_delayed_readback_confirms_within_settle_window(
    fake_hass: Any,
) -> None:
    """GX MQTT reply arriving after 2 polls confirms cleanly on Stop with zero retry timer scheduled."""
    import custom_components.gridiq.engines.dispatcher as disp_mod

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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]}
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0
    assert coord.storage.get_inverter_last_written("min_soc") == 100.0
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    # Switch to delayed-reply service behavior (simulates GX MQTT round-trip)
    _calls, pending = _install_delayed_state_services(fake_hass, apply_on_poll=2)
    scheduled: list[Any] = []
    orig_sleep = disp_mod.asyncio.sleep
    orig_call_later = disp_mod.async_call_later
    orig_timeout = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC
    orig_poll = disp_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _flush_pending_once(fake_hass, pending)

    disp_mod.asyncio.sleep = _fast_sleep
    disp_mod.async_call_later = lambda _h, _d, cb: (scheduled.append(cb) or (lambda: None))
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    disp_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)
    finally:
        disp_mod.asyncio.sleep = orig_sleep
        disp_mod.async_call_later = orig_call_later
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_timeout
        disp_mod._RESTORE_VERIFY_POLL_SEC = orig_poll

    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert float(fake_hass.states.get("number.gx_grid_setpoint").state) == 0.0
    assert coord.storage.get_inverter_baseline()["restore_pending"] is False
    assert coord.storage.get_modified_inverter_fields() == set()
    assert coord._kill_switch_parked is True
    assert scheduled == []


@pytest.mark.asyncio
async def test_victron_modbus_delayed_sensor_2901_readback_confirms_within_settle_window(
    fake_hass: Any,
) -> None:
    """Victron Modbus 15s-polled sensor 2901 updating after write settles cleanly with zero pending state."""
    import custom_components.gridiq.engines.dispatcher as disp_mod

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS,
        CONF_MODBUS_HUB: "victron",
        CONF_GX_SLAVE_ID: 100,
        CONF_VEBUS_SLAVE_ID: 227,
        CONF_MIN_SOC_ENTITY: "sensor.victron_ess_min_soc",
    }
    fake_hass.states.set("sensor.victron_ess_min_soc", "25", {"unit_of_measurement": "%"})
    coord = _make_coordinator(fake_hass, cfg)
    capture_inverter_baseline(coord)

    def _apply_now(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "modbus" and service == "write_register" and data.get("address") == REG_MIN_SOC:
            fake_hass.states.set(
                "sensor.victron_ess_min_soc", str(data["value"] / 10.0), {"unit_of_measurement": "%"}
            )

    fake_hass.services.on_call = _apply_now
    await async_execute_inverter_intent(
        coord,
        InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.0, target_soc_pct=100.0),
    )
    assert coord.storage.get_inverter_last_written("min_soc") == 100.0

    _calls, pending = _install_delayed_state_services(fake_hass, apply_on_poll=2)
    orig_sleep = disp_mod.asyncio.sleep
    orig_timeout = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC
    orig_poll = disp_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _flush_pending_once(fake_hass, pending)

    disp_mod.asyncio.sleep = _fast_sleep
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    disp_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        res = await async_restore_inverter_baseline(
            coord, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
        )
    finally:
        disp_mod.asyncio.sleep = orig_sleep
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_timeout
        disp_mod._RESTORE_VERIFY_POLL_SEC = orig_poll

    assert res is not None and res.applied is True
    assert float(fake_hass.states.get("sensor.victron_ess_min_soc").state) == 25.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert coord.storage.get_modified_inverter_fields() == set()


@pytest.mark.asyncio
async def test_unload_timeout_then_user_sets_50_pct_preserved_on_removal_and_reenable(
    fake_hass: Any,
) -> None:
    """If unload readback never updates before timeout, user later setting 50% is NEVER overwritten on removal or re-enable."""
    import custom_components.gridiq.engines.dispatcher as disp_mod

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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]}
    )
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)
    coord1.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord1)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    _install_delayed_state_services(fake_hass, apply_on_poll=99)
    orig_timeout = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    try:
        await coord1.async_restore_hardware_on_unload(is_removal=False)
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_timeout

    assert storage.get_inverter_baseline()["restore_pending"] is True
    assert storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0
    assert storage.get_inverter_last_written("min_soc") == 100.0

    # User sets reserve to 50% on inverter while GridIQ is disabled
    fake_hass.states.set("number.gx_min_soc", "50", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.services.calls.clear()

    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    await coord2.async_restore_hardware_on_unload(is_removal=True)
    min_soc_writes = [
        c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.gx_min_soc"
    ]
    assert min_soc_writes == []
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 50.0
    assert storage.get_inverter_baseline()["original_min_soc_pct"] is None

    # Repeat for re-enable (Auto) -> fresh baseline captures 50%!
    storage2 = GridIQStorage(fake_hass)
    _install_state_applying_services(fake_hass)
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    c_a = _make_coordinator(fake_hass, cfg, storage=storage2)
    c_a.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(c_a)
    _install_delayed_state_services(fake_hass, apply_on_poll=99)
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    try:
        await c_a.async_restore_hardware_on_unload(is_removal=False)
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_timeout

    fake_hass.states.set("number.gx_min_soc", "50", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    _install_state_applying_services(fake_hass)
    c_b = _make_coordinator(fake_hass, cfg, storage=storage2)
    c_b.controls["dispatcher_enable"] = True
    c_b.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(c_b)
    assert c_b.storage.get_inverter_baseline()["original_min_soc_pct"] == 50.0


@pytest.mark.asyncio
async def test_stop_retry_preserves_user_80_pct_storm_reserve_and_manual_select_cancels_retry(
    fake_hass: Any,
) -> None:
    """Stop retry leaves external 80% storm reserve alone; async_write_manual_min_soc clears min_soc & cancels retry."""
    import custom_components.gridiq.engines.dispatcher as disp_mod
    from custom_components.gridiq.engines.dispatcher import async_write_manual_min_soc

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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]}
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)

    _install_delayed_state_services(fake_hass, apply_on_poll=99)
    orig_timeout = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC
    orig_call_later = disp_mod.async_call_later
    cancelled = []
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    disp_mod.async_call_later = lambda _h, _d, _cb: (lambda: cancelled.append(True))
    try:
        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)
        assert coord.storage.get_inverter_baseline()["restore_pending"] is True

        fake_hass.states.set("number.gx_min_soc", "80", {"min": 10, "max": 100})
        fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
        fake_hass.services.calls.clear()

        await async_execute_dispatch(coord)
        assert [c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.gx_min_soc"] == []
        assert float(fake_hass.states.get("number.gx_min_soc").state) == 80.0
        assert coord.storage.get_inverter_baseline()["restore_pending"] is False
        assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_timeout
        disp_mod.async_call_later = orig_call_later

    # (b) GridIQ's own Battery Minimum Reserve SoC select cancels pending min_soc restore & retry
    _install_state_applying_services(fake_hass)
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    coord2 = _make_coordinator(fake_hass, cfg)
    coord2.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord2)
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})

    cancelled2 = []
    disp_mod.async_call_later = lambda _h, _d, _cb: (lambda: cancelled2.append(True))
    try:
        coord2.controls["dispatcher_enable"] = False
        coord2.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord2)
        assert coord2.storage.get_inverter_baseline()["restore_pending"] is True
        assert coord2.storage.get_modified_inverter_fields() == {"min_soc"}

        _install_state_applying_services(fake_hass)
        fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
        await async_write_manual_min_soc(coord2, 80.0)
        assert float(fake_hass.states.get("number.gx_min_soc").state) == 80.0
        assert coord2.storage.get_inverter_baseline()["original_min_soc_pct"] is None
        assert coord2.storage.get_modified_inverter_fields() == set()
        assert coord2.storage.get_inverter_baseline()["restore_pending"] is False
        assert len(cancelled2) == 1
    finally:
        disp_mod.async_call_later = orig_call_later


@pytest.mark.asyncio
async def test_offline_inverter_still_at_last_written_rewrites_original_on_retry(
    fake_hass: Any,
) -> None:
    """Offline entity is NOT mistaken for a user edit; when it returns at last_written (100%), retry restores original (20%)."""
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
    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]}
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)

    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})
    coord.controls["dispatcher_enable"] = False
    coord.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["restore_pending"] is True
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0

    fake_hass.states.set("number.gx_min_soc", "100", {"min": 10, "max": 100})
    await async_execute_dispatch(coord)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert coord.storage.get_inverter_baseline()["restore_pending"] is False
    assert coord.storage.get_modified_inverter_fields() == set()


@pytest.mark.asyncio
async def test_heat_pump_delayed_handback_on_unload_no_dangling_timer_and_user_edit_preserved(
    fake_hass: Any,
) -> None:
    """HP handback waits for delayed readback, schedules no timer on unload, and preserves user-edited flow setpoint."""
    import custom_components.gridiq.engines.thermal_engine as th_mod

    cfg = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_zone1",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.hp_flow_target",
        CONF_INDOOR_TEMP: "sensor.indoor_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
    }
    fake_hass.states.set("sensor.indoor_temp", "20.0")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set(
        "climate.hp_zone1",
        "heat",
        {"temperature": 21.0, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0},
    )
    fake_hass.states.set("number.hp_flow_target", "34.0", {"min": 15.0, "max": 60.0})
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord = _make_coordinator(fake_hass, cfg, storage=storage)
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    assert storage.get_heatpump_last_written("flow_setpoint") is not None

    _calls, pending = _install_delayed_state_services(fake_hass, apply_on_poll=2)
    timers: list[Any] = []
    orig_sleep = th_mod.asyncio.sleep
    orig_cl = th_mod.async_call_later
    orig_to = th_mod._RESTORE_VERIFY_TIMEOUT_SEC
    orig_poll = th_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _flush_pending_once(fake_hass, pending)

    th_mod.asyncio.sleep = _fast_sleep
    th_mod.async_call_later = lambda _h, _d, cb: (timers.append(cb) or (lambda: None))
    th_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    th_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        await coord.async_restore_hardware_on_unload(is_removal=False)
    finally:
        th_mod.asyncio.sleep = orig_sleep
        th_mod.async_call_later = orig_cl
        th_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_to
        th_mod._RESTORE_VERIFY_POLL_SEC = orig_poll

    assert float(fake_hass.states.get("number.hp_flow_target").state) == 34.0
    assert storage.get_heatpump_baseline()["handback_pending"] is False
    assert timers == []

    # (b) Unload while HP target is offline -> keeps handback_pending=True, ZERO dangling timer!
    _install_state_applying_services(fake_hass)
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)
    fake_hass.states.set("number.hp_flow_target", "unavailable", {"min": 15.0, "max": 60.0})
    timers2: list[Any] = []
    th_mod.async_call_later = lambda _h, _d, cb: (timers2.append(cb) or (lambda: None))
    try:
        await coord.async_restore_hardware_on_unload(is_removal=False)
    finally:
        th_mod.async_call_later = orig_cl

    assert storage.get_heatpump_baseline()["handback_pending"] is True
    assert timers2 == []

    # (c) User edits flow target to 40.0 while disabled -> next handback leaves 40.0 untouched & clears!
    fake_hass.states.set("number.hp_flow_target", "40.0", {"min": 15.0, "max": 60.0})
    fake_hass.services.calls.clear()
    await async_handback_mpc(coord, schedule_retry=False)
    assert fake_hass.services.calls == []
    assert float(fake_hass.states.get("number.hp_flow_target").state) == 40.0
    assert storage.get_heatpump_baseline()["handback_pending"] is False


@pytest.mark.asyncio
async def test_solax_mode1_and_sofar_passive_stop_ignore_unwritten_charge_discharge_limits(
    fake_hass: Any,
) -> None:
    """SolaX Mode 1 and Sofar Passive never write/check mapped charge/discharge limits during Stop."""
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_SOLAX_CONTROL_METHOD,
        CONF_SOLAX_PASSIVE_GRID_ENTITY,
        CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
        CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
        CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
        CONF_SOLAX_RC_DURATION_ENTITY,
        CONF_SOLAX_RC_MODE_ENTITY,
        CONF_SOLAX_RC_POWER_ENTITY,
        CONF_SOLAX_RC_TRIGGER_ENTITY,
        CONF_WORK_MODE_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
        SOLAX_CTRL_MODE1,
        SOLAX_CTRL_SOFAR_PASSIVE,
    )

    for method in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE):
        cfg = {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS,
            CONF_SOLAX_CONTROL_METHOD: method,
            CONF_WORK_MODE_ENTITY: "select.solax_work_mode",
            CONF_MIN_SOC_ENTITY: "number.solax_min_soc",
            CONF_CHARGE_POWER_LIMIT_ENTITY: "number.solax_chg_limit",
            CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.solax_dis_limit",
            CONF_SOLAX_RC_MODE_ENTITY: "select.solax_rc_mode",
            CONF_SOLAX_RC_POWER_ENTITY: "number.solax_rc_power",
            CONF_SOLAX_RC_DURATION_ENTITY: "number.solax_rc_duration",
            CONF_SOLAX_RC_TRIGGER_ENTITY: "button.solax_rc_trigger",
            CONF_SOLAX_PASSIVE_GRID_ENTITY: "number.sofar_grid",
            CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY: "number.sofar_max_batt",
            CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY: "number.sofar_min_batt",
            CONF_SOLAX_PASSIVE_UPDATE_ENTITY: "button.sofar_commit",
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_PV_DAILY: "sensor.pv_daily",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
        }
        fake_hass.states.set("sensor.batt_soc", "50")
        fake_hass.states.set("sensor.batt_pwr", "0")
        fake_hass.states.set("sensor.pv_pwr", "0")
        fake_hass.states.set("sensor.pv_daily", "0")
        fake_hass.states.set("sensor.grid_pwr", "0")
        fake_hass.states.set("sensor.home_pwr", "400")
        fake_hass.states.set("select.solax_work_mode", "Self Use", {"options": ["Self Use", "Passive", "Manual"]})
        fake_hass.states.set("select.solax_rc_mode", "Disabled", {"options": ["Disabled", "Enabled Battery Control", "Enabled Grid Control", "Enabled No Discharge"]})
        fake_hass.states.set("number.solax_rc_power", "0", {"min": -10000, "max": 10000})
        fake_hass.states.set("number.solax_rc_duration", "600", {"min": 60, "max": 3600})
        fake_hass.states.set("number.sofar_grid", "0", {"min": -10000, "max": 10000})
        fake_hass.states.set("number.sofar_max_batt", "0", {"min": -10000, "max": 10000})
        fake_hass.states.set("number.sofar_min_batt", "0", {"min": -10000, "max": 10000})
        fake_hass.states.set("number.solax_min_soc", "20", {"min": 10, "max": 100})
        fake_hass.states.set("number.solax_chg_limit", "3000", {"unit_of_measurement": "W", "min": 0, "max": 10000})
        fake_hass.states.set("number.solax_dis_limit", "3000", {"unit_of_measurement": "W", "min": 0, "max": 10000})
        _install_state_applying_services(fake_hass)

        coord = _make_coordinator(fake_hass, cfg)
        coord.controls["ess_mode"] = "Force Charge"
        await async_execute_dispatch(coord)

        mods = coord.storage.get_modified_inverter_fields()
        assert "charge_limit" not in mods, f"{method} must not mark charge_limit modified"
        assert "discharge_limit" not in mods, f"{method} must not mark discharge_limit modified"

        fake_hass.states.set("number.solax_chg_limit", "1500", {"unit_of_measurement": "W", "min": 0, "max": 10000})
        fake_hass.states.set("number.solax_dis_limit", "2000", {"unit_of_measurement": "W", "min": 0, "max": 10000})

        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)

        assert coord.storage.get_inverter_baseline()["restore_pending"] is False
        assert coord._kill_switch_parked is True
        assert float(fake_hass.states.get("number.solax_chg_limit").state) == 1500.0
        assert float(fake_hass.states.get("number.solax_dis_limit").state) == 2000.0


def test_v077_docs_images_exist_and_version_badge_matches() -> None:
    """Ensure manifest/VERSION == 0.7.7, zero broken doc images, no dev-only battery-learning refs on main, and accurate pytest badge."""
    import json
    import re
    from pathlib import Path
    from custom_components.gridiq.const import VERSION

    root_dir = Path(__file__).resolve().parents[1]
    manifest = json.loads((root_dir / "custom_components" / "gridiq" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == VERSION == "0.7.7"

    imgs_dir = root_dir / "docs" / "images"
    actual_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    for doc_rel in ("README.md", "docs/USER_GUIDE.md"):
        dtxt = (root_dir / doc_rel).read_text(encoding="utf-8")
        assert "battery-learning-3d.png" not in dtxt
        assert "battery-learning-heatmap.png" not in dtxt
        for ref in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not ref.startswith("http"):
                assert Path(ref).name in actual_imgs, f"Missing image {ref} in {doc_rel}"

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    total_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    assert f"pytest-{total_tests}%20passing" in rm_txt
    assert f"**{total_tests} `pytest` tests**" in rm_txt
