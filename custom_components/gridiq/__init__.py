"""The GridIQ Energy Controller integration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_DHW_CYLINDER_TEMP,
    CONF_EDDI_POWER,
    CONF_ENABLE_HEAT_PUMP,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_EV_POWER,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_GRID_SWITCH_POSITION,
    CONF_HEAT_PUMP_POWER,
    CONF_HOME_POWER,
    CONF_INDOOR_TEMP,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_NET_COST_TODAY,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OUTDOOR_TEMP,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    DOMAIN,
    FRONTEND_SCRIPT_URL,
    VERSION,
)
from .coordinator import GridIQCoordinator
from .storage import GridIQStorage

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.BUTTON,
]

# Maps config_flow keys directly to gridiq-card.js entity keys
_CONFIG_TO_CARD_KEYS: dict[str, str] = {
    CONF_BATTERY_SOC: "battery_soc",
    CONF_BATTERY_POWER: "battery_power",
    CONF_PV_POWER: "pv_power",
    CONF_PV_DAILY: "pv_daily",
    CONF_GRID_POWER: "grid_power",
    CONF_GRID_IMPORT_DAILY: "grid_import_daily",
    CONF_GRID_EXPORT_DAILY: "grid_export_daily",
    CONF_GRID_SWITCH_POSITION: "grid_switch_position",
    CONF_HOME_POWER: "home_power",
    CONF_SOLCAST_TODAY: "solcast_today",
    CONF_SOLCAST_TOMORROW: "solcast_tomorrow",
    CONF_AGILE_IMPORT_RATES: "agile_import_rates",
    CONF_AGILE_EXPORT_RATES: "agile_export_rates",
    CONF_PHASE_L1: "phase_l1",
    CONF_PHASE_L2: "phase_l2",
    CONF_PHASE_L3: "phase_l3",
    CONF_HEAT_PUMP_POWER: "heat_pump_power",
    CONF_EV_POWER: "ev_power",
    CONF_EDDI_POWER: "eddi_power",
    CONF_NET_COST_TODAY: "net_cost_today",
    CONF_ACTUAL_SPEND_TODAY: "actual_spend_today",
    CONF_ACTUAL_REBATE_TODAY: "actual_rebate_today",
    CONF_FREE_ENERGY_CALENDAR: "free_energy_calendar",
    CONF_INTELLIGENT_DISPATCHING: "intelligent_dispatching",
    CONF_OFFPEAK_SCHEDULE: "octopus_off_peak",
    CONF_INDOOR_TEMP: "indoor_temp",
    CONF_OUTDOOR_TEMP: "outdoor_temp",
    CONF_DHW_CYLINDER_TEMP: "dhw_cylinder_temp",
}

# Maps native integration unique_id suffixes to gridiq-card.js entity keys
_NATIVE_KEY_TO_CARD_KEY: dict[str, str] = {
    # Sensors
    "target_export_kw": "dispatcher_sensor",
    "modbus_export_register": "modbus_register",
    "overnight_target_soc": "overnight_target",
    "tariff_comparison_simulator": "simulator_sensor",
    "daily_energy_hourly_usage": "daily_usage_hourly",
    "active_import_rate": "active_import_rate",
    "active_export_rate": "active_export_rate",
    "daily_electricity_spend": "actual_spend_today",
    "daily_electricity_rebate": "actual_rebate_today",
    "daily_net_electricity_cost": "net_cost_today",
    "active_target_temperature": "active_target_temp",
    "predicted_heatpump_load": "predicted_hp",
    "predicted_hp_off_peak_usage": "hp_offpeak_usage",
    "predicted_hp_on_peak_usage": "hp_peak_usage",
    "home_htc": "home_htc",
    "home_thermal_mass": "home_thermal_mass",
    "solar_gain_coefficient": "solar_gain_coeff",
    "solar_calibrator_status": "solar_calibrator_status",
    "dhw_optimization_result": "dhw_result",
    # Switches
    "dispatcher": "dispatcher_enable",
    "off_grid_idle": "off_grid_idle_enable",
    "solcast_api_write": "damping_write_enable",
    "hp_battery_quarantine": "hp_quarantine",
    "mpc_master_switch": "mpc_master_switch",
    "dhw_auto_schedule": "dhw_auto_schedule",
    "solar_calibration_armed": "solar_cal_armed",
    "thermal_decay_armed": "decay_cal_armed",
    # Numbers
    "battery_size": "battery_capacity",
    "end_of_day_min_soc": "min_target_soc",
    "max_charge_rate": "max_charge_rate",
    "free_energy_import_cap": "free_energy_cap",
    "idle_export_buffer": "idle_export_buffer",
    "solar_forecast_derate": "solar_derate",
    "peak_buy_price": "peak_buy_price",
    "offpeak_buy_price": "offpeak_buy_price",
    "flat_export_rebate": "flat_export_price",
    "standing_charge": "standing_charge",
    "minimum_profit_margin": "arbitrage_margin",
    "round_trip_efficiency": "round_trip_efficiency",
    "charge_confidence_bias": "confidence_bias",
    "optimizer_export_penalty": "opt_weight_export",
    "optimizer_min_soc_priority": "opt_weight_soc",
    "damping_history_days": "damping_history",
    "damping_delta_scale": "damping_delta_scale",
    "target_temp_offpeak": "target_temp_offpeak",
    "target_temp_day": "target_temp_day",
    "target_temp_cooling": "target_temp_cooling",
    "hp_heating_curve": "hp_heating_curve",
    "hp_summer_cutoff": "hp_summer_cutoff",
    "hp_max_output": "hp_max_output",
    "dhw_setpoint": "dhw_setpoint",
    "dhw_volume": "dhw_volume",
    "solar_cal_alpha": "solar_cal_alpha",
    "design_htc": "design_htc",
    # Selects
    "tariff_strategy": "tariff_strategy",
    "victron_mode": "victron_mode",
    "ess_min_soc": "ess_min_soc",
    "hp_room_temp_mod": "hp_room_mod",
    "eddi_boost_target": "eddi_boost_target",
    # Buttons
    "dispatch_now": "btn_dispatch_now",
    "calc_target": "btn_calc_target",
    "find_kernel": "btn_find_kernel",
    "tune_solcast": "btn_tune_solcast",
    "run_tariff_sim": "btn_run_tariff_sim",
    "predict_hp": "btn_predict_hp",
    "optimize_dhw": "btn_optimize_dhw",
    "boost_dhw": "btn_boost_dhw",
    "start_decay_test": "btn_start_decay_test",
    "run_step_test": "btn_run_step_test",
    "run_emitter_test": "btn_run_emitter_test",
}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_config",
        vol.Optional("entry_id"): str,
    }
)
@callback
def _ws_get_config(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return dynamic entity mappings and storage telemetry to GridIQ cards."""
    domain_data = hass.data.get(DOMAIN, {})
    coordinators: dict[str, GridIQCoordinator] = {
        k: v for k, v in domain_data.items() if isinstance(v, GridIQCoordinator)
    }
    if not coordinators:
        connection.send_error(msg["id"], "not_found", "No active GridIQ entry found")
        return

    req_id = msg.get("entry_id")
    coordinator = coordinators.get(req_id) if req_id else next(iter(coordinators.values()))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", f"GridIQ entry {req_id} not found")
        return

    entities: dict[str, str] = {}

    # 1. Native integration entities resolved live from Home Assistant Entity Registry
    #    (Populated first so explicit external billing overrides in Options Flow take precedence)
    ent_reg = er.async_get(hass)
    prefix = f"{coordinator.entry.entry_id}_"
    for reg_entry in er.async_entries_for_config_entry(ent_reg, coordinator.entry.entry_id):
        uid = reg_entry.unique_id or ""
        if uid.startswith(prefix):
            suffix = uid[len(prefix) :]
            card_key = _NATIVE_KEY_TO_CARD_KEY.get(suffix)
            if card_key:
                entities[card_key] = reg_entry.entity_id

    # 2. User-selected entities & explicit external overrides from Config Flow / Options Flow
    cfg = coordinator.config
    for conf_key, card_key in _CONFIG_TO_CARD_KEYS.items():
        val = cfg.get(conf_key)
        if val:
            entities[card_key] = str(val)

    # 3. Room temperature sensors configured in Thermal step
    rooms: list[dict[str, str]] = []
    for room_eid in cfg.get(CONF_ROOM_TEMP_SENSORS, []) or []:
        st = hass.states.get(room_eid)
        fname = (
            st.attributes.get("friendly_name", room_eid)
            if st is not None
            else room_eid.split(".")[-1].replace("_", " ").title()
        )
        short_name = str(fname).replace(" Temperature", "").replace(" temperature", "").strip()
        rooms.append({"name": short_name, "entity": str(room_eid)})

    storage_data = coordinator.storage.data
    connection.send_result(
        msg["id"],
        {
            "entry_id": coordinator.entry.entry_id,
            "entities": entities,
            "rooms": rooms,
            "features": {
                "three_phase": coordinator.is_three_phase,
                "heat_pump": coordinator.heat_pump_enabled,
                "off_grid_idle": bool(cfg.get(CONF_ENABLE_OFF_GRID_IDLE, False)),
                "solcast": coordinator.solcast_enabled,
            },
            "home_tau": float(storage_data.get("home_tau", 94.0)),
            "tau_runs": list(storage_data.get("tau_runs", [])),
            "solar_gain_runs": list(storage_data.get("solar_gain_runs", [])),
            "cal_test_active": bool(coordinator.controls.get("cal_test_active", False)),
        },
    )


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve frontend/gridiq-card.js and load it into the HA frontend."""
    if hass.data[DOMAIN].get("_frontend_registered"):
        return

    frontend_file = Path(__file__).parent / "frontend" / "gridiq-card.js"
    exists = await hass.async_add_executor_job(frontend_file.exists)
    if not exists:
        _LOGGER.warning(
            "GridIQ frontend bundle not found at %s; cards will not be registered",
            frontend_file,
        )
        return

    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_SCRIPT_URL, str(frontend_file), cache_headers=False)]
        )
    except RuntimeError:
        # Static path already registered on reload
        pass

    versioned_url = f"{FRONTEND_SCRIPT_URL}?v={VERSION}"
    add_extra_js_url(hass, versioned_url)
    hass.data[DOMAIN]["_frontend_registered"] = True
    _LOGGER.info("Registered GridIQ frontend module: %s", versioned_url)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridIQ Energy Controller from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    if not hass.data[DOMAIN].get("_ws_registered"):
        websocket_api.async_register_command(hass, _ws_get_config)
        hass.data[DOMAIN]["_ws_registered"] = True

    await _async_register_frontend(hass)

    storage = GridIQStorage(hass)
    await storage.async_load()

    coordinator = GridIQCoordinator(hass, entry, storage)
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_setup_listeners()

    _async_register_services(hass, coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


def _async_register_services(hass: HomeAssistant, coordinator: GridIQCoordinator) -> None:
    """Register GridIQ domain services for automations and dashboard buttons."""

    async def handle_dispatch(call: ServiceCall) -> None:
        await coordinator.async_run_dispatcher()

    async def handle_overnight(call: ServiceCall) -> None:
        await coordinator.async_calculate_overnight_target()

    async def handle_tariff_sim(call: ServiceCall) -> None:
        await coordinator.async_run_tariff_simulation()

    async def handle_kernel(call: ServiceCall) -> None:
        await coordinator.async_find_best_kernel()

    async def handle_damping(call: ServiceCall) -> None:
        await coordinator.async_update_solar_damping()

    async def handle_hp_predict(call: ServiceCall) -> None:
        await coordinator.async_predict_heatpump_load()

    async def handle_dhw_sim(call: ServiceCall) -> None:
        await coordinator.async_optimize_dhw()

    async def handle_dhw_boost(call: ServiceCall) -> None:
        await coordinator.async_trigger_dhw_boost()

    services = {
        "dispatch_now": handle_dispatch,
        "calculate_overnight_target": handle_overnight,
        "run_tariff_simulation": handle_tariff_sim,
        "find_best_kernel": handle_kernel,
        "tune_solcast": handle_damping,
        "predict_heatpump_load": handle_hp_predict,
        "optimize_dhw": handle_dhw_sim,
        "boost_dhw": handle_dhw_boost,
    }
    for srv_name, handler in services.items():
        if not hass.services.has_service(DOMAIN, srv_name):
            hass.services.async_register(DOMAIN, srv_name, handler)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a GridIQ config entry."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_unload_listeners()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok
