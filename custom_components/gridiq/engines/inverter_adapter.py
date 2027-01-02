"""Hardware adapter bridge & supplier-agnostic discovery helpers for GridIQ engines."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..adapters.base import (
    BaseChargerAdapter,
    BaseInverterAdapter,
    ChargerIntent,
    ChargerIntentType,
    ChargerTelemetry,
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
    has_any_platform,
)
from ..adapters.discovery import (
    collect_platform_candidates,
    has_token,
    match_best_entity,
    read_float,
    read_str,
)
from ..adapters.inverters.base_ha_entity import BaseHAEntityInverterAdapter
from ..adapters.inverters.goodwe import (
    _GOODWE_EMS_OPTIONS,
    _GOODWE_OP_OPTIONS,
)
from ..adapters.inverters.solax_modbus import (
    _MODE1_OPTIONS,
    _WORK_MODE_OPTIONS,
    resolve_effective_charge_kw,
    resolve_effective_export_kw,
    resolve_select_option,
)
from ..adapters.inverters.victron_gx import snap_victron_min_soc
from ..adapters.registry import (
    discover_all_vehicles,
    get_charger_adapter,
    get_inverter_adapter,
    get_vehicle_adapter,
    resolve_charger_adapter,
    resolve_inverter_adapter,
)
from ..adapters.vehicles.base_vehicle import (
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
from .helpers import reconcile_baseline_field
from ..const import (
    CONF_BATTERY_SOC,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_PHASE_L3,
    CONF_PHASE_L2,
    CONF_PHASE_L1,
    CONF_HOME_POWER,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EV1_ADAPTER,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_ADAPTER,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODE_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_MODE_OPT_FORCE_DISCHARGE,
    CONF_MODE_OPT_FORCE_CHARGE,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
    CONF_GIV_ECO_SWITCH_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_ECO_SOC_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_OCTOPLUS_POINTS_ENTITY,
    CONF_POWER_DOWN_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_OUTAGE_SENSOR,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_SMART_SLOT_SENSOR,
    CONF_SMART_CHARGE_SWITCH,
    CONF_MIN_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SOLAX_BATTERY_HEATING_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_STANDING_CHARGE_SENSOR,
    CONF_WORK_MODE_ENTITY,
    CONF_SOLAX_HEATING_END1_ENTITY,
    CONF_SOLAX_HEATING_START1_ENTITY,
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SUNSYNK_PROG2_TIME_ENTITY,
    CONF_SUNSYNK_PROG1_TIME_ENTITY,
    CONF_LUX_DISCHARGE_END1,
    CONF_LUX_DISCHARGE_START1,
    CONF_LUX_AC_CHARGE_END1,
    CONF_LUX_AC_CHARGE_START1,
    CONF_GIV_DISCHARGE_END1,
    CONF_GIV_DISCHARGE_START1,
    CONF_GIV_CHARGE_END1,
    CONF_GIV_CHARGE_START1,
    CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
    EV_BACKEND_OHME,
    EV_BACKEND_VICTRON_GX,
    GOODWE_CTRL_EMS,
    INVERTER_BACKEND_FOXESS,
    INVERTER_BACKEND_GIVENERGY,
    INVERTER_BACKEND_GOODWE,
    INVERTER_BACKEND_LUXPOWER,
    INVERTER_BACKEND_SIGENERGY,
    INVERTER_BACKEND_SOLAREDGE,
    INVERTER_BACKEND_SOLAX_MODBUS,
    CONF_ANKER_POWER_DIRECTION_ENTITY,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    GRID_MODE_ON_GRID,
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
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    SOLAX_FAMILY_BACKENDS,
    SUNSYNK_DEYE_BACKENDS,
    SOLAX_CTRL_MODE1,
    SOLAX_CTRL_SOFAR_PASSIVE,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_OCTOPUS_PLATFORMS: tuple[str, ...] = ("octopus_energy",)
_EDF_PLATFORMS: tuple[str, ...] = ("edfenergy_uk", "edf_energy")
_EON_PLATFORMS: tuple[str, ...] = ("eon_next_home",)
_SUPPLIER_ENERGY_PLATFORMS: tuple[str, ...] = (
    *_OCTOPUS_PLATFORMS,
    *_EDF_PLATFORMS,
    *_EON_PLATFORMS,
)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "charge_station",
    "charging_station",
)


def _record_expected_write(
    coordinator: GridIQCoordinator,
    conf_key: str,
    expected: Any,
    *,
    adapter: str | None = None,
) -> None:
    """Inform the conflict monitor of an outgoing GridIQ adapter write."""
    monitor = getattr(coordinator, "conflict_monitor", None)
    if monitor is None:
        return
    eid = coordinator.config.get(conf_key)
    if not eid:
        return
    monitor.record_expected_write(
        entity_id=str(eid),
        expected=expected,
        adapter=adapter,
    )


def _record_grid_mode_expected(
    coordinator: GridIQCoordinator, expected: Any
) -> None:
    """Record VE.Bus mode expectation on the writable GX select (never double-watch read-only sensor)."""
    if coordinator.config.get(CONF_GX_VEBUS_MODE_ENTITY):
        _record_expected_write(
            coordinator, CONF_GX_VEBUS_MODE_ENTITY, expected, adapter="inverter"
        )
    else:
        _record_expected_write(
            coordinator, CONF_GRID_SWITCH_POSITION, expected, adapter="inverter"
        )


_EXTRA_BASELINE_KEYS_BY_BACKEND: dict[str, tuple[str, ...]] = {
    INVERTER_BACKEND_SIGENERGY: (
        CONF_SIGEN_REMOTE_EMS_SWITCH,
        CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
    ),
    INVERTER_BACKEND_FOXESS: (
        CONF_FOX_MAX_SOC_ENTITY,
    ),
    INVERTER_BACKEND_GIVENERGY: (
        CONF_GIV_CHARGE_START1,
        CONF_GIV_CHARGE_END1,
        CONF_GIV_DISCHARGE_START1,
        CONF_GIV_DISCHARGE_END1,
        CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
        CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
        CONF_GIV_PAUSE_MODE_ENTITY,
        CONF_GIV_ECO_SWITCH_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_LUXPOWER: (
        CONF_LUX_AC_CHARGE_START1,
        CONF_LUX_AC_CHARGE_END1,
        CONF_LUX_DISCHARGE_START1,
        CONF_LUX_DISCHARGE_END1,
        CONF_LUX_AC_CHARGE_SOC_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_SOLAREDGE: (
        CONF_SE_CONTROL_MODE_ENTITY,
        CONF_SE_AC_CHARGE_POLICY_ENTITY,
    ),
    INVERTER_BACKEND_GOODWE: (
        CONF_GOODWE_ECO_SOC_ENTITY,
        CONF_GOODWE_ECO_POWER_ENTITY,
    ),
    INVERTER_BACKEND_ANKER_SOLIX: (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_MARSTEK_VENUS: (
        CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_ZENDURE_SOLARFLOW: (
        CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    ),
    INVERTER_BACKEND_ECOFLOW: (
        CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_HUAWEI_SOLAR: (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_FRONIUS: (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_ENPHASE_ENVOY: (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
    ),
    INVERTER_BACKEND_TESLA_POWERWALL: (
        CONF_FORCE_CHARGE_SWITCH_ENTITY,
        CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    ),
}
for _sun_id in SUNSYNK_DEYE_BACKENDS:
    _EXTRA_BASELINE_KEYS_BY_BACKEND[_sun_id] = (
        CONF_SUNSYNK_PROG1_TIME_ENTITY,
        CONF_SUNSYNK_PROG2_TIME_ENTITY,
        CONF_SUNSYNK_USE_TIMER_ENTITY,
        CONF_SUNSYNK_SOLAR_SELL_ENTITY,
        CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    )
for _sx_id in SOLAX_FAMILY_BACKENDS:
    _EXTRA_BASELINE_KEYS_BY_BACKEND[_sx_id] = (
        CONF_SOLAX_BATTERY_HEATING_ENTITY,
        CONF_SOLAX_HEATING_START1_ENTITY,
        CONF_SOLAX_HEATING_END1_ENTITY,
    )


def _norm_extra_hhmm(raw: Any) -> str | None:
    """Normalize time/select slot string to HH:MM for comparison."""
    s = str(raw or "").strip()
    if not s or ":" not in s:
        return None
    parts = s.split(":")
    try:
        hh = int(parts[0])
        mm = int(parts[1])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    except (ValueError, IndexError):
        return None
    return None


def _read_extra_entity_val(hass: HomeAssistant, eid: str) -> Any:
    """Read current available value of an auxiliary entity (float for numbers, str for switches/selects/times)."""
    raw = _read_avail_state_str(hass, eid)
    if raw is None:
        return None
    dom = eid.split(".", 1)[0]
    if dom in ("number", "input_number"):
        try:
            return round(float(raw), 3)
        except (ValueError, TypeError):
            return None
    if dom in ("switch", "input_boolean"):
        return "on" if raw.lower() in ("on", "true", "1", "enabled", "enable", "yes") else "off"
    return raw


_FORCED_OVERRIDE_WORK_MODE_TOKENS: dict[str, tuple[str, ...]] = {
    INVERTER_BACKEND_SIGENERGY: (
        "command charging",
        "command discharging",
    ),
    INVERTER_BACKEND_FOXESS: (
        "force charge",
        "forced charge",
        "force discharge",
        "forced discharge",
    ),
    INVERTER_BACKEND_GOODWE: (
        "charge_pv",
        "charge pv",
        "buy_power",
        "buy power",
        "charge_battery",
        "charge battery",
        "charge_bat",
        "import_ac",
        "import ac",
        "discharge_pv",
        "discharge pv",
        "sell_power",
        "sell power",
        "export_ac",
        "export ac",
        "discharge_battery",
        "discharge battery",
        "eco_charge",
        "eco charge",
        "eco_discharge",
        "eco discharge",
    ),
    INVERTER_BACKEND_SOLAREDGE: (
        "charge from solar power and grid",
        "charge from solar power & grid",
        "charge from pv and ac",
        "charge from solar and grid",
        "charge from pv + ac",
        "discharge to maximize export",
        "discharge to maximise export",
        "maximize export",
        "maximise export",
    ),
    INVERTER_BACKEND_GIVENERGY: (
        "timed export",
        "timed discharge",
        "force charge",
        "forced charge",
        "force discharge",
        "forced discharge",
    ),
    INVERTER_BACKEND_MARSTEK_VENUS: (
        "force_charge",
        "force charge",
        "force_discharge",
        "force discharge",
        "manual",
    ),
    INVERTER_BACKEND_ZENDURE_SOLARFLOW: (
        "input",
        "input mode",
        "ac_input",
        "charge",
    ),
    INVERTER_BACKEND_HOYMILES_MS_A2: (
        "mqtt_ctrl",
        "tou_plan",
    ),
    INVERTER_BACKEND_SESSY: (
        "api",
        "power_strategy_api",
    ),
    INVERTER_BACKEND_ECOFLOW: (
        "charge",
        "discharge",
        "force_charge",
        "force_discharge",
    ),
    INVERTER_BACKEND_HUAWEI_SOLAR: (
        "fully_fed_to_grid",
        "fully fed to grid",
    ),
    INVERTER_BACKEND_FRONIUS: (
        "force_charge",
        "force charge",
        "force_discharge",
        "force discharge",
    ),
}
for _sx_b in SOLAX_FAMILY_BACKENDS:
    _FORCED_OVERRIDE_WORK_MODE_TOKENS[_sx_b] = (
        "force charge",
        "forced charge",
        "force discharge",
        "forced discharge",
        "force time use",
    )

_GENERIC_FORCED_WORK_MODE_TOKENS: tuple[str, ...] = (
    "force charge",
    "forced charge",
    "force discharge",
    "forced discharge",
    "command charging",
    "command discharging",
)


def is_forced_override_work_mode(
    adapter_id: str,
    raw_mode: str | None,
    config: dict[str, Any] | None = None,
) -> bool:
    """Return True when raw_mode is an active forced-charge / forced-discharge override
    that should never be saved or restored as an unmanaged resting baseline.

    Passive resting modes (Self-Use, Maximum Self Consumption, Standby, Back-up,
    Feed-in First, Time of Use, Eco, Off, etc.) always return False and are preserved verbatim.
    """
    mode_l = str(raw_mode or "").strip().lower()
    if not mode_l:
        return False
    tokens = _FORCED_OVERRIDE_WORK_MODE_TOKENS.get(adapter_id, _GENERIC_FORCED_WORK_MODE_TOKENS)
    if any(tok in mode_l for tok in tokens):
        return True
    if config:
        for opt_k in (CONF_MODE_OPT_FORCE_CHARGE, CONF_MODE_OPT_FORCE_DISCHARGE):
            cfg_opt = str(config.get(opt_k) or "").strip().lower()
            if cfg_opt and mode_l == cfg_opt:
                return True
    return False


def _resolve_safe_passive_self_use_mode(
    hass: HomeAssistant,
    adapter: BaseInverterAdapter,
    cfg: dict[str, Any],
    wm_eid: str,
) -> str | None:
    """Resolve the active adapter's safe passive Self-Use option on wm_eid."""
    if not wm_eid:
        return None
    if adapter.adapter_id == INVERTER_BACKEND_SIGENERGY and hasattr(adapter, "resolve_ems_option"):
        return adapter.resolve_ems_option(hass, cfg, wm_eid, InverterIntentType.SELF_USE)
    if adapter.adapter_id == INVERTER_BACKEND_SOLAREDGE and hasattr(adapter, "resolve_mode_option"):
        return adapter.resolve_mode_option(hass, wm_eid, InverterIntentType.SELF_USE)
    if adapter.adapter_id == INVERTER_BACKEND_FOXESS:
        return resolve_select_option(hass, wm_eid, ("self use", "self-use", "selfuse"))
    if adapter.adapter_id == INVERTER_BACKEND_GIVENERGY:
        return resolve_select_option(hass, wm_eid, ("eco", "self consumption", "dynamic"))
    if adapter.adapter_id == INVERTER_BACKEND_GOODWE:
        gw_m = adapter._effective_control_method(cfg) if hasattr(adapter, "_effective_control_method") else ""
        opts = _GOODWE_EMS_OPTIONS["self_use"] if gw_m == GOODWE_CTRL_EMS else _GOODWE_OP_OPTIONS["self_use"]
        return resolve_select_option(hass, wm_eid, opts)
    if adapter.adapter_id in SOLAX_FAMILY_BACKENDS:
        return resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS["self_use"])
    if adapter.adapter_id == INVERTER_BACKEND_MARSTEK_VENUS:
        return resolve_select_option(hass, wm_eid, ("anti_feed", "anti-feed", "self_consumption", "auto"))
    if adapter.adapter_id == INVERTER_BACKEND_ZENDURE_SOLARFLOW:
        return resolve_select_option(hass, wm_eid, ("auto", "standby", "output"))
    if adapter.adapter_id == INVERTER_BACKEND_HOYMILES_MS_A2:
        return resolve_select_option(hass, wm_eid, ("general", "auto"))
    if adapter.adapter_id == INVERTER_BACKEND_SESSY:
        return resolve_select_option(hass, wm_eid, ("power_strategy_nom", "nom", "power_strategy_idle", "idle"))
    if adapter.adapter_id == INVERTER_BACKEND_ECOFLOW:
        return resolve_select_option(hass, wm_eid, ("automatic", "self-use", "self_use", "prioritize power supply", "auto"))
    if adapter.adapter_id == INVERTER_BACKEND_HUAWEI_SOLAR:
        return resolve_select_option(hass, wm_eid, ("maximise_self_consumption", "maximum_self_consumption", "self_consumption"))
    if adapter.adapter_id == INVERTER_BACKEND_FRONIUS:
        return resolve_select_option(hass, wm_eid, ("automatic", "auto", "self_consumption"))
    if adapter.adapter_id == INVERTER_BACKEND_ENPHASE_ENVOY:
        return resolve_select_option(hass, wm_eid, ("self_consumption", "self-consumption"))
    if adapter.adapter_id == INVERTER_BACKEND_TESLA_POWERWALL:
        return resolve_select_option(hass, wm_eid, ("self_consumption", "self-powered"))
    if hasattr(adapter, "_resolve_mode_option"):
        return adapter._resolve_mode_option(hass, cfg, wm_eid, InverterIntentType.SELF_USE)
    return None


def sanitize_baseline_work_mode(
    hass: HomeAssistant,
    adapter: BaseInverterAdapter,
    cfg: dict[str, Any],
    wm_eid: str,
    raw_mode: str | None,
) -> tuple[str | None, bool]:
    """Replace an active forced-override work mode with the adapter's safe passive Self-Use mode.

    Returns (sanitized_mode, was_sanitized). Passive user modes are returned untouched.
    """
    if not raw_mode or not is_forced_override_work_mode(adapter.adapter_id, raw_mode, cfg):
        return raw_mode, False
    safe_opt = _resolve_safe_passive_self_use_mode(hass, adapter, cfg, wm_eid)
    if safe_opt:
        _LOGGER.info(
            "GridIQ baseline (%s): refusing to save/restore active forced mode '%s' on %s — "
            "substituting safe passive mode '%s'",
            adapter.adapter_id,
            raw_mode,
            wm_eid,
            safe_opt,
        )
        return safe_opt, True
    _LOGGER.info(
        "GridIQ baseline (%s): skipping active forced mode '%s' on %s (no passive Self-Use option found)",
        adapter.adapter_id,
        raw_mode,
        wm_eid,
    )
    return None, True


def capture_inverter_baseline(coordinator: GridIQCoordinator) -> tuple[dict[str, Any], bool]:
    """Snapshot original inverter Min SoC, power limits, and work mode before GridIQ's first write.

    Returns (baseline_dict, changed_flag). Skips capture while GridIQ is stopped/parked.
    """
    baseline = coordinator.storage.get_inverter_baseline()
    if getattr(coordinator, "_kill_switch_parked", False) or not coordinator.controls.get(
        "dispatcher_enable", True
    ):
        return baseline, False

    hass = coordinator.hass
    cfg = coordinator.config
    adapter = get_active_inverter_adapter(coordinator)
    changed = False

    if baseline.get("original_min_soc_pct") is None:
        val = adapter.read_min_soc(hass, cfg)
        if val is not None and 0.0 <= val <= 100.0:
            baseline["original_min_soc_pct"] = round(float(val), 1)
            changed = True

    if baseline.get("original_charge_limit") is None:
        chg_eid = cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or cfg.get(CONF_GOODWE_EMS_POWER_ENTITY)
        if chg_eid:
            val = read_float(hass, str(chg_eid))
            if val is not None and val >= 0.0:
                baseline["original_charge_limit"] = round(float(val), 3)
                changed = True

    if baseline.get("original_discharge_limit") is None:
        dis_eid = cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
        if dis_eid:
            val = read_float(hass, str(dis_eid))
            if val is not None and val >= 0.0:
                baseline["original_discharge_limit"] = round(float(val), 3)
                changed = True

    if baseline.get("original_export_limit") is None and cfg.get(CONF_EXPORT_LIMIT_ENTITY):
        exp_val = adapter.read_export_limit_baseline(hass, cfg)
        if exp_val is not None:
            baseline["original_export_limit"] = exp_val
            changed = True

    if baseline.get("original_work_mode") is None:
        wm_eid = adapter.get_work_mode_entity_id(cfg)
        if wm_eid:
            wm_val = read_str(hass, str(wm_eid))
            if wm_val:
                safe_wm, _ = sanitize_baseline_work_mode(hass, adapter, cfg, str(wm_eid), wm_val)
                if safe_wm:
                    baseline["original_work_mode"] = safe_wm
                    changed = True

    for extra_conf_key in _EXTRA_BASELINE_KEYS_BY_BACKEND.get(adapter.adapter_id, ()):
        extra_eid = str(cfg.get(extra_conf_key) or "").strip()
        if not extra_eid:
            continue
        cur_extra = _read_extra_entity_val(hass, extra_eid)
        if cur_extra is not None:
            if coordinator.storage.save_inverter_extra_original(extra_eid, cur_extra):
                changed = True

    if changed:
        baseline["active_control"] = True
        if not baseline.get("captured_at"):
            baseline["captured_at"] = dt_util.now().replace(microsecond=0).isoformat()
        _LOGGER.info(
            "GridIQ captured pre-control inverter baseline: min_soc=%s%%, chg_lim=%s, dis_lim=%s, work_mode=%s",
            baseline.get("original_min_soc_pct"),
            baseline.get("original_charge_limit"),
            baseline.get("original_discharge_limit"),
            baseline.get("original_work_mode"),
        )

    return baseline, changed


def _pre_record_solax_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected SolaX Modbus writes (Mode 1 RAM, Sofar Passive, or Work Mode)."""
    hass = coordinator.hass
    cfg = coordinator.config
    method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )

    if method == SOLAX_CTRL_MODE1:
        rc_mode_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        if intent_key in ("self_use", "safe_park", "idle", "normal"):
            desired_key, target_w = "disabled", 0.0
        elif intent_key in ("hold_battery", "hold"):
            desired_key = (
                "no_discharge"
                if (
                    rc_mode_eid
                    and resolve_select_option(
                        hass, rc_mode_eid, _MODE1_OPTIONS["no_discharge"]
                    )
                )
                else "battery_control"
            )
            target_w = 0.0
        elif intent_key in ("force_charge", "charge"):
            desired_key = "battery_control"
            target_w = resolve_effective_charge_kw(intent) * 1000.0
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            desired_key = "grid_control"
            target_w = -resolve_effective_export_kw(intent) * 1000.0
        else:
            desired_key, target_w = "disabled", 0.0

        if rc_mode_eid:
            opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS[desired_key])
            if opt:
                _record_expected_write(
                    coordinator, CONF_SOLAX_RC_MODE_ENTITY, opt, adapter="inverter"
                )
        if desired_key != "disabled":
            _record_expected_write(
                coordinator,
                CONF_SOLAX_RC_POWER_ENTITY,
                float(round(target_w)),
                adapter="inverter",
            )
        elif cfg.get(CONF_WORK_MODE_ENTITY):
            su_opt = (
                intent.restore_work_mode
                if intent_key == "safe_park" and intent.restore_work_mode
                else resolve_select_option(
                    hass, str(cfg[CONF_WORK_MODE_ENTITY]), _WORK_MODE_OPTIONS["self_use"]
                )
            )
            if su_opt:
                _record_expected_write(
                    coordinator, CONF_WORK_MODE_ENTITY, su_opt, adapter="inverter"
                )

        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            clamped = float(max(10, min(100, int(round(float(min_soc_val))))))
            _record_expected_write(
                coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter"
            )
        return

    if method == SOLAX_CTRL_SOFAR_PASSIVE:
        wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
        if intent_key in ("self_use", "safe_park", "idle", "normal"):
            if wm_eid:
                su_opt = (
                    intent.restore_work_mode
                    if intent_key == "safe_park" and intent.restore_work_mode
                    else resolve_select_option(
                        hass, wm_eid, _WORK_MODE_OPTIONS["self_use"]
                    )
                )
                if su_opt:
                    _record_expected_write(
                        coordinator, CONF_WORK_MODE_ENTITY, su_opt, adapter="inverter"
                    )
            if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
                clamped = float(max(10, min(100, int(round(float(min_soc_val))))))
                _record_expected_write(
                    coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter"
                )
            return

        if wm_eid:
            pas_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS["passive"])
            if pas_opt:
                _record_expected_write(
                    coordinator, CONF_WORK_MODE_ENTITY, pas_opt, adapter="inverter"
                )

        if intent_key in ("hold_battery", "hold"):
            desired_grid_w, min_batt_w, max_batt_w = 0.0, 0.0, 10000.0
        elif intent_key in ("force_charge", "charge"):
            pwr_w = resolve_effective_charge_kw(intent) * 1000.0
            desired_grid_w = 0.0
            max_batt_w = max(500.0, pwr_w)
            min_batt_w = max(0.0, max_batt_w - 500.0)
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            pwr_w = resolve_effective_export_kw(intent) * 1000.0
            desired_grid_w = -max(500.0, pwr_w)
            max_batt_w = 0.0
            min_batt_w = -max(500.0, pwr_w)
        else:
            desired_grid_w, min_batt_w, max_batt_w = 0.0, -10000.0, 10000.0

        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
            float(round(desired_grid_w)),
            adapter="inverter",
        )
        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
            float(round(max_batt_w)),
            adapter="inverter",
        )
        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
            float(round(min_batt_w)),
            adapter="inverter",
        )
        return

    # Standard Work Mode + Min SoC + Rate Limits
    wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
    mode_map = {
        "self_use": "self_use",
        "safe_park": "self_use",
        "idle": "self_use",
        "normal": "self_use",
        "hold_battery": "hold",
        "hold": "hold",
        "force_charge": "force_charge",
        "charge": "force_charge",
        "force_export": "force_export",
        "export": "force_export",
        "force_discharge": "force_export",
        "discharge": "force_export",
    }
    mode_key = mode_map.get(intent_key, "self_use")
    if wm_eid:
        opt = (
            intent.restore_work_mode
            if intent_key == "safe_park" and intent.restore_work_mode
            else resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS[mode_key])
        )
        if opt:
            _record_expected_write(
                coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter"
            )

    if intent_key in ("hold_battery", "hold") and cfg.get(CONF_MIN_SOC_ENTITY):
        hold_soc = float(min_soc_val) if min_soc_val is not None else 100.0
        _record_expected_write(
            coordinator,
            CONF_MIN_SOC_ENTITY,
            float(max(10, min(100, int(round(hold_soc))))),
            adapter="inverter",
        )
    elif min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
        _record_expected_write(
            coordinator,
            CONF_MIN_SOC_ENTITY,
            float(max(10, min(100, int(round(float(min_soc_val)))))),
            adapter="inverter",
        )

    if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
        chg_eid = str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY])
        if intent_key in ("force_charge", "charge") and target_kw is not None and target_kw > 0.0:
            st = hass.states.get(chg_eid)
            unit = str((st.attributes if st else {}).get("unit_of_measurement", "")).lower()
            if unit == "w":
                _record_expected_write(
                    coordinator,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    float(round(abs(float(target_kw)) * 1000.0)),
                    adapter="inverter",
                )
            elif unit == "kw":
                _record_expected_write(
                    coordinator,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    round(abs(float(target_kw)), 2),
                    adapter="inverter",
                )
        elif intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )

    if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
        dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
        if (
            intent_key in ("force_export", "export", "force_discharge", "discharge")
            and target_kw is not None
            and target_kw > 0.0
        ):
            st = hass.states.get(dis_eid)
            unit = str((st.attributes if st else {}).get("unit_of_measurement", "")).lower()
            if unit == "w":
                _record_expected_write(
                    coordinator,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    float(round(abs(float(target_kw)) * 1000.0)),
                    adapter="inverter",
                )
            elif unit == "kw":
                _record_expected_write(
                    coordinator,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    round(abs(float(target_kw)), 2),
                    adapter="inverter",
                )
        elif intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )







def _pre_record_sunsynk_deye_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected Sunsynk / Deye ToU & power limit writes for the conflict monitor (all intents & restores)."""
    hass = coordinator.hass
    cfg = coordinator.config
    chg_eid = str(cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
    dis_eid = str(cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
    ms_eid = str(cfg.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY) or "").strip()

    if intent_key in ("force_charge", "charge"):
        _record_expected_write(coordinator, CONF_SUNSYNK_USE_TIMER_ENTITY, True, adapter="inverter")
        _record_expected_write(coordinator, CONF_SUNSYNK_PROG1_CHARGE_ENTITY, True, adapter="inverter")
        if cfg.get(CONF_SUNSYNK_PROG1_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_SUNSYNK_PROG1_SOC_ENTITY,
                float(max(20.0, min(100.0, float(intent.target_soc_pct or 100.0)))),
                adapter="inverter",
            )
        if chg_eid and hasattr(adapter, "resolve_force_charge_val"):
            cp = adapter.resolve_force_charge_val(hass, cfg, intent)
            if cp is not None:
                _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, cp[0], adapter="inverter")
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        _record_expected_write(coordinator, CONF_SUNSYNK_USE_TIMER_ENTITY, True, adapter="inverter")
        _record_expected_write(coordinator, CONF_SUNSYNK_PROG1_CHARGE_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_SUNSYNK_SOLAR_SELL_ENTITY, True, adapter="inverter")
        if hasattr(adapter, "resolve_force_export_targets"):
            ms_pair, dis_pair = adapter.resolve_force_export_targets(hass, cfg, intent)
            if ms_eid and ms_pair is not None:
                _record_expected_write(coordinator, CONF_SUNSYNK_MAX_SELL_POWER_ENTITY, ms_pair[0], adapter="inverter")
            if dis_eid and dis_pair is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dis_pair[0], adapter="inverter")
        if min_soc_val is not None and cfg.get(CONF_SUNSYNK_PROG1_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_SUNSYNK_PROG1_SOC_ENTITY,
                float(max(1.0, min(95.0, float(min_soc_val)))),
                adapter="inverter",
            )
    elif intent_key in ("hold_battery", "hold"):
        _record_expected_write(coordinator, CONF_SUNSYNK_PROG1_CHARGE_ENTITY, False, adapter="inverter")
        if dis_eid:
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter")
    else:
        allow_lift = intent_key != "safe_park"
        _record_expected_write(coordinator, CONF_SUNSYNK_PROG1_CHARGE_ENTITY, False, adapter="inverter")
        if chg_eid and intent.restore_charge_limit is not None:
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, float(intent.restore_charge_limit), adapter="inverter")
        if dis_eid and hasattr(adapter, "resolve_restore_limit_val"):
            dis_r = adapter.resolve_restore_limit_val(
                hass, dis_eid, intent.restore_discharge_limit, allow_max_lift=allow_lift, only_if_zero=True
            )
            if dis_r is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dis_r, adapter="inverter")
        orig_snaps = getattr(adapter, "_orig_tou", None) or {}
        if ms_eid and not intent.pv_curtailment_active and ms_eid in orig_snaps:
            try:
                _record_expected_write(coordinator, CONF_SUNSYNK_MAX_SELL_POWER_ENTITY, float(orig_snaps[ms_eid]), adapter="inverter")
            except (ValueError, TypeError):
                pass
        if min_soc_val is not None and cfg.get(CONF_SUNSYNK_PROG1_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_SUNSYNK_PROG1_SOC_ENTITY,
                float(max(1.0, min(95.0, float(min_soc_val)))),
                adapter="inverter",
            )


def _pre_record_foxess_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected FoxESS Local Modbus writes for the conflict monitor (all intents & restores)."""
    hass = coordinator.hass
    cfg = coordinator.config
    chg_eid = str(cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
    dis_eid = str(cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
    exp_eid = adapter.has_numeric_export_limit(cfg) if hasattr(adapter, "has_numeric_export_limit") else ""

    def _pre_rec_fox_exp(allow_lift: bool) -> None:
        if exp_eid and not intent.pv_curtailment_active and hasattr(adapter, "resolve_restore_export_limit_val"):
            re_v = adapter.resolve_restore_export_limit_val(
                hass, cfg, exp_eid, intent.restore_export_limit,
                max_export_rate_kw=intent.max_export_rate_kw, allow_max_lift=allow_lift,
            )
            if re_v is not None:
                _record_expected_write(coordinator, CONF_EXPORT_LIMIT_ENTITY, re_v, adapter="inverter")

    if intent_key in ("force_charge", "charge"):
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Force Charge", adapter="inverter")
        if cfg.get(CONF_FOX_MAX_SOC_ENTITY) and intent.target_soc_pct is not None:
            _record_expected_write(
                coordinator,
                CONF_FOX_MAX_SOC_ENTITY,
                float(max(10.0, min(100.0, float(intent.target_soc_pct)))),
                adapter="inverter",
            )
        if chg_eid and hasattr(adapter, "resolve_force_charge_kw") and hasattr(adapter, "convert_kw_to_entity_units"):
            val, _ = adapter.convert_kw_to_entity_units(hass, cfg, chg_eid, adapter.resolve_force_charge_kw(cfg, intent))
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
        _pre_rec_fox_exp(allow_lift=True)
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Force Discharge", adapter="inverter")
        if hasattr(adapter, "resolve_force_export_targets"):
            exp_pair, dis_pair = adapter.resolve_force_export_targets(hass, cfg, intent)
            if dis_eid and dis_pair is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dis_pair[0], adapter="inverter")
            if exp_eid and exp_pair is not None:
                _record_expected_write(coordinator, CONF_EXPORT_LIMIT_ENTITY, exp_pair[0], adapter="inverter")
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(10.0, min(98.0, float(min_soc_val)))),
                adapter="inverter",
            )
    elif intent_key in ("hold_battery", "hold"):
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Back-up", adapter="inverter")
        if dis_eid:
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter")
        _pre_rec_fox_exp(allow_lift=True)
    else:
        allow_lift = intent_key != "safe_park"
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Self Use", adapter="inverter")
        if chg_eid and intent.restore_charge_limit is not None:
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, float(intent.restore_charge_limit), adapter="inverter")
        if dis_eid and hasattr(adapter, "resolve_restore_limit_val"):
            dr = adapter.resolve_restore_limit_val(hass, dis_eid, intent.restore_discharge_limit, allow_max_lift=allow_lift, only_if_zero=True)
            if dr is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dr, adapter="inverter")
        _pre_rec_fox_exp(allow_lift=allow_lift)
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(10.0, min(98.0, float(min_soc_val)))),
                adapter="inverter",
            )


def _pre_record_givenergy_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected GivEnergy (GivTCP / givenergy_local) writes for the conflict monitor (all intents & restores)."""
    hass = coordinator.hass
    cfg = coordinator.config

    if intent_key in ("force_charge", "charge"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, True, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_PAUSE_MODE_ENTITY, "Disabled", adapter="inverter")
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Eco", adapter="inverter")
        elif cfg.get(CONF_GIV_ECO_SWITCH_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_ECO_SWITCH_ENTITY, True, adapter="inverter")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "convert_kw_to_entity_units"):
            eff_ckw = adapter.resolve_force_charge_kw(cfg, intent) if hasattr(adapter, "resolve_force_charge_kw") else float(target_kw or 0.0)
            if eff_ckw > 0.0:
                val, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), eff_ckw)
                _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
        if cfg.get(CONF_GIV_CHARGE_TARGET_SOC_ENTITY) and intent.target_soc_pct is not None:
            t_soc = float(max(4.0, min(100.0, float(intent.target_soc_pct))))
            _record_expected_write(coordinator, CONF_GIV_CHARGE_TARGET_SOC_ENTITY, t_soc, adapter="inverter")
            if cfg.get(CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY):
                _record_expected_write(
                    coordinator, CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY, t_soc < 99.5, adapter="inverter"
                )
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, True, adapter="inverter")
        if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_PAUSE_MODE_ENTITY, "Disabled", adapter="inverter")
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Timed Export", adapter="inverter")
        elif cfg.get(CONF_GIV_ECO_SWITCH_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_ECO_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "convert_kw_to_entity_units"):
            eff_dkw = adapter.resolve_force_export_kw(hass, cfg, intent) if hasattr(adapter, "resolve_force_export_kw") else float(target_kw or 0.0)
            if eff_dkw > 0.0:
                val, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), eff_dkw)
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(4.0, min(98.0, float(min_soc_val)))),
                adapter="inverter",
            )
    elif intent_key in ("hold_battery", "hold"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_PAUSE_MODE_ENTITY, "PauseDischarge", adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter")
    else:
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_PAUSE_MODE_ENTITY, "Disabled", adapter="inverter")
        if cfg.get(CONF_WORK_MODE_ENTITY):
            _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, "Eco", adapter="inverter")
        elif cfg.get(CONF_GIV_ECO_SWITCH_ENTITY):
            _record_expected_write(coordinator, CONF_GIV_ECO_SWITCH_ENTITY, True, adapter="inverter")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.restore_charge_limit is not None:
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, float(intent.restore_charge_limit), adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            if intent.restore_discharge_limit is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(intent.restore_discharge_limit), adapter="inverter")
            elif intent_key != "safe_park":
                dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
                curr_d = read_float(hass, dis_eid)
                st_d = hass.states.get(dis_eid)
                mx_d = (st_d.attributes if st_d and st_d.attributes else {}).get("max")
                if curr_d is not None and curr_d <= 0.1 and mx_d is not None:
                    try:
                        if float(mx_d) > 0.1:
                            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(mx_d), adapter="inverter")
                    except (ValueError, TypeError):
                        pass
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(4.0, min(98.0, float(min_soc_val)))),
                adapter="inverter",
            )


def _pre_record_luxpower_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected LuxPower Local Modbus switches & limits for the conflict monitor (all intents & restores)."""
    hass = coordinator.hass
    cfg = coordinator.config

    if intent_key in ("force_charge", "charge"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, True, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "convert_kw_to_entity_units"):
            eff_ckw = adapter.resolve_force_charge_kw(cfg, intent) if hasattr(adapter, "resolve_force_charge_kw") else float(target_kw or 0.0)
            if eff_ckw > 0.0:
                val, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), eff_ckw)
                _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
        if cfg.get(CONF_LUX_AC_CHARGE_SOC_ENTITY) and intent.target_soc_pct is not None:
            _record_expected_write(
                coordinator,
                CONF_LUX_AC_CHARGE_SOC_ENTITY,
                float(max(20.0, min(100.0, float(intent.target_soc_pct)))),
                adapter="inverter",
            )
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, True, adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "convert_kw_to_entity_units"):
            eff_dkw = adapter.resolve_force_export_kw(hass, cfg, intent) if hasattr(adapter, "resolve_force_export_kw") else float(target_kw or 0.0)
            if eff_dkw > 0.0:
                val, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), eff_dkw)
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(1.0, min(95.0, float(min_soc_val)))),
                adapter="inverter",
            )
    elif intent_key in ("hold_battery", "hold"):
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter")
    else:
        _record_expected_write(coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter")
        _record_expected_write(coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.restore_charge_limit is not None:
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, float(intent.restore_charge_limit), adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            if intent.restore_discharge_limit is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(intent.restore_discharge_limit), adapter="inverter")
            elif intent_key != "safe_park":
                dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
                curr_d = read_float(hass, dis_eid)
                st_d = hass.states.get(dis_eid)
                mx_d = (st_d.attributes if st_d and st_d.attributes else {}).get("max")
                if curr_d is not None and curr_d <= 0.1 and mx_d is not None:
                    try:
                        if float(mx_d) > 0.1:
                            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(mx_d), adapter="inverter")
                    except (ValueError, TypeError):
                        pass
        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator,
                CONF_MIN_SOC_ENTITY,
                float(max(1.0, min(95.0, float(min_soc_val)))),
                adapter="inverter",
            )


def _pre_record_solaredge_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected SolarEdge Local Modbus storage writes for the conflict monitor."""
    hass = coordinator.hass
    cfg = coordinator.config
    mode_key = (
        CONF_SE_COMMAND_MODE_ENTITY
        if cfg.get(CONF_SE_COMMAND_MODE_ENTITY)
        else CONF_SE_DEFAULT_MODE_ENTITY
    )
    mode_eid = str(cfg.get(mode_key) or "").strip()

    if mode_eid and hasattr(adapter, "resolve_mode_option"):
        opt = (
            intent.restore_work_mode
            if intent_key == "safe_park" and intent.restore_work_mode
            else adapter.resolve_mode_option(hass, mode_eid, intent.intent)
        )
        if opt:
            _record_expected_write(coordinator, mode_key, opt, adapter="inverter")

    if intent_key in ("self_use", "safe_park", "idle", "normal"):
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.restore_charge_limit is not None:
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, float(intent.restore_charge_limit), adapter="inverter")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            if intent.restore_discharge_limit is not None:
                _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(intent.restore_discharge_limit), adapter="inverter")
            elif intent_key != "safe_park":
                dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
                curr_d = read_float(hass, dis_eid)
                st_d = hass.states.get(dis_eid)
                mx_d = (st_d.attributes if st_d and st_d.attributes else {}).get("max")
                if curr_d is not None and curr_d <= 10.0 and mx_d is not None:
                    try:
                        if float(mx_d) > 10.0:
                            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(mx_d), adapter="inverter")
                    except (ValueError, TypeError):
                        pass
    elif intent_key in ("hold_battery", "hold"):
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter")
    elif intent_key in ("force_charge", "charge"):
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "_convert_kw_to_entity_units"):
            eff_ckw = adapter.resolve_force_charge_kw(hass, cfg, intent) if hasattr(adapter, "resolve_force_charge_kw") else float(target_kw or 5.0)
            val = adapter._convert_kw_to_entity_units(hass, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), eff_ckw)
            _record_expected_write(coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and hasattr(adapter, "_convert_kw_to_entity_units"):
            eff_dkw = adapter.resolve_force_export_kw(hass, cfg, intent) if hasattr(adapter, "resolve_force_export_kw") else float(target_kw or 5.0)
            val = adapter._convert_kw_to_entity_units(hass, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), eff_dkw)
            _record_expected_write(coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, val, adapter="inverter")
    if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
        clamped = float(max(0.0, min(95.0, float(min_soc_val))))
        _record_expected_write(coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter")


def _pre_record_sigenergy_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected Sigenergy Remote EMS writes for the conflict monitor (all intents & restores)."""
    hass = coordinator.hass
    cfg = coordinator.config
    mode_eid = str(cfg.get(CONF_SIGEN_EMS_MODE_ENTITY) or "").strip()
    chg_eid = str(cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
    dis_eid = str(cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
    exp_eid = (
        adapter.has_numeric_export_limit(cfg)
        if hasattr(adapter, "has_numeric_export_limit")
        else ""
    )

    if intent_key != "safe_park" and cfg.get(CONF_SIGEN_REMOTE_EMS_SWITCH):
        _record_expected_write(
            coordinator, CONF_SIGEN_REMOTE_EMS_SWITCH, True, adapter="inverter"
        )
    if mode_eid and hasattr(adapter, "resolve_ems_option"):
        opt = (
            intent.restore_work_mode
            if intent_key == "safe_park" and intent.restore_work_mode
            else adapter.resolve_ems_option(hass, cfg, mode_eid, intent.intent)
        )
        if opt:
            _record_expected_write(
                coordinator, CONF_SIGEN_EMS_MODE_ENTITY, opt, adapter="inverter"
            )

    def _pre_record_exp_restore(allow_max_lift: bool) -> None:
        if exp_eid and (not intent.pv_curtailment_active) and hasattr(adapter, "resolve_restore_export_limit_value"):
            exp_rest = adapter.resolve_restore_export_limit_value(
                hass,
                exp_eid,
                intent.restore_export_limit,
                max_export_rate_kw=intent.max_export_rate_kw,
                allow_max_lift=allow_max_lift,
            )
            if exp_rest is not None:
                _record_expected_write(
                    coordinator, CONF_EXPORT_LIMIT_ENTITY, exp_rest, adapter="inverter"
                )

    if intent_key in ("self_use", "safe_park", "idle", "normal"):
        allow_lift = intent_key != "safe_park"
        if hasattr(adapter, "resolve_restore_limit_value"):
            if chg_eid:
                chg_rest = adapter.resolve_restore_limit_value(
                    hass, chg_eid, intent.restore_charge_limit, allow_max_lift=allow_lift
                )
                if chg_rest is not None:
                    _record_expected_write(
                        coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, chg_rest, adapter="inverter"
                    )
            if dis_eid:
                dis_rest = adapter.resolve_restore_limit_value(
                    hass, dis_eid, intent.restore_discharge_limit, allow_max_lift=allow_lift
                )
                if dis_rest is not None:
                    _record_expected_write(
                        coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dis_rest, adapter="inverter"
                    )
        _pre_record_exp_restore(allow_max_lift=allow_lift)
    elif intent_key in ("hold_battery", "hold"):
        if dis_eid:
            _record_expected_write(
                coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, 0.0, adapter="inverter"
            )
        _pre_record_exp_restore(allow_max_lift=True)
    elif intent_key in ("force_charge", "charge"):
        if chg_eid and hasattr(adapter, "resolve_force_charge_value"):
            chg_val = adapter.resolve_force_charge_value(hass, cfg, intent)
            if chg_val is not None:
                _record_expected_write(
                    coordinator, CONF_CHARGE_POWER_LIMIT_ENTITY, chg_val, adapter="inverter"
                )
        if cfg.get(CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY) and intent.target_soc_pct is not None:
            c_soc = float(max(20.0, min(100.0, float(intent.target_soc_pct))))
            _record_expected_write(
                coordinator, CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY, c_soc, adapter="inverter"
            )
        _pre_record_exp_restore(allow_max_lift=True)
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        if hasattr(adapter, "resolve_force_export_targets"):
            exp_val, dis_val = adapter.resolve_force_export_targets(hass, cfg, intent)
            if dis_eid and dis_val is not None:
                _record_expected_write(
                    coordinator, CONF_DISCHARGE_POWER_LIMIT_ENTITY, dis_val, adapter="inverter"
                )
            if exp_eid and exp_val is not None:
                _record_expected_write(
                    coordinator, CONF_EXPORT_LIMIT_ENTITY, exp_val, adapter="inverter"
                )

    # Sigenergy FORCE_CHARGE writes Charge Cut-off SoC & Max Charging Limit and intentionally leaves
    # CONF_MIN_SOC_ENTITY (ESS Backup / Discharge Cut-off SoC) untouched until HOLD_BATTERY / SELF_USE.
    if (
        min_soc_val is not None
        and cfg.get(CONF_MIN_SOC_ENTITY)
        and intent_key not in ("force_charge", "charge")
    ):
        clamped = float(max(0.0, min(95.0, float(min_soc_val))))
        if intent_key in ("hold_battery", "hold"):
            live_soc = read_float(hass, cfg.get(CONF_BATTERY_SOC))
            if live_soc is not None:
                clamped = float(min(clamped, max(1.0, float(live_soc) - 2.0)))
        _record_expected_write(
            coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter"
        )


def _pre_record_goodwe_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected GoodWe EMS / Operation Mode & DoD writes for the conflict monitor."""
    hass = coordinator.hass
    cfg = coordinator.config
    method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )

    if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
        hw_val = (
            adapter.convert_min_soc_to_hw(hass, cfg, float(min_soc_val))
            if hasattr(adapter, "convert_min_soc_to_hw")
            else float(min_soc_val)
        )
        _record_expected_write(
            coordinator, CONF_MIN_SOC_ENTITY, float(hw_val), adapter="inverter"
        )

    if method == GOODWE_CTRL_EMS and cfg.get(CONF_GOODWE_EMS_MODE_ENTITY):
        ems_mode_eid = str(cfg[CONF_GOODWE_EMS_MODE_ENTITY])
        op_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
        if op_eid and intent_key != "safe_park":
            gen_opt = resolve_select_option(hass, op_eid, _GOODWE_OP_OPTIONS["self_use"])
            if gen_opt:
                _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, gen_opt, adapter="inverter")

        if intent_key in ("self_use", "safe_park", "idle", "normal"):
            opt = (
                intent.restore_work_mode
                if intent_key == "safe_park" and intent.restore_work_mode
                else resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["self_use"])
            )
            if opt:
                _record_expected_write(coordinator, CONF_GOODWE_EMS_MODE_ENTITY, opt, adapter="inverter")
            if intent.restore_charge_limit is not None:
                _record_expected_write(
                    coordinator, CONF_GOODWE_EMS_POWER_ENTITY, float(intent.restore_charge_limit), adapter="inverter"
                )
        elif intent_key in ("hold_battery", "hold"):
            _record_expected_write(coordinator, CONF_GOODWE_EMS_POWER_ENTITY, 0.0, adapter="inverter")
            opt = resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["hold"])
            if opt:
                _record_expected_write(coordinator, CONF_GOODWE_EMS_MODE_ENTITY, opt, adapter="inverter")
        elif intent_key in ("force_charge", "charge"):
            rated = adapter._resolve_rated_power_kw(hass, cfg) if hasattr(adapter, "_resolve_rated_power_kw") else 5.0
            kw = float(target_kw) if (target_kw is not None and float(target_kw) > 0.0) else rated
            _record_expected_write(coordinator, CONF_GOODWE_EMS_POWER_ENTITY, float(round(kw * 1000.0)), adapter="inverter")
            opt = (
                adapter.resolve_ems_charge_option(hass, cfg, ems_mode_eid)
                if hasattr(adapter, "resolve_ems_charge_option")
                else resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["force_charge_day"])
            )
            if opt:
                _record_expected_write(coordinator, CONF_GOODWE_EMS_MODE_ENTITY, opt, adapter="inverter")
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            rated = adapter._resolve_rated_power_kw(hass, cfg) if hasattr(adapter, "_resolve_rated_power_kw") else 5.0
            kw = (
                float(target_kw)
                if (target_kw is not None and float(target_kw) > 0.0)
                else (
                    float(intent.max_export_rate_kw)
                    if intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0
                    else rated
                )
            )
            if cfg.get(CONF_HOME_POWER) or cfg.get(CONF_PHASE_L1) or cfg.get(CONF_PHASE_L2) or cfg.get(CONF_PHASE_L3):
                tel = adapter.read_telemetry(hass, cfg)
                net_h = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
                kw = round((kw + net_h) / 0.95, 3)
            _record_expected_write(coordinator, CONF_GOODWE_EMS_POWER_ENTITY, float(round(kw * 1000.0)), adapter="inverter")
            opt = resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["force_export"])
            if opt:
                _record_expected_write(coordinator, CONF_GOODWE_EMS_MODE_ENTITY, opt, adapter="inverter")
        return

    op_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
    if intent_key in ("self_use", "safe_park", "idle", "normal"):
        if op_eid:
            opt = (
                intent.restore_work_mode
                if intent_key == "safe_park" and intent.restore_work_mode
                else resolve_select_option(hass, op_eid, _GOODWE_OP_OPTIONS["self_use"])
            )
            if opt:
                _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter")
    elif intent_key in ("hold_battery", "hold"):
        if op_eid:
            opt = resolve_select_option(hass, op_eid, _GOODWE_OP_OPTIONS["hold"])
            if opt:
                _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter")
    elif intent_key in ("force_charge", "charge"):
        if cfg.get(CONF_GOODWE_ECO_SOC_ENTITY):
            t_soc = float(min_soc_val if min_soc_val is not None else 100.0)
            _record_expected_write(coordinator, CONF_GOODWE_ECO_SOC_ENTITY, max(10.0, min(100.0, t_soc)), adapter="inverter")
        if cfg.get(CONF_GOODWE_ECO_POWER_ENTITY) and hasattr(adapter, "compute_eco_power_pct"):
            pct = float(adapter.compute_eco_power_pct(hass, cfg, target_kw))
            _record_expected_write(coordinator, CONF_GOODWE_ECO_POWER_ENTITY, pct, adapter="inverter")
        if op_eid:
            opt = resolve_select_option(hass, op_eid, _GOODWE_OP_OPTIONS["force_charge"])
            if opt:
                _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter")
    elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
        if cfg.get(CONF_GOODWE_ECO_POWER_ENTITY) and hasattr(adapter, "compute_eco_power_pct"):
            pct = float(adapter.compute_eco_power_pct(hass, cfg, target_kw))
            _record_expected_write(coordinator, CONF_GOODWE_ECO_POWER_ENTITY, pct, adapter="inverter")
        if op_eid:
            opt = resolve_select_option(hass, op_eid, _GOODWE_OP_OPTIONS["force_export"])
            if opt:
                _record_expected_write(coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter")


def _pre_record_inverter_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
) -> None:
    """Pre-record expected inverter writes BEFORE awaiting service calls to avoid state_changed races."""
    adapter_id = getattr(adapter, "adapter_id", "")
    if adapter_id == "advisory":
        return

    raw_intent = getattr(intent, "intent", "")
    intent_key = str(
        getattr(raw_intent, "value", getattr(raw_intent, "name", raw_intent))
    ).strip().lower()
    target_kw = getattr(intent, "target_power_kw", None)
    is_victron_gx = adapter_id == INVERTER_BACKEND_VICTRON_GX

    min_soc_val = next(
        (
            v
            for v in (
                getattr(intent, "min_soc_pct", None),
                getattr(intent, "min_soc", None),
                getattr(intent, "reserve_soc_pct", None),
                getattr(intent, "target_soc_pct", None),
            )
            if v is not None
        ),
        None,
    )

    if adapter_id in SOLAX_FAMILY_BACKENDS:
        _pre_record_solax_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id in SUNSYNK_DEYE_BACKENDS:
        _pre_record_sunsynk_deye_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_GOODWE:
        _pre_record_goodwe_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_SIGENERGY:
        _pre_record_sigenergy_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_SOLAREDGE:
        _pre_record_solaredge_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_LUXPOWER:
        _pre_record_luxpower_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_GIVENERGY:
        _pre_record_givenergy_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if adapter_id == INVERTER_BACKEND_FOXESS:
        _pre_record_foxess_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if min_soc_val is not None:
        if coordinator.config.get(CONF_GX_MIN_SOC_ENTITY):
            expected_soc = (
                float(snap_victron_min_soc(float(min_soc_val)))
                if is_victron_gx
                else float(min_soc_val)
            )
            _record_expected_write(
                coordinator, CONF_GX_MIN_SOC_ENTITY, expected_soc, adapter="inverter"
            )
        elif coordinator.config.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator, CONF_MIN_SOC_ENTITY, float(min_soc_val), adapter="inverter"
            )

    if intent_key in ("island_off_grid", "off_grid", "inverter_only", "island"):
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, 0.0, adapter="inverter"
        )
        _record_grid_mode_expected(coordinator, "inverter_only")
        return

    if intent_key in ("connect_on_grid", "on_grid", "grid_connect"):
        _record_grid_mode_expected(coordinator, "on")
        return

    if is_victron_gx and coordinator.config.get(CONF_GX_VEBUS_MODE_ENTITY):
        _record_grid_mode_expected(coordinator, "on")

    def _expected_power_for_entity(conf_key: str, kw_val: float) -> float:
        eid = coordinator.config.get(conf_key)
        if not eid:
            return kw_val
        st = coordinator.hass.states.get(str(eid))
        attrs = dict(st.attributes) if (st is not None and st.attributes) else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        uses_watts = unit == "w"
        if not unit and attrs.get("max") is not None:
            try:
                uses_watts = float(attrs["max"]) >= 500.0
            except (ValueError, TypeError):
                uses_watts = False
        return float(round(abs(kw_val) * 1000.0)) if uses_watts else round(abs(kw_val), 3)

    if intent_key in ("force_export", "export", "force_discharge", "discharge"):
        exp_w = -int(round(abs(float(target_kw or 0.0)) * 1000.0))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(exp_w), adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, True, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
        if target_kw is not None and target_kw > 0.0:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                _expected_power_for_entity(CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(target_kw)),
                adapter="inverter",
            )
        elif intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )
    elif intent_key in ("force_charge", "charge"):
        chg_w = int(round(abs(float(target_kw or 0.0)) * 1000.0))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(chg_w), adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, True, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )
        if target_kw is not None and target_kw > 0.0:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                _expected_power_for_entity(CONF_CHARGE_POWER_LIMIT_ENTITY, float(target_kw)),
                adapter="inverter",
            )
        elif intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
    elif intent_key in ("self_use", "safe_park", "hold_battery", "hold", "idle", "normal"):
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, 0.0, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
        if intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )


def _pre_record_charger_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseChargerAdapter,
    intent: ChargerIntent,
) -> None:
    """Pre-record expected EV charger writes BEFORE awaiting service calls."""
    if getattr(adapter, "adapter_id", "") == "advisory":
        return

    raw_intent = getattr(intent, "intent", "")
    intent_key = str(
        getattr(raw_intent, "value", getattr(raw_intent, "name", raw_intent))
    ).strip().lower()
    target_amps = next(
        (
            v
            for v in (
                getattr(intent, "amps", None),
                getattr(intent, "target_amps", None),
                getattr(intent, "current_amps", None),
            )
            if v is not None
        ),
        None,
    )
    target_mode = getattr(intent, "mode", None) or getattr(intent, "charger_mode", None)
    display_enabled = next(
        (
            v
            for v in (
                getattr(intent, "display_enabled", None),
                getattr(intent, "enabled", None),
            )
            if v is not None
        ),
        None,
    )

    if intent_key in ("start_charge", "start", "charge", "charge_now", "enable"):
        _record_expected_write(
            coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, True, adapter="ev"
        )
        if target_amps is not None:
            _record_expected_write(
                coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
            )
    elif intent_key in ("stop_charge", "stop", "pause", "disable"):
        _record_expected_write(
            coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, False, adapter="ev"
        )
    elif intent_key in ("set_current", "set_amps", "set_current_limit") and target_amps is not None:
        _record_expected_write(
            coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
        )
    elif intent_key in ("set_mode", "mode") and target_mode:
        _record_expected_write(
            coordinator, CONF_EV_MODE_ENTITY, str(target_mode), adapter="ev"
        )
    elif (
        intent_key in ("set_display_lock", "display_lock", "set_display_control", "display_control")
        and display_enabled is not None
    ):
        _record_expected_write(
            coordinator,
            CONF_EV_DISPLAY_CONTROL_SENSOR,
            bool(display_enabled),
            adapter="ev",
        )


# ---------------------------------------------------------------------------
# Integration Presence Checks
# ---------------------------------------------------------------------------


def has_victron_gx_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active victron_gx (or victron_mqtt) entry."""
    return get_inverter_adapter(INVERTER_BACKEND_VICTRON_GX).is_available(hass)


def has_octopus_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active octopus_energy integration."""
    return has_any_platform(hass, _OCTOPUS_PLATFORMS)


def has_edf_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active EDF Energy (UK) integration (`edfenergy_uk` / `edf_energy`)."""
    return has_any_platform(hass, _EDF_PLATFORMS)


def has_eon_next_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active E.ON Next Home integration (`eon_next_home`)."""
    return has_any_platform(hass, _EON_PLATFORMS)


def has_supplier_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Octopus Energy, EDF Energy (UK), or E.ON Next Home is installed."""
    return has_any_platform(hass, _SUPPLIER_ENERGY_PLATFORMS)


def has_victron_evcs(hass: HomeAssistant) -> bool:
    """Return True if a Victron EV Charging Station is present in Victron GX entities."""
    return get_charger_adapter(EV_BACKEND_VICTRON_GX).is_available(hass)


# ---------------------------------------------------------------------------
# Adapter-Scoped & Tariff Entity Discovery
# ---------------------------------------------------------------------------


def discover_inverter_entities(
    hass: HomeAssistant,
    adapter_id: str | None,
    *,
    off_grid_idle_enabled: bool = False,
) -> dict[str, Any]:
    """Run scoped discovery for the selected Inverter / Battery System adapter."""
    from .grid_outage import discover_grid_outage_sensor

    adapter = get_inverter_adapter(adapter_id)
    discovered = dict(adapter.discover(hass))

    if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX:
        candidates = collect_platform_candidates(hass, _VICTRON_PLATFORMS)
        if candidates:
            grid_imp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_import", "energy_from_grid", "grid_forward", "from_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "export", "to_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_imp_eid:
                discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_eid

            grid_exp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_export", "energy_to_grid", "grid_reverse", "to_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "import", "from_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_exp_eid:
                discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_eid

    if not discovered.get(CONF_GRID_OUTAGE_SENSOR):
        outage_eid = discover_grid_outage_sensor(
            hass,
            adapter.adapter_id,
            off_grid_idle_enabled=off_grid_idle_enabled,
        )
        if outage_eid:
            discovered[CONF_GRID_OUTAGE_SENSOR] = outage_eid

    return discovered


def discover_victron_gx_entities(hass: HomeAssistant) -> dict[str, str]:
    """Backwards-compatible wrapper for Victron GX scoped discovery."""
    return {
        k: str(v)
        for k, v in discover_inverter_entities(hass, INVERTER_BACKEND_VICTRON_GX).items()
        if v is not None
    }


def discover_charger_entities(
    hass: HomeAssistant, adapter_id: str | None
) -> dict[str, Any]:
    """Run scoped discovery for the selected EV Charger adapter."""
    return dict(get_charger_adapter(adapter_id).discover(hass))


def discover_victron_evcs_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Backwards-compatible wrapper for Victron EVCS scoped discovery."""
    return discover_charger_entities(hass, EV_BACKEND_VICTRON_GX)


def discover_vehicle_entities_for_adapter(
    hass: HomeAssistant, adapter_id: str | None
) -> list[dict[str, Any]]:
    """Run scoped discovery for a specific EV Vehicle Make adapter."""
    return list(get_vehicle_adapter(adapter_id).discover(hass))


def discover_smart_charge_switch(
    hass: HomeAssistant, *, preferred_supplier: str | None = None
) -> str | None:
    """Return supplier smart-charge pause switch if exposed (Octopus Energy, EDF Energy UK, or E.ON Next Home)."""
    platforms = _SUPPLIER_ENERGY_PLATFORMS
    if preferred_supplier == "EDF Energy":
        platforms = _EDF_PLATFORMS
    elif preferred_supplier == "E.ON Next":
        platforms = _EON_PLATFORMS
    elif preferred_supplier == "Octopus Energy":
        platforms = _OCTOPUS_PLATFORMS
    candidates = collect_platform_candidates(hass, platforms)
    if not candidates and platforms != _SUPPLIER_ENERGY_PLATFORMS:
        candidates = collect_platform_candidates(hass, _SUPPLIER_ENERGY_PLATFORMS)
    if not candidates:
        return None
    return match_best_entity(
        candidates,
        domain="switch",
        include_any=(
            "intelligent_smart_charge",
            "smart_control",
            "smart_charging",
            "smart_charge",
        ),
        prefer=("intelligent", "smart_control", "smart_charge", "smart_charging", "octopus", "edf", "eon"),
        exclude=("bump", "boost", "auto", "enrol", "fleet"),
    )


# Backwards-compatible wrapper
discover_iog_smart_charge_switch = discover_smart_charge_switch


def discover_supplier_energy_entities(
    hass: HomeAssistant, *, preferred_supplier: str | None = None
) -> dict[str, str]:
    """Scan HA for account rate, standing charge, smart-slot & free-energy calendar entities.

    Supports BottlecapDave Octopus Energy (`octopus_energy`), stevekirtley EDF Energy UK
    (`edfenergy_uk`, plus legacy `edf_energy`), and callumeveratt E.ON Next Home
    (`eon_next_home`), scoping to `preferred_supplier` when multiple exist.
    """
    if preferred_supplier == "EDF Energy":
        target_platforms = _EDF_PLATFORMS
    elif preferred_supplier == "E.ON Next":
        target_platforms = _EON_PLATFORMS
    elif preferred_supplier == "Octopus Energy":
        target_platforms = _OCTOPUS_PLATFORMS
    else:
        target_platforms = _SUPPLIER_ENERGY_PLATFORMS

    candidates = collect_platform_candidates(hass, target_platforms)
    if not candidates and target_platforms != _SUPPLIER_ENERGY_PLATFORMS:
        candidates = collect_platform_candidates(hass, _SUPPLIER_ENERGY_PLATFORMS)

    is_edf_target = preferred_supplier == "EDF Energy" or (
        preferred_supplier is None
        and any(c.get("platform") in _EDF_PLATFORMS for c in candidates)
        and not any(c.get("platform") in _OCTOPUS_PLATFORMS for c in candidates)
    )
    is_eon_target = preferred_supplier == "E.ON Next" or (
        preferred_supplier is None
        and any(c.get("platform") in _EON_PLATFORMS for c in candidates)
        and not any(c.get("platform") in (*_OCTOPUS_PLATFORMS, *_EDF_PLATFORMS) for c in candidates)
    )
    discovered: dict[str, str] = {}

    # Note: Do NOT exclude bare token "next" because E.ON Next Home entity IDs/names contain "next"
    # (e.g. `sensor.e_on_next_electricity_meter_current_rate`). Exclude specific Octopus next_* tokens instead.
    _rate_exclude_tokens = (
        "export",
        "gas",
        "standing",
        "previous",
        "next_day",
        "next_rate",
        "effective_rate",
    )

    if candidates:
        import_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and not any(has_token(c["blob"], bad) for bad in _rate_exclude_tokens)
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if import_rate_candidates:
            def _rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "electricity"):
                    score += 5
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            import_rate_candidates.sort(key=_rate_score, reverse=True)
            discovered[CONF_IMPORT_RATE_SENSOR] = import_rate_candidates[0]["entity_id"]

        export_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and has_token(c["blob"], "export")
            and not any(
                has_token(c["blob"], bad)
                for bad in ("gas", "standing", "previous", "next_day", "next_rate", "effective_rate")
            )
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if export_rate_candidates:
            def _exp_rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            export_rate_candidates.sort(key=_exp_rate_score, reverse=True)
            discovered[CONF_EXPORT_RATE_SENSOR] = export_rate_candidates[0]["entity_id"]

        standing_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("current_standing_charge", "standing_charge"),
            prefer=("electricity", "current_standing_charge"),
            exclude=("gas", "export", "previous", "next_standing", "next_day"),
        )
        if standing_eid:
            discovered[CONF_STANDING_CHARGE_SENSOR] = standing_eid

        smart_dispatch = match_best_entity(
            candidates,
            domain="binary_sensor",
            include_any=(
                "intelligent_dispatching",
                "smart_charging_dispatching",
                "smart_dispatching",
                "dispatching",
                "slot_active",
                "smart_charge_slot_active",
            ),
            prefer=(
                ("slot_active", "smart_charge_slot", "eon")
                if is_eon_target
                else (
                    ("smart", "edf", "dispatching")
                    if is_edf_target
                    else ("intelligent", "octopus", "dispatching")
                )
            ),
            exclude=("off_peak", "cheap_rate", "plan_late", "no_plan", "scheduled", "ready"),
        )
        if smart_dispatch:
            discovered[CONF_SMART_SLOT_SENSOR] = smart_dispatch

    cal_candidates: list[tuple[int, str]] = []
    for st in hass.states.async_all("calendar"):
        blob = f"{st.entity_id} {st.name or ''}".lower()
        if any(
            bad in blob
            for bad in ("power_down", "power down", "saving_session", "saving session")
        ):
            continue

        score = 0
        if "octoplus_power_up" in blob or "power_up" in blob or "power up" in blob:
            score += 40
        if "power_perks" in blob or "power perks" in blob:
            score += 40
        if any(
            tok in blob
            for tok in (
                "free_electricity",
                "free electricity",
                "free_energy",
                "free energy",
                "happy_hour",
                "happy hour",
            )
        ):
            score += 25

        if score == 0:
            continue

        eid_low = st.entity_id.lower()
        if is_edf_target:
            if "edf" in eid_low or "power_perks" in blob:
                score += 15
        elif "octopus_energy" in eid_low:
            score += 15
        if st.state not in ("unknown", "unavailable"):
            score += 5
        cal_candidates.append((score, st.entity_id))

    if cal_candidates:
        cal_candidates.sort(key=lambda item: item[0], reverse=True)
        discovered[CONF_FREE_ENERGY_CALENDAR] = cal_candidates[0][1]

    if not is_edf_target:
        pd_candidates: list[tuple[int, str]] = []
        for st in hass.states.async_all("calendar"):
            blob = f"{st.entity_id} {st.name or ''}".lower()
            score = 0
            if "octoplus_power_down" in blob or "power_down" in blob or "power down" in blob:
                score += 45
            if "saving_session" in blob or "saving session" in blob:
                score += 30
            if score > 0:
                if "octopus" in blob:
                    score += 10
                pd_candidates.append((score, st.entity_id))
        if pd_candidates:
            pd_candidates.sort(key=lambda item: item[0], reverse=True)
            discovered[CONF_POWER_DOWN_CALENDAR] = pd_candidates[0][1]

        if candidates:
            pts_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("octoplus_points", "octopoints"),
                prefer=("octoplus_points", "octopus"),
            )
            if pts_eid:
                discovered[CONF_OCTOPLUS_POINTS_ENTITY] = pts_eid

    return discovered


def discover_octopus_energy_entities(hass: HomeAssistant) -> dict[str, str]:
    """Backwards-compatible wrapper for Octopus/EDF supplier entity discovery."""
    return discover_supplier_energy_entities(hass)


def discover_ev_vehicles(hass: HomeAssistant) -> dict[str, Any]:
    """Discover registered EV vehicles across all vehicle adapters into ev1/ev2 config slots."""
    profiles = discover_all_vehicles(hass)
    discovered: dict[str, Any] = {}

    smart_sw = discover_iog_smart_charge_switch(hass)
    if smart_sw:
        discovered[CONF_SMART_CHARGE_SWITCH] = smart_sw

    slots = (
        (
            CONF_EV1_ADAPTER,
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
        ),
        (
            CONF_EV2_ADAPTER,
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
        ),
    )

    for idx, prof in enumerate(profiles[:2]):
        (
            k_adapter,
            k_name,
            k_ctrl,
            k_plug,
            k_soc,
            k_trk,
            k_wake,
            k_ref,
            k_amps,
        ) = slots[idx]
        if prof.get(CONF_VEHICLE_ADAPTER):
            discovered[k_adapter] = prof[CONF_VEHICLE_ADAPTER]
        if prof.get(CONF_VEHICLE_NAME):
            discovered[k_name] = prof[CONF_VEHICLE_NAME]
        if prof.get(CONF_VEHICLE_CONTROL):
            discovered[k_ctrl] = prof[CONF_VEHICLE_CONTROL]
        if prof.get(CONF_VEHICLE_MAX_AMPS):
            discovered[k_amps] = prof[CONF_VEHICLE_MAX_AMPS]
        if prof.get(CONF_VEHICLE_PLUGGED_ENTITY):
            discovered[k_plug] = prof[CONF_VEHICLE_PLUGGED_ENTITY]
        if prof.get(CONF_VEHICLE_SOC_ENTITY):
            discovered[k_soc] = prof[CONF_VEHICLE_SOC_ENTITY]
        if prof.get(CONF_VEHICLE_TRACKER_ENTITY):
            discovered[k_trk] = prof[CONF_VEHICLE_TRACKER_ENTITY]
        if prof.get(CONF_VEHICLE_WAKE_ENTITY):
            discovered[k_wake] = prof[CONF_VEHICLE_WAKE_ENTITY]
        if prof.get(CONF_VEHICLE_REFRESH_ENTITY):
            discovered[k_ref] = prof[CONF_VEHICLE_REFRESH_ENTITY]

    return discovered


# ---------------------------------------------------------------------------
# Active Adapter Resolution, Telemetry & Intent Dispatch
# ---------------------------------------------------------------------------


def get_active_inverter_adapter(coordinator: GridIQCoordinator) -> BaseInverterAdapter:
    """Return the active inverter adapter instance for this coordinator."""
    return resolve_inverter_adapter(coordinator.config)


def get_active_charger_adapter(coordinator: GridIQCoordinator) -> BaseChargerAdapter:
    """Return the active EV charger adapter instance for this coordinator."""
    return resolve_charger_adapter(coordinator.config)


def get_inverter_backend(coordinator: GridIQCoordinator) -> str:
    """Return active inverter adapter_id ('victron_gx', 'solax_modbus', 'victron_modbus', or 'generic_manual')."""
    return get_active_inverter_adapter(coordinator).adapter_id


def read_inverter_telemetry(coordinator: GridIQCoordinator) -> InverterTelemetry:
    """Read normalized live electrical telemetry from the active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


def read_charger_telemetry(coordinator: GridIQCoordinator) -> ChargerTelemetry:
    """Read normalized live EV charger telemetry from the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


def _read_avail_state_str(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return stripped entity state string, or None when missing/unknown/unavailable."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None:
        return None
    raw = str(st.state).strip()
    if raw.lower() in ("unknown", "unavailable", ""):
        return None
    return raw


def _expected_limit_target(
    adapter: BaseInverterAdapter, hass: HomeAssistant, eid: str, raw_orig: Any
) -> tuple[float, float]:
    """Return (aligned_expected_value, tolerance) for a numeric charge/discharge limit entity."""
    st = hass.states.get(str(eid))
    unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip().lower()
    tol = 5.0 if unit == "w" else (1.0 if unit in ("a", "%") else 0.05)
    expected = float(raw_orig)
    if hasattr(adapter, "_compute_aligned_number_target"):
        expected = float(adapter._compute_aligned_number_target(hass, str(eid), expected))
    return expected, tol


def has_grid_setpoint_readback(coordinator: GridIQCoordinator) -> bool:
    """Return True when active inverter exposes a readable setpoint entity."""
    adapter = get_active_inverter_adapter(coordinator)
    cfg = coordinator.config
    if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX and cfg.get(CONF_GX_GRID_SETPOINT_ENTITY):
        return True
    if adapter.adapter_id == INVERTER_BACKEND_ANKER_SOLIX and cfg.get(CONF_ANKER_POWER_SETPOINT_ENTITY):
        return True
    if adapter.adapter_id in PLUGIN_BATTERY_BACKENDS and cfg.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY):
        return True
    return False


def _record_inverter_intent_writes(
    coordinator: GridIQCoordinator, adapter: BaseInverterAdapter, intent: InverterIntent
) -> None:
    """Mark fields modified and persist last_written values before an active inverter write."""
    storage = coordinator.storage
    cfg = coordinator.config
    hass = coordinator.hass
    solax_method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )
    anker_sp_eid = str(cfg.get(CONF_ANKER_POWER_SETPOINT_ENTITY) or "").strip()
    anker_custom = (
        adapter.adapter_id == INVERTER_BACKEND_ANKER_SOLIX
        and bool(
            anker_sp_eid
            or cfg.get(CONF_FORCE_CHARGE_SWITCH_ENTITY)
            or cfg.get(CONF_ANKER_POWER_DIRECTION_ENTITY)
        )
    )
    sigen_force_charge = (
        adapter.adapter_id == INVERTER_BACKEND_SIGENERGY
        and intent.intent == InverterIntentType.FORCE_CHARGE
    )
    skip_min_soc = sigen_force_charge or (
        anker_custom
        and intent.intent
        not in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        )
    )

    if intent.target_soc_pct is not None and not skip_min_soc:
        storage.mark_inverter_field_modified("min_soc")
        if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
            storage.record_inverter_last_written(
                "min_soc", float(snap_victron_min_soc(float(intent.target_soc_pct)))
            )
        elif cfg.get(CONF_MIN_SOC_ENTITY) and hasattr(adapter, "_compute_aligned_number_target"):
            step = float(max(1, adapter.capabilities.min_soc_step_pct))
            max_soc = float(max(10, min(100, adapter.capabilities.max_writable_reserve_soc)))
            clamped = (
                float(max(10, min(int(round(max_soc)), int(round(float(intent.target_soc_pct))))))
                if solax_method
                else float(min(max_soc, float(intent.target_soc_pct)))
            )
            if (
                adapter.adapter_id == INVERTER_BACKEND_SIGENERGY
                and intent.intent == InverterIntentType.HOLD_BATTERY
            ):
                clamped = max(0.0, min(95.0, clamped))
                live_s = read_float(hass, cfg.get(CONF_BATTERY_SOC))
                if live_s is not None:
                    clamped = float(min(clamped, max(1.0, float(live_s) - 2.0)))
            if hasattr(adapter, "convert_min_soc_to_hw"):
                storage.record_inverter_last_written("min_soc", round(clamped, 1))
            else:
                aligned = adapter._compute_aligned_number_target(
                    hass, str(cfg[CONF_MIN_SOC_ENTITY]), clamped, step_override=step
                )
                storage.record_inverter_last_written("min_soc", float(aligned))
        else:
            storage.record_inverter_last_written("min_soc", float(intent.target_soc_pct))

    if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
        storage.mark_inverter_field_modified("grid_mode")
        storage.record_inverter_last_written("grid_mode", 2)
        storage.mark_inverter_field_modified("grid_setpoint")
        storage.record_inverter_last_written("grid_setpoint", 0.0)
        return

    if intent.intent not in (
        InverterIntentType.FORCE_CHARGE,
        InverterIntentType.FORCE_EXPORT,
        InverterIntentType.HOLD_BATTERY,
        InverterIntentType.SELF_USE,
    ):
        return

    storage.mark_inverter_field_modified("grid_setpoint")
    if intent.intent == InverterIntentType.FORCE_CHARGE:
        sp_w = max(0.0, float(intent.target_power_kw) * 1000.0) if intent.target_power_kw is not None else 0.0
    elif intent.intent == InverterIntentType.FORCE_EXPORT:
        sp_w = -max(0.0, float(intent.target_power_kw) * 1000.0) if intent.target_power_kw is not None else 0.0
    else:
        sp_w = 0.0
    if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
        storage.record_inverter_last_written("grid_setpoint", float(int(round(sp_w))))
    elif adapter.adapter_id == INVERTER_BACKEND_ANKER_SOLIX and anker_sp_eid:
        st_sp = hass.states.get(anker_sp_eid)
        attrs_sp = (st_sp.attributes or {}) if st_sp is not None else {}
        unit_sp = str(attrs_sp.get("unit_of_measurement") or "W").strip().lower()
        try:
            is_signed = float(attrs_sp.get("min", 0.0)) < 0.0
        except (ValueError, TypeError):
            is_signed = False
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            ak_w = max(200.0, abs(float(intent.target_power_kw or 0.0)) * 1000.0 or (float(intent.max_charge_rate_kw or 2.0) * 1000.0))
            mag_sp = (ak_w / 1000.0) if unit_sp == "kw" else ak_w
            storage.record_inverter_last_written("grid_setpoint", float(-mag_sp if is_signed else mag_sp))
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            ak_w = max(200.0, abs(float(intent.target_power_kw or 0.0)) * 1000.0 or (float(intent.max_export_rate_kw or 2.0) * 1000.0))
            mag_sp = (ak_w / 1000.0) if unit_sp == "kw" else ak_w
            storage.record_inverter_last_written("grid_setpoint", float(mag_sp))
        else:
            storage.record_inverter_last_written("grid_setpoint", 0.0)
    elif adapter.adapter_id in PLUGIN_BATTERY_BACKENDS:
        plug_sp_eid = str(cfg.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or "").strip()
        if plug_sp_eid:
            st_sp = hass.states.get(plug_sp_eid)
            attrs_sp = (st_sp.attributes or {}) if st_sp is not None else {}
            unit_sp = str(attrs_sp.get("unit_of_measurement") or "W").strip().lower()
            try:
                is_signed = float(attrs_sp.get("min", 0.0)) < 0.0
            except (ValueError, TypeError):
                is_signed = adapter.adapter_id in (INVERTER_BACKEND_HOYMILES_MS_A2, INVERTER_BACKEND_SESSY)
            if intent.intent == InverterIntentType.FORCE_CHARGE:
                p_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0 or (float(intent.max_charge_rate_kw or 2.0) * 1000.0)
                mag_sp = (p_w / 1000.0) if unit_sp == "kw" else p_w
                storage.record_inverter_last_written("grid_setpoint", float(-mag_sp if is_signed else mag_sp))
            elif intent.intent == InverterIntentType.FORCE_EXPORT:
                p_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0 or (float(intent.max_export_rate_kw or 2.0) * 1000.0)
                mag_sp = (p_w / 1000.0) if unit_sp == "kw" else p_w
                storage.record_inverter_last_written("grid_setpoint", float(mag_sp))
            else:
                storage.record_inverter_last_written("grid_setpoint", 0.0)
        ctrl_en_eid = str(cfg.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
        if ctrl_en_eid and intent.intent in (
            InverterIntentType.HOLD_BATTERY,
            InverterIntentType.FORCE_CHARGE,
            InverterIntentType.FORCE_EXPORT,
        ):
            if adapter.adapter_id in (INVERTER_BACKEND_MARSTEK_VENUS, INVERTER_BACKEND_ECOFLOW) and ctrl_en_eid.startswith(("switch.", "input_boolean.")):
                storage.mark_inverter_field_modified(f"extra:{ctrl_en_eid}")
                storage.record_inverter_last_written(f"extra:{ctrl_en_eid}", "on")
            elif adapter.adapter_id == INVERTER_BACKEND_ZENDURE_SOLARFLOW and ctrl_en_eid.startswith(("switch.", "input_boolean.")):
                storage.mark_inverter_field_modified(f"extra:{ctrl_en_eid}")
                storage.record_inverter_last_written(f"extra:{ctrl_en_eid}", "off")
        wm_eid = adapter.get_work_mode_entity_id(cfg)
        if wm_eid:
            storage.mark_inverter_field_modified("work_mode")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.intent == InverterIntentType.FORCE_CHARGE:
            storage.mark_inverter_field_modified("charge_limit")
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and intent.intent in (
            InverterIntentType.FORCE_EXPORT,
            InverterIntentType.HOLD_BATTERY,
            InverterIntentType.FORCE_CHARGE,
        ):
            storage.mark_inverter_field_modified("discharge_limit")
    elif adapter.adapter_id in WHOLE_HOME_HYBRID_BACKENDS:
        wm_eid = adapter.get_work_mode_entity_id(cfg)
        if wm_eid:
            storage.mark_inverter_field_modified("work_mode")
        chg_sw_eid = str(cfg.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        if chg_sw_eid and intent.intent in (InverterIntentType.FORCE_CHARGE, InverterIntentType.SELF_USE, InverterIntentType.HOLD_BATTERY):
            storage.mark_inverter_field_modified(f"extra:{chg_sw_eid}")
            storage.record_inverter_last_written(f"extra:{chg_sw_eid}", "on" if intent.intent == InverterIntentType.FORCE_CHARGE else "off")
        exp_sel_eid = str(cfg.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
        if exp_sel_eid and adapter.adapter_id == INVERTER_BACKEND_TESLA_POWERWALL:
            storage.mark_inverter_field_modified(f"extra:{exp_sel_eid}")
        if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.intent == InverterIntentType.FORCE_CHARGE:
            storage.mark_inverter_field_modified("charge_limit")
            if intent.target_power_kw is not None:
                c_eid = str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY])
                st_c = hass.states.get(c_eid)
                u_c = str((st_c.attributes or {}).get("unit_of_measurement") or "W").strip().lower() if st_c else "w"
                c_val = abs(float(intent.target_power_kw)) if u_c == "kw" else abs(float(intent.target_power_kw)) * 1000.0
                storage.record_inverter_last_written("charge_limit", round(c_val, 3))
        if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and (
            intent.intent in (InverterIntentType.FORCE_EXPORT, InverterIntentType.HOLD_BATTERY)
            or (
                adapter.adapter_id == INVERTER_BACKEND_HUAWEI_SOLAR
                and intent.intent == InverterIntentType.FORCE_CHARGE
            )
        ):
            storage.mark_inverter_field_modified("discharge_limit")
            if intent.intent in (InverterIntentType.HOLD_BATTERY, InverterIntentType.FORCE_CHARGE):
                storage.record_inverter_last_written("discharge_limit", 0.0)
            elif intent.target_power_kw is not None:
                d_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
                st_d = hass.states.get(d_eid)
                u_d = str((st_d.attributes or {}).get("unit_of_measurement") or "W").strip().lower() if st_d else "w"
                d_val = abs(float(intent.target_power_kw)) if u_d == "kw" else abs(float(intent.target_power_kw)) * 1000.0
                storage.record_inverter_last_written("discharge_limit", round(d_val, 3))

    if solax_method == SOLAX_CTRL_MODE1:
        rc_mode_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        if rc_mode_eid:
            if intent.intent == InverterIntentType.SELF_USE:
                desired_key = "disabled"
            elif intent.intent == InverterIntentType.HOLD_BATTERY:
                desired_key = (
                    "no_discharge"
                    if resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS["no_discharge"])
                    else "battery_control"
                )
            elif intent.intent == InverterIntentType.FORCE_CHARGE:
                desired_key = "battery_control"
            else:
                desired_key = "grid_control"
            opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS[desired_key])
            storage.mark_inverter_field_modified("rc_mode")
            if opt:
                storage.record_inverter_last_written("rc_mode", opt)
        if intent.intent == InverterIntentType.SELF_USE and cfg.get(CONF_WORK_MODE_ENTITY):
            wm_opt = resolve_select_option(
                hass, str(cfg[CONF_WORK_MODE_ENTITY]), _WORK_MODE_OPTIONS["self_use"]
            )
            storage.mark_inverter_field_modified("work_mode")
            if wm_opt:
                storage.record_inverter_last_written("work_mode", wm_opt)
        return

    if solax_method == SOLAX_CTRL_SOFAR_PASSIVE:
        wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
        if wm_eid:
            opt_key = "self_use" if intent.intent == InverterIntentType.SELF_USE else "passive"
            wm_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS[opt_key])
            storage.mark_inverter_field_modified("work_mode")
            if wm_opt:
                storage.record_inverter_last_written("work_mode", wm_opt)
        return

    # Standard Work Mode / Generic HA / other brand adapters
    storage.mark_inverter_field_modified("work_mode")
    wm_eid = adapter.get_work_mode_entity_id(cfg)
    if wm_eid:
        wm_opt = None
        if adapter.adapter_id == INVERTER_BACKEND_SIGENERGY and hasattr(adapter, "resolve_ems_option"):
            wm_opt = adapter.resolve_ems_option(hass, cfg, str(wm_eid), intent.intent)
        elif adapter.adapter_id == INVERTER_BACKEND_SOLAREDGE and hasattr(adapter, "resolve_mode_option"):
            wm_opt = adapter.resolve_mode_option(hass, str(wm_eid), intent.intent)
        elif adapter.adapter_id == INVERTER_BACKEND_FOXESS:
            fox_prefs = {
                InverterIntentType.SELF_USE: ("Self Use", "Self-Use", "SelfUse"),
                InverterIntentType.HOLD_BATTERY: ("Back-up", "Backup", "Back Up"),
                InverterIntentType.FORCE_CHARGE: ("Force Charge", "Forced Charge", "Back-up"),
                InverterIntentType.FORCE_EXPORT: ("Force Discharge", "Forced Discharge", "Feed-in First", "Feed-in Priority"),
            }
            wm_opt = resolve_select_option(hass, str(wm_eid), fox_prefs.get(intent.intent, ("Self Use",)))
        elif adapter.adapter_id == INVERTER_BACKEND_GIVENERGY:
            giv_prefs = {
                InverterIntentType.FORCE_EXPORT: ("Timed Export", "Export", "Timed Discharge"),
            }
            wm_opt = resolve_select_option(hass, str(wm_eid), giv_prefs.get(intent.intent, ("Eco", "Self Consumption", "Dynamic")))
        elif adapter.adapter_id == INVERTER_BACKEND_GOODWE:
            gw_m = adapter._effective_control_method(cfg) if hasattr(adapter, "_effective_control_method") else ""
            if gw_m == GOODWE_CTRL_EMS:
                if intent.intent == InverterIntentType.FORCE_CHARGE and hasattr(adapter, "resolve_ems_charge_option"):
                    wm_opt = adapter.resolve_ems_charge_option(hass, cfg, str(wm_eid))
                else:
                    gw_k = {
                        InverterIntentType.SELF_USE: "self_use",
                        InverterIntentType.HOLD_BATTERY: "hold",
                        InverterIntentType.FORCE_EXPORT: "force_export",
                    }.get(intent.intent, "self_use")
                    wm_opt = resolve_select_option(hass, str(wm_eid), _GOODWE_EMS_OPTIONS[gw_k])
            else:
                gw_k = {
                    InverterIntentType.SELF_USE: "self_use",
                    InverterIntentType.HOLD_BATTERY: "hold",
                    InverterIntentType.FORCE_CHARGE: "force_charge",
                    InverterIntentType.FORCE_EXPORT: "force_export",
                }.get(intent.intent, "self_use")
                wm_opt = resolve_select_option(hass, str(wm_eid), _GOODWE_OP_OPTIONS[gw_k])
        elif hasattr(adapter, "_resolve_mode_option") and not solax_method:
            wm_opt = adapter._resolve_mode_option(hass, cfg, str(wm_eid), intent.intent)
        elif solax_method:
            key_map = {
                InverterIntentType.SELF_USE: "self_use",
                InverterIntentType.HOLD_BATTERY: "hold",
                InverterIntentType.FORCE_CHARGE: "force_charge",
                InverterIntentType.FORCE_EXPORT: "force_export",
            }
            wm_opt = resolve_select_option(
                hass, str(wm_eid), _WORK_MODE_OPTIONS[key_map.get(intent.intent, "self_use")]
            )
        if wm_opt:
            storage.record_inverter_last_written("work_mode", wm_opt)

    def _rec_extra(conf_k: str, written_val: Any) -> None:
        e = str(cfg.get(conf_k) or "").strip()
        if e and written_val is not None:
            storage.record_inverter_extra_last_written(e, written_val)

    if anker_custom and anker_sp_eid:
        if cfg.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) and intent.intent == InverterIntentType.FORCE_CHARGE:
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "on")
        return

    if adapter.adapter_id == INVERTER_BACKEND_SIGENERGY and hasattr(adapter, "resolve_force_export_targets"):
        rem_sw = str(cfg.get(CONF_SIGEN_REMOTE_EMS_SWITCH) or "").strip()
        if rem_sw:
            orig_rem = storage.get_inverter_extra_original(rem_sw)
            if str(orig_rem or "").strip().lower() == "off":
                storage.record_inverter_extra_last_written(rem_sw, "on")
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            if cfg.get(CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY) and intent.target_soc_pct is not None:
                _rec_extra(CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY, round(max(20.0, min(100.0, float(intent.target_soc_pct))), 1))
            if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                chg_v = adapter.resolve_force_charge_value(hass, cfg, intent)
                if chg_v is not None:
                    storage.mark_inverter_field_modified("charge_limit")
                    storage.record_inverter_last_written("charge_limit", chg_v)
        elif intent.intent == InverterIntentType.HOLD_BATTERY and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            storage.mark_inverter_field_modified("discharge_limit")
            storage.record_inverter_last_written("discharge_limit", 0.0)
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            exp_v, dis_v = adapter.resolve_force_export_targets(hass, cfg, intent)
            if exp_v is not None:
                storage.mark_inverter_field_modified("export_limit")
                storage.record_inverter_last_written("export_limit", exp_v)
            if dis_v is not None and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", dis_v)
        return

    if adapter.adapter_id == INVERTER_BACKEND_FOXESS and hasattr(adapter, "resolve_force_export_targets"):
        if intent.intent == InverterIntentType.FORCE_EXPORT:
            exp_p, dis_p = adapter.resolve_force_export_targets(hass, cfg, intent)
            if exp_p is not None:
                storage.mark_inverter_field_modified("export_limit")
                storage.record_inverter_last_written("export_limit", exp_p[0])
            if dis_p is not None and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", dis_p[0])
        elif intent.intent == InverterIntentType.HOLD_BATTERY and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            storage.mark_inverter_field_modified("discharge_limit")
            storage.record_inverter_last_written("discharge_limit", 0.0)
        elif intent.intent == InverterIntentType.FORCE_CHARGE:
            if cfg.get(CONF_FOX_MAX_SOC_ENTITY) and intent.target_soc_pct is not None:
                _rec_extra(CONF_FOX_MAX_SOC_ENTITY, round(max(10.0, min(100.0, float(intent.target_soc_pct))), 1))
            if cfg.get(CONF_FOX_CHARGE_PERIOD_INVERTER_ID):
                storage.mark_inverter_field_modified("fox_charge_period")
            if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                val_c, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_charge_kw(cfg, intent))
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", val_c)
        return

    if adapter.adapter_id == INVERTER_BACKEND_GIVENERGY and hasattr(adapter, "resolve_force_export_kw"):
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            _rec_extra(CONF_GIV_CHARGE_START1, "00:00")
            _rec_extra(CONF_GIV_CHARGE_END1, "23:59")
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "on")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "off")
            if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
                _rec_extra(CONF_GIV_PAUSE_MODE_ENTITY, resolve_select_option(hass, str(cfg[CONF_GIV_PAUSE_MODE_ENTITY]), ("Disabled", "Not Paused", "Off")) or "Disabled")
            if cfg.get(CONF_GIV_ECO_SWITCH_ENTITY) and not cfg.get(CONF_WORK_MODE_ENTITY):
                _rec_extra(CONF_GIV_ECO_SWITCH_ENTITY, "on")
            if cfg.get(CONF_GIV_CHARGE_TARGET_SOC_ENTITY) and intent.target_soc_pct is not None:
                t_s = round(max(4.0, min(100.0, float(intent.target_soc_pct))), 1)
                _rec_extra(CONF_GIV_CHARGE_TARGET_SOC_ENTITY, t_s)
                _rec_extra(CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY, "on" if t_s < 99.5 else "off")
            if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                val_c, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_charge_kw(cfg, intent))
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", val_c)
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            _rec_extra(CONF_GIV_DISCHARGE_START1, "00:00")
            _rec_extra(CONF_GIV_DISCHARGE_END1, "23:59")
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "off")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "on")
            if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
                _rec_extra(CONF_GIV_PAUSE_MODE_ENTITY, resolve_select_option(hass, str(cfg[CONF_GIV_PAUSE_MODE_ENTITY]), ("Disabled", "Not Paused", "Off")) or "Disabled")
            if cfg.get(CONF_GIV_ECO_SWITCH_ENTITY) and not cfg.get(CONF_WORK_MODE_ENTITY):
                _rec_extra(CONF_GIV_ECO_SWITCH_ENTITY, "off")
            if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                val_d, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_export_kw(hass, cfg, intent))
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", val_d)
        elif intent.intent == InverterIntentType.HOLD_BATTERY:
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "off")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "off")
            if cfg.get(CONF_GIV_PAUSE_MODE_ENTITY):
                _rec_extra(CONF_GIV_PAUSE_MODE_ENTITY, resolve_select_option(hass, str(cfg[CONF_GIV_PAUSE_MODE_ENTITY]), ("PauseDischarge", "Pause Discharge", "PauseBoth", "Pause Both")) or "PauseDischarge")
            if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", 0.0)
        return

    if adapter.adapter_id == INVERTER_BACKEND_LUXPOWER and hasattr(adapter, "resolve_force_export_kw"):
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            _rec_extra(CONF_LUX_AC_CHARGE_START1, "00:00")
            _rec_extra(CONF_LUX_AC_CHARGE_END1, "23:59")
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "on")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "off")
            if cfg.get(CONF_LUX_AC_CHARGE_SOC_ENTITY) and intent.target_soc_pct is not None:
                _rec_extra(CONF_LUX_AC_CHARGE_SOC_ENTITY, round(max(20.0, min(100.0, float(intent.target_soc_pct))), 1))
            if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                val_c, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_charge_kw(cfg, intent))
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", val_c)
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            _rec_extra(CONF_LUX_DISCHARGE_START1, "00:00")
            _rec_extra(CONF_LUX_DISCHARGE_END1, "23:59")
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "off")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "on")
            if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                val_d, _ = adapter.convert_kw_to_entity_units(hass, cfg, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_export_kw(hass, cfg, intent))
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", val_d)
        elif intent.intent == InverterIntentType.HOLD_BATTERY:
            _rec_extra(CONF_FORCE_CHARGE_SWITCH_ENTITY, "off")
            _rec_extra(CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "off")
            if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", 0.0)
        return

    if adapter.adapter_id in SUNSYNK_DEYE_BACKENDS and hasattr(adapter, "resolve_force_export_targets"):
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            _rec_extra(CONF_SUNSYNK_PROG1_TIME_ENTITY, "00:00")
            _rec_extra(CONF_SUNSYNK_PROG2_TIME_ENTITY, "23:55")
            _rec_extra(CONF_SUNSYNK_USE_TIMER_ENTITY, "on")
            _rec_extra(CONF_SUNSYNK_PROG1_CHARGE_ENTITY, "on")
            cp = adapter.resolve_force_charge_val(hass, cfg, intent)
            if cp is not None and cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", cp[0])
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            _rec_extra(CONF_SUNSYNK_PROG1_TIME_ENTITY, "00:00")
            _rec_extra(CONF_SUNSYNK_PROG2_TIME_ENTITY, "23:55")
            _rec_extra(CONF_SUNSYNK_USE_TIMER_ENTITY, "on")
            _rec_extra(CONF_SUNSYNK_PROG1_CHARGE_ENTITY, "off")
            _rec_extra(CONF_SUNSYNK_SOLAR_SELL_ENTITY, "on")
            ms_p, dis_p = adapter.resolve_force_export_targets(hass, cfg, intent)
            if ms_p is not None and cfg.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY):
                _rec_extra(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY, ms_p[0])
            if dis_p is not None and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", dis_p[0])
        elif intent.intent == InverterIntentType.HOLD_BATTERY:
            _rec_extra(CONF_SUNSYNK_PROG1_CHARGE_ENTITY, "off")
            if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
                storage.mark_inverter_field_modified("discharge_limit")
                storage.record_inverter_last_written("discharge_limit", 0.0)
        return

    if adapter.adapter_id == INVERTER_BACKEND_SOLAREDGE and hasattr(adapter, "resolve_force_export_kw"):
        if cfg.get(CONF_SE_CONTROL_MODE_ENTITY):
            rc_opt = resolve_select_option(hass, str(cfg[CONF_SE_CONTROL_MODE_ENTITY]), ("Remote Control", "4"))
            if rc_opt:
                _rec_extra(CONF_SE_CONTROL_MODE_ENTITY, rc_opt)
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            if cfg.get(CONF_SE_AC_CHARGE_POLICY_ENTITY):
                ac_opt = resolve_select_option(hass, str(cfg[CONF_SE_AC_CHARGE_POLICY_ENTITY]), ("Always Allowed", "Always", "Unlimited"))
                if ac_opt:
                    _rec_extra(CONF_SE_AC_CHARGE_POLICY_ENTITY, ac_opt)
            if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
                val_c = adapter._convert_kw_to_entity_units(hass, str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_charge_kw(hass, cfg, intent))
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", val_c)
        elif intent.intent == InverterIntentType.FORCE_EXPORT and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            val_d = adapter._convert_kw_to_entity_units(hass, str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]), adapter.resolve_force_export_kw(hass, cfg, intent))
            storage.mark_inverter_field_modified("discharge_limit")
            storage.record_inverter_last_written("discharge_limit", val_d)
        elif intent.intent == InverterIntentType.HOLD_BATTERY and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
            storage.mark_inverter_field_modified("discharge_limit")
            storage.record_inverter_last_written("discharge_limit", 0.0)
        return

    if adapter.adapter_id == INVERTER_BACKEND_GOODWE:
        gw_m = adapter._effective_control_method(cfg) if hasattr(adapter, "_effective_control_method") else ""
        if gw_m == GOODWE_CTRL_EMS and cfg.get(CONF_GOODWE_EMS_POWER_ENTITY):
            if intent.intent == InverterIntentType.HOLD_BATTERY:
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", 0.0)
            elif intent.intent == InverterIntentType.FORCE_CHARGE:
                rated = adapter._resolve_rated_power_kw(hass, cfg) if hasattr(adapter, "_resolve_rated_power_kw") else 5.0
                ckw = float(intent.target_power_kw) if (intent.target_power_kw and intent.target_power_kw > 0.0) else (float(intent.max_charge_rate_kw) if (intent.max_charge_rate_kw and intent.max_charge_rate_kw > 0.0) else rated)
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", float(round(ckw * 1000.0)))
            elif intent.intent == InverterIntentType.FORCE_EXPORT:
                rated = adapter._resolve_rated_power_kw(hass, cfg) if hasattr(adapter, "_resolve_rated_power_kw") else 5.0
                dkw = float(intent.target_power_kw) if (intent.target_power_kw and intent.target_power_kw > 0.0) else (float(intent.max_export_rate_kw) if (intent.max_export_rate_kw and intent.max_export_rate_kw > 0.0) else rated)
                if cfg.get(CONF_HOME_POWER) or cfg.get(CONF_PHASE_L1) or cfg.get(CONF_PHASE_L2) or cfg.get(CONF_PHASE_L3):
                    tel = adapter.read_telemetry(hass, cfg)
                    dkw = round((dkw + max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))) / 0.95, 3)
                storage.mark_inverter_field_modified("charge_limit")
                storage.record_inverter_last_written("charge_limit", float(round(dkw * 1000.0)))
        else:
            if intent.intent == InverterIntentType.FORCE_CHARGE:
                if cfg.get(CONF_GOODWE_ECO_SOC_ENTITY) and intent.target_soc_pct is not None:
                    _rec_extra(CONF_GOODWE_ECO_SOC_ENTITY, round(max(10.0, min(100.0, float(intent.target_soc_pct))), 1))
                if cfg.get(CONF_GOODWE_ECO_POWER_ENTITY) and hasattr(adapter, "compute_eco_power_pct"):
                    _rec_extra(CONF_GOODWE_ECO_POWER_ENTITY, float(adapter.compute_eco_power_pct(hass, cfg, intent.target_power_kw)))
            elif intent.intent == InverterIntentType.FORCE_EXPORT:
                if cfg.get(CONF_GOODWE_ECO_POWER_ENTITY) and hasattr(adapter, "compute_eco_power_pct"):
                    _rec_extra(CONF_GOODWE_ECO_POWER_ENTITY, float(adapter.compute_eco_power_pct(hass, cfg, intent.target_power_kw)))
        return

    if intent.intent == InverterIntentType.FORCE_CHARGE and intent.target_power_kw:
        chg_eid = cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
        if chg_eid:
            chg_eid_s = str(chg_eid)
            chg_st = hass.states.get(chg_eid_s)
            unit = str((chg_st.attributes if chg_st else {}).get("unit_of_measurement", "")).strip().lower()
            raw_val = None
            if unit == "w":
                raw_val = float(round(abs(intent.target_power_kw) * 1000.0))
            elif unit == "kw":
                raw_val = float(round(abs(intent.target_power_kw), 2))
            if raw_val is not None and hasattr(adapter, "_compute_aligned_number_target"):
                raw_val = float(adapter._compute_aligned_number_target(hass, chg_eid_s, raw_val))
            storage.mark_inverter_field_modified("charge_limit")
            if raw_val is not None:
                storage.record_inverter_last_written("charge_limit", raw_val)

    if intent.intent == InverterIntentType.FORCE_EXPORT and intent.target_power_kw and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
        dis_eid_s = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
        dis_st = hass.states.get(dis_eid_s)
        unit = str((dis_st.attributes if dis_st else {}).get("unit_of_measurement", "")).strip().lower()
        raw_val = None
        if unit == "w":
            raw_val = float(round(abs(intent.target_power_kw) * 1000.0))
        elif unit == "kw":
            raw_val = float(round(abs(intent.target_power_kw), 2))
        if raw_val is not None and hasattr(adapter, "_compute_aligned_number_target"):
            raw_val = float(adapter._compute_aligned_number_target(hass, dis_eid_s, raw_val))
        storage.mark_inverter_field_modified("discharge_limit")
        if raw_val is not None:
            storage.record_inverter_last_written("discharge_limit", raw_val)


def reconcile_inverter_baseline(
    coordinator: GridIQCoordinator,
    *,
    only_modified: bool = True,
    clear_resolved: bool = True,
) -> tuple[set[str], set[str], bool]:
    """Compare each tracked inverter field against original and last_written values.

    Returns (fields_to_rewrite, fields_offline, storage_changed).
    Clears fields that already match original or were manually changed by the user.
    """
    hass = coordinator.hass
    cfg = coordinator.config
    storage = coordinator.storage
    baseline = storage.get_inverter_baseline()
    adapter = get_active_inverter_adapter(coordinator)
    solax_method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )
    modified = storage.get_modified_inverter_fields()
    changed = False

    # SolaX Mode 1 RAM and Sofar Passive never write charge/discharge limits; drop any stale flags
    if solax_method in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE):
        for unused_lim in ("charge_limit", "discharge_limit"):
            if unused_lim in modified:
                storage.clear_inverter_field(unused_lim)
                modified.discard(unused_lim)
                changed = True

    def _tracked(field_name: str, orig_val: Any) -> bool:
        if only_modified:
            return field_name in modified
        return field_name in modified or orig_val is not None

    to_rewrite: set[str] = set()
    offline: set[str] = set()

    def _handle(field_name: str, status: str) -> None:
        nonlocal changed
        if status in ("clear_ok", "clear_user_changed"):
            if status == "clear_user_changed":
                _LOGGER.info(
                    "GridIQ restore (%s): leaving '%s' untouched because user changed it",
                    adapter.adapter_id,
                    field_name,
                )
            if clear_resolved:
                storage.clear_inverter_field(field_name)
                changed = True
        elif status == "offline":
            offline.add(field_name)
        else:
            to_rewrite.add(field_name)

    # 1. Minimum SoC (uses adapter.read_min_soc so GoodWe DoD & custom scaling match cleanly)
    orig_soc = baseline.get("original_min_soc_pct")
    min_soc_eid = (
        cfg.get(CONF_GX_MIN_SOC_ENTITY)
        if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX
        else (
            cfg.get(CONF_MIN_SOC_ENTITY) or cfg.get(CONF_SUNSYNK_PROG1_SOC_ENTITY)
            if adapter.adapter_id in SUNSYNK_DEYE_BACKENDS
            else cfg.get(CONF_MIN_SOC_ENTITY)
        )
    )
    if _tracked("min_soc", orig_soc):
        if orig_soc is None or not min_soc_eid:
            if clear_resolved and "min_soc" in modified:
                storage.clear_inverter_field("min_soc")
                changed = True
        else:
            if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
                exp_soc = float(snap_victron_min_soc(float(orig_soc)))
                cur_soc = adapter.read_min_soc(hass, cfg)
            elif hasattr(adapter, "convert_min_soc_to_hw"):
                max_soc = float(max(10, min(100, adapter.capabilities.max_writable_reserve_soc)))
                exp_soc = min(max_soc, float(orig_soc))
                cur_soc = adapter.read_min_soc(hass, cfg)
            elif solax_method:
                clamped = float(max(10, min(100, int(round(float(orig_soc))))))
                exp_soc = float(
                    adapter._compute_aligned_number_target(
                        hass, str(min_soc_eid), clamped, step_override=1.0
                    )
                )
                cur_soc = read_float(hass, str(min_soc_eid))
            else:
                step = float(max(1, adapter.capabilities.min_soc_step_pct))
                max_soc = float(max(10, min(100, adapter.capabilities.max_writable_reserve_soc)))
                exp_soc = float(
                    adapter._compute_aligned_number_target(
                        hass, str(min_soc_eid), min(max_soc, float(orig_soc)), step_override=step
                    )
                )
                cur_soc = read_float(hass, str(min_soc_eid))
            lw_soc = storage.get_inverter_last_written("min_soc")
            _handle("min_soc", reconcile_baseline_field(cur_soc, exp_soc, lw_soc, tol=0.5))

    # 2. Charge & Discharge Power Limits (skipped on SolaX Mode 1 / Sofar Passive)
    if solax_method not in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE):
        exp_lim_eid = cfg.get(CONF_EXPORT_LIMIT_ENTITY)
        is_num_exp = bool(exp_lim_eid and str(exp_lim_eid).split(".", 1)[0] in ("number", "input_number"))
        lim_specs: list[tuple[str, str, Any]] = [
            ("charge_limit", "original_charge_limit", cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or cfg.get(CONF_GOODWE_EMS_POWER_ENTITY)),
            ("discharge_limit", "original_discharge_limit", cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)),
        ]
        if is_num_exp and not baseline.get("pv_curtailment_active"):
            lim_specs.append(("export_limit", "original_export_limit", exp_lim_eid))
        for f_name, orig_key, conf_eid in lim_specs:
            orig_lim = baseline.get(orig_key)
            if _tracked(f_name, orig_lim):
                if orig_lim is None or not conf_eid:
                    if clear_resolved and f_name in modified:
                        storage.clear_inverter_field(f_name)
                        changed = True
                else:
                    eff_orig = orig_lim
                    if (
                        f_name == "export_limit"
                        and adapter.adapter_id == INVERTER_BACKEND_SIGENERGY
                        and hasattr(adapter, "resolve_restore_export_limit_value")
                    ):
                        max_exp_ctrl = float(coordinator.controls.get("max_export_rate", 0.0) or 0.0)
                        sigen_exp = adapter.resolve_restore_export_limit_value(
                            hass,
                            str(conf_eid),
                            orig_lim,
                            max_export_rate_kw=max_exp_ctrl if max_exp_ctrl > 0.0 else None,
                            allow_max_lift=False,
                        )
                        if sigen_exp is None:
                            _handle(f_name, "clear_ok")
                            continue
                        eff_orig = sigen_exp
                    exp_lim, tol = _expected_limit_target(adapter, hass, str(conf_eid), eff_orig)
                    cur_lim = read_float(hass, str(conf_eid))
                    lw_lim = storage.get_inverter_last_written(f_name)
                    _handle(f_name, reconcile_baseline_field(cur_lim, exp_lim, lw_lim, tol=tol))

    # 3. Work Mode (respects brand-specific get_work_mode_entity_id & heals legacy forced-mode baselines)
    orig_wm = baseline.get("original_work_mode")
    wm_eid = adapter.get_work_mode_entity_id(cfg)
    if orig_wm and wm_eid:
        healed_wm, was_healed = sanitize_baseline_work_mode(hass, adapter, cfg, str(wm_eid), str(orig_wm))
        if was_healed:
            baseline["original_work_mode"] = healed_wm
            orig_wm = healed_wm
            changed = True
    if _tracked("work_mode", orig_wm):
        if orig_wm is None or not wm_eid:
            if clear_resolved and "work_mode" in modified:
                storage.clear_inverter_field("work_mode")
                changed = True
        else:
            cur_wm = _read_avail_state_str(hass, str(wm_eid))
            lw_wm = storage.get_inverter_last_written("work_mode")
            # If the inverter is currently stranded in a forced override mode while restoring
            # (e.g. captured from a prior automation before GridIQ wrote), always switch it to safe Self-Use.
            if cur_wm and lw_wm is None and is_forced_override_work_mode(adapter.adapter_id, cur_wm, cfg):
                _handle("work_mode", "rewrite")
            else:
                _handle("work_mode", reconcile_baseline_field(cur_wm, orig_wm, lw_wm, is_str=True))

    # 4. SolaX Mode 1 Remote Control Mode
    if solax_method == SOLAX_CTRL_MODE1 and "rc_mode" in modified:
        rc_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        dis_opt = resolve_select_option(hass, rc_eid, _MODE1_OPTIONS["disabled"]) if rc_eid else None
        if not rc_eid or not dis_opt:
            if clear_resolved:
                storage.clear_inverter_field("rc_mode")
                changed = True
        else:
            cur_rc = _read_avail_state_str(hass, rc_eid)
            lw_rc = storage.get_inverter_last_written("rc_mode")
            _handle(
                "rc_mode",
                reconcile_baseline_field(cur_rc, dis_opt, lw_rc, is_str=True),
            )

    # 5. Grid / Anker Power Setpoint (verifiable on Victron GX and Anker SOLIX setpoint entity)
    if "grid_setpoint" in modified:
        if has_grid_setpoint_readback(coordinator):
            if adapter.adapter_id == INVERTER_BACKEND_ANKER_SOLIX:
                sp_eid = cfg.get(CONF_ANKER_POWER_SETPOINT_ENTITY)
                st_sp = hass.states.get(str(sp_eid)) if sp_eid else None
                u_sp = str((st_sp.attributes if st_sp else {}).get("unit_of_measurement") or "W").strip().lower()
                sp_tol = 0.05 if u_sp == "kw" else 5.0
            elif adapter.adapter_id in PLUGIN_BATTERY_BACKENDS:
                sp_eid = cfg.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY)
                st_sp = hass.states.get(str(sp_eid)) if sp_eid else None
                u_sp = str((st_sp.attributes if st_sp else {}).get("unit_of_measurement") or "W").strip().lower()
                sp_tol = 0.05 if u_sp == "kw" else 5.0
            else:
                sp_eid = cfg.get(CONF_GX_GRID_SETPOINT_ENTITY)
                sp_tol = 5.0
            cur_sp = read_float(hass, str(sp_eid))
            lw_sp = storage.get_inverter_last_written("grid_setpoint")
            _handle("grid_setpoint", reconcile_baseline_field(cur_sp, 0.0, lw_sp, tol=sp_tol))
        else:
            to_rewrite.add("grid_setpoint")

    # 6. Grid Relay / VE.Bus Mode (handles both `grid_mode` and legacy `vebus_mode`)
    for gm_key in ("grid_mode", "vebus_mode"):
        if gm_key in modified:
            has_gm_rb = bool(
                adapter.capabilities.supports_island_mode
                and (cfg.get(CONF_GX_VEBUS_MODE_ENTITY) or cfg.get(CONF_GRID_SWITCH_POSITION))
            )
            if has_gm_rb:
                cur_gm = read_grid_connection_mode(coordinator)
                lw_gm = storage.get_inverter_last_written(gm_key) or storage.get_inverter_last_written("grid_mode")
                _handle(
                    gm_key,
                    reconcile_baseline_field(cur_gm, GRID_MODE_ON_GRID, lw_gm, tol=0.1),
                )
            elif clear_resolved:
                storage.clear_inverter_field(gm_key)
                changed = True

    # 7. Persistent brand-specific auxiliary entities (`extra:<entity_id>`) & FoxESS charge period
    extra_origs = baseline.get("extra_originals") if isinstance(baseline.get("extra_originals"), dict) else {}
    extra_lws = baseline.get("extra_last_written") if isinstance(baseline.get("extra_last_written"), dict) else {}
    extra_keys = {f[6:] for f in modified if f.startswith("extra:")}
    if not only_modified:
        extra_keys |= set(extra_origs.keys())
    for eid in sorted(extra_keys):
        f_name = f"extra:{eid}"
        orig_v = extra_origs.get(eid)
        if orig_v is None:
            if clear_resolved and f_name in modified:
                storage.clear_inverter_field(f_name)
                changed = True
            continue
        lw_v = extra_lws.get(eid)
        cur_v = _read_extra_entity_val(hass, eid)
        dom = eid.split(".", 1)[0]
        if dom in ("number", "input_number"):
            st_e = hass.states.get(eid)
            u_e = str((st_e.attributes if st_e else {}).get("unit_of_measurement") or "").strip().lower()
            tol_e = 5.0 if u_e == "w" else (0.5 if u_e == "%" else (1.0 if u_e == "a" else 0.05))
            _handle(f_name, reconcile_baseline_field(cur_v, float(orig_v), lw_v, tol=tol_e))
        elif dom == "time" or _norm_extra_hhmm(orig_v) is not None:
            cur_n = _norm_extra_hhmm(cur_v) if cur_v is not None else None
            orig_n = _norm_extra_hhmm(orig_v) or str(orig_v)
            lw_n = _norm_extra_hhmm(lw_v) if lw_v is not None else lw_v
            _handle(f_name, reconcile_baseline_field(cur_n, orig_n, lw_n, is_str=True))
        else:
            _handle(f_name, reconcile_baseline_field(cur_v, str(orig_v), str(lw_v) if lw_v is not None else None, is_str=True))

    if "fox_charge_period" in modified and adapter.adapter_id == INVERTER_BACKEND_FOXESS and cfg.get(CONF_FOX_CHARGE_PERIOD_INVERTER_ID):
        to_rewrite.add("fox_charge_period")

    return to_rewrite, offline, changed


async def async_restore_inverter_extra_entities(
    coordinator: GridIQCoordinator,
    restore_extras: dict[str, Any],
) -> bool:
    """Restore persisted brand-specific auxiliary entities with availability checks and conflict-monitor sync."""
    if not restore_extras:
        return True
    hass = coordinator.hass
    monitor = getattr(coordinator, "conflict_monitor", None)
    all_ok = True

    for eid, orig_v in restore_extras.items():
        st = hass.states.get(eid)
        if st is None or str(st.state).strip().lower() in ("unknown", "unavailable", ""):
            all_ok = False
            continue
        dom = eid.split(".", 1)[0]
        try:
            if dom in ("number", "input_number"):
                target_f = float(orig_v)
                if monitor is not None:
                    monitor.record_expected_write(entity_id=eid, expected=target_f, adapter="inverter")
                cur_f = read_float(hass, eid)
                u_e = str((st.attributes or {}).get("unit_of_measurement") or "").strip().lower()
                tol_e = 5.0 if u_e == "w" else (0.5 if u_e == "%" else (1.0 if u_e == "a" else 0.05))
                if cur_f is None or abs(cur_f - target_f) > tol_e:
                    await hass.services.async_call(dom, "set_value", {"entity_id": eid, "value": target_f}, blocking=True)
            elif dom in ("switch", "input_boolean"):
                want_on = str(orig_v).strip().lower() in ("on", "true", "1", "enabled", "enable", "yes")
                if monitor is not None:
                    monitor.record_expected_write(entity_id=eid, expected=want_on, adapter="inverter")
                cur_on = str(st.state).strip().lower() == "on"
                if cur_on != want_on:
                    await hass.services.async_call(dom, "turn_on" if want_on else "turn_off", {"entity_id": eid}, blocking=True)
            elif dom == "time":
                hhmm = _norm_extra_hhmm(orig_v)
                t_str = f"{hhmm}:00" if hhmm else str(orig_v)
                cur_hhmm = _norm_extra_hhmm(st.state)
                if not hhmm or cur_hhmm != hhmm:
                    await hass.services.async_call("time", "set_value", {"entity_id": eid, "time": t_str}, blocking=True)
            elif dom == "select":
                opts = [str(o) for o in ((st.attributes or {}).get("options") or [])]
                chosen = str(orig_v)
                orig_hm = _norm_extra_hhmm(orig_v)
                if opts and chosen not in opts:
                    if orig_hm:
                        chosen = next((o for o in opts if _norm_extra_hhmm(o) == orig_hm), chosen)
                    else:
                        chosen = next((o for o in opts if o.strip().lower() == chosen.strip().lower()), chosen)
                if monitor is not None:
                    monitor.record_expected_write(entity_id=eid, expected=chosen, adapter="inverter")
                if str(st.state).strip().lower() != chosen.strip().lower():
                    await hass.services.async_call("select", "select_option", {"entity_id": eid, "option": chosen}, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ failed restoring auxiliary entity %s -> %s: %s", eid, orig_v, err)
            all_ok = False
    return all_ok


async def async_execute_inverter_intent(
    coordinator: GridIQCoordinator, intent: InverterIntent
) -> DispatchOutcome:
    """Execute an abstract InverterIntent via the active inverter adapter and track modified fields."""
    adapter = get_active_inverter_adapter(coordinator)
    _pre_record_inverter_intent(coordinator, adapter, intent)
    can_write = not (
        isinstance(adapter, BaseHAEntityInverterAdapter)
        and not adapter._has_any_control_entity(coordinator.config)
    )
    if can_write and intent.intent != InverterIntentType.SAFE_PARK:
        _record_inverter_intent_writes(coordinator, adapter, intent)
    outcome = await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )
    return outcome


async def async_set_battery_preheat(
    coordinator: GridIQCoordinator,
    enable: bool,
    reason: str = "",
) -> DispatchOutcome:
    """Enable/disable native battery preheating via active inverter adapter with conflict-monitor sync."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.effective_capabilities(coordinator.config).supports_battery_preheat:
        return DispatchOutcome(
            applied=False,
            reason_code="battery_preheat_unsupported",
            decision_summary="Active inverter does not support native battery preheating.",
        )
    if coordinator.config.get(CONF_SOLAX_BATTERY_HEATING_ENTITY):
        _record_expected_write(
            coordinator, CONF_SOLAX_BATTERY_HEATING_ENTITY, bool(enable), adapter="inverter"
        )
    return await adapter.async_set_battery_preheat(
        coordinator.hass, coordinator.config, bool(enable), reason=reason
    )


async def async_restore_battery_preheat(
    coordinator: GridIQCoordinator,
    reason: str = "",
) -> DispatchOutcome:
    """Restore native battery heating baseline if GridIQ previously enabled preheating."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.effective_capabilities(coordinator.config).supports_battery_preheat:
        return DispatchOutcome(applied=False, reason_code="battery_preheat_unsupported", decision_summary="Active inverter does not support native battery preheating.")
    if coordinator.config.get(CONF_SOLAX_BATTERY_HEATING_ENTITY):
        monitor = getattr(coordinator, "conflict_monitor", None)
        if monitor is not None:
            monitor.clear_adapter_expectations("inverter")
    return await adapter.async_restore_battery_preheat(
        coordinator.hass, coordinator.config, reason=reason
    )


async def async_set_pv_curtailment(
    coordinator: GridIQCoordinator,
    enable: bool,
    *,
    reason: str = "",
) -> DispatchOutcome:
    """Enable or disable Zero-Export PV Curtailment via active inverter adapter (transition-only)."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.effective_capabilities(coordinator.config).supports_pv_curtailment:
        return DispatchOutcome(
            applied=False,
            reason_code="pv_curtailment_unsupported",
            decision_summary="Active inverter does not support zero-export PV curtailment.",
        )
    baseline = coordinator.storage.get_inverter_baseline()
    if enable and baseline.get("original_export_limit") is None:
        orig_val = adapter.read_export_limit_baseline(coordinator.hass, coordinator.config)
        if orig_val is not None:
            baseline["original_export_limit"] = orig_val
    restore_val = baseline.get("original_export_limit")
    if coordinator.config.get(CONF_EXPORT_LIMIT_ENTITY):
        monitor = getattr(coordinator, "conflict_monitor", None)
        if monitor is not None:
            monitor.clear_adapter_expectations("inverter")
    if enable:
        coordinator.storage.mark_inverter_field_modified("export_limit")
    outcome = await adapter.async_set_pv_curtailment(
        coordinator.hass,
        coordinator.config,
        bool(enable),
        restore_value=restore_val,
        reason=reason,
    )
    if outcome.applied:
        baseline["pv_curtailment_active"] = bool(enable)
    return outcome


async def async_restore_pv_curtailment(
    coordinator: GridIQCoordinator,
    *,
    reason: str = "",
) -> DispatchOutcome:
    """Restore original export limit if GridIQ previously activated zero-export PV curtailment."""
    baseline = coordinator.storage.get_inverter_baseline()
    if not baseline.get("pv_curtailment_active"):
        return DispatchOutcome(
            applied=False,
            reason_code="pv_curtailment_not_active",
            decision_summary="Zero-export PV curtailment was not active.",
        )
    return await async_set_pv_curtailment(coordinator, False, reason=reason)


async def async_execute_charger_intent(
    coordinator: GridIQCoordinator, intent: ChargerIntent
) -> DispatchOutcome:
    """Execute an abstract ChargerIntent via the active EV charger adapter and pre-record expectation."""
    adapter = get_active_charger_adapter(coordinator)
    _pre_record_charger_intent(coordinator, adapter, intent)

    # Handle standalone SET_CURRENT directly on modulating chargers BEFORE adapter dispatch so
    # adapters whose execute loop treats any non-START intent as STOP never turn off the charger
    # or no-op when updating the amp limit while stopped (e.g. post-handshake restore / EV test).
    if (
        intent.intent == ChargerIntentType.SET_CURRENT
        and intent.target_amps is not None
        and adapter.capabilities.supports_current_modulation
    ):
        cur_eid = str(coordinator.config.get(CONF_EV_CURRENT_LIMIT_ENTITY) or "").strip()
        if cur_eid:
            dom = cur_eid.split(".", 1)[0]
            if dom in ("number", "input_number") and coordinator.hass.services.has_service(
                dom, "set_value"
            ):
                st = coordinator.hass.states.get(cur_eid)
                attrs = st.attributes if (st and st.attributes) else {}
                val = float(intent.target_amps)
                try:
                    if attrs.get("min") is not None:
                        val = max(float(attrs["min"]), val)
                    if attrs.get("max") is not None:
                        val = min(float(attrs["max"]), val)
                except (ValueError, TypeError):
                    pass
                await coordinator.hass.services.async_call(
                    dom,
                    "set_value",
                    {"entity_id": cur_eid, "value": val},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="current_limit_set",
                    decision_summary=intent.reason or f"EV current limit set to {val:.0f}A",
                    details={"entity_id": cur_eid, "value": val},
                )

    return await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )


# ---------------------------------------------------------------------------
# Backwards-Compatible Low-Level Hardware Wrappers
# ---------------------------------------------------------------------------


def read_grid_connection_mode(coordinator: GridIQCoordinator) -> int | None:
    """Read live VE.Bus inverter switch position (1..4) when supported by active adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_mode"):
        return adapter.read_vebus_mode(coordinator.hass, coordinator.config)
    raw_pos = coordinator.get_str(CONF_GRID_SWITCH_POSITION, "")
    try:
        return int(float(raw_pos)) if raw_pos else None
    except ValueError:
        return None


def read_grid_connection_raw_state(coordinator: GridIQCoordinator) -> str:
    """Return raw diagnostic string for the inverter operating / VE.Bus mode."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_raw_state"):
        return str(adapter.read_vebus_raw_state(coordinator.hass, coordinator.config))
    return read_inverter_telemetry(coordinator).raw_mode


def read_evcs_display_control(coordinator: GridIQCoordinator) -> bool | None:
    """Read EV charger Display Lock state when supported by the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return None
    if hasattr(adapter, "read_display_control"):
        return adapter.read_display_control(coordinator.hass, coordinator.config)
    return adapter.read_telemetry(coordinator.hass, coordinator.config).display_lock_enabled


async def write_evcs_display_control(
    coordinator: GridIQCoordinator, enabled: bool
) -> bool:
    """Write EV charger Display Lock state via ChargerIntent."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return False
    outcome = await async_execute_charger_intent(
        coordinator,
        ChargerIntent(
            intent=ChargerIntentType.SET_DISPLAY_LOCK,
            display_enabled=bool(enabled),
        ),
    )
    return outcome.applied


async def write_ess_grid_setpoint(
    coordinator: GridIQCoordinator, target_export_kw: float
) -> bool:
    """Write ESS Grid Setpoint (+export_kw -> negative grid W) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_grid_setpoint"):
        signed_grid_w = float(-int(round(target_export_kw * 1000.0)))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, signed_grid_w, adapter="inverter"
        )
        return await adapter.async_write_grid_setpoint(
            coordinator.hass, coordinator.config, signed_grid_w
        )

    if target_export_kw > 0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=float(target_export_kw),
        )
    elif target_export_kw < -0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=abs(float(target_export_kw)),
        )
    else:
        intent = InverterIntent(intent=InverterIntentType.SELF_USE)

    outcome = await async_execute_inverter_intent(coordinator, intent)
    return True if outcome.reason_code == "advisory_only" else outcome.applied


async def write_ess_min_soc(
    coordinator: GridIQCoordinator,
    snapped_soc_pct: int,
    *,
    record_last_written: bool = True,
) -> bool:
    """Write ESS Minimum SoC (%) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_min_soc"):
        expected_soc = float(snap_victron_min_soc(float(snapped_soc_pct)))
        if record_last_written:
            coordinator.storage.mark_inverter_field_modified("min_soc")
            coordinator.storage.record_inverter_last_written("min_soc", expected_soc)
        _record_expected_write(
            coordinator, CONF_GX_MIN_SOC_ENTITY, expected_soc, adapter="inverter"
        )
        return await adapter.async_write_min_soc(
            coordinator.hass, coordinator.config, expected_soc
        )

    min_soc_eid = coordinator.config.get(CONF_MIN_SOC_ENTITY)
    if not min_soc_eid or not isinstance(adapter, BaseHAEntityInverterAdapter):
        return True
    hw_val = (
        adapter.convert_min_soc_to_hw(coordinator.hass, coordinator.config, float(snapped_soc_pct))
        if hasattr(adapter, "convert_min_soc_to_hw")
        else float(snapped_soc_pct)
    )
    if record_last_written:
        coordinator.storage.mark_inverter_field_modified("min_soc")
        coordinator.storage.record_inverter_last_written("min_soc", float(snapped_soc_pct))
    _record_expected_write(
        coordinator, CONF_MIN_SOC_ENTITY, float(hw_val), adapter="inverter"
    )
    ok, _ = await adapter._async_set_number(
        coordinator.hass,
        str(min_soc_eid),
        float(hw_val),
        tolerance=0.5,
    )
    return ok


async def write_grid_connection_mode(
    coordinator: GridIQCoordinator,
    desired_mode: int,
    *,
    record_last_written: bool = True,
) -> bool:
    """Switch VE.Bus inverter mode (1=Charger, 2=Inverter, 3=On, 4=Off) when supported."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        return True
    if hasattr(adapter, "async_write_vebus_mode"):
        if record_last_written and int(desired_mode) != GRID_MODE_ON_GRID:
            coordinator.storage.mark_inverter_field_modified("grid_mode")
            coordinator.storage.record_inverter_last_written("grid_mode", int(desired_mode))
        _record_grid_mode_expected(coordinator, int(desired_mode))
        return await adapter.async_write_vebus_mode(
            coordinator.hass, coordinator.config, int(desired_mode)
        )
    return True
