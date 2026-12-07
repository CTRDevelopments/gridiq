"""Constants and configuration keys for the GridIQ integration."""

DOMAIN = "gridiq"
VERSION = "0.3.6"
FRONTEND_SCRIPT_URL = "/gridiq/gridiq-card.js"

STORAGE_KEY = f"{DOMAIN}.storage"
STORAGE_VERSION = 1

# Topology & Feature Flags
CONF_PHASE_MODE = "phase_mode"
PHASE_SINGLE = "single_phase"
PHASE_THREE = "three_phase"

CONF_ENABLE_HEAT_PUMP = "enable_heat_pump"
CONF_ENABLE_OFF_GRID_IDLE = "enable_off_grid_idle"

# Core Telemetry Entities
CONF_BATTERY_SOC = "battery_soc"
CONF_BATTERY_POWER = "battery_power"
CONF_PV_POWER = "pv_power"
CONF_PV_DAILY = "pv_daily"
CONF_GRID_POWER = "grid_power"
CONF_GRID_IMPORT_DAILY = "grid_import_daily"
CONF_GRID_EXPORT_DAILY = "grid_export_daily"
CONF_HOME_POWER = "home_power"
CONF_EV_POWER = "ev_power"
CONF_EDDI_POWER = "eddi_power"

# Three-Phase Load Entities (Optional unless Three-Phase selected)
CONF_PHASE_L1 = "phase_l1"
CONF_PHASE_L2 = "phase_l2"
CONF_PHASE_L3 = "phase_l3"

# Tariffs, Metering & Forecasts
CONF_SOLCAST_TODAY = "solcast_today"
CONF_SOLCAST_TOMORROW = "solcast_tomorrow"
CONF_SOLCAST_POLL_INTERVAL = "solcast_poll_interval"
CONF_AGILE_IMPORT_RATES = "agile_import_rates"
CONF_AGILE_EXPORT_RATES = "agile_export_rates"
CONF_OFFPEAK_SCHEDULE = "offpeak_schedule"
CONF_OFFPEAK_WINDOWS = "offpeak_windows"
CONF_INTELLIGENT_DISPATCHING = "intelligent_dispatching"
CONF_FREE_ENERGY_CALENDAR = "free_energy_calendar"
CONF_ACTUAL_SPEND_TODAY = "actual_spend_today"
CONF_ACTUAL_REBATE_TODAY = "actual_rebate_today"
CONF_NET_COST_TODAY = "net_cost_today"

# Self-Contained Off-Peak Window Defaults
WEEKDAY_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_OFFPEAK_WINDOWS: list[dict[str, object]] = [
    {
        "start": "23:30",
        "end": "05:30",
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    }
]

# Solcast Forecast Polling Schedules
SOLCAST_POLL_DISABLED = "disabled"
SOLCAST_POLL_30M = "30m"
SOLCAST_POLL_HOURLY_30 = "60m_at_30"
SOLCAST_POLL_HOURLY_DAYLIGHT = "60m_daylight"
SOLCAST_POLL_2H_DAYLIGHT = "120m_daylight"
SOLCAST_POLL_4H_DAYLIGHT = "240m_daylight"

# Inverter / Modbus Control Interface
CONF_MODBUS_HUB = "modbus_hub"
CONF_GX_SLAVE_ID = "gx_slave_id"
CONF_VEBUS_SLAVE_ID = "vebus_slave_id"
CONF_GRID_SWITCH_POSITION = "grid_switch_position"

# Heat Pump & Thermal Envelope Entities (Optional Module)
CONF_WEATHER_ENTITY = "weather_entity"
CONF_INDOOR_TEMP = "indoor_temp"
CONF_OUTDOOR_TEMP = "outdoor_temp"
CONF_HEAT_PUMP_POWER = "heat_pump_power"
CONF_DHW_CYLINDER_TEMP = "dhw_cylinder_temp"
CONF_EBUSD_PREFIX = "ebusd_prefix"
CONF_ROOM_TEMP_SENSORS = "room_temp_sensors"

# Victron Modbus Registers
REG_GRID_SETPOINT = 2700
REG_MIN_SOC = 2901
REG_VEBUS_SWITCH = 33
VEBUS_OFF_GRID = 2
VEBUS_ON_GRID = 3

# Default Tuning Parameters (Migrated to Native Number/Select/Switch Entities)
DEFAULT_BATTERY_SIZE_KWH = 77.0
DEFAULT_MIN_TARGET_SOC = 20.0
DEFAULT_HARDWARE_MIN_SOC = 10.0
DEFAULT_MAX_CHARGE_RATE_KW = 20.0
DEFAULT_MAX_EXPORT_RATE_KW = 10.0
DEFAULT_OFFPEAK_HOLD_HOURS = 1.0
DEFAULT_FREE_ENERGY_CAP_KWH = 0.0
DEFAULT_IDLE_EXPORT_BUFFER_W = 100.0
DEFAULT_SOLAR_DERATE_PCT = 80.0
DEFAULT_PHASE_OVERLOAD_KW = 7.0

DEFAULT_PEAK_BUY_GBP = 0.3426
DEFAULT_OFFPEAK_BUY_GBP = 0.0660
DEFAULT_FLAT_EXPORT_GBP = 0.1200
DEFAULT_STANDING_CHARGE_GBP = 0.5075
DEFAULT_ARBITRAGE_MARGIN_PCT = 10.0
DEFAULT_BATTERY_WEAR_COST_GBP = 0.0200
DEFAULT_ROUND_TRIP_EFF = 0.90
DEFAULT_CONFIDENCE_BIAS = 50.0

DEFAULT_OPT_WEIGHT_EXPORT = 4.0
DEFAULT_OPT_WEIGHT_SOC = 1.0
DEFAULT_DAMPING_HISTORY_DAYS = 10
DEFAULT_DAMPING_DELTA_SCALE = 0.33

# Thermal Defaults
DEFAULT_DESIGN_HTC = 350.0
DEFAULT_HOME_TAU = 94.0
DEFAULT_SOLAR_GAIN_GAMMA = 330.0
DEFAULT_TARGET_TEMP_OFFPEAK = 21.5
DEFAULT_TARGET_TEMP_DAY = 21.0
DEFAULT_TARGET_TEMP_COOLING = 23.0
DEFAULT_HEATING_CURVE = 0.40
DEFAULT_SUMMER_CUTOFF = 17.0
DEFAULT_HP_MAX_OUTPUT_KW = 7.0
DEFAULT_DHW_SETPOINT = 50.0
DEFAULT_DHW_VOLUME_L = 300.0

STRATEGIES = [
    "Go + Agile Export (Hybrid)",
    "Intelligent Go + Outgoing Octopus",
    "Pure Agile (Import + Export)",
]

ROOM_MOD_MODES = ["Active", "Expanded", "Inactive"]
