"""Config flow and Options flow for GridIQ Energy Controller."""

from __future__ import annotations

from typing import Any
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .adapters.heatpumps.vaillant_ebusd import discover_vaillant_ebusd_readonly
from .adapters.registry import (
    detect_default_charger_adapter_id,
    detect_default_heatpump_adapter_id,
    detect_default_inverter_adapter_id,
    get_charger_adapter,
    get_charger_select_options,
    get_heatpump_adapter,
    get_heatpump_select_options,
    get_inverter_adapter,
    get_inverter_select_options,
    get_vehicle_adapter,
    get_vehicle_select_options,
    has_any_detected_ev_charger,
    resolve_charger_adapter,
    resolve_heatpump_adapter,
    resolve_inverter_adapter,
    resolve_vehicle_adapter,
)
from .adapters.tariffs import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    DEFAULT_EU_TARIFF_PAIRING,
    DEFAULT_COMPARE_TARIFF_PAIRINGS,
    get_dno_region_select_options,
    get_pairing,
    get_pairing_select_options,
)
from .adapters.solar import discover_solar_entities, get_solar_select_options
from .engines.offgrid_generator import discover_victron_generator_entities
from .adapters.tariffs.eu_spot_adapter import discover_eu_spot_entities
from .adapters.tariffs.kraken_fetcher import async_resolve_postcode_to_dno
from .currency import get_currency_select_options
from .adapters.vehicles.base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_CONTROL,
    CONF_VEHICLE_MAX_AMPS,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_REFRESH_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    CONF_VEHICLE_TRACKER_ENTITY,
    CONF_VEHICLE_WAKE_ENTITY,
)
from .const import (
    CONF_ENABLE_SOLAR_PV,
    CONF_ENABLE_INVERTER_BATTERY,
    DEFAULT_GEN_SERVICE_INTERVAL_HRS,
    DEFAULT_GEN_FUEL_PRICE_PER_L,
    DEFAULT_GEN_FUEL_L_PER_HR,
    DEFAULT_GEN_EXERCISE_INTERVAL_DAYS,
    DEFAULT_GEN_EXERCISE_DURATION_MIN,
    DEFAULT_GEN_COHEAT_ENABLED,
    CONF_HOME_FLOOR_AREA_M2,
    CONF_GEN_SERVICE_INTERVAL_HRS,
    CONF_GEN_FUEL_PRICE_PER_L,
    CONF_GEN_FUEL_L_PER_HR,
    CONF_GEN_EXERCISE_INTERVAL_DAYS,
    CONF_GEN_EXERCISE_DURATION_MIN,
    CONF_GEN_COHEAT_ENABLED,
    OFFGRID_SCENE_HOME,
    OFFGRID_SCENE_CAMPERVAN,
    OFFGRID_SCENE_BOAT,
    MARKET_REGION_OFFGRID,
    GEN_CTRL_VICTRON_MODBUS,
    GEN_CTRL_VICTRON_GX,
    GEN_CTRL_GENERIC_SWITCH,
    GEN_CTRL_ADVISORY,
    GEN_BULK_MODE_MANUAL,
    GEN_BULK_MODE_AUTO,
    DEFAULT_OFFGRID_VISUAL_SCENE,
    DEFAULT_GEN_RATED_KW,
    DEFAULT_GEN_QUIET_EMERGENCY_SOC,
    DEFAULT_GEN_MIN_RUNTIME_MIN,
    DEFAULT_GEN_MIN_COOLDOWN_MIN,
    DEFAULT_GEN_FUEL_COST_PER_KWH,
    DEFAULT_GEN_FAV_WEEKEND_START,
    DEFAULT_GEN_FAV_WEEKEND_END,
    DEFAULT_GEN_FAV_WEEKDAY_START,
    DEFAULT_GEN_FAV_WEEKDAY_END,
    DEFAULT_GEN_CONTROL_METHOD,
    DEFAULT_GEN_BULK_MAX_SOC,
    DEFAULT_GEN_BULK_CUTOFF_MODE,
    CONF_OFFGRID_VISUAL_SCENE,
    CONF_GEN_START_SWITCH,
    CONF_GEN_RATED_KW,
    CONF_GEN_QUIET_EMERGENCY_SOC,
    CONF_GEN_POWER_ENTITY,
    CONF_GEN_MIN_RUNTIME_MIN,
    CONF_GEN_MIN_COOLDOWN_MIN,
    CONF_GEN_FUEL_COST_PER_KWH,
    CONF_GEN_FAV_WEEKEND_START,
    CONF_GEN_FAV_WEEKEND_END,
    CONF_GEN_FAV_WEEKDAY_START,
    CONF_GEN_FAV_WEEKDAY_END,
    CONF_GEN_CONTROL_METHOD,
    CONF_GEN_BULK_MAX_SOC,
    CONF_GEN_BULK_CUTOFF_MODE,
    SOLAR_BACKEND_SOLCAST,
    SOLAR_BACKEND_OPEN_METEO,
    SOLAR_BACKEND_GENERIC,
    SOLAR_BACKEND_FORECAST_SOLAR,
    DEFAULT_SOLAR_FORECAST_BACKEND,
    DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H,
    CONF_SOLAR_FORECAST_ENTITIES,
    CONF_SKIP_TARIFF_SETUP,
    CONF_SOLAR_FORECAST_BACKEND,
    CONF_TARIFF_CONFIGURED,
    CONF_FORECAST_SOLAR_SHIFT_BACK_1H,
    CONF_FORECAST_SOLAR_ENTRY_IDS,
    DEFAULT_ENABLE_CAPACITY_TARIFF,
    DEFAULT_CAPACITY_WINDOW_MIN,
    DEFAULT_CAPACITY_TOP_N_PEAKS,
    DEFAULT_CAPACITY_TARGET_KW,
    DEFAULT_CAPACITY_RATE_PER_KW_MONTH,
    DEFAULT_CAPACITY_NIGHT_WEIGHT,
    DEFAULT_CAPACITY_FLOOR_KW,
    CONF_ENABLE_CAPACITY_TARIFF,
    CONF_CAPACITY_WINDOW_MIN,
    CONF_CAPACITY_TOP_N_PEAKS,
    CONF_CAPACITY_TARGET_KW,
    CONF_CAPACITY_RATE_PER_KW_MONTH,
    CONF_CAPACITY_NIGHT_WEIGHT,
    CONF_CAPACITY_FLOOR_KW,
    MARKET_REGION_UK,
    MARKET_REGION_EU,
    DEFAULT_MARKET_REGION,
    DEFAULT_EU_VAT_PCT,
    DEFAULT_EU_SPOT_IS_ALL_IN,
    DEFAULT_EU_IMPORT_SURCHARGE,
    DEFAULT_EU_EXPORT_VAT_APPLIES,
    DEFAULT_EU_EXPORT_SURCHARGE,
    DEFAULT_EU_DSO_HOURLY_FEES,
    CONF_REFERENCE_FLAT_RATE,
    CONF_MARKET_REGION,
    CONF_EU_VAT_PCT,
    CONF_EU_SPOT_IS_ALL_IN,
    CONF_EU_IMPORT_SURCHARGE,
    CONF_EU_EXPORT_VAT_APPLIES,
    CONF_EU_EXPORT_SURCHARGE,
    CONF_EU_DSO_HOURLY_FEES,
    CONF_CURRENCY_CODE,
    DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BMS_CHARGE_LIMIT_ENTITY,
    CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_COMPARE_TARIFF_PAIRINGS,
    CONF_DHW_CYLINDER_TEMP,
    CONF_DHW_SCHEDULE_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_EBUSD_OPERATING_MODE_ENTITY,
    CONF_EBUSD_PREFIX,
    CONF_EBUSD_ROOM_SETPOINT_ENTITY,
    CONF_HEISHAMON_PREFIX,
    CONF_SG_READY_ALLOW_BLOCK,
    CONF_SG_READY_ALLOW_STATE4,
    CONF_SG_READY_INVERT_LOGIC,
    CONF_SG_READY_SG1_SWITCH,
    CONF_SG_READY_SG2_SWITCH,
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
    CONF_HP_RETURN_TEMP,
    CONF_VAILLANT_EBUSD_AUTODETECT,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_ENABLE_LLM_API,
    CONF_ENABLE_EV,
    CONF_ENABLE_HEAT_PUMP,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_START_IN_SHADOW_MODE,
    CONF_EV1_ADAPTER,
    CONF_EV1_CONTROL,
    CONF_EV1_CAPACITY_KWH,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_PROFILE,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_PLUGGED_STATES,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_UNPLUGGED_STATES,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_ADAPTER,
    CONF_EV2_CONTROL,
    CONF_EV2_CAPACITY_KWH,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_PROFILE,
    CONF_VEHICLE_CAPACITY_KWH,
    CONF_VEHICLE_PROFILE,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_PLUGGED_STATES,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_UNPLUGGED_STATES,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_EXTRA_VEHICLES,
    CONF_EV_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CHARGER_CHARGING_STATES,
    CONF_EV_CHARGER_CONNECTED_STATES,
    CONF_EV_CHARGER_DISCONNECTED_STATES,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODBUS_HUB,
    CONF_EV_MODBUS_SLAVE_ID,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    CONF_EV_CHARGER1_NAME,
    CONF_EV_PHASE_LINE,
    CONF_EV_SEPARATE_FUSE_AMPS,
    CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS,
    CONF_ENABLE_SECOND_EV_CHARGER,
    CONF_EV_CHARGER2_NAME,
    CONF_EV_CHARGER2_BACKEND,
    CONF_EV_CHARGER2_WIRING_POSITION,
    CONF_EV_CHARGER2_PHASE_MODE,
    CONF_EV_CHARGER2_PHASE_LINE,
    CONF_EV_CHARGER2_POWER,
    CONF_EV_CHARGER2_POWER_L1,
    CONF_EV_CHARGER2_POWER_L2,
    CONF_EV_CHARGER2_POWER_L3,
    CONF_EV_CHARGER2_STATUS_ENTITY,
    CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY,
    CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
    CONF_EV_CHARGER2_MODE_ENTITY,
    CONF_EV_CHARGER2_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGER2_MODBUS_HUB,
    CONF_EV_CHARGER2_MODBUS_SLAVE_ID,
    CONF_EV_CHARGER2_DISPLAY_CONTROL_SENSOR,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    AXLE_MODE_EVENTS_ONLY,
    AXLE_MODE_SELF_DISPATCH,
    CONF_AXLE_API_TOKEN,
    CONF_AXLE_DISPATCH_MODE,
    CONF_AXLE_EVENT_ENTITY,
    CONF_ENABLE_AXLE_VPP,
    CONF_ENABLE_FLEX_NOTIFICATIONS,
    CONF_ENABLE_HEALTH_ALERTS,
    CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
    CONF_HEALTH_NOTIFY_TARGETS,
    CONF_HEALTH_OFFLINE_MIN,
    CONF_HEALTH_OVERNIGHT_MISS_PCT,
    CONF_HEALTH_PV_DROP_PCT,
    CONF_FLEX_NOTIFY_LEAD_MIN,
    CONF_FLEX_NOTIFY_TARGETS,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_FOX_RATED_POWER_KW,
    CONF_GIV_CHARGE_END1,
    CONF_GIV_CHARGE_START1,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
    CONF_GIV_DISCHARGE_END1,
    CONF_GIV_DISCHARGE_START1,
    CONF_GIV_ECO_SWITCH_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GIV_RATED_POWER_KW,
    CONF_GOODWE_CONTROL_METHOD,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_ECO_SOC_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_GOODWE_RATED_POWER_KW,
    CONF_OCTOPLUS_POINTS_ENTITY,
    CONF_POWER_DOWN_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_GRID_OUTAGE_SENSOR,
    CONF_GRID_SWITCH_POSITION,
    CONF_HARDWARE_FAILSAFE_MINUTES,
    DEFAULT_HARDWARE_FAILSAFE_MINUTES,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_SLAVE_ID,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_BACKEND,
    CONF_HP_CONTROL_MODE,
    HP_CONTROL_MODE_ACTIVE,
    HP_CONTROL_MODE_SHADOW,
    CONF_HEATPUMP_MODEL,
    SEC_WIRING_AC_OUT,
    SEC_WIRING_AC_IN,
    SEC_PRIORITY_PRIMARY_FIRST,
    SEC_PRIORITY_HIGHEST_EFF,
    SEC_PRIORITY_BALANCED_SOC,
    DEFAULT_SEC_WIRING_POSITION,
    DEFAULT_SEC_WAKE_THRESHOLD_KW,
    DEFAULT_SEC_PRIORITY_MODE,
    DEFAULT_SEC_MIN_SOC_PCT,
    DEFAULT_SEC_MAX_SOC_PCT,
    DEFAULT_SEC_MAX_DISCHARGE_KW,
    DEFAULT_SEC_MAX_CHARGE_KW,
    DEFAULT_SEC_EFFICIENCY_PCT,
    DEFAULT_SEC_BATTERY_NAME,
    DEFAULT_SEC_BATTERY_CAPACITY_KWH,
    CONF_SEC_WIRING_POSITION,
    CONF_SEC_WAKE_THRESHOLD_KW,
    CONF_SEC_PRIORITY_MODE,
    CONF_SEC_EFFICIENCY_PCT,
    CONF_SEC_MAX_SOC_PCT,
    CONF_SEC_MIN_SOC_PCT,
    CONF_SEC_MAX_DISCHARGE_KW,
    CONF_SEC_MAX_CHARGE_KW,
    CONF_SEC_BATTERY_CAPACITY_KWH,
    CONF_SEC_FORCE_DISCHARGE_SWITCH,
    CONF_SEC_FORCE_CHARGE_SWITCH,
    CONF_SEC_DISCHARGE_LIMIT_ENTITY,
    CONF_SEC_CHARGE_LIMIT_ENTITY,
    CONF_SEC_MIN_SOC_ENTITY,
    CONF_SEC_WORK_MODE_ENTITY,
    CONF_SEC_INVERT_BATTERY_POWER,
    CONF_SEC_PV_POWER,
    CONF_SEC_BATTERY_POWER,
    CONF_SEC_BATTERY_SOC,
    CONF_SEC_INVERTER_BACKEND,
    CONF_SEC_BATTERY_NAME,
    CONF_ENABLE_SECONDARY_BATTERY,
    CONF_HEATPUMP_MANUFACTURER,
    CONF_HOME_POWER,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_FLOW_TEMP,
    CONF_HP_HEATING_CURVE_ENTITY,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_SMART_SLOT_SENSOR,
    CONF_SMART_CHARGE_SWITCH,
    CONF_INVERT_BATTERY_POWER,
    CONF_INVERT_GRID_POWER,
    CONF_INVERTER_OFFGRID_LIMIT_KW,
    CONF_INVERTER_PASSTHROUGH_AMPS,
    CONF_INVERTER_PHASE_COUNT,
    CONF_MAIN_FUSE_AMPS,
    CONF_PHASE_ASSIST_MARGIN_PCT,
    CONF_SMART_LOAD1_NAME,
    CONF_SMART_LOAD1_PHASE,
    CONF_SMART_LOAD1_POWER_ENTITY,
    CONF_SMART_LOAD1_POWER_KW,
    CONF_SMART_LOAD1_PRIORITY,
    CONF_SMART_LOAD1_ROLE,
    CONF_SMART_LOAD1_STAGE2_POWER_KW,
    CONF_SMART_LOAD1_STAGE2_SWITCH,
    CONF_SMART_LOAD1_STAGE3_POWER_KW,
    CONF_SMART_LOAD1_STAGE3_SWITCH,
    CONF_SMART_LOAD1_SWITCH,
    CONF_DEF_APP1_CONTROL_ENTITY,
    CONF_DEF_APP1_DURATION_HRS,
    CONF_DEF_APP1_EARLIEST_START,
    CONF_DEF_APP1_LATEST_FINISH,
    CONF_DEF_APP1_MODE,
    CONF_DEF_APP1_NAME,
    CONF_DEF_APP1_NOTIFY_ON_QUEUE,
    CONF_DEF_APP1_NOTIFY_ON_SHIFT,
    CONF_DEF_APP1_NOTIFY_ON_START,
    CONF_DEF_APP1_PHASE,
    CONF_DEF_APP1_POWER_ENTITY,
    CONF_DEF_APP1_POWER_KW,
    CONF_DEF_APP1_PRESET,
    CONF_DEF_APP1_READY_ENTITY,
    CONF_DEF_APP1_RECURRING,
    CONF_DEF_APP2_CONTROL_ENTITY,
    CONF_DEF_APP2_DURATION_HRS,
    CONF_DEF_APP2_EARLIEST_START,
    CONF_DEF_APP2_LATEST_FINISH,
    CONF_DEF_APP2_MODE,
    CONF_DEF_APP2_NAME,
    CONF_DEF_APP2_NOTIFY_ON_QUEUE,
    CONF_DEF_APP2_NOTIFY_ON_SHIFT,
    CONF_DEF_APP2_NOTIFY_ON_START,
    CONF_DEF_APP2_PHASE,
    CONF_DEF_APP2_POWER_ENTITY,
    CONF_DEF_APP2_POWER_KW,
    CONF_DEF_APP2_PRESET,
    CONF_DEF_APP2_READY_ENTITY,
    CONF_DEF_APP2_RECURRING,
    CONF_DEF_APP3_CONTROL_ENTITY,
    CONF_DEF_APP3_DURATION_HRS,
    CONF_DEF_APP3_EARLIEST_START,
    CONF_DEF_APP3_LATEST_FINISH,
    CONF_DEF_APP3_MODE,
    CONF_DEF_APP3_NAME,
    CONF_DEF_APP3_NOTIFY_ON_QUEUE,
    CONF_DEF_APP3_NOTIFY_ON_SHIFT,
    CONF_DEF_APP3_NOTIFY_ON_START,
    CONF_DEF_APP3_PHASE,
    CONF_DEF_APP3_POWER_ENTITY,
    CONF_DEF_APP3_POWER_KW,
    CONF_DEF_APP3_PRESET,
    CONF_DEF_APP3_READY_ENTITY,
    CONF_DEF_APP3_RECURRING,
    CONF_DEF_APP4_CONTROL_ENTITY,
    CONF_DEF_APP4_DURATION_HRS,
    CONF_DEF_APP4_EARLIEST_START,
    CONF_DEF_APP4_LATEST_FINISH,
    CONF_DEF_APP4_MODE,
    CONF_DEF_APP4_NAME,
    CONF_DEF_APP4_NOTIFY_ON_QUEUE,
    CONF_DEF_APP4_NOTIFY_ON_SHIFT,
    CONF_DEF_APP4_NOTIFY_ON_START,
    CONF_DEF_APP4_PHASE,
    CONF_DEF_APP4_POWER_ENTITY,
    CONF_DEF_APP4_POWER_KW,
    CONF_DEF_APP4_PRESET,
    CONF_DEF_APP4_READY_ENTITY,
    CONF_DEF_APP4_RECURRING,
    DEF_MODE_BUTTON_SCRIPT,
    DEF_MODE_INTERRUPTIBLE,
    DEF_MODE_NOTIFY_ONLY,
    DEF_MODE_SWITCH,
    CONF_SMART_LOAD2_NAME,
    CONF_SMART_LOAD2_PHASE,
    CONF_SMART_LOAD2_POWER_ENTITY,
    CONF_SMART_LOAD2_POWER_KW,
    CONF_SMART_LOAD2_PRIORITY,
    CONF_SMART_LOAD2_ROLE,
    CONF_SMART_LOAD2_SWITCH,
    CONF_SMART_LOAD3_NAME,
    CONF_SMART_LOAD3_PHASE,
    CONF_SMART_LOAD3_POWER_ENTITY,
    CONF_SMART_LOAD3_POWER_KW,
    CONF_SMART_LOAD3_PRIORITY,
    CONF_SMART_LOAD3_ROLE,
    CONF_SMART_LOAD3_SWITCH,
    SMART_LOAD_PHASE_ALL,
    SMART_LOAD_ROLE_BOTH,
    SMART_LOAD_ROLE_DUMP,
    SMART_LOAD_ROLE_SHED,
    DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_INVERTER_PASSTHROUGH_AMPS,
    DEFAULT_INVERTER_PHASE_COUNT,
    DEFAULT_MAIN_FUSE_AMPS,
    DEFAULT_PHASE_ASSIST_MARGIN_PCT,
    DEFAULT_PV_COUPLING,
    PV_COUPLING_AC,
    PV_COUPLING_DC,
    CONF_INVERTER_BACKEND,
    CONF_MIN_SOC_ENTITY,
    CONF_MODBUS_HUB,
    CONF_MODE_OPT_FORCE_CHARGE,
    CONF_MODE_OPT_FORCE_DISCHARGE,
    CONF_MODE_OPT_HOLD,
    CONF_MODE_OPT_SELF_USE,
    CONF_NET_COST_TODAY,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OFFPEAK_WINDOWS,
    CONF_OUTDOOR_TEMP,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_COUPLING,
    CONF_PV_DAILY,
    CONF_PV_STRINGS,
    CONF_PV_POWER,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SMART_SLOT_CAP_HOURS,
    CONF_SMART_SLOT_PASSIVE_WALLBOX,
    CONF_SMART_SLOT_VERIFY_EV_DRAW,
    CONF_SMART_SLOT_WHOLE_HOUSE,
    CONF_LUX_AC_CHARGE_END1,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_START1,
    CONF_LUX_BATTERY_CHARGE_POWER,
    CONF_LUX_BATTERY_DISCHARGE_POWER,
    CONF_LUX_DISCHARGE_END1,
    CONF_LUX_DISCHARGE_START1,
    CONF_LUX_RATED_POWER_KW,
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_COMMAND_TIMEOUT_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SOLAX_BATTERY_HEATING_ENTITY,
    CONF_SOLAX_CONTROL_METHOD,
    CONF_SOLAX_HEATING_END1_ENTITY,
    CONF_SOLAX_HEATING_START1_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
    CONF_SOLAX_RC_DURATION_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SOLAX_RC_TRIGGER_ENTITY,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_PROG1_TIME_ENTITY,
    CONF_SUNSYNK_PROG2_TIME_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_ANKER_POWER_DIRECTION_ENTITY,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_SOLCAST_POLL_INTERVAL,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_STANDING_CHARGE_SENSOR,
    CONF_TARIFF_POSTCODE,
    CONF_TARIFF_REGION,
    CONF_VEBUS_SLAVE_ID,
    CONF_WEATHER_ENTITY,
    CONF_WORK_MODE_ENTITY,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_ENABLE_LLM_API,
    DEFAULT_GOODWE_RATED_POWER_KW,
    DEFAULT_FOX_RATED_POWER_KW,
    DEFAULT_GIV_RATED_POWER_KW,
    DEFAULT_LUX_RATED_POWER_KW,
    DEFAULT_EV_MODBUS_HUB,
    DEFAULT_EV_MODBUS_SLAVE,
    DEFAULT_ENABLE_FLEX_NOTIFICATIONS,
    DEFAULT_ENABLE_HEALTH_ALERTS,
    DEFAULT_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
    DEFAULT_HEALTH_OFFLINE_MIN,
    DEFAULT_HEALTH_OVERNIGHT_MISS_PCT,
    DEFAULT_HEALTH_PV_DROP_PCT,
    DEFAULT_FLEX_NOTIFY_LEAD_MIN,
    DEFAULT_HEATPUMP_MODEL,
    DEFAULT_OFFPEAK_WINDOWS,
    DEFAULT_SMART_SLOT_CAP_HOURS,
    DEFAULT_SMART_SLOT_PASSIVE_WALLBOX,
    DEFAULT_SMART_SLOT_VERIFY_EV_DRAW,
    DEFAULT_SMART_SLOT_WHOLE_HOUSE,
    DEFAULT_TARIFF_REGION,
    DOMAIN,
    EV_BACKEND_ADVISORY,
    EV_BACKEND_ANKER_SOLIX_V1,
    EV_BACKEND_HYPERVOLT,
    EV_BACKEND_EASEE,
    EV_BACKEND_GO_E,
    EV_BACKEND_TESLA_WALL_CONNECTOR,
    EV_BACKEND_WALLBOX,
    EV_BACKEND_ZAPTEC,
    EV_BACKEND_MYENERGI_ZAPPI,
    EV_BACKEND_OCPP,
    EV_BACKEND_OHME,
    EV_BACKEND_VICTRON_GX,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_SUPPLIER_SMART,
    EV_WIRING_AC_IN,
    EV_WIRING_AC_OUT,
    EV_WIRING_GRID_DIRECT,
    EV_WIRING_SEPARATE_SUPPLY,
    HEATPUMP_BACKEND_GENERIC,
    HEATPUMP_BACKEND_MONITOR,
    HEATPUMP_BACKEND_PANASONIC_HEISHAMON,
    HEATPUMP_BACKEND_SAMSUNG_EHS,
    HEATPUMP_BACKEND_SG_READY,
    HEATPUMP_BACKEND_VAILLANT_EBUSD,
    GOODWE_CTRL_AUTO,
    GOODWE_CTRL_ECO,
    GOODWE_CTRL_EMS,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_GOODWE,
    INVERTER_BACKEND_FOXESS,
    INVERTER_BACKEND_GIVENERGY,
    INVERTER_BACKEND_LUXPOWER,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_SIGENERGY,
    INVERTER_BACKEND_SOLAREDGE,
    INVERTER_BACKEND_ANKER_SOLIX,
    WHOLE_HOME_HYBRID_BACKENDS,
    INVERTER_BACKEND_TESLA_POWERWALL,
    INVERTER_BACKEND_HUAWEI_SOLAR,
    INVERTER_BACKEND_FRONIUS,
    INVERTER_BACKEND_ENPHASE_ENVOY,
    PLUGIN_BATTERY_BACKENDS,
    INVERTER_BACKEND_ZENDURE_SOLARFLOW,
    INVERTER_BACKEND_SESSY,
    INVERTER_BACKEND_MARSTEK_VENUS,
    INVERTER_BACKEND_HOYMILES_MS_A2,
    INVERTER_BACKEND_ECOFLOW,
    CONF_SEC_POWER_SETPOINT_ENTITY,
    CONF_SEC_CONTROL_ENABLE_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    INVERTER_BACKEND_DEYE,
    INVERTER_BACKEND_GROWATT,
    INVERTER_BACKEND_SOFAR,
    INVERTER_BACKEND_SOLAX_MODBUS,
    INVERTER_BACKEND_SOLIS,
    INVERTER_BACKEND_SUNSYNK,
    INVERTER_BACKEND_VICTRON_GX,
    SOLAX_FAMILY_BACKENDS,
    SUNSYNK_DEYE_BACKENDS,
    PHASE_SINGLE,
    PHASE_THREE,
    SOLAX_CTRL_AUTO,
    SOLAX_CTRL_MODE1,
    SOLAX_CTRL_SOFAR_PASSIVE,
    SOLAX_CTRL_WORK_MODE,
    SOLCAST_POLL_2H_DAYLIGHT,
    SOLCAST_POLL_30M,
    SOLCAST_POLL_4H_DAYLIGHT,
    SOLCAST_POLL_DISABLED,
    SOLCAST_POLL_HOURLY_30,
    SOLCAST_POLL_HOURLY_DAYLIGHT,
    VEHICLE_ADAPTER_GENERIC,
    WEEKDAY_KEYS,
)
from .engines.ev_profiles import EV_PROFILE_CUSTOM, get_ev_profile, get_ev_profile_select_options, guess_ev_profile_id_from_name
from .engines.heatpump_profiles import HEATPUMP_MODEL_OPTIONS, get_heatpump_manufacturers, get_manufacturer_for_model, get_models_for_manufacturer
from .engines.helpers import (
    format_offpeak_window,
    format_offpeak_windows_summary,
    normalize_hhmm,
    normalize_offpeak_windows,
)
from .engines.inverter_adapter import (
    discover_charger_entities,
    discover_ev_vehicles,
    discover_inverter_entities,
    discover_supplier_energy_entities,
    discover_vehicle_entities_for_adapter,
    has_edf_energy_integration,
    has_eon_next_integration,
    has_octopus_energy_integration,
    has_supplier_energy_integration,
)

_DAY_OPTIONS = [
    {"value": "mon", "label": "Monday"},
    {"value": "tue", "label": "Tuesday"},
    {"value": "wed", "label": "Wednesday"},
    {"value": "thu", "label": "Thursday"},
    {"value": "fri", "label": "Friday"},
    {"value": "sat", "label": "Saturday"},
    {"value": "sun", "label": "Sunday"},
]

_SMART_LOAD_ROLE_OPTIONS = [
    {"value": SMART_LOAD_ROLE_BOTH, "label": "Auto-Off & Surplus Dump (PhaseAssist)"},
    {"value": SMART_LOAD_ROLE_SHED, "label": "Auto-Off Only (PhaseAssist Overload Protection)"},
    {"value": SMART_LOAD_ROLE_DUMP, "label": "Dump Only (Plunge / Free / Clipped / Cheap Solar)"},
]

_SMART_LOAD_PHASE_OPTIONS = [
    {"value": SMART_LOAD_PHASE_ALL, "label": "All / 3-Phase (or Single-Phase Supply)"},
    {"value": "L1", "label": "Phase L1"},
    {"value": "L2", "label": "Phase L2"},
    {"value": "L3", "label": "Phase L3"},
]

_SMART_LOAD_PRIORITY_OPTIONS = [
    {"value": "1", "label": "Priority 1 (Shed First / Dump First)"},
    {"value": "2", "label": "Priority 2"},
    {"value": "3", "label": "Priority 3 (Shed Last / Dump Last)"},
]

_SMART_LOAD_OPTIONAL_KEYS: tuple[str, ...] = (
    CONF_SMART_LOAD1_NAME, CONF_SMART_LOAD1_SWITCH, CONF_SMART_LOAD1_POWER_ENTITY,
    CONF_SMART_LOAD1_STAGE2_SWITCH, CONF_SMART_LOAD1_STAGE3_SWITCH,
    CONF_SMART_LOAD2_NAME, CONF_SMART_LOAD2_SWITCH, CONF_SMART_LOAD2_POWER_ENTITY,
    CONF_SMART_LOAD3_NAME, CONF_SMART_LOAD3_SWITCH, CONF_SMART_LOAD3_POWER_ENTITY,
)

_INVERTER_PHASE_COUNT_OPTIONS = [
    {"value": "auto", "label": "Auto (Match Supply Topology)"},
    {"value": "1", "label": "Single-Phase Inverter (1P)"},
    {"value": "3", "label": "Three-Phase Inverter (3P)"},
]

_PHASE_OPTIONS = [
    {"value": PHASE_SINGLE, "label": "Single-Phase Supply"},
    {"value": PHASE_THREE, "label": "Three-Phase Supply (L1 / L2 / L3)"},
]

_GOODWE_CONTROL_METHOD_OPTIONS = [
    {
        "value": GOODWE_CTRL_AUTO,
        "label": "Auto-Detect Best Method (EMS Mode Preferred)",
    },
    {
        "value": GOODWE_CTRL_EMS,
        "label": "GoodWe EMS Mode (Experimental Integration — Direct Watts)",
    },
    {
        "value": GOODWE_CTRL_ECO,
        "label": "Standard Operation Mode + Eco Power / SoC (Built-In Integration)",
    },
]

_SUNSYNK_DEYE_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_SUNSYNK_PROG1_TIME_ENTITY,
    CONF_SUNSYNK_PROG2_TIME_ENTITY,
)

_SOLIS_GROWATT_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_WORK_MODE_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
)

_SOFAR_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
    CONF_WORK_MODE_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
)

_FOXESS_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_WORK_MODE_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
)

_GIVENERGY_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_WORK_MODE_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GIV_ECO_SWITCH_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_GIV_CHARGE_START1,
    CONF_GIV_CHARGE_END1,
    CONF_GIV_DISCHARGE_START1,
    CONF_GIV_DISCHARGE_END1,
)

_LUXPOWER_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_LUX_BATTERY_CHARGE_POWER,
    CONF_LUX_BATTERY_DISCHARGE_POWER,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_START1,
    CONF_LUX_AC_CHARGE_END1,
    CONF_LUX_DISCHARGE_START1,
    CONF_LUX_DISCHARGE_END1,
)

_SOLAREDGE_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    CONF_SE_COMMAND_TIMEOUT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
)

_SIGEN_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
)

_ANKER_SOLIX_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_WORK_MODE_ENTITY,
    CONF_ANKER_POWER_DIRECTION_ENTITY,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
)

_WHOLE_HOME_HYBRID_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_WORK_MODE_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
)

_PLUGIN_BATTERY_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_WORK_MODE_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
)

_GOODWE_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_WORK_MODE_ENTITY,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_ECO_SOC_ENTITY,
    CONF_MIN_SOC_ENTITY,
)

_SOLAX_CONTROL_METHOD_OPTIONS = [
    {
        "value": SOLAX_CTRL_AUTO,
        "label": "Auto-Detect Best Method (RAM Preferred)",
    },
    {
        "value": SOLAX_CTRL_MODE1,
        "label": "SolaX Mode 1 Remote Control (RAM — Gen4+)",
    },
    {
        "value": SOLAX_CTRL_SOFAR_PASSIVE,
        "label": "Sofar HYD Passive Mode",
    },
    {
        "value": SOLAX_CTRL_WORK_MODE,
        "label": "Standard Work Mode + Min SoC (Solis / Growatt / Gen2–3)",
    },
]

_EV_WIRING_OPTIONS = [
    {
        "value": EV_WIRING_AC_OUT,
        "label": "AC-Out / Inverter Output (Essential Backup Loads)",
    },
    {
        "value": EV_WIRING_AC_IN,
        "label": "AC-In / Grid Side (Between Grid Meter & Inverter)",
    },
    {
        "value": EV_WIRING_GRID_DIRECT,
        "label": "Grid Direct (Shared Supply / Fuse, Upstream of Inverter CT)",
    },
    {
        "value": EV_WIRING_SEPARATE_SUPPLY,
        "label": "Separate Supply (Independent Meter & Fuse — No Shared Fuse/Solar)",
    },
]

_EV_PHASE_LINE_OPTIONS = [
    {"value": "L1", "label": "Phase L1"},
    {"value": "L2", "label": "Phase L2"},
    {"value": "L3", "label": "Phase L3"},
]

_EV_PHASE_OPTIONS = [
    {"value": PHASE_THREE, "label": "Three-Phase EV Charger (4.1–22 kW)"},
    {"value": PHASE_SINGLE, "label": "Single-Phase EV Charger (1.4–7.4 kW)"},
]

_EV_CONTROL_OPTIONS = [
    {
        "value": EV_CONTROL_SUPPLIER_SMART,
        "label": "Supplier Smart-Managed (Octopus IOG / E.ON Next Drive Smart / Similar)",
    },
    {
        "value": EV_CONTROL_GRIDIQ,
        "label": "GridIQ Smart-Managed (Hold peak; charge profitable solar & off-peak)",
    },
]

_REQUIRED_BASE_CORE_KEYS: tuple[str, ...] = (
    CONF_BATTERY_SOC,
    CONF_BATTERY_POWER,
    CONF_PV_POWER,
    CONF_PV_DAILY,
)

_REQUIRED_THREE_PHASE_KEYS: tuple[str, ...] = (
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
)

_REQUIRED_GX_CONTROL_KEYS: tuple[str, ...] = (
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
)

_SOLAX_OPTIONAL_CONTROL_KEYS: tuple[str, ...] = (
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SOLAX_RC_DURATION_ENTITY,
    CONF_SOLAX_RC_TRIGGER_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
    CONF_WORK_MODE_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_SOLAX_BATTERY_HEATING_ENTITY,
    CONF_SOLAX_HEATING_START1_ENTITY,
    CONF_SOLAX_HEATING_END1_ENTITY,
)

_CUSTOM_ONLY_TARIFF_KEYS: tuple[str, ...] = (CONF_OFFPEAK_SCHEDULE,)

_TRANSIENT_KEYS: tuple[str, ...] = (
    "rediscover_inverter",
    "rediscover_supplier",
    "rediscover_heatpump",
    CONF_VAILLANT_EBUSD_AUTODETECT,
    "rediscover_ev",
)

_MONITOR_READONLY_TELEMETRY_KEYS: tuple[str, ...] = (
    CONF_HP_RETURN_TEMP,
    CONF_HP_FLOW_RATE,
    CONF_HP_COMPRESSOR_UTIL,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_COP_HC,
    CONF_HP_COP_HWC,
    CONF_HP_DIAG_ENERGY_INTEGRAL,
    CONF_HP_DIAG_WATER_PRESSURE,
    CONF_HP_DIAG_COMPRESSOR_HOURS,
    CONF_HP_DIAG_COMPRESSOR_STARTS,
    CONF_HP_OPERATING_STATE,
)


def _entity_sel(
    domain: str | list[str],
    device_class: str | None = None,
    multiple: bool = False,
) -> selector.EntitySelector:
    cfg = selector.EntitySelectorConfig(domain=domain, multiple=multiple)
    if device_class:
        cfg = selector.EntitySelectorConfig(
            domain=domain, device_class=device_class, multiple=multiple
        )
    return selector.EntitySelector(cfg)


def _opt_suggested(defaults: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Return suggested_value dict for optional fields so empty fields can be cleared cleanly."""
    val = defaults.get(key)
    if val in (None, ""):
        return None
    return {"suggested_value": val}


def _get_notify_target_options(hass: HomeAssistant | None) -> list[dict[str, str]]:
    """Build dropdown options for Companion App phones, HA notify entities & Persistent Panel."""
    from .engines.flexibility import discover_notify_target_options
    return discover_notify_target_options(hass)


def _discover_standing_charge_entity(
    hass: HomeAssistant, *, preferred_supplier: str | None = None
) -> str | None:
    """Find Octopus Energy, EDF Energy UK, or E.ON Next Home electricity standing charge sensor."""
    if preferred_supplier == "EDF Energy":
        prefixes: tuple[str, ...] = ("edfenergy_uk_electricity_", "edf_energy_electricity_")
    elif preferred_supplier == "E.ON Next":
        prefixes = ("eon_next_electricity", "e_on_next_electricity")
    elif preferred_supplier == "Octopus Energy":
        prefixes = ("octopus_energy_electricity_",)
    else:
        prefixes = (
            "octopus_energy_electricity_",
            "edfenergy_uk_electricity_",
            "edf_energy_electricity_",
            "eon_next_electricity",
            "e_on_next_electricity",
        )
    for eid in sorted(hass.states.async_entity_ids("sensor")):
        low = eid.lower()
        if (
            any(p in low for p in prefixes)
            and "standing_charge" in low
            and "export" not in low
            and "gas" not in low
        ):
            return eid
    return None


def _resolve_slot_vehicle_adapter_id(
    defaults: dict[str, Any], slot: int, hass: HomeAssistant | None = None
) -> str:
    """Resolve current or inferred vehicle adapter ID for slot 1 or 2."""
    if slot == 1:
        probe = {
            CONF_VEHICLE_ADAPTER: defaults.get(CONF_EV1_ADAPTER),
            CONF_VEHICLE_NAME: defaults.get(CONF_EV1_NAME),
            CONF_VEHICLE_PLUGGED_ENTITY: defaults.get(CONF_EV1_PLUGGED_ENTITY),
            CONF_VEHICLE_SOC_ENTITY: defaults.get(CONF_EV1_SOC_ENTITY),
        }
    else:
        probe = {
            CONF_VEHICLE_ADAPTER: defaults.get(CONF_EV2_ADAPTER),
            CONF_VEHICLE_NAME: defaults.get(CONF_EV2_NAME),
            CONF_VEHICLE_PLUGGED_ENTITY: defaults.get(CONF_EV2_PLUGGED_ENTITY),
            CONF_VEHICLE_SOC_ENTITY: defaults.get(CONF_EV2_SOC_ENTITY),
        }
    return resolve_vehicle_adapter(probe, hass).adapter_id


def _validate_inverter_required_fields(
    config: dict[str, Any],
    backend_id: str,
    phase_mode: str,
    *,
    require_ac_rating: bool = False,
) -> dict[str, str]:
    """Validate mandatory telemetry fields (and Inverter Continuous AC Rating) for the Inverter form."""
    errors: dict[str, str] = {}
    for req_key in _REQUIRED_BASE_CORE_KEYS:
        if req_key == CONF_BATTERY_POWER and backend_id == INVERTER_BACKEND_LUXPOWER:
            if config.get(CONF_LUX_BATTERY_CHARGE_POWER) or config.get(CONF_LUX_BATTERY_DISCHARGE_POWER):
                continue
        if req_key == CONF_BATTERY_POWER and backend_id in (INVERTER_BACKEND_ANKER_SOLIX, INVERTER_BACKEND_ZENDURE_SOLARFLOW, INVERTER_BACKEND_ECOFLOW):
            if config.get(CONF_BATTERY_CHARGE_POWER) or config.get(CONF_BATTERY_DISCHARGE_POWER):
                continue
        if not config.get(req_key):
            errors[req_key] = "required_entity"

    is_offgrid_cfg = str(config.get(CONF_MARKET_REGION) or "").strip().lower() == MARKET_REGION_OFFGRID
    if phase_mode == PHASE_THREE:
        for req_key in _REQUIRED_THREE_PHASE_KEYS:
            if is_offgrid_cfg and req_key in (CONF_GRID_POWER_L1, CONF_GRID_POWER_L2, CONF_GRID_POWER_L3):
                continue
            if not config.get(req_key):
                errors[req_key] = "required_entity"
    elif not is_offgrid_cfg:
        has_signed_grid = bool(config.get(CONF_GRID_POWER))
        has_split_grid = bool(
            config.get(CONF_GRID_IMPORT_POWER) or config.get(CONF_GRID_EXPORT_POWER)
        )
        if backend_id in (INVERTER_BACKEND_GENERIC, INVERTER_BACKEND_LUXPOWER, INVERTER_BACKEND_GIVENERGY, INVERTER_BACKEND_FOXESS, INVERTER_BACKEND_ANKER_SOLIX, *PLUGIN_BATTERY_BACKENDS):
            if not has_signed_grid and not has_split_grid:
                errors[CONF_GRID_POWER] = "required_entity"
        elif backend_id in (*SOLAX_FAMILY_BACKENDS, *SUNSYNK_DEYE_BACKENDS, *WHOLE_HOME_HYBRID_BACKENDS, INVERTER_BACKEND_GOODWE, INVERTER_BACKEND_SIGENERGY, INVERTER_BACKEND_SOLAREDGE):
            if not has_signed_grid:
                errors[CONF_GRID_POWER] = "required_entity"
        elif backend_id != INVERTER_BACKEND_VICTRON_GX:
            if not has_signed_grid:
                errors[CONF_GRID_POWER] = "required_entity"

    if require_ac_rating:
        raw_ac = config.get(CONF_INVERTER_OFFGRID_LIMIT_KW)
        try:
            ac_val = float(raw_ac) if raw_ac not in (None, "") else 0.0
        except (TypeError, ValueError):
            ac_val = 0.0
        if ac_val <= 0.0:
            errors[CONF_INVERTER_OFFGRID_LIMIT_KW] = "required_inverter_ac_rating"

    return errors


def _system_setup_schema(
    defaults: dict[str, Any], default_backend: str, default_ev: bool
) -> vol.Schema:
    """Initial setup Step 1: inverter system choice, supply topology, and optional modules."""
    selected_backend = str(defaults.get(CONF_INVERTER_BACKEND, default_backend))
    inv_adapter = get_inverter_adapter(selected_backend)

    schema: dict[Any, Any] = {
        vol.Required(
            CONF_ENABLE_INVERTER_BATTERY,
            default=bool(defaults.get(CONF_ENABLE_INVERTER_BATTERY, True)),
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_ENABLE_SOLAR_PV,
            default=bool(defaults.get(CONF_ENABLE_SOLAR_PV, True)),
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_ENABLE_HEAT_PUMP, default=defaults.get(CONF_ENABLE_HEAT_PUMP, False)
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_ENABLE_EV, default=defaults.get(CONF_ENABLE_EV, default_ev)
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_INVERTER_BACKEND,
            default=selected_backend,
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=get_inverter_select_options(),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_PHASE_MODE, default=defaults.get(CONF_PHASE_MODE, PHASE_SINGLE)
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_PHASE_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }

    if inv_adapter.capabilities.supports_island_mode:
        schema[
            vol.Required(
                CONF_ENABLE_OFF_GRID_IDLE,
                default=defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False),
            )
        ] = selector.BooleanSelector()

    schema[vol.Optional("override_discovered_entities", default=False)] = (
        selector.BooleanSelector()
    )
    return vol.Schema(schema)


def _unified_inverter_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    """Unified Inverter, Battery, Solar, Grid & Control schema scoped to selected inverter."""
    adapter = resolve_inverter_adapter(defaults)
    backend = str(defaults.get(CONF_INVERTER_BACKEND) or adapter.adapter_id)
    adapter = get_inverter_adapter(backend)
    caps = adapter.capabilities
    is_three = defaults.get(CONF_PHASE_MODE) == PHASE_THREE
    is_generic = backend == INVERTER_BACKEND_GENERIC
    is_solax = backend in SOLAX_FAMILY_BACKENDS
    is_goodwe = backend == INVERTER_BACKEND_GOODWE
    is_sigen = backend == INVERTER_BACKEND_SIGENERGY
    is_solaredge = backend == INVERTER_BACKEND_SOLAREDGE
    is_luxpower = backend == INVERTER_BACKEND_LUXPOWER
    is_anker_solix = backend == INVERTER_BACKEND_ANKER_SOLIX
    is_givenergy = backend == INVERTER_BACKEND_GIVENERGY
    is_foxess = backend == INVERTER_BACKEND_FOXESS
    is_sunsynk_deye = backend in SUNSYNK_DEYE_BACKENDS
    show_polarity = is_generic or is_solax or is_goodwe or is_sigen or is_solaredge or is_luxpower or is_givenergy or is_foxess or is_sunsynk_deye or (backend in PLUGIN_BATTERY_BACKENDS) or (backend in WHOLE_HOME_HYBRID_BACKENDS)
    schema: dict[Any, Any] = {}

    def _req_or_opt(conf_key: str) -> Any:
        if is_options:
            return vol.Optional(conf_key, description=_opt_suggested(defaults, conf_key))
        return vol.Required(conf_key, default=defaults.get(conf_key, vol.UNDEFINED))

    def _opt(conf_key: str) -> Any:
        return vol.Optional(conf_key, description=_opt_suggested(defaults, conf_key))

    if is_options:
        schema[
            vol.Required(
                CONF_INVERTER_BACKEND,
                default=backend,
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=get_inverter_select_options(),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        schema[vol.Optional("rediscover_inverter", default=False)] = (
            selector.BooleanSelector()
        )

    schema.update(
        {
            _req_or_opt(CONF_BATTERY_SOC): _entity_sel("sensor", "battery"),
            (_opt(CONF_BATTERY_POWER) if (is_luxpower or is_anker_solix) else _req_or_opt(CONF_BATTERY_POWER)): _entity_sel("sensor", "power"),
        }
    )
    if is_luxpower:
        schema.update(
            {
                _opt(CONF_LUX_BATTERY_CHARGE_POWER): _entity_sel("sensor", "power"),
                _opt(CONF_LUX_BATTERY_DISCHARGE_POWER): _entity_sel("sensor", "power"),
            }
        )
    elif is_anker_solix:
        schema.update(
            {
                _opt(CONF_BATTERY_CHARGE_POWER): _entity_sel("sensor", "power"),
                _opt(CONF_BATTERY_DISCHARGE_POWER): _entity_sel("sensor", "power"),
            }
        )
    if show_polarity:
        schema[
            vol.Optional(
                CONF_INVERT_BATTERY_POWER,
                default=bool(defaults.get(CONF_INVERT_BATTERY_POWER, False)),
            )
        ] = selector.BooleanSelector()

    schema.update(
        {
            _opt(CONF_BATTERY_TEMP): _entity_sel("sensor", "temperature"),
            _opt(CONF_BATTERY_VOLTAGE_ENTITY): _entity_sel("sensor", "voltage"),
            _opt(CONF_BMS_CHARGE_LIMIT_ENTITY): _entity_sel("sensor", ["current", "power"]),
            _opt(CONF_BMS_DISCHARGE_LIMIT_ENTITY): _entity_sel("sensor", ["current", "power"]),
            _req_or_opt(CONF_PV_POWER): _entity_sel("sensor", "power"),
            _req_or_opt(CONF_PV_DAILY): _entity_sel("sensor", "energy"),
            vol.Optional(
                CONF_PV_COUPLING,
                default=str(defaults.get(CONF_PV_COUPLING, DEFAULT_PV_COUPLING)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {
                            "value": PV_COUPLING_AC,
                            "label": "AC-Coupled / Standard (Default — no AC export clipping)",
                        },
                        {
                            "value": PV_COUPLING_DC,
                            "label": "DC-Coupled Hybrid (Export-Capped — protect against midday solar clipping)",
                        },
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )

    if is_three:
        schema.update(
            {
                _req_or_opt(CONF_GRID_POWER_L1): _entity_sel("sensor", "power"),
                _req_or_opt(CONF_GRID_POWER_L2): _entity_sel("sensor", "power"),
                _req_or_opt(CONF_GRID_POWER_L3): _entity_sel("sensor", "power"),
            }
        )
        if show_polarity:
            schema[
                vol.Optional(
                    CONF_INVERT_GRID_POWER,
                    default=bool(defaults.get(CONF_INVERT_GRID_POWER, False)),
                )
            ] = selector.BooleanSelector()
        schema.update(
            {
                _req_or_opt(CONF_PHASE_L1): _entity_sel("sensor", "power"),
                _req_or_opt(CONF_PHASE_L2): _entity_sel("sensor", "power"),
                _req_or_opt(CONF_PHASE_L3): _entity_sel("sensor", "power"),
            }
        )
    else:
        if is_generic or is_luxpower or is_givenergy or is_foxess:
            schema.update(
                {
                    _opt(CONF_GRID_POWER): _entity_sel("sensor", "power"),
                    _opt(CONF_GRID_IMPORT_POWER): _entity_sel("sensor", "power"),
                    _opt(CONF_GRID_EXPORT_POWER): _entity_sel("sensor", "power"),
                    vol.Optional(
                        CONF_INVERT_GRID_POWER,
                        default=bool(defaults.get(CONF_INVERT_GRID_POWER, False)),
                    ): selector.BooleanSelector(),
                    _opt(CONF_HOME_POWER): _entity_sel("sensor", "power"),
                }
            )
        elif is_solax or is_sigen or is_solaredge or is_sunsynk_deye:
            schema.update(
                {
                    _req_or_opt(CONF_GRID_POWER): _entity_sel("sensor", "power"),
                    vol.Optional(
                        CONF_INVERT_GRID_POWER,
                        default=bool(defaults.get(CONF_INVERT_GRID_POWER, False)),
                    ): selector.BooleanSelector(),
                    _opt(CONF_HOME_POWER): _entity_sel("sensor", "power"),
                }
            )
        else:
            is_og_form = str(defaults.get(CONF_MARKET_REGION) or "").strip().lower() == MARKET_REGION_OFFGRID
            schema.update(
                {
                    (_opt(CONF_GRID_POWER) if (is_og_form or backend == INVERTER_BACKEND_VICTRON_GX) else _req_or_opt(CONF_GRID_POWER)): _entity_sel("sensor", "power"),
                    _opt(CONF_HOME_POWER): _entity_sel("sensor", "power"),
                }
            )

    schema[_opt(CONF_GRID_OUTAGE_SENSOR)] = _entity_sel(["binary_sensor", "sensor"])

    if is_options:
        schema[
            vol.Required(
                CONF_PHASE_MODE, default=defaults.get(CONF_PHASE_MODE, PHASE_SINGLE)
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_PHASE_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        if caps.supports_island_mode:
            schema[
                vol.Required(
                    CONF_ENABLE_OFF_GRID_IDLE,
                    default=defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False),
                )
            ] = selector.BooleanSelector()
        schema[
            vol.Optional(
                CONF_HARDWARE_FAILSAFE_MINUTES,
                default=str(int(defaults.get(CONF_HARDWARE_FAILSAFE_MINUTES, DEFAULT_HARDWARE_FAILSAFE_MINUTES) or 0)),
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    {"value": "0", "label": "Off (Standard Full-Day Slot Window)"},
                    {"value": "45", "label": "45 Minutes (Auto-Expire to Self-Use)"},
                    {"value": "60", "label": "60 Minutes (Recommended Auto-Expire Failsafe)"},
                    {"value": "90", "label": "90 Minutes (Extended Auto-Expire Failsafe)"},
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )

    if backend == INVERTER_BACKEND_VICTRON_GX:
        schema.update(
            {
                _opt(CONF_GX_GRID_SETPOINT_ENTITY): _entity_sel("number"),
                _opt(CONF_GX_MIN_SOC_ENTITY): _entity_sel("number"),
                _opt(CONF_GX_VEBUS_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_GRID_SWITCH_POSITION): _entity_sel(["sensor", "select"]),
            }
        )
    elif backend == INVERTER_BACKEND_SOLAX_MODBUS:
        schema.update(
            {
                vol.Required(
                    CONF_SOLAX_CONTROL_METHOD,
                    default=defaults.get(CONF_SOLAX_CONTROL_METHOD, SOLAX_CTRL_AUTO),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_SOLAX_CONTROL_METHOD_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                _opt(CONF_SOLAX_RC_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_SOLAX_RC_POWER_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_RC_DURATION_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_RC_TRIGGER_ENTITY): _entity_sel("button"),
                _opt(CONF_SOLAX_PASSIVE_GRID_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_UPDATE_ENTITY): _entity_sel("button"),
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_SOLAX_BATTERY_HEATING_ENTITY): _entity_sel(["select", "switch"]),
                _opt(CONF_SOLAX_HEATING_START1_ENTITY): _entity_sel(["time", "select"]),
                _opt(CONF_SOLAX_HEATING_END1_ENTITY): _entity_sel(["time", "select"]),
            }
        )
    elif backend in (INVERTER_BACKEND_SOLIS, INVERTER_BACKEND_GROWATT):
        schema.update(
            {
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
            }
        )
    elif backend == INVERTER_BACKEND_SOFAR:
        schema.update(
            {
                _opt(CONF_SOLAX_PASSIVE_GRID_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY): _entity_sel("number"),
                _opt(CONF_SOLAX_PASSIVE_UPDATE_ENTITY): _entity_sel("button"),
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
            }
        )
    elif backend in SUNSYNK_DEYE_BACKENDS:
        schema.update(
            {
                _opt(CONF_SUNSYNK_USE_TIMER_ENTITY): _entity_sel(["switch", "select"]),
                _opt(CONF_SUNSYNK_PROG1_CHARGE_ENTITY): _entity_sel(["switch", "select"]),
                _opt(CONF_SUNSYNK_PROG1_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_SUNSYNK_SOLAR_SELL_ENTITY): _entity_sel(["switch", "select"]),
                _opt(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_SUNSYNK_PROG1_TIME_ENTITY): _entity_sel(["select", "time"]),
                _opt(CONF_SUNSYNK_PROG2_TIME_ENTITY): _entity_sel(["select", "time"]),
            }
        )
    elif backend == INVERTER_BACKEND_GOODWE:
        schema.update(
            {
                vol.Required(
                    CONF_GOODWE_CONTROL_METHOD,
                    default=defaults.get(CONF_GOODWE_CONTROL_METHOD, GOODWE_CTRL_AUTO),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_GOODWE_CONTROL_METHOD_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                _opt(CONF_GOODWE_EMS_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_GOODWE_EMS_POWER_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_GOODWE_ECO_POWER_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_GOODWE_ECO_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_GOODWE_RATED_POWER_KW,
                    default=float(defaults.get(CONF_GOODWE_RATED_POWER_KW) or DEFAULT_GOODWE_RATED_POWER_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1.0, max=50.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
    elif backend == INVERTER_BACKEND_ANKER_SOLIX:
        schema.update(
            {
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_ANKER_POWER_DIRECTION_ENTITY): _entity_sel("select"),
                _opt(CONF_ANKER_POWER_SETPOINT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
            }
        )
    elif backend in WHOLE_HOME_HYBRID_BACKENDS:
        hybrid_fields: dict[Any, Any] = {
            _opt(CONF_WORK_MODE_ENTITY): _entity_sel(["select", "input_select"]),
            _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
            _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
        }
        if backend in (INVERTER_BACKEND_HUAWEI_SOLAR, INVERTER_BACKEND_FRONIUS):
            hybrid_fields[_opt(CONF_CHARGE_POWER_LIMIT_ENTITY)] = _entity_sel(["number", "input_number"])
            hybrid_fields[_opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY)] = _entity_sel(["number", "input_number"])
        if backend == INVERTER_BACKEND_TESLA_POWERWALL:
            hybrid_fields[_opt(CONF_PLUGIN_CONTROL_ENABLE_ENTITY)] = _entity_sel(["select", "input_select"])
        schema.update(hybrid_fields)
    elif backend in PLUGIN_BATTERY_BACKENDS:
        schema.update(
            {
                _opt(CONF_PLUGIN_CONTROL_ENABLE_ENTITY): _entity_sel(["switch", "input_boolean", "select", "input_select"]),
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel(["select", "input_select"]),
                _opt(CONF_PLUGIN_POWER_SETPOINT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_FORCE_DISCHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
            }
        )
    elif backend == INVERTER_BACKEND_SIGENERGY:
        schema.update(
            {
                _opt(CONF_SIGEN_REMOTE_EMS_SWITCH): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_SIGEN_EMS_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY): _entity_sel(["number", "input_number"]),
            }
        )
    elif backend == INVERTER_BACKEND_SOLAREDGE:
        schema.update(
            {
                _opt(CONF_SE_CONTROL_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_SE_AC_CHARGE_POLICY_ENTITY): _entity_sel("select"),
                _opt(CONF_SE_COMMAND_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_SE_DEFAULT_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_SE_COMMAND_TIMEOUT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
            }
        )
    elif backend == INVERTER_BACKEND_FOXESS:
        schema.update(
            {
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_FOX_MAX_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_FOX_CHARGE_PERIOD_INVERTER_ID): selector.TextSelector(),
                vol.Optional(
                    CONF_FOX_RATED_POWER_KW,
                    default=float(defaults.get(CONF_FOX_RATED_POWER_KW) or DEFAULT_FOX_RATED_POWER_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1.0, max=50.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
    elif backend == INVERTER_BACKEND_GIVENERGY:
        schema.update(
            {
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_GIV_PAUSE_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_GIV_ECO_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_FORCE_DISCHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_GIV_CHARGE_TARGET_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_GIV_CHARGE_START1): _entity_sel(["select", "time"]),
                _opt(CONF_GIV_CHARGE_END1): _entity_sel(["select", "time"]),
                _opt(CONF_GIV_DISCHARGE_START1): _entity_sel(["select", "time"]),
                _opt(CONF_GIV_DISCHARGE_END1): _entity_sel(["select", "time"]),
                vol.Optional(
                    CONF_GIV_RATED_POWER_KW,
                    default=float(defaults.get(CONF_GIV_RATED_POWER_KW) or DEFAULT_GIV_RATED_POWER_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1.0, max=50.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
    elif backend == INVERTER_BACKEND_LUXPOWER:
        schema.update(
            {
                _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_FORCE_DISCHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_LUX_AC_CHARGE_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_LUX_AC_CHARGE_START1): _entity_sel("time"),
                _opt(CONF_LUX_AC_CHARGE_END1): _entity_sel("time"),
                _opt(CONF_LUX_DISCHARGE_START1): _entity_sel("time"),
                _opt(CONF_LUX_DISCHARGE_END1): _entity_sel("time"),
                vol.Optional(
                    CONF_LUX_RATED_POWER_KW,
                    default=float(defaults.get(CONF_LUX_RATED_POWER_KW) or DEFAULT_LUX_RATED_POWER_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1.0, max=50.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
    elif backend == INVERTER_BACKEND_MODBUS:
        schema.update(
            {
                vol.Required(
                    CONF_MODBUS_HUB, default=defaults.get(CONF_MODBUS_HUB, "victron")
                ): selector.TextSelector(),
                vol.Required(
                    CONF_GX_SLAVE_ID, default=defaults.get(CONF_GX_SLAVE_ID, 100)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_VEBUS_SLAVE_ID, default=defaults.get(CONF_VEBUS_SLAVE_ID, 227)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["sensor", "number", "input_number"]),
                _opt(CONF_GRID_SWITCH_POSITION): _entity_sel("sensor"),
            }
        )
    else:
        schema.update(
            {
                _opt(CONF_WORK_MODE_ENTITY): _entity_sel("select"),
                _opt(CONF_MIN_SOC_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_CHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_DISCHARGE_POWER_LIMIT_ENTITY): _entity_sel(["number", "input_number"]),
                _opt(CONF_FORCE_CHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_FORCE_DISCHARGE_SWITCH_ENTITY): _entity_sel(["switch", "input_boolean"]),
                _opt(CONF_MODE_OPT_SELF_USE): selector.TextSelector(),
                _opt(CONF_MODE_OPT_HOLD): selector.TextSelector(),
                _opt(CONF_MODE_OPT_FORCE_CHARGE): selector.TextSelector(),
                _opt(CONF_MODE_OPT_FORCE_DISCHARGE): selector.TextSelector(),
            }
        )

    if is_options:
        schema.update(
            {
                vol.Optional(
                    CONF_MAIN_FUSE_AMPS,
                    default=float(defaults.get(CONF_MAIN_FUSE_AMPS, DEFAULT_MAIN_FUSE_AMPS) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=200, step=5, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_PHASE_ASSIST_MARGIN_PCT,
                    default=float(defaults.get(CONF_PHASE_ASSIST_MARGIN_PCT, DEFAULT_PHASE_ASSIST_MARGIN_PCT) or DEFAULT_PHASE_ASSIST_MARGIN_PCT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=75, max=100, step=1, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_INVERTER_PASSTHROUGH_AMPS,
                    default=float(defaults.get(CONF_INVERTER_PASSTHROUGH_AMPS, DEFAULT_INVERTER_PASSTHROUGH_AMPS) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=200, step=5, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_INVERTER_PHASE_COUNT,
                    default=str(defaults.get(CONF_INVERTER_PHASE_COUNT) or DEFAULT_INVERTER_PHASE_COUNT),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_INVERTER_PHASE_COUNT_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        schema.update(
            {
                vol.Optional(
                    CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
                    default=bool(
                        defaults.get(
                            CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
                            DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
                        )
                    ),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
                    default=float(
                        defaults.get(
                            CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
                            DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
                        )
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-20.0,
                        max=5.0,
                        step=0.1,
                        unit_of_measurement="p/kWh",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                _opt(CONF_EXPORT_LIMIT_ENTITY): _entity_sel(["number", "input_number", "switch", "input_boolean", "select"]),
            }
        )
    raw_inv_ac = defaults.get(CONF_INVERTER_OFFGRID_LIMIT_KW)
    inv_ac_default: float | None = None
    if raw_inv_ac not in (None, ""):
        try:
            parsed_ac = float(raw_inv_ac)
            if parsed_ac > 0.0:
                inv_ac_default = parsed_ac
        except (TypeError, ValueError):
            inv_ac_default = None
    inv_ac_key = (
        vol.Optional(CONF_INVERTER_OFFGRID_LIMIT_KW, default=inv_ac_default)
        if inv_ac_default is not None
        else vol.Optional(CONF_INVERTER_OFFGRID_LIMIT_KW)
    )
    schema[inv_ac_key] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=1.0, max=30.0, step=0.5, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
        )
    )

    return vol.Schema(schema)


def _tariffs_schema(
    defaults: dict[str, Any],
    *,
    is_options: bool = False,
    hass: HomeAssistant | None = None,
) -> vol.Schema:
    """Multi-supplier tariff catalog (UK or Europe/International Spot), rate sensors & forecasts."""
    market_region = str(
        defaults.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION
    ).strip().lower()
    is_eu = market_region == MARKET_REGION_EU
    is_offgrid = market_region == MARKET_REGION_OFFGRID
    pairing_opts = get_pairing_select_options(market_region=market_region if is_eu else None)
    default_pid = DEFAULT_EU_TARIFF_PAIRING if is_eu else DEFAULT_ACTIVE_TARIFF_PAIRING
    active_pid = str(defaults.get(CONF_ACTIVE_TARIFF_PAIRING) or default_pid)
    valid_pids = {o["value"] for o in pairing_opts}
    if active_pid not in valid_pids:
        active_pid = default_pid
    active_pairing = get_pairing(active_pid)
    is_custom_tariff = (not is_offgrid) and active_pairing.is_custom
    is_octopus_tariff = (not is_eu) and (not is_offgrid) and active_pairing.supplier == "Octopus Energy"
    is_supplier_api_tariff = (not is_offgrid) and (is_eu or active_pairing.supplier in ("Octopus Energy", "EDF Energy", "E.ON Next"))
    default_compare = defaults.get(CONF_COMPARE_TARIFF_PAIRINGS)
    if default_compare is None:
        default_compare = [] if (is_eu or is_offgrid) else list(DEFAULT_COMPARE_TARIFF_PAIRINGS)

    schema: dict[Any, Any] = {
        vol.Required(
            CONF_MARKET_REGION,
            default=(
                MARKET_REGION_OFFGRID
                if is_offgrid
                else (MARKET_REGION_EU if is_eu else MARKET_REGION_UK)
            ),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    {"value": MARKET_REGION_UK, "label": "United Kingdom (GBP · Kraken / Octoplus / EDF / E.ON / Custom)"},
                    {"value": MARKET_REGION_EU, "label": "Europe / International (Nord Pool / EPEX Spot / ENTSO-e / Tibber)"},
                    {"value": MARKET_REGION_OFFGRID, "label": "Off-Grid (Solar + Generator · No Utility Grid / Zero Export)"},
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }
    if is_options and is_supplier_api_tariff:
        schema[vol.Optional("rediscover_supplier", default=False)] = (
            selector.BooleanSelector()
        )

    if is_offgrid:
        gen_ctrl = str(defaults.get(CONF_GEN_CONTROL_METHOD) or DEFAULT_GEN_CONTROL_METHOD).strip().lower()
        schema.update(
            {
                vol.Required(
                    CONF_OFFGRID_VISUAL_SCENE,
                    default=str(defaults.get(CONF_OFFGRID_VISUAL_SCENE) or DEFAULT_OFFGRID_VISUAL_SCENE),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": OFFGRID_SCENE_HOME, "label": "Off-Grid Home / Cabin (with Standby Generator)"},
                            {"value": OFFGRID_SCENE_BOAT, "label": "Narrowboat / Marine (Solar + Stern Generator)"},
                            {"value": OFFGRID_SCENE_CAMPERVAN, "label": "Campervan / Motorhome (Solar + Rear Generator)"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_GEN_CONTROL_METHOD,
                    default=gen_ctrl,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": GEN_CTRL_VICTRON_GX, "label": "Victron GX / MQTT Manual Start Switch (Auto-Detected)"},
                            {"value": GEN_CTRL_VICTRON_MODBUS, "label": "Victron Direct Modbus TCP (Register 3500 Manual Start)"},
                            {"value": GEN_CTRL_GENERIC_SWITCH, "label": "Generic Home Assistant Switch (Deye/Sunsynk GEN / Shelly / Relay)"},
                            {"value": GEN_CTRL_ADVISORY, "label": "Monitor Only (Plan & Advise — No Generator Writes)"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_GEN_START_SWITCH,
                    description=_opt_suggested(defaults, CONF_GEN_START_SWITCH),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_GEN_POWER_ENTITY,
                    description=_opt_suggested(defaults, CONF_GEN_POWER_ENTITY),
                ): _entity_sel("sensor"),
                vol.Required(
                    CONF_GEN_RATED_KW,
                    default=float(defaults.get(CONF_GEN_RATED_KW, DEFAULT_GEN_RATED_KW) or DEFAULT_GEN_RATED_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.5, max=100.0, step=0.5, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_FUEL_COST_PER_KWH,
                    default=float(defaults.get(CONF_GEN_FUEL_COST_PER_KWH, DEFAULT_GEN_FUEL_COST_PER_KWH) or DEFAULT_GEN_FUEL_COST_PER_KWH),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.05, max=5.0, step=0.05, unit_of_measurement="/kWh", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_GEN_FAV_WEEKDAY_START,
                    default=str(defaults.get(CONF_GEN_FAV_WEEKDAY_START) or DEFAULT_GEN_FAV_WEEKDAY_START),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_GEN_FAV_WEEKDAY_END,
                    default=str(defaults.get(CONF_GEN_FAV_WEEKDAY_END) or DEFAULT_GEN_FAV_WEEKDAY_END),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_GEN_FAV_WEEKEND_START,
                    default=str(defaults.get(CONF_GEN_FAV_WEEKEND_START) or DEFAULT_GEN_FAV_WEEKEND_START),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_GEN_FAV_WEEKEND_END,
                    default=str(defaults.get(CONF_GEN_FAV_WEEKEND_END) or DEFAULT_GEN_FAV_WEEKEND_END),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_GEN_BULK_CUTOFF_MODE,
                    default=str(defaults.get(CONF_GEN_BULK_CUTOFF_MODE) or DEFAULT_GEN_BULK_CUTOFF_MODE),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": GEN_BULK_MODE_AUTO, "label": "Auto (Charge Taper Curve + Tomorrow Solar Headroom)"},
                            {"value": GEN_BULK_MODE_MANUAL, "label": "Manual Bulk Cutoff SoC Ceiling"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_GEN_BULK_MAX_SOC,
                    default=float(defaults.get(CONF_GEN_BULK_MAX_SOC, DEFAULT_GEN_BULK_MAX_SOC) or DEFAULT_GEN_BULK_MAX_SOC),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=50.0, max=100.0, step=1.0, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_MIN_RUNTIME_MIN,
                    default=int(defaults.get(CONF_GEN_MIN_RUNTIME_MIN, DEFAULT_GEN_MIN_RUNTIME_MIN) or DEFAULT_GEN_MIN_RUNTIME_MIN),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=10, max=180, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_MIN_COOLDOWN_MIN,
                    default=int(defaults.get(CONF_GEN_MIN_COOLDOWN_MIN, DEFAULT_GEN_MIN_COOLDOWN_MIN) or DEFAULT_GEN_MIN_COOLDOWN_MIN),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=180, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_QUIET_EMERGENCY_SOC,
                    default=float(defaults.get(CONF_GEN_QUIET_EMERGENCY_SOC, DEFAULT_GEN_QUIET_EMERGENCY_SOC) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=30.0, step=1.0, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_FUEL_L_PER_HR,
                    default=float(defaults.get(CONF_GEN_FUEL_L_PER_HR, DEFAULT_GEN_FUEL_L_PER_HR) or DEFAULT_GEN_FUEL_L_PER_HR),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.1, max=30.0, step=0.1, unit_of_measurement="L/h", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_FUEL_PRICE_PER_L,
                    default=float(defaults.get(CONF_GEN_FUEL_PRICE_PER_L, DEFAULT_GEN_FUEL_PRICE_PER_L) or DEFAULT_GEN_FUEL_PRICE_PER_L),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=10.0, step=0.05, unit_of_measurement="/L", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_SERVICE_INTERVAL_HRS,
                    default=float(defaults.get(CONF_GEN_SERVICE_INTERVAL_HRS, DEFAULT_GEN_SERVICE_INTERVAL_HRS) if defaults.get(CONF_GEN_SERVICE_INTERVAL_HRS) is not None else DEFAULT_GEN_SERVICE_INTERVAL_HRS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=1000.0, step=10.0, unit_of_measurement="h", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_EXERCISE_INTERVAL_DAYS,
                    default=int(defaults.get(CONF_GEN_EXERCISE_INTERVAL_DAYS, DEFAULT_GEN_EXERCISE_INTERVAL_DAYS) or 0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=90, step=1, unit_of_measurement="days", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_EXERCISE_DURATION_MIN,
                    default=int(defaults.get(CONF_GEN_EXERCISE_DURATION_MIN, DEFAULT_GEN_EXERCISE_DURATION_MIN) or DEFAULT_GEN_EXERCISE_DURATION_MIN),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=10, max=120, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GEN_COHEAT_ENABLED,
                    default=bool(defaults.get(CONF_GEN_COHEAT_ENABLED, DEFAULT_GEN_COHEAT_ENABLED)),
                ): selector.BooleanSelector(),
            }
        )
    elif is_eu:
        if not bool(defaults.get(CONF_ENABLE_INVERTER_BATTERY, True)):
            schema[
                vol.Optional(
                    CONF_SKIP_TARIFF_SETUP,
                    default=bool(defaults.get(CONF_SKIP_TARIFF_SETUP, False)),
                )
            ] = selector.BooleanSelector()
        schema.update(
            {
                vol.Optional(
                    CONF_CURRENCY_CODE,
                    default=str(defaults.get(CONF_CURRENCY_CODE) or ""),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=get_currency_select_options(),
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_ACTIVE_TARIFF_PAIRING,
                    default=active_pid,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=pairing_opts,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_EU_SPOT_IS_ALL_IN,
                    default=bool(defaults.get(CONF_EU_SPOT_IS_ALL_IN, DEFAULT_EU_SPOT_IS_ALL_IN)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_EU_VAT_PCT,
                    default=float(defaults.get(CONF_EU_VAT_PCT, DEFAULT_EU_VAT_PCT) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=35.0, step=0.5, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_EU_IMPORT_SURCHARGE,
                    default=float(defaults.get(CONF_EU_IMPORT_SURCHARGE, DEFAULT_EU_IMPORT_SURCHARGE) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-1.0, max=5.0, step=0.005, unit_of_measurement="/kWh", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_EU_EXPORT_SURCHARGE,
                    default=float(defaults.get(CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-1.0, max=2.0, step=0.005, unit_of_measurement="/kWh", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_EU_EXPORT_VAT_APPLIES,
                    default=bool(defaults.get(CONF_EU_EXPORT_VAT_APPLIES, DEFAULT_EU_EXPORT_VAT_APPLIES)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_EU_DSO_HOURLY_FEES,
                    description=_opt_suggested(defaults, CONF_EU_DSO_HOURLY_FEES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_REFERENCE_FLAT_RATE,
                    description=_opt_suggested(defaults, CONF_REFERENCE_FLAT_RATE),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=10.0, step=0.01, unit_of_measurement="/kWh", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_ENABLE_CAPACITY_TARIFF,
                    default=bool(defaults.get(CONF_ENABLE_CAPACITY_TARIFF, DEFAULT_ENABLE_CAPACITY_TARIFF)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_CAPACITY_WINDOW_MIN,
                    default=str(int(defaults.get(CONF_CAPACITY_WINDOW_MIN, DEFAULT_CAPACITY_WINDOW_MIN) or DEFAULT_CAPACITY_WINDOW_MIN)),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": "15", "label": "15-Minute Peak (Belgium Flanders Capaciteitstarief)"},
                            {"value": "60", "label": "60-Minute Hourly Peak (Sweden Effektavgift / Norway Effektledd)"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_CAPACITY_TOP_N_PEAKS,
                    default=int(defaults.get(CONF_CAPACITY_TOP_N_PEAKS, DEFAULT_CAPACITY_TOP_N_PEAKS) or DEFAULT_CAPACITY_TOP_N_PEAKS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=5, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_CAPACITY_FLOOR_KW,
                    default=float(defaults.get(CONF_CAPACITY_FLOOR_KW, DEFAULT_CAPACITY_FLOOR_KW) or DEFAULT_CAPACITY_FLOOR_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.5, max=25.0, step=0.5, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_CAPACITY_TARGET_KW,
                    default=float(defaults.get(CONF_CAPACITY_TARGET_KW, DEFAULT_CAPACITY_TARGET_KW) or 0.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=50.0, step=0.5, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_CAPACITY_RATE_PER_KW_MONTH,
                    default=float(defaults.get(CONF_CAPACITY_RATE_PER_KW_MONTH, DEFAULT_CAPACITY_RATE_PER_KW_MONTH) or DEFAULT_CAPACITY_RATE_PER_KW_MONTH),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.0, max=200.0, step=0.1, unit_of_measurement="/kW·mo", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_CAPACITY_NIGHT_WEIGHT,
                    default=float(defaults.get(CONF_CAPACITY_NIGHT_WEIGHT, DEFAULT_CAPACITY_NIGHT_WEIGHT) or DEFAULT_CAPACITY_NIGHT_WEIGHT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.25, max=1.0, step=0.05, mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
    else:
        if not bool(defaults.get(CONF_ENABLE_INVERTER_BATTERY, True)):
            schema[
                vol.Optional(
                    CONF_SKIP_TARIFF_SETUP,
                    default=bool(defaults.get(CONF_SKIP_TARIFF_SETUP, False)),
                )
            ] = selector.BooleanSelector()
        schema.update(
            {
                vol.Optional(
                    CONF_TARIFF_POSTCODE,
                    description=_opt_suggested(defaults, CONF_TARIFF_POSTCODE),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_TARIFF_REGION,
                    default=str(defaults.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=get_dno_region_select_options(),
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_ACTIVE_TARIFF_PAIRING,
                    default=active_pid,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=pairing_opts,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_COMPARE_TARIFF_PAIRINGS,
                    default=list(default_compare),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=pairing_opts,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_ENABLE_AGILE_FORECAST,
                    default=bool(
                        defaults.get(
                            CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST
                        )
                    ),
                ): selector.BooleanSelector(),
            }
        )

    if bool(defaults.get(CONF_ENABLE_SOLAR_PV, True)):
        solar_backend = str(
            defaults.get(CONF_SOLAR_FORECAST_BACKEND) or DEFAULT_SOLAR_FORECAST_BACKEND
        ).strip().lower()
        schema[
            vol.Optional(
                CONF_SOLAR_FORECAST_BACKEND,
                default=solar_backend,
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=get_solar_select_options(),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )

        if solar_backend == SOLAR_BACKEND_SOLCAST:
            schema.update(
                {
                    vol.Optional(
                        CONF_SOLCAST_TODAY,
                        description=_opt_suggested(defaults, CONF_SOLCAST_TODAY),
                    ): _entity_sel("sensor"),
                    vol.Optional(
                        CONF_SOLCAST_TOMORROW,
                        description=_opt_suggested(defaults, CONF_SOLCAST_TOMORROW),
                    ): _entity_sel("sensor"),
                    vol.Optional(
                        CONF_SOLCAST_POLL_INTERVAL,
                        default=defaults.get(CONF_SOLCAST_POLL_INTERVAL, SOLCAST_POLL_DISABLED),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {
                                    "value": SOLCAST_POLL_DISABLED,
                                    "label": "Disabled (Use Solcast Auto-Update)",
                                },
                                {
                                    "value": SOLCAST_POLL_30M,
                                    "label": "Every 30 Minutes (:00 / :30 — 48 calls/day)",
                                },
                                {
                                    "value": SOLCAST_POLL_HOURLY_30,
                                    "label": "Hourly at :30 (24 calls/day)",
                                },
                                {
                                    "value": SOLCAST_POLL_HOURLY_DAYLIGHT,
                                    "label": "Hourly at :30 (Daylight Only)",
                                },
                                {
                                    "value": SOLCAST_POLL_2H_DAYLIGHT,
                                    "label": "Every 2 Hours at :30 (Daylight Only — Free Tier Friendly)",
                                },
                                {
                                    "value": SOLCAST_POLL_4H_DAYLIGHT,
                                    "label": "Every 4 Hours at :30 (Daylight Only)",
                                },
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            )
        elif solar_backend == SOLAR_BACKEND_FORECAST_SOLAR:
            fs_opts: list[dict[str, str]] = []
            if hass is not None and hasattr(hass, "config_entries") and hasattr(hass.config_entries, "async_entries"):
                try:
                    for ent in hass.config_entries.async_entries("forecast_solar"):
                        if getattr(ent, "disabled_by", None):
                            continue
                        fs_opts.append({"value": str(ent.entry_id), "label": str(getattr(ent, "title", None) or ent.entry_id)})
                except Exception:  # noqa: BLE001
                    pass
            if fs_opts:
                schema[
                    vol.Optional(
                        CONF_FORECAST_SOLAR_ENTRY_IDS,
                        default=list(defaults.get(CONF_FORECAST_SOLAR_ENTRY_IDS) or []),
                    )
                ] = selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=fs_opts,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            schema.update(
                {
                    vol.Optional(
                        CONF_SOLAR_FORECAST_ENTITIES,
                        default=list(defaults.get(CONF_SOLAR_FORECAST_ENTITIES) or []),
                    ): _entity_sel("sensor", multiple=True),
                    vol.Optional(
                        CONF_FORECAST_SOLAR_SHIFT_BACK_1H,
                        default=bool(defaults.get(CONF_FORECAST_SOLAR_SHIFT_BACK_1H, DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H)),
                    ): selector.BooleanSelector(),
                }
            )
        else:
            schema[
                vol.Optional(
                    CONF_SOLAR_FORECAST_ENTITIES,
                    default=list(defaults.get(CONF_SOLAR_FORECAST_ENTITIES) or []),
                )
            ] = _entity_sel("sensor", multiple=True)


    if is_offgrid:
        return vol.Schema(schema)

    schema.update(
        {
            # Optional Active-Account Rate Sensors (e.g. BottlecapDave for Loyal/Fixed rates)
            vol.Optional(
                CONF_IMPORT_RATE_SENSOR,
                description=_opt_suggested(defaults, CONF_IMPORT_RATE_SENSOR),
            ): _entity_sel(["sensor", "event"]),
            vol.Optional(
                CONF_EXPORT_RATE_SENSOR,
                description=_opt_suggested(defaults, CONF_EXPORT_RATE_SENSOR),
            ): _entity_sel(["sensor", "event"]),
            vol.Optional(
                CONF_STANDING_CHARGE_SENSOR,
                description=_opt_suggested(defaults, CONF_STANDING_CHARGE_SENSOR),
            ): _entity_sel("sensor"),
        }
    )

    # External Off-Peak Schedule binary sensor is only needed for Custom Tariff setups
    if is_custom_tariff:
        schema[
            vol.Optional(
                CONF_OFFPEAK_SCHEDULE,
                description=_opt_suggested(defaults, CONF_OFFPEAK_SCHEDULE),
            )
        ] = _entity_sel(["schedule", "binary_sensor"])

    # Account-specific smart slots (e.g. BottlecapDave IOG), Free Energy & optional overrides
    schema.update(
        {
            vol.Optional(
                CONF_SMART_SLOT_SENSOR,
                description=_opt_suggested(defaults, CONF_SMART_SLOT_SENSOR),
            ): _entity_sel("binary_sensor"),
            vol.Optional(
                CONF_SMART_SLOT_CAP_HOURS,
                default=float(
                    defaults.get(CONF_SMART_SLOT_CAP_HOURS, DEFAULT_SMART_SLOT_CAP_HOURS)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0,
                    max=24.0,
                    step=0.5,
                    unit_of_measurement="h",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_SMART_SLOT_WHOLE_HOUSE,
                default=bool(
                    defaults.get(
                        CONF_SMART_SLOT_WHOLE_HOUSE, DEFAULT_SMART_SLOT_WHOLE_HOUSE
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SMART_SLOT_VERIFY_EV_DRAW,
                default=bool(
                    defaults.get(
                        CONF_SMART_SLOT_VERIFY_EV_DRAW, DEFAULT_SMART_SLOT_VERIFY_EV_DRAW
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SMART_SLOT_PASSIVE_WALLBOX,
                default=bool(
                    defaults.get(
                        CONF_SMART_SLOT_PASSIVE_WALLBOX,
                        DEFAULT_SMART_SLOT_PASSIVE_WALLBOX,
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FREE_ENERGY_CALENDAR,
                description=_opt_suggested(defaults, CONF_FREE_ENERGY_CALENDAR),
            ): _entity_sel("calendar"),
            **(
                {
                    vol.Optional(
                        CONF_POWER_DOWN_CALENDAR,
                        description=_opt_suggested(defaults, CONF_POWER_DOWN_CALENDAR),
                    ): _entity_sel("calendar"),
                    vol.Optional(
                        CONF_OCTOPLUS_POINTS_ENTITY,
                        description=_opt_suggested(defaults, CONF_OCTOPLUS_POINTS_ENTITY),
                    ): _entity_sel("sensor"),
                }
                if is_octopus_tariff
                else {}
            ),
            vol.Optional(
                CONF_ENABLE_AXLE_VPP,
                default=bool(defaults.get(CONF_ENABLE_AXLE_VPP, False)),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_FLEX_NOTIFICATIONS,
                default=bool(
                    defaults.get(
                        CONF_ENABLE_FLEX_NOTIFICATIONS,
                        DEFAULT_ENABLE_FLEX_NOTIFICATIONS,
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ACTUAL_SPEND_TODAY,
                description=_opt_suggested(defaults, CONF_ACTUAL_SPEND_TODAY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_ACTUAL_REBATE_TODAY,
                description=_opt_suggested(defaults, CONF_ACTUAL_REBATE_TODAY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_NET_COST_TODAY,
                description=_opt_suggested(defaults, CONF_NET_COST_TODAY),
            ): _entity_sel("sensor"),
        }
    )
    if bool(
        defaults.get(
            CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
        )
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_FLEX_NOTIFY_TARGETS,
                    default=list(defaults.get(CONF_FLEX_NOTIFY_TARGETS) or []),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_get_notify_target_options(hass),
                        multiple=True,
                        custom_value=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_FLEX_NOTIFY_LEAD_MIN,
                    default=int(
                        defaults.get(
                            CONF_FLEX_NOTIFY_LEAD_MIN,
                            DEFAULT_FLEX_NOTIFY_LEAD_MIN,
                        )
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5,
                        max=120,
                        step=5,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )
    if bool(defaults.get(CONF_ENABLE_AXLE_VPP, False)):
        schema.update(
            {
                vol.Optional(
                    CONF_AXLE_API_TOKEN,
                    description=_opt_suggested(defaults, CONF_AXLE_API_TOKEN),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(
                    CONF_AXLE_DISPATCH_MODE,
                    default=str(
                        defaults.get(CONF_AXLE_DISPATCH_MODE) or AXLE_MODE_SELF_DISPATCH
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {
                                "value": AXLE_MODE_SELF_DISPATCH,
                                "label": "Self-Dispatch (GridIQ pre-charges & exports locally)",
                            },
                            {
                                "value": AXLE_MODE_EVENTS_ONLY,
                                "label": "Events Only (Axle controls inverter; GridIQ pre-charges & pauses)",
                            },
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_AXLE_EVENT_ENTITY,
                    description=_opt_suggested(defaults, CONF_AXLE_EVENT_ENTITY),
                ): _entity_sel(["sensor", "calendar"]),
            }
        )
    return vol.Schema(schema)


def _offpeak_manage_schema(windows: list[dict[str, Any]], save_label: str) -> vol.Schema:
    options = [
        {"value": "done", "label": save_label},
        {"value": "add", "label": "Add a new off-peak period"},
    ]
    if windows:
        options.append({"value": "remove", "label": "Remove an existing off-peak period"})
    return vol.Schema(
        {
            vol.Required("period_action", default="done"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        }
    )


def _offpeak_add_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required("start", default="23:30:00"): selector.TimeSelector(),
            vol.Required("end", default="05:30:00"): selector.TimeSelector(),
            vol.Required("days", default=list(WEEKDAY_KEYS)): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_DAY_OPTIONS,
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }
    )


def _offpeak_remove_schema(windows: list[dict[str, Any]]) -> vol.Schema:
    options = [
        {"value": str(idx), "label": format_offpeak_window(win)}
        for idx, win in enumerate(windows)
    ]
    return vol.Schema(
        {
            vol.Required("period_index", default="0"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        }
    )


def _secondary_battery_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Optional 1+1 Secondary Battery / Supplemental AC-Coupled Inverter schema."""
    enabled = bool(defaults.get(CONF_ENABLE_SECONDARY_BATTERY, False))
    sec_backend = str(defaults.get(CONF_SEC_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC)
    schema: dict[Any, Any] = {
        vol.Required(CONF_ENABLE_SECONDARY_BATTERY, default=enabled): selector.BooleanSelector(),
    }
    if enabled:
        schema.update(
            {
                vol.Optional(
                    CONF_SEC_BATTERY_NAME,
                    default=str(defaults.get(CONF_SEC_BATTERY_NAME) or DEFAULT_SEC_BATTERY_NAME),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_SEC_INVERTER_BACKEND,
                    default=sec_backend,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=get_inverter_select_options(),
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional("rediscover_secondary_battery", default=False): selector.BooleanSelector(),
                vol.Optional(
                    CONF_SEC_BATTERY_SOC,
                    description=_opt_suggested(defaults, CONF_SEC_BATTERY_SOC),
                ): _entity_sel("sensor"),
                vol.Optional(
                    CONF_SEC_BATTERY_POWER,
                    description=_opt_suggested(defaults, CONF_SEC_BATTERY_POWER),
                ): _entity_sel("sensor"),
                vol.Optional(
                    CONF_SEC_INVERT_BATTERY_POWER,
                    default=bool(defaults.get(CONF_SEC_INVERT_BATTERY_POWER, False)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_SEC_PV_POWER,
                    description=_opt_suggested(defaults, CONF_SEC_PV_POWER),
                ): _entity_sel("sensor"),
                vol.Optional(
                    CONF_SEC_CONTROL_ENABLE_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_CONTROL_ENABLE_ENTITY),
                ): _entity_sel(["switch", "input_boolean", "select", "input_select"]),
                vol.Optional(
                    CONF_SEC_WORK_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_WORK_MODE_ENTITY),
                ): _entity_sel(["select", "input_select"]),
                vol.Optional(
                    CONF_SEC_POWER_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_POWER_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_SEC_MIN_SOC_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_MIN_SOC_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_SEC_CHARGE_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_CHARGE_LIMIT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_SEC_DISCHARGE_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_SEC_DISCHARGE_LIMIT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_SEC_FORCE_CHARGE_SWITCH,
                    description=_opt_suggested(defaults, CONF_SEC_FORCE_CHARGE_SWITCH),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_SEC_FORCE_DISCHARGE_SWITCH,
                    description=_opt_suggested(defaults, CONF_SEC_FORCE_DISCHARGE_SWITCH),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Required(
                    CONF_SEC_BATTERY_CAPACITY_KWH,
                    default=float(defaults.get(CONF_SEC_BATTERY_CAPACITY_KWH, DEFAULT_SEC_BATTERY_CAPACITY_KWH) or DEFAULT_SEC_BATTERY_CAPACITY_KWH),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.5, max=100.0, step=0.1, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_MAX_CHARGE_KW,
                    default=float(defaults.get(CONF_SEC_MAX_CHARGE_KW, DEFAULT_SEC_MAX_CHARGE_KW) or DEFAULT_SEC_MAX_CHARGE_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.2, max=30.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_MAX_DISCHARGE_KW,
                    default=float(defaults.get(CONF_SEC_MAX_DISCHARGE_KW, DEFAULT_SEC_MAX_DISCHARGE_KW) or DEFAULT_SEC_MAX_DISCHARGE_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.2, max=30.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_MIN_SOC_PCT,
                    default=float(defaults.get(CONF_SEC_MIN_SOC_PCT, DEFAULT_SEC_MIN_SOC_PCT) or DEFAULT_SEC_MIN_SOC_PCT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1.0, max=80.0, step=1.0, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_MAX_SOC_PCT,
                    default=float(defaults.get(CONF_SEC_MAX_SOC_PCT, DEFAULT_SEC_MAX_SOC_PCT) or DEFAULT_SEC_MAX_SOC_PCT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=50.0, max=100.0, step=1.0, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_EFFICIENCY_PCT,
                    default=float(defaults.get(CONF_SEC_EFFICIENCY_PCT, DEFAULT_SEC_EFFICIENCY_PCT) or DEFAULT_SEC_EFFICIENCY_PCT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=60.0, max=99.0, step=0.5, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_PRIORITY_MODE,
                    default=str(defaults.get(CONF_SEC_PRIORITY_MODE) or DEFAULT_SEC_PRIORITY_MODE),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": SEC_PRIORITY_PRIMARY_FIRST, "label": "Primary First (Keep Secondary Asleep at Low Loads — Recommended)"},
                            {"value": SEC_PRIORITY_HIGHEST_EFF, "label": "Highest Efficiency First (Prioritize Higher RTE Inverter)"},
                            {"value": SEC_PRIORITY_BALANCED_SOC, "label": "Balanced Share (Cycle Both Batteries Together)"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_SEC_WAKE_THRESHOLD_KW,
                    default=float(defaults.get(CONF_SEC_WAKE_THRESHOLD_KW, DEFAULT_SEC_WAKE_THRESHOLD_KW) or DEFAULT_SEC_WAKE_THRESHOLD_KW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.0, max=15.0, step=0.2, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_SEC_WIRING_POSITION,
                    default=str(defaults.get(CONF_SEC_WIRING_POSITION) or DEFAULT_SEC_WIRING_POSITION),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": SEC_WIRING_AC_IN, "label": "Grid Side / Parallel (AC-In)"},
                            {"value": SEC_WIRING_AC_OUT, "label": "Backup / Essential Load Side (AC-Out — Parks at 0 W When Islanded)"},
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
    return vol.Schema(schema)


def _thermal_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    """Adapter-scoped Heat Pump, Thermal Telemetry, Cooling, and Diverter schema."""
    hp_adapter = resolve_heatpump_adapter(defaults)
    hp_backend = str(defaults.get(CONF_HEATPUMP_BACKEND) or hp_adapter.adapter_id)
    default_cooling = hp_backend == HEATPUMP_BACKEND_VAILLANT_EBUSD

    schema: dict[Any, Any] = {}
    if is_options:
        schema[
            vol.Required(
                CONF_ENABLE_HEAT_PUMP, default=defaults.get(CONF_ENABLE_HEAT_PUMP, False)
            )
        ] = selector.BooleanSelector()

    schema[vol.Optional("rediscover_heatpump", default=False)] = (
        selector.BooleanSelector()
    )

    schema.update(
        {
            vol.Required(
                CONF_HEATPUMP_BACKEND,
                default=hp_backend,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_heatpump_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_HP_CONTROL_MODE,
                default=str(
                    defaults.get(CONF_HP_CONTROL_MODE)
                    or (
                        HP_CONTROL_MODE_SHADOW
                        if hp_backend == HEATPUMP_BACKEND_MONITOR
                        else HP_CONTROL_MODE_ACTIVE
                    )
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {
                            "value": HP_CONTROL_MODE_SHADOW,
                            "label": "Shadow / Autonomous (Read-Only — Forecast, Learn & Battery Reserve)",
                        },
                        {
                            "value": HP_CONTROL_MODE_ACTIVE,
                            "label": "GridIQ Control (Allow Active Heating / DHW Writes)",
                        },
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_HEATPUMP_MANUFACTURER,
                default=str(
                    defaults.get(CONF_HEATPUMP_MANUFACTURER)
                    or get_manufacturer_for_model(defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_heatpump_manufacturers(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_HEATPUMP_MODEL,
                default=(
                    defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL)
                    if defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL)
                    in get_models_for_manufacturer(
                        str(
                            defaults.get(CONF_HEATPUMP_MANUFACTURER)
                            or get_manufacturer_for_model(defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
                        )
                    )
                    else get_models_for_manufacturer(
                        str(
                            defaults.get(CONF_HEATPUMP_MANUFACTURER)
                            or get_manufacturer_for_model(defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
                        )
                    )[0]
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_models_for_manufacturer(
                        str(
                            defaults.get(CONF_HEATPUMP_MANUFACTURER)
                            or get_manufacturer_for_model(defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
                        )
                    ),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_WEATHER_ENTITY,
                description=_opt_suggested(defaults, CONF_WEATHER_ENTITY),
            ): _entity_sel("weather"),
            vol.Optional(
                CONF_INDOOR_TEMP,
                description=_opt_suggested(defaults, CONF_INDOOR_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_OUTDOOR_TEMP,
                description=_opt_suggested(defaults, CONF_OUTDOOR_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_HEAT_PUMP_POWER,
                description=_opt_suggested(defaults, CONF_HEAT_PUMP_POWER),
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_HP_THERMAL_POWER,
                description=_opt_suggested(defaults, CONF_HP_THERMAL_POWER),
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_HP_FLOW_TEMP,
                description=_opt_suggested(defaults, CONF_HP_FLOW_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_DHW_CYLINDER_TEMP,
                CONF_DHW_SCHEDULE_ENTITY,
                description=_opt_suggested(defaults, CONF_DHW_CYLINDER_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_DHW_SCHEDULE_ENTITY,
                description=_opt_suggested(defaults, CONF_DHW_SCHEDULE_ENTITY),
            ): _entity_sel(["schedule", "sensor"]),
        }
    )

    if hp_backend == HEATPUMP_BACKEND_VAILLANT_EBUSD:
        schema.update(
            {
                vol.Optional(
                    CONF_EBUSD_PREFIX, default=defaults.get(CONF_EBUSD_PREFIX, "ebusd")
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EBUSD_OPERATING_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EBUSD_OPERATING_MODE_ENTITY),
                ): _entity_sel(["select", "sensor"]),
                vol.Optional(
                    CONF_EBUSD_ROOM_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_EBUSD_ROOM_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number", "sensor"]),
                vol.Optional(
                    CONF_HP_FLOW_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_FLOW_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number", "sensor"]),
                vol.Optional(
                    CONF_HP_HEATING_CURVE_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_HEATING_CURVE_ENTITY),
                ): _entity_sel(["number", "input_number", "sensor"]),
            }
        )
    elif hp_backend == HEATPUMP_BACKEND_PANASONIC_HEISHAMON:
        schema.update(
            {
                vol.Optional(
                    CONF_HEISHAMON_PREFIX, default=defaults.get(CONF_HEISHAMON_PREFIX, "panasonic_heat_pump")
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_HP_FLOW_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_FLOW_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_HP_WATER_HEATER_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_WATER_HEATER_ENTITY),
                ): _entity_sel("water_heater"),
                vol.Optional(
                    CONF_HP_DHW_BOOST_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_DHW_BOOST_ENTITY),
                ): _entity_sel(["switch", "button"]),
            }
        )
    elif hp_backend == HEATPUMP_BACKEND_SAMSUNG_EHS:
        schema.update(
            {
                vol.Optional(
                    CONF_HP_CLIMATE_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_CLIMATE_ENTITY),
                ): _entity_sel("climate"),
                vol.Optional(
                    CONF_HP_FLOW_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_FLOW_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_HP_WATER_HEATER_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_WATER_HEATER_ENTITY),
                ): _entity_sel("water_heater"),
                vol.Optional(
                    CONF_HP_DHW_BOOST_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_DHW_BOOST_ENTITY),
                ): _entity_sel(["switch", "button"]),
            }
        )
    elif hp_backend == HEATPUMP_BACKEND_SG_READY:
        schema.update(
            {
                vol.Optional(
                    CONF_SG_READY_SG1_SWITCH,
                    description=_opt_suggested(defaults, CONF_SG_READY_SG1_SWITCH),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_SG_READY_SG2_SWITCH,
                    description=_opt_suggested(defaults, CONF_SG_READY_SG2_SWITCH),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_SG_READY_ALLOW_BLOCK,
                    default=bool(defaults.get(CONF_SG_READY_ALLOW_BLOCK, False)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_SG_READY_ALLOW_STATE4,
                    default=bool(defaults.get(CONF_SG_READY_ALLOW_STATE4, False)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_SG_READY_INVERT_LOGIC,
                    default=bool(defaults.get(CONF_SG_READY_INVERT_LOGIC, False)),
                ): selector.BooleanSelector(),
            }
        )
    elif hp_backend == HEATPUMP_BACKEND_GENERIC:
        schema.update(
            {
                vol.Optional(
                    CONF_HP_CLIMATE_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_CLIMATE_ENTITY),
                ): _entity_sel("climate"),
                vol.Optional(
                    CONF_HP_FLOW_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_FLOW_SETPOINT_ENTITY),
                ): _entity_sel(["number", "input_number", "climate"]),
                vol.Optional(
                    CONF_HP_HEATING_CURVE_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_HEATING_CURVE_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_HP_WATER_HEATER_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_WATER_HEATER_ENTITY),
                ): _entity_sel("water_heater"),
                vol.Optional(
                    CONF_HP_DHW_BOOST_ENTITY,
                    description=_opt_suggested(defaults, CONF_HP_DHW_BOOST_ENTITY),
                ): _entity_sel(["button", "switch", "select", "script"]),
            }
        )
    schema.update(
        {
            vol.Optional(
                k, description=_opt_suggested(defaults, k)
            ): _entity_sel(["sensor", "binary_sensor"])
            for k in _MONITOR_READONLY_TELEMETRY_KEYS
        }
    )

    schema[
        vol.Optional(
            CONF_HP_COOLING_ENABLED,
            default=bool(defaults.get(CONF_HP_COOLING_ENABLED, default_cooling)),
        )
    ] = selector.BooleanSelector()

    schema[
        vol.Optional(
            CONF_DIVERTER_POWER,
            description=_opt_suggested(defaults, CONF_DIVERTER_POWER),
        )
    ] = _entity_sel("sensor", "power")

    schema[
        vol.Optional(
            CONF_DIVERTER_BOOST_ENTITY,
            description=_opt_suggested(defaults, CONF_DIVERTER_BOOST_ENTITY),
        )
    ] = _entity_sel(["button", "switch", "select", "script"])
    schema[
        vol.Optional(
            CONF_DIVERTER_STATUS_ENTITY,
            description=_opt_suggested(defaults, CONF_DIVERTER_STATUS_ENTITY),
        )
    ] = _entity_sel("sensor")

    schema[
        vol.Optional(
            CONF_HOME_FLOOR_AREA_M2,
            description=_opt_suggested(defaults, CONF_HOME_FLOOR_AREA_M2),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=15.0, max=1000.0, step=5.0, unit_of_measurement="m²", mode=selector.NumberSelectorMode.BOX
        )
    )

    schema[
        vol.Optional(
            CONF_ROOM_TEMP_SENSORS, default=defaults.get(CONF_ROOM_TEMP_SENSORS, [])
        )
    ] = _entity_sel("sensor", "temperature", multiple=True)

    return vol.Schema(schema)


def _ev_schema(
    defaults: dict[str, Any],
    *,
    is_options: bool = False,
    hass: HomeAssistant | None = None,
) -> vol.Schema:
    """EV Charger, Wiring Position, Charger Controls, and Vehicle Make Profiles."""
    charger_adapter = resolve_charger_adapter(defaults)
    ev_backend = str(defaults.get(CONF_EV_CHARGER_BACKEND) or charger_adapter.adapter_id)
    charger_adapter = get_charger_adapter(ev_backend)
    charger_caps = charger_adapter.capabilities

    ev_phase = str(defaults.get(CONF_EV_PHASE_MODE, defaults.get(CONF_PHASE_MODE, PHASE_THREE)))
    is_three_ev = ev_phase == PHASE_THREE

    ev1_adapter_id = _resolve_slot_vehicle_adapter_id(defaults, 1, hass)
    ev2_adapter_id = _resolve_slot_vehicle_adapter_id(defaults, 2, hass)
    ev1_adapter = get_vehicle_adapter(ev1_adapter_id)
    ev2_adapter = get_vehicle_adapter(ev2_adapter_id)

    schema: dict[Any, Any] = {}
    if is_options:
        schema[
            vol.Required(
                CONF_ENABLE_EV, default=defaults.get(CONF_ENABLE_EV, False)
            )
        ] = selector.BooleanSelector()
        schema[vol.Optional("rediscover_ev", default=False)] = (
            selector.BooleanSelector()
        )

    schema.update(
        {
            vol.Required(
                CONF_EV_CHARGER_BACKEND, default=ev_backend
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_charger_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_EV_WIRING_POSITION,
                default=defaults.get(CONF_EV_WIRING_POSITION, EV_WIRING_AC_OUT),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_WIRING_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_EV_PHASE_MODE, default=ev_phase
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_PHASE_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV_POWER,
                description=_opt_suggested(defaults, CONF_EV_POWER),
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_EV_STATUS_ENTITY,
                description=_opt_suggested(defaults, CONF_EV_STATUS_ENTITY),
            ): _entity_sel(["sensor", "binary_sensor"]),
            vol.Optional(
                CONF_EV_SESSION_ENERGY_ENTITY,
                description=_opt_suggested(defaults, CONF_EV_SESSION_ENERGY_ENTITY),
            ): _entity_sel("sensor", "energy"),
        }
    )

    if is_three_ev:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_POWER_L1,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L1),
                ): _entity_sel("sensor", "power"),
                vol.Optional(
                    CONF_EV_POWER_L2,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L2),
                ): _entity_sel("sensor", "power"),
                vol.Optional(
                    CONF_EV_POWER_L3,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L3),
                ): _entity_sel("sensor", "power"),
            }
        )

    if ev_backend != EV_BACKEND_ADVISORY:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_CHARGE_SWITCH_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGE_SWITCH_ENTITY),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_EV_CURRENT_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CURRENT_LIMIT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_EV_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_MODE_ENTITY),
                ): _entity_sel("select"),
            }
        )
        if ev_backend == EV_BACKEND_HYPERVOLT:
            schema[
                vol.Optional(
                    CONF_EV_ACTIVATION_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_ACTIVATION_MODE_ENTITY),
                )
            ] = _entity_sel("select")

    if charger_caps.supports_display_lock:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_MODBUS_HUB,
                    description=_opt_suggested(defaults, CONF_EV_MODBUS_HUB)
                    or {"suggested_value": DEFAULT_EV_MODBUS_HUB},
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_MODBUS_SLAVE_ID,
                    default=int(
                        defaults.get(CONF_EV_MODBUS_SLAVE_ID) or DEFAULT_EV_MODBUS_SLAVE
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_EV_DISPLAY_CONTROL_SENSOR,
                    description=_opt_suggested(defaults, CONF_EV_DISPLAY_CONTROL_SENSOR),
                ): _entity_sel(["sensor", "binary_sensor"]),
            }
        )

    if ev_backend not in (EV_BACKEND_VICTRON_GX, EV_BACKEND_OHME, EV_BACKEND_OCPP, EV_BACKEND_MYENERGI_ZAPPI, EV_BACKEND_HYPERVOLT, EV_BACKEND_ANKER_SOLIX_V1, EV_BACKEND_TESLA_WALL_CONNECTOR, EV_BACKEND_EASEE, EV_BACKEND_ZAPTEC, EV_BACKEND_WALLBOX, EV_BACKEND_GO_E):
        schema.update(
            {
                vol.Optional(
                    CONF_EV_CHARGER_CONNECTED_STATES,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER_CONNECTED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_CHARGER_CHARGING_STATES,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER_CHARGING_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_CHARGER_DISCONNECTED_STATES,
                    description=_opt_suggested(
                        defaults, CONF_EV_CHARGER_DISCONNECTED_STATES
                    ),
                ): selector.TextSelector(),
            }
        )

    schema[
        vol.Optional(
            CONF_SMART_CHARGE_SWITCH,
            description=_opt_suggested(defaults, CONF_SMART_CHARGE_SWITCH),
        )
    ] = _entity_sel("switch")

    # Vehicle 1 Profile
    schema.update(
        {
            vol.Required(
                CONF_EV1_ADAPTER,
                default=ev1_adapter_id,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_vehicle_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV1_NAME,
                description=_opt_suggested(defaults, CONF_EV1_NAME),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EV1_CONTROL,
                default=defaults.get(CONF_EV1_CONTROL, EV_CONTROL_SUPPLIER_SMART),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_CONTROL_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV1_PLUGGED_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_PLUGGED_ENTITY),
            ): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(
                CONF_EV1_SOC_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_SOC_ENTITY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_EV1_TRACKER_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_TRACKER_ENTITY),
            ): _entity_sel("device_tracker"),
        }
    )
    if ev1_adapter.capabilities.supports_wake:
        schema[
            vol.Optional(
                CONF_EV1_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_WAKE_ENTITY),
            )
        ] = _entity_sel("button")
    if ev1_adapter.capabilities.supports_force_refresh:
        schema[
            vol.Optional(
                CONF_EV1_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_REFRESH_ENTITY),
            )
        ] = _entity_sel("button")
    ev1_prof_id = str(
        defaults.get(CONF_EV1_PROFILE)
        or guess_ev_profile_id_from_name(defaults.get(CONF_EV1_NAME))
        or EV_PROFILE_CUSTOM
    )
    ev1_cap_default = float(
        defaults.get(CONF_EV1_CAPACITY_KWH) or get_ev_profile(ev1_prof_id).usable_kwh
    )
    schema[vol.Optional(CONF_EV1_PROFILE, default=ev1_prof_id)] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=get_ev_profile_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
    )
    schema[vol.Optional(CONF_EV1_CAPACITY_KWH, default=ev1_cap_default)] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=10.0, max=250.0, step=0.5, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
    )
    schema[
        vol.Optional(
            CONF_EV1_MAX_AMPS,
            default=int(defaults.get(CONF_EV1_MAX_AMPS) or 16),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
        )
    )
    if (
        ev1_adapter_id == VEHICLE_ADAPTER_GENERIC
        or defaults.get(CONF_EV1_PLUGGED_STATES)
        or defaults.get(CONF_EV1_UNPLUGGED_STATES)
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_EV1_PLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV1_PLUGGED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV1_UNPLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV1_UNPLUGGED_STATES),
                ): selector.TextSelector(),
            }
        )

    # Vehicle 2 Profile
    schema.update(
        {
            vol.Required(
                CONF_EV2_ADAPTER,
                default=ev2_adapter_id,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_vehicle_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV2_NAME,
                description=_opt_suggested(defaults, CONF_EV2_NAME),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EV2_CONTROL,
                default=defaults.get(CONF_EV2_CONTROL, EV_CONTROL_GRIDIQ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_CONTROL_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV2_PLUGGED_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_PLUGGED_ENTITY),
            ): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(
                CONF_EV2_SOC_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_SOC_ENTITY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_EV2_TRACKER_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_TRACKER_ENTITY),
            ): _entity_sel("device_tracker"),
        }
    )
    if ev2_adapter.capabilities.supports_wake:
        schema[
            vol.Optional(
                CONF_EV2_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_WAKE_ENTITY),
            )
        ] = _entity_sel("button")
    if ev2_adapter.capabilities.supports_force_refresh:
        schema[
            vol.Optional(
                CONF_EV2_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_REFRESH_ENTITY),
            )
        ] = _entity_sel("button")
    ev2_prof_id = str(
        defaults.get(CONF_EV2_PROFILE)
        or guess_ev_profile_id_from_name(defaults.get(CONF_EV2_NAME))
        or EV_PROFILE_CUSTOM
    )
    ev2_cap_default = float(
        defaults.get(CONF_EV2_CAPACITY_KWH) or get_ev_profile(ev2_prof_id).usable_kwh
    )
    schema[vol.Optional(CONF_EV2_PROFILE, default=ev2_prof_id)] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=get_ev_profile_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
    )
    schema[vol.Optional(CONF_EV2_CAPACITY_KWH, default=ev2_cap_default)] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=10.0, max=250.0, step=0.5, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
    )
    schema[
        vol.Optional(
            CONF_EV2_MAX_AMPS,
            default=int(defaults.get(CONF_EV2_MAX_AMPS) or 32),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
        )
    )
    if (
        ev2_adapter_id == VEHICLE_ADAPTER_GENERIC
        or defaults.get(CONF_EV2_PLUGGED_STATES)
        or defaults.get(CONF_EV2_UNPLUGGED_STATES)
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_EV2_PLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV2_PLUGGED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV2_UNPLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV2_UNPLUGGED_STATES),
                ): selector.TextSelector(),
            }
        )

    extra_list = defaults.get(CONF_EV_EXTRA_VEHICLES)
    extra_count = len(extra_list) if isinstance(extra_list, list) else 0
    schema[vol.Optional("add_another_ev", default=False)] = selector.BooleanSelector()
    if is_options and extra_count > 0:
        schema[vol.Optional("clear_extra_evs", default=False)] = selector.BooleanSelector()

    return vol.Schema(schema)


def _ev_vehicles_schema(
    defaults: dict[str, Any],
    *,
    is_options: bool = False,
    hass: HomeAssistant | None = None,
) -> vol.Schema:
    """EV Vehicles & Fleet Profiles ONLY (wallboxes configured separately in Wallboxes menu)."""
    ev1_adapter_id = _resolve_slot_vehicle_adapter_id(defaults, 1, hass)
    ev2_adapter_id = _resolve_slot_vehicle_adapter_id(defaults, 2, hass)
    ev1_adapter = get_vehicle_adapter(ev1_adapter_id)
    ev2_adapter = get_vehicle_adapter(ev2_adapter_id)

    schema: dict[Any, Any] = {}
    if is_options:
        schema[
            vol.Required(
                CONF_ENABLE_EV, default=defaults.get(CONF_ENABLE_EV, False)
            )
        ] = selector.BooleanSelector()
        schema[vol.Optional("rediscover_ev", default=False)] = (
            selector.BooleanSelector()
        )

    schema.update(
        {
            vol.Required(
                CONF_EV1_ADAPTER,
                default=ev1_adapter_id,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_vehicle_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV1_NAME,
                description=_opt_suggested(defaults, CONF_EV1_NAME),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EV1_CONTROL,
                default=defaults.get(CONF_EV1_CONTROL, EV_CONTROL_SUPPLIER_SMART),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_CONTROL_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV1_PLUGGED_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_PLUGGED_ENTITY),
            ): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(
                CONF_EV1_SOC_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_SOC_ENTITY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_EV1_TRACKER_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_TRACKER_ENTITY),
            ): _entity_sel("device_tracker"),
        }
    )
    if ev1_adapter.capabilities.supports_wake:
        schema[
            vol.Optional(
                CONF_EV1_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_WAKE_ENTITY),
            )
        ] = _entity_sel("button")
    if ev1_adapter.capabilities.supports_force_refresh:
        schema[
            vol.Optional(
                CONF_EV1_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_REFRESH_ENTITY),
            )
        ] = _entity_sel("button")
    ev1_prof_id = str(
        defaults.get(CONF_EV1_PROFILE)
        or guess_ev_profile_id_from_name(defaults.get(CONF_EV1_NAME))
        or EV_PROFILE_CUSTOM
    )
    ev1_cap_default = float(
        defaults.get(CONF_EV1_CAPACITY_KWH) or get_ev_profile(ev1_prof_id).usable_kwh
    )
    schema[vol.Optional(CONF_EV1_PROFILE, default=ev1_prof_id)] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=get_ev_profile_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
    )
    schema[vol.Optional(CONF_EV1_CAPACITY_KWH, default=ev1_cap_default)] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=10.0, max=250.0, step=0.5, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
    )
    schema[
        vol.Optional(
            CONF_EV1_MAX_AMPS,
            default=int(defaults.get(CONF_EV1_MAX_AMPS) or 16),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
        )
    )
    if (
        ev1_adapter_id == VEHICLE_ADAPTER_GENERIC
        or defaults.get(CONF_EV1_PLUGGED_STATES)
        or defaults.get(CONF_EV1_UNPLUGGED_STATES)
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_EV1_PLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV1_PLUGGED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV1_UNPLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV1_UNPLUGGED_STATES),
                ): selector.TextSelector(),
            }
        )

    schema.update(
        {
            vol.Required(
                CONF_EV2_ADAPTER,
                default=ev2_adapter_id,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=get_vehicle_select_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV2_NAME,
                description=_opt_suggested(defaults, CONF_EV2_NAME),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EV2_CONTROL,
                default=defaults.get(CONF_EV2_CONTROL, EV_CONTROL_GRIDIQ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_CONTROL_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_EV2_PLUGGED_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_PLUGGED_ENTITY),
            ): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(
                CONF_EV2_SOC_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_SOC_ENTITY),
            ): _entity_sel("sensor"),
            vol.Optional(
                CONF_EV2_TRACKER_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_TRACKER_ENTITY),
            ): _entity_sel("device_tracker"),
        }
    )
    if ev2_adapter.capabilities.supports_wake:
        schema[
            vol.Optional(
                CONF_EV2_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_WAKE_ENTITY),
            )
        ] = _entity_sel("button")
    if ev2_adapter.capabilities.supports_force_refresh:
        schema[
            vol.Optional(
                CONF_EV2_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_REFRESH_ENTITY),
            )
        ] = _entity_sel("button")
    ev2_prof_id = str(
        defaults.get(CONF_EV2_PROFILE)
        or guess_ev_profile_id_from_name(defaults.get(CONF_EV2_NAME))
        or EV_PROFILE_CUSTOM
    )
    ev2_cap_default = float(
        defaults.get(CONF_EV2_CAPACITY_KWH) or get_ev_profile(ev2_prof_id).usable_kwh
    )
    schema[vol.Optional(CONF_EV2_PROFILE, default=ev2_prof_id)] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=get_ev_profile_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
    )
    schema[vol.Optional(CONF_EV2_CAPACITY_KWH, default=ev2_cap_default)] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=10.0, max=250.0, step=0.5, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
    )
    schema[
        vol.Optional(
            CONF_EV2_MAX_AMPS,
            default=int(defaults.get(CONF_EV2_MAX_AMPS) or 32),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
        )
    )
    if (
        ev2_adapter_id == VEHICLE_ADAPTER_GENERIC
        or defaults.get(CONF_EV2_PLUGGED_STATES)
        or defaults.get(CONF_EV2_UNPLUGGED_STATES)
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_EV2_PLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV2_PLUGGED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV2_UNPLUGGED_STATES,
                    description=_opt_suggested(defaults, CONF_EV2_UNPLUGGED_STATES),
                ): selector.TextSelector(),
            }
        )

    extra_list = defaults.get(CONF_EV_EXTRA_VEHICLES)
    extra_count = len(extra_list) if isinstance(extra_list, list) else 0
    schema[vol.Optional("add_another_ev", default=False)] = selector.BooleanSelector()
    if is_options and extra_count > 0:
        schema[vol.Optional("clear_extra_evs", default=False)] = selector.BooleanSelector()

    return vol.Schema(schema)


def _wallboxes_schema(
    defaults: dict[str, Any],
    *,
    hass: HomeAssistant | None = None,
) -> vol.Schema:
    """Unified Wallbox 01 + optional Wallbox 02 hardware & wiring schema (no vehicle fields)."""
    charger_adapter = resolve_charger_adapter(defaults)
    ev_backend = str(defaults.get(CONF_EV_CHARGER_BACKEND) or charger_adapter.adapter_id)
    charger_adapter = get_charger_adapter(ev_backend)
    charger_caps = charger_adapter.capabilities

    ev_phase = str(defaults.get(CONF_EV_PHASE_MODE, defaults.get(CONF_PHASE_MODE, PHASE_THREE)))
    is_three_ev = ev_phase == PHASE_THREE
    ev1_wiring = str(defaults.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)

    b2_enabled = bool(defaults.get(CONF_ENABLE_SECOND_EV_CHARGER, False))
    b2_backend = str(defaults.get(CONF_EV_CHARGER2_BACKEND) or ev_backend or EV_BACKEND_VICTRON_GX)
    b2_phase = str(defaults.get(CONF_EV_CHARGER2_PHASE_MODE) or PHASE_SINGLE)
    b2_wiring = str(defaults.get(CONF_EV_CHARGER2_WIRING_POSITION) or EV_WIRING_AC_OUT)

    schema: dict[Any, Any] = {
        vol.Optional("rediscover_ev_charger1", default=False): selector.BooleanSelector(),
        vol.Optional(
            CONF_EV_CHARGER1_NAME,
            default=str(defaults.get(CONF_EV_CHARGER1_NAME) or "Wallbox 01"),
        ): selector.TextSelector(),
        vol.Required(
            CONF_EV_CHARGER_BACKEND, default=ev_backend
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=get_charger_select_options(),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_EV_WIRING_POSITION,
            default=ev1_wiring,
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_EV_WIRING_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_EV_PHASE_MODE, default=ev_phase
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_EV_PHASE_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }
    if not is_three_ev:
        schema[
            vol.Optional(
                CONF_EV_PHASE_LINE,
                default=str(defaults.get(CONF_EV_PHASE_LINE) or "L1"),
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_EV_PHASE_LINE_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    if ev1_wiring == EV_WIRING_SEPARATE_SUPPLY or int(defaults.get(CONF_EV_SEPARATE_FUSE_AMPS) or 0) > 0:
        schema[
            vol.Optional(
                CONF_EV_SEPARATE_FUSE_AMPS,
                default=int(defaults.get(CONF_EV_SEPARATE_FUSE_AMPS) or 0),
            )
        ] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=100, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX)
        )

    schema.update(
        {
            vol.Optional(
                CONF_EV_POWER,
                description=_opt_suggested(defaults, CONF_EV_POWER),
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_EV_STATUS_ENTITY,
                description=_opt_suggested(defaults, CONF_EV_STATUS_ENTITY),
            ): _entity_sel(["sensor", "binary_sensor"]),
            vol.Optional(
                CONF_EV_SESSION_ENERGY_ENTITY,
                description=_opt_suggested(defaults, CONF_EV_SESSION_ENERGY_ENTITY),
            ): _entity_sel("sensor", "energy"),
        }
    )
    if is_three_ev:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_POWER_L1,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L1),
                ): _entity_sel("sensor", "power"),
                vol.Optional(
                    CONF_EV_POWER_L2,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L2),
                ): _entity_sel("sensor", "power"),
                vol.Optional(
                    CONF_EV_POWER_L3,
                    description=_opt_suggested(defaults, CONF_EV_POWER_L3),
                ): _entity_sel("sensor", "power"),
            }
        )
    if ev_backend != EV_BACKEND_ADVISORY:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_CHARGE_SWITCH_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGE_SWITCH_ENTITY),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_EV_CURRENT_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CURRENT_LIMIT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_EV_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_MODE_ENTITY),
                ): _entity_sel("select"),
            }
        )
        if ev_backend == EV_BACKEND_HYPERVOLT:
            schema[
                vol.Optional(
                    CONF_EV_ACTIVATION_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_ACTIVATION_MODE_ENTITY),
                )
            ] = _entity_sel("select")
    if charger_caps.supports_display_lock:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_MODBUS_HUB,
                    description=_opt_suggested(defaults, CONF_EV_MODBUS_HUB)
                    or {"suggested_value": DEFAULT_EV_MODBUS_HUB},
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_MODBUS_SLAVE_ID,
                    default=int(defaults.get(CONF_EV_MODBUS_SLAVE_ID) or DEFAULT_EV_MODBUS_SLAVE),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_EV_DISPLAY_CONTROL_SENSOR,
                    description=_opt_suggested(defaults, CONF_EV_DISPLAY_CONTROL_SENSOR),
                ): _entity_sel(["sensor", "binary_sensor"]),
            }
        )
    if ev_backend not in (
        EV_BACKEND_VICTRON_GX,
        EV_BACKEND_OHME,
        EV_BACKEND_OCPP,
        EV_BACKEND_MYENERGI_ZAPPI,
        EV_BACKEND_HYPERVOLT,
        EV_BACKEND_ANKER_SOLIX_V1,
        EV_BACKEND_TESLA_WALL_CONNECTOR,
        EV_BACKEND_EASEE,
        EV_BACKEND_ZAPTEC,
        EV_BACKEND_WALLBOX,
        EV_BACKEND_GO_E,
    ):
        schema.update(
            {
                vol.Optional(
                    CONF_EV_CHARGER_CONNECTED_STATES,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER_CONNECTED_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_CHARGER_CHARGING_STATES,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER_CHARGING_STATES),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_CHARGER_DISCONNECTED_STATES,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER_DISCONNECTED_STATES),
                ): selector.TextSelector(),
            }
        )
    schema[
        vol.Optional(
            CONF_SMART_CHARGE_SWITCH,
            description=_opt_suggested(defaults, CONF_SMART_CHARGE_SWITCH),
        )
    ] = _entity_sel("switch")

    schema[
        vol.Optional(
            CONF_ENABLE_SECOND_EV_CHARGER,
            default=b2_enabled,
        )
    ] = selector.BooleanSelector()
    if b2_enabled:
        schema.update(
            {
                vol.Optional("rediscover_ev_charger2", default=False): selector.BooleanSelector(),
                vol.Optional(
                    CONF_EV_CHARGER2_NAME,
                    default=str(defaults.get(CONF_EV_CHARGER2_NAME) or "Wallbox 02"),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_EV_CHARGER2_BACKEND,
                    default=b2_backend,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=get_charger_select_options(),
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_EV_CHARGER2_WIRING_POSITION,
                    default=b2_wiring,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_EV_WIRING_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_EV_CHARGER2_PHASE_MODE,
                    default=b2_phase,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_EV_PHASE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        if b2_phase == PHASE_SINGLE:
            schema[
                vol.Optional(
                    CONF_EV_CHARGER2_PHASE_LINE,
                    default=str(defaults.get(CONF_EV_CHARGER2_PHASE_LINE) or "L1"),
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_EV_PHASE_LINE_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        if b2_wiring == EV_WIRING_SEPARATE_SUPPLY or int(defaults.get(CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS) or 0) > 0:
            schema[
                vol.Optional(
                    CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS,
                    default=int(defaults.get(CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS) or 0),
                )
            ] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX)
            )
        schema.update(
            {
                vol.Optional(
                    CONF_EV_CHARGER2_POWER,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_POWER),
                ): _entity_sel("sensor", "power"),
                vol.Optional(
                    CONF_EV_CHARGER2_STATUS_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_STATUS_ENTITY),
                ): _entity_sel(["sensor", "binary_sensor"]),
                vol.Optional(
                    CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY),
                ): _entity_sel("sensor", "energy"),
                vol.Optional(
                    CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY),
                ): _entity_sel(["switch", "input_boolean"]),
                vol.Optional(
                    CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY),
                ): _entity_sel(["number", "input_number"]),
                vol.Optional(
                    CONF_EV_CHARGER2_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CHARGER2_MODE_ENTITY),
                ): _entity_sel("select"),
            }
        )

    return vol.Schema(schema)


def _ev_extra_schema(slot_num: int, hass: HomeAssistant | None = None) -> vol.Schema:
    """Schema for adding an extra EV profile (EV3, EV4, ...)."""
    return vol.Schema(
        {
            vol.Optional(CONF_VEHICLE_ADAPTER, default=VEHICLE_ADAPTER_GENERIC): selector.SelectSelector(
                selector.SelectSelectorConfig(options=get_vehicle_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_VEHICLE_NAME, default=f"Vehicle {slot_num}"): selector.TextSelector(),
            vol.Optional(CONF_VEHICLE_CONTROL, default=EV_CONTROL_GRIDIQ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": EV_CONTROL_GRIDIQ, "label": "GridIQ Smart Control (Solar + Off-Peak)"},
                        {"value": EV_CONTROL_SUPPLIER_SMART, "label": "Supplier Smart Schedule (e.g. Octopus IOG)"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(CONF_VEHICLE_PLUGGED_ENTITY): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(CONF_VEHICLE_SOC_ENTITY): _entity_sel("sensor"),
            vol.Optional(CONF_VEHICLE_TRACKER_ENTITY): _entity_sel(["device_tracker", "sensor", "binary_sensor"]),
            vol.Optional(CONF_VEHICLE_WAKE_ENTITY): _entity_sel(["button", "switch"]),
            vol.Optional(CONF_VEHICLE_REFRESH_ENTITY): _entity_sel(["button", "switch"]),
            vol.Optional(CONF_VEHICLE_PROFILE, default=EV_PROFILE_CUSTOM): selector.SelectSelector(
                selector.SelectSelectorConfig(options=get_ev_profile_select_options(), mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_VEHICLE_CAPACITY_KWH, default=64.0): selector.NumberSelector(
                selector.NumberSelectorConfig(min=10.0, max=250.0, step=0.5, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_VEHICLE_MAX_AMPS, default=32): selector.NumberSelector(
                selector.NumberSelectorConfig(min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional("add_another_ev", default=False): selector.BooleanSelector(),
        }
    )


def _apply_vehicle_profile_to_slot(
    target: dict[str, Any],
    profile: dict[str, Any],
    slot: int,
    *,
    overwrite: bool = False,
) -> None:
    """Populate ev1 or ev2 config keys from a discovered vehicle profile dict."""
    if slot == 1:
        mapping = (
            (CONF_VEHICLE_ADAPTER, CONF_EV1_ADAPTER),
            (CONF_VEHICLE_NAME, CONF_EV1_NAME),
            (CONF_VEHICLE_CONTROL, CONF_EV1_CONTROL),
            (CONF_VEHICLE_PLUGGED_ENTITY, CONF_EV1_PLUGGED_ENTITY),
            (CONF_VEHICLE_SOC_ENTITY, CONF_EV1_SOC_ENTITY),
            (CONF_VEHICLE_TRACKER_ENTITY, CONF_EV1_TRACKER_ENTITY),
            (CONF_VEHICLE_WAKE_ENTITY, CONF_EV1_WAKE_ENTITY),
            (CONF_VEHICLE_REFRESH_ENTITY, CONF_EV1_REFRESH_ENTITY),
            (CONF_VEHICLE_MAX_AMPS, CONF_EV1_MAX_AMPS),
        )
    else:
        mapping = (
            (CONF_VEHICLE_ADAPTER, CONF_EV2_ADAPTER),
            (CONF_VEHICLE_NAME, CONF_EV2_NAME),
            (CONF_VEHICLE_CONTROL, CONF_EV2_CONTROL),
            (CONF_VEHICLE_PLUGGED_ENTITY, CONF_EV2_PLUGGED_ENTITY),
            (CONF_VEHICLE_SOC_ENTITY, CONF_EV2_SOC_ENTITY),
            (CONF_VEHICLE_TRACKER_ENTITY, CONF_EV2_TRACKER_ENTITY),
            (CONF_VEHICLE_WAKE_ENTITY, CONF_EV2_WAKE_ENTITY),
            (CONF_VEHICLE_REFRESH_ENTITY, CONF_EV2_REFRESH_ENTITY),
            (CONF_VEHICLE_MAX_AMPS, CONF_EV2_MAX_AMPS),
        )

    for src_key, dst_key in mapping:
        val = profile.get(src_key)
        if val in (None, ""):
            continue
        if overwrite or not target.get(dst_key):
            target[dst_key] = val


def _smart_loads_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Optional PhaseAssist Tier 1.5 Smart Sheddable & Opportunistic Dump Loads (1–3 slots)."""
    schema: dict[Any, Any] = {}
    is_three = str(defaults.get(CONF_PHASE_MODE, PHASE_SINGLE)) == PHASE_THREE
    phase_opts = _SMART_LOAD_PHASE_OPTIONS if is_three else _SMART_LOAD_PHASE_OPTIONS[:1]
    specs = (
        (
            CONF_SMART_LOAD1_NAME, CONF_SMART_LOAD1_SWITCH, CONF_SMART_LOAD1_POWER_KW,
            CONF_SMART_LOAD1_POWER_ENTITY, CONF_SMART_LOAD1_PHASE, CONF_SMART_LOAD1_ROLE,
            CONF_SMART_LOAD1_PRIORITY, "1",
        ),
        (
            CONF_SMART_LOAD2_NAME, CONF_SMART_LOAD2_SWITCH, CONF_SMART_LOAD2_POWER_KW,
            CONF_SMART_LOAD2_POWER_ENTITY, CONF_SMART_LOAD2_PHASE, CONF_SMART_LOAD2_ROLE,
            CONF_SMART_LOAD2_PRIORITY, "2",
        ),
        (
            CONF_SMART_LOAD3_NAME, CONF_SMART_LOAD3_SWITCH, CONF_SMART_LOAD3_POWER_KW,
            CONF_SMART_LOAD3_POWER_ENTITY, CONF_SMART_LOAD3_PHASE, CONF_SMART_LOAD3_ROLE,
            CONF_SMART_LOAD3_PRIORITY, "3",
        ),
    )
    for idx_s, (k_name, k_sw, k_kw, k_peid, k_ph, k_role, k_pri, def_pri) in enumerate(specs, start=1):
        schema.update(
            {
                vol.Optional(k_name, description=_opt_suggested(defaults, k_name)): selector.TextSelector(),
                vol.Optional(k_sw, description=_opt_suggested(defaults, k_sw)): _entity_sel(["switch", "input_boolean", "select"]),
                vol.Optional(
                    k_kw,
                    default=float(defaults.get(k_kw) or 2.0),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.1, max=25.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(k_peid, description=_opt_suggested(defaults, k_peid)): _entity_sel("sensor", "power"),
                vol.Optional(
                    k_ph,
                    default=str(defaults.get(k_ph) or SMART_LOAD_PHASE_ALL),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=phase_opts, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional(
                    k_role,
                    default=str(defaults.get(k_role) or SMART_LOAD_ROLE_BOTH),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=_SMART_LOAD_ROLE_OPTIONS, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional(
                    k_pri,
                    default=str(defaults.get(k_pri) or def_pri),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=_SMART_LOAD_PRIORITY_OPTIONS, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
            }
        )
        # Keep Load 1's optional Stage 2 & Stage 3 immersion relays neatly grouped right under Load 1!
        if idx_s == 1:
            schema.update(
                {
                    vol.Optional(
                        CONF_SMART_LOAD1_STAGE2_SWITCH,
                        description=_opt_suggested(defaults, CONF_SMART_LOAD1_STAGE2_SWITCH),
                    ): _entity_sel(["switch", "input_boolean"]),
                    vol.Optional(
                        CONF_SMART_LOAD1_STAGE2_POWER_KW,
                        default=float(defaults.get(CONF_SMART_LOAD1_STAGE2_POWER_KW) or 2.0),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=0.1, max=15.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_SMART_LOAD1_STAGE3_SWITCH,
                        description=_opt_suggested(defaults, CONF_SMART_LOAD1_STAGE3_SWITCH),
                    ): _entity_sel(["switch", "input_boolean"]),
                    vol.Optional(
                        CONF_SMART_LOAD1_STAGE3_POWER_KW,
                        default=float(defaults.get(CONF_SMART_LOAD1_STAGE3_POWER_KW) or 1.0),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=0.1, max=15.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
                    ),
                }
            )
    return vol.Schema(schema)


def _deferrable_appliance_slot_schema(defaults: dict[str, Any], slot_num: int) -> vol.Schema:
    """Clean per-appliance schema for Forward-Scheduled Deferrable Appliance slot 1..4."""
    from .engines.deferrable_loads import get_deferrable_preset_options

    n = int(slot_num)
    k = lambda suffix: f"def_app{n}_{suffix}"
    is_three = str(defaults.get(CONF_PHASE_MODE, PHASE_SINGLE)) == PHASE_THREE
    phase_opts = _SMART_LOAD_PHASE_OPTIONS if is_three else _SMART_LOAD_PHASE_OPTIONS[:1]
    mode_opts = [
        {"value": DEF_MODE_NOTIFY_ONLY, "label": "Notify Only (Delay-Start Helper + Push Alerts)"},
        {"value": DEF_MODE_SWITCH, "label": "Smart Plug / Relay Switch (Auto On & Safe End-of-Cycle Off)"},
        {"value": DEF_MODE_BUTTON_SCRIPT, "label": "Smart Appliance Button / Script (Home Connect / ThinQ / HA)"},
        {"value": DEF_MODE_INTERRUPTIBLE, "label": "Interruptible Switch (Splits Across Cheapest 15m Slots)"},
    ]
    return vol.Schema(
        {
            vol.Optional(k("name"), description=_opt_suggested(defaults, k("name"))): selector.TextSelector(),
            vol.Optional(
                k("preset"),
                default=str(defaults.get(k("preset")) or "dishwasher_eco"),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=get_deferrable_preset_options(), mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                k("mode"),
                default=str(defaults.get(k("mode")) or DEF_MODE_NOTIFY_ONLY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=mode_opts, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(k("control_entity"), description=_opt_suggested(defaults, k("control_entity"))): _entity_sel(["switch", "input_boolean", "button", "script"]),
            vol.Optional(k("ready_entity"), description=_opt_suggested(defaults, k("ready_entity"))): _entity_sel(["binary_sensor", "sensor"]),
            vol.Optional(k("programme_entity"), description=_opt_suggested(defaults, k("programme_entity"))): _entity_sel(["select", "input_select"]),
            vol.Optional(k("power_entity"), description=_opt_suggested(defaults, k("power_entity"))): _entity_sel("sensor", "power"),
            vol.Optional(
                k("power_kw"),
                default=float(defaults.get(k("power_kw")) or 1.8),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.1, max=15.0, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                k("duration_hrs"),
                default=float(defaults.get(k("duration_hrs")) or 2.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.25, max=12.0, step=0.25, unit_of_measurement="h", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                k("earliest_start"),
                default=str(defaults.get(k("earliest_start")) or "07:00"),
            ): selector.TextSelector(),
            vol.Optional(
                k("latest_finish"),
                default=str(defaults.get(k("latest_finish")) or "22:00"),
            ): selector.TextSelector(),
            vol.Optional(
                k("phase"),
                default=str(defaults.get(k("phase")) or SMART_LOAD_PHASE_ALL),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=phase_opts, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(k("recurring"), default=bool(defaults.get(k("recurring"), False))): selector.BooleanSelector(),
            vol.Optional(k("notify_on_queue"), default=bool(defaults.get(k("notify_on_queue"), True))): selector.BooleanSelector(),
            vol.Optional(k("notify_on_start"), default=bool(defaults.get(k("notify_on_start"), True))): selector.BooleanSelector(),
            vol.Optional(k("notify_on_shift"), default=bool(defaults.get(k("notify_on_shift"), True))): selector.BooleanSelector(),
        }
    )


class GridIQConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the multi-step setup wizard for GridIQ."""

    VERSION = 2

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._offpeak_windows: list[dict[str, Any]] = [
            dict(w) for w in DEFAULT_OFFPEAK_WINDOWS
        ]
        self._inverter_detected_count: int = 0
        self._octopus_detected_count: int = 0
        self._hp_detected_count: int = 0
        self._ev_detected_count: int = 0
        self._override_discovered_entities: bool = False

    def _has_all_required_gx_entities(self) -> bool:
        backend_id = str(self._data.get(CONF_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC)
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(self._data, backend_id, phase_mode):
            return False
        return all(self._data.get(k) for k in _REQUIRED_GX_CONTROL_KEYS)

    def _has_all_required_solax_entities(self, backend_id: str = INVERTER_BACKEND_SOLAX_MODBUS) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, backend_id, phase_mode
        ):
            return False
        has_mode1 = all(
            self._data.get(k)
            for k in (
                CONF_SOLAX_RC_MODE_ENTITY,
                CONF_SOLAX_RC_POWER_ENTITY,
                CONF_SOLAX_RC_TRIGGER_ENTITY,
            )
        )
        has_passive = all(
            self._data.get(k)
            for k in (
                CONF_SOLAX_PASSIVE_GRID_ENTITY,
                CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
            )
        )
        has_work_mode = bool(self._data.get(CONF_WORK_MODE_ENTITY))
        return has_mode1 or has_passive or has_work_mode

    def _has_all_required_goodwe_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_GOODWE, phase_mode
        ):
            return False
        has_ems = bool(
            self._data.get(CONF_GOODWE_EMS_MODE_ENTITY)
            and self._data.get(CONF_GOODWE_EMS_POWER_ENTITY)
        )
        has_op = bool(self._data.get(CONF_WORK_MODE_ENTITY))
        return has_ems or has_op

    def _has_all_required_sigen_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_SIGENERGY, phase_mode
        ):
            return False
        return bool(self._data.get(CONF_BATTERY_SOC) and self._data.get(CONF_GRID_POWER))

    def _has_all_required_solaredge_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_SOLAREDGE, phase_mode
        ):
            return False
        return bool(self._data.get(CONF_BATTERY_SOC) and self._data.get(CONF_GRID_POWER))

    def _has_all_required_foxess_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_FOXESS, phase_mode
        ):
            return False
        has_grid = bool(
            self._data.get(CONF_GRID_POWER)
            or self._data.get(CONF_GRID_IMPORT_POWER)
            or self._data.get(CONF_GRID_EXPORT_POWER)
            or self._data.get(CONF_GRID_POWER_L1)
        )
        return bool(self._data.get(CONF_BATTERY_SOC) and has_grid)

    def _has_all_required_givenergy_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_GIVENERGY, phase_mode
        ):
            return False
        has_grid = bool(
            self._data.get(CONF_GRID_POWER)
            or self._data.get(CONF_GRID_IMPORT_POWER)
            or self._data.get(CONF_GRID_EXPORT_POWER)
        )
        return bool(self._data.get(CONF_BATTERY_SOC) and has_grid)

    def _has_all_required_luxpower_entities(self) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(
            self._data, INVERTER_BACKEND_LUXPOWER, phase_mode
        ):
            return False
        has_grid = bool(
            self._data.get(CONF_GRID_POWER)
            or self._data.get(CONF_GRID_IMPORT_POWER)
            or self._data.get(CONF_GRID_EXPORT_POWER)
        )
        return bool(self._data.get(CONF_BATTERY_SOC) and has_grid)

    def _has_all_required_sunsynk_deye_entities(self, backend_id: str) -> bool:
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)
        if _validate_inverter_required_fields(self._data, backend_id, phase_mode):
            return False
        return bool(self._data.get(CONF_BATTERY_SOC) and self._data.get(CONF_GRID_POWER))

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 1: Choose inverter system, supply topology, and optional modules."""
        default_backend = detect_default_inverter_adapter_id(self.hass)
        default_charger = detect_default_charger_adapter_id(self.hass)
        ev_charger_detected = has_any_detected_ev_charger(self.hass)

        errors: dict[str, str] = {}
        if user_input is not None:
            clean_input = dict(user_input)
            self._override_discovered_entities = bool(clean_input.pop("override_discovered_entities", False))
            inv_enabled = bool(clean_input.get(CONF_ENABLE_INVERTER_BATTERY, True))
            pv_enabled = bool(clean_input.get(CONF_ENABLE_SOLAR_PV, True))
            hp_enabled = bool(clean_input.get(CONF_ENABLE_HEAT_PUMP, False))
            ev_enabled = bool(clean_input.get(CONF_ENABLE_EV, False))
            if not (inv_enabled or pv_enabled or hp_enabled or ev_enabled):
                errors["base"] = "select_at_least_one_module"
            else:
                self._data.update(clean_input)
                self._data.setdefault(CONF_EV_CHARGER_BACKEND, default_charger)
                self._inverter_detected_count = 0
                if not inv_enabled:
                    self._data[CONF_INVERTER_BACKEND] = INVERTER_BACKEND_GENERIC
                    return await self.async_step_tariffs()

                selected_backend = str(self._data.get(CONF_INVERTER_BACKEND) or default_backend)
                discovered = discover_inverter_entities(self.hass, selected_backend, off_grid_idle_enabled=bool(self._data.get(CONF_ENABLE_OFF_GRID_IDLE, False)))
                self._inverter_detected_count = len(discovered)
                for k, v in discovered.items():
                    if k not in self._data or self._data.get(k) in (None, ""):
                        self._data[k] = v

                if not self._override_discovered_entities and (
                    (
                        selected_backend == INVERTER_BACKEND_VICTRON_GX
                        and self._has_all_required_gx_entities()
                    )
                    or (
                        selected_backend in SOLAX_FAMILY_BACKENDS
                        and self._has_all_required_solax_entities(selected_backend)
                    )
                    or (
                        selected_backend in SUNSYNK_DEYE_BACKENDS
                        and self._has_all_required_sunsynk_deye_entities(selected_backend)
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_GOODWE
                        and self._has_all_required_goodwe_entities()
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_SIGENERGY
                        and self._has_all_required_sigen_entities()
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_SOLAREDGE
                        and self._has_all_required_solaredge_entities()
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_GIVENERGY
                        and self._has_all_required_givenergy_entities()
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_FOXESS
                        and self._has_all_required_foxess_entities()
                    )
                    or (
                        selected_backend == INVERTER_BACKEND_LUXPOWER
                        and self._has_all_required_luxpower_entities()
                    )
                ):
                    return await self.async_step_tariffs()

                return await self.async_step_inverter()

        detected_inv_name = get_inverter_adapter(default_backend).display_name
        detection_hint = (
            f"Detected {detected_inv_name} in Home Assistant — GridIQ will pre-fill matching entities automatically."
            if default_backend != INVERTER_BACKEND_GENERIC
            else "Select your inverter / battery system and property supply topology to begin."
        )
        if ev_charger_detected:
            detection_hint += (
                f" Also detected {get_charger_adapter(default_charger).display_name}."
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_system_setup_schema(
                self._data, default_backend, ev_charger_detected
            ),
            description_placeholders={"detection_hint": detection_hint},
            errors=errors,
        )

    @staticmethod
    def _visible_inverter_optional_keys(backend: str, phase_mode: str) -> tuple[str, ...]:
        """Return every optional entity key rendered on the Inverter form so cleared fields stay cleared."""
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_BATTERY_CHARGE_POWER,
            CONF_BATTERY_DISCHARGE_POWER,
            CONF_BATTERY_TEMP,
            CONF_BATTERY_VOLTAGE_ENTITY,
            CONF_BMS_CHARGE_LIMIT_ENTITY,
            CONF_BMS_DISCHARGE_LIMIT_ENTITY,
            CONF_PV_POWER,
            CONF_PV_DAILY,
            CONF_GRID_SWITCH_POSITION,
            CONF_GRID_OUTAGE_SENSOR,
            CONF_EXPORT_LIMIT_ENTITY,
            CONF_INVERTER_OFFGRID_LIMIT_KW,
        ]
        if phase_mode == PHASE_THREE:
            keys.extend(_REQUIRED_THREE_PHASE_KEYS)
        else:
            keys.extend((CONF_GRID_POWER, CONF_GRID_IMPORT_POWER, CONF_GRID_EXPORT_POWER, CONF_HOME_POWER))
        if backend == INVERTER_BACKEND_VICTRON_GX:
            keys.extend(_REQUIRED_GX_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_MODBUS:
            keys.append(CONF_MIN_SOC_ENTITY)
        elif backend == INVERTER_BACKEND_SOLAX_MODBUS:
            keys.extend(_SOLAX_OPTIONAL_CONTROL_KEYS)
        elif backend in (INVERTER_BACKEND_SOLIS, INVERTER_BACKEND_GROWATT):
            keys.extend(_SOLIS_GROWATT_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_SOFAR:
            keys.extend(_SOFAR_OPTIONAL_CONTROL_KEYS)
        elif backend in SUNSYNK_DEYE_BACKENDS:
            keys.extend(_SUNSYNK_DEYE_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_GOODWE:
            keys.extend(_GOODWE_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_ANKER_SOLIX:
            keys.extend(_ANKER_SOLIX_OPTIONAL_CONTROL_KEYS)
        elif backend in WHOLE_HOME_HYBRID_BACKENDS:
            keys.extend(_WHOLE_HOME_HYBRID_OPTIONAL_CONTROL_KEYS)
        elif backend in PLUGIN_BATTERY_BACKENDS:
            keys.extend(_PLUGIN_BATTERY_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_SIGENERGY:
            keys.extend(_SIGEN_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_SOLAREDGE:
            keys.extend(_SOLAREDGE_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_GIVENERGY:
            keys.extend(_GIVENERGY_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_FOXESS:
            keys.extend(_FOXESS_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_LUXPOWER:
            keys.extend(_LUXPOWER_OPTIONAL_CONTROL_KEYS)
        elif backend == INVERTER_BACKEND_GENERIC:
            keys.extend(
                (
                    CONF_WORK_MODE_ENTITY,
                    CONF_MIN_SOC_ENTITY,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    CONF_FORCE_CHARGE_SWITCH_ENTITY,
                    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                    CONF_MODE_OPT_SELF_USE,
                    CONF_MODE_OPT_HOLD,
                    CONF_MODE_OPT_FORCE_CHARGE,
                    CONF_MODE_OPT_FORCE_DISCHARGE,
                )
            )
        return tuple(keys)

    async def async_step_inverter(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2: Unified Inverter, Battery, Solar, Grid & Control configuration."""
        errors: dict[str, str] = {}
        backend_id = str(self._data.get(CONF_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC)
        phase_mode = str(self._data.get(CONF_PHASE_MODE) or PHASE_SINGLE)

        if user_input is not None:
            self._data.update(user_input)
            # Explicitly clear any optional entity the user removed from the form so auto-detected controls never resurrect!
            for opt_key in self._visible_inverter_optional_keys(backend_id, phase_mode):
                if not user_input.get(opt_key):
                    self._data[opt_key] = None
            if CONF_INVERTER_OFFGRID_LIMIT_KW not in user_input:
                self._data.pop(CONF_INVERTER_OFFGRID_LIMIT_KW, None)
            errors = _validate_inverter_required_fields(
                self._data, backend_id, phase_mode, require_ac_rating=True
            )
            if not errors:
                return await self.async_step_tariffs()

        adapter_name = get_inverter_adapter(backend_id).display_name
        if self._inverter_detected_count > 0:
            status_msg = (
                f"Auto-detected {self._inverter_detected_count} entities for {adapter_name}. "
                "Review or adjust any entity below before continuing."
            )
        else:
            status_msg = (
                f"Map your battery, solar, grid, load, and control entities for {adapter_name}."
            )

        return self.async_show_form(
            step_id="inverter",
            data_schema=_unified_inverter_schema(self._data, is_options=False),
            description_placeholders={"detection_status": status_msg},
            errors=errors,
        )

    async def async_step_tariffs(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: UK tariff region/catalog, active account rate sensors, solar & smart slots."""
        if user_input is not None:
            prev_market = str(self._data.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
            prev_solar = str(self._data.get(CONF_SOLAR_FORECAST_BACKEND) or DEFAULT_SOLAR_FORECAST_BACKEND).strip().lower()
            prev_axle = bool(self._data.get(CONF_ENABLE_AXLE_VPP, False))
            prev_notify = bool(
                self._data.get(
                    CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
                )
            )
            prev_pairing = get_pairing(
                str(
                    self._data.get(CONF_ACTIVE_TARIFF_PAIRING)
                    or DEFAULT_ACTIVE_TARIFF_PAIRING
                )
            )
            prev_is_custom = prev_pairing.is_custom
            prev_is_octopus = prev_pairing.supplier == "Octopus Energy"
            clean = dict(user_input)
            postcode = str(clean.get(CONF_TARIFF_POSTCODE) or "").strip()
            if postcode:
                resolved = await async_resolve_postcode_to_dno(self.hass, postcode)
                if resolved:
                    clean[CONF_TARIFF_REGION] = resolved
            self._data.update(clean)
            if prev_market == MARKET_REGION_OFFGRID and str(clean.get(CONF_MARKET_REGION) or prev_market).strip().lower() == MARKET_REGION_OFFGRID:
                for og_opt in (CONF_GEN_START_SWITCH, CONF_GEN_POWER_ENTITY, CONF_SOLCAST_TODAY, CONF_SOLCAST_TOMORROW):
                    if not clean.get(og_opt):
                        self._data[og_opt] = None
                if str(self._data.get(CONF_GEN_CONTROL_METHOD) or "") == GEN_CTRL_ADVISORY:
                    self._data[CONF_GEN_START_SWITCH] = None

            new_solar = str(self._data.get(CONF_SOLAR_FORECAST_BACKEND) or DEFAULT_SOLAR_FORECAST_BACKEND).strip().lower()
            if new_solar != prev_solar:
                for k, v in discover_solar_entities(self.hass, new_solar).items():
                    if not self._data.get(k):
                        self._data[k] = v
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(self._data, is_options=False, hass=self.hass),
                    description_placeholders={
                        "octopus_hint": (
                            "Switched solar forecast provider to Solcast (recommended — full P10/P50/P90 bands & 2-way shading sync)."
                            if new_solar == SOLAR_BACKEND_SOLCAST
                            else f"Switched solar forecast provider ({new_solar}). Note: P10/P90 confidence bands & API dampening write are unavailable on non-Solcast feeds; local 24h shading damping stays active and Clear-Day PV Drop alerts use a stricter ≥55% threshold."
                        )
                    },
                )
            new_market = str(self._data.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
            if new_market != prev_market:
                if new_market == MARKET_REGION_OFFGRID:
                    self._data[CONF_COMPARE_TARIFF_PAIRINGS] = []
                    for k, v in discover_victron_generator_entities(self.hass).items():
                        if not self._data.get(k):
                            self._data[k] = v
                elif new_market == MARKET_REGION_EU:
                    self._data[CONF_ACTIVE_TARIFF_PAIRING] = DEFAULT_EU_TARIFF_PAIRING
                    self._data[CONF_COMPARE_TARIFF_PAIRINGS] = []
                    for k, v in discover_eu_spot_entities(self.hass).items():
                        if not self._data.get(k):
                            self._data[k] = v
                else:
                    self._data[CONF_ACTIVE_TARIFF_PAIRING] = DEFAULT_ACTIVE_TARIFF_PAIRING
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(self._data, is_options=False, hass=self.hass),
                    description_placeholders={
                        "octopus_hint": (
                            "Switched to Off-Grid (Solar + Generator) mode — choose your visual scene (Home, Boat, or Campervan), generator start control, rated kW, and weekday/weekend favourable hours below."
                            if new_market == MARKET_REGION_OFFGRID
                            else (
                                "Switched to Europe / International Spot mode — map your Nord Pool, EPEX Spot, ENTSO-e, or Tibber sensor and optional VAT/DSO overlay below."
                                if new_market == MARKET_REGION_EU
                                else "Switched to United Kingdom mode — choose your DNO region and UK tariff pairing below."
                            )
                        )
                    },
                )
            new_pairing = get_pairing(
                str(
                    self._data.get(CONF_ACTIVE_TARIFF_PAIRING)
                    or (DEFAULT_EU_TARIFF_PAIRING if new_market == MARKET_REGION_EU else DEFAULT_ACTIVE_TARIFF_PAIRING)
                )
            )
            new_is_custom = new_pairing.is_custom
            new_is_octopus = new_pairing.supplier == "Octopus Energy"

            if not new_is_octopus:
                self._data.pop(CONF_POWER_DOWN_CALENDAR, None)
                self._data.pop(CONF_OCTOPLUS_POINTS_ENTITY, None)

            new_axle = bool(self._data.get(CONF_ENABLE_AXLE_VPP, False))
            new_notify = bool(
                self._data.get(
                    CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
                )
            )
            if (
                (new_is_custom and not prev_is_custom)
                or (new_axle != prev_axle)
                or (new_notify != prev_notify)
                or (new_is_octopus != prev_is_octopus)
            ):
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(self._data, is_options=False, hass=self.hass),
                    description_placeholders={
                        "octopus_hint": (
                            "Axle Energy VPP enabled — paste your Axle Home Assistant API token (or map an Axle Event entity) and choose Self-Dispatch vs Events Only below."
                            if new_axle and not prev_axle
                            else (
                                "Event reminder alerts enabled — select the specific phone(s), tablet(s), Notify entities, or HA Notifications Panel below."
                                if new_notify and not prev_notify
                                else "Updated tariff & grid flexibility fields below."
                            )
                        )
                    },
                )

            skip_tariff = bool(self._data.get(CONF_SKIP_TARIFF_SETUP, False)) and not bool(
                self._data.get(CONF_ENABLE_INVERTER_BATTERY, True)
            )
            if skip_tariff:
                self._data[CONF_SKIP_TARIFF_SETUP] = True
                self._data[CONF_TARIFF_CONFIGURED] = False
                for k in _CUSTOM_ONLY_TARIFF_KEYS:
                    self._data.pop(k, None)
                if self._data.get(CONF_ENABLE_HEAT_PUMP):
                    return await self.async_step_thermal()
                if self._data.get(CONF_ENABLE_EV):
                    return await self.async_step_ev()
                return self._create_gridiq_entry()

            self._data[CONF_SKIP_TARIFF_SETUP] = False
            self._data[CONF_TARIFF_CONFIGURED] = True
            if not new_is_custom:
                for k in _CUSTOM_ONLY_TARIFF_KEYS:
                    self._data.pop(k, None)

            if new_is_custom:
                return await self.async_step_offpeak_periods()
            if self._data.get(CONF_ENABLE_HEAT_PUMP):
                return await self.async_step_thermal()
            if self._data.get(CONF_ENABLE_EV):
                return await self.async_step_ev()
            return self._create_gridiq_entry()

        if (
            not self._data.get(CONF_ACTIVE_TARIFF_PAIRING)
            and has_edf_energy_integration(self.hass)
            and not has_octopus_energy_integration(self.hass)
        ):
            self._data[CONF_ACTIVE_TARIFF_PAIRING] = "edf_goelectric__export_12m"
        elif (
            not self._data.get(CONF_ACTIVE_TARIFF_PAIRING)
            and has_eon_next_integration(self.hass)
            and not has_octopus_energy_integration(self.hass)
            and not has_edf_energy_integration(self.hass)
        ):
            self._data[CONF_ACTIVE_TARIFF_PAIRING] = "eon_next_drive_smart__flex_export"

        active_pairing_obj = get_pairing(
            str(
                self._data.get(CONF_ACTIVE_TARIFF_PAIRING)
                or DEFAULT_ACTIVE_TARIFF_PAIRING
            )
        )
        active_is_custom = active_pairing_obj.is_custom
        preferred_sup = (
            active_pairing_obj.supplier
            if active_pairing_obj.supplier in ("Octopus Energy", "EDF Energy", "E.ON Next")
            else None
        )
        if self._octopus_detected_count == 0 and has_supplier_energy_integration(self.hass):
            sup_ents = discover_supplier_energy_entities(
                self.hass, preferred_supplier=preferred_sup
            )
            if CONF_STANDING_CHARGE_SENSOR not in sup_ents:
                sc_eid = _discover_standing_charge_entity(
                    self.hass, preferred_supplier=preferred_sup
                )
                if sc_eid:
                    sup_ents[CONF_STANDING_CHARGE_SENSOR] = sc_eid
            if not active_is_custom:
                for k in _CUSTOM_ONLY_TARIFF_KEYS:
                    sup_ents.pop(k, None)
            self._octopus_detected_count = len(sup_ents)
            for k, v in sup_ents.items():
                if not self._data.get(k):
                    self._data[k] = v

        octopus_hint = (
            f"Enter your UK postcode (or DNO region) and active tariff pairing — GridIQ fetches comparison tariffs from Kraken automatically. "
            f"Auto-detected {self._octopus_detected_count} account rate & smart-slot entities below for exact billing (e.g. Loyal/retention rates)."
            if self._octopus_detected_count > 0
            else "Enter your UK postcode (or DNO region), choose your active tariff pairing and comparison tariffs, and map any optional account rate or smart-slot sensors."
        )

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(self._data, is_options=False, hass=self.hass),
            description_placeholders={"octopus_hint": octopus_hint},
        )

    async def async_step_offpeak_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 4 (Custom Tariff Only): Manage manual off-peak periods."""
        if user_input is not None:
            action = user_input.get("period_action", "done")
            if action == "add":
                return await self.async_step_offpeak_add()
            if action == "remove" and self._offpeak_windows:
                return await self.async_step_offpeak_remove()
            self._data[CONF_OFFPEAK_WINDOWS] = [dict(w) for w in self._offpeak_windows]
            if self._data.get(CONF_ENABLE_HEAT_PUMP):
                return await self.async_step_thermal()
            if self._data.get(CONF_ENABLE_EV):
                return await self.async_step_ev()
            return self._create_gridiq_entry()

        if self._data.get(CONF_ENABLE_HEAT_PUMP):
            next_label = "Save periods & continue to Thermal setup"
        elif self._data.get(CONF_ENABLE_EV):
            next_label = "Save periods & continue to EV Charging setup"
        else:
            next_label = "Save periods & finish setup"

        return self.async_show_form(
            step_id="offpeak_periods",
            data_schema=_offpeak_manage_schema(self._offpeak_windows, next_label),
            description_placeholders={
                "periods": format_offpeak_windows_summary(self._offpeak_windows)
            },
        )

    async def async_step_offpeak_add(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Add a new off-peak charging window."""
        errors: dict[str, str] = {}
        if user_input is not None:
            start_s = normalize_hhmm(user_input.get("start"))
            end_s = normalize_hhmm(user_input.get("end"))
            days = list(user_input.get("days") or [])
            if start_s == end_s:
                errors["base"] = "invalid_time_range"
            elif not days:
                errors["days"] = "no_days_selected"
            else:
                self._offpeak_windows.append(
                    {"start": start_s, "end": end_s, "days": days}
                )
                return await self.async_step_offpeak_periods()

        return self.async_show_form(
            step_id="offpeak_add",
            data_schema=_offpeak_add_schema(),
            errors=errors,
        )

    async def async_step_offpeak_remove(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Remove an existing off-peak charging window."""
        if not self._offpeak_windows:
            return await self.async_step_offpeak_periods()

        if user_input is not None:
            try:
                idx = int(user_input.get("period_index", -1))
                if 0 <= idx < len(self._offpeak_windows):
                    self._offpeak_windows.pop(idx)
            except (ValueError, TypeError):
                pass
            return await self.async_step_offpeak_periods()

        return self.async_show_form(
            step_id="offpeak_remove",
            data_schema=_offpeak_remove_schema(self._offpeak_windows),
        )

    async def async_step_thermal(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 5 (Conditional): Heat pump adapter, performance profile & thermal sensors."""
        if user_input is not None:
            prev_backend = str(
                self._data.get(CONF_HEATPUMP_BACKEND)
                or detect_default_heatpump_adapter_id(self.hass)
            )
            new_backend = str(user_input.get(CONF_HEATPUMP_BACKEND, prev_backend))
            rediscover_hp = bool(
                user_input.get("rediscover_heatpump", False)
                or user_input.get(CONF_VAILLANT_EBUSD_AUTODETECT, False)
            )
            prev_mfr = str(
                self._data.get(CONF_HEATPUMP_MANUFACTURER)
                or get_manufacturer_for_model(self._data.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
            )
            new_mfr = str(user_input.get(CONF_HEATPUMP_MANUFACTURER) or prev_mfr)
            cleaned_input = {
                k: v
                for k, v in user_input.items()
                if k not in ("rediscover_heatpump", CONF_VAILLANT_EBUSD_AUTODETECT)
            }
            self._data.update(cleaned_input)
            if new_mfr != prev_mfr:
                mfr_models = get_models_for_manufacturer(new_mfr)
                if self._data.get(CONF_HEATPUMP_MODEL) not in mfr_models:
                    self._data[CONF_HEATPUMP_MODEL] = mfr_models[0]
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(self._data, is_options=False),
                    description_placeholders={
                        "thermal_hint": f"Filtered Heat Pump Model list to {new_mfr} ({len(mfr_models)} model(s)). Pick your model and click Submit."
                    },
                )

            if rediscover_hp:
                found = get_heatpump_adapter(new_backend).discover(self.hass)
                self._data.update(found)
                self._hp_detected_count = len(found)
                mode_lbl = get_heatpump_adapter(new_backend).display_name
                hint = (
                    f"Auto-detected {len(found)} heat pump & diverter entity/entities for {mode_lbl}."
                    if found
                    else f"No matching heat pump or diverter entities were found automatically for {mode_lbl}."
                )
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(self._data, is_options=False),
                    description_placeholders={"thermal_hint": hint},
                )

            if new_backend != prev_backend:
                found = get_heatpump_adapter(new_backend).discover(self.hass)
                for k, v in found.items():
                    if not self._data.get(k):
                        self._data[k] = v
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(self._data, is_options=False),
                    description_placeholders={
                        "thermal_hint": f"Updated fields for {get_heatpump_adapter(new_backend).display_name}."
                    },
                )

            if self._data.get(CONF_ENABLE_EV):
                return await self.async_step_ev()
            return self._create_gridiq_entry()

        if self._hp_detected_count == 0:
            default_hp = str(
                self._data.get(CONF_HEATPUMP_BACKEND)
                or detect_default_heatpump_adapter_id(self.hass)
            )
            self._data.setdefault(CONF_HEATPUMP_BACKEND, default_hp)
            found = get_heatpump_adapter(default_hp).discover(self.hass)
            self._hp_detected_count = len(found)
            for k, v in found.items():
                if not self._data.get(k):
                    self._data[k] = v

        thermal_hint = (
            f"Auto-detected {self._hp_detected_count} heat pump / thermal entities for "
            f"{get_heatpump_adapter(self._data.get(CONF_HEATPUMP_BACKEND)).display_name}."
            if self._hp_detected_count > 0
            else "Select your heat pump control backend, performance profile, and thermal telemetry entities."
        )

        return self.async_show_form(
            step_id="thermal",
            data_schema=_thermal_schema(self._data, is_options=False),
            description_placeholders={"thermal_hint": thermal_hint},
        )

    async def async_step_ev(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 6 (Conditional): EV Charger & Vehicle Make Profiles."""
        if user_input is not None:
            prev_charger = str(
                self._data.get(CONF_EV_CHARGER_BACKEND)
                or detect_default_charger_adapter_id(self.hass)
            )
            new_charger = str(user_input.get(CONF_EV_CHARGER_BACKEND, prev_charger))
            prev_ev_phase = str(
                self._data.get(
                    CONF_EV_PHASE_MODE, self._data.get(CONF_PHASE_MODE, PHASE_THREE)
                )
            )
            new_ev_phase = str(user_input.get(CONF_EV_PHASE_MODE, prev_ev_phase))
            prev_ev1_make = _resolve_slot_vehicle_adapter_id(self._data, 1, self.hass)
            new_ev1_make = str(user_input.get(CONF_EV1_ADAPTER, prev_ev1_make))
            prev_ev2_make = _resolve_slot_vehicle_adapter_id(self._data, 2, self.hass)
            new_ev2_make = str(user_input.get(CONF_EV2_ADAPTER, prev_ev2_make))

            clean = dict(user_input)
            for amp_key in (CONF_EV1_MAX_AMPS, CONF_EV2_MAX_AMPS, CONF_EV_MODBUS_SLAVE_ID):
                if clean.get(amp_key) is not None:
                    clean[amp_key] = int(clean[amp_key])
            add_another = bool(clean.pop("add_another_ev", False))
            self._data.update(clean)

            if (
                new_charger != prev_charger
                or new_ev_phase != prev_ev_phase
                or new_ev1_make != prev_ev1_make
                or new_ev2_make != prev_ev2_make
            ):
                if new_charger != prev_charger:
                    for k, v in discover_charger_entities(self.hass, new_charger).items():
                        if not self._data.get(k):
                            self._data[k] = v
                if new_ev1_make != prev_ev1_make:
                    found1 = discover_vehicle_entities_for_adapter(self.hass, new_ev1_make)
                    if found1:
                        _apply_vehicle_profile_to_slot(
                            self._data, found1[0], 1, overwrite=False
                        )
                if new_ev2_make != prev_ev2_make:
                    found2 = discover_vehicle_entities_for_adapter(self.hass, new_ev2_make)
                    if found2:
                        pick = found2[1] if len(found2) > 1 else found2[0]
                        _apply_vehicle_profile_to_slot(
                            self._data, pick, 2, overwrite=False
                        )
                return self.async_show_form(
                    step_id="ev",
                    data_schema=_ev_schema(self._data, is_options=False, hass=self.hass),
                    description_placeholders={
                        "ev_hint": "Updated fields for your selected EV charger and vehicle make."
                    },
                )

            if add_another:
                return await self.async_step_ev_extra()
            return self._create_gridiq_entry()

        if self._ev_detected_count == 0:
            default_charger = str(
                self._data.get(CONF_EV_CHARGER_BACKEND)
                or detect_default_charger_adapter_id(self.hass)
            )
            self._data.setdefault(CONF_EV_CHARGER_BACKEND, default_charger)
            charger_found = discover_charger_entities(self.hass, default_charger)
            veh_found = discover_ev_vehicles(self.hass)
            merged_found = {**charger_found, **veh_found}
            self._ev_detected_count = len(merged_found)
            for k, v in merged_found.items():
                if not self._data.get(k):
                    self._data[k] = v

        ev_hint = (
            f"Auto-detected {self._ev_detected_count} EV charger & vehicle entities. "
            "Confirm your charger wiring position (AC-Out vs AC-In) and connected vehicle profiles below."
            if self._ev_detected_count > 0
            else "Select your EV charger, wiring position, and connected vehicle make(s) below."
        )

        return self.async_show_form(
            step_id="ev",
            data_schema=_ev_schema(self._data, is_options=False, hass=self.hass),
            description_placeholders={"ev_hint": ev_hint},
        )

    async def async_step_ev_extra(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Optional extra EV vehicle profile (EV3, EV4, ...)."""
        extras = list(self._data.get(CONF_EV_EXTRA_VEHICLES) or [])
        slot_num = 3 + len(extras)
        if user_input is not None:
            add_more = bool(user_input.get("add_another_ev", False))
            name = str(user_input.get(CONF_VEHICLE_NAME) or "").strip()
            plug = user_input.get(CONF_VEHICLE_PLUGGED_ENTITY)
            soc = user_input.get(CONF_VEHICLE_SOC_ENTITY)
            trk = user_input.get(CONF_VEHICLE_TRACKER_ENTITY)
            if any((name, plug, soc, trk)):
                extras.append(
                    {
                        "id": f"ev{slot_num}",
                        "adapter": user_input.get(CONF_VEHICLE_ADAPTER) or VEHICLE_ADAPTER_GENERIC,
                        "name": name or f"Vehicle {slot_num}",
                        "control": str(user_input.get(CONF_VEHICLE_CONTROL) or EV_CONTROL_GRIDIQ),
                        "plugged_entity": plug,
                        "soc_entity": soc,
                        "tracker_entity": trk,
                        "wake_entity": user_input.get(CONF_VEHICLE_WAKE_ENTITY),
                        "refresh_entity": user_input.get(CONF_VEHICLE_REFRESH_ENTITY),
                        "max_amps": int(user_input.get(CONF_VEHICLE_MAX_AMPS) or 32),
                    }
                )
                self._data[CONF_EV_EXTRA_VEHICLES] = extras
            if add_more:
                return await self.async_step_ev_extra()
            return self._create_gridiq_entry()

        return self.async_show_form(
            step_id="ev_extra",
            data_schema=_ev_extra_schema(slot_num, hass=self.hass),
            description_placeholders={"slot_num": str(slot_num)},
        )

    def _create_gridiq_entry(self) -> FlowResult:
        self._data.setdefault(CONF_START_IN_SHADOW_MODE, True)
        return self.async_create_entry(title="GridIQ Energy Controller", data=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> GridIQOptionsFlowHandler:
        return GridIQOptionsFlowHandler()


class GridIQOptionsFlowHandler(config_entries.OptionsFlow):
    """Button-driven configuration hub for GridIQ."""

    def __init__(self) -> None:
        self._updated: dict[str, Any] = {}
        self._offpeak_windows: list[dict[str, Any]] | None = None

    def _current_config(self) -> dict[str, Any]:
        merged = {**self.config_entry.data, **self.config_entry.options}
        # Mirror live dashboard PhaseAssist slider values into Options Flow defaults when not yet edited here
        hass = getattr(self, "hass", None)
        if hass is not None:
            coord = (hass.data.get(DOMAIN) or {}).get(self.config_entry.entry_id)
            controls = getattr(coord, "controls", None)
            if isinstance(controls, dict):
                persisted_ctrls = (
                    (getattr(coord, "storage", None).data or {}).get("persisted_controls") or {}
                    if getattr(coord, "storage", None) is not None
                    else {}
                )
                for ctrl_k, conf_k in (
                    ("main_fuse_amps", CONF_MAIN_FUSE_AMPS),
                    ("phase_assist_margin_pct", CONF_PHASE_ASSIST_MARGIN_PCT),
                    ("inverter_passthrough_amps", CONF_INVERTER_PASSTHROUGH_AMPS),
                    ("inverter_offgrid_limit_kw", CONF_INVERTER_OFFGRID_LIMIT_KW),
                ):
                    if conf_k == CONF_INVERTER_OFFGRID_LIMIT_KW:
                        if conf_k not in merged and ctrl_k not in persisted_ctrls:
                            continue
                    if ctrl_k in controls and controls[ctrl_k] is not None:
                        merged[conf_k] = float(controls[ctrl_k])
        merged.update(self._updated)
        return merged

    def _ensure_offpeak_loaded(self) -> list[dict[str, Any]]:
        if self._offpeak_windows is None:
            current = self._current_config()
            self._offpeak_windows = normalize_offpeak_windows(
                current.get(CONF_OFFPEAK_WINDOWS)
            )
        return self._offpeak_windows

    def _store_step(
        self, user_input: dict[str, Any], optional_keys: tuple[str, ...]
    ) -> None:
        """Merge submitted values and explicitly clear removed optional entities."""
        clean_input = dict(user_input)
        for transient in _TRANSIENT_KEYS:
            clean_input.pop(transient, None)
        self._updated.update(clean_input)
        for key in optional_keys:
            if not clean_input.get(key):
                self._updated[key] = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Top-level configuration hub menu (native clickable buttons)."""
        active_pid = str(
            self._current_config().get(CONF_ACTIVE_TARIFF_PAIRING)
            or DEFAULT_ACTIVE_TARIFF_PAIRING
        )
        menu_options = ["inverter"]
        if bool(self._current_config().get(CONF_ENABLE_INVERTER_BATTERY, True)):
            menu_options.append("secondary_battery")
        menu_options.append("tariffs")
        if get_pairing(active_pid).is_custom:
            menu_options.append("offpeak_periods")
        if bool(self._current_config().get(CONF_ENABLE_SOLAR_PV, True)):
            menu_options.append("pv_strings")
        menu_options.extend(["thermal", "ev"])
        if bool(self._current_config().get(CONF_ENABLE_EV, False)):
            menu_options.append("wallboxes")
        menu_options.extend(["smart_loads", "health_alerts", "ai_assist"])
        if self._updated:
            menu_options.append("save_and_close")

        return self.async_show_menu(
            step_id="init",
            menu_options=menu_options,
        )

    async def async_step_section_saved(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Post-submit button menu: return to main menu or save & close."""
        return self.async_show_menu(
            step_id="section_saved",
            menu_options=["init", "save_and_close"],
        )

    async def async_step_save_and_close(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Commit staged multi-page option changes without overwriting untouched sections."""
        merged_options = {**self.config_entry.options, **self._updated}
        return self.async_create_entry(title="", data=merged_options)

    async def async_step_inverter(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Unified Inverter, Battery, Solar, Grid & Controls page."""
        current = self._current_config()
        errors: dict[str, str] = {}

        if user_input is not None:
            prev_adapter = resolve_inverter_adapter(current)
            prev_backend = str(current.get(CONF_INVERTER_BACKEND) or prev_adapter.adapter_id)
            new_backend = str(user_input.get(CONF_INVERTER_BACKEND, prev_backend))
            prev_phase = str(current.get(CONF_PHASE_MODE, PHASE_SINGLE))
            new_phase = str(user_input.get(CONF_PHASE_MODE, prev_phase))
            rediscover = bool(user_input.get("rediscover_inverter", False))

            visible_optional: list[str] = [
                CONF_BATTERY_SOC,
                CONF_BATTERY_POWER,
                CONF_BATTERY_CHARGE_POWER,
                CONF_BATTERY_DISCHARGE_POWER,
                CONF_BATTERY_TEMP,
                CONF_BATTERY_VOLTAGE_ENTITY,
                CONF_BMS_CHARGE_LIMIT_ENTITY,
                CONF_BMS_DISCHARGE_LIMIT_ENTITY,
                CONF_PV_POWER,
                CONF_PV_DAILY,
                CONF_GRID_SWITCH_POSITION,
                CONF_GRID_OUTAGE_SENSOR,
                CONF_EXPORT_LIMIT_ENTITY,
                CONF_INVERTER_OFFGRID_LIMIT_KW,
            ]
            if prev_phase == PHASE_THREE:
                visible_optional.extend(_REQUIRED_THREE_PHASE_KEYS)
            else:
                visible_optional.extend(
                    (
                        CONF_GRID_POWER,
                        CONF_GRID_IMPORT_POWER,
                        CONF_GRID_EXPORT_POWER,
                        CONF_HOME_POWER,
                    )
                )

            if prev_backend == INVERTER_BACKEND_VICTRON_GX:
                visible_optional.extend(_REQUIRED_GX_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_MODBUS:
                visible_optional.append(CONF_MIN_SOC_ENTITY)
            elif prev_backend == INVERTER_BACKEND_SOLAX_MODBUS:
                visible_optional.extend(_SOLAX_OPTIONAL_CONTROL_KEYS)
            elif prev_backend in (INVERTER_BACKEND_SOLIS, INVERTER_BACKEND_GROWATT):
                visible_optional.extend(_SOLIS_GROWATT_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_SOFAR:
                visible_optional.extend(_SOFAR_OPTIONAL_CONTROL_KEYS)
            elif prev_backend in SUNSYNK_DEYE_BACKENDS:
                visible_optional.extend(_SUNSYNK_DEYE_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_GOODWE:
                visible_optional.extend(_GOODWE_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_ANKER_SOLIX:
                visible_optional.extend(_ANKER_SOLIX_OPTIONAL_CONTROL_KEYS)
            elif prev_backend in WHOLE_HOME_HYBRID_BACKENDS:
                visible_optional.extend(_WHOLE_HOME_HYBRID_OPTIONAL_CONTROL_KEYS)
            elif prev_backend in PLUGIN_BATTERY_BACKENDS:
                visible_optional.extend(_PLUGIN_BATTERY_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_SIGENERGY:
                visible_optional.extend(_SIGEN_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_SOLAREDGE:
                visible_optional.extend(_SOLAREDGE_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_GIVENERGY:
                visible_optional.extend(_GIVENERGY_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_FOXESS:
                visible_optional.extend(_FOXESS_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_LUXPOWER:
                visible_optional.extend(_LUXPOWER_OPTIONAL_CONTROL_KEYS)
            elif prev_backend == INVERTER_BACKEND_GENERIC:
                visible_optional.extend(
                    (
                        CONF_WORK_MODE_ENTITY,
                        CONF_MIN_SOC_ENTITY,
                        CONF_CHARGE_POWER_LIMIT_ENTITY,
                        CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                        CONF_FORCE_CHARGE_SWITCH_ENTITY,
                        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                        CONF_MODE_OPT_SELF_USE,
                        CONF_MODE_OPT_HOLD,
                        CONF_MODE_OPT_FORCE_CHARGE,
                        CONF_MODE_OPT_FORCE_DISCHARGE,
                    )
                )

            self._store_step(user_input, tuple(visible_optional))

            # Drop orphaned opposite-topology grid/load mappings so diagnostics & telemetry never see stale sensors
            if new_phase == PHASE_THREE:
                for stale_key in (
                    CONF_GRID_POWER,
                    CONF_GRID_IMPORT_POWER,
                    CONF_GRID_EXPORT_POWER,
                    CONF_HOME_POWER,
                ):
                    self._updated[stale_key] = None
            elif prev_phase == PHASE_THREE and new_phase != PHASE_THREE:
                for stale_key in _REQUIRED_THREE_PHASE_KEYS:
                    self._updated[stale_key] = None

            self._updated[CONF_GRID_IMPORT_DAILY] = None
            self._updated[CONF_GRID_EXPORT_DAILY] = None

            if rediscover:
                discovered = discover_inverter_entities(
                    self.hass,
                    new_backend,
                    off_grid_idle_enabled=bool(
                        user_input.get(CONF_ENABLE_OFF_GRID_IDLE, current.get(CONF_ENABLE_OFF_GRID_IDLE, False))
                    ),
                )
                self._updated.update(discovered)
                return self.async_show_form(
                    step_id="inverter",
                    data_schema=_unified_inverter_schema(
                        self._current_config(), is_options=True
                    ),
                )

            if new_backend != prev_backend or new_phase != prev_phase:
                discovered = discover_inverter_entities(
                    self.hass,
                    new_backend,
                    off_grid_idle_enabled=bool(
                        user_input.get(CONF_ENABLE_OFF_GRID_IDLE, current.get(CONF_ENABLE_OFF_GRID_IDLE, False))
                    ),
                )
                merged_pre = self._current_config()
                for k, v in discovered.items():
                    if k not in merged_pre or merged_pre.get(k) in (None, ""):
                        self._updated[k] = v
                return self.async_show_form(
                    step_id="inverter",
                    data_schema=_unified_inverter_schema(
                        self._current_config(), is_options=True
                    ),
                )

            merged = self._current_config()
            errors = _validate_inverter_required_fields(
                merged, new_backend, new_phase, require_ac_rating=True
            )

            if not errors:
                return await self.async_step_section_saved()

            current = merged

        # Auto-suggest discovered Grid Outage / Backup sensor ONLY on grid-tied installs where user has not cleared it
        form_defaults = dict(current)
        is_offgrid_existing = str(form_defaults.get(CONF_MARKET_REGION) or "").strip().lower() == MARKET_REGION_OFFGRID
        outage_explicitly_cleared = (
            CONF_GRID_OUTAGE_SENSOR in self._updated
            or (CONF_GRID_OUTAGE_SENSOR in self.config_entry.options and not self.config_entry.options.get(CONF_GRID_OUTAGE_SENSOR))
            or (CONF_GRID_OUTAGE_SENSOR in self.config_entry.data and self.config_entry.data.get(CONF_GRID_OUTAGE_SENSOR) is None)
        )
        if not is_offgrid_existing and not form_defaults.get(CONF_GRID_OUTAGE_SENSOR) and not outage_explicitly_cleared:
            from .engines.grid_outage import discover_grid_outage_sensor

            cur_backend = str(
                form_defaults.get(CONF_INVERTER_BACKEND)
                or resolve_inverter_adapter(form_defaults).adapter_id
            )
            suggested_outage = discover_grid_outage_sensor(
                self.hass,
                cur_backend,
                off_grid_idle_enabled=bool(form_defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False)),
            )
            if suggested_outage:
                form_defaults[CONF_GRID_OUTAGE_SENSOR] = suggested_outage

        return self.async_show_form(
            step_id="inverter",
            data_schema=_unified_inverter_schema(form_defaults, is_options=True),
            errors=errors,
        )

    async def async_step_tariffs(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Multi-supplier tariffs, UK postcode/DNO region, account rate sensors & forecasts."""
        current = self._current_config()
        if user_input is not None:
            rediscover_octo = bool(user_input.get("rediscover_supplier", False))
            prev_market = str(current.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
            prev_solar = str(current.get(CONF_SOLAR_FORECAST_BACKEND) or DEFAULT_SOLAR_FORECAST_BACKEND).strip().lower()
            new_solar = str(user_input.get(CONF_SOLAR_FORECAST_BACKEND) or prev_solar).strip().lower()
            new_market = str(user_input.get(CONF_MARKET_REGION) or prev_market).strip().lower()
            prev_postcode = str(current.get(CONF_TARIFF_POSTCODE) or "").strip()
            new_postcode = str(user_input.get(CONF_TARIFF_POSTCODE) or "").strip()
            prev_axle = bool(current.get(CONF_ENABLE_AXLE_VPP, False))
            new_axle = bool(user_input.get(CONF_ENABLE_AXLE_VPP, False))
            prev_notify = bool(
                current.get(
                    CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
                )
            )
            new_notify = bool(
                user_input.get(
                    CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
                )
            )
            prev_pairing = get_pairing(
                str(
                    current.get(CONF_ACTIVE_TARIFF_PAIRING)
                    or DEFAULT_ACTIVE_TARIFF_PAIRING
                )
            )
            new_pairing = get_pairing(
                str(
                    user_input.get(CONF_ACTIVE_TARIFF_PAIRING)
                    or DEFAULT_ACTIVE_TARIFF_PAIRING
                )
            )
            prev_is_custom = prev_pairing.is_custom
            new_is_custom = new_pairing.is_custom
            prev_is_octopus = prev_pairing.supplier == "Octopus Energy"
            new_is_octopus = new_pairing.supplier == "Octopus Energy"

            visible_optional: list[str] = [
                CONF_TARIFF_POSTCODE,
                CONF_SOLCAST_TODAY,
                CONF_SOLCAST_TOMORROW,
                CONF_IMPORT_RATE_SENSOR,
                CONF_EXPORT_RATE_SENSOR,
                CONF_STANDING_CHARGE_SENSOR,
                CONF_SMART_SLOT_SENSOR,
                CONF_FREE_ENERGY_CALENDAR,
                CONF_ACTUAL_SPEND_TODAY,
                CONF_ACTUAL_REBATE_TODAY,
                CONF_NET_COST_TODAY,
            ]
            if prev_is_custom:
                visible_optional.extend(_CUSTOM_ONLY_TARIFF_KEYS)
            if prev_is_octopus:
                visible_optional.extend((CONF_POWER_DOWN_CALENDAR, CONF_OCTOPLUS_POINTS_ENTITY))
            if prev_market == MARKET_REGION_OFFGRID:
                visible_optional = [
                    CONF_GEN_START_SWITCH,
                    CONF_GEN_POWER_ENTITY,
                    CONF_SOLCAST_TODAY,
                    CONF_SOLCAST_TOMORROW,
                ]
            if prev_market == MARKET_REGION_EU:
                visible_optional.extend((CONF_EU_DSO_HOURLY_FEES, CONF_REFERENCE_FLAT_RATE))
            if prev_axle:
                visible_optional.extend((CONF_AXLE_API_TOKEN, CONF_AXLE_EVENT_ENTITY))

            self._store_step(user_input, tuple(visible_optional))
            if str(user_input.get(CONF_GEN_CONTROL_METHOD) or "") == GEN_CTRL_ADVISORY:
                self._updated[CONF_GEN_START_SWITCH] = None
            self._updated[CONF_COMPARE_TARIFF_PAIRINGS] = list(
                user_input.get(CONF_COMPARE_TARIFF_PAIRINGS, [])
            )
            if CONF_FLEX_NOTIFY_TARGETS in user_input:
                self._updated[CONF_FLEX_NOTIFY_TARGETS] = list(
                    user_input.get(CONF_FLEX_NOTIFY_TARGETS) or []
                )
            if CONF_SOLAR_FORECAST_ENTITIES in user_input:
                self._updated[CONF_SOLAR_FORECAST_ENTITIES] = list(
                    user_input.get(CONF_SOLAR_FORECAST_ENTITIES) or []
                )
            if CONF_FORECAST_SOLAR_ENTRY_IDS in user_input:
                self._updated[CONF_FORECAST_SOLAR_ENTRY_IDS] = list(
                    user_input.get(CONF_FORECAST_SOLAR_ENTRY_IDS) or []
                )

            opt_skip_tariff = bool(
                user_input.get(CONF_SKIP_TARIFF_SETUP, False)
            ) and not bool(self._current_config().get(CONF_ENABLE_INVERTER_BATTERY, True))
            self._updated[CONF_SKIP_TARIFF_SETUP] = opt_skip_tariff
            self._updated[CONF_TARIFF_CONFIGURED] = not opt_skip_tariff
            if opt_skip_tariff or not new_is_custom:
                for k in _CUSTOM_ONLY_TARIFF_KEYS:
                    self._updated[k] = None
            if not new_is_octopus:
                self._updated[CONF_POWER_DOWN_CALENDAR] = None
                self._updated[CONF_OCTOPLUS_POINTS_ENTITY] = None

            if new_postcode and (new_postcode != prev_postcode or rediscover_octo):
                resolved_dno = await async_resolve_postcode_to_dno(
                    self.hass, new_postcode
                )
                if resolved_dno:
                    self._updated[CONF_TARIFF_REGION] = resolved_dno

            if new_solar != prev_solar:
                for k, v in discover_solar_entities(self.hass, new_solar).items():
                    if not self._current_config().get(k):
                        self._updated[k] = v
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            if new_market != prev_market:
                if new_market == MARKET_REGION_OFFGRID:
                    self._updated[CONF_COMPARE_TARIFF_PAIRINGS] = []
                    for k, v in discover_victron_generator_entities(self.hass).items():
                        if not self._current_config().get(k):
                            self._updated[k] = v
                elif new_market == MARKET_REGION_EU:
                    self._updated[CONF_ACTIVE_TARIFF_PAIRING] = DEFAULT_EU_TARIFF_PAIRING
                    self._updated[CONF_COMPARE_TARIFF_PAIRINGS] = []
                    for k, v in discover_eu_spot_entities(self.hass).items():
                        if not self._current_config().get(k):
                            self._updated[k] = v
                else:
                    self._updated[CONF_ACTIVE_TARIFF_PAIRING] = DEFAULT_ACTIVE_TARIFF_PAIRING
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            if rediscover_octo and new_market == MARKET_REGION_EU:
                eu_ents = discover_eu_spot_entities(self.hass)
                self._updated.update(eu_ents)
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            if rediscover_octo:
                pref_sup = (
                    new_pairing.supplier
                    if new_pairing.supplier in ("Octopus Energy", "EDF Energy", "E.ON Next")
                    else None
                )
                sup_ents = discover_supplier_energy_entities(
                    self.hass, preferred_supplier=pref_sup
                )
                if CONF_STANDING_CHARGE_SENSOR not in sup_ents:
                    sc_eid = _discover_standing_charge_entity(
                        self.hass, preferred_supplier=pref_sup
                    )
                    if sc_eid:
                        sup_ents[CONF_STANDING_CHARGE_SENSOR] = sc_eid
                if not new_is_custom:
                    for k in _CUSTOM_ONLY_TARIFF_KEYS:
                        sup_ents.pop(k, None)
                self._updated.update(sup_ents)
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            if (
                new_is_custom != prev_is_custom
                or new_axle != prev_axle
                or new_notify != prev_notify
                or new_pairing.supplier != prev_pairing.supplier
            ):
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(current, is_options=True, hass=self.hass),
        )

    async def async_step_offpeak_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage manual off-peak charging windows (Custom Tariff only)."""
        windows = self._ensure_offpeak_loaded()
        if user_input is not None:
            action = user_input.get("period_action", "done")
            if action == "add":
                return await self.async_step_offpeak_add()
            if action == "remove" and windows:
                return await self.async_step_offpeak_remove()

            self._updated[CONF_OFFPEAK_WINDOWS] = [dict(w) for w in windows]
            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="offpeak_periods",
            data_schema=_offpeak_manage_schema(windows, "Save off-peak periods"),
            description_placeholders={
                "periods": format_offpeak_windows_summary(windows)
            },
        )

    async def async_step_offpeak_add(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Add a new off-peak charging window."""
        windows = self._ensure_offpeak_loaded()
        errors: dict[str, str] = {}
        if user_input is not None:
            start_s = normalize_hhmm(user_input.get("start"))
            end_s = normalize_hhmm(user_input.get("end"))
            days = list(user_input.get("days") or [])
            if start_s == end_s:
                errors["base"] = "invalid_time_range"
            elif not days:
                errors["days"] = "no_days_selected"
            else:
                windows.append({"start": start_s, "end": end_s, "days": days})
                return await self.async_step_offpeak_periods()

        return self.async_show_form(
            step_id="offpeak_add",
            data_schema=_offpeak_add_schema(),
            errors=errors,
        )

    async def async_step_offpeak_remove(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Remove an existing off-peak charging window."""
        windows = self._ensure_offpeak_loaded()
        if not windows:
            return await self.async_step_offpeak_periods()

        if user_input is not None:
            try:
                idx = int(user_input.get("period_index", -1))
                if 0 <= idx < len(windows):
                    windows.pop(idx)
            except (ValueError, TypeError):
                pass
            return await self.async_step_offpeak_periods()

        return self.async_show_form(
            step_id="offpeak_remove",
            data_schema=_offpeak_remove_schema(windows),
        )

    async def async_step_thermal(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Heat Pump adapter, performance profile, thermal telemetry, cooling & diverter."""
        current = self._current_config()
        if user_input is not None:
            prev_adapter = resolve_heatpump_adapter(current)
            prev_backend = str(
                current.get(CONF_HEATPUMP_BACKEND) or prev_adapter.adapter_id
            )
            new_backend = str(user_input.get(CONF_HEATPUMP_BACKEND, prev_backend))
            rediscover_hp = bool(
                user_input.get("rediscover_heatpump", False)
                or user_input.get(CONF_VAILLANT_EBUSD_AUTODETECT, False)
            )

            visible_optional: list[str] = [
                CONF_WEATHER_ENTITY,
                CONF_INDOOR_TEMP,
                CONF_OUTDOOR_TEMP,
                CONF_HEAT_PUMP_POWER,
                CONF_HP_THERMAL_POWER,
                CONF_HP_FLOW_TEMP,
                CONF_DHW_CYLINDER_TEMP,
                CONF_DIVERTER_POWER,
            ]
            if prev_backend == HEATPUMP_BACKEND_VAILLANT_EBUSD:
                visible_optional.extend(
                    (
                        CONF_EBUSD_PREFIX,
                        CONF_EBUSD_OPERATING_MODE_ENTITY,
                        CONF_EBUSD_ROOM_SETPOINT_ENTITY,
                        CONF_HP_FLOW_SETPOINT_ENTITY,
                        CONF_HP_HEATING_CURVE_ENTITY,
                    )
                )
            elif prev_backend == HEATPUMP_BACKEND_PANASONIC_HEISHAMON:
                visible_optional.extend(
                    (
                        CONF_HEISHAMON_PREFIX,
                        CONF_HP_FLOW_SETPOINT_ENTITY,
                        CONF_HP_WATER_HEATER_ENTITY,
                        CONF_HP_DHW_BOOST_ENTITY,
                    )
                )
            elif prev_backend == HEATPUMP_BACKEND_SAMSUNG_EHS:
                visible_optional.extend(
                    (
                        CONF_HP_CLIMATE_ENTITY,
                        CONF_HP_FLOW_SETPOINT_ENTITY,
                        CONF_HP_WATER_HEATER_ENTITY,
                        CONF_HP_DHW_BOOST_ENTITY,
                    )
                )
            elif prev_backend == HEATPUMP_BACKEND_SG_READY:
                visible_optional.extend(
                    (
                        CONF_SG_READY_SG1_SWITCH,
                        CONF_SG_READY_SG2_SWITCH,
                    )
                )
            elif prev_backend == HEATPUMP_BACKEND_GENERIC:
                visible_optional.extend(
                    (
                        CONF_HP_CLIMATE_ENTITY,
                        CONF_HP_FLOW_SETPOINT_ENTITY,
                        CONF_HP_HEATING_CURVE_ENTITY,
                        CONF_HP_WATER_HEATER_ENTITY,
                        CONF_HP_DHW_BOOST_ENTITY,
                    )
                )
            visible_optional.extend(_MONITOR_READONLY_TELEMETRY_KEYS)
            visible_optional.extend((CONF_DIVERTER_BOOST_ENTITY, CONF_DIVERTER_STATUS_ENTITY))

            prev_mfr = str(
                current.get(CONF_HEATPUMP_MANUFACTURER)
                or get_manufacturer_for_model(current.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
            )
            new_mfr = str(user_input.get(CONF_HEATPUMP_MANUFACTURER) or prev_mfr)
            self._store_step(user_input, tuple(visible_optional))
            if new_mfr != prev_mfr:
                mfr_models = get_models_for_manufacturer(new_mfr)
                if self._current_config().get(CONF_HEATPUMP_MODEL) not in mfr_models:
                    self._updated[CONF_HEATPUMP_MODEL] = mfr_models[0]
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(self._current_config(), is_options=True),
                )

            if rediscover_hp:
                found = get_heatpump_adapter(new_backend).discover(self.hass)
                self._updated.update(found)
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(
                        self._current_config(), is_options=True
                    ),
                )

            if new_backend != prev_backend:
                found = get_heatpump_adapter(new_backend).discover(self.hass)
                merged_pre = self._current_config()
                for k, v in found.items():
                    if not merged_pre.get(k):
                        self._updated[k] = v
                return self.async_show_form(
                    step_id="thermal",
                    data_schema=_thermal_schema(
                        self._current_config(), is_options=True
                    ),
                )

            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="thermal",
            data_schema=_thermal_schema(current, is_options=True),
        )

    async def async_step_ev(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """EVs (Vehicles & Fleet Profiles ONLY — Wallboxes configured in separate Wallboxes menu)."""
        current = self._current_config()
        if user_input is not None:
            prev_ev1_make = _resolve_slot_vehicle_adapter_id(current, 1, self.hass)
            new_ev1_make = str(user_input.get(CONF_EV1_ADAPTER, prev_ev1_make))
            prev_ev2_make = _resolve_slot_vehicle_adapter_id(current, 2, self.hass)
            new_ev2_make = str(user_input.get(CONF_EV2_ADAPTER, prev_ev2_make))
            rediscover_ev = bool(user_input.get("rediscover_ev", False))
            add_another_ev = bool(user_input.get("add_another_ev", False))
            clear_extra_evs = bool(user_input.get("clear_extra_evs", False))

            visible_optional: list[str] = [
                CONF_EV1_NAME,
                CONF_EV1_PLUGGED_ENTITY,
                CONF_EV1_SOC_ENTITY,
                CONF_EV1_TRACKER_ENTITY,
                CONF_EV1_WAKE_ENTITY,
                CONF_EV1_REFRESH_ENTITY,
                CONF_EV1_PLUGGED_STATES,
                CONF_EV1_UNPLUGGED_STATES,
                CONF_EV2_NAME,
                CONF_EV2_PLUGGED_ENTITY,
                CONF_EV2_SOC_ENTITY,
                CONF_EV2_TRACKER_ENTITY,
                CONF_EV2_WAKE_ENTITY,
                CONF_EV2_REFRESH_ENTITY,
                CONF_EV2_PLUGGED_STATES,
                CONF_EV2_UNPLUGGED_STATES,
            ]
            self._store_step(user_input, tuple(visible_optional))

            for int_key in (CONF_EV1_MAX_AMPS, CONF_EV2_MAX_AMPS):
                if self._updated.get(int_key) is not None:
                    self._updated[int_key] = int(self._updated[int_key])

            for prof_k, cap_k, name_k in (
                (CONF_EV1_PROFILE, CONF_EV1_CAPACITY_KWH, CONF_EV1_NAME),
                (CONF_EV2_PROFILE, CONF_EV2_CAPACITY_KWH, CONF_EV2_NAME),
            ):
                prev_prof = str(current.get(prof_k) or guess_ev_profile_id_from_name(current.get(name_k)) or EV_PROFILE_CUSTOM)
                new_prof = str(user_input.get(prof_k) or prev_prof)
                prev_cap = float(current.get(cap_k) or get_ev_profile(prev_prof).usable_kwh)
                new_cap_in = float(user_input.get(cap_k) or prev_cap)
                if new_prof != prev_prof and new_prof != EV_PROFILE_CUSTOM and abs(new_cap_in - prev_cap) < 0.05:
                    self._updated[cap_k] = get_ev_profile(new_prof).usable_kwh

            if rediscover_ev:
                self._updated.update(discover_ev_vehicles(self.hass))
                return self.async_show_form(
                    step_id="ev",
                    data_schema=_ev_vehicles_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            if new_ev1_make != prev_ev1_make or new_ev2_make != prev_ev2_make:
                if new_ev1_make != prev_ev1_make:
                    found1 = discover_vehicle_entities_for_adapter(self.hass, new_ev1_make)
                    if found1:
                        _apply_vehicle_profile_to_slot(
                            self._updated, found1[0], 1, overwrite=False
                        )
                if new_ev2_make != prev_ev2_make:
                    found2 = discover_vehicle_entities_for_adapter(self.hass, new_ev2_make)
                    if found2:
                        pick = found2[1] if len(found2) > 1 else found2[0]
                        _apply_vehicle_profile_to_slot(
                            self._updated, pick, 2, overwrite=False
                        )
                return self.async_show_form(
                    step_id="ev",
                    data_schema=_ev_vehicles_schema(
                        self._current_config(), is_options=True, hass=self.hass
                    ),
                )

            self._updated.pop("add_another_ev", None)
            self._updated.pop("clear_extra_evs", None)
            if clear_extra_evs:
                self._updated[CONF_EV_EXTRA_VEHICLES] = []
            if add_another_ev:
                return await self.async_step_ev_extra()
            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="ev",
            data_schema=_ev_vehicles_schema(current, is_options=True, hass=self.hass),
        )

    async def async_step_wallboxes(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure Wallbox 01 and optional Wallbox 02 (hardware, wiring, phases & separate fuse)."""
        from .adapters.registry import discover_all_chargers

        current = self._current_config()
        ev1_opt_keys = (
            CONF_EV_POWER,
            CONF_EV_POWER_L1,
            CONF_EV_POWER_L2,
            CONF_EV_POWER_L3,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_ACTIVATION_MODE_ENTITY,
            CONF_EV_MODBUS_HUB,
            CONF_EV_DISPLAY_CONTROL_SENSOR,
            CONF_EV_CHARGER_CONNECTED_STATES,
            CONF_EV_CHARGER_CHARGING_STATES,
            CONF_EV_CHARGER_DISCONNECTED_STATES,
            CONF_SMART_CHARGE_SWITCH,
        )
        ev2_opt_keys = (
            CONF_EV_CHARGER2_POWER,
            CONF_EV_CHARGER2_STATUS_ENTITY,
            CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY,
            CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
            CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
            CONF_EV_CHARGER2_MODE_ENTITY,
        )
        remap_disc = {
            CONF_EV_POWER: CONF_EV_CHARGER2_POWER,
            CONF_EV_POWER_L1: CONF_EV_CHARGER2_POWER_L1,
            CONF_EV_POWER_L2: CONF_EV_CHARGER2_POWER_L2,
            CONF_EV_POWER_L3: CONF_EV_CHARGER2_POWER_L3,
            CONF_EV_PHASE_MODE: CONF_EV_CHARGER2_PHASE_MODE,
            CONF_EV_STATUS_ENTITY: CONF_EV_CHARGER2_STATUS_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY: CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY: CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY: CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
            CONF_EV_MODE_ENTITY: CONF_EV_CHARGER2_MODE_ENTITY,
            CONF_EV_ACTIVATION_MODE_ENTITY: CONF_EV_CHARGER2_ACTIVATION_MODE_ENTITY,
            CONF_EV_DISPLAY_CONTROL_SENSOR: CONF_EV_CHARGER2_DISPLAY_CONTROL_SENSOR,
        }

        if user_input is not None:
            prev_b1 = str(current.get(CONF_EV_CHARGER_BACKEND) or resolve_charger_adapter(current).adapter_id)
            new_b1 = str(user_input.get(CONF_EV_CHARGER_BACKEND, prev_b1))
            prev_p1 = str(current.get(CONF_EV_PHASE_MODE, current.get(CONF_PHASE_MODE, PHASE_THREE)))
            new_p1 = str(user_input.get(CONF_EV_PHASE_MODE, prev_p1))
            prev_w1 = str(current.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
            new_w1 = str(user_input.get(CONF_EV_WIRING_POSITION, prev_w1))
            prev_b2_on = bool(current.get(CONF_ENABLE_SECOND_EV_CHARGER, False))
            new_b2_on = bool(user_input.get(CONF_ENABLE_SECOND_EV_CHARGER, False))
            prev_p2 = str(current.get(CONF_EV_CHARGER2_PHASE_MODE) or PHASE_SINGLE)
            new_p2 = str(user_input.get(CONF_EV_CHARGER2_PHASE_MODE, prev_p2))
            prev_w2 = str(current.get(CONF_EV_CHARGER2_WIRING_POSITION) or EV_WIRING_AC_OUT)
            new_w2 = str(user_input.get(CONF_EV_CHARGER2_WIRING_POSITION, prev_w2))

            redisc1 = bool(user_input.get("rediscover_ev_charger1", False))
            redisc2 = bool(user_input.get("rediscover_ev_charger2", False))

            self._updated[CONF_EV_CHARGER1_NAME] = str(
                user_input.get(CONF_EV_CHARGER1_NAME) or "Wallbox 01"
            ).strip()
            self._updated[CONF_EV_CHARGER_BACKEND] = new_b1
            self._updated[CONF_EV_WIRING_POSITION] = new_w1
            self._updated[CONF_EV_PHASE_MODE] = new_p1
            if CONF_EV_PHASE_LINE in user_input:
                self._updated[CONF_EV_PHASE_LINE] = str(user_input.get(CONF_EV_PHASE_LINE) or "L1")
            if CONF_EV_SEPARATE_FUSE_AMPS in user_input:
                self._updated[CONF_EV_SEPARATE_FUSE_AMPS] = int(user_input.get(CONF_EV_SEPARATE_FUSE_AMPS) or 0)
            if CONF_EV_MODBUS_SLAVE_ID in user_input and user_input.get(CONF_EV_MODBUS_SLAVE_ID) is not None:
                self._updated[CONF_EV_MODBUS_SLAVE_ID] = int(user_input[CONF_EV_MODBUS_SLAVE_ID])
            for k in ev1_opt_keys:
                if k in user_input:
                    val = user_input.get(k)
                    self._updated[k] = str(val).strip() if val else None

            self._updated[CONF_ENABLE_SECOND_EV_CHARGER] = new_b2_on
            if CONF_EV_CHARGER2_NAME in user_input:
                self._updated[CONF_EV_CHARGER2_NAME] = str(
                    user_input.get(CONF_EV_CHARGER2_NAME) or "Wallbox 02"
                ).strip()
            if CONF_EV_CHARGER2_BACKEND in user_input:
                self._updated[CONF_EV_CHARGER2_BACKEND] = str(
                    user_input.get(CONF_EV_CHARGER2_BACKEND) or new_b1
                )
            if CONF_EV_CHARGER2_WIRING_POSITION in user_input:
                self._updated[CONF_EV_CHARGER2_WIRING_POSITION] = new_w2
            if CONF_EV_CHARGER2_PHASE_MODE in user_input:
                self._updated[CONF_EV_CHARGER2_PHASE_MODE] = new_p2
            if CONF_EV_CHARGER2_PHASE_LINE in user_input:
                self._updated[CONF_EV_CHARGER2_PHASE_LINE] = str(user_input.get(CONF_EV_CHARGER2_PHASE_LINE) or "L1")
            if CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS in user_input:
                self._updated[CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS] = int(
                    user_input.get(CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS) or 0
                )
            for k in ev2_opt_keys:
                if k in user_input:
                    val = user_input.get(k)
                    self._updated[k] = str(val).strip() if val else None

            if redisc1:
                self._updated.update(discover_charger_entities(self.hass, new_b1))
            if redisc2:
                b2_id = str(self._updated.get(CONF_EV_CHARGER2_BACKEND) or new_b1)
                found_all = discover_all_chargers(self.hass, b2_id)
                c1_pwr = str(self._updated.get(CONF_EV_POWER) or current.get(CONF_EV_POWER) or "")
                c1_sw = str(self._updated.get(CONF_EV_CHARGE_SWITCH_ENTITY) or current.get(CONF_EV_CHARGE_SWITCH_ENTITY) or "")
                pick = None
                for cand in found_all:
                    if (cand.get(CONF_EV_POWER) and cand.get(CONF_EV_POWER) == c1_pwr) or (
                        cand.get(CONF_EV_CHARGE_SWITCH_ENTITY)
                        and cand.get(CONF_EV_CHARGE_SWITCH_ENTITY) == c1_sw
                    ):
                        continue
                    pick = cand
                    break
                if pick is None and len(found_all) >= 2:
                    pick = found_all[1]
                if pick:
                    self._updated[CONF_ENABLE_SECOND_EV_CHARGER] = True
                    for sk, dk in remap_disc.items():
                        if pick.get(sk):
                            self._updated[dk] = pick[sk]

            if (
                redisc1
                or redisc2
                or new_b1 != prev_b1
                or new_p1 != prev_p1
                or new_w1 != prev_w1
                or new_b2_on != prev_b2_on
                or new_p2 != prev_p2
                or new_w2 != prev_w2
            ):
                if new_b1 != prev_b1 and not redisc1:
                    merged_pre = self._current_config()
                    for k, v in discover_charger_entities(self.hass, new_b1).items():
                        if not merged_pre.get(k):
                            self._updated[k] = v
                return self.async_show_form(
                    step_id="wallboxes",
                    data_schema=_wallboxes_schema(self._current_config(), hass=self.hass),
                    description_placeholders={"dual_ev_note": "Settings refreshed for your selected wallbox options. Review and click Submit to save."},
                )
            return await self.async_step_section_saved()

        auto_note = "Configure Wallbox 01 hardware & wiring, and optionally enable Wallbox 02 for Twin-Bay Dual EV charging. Vehicles live separately under EVs."
        b2_cur = str(current.get(CONF_EV_CHARGER2_BACKEND) or current.get(CONF_EV_CHARGER_BACKEND) or EV_BACKEND_VICTRON_GX)
        if not current.get(CONF_EV_CHARGER2_POWER) and not current.get(CONF_EV_CHARGER2_STATUS_ENTITY):
            found_all = discover_all_chargers(self.hass, b2_cur)
            if len(found_all) >= 2:
                auto_note = f"Auto-detected {len(found_all)} {b2_cur} wallboxes on your system! Enable Second EV Wallbox and tick Auto-Discover Wallbox 02 to pre-fill Bay 2 cleanly."

        return self.async_show_form(
            step_id="wallboxes",
            data_schema=_wallboxes_schema(current, hass=self.hass),
            description_placeholders={"dual_ev_note": auto_note},
        )

    async def async_step_ev_charger2(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Backwards-compatible redirect to the unified Wallboxes menu step."""
        return await self.async_step_wallboxes(user_input)

    async def async_step_ev_extra(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Add an extra EV vehicle profile (EV3, EV4, ...) via Options Flow."""
        current = self._current_config()
        extras = list(current.get(CONF_EV_EXTRA_VEHICLES) or [])
        slot_num = 3 + len(extras)
        if user_input is not None:
            add_more = bool(user_input.get("add_another_ev", False))
            name = str(user_input.get(CONF_VEHICLE_NAME) or "").strip()
            plug = user_input.get(CONF_VEHICLE_PLUGGED_ENTITY)
            soc = user_input.get(CONF_VEHICLE_SOC_ENTITY)
            trk = user_input.get(CONF_VEHICLE_TRACKER_ENTITY)
            if any((name, plug, soc, trk)):
                extras.append(
                    {
                        "id": f"ev{slot_num}",
                        "adapter": user_input.get(CONF_VEHICLE_ADAPTER) or VEHICLE_ADAPTER_GENERIC,
                        "name": name or f"Vehicle {slot_num}",
                        "control": str(user_input.get(CONF_VEHICLE_CONTROL) or EV_CONTROL_GRIDIQ),
                        "plugged_entity": plug,
                        "soc_entity": soc,
                        "tracker_entity": trk,
                        "wake_entity": user_input.get(CONF_VEHICLE_WAKE_ENTITY),
                        "refresh_entity": user_input.get(CONF_VEHICLE_REFRESH_ENTITY),
                        "max_amps": int(user_input.get(CONF_VEHICLE_MAX_AMPS) or 32),
                    }
                )
                self._updated[CONF_EV_EXTRA_VEHICLES] = extras
            if add_more:
                return await self.async_step_ev_extra()
            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="ev_extra",
            data_schema=_ev_extra_schema(slot_num, hass=self.hass),
            description_placeholders={"slot_num": str(slot_num)},
        )

    async def async_step_pv_strings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure per-string PV (MPPT) comparison sensors, custom names & panel counts."""
        from .engines.pv_strings import (
            MAX_PV_STRINGS,
            count_disabled_pv_string_entities,
            discover_pv_strings,
            get_configured_pv_strings,
        )

        current = self._current_config()
        active_backend = str(
            current.get(CONF_INVERTER_BACKEND)
            or resolve_inverter_adapter(current).adapter_id
        )
        existing = get_configured_pv_strings(current)
        extra_slots = int(getattr(self, "_pv_str_extra_slots", 0) or 0)

        if user_input is not None:
            rediscover = bool(user_input.get("rediscover_pv_strings", False))
            add_more = bool(user_input.get("add_another_string", False))
            parsed: list[dict[str, Any]] = []
            for idx in range(1, MAX_PV_STRINGS + 1):
                pe = str(user_input.get(f"pv_str_{idx}_power") or "").strip()
                if not pe:
                    continue
                de = str(user_input.get(f"pv_str_{idx}_daily") or "").strip() or None
                nm = str(user_input.get(f"pv_str_{idx}_name") or "").strip() or f"String {len(parsed) + 1}"
                try:
                    panels = max(0, min(200, int(user_input.get(f"pv_str_{idx}_panels") or 0)))
                except (TypeError, ValueError):
                    panels = 0
                try:
                    panel_wp = max(0, min(1500, int(user_input.get(f"pv_str_{idx}_wp") or 0)))
                except (TypeError, ValueError):
                    panel_wp = 0
                parsed.append(
                    {
                        "id": f"pv{len(parsed) + 1}",
                        "name": nm,
                        "power_entity": pe,
                        "daily_entity": de,
                        "panels": panels,
                        "panel_wp": panel_wp,
                    }
                )

            if rediscover:
                found = discover_pv_strings(self.hass, active_backend)
                by_pe = {s["power_entity"]: s for s in parsed}
                merged_list: list[dict[str, Any]] = []
                for f_item in found:
                    prev = by_pe.pop(f_item["power_entity"], None)
                    if prev:
                        merged_list.append(
                            {
                                **f_item,
                                "name": prev["name"],
                                "panels": prev["panels"],
                                "panel_wp": prev["panel_wp"],
                                "daily_entity": prev.get("daily_entity") or f_item.get("daily_entity"),
                            }
                        )
                    else:
                        merged_list.append(f_item)
                for leftover in by_pe.values():
                    merged_list.append(leftover)
                for i_m, row in enumerate(merged_list[:MAX_PV_STRINGS], start=1):
                    row["id"] = f"pv{i_m}"
                self._updated[CONF_PV_STRINGS] = merged_list[:MAX_PV_STRINGS]
                self._pv_str_extra_slots = 0
                existing = self._updated[CONF_PV_STRINGS]
            else:
                self._updated[CONF_PV_STRINGS] = parsed
                existing = parsed
                if add_more:
                    self._pv_str_extra_slots = extra_slots + 1
                else:
                    self._pv_str_extra_slots = 0
                    return await self.async_step_section_saved()

        auto_note = ""
        if not existing and CONF_PV_STRINGS not in self._updated:
            found = discover_pv_strings(self.hass, active_backend)
            if found:
                existing = found
                auto_note = f"Auto-detected {len(found)} enabled PV string power sensor(s) — customize names and panel counts below, then click Submit."

        disabled_cnt = count_disabled_pv_string_entities(self.hass, active_backend)
        if not auto_note:
            if disabled_cnt > 0 and not existing:
                auto_note = (
                    f"Found {disabled_cnt} disabled PV string sensor(s) in Home Assistant. "
                    "Enable your MPPT/tracker power sensors on the inverter device page, then tick Re-discover PV Strings."
                )
            elif disabled_cnt > 0:
                auto_note = f"{len(existing)} string(s) configured ({disabled_cnt} more disabled tracker sensor(s) available in HA)."
            elif existing:
                auto_note = f"{len(existing)} PV string(s) configured. Leave a Power Sensor blank to remove a string."
            else:
                auto_note = "Map your per-string / MPPT power sensors below (or tick Re-discover PV Strings after enabling them in HA)."

        slot_count = min(
            MAX_PV_STRINGS,
            max(2, len(existing) + int(getattr(self, "_pv_str_extra_slots", 0) or 0)),
        )
        schema_dict: dict[Any, Any] = {
            vol.Optional("rediscover_pv_strings", default=False): selector.BooleanSelector(),
        }
        for idx in range(1, slot_count + 1):
            row = existing[idx - 1] if idx <= len(existing) else {}
            schema_dict[
                vol.Optional(f"pv_str_{idx}_name", default=str(row.get("name") or ""))
            ] = selector.TextSelector()
            schema_dict[
                vol.Optional(
                    f"pv_str_{idx}_power",
                    description={"suggested_value": row.get("power_entity")} if row.get("power_entity") else None,
                )
            ] = _entity_sel("sensor", "power")
            schema_dict[
                vol.Optional(
                    f"pv_str_{idx}_daily",
                    description={"suggested_value": row.get("daily_entity")} if row.get("daily_entity") else None,
                )
            ] = _entity_sel("sensor", "energy")
            schema_dict[
                vol.Optional(f"pv_str_{idx}_panels", default=int(row.get("panels") or 0))
            ] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=200, step=1, mode=selector.NumberSelectorMode.BOX)
            )
            schema_dict[
                vol.Optional(f"pv_str_{idx}_wp", default=int(row.get("panel_wp") or 0))
            ] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=1500, step=5, unit_of_measurement="W", mode=selector.NumberSelectorMode.BOX)
            )
        if slot_count < MAX_PV_STRINGS:
            schema_dict[vol.Optional("add_another_string", default=False)] = selector.BooleanSelector()

        return self.async_show_form(
            step_id="pv_strings",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"discovery_note": auto_note},
        )

    async def async_step_smart_loads(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Smart Loads & Forward-Scheduled Appliances sub-menu."""
        return self.async_show_menu(
            step_id="smart_loads",
            menu_options=["smart_loads_reactive", "deferrable_appliances"],
        )

    async def async_step_smart_loads_reactive(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure optional PhaseAssist Tier 1.5 Sheddable & Opportunistic Dump Loads (1–3)."""
        current = self._current_config()
        if user_input is not None:
            self._store_step(user_input, _SMART_LOAD_OPTIONAL_KEYS)
            return await self.async_step_section_saved()
        return self.async_show_form(
            step_id="smart_loads_reactive",
            data_schema=_smart_loads_schema(current),
        )

    async def async_step_deferrable_appliances(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """One-click native menu for Forward-Scheduled Appliance slots (1–4)."""
        current = self._current_config()
        summary_lines = []
        for n in (1, 2, 3, 4):
            nm = str(current.get(f"def_app{n}_name") or "").strip()
            summary_lines.append(f"• Slot {n}: {nm}" if nm else f"• Slot {n}: (empty)")
        return self.async_show_menu(
            step_id="deferrable_appliances",
            menu_options=[
                "deferrable_appliance_1",
                "deferrable_appliance_2",
                "deferrable_appliance_3",
                "deferrable_appliance_4",
                "section_saved",
            ],
            description_placeholders={"slots_summary": "\n".join(summary_lines)},
        )

    async def async_step_deferrable_appliance_1(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        self._editing_def_slot = 1
        return await self.async_step_deferrable_appliance_edit(user_input)

    async def async_step_deferrable_appliance_2(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        self._editing_def_slot = 2
        return await self.async_step_deferrable_appliance_edit(user_input)

    async def async_step_deferrable_appliance_3(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        self._editing_def_slot = 3
        return await self.async_step_deferrable_appliance_edit(user_input)

    async def async_step_deferrable_appliance_4(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        self._editing_def_slot = 4
        return await self.async_step_deferrable_appliance_edit(user_input)

    async def async_step_deferrable_appliance_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Edit one Forward-Scheduled Appliance slot (1–4) cleanly."""
        slot_num = int(getattr(self, "_editing_def_slot", 1) or 1)
        current = self._current_config()
        if user_input is not None:
            opt_keys = (
                f"def_app{slot_num}_name",
                f"def_app{slot_num}_control_entity",
                f"def_app{slot_num}_ready_entity",
                f"def_app{slot_num}_programme_entity",
                f"def_app{slot_num}_power_entity",
            )
            self._store_step(user_input, opt_keys)
            return await self.async_step_deferrable_appliances()
        return self.async_show_form(
            step_id="deferrable_appliance_edit",
            data_schema=_deferrable_appliance_slot_schema(current, slot_num),
            description_placeholders={"slot_num": str(slot_num)},
        )

    async def async_step_health_alerts(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure opt-in Proactive Health & Anomaly Push Alerts (separate notify target list)."""
        current = self._current_config()
        if user_input is not None:
            prev_en = bool(current.get(CONF_ENABLE_HEALTH_ALERTS, DEFAULT_ENABLE_HEALTH_ALERTS))
            new_en = bool(user_input.get(CONF_ENABLE_HEALTH_ALERTS, False))
            self._updated[CONF_ENABLE_HEALTH_ALERTS] = new_en
            if CONF_HEALTH_NOTIFY_TARGETS in user_input:
                self._updated[CONF_HEALTH_NOTIFY_TARGETS] = list(
                    user_input.get(CONF_HEALTH_NOTIFY_TARGETS) or []
                )
            if CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL in user_input:
                self._updated[CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL] = bool(
                    user_input.get(CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL, False)
                )
            if CONF_HEALTH_OFFLINE_MIN in user_input:
                self._updated[CONF_HEALTH_OFFLINE_MIN] = int(round(float(user_input[CONF_HEALTH_OFFLINE_MIN])))
            if CONF_HEALTH_OVERNIGHT_MISS_PCT in user_input:
                self._updated[CONF_HEALTH_OVERNIGHT_MISS_PCT] = float(user_input[CONF_HEALTH_OVERNIGHT_MISS_PCT])
            if CONF_HEALTH_PV_DROP_PCT in user_input:
                self._updated[CONF_HEALTH_PV_DROP_PCT] = float(user_input[CONF_HEALTH_PV_DROP_PCT])
            if new_en and not prev_en and CONF_HEALTH_NOTIFY_TARGETS not in user_input:
                return await self.async_step_health_alerts()
            return await self.async_step_section_saved()

        en_now = bool(current.get(CONF_ENABLE_HEALTH_ALERTS, DEFAULT_ENABLE_HEALTH_ALERTS))
        schema_dict: dict[Any, Any] = {
            vol.Optional(
                CONF_ENABLE_HEALTH_ALERTS,
                default=en_now,
            ): selector.BooleanSelector(),
        }
        if en_now:
            schema_dict.update(
                {
                    vol.Optional(
                        CONF_HEALTH_NOTIFY_TARGETS,
                        default=list(current.get(CONF_HEALTH_NOTIFY_TARGETS) or []),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_get_notify_target_options(self.hass),
                            multiple=True,
                            custom_value=True,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(
                        CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
                        default=bool(
                            current.get(
                                CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
                                DEFAULT_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
                            )
                        ),
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        CONF_HEALTH_OFFLINE_MIN,
                        default=int(current.get(CONF_HEALTH_OFFLINE_MIN, DEFAULT_HEALTH_OFFLINE_MIN)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=5, max=240, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    vol.Optional(
                        CONF_HEALTH_OVERNIGHT_MISS_PCT,
                        default=float(current.get(CONF_HEALTH_OVERNIGHT_MISS_PCT, DEFAULT_HEALTH_OVERNIGHT_MISS_PCT)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=5, max=50, step=1, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    vol.Optional(
                        CONF_HEALTH_PV_DROP_PCT,
                        default=float(current.get(CONF_HEALTH_PV_DROP_PCT, DEFAULT_HEALTH_PV_DROP_PCT)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=15, max=80, step=5, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                }
            )
        return self.async_show_form(step_id="health_alerts", data_schema=vol.Schema(schema_dict))

    async def async_step_secondary_battery(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Optional 1+1 Secondary Battery / Supplemental Inverter configuration."""
        current = self._current_config()
        if user_input is not None:
            was_enabled = bool(current.get(CONF_ENABLE_SECONDARY_BATTERY, False))
            now_enabled = bool(user_input.get(CONF_ENABLE_SECONDARY_BATTERY, False))
            prev_backend = str(current.get(CONF_SEC_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC)
            new_backend = str(user_input.get(CONF_SEC_INVERTER_BACKEND) or prev_backend)
            rediscover_sec = bool(user_input.get("rediscover_secondary_battery", False))
            cleaned = {k: v for k, v in user_input.items() if k != "rediscover_secondary_battery"}
            opt_keys = (
                CONF_SEC_BATTERY_SOC,
                CONF_SEC_BATTERY_POWER,
                CONF_SEC_PV_POWER,
                CONF_SEC_CONTROL_ENABLE_ENTITY,
                CONF_SEC_WORK_MODE_ENTITY,
                CONF_SEC_POWER_SETPOINT_ENTITY,
                CONF_SEC_MIN_SOC_ENTITY,
                CONF_SEC_CHARGE_LIMIT_ENTITY,
                CONF_SEC_DISCHARGE_LIMIT_ENTITY,
                CONF_SEC_FORCE_CHARGE_SWITCH,
                CONF_SEC_FORCE_DISCHARGE_SWITCH,
            ) if was_enabled else ()
            self._store_step(cleaned, opt_keys)
            if now_enabled and (not was_enabled or rediscover_sec or new_backend != prev_backend):
                from .engines.secondary_battery import discover_secondary_battery_entities

                found = discover_secondary_battery_entities(self.hass, new_backend)
                if rediscover_sec:
                    self._updated.update(found)
                else:
                    merged_pre = self._current_config()
                    for k, v in found.items():
                        if not merged_pre.get(k):
                            self._updated[k] = v
                return self.async_show_form(
                    step_id="secondary_battery",
                    data_schema=_secondary_battery_schema(self._current_config()),
                )
            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="secondary_battery",
            data_schema=_secondary_battery_schema(current),
        )

    async def async_step_ai_assist(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Opt-in Read-Only Home Assistant Assist & MCP AI Assistant exposure."""
        current = self._current_config()
        if user_input is not None:
            self._updated[CONF_ENABLE_LLM_API] = bool(
                user_input.get(CONF_ENABLE_LLM_API, False)
            )
            return await self.async_step_section_saved()
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_ENABLE_LLM_API,
                    default=bool(current.get(CONF_ENABLE_LLM_API, DEFAULT_ENABLE_LLM_API)),
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="ai_assist", data_schema=schema)
