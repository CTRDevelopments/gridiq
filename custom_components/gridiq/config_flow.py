"""Config flow and Options flow for GridIQ Energy Controller."""

from __future__ import annotations

from typing import Any
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_DHW_CYLINDER_TEMP,
    CONF_EBUSD_PREFIX,
    CONF_EDDI_POWER,
    CONF_ENABLE_EV,
    CONF_ENABLE_HEAT_PUMP,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER_BACKEND,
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
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_SLAVE_ID,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HOME_POWER,
    CONF_INDOOR_TEMP,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
    CONF_INVERTER_BACKEND,
    CONF_MODBUS_HUB,
    CONF_NET_COST_TODAY,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OFFPEAK_WINDOWS,
    CONF_OUTDOOR_TEMP,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SOLCAST_POLL_INTERVAL,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_VEBUS_SLAVE_ID,
    CONF_WEATHER_ENTITY,
    DEFAULT_EV_MODBUS_HUB,
    DEFAULT_EV_MODBUS_SLAVE,
    DEFAULT_HEATPUMP_MODEL,
    DEFAULT_OFFPEAK_WINDOWS,
    DOMAIN,
    EV_BACKEND_ADVISORY,
    EV_BACKEND_GENERIC,
    EV_BACKEND_VICTRON_GX,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_OCTOPUS_IOG,
    EV_WIRING_AC_IN,
    EV_WIRING_AC_OUT,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    PHASE_SINGLE,
    PHASE_THREE,
    SOLCAST_POLL_2H_DAYLIGHT,
    SOLCAST_POLL_30M,
    SOLCAST_POLL_4H_DAYLIGHT,
    SOLCAST_POLL_DISABLED,
    SOLCAST_POLL_HOURLY_30,
    SOLCAST_POLL_HOURLY_DAYLIGHT,
    WEEKDAY_KEYS,
)
from .engines.heatpump_profiles import HEATPUMP_MODEL_OPTIONS
from .engines.helpers import (
    format_offpeak_window,
    format_offpeak_windows_summary,
    normalize_hhmm,
    normalize_offpeak_windows,
)
from .engines.inverter_adapter import (
    discover_ev_vehicles,
    discover_octopus_energy_entities,
    discover_victron_evcs_entities,
    discover_victron_gx_entities,
    has_octopus_energy_integration,
    has_victron_evcs,
    has_victron_gx_integration,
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

_BACKEND_OPTIONS = [
    {
        "value": INVERTER_BACKEND_VICTRON_GX,
        "label": "Victron GX Integration (Zero-Touch Auto-Detect)",
    },
    {
        "value": INVERTER_BACKEND_MODBUS,
        "label": "Victron GX / Cerbo (Direct Modbus TCP)",
    },
    {
        "value": INVERTER_BACKEND_GENERIC,
        "label": "Other / Generic Inverter (Advisory / Manual)",
    },
]

_PHASE_OPTIONS = [
    {"value": PHASE_SINGLE, "label": "Single-Phase Supply"},
    {"value": PHASE_THREE, "label": "Three-Phase Supply (L1 / L2 / L3)"},
]

_EV_BACKEND_OPTIONS = [
    {
        "value": EV_BACKEND_VICTRON_GX,
        "label": "Victron EV Charging Station (Victron GX Auto-Detect)",
    },
    {
        "value": EV_BACKEND_GENERIC,
        "label": "Generic Home Assistant EV Charger (Switch / Current Limit)",
    },
    {
        "value": EV_BACKEND_ADVISORY,
        "label": "Monitor / Advisory Only (No Charger Writes)",
    },
]

_EV_WIRING_OPTIONS = [
    {
        "value": EV_WIRING_AC_OUT,
        "label": "AC-Out / Essential Loads (Downstream of Inverter)",
    },
    {
        "value": EV_WIRING_AC_IN,
        "label": "AC-In / Grid Side (Upstream of Inverter)",
    },
]

_EV_PHASE_OPTIONS = [
    {"value": PHASE_THREE, "label": "Three-Phase EV Charger (4.1–22 kW)"},
    {"value": PHASE_SINGLE, "label": "Single-Phase EV Charger (1.4–7.4 kW)"},
]

_EV_CONTROL_OPTIONS = [
    {
        "value": EV_CONTROL_OCTOPUS_IOG,
        "label": "Octopus IOG-Linked (Octopus schedules car; GridIQ syncs battery & solar)",
    },
    {
        "value": EV_CONTROL_GRIDIQ,
        "label": "GridIQ Smart-Managed (Hold peak; charge profitable solar & off-peak)",
    },
]

_REQUIRED_SINGLE_CORE_KEYS: tuple[str, ...] = (
    CONF_BATTERY_SOC,
    CONF_BATTERY_POWER,
    CONF_PV_POWER,
    CONF_PV_DAILY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
)

_REQUIRED_THREE_PHASE_KEYS: tuple[str, ...] = (
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
)

_REQUIRED_THREE_CORE_KEYS: tuple[str, ...] = (
    CONF_BATTERY_SOC,
    CONF_BATTERY_POWER,
    CONF_PV_POWER,
    CONF_PV_DAILY,
    *_REQUIRED_THREE_PHASE_KEYS,
)

_REQUIRED_GX_CONTROL_KEYS: tuple[str, ...] = (
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
)

_TRANSIENT_KEYS: tuple[str, ...] = (
    "rediscover_victron_gx",
    "rediscover_octopus",
    "rediscover_ev",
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


def _system_setup_schema(
    defaults: dict[str, Any], default_backend: str, default_ev: bool
) -> vol.Schema:
    """Initial setup Step 1: inverter platform choice, supply topology, and optional modules."""
    return vol.Schema(
        {
            vol.Required(
                CONF_INVERTER_BACKEND,
                default=defaults.get(CONF_INVERTER_BACKEND, default_backend),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_BACKEND_OPTIONS,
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
            vol.Required(
                CONF_ENABLE_HEAT_PUMP, default=defaults.get(CONF_ENABLE_HEAT_PUMP, False)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_ENABLE_EV, default=defaults.get(CONF_ENABLE_EV, default_ev)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_ENABLE_OFF_GRID_IDLE,
                default=defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False),
            ): selector.BooleanSelector(),
            vol.Optional("override_gx_entities", default=False): selector.BooleanSelector(),
        }
    )


def _unified_inverter_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    """Unified Inverter, Battery, Solar, Grid & ESS Control schema (all on one page)."""
    backend = str(defaults.get(CONF_INVERTER_BACKEND, INVERTER_BACKEND_MODBUS))
    is_three = defaults.get(CONF_PHASE_MODE) == PHASE_THREE
    schema: dict[Any, Any] = {}

    def _entity_key(conf_key: str) -> Any:
        if is_options:
            return vol.Optional(conf_key, description=_opt_suggested(defaults, conf_key))
        return vol.Required(conf_key, default=defaults.get(conf_key, vol.UNDEFINED))

    if is_options:
        schema[
            vol.Required(
                CONF_INVERTER_BACKEND,
                default=backend,
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_BACKEND_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        schema[vol.Optional("rediscover_victron_gx", default=False)] = (
            selector.BooleanSelector()
        )

    schema.update(
        {
            _entity_key(CONF_BATTERY_SOC): _entity_sel("sensor", "battery"),
            _entity_key(CONF_BATTERY_POWER): _entity_sel("sensor", "power"),
            _entity_key(CONF_PV_POWER): _entity_sel("sensor", "power"),
            _entity_key(CONF_PV_DAILY): _entity_sel("sensor", "energy"),
        }
    )

    # Three-phase sums L1+L2+L3 automatically for both Total Grid Power & Total Home Demand
    if is_three:
        schema.update(
            {
                _entity_key(CONF_GRID_POWER_L1): _entity_sel("sensor", "power"),
                _entity_key(CONF_GRID_POWER_L2): _entity_sel("sensor", "power"),
                _entity_key(CONF_GRID_POWER_L3): _entity_sel("sensor", "power"),
                _entity_key(CONF_PHASE_L1): _entity_sel("sensor", "power"),
                _entity_key(CONF_PHASE_L2): _entity_sel("sensor", "power"),
                _entity_key(CONF_PHASE_L3): _entity_sel("sensor", "power"),
            }
        )
    else:
        schema.update(
            {
                _entity_key(CONF_GRID_POWER): _entity_sel("sensor", "power"),
                _entity_key(CONF_HOME_POWER): _entity_sel("sensor", "power"),
            }
        )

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
        schema[
            vol.Required(
                CONF_ENABLE_OFF_GRID_IDLE,
                default=defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False),
            )
        ] = selector.BooleanSelector()

    if backend == INVERTER_BACKEND_VICTRON_GX:
        schema.update(
            {
                vol.Optional(
                    CONF_GX_GRID_SETPOINT_ENTITY,
                    description=_opt_suggested(defaults, CONF_GX_GRID_SETPOINT_ENTITY),
                ): _entity_sel("number"),
                vol.Optional(
                    CONF_GX_MIN_SOC_ENTITY,
                    description=_opt_suggested(defaults, CONF_GX_MIN_SOC_ENTITY),
                ): _entity_sel("number"),
                vol.Optional(
                    CONF_GX_VEBUS_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_GX_VEBUS_MODE_ENTITY),
                ): _entity_sel("select"),
                vol.Optional(
                    CONF_GRID_SWITCH_POSITION,
                    description=_opt_suggested(defaults, CONF_GRID_SWITCH_POSITION),
                ): _entity_sel(["sensor", "select"]),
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
                vol.Optional(
                    CONF_GRID_SWITCH_POSITION,
                    description=_opt_suggested(defaults, CONF_GRID_SWITCH_POSITION),
                ): _entity_sel("sensor"),
            }
        )

    return vol.Schema(schema)


def _tariffs_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    """Whole-house tariffs, solar forecasts, billing overrides, and non-EV load exclusions."""
    schema: dict[Any, Any] = {}
    if is_options:
        schema[vol.Optional("rediscover_octopus", default=False)] = (
            selector.BooleanSelector()
        )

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
            vol.Optional(
                CONF_AGILE_IMPORT_RATES,
                description=_opt_suggested(defaults, CONF_AGILE_IMPORT_RATES),
            ): _entity_sel(["sensor", "event"]),
            vol.Optional(
                CONF_AGILE_EXPORT_RATES,
                description=_opt_suggested(defaults, CONF_AGILE_EXPORT_RATES),
            ): _entity_sel(["sensor", "event"]),
            vol.Optional(
                CONF_OFFPEAK_SCHEDULE,
                description=_opt_suggested(defaults, CONF_OFFPEAK_SCHEDULE),
            ): _entity_sel(["schedule", "binary_sensor"]),
            vol.Optional(
                CONF_INTELLIGENT_DISPATCHING,
                description=_opt_suggested(defaults, CONF_INTELLIGENT_DISPATCHING),
            ): _entity_sel("binary_sensor"),
            vol.Optional(
                CONF_FREE_ENERGY_CALENDAR,
                description=_opt_suggested(defaults, CONF_FREE_ENERGY_CALENDAR),
            ): _entity_sel("calendar"),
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
            vol.Optional(
                CONF_EDDI_POWER,
                description=_opt_suggested(defaults, CONF_EDDI_POWER),
            ): _entity_sel("sensor", "power"),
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


def _thermal_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    schema: dict[Any, Any] = {}
    if is_options:
        schema[
            vol.Required(
                CONF_ENABLE_HEAT_PUMP, default=defaults.get(CONF_ENABLE_HEAT_PUMP, False)
            )
        ] = selector.BooleanSelector()

    schema.update(
        {
            vol.Required(
                CONF_HEATPUMP_MODEL,
                default=defaults.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=HEATPUMP_MODEL_OPTIONS,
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
                CONF_DHW_CYLINDER_TEMP,
                description=_opt_suggested(defaults, CONF_DHW_CYLINDER_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_EBUSD_PREFIX, default=defaults.get(CONF_EBUSD_PREFIX, "ebusd")
            ): selector.TextSelector(),
            vol.Optional(
                CONF_ROOM_TEMP_SENSORS, default=defaults.get(CONF_ROOM_TEMP_SENSORS, [])
            ): _entity_sel("sensor", "temperature", multiple=True),
        }
    )
    return vol.Schema(schema)


def _ev_schema(
    defaults: dict[str, Any], *, is_options: bool = False
) -> vol.Schema:
    """EV Charger, AC-Out/AC-In wiring, Modbus Display Lock (Reg 5050), IOG switch, and Vehicle 1/2 Profiles."""
    ev_backend = str(defaults.get(CONF_EV_CHARGER_BACKEND, EV_BACKEND_VICTRON_GX))
    ev_phase = str(defaults.get(CONF_EV_PHASE_MODE, defaults.get(CONF_PHASE_MODE, PHASE_THREE)))
    is_three_ev = ev_phase == PHASE_THREE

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
                    options=_EV_BACKEND_OPTIONS,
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
            ): _entity_sel("sensor"),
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
                ): _entity_sel("switch"),
                vol.Optional(
                    CONF_EV_CURRENT_LIMIT_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_CURRENT_LIMIT_ENTITY),
                ): _entity_sel("number"),
                vol.Optional(
                    CONF_EV_MODE_ENTITY,
                    description=_opt_suggested(defaults, CONF_EV_MODE_ENTITY),
                ): _entity_sel("select"),
            }
        )

    if ev_backend == EV_BACKEND_VICTRON_GX:
        schema.update(
            {
                vol.Optional(
                    CONF_EV_MODBUS_HUB,
                    description=_opt_suggested(
                        defaults, CONF_EV_MODBUS_HUB
                    ) or {"suggested_value": DEFAULT_EV_MODBUS_HUB},
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_EV_MODBUS_SLAVE_ID,
                    default=int(defaults.get(CONF_EV_MODBUS_SLAVE_ID) or DEFAULT_EV_MODBUS_SLAVE),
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

    # Octopus Intelligent Smart Charge Handoff Switch (EV solar-excess coordination)
    schema[
        vol.Optional(
            CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
            description=_opt_suggested(defaults, CONF_INTELLIGENT_SMART_CHARGE_SWITCH),
        )
    ] = _entity_sel("switch")

    # Vehicle 1 Profile
    schema.update(
        {
            vol.Optional(
                CONF_EV1_NAME,
                description=_opt_suggested(defaults, CONF_EV1_NAME),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EV1_CONTROL,
                default=defaults.get(CONF_EV1_CONTROL, EV_CONTROL_OCTOPUS_IOG),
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
            vol.Optional(
                CONF_EV1_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_WAKE_ENTITY),
            ): _entity_sel("button"),
            vol.Optional(
                CONF_EV1_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV1_REFRESH_ENTITY),
            ): _entity_sel("button"),
            vol.Optional(
                CONF_EV1_MAX_AMPS,
                default=int(defaults.get(CONF_EV1_MAX_AMPS) or 16),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
                )
            ),
            # Vehicle 2 Profile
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
            vol.Optional(
                CONF_EV2_WAKE_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_WAKE_ENTITY),
            ): _entity_sel("button"),
            vol.Optional(
                CONF_EV2_REFRESH_ENTITY,
                description=_opt_suggested(defaults, CONF_EV2_REFRESH_ENTITY),
            ): _entity_sel("button"),
            vol.Optional(
                CONF_EV2_MAX_AMPS,
                default=int(defaults.get(CONF_EV2_MAX_AMPS) or 32),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=6, max=32, step=1, unit_of_measurement="A", mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )

    return vol.Schema(schema)


class GridIQConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the multi-step setup wizard for GridIQ."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._offpeak_windows: list[dict[str, Any]] = [
            dict(w) for w in DEFAULT_OFFPEAK_WINDOWS
        ]
        self._gx_detected_count: int = 0
        self._octopus_detected_count: int = 0
        self._ev_detected_count: int = 0
        self._override_gx_entities: bool = False

    def _has_all_required_gx_entities(self) -> bool:
        core_keys = (
            _REQUIRED_THREE_CORE_KEYS
            if self._data.get(CONF_PHASE_MODE) == PHASE_THREE
            else _REQUIRED_SINGLE_CORE_KEYS
        )
        if not all(self._data.get(k) for k in core_keys):
            return False
        return all(self._data.get(k) for k in _REQUIRED_GX_CONTROL_KEYS)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 1: Choose inverter integration backend, supply topology, and optional modules."""
        gx_available = has_victron_gx_integration(self.hass)
        evcs_available = has_victron_evcs(self.hass)
        default_backend = (
            INVERTER_BACKEND_VICTRON_GX if gx_available else INVERTER_BACKEND_MODBUS
        )

        if user_input is not None:
            clean_input = dict(user_input)
            self._override_gx_entities = bool(clean_input.pop("override_gx_entities", False))
            self._data.update(clean_input)
            self._gx_detected_count = 0

            if self._data.get(CONF_INVERTER_BACKEND) == INVERTER_BACKEND_VICTRON_GX:
                discovered = discover_victron_gx_entities(self.hass)
                self._gx_detected_count = len(discovered)
                for k, v in discovered.items():
                    if not self._data.get(k):
                        self._data[k] = v

                if not self._override_gx_entities and self._has_all_required_gx_entities():
                    return await self.async_step_tariffs()

            return await self.async_step_inverter()

        detection_hint = (
            "Victron GX integration detected — GridIQ will auto-bind all battery, solar, grid, and ESS entities automatically."
            if gx_available
            else "Select your inverter control method and property supply topology to begin."
        )
        if evcs_available:
            detection_hint += " Victron EV Charging Station also detected."

        return self.async_show_form(
            step_id="user",
            data_schema=_system_setup_schema(self._data, default_backend, evcs_available),
            description_placeholders={"detection_hint": detection_hint},
        )

    async def async_step_inverter(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2: Unified Inverter, Battery, Solar, Grid & ESS Control configuration."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_tariffs()

        if self._data.get(CONF_INVERTER_BACKEND) == INVERTER_BACKEND_VICTRON_GX:
            if self._gx_detected_count > 0:
                status_msg = (
                    f"Auto-detected {self._gx_detected_count} Victron GX entities (telemetry + ESS controls). "
                    "Review or override any entity below before continuing."
                )
            else:
                status_msg = (
                    "No Victron GX entities were found in the Entity Registry yet. "
                    "Ensure the Victron GX integration is configured in Home Assistant, or select your entities manually below."
                )
        else:
            status_msg = (
                "Select your battery, solar, grid, load, and inverter control parameters."
            )

        return self.async_show_form(
            step_id="inverter",
            data_schema=_unified_inverter_schema(self._data, is_options=False),
            description_placeholders={"detection_status": status_msg},
        )

    async def async_step_tariffs(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: Tariffs, solar forecasts, Octopus auto-detect, and load exclusions."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_offpeak_periods()

        if self._octopus_detected_count == 0 and has_octopus_energy_integration(self.hass):
            octo = discover_octopus_energy_entities(self.hass)
            self._octopus_detected_count = len(octo)
            for k, v in octo.items():
                if not self._data.get(k):
                    self._data[k] = v

        octopus_hint = (
            f"Auto-detected {self._octopus_detected_count} Octopus Energy entities below."
            if self._octopus_detected_count > 0
            else "Map your solar forecast, dynamic tariff rate sensors, billing overrides, and non-battery loads."
        )

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(self._data, is_options=False),
            description_placeholders={"octopus_hint": octopus_hint},
        )

    async def async_step_offpeak_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 4: Manage self-contained off-peak periods."""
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
        """Step 5 (Conditional): Heat pump thermal modeling & weather forecast."""
        if user_input is not None:
            self._data.update(user_input)
            if self._data.get(CONF_ENABLE_EV):
                return await self.async_step_ev()
            return self._create_gridiq_entry()

        return self.async_show_form(
            step_id="thermal",
            data_schema=_thermal_schema(self._data, is_options=False),
        )

    async def async_step_ev(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 6 (Conditional): EV Charger, Modbus Display Lock & Vehicle Profiles."""
        if user_input is not None:
            clean = dict(user_input)
            for amp_key in (CONF_EV1_MAX_AMPS, CONF_EV2_MAX_AMPS, CONF_EV_MODBUS_SLAVE_ID):
                if clean.get(amp_key) is not None:
                    clean[amp_key] = int(clean[amp_key])
            self._data.update(clean)
            return self._create_gridiq_entry()

        if self._ev_detected_count == 0:
            evcs_found = discover_victron_evcs_entities(self.hass)
            veh_found = discover_ev_vehicles(self.hass)
            merged_found = {**evcs_found, **veh_found}
            self._ev_detected_count = len(merged_found)
            for k, v in merged_found.items():
                if not self._data.get(k):
                    self._data[k] = v

        ev_hint = (
            f"Auto-detected {self._ev_detected_count} EV charger & vehicle entities (including supply phase detection). "
            "Confirm your wiring position (AC-Out vs AC-In), Modbus Display Lock settings, and vehicle profiles below."
            if self._ev_detected_count > 0
            else "Configure your EV charger backend, wiring position, and connected vehicle profiles."
        )

        return self.async_show_form(
            step_id="ev",
            data_schema=_ev_schema(self._data, is_options=False),
            description_placeholders={"ev_hint": ev_hint},
        )

    def _create_gridiq_entry(self) -> FlowResult:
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
        return {**self.config_entry.data, **self.config_entry.options, **self._updated}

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
        menu_options = [
            "inverter",
            "tariffs",
            "offpeak_periods",
            "thermal",
            "ev",
        ]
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
        """Unified Inverter, Battery, Solar, Grid & ESS Controls page."""
        current = self._current_config()
        errors: dict[str, str] = {}

        if user_input is not None:
            prev_backend = str(current.get(CONF_INVERTER_BACKEND, INVERTER_BACKEND_MODBUS))
            new_backend = str(user_input.get(CONF_INVERTER_BACKEND, prev_backend))
            prev_phase = str(current.get(CONF_PHASE_MODE, PHASE_SINGLE))
            new_phase = str(user_input.get(CONF_PHASE_MODE, prev_phase))
            rediscover = bool(user_input.get("rediscover_victron_gx", False))

            visible_optional: list[str] = [
                CONF_BATTERY_SOC,
                CONF_BATTERY_POWER,
                CONF_PV_POWER,
                CONF_PV_DAILY,
                CONF_GRID_SWITCH_POSITION,
            ]
            if prev_phase == PHASE_THREE:
                visible_optional.extend(_REQUIRED_THREE_PHASE_KEYS)
            else:
                visible_optional.extend((CONF_GRID_POWER, CONF_HOME_POWER))

            if prev_backend == INVERTER_BACKEND_VICTRON_GX:
                visible_optional.extend(_REQUIRED_GX_CONTROL_KEYS)

            self._store_step(user_input, tuple(visible_optional))

            # Clear legacy manual daily grid meters so built-in GridIQ integrators run cleanly
            self._updated[CONF_GRID_IMPORT_DAILY] = None
            self._updated[CONF_GRID_EXPORT_DAILY] = None

            if rediscover and new_backend == INVERTER_BACKEND_VICTRON_GX:
                discovered = discover_victron_gx_entities(self.hass)
                self._updated.update(discovered)
                return self.async_show_form(
                    step_id="inverter",
                    data_schema=_unified_inverter_schema(
                        self._current_config(), is_options=True
                    ),
                )

            if new_backend != prev_backend or new_phase != prev_phase:
                if new_backend == INVERTER_BACKEND_VICTRON_GX:
                    discovered = discover_victron_gx_entities(self.hass)
                    merged_pre = self._current_config()
                    for k, v in discovered.items():
                        if not merged_pre.get(k):
                            self._updated[k] = v
                return self.async_show_form(
                    step_id="inverter",
                    data_schema=_unified_inverter_schema(
                        self._current_config(), is_options=True
                    ),
                )

            merged = self._current_config()
            required_keys = (
                _REQUIRED_THREE_CORE_KEYS
                if new_phase == PHASE_THREE
                else _REQUIRED_SINGLE_CORE_KEYS
            )
            for req_key in required_keys:
                if not merged.get(req_key):
                    errors[req_key] = "required_entity"

            if not errors:
                return await self.async_step_section_saved()

            current = merged

        return self.async_show_form(
            step_id="inverter",
            data_schema=_unified_inverter_schema(current, is_options=True),
            errors=errors,
        )

    async def async_step_tariffs(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Whole-house tariffs, forecasts, Octopus Energy auto-populate, and diverter exclusions."""
        current = self._current_config()
        if user_input is not None:
            rediscover_octo = bool(user_input.get("rediscover_octopus", False))
            self._store_step(
                user_input,
                (
                    CONF_SOLCAST_TODAY,
                    CONF_SOLCAST_TOMORROW,
                    CONF_AGILE_IMPORT_RATES,
                    CONF_AGILE_EXPORT_RATES,
                    CONF_OFFPEAK_SCHEDULE,
                    CONF_INTELLIGENT_DISPATCHING,
                    CONF_FREE_ENERGY_CALENDAR,
                    CONF_ACTUAL_SPEND_TODAY,
                    CONF_ACTUAL_REBATE_TODAY,
                    CONF_NET_COST_TODAY,
                    CONF_EDDI_POWER,
                ),
            )
            if rediscover_octo:
                octo = discover_octopus_energy_entities(self.hass)
                self._updated.update(octo)
                return self.async_show_form(
                    step_id="tariffs",
                    data_schema=_tariffs_schema(
                        self._current_config(), is_options=True
                    ),
                )
            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(current, is_options=True),
        )

    async def async_step_offpeak_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage off-peak charging windows."""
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
        current = self._current_config()
        if user_input is not None:
            self._store_step(
                user_input,
                (
                    CONF_WEATHER_ENTITY,
                    CONF_INDOOR_TEMP,
                    CONF_OUTDOOR_TEMP,
                    CONF_HEAT_PUMP_POWER,
                    CONF_DHW_CYLINDER_TEMP,
                    CONF_EBUSD_PREFIX,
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
        """EV Charging, Victron EVCS auto-discovery, Display Lock (Reg 5050), and Vehicles."""
        current = self._current_config()
        if user_input is not None:
            prev_backend = str(current.get(CONF_EV_CHARGER_BACKEND, EV_BACKEND_VICTRON_GX))
            new_backend = str(user_input.get(CONF_EV_CHARGER_BACKEND, prev_backend))
            prev_phase = str(
                current.get(CONF_EV_PHASE_MODE, current.get(CONF_PHASE_MODE, PHASE_THREE))
            )
            new_phase = str(user_input.get(CONF_EV_PHASE_MODE, prev_phase))
            rediscover_ev = bool(user_input.get("rediscover_ev", False))

            visible_optional: list[str] = [
                CONF_EV_POWER,
                CONF_EV_STATUS_ENTITY,
                CONF_EV_SESSION_ENERGY_ENTITY,
                CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
                CONF_EV1_NAME,
                CONF_EV1_PLUGGED_ENTITY,
                CONF_EV1_SOC_ENTITY,
                CONF_EV1_TRACKER_ENTITY,
                CONF_EV1_WAKE_ENTITY,
                CONF_EV1_REFRESH_ENTITY,
                CONF_EV2_NAME,
                CONF_EV2_PLUGGED_ENTITY,
                CONF_EV2_SOC_ENTITY,
                CONF_EV2_TRACKER_ENTITY,
                CONF_EV2_WAKE_ENTITY,
                CONF_EV2_REFRESH_ENTITY,
            ]
            if prev_phase == PHASE_THREE:
                visible_optional.extend(
                    (CONF_EV_POWER_L1, CONF_EV_POWER_L2, CONF_EV_POWER_L3)
                )
            if prev_backend != EV_BACKEND_ADVISORY:
                visible_optional.extend(
                    (
                        CONF_EV_CHARGE_SWITCH_ENTITY,
                        CONF_EV_CURRENT_LIMIT_ENTITY,
                        CONF_EV_MODE_ENTITY,
                    )
                )
            if prev_backend == EV_BACKEND_VICTRON_GX:
                visible_optional.extend(
                    (CONF_EV_MODBUS_HUB, CONF_EV_DISPLAY_CONTROL_SENSOR)
                )

            self._store_step(user_input, tuple(visible_optional))

            for int_key in (CONF_EV1_MAX_AMPS, CONF_EV2_MAX_AMPS, CONF_EV_MODBUS_SLAVE_ID):
                if self._updated.get(int_key) is not None:
                    self._updated[int_key] = int(self._updated[int_key])

            # One-click auto-populate Victron EVCS + Tesla/Porsche vehicle profiles in-place
            if rediscover_ev:
                if new_backend == EV_BACKEND_VICTRON_GX:
                    self._updated.update(discover_victron_evcs_entities(self.hass))
                self._updated.update(discover_ev_vehicles(self.hass))
                return self.async_show_form(
                    step_id="ev",
                    data_schema=_ev_schema(self._current_config(), is_options=True),
                )

            # Refresh form in-place if EV charger backend or phase count changed
            if new_backend != prev_backend or new_phase != prev_phase:
                if new_backend == EV_BACKEND_VICTRON_GX:
                    found = discover_victron_evcs_entities(self.hass)
                    merged_pre = self._current_config()
                    for k, v in found.items():
                        if not merged_pre.get(k):
                            self._updated[k] = v
                return self.async_show_form(
                    step_id="ev",
                    data_schema=_ev_schema(self._current_config(), is_options=True),
                )

            return await self.async_step_section_saved()

        return self.async_show_form(
            step_id="ev",
            data_schema=_ev_schema(current, is_options=True),
        )
