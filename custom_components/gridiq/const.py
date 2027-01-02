"""Constants for the GridIQ Energy Controller integration."""

from __future__ import annotations

DOMAIN = "gridiq"
VERSION = "0.9.0-beta.13"
FRONTEND_SCRIPT_URL = "/gridiq/gridiq-card.js"

STORAGE_KEY = "gridiq.storage"
STORAGE_VERSION = 1

PHASE_SINGLE = "single_phase"
PHASE_THREE = "three_phase"

# Inverter / ESS Control Backends
INVERTER_BACKEND_VICTRON_GX = "victron_gx"
INVERTER_BACKEND_MODBUS = "victron_modbus"
INVERTER_BACKEND_SOLAX_MODBUS = "solax_modbus"
INVERTER_BACKEND_SOLIS = "solis_modbus"
INVERTER_BACKEND_GROWATT = "growatt_modbus"
INVERTER_BACKEND_SOFAR = "sofar_modbus"
INVERTER_BACKEND_GOODWE = "goodwe"
INVERTER_BACKEND_SIGENERGY = "sigenergy"
INVERTER_BACKEND_SOLAREDGE = "solaredge"
INVERTER_BACKEND_LUXPOWER = "luxpower"
INVERTER_BACKEND_GIVENERGY = "givenergy"
INVERTER_BACKEND_FOXESS = "foxess"
INVERTER_BACKEND_SUNSYNK = "sunsynk"
INVERTER_BACKEND_DEYE = "deye"
INVERTER_BACKEND_HUAWEI_SOLAR = "huawei_solar"
INVERTER_BACKEND_FRONIUS = "fronius"
INVERTER_BACKEND_ENPHASE_ENVOY = "enphase_envoy"
INVERTER_BACKEND_TESLA_POWERWALL = "tesla_powerwall"
INVERTER_BACKEND_ANKER_SOLIX = "anker_solix"
INVERTER_BACKEND_MARSTEK_VENUS = "marstek_venus"
INVERTER_BACKEND_ZENDURE_SOLARFLOW = "zendure_solarflow"
INVERTER_BACKEND_HOYMILES_MS_A2 = "hoymiles_ms_a2"
INVERTER_BACKEND_SESSY = "sessy"
INVERTER_BACKEND_ECOFLOW = "ecoflow"
INVERTER_BACKEND_GENERIC = "generic_manual"

WHOLE_HOME_HYBRID_BACKENDS = (
    INVERTER_BACKEND_HUAWEI_SOLAR,
    INVERTER_BACKEND_FRONIUS,
    INVERTER_BACKEND_ENPHASE_ENVOY,
    INVERTER_BACKEND_TESLA_POWERWALL,
)

PLUGIN_BATTERY_BACKENDS = (
    INVERTER_BACKEND_MARSTEK_VENUS,
    INVERTER_BACKEND_ZENDURE_SOLARFLOW,
    INVERTER_BACKEND_HOYMILES_MS_A2,
    INVERTER_BACKEND_SESSY,
    INVERTER_BACKEND_ECOFLOW,
)

SOLAX_FAMILY_BACKENDS: tuple[str, ...] = (
    INVERTER_BACKEND_SOLAX_MODBUS,
    INVERTER_BACKEND_SOLIS,
    INVERTER_BACKEND_GROWATT,
    INVERTER_BACKEND_SOFAR,
)
SUNSYNK_DEYE_BACKENDS: tuple[str, ...] = (
    INVERTER_BACKEND_SUNSYNK,
    INVERTER_BACKEND_DEYE,
)

# SolaX Modbus Control Mechanisms
SOLAX_CTRL_AUTO = "auto"
SOLAX_CTRL_MODE1 = "mode1_remotecontrol"
SOLAX_CTRL_SOFAR_PASSIVE = "sofar_passive"
SOLAX_CTRL_WORK_MODE = "work_mode"

# GoodWe Inverter Control Mechanisms
GOODWE_CTRL_AUTO = "auto"
GOODWE_CTRL_EMS = "ems"
GOODWE_CTRL_ECO = "eco_mode"

# Sigenergy SigenStor Local Modbus (TypQxQ/Sigenergy-Local-Modbus, domain `sigen`)
CONF_SIGEN_REMOTE_EMS_SWITCH = "sigen_remote_ems_switch"
CONF_SIGEN_EMS_MODE_ENTITY = "sigen_ems_mode_entity"
CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY = "sigen_charge_cutoff_soc_entity"

# SolarEdge Local Modbus TCP (WillCodeForCats/solaredge-modbus-multi & binsentsu/solaredge_modbus — NO cloud)
CONF_SE_CONTROL_MODE_ENTITY = "se_control_mode_entity"
CONF_SE_AC_CHARGE_POLICY_ENTITY = "se_ac_charge_policy_entity"
CONF_SE_COMMAND_MODE_ENTITY = "se_command_mode_entity"
CONF_SE_DEFAULT_MODE_ENTITY = "se_default_mode_entity"
CONF_SE_COMMAND_TIMEOUT_ENTITY = "se_command_timeout_entity"
DEFAULT_SE_COMMAND_TIMEOUT_SEC = 3600
CONF_HARDWARE_FAILSAFE_MINUTES = "hardware_failsafe_minutes"
DEFAULT_HARDWARE_FAILSAFE_MINUTES = 0  # 0 = Off (standard full-day slot); opt-in 45/60/90 min bounded expiry

# LuxPower Local Modbus TCP (ant0nkr/luxpower-ha-integration, LuxPython_DEV, LuxPower-Advanced, EG4 local)
CONF_LUX_BATTERY_CHARGE_POWER = "lux_battery_charge_power"
CONF_LUX_BATTERY_DISCHARGE_POWER = "lux_battery_discharge_power"
CONF_LUX_AC_CHARGE_SOC_ENTITY = "lux_ac_charge_soc_entity"
CONF_LUX_AC_CHARGE_START1 = "lux_ac_charge_start1"
CONF_LUX_AC_CHARGE_END1 = "lux_ac_charge_end1"
CONF_LUX_DISCHARGE_START1 = "lux_discharge_start1"
CONF_LUX_DISCHARGE_END1 = "lux_discharge_end1"
CONF_LUX_RATED_POWER_KW = "lux_rated_power_kw"
DEFAULT_LUX_RATED_POWER_KW = 5.0

# GivEnergy Local (GivTCP v2/v3 MQTT & givenergy_local Modbus) keys
CONF_GIV_PAUSE_MODE_ENTITY = "giv_pause_mode_entity"
CONF_GIV_CHARGE_TARGET_SOC_ENTITY = "giv_charge_target_soc_entity"
CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY = "giv_charge_target_switch_entity"
CONF_GIV_ECO_SWITCH_ENTITY = "giv_eco_switch_entity"
CONF_GIV_CHARGE_START1 = "giv_charge_start1"
CONF_GIV_CHARGE_END1 = "giv_charge_end1"
CONF_GIV_DISCHARGE_START1 = "giv_discharge_start1"
CONF_GIV_DISCHARGE_END1 = "giv_discharge_end1"
CONF_GIV_RATED_POWER_KW = "giv_rated_power_kw"
DEFAULT_GIV_RATED_POWER_KW = 3.6

# FoxESS Local Modbus (`nathanmarlor/foxess_modbus` — H1/AC1/AIO-H1/H1-G2/P1/H3/AC3/AIO-H3/H3-Pro/KH/EVO)
CONF_FOX_MAX_SOC_ENTITY = "fox_max_soc_entity"
CONF_FOX_CHARGE_PERIOD_INVERTER_ID = "fox_charge_period_inverter_id"
CONF_FOX_RATED_POWER_KW = "fox_rated_power_kw"
DEFAULT_FOX_RATED_POWER_KW = 5.0

# Sunsynk / Deye Local Modbus & MQTT (Solarman V5, kellerza/sunsynk RS485, Solar Assistant, ESPHome)
CONF_SUNSYNK_USE_TIMER_ENTITY = "sunsynk_use_timer_entity"
CONF_SUNSYNK_PROG1_CHARGE_ENTITY = "sunsynk_prog1_charge_entity"
CONF_SUNSYNK_PROG1_SOC_ENTITY = "sunsynk_prog1_soc_entity"
CONF_SUNSYNK_SOLAR_SELL_ENTITY = "sunsynk_solar_sell_entity"
CONF_SUNSYNK_MAX_SELL_POWER_ENTITY = "sunsynk_max_sell_power_entity"
CONF_SUNSYNK_PROG1_TIME_ENTITY = "sunsynk_prog1_time_entity"
CONF_SUNSYNK_PROG2_TIME_ENTITY = "sunsynk_prog2_time_entity"

# Anker SOLIX (Official Local Modbus TCP `anker_solix_official` & Community `ha-anker-solix` / X1)
CONF_ANKER_POWER_DIRECTION_ENTITY = "anker_power_direction_entity"
CONF_ANKER_POWER_SETPOINT_ENTITY = "anker_power_setpoint_entity"
CONF_PLUGIN_CONTROL_ENABLE_ENTITY = "plugin_control_enable_entity"
CONF_PLUGIN_POWER_SETPOINT_ENTITY = "plugin_power_setpoint_entity"

# EV Charger Backends, Wiring Positions & Vehicle Control Modes
EV_BACKEND_VICTRON_GX = "victron_gx"
EV_BACKEND_OHME = "ohme"
EV_BACKEND_OCPP = "ocpp"
EV_BACKEND_MYENERGI_ZAPPI = "myenergi_zappi"
EV_BACKEND_HYPERVOLT = "hypervolt"
EV_BACKEND_ANKER_SOLIX_V1 = "anker_solix_v1"
EV_BACKEND_TESLA_WALL_CONNECTOR = "tesla_wall_connector"
EV_BACKEND_EASEE = "easee"
EV_BACKEND_ZAPTEC = "zaptec"
EV_BACKEND_WALLBOX = "wallbox"
EV_BACKEND_GO_E = "go_e"
EV_BACKEND_GENERIC = "generic_ha"
EV_BACKEND_ADVISORY = "advisory"

# Heat Pump Control Backends
HEATPUMP_BACKEND_VAILLANT_EBUSD = "vaillant_ebusd"
HEATPUMP_BACKEND_PANASONIC_HEISHAMON = "panasonic_heishamon"
HEATPUMP_BACKEND_SAMSUNG_EHS = "samsung_ehs"
HEATPUMP_BACKEND_SG_READY = "sg_ready"
HEATPUMP_BACKEND_GENERIC = "generic_ha"
HEATPUMP_BACKEND_MONITOR = "monitor"

EV_WIRING_AC_OUT = "ac_out"
EV_WIRING_AC_IN = "ac_in"
EV_WIRING_GRID_DIRECT = "grid_direct"
EV_WIRING_SEPARATE_SUPPLY = "separate_supply"

EV_PHASE_LINES: list[str] = ["L1", "L2", "L3"]
EV_DUAL_PRIORITY_MODES: list[str] = [
    "Deadline First",
    "Wallbox 01 First",
    "Wallbox 02 First",
    "Balanced Split",
]
DEFAULT_EV_DUAL_PRIORITY = "Deadline First"

# Vehicle Control Modes
EV_CONTROL_SUPPLIER_SMART = "supplier_smart"
EV_CONTROL_GRIDIQ = "gridiq_smart"

# EV Vehicle Make / Profile Adapters
VEHICLE_ADAPTER_TESLA = "tesla"
VEHICLE_ADAPTER_PORSCHE = "porsche"
VEHICLE_ADAPTER_MINI_BMW = "mini_bmw"
VEHICLE_ADAPTER_AUDI = "audi"
VEHICLE_ADAPTER_SKODA = "skoda"
VEHICLE_ADAPTER_KIA_HYUNDAI = "kia_hyundai"
VEHICLE_ADAPTER_VW_ID = "vw_id"
VEHICLE_ADAPTER_RENAULT = "renault"
VEHICLE_ADAPTER_VOLVO = "volvo"
VEHICLE_ADAPTER_POLESTAR = "polestar"
VEHICLE_ADAPTER_MG_SAIC = "mg_saic"
VEHICLE_ADAPTER_GENERIC = "generic_ev"

EV_MODES: list[str] = [
    "Auto",
    "Solar Excess",
    "Boost Now",
    "Hold / Stop",
]

STRATEGIES: list[str] = [
    "Go + Agile Export (Hybrid)",
    "Intelligent Go + Outgoing Octopus",
    "Pure Agile (Import + Export)",
]

ROOM_MOD_MODES: list[str] = ["Active", "Expanded", "Inactive"]

WEEKDAY_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Solcast Polling Options
SOLCAST_POLL_DISABLED = "disabled"
SOLCAST_POLL_30M = "30m"
SOLCAST_POLL_HOURLY_30 = "60m_at_30"
SOLCAST_POLL_HOURLY_DAYLIGHT = "60m_daylight"
SOLCAST_POLL_2H_DAYLIGHT = "120m_daylight"
SOLCAST_POLL_4H_DAYLIGHT = "240m_daylight"

# Config Flow / Options Flow Keys — Core Telemetry & Backend
CONF_INVERTER_BACKEND = "inverter_backend"
CONF_BATTERY_SOC = "battery_soc"
CONF_BATTERY_POWER = "battery_power"
CONF_BATTERY_CHARGE_POWER = "battery_charge_power"
CONF_BATTERY_DISCHARGE_POWER = "battery_discharge_power"
CONF_BATTERY_TEMP = "battery_temperature"
CONF_BATTERY_VOLTAGE_ENTITY = "battery_voltage_entity"
CONF_BMS_CHARGE_LIMIT_ENTITY = "bms_charge_limit_entity"
CONF_BMS_DISCHARGE_LIMIT_ENTITY = "bms_discharge_limit_entity"
CONF_PV_POWER = "pv_power"
CONF_PV_DAILY = "pv_daily"
CONF_PV_STRINGS = "pv_strings"
CONF_PV_COUPLING = "pv_coupling"
PV_COUPLING_AC = "ac_coupled"
PV_COUPLING_DC = "dc_coupled"
DEFAULT_PV_COUPLING = PV_COUPLING_AC

# Opt-in Read-Only Home Assistant Assist / MCP LLM API exposure
CONF_ENABLE_LLM_API = "enable_llm_api"
DEFAULT_ENABLE_LLM_API = False
LLM_API_ID = "gridiq_read_only"
LLM_API_NAME = "GridIQ (Read-Only)"
CONF_GRID_POWER = "grid_power"
CONF_GRID_IMPORT_POWER = "grid_import_power"
CONF_GRID_EXPORT_POWER = "grid_export_power"
CONF_INVERT_GRID_POWER = "invert_grid_power"
CONF_INVERT_BATTERY_POWER = "invert_battery_power"
CONF_GRID_IMPORT_DAILY = "grid_import_daily"
CONF_GRID_EXPORT_DAILY = "grid_export_daily"
CONF_HOME_POWER = "home_power"
CONF_PHASE_MODE = "phase_mode"
CONF_ENABLE_INVERTER_BATTERY = "enable_inverter_battery"
CONF_ENABLE_SOLAR_PV = "enable_solar_pv"
CONF_ENABLE_HEAT_PUMP = "enable_heat_pump"
CONF_ENABLE_OFF_GRID_IDLE = "enable_off_grid_idle"
CONF_ENABLE_EV = "enable_ev"

# Three-Phase Sensors
CONF_PHASE_L1 = "phase_l1"
CONF_PHASE_L2 = "phase_l2"
CONF_PHASE_L3 = "phase_l3"
CONF_GRID_POWER_L1 = "grid_power_l1"
CONF_GRID_POWER_L2 = "grid_power_l2"
CONF_GRID_POWER_L3 = "grid_power_l3"

# Multi-Supplier Tariff Engine & Region Auto-Fetch
CONF_TARIFF_POSTCODE = "tariff_postcode"
CONF_MARKET_REGION = "market_region"
MARKET_REGION_UK = "uk"
MARKET_REGION_EU = "eu"
MARKET_REGION_OFFGRID = "offgrid"
DEFAULT_MARKET_REGION = MARKET_REGION_UK

# Off-Grid Solar + Generator Mode (Phase A — v0.8.0-beta.52)
CONF_OFFGRID_VISUAL_SCENE = "offgrid_visual_scene"
OFFGRID_SCENE_HOME = "home"
OFFGRID_SCENE_BOAT = "boat"
OFFGRID_SCENE_CAMPERVAN = "campervan"
DEFAULT_OFFGRID_VISUAL_SCENE = OFFGRID_SCENE_HOME

CONF_GEN_CONTROL_METHOD = "gen_control_method"
GEN_CTRL_VICTRON_GX = "victron_gx_switch"
GEN_CTRL_VICTRON_MODBUS = "victron_modbus"
GEN_CTRL_GENERIC_SWITCH = "generic_switch"
GEN_CTRL_ADVISORY = "advisory"
DEFAULT_GEN_CONTROL_METHOD = GEN_CTRL_VICTRON_GX

CONF_GEN_START_SWITCH = "gen_start_switch"
CONF_GEN_POWER_ENTITY = "gen_power_entity"
CONF_GEN_RATED_KW = "gen_rated_kw"
CONF_GEN_FUEL_COST_PER_KWH = "gen_fuel_cost_per_kwh"
CONF_GEN_FAV_WEEKDAY_START = "gen_fav_weekday_start"
CONF_GEN_FAV_WEEKDAY_END = "gen_fav_weekday_end"
CONF_GEN_FAV_WEEKEND_START = "gen_fav_weekend_start"
CONF_GEN_FAV_WEEKEND_END = "gen_fav_weekend_end"
CONF_GEN_BULK_CUTOFF_MODE = "gen_bulk_cutoff_mode"
GEN_BULK_MODE_AUTO = "auto"
GEN_BULK_MODE_MANUAL = "manual"
DEFAULT_GEN_BULK_CUTOFF_MODE = GEN_BULK_MODE_AUTO
CONF_GEN_BULK_MAX_SOC = "gen_bulk_max_soc"
CONF_GEN_MIN_RUNTIME_MIN = "gen_min_runtime_min"
CONF_GEN_MIN_COOLDOWN_MIN = "gen_min_cooldown_min"
CONF_GEN_QUIET_EMERGENCY_SOC = "gen_quiet_emergency_soc"

DEFAULT_GEN_RATED_KW = 5.0
DEFAULT_GEN_FUEL_COST_PER_KWH = 0.45
DEFAULT_GEN_FAV_WEEKDAY_START = "08:00"
DEFAULT_GEN_FAV_WEEKDAY_END = "20:00"
DEFAULT_GEN_FAV_WEEKEND_START = "09:00"
DEFAULT_GEN_FAV_WEEKEND_END = "20:00"
DEFAULT_GEN_BULK_MAX_SOC = 85.0
DEFAULT_GEN_MIN_RUNTIME_MIN = 45
DEFAULT_GEN_MIN_COOLDOWN_MIN = 30
DEFAULT_GEN_QUIET_EMERGENCY_SOC = 0.0
GEN_START_WATCHDOG_SEC = 180
GEN_FAULT_LOCKOUT_SEC = 3600
GEN_MIN_ACTIVE_KW = 0.30

# Off-Grid Phase B (v0.8.0-beta.53): Fuel & Runtime Ledger, Service Reminders, Summer Exercise & Co-Heating
CONF_GEN_FUEL_L_PER_HR = "gen_fuel_l_per_hr"
CONF_GEN_FUEL_PRICE_PER_L = "gen_fuel_price_per_l"
CONF_GEN_SERVICE_INTERVAL_HRS = "gen_service_interval_hours"
CONF_GEN_EXERCISE_INTERVAL_DAYS = "gen_exercise_interval_days"
CONF_GEN_EXERCISE_DURATION_MIN = "gen_exercise_duration_min"
CONF_GEN_COHEAT_ENABLED = "gen_coheat_enabled"

DEFAULT_GEN_FUEL_L_PER_HR = 1.8
DEFAULT_GEN_FUEL_PRICE_PER_L = 1.45
DEFAULT_GEN_SERVICE_INTERVAL_HRS = 100.0
DEFAULT_GEN_EXERCISE_INTERVAL_DAYS = 0
DEFAULT_GEN_EXERCISE_DURATION_MIN = 25
DEFAULT_GEN_COHEAT_ENABLED = False

# Thermal 2.0 (v0.8.0-beta.53): Passive Learner, SPF Tracking, 5°C ΔT Gate & Tariff Pre-Heat/Coast
CONF_HOME_FLOOR_AREA_M2 = "home_floor_area_m2"
DEFAULT_THERMAL_PASSIVE_LEARNING = True
DEFAULT_THERMAL_PREHEAT_ENABLED = True

# Coupled Thermal + Battery Co-Optimization (Default Read-Only Advisor)
CONF_TARIFF_CONFIGURED = "tariff_configured"
CONF_SKIP_TARIFF_SETUP = "skip_tariff_setup"
DEFAULT_COUPLED_THERMAL_EXECUTE = False
DEFAULT_COUPLED_ADAPTIVE_SEARCH = False
DEFAULT_COUPLED_MAX_BOOST_C = 0.5
DEFAULT_COUPLED_MAX_COAST_C = 0.5
DEFAULT_COUPLED_MIN_SAVING_GBP = 0.15
DEFAULT_DHW_SMART_SLOT_BOOST = False
DIVERTER_CHEAP_BOOST_MODES: list[str] = [
    "Off",
    "Free & Negative Only",
    "Free + Paid Smart Slots",
]
DEFAULT_DIVERTER_CHEAP_BOOST_MODE = "Off"
MIN_CHEAP_DHW_BOOST_MINS = 15
THERMAL_MIN_DELTA_T_C = 5.0
THERMAL_COP_MIN_VALID = 0.8
THERMAL_COP_MAX_VALID = 8.0
CONF_CURRENCY_CODE = "currency_code"
CONF_EU_SPOT_IS_ALL_IN = "eu_spot_is_all_in"
CONF_EU_VAT_PCT = "eu_vat_pct"
CONF_EU_IMPORT_SURCHARGE = "eu_import_surcharge"
CONF_EU_EXPORT_SURCHARGE = "eu_export_surcharge"
CONF_EU_EXPORT_VAT_APPLIES = "eu_export_vat_applies"
CONF_EU_DSO_HOURLY_FEES = "eu_dso_hourly_fees"
CONF_REFERENCE_FLAT_RATE = "reference_flat_rate"

# Phase 3: European Monthly Capacity-Tariff Peak Shaving (Belgium / Sweden / Norway)
CONF_ENABLE_CAPACITY_TARIFF = "enable_capacity_tariff"
CONF_CAPACITY_WINDOW_MIN = "capacity_window_min"
CONF_CAPACITY_TOP_N_PEAKS = "capacity_top_n_peaks"
CONF_CAPACITY_FLOOR_KW = "capacity_floor_kw"
CONF_CAPACITY_TARGET_KW = "capacity_target_kw"
CONF_CAPACITY_RATE_PER_KW_MONTH = "capacity_rate_per_kw_month"
CONF_CAPACITY_NIGHT_WEIGHT = "capacity_night_weight"
DEFAULT_ENABLE_CAPACITY_TARIFF = False
DEFAULT_CAPACITY_WINDOW_MIN = 15
DEFAULT_CAPACITY_TOP_N_PEAKS = 1
DEFAULT_CAPACITY_FLOOR_KW = 2.5
DEFAULT_CAPACITY_TARGET_KW = 0.0
DEFAULT_CAPACITY_RATE_PER_KW_MONTH = 4.8
DEFAULT_CAPACITY_NIGHT_WEIGHT = 1.0
DEFAULT_EU_SPOT_IS_ALL_IN = True
DEFAULT_EU_VAT_PCT = 0.0
DEFAULT_EU_IMPORT_SURCHARGE = 0.0
DEFAULT_EU_EXPORT_SURCHARGE = 0.0
DEFAULT_EU_EXPORT_VAT_APPLIES = False
DEFAULT_EU_DSO_HOURLY_FEES = ""
CONF_TARIFF_REGION = "tariff_region"
CONF_ACTIVE_TARIFF_PAIRING = "active_tariff_pairing"
CONF_COMPARE_TARIFF_PAIRINGS = "compare_tariff_pairings"
CONF_ENABLE_AGILE_FORECAST = "enable_agile_forecast"

# Tariffs, Forecasts & Supplier Smart-Slot Interface
CONF_SOLAR_FORECAST_BACKEND = "solar_forecast_backend"
SOLAR_BACKEND_SOLCAST = "solcast"
SOLAR_BACKEND_OPEN_METEO = "open_meteo"
SOLAR_BACKEND_FORECAST_SOLAR = "forecast_solar"
SOLAR_BACKEND_GENERIC = "generic"
DEFAULT_SOLAR_FORECAST_BACKEND = SOLAR_BACKEND_SOLCAST
CONF_SOLAR_FORECAST_ENTITIES = "solar_forecast_entities"
CONF_FORECAST_SOLAR_ENTRY_IDS = "forecast_solar_entry_ids"
CONF_FORECAST_SOLAR_SHIFT_BACK_1H = "forecast_solar_shift_back_1h"
DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H = False
CONF_SOLCAST_TODAY = "solcast_today"
CONF_SOLCAST_TOMORROW = "solcast_tomorrow"
CONF_SOLCAST_POLL_INTERVAL = "solcast_poll_interval"
CONF_IMPORT_RATE_SENSOR = "import_rate_sensor"
CONF_EXPORT_RATE_SENSOR = "export_rate_sensor"
CONF_STANDING_CHARGE_SENSOR = "standing_charge_sensor"
CONF_OFFPEAK_SCHEDULE = "offpeak_schedule"
CONF_OFFPEAK_WINDOWS = "offpeak_windows"
CONF_SMART_SLOT_SENSOR = "smart_slot_sensor"
CONF_SMART_CHARGE_SWITCH = "smart_charge_switch"
CONF_SMART_SLOT_CAP_HOURS = "smart_slot_cap_hours"
CONF_SMART_SLOT_WHOLE_HOUSE = "smart_slot_whole_house"
CONF_SMART_SLOT_VERIFY_EV_DRAW = "smart_slot_verify_ev_draw"
CONF_SMART_SLOT_PASSIVE_WALLBOX = "smart_slot_passive_wallbox"
CONF_FREE_ENERGY_CALENDAR = "free_energy_calendar"
CONF_POWER_DOWN_CALENDAR = "power_down_calendar"
CONF_OCTOPLUS_POINTS_ENTITY = "octoplus_points_entity"
CONF_ENABLE_AXLE_VPP = "enable_axle_vpp"
CONF_ENABLE_FLEX_NOTIFICATIONS = "enable_flex_notifications"
CONF_FLEX_NOTIFY_TARGETS = "flex_notify_targets"
CONF_FLEX_NOTIFY_LEAD_MIN = "flex_notify_lead_min"
FLEX_NOTIFY_ALL_MOBILE_APPS = "__all_mobile_apps__"
FLEX_NOTIFY_PERSISTENT = "persistent_notification"

# Proactive Health & Anomaly Push Alerts (Separate Opt-In Target List)
CONF_ENABLE_HEALTH_ALERTS = "enable_health_alerts"
CONF_HEALTH_NOTIFY_TARGETS = "health_notify_targets"
CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL = "health_alerts_bypass_quiet_critical"
CONF_HEALTH_OFFLINE_MIN = "health_offline_min"
CONF_HEALTH_OVERNIGHT_MISS_PCT = "health_overnight_miss_pct"
CONF_HEALTH_PV_DROP_PCT = "health_pv_drop_pct"
DEFAULT_ENABLE_HEALTH_ALERTS = False
DEFAULT_HEALTH_ALERTS_ENABLED = True
DEFAULT_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL = False
DEFAULT_HEALTH_OFFLINE_MIN = 30
DEFAULT_HEALTH_OVERNIGHT_MISS_PCT = 15.0
DEFAULT_HEALTH_PV_DROP_PCT = 35.0
CONF_AXLE_API_TOKEN = "axle_api_token"
CONF_AXLE_EVENT_ENTITY = "axle_event_entity"
CONF_AXLE_DISPATCH_MODE = "axle_dispatch_mode"
AXLE_MODE_SELF_DISPATCH = "self_dispatch"
AXLE_MODE_EVENTS_ONLY = "events_only"
AXLE_VPP_API_URL = "https://api.axle.energy/vpp/home-assistant/event"
CONF_ACTUAL_SPEND_TODAY = "actual_spend_today"
CONF_ACTUAL_REBATE_TODAY = "actual_rebate_today"
CONF_NET_COST_TODAY = "net_cost_today"
CONF_EV_POWER = "ev_power"
CONF_DIVERTER_POWER = "diverter_power"

# Victron GX Core Integration Control Entities
CONF_GX_GRID_SETPOINT_ENTITY = "gx_grid_setpoint_entity"
CONF_GX_MIN_SOC_ENTITY = "gx_ess_min_soc_entity"
CONF_GX_VEBUS_MODE_ENTITY = "gx_vebus_mode_entity"

# Victron Modbus TCP Fallback Settings
CONF_MODBUS_HUB = "modbus_hub"
CONF_GX_SLAVE_ID = "gx_slave_id"
CONF_VEBUS_SLAVE_ID = "vebus_slave_id"
CONF_GRID_SWITCH_POSITION = "grid_switch_position"
CONF_GRID_OUTAGE_SENSOR = "grid_outage_sensor"

# SolaX Power Modbus Control Entities (SolaX, Solis, Growatt, Sofar, Qcells)
CONF_SOLAX_CONTROL_METHOD = "solax_control_method"
CONF_SOLAX_RC_MODE_ENTITY = "solax_rc_mode_entity"
CONF_SOLAX_RC_POWER_ENTITY = "solax_rc_power_entity"
CONF_SOLAX_RC_DURATION_ENTITY = "solax_rc_duration_entity"
CONF_SOLAX_RC_TRIGGER_ENTITY = "solax_rc_trigger_entity"
CONF_SOLAX_PASSIVE_GRID_ENTITY = "solax_passive_grid_entity"
CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY = "solax_passive_max_batt_entity"
CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY = "solax_passive_min_batt_entity"
CONF_SOLAX_PASSIVE_UPDATE_ENTITY = "solax_passive_update_entity"
CONF_SOLAX_BATTERY_HEATING_ENTITY = "solax_battery_heating_entity"
CONF_SOLAX_HEATING_START1_ENTITY = "solax_heating_start1_entity"
CONF_SOLAX_HEATING_END1_ENTITY = "solax_heating_end1_entity"

# GoodWe Inverter Control Entities (Built-In Operation Mode & Experimental EMS Mode)
CONF_GOODWE_CONTROL_METHOD = "goodwe_control_method"
CONF_GOODWE_EMS_MODE_ENTITY = "goodwe_ems_mode_entity"
CONF_GOODWE_EMS_POWER_ENTITY = "goodwe_ems_power_entity"
CONF_GOODWE_ECO_POWER_ENTITY = "goodwe_eco_power_entity"
CONF_GOODWE_ECO_SOC_ENTITY = "goodwe_eco_soc_entity"
CONF_GOODWE_RATED_POWER_KW = "goodwe_rated_power_kw"
DEFAULT_GOODWE_RATED_POWER_KW = 5.0

# Generic / Entity-Driven Inverter Control Entities & Mode Option Mappings
CONF_WORK_MODE_ENTITY = "work_mode_entity"
CONF_MIN_SOC_ENTITY = "min_soc_entity"
CONF_CHARGE_POWER_LIMIT_ENTITY = "charge_power_limit_entity"
CONF_DISCHARGE_POWER_LIMIT_ENTITY = "discharge_power_limit_entity"
CONF_FORCE_CHARGE_SWITCH_ENTITY = "force_charge_switch_entity"
CONF_FORCE_DISCHARGE_SWITCH_ENTITY = "force_discharge_switch_entity"
CONF_EXPORT_LIMIT_ENTITY = "export_limit_entity"
CONF_ENABLE_NEG_EXPORT_CURTAILMENT = "enable_neg_export_curtailment"
CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P = "neg_export_curtail_threshold_p"
DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT = False
DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P = 0.0
CONF_MODE_OPT_SELF_USE = "mode_opt_self_use"
CONF_MODE_OPT_HOLD = "mode_opt_hold"
CONF_MODE_OPT_FORCE_CHARGE = "mode_opt_force_charge"
CONF_MODE_OPT_FORCE_DISCHARGE = "mode_opt_force_discharge"

# Thermal & Heat Pump Module
CONF_HEATPUMP_BACKEND = "heatpump_backend"
CONF_HP_CONTROL_MODE = "hp_control_mode"
HP_CONTROL_MODE_SHADOW = "shadow"
HP_CONTROL_MODE_ACTIVE = "active"
CONF_HEATPUMP_MANUFACTURER = "heatpump_manufacturer"
CONF_HEATPUMP_MODEL = "heatpump_model"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_INDOOR_TEMP = "indoor_temp"
CONF_OUTDOOR_TEMP = "outdoor_temp"
CONF_HEAT_PUMP_POWER = "heat_pump_power"
CONF_HP_THERMAL_POWER = "hp_thermal_power"
CONF_HP_FLOW_TEMP = "hp_flow_temp"
CONF_DHW_CYLINDER_TEMP = "dhw_cylinder_temp"
CONF_DHW_SCHEDULE_ENTITY = "dhw_schedule_entity"
DEFAULT_DHW_CUSTOM_START_HOUR = 4.5
CONF_EBUSD_PREFIX = "ebusd_prefix"
CONF_EBUSD_OPERATING_MODE_ENTITY = "ebusd_operating_mode_entity"
CONF_EBUSD_ROOM_SETPOINT_ENTITY = "ebusd_room_setpoint_entity"
CONF_HEISHAMON_PREFIX = "heishamon_prefix"
CONF_SG_READY_SG1_SWITCH = "sg_ready_sg1_switch"
CONF_SG_READY_SG2_SWITCH = "sg_ready_sg2_switch"
CONF_SG_READY_ALLOW_BLOCK = "sg_ready_allow_block"
CONF_SG_READY_ALLOW_STATE4 = "sg_ready_allow_state4"
CONF_SG_READY_INVERT_LOGIC = "sg_ready_invert_logic"
DEFAULT_SG_READY_MIN_DWELL_S = 600.0  # BWP SG Ready v1.1 mandatory 10-minute compressor protection
CONF_HP_CLIMATE_ENTITY = "hp_climate_entity"
CONF_HP_FLOW_SETPOINT_ENTITY = "hp_flow_setpoint_entity"
CONF_HP_HEATING_CURVE_ENTITY = "hp_heating_curve_entity"
CONF_HP_WATER_HEATER_ENTITY = "hp_water_heater_entity"
CONF_HP_DHW_BOOST_ENTITY = "hp_dhw_boost_entity"
CONF_HP_COOLING_ENABLED = "hp_cooling_enabled"
CONF_DIVERTER_BOOST_ENTITY = "diverter_boost_entity"
CONF_DIVERTER_BOOST_TARGET = "diverter_boost_target"
CONF_DIVERTER_BOOST_MINS = "diverter_boost_mins"
CONF_DIVERTER_STATUS_ENTITY = "diverter_status_entity"
CONF_DIVERTER_EXPORT_GUARD = "diverter_export_guard"
DEFAULT_DIVERTER_BOOST_TARGET = "Heater 1"
DEFAULT_DIVERTER_BOOST_MINS = 60
DEFAULT_DIVERTER_EXPORT_GUARD = False
CONF_ROOM_TEMP_SENSORS = "room_temp_sensors"
CONF_VAILLANT_EBUSD_AUTODETECT = "vaillant_ebusd_autodetect"
CONF_HP_RETURN_TEMP = "hp_return_temp"
CONF_HP_FLOW_RATE = "hp_flow_rate"
CONF_HP_COMPRESSOR_UTIL = "hp_compressor_util"
CONF_HP_COMPRESSOR_SPEED = "hp_compressor_speed"
CONF_HP_FLOW_TARGET_BASELINE = "hp_flow_target_baseline"
CONF_HP_COP_HC = "hp_cop_hc"
CONF_HP_COP_HWC = "hp_cop_hwc"
CONF_HP_DIAG_ENERGY_INTEGRAL = "hp_diag_energy_integral"
CONF_HP_DIAG_WATER_PRESSURE = "hp_diag_water_pressure"
CONF_HP_DIAG_COMPRESSOR_HOURS = "hp_diag_compressor_hours"
CONF_HP_DIAG_COMPRESSOR_STARTS = "hp_diag_compressor_starts"
CONF_HP_OPERATING_STATE = "hp_operating_state"

# EV Charging & Multi-Vehicle Module
CONF_EV_CHARGER_BACKEND = "ev_charger_backend"
CONF_EV_WIRING_POSITION = "ev_wiring_position"
CONF_EV_PHASE_MODE = "ev_phase_mode"
CONF_EV_STATUS_ENTITY = "ev_status_entity"
CONF_EV_SESSION_ENERGY_ENTITY = "ev_session_energy_entity"
CONF_EV_POWER_L1 = "ev_power_l1"
CONF_EV_POWER_L2 = "ev_power_l2"
CONF_EV_POWER_L3 = "ev_power_l3"
CONF_EV_CHARGE_SWITCH_ENTITY = "ev_charge_switch_entity"
CONF_EV_CURRENT_LIMIT_ENTITY = "ev_current_limit_entity"
CONF_EV_MODE_ENTITY = "ev_mode_entity"
CONF_EV_ACTIVATION_MODE_ENTITY = "ev_activation_mode_entity"
CONF_EV_MODBUS_HUB = "ev_modbus_hub"
CONF_EV_MODBUS_SLAVE_ID = "ev_modbus_slave_id"
CONF_EV_DISPLAY_CONTROL_SENSOR = "ev_display_control_sensor"
CONF_EV_CHARGER_CONNECTED_STATES = "ev_charger_connected_states"
CONF_EV_CHARGER_CHARGING_STATES = "ev_charger_charging_states"
CONF_EV_CHARGER_DISCONNECTED_STATES = "ev_charger_disconnected_states"
CONF_EV_CHARGER1_NAME = "ev_charger1_name"
CONF_EV_PHASE_LINE = "ev_phase_line"
CONF_EV_SEPARATE_FUSE_AMPS = "ev_separate_fuse_amps"
CONF_EV_CHARGER2_SEPARATE_FUSE_AMPS = "ev_charger2_separate_fuse_amps"

# Optional Second EV Wallbox (Dual EV Bay 2 — distinct from CONF_EV2_* Vehicle 2 keys!)
CONF_ENABLE_SECOND_EV_CHARGER = "enable_second_ev_charger"
CONF_EV_CHARGER2_NAME = "ev_charger2_name"
CONF_EV_CHARGER2_BACKEND = "ev_charger2_backend"
CONF_EV_CHARGER2_WIRING_POSITION = "ev_charger2_wiring_position"
CONF_EV_CHARGER2_PHASE_MODE = "ev_charger2_phase_mode"
CONF_EV_CHARGER2_PHASE_LINE = "ev_charger2_phase_line"
CONF_EV_CHARGER2_POWER = "ev_charger2_power"
CONF_EV_CHARGER2_POWER_L1 = "ev_charger2_power_l1"
CONF_EV_CHARGER2_POWER_L2 = "ev_charger2_power_l2"
CONF_EV_CHARGER2_POWER_L3 = "ev_charger2_power_l3"
CONF_EV_CHARGER2_STATUS_ENTITY = "ev_charger2_status_entity"
CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY = "ev_charger2_session_energy_entity"
CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY = "ev_charger2_charge_switch_entity"
CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY = "ev_charger2_current_limit_entity"
CONF_EV_CHARGER2_MODE_ENTITY = "ev_charger2_mode_entity"
CONF_EV_CHARGER2_ACTIVATION_MODE_ENTITY = "ev_charger2_activation_mode_entity"
CONF_EV_CHARGER2_MODBUS_HUB = "ev_charger2_modbus_hub"
CONF_EV_CHARGER2_MODBUS_SLAVE_ID = "ev_charger2_modbus_slave_id"
CONF_EV_CHARGER2_DISPLAY_CONTROL_SENSOR = "ev_charger2_display_control_sensor"

CONF_EV1_ADAPTER = "ev1_adapter"
CONF_EV1_NAME = "ev1_name"
CONF_EV1_CONTROL = "ev1_control"
CONF_EV1_PLUGGED_ENTITY = "ev1_plugged_entity"
CONF_EV1_SOC_ENTITY = "ev1_soc_entity"
CONF_EV1_TRACKER_ENTITY = "ev1_tracker_entity"
CONF_EV1_WAKE_ENTITY = "ev1_wake_entity"
CONF_EV1_REFRESH_ENTITY = "ev1_refresh_entity"
CONF_EV1_MAX_AMPS = "ev1_max_amps"
CONF_EV1_PROFILE = "ev1_profile"
CONF_EV1_CAPACITY_KWH = "ev1_capacity_kwh"
CONF_EV1_PLUGGED_STATES = "ev1_plugged_states"
CONF_EV1_UNPLUGGED_STATES = "ev1_unplugged_states"

CONF_EV2_ADAPTER = "ev2_adapter"
CONF_EV2_NAME = "ev2_name"
CONF_EV2_CONTROL = "ev2_control"
CONF_EV2_PLUGGED_ENTITY = "ev2_plugged_entity"
CONF_EV2_SOC_ENTITY = "ev2_soc_entity"
CONF_EV2_TRACKER_ENTITY = "ev2_tracker_entity"
CONF_EV2_WAKE_ENTITY = "ev2_wake_entity"
CONF_EV2_REFRESH_ENTITY = "ev2_refresh_entity"
CONF_EV2_MAX_AMPS = "ev2_max_amps"
CONF_EV2_PROFILE = "ev2_profile"
CONF_EV2_CAPACITY_KWH = "ev2_capacity_kwh"
CONF_VEHICLE_PROFILE = "profile_id"
CONF_VEHICLE_CAPACITY_KWH = "capacity_kwh"
CONF_EV2_PLUGGED_STATES = "ev2_plugged_states"
CONF_EV2_UNPLUGGED_STATES = "ev2_unplugged_states"
CONF_EV_EXTRA_VEHICLES = "ev_extra_vehicles"

# Defaults & Safety Limits
DEFAULT_TARIFF_REGION = "C"
DEFAULT_ENABLE_AGILE_FORECAST = False
DEFAULT_MANUAL_RATE_OVERRIDE = False
DEFAULT_MAX_GRID_CHARGE_SOC = 95.0
DEFAULT_WEEKLY_BALANCE_ENABLED = True
DEFAULT_SOLAR_FORECAST_ESTIMATE = "P50 (Expected)"

DEFAULT_OFFPEAK_WINDOWS: list[dict[str, object]] = [
    {"start": "23:30", "end": "05:30", "days": list(WEEKDAY_KEYS)}
]
DEFAULT_OFFPEAK_HOLD_HOURS = 1.0
DEFAULT_OFFPEAK_FINISH_BUFFER_MIN = 5
OFFPEAK_MODE_GENTLE = "Gentle (Spread)"
OFFPEAK_MODE_JIT = "Just-In-Time (Late Start)"
OFFPEAK_MODE_FULL = "Full Rate (Immediate)"
DEFAULT_OFFPEAK_CHARGE_MODE = OFFPEAK_MODE_GENTLE
DEFAULT_HARDWARE_MIN_SOC = 10.0
DEFAULT_MAX_EXPORT_RATE_KW = 10.0
DEFAULT_PHASE_OVERLOAD_KW = 7.0

# Whole-Home Main Fuse "PhaseAssist" (Brand-Agnostic 1P & 3P — v0.8.0-beta.34)
CONF_MAIN_FUSE_AMPS = "main_fuse_amps"
CONF_PHASE_ASSIST_MARGIN_PCT = "phase_assist_margin_pct"
CONF_INVERTER_PASSTHROUGH_AMPS = "inverter_passthrough_amps"
CONF_INVERTER_OFFGRID_LIMIT_KW = "inverter_offgrid_limit_kw"
CONF_INVERTER_PHASE_COUNT = "inverter_phase_count"
CONF_PHASE_ASSIST_ALERTS = "phase_assist_alerts"
DEFAULT_MAIN_FUSE_AMPS = 0.0
DEFAULT_PHASE_ASSIST_MARGIN_PCT = 90.0
DEFAULT_INVERTER_PASSTHROUGH_AMPS = 0.0
DEFAULT_INVERTER_OFFGRID_LIMIT_KW = DEFAULT_PHASE_OVERLOAD_KW
DEFAULT_INVERTER_PHASE_COUNT = "auto"
DEFAULT_PHASE_ASSIST_ALERTS = True
PHASE_ASSIST_NOMINAL_VOLTAGE_V = 230.0
PHASE_ASSIST_MIN_CHARGE_FLOOR_KW = 0.4
PHASE_ASSIST_RAMP_COOLDOWN_S = 45.0
PHASE_ASSIST_DEADBAND_KW = 0.5
PHASE_ASSIST_CLEAR_RATIO = 0.92
PHASE_ASSIST_TIER4_SUSTAINED_S = 30.0
PHASE_ASSIST_TIER4_COOLDOWN_S = 900.0

# PhaseAssist Tier 1.5 — Smart Sheddable & Opportunistic Dump Loads (v0.8.0-beta.36)
SMART_LOAD_ROLE_SHED = "shed_only"
SMART_LOAD_ROLE_DUMP = "dump_only"
SMART_LOAD_ROLE_BOTH = "both"
SMART_LOAD_PHASE_ALL = "all"
SMART_LOAD_DUMP_MIN_DWELL_S = 300.0
SMART_LOAD_SHED_RESTORE_COOLDOWN_S = 60.0
SMART_LOAD_SHED_CLEAR_RATIO = 0.90
SMART_LOAD_CLIPPED_MARGIN_KW = 0.15
CONF_SMART_LOAD1_NAME = "smart_load1_name"
CONF_SMART_LOAD1_SWITCH = "smart_load1_switch"
CONF_SMART_LOAD1_POWER_KW = "smart_load1_power_kw"
CONF_SMART_LOAD1_POWER_ENTITY = "smart_load1_power_entity"
CONF_SMART_LOAD1_PHASE = "smart_load1_phase"
CONF_SMART_LOAD1_ROLE = "smart_load1_role"
CONF_SMART_LOAD1_PRIORITY = "smart_load1_priority"
CONF_SMART_LOAD1_STAGE2_SWITCH = "smart_load1_stage2_switch"
CONF_SMART_LOAD1_STAGE2_POWER_KW = "smart_load1_stage2_power_kw"
CONF_SMART_LOAD1_STAGE3_SWITCH = "smart_load1_stage3_switch"
CONF_SMART_LOAD1_STAGE3_POWER_KW = "smart_load1_stage3_power_kw"
SMART_LOAD_STAGED_STEP_DWELL_S = 120.0

# Forward-Scheduled Deferrable Appliances (up to 4 slots · 15-minute native profiles)
DEF_APP_SLOTS = (1, 2, 3, 4)
DEF_MODE_NOTIFY_ONLY = "notify_only"
DEF_MODE_SWITCH = "switch"
DEF_MODE_BUTTON_SCRIPT = "button_script"
DEF_MODE_INTERRUPTIBLE = "interruptible"
DEF_PROFILE_MODE_AUTO = "auto"
DEF_PROFILE_MODE_PRESET = "preset"
DEF_PROFILE_MODE_CUSTOM = "custom"
DEF_NOTIFY_SHIFT_THRESHOLD_MIN = 30
DEF_NOTIFY_SHIFT_COOLDOWN_S = 1800.0
CONF_DEF_APP1_NAME = "def_app1_name"
CONF_DEF_APP1_PRESET = "def_app1_preset"
CONF_DEF_APP1_MODE = "def_app1_mode"
CONF_DEF_APP1_CONTROL_ENTITY = "def_app1_control_entity"
CONF_DEF_APP1_READY_ENTITY = "def_app1_ready_entity"
CONF_DEF_APP1_PROGRAMME_ENTITY = "def_app1_programme_entity"
CONF_DEF_APP1_POWER_ENTITY = "def_app1_power_entity"
CONF_DEF_APP1_POWER_KW = "def_app1_power_kw"
CONF_DEF_APP1_DURATION_HRS = "def_app1_duration_hrs"
CONF_DEF_APP1_EARLIEST_START = "def_app1_earliest_start"
CONF_DEF_APP1_LATEST_FINISH = "def_app1_latest_finish"
CONF_DEF_APP1_PHASE = "def_app1_phase"
CONF_DEF_APP1_RECURRING = "def_app1_recurring"
CONF_DEF_APP1_NOTIFY_ON_QUEUE = "def_app1_notify_on_queue"
CONF_DEF_APP1_NOTIFY_ON_START = "def_app1_notify_on_start"
CONF_DEF_APP1_NOTIFY_ON_SHIFT = "def_app1_notify_on_shift"
CONF_DEF_APP2_NAME = "def_app2_name"
CONF_DEF_APP2_PRESET = "def_app2_preset"
CONF_DEF_APP2_MODE = "def_app2_mode"
CONF_DEF_APP2_CONTROL_ENTITY = "def_app2_control_entity"
CONF_DEF_APP2_READY_ENTITY = "def_app2_ready_entity"
CONF_DEF_APP2_PROGRAMME_ENTITY = "def_app2_programme_entity"
CONF_DEF_APP2_POWER_ENTITY = "def_app2_power_entity"
CONF_DEF_APP2_POWER_KW = "def_app2_power_kw"
CONF_DEF_APP2_DURATION_HRS = "def_app2_duration_hrs"
CONF_DEF_APP2_EARLIEST_START = "def_app2_earliest_start"
CONF_DEF_APP2_LATEST_FINISH = "def_app2_latest_finish"
CONF_DEF_APP2_PHASE = "def_app2_phase"
CONF_DEF_APP2_RECURRING = "def_app2_recurring"
CONF_DEF_APP2_NOTIFY_ON_QUEUE = "def_app2_notify_on_queue"
CONF_DEF_APP2_NOTIFY_ON_START = "def_app2_notify_on_start"
CONF_DEF_APP2_NOTIFY_ON_SHIFT = "def_app2_notify_on_shift"
CONF_DEF_APP3_NAME = "def_app3_name"
CONF_DEF_APP3_PRESET = "def_app3_preset"
CONF_DEF_APP3_MODE = "def_app3_mode"
CONF_DEF_APP3_CONTROL_ENTITY = "def_app3_control_entity"
CONF_DEF_APP3_READY_ENTITY = "def_app3_ready_entity"
CONF_DEF_APP3_PROGRAMME_ENTITY = "def_app3_programme_entity"
CONF_DEF_APP3_POWER_ENTITY = "def_app3_power_entity"
CONF_DEF_APP3_POWER_KW = "def_app3_power_kw"
CONF_DEF_APP3_DURATION_HRS = "def_app3_duration_hrs"
CONF_DEF_APP3_EARLIEST_START = "def_app3_earliest_start"
CONF_DEF_APP3_LATEST_FINISH = "def_app3_latest_finish"
CONF_DEF_APP3_PHASE = "def_app3_phase"
CONF_DEF_APP3_RECURRING = "def_app3_recurring"
CONF_DEF_APP3_NOTIFY_ON_QUEUE = "def_app3_notify_on_queue"
CONF_DEF_APP3_NOTIFY_ON_START = "def_app3_notify_on_start"
CONF_DEF_APP3_NOTIFY_ON_SHIFT = "def_app3_notify_on_shift"
CONF_DEF_APP4_NAME = "def_app4_name"
CONF_DEF_APP4_PRESET = "def_app4_preset"
CONF_DEF_APP4_MODE = "def_app4_mode"
CONF_DEF_APP4_CONTROL_ENTITY = "def_app4_control_entity"
CONF_DEF_APP4_READY_ENTITY = "def_app4_ready_entity"
CONF_DEF_APP4_PROGRAMME_ENTITY = "def_app4_programme_entity"
CONF_DEF_APP4_POWER_ENTITY = "def_app4_power_entity"
CONF_DEF_APP4_POWER_KW = "def_app4_power_kw"
CONF_DEF_APP4_DURATION_HRS = "def_app4_duration_hrs"
CONF_DEF_APP4_EARLIEST_START = "def_app4_earliest_start"
CONF_DEF_APP4_LATEST_FINISH = "def_app4_latest_finish"
CONF_DEF_APP4_PHASE = "def_app4_phase"
CONF_DEF_APP4_RECURRING = "def_app4_recurring"
CONF_DEF_APP4_NOTIFY_ON_QUEUE = "def_app4_notify_on_queue"
CONF_DEF_APP4_NOTIFY_ON_START = "def_app4_notify_on_start"
CONF_DEF_APP4_NOTIFY_ON_SHIFT = "def_app4_notify_on_shift"

CONF_SMART_LOAD2_NAME = "smart_load2_name"
CONF_SMART_LOAD2_SWITCH = "smart_load2_switch"
CONF_SMART_LOAD2_POWER_KW = "smart_load2_power_kw"
CONF_SMART_LOAD2_POWER_ENTITY = "smart_load2_power_entity"
CONF_SMART_LOAD2_PHASE = "smart_load2_phase"
CONF_SMART_LOAD2_ROLE = "smart_load2_role"
CONF_SMART_LOAD2_PRIORITY = "smart_load2_priority"
CONF_SMART_LOAD3_NAME = "smart_load3_name"
CONF_SMART_LOAD3_SWITCH = "smart_load3_switch"
CONF_SMART_LOAD3_POWER_KW = "smart_load3_power_kw"
CONF_SMART_LOAD3_POWER_ENTITY = "smart_load3_power_entity"
CONF_SMART_LOAD3_PHASE = "smart_load3_phase"
CONF_SMART_LOAD3_ROLE = "smart_load3_role"
CONF_SMART_LOAD3_PRIORITY = "smart_load3_priority"

DEFAULT_BATTERY_SIZE_KWH = 77.0
DEFAULT_BATTERY_TEMP_C = 20.0
DEFAULT_MIN_TARGET_SOC = 20.0
DEFAULT_MAX_CHARGE_RATE_KW = 20.0
DEFAULT_IDLE_EXPORT_BUFFER_W = 100.0

DEFAULT_PEAK_BUY_GBP = 0.3426
DEFAULT_OFFPEAK_BUY_GBP = 0.066
DEFAULT_FLAT_EXPORT_GBP = 0.12
DEFAULT_STANDING_CHARGE_GBP = 0.5075
DEFAULT_ARBITRAGE_MARGIN_PCT = 10.0
DEFAULT_BATTERY_WEAR_COST_GBP = 0.02
DEFAULT_HIGH_SOC_DWELL_PENALTY_P = 0.0
DEFAULT_BATTERY_PREHEAT_ENABLED = False
DEFAULT_BATTERY_PREHEAT_TARGET_C = 12.0
DEFAULT_BATTERY_PREHEAT_LEAD_MIN = 60.0
BATTERY_PREHEAT_MIN_SLOT_KW = 2.0
BATTERY_PREHEAT_MAX_RUNTIME_MIN = 120.0
HIGH_SOC_DWELL_CAP_PCT = 90.0
DEFAULT_INVERTER_EFF = 0.96
DEFAULT_ROUND_TRIP_EFF = 0.92

DEFAULT_DAMPING_HISTORY_DAYS = 10
DEFAULT_DAMPING_DELTA_SCALE = 0.33
DEFAULT_SMART_LOAD_FORECASTER = True
DEFAULT_LOAD_FORECAST_SCALING_PCT = 100.0
DEFAULT_LOAD_DRIFT_CAP_PCT = 25.0
LOAD_HISTORY_MAX_DAYS = 56
LOAD_HEAT_BASE_C = 15.5
LOAD_COOL_BASE_C = 22.0
DEFAULT_DAILY_AUTO_OPTIMIZE_STRATEGY = False
DEFAULT_STRATEGY_APPETITE_PCT = 50.0
ANNUAL_CACHE_MAX_AGE_DAYS = 30
ANNUAL_SAVED_RUNS_MAX = 5
DEFAULT_ANNUAL_EV_WEEKLY_KWH = 60.0
DEFAULT_ANNUAL_SYSTEM_COST_GBP = 0.0
DEFAULT_ANNUAL_ELECTRICITY_INFLATION_PCT = 3.0
DEFAULT_ANNUAL_SOLAR_FADE_PCT = 0.5
DEFAULT_ANNUAL_REALITY_HAIRCUT_PCT = 8.0

# Timed Plan Overrides & Quick Presets (v0.8.0-beta.17)
PLAN_OVERRIDE_STORM_PREP = "storm_prep"
PLAN_OVERRIDE_GUESTS_HIGH_LOAD = "guests_high_load"
PLAN_OVERRIDE_HOLIDAY_AWAY = "holiday_away"
PLAN_OVERRIDE_HOLD_NO_EXPORT = "hold_no_export"
PLAN_OVERRIDE_TIMED_BOOST = "timed_boost"
PLAN_OVERRIDE_MIN_FROST_TEMP_C = 14.0

# Shadow Mode (Read-Only Learning & Paper-Trading — v0.8.0-beta.19)
CONF_START_IN_SHADOW_MODE = "start_in_shadow_mode"
DEFAULT_SHADOW_MODE = False
CONTROL_SCOPE_FULL = "Full Control (Charge & Export)"
CONTROL_SCOPE_CHARGE_ONLY = "Charge-Only (No Forced Export)"
CONTROL_SCOPE_OPTIONS: tuple[str, ...] = (
    CONTROL_SCOPE_FULL,
    CONTROL_SCOPE_CHARGE_ONLY,
)
DEFAULT_CONTROL_SCOPE = CONTROL_SCOPE_FULL
DEFAULT_SHADOW_MIN_HISTORY_DAYS = 7

DEFAULT_HEATPUMP_MODEL = "Vaillant aroTHERM plus 7kW"
DEFAULT_DESIGN_HTC = 350.0
DEFAULT_HOME_TAU = 94.0
DEFAULT_SOLAR_GAIN_GAMMA = 330.0
DEFAULT_TARGET_TEMP_OFFPEAK = 21.5
DEFAULT_TARGET_TEMP_DAY = 21.0
DEFAULT_TARGET_TEMP_COOLING = 23.0
DEFAULT_TARGET_FLOW_COOLING = 15.0
DEFAULT_HEATING_CURVE = 0.40
DEFAULT_SUMMER_CUTOFF = 17.0
DEFAULT_HP_MAX_OUTPUT_KW = 7.0
DEFAULT_DHW_SETPOINT = 50.0
DEFAULT_DHW_VOLUME_L = 300.0

DEFAULT_EV_MIN_AMPS = 6
DEFAULT_EV_MAX_AMPS = 32
DEFAULT_EV_BOOST_AMPS = 16
DEFAULT_EV_SOLAR_BUFFER_SOC = 90.0
DEFAULT_EV_TARGET_SOC = 80.0
DEFAULT_EV_CAPACITY_KWH = 64.0
DEFAULT_EV_IOG_CAP_HOURS = 6.0
DEFAULT_SMART_SLOT_CAP_HOURS = DEFAULT_EV_IOG_CAP_HOURS
DEFAULT_SMART_SLOT_WHOLE_HOUSE = True
DEFAULT_SMART_SLOT_VERIFY_EV_DRAW = True
SMART_SLOT_VERIFY_MIN_EV_KW = 0.5
SMART_SLOT_VERIFY_DURATION_SEC = 60.0
DEFAULT_SMART_SLOT_PASSIVE_WALLBOX = True
DEFAULT_FLEX_EXPORT_BONUS_P = 100.0
DEFAULT_FLEX_AUTO_JOIN_OCTOPLUS = False
DEFAULT_ENABLE_FLEX_NOTIFICATIONS = False
DEFAULT_FLEX_EVENT_NOTIFICATIONS = True
DEFAULT_FLEX_NOTIFY_LEAD_MIN = 30
OCTOPOINTS_PER_GBP = 800.0
DEFAULT_EV_MODBUS_HUB = "victron_ev"
DEFAULT_EV_MODBUS_SLAVE = 1

# Victron Modbus Holding Registers
REG_GRID_SETPOINT = 2700
REG_MIN_SOC = 2901
REG_VEBUS_SWITCH = 33
REG_VICTRON_MAX_FEED_IN = 2706
REG_VICTRON_FEED_DC_PV = 2707
REG_VICTRON_NO_FEED_AC_PV = 2708
REG_VICTRON_GEN_MANUAL_START = 3500
GRID_MODE_OFF_GRID = 2
GRID_MODE_ON_GRID = 3

# Victron EVCS Modbus Holding Registers
REG_EVCS_AC_POSITION = 5026
REG_EVCS_CONTROL_VIA_DISPLAY = 5050

# Universal 1+1 Secondary Battery / Supplemental Inverter (v0.8.0-beta.109)
CONF_ENABLE_SECONDARY_BATTERY = "enable_secondary_battery"
CONF_SEC_BATTERY_NAME = "sec_battery_name"
CONF_SEC_INVERTER_BACKEND = "sec_inverter_backend"
CONF_SEC_BATTERY_SOC = "sec_battery_soc"
CONF_SEC_BATTERY_POWER = "sec_battery_power"
CONF_SEC_PV_POWER = "sec_pv_power"
CONF_SEC_INVERT_BATTERY_POWER = "sec_invert_battery_power"
CONF_SEC_WORK_MODE_ENTITY = "sec_work_mode_entity"
CONF_SEC_MIN_SOC_ENTITY = "sec_min_soc_entity"
CONF_SEC_CHARGE_LIMIT_ENTITY = "sec_charge_power_limit_entity"
CONF_SEC_DISCHARGE_LIMIT_ENTITY = "sec_discharge_power_limit_entity"
CONF_SEC_FORCE_CHARGE_SWITCH = "sec_force_charge_switch_entity"
CONF_SEC_FORCE_DISCHARGE_SWITCH = "sec_force_discharge_switch_entity"
CONF_SEC_CONTROL_ENABLE_ENTITY = "sec_control_enable_entity"
CONF_SEC_POWER_SETPOINT_ENTITY = "sec_power_setpoint_entity"
CONF_SEC_BATTERY_CAPACITY_KWH = "sec_battery_capacity_kwh"
CONF_SEC_MAX_CHARGE_KW = "sec_max_charge_kw"
CONF_SEC_MAX_DISCHARGE_KW = "sec_max_discharge_kw"
CONF_SEC_MIN_SOC_PCT = "sec_min_soc_pct"
CONF_SEC_MAX_SOC_PCT = "sec_max_soc_pct"
CONF_SEC_EFFICIENCY_PCT = "sec_efficiency_pct"
CONF_SEC_PRIORITY_MODE = "sec_priority_mode"
CONF_SEC_WAKE_THRESHOLD_KW = "sec_wake_threshold_kw"
CONF_SEC_WIRING_POSITION = "sec_wiring_position"

SEC_PRIORITY_PRIMARY_FIRST = "primary_first"
SEC_PRIORITY_HIGHEST_EFF = "highest_efficiency"
SEC_PRIORITY_BALANCED_SOC = "balanced_soc"
SEC_WIRING_AC_IN = "ac_in"
SEC_WIRING_AC_OUT = "ac_out"

DEFAULT_SEC_BATTERY_NAME = "Secondary Battery"
DEFAULT_SEC_BATTERY_CAPACITY_KWH = 5.1
DEFAULT_SEC_MAX_CHARGE_KW = 2.5
DEFAULT_SEC_MAX_DISCHARGE_KW = 2.5
DEFAULT_SEC_MIN_SOC_PCT = 10.0
DEFAULT_SEC_MAX_SOC_PCT = 100.0
DEFAULT_SEC_EFFICIENCY_PCT = 90.0
DEFAULT_SEC_PRIORITY_MODE = SEC_PRIORITY_PRIMARY_FIRST
DEFAULT_SEC_WAKE_THRESHOLD_KW = 1.5
DEFAULT_SEC_WIRING_POSITION = SEC_WIRING_AC_IN
