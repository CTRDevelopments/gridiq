"""The GridIQ Energy Controller integration."""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    config_validation as cv,
    entity_registry as er,
    service as ha_service,
)

from .adapters.registry import (
    get_active_capabilities,
    resolve_charger_adapter,
    resolve_heatpump_adapter,
)
from .adapters.tariffs import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    DEFAULT_COMPARE_TARIFF_PAIRINGS,
    UK_DNO_REGIONS,
    get_pairing,
)
from .const import (
    CONF_HOME_FLOOR_AREA_M2,
    CONF_PHASE_MODE,
    CONF_GRID_POWER_L3,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L1,
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_INVERT_BATTERY_POWER,
    CONF_LUX_BATTERY_CHARGE_POWER,
    CONF_LUX_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_TEMP,
    CONF_COMPARE_TARIFF_PAIRINGS,
    CONF_DHW_CYLINDER_TEMP,
    CONF_DHW_SCHEDULE_ENTITY,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    CONF_EV_EXTRA_VEHICLES,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    CONF_AXLE_DISPATCH_MODE,
    CONF_AXLE_EVENT_ENTITY,
    CONF_ENABLE_AXLE_VPP,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_OCTOPLUS_POINTS_ENTITY,
    CONF_POWER_DOWN_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_OUTAGE_SENSOR,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HOME_POWER,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_COMPRESSOR_UTIL,
    CONF_HP_COP_HC,
    CONF_HP_COP_HWC,
    CONF_HP_DIAG_COMPRESSOR_HOURS,
    CONF_HP_DIAG_COMPRESSOR_STARTS,
    CONF_HP_OPERATING_STATE,
    CONF_HP_DIAG_ENERGY_INTEGRAL,
    CONF_HP_DIAG_WATER_PRESSURE,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_SMART_SLOT_SENSOR,
    CONF_SMART_CHARGE_SWITCH,
    CONF_INVERT_GRID_POWER,
    CONF_NET_COST_TODAY,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OUTDOOR_TEMP,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PV_DAILY,
    CONF_PV_STRINGS,
    CONF_PV_POWER,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SMART_SLOT_CAP_HOURS,
    CONF_SMART_SLOT_PASSIVE_WALLBOX,
    CONF_SMART_SLOT_VERIFY_EV_DRAW,
    CONF_SMART_SLOT_WHOLE_HOUSE,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_STANDING_CHARGE_SENSOR,
    CONF_TARIFF_POSTCODE,
    CONF_TARIFF_REGION,
    DEFAULT_DESIGN_HTC,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_HEATPUMP_MODEL,
    DEFAULT_SMART_SLOT_CAP_HOURS,
    DEFAULT_SMART_SLOT_PASSIVE_WALLBOX,
    DEFAULT_SMART_SLOT_VERIFY_EV_DRAW,
    DEFAULT_SMART_SLOT_WHOLE_HOUSE,
    DEFAULT_TARIFF_REGION,
    DOMAIN,
    EV_WIRING_AC_OUT,
    FRONTEND_SCRIPT_URL,
    PHASE_THREE,
    VERSION,
)
from .coordinator import GridIQCoordinator
from .engines.battery_learner import get_battery_learning_payload
from .engines.flexibility import (
    async_join_flexibility_event,
    async_leave_flexibility_event,
    get_flexibility_payload,
)
from .engines.load_forecaster import get_load_learning_payload, get_shadow_mode_status
from .engines.commissioning import (
    async_commissioning_action,
    async_start_commissioning,
    get_commissioning_state,
)
from .engines.savings_ledger import get_savings_ledger_payload, publish_ledger_sensor_state
from .adapters.solar import build_solar_forecast_snapshot
from .engines.solar_damping import get_solar_damping_payload
from .engines.annual_simulator import (
    async_delete_annual_run,
    async_run_annual_simulation,
    async_run_annual_tournament,
    async_run_seasonal_playbook,
    async_save_annual_run,
    get_annual_progress,
    get_annual_state,
)
from .engines.plan_overrides import (
    PLAN_OVERRIDE_PRESETS,
    async_clear_plan_override,
    async_set_plan_override,
    get_plan_override_payload,
)
from .engines.what_if import (
    async_apply_safe_strategy,
    async_optimize_daily_strategy,
    async_run_what_if,
    get_optimize_progress,
    get_what_if_defaults,
)
from .engines.heatpump_profiles import get_heatpump_models_by_manufacturer, get_profile_summary
from .engines.offgrid_generator import async_log_generator_service
from .engines.thermal_learner import (
    async_bootstrap_thermal_learner_from_history,
    async_reset_thermal_learner,
    get_thermal_learner_payload,
    get_thermal_learning_state,
)
from .engines.helpers import get_offpeak_windows
from .storage import GridIQStorage

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.BUTTON,
]

_LEGACY_HOUR_HELPER_NAMES: tuple[str, ...] = (
    "12am", "1am", "2am", "3am", "4am", "5am", "6am", "7am", "8am", "9am", "10am", "11am",
    "12pm", "1pm", "2pm", "3pm", "4pm", "5pm", "6pm", "7pm", "8pm", "9pm", "10pm", "11pm",
)

# Maps config_flow keys directly to GridIQ frontend card entity keys
_CONFIG_TO_CARD_KEYS: dict[str, str] = {
    CONF_BATTERY_SOC: "battery_soc",
    CONF_BATTERY_POWER: "battery_power",
    CONF_BATTERY_CHARGE_POWER: "battery_charge_power",
    CONF_BATTERY_DISCHARGE_POWER: "battery_discharge_power",
    CONF_BATTERY_TEMP: "battery_temperature",
    CONF_PV_POWER: "pv_power",
    CONF_PV_DAILY: "pv_daily",
    CONF_GRID_POWER: "grid_power",
    CONF_GRID_IMPORT_DAILY: "grid_import_daily",
    CONF_GRID_EXPORT_DAILY: "grid_export_daily",
    CONF_GRID_SWITCH_POSITION: "grid_switch_position",
    CONF_GRID_OUTAGE_SENSOR: "grid_outage_sensor",
    CONF_HOME_POWER: "home_power",
    CONF_SOLCAST_TODAY: "solcast_today",
    CONF_SOLCAST_TOMORROW: "solcast_tomorrow",
    CONF_IMPORT_RATE_SENSOR: "import_rate_sensor",
    CONF_EXPORT_RATE_SENSOR: "export_rate_sensor",
    CONF_STANDING_CHARGE_SENSOR: "standing_charge_sensor",
    CONF_PHASE_L1: "phase_l1",
    CONF_PHASE_L2: "phase_l2",
    CONF_PHASE_L3: "phase_l3",
    CONF_HEAT_PUMP_POWER: "heat_pump_power",
    CONF_HP_THERMAL_POWER: "hp_thermal_power",
    CONF_HP_FLOW_TEMP: "hp_flow_temp",
    CONF_HP_RETURN_TEMP: "hp_return_temp",
    CONF_HP_FLOW_RATE: "hp_flow_rate",
    CONF_HP_COMPRESSOR_UTIL: "hp_compressor_util",
    CONF_HP_COMPRESSOR_SPEED: "hp_compressor_speed",
    CONF_HP_FLOW_TARGET_BASELINE: "hp_flow_target_baseline",
    CONF_HP_COP_HC: "hp_cop_hc",
    CONF_HP_COP_HWC: "hp_cop_hwc",
    CONF_HP_DIAG_ENERGY_INTEGRAL: "hp_diag_energy_integral",
    CONF_HP_DIAG_WATER_PRESSURE: "hp_diag_water_pressure",
    CONF_HP_DIAG_COMPRESSOR_HOURS: "hp_diag_compressor_hours",
    CONF_HP_DIAG_COMPRESSOR_STARTS: "hp_diag_compressor_starts",
    CONF_HP_OPERATING_STATE: "hp_operating_state",
    CONF_HP_CLIMATE_ENTITY: "hp_climate_entity",
    CONF_HP_WATER_HEATER_ENTITY: "hp_water_heater_entity",
    CONF_DIVERTER_BOOST_ENTITY: "diverter_boost_entity",
    CONF_DIVERTER_STATUS_ENTITY: "diverter_status_entity",
    CONF_EV_POWER: "ev_power",
    CONF_DIVERTER_POWER: "diverter_power",
    CONF_NET_COST_TODAY: "net_cost_today",
    CONF_ACTUAL_SPEND_TODAY: "actual_spend_today",
    CONF_ACTUAL_REBATE_TODAY: "actual_rebate_today",
    CONF_FREE_ENERGY_CALENDAR: "free_energy_calendar",
    CONF_POWER_DOWN_CALENDAR: "power_down_calendar",
    CONF_OCTOPLUS_POINTS_ENTITY: "octoplus_points_entity",
    CONF_AXLE_EVENT_ENTITY: "axle_event_entity",
    CONF_SMART_SLOT_SENSOR: "smart_slot_sensor",
    CONF_SMART_CHARGE_SWITCH: "smart_charge_switch",
    CONF_OFFPEAK_SCHEDULE: "octopus_off_peak",
    CONF_INDOOR_TEMP: "indoor_temp",
    CONF_OUTDOOR_TEMP: "outdoor_temp",
    CONF_DHW_CYLINDER_TEMP: "dhw_cylinder_temp",
    CONF_DHW_SCHEDULE_ENTITY: "dhw_schedule_entity",
    # EV Charger Hardware Telemetry & Controls
    CONF_EV_STATUS_ENTITY: "ev_charger_status",
    CONF_EV_SESSION_ENERGY_ENTITY: "ev_session_energy",
    CONF_EV_POWER_L1: "ev_power_l1",
    CONF_EV_POWER_L2: "ev_power_l2",
    CONF_EV_POWER_L3: "ev_power_l3",
    CONF_EV_CHARGE_SWITCH_ENTITY: "ev_charge_switch",
    CONF_EV_CURRENT_LIMIT_ENTITY: "ev_current_limit",
    CONF_EV_MODE_ENTITY: "ev_charger_mode",
    CONF_EV_DISPLAY_CONTROL_SENSOR: "ev_display_control_sensor",
}

# Maps native integration unique_id suffixes to GridIQ frontend card entity keys
_NATIVE_KEY_TO_CARD_KEY: dict[str, str] = {
    # Sensors
    "total_home_power": "home_power",
    "total_grid_power": "grid_power",
    "daily_grid_import": "grid_import_daily",
    "daily_grid_export": "grid_export_daily",
    "target_export_kw": "dispatcher_sensor",
    "inverter_dispatch_command": "dispatch_command",
    "grid_switch_debug": "grid_switch_debug",
    "overnight_target_soc": "overnight_target",
    "tariff_comparison_simulator": "simulator_sensor",
    "daily_energy_hourly_usage": "daily_usage_hourly",
    "learned_battery_capacity": "learned_battery_capacity",
    "learned_battery_rte": "learned_battery_rte",
    "phase_assist_status": "phase_assist_status",
    "smart_loads_status": "smart_loads_status",
    "solar_damping_status": "solar_damping_status",
    "active_import_rate": "active_import_rate",
    "active_export_rate": "active_export_rate",
    "daily_electricity_spend": "actual_spend_today",
    "daily_electricity_rebate": "actual_rebate_today",
    "daily_net_electricity_cost": "net_cost_today",
    "yesterday_optimization_score": "yesterday_score",
    "verified_30d_savings": "verified_30d_savings",
    "active_target_temperature": "active_target_temp",
    "predicted_heatpump_load": "predicted_hp",
    "predicted_hp_off_peak_usage": "hp_offpeak_usage",
    "predicted_hp_on_peak_usage": "hp_peak_usage",
    "home_htc": "home_htc",
    "home_thermal_mass": "home_thermal_mass",
    "solar_gain_coefficient": "solar_gain_coeff",
    "solar_calibrator_status": "solar_calibrator_status",
    "dhw_optimization_result": "dhw_result",
    # EV Sensors
    "ev_charging_status": "ev_status_sensor",
    "ev_detected_vehicle": "ev_detected_vehicle",
    "ev_session_cost": "ev_session_cost",
    "ev_smart_slot_hours": "ev_smart_slot_hours",
    "ev_planned_charge_slot_active": "ev_planned_slot_sensor",
    "ev2_planned_charge_slot_active": "ev2_planned_slot_sensor",
    # Switches
    "dispatcher": "dispatcher_enable",
    "shadow_mode": "shadow_mode",
    "off_grid_idle": "off_grid_idle_enable",
    "peak_arbitrage_topup": "peak_arbitrage_topup",
    "weekly_balance_enabled": "weekly_balance_enabled",
    "manual_rate_override": "manual_rate_override",
    "apply_learned_battery": "apply_learned_battery",
    "battery_preheat_enable": "battery_preheat_enable",
    "phase_assist_alerts": "phase_assist_alerts",
    "smart_load_forecaster": "smart_load_forecaster",
    "load_forecast_scaling": "load_forecast_scaling",
    "load_drift_cap": "load_drift_cap",
    "daily_auto_optimize_strategy": "daily_auto_optimize_strategy",
    "strategy_appetite_pct": "strategy_appetite_pct",
    "solcast_api_write": "damping_write_enable",
    "flex_auto_join_octoplus": "flex_auto_join_octoplus",
    "flex_event_notifications": "flex_event_notifications",
    "health_alerts": "health_alerts_enabled",
    "hp_battery_quarantine": "hp_quarantine",
    "mpc_master_switch": "mpc_master_switch",
    "dhw_auto_schedule": "dhw_auto_schedule",
    "solar_calibration_armed": "solar_cal_armed",
    "thermal_decay_armed": "decay_cal_armed",
    "coupled_thermal_execute": "coupled_thermal_execute",
    "coupled_adaptive_search": "coupled_adaptive_search",
    "dhw_smart_slot_boost": "dhw_smart_slot_boost",
    "diverter_cheap_boost_mode": "diverter_cheap_boost_mode",
    "coupled_max_boost_c": "coupled_max_boost_c",
    "coupled_max_coast_c": "coupled_max_coast_c",
    "coupled_min_saving_gbp": "coupled_min_saving_gbp",
    # EV Switches
    "ev_automation_enable": "ev_automation_enable",
    "ev_display_control": "ev_display_control",
    "ev_allow_smart_tariff_solar": "ev_allow_smart_tariff_solar",
    "ev_pause_supplier_for_export": "ev_pause_supplier_for_export",
    # Numbers
    "battery_size": "battery_capacity",
    "battery_preheat_target_temp": "battery_preheat_target_temp",
    "battery_preheat_lead_min": "battery_preheat_lead_min",
    "end_of_day_min_soc": "min_target_soc",
    "max_grid_charge_soc": "max_grid_charge_soc",
    "max_charge_rate": "max_charge_rate",
    "max_export_rate": "max_export_rate",
    "free_energy_import_cap": "free_energy_cap",
    "main_fuse_amps": "main_fuse_amps",
    "phase_assist_margin_pct": "phase_assist_margin_pct",
    "inverter_passthrough_amps": "inverter_passthrough_amps",
    "inverter_offgrid_limit_kw": "inverter_offgrid_limit_kw",
    "idle_export_buffer": "idle_export_buffer",
    "peak_buy_price": "peak_buy_price",
    "offpeak_buy_price": "offpeak_buy_price",
    "flat_export_rebate": "flat_export_price",
    "standing_charge": "standing_charge",
    "minimum_profit_margin": "arbitrage_margin",
    "flex_export_bonus_p": "flex_export_bonus_p",
    "battery_wear_cost": "battery_wear_cost",
    "high_soc_dwell_penalty": "high_soc_dwell_penalty",
    "round_trip_efficiency": "round_trip_efficiency",
    "damping_history_days": "damping_history",
    "damping_delta_scale": "damping_delta_scale",
    "target_temp_offpeak": "target_temp_offpeak",
    "target_temp_day": "target_temp_day",
    "target_temp_cooling": "target_temp_cooling",
    "target_flow_cooling": "target_flow_cooling",
    "hp_heating_curve": "hp_heating_curve",
    "hp_summer_cutoff": "hp_summer_cutoff",
    "hp_max_output": "hp_max_output",
    "dhw_setpoint": "dhw_setpoint",
    "dhw_volume": "dhw_volume",
    "solar_cal_alpha": "solar_cal_alpha",
    "design_htc": "design_htc",
    # EV Numbers
    "ev_boost_amps": "ev_boost_amps",
    "ev_solar_buffer_soc": "ev_solar_buffer_soc",
    "ev1_target_soc": "ev1_target_soc",
    "ev2_target_soc": "ev2_target_soc",
    # Selects
    "ess_mode": "ess_mode",
    "control_scope": "control_scope",
    "tariff_strategy": "tariff_strategy",
    "offpeak_charge_mode": "offpeak_charge_mode",
    "solar_forecast_estimate": "solar_forecast_estimate",
    "inverter_grid_mode": "inverter_grid_mode",
    "battery_min_soc": "battery_min_soc",
    "heatpump_model": "heatpump_model",
    "hp_room_temp_mod": "hp_room_mod",
    "hp_dhw_schedule": "hp_dhw_schedule",
    "diverter_boost_target": "diverter_boost_target",
    "diverter_export_guard": "diverter_export_guard",
    "dhw_custom_start_hour": "dhw_custom_start_hour",
    "hp_curve_auto_sync": "hp_curve_auto_sync",
    # EV Selects
    "ev_mode": "ev_mode",
    "ev_vehicle_override": "ev_vehicle_override",
    "ev2_mode": "ev2_mode",
    "ev2_vehicle_override": "ev2_vehicle_override",
    "ev_dual_priority": "ev_dual_priority",
    "ev2_boost_amps": "ev2_boost_amps",
    # Buttons
    "dispatch_now": "btn_dispatch_now",
    "calc_target": "btn_calc_target",
    "tune_solcast": "btn_tune_solcast",
    "run_tariff_sim": "btn_run_tariff_sim",
    "predict_hp": "btn_predict_hp",
    "optimize_dhw": "btn_optimize_dhw",
    "boost_dhw": "btn_boost_dhw",
    "start_decay_test": "btn_start_decay_test",
    "run_step_test": "btn_run_step_test",
    "run_emitter_test": "btn_run_emitter_test",
}

_SERVICE_NAMES: tuple[str, ...] = (
    "dispatch_now",
    "calculate_overnight_target",
    "run_tariff_simulation",
    "refresh_tariffs",
    "tune_solcast",
    "predict_heatpump_load",
    "optimize_dhw",
    "boost_dhw",
    "run_ev_controller",
    "refresh_ev_vehicles",
    "set_ev_charge_plan",
    "set_plan_override",
    "clear_plan_override",
    "seed_models",
    "seed_load_profile",
    "seed_calibration_history",
    "get_system_status",
    "get_decision_timeline",
    "get_plan",
    "get_savings_summary",
    "get_health_check",
)

_SAFE_DATE_RE = re.compile(r"^[0-9A-Za-z_.: T+-]{1,32}$")
_SAFE_CSV_NUMS_RE = re.compile(r"^[\[\]\s0-9.,+-]{1,300}$")
_SAFE_HOUR_KEY_RE = re.compile(r"^(?:[01]?[0-9]|2[0-3])(?::00)?$")


def _validate_safe_date(val: Any) -> str:
    """Allow only compact plain-text date/timestamp strings (no HTML/markup)."""
    txt = str(val).strip()
    if not _SAFE_DATE_RE.match(txt):
        raise vol.Invalid("Invalid date/timestamp format")
    return txt


def _hourly_seed_validator(min_val: float, max_val: float) -> vol.Any:
    """Validate 24-hour numeric list, CSV numeric string, or {hour: float} map."""
    num = vol.All(vol.Coerce(float), vol.Range(min=min_val, max=max_val))
    hour_key = vol.Any(
        vol.All(vol.Coerce(int), vol.Range(min=0, max=23)),
        vol.All(cv.string, vol.Match(_SAFE_HOUR_KEY_RE)),
    )
    return vol.Any(
        vol.All([num], vol.Length(min=24, max=24)),
        vol.Schema({hour_key: num}),
        vol.All(cv.string, vol.Match(_SAFE_CSV_NUMS_RE)),
    )


_TAU_RUN_SCHEMA = vol.Schema(
    {
        vol.Optional("date"): _validate_safe_date,
        vol.Optional("timestamp"): _validate_safe_date,
        vol.Required("tau"): vol.All(vol.Coerce(float), vol.Range(min=5.0, max=250.0)),
        vol.Optional("start_temp"): vol.All(vol.Coerce(float), vol.Range(min=-20.0, max=45.0)),
        vol.Optional("end_temp"): vol.All(vol.Coerce(float), vol.Range(min=-20.0, max=45.0)),
        vol.Optional("indoor_start"): vol.All(vol.Coerce(float), vol.Range(min=-20.0, max=45.0)),
        vol.Optional("indoor_end"): vol.All(vol.Coerce(float), vol.Range(min=-20.0, max=45.0)),
        vol.Optional("outdoor_temp"): vol.All(vol.Coerce(float), vol.Range(min=-40.0, max=50.0)),
        vol.Optional("avg_outdoor"): vol.All(vol.Coerce(float), vol.Range(min=-40.0, max=50.0)),
        vol.Optional("duration_hrs"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=48.0)),
        vol.Optional("hours"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=48.0)),
        vol.Optional("drop_c"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=30.0)),
    },
    extra=vol.PREVENT_EXTRA,
)

_SOLAR_GAIN_RUN_SCHEMA = vol.Schema(
    {
        vol.Optional("date"): _validate_safe_date,
        vol.Optional("timestamp"): _validate_safe_date,
        vol.Required("measured_gamma"): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=2000.0)
        ),
        vol.Optional("gamma"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=2000.0)),
        vol.Optional("avg_pv_kw"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=100.0)),
        vol.Optional("pv_kw"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=100.0)),
        vol.Optional("indoor_delta"): vol.All(vol.Coerce(float), vol.Range(min=-20.0, max=20.0)),
        vol.Optional("duration_hrs"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=24.0)),
        vol.Optional("hours"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=24.0)),
        vol.Optional("confidence"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
    },
    extra=vol.PREVENT_EXTRA,
)

SEED_MODELS_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("solar_damping_factors"): _hourly_seed_validator(0.0, 1.0),
        vol.Optional("hourly_load_profile"): _hourly_seed_validator(0.0, 25.0),
        vol.Optional("seed_days", default=7): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=30)
        ),
        vol.Optional("thermal_tau_hours"): vol.All(
            vol.Coerce(float), vol.Range(min=5.0, max=250.0)
        ),
        vol.Optional("solar_gain_coeff"): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=2000.0)
        ),
        vol.Optional("design_htc"): vol.All(
            vol.Coerce(float), vol.Range(min=20.0, max=1500.0)
        ),
        vol.Optional("recalculate_now", default=True): cv.boolean,
    },
    extra=vol.PREVENT_EXTRA,
)

SEED_LOAD_PROFILE_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("hourly_values"): vol.All(
            [vol.All(vol.Coerce(float), vol.Range(min=0.0, max=25.0))],
            vol.Length(min=24, max=24),
        ),
        vol.Optional("seed_days", default=7): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=30)
        ),
    },
    extra=vol.PREVENT_EXTRA,
)

SEED_CALIBRATION_HISTORY_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("tau_runs"): vol.All([_TAU_RUN_SCHEMA], vol.Length(max=30)),
        vol.Optional("solar_gain_runs"): vol.All(
            [_SOLAR_GAIN_RUN_SCHEMA], vol.Length(max=30)
        ),
    },
    extra=vol.PREVENT_EXTRA,
)


def _sanitize_legacy_runs(
    raw_runs: Any, item_schema: vol.Schema
) -> list[dict[str, Any]]:
    """Validate and sanitize legacy calibration run dicts before storing."""
    if not isinstance(raw_runs, list):
        return []
    cleaned: list[dict[str, Any]] = []
    allowed_keys = {
        k.schema if isinstance(k, vol.Marker) else k
        for k in item_schema.schema
    }
    for item in raw_runs[-30:]:
        if not isinstance(item, dict):
            continue
        filtered = {k: v for k, v in item.items() if k in allowed_keys and v is not None}
        try:
            cleaned.append(item_schema(filtered))
        except vol.Invalid:
            continue
    return cleaned


def _get_active_coordinators(hass: HomeAssistant) -> dict[str, GridIQCoordinator]:
    """Return all loaded GridIQ coordinators keyed by entry_id."""
    domain_data = hass.data.get(DOMAIN, {})
    return {
        k: v
        for k, v in domain_data.items()
        if isinstance(v, GridIQCoordinator)
        or (hasattr(v, "entry") and hasattr(v, "storage") and hasattr(v, "config"))
    }


def _resolve_target_coordinators(
    hass: HomeAssistant, entry_id: str | None = None
) -> list[GridIQCoordinator]:
    """Resolve one or all active GridIQ coordinators for a service call."""
    coordinators = _get_active_coordinators(hass)
    if entry_id:
        coord = coordinators.get(entry_id)
        if coord is None:
            raise HomeAssistantError(f"GridIQ config entry '{entry_id}' not found.")
        return [coord]
    if not coordinators:
        raise HomeAssistantError("No active GridIQ hub found.")
    return list(coordinators.values())


def _build_secondary_battery_ws_meta(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return live Secondary Battery summary for the Energy card (enabled=False when unconfigured)."""
    from .engines.secondary_battery import is_secondary_battery_enabled, read_secondary_battery_telemetry

    if not is_secondary_battery_enabled(coordinator.config):
        return {"enabled": False}
    live = coordinator.data.get("secondary_battery")
    tel = read_secondary_battery_telemetry(coordinator)
    return {
        "enabled": True,
        "online": tel.online,
        "name": tel.name,
        "backend_id": tel.backend_id,
        "soc_pct": tel.soc_pct,
        "battery_power_kw": tel.battery_power_kw,
        "pv_power_kw": tel.pv_power_kw,
        "capacity_kwh": tel.capacity_kwh,
        "max_charge_kw": tel.max_charge_kw,
        "max_discharge_kw": tel.max_discharge_kw,
        "priority_mode": tel.priority_mode,
        "wiring_position": tel.wiring_position,
        "role_status": (live.get("role_status") if isinstance(live, dict) and live.get("role_status") else ("Ready" if tel.online else "Offline")),
        "allocated_kw": float(live.get("allocated_kw", 0.0)) if isinstance(live, dict) else 0.0,
    }


def _resolve_ws_coordinator(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> GridIQCoordinator | None:
    """Resolve a single coordinator for a WebSocket call, sending an error if missing."""
    coordinators = _get_active_coordinators(hass)
    if not coordinators:
        connection.send_error(msg["id"], "not_found", "No active GridIQ entry found")
        return None
    req_id = msg.get("entry_id")
    coordinator = coordinators.get(req_id) if req_id else next(iter(coordinators.values()))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", f"GridIQ entry {req_id} not found")
        return None
    return coordinator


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
    """Return dynamic entity mappings, hardware capabilities, and storage telemetry to GridIQ cards."""
    domain_data = hass.data.get(DOMAIN, {})
    coordinators = _get_active_coordinators(hass)
    if not coordinators:
        debug_types = {k: type(v).__name__ for k, v in domain_data.items()}
        connection.send_error(
            msg["id"],
            "not_found",
            f"No active GridIQ entry found (keys={debug_types})",
        )
        return

    req_id = msg.get("entry_id")
    coordinator = coordinators.get(req_id) if req_id else next(iter(coordinators.values()))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", f"GridIQ entry {req_id} not found")
        return

    entities: dict[str, str] = {}

    ent_reg = er.async_get(hass)
    prefix = f"{coordinator.entry.entry_id}_"
    for reg_entry in er.async_entries_for_config_entry(ent_reg, coordinator.entry.entry_id):
        uid = reg_entry.unique_id or ""
        if uid.startswith(prefix):
            suffix = uid[len(prefix) :]
            card_key = _NATIVE_KEY_TO_CARD_KEY.get(suffix)
            if card_key:
                entities[card_key] = reg_entry.entity_id
            elif re.match(r"^ev\d+_target_soc$", suffix):
                entities[suffix] = reg_entry.entity_id

    cfg = coordinator.config
    if not entities.get("battery_charge_power") and cfg.get(CONF_LUX_BATTERY_CHARGE_POWER):
        entities["battery_charge_power"] = str(cfg[CONF_LUX_BATTERY_CHARGE_POWER])
    if not entities.get("battery_discharge_power") and cfg.get(CONF_LUX_BATTERY_DISCHARGE_POWER):
        entities["battery_discharge_power"] = str(cfg[CONF_LUX_BATTERY_DISCHARGE_POWER])
    skip_raw_totals: set[str] = set()
    if coordinator.is_three_phase:
        skip_raw_totals.update((CONF_HOME_POWER, CONF_GRID_POWER))
    if (
        cfg.get(CONF_INVERT_GRID_POWER)
        or cfg.get(CONF_GRID_IMPORT_POWER)
        or cfg.get(CONF_GRID_EXPORT_POWER)
    ):
        skip_raw_totals.add(CONF_GRID_POWER)

    for conf_key, card_key in _CONFIG_TO_CARD_KEYS.items():
        if conf_key in skip_raw_totals and entities.get(card_key):
            continue
        if conf_key == CONF_GRID_SWITCH_POSITION and not coordinator.supports_island_mode:
            continue
        val = cfg.get(conf_key)
        if val:
            entities[card_key] = str(val)

    if (
        coordinator.supports_island_mode
        and not entities.get("grid_switch_position")
        and cfg.get(CONF_GX_VEBUS_MODE_ENTITY)
    ):
        entities["grid_switch_position"] = str(cfg[CONF_GX_VEBUS_MODE_ENTITY])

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
    raw_factors = (
        storage_data.get("solar_damping_factors")
        if storage_data.get("solar_damping_factors") is not None
        else storage_data.get("damping_factors")
    )
    raw_deltas = (
        storage_data.get("solar_damping_deltas")
        if storage_data.get("solar_damping_deltas") is not None
        else storage_data.get("damping_deltas")
    )
    active_hp_model = str(
        coordinator.controls.get("heatpump_model")
        or cfg.get(CONF_HEATPUMP_MODEL)
        or DEFAULT_HEATPUMP_MODEL
    )
    active_hp_adapter = resolve_heatpump_adapter(cfg)
    active_hp_caps = active_hp_adapter.effective_capabilities(cfg)
    active_charger_id = resolve_charger_adapter(cfg).adapter_id

    region_code = str(cfg.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION).strip().upper()
    active_pairing = get_pairing(
        str(cfg.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
    )
    compare_ids = list(
        cfg.get(CONF_COMPARE_TARIFF_PAIRINGS) or DEFAULT_COMPARE_TARIFF_PAIRINGS
    )
    cal_state = coordinator.storage.get_calibration_test()

    connection.send_result(
        msg["id"],
        {
            "entry_id": coordinator.entry.entry_id,
            "entities": entities,
            "rooms": rooms,
            "pv_string_configs": list(cfg.get(CONF_PV_STRINGS) or []),
            "pv_strings": (
                coordinator.data.get("pv_strings")
                if isinstance(coordinator.data.get("pv_strings"), dict)
                else None
            ),
            "inverter_backend": coordinator.inverter_backend,
            "battery_telemetry": {
                "invert_battery_power": bool(cfg.get(CONF_INVERT_BATTERY_POWER, False)),
                "has_single_battery_power": bool(cfg.get(CONF_BATTERY_POWER)),
                "has_split_battery_power": bool(
                    cfg.get(CONF_BATTERY_CHARGE_POWER)
                    or cfg.get(CONF_BATTERY_DISCHARGE_POWER)
                    or cfg.get(CONF_LUX_BATTERY_CHARGE_POWER)
                    or cfg.get(CONF_LUX_BATTERY_DISCHARGE_POWER)
                ),
            },
            "hardware_capabilities": get_active_capabilities(hass, cfg),
            "adapter_health": coordinator.conflict_monitor.get_payload(),
            "battery_learning": get_battery_learning_payload(coordinator),
            "offpeak_windows": get_offpeak_windows(coordinator),
            "tariff_meta": {
                "region": region_code,
                "region_name": UK_DNO_REGIONS.get(region_code, region_code),
                "postcode": str(cfg.get(CONF_TARIFF_POSTCODE) or ""),
                "active_pairing_id": active_pairing.pairing_id,
                "active_pairing_label": active_pairing.label,
                "is_custom_tariff": active_pairing.is_custom,
                "compare_pairing_ids": compare_ids,
                "agile_forecast_enabled": bool(
                    cfg.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST)
                ),
                "has_account_import_sensor": bool(cfg.get(CONF_IMPORT_RATE_SENSOR)),
                "has_account_export_sensor": bool(cfg.get(CONF_EXPORT_RATE_SENSOR)),
                "has_standing_charge_sensor": bool(cfg.get(CONF_STANDING_CHARGE_SENSOR)),
            },
            "heatpump_profile": get_profile_summary(active_hp_model),
            "heatpump_meta": {
                "backend": active_hp_adapter.adapter_id,
                "adapter_name": active_hp_adapter.display_name,
                "capabilities": active_hp_caps.to_dict(),
                "dhw_configured": bool(
                    cfg.get(CONF_DHW_CYLINDER_TEMP)
                    or active_hp_caps.supports_dhw_boost
                ),
                "diverter_configured": bool(
                    cfg.get(CONF_DIVERTER_POWER)
                    or cfg.get(CONF_DIVERTER_BOOST_ENTITY)
                ),
                "floor_area_m2": cfg.get(CONF_HOME_FLOOR_AREA_M2),
                "models_by_manufacturer": get_heatpump_models_by_manufacturer(),
            },
            "secondary_battery": _build_secondary_battery_ws_meta(coordinator),
            "thermal_learner": get_thermal_learner_payload(coordinator),
            "tariff_configured": bool(getattr(coordinator, "tariff_configured", True)),
            "coupled_thermal": coordinator.data.get("coupled_thermal") or None,
            "ev_meta": {
                "charger_backend": active_charger_id,
                "charger1_name": str(cfg.get("ev_charger1_name") or "Wallbox 01"),
                "wiring_position": str(cfg.get(CONF_EV_WIRING_POSITION, EV_WIRING_AC_OUT)),
                "phase_mode": str(cfg.get(CONF_EV_PHASE_MODE, PHASE_THREE)),
                "phase_line": str(cfg.get("ev_phase_line") or "L1"),
                "supports_display_lock": coordinator.supports_display_lock,
                "dual_ev_enabled": bool(coordinator.dual_ev_enabled),
                "charger2_name": str(cfg.get("ev_charger2_name") or "Wallbox 02"),
                "charger2_backend": str(cfg.get("ev_charger2_backend") or active_charger_id),
                "charger2_wiring_position": str(cfg.get("ev_charger2_wiring_position") or EV_WIRING_AC_OUT),
                "charger2_phase_mode": str(cfg.get("ev_charger2_phase_mode") or "single"),
                "charger2_phase_line": str(cfg.get("ev_charger2_phase_line") or "L1"),
            },
            "smart_slot_meta": {
                "cap_hours": float(
                    cfg.get(CONF_SMART_SLOT_CAP_HOURS, DEFAULT_SMART_SLOT_CAP_HOURS)
                ),
                "whole_house": bool(
                    cfg.get(CONF_SMART_SLOT_WHOLE_HOUSE, DEFAULT_SMART_SLOT_WHOLE_HOUSE)
                ),
                "verify_ev_draw": bool(
                    cfg.get(CONF_SMART_SLOT_VERIFY_EV_DRAW, DEFAULT_SMART_SLOT_VERIFY_EV_DRAW)
                ),
                "passive_wallbox": bool(
                    cfg.get(
                        CONF_SMART_SLOT_PASSIVE_WALLBOX,
                        DEFAULT_SMART_SLOT_PASSIVE_WALLBOX,
                    )
                ),
            },
            "features": {
                "inverter_battery": coordinator.inverter_battery_enabled,
                "solar_pv": coordinator.solar_pv_enabled,
                "three_phase": coordinator.is_three_phase,
                "heat_pump": coordinator.heat_pump_enabled,
                "ev": coordinator.ev_enabled,
                "off_grid_idle": bool(
                    coordinator.supports_island_mode
                    and cfg.get(CONF_ENABLE_OFF_GRID_IDLE, False)
                ),
                "supports_island_mode": coordinator.supports_island_mode,
                "supports_display_lock": coordinator.supports_display_lock,
                "solcast": coordinator.solar_forecast_enabled,
                "solar_forecast": coordinator.solar_forecast_enabled,
                "solar_confidence_bands": bool(coordinator.solar_forecast_capabilities.supports_confidence_bands),
                "solar_dampening_write": bool(coordinator.solar_forecast_capabilities.supports_external_dampening_write),
                "solar_manual_poll": bool(coordinator.solar_forecast_capabilities.supports_manual_poll),
                "is_octopus_tariff": coordinator.is_octopus_tariff,
                "market_region": coordinator.market_region,
                "is_international": coordinator.is_international,
                "offgrid_mode": coordinator.is_offgrid_mode,
                "offgrid_scene": coordinator.offgrid_visual_scene,
                "axle_vpp": bool(cfg.get(CONF_ENABLE_AXLE_VPP, False)),
                "axle_mode": str(cfg.get(CONF_AXLE_DISPATCH_MODE) or "self_dispatch"),
            },
            "currency": coordinator.currency.to_dict(),
            "market_region": coordinator.market_region,
            "flexibility": get_flexibility_payload(coordinator),
            "load_learning": get_load_learning_payload(coordinator),
            "solar_forecast": build_solar_forecast_snapshot(coordinator),
            "solar_damping": get_solar_damping_payload(coordinator),
            "what_if_defaults": get_what_if_defaults(coordinator),
            "annual_state": get_annual_state(coordinator),
            "plan_override": get_plan_override_payload(coordinator),
            "shadow_mode": get_shadow_mode_status(coordinator),
            "savings_ledger": get_savings_ledger_payload(coordinator),
            "battery_preheat": coordinator.data.get("battery_preheat"),
            "phase_assist": coordinator.data.get("phase_assist_attrs"),
            "capacity_tariff": coordinator.data.get("capacity_tariff"),
            "smart_loads": coordinator.data.get("smart_loads_attrs"),
            "deferrable_appliances": coordinator.data.get("deferrable_appliances"),
            "offgrid_generator": coordinator.data.get("offgrid_generator"),
            "latest_decision_event": coordinator.data.get("latest_decision_event"),
            "commissioning": get_commissioning_state(coordinator),
            "home_tau": float(storage_data.get("home_tau", 94.0)),
            "tau_runs": list(storage_data.get("tau_runs", [])),
            "solar_gain_runs": list(storage_data.get("solar_gain_runs", [])),
            "cal_test_active": bool(
                cal_state.get("active", coordinator.controls.get("cal_test_active", False))
            ),
            "cal_test_type": cal_state.get("test_type"),
            "cal_test_ends_at": cal_state.get("ends_at"),
            "solcast_poll_interval": coordinator.solcast_poll_interval,
            "damping_factors": list(raw_factors) if raw_factors else [1.0] * 24,
            "damping_deltas": list(raw_deltas) if raw_deltas else [0.0] * 24,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_solar_damping",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_solar_damping(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return 2D Solar Damping + Option B 3D Sky Obstruction Map payload."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.pv_strings import get_pv_strings_snapshot

    payload = get_solar_damping_payload(coordinator)
    payload["pv_strings"] = get_pv_strings_snapshot(coordinator)
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/reset_pv_string_doctor",
        vol.Optional("entry_id"): str,
        vol.Optional("power_entity"): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def _ws_reset_pv_string_doctor(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reset learned String Doctor profiles for one or all PV strings."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.pv_strings import get_pv_strings_snapshot
    from .engines.string_doctor import reset_pv_string_doctor

    reset_pv_string_doctor(coordinator, msg.get("power_entity"))
    await coordinator.storage.async_save()
    snap = get_pv_strings_snapshot(coordinator)
    coordinator.data["pv_strings"] = snap
    coordinator.async_set_updated_data(dict(coordinator.data))
    connection.send_result(msg["id"], {"pv_strings": snap})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/run_what_if",
        vol.Optional("entry_id"): str,
        vol.Optional("overrides", default={}): dict,
    }
)
@websocket_api.async_response
async def _ws_run_what_if(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run stateless 48h What-If DP comparison without mutating live settings or hardware."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_run_what_if(coordinator, dict(msg.get("overrides") or {}))
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/optimize_strategy",
        vol.Optional("entry_id"): str,
        vol.Optional("appetite_pct"): vol.Coerce(float),
        vol.Optional("apply_changes", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_optimize_strategy(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Evaluate tactical strategies across Expected + P10 Stress forecasts and longevity KPIs."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_optimize_daily_strategy(
        coordinator,
        appetite_pct=msg.get("appetite_pct"),
        apply_changes=bool(msg.get("apply_changes", False)),
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_optimize_progress",
        vol.Optional("entry_id"): str,
    }
)
@callback
def _ws_get_optimize_progress(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return live progress (%) for an active Mode 2 Strategy Auto-Optimize run."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    connection.send_result(msg["id"], get_optimize_progress(coordinator))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/apply_what_if_strategy",
        vol.Optional("entry_id"): str,
        vol.Required("strategy"): dict,
    }
)
@websocket_api.async_response
async def _ws_apply_what_if_strategy(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Promote allowlisted safe strategy knobs from What-If Sandbox to live controls."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_apply_safe_strategy(coordinator, dict(msg.get("strategy") or {}))
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/run_annual_simulation",
        vol.Optional("entry_id"): str,
        vol.Optional("options", default={}): dict,
        vol.Optional("force_refresh", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_run_annual_simulation(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run stateless 12-Month Annual What-If & ROI Simulation."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_run_annual_simulation(
        coordinator,
        dict(msg.get("options") or {}),
        force_refresh_cache=bool(msg.get("force_refresh", False)),
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_annual_progress",
        vol.Optional("entry_id"): str,
    }
)
@callback
def _ws_get_annual_progress(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return live progress (%) for an active Annual ROI / Playbook / Tournament run."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    connection.send_result(msg["id"], get_annual_progress(coordinator))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/run_seasonal_playbook",
        vol.Optional("entry_id"): str,
        vol.Optional("appetite_pct"): vol.Coerce(float),
        vol.Optional("weekly_ev_kwh"): vol.Coerce(float),
        vol.Optional("include_heat_pump"): bool,
    }
)
@websocket_api.async_response
async def _ws_run_seasonal_playbook(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run 4-Season Strategy Playbook optimizer (Winter/Spring/Summer/Autumn)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_run_seasonal_playbook(
        coordinator,
        appetite_pct=msg.get("appetite_pct"),
        weekly_ev_kwh=float(msg.get("weekly_ev_kwh", 60.0)),
        include_hp=msg.get("include_heat_pump"),
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/run_annual_tournament",
        vol.Optional("entry_id"): str,
        vol.Optional("options", default={}): dict,
    }
)
@websocket_api.async_response
async def _ws_run_annual_tournament(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run regional UK Tariff Tournament, Battery Sizing & DNO G98/G99 export sweeps."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_run_annual_tournament(coordinator, dict(msg.get("options") or {}))
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/save_annual_run",
        vol.Optional("entry_id"): str,
        vol.Optional("label", default=""): str,
    }
)
@websocket_api.async_response
async def _ws_save_annual_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pin the latest annual simulation result into saved runs (max 5)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    runs = await async_save_annual_run(coordinator, str(msg.get("label") or ""))
    connection.send_result(msg["id"], {"saved_runs": runs})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/delete_annual_run",
        vol.Optional("entry_id"): str,
        vol.Required("run_id"): str,
    }
)
@websocket_api.async_response
async def _ws_delete_annual_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a saved annual simulation snapshot."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    runs = await async_delete_annual_run(coordinator, str(msg["run_id"]))
    connection.send_result(msg["id"], {"saved_runs": runs})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_commissioning",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_commissioning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return active 2-minute hardware commissioning state & persisted scorecards."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = get_commissioning_state(coordinator)
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/start_commissioning",
        vol.Optional("entry_id"): str,
        vol.Optional("domain", default="inverter"): vol.In(("inverter", "ev_charger", "heat_pump")),
        vol.Optional("shadow_unlock_confirmed", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_start_commissioning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Launch a guided 2-minute Inverter or EV Charger hardware self-test."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    result = await async_start_commissioning(
        coordinator,
        domain=str(msg.get("domain", "inverter")),
        shadow_unlock_confirmed=bool(msg.get("shadow_unlock_confirmed", False)),
        background=True,
    )
    result["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/commissioning_action",
        vol.Optional("entry_id"): str,
        vol.Required("action"): vol.In(
            (
                "confirm_pass",
                "confirm_fail",
                "run_opt_in",
                "skip_step",
                "retry_step",
                "override_continue",
                "stop_and_restore",
                "go_live_charge_only",
            )
        ),
    }
)
@websocket_api.async_response
async def _ws_commissioning_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Apply user decision during commissioning or trigger Go Live in Charge-Only Mode."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    result = await async_commissioning_action(
        coordinator,
        action=str(msg["action"]),
        background=True,
    )
    result["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_savings_ledger",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_savings_ledger(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return Verified Daily Savings, End-of-Day Hindsight Score & 30-Day Tariff Watchdog."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = get_savings_ledger_payload(coordinator)
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/delete_ledger_entry",
        vol.Optional("entry_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
async def _ws_delete_ledger_entry(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove a single skewed or partial day from the Verified Savings Ledger."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    removed = coordinator.storage.delete_savings_ledger_entry(str(msg["date"]))
    if removed:
        await coordinator.storage.async_save()
    payload = publish_ledger_sensor_state(coordinator)
    coordinator.async_set_updated_data(coordinator.data)
    payload["removed"] = removed
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_shadow_mode",
        vol.Optional("entry_id"): str,
        vol.Required("enabled"): bool,
        vol.Optional("bypass_min_days"): bool,
    }
)
@websocket_api.async_response
async def _ws_set_shadow_mode(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Toggle Shadow Mode (read-only learning) or explicitly Go Live Early (< 7d history)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    enabled = bool(msg["enabled"])
    if enabled:
        monitor = getattr(coordinator, "conflict_monitor", None)
        if monitor is not None:
            monitor.clear_adapter_expectations("inverter")
    coordinator.controls["shadow_mode"] = enabled
    coordinator.storage.set_persisted_control("shadow_mode", enabled)
    if msg.get("bypass_min_days") is not None:
        coordinator.storage.set_shadow_mode_bypass(bool(msg["bypass_min_days"]))
    await coordinator.storage.async_save()
    status = get_shadow_mode_status(coordinator)
    coordinator.data["shadow_mode"] = status
    if not enabled:
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
    await coordinator.async_run_dispatcher()
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], {"shadow_mode": status})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_plan_override",
        vol.Optional("entry_id"): str,
        vol.Required("preset"): str,
        vol.Optional("duration_hours"): vol.Coerce(float),
        vol.Optional("until_midnight", default=False): bool,
        vol.Optional("target_soc_pct"): vol.Coerce(float),
        vol.Optional("reserve_soc_pct"): vol.Coerce(float),
        vol.Optional("load_scale_pct"): vol.Coerce(float),
        vol.Optional("action"): str,
        vol.Optional("note", default=""): str,
    }
)
@websocket_api.async_response
async def _ws_set_plan_override(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Activate a timed plan override preset (auto-expires back to Auto)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    try:
        active = await async_set_plan_override(
            coordinator,
            str(msg["preset"]),
            duration_hours=msg.get("duration_hours"),
            until_midnight=bool(msg.get("until_midnight", False)),
            target_soc_pct=msg.get("target_soc_pct"),
            reserve_soc_pct=msg.get("reserve_soc_pct"),
            load_scale_pct=msg.get("load_scale_pct"),
            action=msg.get("action"),
            note=str(msg.get("note") or ""),
        )
        connection.send_result(msg["id"], {"active": active})
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/clear_plan_override",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_clear_plan_override(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Cancel any active timed plan override and immediately resume Auto."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    await async_clear_plan_override(coordinator)
    connection.send_result(msg["id"], {"active": None})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_load_learning",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_load_learning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return Weekday/Weekend household load learning model & 3D surface data."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = get_load_learning_payload(coordinator)
    coordinator.data["load_learning"] = payload
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_flexibility",
        vol.Optional("entry_id"): str,
        vol.Optional("refresh"): bool,
    }
)
@websocket_api.async_response
async def _ws_get_flexibility(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return Grid Flexibility & VPP events, provider status, and Octopoints balance."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if msg.get("refresh"):
        payload = await coordinator.async_refresh_flexibility(trigger_replan=True)
    else:
        payload = get_flexibility_payload(coordinator)
        coordinator.data["flexibility"] = payload
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/test_flex_notification",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_test_flex_notification(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a test Grid Flexibility reminder to configured Companion App / HA Panel targets."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.flexibility import async_send_test_flex_notification

    result = await async_send_test_flex_notification(coordinator)
    result["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/test_health_alert",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_test_health_alert(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a test Proactive Health Alert to configured health alert notify targets."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.health_alerts import async_send_test_health_alert

    result = await async_send_test_health_alert(coordinator)
    result["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/join_flexibility_event",
        vol.Required("event_id"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_join_flexibility_event(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One-tap opt-in to an available BottlecapDave Octoplus Power Up/Down event."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    ok, message = await async_join_flexibility_event(coordinator, str(msg["event_id"]))
    payload = get_flexibility_payload(coordinator)
    coordinator.data["flexibility"] = payload
    if ok:
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
        await coordinator.async_run_dispatcher()
        coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(
        msg["id"],
        {"ok": ok, "message": message, "payload": payload},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/leave_flexibility_event",
        vol.Required("event_id"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_leave_flexibility_event(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Opt out of a joined flexibility session (before the 5-minute pre-start cut-off)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    ok, message = await async_leave_flexibility_event(coordinator, str(msg["event_id"]))
    payload = get_flexibility_payload(coordinator)
    coordinator.data["flexibility"] = payload
    if ok:
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
        await coordinator.async_run_dispatcher()
        coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(
        msg["id"],
        {"ok": ok, "message": message, "payload": payload},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_battery_learning",
        vol.Optional("entry_id"): str,
    }
)
@callback
def _ws_get_battery_learning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return full learned battery capacity, RTE, thermal model & 7x6 rate-curve payload."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    connection.send_result(msg["id"], get_battery_learning_payload(coordinator))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_tariff_plans",
        vol.Optional("entry_id"): str,
        vol.Optional("pairing_id"): str,
    }
)
@callback
def _ws_get_tariff_plans(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return full 48-hour DP simulation plans & rate curves for all selected tariff pairings."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return

    sim_attrs = coordinator.data.get("simulator_attrs", {}) or {}
    all_comps = coordinator.data.get("tariff_comparisons", {}) or {}
    req_pid = msg.get("pairing_id")
    if req_pid:
        comparisons = {req_pid: all_comps[req_pid]} if req_pid in all_comps else {}
    else:
        comparisons = all_comps

    region_code = str(
        sim_attrs.get("tariff_region")
        or coordinator.config.get(CONF_TARIFF_REGION)
        or DEFAULT_TARIFF_REGION
    ).strip().upper()

    connection.send_result(
        msg["id"],
        {
            "entry_id": coordinator.entry.entry_id,
            "region": region_code,
            "region_name": UK_DNO_REGIONS.get(region_code, region_code),
            "agile_forecast_enabled": bool(sim_attrs.get("agile_forecast_enabled", False)),
            "last_recalculated": str(sim_attrs.get("last_recalculated") or ""),
            "slot_minutes": int(sim_attrs.get("slot_minutes") or 30),
            "slots_per_day": int(sim_attrs.get("slots_per_day") or 48),
            "active_pairing_id": str(
                sim_attrs.get("active_pairing_id") or DEFAULT_ACTIVE_TARIFF_PAIRING
            ),
            "best_today_pairing_id": str(sim_attrs.get("best_today_pairing_id") or ""),
            "best_48h_pairing_id": str(sim_attrs.get("best_48h_pairing_id") or ""),
            "comparison_summaries": list(sim_attrs.get("comparison_summaries") or []),
            "comparisons": comparisons,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_adapter_events",
        vol.Optional("entry_id"): str,
        vol.Optional("adapter"): str,
    }
)
@callback
def _ws_get_adapter_events(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return active adapter conflict warnings and rolling 24h event log."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    adapter_filter = msg.get("adapter") or None
    payload = coordinator.conflict_monitor.get_payload(adapter=adapter_filter)
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/dismiss_adapter_events",
        vol.Optional("entry_id"): str,
        vol.Optional("event_id"): str,
        vol.Optional("adapter"): str,
    }
)
@websocket_api.async_response
async def _ws_dismiss_adapter_events(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Dismiss active adapter warning(s) while preserving them in the 24h log."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    adapter_filter = msg.get("adapter") or None
    event_id = msg.get("event_id") or None
    dismissed = await coordinator.conflict_monitor.async_dismiss(
        event_id=event_id,
        adapter=adapter_filter,
    )
    payload = coordinator.conflict_monitor.get_payload(adapter=adapter_filter)
    payload["dismissed"] = dismissed
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/reapply_adapter",
        vol.Optional("entry_id"): str,
        vol.Optional("adapter"): str,
    }
)
@websocket_api.async_response
async def _ws_reapply_adapter(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Immediately re-run GridIQ dispatch for an adapter (or all adapters)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    adapter_target = msg.get("adapter") or None
    await coordinator.async_reapply_adapter(adapter_target)
    payload = coordinator.conflict_monitor.get_payload(adapter=adapter_target)
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/clear_adapter_events",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_clear_adapter_events(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clear the rolling 24-hour adapter event log."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    removed = await coordinator.conflict_monitor.async_clear_log()
    payload = coordinator.conflict_monitor.get_payload()
    payload["cleared"] = removed
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_decision_timeline",
        vol.Optional("entry_id"): str,
        vol.Optional("category"): str,
        vol.Optional("limit", default=150): vol.All(int, vol.Range(min=1, max=250)),
    }
)
@websocket_api.async_response
async def _ws_get_decision_timeline(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the rolling 24-hour causal Decision Timeline."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.decision_timeline import get_decision_timeline_payload

    payload = get_decision_timeline_payload(
        coordinator,
        category=msg.get("category"),
        limit=int(msg.get("limit", 150)),
    )
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/clear_decision_timeline",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_clear_decision_timeline(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clear the rolling 24-hour causal Decision Timeline."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.decision_timeline import (
        async_clear_decision_timeline,
        get_decision_timeline_payload,
    )

    removed = await async_clear_decision_timeline(coordinator)
    payload = get_decision_timeline_payload(coordinator)
    payload["cleared"] = removed
    payload["entry_id"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_diagnostics",
        vol.Optional("entry_id"): str,
        vol.Optional("summary_only", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_get_diagnostics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return Tier 2 Health Checks and redacted Debug/Replay Bundle."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .diagnostics import build_diagnostics_bundle

    payload = build_diagnostics_bundle(
        hass,
        coordinator,
        summary_only=bool(msg.get("summary_only", False)),
    )
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_ev_charge_plan",
        vol.Optional("entry_id"): str,
        vol.Required("vehicle_id"): str,
        vol.Optional("ready_by_mode"): vol.In(("daily", "date", "flexible")),
        vol.Optional("ready_by_time"): str,
        vol.Optional("ready_by_date"): vol.Any(str, None),
        vol.Optional("add_kwh"): vol.Coerce(float),
        vol.Optional("max_price_p"): vol.Any(vol.Coerce(float), None),
        vol.Optional("strict_max_price"): bool,
        vol.Optional("profile_id"): vol.Any(str, None),
        vol.Optional("capacity_kwh"): vol.Any(vol.Coerce(float), None),
    }
)
@websocket_api.async_response
async def _ws_set_ev_charge_plan(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update per-vehicle 48h EV charge plan preferences and trigger immediate re-plan."""
    from .engines.ev_planner import get_default_ev_plan_config

    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    vid = str(msg.get("vehicle_id") or "").strip().lower()
    if not vid:
        connection.send_error(msg["id"], "invalid_vehicle", "vehicle_id is required")
        return
    cfg = {**get_default_ev_plan_config(vid), **coordinator.storage.get_ev_plan_config(vid)}
    for k in ("ready_by_mode", "ready_by_time", "ready_by_date", "add_kwh", "max_price_p", "strict_max_price", "profile_id", "capacity_kwh"):
        if k in msg:
            cfg[k] = msg[k]
    if cfg.get("ready_by_mode") != "date":
        cfg["ready_by_date"] = None
    if cfg.get("add_kwh") is not None:
        cfg["add_kwh"] = max(0.0, min(150.0, round(float(cfg["add_kwh"]), 1)))
    if cfg.get("max_price_p") is not None:
        cfg["max_price_p"] = max(-50.0, min(150.0, round(float(cfg["max_price_p"]), 1)))
    coordinator.storage.set_ev_plan_config(vid, cfg)
    await coordinator.storage.async_save()
    await coordinator.async_run_simulation()
    await coordinator.async_run_ev_controller()
    connection.send_result(msg["id"], {"ok": True, "vehicle_id": vid, "plan_config": cfg, "ev_plan": coordinator.data.get("ev_plan")})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/ev_calibration",
        vol.Optional("entry_id"): str,
        vol.Required("action"): vol.In(("arm", "run_now", "cancel", "reset_learning")),
        vol.Optional("vehicle_id", default="ev1"): str,
    }
)
@websocket_api.async_response
async def _ws_ev_calibration(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Arm, start, cancel EV multi-power calibration or reset learned EV data."""
    from .engines.ev_planner import arm_ev_calibration, cancel_ev_calibration

    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    action = str(msg.get("action") or "")
    vid = str(msg.get("vehicle_id") or "ev1").strip().lower()
    ev_attrs = coordinator.data.get("ev_status_attrs") or {}
    vehicles = ev_attrs.get("vehicles") if isinstance(ev_attrs.get("vehicles"), list) else []
    veh = next((v for v in vehicles if isinstance(v, dict) and str(v.get("id")).lower() == vid), None)

    if action == "cancel":
        res = cancel_ev_calibration(coordinator)
    elif action == "reset_learning":
        coordinator.storage.reset_ev_learning(vid)
        res = {"ok": True, "vehicle_id": vid, "reset": True}
    else:
        caps = ev_attrs.get("charger_capabilities") if isinstance(ev_attrs.get("charger_capabilities"), dict) else {}
        res = arm_ev_calibration(
            coordinator,
            vehicle_id=vid,
            vehicle_name=str(veh.get("name") if veh else vid.upper()),
            run_now=(action == "run_now"),
            charger_min_amps=int(caps.get("min_amps") or 6),
            max_amps=int((veh.get("max_amps") if veh else None) or caps.get("max_amps") or 32),
            ev_phases=int(ev_attrs.get("ev_phases") or 3),
            supports_current_modulation=bool(caps.get("supports_current_modulation", True)),
            has_live_soc=bool(veh and veh.get("has_soc_entity")),
            live_soc_pct=veh.get("soc_pct") if veh else None,
        )
    await coordinator.storage.async_save()
    await coordinator.async_run_ev_controller()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/grid_outage_action",
        vol.Optional("entry_id"): str,
        vol.Required("action"): vol.In(("dismiss_banner", "clear_outages")),
        vol.Optional("outage_id"): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def _ws_grid_outage_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Dismiss the Live Grid Outage notice banner or clear the 90-day Grid Outage Ledger."""
    from .engines.grid_outage import get_grid_outage_payload

    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    action = str(msg.get("action") or "")
    if action == "dismiss_banner":
        coordinator.storage.dismiss_grid_outage_banner(msg.get("outage_id"))
    elif action == "clear_outages":
        coordinator.storage.clear_grid_outages()
    await coordinator.storage.async_save()
    payload = get_grid_outage_payload(coordinator)
    coordinator.data["grid_outage"] = payload
    coordinator.async_set_updated_data(dict(coordinator.data))
    connection.send_result(msg["id"], {"ok": True, "grid_outages": payload})


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the frontend/ directory and load gridiq-card.js into the HA frontend."""
    if hass.data[DOMAIN].get("_frontend_registered"):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    entry_file = frontend_dir / "gridiq-card.js"
    exists = await hass.async_add_executor_job(entry_file.exists)
    if not exists:
        _LOGGER.warning(
            "GridIQ frontend bundle not found at %s; cards will not be registered",
            entry_file,
        )
        return

    frontend_base_url = FRONTEND_SCRIPT_URL.rsplit("/", 1)[0] or "/gridiq"
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(frontend_base_url, str(frontend_dir), cache_headers=False)]
        )
    except RuntimeError:
        pass

    versioned_url = f"{FRONTEND_SCRIPT_URL}?v={VERSION}"
    add_extra_js_url(hass, versioned_url)
    hass.data[DOMAIN]["_frontend_registered"] = True
    _LOGGER.info(
        "Registered GridIQ frontend module: %s (dir=%s)",
        versioned_url,
        frontend_base_url,
    )



_LEGACY_UNIQUE_ID_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("sensor", "modbus_export_register", "inverter_dispatch_command"),
    ("sensor", "ev_iog_smart_hours", "ev_smart_slot_hours"),
    ("select", "victron_mode", "inverter_grid_mode"),
    ("select", "ess_min_soc", "battery_min_soc"),
    ("select", "eddi_boost_target", "diverter_boost_target"),
    ("switch", "ev_allow_iog_solar", "ev_allow_smart_tariff_solar"),
)


def _migrate_legacy_entity_unique_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Migrate legacy brand-named entity unique_ids to manufacturer-agnostic keys in-place."""
    ent_reg = er.async_get(hass)
    if not hasattr(ent_reg, "async_get_entity_id") or not hasattr(ent_reg, "async_update_entity"):
        return
    for domain, old_suffix, new_suffix in _LEGACY_UNIQUE_ID_MIGRATIONS:
        old_uid = f"{entry.entry_id}_{old_suffix}"
        new_uid = f"{entry.entry_id}_{new_suffix}"
        old_eid = ent_reg.async_get_entity_id(domain, DOMAIN, old_uid)
        if not old_eid:
            continue
        if ent_reg.async_get_entity_id(domain, DOMAIN, new_uid):
            # Target entity already exists — remove the stranded legacy duplicate cleanly
            if hasattr(ent_reg, "async_remove"):
                try:
                    ent_reg.async_remove(old_eid)
                    _LOGGER.info(
                        "GridIQ removed superseded legacy duplicate entity %s (%s -> %s)",
                        old_eid,
                        old_suffix,
                        new_suffix,
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Skipping duplicate cleanup for %s: %s", old_eid, err)
            continue
        try:
            ent_reg.async_update_entity(old_eid, new_unique_id=new_uid)
            _LOGGER.info(
                "GridIQ migrated legacy entity %s unique_id %s -> %s",
                old_eid,
                old_suffix,
                new_suffix,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Skipping unique_id migration for %s: %s", old_eid, err)



def _prune_stale_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: GridIQCoordinator,
) -> list[str]:
    """Remove retired or disabled-module GridIQ entities left orphaned in the Entity Registry."""
    ent_reg = er.async_get(hass)
    if not hasattr(ent_reg, "async_remove") or not hasattr(er, "async_entries_for_config_entry"):
        return []

    from .binary_sensor import active_binary_sensor_descriptions
    from .button import active_button_descriptions
    from .number import active_number_descriptions
    from .select import active_select_descriptions
    from .sensor import active_sensor_descriptions
    from .switch import active_switch_descriptions

    prefix = f"{entry.entry_id}_"
    expected: set[tuple[str, str]] = set()
    for domain_name, descs in (
        ("sensor", active_sensor_descriptions(coordinator)),
        ("binary_sensor", active_binary_sensor_descriptions(coordinator)),
        ("number", active_number_descriptions(coordinator)),
        ("switch", active_switch_descriptions(coordinator)),
        ("select", active_select_descriptions(coordinator)),
        ("button", active_button_descriptions(coordinator)),
    ):
        for desc in descs:
            expected.add((domain_name, f"{prefix}{desc.key}"))

    # Defensive guard: never prune if expected set failed to populate
    if not expected:
        return []

    pruned: list[str] = []
    for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry.entry_id)):
        if getattr(reg_entry, "platform", None) not in (DOMAIN, None, ""):
            continue
        uid = str(getattr(reg_entry, "unique_id", "") or "")
        dom = str(getattr(reg_entry, "domain", "") or "")
        if not dom and "." in reg_entry.entity_id:
            dom = reg_entry.entity_id.split(".", 1)[0]
        if (dom, uid) in expected:
            continue
        try:
            ent_reg.async_remove(reg_entry.entity_id)
            pruned.append(reg_entry.entity_id)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Skipping stale entity prune for %s: %s", reg_entry.entity_id, err)

    if pruned:
        _LOGGER.info(
            "GridIQ pruned %d stale/retired entity(s) from entity registry: %s",
            len(pruned),
            ", ".join(pruned),
        )
    return pruned


_CONFIG_ENTRY_KEY_MIGRATIONS_V2: dict[str, str] = {
    "eddi_power": CONF_DIVERTER_POWER,
    "agile_import_rates": CONF_IMPORT_RATE_SENSOR,
    "agile_export_rates": CONF_EXPORT_RATE_SENSOR,
    "intelligent_dispatching": CONF_SMART_SLOT_SENSOR,
    "intelligent_smart_charge_switch": CONF_SMART_CHARGE_SWITCH,
}


def _migrate_config_dict_v1_to_v2(mapping: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Rename legacy brand-named ConfigEntry keys & values to brand-agnostic v2 names."""
    out = dict(mapping)
    changed = False
    for old_key, new_key in _CONFIG_ENTRY_KEY_MIGRATIONS_V2.items():
        if old_key in out:
            val = out.pop(old_key)
            if new_key not in out or out.get(new_key) in (None, ""):
                out[new_key] = val
            changed = True
    for ev_ctrl_key in ("ev1_control", "ev2_control"):
        if out.get(ev_ctrl_key) == "octopus_iog":
            out[ev_ctrl_key] = "supplier_smart"
            changed = True
    return out, changed


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Seamlessly migrate v1 ConfigEntry keys/values to manufacturer-agnostic v2 schema."""
    version = int(getattr(entry, "version", 1) or 1)
    if version >= 2:
        return True

    new_data, data_changed = _migrate_config_dict_v1_to_v2(dict(entry.data or {}))
    new_options, opt_changed = _migrate_config_dict_v1_to_v2(dict(entry.options or {}))

    if hasattr(hass, "config_entries") and hasattr(hass.config_entries, "async_update_entry"):
        hass.config_entries.async_update_entry(
            entry,
            data=new_data,
            options=new_options,
            version=2,
        )
    else:
        entry.data = new_data
        entry.options = new_options
        entry.version = 2

    _LOGGER.info(
        "GridIQ migrated ConfigEntry %s from v%s -> v2 (data_changed=%s, options_changed=%s)",
        entry.entry_id,
        version,
        data_changed,
        opt_changed,
    )
    return True


_SINGLE_PHASE_ONLY_KEYS: tuple[str, ...] = (
    CONF_GRID_POWER,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_EXPORT_POWER,
    CONF_HOME_POWER,
)
_THREE_PHASE_ONLY_KEYS: tuple[str, ...] = (
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
)


def _prune_orphaned_topology_config(hass: HomeAssistant, entry: ConfigEntry) -> list[str]:
    """Permanently strip leftover opposite-topology grid/load keys from entry.data & entry.options."""
    data = dict(entry.data or {})
    options = dict(entry.options or {})
    merged = {**data, **options}
    is_three = str(merged.get(CONF_PHASE_MODE) or "").strip().lower() == PHASE_THREE

    if is_three:
        has_active_topo = any(bool(merged.get(k)) for k in _THREE_PHASE_ONLY_KEYS)
        stale_keys = _SINGLE_PHASE_ONLY_KEYS if has_active_topo else ()
    else:
        has_active_topo = any(bool(merged.get(k)) for k in _SINGLE_PHASE_ONLY_KEYS)
        stale_keys = _THREE_PHASE_ONLY_KEYS if has_active_topo else ()

    removed: list[str] = []
    data_changed = False
    options_changed = False
    for key in stale_keys:
        if key in data and data[key] not in (None, ""):
            removed.append(f"{key}={data[key]}")
            data.pop(key, None)
            data_changed = True
        elif key in data:
            data.pop(key, None)
            data_changed = True
        if key in options and options[key] not in (None, ""):
            if not any(r.startswith(f"{key}=") for r in removed):
                removed.append(f"{key}={options[key]}")
            options.pop(key, None)
            options_changed = True
        elif key in options:
            options.pop(key, None)
            options_changed = True

    if data_changed or options_changed:
        if hasattr(hass, "config_entries") and hasattr(hass.config_entries, "async_update_entry"):
            hass.config_entries.async_update_entry(entry, data=data, options=options)
        else:
            entry.data = data
            entry.options = options
        if removed:
            _LOGGER.info(
                "GridIQ pruned orphaned %s config mapping(s) from ConfigEntry %s: %s",
                "single-phase" if is_three else "3-phase",
                entry.entry_id,
                ", ".join(removed),
            )
    return removed




@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/reset_thermal_learner",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_reset_thermal_learner(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reset passive thermal learner samples, SPF ledger & calibration history."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = await async_reset_thermal_learner(coordinator)
    coordinator.data["thermal_learner"] = payload
    connection.send_result(msg["id"], {"ok": True, "thermal_learner": payload})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/bootstrap_thermal_learner",
        vol.Optional("entry_id"): str,
        vol.Optional("days", default=14): vol.All(vol.Coerce(int), vol.Range(min=1, max=30)),
    }
)
@websocket_api.async_response
async def _ws_bootstrap_thermal_learner(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Scan up to 14 days of HA recorder history to seed passive thermal learner immediately."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = await async_bootstrap_thermal_learner_from_history(coordinator, days=int(msg.get("days", 14)))
    coordinator.data["thermal_learner"] = payload
    connection.send_result(msg["id"], {"ok": True, "thermal_learner": payload})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_thermal_learning",
        vol.Required("enabled"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_set_thermal_learning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pause or resume passive thermal learning."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    tl = get_thermal_learning_state(coordinator)
    tl["enabled"] = bool(msg["enabled"])
    tl["last_status"] = "Learning active" if tl["enabled"] else "Paused by user"
    await coordinator.storage.async_save()
    payload = get_thermal_learner_payload(coordinator)
    coordinator.data["thermal_learner"] = payload
    connection.send_result(msg["id"], {"ok": True, "thermal_learner": payload})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_deferrable_appliances",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_deferrable_appliances(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return all configured deferrable appliances, 15-min curves, and optimal slots."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    connection.send_result(
        msg["id"],
        coordinator.data.get("deferrable_appliances")
        or {"configured_count": 0, "queued_count": 0, "appliances": []},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/queue_deferrable_appliance",
        vol.Optional("entry_id"): str,
        vol.Required("slot_id"): str,
    }
)
@websocket_api.async_response
async def _ws_queue_deferrable_appliance(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Queue a deferrable appliance for its next optimal slot and notify."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.deferrable_loads import async_queue_deferrable_appliance

    res = await async_queue_deferrable_appliance(coordinator, str(msg["slot_id"]))
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/cancel_deferrable_appliance",
        vol.Optional("entry_id"): str,
        vol.Required("slot_id"): str,
    }
)
@websocket_api.async_response
async def _ws_cancel_deferrable_appliance(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Cancel a queued deferrable appliance."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.deferrable_loads import async_cancel_deferrable_appliance

    res = await async_cancel_deferrable_appliance(coordinator, str(msg["slot_id"]))
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/save_deferrable_profile",
        vol.Optional("entry_id"): str,
        vol.Required("slot_id"): str,
        vol.Optional("profile_mode"): str,
        vol.Optional("custom_steps_15m"): [vol.Coerce(float)],
        vol.Optional("programme"): str,
    }
)
@websocket_api.async_response
async def _ws_save_deferrable_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save custom 15-minute bar curve or active profile mode for a deferrable appliance."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.deferrable_loads import async_save_deferrable_profile

    res = await async_save_deferrable_profile(
        coordinator,
        str(msg["slot_id"]),
        profile_mode=msg.get("profile_mode"),
        custom_steps_15m=msg.get("custom_steps_15m"),
        programme=msg.get("programme"),
    )
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/reset_deferrable_profile",
        vol.Optional("entry_id"): str,
        vol.Required("slot_id"): str,
        vol.Optional("programme"): str,
    }
)
@websocket_api.async_response
async def _ws_reset_deferrable_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reset passive learned Shelly cycles for a deferrable appliance back to preset."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.deferrable_loads import async_save_deferrable_profile

    res = await async_save_deferrable_profile(
        coordinator,
        str(msg["slot_id"]),
        profile_mode="auto",
        reset_learned=True,
        programme=msg.get("programme"),
    )
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_deferrable_programme",
        vol.Optional("entry_id"): str,
        vol.Required("slot_id"): str,
        vol.Required("option"): str,
    }
)
@websocket_api.async_response
async def _ws_set_deferrable_programme(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Select programme on a brand-neutral select/input_select entity and update its 15-min curve."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.deferrable_loads import async_set_deferrable_programme

    res = await async_set_deferrable_programme(
        coordinator, str(msg["slot_id"]), str(msg["option"])
    )
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_space_heating_pause",
        vol.Optional("entry_id"): str,
        vol.Required("pause"): bool,
    }
)
@websocket_api.async_response
async def _ws_set_space_heating_pause(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Safely pause or resume heat pump space heating on demand (e.g. Vaillant eBUS test)."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if not coordinator.heat_pump_enabled:
        connection.send_error(msg["id"], "heatpump_disabled", "Heat pump module is not enabled.")
        return
    from .engines.thermal_engine import async_set_space_heating_pause

    res = await async_set_space_heating_pause(coordinator, pause=bool(msg["pause"]))
    coordinator.async_set_updated_data(coordinator.data)
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/set_coupled_thermal_execute",
        vol.Required("enabled"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_set_coupled_thermal_execute(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Enable or disable opt-in execution of the winning coupled thermal strategy."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    want = bool(msg["enabled"])
    if want and not getattr(coordinator, "tariff_configured", True):
        connection.send_result(
            msg["id"],
            {
                "ok": False,
                "reason": "tariff_not_configured",
                "coupled_thermal": coordinator.data.get("coupled_thermal"),
            },
        )
        return
    coordinator.controls["coupled_thermal_execute"] = want
    coordinator.storage.set_persisted_control("coupled_thermal_execute", want)
    await coordinator.storage.async_save()
    await coordinator.async_predict_heatpump_load()
    if coordinator.controls.get("mpc_master_switch", False):
        await coordinator.async_run_mpc_loop()
    connection.send_result(
        msg["id"],
        {"ok": True, "coupled_thermal": coordinator.data.get("coupled_thermal")},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/get_plan_explainer_info",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_get_plan_explainer_info(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return available HA LLM Conversation Agents and Quick-Explain topics."""
    from .engines.plan_explainer import list_available_conversation_agents

    connection.send_result(msg["id"], list_available_conversation_agents(hass))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/ask_plan_explainer",
        vol.Optional("question", default=""): str,
        vol.Optional("topic"): vol.Any(str, None),
        vol.Optional("agent_id"): vol.Any(str, None),
        vol.Optional("conversation_id"): vol.Any(str, None),
        vol.Optional("history"): vol.Any(list, None),
        vol.Optional("last_topic"): vol.Any(str, None),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_ask_plan_explainer(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Answer a question about the 48h plan via GridIQ Instant or a multi-turn HA LLM Agent."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    from .engines.plan_explainer import async_explain_plan

    res = await async_explain_plan(
        coordinator,
        question=str(msg.get("question") or ""),
        topic=msg.get("topic"),
        agent_id=msg.get("agent_id"),
        conversation_id=msg.get("conversation_id"),
        history=msg.get("history"),
        last_topic=msg.get("last_topic"),
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/toggle_load_day_exclusion",
        vol.Required("date"): str,
        vol.Required("exclude"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_toggle_load_day_exclusion(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Manually exclude or re-include a calendar day in 7-day Household Load Learning."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    d_str = str(msg["date"]).strip()
    want_exclude = bool(msg["exclude"])
    coordinator.storage.set_usage_day_exclusion(d_str, "manual" if want_exclude else "include")
    await coordinator.storage.async_save()
    from .engines.load_forecaster import get_load_learning_payload

    payload = get_load_learning_payload(coordinator)
    coordinator.data["load_learning"] = payload
    connection.send_result(msg["id"], {"ok": True, "load_learning": payload})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridiq/log_gen_service",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def _ws_log_gen_service(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Record completed generator oil change / service & reset service-hour counter."""
    coordinator = _resolve_ws_coordinator(hass, connection, msg)
    if coordinator is None:
        return
    res = await async_log_generator_service(coordinator)
    connection.send_result(msg["id"], res)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridIQ Energy Controller from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    _prune_orphaned_topology_config(hass, entry)
    _migrate_legacy_entity_unique_ids(hass, entry)

    await _async_register_frontend(hass)

    storage = GridIQStorage(hass)
    await storage.async_load()

    coordinator = GridIQCoordinator(hass, entry, storage)
    hass.data[DOMAIN][entry.entry_id] = coordinator

    ws_reg: set[str] = hass.data[DOMAIN].setdefault("_ws_registered_cmds", set())
    for cmd_name, cmd_fn in (
        ("gridiq/get_config", _ws_get_config),
        ("gridiq/get_tariff_plans", _ws_get_tariff_plans),
        ("gridiq/get_battery_learning", _ws_get_battery_learning),
        ("gridiq/get_load_learning", _ws_get_load_learning),
        ("gridiq/get_solar_damping", _ws_get_solar_damping),
        ("gridiq/set_ev_charge_plan", _ws_set_ev_charge_plan),
        ("gridiq/ev_calibration", _ws_ev_calibration),
        ("gridiq/grid_outage_action", _ws_grid_outage_action),
        ("gridiq/reset_pv_string_doctor", _ws_reset_pv_string_doctor),
        ("gridiq/run_what_if", _ws_run_what_if),
        ("gridiq/optimize_strategy", _ws_optimize_strategy),
        ("gridiq/get_optimize_progress", _ws_get_optimize_progress),
        ("gridiq/apply_what_if_strategy", _ws_apply_what_if_strategy),
        ("gridiq/run_annual_simulation", _ws_run_annual_simulation),
        ("gridiq/get_annual_progress", _ws_get_annual_progress),
        ("gridiq/run_seasonal_playbook", _ws_run_seasonal_playbook),
        ("gridiq/run_annual_tournament", _ws_run_annual_tournament),
        ("gridiq/save_annual_run", _ws_save_annual_run),
        ("gridiq/delete_annual_run", _ws_delete_annual_run),
        ("gridiq/set_plan_override", _ws_set_plan_override),
        ("gridiq/clear_plan_override", _ws_clear_plan_override),
        ("gridiq/set_shadow_mode", _ws_set_shadow_mode),
        ("gridiq/get_savings_ledger", _ws_get_savings_ledger),
        ("gridiq/delete_ledger_entry", _ws_delete_ledger_entry),
        ("gridiq/get_commissioning", _ws_get_commissioning),
        ("gridiq/start_commissioning", _ws_start_commissioning),
        ("gridiq/commissioning_action", _ws_commissioning_action),
        ("gridiq/get_flexibility", _ws_get_flexibility),
        ("gridiq/join_flexibility_event", _ws_join_flexibility_event),
        ("gridiq/leave_flexibility_event", _ws_leave_flexibility_event),
        ("gridiq/test_flex_notification", _ws_test_flex_notification),
        ("gridiq/test_health_alert", _ws_test_health_alert),
        ("gridiq/get_adapter_events", _ws_get_adapter_events),
        ("gridiq/dismiss_adapter_events", _ws_dismiss_adapter_events),
        ("gridiq/reapply_adapter", _ws_reapply_adapter),
        ("gridiq/clear_adapter_events", _ws_clear_adapter_events),
        ("gridiq/get_decision_timeline", _ws_get_decision_timeline),
        ("gridiq/clear_decision_timeline", _ws_clear_decision_timeline),
        ("gridiq/get_diagnostics", _ws_get_diagnostics),
        ("gridiq/reset_thermal_learner", _ws_reset_thermal_learner),
        ("gridiq/bootstrap_thermal_learner", _ws_bootstrap_thermal_learner),
        ("gridiq/set_thermal_learning", _ws_set_thermal_learning),
        ("gridiq/set_coupled_thermal_execute", _ws_set_coupled_thermal_execute),
        ("gridiq/set_space_heating_pause", _ws_set_space_heating_pause),
        ("gridiq/get_deferrable_appliances", _ws_get_deferrable_appliances),
        ("gridiq/queue_deferrable_appliance", _ws_queue_deferrable_appliance),
        ("gridiq/cancel_deferrable_appliance", _ws_cancel_deferrable_appliance),
        ("gridiq/save_deferrable_profile", _ws_save_deferrable_profile),
        ("gridiq/reset_deferrable_profile", _ws_reset_deferrable_profile),
        ("gridiq/set_deferrable_programme", _ws_set_deferrable_programme),
        ("gridiq/log_gen_service", _ws_log_gen_service),
        ("gridiq/get_plan_explainer_info", _ws_get_plan_explainer_info),
        ("gridiq/ask_plan_explainer", _ws_ask_plan_explainer),
        ("gridiq/toggle_load_day_exclusion", _ws_toggle_load_day_exclusion),
    ):
        if cmd_name not in ws_reg:
            websocket_api.async_register_command(hass, cmd_fn)
            ws_reg.add(cmd_name)
    hass.data[DOMAIN]["_ws_registered"] = True

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _prune_stale_entities(hass, entry, coordinator)
    if getattr(coordinator, "_controls_migration_dirty", False):
        coordinator._controls_migration_dirty = False
        await storage.async_save()
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        hass.data[DOMAIN].pop(entry.entry_id, None)
        raise

    coordinator.async_setup_listeners()

    _async_register_services(hass)
    from .llm_api import sync_llm_api_registration

    sync_llm_api_registration(hass)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


def _async_register_services(hass: HomeAssistant) -> None:
    """Register GridIQ domain services for automations, Developer Tools, and dashboard buttons."""
    if hass.data[DOMAIN].get("_services_registered"):
        return

    async def handle_dispatch(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_run_dispatcher()

    async def handle_overnight(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_calculate_overnight_target()

    async def handle_tariff_sim(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_run_tariff_simulation(
                override_export_rates=call.data.get("override_export_rates"),
                test_spike_preset=bool(call.data.get("test_spike_preset", False)),
            )

    async def handle_refresh_tariffs(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_refresh_tariffs(force=True)
            await coordinator.async_update_billing()
            await coordinator.async_calculate_overnight_target()
            await coordinator.async_run_tariff_simulation()
            await coordinator.async_run_dispatcher()

    async def handle_damping(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_update_solar_damping()

    async def handle_hp_predict(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_predict_heatpump_load()

    async def handle_dhw_sim(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_optimize_dhw()

    async def handle_dhw_boost(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_trigger_dhw_boost()

    async def handle_ev_run(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_run_ev_controller()

    async def handle_ev_refresh(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_refresh_ev_vehicles(
                only_home=bool(call.data.get("only_home", False)),
                reason="manual",
            )

    async def handle_set_plan_override(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            try:
                await async_set_plan_override(
                    coordinator,
                    str(call.data["preset"]),
                    duration_hours=call.data.get("duration_hours"),
                    until_midnight=bool(call.data.get("until_midnight", False)),
                    target_soc_pct=call.data.get("target_soc_pct"),
                    reserve_soc_pct=call.data.get("reserve_soc_pct"),
                    load_scale_pct=call.data.get("load_scale_pct"),
                    action=call.data.get("action"),
                    note=str(call.data.get("note") or ""),
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err

    async def handle_clear_plan_override(call: ServiceCall) -> None:
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await async_clear_plan_override(coordinator)

    async def handle_set_ev_charge_plan(call: ServiceCall) -> None:
        """Set per-vehicle 48h EV charge plan (Ready By date/time, Max Price, Strict vs Target, +kWh)."""
        from .engines.ev_planner import get_default_ev_plan_config

        vid = str(call.data.get("vehicle") or "ev1").strip().lower()
        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            cfg = {**get_default_ev_plan_config(vid), **coordinator.storage.get_ev_plan_config(vid)}
            if "ready_by_mode" in call.data:
                cfg["ready_by_mode"] = str(call.data["ready_by_mode"])
            elif call.data.get("ready_by_date"):
                cfg["ready_by_mode"] = "date"
            if "ready_by_time" in call.data:
                cfg["ready_by_time"] = str(call.data["ready_by_time"])
            if "ready_by_date" in call.data:
                cfg["ready_by_date"] = call.data["ready_by_date"]
            if "add_kwh" in call.data:
                cfg["add_kwh"] = max(0.0, min(150.0, float(call.data["add_kwh"])))
            if "max_price_p" in call.data:
                cfg["max_price_p"] = call.data["max_price_p"]
            if "strict_max_price" in call.data:
                cfg["strict_max_price"] = bool(call.data["strict_max_price"])
            if "target_soc" in call.data and vid in ("ev1", "ev2", "ev3", "ev4", "ev5", "ev6"):
                coordinator.controls[f"{vid}_target_soc"] = max(20.0, min(100.0, float(call.data["target_soc"])))
            coordinator.storage.set_ev_plan_config(vid, cfg)
            await coordinator.storage.async_save()
            await coordinator.async_run_simulation()
            await coordinator.async_run_ev_controller()

    async def handle_seed_models(call: ServiceCall) -> None:
        """Admin-only: seed solar damping, hourly load profile, Tau, solar gain, and/or HTC."""
        targets = _resolve_target_coordinators(hass, call.data.get("entry_id"))
        for coordinator in targets:
            try:
                seeded = await coordinator.async_seed_models(
                    solar_damping_factors=call.data.get("solar_damping_factors"),
                    hourly_load_profile=call.data.get("hourly_load_profile"),
                    seed_days=int(call.data.get("seed_days", 7)),
                    thermal_tau_hours=call.data.get("thermal_tau_hours"),
                    solar_gain_coeff=call.data.get("solar_gain_coeff"),
                    design_htc=call.data.get("design_htc"),
                    recalculate_now=bool(call.data.get("recalculate_now", True)),
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            if not seeded:
                raise HomeAssistantError(
                    "Provide at least one model value to seed (solar_damping_factors, "
                    "hourly_load_profile, thermal_tau_hours, solar_gain_coeff, or design_htc)."
                )

    async def handle_seed_load_profile(call: ServiceCall) -> None:
        """Admin-only migration: seed 24h baseline load profile from legacy helpers or list."""
        raw_vals = call.data.get("hourly_values")
        seed_days = max(1, min(30, int(call.data.get("seed_days", 7))))

        profile: list[float] = []
        if isinstance(raw_vals, list) and len(raw_vals) == 24:
            profile = [max(0.0, min(25.0, round(float(v), 3))) for v in raw_vals]
        else:
            found = 0
            for hr_name in _LEGACY_HOUR_HELPER_NAMES:
                st = hass.states.get(f"input_number.{hr_name}_soc")
                val = 1.0
                if st is not None and st.state not in ("unknown", "unavailable", None):
                    try:
                        val = max(0.0, min(25.0, round(float(st.state), 3)))
                        found += 1
                    except (ValueError, TypeError):
                        pass
                profile.append(val)

            if found == 0:
                _LOGGER.warning(
                    "gridiq.seed_load_profile found no legacy input_number.*_soc helpers and no hourly_values list"
                )
                return

        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            await coordinator.async_seed_models(
                hourly_load_profile=profile,
                seed_days=seed_days,
                recalculate_now=True,
            )

    async def handle_seed_calibration_history(call: ServiceCall) -> None:
        """Admin-only migration: import validated Tau and Solar Gain runs into GridIQ storage."""
        tau_runs = call.data.get("tau_runs")
        if tau_runs is None:
            st_tau = hass.states.get("sensor.home_tau_history")
            if st_tau is not None:
                tau_runs = _sanitize_legacy_runs(
                    st_tau.attributes.get("runs"), _TAU_RUN_SCHEMA
                )

        solar_runs = call.data.get("solar_gain_runs")
        if solar_runs is None:
            st_sol = hass.states.get("sensor.home_solar_gain_history")
            if st_sol is not None:
                solar_runs = _sanitize_legacy_runs(
                    st_sol.attributes.get("runs"), _SOLAR_GAIN_RUN_SCHEMA
                )

        for coordinator in _resolve_target_coordinators(hass, call.data.get("entry_id")):
            storage_data = coordinator.storage.data
            imported_tau = 0
            if isinstance(tau_runs, list) and tau_runs:
                storage_data["tau_runs"] = list(tau_runs[-30:])
                imported_tau = len(storage_data["tau_runs"])
                taus = [
                    float(r["tau"])
                    for r in storage_data["tau_runs"]
                    if isinstance(r, dict) and r.get("tau") is not None
                ]
                if taus:
                    avg_tau = round(sum(taus) / len(taus), 1)
                    storage_data["home_tau"] = avg_tau
                    cur_htc = float(
                        coordinator.data.get(
                            "home_htc", storage_data.get("home_htc", DEFAULT_DESIGN_HTC)
                        )
                    )
                    coordinator.data["home_thermal_mass"] = round(
                        (avg_tau * cur_htc) / 1000.0, 2
                    )

            imported_solar = 0
            if isinstance(solar_runs, list) and solar_runs:
                storage_data["solar_gain_runs"] = list(solar_runs[-30:])
                imported_solar = len(storage_data["solar_gain_runs"])
                gammas = [
                    float(r["measured_gamma"])
                    for r in storage_data["solar_gain_runs"]
                    if isinstance(r, dict) and r.get("measured_gamma") is not None
                ]
                if gammas:
                    avg_gamma = round(sum(gammas) / len(gammas), 1)
                    storage_data["solar_gain_gamma"] = avg_gamma
                    storage_data["solar_gain_coeff"] = avg_gamma
                    coordinator.data["solar_gain_coeff"] = avg_gamma

            if imported_tau == 0 and imported_solar == 0:
                _LOGGER.warning(
                    "gridiq.seed_calibration_history found no valid runs in legacy sensors or action data"
                )
                return

            await coordinator.storage.async_save()
            if coordinator.heat_pump_enabled:
                await coordinator.async_predict_heatpump_load()
            coordinator.async_set_updated_data(coordinator.data)

    standard_services: dict[str, tuple[Any, vol.Schema | None]] = {
        "dispatch_now": (handle_dispatch, None),
        "calculate_overnight_target": (handle_overnight, None),
        "run_tariff_simulation": (handle_tariff_sim, None),
        "refresh_tariffs": (handle_refresh_tariffs, None),
        "tune_solcast": (handle_damping, None),
        "predict_heatpump_load": (handle_hp_predict, None),
        "optimize_dhw": (handle_dhw_sim, None),
        "boost_dhw": (handle_dhw_boost, None),
        "run_ev_controller": (handle_ev_run, None),
        "refresh_ev_vehicles": (handle_ev_refresh, None),
        "set_plan_override": (
            handle_set_plan_override,
            vol.Schema(
                {
                    vol.Optional("entry_id"): str,
                    vol.Required("preset"): vol.In(tuple(PLAN_OVERRIDE_PRESETS.keys())),
                    vol.Optional("duration_hours"): vol.Coerce(float),
                    vol.Optional("until_midnight", default=False): bool,
                    vol.Optional("target_soc_pct"): vol.All(vol.Coerce(float), vol.Range(min=10.0, max=100.0)),
                    vol.Optional("reserve_soc_pct"): vol.All(vol.Coerce(float), vol.Range(min=10.0, max=100.0)),
                    vol.Optional("load_scale_pct"): vol.All(vol.Coerce(float), vol.Range(min=30.0, max=200.0)),
                    vol.Optional("action"): vol.In(("charge", "export")),
                    vol.Optional("note", default=""): str,
                }
            ),
        ),
        "clear_plan_override": (
            handle_clear_plan_override,
            vol.Schema({vol.Optional("entry_id"): str}),
        ),
        "set_ev_charge_plan": (
            handle_set_ev_charge_plan,
            vol.Schema(
                {
                    vol.Optional("entry_id"): cv.string,
                    vol.Optional("vehicle", default="ev1"): cv.string,
                    vol.Optional("target_soc"): vol.All(vol.Coerce(float), vol.Range(min=20.0, max=100.0)),
                    vol.Optional("add_kwh"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=150.0)),
                    vol.Optional("ready_by_mode"): vol.In(("daily", "date", "flexible")),
                    vol.Optional("ready_by_time"): cv.string,
                    vol.Optional("ready_by_date"): vol.Any(cv.string, None),
                    vol.Optional("max_price_p"): vol.Any(vol.Coerce(float), None),
                    vol.Optional("strict_max_price"): cv.boolean,
                }
            ),
        ),
    }
    for srv_name, (handler, schema) in standard_services.items():
        hass.services.async_register(DOMAIN, srv_name, handler, schema=schema)

    admin_services: dict[str, tuple[Any, vol.Schema]] = {
        "seed_models": (handle_seed_models, SEED_MODELS_SCHEMA),
        "seed_load_profile": (handle_seed_load_profile, SEED_LOAD_PROFILE_SCHEMA),
        "seed_calibration_history": (
            handle_seed_calibration_history,
            SEED_CALIBRATION_HISTORY_SCHEMA,
        ),
    }
    for srv_name, (handler, schema) in admin_services.items():
        ha_service.async_register_admin_service(
            hass, DOMAIN, srv_name, handler, schema=schema
        )

    # Companion read-only response services (SupportsResponse.ONLY) for automations & pre-2026.10 HA
    from .llm_api import (
        build_decision_timeline_summary,
        build_health_check_summary,
        build_plan_summary,
        build_savings_summary,
        build_system_status_payload,
    )

    def _single_coord(entry_id: str | None) -> GridIQCoordinator:
        return _resolve_target_coordinators(hass, entry_id)[0]

    async def handle_get_system_status(call: ServiceCall) -> dict[str, Any]:
        return build_system_status_payload(_single_coord(call.data.get("entry_id")))

    async def handle_get_decision_timeline(call: ServiceCall) -> dict[str, Any]:
        return build_decision_timeline_summary(
            _single_coord(call.data.get("entry_id")),
            category=call.data.get("category"),
            around_time=call.data.get("around_time"),
            window_minutes=int(call.data.get("window_minutes", 90)),
            limit=int(call.data.get("limit", 12)),
        )

    async def handle_get_plan(call: ServiceCall) -> dict[str, Any]:
        return build_plan_summary(
            _single_coord(call.data.get("entry_id")),
            day=str(call.data.get("day", "today")),
        )

    async def handle_get_savings_summary(call: ServiceCall) -> dict[str, Any]:
        return build_savings_summary(
            _single_coord(call.data.get("entry_id")),
            days_limit=int(call.data.get("days_limit", 7)),
        )

    async def handle_get_health_check(call: ServiceCall) -> dict[str, Any]:
        return build_health_check_summary(_single_coord(call.data.get("entry_id")))

    response_services: dict[str, tuple[Any, vol.Schema]] = {
        "get_system_status": (
            handle_get_system_status,
            vol.Schema({vol.Optional("entry_id"): str}),
        ),
        "get_decision_timeline": (
            handle_get_decision_timeline,
            vol.Schema(
                {
                    vol.Optional("entry_id"): str,
                    vol.Optional("around_time"): str,
                    vol.Optional("window_minutes", default=90): vol.All(
                        vol.Coerce(int), vol.Range(min=15, max=720)
                    ),
                    vol.Optional("category", default="all"): str,
                    vol.Optional("limit", default=12): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=50)
                    ),
                }
            ),
        ),
        "get_plan": (
            handle_get_plan,
            vol.Schema(
                {
                    vol.Optional("entry_id"): str,
                    vol.Optional("day", default="today"): vol.In(("today", "tomorrow", "48h")),
                }
            ),
        ),
        "get_savings_summary": (
            handle_get_savings_summary,
            vol.Schema(
                {
                    vol.Optional("entry_id"): str,
                    vol.Optional("days_limit", default=7): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=30)
                    ),
                }
            ),
        ),
        "get_health_check": (
            handle_get_health_check,
            vol.Schema({vol.Optional("entry_id"): str}),
        ),
    }

    supports_resp_only = None
    try:
        from homeassistant.core import SupportsResponse as _SR

        supports_resp_only = _SR.ONLY
    except ImportError:
        supports_resp_only = None

    for srv_name, (handler, schema) in response_services.items():
        if supports_resp_only is not None:
            hass.services.async_register(
                DOMAIN,
                srv_name,
                handler,
                schema=schema,
                supports_response=supports_resp_only,
            )
        else:
            hass.services.async_register(DOMAIN, srv_name, handler, schema=schema)

    hass.data[DOMAIN]["_services_registered"] = True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a GridIQ config entry, restoring active hardware baselines first."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_unload_listeners()

    # Restore saved inverter/heat-pump settings when unloading an actively controlled hub
    await coordinator.async_restore_hardware_on_unload(is_removal=False)

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        from .llm_api import sync_llm_api_registration

        sync_llm_api_registration(hass)
        if not _get_active_coordinators(hass) and hass.data[DOMAIN].get("_services_registered"):
            for srv_name in _SERVICE_NAMES:
                hass.services.async_remove(DOMAIN, srv_name)
            hass.data[DOMAIN]["_services_registered"] = False
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Restore any saved original hardware settings when the integration entry is removed."""
    storage = GridIQStorage(hass)
    await storage.async_load()
    coordinator = GridIQCoordinator(hass, entry, storage)
    try:
        await coordinator.async_restore_hardware_on_unload(is_removal=True)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridIQ removal baseline restore encountered error: %s", err)
