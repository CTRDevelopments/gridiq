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
    hass: Any,
    config: dict[str, Any],
    storage: GridIQStorage | None = None,
    *,
    shadow_bypass: bool = True,
) -> GridIQCoordinator:
    store = storage if storage is not None else GridIQStorage(hass)
    if shadow_bypass and not store.get_shadow_mode_bypass():
        store.set_shadow_mode_bypass(True)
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
        lambda domain, name, handler, schema=None, supports_response=None: registered_std.setdefault(name, schema)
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
# 7. V0.8.0: ASYMMETRIC MAX EXPORT / DISCHARGE RATE
# =============================================================================


@pytest.mark.asyncio
async def test_asymmetric_max_export_rate_clamps_dp_simulator_and_dispatcher(
    fake_hass: Any,
) -> None:
    """Asymmetric max_export_rate caps DP export actions, live dispatch, Force Export, and 0 kW disables export."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    imp_96 = [7.0 if (i % 48) < 12 else 30.0 for i in range(96)]
    exp_96 = [35.0 if 32 <= (i % 48) < 38 else 12.0 for i in range(96)]
    op_96 = [(i % 48) < 12 for i in range(96)]
    rates_spec = {
        "pairing_id": "test_asym",
        "label": "Test Asymmetric",
        "short_label": "Test",
        "supplier": "Test",
        "region": "C",
        "import_p": imp_96,
        "export_p": exp_96,
        "standing_charge_p": 50.0,
        "offpeak_mask": op_96,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "manual",
        "export_source": "manual",
        "import_is_dynamic": False,
        "export_is_dynamic": True,
        "supports_smart_slots": False,
        "forecast_slots_count": 0,
    }
    start_dt = datetime.datetime(2026, 12, 15, 0, 0, 0)

    # 1. DP solver with 10 kW charge / 3.6 kW export ceiling must never schedule export > 3.6 kW
    res = _solve_single_pairing_dp(
        rates_spec,
        start_sim_dt=start_dt,
        midnight_start_kwh=25.0,
        live_start_kwh=25.0,
        battery_capacity_kwh=30.0,
        floor_kwh=6.0,
        max_grid_charge_kwh=28.5,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=3.6,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=1.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.4] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
    )
    planned_exports = [abs(pt[1]) for pt in res["export_sched"] if pt[1] < 0]
    assert planned_exports, "Expected DP to schedule profitable export slots"
    assert max(planned_exports) <= 3.61

    # 2. Setting max_export_rate_kw=0.0 disables all voluntary exports in DP
    res_zero = _solve_single_pairing_dp(
        rates_spec,
        start_sim_dt=start_dt,
        midnight_start_kwh=25.0,
        live_start_kwh=25.0,
        battery_capacity_kwh=30.0,
        floor_kwh=6.0,
        max_grid_charge_kwh=28.5,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=0.0,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=1.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.4] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
    )
    assert all(pt[1] >= 0 for pt in res_zero["export_sched"])

    # 3. Live dispatcher clamps manual Force Export & Auto export to configured max_export_rate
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
    fake_hass.states.set("sensor.batt_soc", "85")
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
    coord.controls["max_charge_rate"] = 10.0
    coord.controls["max_export_rate"] = 3.6
    coord.controls["ess_mode"] = "Force Export"
    await async_execute_dispatch(coord)

    assert coord.data["target_export_kw"] == 3.6
    assert float(fake_hass.states.get("number.gx_grid_setpoint").state) == -3600.0

    # Setting max_export_rate=0.0 blocks manual Force Export cleanly
    coord.controls["max_export_rate"] = 0.0
    await async_execute_dispatch(coord)
    assert coord.data["target_export_kw"] == 0.0
    assert float(fake_hass.states.get("number.gx_grid_setpoint").state) == 0.0


def test_solax_resolve_effective_export_kw_uses_configured_max_export_rate() -> None:
    """SolaX Mode 1 / Passive export helper respects intent.max_export_rate_kw when target_power_kw is None."""
    from custom_components.gridiq.adapters.inverters.solax_modbus import (
        resolve_effective_export_kw,
    )

    assert (
        resolve_effective_export_kw(
            InverterIntent(
                intent=InverterIntentType.FORCE_EXPORT,
                target_power_kw=None,
                max_export_rate_kw=3.6,
            )
        )
        == 3.6
    )
    assert (
        resolve_effective_export_kw(
            InverterIntent(
                intent=InverterIntentType.FORCE_EXPORT,
                target_power_kw=2.5,
                max_export_rate_kw=3.6,
            )
        )
        == 2.5
    )


# =============================================================================
# 8. V0.8.0 MILESTONE 2: 7x6 SoC × TEMPERATURE CURVES, THERMAL LEARNER & 3D UI
# =============================================================================


def test_battery_temp_telemetry_discovery_and_zero_fallback(fake_hass: Any) -> None:
    """Battery temperature sensor is discovered, converts °F->°C, ignores exact 0.0, and defaults to 20°C."""
    from custom_components.gridiq.const import CONF_BATTERY_TEMP
    from custom_components.gridiq.engines.battery_learner import get_battery_temp_c

    # 1. Config Flow exposes optional battery_temperature
    gx_schema = _unified_inverter_schema(
        {CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX}, is_options=False
    )
    gx_keys = {getattr(k, "schema", k) for k in gx_schema.schema}
    assert CONF_BATTERY_TEMP in gx_keys

    # 2. Victron GX discovery finds battery temperature sensor
    fake_hass._entity_registry.entities["sensor.victron_gx_battery_temperature"] = RegistryEntry(
        entity_id="sensor.victron_gx_battery_temperature",
        platform="victron_gx",
        unique_id="vgx_batt_temp",
        device_class="temperature",
    )
    found = VictronGXInverterAdapter().discover(fake_hass)
    assert found[CONF_BATTERY_TEMP] == "sensor.victron_gx_battery_temperature"

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_TEMP: "sensor.victron_gx_battery_temperature",
    }
    coord = _make_coordinator(fake_hass, cfg)

    # Exact 0.0 (unpopulated probe) -> treated as unmeasured, defaults to 20.0 °C
    fake_hass.states.set(
        "sensor.victron_gx_battery_temperature", "0.0", {"unit_of_measurement": "°C"}
    )
    assert get_battery_temp_c(coord) == (20.0, False)

    # Real cold Celsius reading -> measured
    fake_hass.states.set(
        "sensor.victron_gx_battery_temperature", "4.2", {"unit_of_measurement": "°C"}
    )
    assert get_battery_temp_c(coord) == (4.2, True)

    # Fahrenheit reading (50 °F = 10.0 °C) -> normalized to °C
    fake_hass.states.set(
        "sensor.victron_gx_battery_temperature", "50", {"unit_of_measurement": "°F"}
    )
    assert get_battery_temp_c(coord) == (10.0, True)


def test_soc_temp_7x6_rate_curves_bilinear_and_passive_learning(
    fake_hass: Any,
) -> None:
    """7x6 curves enforce 0°C LFP charge cutoff, bilinear interpolation, and bias-free passive learning."""
    from custom_components.gridiq.const import CONF_BATTERY_TEMP
    from custom_components.gridiq.engines.battery_learner import (
        build_effective_rate_grid,
        estimate_tapered_charge_hours,
        get_effective_charge_kw,
        get_effective_discharge_kw,
        update_battery_learning,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_BATTERY_TEMP: "sensor.batt_temp",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
    }
    fake_hass.states.set("sensor.batt_soc", "50")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("sensor.batt_temp", "22.5", {"unit_of_measurement": "°C"})

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["max_charge_rate"] = 10.0
    coord.controls["max_export_rate"] = 6.0
    coord.controls["apply_learned_battery"] = True

    chg_grid, dis_grid, _, _, _, _ = build_effective_rate_grid(coord)
    assert len(chg_grid) == 6 and len(chg_grid[0]) == 7
    assert len(dis_grid) == 6 and len(dis_grid[0]) == 7

    # Below 0 °C (-2.5 °C): LFP charge cutoff is 0.0 kW; discharge is derated (~3.3 kW)
    assert get_effective_charge_kw(coord, 50.0, temp_c=-2.5) == 0.0
    assert 3.0 <= get_effective_discharge_kw(coord, 60.0, temp_c=-2.5) <= 3.6

    # Warm (22.5 °C): full 10 kW at 62.5% SoC, tapered to 5.2 kW at 92.5%, 2.2 kW at 97.5%
    assert get_effective_charge_kw(coord, 62.5, temp_c=22.5) == 10.0
    assert get_effective_charge_kw(coord, 87.5, temp_c=22.5) == 8.2
    assert get_effective_charge_kw(coord, 92.5, temp_c=22.5) == 5.2
    assert get_effective_charge_kw(coord, 97.5, temp_c=22.5) == 2.2

    # Bilinear interpolation between 92.5% (5.2 kW) and 97.5% (2.2 kW) at 95.0% -> 3.7 kW
    assert get_effective_charge_kw(coord, 95.0, temp_c=22.5) == 3.7

    # Tapered charge duration 80% -> 100% takes >1.5x longer than linear full-rate math
    taper_hrs = estimate_tapered_charge_hours(
        80.0, 100.0, 40.0, 0.90, chg_grid, temp_c=22.5, fallback_max_kw=10.0
    )
    linear_hrs = ((0.20 * 40.0) / 0.90) / 10.0
    assert taper_hrs > linear_hrs * 1.5

    # Passive learning: gentle throttled charge at 3 kW in 20-50% must NOT pull down 10 kW ceiling
    coord.data["target_export_attrs"] = {
        "export_mode": "Gentle Off-Peak Charge",
        "target_import_kw": 3.0,
    }
    t0 = datetime.datetime(2026, 12, 15, 1, 0, 0)
    for step in range(5):
        fake_hass.states.set("sensor.batt_soc", str(30.0 + step * 1.0))
        fake_hass.states.set("sensor.batt_pwr", "3000")
        update_battery_learning(coord, now=t0 + datetime.timedelta(minutes=5 * step))
    assert get_effective_charge_kw(coord, 35.0, temp_c=22.5) == 10.0

    # Passive learning: unthrottled full-rate charge at 2.5 °C capped by BMS at 2.1 kW -> learned!
    fake_hass.states.set("sensor.batt_temp", "2.5", {"unit_of_measurement": "°C"})
    coord.data["target_export_attrs"] = {"export_mode": "Scheduled Charge"}
    t1 = datetime.datetime(2026, 12, 15, 2, 0, 0)
    for step in range(5):
        fake_hass.states.set("sensor.batt_soc", str(35.0 + step * 0.5))
        fake_hass.states.set("sensor.batt_pwr", "2100")
        update_battery_learning(coord, now=t1 + datetime.timedelta(minutes=5 * step))
    assert get_effective_charge_kw(coord, 35.0, temp_c=2.5) == 2.1


def test_pack_thermal_enclosure_and_self_heating_learner(fake_hass: Any) -> None:
    """Passive thermal learner fits enclosure coupling (c0, c_out) and Joule self-heating (k_heat)."""
    from custom_components.gridiq.const import CONF_BATTERY_TEMP
    from custom_components.gridiq.engines.battery_learner import (
        get_battery_learning_payload,
        project_battery_temp_horizon,
        update_battery_learning,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_BATTERY_TEMP: "sensor.batt_temp",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_temp",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
    }
    fake_hass.states.set("sensor.batt_soc", "50")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "300")
    fake_hass.states.set("sensor.outdoor_temp", "5.0")
    fake_hass.states.set("sensor.batt_temp", "8.0", {"unit_of_measurement": "°C"})

    coord = _make_coordinator(fake_hass, cfg)

    # 1. Feed 28 hours of idle samples across 2 °C .. 14 °C outdoor -> unheated garage coupling
    t_idle = datetime.datetime(2026, 12, 10, 0, 0, 0)
    for step in range(28 * 12):  # 5-minute ticks
        now_s = t_idle + datetime.timedelta(minutes=5 * step)
        t_out = 2.0 + 12.0 * ((step % 144) / 143.0)
        t_batt = 3.0 + 0.75 * t_out
        fake_hass.states.set("sensor.outdoor_temp", f"{t_out:.1f}")
        fake_hass.states.set("sensor.batt_temp", f"{t_batt:.1f}", {"unit_of_measurement": "°C"})
        fake_hass.states.set("sensor.batt_pwr", "0")
        update_battery_learning(coord, now=now_s)

    tm = coord.storage.data["battery_learning"]["thermal_model"]
    assert tm["c_out"] is not None and 0.65 <= tm["c_out"] <= 0.85

    # 2. Feed 3 sustained 1-hour high-power charging runs at 8 kW (64 kW²h each) warming pack by +2.5 °C
    t_heat = datetime.datetime(2026, 12, 12, 0, 0, 0)
    for run_idx in range(3):
        base_r = t_heat + datetime.timedelta(hours=6 * run_idx)
        fake_hass.states.set("sensor.outdoor_temp", "5.0")
        for m in range(14):  # 0..60 min charging + idle tick at 65 min to finalize run
            p_w = 8000 if m < 12 else 0
            b_t = 6.8 + (2.5 * (min(m, 12) / 12.0))
            fake_hass.states.set("sensor.batt_pwr", str(p_w))
            fake_hass.states.set("sensor.batt_temp", f"{b_t:.2f}", {"unit_of_measurement": "°C"})
            fake_hass.states.set("sensor.batt_soc", str(30.0 + m * 1.5))
            update_battery_learning(coord, now=base_r + datetime.timedelta(minutes=5 * m))

    assert tm["heat_samples_count"] >= 3
    assert tm["k_heat"] > 0.01

    # 3. Projected horizon under sustained 8 kW charging warms above ambient baseline (capped <= +10°C)
    out_96 = [3.0] * 96
    amb_96 = project_battery_temp_horizon(4.0, out_96, tm, power_kw_horizon=[0.0] * 96, is_measured=True)
    warm_96 = project_battery_temp_horizon(4.0, out_96, tm, power_kw_horizon=[8.0] * 96, is_measured=True)
    assert warm_96[6] > amb_96[6]
    assert max(w - a for w, a in zip(warm_96, amb_96)) <= 10.01

    # 4. Payload & frontend 3D surface / logbook markers verified
    payload = get_battery_learning_payload(coord)
    assert payload["thermal"]["self_heating_active"] is True
    assert len(payload["curves"]["charge_grid"]) == 6
    assert len(payload["curves"]["charge_grid"][0]) == 7

    cc_dir = Path(__file__).resolve().parent.parent / "custom_components" / "gridiq"
    energy_js = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "_renderBatteryLearningDrawer" in energy_js
    assert "_buildBatteryRateSurfaceSvg" in energy_js
    assert "this._escHtml(q.label)" in energy_js


def test_dp_simulator_2pass_self_heating_and_cold_taper_gentle_ramp() -> None:
    """2-pass DP worker uses warmed battery horizon when cold pack self-heats during bulk charge."""
    from custom_components.gridiq.engines.simulator import _execute_multi_tariff_worker

    imp_96 = [7.0 if (i % 48) < 12 else 30.0 for i in range(96)]
    exp_96 = [35.0 if 32 <= (i % 48) < 38 else 12.0 for i in range(96)]
    op_96 = [(i % 48) < 12 for i in range(96)]
    specs = [
        {
            "pairing_id": "test_2pass",
            "label": "Test 2-Pass",
            "short_label": "Test",
            "supplier": "Test",
            "region": "C",
            "import_p": imp_96,
            "export_p": exp_96,
            "standing_charge_p": 50.0,
            "offpeak_mask": op_96,
            "confirmed_import_mask": [True] * 96,
            "confirmed_export_mask": [True] * 96,
            "import_source": "manual",
            "export_source": "manual",
            "import_is_dynamic": False,
            "export_is_dynamic": True,
            "supports_smart_slots": False,
            "forecast_slots_count": 0,
        }
    ]
    # Cold band (0_5) allows 2.8 kW, warming into 5_10 allows 6.2 kW
    chg_6x7 = [
        [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        [2.8, 2.8, 2.8, 2.6, 2.3, 1.5, 0.6],
        [6.2, 6.2, 6.2, 5.9, 5.1, 3.2, 1.4],
        [8.5, 8.5, 8.5, 8.1, 7.0, 4.4, 1.9],
        [9.6, 9.6, 9.6, 9.1, 7.9, 5.0, 2.1],
        [10.0, 10.0, 10.0, 9.5, 8.2, 5.2, 2.2],
    ]
    dis_6x7 = [[6.0] * 7 for _ in range(6)]
    tm = {
        "c0": 1.0,
        "c_out": 0.5,
        "tau_batt_hrs": 8.0,
        "k_heat": 0.12,
        "heat_samples_count": 5,
    }
    res = _execute_multi_tariff_worker(
        datetime.datetime(2026, 12, 15, 0, 0, 0).timestamp(),
        specs,
        "test_2pass",
        10.0,
        10.0,
        40.0,
        8.0,
        38.0,
        10.0,
        6.0,
        0.90,
        10.0,
        2.0,
        False,
        1.0,
        False,
        False,
        [0.4] * 96,
        [0.0] * 96,
        [False] * 96,
        [0.0] * 96,
        [0.0] * 96,
        [False] * 96,
        0,
        0.5,
        0.0,
        0.0,
        [],
        charge_grid_6x7=chg_6x7,
        discharge_grid_6x7=dis_6x7,
        batt_temp_horizon=[2.5] * 96,
        outdoor_temp_horizon=[3.0] * 96,
        thermal_model=tm,
        batt_temp_measured=True,
    )
    assert res["self_heating_pass_used"] is True
    assert res["batt_temp_max_48h"] > 5.0


@pytest.mark.asyncio
async def test_gentle_offpeak_dispatcher_avoids_throttling_when_cold_taper_tight(
    fake_hass: Any,
) -> None:
    """Gentle off-peak charging ramps to full rate when cold/high-SoC taper makes remaining time tight."""
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import CONF_BATTERY_TEMP

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_BATTERY_TEMP: "sensor.batt_temp",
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
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "on",
        {"options": ["on", "off", "charger_only", "inverter_only"]},
    )
    _install_state_applying_services(fake_hass)

    # 02:30 during 23:30-05:30 off-peak (2.0h left before 04:30 bulk_end)
    orig_now = dt_util.now
    dt_util.now = lambda: datetime.datetime(2026, 12, 15, 2, 30, 0)
    try:
        coord = _make_coordinator(fake_hass, cfg)
        coord.controls["battery_capacity"] = 40.0
        coord.controls["max_charge_rate"] = 10.0
        coord.controls["gentle_offpeak_charging"] = True
        coord.data["overnight_target_soc"] = 95.0

        # Cold (2.5 °C): charging 70%->95% (10 kWh DC) at cold taper (~2.8->1.5 kW) needs >4.5h > 2.0h
        # -> must NOT gentle-throttle, should run unthrottled Scheduled Charge
        fake_hass.states.set("sensor.batt_temp", "2.5", {"unit_of_measurement": "°C"})
        await async_execute_dispatch(coord)
        assert coord.data["target_export_attrs"]["export_mode"] == "Scheduled Charge"
        assert coord.data["target_export_attrs"]["battery_temp_c"] == 2.5

        # Warm (22.5 °C): charging 70%->95% needs ~1.35h < 1.8h -> gentle throttling engages cleanly
        fake_hass.states.set("sensor.batt_temp", "22.5", {"unit_of_measurement": "°C"})
        await async_execute_dispatch(coord)
        assert coord.data["target_export_attrs"]["export_mode"] == "Gentle Off-Peak Charge"
    finally:
        dt_util.now = orig_now


# =============================================================================
# 9. V0.8.0 MILESTONE 3: SPLIT AC<->DC INVERTER VS BATTERY DC EFFICIENCY
# =============================================================================


def test_split_ac_dc_efficiency_dc_pv_vs_ac_grid_arbitrage() -> None:
    """DC-coupled PV charging avoids double AC<->DC inverter losses while AC arbitrage pays both legs."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    # Scenario A: 10 kWh of midday DC-coupled PV surplus stored and later exported at 20p/kWh
    # With inverter_eff = 0.96 and battery_dc_rte = 0.9216 (0.96 each way):
    # - PV->DC stores 10 * 0.96 = 9.60 kWh DC
    # - DC->AC exports 9.60 * (0.96 * 0.96) = 8.847 kWh AC (88.5% PV->AC, NOT 84.9% double-AC!)
    imp_96 = [35.0] * 96
    exp_96 = [25.0 if 36 <= i < 42 else 5.0 for i in range(96)]
    op_96 = [False] * 96
    solar_96 = [5.0 if 24 <= i < 26 else 0.0 for i in range(96)]  # 2 slots x 5 kWh = 10 kWh PV
    rates_spec = {
        "pairing_id": "test_split_pv",
        "label": "Test Split PV",
        "short_label": "Test",
        "supplier": "Test",
        "region": "C",
        "import_p": imp_96,
        "export_p": exp_96,
        "standing_charge_p": 0.0,
        "offpeak_mask": op_96,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "manual",
        "export_source": "manual",
        "import_is_dynamic": False,
        "export_is_dynamic": True,
        "supports_smart_slots": False,
        "forecast_slots_count": 0,
    }
    start_dt = datetime.datetime(2026, 12, 15, 0, 0, 0)

    res_split = _solve_single_pairing_dp(
        rates_spec,
        start_sim_dt=start_dt,
        midnight_start_kwh=8.0,
        live_start_kwh=8.0,
        battery_capacity_kwh=40.0,
        floor_kwh=8.0,
        max_grid_charge_kwh=38.0,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.8493,
        arbitrage_margin_pct=5.0,
        wear_cost_p=1.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=1.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.0] * 96,
        solar_horizon=solar_96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
        inverter_eff=0.96,
        battery_dc_rte=0.9216,
    )
    # Peak SoC after 10 kWh DC-coupled PV: 8.0 + 10.0 * 0.96 = 17.6 kWh (44.0% of 40 kWh)
    assert res_split["max_soc_today_pct"] == 44.0

    # Scenario B: AC grid arbitrage break-even uses full two-way inverter loss (0.96^2 * 0.9216 = 0.8493)
    # At 10p off-peak import, 10% margin, 2p wear:
    # break_even_export = (10 / 0.8493) * 1.10 + (2 / 0.9216) = 12.95 + 2.17 = 15.12p
    assert res_split["break_even_export_p"] > 14.5


def test_passive_learner_decomposes_dc_rte_and_inverter_efficiency(
    fake_hass: Any,
) -> None:
    """Closed-loop cycle with known AC and DC energy decomposes into learned_dc_rte and learned_inverter_eff."""
    from custom_components.gridiq.engines.battery_learner import (
        get_effective_split_efficiencies,
        update_battery_learning,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
    }
    fake_hass.states.set("sensor.batt_soc", "30.0")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "0")

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["battery_capacity"] = 40.0
    coord.controls["apply_learned_battery"] = True

    t0 = datetime.datetime(2026, 12, 15, 0, 0, 0)
    # Seed initial sample at t=0
    update_battery_learning(coord, now=t0)

    # Charge for 2 hours (24 x 5-min ticks): AC grid = +10.0 kW (20.0 kWh AC in), DC battery = +9.2 kW (18.4 kWh DC in)
    # SoC rises 30.0% -> 76.0% (+46.0% = 18.4 kWh on 40 kWh pack)
    for step in range(1, 25):
        soc = 30.0 + (46.0 * (step / 24.0))
        fake_hass.states.set("sensor.batt_soc", f"{soc:.2f}")
        fake_hass.states.set("sensor.grid_pwr", "10000")
        fake_hass.states.set("sensor.batt_pwr", "9200")
        update_battery_learning(coord, now=t0 + datetime.timedelta(minutes=5 * step))
    # Idle boundary tick at 2h00m so trapezoid integration completes the charge leg cleanly
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.batt_pwr", "0")
    update_battery_learning(coord, now=t0 + datetime.timedelta(hours=2, minutes=1))

    # Discharge for 2 hours (24 x 5-min ticks): DC battery = -8.464 kW (16.928 kWh DC out -> 92% DC RTE),
    # AC grid export = -7.787 kW (15.574 kWh AC out -> 92% DC->AC leg eff => ~95.9% inverter eff)
    for step in range(1, 25):
        soc = 76.0 - (46.0 * (step / 24.0))
        fake_hass.states.set("sensor.batt_soc", f"{soc:.2f}")
        fake_hass.states.set("sensor.grid_pwr", "-8479")
        fake_hass.states.set("sensor.batt_pwr", "-8464")
        update_battery_learning(coord, now=t0 + datetime.timedelta(hours=2, minutes=5 * step))
    # Final idle tick at 4h00m so trapezoid integration completes the discharge leg cleanly
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.batt_pwr", "0")
    update_battery_learning(coord, now=t0 + datetime.timedelta(hours=4, minutes=1))

    bucket = coord.storage.data["battery_learning"]
    assert bucket["rte_samples_count"] == 1
    assert bucket["learned_dc_rte"] is not None and 0.90 <= bucket["learned_dc_rte"] <= 0.94
    assert bucket["learned_inverter_eff"] is not None and 0.94 <= bucket["learned_inverter_eff"] <= 0.98

    _, eff_inv, eff_dc_rte = get_effective_split_efficiencies(coord)
    assert 0.94 <= eff_inv <= 0.98
    assert 0.90 <= eff_dc_rte <= 0.94


# =============================================================================
# 10. V0.8.0 MILESTONE 4: DYNAMIC CAPABILITIES, BMS LIMITS & COLD-START SOC SYNC
# =============================================================================


@pytest.mark.asyncio
async def test_max_writable_reserve_soc_clamps_dispatch_and_effective_capabilities(
    fake_hass: Any,
) -> None:
    """InverterCapabilities dynamically gates optional streams and enforces max_writable_reserve_soc."""
    from dataclasses import replace as dc_replace
    from custom_components.gridiq.const import (
        CONF_BATTERY_TEMP,
        CONF_BMS_CHARGE_LIMIT_ENTITY,
    )
    from custom_components.gridiq.adapters.inverters.generic_ha import GenericHAInverterAdapter

    adapter = GenericHAInverterAdapter()
    # Unmapped optional telemetry -> capabilities auto-disabled
    caps_bare = adapter.effective_capabilities({})
    assert caps_bare.supports_battery_temp is False
    assert caps_bare.supports_bms_power_limits is False
    assert caps_bare.max_writable_reserve_soc == 100

    # Mapped optional telemetry -> capabilities enabled automatically
    caps_full = adapter.effective_capabilities(
        {
            CONF_BATTERY_TEMP: "sensor.batt_temp",
            CONF_BMS_CHARGE_LIMIT_ENTITY: "sensor.bms_ccl",
        }
    )
    assert caps_full.supports_battery_temp is True
    assert caps_full.supports_bms_power_limits is True

    # Strict BMS inverter with max_writable_reserve_soc = 98 must clamp 100% reserve writes to 98%
    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_PV_DAILY: "sensor.pv_daily",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_MIN_SOC_ENTITY: "number.strict_min_soc",
        CONF_WORK_MODE_ENTITY: "select.strict_work_mode",
    }
    fake_hass.states.set("sensor.batt_soc", "50")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.strict_min_soc", "20", {"min": 10, "max": 98})
    fake_hass.states.set(
        "select.strict_work_mode",
        "Self Use",
        {"options": ["Self Use", "Backup", "Force Charge", "Force Discharge"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"

    from custom_components.gridiq.adapters.registry import _INVERTER_MAP
    orig_caps = _INVERTER_MAP[INVERTER_BACKEND_GENERIC].capabilities
    _INVERTER_MAP[INVERTER_BACKEND_GENERIC].capabilities = dc_replace(
        orig_caps, max_writable_reserve_soc=98
    )
    try:
        # 1. Force Charge at 50% clamps dispatch target_min_soc_pct to 98%
        await async_execute_dispatch(coord)
        assert coord.data["inverter_dispatch_attrs"]["target_min_soc_pct"] == 98

        # 2. Force Charge at full (99.8%) issues HOLD_BATTERY and writes 98.0% to strict_min_soc
        fake_hass.states.set("sensor.batt_soc", "99.8")
        await async_execute_dispatch(coord)
        assert float(fake_hass.states.get("number.strict_min_soc").state) == 98.0
        assert coord.data["inverter_dispatch_attrs"]["target_min_soc_pct"] == 98
    finally:
        _INVERTER_MAP[INVERTER_BACKEND_GENERIC].capabilities = orig_caps


def test_victron_gx_prefers_min_cell_temp_and_discovers_bms_ccl_dcl_voltage(
    fake_hass: Any,
) -> None:
    """Victron GX prefers minimum_cell_temperature over maximum/cell_id and discovers CCL/DCL/Voltage."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_TEMP,
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_BMS_CHARGE_LIMIT_ENTITY,
        CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    )

    reg = fake_hass._entity_registry.entities
    reg["sensor.victron_gx_maximum_cell_temperature"] = RegistryEntry(
        entity_id="sensor.victron_gx_maximum_cell_temperature",
        platform="victron_gx",
        unique_id="vgx_max_temp",
        device_class="temperature",
    )
    reg["sensor.victron_gx_minimum_temperature_cell_id"] = RegistryEntry(
        entity_id="sensor.victron_gx_minimum_temperature_cell_id",
        platform="victron_gx",
        unique_id="vgx_min_temp_id",
    )
    reg["sensor.victron_gx_minimum_cell_temperature"] = RegistryEntry(
        entity_id="sensor.victron_gx_minimum_cell_temperature",
        platform="victron_gx",
        unique_id="vgx_min_temp",
        device_class="temperature",
    )
    reg["sensor.victron_gx_dc_bus_voltage"] = RegistryEntry(
        entity_id="sensor.victron_gx_dc_bus_voltage",
        platform="victron_gx",
        unique_id="vgx_vdc",
        device_class="voltage",
    )
    reg["sensor.victron_gx_charge_current_limit"] = RegistryEntry(
        entity_id="sensor.victron_gx_charge_current_limit",
        platform="victron_gx",
        unique_id="vgx_ccl",
        device_class="current",
    )
    reg["sensor.victron_gx_discharge_current_limit"] = RegistryEntry(
        entity_id="sensor.victron_gx_discharge_current_limit",
        platform="victron_gx",
        unique_id="vgx_dcl",
        device_class="current",
    )

    found = VictronGXInverterAdapter().discover(fake_hass)
    assert found[CONF_BATTERY_TEMP] == "sensor.victron_gx_minimum_cell_temperature"
    assert found[CONF_BATTERY_VOLTAGE_ENTITY] == "sensor.victron_gx_dc_bus_voltage"
    assert found[CONF_BMS_CHARGE_LIMIT_ENTITY] == "sensor.victron_gx_charge_current_limit"
    assert found[CONF_BMS_DISCHARGE_LIMIT_ENTITY] == "sensor.victron_gx_discharge_current_limit"


def test_bms_ccl_dcl_populates_rate_curves_while_idle_including_zero_freeze_cutoff(
    fake_hass: Any,
) -> None:
    """Mapped BMS CCL/DCL + Voltage populate 7x6 rate curves even while idle (including 0 A freeze cutoff)."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_TEMP,
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_BMS_CHARGE_LIMIT_ENTITY,
        CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    )
    from custom_components.gridiq.engines.battery_learner import (
        get_effective_charge_kw,
        update_battery_learning,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_BATTERY_TEMP: "sensor.min_cell_temp",
        CONF_BATTERY_VOLTAGE_ENTITY: "sensor.dc_bus_voltage",
        CONF_BMS_CHARGE_LIMIT_ENTITY: "sensor.bms_ccl",
        CONF_BMS_DISCHARGE_LIMIT_ENTITY: "sensor.bms_dcl",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
    }
    fake_hass.states.set("sensor.batt_soc", "92.5")
    fake_hass.states.set("sensor.batt_pwr", "0")  # Battery completely idle!
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "400")
    fake_hass.states.set("sensor.min_cell_temp", "22.5", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.dc_bus_voltage", "54.0", {"unit_of_measurement": "V"})
    # BMS reports 60 A CCL @ 54.0 V = 3.24 kW (below default 5.2 kW at 92.5% SoC)
    fake_hass.states.set("sensor.bms_ccl", "60.0", {"unit_of_measurement": "A"})
    fake_hass.states.set("sensor.bms_dcl", "200.0", {"unit_of_measurement": "A"})

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["max_charge_rate"] = 10.0
    coord.controls["max_export_rate"] = 6.0
    coord.controls["apply_learned_battery"] = True

    t0 = datetime.datetime(2026, 12, 15, 10, 0, 0)
    for step in range(5):
        update_battery_learning(coord, now=t0 + datetime.timedelta(minutes=5 * step))

    # Learned 3.24 kW at 92.5% SoC even though battery power was 0 W (idle)!
    assert abs(get_effective_charge_kw(coord, 92.5, temp_c=22.5) - 3.24) <= 0.05

    # Freeze scenario: BMS drops CCL to 0.0 A at 2.5 °C -> 0.0 kW recorded cleanly
    fake_hass.states.set("sensor.min_cell_temp", "2.5", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.batt_soc", "62.5")
    fake_hass.states.set("sensor.bms_ccl", "0.0", {"unit_of_measurement": "A"})
    t1 = datetime.datetime(2026, 12, 15, 11, 0, 0)
    for step in range(5):
        update_battery_learning(coord, now=t1 + datetime.timedelta(minutes=5 * step))
    assert get_effective_charge_kw(coord, 62.5, temp_c=2.5) == 0.0


def test_cold_start_battery_soc_recovery_triggers_oneshot_sync(fake_hass: Any) -> None:
    """When battery_soc comes online after cold boot, coordinator triggers a one-shot sync."""
    from homeassistant.core import Event, State

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
    }
    coord = _make_coordinator(fake_hass, cfg)
    coord.data["simulator_attrs"] = {"battery_soc_cold_start_fallback": True}
    fake_hass._tasks.clear()

    # Invalid/unavailable reading -> does not trigger
    ev_bad = Event(
        {
            "entity_id": "sensor.batt_soc",
            "old_state": State("sensor.batt_soc", "unknown"),
            "new_state": State("sensor.batt_soc", "unavailable"),
        }
    )
    coord._handle_battery_soc_ready(ev_bad)
    assert len(fake_hass._tasks) == 0

    # Valid reading arrives -> schedules exactly one cold-start sync task
    ev_ok = Event(
        {
            "entity_id": "sensor.batt_soc",
            "old_state": State("sensor.batt_soc", "unavailable"),
            "new_state": State("sensor.batt_soc", "86.0"),
        }
    )
    coord._handle_battery_soc_ready(ev_ok)
    assert len(fake_hass._tasks) == 1
    assert coord._soc_cold_start_sync_pending is True

    # Rapid duplicate event while sync pending -> coalesced (no duplicate task)
    coord._handle_battery_soc_ready(ev_ok)
    assert len(fake_hass._tasks) == 1
    fake_hass._tasks[0].close()


# =============================================================================
# 11. V0.8.0-BETA.4: GRID FLEXIBILITY (OCTOPUS POWER UP/DOWN & AXLE VPP)
# =============================================================================


@pytest.mark.asyncio
async def test_flexibility_octopus_auto_join_and_zero_point_guard(fake_hass: Any) -> None:
    """Auto-join enrolls paid BottlecapDave Power Down events and skips 0-point sessions."""
    from custom_components.gridiq.const import CONF_POWER_DOWN_CALENDAR
    from custom_components.gridiq.engines.flexibility import (
        async_auto_join_octoplus_events,
        collect_all_flexibility_events,
    )

    now = datetime.datetime(2026, 12, 15, 14, 0, 0)
    ev_eid = "event.octopus_energy_a_12345_octoplus_power_down_events"
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_down", "off")
    fake_hass.states.set(
        ev_eid,
        "2026-12-15T12:00:00+00:00",
        {
            "available_events": [
                {
                    "code": "PD-PAID-1",
                    "start": "2026-12-15T17:00:00",
                    "end": "2026-12-15T18:00:00",
                    "octopoints_per_kwh": 1200,
                },
                {
                    "code": "PD-ZERO-2",
                    "start": "2026-12-15T19:00:00",
                    "end": "2026-12-15T20:00:00",
                    "octopoints_per_kwh": 0,
                },
            ],
            "joined_events": [],
        },
    )

    join_calls: list[dict[str, Any]] = []

    async def _fake_join(call_data: dict[str, Any]) -> dict[str, Any]:
        join_calls.append(dict(call_data))
        return {"success": True}

    fake_hass.services.async_register(
        "octopus_energy", "join_octoplus_power_down_session_event", _fake_join
    )

    coord = _make_coordinator(
        fake_hass, {CONF_POWER_DOWN_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_down"}
    )

    assert coord.controls["flex_auto_join_octoplus"] is False
    assert await async_auto_join_octoplus_events(coord) == 0
    assert len(join_calls) == 0

    coord.controls["flex_auto_join_octoplus"] = True
    joined = await async_auto_join_octoplus_events(coord)
    assert joined == 1
    assert len(join_calls) == 1
    assert join_calls[0]["event_code"] == "PD-PAID-1"

    evs = collect_all_flexibility_events(coord, now=now)
    paid = next(e for e in evs if e.event_code == "PD-PAID-1")
    zero = next(e for e in evs if e.event_code == "PD-ZERO-2")
    assert paid.joined is True
    assert paid.reward_p_per_kwh == 150.0
    assert zero.joined is False


@pytest.mark.asyncio
async def test_flexibility_axle_vpp_short_notice_dp_precharge_and_self_dispatch(
    fake_hass: Any,
) -> None:
    """Short-notice Axle Self-Dispatch event unlocks DP pre-charging and exports during window."""
    from custom_components.gridiq.const import (
        AXLE_MODE_SELF_DISPATCH,
        CONF_AXLE_DISPATCH_MODE,
        CONF_AXLE_EVENT_ENTITY,
        CONF_ENABLE_AXLE_VPP,
    )
    from custom_components.gridiq.engines.flexibility import (
        get_active_power_down_event,
        get_effective_flexibility_events,
    )
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    now = datetime.datetime(2026, 12, 15, 15, 0, 0)
    fake_hass.states.set(
        "sensor.axle_vpp_event",
        "2026-12-15T17:00:00",
        {
            "start_time": "2026-12-15T17:00:00",
            "end_time": "2026-12-15T18:00:00",
            "import_export": "export",
            "updated_at": "2026-12-15T14:55:00",
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_AXLE_VPP: True,
            CONF_AXLE_DISPATCH_MODE: AXLE_MODE_SELF_DISPATCH,
            CONF_AXLE_EVENT_ENTITY: "sensor.axle_vpp_event",
        },
    )
    coord.controls["flex_export_bonus_p"] = 100.0

    eff_events = get_effective_flexibility_events(coord, now=now)
    assert len(eff_events) == 1
    assert eff_events[0].short_notice is True
    assert eff_events[0].reward_p_per_kwh == 100.0
    assert get_active_power_down_event(coord, now=datetime.datetime(2026, 12, 15, 17, 15, 0)) is not None

    spec = {
        "pairing_id": "test_flex",
        "label": "Test Flex",
        "short_label": "Test",
        "supplier": "Test",
        "region": "B",
        "import_p": [25.0] * 96,
        "export_p": [15.0] * 96,
        "standing_charge_p": 50.0,
        "offpeak_mask": [False] * 96,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "manual",
        "export_source": "manual",
        "import_is_dynamic": False,
        "export_is_dynamic": False,
        "supports_smart_slots": False,
        "forecast_slots_count": 0,
    }
    bonus_96 = [0.0] * 96
    down_96 = [False] * 96
    lbl_96 = [""] * 96
    for s_idx in (34, 35):
        bonus_96[s_idx] = 100.0
        down_96[s_idx] = True
        lbl_96[s_idx] = "Axle VPP Export"

    res = _solve_single_pairing_dp(
        spec,
        start_sim_dt=datetime.datetime(2026, 12, 15, 0, 0, 0),
        midnight_start_kwh=10.0,
        live_start_kwh=10.0,
        battery_capacity_kwh=50.0,
        floor_kwh=10.0,
        max_grid_charge_kwh=47.5,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.85,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.2] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=30,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[{"has_data": False}] * 48,
        flex_export_bonus_p_horizon=bonus_96,
        flex_power_down_mask=down_96,
        flex_event_labels=lbl_96,
    )
    pre_charge_kw = sum(res["charge_sched"][i][1] for i in range(30, 34))
    event_export_kw = sum(abs(res["export_sched"][i][1]) for i in (34, 35))
    assert pre_charge_kw > 0.0
    assert event_export_kw > 0.0
    assert res["plan"][34]["window_type"] == "power_down"


@pytest.mark.asyncio
async def test_flexibility_axle_events_only_yields_writes_and_mutes_conflict_monitor(
    fake_hass: Any,
) -> None:
    """Axle Events-Only mode pauses all inverter writes and suppresses conflict alerts during yield window."""
    from custom_components.gridiq.const import (
        AXLE_MODE_EVENTS_ONLY,
        CONF_AXLE_DISPATCH_MODE,
        CONF_AXLE_EVENT_ENTITY,
        CONF_ENABLE_AXLE_VPP,
    )
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.engines.conflict_monitor import AdapterConflictMonitor

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_PV_DAILY: "sensor.pv_daily",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_MIN_SOC_ENTITY: "number.gen_min_soc",
        CONF_WORK_MODE_ENTITY: "select.gen_work_mode",
        CONF_ENABLE_AXLE_VPP: True,
        CONF_AXLE_DISPATCH_MODE: AXLE_MODE_EVENTS_ONLY,
        CONF_AXLE_EVENT_ENTITY: "sensor.axle_vpp_event",
    }
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ev_start = now - datetime.timedelta(minutes=2)
    ev_end = now + datetime.timedelta(minutes=58)

    fake_hass.states.set("sensor.batt_soc", "85")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gen_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set("select.gen_work_mode", "Self Use", {"options": ["Self Use", "Force Discharge"]})
    fake_hass.states.set(
        "sensor.axle_vpp_event",
        ev_start.isoformat(),
        {
            "start_time": ev_start.isoformat(),
            "end_time": ev_end.isoformat(),
            "import_export": "export",
        },
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    fake_hass.services.calls.clear()
    await async_execute_dispatch(coord)

    assert len(fake_hass.services.calls) == 0
    assert coord.data["target_export_attrs"]["decision_reason_code"] == "vpp_yield_paused"

    mon = AdapterConflictMonitor(coord)
    assert mon._is_adapter_guard_suppressed("inverter") is True


@pytest.mark.asyncio
async def test_flexibility_overlap_guard_suppresses_octopus_and_notes_baseline(
    fake_hass: Any,
) -> None:
    """Overlapping Octopus session is never auto-joined and surfaces a 10-weekday baseline payout note."""
    from custom_components.gridiq.const import (
        AXLE_MODE_SELF_DISPATCH,
        CONF_AXLE_DISPATCH_MODE,
        CONF_AXLE_EVENT_ENTITY,
        CONF_ENABLE_AXLE_VPP,
        CONF_POWER_DOWN_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_auto_join_octoplus_events,
        collect_all_flexibility_events,
    )

    now = datetime.datetime(2026, 12, 15, 14, 0, 0)
    fake_hass.states.set(
        "sensor.axle_vpp_event",
        "2026-12-15T17:00:00",
        {
            "start_time": "2026-12-15T17:00:00",
            "end_time": "2026-12-15T18:00:00",
            "import_export": "export",
        },
    )
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_down", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_down_events",
        "2026-12-15T13:00:00+00:00",
        {
            "available_events": [
                {
                    "code": "PD-CLASH-200",
                    "start": "2026-12-15T17:00:00",
                    "end": "2026-12-15T18:00:00",
                    "octopoints_per_kwh": 1600,
                }
            ]
        },
    )

    join_calls: list[dict[str, Any]] = []
    fake_hass.services.async_register(
        "octopus_energy",
        "join_octoplus_power_down_session_event",
        lambda d: join_calls.append(d),
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_AXLE_VPP: True,
            CONF_AXLE_DISPATCH_MODE: AXLE_MODE_SELF_DISPATCH,
            CONF_AXLE_EVENT_ENTITY: "sensor.axle_vpp_event",
            CONF_POWER_DOWN_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_down",
        },
    )
    coord.controls["flex_auto_join_octoplus"] = True
    coord.controls["flex_export_bonus_p"] = 100.0

    assert await async_auto_join_octoplus_events(coord) == 0
    assert len(join_calls) == 0

    evs = collect_all_flexibility_events(coord, now=now)
    octo = next(e for e in evs if e.provider == "octopus")
    assert octo.suppressed_by_overlap is True
    assert octo.can_join is False
    assert "baseline still learning" in octo.overlap_note
    assert "200p/kWh" in octo.overlap_note


def test_config_flow_axle_vpp_toggle_and_octopus_flex_discovery(fake_hass: Any) -> None:
    """Tariffs schema reveals Axle API fields only when toggled ON, and Octopus discovery finds Power Down & Points."""
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_AXLE_API_TOKEN,
        CONF_AXLE_DISPATCH_MODE,
        CONF_ENABLE_AXLE_VPP,
        CONF_FREE_ENERGY_CALENDAR,
        CONF_OCTOPLUS_POINTS_ENTITY,
        CONF_POWER_DOWN_CALENDAR,
    )
    from custom_components.gridiq.engines.inverter_adapter import (
        discover_octopus_energy_entities,
    )

    keys_off = {k.schema for k in _tariffs_schema({CONF_ENABLE_AXLE_VPP: False}).schema}
    assert CONF_ENABLE_AXLE_VPP in keys_off
    assert CONF_POWER_DOWN_CALENDAR in keys_off
    assert CONF_OCTOPLUS_POINTS_ENTITY in keys_off
    assert CONF_AXLE_API_TOKEN not in keys_off
    assert CONF_AXLE_DISPATCH_MODE not in keys_off

    keys_on = {k.schema for k in _tariffs_schema({CONF_ENABLE_AXLE_VPP: True}).schema}
    assert CONF_AXLE_API_TOKEN in keys_on
    assert CONF_AXLE_DISPATCH_MODE in keys_on

    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_up", "off")
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_down", "off")
    fake_hass._entity_registry.entities["sensor.octopus_energy_a_12345_octoplus_points"] = (
        RegistryEntry(
            entity_id="sensor.octopus_energy_a_12345_octoplus_points",
            platform="octopus_energy",
            unique_id="octo_pts",
        )
    )
    fake_hass.states.set("sensor.octopus_energy_a_12345_octoplus_points", "4800")

    found = discover_octopus_energy_entities(fake_hass)
    assert found[CONF_FREE_ENERGY_CALENDAR] == "calendar.octopus_energy_a_12345_octoplus_power_up"
    assert found[CONF_POWER_DOWN_CALENDAR] == "calendar.octopus_energy_a_12345_octoplus_power_down"
    assert found[CONF_OCTOPLUS_POINTS_ENTITY] == "sensor.octopus_energy_a_12345_octoplus_points"


# =============================================================================
# 12. V0.8.0-BETA.5: ROLLING 48-SLOT OCTOPUS BASELINE & TRUE PROFITABILITY
# =============================================================================


def test_flex_baseline_ledger_records_10_weekdays_excludes_event_days_and_computes_net(
    fake_hass: Any,
) -> None:
    """Rolling ledger keeps last 10 non-event weekdays / 4 weekend days and excludes event days."""
    from custom_components.gridiq.engines.billing import empty_slot_actuals

    coord = _make_coordinator(fake_hass, {})
    store = coord.storage

    # Seed 12 prior weekdays + 1 event weekday + 5 weekend days before Tue 2026-12-15
    target_tue = datetime.date(2026, 12, 15)
    # 2026-12-14 (Mon) .. walk backwards 20 days
    for offset in range(1, 22):
        d = target_tue - datetime.timedelta(days=offset)
        slots = empty_slot_actuals()
        if d.weekday() < 5:
            # Normal weekday: exports 3.0 kWh in slot 34 (17:00) and 3.0 kWh in slot 35 (17:30)
            slots[34].update({"has_data": True, "import_kwh": 0.0, "export_kwh": 3.0})
            slots[35].update({"has_data": True, "import_kwh": 0.0, "export_kwh": 3.0})
        else:
            # Weekend: imports 0.5 kWh in slot 34 & 35 (no peak export)
            slots[34].update({"has_data": True, "import_kwh": 0.5, "export_kwh": 0.0})
            slots[35].update({"has_data": True, "import_kwh": 0.5, "export_kwh": 0.0})
        store.archive_flex_baseline_day(d.isoformat(), slots)

    # Corrupt Mon 2026-12-14 with a massive 10 kWh Power Down export and mark it as an event day
    store.record_flex_baseline_slot("2026-12-14", 34, 0.0, 10.0)
    store.record_flex_baseline_slot("2026-12-14", 35, 0.0, 10.0)
    store.mark_flex_event_day("2026-12-14")

    # Weekday baseline for 17:00-18:00 must sample 10 non-event weekdays and ignore 2026-12-14!
    wd_base = store.compute_octopus_baseline(target_tue, [34, 35])
    assert wd_base["day_type"] == "weekday"
    assert wd_base["days_sampled"] == 10
    assert wd_base["has_baseline"] is True
    assert abs(wd_base["baseline_export_kwh"] - 6.0) < 0.01
    assert abs(wd_base["baseline_net_kwh"] - (-6.0)) < 0.01

    # Weekend baseline for Sat 2026-12-19 must sample 4 weekend days (+1.0 kWh net import)
    we_base = store.compute_octopus_baseline(datetime.date(2026, 12, 19), [34, 35])
    assert we_base["day_type"] == "weekend"
    assert we_base["days_sampled"] == 4
    assert abs(we_base["baseline_import_kwh"] - 1.0) < 0.01
    assert abs(we_base["baseline_net_kwh"] - 1.0) < 0.01


def test_flex_baseline_profitability_axle_vs_octopus_beats_higher_headline_rate(
    fake_hass: Any,
) -> None:
    """When daily Agile peak export is -6 kWh, Axle (£10) beats Octopus 150p headline (£6)."""
    from custom_components.gridiq.const import (
        AXLE_MODE_SELF_DISPATCH,
        CONF_AXLE_DISPATCH_MODE,
        CONF_AXLE_EVENT_ENTITY,
        CONF_ENABLE_AXLE_VPP,
        CONF_POWER_DOWN_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import collect_all_flexibility_events

    now = datetime.datetime(2026, 12, 15, 14, 0, 0)
    fake_hass.states.set(
        "sensor.axle_vpp_event",
        "2026-12-15T17:00:00",
        {
            "start_time": "2026-12-15T17:00:00",
            "end_time": "2026-12-15T18:00:00",
            "import_export": "export",
        },
    )
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_down", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_down_events",
        "2026-12-15T13:00:00+00:00",
        {
            "available_events": [
                {
                    "code": "PD-150P",
                    "start": "2026-12-15T17:00:00",
                    "end": "2026-12-15T18:00:00",
                    "octopoints_per_kwh": 1200,  # 150p/kWh headline > Axle 100p/kWh
                }
            ]
        },
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_AXLE_VPP: True,
            CONF_AXLE_DISPATCH_MODE: AXLE_MODE_SELF_DISPATCH,
            CONF_AXLE_EVENT_ENTITY: "sensor.axle_vpp_event",
            CONF_POWER_DOWN_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_down",
        },
    )
    coord.controls["battery_capacity"] = 50.0
    coord.controls["max_export_rate"] = 10.0
    coord.controls["flex_export_bonus_p"] = 100.0

    # Case 1: User already exports 6 kWh every weekday 17:00-18:00 (-3 kWh per half-hour)
    for d_str in ("2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"):
        coord.storage.record_flex_baseline_slot(d_str, 34, 0.0, 3.0)
        coord.storage.record_flex_baseline_slot(d_str, 35, 0.0, 3.0)

    evs = collect_all_flexibility_events(coord, now=now)
    axle = next(e for e in evs if e.provider == "axle")
    octo = next(e for e in evs if e.provider == "octopus")

    assert abs(axle.est_bonus_gbp - 10.0) < 0.01
    assert abs(octo.baseline_net_kwh - (-6.0)) < 0.01
    assert abs(octo.incremental_shift_kwh - 4.0) < 0.01
    assert abs(octo.est_bonus_gbp - 6.0) < 0.01
    assert abs(octo.effective_reward_p_per_kwh - 60.0) < 0.5
    assert "Axle est. £10.00 beats Octopus est. £6.00" in octo.overlap_note

    # Case 2: User normally holds battery (0 kWh net baseline) -> Octopus (£15.00) beats Axle (£10.00)
    coord.storage.data["flex_baseline_history"] = {}
    for d_str in ("2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"):
        coord.storage.record_flex_baseline_slot(d_str, 34, 0.0, 0.0)
        coord.storage.record_flex_baseline_slot(d_str, 35, 0.0, 0.0)

    evs2 = collect_all_flexibility_events(coord, now=now)
    octo2 = next(e for e in evs2 if e.provider == "octopus")
    assert abs(octo2.incremental_shift_kwh - 10.0) < 0.01
    assert abs(octo2.est_bonus_gbp - 15.0) < 0.01
    assert "Octopus est. £15.00" in octo2.overlap_note
    assert "Opt out of Axle first" in octo2.overlap_note


def test_flex_baseline_maxed_out_evening_export_scales_effective_bonus_to_zero(
    fake_hass: Any,
) -> None:
    """When baseline export already equals max inverter export, Octopus incremental payout is £0 (0p eff.)."""
    from custom_components.gridiq.const import CONF_POWER_DOWN_CALENDAR
    from custom_components.gridiq.engines.flexibility import collect_all_flexibility_events

    now = datetime.datetime(2026, 12, 15, 14, 0, 0)
    fake_hass.states.set(
        "calendar.octopus_energy_a_12345_octoplus_power_down",
        "off",
        {
            "sessions": [
                {
                    "start": "2026-12-15T17:00:00",
                    "end": "2026-12-15T18:00:00",
                    "octopoints_per_kwh": 1600,
                }
            ]
        },
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_POWER_DOWN_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_down"},
    )
    coord.controls["battery_capacity"] = 50.0
    coord.controls["max_export_rate"] = 10.0

    # User already exports full 10 kW (5 kWh/slot) every weekday 17:00-18:00
    for d_str in ("2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"):
        coord.storage.record_flex_baseline_slot(d_str, 34, 0.0, 5.0)
        coord.storage.record_flex_baseline_slot(d_str, 35, 0.0, 5.0)

    evs = collect_all_flexibility_events(coord, now=now)
    assert len(evs) == 1
    ev = evs[0]
    assert abs(ev.incremental_shift_kwh - 0.0) < 0.01
    assert abs(ev.est_bonus_gbp - 0.0) < 0.01
    assert abs(ev.effective_reward_p_per_kwh - 0.0) < 0.01
    assert ev.happy_hour_token_eligible is False


# =============================================================================
# 13. V0.8.0-BETA.6: SUPPLIER/AXLE GATING & INVERTER MODE CONFIRMATION GUARD
# =============================================================================


@pytest.mark.asyncio
async def test_non_octopus_tariff_gates_octoplus_config_entities_and_payload(
    fake_hass: Any,
) -> None:
    """Selecting EDF/E.ON/Custom hides Octoplus config fields, switch, number & flexibility payload."""
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_AXLE_VPP,
        CONF_OCTOPLUS_POINTS_ENTITY,
        CONF_POWER_DOWN_CALENDAR,
        DOMAIN,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_auto_join_octoplus_events,
        get_flexibility_payload,
    )
    import ast

    # 1. Config flow schema hides Octoplus fields for EDF (while showing rediscover_supplier for EDF & hiding it for E.ON)
    edf_keys = {
        k.schema
        for k in _tariffs_schema(
            {
                CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
                CONF_ENABLE_AXLE_VPP: False,
            },
            is_options=True,
        ).schema
    }
    assert "rediscover_supplier" in edf_keys
    assert CONF_POWER_DOWN_CALENDAR not in edf_keys
    assert CONF_OCTOPLUS_POINTS_ENTITY not in edf_keys
    eon_keys = {
        k.schema
        for k in _tariffs_schema(
            {
                CONF_ACTIVE_TARIFF_PAIRING: "eon_next_drive_smart__flex_export",
                CONF_ENABLE_AXLE_VPP: False,
            },
            is_options=True,
        ).schema
    }
    assert "rediscover_supplier" in eon_keys
    assert CONF_POWER_DOWN_CALENDAR not in eon_keys
    assert CONF_OCTOPLUS_POINTS_ENTITY not in eon_keys

    # 2. Even if BottlecapDave entities exist in HA, non-Octopus tariff ignores them completely
    fake_hass.states.set("sensor.octopus_energy_a_123_octoplus_points", "9999")
    fake_hass.states.set("calendar.octopus_energy_a_123_octoplus_power_down", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_123_octoplus_power_down_events",
        "2026-12-15T12:00:00+00:00",
        {
            "available_events": [
                {
                    "code": "PD-EDF-BLOCK",
                    "start": "2026-12-15T17:00:00",
                    "end": "2026-12-15T18:00:00",
                    "octopoints_per_kwh": 1600,
                }
            ]
        },
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_ENABLE_AXLE_VPP: False,
        },
    )
    assert coord.is_octopus_tariff is False
    assert coord.axle_vpp_enabled is False
    assert coord.flexibility_enabled is False

    coord.controls["flex_auto_join_octoplus"] = True
    assert await async_auto_join_octoplus_events(coord) == 0

    payload = get_flexibility_payload(coord, now=datetime.datetime(2026, 12, 15, 14, 0, 0))
    assert payload["is_octopus_tariff"] is False
    assert payload["configured"] is False
    assert payload["octoplus_points"] is None
    assert payload["baseline"] is None
    assert payload["events"] == []

    # 3. Native switch & number platforms gate flex_auto_join_octoplus (requires_octopus) & flex_export_bonus_p (requires_flexibility)
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    sw_src = (cc_dir / "switch.py").read_text(encoding="utf-8")
    num_src = (cc_dir / "number.py").read_text(encoding="utf-8")
    assert "and (not desc.requires_octopus or coordinator.is_octopus_tariff)" in sw_src
    assert "and (not desc.requires_flexibility or coordinator.flexibility_enabled)" in num_src

    sw_tree = ast.parse(sw_src)
    flex_sw_gated = False
    for node in ast.walk(sw_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "GridIQSwitchDescription":
            kws = {k.arg: k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}
            if kws.get("key") == "flex_auto_join_octoplus":
                flex_sw_gated = kws.get("requires_octopus") is True
    assert flex_sw_gated is True

    num_tree = ast.parse(num_src)
    flex_num_gated = False
    for node in ast.walk(num_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "GridIQNumberDescription":
            kws = {k.arg: k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}
            if kws.get("key") == "flex_export_bonus_p":
                flex_num_gated = kws.get("requires_flexibility") is True
    assert flex_num_gated is True


def test_frontend_gates_axle_when_disabled_and_requires_inverter_mode_confirm() -> None:
    """Energy card hides Axle tile when disabled and requires two-step confirm before writing inverter_grid_mode."""
    js_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "gridiq"
        / "frontend"
        / "gridiq-energy-card.js"
    )
    js_txt = js_path.read_text(encoding="utf-8")

    # 1. Axle tile & Octopus baseline strictly gated
    assert '${axleEnabled ? `<div class="stat-tile">' in js_txt
    assert '<div class="stat-label">AXLE ENERGY VPP</div>' in js_txt
    assert "${isOctopusTariff ? (() => {" in js_txt
    assert "showFlexSection ? wrapAcc('flexibility'" in js_txt

    # 2. Direct single-tap write on [data-grid-mode] is gone; replaced with _pendingGridMode + confirm/cancel
    assert "btn.addEventListener('click', () => this._setSelect('inverter_grid_mode', btn.dataset.gridMode))" not in js_txt
    assert "this._pendingGridMode = nextMode;" in js_txt
    assert "data-grid-mode-confirm" in js_txt
    assert "data-grid-mode-cancel" in js_txt
    assert "POWER LOSS WARNING" in js_txt


# =============================================================================
# 14. V0.8.0-BETA.7: SPREAD-AWARE SOLCAST AUTO BLENDING & ESS MODE CONFIRM
# =============================================================================


def test_spread_aware_solcast_auto_blending_clear_cloudy_and_missing_p10(
    fake_hass: Any,
) -> None:
    """Auto (Risk-Blended) trusts P50 on clear slots and smoothly discounts toward P10 on wide spread."""
    from custom_components.gridiq.const import CONF_SOLCAST_TODAY
    from custom_components.gridiq.engines.helpers import (
        compute_spread_blended_pv,
        extract_solcast_hourly,
        resolve_solcast_estimate_key,
    )

    assert resolve_solcast_estimate_key("Auto (Risk-Blended)") == "auto_blended"
    assert resolve_solcast_estimate_key("P10 (Conservative)") == "pv_estimate10"
    assert resolve_solcast_estimate_key("P50 (Expected)") == "pv_estimate"
    assert resolve_solcast_estimate_key("P90 (Optimistic)") == "pv_estimate90"

    # 1. Clear sky (10% spread <= 15% floor) -> 100% P50
    assert compute_spread_blended_pv(4.0, 3.6) == 4.0
    # 2. Moderate cloud (30% spread) -> w_p10 = (0.15/0.60)*0.75 = 0.1875 -> 3.775 kW
    assert abs(compute_spread_blended_pv(4.0, 2.8) - 3.775) < 0.005
    # 3. Wide cloud front (60% spread) -> w_p10 = 0.5625 -> 2.65 kW
    assert abs(compute_spread_blended_pv(4.0, 1.6) - 2.65) < 0.005
    # 4. Extreme uncertainty (90% spread >= 75%) -> capped at 75% P10 / 25% P50 = 1.30 kW
    assert abs(compute_spread_blended_pv(4.0, 0.4) - 1.30) < 0.005
    # 5. Missing P10 -> safe P50 fallback
    assert compute_spread_blended_pv(4.0, None) == 4.0

    # End-to-end extract_solcast_hourly with Auto (Risk-Blended)
    hourly_slots = [{"pv_estimate": 0.0, "pv_estimate10": 0.0, "pv_estimate90": 0.0} for _ in range(24)]
    hourly_slots[12] = {"pv_estimate": 4.0, "pv_estimate10": 3.6, "pv_estimate90": 4.2}
    hourly_slots[13] = {"pv_estimate": 4.0, "pv_estimate10": 1.6, "pv_estimate90": 5.0}
    fake_hass.states.set(
        "sensor.solcast_today",
        "8.0",
        {"detailedHourly": hourly_slots},
    )
    coord = _make_coordinator(fake_hass, {CONF_SOLCAST_TODAY: "sensor.solcast_today"})
    coord.controls["solar_forecast_estimate"] = "Auto (Risk-Blended)"

    out = extract_solcast_hourly(coord, apply_local_damping=False)
    assert abs(out[12] - 4.0) < 0.01
    assert abs(out[13] - 2.65) < 0.01
    assert out[12] <= 4.0 and out[13] <= 4.0


def test_frontend_requires_two_step_confirm_on_live_ess_mode_and_supports_auto_solcast() -> None:
    """Live System Control Mode requires explicit Confirm/Cancel and card exposes Auto (Risk-Blended)."""
    js_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "gridiq"
        / "frontend"
        / "gridiq-energy-card.js"
    )
    js_txt = js_path.read_text(encoding="utf-8")
    sel_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "gridiq"
        / "select.py"
    )
    sel_txt = sel_path.read_text(encoding="utf-8")

    assert "this._pendingEssMode = mode;" in js_txt
    assert "data-ess-mode-confirm" in js_txt
    assert "data-ess-mode-cancel" in js_txt
    assert "Stop GridIQ Control?" in js_txt

    assert '"Auto (Risk-Blended)"' in sel_txt
    assert "'Auto (Risk-Blended)'" in js_txt
    assert "const isAutoBlend =" in js_txt


# =============================================================================
# 15. V0.8.0-BETA.8: HIGH-SOC DWELL PENALTY (AUTO-THRESHOLD & BALANCE BYPASS)
# =============================================================================


def _make_dwell_test_spec(
    export_p_96: list[float],
    import_p_96: list[float] | None = None,
    offpeak_96: list[bool] | None = None,
) -> dict[str, Any]:
    if import_p_96 is None:
        imp = [28.0] * 96
        op = [False] * 96
        for s in (*range(0, 11), *range(48, 59)):
            imp[s] = 7.0
            op[s] = True
    else:
        imp = import_p_96
        op = offpeak_96 if offpeak_96 is not None else [False] * 96
    return {
        "pairing_id": "test_dwell",
        "label": "Test Dwell",
        "short_label": "Test",
        "supplier": "Test",
        "region": "B",
        "import_p": imp,
        "export_p": export_p_96,
        "standing_charge_p": 50.0,
        "offpeak_mask": op,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "manual",
        "export_source": "manual",
        "import_is_dynamic": False,
        "export_is_dynamic": True,
        "supports_smart_slots": False,
        "forecast_slots_count": 0,
    }


def test_high_soc_dwell_penalty_trims_top_slice_on_small_spread_but_holds_for_peak() -> None:
    """Dwell penalty trims >90% slice early on tiny spread, holds for genuine peak, and never distorts GBP bill."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    exp_flat = [15.0] * 96
    for s in range(32, 40):
        exp_flat[s] = 15.4
    spec_flat = _make_dwell_test_spec(exp_flat)

    common = dict(
        start_sim_dt=datetime.datetime(2026, 12, 15, 0, 0, 0),
        midnight_start_kwh=30.0,
        live_start_kwh=30.0,
        battery_capacity_kwh=30.0,
        floor_kwh=6.0,
        max_grid_charge_kwh=28.5,  # 95% -> auto dwell threshold = 90% (27.0 kWh)
        max_charge_rate_kw=10.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.85,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.05] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=24,  # 12:00
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[{"has_data": False}] * 48,
    )

    res_no_dwell = _solve_single_pairing_dp(spec_flat, high_soc_dwell_penalty_p=0.0, **common)
    res_with_dwell = _solve_single_pairing_dp(spec_flat, high_soc_dwell_penalty_p=0.25, **common)

    early_exp_off = sum(abs(res_no_dwell["export_sched"][i][1]) for i in range(24, 30))
    early_exp_on = sum(abs(res_with_dwell["export_sched"][i][1]) for i in range(24, 30))
    assert early_exp_off == 0.0
    assert early_exp_on > 0.0

    soc_at_1500 = res_with_dwell["plan"][30]["soc"]
    assert 85.0 <= soc_at_1500 <= 91.5

    trimmed_rows = [
        r
        for r in res_with_dwell["plan"][24:30]
        if r["state"] == "📤" and "high-SoC dwell trim" in r["reason"]
    ]
    assert len(trimmed_rows) >= 1

    # Genuine evening peak (24.0p vs 15.0p -> 9.0p spread >> 1.0p dwell cost) -> holds until 16:00
    exp_peak = [15.0] * 96
    for s in range(32, 40):
        exp_peak[s] = 24.0
    spec_peak = _make_dwell_test_spec(exp_peak)
    res_peak = _solve_single_pairing_dp(spec_peak, high_soc_dwell_penalty_p=0.25, **common)
    early_exp_peak = sum(abs(res_peak["export_sched"][i][1]) for i in range(24, 32))
    peak_exp = sum(abs(res_peak["export_sched"][i][1]) for i in range(32, 40))
    assert early_exp_peak == 0.0
    assert peak_exp > 0.0

    # Real GBP bill is strictly unaffected by virtual dwell shadow cost on identical physical flow
    res_peak_zero = _solve_single_pairing_dp(spec_peak, high_soc_dwell_penalty_p=0.0, **common)
    assert abs(res_peak["today_net_gbp"] - res_peak_zero["today_net_gbp"]) < 0.01


def test_high_soc_dwell_threshold_auto_links_to_nmc_max_grid_charge_soc() -> None:
    """Auto-linked dwell threshold drops to 80% when Max Grid Charge SoC is 80% (NMC pack)."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    exp_flat = [15.0] * 96
    for s in range(32, 40):
        exp_flat[s] = 15.3
    spec = _make_dwell_test_spec(exp_flat)

    base_kwargs = dict(
        start_sim_dt=datetime.datetime(2026, 12, 15, 0, 0, 0),
        midnight_start_kwh=26.4,  # 88% of 30 kWh (above 80% NMC cap, below 90% LFP cap)
        live_start_kwh=26.4,
        battery_capacity_kwh=30.0,
        floor_kwh=6.0,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.85,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.05] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=24,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[{"has_data": False}] * 48,
        high_soc_dwell_penalty_p=0.30,
    )

    res_lfp = _solve_single_pairing_dp(spec, max_grid_charge_kwh=28.5, **base_kwargs)
    res_nmc = _solve_single_pairing_dp(spec, max_grid_charge_kwh=24.0, **base_kwargs)

    early_lfp = sum(abs(res_lfp["export_sched"][i][1]) for i in range(24, 30))
    early_nmc = sum(abs(res_nmc["export_sched"][i][1]) for i in range(24, 30))
    assert early_lfp == 0.0
    assert early_nmc > 0.0


def test_high_soc_dwell_penalty_bypassed_during_weekly_100_balance() -> None:
    """Sunday Weekly 100% Balance still reaches >=99.0% even with max High-SoC Dwell Penalty (1.00 p/kWh/h)."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    exp = [15.0] * 96
    spec = _make_dwell_test_spec(exp)

    res = _solve_single_pairing_dp(
        spec,
        start_sim_dt=datetime.datetime(2026, 12, 20, 0, 0, 0),  # Sunday
        midnight_start_kwh=25.0,
        live_start_kwh=25.0,
        battery_capacity_kwh=50.0,
        floor_kwh=10.0,
        max_grid_charge_kwh=45.0,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.85,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=True,
        load_horizon=[0.3] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[{"has_data": False}] * 48,
        high_soc_dwell_penalty_p=1.0,
    )

    assert res["weekly_balance_active"] is True
    max_morning_soc = max(pt[1] for pt in res["soc"][:12])
    assert max_morning_soc >= 99.0


def test_frontend_exposes_single_high_soc_dwell_penalty_slider_in_battery_economics() -> None:
    """Energy card renders single High-SoC Dwell Penalty slider with auto-linked threshold label."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_base = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")

    assert "high_soc_dwell_penalty" in js_base
    assert "fmt === 'dwell'" in js_base
    assert 'data-slider="high_soc_dwell_penalty"' in js_en
    assert "Math.min(90, Math.round(maxGridSoc))" in js_en
    assert "Full-Charge Penalty" in js_en


# =============================================================================
# 16. V0.8.0-BETA.9: GENTLE OFF-PEAK CHARGING WITH ACTIVE 22 kW EV
# =============================================================================


@pytest.mark.asyncio
async def test_gentle_offpeak_charging_stays_active_with_22kw_ev_and_ratchets_min_soc(
    fake_hass: Any,
) -> None:
    """Gentle off-peak charging throttles Victron GX cleanly alongside a 22 kW 3-phase EV."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_EV_POWER,
        CONF_EV_WIRING_POSITION,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        EV_WIRING_AC_OUT,
        INVERTER_BACKEND_VICTRON_GX,
        PHASE_THREE,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_PHASE_MODE: PHASE_THREE,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_PV_POWER: "sensor.gx_pv_pwr",
        CONF_PV_DAILY: "sensor.gx_pv_daily",
        CONF_GRID_POWER: "sensor.gx_grid_pwr",
        CONF_HOME_POWER: "sensor.gx_home_pwr",
        CONF_PHASE_L1: "sensor.gx_l1",
        CONF_PHASE_L2: "sensor.gx_l2",
        CONF_PHASE_L3: "sensor.gx_l3",
        CONF_EV_POWER: "sensor.evcs_pwr",
        CONF_EV_WIRING_POSITION: EV_WIRING_AC_OUT,
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
    }

    # Simulate 23:45 (inside 23:30-05:30 off-peak; bulk_end = 04:30 -> 4.75h remaining)
    # 77 kWh battery at 26% -> 95% target needs ~53.1 kWh DC (~57.7 kWh AC) / 4.75h ≈ 12.2 kW gentle!
    # Taycan drawing 22.0 kW (7.33 kW/phase > 7.0 kW off-grid threshold!) on AC-Out
    fake_hass.states.set("sensor.gx_soc", "26.0")
    fake_hass.states.set("sensor.gx_batt_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_daily", "0")
    fake_hass.states.set("sensor.gx_grid_pwr", "22500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_home_pwr", "22500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_l1", "7500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_l2", "7500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_l3", "7500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.evcs_pwr", "22000", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -50000, "max": 50000, "step": 1})
    fake_hass.states.set("number.gx_min_soc", "10", {"min": 10, "max": 100, "step": 5})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "3 - On",
        {"options": ["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["battery_capacity"] = 77.0
    coord.controls["max_charge_rate"] = 20.0
    coord.controls["max_grid_charge_soc"] = 95.0
    coord.controls["gentle_offpeak_charging"] = True
    coord.data["overnight_target_soc"] = 95.0

    fake_now = datetime.datetime(2026, 12, 15, 23, 45, 0)
    with patch.object(dt_util, "now", return_value=fake_now):
        await async_execute_dispatch(coord)

    attrs = coord.data["target_export_attrs"]
    assert attrs["export_mode"] == "Gentle Off-Peak Charge"
    assert "incl. 22.0 kW EV" in attrs["debug_status"]

    # Grid Setpoint MUST include gentle battery charge (~12 kW) + 22.5 kW AC load (> 32 kW!)
    sp_written = float(fake_hass.states.get("number.gx_grid_setpoint").state)
    assert 31500.0 <= sp_written <= 36000.0

    # Min SoC MUST ratchet to 20% (1 step below 26% with >=2% headroom), NOT 95% full-rate and NOT 10%!
    min_soc_written = float(fake_hass.states.get("number.gx_min_soc").state)
    assert min_soc_written == 20.0


def test_ev_power_step_change_triggers_dispatcher_update(fake_hass: Any) -> None:
    """Changing EV charge rate by >= 1.5 kW (e.g. 8.8 kW -> 22 kW) schedules immediate dispatcher sync."""
    from custom_components.gridiq.const import CONF_EV_POWER

    fake_hass.states.set("sensor.evcs_pwr", "8800", {"unit_of_measurement": "W"})
    coord = _make_coordinator(fake_hass, {CONF_EV_POWER: "sensor.evcs_pwr"})
    coord.controls["dispatcher_enable"] = True

    tasks: list[Any] = []
    orig_create = fake_hass.async_create_task

    def _capture(coro: Any) -> Any:
        tasks.append(coro)
        coro.close()
        return None

    fake_hass.async_create_task = _capture

    # 1. Start EV at 8.8 kW -> triggers dispatch (False -> True)
    coord._handle_ev_power_trigger(None)
    assert len(tasks) == 1
    assert coord._ev_last_power_active is True
    assert abs(coord._ev_last_power_kw - 8.8) < 0.05

    # 2. Small jitter 9.1 kW (< 1.5 kW delta) -> does NOT spam dispatcher
    fake_hass.states.set("sensor.evcs_pwr", "9100", {"unit_of_measurement": "W"})
    coord._handle_ev_power_trigger(None)
    assert len(tasks) == 1

    # 3. Step up to 22.0 kW after 20s -> triggers immediate dispatch to raise Grid Setpoint!
    coord._ev_last_power_dispatch_ts = coord._ev_last_power_dispatch_ts - datetime.timedelta(seconds=20)
    fake_hass.states.set("sensor.evcs_pwr", "22000", {"unit_of_measurement": "W"})
    coord._handle_ev_power_trigger(None)
    assert len(tasks) == 2
    assert abs(coord._ev_last_power_kw - 22.0) < 0.05

    fake_hass.async_create_task = orig_create


def test_victron_evcs_discovery_excludes_static_max_current_entity(fake_hass: Any) -> None:
    """Victron EVCS discovery selects live charge_current_setpoint rather than static Max charging current."""
    from custom_components.gridiq.adapters.chargers.victron_evcs import VictronEVCSChargerAdapter
    from custom_components.gridiq.const import CONF_EV_CURRENT_LIMIT_ENTITY

    reg = fake_hass._entity_registry
    reg.entities["number.workshop_ev_charger_max_charging_current"] = RegistryEntry(
        entity_id="number.workshop_ev_charger_max_charging_current",
        platform="victron_gx",
        unique_id="evcs_max_charging_curr",
        name="Max charging current",
    )
    reg.entities["number.workshop_ev_charger_charge_current_setpoint"] = RegistryEntry(
        entity_id="number.workshop_ev_charger_charge_current_setpoint",
        platform="victron_gx",
        unique_id="evcs_charge_curr_setpoint",
        name="Charge current setpoint",
    )
    fake_hass.states.set(
        "number.workshop_ev_charger_max_charging_current",
        "32",
        {"min": 6, "max": 32, "friendly_name": "Max charging current"},
    )
    fake_hass.states.set(
        "number.workshop_ev_charger_charge_current_setpoint",
        "11",
        {"min": 6, "max": 32, "friendly_name": "Charge current setpoint"},
    )

    found = VictronEVCSChargerAdapter().discover(fake_hass)
    assert (
        found.get(CONF_EV_CURRENT_LIMIT_ENTITY)
        == "number.workshop_ev_charger_charge_current_setpoint"
    )


# =============================================================================
# 17. V0.8.0-BETA.10: OFF-PEAK CHARGE MODE (GENTLE 5M FINISH / LATE-START JIT / 100%-ONLY 1H HOLD)
# =============================================================================


@pytest.mark.asyncio
async def test_gentle_offpeak_finishes_5m_before_end_on_95pct_and_holds_1h_only_on_100pct(
    fake_hass: Any,
) -> None:
    """Gentle mode targets 05:25 (5m before 05:30) on 95% nights, and reserves 1h hold (04:30) ONLY on 100%."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        INVERTER_BACKEND_VICTRON_GX,
        OFFPEAK_MODE_GENTLE,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_PV_POWER: "sensor.gx_pv_pwr",
        CONF_PV_DAILY: "sensor.gx_pv_daily",
        CONF_GRID_POWER: "sensor.gx_grid_pwr",
        CONF_HOME_POWER: "sensor.gx_home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
    }
    fake_hass.states.set("sensor.gx_soc", "70.0")
    fake_hass.states.set("sensor.gx_batt_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_daily", "0")
    fake_hass.states.set("sensor.gx_grid_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -50000, "max": 50000, "step": 1})
    fake_hass.states.set("number.gx_min_soc", "10", {"min": 10, "max": 100, "step": 5})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "3 - On",
        {"options": ["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["battery_capacity"] = 77.0
    coord.controls["max_charge_rate"] = 20.0
    coord.controls["max_grid_charge_soc"] = 95.0
    coord.controls["offpeak_charge_mode"] = OFFPEAK_MODE_GENTLE
    coord.data["overnight_target_soc"] = 95.0

    # 1. Normal 95% night at 03:00 -> Gentle charging toward 05:25 (NOT 04:30!)
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 16, 3, 0, 0)):
        await async_execute_dispatch(coord)
    attrs_95 = coord.data["target_export_attrs"]
    assert attrs_95["export_mode"] == "Gentle Off-Peak Charge"
    assert "by 05:25" in attrs_95["debug_status"]

    # 2. Normal 95% night at 05:26 (final 5m buffer) at 95% -> holds target until 05:30
    fake_hass.states.set("sensor.gx_soc", "95.0")
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 16, 5, 26, 0)):
        await async_execute_dispatch(coord)
    attrs_hold5 = coord.data["target_export_attrs"]
    assert attrs_hold5["export_mode"] == "Off-Peak Target Hold"
    assert "target reached at 95%" in attrs_hold5["debug_status"]

    # 3. Weekly 100% balance night at 04:40 -> MUST be in 1h 100% balancing hold!
    fake_hass.states.set("sensor.gx_soc", "100.0")
    coord.data["overnight_target_soc"] = 100.0
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 20, 4, 40, 0)):
        await async_execute_dispatch(coord)
    attrs_100 = coord.data["target_export_attrs"]
    assert attrs_100["export_mode"] == "Off-Peak 100% Balance Hold"
    assert "100% balancing hold" in attrs_100["debug_status"]


@pytest.mark.asyncio
async def test_jit_late_start_offpeak_holds_early_then_charges_late_before_0525(
    fake_hass: Any,
) -> None:
    """Just-In-Time (Late Start) holds current SoC On-Grid at 23:45 and starts charging late before 05:25."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        INVERTER_BACKEND_VICTRON_GX,
        OFFPEAK_MODE_JIT,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_PV_POWER: "sensor.gx_pv_pwr",
        CONF_PV_DAILY: "sensor.gx_pv_daily",
        CONF_GRID_POWER: "sensor.gx_grid_pwr",
        CONF_HOME_POWER: "sensor.gx_home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
    }
    fake_hass.states.set("sensor.gx_soc", "50.0")
    fake_hass.states.set("sensor.gx_batt_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_daily", "0")
    fake_hass.states.set("sensor.gx_grid_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -50000, "max": 50000, "step": 1})
    fake_hass.states.set("number.gx_min_soc", "10", {"min": 10, "max": 100, "step": 5})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "3 - On",
        {"options": ["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"]},
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["battery_capacity"] = 77.0
    coord.controls["max_charge_rate"] = 20.0
    coord.controls["max_grid_charge_soc"] = 95.0
    coord.controls["offpeak_charge_mode"] = OFFPEAK_MODE_JIT
    coord.data["overnight_target_soc"] = 95.0

    # 1. Early off-peak (23:45) with 50% -> 95% -> MUST hold at 50% (NOT charge yet!)
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 15, 23, 45, 0)):
        await async_execute_dispatch(coord)
    attrs_early = coord.data["target_export_attrs"]
    assert attrs_early["export_mode"] == "Off-Peak JIT Hold"
    assert "by 05:25" in attrs_early["debug_status"]
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 50.0
    assert float(fake_hass.states.get("number.gx_grid_setpoint").state) == 0.0

    # 2. Late off-peak (04:00, only 1h 25m left before 05:25) -> MUST actively charge to 95%!
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 16, 4, 0, 0)):
        await async_execute_dispatch(coord)
    attrs_late = coord.data["target_export_attrs"]
    assert attrs_late["export_mode"] == "JIT Off-Peak Charge"
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 95.0


def test_simulator_gentle_vs_jit_and_100pct_only_hold_flags() -> None:
    """Simulator skips 1h hold on 95% nights, packs charging late in JIT mode, and keeps 1h hold on Sunday 100%."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    imp = [28.0] * 96
    op = [False] * 96
    for s in (*range(0, 11), *range(48, 59)):  # 00:00-05:30 off-peak (11 slots)
        imp[s] = 7.0
        op[s] = True
    exp = [15.0] * 96
    spec = _make_dwell_test_spec(exp, import_p_96=imp, offpeak_96=op)

    base_kw = dict(
        midnight_start_kwh=20.0,
        live_start_kwh=20.0,
        battery_capacity_kwh=50.0,
        floor_kwh=10.0,
        max_grid_charge_kwh=47.5,
        max_charge_rate_kw=15.0,
        max_export_rate_kw=10.0,
        efficiency_loss=0.85,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=True,
        offpeak_hold_hours=1.0,
        peak_arbitrage_enabled=False,
        load_horizon=[0.2] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[{"has_data": False}] * 48,
    )

    # 1. Normal Tuesday 95% in Gentle mode -> ZERO offpeak_hold slots!
    res_gentle = _solve_single_pairing_dp(
        spec,
        start_sim_dt=datetime.datetime(2026, 12, 15, 0, 0, 0),
        weekly_balance_needed=False,
        offpeak_charge_mode="gentle",
        **base_kw,
    )
    assert not any(r["offpeak_hold"] for r in res_gentle["plan"][:11])
    assert res_gentle["charge_sched"][0][1] > 0.0

    # 2. Normal Tuesday 95% in JIT mode -> ZERO charge at 00:00, packed into late slots!
    res_jit = _solve_single_pairing_dp(
        spec,
        start_sim_dt=datetime.datetime(2026, 12, 15, 0, 0, 0),
        weekly_balance_needed=False,
        offpeak_charge_mode="jit",
        **base_kw,
    )
    assert res_jit["charge_sched"][0][1] == 0.0
    assert sum(res_jit["charge_sched"][i][1] for i in range(6, 11)) > 0.0

    # 3. Sunday 100% Weekly Balance -> HAS 1h hold (slots 9 & 10 = 04:30-05:30) even in JIT mode!
    res_sun = _solve_single_pairing_dp(
        spec,
        start_sim_dt=datetime.datetime(2026, 12, 20, 0, 0, 0),
        weekly_balance_needed=True,
        offpeak_charge_mode="jit",
        **base_kw,
    )
    assert res_sun["weekly_balance_active"] is True
    assert res_sun["plan"][9]["offpeak_hold"] is True
    assert res_sun["plan"][10]["offpeak_hold"] is True


def test_offpeak_charge_mode_mutually_exclusive_ui_and_resolver() -> None:
    """Frontend uses single Off-Peak Charge Mode select (mutually exclusive) and helper resolves cleanly."""
    from custom_components.gridiq.const import (
        OFFPEAK_MODE_FULL,
        OFFPEAK_MODE_GENTLE,
        OFFPEAK_MODE_JIT,
    )
    from custom_components.gridiq.engines.helpers import resolve_offpeak_charge_mode

    assert resolve_offpeak_charge_mode({"offpeak_charge_mode": OFFPEAK_MODE_GENTLE}) == "gentle"
    assert resolve_offpeak_charge_mode({"offpeak_charge_mode": OFFPEAK_MODE_JIT}) == "jit"
    assert resolve_offpeak_charge_mode({"offpeak_charge_mode": OFFPEAK_MODE_FULL}) == "full"
    assert resolve_offpeak_charge_mode({"gentle_offpeak_charging": False}) == "full"
    assert resolve_offpeak_charge_mode({"gentle_offpeak_charging": True}) == "gentle"

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_base = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    sel_txt = (cc_dir / "select.py").read_text(encoding="utf-8")

    assert "offpeak_charge_mode" in js_base
    assert 'data-select="offpeak_charge_mode"' in js_en
    assert "'Just-In-Time (Late Start)'" in js_en
    assert 'key="offpeak_charge_mode"' in sel_txt


# =============================================================================
# 18. V0.8.0-BETA.11: AUTO HAPPY HOUR VS POWER UP CAP & SINGLE ENERGY-CARD SLIDER
# =============================================================================


def test_auto_distinction_octopus_happy_hour_vs_power_up_and_multi_hour_cap(
    fake_hass: Any,
) -> None:
    """Weekend Happy Hours apply 16 kWh/h cap (scaling 2h -> 32 kWh) while Octopus Power Ups stay uncapped."""
    from custom_components.gridiq.const import CONF_FREE_ENERGY_CALENDAR
    from custom_components.gridiq.engines.flexibility import (
        collect_all_flexibility_events,
        resolve_session_import_cap_kwh,
    )

    now = datetime.datetime(2026, 12, 18, 12, 0, 0)  # Friday
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_up", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        "2026-12-18T11:00:00+00:00",
        {
            "events": [
                # 1. Weekday national Power Up (TURN_UP with code) -> UNCAPPED
                {
                    "code": "PU-FRI-01",
                    "event_type": "TURN_UP",
                    "start": "2026-12-18T14:00:00",
                    "end": "2026-12-18T15:00:00",
                },
                # 2. Booked 1h Weekend Happy Hour (BottlecapDave v19.x code=None on Saturday) -> 16 kWh cap
                {
                    "code": None,
                    "start": "2026-12-19T11:00:00",
                    "end": "2026-12-19T12:00:00",
                },
                # 3. Booked 2h back-to-back Weekend Happy Hour (explicit WEEKEND_HAPPY_HOUR) -> 32 kWh cap
                {
                    "event_type": "WEEKEND_HAPPY_HOUR",
                    "start": "2026-12-20T13:00:00",
                    "end": "2026-12-20T15:00:00",
                },
            ]
        },
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_up"},
    )
    coord.controls["free_energy_cap"] = 16.0

    evs = collect_all_flexibility_events(coord, now=now)
    assert len(evs) == 3

    pu_fri = next(e for e in evs if e.start.day == 18)
    hh_sat = next(e for e in evs if e.start.day == 19)
    hh_sun = next(e for e in evs if e.start.day == 20)

    assert pu_fri.session_subtype == "power_up"
    assert pu_fri.import_cap_applies is False
    assert pu_fri.label == "Octopus Power Up"
    assert resolve_session_import_cap_kwh(pu_fri, 16.0) == 0.0
    assert pu_fri.effective_import_cap_kwh == 0.0

    assert hh_sat.session_subtype == "happy_hour"
    assert hh_sat.import_cap_applies is True
    assert hh_sat.label == "Octopus Happy Hour"
    assert resolve_session_import_cap_kwh(hh_sat, 16.0) == 16.0
    assert hh_sat.effective_import_cap_kwh == 16.0

    assert hh_sun.session_subtype == "happy_hour"
    assert hh_sun.import_cap_applies is True
    assert resolve_session_import_cap_kwh(hh_sun, 16.0) == 32.0
    assert hh_sun.effective_import_cap_kwh == 32.0


@pytest.mark.asyncio
async def test_dispatcher_power_up_ignores_16kwh_cap_while_happy_hour_enforces_it(
    fake_hass: Any,
) -> None:
    """With free_energy_cap=16 kWh set permanently, Power Up charges uncapped while Happy Hour caps import."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_FREE_ENERGY_CALENDAR,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        INVERTER_BACKEND_VICTRON_GX,
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_PV_POWER: "sensor.gx_pv_pwr",
        CONF_PV_DAILY: "sensor.gx_pv_daily",
        CONF_GRID_POWER: "sensor.gx_grid_pwr",
        CONF_HOME_POWER: "sensor.gx_home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
        CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_up",
    }
    fake_hass.states.set("sensor.gx_soc", "40.0")
    fake_hass.states.set("sensor.gx_batt_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_pwr", "0")
    fake_hass.states.set("sensor.gx_pv_daily", "0")
    fake_hass.states.set("sensor.gx_grid_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -50000, "max": 50000, "step": 1})
    fake_hass.states.set("number.gx_min_soc", "10", {"min": 10, "max": 100, "step": 5})
    fake_hass.states.set(
        "select.gx_vebus_mode",
        "3 - On",
        {"options": ["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"]},
    )
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_up", "on")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        "2026-12-18T12:00:00+00:00",
        {
            "events": [
                {
                    "code": "PU-UNCAPPED",
                    "event_type": "TURN_UP",
                    "start": "2026-12-18T14:00:00",
                    "end": "2026-12-18T15:00:00",
                },
                {
                    "code": None,
                    "event_type": "WEEKEND_HAPPY_HOUR",
                    "start": "2026-12-19T11:00:00",
                    "end": "2026-12-19T12:00:00",
                },
            ]
        },
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["free_energy_cap"] = 16.0

    # 1. Friday 14:15 (Octopus Power Up) -> UNCAPPED full-rate force charge to 100%
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 18, 14, 15, 0)):
        await async_execute_dispatch(coord)
    attrs_pu = coord.data["target_export_attrs"]
    assert attrs_pu["export_mode"] != "Capped Free Energy Charge"
    assert "Octopus Power Up — uncapped" in attrs_pu["debug_status"]
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 100.0

    # 2. Saturday 11:15 (Octopus Happy Hour) -> CAPPED at 16.0 kWh
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 19, 11, 15, 0)):
        await async_execute_dispatch(coord)
    attrs_hh = coord.data["target_export_attrs"]
    assert attrs_hh["export_mode"] == "Capped Free Energy Charge"
    assert "Octopus Happy Hour capped import" in attrs_hh["debug_status"]
    assert attrs_hh["free_energy_import_cap_kwh"] == 16.0


@pytest.mark.asyncio
async def test_ev_engine_enforces_cap_on_happy_hour_but_not_power_up(fake_hass: Any) -> None:
    """EV controller pauses at 16 kWh on Weekend Happy Hour but stays uncapped during Octopus Power Up."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_ENABLE_EV,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_FREE_ENERGY_CALENDAR,
        EV_BACKEND_GENERIC,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    cfg = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_GENERIC,
        CONF_EV_POWER: "sensor.ev_pwr",
        CONF_EV_STATUS_ENTITY: "sensor.ev_status",
        CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
        CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
        CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_up",
    }
    fake_hass.states.set("sensor.ev_pwr", "11000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.ev_status", "Charging")
    fake_hass.states.set("switch.ev_charge", "on")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_up", "on")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        "2026-12-18T12:00:00+00:00",
        {
            "events": [
                {
                    "code": "PU-UNCAPPED",
                    "event_type": "TURN_UP",
                    "start": "2026-12-18T14:00:00",
                    "end": "2026-12-18T15:00:00",
                },
                {
                    "code": None,
                    "event_type": "WEEKEND_HAPPY_HOUR",
                    "start": "2026-12-19T11:00:00",
                    "end": "2026-12-19T12:00:00",
                },
            ]
        },
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["free_energy_cap"] = 16.0
    coord.data["free_energy_session_grid_kwh"] = 16.5

    # 1. Octopus Power Up -> cap ignored -> EV keeps charging!
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 18, 14, 30, 0)):
        attrs_pu = await async_run_ev_controller(coord)
    assert attrs_pu["free_energy_cap_reached"] is False
    assert attrs_pu["free_energy_cap_kwh"] == 0.0

    # 2. Octopus Weekend Happy Hour -> 16.5 >= 16.0 kWh -> EV stops!
    with patch.object(dt_util, "now", return_value=datetime.datetime(2026, 12, 19, 11, 30, 0)):
        attrs_hh = await async_run_ev_controller(coord)
    assert attrs_hh["free_energy_cap_reached"] is True
    assert attrs_hh["free_energy_cap_kwh"] == 16.0
    assert "Octopus Happy Hour cap" in attrs_hh["reason"]


def test_ev_card_omits_duplicate_free_energy_cap_slider_kept_only_on_energy_card() -> None:
    """Shared Free Energy Cap slider appears only on Energy card, while EV card keeps cap-reached alert."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    ev_js = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    en_js = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    assert 'data-slider="free_energy_cap"' not in ev_js
    assert "Shared Free Energy Cap Reached" in ev_js
    assert 'data-slider="free_energy_cap"' in en_js
    assert "Automatically uncapped during Octopus Power Up sessions" in en_js


# =============================================================================
# 19. V0.8.0-BETA.12: TIMEZONE-AWARE dt_util.now() HOTFIX FOR EV + FLEXIBILITY
# =============================================================================


@pytest.mark.asyncio
async def test_ev_and_flexibility_accept_timezone_aware_datetimes_without_typeerror(
    fake_hass: Any,
) -> None:
    """Real HA dt_util.now() returns offset-aware datetimes; EV & flexibility must never raise TypeError."""
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_ENABLE_EV,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_FREE_ENERGY_CALENDAR,
        EV_BACKEND_GENERIC,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller
    from custom_components.gridiq.engines.flexibility import (
        get_active_power_down_event,
        get_active_power_up_event,
        get_flexibility_payload,
    )

    cfg = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_GENERIC,
        CONF_EV_POWER: "sensor.ev_pwr",
        CONF_EV_STATUS_ENTITY: "sensor.ev_status",
        CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
        CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
        CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_up",
    }
    fake_hass.states.set("sensor.ev_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.ev_status", "Disconnected")
    fake_hass.states.set("switch.ev_charge", "off")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set(
        "calendar.octopus_energy_a_12345_octoplus_power_up",
        "off",
        {
            "start_time": "2026-12-19 11:00:00",
            "end_time": "2026-12-19 12:00:00",
            "message": "Octopus Happy Hour",
        },
    )
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        "2026-12-16T07:45:00+00:00",
        {
            "events": [
                {
                    "code": None,
                    "event_type": "WEEKEND_HAPPY_HOUR",
                    "start": "2026-12-19T11:00:00+00:00",
                    "end": "2026-12-19T12:00:00+00:00",
                }
            ]
        },
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    aware_utc = datetime.datetime(2026, 12, 16, 7, 49, 0, tzinfo=datetime.timezone.utc)
    aware_hh = datetime.datetime(
        2026, 12, 19, 11, 15, 0, tzinfo=datetime.timezone.utc
    )

    # 1. Startup EV controller run with offset-aware dt_util.now() must succeed cleanly
    with patch.object(dt_util, "now", return_value=aware_utc):
        attrs = await async_run_ev_controller(coord)
    assert attrs["ev_automation_enabled"] is True

    # 2. Direct flexibility entry points with offset-aware `now` must normalize cleanly
    assert get_active_power_up_event(coord, now=aware_utc) is None
    assert get_active_power_down_event(coord, now=aware_utc) is None
    active_hh = get_active_power_up_event(coord, now=aware_hh)
    assert active_hh is not None
    assert active_hh.session_subtype == "happy_hour"
    payload = get_flexibility_payload(coord, now=aware_utc)
    assert payload["upcoming_count"] >= 0


# =============================================================================
# 20. V0.8.0-BETA.13: CRASH-PROOF CONTROL PERSISTENCE & EV AUTO-START GUARD
# =============================================================================


@pytest.mark.asyncio
async def test_persisted_controls_survive_unavailable_ha_restore_state(fake_hass: Any) -> None:
    """Switches, numbers, and selects restore from GridIQStorage even if HA saved 'unavailable' after crash."""
    import asyncio
    from types import SimpleNamespace
    from custom_components.gridiq.const import OFFPEAK_MODE_JIT
    from custom_components.gridiq.number import NUMBERS, GridIQNumber
    from custom_components.gridiq.select import SELECTS, GridIQSelect
    from custom_components.gridiq.switch import SWITCHES, GridIQSwitch

    coord = _make_coordinator(fake_hass, {})
    unavail = SimpleNamespace(state="unavailable")

    # 1. User changes a number (Free Energy Import Cap = 16.0), switch (Peak Top-Up = True),
    #    and select (Off-Peak Charge Mode = Just-In-Time)
    cap_desc = next(d for d in NUMBERS if d.key == "free_energy_import_cap")
    topup_desc = next(d for d in SWITCHES if d.key == "peak_arbitrage_topup")
    op_desc = next(d for d in SELECTS if d.key == "offpeak_charge_mode")

    num_ent = GridIQNumber(coord, cap_desc)
    num_ent.hass = fake_hass
    num_ent.async_write_ha_state = lambda: None
    await num_ent.async_set_native_value(16.0)

    sw_ent = GridIQSwitch(coord, topup_desc)
    sw_ent.hass = fake_hass
    sw_ent.async_write_ha_state = lambda: None
    await sw_ent.async_turn_on()

    sel_ent = GridIQSelect(coord, op_desc)
    sel_ent.hass = fake_hass
    sel_ent.async_write_ha_state = lambda: None
    await sel_ent.async_select_option(OFFPEAK_MODE_JIT)

    # Confirm persisted in storage
    assert coord.storage.get_persisted_control("free_energy_cap") == 16.0
    assert coord.storage.get_persisted_control("peak_arbitrage_topup") is True
    assert coord.storage.get_persisted_control("offpeak_charge_mode") == OFFPEAK_MODE_JIT

    # 2. Simulate HA restart after a startup crash where HA RestoreEntity only returns "unavailable"
    coord2 = _make_coordinator(fake_hass, {})
    coord2.storage.data["persisted_controls"] = dict(coord.storage.data["persisted_controls"])

    num2 = GridIQNumber(coord2, cap_desc)
    num2.async_get_last_state = lambda: asyncio.sleep(0, result=unavail)
    await num2.async_added_to_hass()
    assert num2.native_value == 16.0
    assert coord2.controls["free_energy_cap"] == 16.0

    sw2 = GridIQSwitch(coord2, topup_desc)
    sw2.async_get_last_state = lambda: asyncio.sleep(0, result=unavail)
    await sw2.async_added_to_hass()
    assert sw2.is_on is True
    assert coord2.controls["peak_arbitrage_topup"] is True

    sel2 = GridIQSelect(coord2, op_desc)
    sel2.async_get_last_state = lambda: asyncio.sleep(0, result=unavail)
    await sel2.async_added_to_hass()
    assert sel2.current_option == OFFPEAK_MODE_JIT
    assert coord2.controls["offpeak_charge_mode"] == OFFPEAK_MODE_JIT
    assert coord2.controls["gentle_offpeak_charging"] is False


@pytest.mark.asyncio
async def test_switch_unavailable_last_state_never_flips_default_on_switch_off(
    fake_hass: Any,
) -> None:
    """When storage has no entry yet, an 'unavailable' RestoreEntity state preserves default_on=True."""
    import asyncio
    from types import SimpleNamespace
    from custom_components.gridiq.switch import SWITCHES, GridIQSwitch

    coord = _make_coordinator(fake_hass, {})
    ev_auto_desc = next(d for d in SWITCHES if d.key == "ev_automation_enable")
    assert ev_auto_desc.default_on is True

    sw = GridIQSwitch(coord, ev_auto_desc)
    sw.async_get_last_state = lambda: asyncio.sleep(0, result=SimpleNamespace(state="unavailable"))
    await sw.async_added_to_hass()
    assert sw.is_on is True
    assert coord.controls["ev_automation_enable"] is True


@pytest.mark.asyncio
async def test_first_upgrade_migrates_valid_restore_state_into_storage(fake_hass: Any) -> None:
    """On first boot after upgrade, valid RestoreEntity states migrate into persisted_controls."""
    import asyncio
    from types import SimpleNamespace
    from custom_components.gridiq.number import NUMBERS, GridIQNumber

    coord = _make_coordinator(fake_hass, {})
    dwell_desc = next(d for d in NUMBERS if d.key == "high_soc_dwell_penalty")
    num = GridIQNumber(coord, dwell_desc)
    num.async_get_last_state = lambda: asyncio.sleep(0, result=SimpleNamespace(state="0.15"))
    await num.async_added_to_hass()

    assert num.native_value == 0.15
    assert coord.storage.get_persisted_control("high_soc_dwell_penalty") == 0.15
    assert coord._controls_migration_dirty is True


def test_ev_unexpected_power_start_immediately_schedules_ev_controller(fake_hass: Any) -> None:
    """When EV begins drawing power unexpectedly (e.g. hardware AutoStart), EV controller runs immediately."""
    from custom_components.gridiq.const import CONF_ENABLE_EV, CONF_EV_POWER

    fake_hass.states.set("sensor.evcs_pwr", "22000", {"unit_of_measurement": "W"})
    coord = _make_coordinator(
        fake_hass, {CONF_ENABLE_EV: True, CONF_EV_POWER: "sensor.evcs_pwr"}
    )
    coord.controls["dispatcher_enable"] = True

    coro_names: list[str] = []
    orig_create = fake_hass.async_create_task

    def _capture(coro: Any) -> Any:
        coro_names.append(getattr(coro, "__name__", str(coro)))
        coro.close()
        return None

    fake_hass.async_create_task = _capture
    coord._handle_ev_power_trigger(None)
    fake_hass.async_create_task = orig_create

    assert "async_run_ev_controller" in coro_names
    assert "async_run_dispatcher" in coro_names


# =============================================================================
# 21. V0.8.0-BETA.14: SMART HOUSEHOLD LOAD FORECASTER (WEEKDAY/WEEKEND + THERMAL + DRIFT + 3D UI)
# =============================================================================


def test_load_forecaster_weekday_weekend_split_and_symmetric_outlier_rejection(
    fake_hass: Any,
) -> None:
    """Separates Weekday vs Weekend buckets over 35 days and rejects both low away-days and high spikes."""
    from custom_components.gridiq.engines.load_forecaster import compute_load_model

    coord = _make_coordinator(fake_hass, {})
    now = datetime.datetime(2026, 12, 16, 12, 0, 0)  # Wednesday

    base_date = datetime.date(2026, 12, 1)
    for d_off in range(15):
        d = base_date + datetime.timedelta(days=d_off)
        d_str = d.isoformat()
        if d.weekday() >= 5:
            vals = [1.6] * 24
        elif d_off == 2:
            vals = [0.05] * 24
        elif d_off == 7:
            vals = [6.0] * 24
        else:
            vals = [0.8] * 24
        coord.storage.data["daily_usage_history"][d_str] = vals

    model = compute_load_model(coord, now=now)
    assert model["weekday_days"] >= 10
    assert model["weekend_days"] >= 4
    assert 0.72 <= model["weekday_profile"][10] <= 0.88
    assert 1.50 <= model["weekend_profile"][10] <= 1.70


def test_load_forecaster_auto_detects_ha_workday_bank_holidays(fake_hass: Any) -> None:
    """HA Workday binary_sensor OFF on a Monday maps to weekend + is_holiday=True."""
    from custom_components.gridiq.engines.load_forecaster import resolve_day_type

    fake_hass.states.set(
        "binary_sensor.workday_sensor",
        "off",
        {"workdays": ["mon", "tue", "wed", "thu", "fri"], "days_offset": 0},
    )
    fake_hass.states.set(
        "binary_sensor.workday_tomorrow",
        "on",
        {"workdays": ["mon", "tue", "wed", "thu", "fri"], "days_offset": 1},
    )

    monday = datetime.date(2026, 12, 28)
    tuesday = datetime.date(2026, 12, 29)
    dt_mon, hol_mon, eid_mon = resolve_day_type(fake_hass, monday, today_date=monday)
    dt_tue, hol_tue, eid_tue = resolve_day_type(fake_hass, tuesday, today_date=monday)

    assert dt_mon == "weekend"
    assert hol_mon is True
    assert eid_mon == "binary_sensor.workday_sensor"
    assert dt_tue == "weekday"
    assert hol_tue is False
    assert eid_tue == "binary_sensor.workday_tomorrow"


def test_load_forecaster_hdd_thermal_regression_learns_slope_and_gates_flat_load(
    fake_hass: Any,
) -> None:
    """Learns positive HDD slope (<15.5°C) when cold weather raises residual load, and gates to 0 when flat."""
    from custom_components.gridiq.engines.load_forecaster import (
        build_load_forecast_horizon,
        compute_load_model,
    )

    coord = _make_coordinator(fake_hass, {})
    now = datetime.datetime(2026, 12, 16, 10, 0, 0)
    day_temps = [15.5, 13.0, 10.0, 7.0, 4.0, 1.0, 14.0, 8.0, 2.0, 12.0]
    for i, t_c in enumerate(day_temps):
        d = datetime.date(2026, 12, 1) + datetime.timedelta(days=i)
        d_str = d.isoformat()
        hdd = max(0.0, 15.5 - t_c)
        load_v = round(1.0 + 0.08 * hdd, 3)
        coord.storage.data["daily_usage_history"][d_str] = [load_v] * 24
        coord.storage.data["daily_usage_temps"][d_str] = [t_c] * 24
        coord.storage.data["daily_usage_day_types"][d_str] = "weekday"

    model = compute_load_model(coord, now=now)
    assert model["thermal"]["active"] is True
    assert 0.05 <= model["thermal"]["heat_slope_avg"] <= 0.11

    start_dt = datetime.datetime(2026, 12, 16, 0, 0, 0)
    cold_48, _ = build_load_forecast_horizon(
        coord, start_dt, hours=48, outdoor_temp_horizon_hourly=[0.0] * 48, now=now
    )
    mild_48, _ = build_load_forecast_horizon(
        coord, start_dt, hours=48, outdoor_temp_horizon_hourly=[15.5] * 48, now=now
    )
    assert cold_48[12] > mild_48[12] + 0.7

    coord_flat = _make_coordinator(fake_hass, {})
    for i, t_c in enumerate(day_temps):
        d = datetime.date(2026, 12, 1) + datetime.timedelta(days=i)
        d_str = d.isoformat()
        coord_flat.storage.data["daily_usage_history"][d_str] = [1.0] * 24
        coord_flat.storage.data["daily_usage_temps"][d_str] = [t_c] * 24
        coord_flat.storage.data["daily_usage_day_types"][d_str] = "weekday"

    model_flat = compute_load_model(coord_flat, now=now)
    assert model_flat["thermal"]["active"] is False
    assert model_flat["thermal"]["heat_slope_avg"] == 0.0


def test_load_forecaster_live_intraday_drift_is_bounded_and_decays_without_altering_tomorrow(
    fake_hass: Any,
) -> None:
    """Same-day drift clamps to ±load_drift_cap, decays over 8h, and leaves tomorrow unaffected."""
    from custom_components.gridiq.engines.load_forecaster import build_load_forecast_horizon

    coord = _make_coordinator(fake_hass, {})
    now = datetime.datetime(2026, 12, 16, 10, 0, 0)
    for d_off in range(10):
        d_str = (datetime.date(2026, 12, 1) + datetime.timedelta(days=d_off)).isoformat()
        coord.storage.data["daily_usage_history"][d_str] = [1.0] * 24
        coord.storage.data["daily_usage_day_types"][d_str] = "weekday"

    coord.storage.data["today_hourly_usage"] = [2.0] * 10 + [0.0] * 14
    coord.controls["load_drift_cap"] = 25.0
    coord.controls["load_forecast_scaling"] = 100.0

    start_dt = datetime.datetime(2026, 12, 16, 0, 0, 0)
    horizon, meta = build_load_forecast_horizon(coord, start_dt, hours=48, now=now)

    assert meta["drift"]["active"] is True
    assert meta["drift"]["factor"] == 1.25
    assert abs(horizon[10] - 1.25) < 0.03
    assert abs(horizon[14] - 1.125) < 0.03
    assert abs(horizon[18] - 1.0) < 0.03
    assert abs(horizon[34] - 1.0) < 0.03


def test_load_forecaster_cross_midnight_friday_to_saturday_scaling_and_legacy_toggle(
    fake_hass: Any,
) -> None:
    """48h horizon transitions Friday Weekday -> Saturday Weekend, honours scaling, and falls back when OFF."""
    from custom_components.gridiq.engines.load_forecaster import build_load_forecast_horizon

    coord = _make_coordinator(fake_hass, {})
    friday_now = datetime.datetime(2026, 12, 18, 22, 0, 0)
    for d_off in range(14):
        d = datetime.date(2026, 12, 1) + datetime.timedelta(days=d_off)
        coord.storage.data["daily_usage_history"][d.isoformat()] = (
            [2.0] * 24 if d.weekday() >= 5 else [1.0] * 24
        )
    coord.storage.data["hourly_load_profile"] = [1.2] * 24
    coord.controls["load_drift_cap"] = 0.0
    coord.controls["load_forecast_scaling"] = 110.0

    start_dt = datetime.datetime(2026, 12, 18, 0, 0, 0)
    horizon, _ = build_load_forecast_horizon(coord, start_dt, hours=48, now=friday_now)
    assert abs(horizon[23] - 1.10) < 0.03
    assert abs(horizon[32] - 2.20) < 0.03

    coord.controls["smart_load_forecaster"] = False
    legacy_48, _ = build_load_forecast_horizon(coord, start_dt, hours=48, now=friday_now)
    assert abs(legacy_48[23] - 1.32) < 0.03
    assert abs(legacy_48[32] - 1.32) < 0.03


def test_load_learning_payload_3d_surface_and_frontend_accordion_wiring(fake_hass: Any) -> None:
    """Payload builds 6x12 Weekday/Weekend 3D grids and frontend wires interactive 3D/2D Load accordion."""
    from custom_components.gridiq.engines.load_forecaster import get_load_learning_payload

    coord = _make_coordinator(fake_hass, {})
    payload = get_load_learning_payload(coord, now=datetime.datetime(2026, 12, 16, 19, 30, 0))
    surf = payload["surface"]
    assert len(surf["weekday_grid"]) == 6
    assert len(surf["weekday_grid"][0]) == 12
    assert len(surf["weekend_grid"]) == 6
    assert len(surf["weekend_grid"][0]) == 12
    assert len(payload["today_forecast"]) == 24

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_base = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")

    assert "gridiq/get_load_learning" in init_txt
    assert "smart_load_forecaster" in js_base
    assert "load_forecast_scaling" in js_base
    assert "load_drift_cap" in js_base
    assert "Household Load Learning" in js_en
    assert "_buildLoadSurface3DSvg" in js_en
    assert "_buildLoadCurves2DSvg" in js_en
    assert "data-load-surf-drag" in js_en


# =============================================================================
# 22. V0.8.0-BETA.15: 3D SKY OBSTRUCTION MAP, 48H WHAT-IF SANDBOX & DAILY KPI AUTO-OPTIMIZER
# =============================================================================


def test_solar_damping_option_b_3d_sky_map_projects_shading_and_tracks_ha_sun(
    fake_hass: Any,
) -> None:
    """Option B sky map seeds day-1 horizon shading, tracks HA sun.sun, and records observed cells."""
    from custom_components.gridiq.engines.solar_damping import (
        _record_sky_grid_observation,
        get_solar_damping_payload,
    )

    fake_hass.states.set("sun.sun", "above_horizon", {"azimuth": 152.0, "elevation": 13.5})
    coord = _make_coordinator(fake_hass, {})
    factors = [1.0] * 24
    factors[10] = 0.45  # Morning obstruction
    coord.storage.data["solar_damping_factors"] = factors

    now = datetime.datetime(2026, 12, 16, 10, 30, 0)
    _record_sky_grid_observation(coord, now, actual_hour_kwh=0.9, forecast_hour_kwh=2.0)

    payload = get_solar_damping_payload(coord, now=now)
    sky = payload["sky_map"]
    assert len(sky["grid"]) == 7
    assert len(sky["grid"][0]) == 12
    assert sky["observed_cells"] == 1
    assert sky["live_sun"]["from_ha"] is True
    assert sky["live_sun"]["az"] == 152.0
    assert sky["live_sun"]["el"] == 13.5
    assert sky["live_sun"]["trans"] == 0.45
    assert len(sky["today_arc"]) >= 5


@pytest.mark.asyncio
async def test_what_if_sandbox_is_completely_stateless_and_computes_no_battery_counterfactual(
    fake_hass: Any,
) -> None:
    """What-If DP runs in memory without mutating live controls or storage and reports explicit diffs."""
    from custom_components.gridiq.const import OFFPEAK_MODE_GENTLE, OFFPEAK_MODE_JIT
    from custom_components.gridiq.engines.what_if import async_run_what_if

    coord = _make_coordinator(fake_hass, {})
    coord.controls["battery_capacity"] = 77.0
    coord.controls["max_export_rate"] = 10.0
    coord.controls["offpeak_charge_mode"] = OFFPEAK_MODE_GENTLE
    coord.controls["high_soc_dwell_penalty"] = 0.05
    orig_controls = dict(coord.controls)

    res = await async_run_what_if(
        coord,
        overrides={
            "battery_capacity": 140.0,  # Hypothetical hardware
            "max_export_rate": 0.0,  # Hypothetical DNO
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,  # Safe strategy
            "high_soc_dwell_penalty": 0.15,  # Safe strategy
            "spike_replay_65p": True,  # Hypothetical stress
        },
        now=datetime.datetime(2026, 12, 16, 12, 0, 0),
    )

    # Zero mutation of live controls!
    assert coord.controls == orig_controls
    assert res["sandbox"] is True
    assert len(res["live"]["soc_96"]) == 96
    assert len(res["what_if"]["soc_96"]) == 96
    assert "total_48h_net_gbp" in res["no_battery"]

    # Explicit itemised Setting: Old -> New list + skipped hypothetical hardware/stress names
    summaries = [c["summary"] for c in res["safe_changes"]]
    assert any("Off-Peak Mode: Gentle → Just-In-Time" in s for s in summaries)
    assert any("Dwell Penalty: 0.05p → 0.15p" in s for s in summaries)
    assert "Battery Size" in res["skipped_hypothetical"]
    assert "Max Export Rate" in res["skipped_hypothetical"]
    assert "65p Spike Replay" in res["skipped_hypothetical"]


@pytest.mark.asyncio
async def test_apply_what_if_strategy_enforces_server_side_allowlist_and_blocks_hardware_writes(
    fake_hass: Any,
) -> None:
    """Server-side allowlist promotes safe strategy knobs and rejects hardware/DNO keys even if forged."""
    from custom_components.gridiq.const import OFFPEAK_MODE_GENTLE, OFFPEAK_MODE_JIT
    from custom_components.gridiq.engines.what_if import async_apply_safe_strategy

    coord = _make_coordinator(fake_hass, {})
    coord.controls["dispatcher_enable"] = False  # Don't dispatch hardware in unit test
    coord.controls["battery_capacity"] = 77.0
    coord.controls["max_export_rate"] = 10.0
    coord.controls["offpeak_charge_mode"] = OFFPEAK_MODE_GENTLE
    coord.controls["high_soc_dwell_penalty"] = 0.05

    out = await async_apply_safe_strategy(
        coord,
        {
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,
            "high_soc_dwell_penalty": 0.15,
            "battery_capacity": 150.0,  # MUST be rejected
            "max_export_rate": 30.0,  # MUST be rejected
        },
    )

    assert coord.controls["offpeak_charge_mode"] == OFFPEAK_MODE_JIT
    assert coord.controls["gentle_offpeak_charging"] is False
    assert coord.controls["high_soc_dwell_penalty"] == 0.15
    assert coord.storage.get_persisted_control("offpeak_charge_mode") == OFFPEAK_MODE_JIT
    assert coord.storage.get_persisted_control("high_soc_dwell_penalty") == 0.15
    # Hardware/DNO keys untouched & explicitly rejected
    assert coord.controls["battery_capacity"] == 77.0
    assert coord.controls["max_export_rate"] == 10.0
    assert "battery_capacity" in out["rejected"]
    assert "max_export_rate" in out["rejected"]
    assert out["applied_count"] == 2


@pytest.mark.asyncio
async def test_daily_strategy_auto_optimizer_open_loop_stress_keeps_chemistry_fixed_and_explores_80_pct(
    fake_hass: Any,
) -> None:
    """Mode 2 freezes high_soc_dwell_penalty & wear, explores 80-100% / 10-30%, and runs open-loop P10 replay."""
    from custom_components.gridiq.engines.what_if import (
        TACTICAL_AUTO_KEYS,
        _replay_committed_plan_open_loop,
        async_optimize_daily_strategy,
    )

    # 1. Chemistry longevity parameters must NEVER be in TACTICAL_AUTO_KEYS
    assert "high_soc_dwell_penalty" not in TACTICAL_AUTO_KEYS
    assert "battery_wear_cost" not in TACTICAL_AUTO_KEYS
    assert "max_grid_charge_soc" in TACTICAL_AUTO_KEYS
    assert "min_target_soc" in TACTICAL_AUTO_KEYS
    assert "arbitrage_margin" in TACTICAL_AUTO_KEYS

    # 2. Direct open-loop stress test: an under-charged 80% overnight plan hit by cloudy P10 + heavy load
    #    must incur real peak import shortfall & higher cost than a 95% charged plan!
    rates_spec = {
        "import_p": [7.0 if (i % 48 < 11 or i % 48 == 47) else 34.0 for i in range(96)],
        "export_p": [12.0] * 96,
        "offpeak_mask": [(i % 48 < 11 or i % 48 == 47) for i in range(96)],
        "standing_charge_p": 50.0,
    }
    plan_80 = [{"state": "📥" if (i % 48 < 11) else "─", "kw": 12.0 if (i % 48 < 11) else 0.0, "limit": 80 if (i % 48 < 11) else "", "cost": 0.0, "soc": 50.0} for i in range(96)]
    plan_95 = [{"state": "📥" if (i % 48 < 11) else "─", "kw": 12.0 if (i % 48 < 11) else 0.0, "limit": 95 if (i % 48 < 11) else "", "cost": 0.0, "soc": 50.0} for i in range(96)]
    cloudy_p10 = [0.05] * 96
    heavy_load = [1.8] * 96  # 1.8 kWh/30m = 3.6 kW continuous -> drains 80% battery before evening ends

    rep_80 = _replay_committed_plan_open_loop(
        plan_80,
        real_solar_96=cloudy_p10,
        real_load_96=heavy_load,
        rates_spec=rates_spec,
        battery_cap_kwh=77.0,
        floor_pct=20.0,
        max_grid_soc=80.0,
        max_charge_kw=20.0,
        max_export_kw=10.0,
        inverter_eff=0.96,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
        midnight_start_pct=25.0,
        live_start_pct=25.0,
        t_now=0,
        t_now_rem_hrs=0.5,
        actual_slots=[],
        flex_export_bonus_p_horizon=[0.0] * 96,
        flex_vpp_yield_mask=[False] * 96,
    )
    rep_95 = _replay_committed_plan_open_loop(
        plan_95,
        real_solar_96=cloudy_p10,
        real_load_96=heavy_load,
        rates_spec=rates_spec,
        battery_cap_kwh=77.0,
        floor_pct=20.0,
        max_grid_soc=95.0,
        max_charge_kw=20.0,
        max_export_kw=10.0,
        inverter_eff=0.96,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
        midnight_start_pct=25.0,
        live_start_pct=25.0,
        t_now=0,
        t_now_rem_hrs=0.5,
        actual_slots=[],
        flex_export_bonus_p_horizon=[0.0] * 96,
        flex_vpp_yield_mask=[False] * 96,
    )
    assert rep_80["peak_import_kwh"] > rep_95["peak_import_kwh"]
    assert rep_80["floor_exposure_hrs"] > rep_95["floor_exposure_hrs"]
    assert rep_80["econ_adj_48h_gbp"] > rep_95["econ_adj_48h_gbp"]

    # 3. Full 2-stage optimizer respects fixed high_soc_dwell_penalty, enforces floor >= 10%, and evaluates >10 plans
    coord = _make_coordinator(fake_hass, {})
    coord.controls["dispatcher_enable"] = False
    coord.controls["high_soc_dwell_penalty"] = 0.25
    now = datetime.datetime(2026, 12, 16, 16, 15, 0)

    prot = await async_optimize_daily_strategy(coord, appetite_pct=10.0, apply_changes=False, now=now)
    prof = await async_optimize_daily_strategy(coord, appetite_pct=95.0, apply_changes=False, now=now)

    assert prot["appetite_label"] == "Protective"
    assert prof["appetite_label"] == "Profit-First"
    assert prot["stress_method"] == "open_loop_p10_115pct"
    assert prot["candidates_evaluated"] >= 12
    assert len(prot["baseline"]["soc_96"]) == 96
    assert len(prot["recommended"]["soc_96"]) == 96
    assert "total_48h_net_gbp" in prot["no_battery"]
    assert prot["brain_headline"] and prot["horizon_label"]
    assert prot["recommended_tactical"]["min_target_soc"] >= 10.0
    assert prof["recommended_tactical"]["min_target_soc"] >= 10.0
    assert "high_soc_dwell_penalty" not in prot["recommended_tactical"]
    assert coord.controls["high_soc_dwell_penalty"] == 0.25
    assert prot["auto_applied"] is False


def test_beta15_frontend_and_websocket_wiring() -> None:
    """Verify Solar 3-Tab + Option B 3D Sky Map + Rates Accordions + What-If & Optimizer wiring."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_base = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")

    for cmd in (
        "gridiq/get_solar_damping",
        "gridiq/run_what_if",
        "gridiq/optimize_strategy",
        "gridiq/get_optimize_progress",
        "gridiq/apply_what_if_strategy",
    ):
        assert cmd in init_txt
        assert cmd in js_en

    assert "daily_auto_optimize_strategy" in js_base
    assert "strategy_appetite_pct" in js_base
    assert "_buildSolarSky3DSvg" in js_en
    assert "_renderSolarDampingCard" in js_en
    assert "_renderWhatIfSandboxBody" in js_en
    assert "_buildWhatIfOverlaySvg" in js_en
    assert "Skipped hypothetical:" in js_en
    assert "3D Horizon &amp; Shading Map" in js_en
    assert "data-opt-progress-txt" in js_en
    assert "CLOUDY-DAY RISK (P10)" in js_en
    assert "_renderUnifiedScenarioResults" in js_en
    assert "_ws_registered_cmds" in init_txt
    assert ": }" not in js_en  # Guard against empty ternary syntax errors


# =============================================================================
# 23. V0.8.0-BETA.16: 12-MONTH ANNUAL WHAT-IF, ROI, 4-SEASON PLAYBOOK & TARIFF TOURNAMENT
# =============================================================================


def test_annual_simulator_stratified_sampling_and_payback_degradation() -> None:
    """Fast 48-day sampling weights cleanly to ~365 days; 15-yr payback accounts for fade & inflation."""
    from custom_components.gridiq.engines.annual_simulator import (
        _compute_payback_projection,
        _generate_fallback_weather_days,
        _select_sample_days,
    )

    days = _generate_fallback_weather_days(datetime.date(2026, 12, 10), 52.85, -1.55)
    assert len(days) == 365
    fast_samples = _select_sample_days(days, "fast")
    assert len(fast_samples) == 48
    weight_sum = sum(w for _, w in fast_samples)
    assert 364.0 <= weight_sum <= 366.0

    full_samples = _select_sample_days(days, "full")
    assert len(full_samples) == 365

    pb = _compute_payback_projection(
        system_cost_gbp=12000.0,
        year1_savings_gbp=2000.0,
        annual_cycles=260.0,
        annual_dwell_hrs=1200.0,
        inflation_pct=3.0,
        is_nmc=False,
    )
    assert pb["payback_years"] is not None
    assert 5.0 <= pb["payback_years"] <= 7.5
    assert 75.0 <= pb["year10_soh_pct"] <= 95.0
    assert len(pb["series"]) == 15


def test_annual_simulator_heatpump_and_basic_timer_counterfactuals() -> None:
    """HP demand rises in winter vs summer and Basic Timer handles off-peak charging cleanly."""
    from custom_components.gridiq.engines.annual_simulator import (
        _estimate_hp_hourly_kwh,
        _simulate_basic_timer_day,
    )

    op_mask = [(i < 12) for i in range(48)]
    winter_hp = _estimate_hp_hourly_kwh(
        [0.0] * 24, [10.0] * 24,
        htc_w_per_k=350.0, solar_gamma=330.0, target_temp_c=21.0,
        summer_cutoff_c=17.0, max_output_kw=7.0, dhw_setpoint_c=50.0, offpeak_mask_48=op_mask,
    )
    summer_hp = _estimate_hp_hourly_kwh(
        [21.0] * 24, [500.0] * 24,
        htc_w_per_k=350.0, solar_gamma=330.0, target_temp_c=21.0,
        summer_cutoff_c=17.0, max_output_kw=7.0, dhw_setpoint_c=50.0, offpeak_mask_48=op_mask,
    )
    assert sum(winter_hp) > sum(summer_hp) * 5.0

    basic = _simulate_basic_timer_day(
        import_p=[7.0 if op_mask[i] else 30.0 for i in range(48)],
        export_p=[15.0] * 48,
        offpeak_mask=op_mask,
        standing_charge_p=50.0,
        load_48=[0.6] * 48,
        solar_48=[0.0] * 48,
        battery_cap_kwh=40.0,
        floor_kwh=8.0,
        max_grid_charge_kwh=38.0,
        max_charge_kw=10.0,
        inverter_eff=0.96,
        battery_dc_rte=0.92,
        start_soc_kwh=10.0,
    )
    assert basic["net_gbp"] > 0.0
    assert basic["efc"] > 0.4


@pytest.mark.asyncio
async def test_annual_simulator_full_run_stateless_and_saved_runs_cap(fake_hass: Any) -> None:
    """Annual simulation returns 4 counterfactuals, 12x24 3D terrain, Reality Band & enforces 5-run cap."""
    import time as _time
    from custom_components.gridiq.engines.annual_simulator import (
        _generate_fallback_weather_days,
        async_delete_annual_run,
        async_run_annual_simulation,
        async_save_annual_run,
    )
    from custom_components.gridiq.engines.solar_damping import _get_location_lat_lon

    coord = _make_coordinator(fake_hass, {})
    lat, lon = _get_location_lat_lon(coord)
    coord.storage.data["annual_sim_cache"] = {
        "lat_lon_key": f"{lat:.2f},{lon:.2f}",
        "weather_fetched_ts": _time.time(),
        "weather_source": "seasonal_fallback",
        "weather_days": _generate_fallback_weather_days(
            datetime.date(2026, 12, 10), lat, lon
        ),
    }
    orig_controls = dict(coord.controls)

    res = await async_run_annual_simulation(
        coord,
        {"sample_mode": "fast", "weekly_ev_kwh": 60.0, "include_heat_pump": True, "system_cost_gbp": 15000.0},
    )
    assert coord.controls == orig_controls
    assert res["days_simulated"] == 48
    assert len(res["monthly"]) == 12
    assert len(res["terrain_3d"]["cost_grid"]) == 12
    assert len(res["terrain_3d"]["cost_grid"][0]) == 24
    assert res["annual"]["gridiq_gbp"] <= res["annual"]["basic_gbp"] + 50.0
    assert "reality_band" in res and "value_streams" in res and "payback" in res
    if res["annual"]["solar_kwh"] > 100:
        assert res["annual"]["solar_self_consumption_pct"] > 0.0
        assert res["annual"]["self_sufficiency_pct"] > 0.0

    for i in range(7):
        runs = await async_save_annual_run(coord, f"Run {i}")
    assert len(runs) == 5
    runs_after_del = await async_delete_annual_run(coord, runs[0]["id"])
    assert len(runs_after_del) == 4


def test_beta16_frontend_and_websocket_wiring() -> None:
    """Verify all 6 Annual ROI WebSocket commands, progress pill, 3D terrain & JS syntax."""
    import json as _json
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    manifest = _json.loads((cc_dir / "manifest.json").read_text(encoding="utf-8"))

    from custom_components.gridiq.const import VERSION
    assert manifest["version"] == VERSION
    for cmd in (
        "gridiq/run_annual_simulation",
        "gridiq/get_annual_progress",
        "gridiq/run_seasonal_playbook",
        "gridiq/run_annual_tournament",
        "gridiq/save_annual_run",
        "gridiq/delete_annual_run",
    ):
        assert cmd in init_txt
        assert cmd in js_en

    assert "12-Month ROI" in js_en
    assert "data-ann-progress-txt" in js_en
    assert "_buildAnnualTerrain3DSvg" in js_en
    assert "_buildAnnual2DBarsSvg" in js_en
    assert "_buildAnnualPaybackAndStreamsHtml" in js_en
    assert "4-Season Strategy Guide" in js_en
    assert "UK Tariff Comparison" in js_en
    assert "Battery Sizing Sweet-Spot" in js_en
    assert "getAttribute('data-ann-2d')" in js_en
    assert "getAttribute('data-ann-3d')" in js_en
    assert "solar_fade_pct" in js_en
    assert "Annual Saving (£/yr)" in js_en
    assert "dataset.ann2d" not in js_en
    assert "dataset.ann3d" not in js_en
    assert ": }" not in js_en


# =============================================================================
# 24. V0.8.0-BETA.17: MINI / BMW (CARDATA) EV ADAPTER & TIMED PLAN OVERRIDES
# =============================================================================


def test_mini_bmw_cardata_adapter_registration_and_capabilities(fake_hass: Any) -> None:
    """MINI / BMW CarData adapter is registered, read-only (no wake), and handles CarData states."""
    from custom_components.gridiq.adapters.base import VehiclePlugState
    from custom_components.gridiq.adapters.registry import (
        get_vehicle_adapter,
        get_vehicle_select_options,
    )
    from custom_components.gridiq.const import VEHICLE_ADAPTER_MINI_BMW

    adapter = get_vehicle_adapter(VEHICLE_ADAPTER_MINI_BMW)
    assert adapter.adapter_id == "mini_bmw"
    assert adapter.capabilities.supports_wake is False
    assert adapter.capabilities.wake_settle_s == 0.0
    assert adapter.default_max_amps == 32
    assert "bavariandata" in adapter.platforms
    assert "cardata" in adapter.platforms
    assert "bmw_cardata" in adapter.platforms

    opt_vals = [o["value"] for o in get_vehicle_select_options()]
    assert "mini_bmw" in opt_vals

    eid = "sensor.mini_cooper_se_charging_status"
    assert adapter.parse_plug_state(fake_hass, eid, "CHARGINGACTIVE") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, eid, "FINISHED_FULLY_CHARGED") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, eid, "PLUGGED_IN_NOT_CHARGING") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, eid, "WAITING_FOR_CHARGING") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, eid, "NOCHARGING") == VehiclePlugState.UNPLUGGED
    assert adapter.parse_plug_state(fake_hass, eid, "DISCONNECTED") == VehiclePlugState.UNPLUGGED


def test_mini_bmw_cardata_discovery_excludes_account_hub(fake_hass: Any) -> None:
    """MINI / BMW discovery finds BavarianData / CarData vehicles and ignores account-only hubs."""
    from custom_components.gridiq.adapters.vehicles.mini_bmw import MiniBMWVehicleAdapter

    adapter = MiniBMWVehicleAdapter()
    assert adapter._is_account_hub_device(
        [
            {"blob": "sensor.bavariandata_stream_connection_status"},
            {"blob": "sensor.bavariandata_api_quota_remaining"},
        ]
    ) is True
    assert adapter._is_account_hub_device(
        [
            {"blob": "sensor.mini_cooper_se_battery_level"},
            {"blob": "binary_sensor.mini_cooper_se_plug_connected"},
        ]
    ) is False


def test_plan_override_presets_validation_and_auto_expiry(fake_hass: Any) -> None:
    """All 5 Timed Plan Override presets build cleanly and auto-expire without mutating controls."""
    from custom_components.gridiq.const import (
        PLAN_OVERRIDE_GUESTS_HIGH_LOAD,
        PLAN_OVERRIDE_HOLD_NO_EXPORT,
        PLAN_OVERRIDE_HOLIDAY_AWAY,
        PLAN_OVERRIDE_STORM_PREP,
        PLAN_OVERRIDE_TIMED_BOOST,
    )
    from custom_components.gridiq.engines.plan_overrides import (
        build_plan_override_record,
        check_and_prune_expired_override,
        get_active_plan_override,
    )

    now = datetime.datetime(2026, 12, 17, 14, 0, 0)
    storm = build_plan_override_record(PLAN_OVERRIDE_STORM_PREP, duration_hours=12, now=now)
    assert storm["action"] == "charge"
    assert storm["target_soc_pct"] == 100.0
    assert storm["min_soc_floor_pct"] == 80.0
    assert storm["block_export"] is True

    guests = build_plan_override_record(PLAN_OVERRIDE_GUESTS_HIGH_LOAD, until_midnight=True, now=now)
    assert guests["load_scale_mult"] == 1.25
    assert guests["expires_at"].endswith("23:59:00")

    holiday = build_plan_override_record(PLAN_OVERRIDE_HOLIDAY_AWAY, duration_hours=72, now=now)
    assert holiday["load_scale_mult"] == 0.50
    assert holiday["hp_temp_offset_c"] == -4.0
    assert holiday["pause_dhw"] is True
    assert holiday["block_export"] is False

    hold = build_plan_override_record(PLAN_OVERRIDE_HOLD_NO_EXPORT, duration_hours=6, now=now)
    assert hold["block_export"] is True
    assert hold["action"] is None

    boost_exp = build_plan_override_record(
        PLAN_OVERRIDE_TIMED_BOOST, duration_hours=2, action="export", reserve_soc_pct=30.0, now=now
    )
    assert boost_exp["action"] == "export"
    assert boost_exp["min_soc_floor_pct"] == 30.0

    coord = _make_coordinator(fake_hass, {})
    orig_controls = dict(coord.controls)
    coord.storage.set_plan_override(storm)
    assert get_active_plan_override(coord, now=now + datetime.timedelta(hours=6)) is not None
    assert get_active_plan_override(coord, now=now + datetime.timedelta(hours=13)) is None
    assert check_and_prune_expired_override(coord, now=now + datetime.timedelta(hours=13)) is True
    assert coord.storage.get_plan_override() == {}
    assert coord.controls == orig_controls


@pytest.mark.asyncio
async def test_plan_override_set_clear_and_load_forecaster_integration(fake_hass: Any) -> None:
    """Activating Guests (+25%) or Holiday (50%) scales load forecast without mutating controls."""
    from custom_components.gridiq.const import (
        PLAN_OVERRIDE_GUESTS_HIGH_LOAD,
        PLAN_OVERRIDE_HOLIDAY_AWAY,
    )
    from custom_components.gridiq.engines.load_forecaster import compute_load_model
    from custom_components.gridiq.engines.plan_overrides import (
        async_clear_plan_override,
        async_set_plan_override,
    )

    coord = _make_coordinator(fake_hass, {})
    now = datetime.datetime(2026, 12, 17, 14, 0, 0)
    base_scale = compute_load_model(coord, now=now)["scale_mult"]

    await async_set_plan_override(
        coord, PLAN_OVERRIDE_GUESTS_HIGH_LOAD, duration_hours=6, replan_now=False, now=now
    )
    guest_scale = compute_load_model(coord, now=now)["scale_mult"]
    assert abs(guest_scale - (base_scale * 1.25)) < 0.01

    await async_set_plan_override(
        coord, PLAN_OVERRIDE_HOLIDAY_AWAY, duration_hours=48, replan_now=False, now=now
    )
    hol_scale = compute_load_model(coord, now=now)["scale_mult"]
    assert abs(hol_scale - (base_scale * 0.50)) < 0.01

    await async_clear_plan_override(coord, replan_now=False)
    assert abs(compute_load_model(coord, now=now)["scale_mult"] - base_scale) < 0.001


def test_beta17_frontend_services_and_websocket_wiring() -> None:
    """Verify beta.17 version, MINI/BMW adapter, Timed Plan Override WS/services & clean JS."""
    import json as _json
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    svc_txt = (cc_dir / "services.yaml").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    manifest = _json.loads((cc_dir / "manifest.json").read_text(encoding="utf-8"))

    from custom_components.gridiq.const import VERSION
    assert manifest["version"] == VERSION
    for cmd in ("gridiq/set_plan_override", "gridiq/clear_plan_override"):
        assert cmd in init_txt
        assert cmd in js_en
    for svc in ("set_plan_override", "clear_plan_override"):
        assert svc in init_txt
        assert f"{svc}:" in svc_txt

    assert "Quick Plan Overrides (Timed)" in js_en
    assert "_renderPlanOverrideBanner" in js_en
    assert "_renderPlanOverrideDrawer" in js_en
    assert ": }" not in js_en

    # Guard ALL frontend JS bundles against `${` outside template literals or unbalanced tokens
    for js_file in sorted((cc_dir / "frontend").glob("*.js")):
        code = js_file.read_text(encoding="utf-8")
        n = len(code)
        idx = 0
        line_no = 1
        stk: list[tuple[str, int]] = []
        in_tpl = False
        prev_ch = ""
        while idx < n:
            ch = code[idx]
            if in_tpl:
                if ch == "\\":
                    if idx + 1 < n and code[idx + 1] == "\n":
                        line_no += 1
                    idx += 2
                    continue
                if ch == "`":
                    in_tpl = False
                    prev_ch = "`"
                    idx += 1
                    continue
                if ch == "$" and idx + 1 < n and code[idx + 1] == "{":
                    stk.append(("${", line_no))
                    in_tpl = False
                    prev_ch = "{"
                    idx += 2
                    continue
                if ch == "\n":
                    line_no += 1
                idx += 1
                continue
            if ch == "\n":
                line_no += 1
                idx += 1
                continue
            if ch in " \t\r":
                idx += 1
                continue
            if ch == "/" and idx + 1 < n and code[idx + 1] == "/":
                while idx < n and code[idx] != "\n":
                    idx += 1
                continue
            if ch == "/" and idx + 1 < n and code[idx + 1] == "*":
                idx += 2
                while idx + 1 < n and not (code[idx] == "*" and code[idx + 1] == "/"):
                    if code[idx] == "\n":
                        line_no += 1
                    idx += 1
                idx += 2
                continue
            if ch == "/" and prev_ch in ("", "(", "[", "{", ",", "=", ":", ";", "!", "&", "|", "?", "+", "-", "*", "~"):
                idx += 1
                in_cls = False
                while idx < n and code[idx] != "\n":
                    if code[idx] == "\\":
                        idx += 2
                        continue
                    if code[idx] == "[":
                        in_cls = True
                    elif code[idx] == "]":
                        in_cls = False
                    elif code[idx] == "/" and not in_cls:
                        idx += 1
                        while idx < n and code[idx].isalpha():
                            idx += 1
                        break
                    idx += 1
                prev_ch = "r"
                continue
            if ch in ("'", '"'):
                q = ch
                idx += 1
                while idx < n:
                    if code[idx] == "\\":
                        idx += 2
                        continue
                    if code[idx] == q:
                        idx += 1
                        break
                    idx += 1
                prev_ch = "s"
                continue
            if ch == "`":
                in_tpl = True
                idx += 1
                continue
            assert not (ch == "$" and idx + 1 < n and code[idx + 1] == "{"), (
                f"{js_file.name}:L{line_no} has '${{' outside a template literal"
            )
            if ch in "([{":
                stk.append((ch, line_no))
                prev_ch = ch
            elif ch in ")]}":
                top, _ = stk.pop()
                if ch == "}" and top == "${":
                    in_tpl = True
                else:
                    assert {"(": ")", "[": "]", "{": "}"}[top] == ch
                    prev_ch = ch
            else:
                prev_ch = ch
            idx += 1
        assert not in_tpl and not stk, f"Unclosed JS syntax in {js_file.name}"


# =============================================================================
# 25. V0.8.0-BETA.19: ZERO-TOUCH GOODWE INVERTER ADAPTER (BUILT-IN & EMS MODE)
# =============================================================================


def test_goodwe_zero_touch_discovery_and_polarity_conventions(fake_hass: Any) -> None:
    """GoodWe adapter auto-discovers telemetry, DoD (on-grid only), EMS/Eco entities & sign polarity."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import (
        get_inverter_adapter,
        get_inverter_select_options,
    )
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_BATTERY_TEMP,
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_ECO_POWER_ENTITY,
        CONF_GOODWE_ECO_SOC_ENTITY,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_INVERT_GRID_POWER,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_DAILY,
        CONF_PV_POWER,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_EMS,
        INVERTER_BACKEND_GOODWE,
    )

    opt_vals = [o["value"] for o in get_inverter_select_options()]
    assert INVERTER_BACKEND_GOODWE in opt_vals

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg

    gw_entities = [
        ("sensor.goodwe_battery_state_of_charge", "65", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.goodwe_battery_power", "2500", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.goodwe_battery_temperature", "22.5", {"device_class": "temperature", "unit_of_measurement": "°C"}),
        ("sensor.goodwe_pv_power", "3200", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.goodwe_pv1_power", "1600", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.goodwe_today_s_pv_generation", "12.4", {"device_class": "energy", "unit_of_measurement": "kWh"}),
        ("sensor.goodwe_on_grid_export_power", "1200", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.goodwe_house_consumption", "4500", {"device_class": "power", "unit_of_measurement": "W"}),
        ("select.goodwe_inverter_operation_mode", "general", {"options": ["general", "off_grid", "backup", "eco_charge", "eco_discharge"]}),
        ("select.goodwe_ems_mode", "auto", {"options": ["auto", "battery_standby", "charge_pv", "charge_battery", "buy_power", "discharge_pv", "sell_power", "discharge_battery"]}),
        ("number.goodwe_ems_power_limit", "10000", {"min": 0, "max": 10000, "step": 100, "unit_of_measurement": "W"}),
        ("number.goodwe_eco_mode_power", "100", {"min": 0, "max": 100, "step": 1, "unit_of_measurement": "%"}),
        ("number.goodwe_eco_mode_soc", "100", {"min": 0, "max": 100, "step": 1, "unit_of_measurement": "%"}),
        ("number.goodwe_depth_of_discharge_on_grid", "80", {"min": 0, "max": 89, "step": 1, "unit_of_measurement": "%", "friendly_name": "Depth of discharge (on-grid)"}),
        ("number.goodwe_depth_of_discharge_backup", "90", {"min": 0, "max": 90, "step": 1, "unit_of_measurement": "%", "friendly_name": "Depth of discharge (backup)"}),
    ]
    for eid, val, attrs in gw_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="goodwe",
            device_id="goodwe_dev_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
            name=attrs.get("friendly_name"),
        )

    adapter = get_inverter_adapter(INVERTER_BACKEND_GOODWE)
    disc = adapter.discover(fake_hass)

    assert disc[CONF_BATTERY_SOC] == "sensor.goodwe_battery_state_of_charge"
    assert disc[CONF_BATTERY_POWER] == "sensor.goodwe_battery_power"
    assert disc[CONF_INVERT_BATTERY_POWER] is True
    assert disc[CONF_BATTERY_TEMP] == "sensor.goodwe_battery_temperature"
    assert disc[CONF_PV_POWER] == "sensor.goodwe_pv_power"
    assert disc[CONF_PV_DAILY] == "sensor.goodwe_today_s_pv_generation"
    assert disc[CONF_GRID_POWER] == "sensor.goodwe_on_grid_export_power"
    assert disc[CONF_INVERT_GRID_POWER] is True
    assert disc[CONF_HOME_POWER] == "sensor.goodwe_house_consumption"
    assert disc[CONF_WORK_MODE_ENTITY] == "select.goodwe_inverter_operation_mode"
    assert disc[CONF_GOODWE_EMS_MODE_ENTITY] == "select.goodwe_ems_mode"
    assert disc[CONF_GOODWE_EMS_POWER_ENTITY] == "number.goodwe_ems_power_limit"
    assert disc[CONF_GOODWE_ECO_POWER_ENTITY] == "number.goodwe_eco_mode_power"
    assert disc[CONF_GOODWE_ECO_SOC_ENTITY] == "number.goodwe_eco_mode_soc"
    assert disc[CONF_MIN_SOC_ENTITY] == "number.goodwe_depth_of_discharge_on_grid"
    assert disc[CONF_GOODWE_CONTROL_METHOD] == GOODWE_CTRL_EMS
    assert disc[CONF_GOODWE_RATED_POWER_KW] == 10.0

    # Verify sign inversion normalizes GoodWe telemetry into GridIQ canonical signs:
    # +2500 W battery discharge -> -2.5 kW, +1200 W grid export -> -1.2 kW
    tel = adapter.read_telemetry(fake_hass, disc)
    assert tel.battery_soc_pct == 65.0
    assert tel.battery_power_kw == -2.5
    assert tel.grid_power_kw == -1.2
    assert tel.pv_power_kw == 3.2
    assert tel.home_power_kw == 4.5


@pytest.mark.asyncio
async def test_goodwe_dod_conversion_on_baseline_dispatch_manual_and_restore(fake_hass: Any) -> None:
    """GoodWe converts DoD (80% DoD == 20% Min SoC) cleanly across baseline, dispatch, manual & restore."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_INVERTER_BACKEND,
        CONF_MIN_SOC_ENTITY,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_ECO,
        INVERTER_BACKEND_GOODWE,
    )
    from custom_components.gridiq.engines.inverter_adapter import (
        async_execute_inverter_intent,
        capture_inverter_baseline,
        write_ess_min_soc,
    )

    fake_hass.states.set(
        "select.goodwe_inverter_operation_mode",
        "general",
        {"options": ["general", "backup", "eco_charge", "eco_discharge"]},
    )
    fake_hass.states.set(
        "number.goodwe_depth_of_discharge_on_grid",
        "80",
        {"min": 0, "max": 89, "step": 1, "unit_of_measurement": "%", "friendly_name": "Depth of discharge (on-grid)"},
    )

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
        CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_ECO,
        CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
        CONF_MIN_SOC_ENTITY: "number.goodwe_depth_of_discharge_on_grid",
    }
    coord = _make_coordinator(fake_hass, cfg)

    baseline, changed = capture_inverter_baseline(coord)
    assert changed is True
    assert baseline["original_min_soc_pct"] == 20.0
    assert baseline["original_work_mode"] == "general"

    fake_hass.services.calls.clear()
    ok = await write_ess_min_soc(coord, 80)
    assert ok is True
    num_calls = [c for c in fake_hass.services.calls if c[0] == "number" and c[1] == "set_value"]
    assert num_calls[-1][2]["value"] == 20.0

    fake_hass.states.set(
        "number.goodwe_depth_of_discharge_on_grid",
        "20",
        {"min": 0, "max": 89, "step": 1, "unit_of_measurement": "%", "friendly_name": "Depth of discharge (on-grid)"},
    )
    fake_hass.services.calls.clear()
    outcome = await async_execute_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.SAFE_PARK,
            target_soc_pct=baseline["original_min_soc_pct"],
            restore_work_mode=baseline["original_work_mode"],
        ),
    )
    assert outcome.applied is True
    num_calls = [c for c in fake_hass.services.calls if c[0] == "number" and c[1] == "set_value"]
    assert num_calls[-1][2]["value"] == 80.0


@pytest.mark.asyncio
async def test_goodwe_ems_mode_daylight_vs_night_and_general_clash_guard(fake_hass: Any) -> None:
    """GoodWe EMS Mode keeps op_mode='general', picks charge_pv in daylight / charge_battery at night & discharge_pv for export."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_POWER,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_EMS,
        INVERTER_BACKEND_GOODWE,
    )
    from custom_components.gridiq.engines.inverter_adapter import async_execute_inverter_intent

    fake_hass.states.set(
        "select.goodwe_inverter_operation_mode",
        "eco_charge",  # Deliberately non-general to verify clash guard resets to general!
        {"options": ["general", "backup", "eco_charge", "eco_discharge"]},
    )
    fake_hass.states.set(
        "select.goodwe_ems_mode",
        "auto",
        {"options": ["auto", "battery_standby", "charge_pv", "charge_battery", "buy_power", "discharge_pv", "sell_power", "discharge_battery"]},
    )
    fake_hass.states.set(
        "number.goodwe_ems_power_limit",
        "10000",
        {"min": 0, "max": 10000, "step": 100, "unit_of_measurement": "W"},
    )
    fake_hass.states.set(
        "number.goodwe_depth_of_discharge_on_grid",
        "80",
        {"min": 0, "max": 89, "step": 1, "unit_of_measurement": "%"},
    )
    fake_hass.states.set("sensor.goodwe_pv_power", "2400", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_EMS,
            CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
            CONF_GOODWE_EMS_MODE_ENTITY: "select.goodwe_ems_mode",
            CONF_GOODWE_EMS_POWER_ENTITY: "number.goodwe_ems_power_limit",
            CONF_MIN_SOC_ENTITY: "number.goodwe_depth_of_discharge_on_grid",
            CONF_PV_POWER: "sensor.goodwe_pv_power",
            CONF_GOODWE_RATED_POWER_KW: 10.0,
        },
    )

    # 1. Daylight Force Charge (PV 2.4 kW) -> sets op_mode=general, 4500 W, charge_pv (never curtails PV)
    fake_hass.services.calls.clear()
    res_day = await async_execute_inverter_intent(
        coord, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=4.5)
    )
    assert res_day.applied is True
    assert ("select", "select_option", {"entity_id": "select.goodwe_inverter_operation_mode", "option": "general"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.goodwe_ems_power_limit", "value": 4500.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.goodwe_ems_mode", "option": "charge_pv"}) in fake_hass.services.calls

    # 2. Night Force Charge (PV 0 W) -> prefers charge_battery for exact grid-charge tracking
    fake_hass.states.set("sensor.goodwe_pv_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("select.goodwe_inverter_operation_mode", "general", {"options": ["general", "backup", "eco_charge", "eco_discharge"]})
    fake_hass.services.calls.clear()
    res_night = await async_execute_inverter_intent(
        coord, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=5.0)
    )
    assert res_night.applied is True
    assert ("select", "select_option", {"entity_id": "select.goodwe_ems_mode", "option": "charge_battery"}) in fake_hass.services.calls

    # 3. Force Export 6.2 kW down to 25% Min SoC -> 75% DoD + 6200 W + discharge_pv (avoids discharge_battery PV throttle)
    fake_hass.services.calls.clear()
    res_exp = await async_execute_inverter_intent(
        coord, InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=6.2, target_soc_pct=25.0)
    )
    assert res_exp.applied is True
    assert ("number", "set_value", {"entity_id": "number.goodwe_depth_of_discharge_on_grid", "value": 75.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.goodwe_ems_power_limit", "value": 6200.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.goodwe_ems_mode", "option": "discharge_pv"}) in fake_hass.services.calls

    # 4. Hold Battery -> 0 W + battery_standby
    fake_hass.services.calls.clear()
    res_hold = await async_execute_inverter_intent(
        coord, InverterIntent(intent=InverterIntentType.HOLD_BATTERY)
    )
    assert res_hold.applied is True
    assert ("number", "set_value", {"entity_id": "number.goodwe_ems_power_limit", "value": 0.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.goodwe_ems_mode", "option": "battery_standby"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_goodwe_eco_mode_scales_power_pct_and_writes_soc_before_mode(fake_hass: Any) -> None:
    """Built-in GoodWe Eco Mode scales kW -> % (min 1%, avoiding 0% fallback bug) and writes eco_soc before eco_charge."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_ECO_POWER_ENTITY,
        CONF_GOODWE_ECO_SOC_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        CONF_MIN_SOC_ENTITY,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_ECO,
        INVERTER_BACKEND_GOODWE,
    )
    from custom_components.gridiq.engines.inverter_adapter import async_execute_inverter_intent

    fake_hass.states.set(
        "select.goodwe_inverter_operation_mode",
        "general",
        {"options": ["general", "backup", "eco_charge", "eco_discharge"]},
    )
    fake_hass.states.set("number.goodwe_eco_mode_power", "100", {"min": 0, "max": 100, "step": 1})
    fake_hass.states.set("number.goodwe_eco_mode_soc", "100", {"min": 0, "max": 100, "step": 1})
    fake_hass.states.set("number.goodwe_depth_of_discharge_on_grid", "80", {"min": 0, "max": 89, "step": 1})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_ECO,
            CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
            CONF_GOODWE_ECO_POWER_ENTITY: "number.goodwe_eco_mode_power",
            CONF_GOODWE_ECO_SOC_ENTITY: "number.goodwe_eco_mode_soc",
            CONF_MIN_SOC_ENTITY: "number.goodwe_depth_of_discharge_on_grid",
            CONF_GOODWE_RATED_POWER_KW: 5.0,
        },
    )

    fake_hass.services.calls.clear()
    res = await async_execute_inverter_intent(
        coord,
        InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=2.5, target_soc_pct=95.0),
    )
    assert res.applied is True
    call_eids = [c[2]["entity_id"] for c in fake_hass.services.calls]
    assert call_eids.index("number.goodwe_eco_mode_soc") < call_eids.index("select.goodwe_inverter_operation_mode")
    assert ("number", "set_value", {"entity_id": "number.goodwe_eco_mode_soc", "value": 95.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.goodwe_eco_mode_power", "value": 50.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.goodwe_inverter_operation_mode", "option": "eco_charge"}) in fake_hass.services.calls

    fake_hass.services.calls.clear()
    res_tiny = await async_execute_inverter_intent(
        coord,
        InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=0.01, target_soc_pct=90.0),
    )
    assert res_tiny.applied is True
    assert ("number", "set_value", {"entity_id": "number.goodwe_eco_mode_power", "value": 1.0}) in fake_hass.services.calls


def test_goodwe_auto_method_switches_seamlessly_between_native_and_ems(fake_hass: Any) -> None:
    """GOODWE_CTRL_AUTO selects Eco Mode when only native entities exist and EMS Mode when EMS entities exist."""
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_AUTO,
        GOODWE_CTRL_ECO,
        GOODWE_CTRL_EMS,
        INVERTER_BACKEND_GOODWE,
    )

    adapter = get_inverter_adapter(INVERTER_BACKEND_GOODWE)
    # Native built-in GoodWe only -> Eco / Operation Mode
    assert adapter._effective_control_method(
        {
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_AUTO,
            CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
        }
    ) == GOODWE_CTRL_ECO
    # Experimental mletenay GoodWe EMS present alongside native -> EMS Mode
    assert adapter._effective_control_method(
        {
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_AUTO,
            CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
            CONF_GOODWE_EMS_MODE_ENTITY: "select.goodwe_ems_mode",
            CONF_GOODWE_EMS_POWER_ENTITY: "number.goodwe_ems_power_limit",
        }
    ) == GOODWE_CTRL_EMS


def test_goodwe_config_flow_schema_and_translations() -> None:
    """GoodWe config flow exposes EMS/Eco/DoD/Rated Power fields and matching en.json labels."""
    import json as _json
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_ECO_POWER_ENTITY,
        CONF_GOODWE_ECO_SOC_ENTITY,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        INVERTER_BACKEND_GOODWE,
    )

    schema = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE})
    keys = {k.schema if hasattr(k, "schema") else k for k in schema.schema}
    for k in (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_GOODWE_ECO_POWER_ENTITY,
        CONF_GOODWE_ECO_SOC_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
    ):
        assert k in keys, f"Missing {k} in GoodWe config schema"

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    en_json = _json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    for sec in ("config", "options"):
        data_keys = en_json[sec]["step"]["inverter"]["data"]
        assert "goodwe_control_method" in data_keys
        assert "goodwe_ems_mode_entity" in data_keys
        assert "goodwe_eco_power_entity" in data_keys
        assert "goodwe_rated_power_kw" in data_keys


# =============================================================================
# 26. V0.8.0-BETA.19: SHADOW MODE (SELECTABLE + 7-DAY AUTO-ONBOARDING GUARD)
# =============================================================================


@pytest.mark.asyncio
async def test_shadow_mode_auto_enforced_under_7_days_with_zero_writes(fake_hass: Any) -> None:
    """Brand-new install (< 7 completed usage days) is auto-forced into Shadow Mode with zero hardware writes."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch
    from custom_components.gridiq.engines.load_forecaster import get_shadow_mode_status

    fake_hass.states.set("sensor.batt_soc", "75")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "500")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -20000, "max": 20000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    _install_state_applying_services(fake_hass)

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
    }
    coord = _make_coordinator(fake_hass, cfg, shadow_bypass=False)
    today = datetime.date(2026, 12, 17)
    for delta in (1, 2, 3):
        d = (today - datetime.timedelta(days=delta)).isoformat()
        coord.storage.data["daily_usage_history"][d] = [0.8] * 24

    sh = get_shadow_mode_status(coord, now=datetime.datetime(2026, 12, 17, 15, 0, 0))
    assert sh["active"] is True
    assert sh["forced"] is True
    assert sh["days_logged"] == 3
    assert sh["days_remaining"] == 4

    fake_hass.services.calls.clear()
    await async_execute_dispatch(coord)
    assert len(fake_hass.services.calls) == 0
    assert not coord.storage.get_inverter_baseline().get("active_control")
    attrs = coord.data["target_export_attrs"]
    assert attrs["shadow_mode_active"] is True
    assert attrs["shadow_mode_forced"] is True
    assert attrs["decision_reason_code"] == "shadow_mode"


@pytest.mark.asyncio
async def test_shadow_mode_unlocks_at_7_days_and_supports_manual_toggle_with_handback(fake_hass: Any) -> None:
    """Reaching 7 completed usage days unlocks live control; manually toggling Shadow Mode restores baseline once."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch
    from custom_components.gridiq.engines.load_forecaster import get_shadow_mode_status

    fake_hass.states.set("sensor.batt_soc", "75")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "500")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -20000, "max": 20000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
    }
    coord = _make_coordinator(fake_hass, cfg, shadow_bypass=False)
    today = datetime.date(2026, 12, 17)
    for delta in range(1, 8):
        d = (today - datetime.timedelta(days=delta)).isoformat()
        coord.storage.data["daily_usage_history"][d] = [0.9] * 24

    sh = get_shadow_mode_status(coord, now=datetime.datetime(2026, 12, 17, 15, 0, 0))
    assert sh["active"] is False
    assert sh["forced"] is False
    assert sh["days_logged"] == 7

    # Simulate an active baseline from earlier live operation, then user turns Shadow Mode ON manually
    _install_state_applying_services(fake_hass)
    coord.storage.data.setdefault("hardware_baselines", {})["inverter"] = {
        "active_control": True,
        "original_min_soc_pct": 25.0,
        "modified_fields": ["min_soc"],
    }
    coord.controls["shadow_mode"] = True
    fake_hass.services.calls.clear()
    await async_execute_dispatch(coord)
    # One-shot restore writes saved 25% Min SoC once, then clears active_control and stays cleared!
    assert not coord.storage.get_inverter_baseline().get("active_control")
    assert any(c[2].get("entity_id") == "number.gx_min_soc" and c[2].get("value") == 25.0 for c in fake_hass.services.calls)

    # Subsequent tick in manual Shadow Mode performs ZERO hardware writes!
    fake_hass.services.calls.clear()
    await async_execute_dispatch(coord)
    assert len(fake_hass.services.calls) == 0


@pytest.mark.asyncio
async def test_goodwe_ems_100w_flash_deadband_and_eco_mode_auto_ems_guard(fake_hass: Any) -> None:
    """GoodWe EMS skips writes within 100W deadband (Flash protection), and forced Eco Mode sets ems_mode=auto."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.const import (
        CONF_GOODWE_CONTROL_METHOD,
        CONF_GOODWE_ECO_POWER_ENTITY,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_GOODWE_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        CONF_WORK_MODE_ENTITY,
        GOODWE_CTRL_ECO,
        GOODWE_CTRL_EMS,
        INVERTER_BACKEND_GOODWE,
    )
    from custom_components.gridiq.engines.inverter_adapter import async_execute_inverter_intent

    fake_hass.states.set("select.goodwe_ems_mode", "charge_battery", {"options": ["auto", "charge_battery", "discharge_pv"]})
    fake_hass.states.set("number.goodwe_ems_power_limit", "4500", {"min": 0, "max": 10000, "step": 100, "unit_of_measurement": "W"})
    coord_ems = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_EMS,
            CONF_GOODWE_EMS_MODE_ENTITY: "select.goodwe_ems_mode",
            CONF_GOODWE_EMS_POWER_ENTITY: "number.goodwe_ems_power_limit",
            CONF_GOODWE_RATED_POWER_KW: 10.0,
        },
    )
    fake_hass.services.calls.clear()
    res_db = await async_execute_inverter_intent(
        coord_ems, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=4.55)
    )
    assert res_db.applied is True
    assert not any(c[0] == "number" and c[1] == "set_value" for c in fake_hass.services.calls)

    fake_hass.states.set("select.goodwe_ems_mode", "discharge_pv", {"options": ["auto", "charge_battery", "discharge_pv"]})
    fake_hass.states.set("select.goodwe_inverter_operation_mode", "general", {"options": ["general", "backup", "eco_charge", "eco_discharge"]})
    fake_hass.states.set("number.goodwe_eco_mode_power", "100", {"min": 0, "max": 100, "step": 1})
    coord_eco = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
            CONF_GOODWE_CONTROL_METHOD: GOODWE_CTRL_ECO,
            CONF_GOODWE_EMS_MODE_ENTITY: "select.goodwe_ems_mode",
            CONF_WORK_MODE_ENTITY: "select.goodwe_inverter_operation_mode",
            CONF_GOODWE_ECO_POWER_ENTITY: "number.goodwe_eco_mode_power",
            CONF_GOODWE_RATED_POWER_KW: 5.0,
        },
    )
    fake_hass.services.calls.clear()
    res_eco = await async_execute_inverter_intent(
        coord_eco, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.0)
    )
    assert res_eco.applied is True
    assert ("select", "select_option", {"entity_id": "select.goodwe_ems_mode", "option": "auto"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.goodwe_inverter_operation_mode", "option": "eco_charge"}) in fake_hass.services.calls


def test_shadow_mode_frontend_ws_and_switch_wiring() -> None:
    """Verify Shadow Mode switch, WS command, Live/Agenda banner & Controls toggle wiring."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    sw_txt = (cc_dir / "switch.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    assert "gridiq/set_shadow_mode" in init_txt
    assert "gridiq/set_shadow_mode" in js_en
    assert 'key="shadow_mode"' in sw_txt
    assert "_renderShadowModeBanner" in js_en
    assert "Shadow Mode (Read-Only)" in js_en
    assert "Go Live Early" in js_en


# =============================================================================
# 27. V0.8.0-BETA.20: SHADOW MODE CONFLICT SUPPRESSION, V1->V2 MIGRATION & AGNOSTIC CORE
# =============================================================================


@pytest.mark.asyncio
async def test_shadow_mode_suppresses_conflict_monitor_warnings_during_handback_and_active(
    fake_hass: Any,
) -> None:
    """Enabling Shadow Mode while exporting (-5000W -> 0W) and external changes during Shadow Mode trigger ZERO warnings."""
    from homeassistant.core import Context, Event, State
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.conflict_monitor import AdapterConflictMonitor
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch

    fake_hass.states.set("sensor.batt_soc", "80")
    fake_hass.states.set("sensor.batt_pwr", "-5000")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.grid_pwr", "-5000")
    fake_hass.states.set("sensor.home_pwr", "500")
    fake_hass.states.set("number.gx_grid_setpoint", "-5000", {"min": -20000, "max": 20000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_BATTERY_POWER: "sensor.batt_pwr",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
        CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
    }
    coord = _make_coordinator(fake_hass, cfg, shadow_bypass=True)
    monitor = AdapterConflictMonitor(coord)
    coord.conflict_monitor = monitor
    monitor.async_setup()

    # Simulate live export expectation (-5000W) and active inverter baseline
    monitor.record_expected_write(entity_id="number.gx_grid_setpoint", expected=-5000.0, adapter="inverter")
    coord.storage.data.setdefault("hardware_baselines", {})["inverter"] = {
        "active_control": True,
        "original_min_soc_pct": 20.0,
        "modified_fields": ["grid_setpoint", "min_soc"],
    }

    # Now user enables Shadow Mode -> dispatcher restores baseline (-5000W -> 0W) and clears expectations
    coord.controls["shadow_mode"] = True
    assert monitor._is_adapter_guard_suppressed("inverter") is True
    await async_execute_dispatch(coord)

    # Simulate HA state change event -5000 -> 0 arriving from the inverter after handback
    ev = Event(
        {
            "entity_id": "number.gx_grid_setpoint",
            "old_state": State("number.gx_grid_setpoint", "-5000"),
            "new_state": State("number.gx_grid_setpoint", "0"),
        },
        context=Context(user_id=None, parent_id=None, context_id="ext_device_1"),
    )
    monitor._handle_state_changed(ev)
    assert (coord.storage.data.get("adapter_events") or []) == []
    assert coord.data.get("inverter_dispatch_command", "").startswith("Shadow (")


@pytest.mark.asyncio
async def test_config_entry_v1_to_v2_migration_renames_legacy_keys_without_data_loss(
    fake_hass: Any,
) -> None:
    """async_migrate_entry upgrades v1 ConfigEntry keys & 'octopus_iog' control to v2 cleanly."""
    from homeassistant.config_entries import ConfigEntry
    from custom_components.gridiq import async_migrate_entry
    from custom_components.gridiq.config_flow import GridIQConfigFlow
    from custom_components.gridiq.const import (
        CONF_DIVERTER_POWER,
        CONF_EXPORT_RATE_SENSOR,
        CONF_IMPORT_RATE_SENSOR,
        CONF_SMART_CHARGE_SWITCH,
        CONF_SMART_SLOT_SENSOR,
        EV_CONTROL_SUPPLIER_SMART,
    )

    assert GridIQConfigFlow.VERSION == 2

    entry = ConfigEntry(
        entry_id="mig_test",
        version=1,
        data={
            "eddi_power": "sensor.myenergi_eddi_power",
            "agile_import_rates": "event.octopus_import_rates",
            "agile_export_rates": "event.octopus_export_rates",
            "intelligent_dispatching": "binary_sensor.octopus_dispatching",
            "intelligent_smart_charge_switch": "switch.octopus_smart_charge",
            "ev1_control": "octopus_iog",
            "battery_soc": "sensor.battery_soc",
        },
        options={
            "ev2_control": "octopus_iog",
            "eddi_power": "sensor.myenergi_eddi_power_opt",
        },
    )

    ok = await async_migrate_entry(fake_hass, entry)
    assert ok is True
    assert entry.version == 2

    assert entry.data[CONF_DIVERTER_POWER] == "sensor.myenergi_eddi_power"
    assert entry.data[CONF_IMPORT_RATE_SENSOR] == "event.octopus_import_rates"
    assert entry.data[CONF_EXPORT_RATE_SENSOR] == "event.octopus_export_rates"
    assert entry.data[CONF_SMART_SLOT_SENSOR] == "binary_sensor.octopus_dispatching"
    assert entry.data[CONF_SMART_CHARGE_SWITCH] == "switch.octopus_smart_charge"
    assert entry.data["ev1_control"] == EV_CONTROL_SUPPLIER_SMART
    assert entry.data["battery_soc"] == "sensor.battery_soc"
    for old_k in (
        "eddi_power",
        "agile_import_rates",
        "agile_export_rates",
        "intelligent_dispatching",
        "intelligent_smart_charge_switch",
    ):
        assert old_k not in entry.data

    assert entry.options[CONF_DIVERTER_POWER] == "sensor.myenergi_eddi_power_opt"
    assert entry.options["ev2_control"] == EV_CONTROL_SUPPLIER_SMART
    assert "eddi_power" not in entry.options


def test_core_engines_internal_nomenclature_brand_agnostic() -> None:
    """Core engines & config flow use brand-agnostic internal symbols (no vebus/modbus_export_register/eddi/iog leaks)."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    disp_txt = (cc_dir / "engines" / "dispatcher.py").read_text(encoding="utf-8")
    cm_txt = (cc_dir / "engines" / "conflict_monitor.py").read_text(encoding="utf-8")
    ev_txt = (cc_dir / "engines" / "ev_engine.py").read_text(encoding="utf-8")
    dhw_txt = (cc_dir / "engines" / "dhw_engine.py").read_text(encoding="utf-8")
    cf_txt = (cc_dir / "config_flow.py").read_text(encoding="utf-8")

    assert "_set_grid_connection_mode" in disp_txt
    assert "GRID_MODE_ON_GRID" in disp_txt
    assert "_set_vebus_grid_mode" not in disp_txt
    assert "VEBUS_ON_GRID" not in disp_txt
    assert "modbus_export_register" not in disp_txt
    assert "CONF_AGILE_" not in disp_txt
    assert "CONF_INTELLIGENT_" not in disp_txt

    assert "_norm_grid_mode" in cm_txt
    assert "_norm_vebus" not in cm_txt
    assert "_VEBUS_CANONICAL" not in cm_txt

    assert "iog_smart_charge_paused" not in ev_txt
    assert "last_iog_window_id" not in ev_txt
    assert "CONF_INTELLIGENT_" not in ev_txt

    assert "CONF_EDDI_POWER" not in dhw_txt
    assert "override_gx_entities" not in cf_txt
    assert "rediscover_victron_gx" not in cf_txt


# =============================================================================
# 28. V0.8.0-BETA.22: AUDI & SKODA EV ADAPTERS + EDF ENERGY (UK) PARTNER
# =============================================================================


def test_audi_vehicle_adapter_discovery_and_plug_states(fake_hass: Any) -> None:
    """Audi Connect adapter discovers SoC/plug/tracker, ignores plug_lock_state, and parses Audi states."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import VehiclePlugState
    from custom_components.gridiq.adapters.registry import (
        get_vehicle_adapter,
        get_vehicle_select_options,
    )
    from custom_components.gridiq.adapters.vehicles.base_vehicle import (
        CONF_VEHICLE_ADAPTER,
        CONF_VEHICLE_MAX_AMPS,
        CONF_VEHICLE_PLUGGED_ENTITY,
        CONF_VEHICLE_SOC_ENTITY,
        CONF_VEHICLE_TRACKER_ENTITY,
    )
    from custom_components.gridiq.const import VEHICLE_ADAPTER_AUDI

    assert VEHICLE_ADAPTER_AUDI in [o["value"] for o in get_vehicle_select_options()]

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    entities = [
        ("binary_sensor.audi_q4_e_tron_plug_lock_state", "on", {"device_class": "lock"}),
        ("binary_sensor.audi_q4_e_tron_plug_state", "on", {"device_class": "plug"}),
        ("sensor.audi_q4_e_tron_charging_state", "readyForCharging", {}),
        ("sensor.audi_q4_e_tron_state_of_charge", "64", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.audi_q4_e_tron_range", "285", {"unit_of_measurement": "km"}),
        ("device_tracker.audi_q4_e_tron_position", "home", {}),
    ]
    for eid, val, attrs in entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="audiconnect",
            device_id="audi_q4_dev",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    adapter = get_vehicle_adapter(VEHICLE_ADAPTER_AUDI)
    assert adapter.capabilities.supports_wake is False
    profiles = adapter.discover(fake_hass)
    assert len(profiles) == 1
    p = profiles[0]
    assert p[CONF_VEHICLE_ADAPTER] == VEHICLE_ADAPTER_AUDI
    assert p[CONF_VEHICLE_PLUGGED_ENTITY] == "binary_sensor.audi_q4_e_tron_plug_state"
    assert p[CONF_VEHICLE_SOC_ENTITY] == "sensor.audi_q4_e_tron_state_of_charge"
    assert p[CONF_VEHICLE_TRACKER_ENTITY] == "device_tracker.audi_q4_e_tron_position"
    assert p[CONF_VEHICLE_MAX_AMPS] == 32

    st_eid = "sensor.audi_q4_e_tron_charging_state"
    assert adapter.parse_plug_state(fake_hass, st_eid, "readyForCharging") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "charging") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "conservation") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "notReadyForCharging") == VehiclePlugState.UNPLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "off") == VehiclePlugState.UNPLUGGED


def test_skoda_vehicle_adapter_official_and_myskoda_discovery(fake_hass: Any) -> None:
    """Škoda adapter supports both official HA Core `skoda` and `myskoda`, excluding charger_lock & target_battery."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import VehiclePlugState
    from custom_components.gridiq.adapters.registry import (
        get_vehicle_adapter,
        get_vehicle_select_options,
    )
    from custom_components.gridiq.adapters.vehicles.base_vehicle import (
        CONF_VEHICLE_ADAPTER,
        CONF_VEHICLE_PLUGGED_ENTITY,
        CONF_VEHICLE_SOC_ENTITY,
        CONF_VEHICLE_TRACKER_ENTITY,
    )
    from custom_components.gridiq.const import VEHICLE_ADAPTER_SKODA

    assert VEHICLE_ADAPTER_SKODA in [o["value"] for o in get_vehicle_select_options()]

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    entities = [
        ("binary_sensor.skoda_enyaq_charger_lock", "on", {"device_class": "lock"}, "myskoda", "skoda_enyaq_dev"),
        ("binary_sensor.skoda_enyaq_charger_connected", "on", {"device_class": "plug"}, "myskoda", "skoda_enyaq_dev"),
        ("sensor.skoda_enyaq_battery_percentage", "72", {"device_class": "battery", "unit_of_measurement": "%"}, "myskoda", "skoda_enyaq_dev"),
        ("sensor.skoda_enyaq_target_battery_percentage", "80", {"unit_of_measurement": "%"}, "myskoda", "skoda_enyaq_dev"),
        ("device_tracker.skoda_enyaq_position", "home", {}, "myskoda", "skoda_enyaq_dev"),
        ("sensor.skoda_elroq_charging_state", "READY_FOR_CHARGING", {}, "skoda", "skoda_elroq_dev"),
        ("sensor.skoda_elroq_battery_level", "58", {"device_class": "battery", "unit_of_measurement": "%"}, "skoda", "skoda_elroq_dev"),
        ("device_tracker.skoda_elroq_device_tracker", "home", {}, "skoda", "skoda_elroq_dev"),
    ]
    for eid, val, attrs, plat, dev_id in entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform=plat,
            device_id=dev_id,
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    adapter = get_vehicle_adapter(VEHICLE_ADAPTER_SKODA)
    assert adapter.capabilities.supports_wake is False
    profiles = adapter.discover(fake_hass)
    assert len(profiles) == 2

    by_soc = {p[CONF_VEHICLE_SOC_ENTITY]: p for p in profiles}
    assert by_soc["sensor.skoda_enyaq_battery_percentage"][CONF_VEHICLE_PLUGGED_ENTITY] == "binary_sensor.skoda_enyaq_charger_connected"
    assert by_soc["sensor.skoda_elroq_battery_level"][CONF_VEHICLE_PLUGGED_ENTITY] == "sensor.skoda_elroq_charging_state"
    assert by_soc["sensor.skoda_elroq_battery_level"][CONF_VEHICLE_TRACKER_ENTITY] == "device_tracker.skoda_elroq_device_tracker"
    assert by_soc["sensor.skoda_elroq_battery_level"][CONF_VEHICLE_ADAPTER] == VEHICLE_ADAPTER_SKODA

    st_eid = "sensor.skoda_elroq_charging_state"
    assert adapter.parse_plug_state(fake_hass, st_eid, "READY_FOR_CHARGING") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "ready_for_charging") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "CONSERVING") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "CHARGING_INTERRUPTED") == VehiclePlugState.PLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "NOT_READY_FOR_CHARGING") == VehiclePlugState.UNPLUGGED
    assert adapter.parse_plug_state(fake_hass, st_eid, "NO_CABLE") == VehiclePlugState.UNPLUGGED


def test_edf_energy_uk_discovery_rates_standing_charge_smart_slots_and_power_perks(
    fake_hass: Any,
) -> None:
    """stevekirtley/HomeAssistant-EDFEnergy (`edfenergy_uk`) auto-discovers rates, standing charge, smart charging & Power Perks."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.const import (
        CONF_EXPORT_RATE_SENSOR,
        CONF_FREE_ENERGY_CALENDAR,
        CONF_IMPORT_RATE_SENSOR,
        CONF_SMART_SLOT_SENSOR,
        CONF_STANDING_CHARGE_SENSOR,
    )
    from custom_components.gridiq.engines.inverter_adapter import (
        discover_smart_charge_switch,
        discover_supplier_energy_entities,
        has_edf_energy_integration,
        has_supplier_energy_integration,
    )

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    edf_entities = [
        ("sensor.edfenergy_uk_electricity_1234_current_rate", "0.265", {"unit_of_measurement": "GBP/kWh", "rates": []}),
        ("sensor.edfenergy_uk_electricity_1234_export_current_rate", "0.130", {"unit_of_measurement": "GBP/kWh", "rates": []}),
        ("sensor.edfenergy_uk_electricity_1234_current_standing_charge", "0.58", {"unit_of_measurement": "GBP/day"}),
        ("sensor.edfenergy_uk_gas_9999_current_standing_charge", "0.31", {"unit_of_measurement": "GBP/day"}),
        ("binary_sensor.edfenergy_uk_a_aaaa1111_smart_charging_dispatching", "off", {}),
        ("switch.edfenergy_uk_a_aaaa1111_smart_charge", "on", {}),
        ("calendar.edfenergy_uk_power_perks_free_electricity", "off", {"friendly_name": "EDF Power Perks Free Electricity"}),
    ]
    for eid, val, attrs in edf_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="edfenergy_uk",
            device_id="edf_acct_1",
            unit_of_measurement=attrs.get("unit_of_measurement"),
            name=attrs.get("friendly_name"),
        )

    assert has_edf_energy_integration(fake_hass) is True
    assert has_supplier_energy_integration(fake_hass) is True

    disc = discover_supplier_energy_entities(fake_hass, preferred_supplier="EDF Energy")
    assert disc[CONF_IMPORT_RATE_SENSOR] == "sensor.edfenergy_uk_electricity_1234_current_rate"
    assert disc[CONF_EXPORT_RATE_SENSOR] == "sensor.edfenergy_uk_electricity_1234_export_current_rate"
    assert disc[CONF_STANDING_CHARGE_SENSOR] == "sensor.edfenergy_uk_electricity_1234_current_standing_charge"
    assert disc[CONF_SMART_SLOT_SENSOR] == "binary_sensor.edfenergy_uk_a_aaaa1111_smart_charging_dispatching"
    assert disc[CONF_FREE_ENERGY_CALENDAR] == "calendar.edfenergy_uk_power_perks_free_electricity"
    assert discover_smart_charge_switch(fake_hass, preferred_supplier="EDF Energy") == "switch.edfenergy_uk_a_aaaa1111_smart_charge"


def test_edf_energy_next_day_rates_merge_and_standing_charge_parsing(fake_hass: Any) -> None:
    """extract_rates_lookup merges EDF current_day_rates + next_day_rates (GBP -> p/kWh) and reads standing charge."""
    from custom_components.gridiq.const import (
        CONF_IMPORT_RATE_SENSOR,
        CONF_STANDING_CHARGE_SENSOR,
    )
    from custom_components.gridiq.engines.helpers import (
        extract_rates_lookup,
        read_standing_charge_p,
    )

    fake_hass.states.set(
        "sensor.edfenergy_uk_electricity_1234_current_rate",
        "0.265",
        {"unit_of_measurement": "GBP/kWh"},
    )
    fake_hass.states.set(
        "event.edfenergy_uk_electricity_1234_current_day_rates",
        "2026-12-18T00:00:00+00:00",
        {
            "rates": [
                {"start": "2026-12-18T23:00:00+00:00", "value_inc_vat": 0.0666},
                {"start": "2026-12-18T23:30:00+00:00", "value_inc_vat": 0.0666},
            ]
        },
    )
    fake_hass.states.set(
        "event.edfenergy_uk_electricity_1234_next_day_rates",
        "2026-12-18T16:05:00+00:00",
        {
            "rates": [
                {"start": "2026-12-19T00:00:00+00:00", "value_inc_vat": 0.0666},
                {"start": "2026-12-19T06:00:00+00:00", "value_inc_vat": 0.2700},
            ]
        },
    )
    fake_hass.states.set(
        "sensor.edfenergy_uk_electricity_1234_current_standing_charge",
        "0.58",
        {"unit_of_measurement": "GBP/day"},
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_IMPORT_RATE_SENSOR: "sensor.edfenergy_uk_electricity_1234_current_rate",
            CONF_STANDING_CHARGE_SENSOR: "sensor.edfenergy_uk_electricity_1234_current_standing_charge",
        },
    )
    rates = extract_rates_lookup(coord, CONF_IMPORT_RATE_SENSOR)
    assert rates[datetime.datetime(2026, 12, 18, 23, 0)] == 6.66
    assert rates[datetime.datetime(2026, 12, 19, 0, 0)] == 6.66
    assert rates[datetime.datetime(2026, 12, 19, 6, 0)] == 27.0
    assert read_standing_charge_p(coord) == 58.0


def test_supplier_discovery_respects_active_supplier_when_both_octopus_and_edf_present(
    fake_hass: Any,
) -> None:
    """When both octopus_energy and edfenergy_uk are installed, preferred_supplier scopes discovery cleanly."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.const import (
        CONF_IMPORT_RATE_SENSOR,
        CONF_OCTOPLUS_POINTS_ENTITY,
    )
    from custom_components.gridiq.engines.inverter_adapter import (
        discover_supplier_energy_entities,
    )

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    for eid, plat, attrs in [
        ("sensor.octopus_energy_electricity_111_current_rate", "octopus_energy", {"rates": []}),
        ("sensor.octopus_energy_octoplus_points", "octopus_energy", {}),
        ("sensor.edfenergy_uk_electricity_222_current_rate", "edfenergy_uk", {"rates": []}),
    ]:
        fake_hass.states.set(eid, "0.25", attrs)
        reg.entities[eid] = er.RegistryEntry(entity_id=eid, platform=plat)

    edf_disc = discover_supplier_energy_entities(fake_hass, preferred_supplier="EDF Energy")
    assert edf_disc[CONF_IMPORT_RATE_SENSOR] == "sensor.edfenergy_uk_electricity_222_current_rate"
    assert CONF_OCTOPLUS_POINTS_ENTITY not in edf_disc

    octo_disc = discover_supplier_energy_entities(fake_hass, preferred_supplier="Octopus Energy")
    assert octo_disc[CONF_IMPORT_RATE_SENSOR] == "sensor.octopus_energy_electricity_111_current_rate"
    assert octo_disc[CONF_OCTOPLUS_POINTS_ENTITY] == "sensor.octopus_energy_octoplus_points"


def test_audi_skoda_and_edf_config_flow_and_frontend_wiring() -> None:
    """EDF Energy options expose auto-populate toggle, EDF GoElectric supports smart slots, and card shows EDF label."""
    from custom_components.gridiq.adapters.tariffs.catalog import get_product
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import CONF_ACTIVE_TARIFF_PAIRING

    assert get_product("edf_goelectric_import").supports_smart_slots is True

    schema = _tariffs_schema(
        {CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m"},
        is_options=True,
    )
    keys = {k.schema if hasattr(k, "schema") else k for k in schema.schema}
    assert "rediscover_supplier" in keys

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "EDF Energy Account (Live)" in js_en


# =============================================================================
# 29. V0.8.0-BETA.23: HA ENERGY DASHBOARD SENSORS & VERIFIED SAVINGS LEDGER
# =============================================================================


def test_ha_energy_dashboard_battery_power_standard_polarity_and_daily_integrators(
    fake_hass: Any,
) -> None:
    """GridIQ exposes HA Energy Dashboard sensors with Standard battery polarity (+discharge/-charge) & clean integration."""
    from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        INVERTER_BACKEND_GENERIC,
    )
    from custom_components.gridiq.sensor import SENSORS, GridIQSensor

    by_key = {d.key: d for d in SENSORS}
    for energy_key in (
        "daily_grid_import",
        "daily_grid_export",
        "daily_solar_pv",
        "daily_battery_charge",
        "daily_battery_discharge",
        "daily_home_consumption",
    ):
        assert energy_key in by_key
        assert by_key[energy_key].device_class == SensorDeviceClass.ENERGY
        assert by_key[energy_key].state_class == SensorStateClass.TOTAL_INCREASING

    assert by_key["battery_power"].device_class == SensorDeviceClass.POWER
    assert by_key["solar_pv_power"].device_class == SensorDeviceClass.POWER

    fake_hass.states.set("sensor.batt_soc", "50")
    fake_hass.states.set("sensor.batt_pwr", "3000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "4200", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "1000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "2200", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
        },
    )
    batt_sensor = GridIQSensor(coord, by_key["battery_power"])
    pv_sensor = GridIQSensor(coord, by_key["solar_pv_power"])
    assert batt_sensor.native_value == -3.0
    assert pv_sensor.native_value == 4.2

    t0 = datetime.datetime(2026, 12, 18, 10, 0, 0)
    t1 = datetime.datetime(2026, 12, 18, 10, 30, 0)
    t2 = datetime.datetime(2026, 12, 18, 11, 0, 0)
    coord._integrate_battery_energy_sample(t0)
    coord._integrate_battery_energy_sample(t1)
    assert coord.data["daily_battery_charge_kwh"] == pytest.approx(1.5, abs=0.01)
    assert coord.data["daily_battery_discharge_kwh"] == 0.0

    fake_hass.states.set("sensor.batt_pwr", "-2000", {"unit_of_measurement": "W"})
    assert batt_sensor.native_value == 2.0
    coord._integrate_battery_energy_sample(t2)
    assert coord.data["daily_battery_charge_kwh"] > 1.5
    assert coord.data["daily_battery_discharge_kwh"] > 0.0

    coord._integrate_gross_home_energy_sample(t0)
    coord._integrate_gross_home_energy_sample(t1)
    assert coord.data["daily_home_consumption_kwh"] == pytest.approx(1.1, abs=0.01)


def test_hindsight_oracle_score_dual_display_and_soc_normalization() -> None:
    """Verified daily hindsight score shows both % (Grade) and £ gap to Oracle with fair SoC normalization."""
    from custom_components.gridiq.engines.savings_ledger import (
        compute_daily_hindsight_entry,
    )

    import_p = [7.0 if i < 11 else 28.0 for i in range(48)]
    export_p = [15.0] * 48
    load_48 = [0.5] * 48
    solar_48 = [0.0] * 48

    probe = compute_daily_hindsight_entry(
        date_str="2026-12-17",
        actual_spend_gbp=3.00,
        actual_rebate_gbp=0.0,
        import_kwh=24.0,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        start_soc_pct=20.0,
        end_soc_pct=20.0,
        battery_cap_kwh=20.0,
        floor_soc_pct=15.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
    )
    assert probe["no_battery_net_gbp"] > probe["oracle_net_gbp"] + 2.0
    assert probe["naive_battery_net_gbp"] > probe["oracle_net_gbp"] + 2.0

    near_opt_bill = probe["oracle_net_gbp"] + 0.25
    good = compute_daily_hindsight_entry(
        date_str="2026-12-17",
        actual_spend_gbp=near_opt_bill,
        actual_rebate_gbp=0.0,
        import_kwh=25.0,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        start_soc_pct=20.0,
        end_soc_pct=20.0,
        battery_cap_kwh=20.0,
        floor_soc_pct=15.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
    )
    assert good["score_pct"] >= 85.0
    assert good["grade"] in ("A", "A+")
    assert good["regret_gbp"] == pytest.approx(0.25, abs=0.02)
    assert "%" in good["score_display"]
    assert "from Oracle" in good["score_display"]
    assert good["gridiq_gain_vs_self_use_gbp"] > 2.0


def test_hindsight_quiet_day_and_root_cause_tags() -> None:
    """Quiet flat-rate days use absolute regret fallback, and forecast misses get accurate root-cause tags."""
    from custom_components.gridiq.engines.savings_ledger import (
        compute_daily_hindsight_entry,
    )

    import_p = [24.0] * 48
    export_p = [15.0] * 48
    load_48 = [0.2] * 48
    solar_48 = [0.5 if 16 <= i < 36 else 0.0 for i in range(48)]

    quiet = compute_daily_hindsight_entry(
        date_str="2026-06-15",
        actual_spend_gbp=0.65,
        actual_rebate_gbp=0.0,
        import_kwh=0.2,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        start_soc_pct=80.0,
        end_soc_pct=80.0,
        battery_cap_kwh=15.0,
        floor_soc_pct=20.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
    )
    assert quiet["scoring_basis"] == "quiet_day"

    miss = compute_daily_hindsight_entry(
        date_str="2026-10-10",
        actual_spend_gbp=6.50,
        actual_rebate_gbp=0.0,
        import_kwh=22.0,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=[0.5] * 48,
        solar_48=[0.1 if 20 <= i < 40 else 0.0 for i in range(48)],
        import_p=[7.0 if i < 11 else 28.0 for i in range(48)],
        export_p=[15.0] * 48,
        start_soc_pct=20.0,
        end_soc_pct=20.0,
        battery_cap_kwh=20.0,
        floor_soc_pct=15.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
        forecast_pv_kwh=12.0,
    )
    assert miss["reason_code"] == "solar_forecast_miss"
    assert "Solar Forecast Miss" in miss["reason_label"]


def test_shadow_mode_ledger_tracks_potential_without_polluting_live_average(
    fake_hass: Any,
) -> None:
    """Shadow Mode days record realistic Shadow Potential (+£X.XX) and stay isolated from live 30d score average."""
    from custom_components.gridiq.engines.savings_ledger import (
        compute_daily_hindsight_entry,
        get_savings_ledger_payload,
    )

    coord = _make_coordinator(fake_hass, {})
    sh_entry = compute_daily_hindsight_entry(
        date_str="2026-12-16",
        actual_spend_gbp=6.50,
        actual_rebate_gbp=0.0,
        import_kwh=24.0,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=[0.5] * 48,
        solar_48=[0.0] * 48,
        import_p=[7.0 if i < 11 else 28.0 for i in range(48)],
        export_p=[15.0] * 48,
        start_soc_pct=20.0,
        end_soc_pct=20.0,
        battery_cap_kwh=20.0,
        floor_soc_pct=15.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
        operating_mode="shadow",
    )
    assert sh_entry["operating_mode"] == "shadow"
    assert sh_entry["shadow_potential_gbp"] > 1.5
    assert sh_entry["reason_code"] == "shadow_mode"
    assert "Shadow" in sh_entry["score_display"]

    coord.storage.upsert_savings_ledger_entry(sh_entry)
    payload = get_savings_ledger_payload(coord)
    assert payload["shadow_days_30d"] == 1
    assert payload["live_days_30d"] == 0
    assert payload["avg_score_30d"] is None
    assert payload["shadow_potential_30d_gbp"] == sh_entry["shadow_potential_gbp"]


def test_billing_midnight_rollover_automatically_records_ledger_and_updates_sensors(
    fake_hass: Any,
) -> None:
    """Rolling daily_billing past midnight automatically persists yesterday into savings_ledger and updates sensors."""
    from custom_components.gridiq.const import CONF_BATTERY_SOC, CONF_GRID_POWER
    from custom_components.gridiq.engines.billing import (
        empty_slot_actuals,
        update_billing_in_memory,
    )

    fake_hass.states.set("sensor.batt_soc", "35")
    fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GRID_POWER: "sensor.grid_pwr",
        },
    )
    slots = empty_slot_actuals()
    slots[2]["import_kwh"] = 12.0
    slots[2]["import_gbp"] = 0.84
    slots[2]["has_data"] = True
    coord.storage.data["daily_usage_history"]["2026-12-17"] = [0.6] * 24
    coord.storage.data["daily_billing"] = {
        "date": "2026-12-17",
        "standing_charge_gbp": 0.60,
        "import_cost_gbp": 1.80,
        "rebate_gbp": 0.30,
        "import_kwh": 14.4,
        "export_kwh": 2.0,
        "start_soc_pct": 30.0,
        "end_soc_pct": 35.0,
        "live_ticks": 100,
        "shadow_ticks": 0,
        "override_ticks": 0,
        "slot_import_rates_p": [7.0 if i < 11 else 28.0 for i in range(48)],
        "slot_export_rates_p": [15.0] * 48,
        "slot_actuals": slots,
    }

    update_billing_in_memory(coord, now=datetime.datetime(2026, 12, 18, 0, 1, 0))
    ledger = coord.storage.get_savings_ledger()
    assert len(ledger) == 1
    assert ledger[0]["date"] == "2026-12-17"
    assert coord.data["yesterday_score_pct"] is not None
    assert coord.data["yesterday_score_attrs"]["date"] == "2026-12-17"
    assert coord.data["verified_30d_savings_attrs"]["live_days_30d"] == 1


def test_verified_30d_tariff_watchdog_requires_14_live_days_and_10gbp_gain(
    fake_hass: Any,
) -> None:
    """Tariff Switch Watchdog stays quiet under 14 days and alerts once >=14 live days show >=£10/mo savings."""
    from custom_components.gridiq.const import CONF_ACTIVE_TARIFF_PAIRING
    from custom_components.gridiq.engines.savings_ledger import (
        get_savings_ledger_payload,
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_ACTIVE_TARIFF_PAIRING: "octopus_iog__outgoing_fixed"},
    )
    for d in range(1, 11):
        coord.storage.upsert_savings_ledger_entry(
            {
                "date": f"2026-11-{d:02d}",
                "operating_mode": "live",
                "score_pct": 90.0,
                "grade": "A",
                "regret_gbp": 0.20,
                "savings_vs_no_battery_gbp": 3.0,
                "gridiq_gain_vs_self_use_gbp": 1.5,
                "tariff_actuals": {
                    "octopus_iog__outgoing_fixed": {"label": "Intelligent Go + Outgoing", "net_gbp": 3.50},
                    "edf_goelectric__export_12m": {"label": "EDF GoElectric + Export 12m", "net_gbp": 2.90},
                },
            }
        )
    wd_10 = get_savings_ledger_payload(coord)["tariff_watchdog"]
    assert wd_10["consider_switching"] is False

    for d in range(11, 16):
        coord.storage.upsert_savings_ledger_entry(
            {
                "date": f"2026-11-{d:02d}",
                "operating_mode": "live",
                "score_pct": 90.0,
                "grade": "A",
                "regret_gbp": 0.20,
                "savings_vs_no_battery_gbp": 3.0,
                "gridiq_gain_vs_self_use_gbp": 1.5,
                "tariff_actuals": {
                    "octopus_iog__outgoing_fixed": {"label": "Intelligent Go + Outgoing", "net_gbp": 3.50},
                    "edf_goelectric__export_12m": {"label": "EDF GoElectric + Export 12m", "net_gbp": 2.90},
                },
            }
        )
    wd_15 = get_savings_ledger_payload(coord)["tariff_watchdog"]
    assert wd_15["consider_switching"] is True
    assert wd_15["best_pairing_id"] == "edf_goelectric__export_12m"
    assert wd_15["switch_monthly_savings_gbp"] == pytest.approx(18.0, abs=0.1)


def test_savings_ledger_frontend_ws_and_energy_dashboard_docs_wiring() -> None:
    """Verify gridiq/get_savings_ledger WS, Rates tab accordion UI, and HA Energy Dashboard documentation."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    root_dir = Path(__file__).resolve().parents[1]
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    guide_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")

    assert "gridiq/get_savings_ledger" in init_txt
    assert "gridiq/get_savings_ledger" in js_en
    assert "_renderSavingsLedgerBody" in js_en
    assert "Verified Savings &amp; Daily Score Ledger" in js_en
    assert "sensor.gridiq_daily_battery_charge" in guide_txt
    assert "sensor.gridiq_battery_power" in guide_txt


# =============================================================================
# 30. V0.8.0-BETA.24: EDF POWER PERKS PANEL, SELECTIVE OPT-IN ALERTS & QUICK START
# =============================================================================


def test_edf_power_perks_calendar_surfaces_in_flexibility_panel_without_octoplus(
    fake_hass: Any,
) -> None:
    """EDF Energy with Power Perks calendar sets configured=True & edf_power_perks=True while hiding Octoplus."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_AXLE_VPP,
        CONF_FREE_ENERGY_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import get_flexibility_payload

    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks Free Electricity",
            "start_time": "2026-12-18 13:00:00",
            "end_time": "2026-12-18 14:00:00",
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_ENABLE_AXLE_VPP: False,
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
        },
    )
    assert coord.is_edf_tariff is True
    assert coord.is_octopus_tariff is False
    assert coord.flexibility_enabled is True
    assert coord.flex_notifications_configured is False

    payload = get_flexibility_payload(coord, now=datetime.datetime(2026, 12, 18, 10, 0, 0))
    assert payload["configured"] is True
    assert payload["notifications_configured"] is False
    assert payload["notifications_enabled"] is False
    assert payload["providers"]["edf_power_perks"] is True
    assert payload["providers"]["octopus_power_up"] is False
    assert payload["providers"]["octopus_power_down"] is False
    assert payload["octoplus_points"] is None
    assert len(payload["events"]) == 1
    ev = payload["events"][0]
    assert ev["provider"] == "edf"
    assert ev["session_subtype"] == "edf_power_perks"
    assert ev["label"] == "EDF Power Perks"
    assert ev["import_cap_applies"] is False


@pytest.mark.asyncio
async def test_flex_notifications_opt_in_off_by_default_and_selective_single_device(
    fake_hass: Any,
) -> None:
    """Notifications are OFF by default; when enabled for 1 phone, other tablets/phones are NEVER messaged."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_FREE_ENERGY_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_dispatch_flexibility_notifications,
        resolve_flex_notify_targets,
    )

    fake_hass.services.set_available("notify", "mobile_app_chris_iphone", True)
    fake_hass.services.set_available("notify", "mobile_app_lounge_ipad", True)
    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks Free Electricity",
            "start_time": "2026-12-18 14:00:00",
            "end_time": "2026-12-18 15:00:00",
        },
    )

    coord_off = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
        },
    )
    assert resolve_flex_notify_targets(coord_off) == []
    assert await async_dispatch_flexibility_notifications(
        coord_off, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 0
    assert fake_hass.services.calls == []

    coord_empty = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: [],
        },
    )
    assert resolve_flex_notify_targets(coord_empty) == []
    assert await async_dispatch_flexibility_notifications(
        coord_empty, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 0

    coord_one = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_chris_iphone"],
        },
    )
    assert await async_dispatch_flexibility_notifications(
        coord_one, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 1
    assert [c[1] for c in fake_hass.services.calls if c[0] == "notify"] == ["mobile_app_chris_iphone"]


@pytest.mark.asyncio
async def test_flex_notifications_companion_app_heads_up_tag_replace_and_dedup(
    fake_hass: Any,
) -> None:
    """Selected Companion App sends heads-up, deduplicates, and replaces tag cleanly at T-30m reminder."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_FREE_ENERGY_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_dispatch_flexibility_notifications,
    )

    fake_hass.services.set_available("notify", "mobile_app_chris_iphone", True)
    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks Free Electricity",
            "start_time": "2026-12-18 14:00:00",
            "end_time": "2026-12-18 15:00:00",
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_chris_iphone"],
        },
    )

    sent1 = await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    )
    assert sent1 == 1
    notify_calls = [c for c in fake_hass.services.calls if c[0] == "notify" and c[1] == "mobile_app_chris_iphone"]
    assert len(notify_calls) == 1
    d1 = notify_calls[0][2]
    assert "EDF Power Perks" in d1["title"]
    assert "dishwasher" in d1["message"].lower()
    assert d1["data"]["group"] == "gridiq-flex-events"
    tag1 = d1["data"]["tag"]

    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 11, 0, 0)
    ) == 0

    sent3 = await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 13, 35, 0)
    )
    assert sent3 == 1
    notify_calls = [c for c in fake_hass.services.calls if c[0] == "notify" and c[1] == "mobile_app_chris_iphone"]
    assert len(notify_calls) == 2
    d2 = notify_calls[1][2]
    assert "25 min" in d2["title"]
    assert d2["data"]["tag"] == tag1

    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 13, 45, 0)
    ) == 0


@pytest.mark.asyncio
async def test_flex_notifications_respect_overnight_quiet_hours_for_distant_heads_up(
    fake_hass: Any,
) -> None:
    """Distant heads-up is held during 22:30-07:00 quiet hours and delivered at 07:05."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_FREE_ENERGY_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_dispatch_flexibility_notifications,
    )

    fake_hass.services.set_available("notify", "mobile_app_pixel", True)
    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks",
            "start_time": "2026-12-19 14:00:00",
            "end_time": "2026-12-19 15:00:00",
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_pixel"],
        },
    )

    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 23, 30, 0)
    ) == 0
    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 19, 7, 5, 0)
    ) == 1


@pytest.mark.asyncio
async def test_flex_notifications_zero_app_persistent_panel_and_ha_notify_entity(
    fake_hass: Any,
) -> None:
    """Supports HA Notifications Panel (zero-app) and HA 2026.5+ notify.* entities via notify.send_message."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_FREE_ENERGY_CALENDAR,
        FLEX_NOTIFY_PERSISTENT,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_dispatch_flexibility_notifications,
    )

    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks",
            "start_time": "2026-12-18 14:00:00",
            "end_time": "2026-12-18 15:00:00",
        },
    )
    coord_panel = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: [FLEX_NOTIFY_PERSISTENT],
        },
    )
    assert await async_dispatch_flexibility_notifications(
        coord_panel, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 1
    pn_calls = [c for c in fake_hass.services.calls if c[0] == "persistent_notification" and c[1] == "create"]
    assert len(pn_calls) == 1
    assert "EDF Power Perks" in pn_calls[0][2]["title"]

    fake_hass.services.calls.clear()
    coord_ent = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["entity:notify.household"],
        },
    )
    assert await async_dispatch_flexibility_notifications(
        coord_ent, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 1
    sm_calls = [c for c in fake_hass.services.calls if c[0] == "notify" and c[1] == "send_message"]
    assert len(sm_calls) == 1
    assert sm_calls[0][2]["entity_id"] == "notify.household"


@pytest.mark.asyncio
async def test_flex_notifications_mute_switch_and_test_alert_helper(fake_hass: Any) -> None:
    """Turning flex_event_notifications OFF mutes scheduled alerts; Test Alert helper verifies delivery."""
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_FREE_ENERGY_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_dispatch_flexibility_notifications,
        async_send_test_flex_notification,
    )

    fake_hass.services.set_available("notify", "mobile_app_test_phone", True)
    fake_hass.states.set(
        "calendar.edfenergy_uk_power_perks_free_electricity",
        "off",
        {
            "message": "EDF Power Perks",
            "start_time": "2026-12-18 14:00:00",
            "end_time": "2026-12-18 15:00:00",
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_FREE_ENERGY_CALENDAR: "calendar.edfenergy_uk_power_perks_free_electricity",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_test_phone"],
        },
    )
    coord.controls["flex_event_notifications"] = False
    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 18, 10, 0, 0)
    ) == 0

    res = await async_send_test_flex_notification(coord)
    assert res["ok"] is True
    assert res["delivered"] == 1
    assert res["targets"] == ["notify.mobile_app_test_phone"]


def test_config_flow_flex_notifications_conditional_reveal_and_quick_start_doc(
    fake_hass: Any,
) -> None:
    """Config flow hides target picker when enable_flex_notifications is False and reveals it when True."""
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_LEAD_MIN,
        CONF_FLEX_NOTIFY_TARGETS,
    )

    fake_hass.services.set_available("notify", "mobile_app_chris_iphone", True)

    s_off = _tariffs_schema(
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_ENABLE_FLEX_NOTIFICATIONS: False,
        },
        is_options=True,
        hass=fake_hass,
    )
    keys_off = {k.schema if hasattr(k, "schema") else k for k in s_off.schema}
    assert CONF_ENABLE_FLEX_NOTIFICATIONS in keys_off
    assert CONF_FLEX_NOTIFY_TARGETS not in keys_off
    assert CONF_FLEX_NOTIFY_LEAD_MIN not in keys_off

    s_on = _tariffs_schema(
        {
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
        },
        is_options=True,
        hass=fake_hass,
    )
    keys_on = {k.schema if hasattr(k, "schema") else k for k in s_on.schema}
    assert CONF_FLEX_NOTIFY_TARGETS in keys_on
    assert CONF_FLEX_NOTIFY_LEAD_MIN in keys_on

    root_dir = Path(__file__).resolve().parents[1]
    assert (root_dir / "docs" / "QUICK_START.md").exists()
    qs_txt = (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")
    assert "Shadow Mode" in qs_txt
    assert "type: custom:gridiq-card" in qs_txt


def test_edf_power_perks_and_event_alerts_frontend_ws_and_docs_wiring() -> None:
    """Verify EDF Power Perks UI chip, Test Alert WS/button, switch registration & README/USER_GUIDE docs."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    root_dir = Path(__file__).resolve().parents[1]
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    sw_txt = (cc_dir / "switch.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    readme_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    guide_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")

    assert "gridiq/test_flex_notification" in init_txt
    assert "flex_event_notifications" in sw_txt
    assert "requires_flex_notifications" in sw_txt
    assert "EDF Power Perks" in js_en
    assert "data-flex-test-notify" in js_en
    assert "gridiq/test_flex_notification" in js_en
    assert "docs/QUICK_START.md" in readme_txt
    assert "QUICK_START.md" in guide_txt
    assert "EDF Power Perks" in readme_txt
    assert "EDF Energy Power Perks" in guide_txt


# =============================================================================
# 31. V0.8.0-BETA.25: ZERO-TOUCH OHME EV CHARGER & SIGENERGY SIGENSTOR ADAPTERS
# =============================================================================


def test_ohme_charger_adapter_discovery_and_status_parsing(fake_hass: Any) -> None:
    """Ohme adapter auto-discovers Core HA `ohme` entities, sets single-phase & parses all Core statuses."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import ChargerState
    from custom_components.gridiq.adapters.registry import (
        get_charger_adapter,
        get_charger_select_options,
    )
    from custom_components.gridiq.const import (
        CONF_EV_MODE_ENTITY,
        CONF_EV_PHASE_MODE,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_OHME,
        PHASE_SINGLE,
    )

    assert EV_BACKEND_OHME in [o["value"] for o in get_charger_select_options()]

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    ohme_entities = [
        ("sensor.ohme_home_pro_power", "7.2", {"device_class": "power", "unit_of_measurement": "kW"}),
        ("sensor.ohme_home_pro_status", "Charging", {}),
        ("select.ohme_home_pro_charge_mode", "Max charge", {"options": ["Smart charge", "Max charge", "Paused"]}),
        ("select.ohme_home_pro_vehicle", "Skoda Enyaq", {"options": ["Skoda Enyaq"]}),
        ("switch.ohme_home_pro_lock_buttons", "off", {}),
    ]
    for eid, val, attrs in ohme_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="ohme",
            device_id="ohme_pro_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    adapter = get_charger_adapter(EV_BACKEND_OHME)
    assert adapter.capabilities.supports_current_modulation is False
    assert adapter.capabilities.supports_three_phase is False
    assert adapter.is_available(fake_hass) is True

    disc = adapter.discover(fake_hass)
    assert disc[CONF_EV_POWER] == "sensor.ohme_home_pro_power"
    assert disc[CONF_EV_STATUS_ENTITY] == "sensor.ohme_home_pro_status"
    assert disc[CONF_EV_MODE_ENTITY] == "select.ohme_home_pro_charge_mode"
    assert disc[CONF_EV_PHASE_MODE] == PHASE_SINGLE

    assert adapter._parse_status(fake_hass, disc, "Unplugged", 0.0)[0:1] + adapter._parse_status(fake_hass, disc, "Unplugged", 0.0)[2:] == (ChargerState.DISCONNECTED, False, False)
    assert adapter._parse_status(fake_hass, disc, "Pending approval", 0.0)[0:1] + adapter._parse_status(fake_hass, disc, "Pending approval", 0.0)[2:] == (ChargerState.CONNECTED_IDLE, True, False)
    assert adapter._parse_status(fake_hass, disc, "Plugged in", 0.0)[0:1] + adapter._parse_status(fake_hass, disc, "Plugged in", 0.0)[2:] == (ChargerState.CONNECTED_IDLE, True, False)
    assert adapter._parse_status(fake_hass, disc, "Charging", 7.2)[0:1] + adapter._parse_status(fake_hass, disc, "Charging", 7.2)[2:] == (ChargerState.CHARGING, True, True)
    assert adapter._parse_status(fake_hass, disc, "Finished charging", 0.0)[0:1] + adapter._parse_status(fake_hass, disc, "Finished charging", 0.0)[2:] == (ChargerState.CHARGED, True, False)
    tel = adapter.read_telemetry(fake_hass, disc)
    assert tel.connected is True and tel.charging is True and tel.power_kw == pytest.approx(7.2, abs=0.01)


@pytest.mark.asyncio
async def test_ohme_charger_start_stop_and_unplugged_unavailable_guard(fake_hass: Any) -> None:
    """Ohme START selects Max charge, STOP selects Paused, and unavailable select (unplugged) fails cleanly."""
    from custom_components.gridiq.adapters.base import ChargerIntent, ChargerIntentType
    from custom_components.gridiq.adapters.registry import get_charger_adapter
    from custom_components.gridiq.const import CONF_EV_MODE_ENTITY, EV_BACKEND_OHME

    adapter = get_charger_adapter(EV_BACKEND_OHME)
    cfg = {CONF_EV_MODE_ENTITY: "select.ohme_home_pro_charge_mode"}

    fake_hass.states.set("select.ohme_home_pro_charge_mode", "unavailable", {"options": ["Smart charge", "Max charge", "Paused"]})
    out_unp = await adapter.async_execute_intent(fake_hass, cfg, ChargerIntent(intent=ChargerIntentType.START, target_amps=32))
    assert out_unp.applied is False
    assert out_unp.reason_code == "ohme_unplugged_unavailable"
    assert fake_hass.services.calls == []

    fake_hass.states.set("select.ohme_home_pro_charge_mode", "Paused", {"options": ["Smart charge", "Max charge", "Paused"]})
    out_start = await adapter.async_execute_intent(fake_hass, cfg, ChargerIntent(intent=ChargerIntentType.START, target_amps=32))
    assert out_start.applied is True
    assert fake_hass.services.calls[-1] == ("select", "select_option", {"entity_id": "select.ohme_home_pro_charge_mode", "option": "Max charge"})

    fake_hass.states.set("select.ohme_home_pro_charge_mode", "Max charge", {"options": ["Smart charge", "Max charge", "Paused"]})
    out_stop = await adapter.async_execute_intent(fake_hass, cfg, ChargerIntent(intent=ChargerIntentType.STOP))
    assert out_stop.applied is True
    assert fake_hass.services.calls[-1] == ("select", "select_option", {"entity_id": "select.ohme_home_pro_charge_mode", "option": "Paused"})

    out_cur = await adapter.async_execute_intent(fake_hass, cfg, ChargerIntent(intent=ChargerIntentType.SET_CURRENT, target_amps=16))
    assert out_cur.applied is True
    assert out_cur.reason_code == "ohme_fixed_rate"


def test_sigenergy_adapter_zero_touch_discovery_and_polarity(fake_hass: Any) -> None:
    """Sigenergy adapter discovers plant telemetry, daily energy & Remote EMS controls with native sign polarity."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import (
        get_inverter_adapter,
        get_inverter_select_options,
    )
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_GRID_EXPORT_DAILY,
        CONF_GRID_IMPORT_DAILY,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_INVERT_GRID_POWER,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_DAILY,
        CONF_PV_POWER,
        CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
        CONF_SIGEN_EMS_MODE_ENTITY,
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        INVERTER_BACKEND_SIGENERGY,
    )

    assert INVERTER_BACKEND_SIGENERGY in [o["value"] for o in get_inverter_select_options()]

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    sigen_entities = [
        ("sensor.sigen_plant_battery_state_of_charge", "65", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.sigen_plant_battery_power", "2.5", {"device_class": "power", "unit_of_measurement": "kW"}),
        ("sensor.sigen_plant_pv_power", "4.1", {"device_class": "power", "unit_of_measurement": "kW"}),
        ("sensor.sigen_plant_daily_pv_energy", "12.4", {"device_class": "energy", "unit_of_measurement": "kWh"}),
        ("sensor.sigen_plant_grid_sensor_active_power", "-0.6", {"device_class": "power", "unit_of_measurement": "kW"}),
        ("sensor.sigen_plant_consumed_power", "1.0", {"device_class": "power", "unit_of_measurement": "kW"}),
        ("sensor.sigen_plant_daily_grid_import_energy", "5.2", {"device_class": "energy", "unit_of_measurement": "kWh"}),
        ("sensor.sigen_plant_daily_grid_export_energy", "3.1", {"device_class": "energy", "unit_of_measurement": "kWh"}),
        ("switch.sigen_plant_remote_ems_enable", "off", {}),
        ("select.sigen_plant_remote_ems_control_mode", "Maximum Self Consumption", {"options": [
            "Maximum Self Consumption",
            "Command Charging (Grid First)",
            "Command Charging (PV First)",
            "Command Discharging (PV First)",
            "Command Discharging (ESS First)",
        ]}),
        ("number.sigen_plant_ess_max_charging_limit", "5.0", {"unit_of_measurement": "kW", "min": 0, "max": 10}),
        ("number.sigen_plant_ess_max_discharging_limit", "5.0", {"unit_of_measurement": "kW", "min": 0, "max": 10}),
        ("number.sigen_plant_ess_discharge_cut_off_state_of_charge", "10", {"unit_of_measurement": "%", "min": 0, "max": 100}),
        ("number.sigen_plant_ess_charge_cut_off_state_of_charge", "100", {"unit_of_measurement": "%", "min": 0, "max": 100}),
    ]
    for eid, val, attrs in sigen_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="sigen",
            device_id="sigen_plant_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    adapter = get_inverter_adapter(INVERTER_BACKEND_SIGENERGY)
    assert adapter.is_available(fake_hass) is True
    disc = adapter.discover(fake_hass)
    assert disc[CONF_BATTERY_SOC] == "sensor.sigen_plant_battery_state_of_charge"
    assert disc[CONF_BATTERY_POWER] == "sensor.sigen_plant_battery_power"
    assert disc[CONF_INVERT_BATTERY_POWER] is False
    assert disc[CONF_PV_POWER] == "sensor.sigen_plant_pv_power"
    assert disc[CONF_PV_DAILY] == "sensor.sigen_plant_daily_pv_energy"
    assert disc[CONF_GRID_POWER] == "sensor.sigen_plant_grid_sensor_active_power"
    assert disc[CONF_INVERT_GRID_POWER] is False
    assert disc[CONF_HOME_POWER] == "sensor.sigen_plant_consumed_power"
    assert disc[CONF_GRID_IMPORT_DAILY] == "sensor.sigen_plant_daily_grid_import_energy"
    assert disc[CONF_GRID_EXPORT_DAILY] == "sensor.sigen_plant_daily_grid_export_energy"
    assert disc[CONF_SIGEN_REMOTE_EMS_SWITCH] == "switch.sigen_plant_remote_ems_enable"
    assert disc[CONF_SIGEN_EMS_MODE_ENTITY] == "select.sigen_plant_remote_ems_control_mode"
    assert disc[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.sigen_plant_ess_max_charging_limit"
    assert disc[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.sigen_plant_ess_max_discharging_limit"
    assert disc[CONF_MIN_SOC_ENTITY] == "number.sigen_plant_ess_discharge_cut_off_state_of_charge"
    assert disc[CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY] == "number.sigen_plant_ess_charge_cut_off_state_of_charge"


@pytest.mark.asyncio
async def test_sigenergy_hold_battery_never_writes_100pct_cutoff_and_zeroes_discharge_limit(
    fake_hass: Any,
) -> None:
    """HOLD_BATTERY freezes discharge via max_discharging_limit=0.0 and NEVER sets discharge_cut_off=100%."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_MIN_SOC_ENTITY,
        CONF_SIGEN_EMS_MODE_ENTITY,
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        INVERTER_BACKEND_SIGENERGY,
    )

    fake_hass.states.set("sensor.sigen_plant_battery_state_of_charge", "60")
    fake_hass.states.set("switch.sigen_plant_remote_ems_enable", "on")
    fake_hass.states.set("select.sigen_plant_remote_ems_control_mode", "Command Charging (Grid First)", {
        "options": ["Maximum Self Consumption", "Command Charging (Grid First)", "Command Discharging (ESS First)"]
    })
    fake_hass.states.set("number.sigen_plant_ess_max_discharging_limit", "5.0", {"unit_of_measurement": "kW", "min": 0, "max": 10})
    fake_hass.states.set("number.sigen_plant_ess_discharge_cut_off_state_of_charge", "15", {"unit_of_measurement": "%", "min": 0, "max": 100})

    cfg = {
        CONF_BATTERY_SOC: "sensor.sigen_plant_battery_state_of_charge",
        CONF_SIGEN_REMOTE_EMS_SWITCH: "switch.sigen_plant_remote_ems_enable",
        CONF_SIGEN_EMS_MODE_ENTITY: "select.sigen_plant_remote_ems_control_mode",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.sigen_plant_ess_max_discharging_limit",
        CONF_MIN_SOC_ENTITY: "number.sigen_plant_ess_discharge_cut_off_state_of_charge",
    }
    adapter = get_inverter_adapter(INVERTER_BACKEND_SIGENERGY)
    out = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.HOLD_BATTERY, target_soc_pct=100.0),
    )
    assert out.applied is True
    assert out.reason_code == "sigen_hold"
    assert ("select", "select_option", {"entity_id": "select.sigen_plant_remote_ems_control_mode", "option": "Maximum Self Consumption"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.sigen_plant_ess_max_discharging_limit", "value": 0.0}) in fake_hass.services.calls

    soc_writes = [
        c[2]["value"]
        for c in fake_hass.services.calls
        if c[0] == "number" and c[2].get("entity_id") == "number.sigen_plant_ess_discharge_cut_off_state_of_charge"
    ]
    assert soc_writes and all(v <= 58.0 for v in soc_writes)


@pytest.mark.asyncio
async def test_sigenergy_daylight_vs_night_modes_and_remote_ems_handshake(fake_hass: Any) -> None:
    """Sigenergy enables Remote EMS first, picks PV-First in daylight & Grid/ESS-First at night."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_PV_POWER,
        CONF_SIGEN_EMS_MODE_ENTITY,
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        INVERTER_BACKEND_SIGENERGY,
    )

    opts = [
        "Maximum Self Consumption",
        "Command Charging (Grid First)",
        "Command Charging (PV First)",
        "Command Discharging (PV First)",
        "Command Discharging (ESS First)",
    ]
    fake_hass.states.set("switch.sigen_plant_remote_ems_enable", "off")
    fake_hass.states.set("select.sigen_plant_remote_ems_control_mode", "Maximum Self Consumption", {"options": opts})
    fake_hass.states.set("number.sigen_plant_ess_max_charging_limit", "2.0", {"unit_of_measurement": "kW", "min": 0, "max": 10})
    fake_hass.states.set("number.sigen_plant_ess_max_discharging_limit", "2.0", {"unit_of_measurement": "kW", "min": 0, "max": 10})
    fake_hass.states.set("sensor.sigen_plant_pv_power", "0.0", {"unit_of_measurement": "kW"})

    cfg = {
        CONF_PV_POWER: "sensor.sigen_plant_pv_power",
        CONF_SIGEN_REMOTE_EMS_SWITCH: "switch.sigen_plant_remote_ems_enable",
        CONF_SIGEN_EMS_MODE_ENTITY: "select.sigen_plant_remote_ems_control_mode",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.sigen_plant_ess_max_charging_limit",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.sigen_plant_ess_max_discharging_limit",
    }
    adapter = get_inverter_adapter(INVERTER_BACKEND_SIGENERGY)

    out_night = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=4.5)
    )
    assert out_night.applied is True
    assert fake_hass.services.calls[0] == ("switch", "turn_on", {"entity_id": "switch.sigen_plant_remote_ems_enable"})
    assert ("select", "select_option", {"entity_id": "select.sigen_plant_remote_ems_control_mode", "option": "Command Charging (Grid First)"}) in fake_hass.services.calls

    fake_hass.states.set("switch.sigen_plant_remote_ems_enable", "on")
    fake_hass.states.set("sensor.sigen_plant_pv_power", "3.2", {"unit_of_measurement": "kW"})
    fake_hass.services.calls.clear()
    out_day_exp = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=5.0)
    )
    assert out_day_exp.applied is True
    assert ("select", "select_option", {"entity_id": "select.sigen_plant_remote_ems_control_mode", "option": "Command Discharging (PV First)"}) in fake_hass.services.calls


def test_sigenergy_unset_sentinel_filter_and_readonly_shadow_graceful_fallback(
    fake_hass: Any,
) -> None:
    """0xFFFFFFFF sentinel (4294967.295 kW) is sanitized to None; Read-Only SigenStor stays safely advisory."""
    from custom_components.gridiq.adapters.inverters.sigenergy import sanitize_sigen_limit_kw
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import INVERTER_BACKEND_SIGENERGY

    assert sanitize_sigen_limit_kw(4294967.295) is None
    assert sanitize_sigen_limit_kw(-1.0) is None
    assert sanitize_sigen_limit_kw(5.0) == 5.0

    adapter = get_inverter_adapter(INVERTER_BACKEND_SIGENERGY)
    caps_ro = adapter.effective_capabilities({})
    assert caps_ro.supports_direct_export_kw is False
    assert caps_ro.supports_direct_charge_kw is False
    assert caps_ro.supports_hold_mode is False


def test_sigenergy_and_ohme_config_flow_schema_and_docs_wiring() -> None:
    """Config flow renders Sigenergy Remote EMS fields, hides manual CSV states for Ohme, and docs list both."""
    from custom_components.gridiq.config_flow import _ev_schema, _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGER_CONNECTED_STATES,
        CONF_INVERTER_BACKEND,
        CONF_SIGEN_EMS_MODE_ENTITY,
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        EV_BACKEND_OHME,
        INVERTER_BACKEND_SIGENERGY,
    )

    inv_s = _unified_inverter_schema(
        {CONF_INVERTER_BACKEND: INVERTER_BACKEND_SIGENERGY}, is_options=True
    )
    inv_keys = {k.schema if hasattr(k, "schema") else k for k in inv_s.schema}
    assert CONF_SIGEN_REMOTE_EMS_SWITCH in inv_keys
    assert CONF_SIGEN_EMS_MODE_ENTITY in inv_keys

    ev_s = _ev_schema({CONF_EV_CHARGER_BACKEND: EV_BACKEND_OHME}, is_options=True)
    ev_keys = {k.schema if hasattr(k, "schema") else k for k in ev_s.schema}
    assert CONF_EV_CHARGER_CONNECTED_STATES not in ev_keys

    root_dir = Path(__file__).resolve().parents[1]
    assert "Sigenergy SigenStor" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "Ohme" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "Sigenergy SigenStor" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")
    assert "Ohme" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_sigenergy_self_use_restores_zeroed_discharge_limit_after_hold(
    fake_hass: Any,
) -> None:
    """Returning from HOLD_BATTERY to SELF_USE restores ess_max_discharging_limit from 0 kW back to rated max."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_SIGEN_EMS_MODE_ENTITY,
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        INVERTER_BACKEND_SIGENERGY,
    )

    fake_hass.states.set("switch.sigen_plant_remote_ems_enable", "on")
    fake_hass.states.set("select.sigen_plant_remote_ems_control_mode", "Maximum Self Consumption", {"options": ["Maximum Self Consumption"]})
    fake_hass.states.set("number.sigen_plant_ess_max_discharging_limit", "0.0", {"unit_of_measurement": "kW", "min": 0, "max": 8.0})

    cfg = {
        CONF_SIGEN_REMOTE_EMS_SWITCH: "switch.sigen_plant_remote_ems_enable",
        CONF_SIGEN_EMS_MODE_ENTITY: "select.sigen_plant_remote_ems_control_mode",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.sigen_plant_ess_max_discharging_limit",
    }
    adapter = get_inverter_adapter(INVERTER_BACKEND_SIGENERGY)
    out = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SELF_USE)
    )
    assert out.applied is True
    assert ("number", "set_value", {"entity_id": "number.sigen_plant_ess_max_discharging_limit", "value": 8.0}) in fake_hass.services.calls


# =============================================================================
# 32. V0.8.0-BETA.26: 2-MIN HARDWARE COMMISSIONING SCORECARD & CHARGE-ONLY MODE
# =============================================================================


@pytest.mark.asyncio
async def test_charge_only_mode_blocks_forced_export_in_dispatcher_and_overnight_planner(
    fake_hass: Any,
) -> None:
    """Charge-Only Mode downgrades FORCE_EXPORT -> SELF_USE and disables export arbitrage in overnight planner."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.dispatcher import _dispatch_inverter_intent

    fake_hass.states.set("sensor.batt_soc", "80")
    fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_grid_setpoint",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY
    assert coord.is_charge_only_mode is True

    outcome = await _dispatch_inverter_intent(
        coord,
        InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=5.0,
            target_soc_pct=20.0,
            reason="Peak export attempt",
        ),
        signed_export_kw=5.0,
        min_soc_pct=20.0,
    )
    assert outcome.applied is True
    sp_writes = [
        c[2]["value"]
        for c in fake_hass.services.calls
        if c[0] == "number" and c[2].get("entity_id") == "number.gx_grid_setpoint"
    ]
    assert all(v >= 0.0 for v in sp_writes)


def test_commissioning_dynamic_plans_adapt_to_inverter_and_charger_capabilities(
    fake_hass: Any,
) -> None:
    """Victron GX with off-grid enabled includes Opt-In Islanding; Sigenergy/GoodWe omits it; Ohme omits Current Mod."""
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_ENABLE_OFF_GRID_IDLE,
        CONF_EV_CHARGER_BACKEND,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        CONF_INVERTER_BACKEND,
        CONF_SIGEN_EMS_MODE_ENTITY,
        EV_BACKEND_OHME,
        EV_BACKEND_VICTRON_GX,
        INVERTER_BACKEND_SIGENERGY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import (
        build_ev_charger_test_plan,
        build_inverter_test_plan,
    )

    c_vx = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_ENABLE_OFF_GRID_IDLE: True,
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_soc",
            CONF_GX_VEBUS_MODE_ENTITY: "select.gx_mode",
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
        },
    )
    vx_ids = [s["id"] for s in build_inverter_test_plan(c_vx)]
    assert "off_grid_island" in vx_ids
    assert "ev_modulate" in [s["id"] for s in build_ev_charger_test_plan(c_vx)]

    c_sg = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SIGENERGY,
            CONF_SIGEN_EMS_MODE_ENTITY: "select.sigen_mode",
            CONF_CHARGE_POWER_LIMIT_ENTITY: "number.sigen_chg",
            CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.sigen_dis",
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_OHME,
        },
    )
    sg_ids = [s["id"] for s in build_inverter_test_plan(c_sg)]
    assert "off_grid_island" not in sg_ids
    assert "force_charge" in sg_ids
    assert "ev_modulate" not in [s["id"] for s in build_ev_charger_test_plan(c_sg)]


@pytest.mark.asyncio
async def test_commissioning_inverter_full_pass_produces_measured_evidence_scorecard(
    fake_hass: Any,
) -> None:
    """Inverter self-test executes pulses, verifies real wattage deltas, restores baseline & persists ticked scorecard."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import (
        async_start_commissioning,
        get_commissioning_state,
    )

    fake_hass.states.set("sensor.batt_soc", "55")
    fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    # Stateful physical Victron GX simulator (tracks both setpoint AND min_soc together)
    sim_state = {"sp": 0.0, "min_soc": 20.0}

    def _recalc_vx() -> None:
        if sim_state["sp"] >= 1000.0:
            fake_hass.states.set("sensor.batt_pwr", "1400", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "1900", {"unit_of_measurement": "W"})
        elif sim_state["min_soc"] >= 55.0:
            fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})
        else:
            fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "number" and data.get("entity_id") == "number.gx_sp":
            sim_state["sp"] = float(data["value"])
            fake_hass.states.set("number.gx_sp", str(sim_state["sp"]), {"min": -15000, "max": 15000})
            _recalc_vx()
        elif domain == "number" and data.get("entity_id") == "number.gx_min_soc":
            sim_state["min_soc"] = float(data["value"])
            fake_hass.states.set("number.gx_min_soc", str(sim_state["min_soc"]), {"min": 10, "max": 100})
            _recalc_vx()

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY

    res = await async_start_commissioning(
        coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0
    )
    assert res["ok"] is True
    assert coord.commissioning_active is False

    state = get_commissioning_state(coord)
    card = state["scorecards"]["inverter"]
    assert card is not None
    assert card["overall"] == "verified"
    assert "Charge-Only Verified" in card["badge"]
    by_id = {s["id"]: s for s in card["steps"]}
    assert by_id["force_charge"]["status"] == "passed"
    assert "1.5 kW" in by_id["force_charge"]["evidence"]
    assert by_id["hold_battery"]["status"] == "passed"
    assert by_id["force_export"]["status"] == "skipped"
    assert "Charge-Only" in by_id["force_export"]["evidence"]


@pytest.mark.asyncio
async def test_commissioning_fail_fast_detects_inverted_battery_sign_and_allows_override_or_stop(
    fake_hass: Any,
) -> None:
    """When Force Charge sees battery power go negative, test halts immediately, restores baseline & diagnoses polarity."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import (
        async_commissioning_action,
        async_start_commissioning,
    )

    fake_hass.states.set("sensor.batt_soc", "55")
    fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "number" and data.get("entity_id") == "number.gx_sp":
            val = float(data["value"])
            if val >= 1000.0:
                fake_hass.states.set("sensor.batt_pwr", "-1400", {"unit_of_measurement": "W"})
            else:
                fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False

    res = await async_start_commissioning(
        coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0
    )
    sess = res["commissioning"]["session"]
    assert sess["state"] == "halted_on_fail"
    fc = next(s for s in sess["steps"] if s["id"] == "force_charge")
    assert fc["status"] == "failed"
    assert "Invert Battery Power Sign" in fc["diagnosis"]
    fe = next(s for s in sess["steps"] if s["id"] == "force_export")
    assert fe["status"] == "pending"

    stop_res = await async_commissioning_action(coord, action="stop_and_restore")
    assert stop_res["ok"] is True
    assert coord.commissioning_active is False
    assert stop_res["commissioning"]["scorecards"]["inverter"]["overall"] == "failed"


@pytest.mark.asyncio
async def test_commissioning_shadow_mode_unlock_guard_and_go_live_charge_only_bridge(
    fake_hass: Any,
) -> None:
    """In Shadow Mode, active inverter test requires explicit shadow_unlock_confirmed=True and restores Shadow Mode; Go Live Charge-Only bridge works cleanly."""
    from custom_components.gridiq.const import CONTROL_SCOPE_CHARGE_ONLY
    from custom_components.gridiq.engines.commissioning import (
        async_commissioning_action,
        async_start_commissioning,
    )

    coord = _make_coordinator(fake_hass, {}, shadow_bypass=False)
    blocked = await async_start_commissioning(coord, domain="inverter", shadow_unlock_confirmed=False)
    assert blocked["ok"] is False
    assert blocked["requires_shadow_unlock"] is True

    bridge = await async_commissioning_action(coord, action="go_live_charge_only")
    assert bridge["ok"] is True
    assert coord.is_charge_only_mode is True
    assert coord.controls["control_scope"] == CONTROL_SCOPE_CHARGE_ONLY
    assert coord.controls["shadow_mode"] is False
    assert coord.storage.data["shadow_mode_bypass_min_days"] is True


@pytest.mark.asyncio
async def test_commissioning_off_grid_island_opt_in_and_human_confirm_flow(
    fake_hass: Any,
) -> None:
    """Off-Grid Islanding pauses at awaiting_opt_in, runs on approval, and supports human-in-the-loop confirm_pass."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_ENABLE_OFF_GRID_IDLE,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_MODBUS_HUB,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_MODBUS,
    )
    from custom_components.gridiq.engines.commissioning import (
        async_commissioning_action,
        async_start_commissioning,
    )

    fake_hass.states.set("sensor.batt_soc", "70")
    fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})

    mb_state = {"sp": 0, "min_soc_10": 200, "vebus": 3}

    def _recalc_mb() -> None:
        if mb_state["vebus"] == 2:
            fake_hass.states.set("sensor.grid_pwr", "0", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.batt_pwr", "-500", {"unit_of_measurement": "W"})
        elif mb_state["sp"] >= 1000:
            fake_hass.states.set("sensor.batt_pwr", "1400", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "1900", {"unit_of_measurement": "W"})
        elif mb_state["min_soc_10"] >= 700:
            fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})
        else:
            fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
            fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "modbus" and service == "write_register":
            addr = data.get("address")
            val = data.get("value")
            if addr == 2700:
                mb_state["sp"] = int(val)
                _recalc_mb()
            elif addr == 2901:
                mb_state["min_soc_10"] = int(val)
                _recalc_mb()
            elif addr == 33:
                mb_state["vebus"] = int(val)
                _recalc_mb()

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS,
            CONF_MODBUS_HUB: "victron",
            CONF_ENABLE_OFF_GRID_IDLE: True,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY

    r1 = await async_start_commissioning(coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0)
    assert r1["commissioning"]["session"]["state"] == "awaiting_opt_in"

    r2 = await async_commissioning_action(coord, action="run_opt_in", poll_interval_s=0.0, settle_sec=2.0)
    assert r2["commissioning"]["session"]["state"] == "awaiting_confirm"

    r3 = await async_commissioning_action(coord, action="confirm_pass", poll_interval_s=0.0, settle_sec=2.0)
    card = r3["commissioning"]["scorecards"]["inverter"]
    assert card["overall"] == "verified"
    og = next(s for s in card["steps"] if s["id"] == "off_grid_island")
    assert og["status"] == "confirmed"


@pytest.mark.asyncio
async def test_commissioning_ev_charger_ohme_start_stop_and_unplugged_halt(
    fake_hass: Any,
) -> None:
    """EV Charger runner halts cleanly when unplugged and passes Start/Stop on Ohme Home Pro."""
    from custom_components.gridiq.const import (
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_MODE_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_OHME,
    )
    from custom_components.gridiq.engines.commissioning import async_start_commissioning

    fake_hass.states.set("sensor.ohme_power", "0.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.ohme_status", "Unplugged")
    fake_hass.states.set("select.ohme_mode", "unavailable", {"options": ["Smart charge", "Max charge", "Paused"]})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_OHME,
            CONF_EV_POWER: "sensor.ohme_power",
            CONF_EV_STATUS_ENTITY: "sensor.ohme_status",
            CONF_EV_MODE_ENTITY: "select.ohme_mode",
        },
    )

    r_unp = await async_start_commissioning(coord, domain="ev_charger", poll_interval_s=0.0, settle_sec=2.0)
    assert r_unp["commissioning"]["session"]["state"] == "halted_on_fail"
    assert "Plug a vehicle" in r_unp["commissioning"]["session"]["steps"][0]["diagnosis"]

    fake_hass.states.set("sensor.ohme_status", "Plugged in")
    fake_hass.states.set("select.ohme_mode", "Paused", {"options": ["Smart charge", "Max charge", "Paused"]})

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "select" and data.get("entity_id") == "select.ohme_mode":
            opt = data.get("option")
            fake_hass.states.set("select.ohme_mode", opt, {"options": ["Smart charge", "Max charge", "Paused"]})
            if opt == "Max charge":
                fake_hass.states.set("sensor.ohme_status", "Charging")
                fake_hass.states.set("sensor.ohme_power", "7.0", {"unit_of_measurement": "kW"})
            else:
                fake_hass.states.set("sensor.ohme_status", "Plugged in")
                fake_hass.states.set("sensor.ohme_power", "0.0", {"unit_of_measurement": "kW"})

    fake_hass.services.on_call = _on_call

    r_ok = await async_start_commissioning(coord, domain="ev_charger", poll_interval_s=0.0, settle_sec=2.0)
    card = r_ok["commissioning"]["scorecards"]["ev_charger"]
    assert card["overall"] == "verified"
    assert "Charger Verified" in card["badge"]


def test_commissioning_drift_detection_and_ws_frontend_docs_wiring(fake_hass: Any) -> None:
    """Changing mapped inverter entity triggers drift_detected=True; verify WS, frontend & docs wiring."""
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        INVERTER_BACKEND_GOODWE,
        INVERTER_BACKEND_SIGENERGY,
    )
    from custom_components.gridiq.engines.commissioning import (
        compute_hardware_fingerprint,
        get_commissioning_state,
    )

    coord = _make_coordinator(fake_hass, {CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE})
    old_fp = compute_hardware_fingerprint(coord.config, "inverter")
    coord.storage.save_commissioning_scorecard(
        "inverter",
        {"overall": "verified", "badge": "Inverter Verified (4/4)", "fingerprint": old_fp},
    )
    assert get_commissioning_state(coord)["scorecards"]["inverter"]["drift_detected"] is False

    coord.entry.options = {CONF_INVERTER_BACKEND: INVERTER_BACKEND_SIGENERGY}
    drifted = get_commissioning_state(coord)["scorecards"]["inverter"]
    assert drifted["drift_detected"] is True
    assert "Re-Test Recommended" in drifted["drift_note"]

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    root_dir = Path(__file__).resolve().parents[1]
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_ev = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "gridiq/start_commissioning" in init_txt
    assert "gridiq/commissioning_action" in init_txt
    assert "gridiq/start_commissioning" in js_en
    assert 'data-select="control_scope"' in js_en
    assert "gridiq/start_commissioning" in js_ev
    assert "Charge-Only Mode" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "Charge-Only" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")


# =============================================================================
# 33. V0.8.0-BETA.27: CONFLICT SUPPRESSION, VICTRON ESS CHARGE PHYSICS & ACCORDION UI
# =============================================================================


@pytest.mark.asyncio
async def test_conflict_monitor_suppresses_warnings_during_and_after_commissioning(
    fake_hass: Any,
) -> None:
    """Conflict monitor stays completely silent during active commissioning AND the 20s post-restore grace window."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import async_start_commissioning

    fake_hass.states.set("sensor.batt_soc", "55")
    fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY

    # Pre-arm an expectation as if normal dispatcher had just written 0W / 20%
    coord.conflict_monitor.async_setup()
    coord.conflict_monitor.record_expected_write(
        entity_id="number.gx_sp", expected=0.0, adapter="inverter"
    )
    coord.conflict_monitor.record_expected_write(
        entity_id="number.gx_min_soc", expected=20.0, adapter="inverter"
    )

    sim_state = {"sp": 0.0, "min_soc": 20.0}

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "number" and data.get("entity_id") == "number.gx_sp":
            sim_state["sp"] = float(data["value"])
            fake_hass.states.set("number.gx_sp", str(sim_state["sp"]), {"min": -15000, "max": 15000})
            if sim_state["sp"] >= 1000.0:
                fake_hass.states.set("sensor.batt_pwr", "1400", {"unit_of_measurement": "W"})
            elif sim_state["min_soc"] >= 55.0:
                fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
            else:
                fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
        elif domain == "number" and data.get("entity_id") == "number.gx_min_soc":
            sim_state["min_soc"] = float(data["value"])
            fake_hass.states.set("number.gx_min_soc", str(sim_state["min_soc"]), {"min": 10, "max": 100})
            if sim_state["min_soc"] >= 55.0 and sim_state["sp"] < 1000.0:
                fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})

    fake_hass.services.on_call = _on_call

    await async_start_commissioning(coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0)

    # Zero conflict warnings generated AND post-restore grace is active!
    assert coord.conflict_monitor.get_payload()["active_count"] == 0
    assert coord.conflict_monitor._is_adapter_guard_suppressed("inverter") is True


@pytest.mark.asyncio
async def test_commissioning_victron_force_charge_never_raises_min_soc_above_live_soc(
    fake_hass: Any,
) -> None:
    """Victron Force Charge test pulse must NOT raise min_soc above live_soc (prevents 20 kW ESS Recharge surge)."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import async_start_commissioning

    fake_hass.states.set("sensor.batt_soc", "28")
    fake_hass.states.set("sensor.batt_pwr", "-1900", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "2000", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "10", {"min": 10, "max": 100})

    soc_during_charge: list[float] = []
    sim_state = {"sp": 0.0, "min_soc": 10.0}

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "number" and data.get("entity_id") == "number.gx_sp":
            sim_state["sp"] = float(data["value"])
            fake_hass.states.set("number.gx_sp", str(sim_state["sp"]), {"min": -15000, "max": 15000})
            if sim_state["sp"] >= 2500.0:
                fake_hass.states.set("sensor.batt_pwr", "1500", {"unit_of_measurement": "W"})
                fake_hass.states.set("sensor.grid_pwr", "3500", {"unit_of_measurement": "W"})
            elif sim_state["min_soc"] >= 28.0:
                fake_hass.states.set("sensor.batt_pwr", "-300", {"unit_of_measurement": "W"})
                fake_hass.states.set("sensor.grid_pwr", "1700", {"unit_of_measurement": "W"})
            else:
                fake_hass.states.set("sensor.batt_pwr", "-1900", {"unit_of_measurement": "W"})
        elif domain == "number" and data.get("entity_id") == "number.gx_min_soc":
            sim_state["min_soc"] = float(data["value"])
            fake_hass.states.set("number.gx_min_soc", str(sim_state["min_soc"]), {"min": 10, "max": 100})
            if sim_state["sp"] >= 2500.0:
                soc_during_charge.append(sim_state["min_soc"])
            elif sim_state["min_soc"] >= 28.0:
                fake_hass.states.set("sensor.batt_pwr", "-300", {"unit_of_measurement": "W"})

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY

    res = await async_start_commissioning(coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0)
    assert soc_during_charge == []  # min_soc was NEVER written while Force Charge setpoint was active!
    card = res["commissioning"]["scorecards"]["inverter"]
    assert card["overall"] == "verified"


def test_beta27_collapsible_commissioning_accordion_shadow_layout_and_docs_images() -> None:
    """Verify Commissioning uses native collapsible .ctrl-acc accordion, Shadow Banner stacks cleanly, and docs embed commissioning-scorecard.png."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    root_dir = Path(__file__).resolve().parents[1]
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    assert "wrapAcc('commissioning', 'Hardware Commissioning &amp; Scorecard'" in js_en
    assert "flex-direction: column;" in js_en
    assert "data-comm-toggle-card" in js_en
    assert "docs/images/commissioning-scorecard.png" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "images/commissioning-scorecard.png" in (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "images/commissioning-scorecard.png" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")


# =============================================================================
# 34. V0.8.0-BETA.28: LOCAL-ONLY SOLAREDGE MODBUS & LIVE GREEN-ON-PASS COMMISSIONING
# =============================================================================


def test_solaredge_local_modbus_discovery_and_cloud_exclusion(fake_hass: Any) -> None:
    """SolarEdge adapter discovers solaredge_modbus_multi locally, inverts meter sign & ignores cloud `solaredge`."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import (
        get_inverter_adapter,
        get_inverter_select_options,
    )
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_GRID_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_INVERT_GRID_POWER,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_POWER,
        CONF_SE_AC_CHARGE_POLICY_ENTITY,
        CONF_SE_COMMAND_MODE_ENTITY,
        CONF_SE_COMMAND_TIMEOUT_ENTITY,
        CONF_SE_CONTROL_MODE_ENTITY,
        CONF_SE_DEFAULT_MODE_ENTITY,
        INVERTER_BACKEND_SOLAREDGE,
    )

    assert INVERTER_BACKEND_SOLAREDGE in [o["value"] for o in get_inverter_select_options()]
    adapter = get_inverter_adapter(INVERTER_BACKEND_SOLAREDGE)
    assert "solaredge" not in adapter.platforms

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    fake_hass.states.set("sensor.solaredge_current_power", "2500", {"device_class": "power", "unit_of_measurement": "W"})
    reg.entities["sensor.solaredge_current_power"] = er.RegistryEntry(
        entity_id="sensor.solaredge_current_power", platform="solaredge", device_id="cloud_1", device_class="power"
    )
    assert adapter.is_available(fake_hass) is False

    se_entities = [
        ("sensor.solaredge_b1_state_of_energy", "62", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.solaredge_b1_dc_power", "2000", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.solaredge_i1_dc_power", "1500", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.solaredge_m1_ac_power", "500", {"device_class": "power", "unit_of_measurement": "W"}),
        ("select.solaredge_i1_storage_control_mode", "Maximize Self Consumption", {"options": ["Disabled", "Maximize Self Consumption", "Time of Use", "Backup Only", "Remote Control"]}),
        ("select.solaredge_i1_storage_ac_charge_policy", "Disable", {"options": ["Disable", "Always Allowed", "Fixed Energy Limit", "Percent of Production"]}),
        ("select.solaredge_i1_storage_command_mode", "Maximize Self Consumption", {"options": ["Off", "Charge from Solar Power Only", "Charge from Solar Power and Grid", "Discharge to Maximize Export", "Maximize Self Consumption"]}),
        ("select.solaredge_i1_storage_default_mode", "Maximize Self Consumption", {"options": ["Off", "Maximize Self Consumption"]}),
        ("number.solaredge_i1_storage_command_timeout", "3600", {"unit_of_measurement": "s", "min": 0, "max": 86400}),
        ("number.solaredge_i1_storage_charge_limit", "5000", {"unit_of_measurement": "W", "min": 0, "max": 5000}),
        ("number.solaredge_i1_storage_discharge_limit", "5000", {"unit_of_measurement": "W", "min": 0, "max": 5000}),
        ("number.solaredge_i1_storage_backup_reserved", "15", {"unit_of_measurement": "%", "min": 0, "max": 100}),
    ]
    for eid, val, attrs in se_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="solaredge_modbus_multi",
            device_id="se_local_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    assert adapter.is_available(fake_hass) is True
    disc = adapter.discover(fake_hass)
    assert disc[CONF_BATTERY_SOC] == "sensor.solaredge_b1_state_of_energy"
    assert disc[CONF_BATTERY_POWER] == "sensor.solaredge_b1_dc_power"
    assert disc[CONF_INVERT_BATTERY_POWER] is False
    assert disc[CONF_PV_POWER] == "sensor.solaredge_i1_dc_power"
    assert disc[CONF_GRID_POWER] == "sensor.solaredge_m1_ac_power"
    assert disc[CONF_INVERT_GRID_POWER] is True
    assert disc[CONF_SE_CONTROL_MODE_ENTITY] == "select.solaredge_i1_storage_control_mode"
    assert disc[CONF_SE_AC_CHARGE_POLICY_ENTITY] == "select.solaredge_i1_storage_ac_charge_policy"
    assert disc[CONF_SE_COMMAND_MODE_ENTITY] == "select.solaredge_i1_storage_command_mode"
    assert disc[CONF_SE_DEFAULT_MODE_ENTITY] == "select.solaredge_i1_storage_default_mode"
    assert disc[CONF_SE_COMMAND_TIMEOUT_ENTITY] == "number.solaredge_i1_storage_command_timeout"
    assert disc[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.solaredge_i1_storage_charge_limit"
    assert disc[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.solaredge_i1_storage_discharge_limit"
    assert disc[CONF_MIN_SOC_ENTITY] == "number.solaredge_i1_storage_backup_reserved"


def test_solaredge_dc_coupled_pv_and_derived_home_load_telemetry(fake_hass: Any) -> None:
    """SolarEdge read_telemetry auto-compensates i1_dc_power + b1_dc_power -> true PV & derived home load."""
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_INVERT_GRID_POWER,
        CONF_PV_POWER,
        INVERTER_BACKEND_SOLAREDGE,
    )

    fake_hass.states.set("sensor.solaredge_b1_state_of_energy", "62")
    fake_hass.states.set("sensor.solaredge_b1_dc_power", "2000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.solaredge_i1_dc_power", "1500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.solaredge_m1_ac_power", "500", {"unit_of_measurement": "W"})

    cfg = {
        CONF_BATTERY_SOC: "sensor.solaredge_b1_state_of_energy",
        CONF_BATTERY_POWER: "sensor.solaredge_b1_dc_power",
        CONF_INVERT_BATTERY_POWER: False,
        CONF_PV_POWER: "sensor.solaredge_i1_dc_power",
        CONF_GRID_POWER: "sensor.solaredge_m1_ac_power",
        CONF_INVERT_GRID_POWER: True,
    }
    tel = get_inverter_adapter(INVERTER_BACKEND_SOLAREDGE).read_telemetry(fake_hass, cfg)
    assert tel.pv_power_kw == pytest.approx(3.5, abs=0.01)
    assert tel.battery_power_kw == pytest.approx(2.0, abs=0.01)
    assert tel.grid_power_kw == pytest.approx(-0.5, abs=0.01)
    assert tel.home_power_kw == pytest.approx(1.0, abs=0.01)
    assert tel.home_power_derived is True


@pytest.mark.asyncio
async def test_solaredge_remote_control_handshake_pv_safe_hold_charge_export_and_timeout(
    fake_hass: Any,
) -> None:
    """SolarEdge enforces Remote Control + Always Allowed, PV-safe Hold, W charge/export limits & 3600s keepalive."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_MIN_SOC_ENTITY,
        CONF_SE_AC_CHARGE_POLICY_ENTITY,
        CONF_SE_COMMAND_MODE_ENTITY,
        CONF_SE_COMMAND_TIMEOUT_ENTITY,
        CONF_SE_CONTROL_MODE_ENTITY,
        CONF_SE_DEFAULT_MODE_ENTITY,
        INVERTER_BACKEND_SOLAREDGE,
    )

    fake_hass.states.set("select.se_ctrl", "Maximize Self Consumption", {"options": ["Maximize Self Consumption", "Remote Control"]})
    fake_hass.states.set("select.se_pol", "Disable", {"options": ["Disable", "Always Allowed"]})
    fake_hass.states.set("select.se_cmd", "Maximize Self Consumption", {"options": ["Off", "Charge from Solar Power Only", "Charge from Solar Power and Grid", "Discharge to Maximize Export", "Maximize Self Consumption"]})
    fake_hass.states.set("select.se_def", "Off", {"options": ["Off", "Maximize Self Consumption"]})
    fake_hass.states.set("number.se_to", "600", {"unit_of_measurement": "s", "min": 0, "max": 86400})
    fake_hass.states.set("number.se_chg", "1000", {"unit_of_measurement": "W", "min": 0, "max": 5000})
    fake_hass.states.set("number.se_dis", "1000", {"unit_of_measurement": "W", "min": 0, "max": 5000})
    fake_hass.states.set("number.se_res", "15", {"unit_of_measurement": "%", "min": 0, "max": 100})

    cfg = {
        CONF_SE_CONTROL_MODE_ENTITY: "select.se_ctrl",
        CONF_SE_AC_CHARGE_POLICY_ENTITY: "select.se_pol",
        CONF_SE_COMMAND_MODE_ENTITY: "select.se_cmd",
        CONF_SE_DEFAULT_MODE_ENTITY: "select.se_def",
        CONF_SE_COMMAND_TIMEOUT_ENTITY: "number.se_to",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.se_chg",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.se_dis",
        CONF_MIN_SOC_ENTITY: "number.se_res",
    }
    adapter = get_inverter_adapter(INVERTER_BACKEND_SOLAREDGE)
    assert adapter.effective_capabilities(cfg).requires_keepalive_refresh is True

    out_c = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.5)
    )
    assert out_c.applied is True
    assert ("select", "select_option", {"entity_id": "select.se_def", "option": "Maximize Self Consumption"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.se_ctrl", "option": "Remote Control"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.se_pol", "option": "Always Allowed"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.se_to", "value": 3600.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.se_chg", "value": 3500.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.se_cmd", "option": "Charge from Solar Power and Grid"}) in fake_hass.services.calls

    fake_hass.services.calls.clear()
    out_h = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.HOLD_BATTERY)
    )
    assert out_h.applied is True
    assert ("select", "select_option", {"entity_id": "select.se_cmd", "option": "Charge from Solar Power Only"}) in fake_hass.services.calls

    fake_hass.services.calls.clear()
    out_e = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=4.0, target_soc_pct=20.0)
    )
    assert out_e.applied is True
    assert ("number", "set_value", {"entity_id": "number.se_dis", "value": 4000.0}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.se_cmd", "option": "Discharge to Maximize Export"}) in fake_hass.services.calls


def test_solaredge_config_flow_schema_and_conflict_monitor_wiring() -> None:
    """Config flow renders SolarEdge Local Modbus fields and Conflict Monitor watches storage selects."""
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SE_AC_CHARGE_POLICY_ENTITY,
        CONF_SE_COMMAND_MODE_ENTITY,
        CONF_SE_CONTROL_MODE_ENTITY,
        CONF_SE_DEFAULT_MODE_ENTITY,
        INVERTER_BACKEND_SOLAREDGE,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    s = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAREDGE}, is_options=True)
    keys = {k.schema if hasattr(k, "schema") else k for k in s.schema}
    assert CONF_SE_CONTROL_MODE_ENTITY in keys
    assert CONF_SE_AC_CHARGE_POLICY_ENTITY in keys
    assert CONF_SE_COMMAND_MODE_ENTITY in keys
    assert CONF_SE_DEFAULT_MODE_ENTITY in keys

    watched_keys = {spec[0] for spec in _WATCH_SPECS}
    assert CONF_SE_CONTROL_MODE_ENTITY in watched_keys
    assert CONF_SE_COMMAND_MODE_ENTITY in watched_keys


@pytest.mark.asyncio
async def test_commissioning_background_mode_resets_steps_to_pending_and_advances_live(
    fake_hass: Any,
) -> None:
    """Starting commissioning with background=True returns immediately with all steps reset to pending, then progresses to verified."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONTROL_SCOPE_CHARGE_ONLY,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.commissioning import (
        async_start_commissioning,
        get_commissioning_state,
    )

    fake_hass.states.set("sensor.batt_soc", "55")
    fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "500", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -15000, "max": 15000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})

    sim_state = {"sp": 0.0, "min_soc": 20.0}

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "number" and data.get("entity_id") == "number.gx_sp":
            sim_state["sp"] = float(data["value"])
            fake_hass.states.set("number.gx_sp", str(sim_state["sp"]), {"min": -15000, "max": 15000})
            if sim_state["sp"] >= 1000.0:
                fake_hass.states.set("sensor.batt_pwr", "1400", {"unit_of_measurement": "W"})
            elif sim_state["min_soc"] >= 55.0:
                fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})
            else:
                fake_hass.states.set("sensor.batt_pwr", "-400", {"unit_of_measurement": "W"})
        elif domain == "number" and data.get("entity_id") == "number.gx_min_soc":
            sim_state["min_soc"] = float(data["value"])
            fake_hass.states.set("number.gx_min_soc", str(sim_state["min_soc"]), {"min": 10, "max": 100})
            if sim_state["min_soc"] >= 55.0 and sim_state["sp"] < 1000.0:
                fake_hass.states.set("sensor.batt_pwr", "0", {"unit_of_measurement": "W"})

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY

    coord.storage.save_commissioning_scorecard("inverter", {"overall": "verified", "badge": "Inverter Verified (5/5)"})
    start_res = await async_start_commissioning(
        coord, domain="inverter", poll_interval_s=0.0, settle_sec=2.0, background=True
    )
    assert start_res["ok"] is True
    sess0 = start_res["commissioning"]["session"]
    assert sess0["state"] == "running"
    assert sess0["passed_count"] == 0
    assert all(s["status"] == "pending" for s in sess0["steps"])

    runner_task = coord._commissioning_session.get("_runner_task")
    assert runner_task is not None
    await runner_task

    final_st = get_commissioning_state(coord)
    assert final_st["active"] is False
    assert final_st["scorecards"]["inverter"]["overall"] == "verified"
    assert final_st["session"]["passed_count"] >= 4


def test_beta28_live_green_step_highlights_poller_and_solaredge_docs() -> None:
    """Verify frontend live green-on-pass CSS, 1.2s poller, instant Re-Test reset & SolarEdge docs."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    root_dir = Path(__file__).resolve().parents[1]
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    js_ev = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")

    assert ".cm-step.st-passed" in js_en
    assert "_ensureCommPoll(" in js_en
    assert "gridiq/get_commissioning" in js_en
    assert "_ensureEvCommPoll(" in js_ev
    assert "background=True" in init_txt
    assert "SolarEdge Local Modbus" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "SolarEdge Local Modbus" in (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "SolarEdge" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")


def test_solaredge_binsentsu_option_labels_also_match(fake_hass: Any) -> None:
    """binsentsu/home-assistant-solaredge-modbus British spelling & short labels match cleanly."""
    from custom_components.gridiq.adapters.base import InverterIntentType
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import INVERTER_BACKEND_SOLAREDGE

    fake_hass.states.set(
        "select.solaredge_storage_command_mode",
        "Maximise self-consumption",
        {"options": ["Off", "Charge from PV first", "Charge from PV and AC", "Maximise export", "Maximise self-consumption"]},
    )
    adapter = get_inverter_adapter(INVERTER_BACKEND_SOLAREDGE)
    assert adapter.resolve_mode_option(fake_hass, "select.solaredge_storage_command_mode", InverterIntentType.SELF_USE) == "Maximise self-consumption"
    assert adapter.resolve_mode_option(fake_hass, "select.solaredge_storage_command_mode", InverterIntentType.HOLD_BATTERY) == "Charge from PV first"
    assert adapter.resolve_mode_option(fake_hass, "select.solaredge_storage_command_mode", InverterIntentType.FORCE_CHARGE) == "Charge from PV and AC"
    assert adapter.resolve_mode_option(fake_hass, "select.solaredge_storage_command_mode", InverterIntentType.FORCE_EXPORT) == "Maximise export"


# =============================================================================
# 35. V0.8.0-BETA.29: ZERO-TOUCH LOCAL LUXPOWER MODBUS TCP ADAPTER
# =============================================================================


def test_luxpower_zero_touch_discovery_excludes_quick_charge_and_prefers_bms_min_temp(
    fake_hass: Any,
) -> None:
    """LuxPower adapter appears as one clean option, discovers ant0nkr/LuxPython entities, skips quick_charge & prefers BMS min cell temp."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import (
        get_inverter_adapter,
        get_inverter_select_options,
    )
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_BATTERY_TEMP,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
        CONF_GRID_EXPORT_POWER,
        CONF_GRID_IMPORT_POWER,
        CONF_LUX_AC_CHARGE_END1,
        CONF_LUX_AC_CHARGE_SOC_ENTITY,
        CONF_LUX_AC_CHARGE_START1,
        CONF_LUX_BATTERY_CHARGE_POWER,
        CONF_LUX_BATTERY_DISCHARGE_POWER,
        CONF_LUX_DISCHARGE_END1,
        CONF_LUX_DISCHARGE_START1,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_POWER,
        INVERTER_BACKEND_LUXPOWER,
    )

    opts = get_inverter_select_options()
    lux_opts = [o for o in opts if o["value"] == INVERTER_BACKEND_LUXPOWER]
    assert len(lux_opts) == 1
    assert "LuxPower" in lux_opts[0]["label"]
    assert "Auto-Detected" in lux_opts[0]["label"]

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    lux_entities = [
        ("sensor.lux_battery_soc", "64", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.lux_battery_charge_power", "1800", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.lux_battery_discharge_power", "0", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.lux_battery_temp", "2.0", {"device_class": "temperature", "unit_of_measurement": "°C"}),
        ("sensor.lux_bms_min_cell_temp", "19.5", {"device_class": "temperature", "unit_of_measurement": "°C"}),
        ("sensor.lux_pv_power", "3200", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.lux_power_from_grid", "0", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.lux_power_to_grid", "400", {"device_class": "power", "unit_of_measurement": "W"}),
        ("switch.lux_quick_charge_start", "off", {}),
        ("switch.lux_half_hour_ac_charge_start", "off", {}),
        ("switch.lux_ac_charge_enable", "off", {}),
        ("switch.lux_forced_discharge_enable", "off", {}),
        ("number.lux_ac_charge_power_kw", "3.6", {"unit_of_measurement": "kW", "min": 0, "max": 6.0}),
        ("number.lux_forced_discharge_power_kw", "3.6", {"unit_of_measurement": "kW", "min": 0, "max": 6.0}),
        ("number.lux_on_grid_eod_soc", "15", {"unit_of_measurement": "%", "min": 10, "max": 90}),
        ("number.lux_ac_charge_soc_limit", "100", {"unit_of_measurement": "%", "min": 10, "max": 100}),
        ("time.lux_ac_charging_start_time_1", "00:30:00", {}),
        ("time.lux_ac_charging_end_time_1", "04:30:00", {}),
        ("time.lux_forced_discharge_start_time_1", "16:00:00", {}),
        ("time.lux_forced_discharge_end_time_1", "19:00:00", {}),
    ]
    for eid, val, attrs in lux_entities:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="luxpower",
            device_id="lux_inv_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    adapter = get_inverter_adapter(INVERTER_BACKEND_LUXPOWER)
    assert adapter.is_available(fake_hass) is True
    disc = adapter.discover(fake_hass)
    assert disc[CONF_BATTERY_SOC] == "sensor.lux_battery_soc"
    assert disc[CONF_LUX_BATTERY_CHARGE_POWER] == "sensor.lux_battery_charge_power"
    assert disc[CONF_LUX_BATTERY_DISCHARGE_POWER] == "sensor.lux_battery_discharge_power"
    assert disc[CONF_BATTERY_TEMP] == "sensor.lux_bms_min_cell_temp"
    assert disc[CONF_PV_POWER] == "sensor.lux_pv_power"
    assert disc[CONF_GRID_IMPORT_POWER] == "sensor.lux_power_from_grid"
    assert disc[CONF_GRID_EXPORT_POWER] == "sensor.lux_power_to_grid"
    assert disc[CONF_FORCE_CHARGE_SWITCH_ENTITY] == "switch.lux_ac_charge_enable"
    assert disc[CONF_FORCE_DISCHARGE_SWITCH_ENTITY] == "switch.lux_forced_discharge_enable"
    assert disc[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.lux_ac_charge_power_kw"
    assert disc[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.lux_forced_discharge_power_kw"
    assert disc[CONF_MIN_SOC_ENTITY] == "number.lux_on_grid_eod_soc"
    assert disc[CONF_LUX_AC_CHARGE_SOC_ENTITY] == "number.lux_ac_charge_soc_limit"
    assert disc[CONF_LUX_AC_CHARGE_START1] == "time.lux_ac_charging_start_time_1"
    assert disc[CONF_LUX_AC_CHARGE_END1] == "time.lux_ac_charging_end_time_1"
    assert disc[CONF_LUX_DISCHARGE_START1] == "time.lux_forced_discharge_start_time_1"
    assert disc[CONF_LUX_DISCHARGE_END1] == "time.lux_forced_discharge_end_time_1"


def test_luxpower_split_battery_and_grid_sensors_derive_signed_telemetry(fake_hass: Any) -> None:
    """Split unsigned Battery Charge/Discharge and Grid Import/Export derive exact signed power & home load."""
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_GRID_EXPORT_POWER,
        CONF_GRID_IMPORT_POWER,
        CONF_LUX_BATTERY_CHARGE_POWER,
        CONF_LUX_BATTERY_DISCHARGE_POWER,
        CONF_PV_POWER,
        INVERTER_BACKEND_LUXPOWER,
    )

    fake_hass.states.set("sensor.lux_soc", "64")
    fake_hass.states.set("sensor.lux_chg", "1800", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.lux_dis", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.lux_pv", "3200", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.lux_imp", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.lux_exp", "400", {"unit_of_measurement": "W"})

    cfg = {
        CONF_BATTERY_SOC: "sensor.lux_soc",
        CONF_LUX_BATTERY_CHARGE_POWER: "sensor.lux_chg",
        CONF_LUX_BATTERY_DISCHARGE_POWER: "sensor.lux_dis",
        CONF_PV_POWER: "sensor.lux_pv",
        CONF_GRID_IMPORT_POWER: "sensor.lux_imp",
        CONF_GRID_EXPORT_POWER: "sensor.lux_exp",
    }
    tel = get_inverter_adapter(INVERTER_BACKEND_LUXPOWER).read_telemetry(fake_hass, cfg)
    assert tel.pv_power_kw == pytest.approx(3.2, abs=0.01)
    assert tel.battery_power_kw == pytest.approx(1.8, abs=0.01)
    assert tel.grid_power_kw == pytest.approx(-0.4, abs=0.01)
    assert tel.home_power_kw == pytest.approx(1.0, abs=0.01)
    assert tel.home_power_derived is True


@pytest.mark.asyncio
async def test_luxpower_slot1_auto_open_charge_export_and_safe_park_restore(
    fake_hass: Any,
) -> None:
    """LuxPower opens Slot 1 to 00:00-23:59 on FORCE_CHARGE/EXPORT (no rewrite if already open) & restores original schedule on SAFE_PARK."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.luxpower import LuxPowerInverterAdapter
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
        CONF_LUX_AC_CHARGE_END1,
        CONF_LUX_AC_CHARGE_SOC_ENTITY,
        CONF_LUX_AC_CHARGE_START1,
        CONF_LUX_DISCHARGE_END1,
        CONF_LUX_DISCHARGE_START1,
        CONF_MIN_SOC_ENTITY,
    )

    fake_hass.services.set_available("time", "set_value", True)
    fake_hass.states.set("switch.lux_ac_chg", "off")
    fake_hass.states.set("switch.lux_force_dis", "off")
    fake_hass.states.set("number.lux_chg_kw", "2.0", {"unit_of_measurement": "kW", "min": 0, "max": 6.0})
    fake_hass.states.set("number.lux_dis_kw", "2.0", {"unit_of_measurement": "kW", "min": 0, "max": 6.0})
    fake_hass.states.set("number.lux_eod_soc", "15", {"unit_of_measurement": "%", "min": 10, "max": 90})
    fake_hass.states.set("number.lux_ac_soc", "80", {"unit_of_measurement": "%", "min": 10, "max": 100})
    fake_hass.states.set("time.lux_ac_s1", "00:30:00")
    fake_hass.states.set("time.lux_ac_e1", "04:30:00")
    fake_hass.states.set("time.lux_dis_s1", "16:00:00")
    fake_hass.states.set("time.lux_dis_e1", "19:00:00")

    cfg = {
        CONF_FORCE_CHARGE_SWITCH_ENTITY: "switch.lux_ac_chg",
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY: "switch.lux_force_dis",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.lux_chg_kw",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.lux_dis_kw",
        CONF_MIN_SOC_ENTITY: "number.lux_eod_soc",
        CONF_LUX_AC_CHARGE_SOC_ENTITY: "number.lux_ac_soc",
        CONF_LUX_AC_CHARGE_START1: "time.lux_ac_s1",
        CONF_LUX_AC_CHARGE_END1: "time.lux_ac_e1",
        CONF_LUX_DISCHARGE_START1: "time.lux_dis_s1",
        CONF_LUX_DISCHARGE_END1: "time.lux_dis_e1",
    }
    adapter = LuxPowerInverterAdapter()

    out_c = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.5, target_soc_pct=95.0)
    )
    assert out_c.applied is True
    assert ("time", "set_value", {"entity_id": "time.lux_ac_s1", "time": "00:00:00"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.lux_ac_e1", "time": "23:59:00"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.lux_chg_kw", "value": 3.5}) in fake_hass.services.calls
    assert ("switch", "turn_on", {"entity_id": "switch.lux_ac_chg"}) in fake_hass.services.calls

    fake_hass.states.set("switch.lux_ac_chg", "on")
    fake_hass.states.set("time.lux_ac_s1", "00:00:00")
    fake_hass.states.set("time.lux_ac_e1", "23:59:00")
    fake_hass.services.calls.clear()
    out_p = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SAFE_PARK, target_soc_pct=15.0, restore_charge_limit=2.0)
    )
    assert out_p.applied is True
    assert ("switch", "turn_off", {"entity_id": "switch.lux_ac_chg"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.lux_ac_s1", "time": "00:30:00"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.lux_ac_e1", "time": "04:30:00"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_luxpower_pv_safe_hold_zeroes_discharge_and_self_use_restores_max(
    fake_hass: Any,
) -> None:
    """HOLD_BATTERY turns both switches OFF and sets discharge limit = 0; SELF_USE restores rated max."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.luxpower import LuxPowerInverterAdapter
    from custom_components.gridiq.const import (
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    )

    fake_hass.states.set("switch.lux_ac_chg", "on")
    fake_hass.states.set("switch.lux_force_dis", "off")
    fake_hass.states.set("number.lux_dis_kw", "5.0", {"unit_of_measurement": "kW", "min": 0, "max": 6.0})
    cfg = {
        CONF_FORCE_CHARGE_SWITCH_ENTITY: "switch.lux_ac_chg",
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY: "switch.lux_force_dis",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.lux_dis_kw",
    }
    adapter = LuxPowerInverterAdapter()

    out_h = await adapter.async_execute_intent(fake_hass, cfg, InverterIntent(intent=InverterIntentType.HOLD_BATTERY))
    assert out_h.applied is True
    assert ("switch", "turn_off", {"entity_id": "switch.lux_ac_chg"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.lux_dis_kw", "value": 0.0}) in fake_hass.services.calls

    fake_hass.states.set("switch.lux_ac_chg", "off")
    fake_hass.states.set("number.lux_dis_kw", "0.0", {"unit_of_measurement": "kW", "min": 0, "max": 6.0})
    fake_hass.services.calls.clear()
    out_s = await adapter.async_execute_intent(fake_hass, cfg, InverterIntent(intent=InverterIntentType.SELF_USE))
    assert out_s.applied is True
    assert ("number", "set_value", {"entity_id": "number.lux_dis_kw", "value": 6.0}) in fake_hass.services.calls


def test_luxpower_unit_scaling_kw_w_pct_and_amps(fake_hass: Any) -> None:
    """LuxPower adapter converts kW targets accurately across kW, W, %, and DC A number entities."""
    from custom_components.gridiq.adapters.inverters.luxpower import LuxPowerInverterAdapter
    from custom_components.gridiq.const import (
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_LUX_RATED_POWER_KW,
    )

    fake_hass.states.set("sensor.batt_v", "52.0", {"unit_of_measurement": "V"})
    fake_hass.states.set("number.lim_kw", "1.0", {"unit_of_measurement": "kW", "max": 6.0})
    fake_hass.states.set("number.lim_w", "1000", {"unit_of_measurement": "W", "max": 6000})
    fake_hass.states.set("number.lim_pct", "20", {"unit_of_measurement": "%", "max": 100})
    fake_hass.states.set("number.lim_a", "20", {"unit_of_measurement": "A", "max": 100})

    cfg = {CONF_LUX_RATED_POWER_KW: 6.0, CONF_BATTERY_VOLTAGE_ENTITY: "sensor.batt_v"}
    adapter = LuxPowerInverterAdapter()
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg, "number.lim_kw", 3.0) == (3.0, 0.05)
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg, "number.lim_w", 3.0) == (3000.0, 50.0)
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg, "number.lim_pct", 3.0) == (50.0, 2.0)
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg, "number.lim_a", 2.6) == (50.0, 2.0)


def test_luxpower_readonly_mode_and_eg4_local_auto_detection(fake_hass: Any) -> None:
    """Read-Only LuxPower reports advisory capabilities safely; local eg4_web_monitor auto-detects under same LuxPower option."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import INVERTER_BACKEND_LUXPOWER

    adapter = get_inverter_adapter(INVERTER_BACKEND_LUXPOWER)
    ro_caps = adapter.effective_capabilities({})
    assert ro_caps.supports_direct_charge_kw is False
    assert ro_caps.supports_direct_export_kw is False
    assert ro_caps.supports_hold_mode is False

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    fake_hass.states.set("sensor.eg4_battery_soc", "70", {"device_class": "battery", "unit_of_measurement": "%"})
    reg.entities["sensor.eg4_battery_soc"] = er.RegistryEntry(
        entity_id="sensor.eg4_battery_soc", platform="eg4_web_monitor", device_id="eg4_1", device_class="battery"
    )
    assert adapter.is_available(fake_hass) is True


def test_luxpower_config_flow_conflict_monitor_and_docs_wiring() -> None:
    """Config flow renders LuxPower split sensors, switches & Slot 1 times; Conflict Monitor & docs include LuxPower."""
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_GRID_IMPORT_POWER,
        CONF_INVERTER_BACKEND,
        CONF_LUX_AC_CHARGE_SOC_ENTITY,
        CONF_LUX_AC_CHARGE_START1,
        CONF_LUX_BATTERY_CHARGE_POWER,
        INVERTER_BACKEND_LUXPOWER,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    s = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_LUXPOWER}, is_options=True)
    keys = {k.schema if hasattr(k, "schema") else k for k in s.schema}
    assert CONF_LUX_BATTERY_CHARGE_POWER in keys
    assert CONF_GRID_IMPORT_POWER in keys
    assert CONF_FORCE_CHARGE_SWITCH_ENTITY in keys
    assert CONF_LUX_AC_CHARGE_SOC_ENTITY in keys
    assert CONF_LUX_AC_CHARGE_START1 in keys

    watched_keys = {spec[0] for spec in _WATCH_SPECS}
    assert CONF_LUX_AC_CHARGE_SOC_ENTITY in watched_keys
    assert CONF_FORCE_CHARGE_SWITCH_ENTITY in watched_keys

    root_dir = Path(__file__).resolve().parents[1]
    assert "LuxPower Local Modbus" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "LuxPower Local Modbus" in (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "LuxPower" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")


def test_hardware_guide_doc_cross_links_and_commissioning_ui_link() -> None:
    """Verify docs/HARDWARE_GUIDE.md covers all zero-touch brands & commissioning matrix, is cross-linked, and appears in Commissioning UI."""
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    hw_fp = root_dir / "docs" / "HARDWARE_GUIDE.md"
    assert hw_fp.exists()
    hw_txt = hw_fp.read_text(encoding="utf-8")

    for expected_brand in (
        "Victron GX",
        "SolaX",
        "GoodWe",
        "Sigenergy SigenStor",
        "SolarEdge",
        "LuxPower",
        "Ohme",
        "2-Minute Commissioning Test Matrix",
    ):
        assert expected_brand in hw_txt, f"Missing {expected_brand} in docs/HARDWARE_GUIDE.md"

    assert "docs/HARDWARE_GUIDE.md" in (root_dir / "README.md").read_text(encoding="utf-8")
    assert "HARDWARE_GUIDE.md" in (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "HARDWARE_GUIDE.md" in (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")
    assert "docs/HARDWARE_GUIDE.md" in (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "docs/HARDWARE_GUIDE.md" in (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")


# =============================================================================
# 36. V0.8.0-BETA.29 POLISH: 8S EV PLUG-IN HANDSHAKE & ZERO-OVERRUN SMART-SLOT END
# =============================================================================


@pytest.mark.asyncio
async def test_supplier_smart_ev_plugin_runs_8s_low_power_handshake_and_restores_full_amps(
    fake_hass: Any,
) -> None:
    """Supplier-smart EV plug-in runs one-shot low-amp handshake -> STOP -> SET_CURRENT(full amps), without waking inverter."""
    from custom_components.gridiq.const import (
        CONF_EV1_CONTROL,
        CONF_EV1_MAX_AMPS,
        CONF_EV1_NAME,
        CONF_EV1_PLUGGED_ENTITY,
        CONF_EV1_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_VICTRON_GX,
        EV_CONTROL_SUPPLIER_SMART,
    )
    from custom_components.gridiq.engines.ev_engine import (
        async_run_plugin_handshake,
        is_ev_handshake_active,
    )

    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "off")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set("binary_sensor.tesla_plugged", "on")
    fake_hass.states.set("sensor.tesla_soc", "50")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
            CONF_EV1_NAME: "Tesla",
            CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
            CONF_EV1_MAX_AMPS: 32,
            CONF_EV1_PLUGGED_ENTITY: "binary_sensor.tesla_plugged",
            CONF_EV1_SOC_ENTITY: "sensor.tesla_soc",
        },
    )

    # Simulate physical switch state changing so STOP actually sends turn_off
    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "switch" and data.get("entity_id") == "switch.ev_charge":
            fake_hass.states.set("switch.ev_charge", "on" if service == "turn_on" else "off")
        elif domain == "number" and data.get("entity_id") == "number.ev_amps":
            fake_hass.states.set("number.ev_amps", str(data["value"]), {"min": 6, "max": 32})

    fake_hass.services.on_call = _on_call

    await async_run_plugin_handshake(
        coord,
        low_amps=6,
        restore_amps=32,
        supports_current_modulation=True,
        duration_s=0.0,
    )

    # Sequence must be: set 6A -> turn_on -> turn_off -> restore 32A (while staying OFF!)
    calls = fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.ev_amps", "value": 6.0}) in calls
    assert ("switch", "turn_on", {"entity_id": "switch.ev_charge"}) in calls
    assert ("switch", "turn_off", {"entity_id": "switch.ev_charge"}) in calls
    assert calls[-1] == ("number", "set_value", {"entity_id": "number.ev_amps", "value": 32.0})
    assert fake_hass.states.get("switch.ev_charge").state == "off"
    assert fake_hass.states.get("number.ev_amps").state == "32.0"

    # Post-handshake grace suppresses _handle_ev_power_trigger so inverter is NOT woken
    assert is_ev_handshake_active(coord) is True
    dispatched: list[bool] = []
    coord.async_run_dispatcher = lambda: dispatched.append(True)  # type: ignore[assignment]
    fake_hass.states.set("sensor.ev_power", "1400", {"unit_of_measurement": "W"})
    coord._handle_ev_power_trigger(None)  # type: ignore[arg-type]
    assert dispatched == []


@pytest.mark.asyncio
async def test_smart_slot_end_stops_battery_charge_immediately_with_zero_peak_overrun(
    fake_hass: Any,
) -> None:
    """When CONF_SMART_SLOT_SENSOR turns OFF, dispatcher stops battery FORCE_CHARGE immediately even if cached smart_slot_active is stale True."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_HOME_POWER,
        CONF_INVERTER_BACKEND,
        CONF_PV_POWER,
        CONF_SMART_SLOT_SENSOR,
        CONF_SMART_SLOT_WHOLE_HOUSE,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch

    fake_hass.states.set("sensor.batt_soc", "60")
    fake_hass.states.set("sensor.batt_pwr", "15000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.grid_pwr", "16000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.home_pwr", "1000", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -20000, "max": 20000})
    fake_hass.states.set("number.gx_min_soc", "100", {"min": 10, "max": 100})
    # Smart slot sensor JUST flipped OFF!
    fake_hass.states.set("binary_sensor.octopus_intelligent_dispatching", "off")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.octopus_intelligent_dispatching",
            CONF_SMART_SLOT_WHOLE_HOUSE: True,
        },
    )
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    coord.controls["shadow_mode"] = False
    coord.controls["min_target_soc"] = 20.0
    # Simulate stale cached EV flag STILL True (the exact bug that caused the 5-min peak overrun!)
    coord.data["smart_slot_active"] = True
    coord.storage.get_inverter_baseline()["original_min_soc_pct"] = 20.0

    await async_execute_dispatch(coord)

    # Dispatcher MUST NOT enter "Dynamic Smart Charge" or keep min_soc at 100%!
    assert coord.data.get("target_export_attrs", {}).get("export_mode") != "Dynamic Smart Charge"
    soc_writes = [
        c[2]["value"]
        for c in fake_hass.services.calls
        if c[0] == "number" and c[2].get("entity_id") == "number.gx_min_soc"
    ]
    assert soc_writes and all(v < 100.0 for v in soc_writes)


@pytest.mark.asyncio
async def test_tariff_change_cycle_runs_ev_before_dispatcher_and_import_rate_jump_triggers_cycle(
    fake_hass: Any,
) -> None:
    """Layer 1: _async_tariff_change_cycle runs EV before dispatcher; Layer 4: >=1p import rate jump fires cycle immediately."""
    from types import SimpleNamespace
    from custom_components.gridiq.const import CONF_ENABLE_EV, CONF_IMPORT_RATE_SENSOR

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_EV: True,
            CONF_IMPORT_RATE_SENSOR: "sensor.octopus_current_rate",
        },
    )
    order: list[str] = []

    async def _fake_flex(*a: Any, **kw: Any) -> dict[str, Any]:
        return {}

    async def _fake_bill(*a: Any, **kw: Any) -> None:
        return None

    async def _fake_disp(*a: Any, **kw: Any) -> None:
        order.append("dispatcher")

    coord.async_refresh_flexibility = _fake_flex  # type: ignore[assignment]
    coord.async_update_billing = _fake_bill  # type: ignore[assignment]
    coord.async_run_dispatcher = _fake_disp  # type: ignore[assignment]

    import custom_components.gridiq.engines.ev_engine as ev_mod

    orig_ev = ev_mod.async_run_ev_controller

    async def _fake_ev(*a: Any, **kw: Any) -> dict[str, Any]:
        order.append("ev")
        return {}

    ev_mod.async_run_ev_controller = _fake_ev  # type: ignore[assignment]
    try:
        await coord._async_tariff_change_cycle()
    finally:
        ev_mod.async_run_ev_controller = orig_ev  # type: ignore[assignment]

    assert order == ["ev", "dispatcher"]

    # Layer 4: live import rate jumping from 0.07 -> 0.26 fires _async_tariff_change_cycle immediately!
    fired: list[bool] = []
    coord._async_tariff_change_cycle = lambda: fired.append(True)  # type: ignore[assignment]
    fake_hass.async_create_task = lambda coro: coro  # type: ignore[assignment]
    evt = SimpleNamespace(
        data={
            "entity_id": "sensor.octopus_current_rate",
            "old_state": SimpleNamespace(state="0.07", attributes={}),
            "new_state": SimpleNamespace(state="0.26", attributes={}),
        }
    )
    coord._handle_agile_rates_trigger(evt)  # type: ignore[arg-type]
    assert fired == [True]


def test_hardware_guide_force_export_table_clarity_and_handshake_docs() -> None:
    """Verify HARDWARE_GUIDE.md Force Export table shows positive per-brand methods and documents the 8s EV handshake."""
    root_dir = Path(__file__).resolve().parents[1]
    hw_txt = (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "*(skipped in Charge-Only)*" not in hw_txt
    assert "✅ (Grid Setpoint)" in hw_txt
    assert "✅ (PV/ESS-First)" in hw_txt
    assert "Automatic 8-Second Plug-In Handshake" in hw_txt


# =============================================================================
# 37. V0.8.0-BETA.30: VERIFIED SAVINGS LEDGER ACCURACY, CONSERVED LOAD & UI SIGNS
# =============================================================================


def test_billing_seeds_full_48_slot_rates_when_initialized_midday_at_peak(
    fake_hass: Any,
) -> None:
    """Initializing daily_billing mid-day at Peak must seed all 48 slots with true off-peak/peak rates (not flat Peak)."""
    from custom_components.gridiq.const import CONF_BATTERY_SOC, CONF_GRID_POWER
    from custom_components.gridiq.engines.billing import update_billing_in_memory

    fake_hass.states.set("sensor.batt_soc", "90")
    fake_hass.states.set("sensor.grid_pwr", "500", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GRID_POWER: "sensor.grid_pwr",
        },
    )
    coord.controls["peak_buy_price"] = 0.28
    coord.controls["offpeak_buy_price"] = 0.07

    # First tick happens at 18:00 (Peak)
    update_billing_in_memory(coord, now=datetime.datetime(2026, 12, 18, 18, 0, 0))
    billing = coord.storage.data["daily_billing"]
    imp_rates = billing["slot_import_rates_p"]
    assert len(imp_rates) == 48
    # Overnight off-peak slots (e.g. 01:00 = slot 2) must be cheap (~7p), NOT poisoned to 28p Peak!
    assert min(imp_rates) <= 10.0
    assert billing["start_soc_slot"] == 36


def test_savings_ledger_uses_conserved_slot_load_including_hp_and_ev_and_4h_offpeak_refill(
    fake_hass: Any,
) -> None:
    """Ledger uses per-slot conserved load_kwh (House + HP + EV) over stripped daily_usage_history, and 4h off-peak refill rate."""
    from custom_components.gridiq.engines.billing import empty_slot_actuals
    from custom_components.gridiq.engines.savings_ledger import (
        compute_daily_hindsight_entry,
        record_completed_day_ledger,
    )

    # 1. Verify 4-hour off-peak tariff (8 slots at 8.5p, 40 slots at 28p) picks 8.5p refill, NOT 28p!
    imp_4h = [8.5 if i < 8 else 28.0 for i in range(48)]
    entry_4h = compute_daily_hindsight_entry(
        date_str="2026-12-18",
        actual_spend_gbp=3.50,
        actual_rebate_gbp=0.0,
        import_kwh=30.0,
        export_kwh=0.0,
        standing_charge_gbp=0.60,
        load_48=[0.6] * 48,
        solar_48=[0.0] * 48,
        import_p=imp_4h,
        export_p=[15.0] * 48,
        start_soc_pct=50.0,
        end_soc_pct=30.0,
        battery_cap_kwh=20.0,
        floor_soc_pct=20.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=5.0,
        max_export_kw=5.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
    )
    assert entry_4h["refill_rate_p_kwh"] < 12.0  # ~9.3p, NOT ~30p Peak!

    # 2. Verify record_completed_day_ledger uses conserved slot_actuals load_kwh (48 kWh total with HP+EV)
    #    even when daily_usage_history only recorded 12 kWh base house load!
    coord = _make_coordinator(fake_hass, {})
    coord.storage.data["daily_usage_history"]["2026-12-18"] = [0.5] * 24  # 12 kWh base only
    slots = empty_slot_actuals()
    for i in range(48):
        slots[i]["has_data"] = True
        slots[i]["load_kwh"] = 1.0  # 48 kWh true total (House + HP + EV)
        slots[i]["pv_kwh"] = 0.0
    prev_day = {
        "date": "2026-12-18",
        "spend_gbp": 4.20,
        "rebate_gbp": 0.0,
        "standing_charge_gbp": 0.60,
        "import_kwh": 48.0,
        "export_kwh": 0.0,
        "start_soc_pct": 20.0,
        "start_soc_slot": 0,
        "end_soc_pct": 20.0,
        "live_ticks": 288,
        "shadow_ticks": 0,
        "override_ticks": 0,
        "slot_import_rates_p": [7.0 if i < 11 else 28.0 for i in range(48)],
        "slot_export_rates_p": [15.0] * 48,
        "slot_actuals": slots,
    }
    rec = record_completed_day_ledger(coord, prev_day)
    assert rec is not None
    assert rec["load_kwh"] == pytest.approx(48.0, abs=0.1)
    assert rec["operating_mode"] == "live"
    assert rec["savings_vs_no_battery_gbp"] > 5.0


def test_partial_midday_upgrade_day_excluded_from_30d_totals_and_deletable(
    fake_hass: Any,
) -> None:
    """Mid-day upgrade day (start_soc_slot=24) is marked partial, zeroed SoC penalty, excluded from 30d avg & deletable."""
    from custom_components.gridiq.engines.billing import empty_slot_actuals
    from custom_components.gridiq.engines.savings_ledger import (
        get_savings_ledger_payload,
        record_completed_day_ledger,
    )

    coord = _make_coordinator(fake_hass, {})
    slots = empty_slot_actuals()
    for i in range(24, 48):
        slots[i]["has_data"] = True
        slots[i]["load_kwh"] = 0.8
    prev_day = {
        "date": "2026-12-18",
        "spend_gbp": 1.29,
        "rebate_gbp": 1.00,
        "standing_charge_gbp": 0.60,
        "import_kwh": 10.0,
        "export_kwh": 5.0,
        "start_soc_pct": 95.0,
        "start_soc_slot": 24,  # Captured at 12:00 noon!
        "end_soc_pct": 35.0,
        "live_ticks": 140,
        "shadow_ticks": 0,
        "override_ticks": 0,
        "slot_import_rates_p": [7.0 if i < 11 else 28.0 for i in range(48)],
        "slot_export_rates_p": [15.0] * 48,
        "slot_actuals": slots,
    }
    rec = record_completed_day_ledger(coord, prev_day)
    assert rec is not None
    assert rec["operating_mode"] == "partial"
    assert rec["soc_adj_gbp"] == 0.0  # No bogus mid-day SoC penalty!

    payload = get_savings_ledger_payload(coord)
    assert payload["live_days_30d"] == 0
    assert payload["avg_score_30d"] is None
    assert payload["gridiq_gain_vs_self_use_30d_gbp"] == 0.0

    # One-tap delete removes the partial day cleanly
    assert coord.storage.delete_savings_ledger_entry("2026-12-18") is True
    assert coord.storage.get_savings_ledger() == []


def test_beta30_frontend_signed_currency_and_delete_ledger_ws_wiring() -> None:
    """Verify _fmtSignedGbp fixes £-X.XX / +£-X.XX bugs and gridiq/delete_ledger_entry WS is wired."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    js_en = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    assert "gridiq/delete_ledger_entry" in init_txt
    assert "gridiq/delete_ledger_entry" in js_en
    assert "_fmtSignedGbp(" in js_en
    assert "data-ledger-del" in js_en
    assert "All-time: <strong>+£" not in js_en


# =============================================================================
# 38. V0.8.0-BETA.31: NATIVE SOLAX BATTERY PREHEATING & CAPABILITY GATING
# =============================================================================


def test_solax_native_battery_heating_discovery_and_capability_gating(
    fake_hass: Any,
) -> None:
    """SolaX adapter discovers battery_heating + Period 1 (excluding Period 2) and gates supports_battery_preheat."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import get_inverter_adapter
    from custom_components.gridiq.const import (
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_HEATING_END1_ENTITY,
        CONF_SOLAX_HEATING_START1_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
        INVERTER_BACKEND_VICTRON_GX,
    )

    solax = get_inverter_adapter(INVERTER_BACKEND_SOLAX_MODBUS)
    victron = get_inverter_adapter(INVERTER_BACKEND_VICTRON_GX)

    assert solax.effective_capabilities({}).supports_battery_preheat is False
    assert victron.effective_capabilities({}).supports_battery_preheat is False

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    ents = [
        ("sensor.solax_battery_capacity", "50", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.solax_battery_temperature", "4.5", {"device_class": "temperature", "unit_of_measurement": "°C"}),
        ("select.solax_battery_heating", "Disabled", {"options": ["Disabled", "Enabled"]}),
        ("select.solax_battery_heating_start_time_1", "01:00", {"options": ["00:00", "01:00", "04:00", "23:45"]}),
        ("select.solax_battery_heating_end_time_1", "04:00", {"options": ["00:00", "01:00", "04:00", "23:45"]}),
        ("select.solax_battery_heating_start_time_2", "13:00", {"options": ["00:00", "13:00", "23:45"]}),
        ("select.solax_battery_heating_end_time_2", "15:00", {"options": ["00:00", "15:00", "23:45"]}),
    ]
    for eid, val, attrs in ents:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="solax_modbus",
            device_id="solax_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    disc = solax.discover(fake_hass)
    assert disc[CONF_SOLAX_BATTERY_HEATING_ENTITY] == "select.solax_battery_heating"
    assert disc[CONF_SOLAX_HEATING_START1_ENTITY] == "select.solax_battery_heating_start_time_1"
    assert disc[CONF_SOLAX_HEATING_END1_ENTITY] == "select.solax_battery_heating_end_time_1"
    assert solax.effective_capabilities(disc).supports_battery_preheat is True


@pytest.mark.asyncio
async def test_solax_preheat_opens_period1_enables_heating_and_restores_original_schedule(
    fake_hass: Any,
) -> None:
    """Enabling SolaX preheat snapshots & opens Period 1 (00:00-23:45), enables heating, and restores original times on stop."""
    from custom_components.gridiq.adapters.inverters.solax_modbus import SolaxModbusInverterAdapter
    from custom_components.gridiq.const import (
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_HEATING_END1_ENTITY,
        CONF_SOLAX_HEATING_START1_ENTITY,
    )

    fake_hass.states.set("select.solax_battery_heating", "Disabled", {"options": ["Disabled", "Enabled"]})
    fake_hass.states.set("select.solax_heat_s1", "01:00", {"options": ["00:00", "01:00", "04:00", "23:45"]})
    fake_hass.states.set("select.solax_heat_e1", "04:00", {"options": ["00:00", "01:00", "04:00", "23:45"]})

    cfg = {
        CONF_SOLAX_BATTERY_HEATING_ENTITY: "select.solax_battery_heating",
        CONF_SOLAX_HEATING_START1_ENTITY: "select.solax_heat_s1",
        CONF_SOLAX_HEATING_END1_ENTITY: "select.solax_heat_e1",
    }
    adapter = SolaxModbusInverterAdapter()

    out_on = await adapter.async_set_battery_preheat(fake_hass, cfg, True, reason="Cold pack before export")
    assert out_on.applied is True
    assert ("select", "select_option", {"entity_id": "select.solax_heat_s1", "option": "00:00"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.solax_heat_e1", "option": "23:45"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.solax_battery_heating", "option": "Enabled"}) in fake_hass.services.calls

    fake_hass.states.set("select.solax_battery_heating", "Enabled", {"options": ["Disabled", "Enabled"]})
    fake_hass.states.set("select.solax_heat_s1", "00:00", {"options": ["00:00", "01:00", "04:00", "23:45"]})
    fake_hass.states.set("select.solax_heat_e1", "23:45", {"options": ["00:00", "01:00", "04:00", "23:45"]})
    fake_hass.services.calls.clear()

    out_off = await adapter.async_set_battery_preheat(fake_hass, cfg, False, reason="Warm enough")
    assert out_off.applied is True
    assert ("select", "select_option", {"entity_id": "select.solax_battery_heating", "option": "Disabled"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.solax_heat_s1", "option": "01:00"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.solax_heat_e1", "option": "04:00"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_dispatcher_preheat_triggers_before_scheduled_heavy_slot_and_stops_at_target_temp(
    fake_hass: Any,
) -> None:
    """async_manage_battery_preheat turns ON before a >=2 kW scheduled slot when cold and turns OFF at target temp."""
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
    )
    from custom_components.gridiq.engines.dispatcher import async_manage_battery_preheat

    fake_hass.states.set("select.solax_battery_heating", "Disabled", {"options": ["Disabled", "Enabled"]})
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS,
            CONF_SOLAX_BATTERY_HEATING_ENTITY: "select.solax_battery_heating",
        },
    )
    coord.controls["battery_preheat_enable"] = True
    coord.controls["battery_preheat_target_temp"] = 12.0
    coord.controls["battery_preheat_lead_min"] = 60.0

    now = datetime.datetime(2026, 12, 19, 15, 15, 0)
    slot_start = datetime.datetime(2026, 12, 19, 16, 0, 0)
    coord.data["simulator_attrs"] = {
        "active_export_sched": [[int(slot_start.timestamp() * 1000), -4.5]],
        "active_charge_sched": [],
    }

    res1 = await async_manage_battery_preheat(
        coord, now, batt_temp_c=5.0, batt_temp_measured=True, supports_battery_preheat=True, shadow_active=False
    )
    assert res1["active"] is True
    assert ("select", "select_option", {"entity_id": "select.solax_battery_heating", "option": "Enabled"}) in fake_hass.services.calls

    fake_hass.states.set("select.solax_battery_heating", "Enabled", {"options": ["Disabled", "Enabled"]})
    fake_hass.services.calls.clear()
    res2 = await async_manage_battery_preheat(
        coord, now + datetime.timedelta(minutes=30), batt_temp_c=12.5, batt_temp_measured=True, supports_battery_preheat=True, shadow_active=False
    )
    assert res2["active"] is False
    assert ("select", "select_option", {"entity_id": "select.solax_battery_heating", "option": "Disabled"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_dispatcher_preheat_2h_max_runtime_safety_cutoff_and_shadow_mode_block(
    fake_hass: Any,
) -> None:
    """Preheat enforces a hard 120-min max runtime safety cutoff and never writes in Shadow Mode."""
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
    )
    from custom_components.gridiq.engines.dispatcher import async_manage_battery_preheat

    fake_hass.states.set("select.solax_battery_heating", "Disabled", {"options": ["Disabled", "Enabled"]})
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS,
            CONF_SOLAX_BATTERY_HEATING_ENTITY: "select.solax_battery_heating",
        },
    )
    coord.controls["battery_preheat_enable"] = True
    coord.controls["battery_preheat_target_temp"] = 12.0
    coord.controls["battery_preheat_lead_min"] = 60.0

    t0 = datetime.datetime(2026, 12, 19, 15, 15, 0)
    slot_start = datetime.datetime(2026, 12, 19, 16, 0, 0)
    coord.data["simulator_attrs"] = {
        "active_export_sched": [[int(slot_start.timestamp() * 1000), -4.5]],
        "active_charge_sched": [],
    }

    res_sh = await async_manage_battery_preheat(
        coord, t0, batt_temp_c=2.0, batt_temp_measured=True, supports_battery_preheat=True, shadow_active=True
    )
    assert res_sh["active"] is False
    assert fake_hass.services.calls == []

    await async_manage_battery_preheat(
        coord, t0, batt_temp_c=2.0, batt_temp_measured=True, supports_battery_preheat=True, shadow_active=False
    )
    fake_hass.states.set("select.solax_battery_heating", "Enabled", {"options": ["Disabled", "Enabled"]})
    fake_hass.services.calls.clear()
    res_cut = await async_manage_battery_preheat(
        coord, t0 + datetime.timedelta(minutes=125), batt_temp_c=6.0, batt_temp_measured=True, supports_battery_preheat=True, shadow_active=False
    )
    assert res_cut["active"] is False
    assert "Cutoff" in res_cut["status"]
    assert ("select", "select_option", {"entity_id": "select.solax_battery_heating", "option": "Disabled"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_solax_preheat_switch_entity_and_time_period_restore_on_safe_park(
    fake_hass: Any,
) -> None:
    """SolaX adapter also handles switch.*_battery_heating + time.* Period 1 entities and restores on SAFE_PARK."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.solax_modbus import SolaxModbusInverterAdapter
    from custom_components.gridiq.const import (
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_HEATING_END1_ENTITY,
        CONF_SOLAX_HEATING_START1_ENTITY,
    )

    fake_hass.services.set_available("time", "set_value", True)
    fake_hass.states.set("switch.solax_battery_heating", "off")
    fake_hass.states.set("time.solax_heat_s1", "02:00:00")
    fake_hass.states.set("time.solax_heat_e1", "05:00:00")

    cfg = {
        CONF_SOLAX_BATTERY_HEATING_ENTITY: "switch.solax_battery_heating",
        CONF_SOLAX_HEATING_START1_ENTITY: "time.solax_heat_s1",
        CONF_SOLAX_HEATING_END1_ENTITY: "time.solax_heat_e1",
    }
    adapter = SolaxModbusInverterAdapter()
    out_on = await adapter.async_set_battery_preheat(fake_hass, cfg, True)
    assert out_on.applied is True
    assert ("time", "set_value", {"entity_id": "time.solax_heat_s1", "time": "00:00:00"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.solax_heat_e1", "time": "23:59:00"}) in fake_hass.services.calls
    assert ("switch", "turn_on", {"entity_id": "switch.solax_battery_heating"}) in fake_hass.services.calls

    fake_hass.states.set("switch.solax_battery_heating", "on")
    fake_hass.states.set("time.solax_heat_s1", "00:00:00")
    fake_hass.states.set("time.solax_heat_e1", "23:59:00")
    fake_hass.services.calls.clear()

    await adapter.async_execute_intent(fake_hass, cfg, InverterIntent(intent=InverterIntentType.SAFE_PARK))
    assert ("switch", "turn_off", {"entity_id": "switch.solax_battery_heating"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.solax_heat_s1", "time": "02:00:00"}) in fake_hass.services.calls
    assert ("time", "set_value", {"entity_id": "time.solax_heat_e1", "time": "05:00:00"}) in fake_hass.services.calls


def test_battery_preheat_entities_created_only_when_inverter_supports_preheat(
    fake_hass: Any,
) -> None:
    """Switch and Number platforms expose preheat controls ONLY for inverters with battery_heating configured."""
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.number import NUMBERS
    from custom_components.gridiq.switch import SWITCHES

    coord_vic = _make_coordinator(fake_hass, {CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX})
    coord_sx_unheated = _make_coordinator(fake_hass, {CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS})
    coord_sx_heated = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS,
            CONF_SOLAX_BATTERY_HEATING_ENTITY: "select.solax_battery_heating",
        },
    )

    assert coord_vic.supports_battery_preheat is False
    assert coord_sx_unheated.supports_battery_preheat is False
    assert coord_sx_heated.supports_battery_preheat is True

    sw_keys = {d.key: d.requires_battery_preheat for d in SWITCHES}
    num_keys = {d.key: d.requires_battery_preheat for d in NUMBERS}
    assert sw_keys["battery_preheat_enable"] is True
    assert num_keys["battery_preheat_target_temp"] is True
    assert num_keys["battery_preheat_lead_min"] is True


def test_beta31_solax_preheat_config_flow_conflict_monitor_frontend_and_docs_wiring() -> None:
    """Verify Config Flow, Conflict Monitor, frontend capability-gated UI & HARDWARE_GUIDE.md wiring."""
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_HEATING_END1_ENTITY,
        CONF_SOLAX_HEATING_START1_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    s = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS}, is_options=True)
    keys = {k.schema if hasattr(k, "schema") else k for k in s.schema}
    assert CONF_SOLAX_BATTERY_HEATING_ENTITY in keys
    assert CONF_SOLAX_HEATING_START1_ENTITY in keys
    assert CONF_SOLAX_HEATING_END1_ENTITY in keys

    watched_keys = {spec[0] for spec in _WATCH_SPECS}
    assert CONF_SOLAX_BATTERY_HEATING_ENTITY in watched_keys

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    assert "battery_preheat_enable" in (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "fmt === 'mins'" in (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    assert "Native Battery Preheating" in (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")


# =============================================================================
# 39. V0.8.0-BETA.32: INDIVIDUAL BRAND ENTRIES + SUNSYNK & DEYE LOCAL ADAPTERS
# =============================================================================


def test_every_inverter_brand_has_its_own_clean_dropdown_entry() -> None:
    """SolaX, Solis, Growatt, Sofar, Sunsynk, and Deye each appear as dedicated top-level setup entries."""
    from custom_components.gridiq.adapters.registry import get_inverter_select_options
    from custom_components.gridiq.const import (
        INVERTER_BACKEND_DEYE,
        INVERTER_BACKEND_GROWATT,
        INVERTER_BACKEND_SOFAR,
        INVERTER_BACKEND_SOLAX_MODBUS,
        INVERTER_BACKEND_SOLIS,
        INVERTER_BACKEND_SUNSYNK,
    )

    opts = {o["value"]: o["label"] for o in get_inverter_select_options()}
    assert INVERTER_BACKEND_SOLAX_MODBUS in opts and opts[INVERTER_BACKEND_SOLAX_MODBUS].startswith("SolaX")
    assert "Growatt" not in opts[INVERTER_BACKEND_SOLAX_MODBUS]
    assert INVERTER_BACKEND_SOLIS in opts and opts[INVERTER_BACKEND_SOLIS].startswith("Solis")
    assert INVERTER_BACKEND_GROWATT in opts and opts[INVERTER_BACKEND_GROWATT].startswith("Growatt")
    assert INVERTER_BACKEND_SOFAR in opts and opts[INVERTER_BACKEND_SOFAR].startswith("Sofar")
    assert INVERTER_BACKEND_SUNSYNK in opts and opts[INVERTER_BACKEND_SUNSYNK].startswith("Sunsynk")
    assert INVERTER_BACKEND_DEYE in opts and opts[INVERTER_BACKEND_DEYE].startswith("Deye")


def test_solis_growatt_sofar_auto_detection_and_clean_per_brand_schemas(
    fake_hass: Any,
) -> None:
    """Auto-detection picks Solis/Growatt/Sofar individually and config schemas hide unrelated SolaX-only fields."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.registry import detect_default_inverter_adapter_id
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_MIN_SOC_ENTITY,
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_PASSIVE_GRID_ENTITY,
        CONF_SOLAX_RC_MODE_ENTITY,
        CONF_WORK_MODE_ENTITY,
        INVERTER_BACKEND_GROWATT,
        INVERTER_BACKEND_SOFAR,
        INVERTER_BACKEND_SOLIS,
    )

    # 1. Standalone solis_modbus auto-detects as INVERTER_BACKEND_SOLIS (NOT solax_modbus!)
    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    fake_hass.states.set("sensor.solis_battery_soc", "55", {"device_class": "battery"})
    reg.entities["sensor.solis_battery_soc"] = er.RegistryEntry(
        entity_id="sensor.solis_battery_soc", platform="solis_modbus", device_id="solis_1"
    )
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_SOLIS

    # 2. Growatt on solax_modbus auto-detects as INVERTER_BACKEND_GROWATT!
    reg.entities.clear()
    fake_hass.states.set("sensor.growatt_battery_soc", "55", {"device_class": "battery"})
    reg.entities["sensor.growatt_battery_soc"] = er.RegistryEntry(
        entity_id="sensor.growatt_battery_soc", platform="solax_modbus", device_id="growatt_1"
    )
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_GROWATT

    # 3. Sofar on solax_modbus auto-detects as INVERTER_BACKEND_SOFAR!
    reg.entities.clear()
    fake_hass.states.set("number.sofar_passive_desired_grid_power", "0")
    reg.entities["number.sofar_passive_desired_grid_power"] = er.RegistryEntry(
        entity_id="number.sofar_passive_desired_grid_power", platform="solax_modbus", device_id="sofar_1"
    )
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_SOFAR

    # 4. Per-brand schemas hide unrelated fields (Growatt/Solis omit Mode 1, Heating & Sofar Passive)
    growatt_keys = {
        k.schema if hasattr(k, "schema") else k
        for k in _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_GROWATT}, is_options=True).schema
    }
    assert CONF_WORK_MODE_ENTITY in growatt_keys and CONF_MIN_SOC_ENTITY in growatt_keys
    assert CONF_SOLAX_RC_MODE_ENTITY not in growatt_keys
    assert CONF_SOLAX_BATTERY_HEATING_ENTITY not in growatt_keys
    assert CONF_SOLAX_PASSIVE_GRID_ENTITY not in growatt_keys

    sofar_keys = {
        k.schema if hasattr(k, "schema") else k
        for k in _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOFAR}, is_options=True).schema
    }
    assert CONF_SOLAX_PASSIVE_GRID_ENTITY in sofar_keys
    assert CONF_SOLAX_RC_MODE_ENTITY not in sofar_keys
    assert CONF_SOLAX_BATTERY_HEATING_ENTITY not in sofar_keys


def test_sunsynk_and_deye_discovery_distinguishes_brands_and_ignores_victron_mqtt(
    fake_hass: Any,
    monkeypatch: Any,
) -> None:
    """Sunsynk/Deye discovery finds local Solarman/MQTT entities cleanly and never matches Victron MQTT."""
    from types import SimpleNamespace
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.gridiq.adapters.registry import (
        detect_default_inverter_adapter_id,
        get_inverter_adapter,
    )
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_BATTERY_TEMP,
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_PV_POWER,
        CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
        CONF_SUNSYNK_PROG1_SOC_ENTITY,
        CONF_SUNSYNK_PROG1_TIME_ENTITY,
        CONF_SUNSYNK_PROG2_TIME_ENTITY,
        CONF_SUNSYNK_SOLAR_SELL_ENTITY,
        CONF_SUNSYNK_USE_TIMER_ENTITY,
        INVERTER_BACKEND_DEYE,
        INVERTER_BACKEND_SUNSYNK,
    )

    class _FakeDevReg:
        def __init__(self) -> None:
            self.devices: dict[str, Any] = {}

        def async_get(self, device_id: str) -> Any:
            return self.devices.get(device_id)

    def _dev(dev_id: str, manufacturer: str = "", model: str = "", name: str = "") -> Any:
        return SimpleNamespace(id=dev_id, manufacturer=manufacturer, model=model, name=name, name_by_user=None)

    reg = er.EntityRegistry()
    dev_reg = _FakeDevReg()
    fake_hass._entity_registry = reg
    monkeypatch.setattr(dr, "async_get", lambda _hass: dev_reg)

    # Unrelated Victron MQTT device must NOT trigger Sunsynk or Deye!
    dev_reg.devices["vic_mqtt"] = _dev("vic_mqtt", manufacturer="Victron Energy", name="Cerbo GX")
    fake_hass.states.set("sensor.victron_battery_soc", "80", {"device_class": "battery"})
    reg.entities["sensor.victron_battery_soc"] = er.RegistryEntry(
        entity_id="sensor.victron_battery_soc", platform="mqtt", device_id="vic_mqtt"
    )
    assert get_inverter_adapter(INVERTER_BACKEND_SUNSYNK).is_available(fake_hass) is False
    assert get_inverter_adapter(INVERTER_BACKEND_DEYE).is_available(fake_hass) is False

    # Add a local kellerza/sunsynk MQTT device
    dev_reg.devices["ss_1"] = _dev("ss_1", manufacturer="Sunsynk", model="5K-SG01LP1", name="Sunsynk 5kW")
    ss_ents = [
        ("sensor.sunsynk_battery_soc", "65", {"device_class": "battery", "unit_of_measurement": "%"}),
        ("sensor.sunsynk_battery_power", "1200", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.sunsynk_battery_temperature", "21.0", {"device_class": "temperature", "unit_of_measurement": "°C"}),
        ("sensor.sunsynk_battery_voltage", "52.4", {"device_class": "voltage", "unit_of_measurement": "V"}),
        ("sensor.sunsynk_total_pv_power", "2800", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.sunsynk_grid_ct_power", "300", {"device_class": "power", "unit_of_measurement": "W"}),
        ("sensor.sunsynk_load_power", "1900", {"device_class": "power", "unit_of_measurement": "W"}),
        ("switch.sunsynk_use_timer", "on", {}),
        ("switch.sunsynk_prog1_charge", "off", {}),
        ("number.sunsynk_prog1_capacity", "20", {"unit_of_measurement": "%", "min": 10, "max": 100}),
        ("switch.sunsynk_solar_sell", "off", {}),
        ("number.sunsynk_max_sell_power", "3600", {"unit_of_measurement": "W", "min": 0, "max": 5000}),
        ("number.sunsynk_battery_max_grid_charge_current", "60", {"unit_of_measurement": "A", "min": 0, "max": 100}),
        ("number.sunsynk_battery_max_discharge_current", "100", {"unit_of_measurement": "A", "min": 0, "max": 100}),
        ("select.sunsynk_prog1_time", "01:00", {"options": ["00:00", "01:00", "05:00", "23:55"]}),
        ("select.sunsynk_prog2_time", "05:00", {"options": ["00:00", "01:00", "05:00", "23:55"]}),
    ]
    for eid, val, attrs in ss_ents:
        fake_hass.states.set(eid, val, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid,
            platform="mqtt",
            device_id="ss_1",
            device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_SUNSYNK
    disc = get_inverter_adapter(INVERTER_BACKEND_SUNSYNK).discover(fake_hass)
    assert disc[CONF_BATTERY_SOC] == "sensor.sunsynk_battery_soc"
    assert disc[CONF_BATTERY_POWER] == "sensor.sunsynk_battery_power"
    assert disc[CONF_BATTERY_TEMP] == "sensor.sunsynk_battery_temperature"
    assert disc[CONF_BATTERY_VOLTAGE_ENTITY] == "sensor.sunsynk_battery_voltage"
    assert disc[CONF_PV_POWER] == "sensor.sunsynk_total_pv_power"
    assert disc[CONF_GRID_POWER] == "sensor.sunsynk_grid_ct_power"
    assert disc[CONF_HOME_POWER] == "sensor.sunsynk_load_power"
    assert disc[CONF_SUNSYNK_USE_TIMER_ENTITY] == "switch.sunsynk_use_timer"
    assert disc[CONF_SUNSYNK_PROG1_CHARGE_ENTITY] == "switch.sunsynk_prog1_charge"
    assert disc[CONF_SUNSYNK_PROG1_SOC_ENTITY] == "number.sunsynk_prog1_capacity"
    assert disc[CONF_SUNSYNK_SOLAR_SELL_ENTITY] == "switch.sunsynk_solar_sell"
    assert disc[CONF_SUNSYNK_MAX_SELL_POWER_ENTITY] == "number.sunsynk_max_sell_power"
    assert disc[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.sunsynk_battery_max_grid_charge_current"
    assert disc[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.sunsynk_battery_max_discharge_current"
    assert disc[CONF_SUNSYNK_PROG1_TIME_ENTITY] == "select.sunsynk_prog1_time"
    assert disc[CONF_SUNSYNK_PROG2_TIME_ENTITY] == "select.sunsynk_prog2_time"

    # Deye on Solarman auto-detects specifically as INVERTER_BACKEND_DEYE!
    reg.entities.clear()
    dev_reg.devices.clear()
    dev_reg.devices["deye_1"] = _dev("deye_1", manufacturer="Deye", model="SUN-8K-SG01LP1", name="Deye 8kW")
    fake_hass.states.set("sensor.deye_battery_soc", "70", {"device_class": "battery"})
    reg.entities["sensor.deye_battery_soc"] = er.RegistryEntry(
        entity_id="sensor.deye_battery_soc", platform="solarman", device_id="deye_1", device_class="battery"
    )
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_DEYE


@pytest.mark.asyncio
async def test_sunsynk_deye_force_charge_export_pv_safe_hold_and_safe_park_restore(
    fake_hass: Any,
) -> None:
    """Sunsynk/Deye opens 24h Prog1, scales kW to DC Amps/Watts, uses PV-safe Hold, and restores original ToU on SAFE_PARK."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.sunsynk_deye import SunsynkInverterAdapter
    from custom_components.gridiq.const import (
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
        CONF_SUNSYNK_PROG1_SOC_ENTITY,
        CONF_SUNSYNK_PROG1_TIME_ENTITY,
        CONF_SUNSYNK_PROG2_TIME_ENTITY,
        CONF_SUNSYNK_SOLAR_SELL_ENTITY,
        CONF_SUNSYNK_USE_TIMER_ENTITY,
    )

    fake_hass.states.set("sensor.batt_v", "52.0", {"unit_of_measurement": "V"})
    fake_hass.states.set("switch.use_timer", "off")
    fake_hass.states.set("switch.prog1_charge", "off")
    fake_hass.states.set("number.prog1_soc", "20", {"unit_of_measurement": "%", "min": 10, "max": 100})
    fake_hass.states.set("switch.solar_sell", "off")
    fake_hass.states.set("number.max_sell", "2000", {"unit_of_measurement": "W", "min": 0, "max": 5000})
    fake_hass.states.set("number.chg_a", "40", {"unit_of_measurement": "A", "min": 0, "max": 100})
    fake_hass.states.set("number.dis_a", "100", {"unit_of_measurement": "A", "min": 0, "max": 100})
    fake_hass.states.set("select.prog1_time", "01:00", {"options": ["00:00", "01:00", "05:00", "23:55"]})
    fake_hass.states.set("select.prog2_time", "05:00", {"options": ["00:00", "01:00", "05:00", "23:55"]})

    cfg = {
        CONF_BATTERY_VOLTAGE_ENTITY: "sensor.batt_v",
        CONF_SUNSYNK_USE_TIMER_ENTITY: "switch.use_timer",
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY: "switch.prog1_charge",
        CONF_SUNSYNK_PROG1_SOC_ENTITY: "number.prog1_soc",
        CONF_SUNSYNK_SOLAR_SELL_ENTITY: "switch.solar_sell",
        CONF_SUNSYNK_MAX_SELL_POWER_ENTITY: "number.max_sell",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.chg_a",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.dis_a",
        CONF_SUNSYNK_PROG1_TIME_ENTITY: "select.prog1_time",
        CONF_SUNSYNK_PROG2_TIME_ENTITY: "select.prog2_time",
    }
    adapter = SunsynkInverterAdapter()

    # 1. FORCE_CHARGE (2.6 kW @ 52V -> 50A, Prog1 00:00-23:55, Use Timer ON, Prog1 SoC 95%, Grid Charge ON)
    out_c = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=2.6, target_soc_pct=95.0)
    )
    assert out_c.applied is True
    assert ("select", "select_option", {"entity_id": "select.prog1_time", "option": "00:00"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.prog2_time", "option": "23:55"}) in fake_hass.services.calls
    assert ("switch", "turn_on", {"entity_id": "switch.use_timer"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.chg_a", "value": 50.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.prog1_soc", "value": 95.0}) in fake_hass.services.calls
    assert ("switch", "turn_on", {"entity_id": "switch.prog1_charge"}) in fake_hass.services.calls

    # 2. HOLD_BATTERY -> Grid Charge OFF + Discharge Current Limit = 0A (PV-safe!)
    fake_hass.states.set("switch.prog1_charge", "on")
    fake_hass.services.calls.clear()
    out_h = await adapter.async_execute_intent(fake_hass, cfg, InverterIntent(intent=InverterIntentType.HOLD_BATTERY))
    assert out_h.applied is True
    assert ("switch", "turn_off", {"entity_id": "switch.prog1_charge"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.dis_a", "value": 0.0}) in fake_hass.services.calls

    # 3. FORCE_EXPORT (3.9 kW @ 52V -> 75A, Solar Sell ON, Max Sell 3900W, Prog1 SoC 15%)
    fake_hass.states.set("switch.prog1_charge", "off")
    fake_hass.states.set("number.dis_a", "0", {"unit_of_measurement": "A", "min": 0, "max": 100})
    fake_hass.services.calls.clear()
    out_e = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=3.9, target_soc_pct=15.0)
    )
    assert out_e.applied is True
    assert ("switch", "turn_on", {"entity_id": "switch.solar_sell"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.max_sell", "value": 3900.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.dis_a", "value": 75.0}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.prog1_soc", "value": 15.0}) in fake_hass.services.calls

    # 4. SAFE_PARK restores original ToU times (01:00 / 05:00), Use Timer OFF, Solar Sell OFF, Max Sell 2000W!
    fake_hass.states.set("switch.use_timer", "on")
    fake_hass.states.set("switch.solar_sell", "on")
    fake_hass.states.set("number.max_sell", "3900", {"unit_of_measurement": "W", "min": 0, "max": 5000})
    fake_hass.states.set("select.prog1_time", "00:00", {"options": ["00:00", "01:00", "05:00", "23:55"]})
    fake_hass.states.set("select.prog2_time", "23:55", {"options": ["00:00", "01:00", "05:00", "23:55"]})
    fake_hass.services.calls.clear()
    out_p = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SAFE_PARK, target_soc_pct=20.0, restore_discharge_limit=100.0)
    )
    assert out_p.applied is True
    assert ("select", "select_option", {"entity_id": "select.prog1_time", "option": "01:00"}) in fake_hass.services.calls
    assert ("select", "select_option", {"entity_id": "select.prog2_time", "option": "05:00"}) in fake_hass.services.calls
    assert ("switch", "turn_off", {"entity_id": "switch.use_timer"}) in fake_hass.services.calls
    assert ("switch", "turn_off", {"entity_id": "switch.solar_sell"}) in fake_hass.services.calls
    assert ("number", "set_value", {"entity_id": "number.max_sell", "value": 2000.0}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_sunsynk_self_use_restores_zeroed_discharge_limit_after_hold(
    fake_hass: Any,
) -> None:
    """Returning from HOLD_BATTERY to SELF_USE restores discharge current limit back to rated max."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.sunsynk_deye import DeyeInverterAdapter
    from custom_components.gridiq.const import (
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    )

    fake_hass.states.set("switch.prog1_charge", "off")
    fake_hass.states.set("number.dis_a", "0", {"unit_of_measurement": "A", "min": 0, "max": 120})
    cfg = {
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY: "switch.prog1_charge",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.dis_a",
    }
    out = await DeyeInverterAdapter().async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SELF_USE)
    )
    assert out.applied is True
    assert ("number", "set_value", {"entity_id": "number.dis_a", "value": 120.0}) in fake_hass.services.calls


def test_sunsynk_deye_select_based_prog1_charge_and_advisory_fallback(
    fake_hass: Any,
) -> None:
    """Sunsynk/Deye handles select-based prog1_charge ('Allow Grid'/'No Grid') and degrades safely when read-only."""
    from custom_components.gridiq.adapters.inverters.sunsynk_deye import DeyeInverterAdapter

    adapter = DeyeInverterAdapter()
    ro_caps = adapter.effective_capabilities({})
    assert ro_caps.supports_direct_charge_kw is False
    assert ro_caps.supports_direct_export_kw is False
    assert ro_caps.supports_hold_mode is False


@pytest.mark.asyncio
async def test_sunsynk_deye_select_allow_grid_option_matching(fake_hass: Any) -> None:
    """Select-type prog1_charge (e.g. Solar Assistant 'Allow Grid' / 'No Grid') resolves accurately."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.sunsynk_deye import SunsynkInverterAdapter
    from custom_components.gridiq.const import CONF_SUNSYNK_PROG1_CHARGE_ENTITY

    fake_hass.states.set("select.prog1_charge", "No Grid", {"options": ["No Grid", "Allow Grid", "Allow Gen"]})
    cfg = {CONF_SUNSYNK_PROG1_CHARGE_ENTITY: "select.prog1_charge"}
    out = await SunsynkInverterAdapter().async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE)
    )
    assert out.applied is True
    assert ("select", "select_option", {"entity_id": "select.prog1_charge", "option": "Allow Grid"}) in fake_hass.services.calls


def test_sunsynk_deye_config_flow_conflict_monitor_and_commissioning_wiring() -> None:
    """Config flow renders Sunsynk/Deye ToU fields; Conflict Monitor & Commissioning fingerprint include them."""
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
        CONF_SUNSYNK_PROG1_SOC_ENTITY,
        CONF_SUNSYNK_SOLAR_SELL_ENTITY,
        CONF_SUNSYNK_USE_TIMER_ENTITY,
        INVERTER_BACKEND_DEYE,
        INVERTER_BACKEND_SUNSYNK,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    for backend in (INVERTER_BACKEND_SUNSYNK, INVERTER_BACKEND_DEYE):
        keys = {
            k.schema if hasattr(k, "schema") else k
            for k in _unified_inverter_schema({CONF_INVERTER_BACKEND: backend}, is_options=True).schema
        }
        assert CONF_SUNSYNK_USE_TIMER_ENTITY in keys
        assert CONF_SUNSYNK_PROG1_CHARGE_ENTITY in keys
        assert CONF_SUNSYNK_PROG1_SOC_ENTITY in keys
        assert CONF_SUNSYNK_SOLAR_SELL_ENTITY in keys
        assert CONF_SUNSYNK_MAX_SELL_POWER_ENTITY in keys

    watched = {spec[0] for spec in _WATCH_SPECS}
    assert CONF_SUNSYNK_USE_TIMER_ENTITY in watched
    assert CONF_SUNSYNK_PROG1_CHARGE_ENTITY in watched
    assert CONF_SUNSYNK_SOLAR_SELL_ENTITY in watched


def test_beta32_docs_cover_individual_brands_and_sunsynk_deye() -> None:
    """Verify HARDWARE_GUIDE.md, README.md, USER_GUIDE.md, and QUICK_START.md cover split brands + Sunsynk & Deye."""
    root_dir = Path(__file__).resolve().parents[1]
    hw_txt = (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    qs_txt = (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")

    for brand in ("SolaX", "Solis", "Growatt", "Sofar", "Sunsynk", "Deye"):
        assert brand in hw_txt, f"Missing {brand} in HARDWARE_GUIDE.md"
        assert brand in rm_txt, f"Missing {brand} in README.md"
        assert brand in ug_txt, f"Missing {brand} in USER_GUIDE.md"
        assert brand in qs_txt, f"Missing {brand} in QUICK_START.md"


# =============================================================================
# 40. V0.8.0-BETA.33: HEAT PUMP EN 14511 COP AUDIT, PROVENANCE & LABEL CLARITY
# =============================================================================


def test_all_heatpump_cop_matrices_are_strictly_monotonic_and_have_en14511_provenance() -> None:
    """Every heat pump profile has datasheet provenance, monotonic COP/EER grids, and audited EN 14511 anchors."""
    from custom_components.gridiq.engines.heatpump_profiles import (
        EER_FLOW_KEYS,
        EER_OAT_KEYS,
        FLOW_KEYS,
        HEATPUMP_PROFILES,
        OAT_KEYS,
        get_profile_cop,
        get_profile_eer,
        get_profile_summary,
    )

    for name, prof in HEATPUMP_PROFILES.items():
        assert prof.model_code, f"{name} missing model_code"
        assert prof.data_source, f"{name} missing data_source"
        assert prof.en14511_anchors, f"{name} missing en14511_anchors"

        # Higher outdoor temp -> higher or equal COP at every flow temp
        for flow in FLOW_KEYS:
            vals = [prof.cop_table[oat][flow] for oat in OAT_KEYS]
            assert vals == sorted(vals), f"{name} non-monotonic across OAT at flow {flow}: {vals}"

        # Higher flow temp -> lower or equal COP at every outdoor temp
        for oat in OAT_KEYS:
            vals = [prof.cop_table[oat][flow] for flow in FLOW_KEYS]
            assert vals == sorted(vals, reverse=True), f"{name} non-monotonic across flow at OAT {oat}: {vals}"

        # Cooling EER: warmer outdoor air -> lower EER; warmer chilled water -> higher EER
        for c_flow in EER_FLOW_KEYS:
            vals = [prof.eer_table[oat][c_flow] for oat in EER_OAT_KEYS]
            assert vals == sorted(vals, reverse=True), f"{name} EER non-monotonic across OAT at {c_flow}: {vals}"

        summ = get_profile_summary(name)
        assert summ["data_source"] == prof.data_source
        assert summ["model_code"] == prof.model_code
        assert summ["en14511_anchors"] == prof.en14511_anchors

    # Exact audited EN 14511 manufacturer anchor spot-checks
    assert get_profile_cop(HEATPUMP_PROFILES["Vaillant aroTHERM plus 7kW"], -7.0, 35.0) == pytest.approx(2.80, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Vaillant aroTHERM plus 7kW"], 7.0, 55.0) == pytest.approx(2.90, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Vaillant aroTHERM plus 7kW"], -7.0, 55.0) == pytest.approx(2.00, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Mitsubishi Ecodan 8.5kW (R32)"], -7.0, 35.0) == pytest.approx(2.60, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Mitsubishi Ecodan 11.2kW (R32)"], -7.0, 35.0) == pytest.approx(3.00, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Daikin Altherma 3 8kW (R32)"], 7.0, 35.0) == pytest.approx(4.60, abs=0.01)
    assert get_profile_eer(HEATPUMP_PROFILES["Daikin Altherma 3 8kW (R32)"], 35.0, 7.0) == pytest.approx(3.14, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Grant Aerona³ 10kW (R32)"], 7.0, 35.0) == pytest.approx(5.28, abs=0.01)
    assert get_profile_cop(HEATPUMP_PROFILES["Grant Aerona³ 10kW (R32)"], 7.0, 55.0) == pytest.approx(3.12, abs=0.01)


def test_heatpump_backend_vs_cop_profile_labels_are_explicitly_clarified() -> None:
    """Backend display names & translation labels clearly distinguish Control Integration from COP Profile."""
    from custom_components.gridiq.adapters.registry import get_heatpump_select_options
    from custom_components.gridiq.const import HEATPUMP_BACKEND_GENERIC, HEATPUMP_BACKEND_VAILLANT_EBUSD

    opts = {o["value"]: o["label"] for o in get_heatpump_select_options()}
    assert "MELCloud" in opts[HEATPUMP_BACKEND_GENERIC]
    assert "Daikin" in opts[HEATPUMP_BACKEND_GENERIC]
    assert "Direct Local" in opts[HEATPUMP_BACKEND_VAILLANT_EBUSD]

    import json
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    en = json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    for sec in ("config", "options"):
        th_step = en[sec]["step"]["thermal"]
        assert "Control Integration" in th_step["data"]["heatpump_backend"]
        assert "COP Performance Profile" in th_step["data"]["heatpump_model"]
        assert "ANY Control Integration" in th_step["data_description"]["heatpump_model"]


def test_thermal_card_and_engine_surface_cop_data_source_provenance() -> None:
    """Verify thermal_engine & gridiq-thermal-card.js expose EN 14511 data source & anchors."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    te_txt = (cc_dir / "engines" / "thermal_engine.py").read_text(encoding="utf-8")
    tc_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")

    assert "cop_data_source" in te_txt
    assert "cop_en14511_anchors" in te_txt
    assert "cop_data_source" in tc_txt
    assert "EN 14511 PROFILE SPECS" in tc_txt
    assert "COP Performance Profile" in tc_txt


def test_hardware_guide_documents_all_heatpump_en14511_cop_sources() -> None:
    """Verify docs/HARDWARE_GUIDE.md includes Section 4 Heat Pump EN 14511 COP Data Sources table."""
    root_dir = Path(__file__).resolve().parents[1]
    hw_txt = (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "EN 14511 COP Data Sources" in hw_txt
    for code in ("VWL 55/6", "VWL 75/6", "VWL 105/6", "VWL 125/6", "PUZ-WM85VAA", "PUZ-WM112VAA", "ERGA08EAV3A", "AE080BXYDEG/EU", "HPID10R32"):
        assert code in hw_txt, f"Missing model code {code} in HARDWARE_GUIDE.md"


# =============================================================================
# 41. V0.8.0-BETA.34: BRAND-AGNOSTIC 4-TIER PHASEASSIST, INTERLOCK & ALERTS
# =============================================================================


def test_phase_assist_engine_is_completely_brand_agnostic() -> None:
    """Verify phase_assist.py, dispatcher.py, and ev_engine.py contain zero inverter brand IDs."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    for rel in ("engines/phase_assist.py", "engines/dispatcher.py", "engines/ev_engine.py"):
        txt = (cc_dir / rel).read_text(encoding="utf-8")
        assert "INVERTER_BACKEND_" not in txt, f"Brand ID leak in {rel}"


def test_phase_assist_3phase_taycan_22kw_battery_20kw_house_5kw_across_100a_80a_60a_fuses(
    fake_hass: Any,
) -> None:
    """Verify exact 3-phase math (22kW EV + 20kW batt + 5kW house on L1) on 100A, 80A, and 60A fuses."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.const import CONF_PHASE_MODE, PHASE_THREE
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist

    caps = InverterCapabilities(supports_direct_charge_kw=True, supports_three_phase=True)
    tel = InverterTelemetry(
        battery_soc_pct=40.0,
        battery_power_kw=19.2,
        pv_power_kw=0.0,
        grid_power_kw=47.0,
        home_power_kw=27.0,
        grid_phases_kw={"L1": 19.0, "L2": 14.0, "L3": 14.0},
        load_phases_kw={"L1": 12.33, "L2": 7.33, "L3": 7.33},
    )

    coord100 = _make_coordinator(fake_hass, {CONF_PHASE_MODE: PHASE_THREE})
    coord100.controls["main_fuse_amps"] = 100.0
    coord100.controls["phase_assist_margin_pct"] = 90.0
    pg100 = evaluate_phase_assist(coord100, tel, caps=caps, ev_power_kw=22.0, max_charge_rate_kw=20.0, mono_now=100.0)
    assert pg100.tier1_battery_throttled is False
    assert pg100.tier1_battery_pause is False
    assert pg100.max_allowed_batt_charge_kw == pytest.approx(25.1, abs=0.2)

    coord80 = _make_coordinator(fake_hass, {CONF_PHASE_MODE: PHASE_THREE})
    coord80.controls["main_fuse_amps"] = 80.0
    coord80.controls["phase_assist_margin_pct"] = 90.0
    pg80 = evaluate_phase_assist(coord80, tel, caps=caps, ev_power_kw=22.0, max_charge_rate_kw=20.0, mono_now=100.0)
    assert pg80.tier1_battery_throttled is True
    assert pg80.tier1_battery_pause is False
    assert pg80.max_allowed_batt_charge_kw == pytest.approx(12.68, abs=0.25)

    coord60 = _make_coordinator(fake_hass, {CONF_PHASE_MODE: PHASE_THREE})
    coord60.controls["main_fuse_amps"] = 60.0
    coord60.controls["phase_assist_margin_pct"] = 90.0
    pg60 = evaluate_phase_assist(coord60, tel, caps=caps, ev_power_kw=22.0, max_charge_rate_kw=20.0, mono_now=100.0)
    assert pg60.tier1_battery_pause is True
    assert pg60.max_allowed_batt_charge_kw == 0.0


def test_phase_assist_anti_oscillation_excludes_dc_solar_and_respects_single_phase_inverter_on_3p_house(
    fake_hass: Any,
) -> None:
    """DC solar battery charging is NOT subtracted from grid import, and 1P inverter on 3P supply uses N_inv=1."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.const import CONF_INVERTER_PHASE_COUNT, CONF_PHASE_MODE, PHASE_THREE
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist

    caps = InverterCapabilities(supports_direct_charge_kw=True)
    coord = _make_coordinator(
        fake_hass,
        {CONF_PHASE_MODE: PHASE_THREE, CONF_INVERTER_PHASE_COUNT: "1"},
    )
    coord.controls["main_fuse_amps"] = 60.0
    tel = InverterTelemetry(
        battery_soc_pct=50.0,
        battery_power_kw=4.0,
        pv_power_kw=4.0,
        grid_power_kw=12.0,
        grid_phases_kw={"L1": 10.0, "L2": 1.0, "L3": 1.0},
    )
    pg = evaluate_phase_assist(coord, tel, caps=caps, max_charge_rate_kw=5.0, mono_now=100.0)
    assert pg.inverter_phase_count == 1
    assert pg.batt_grid_ac_kw == pytest.approx(0.0, abs=0.05)
    assert pg.max_allowed_batt_charge_kw == pytest.approx(2.42, abs=0.05)


def test_phase_assist_charge_clamp_routes_grid_setpoint_vs_direct_battery_and_never_emits_zero_kw(
    fake_hass: Any,
) -> None:
    """apply_phase_assist_to_charge_kw respects grid_setpoint_includes_house_load and blocks < 0.4 kW FORCE_CHARGE."""
    from custom_components.gridiq.adapters.base import InverterCapabilities
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState, apply_phase_assist_to_charge_kw

    caps_direct = InverterCapabilities(grid_setpoint_includes_house_load=False)
    caps_gridsp = InverterCapabilities(grid_setpoint_includes_house_load=True)

    pg_cap = PhaseAssistState(enabled=True, max_allowed_batt_charge_kw=3.2, tier1_battery_throttled=True)
    ok_d, kw_d, th_d = apply_phase_assist_to_charge_kw(
        pg_cap, desired_batt_ac_kw=6.0, non_batt_total_kw=8.0, caps=caps_direct
    )
    assert ok_d is True and th_d is True and kw_d == pytest.approx(3.2, abs=0.01)

    ok_g, kw_g, th_g = apply_phase_assist_to_charge_kw(
        pg_cap, desired_batt_ac_kw=6.0, non_batt_total_kw=8.0, caps=caps_gridsp
    )
    assert ok_g is True and th_g is True and kw_g == pytest.approx(11.2, abs=0.01)

    pg_zero = PhaseAssistState(enabled=True, max_allowed_batt_charge_kw=0.0, tier1_battery_pause=True)
    ok_z, _, _ = apply_phase_assist_to_charge_kw(
        pg_zero, desired_batt_ac_kw=5.0, non_batt_total_kw=12.5, caps=caps_direct
    )
    assert ok_z is False


def test_phase_assist_tier2_ev_budget_and_inline_passthrough_limit(
    fake_hass: Any,
) -> None:
    """Optional inline pass-through limit (e.g. 50A) independently caps AC-Out EV amps even on a 100A street fuse."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.const import CONF_EV_WIRING_POSITION, EV_WIRING_AC_OUT
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist

    coord = _make_coordinator(fake_hass, {CONF_EV_WIRING_POSITION: EV_WIRING_AC_OUT})
    coord.controls["main_fuse_amps"] = 100.0
    coord.controls["inverter_passthrough_amps"] = 50.0
    coord.controls["phase_assist_margin_pct"] = 90.0

    tel = InverterTelemetry(grid_power_kw=13.0, home_power_kw=13.0)
    pg = evaluate_phase_assist(
        coord,
        tel,
        caps=InverterCapabilities(),
        ev_power_kw=7.0,
        ev_phase_map={"L1": 7.0},
        mono_now=100.0,
    )
    assert pg.over_passthrough_soft_limit is True
    assert pg.tier2_ev_max_amps is not None
    assert 17 <= pg.tier2_ev_max_amps <= 19


def test_phase_assist_tier3_peak_shaving_hysteresis_and_asymmetric_flash_cooldown(
    fake_hass: Any,
) -> None:
    """Tier 3 engages over soft limit and clears only below 92%; ramp-up respects 45s EEPROM cooldown."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist

    coord = _make_coordinator(fake_hass, {})
    coord.controls["main_fuse_amps"] = 60.0
    caps = InverterCapabilities(supports_direct_charge_kw=True)

    pg1 = evaluate_phase_assist(
        coord, InverterTelemetry(grid_power_kw=13.2), caps=caps, current_soc_pct=50.0, hw_min_soc_pct=10.0, mono_now=100.0
    )
    assert pg1.tier3_peak_shave_active is True
    assert pg1.active_tier == 3

    pg2 = evaluate_phase_assist(
        coord, InverterTelemetry(grid_power_kw=11.9), caps=caps, current_soc_pct=50.0, hw_min_soc_pct=10.0, mono_now=110.0
    )
    assert pg2.tier3_peak_shave_active is True

    pg3 = evaluate_phase_assist(
        coord, InverterTelemetry(grid_power_kw=9.0), caps=caps, current_soc_pct=50.0, hw_min_soc_pct=10.0, mono_now=115.0
    )
    assert pg3.tier3_peak_shave_active is False
    assert pg3.max_allowed_batt_charge_kw == 0.0

    pg4 = evaluate_phase_assist(
        coord, InverterTelemetry(grid_power_kw=9.0), caps=caps, current_soc_pct=50.0, hw_min_soc_pct=10.0, mono_now=160.0
    )
    assert pg4.max_allowed_batt_charge_kw == pytest.approx(3.42, abs=0.05)


@pytest.mark.asyncio
async def test_phase_assist_tier4_sustained_overload_alert_cooldown_and_resolved_notice(
    fake_hass: Any,
) -> None:
    """Tier 4 fires after >=30s sustained overload, honours 15m cooldown, and sends Resolved notice when clear."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.engines.phase_assist import async_evaluate_tier4_alert, evaluate_phase_assist

    fake_hass.services.set_available("persistent_notification", "create", True)
    coord = _make_coordinator(fake_hass, {})
    coord.controls["main_fuse_amps"] = 60.0
    coord.controls["phase_assist_alerts"] = True
    caps = InverterCapabilities()

    pg0 = evaluate_phase_assist(coord, InverterTelemetry(grid_power_kw=14.0), caps=caps, mono_now=100.0)
    assert await async_evaluate_tier4_alert(coord, pg0, mono_now=100.0) is False
    assert fake_hass.services.calls == []

    pg1 = evaluate_phase_assist(coord, InverterTelemetry(grid_power_kw=14.0), caps=caps, mono_now=135.0)
    assert await async_evaluate_tier4_alert(coord, pg1, mono_now=135.0) is True
    assert len(fake_hass.services.calls) == 1
    assert "Sustained Overload" in fake_hass.services.calls[0][2]["title"]

    pg2 = evaluate_phase_assist(coord, InverterTelemetry(grid_power_kw=14.0), caps=caps, mono_now=200.0)
    await async_evaluate_tier4_alert(coord, pg2, mono_now=200.0)
    assert len(fake_hass.services.calls) == 1

    pg3 = evaluate_phase_assist(coord, InverterTelemetry(grid_power_kw=8.0), caps=caps, mono_now=220.0)
    await async_evaluate_tier4_alert(coord, pg3, mono_now=220.0)
    assert len(fake_hass.services.calls) == 2
    assert "Back Within Safe Margin" in fake_hass.services.calls[1][2]["title"]


def test_islanded_ev_interlock_three_cases_preserve_8s_plugin_handshake() -> None:
    """Verify all 3 Islanded EV Interlock cases: handshake allowed w/ headroom, deferred w/o headroom, real EV paused."""
    from custom_components.gridiq.engines.phase_assist import evaluate_islanded_ev_interlock

    c1 = evaluate_islanded_ev_interlock(
        is_islanded=True,
        offgrid_limit_kw=7.0,
        max_load_phase_kw=3.0,
        ev_power_kw=0.0,
        should_charge=False,
        handshake_active=False,
        handshake_eligible=True,
        handshake_low_amps=6,
    )
    assert c1["allow_handshake_offgrid"] is True
    assert c1["pause_ev"] is False
    assert c1["defer_handshake"] is False
    assert c1["request_on_grid"] is False

    c2 = evaluate_islanded_ev_interlock(
        is_islanded=True,
        offgrid_limit_kw=7.0,
        max_load_phase_kw=6.2,
        ev_power_kw=0.0,
        should_charge=False,
        handshake_active=False,
        handshake_eligible=True,
        handshake_low_amps=6,
    )
    assert c2["defer_handshake"] is True
    assert c2["request_on_grid"] is True
    assert c2["allow_handshake_offgrid"] is False

    c3 = evaluate_islanded_ev_interlock(
        is_islanded=True,
        offgrid_limit_kw=7.0,
        max_load_phase_kw=5.0,
        ev_power_kw=22.0,
        should_charge=True,
        handshake_active=False,
        handshake_eligible=False,
        handshake_low_amps=6,
    )
    assert c3["pause_ev"] is True
    assert c3["request_on_grid"] is True


def test_islanded_ev_interlock_case1_active_handshake_stays_allowed_without_grid_bounce() -> None:
    """An in-progress 8s 6A handshake (4.14 kW 3P) within off-grid headroom is never cut off by the interlock."""
    from custom_components.gridiq.engines.phase_assist import evaluate_islanded_ev_interlock

    res = evaluate_islanded_ev_interlock(
        is_islanded=True,
        offgrid_limit_kw=7.0,
        max_load_phase_kw=4.4,
        ev_power_kw=4.14,
        should_charge=False,
        handshake_active=True,
        handshake_eligible=False,
        handshake_low_amps=6,
    )
    assert res["allow_handshake_offgrid"] is True
    assert res["pause_ev"] is False
    assert res["request_on_grid"] is False


def test_phase_assist_entities_config_flow_frontend_and_docs_wiring(fake_hass: Any) -> None:
    """Verify PhaseAssist entities, island-mode capability gating, Config Flow, frontend UI, and HARDWARE_GUIDE."""
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_INVERTER_BACKEND,
        CONF_INVERTER_OFFGRID_LIMIT_KW,
        CONF_INVERTER_PASSTHROUGH_AMPS,
        CONF_MAIN_FUSE_AMPS,
        INVERTER_BACKEND_SOLAX_MODBUS,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.number import NUMBERS
    from custom_components.gridiq.sensor import SENSORS
    from custom_components.gridiq.switch import SWITCHES

    num_map = {d.key: d for d in NUMBERS}
    assert "main_fuse_amps" in num_map and num_map["main_fuse_amps"].requires_island_mode is False
    assert "phase_assist_margin_pct" in num_map
    assert "inverter_passthrough_amps" in num_map
    assert "inverter_offgrid_limit_kw" in num_map and num_map["inverter_offgrid_limit_kw"].requires_island_mode is True
    assert any(d.key == "phase_assist_status" for d in SENSORS)
    assert any(d.key == "phase_assist_alerts" for d in SWITCHES)

    sx_keys = {
        k.schema if hasattr(k, "schema") else k
        for k in _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS}, is_options=True).schema
    }
    assert CONF_MAIN_FUSE_AMPS in sx_keys
    assert CONF_INVERTER_PASSTHROUGH_AMPS in sx_keys
    assert CONF_INVERTER_OFFGRID_LIMIT_KW not in sx_keys

    vg_keys = {
        k.schema if hasattr(k, "schema") else k
        for k in _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX}, is_options=True).schema
    }
    assert CONF_INVERTER_OFFGRID_LIMIT_KW in vg_keys

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    assert "main_fuse_amps" in (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "fmt === 'fuseamps'" in (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    assert 'Whole-Home Main Fuse "PhaseAssist"' in (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_on_grid_manual_charge_not_falsely_blocked_by_legacy_7kw_limit_on_100a_supply(
    fake_hass: Any,
) -> None:
    """With PhaseAssist at 100A (or Off), a 12.3 kW AC load no longer triggers the legacy hardcoded 7 kW charge pause."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER_L1,
        CONF_GRID_POWER_L2,
        CONF_GRID_POWER_L3,
        CONF_INVERTER_BACKEND,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        CONF_WORK_MODE_ENTITY,
        INVERTER_BACKEND_SOLAX_MODBUS,
        PHASE_THREE,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch

    fake_hass.states.set("sensor.soc", "40")
    fake_hass.states.set("sensor.bp", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g1", "12330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g2", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g3", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l1", "12330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l2", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l3", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("select.wm", "Self Use", {"options": ["Self Use", "Force Time Use", "Back Up Mode"]})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_SOLAX_MODBUS,
            CONF_PHASE_MODE: PHASE_THREE,
            CONF_BATTERY_SOC: "sensor.soc",
            CONF_BATTERY_POWER: "sensor.bp",
            CONF_GRID_POWER_L1: "sensor.g1",
            CONF_GRID_POWER_L2: "sensor.g2",
            CONF_GRID_POWER_L3: "sensor.g3",
            CONF_PHASE_L1: "sensor.l1",
            CONF_PHASE_L2: "sensor.l2",
            CONF_PHASE_L3: "sensor.l3",
            CONF_WORK_MODE_ENTITY: "select.wm",
        },
    )
    coord.storage.data["shadow_mode_bypass_confirmed"] = True
    coord.controls["ess_mode"] = "Force Charge"
    coord.controls["main_fuse_amps"] = 100.0
    coord.controls["max_charge_rate"] = 20.0

    await async_execute_dispatch(coord)
    assert coord.data["target_export_attrs"]["export_mode"] == "Manual Force Charge"
    assert ("select", "select_option", {"entity_id": "select.wm", "option": "Force Time Use"}) in fake_hass.services.calls


def test_phase_assist_binary_inverter_pauses_cleanly_when_headroom_below_rated_charge(
    fake_hass: Any,
) -> None:
    """Inverters without continuous charge-rate control (supports_direct_charge_kw=False) pause cleanly when headroom < rated."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist

    coord = _make_coordinator(fake_hass, {})
    coord.controls["main_fuse_amps"] = 60.0
    caps_bin = InverterCapabilities(supports_direct_charge_kw=False)
    pg = evaluate_phase_assist(
        coord, InverterTelemetry(grid_power_kw=10.0), caps=caps_bin, max_charge_rate_kw=5.0, mono_now=100.0
    )
    assert pg.tier1_battery_pause is True
    assert pg.max_allowed_batt_charge_kw == 0.0


def test_phase_assist_detect_inverter_model_hint_reads_device_registry_safely(
    fake_hass: Any,
    monkeypatch: Any,
) -> None:
    """detect_inverter_model_hint returns a plain-English Device Registry hint when available and empty string otherwise."""
    from types import SimpleNamespace
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.gridiq.const import CONF_BATTERY_SOC
    from custom_components.gridiq.engines.phase_assist import detect_inverter_model_hint

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    reg.entities["sensor.batt_soc"] = er.RegistryEntry(entity_id="sensor.batt_soc", platform="mqtt", device_id="inv_dev")

    class _DevReg:
        def async_get(self, dev_id: str) -> Any:
            if dev_id == "inv_dev":
                return SimpleNamespace(manufacturer="Victron Energy", model="MultiPlus-II 48/10000/140-100")
            return None

    monkeypatch.setattr(dr, "async_get", lambda _h: _DevReg())
    hint = detect_inverter_model_hint(fake_hass, {CONF_BATTERY_SOC: "sensor.batt_soc"})
    assert "MultiPlus-II 48/10000" in hint
    assert detect_inverter_model_hint(fake_hass, {}) == ""


# =============================================================================
# 42. V0.8.0-BETA.35: POWER-CONFIRMED EV HANDSHAKE, PHASEASSIST SYNC & PILL FIX
# =============================================================================


@pytest.mark.asyncio
async def test_power_confirmed_ev_handshake_waits_for_tesla_wake_forces_switch_and_restores_amps(
    fake_hass: Any,
) -> None:
    """Hardened handshake bypasses cooldown, forces switch ON even if cached ON, waits for >=0.3kW flow, holds, then stops & restores."""
    from custom_components.gridiq.const import (
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_plugin_handshake

    # Switch ALREADY cached "on" in HA (previously caused no-op!) and power starts at 0 W (sleeping Tesla)
    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "on")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
        },
    )

    poll_count = {"n": 0}
    orig_get = fake_hass.states.get

    def _wake_after_two_polls(eid: str) -> Any:
        if eid == "sensor.ev_power":
            poll_count["n"] += 1
            if poll_count["n"] >= 3:
                fake_hass.states.set("sensor.ev_power", "4100", {"unit_of_measurement": "W"})
        return orig_get(eid)

    fake_hass.states.get = _wake_after_two_polls  # type: ignore[method-assign]

    await async_run_plugin_handshake(
        coord,
        low_amps=6,
        restore_amps=32,
        supports_current_modulation=True,
        wake_timeout_s=2.0,
        hold_s=0.05,
        poll_interval_s=0.02,
    )

    # Forced switch.turn_on (even though cached "on"), set 6A, waited for 4.1 kW, then turn_off & restore 32A!
    assert ("number", "set_value", {"entity_id": "number.ev_amps", "value": 6.0}) in fake_hass.services.calls
    assert ("switch", "turn_on", {"entity_id": "switch.ev_charge"}) in fake_hass.services.calls
    assert ("switch", "turn_off", {"entity_id": "switch.ev_charge"}) in fake_hass.services.calls
    assert fake_hass.services.calls[-1] == ("number", "set_value", {"entity_id": "number.ev_amps", "value": 32.0})
    assert coord._ev_runtime["plugin_handshake_result"].startswith("confirmed_power")


@pytest.mark.asyncio
async def test_supplier_smart_ev_handshake_runs_even_when_local_soc_exceeds_gridiq_slider(
    fake_hass: Any,
) -> None:
    """Stale or higher vehicle SoC vs GridIQ's local target slider must NOT block a supplier-smart (IOG) plug-in handshake."""
    from custom_components.gridiq.const import (
        CONF_EV1_CONTROL,
        CONF_EV1_MAX_AMPS,
        CONF_EV1_NAME,
        CONF_EV1_PLUGGED_ENTITY,
        CONF_EV1_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_OFFPEAK_SCHEDULE,
        CONF_SMART_SLOT_SENSOR,
        EV_BACKEND_VICTRON_GX,
        EV_CONTROL_SUPPLIER_SMART,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "off")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set("binary_sensor.tesla_plugged", "on")
    fake_hass.states.set("sensor.tesla_soc", "85")  # Above GridIQ default 80% slider!
    fake_hass.states.set("binary_sensor.iog_slot", "off")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_OFFPEAK_SCHEDULE: "binary_sensor.offpeak_now",
            CONF_EV1_NAME: "Tesla",
            CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
            CONF_EV1_MAX_AMPS: 32,
            CONF_EV1_PLUGGED_ENTITY: "binary_sensor.tesla_plugged",
            CONF_EV1_SOC_ENTITY: "sensor.tesla_soc",
        },
    )
    coord.controls["ev1_target_soc"] = 80.0

    attrs = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    # Clean up spawned background task cleanly
    hs_task = coord._ev_runtime.get("plugin_handshake_task")
    if hs_task is not None:
        if hasattr(hs_task, "cancel"):
            hs_task.cancel()
        elif hasattr(hs_task, "close"):
            hs_task.close()
    assert attrs["plugin_handshake_done"] is True
    assert attrs["plugin_handshake_in_progress"] is True


@pytest.mark.asyncio
async def test_phase_assist_options_flow_edits_sync_to_number_entities_and_override_stale_restore(
    fake_hass: Any,
) -> None:
    """Saving 80A / 95% / 8kW in Options Flow syncs into GridIQNumber entities even when old 0A/90%/7kW were persisted."""
    from custom_components.gridiq.const import (
        CONF_INVERTER_OFFGRID_LIMIT_KW,
        CONF_INVERTER_PASSTHROUGH_AMPS,
        CONF_MAIN_FUSE_AMPS,
        CONF_PHASE_ASSIST_MARGIN_PCT,
    )
    from custom_components.gridiq.number import NUMBERS, GridIQNumber

    # Simulate user had previously persisted defaults (0A / 90% / 7kW) in GridIQStorage,
    # then saved 80A / 95% / 8kW in Options Flow and HA reloaded the entry!
    from custom_components.gridiq.coordinator import GridIQCoordinator
    from custom_components.gridiq.storage import GridIQStorage
    from types import SimpleNamespace

    storage = GridIQStorage(fake_hass)
    storage.set_persisted_control("main_fuse_amps", 0.0)
    storage.set_persisted_control("phase_assist_margin_pct", 90.0)
    storage.set_persisted_control("inverter_offgrid_limit_kw", 7.0)

    entry = SimpleNamespace(
        entry_id="entry_sync",
        data={},
        options={
            CONF_MAIN_FUSE_AMPS: 80.0,
            CONF_PHASE_ASSIST_MARGIN_PCT: 95.0,
            CONF_INVERTER_PASSTHROUGH_AMPS: 0.0,
            CONF_INVERTER_OFFGRID_LIMIT_KW: 8.0,
        },
    )
    coord = GridIQCoordinator(fake_hass, entry, storage)
    assert coord.controls["main_fuse_amps"] == 80.0
    assert coord.controls["phase_assist_margin_pct"] == 95.0
    assert coord.controls["inverter_offgrid_limit_kw"] == 8.0

    # When GridIQNumber restores via async_added_to_hass(), it MUST keep 80 / 95 / 8 (never revert to 0 / 90 / 7)!
    num_map = {d.key: d for d in NUMBERS}
    for key, expected in (
        ("main_fuse_amps", 80.0),
        ("phase_assist_margin_pct", 95.0),
        ("inverter_offgrid_limit_kw", 8.0),
    ):
        ent = GridIQNumber(coord, num_map[key])
        ent.hass = fake_hass
        await ent.async_added_to_hass()
        assert ent.native_value == expected
        assert coord.controls[key] == expected


def test_phase_assist_card_slider_edit_persists_across_restart_when_options_unchanged(
    fake_hass: Any,
) -> None:
    """After Options Flow synced 80A, dragging the card slider to 100A persists across restarts until Options Flow changes again."""
    from types import SimpleNamespace
    from custom_components.gridiq.const import CONF_MAIN_FUSE_AMPS
    from custom_components.gridiq.coordinator import GridIQCoordinator
    from custom_components.gridiq.storage import GridIQStorage

    storage = GridIQStorage(fake_hass)
    entry = SimpleNamespace(entry_id="entry_slider", data={}, options={CONF_MAIN_FUSE_AMPS: 80.0})

    # Boot 1: Options Flow 80A syncs cleanly
    c1 = GridIQCoordinator(fake_hass, entry, storage)
    assert storage.get_persisted_control("main_fuse_amps") == 80.0

    # User drags card slider to 100A
    storage.set_persisted_control("main_fuse_amps", 100.0)

    # Boot 2 (normal HA restart, entry.options still 80A): card slider value 100A is preserved!
    c2 = GridIQCoordinator(fake_hass, entry, storage)
    assert storage.get_persisted_control("main_fuse_amps") == 100.0

    # Boot 3 (user edits Options Flow to 60A): new Options Flow value 60A propagates cleanly!
    entry_edited = SimpleNamespace(entry_id="entry_slider", data={}, options={CONF_MAIN_FUSE_AMPS: 60.0})
    c3 = GridIQCoordinator(fake_hass, entry_edited, storage)
    assert storage.get_persisted_control("main_fuse_amps") == 60.0


def test_hardware_commissioning_pill_shows_full_ev_verification_label_without_truncation() -> None:
    """Verify gridiq-energy-card.js renders full EV verification badge (e.g. '✓ EV Charger Verified (4/4)') instead of bare 'EV ✓'."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "· EV ${evCard.overall === 'verified' ? '✓' : '✕'}" not in ge_txt
    assert "evBadge.startsWith('EV') ? evBadge : `EV ${evBadge}`" in ge_txt
    assert "white-space: normal;" in ge_txt


# =============================================================================
# 43. V0.8.0-BETA.36: UNIFIED PHASEASSIST-ONLY EV OVERLOAD CONTROLLER
# =============================================================================


def test_legacy_ev_phase_limit_kw_removed_from_entities_coordinator_and_frontend() -> None:
    """Verify legacy ev_phase_limit_kw slider/entity is fully removed so PhaseAssist is the sole overload controller."""
    from custom_components.gridiq import _NATIVE_KEY_TO_CARD_KEY
    from custom_components.gridiq.number import NUMBERS

    assert all(d.key != "ev_phase_limit_kw" for d in NUMBERS)
    assert "ev_phase_limit_kw" not in _NATIVE_KEY_TO_CARD_KEY

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    for rel in (
        "coordinator.py",
        "engines/ev_engine.py",
        "frontend/gridiq-base.js",
        "frontend/gridiq-ev-card.js",
    ):
        txt = (cc_dir / rel).read_text(encoding="utf-8")
        assert "ev_phase_limit_kw" not in txt, f"Legacy ev_phase_limit_kw still present in {rel}"
    evc_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "Per-Phase Overload Limit" not in evc_txt
    assert "PhaseAssist EV Throttling Active" in evc_txt
    assert "PhaseAssist soft ceiling:" in evc_txt


@pytest.mark.asyncio
async def test_ev_engine_runs_unthrottled_above_11kw_when_phase_assist_is_off_or_high_fuse(
    fake_hass: Any,
) -> None:
    """With legacy 11 kW EV limit removed, a 32A (7.4 kW/ph) EV + 6 kW/ph house runs unthrottled on 100A PhaseAssist or Off."""
    from custom_components.gridiq.const import (
        CONF_EV1_CONTROL,
        CONF_EV1_MAX_AMPS,
        CONF_EV1_NAME,
        CONF_EV1_PLUGGED_ENTITY,
        CONF_EV1_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_PHASE_MODE,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_EV_WIRING_POSITION,
        CONF_GRID_POWER_L1,
        CONF_GRID_POWER_L2,
        CONF_GRID_POWER_L3,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        CONF_SMART_SLOT_SENSOR,
        EV_BACKEND_VICTRON_GX,
        EV_CONTROL_SUPPLIER_SMART,
        EV_WIRING_AC_OUT,
        PHASE_THREE,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    fake_hass.states.set("sensor.ev_status", "Charging")
    fake_hass.states.set("sensor.ev_power", "22000", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "on")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set("binary_sensor.ev_plugged", "on")
    fake_hass.states.set("sensor.ev_soc", "30")
    fake_hass.states.set("binary_sensor.iog_slot", "on")
    fake_hass.states.set("sensor.g1", "13330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g2", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g3", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l1", "13330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l2", "7330", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l3", "7330", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_PHASE_MODE: PHASE_THREE,
            CONF_EV_PHASE_MODE: PHASE_THREE,
            CONF_EV_WIRING_POSITION: EV_WIRING_AC_OUT,
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
            CONF_GRID_POWER_L1: "sensor.g1",
            CONF_GRID_POWER_L2: "sensor.g2",
            CONF_GRID_POWER_L3: "sensor.g3",
            CONF_PHASE_L1: "sensor.l1",
            CONF_PHASE_L2: "sensor.l2",
            CONF_PHASE_L3: "sensor.l3",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_EV1_NAME: "Taycan",
            CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
            CONF_EV1_MAX_AMPS: 32,
            CONF_EV1_PLUGGED_ENTITY: "binary_sensor.ev_plugged",
            CONF_EV1_SOC_ENTITY: "sensor.ev_soc",
        },
    )
    coord.controls["main_fuse_amps"] = 100.0
    coord.controls["phase_assist_margin_pct"] = 90.0

    attrs = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs["throttled_by_phase_guard"] is False
    assert attrs["target_amps"] == 32
    assert attrs["phase_limit_kw"] == 20.7

    coord.controls["main_fuse_amps"] = 0.0
    attrs_off = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs_off["throttled_by_phase_guard"] is False
    assert attrs_off["target_amps"] == 32
    assert attrs_off["phase_limit_kw"] is None


@pytest.mark.asyncio
async def test_ev_engine_throttles_and_pauses_cleanly_under_phase_assist_tier2(
    fake_hass: Any,
) -> None:
    """When PhaseAssist is armed (e.g. 60A @ 90% = 12.42 kW/ph), EV throttles and pauses strictly via PhaseAssist Tier 2."""
    from custom_components.gridiq.const import (
        CONF_EV1_CONTROL,
        CONF_EV1_MAX_AMPS,
        CONF_EV1_NAME,
        CONF_EV1_PLUGGED_ENTITY,
        CONF_EV1_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_PHASE_MODE,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_EV_WIRING_POSITION,
        CONF_GRID_POWER_L1,
        CONF_GRID_POWER_L2,
        CONF_GRID_POWER_L3,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        CONF_SMART_SLOT_SENSOR,
        EV_BACKEND_VICTRON_GX,
        EV_CONTROL_SUPPLIER_SMART,
        EV_WIRING_AC_OUT,
        PHASE_THREE,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    fake_hass.states.set("sensor.ev_status", "Charging")
    fake_hass.states.set("sensor.ev_power", "22000", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "on")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    fake_hass.states.set("binary_sensor.ev_plugged", "on")
    fake_hass.states.set("sensor.ev_soc", "30")
    fake_hass.states.set("binary_sensor.iog_slot", "on")
    fake_hass.states.set("sensor.g1", "15333", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g2", "7333", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.g3", "7333", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l1", "15333", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l2", "7333", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l3", "7333", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_PHASE_MODE: PHASE_THREE,
            CONF_EV_PHASE_MODE: PHASE_THREE,
            CONF_EV_WIRING_POSITION: EV_WIRING_AC_OUT,
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
            CONF_GRID_POWER_L1: "sensor.g1",
            CONF_GRID_POWER_L2: "sensor.g2",
            CONF_GRID_POWER_L3: "sensor.g3",
            CONF_PHASE_L1: "sensor.l1",
            CONF_PHASE_L2: "sensor.l2",
            CONF_PHASE_L3: "sensor.l3",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_EV1_NAME: "Taycan",
            CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
            CONF_EV1_MAX_AMPS: 32,
            CONF_EV1_PLUGGED_ENTITY: "binary_sensor.ev_plugged",
            CONF_EV1_SOC_ENTITY: "sensor.ev_soc",
        },
    )
    coord.controls["main_fuse_amps"] = 60.0
    coord.controls["phase_assist_margin_pct"] = 90.0

    attrs_th = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs_th["throttled_by_phase_guard"] is True
    assert 18 <= attrs_th["target_amps"] <= 20
    assert attrs_th["phase_limit_kw"] == 12.4

    fake_hass.states.set("sensor.g1", "19133", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.l1", "19133", {"unit_of_measurement": "W"})
    attrs_p = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs_p["throttled_by_phase_guard"] is True
    assert attrs_p["target_amps"] == 0
    assert coord.data["ev_status"] == "Paused (PhaseAssist)"


# =============================================================================
# 44. V0.8.0-BETA.36: 24H DECISION TIMELINE & PHASEASSIST TIER 1.5 SMART LOADS
# =============================================================================


def test_decision_timeline_records_dedupes_prunes_24h_and_filters_by_category(
    fake_hass: Any,
) -> None:
    """Decision Timeline deduplicates identical transitions, prunes >24h events, and filters cleanly."""
    from custom_components.gridiq.engines.decision_timeline import (
        get_decision_timeline_payload,
        record_decision_event,
    )

    coord = _make_coordinator(fake_hass, {})
    now_t = 1_800_000_000.0

    e_old = record_decision_event(
        coord, category="inverter", title="Old", detail="Stale", now_ts=now_t - 90000.0
    )
    assert e_old is not None

    e1 = record_decision_event(
        coord,
        category="inverter",
        title="Scheduled Charge (On-Grid)",
        detail="Charging at 12 kW",
        dedupe_key="inverter_mode",
        signature="Scheduled Charge|On-Grid",
        now_ts=now_t - 60.0,
    )
    e1_dup = record_decision_event(
        coord,
        category="inverter",
        title="Scheduled Charge (On-Grid)",
        detail="Charging at 12 kW",
        dedupe_key="inverter_mode",
        signature="Scheduled Charge|On-Grid",
        now_ts=now_t - 30.0,
    )
    assert e1 is not None and e1_dup is None

    e2 = record_decision_event(
        coord,
        category="loads",
        title="Smart Load Shed: Hot Tub OFF",
        detail="Shed on L1",
        severity="warn",
        now_ts=now_t,
    )
    assert e2 is not None

    all_p = get_decision_timeline_payload(coord, now_ts=now_t)
    assert all_p["total_24h"] == 2
    assert all_p["latest"]["title"] == "Smart Load Shed: Hot Tub OFF"
    assert all_p["counts"]["inverter"] == 1
    assert all_p["counts"]["loads"] == 1

    loads_only = get_decision_timeline_payload(coord, category="loads", now_ts=now_t)
    assert len(loads_only["events"]) == 1
    assert loads_only["events"][0]["category"] == "loads"


def test_decision_timeline_detects_external_ev_stop_when_wallbox_switch_stays_on(
    fake_hass: Any,
) -> None:
    """When EV power drops from 11.9 kW to 0 kW while wallbox switch stays ON, Timeline logs External EV Stop."""
    from custom_components.gridiq.engines.decision_timeline import (
        get_decision_timeline_payload,
        record_ev_transition,
    )

    coord = _make_coordinator(fake_hass, {})
    now_t = 1_800_000_000.0

    record_ev_transition(
        coord,
        status_label="Smart Slot Active",
        reason="Supplier smart charging slot active.",
        vehicle_name="Model 3",
        ev_power_kw=11.9,
        charger_connected=True,
        switch_is_on=True,
        should_charge=True,
        target_amps=16,
        now_ts=now_t,
    )
    record_ev_transition(
        coord,
        status_label="Smart Slot Active",
        reason="Supplier smart charging slot active.",
        vehicle_name="Model 3",
        ev_power_kw=0.0,
        charger_connected=True,
        switch_is_on=True,
        should_charge=True,
        target_amps=16,
        now_ts=now_t + 1500.0,
    )
    p = get_decision_timeline_payload(coord, category="ev", now_ts=now_t + 1500.0)
    titles = [e["title"] for e in p["events"]]
    assert any("EV Stopped Externally" in t for t in titles)


@pytest.mark.asyncio
async def test_decision_timeline_clear_resets_log_and_signatures(fake_hass: Any) -> None:
    """async_clear_decision_timeline wipes persisted events and allows fresh transitions immediately."""
    from custom_components.gridiq.engines.decision_timeline import (
        async_clear_decision_timeline,
        get_decision_timeline_payload,
        record_decision_event,
    )

    coord = _make_coordinator(fake_hass, {})
    record_decision_event(coord, category="phase_assist", title="Tier 1", detail="Throttled")
    removed = await async_clear_decision_timeline(coord)
    assert removed == 1
    assert get_decision_timeline_payload(coord)["total_24h"] == 0


def test_smart_loads_auto_breakeven_accounts_for_inverter_rte_battery_rte_and_wear(
    fake_hass: Any,
) -> None:
    """Verify exact auto-calculated stored-energy replacement cost: P_offpeak / (eta_inv^2 * eta_dc) + wear."""
    from custom_components.gridiq.engines.smart_loads import compute_dump_breakeven_export_p

    coord = _make_coordinator(fake_hass, {})
    coord.controls["offpeak_buy_price"] = 0.07
    coord.controls["inverter_efficiency"] = 0.96
    coord.controls["round_trip_efficiency"] = 0.92
    coord.controls["battery_wear_cost"] = 0.02
    coord.controls["apply_learned_battery"] = False

    econ = compute_dump_breakeven_export_p(coord)
    assert econ["ac_rte_pct"] == pytest.approx(84.8, abs=0.1)
    assert econ["dump_breakeven_export_p"] == pytest.approx(10.26, abs=0.05)


@pytest.mark.asyncio
async def test_smart_loads_dump_respects_rte_wear_breakeven_clipped_solar_and_plunge_prices(
    fake_hass: Any,
) -> None:
    """12p unclipped export stays OFF (>10.26p breakeven); clipped solar & low SEG turn Dump Load ON with 5m dwell."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        SMART_LOAD_ROLE_DUMP,
    )
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    fake_hass.states.set("switch.immersion", "off")
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_SMART_LOAD1_NAME: "Immersion",
            CONF_SMART_LOAD1_SWITCH: "switch.immersion",
            CONF_SMART_LOAD1_POWER_KW: 3.0,
            CONF_SMART_LOAD1_PHASE: "all",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_DUMP,
        },
    )
    coord.controls["offpeak_buy_price"] = 0.07
    coord.controls["inverter_efficiency"] = 0.96
    coord.controls["round_trip_efficiency"] = 0.92
    coord.controls["battery_wear_cost"] = 0.02
    coord.controls["max_export_rate"] = 10.0
    pa = PhaseAssistState(enabled=False)

    tel_unclipped = InverterTelemetry(battery_soc_pct=99.0, pv_power_kw=7.0, home_power_kw=1.0)
    r1 = await async_evaluate_smart_loads(
        coord, tel_unclipped, pa, current_soc_pct=99.0, import_rate_p=28.0, export_rate_p=12.0, mono_now=1000.0
    )
    assert r1["dump_count"] == 0
    assert fake_hass.services.calls == []

    coord.controls["max_export_rate"] = 3.68
    r2 = await async_evaluate_smart_loads(
        coord, tel_unclipped, pa, current_soc_pct=99.0, import_rate_p=28.0, export_rate_p=12.0, mono_now=1010.0
    )
    assert r2["dump_count"] == 1
    assert ("switch", "turn_on", {"entity_id": "switch.immersion"}) in fake_hass.services.calls

    fake_hass.states.set("switch.immersion", "on")
    fake_hass.services.calls.clear()
    tel_cloud = InverterTelemetry(battery_soc_pct=99.0, pv_power_kw=1.0, home_power_kw=1.0)
    r3 = await async_evaluate_smart_loads(
        coord, tel_cloud, pa, current_soc_pct=99.0, import_rate_p=28.0, export_rate_p=12.0, mono_now=1040.0
    )
    assert r3["dump_count"] == 1
    assert fake_hass.services.calls == []

    r4 = await async_evaluate_smart_loads(
        coord, tel_cloud, pa, current_soc_pct=99.0, import_rate_p=28.0, export_rate_p=12.0, mono_now=1320.0
    )
    assert r4["dump_count"] == 0
    assert ("switch", "turn_off", {"entity_id": "switch.immersion"}) in fake_hass.services.calls


@pytest.mark.asyncio
async def test_smart_loads_tier15_phase_isolated_shedding_strict_ownership_and_restore_cooldown(
    fake_hass: Any,
) -> None:
    """L1 overload sheds L1 load ONLY (leaving L2 untouched), respects 60s restore cooldown, and never turns on off loads."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_PHASE_MODE,
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        CONF_SMART_LOAD2_NAME,
        CONF_SMART_LOAD2_PHASE,
        CONF_SMART_LOAD2_POWER_KW,
        CONF_SMART_LOAD2_ROLE,
        CONF_SMART_LOAD2_SWITCH,
        CONF_SMART_LOAD3_NAME,
        CONF_SMART_LOAD3_PHASE,
        CONF_SMART_LOAD3_POWER_KW,
        CONF_SMART_LOAD3_ROLE,
        CONF_SMART_LOAD3_SWITCH,
        PHASE_THREE,
        SMART_LOAD_ROLE_SHED,
    )
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    fake_hass.states.set("switch.l1_hottub", "on")
    fake_hass.states.set("switch.l2_heater", "on")
    fake_hass.states.set("switch.l1_off_load", "off")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_PHASE_MODE: PHASE_THREE,
            CONF_SMART_LOAD1_NAME: "Hot Tub",
            CONF_SMART_LOAD1_SWITCH: "switch.l1_hottub",
            CONF_SMART_LOAD1_POWER_KW: 3.0,
            CONF_SMART_LOAD1_PHASE: "L1",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_SHED,
            CONF_SMART_LOAD2_NAME: "Workshop Heater",
            CONF_SMART_LOAD2_SWITCH: "switch.l2_heater",
            CONF_SMART_LOAD2_POWER_KW: 2.5,
            CONF_SMART_LOAD2_PHASE: "L2",
            CONF_SMART_LOAD2_ROLE: SMART_LOAD_ROLE_SHED,
            CONF_SMART_LOAD3_NAME: "Idle Kiln",
            CONF_SMART_LOAD3_SWITCH: "switch.l1_off_load",
            CONF_SMART_LOAD3_POWER_KW: 3.0,
            CONF_SMART_LOAD3_PHASE: "L1",
            CONF_SMART_LOAD3_ROLE: SMART_LOAD_ROLE_SHED,
        },
    )
    pa_over_l1 = PhaseAssistState(
        enabled=True,
        fuse_soft_phase_kw=17.5,
        grid_phases_kw={"L1": 18.4, "L2": 6.0, "L3": 5.0},
        over_fuse_soft_limit=True,
    )
    r_shed = await async_evaluate_smart_loads(
        coord, InverterTelemetry(), pa_over_l1, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=12.0, mono_now=500.0
    )
    assert r_shed["shed_count"] == 1
    assert ("switch", "turn_off", {"entity_id": "switch.l1_hottub"}) in fake_hass.services.calls
    assert ("switch", "turn_off", {"entity_id": "switch.l2_heater"}) not in fake_hass.services.calls

    fake_hass.states.set("switch.l1_hottub", "off")
    fake_hass.services.calls.clear()
    pa_clear = PhaseAssistState(
        enabled=True,
        fuse_soft_phase_kw=17.5,
        grid_phases_kw={"L1": 11.0, "L2": 6.0, "L3": 5.0},
        over_fuse_soft_limit=False,
    )
    r_cool = await async_evaluate_smart_loads(
        coord, InverterTelemetry(), pa_clear, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=12.0, mono_now=520.0
    )
    assert r_cool["shed_count"] == 1
    assert fake_hass.services.calls == []

    r_rest = await async_evaluate_smart_loads(
        coord, InverterTelemetry(), pa_clear, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=12.0, mono_now=565.0
    )
    assert r_rest["shed_count"] == 0
    assert fake_hass.services.calls == [("switch", "turn_on", {"entity_id": "switch.l1_hottub"})]


@pytest.mark.asyncio
async def test_smart_loads_zero_writes_in_shadow_mode_and_clean_handback_on_unload(
    fake_hass: Any,
) -> None:
    """Shadow Mode / Stop Mode blocks all smart load switch writes, and unload handback releases GridIQ-owned loads."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_SWITCH,
        CONF_SMART_LOAD1_ROLE,
        SMART_LOAD_ROLE_DUMP,
    )
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import (
        async_evaluate_smart_loads,
        async_handback_smart_loads,
    )

    fake_hass.states.set("switch.dump1", "off")
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_SMART_LOAD1_NAME: "Dump 1",
            CONF_SMART_LOAD1_SWITCH: "switch.dump1",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_DUMP,
        },
    )
    pa = PhaseAssistState(enabled=False)

    await async_evaluate_smart_loads(
        coord, InverterTelemetry(), pa, current_soc_pct=50.0, import_rate_p=-5.0, export_rate_p=0.0, shadow_active=True, mono_now=1000.0
    )
    assert fake_hass.services.calls == []

    await async_evaluate_smart_loads(
        coord, InverterTelemetry(), pa, current_soc_pct=50.0, import_rate_p=-5.0, export_rate_p=0.0, shadow_active=False, mono_now=1000.0
    )
    assert ("switch", "turn_on", {"entity_id": "switch.dump1"}) in fake_hass.services.calls
    fake_hass.states.set("switch.dump1", "on")
    fake_hass.services.calls.clear()

    changed = await async_handback_smart_loads(coord, reason="GridIQ Unloaded")
    assert changed == 1
    assert fake_hass.services.calls == [("switch", "turn_off", {"entity_id": "switch.dump1"})]


@pytest.mark.asyncio
async def test_smart_loads_never_turns_off_manually_switched_on_dump_load(
    fake_hass: Any,
) -> None:
    """If the user manually turned a dump-role switch ON, GridIQ never turns it OFF when surplus ends."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        SMART_LOAD_ROLE_DUMP,
    )
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    fake_hass.states.set("switch.manual_tub", "on")
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_SMART_LOAD1_NAME: "Manual Tub",
            CONF_SMART_LOAD1_SWITCH: "switch.manual_tub",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_DUMP,
        },
    )
    await async_evaluate_smart_loads(
        coord, InverterTelemetry(), PhaseAssistState(enabled=False), current_soc_pct=50.0, import_rate_p=28.0, export_rate_p=12.0, mono_now=1000.0
    )
    assert fake_hass.services.calls == []


def test_smart_loads_sensor_config_flow_timeline_ws_and_frontend_wiring() -> None:
    """Verify Smart Loads sensor gating, Options Flow menu step, Timeline WS endpoints, and frontend drawers."""
    from custom_components.gridiq.config_flow import _smart_loads_schema
    from custom_components.gridiq.const import CONF_SMART_LOAD1_SWITCH, CONF_SMART_LOAD3_ROLE
    from custom_components.gridiq.sensor import SENSORS

    sl_descs = [d for d in SENSORS if d.key == "smart_loads_status"]
    assert len(sl_descs) == 1 and sl_descs[0].requires_smart_loads is True

    sch_keys = {k.schema if hasattr(k, "schema") else k for k in _smart_loads_schema({}).schema}
    assert CONF_SMART_LOAD1_SWITCH in sch_keys and CONF_SMART_LOAD3_ROLE in sch_keys

    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    assert "gridiq/get_decision_timeline" in init_txt
    assert "gridiq/clear_decision_timeline" in init_txt

    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "_renderDecisionTimelineDrawer" in ge_txt
    assert "_renderLiveLatestDecisionPeek" in ge_txt
    assert "SMART LOADS" in ge_txt


@pytest.mark.asyncio
async def test_solar_damping_sky_grid_backfills_at_night_without_double_counting(
    fake_hass: Any,
) -> None:
    """Running Tune Solcast / midnight damping while live sun.sun is below horizon still populates 3D sky cells without double-counting."""
    from custom_components.gridiq.engines.solar_damping import (
        async_recalculate_damping,
        get_solar_damping_payload,
    )

    # Simulate midnight / evening run where HA sun.sun is well below horizon (-26.9 deg)!
    fake_hass.states.set("sun.sun", "below_horizon", {"azimuth": 310.0, "elevation": -26.9})
    coord = _make_coordinator(fake_hass, {})

    # Seed 2 completed winter days with realistic cumulative PV & Solcast hourly history
    def _day_arrays(scale: float) -> tuple[list[float], list[float]]:
        fc = [0.0] * 24
        for h, v in ((9, 0.6), (10, 1.4), (11, 2.2), (12, 2.5), (13, 2.1), (14, 1.3), (15, 0.5)):
            fc[h] = v
        cum = []
        running = 0.0
        for h in range(24):
            running += fc[h] * scale
            cum.append(round(running, 3))
        return cum, fc

    c1, f1 = _day_arrays(0.55)
    c2, f2 = _day_arrays(0.65)
    coord.storage.data["pv_daily_history"] = {"2026-12-18": c1, "2026-12-19": c2}
    coord.storage.data["solcast_daily_history"] = {"2026-12-18": f1, "2026-12-19": f2}
    coord.storage.data["solar_sky_grid"] = {}

    await async_recalculate_damping(coord)
    p1 = get_solar_damping_payload(coord, now=datetime.datetime(2026, 12, 20, 19, 30))
    obs1 = p1["sky_map"]["observed_cells"]
    tot_samples_1 = sum(sum(row) for row in p1["sky_map"]["samples"])
    assert obs1 >= 4
    assert tot_samples_1 >= 10

    # Calling Tune Solcast a second time on the same day MUST NOT double-count already-recorded days!
    await async_recalculate_damping(coord)
    p2 = get_solar_damping_payload(coord, now=datetime.datetime(2026, 12, 20, 19, 35))
    tot_samples_2 = sum(sum(row) for row in p2["sky_map"]["samples"])
    assert tot_samples_2 == tot_samples_1


def test_solar_damping_hydrate_backfills_existing_history_on_startup(fake_hass: Any) -> None:
    """hydrate_damping_state() immediately backfills solar_sky_grid on startup from persisted PV/Solcast history."""
    from custom_components.gridiq.engines.solar_damping import (
        get_solar_damping_payload,
        hydrate_damping_state,
    )

    fake_hass.states.set("sun.sun", "below_horizon", {"azimuth": 300.0, "elevation": -20.0})
    coord = _make_coordinator(fake_hass, {})
    fc = [0.0] * 24
    for h, v in ((10, 1.2), (11, 2.0), (12, 2.4), (13, 1.9), (14, 1.1)):
        fc[h] = v
    cum = []
    acc = 0.0
    for h in range(24):
        acc += fc[h] * 0.7
        cum.append(round(acc, 3))
    coord.storage.data["pv_daily_history"] = {"2026-12-19": cum}
    coord.storage.data["solcast_daily_history"] = {"2026-12-19": fc}
    coord.storage.data["solar_sky_grid"] = {}

    hydrate_damping_state(coord)
    payload = get_solar_damping_payload(coord, now=datetime.datetime(2026, 12, 20, 20, 0))
    assert payload["sky_map"]["observed_cells"] >= 3


def test_beta36_controls_tab_refresh_and_solar_advanced_damping_accordion() -> None:
    """Verify Inverter Grid & Reserve Override sits at top of Controls, dispatch/strategy controls sit in an accordion, and Solar damping sliders sit in Advanced Damping Tuning."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    # 1. Solar tab tucks damping sliders inside Advanced Damping Tuning accordion
    assert "Advanced Damping Tuning" in ge_txt
    assert "data-sd-adv-toggle" in ge_txt

    # 2. Controls tab renders hwOverrideHtml before Dispatch & Strategy Controls accordion, with no duplicate Solar Forecast Estimate
    ctrl_section = ge_txt.split("_renderControlsTab() {", 1)[1].split("_ensureShell(", 1)[0]
    assert "wrapAcc('dispatch', 'Dispatch &amp; Strategy Controls'" in ctrl_section
    assert ctrl_section.index("${hwOverrideHtml}") < ctrl_section.index("wrapAcc('dispatch'")
    assert 'data-select="solar_forecast_estimate"' not in ctrl_section


def test_decision_timeline_suppresses_startup_ev_disconnected_but_logs_real_plug_and_unplug(
    fake_hass: Any,
) -> None:
    """Fresh boot with EV unplugged does not pollute timeline/peek bar, while real plug-in and unplug transitions still log."""
    from custom_components.gridiq.engines.decision_timeline import (
        get_decision_timeline_payload,
        record_dispatcher_transition,
        record_ev_transition,
    )

    coord = _make_coordinator(fake_hass, {})
    now_t = 1_800_000_000.0

    # 1. Inverter logs startup state; EV boots Disconnected -> EV must NOT overwrite Live peek bar!
    record_dispatcher_transition(
        coord,
        export_mode="Off-Grid Idle",
        grid_mode="Off-Grid",
        summary="Off-Grid (0 W) — zero-import idle.",
        soc_pct=62.0,
        now_ts=now_t,
    )
    record_ev_transition(
        coord,
        status_label="Disconnected",
        reason="Plug in a vehicle to begin automatic identification and scheduling.",
        vehicle_name="Disconnected",
        ev_power_kw=0.0,
        charger_connected=False,
        switch_is_on=False,
        should_charge=False,
        target_amps=0,
        now_ts=now_t + 1.0,
    )
    p1 = get_decision_timeline_payload(coord, now_ts=now_t + 2.0)
    assert p1["total_24h"] == 1
    assert p1["counts"]["ev"] == 0
    assert p1["latest"]["category"] == "inverter"

    # 2. Real plug-in transition (Disconnected -> Waiting for Smart Slot) logs immediately!
    record_ev_transition(
        coord,
        status_label="Waiting for Smart Slot",
        reason="Holding outside off-peak — awaiting next supplier smart charging slot.",
        vehicle_name="Model 3",
        ev_power_kw=0.0,
        charger_connected=True,
        switch_is_on=False,
        should_charge=False,
        target_amps=0,
        now_ts=now_t + 60.0,
    )
    p2 = get_decision_timeline_payload(coord, now_ts=now_t + 61.0)
    assert p2["counts"]["ev"] == 1
    assert p2["latest"]["title"] == "EV: Waiting for Smart Slot — Model 3"

    # 3. Real unplug transition (Connected -> Disconnected) STILL logs!
    record_ev_transition(
        coord,
        status_label="Disconnected",
        reason="Plug in a vehicle to begin automatic identification and scheduling.",
        vehicle_name="Disconnected",
        ev_power_kw=0.0,
        charger_connected=False,
        switch_is_on=False,
        should_charge=False,
        target_amps=0,
        now_ts=now_t + 120.0,
    )
    p3 = get_decision_timeline_payload(coord, now_ts=now_t + 121.0)
    assert p3["counts"]["ev"] == 2
    assert p3["latest"]["title"] == "EV: Disconnected"


def test_decision_timeline_skips_duplicate_state_relog_after_restart(
    fake_hass: Any,
) -> None:
    """Restarting HA while inverter/EV stay in the same state does not append duplicate restart entries."""
    from custom_components.gridiq.engines.decision_timeline import (
        get_decision_timeline_payload,
        record_dispatcher_transition,
        record_ev_transition,
    )

    coord = _make_coordinator(fake_hass, {})
    now_t = 1_800_000_000.0

    record_dispatcher_transition(
        coord,
        export_mode="Off-Grid Idle",
        grid_mode="Off-Grid",
        summary="Off-Grid (0 W).",
        now_ts=now_t,
    )
    record_ev_transition(
        coord,
        status_label="Waiting for Smart Slot",
        reason="Awaiting slot.",
        vehicle_name="Model 3",
        ev_power_kw=0.0,
        charger_connected=True,
        switch_is_on=False,
        should_charge=False,
        target_amps=0,
        now_ts=now_t + 5.0,
    )
    assert get_decision_timeline_payload(coord, now_ts=now_t + 10.0)["total_24h"] == 2

    # Simulate HA restart: runtime signature cache resets, persisted storage remains intact
    coord._timeline_runtime = None  # type: ignore[attr-defined]
    record_dispatcher_transition(
        coord,
        export_mode="Off-Grid Idle",
        grid_mode="Off-Grid",
        summary="Off-Grid (0 W).",
        now_ts=now_t + 30.0,
    )
    record_ev_transition(
        coord,
        status_label="Waiting for Smart Slot",
        reason="Awaiting slot.",
        vehicle_name="Model 3",
        ev_power_kw=0.0,
        charger_connected=True,
        switch_is_on=False,
        should_charge=False,
        target_amps=0,
        now_ts=now_t + 31.0,
    )
    assert get_decision_timeline_payload(coord, now_ts=now_t + 35.0)["total_24h"] == 2


def _read_webp_dimensions(raw: bytes) -> tuple[int, int]:
    """Parse (width, height) from a RIFF/WEBP byte buffer using stdlib only (no Pillow dependency in CI)."""
    import struct as _struct

    assert len(raw) >= 30 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP", "Invalid WebP header"
    chunk = raw[12:16]
    if chunk == b"VP8 ":
        assert raw[23:26] == b"\x9d\x01\x2a", "Invalid VP8 frame start code"
        w, h = _struct.unpack_from("<HH", raw, 26)
        return (w & 0x3FFF, h & 0x3FFF)
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(raw[24:27], "little")
        h = 1 + int.from_bytes(raw[27:30], "little")
        return (w, h)
    if chunk == b"VP8L":
        bits = int.from_bytes(raw[21:25], "little")
        return (1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF))
    raise AssertionError(f"Unsupported WebP chunk: {chunk!r}")


def test_beta37_visual_home_assets_version_and_default_landing() -> None:
    """Verify v0.8.0-beta.37 bundles 4 valid 960x720 WebP layers (<100 KB total) and sets Visual as default Live view."""
    import json as _json
    from custom_components.gridiq.const import VERSION

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    manifest = _json.loads((cc_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == VERSION == "0.8.0-beta.88"

    assets_dir = cc_dir / "frontend" / "assets"
    expected_assets = ("home-base.webp", "home-solar.webp", "home-ev.webp", "home-hp.webp")
    total_bytes = 0
    for name in expected_assets:
        fp = assets_dir / name
        assert fp.exists(), f"Missing bundled asset {fp}"
        raw = fp.read_bytes()
        dims = _read_webp_dimensions(raw)
        assert dims == (960, 720), f"Unexpected size {dims} for {name}"
        total_bytes += len(raw)
    assert total_bytes < 100 * 1024, f"Visual WebP assets exceeded 100 KB budget: {total_bytes}"

    gb_txt = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    assert "phase_assist_status: ''" in gb_txt
    assert "smart_loads_status: ''" in gb_txt
    assert "phase_assist_status: ['sensor.', ['_phase_assist_status']]" in gb_txt
    assert "smart_loads_status: ['sensor.', ['_smart_loads_status']]" in gb_txt

    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "this._liveView = this._readStoragePref('gridiq_live_view_mode', 'visual'" in ge_txt
    assert "this._visualLayout = this._readStoragePref('gridiq_visual_layout', 'auto'" in ge_txt
    assert "config.default_live_view" in ge_txt
    assert "config.visual_layout" in ge_txt
    assert "new URL('./assets/', _selfModuleUrl)" in ge_txt
    assert "evWallbox3d" in ge_txt
    assert "hpFanRotor" in ge_txt
    assert "batt-plan-tick-svg" in ge_txt
    assert "display: contents;" in ge_txt
    assert "ResizeObserver" in ge_txt
    assert "_renderVisualLiveTab()" in ge_txt
    assert "_renderClassicLiveTab()" in ge_txt
    assert "_updateVisualLiveInPlace()" in ge_txt
    assert 'data-live-view="visual"' in ge_txt
    assert 'data-live-view="classic"' in ge_txt
    assert "data-vis-layout-cycle" in ge_txt
    # Ensure Classic Live & prior beta.36 assertions remain intact
    assert "Advanced Damping Tuning" in ge_txt
    assert "SMART LOADS" in ge_txt
    assert "_renderDecisionTimelineDrawer" in ge_txt


def test_beta37_docs_reference_visual_home_and_timeline_screenshots() -> None:
    """Verify README, QUICK_START, USER_GUIDE, and HARDWARE_GUIDE document beta.37 Visual Home View & screenshot links."""
    root_dir = Path(__file__).resolve().parents[1]
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    qs_txt = (root_dir / "docs" / "QUICK_START.md").read_text(encoding="utf-8")
    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    hw_txt = (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")

    for img in ("visual-home-boxed.png", "visual-home-onhw.png", "decision-timeline.png", "commissioning-scorecard.png"):
        assert f"docs/images/{img}" in rm_txt, f"README missing docs/images/{img}"
        assert f"images/{img}" in ug_txt, f"USER_GUIDE missing images/{img}"
    assert "images/commissioning-scorecard.png" in qs_txt
    assert "default_live_view: visual" in qs_txt
    assert "visual_layout: auto" in qs_txt
    assert "default_live_view: visual" in ug_txt
    assert "visual_layout: auto" in ug_txt
    assert "ev_phase_limit_kw" in ug_txt
    assert "ev_phase_limit_kw" in hw_txt


def test_beta37_boxed_zoom_viewport_fit_side_columns_and_kiosk_mode() -> None:
    """Verify synchronized Boxed zoom/crop, dynamic viewport height auto-fit, side-column HP/Load placement, and kiosk_mode."""
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    # 1. Synchronized .gvis-canvas zoom/crop in Boxed mode & proportional side columns
    assert ".gvis-canvas" in ge_txt
    assert "transform: scale(var(--gvis-box-scale, 1.62)) translate(-0.04%, -2.20%);" in ge_txt
    assert "clamp(228px, 21%, 320px)" in ge_txt
    assert "gvis-bottom-strip" not in ge_txt

    # 2. Dynamic viewport-height fitting
    assert "_syncVisualViewportFit()" in ge_txt
    assert "--gvis-stage-h" in ge_txt
    assert "config.fit_viewport" in ge_txt
    assert "gvis-fit-vp" in ge_txt

    # 3. Wall-tablet kiosk_mode hides header & guards tap-through clicks
    assert "this._kioskMode = Boolean(config.kiosk_mode);" in ge_txt
    assert ".card.gvis-kiosk .header" in ge_txt
    assert "if (this._kioskMode) return;" in ge_txt

    # 4. Docs cover kiosk_mode & fit_viewport
    for rel in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md"):
        doc_txt = (root_dir / rel).read_text(encoding="utf-8")
        assert "kiosk_mode" in doc_txt, f"Missing kiosk_mode in {rel}"
        assert "fit_viewport" in doc_txt, f"Missing fit_viewport in {rel}"


def test_beta38_agenda_timeline_gap_and_ev_card_accordions() -> None:
    """Verify Agenda Decision Timeline has symmetric vertical spacing and EV Fleet tab uses collapsible accordions without 3-phase bars."""
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"

    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    tl_block = ge_txt.split("_renderDecisionTimelineDrawer() {", 1)[1].split("_renderPlanOverrideBanner() {", 1)[0]
    assert 'style="margin:12px 0;"' in tl_block

    ev_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "_renderPhaseHeadroom" not in ev_txt
    assert "Load &amp; PhaseAssist Headroom" not in ev_txt
    assert "PhaseAssist EV Throttling Active" in ev_txt
    assert 'data-ev-acc="limits"' in ev_txt
    assert 'data-ev-acc="actions"' in ev_txt
    assert "Charging Limits &amp; Settings" in ev_txt
    assert "Actions &amp; Commissioning Scorecard" in ev_txt
    assert "docs/HARDWARE_GUIDE.md" in ev_txt


@pytest.mark.asyncio
async def test_beta39_diagnostics_redaction_health_checks_and_bundle_roundtrip_replay(
    fake_hass: Any,
) -> None:
    """Verify native HA diagnostics redacts secrets, Tier 2 Health Checks detect real faults, and tests/replay_bundle.py replays exported bundles."""
    from custom_components.gridiq.const import (
        CONF_AXLE_API_TOKEN,
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_PV_POWER,
        CONF_TARIFF_POSTCODE,
        DOMAIN,
        VERSION,
    )
    from custom_components.gridiq.diagnostics import (
        REDACTED,
        async_get_config_entry_diagnostics,
        build_diagnostics_bundle,
        run_health_checks,
    )
    from replay_bundle import async_replay_dispatch

    cfg = {
        CONF_BATTERY_SOC: "sensor.test_batt_soc",
        CONF_BATTERY_POWER: "sensor.test_batt_power",
        CONF_GRID_POWER: "sensor.test_grid_power",
        CONF_HOME_POWER: "sensor.test_home_power",
        CONF_PV_POWER: "sensor.test_pv_power",
        CONF_AXLE_API_TOKEN: "sk_live_super_secret_axle_token_99999",
        CONF_TARIFF_POSTCODE: "DE65 6AA",
        CONF_FLEX_NOTIFY_TARGETS: ["mobile_app_pixel_9"],
    }
    fake_hass.states.set("sensor.test_batt_soc", "72", {"unit_of_measurement": "%"})
    fake_hass.states.set("sensor.test_pv_power", "2.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.test_grid_power", "1.0", {"unit_of_measurement": "kW"})
    # Deliberately inverted battery sign: +2.0 kW charge would yield Home=1.0 kW, but Home reads 5.0 kW (flipping to -2.0 kW discharge gives 2+1+2=5.0 kW!)
    fake_hass.states.set("sensor.test_batt_power", "2.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.test_home_power", "5.0", {"unit_of_measurement": "kW"})

    coord = _make_coordinator(fake_hass, cfg)
    coord.data["active_import_rate_gbp"] = 0.066
    coord.data["active_export_rate_gbp"] = 0.12
    coord.data["dispatcher_attrs"] = {
        "debug_status": "Standing By",
        "decision_summary": "Normal self-use",
        "hardware_applied": True,
    }
    fake_hass.data.setdefault(DOMAIN, {})[coord.entry.entry_id] = coord

    # 1. Native HA diagnostics endpoint + full secret redaction
    diag = await async_get_config_entry_diagnostics(fake_hass, coord.entry)
    assert diag["schema_version"] == "1.0"
    assert diag["integration"]["version"] == VERSION == "0.8.0-beta.88"
    assert diag["config"][CONF_AXLE_API_TOKEN] == REDACTED
    assert diag["config"][CONF_TARIFF_POSTCODE] == REDACTED
    assert diag["config"][CONF_FLEX_NOTIFY_TARGETS] == REDACTED
    dumped = __import__("json").dumps(diag)
    assert "sk_live_super_secret_axle_token_99999" not in dumped
    assert "DE65 6AA" not in dumped

    # 2. Tier 2 Health Checks detect inverted battery polarity & oversized HA attributes
    hc_map = {c["id"]: c for c in diag["health_checks"]["checks"]}
    assert hc_map["sensors_available"]["status"] == "ok"
    assert hc_map["power_balance"]["status"] == "warn"
    assert "inverted Battery Power sign" in hc_map["power_balance"]["detail"]

    # Simulate oversized simulator_attrs (> 14.5 KB) & unavailable SoC
    coord.data["simulator_attrs"] = {"blob": "x" * 15500}
    fake_hass.states.set("sensor.test_batt_soc", "unavailable", {"unit_of_measurement": "%"})
    hc_fault = run_health_checks(coord)
    hc_fault_map = {c["id"]: c for c in hc_fault["checks"]}
    assert hc_fault["overall"] == "error"
    assert hc_fault_map["sensors_available"]["status"] == "error"
    assert hc_fault_map["recorder_hygiene"]["status"] == "warn"

    # 3. Restore clean states, export bundle, and verify deterministic offline replay via tests/replay_bundle.py
    fake_hass.states.set("sensor.test_batt_soc", "72", {"unit_of_measurement": "%"})
    fake_hass.states.set("sensor.test_batt_power", "-2.0", {"unit_of_measurement": "kW"})
    coord.data["simulator_attrs"] = {}
    clean_bundle = build_diagnostics_bundle(fake_hass, coord, summary_only=False)
    assert {c["id"]: c for c in clean_bundle["health_checks"]["checks"]}["power_balance"]["status"] == "ok"

    report = await async_replay_dispatch(clean_bundle)
    assert report.bundle_version == "0.8.0-beta.88"
    assert report.unwrapped_ha_envelope is False
    assert report.health_checks["overall"] in ("healthy", "warning")
    assert isinstance(report.service_calls, list)

    # 4. Native HA Download diagnostics wrapper ({"home_assistant": ..., "data": ...}) auto-unwraps cleanly
    import replay_bundle as _rb

    ha_wrapped = {
        "home_assistant": {"version": "2026.11.0"},
        "integration_manifest": {"domain": "gridiq", "version": "0.8.0-beta.88"},
        "data": clean_bundle,
    }
    wrapped_report = await async_replay_dispatch(ha_wrapped)
    assert wrapped_report.unwrapped_ha_envelope is True
    assert wrapped_report.bundle_version == "0.8.0-beta.88"

    # 5. Built-in sample bundle replays cleanly
    sample_report = await async_replay_dispatch(_rb.build_sample_bundle())
    assert sample_report.bundle_version == "0.8.0-beta.88"
    assert sample_report.health_checks["overall"] == "healthy"


def test_beta39_tight_yellow_box_crop_readable_svg_badges_and_controls_diag_ui() -> None:
    """Verify tight bounding-box mobile/wide crop, enlarged SVG badges, gridiq/get_diagnostics WS, and Controls Health Check UI."""
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"

    assert (cc_dir / "diagnostics.py").exists()
    assert (root_dir / "tests" / "replay_bundle.py").exists()
    assert (root_dir / "tests" / "README.md").exists()

    import replay_bundle as _rb
    assert _rb.main(["--sample"]) == 0

    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    assert "gridiq/get_diagnostics" in init_txt
    assert "_ws_get_diagnostics" in init_txt

    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    # Tight yellow-box bounding-box auto-fill & mobile 10:7 stage
    assert "677 * pxPerU" in ge_txt
    assert "490 * pxPerU" in ge_txt
    assert "--gvis-box-scale" in ge_txt
    assert "aspect-ratio: 10 / 7;" in ge_txt
    # Enlarged readable SVG badges
    assert 'font-size="16" font-weight="800"' in ge_txt
    assert 'data-gvis="island-pill-txt"' in ge_txt
    assert "font-size: 18.5px;" in ge_txt
    # In-card Health Check & One-Click Debug Bundle controls
    assert "gridiq/get_diagnostics" in ge_txt
    assert "data-diag-check" in ge_txt
    assert "data-diag-download" in ge_txt
    assert "Run Health Check" in ge_txt
    assert "Download Debug Bundle" in ge_txt

    # Docs updated
    for rel in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md"):
        doc_txt = (root_dir / rel).read_text(encoding="utf-8")
        assert "Download Debug Bundle" in doc_txt or "Debug Bundle" in doc_txt, f"Missing Debug Bundle in {rel}"


def test_beta39_standard_variable_flat_benchmark_and_basic_timer_ledger(
    fake_hass: Any,
) -> None:
    """Verify Kraken DIRECT_DEBIT filtering, timing-invariant SVT flat baseline, Basic Off-Peak Timer gain, and legacy row backfill."""
    from custom_components.gridiq.adapters.tariffs.kraken_fetcher import (
        _filter_direct_debit_results,
        resolve_standard_flat_benchmark,
    )
    from custom_components.gridiq.const import CONF_ACTIVE_TARIFF_PAIRING, CONF_TARIFF_REGION
    from custom_components.gridiq.engines.savings_ledger import (
        compute_daily_hindsight_entry,
        get_savings_ledger_payload,
        publish_ledger_sensor_state,
        simulate_standard_flat_day,
    )

    # 1. Kraken DIRECT_DEBIT filter strips overlapping NON_DIRECT_DEBIT rows (Flexible Octopus VAR-22-11-01 quirk)
    raw_var = [
        {"valid_from": "2026-12-01T00:00:00Z", "valid_to": "2027-01-01T00:00:00Z", "value_inc_vat": 27.90, "payment_method": "NON_DIRECT_DEBIT"},
        {"valid_from": "2026-12-01T00:00:00Z", "valid_to": "2027-01-01T00:00:00Z", "value_inc_vat": 25.36, "payment_method": "DIRECT_DEBIT"},
    ]
    dd_only = _filter_direct_debit_results(raw_var)
    assert len(dd_only) == 1
    assert dd_only[0]["value_inc_vat"] == 25.36

    # 2. Standard Variable benchmark resolver: Kraken cache -> Ofgem Q4 2026 / Jan 2027 cap -> Custom flat fallback
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ACTIVE_TARIFF_PAIRING: "octopus_iog__agile_outgoing",
            CONF_TARIFF_REGION: "B",
        },
    )
    fb_dec = resolve_standard_flat_benchmark(coord, "2026-12-21")
    assert fb_dec["source"] == "ofgem_cap_fallback"
    assert fb_dec["unit_rate_p"] == pytest.approx(26.32, abs=0.01)
    fb_jan = resolve_standard_flat_benchmark(coord, "2027-01-15")
    assert fb_jan["source"] == "ofgem_cap_fallback"
    assert fb_jan["unit_rate_p"] == pytest.approx(32.69, abs=0.01)

    coord.storage.data.setdefault("tariff_rate_cache", {})["octopus_flexible_import__B"] = {
        "product_id": "octopus_flexible_import",
        "product_code": "VAR-22-11-01",
        "region": "B",
        "standing_charge_p": 50.20,
        "rates": [
            {"valid_from": "2026-10-01T00:00:00Z", "valid_to": "2027-01-01T00:00:00Z", "value_inc_vat": 25.36},
            {"valid_from": "2027-01-01T00:00:00Z", "valid_to": "2027-04-01T00:00:00Z", "value_inc_vat": 31.65},
        ],
    }
    live_dec = resolve_standard_flat_benchmark(coord, "2026-12-21")
    assert live_dec["source"] == "kraken_flexible"
    assert live_dec["unit_rate_p"] == pytest.approx(25.36, abs=0.01)
    assert live_dec["standing_charge_p"] == pytest.approx(50.20, abs=0.01)
    assert "Flexible Octopus (B)" in live_dec["label"]

    live_jan = resolve_standard_flat_benchmark(coord, "2027-01-15")
    assert live_jan["unit_rate_p"] == pytest.approx(31.65, abs=0.01)

    custom_coord = _make_coordinator(fake_hass, {CONF_ACTIVE_TARIFF_PAIRING: "custom_manual"})
    custom_coord.controls["peak_buy_price"] = 0.29
    custom_coord.controls["standing_charge"] = 0.55
    cust_bench = resolve_standard_flat_benchmark(custom_coord, "2026-12-21")
    assert cust_bench["source"] == "custom_flat_fallback"
    assert cust_bench["unit_rate_p"] == pytest.approx(29.0, abs=0.01)

    # 3. Timing-invariance: shifting 30 kWh of Heat Pump load across Peak vs Cosy/IOG Off-Peak gives identical Standard Flat bill
    load_all_day = [0.625] * 48
    load_cosy_bursts = [3.0 if i in range(8, 13) or i in range(26, 31) else 0.0 for i in range(48)]
    std_a = simulate_standard_flat_day(load_48=load_all_day, flat_unit_rate_p=25.36, standing_charge_p=50.20)
    std_b = simulate_standard_flat_day(load_48=load_cosy_bursts, flat_unit_rate_p=25.36, standing_charge_p=50.20)
    assert std_a["net_gbp"] == pytest.approx(std_b["net_gbp"], abs=1e-4)
    assert std_a["net_gbp"] == pytest.approx((50.20 + 30.0 * 25.36) / 100.0, abs=1e-3)
    assert std_a["export_kwh"] == 0.0

    # 4. Realistic daytime-weighted winter IOG + Agile Outgoing day (~87% daytime Heat Pump & household load = 45.6 kWh):
    #    Standard Variable flat baseline avoids IOG's punitive 34.3p daytime rate, and Basic Off-Peak Timer captures
    #    simple overnight charging so GridIQ Brain Gain isolates true DP/arbitrage value!
    import_p = [6.6 if (i < 11 or i == 47) else 34.3 for i in range(48)]
    export_p = [23.6 if 32 <= i < 38 else 13.5 for i in range(48)]
    load_48 = [0.40 if (i < 11 or i == 47) else 1.133 for i in range(48)]  # ~45.6 kWh total (~89% daytime)
    solar_48 = [0.2 if 20 <= i < 30 else 0.0 for i in range(48)]  # 2.0 kWh winter sun

    entry = compute_daily_hindsight_entry(
        date_str="2026-12-21",
        actual_spend_gbp=5.50,
        actual_rebate_gbp=4.43,
        import_kwh=65.0,
        export_kwh=22.0,
        standing_charge_gbp=0.50,
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        start_soc_pct=30.0,
        end_soc_pct=30.0,
        battery_cap_kwh=77.0,
        floor_soc_pct=20.0,
        max_grid_charge_soc_pct=95.0,
        max_charge_kw=15.0,
        max_export_kw=10.0,
        inverter_eff=0.95,
        battery_dc_rte=0.92,
        wear_cost_p=2.0,
        standard_unit_rate_p=25.36,
        standard_standing_charge_p=50.20,
        standard_tariff_label="Flexible Octopus (B)",
    )
    assert entry["standard_tariff_net_gbp"] < entry["no_battery_net_gbp"] - 1.5
    assert entry["savings_vs_standard_tariff_gbp"] < entry["savings_vs_no_battery_gbp"] - 1.5
    assert entry["basic_timer_net_gbp"] < entry["naive_battery_net_gbp"] - 5.0
    assert entry["gridiq_gain_vs_basic_timer_gbp"] < entry["gridiq_gain_vs_self_use_gbp"] - 5.0
    assert entry["gridiq_gain_vs_basic_timer_gbp"] > 0.5  # GridIQ still beats basic timer via Agile export arbitrage!

    # 5. Backwards compatibility: legacy pre-upgrade ledger row auto-computes honest Standard Tariff savings on-the-fly
    coord.storage.upsert_savings_ledger_entry(
        {
            "date": "2026-12-20",
            "operating_mode": "live",
            "actual_net_gbp": 0.58,
            "actual_adj_net_gbp": 0.58,
            "load_kwh": 44.0,
            "savings_vs_no_battery_gbp": 14.67,
            "gridiq_gain_vs_self_use_gbp": 14.67,
            "score_pct": 95.0,
            "grade": "A+",
            "regret_gbp": 0.81,
        }
    )
    payload = get_savings_ledger_payload(coord)
    expected_std_sav = round(((50.20 + 44.0 * 25.36) / 100.0) - 0.58, 2)
    assert payload["total_savings_vs_standard_tariff_30d_gbp"] == pytest.approx(expected_std_sav, abs=0.02)
    assert payload["total_savings_vs_standard_tariff_30d_gbp"] < payload["total_savings_vs_no_battery_30d_gbp"] - 2.0
    publish_ledger_sensor_state(coord)
    assert coord.data["verified_30d_savings_gbp"] == pytest.approx(14.67, abs=0.02)
    assert coord.data["verified_30d_savings_attrs"]["total_savings_vs_standard_tariff_30d_gbp"] == pytest.approx(expected_std_sav, abs=0.02)
    assert coord.data["verified_30d_savings_attrs"]["basic_timer_legacy_days_30d"] == 1

    # 6. Frontend UI exposes the new honest baseline titles & columns
    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "30D TOTAL (VS STANDARD TARIFF)" in ge_txt
    assert "30D GRIDIQ GAIN (VS BASIC TIMER)" in ge_txt
    assert "<th>vs Standard</th><th>vs Timer</th>" in ge_txt


@pytest.mark.asyncio
async def test_beta39_ev_vehicle_swap_handshake_and_bounded_tomorrow_aware_retry(
    fake_hass: Any,
) -> None:
    """Verify rapid car swap resets handshake, tomorrow's BottlecapDave slots suppress retry, and retry is capped at 2 pulses."""
    import time as _time
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_EV1_CONTROL,
        CONF_EV1_MAX_AMPS,
        CONF_EV1_NAME,
        CONF_EV1_PLUGGED_ENTITY,
        CONF_EV1_SOC_ENTITY,
        CONF_EV2_CONTROL,
        CONF_EV2_MAX_AMPS,
        CONF_EV2_NAME,
        CONF_EV2_PLUGGED_ENTITY,
        CONF_EV2_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_POWER,
        CONF_EV_STATUS_ENTITY,
        CONF_SMART_SLOT_SENSOR,
        EV_BACKEND_VICTRON_GX,
        EV_CONTROL_GRIDIQ,
        EV_CONTROL_SUPPLIER_SMART,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_charge", "off")
    fake_hass.states.set("number.ev_amps", "32", {"min": 6, "max": 32})
    # Start with EV2 (non-IOG car) plugged in, Tesla (EV1) unplugged, and no planned dispatches
    fake_hass.states.set("binary_sensor.tesla_plugged", "off")
    fake_hass.states.set("sensor.tesla_soc", "55")
    fake_hass.states.set("binary_sensor.mini_plugged", "on")
    fake_hass.states.set("sensor.mini_soc", "80")
    fake_hass.states.set("binary_sensor.iog_slot", "off", {"planned_dispatches": []})
    fake_hass.states.set("binary_sensor.offpeak_now", "off")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_VICTRON_GX,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
            CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
            CONF_EV_CURRENT_LIMIT_ENTITY: "number.ev_amps",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_EV1_NAME: "Tesla",
            CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
            CONF_EV1_MAX_AMPS: 32,
            CONF_EV1_PLUGGED_ENTITY: "binary_sensor.tesla_plugged",
            CONF_EV1_SOC_ENTITY: "sensor.tesla_soc",
            CONF_EV2_NAME: "Mini",
            CONF_EV2_CONTROL: EV_CONTROL_GRIDIQ,
            CONF_EV2_MAX_AMPS: 16,
            CONF_EV2_PLUGGED_ENTITY: "binary_sensor.mini_plugged",
            CONF_EV2_SOC_ENTITY: "sensor.mini_soc",
        },
    )
    # Pin off-peak windows empty so test is deterministic at any CI clock hour
    coord.config["offpeak_periods"] = []

    async def _cancel_hs_task(c: Any) -> None:
        rt = getattr(c, "_ev_runtime", None) or {}
        task = rt.get("plugin_handshake_task")
        if task is not None:
            if hasattr(task, "done"):
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except BaseException:
                        pass
            elif hasattr(task, "close"):
                task.close()
        rt["plugin_handshake_in_progress"] = False
        rt["plugin_handshake_task"] = None

    # Step 1: Non-IOG car (Mini / ev2) is connected, and simulate stale plugin_handshake_done=True from overnight
    attrs1 = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs1["detected_vehicle_id"] == "ev2"
    coord._ev_runtime["plugin_handshake_done"] = True
    coord._ev_runtime["plugin_handshake_attempts"] = 1

    # Step 2: Rapid swap to Tesla (ev1) WITHOUT charger ever reporting Disconnected!
    fake_hass.states.set("binary_sensor.mini_plugged", "off")
    fake_hass.states.set("binary_sensor.tesla_plugged", "on")
    attrs2 = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs2["detected_vehicle_id"] == "ev1"
    assert attrs2["plugin_handshake_in_progress"] is True
    assert attrs2["plugin_handshake_attempts"] == 1
    assert attrs2["plugin_handshake_vehicle_id"] == "ev1"
    await _cancel_hs_task(coord)

    # Step 3: BottlecapDave reports slots allocated for TOMORROW -> MUST NOT trigger a 2nd pulse even after 10 minutes!
    tom_start = (dt_util.now() + timedelta(days=1)).replace(hour=1, minute=30, second=0, microsecond=0)
    tom_end = tom_start + timedelta(hours=3)
    fake_hass.states.set(
        "binary_sensor.iog_slot",
        "off",
        {"planned_dispatches": [{"start": tom_start.isoformat(), "end": tom_end.isoformat(), "source": "smart-charge"}]},
    )
    coord._ev_runtime["plugin_handshake_last_power_confirmed"] = True
    coord._ev_runtime["plugin_handshake_completed_mono"] = _time.monotonic() - 600.0  # 10 min ago
    attrs3 = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs3["upcoming_planned_dispatches_count"] == 1
    assert attrs3["plugin_handshake_in_progress"] is False
    assert attrs3["plugin_handshake_attempts"] == 1  # Still 1 — tomorrow's slots prevented duplicate pulse!

    # Step 4: No upcoming dispatches anywhere (today or tomorrow):
    #   4a) Only 2.5 minutes elapsed after power-confirmed Pulse #1 -> wait until 5 min (BottlecapDave 3m poll window)
    fake_hass.states.set("binary_sensor.iog_slot", "off", {"planned_dispatches": []})
    coord._ev_runtime["plugin_handshake_completed_mono"] = _time.monotonic() - 150.0  # 2.5 min ago
    attrs4a = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs4a["plugin_handshake_in_progress"] is False
    assert attrs4a["plugin_handshake_attempts"] == 1

    #   4b) 5+ minutes elapsed after power-confirmed Pulse #1 with zero dispatches -> triggers Retry 2/2!
    coord._ev_runtime["plugin_handshake_completed_mono"] = _time.monotonic() - 320.0  # 5m 20s ago
    attrs4b_5m = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs4b_5m["plugin_handshake_in_progress"] is True
    assert attrs4b_5m["plugin_handshake_attempts"] == 2
    assert "Retry 2/2" in coord.data["ev_status"]
    assert "Failsafe handshake retry (2/2)" in attrs4b_5m["reason"]
    await _cancel_hs_task(coord)

    #   4c) Reset attempts to 1 and verify 2.5 min elapsed after timeout_no_power Pulse #1 -> triggers Retry 2/2!
    coord._ev_runtime["plugin_handshake_attempts"] = 1
    coord._ev_runtime["plugin_handshake_last_power_confirmed"] = False
    coord._ev_runtime["plugin_handshake_completed_mono"] = _time.monotonic() - 150.0  # 2.5 min ago
    attrs4c = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs4c["plugin_handshake_in_progress"] is True
    assert attrs4c["plugin_handshake_attempts"] == 2
    assert "Retry 2/2" in coord.data["ev_status"]
    assert "Failsafe handshake retry (2/2)" in attrs4c["reason"]
    await _cancel_hs_task(coord)

    # Step 5: Cap strictly at 2 pulses max per vehicle session — even 15 minutes later with empty dispatches, NO 3rd pulse!
    coord._ev_runtime["plugin_handshake_completed_mono"] = _time.monotonic() - 900.0
    attrs5 = await async_run_ev_controller(coord, trigger_dispatcher_on_slot_change=False)
    assert attrs5["plugin_handshake_in_progress"] is False
    assert attrs5["plugin_handshake_attempts"] == 2


def test_beta39_dc_coupled_solar_clipping_headroom_opt_in_and_profitability() -> None:
    """Verify opt-in DC-coupled solar clipping leaves morning headroom when rescuing 0p clipped PV beats arbitrage, while AC-coupled default stays unchanged."""
    import json as _json
    from datetime import datetime as _dt
    from custom_components.gridiq.const import (
        CONF_PV_COUPLING,
        DEFAULT_PV_COUPLING,
        PV_COUPLING_AC,
        PV_COUPLING_DC,
    )
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    assert DEFAULT_PV_COUPLING == PV_COUPLING_AC

    # 8 kWp DC array on a 3.68 kW G98 export cap: 7.0 kW midday solar (10:00-15:00) vs 0.4 kW house load
    # Off-peak import 7.0p (00:00-05:30), peak import 28.0p, flat export 15.0p, 15 kWh battery starting at 20%
    rates_spec = {
        "pairing_id": "test_iog_flat",
        "supplier": "Octopus Energy",
        "label": "Test IOG + Flat Export",
        "short_label": "Test",
        "region": "B",
        "import_p": [7.0 if (i % 48) < 11 else 28.0 for i in range(96)],
        "export_p": [15.0] * 96,
        "offpeak_mask": [(i % 48) < 11 for i in range(96)],
        "standing_charge_p": 55.0,
        "import_is_dynamic": False,
        "export_is_dynamic": False,
        "supports_smart_slots": False,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "test",
        "export_source": "test",
        "forecast_slots_count": 0,
    }
    load_96 = [0.20] * 96  # 0.4 kW constant load (0.20 kWh per 30m slot)
    solar_96 = [3.50 if 20 <= (i % 48) < 30 else 0.0 for i in range(96)]  # 7.0 kW midday PV (3.5 kWh / 30m)

    common_kw = dict(
        start_sim_dt=_dt(2026, 6, 15, 0, 0),
        midnight_start_kwh=3.0,
        live_start_kwh=3.0,
        battery_capacity_kwh=15.0,
        floor_kwh=1.5,
        max_grid_charge_kwh=14.25,
        max_charge_rate_kw=3.68,
        max_export_rate_kw=3.68,
        efficiency_loss=0.83,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=True,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=load_96,
        solar_horizon=solar_96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
    )

    # 1. Default AC-coupled (dc_coupled_solar_clipping=False): assumes full solar export is paid -> charges high overnight
    res_ac = _solve_single_pairing_dp(
        rates_spec,
        dc_coupled_solar_clipping=False,
        ac_export_cap_kw=3.68,
        **common_kw,
    )
    # 2. Opt-in DC-coupled (dc_coupled_solar_clipping=True): excess PV above 3.68 kW is clipped at 0p -> leaves morning headroom!
    res_dc = _solve_single_pairing_dp(
        rates_spec,
        dc_coupled_solar_clipping=True,
        ac_export_cap_kw=3.68,
        **common_kw,
    )
    assert res_ac["dc_coupled_solar_clipping"] is False
    assert res_dc["dc_coupled_solar_clipping"] is True
    # Check morning SoC right before solar ramps (slot 18 = 09:00): DC-coupled must keep meaningfully lower SoC to absorb clipped midday PV!
    soc_ac_9am = float(res_ac["soc"][18][1])
    soc_dc_9am = float(res_dc["soc"][18][1])
    assert soc_dc_9am < soc_ac_9am - 10.0, f"Expected DC-coupled headroom at 09:00 ({soc_dc_9am}% vs AC {soc_ac_9am}%)"

    # 3. Profitability check: on a low-PV winter day (no solar exceeds 3.68 kW cap), DC-coupled behaves identically to AC-coupled!
    winter_kw = dict(common_kw, solar_horizon=[0.4 if 20 <= (i % 48) < 28 else 0.0 for i in range(96)])
    res_w_ac = _solve_single_pairing_dp(rates_spec, dc_coupled_solar_clipping=False, ac_export_cap_kw=3.68, **winter_kw)
    res_w_dc = _solve_single_pairing_dp(rates_spec, dc_coupled_solar_clipping=True, ac_export_cap_kw=3.68, **winter_kw)
    assert res_w_dc["clipped_solar_48h_kwh"] == 0.0
    assert abs(float(res_w_dc["soc"][11][1]) - float(res_w_ac["soc"][11][1])) <= 1.0

    # 4. Config Flow & Translations expose CONF_PV_COUPLING cleanly
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    cf_txt = (cc_dir / "config_flow.py").read_text(encoding="utf-8")
    assert CONF_PV_COUPLING in cf_txt or "CONF_PV_COUPLING" in cf_txt
    assert PV_COUPLING_DC in cf_txt or "PV_COUPLING_DC" in cf_txt
    en_data = _json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "pv_coupling" in en_data["config"]["step"]["inverter"]["data"]
    assert "pv_coupling" in en_data["options"]["step"]["inverter"]["data"]


def test_beta39_github_diagnostics_share_markdown_replay_and_workflow(tmp_path: Any) -> None:
    """Verify Share to GitHub UI, Markdown bundle extraction, --event-file --markdown CLI, and replay-diagnostics.yml workflow."""
    import json as _json
    import replay_bundle as _rb

    # 1. Extract bundle from Share-to-GitHub collapsible Markdown block
    sample = _rb.build_sample_bundle()
    md_post = (
        "### What happened?\nBattery did not export at 17:00.\n\n"
        "<details>\n<summary>GridIQ Debug Bundle</summary>\n\n"
        "<!-- gridiq-bundle -->\n```json\n"
        + _json.dumps(sample, indent=2)
        + "\n```\n</details>\n"
    )
    extracted = _rb.extract_bundle_from_markdown(md_post, allow_remote_attachment=False)
    assert extracted is not None
    assert extracted["schema_version"] == "1.0"
    assert _rb.extract_bundle_from_markdown("Just a regular Q&A question with no bundle.", allow_remote_attachment=False) is None

    # 2. Simulate GitHub Actions GITHUB_EVENT_PATH for a Discussion with a bundle -> --markdown --output
    ev_file = tmp_path / "discussion_event.json"
    out_md = tmp_path / "reply.md"
    ev_file.write_text(
        _json.dumps(
            {
                "discussion": {
                    "node_id": "D_kwDOTest123",
                    "number": 42,
                    "html_url": "https://github.com/CTRDevelopments/gridiq/discussions/42",
                    "body": md_post,
                }
            }
        ),
        encoding="utf-8",
    )
    rc = _rb.main(["--event-file", str(ev_file), "--markdown", "--branch", "dev", "--output", str(out_md)])
    assert rc == 0
    reply_txt = out_md.read_text(encoding="utf-8")
    assert "GridIQ Automated Triage & Replay Report" in reply_txt
    assert "replayed against `dev`" in reply_txt
    assert "Tier 2 Health Checks" in reply_txt
    assert "python -m tests.replay_bundle --github https://github.com/CTRDevelopments/gridiq/discussions/42" in reply_txt

    # Event with no bundle returns EXIT_NO_BUNDLE (3) so Actions stays silent on normal Q&A
    ev_empty = tmp_path / "empty_discussion.json"
    ev_empty.write_text(_json.dumps({"discussion": {"body": "Hello, how do I set up Solcast?"}}), encoding="utf-8")
    assert _rb.main(["--event-file", str(ev_empty), "--markdown"]) == _rb.EXIT_NO_BUNDLE

    # 3. Verify GitHub Actions workflow safety & structure
    root_dir = Path(__file__).resolve().parents[1]
    wf_path = root_dir / ".github" / "workflows" / "replay-diagnostics.yml"
    assert wf_path.exists()
    wf_txt = wf_path.read_text(encoding="utf-8")
    for tok in ("discussion:", "discussion_comment:", "issues:", "issue_comment:", "discussions: write", "addDiscussionComment", "/replay", "GITHUB_EVENT_PATH"):
        assert tok in wf_txt, f"Missing {tok} in replay-diagnostics.yml"
    # Security invariant: never interpolate untrusted user body directly into shell!
    assert "github.event.discussion.body" not in wf_txt
    assert "github.event.comment.body" not in wf_txt
    assert "github.event.issue.body" not in wf_txt

    # 4. Verify frontend Share to GitHub button targets ?category=diagnostics
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "Share to GitHub" in ge_txt
    assert "discussions/new?category=diagnostics" in ge_txt
    assert "<!-- gridiq-bundle -->" in ge_txt
    assert "data-diag-share" in ge_txt


# =============================================================================
# GIVENERGY LOCAL ADAPTER (GivTCP v2/v3 MQTT & givenergy_local Modbus) — beta.40
# =============================================================================


def test_beta40_givenergy_givtcp_discovery_auto_polarity_and_mqtt_false_positive_guard(
    fake_hass: Any,
) -> None:
    """Verify GivEnergy ignores unrelated MQTT brokers, auto-discovers GivTCP v3 entities, and auto-inverts signed power polarity."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.inverters.givenergy import GivEnergyInverterAdapter
    from custom_components.gridiq.adapters.registry import detect_default_inverter_adapter_id
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
        CONF_GIV_CHARGE_END1,
        CONF_GIV_CHARGE_START1,
        CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
        CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
        CONF_GIV_DISCHARGE_END1,
        CONF_GIV_DISCHARGE_START1,
        CONF_GIV_PAUSE_MODE_ENTITY,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_INVERT_GRID_POWER,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_POWER,
        CONF_WORK_MODE_ENTITY,
        INVERTER_BACKEND_GENERIC,
        INVERTER_BACKEND_GIVENERGY,
    )

    adapter = GivEnergyInverterAdapter()
    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg

    # 1. Generic non-GivEnergy MQTT sensor must NOT falsely detect GivEnergy
    fake_hass.states.set("sensor.zigbee2mqtt_living_room_temp", "21.5", {"unit_of_measurement": "°C"})
    reg.entities["sensor.zigbee2mqtt_living_room_temp"] = er.RegistryEntry(
        entity_id="sensor.zigbee2mqtt_living_room_temp", platform="mqtt", device_id="z2m_1"
    )
    assert adapter.is_available(fake_hass) is False
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_GENERIC

    # 2. Populate realistic GivTCP v3 MQTT entities
    giv_entities = [
        ("sensor.givtcp_ce2214g030_soc", "58", {"unit_of_measurement": "%", "device_class": "battery"}),
        ("sensor.givtcp_ce2214g030_battery_power", "1500", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.givtcp_ce2214g030_grid_power", "-800", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.givtcp_ce2214g030_pv_power", "2100", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.givtcp_ce2214g030_load_power", "4400", {"unit_of_measurement": "W", "device_class": "power"}),
        ("select.givtcp_ce2214g030_mode", "Eco", {"options": ["Eco", "Eco (Paused)", "Timed Demand", "Timed Export"]}),
        ("select.givtcp_ce2214g030_battery_pause_mode", "Disabled", {"options": ["Disabled", "PauseCharge", "PauseDischarge", "PauseBoth"]}),
        ("switch.givtcp_ce2214g030_enable_charge_schedule", "off", {}),
        ("switch.givtcp_ce2214g030_enable_discharge_schedule", "off", {}),
        ("switch.givtcp_ce2214g030_enable_discharge", "on", {}),
        ("switch.givtcp_ce2214g030_enable_charge_target", "on", {}),
        ("number.givtcp_ce2214g030_target_soc", "95", {"unit_of_measurement": "%", "min": 4, "max": 100}),
        ("number.givtcp_ce2214g030_battery_power_reserve", "10", {"unit_of_measurement": "%", "min": 4, "max": 100}),
        ("number.givtcp_ce2214g030_battery_charge_rate", "3600", {"unit_of_measurement": "W", "min": 0, "max": 3600}),
        ("number.givtcp_ce2214g030_battery_discharge_rate", "3600", {"unit_of_measurement": "W", "min": 0, "max": 3600}),
        ("select.givtcp_ce2214g030_charge_start_time_slot_1", "00:30:00", {"options": ["00:00:00", "00:30:00", "23:59:00"]}),
        ("select.givtcp_ce2214g030_charge_end_time_slot_1", "04:30:00", {"options": ["00:00:00", "04:30:00", "23:59:00"]}),
        ("select.givtcp_ce2214g030_discharge_start_time_slot_1", "16:00:00", {"options": ["00:00:00", "16:00:00", "23:59:00"]}),
        ("select.givtcp_ce2214g030_discharge_end_time_slot_1", "19:00:00", {"options": ["00:00:00", "19:00:00", "23:59:00"]}),
    ]
    for eid, state, attrs in giv_entities:
        fake_hass.states.set(eid, state, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid, platform="mqtt", device_id="givtcp_1", device_class=attrs.get("device_class")
        )

    assert adapter.is_available(fake_hass) is True
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_GIVENERGY

    found = adapter.discover(fake_hass)
    assert found[CONF_BATTERY_SOC] == "sensor.givtcp_ce2214g030_soc"
    assert found[CONF_BATTERY_POWER] == "sensor.givtcp_ce2214g030_battery_power"
    assert found[CONF_GRID_POWER] == "sensor.givtcp_ce2214g030_grid_power"
    assert found[CONF_PV_POWER] == "sensor.givtcp_ce2214g030_pv_power"
    assert found[CONF_HOME_POWER] == "sensor.givtcp_ce2214g030_load_power"
    assert found[CONF_INVERT_BATTERY_POWER] is True
    assert found[CONF_INVERT_GRID_POWER] is True
    assert found[CONF_WORK_MODE_ENTITY] == "select.givtcp_ce2214g030_mode"
    assert found[CONF_GIV_PAUSE_MODE_ENTITY] == "select.givtcp_ce2214g030_battery_pause_mode"
    assert found[CONF_FORCE_CHARGE_SWITCH_ENTITY] == "switch.givtcp_ce2214g030_enable_charge_schedule"
    assert found[CONF_FORCE_DISCHARGE_SWITCH_ENTITY] == "switch.givtcp_ce2214g030_enable_discharge_schedule"
    assert found[CONF_GIV_CHARGE_TARGET_SOC_ENTITY] == "number.givtcp_ce2214g030_target_soc"
    assert found[CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY] == "switch.givtcp_ce2214g030_enable_charge_target"
    assert found[CONF_MIN_SOC_ENTITY] == "number.givtcp_ce2214g030_battery_power_reserve"
    assert found[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.givtcp_ce2214g030_battery_charge_rate"
    assert found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.givtcp_ce2214g030_battery_discharge_rate"
    assert found[CONF_GIV_CHARGE_START1] == "select.givtcp_ce2214g030_charge_start_time_slot_1"
    assert found[CONF_GIV_CHARGE_END1] == "select.givtcp_ce2214g030_charge_end_time_slot_1"
    assert found[CONF_GIV_DISCHARGE_START1] == "select.givtcp_ce2214g030_discharge_start_time_slot_1"
    assert found[CONF_GIV_DISCHARGE_END1] == "select.givtcp_ce2214g030_discharge_end_time_slot_1"

    # Verify read_telemetry flips signs into GridIQ convention: Battery -1.5 kW (discharging), Grid +0.8 kW (importing)
    tel = adapter.read_telemetry(fake_hass, found)
    assert tel.battery_soc_pct == pytest.approx(58.0, abs=0.1)
    assert tel.battery_power_kw == pytest.approx(-1.5, abs=0.01)
    assert tel.grid_power_kw == pytest.approx(0.8, abs=0.01)
    assert tel.pv_power_kw == pytest.approx(2.1, abs=0.01)
    assert tel.home_power_kw == pytest.approx(4.4, abs=0.01)


@pytest.mark.asyncio
async def test_beta40_givenergy_charge_export_98pct_clamp_hold_and_safe_park_slot1_restore(
    fake_hass: Any,
) -> None:
    """Verify GivEnergy FORCE_CHARGE, FORCE_EXPORT (98% reserve clamp), PV-safe HOLD, SELF_USE recovery, and SAFE_PARK Slot 1 restore."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.givenergy import GivEnergyInverterAdapter
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
        CONF_GIV_CHARGE_END1,
        CONF_GIV_CHARGE_START1,
        CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
        CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
        CONF_GIV_DISCHARGE_END1,
        CONF_GIV_DISCHARGE_START1,
        CONF_GIV_PAUSE_MODE_ENTITY,
        CONF_MIN_SOC_ENTITY,
        CONF_WORK_MODE_ENTITY,
    )

    def _apply_all(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if not eid:
            return
        st = fake_hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if domain == "switch":
            fake_hass.states.set(eid, "on" if service == "turn_on" else "off", attrs)
        elif domain == "select" and service == "select_option":
            fake_hass.states.set(eid, str(data["option"]), attrs)
        elif domain == "number" and service == "set_value":
            fake_hass.states.set(eid, str(data["value"]), attrs)
        elif domain == "time" and service == "set_value":
            fake_hass.states.set(eid, str(data["time"]), attrs)

    fake_hass.services.on_call = _apply_all

    fake_hass.states.set("select.giv_mode", "Eco", {"options": ["Eco", "Eco (Paused)", "Timed Demand", "Timed Export"]})
    fake_hass.states.set("select.giv_pause", "Disabled", {"options": ["Disabled", "PauseCharge", "PauseDischarge", "PauseBoth"]})
    fake_hass.states.set("switch.giv_chg", "off")
    fake_hass.states.set("switch.giv_dis", "off")
    fake_hass.states.set("switch.giv_chg_tgt_sw", "off")
    fake_hass.states.set("number.giv_chg_soc", "100", {"unit_of_measurement": "%", "min": 4, "max": 100})
    fake_hass.states.set("number.giv_reserve", "10", {"unit_of_measurement": "%", "min": 4, "max": 100})
    fake_hass.states.set("number.giv_chg_rate", "3600", {"unit_of_measurement": "W", "min": 0, "max": 3600})
    fake_hass.states.set("number.giv_dis_rate", "3600", {"unit_of_measurement": "W", "min": 0, "max": 3600})
    fake_hass.states.set("select.giv_c_s1", "00:30:00", {"options": ["00:00:00", "00:30:00", "23:59:00"]})
    fake_hass.states.set("select.giv_c_e1", "04:30:00", {"options": ["00:00:00", "04:30:00", "23:59:00"]})
    fake_hass.states.set("time.giv_d_s1", "16:00:00")
    fake_hass.states.set("time.giv_d_e1", "19:00:00")

    cfg = {
        CONF_WORK_MODE_ENTITY: "select.giv_mode",
        CONF_GIV_PAUSE_MODE_ENTITY: "select.giv_pause",
        CONF_FORCE_CHARGE_SWITCH_ENTITY: "switch.giv_chg",
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY: "switch.giv_dis",
        CONF_GIV_CHARGE_TARGET_SOC_ENTITY: "number.giv_chg_soc",
        CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY: "switch.giv_chg_tgt_sw",
        CONF_MIN_SOC_ENTITY: "number.giv_reserve",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.giv_chg_rate",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.giv_dis_rate",
        CONF_GIV_CHARGE_START1: "select.giv_c_s1",
        CONF_GIV_CHARGE_END1: "select.giv_c_e1",
        CONF_GIV_DISCHARGE_START1: "time.giv_d_s1",
        CONF_GIV_DISCHARGE_END1: "time.giv_d_e1",
    }
    adapter = GivEnergyInverterAdapter()

    # 1. FORCE_CHARGE at 2.5 kW to 85%
    out_chg = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=2.5, target_soc_pct=85.0),
    )
    assert out_chg.applied is True
    assert fake_hass.states.get("switch.giv_chg").state == "on"
    assert fake_hass.states.get("switch.giv_dis").state == "off"
    assert fake_hass.states.get("switch.giv_chg_tgt_sw").state == "on"
    assert float(fake_hass.states.get("number.giv_chg_soc").state) == 85.0
    assert float(fake_hass.states.get("number.giv_chg_rate").state) == 2500.0
    assert fake_hass.states.get("select.giv_c_s1").state == "00:00:00"
    assert fake_hass.states.get("select.giv_c_e1").state == "23:59:00"

    # 2. FORCE_EXPORT at 3.0 kW with 100% reserve -> clamps to 98%, opens time.* Discharge Slot 1, Timed Export
    out_exp = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=3.0, target_soc_pct=100.0),
    )
    assert out_exp.applied is True
    assert fake_hass.states.get("switch.giv_chg").state == "off"
    assert fake_hass.states.get("switch.giv_dis").state == "on"
    assert fake_hass.states.get("select.giv_mode").state == "Timed Export"
    assert float(fake_hass.states.get("number.giv_reserve").state) == 98.0
    assert float(fake_hass.states.get("number.giv_dis_rate").state) == 3000.0
    assert fake_hass.states.get("time.giv_d_s1").state == "00:00:00"
    assert fake_hass.states.get("time.giv_d_e1").state == "23:59:00"

    # 3. PV-Safe HOLD_BATTERY -> schedules OFF, Eco (Paused) + PauseDischarge + 0 W discharge limit
    out_hold = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.HOLD_BATTERY),
    )
    assert out_hold.applied is True
    assert fake_hass.states.get("switch.giv_chg").state == "off"
    assert fake_hass.states.get("switch.giv_dis").state == "off"
    assert fake_hass.states.get("select.giv_mode").state == "Eco (Paused)"
    assert fake_hass.states.get("select.giv_pause").state == "PauseDischarge"
    assert float(fake_hass.states.get("number.giv_dis_rate").state) == 0.0

    # 4. SELF_USE recovers from 0 W hold -> clears pause, Eco, restores max discharge rate (3600 W)
    out_su = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.SELF_USE, target_soc_pct=20.0),
    )
    assert out_su.applied is True
    assert fake_hass.states.get("select.giv_mode").state == "Eco"
    assert fake_hass.states.get("select.giv_pause").state == "Disabled"
    assert float(fake_hass.states.get("number.giv_dis_rate").state) == 3600.0
    assert float(fake_hass.states.get("number.giv_reserve").state) == 20.0

    # 5. SAFE_PARK restores user's original Slot 1 windows (00:30/04:30 & 16:00/19:00) cleanly
    out_park = await adapter.async_execute_intent(
        fake_hass,
        cfg,
        InverterIntent(intent=InverterIntentType.SAFE_PARK, target_soc_pct=10.0),
    )
    assert out_park.applied is True
    assert fake_hass.states.get("select.giv_c_s1").state == "00:30:00"
    assert fake_hass.states.get("select.giv_c_e1").state == "04:30:00"
    assert fake_hass.states.get("time.giv_d_s1").state == "16:00:00"
    assert fake_hass.states.get("time.giv_d_e1").state == "19:00:00"


def test_beta40_givenergy_unit_scaling_config_flow_conflict_monitor_and_docs_wiring(
    fake_hass: Any,
) -> None:
    """Verify GivEnergy W/kW/% unit scaling, givenergy_local platform detection, Config Flow schema, conflict monitor & docs."""
    import json as _json
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.inverters.givenergy import GivEnergyInverterAdapter
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_GIV_CHARGE_START1,
        CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
        CONF_GIV_PAUSE_MODE_ENTITY,
        CONF_GIV_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        INVERTER_BACKEND_GIVENERGY,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    adapter = GivEnergyInverterAdapter()

    # 0. givenergy_local platform auto-detection (even without 'givtcp' in entity_id)
    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    fake_hass.states.set("sensor.battery_soc", "62", {"unit_of_measurement": "%", "device_class": "battery"})
    reg.entities["sensor.battery_soc"] = er.RegistryEntry(
        entity_id="sensor.battery_soc", platform="givenergy_local", device_id="giv_loc_1", device_class="battery"
    )
    assert adapter.is_available(fake_hass) is True

    # 1. Unit scaling (W, kW, % of 6.0 kW All-in-One)
    fake_hass.states.set("number.giv_w", "3600", {"unit_of_measurement": "W", "max": 6000})
    fake_hass.states.set("number.giv_kw", "3.6", {"unit_of_measurement": "kW", "max": 6.0})
    fake_hass.states.set("number.giv_pct", "100", {"unit_of_measurement": "%", "max": 100})
    cfg_aio = {CONF_GIV_RATED_POWER_KW: 6.0}
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg_aio, "number.giv_w", 3.0) == (3000.0, 75.0)
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg_aio, "number.giv_kw", 3.0) == (3.0, 0.075)
    assert adapter.convert_kw_to_entity_units(fake_hass, cfg_aio, "number.giv_pct", 3.0) == (50.0, 2.0)

    # 2. Config Flow schema exposes GivEnergy fields cleanly
    schema = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_GIVENERGY}, is_options=True)
    keys = {getattr(k, "schema", k) for k in schema.schema}
    for req_k in (CONF_GIV_PAUSE_MODE_ENTITY, CONF_GIV_CHARGE_TARGET_SOC_ENTITY, CONF_GIV_CHARGE_START1, CONF_GIV_RATED_POWER_KW):
        assert req_k in keys, f"Missing {req_k} in GivEnergy schema"

    # 3. Conflict Monitor watches GivEnergy entities
    watched_keys = {spec[0] for spec in _WATCH_SPECS}
    assert CONF_GIV_PAUSE_MODE_ENTITY in watched_keys
    assert CONF_GIV_CHARGE_TARGET_SOC_ENTITY in watched_keys

    # 4. Translations, manifest & docs wired
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    manifest = _json.loads((cc_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "givenergy_local" in manifest["after_dependencies"]
    en_data = _json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "giv_pause_mode_entity" in en_data["config"]["step"]["inverter"]["data"]
    assert "giv_pause_mode_entity" in en_data["options"]["step"]["inverter"]["data"]
    assert "GivEnergy" in (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "GivEnergy" in (root_dir / "README.md").read_text(encoding="utf-8")


def test_beta40_stale_entity_pruning_duplicate_migration_and_gentle_switch_removal(
    fake_hass: Any,
) -> None:
    """Verify startup prunes orphaned/retired GridIQ entities, cleans duplicate legacy migrations, and removes redundant gentle_offpeak_charging switch."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq import (
        _migrate_legacy_entity_unique_ids,
        _prune_stale_entities,
    )
    from custom_components.gridiq.const import DOMAIN
    from custom_components.gridiq.switch import SWITCHES

    # 1. Redundant switch.gridiq_gentle_off_peak_charging is retired (replaced by select.gridiq_off_peak_charge_mode)
    assert all(desc.key != "gentle_offpeak_charging" for desc in SWITCHES)

    coord = _make_coordinator(fake_hass, {})
    entry = coord.entry
    eid_prefix = f"{entry.entry_id}_"

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg

    def _add(entity_id: str, suffix: str, *, platform: str = DOMAIN, cfg_id: str | None = None) -> None:
        reg.entities[entity_id] = er.RegistryEntry(
            entity_id=entity_id,
            platform=platform,
            unique_id=f"{eid_prefix}{suffix}",
            config_entry_id=entry.entry_id if cfg_id is None else cfg_id,
        )

    # Active core entities that MUST survive pruning
    _add("sensor.gridiq_total_home_power", "total_home_power")
    _add("select.gridiq_off_peak_charge_mode", "offpeak_charge_mode")
    _add("switch.gridiq_dispatcher_enable", "dispatcher")
    _add("button.gridiq_dispatch_now", "dispatch_now")
    _add("number.gridiq_battery_capacity", "battery_size")

    # Superseded duplicate legacy entity alongside its migrated replacement
    _add("select.gridiq_eddi_boost_heater_element", "eddi_boost_target")
    _add("select.gridiq_solar_diverter_boost_target", "diverter_boost_target")

    # Retired ghost entities from earlier betas + retired gentle switch + disabled-module HP button
    _add("switch.gridiq_solar_spread_optimizer", "solar_spread_optimizer")
    _add("button.gridiq_find_best_solar_kernel", "find_best_solar_kernel")
    _add("switch.gridiq_gentle_off_peak_charging", "gentle_offpeak_charging")
    _add("button.gridiq_predict_heat_pump_load", "predict_hp")  # HP module disabled on this coord

    # Foreign entity on a different integration / config entry MUST NEVER be touched
    reg.entities["sensor.other_integration_power"] = er.RegistryEntry(
        entity_id="sensor.other_integration_power",
        platform="other_domain",
        unique_id="other_1",
        config_entry_id="other_entry",
    )

    # 2. Duplicate-aware migration removes the stranded eddi_boost_target duplicate
    _migrate_legacy_entity_unique_ids(fake_hass, entry)
    assert "select.gridiq_eddi_boost_heater_element" not in reg.entities
    assert "select.gridiq_solar_diverter_boost_target" in reg.entities

    # 3. Post-setup pruner removes every retired/ghost/disabled-module entity while keeping all active entities
    pruned = _prune_stale_entities(fake_hass, entry, coord)
    for ghost in (
        "switch.gridiq_solar_spread_optimizer",
        "button.gridiq_find_best_solar_kernel",
        "switch.gridiq_gentle_off_peak_charging",
        "button.gridiq_predict_heat_pump_load",
        "select.gridiq_solar_diverter_boost_target",  # HP/diverter disabled on this minimal coord
    ):
        assert ghost in pruned
        assert ghost not in reg.entities

    for active in (
        "sensor.gridiq_total_home_power",
        "select.gridiq_off_peak_charge_mode",
        "switch.gridiq_dispatcher_enable",
        "button.gridiq_dispatch_now",
        "number.gridiq_battery_capacity",
        "sensor.other_integration_power",
    ):
        assert active in reg.entities


@pytest.mark.asyncio
async def test_beta40_billing_direct_ac_load_kraken_ledger_sync_and_front_page_timer_alignment(
    fake_hass: Any,
) -> None:
    """Verify billing direct AC load integration (no inverter loss/meter jitter), efficiency-adjusted fallback, Kraken refresh sensor sync, Front Page VS TIMER alignment & legacy * markers."""
    import datetime as _dt
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_EV_POWER,
        CONF_EV_WIRING_POSITION,
        CONF_GRID_EXPORT_DAILY,
        CONF_GRID_IMPORT_DAILY,
        CONF_GRID_POWER,
        CONF_HOME_POWER,
        CONF_PV_POWER,
        CONF_TARIFF_REGION,
        EV_WIRING_AC_IN,
        EV_WIRING_AC_OUT,
    )
    from custom_components.gridiq.engines.billing import update_billing_in_memory

    # 1. Direct AC load meter present (home_power_derived=False):
    #    Heavy battery discharge/export + lagging export meter step MUST NOT inject phantom load!
    fake_hass.states.set("sensor.batt_soc", "70")
    fake_hass.states.set("sensor.pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.batt_pwr", "-10000", {"unit_of_measurement": "W"})  # discharging 10 kW DC
    fake_hass.states.set("sensor.grid_pwr", "-8000", {"unit_of_measurement": "W"})   # exporting 8 kW AC
    fake_hass.states.set("sensor.home_pwr", "1200", {"unit_of_measurement": "W"})    # real AC house load = 1.2 kW
    fake_hass.states.set("sensor.grid_imp_kwh", "10.0", {"unit_of_measurement": "kWh"})
    fake_hass.states.set("sensor.grid_exp_kwh", "5.0", {"unit_of_measurement": "kWh"})  # lagged (delta = 0!)
    fake_hass.states.set("sensor.ev_pwr", "7000", {"unit_of_measurement": "W"})

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_GRID_IMPORT_DAILY: "sensor.grid_imp_kwh",
            CONF_GRID_EXPORT_DAILY: "sensor.grid_exp_kwh",
            CONF_EV_POWER: "sensor.ev_pwr",
            CONF_EV_WIRING_POSITION: EV_WIRING_AC_OUT,
            CONF_ACTIVE_TARIFF_PAIRING: "octopus_iog__agile_outgoing",
            CONF_TARIFF_REGION: "B",
        },
    )
    t0 = _dt.datetime(2026, 12, 22, 16, 30, 0)
    t1 = _dt.datetime(2026, 12, 22, 17, 0, 0)  # 0.5h later
    update_billing_in_memory(coord, now=t0)
    update_billing_in_memory(coord, now=t1, settle_previous_rates=True)
    slot33 = coord.storage.data["daily_billing"]["slot_actuals"][33]
    # 1.2 kW * 0.5h = 0.60 kWh ONLY (NOT 5.0 kWh phantom load from lagging export meter / inverter loss!)
    assert slot33["load_kwh"] == pytest.approx(0.60, abs=0.01)

    # 1b. EV wired on AC-IN adds EV power directly without double-counting AC-OUT
    coord_acin = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_EV_POWER: "sensor.ev_pwr",
            CONF_EV_WIRING_POSITION: EV_WIRING_AC_IN,
        },
    )
    update_billing_in_memory(coord_acin, now=t0)
    update_billing_in_memory(coord_acin, now=t1, settle_previous_rates=True)
    # (1.2 + 7.0) kW * 0.5h = 4.10 kWh
    assert coord_acin.storage.data["daily_billing"]["slot_actuals"][33]["load_kwh"] == pytest.approx(4.10, abs=0.01)

    # 2. Derived fallback (no AC load meter): pure overnight grid-charge at 96% inverter eff
    #    10.0 kW AC grid import -> 9.6 kW DC into battery -> 0.4 kW inverter heat loss MUST NOT count as load!
    fake_hass.states.set("sensor.grid_pwr_2", "10000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.batt_pwr_2", "9600", {"unit_of_measurement": "W"})
    coord_der = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_BATTERY_POWER: "sensor.batt_pwr_2",
            CONF_GRID_POWER: "sensor.grid_pwr_2",
        },
    )
    coord_der.controls["inverter_efficiency"] = 0.96
    update_billing_in_memory(coord_der, now=t0)
    update_billing_in_memory(coord_der, now=t1, settle_previous_rates=True)
    assert coord_der.storage.data["daily_billing"]["slot_actuals"][33]["load_kwh"] == pytest.approx(0.0, abs=0.01)

    # 3. Kraken refresh re-publishes verified_30d_savings sensor immediately (fixes stale Ofgem £38.80 vs £37.28!)
    coord.storage.upsert_savings_ledger_entry(
        {
            "date": "2026-12-21",
            "operating_mode": "live",
            "actual_net_gbp": 1.07,
            "actual_adj_net_gbp": 1.07,
            "load_kwh": 60.0,
            "savings_vs_no_battery_gbp": 14.0,
            "gridiq_gain_vs_self_use_gbp": 13.69,
            "score_pct": 90.0,
            "grade": "A",
            "regret_gbp": 1.58,
        }
    )
    # Initial state before Kraken Flexible Octopus (B) cache arrives -> uses Ofgem 26.32p fallback
    from custom_components.gridiq.engines.savings_ledger import publish_ledger_sensor_state
    publish_ledger_sensor_state(coord)
    before_std = coord.data["verified_30d_savings_attrs"]["total_savings_vs_standard_tariff_30d_gbp"]
    expected_ofgem = round(((54.83 + 60.0 * 26.32) / 100.0) - 1.07, 2)
    assert before_std == pytest.approx(expected_ofgem, abs=0.02)

    # Simulate async_refresh_tariffs completing & populating Flexible Octopus (B) cache (25.36p / 50.20p)
    import custom_components.gridiq.coordinator as _co_mod

    async def _fake_refresh_cache(hass: Any, storage: Any, region: str, pids: Any, **kw: Any) -> dict[str, Any]:
        storage.data.setdefault("tariff_rate_cache", {})["octopus_flexible_import__B"] = {
            "product_id": "octopus_flexible_import",
            "product_code": "VAR-22-11-01",
            "region": "B",
            "standing_charge_p": 50.20,
            "rates": [{"valid_from": "2026-10-01T00:00:00Z", "valid_to": "2027-01-01T00:00:00Z", "value_inc_vat": 25.36}],
        }
        return {"region": region, "products_checked": 1}

    orig_rf = _co_mod.async_refresh_tariff_cache
    _co_mod.async_refresh_tariff_cache = _fake_refresh_cache  # type: ignore[assignment]
    try:
        await coord.async_refresh_tariffs(force=True)
    finally:
        _co_mod.async_refresh_tariff_cache = orig_rf  # type: ignore[assignment]

    expected_flex = round(((50.20 + 60.0 * 25.36) / 100.0) - 1.07, 2)
    assert coord.data["verified_30d_savings_attrs"]["total_savings_vs_standard_tariff_30d_gbp"] == pytest.approx(expected_flex, abs=0.02)
    assert coord.data["verified_30d_savings_gbp"] == pytest.approx(13.69, abs=0.02)  # vs Basic Timer primary state!
    assert coord.data["verified_30d_savings_attrs"]["basic_timer_legacy_days_30d"] == 1

    # 4. Frontend exposes VS TIMER · 30D badge & legacy * footnote
    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "VS TIMER · 30D" in ge_txt
    assert "VS TIMER* · 30D" in ge_txt
    assert "Pre-upgrade day(s) recorded before Basic Timer replay was added" in ge_txt
    assert "legacy*" in ge_txt


# =============================================================================
# BETA.41: DIAGNOSTICS FIXES, FULL 'BASIC TIMER' RENAME & UNIVERSAL OCPP CHARGER
# =============================================================================


def test_beta41_diagnostics_3phase_rates_unrecorded_hygiene_and_commissioning_key(
    fake_hass: Any,
) -> None:
    """Verify beta.41 fixes all 4 Health Check false positives using real storage.py & read_inverter_telemetry."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_GRID_POWER,
        CONF_GRID_POWER_L1,
        CONF_GRID_POWER_L2,
        CONF_GRID_POWER_L3,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        CONF_PV_POWER,
        PHASE_THREE,
    )
    from custom_components.gridiq.diagnostics import build_diagnostics_bundle, run_health_checks
    from custom_components.gridiq.sensor import GridIQSensor

    cfg = {
        CONF_PHASE_MODE: PHASE_THREE,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_PV_POWER: "sensor.gx_pv_pwr",
        CONF_GRID_POWER: "sensor.grid_power_victron",  # stale leftover 1P template mapping!
        CONF_GRID_POWER_L1: "sensor.gx_grid_l1",
        CONF_GRID_POWER_L2: "sensor.gx_grid_l2",
        CONF_GRID_POWER_L3: "sensor.gx_grid_l3",
        CONF_PHASE_L1: "sensor.gx_load_l1",
        CONF_PHASE_L2: "sensor.gx_load_l2",
        CONF_PHASE_L3: "sensor.gx_load_l3",
    }
    fake_hass.states.set("sensor.gx_soc", "76.0", {"unit_of_measurement": "%"})
    fake_hass.states.set("sensor.grid_power_victron", "unavailable", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_pv_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_batt_pwr", "-1500", {"unit_of_measurement": "W"})  # discharging 1.5 kW
    fake_hass.states.set("sensor.gx_grid_l1", "200", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_grid_l2", "100", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_grid_l3", "200", {"unit_of_measurement": "W"})  # +0.5 kW import
    fake_hass.states.set("sensor.gx_load_l1", "700", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_load_l2", "600", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.gx_load_l3", "700", {"unit_of_measurement": "W"})  # 2.0 kW load

    coord = _make_coordinator(fake_hass, cfg)
    coord.data["active_import_rate_gbp"] = 0.066
    coord.data["active_export_rate_gbp"] = 0.150
    coord.data["dispatcher_attrs"] = {
        "debug_status": "Standing By",
        "decision_summary": "Balanced 3-phase test",
        "hardware_applied": True,
    }
    # Bulky unrecorded simulator arrays (>110 KB raw!) with tiny recorded metadata
    assert "active_plan" in GridIQSensor._unrecorded_attributes
    coord.data["simulator_attrs"] = {
        "active_pairing_id": "octopus_iog__agile_outgoing",
        "active_plan": [{"slot": i, "note": "x" * 1200} for i in range(96)],
    }

    # Save real commissioning scorecards via storage.py's singular "commissioning_scorecard" key!
    coord.storage.save_commissioning_scorecard(
        "inverter", {"overall": "verified", "badge": "Inverter Verified (6/6)"}
    )
    coord.storage.save_commissioning_scorecard(
        "ev_charger", {"overall": "verified", "badge": "EV Charger Verified (4/4)"}
    )

    hc = run_health_checks(coord)
    hc_map = {c["id"]: c for c in hc["checks"]}
    assert hc["overall"] == "healthy", hc
    assert hc_map["sensors_available"]["status"] == "ok"
    assert "sensor.grid_power_victron" in hc_map["sensors_available"]["detail"]
    assert hc_map["power_balance"]["status"] == "ok"
    assert hc_map["tariffs_and_forecasts"]["status"] == "ok"
    assert "6.6p/kWh" in hc_map["tariffs_and_forecasts"]["detail"]
    assert hc_map["recorder_hygiene"]["status"] == "ok"
    assert "unrecorded arrays excluded from DB" in hc_map["recorder_hygiene"]["detail"]
    assert hc_map["commissioning"]["status"] == "ok"
    assert "Inverter Verified (6/6)" in hc_map["commissioning"]["detail"]
    assert "EV Charger Verified (4/4)" in hc_map["commissioning"]["detail"]

    # Oversized *recorded* attribute must still warn
    coord.data["simulator_attrs"]["recorded_blob"] = "x" * 15500
    hc_warn = run_health_checks(coord)
    assert {c["id"]: c for c in hc_warn["checks"]}["recorder_hygiene"]["status"] == "warn"
    coord.data["simulator_attrs"].pop("recorded_blob")

    bundle = build_diagnostics_bundle(fake_hass, coord, summary_only=False)
    assert bundle["coordinator_snapshot"]["active_import_rate_gbp"] == pytest.approx(0.066, abs=0.0001)
    assert bundle["coordinator_snapshot"]["active_export_rate_gbp"] == pytest.approx(0.150, abs=0.0001)
    assert bundle["commissioning"]["inverter"]["overall"] == "verified"

    # Zero leftover 'dumb' strings anywhere in repo code/docs/tests
    root_dir = Path(__file__).resolve().parents[1]
    for rel in (
        "custom_components/gridiq/engines/savings_ledger.py",
        "custom_components/gridiq/engines/annual_simulator.py",
        "custom_components/gridiq/frontend/gridiq-energy-card.js",
        "docs/USER_GUIDE.md",
    ):
        txt = (root_dir / rel).read_text(encoding="utf-8")
        assert "dumb" not in txt.lower(), f"Found leftover 'dumb' in {rel}"


@pytest.mark.asyncio
async def test_beta41_ocpp_zero_touch_discovery_safety_exclusions_and_control(
    fake_hass: Any,
) -> None:
    """Verify Universal OCPP charger discovery excludes availability/reset, modulates maximum_current, handles session_current_limit deferral, and maps OCPP statuses."""
    import json as _json
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import ChargerIntent, ChargerIntentType, ChargerState
    from custom_components.gridiq.adapters.chargers.ocpp import OCPPChargerAdapter
    from custom_components.gridiq.adapters.registry import detect_default_charger_adapter_id, get_charger_adapter
    from custom_components.gridiq.config_flow import _ev_schema
    from custom_components.gridiq.const import (
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_CHARGER_CONNECTED_STATES,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_PHASE_MODE,
        CONF_EV_POWER,
        CONF_EV_SESSION_ENERGY_ENTITY,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_OCPP,
        PHASE_SINGLE,
    )

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    ocpp_entities = [
        ("sensor.wallbox_power_active_import", "7200", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.wallbox_power_offered", "7400", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.wallbox_status_connector", "Preparing", {}),
        ("sensor.wallbox_stop_reason", "Local", {}),
        ("sensor.wallbox_energy_active_import_register", "124.5", {"unit_of_measurement": "kWh", "device_class": "energy"}),
        ("switch.wallbox_availability", "on", {}),
        ("switch.wallbox_charge_control", "off", {}),
        ("number.wallbox_session_current_limit", "unavailable", {"unit_of_measurement": "A", "min": 6, "max": 32}),
        ("number.wallbox_maximum_current", "32", {"unit_of_measurement": "A", "min": 6, "max": 32}),
    ]
    for eid, st, attrs in ocpp_entities:
        fake_hass.states.set(eid, st, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid, platform="ocpp", device_id="ocpp_1", device_class=attrs.get("device_class")
        )

    assert detect_default_charger_adapter_id(fake_hass) == EV_BACKEND_OCPP
    adapter = get_charger_adapter(EV_BACKEND_OCPP)
    assert isinstance(adapter, OCPPChargerAdapter)

    found = adapter.discover(fake_hass)
    assert found[CONF_EV_PHASE_MODE] == PHASE_SINGLE
    assert found[CONF_EV_POWER] == "sensor.wallbox_power_active_import"
    assert found[CONF_EV_STATUS_ENTITY] == "sensor.wallbox_status_connector"
    assert found[CONF_EV_SESSION_ENERGY_ENTITY] == "sensor.wallbox_energy_active_import_register"
    assert found[CONF_EV_CHARGE_SWITCH_ENTITY] == "switch.wallbox_charge_control"
    assert found[CONF_EV_CURRENT_LIMIT_ENTITY] == "number.wallbox_maximum_current"

    # Verify OCPP connector states map cleanly
    tel_prep = adapter.read_telemetry(fake_hass, found)
    assert tel_prep.state == ChargerState.CHARGING  # 7.2 kW live power wins!
    fake_hass.states.set("sensor.wallbox_power_active_import", "0", {"unit_of_measurement": "W"})
    assert adapter.read_telemetry(fake_hass, found).state == ChargerState.CONNECTED_IDLE
    for raw_st, exp in (
        ("Available", ChargerState.DISCONNECTED),
        ("SuspendedEV", ChargerState.CONNECTED_IDLE),
        ("SuspendedEVSE", ChargerState.CONNECTED_IDLE),
        ("Reserved", ChargerState.CONNECTED_IDLE),
        ("Finishing", ChargerState.CHARGED),
        ("Faulted", ChargerState.FAULT),
        ("Unavailable", ChargerState.UNKNOWN),
    ):
        fake_hass.states.set("sensor.wallbox_status_connector", raw_st)
        assert adapter.read_telemetry(fake_hass, found).state == exp, f"{raw_st} -> expected {exp}"

    def _apply_ocpp(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if not eid:
            return
        st = fake_hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if domain == "switch":
            fake_hass.states.set(eid, "on" if service == "turn_on" else "off", attrs)
        elif domain == "number" and service == "set_value":
            fake_hass.states.set(eid, str(data["value"]), attrs)

    fake_hass.services.on_call = _apply_ocpp
    out_start = await adapter.async_execute_intent(
        fake_hass, found, ChargerIntent(intent=ChargerIntentType.START, target_amps=16)
    )
    assert out_start.applied is True
    assert fake_hass.states.get("switch.wallbox_charge_control").state == "on"
    assert float(fake_hass.states.get("number.wallbox_maximum_current").state) == 16.0

    out_stop = await adapter.async_execute_intent(
        fake_hass, found, ChargerIntent(intent=ChargerIntentType.STOP)
    )
    assert out_stop.applied is True
    assert fake_hass.states.get("switch.wallbox_charge_control").state == "off"

    # Session-only current limit unavailable before transaction starts -> START still turns on switch cleanly!
    sess_cfg = dict(found, **{CONF_EV_CURRENT_LIMIT_ENTITY: "number.wallbox_session_current_limit"})
    out_sess = await adapter.async_execute_intent(
        fake_hass, sess_cfg, ChargerIntent(intent=ChargerIntentType.START, target_amps=10)
    )
    assert out_sess.applied is True
    assert out_sess.details.get("session_limit_deferred") is True
    assert fake_hass.states.get("switch.wallbox_charge_control").state == "on"

    # Verify config_flow hides custom CSV states for OCPP & manifest/docs wired
    ev_schema = _ev_schema({CONF_EV_CHARGER_BACKEND: EV_BACKEND_OCPP}, hass=fake_hass)
    ev_keys = {getattr(k, "schema", k) for k in ev_schema.schema}
    assert CONF_EV_CHARGER_CONNECTED_STATES not in ev_keys
    root_dir = Path(__file__).resolve().parents[1]
    manifest = _json.loads((root_dir / "custom_components" / "gridiq" / "manifest.json").read_text(encoding="utf-8"))
    assert "ocpp" in manifest["after_dependencies"]
    assert "Universal OCPP" in (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "Universal OCPP" in (root_dir / "README.md").read_text(encoding="utf-8")


# =============================================================================
# BETA.42: OPT-IN READ-ONLY HOME ASSISTANT ASSIST & MCP LLM API
# =============================================================================


@pytest.mark.asyncio
async def test_beta42_llm_api_toggle_gating_live_disable_and_unload_cleanup(
    fake_hass: Any,
) -> None:
    """Verify GridIQ (Read-Only) stays unregistered when enable_llm_api is OFF, declares HA 2026.10+ read-only ToolAnnotations, enforces live disabling on cached instances (HA 2026.11), and unregisters on unload."""
    from homeassistant.helpers import llm as ha_llm
    from custom_components.gridiq.const import (
        CONF_ENABLE_LLM_API,
        DEFAULT_ENABLE_LLM_API,
        DOMAIN,
        LLM_API_ID,
        LLM_API_NAME,
    )
    from custom_components.gridiq.llm_api import sync_llm_api_registration

    assert DEFAULT_ENABLE_LLM_API is False

    # 1. Default OFF: nothing registered
    coord_off = _make_coordinator(fake_hass, {})
    fake_hass.data.setdefault(DOMAIN, {})[coord_off.entry.entry_id] = coord_off
    assert sync_llm_api_registration(fake_hass) is False
    assert getattr(fake_hass, "_llm_apis", {}) == {}

    # 2. Opt-in ON: registers GridIQ (Read-Only) with 5 strictly read-only tools
    coord_on = _make_coordinator(fake_hass, {CONF_ENABLE_LLM_API: True})
    fake_hass.data[DOMAIN][coord_on.entry.entry_id] = coord_on
    assert sync_llm_api_registration(fake_hass) is True
    api = fake_hass._llm_apis[LLM_API_ID]
    assert api.name == LLM_API_NAME

    ctx = ha_llm.LLMContext(platform="mcp_server")
    instance = await api.async_get_api_instance(ctx)
    tool_map = {t.name: t for t in instance.tools}
    assert set(tool_map.keys()) == {
        "gridiq_get_system_status",
        "gridiq_explain_decisions",
        "gridiq_get_plan",
        "gridiq_get_savings_summary",
        "gridiq_get_health_check",
    }
    for t in instance.tools:
        assert t.integration == DOMAIN
        assert bool(t.title)
        assert t.annotations is not None
        assert t.annotations.read_only is True
        assert t.annotations.destructive is False
        assert t.annotations.idempotent is True
        assert t.annotations.open_world is False

    # 3. Live disable guard: flipping enable_llm_api -> False blocks even the already-cached APIInstance immediately!
    coord_on.entry.options = {CONF_ENABLE_LLM_API: False}
    res_blocked = await tool_map["gridiq_get_system_status"].async_call(
        fake_hass, ha_llm.ToolInput(tool_name="gridiq_get_system_status", tool_args={}), ctx
    )
    assert isinstance(res_blocked, ha_llm.ToolResult)
    assert "disabled" in res_blocked.data["error"].lower()

    # 4. Sync after disable / unload unregisters the API cleanly
    assert sync_llm_api_registration(fake_hass) is False
    assert LLM_API_ID not in fake_hass._llm_apis


@pytest.mark.asyncio
async def test_beta42_llm_tools_read_only_privacy_compression_and_response_services(
    fake_hass: Any,
) -> None:
    """Verify all 5 read-only tools return ToolResult, filter around_time, compress DP rows, leak zero secrets, and register in Options Flow + services.yaml."""
    import json as _json
    from homeassistant.helpers import llm as ha_llm
    from custom_components.gridiq import _async_register_services
    from custom_components.gridiq.config_flow import GridIQOptionsFlowHandler
    from custom_components.gridiq.const import (
        CONF_AXLE_API_TOKEN,
        CONF_BATTERY_SOC,
        CONF_ENABLE_LLM_API,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_TARIFF_POSTCODE,
        DOMAIN,
        LLM_API_ID,
    )
    from custom_components.gridiq.engines.decision_timeline import record_decision_event
    from custom_components.gridiq.llm_api import sync_llm_api_registration

    fake_hass.states.set("sensor.test_soc", "78.0", {"unit_of_measurement": "%"})
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_LLM_API: True,
            CONF_BATTERY_SOC: "sensor.test_soc",
            CONF_AXLE_API_TOKEN: "sk_live_secret_token_abc123",
            CONF_TARIFF_POSTCODE: "DE65 6AA",
            CONF_FLEX_NOTIFY_TARGETS: ["mobile_app_phone"],
        },
    )
    coord.data["active_import_rate_gbp"] = 0.066
    coord.data["active_export_rate_gbp"] = 0.236
    coord.data["daily_net_electricity_cost_gbp"] = 1.45
    coord.data["dispatcher_attrs"] = {
        "debug_status": "Exporting",
        "decision_summary": "Agile peak export 7.5 kW @ 23.6p",
        "decision_reason_code": "force_export",
        "hardware_applied": True,
        "runway_hours_remaining": 10.8,
    }
    coord.data["simulator_attrs"] = {
        "active_pairing_id": "iog_agile",
        "active_pairing_label": "IOG + Agile Outgoing",
        "break_even_export_p": 14.2,
        "peak_charge_trigger_p": 18.0,
        "end_of_day_soc_pct": 22.0,
        "comparison_summaries": [
            {"pairing_id": "iog_agile", "label": "IOG + Agile Outgoing", "today_net_gbp": 2.65, "total_48h_net_gbp": 5.10, "is_active": True, "is_best_48h": True, "carryover_kwh": 3.5, "carryover_note": "Holding for tomorrow"},
        ],
        "active_plan": [
            {"time": "Tue 16:00", "state": "─", "window_type": "peak", "kw": 0.0, "import_p": 28.0, "export_p": 12.0, "soc": 80.0, "reason": "Holding"},
            {"time": "Tue 16:30", "state": "📤", "window_type": "peak", "kw": 7.5, "import_p": 28.0, "export_p": 23.6, "soc": 80.0, "reason": "Optimal 48h DP export"},
            {"time": "Tue 17:00", "state": "📤", "window_type": "peak", "kw": 7.5, "import_p": 28.0, "export_p": 23.6, "soc": 65.0, "reason": "Optimal 48h DP export"},
            {"time": "Tue 17:30", "state": "─", "window_type": "peak", "kw": 0.0, "import_p": 28.0, "export_p": 14.0, "soc": 50.0, "reason": "Holding"},
        ],
    }
    coord.storage.upsert_savings_ledger_entry(
        {
            "date": "2026-12-21",
            "operating_mode": "live",
            "actual_net_gbp": 1.07,
            "actual_adj_net_gbp": 1.07,
            "load_kwh": 55.0,
            "savings_vs_standard_tariff_gbp": 13.95,
            "gridiq_gain_vs_basic_timer_gbp": 4.25,
            "oracle_net_gbp": -0.56,
            "score_pct": 90.0,
            "grade": "A",
            "regret_gbp": 1.58,
            "reason_label": "Spot On",
        }
    )
    import time as _time
    _now_utc = datetime.datetime.now(datetime.timezone.utc)
    _exp_dt = _now_utc.replace(hour=16, minute=30, second=0, microsecond=0)
    if _exp_dt > _now_utc:
        _exp_dt -= datetime.timedelta(days=1)
    _ev_dt = _now_utc.replace(hour=7, minute=15, second=0, microsecond=0)
    if _ev_dt > _now_utc:
        _ev_dt -= datetime.timedelta(days=1)
    record_decision_event(coord, category="inverter", title="Timed Export Started", detail="Exporting 7.5 kW at 23.6p", now_iso=_exp_dt.isoformat(), now_ts=_exp_dt.timestamp())
    record_decision_event(coord, category="ev", title="EV Unplugged", detail="Session ended", now_iso=_ev_dt.isoformat(), now_ts=_ev_dt.timestamp())

    fake_hass.data.setdefault(DOMAIN, {})[coord.entry.entry_id] = coord
    assert sync_llm_api_registration(fake_hass) is True

    # Call all 5 tools directly via APIInstance and verify zero secrets/tokens/postcodes leak
    ctx = ha_llm.LLMContext(platform="conversation")
    inst = await fake_hass._llm_apis[LLM_API_ID].async_get_api_instance(ctx)
    tools = {t.name: t for t in inst.tools}

    st_res = (await tools["gridiq_get_system_status"].async_call(fake_hass, ha_llm.ToolInput("gridiq_get_system_status", {}), ctx)).data
    ev_res = (await tools["gridiq_explain_decisions"].async_call(fake_hass, ha_llm.ToolInput("gridiq_explain_decisions", {"around_time": "16:30", "window_minutes": 60}), ctx)).data
    pl_res = (await tools["gridiq_get_plan"].async_call(fake_hass, ha_llm.ToolInput("gridiq_get_plan", {"day": "today"}), ctx)).data
    sv_res = (await tools["gridiq_get_savings_summary"].async_call(fake_hass, ha_llm.ToolInput("gridiq_get_savings_summary", {"days_limit": 7}), ctx)).data
    hc_res = (await tools["gridiq_get_health_check"].async_call(fake_hass, ha_llm.ToolInput("gridiq_get_health_check", {}), ctx)).data

    assert st_res["telemetry"]["battery_soc_pct"] == 78.0
    assert st_res["rates"]["export_rate_p_kwh"] == pytest.approx(23.6, abs=0.1)
    assert len(ev_res["events"]) == 1 and "Export" in ev_res["events"][0]["title"]
    assert len(pl_res["today_blocks"]) == 3
    exp_blk = pl_res["today_blocks"][1]
    assert exp_blk["action"] == "export" and exp_blk["start"] == "16:30" and exp_blk["end"] == "17:30" and exp_blk["slots"] == 2
    assert sv_res["gridiq_gain_vs_basic_timer_30d_gbp"] == pytest.approx(4.25, abs=0.01)
    assert hc_res["total"] >= 6

    combined_dump = _json.dumps([st_res, ev_res, pl_res, sv_res, hc_res])
    for secret in ("sk_live_secret_token_abc123", "DE65 6AA", "mobile_app_phone", "axle_api_token", "tariff_postcode"):
        assert secret not in combined_dump, f"Secret leaked in LLM payload: {secret}"

    # Companion read-only response services register & respond cleanly via ServiceCall
    _async_register_services(fake_hass)
    for srv in ("get_system_status", "get_decision_timeline", "get_plan", "get_savings_summary", "get_health_check"):
        assert fake_hass.services.has_service(DOMAIN, srv), f"Missing service {srv}"
    svc_status = await fake_hass.services.async_call(DOMAIN, "get_system_status", {}, return_response=True)
    svc_ev = await fake_hass.services.async_call(DOMAIN, "get_decision_timeline", {"around_time": "16:30", "window_minutes": 60}, return_response=True)
    svc_plan = await fake_hass.services.async_call(DOMAIN, "get_plan", {"day": "today"}, return_response=True)
    svc_sav = await fake_hass.services.async_call(DOMAIN, "get_savings_summary", {"days_limit": 7}, return_response=True)
    svc_hc = await fake_hass.services.async_call(DOMAIN, "get_health_check", {}, return_response=True)
    assert svc_status["telemetry"]["battery_soc_pct"] == 78.0
    assert len(svc_ev["events"]) == 1
    assert isinstance(svc_plan, dict) and len(svc_plan["today_blocks"]) == 3
    assert svc_sav["gridiq_gain_vs_basic_timer_30d_gbp"] == pytest.approx(4.25, abs=0.01)
    assert svc_hc["total"] >= 6

    # Verify Options Flow exposes ai_assist step & translations cleanly
    flow = GridIQOptionsFlowHandler()
    flow.hass = fake_hass
    flow.config_entry = coord.entry
    init_res = await flow.async_step_init()
    assert "ai_assist" in init_res["menu_options"]
    ai_form = await flow.async_step_ai_assist()
    assert CONF_ENABLE_LLM_API in {getattr(k, "schema", k) for k in ai_form["data_schema"].schema}
    saved = await flow.async_step_ai_assist({CONF_ENABLE_LLM_API: True})
    assert flow._updated[CONF_ENABLE_LLM_API] is True
    assert saved["step_id"] == "section_saved"

    root_dir = Path(__file__).resolve().parents[1]
    en_data = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "ai_assist" in en_data["options"]["step"]["init"]["menu_options"]
    assert "enable_llm_api" in en_data["options"]["step"]["ai_assist"]["data"]
    assert "get_decision_timeline:" in (root_dir / "custom_components" / "gridiq" / "services.yaml").read_text(encoding="utf-8")
    assert "GridIQ (Read-Only)" in (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    coord.entry.options = {CONF_ENABLE_LLM_API: False}
    sync_llm_api_registration(fake_hass)


# =============================================================================
# BETA.43: FOXESS LOCAL MODBUS ADAPTER (`nathanmarlor/foxess_modbus`)
# =============================================================================


def test_beta43_foxess_discovery_auto_polarity_and_split_vs_power_limits(
    fake_hass: Any,
) -> None:
    """Verify FoxESS auto-detects strictly on `foxess_modbus`, inverts `invbatpower`, prefers split grid sensors & W/kW force limits over A sliders."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.inverters.foxess import FoxESSInverterAdapter
    from custom_components.gridiq.adapters.registry import detect_default_inverter_adapter_id
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_BATTERY_TEMP,
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FOX_MAX_SOC_ENTITY,
        CONF_GRID_EXPORT_POWER,
        CONF_GRID_IMPORT_POWER,
        CONF_HOME_POWER,
        CONF_INVERT_BATTERY_POWER,
        CONF_MIN_SOC_ENTITY,
        CONF_PV_DAILY,
        CONF_PV_POWER,
        CONF_WORK_MODE_ENTITY,
        INVERTER_BACKEND_FOXESS,
    )

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    fox_entities = [
        ("sensor.foxess_modbus_battery_soc", "64", {"unit_of_measurement": "%", "device_class": "battery"}),
        ("sensor.foxess_modbus_invbatpower", "2400", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.foxess_modbus_invbatvolt", "240.0", {"unit_of_measurement": "V", "device_class": "voltage"}),
        ("sensor.foxess_modbus_battery_temp", "19.5", {"unit_of_measurement": "°C", "device_class": "temperature"}),
        ("sensor.foxess_modbus_pv_power_now", "3.1", {"unit_of_measurement": "kW", "device_class": "power"}),
        ("sensor.foxess_modbus_solar_energy_today", "8.4", {"unit_of_measurement": "kWh", "device_class": "energy"}),
        ("sensor.foxess_modbus_grid_consumption", "0.5", {"unit_of_measurement": "kW", "device_class": "power"}),
        ("sensor.foxess_modbus_feed_in", "0.0", {"unit_of_measurement": "kW", "device_class": "power"}),
        ("sensor.foxess_modbus_load_power", "6.0", {"unit_of_measurement": "kW", "device_class": "power"}),
        ("select.foxess_modbus_work_mode", "Self Use", {"options": ["Self Use", "Feed-in First", "Back-up", "Force Charge", "Force Discharge"]}),
        ("number.foxess_modbus_min_soc_on_grid", "10", {"unit_of_measurement": "%", "min": 10, "max": 100}),
        ("number.foxess_modbus_max_soc", "100", {"unit_of_measurement": "%", "min": 10, "max": 100}),
        ("number.foxess_modbus_max_charge_current", "35", {"unit_of_measurement": "A", "min": 0, "max": 50}),
        ("number.foxess_modbus_force_charge_power", "5000", {"unit_of_measurement": "W", "min": 0, "max": 6000}),
        ("number.foxess_modbus_max_discharge_current", "35", {"unit_of_measurement": "A", "min": 0, "max": 50}),
        ("number.foxess_modbus_force_discharge_power", "5000", {"unit_of_measurement": "W", "min": 0, "max": 6000}),
    ]
    for eid, st, attrs in fox_entities:
        fake_hass.states.set(eid, st, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid, platform="foxess_modbus", device_id="fox_1", device_class=attrs.get("device_class")
        )

    adapter = FoxESSInverterAdapter()
    assert adapter.is_available(fake_hass) is True
    assert detect_default_inverter_adapter_id(fake_hass) == INVERTER_BACKEND_FOXESS

    found = adapter.discover(fake_hass)
    assert found[CONF_BATTERY_SOC] == "sensor.foxess_modbus_battery_soc"
    assert found[CONF_BATTERY_POWER] == "sensor.foxess_modbus_invbatpower"
    assert found[CONF_INVERT_BATTERY_POWER] is True
    assert found[CONF_BATTERY_VOLTAGE_ENTITY] == "sensor.foxess_modbus_invbatvolt"
    assert found[CONF_BATTERY_TEMP] == "sensor.foxess_modbus_battery_temp"
    assert found[CONF_PV_POWER] == "sensor.foxess_modbus_pv_power_now"
    assert found[CONF_PV_DAILY] == "sensor.foxess_modbus_solar_energy_today"
    assert found[CONF_GRID_IMPORT_POWER] == "sensor.foxess_modbus_grid_consumption"
    assert found[CONF_GRID_EXPORT_POWER] == "sensor.foxess_modbus_feed_in"
    assert found[CONF_HOME_POWER] == "sensor.foxess_modbus_load_power"
    assert found[CONF_WORK_MODE_ENTITY] == "select.foxess_modbus_work_mode"
    assert found[CONF_MIN_SOC_ENTITY] == "number.foxess_modbus_min_soc_on_grid"
    assert found[CONF_FOX_MAX_SOC_ENTITY] == "number.foxess_modbus_max_soc"
    assert found[CONF_CHARGE_POWER_LIMIT_ENTITY] == "number.foxess_modbus_force_charge_power"
    assert found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] == "number.foxess_modbus_force_discharge_power"

    tel = adapter.read_telemetry(fake_hass, found)
    assert tel.battery_soc_pct == pytest.approx(64.0, abs=0.1)
    assert tel.battery_power_kw == pytest.approx(-2.4, abs=0.01)
    assert tel.grid_power_kw == pytest.approx(0.5, abs=0.01)
    assert tel.pv_power_kw == pytest.approx(3.1, abs=0.01)
    assert tel.home_power_kw == pytest.approx(6.0, abs=0.01)


@pytest.mark.asyncio
async def test_beta43_foxess_charge_export_98pct_clamp_backup_hold_charge_period_and_safe_park(
    fake_hass: Any,
) -> None:
    """Verify FoxESS FORCE_CHARGE (+ optional charge_period), FORCE_EXPORT (98% clamp + Feed-in fallback), Back-up HOLD, SELF_USE recovery & SAFE_PARK."""
    from custom_components.gridiq.adapters.base import InverterIntent, InverterIntentType
    from custom_components.gridiq.adapters.inverters.foxess import FoxESSInverterAdapter
    from custom_components.gridiq.const import (
        CONF_CHARGE_POWER_LIMIT_ENTITY,
        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
        CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
        CONF_FOX_MAX_SOC_ENTITY,
        CONF_MIN_SOC_ENTITY,
        CONF_WORK_MODE_ENTITY,
    )

    cp_calls: list[dict[str, Any]] = []

    def _apply_all(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "foxess_modbus" and service == "update_charge_period":
            cp_calls.append(dict(data))
            return
        eid = data.get("entity_id")
        if not eid:
            return
        st = fake_hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if domain == "select" and service == "select_option":
            fake_hass.states.set(eid, str(data["option"]), attrs)
        elif domain == "number" and service == "set_value":
            fake_hass.states.set(eid, str(data["value"]), attrs)

    fake_hass.services.set_available("foxess_modbus", "update_charge_period", True)
    fake_hass.services.on_call = _apply_all

    fake_hass.states.set("select.fox_mode", "Self Use", {"options": ["Self Use", "Feed-in First", "Back-up", "Force Charge", "Force Discharge"]})
    fake_hass.states.set("number.fox_min_soc", "10", {"unit_of_measurement": "%", "min": 10, "max": 100})
    fake_hass.states.set("number.fox_max_soc", "100", {"unit_of_measurement": "%", "min": 10, "max": 100})
    fake_hass.states.set("number.fox_chg_pwr", "5000", {"unit_of_measurement": "W", "min": 0, "max": 6000})
    fake_hass.states.set("number.fox_dis_pwr", "5000", {"unit_of_measurement": "W", "min": 0, "max": 6000})

    cfg = {
        CONF_WORK_MODE_ENTITY: "select.fox_mode",
        CONF_MIN_SOC_ENTITY: "number.fox_min_soc",
        CONF_FOX_MAX_SOC_ENTITY: "number.fox_max_soc",
        CONF_CHARGE_POWER_LIMIT_ENTITY: "number.fox_chg_pwr",
        CONF_DISCHARGE_POWER_LIMIT_ENTITY: "number.fox_dis_pwr",
        CONF_FOX_CHARGE_PERIOD_INVERTER_ID: "fox_dev_1234",
    }
    adapter = FoxESSInverterAdapter()

    # 1. FORCE_CHARGE at 3.0 kW to 85%
    out_chg = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.0, target_soc_pct=85.0)
    )
    assert out_chg.applied is True
    assert fake_hass.states.get("select.fox_mode").state == "Force Charge"
    assert float(fake_hass.states.get("number.fox_max_soc").state) == 85.0
    assert float(fake_hass.states.get("number.fox_chg_pwr").state) == 3000.0
    assert cp_calls[-1]["enable_force_charge"] is True and cp_calls[-1]["end"] == "23:59"

    # 2. FORCE_EXPORT at 4.0 kW with 100% reserve request -> clamps min_soc to 98%
    out_exp = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.FORCE_EXPORT, target_power_kw=4.0, target_soc_pct=100.0)
    )
    assert out_exp.applied is True
    assert cp_calls[-1]["enable_force_charge"] is False
    assert fake_hass.states.get("select.fox_mode").state == "Force Discharge"
    assert float(fake_hass.states.get("number.fox_min_soc").state) == 98.0
    assert float(fake_hass.states.get("number.fox_dis_pwr").state) == 4000.0

    # 3. PV-Safe HOLD_BATTERY -> Back-up + 0 W discharge limit
    out_hold = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.HOLD_BATTERY)
    )
    assert out_hold.applied is True
    assert fake_hass.states.get("select.fox_mode").state == "Back-up"
    assert float(fake_hass.states.get("number.fox_dis_pwr").state) == 0.0

    # 4. SELF_USE recovers discharge limit automatically (max=6000 W) and returns to Self Use
    out_su = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SELF_USE, target_soc_pct=15.0)
    )
    assert out_su.applied is True
    assert fake_hass.states.get("select.fox_mode").state == "Self Use"
    assert float(fake_hass.states.get("number.fox_dis_pwr").state) == 6000.0
    assert float(fake_hass.states.get("number.fox_min_soc").state) == 15.0

    # 5. SAFE_PARK restores max_soc=100% and clears charge_period cleanly
    out_park = await adapter.async_execute_intent(
        fake_hass, cfg, InverterIntent(intent=InverterIntentType.SAFE_PARK, target_soc_pct=10.0)
    )
    assert out_park.applied is True
    assert float(fake_hass.states.get("number.fox_max_soc").state) == 100.0
    assert cp_calls[-1]["enable_force_charge"] is False


def test_beta43_foxess_hv_voltage_scaling_config_flow_conflict_monitor_and_docs_wiring(
    fake_hass: Any,
) -> None:
    """Verify FoxESS uses live HV invbatvolt (200 V fallback, never 51.2 V) for amp scaling, exposes Config Flow fields, conflict monitor & docs."""
    import json as _json
    from custom_components.gridiq.adapters.inverters.foxess import FoxESSInverterAdapter
    from custom_components.gridiq.config_flow import _unified_inverter_schema
    from custom_components.gridiq.const import (
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
        CONF_FOX_MAX_SOC_ENTITY,
        CONF_FOX_RATED_POWER_KW,
        CONF_INVERTER_BACKEND,
        INVERTER_BACKEND_FOXESS,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    adapter = FoxESSInverterAdapter()

    # HV amp scaling: 3.0 kW @ 250 V = 12.0 A; fallback @ 200 V = 15.0 A (NOT ~59 A @ 51.2 V!)
    fake_hass.states.set("number.fox_a", "35", {"unit_of_measurement": "A", "max": 50})
    fake_hass.states.set("number.fox_kw", "5.0", {"unit_of_measurement": "kW", "max": 10.0})
    fake_hass.states.set("number.fox_pct", "100", {"unit_of_measurement": "%", "max": 100})
    fake_hass.states.set("sensor.fox_v", "250.0", {"unit_of_measurement": "V"})
    assert adapter.convert_kw_to_entity_units(fake_hass, {CONF_BATTERY_VOLTAGE_ENTITY: "sensor.fox_v"}, "number.fox_a", 3.0) == (12.0, 1.0)
    assert adapter.convert_kw_to_entity_units(fake_hass, {}, "number.fox_a", 3.0) == (15.0, 1.0)
    assert adapter.convert_kw_to_entity_units(fake_hass, {}, "number.fox_kw", 3.0) == (3.0, 0.075)
    assert adapter.convert_kw_to_entity_units(fake_hass, {CONF_FOX_RATED_POWER_KW: 10.0}, "number.fox_pct", 3.0) == (30.0, 2.0)

    schema = _unified_inverter_schema({CONF_INVERTER_BACKEND: INVERTER_BACKEND_FOXESS}, is_options=True)
    keys = {getattr(k, "schema", k) for k in schema.schema}
    for req_k in (CONF_FOX_MAX_SOC_ENTITY, CONF_FOX_CHARGE_PERIOD_INVERTER_ID, CONF_FOX_RATED_POWER_KW):
        assert req_k in keys, f"Missing {req_k} in FoxESS schema"
    assert CONF_FOX_MAX_SOC_ENTITY in {spec[0] for spec in _WATCH_SPECS}

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"
    manifest = _json.loads((cc_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "foxess_modbus" in manifest["after_dependencies"]
    en_data = _json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "fox_max_soc_entity" in en_data["config"]["step"]["inverter"]["data"]
    assert "fox_max_soc_entity" in en_data["options"]["step"]["inverter"]["data"]
    assert "FoxESS" in (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "FoxESS" in (root_dir / "README.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_beta43_octoplus_auto_join_skips_power_up_and_happy_hour_and_surfaces_opt_in_banner(
    fake_hass: Any,
) -> None:
    """Auto-join enrolls paid Power Down ONLY — never spends Weekend Happy Hour / Power Up tokens; 7-day opt-in slots appear on payload & UI banner."""
    from custom_components.gridiq.const import (
        CONF_FREE_ENERGY_CALENDAR,
        CONF_POWER_DOWN_CALENDAR,
    )
    from custom_components.gridiq.engines.flexibility import (
        async_auto_join_octoplus_events,
        get_flexibility_payload,
    )
    from homeassistant.util import dt as dt_util

    # Anchor relative to dt_util.now() so async_auto_join_octoplus_events evaluates identically on any clock
    base_now = dt_util.now().replace(tzinfo=None, microsecond=0)
    pd_start = (base_now + datetime.timedelta(hours=3)).isoformat()
    pd_end = (base_now + datetime.timedelta(hours=4)).isoformat()
    hh_start = (base_now + datetime.timedelta(hours=72)).isoformat()  # 3 days ahead (e.g. Thu -> Sun booking!)
    hh_end = (base_now + datetime.timedelta(hours=73)).isoformat()
    pu_start = (base_now + datetime.timedelta(hours=18)).isoformat()
    pu_end = (base_now + datetime.timedelta(hours=19)).isoformat()

    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_power_down", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_down_events",
        base_now.isoformat(),
        {
            "available_events": [
                {
                    "code": "PD-AUTO-1",
                    "start": pd_start,
                    "end": pd_end,
                    "octopoints_per_kwh": 1200,
                }
            ],
            "joined_events": [],
        },
    )
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_free_electricity_session", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        base_now.isoformat(),
        {
            "available_events": [
                {
                    "code": "HH-SUN-1",
                    "type": "WEEKEND_HAPPY_HOUR",
                    "start": hh_start,
                    "end": hh_end,
                },
                {
                    "code": "PU-TURNUP-1",
                    "type": "TURN_UP",
                    "start": pu_start,
                    "end": pu_end,
                    "octopoints_per_kwh": 240,
                },
            ],
            "joined_events": [],
        },
    )

    pd_calls: list[dict[str, Any]] = []
    pu_calls: list[dict[str, Any]] = []
    fake_hass.services.async_register(
        "octopus_energy",
        "join_octoplus_power_down_session_event",
        lambda d: pd_calls.append(dict(d)) or {"success": True},
    )
    fake_hass.services.async_register(
        "octopus_energy",
        "join_octoplus_weekend_happy_hour_event",
        lambda d: pu_calls.append(dict(d)) or {"success": True},
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_POWER_DOWN_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_power_down",
            CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_free_electricity_session",
        },
    )
    coord.controls["flex_auto_join_octoplus"] = True

    joined = await async_auto_join_octoplus_events(coord)
    # Power Down joined (1), Happy Hour & Power Up untouched (0)!
    assert joined == 1
    assert [c["event_code"] for c in pd_calls] == ["PD-AUTO-1"]
    assert pu_calls == [], f"Auto-join must NEVER enroll Power Up / Happy Hour sessions: {pu_calls}"

    # Payload exposes BOTH the 72h-ahead Happy Hour AND the 18h-ahead Power Up for manual opt-in!
    payload = get_flexibility_payload(coord, now=base_now)
    assert payload["opt_in_available_count"] == 2
    codes = {e["event_code"] for e in payload["events"]}
    assert "HH-SUN-1" in codes
    assert "PU-TURNUP-1" in codes

    # Frontend banner & drawer chips match manual opt-in behavior
    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "data-open-flex-panel" in ge_txt
    assert "Choose in Flexibility →" in ge_txt
    assert "Octopus Power Up · Manual Opt-In" in ge_txt
    assert "Auto-Join Octoplus Power Down" in ge_txt


# =============================================================================
# BETA.44: FLEXIBILITY JOINED (>48H), OPT-OUT (5M CUT-OFF), SHRINK & KIOSK MODAL
# =============================================================================


@pytest.mark.asyncio
async def test_beta44_flexibility_joined_visibility_7d_persistence_opt_out_cutoff_and_kiosk_ui(
    fake_hass: Any,
) -> None:
    """Verify >48h joined Happy Hours stay visible & persisted, Opt Out enforces 5m cut-off, supports remote cancel OR local opt-out + Restore, and UI wires shrink/CSS/kiosk modal."""
    from custom_components.gridiq.const import CONF_FREE_ENERGY_CALENDAR
    from custom_components.gridiq.engines.flexibility import (
        async_join_flexibility_event,
        async_leave_flexibility_event,
        get_effective_flexibility_events,
        get_flexibility_payload,
    )
    from homeassistant.util import dt as dt_util

    base_now = dt_util.now().replace(tzinfo=None, microsecond=0)
    hh_far_start = (base_now + datetime.timedelta(hours=65)).isoformat()  # >48h out (e.g. Tue -> Fri!)
    hh_far_end = (base_now + datetime.timedelta(hours=66)).isoformat()
    hh_soon_start = (base_now + datetime.timedelta(minutes=3)).isoformat()  # inside 5m cut-off!
    hh_soon_end = (base_now + datetime.timedelta(minutes=63)).isoformat()

    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_free_electricity_session", "off")
    fake_hass.states.set(
        "event.octopus_energy_a_12345_octoplus_power_up_events",
        base_now.isoformat(),
        {
            "available_events": [
                {
                    "code": "HH-FRI-0800",
                    "type": "WEEKEND_HAPPY_HOUR",
                    "start": hh_far_start,
                    "end": hh_far_end,
                }
            ],
            "joined_events": [
                {
                    "code": "HH-SOON-LOCKED",
                    "type": "WEEKEND_HAPPY_HOUR",
                    "start": hh_soon_start,
                    "end": hh_soon_end,
                }
            ],
        },
    )

    join_calls: list[dict[str, Any]] = []
    fake_hass.services.async_register(
        "octopus_energy",
        "join_octoplus_weekend_happy_hour_event",
        lambda d: join_calls.append(dict(d)) or {"success": True},
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_free_electricity_session"},
    )

    # 1. Join the 65h-away Happy Hour -> MUST stay visible in payload (>48h bug fixed!) & persist in storage
    p0 = get_flexibility_payload(coord, now=base_now)
    assert p0["opt_in_available_count"] == 1
    assert p0["joined_count"] == 1
    assert p0["horizon_label"] == "7d"
    far_ev = next(e for e in p0["events"] if e["event_code"] == "HH-FRI-0800")
    soon_ev = next(e for e in p0["events"] if e["event_code"] == "HH-SOON-LOCKED")
    assert soon_ev["can_leave"] is False  # only 3 mins until start (<5m cut-off!)

    ok_j, _ = await async_join_flexibility_event(coord, far_ev["event_id"])
    assert ok_j is True
    assert len(join_calls) == 1
    # Simulate HA restart by wiping in-memory coordinator.data["flex_joined_codes"]!
    coord.data.pop("flex_joined_codes", None)
    p1 = get_flexibility_payload(coord, now=base_now)
    far_after = next(e for e in p1["events"] if e["event_code"] == "HH-FRI-0800")
    assert far_after["joined"] is True
    assert far_after["can_leave"] is True
    assert far_after["provider_cancel_supported"] is False
    assert p1["joined_count"] == 2
    assert p1["opt_in_available_count"] == 0

    # 2. Cut-off enforcement: leaving HH-SOON-LOCKED (<5 min) is rejected cleanly
    ok_soon, msg_soon = await async_leave_flexibility_event(coord, soon_ev["event_id"], now=base_now)
    assert ok_soon is False and "cut-off" in msg_soon.lower()

    # 3. Local opt-out fallback (no BottlecapDave cancel service): drops from DP effective events & reminds about Octopus app
    ok_opt, msg_opt = await async_leave_flexibility_event(coord, far_after["event_id"], now=base_now)
    assert ok_opt is True
    assert "octopus app" in msg_opt.lower()
    assert all(e.event_code != "HH-FRI-0800" for e in get_effective_flexibility_events(coord, now=base_now))
    p2 = get_flexibility_payload(coord, now=base_now)
    far_opt = next(e for e in p2["events"] if e["event_code"] == "HH-FRI-0800")
    assert far_opt["opted_out_locally"] is True and far_opt["joined"] is False and far_opt["can_join"] is True
    assert p2["opted_out_count"] == 1

    # 4. Restore clears local opt-out WITHOUT re-calling Octopus join service (no double-spend of tokens!)
    ok_res, _ = await async_join_flexibility_event(coord, far_opt["event_id"])
    assert ok_res is True
    assert len(join_calls) == 1  # STILL 1 call!
    assert any(e.event_code == "HH-FRI-0800" for e in get_effective_flexibility_events(coord, now=base_now))

    # 5. If upstream `octopus_energy` exposes a cancel service, Opt Out invokes it directly
    cancel_calls: list[dict[str, Any]] = []
    fake_hass.services.async_register(
        "octopus_energy",
        "cancel_octoplus_weekend_happy_hour_event",
        lambda d: cancel_calls.append(dict(d)) or {"success": True},
    )
    ok_rem, msg_rem = await async_leave_flexibility_event(coord, far_after["event_id"], now=base_now)
    assert ok_rem is True and "with octopus" in msg_rem.lower()
    assert [c["event_code"] for c in cancel_calls] == ["HH-FRI-0800"]

    # 6. WS handler, CSS banner fix, shrink toggle, joined styling, opt-out confirm & kiosk modal wired
    root_dir = Path(__file__).resolve().parents[1]
    init_txt = (root_dir / "custom_components" / "gridiq" / "__init__.py").read_text(encoding="utf-8")
    assert "gridiq/leave_flexibility_event" in init_txt
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    for token in (
        ".cal-strip.cal-strip-flex",
        ".cal-strip-head",
        ".cal-strip-title",
        ".cal-strip-sub",
        ".flex-ev-row.ev-joined",
        "flex: 1 1 220px;",
        "gridiq_flex_banner_shrunk_sig",
        "data-flex-shrink",
        "data-flex-expand",
        "data-flex-leave-ask",
        "data-flex-leave-confirm",
        "data-flex-restore",
        "flex-modal-backdrop",
        "gridiq/leave_flexibility_event",
        "this._kioskMode ? 'Manage'",
        "✓ Your Joined Sessions",
        "Manual opt-in — tokens aren&#39;t spent automatically.",
    ):
        assert token in ge_txt, f"Missing UI token: {token}"
    assert "0.0p Happy Hour (" not in ge_txt


def test_beta44_flex_power_up_summary_dedupe_and_signed_zero_format(
    fake_hass: Any,
) -> None:
    """Verify Power Up summary drops duplicate 'Uncapped Power Up' text and formats near-zero baselines as '0.0 kWh' (never '-0.0 kWh')."""
    from custom_components.gridiq.engines.flexibility import (
        FlexibilityEvent,
        _format_signed_kwh,
        enrich_event_profitability,
    )

    assert _format_signed_kwh(-0.0) == "0.0 kWh"
    assert _format_signed_kwh(-0.04) == "0.0 kWh"
    assert _format_signed_kwh(0.04) == "0.0 kWh"
    assert _format_signed_kwh(-0.06) == "-0.1 kWh"
    assert _format_signed_kwh(1.25) == "+1.2 kWh"
    assert _format_signed_kwh(1.26) == "+1.3 kWh"

    coord = _make_coordinator(fake_hass, {})
    coord.controls["battery_capacity"] = 25.0
    coord.controls["min_target_soc"] = 10.0
    coord.controls["max_grid_charge_soc"] = 90.0
    coord.controls["max_charge_rate"] = 20.0

    # 1. Power Up WITH near-zero negative baseline (-0.01 kWh)
    orig_compute = coord.storage.compute_octopus_baseline
    coord.storage.compute_octopus_baseline = lambda d, slots: {
        "has_baseline": True,
        "days_sampled": 4,
        "target_days": 10,
        "day_type": "weekday",
        "baseline_net_kwh": -0.01,
        "baseline_export_kwh": 0.01,
    }
    try:
        ev_pu = FlexibilityEvent(
            event_id="octopus:power_up:test1",
            provider="octopus",
            direction="power_up",
            start=datetime.datetime(2026, 12, 25, 11, 0),
            end=datetime.datetime(2026, 12, 25, 12, 0),
            label="Octopus Power Up",
            session_subtype="power_up",
            import_cap_applies=False,
        )
        enrich_event_profitability(coord, ev_pu)
        assert "Uncapped Power Up" not in ev_pu.profitability_summary
        assert "-0.0 kWh" not in ev_pu.profitability_summary
        assert "Baseline 0.0 kWh (4/10 weekdays)" in ev_pu.profitability_summary
        assert "Est. +20.0 kWh above baseline" in ev_pu.profitability_summary

        # Power Down with near-zero negative baseline also renders '0.0 kWh'
        ev_pd = FlexibilityEvent(
            event_id="octopus:power_down:test1",
            provider="octopus",
            direction="power_down",
            start=datetime.datetime(2026, 12, 23, 17, 0),
            end=datetime.datetime(2026, 12, 23, 18, 0),
            label="Octopus Power Down",
            reward_p_per_kwh=150.0,
        )
        enrich_event_profitability(coord, ev_pd)
        assert "-0.0 kWh" not in ev_pd.profitability_summary
        assert "Baseline 0.0 kWh (4/10 weekdays)" in ev_pd.profitability_summary

        # 2. Power Up WITHOUT baseline yet omits duplicate prefix & '@ 0.0p'
        coord.storage.compute_octopus_baseline = lambda d, slots: {
            "has_baseline": False,
            "days_sampled": 0,
            "target_days": 10,
            "day_type": "weekday",
            "baseline_net_kwh": 0.0,
            "baseline_export_kwh": 0.0,
        }
        ev_pu_nb = FlexibilityEvent(
            event_id="octopus:power_up:test2",
            provider="octopus",
            direction="power_up",
            start=datetime.datetime(2026, 12, 25, 15, 0),
            end=datetime.datetime(2026, 12, 25, 16, 0),
            label="Octopus Power Up",
            session_subtype="power_up",
            import_cap_applies=False,
        )
        enrich_event_profitability(coord, ev_pu_nb)
        assert ev_pu_nb.profitability_summary == "Est. charge ~20.0 kWh"
    finally:
        coord.storage.compute_octopus_baseline = orig_compute


@pytest.mark.asyncio
async def test_beta44_joined_weekday_happy_hour_keeps_free_energy_cap_while_turn_up_stays_uncapped(
    fake_hass: Any,
) -> None:
    """Verify joined weekday Happy Hours (e.g. Christmas Day Friday) preserve free_energy_cap across stripped metadata, siblings, and restarts — while TURN_UP Power Up stays uncapped."""
    from custom_components.gridiq.const import CONF_FREE_ENERGY_CALENDAR
    from custom_components.gridiq.engines.flexibility import (
        async_join_flexibility_event,
        get_flexibility_payload,
        persist_happy_hour_hints_from_payload,
        resolve_session_import_cap_kwh,
    )

    now = datetime.datetime(2026, 12, 22, 17, 0, 0)  # Tuesday before Christmas Day Friday 25 Dec 2026
    fake_hass.states.set("calendar.octopus_energy_a_12345_octoplus_free_electricity_session", "off")
    ev_eid = "event.octopus_energy_a_12345_octoplus_power_up_events"
    fake_hass.states.set(
        ev_eid,
        "2026-12-22T16:30:00+00:00",
        {
            "available_events": [
                # Explicit available Happy Hour on Fri 25 Dec 08:00-09:00
                {
                    "code": "HH-FRI-0800",
                    "token_cost": 2,
                    "start": "2026-12-25T08:00:00",
                    "end": "2026-12-25T09:00:00",
                },
            ],
            "joined_events": [
                # 1. Booked in Octopus app on Fri 25 Dec 11:00-12:00: metadata stripped AND code=None!
                {
                    "code": None,
                    "start": "2026-12-25T11:00:00",
                    "end": "2026-12-25T12:00:00",
                },
                # 2. Booked in Octopus app on Fri 25 Dec 15:00-16:00: metadata stripped, opaque code kept!
                {
                    "code": "OCTO-OPAQUE-1500",
                    "start": "2026-12-25T15:00:00",
                    "end": "2026-12-25T16:00:00",
                },
                # 3. Genuine TURN_UP Power Up on the SAME Friday 13:00-14:00 -> MUST stay uncapped!
                {
                    "code": "PU-REAL-1300",
                    "event_type": "TURN_UP",
                    "start": "2026-12-25T13:00:00",
                    "end": "2026-12-25T14:00:00",
                },
            ],
        },
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_FREE_ENERGY_CALENDAR: "calendar.octopus_energy_a_12345_octoplus_free_electricity_session"},
    )
    coord.controls["free_energy_cap"] = 16.0
    coord.controls["battery_capacity"] = 25.0
    coord.controls["min_target_soc"] = 10.0
    coord.controls["max_grid_charge_soc"] = 90.0
    coord.controls["max_charge_rate"] = 20.0

    # Set a near-zero weekday baseline so uncapped Power Up would show +20.0 kWh
    coord.storage.compute_octopus_baseline = lambda d, slots: {
        "has_baseline": True,
        "days_sampled": 4,
        "target_days": 10,
        "day_type": "weekday",
        "baseline_net_kwh": 0.0,
        "baseline_import_kwh": 0.0,
        "baseline_export_kwh": 0.0,
    }

    p0 = get_flexibility_payload(coord, now=now)
    by_start = {e["start_hm"]: e for e in p0["events"]}

    # Available 08:00 Happy Hour -> capped at 16.0 kWh
    assert by_start["08:00"]["session_subtype"] == "happy_hour"
    assert by_start["08:00"]["effective_import_cap_kwh"] == 16.0
    assert by_start["08:00"]["planned_energy_kwh"] == 16.0

    # Joined 11:00 (code=None on Friday!) -> MUST be Happy Hour, capped at 16.0 kWh (NOT +20.0 kWh!)
    assert by_start["11:00"]["label"] == "Octopus Happy Hour"
    assert by_start["11:00"]["session_subtype"] == "happy_hour"
    assert by_start["11:00"]["import_cap_applies"] is True
    assert by_start["11:00"]["effective_import_cap_kwh"] == 16.0
    assert by_start["11:00"]["planned_energy_kwh"] == 16.0
    assert "Capped at 16.0 kWh" in by_start["11:00"]["profitability_summary"]
    assert "20.0 kWh" not in by_start["11:00"]["profitability_summary"]

    # Joined 15:00 (opaque code, promoted via same-date Happy Hour sibling) -> capped at 16.0 kWh!
    assert by_start["15:00"]["label"] == "Octopus Happy Hour"
    assert by_start["15:00"]["session_subtype"] == "happy_hour"
    assert by_start["15:00"]["effective_import_cap_kwh"] == 16.0
    assert by_start["15:00"]["planned_energy_kwh"] == 16.0

    # Real 13:00 TURN_UP Power Up on same day -> MUST remain UNCAPPED (+20.0 kWh)!
    assert by_start["13:00"]["label"] == "Octopus Power Up"
    assert by_start["13:00"]["session_subtype"] == "power_up"
    assert by_start["13:00"]["import_cap_applies"] is False
    assert by_start["13:00"]["effective_import_cap_kwh"] == 0.0
    assert by_start["13:00"]["planned_energy_kwh"] == 20.0

    # Persist hints, then remove ALL available_events (simulating user booking every slot in the app!)
    assert persist_happy_hour_hints_from_payload(coord, p0, now_dt=now) is True
    fake_hass.states.set(
        ev_eid,
        "2026-12-22T17:00:00+00:00",
        {
            "available_events": [],
            "joined_events": [
                {"code": None, "start": "2026-12-25T11:00:00", "end": "2026-12-25T12:00:00"},
                {"code": "OCTO-OPAQUE-1500", "start": "2026-12-25T15:00:00", "end": "2026-12-25T16:00:00"},
                {"code": "PU-REAL-1300", "event_type": "TURN_UP", "start": "2026-12-25T13:00:00", "end": "2026-12-25T14:00:00"},
            ],
        },
    )
    # Also verify slider change (e.g. 12.0 kWh) flows straight through
    coord.controls["free_energy_cap"] = 12.0
    p1 = get_flexibility_payload(coord, now=now)
    by_s1 = {e["start_hm"]: e for e in p1["events"]}
    assert by_s1["11:00"]["session_subtype"] == "happy_hour" and by_s1["11:00"]["planned_energy_kwh"] == 12.0
    assert by_s1["15:00"]["session_subtype"] == "happy_hour" and by_s1["15:00"]["planned_energy_kwh"] == 12.0
    assert by_s1["13:00"]["session_subtype"] == "power_up" and by_s1["13:00"]["planned_energy_kwh"] == 20.0


def test_beta44_storage_dt_util_default_now_monetary_state_class_and_dispatcher_import(
    fake_hass: Any,
) -> None:
    """Guard against NameError when now_dt=None in storage.py, HA MONETARY+MEASUREMENT warning on verified_30d_savings, and missing CONF_FREE_ENERGY_CALENDAR in dispatcher.py."""
    from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
    from custom_components.gridiq.const import CONF_FREE_ENERGY_CALENDAR
    from custom_components.gridiq.engines import dispatcher as disp_mod
    from custom_components.gridiq.engines.flexibility import persist_happy_hour_hints_from_payload
    from custom_components.gridiq.sensor import SENSORS

    coord = _make_coordinator(fake_hass, {})

    # 1. Calling storage helpers with default now_dt=None MUST succeed without NameError
    coord.storage.mark_flex_event_notified("octopus:power_up:test", "announced")
    coord.storage.save_flex_manual_state(
        joined_codes={"HH-TEST-1"},
        joined_spans={"octopus|power_up|202612251100-202612251200": "2026-12-25T12:00:00"},
        opted_out_codes=set(),
        opted_out_spans={},
        happy_hour_codes={"HH-TEST-1"},
        happy_hour_spans={"octopus|power_up|202612251100-202612251200": "2026-12-25T12:00:00"},
    )
    dirty = persist_happy_hour_hints_from_payload(
        coord,
        {
            "events": [
                {
                    "provider": "octopus",
                    "direction": "power_up",
                    "session_subtype": "happy_hour",
                    "event_code": "HH-TEST-2",
                    "start": "2026-12-25T15:00:00",
                    "end": "2026-12-25T16:00:00",
                }
            ]
        },
    )
    assert dirty is True
    assert "HH-TEST-2" in coord.storage.get_flex_manual_state()["happy_hour_codes"]

    # 2. Every MONETARY sensor uses state_class=TOTAL or None (never MEASUREMENT)
    monetary = [d for d in SENSORS if d.device_class == SensorDeviceClass.MONETARY]
    assert monetary
    for desc in monetary:
        assert desc.state_class in (None, SensorStateClass.TOTAL), (
            f"{desc.key} uses illegal MONETARY state_class={desc.state_class!r}"
        )
    v30 = next(d for d in SENSORS if d.key == "verified_30d_savings")
    assert v30.device_class is None
    assert v30.state_class == SensorStateClass.MEASUREMENT

    # 3. dispatcher.py binds CONF_FREE_ENERGY_CALENDAR (used in Tier 1.5 smart_loads check)
    assert getattr(disp_mod, "CONF_FREE_ENERGY_CALENDAR", None) == CONF_FREE_ENERGY_CALENDAR


# =============================================================================
# BETA.45: PROACTIVE HEALTH ALERTS, MYENERGI ZAPPI + EDDI & HYPERVOLT
# =============================================================================


@pytest.mark.asyncio
async def test_beta45_proactive_health_alerts_separate_targets_debounce_guards_and_resolved(
    fake_hass: Any,
) -> None:
    """Verify Proactive Health Alerts use separate notify targets, enforce 30m offline debounce, coalesce/dedupe episodes, suppress UK cloudy PV/Shadow Mode false positives, and send Resolved pings."""
    from custom_components.gridiq.config_flow import GridIQOptionsFlowHandler
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_ENABLE_HEALTH_ALERTS,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_HEALTH_NOTIFY_TARGETS,
        CONF_SOLCAST_TODAY,
        DEFAULT_ENABLE_HEALTH_ALERTS,
    )
    from custom_components.gridiq.engines.health_alerts import (
        async_evaluate_health_alerts,
        async_send_test_health_alert,
        resolve_health_notify_targets,
    )
    from custom_components.gridiq.switch import active_switch_descriptions

    assert DEFAULT_ENABLE_HEALTH_ALERTS is False

    sent_msgs: list[tuple[str, str, dict[str, Any]]] = []
    fake_hass.services.set_available("notify", "mobile_app_admin_phone", True)
    fake_hass.services.set_available("notify", "mobile_app_family_tablet", True)
    fake_hass.services.on_call = lambda d, s, p: sent_msgs.append((d, s, dict(p)))

    # 1. Opt-in OFF by default -> zero alerts & switch hidden
    coord_off = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_family_tablet"],
        },
    )
    assert coord_off.health_alerts_configured is False
    assert all(d.key != "health_alerts" for d in active_switch_descriptions(coord_off))
    assert resolve_health_notify_targets(coord_off) == []
    assert (await async_evaluate_health_alerts(coord_off))["sent"] == 0

    # 2. Separate target list: ONLY admin phone receives health alerts (never family_tablet!)
    fake_hass.states.set("sensor.test_soc", "unavailable")
    fake_hass.states.set("sensor.solcast_today", "12.0")
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_BATTERY_SOC: "sensor.test_soc",
            CONF_SOLCAST_TODAY: "sensor.solcast_today",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_family_tablet"],
            CONF_ENABLE_HEALTH_ALERTS: True,
            CONF_HEALTH_NOTIFY_TARGETS: ["notify.mobile_app_admin_phone"],
        },
    )
    assert coord.health_alerts_configured is True
    assert any(d.key == "health_alerts" for d in active_switch_descriptions(coord))
    assert resolve_health_notify_targets(coord) == ["notify.mobile_app_admin_phone"]

    t_res = await async_send_test_health_alert(coord)
    assert t_res["ok"] is True and t_res["delivered"] == 1
    assert sent_msgs[-1][1] == "mobile_app_admin_phone"
    sent_msgs.clear()

    # 3. Inverter offline debounce: T+0 and T+20 min stay silent; T+35 min fires ONCE; T+45 min dedupes; recovery sends 1 Resolved
    t0 = datetime.datetime(2026, 12, 22, 10, 0, 0)
    assert (await async_evaluate_health_alerts(coord, now=t0))["sent"] == 0
    assert (await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=20)))["sent"] == 0
    r_fire = await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=35))
    assert r_fire["sent"] == 1 and len(sent_msgs) == 1
    assert "Inverter Telemetry Offline" in sent_msgs[0][2]["title"]
    assert (await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=45)))["sent"] == 0
    assert len(sent_msgs) == 1

    fake_hass.states.set("sensor.test_soc", "85.0")
    r_res = await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=50))
    assert r_res["resolved"] == 1 and len(sent_msgs) == 2
    assert "Resolved" in sent_msgs[-1][2]["title"]
    sent_msgs.clear()

    # 4. Overnight charge missed target (>15% short after 05:30 IOG off-peak end):
    #    Suppressed in Shadow Mode, held during quiet hours (06:00), and delivered at 07:05!
    t_ov_quiet = datetime.datetime(2026, 12, 22, 6, 0, 0)
    t_ov = datetime.datetime(2026, 12, 22, 7, 5, 0)
    coord.data["overnight_target_soc"] = 90.0
    fake_hass.states.set("sensor.test_soc", "60.0")  # 30% short (>15%)
    coord.controls["shadow_mode"] = True
    assert (await async_evaluate_health_alerts(coord, now=t_ov))["sent"] == 0
    coord.controls["shadow_mode"] = False
    coord.storage.data["shadow_mode_bypass_min_days"] = True
    assert (await async_evaluate_health_alerts(coord, now=t_ov_quiet))["sent"] == 0  # Held in quiet hours!
    r_ov = await async_evaluate_health_alerts(coord, now=t_ov)
    assert r_ov["sent"] == 1 and "Missed Target" in sent_msgs[-1][2]["title"]
    sent_msgs.clear()

    # 5. Clear-day PV drop (>35% vs damped Solcast over 2 completed hours):
    #    Cloudy forecast (p10/p50 < 0.70) suppressed; clear sky (p10/p50 >= 0.85) fires!
    t_pv = datetime.datetime(2026, 12, 22, 13, 10, 0)  # checks completed hours 11 & 12
    pv_hist = [0.0] * 24
    pv_hist[10] = 2.0
    pv_hist[12] = 2.5  # 0.5 kWh actual vs 4.0 kWh expected (87.5% drop!)
    coord.storage.data["pv_daily_history"] = {"2026-12-22": pv_hist}
    coord.storage.data["solar_damping_factors"] = [1.0] * 24

    def _mk_solcast_24(p50_mid: float, p10_mid: float) -> list[dict[str, Any]]:
        out = []
        for hr in range(24):
            val50 = p50_mid if hr in (11, 12) else 0.0
            val10 = p10_mid if hr in (11, 12) else 0.0
            out.append({"period_start": f"2026-12-22T{hr:02d}:00:00", "pv_estimate": val50, "pv_estimate10": val10})
        return out

    # Cloudy forecast (p10=0.8 vs p50=2.0 -> ratio 0.40 < 0.70) -> MUST suppress
    fake_hass.states.set("sensor.solcast_today", "10.0", {"detailedHourly": _mk_solcast_24(2.0, 0.8)})
    assert (await async_evaluate_health_alerts(coord, now=t_pv))["sent"] == 0

    # Clear-sky forecast (p10=1.8 vs p50=2.0 -> ratio 0.90 >= 0.70) -> fires!
    fake_hass.states.set("sensor.solcast_today", "10.0", {"detailedHourly": _mk_solcast_24(2.0, 1.8)})
    r_pv = await async_evaluate_health_alerts(coord, now=t_pv)
    assert r_pv["sent"] == 1 and "Solar Output Drop" in sent_msgs[-1][2]["title"]

    # 6. Options Flow exposes separate `health_alerts` menu step & target picker
    flow = GridIQOptionsFlowHandler()
    flow.hass = fake_hass
    flow.config_entry = coord.entry
    init_res = await flow.async_step_init()
    assert "health_alerts" in init_res["menu_options"]
    h_form = await flow.async_step_health_alerts()
    h_keys = {getattr(k, "schema", k) for k in h_form["data_schema"].schema}
    assert CONF_ENABLE_HEALTH_ALERTS in h_keys and CONF_HEALTH_NOTIFY_TARGETS in h_keys


@pytest.mark.asyncio
async def test_beta45_myenergi_zappi_discovery_fast_start_stop_and_eddi_isolation(
    fake_hass: Any,
) -> None:
    """Verify Zappi auto-discovers strictly on Zappi entities (ignoring Eddi-only hubs), defaults START -> Fast and STOP -> Stopped, and reports supports_current_modulation=False."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import ChargerIntent, ChargerIntentType, ChargerState
    from custom_components.gridiq.adapters.chargers.myenergi_zappi import MyenergiZappiChargerAdapter
    from custom_components.gridiq.adapters.registry import detect_default_charger_adapter_id
    from custom_components.gridiq.const import (
        CONF_EV_MODE_ENTITY,
        CONF_EV_POWER,
        CONF_EV_SESSION_ENERGY_ENTITY,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_MYENERGI_ZAPPI,
    )

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    adapter = MyenergiZappiChargerAdapter()
    assert adapter.capabilities.supports_current_modulation is False
    assert adapter.capabilities.min_write_interval_s == 30.0

    # 1. Eddi-only myenergi hub MUST NOT trigger Zappi auto-detection!
    fake_hass.states.set("select.myenergi_eddi_123_operating_mode", "Normal", {"options": ["Stopped", "Normal"]})
    reg.entities["select.myenergi_eddi_123_operating_mode"] = er.RegistryEntry(
        entity_id="select.myenergi_eddi_123_operating_mode", platform="myenergi", device_id="eddi_1"
    )
    assert adapter.is_available(fake_hass) is False

    # 2. Add Zappi entities -> detected & mapped cleanly without picking Eddi
    zappi_ents = [
        ("sensor.myenergi_zappi_456_power_charging", "0", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.myenergi_zappi_456_plug_status", "EV Connected", {}),
        ("select.myenergi_zappi_456_charge_mode", "Eco+", {"options": ["Stopped", "Fast", "Eco", "Eco+"]}),
        ("sensor.myenergi_zappi_456_charge_added_session", "12.4", {"unit_of_measurement": "kWh", "device_class": "energy"}),
    ]
    for eid, st, attrs in zappi_ents:
        fake_hass.states.set(eid, st, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid, platform="myenergi", device_id="zappi_1", device_class=attrs.get("device_class")
        )

    assert adapter.is_available(fake_hass) is True
    assert detect_default_charger_adapter_id(fake_hass) == EV_BACKEND_MYENERGI_ZAPPI
    found = adapter.discover(fake_hass)
    assert found[CONF_EV_POWER] == "sensor.myenergi_zappi_456_power_charging"
    assert found[CONF_EV_STATUS_ENTITY] == "sensor.myenergi_zappi_456_plug_status"
    assert found[CONF_EV_MODE_ENTITY] == "select.myenergi_zappi_456_charge_mode"
    assert found[CONF_EV_SESSION_ENERGY_ENTITY] == "sensor.myenergi_zappi_456_charge_added_session"

    tel = adapter.read_telemetry(fake_hass, found)
    assert tel.state == ChargerState.CONNECTED_IDLE and tel.connected is True and tel.charging is False

    def _apply(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "select" and service == "select_option":
            st = fake_hass.states.get(data["entity_id"])
            fake_hass.states.set(data["entity_id"], data["option"], dict(st.attributes) if st else {})

    fake_hass.services.on_call = _apply
    o_start = await adapter.async_execute_intent(fake_hass, found, ChargerIntent(intent=ChargerIntentType.START))
    assert o_start.applied is True
    assert fake_hass.states.get("select.myenergi_zappi_456_charge_mode").state == "Fast"

    o_stop = await adapter.async_execute_intent(fake_hass, found, ChargerIntent(intent=ChargerIntentType.STOP))
    assert o_stop.applied is True
    assert fake_hass.states.get("select.myenergi_zappi_456_charge_mode").state == "Stopped"

    o_cur = await adapter.async_execute_intent(fake_hass, found, ChargerIntent(intent=ChargerIntentType.SET_CURRENT, target_amps=16))
    assert o_cur.applied is True and o_cur.reason_code == "zappi_fixed_rate"


@pytest.mark.asyncio
async def test_beta45_myenergi_eddi_dhw_boost_phaseassist_tier15_shed_and_lockout(
    fake_hass: Any,
) -> None:
    """Verify Eddi integrates into BOTH DHW (`myenergi.myenergi_eddi_boost`, Heater 1 default) and PhaseAssist Tier 1.5 (`select` Normal->Stopped + boost cancel `time: 0`), blocking DHW boosts while shed."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_DIVERTER_BOOST_ENTITY,
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_ENTITY,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        SMART_LOAD_ROLE_SHED,
    )
    from custom_components.gridiq.engines.dhw_engine import async_boost_diverter
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import (
        async_evaluate_smart_loads,
        is_entity_shed_by_phase_assist,
    )

    eddi_mode = "select.myenergi_eddi_123_operating_mode"
    eddi_pwr = "sensor.myenergi_eddi_123_power_ct_internal_load"
    fake_hass.states.set(eddi_mode, "Normal", {"options": ["Stopped", "Normal"]})
    fake_hass.states.set(eddi_pwr, "3000", {"unit_of_measurement": "W"})

    eddi_boost_calls: list[dict[str, Any]] = []
    fake_hass.services.set_available("myenergi", "myenergi_eddi_boost", True)

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "myenergi" and service == "myenergi_eddi_boost":
            eddi_boost_calls.append(dict(data))
            if int(data.get("time", 0)) > 0:
                fake_hass.states.set(eddi_mode, "Normal", {"options": ["Stopped", "Normal"]})
        elif domain == "select" and service == "select_option":
            fake_hass.states.set(data["entity_id"], data["option"], {"options": ["Stopped", "Normal"]})

    fake_hass.services.on_call = _on_call

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_DIVERTER_BOOST_ENTITY: eddi_mode,
            CONF_SMART_LOAD1_NAME: "Eddi Immersion",
            CONF_SMART_LOAD1_SWITCH: eddi_mode,
            CONF_SMART_LOAD1_POWER_KW: 3.0,
            CONF_SMART_LOAD1_POWER_ENTITY: eddi_pwr,
            CONF_SMART_LOAD1_PHASE: "L1",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_SHED,
        },
    )

    await async_boost_diverter(coord)
    assert len(eddi_boost_calls) == 1
    assert eddi_boost_calls[0]["target"] == "Heater 1" and eddi_boost_calls[0]["time"] == 60
    assert coord.data["dhw_result_attrs"]["last_diverter_applied"] is True

    pa_over = PhaseAssistState(
        enabled=True,
        fuse_soft_phase_kw=14.0,
        grid_phases_kw={"L1": 16.5},
        load_phases_kw={"L1": 16.5},
    )
    inv_tel = InverterTelemetry(battery_soc_pct=60.0, pv_power_kw=0.0, home_power_kw=16.5)
    res_shed = await async_evaluate_smart_loads(
        coord, inv_tel, pa_over, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=12.0, mono_now=1000.0
    )
    assert res_shed["shed_count"] == 1
    assert fake_hass.states.get(eddi_mode).state == "Stopped"
    assert eddi_boost_calls[-1]["time"] == 0
    assert is_entity_shed_by_phase_assist(coord, eddi_mode) is True

    prev_boost_len = len(eddi_boost_calls)
    await async_boost_diverter(coord)
    assert len(eddi_boost_calls) == prev_boost_len
    assert coord.data["dhw_result_attrs"]["last_diverter_applied"] is False
    assert "PhaseAssist" in coord.data["dhw_result_attrs"]["last_diverter_summary"]

    pa_clear = PhaseAssistState(
        enabled=True,
        fuse_soft_phase_kw=14.0,
        grid_phases_kw={"L1": 6.0},
        load_phases_kw={"L1": 6.0},
    )
    await async_evaluate_smart_loads(
        coord, inv_tel, pa_clear, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=12.0, mono_now=1080.0
    )
    assert fake_hass.states.get(eddi_mode).state == "Normal"
    assert is_entity_shed_by_phase_assist(coord, eddi_mode) is False


@pytest.mark.asyncio
async def test_beta45_hypervolt_discovery_activation_mode_amps_and_octopus_iog_lockout(
    fake_hass: Any,
) -> None:
    """Verify Hypervolt uses activation_mode (Plug and Charge / Schedule) + charge_mode (Boost) + max_current (A), avoids deprecated switch, and respects Octopus IOG lockout."""
    import json as _json
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.base import ChargerIntent, ChargerIntentType, ChargerState
    from custom_components.gridiq.adapters.chargers.hypervolt import HypervoltChargerAdapter
    from custom_components.gridiq.adapters.registry import detect_default_charger_adapter_id
    from custom_components.gridiq.const import (
        CONF_EV_ACTIVATION_MODE_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_MODE_ENTITY,
        CONF_EV_POWER,
        CONF_EV_SESSION_ENERGY_ENTITY,
        CONF_EV_STATUS_ENTITY,
        EV_BACKEND_HYPERVOLT,
    )
    from custom_components.gridiq.engines.conflict_monitor import _WATCH_SPECS

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    hv_ents = [
        ("sensor.hypervolt_ev_power", "0", {"unit_of_measurement": "W", "device_class": "power"}),
        ("sensor.hypervolt_charging_readiness", "Ready", {}),
        ("select.hypervolt_activation_mode", "Schedule", {"options": ["Plug and Charge", "Schedule", "Octopus"]}),
        ("select.hypervolt_charge_mode", "Super Eco", {"options": ["Boost", "Eco", "Super Eco"]}),
        ("number.hypervolt_max_current", "32", {"unit_of_measurement": "A", "min": 6, "max": 32}),
        ("sensor.hypervolt_session_energy_total_increasing", "unknown", {"unit_of_measurement": "kWh", "device_class": "energy"}),
        ("switch.hypervolt_charging", "off", {}),
    ]
    for eid, st, attrs in hv_ents:
        fake_hass.states.set(eid, st, attrs)
        reg.entities[eid] = er.RegistryEntry(
            entity_id=eid, platform="hypervolt_charger", device_id="hv_1", device_class=attrs.get("device_class")
        )

    adapter = HypervoltChargerAdapter()
    assert adapter.capabilities.supports_current_modulation is True
    assert adapter.is_available(fake_hass) is True
    assert detect_default_charger_adapter_id(fake_hass) == EV_BACKEND_HYPERVOLT

    found = adapter.discover(fake_hass)
    assert found[CONF_EV_POWER] == "sensor.hypervolt_ev_power"
    assert found[CONF_EV_STATUS_ENTITY] == "sensor.hypervolt_charging_readiness"
    assert found[CONF_EV_ACTIVATION_MODE_ENTITY] == "select.hypervolt_activation_mode"
    assert found[CONF_EV_MODE_ENTITY] == "select.hypervolt_charge_mode"
    assert found[CONF_EV_CURRENT_LIMIT_ENTITY] == "number.hypervolt_max_current"
    assert found[CONF_EV_SESSION_ENERGY_ENTITY] == "sensor.hypervolt_session_energy_total_increasing"

    tel = adapter.read_telemetry(fake_hass, found)
    assert tel.state == ChargerState.CONNECTED_IDLE and tel.connected is True and tel.session_kwh is None

    def _apply(domain: str, service: str, data: dict[str, Any]) -> None:
        eid = data.get("entity_id")
        if not eid:
            return
        st = fake_hass.states.get(eid)
        attrs = dict(st.attributes) if st else {}
        if domain == "select" and service == "select_option":
            fake_hass.states.set(eid, data["option"], attrs)
        elif domain == "number" and service == "set_value":
            fake_hass.states.set(eid, str(data["value"]), attrs)

    fake_hass.services.on_call = _apply

    # START(18A, bypass_cooldown=True) -> sets max_current=18, charge_mode=Boost, activation_mode=Plug and Charge
    o_st = await adapter.async_execute_intent(
        fake_hass, found, ChargerIntent(intent=ChargerIntentType.START, target_amps=18, bypass_cooldown=True)
    )
    assert o_st.applied is True
    assert float(fake_hass.states.get("number.hypervolt_max_current").state) == 18.0
    assert fake_hass.states.get("select.hypervolt_charge_mode").state == "Boost"
    assert fake_hass.states.get("select.hypervolt_activation_mode").state == "Plug and Charge"
    assert fake_hass.states.get("switch.hypervolt_charging").state == "off"

    # SET_CURRENT(12A, bypass_cooldown=True) -> modulates live amps cleanly
    o_amp = await adapter.async_execute_intent(
        fake_hass, found, ChargerIntent(intent=ChargerIntentType.SET_CURRENT, target_amps=12, bypass_cooldown=True)
    )
    assert o_amp.applied is True
    assert float(fake_hass.states.get("number.hypervolt_max_current").state) == 12.0

    # STOP -> sets activation_mode=Schedule
    o_sp = await adapter.async_execute_intent(fake_hass, found, ChargerIntent(intent=ChargerIntentType.STOP))
    assert o_sp.applied is True
    assert fake_hass.states.get("select.hypervolt_activation_mode").state == "Schedule"

    # Octopus IOG Lockout: when activation_mode == "Octopus", GridIQ skips writes cleanly!
    fake_hass.states.set("select.hypervolt_activation_mode", "Octopus", {"options": ["Plug and Charge", "Schedule", "Octopus"]})
    o_lock = await adapter.async_execute_intent(
        fake_hass, found, ChargerIntent(intent=ChargerIntentType.START, target_amps=24, bypass_cooldown=True)
    )
    assert o_lock.applied is False and o_lock.reason_code == "hypervolt_octopus_locked"
    assert fake_hass.states.get("select.hypervolt_activation_mode").state == "Octopus"

    # Verify conflict monitor watches CONF_EV_ACTIVATION_MODE_ENTITY + manifest/UI/docs wired
    assert CONF_EV_ACTIVATION_MODE_ENTITY in {spec[0] for spec in _WATCH_SPECS}
    root_dir = Path(__file__).resolve().parents[1]
    manifest = _json.loads((root_dir / "custom_components" / "gridiq" / "manifest.json").read_text(encoding="utf-8"))
    assert "myenergi" in manifest["after_dependencies"]
    assert "hypervolt_charger" in manifest["after_dependencies"]
    assert "data-diag-test-alert" in (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_beta45_chronological_dynamic_floor_timing_and_negative_export_dp_headroom(
    fake_hass: Any,
) -> None:
    """Verify chronological backward runway floor respects solar arrival timing & pack capacity, and DP curtails negative-export overflow at 0p while preferring battery storage."""
    from custom_components.gridiq.engines.dispatcher import _compute_chronological_dynamic_floor_kwh
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    segs_morning = [(0.0, 3.6), (25.0, 3.0), (0.0, 9.0)]
    req_06 = _compute_chronological_dynamic_floor_kwh(
        segs_morning, terminal_floor_kwh=4.0, battery_size_kwh=20.0, discharge_eff=0.90, charge_1way_eff=0.95
    )
    assert req_06 == pytest.approx(8.0, abs=0.05)

    segs_solar_start = [(25.0, 3.0), (0.0, 9.0)]
    req_09 = _compute_chronological_dynamic_floor_kwh(
        segs_solar_start, terminal_floor_kwh=4.0, battery_size_kwh=20.0, discharge_eff=0.90, charge_1way_eff=0.95
    )
    assert req_09 == pytest.approx(4.0, abs=0.05)

    req_small = _compute_chronological_dynamic_floor_kwh(
        [(0.0, 1.8), (2.0, 0.0), (0.0, 12.0)],
        terminal_floor_kwh=2.0,
        battery_size_kwh=10.0,
        discharge_eff=0.90,
        charge_1way_eff=0.95,
    )
    assert req_small == pytest.approx(10.0, abs=0.05)

    start_dt = datetime.datetime(2026, 6, 15, 0, 0, 0)
    imp_96 = [7.0 if (i % 48) < 11 else 28.0 for i in range(96)]
    exp_96 = [-10.0 if 20 <= (i % 48) < 30 else 15.0 for i in range(96)]
    op_96 = [(i % 48) < 11 for i in range(96)]
    solar_96 = [4.0 if 20 <= (i % 48) < 30 else 0.0 for i in range(96)]
    load_96 = [0.25] * 96
    spec = {
        "pairing_id": "test_neg_export",
        "label": "Test Negative Export",
        "short_label": "NegExp",
        "supplier": "Test",
        "region": "H",
        "import_source": "test",
        "export_source": "test",
        "forecast_slots_count": 0,
        "import_p": imp_96,
        "export_p": exp_96,
        "offpeak_mask": op_96,
        "import_is_dynamic": False,
        "export_is_dynamic": True,
        "standing_charge_p": 50.0,
        "supports_smart_slots": False,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
    }
    common_kw = dict(
        start_sim_dt=start_dt,
        midnight_start_kwh=5.0,
        live_start_kwh=5.0,
        battery_capacity_kwh=10.0,
        floor_kwh=2.0,
        max_grid_charge_kwh=9.5,
        max_charge_rate_kw=5.0,
        max_export_rate_kw=5.0,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=load_96,
        solar_horizon=solar_96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
    )
    res_no_curtail = _solve_single_pairing_dp(spec, neg_export_curtail_enabled=False, **common_kw)
    res_curtail = _solve_single_pairing_dp(spec, neg_export_curtail_enabled=True, neg_export_curtail_threshold_p=0.0, **common_kw)
    assert res_curtail["curtailed_solar_48h_kwh"] > 10.0
    assert res_curtail["curtailed_slots_48h"] == 20
    assert res_curtail["total_48h_net_gbp"] < res_no_curtail["total_48h_net_gbp"]


@pytest.mark.asyncio
async def test_beta45_taper_aware_negative_export_smart_loads_soakup_and_decision_timeline(
    fake_hass: Any,
) -> None:
    """Verify Tier 1.5 Smart Loads use BMS CCL + learned 7x6 taper curve to soak up negative-export solar BEFORE 98% SoC, honor cloud-cover anti-oscillation backoff during curtailment, and log causal LOADS events in Decision Timeline."""
    from custom_components.gridiq.adapters.base import InverterTelemetry
    from custom_components.gridiq.const import (
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        SMART_LOAD_ROLE_DUMP,
    )
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    sw_eid = "switch.immersion_heater"
    fake_hass.states.set(sw_eid, "off")
    fake_hass.services.on_call = lambda d, s, data: (
        fake_hass.states.set(data["entity_id"], "on" if s == "turn_on" else "off")
        if d == "switch" and s in ("turn_on", "turn_off")
        else None
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_SMART_LOAD1_NAME: "Immersion Heater",
            CONF_SMART_LOAD1_SWITCH: sw_eid,
            CONF_SMART_LOAD1_POWER_KW: 3.0,
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_DUMP,
            CONF_SMART_LOAD1_PHASE: "all",
        },
    )
    pa_ok = PhaseAssistState(enabled=False)

    inv_taper = InverterTelemetry(
        battery_soc_pct=88.0,
        bms_max_charge_kw=1.5,
        pv_power_kw=6.0,
        home_power_kw=0.5,
        grid_power_kw=-0.1,
    )
    res_on = await async_evaluate_smart_loads(
        coord,
        inv_taper,
        pa_ok,
        current_soc_pct=88.0,
        import_rate_p=20.0,
        export_rate_p=-4.0,
        curtail_threshold_p=0.0,
        pv_curtailment_active=False,
        mono_now=1000.0,
    )
    assert res_on["dump_count"] == 1
    assert res_on["battery_max_absorb_kw"] <= 1.5
    assert fake_hass.states.get(sw_eid).state == "on"
    tl = coord.storage.data.get("decision_timeline") or []
    assert any(
        e.get("category") == "loads"
        and "Dump Load ON: Immersion Heater" in str(e.get("title"))
        and "taper" in str(e.get("detail")).lower()
        for e in tl
    )

    inv_curtailed_sunny = InverterTelemetry(
        battery_soc_pct=92.0,
        bms_max_charge_kw=1.2,
        pv_power_kw=3.5,
        home_power_kw=3.5,
        grid_power_kw=0.05,
    )
    res_hold = await async_evaluate_smart_loads(
        coord,
        inv_curtailed_sunny,
        pa_ok,
        current_soc_pct=92.0,
        import_rate_p=20.0,
        export_rate_p=-4.0,
        curtail_threshold_p=0.0,
        pv_curtailment_active=True,
        expected_solar_surplus_kw=5.5,
        mono_now=1400.0,
    )
    assert res_hold["dump_count"] == 1
    assert fake_hass.states.get(sw_eid).state == "on"

    inv_cloud = InverterTelemetry(
        battery_soc_pct=92.0,
        bms_max_charge_kw=1.2,
        pv_power_kw=1.7,
        home_power_kw=3.5,
        grid_power_kw=1.8,
    )
    res_off = await async_evaluate_smart_loads(
        coord,
        inv_cloud,
        pa_ok,
        current_soc_pct=92.0,
        import_rate_p=20.0,
        export_rate_p=-4.0,
        curtail_threshold_p=0.0,
        pv_curtailment_active=True,
        expected_solar_surplus_kw=5.5,
        mono_now=1800.0,
    )
    assert res_off["dump_count"] == 0
    assert fake_hass.states.get(sw_eid).state == "off"
    tl2 = coord.storage.data.get("decision_timeline") or []
    assert any(
        e.get("category") == "loads"
        and "Dump Load OFF: Immersion Heater" in str(e.get("title"))
        and "cloud" in str(e.get("detail")).lower()
        for e in tl2
    )


@pytest.mark.asyncio
async def test_beta45_zero_export_pv_curtailment_victron_modbus_ha_entity_eeprom_transition_and_timeline(
    fake_hass: Any,
) -> None:
    """Verify transition-only Zero-Export PV Curtailment (Victron Regs 2706/2707/2708 + HA export_limit_entity baseline restore), zero Shadow writes, EEPROM single-write hygiene, and Decision Timeline INVERTER entries."""
    from custom_components.gridiq.const import (
        CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
        CONF_EXPORT_LIMIT_ENTITY,
        CONF_GX_SLAVE_ID,
        CONF_INVERTER_BACKEND,
        CONF_MODBUS_HUB,
        CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
        INVERTER_BACKEND_GENERIC,
        INVERTER_BACKEND_MODBUS,
        REG_VICTRON_FEED_DC_PV,
        REG_VICTRON_MAX_FEED_IN,
        REG_VICTRON_NO_FEED_AC_PV,
    )
    from custom_components.gridiq.engines.dispatcher import (
        async_manage_pv_curtailment,
        async_restore_inverter_baseline,
    )

    modbus_writes: list[tuple[int, int]] = []
    fake_hass.services.on_call = lambda d, s, data: (
        modbus_writes.append((int(data["address"]), int(data["value"])))
        if d == "modbus" and s == "write_register"
        else None
    )
    coord_vm = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_MODBUS,
            CONF_MODBUS_HUB: "victron",
            CONF_GX_SLAVE_ID: 100,
            CONF_ENABLE_NEG_EXPORT_CURTAILMENT: True,
            CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P: 0.0,
        },
    )

    r_sh = await async_manage_pv_curtailment(
        coord_vm,
        export_rate_p=-5.0,
        curtail_threshold_p=0.0,
        supports_pv_curtailment=True,
        shadow_active=True,
        dispatcher_enabled=True,
        ess_mode="Auto",
    )
    assert r_sh["active"] is False and len(modbus_writes) == 0

    r_en = await async_manage_pv_curtailment(
        coord_vm,
        export_rate_p=-5.0,
        curtail_threshold_p=0.0,
        supports_pv_curtailment=True,
        shadow_active=False,
        dispatcher_enabled=True,
        ess_mode="Auto",
    )
    assert r_en["active"] is True
    assert (REG_VICTRON_MAX_FEED_IN, 0) in modbus_writes
    assert (REG_VICTRON_FEED_DC_PV, 0) in modbus_writes
    assert (REG_VICTRON_NO_FEED_AC_PV, 1) in modbus_writes
    writes_after_enter = len(modbus_writes)

    r_hold = await async_manage_pv_curtailment(
        coord_vm,
        export_rate_p=-4.5,
        curtail_threshold_p=0.0,
        supports_pv_curtailment=True,
        shadow_active=False,
        dispatcher_enabled=True,
        ess_mode="Auto",
    )
    assert r_hold["active"] is True and len(modbus_writes) == writes_after_enter

    r_clr = await async_manage_pv_curtailment(
        coord_vm,
        export_rate_p=12.0,
        curtail_threshold_p=0.0,
        supports_pv_curtailment=True,
        shadow_active=False,
        dispatcher_enabled=True,
        ess_mode="Auto",
    )
    assert r_clr["active"] is False
    assert (REG_VICTRON_MAX_FEED_IN, 65535) in modbus_writes
    assert (REG_VICTRON_FEED_DC_PV, 1) in modbus_writes
    assert (REG_VICTRON_NO_FEED_AC_PV, 0) in modbus_writes

    tl_vm = coord_vm.storage.data.get("decision_timeline") or []
    titles_vm = [str(e.get("title") or "") for e in tl_vm if e.get("category") == "inverter"]
    assert "Zero-Export PV Curtailment Active" in titles_vm
    assert "Zero-Export PV Curtailment Cleared" in titles_vm

    lim_eid = "number.solax_export_control_user_limit"
    fake_hass.states.set(lim_eid, "6000", {"min": 0, "max": 10000, "unit_of_measurement": "W"})
    num_writes: list[float] = []
    fake_hass.services.on_call = lambda d, s, data: (
        (
            num_writes.append(float(data["value"])),
            fake_hass.states.set(data["entity_id"], str(data["value"]), {"min": 0, "max": 10000, "unit_of_measurement": "W"}),
        )
        if d == "number" and s == "set_value"
        else None
    )
    coord_ha = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_EXPORT_LIMIT_ENTITY: lim_eid,
            CONF_ENABLE_NEG_EXPORT_CURTAILMENT: True,
            CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P: 0.0,
        },
    )
    r_ha_on = await async_manage_pv_curtailment(
        coord_ha,
        export_rate_p=-2.0,
        curtail_threshold_p=0.0,
        supports_pv_curtailment=True,
        shadow_active=False,
        dispatcher_enabled=True,
        ess_mode="Auto",
    )
    assert r_ha_on["active"] is True and num_writes == [0.0]
    assert coord_ha.storage.get_inverter_baseline()["original_export_limit"] == 6000.0

    await async_restore_inverter_baseline(coord_ha, reason="Stop Test", clear_baseline=True, only_modified=True)
    assert num_writes == [0.0, 6000.0]
    assert float(fake_hass.states.get(lim_eid).state) == 6000.0


# =============================================================================
# BETA.46: PHASE 1 EU SPOT / CURRENCY FOUNDATION & LIVE BOXED CARD ORDER
# =============================================================================


def test_beta46_currency_abstraction_and_dynamic_monetary_sensor_units(
    fake_hass: Any,
) -> None:
    """Verify CurrencySpec resolves GBP/EUR/SEK/NOK/DKK cleanly from hass.config.currency or explicit override and updates MONETARY sensors dynamically."""
    from homeassistant.components.sensor import SensorDeviceClass
    from custom_components.gridiq.const import CONF_CURRENCY_CODE, CONF_MARKET_REGION, MARKET_REGION_EU
    from custom_components.gridiq.currency import resolve_currency_spec
    from custom_components.gridiq.sensor import SENSORS, GridIQSensor

    coord_uk = _make_coordinator(fake_hass, {})
    assert coord_uk.currency_code == "GBP"
    assert coord_uk.currency.format_major(12.34, signed=True) == "+£12.34"
    assert coord_uk.currency.format_minor_rate(15.2, per_kwh=True) == "15.2p/kWh"

    from types import SimpleNamespace
    fake_hass.config = SimpleNamespace(currency="EUR")
    coord_eu = _make_coordinator(fake_hass, {CONF_MARKET_REGION: MARKET_REGION_EU})
    assert coord_eu.currency_code == "EUR"
    assert coord_eu.currency.format_major(-3.5) == "-€3.50"
    assert coord_eu.currency.format_minor_rate(24.5, per_kwh=True) == "24.5 ct/kWh"

    spend_desc = next(d for d in SENSORS if d.key == "daily_electricity_spend")
    assert spend_desc.device_class == SensorDeviceClass.MONETARY
    sen_eu = GridIQSensor(coord_eu, spend_desc)
    assert sen_eu._attr_native_unit_of_measurement == "EUR"

    spec_sek = resolve_currency_spec(fake_hass, {CONF_MARKET_REGION: MARKET_REGION_EU, CONF_CURRENCY_CODE: "SEK"})
    assert spec_sek.code == "SEK"
    assert spec_sek.format_major(42.5) == "42.50 kr"
    assert spec_sek.format_minor_rate(85.0, per_kwh=True) == "85.0 öre/kWh"


def test_beta46_eu_spot_adapter_15min_nordpool_epex_entsoe_tibber_and_dso_vat_overlay(
    fake_hass: Any,
) -> None:
    """Verify EU Spot Adapter auto-discovers & parses 15-min Nord Pool, EPEX Spot, ENTSO-e, and Tibber feeds and applies VAT + surcharge + 24h DSO transport fees cleanly."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.adapters.tariffs.eu_spot_adapter import (
        apply_eu_retail_overlay,
        discover_eu_spot_entities,
        extract_spot_rates_from_state,
        parse_dso_hourly_fees_minor,
    )
    from custom_components.gridiq.adapters.tariffs.kraken_fetcher import (
        resolve_pairing_rates,
        resolve_standard_flat_benchmark,
    )
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_EU_DSO_HOURLY_FEES,
        CONF_EU_EXPORT_SURCHARGE,
        CONF_EU_IMPORT_SURCHARGE,
        CONF_EU_SPOT_IS_ALL_IN,
        CONF_EU_VAT_PCT,
        CONF_IMPORT_RATE_SENSOR,
        CONF_MARKET_REGION,
        CONF_REFERENCE_FLAT_RATE,
        MARKET_REGION_EU,
    )

    base_d = datetime.date(2026, 12, 23)
    start_dt = datetime.datetime(2026, 12, 23, 0, 0, 0)

    qh_today = [0.10, 0.14, 0.20, 0.24] + [-0.05 if 44 <= i < 56 else 0.18 for i in range(4, 96)]
    fake_hass.states.set(
        "sensor.nordpool_kwh_nl_eur_3_10_0",
        "0.12",
        {"unit_of_measurement": "EUR/kWh", "today": qh_today, "tomorrow": []},
    )
    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    reg.entities["sensor.nordpool_kwh_nl_eur_3_10_0"] = er.RegistryEntry(
        entity_id="sensor.nordpool_kwh_nl_eur_3_10_0", platform="nordpool", device_id="np_1"
    )
    found = discover_eu_spot_entities(fake_hass)
    assert found[CONF_IMPORT_RATE_SENSOR] == "sensor.nordpool_kwh_nl_eur_3_10_0"

    parsed_np = extract_spot_rates_from_state(fake_hass.states.get("sensor.nordpool_kwh_nl_eur_3_10_0"), base_date=base_d)
    assert parsed_np["native_slot_minutes"] == 15
    assert len(parsed_np["quarter_hour_minor"]) == 96
    assert parsed_np["half_hour_minor"][datetime.datetime(2026, 12, 23, 0, 0)] == pytest.approx(12.0, abs=0.01)
    assert parsed_np["half_hour_minor"][datetime.datetime(2026, 12, 23, 0, 30)] == pytest.approx(22.0, abs=0.01)
    assert parsed_np["half_hour_minor"][datetime.datetime(2026, 12, 23, 12, 0)] == pytest.approx(-5.0, abs=0.01)

    fake_hass.states.set(
        "sensor.epex_spot_data_market_price",
        "0.08",
        {
            "unit_of_measurement": "EUR/kWh",
            "data": [
                {"start_time": "2026-12-23T10:00:00+01:00", "end_time": "2026-12-23T10:15:00+01:00", "price_per_kwh": 0.06},
                {"start_time": "2026-12-23T10:15:00+01:00", "end_time": "2026-12-23T10:30:00+01:00", "price_per_kwh": 0.10},
            ],
        },
    )
    p_epex = extract_spot_rates_from_state(fake_hass.states.get("sensor.epex_spot_data_market_price"), base_date=base_d)
    assert p_epex["native_slot_minutes"] == 15 and p_epex["source_format"] == "epex_spot"
    assert p_epex["half_hour_minor"][datetime.datetime(2026, 12, 23, 10, 0)] == pytest.approx(8.0, abs=0.01)

    fake_hass.states.set(
        "sensor.entsoe_average_electricity_price",
        "0.15",
        {
            "unit_of_measurement": "EUR/kWh",
            "prices_today": [
                {"time": "2026-12-23 14:00:00+01:00", "price": 0.15},
                {"time": "2026-12-23 15:00:00+01:00", "price": 0.25},
            ],
        },
    )
    p_ent = extract_spot_rates_from_state(fake_hass.states.get("sensor.entsoe_average_electricity_price"), base_date=base_d)
    assert p_ent["native_slot_minutes"] == 60 and p_ent["source_format"] == "entsoe"
    assert p_ent["half_hour_minor"][datetime.datetime(2026, 12, 23, 14, 30)] == pytest.approx(15.0, abs=0.01)

    dso_24 = ",".join(["0.08" if h in (17, 18, 19) else "0.02" for h in range(24)])
    dso_arr = parse_dso_hourly_fees_minor(dso_24)
    assert dso_arr[0] == pytest.approx(2.0) and dso_arr[18] == pytest.approx(8.0)

    cfg_eu = {
        CONF_MARKET_REGION: MARKET_REGION_EU,
        CONF_ACTIVE_TARIFF_PAIRING: "eu_spot_dynamic",
        CONF_IMPORT_RATE_SENSOR: "sensor.nordpool_kwh_nl_eur_3_10_0",
        CONF_EU_SPOT_IS_ALL_IN: False,
        CONF_EU_VAT_PCT: 21.0,
        CONF_EU_IMPORT_SURCHARGE: 0.10,
        CONF_EU_EXPORT_SURCHARGE: -0.02,
        CONF_EU_DSO_HOURLY_FEES: dso_24,
        CONF_REFERENCE_FLAT_RATE: 0.32,
    }
    assert apply_eu_retail_overlay(12.0, hour=0, direction="import", config=cfg_eu) == pytest.approx(29.04, abs=0.02)
    assert apply_eu_retail_overlay(-5.0, hour=12, direction="export", config=cfg_eu) == pytest.approx(-7.0, abs=0.02)

    coord_eu = _make_coordinator(fake_hass, cfg_eu)
    resolved = resolve_pairing_rates(coord_eu, "eu_spot_dynamic", start_dt, is_active_pairing=True)
    assert resolved.region == "EU"
    assert resolved.native_slot_minutes == 15
    assert resolved.import_p[0] == pytest.approx(29.04, abs=0.02)
    assert resolved.export_p[24] == pytest.approx(-7.0, abs=0.02)
    assert any(resolved.offpeak_mask)

    bench = resolve_standard_flat_benchmark(coord_eu, "2026-12-23")
    assert bench["source"] == "eu_reference_flat" and bench["unit_rate_p"] == pytest.approx(32.0)


@pytest.mark.asyncio
async def test_beta46_market_region_gating_config_flow_and_boxed_card_order_with_home_load(
    fake_hass: Any,
) -> None:
    """Verify UK vs EU Config Flow gating skips UK DNO/Octopus fields on EU installs, and Live Tab Boxed cards follow the exact 8-tile order with Home Load inside Home & Grid."""
    import json as _json
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_EU_DSO_HOURLY_FEES,
        CONF_EU_VAT_PCT,
        CONF_MARKET_REGION,
        CONF_TARIFF_POSTCODE,
        CONF_TARIFF_REGION,
        MARKET_REGION_EU,
        MARKET_REGION_UK,
    )

    uk_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_MARKET_REGION: MARKET_REGION_UK}).schema}
    eu_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_MARKET_REGION: MARKET_REGION_EU}).schema}
    assert CONF_TARIFF_POSTCODE in uk_keys and CONF_TARIFF_REGION in uk_keys
    assert CONF_EU_VAT_PCT not in uk_keys
    assert CONF_TARIFF_POSTCODE not in eu_keys and CONF_TARIFF_REGION not in eu_keys
    assert CONF_EU_VAT_PCT in eu_keys and CONF_EU_DSO_HOURLY_FEES in eu_keys

    coord_eu = _make_coordinator(
        fake_hass,
        {CONF_MARKET_REGION: MARKET_REGION_EU, CONF_ACTIVE_TARIFF_PAIRING: "eu_spot_dynamic"},
    )
    assert coord_eu.is_international is True
    assert coord_eu.is_octopus_tariff is False
    await coord_eu.async_refresh_tariffs(force=True)

    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    bento_seg = ge_txt.split('<div class="gvis-bento">', 1)[1].split("_renderLiveLatestDecisionPeek()", 1)[0]
    expected_order = [
        'data-gvis="box-brain"',
        'data-gvis="box-battery"',
        'data-gvis="box-grid"',
        'data-gvis="box-solar"',
        'data-gvis="box-hp"',
        'data-gvis="box-ev"',
        'data-gvis="box-load"',
        'data-gvis="box-savings"',
    ]
    positions = [bento_seg.index(tok) for tok in expected_order]
    assert positions == sorted(positions), f"Boxed card DOM order mismatch: {positions}"

    assert 'data-gvis="grid-home-val"' in bento_seg
    assert 'data-gvis="grid-home-pace"' in bento_seg
    assert "setTxt('grid-home-val'" in ge_txt
    assert "setTxt('grid-home-pace'" in ge_txt

    manifest = _json.loads((root_dir / "custom_components" / "gridiq" / "manifest.json").read_text(encoding="utf-8"))
    for dep in ("nordpool", "tibber", "epex_spot", "entsoe"):
        assert dep in manifest["after_dependencies"]


@pytest.mark.asyncio
async def test_beta46_startup_prunes_stale_1p_grid_power_and_health_alerts_respects_3phase(
    fake_hass: Any,
) -> None:
    """Verify Proactive Health Alerts ignore stale 1P grid_power on 3-phase systems (e.g. sensor.grid_power_victron), alert on real L1-L3 dropouts, and startup permanently prunes orphaned opposite-topology keys from entry.data/options."""
    from types import SimpleNamespace
    from custom_components.gridiq import _prune_orphaned_topology_config
    from custom_components.gridiq.const import (
        CONF_BATTERY_POWER,
        CONF_BATTERY_SOC,
        CONF_ENABLE_HEALTH_ALERTS,
        CONF_GRID_POWER,
        CONF_GRID_POWER_L1,
        CONF_GRID_POWER_L2,
        CONF_GRID_POWER_L3,
        CONF_HEALTH_NOTIFY_TARGETS,
        CONF_HOME_POWER,
        CONF_PHASE_L1,
        CONF_PHASE_L2,
        CONF_PHASE_L3,
        CONF_PHASE_MODE,
        PHASE_SINGLE,
        PHASE_THREE,
    )
    from custom_components.gridiq.engines.health_alerts import async_evaluate_health_alerts

    sent: list[dict[str, Any]] = []
    fake_hass.services.set_available("notify", "mobile_app_admin", True)
    fake_hass.services.on_call = lambda d, s, p: sent.append(dict(p))

    fake_hass.states.set("sensor.gx_soc", "82.0")
    fake_hass.states.set("sensor.gx_batt_pwr", "-1500")
    fake_hass.states.set("sensor.gx_grid_l1", "200")
    fake_hass.states.set("sensor.gx_grid_l2", "150")
    fake_hass.states.set("sensor.gx_grid_l3", "100")
    fake_hass.states.set("sensor.grid_power_victron", "unavailable")  # legacy dead 1P sensor!

    cfg_3p = {
        CONF_PHASE_MODE: PHASE_THREE,
        CONF_BATTERY_SOC: "sensor.gx_soc",
        CONF_BATTERY_POWER: "sensor.gx_batt_pwr",
        CONF_GRID_POWER: "sensor.grid_power_victron",  # orphaned leftover from old 1P setup
        CONF_HOME_POWER: "sensor.old_1p_home",
        CONF_GRID_POWER_L1: "sensor.gx_grid_l1",
        CONF_GRID_POWER_L2: "sensor.gx_grid_l2",
        CONF_GRID_POWER_L3: "sensor.gx_grid_l3",
        CONF_PHASE_L1: "sensor.gx_load_l1",
        CONF_PHASE_L2: "sensor.gx_load_l2",
        CONF_PHASE_L3: "sensor.gx_load_l3",
        CONF_ENABLE_HEALTH_ALERTS: True,
        CONF_HEALTH_NOTIFY_TARGETS: ["notify.mobile_app_admin"],
    }
    coord = _make_coordinator(fake_hass, cfg_3p)

    # 1. Even BEFORE config pruning, health_alerts MUST ignore stale 1P sensor.grid_power_victron on 3P!
    t0 = datetime.datetime(2026, 12, 23, 10, 0, 0)
    assert (await async_evaluate_health_alerts(coord, now=t0))["sent"] == 0
    assert (await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=45)))["sent"] == 0
    assert len(sent) == 0

    # 2. If a real 3-phase sensor (L1) goes unavailable >30 min, health_alerts DOES fire!
    fake_hass.states.set("sensor.gx_grid_l1", "unavailable")
    assert (await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=50)))["sent"] == 0
    r_real = await async_evaluate_health_alerts(coord, now=t0 + datetime.timedelta(minutes=90))
    assert r_real["sent"] == 1
    assert "sensor.gx_grid_l1" in sent[-1]["message"]
    assert "sensor.grid_power_victron" not in sent[-1]["message"]

    # 3. Startup cleanup permanently removes stale 1P keys from BOTH entry.data and entry.options!
    updates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    entry = SimpleNamespace(
        entry_id="test_3p_cleanup",
        data={
            CONF_PHASE_MODE: PHASE_SINGLE,
            CONF_GRID_POWER: "sensor.grid_power_victron",
            CONF_HOME_POWER: "sensor.old_1p_home",
            CONF_BATTERY_SOC: "sensor.gx_soc",
        },
        options={
            CONF_PHASE_MODE: PHASE_THREE,
            CONF_GRID_POWER_L1: "sensor.gx_grid_l1",
            CONF_GRID_POWER_L2: "sensor.gx_grid_l2",
            CONF_GRID_POWER_L3: "sensor.gx_grid_l3",
        },
    )

    def _fake_update(ent: Any, *, data: Any = None, options: Any = None) -> None:
        if data is not None:
            ent.data = data
        if options is not None:
            ent.options = options
        updates.append((dict(ent.data), dict(ent.options)))

    fake_hass.config_entries = SimpleNamespace(async_update_entry=_fake_update)
    removed = _prune_orphaned_topology_config(fake_hass, entry)
    assert any("grid_power=sensor.grid_power_victron" in r for r in removed)
    assert CONF_GRID_POWER not in entry.data and CONF_HOME_POWER not in entry.data
    assert entry.options[CONF_GRID_POWER_L1] == "sensor.gx_grid_l1"
    assert len(updates) == 1

    # Second run is a clean no-op
    assert _prune_orphaned_topology_config(fake_hass, entry) == []
    assert len(updates) == 1


# =============================================================================
# BETA.47: PHASE 2 NATIVE 15-MINUTE EU DP / DISPATCH / BILLING + DIVERTER CLEANUP
# =============================================================================


@pytest.mark.asyncio
async def test_beta47_native_15min_eu_dp_192_slots_billing_and_dispatcher(
    fake_hass: Any,
) -> None:
    """Verify native 15-min EU spot feeds resolve to 192 slots (96/day), run the 48h DP cleanly without disturbing UK 30-min mode, bill on exact 15-min boundaries, and dispatch using 900s slot width."""
    from custom_components.gridiq.adapters.tariffs.eu_spot_adapter import detect_active_slot_minutes
    from custom_components.gridiq.adapters.tariffs.kraken_fetcher import resolve_pairing_rates
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_EU_SPOT_IS_ALL_IN,
        CONF_IMPORT_RATE_SENSOR,
        CONF_MARKET_REGION,
        MARKET_REGION_EU,
    )
    from custom_components.gridiq.engines.billing import _resolve_active_rates
    from custom_components.gridiq.engines.dispatcher import (
        _describe_active_export_horizon,
        _infer_schedule_slot_ms,
    )
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    base_d = datetime.date(2026, 12, 23)
    start_dt = datetime.datetime(2026, 12, 23, 0, 0, 0)

    # 96 distinct quarter-hour prices in EUR/kWh:
    # 02:00-02:15 (idx 8) = 0.04 EUR (4 ct), 02:15-02:30 (idx 9) = 0.25 EUR (25 ct) — impossible to separate at 30-min!
    # 18:00-18:15 (idx 72) = 0.45 EUR (45 ct spike!)
    qh_prices = [0.20] * 96
    qh_prices[8] = 0.04   # 02:00..02:15 cheap quarter-hour
    qh_prices[9] = 0.25   # 02:15..02:30 expensive quarter-hour
    qh_prices[72] = 0.45  # 18:00..18:15 evening spike
    fake_hass.states.set(
        "sensor.nordpool_15m_nl",
        "0.20",
        {"unit_of_measurement": "EUR/kWh", "today": qh_prices, "tomorrow": qh_prices},
    )

    cfg_eu = {
        CONF_MARKET_REGION: MARKET_REGION_EU,
        CONF_ACTIVE_TARIFF_PAIRING: "eu_spot_dynamic",
        CONF_IMPORT_RATE_SENSOR: "sensor.nordpool_15m_nl",
        CONF_EU_SPOT_IS_ALL_IN: True,
    }
    coord_eu = _make_coordinator(fake_hass, cfg_eu)
    assert detect_active_slot_minutes(coord_eu, base_date=base_d) == 15

    # UK coordinator MUST stay 30-minute!
    coord_uk = _make_coordinator(fake_hass, {})
    assert detect_active_slot_minutes(coord_uk, base_date=base_d) == 30

    # Resolve 192 quarter-hourly slots
    resolved = resolve_pairing_rates(
        coord_eu, "eu_spot_dynamic", start_dt, is_active_pairing=True, num_slots=192, slot_minutes=15
    )
    assert resolved.slot_minutes == 15 and resolved.slots_per_day == 96
    assert len(resolved.import_p) == 192
    assert resolved.import_p[8] == pytest.approx(4.0, abs=0.01)
    assert resolved.import_p[9] == pytest.approx(25.0, abs=0.01)
    assert resolved.import_p[72] == pytest.approx(45.0, abs=0.01)

    # Quarter-hourly billing distinguishes 02:05 (4.0 ct) vs 02:20 (25.0 ct)!
    imp_0205, mode_0205, _, _, _, _ = _resolve_active_rates(coord_eu, datetime.datetime(2026, 12, 23, 2, 5, 0))
    imp_0220, mode_0220, _, _, _, _ = _resolve_active_rates(coord_eu, datetime.datetime(2026, 12, 23, 2, 20, 0))
    assert imp_0205 == pytest.approx(0.04, abs=0.001) and mode_0205 == "Spot Import"
    assert imp_0220 == pytest.approx(0.25, abs=0.001) and mode_0220 == "Spot Import"

    # Run 192-slot 48h DP solver natively at 15-min resolution
    spec = {
        "pairing_id": "eu_spot_dynamic",
        "label": "EU Spot Dynamic",
        "short_label": "EU Spot",
        "supplier": "International Spot",
        "region": "EU",
        "import_source": "eu_spot_nordpool_array",
        "export_source": "manual",
        "forecast_slots_count": 0,
        "import_p": resolved.import_p,
        "export_p": [35.0 if (i % 96) == 72 else 8.0 for i in range(192)],
        "offpeak_mask": resolved.offpeak_mask,
        "import_is_dynamic": True,
        "export_is_dynamic": True,
        "standing_charge_p": 40.0,
        "supports_smart_slots": False,
        "confirmed_import_mask": [True] * 192,
        "confirmed_export_mask": [True] * 192,
        "slot_minutes": 15,
    }
    res15 = _solve_single_pairing_dp(
        spec,
        start_sim_dt=start_dt,
        midnight_start_kwh=5.0,
        live_start_kwh=5.0,
        battery_capacity_kwh=10.0,
        floor_kwh=2.0,
        max_grid_charge_kwh=9.5,
        max_charge_rate_kw=5.0,
        max_export_rate_kw=5.0,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.15] * 192,
        solar_horizon=[0.0] * 192,
        free_session_horizon=[False] * 192,
        free_overlap_hrs_horizon=[0.0] * 192,
        free_cap_import_kwh_horizon=[0.0] * 192,
        intelligent_slot_horizon=[False] * 192,
        t_now=0,
        t_now_rem_hrs=0.25,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
        slot_minutes=15,
    )
    assert res15["slot_minutes"] == 15 and res15["slots_per_day"] == 96
    assert len(res15["plan"]) == 96 and len(res15["plan_tomorrow"]) == 96
    assert res15["plan"][8]["time"].endswith("02:00")
    assert res15["plan"][9]["time"].endswith("02:15")
    assert res15["plan"][8]["state"] == "📥"  # Charges on 02:00..02:15 cheap quarter-hour!
    assert res15["plan"][9]["state"] != "📥"  # Skips 02:15..02:30 expensive quarter-hour!
    assert res15["plan"][72]["state"] == "📤"  # Exports on 18:00..18:15 spike!

    # Dispatcher schedule horizon helper infers 900,000 ms (15 min) from consecutive timestamps
    assert _infer_schedule_slot_ms(res15["export_sched"]) == 900000
    exp_horizon_txt = _describe_active_export_horizon(res15["export_sched"], 72, abs(res15["export_sched"][72][1]))
    assert "18:15" in exp_horizon_txt


@pytest.mark.asyncio
async def test_beta47_diverter_power_moved_to_thermal_and_deduplicated_in_load_learning(
    fake_hass: Any,
) -> None:
    """Verify CONF_DIVERTER_POWER moved from Tariffs -> Thermal, DHW auto-inherits matching PhaseAssist CT, and coordinator load learning deduplicates Eddi CT mapped in both Thermal and PhaseAssist."""
    from custom_components.gridiq.adapters.heatpumps.base_heatpump import (
        resolve_effective_diverter_power_entity,
    )
    from custom_components.gridiq.config_flow import _tariffs_schema, _thermal_schema
    from custom_components.gridiq.const import (
        CONF_DIVERTER_BOOST_ENTITY,
        CONF_DIVERTER_POWER,
        CONF_HOME_POWER,
        CONF_SMART_LOAD1_POWER_ENTITY,
        CONF_SMART_LOAD1_SWITCH,
        CONF_SMART_LOAD2_POWER_ENTITY,
        CONF_SMART_LOAD2_SWITCH,
    )

    # 1. Config Flow placement: removed from Tariffs, present in Thermal
    tariff_keys = {getattr(k, "schema", k) for k in _tariffs_schema({}).schema}
    thermal_keys = {getattr(k, "schema", k) for k in _thermal_schema({}).schema}
    assert CONF_DIVERTER_POWER not in tariff_keys
    assert CONF_DIVERTER_POWER in thermal_keys

    # 2. Auto-inherit PhaseAssist power entity when CONF_DIVERTER_POWER is blank but boost entity matches
    cfg_inherit = {
        CONF_DIVERTER_BOOST_ENTITY: "select.eddi_mode",
        CONF_SMART_LOAD1_SWITCH: "select.eddi_mode",
        CONF_SMART_LOAD1_POWER_ENTITY: "sensor.eddi_ct_power",
    }
    assert resolve_effective_diverter_power_entity(cfg_inherit) == "sensor.eddi_ct_power"

    # 3. Load learning subtracts deduplicated union (Eddi 3.0 kW mapped in BOTH Thermal & Load 1 + Load 2 1.0 kW -> 4.0 kW total, NOT 7.0 kW!)
    fake_hass.states.set("sensor.home_total", "6000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.eddi_ct_power", "3000", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.hottub_power", "1000", {"unit_of_measurement": "W"})
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_HOME_POWER: "sensor.home_total",
            CONF_DIVERTER_POWER: "sensor.eddi_ct_power",
            CONF_SMART_LOAD1_SWITCH: "select.eddi_mode",
            CONF_SMART_LOAD1_POWER_ENTITY: "sensor.eddi_ct_power",
            CONF_SMART_LOAD2_SWITCH: "switch.hottub",
            CONF_SMART_LOAD2_POWER_ENTITY: "sensor.hottub_power",
        },
    )
    # Seed initial timestamp 30 minutes ago so integration adds 0.5h * (6.0 - 4.0) = 1.0 kWh!
    from homeassistant.util import dt as dt_util

    now_dt = dt_util.now().replace(tzinfo=None)
    coord._last_usage_sample_ts = now_dt - datetime.timedelta(minutes=30)
    coord._last_usage_hour = now_dt.hour
    coord._usage_hour_accum_kwh = 0.0
    await coord.async_record_hourly_usage()
    assert coord._usage_hour_accum_kwh == pytest.approx(1.0, abs=0.05)


def test_beta47_frontend_15min_rates_and_agenda_chart_wiring() -> None:
    """Verify frontend gridiq-energy-card.js supports dynamic 15-min / 30-min Rates & Agenda rendering."""
    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "_getPlanSlotMinutes(planObj)" in ge_txt
    assert "const slotsPerDay = Math.round(1440 / slotMinutes);" in ge_txt
    assert "All ${slotsPerDay}" in ge_txt
    assert "${slotMinutes === 15 ? '15-min' : 'half-hour'} slots" in ge_txt
    assert "15m EU" in ge_txt


# =============================================================================
# BETA.48: PHASE 3 MONTHLY CAPACITY-TARIFF PEAK SHAVING + SVG LABEL FIX
# =============================================================================


def test_beta48_capacity_tariff_tracker_flanders_15m_sweden_60m_top3_night_weight_and_rollover(
    fake_hass: Any,
) -> None:
    """Verify rolling 15m (Flanders Capaciteitstarief 2.5 kW floor, solar export excluded), 60m Top-3 distinct days + 50% night weight (Sweden Ellevio), and automatic month rollover."""
    from custom_components.gridiq.const import (
        CONF_CAPACITY_FLOOR_KW,
        CONF_CAPACITY_NIGHT_WEIGHT,
        CONF_CAPACITY_RATE_PER_KW_MONTH,
        CONF_CAPACITY_TARGET_KW,
        CONF_CAPACITY_TOP_N_PEAKS,
        CONF_CAPACITY_WINDOW_MIN,
        CONF_ENABLE_CAPACITY_TARIFF,
    )
    from custom_components.gridiq.engines.capacity_tariff import update_capacity_peak_tracker

    coord_be = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_CAPACITY_TARIFF: True,
            CONF_CAPACITY_WINDOW_MIN: 15,
            CONF_CAPACITY_TOP_N_PEAKS: 1,
            CONF_CAPACITY_FLOOR_KW: 2.5,
            CONF_CAPACITY_TARGET_KW: 3.0,
            CONF_CAPACITY_RATE_PER_KW_MONTH: 4.8,
            CONF_CAPACITY_NIGHT_WEIGHT: 1.0,
        },
    )
    t0 = datetime.datetime(2026, 12, 10, 18, 0, 0)
    s0 = update_capacity_peak_tracker(coord_be, total_grid_import_kw=0.0, now=t0)
    assert s0["billed_peak_kw"] == 2.5 and s0["active_ceiling_kw"] == 3.0

    s1 = update_capacity_peak_tracker(coord_be, total_grid_import_kw=3.0, now=t0 + datetime.timedelta(minutes=3))
    assert s1["realtime_power_limit_kw"] >= 2.8

    update_capacity_peak_tracker(coord_be, total_grid_import_kw=4.0, now=t0 + datetime.timedelta(minutes=14))
    s_next = update_capacity_peak_tracker(coord_be, total_grid_import_kw=0.5, now=t0 + datetime.timedelta(minutes=16))
    assert s_next["billed_peak_kw"] == pytest.approx(3.13, abs=0.05)
    assert s_next["active_ceiling_kw"] == s_next["billed_peak_kw"]

    s_jan = update_capacity_peak_tracker(coord_be, total_grid_import_kw=-5.0, now=datetime.datetime(2027, 1, 1, 0, 5, 0))
    assert s_jan["month_key"] == "2027-01"
    assert s_jan["billed_peak_kw"] == 2.5 and s_jan["top_peaks_kw"] == []

    coord_se = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_CAPACITY_TARIFF: True,
            CONF_CAPACITY_WINDOW_MIN: 60,
            CONF_CAPACITY_TOP_N_PEAKS: 3,
            CONF_CAPACITY_FLOOR_KW: 2.0,
            CONF_CAPACITY_TARGET_KW: 4.0,
            CONF_CAPACITY_RATE_PER_KW_MONTH: 81.25,
            CONF_CAPACITY_NIGHT_WEIGHT: 0.5,
        },
    )
    st_se = coord_se.storage.get_capacity_tariff_state()
    st_se["month_key"] = "2026-12"
    st_se["daily_peaks_kw"] = {"2026-12-01": 6.0, "2026-12-02": 5.0, "2026-12-03": 4.5}

    s_night = update_capacity_peak_tracker(
        coord_se, total_grid_import_kw=0.0, now=datetime.datetime(2026, 12, 10, 2, 0, 0)
    )
    assert s_night["billed_peak_kw"] == pytest.approx(5.17, abs=0.02)
    assert s_night["active_ceiling_kw"] == pytest.approx(4.5, abs=0.01)
    assert s_night["active_weight"] == 0.5
    assert s_night["realtime_power_limit_kw"] >= 8.5


def test_beta48_dp_capacity_peak_breach_penalty_stretches_overnight_charging(
    fake_hass: Any,
) -> None:
    """Verify DP peak-breach penalty automatically stretches overnight charging at lower kW instead of slamming full inverter rate and breaching capacity_ceiling_kw."""
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    start_dt = datetime.datetime(2026, 12, 23, 0, 0, 0)
    imp_96 = [5.0 if (i % 48) < 12 else 30.0 for i in range(96)]
    exp_96 = [8.0] * 96
    op_96 = [(i % 48) < 12 for i in range(96)]
    spec = {
        "pairing_id": "eu_spot_dynamic",
        "label": "EU Spot Dynamic",
        "short_label": "EU Spot",
        "supplier": "International Spot",
        "region": "EU",
        "import_source": "eu_spot_nordpool",
        "export_source": "manual",
        "forecast_slots_count": 0,
        "import_p": imp_96,
        "export_p": exp_96,
        "offpeak_mask": op_96,
        "import_is_dynamic": True,
        "export_is_dynamic": False,
        "standing_charge_p": 40.0,
        "supports_smart_slots": False,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
    }
    common = dict(
        start_sim_dt=start_dt,
        midnight_start_kwh=3.0,
        live_start_kwh=3.0,
        battery_capacity_kwh=15.0,
        floor_kwh=3.0,
        max_grid_charge_kwh=14.25,
        max_charge_rate_kw=10.0,
        max_export_rate_kw=5.0,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=[0.35] * 96,
        solar_horizon=[0.0] * 96,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
    )

    res_uncapped = _solve_single_pairing_dp(spec, **common)
    res_capped = _solve_single_pairing_dp(
        spec,
        capacity_ceiling_kw=3.5,
        capacity_rate_minor_per_kw=500.0,
        capacity_night_weight=1.0,
        capacity_top_n=1,
        **common,
    )
    peak_uncapped = max(float(pt[1]) for pt in res_uncapped["charge_sched"][:12])
    peak_capped = max(float(pt[1]) for pt in res_capped["charge_sched"][:12])
    assert peak_uncapped >= 5.0
    assert peak_capped < peak_uncapped
    assert peak_capped <= 3.5


@pytest.mark.asyncio
async def test_beta48_phaseassist_capacity_peak_guard_tiers_1_to_3_and_svg_label_fix(
    fake_hass: Any,
) -> None:
    """Verify PhaseAssist Capacity Peak Guard throttles Tier 1 battery, sheds Tier 1.5 Smart Loads, clamps Tier 2 EV amps, and activates Tier 3 Self-Use shaving — plus verify EU-only Config Flow gating and Rates SVG overlap fix."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_ENABLE_CAPACITY_TARIFF,
        CONF_MARKET_REGION,
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        MARKET_REGION_EU,
        MARKET_REGION_UK,
        SMART_LOAD_ROLE_SHED,
    )
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    uk_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_MARKET_REGION: MARKET_REGION_UK}).schema}
    eu_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_MARKET_REGION: MARKET_REGION_EU}).schema}
    assert CONF_ENABLE_CAPACITY_TARIFF not in uk_keys
    assert CONF_ENABLE_CAPACITY_TARIFF in eu_keys

    sw_eid = "switch.boiler_immersion"
    fake_hass.states.set(sw_eid, "on")
    fake_hass.services.on_call = lambda d, s, data: (
        fake_hass.states.set(data["entity_id"], "on" if s == "turn_on" else "off")
        if d == "switch" and s in ("turn_on", "turn_off")
        else None
    )
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_SMART_LOAD1_NAME: "Boiler Immersion",
            CONF_SMART_LOAD1_SWITCH: sw_eid,
            CONF_SMART_LOAD1_POWER_KW: 2.0,
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_SHED,
            CONF_SMART_LOAD1_PHASE: "L1",
        },
    )
    caps = InverterCapabilities(supports_direct_charge_kw=True)
    cap_snap = {"enabled": True, "realtime_power_limit_kw": 3.5, "billed_peak_kw": 3.5}

    inv_t1 = InverterTelemetry(battery_soc_pct=50.0, battery_power_kw=2.85, pv_power_kw=0.0, grid_power_kw=5.0, home_power_kw=2.0)
    pa_t1 = evaluate_phase_assist(
        coord, inv_t1, caps=caps, current_soc_pct=50.0, max_charge_rate_kw=5.0, capacity_snapshot=cap_snap, mono_now=100.0
    )
    assert pa_t1.enabled is True and pa_t1.capacity_guard_enabled is True
    assert pa_t1.tier1_battery_throttled is True
    assert pa_t1.max_allowed_batt_charge_kw == pytest.approx(1.5, abs=0.25)

    inv_t3 = InverterTelemetry(battery_soc_pct=65.0, battery_power_kw=0.0, pv_power_kw=0.0, grid_power_kw=4.5, home_power_kw=4.5)
    pa_t3 = evaluate_phase_assist(
        coord, inv_t3, caps=caps, current_soc_pct=65.0, ev_power_kw=2.3, max_charge_rate_kw=5.0, capacity_snapshot=cap_snap, mono_now=200.0
    )
    assert pa_t3.over_capacity_limit is True
    assert pa_t3.tier1_battery_pause is True
    assert pa_t3.tier3_peak_shave_active is True
    assert pa_t3.tier2_ev_max_amps is not None and pa_t3.tier2_ev_max_amps <= 6

    sl_res = await async_evaluate_smart_loads(
        coord, inv_t3, pa_t3, current_soc_pct=65.0, import_rate_p=20.0, export_rate_p=8.0, mono_now=200.0
    )
    assert sl_res["shed_count"] == 1
    assert fake_hass.states.get(sw_eid).state == "off"

    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "const nearRight = bxNum > (W - padR - 72);" in ge_txt
    assert "Peak Top-Up ≥ ${this._formatRateMinor(triggerP, 1)}" in ge_txt


# =============================================================================
# BETA.49: PLUGGABLE SOLAR FORECAST ADAPTERS, UI GATING & README TAGLINE
# =============================================================================


def test_beta49_open_meteo_multi_plane_15min_and_generic_solar_adapters(
    fake_hass: Any,
) -> None:
    """Verify Open-Meteo sums multiple roof planes at 15-min resolution, Generic reads Solcast-shaped attrs, and local damping applies without API write."""
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.adapters.solar import build_solar_forecast_snapshot
    from custom_components.gridiq.const import (
        CONF_SOLAR_FORECAST_BACKEND,
        CONF_SOLAR_FORECAST_ENTITIES,
        CONF_SOLCAST_TODAY,
        SOLAR_BACKEND_GENERIC,
        SOLAR_BACKEND_OPEN_METEO,
    )
    from custom_components.gridiq.engines.helpers import extract_solcast_hourly

    today_d = dt_util.now().date()
    d_str = today_d.isoformat()
    tmrw_str = (today_d + datetime.timedelta(days=1)).isoformat()

    # Open-Meteo East + West roof strings (15-min wh_period entries at 12:00..12:45)
    east_wh = {
        f"{d_str}T12:00:00": 250,
        f"{d_str}T12:15:00": 250,
        f"{d_str}T12:30:00": 250,
        f"{d_str}T12:45:00": 250,
        f"{tmrw_str}T12:00:00": 500,
    }
    west_wh = {
        f"{d_str}T12:00:00": 500,
        f"{d_str}T12:15:00": 500,
        f"{d_str}T12:30:00": 500,
        f"{d_str}T12:45:00": 500,
        f"{tmrw_str}T12:00:00": 500,
    }
    fake_hass.states.set("sensor.open_meteo_east", "1.0", {"wh_period": east_wh})
    fake_hass.states.set("sensor.open_meteo_west", "2.0", {"wh_period": west_wh})

    coord_om = _make_coordinator(
        fake_hass,
        {
            CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_OPEN_METEO,
            CONF_SOLAR_FORECAST_ENTITIES: ["sensor.open_meteo_east", "sensor.open_meteo_west"],
        },
    )
    assert coord_om.solar_forecast_enabled is True
    assert coord_om.solcast_enabled is True  # Backwards-compat alias
    assert coord_om.solar_forecast_capabilities.supports_confidence_bands is False
    assert coord_om.solar_forecast_capabilities.supports_external_dampening_write is False
    assert coord_om.solar_forecast_capabilities.supports_manual_poll is False

    # Summed raw forecast at 12:00 = 1.0 kWh (east) + 2.0 kWh (west) = 3.0 kWh
    h_raw = extract_solcast_hourly(coord_om, CONF_SOLCAST_TODAY, apply_local_damping=False)
    assert h_raw[12] == pytest.approx(3.0, abs=0.01)

    # Local damping applies even if damping_write_enable=True because Open-Meteo doesn't support API write!
    coord_om.controls["damping_write_enable"] = True
    coord_om.storage.data["solar_damping_factors"] = [0.8 if h == 12 else 1.0 for h in range(24)]
    h_damped = extract_solcast_hourly(coord_om, CONF_SOLCAST_TODAY, apply_local_damping=True, estimate_mode="P10 (Conservative)")
    assert h_damped[12] == pytest.approx(2.4, abs=0.01)

    snap = build_solar_forecast_snapshot(coord_om)
    assert snap["backend"] == "open_meteo"
    assert snap["short_label"] == "Open-Meteo"
    assert snap["today_kwh"] == pytest.approx(3.0, abs=0.01)
    assert snap["tomorrow_kwh"] == pytest.approx(1.0, abs=0.01)
    assert len(snap["outlook_days"]) == 2

    # Generic custom sensor with detailedHourly P10/P50 bands
    fake_hass.states.set(
        "sensor.custom_solar_fc",
        "4.0",
        {
            "detailedHourly": [
                {"period_start": f"{d_str}T12:00:00", "pv_estimate": 4.0, "pv_estimate10": 3.2}
            ]
        },
    )
    coord_gen = _make_coordinator(
        fake_hass,
        {
            CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_GENERIC,
            CONF_SOLAR_FORECAST_ENTITIES: ["sensor.custom_solar_fc"],
        },
    )
    assert extract_solcast_hourly(coord_gen, CONF_SOLCAST_TODAY, apply_local_damping=False, estimate_mode="P10 (Conservative)")[12] == pytest.approx(3.2, abs=0.01)
    assert coord_gen.solar_adapter.get_confidence_ratio(coord_gen, 12, 12) == pytest.approx(0.8, abs=0.01)


@pytest.mark.asyncio
async def test_beta49_forecast_solar_get_forecast_config_entry_cache_and_shift_1h(
    fake_hass: Any,
) -> None:
    """Verify HA 2026.9+ forecast_solar.get_forecast uses `config_entry` (not config_entry_id), caches normalized arrays, and applies optional -1h period-end shift."""
    from types import SimpleNamespace
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_FORECAST_SOLAR_ENTRY_IDS,
        CONF_FORECAST_SOLAR_SHIFT_BACK_1H,
        CONF_SOLAR_FORECAST_BACKEND,
        SOLAR_BACKEND_FORECAST_SOLAR,
    )

    today_str = dt_util.now().date().isoformat()
    seen_calls: list[dict[str, Any]] = []

    async def _fake_call(domain: str, service: str, data: dict[str, Any], blocking: bool = False, return_response: bool = False) -> dict[str, Any]:
        seen_calls.append({"domain": domain, "service": service, "data": dict(data), "return_response": return_response})
        return {
            "watts": {f"{today_str}T13:00:00": 2500},
            "wh_period": {f"{today_str}T13:00:00": 2400, f"{today_str}T14:00:00": 1600},
        }

    fake_hass.services.set_available("forecast_solar", "get_forecast", True)
    fake_hass.services.async_call = _fake_call
    fake_hass.config_entries = SimpleNamespace(
        async_entries=lambda dom: [SimpleNamespace(entry_id="fs_entry_1", title="South Roof", disabled_by=None)] if dom == "forecast_solar" else []
    )

    coord_fs = _make_coordinator(
        fake_hass,
        {
            CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_FORECAST_SOLAR,
            CONF_FORECAST_SOLAR_ENTRY_IDS: ["fs_entry_1"],
            CONF_FORECAST_SOLAR_SHIFT_BACK_1H: True,
        },
    )
    ok = await coord_fs.async_refresh_solar_forecasts(force=True)
    assert ok is True
    assert len(seen_calls) == 1
    assert seen_calls[0]["domain"] == "forecast_solar"
    assert seen_calls[0]["service"] == "get_forecast"
    assert seen_calls[0]["data"]["config_entry"] == "fs_entry_1"
    assert "config_entry_id" not in seen_calls[0]["data"]
    assert seen_calls[0]["return_response"] is True

    # Shifted -1h: 13:00 -> 12:00 (2.4 kWh), 14:00 -> 13:00 (1.6 kWh)
    day0 = coord_fs.solar_adapter.get_day_forecast(coord_fs, day_offset=0)
    assert day0.hourly_p50_kwh[12] == pytest.approx(2.4, abs=0.01)
    assert day0.hourly_p50_kwh[13] == pytest.approx(1.6, abs=0.01)
    assert day0.total_kwh == pytest.approx(4.0, abs=0.01)


def test_beta49_non_solcast_stricter_pv_drop_alert_threshold_and_switch_gating(
    fake_hass: Any,
) -> None:
    """Verify non-Solcast PV Drop alerts require >=55% drop (vs 35% default on Solcast) and 2.0 kWh expected floor, and `solcast_api_write` switch is hidden on non-Solcast providers."""
    from homeassistant.util import dt as dt_util
    from custom_components.gridiq.const import (
        CONF_ENABLE_HEALTH_ALERTS,
        CONF_HEALTH_PV_DROP_PCT,
        CONF_SOLAR_FORECAST_BACKEND,
        CONF_SOLAR_FORECAST_ENTITIES,
        CONF_SOLCAST_TODAY,
        SOLAR_BACKEND_OPEN_METEO,
        SOLAR_BACKEND_SOLCAST,
    )
    from custom_components.gridiq.engines.health_alerts import _check_clear_day_pv_drop
    from custom_components.gridiq.switch import active_switch_descriptions

    now_dt = dt_util.now().replace(hour=13, minute=10, second=0, microsecond=0, tzinfo=None)
    date_str = now_dt.strftime("%Y-%m-%d")
    today_d = now_dt.date().isoformat()

    # Expected 2h (11:00-13:00) = 4.0 kWh (2.0 + 2.0)
    fake_hass.states.set(
        "sensor.open_meteo_south",
        "4.0",
        {"wh_period": {f"{today_d}T11:00:00": 2000, f"{today_d}T12:00:00": 2000}},
    )
    coord_om = _make_coordinator(
        fake_hass,
        {
            CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_OPEN_METEO,
            CONF_SOLAR_FORECAST_ENTITIES: ["sensor.open_meteo_south"],
            CONF_ENABLE_HEALTH_ALERTS: True,
            CONF_HEALTH_PV_DROP_PCT: 35,
        },
    )
    # 45% drop (2.2 kWh vs 4.0 kWh) -> suppressed on Open-Meteo because stricter >=55% threshold applies!
    pv_hist_45 = [None] * 24
    pv_hist_45[10] = 1.0
    pv_hist_45[12] = 3.2  # actual_2h = 2.2 kWh (45% drop)
    coord_om.storage.data["pv_daily_history"] = {date_str: pv_hist_45}
    assert _check_clear_day_pv_drop(coord_om, now_dt, inverter_offline=False) is None

    # 65% drop (1.4 kWh vs 4.0 kWh) -> triggers "Large Solar Output Drop" naming Open-Meteo!
    pv_hist_65 = [None] * 24
    pv_hist_65[10] = 1.0
    pv_hist_65[12] = 2.4  # actual_2h = 1.4 kWh (65% drop)
    coord_om.storage.data["pv_daily_history"] = {date_str: pv_hist_65}
    res_drop = _check_clear_day_pv_drop(coord_om, now_dt, inverter_offline=False)
    assert res_drop is not None
    assert res_drop["title"] == "Large Solar Output Drop"
    assert "Open-Meteo" in res_drop["detail"]

    # Switch entity gating: solcast_api_write hidden on Open-Meteo, present on Solcast
    om_sw_keys = {d.key for d in active_switch_descriptions(coord_om)}
    assert "solcast_api_write" not in om_sw_keys

    coord_sc = _make_coordinator(
        fake_hass,
        {
            CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_SOLCAST,
            CONF_SOLCAST_TODAY: "sensor.solcast_pv_forecast_forecast_today",
        },
    )
    sc_sw_keys = {d.key for d in active_switch_descriptions(coord_sc)}
    assert "solcast_api_write" in sc_sw_keys


def test_beta49_config_flow_solar_gating_frontend_ui_hiding_and_readme_tagline() -> None:
    """Verify Config Flow swaps Solcast vs Open-Meteo/Forecast.Solar fields, frontend hides Solcast API Write & P10/P90 when unsupported, and README carries the chosen tagline."""
    import json as _json
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_FORECAST_SOLAR_SHIFT_BACK_1H,
        CONF_SOLAR_FORECAST_BACKEND,
        CONF_SOLAR_FORECAST_ENTITIES,
        CONF_SOLCAST_POLL_INTERVAL,
        CONF_SOLCAST_TODAY,
        SOLAR_BACKEND_FORECAST_SOLAR,
        SOLAR_BACKEND_OPEN_METEO,
        SOLAR_BACKEND_SOLCAST,
    )

    sc_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_SOLCAST}).schema}
    om_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_OPEN_METEO}).schema}
    fs_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_SOLAR_FORECAST_BACKEND: SOLAR_BACKEND_FORECAST_SOLAR}).schema}

    assert CONF_SOLCAST_TODAY in sc_keys and CONF_SOLCAST_POLL_INTERVAL in sc_keys
    assert CONF_SOLCAST_TODAY not in om_keys and CONF_SOLCAST_POLL_INTERVAL not in om_keys
    assert CONF_SOLAR_FORECAST_ENTITIES in om_keys
    assert CONF_FORECAST_SOLAR_SHIFT_BACK_1H in fs_keys

    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "_getSolarForecastMeta()" in ge_txt
    assert "const apiWriteToggleHtml = sfMeta.supportsDampWrite" in ge_txt
    assert "const estimateControlHtml = sfMeta.supportsBands" in ge_txt
    assert "const footerLeft = sfMeta.supportsManualPoll" in ge_txt
    assert "Tune Solar Damping" in ge_txt

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert "Your whole home energy system, planned as one — solar, battery, heat pump, EV, and dynamic tariffs, running locally in Home Assistant." in rm_txt

    manifest = _json.loads((root_dir / "custom_components" / "gridiq" / "manifest.json").read_text(encoding="utf-8"))
    assert "forecast_solar" in manifest["after_dependencies"]
    assert "open_meteo_solar_forecast" in manifest["after_dependencies"]


# =============================================================================
# BETA.50: PLAIN-ENGLISH DOCUMENTATION TERMINOLOGY PASS
# =============================================================================


def test_beta50_plain_english_docs_no_high_priority_jargon() -> None:
    """Ensure Tier 1 + Tier 2 developer jargon (sentinel, invariant, anti-chatter, etc.) is removed from docs, translations & sigenergy comments."""
    import re as _re
    import json as _json

    root_dir = Path(__file__).resolve().parents[1]
    banned_docs = (
        r"\bsentinel\b",
        r"\binvariants?\b",
        r"\bbrand-agnostic\b",
        r"\bmanufacturer-agnostic\b",
        r"\bhardware-agnostic\b",
        r"\banti-chatter\b",
        r"\banti-oscillation\b",
        r"\banti-churn\b",
        r"\bphysics-based\b",
        r"\bdeterministic\b",
        r"\bzero-slider\b",
        r"\bcoalesc(?:e|ed|es|ing)\b",
        r"\bdeduplicat(?:e|ed|es|ing|ion)\b",
        r"\bdebounc(?:e|ed|es|ing)\b",
        r"\bdiscretization\b",
        r"\bparameterized\b",
        r"\bbackward-walk\b",
        r"\bbilinear\b",
        r"\bmonotonicity\b",
        r"\bextrapolat(?:e|ed|es|ing|ion)\b",
        r"\btrapezoid(?:al|ally)?\b",
        r"\bone-shot\b",
        r"\bcrash-proof\b",
        r"\brestart-proof\b",
        r"\bhygiene\b",
        r"\bcadence\b",
        r"\btransient\b",
        r"\bcold-start\b",
        r"\btransmittance\b",
        r"\btiming-fair\b",
        r"\bseamless(?:ly)?\b",
        r"\bcausal\b",
    )
    for rel in (
        "README.md",
        "docs/QUICK_START.md",
        "docs/USER_GUIDE.md",
        "docs/HARDWARE_GUIDE.md",
    ):
        txt = (root_dir / rel).read_text(encoding="utf-8")
        for pat in banned_docs:
            hits = _re.findall(pat, txt, flags=_re.IGNORECASE)
            assert not hits, f"Leftover jargon {pat} in {rel}: {hits}"

    en_txt = (root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8")
    _json.loads(en_txt)
    for pat in (r"\bsentinel\b", r"\bzero-touch\b", r"\bcoalesc\w*\b", r"\bdeduplicat\w*\b", r"\bdebounc\w*\b", r"\btiming-fair\b", r"\btelemetry\b"):
        hits = _re.findall(pat, en_txt, flags=_re.IGNORECASE)
        assert not hits, f"Leftover jargon {pat} in translations/en.json: {hits}"

    # sigenergy.py comments & docstrings must drop "sentinel" / "invariants" (keeping Python const _SIGEN_UNSET_SENTINEL_KW intact)
    sig_txt = (root_dir / "custom_components" / "gridiq" / "adapters" / "inverters" / "sigenergy.py").read_text(encoding="utf-8")
    assert "_SIGEN_UNSET_SENTINEL_KW" in sig_txt
    assert "register sentinel" not in sig_txt.lower()
    assert "power-limit sentinel" not in sig_txt.lower()
    assert "limit sentinel" not in sig_txt.lower()
    assert "safety invariants" not in sig_txt.lower()


# =============================================================================
# BETA.51: PLAIN-ENGLISH DISPLAY LABELS (UI, ADAPTERS, ENTITIES & TRANSLATIONS)
# =============================================================================


def test_beta51_plain_english_ui_display_labels_and_preserved_keys() -> None:
    """Verify beta.51 display-label renames across adapters, entities, en.json & cards while preserving internal keys."""
    import json as _json
    from custom_components.gridiq.adapters.registry import (
        get_charger_select_options,
        get_heatpump_select_options,
        get_inverter_select_options,
        get_vehicle_select_options,
    )
    from custom_components.gridiq.button import BUTTONS
    from custom_components.gridiq.number import NUMBERS
    from custom_components.gridiq.sensor import SENSORS
    from custom_components.gridiq.switch import SWITCHES

    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"

    # 1. No adapter display_name retains "Zero-Touch", "Advisory", or "Battery Quarantine"
    for opts_fn in (
        get_inverter_select_options,
        get_charger_select_options,
        get_vehicle_select_options,
        get_heatpump_select_options,
    ):
        for opt in opts_fn():
            dn = str(opt["label"])
            assert "Zero-Touch" not in dn, f"Leftover 'Zero-Touch' in {opt['value']}: {dn}"
            assert "Advisory" not in dn, f"Leftover 'Advisory' in {opt['value']}: {dn}"
            assert "Battery Quarantine" not in dn, f"Leftover 'Battery Quarantine' in {opt['value']}: {dn}"

    # 2. Entity display names updated while internal keys / control_keys stay identical
    sw_map = {d.key: d for d in SWITCHES}
    assert sw_map["peak_arbitrage_topup"].name == "Daytime Peak Top-Up"
    assert sw_map["solcast_api_write"].name == "Push Shading Factors to Solcast"
    assert sw_map["hp_battery_quarantine"].name == "HP Battery Reserve"
    assert sw_map["hp_battery_quarantine"].control_key == "hp_quarantine"

    num_map = {d.key: d for d in NUMBERS}
    assert num_map["high_soc_dwell_penalty"].name == "Full-Charge Penalty"
    assert num_map["damping_history_days"].name == "Damping History (Days)"
    assert num_map["damping_delta_scale"].name == "Damping Step Speed"

    sen_map = {d.key: d for d in SENSORS}
    assert sen_map["ev_smart_slot_hours"].name == "EV Smart-Slot Hours Today"
    assert sen_map["home_htc"].name == "House Heat Loss Rate"
    assert sen_map["home_thermal_mass"].name == "House Thermal Mass"
    assert any(b.key == "tune_solcast" for b in BUTTONS)

    # 3. translations/en.json updated values & valid JSON (internal keys preserved)
    en = _json.loads((cc_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    assert en["options"]["step"]["inverter"]["data"]["invert_battery_power"] == "Flip Battery Power Sign (+ / -)"
    assert en["options"]["step"]["inverter"]["data"]["invert_grid_power"] == "Flip Grid Power Sign (+ / -)"
    assert en["options"]["step"]["inverter"]["data"]["phase_mode"] == "Single-Phase or 3-Phase Supply"
    assert en["options"]["step"]["inverter"]["data"]["pv_coupling"] == "Solar Panel Wiring (AC vs DC Coupled)"
    assert en["options"]["step"]["smart_loads"]["title"] == "Smart Loads (Auto-Off & Surplus Dump)"
    assert en["options"]["step"]["init"]["menu_options"]["smart_loads"] == "Smart Loads (Auto-Off & Surplus Dump)"
    assert "enable_heat_pump" in en["config"]["step"]["user"]["data"]

    # 4. Lovelace cards reflect renamed visible labels & thermal card strips updated suffix
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    ev_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    th_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")

    for banned_ui in (
        "Tier 1.5 Smart Loads",
        "TIER 1.5 SMART LOADS",
        "TIER 1.5 LOAD",
        "Loading 24h causal decision log…",
        "awaiting telemetry.",
        "sky transmittance",
        "High-SoC Dwell Penalty",
        "Peak Arbitrage Top-Up",
        "HP Battery Quarantine",
        "Solcast API Write",
        "Damping Delta Scale",
        "Cooling Tau",
    ):
        assert banned_ui not in ge_txt, f"Leftover UI string {banned_ui!r} in gridiq-energy-card.js"
    assert "Solcast Sync ON" in ge_txt
    assert "Refreshing Vehicle Telemetry…" not in ev_txt
    assert "Refreshing Vehicle Data…" in ev_txt
    assert " (No Control — Forecast & Battery Quarantine)" not in th_txt
    assert " (No Control — Forecast & Battery Reserve)" in th_txt
    assert "CONTROL & RESERVE" in th_txt
    assert "HP Battery Reserve" in th_txt

    # 5. Zero leftover "Zero-Touch" in USER_GUIDE.md
    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "zero-touch" not in ug_txt.lower()


def test_beta51_min_soc_below_10_down_to_1_pct_end_to_end(fake_hass: Any) -> None:
    """Verify End-of-Day Min SoC can be set down to 1% across number entity, What-If Sandbox, dispatcher, Victron 5% snapping, and frontend sliders while respecting unedited pre-existing reserve and inverter firmware limits."""
    from custom_components.gridiq.adapters.inverters.victron_gx import snap_victron_min_soc
    from custom_components.gridiq.engines.dispatcher import _resolve_effective_hw_min_soc
    from custom_components.gridiq.engines.what_if import SAFE_STRATEGY_META
    from custom_components.gridiq.number import NUMBERS
    from custom_components.gridiq.select import ESS_MIN_SOC_OPTIONS

    # 1. HA Number entity & Select options allow down to 1% (0%/5% in 5%-step dropdown)
    num_map = {d.key: d for d in NUMBERS}
    assert num_map["end_of_day_min_soc"].native_min_value == 1.0
    assert num_map["end_of_day_min_soc"].native_max_value == 50.0
    assert "0%" in ESS_MIN_SOC_OPTIONS and "5%" in ESS_MIN_SOC_OPTIONS
    assert SAFE_STRATEGY_META["min_target_soc"]["min"] == 1.0

    # 2. Victron 5% register snapper now allows 0% and 5% instead of clamping at 10%
    assert snap_victron_min_soc(1.0) == 0
    assert snap_victron_min_soc(5.0) == 5
    assert snap_victron_min_soc(10.0) == 10

    # 3. Dispatcher respects pre-existing 20% inverter reserve until user explicitly lowers slider,
    #    then honors explicit 1% or 5% setting cleanly!
    coord = _make_coordinator(fake_hass, {})
    base = coord.storage.get_inverter_baseline()
    base["original_min_soc_pct"] = 20.0
    base["user_min_soc_explicit"] = False
    assert _resolve_effective_hw_min_soc(coord, 5.0) == (20.0, 20.0)

    base["user_min_soc_explicit"] = True
    assert _resolve_effective_hw_min_soc(coord, 5.0) == (5.0, 5.0)
    assert _resolve_effective_hw_min_soc(coord, 1.0) == (1.0, 1.0)

    # Also works if no baseline is read yet and user explicitly set 1%
    base["original_min_soc_pct"] = None
    assert _resolve_effective_hw_min_soc(coord, 1.0) == (1.0, 1.0)
    base["user_min_soc_explicit"] = False
    assert _resolve_effective_hw_min_soc(coord, 1.0) == (10.0, 10.0)

    # 4. Frontend sliders (Controls & What-If Sandbox) both allow min="1"
    root_dir = Path(__file__).resolve().parents[1]
    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert 'min="1" max="50" step="1" value="${minSoc}" data-slider="min_target_soc"' in ge_txt
    assert 'min="1" max="50" step="1" value="${ov.min_target_soc}" data-wi-field="min_target_soc"' in ge_txt


# =============================================================================
# BETA.52: OFF-GRID SOLAR + GENERATOR MODE (PHASE A) & 3D SCENES
# =============================================================================


def test_beta52_offgrid_favourable_hours_rate_spec_and_auto_bulk_cutoff(
    fake_hass: Any,
) -> None:
    """Verify weekday/weekend favourable hours, synthetic zero-export rate schedule, automated taper + solar bulk cutoff, and small-pack short-cycle advisory."""
    from custom_components.gridiq.const import (
        CONF_GEN_BULK_CUTOFF_MODE,
        CONF_GEN_BULK_MAX_SOC,
        CONF_GEN_FAV_WEEKDAY_END,
        CONF_GEN_FAV_WEEKDAY_START,
        CONF_GEN_FAV_WEEKEND_END,
        CONF_GEN_FAV_WEEKEND_START,
        CONF_GEN_FUEL_COST_PER_KWH,
        CONF_GEN_MIN_RUNTIME_MIN,
        CONF_GEN_RATED_KW,
        CONF_MARKET_REGION,
        CONF_SOLCAST_TODAY,
        CONF_SOLCAST_TOMORROW,
        GEN_BULK_MODE_AUTO,
        MARKET_REGION_OFFGRID,
    )
    from custom_components.gridiq.engines.offgrid_generator import (
        build_offgrid_rate_spec,
        compute_auto_bulk_cutoff_soc,
        compute_short_cycle_advisory,
        is_favourable_time,
    )

    cfg = {
        CONF_MARKET_REGION: MARKET_REGION_OFFGRID,
        CONF_GEN_FAV_WEEKDAY_START: "08:00",
        CONF_GEN_FAV_WEEKDAY_END: "20:00",
        CONF_GEN_FAV_WEEKEND_START: "10:00",
        CONF_GEN_FAV_WEEKEND_END: "19:00",
        CONF_GEN_RATED_KW: 5.0,
        CONF_GEN_FUEL_COST_PER_KWH: 0.40,
        CONF_GEN_BULK_CUTOFF_MODE: GEN_BULK_MODE_AUTO,
        CONF_GEN_BULK_MAX_SOC: 90.0,
        CONF_GEN_MIN_RUNTIME_MIN: 45,
        CONF_SOLCAST_TODAY: "sensor.solcast_today",
        CONF_SOLCAST_TOMORROW: "sensor.solcast_tomorrow",
    }
    assert is_favourable_time(datetime.datetime(2026, 12, 24, 8, 30), cfg) is True
    assert is_favourable_time(datetime.datetime(2026, 12, 24, 22, 30), cfg) is False
    assert is_favourable_time(datetime.datetime(2026, 12, 26, 9, 0), cfg) is False
    assert is_favourable_time(datetime.datetime(2026, 12, 26, 11, 0), cfg) is True

    fake_hass.states.set("sensor.solcast_today", "5.0", {"detailedHourly": [{"pv_estimate": 0.5}] * 24})
    fake_hass.states.set("sensor.solcast_tomorrow", "25.0", {"detailedHourly": [{"pv_estimate": 2.5 if 9 <= h < 19 else 0.0} for h in range(24)]})
    coord = _make_coordinator(fake_hass, cfg)
    assert coord.is_offgrid_mode is True
    assert coord.flexibility_enabled is False
    assert coord.is_octopus_tariff is False
    assert coord.controls["solar_forecast_estimate"] == "Auto (Risk-Blended)"

    rates = build_offgrid_rate_spec(coord, datetime.datetime(2026, 12, 24, 0, 0), num_slots=96, slot_minutes=30)
    assert all(e == 0.0 for e in rates.export_p)
    assert rates.import_p[20] == pytest.approx(40.0, abs=0.1)
    assert rates.import_p[4] >= 500.0

    bulk = compute_auto_bulk_cutoff_soc(coord)
    assert bulk["mode"] == "auto"
    assert bulk["bulk_cutoff_soc"] < 85.0

    coord_van = _make_coordinator(fake_hass, {**cfg, CONF_GEN_RATED_KW: 3.0, CONF_GEN_MIN_RUNTIME_MIN: 45})
    coord_van.controls["battery_capacity"] = 2.5
    coord_van.controls["min_target_soc"] = 20.0
    coord_van.controls["max_charge_rate"] = 3.0
    adv = compute_short_cycle_advisory(coord_van, bulk_cutoff_soc=85.0)
    assert adv["short_cycle_risk"] is True
    assert adv["est_bulk_fill_min"] < 45.0
    assert adv["effective_min_runtime_min"] < 45
    assert "minimum run time" in adv["warning"].lower()


@pytest.mark.asyncio
async def test_beta52_offgrid_dispatch_controls_generator_bypasses_ess_and_protects_manual_runs(
    fake_hass: Any,
) -> None:
    """Verify Off-Grid dispatch controls GX Manual Start switch & Modbus Reg 3500 (slave 100) without touching ESS Reg 2700/2901, respects manual starts, and enforces 3-min start-fault watchdog."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_GEN_CONTROL_METHOD,
        CONF_GEN_FAV_WEEKDAY_END,
        CONF_GEN_FAV_WEEKDAY_START,
        CONF_GEN_POWER_ENTITY,
        CONF_GEN_RATED_KW,
        CONF_GEN_START_SWITCH,
        CONF_GX_SLAVE_ID,
        CONF_MARKET_REGION,
        GEN_CTRL_VICTRON_GX,
        GEN_CTRL_VICTRON_MODBUS,
        MARKET_REGION_OFFGRID,
        REG_GRID_SETPOINT,
        REG_MIN_SOC,
        REG_VICTRON_GEN_MANUAL_START,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch
    from custom_components.gridiq.engines.health_alerts import _check_generator_start_fault
    from custom_components.gridiq.engines.offgrid_generator import (
        async_execute_offgrid_dispatch,
        get_offgrid_gen_state,
    )

    fake_hass.states.set("sensor.batt_soc", "18")
    fake_hass.states.set("sensor.gen_power", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.victron_generator_manual_start", "off")
    fake_hass.services.set_available("switch", "turn_on", True)
    fake_hass.services.set_available("switch", "turn_off", True)
    fake_hass.services.set_available("modbus", "write_register", True)

    calls: list[tuple[str, str, dict[str, Any]]] = []
    async def _rec(domain: str, service: str, data: dict[str, Any], blocking: bool = False, **kw: Any) -> None:
        calls.append((domain, service, dict(data)))
        if domain == "switch" and data.get("entity_id") == "switch.victron_generator_manual_start":
            fake_hass.states.set("switch.victron_generator_manual_start", "on" if service == "turn_on" else "off")
    fake_hass.services.async_call = _rec

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_MARKET_REGION: MARKET_REGION_OFFGRID,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GEN_CONTROL_METHOD: GEN_CTRL_VICTRON_GX,
            CONF_GEN_START_SWITCH: "switch.victron_generator_manual_start",
            CONF_GEN_POWER_ENTITY: "sensor.gen_power",
            CONF_GEN_RATED_KW: 5.0,
            CONF_GEN_FAV_WEEKDAY_START: "08:00",
            CONF_GEN_FAV_WEEKDAY_END: "20:00",
        },
    )
    coord.controls["shadow_mode"] = False
    coord.storage.data["shadow_mode_completed_days"] = 10
    coord.controls["min_target_soc"] = 20.0

    t0 = datetime.datetime(2026, 12, 24, 12, 0, 0)
    res_start = await async_execute_offgrid_dispatch(coord, now=t0)
    assert res_start["status"] == "Starting"
    assert res_start["gridiq_started"] is True
    assert any(c[0] == "switch" and c[1] == "turn_on" and c[2]["entity_id"] == "switch.victron_generator_manual_start" for c in calls)
    assert not any(c[0] == "modbus" and c[2].get("address") in (REG_GRID_SETPOINT, REG_MIN_SOC) for c in calls)

    calls.clear()
    t_fault = t0 + datetime.timedelta(minutes=4)
    res_fault = await async_execute_offgrid_dispatch(coord, now=t_fault)
    assert res_fault["status"] == "Start Fault"
    assert res_fault["fault_active"] is True
    assert any(c[0] == "switch" and c[1] == "turn_off" for c in calls)
    ha_fault = _check_generator_start_fault(coord, t_fault)
    assert ha_fault is not None and ha_fault["critical"] is True and "Failed to Start" in ha_fault["title"]

    calls.clear()
    st = get_offgrid_gen_state(coord)
    st["gridiq_started"] = False
    st["fault_active"] = False
    st["fault_lockout_until_iso"] = None
    fake_hass.states.set("sensor.batt_soc", "95")
    fake_hass.states.set("sensor.gen_power", "3500", {"unit_of_measurement": "W"})
    res_ext = await async_execute_offgrid_dispatch(coord, now=t_fault + datetime.timedelta(minutes=5))
    assert "Manual / External" in res_ext["status"]
    assert len(calls) == 0

    calls.clear()
    fake_hass.states.set("sensor.batt_soc", "15")
    fake_hass.states.set("sensor.gen_power", "0", {"unit_of_measurement": "W"})
    coord_mb = _make_coordinator(
        fake_hass,
        {
            CONF_MARKET_REGION: MARKET_REGION_OFFGRID,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GEN_CONTROL_METHOD: GEN_CTRL_VICTRON_MODBUS,
            CONF_GX_SLAVE_ID: 100,
            CONF_GEN_POWER_ENTITY: "sensor.gen_power",
            CONF_GEN_RATED_KW: 5.0,
            CONF_GEN_FAV_WEEKDAY_START: "00:00",
            CONF_GEN_FAV_WEEKDAY_END: "23:59",
        },
    )
    coord_mb.controls["shadow_mode"] = False
    coord_mb.storage.data["shadow_mode_completed_days"] = 10
    coord_mb.controls["min_target_soc"] = 20.0
    await async_execute_dispatch(coord_mb)
    mb_writes = [c for c in calls if c[0] == "modbus" and c[1] == "write_register"]
    assert any(c[2]["address"] == REG_VICTRON_GEN_MANUAL_START and c[2]["value"] == 1 and c[2]["slave"] == 100 for c in mb_writes)
    assert not any(c[2]["address"] in (REG_GRID_SETPOINT, REG_MIN_SOC) for c in mb_writes)


def test_beta52_offgrid_phaseassist_generator_limit_and_config_flow_assets_ui(
    fake_hass: Any,
) -> None:
    """Verify PhaseAssist caps load against generator_limit_kw, Off-Grid Config Flow hides utility fields & exposes Boat/Campervan scenes, WebP assets exist, and frontend renders all 3 scenes."""
    from custom_components.gridiq.adapters.base import InverterCapabilities, InverterTelemetry
    from custom_components.gridiq.config_flow import _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_GEN_FAV_WEEKDAY_START,
        CONF_GEN_FAV_WEEKEND_START,
        CONF_GEN_RATED_KW,
        CONF_IMPORT_RATE_SENSOR,
        CONF_MARKET_REGION,
        CONF_OFFGRID_VISUAL_SCENE,
        CONF_TARIFF_POSTCODE,
        MARKET_REGION_OFFGRID,
        OFFGRID_SCENE_BOAT,
    )
    from custom_components.gridiq.engines.phase_assist import evaluate_phase_assist
    from custom_components.gridiq.sensor import active_sensor_descriptions

    coord_og = _make_coordinator(
        fake_hass,
        {
            CONF_MARKET_REGION: MARKET_REGION_OFFGRID,
            CONF_OFFGRID_VISUAL_SCENE: OFFGRID_SCENE_BOAT,
            CONF_GEN_RATED_KW: 5.0,
        },
    )
    assert coord_og.offgrid_visual_scene == OFFGRID_SCENE_BOAT
    assert any(d.key == "generator_status" for d in active_sensor_descriptions(coord_og))

    tel = InverterTelemetry(grid_power_kw=5.2, home_power_kw=5.2, battery_power_kw=0.0, pv_power_kw=0.0, battery_soc_pct=60.0)
    pa = evaluate_phase_assist(
        coord_og,
        tel,
        caps=InverterCapabilities(supports_direct_charge_kw=True),
        current_soc_pct=60.0,
        generator_limit_kw=5.0,
    )
    assert pa.enabled is True
    assert pa.over_fuse_soft_limit is True
    assert pa.capacity_limit_kw == pytest.approx(4.5, abs=0.05)

    og_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_MARKET_REGION: MARKET_REGION_OFFGRID}).schema}
    assert CONF_OFFGRID_VISUAL_SCENE in og_keys
    assert CONF_GEN_RATED_KW in og_keys
    assert CONF_GEN_FAV_WEEKDAY_START in og_keys
    assert CONF_GEN_FAV_WEEKEND_START in og_keys
    assert CONF_TARIFF_POSTCODE not in og_keys
    assert CONF_IMPORT_RATE_SENSOR not in og_keys

    root_dir = Path(__file__).resolve().parents[1]
    assets_dir = root_dir / "custom_components" / "gridiq" / "frontend" / "assets"
    for asset_fn in ("home-gen.webp", "boat-base.webp", "boat-hp.webp", "campervan-base.webp", "campervan-hp.webp"):
        fp = assets_dir / asset_fn
        assert fp.exists() and fp.stat().st_size > 2000, f"Missing or empty WebP asset: {asset_fn}"

    ge_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "home-gen.webp" in ge_txt
    assert "boat-base.webp" in ge_txt
    assert "campervan-base.webp" in ge_txt
    assert "boat-hp.webp" in ge_txt
    assert "campervan-hp.webp" in ge_txt
    assert "batt-poly-boat" in ge_txt and "batt-poly-van" in ge_txt
    assert "_getOffGridMeta()" in ge_txt
    assert "Generator Short-Cycle Advisory" in ge_txt
    assert "Off-Grid Generator Control &amp; Guardrails" in ge_txt
    assert "this._getOffGridMeta().enabled ? '' : this._renderRatesTab(true)" in ge_txt


# =============================================================================
# BETA.53: OCTOPUS NOTIFICATIONS FIX, VISUAL QUICK OVERRIDES, THERMAL 2.0 + 3D CARD & OFF-GRID PHASE B
# =============================================================================


@pytest.mark.asyncio
async def test_beta53_octopus_free_energy_joined_only_reminders_and_single_optin_digest(
    fake_hass: Any,
) -> None:
    """Unjoined Octopus Happy Hour slots emit ONE grouped opt-in digest and NEVER 30-min reminders; joined slots get T-30m reminders."""
    from custom_components.gridiq.const import (
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_FLEX_NOTIFY_TARGETS,
    )
    from custom_components.gridiq.engines.flexibility import (
        FlexibilityEvent,
        async_dispatch_flexibility_notifications,
    )

    fake_hass.services.set_available("notify", "mobile_app_chris_iphone", True)
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: ["notify.mobile_app_chris_iphone"],
        },
    )

    base_day = datetime.datetime(2026, 12, 26, 10, 0, 0)
    unjoined_slots = [
        FlexibilityEvent(
            event_id=f"oct_hh_{hr}",
            provider="octopus",
            direction="power_up",
            label="Octopus Happy Hour",
            start=datetime.datetime(2026, 12, 26, hr, 0, 0),
            end=datetime.datetime(2026, 12, 26, hr + 1, 0, 0),
            joined=False,
            can_join=True,
            session_subtype="happy_hour",
        )
        for hr in (12, 13, 14)
    ]

    sent_disc = await async_dispatch_flexibility_notifications(
        coord, now=base_day, events=unjoined_slots
    )
    assert sent_disc == 1
    calls = [c for c in fake_hass.services.calls if c[0] == "notify"]
    assert len(calls) == 1
    assert "3 slots open to book" in calls[0][2]["title"]
    assert calls[0][2]["data"]["tag"] == "gridiq-flex-optin-digest"

    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 26, 10, 15, 0), events=unjoined_slots
    ) == 0

    assert await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 26, 11, 40, 0), events=unjoined_slots
    ) == 0

    unjoined_slots[1].joined = True
    sent_rem = await async_dispatch_flexibility_notifications(
        coord, now=datetime.datetime(2026, 12, 26, 12, 40, 0), events=unjoined_slots
    )
    assert sent_rem == 1
    calls = [c for c in fake_hass.services.calls if c[0] == "notify"]
    assert len(calls) == 2
    assert "starts in 20 min" in calls[1][2]["title"]


@pytest.mark.asyncio
async def test_beta53_passive_thermal_learner_oem_mode_5c_gate_energy_balance_and_disturbances(
    fake_hass: Any,
) -> None:
    """Verify passive learner works in OEM/Monitor-Only mode with 5°C ΔT gate, COP energy-balance check, and open-window/DHW/wood-burner guards."""
    from custom_components.gridiq.adapters.base import HeatPumpOperatingMode, HeatPumpTelemetry
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.thermal_learner import (
        async_reset_thermal_learner,
        update_passive_thermal_learner,
        validate_energy_balance,
    )

    coord = _make_coordinator(fake_hass, {})
    profile = get_heatpump_profile("Vaillant aroTHERM plus 7kW")

    ok_hi, reason_hi, _, _ = validate_energy_balance(
        elec_kw=0.5, thermal_kw=6.0, flow_temp_c=35.0, return_temp_c=30.0,
        operating_mode=HeatPumpOperatingMode.HEATING, profile=profile, outdoor_temp_c=5.0,
    )
    assert not ok_hi and "implausible_cop" in reason_hi

    ok_def, reason_def, _, _ = validate_energy_balance(
        elec_kw=1.2, thermal_kw=None, flow_temp_c=24.0, return_temp_c=29.0,
        operating_mode=HeatPumpOperatingMode.HEATING, profile=profile, outdoor_temp_c=2.0,
    )
    assert not ok_def and "defrost" in reason_def

    t0 = datetime.datetime(2026, 12, 26, 22, 0, 0)
    tel_mild = HeatPumpTelemetry(
        elec_power_kw=1.0, thermal_output_kw=3.6, flow_temp_c=34.0,
        indoor_temp_c=20.5, outdoor_temp_c=17.0, operating_mode=HeatPumpOperatingMode.HEATING,
    )
    p1 = update_passive_thermal_learner(coord, tel_mild, profile, now=t0)
    assert p1["samples"]["htc"] == 0
    assert "5.0" in p1["status"]

    t1 = datetime.datetime(2026, 12, 26, 22, 30, 0)
    tel_cold = HeatPumpTelemetry(
        elec_power_kw=1.1, thermal_output_kw=3.85, flow_temp_c=35.0,
        indoor_temp_c=20.5, outdoor_temp_c=5.5, operating_mode=HeatPumpOperatingMode.HEATING,
    )
    p2 = update_passive_thermal_learner(coord, tel_cold, profile, now=t1)
    assert p2["samples"]["htc"] >= 1
    assert p2["samples"]["k_emit"] >= 1
    assert p2["spf"]["today"]["spf"] is not None

    t2 = datetime.datetime(2026, 12, 26, 23, 0, 0)
    tel_win = HeatPumpTelemetry(
        elec_power_kw=1.1, thermal_output_kw=3.85, flow_temp_c=35.0,
        indoor_temp_c=19.3, outdoor_temp_c=5.5, operating_mode=HeatPumpOperatingMode.HEATING,
    )
    p3 = update_passive_thermal_learner(coord, tel_win, profile, now=t2)
    assert "Open Window" in p3["status"]

    p_rst = await async_reset_thermal_learner(coord)
    assert p_rst["total_samples"] == 0
    assert p_rst["spf"]["seasonal"]["spf"] is None


@pytest.mark.asyncio
async def test_beta53_thermal_48h_horizon_spf_tracking_preheat_coast_and_insulation_rating(
    fake_hass: Any,
) -> None:
    """Verify 48h thermal forecast horizon, A-G insulation rating, and Tariff Pre-Heat & Peak Coast targeting."""
    from custom_components.gridiq.const import CONF_HOME_FLOOR_AREA_M2, CONF_WEATHER_ENTITY
    from custom_components.gridiq.engines.thermal_engine import (
        async_predict_hp,
        evaluate_tariff_preheat_coast,
    )
    from custom_components.gridiq.engines.thermal_learner import compute_insulation_rating

    r_b = compute_insulation_rating(120.0, 110.0)
    assert r_b is not None and r_b["grade"] == "B"
    r_f = compute_insulation_rating(350.0, 100.0)
    assert r_f is not None and r_f["grade"] == "F"

    fake_hass.states.set("weather.home", "cloudy", {"temperature": 6.0})
    now = datetime.datetime(2026, 12, 26, 14, 0, 0)
    fc_list = [
        {"datetime": (now + datetime.timedelta(hours=h)).isoformat(), "temperature": 6.0 - (h % 6) * 0.5, "condition": "cloudy"}
        for h in range(48)
    ]

    async def _fake_call(domain: str, service: str, data: dict[str, Any] | None = None, **kw: Any) -> Any:
        if domain == "weather" and service == "get_forecasts":
            return {"weather.home": {"forecast": fc_list}}
        return None

    fake_hass.services.async_call = _fake_call
    coord = _make_coordinator(
        fake_hass,
        {CONF_WEATHER_ENTITY: "weather.home", CONF_HOME_FLOOR_AREA_M2: 140.0},
    )
    await async_predict_hp(coord)
    hp_attrs = coord.data.get("predicted_hp_attrs") or {}
    assert hp_attrs.get("horizon_hours") == 48
    assert len(hp_attrs.get("hourly_data") or []) >= 48
    assert hp_attrs.get("thermal_learner", {}).get("insulation_rating") is not None

    coord.storage.data["home_tau"] = 60.0
    coord.data["simulator_attrs"] = {
        "schedule_48h": [
            {"time": "2026-12-26T15:00:00", "import_p": 18.0},
            {"time": "2026-12-26T15:30:00", "import_p": 18.0},
            {"time": "2026-12-26T16:00:00", "import_p": 36.0},
            {"time": "2026-12-26T16:30:00", "import_p": 36.0},
            {"time": "2026-12-26T17:00:00", "import_p": 36.0},
            {"time": "2026-12-26T18:00:00", "import_p": 18.0},
            {"time": "2026-12-26T19:00:00", "import_p": 18.0},
            {"time": "2026-12-26T20:00:00", "import_p": 18.0},
        ]
    }
    t_pre, mode_pre, note_pre = evaluate_tariff_preheat_coast(
        coord, now=datetime.datetime(2026, 12, 26, 15, 0, 0), is_offpeak=False, t_offpeak=21.5, t_day=21.0, t_in=21.0
    )
    assert mode_pre == "Pre-Heat" and t_pre > 21.0 and "Pre-heating" in note_pre

    t_cst, mode_cst, note_cst = evaluate_tariff_preheat_coast(
        coord, now=datetime.datetime(2026, 12, 26, 16, 0, 0), is_offpeak=False, t_offpeak=21.5, t_day=21.0, t_in=21.4
    )
    assert mode_cst == "Peak Coast" and t_cst < 21.0 and "Coasting" in note_cst


@pytest.mark.asyncio
async def test_beta53_offgrid_phase_b_fuel_ledger_service_reminder_exercise_and_coheating(
    fake_hass: Any,
) -> None:
    """Verify Off-Grid Phase B load-scaled fuel ledger, service overdue alert + reset, summer exercise run, and co-heating."""
    from custom_components.gridiq.const import (
        CONF_BATTERY_SOC,
        CONF_DHW_CYLINDER_TEMP,
        CONF_DIVERTER_BOOST_ENTITY,
        CONF_GEN_COHEAT_ENABLED,
        CONF_GEN_CONTROL_METHOD,
        CONF_GEN_EXERCISE_DURATION_MIN,
        CONF_GEN_EXERCISE_INTERVAL_DAYS,
        CONF_GEN_FUEL_L_PER_HR,
        CONF_GEN_FUEL_PRICE_PER_L,
        CONF_GEN_POWER_ENTITY,
        CONF_GEN_RATED_KW,
        CONF_GEN_SERVICE_INTERVAL_HRS,
        CONF_GEN_START_SWITCH,
        CONF_MARKET_REGION,
        GEN_CTRL_GENERIC_SWITCH,
        MARKET_REGION_OFFGRID,
    )
    from custom_components.gridiq.engines.health_alerts import _check_generator_service_due
    from custom_components.gridiq.engines.offgrid_generator import (
        async_execute_offgrid_dispatch,
        async_log_generator_service,
    )

    fake_hass.services.set_available("switch", "turn_on", True)
    fake_hass.services.set_available("switch", "turn_off", True)
    fake_hass.states.set("sensor.batt_soc", "78")
    fake_hass.states.set("switch.gen_relay", "off")
    fake_hass.states.set("sensor.gen_power", "0")
    fake_hass.states.set("switch.immersion_boost", "off")
    fake_hass.states.set("sensor.dhw_temp", "38")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_MARKET_REGION: MARKET_REGION_OFFGRID,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GEN_CONTROL_METHOD: GEN_CTRL_GENERIC_SWITCH,
            CONF_GEN_START_SWITCH: "switch.gen_relay",
            CONF_GEN_POWER_ENTITY: "sensor.gen_power",
            CONF_GEN_RATED_KW: 5.0,
            CONF_GEN_FUEL_L_PER_HR: 2.0,
            CONF_GEN_FUEL_PRICE_PER_L: 1.50,
            CONF_GEN_SERVICE_INTERVAL_HRS: 100.0,
            CONF_GEN_EXERCISE_INTERVAL_DAYS: 14,
            CONF_GEN_EXERCISE_DURATION_MIN: 20,
            CONF_GEN_COHEAT_ENABLED: True,
            CONF_DIVERTER_BOOST_ENTITY: "switch.immersion_boost",
            CONF_DHW_CYLINDER_TEMP: "sensor.dhw_temp",
        },
    )
    coord.controls["shadow_mode"] = False
    coord.storage.data["offgrid_gen_state"]["last_run_iso"] = "2026-12-01T12:00:00"
    coord.storage.data["offgrid_gen_state"]["hours_since_service"] = 102.0

    now1 = datetime.datetime(2026, 12, 26, 12, 0, 0)
    svc_fault = _check_generator_service_due(coord, now1)
    assert svc_fault is not None and "Service" in svc_fault["title"]

    res1 = await async_execute_offgrid_dispatch(coord, now=now1)
    assert res1["exercise_due"] is True
    assert res1["exercise_active"] is True
    assert any(c[1] == "turn_on" and c[2].get("entity_id") == "switch.gen_relay" for c in fake_hass.services.calls)

    fake_hass.states.set("switch.gen_relay", "on")
    fake_hass.states.set("sensor.gen_power", "2500")
    now2 = datetime.datetime(2026, 12, 26, 12, 10, 0)
    res2 = await async_execute_offgrid_dispatch(coord, now=now2)
    assert res2["today_runtime_min"] >= 9.9
    assert res2["today_fuel_l"] > 0.0
    assert res2["coheat_active"] is True
    assert any(c[1] == "turn_on" and c[2].get("entity_id") == "switch.immersion_boost" for c in fake_hass.services.calls)

    svc_res = await async_log_generator_service(coord)
    assert svc_res["ok"] is True and svc_res["hours_since_service"] == 0.0
    assert _check_generator_service_due(coord, now2) is None


def test_beta53_thermal_3d_card_assets_visual_quick_overrides_and_ws_registration() -> None:
    """Verify bundled 3D Thermal WebP layers, Visual Quick Plan Overrides, Phase B UI & WS commands."""
    root_dir = Path(__file__).resolve().parents[1]
    cc_dir = root_dir / "custom_components" / "gridiq"

    for asset_fn in ("thermal-base.webp", "thermal-dhw.webp", "thermal-immersion.webp"):
        fp = cc_dir / "frontend" / "assets" / asset_fn
        assert fp.exists() and fp.stat().st_size > 2000, f"Missing thermal asset {asset_fn}"

    th_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    for tok in (
        "thermal-base.webp",
        "thermal-dhw.webp",
        "thermal-immersion.webp",
        "_renderVisualOverviewTab",
        "data-th-view-set",
        "data-th-layout-cycle",
        "gridiq/reset_thermal_learner",
        "gridiq/bootstrap_thermal_learner",
        "gridiq/set_thermal_learning",
        "PASSIVE BACKGROUND THERMAL LEARNER",
    ):
        assert tok in th_txt, f"Missing {tok} in gridiq-thermal-card.js"

    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "${this._kioskMode ? '' : this._renderPlanOverrideDrawer()}" in ge_txt
    assert "gridiq/log_gen_service" in ge_txt
    assert "FUEL &amp; RUNTIME LEDGER" in ge_txt

    ini_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    for cmd in (
        "gridiq/reset_thermal_learner",
        "gridiq/bootstrap_thermal_learner",
        "gridiq/set_thermal_learning",
        "gridiq/log_gen_service",
    ):
        assert cmd in ini_txt, f"Missing WS command {cmd} in __init__.py"


# =============================================================================
# BETA.54: SKY-MAP-DRIVEN SOLAR DAMPING, HEAT-PUMP-ONLY SETUP, LIGHT/DARK THEME & THERMAL POLISH
# =============================================================================


@pytest.mark.asyncio
async def test_beta54_sky_map_per_cell_rolling_n_days_drives_damping_and_solcast_push(
    fake_hass: Any,
) -> None:
    """Verify each 3D sky cell stores rolling N visited days (damping_history slider) and drives hourly damping & Solcast push."""
    from custom_components.gridiq.engines.solar_damping import (
        _record_sky_grid_observation,
        get_solar_damping_payload,
        resolve_sky_damping_factors_for_date,
    )

    fake_hass.services.set_available("solcast_solar", "set_dampening", True)
    coord = _make_coordinator(fake_hass, {})
    coord.controls["damping_history"] = 5
    coord.controls["damping_delta_scale"] = 1.0
    coord.controls["damping_write_enable"] = True

    for day_idx in range(1, 9):
        dt_obs = datetime.datetime(2026, 6, day_idx, 12, 30)
        ratio = 0.30 if day_idx <= 3 else 0.80
        _record_sky_grid_observation(coord, dt_obs, actual_hour_kwh=2.0 * ratio, forecast_hour_kwh=2.0, use_live_sun=False)

    sky_grid = coord.storage.data["solar_sky_grid"]
    assert len(sky_grid) >= 1
    cell = next(iter(sky_grid.values()))
    assert len(cell["days"]) == 5
    assert cell["samples"] == 5
    assert abs(cell["trans"] - 0.80) < 0.02

    sky_factors = resolve_sky_damping_factors_for_date(coord, datetime.date(2026, 6, 9))
    assert sky_factors[12] is not None and abs(sky_factors[12] - 0.80) < 0.02

    payload = get_solar_damping_payload(coord, now=datetime.datetime(2026, 6, 9, 12, 30))
    assert payload["damping_source"] == "sky_map"
    assert payload["cell_history_days"] == 5


@pytest.mark.asyncio
async def test_beta54_heat_pump_only_modular_setup_skips_inverter_and_dispatcher(
    fake_hass: Any,
) -> None:
    """Verify unticking Home Battery / Inverter skips inverter setup & dispatcher writes cleanly for Heat-Pump-Only setups."""
    from custom_components.gridiq.config_flow import GridIQConfigFlow
    from custom_components.gridiq.const import (
        CONF_ENABLE_EV,
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_INVERTER_BACKEND,
        CONF_PHASE_MODE,
        INVERTER_BACKEND_GENERIC,
        PHASE_SINGLE,
    )
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch

    flow = GridIQConfigFlow()
    flow.hass = fake_hass
    flow.async_show_form = lambda **kw: {"type": "form", **kw}

    res_err = await flow.async_step_user(
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: False,
            CONF_ENABLE_EV: False,
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_PHASE_MODE: PHASE_SINGLE,
        }
    )
    assert res_err["type"] == "form" and res_err["errors"]["base"] == "select_at_least_one_module"

    res_hp = await flow.async_step_user(
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: True,
            CONF_ENABLE_EV: False,
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_PHASE_MODE: PHASE_SINGLE,
        }
    )
    assert res_hp["step_id"] == "tariffs"

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_HEAT_PUMP: True,
        },
    )
    assert coord.inverter_battery_enabled is False
    await async_execute_dispatch(coord)
    assert coord.data.get("dispatcher_attrs", {}).get("mode") == "module_only"
    assert len(fake_hass.services.calls) == 0


def test_beta54_native_light_dark_theme_tokens_and_thermal_card_polish() -> None:
    """Verify native Light/Dark semantic tokens across all cards, clip-masked fan, separated pipes, stacked Boxed & Calibration accordions."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    gb_txt = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    gt_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ev_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")

    for tok in ("--giq-ink:", "--giq-surf-1:", "--giq-surf-2:", "--giq-surf-3:", "--giq-bdr-1:", "--giq-text-mid:"):
        assert tok in gb_txt, f"Missing {tok} in gridiq-base.js"
    for name, txt in (("energy", ge_txt), ("thermal", gt_txt), ("ev", ev_txt)):
        assert "var(--giq-" in txt, f"Missing theme tokens in {name} card"

    assert 'id="tvisFanClip"' in gt_txt
    assert "translate(318.0, 473.1)" in gt_txt
    assert "_renderThermalViewSubbar" in gt_txt
    assert "tvis-mode-stacked" in gt_txt and "tvis-stacked-boxes" in gt_txt
    assert "data-cal-acc=" in gt_txt
    assert "Sensor Coverage &amp; Baseline Physics" in gt_txt
    assert "Solar Gain Calibration &amp; History" in gt_txt
    assert "Active Commissioning Tests &amp; Decay History" in gt_txt


def test_beta54_plain_english_ui_sweep_preserves_guardrails_and_tau() -> None:
    """Verify AI buzzwords are replaced with plain English while Guardrails and Tau remain intact."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    gt_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")

    for removed in ("GRIDIQ AI BRAIN", "GridIQ AI Brain", "Hindsight Oracle", "Oracle Score", "What-If Sandbox", "MPC AI Flow Control Disabled"):
        assert removed not in ge_txt and removed not in gt_txt, f"Leftover buzzword {removed!r}"

    assert "GridIQ Planner" in ge_txt
    assert "Best Possible Score" in ge_txt
    assert "What-If Simulator" in ge_txt
    assert "Guardrails" in ge_txt
    assert "Tau" in gt_txt


# =============================================================================
# BETA.55: ALIGNED HEAT PUMP SVG/WEBP LAYERS, LIGHT/DARK POLISH & VAILLANT eBUS READ-ONLY AUTO-DETECTION
# =============================================================================


def test_beta55_thermal_svg_alignment_underpass_and_light_dark_tokens() -> None:
    """Verify updated WebP layers, aligned SVG fan/UFH/underpass break, and extended light/dark tokens."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    gb_txt = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    gt_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    ev_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")

    for tok in (
        "--giq-input-bg:", "--giq-popover-bg:", "--giq-green-txt:", "--giq-red-txt:",
        "--giq-cyan-txt:", "--giq-teal-txt:", "--giq-orange-txt:", "--giq-purple-txt:", "--giq-slate-txt:",
    ):
        assert tok in gb_txt, f"Missing {tok} in gridiq-base.js"
    assert "background: #1e2128;" not in gb_txt
    assert "background: #1C1F26;" not in ge_txt
    assert "background:rgba(0,0,0,0.16)" not in ev_txt

    for marker in (
        "translate(318.0, 473.1) skewY(25.2) scale(0.794, 1)",
        'id="tvisPitClip"',
        "598.0 531.5",
        "M 598.0 544.5 L 598.0 564.0",
        "translate(750, 586)",
        "843.0 476.0",
    ):
        assert marker in gt_txt, f"Missing SVG marker {marker!r} in gridiq-thermal-card.js"


def test_beta55_vaillant_ebusd_readonly_discovery_physics_and_shadow_mode(fake_hass: Any) -> None:
    """Verify read-only Vaillant eBUSd auto-detection, priority ranking, W->kW norm & Zero-ML fallback."""
    from types import SimpleNamespace
    from homeassistant.helpers import entity_registry as _er
    from custom_components.gridiq.adapters.heatpumps.generic_ha import MonitorHeatPumpAdapter
    from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import (
        discover_vaillant_ebusd_readonly,
        normalize_ebusd_entity_suffix,
    )
    from custom_components.gridiq.adapters.registry import detect_default_heatpump_adapter_id
    from custom_components.gridiq.const import (
        CONF_DHW_CYLINDER_TEMP, CONF_HEAT_PUMP_POWER, CONF_HEATPUMP_BACKEND,
        CONF_HP_COMPRESSOR_SPEED, CONF_HP_COMPRESSOR_UTIL, CONF_HP_COP_HC, CONF_HP_COP_HWC,
        CONF_HP_DIAG_COMPRESSOR_HOURS, CONF_HP_DIAG_COMPRESSOR_STARTS,
        CONF_HP_DIAG_ENERGY_INTEGRAL, CONF_HP_DIAG_WATER_PRESSURE,
        CONF_HP_FLOW_RATE, CONF_HP_FLOW_TARGET_BASELINE, CONF_HP_FLOW_TEMP,
        CONF_HP_RETURN_TEMP, CONF_HP_THERMAL_POWER, CONF_INDOOR_TEMP, CONF_OUTDOOR_TEMP,
        CONF_VAILLANT_EBUSD_AUTODETECT, HEATPUMP_BACKEND_MONITOR,
    )

    assert normalize_ebusd_entity_suffix("climate.heating_ebusd_basv_hc1") is None
    assert normalize_ebusd_entity_suffix("number.heating_ebusd_700_hc1daytemp") is None
    assert normalize_ebusd_entity_suffix("select.ebusd_720_hc1manualopmode") is None
    assert normalize_ebusd_entity_suffix("switch.ebusd_hmu_boost") is None
    assert (
        normalize_ebusd_entity_suffix("sensor.heating_ebusd_hmux0_run_data_electric_power_consumption_value")
        == "ebusd_hmux0_rundataelectricpowerconsumption"
    )

    _reg = _er.async_get(fake_hass)

    def _add(eid: str, state: str, unit: str = "") -> None:
        fake_hass.states.set(eid, state, {"unit_of_measurement": unit} if unit else {})
        if hasattr(_reg, "entities") and isinstance(_reg.entities, dict):
            _reg.entities[eid] = SimpleNamespace(entity_id=eid, disabled=False, platform="mqtt")

    _add("climate.heating_ebusd_basv_hc1_room_temp", "heat")
    _add("number.heating_ebusd_hmux0_flow_temp_desired", "35.0", "°C")
    _add("select.heating_ebusd_700_op_mode", "auto")
    _add("switch.heating_ebusd_basv_boost", "off")

    _add("sensor.heating_ebusd_hmux0_run_data_electric_power_consumption_value", "unavailable", "W")
    _add("sensor.heating_ebusd_hmux0_current_consumed_power_value", "1420", "W")
    _add("sensor.heating_ebusd_hmux0_current_yield_power_value", "0.0", "kW")
    _add("sensor.ebusd_hmu_run_data_flow_temp", "38.5", "°C")
    _add("sensor.heating_ebusd_basv_hc1_flow_temp", "37.9", "°C")
    _add("sensor.heating_ebusd_hmux0_run_data_return_temp_value", "33.5", "°C")
    _add("sensor.heating_ebusd_hmux0_building_circuit_flow", "860", "l/h")
    _add("sensor.heating_ebusd_hmux0_current_compressor_util", "52", "%")
    _add("sensor.heating_ebusd_hmux0_run_data_compressor_speed", "44", "rps")
    _add("sensor.heating_ebusd_basv_displayed_outside_temp_value", "6.2", "°C")
    _add("sensor.ebusd_hmu_air_intake_temp", "5.8", "°C")
    _add("sensor.ebusd_700_z1_room_temp", "20.8", "°C")
    _add("sensor.heating_ebusd_basv_hc1_actual_flow_temp_desired", "36.5", "°C")
    _add("sensor.ebusd_ctlv2_hwc_storage_temp", "49.5", "°C")
    _add("sensor.ebusd_hmu_cop_hc", "3.8")
    _add("sensor.ebusd_hmu_cop_hwc", "2.9")
    _add("sensor.ebusd_basv_energy_integral", "-45", "°min")
    _add("sensor.ebusd_hmu_water_pressure", "1.6", "bar")
    _add("sensor.ebusd_hmu_compressor_hours", "1240", "h")
    _add("sensor.ebusd_hmu_compressor_starts", "412")

    found = discover_vaillant_ebusd_readonly(fake_hass)
    assert found[CONF_HEAT_PUMP_POWER] == "sensor.heating_ebusd_hmux0_current_consumed_power_value"
    assert CONF_HP_THERMAL_POWER not in found
    assert found[CONF_HP_FLOW_TEMP] == "sensor.ebusd_hmu_run_data_flow_temp"
    assert found[CONF_HP_RETURN_TEMP] == "sensor.heating_ebusd_hmux0_run_data_return_temp_value"
    assert found[CONF_HP_FLOW_RATE] == "sensor.heating_ebusd_hmux0_building_circuit_flow"
    assert found[CONF_HP_COMPRESSOR_UTIL] == "sensor.heating_ebusd_hmux0_current_compressor_util"
    assert found[CONF_HP_COMPRESSOR_SPEED] == "sensor.heating_ebusd_hmux0_run_data_compressor_speed"
    assert found[CONF_OUTDOOR_TEMP] == "sensor.heating_ebusd_basv_displayed_outside_temp_value"
    assert found[CONF_INDOOR_TEMP] == "sensor.ebusd_700_z1_room_temp"
    assert found[CONF_HP_FLOW_TARGET_BASELINE] == "sensor.heating_ebusd_basv_hc1_actual_flow_temp_desired"
    assert found[CONF_DHW_CYLINDER_TEMP] == "sensor.ebusd_ctlv2_hwc_storage_temp"
    assert found[CONF_HP_COP_HC] == "sensor.ebusd_hmu_cop_hc"
    assert found[CONF_HP_COP_HWC] == "sensor.ebusd_hmu_cop_hwc"
    assert found[CONF_HP_DIAG_ENERGY_INTEGRAL] == "sensor.ebusd_basv_energy_integral"
    assert found[CONF_HP_DIAG_WATER_PRESSURE] == "sensor.ebusd_hmu_water_pressure"
    assert found[CONF_HP_DIAG_COMPRESSOR_HOURS] == "sensor.ebusd_hmu_compressor_hours"
    assert found[CONF_HP_DIAG_COMPRESSOR_STARTS] == "sensor.ebusd_hmu_compressor_starts"
    for eid in found.values():
        assert eid.startswith(("sensor.", "binary_sensor."))

    assert detect_default_heatpump_adapter_id(fake_hass) == HEATPUMP_BACKEND_MONITOR

    mon = MonitorHeatPumpAdapter()
    assert mon.discover(fake_hass) == found
    tel = mon.read_telemetry(fake_hass, {**found, CONF_HP_THERMAL_POWER: "sensor.heating_ebusd_hmux0_current_yield_power_value"})
    assert abs(tel.elec_power_kw - 1.42) < 0.001
    assert tel.thermal_output_source == "physics_flow_dt"
    assert tel.thermal_output_kw is not None and abs(tel.thermal_output_kw - 5.001) < 0.01
    assert tel.live_cop is not None and abs(tel.live_cop - round(5.001 / 1.42, 2)) <= 0.02
    assert tel.seasonal_cop_hc == 3.8
    assert tel.seasonal_cop_hwc == 2.9
    assert tel.controller_flow_target_c == 36.5
    assert tel.diagnostics["water_pressure_bar"] == 1.6
    assert tel.diagnostics["compressor_starts"] == 412

    mon_schema = _thermal_schema({CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_MONITOR}, is_options=False)
    mon_keys = {getattr(k, "schema", k) for k in mon_schema.schema}
    assert "rediscover_heatpump" in mon_keys
    assert CONF_HP_RETURN_TEMP in mon_keys
    assert CONF_HP_FLOW_RATE in mon_keys


# =============================================================================
# BETA.56: CLEAN SINGLE FAN + GRILLE, EXTENDED TELEMETRY UI & LEARNING/DIAGNOSTICS REDESIGN
# =============================================================================


def test_beta56_thermal_card_redesign_clean_fan_extended_telemetry_and_ws_mapping() -> None:
    """Verify clean single-fan SVG/WebP, extended Vaillant telemetry UI, WS mapping & tab cleanup."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    init_txt = (cc_dir / "__init__.py").read_text(encoding="utf-8")
    gb_txt = (cc_dir / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    gt_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")

    # 1. All 11 read-only Vaillant keys exposed via _CONFIG_TO_CARD_KEYS & GRIDIQ_DEFAULTS
    for key in (
        "hp_return_temp",
        "hp_flow_rate",
        "hp_compressor_util",
        "hp_compressor_speed",
        "hp_flow_target_baseline",
        "hp_cop_hc",
        "hp_cop_hwc",
        "hp_diag_energy_integral",
        "hp_diag_water_pressure",
        "hp_diag_compressor_hours",
        "hp_diag_compressor_starts",
    ):
        assert f'"{key}"' in init_txt, f"Missing {key} in __init__.py _CONFIG_TO_CARD_KEYS"
        assert f"{key}: ''" in gb_txt, f"Missing {key} in gridiq-base.js GRIDIQ_DEFAULTS"

    # 2. Clean single-fan swept impeller + static protective wire grille
    for tok in (
        'id="tvisBladeGrad"',
        'id="tvisHubGrad"',
        'class="tvis-fan-grille"',
        ">Prediction</button>",
        ">Settings</button>",
        ">Learning</button>",
        "HYDRAULICS &amp; UNIT HEALTH",
        "tcal-hero-card",
        "tcal-grid-2x4",
        "tcal-plain-box",
        "tcal-shadow-note",
        "Sensor Coverage &amp; Baseline Physics",
        "Solar Gain Calibration &amp; History",
        "Active Commissioning Tests &amp; Decay History",
    ):
        assert tok in gt_txt, f"Missing {tok!r} in gridiq-thermal-card.js"

    # 3. Design HTC slider appears only ONCE (in Learning & Diagnostics, not duplicated in Controls & Forecast)
    assert gt_txt.count('data-slider="design_htc"') == 1


# =============================================================================
# BETA.57: 4-TAB THERMAL LAYOUT, 48H + EXTENDED OVERLAYS, BRAND-AGNOSTIC TELEMETRY & PREDBAT-STYLE LEDGER
# =============================================================================


def test_beta57_four_tab_thermal_predbat_ledger_and_brand_agnostic_telemetry(fake_hass: Any) -> None:
    """Verify 4-tab Thermal card, 2x4 Learning grid, 48h Prediction toggle, Heating/DHW accordions, brand-agnostic sensors & Predbat-style Ledger."""
    from custom_components.gridiq.adapters.heatpumps.generic_ha import GenericHAHeatPumpAdapter
    from custom_components.gridiq.config_flow import _thermal_schema
    from custom_components.gridiq.const import (
        CONF_HEAT_PUMP_POWER,
        CONF_HEATPUMP_BACKEND,
        CONF_HP_COMPRESSOR_SPEED,
        CONF_HP_FLOW_RATE,
        CONF_HP_FLOW_TEMP,
        CONF_HP_RETURN_TEMP,
        HEATPUMP_BACKEND_GENERIC,
        HEATPUMP_BACKEND_VAILLANT_EBUSD,
    )

    # 1. Extended telemetry fields available across ALL heat pump backends (not only Monitor-Only)
    for backend in (HEATPUMP_BACKEND_GENERIC, HEATPUMP_BACKEND_VAILLANT_EBUSD):
        sc = _thermal_schema({CONF_HEATPUMP_BACKEND: backend}, is_options=False)
        keys = {getattr(k, "schema", k) for k in sc.schema}
        assert CONF_HP_RETURN_TEMP in keys
        assert CONF_HP_FLOW_RATE in keys
        assert CONF_HP_COMPRESSOR_SPEED in keys

    # 2. Brand-agnostic unit normalization: Daikin/Panasonic l/min -> l/h & native Hz compressor unit
    fake_hass.states.set("sensor.daikin_power", "1500", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.daikin_flow", "38.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.daikin_return", "33.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.daikin_flow_lpm", "15.0", {"unit_of_measurement": "l/min"})
    fake_hass.states.set("sensor.daikin_comp_hz", "58", {"unit_of_measurement": "Hz"})

    gen = GenericHAHeatPumpAdapter()
    tel = gen.read_telemetry(
        fake_hass,
        {
            CONF_HEAT_PUMP_POWER: "sensor.daikin_power",
            CONF_HP_FLOW_TEMP: "sensor.daikin_flow",
            CONF_HP_RETURN_TEMP: "sensor.daikin_return",
            CONF_HP_FLOW_RATE: "sensor.daikin_flow_lpm",
            CONF_HP_COMPRESSOR_SPEED: "sensor.daikin_comp_hz",
        },
    )
    assert tel.flow_rate_l_h == 900.0
    assert tel.compressor_speed_unit == "Hz"
    # 900 l/h * 5.0°C * 1.163 / 1000 = 5.2335 kW
    assert tel.thermal_output_source == "physics_flow_dt"
    assert tel.thermal_output_kw is not None and abs(tel.thermal_output_kw - 5.234) < 0.01

    # 3. Thermal card 4 tabs, subbar left pill, 48h toggle, Heating/DHW accordions & 2x4 Learning + plain-English box
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    gt_txt = (cc_dir / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    for tok in (
        'data-thermal-sub="overview">Live</button>',
        'data-thermal-sub="prediction">Prediction</button>',
        'data-thermal-sub="tuning">Settings</button>',
        'data-thermal-sub="calibration">Learning</button>',
        'data-pred-horizon="48h"',
        'data-ctrl-acc="',
        "Space Heating &amp; Weather Curve",
        "Hot Water (DHW) &amp; Solar Diverter",
        "Heat Pump Profile &amp; Battery Reserve",
        "tcal-grid-2x4",
        "tcal-plain-box",
        "tvis-subbar-left",
        "Degree Minutes",
    ):
        assert tok in gt_txt, f"Missing {tok!r} in gridiq-thermal-card.js"

    # 4. Energy card Predbat-style Savings Ledger + live subbar pill
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    for tok in (
        "lg-hero-box",
        "lg-grid-2x3",
        "lg-bars-box",
        "lg-period-grid",
        "_buildLedgerCumulativeChartSvg",
        "data-ledger-period=",
        "data-ledger-how-toggle",
        "data-ledger-details-toggle",
        "30D TOTAL (VS STANDARD TARIFF)",
        "30D GRIDIQ GAIN (VS BASIC TIMER)",
        "<th>vs Standard</th><th>vs Timer</th>",
        "data-live-status-pill",
    ):
        assert tok in ge_txt, f"Missing {tok!r} in gridiq-energy-card.js"


# =============================================================================
# BETA.58: 3D EV CARD WITH SWAPPABLE MODELS, CLEAN NO-DHW THERMAL ASSETS & LEDGER TOOLTIP FIX
# =============================================================================


def test_beta58_ev_3d_visual_models_no_dhw_thermal_assets_and_ledger_tooltip() -> None:
    """Verify 3D EV assets & dynamic port routing, clean No-DHW thermal layers, and restored beta.40 ledger tooltip."""
    cc_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq"
    assets_dir = cc_dir / "frontend" / "assets"
    ev_txt = (cc_dir / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    ge_txt = (cc_dir / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    # 1. All 5 EV 3D WebP layers exist and are valid non-empty WebP assets
    for fn in (
        "ev-base.webp",
        "ev-car-default.webp",
        "ev-car-taycan.webp",
        "ev-car-model3.webp",
        "ev-car-mini.webp",
        "thermal-base.webp",
        "thermal-dhw.webp",
    ):
        p = assets_dir / fn
        assert p.is_file() and p.stat().st_size > 4000, f"Missing or tiny asset: {fn}"
        hdr = p.read_bytes()[:12]
        assert hdr[:4] == b"RIFF" and hdr[8:12] == b"WEBP", f"Not valid WebP: {fn}"

    # 2. EV card wires 3D Visual/Classic view, model resolver, per-port SVG paths & preserves existing controls
    for tok in (
        "EV_ASSET_URLS",
        "EV_CAR_PROFILES",
        "ev-base.webp",
        "ev-car-default.webp",
        "ev-car-taycan.webp",
        "ev-car-model3.webp",
        "ev-car-mini.webp",
        "_resolveEvCarProfile",
        "_renderEvViewSubbar",
        "_renderVisualLiveTab",
        'data-ev-view-set="visual"',
        'data-ev-view-set="classic"',
        "data-ev-layout-cycle",
        "evis-svg-back",
        "evis-svg-front",
        "evis-cable-flow",
        'data-ev-acc="limits"',
        'data-ev-acc="actions"',
    ):
        assert tok in ev_txt, f"Missing {tok!r} in gridiq-ev-card.js"
    assert "background:rgba(0,0,0,0.16)" not in ev_txt

    # 3. Energy card restores exact beta.40 legacy-day tooltip assertion
    assert "Pre-upgrade day(s) recorded before Basic Timer replay was added" in ge_txt


# =============================================================================
# BETA.59: LIVE DHW/HWC DETECTION, EDDI EXPORT GUARD, EV3+ FLEET, EV-ONLY & KIOSK CARDS
# =============================================================================


@pytest.mark.asyncio
async def test_beta59_vaillant_dhw_hwc_detection_and_diverter_export_guard(
    fake_hass: Any,
) -> None:
    """Verify live eBUSd hwc/water DHW detection, decoupled Monitor-Only diverter guard, manual boost preservation & PhaseAssist restore."""
    from custom_components.gridiq.adapters.base import HeatPumpOperatingMode, InverterTelemetry
    from custom_components.gridiq.adapters.heatpumps.generic_ha import MonitorHeatPumpAdapter
    from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import discover_vaillant_ebusd_readonly
    from custom_components.gridiq.config_flow import _thermal_schema
    from custom_components.gridiq.const import (
        CONF_DIVERTER_BOOST_ENTITY,
        CONF_DIVERTER_POWER,
        CONF_DIVERTER_STATUS_ENTITY,
        CONF_HEAT_PUMP_POWER,
        CONF_HEATPUMP_BACKEND,
        CONF_HP_OPERATING_STATE,
        CONF_SMART_LOAD1_NAME,
        CONF_SMART_LOAD1_PHASE,
        CONF_SMART_LOAD1_POWER_ENTITY,
        CONF_SMART_LOAD1_POWER_KW,
        CONF_SMART_LOAD1_ROLE,
        CONF_SMART_LOAD1_SWITCH,
        HEATPUMP_BACKEND_MONITOR,
        SMART_LOAD_ROLE_SHED,
    )
    from custom_components.gridiq.engines.dhw_engine import async_evaluate_diverter_export_guard
    from custom_components.gridiq.engines.phase_assist import PhaseAssistState
    from custom_components.gridiq.engines.smart_loads import async_evaluate_smart_loads

    fake_hass.states.set("sensor.ebusd_hmux0_currentconsumedpower", "1.21", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.ebusd_hmux0_status01_pumpstate", "hwc")
    disc = discover_vaillant_ebusd_readonly(fake_hass)
    assert disc.get(CONF_HP_OPERATING_STATE) == "sensor.ebusd_hmux0_status01_pumpstate"

    mon = MonitorHeatPumpAdapter()
    tel_zero = mon.read_telemetry(fake_hass, {CONF_HEAT_PUMP_POWER: "sensor.ebusd_hmux0_currentconsumedpower"})
    assert tel_zero.operating_mode == HeatPumpOperatingMode.DHW
    assert tel_zero.raw_status == "hwc"

    fake_hass.states.set("sensor.generic_hp_mode", "water")
    tel_exp = mon.read_telemetry(
        fake_hass,
        {
            CONF_HEAT_PUMP_POWER: "sensor.ebusd_hmux0_currentconsumedpower",
            CONF_HP_OPERATING_STATE: "sensor.generic_hp_mode",
        },
    )
    assert tel_exp.operating_mode == HeatPumpOperatingMode.DHW

    mon_sc = _thermal_schema({CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_MONITOR}, is_options=False)
    mon_keys = {getattr(k, "schema", k) for k in mon_sc.schema}
    assert CONF_DIVERTER_BOOST_ENTITY in mon_keys
    assert CONF_DIVERTER_STATUS_ENTITY in mon_keys
    assert CONF_HP_OPERATING_STATE in mon_keys

    eddi_mode = "select.myenergi_eddi_123_operating_mode"
    eddi_pwr = "sensor.myenergi_eddi_123_power_ct_internal_load"
    eddi_status = "sensor.myenergi_eddi_123_status"
    fake_hass.states.set(eddi_mode, "Normal", {"options": ["Stopped", "Normal"]})
    fake_hass.states.set(eddi_pwr, "2100", {"unit_of_measurement": "W"})
    fake_hass.states.set(eddi_status, "Diverting")

    def _on_call(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "select" and service == "select_option":
            fake_hass.states.set(data["entity_id"], data["option"], {"options": ["Stopped", "Normal"]})

    fake_hass.services.on_call = _on_call
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_DIVERTER_BOOST_ENTITY: eddi_mode,
            CONF_DIVERTER_POWER: eddi_pwr,
            CONF_DIVERTER_STATUS_ENTITY: eddi_status,
            CONF_SMART_LOAD1_NAME: "Eddi",
            CONF_SMART_LOAD1_SWITCH: eddi_mode,
            CONF_SMART_LOAD1_POWER_ENTITY: eddi_pwr,
            CONF_SMART_LOAD1_POWER_KW: 3.0,
            CONF_SMART_LOAD1_PHASE: "L1",
            CONF_SMART_LOAD1_ROLE: SMART_LOAD_ROLE_SHED,
        },
    )
    coord.controls["diverter_export_guard"] = True

    res_stop = await async_evaluate_diverter_export_guard(
        coord, export_rate_p=15.0, offpeak_buy_rate_p=7.0, force_export_active=True
    )
    assert res_stop["action"] == "stopped"
    assert fake_hass.states.get(eddi_mode).state == "Stopped"

    fake_hass.states.set(eddi_mode, "Normal", {"options": ["Stopped", "Normal"]})
    fake_hass.states.set(eddi_status, "Boosting")
    res_boost = await async_evaluate_diverter_export_guard(
        coord, export_rate_p=15.0, offpeak_buy_rate_p=7.0, force_export_active=True
    )
    assert res_boost["action"] == "manual_boost_preserved"
    assert fake_hass.states.get(eddi_mode).state == "Normal"

    fake_hass.states.set(eddi_status, "Diverting")
    pa_over = PhaseAssistState(enabled=True, fuse_soft_phase_kw=14.0, grid_phases_kw={"L1": 16.5}, load_phases_kw={"L1": 16.5})
    await async_evaluate_smart_loads(coord, InverterTelemetry(battery_soc_pct=60.0), pa_over, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=15.0, mono_now=1000.0)
    assert fake_hass.states.get(eddi_mode).state == "Stopped"
    coord.data["dhw_result_attrs"]["diverter_export_guard_active"] = True
    pa_clear = PhaseAssistState(enabled=True, fuse_soft_phase_kw=14.0, grid_phases_kw={"L1": 5.0}, load_phases_kw={"L1": 5.0})
    await async_evaluate_smart_loads(coord, InverterTelemetry(battery_soc_pct=60.0), pa_clear, current_soc_pct=60.0, import_rate_p=25.0, export_rate_p=15.0, mono_now=1080.0)
    assert fake_hass.states.get(eddi_mode).state == "Stopped"

    # Switch platform activates diverter_export_guard only when diverter boost entity is mapped
    from custom_components.gridiq.switch import active_switch_descriptions

    sw_keys_with = {d.key for d in active_switch_descriptions(coord)}
    assert "diverter_export_guard" in sw_keys_with
    coord_no_div = _make_coordinator(fake_hass, {})
    sw_keys_without = {d.key for d in active_switch_descriptions(coord_no_div)}
    assert "diverter_export_guard" not in sw_keys_without


@pytest.mark.asyncio
async def test_beta59_expandable_ev3_fleet_ev_only_setup_and_kiosk_frontend(
    fake_hass: Any,
) -> None:
    """Verify EV3+ expandable fleet, EV-Only modular setup without solar/HP, unified headers, plain-English ledger & all 7 Kiosk cards."""
    from custom_components.gridiq.adapters.vehicles.base_vehicle import CONF_VEHICLE_ID
    from custom_components.gridiq.config_flow import GridIQConfigFlow, _tariffs_schema
    from custom_components.gridiq.const import (
        CONF_ENABLE_EV,
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_EV1_NAME,
        CONF_EV2_NAME,
        CONF_EV_EXTRA_VEHICLES,
        CONF_INVERTER_BACKEND,
        CONF_PHASE_MODE,
        CONF_SOLAR_FORECAST_BACKEND,
        INVERTER_BACKEND_GENERIC,
        PHASE_SINGLE,
    )
    from custom_components.gridiq.engines.ev_engine import _build_vehicle_slot_configs
    from custom_components.gridiq.number import active_number_descriptions
    from custom_components.gridiq.select import _build_ev_vehicle_options

    flow = GridIQConfigFlow()
    flow.hass = fake_hass
    flow.async_show_form = lambda **kw: {"type": "form", **kw}
    res_ev_only = await flow.async_step_user(
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: False,
            CONF_ENABLE_EV: True,
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_PHASE_MODE: PHASE_SINGLE,
        }
    )
    assert res_ev_only["step_id"] == "tariffs"
    no_solar_keys = {getattr(k, "schema", k) for k in _tariffs_schema({CONF_ENABLE_SOLAR_PV: False}).schema}
    assert CONF_SOLAR_FORECAST_BACKEND not in no_solar_keys

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: False,
            CONF_ENABLE_EV: True,
            CONF_EV1_NAME: "Porsche Taycan",
            CONF_EV2_NAME: "Tesla Model 3",
            CONF_EV_EXTRA_VEHICLES: [
                {"id": "ev3", "name": "MINI Cooper Electric", "max_amps": 16},
                {"id": "ev4", "name": "Audi Q4 e-tron", "max_amps": 32},
            ],
        },
    )
    slots = _build_vehicle_slot_configs(coord)
    assert [s[CONF_VEHICLE_ID] for s in slots] == ["ev1", "ev2", "ev3", "ev4"]
    ov_opts = _build_ev_vehicle_options(coord)
    assert "MINI Cooper Electric" in ov_opts and "Audi Q4 e-tron" in ov_opts
    num_keys = {d.key for d in active_number_descriptions(coord)}
    assert "ev3_target_soc" in num_keys and "ev4_target_soc" in num_keys

    front_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "frontend"
    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    gc_txt = (front_dir / "gridiq-card.js").read_text(encoding="utf-8")
    gk_txt = (front_dir / "gridiq-kiosk-card.js").read_text(encoding="utf-8")

    assert "Comparison costs are calculated using your actual metered home usage" in ge_txt
    assert "hindsight counterfactual simulations" not in ge_txt
    assert "cleanModeLabel" in ge_txt

    assert gt_txt.count("btn_predict_hp") == 1
    assert gt_txt.count("btn_optimize_dhw") == 1
    assert "tcal-kind-pill learned" in gt_txt and "tcal-kind-pill measured" in gt_txt
    assert "diverter_export_guard" in gt_txt
    assert "live.opMode === 'dhw' ? 'Hot Water'" in gt_txt
    assert "tvis-kiosk" in gt_txt

    assert "evis-kiosk" in ev_txt
    assert "ev3_target_soc" in ev_txt

    for ktype in (
        "gridiq-kiosk-card",
        "gridiq-kiosk-energy-card",
        "gridiq-kiosk-thermal-card",
        "gridiq-kiosk-ev-card",
        "gridiq-kiosk-energy-ev-card",
        "gridiq-kiosk-energy-thermal-card",
        "gridiq-kiosk-thermal-ev-card",
        "gridiq-kiosk-all-card",
    ):
        assert ktype in gc_txt, f"Missing {ktype} in gridiq-card.js"
        assert ktype in gk_txt, f"Missing {ktype} in gridiq-kiosk-card.js"


# =============================================================================
# BETA.60: UNIFIED THERMAL AUTO-DETECT, MULTI-PANEL KIOSK LAYOUT & PLAIN-ENGLISH DOCS
# =============================================================================


def test_beta60_unified_thermal_autodetect_multi_kiosk_layout_and_plain_english_docs(
    fake_hass: Any,
) -> None:
    """Verify single unified thermal/diverter auto-detect across Monitor & Controlled modes, multi-panel Kiosk alignment & sibling dedupe, and updated plain-English docs."""
    from types import SimpleNamespace
    from homeassistant.helpers import entity_registry as _er
    from custom_components.gridiq.adapters.heatpumps.generic_ha import MonitorHeatPumpAdapter
    from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import VaillantEBUSDHeatPumpAdapter
    from custom_components.gridiq.config_flow import _thermal_schema
    from custom_components.gridiq.const import (
        CONF_DIVERTER_BOOST_ENTITY,
        CONF_DIVERTER_POWER,
        CONF_DIVERTER_STATUS_ENTITY,
        CONF_EBUSD_OPERATING_MODE_ENTITY,
        CONF_HEAT_PUMP_POWER,
        CONF_HEATPUMP_BACKEND,
        CONF_HP_FLOW_RATE,
        CONF_HP_OPERATING_STATE,
        CONF_HP_RETURN_TEMP,
        CONF_VAILLANT_EBUSD_AUTODETECT,
        HEATPUMP_BACKEND_MONITOR,
        HEATPUMP_BACKEND_VAILLANT_EBUSD,
    )

    for is_opt in (False, True):
        for bk in (HEATPUMP_BACKEND_MONITOR, HEATPUMP_BACKEND_VAILLANT_EBUSD):
            sc = _thermal_schema({CONF_HEATPUMP_BACKEND: bk}, is_options=is_opt)
            keys = {getattr(k, "schema", k) for k in sc.schema}
            assert "rediscover_heatpump" in keys
            assert CONF_VAILLANT_EBUSD_AUTODETECT not in keys

    _reg = _er.async_get(fake_hass)

    def _add(eid: str, state: str, platform: str = "mqtt", unit: str = "") -> None:
        fake_hass.states.set(eid, state, {"unit_of_measurement": unit} if unit else {})
        if hasattr(_reg, "entities") and isinstance(_reg.entities, dict):
            _reg.entities[eid] = SimpleNamespace(entity_id=eid, disabled=False, platform=platform)

    _add("sensor.ebusd_hmux0_current_consumed_power", "1.2", "mqtt", "kW")
    _add("sensor.ebusd_hmux0_run_data_return_temp", "31.5", "mqtt", "°C")
    _add("sensor.ebusd_hmux0_building_circuit_flow", "1140", "mqtt", "l/h")
    _add("sensor.ebusd_hmux0_status01_pumpstate", "hwc", "mqtt")
    _add("select.ebusd_720_hc1manualopmode", "auto", "mqtt")
    _add("sensor.myenergi_eddi_123_power_ct_internal_load", "0", "myenergi", "W")
    _add("select.myenergi_eddi_123_operating_mode", "Stopped", "myenergi")
    _add("sensor.myenergi_eddi_123_status", "Stopped", "myenergi")

    mon_found = MonitorHeatPumpAdapter().discover(fake_hass)
    assert mon_found[CONF_HEAT_PUMP_POWER] == "sensor.ebusd_hmux0_current_consumed_power"
    assert mon_found[CONF_HP_RETURN_TEMP] == "sensor.ebusd_hmux0_run_data_return_temp"
    assert mon_found[CONF_HP_OPERATING_STATE] == "sensor.ebusd_hmux0_status01_pumpstate"
    assert mon_found[CONF_DIVERTER_POWER] == "sensor.myenergi_eddi_123_power_ct_internal_load"
    assert mon_found[CONF_DIVERTER_BOOST_ENTITY] == "select.myenergi_eddi_123_operating_mode"
    assert mon_found[CONF_DIVERTER_STATUS_ENTITY] == "sensor.myenergi_eddi_123_status"
    assert CONF_EBUSD_OPERATING_MODE_ENTITY not in mon_found

    ctrl_found = VaillantEBUSDHeatPumpAdapter().discover(fake_hass)
    assert ctrl_found[CONF_HP_RETURN_TEMP] == "sensor.ebusd_hmux0_run_data_return_temp"
    assert ctrl_found[CONF_HP_FLOW_RATE] == "sensor.ebusd_hmux0_building_circuit_flow"
    assert ctrl_found[CONF_HP_OPERATING_STATE] == "sensor.ebusd_hmux0_status01_pumpstate"
    assert ctrl_found[CONF_EBUSD_OPERATING_MODE_ENTITY] == "select.ebusd_720_hc1manualopmode"
    assert ctrl_found[CONF_DIVERTER_BOOST_ENTITY] == "select.myenergi_eddi_123_operating_mode"
    assert ctrl_found[CONF_DIVERTER_STATUS_ENTITY] == "sensor.myenergi_eddi_123_status"

    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"
    gk_txt = (front_dir / "gridiq-kiosk-card.js").read_text(encoding="utf-8")
    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")

    assert "kiosk_multi: isMulti" in gk_txt and "kiosk_siblings: [...mods]" in gk_txt
    assert "gvis-kiosk-multi" in ge_txt
    assert "_kioskHideHpBox()" in ge_txt and "_kioskHideEvBox()" in ge_txt
    assert "this._kioskMulti" in gt_txt and "this._kioskMulti" in ev_txt
    assert ".card.evis-kiosk .alerts-stack" in ev_txt

    for rel, must_have in (
        ("README.md", ("gridiq-kiosk-all-card", "Export Guard", "Porsche Taycan")),
        ("docs/QUICK_START.md", ("GridIQ Kiosk", "Add another EV after saving")),
        ("docs/USER_GUIDE.md", ("Diverter Export Guard", "gridiq-kiosk-all-card", "Porsche Taycan")),
        ("docs/HARDWARE_GUIDE.md", ("Export Guard", "Status01 pumpstate")),
    ):
        dtxt = (root_dir / rel).read_text(encoding="utf-8")
        for tok in must_have:
            assert tok in dtxt, f"Missing {tok!r} in {rel}"


# =============================================================================
# BETA.61: DHW STRATIFICATION & SCHEDULE, CURVE AUTO-SYNC, 3D COP MAP, HP HEALTH ALERTS & HEADER ALIGNMENT
# =============================================================================


@pytest.mark.asyncio
async def test_beta61_dhw_stratification_curve_autosync_cop_map_hp_alerts_and_strict_gating(
    fake_hass: Any,
) -> None:
    """Verify DHW stratification learner, live DHW COP, 3 timing modes + built-in read-only eBUSd /get, Weather-Curve Auto-Sync, 3D COP Map, HP health alerts & strict sensor gating."""
    import datetime as _dt
    from custom_components.gridiq.adapters.base import HeatPumpOperatingMode, HeatPumpTelemetry
    from custom_components.gridiq.const import (
        CONF_DHW_CYLINDER_TEMP,
        CONF_ENABLE_HEALTH_ALERTS,
        CONF_ENABLE_HEAT_PUMP,
        CONF_HEAT_PUMP_POWER,
        CONF_HP_DIAG_COMPRESSOR_STARTS,
        CONF_HP_DIAG_WATER_PRESSURE,
        CONF_HP_FLOW_RATE,
        CONF_HP_FLOW_TARGET_BASELINE,
        CONF_HP_FLOW_TEMP,
        CONF_HP_RETURN_TEMP,
        CONF_HP_THERMAL_POWER,
        CONF_INDOOR_TEMP,
        CONF_OUTDOOR_TEMP,
    )
    from custom_components.gridiq.engines.dhw_engine import async_run_dhw_optimizer
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.health_alerts import _check_heatpump_health_alerts
    from custom_components.gridiq.engines.thermal_learner import (
        get_thermal_learner_payload,
        update_passive_thermal_learner,
    )
    from custom_components.gridiq.sensor import SENSORS, GridIQSensor
    from custom_components.gridiq.switch import active_switch_descriptions

    # 1. verified_30d_savings keeps dynamic currency without MONETARY device_class and uses MEASUREMENT
    v30_desc = next(d for d in SENSORS if d.key == "verified_30d_savings")
    assert v30_desc.device_class is None
    assert v30_desc.state_class == "measurement" or str(v30_desc.state_class).endswith("MEASUREMENT")
    c_basic = _make_coordinator(fake_hass, {CONF_ENABLE_HEAT_PUMP: True})
    s_obj = GridIQSensor(c_basic, v30_desc)
    assert s_obj._attr_native_unit_of_measurement == c_basic.currency_code

    # 2. Strict sensor gating: without extended sensors, hp_curve_auto_sync is NOT created, cop_map.available is False, and HP health alerts return []
    sw_basic = {d.key for d in active_switch_descriptions(c_basic)}
    assert "hp_curve_auto_sync" not in sw_basic
    tl_basic = get_thermal_learner_payload(c_basic)
    assert tl_basic["cop_map"]["available"] is False
    assert tl_basic["curve_auto_sync"]["available"] is False
    assert _check_heatpump_health_alerts(c_basic, {}, _dt.datetime(2026, 12, 28, 12, 0)) == []

    # 3. Full extended sensor setup: DHW stratification learner, Weather-Curve Auto-Sync, Real-World Space COP Trim & 3D Map
    fake_hass.services.async_register("mqtt", "publish", lambda call: None)
    fake_hass.states.set("sensor.ebusd_basv_hc1_actual_flow_temp_desired", "32.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.hp_elec", "1.2", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.hp_therm", "4.8", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.hp_flow", "33.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.hp_ret", "29.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.hp_fr", "950", {"unit_of_measurement": "l/h"})
    fake_hass.states.set("sensor.indoor", "21.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.outdoor", "5.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.cyl", "30.0", {"unit_of_measurement": "°C"})
    fake_hass.states.set("sensor.hp_bar", "0.65", {"unit_of_measurement": "bar"})
    fake_hass.states.set("sensor.hp_starts", "100")

    c_ext = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_HEAT_PUMP: True,
            CONF_ENABLE_HEALTH_ALERTS: True,
            CONF_HEAT_PUMP_POWER: "sensor.hp_elec",
            CONF_HP_THERMAL_POWER: "sensor.hp_therm",
            CONF_HP_FLOW_TEMP: "sensor.hp_flow",
            CONF_HP_RETURN_TEMP: "sensor.hp_ret",
            CONF_HP_FLOW_RATE: "sensor.hp_fr",
            CONF_HP_FLOW_TARGET_BASELINE: "sensor.ebusd_basv_hc1_actual_flow_temp_desired",
            CONF_INDOOR_TEMP: "sensor.indoor",
            CONF_OUTDOOR_TEMP: "sensor.outdoor",
            CONF_DHW_CYLINDER_TEMP: "sensor.cyl",
            CONF_HP_DIAG_WATER_PRESSURE: "sensor.hp_bar",
            CONF_HP_DIAG_COMPRESSOR_STARTS: "sensor.hp_starts",
        },
    )
    c_ext.controls["dhw_volume"] = 300.0
    c_ext.controls["dhw_setpoint"] = 50.0
    sw_ext = {d.key for d in active_switch_descriptions(c_ext)}
    assert "hp_curve_auto_sync" in sw_ext

    prof = get_heatpump_profile("Vaillant aroTHERM plus 7kW")
    t0 = _dt.datetime(2026, 12, 28, 4, 30)
    update_passive_thermal_learner(
        c_ext,
        HeatPumpTelemetry(
            elec_power_kw=1.3, thermal_output_kw=4.0, live_cop=3.08,
            indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=50.0, return_temp_c=45.0,
            dhw_temp_c=30.0, operating_mode=HeatPumpOperatingMode.DHW,
        ),
        profile=prof,
        now=t0,
    )
    update_passive_thermal_learner(
        c_ext,
        HeatPumpTelemetry(
            elec_power_kw=1.3, thermal_output_kw=8.0, live_cop=6.15,
            indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=52.0, return_temp_c=47.0,
            dhw_temp_c=50.0, operating_mode=HeatPumpOperatingMode.DHW,
        ),
        profile=prof,
        now=t0 + _dt.timedelta(minutes=30),
    )
    update_passive_thermal_learner(
        c_ext,
        HeatPumpTelemetry(
            elec_power_kw=0.02, thermal_output_kw=0.0,
            indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=30.0, return_temp_c=29.0,
            dhw_temp_c=50.0, operating_mode=HeatPumpOperatingMode.STANDBY,
            controller_flow_target_c=32.0, compressor_speed_rps=0.0,
        ),
        profile=prof,
        now=t0 + _dt.timedelta(minutes=35),
    )
    for step_m in (60, 75, 90, 105):
        update_passive_thermal_learner(
            c_ext,
            HeatPumpTelemetry(
                elec_power_kw=1.0, thermal_output_kw=4.8, live_cop=4.80,
                indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=33.0, return_temp_c=29.0,
                flow_rate_l_h=950.0, operating_mode=HeatPumpOperatingMode.HEATING,
                controller_flow_target_c=32.0, compressor_speed_rps=35.0, compressor_util_pct=35.0,
            ),
            profile=prof,
            now=t0 + _dt.timedelta(minutes=step_m),
        )

    tl_ext = get_thermal_learner_payload(c_ext, now=t0 + _dt.timedelta(minutes=110))
    assert tl_ext["dhw_learning"]["strat_samples"] == 1
    assert 0.45 <= tl_ext["dhw_learning"]["strat_factor"] <= 0.70
    assert tl_ext["dhw_learning"]["learned_start_hour"] == 4.5
    assert tl_ext["curve_auto_sync"]["available"] is True
    assert tl_ext["curve_auto_sync"]["learned_curve"] is not None
    assert tl_ext["cop_map"]["available"] is True
    assert tl_ext["cop_map"]["samples"] >= 3
    assert len(tl_ext["cop_map"]["effective_grid"]) == 5

    # 4. DHW Optimizer: Learned Pattern does NOT spam HwcTimer /get; Controller / HA Schedule triggers read-only /get (never /set)
    c_ext.controls["hp_dhw_schedule"] = "Learned (Controller Pattern)"
    await async_run_dhw_optimizer(c_ext)
    d_attrs = c_ext.data["dhw_result_attrs"]
    assert d_attrs["target_start_time"] == "04:30:00"
    assert d_attrs["dhw_strat_factor"] < 0.75
    mqtt_publishes_learned = [data for dom, svc, data in fake_hass.services.calls if dom == "mqtt" and svc == "publish"]
    assert not any("HwcTimer_" in p["topic"] for p in mqtt_publishes_learned)
    assert not any("/set" in p["topic"] for p in mqtt_publishes_learned)

    c_ext.controls["hp_dhw_schedule"] = "Controller / HA Schedule"
    setattr(c_ext, "_ebusd_dhw_timer_poll_meta", None)
    await async_run_dhw_optimizer(c_ext)
    mqtt_publishes = [data for dom, svc, data in fake_hass.services.calls if dom == "mqtt" and svc == "publish"]
    assert any(p["topic"].endswith("/get") and "HwcTimer_" in p["topic"] for p in mqtt_publishes)
    assert not any("/set" in p["topic"] for p in mqtt_publishes)

    c_ext.controls["hp_dhw_schedule"] = "Custom Time"
    c_ext.controls["dhw_custom_start_hour"] = 14.5
    await async_run_dhw_optimizer(c_ext)
    assert c_ext.data["dhw_result_attrs"]["target_start_time"] == "14:30:00"

    from homeassistant.util import dt as _dt_util
    day_today = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[_dt_util.now().weekday()]
    # Verify split _from / _from_2 / _to sensors (skipping _to end times and picking first valid _from slot!)
    fake_hass.states.set(f"sensor.heating_ebusd_basv_hwctimer_{day_today}_to", "15:00")
    fake_hass.states.set(f"sensor.heating_ebusd_basv_hwctimer_{day_today}_from", "-:-")
    fake_hass.states.set(f"sensor.heating_ebusd_basv_hwctimer_{day_today}_from_2", "13:30")
    fake_hass.states.set("sensor.heating_ebusd_basv_hwctempdesired", "48.0", {"unit_of_measurement": "°C"})
    c_ext.controls["hp_dhw_schedule"] = "Controller / HA Schedule"
    await async_run_dhw_optimizer(c_ext)
    assert c_ext.data["dhw_result_attrs"]["target_start_time"] == "13:30:00"
    assert c_ext.data["dhw_result_attrs"]["controller_schedule_detected"] is True
    assert c_ext.data["dhw_result_attrs"]["controller_dhw_setpoint_c"] == 48.0
    assert c_ext.data["dhw_result_attrs"]["effective_dhw_setpoint_c"] == 48.0

    # 5. Heat Pump Health Alerts: low water pressure sustained >= 15 min triggers alert
    alert_st: dict[str, Any] = {}
    t_al = _dt.datetime(2026, 12, 28, 12, 0)
    assert _check_heatpump_health_alerts(c_ext, alert_st, t_al) == []
    faults_16m = _check_heatpump_health_alerts(c_ext, alert_st, t_al + _dt.timedelta(minutes=16))
    assert any(f["episode_id"] == "hp_water_pressure" for f in faults_16m)

    # 6. Frontend header alignment & 3D COP map tokens
    front_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "frontend"
    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert ".card > .header {" in ge_txt and "align-items: flex-start;" in ge_txt
    assert "min-height: 34px;" in gt_txt and "margin-bottom: 8px;" in gt_txt
    assert "min-height: 34px;" in ev_txt and "margin-bottom: 8px;" in ev_txt
    assert "_buildCopSurface3DSvg" in gt_txt and "Real-World Space COP Map (3D / 2D)" in gt_txt
    assert "Auto-Sync Settings from Heat Pump" in gt_txt and "Simulated DHW Start Time" in gt_txt
    gb_txt = (front_dir / "gridiq-base.js").read_text(encoding="utf-8")
    assert "fmt === 'deg0'" in gb_txt and "fmt === 'vol'" in gb_txt and "fmt === 'hhmm'" in gb_txt


# =============================================================================
# BETA.63: SHADOW/AUTONOMOUS VS GRIDIQ CONTROL, DIRECT EBUS SYNC & WEEKDAY/WEEKEND DHW PATTERN
# =============================================================================


@pytest.mark.asyncio
async def test_beta63_shadow_mode_toggle_direct_ebus_sync_and_weekday_weekend_dhw_pattern(
    fake_hass: Any,
) -> None:
    """Verify CONF_HP_CONTROL_MODE shadow lock, direct read-only eBUS settings sync, and weekday vs. weekend Learned DHW Pattern."""
    import datetime as _dt
    from custom_components.gridiq.adapters.base import HeatPumpOperatingMode, HeatPumpTelemetry
    from custom_components.gridiq.adapters.registry import resolve_heatpump_adapter
    from custom_components.gridiq.const import (
        CONF_ENABLE_HEAT_PUMP,
        CONF_HEATPUMP_BACKEND,
        CONF_HP_CONTROL_MODE,
        CONF_HP_FLOW_TARGET_BASELINE,
        CONF_WEATHER_ENTITY,
        HEATPUMP_BACKEND_VAILLANT_EBUSD,
        HP_CONTROL_MODE_ACTIVE,
        HP_CONTROL_MODE_SHADOW,
    )
    from custom_components.gridiq.engines.dhw_engine import async_run_dhw_optimizer
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.thermal_engine import (
        async_predict_hp,
        read_ebus_controller_settings,
    )
    from custom_components.gridiq.engines.thermal_learner import (
        get_thermal_learner_payload,
        update_passive_thermal_learner,
    )

    cfg_shadow = {
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_VAILLANT_EBUSD,
        CONF_HP_CONTROL_MODE: HP_CONTROL_MODE_SHADOW,
    }
    ad = resolve_heatpump_adapter(cfg_shadow)
    # Controllable adapters keep live capabilities so dashboard Shadow <-> GridIQ Control switch stays available;
    # CONF_HP_CONTROL_MODE sets initial mpc_master_switch default (False = Shadow, True = Active)
    assert ad.effective_capabilities(cfg_shadow).is_advisory_only is False
    c_init_shadow = _make_coordinator(fake_hass, cfg_shadow)
    assert c_init_shadow.controls["mpc_master_switch"] is False
    c_init_active = _make_coordinator(fake_hass, {**cfg_shadow, CONF_HP_CONTROL_MODE: HP_CONTROL_MODE_ACTIVE})
    assert c_init_active.controls["mpc_master_switch"] is True

    fake_hass.states.set("sensor.heating_ebusd_basv_hc1heatcurve", "0.4")
    fake_hass.states.set("sensor.heating_ebusd_basv_hc1heatcurveadaption", "0.0")
    fake_hass.states.set("sensor.heating_ebusd_basv_hc1summertemplimit", "18")
    fake_hass.states.set("sensor.heating_ebusd_basv_z1actualroomtempdesired", "21")
    fake_hass.states.set("sensor.heating_ebusd_basv_z1nighttemp", "22.5")
    fake_hass.states.set("sensor.heating_ebusd_basv_hwctempdesired", "55")
    fake_hass.states.set("weather.home", "cloudy", {"temperature": 6.0})
    now_hr = _dt.datetime.now().replace(minute=0, second=0, microsecond=0)
    fc_list = [
        {"datetime": (now_hr + _dt.timedelta(hours=h)).isoformat(), "temperature": 6.0, "condition": "cloudy"}
        for h in range(48)
    ]
    fake_hass.services.async_register(
        "weather",
        "get_forecasts",
        lambda call: {"weather.home": {"forecast": fc_list}},
        supports_response=True,
    )

    eb = read_ebus_controller_settings(fake_hass)
    assert eb["heating_curve"] == 0.4
    assert eb["summer_cutoff_c"] == 18.0
    assert eb["room_target_c"] == 21.0
    assert eb["offpeak_target_c"] == 22.5
    assert eb["dhw_setpoint_c"] == 55.0

    c = _make_coordinator(
        fake_hass,
        {
            **cfg_shadow,
            CONF_WEATHER_ENTITY: "weather.home",
            CONF_HP_FLOW_TARGET_BASELINE: "sensor.heating_ebusd_basv_hc1_flow",
        },
    )
    c.controls["hp_heating_curve"] = 0.75
    c.controls["hp_summer_cutoff"] = 15.0
    c.controls["target_temp_day"] = 19.5
    c.controls["hp_curve_auto_sync"] = True
    await async_predict_hp(c)
    p_attrs = c.data["predicted_hp_attrs"]
    assert p_attrs["curve_source"] == "ebus_direct"
    assert p_attrs["effective_heating_curve"] == 0.4
    assert p_attrs["effective_summer_cutoff_c"] == 18.0
    assert p_attrs["effective_day_target_c"] == 21.0
    assert p_attrs["effective_offpeak_target_c"] == 22.5

    c.controls["hp_curve_auto_sync"] = False
    await async_predict_hp(c)
    p_man = c.data["predicted_hp_attrs"]
    assert p_man["curve_source"] == "manual"
    assert p_man["effective_heating_curve"] == 0.75
    assert p_man["effective_summer_cutoff_c"] == 15.0
    assert p_man["effective_day_target_c"] == 19.5

    prof = get_heatpump_profile("Vaillant aroTHERM plus 7kW")
    mon = _dt.datetime(2026, 12, 28, 4, 30)
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=1.3, thermal_output_kw=4.2, live_cop=3.2, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=52.0, dhw_temp_c=32.0, operating_mode=HeatPumpOperatingMode.DHW),
        profile=prof, now=mon,
    )
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=1.3, thermal_output_kw=4.2, live_cop=3.2, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=54.0, dhw_temp_c=52.0, operating_mode=HeatPumpOperatingMode.DHW),
        profile=prof, now=mon + _dt.timedelta(minutes=30),
    )
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=0.02, thermal_output_kw=0.0, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=30.0, dhw_temp_c=52.0, operating_mode=HeatPumpOperatingMode.STANDBY),
        profile=prof, now=mon + _dt.timedelta(minutes=35),
    )
    sat = _dt.datetime(2026, 12, 26, 6, 0)
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=1.3, thermal_output_kw=4.2, live_cop=3.2, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=52.0, dhw_temp_c=32.0, operating_mode=HeatPumpOperatingMode.DHW),
        profile=prof, now=sat,
    )
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=1.3, thermal_output_kw=4.2, live_cop=3.2, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=54.0, dhw_temp_c=52.0, operating_mode=HeatPumpOperatingMode.DHW),
        profile=prof, now=sat + _dt.timedelta(minutes=30),
    )
    update_passive_thermal_learner(
        c, HeatPumpTelemetry(elec_power_kw=0.02, thermal_output_kw=0.0, indoor_temp_c=21.0, outdoor_temp_c=5.0, flow_temp_c=30.0, dhw_temp_c=52.0, operating_mode=HeatPumpOperatingMode.STANDBY),
        profile=prof, now=sat + _dt.timedelta(minutes=35),
    )
    tl_p = get_thermal_learner_payload(c)
    assert tl_p["dhw_learning"]["weekday_start_hour"] == 4.5
    assert tl_p["dhw_learning"]["weekend_start_hour"] == 6.0

    c.controls["hp_dhw_schedule"] = "Learned (Controller Pattern)"
    await async_run_dhw_optimizer(c)
    pat = c.data["dhw_result_attrs"]["dhw_learned_pattern"]
    assert pat["weekday_time"] == "04:30" and pat["weekday_samples"] == 1
    assert pat["weekend_time"] == "06:00" and pat["weekend_samples"] == 1

    front_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "frontend"
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "HEAT PUMP CONTROL MODE" in gt_txt
    assert "Confirm GridIQ Control" in gt_txt
    assert "Confirm Shadow Mode" in gt_txt
    assert "Time: Learning" in gt_txt
    assert "white-space:normal;overflow-wrap:anywhere;" in gt_txt
    assert "DHW Pattern ·" in gt_txt
    assert "Learned Pattern:" in gt_txt


# =============================================================================
# BETA.64: ANKER SOLIX INVERTER, ANKER SOLIX V1 EV CHARGER, TESLA WALL CONNECTOR, LIVE COP & 3-CARD HEADER ALIGNMENT
# =============================================================================


@pytest.mark.asyncio
async def test_beta64_anker_solix_inverter_v1_ev_tesla_wall_connector_and_ui_alignment(
    fake_hass: Any,
) -> None:
    """Verify Anker SOLIX Inverter, Anker SOLIX V1 EV Charger, Tesla Wall Connector, Heat-Pump-Only config flow, Live COP/Today SPF labels, and locked single-row 3-card subbars."""
    import sys as _sys
    import types as _types
    from custom_components.gridiq.adapters.base import (
        ChargerIntent,
        ChargerIntentType,
        ChargerState,
        InverterIntent,
        InverterIntentType,
    )
    from custom_components.gridiq.adapters.chargers.anker_solix_ev import AnkerSolixV1ChargerAdapter
    from custom_components.gridiq.adapters.chargers.tesla_wall_connector import TeslaWallConnectorChargerAdapter
    from custom_components.gridiq.adapters.inverters.anker_solix import AnkerSolixInverterAdapter
    from custom_components.gridiq.adapters.registry import (
        get_charger_adapter,
        get_inverter_adapter,
    )
    from custom_components.gridiq.config_flow import GridIQConfigFlow
    from custom_components.gridiq.const import (
        CONF_ANKER_POWER_DIRECTION_ENTITY,
        CONF_ANKER_POWER_SETPOINT_ENTITY,
        CONF_ENABLE_EV,
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_EV_CHARGE_SWITCH_ENTITY,
        CONF_EV_CURRENT_LIMIT_ENTITY,
        CONF_EV_STATUS_ENTITY,
        CONF_MIN_SOC_ENTITY,
        CONF_WORK_MODE_ENTITY,
        EV_BACKEND_ANKER_SOLIX_V1,
        EV_BACKEND_TESLA_WALL_CONNECTOR,
        INVERTER_BACKEND_ANKER_SOLIX,
    )

    # 1. Registry resolves all 3 new adapters cleanly
    inv = get_inverter_adapter(INVERTER_BACKEND_ANKER_SOLIX)
    ev_anker = get_charger_adapter(EV_BACKEND_ANKER_SOLIX_V1)
    ev_twc = get_charger_adapter(EV_BACKEND_TESLA_WALL_CONNECTOR)
    assert isinstance(inv, AnkerSolixInverterAdapter)
    assert isinstance(ev_anker, AnkerSolixV1ChargerAdapter)
    assert isinstance(ev_twc, TeslaWallConnectorChargerAdapter)

    # 2. Anker SOLIX Official Local Modbus TCP discovery & signed register 10071 writes
    er_mod = _sys.modules["homeassistant.helpers.entity_registry"]
    reg = er_mod.async_get(fake_hass)

    def _add(eid: str, state: str, platform: str, attrs: dict[str, Any] | None = None) -> None:
        fake_hass.states.set(eid, state, attrs or {})
        reg.entities[eid] = _types.SimpleNamespace(
            entity_id=eid,
            domain=eid.split(".")[0],
            platform=platform,
            disabled=False,
            device_id=f"dev_{platform}",
            unique_id=f"uid_{eid}",
            original_name=eid.split(".")[1],
            name=eid.split(".")[1],
            original_device_class=(attrs or {}).get("device_class"),
            unit_of_measurement=(attrs or {}).get("unit_of_measurement"),
        )

    _add("sensor.anker_solarbank_battery_soc", "65", "anker_solix_official", {"device_class": "battery", "unit_of_measurement": "%"})
    _add("sensor.anker_solarbank_battery_power", "1200", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_solarbank_total_pv_power", "2400", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_solarbank_main_meter_total_power", "-500", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("select.anker_solarbank_operating_mode", "Self-Consumption", "anker_solix_official", {"options": ["Self-Consumption", "Third-Party Controlled", "Backup"]})
    _add("select.anker_solarbank_battery_power_direction", "Standby", "anker_solix_official", {"options": ["Standby", "Charge", "Discharge"]})
    _add("number.anker_solarbank_battery_power_setpoint", "0", "anker_solix_official", {"min": -3600, "max": 3600, "unit_of_measurement": "W"})
    _add("number.anker_solarbank_soc_min", "10", "anker_solix_official", {"min": 5, "max": 95, "unit_of_measurement": "%"})

    assert inv.is_available(fake_hass) is True
    inv_disc = inv.discover(fake_hass)
    assert inv_disc[CONF_WORK_MODE_ENTITY] == "select.anker_solarbank_operating_mode"
    assert inv_disc[CONF_ANKER_POWER_SETPOINT_ENTITY] == "number.anker_solarbank_battery_power_setpoint"
    assert inv_disc[CONF_ANKER_POWER_DIRECTION_ENTITY] == "select.anker_solarbank_battery_power_direction"
    assert inv_disc[CONF_MIN_SOC_ENTITY] == "number.anker_solarbank_soc_min"

    res_chg = await inv.async_execute_intent(
        fake_hass, inv_disc, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=2.4)
    )
    assert res_chg.applied is True
    assert any(
        dom == "number" and svc == "set_value" and data.get("entity_id") == "number.anker_solarbank_battery_power_setpoint" and float(data.get("value", 0)) == -2400.0
        for dom, svc, data in fake_hass.services.calls
    )

    # 3. Anker SOLIX V1 EV Charger discovery (ignores Solarbank entities!) & amp control
    _add("sensor.anker_v1_charging_power", "7.2", "anker_solix_v1", {"device_class": "power", "unit_of_measurement": "kW"})
    _add("sensor.anker_v1_charging_status", "Charging", "anker_solix_v1")
    _add("switch.anker_v1_charging", "on", "anker_solix_v1")
    _add("number.anker_v1_max_current", "16", "anker_solix_v1", {"min": 6, "max": 32, "unit_of_measurement": "A"})
    assert ev_anker.is_available(fake_hass) is True
    ev_a_disc = ev_anker.discover(fake_hass)
    assert ev_a_disc[CONF_EV_CHARGE_SWITCH_ENTITY] == "switch.anker_v1_charging"
    assert ev_a_disc[CONF_EV_CURRENT_LIMIT_ENTITY] == "number.anker_v1_max_current"
    assert ev_a_disc[CONF_EV_STATUS_ENTITY] == "sensor.anker_v1_charging_status"

    # 4. Tesla Wall Connector: local current*voltage telemetry + read-only fallback + optional Tesla Fleet delegation
    _add("sensor.tesla_wall_connector_status", "charging", "tesla_wall_connector")
    _add("binary_sensor.tesla_wall_connector_contactor_closed", "on", "tesla_wall_connector")
    _add("sensor.tesla_wall_connector_vehicle_current", "32.0", "tesla_wall_connector", {"unit_of_measurement": "A"})
    _add("sensor.tesla_wall_connector_grid_voltage", "235.0", "tesla_wall_connector", {"unit_of_measurement": "V"})
    _add("sensor.tesla_wall_connector_session_energy", "14.5", "tesla_wall_connector", {"device_class": "energy", "unit_of_measurement": "kWh"})

    twc_disc_ro = ev_twc.discover(fake_hass)
    assert twc_disc_ro[CONF_EV_STATUS_ENTITY] == "sensor.tesla_wall_connector_status"
    assert ev_twc.effective_capabilities(twc_disc_ro).supports_current_modulation is False
    tel_twc = ev_twc.read_telemetry(fake_hass, twc_disc_ro)
    assert tel_twc.state == ChargerState.CHARGING
    assert abs(tel_twc.power_kw - 7.52) < 0.05
    out_ro = await ev_twc.async_execute_intent(
        fake_hass, twc_disc_ro, ChargerIntent(intent=ChargerIntentType.START, target_amps=16)
    )
    assert out_ro.applied is False and out_ro.reason_code == "telemetry_only"

    _add("switch.model_3_charge", "off", "tesla_fleet")
    _add("number.model_3_charging_amps", "16", "tesla_fleet", {"min": 5, "max": 32, "unit_of_measurement": "A"})
    twc_disc_ctrl = ev_twc.discover(fake_hass)
    assert twc_disc_ctrl[CONF_EV_CHARGE_SWITCH_ENTITY] == "switch.model_3_charge"
    assert twc_disc_ctrl[CONF_EV_CURRENT_LIMIT_ENTITY] == "number.model_3_charging_amps"
    assert ev_twc.effective_capabilities(twc_disc_ctrl).supports_current_modulation is True

    # 5. Heat-Pump-Only setup in Config Flow skips inverter step cleanly
    flow = GridIQConfigFlow()
    flow.hass = fake_hass
    flow.async_show_form = lambda **kw: {"type": "form", **kw}
    res_hp_only = await flow.async_step_user(
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: True,
            CONF_ENABLE_EV: False,
        }
    )
    assert res_hp_only["step_id"] == "tariffs"

    # 6. Frontend Live COP, Today Space/DHW SPF & locked single-row 3-card subbars
    front_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "frontend"
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "Live ${isCoolNow ? 'EER' : 'COP'} ${live.liveCop.toFixed(2)}" in gt_txt
    assert "Live ${live.opMode === 'cooling' ? 'EER' : 'COP'} ${live.liveCop.toFixed(1)}" in gt_txt
    assert "const todaySpaceSpf = spf.today && spf.today.space_spf;" in gt_txt
    assert "Unit Reported: Space" in gt_txt
    assert ".tvis-subbar { display:flex; justify-content:space-between; align-items:center; gap:7px; margin:0 0 10px; min-height:30px; flex-wrap:nowrap; }" in gt_txt
    assert ".evis-subbar { display:flex; justify-content:space-between; align-items:center; gap:7px; margin:0 0 10px; min-height:30px; flex-wrap:nowrap; }" in ev_txt
    assert ".card.gvis-kiosk .gvis-live-ctrls {" in ge_txt
    assert "flex-wrap: nowrap;" in ge_txt
    assert "slice(0, 22)" not in ge_txt


# =============================================================================
# BETA.65: VERIFIED INVERTER RESTORE ACROSS ALL BRANDS, PRE-WRITE MARKING, UNLOAD CLEAR & MPC MODIFIED-ONLY HANDBACK
# =============================================================================


@pytest.mark.asyncio
async def test_beta65_stop_retains_baseline_and_retries_when_inverter_offline_then_verifies(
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

    fake_hass.states.set("number.gx_min_soc", "100", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "3000", {"min": -32000, "max": 32000})
    coord.controls["dispatcher_enable"] = True
    coord.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] == 40.0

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
async def test_beta65_victron_modbus_partial_failure_marks_before_write_and_verifies_restore(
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

    fake_hass.services.on_call = _fail_setpoint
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
        if domain == "modbus" and service == "write_register" and data.get("address") == REG_MIN_SOC:
            raise RuntimeError("min_soc write failed")

    fake_hass.services.on_call = _fail_min_soc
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

    fake_hass.services.on_call = _apply_modbus
    res_ok = await async_restore_inverter_baseline(
        coord, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_ok is not None and res_ok.applied is True
    assert float(fake_hass.states.get("sensor.victron_ess_min_soc").state) == 25.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None
    assert coord.storage.get_modified_inverter_fields() == set()


@pytest.mark.asyncio
async def test_beta65_unload_clears_saved_baseline_so_manual_changes_while_disabled_survive(
    fake_hass: Any,
) -> None:
    """Confirmed restore on unload clears saved baseline & modified_fields so manual changes while disabled are never overwritten."""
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
async def test_beta65_mpc_flow_handback_only_restores_modified_fields_and_retry_uses_callback(
    fake_hass: Any,
) -> None:
    """Flow-control MPC only restores flow_setpoint on handback/reload; never overwrites untouched thermostat or curve, and retry uses @callback."""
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


@pytest.mark.asyncio
async def test_beta65_cross_brand_verified_restore_goodwe_dod_sigenergy_and_anker(
    fake_hass: Any,
) -> None:
    """Verify readback restore & offline retention across GoodWe (inverted DoD), Sigenergy Remote EMS, and Anker SOLIX."""
    from custom_components.gridiq.const import (
        CONF_ANKER_POWER_DIRECTION_ENTITY,
        CONF_ANKER_POWER_SETPOINT_ENTITY,
        CONF_GOODWE_EMS_MODE_ENTITY,
        CONF_GOODWE_EMS_POWER_ENTITY,
        CONF_SIGEN_EMS_MODE_ENTITY,
        INVERTER_BACKEND_ANKER_SOLIX,
        INVERTER_BACKEND_GOODWE,
        INVERTER_BACKEND_SIGENERGY,
    )

    _install_state_applying_services(fake_hass)

    # 1. GoodWe with inverted Depth-of-Discharge (DoD 80% == Min SoC 20%)
    gw_cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_GOODWE,
        CONF_GOODWE_EMS_MODE_ENTITY: "select.goodwe_ems_mode",
        CONF_GOODWE_EMS_POWER_ENTITY: "number.goodwe_ems_power",
        CONF_MIN_SOC_ENTITY: "number.goodwe_depth_of_discharge_on_grid",
    }
    fake_hass.states.set("select.goodwe_ems_mode", "auto", {"options": ["auto", "charge_bat", "discharge_bat", "bat_standby"]})
    fake_hass.states.set("number.goodwe_ems_power", "0", {"min": 0, "max": 5000, "unit_of_measurement": "W"})
    fake_hass.states.set("number.goodwe_depth_of_discharge_on_grid", "80", {"min": 10, "max": 90, "unit_of_measurement": "%"})
    c_gw = _make_coordinator(fake_hass, gw_cfg)
    capture_inverter_baseline(c_gw)
    assert c_gw.storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0
    assert c_gw.storage.get_inverter_baseline()["original_work_mode"] == "auto"

    await async_execute_inverter_intent(
        c_gw, InverterIntent(intent=InverterIntentType.HOLD_BATTERY, target_soc_pct=60.0)
    )
    assert float(fake_hass.states.get("number.goodwe_depth_of_discharge_on_grid").state) == 40.0

    # Offline DoD entity blocks restore clearance
    fake_hass.states.set("number.goodwe_depth_of_discharge_on_grid", "unavailable", {"min": 10, "max": 90})
    res_gw_fail = await async_restore_inverter_baseline(
        c_gw, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_gw_fail is not None and res_gw_fail.applied is False
    assert c_gw.storage.get_inverter_baseline()["original_min_soc_pct"] == 20.0

    # Online again -> restores DoD=80% (Min SoC 20%) & clears cleanly
    fake_hass.states.set("number.goodwe_depth_of_discharge_on_grid", "40", {"min": 10, "max": 90, "unit_of_measurement": "%"})
    res_gw_ok = await async_restore_inverter_baseline(
        c_gw, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_gw_ok is not None and res_gw_ok.applied is True
    assert float(fake_hass.states.get("number.goodwe_depth_of_discharge_on_grid").state) == 80.0
    assert c_gw.storage.get_inverter_baseline()["original_min_soc_pct"] is None

    # 2. Sigenergy captures CONF_SIGEN_EMS_MODE_ENTITY and verifies restore
    sg_cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_SIGENERGY,
        CONF_SIGEN_EMS_MODE_ENTITY: "select.sigen_remote_ems_mode",
        CONF_MIN_SOC_ENTITY: "number.sigen_min_soc",
    }
    fake_hass.states.set("select.sigen_remote_ems_mode", "Maximum Self Consumption", {"options": ["Maximum Self Consumption", "Command Charging (Grid First)", "Command Discharging (ESS First)"]})
    fake_hass.states.set("number.sigen_min_soc", "15", {"min": 5, "max": 95, "unit_of_measurement": "%"})
    c_sg = _make_coordinator(fake_hass, sg_cfg)
    capture_inverter_baseline(c_sg)
    assert c_sg.storage.get_inverter_baseline()["original_work_mode"] == "Maximum Self Consumption"
    await async_execute_inverter_intent(
        c_sg, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.0, target_soc_pct=80.0)
    )
    res_sg = await async_restore_inverter_baseline(
        c_sg, reason="Unload", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_sg is not None and res_sg.applied is True
    assert fake_hass.states.get("select.sigen_remote_ems_mode").state == "Maximum Self Consumption"
    assert float(fake_hass.states.get("number.sigen_min_soc").state) == 15.0
    assert c_sg.storage.get_inverter_baseline()["original_work_mode"] is None

    # 3. Anker SOLIX verifies restore & rejects offline setpoint
    ak_cfg = {
        CONF_INVERTER_BACKEND: INVERTER_BACKEND_ANKER_SOLIX,
        CONF_WORK_MODE_ENTITY: "select.anker_mode",
        CONF_ANKER_POWER_DIRECTION_ENTITY: "select.anker_dir",
        CONF_ANKER_POWER_SETPOINT_ENTITY: "number.anker_sp",
        CONF_MIN_SOC_ENTITY: "number.anker_soc_min",
    }
    fake_hass.states.set("select.anker_mode", "Self-Consumption", {"options": ["Self-Consumption", "Third-Party Controlled", "Backup"]})
    fake_hass.states.set("select.anker_dir", "Standby", {"options": ["Standby", "Charge", "Discharge"]})
    fake_hass.states.set("number.anker_sp", "0", {"min": -3600, "max": 3600, "unit_of_measurement": "W"})
    fake_hass.states.set("number.anker_soc_min", "10", {"min": 5, "max": 95, "unit_of_measurement": "%"})
    c_ak = _make_coordinator(fake_hass, ak_cfg)
    capture_inverter_baseline(c_ak)
    await async_execute_inverter_intent(
        c_ak, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=2.0, target_soc_pct=50.0)
    )
    fake_hass.states.set("number.anker_sp", "unavailable", {"min": -3600, "max": 3600, "unit_of_measurement": "W"})
    res_ak_fail = await async_restore_inverter_baseline(
        c_ak, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_ak_fail is not None and res_ak_fail.applied is False
    assert c_ak.storage.get_inverter_baseline()["original_min_soc_pct"] == 10.0

    fake_hass.states.set("number.anker_sp", "-2000", {"min": -3600, "max": 3600, "unit_of_measurement": "W"})
    res_ak_ok = await async_restore_inverter_baseline(
        c_ak, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
    )
    assert res_ak_ok is not None and res_ak_ok.applied is True
    assert float(fake_hass.states.get("number.anker_soc_min").state) == 10.0
    assert fake_hass.states.get("select.anker_mode").state == "Self-Consumption"
    assert c_ak.storage.get_inverter_baseline()["original_min_soc_pct"] is None


# =============================================================================
# BETA.66: COUPLED THERMAL + BATTERY CO-OPTIMIZATION, TARIFF GATE & READ-ONLY ADVISOR
# =============================================================================


@pytest.mark.asyncio
async def test_beta66_coupled_thermal_coopt_all_topologies_tariff_gate_and_read_only_default(
    fake_hass: Any,
) -> None:
    """Verify Heat-Pump-Only optional tariff skip (keeping forecasting active), all 3 scoring topologies, end-of-horizon thermal bank guard, default Read-Only Advisor safety, and UI overlay."""
    from custom_components.gridiq.config_flow import GridIQConfigFlow
    from custom_components.gridiq.const import (
        CONF_ENABLE_EV,
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_HP_CLIMATE_ENTITY,
        CONF_HP_FLOW_SETPOINT_ENTITY,
        CONF_INDOOR_TEMP,
        CONF_OUTDOOR_TEMP,
        CONF_SKIP_TARIFF_SETUP,
        CONF_TARIFF_CONFIGURED,
        CONF_WEATHER_ENTITY,
        HEATPUMP_BACKEND_GENERIC,
    )
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.thermal_coopt import (
        _compute_thermal_bank_adjustment_gbp,
        async_evaluate_coupled_thermal,
        is_tariff_configured,
        resolve_thermal_topology,
    )
    from custom_components.gridiq.engines.thermal_engine import (
        _fallback_solar_gain,
        async_predict_hp,
        async_run_mpc,
    )
    from custom_components.gridiq.number import active_number_descriptions
    from custom_components.gridiq.switch import active_switch_descriptions

    # 1. Config Flow Heat-Pump-Only with skip_tariff_setup=True sets tariff_configured=False and skips offpeak_periods
    flow = GridIQConfigFlow()
    flow.hass = fake_hass
    flow.async_show_form = lambda **kw: {"type": "form", **kw}
    res_u = await flow.async_step_user(
        {
            CONF_ENABLE_INVERTER_BATTERY: False,
            CONF_ENABLE_SOLAR_PV: False,
            CONF_ENABLE_HEAT_PUMP: True,
            CONF_ENABLE_EV: False,
        }
    )
    assert res_u["step_id"] == "tariffs"
    res_t = await flow.async_step_tariffs(
        {
            CONF_SKIP_TARIFF_SETUP: True,
            "tariff_region": "B",
            "active_tariff_pairing": "octopus_cosy__outgoing_fixed",
        }
    )
    assert res_t["step_id"] == "thermal"
    assert flow._data[CONF_TARIFF_CONFIGURED] is False
    assert flow._data[CONF_SKIP_TARIFF_SETUP] is True

    # 2. Forecasting & learning still run cleanly without a tariff; coupled comparison is gated
    start_dt = datetime.datetime(2026, 12, 28, 12, 0, 0)
    rolling = [
        {
            "datetime": (start_dt + datetime.timedelta(hours=h)).isoformat(),
            "temp_out": 2.0 + 3.0 * (1 if 11 <= (12 + h) % 24 <= 16 else 0),
            "condition": "cloudy",
        }
        for h in range(48)
    ]
    fake_hass.states.set("weather.home", "cloudy", {"temperature": 3.0})
    fake_hass.states.set("sensor.indoor_t", "21.0")
    fake_hass.states.set("sensor.outdoor_t", "3.0")
    fake_hass.states.set("number.hp_flow", "34.0", {"min": 15.0, "max": 60.0})
    fake_hass.states.set("climate.hp_z1", "heat", {"temperature": 21.0, "hvac_modes": ["off", "heat"]})

    orig_call = fake_hass.services.async_call

    async def _wrapped_call(
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        return_response: bool = False,
    ) -> Any:
        if domain == "weather" and service == "get_forecasts":
            return {
                "weather.home": {
                    "forecast": [
                        {"datetime": r["datetime"], "temperature": r["temp_out"], "condition": r["condition"]}
                        for r in rolling
                    ]
                }
            }
        return await orig_call(domain, service, service_data, blocking=blocking, return_response=return_response)

    fake_hass.services.async_call = _wrapped_call

    hp_no_tariff_cfg = {
        CONF_ENABLE_INVERTER_BATTERY: False,
        CONF_ENABLE_SOLAR_PV: False,
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_SKIP_TARIFF_SETUP: True,
        CONF_TARIFF_CONFIGURED: False,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_z1",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.hp_flow",
        CONF_INDOOR_TEMP: "sensor.indoor_t",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_t",
        CONF_WEATHER_ENTITY: "weather.home",
    }
    c_nt = _make_coordinator(fake_hass, hp_no_tariff_cfg)
    assert is_tariff_configured(c_nt) is False
    assert resolve_thermal_topology(c_nt) == "hp_only"
    assert c_nt.controls["coupled_thermal_execute"] is False
    assert any(d.key == "coupled_thermal_execute" for d in active_switch_descriptions(c_nt))
    assert {"coupled_max_boost_c", "coupled_max_coast_c", "coupled_min_saving_gbp"}.issubset(
        {d.key for d in active_number_descriptions(c_nt)}
    )

    await async_predict_hp(c_nt)
    assert c_nt.data["predicted_hp_kwh"] > 0.0
    assert c_nt.data["coupled_thermal"]["tariff_configured"] is False
    assert c_nt.data["coupled_thermal"]["available"] is False

    # 3. End-of-horizon thermal bank adjustment penalizes coasting down at hour 48
    adj_cold = _compute_thermal_bank_adjustment_gbp(
        t_standard=21.0, end_temp_c=20.0, c_wh=35000.0, avg_cop=3.5, imp_48=[25.0] * 48
    )
    adj_warm = _compute_thermal_bank_adjustment_gbp(
        t_standard=21.0, end_temp_c=22.0, c_wh=35000.0, avg_cop=3.5, imp_48=[25.0] * 48
    )
    assert adj_cold > 0.0 and adj_warm < 0.0 and abs(adj_cold) > abs(adj_warm)

    # 4. HP-Only topology with Cosy-like 3-dip tariff (15p / 32p / 49p)
    imp_96: list[float] = []
    for s in range(96):
        hr = (s // 2) % 24
        if hr in (4, 5, 6, 13, 14, 15, 22, 23):
            imp_96.append(15.0)
        elif hr in (16, 17, 18):
            imp_96.append(49.0)
        else:
            imp_96.append(32.0)

    fake_rates = types.SimpleNamespace(
        pairing_id="octopus_cosy__outgoing_fixed",
        label="Cosy Octopus Test",
        short_label="Cosy",
        supplier="Octopus Energy",
        region="B",
        import_p=imp_96,
        export_p=[15.0] * 96,
        standing_charge_p=51.0,
        offpeak_mask=[p <= 16.0 for p in imp_96],
        confirmed_import_mask=[True] * 96,
        confirmed_export_mask=[True] * 96,
        import_source="test",
        export_source="test",
        import_is_dynamic=False,
        export_is_dynamic=False,
        supports_smart_slots=False,
        forecast_slots_count=96,
        slot_minutes=30,
    )
    hp_cosy_cfg = dict(hp_no_tariff_cfg)
    hp_cosy_cfg[CONF_SKIP_TARIFF_SETUP] = False
    hp_cosy_cfg[CONF_TARIFF_CONFIGURED] = True
    c_hp = _make_coordinator(fake_hass, hp_cosy_cfg)
    c_hp.data["active_tariff_rates"] = fake_rates
    c_hp.controls["target_temp_day"] = 21.0
    c_hp.controls["target_temp_offpeak"] = 21.0
    c_hp.controls["coupled_min_saving_gbp"] = 0.05

    res_hp = await async_evaluate_coupled_thermal(
        c_hp,
        now=start_dt,
        start_hour_dt=start_dt,
        rolling=rolling,
        master_cache={},
        live_t_in=21.0,
        t_standard=21.0,
        t_offpeak=21.0,
        htc=350.0,
        tau=60.0,
        gamma=330.0,
        curve=0.45,
        summer_cutoff=17.0,
        room_mod="Active",
        hp_max_kw=7.0,
        min_comp_kw=0.4,
        standby_kw=0.02,
        space_cop_trim=1.0,
        profile=get_heatpump_profile("Vaillant aroTHERM plus 7kW"),
        solcast_matrix={},
        fallback_solar_fn=_fallback_solar_gain,
        offpeak_windows=[
            {"start": "04:00", "end": "07:00"},
            {"start": "13:00", "end": "16:00"},
            {"start": "22:00", "end": "00:00"},
        ],
        dhw_hour=-1,
        dhw_elec_kwh=0.0,
        dhw_day2_elec_kwh=0.0,
        dhw_dur_mins=0.0,
    )
    assert res_hp["available"] is True
    assert res_hp["scoring_mode"] == "direct_tariff"
    assert len(res_hp["strategies"]) == 4
    assert res_hp["ledger"]["days_logged"] == 1
    assert any(s["id"] == "gentle_shift" and s["net_48h_gbp"] <= res_hp["strategies"][0]["net_48h_gbp"] for s in res_hp["strategies"])

    # 5. Solar + HP topology uses export opportunity cost scoring
    hp_pv_cfg = dict(hp_cosy_cfg)
    hp_pv_cfg[CONF_ENABLE_SOLAR_PV] = True
    c_pv = _make_coordinator(fake_hass, hp_pv_cfg)
    c_pv.data["active_tariff_rates"] = fake_rates
    assert resolve_thermal_topology(c_pv) == "hp_solar"
    res_pv = await async_evaluate_coupled_thermal(
        c_pv,
        now=start_dt,
        start_hour_dt=start_dt,
        rolling=rolling,
        master_cache={},
        live_t_in=21.0,
        t_standard=21.0,
        t_offpeak=21.0,
        htc=350.0,
        tau=60.0,
        gamma=330.0,
        curve=0.45,
        summer_cutoff=17.0,
        room_mod="Active",
        hp_max_kw=7.0,
        min_comp_kw=0.4,
        standby_kw=0.02,
        space_cop_trim=1.0,
        profile=get_heatpump_profile("Vaillant aroTHERM plus 7kW"),
        solcast_matrix={},
        fallback_solar_fn=_fallback_solar_gain,
        offpeak_windows=[],
        dhw_hour=-1,
        dhw_elec_kwh=0.0,
        dhw_day2_elec_kwh=0.0,
        dhw_dur_mins=0.0,
    )
    assert res_pv["scoring_mode"] == "solar_opportunity_cost"

    # 6. Full Coupled topology (Battery + Solar + HP) runs real DP for every candidate
    full_cfg = dict(hp_pv_cfg)
    full_cfg[CONF_ENABLE_INVERTER_BATTERY] = True
    c_full = _make_coordinator(fake_hass, full_cfg)
    c_full.data["active_tariff_rates"] = fake_rates
    c_full.controls["battery_capacity"] = 13.5
    assert resolve_thermal_topology(c_full) == "hp_solar_battery"
    res_full = await async_evaluate_coupled_thermal(
        c_full,
        now=start_dt,
        start_hour_dt=start_dt,
        rolling=rolling,
        master_cache={},
        live_t_in=21.0,
        t_standard=21.0,
        t_offpeak=21.0,
        htc=350.0,
        tau=60.0,
        gamma=330.0,
        curve=0.45,
        summer_cutoff=17.0,
        room_mod="Active",
        hp_max_kw=7.0,
        min_comp_kw=0.4,
        standby_kw=0.02,
        space_cop_trim=1.0,
        profile=get_heatpump_profile("Vaillant aroTHERM plus 7kW"),
        solcast_matrix={},
        fallback_solar_fn=_fallback_solar_gain,
        offpeak_windows=[{"start": "04:00", "end": "07:00"}, {"start": "13:00", "end": "16:00"}],
        dhw_hour=-1,
        dhw_elec_kwh=0.0,
        dhw_day2_elec_kwh=0.0,
        dhw_dur_mins=0.0,
    )
    assert res_full["scoring_mode"] == "coupled_battery_dp"
    assert all(s["min_soc_pct"] is not None for s in res_full["strategies"])

    # 7. Default Read-Only Advisor safety in async_run_mpc (even with mpc_master_switch=True)
    _install_state_applying_services(fake_hass)
    c_hp.controls["mpc_master_switch"] = True
    c_hp.controls["coupled_thermal_execute"] = False
    c_hp.data["coupled_thermal"] = {
        "tariff_configured": True,
        "active_execute_eligible": True,
        "active_target_c": 21.5,
        "recommended_label": "Gentle Tariff Shift",
        "why": "Saves £0.40/day",
    }
    await async_run_mpc(c_hp)
    assert "Coupled:" not in str(c_hp.data["active_target_attrs"].get("active_mode", ""))

    # Opt-in ON -> applies winning target clamped strictly to Comfort Band
    c_hp.controls["coupled_thermal_execute"] = True
    c_hp.controls["coupled_max_boost_c"] = 0.5
    c_hp.data["coupled_thermal"]["active_target_c"] = 23.0
    await async_run_mpc(c_hp)
    assert c_hp.data["active_target_attrs"]["active_mode"] == "Coupled: Gentle Tariff Shift"
    assert float(c_hp.data["active_target_temp"]) == 21.5

    # 8. Frontend JS checks: overlay, Configure Tariff link & Controls accordion present
    front_dir = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "frontend"
    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "Electricity Tariff Required" in gt_txt
    assert "/config/integrations/integration/gridiq" in gt_txt
    assert "Coupled Strategy Advisor" in gt_txt
    assert "data-coupled-confirm" in gt_txt
    assert "this._resolveEntityId('coupled_thermal_execute')" in gt_txt


# =============================================================================
# BETA.67: EXACT RC THERMAL STEP (NO DOUBLE-COUNTED HEAT LOSS), NO RUNAWAY BACKUP PENALTY, COMPACT TABLE & DOCS
# =============================================================================


@pytest.mark.asyncio
async def test_beta67_no_double_counted_heat_loss_no_runaway_backup_penalty_and_docs(
    fake_hass: Any,
) -> None:
    """High-thermal-mass homes (HTC 373, Tau 94) must never double-count heat loss or trigger runaway £200+ backup penalties; verify compact table & linked docs images."""
    from custom_components.gridiq.const import (
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_HP_CLIMATE_ENTITY,
        CONF_HP_FLOW_SETPOINT_ENTITY,
        CONF_INDOOR_TEMP,
        CONF_OUTDOOR_TEMP,
        CONF_TARIFF_CONFIGURED,
        CONF_WEATHER_ENTITY,
        HEATPUMP_BACKEND_GENERIC,
    )
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.thermal_coopt import async_evaluate_coupled_thermal
    from custom_components.gridiq.engines.thermal_engine import (
        _fallback_solar_gain,
        async_predict_hp,
    )

    start_dt = datetime.datetime(2026, 12, 28, 16, 0, 0)
    rolling = []
    for h in range(48):
        if h == 0:
            oat = 10.0
        elif h <= 8:
            oat = 10.0 - 7.5 * (h / 8.0)
        elif h <= 16:
            oat = 2.5 + 0.5 * ((h - 8) / 8.0)
        elif h <= 24:
            oat = 3.0 + 2.5 * ((h - 16) / 8.0)
        else:
            oat = 5.0 - 1.0 * ((h - 24) / 24.0)
        rolling.append(
            {
                "datetime": (start_dt + datetime.timedelta(hours=h)).isoformat(),
                "temp_out": round(oat, 1),
                "condition": "cloudy",
            }
        )

    imp_96 = [7.0 if ((s // 2) % 24 < 6) else 27.5 for s in range(96)]
    fake_rates = types.SimpleNamespace(
        pairing_id="octopus_iog__agile_out",
        label="Intelligent Octopus Go + Agile Outgoing",
        short_label="IOG+Agile",
        supplier="Octopus Energy",
        region="B",
        import_p=imp_96,
        export_p=[15.0] * 96,
        standing_charge_p=60.0,
        offpeak_mask=[p <= 8.0 for p in imp_96],
        confirmed_import_mask=[True] * 96,
        confirmed_export_mask=[True] * 96,
        import_source="test",
        export_source="test",
        import_is_dynamic=False,
        export_is_dynamic=True,
        supports_smart_slots=True,
        forecast_slots_count=96,
        slot_minutes=30,
    )

    fake_hass.states.set("weather.home", "cloudy", {"temperature": 10.0})
    fake_hass.states.set("sensor.indoor_t", "21.7")
    fake_hass.states.set("sensor.outdoor_t", "10.0")
    fake_hass.states.set("number.hp_flow", "27.5", {"min": 15.0, "max": 60.0})
    fake_hass.states.set("climate.hp_z1", "heat", {"temperature": 21.0, "hvac_modes": ["off", "heat"]})

    orig_call = fake_hass.services.async_call

    async def _wrapped_call(
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        return_response: bool = False,
    ) -> Any:
        if domain == "weather" and service == "get_forecasts":
            return {
                "weather.home": {
                    "forecast": [
                        {"datetime": r["datetime"], "temperature": r["temp_out"], "condition": r["condition"]}
                        for r in rolling
                    ]
                }
            }
        return await orig_call(domain, service, service_data, blocking=blocking, return_response=return_response)

    fake_hass.services.async_call = _wrapped_call

    cfg = {
        CONF_ENABLE_INVERTER_BATTERY: True,
        CONF_ENABLE_SOLAR_PV: True,
        CONF_ENABLE_HEAT_PUMP: True,
        CONF_TARIFF_CONFIGURED: True,
        CONF_HEATPUMP_BACKEND: HEATPUMP_BACKEND_GENERIC,
        CONF_HP_CLIMATE_ENTITY: "climate.hp_z1",
        CONF_HP_FLOW_SETPOINT_ENTITY: "number.hp_flow",
        CONF_INDOOR_TEMP: "sensor.indoor_t",
        CONF_OUTDOOR_TEMP: "sensor.outdoor_t",
        CONF_WEATHER_ENTITY: "weather.home",
    }
    coord = _make_coordinator(fake_hass, cfg)
    coord.data["active_tariff_rates"] = fake_rates
    coord.storage.data["home_htc"] = 373.0
    coord.storage.data["home_tau"] = 94.0
    coord.storage.data["htc_calibrated"] = True
    coord.controls["battery_capacity"] = 40.0
    coord.controls["target_temp_day"] = 21.0
    coord.controls["target_temp_offpeak"] = 20.0
    coord.controls["hp_heating_curve"] = 0.40

    # 1. Main thermal forecast keeps indoor temp near target instead of sagging to ~17C
    await async_predict_hp(coord)
    hp_rows = coord.data["predicted_hp_attrs"]["hourly_data"]
    assert min(float(r["simulated_t_in"]) for r in hp_rows) >= 20.0

    # 2. Coupled thermal strategy advisor has ZERO runaway backup penalty and realistic costs (< £30)
    res = await async_evaluate_coupled_thermal(
        coord,
        now=start_dt,
        start_hour_dt=start_dt,
        rolling=rolling,
        master_cache={},
        live_t_in=21.7,
        t_standard=21.0,
        t_offpeak=20.0,
        htc=373.0,
        tau=94.0,
        gamma=330.0,
        curve=0.40,
        summer_cutoff=17.0,
        room_mod="Active",
        hp_max_kw=7.0,
        min_comp_kw=0.4,
        standby_kw=0.02,
        space_cop_trim=1.0,
        profile=get_heatpump_profile("Vaillant aroTHERM plus 7kW"),
        solcast_matrix={},
        fallback_solar_fn=_fallback_solar_gain,
        offpeak_windows=[{"start": "23:30", "end": "05:30"}],
        dhw_hour=-1,
        dhw_elec_kwh=0.0,
        dhw_day2_elec_kwh=0.0,
        dhw_dur_mins=0.0,
    )
    assert res["available"] is True
    for s in res["strategies"]:
        assert s["backup_penalty_gbp"] == 0.0
        assert 0.0 < s["net_48h_gbp"] < 30.0
        assert s["min_temp_c"] >= 19.5
        assert s["compared_hours"] == 32.0  # 16:00 Day 1 -> 00:00 Day 3 aligned to DP!

    # 3. Frontend compact 5-column table & breakdown tooltip + docs links verified
    root_dir = Path(__file__).resolve().parents[1]
    gt_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "<th>48h Home Net</th>" in gt_txt
    assert "Temp / Min SoC" in gt_txt
    assert "Thermal bank" in gt_txt

    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    hg_txt = (root_dir / "docs" / "HARDWARE_GUIDE.md").read_text(encoding="utf-8")
    assert "images/kiosk-wallboard.png" in ug_txt and "docs/images/kiosk-wallboard.png" in rm_txt
    assert "images/thermal-learning.png" in ug_txt
    assert "images/commissioning-ev-scorecard.png" in ug_txt
    assert "pytest-374%20passing" in rm_txt
    assert "Anker SOLIX" in rm_txt and "Tesla Wall Connector" in rm_txt and "Live COP" in rm_txt
    assert "## 7. Anker SOLIX" in hg_txt and "## 9. Anker SOLIX" not in hg_txt


# =============================================================================
# BETA.67 CONFIG FLOW HOTFIX: ASYNC_STEP_EV FORM RETURN IN CONFIGFLOW & OPTIONSFLOW
# =============================================================================


@pytest.mark.asyncio
async def test_beta67_config_flow_and_options_ev_step_returns_form_and_no_unreachable_steps(
    fake_hass: Any,
) -> None:
    """Ensure ConfigFlow and OptionsFlow async_step_ev return the EV form (never None), including tariffs->ev with notifications enabled and empty targets, plus thermal->ev and ev_extra."""
    import ast as _ast
    from custom_components.gridiq.config_flow import (
        GridIQConfigFlow,
        GridIQOptionsFlowHandler,
    )
    from custom_components.gridiq.const import (
        CONF_ACTIVE_TARIFF_PAIRING,
        CONF_ENABLE_EV,
        CONF_ENABLE_FLEX_NOTIFICATIONS,
        CONF_ENABLE_HEAT_PUMP,
        CONF_ENABLE_INVERTER_BATTERY,
        CONF_ENABLE_SOLAR_PV,
        CONF_FLEX_NOTIFY_TARGETS,
        CONF_MARKET_REGION,
        CONF_TARIFF_REGION,
        MARKET_REGION_UK,
    )

    # 1. Static check: every async_step_* method ends with return and has no dead code after top-level return
    cf_path = Path(__file__).resolve().parents[1] / "custom_components" / "gridiq" / "config_flow.py"
    cf_tree = _ast.parse(cf_path.read_text(encoding="utf-8"))
    for node in cf_tree.body:
        if isinstance(node, _ast.ClassDef):
            for method in node.body:
                if isinstance(method, (_ast.AsyncFunctionDef, _ast.FunctionDef)) and method.name.startswith("async_step_"):
                    assert isinstance(method.body[-1], _ast.Return), f"{node.name}.{method.name} missing trailing return"
                    assert not any(isinstance(st, _ast.Return) for st in method.body[:-1]), (
                        f"{node.name}.{method.name} has unreachable code after return"
                    )

    # 2. ConfigFlow: Inverter + Solar + EV (no HP), notifications ON with empty targets -> advances to EV form
    flow = GridIQConfigFlow()
    flow.hass = fake_hass
    flow.async_show_form = lambda **kw: {"type": "form", **kw}
    flow.async_create_entry = lambda **kw: {"type": "create_entry", **kw}
    flow._data = {
        CONF_ENABLE_INVERTER_BATTERY: True,
        CONF_ENABLE_SOLAR_PV: True,
        CONF_ENABLE_HEAT_PUMP: False,
        CONF_ENABLE_EV: True,
        CONF_MARKET_REGION: MARKET_REGION_UK,
        CONF_TARIFF_REGION: "C",
        CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
        CONF_ENABLE_FLEX_NOTIFICATIONS: True,
    }
    res_ev = await flow.async_step_tariffs(
        {
            CONF_MARKET_REGION: MARKET_REGION_UK,
            CONF_TARIFF_REGION: "C",
            CONF_ACTIVE_TARIFF_PAIRING: "edf_goelectric__export_12m",
            CONF_ENABLE_FLEX_NOTIFICATIONS: True,
            CONF_FLEX_NOTIFY_TARGETS: [],
        }
    )
    assert isinstance(res_ev, dict) and res_ev["type"] == "form" and res_ev["step_id"] == "ev"
    assert "ev_hint" in res_ev["description_placeholders"]

    # 3. ConfigFlow: Thermal -> EV handoff when both HP and EV are enabled
    flow_both = GridIQConfigFlow()
    flow_both.hass = fake_hass
    flow_both.async_show_form = lambda **kw: {"type": "form", **kw}
    flow_both.async_create_entry = lambda **kw: {"type": "create_entry", **kw}
    flow_both._data = {CONF_ENABLE_HEAT_PUMP: True, CONF_ENABLE_EV: True}
    res_th_ev = await flow_both.async_step_thermal({"heatpump_backend": "generic_ha"})
    assert isinstance(res_th_ev, dict) and res_th_ev["type"] == "form" and res_th_ev["step_id"] == "ev"

    # 4. ConfigFlow: ev_extra form still works cleanly
    res_extra = await flow.async_step_ev_extra(None)
    assert isinstance(res_extra, dict) and res_extra["type"] == "form" and res_extra["step_id"] == "ev_extra"

    # 5. OptionsFlow: async_step_ev(None) & async_step_ev_extra(None) return their forms cleanly
    opt = GridIQOptionsFlowHandler()
    opt.hass = fake_hass
    opt.config_entry = ConfigEntry(entry_id="opt_ev_test", data=dict(flow._data), options={})
    opt.async_show_form = lambda **kw: {"type": "form", **kw}
    res_opt_ev = await opt.async_step_ev(None)
    assert isinstance(res_opt_ev, dict) and res_opt_ev["type"] == "form" and res_opt_ev["step_id"] == "ev"
    res_opt_extra = await opt.async_step_ev_extra(None)
    assert isinstance(res_opt_extra, dict) and res_opt_extra["type"] == "form" and res_opt_extra["step_id"] == "ev_extra"


# =============================================================================
# BETA.69: COMMUNITY DASHBOARD & SECTION STRATEGIES, FOLD 7 PORTRAIT FIX & DOCS
# =============================================================================


def test_beta69_custom_strategies_fold7_portrait_and_docs() -> None:
    """Verify Community Dashboard Strategy (gridiq:logo + checkbox editor), 3 Section Strategies, preserved customCards, Fold 7 portrait Boxed layout, coupled_* WS mappings, and all 44 docs images linked."""
    import re as _re

    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    # 1. gridiq-strategies.js defines dashboard + 3 section strategies, gridiq:logo, checkbox editors & HTML escaping
    strat_txt = (front_dir / "gridiq-strategies.js").read_text(encoding="utf-8")
    assert "export function registerGridIQStrategies()" in strat_txt
    assert "strategyType: 'dashboard'" in strat_txt
    assert "strategyType: 'section'" in strat_txt
    assert "icon: 'gridiq:logo'" in strat_txt
    assert "ll-strategy-dashboard-gridiq" in strat_txt
    assert "gridiq-dashboard-strategy-editor" in strat_txt
    assert "gridiq-section-strategy-editor" in strat_txt
    for s_type in ("gridiq-energy-quick", "gridiq-thermal-quick", "gridiq-ev-quick"):
        assert f"ll-strategy-section-{s_type}" in strat_txt
        assert f"type: '{s_type}'" in strat_txt
    assert "static getCreateSuggestions(" in strat_txt
    assert "static getStubConfig(" in strat_txt
    assert "static getConfigElement(" in strat_txt
    assert "_escHtml(" in strat_txt
    assert "config-changed" in strat_txt
    assert "include_thermal" in strat_txt and "include_ev" in strat_txt and "include_kiosk" in strat_txt and "include_glance" in strat_txt

    # 2. Loader registers gridiq-strategies.js without removing any of the 11 existing customCards
    gc_txt = (front_dir / "gridiq-card.js").read_text(encoding="utf-8")
    assert "['gridiq-strategies.js', 'registerGridIQStrategies']" in gc_txt
    assert "type: 'gridiq-card'" in gc_txt
    assert "type: 'gridiq-thermal-card'" in gc_txt
    assert "type: 'gridiq-ev-card'" in gc_txt
    assert "type: 'gridiq-kiosk-all-card'" in gc_txt

    # 3. EV card exposes getGridOptions() matching Energy & Thermal cards
    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "getGridOptions()" in ev_txt

    # 4. Fold 7 portrait fix present in gridiq-energy-card.js
    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "this._cardWidthPx = 0;" in ge_txt
    assert "const autoBoxedTablet = !this._kioskMulti && this._cardWidthPx >= 640;" in ge_txt
    assert "max-height: min(360px, 42dvh);" in ge_txt
    assert "max-height: min(440px, 48dvh);" in ge_txt
    assert "env(safe-area-inset-bottom, 0px)" in ge_txt

    # 5. __init__.py exposes coupled_* keys inside _NATIVE_KEY_TO_CARD_KEY
    init_txt = (root_dir / "custom_components" / "gridiq" / "__init__.py").read_text(encoding="utf-8")
    for ck in ("coupled_thermal_execute", "coupled_max_boost_c", "coupled_max_coast_c", "coupled_min_saving_gbp"):
        assert f'"{ck}": "{ck}"' in init_txt

    # 6. Docs updated & all local images linked
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "pytest-374%20passing" in rm_txt
    assert "Community dashboards" in rm_txt and "Community dashboards" in ug_txt
    assert "Community sections" in rm_txt and "Community sections" in ug_txt
    assert "640–859 px" in rm_txt and "640–859 px" in ug_txt
    assert "coupled-thermal-controls.png" in rm_txt and "coupled-thermal-controls.png" in ug_txt

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for doc_name in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / doc_name).read_text(encoding="utf-8")
        for r in _re.findall(r'!\[[^\]]*\]\(([^)]+)\)', dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs, f"Unlinked={all_imgs - refs}, Missing={refs - all_imgs}"


# =============================================================================
# BETA.70: DASHBOARD THEME PICKER, INTERACTIVE ALL-IN-ONE 3-COL BOARD & LIGHT STRIP
# =============================================================================


def test_beta70_dashboard_theme_and_interactive_all_board() -> None:
    """Verify Dashboard Theme selector (applying view.theme from hass.themes.themes), interactive custom:gridiq-all-card (no kiosk hide), force_visual_layout, and Light Theme daily strip variables."""
    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    strat_txt = (front_dir / "gridiq-strategies.js").read_text(encoding="utf-8")
    assert 'data-k="theme"' in strat_txt
    assert "this._hass.themes.themes" in strat_txt
    assert "include_all_board" in strat_txt
    assert "custom:gridiq-all-card" in strat_txt
    assert "v.theme = theme;" in strat_txt

    gk_txt = (front_dir / "gridiq-kiosk-card.js").read_text(encoding="utf-8")
    assert "customElements.define('gridiq-all-card', GridIQAllBoardCard)" in gk_txt
    assert "kiosk_mode: false" in gk_txt
    assert "force_visual_layout: true" in gk_txt
    assert "gridiq-kiosk-all-card" in gk_txt  # headerless kiosk card preserved

    gc_txt = (front_dir / "gridiq-card.js").read_text(encoding="utf-8")
    assert "type: 'gridiq-all-card'" in gc_txt

    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "config.force_visual_layout" in ge_txt
    assert ".gvis-strip, .gvis-daily-strip" in ge_txt
    assert ".gvis-compact-hero { background: var(--giq-surf-1);" in ge_txt

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    ug_txt = (root_dir / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "pytest-374%20passing" in rm_txt
    assert "Google Dark Theme" in rm_txt and "Google Dark Theme" in ug_txt
    assert "custom:gridiq-all-card" in ug_txt

    # Tab reordering (view_order), ↑/↓ controls, and no duplicate const/let declarations in generate()/_render()
    assert "DEFAULT_VIEW_ORDER" in strat_txt
    assert "_normalizeViewOrder" in strat_txt
    assert "data-move-up=" in strat_txt and "data-move-down=" in strat_txt
    assert "data-reset-order=" in strat_txt
    assert "viewsById" in strat_txt
    assert strat_txt.count("const incAllBoard =") == 1, "Duplicate const incAllBoard in gridiq-strategies.js"
    assert strat_txt.count("const theme =") == 1, "theme must be declared inside generate()"
    assert "view_order" in strat_txt
    assert "↑ / ↓" in rm_txt and "↑ / ↓" in ug_txt


# =============================================================================
# BETA.71: EV STAGE HEIGHT CAPS & FOLD 7 COVER / MOBILE RESPONSIVE POLISH
# =============================================================================


def test_beta71_ev_stage_caps_and_mobile_fold7_fixes() -> None:
    """Verify EV & Thermal 3D stage height caps (wide & stacked/All-in-One), clean SHADOW MODE badge, multi-line Brain headline, wrapped node sublabels, compact Agenda table at <=480px, and 360px tab fit."""
    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert ".evis-grid { display:grid; grid-template-columns:230px minmax(0,1fr) 230px; gap:10px; align-items:center; }" in ev_txt
    assert "calc(min(430px, 46dvh) * 1.3333)" in ev_txt
    assert ".evis-mode-stacked .evis-stage-inner" in ev_txt
    assert "calc(min(270px, 29dvh) * 1.3333)" in ev_txt

    th_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "calc(min(460px, 50dvh) * 1.3333)" in th_txt
    assert ".tvis-mode-stacked .tvis-stage-inner" in th_txt

    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "brainTag = 'SHADOW MODE';" in ge_txt
    assert "-webkit-line-clamp: 3;" in ge_txt
    assert "white-space: normal; overflow-wrap: break-word; text-align: center; max-width: 100%;" in ge_txt
    assert "max-width: 118px;" in ge_txt
    assert "left:76%;top:22%;" in ge_txt

    gb_txt = (front_dir / "gridiq-base.js").read_text(encoding="utf-8")
    assert "@container (max-width: 480px)" in gb_txt
    assert ".agenda-table .badge svg { display: none; }" in gb_txt
    assert "flex: 1 1 auto; min-width: 0;" in gb_txt
    assert "@container (max-width: 390px)" in gb_txt

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert "pytest-374%20passing" in rm_txt


# =============================================================================
# BETA.72: MULTI-PANEL 3D STAGE ALIGNMENT, SEAMLESS VIGNETTES & UNIFORM ZOOM
# =============================================================================


def test_beta72_stage_alignment_vignettes_and_uniform_zoom() -> None:
    """Verify synchronized --giq-multi-stage-h / --giq-multi-strip-h on All-in-One & Wall Tablet, seamless Thermal (#0c0f16) & EV (#060a0f) corner bg + vignettes, uniform zoom, and Wall Tablet specificity."""
    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    gk_txt = (front_dir / "gridiq-kiosk-card.js").read_text(encoding="utf-8")
    assert "--giq-multi-stage-h: min(280px, 30dvh);" in gk_txt
    assert gk_txt.count("--giq-multi-strip-h: 46px;") == 2
    assert "kiosk_multi: isMulti," in gk_txt

    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert ".card.gvis-kiosk-multi .gvis-daily-strip" in ge_txt
    assert ".card.gvis-kiosk-multi:not(.gvis-kiosk) .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-stage" in ge_txt
    assert ".card.gvis-kiosk.gvis-kiosk-multi .gvis-root .gvis-stage" in ge_txt

    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "background:#0c0f16;" in gt_txt
    assert 'class="tvis-vignette"' in gt_txt
    assert "transform:scale(1.24) translate(0%, -4.5%);" in gt_txt
    assert "tvis-multi" in gt_txt

    ev_txt = (front_dir / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "background:#060a0f;" in ev_txt
    assert 'class="evis-vignette"' in ev_txt
    assert "transform:scale(1.04) translate(0%, -0.5%);" in ev_txt
    assert "evis-multi" in ev_txt

    # M1 monogram card badges (EN / HP / EV) & unified Option A custom icons (incl. fixed EV cutout)
    assert '<div class="brand-badge">EN</div>' in ge_txt
    assert '<div class="brand-badge brand-badge-thermal">HP</div>' in gt_txt
    assert '<div class="brand-badge brand-badge-ev">EV</div>' in ev_txt

    gc_txt = (front_dir / "gridiq-card.js").read_text(encoding="utf-8")
    for icon_name in ("logo", "energy", "thermal", "ev", "all", "kiosk", "glance", "bolt"):
        assert f"  {icon_name}:" in gc_txt, f"Missing {icon_name} in GRIDIQ_CUSTOM_ICONS"
        assert f"name: '{icon_name}'" in gc_txt, f"Missing {icon_name} in getIconList"

    gs_txt = (front_dir / "gridiq-strategies.js").read_text(encoding="utf-8")
    assert "icon: 'gridiq:logo'" in gs_txt
    for used_ic in ("gridiq:energy", "gridiq:thermal", "gridiq:ev", "gridiq:all", "gridiq:kiosk", "gridiq:glance"):
        assert used_ic in gs_txt, f"Missing {used_ic} in gridiq-strategies.js"
    assert "gridiq:bolt" not in gs_txt
    assert "mdi:view-column-outline" not in gs_txt
    assert "mdi:tablet-dashboard" not in gs_txt
    assert "mdi:view-dashboard-outline" not in gs_txt

    gb_txt = (front_dir / "gridiq-base.js").read_text(encoding="utf-8")
    assert "letter-spacing: -0.3px;" in gb_txt

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert "pytest-374%20passing" in rm_txt


# =============================================================================
# BETA.73: V0.7.7 RESTORE SAFETY PORT, ANKER SPLIT SENSORS, FRONTEND SIGN & SIMPLE CARD
# =============================================================================


def _b73_install_delayed_services(
    hass: Any, *, apply_on_poll: int = 2
) -> tuple[list[tuple[str, str, dict[str, Any]]], list[dict[str, Any]]]:
    pending: list[dict[str, Any]] = []
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def _record(domain: str, service: str, data: dict[str, Any]) -> None:
        calls.append((domain, service, dict(data)))
        pending.append({"domain": domain, "service": service, "data": dict(data), "remaining": apply_on_poll})

    hass.services.on_call = _record
    return calls, pending


def _b73_flush_pending(hass: Any, pending: list[dict[str, Any]]) -> None:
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
async def test_beta73_victron_gx_delayed_readback_settles_cleanly(fake_hass: Any) -> None:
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
    fake_hass.states.set("select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]})
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_last_written("min_soc") == 100.0

    _calls, pending = _b73_install_delayed_services(fake_hass, apply_on_poll=2)
    scheduled: list[Any] = []
    orig_sleep, orig_cl, orig_to, orig_p = disp_mod.asyncio.sleep, disp_mod.async_call_later, disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _b73_flush_pending(fake_hass, pending)

    disp_mod.asyncio.sleep = _fast_sleep
    disp_mod.async_call_later = lambda _h, _d, cb: (scheduled.append(cb) or (lambda: None))
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    disp_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)
    finally:
        disp_mod.asyncio.sleep, disp_mod.async_call_later, disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod._RESTORE_VERIFY_POLL_SEC = orig_sleep, orig_cl, orig_to, orig_p

    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert coord.storage.get_inverter_baseline()["restore_pending"] is False
    assert coord._kill_switch_parked is True
    assert scheduled == []


@pytest.mark.asyncio
async def test_beta73_victron_modbus_delayed_2901_readback_settles_cleanly(fake_hass: Any) -> None:
    """Victron Modbus 15s-polled sensor 2901 updating after write settles cleanly."""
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
            fake_hass.states.set("sensor.victron_ess_min_soc", str(data["value"] / 10.0), {"unit_of_measurement": "%"})

    fake_hass.services.on_call = _apply_now
    await async_execute_inverter_intent(
        coord, InverterIntent(intent=InverterIntentType.FORCE_CHARGE, target_power_kw=3.0, target_soc_pct=100.0)
    )
    assert coord.storage.get_inverter_last_written("min_soc") == 100.0

    _calls, pending = _b73_install_delayed_services(fake_hass, apply_on_poll=2)
    orig_sleep, orig_to, orig_p = disp_mod.asyncio.sleep, disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _b73_flush_pending(fake_hass, pending)

    disp_mod.asyncio.sleep = _fast_sleep
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    disp_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        res = await async_restore_inverter_baseline(
            coord, reason="Stop", clear_baseline=True, only_modified=True, schedule_retry=False
        )
    finally:
        disp_mod.asyncio.sleep, disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod._RESTORE_VERIFY_POLL_SEC = orig_sleep, orig_to, orig_p

    assert res is not None and res.applied is True
    assert float(fake_hass.states.get("sensor.victron_ess_min_soc").state) == 25.0
    assert coord.storage.get_inverter_baseline()["original_min_soc_pct"] is None


@pytest.mark.asyncio
async def test_beta73_unload_timeout_then_user_50_pct_preserved_on_removal_and_reenable(fake_hass: Any) -> None:
    """Unload timeout followed by user setting 50% never reverts to 20% on removal or Auto re-enable."""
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
    fake_hass.states.set("select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]})
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)
    coord1.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord1)

    _b73_install_delayed_services(fake_hass, apply_on_poll=99)
    orig_to = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    try:
        await coord1.async_restore_hardware_on_unload(is_removal=False)
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_to

    fake_hass.states.set("number.gx_min_soc", "50", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.services.calls.clear()

    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    await coord2.async_restore_hardware_on_unload(is_removal=True)
    assert [c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.gx_min_soc"] == []
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 50.0

    storage2 = GridIQStorage(fake_hass)
    _install_state_applying_services(fake_hass)
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    c_a = _make_coordinator(fake_hass, cfg, storage=storage2)
    c_a.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(c_a)
    _b73_install_delayed_services(fake_hass, apply_on_poll=99)
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    try:
        await c_a.async_restore_hardware_on_unload(is_removal=False)
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = orig_to

    fake_hass.states.set("number.gx_min_soc", "50", {"min": 10, "max": 100})
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    _install_state_applying_services(fake_hass)
    c_b = _make_coordinator(fake_hass, cfg, storage=storage2)
    c_b.controls["dispatcher_enable"] = True
    c_b.controls["ess_mode"] = "Auto"
    await async_execute_dispatch(c_b)
    assert c_b.storage.get_inverter_baseline()["original_min_soc_pct"] == 50.0


@pytest.mark.asyncio
async def test_beta73_stop_retry_preserves_80_pct_storm_reserve_and_manual_select_cancels_retry(fake_hass: Any) -> None:
    """Stop retry leaves external 80% reserve alone; async_write_manual_min_soc clears min_soc & cancels retry."""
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
    fake_hass.states.set("select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]})
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)

    _b73_install_delayed_services(fake_hass, apply_on_poll=99)
    orig_to, orig_cl = disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod.async_call_later
    disp_mod._RESTORE_VERIFY_TIMEOUT_SEC = 0.0
    disp_mod.async_call_later = lambda _h, _d, _cb: (lambda: None)
    try:
        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)
        fake_hass.states.set("number.gx_min_soc", "80", {"min": 10, "max": 100})
        fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
        fake_hass.services.calls.clear()
        await async_execute_dispatch(coord)
        assert [c for c in fake_hass.services.calls if c[2].get("entity_id") == "number.gx_min_soc"] == []
        assert float(fake_hass.states.get("number.gx_min_soc").state) == 80.0
    finally:
        disp_mod._RESTORE_VERIFY_TIMEOUT_SEC, disp_mod.async_call_later = orig_to, orig_cl

    _install_state_applying_services(fake_hass)
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    coord2 = _make_coordinator(fake_hass, cfg)
    coord2.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord2)
    fake_hass.states.set("number.gx_grid_setpoint", "0", {"min": -32000, "max": 32000})
    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})

    cancelled = []
    disp_mod.async_call_later = lambda _h, _d, _cb: (lambda: cancelled.append(True))
    try:
        coord2.controls["dispatcher_enable"] = False
        coord2.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord2)
        assert coord2.storage.get_modified_inverter_fields() == {"min_soc"}
        _install_state_applying_services(fake_hass)
        fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
        await async_write_manual_min_soc(coord2, 80.0)
        assert float(fake_hass.states.get("number.gx_min_soc").state) == 80.0
        assert coord2.storage.get_inverter_baseline()["restore_pending"] is False
        assert coord2.storage.get_modified_inverter_fields() == set()
        assert len(cancelled) == 1
    finally:
        disp_mod.async_call_later = orig_cl


@pytest.mark.asyncio
async def test_beta73_offline_inverter_still_at_last_written_rewrites_original(fake_hass: Any) -> None:
    """Offline entity is NOT mistaken for a user edit; returning at 100% rewrites original 20%."""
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
    fake_hass.states.set("select.gx_vebus_mode", "on", {"options": ["on", "off", "charger_only", "inverter_only"]})
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(fake_hass, cfg)
    coord.controls["ess_mode"] = "Force Charge"
    await async_execute_dispatch(coord)
    fake_hass.states.set("number.gx_min_soc", "unavailable", {"min": 10, "max": 100})
    coord.controls["dispatcher_enable"] = False
    coord.controls["ess_mode"] = "Stop"
    await async_execute_dispatch(coord)
    assert coord.storage.get_inverter_baseline()["restore_pending"] is True

    fake_hass.states.set("number.gx_min_soc", "100", {"min": 10, "max": 100})
    await async_execute_dispatch(coord)
    assert float(fake_hass.states.get("number.gx_min_soc").state) == 20.0
    assert coord.storage.get_inverter_baseline()["restore_pending"] is False


@pytest.mark.asyncio
async def test_beta73_heat_pump_delayed_handback_no_dangling_timer_and_tight_tol(fake_hass: Any) -> None:
    """HP handback settles delayed readback, schedules no unload timer, preserves user edit, and catches 0.5°C delta."""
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
    fake_hass.states.set("climate.hp_zone1", "heat", {"temperature": 20.5, "hvac_modes": ["off", "heat"], "min_temp": 5.0, "max_temp": 30.0})
    fake_hass.states.set("number.hp_flow_target", "34.0", {"min": 15.0, "max": 60.0})
    _install_state_applying_services(fake_hass)

    storage = GridIQStorage(fake_hass)
    coord = _make_coordinator(fake_hass, cfg, storage=storage)
    coord.controls["mpc_master_switch"] = True
    await async_run_mpc(coord)

    _calls, pending = _b73_install_delayed_services(fake_hass, apply_on_poll=2)
    timers: list[Any] = []
    orig_sleep, orig_cl, orig_to, orig_p = th_mod.asyncio.sleep, th_mod.async_call_later, th_mod._RESTORE_VERIFY_TIMEOUT_SEC, th_mod._RESTORE_VERIFY_POLL_SEC

    async def _fast_sleep(_sec: float) -> None:
        _b73_flush_pending(fake_hass, pending)

    th_mod.asyncio.sleep = _fast_sleep
    th_mod.async_call_later = lambda _h, _d, cb: (timers.append(cb) or (lambda: None))
    th_mod._RESTORE_VERIFY_TIMEOUT_SEC = 5.0
    th_mod._RESTORE_VERIFY_POLL_SEC = 0.1
    try:
        await coord.async_restore_hardware_on_unload(is_removal=False)
    finally:
        th_mod.asyncio.sleep, th_mod.async_call_later, th_mod._RESTORE_VERIFY_TIMEOUT_SEC, th_mod._RESTORE_VERIFY_POLL_SEC = orig_sleep, orig_cl, orig_to, orig_p

    assert float(fake_hass.states.get("number.hp_flow_target").state) == 34.0
    assert storage.get_heatpump_baseline()["handback_pending"] is False
    assert timers == []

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

    fake_hass.states.set("number.hp_flow_target", "40.0", {"min": 15.0, "max": 60.0})
    fake_hass.services.calls.clear()
    await async_handback_mpc(coord, schedule_retry=False)
    assert fake_hass.services.calls == []
    assert float(fake_hass.states.get("number.hp_flow_target").state) == 40.0
    assert storage.get_heatpump_baseline()["handback_pending"] is False


@pytest.mark.asyncio
async def test_beta73_solax_mode1_and_sofar_passive_ignore_unwritten_limits(fake_hass: Any) -> None:
    """SolaX Mode 1 and Sofar Passive never mark or verify unwritten charge/discharge limits on Stop."""
    from custom_components.gridiq.const import (
        CONF_SOLAX_CONTROL_METHOD,
        CONF_SOLAX_PASSIVE_GRID_ENTITY,
        CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
        CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
        CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
        CONF_SOLAX_RC_DURATION_ENTITY,
        CONF_SOLAX_RC_MODE_ENTITY,
        CONF_SOLAX_RC_POWER_ENTITY,
        CONF_SOLAX_RC_TRIGGER_ENTITY,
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
        assert "charge_limit" not in coord.storage.get_modified_inverter_fields()
        assert "discharge_limit" not in coord.storage.get_modified_inverter_fields()

        fake_hass.states.set("number.solax_chg_limit", "1500", {"unit_of_measurement": "W", "min": 0, "max": 10000})
        fake_hass.states.set("number.solax_dis_limit", "2000", {"unit_of_measurement": "W", "min": 0, "max": 10000})
        coord.controls["dispatcher_enable"] = False
        coord.controls["ess_mode"] = "Stop"
        await async_execute_dispatch(coord)
        assert coord.storage.get_inverter_baseline()["restore_pending"] is False
        assert coord._kill_switch_parked is True
        assert float(fake_hass.states.get("number.solax_chg_limit").state) == 1500.0
        assert float(fake_hass.states.get("number.solax_dis_limit").state) == 2000.0


def test_beta73_anker_official_split_and_community_single_battery_sensors(fake_hass: Any) -> None:
    """Anker adapter discovers split charging/discharging sensors for Official Modbus AND single sensor for Community ha-anker-solix."""
    from custom_components.gridiq.adapters.inverters.anker_solix import AnkerSolixInverterAdapter
    from custom_components.gridiq.config_flow import _validate_inverter_required_fields
    from custom_components.gridiq.const import (
        CONF_BATTERY_CHARGE_POWER,
        CONF_BATTERY_DISCHARGE_POWER,
        CONF_INVERT_BATTERY_POWER,
        INVERTER_BACKEND_ANKER_SOLIX,
        PHASE_SINGLE,
    )

    def _add(eid: str, state: str, platform: str, attrs: dict[str, Any] | None = None) -> None:
        fake_hass.states.set(eid, state, attrs or {})
        fake_hass._entity_registry.entities[eid] = RegistryEntry(
            entity_id=eid, platform=platform, unique_id=eid,
            original_name=eid.split(".")[1], name=eid.split(".")[1],
            original_device_class=(attrs or {}).get("device_class"),
            unit_of_measurement=(attrs or {}).get("unit_of_measurement"),
        )

    _add("sensor.anker_battery_soc", "58", "anker_solix_official", {"device_class": "battery", "unit_of_measurement": "%"})
    _add("sensor.anker_battery_charging_power", "0", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_battery_discharging_power", "1850", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_solar_power", "0", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_grid_power", "50", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})
    _add("sensor.anker_home_load", "1900", "anker_solix_official", {"device_class": "power", "unit_of_measurement": "W"})

    inv = AnkerSolixInverterAdapter()
    disc = inv.discover(fake_hass)
    assert disc[CONF_BATTERY_CHARGE_POWER] == "sensor.anker_battery_charging_power"
    assert disc[CONF_BATTERY_DISCHARGE_POWER] == "sensor.anker_battery_discharging_power"
    assert CONF_BATTERY_POWER not in disc

    tel = inv.read_telemetry(fake_hass, disc)
    assert tel.battery_power_kw == -1.85

    fake_hass.states.set("sensor.anker_battery_charging_power", "2400", {"device_class": "power", "unit_of_measurement": "W"})
    fake_hass.states.set("sensor.anker_battery_discharging_power", "0", {"device_class": "power", "unit_of_measurement": "W"})
    assert inv.read_telemetry(fake_hass, disc).battery_power_kw == 2.4
    assert inv.read_telemetry(fake_hass, {**disc, CONF_INVERT_BATTERY_POWER: True}).battery_power_kw == -2.4

    errs = _validate_inverter_required_fields(
        {
            CONF_BATTERY_SOC: "sensor.anker_battery_soc",
            CONF_BATTERY_CHARGE_POWER: "sensor.anker_battery_charging_power",
            CONF_BATTERY_DISCHARGE_POWER: "sensor.anker_battery_discharging_power",
            CONF_PV_POWER: "sensor.anker_solar_power",
            CONF_PV_DAILY: "sensor.anker_pv_daily",
            CONF_GRID_POWER: "sensor.anker_grid_power",
        },
        INVERTER_BACKEND_ANKER_SOLIX,
        PHASE_SINGLE,
    )
    assert CONF_BATTERY_POWER not in errs

    fake_hass._entity_registry.entities.clear()
    _add("sensor.sb2_battery_soc", "62", "anker_solix", {"device_class": "battery", "unit_of_measurement": "%"})
    _add("sensor.sb2_battery_power", "1200", "anker_solix", {"device_class": "power", "unit_of_measurement": "W"})
    disc_comm = inv.discover(fake_hass)
    assert disc_comm[CONF_BATTERY_POWER] == "sensor.sb2_battery_power"
    assert CONF_BATTERY_CHARGE_POWER not in disc_comm
    assert inv.read_telemetry(fake_hass, {**disc_comm, CONF_INVERT_BATTERY_POWER: True}).battery_power_kw == -1.2


def test_beta73_compact_card_frontend_sign_fix_and_strategy() -> None:
    """Verify _readBatteryPowerKw() used by Energy & Simple cards, gridiq-compact-card defaults, gridiq:simple icon, and Simple strategy tab."""
    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    gb_txt = (front_dir / "gridiq-base.js").read_text(encoding="utf-8")
    assert "_readBatteryPowerKw()" in gb_txt
    assert "battery_charge_power: ''," in gb_txt
    assert "battery_discharge_power: ''," in gb_txt
    assert "invert_battery_power" in gb_txt

    ge_txt = (front_dir / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert ge_txt.count("this._readBatteryPowerKw()") == 3
    assert "this._readKw('battery_power')" not in ge_txt
    assert "'battery_charge_power', 'battery_discharge_power'" in ge_txt

    comp_txt = (front_dir / "gridiq-compact-card.js").read_text(encoding="utf-8")
    assert "customElements.define('gridiq-compact-card', GridIQCompactCard)" in comp_txt
    assert "customElements.define('gridiq-compact-card-editor', GridIQCompactCardEditor)" in comp_txt
    assert "tile_4: 'health'" in comp_txt
    assert "data-gc-confirm=" in comp_txt
    assert "this._formatRateMinor(impP, 1, true)" in comp_txt
    assert "this._readBatteryPowerKw()" in comp_txt
    assert "this._setSwitch" not in comp_txt

    gc_txt = (front_dir / "gridiq-card.js").read_text(encoding="utf-8")
    assert "type: 'gridiq-compact-card'" in gc_txt
    assert "['gridiq-compact-card.js', 'registerCompactCard']" in gc_txt
    assert "  simple:" in gc_txt and "name: 'simple'" in gc_txt

    gs_txt = (front_dir / "gridiq-strategies.js").read_text(encoding="utf-8")
    assert "'simple'" in gs_txt and "include_simple" in gs_txt and "icon: 'gridiq:simple'" in gs_txt
    assert "custom:gridiq-compact-card" in gs_txt

    init_txt = (root_dir / "custom_components" / "gridiq" / "__init__.py").read_text(encoding="utf-8")
    assert '"battery_telemetry":' in init_txt
    assert '"invert_battery_power":' in init_txt


def test_beta73_docs_images_and_badge_match() -> None:
    """Confirm all 44 dev docs images remain linked and README pytest badge equals actual test count."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs, f"Unlinked={all_imgs - refs}, Missing={refs - all_imgs}"

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.74: VAILLANT COOLING EBUS SYNC, DEFROST EXCLUSION, SEPARATE EER & COMPACT CARD FIX
# =============================================================================


@pytest.mark.asyncio
async def test_beta74_ebusd_cooling_settings_and_readonly_poll(fake_hass: Any) -> None:
    """read_ebus_controller_settings ingests Z1CoolingTemp, Hc1MinFlowTempDesired, and YieldCoolDay read-only."""
    from custom_components.gridiq.engines.thermal_engine import (
        _async_maybe_poll_ebusd_cooling_temp,
        read_ebus_controller_settings,
    )
    import datetime as _dt

    fake_hass.states.set("sensor.heating_ebusd_basv_z1coolingtemp", "23")
    fake_hass.states.set("sensor.heating_ebusd_basv_z2coolingtemp", "24")
    fake_hass.states.set("sensor.heating_ebusd_basv_z3coolingtemp", "24")
    fake_hass.states.set("sensor.heating_ebusd_basv_hc1minflowtempdesired", "15")
    fake_hass.states.set("sensor.heating_ebusd_hmux0_yieldcoolday", "0.0")
    fake_hass.states.set("sensor.heating_ebusd_basv_hc1heatcurve", "0.4")

    eb = read_ebus_controller_settings(fake_hass)
    assert eb["cooling_target_c"] == 23.0
    assert eb["min_flow_temp_c"] == 15.0
    assert eb["yield_cool_day_kwh"] == 0.0
    assert eb["heating_curve"] == 0.4

    fake_hass.states.set("sensor.heating_ebusd_basv_z1coolingtemp", "unknown")
    if hasattr(fake_hass.services, "async_register"):
        fake_hass.services.async_register("mqtt", "publish", lambda *_a, **_kw: None)
    coord = _make_coordinator(fake_hass, {"ebusd_prefix": "ebusd"})
    eb_unk = read_ebus_controller_settings(fake_hass)
    assert "cooling_target_c" not in eb_unk
    await _async_maybe_poll_ebusd_cooling_temp(coord, eb_unk, _dt.datetime(2026, 12, 29, 10, 0, 0))
    mqtt_calls = [c[2] for c in fake_hass.services.calls if c[0] == "mqtt" and c[1] == "publish"]
    assert any(c["topic"].endswith("/basv/Z1CoolingTemp/get") for c in mqtt_calls)
    assert not any("/set" in c["topic"] for c in mqtt_calls)


def test_beta74_defrost_excluded_from_both_heating_and_cooling_and_separate_eer(fake_hass: Any) -> None:
    """Defrost never pollutes heating SPF or cooling EER; cooling tracks separate EER with return-flow ΔT."""
    import datetime as _dt
    from custom_components.gridiq.adapters.base import HeatPumpOperatingMode, HeatPumpTelemetry
    from custom_components.gridiq.adapters.heatpumps.vaillant_ebusd import VaillantEBUSDHeatPumpAdapter
    from custom_components.gridiq.const import (
        CONF_HEAT_PUMP_POWER,
        CONF_HP_FLOW_RATE,
        CONF_HP_FLOW_TEMP,
        CONF_HP_OPERATING_STATE,
        CONF_HP_RETURN_TEMP,
    )
    from custom_components.gridiq.engines.heatpump_profiles import get_heatpump_profile
    from custom_components.gridiq.engines.thermal_learner import (
        compute_spf_summary,
        update_passive_thermal_learner,
        validate_energy_balance,
    )

    profile = get_heatpump_profile("Vaillant aroTHERM plus 7kW")

    ok_hd, r_hd, _, _ = validate_energy_balance(
        elec_kw=1.5, thermal_kw=None, flow_temp_c=20.0, return_temp_c=26.0,
        operating_mode=HeatPumpOperatingMode.HEATING, profile=profile, outdoor_temp_c=1.0,
    )
    assert not ok_hd and "defrost" in r_hd

    ok_cd, r_cd, _, _ = validate_energy_balance(
        elec_kw=1.4, thermal_kw=3.0, flow_temp_c=16.0, return_temp_c=20.0,
        operating_mode=HeatPumpOperatingMode.COOLING, profile=profile, outdoor_temp_c=3.0,
    )
    assert not ok_cd and "defrost" in r_cd

    ok_c, r_c, th_c, eer_c = validate_energy_balance(
        elec_kw=1.0, thermal_kw=None, flow_temp_c=16.0, return_temp_c=20.0,
        operating_mode=HeatPumpOperatingMode.COOLING, profile=profile, outdoor_temp_c=28.0,
    )
    assert ok_c and r_c == "estimated_en14511_eer" and th_c > 0 and eer_c is not None

    ok_sd, r_sd, _, _ = validate_energy_balance(
        elec_kw=1.0, thermal_kw=3.5, flow_temp_c=14.0, return_temp_c=19.0,
        operating_mode=HeatPumpOperatingMode.COOLING, profile=profile, outdoor_temp_c=28.0,
        prev_flow_temp_c=21.0,
    )
    assert not ok_sd and "defrost" in r_sd

    ok_inv, r_inv, _, _ = validate_energy_balance(
        elec_kw=1.0, thermal_kw=3.0, flow_temp_c=24.0, return_temp_c=20.0,
        operating_mode=HeatPumpOperatingMode.COOLING, profile=profile, outdoor_temp_c=28.0,
    )
    assert not ok_inv and "cooling" in r_inv

    adapter = VaillantEBUSDHeatPumpAdapter()
    cfg = {
        CONF_HEAT_PUMP_POWER: "sensor.hp_elec",
        CONF_HP_FLOW_TEMP: "sensor.hp_flow",
        CONF_HP_RETURN_TEMP: "sensor.hp_ret",
        CONF_HP_FLOW_RATE: "sensor.hp_rate",
        CONF_HP_OPERATING_STATE: "sensor.hp_state",
        CONF_OUTDOOR_TEMP: "sensor.hp_oat",
        CONF_INDOOR_TEMP: "sensor.hp_in",
    }
    fake_hass.states.set("sensor.hp_elec", "1.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.hp_flow", "16.0")
    fake_hass.states.set("sensor.hp_ret", "20.0")
    fake_hass.states.set("sensor.hp_rate", "860", {"unit_of_measurement": "l/h"})
    fake_hass.states.set("sensor.hp_state", "cooling")
    fake_hass.states.set("sensor.hp_oat", "28.0")
    fake_hass.states.set("sensor.hp_in", "24.0")
    tel_cool = adapter.read_telemetry(fake_hass, cfg)
    assert tel_cool.operating_mode == HeatPumpOperatingMode.COOLING
    assert tel_cool.thermal_output_kw is not None and abs(tel_cool.thermal_output_kw - 4.0) < 0.05
    assert tel_cool.live_cop is not None and abs(tel_cool.live_cop - 4.0) < 0.1

    fake_hass.states.set("sensor.hp_oat", "2.0")
    tel_def = adapter.read_telemetry(fake_hass, cfg)
    assert tel_def.operating_mode == HeatPumpOperatingMode.DEFROST
    assert tel_def.thermal_output_kw is None and tel_def.live_cop is None

    coord = _make_coordinator(fake_hass, cfg)
    t0 = _dt.datetime(2026, 7, 15, 13, 0, 0)
    t1 = _dt.datetime(2026, 7, 15, 13, 30, 0)
    t2 = _dt.datetime(2026, 7, 15, 14, 0, 0)
    update_passive_thermal_learner(
        coord,
        HeatPumpTelemetry(elec_power_kw=1.0, thermal_output_kw=4.0, flow_temp_c=16.0, return_temp_c=20.0, indoor_temp_c=24.0, outdoor_temp_c=29.0, operating_mode=HeatPumpOperatingMode.COOLING),
        profile, now=t0,
    )
    update_passive_thermal_learner(
        coord,
        HeatPumpTelemetry(elec_power_kw=1.0, thermal_output_kw=4.0, flow_temp_c=16.0, return_temp_c=20.0, indoor_temp_c=23.8, outdoor_temp_c=29.5, operating_mode=HeatPumpOperatingMode.COOLING),
        profile, now=t1,
    )
    spf_cool_only = compute_spf_summary(coord, now=t1)
    assert spf_cool_only["today"]["cooling_eer"] == 4.0
    assert spf_cool_only["today"]["spf"] is None
    assert spf_cool_only["today"]["space_spf"] is None

    update_passive_thermal_learner(
        coord,
        HeatPumpTelemetry(elec_power_kw=1.5, thermal_output_kw=None, flow_temp_c=18.0, return_temp_c=25.0, indoor_temp_c=23.5, outdoor_temp_c=2.0, operating_mode=HeatPumpOperatingMode.DEFROST),
        profile, now=t2,
    )
    spf_after_def = compute_spf_summary(coord, now=t2)
    assert spf_after_def["today"]["cooling_eer"] == 4.0
    assert spf_after_def["today"]["spf"] is None


def test_beta74_compact_card_hass_setter_and_thermal_cooling_ui() -> None:
    """Verify gridiq-compact-card defines set hass(hass) and thermal card uses cyan->peach cooling, Live EER, Cooling Room Target/Flow & days_7 fix."""
    root_dir = Path(__file__).resolve().parents[1]
    front_dir = root_dir / "custom_components" / "gridiq" / "frontend"

    gc_txt = (front_dir / "gridiq-compact-card.js").read_text(encoding="utf-8")
    class_idx = gc_txt.index("class GridIQCompactCard extends GridIQBaseElement")
    compact_body = gc_txt[class_idx:]
    assert "set hass(hass)" in compact_body
    assert "this._fetchIntegrationConfig();" in compact_body
    assert "this._fetchAdapterEvents(false, null, 'dispatcher_sensor');" in compact_body

    gt_txt = (front_dir / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert "const flowColor = isCooling ? '#38bdf8' : '#fb923c';" in gt_txt
    assert "const retColor = isCooling ? '#f5a97f' : '#38bdf8';" in gt_txt
    assert "Cooling Room Target (Model)" in gt_txt
    assert "Cooling Flow Temp (Model)" in gt_txt
    assert 'data-slider="target_flow_cooling"' in gt_txt
    assert "ebusCfg.cooling_target_c" in gt_txt
    assert "spf.days_7 && spf.days_7.spf" in gt_txt
    assert "spf.last_7d" not in gt_txt
    assert "COOLING EER (TODAY / 7D / SEASONAL)" in gt_txt
    assert "Live ${isCoolNow ? 'EER' : 'COP'}" in gt_txt

    num_txt = (root_dir / "custom_components" / "gridiq" / "number.py").read_text(encoding="utf-8")
    assert 'key="target_flow_cooling"' in num_txt
    assert 'name="Cooling Room Target Temperature"' in num_txt

    init_txt = (root_dir / "custom_components" / "gridiq" / "__init__.py").read_text(encoding="utf-8")
    assert '"target_flow_cooling": "target_flow_cooling"' in init_txt


def test_beta74_docs_images_and_badge_match() -> None:
    """Confirm all 44 dev docs images remain linked and README pytest badge equals actual test count."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs, f"Unlinked={all_imgs - refs}, Missing={refs - all_imgs}"

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.75: SIGENERGY COMBINED PV DISCOVERY & OPT-IN HIGH-EXPORT SMART-CHARGE PAUSE
# =============================================================================


def test_beta75_sigenergy_prefers_combined_plant_pv_over_sigen_only_and_third_party(fake_hass: Any) -> None:
    """Sigenergy auto-discovery prefers sensor.sigen_plant_pv_power over sigen_pv_power and third_party_pv_power."""
    from custom_components.gridiq.adapters.inverters.sigenergy import SigenergyInverterAdapter

    def _add(eid: str, state: str, attrs: dict[str, Any]) -> None:
        fake_hass.states.set(eid, state, attrs)
        fake_hass._entity_registry.entities[eid] = RegistryEntry(
            entity_id=eid, platform="sigen", unique_id=eid,
            original_name=eid.split(".")[1], name=eid.split(".")[1],
            original_device_class=attrs.get("device_class"),
            unit_of_measurement=attrs.get("unit_of_measurement"),
        )

    _add("sensor.sigen_plant_sigen_pv_power", "2.1", {"device_class": "power", "unit_of_measurement": "kW"})
    _add("sensor.sigen_plant_third_party_pv_power", "1.8", {"device_class": "power", "unit_of_measurement": "kW"})
    _add("sensor.sigen_plant_pv_power", "3.9", {"device_class": "power", "unit_of_measurement": "kW"})
    _add("sensor.sigen_plant_sigen_pv_daily_energy", "8.0", {"device_class": "energy", "unit_of_measurement": "kWh"})
    _add("sensor.sigen_plant_daily_pv_energy", "15.2", {"device_class": "energy", "unit_of_measurement": "kWh"})

    inv = SigenergyInverterAdapter()
    disc = inv.discover(fake_hass)
    assert disc[CONF_PV_POWER] == "sensor.sigen_plant_pv_power"
    assert disc[CONF_PV_DAILY] == "sensor.sigen_plant_daily_pv_energy"

    fake_hass._entity_registry.entities.pop("sensor.sigen_plant_pv_power")
    disc_fb = inv.discover(fake_hass)
    assert disc_fb[CONF_PV_POWER] == "sensor.sigen_plant_sigen_pv_power"


@pytest.mark.asyncio
async def test_beta75_opt_in_pause_supplier_smart_charge_for_high_export_octopus_and_edf(fake_hass: Any) -> None:
    """Opt-in ev_pause_supplier_for_export uses arbitrage_margin & surplus PV, skips handshake, works for EDF (Advisory) & Octopus (active), and restores cleanly."""
    from custom_components.gridiq.const import (
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_POWER,
        CONF_SMART_CHARGE_SWITCH,
        CONF_SMART_SLOT_SENSOR,
        EV_BACKEND_ADVISORY,
        EV_BACKEND_GENERIC,
        EV_CONTROL_SUPPLIER_SMART,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    # 1. Monitor-Only / Advisory mode with Steve Kirtley EDF Energy UK switch
    cfg_edf = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_ADVISORY,
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_SMART_SLOT_SENSOR: "binary_sensor.edfenergy_uk_smart_charging_dispatching",
        CONF_SMART_CHARGE_SWITCH: "switch.edfenergy_uk_smart_charge",
    }
    fake_hass.states.set("sensor.batt_soc", "85")
    fake_hass.states.set("sensor.pv_pwr", "3.8", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.home_pwr", "0.6", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.grid_pwr", "-3.2", {"unit_of_measurement": "kW"})
    fake_hass.states.set("binary_sensor.edfenergy_uk_smart_charging_dispatching", "on", {"planned_dispatches": []})
    fake_hass.states.set("switch.edfenergy_uk_smart_charge", "on")

    def _apply_sw(domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "switch" and data.get("entity_id"):
            fake_hass.states.set(data["entity_id"], "on" if service == "turn_on" else "off")

    fake_hass.services.on_call = _apply_sw

    coord = _make_coordinator(fake_hass, cfg_edf)
    coord.controls["flat_export_price"] = 0.15  # 15p export
    coord.controls["offpeak_buy_price"] = 0.07  # 7p off-peak (hurdle @ 10% margin = 7.7p)
    assert coord.controls["ev_pause_supplier_for_export"] is False

    # Default OFF -> does NOT turn off EDF switch
    await async_run_ev_controller(coord)
    assert fake_hass.states.get("switch.edfenergy_uk_smart_charge").state == "on"
    assert coord.data["ev_status_attrs"]["smart_slot_paused_by_gridiq"] is False

    # Opt-in ON, but NO surplus solar (house load > PV) -> must NOT pause whole-house slot!
    coord.controls["ev_pause_supplier_for_export"] = True
    fake_hass.states.set("sensor.home_pwr", "4.2", {"unit_of_measurement": "kW"})
    await async_run_ev_controller(coord)
    assert fake_hass.states.get("switch.edfenergy_uk_smart_charge").state == "on"

    # Opt-in ON with genuine surplus solar (3.8 kW PV - 0.6 kW house = 3.2 kW surplus) -> pauses EDF switch
    fake_hass.states.set("sensor.home_pwr", "0.6", {"unit_of_measurement": "kW"})
    await async_run_ev_controller(coord)
    assert fake_hass.states.get("switch.edfenergy_uk_smart_charge").state == "off"
    assert coord.data["ev_status_attrs"]["smart_slot_paused_by_gridiq"] is True
    assert coord.data["ev_status_attrs"]["smart_slot_pause_reason"] == "solar_export"
    assert "Export Priority" in coord.data["ev_status"]

    # Cloud / evening drop -> restores EDF switch back ON
    fake_hass.states.set("sensor.pv_pwr", "0.1", {"unit_of_measurement": "kW"})
    await async_run_ev_controller(coord)
    assert fake_hass.states.get("switch.edfenergy_uk_smart_charge").state == "on"
    assert coord.data["ev_status_attrs"]["smart_slot_paused_by_gridiq"] is False

    # 2. Active charger mode with BottlecapDave Octopus Energy switch (must NOT trigger handshake pulse!)
    cfg_oct = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_GENERIC,
        CONF_EV_POWER: "sensor.ev_pwr",
        CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_charge",
        CONF_BATTERY_SOC: "sensor.batt_soc",
        CONF_PV_POWER: "sensor.pv_pwr",
        CONF_HOME_POWER: "sensor.home_pwr",
        CONF_GRID_POWER: "sensor.grid_pwr",
        CONF_SMART_SLOT_SENSOR: "binary_sensor.octopus_energy_a_intelligent_dispatching",
        CONF_SMART_CHARGE_SWITCH: "switch.octopus_energy_a_intelligent_smart_charge",
        CONF_EV1_NAME: "Model 3",
        CONF_EV1_CONTROL: EV_CONTROL_SUPPLIER_SMART,
        CONF_EV1_PLUGGED_ENTITY: "binary_sensor.model_3_plugged_in",
    }
    fake_hass.states.set("sensor.pv_pwr", "4.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("sensor.home_pwr", "7.5", {"unit_of_measurement": "kW"})  # AC-Out includes 7.0 kW EV -> 0.5 kW house -> 3.5 kW surplus
    fake_hass.states.set("sensor.ev_pwr", "7.0", {"unit_of_measurement": "kW"})
    fake_hass.states.set("switch.ev_charge", "on")
    fake_hass.states.set("binary_sensor.model_3_plugged_in", "on")
    fake_hass.states.set("binary_sensor.octopus_energy_a_intelligent_dispatching", "on", {"planned_dispatches": []})
    fake_hass.states.set("switch.octopus_energy_a_intelligent_smart_charge", "on")

    coord_oct = _make_coordinator(fake_hass, cfg_oct)
    coord_oct.controls["flat_export_price"] = 0.15
    coord_oct.controls["offpeak_buy_price"] = 0.07
    coord_oct.controls["arbitrage_margin"] = 10.0
    coord_oct.controls["ev_pause_supplier_for_export"] = True
    await async_run_ev_controller(coord_oct)
    assert coord_oct.data["ev_status_attrs"]["plugin_handshake_in_progress"] is False
    assert fake_hass.states.get("switch.octopus_energy_a_intelligent_smart_charge").state == "off"
    assert coord_oct.data["ev_status_attrs"]["smart_slot_paused_by_gridiq"] is True
    assert coord_oct.data["ev_status_attrs"]["smart_slot_pause_reason"] == "solar_export"

    # Turning opt-in switch OFF immediately restores Octopus Smart Charge ON
    coord_oct.controls["ev_pause_supplier_for_export"] = False
    await async_run_ev_controller(coord_oct)
    assert fake_hass.states.get("switch.octopus_energy_a_intelligent_smart_charge").state == "on"
    assert coord_oct.data["ev_status_attrs"]["smart_slot_paused_by_gridiq"] is False


def test_beta75_ev_card_toggle_docs_and_badge_match() -> None:
    """Verify opt-in high-export switch is wired in switch.py, frontend EV card, and docs/badge."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    ev_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert 'data-toggle="ev_pause_supplier_for_export"' in ev_js
    assert "Pause Supplier Charge for High Export" in ev_js
    assert "test charger manually first" in ev_js

    gb_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    assert "ev_pause_supplier_for_export:" in gb_js

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.76: DYNAMIC SMART-SLOT VERIFICATION, OFF-GRID PRECONNECT, LLM FIX & CACHED EV SOC
# =============================================================================


@pytest.mark.asyncio
async def test_beta76_smart_slot_verification_waits_confirms_latches_and_resets_at_half_hour(fake_hass: Any) -> None:
    """Daytime smart slot stays On-Grid Hold until >=0.5kW EV draw sustains 60s, latches until :30, and resets at :30."""
    import datetime as _dt
    from custom_components.gridiq.const import (
        CONF_EV_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        CONF_SMART_SLOT_SENSOR,
        CONF_SMART_SLOT_VERIFY_EV_DRAW,
        CONF_SMART_SLOT_WHOLE_HOUSE,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.billing import is_smart_slot_verified_for_billing
    from custom_components.gridiq.engines.helpers import evaluate_smart_slot_verification

    fake_hass.states.set("sensor.ev_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("binary_sensor.iog_slot", "on")

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
            CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
            CONF_EV_POWER: "sensor.ev_pwr",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_SMART_SLOT_WHOLE_HOUSE: True,
            CONF_SMART_SLOT_VERIFY_EV_DRAW: True,
        },
    )

    t0 = _dt.datetime(2026, 12, 29, 14, 1, 0)
    v0 = evaluate_smart_slot_verification(
        coord, t0, ev_power_kw=0.0, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v0["status"] == "waiting"
    assert v0["can_charge_battery"] is False
    assert v0["slot_window"] == "14:00–14:30"
    assert is_smart_slot_verified_for_billing(coord, t0) is False

    v_hs = evaluate_smart_slot_verification(
        coord, t0 + _dt.timedelta(seconds=5), ev_power_kw=7.0, smart_slot_active=True,
        is_scheduled_offpeak=False, handshake_active=True,
    )
    assert v_hs["status"] == "waiting" and v_hs["handshake_ignored"] is True
    assert v_hs["can_charge_battery"] is False

    t1 = _dt.datetime(2026, 12, 29, 14, 2, 0)
    v1 = evaluate_smart_slot_verification(
        coord, t1, ev_power_kw=7.2, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v1["status"] == "confirming" and v1["can_charge_battery"] is False and v1["confirm_seconds_remaining"] == 60

    v2 = evaluate_smart_slot_verification(
        coord, t1 + _dt.timedelta(seconds=30), ev_power_kw=7.2, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v2["status"] == "confirming" and v2["confirm_seconds_remaining"] == 30

    t_ver = t1 + _dt.timedelta(seconds=60)
    v3 = evaluate_smart_slot_verification(
        coord, t_ver, ev_power_kw=7.2, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v3["status"] == "verified" and v3["can_charge_battery"] is True and v3["verified_until"] == "14:30"
    assert is_smart_slot_verified_for_billing(coord, t_ver) is True

    t_stop = _dt.datetime(2026, 12, 29, 14, 15, 0)
    v4 = evaluate_smart_slot_verification(
        coord, t_stop, ev_power_kw=0.0, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v4["status"] == "verified" and v4["can_charge_battery"] is True
    assert is_smart_slot_verified_for_billing(coord, t_stop) is True

    t_next = _dt.datetime(2026, 12, 29, 14, 30, 5)
    v5 = evaluate_smart_slot_verification(
        coord, t_next, ev_power_kw=0.0, smart_slot_active=True, is_scheduled_offpeak=False
    )
    assert v5["status"] == "waiting" and v5["boundary_reset"] is True
    assert v5["can_charge_battery"] is False
    assert is_smart_slot_verified_for_billing(coord, t_next) is False


@pytest.mark.asyncio
async def test_beta76_offgrid_preconnect_planned_dispatch_and_stays_ongrid_hold_while_waiting(fake_hass: Any) -> None:
    """Off-grid inverter pre-connects 90s before planned_dispatches and stays On-Grid in HOLD_BATTERY while waiting for EV draw."""
    import datetime as _dt
    from custom_components.gridiq.const import (
        CONF_EV_POWER,
        CONF_GX_GRID_SETPOINT_ENTITY,
        CONF_GX_MIN_SOC_ENTITY,
        CONF_GX_VEBUS_MODE_ENTITY,
        CONF_SMART_SLOT_SENSOR,
        CONF_SMART_SLOT_WHOLE_HOUSE,
        INVERTER_BACKEND_VICTRON_GX,
    )
    from custom_components.gridiq.engines.dispatcher import (
        _get_upcoming_on_grid_reason,
        async_execute_dispatch,
    )

    fake_hass.states.set("sensor.batt_soc", "55")
    fake_hass.states.set("sensor.batt_pwr", "0")
    fake_hass.states.set("sensor.pv_pwr", "0")
    fake_hass.states.set("sensor.pv_daily", "0")
    fake_hass.states.set("sensor.grid_pwr", "0")
    fake_hass.states.set("sensor.home_pwr", "600")
    fake_hass.states.set("sensor.ev_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("number.gx_sp", "0", {"min": -20000, "max": 20000})
    fake_hass.states.set("number.gx_min_soc", "20", {"min": 10, "max": 100})
    fake_hass.states.set("select.gx_vebus_mode", "inverter_only", {"options": ["on", "off", "charger_only", "inverter_only"]})
    fake_hass.states.set(
        "binary_sensor.iog_slot",
        "off",
        {
            "planned_dispatches": [
                {"start": "2026-12-14T14:00:00", "end": "2026-12-14T14:30:00", "source": "smart-charge"}
            ]
        },
    )
    _install_state_applying_services(fake_hass)

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_BATTERY_POWER: "sensor.batt_pwr",
            CONF_PV_POWER: "sensor.pv_pwr",
            CONF_PV_DAILY: "sensor.pv_daily",
            CONF_GRID_POWER: "sensor.grid_pwr",
            CONF_HOME_POWER: "sensor.home_pwr",
            CONF_EV_POWER: "sensor.ev_pwr",
            CONF_GX_GRID_SETPOINT_ENTITY: "number.gx_sp",
            CONF_GX_MIN_SOC_ENTITY: "number.gx_min_soc",
            CONF_GX_VEBUS_MODE_ENTITY: "select.gx_vebus_mode",
            CONF_SMART_SLOT_SENSOR: "binary_sensor.iog_slot",
            CONF_SMART_SLOT_WHOLE_HOUSE: True,
        },
    )
    coord.controls["off_grid_idle_enable"] = True
    coord.controls["flat_export_price"] = 0.15
    coord.controls["offpeak_buy_price"] = 0.07

    pre_reason = _get_upcoming_on_grid_reason(coord, _dt.datetime(2026, 12, 14, 13, 59, 0), 90)
    assert "upcoming supplier smart slot (14:00)" in pre_reason

    fake_hass.states.set("binary_sensor.iog_slot", "on", fake_hass.states.get("binary_sensor.iog_slot").attributes)
    await async_execute_dispatch(coord)
    attrs = coord.data["target_export_attrs"]
    assert attrs["grid_connection_mode"] == "On-Grid"
    assert attrs["export_mode"] == "Smart Slot Waiting for EV"
    assert "waiting for confirmed EV draw" in attrs["decision_summary"]
    assert attrs["smart_slot_verification"]["status"] == "waiting"
    assert float(fake_hass.states.get("number.gx_min_soc").state) < 100.0
    assert fake_hass.states.get("select.gx_vebus_mode").state == "on"


@pytest.mark.asyncio
async def test_beta76_llm_api_reads_live_target_export_attrs_and_smart_slot_verification(fake_hass: Any) -> None:
    """build_system_status_payload reads target_export_attrs (not stale Standing By) and exposes smart_slot_verification."""
    from custom_components.gridiq.llm_api import build_system_status_payload

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    coord.data["target_export_attrs"] = {
        "export_mode": "Smart Slot Waiting for EV",
        "grid_connection_mode": "On-Grid",
        "debug_status": "On-Grid, holding battery at 55% — waiting for confirmed EV draw.",
        "decision_summary": "On-Grid, holding battery at 55% — waiting for confirmed EV draw.",
        "decision_reason_code": "smart_slot_waiting_ev",
        "smart_slot_verification": {
            "status": "waiting",
            "slot_window": "14:00–14:30",
            "ev_power_kw": 0.0,
            "confirm_seconds_remaining": 60,
        },
    }
    payload = build_system_status_payload(coord)
    assert payload["export_mode"] == "Smart Slot Waiting for EV"
    assert payload["grid_connection_mode"] == "On-Grid"
    assert "waiting for confirmed EV draw" in payload["decision_summary"]
    assert payload["modules"]["smart_slot_verification"]["status"] == "waiting"
    assert payload["modules"]["smart_slot_verification"]["slot_window"] == "14:00–14:30"


@pytest.mark.asyncio
async def test_beta76_cached_asleep_ev_soc_persists_across_restart_without_triggering_soc_reached(fake_hass: Any) -> None:
    """Sleeping Tesla with unknown SoC displays cached SoC across restart while keeping soc_reached strictly live-only."""
    from custom_components.gridiq.const import (
        CONF_EV1_SOC_ENTITY,
        CONF_EV_CHARGER_BACKEND,
        CONF_EV_POWER,
        EV_BACKEND_GENERIC,
        EV_CONTROL_GRIDIQ,
    )
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    cfg = {
        CONF_ENABLE_EV: True,
        CONF_EV_CHARGER_BACKEND: EV_BACKEND_GENERIC,
        CONF_EV_STATUS_ENTITY: "sensor.ev_status",
        CONF_EV_POWER: "sensor.ev_pwr",
        CONF_EV_CHARGE_SWITCH_ENTITY: "switch.ev_chg",
        CONF_EV1_NAME: "Model 3",
        CONF_EV1_CONTROL: EV_CONTROL_GRIDIQ,
        CONF_EV1_PLUGGED_ENTITY: "binary_sensor.model_3_plugged",
        CONF_EV1_SOC_ENTITY: "sensor.model_3_battery_level",
    }
    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_pwr", "0", {"unit_of_measurement": "W"})
    fake_hass.states.set("switch.ev_chg", "off")
    fake_hass.states.set("binary_sensor.model_3_plugged", "on")
    fake_hass.states.set("sensor.model_3_battery_level", "88")

    storage = GridIQStorage(fake_hass)
    coord1 = _make_coordinator(fake_hass, cfg, storage=storage)
    coord1.controls["ev1_target_soc"] = 80.0
    attrs1 = await async_run_ev_controller(coord1, trigger_dispatcher_on_slot_change=False)
    assert attrs1["vehicles"][0]["soc_pct"] == 88.0
    assert attrs1["vehicles"][0]["soc_is_cached"] is False
    assert storage.get_vehicle_cache("ev1")["soc_pct"] == 88.0

    fake_hass.states.set("sensor.model_3_battery_level", "unknown")
    coord2 = _make_coordinator(fake_hass, cfg, storage=storage)
    coord2.controls["ev1_target_soc"] = 80.0
    attrs2 = await async_run_ev_controller(coord2, trigger_dispatcher_on_slot_change=False)
    v2 = attrs2["vehicles"][0]
    assert v2["soc_pct"] is None
    assert v2["cached_soc_pct"] == 88.0
    assert v2["soc_is_cached"] is True
    assert v2["has_soc_entity"] is True
    assert attrs2["vehicle_cached_soc_pct"] == 88.0
    assert attrs2["vehicle_soc_is_cached"] is True
    assert coord2.data["ev_status"] != "Target SoC Reached"


def test_beta76_frontend_asleep_soc_config_flow_and_badge_match() -> None:
    """Verify EV card renders cached asleep SoC pill, Config Flow exposes smart_slot_verify_ev_draw, and docs/badge match."""
    import json as _json
    import re
    root_dir = Path(__file__).resolve().parents[1]
    ev_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "v.cached_soc_pct" in ev_js
    assert "(asleep" in ev_js
    assert "SoC Asleep" in ev_js

    en = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "smart_slot_verify_ev_draw" in en["config"]["step"]["tariffs"]["data"]
    assert "smart_slot_verify_ev_draw" in en["options"]["step"]["tariffs"]["data"]

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.77: NATIVE E.ON NEXT HOME (eon_next_home) DISCOVERY, TOU EXPANSION & BOOST EXCLUSION
# =============================================================================


def test_beta77_eon_next_home_auto_discovery_without_next_token_collision(fake_hass: Any) -> None:
    """discover_supplier_energy_entities and discover_smart_charge_switch discover eon_next_home entities cleanly."""
    from custom_components.gridiq.const import (
        CONF_IMPORT_RATE_SENSOR,
        CONF_SMART_CHARGE_SWITCH,
        CONF_SMART_SLOT_SENSOR,
        CONF_STANDING_CHARGE_SENSOR,
    )
    from custom_components.gridiq.engines.inverter_adapter import (
        discover_smart_charge_switch,
        discover_supplier_energy_entities,
        has_eon_next_integration,
    )

    def _reg(eid: str, uid: str, state: str, attrs: dict[str, Any] | None = None) -> None:
        fake_hass.states.set(eid, state, attrs or {})
        fake_hass._entity_registry.entities[eid] = RegistryEntry(
            entity_id=eid,
            platform="eon_next_home",
            unique_id=uid,
            original_name=eid.split(".")[1],
            name=eid.split(".")[1],
        )

    _reg(
        "sensor.e_on_next_electricity_meter_current_rate",
        "A-1234_electricity_current_rate",
        "0.258",
        {
            "unit_of_measurement": "GBP/kWh",
            "rates": [
                {"start": "2026-12-29T00:00:00+00:00", "end": "2026-12-29T06:00:00+00:00", "rate": 0.067},
                {"start": "2026-12-29T06:00:00+00:00", "end": "2026-12-30T00:00:00+00:00", "rate": 0.258},
            ],
        },
    )
    _reg(
        "sensor.e_on_next_electricity_meter_effective_rate",
        "A-1234_electricity_effective_rate",
        "0.258",
        {"unit_of_measurement": "GBP/kWh", "reason": None},
    )
    _reg(
        "sensor.e_on_next_gas_meter_current_rate",
        "A-1234_gas_current_rate",
        "0.062",
        {"unit_of_measurement": "GBP/kWh"},
    )
    _reg(
        "sensor.e_on_next_electricity_meter_standing_charge",
        "A-1234_electricity_standing_charge",
        "0.612",
        {"unit_of_measurement": "GBP/day"},
    )
    _reg(
        "sensor.e_on_next_gas_meter_standing_charge",
        "A-1234_gas_standing_charge",
        "0.315",
        {"unit_of_measurement": "GBP/day"},
    )
    _reg(
        "binary_sensor.e_on_next_smart_charge_slot_active",
        "A-1234_slot_active",
        "off",
        {"current_slot_end": None, "next_slot_start": "2026-12-29T14:00:00+00:00"},
    )
    _reg(
        "binary_sensor.e_on_next_electricity_meter_off_peak",
        "A-1234_electricity_off_peak",
        "off",
    )
    _reg(
        "binary_sensor.e_on_next_electricity_meter_cheap_rate",
        "A-1234_electricity_cheap_rate",
        "off",
        {"reason": None},
    )
    _reg("switch.e_on_next_boost_charge", "A-1234_boost_charge", "off")
    _reg("switch.e_on_next_smart_charging", "A-1234_smart_control", "on")

    assert has_eon_next_integration(fake_hass) is True

    disc = discover_supplier_energy_entities(fake_hass, preferred_supplier="E.ON Next")
    assert disc[CONF_IMPORT_RATE_SENSOR] == "sensor.e_on_next_electricity_meter_current_rate"
    assert disc[CONF_STANDING_CHARGE_SENSOR] == "sensor.e_on_next_electricity_meter_standing_charge"
    assert disc[CONF_SMART_SLOT_SENSOR] == "binary_sensor.e_on_next_smart_charge_slot_active"

    sw = discover_smart_charge_switch(fake_hass, preferred_supplier="E.ON Next")
    assert sw == "switch.e_on_next_smart_charging"


def test_beta77_multi_hour_tou_rate_window_expansion_fills_all_48_half_hours(fake_hass: Any) -> None:
    """Multi-hour ToU windows (E.ON Next Home 00:00-06:00 & 06:00-00:00) expand into all 48 half-hour slots in pence."""
    import datetime as _dt
    from custom_components.gridiq.const import CONF_IMPORT_RATE_SENSOR
    from custom_components.gridiq.engines.helpers import extract_rates_lookup

    fake_hass.states.set(
        "sensor.e_on_next_electricity_meter_current_rate",
        "0.258",
        {
            "unit_of_measurement": "GBP/kWh",
            "rates": [
                {"start": "2026-12-29T00:00:00", "end": "2026-12-29T06:00:00", "rate": 0.067},
                {"start": "2026-12-29T06:00:00", "end": "2026-12-30T00:00:00", "rate": 0.258},
            ],
        },
    )
    coord = _make_coordinator(
        fake_hass,
        {CONF_IMPORT_RATE_SENSOR: "sensor.e_on_next_electricity_meter_current_rate"},
    )
    lookup = extract_rates_lookup(coord, CONF_IMPORT_RATE_SENSOR)
    assert len(lookup) == 48
    assert lookup[_dt.datetime(2026, 12, 29, 0, 0)] == 6.7
    assert lookup[_dt.datetime(2026, 12, 29, 3, 30)] == 6.7
    assert lookup[_dt.datetime(2026, 12, 29, 5, 30)] == 6.7
    assert lookup[_dt.datetime(2026, 12, 29, 6, 0)] == 25.8
    assert lookup[_dt.datetime(2026, 12, 29, 17, 30)] == 25.8
    assert lookup[_dt.datetime(2026, 12, 29, 23, 30)] == 25.8


def test_beta77_eon_companion_slots_boost_exclusion_preconnect_and_simulator_horizon(fake_hass: Any) -> None:
    """E.ON companion slots feed pre-connect & simulator horizon while full-rate Boost slots are strictly excluded."""
    import datetime as _dt
    from custom_components.gridiq.const import CONF_SMART_SLOT_SENSOR
    from custom_components.gridiq.engines.dispatcher import _get_upcoming_on_grid_reason
    from custom_components.gridiq.engines.helpers import (
        extract_upcoming_smart_slot_starts,
        get_supplier_smart_slots,
        is_supplier_smart_slot_sensor_on,
    )
    from custom_components.gridiq.engines.simulator import _extract_intelligent_dispatch_horizon

    def _reg(eid: str, uid: str, state: str, attrs: dict[str, Any]) -> None:
        fake_hass.states.set(eid, state, attrs)
        fake_hass._entity_registry.entities[eid] = RegistryEntry(
            entity_id=eid, platform="eon_next_home", unique_id=uid,
            original_name=eid.split(".")[1], name=eid.split(".")[1],
        )

    # 1. Companion smart_charge_window_start has one Boost slot (11:00-11:30) and one Smart slot (14:00-14:30)
    _reg(
        "binary_sensor.e_on_next_smart_charge_slot_active",
        "A-1234_slot_active",
        "on",
        {"current_slot_end": "2026-12-29T11:30:00", "next_slot_start": "2026-12-29T14:00:00"},
    )
    _reg(
        "sensor.e_on_next_smart_charge_window_start",
        "A-1234_next_dispatch_start",
        "2026-12-29T11:00:00",
        {
            "slot_count": 2,
            "slots": [
                {"start": "2026-12-29T11:00:00", "end": "2026-12-29T11:30:00", "energy_kwh": 3.5, "source": "bump-charge"},
                {"start": "2026-12-29T14:00:00", "end": "2026-12-29T14:30:00", "energy_kwh": 3.5, "source": "smart-charge"},
            ],
        },
    )
    _reg(
        "binary_sensor.e_on_next_electricity_meter_cheap_rate",
        "A-1234_electricity_cheap_rate",
        "off",  # OFF because 11:00 is a full-rate Boost!
        {"reason": None},
    )

    coord = _make_coordinator(
        fake_hass,
        {CONF_SMART_SLOT_SENSOR: "binary_sensor.e_on_next_smart_charge_slot_active"},
    )

    # During Boost at 11:10 -> MUST NOT count as cheap smart slot!
    now_boost = _dt.datetime(2026, 12, 29, 11, 10, 0)
    has_s, active_boost, planned_smart, _, is_boost = get_supplier_smart_slots(coord, now=now_boost)
    assert has_s is True
    assert active_boost is False
    assert is_boost is True
    assert len(planned_smart) == 1
    assert planned_smart[0]["start"] == "2026-12-29T14:00:00"
    assert is_supplier_smart_slot_sensor_on(coord, now=now_boost) is False

    # Upcoming starts MUST only include 14:00 smart slot (never 11:00 Boost!)
    starts = extract_upcoming_smart_slot_starts(coord)
    assert starts == [(_dt.datetime(2026, 12, 29, 14, 0), _dt.datetime(2026, 12, 29, 14, 30))]

    # 90s before 14:00 -> Off-Grid Pre-Connect triggers cleanly from companion E.ON slot!
    pre_reason = _get_upcoming_on_grid_reason(coord, _dt.datetime(2026, 12, 29, 13, 59, 0), 90)
    assert "upcoming supplier smart slot (14:00)" in pre_reason

    # Simulator 48h horizon marks 14:00 (slot 28) True, and leaves 11:00 Boost (slot 22) False!
    horizon = _extract_intelligent_dispatch_horizon(coord, _dt.datetime(2026, 12, 29, 0, 0), 22)
    assert horizon[22] is False
    assert horizon[28] is True

    # During genuine smart slot at 14:10 with cheap_rate ON -> active True!
    fake_hass.states.set(
        "binary_sensor.e_on_next_electricity_meter_cheap_rate",
        "on",
        {"reason": "smart_charge_slot"},
    )
    now_smart = _dt.datetime(2026, 12, 29, 14, 10, 0)
    assert is_supplier_smart_slot_sensor_on(coord, now=now_smart) is True


def test_beta77_eon_config_flow_translations_and_badge_match() -> None:
    """Verify E.ON Next labels appear in translations, config_flow auto-selects E.ON Next Drive Smart, and docs/badge match."""
    import json as _json
    import re
    root_dir = Path(__file__).resolve().parents[1]
    cf_txt = (root_dir / "custom_components" / "gridiq" / "config_flow.py").read_text(encoding="utf-8")
    assert "has_eon_next_integration" in cf_txt
    assert '"eon_next_drive_smart__flex_export"' in cf_txt
    assert '("Octopus Energy", "EDF Energy", "E.ON Next")' in cf_txt

    en = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "E.ON Next" in en["config"]["step"]["tariffs"]["data"]["import_rate_sensor"]
    assert "E.ON Next" in en["options"]["step"]["tariffs"]["data"]["import_rate_sensor"]

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.78: EV DATABASE, JOINT 48H PLANNER (HOUSE-DP-FIRST), 2-PARAM LEARNER & CALIBRATION
# =============================================================================


def test_beta78_ev_database_usable_capacities_and_name_guessing() -> None:
    """Curated EV database exposes usable capacities, custom fallback, and smart name guessing."""
    from custom_components.gridiq.engines.ev_profiles import (
        EV_PROFILES,
        EV_PROFILE_CUSTOM,
        get_ev_profile,
        get_ev_profile_select_options,
        guess_ev_profile_id_from_name,
    )

    assert len(EV_PROFILES) >= 75
    assert get_ev_profile("porsche_taycan_j1_83").usable_kwh == 83.7
    assert get_ev_profile("porsche_taycan_j12_97").usable_kwh == 97.0
    assert get_ev_profile("tesla_m3_rwd_57").usable_kwh == 57.5
    assert get_ev_profile("kia_soul_64").usable_kwh == 64.0
    assert get_ev_profile("nonexistent_id").profile_id == EV_PROFILE_CUSTOM
    assert guess_ev_profile_id_from_name("My Porsche Taycan") == "porsche_taycan_j1_83"
    assert guess_ev_profile_id_from_name("Model 3") == "tesla_m3_rwd_57"
    assert guess_ev_profile_id_from_name("Kia Soul") == "kia_soul_64"
    opts = get_ev_profile_select_options()
    assert opts[0]["value"] == EV_PROFILE_CUSTOM


def test_beta78_two_param_efficiency_learner_and_5x5_temp_soc_surface(fake_hass: Any) -> None:
    """Multi-power points separate K_pack and P_awake via OLS, and 5x5 grid tracks cold/taper."""
    from custom_components.gridiq.engines.ev_planner import (
        EV_SOC_LABELS,
        EV_TEMP_LABELS,
        estimate_ev_charge_time_and_grid_kwh,
        estimate_ev_efficiency_at_power,
        fit_two_param_efficiency,
        get_ev_learning_record,
        record_passive_ev_learning_sample,
    )

    pts = [
        {"p_wall_kw": 22.0, "r_soc_per_hr": (22.0 - 0.30) / 90.0},
        {"p_wall_kw": 11.0, "r_soc_per_hr": (11.0 - 0.30) / 90.0},
        {"p_wall_kw": 4.14, "r_soc_per_hr": (4.14 - 0.30) / 90.0},
    ]
    k_fit, a_fit, sep = fit_two_param_efficiency(pts, spec_k_pack_kwh=90.0)
    assert sep is True
    assert abs(k_fit - 90.0) < 0.2
    assert abs(a_fit - 0.30) < 0.03

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    rec = get_ev_learning_record(coord, "ev1", "Taycan")
    assert len(EV_TEMP_LABELS) == 5 and len(EV_SOC_LABELS) == 5
    eff_slow = estimate_ev_efficiency_at_power(rec, 1.38, temp_c=15.0, soc_pct=50.0)
    eff_fast = estimate_ev_efficiency_at_power(rec, 11.0, temp_c=15.0, soc_pct=50.0)
    assert eff_fast > eff_slow + 0.08

    h_warm, _ = estimate_ev_charge_time_and_grid_kwh(rec, start_soc_pct=20.0, target_soc_pct=30.0, p_wall_kw=11.0, temp_c=15.0)
    h_taper, _ = estimate_ev_charge_time_and_grid_kwh(rec, start_soc_pct=90.0, target_soc_pct=100.0, p_wall_kw=11.0, temp_c=-3.0)
    assert h_taper > h_warm * 1.2

    upd = record_passive_ev_learning_sample(
        coord,
        vehicle_id="ev1",
        vehicle_name="Taycan",
        start_soc_pct=30.0,
        end_soc_pct=60.0,
        grid_kwh=28.0,
        duration_hrs=2.6,
        avg_power_kw=10.77,
        temp_c=14.0,
    )
    assert upd is not None and upd["sessions_learned"] == 1
    assert upd["counts_5x5"][3][1] == 1


def test_beta78_offpeak_multi_power_calibration_state_machine_and_safety_aborts(fake_hass: Any) -> None:
    """Edge-triggered High->Mid->Low calibration completes cleanly, learns K_pack+P_awake, and enforces linear zone."""
    from custom_components.gridiq.engines.ev_planner import (
        arm_ev_calibration,
        step_ev_calibration_machine,
    )

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    veh = {"id": "ev1", "name": "Taycan", "soc_pct": 40.0, "max_amps": 32}

    bad = arm_ev_calibration(coord, vehicle_id="ev1", vehicle_name="Taycan", live_soc_pct=85.0)
    assert bad["ok"] is False

    ok = arm_ev_calibration(coord, vehicle_id="ev1", vehicle_name="Taycan", ev_phases=3, max_amps=32, live_soc_pct=40.0)
    assert ok["ok"] is True
    assert ok["calibration"]["steps_amps"] == {"high": 32, "mid": 19, "low": 6}

    act, _, _, _, _ = step_ev_calibration_machine(
        coord, now_ts=1000.0, dt_s=30.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=0.0, ev_phases=3, in_offpeak=False, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is False

    act, amps, st_lbl, _, _ = step_ev_calibration_machine(
        coord, now_ts=2000.0, dt_s=30.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=0.0, ev_phases=3, in_offpeak=True, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is True and amps == 32 and "Warm-Up" in st_lbl

    veh["soc_pct"] = 41.0
    act, amps, st_lbl, _, _ = step_ev_calibration_machine(
        coord, now_ts=2300.0, dt_s=30.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=22.0, ev_phases=3, in_offpeak=True, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is True and amps == 32 and "1/3" in st_lbl

    veh["soc_pct"] = 47.0
    act, amps, st_lbl, _, _ = step_ev_calibration_machine(
        coord, now_ts=2300.0 + 900.0, dt_s=900.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=22.0, ev_phases=3, in_offpeak=True, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is True and amps == 19 and "2/3" in st_lbl

    veh["soc_pct"] = 52.0
    act, amps, st_lbl, _, _ = step_ev_calibration_machine(
        coord, now_ts=3200.0 + 1250.0, dt_s=1250.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=13.1, ev_phases=3, in_offpeak=True, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is True and amps == 6 and "3/3" in st_lbl

    veh["soc_pct"] = 56.0
    act, _, _, msg, _ = step_ev_calibration_machine(
        coord, now_ts=4450.0 + 3400.0, dt_s=3400.0, charger_connected=True, detected_veh=veh,
        ev_power_kw=4.14, ev_phases=3, in_offpeak=True, free_energy_active=False,
        phase_assist_throttled=False, outdoor_temp_c=14.0, is_supplier_slot_active=False,
    )
    assert act is False and "Calibration complete" in msg
    assert coord.storage.get_ev_calibration()["state"] == "complete"
    assert coord.storage.get_ev_learning("ev1")["calibrated"] is True


def test_beta78_joint_48h_ev_planner_house_dp_first_guest_flexible_and_strict_vs_target(fake_hass: Any) -> None:
    """48h EV planner prioritizes Pass 1 house DP headroom, handles Guest Flexible/no-SoC, and honours Strict vs Must Reach Target."""
    import datetime as _dt
    from custom_components.gridiq.engines.ev_planner import plan_ev_48h

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    coord.controls["offpeak_buy_price"] = 0.07
    coord.controls["main_fuse_amps"] = 32.0
    coord.controls["phase_assist_margin_pct"] = 90.0

    start_dt = _dt.datetime(2026, 12, 29, 0, 0)
    now = _dt.datetime(2026, 12, 29, 22, 0)
    t_now = 44
    import_p = [7.0 if (i % 48) < 12 else 28.0 for i in range(96)]
    export_p = [15.0] * 96
    op_mask = [(i % 48) < 12 for i in range(96)]
    free_m = [False] * 96
    intel_m = [False] * 96
    solar_h = [0.0] * 96
    load_h = [0.5] * 96
    temp_h = [10.0] * 96

    pass1_rows = [
        {"state": "📥" if 48 <= i <= 51 else "💤", "kw": 12.0 if 48 <= i <= 51 else 0.0, "soc": 50.0}
        for i in range(96)
    ]

    unp = plan_ev_48h(
        coord, now=now, start_sim_dt=start_dt, slot_minutes=30, t_now=t_now,
        import_p=import_p, export_p=export_p, offpeak_mask=op_mask,
        free_session_horizon=free_m, intelligent_slot_horizon=intel_m,
        solar_horizon=solar_h, load_horizon=load_h, outdoor_temp_horizon=temp_h,
        pass1_rows=pass1_rows, charger_connected=False,
    )
    assert unp["active"] is False and unp["next_cheapest_preview"] is not None

    veh = {"id": "ev1", "name": "Taycan", "control": "gridiq", "max_amps": 16, "soc_pct": 50.0, "target_soc_pct": 80.0}
    pl = plan_ev_48h(
        coord, now=now, start_sim_dt=start_dt, slot_minutes=30, t_now=t_now,
        import_p=import_p, export_p=export_p, offpeak_mask=op_mask,
        free_session_horizon=free_m, intelligent_slot_horizon=intel_m,
        solar_horizon=solar_h, load_horizon=load_h, outdoor_temp_horizon=temp_h,
        pass1_rows=pass1_rows, charger_connected=True, detected_veh=veh,
    )
    assert pl["active"] is True and pl["shortfall_kwh"] == 0.0
    chosen_idxs = [s["slot_idx"] for s in pl["planned_slots"]]
    assert all(48 <= i <= 59 for i in chosen_idxs)
    assert 52 in chosen_idxs

    g_pl = plan_ev_48h(
        coord, now=now, start_sim_dt=start_dt, slot_minutes=30, t_now=t_now,
        import_p=import_p, export_p=export_p, offpeak_mask=op_mask,
        free_session_horizon=free_m, intelligent_slot_horizon=intel_m,
        solar_horizon=solar_h, load_horizon=load_h, outdoor_temp_horizon=temp_h,
        pass1_rows=pass1_rows, charger_connected=True, is_guest=True,
    )
    assert g_pl["ready_by_mode"] == "flexible"
    assert all(s["rate_p"] <= 7.5 for s in g_pl["planned_slots"])

    coord.storage.set_ev_plan_config("ev1", {
        "ready_by_mode": "date", "ready_by_date": "2026-12-29", "ready_by_time": "23:30",
        "max_price_p": 10.0, "strict_max_price": True,
    })
    pl_strict = plan_ev_48h(
        coord, now=now, start_sim_dt=start_dt, slot_minutes=30, t_now=t_now,
        import_p=import_p, export_p=export_p, offpeak_mask=op_mask,
        free_session_horizon=free_m, intelligent_slot_horizon=intel_m,
        solar_horizon=solar_h, load_horizon=load_h, outdoor_temp_horizon=temp_h,
        pass1_rows=pass1_rows, charger_connected=True, detected_veh=veh,
    )
    assert len(pl_strict["planned_slots"]) == 0 and pl_strict["shortfall_kwh"] > 10.0

    coord.storage.set_ev_plan_config("ev1", {
        "ready_by_mode": "date", "ready_by_date": "2026-12-29", "ready_by_time": "23:30",
        "max_price_p": 10.0, "strict_max_price": False,
    })
    pl_must = plan_ev_48h(
        coord, now=now, start_sim_dt=start_dt, slot_minutes=30, t_now=t_now,
        import_p=import_p, export_p=export_p, offpeak_mask=op_mask,
        free_session_horizon=free_m, intelligent_slot_horizon=intel_m,
        solar_horizon=solar_h, load_horizon=load_h, outdoor_temp_horizon=temp_h,
        pass1_rows=pass1_rows, charger_connected=True, detected_veh=veh,
    )
    assert len(pl_must["planned_slots"]) > 0 and pl_must["planned_slots"][0]["source"] == "peak_forced"


def test_beta78_binary_sensor_ev_planned_slot_active_and_attributes(fake_hass: Any) -> None:
    """GridIQEVPlannedSlotBinarySensor reflects ev_plan active_now and exposes planned attributes."""
    from custom_components.gridiq.binary_sensor import GridIQEVPlannedSlotBinarySensor

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    ent = GridIQEVPlannedSlotBinarySensor(coord)
    assert ent.is_on is False

    coord.data["ev_planned_slot_active"] = True
    coord.data["ev_plan"] = {
        "active": True,
        "plugged_in": True,
        "active_now": True,
        "vehicle_id": "ev1",
        "vehicle_name": "Taycan",
        "ready_by_mode": "daily",
        "ready_by_label": "Tomorrow, 07:00",
        "planned_kwh": 22.0,
        "shortfall_kwh": 0.0,
        "est_cost_gbp": 1.54,
        "active_slot": {"amps": 16, "kw": 11.04, "source": "offpeak"},
        "planned_slots": [{"start": "2026-12-30T01:00:00", "end": "2026-12-30T01:30:00", "amps": 16}],
        "summary": "Plan: 22.0 kWh (2.0h) by Tomorrow, 07:00 · avg 7.0p (£1.54)",
    }
    assert ent.is_on is True
    attrs = ent.extra_state_attributes
    assert attrs["vehicle_name"] == "Taycan"
    assert attrs["target_amps"] == 16
    assert attrs["planned_kwh"] == 22.0


def test_beta78_frontend_ev_planner_3d_map_services_and_badge_match() -> None:
    """Verify EV card Ready-By chips, 5x5 3D/2D surface, Calibration controls, services.yaml & README badge."""
    import json as _json
    import re
    root_dir = Path(__file__).resolve().parents[1]
    ev_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "_buildReadyByDayChips" in ev_js
    assert "_renderEv5x5SurfaceSvg" in ev_js
    assert "Arm Off-Peak Calibration" in ev_js
    assert "Strict Price" in ev_js and "Must Reach Target" in ev_js

    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "evAgendaTag" in en_js

    svc_txt = (root_dir / "custom_components" / "gridiq" / "services.yaml").read_text(encoding="utf-8")
    assert "set_ev_charge_plan:" in svc_txt

    en = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "ev1_profile" in en["config"]["step"]["ev"]["data"]
    assert "ev1_capacity_kwh" in en["options"]["step"]["ev"]["data"]

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.79: BINARY SENSOR PRUNE FIX, EV PROFILE CAPACITY AUTO-SYNC & 3D ORBIT EV MAP
# =============================================================================


def test_beta79_prune_stale_entities_preserves_ev_binary_sensor_when_enabled_and_prunes_when_disabled(
    fake_hass: Any,
) -> None:
    """_prune_stale_entities MUST keep binary_sensor.*_ev_planned_charge_slot_active when EV is enabled, and prune when disabled."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq import _prune_stale_entities
    from custom_components.gridiq.binary_sensor import active_binary_sensor_descriptions
    from custom_components.gridiq.const import DOMAIN

    coord = _make_coordinator(fake_hass, {CONF_ENABLE_EV: True})
    entry = coord.entry
    eid = "binary_sensor.gridiq_ev_planned_charge_slot_active"
    uid = f"{entry.entry_id}_ev_planned_charge_slot_active"

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    reg.entities[eid] = er.RegistryEntry(
        entity_id=eid,
        platform=DOMAIN,
        unique_id=uid,
        config_entry_id=entry.entry_id,
    )

    assert coord.ev_enabled is True
    assert len(active_binary_sensor_descriptions(coord)) == 1
    pruned_on = _prune_stale_entities(fake_hass, entry, coord)
    assert eid not in pruned_on
    assert eid in reg.entities

    # Disabling EV module in the config entry cleanly prunes the binary sensor
    entry.data[CONF_ENABLE_EV] = False
    assert coord.ev_enabled is False
    assert len(active_binary_sensor_descriptions(coord)) == 0
    pruned_off = _prune_stale_entities(fake_hass, entry, coord)
    assert eid in pruned_off
    assert eid not in reg.entities


def test_beta79_config_flow_ev_profile_change_syncs_usable_capacity() -> None:
    """Verify config_flow auto-syncs EV usable kWh when switching EV database profile."""
    root_dir = Path(__file__).resolve().parents[1]
    cf_txt = (root_dir / "custom_components" / "gridiq" / "config_flow.py").read_text(encoding="utf-8")
    assert "CONF_EV1_PROFILE, CONF_EV1_CAPACITY_KWH" in cf_txt
    assert "get_ev_profile(new_prof).usable_kwh" in cf_txt


def test_beta79_ev_card_drag_to_orbit_3d_map_vehicle_switcher_and_badge_match() -> None:
    """Verify EV card has drag-to-orbit 3D surface, reset camera button, multi-vehicle switcher, and matching README badge."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    ev_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-ev-card.js").read_text(encoding="utf-8")
    assert "data-ev-surf-drag" in ev_js
    assert "data-ev-surf-reset" in ev_js
    assert "data-ev-learn-veh" in ev_js
    assert "_getSelectedLearnVehicle" in ev_js
    assert "this._evLearnYaw" in ev_js and "this._evLearnPitch" in ev_js

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.80: CLOSED-LOOP STOCHASTIC P10/P50/P90 RISK DP, AUTO LOAD VARIANCE & SOC FAN
# =============================================================================


def test_beta80_auto_derived_p10_load_uncertainty_default_learned_and_clamped(fake_hass: Any) -> None:
    """compute_load_model defaults to +10% with <7 days and auto-learns clamped +5%..+25% P10 buffer from history."""
    import datetime as _dt
    from custom_components.gridiq.engines.load_forecaster import (
        compute_load_model,
        get_load_learning_payload,
    )

    now = _dt.datetime(2026, 12, 30, 10, 0)
    coord = _make_coordinator(fake_hass, {})
    m_cold = compute_load_model(coord, now=now)
    assert m_cold["p10_load_scale"] == 1.10
    assert m_cold["p10_load_buffer_pct"] == 10.0
    assert m_cold["p10_load_source"] == "default"

    hist: dict[str, list[float]] = {}
    day_types: dict[str, str] = {}
    day_mults = [0.92, 0.96, 1.00, 1.01, 1.03, 1.02, 0.98, 1.05, 1.19, 1.21]
    for idx, mult in enumerate(day_mults, start=1):
        d_str = (now.date() - _dt.timedelta(days=idx)).strftime("%Y-%m-%d")
        hist[d_str] = [round(1.0 * mult, 3)] * 24
        day_types[d_str] = "weekday"
    coord.storage.data["daily_usage_history"] = hist
    coord.storage.data["daily_usage_day_types"] = day_types

    m_learn = compute_load_model(coord, now=now)
    assert m_learn["p10_load_source"] == "learned"
    assert m_learn["p10_load_days_sampled"] == 10
    assert 1.10 < m_learn["p10_load_scale"] <= 1.25

    payload = get_load_learning_payload(coord, now=now)
    assert payload["p10_load_scale"] == m_learn["p10_load_scale"]
    assert payload["p10_load_source"] == "learned"

    for idx in range(1, 11):
        d_str = (now.date() - _dt.timedelta(days=idx)).strftime("%Y-%m-%d")
        hist[d_str] = [3.5 if idx <= 3 else 0.8] * 24
    m_clamped = compute_load_model(coord, now=now)
    assert 1.05 <= m_clamped["p10_load_scale"] <= 1.25


def test_beta80_risk_scenario_weight_resolver_modes() -> None:
    """resolve_risk_scenario_weights maps Balanced (75/20/5), Cautious (55/40/5), and deterministic modes cleanly."""
    from custom_components.gridiq.engines.helpers import (
        resolve_risk_scenario_weights,
        resolve_solcast_estimate_key,
    )

    m_bal, w_bal = resolve_risk_scenario_weights("Auto (Risk-Blended)")
    assert m_bal == "stochastic_balanced" and w_bal == (0.75, 0.20, 0.05)

    m_caut, w_caut = resolve_risk_scenario_weights("Auto (Risk-Cautious)")
    assert m_caut == "stochastic_cautious" and w_caut == (0.55, 0.40, 0.05)
    assert resolve_solcast_estimate_key("Auto (Risk-Cautious)") == "auto_blended"

    assert resolve_risk_scenario_weights("P50 (Expected)") == ("deterministic_p50", None)
    assert resolve_risk_scenario_weights("P10 (Conservative)") == ("deterministic_p10", None)
    assert resolve_risk_scenario_weights("P90 (Optimistic)") == ("deterministic_p90", None)


def test_beta80_stochastic_dp_hedges_asymmetric_cloud_cliff_without_night_overexport() -> None:
    """Closed-loop 3-branch Stochastic DP charges more overnight on wide-spread cloudy days to avoid 35p peak cliffs, and P10<=P90."""
    import datetime as _dt
    from custom_components.gridiq.engines.simulator import _solve_single_pairing_dp

    start_dt = _dt.datetime(2026, 6, 15, 0, 0)
    imp_p = [7.0 if (i % 48) < 11 else 35.0 for i in range(96)]
    exp_p = [5.0] * 96
    op_mask = [(i % 48) < 11 for i in range(96)]

    load_50 = [0.55] * 96
    load_10 = [0.64] * 96
    solar_50 = [1.20 if 18 <= (i % 48) < 32 else 0.0 for i in range(96)]
    solar_10 = [0.25 if 18 <= (i % 48) < 32 else 0.0 for i in range(96)]
    solar_90 = [1.55 if 18 <= (i % 48) < 32 else 0.0 for i in range(96)]

    rates_spec = {
        "pairing_id": "test_asym_risk",
        "label": "Test Risk Tariff",
        "short_label": "RiskTest",
        "supplier": "Test",
        "region": "A",
        "import_p": imp_p,
        "export_p": exp_p,
        "standing_charge_p": 50.0,
        "offpeak_mask": op_mask,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": "test",
        "export_source": "test",
        "import_is_dynamic": False,
        "export_is_dynamic": False,
        "supports_smart_slots": False,
        "forecast_slots_count": 96,
        "slot_minutes": 30,
    }

    common_kw = dict(
        start_sim_dt=start_dt,
        midnight_start_kwh=3.75,
        live_start_kwh=3.75,
        battery_capacity_kwh=15.0,
        floor_kwh=3.0,
        max_grid_charge_kwh=15.0,
        max_charge_rate_kw=6.0,
        max_export_rate_kw=6.0,
        efficiency_loss=0.90,
        arbitrage_margin_pct=10.0,
        wear_cost_p=2.0,
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=False,
        weekly_balance_needed=False,
        load_horizon=load_50,
        solar_horizon=solar_50,
        free_session_horizon=[False] * 96,
        free_overlap_hrs_horizon=[0.0] * 96,
        free_cap_import_kwh_horizon=[0.0] * 96,
        intelligent_slot_horizon=[False] * 96,
        t_now=0,
        t_now_rem_hrs=0.5,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
        solar_horizon_p10=solar_10,
        solar_horizon_p90=solar_90,
        load_horizon_p10=load_10,
    )

    res_det = _solve_single_pairing_dp(rates_spec, stochastic_weights=None, **common_kw)
    res_bal = _solve_single_pairing_dp(rates_spec, stochastic_weights=(0.75, 0.20, 0.05), **common_kw)
    res_caut = _solve_single_pairing_dp(rates_spec, stochastic_weights=(0.55, 0.40, 0.05), **common_kw)

    assert res_det["stochastic_active"] is False
    assert res_bal["stochastic_active"] is True
    assert res_caut["stochastic_active"] is True

    soc_0530_det = float(res_det["soc"][11][1])
    soc_0530_bal = float(res_bal["soc"][11][1])
    soc_0530_caut = float(res_caut["soc"][11][1])
    assert soc_0530_bal >= soc_0530_det
    assert soc_0530_caut >= soc_0530_bal
    assert soc_0530_caut > soc_0530_det + 5.0

    assert float(res_caut["p10_peak_import_kwh"]) < float(res_det["p10_peak_import_kwh"])

    assert len(res_bal["soc_p10"]) == 96
    assert len(res_bal["soc_p90"]) == 96
    assert res_bal["end_of_day_soc_p10_pct"] <= res_bal["end_of_day_soc_p90_pct"] + 0.5


def test_beta80_unrecorded_soc_bands_and_llm_risk_summary(fake_hass: Any) -> None:
    """sensor.py excludes active_soc_p10/p90 from recorder and llm_api exposes risk_optimization summary."""
    from custom_components.gridiq.llm_api import build_plan_summary
    from custom_components.gridiq.sensor import GridIQSensor

    assert "active_soc_p10" in GridIQSensor._unrecorded_attributes
    assert "active_soc_p90" in GridIQSensor._unrecorded_attributes

    coord = _make_coordinator(fake_hass, {})
    coord.data["simulator_attrs"] = {
        "active_pairing_id": "test",
        "active_pairing_label": "Test",
        "solar_forecast_estimate": "Auto (Risk-Blended)",
        "risk_optimization_mode": "stochastic_balanced",
        "risk_weights": [0.75, 0.20, 0.05],
        "p10_load_buffer_pct": 14.0,
        "p10_load_source": "learned",
        "min_soc_p10_pct": 31.5,
        "end_of_day_soc_p10_pct": 38.0,
        "end_of_day_soc_p90_pct": 72.0,
        "p10_peak_import_kwh": 0.4,
        "risk_summary": "Stochastic Balanced (75/20/5) · Auto P10 load +14% (learned) · Cloudy P10 min 32%",
        "active_plan": [],
    }
    plan = build_plan_summary(coord, day="today")
    assert plan["risk_optimization"]["mode"] == "stochastic_balanced"
    assert plan["risk_optimization"]["p10_load_buffer_pct"] == 14.0
    assert plan["risk_optimization"]["min_soc_p10_pct"] == 31.5


def test_beta80_frontend_confidence_fan_cautious_option_and_badge_match() -> None:
    """Verify Energy card renders P10-P90 SoC confidence fan, exposes Auto (Risk-Cautious), and matches README badge."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "'Auto (Risk-Cautious)'" in en_js
    assert "active_soc_p10" in en_js and "active_soc_p90" in en_js
    assert "P10–P90 Band" in en_js
    assert "p10_load_buffer_pct" in en_js

    sel_txt = (root_dir / "custom_components" / "gridiq" / "select.py").read_text(encoding="utf-8")
    assert '"Auto (Risk-Cautious)"' in sel_txt

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.81: UTILITY GRID OUTAGE DETECTION, 90-DAY LEDGER, LOG TOGGLE & BACKUP PROTECTION
# =============================================================================


def test_beta81_grid_outage_classifier_all_sensor_types_and_victron_island_guard(fake_hass: Any) -> None:
    """classify_grid_outage_state supports alarm binaries, gateway status text, voltage & frequency, and ignores intentional Victron islanding."""
    from custom_components.gridiq.const import CONF_ENABLE_OFF_GRID_IDLE
    from custom_components.gridiq.engines.grid_outage import (
        classify_grid_outage_state,
        format_duration_compact,
        is_intentional_gridiq_island,
    )

    assert classify_grid_outage_state("binary_sensor.victron_grid_lost_alarm", "on")[0] is True
    assert classify_grid_outage_state("binary_sensor.victron_grid_lost_alarm", "off")[0] is False
    assert classify_grid_outage_state("sensor.sigen_plant_grid_status", "Off-Grid Auto")[0] is True
    assert classify_grid_outage_state("sensor.sigen_plant_grid_status", "On-Grid")[0] is False
    assert classify_grid_outage_state("binary_sensor.gateway_grid_connected", "off")[0] is True
    assert classify_grid_outage_state("binary_sensor.gateway_grid_connected", "on")[0] is False
    assert classify_grid_outage_state("sensor.grid_voltage", "0.0", {"unit_of_measurement": "V"})[0] is True
    assert classify_grid_outage_state("sensor.grid_voltage", "238.5", {"unit_of_measurement": "V"})[0] is False
    assert classify_grid_outage_state("sensor.grid_freq", "47.2", {"unit_of_measurement": "Hz"})[0] is True
    assert classify_grid_outage_state("sensor.grid_freq", "50.01", {"unit_of_measurement": "Hz"})[0] is False
    assert classify_grid_outage_state("sensor.sigen_plant_grid_status", "unavailable")[0] is None
    assert format_duration_compact(35) == "35s"
    assert format_duration_compact(252) == "4m 12s"

    coord = _make_coordinator(fake_hass, {CONF_INVERTER_BACKEND: INVERTER_BACKEND_VICTRON_GX, CONF_ENABLE_OFF_GRID_IDLE: True})
    coord.controls["off_grid_idle_enable"] = True
    coord.data["grid_switch_debug"] = "Off-Grid (Inverter Only)"
    assert is_intentional_gridiq_island(coord, "sensor.victron_grid_status") is True
    assert is_intentional_gridiq_island(coord, "binary_sensor.victron_grid_lost_alarm") is True
    assert is_intentional_gridiq_island(coord, "sensor.victron_grid_l1_voltage") is False


def test_beta81_short_35s_village_outage_lifecycle_backup_kwh_and_90d_ledger(fake_hass: Any) -> None:
    """Short 35s outage debounces, integrates backed-up kWh & SoC drop, logs to 90-day ledger, and shows dismissible Live banner."""
    from custom_components.gridiq.const import CONF_GRID_OUTAGE_SENSOR
    from custom_components.gridiq.engines.grid_outage import (
        evaluate_grid_outage,
        get_grid_outage_payload,
    )

    eid = "sensor.gateway_grid_status"
    coord = _make_coordinator(fake_hass, {CONF_GRID_OUTAGE_SENSOR: eid})
    coord.data["home_power_kw"] = 3.6
    coord.data["battery_soc"] = 68.0
    fake_hass.states.set(eid, "On-Grid")

    act, tr, dirty = evaluate_grid_outage(coord, now_ts=1000.0)
    assert act is False and tr is False and dirty is False

    fake_hass.states.set(eid, "Off-Grid")
    act, tr, _ = evaluate_grid_outage(coord, now_ts=2000.0)
    assert act is False and tr is False
    act, tr, _ = evaluate_grid_outage(coord, now_ts=2002.5)
    assert act is True and tr is True
    assert coord.data["grid_outage_active"] is True

    coord.data["battery_soc"] = 67.5
    fake_hass.states.set(eid, "On-Grid")
    act, tr, dirty = evaluate_grid_outage(coord, now_ts=2035.0)
    assert act is False and tr is True and dirty is True

    pl = get_grid_outage_payload(coord, now_ts=2040.0)
    assert pl["count_90d"] == 1
    assert pl["banner_visible"] is True
    lo = pl["last_outage"]
    assert lo["duration_sec"] == 35 and lo["duration_label"] == "35s"
    assert lo["backed_up_kwh"] > 0.02
    assert lo["start_soc_pct"] == 68.0 and lo["end_soc_pct"] == 67.5

    coord.storage.dismiss_grid_outage_banner(lo["id"])
    pl2 = get_grid_outage_payload(coord, now_ts=2045.0)
    assert pl2["banner_visible"] is False
    assert pl2["count_90d"] == 1


def test_beta81_90d_storage_pruning_and_conflict_monitor_24h_vs_90d_split(fake_hass: Any) -> None:
    """Adapter log retains 90d while cleanly separating events_24h and events_90d; outages prune cleanly past 90 days."""
    from custom_components.gridiq.engines.conflict_monitor import AdapterConflictMonitor

    coord = _make_coordinator(fake_hass, {})
    now_ts = 2_000_000_000.0
    coord.storage.data["adapter_events"] = [
        {"id": "e1", "adapter": "inverter", "status": "resolved", "last_seen_ts": now_ts - 7200.0},
        {"id": "e2", "adapter": "inverter", "status": "resolved", "last_seen_ts": now_ts - (15 * 86400.0)},
        {"id": "e3", "adapter": "inverter", "status": "resolved", "last_seen_ts": now_ts - (100 * 86400.0)},
    ]
    kept = coord.storage.prune_adapter_events(now_ts=now_ts)
    assert [e["id"] for e in kept] == ["e1", "e2"]

    coord.storage.data["grid_outages"] = [
        {"id": "o1", "start_ts": now_ts - 3600.0, "end_ts": now_ts - 3565.0, "duration_sec": 35, "backed_up_kwh": 0.04},
        {"id": "o2", "start_ts": now_ts - (95 * 86400.0), "end_ts": now_ts - (95 * 86400.0) + 60, "duration_sec": 60, "backed_up_kwh": 0.1},
    ]
    kept_o = coord.storage.prune_grid_outages(now_ts=now_ts)
    assert [o["id"] for o in kept_o] == ["o1"]

    mon = AdapterConflictMonitor(coord)
    pl = mon.get_payload()
    assert "events_24h" in pl and "events_90d" in pl and "grid_outages" in pl


@pytest.mark.asyncio
async def test_beta81_dispatcher_automatic_grid_outage_protection_holds_self_use(fake_hass: Any) -> None:
    """When an involuntary grid outage is active, dispatcher immediately enters Grid Outage Protection (SELF_USE)."""
    from custom_components.gridiq.const import CONF_GRID_OUTAGE_SENSOR
    from custom_components.gridiq.engines.dispatcher import async_execute_dispatch
    from custom_components.gridiq.engines.grid_outage import evaluate_grid_outage

    eid = "binary_sensor.grid_lost_alarm"
    coord = _make_coordinator(
        fake_hass,
        {
            CONF_INVERTER_BACKEND: INVERTER_BACKEND_GENERIC,
            CONF_BATTERY_SOC: "sensor.batt_soc",
            CONF_GRID_OUTAGE_SENSOR: eid,
        },
    )
    fake_hass.states.set("sensor.batt_soc", "65")
    fake_hass.states.set(eid, "on")
    act, _, _ = evaluate_grid_outage(coord, now_ts=5000.0, bypass_debounce=True)
    assert act is True

    await async_execute_dispatch(coord)
    attrs = coord.data.get("target_export_attrs") or {}
    assert attrs.get("export_mode") == "Grid Outage Protection"
    assert attrs.get("grid_connection_mode") == "Grid Lost (Backup)"
    assert attrs.get("grid_outage_active") is True
    assert coord.data.get("target_export_kw") == 0.0


@pytest.mark.asyncio
async def test_beta81_ev_engine_pauses_charging_during_grid_outage(fake_hass: Any) -> None:
    """When grid_outage_active is True, EV controller pauses charging even in Boost Now to protect home backup battery."""
    from custom_components.gridiq.const import EV_BACKEND_ADVISORY
    from custom_components.gridiq.engines.ev_engine import async_run_ev_controller

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_ENABLE_EV: True,
            CONF_EV_CHARGER_BACKEND: EV_BACKEND_ADVISORY,
            CONF_EV_STATUS_ENTITY: "sensor.ev_status",
            CONF_EV_POWER: "sensor.ev_power",
        },
    )
    fake_hass.states.set("sensor.ev_status", "Connected")
    fake_hass.states.set("sensor.ev_power", "0")
    coord.controls["ev_automation_enable"] = True
    coord.controls["ev_mode"] = "Boost Now"
    coord.data["grid_outage_active"] = True

    await async_run_ev_controller(coord)
    assert coord.data.get("ev_status") == "Paused (Grid Outage)"
    assert (coord.data.get("ev_status_attrs") or {}).get("target_amps") == 0


def test_beta81_frontend_outage_banner_24h_90d_toggle_config_and_badge_match() -> None:
    """Verify Live outage banner linking to 90d logs, 24h/90d toggle, config translation & README badge."""
    import json as _json
    import re
    root_dir = Path(__file__).resolve().parents[1]
    base_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-base.js").read_text(encoding="utf-8")
    assert "data-ac-window" in base_js
    assert "Grid Outages (90-Day Backup Record)" in base_js
    assert "_handleGridOutageAction" in base_js

    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "data-open-outage-log" in en_js
    assert "data-outage-dismiss" in en_js
    assert "Grid Outage Protected" in en_js

    en = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "grid_outage_sensor" in en["config"]["step"]["inverter"]["data"]
    assert "grid_outage_sensor" in en["options"]["step"]["inverter"]["data"]

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.82: AUTO-DISCOVERY FOR GRID OUTAGE / BACKUP STATUS SENSOR
# =============================================================================


def test_beta82_discover_grid_outage_sensor_gateway_status_and_strict_exclusions(fake_hass: Any) -> None:
    """discover_grid_outage_sensor finds gateway grid_status / alarm entities and ignores battery/PV/AC-out voltages."""
    from custom_components.gridiq.engines.grid_outage import discover_grid_outage_sensor

    # Seed noisy sensors that must NEVER be matched as grid outage sensors
    fake_hass.states.set("sensor.battery_voltage", "52.4", {"device_class": "voltage", "unit_of_measurement": "V"})
    fake_hass.states.set("sensor.pv_string_1_voltage", "380.0", {"device_class": "voltage", "unit_of_measurement": "V"})
    fake_hass.states.set("sensor.ac_output_voltage", "230.0", {"device_class": "voltage", "unit_of_measurement": "V"})
    fake_hass.states.set("sensor.gridiq_grid_connection_status", "On-Grid")
    fake_hass.states.set("sensor.sigen_plant_grid_status", "On-Grid", {"friendly_name": "Sigen Plant Grid Status"})

    found = discover_grid_outage_sensor(fake_hass, "sigenergy")
    assert found == "sensor.sigen_plant_grid_status"


def test_beta82_victron_offgrid_idle_prefers_grid_voltage_over_grid_lost_alarm(fake_hass: Any) -> None:
    """For Victron GX: normal mode prefers grid_lost alarm; Off-Grid Idle mode prefers grid-side AC-In voltage."""
    from custom_components.gridiq.engines.grid_outage import discover_grid_outage_sensor

    fake_hass.states.set("binary_sensor.victron_grid_lost_alarm", "off", {"friendly_name": "Victron Grid Lost Alarm"})
    fake_hass.states.set("sensor.victron_grid_l1_voltage", "239.2", {"device_class": "voltage", "unit_of_measurement": "V", "friendly_name": "Victron Grid L1 Voltage"})
    fake_hass.states.set("sensor.victron_battery_voltage", "53.1", {"device_class": "voltage", "unit_of_measurement": "V"})

    assert discover_grid_outage_sensor(fake_hass, "victron_gx", off_grid_idle_enabled=False) == "binary_sensor.victron_grid_lost_alarm"
    assert discover_grid_outage_sensor(fake_hass, "victron_gx", off_grid_idle_enabled=True) == "sensor.victron_grid_l1_voltage"


def test_beta82_discover_inverter_entities_populates_grid_outage_sensor_and_badge_match(fake_hass: Any) -> None:
    """discover_inverter_entities automatically populates CONF_GRID_OUTAGE_SENSOR and README test badge stays synced."""
    import re
    from custom_components.gridiq.const import CONF_GRID_OUTAGE_SENSOR
    from custom_components.gridiq.engines.inverter_adapter import discover_inverter_entities

    fake_hass.states.set("sensor.inverter_grid_voltage", "240.1", {"device_class": "voltage", "unit_of_measurement": "V"})
    disc = discover_inverter_entities(fake_hass, INVERTER_BACKEND_GENERIC)
    assert disc.get(CONF_GRID_OUTAGE_SENSOR) == "sensor.inverter_grid_voltage"

    root_dir = Path(__file__).resolve().parents[1]
    cf_txt = (root_dir / "custom_components" / "gridiq" / "config_flow.py").read_text(encoding="utf-8")
    assert "discover_grid_outage_sensor" in cf_txt

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.83: FULL INVERTER FLEET OUTAGE SENSOR AUTO-DISCOVERY COVERAGE
# =============================================================================


def test_beta83_all_non_generic_inverter_backends_registered_in_outage_platform_map() -> None:
    """Every non-generic INVERTER_BACKEND_* ID in registry.py has an exact matching key in _ADAPTER_OUTAGE_PLATFORMS."""
    from custom_components.gridiq.adapters.registry import list_inverter_adapters
    from custom_components.gridiq.const import INVERTER_BACKEND_GENERIC
    from custom_components.gridiq.engines.grid_outage import _ADAPTER_OUTAGE_PLATFORMS

    for adapter in list_inverter_adapters():
        if adapter.adapter_id == INVERTER_BACKEND_GENERIC:
            continue
        assert adapter.adapter_id in _ADAPTER_OUTAGE_PLATFORMS, (
            f"Missing outage discovery platform map entry for {adapter.adapter_id}"
        )


def test_beta83_foxess_solaredge_goodwe_and_sunsynk_outage_sensor_discovery(fake_hass: Any) -> None:
    """Brand-specific FoxESS (r_volt), SolarEdge (binary grid_power / ac_voltage_an), GoodWe (on_grid_voltage/vgrid, never on_grid_mode), and Sunsynk (grid_relay_status) discover cleanly."""
    from custom_components.gridiq.engines.grid_outage import (
        classify_grid_outage_state,
        discover_grid_outage_sensor,
    )

    # 1. FoxESS r_volt (ignoring eps_rvolt backup output!)
    fake_hass.states.set("sensor.foxess_eps_rvolt", "230.0", {"device_class": "voltage", "unit_of_measurement": "V"})
    fake_hass.states.set("sensor.foxess_r_volt", "241.2", {"device_class": "voltage", "unit_of_measurement": "V"})
    assert discover_grid_outage_sensor(fake_hass, "foxess") == "sensor.foxess_r_volt"

    # 2. SolarEdge binary_sensor grid_power (must NOT be blocked by sensor 'power' exclusion)
    fake_hass2 = type(fake_hass)()
    fake_hass2.states.set("sensor.solaredge_grid_power", "1250", {"device_class": "power", "unit_of_measurement": "W"})
    fake_hass2.states.set("binary_sensor.solaredge_grid_power", "on", {"friendly_name": "SolarEdge Grid Power"})
    assert discover_grid_outage_sensor(fake_hass2, "solaredge") == "binary_sensor.solaredge_grid_power"
    assert classify_grid_outage_state("binary_sensor.solaredge_grid_power", "on")[0] is False
    assert classify_grid_outage_state("binary_sensor.solaredge_grid_power", "off")[0] is True

    # 3. SolarEdge AC_Voltage_AN fallback when no binary_sensor exists
    fake_hass3 = type(fake_hass)()
    fake_hass3.states.set("sensor.solaredge_ac_voltage_an", "238.4", {"device_class": "voltage", "unit_of_measurement": "V"})
    assert discover_grid_outage_sensor(fake_hass3, "solaredge") == "sensor.solaredge_ac_voltage_an"

    # 4. GoodWe skips Importing/Exporting on_grid_mode and picks on_grid_voltage / vgrid
    fake_hass4 = type(fake_hass)()
    fake_hass4.states.set("sensor.goodwe_on_grid_mode", "Importing")
    fake_hass4.states.set("sensor.goodwe_on_grid_voltage", "236.5", {"device_class": "voltage", "unit_of_measurement": "V"})
    assert discover_grid_outage_sensor(fake_hass4, "goodwe") == "sensor.goodwe_on_grid_voltage"

    # 5. Sunsynk / Deye grid_relay_status (Open = Outage, Closed = Online)
    fake_hass5 = type(fake_hass)()
    fake_hass5.states.set("sensor.sunsynk_grid_relay_status", "Closed")
    assert discover_grid_outage_sensor(fake_hass5, "sunsynk") == "sensor.sunsynk_grid_relay_status"
    assert classify_grid_outage_state("sensor.sunsynk_grid_relay_status", "Closed")[0] is False
    assert classify_grid_outage_state("sensor.sunsynk_grid_relay_status", "Open")[0] is True


def test_beta83_goodwe_work_mode_and_solax_eps_state_classification() -> None:
    """GoodWe Normal(Off-Grid)/Normal(On-Grid) and SolaX EPS Mode classify cleanly."""
    from custom_components.gridiq.engines.grid_outage import classify_grid_outage_state

    assert classify_grid_outage_state("sensor.goodwe_energy_mode_label", "Normal(Off-Grid)")[0] is True
    assert classify_grid_outage_state("sensor.goodwe_energy_mode_label", "Normal(On-Grid)")[0] is False
    assert classify_grid_outage_state("sensor.solax_run_mode", "EPS Mode")[0] is True


def test_beta83_readme_badge_and_images_match() -> None:
    """Verify README test count badge matches actual pytest count and all docs images are linked."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.84: PER-STRING SOLAR PV (MPPT) AUTO-DISCOVERY, NORMALIZATION & UI
# =============================================================================


def test_beta84_victron_mppt_rs_duplicate_garage_disambiguation_and_yield_pairing(fake_hass: Any) -> None:
    """Victron MPPT RS 450/200 discovers all 4 trackers, disambiguates duplicate 'Garage' names, and pairs daily yields."""
    from custom_components.gridiq.engines.pv_strings import discover_pv_strings

    fake_hass.states.set("sensor.pv_tracker_back_power", "420", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "PV tracker Back power"})
    fake_hass.states.set("sensor.pv_tracker_garage_power", "360", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "PV tracker Garage power"})
    fake_hass.states.set("sensor.pv_tracker_garage_power_2", "390", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "PV tracker Garage power"})
    fake_hass.states.set("sensor.pv_tracker_side_power", "240", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "PV tracker Side power"})
    fake_hass.states.set("sensor.tracker_back_max_power_today", "1200", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "Tracker Back max power today"})
    fake_hass.states.set("sensor.pv_tracker_back_voltage", "310", {"unit_of_measurement": "V", "device_class": "voltage", "friendly_name": "PV tracker Back voltage"})

    fake_hass.states.set("sensor.tracker_back_yield_today", "1.45", {"unit_of_measurement": "kWh", "device_class": "energy", "friendly_name": "Tracker Back yield today"})
    fake_hass.states.set("sensor.tracker_garage_yield_today", "1.10", {"unit_of_measurement": "kWh", "device_class": "energy", "friendly_name": "Tracker Garage yield today"})
    fake_hass.states.set("sensor.tracker_garage_yield_today_2", "1.22", {"unit_of_measurement": "kWh", "device_class": "energy", "friendly_name": "Tracker Garage yield today"})
    fake_hass.states.set("sensor.tracker_side_yield_today", "0.85", {"unit_of_measurement": "kWh", "device_class": "energy", "friendly_name": "Tracker Side yield today"})

    found = discover_pv_strings(fake_hass, INVERTER_BACKEND_VICTRON_GX)
    assert len(found) == 4
    names = [s["name"] for s in found]
    assert names == ["Back", "Garage 1", "Garage 2", "Side"]
    by_name = {s["name"]: s for s in found}
    assert by_name["Back"]["daily_entity"] == "sensor.tracker_back_yield_today"
    assert by_name["Garage 1"]["daily_entity"] == "sensor.tracker_garage_yield_today"
    assert by_name["Garage 2"]["daily_entity"] == "sensor.tracker_garage_yield_today_2"
    assert by_name["Side"]["daily_entity"] == "sensor.tracker_side_yield_today"


def test_beta84_sigenergy_and_standard_numbered_pv_strings_skip_unavailable_and_sentinels(fake_hass: Any) -> None:
    """Sigenergy/standard PV1-PV4 discovery preserves custom roof names and ignores unavailable or 65535W unused MPPTs."""
    from custom_components.gridiq.engines.pv_strings import discover_pv_strings

    fake_hass.states.set("sensor.east_roof_pv1_power", "1.44", {"unit_of_measurement": "kW", "device_class": "power", "friendly_name": "East Roof PV1 Power"})
    fake_hass.states.set("sensor.south_roof_pv2_power", "1.68", {"unit_of_measurement": "kW", "device_class": "power", "friendly_name": "South Roof PV2 Power"})
    fake_hass.states.set("sensor.sigen_pv3_power", "unavailable", {"unit_of_measurement": "kW", "device_class": "power", "friendly_name": "Sigen PV3 Power"})
    fake_hass.states.set("sensor.sigen_pv4_power", "65535", {"unit_of_measurement": "W", "device_class": "power", "friendly_name": "Sigen PV4 Power"})

    found = discover_pv_strings(fake_hass, "sigenergy")
    assert len(found) == 2
    assert found[0]["power_entity"] == "sensor.east_roof_pv1_power"
    assert found[1]["power_entity"] == "sensor.south_roof_pv2_power"
    assert "East Roof" in found[0]["name"]
    assert "South Roof" in found[1]["name"]


def test_beta84_count_disabled_pv_string_entities_in_entity_registry(fake_hass: Any) -> None:
    """count_disabled_pv_string_entities reports disabled Victron/Sigenergy PV tracker sensors cleanly."""
    from types import SimpleNamespace
    from homeassistant.helpers import entity_registry as er
    from custom_components.gridiq.engines.pv_strings import count_disabled_pv_string_entities

    reg = er.EntityRegistry()
    fake_hass._entity_registry = reg
    reg.entities["sensor.pv_tracker_back_power"] = SimpleNamespace(
        entity_id="sensor.pv_tracker_back_power", domain="sensor", platform="victron_gx", disabled_by="integration", original_name="PV tracker Back power"
    )
    reg.entities["sensor.pv_tracker_side_power"] = SimpleNamespace(
        entity_id="sensor.pv_tracker_side_power", domain="sensor", platform="victron_gx", disabled_by="integration", original_name="PV tracker Side power"
    )
    reg.entities["sensor.pv_tracker_back_voltage"] = SimpleNamespace(
        entity_id="sensor.pv_tracker_back_voltage", domain="sensor", platform="victron_gx", disabled_by="integration", original_name="PV tracker Back voltage"
    )
    assert count_disabled_pv_string_entities(fake_hass, INVERTER_BACKEND_VICTRON_GX) == 2


def test_beta84_pv_strings_watts_per_panel_pct_rated_and_local_daily_integration(fake_hass: Any) -> None:
    """get_pv_strings_snapshot computes W/panel, % rated, share %, and local daily kWh fallback cleanly."""
    from custom_components.gridiq.const import CONF_PV_STRINGS
    from custom_components.gridiq.engines.pv_strings import (
        get_pv_strings_snapshot,
        integrate_pv_strings_sample,
    )

    coord = _make_coordinator(
        fake_hass,
        {
            CONF_PV_STRINGS: [
                {"id": "pv1", "name": "East", "power_entity": "sensor.east_pwr", "daily_entity": "sensor.east_kwh", "panels": 8, "panel_wp": 450},
                {"id": "pv2", "name": "West", "power_entity": "sensor.west_pwr", "daily_entity": None, "panels": 10, "panel_wp": 400},
            ]
        },
    )
    fake_hass.states.set("sensor.east_pwr", "1440", {"unit_of_measurement": "W"})
    fake_hass.states.set("sensor.east_kwh", "4.20", {"unit_of_measurement": "kWh"})
    fake_hass.states.set("sensor.west_pwr", "1.00", {"unit_of_measurement": "kW"})

    integrate_pv_strings_sample(coord, now_ts=1000.0)
    integrate_pv_strings_sample(coord, now_ts=1360.0)

    snap = get_pv_strings_snapshot(coord)
    assert snap["count"] == 2
    assert snap["has_panels"] is True and snap["has_rated_wp"] is True
    assert snap["total_kw"] == 2.44

    east, west = snap["strings"]
    assert east["watts_per_panel"] == 180.0
    assert east["pct_rated"] == 40.0
    assert east["daily_kwh"] == 4.20 and east["daily_source"] == "sensor"
    assert west["watts_per_panel"] == 100.0
    assert west["pct_rated"] == 25.0
    assert abs(west["daily_kwh"] - 0.10) < 0.02 and west["daily_source"] == "integrated"
    assert abs(east["share_pct"] + west["share_pct"] - 100.0) < 0.2


def test_beta84_llm_status_includes_pv_strings_when_configured(fake_hass: Any) -> None:
    """build_system_status_payload exposes pv_strings summary under modules when strings are configured."""
    from custom_components.gridiq.llm_api import build_system_status_payload

    coord = _make_coordinator(fake_hass, {})
    coord.data["pv_strings"] = {
        "count": 2,
        "total_kw": 2.44,
        "total_daily_kwh": 6.5,
        "strings": [{"name": "East", "power_kw": 1.44, "watts_per_panel": 180.0}],
    }
    st = build_system_status_payload(coord)
    assert st["modules"]["pv_strings"]["count"] == 2
    assert st["modules"]["pv_strings"]["strings"][0]["name"] == "East"


def test_beta84_frontend_pv_strings_boxed_chips_solar_card_translations_and_badge_match() -> None:
    """Verify Boxed View PV string chips, Solar tab comparison card + 3-way toggle, config translations & README badge."""
    import json as _json
    import re
    root_dir = Path(__file__).resolve().parents[1]
    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "_renderBoxedPvStringsChipsHtml" in en_js
    assert "_renderSolarStringsComparisonBody" in en_js
    assert "data-pv-str-metric" in en_js
    assert "Per Panel (W/p)" in en_js and "% Rated" in en_js
    assert "r.panels > 0 && r.panelWp > 0" in en_js

    en = _json.loads((root_dir / "custom_components" / "gridiq" / "translations" / "en.json").read_text(encoding="utf-8"))
    assert "pv_strings" in en["options"]["step"]["init"]["menu_options"]
    assert "pv_str_1_panels" in en["options"]["step"]["pv_strings"]["data"]
    assert "pv_str_8_wp" in en["options"]["step"]["pv_strings"]["data"]

    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.85: PV STRING BAR SCALES, 5-TAB ENERGY LAYOUT (LEARNING/SETTINGS) & COP 3D AXES
# =============================================================================


def test_beta85_pv_string_comparison_absolute_bar_scales_and_ticks() -> None:
    """PV string bars use sharePct for Total (kW), W/p vs maxPanelWp for Per Panel, and true 0-100% with 25/50/75 ticks for % Rated."""
    root_dir = Path(__file__).resolve().parents[1]
    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert "rawPct = r.pctRated;" in en_js
    assert "rawPct = (r.wPerPanel / Math.max(50, maxPanelWp)) * 100;" in en_js
    assert "rawPct = r.sharePct;" in en_js
    assert "left:25%" in en_js and "left:50%" in en_js and "left:75%" in en_js
    assert "Bar scale: % share of live total PV" in en_js


def test_beta85_energy_card_five_tab_reorg_agenda_rates_solar_accordions_and_learning_tab() -> None:
    """Energy card exposes Live | Agenda | Solar | Learning | Settings, folds Rates into Agenda, and moves 3D Sky Map into Learning."""
    root_dir = Path(__file__).resolve().parents[1]
    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert '<button class="tab-btn" data-tab="live">Live</button>' in en_js
    assert '<button class="tab-btn" data-tab="agenda">Agenda</button>' in en_js
    assert '<button class="tab-btn" data-tab="solar">Solar</button>' in en_js
    assert '<button class="tab-btn" data-tab="learning">Learning</button>' in en_js
    assert '<button class="tab-btn" data-tab="controls">Settings</button>' in en_js
    assert 'data-tab="rates"' not in en_js

    lrn_sec = en_js.split("_renderLearningTab() {", 1)[1].split("_ensureShell(", 1)[0]
    assert "Battery Health &amp; Learning" in lrn_sec
    assert "Household Load Learning" in lrn_sec
    assert "Solar Shading &amp; 3D Sky Map" in lrn_sec
    assert "if (this._isSolcastEnabled())" in lrn_sec

    ctrl_sec = en_js.split("_renderControlsTab() {", 1)[1].split("_renderLearningTab(", 1)[0]
    assert "wrapAcc('learning'" not in ctrl_sec
    assert "wrapAcc('load'" not in ctrl_sec

    assert "data-sol-sec=" in en_js
    assert "Import &amp; Export Rates Curve" in en_js


def test_beta85_thermal_card_cop_3d_surface_explicit_outdoor_and_flow_axis_labels() -> None:
    """Real-World Space COP 3D map explicitly labels Outdoor Temp (°C) and Flow Temp (°C) axes with H=305 non-overlapping framing."""
    root_dir = Path(__file__).resolve().parents[1]
    th_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    cop_sec = th_js.split("_buildCopSurface3DSvg(", 1)[1].split("_buildCopHeatmap2D(", 1)[0]
    assert "const H = 305;" in cop_sec
    assert "Flow Temp (°C) →" in cop_sec
    assert "← Outdoor Temp (°C)" in cop_sec


def test_beta85_readme_badge_and_docs_images_match() -> None:
    """Verify README test count badge matches actual pytest count and all docs images remain linked."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.86: HOTFIX STRAY COMMA & LEARNING TAB WATCH-CONFIG PROPERTIES IN ENERGY CARD
# =============================================================================


def test_beta86_energy_card_no_stray_commas_and_valid_learning_watch_properties() -> None:
    """Prevent SyntaxError stray commas in object literals and verify Learning tab watches valid battery/solar properties."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    en_js = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")

    # Never allow adjacent commas inside object literals like `system: false,\n , solar_sky: true`
    assert not re.search(r",\s*,|\{\s*,", en_js), "Stray comma detected in gridiq-energy-card.js"
    assert "solar_sky: true," in en_js

    # Learning tab watch config must reference real constructor properties (_curveDir, _curveView, _surfYaw, _surfPitch, _solarDampData)
    assert "_battLearnView" not in en_js
    assert "_battSurfYaw" not in en_js
    assert "_battSurfPitch" not in en_js
    assert "_solarDampingData" not in en_js
    assert "this._surfYaw.toFixed(2)" in en_js
    assert "this._solarDampData" in en_js


# =============================================================================
# BETA.87: MOVING FROM PREDBAT GUIDE & CARD NAVIGATION / TAB ALIGNMENT
# =============================================================================


def test_beta87_moving_from_predbat_guide_exists_linked_and_current() -> None:
    """Verify docs/MOVING_FROM_PREDBAT.md exists, is linked from README.md, and covers Shadow Mode, Stochastic DP & cutover."""
    root_dir = Path(__file__).resolve().parents[1]
    guide_p = root_dir / "docs" / "MOVING_FROM_PREDBAT.md"
    assert guide_p.exists()
    guide_txt = guide_p.read_text(encoding="utf-8")
    for token in (
        "Shadow Mode",
        "pv_metric10_weight",
        "load_scaling10",
        "binary_sensor.predbat_car_charging_slot",
        "Grid Outage Protection",
        "Where GridIQ Goes Further (In Plain English)",
        "Per-String Solar (MPPT) Comparison",
        "Safe 5-Step Cutover Checklist",
    ):
        assert token in guide_txt, f"Missing {token!r} in docs/MOVING_FROM_PREDBAT.md"

    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert "docs/MOVING_FROM_PREDBAT.md" in rm_txt


def test_beta87_energy_savings_deeplink_and_thermal_tab_alignment() -> None:
    """Boxed Verified Savings jumps to Agenda Savings Ledger, Off-Grid Generator jumps to Settings, and Thermal tabs align to Live | Prediction | Settings | Learning."""
    import re
    root_dir = Path(__file__).resolve().parents[1]
    en_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-energy-card.js").read_text(encoding="utf-8")
    assert 'data-gvis="box-savings" data-nav="savings"' in en_txt
    assert 'data-gvis="box-savings" data-nav="controls"' in en_txt
    assert not re.search(r",\s*,|\{\s*,", en_txt)

    th_txt = (root_dir / "custom_components" / "gridiq" / "frontend" / "gridiq-thermal-card.js").read_text(encoding="utf-8")
    assert 'data-thermal-sub="overview">Live</button>' in th_txt
    assert 'data-thermal-sub="tuning">Settings</button>' in th_txt

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt


# =============================================================================
# BETA.88: FINAL DOCS SWEEP, NEW FLAGSHIP SCREENSHOTS & THERMAL TAB CI FIX
# =============================================================================


def test_beta88_final_docs_sweep_new_screenshots_and_jargon_free_predbat_guide() -> None:
    """Verify all 4 new flagship screenshots are linked in README & Predbat guide, jargon stays clean, and badge matches."""
    import re

    root_dir = Path(__file__).resolve().parents[1]
    rm_txt = (root_dir / "README.md").read_text(encoding="utf-8")
    mv_txt = (root_dir / "docs" / "MOVING_FROM_PREDBAT.md").read_text(encoding="utf-8")

    for img in (
        "solar-pv-strings.png",
        "energy-learning-tab.png",
        "ev-learning-3d.png",
        "grid-outage-log.png",
    ):
        assert f"docs/images/{img}" in rm_txt, f"README.md missing docs/images/{img}"
        assert f"images/{img}" in mv_txt, f"docs/MOVING_FROM_PREDBAT.md missing images/{img}"

    # Verify updated tab terminology in README
    assert "**Settings → Dispatch & Strategy Controls**" in rm_txt
    assert "**Learning → Household Load Learning**" in rm_txt
    assert "**Settings → System Actions & Adapter Health**" in rm_txt
    assert "**Live**, **Prediction** (24h/48h), **Settings**, and **Learning**" in rm_txt

    # Ensure docs/MOVING_FROM_PREDBAT.md stays free of banned developer jargon
    for pat in (r"\bbrand-agnostic\b", r"\bone-shot\b", r"\bsentinel\b", r"\bdebounc(?:e|ed|es|ing)\b"):
        assert not re.search(pat, mv_txt, re.I), f"Banned jargon {pat} found in docs/MOVING_FROM_PREDBAT.md"

    # Full docs/images parity & README test badge match
    imgs_dir = root_dir / "docs" / "images"
    all_imgs = {p.name for p in imgs_dir.iterdir() if p.is_file()}
    refs = set()
    for d in ("README.md", "docs/QUICK_START.md", "docs/USER_GUIDE.md", "docs/HARDWARE_GUIDE.md", "docs/MOVING_FROM_PREDBAT.md"):
        dtxt = (root_dir / d).read_text(encoding="utf-8")
        for r in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", dtxt):
            if not r.startswith("http"):
                refs.add(Path(r).name)
    assert all_imgs == refs, f"Unlinked={all_imgs - refs}, Missing={refs - all_imgs}"

    tp_txt = (root_dir / "tests" / "test_hardware_safety.py").read_text(encoding="utf-8")
    actual_tests = len(re.findall(r"^(?:async )?def (test_\w+)\(", tp_txt, re.M))
    assert f"pytest-{actual_tests}%20passing" in rm_txt
    assert f"**{actual_tests} `pytest` tests**" in rm_txt
