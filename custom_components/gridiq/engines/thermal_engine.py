"""Heat pump load prediction, hardware-agnostic MPC control, and thermal calibration."""

from __future__ import annotations

import asyncio
import datetime
import logging
import math
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from ..adapters.base import (
    DispatchOutcome,
    HeatPumpCapabilities,
    HeatPumpIntent,
    HeatPumpIntentType,
    HeatPumpTelemetry,
)
from ..adapters.registry import resolve_heatpump_adapter
from ..const import (
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HEAT_PUMP_POWER,
    CONF_HP_THERMAL_POWER,
    CONF_INDOOR_TEMP,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OUTDOOR_TEMP,
    CONF_WEATHER_ENTITY,
    DEFAULT_DESIGN_HTC,
    DEFAULT_HEATPUMP_MODEL,
)
from .heatpump_profiles import (
    get_heatpump_profile,
    get_profile_cop,
    get_profile_eer,
)
from .thermal_learner import (
    get_thermal_learner_payload,
    get_thermal_learning_state,
    record_manual_calibration_anchor,
    record_thermal_forecast_actual,
    update_passive_thermal_learner,
)
from .helpers import (
    extract_solcast_matrix,
    get_offpeak_windows,
    is_dt_in_offpeak,
    parse_local_naive,
    reconcile_baseline_field,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_DECAY_TEST_MAX_HOURS = 10.0
_DECAY_TEST_DEFAULT_HOURS = 8.0
_STEP_TEST_DURATION_HOURS = 2.0
_EMITTER_TEST_DURATION_HOURS = 2.0
_RESTORE_RETRY_DELAY_SEC = 60.0
_RESTORE_VERIFY_TIMEOUT_SEC = 20.0
_RESTORE_VERIFY_POLL_SEC = 1.0

_HP_FIELD_SPECS: tuple[tuple[str, str, float, bool], ...] = (
    ("flow_setpoint", "original_flow_setpoint", 0.15, False),
    ("target_temp", "original_target_temp", 0.15, False),
    ("hvac_mode", "original_hvac_mode", 0.0, True),
    ("heating_curve", "original_heating_curve", 0.02, False),
)


def _cancel_mpc_handback_retry(coordinator: GridIQCoordinator) -> None:
    """Cancel any scheduled MPC handback retry callback."""
    prev_unsub = getattr(coordinator, "_mpc_handback_retry_unsub", None)
    if callable(prev_unsub):
        prev_unsub()
    coordinator._mpc_handback_retry_unsub = None


def _reconcile_hp_state(
    adapter: Any,
    hass: Any,
    config: dict[str, Any],
    fields: set[str],
    originals: dict[str, Any],
    last_written: dict[str, Any],
) -> tuple[set[str], set[str], set[str]]:
    """Classify heat pump fields as (to_rewrite, offline, resolved_to_clear)."""
    live = adapter.read_baseline(hass, config)
    to_rewrite: set[str] = set()
    offline: set[str] = set()
    resolved: set[str] = set()
    transport_ok = (
        adapter.restore_service_available(hass)
        if hasattr(adapter, "restore_service_available")
        else True
    )
    for f_name, orig_key, tol, is_str in _HP_FIELD_SPECS:
        if f_name not in fields:
            continue
        orig_val = originals.get(orig_key)
        if orig_val is None:
            resolved.add(f_name)
            continue
        if not transport_ok:
            offline.add(f_name)
            continue
        cur_val = live.get(orig_key)
        lw_val = last_written.get(f_name) if isinstance(last_written, dict) else None
        status = reconcile_baseline_field(cur_val, orig_val, lw_val, tol=tol, is_str=is_str)
        if status in ("clear_ok", "clear_user_changed"):
            if status == "clear_user_changed":
                _LOGGER.info(
                    "GridIQ heat pump restore (%s): leaving '%s' untouched because user changed it",
                    getattr(adapter, "adapter_id", "unknown"),
                    f_name,
                )
            resolved.add(f_name)
        elif status == "offline":
            offline.add(f_name)
        else:
            to_rewrite.add(f_name)
    return to_rewrite, offline, resolved


def _fallback_solar_gain(hour: int, condition: str) -> float:
    cond = condition.lower()
    if "sunny" in cond or "clear" in cond:
        peak = 2500.0
    elif "partly" in cond or "scattered" in cond:
        peak = 1200.0
    elif "cloudy" in cond or "overcast" in cond:
        peak = 500.0
    else:
        peak = 200.0
    mult = max(0.0, 1.0 - ((hour - 13.0) / 7.0) ** 2) if 6 <= hour <= 20 else 0.0
    return peak * mult


def _is_slot_offpeak(
    dt_naive: datetime.datetime,
    offpeak_windows: list[dict[str, Any]],
    external_offpeak_now: bool = False,
) -> bool:
    """Return True if dt_naive falls inside configured off-peak windows."""
    if is_dt_in_offpeak(dt_naive, offpeak_windows):
        return True
    return external_offpeak_now


def _resolve_effective_htc(
    coordinator: GridIQCoordinator, caps: HeatPumpCapabilities
) -> float:
    """Use Design HTC immediately in Monitor-Only / uncalibrated mode; preserve calibrated HTC."""
    raw_design = coordinator.controls.get("design_htc")
    stored_htc = coordinator.storage.data.get("home_htc")
    has_measured = bool(
        coordinator.storage.data.get("htc_calibrated")
        or coordinator.storage.data.get("htc_runs")
    )
    if caps.is_advisory_only:
        htc = float(
            raw_design if raw_design is not None else (stored_htc or DEFAULT_DESIGN_HTC)
        )
    elif has_measured and stored_htc is not None:
        htc = float(stored_htc)
    elif raw_design is not None and (
        stored_htc is None or abs(float(raw_design) - DEFAULT_DESIGN_HTC) > 0.1
    ):
        htc = float(raw_design)
    else:
        htc = float(
            stored_htc if stored_htc is not None else (raw_design or DEFAULT_DESIGN_HTC)
        )
    return max(20.0, htc)


def _read_weather_temp(
    coordinator: GridIQCoordinator, weather_eid: str | None
) -> float | None:
    """Read live outdoor temperature attribute from the configured weather entity."""
    if not weather_eid:
        return None
    st = coordinator.hass.states.get(weather_eid)
    if st is None:
        return None
    raw = st.attributes.get("temperature")
    if raw is None:
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


def _read_float_state(coordinator: GridIQCoordinator, entity_id: str | None) -> float | None:
    """Safely read a numeric entity state or return None."""
    if not entity_id:
        return None
    st = coordinator.hass.states.get(entity_id)
    if st is None or st.state in ("unknown", "unavailable", "", None):
        return None
    try:
        return float(str(st.state).strip())
    except (ValueError, TypeError):
        return None


def _snapshot_live_heatpump_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Capture the heat pump's current mode, setpoint, flow target, and curve via active adapter."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    return adapter.read_baseline(coordinator.hass, coordinator.config)


def _build_sensor_fidelity(
    coordinator: GridIQCoordinator, telemetry: HeatPumpTelemetry
) -> dict[str, Any]:
    """Summarize which live telemetry sensors are actively enhancing prediction fidelity."""
    has_outdoor = telemetry.outdoor_temp_c is not None
    has_indoor = telemetry.indoor_temp_c is not None
    has_power = bool(coordinator.get_entity_id(CONF_HEAT_PUMP_POWER))
    has_flow = telemetry.flow_temp_c is not None
    has_dhw = telemetry.dhw_temp_c is not None
    has_thermal = bool(
        (
            coordinator.get_entity_id(CONF_HP_THERMAL_POWER)
            and telemetry.thermal_output_kw is not None
        )
        or (
            telemetry.thermal_output_source == "physics_flow_dt"
            and telemetry.thermal_output_kw is not None
        )
    )
    extended_flags = {
        "return_temp": telemetry.return_temp_c is not None,
        "flow_rate": telemetry.flow_rate_l_h is not None,
        "compressor": (
            telemetry.compressor_util_pct is not None
            or telemetry.compressor_speed_rps is not None
        ),
        "flow_target": telemetry.controller_flow_target_c is not None,
        "unit_cop": (
            telemetry.seasonal_cop_hc is not None
            or telemetry.seasonal_cop_hwc is not None
        ),
        "diagnostics": bool(telemetry.diagnostics),
    }

    flags = {
        "outdoor_temp": has_outdoor,
        "indoor_temp": has_indoor,
        "hp_power": has_power,
        "flow_temp": has_flow,
        "dhw_temp": has_dhw,
        "thermal_power": has_thermal,
    }
    active_count = sum(1 for v in flags.values() if v)
    if active_count >= 6:
        level = "Full"
    elif active_count >= 4:
        level = "High"
    elif active_count >= 2:
        level = "Standard"
    else:
        level = "Basic"

    return {
        **flags,
        "active_count": active_count,
        "total_count": len(flags),
        "level": level,
        "extended": extended_flags,
        "extended_count": sum(1 for v in extended_flags.values() if v),
        "extended_total": len(extended_flags),
    }


def read_ebus_controller_settings(hass: Any) -> dict[str, float]:
    """Passively read live Vaillant eBUSd controller settings from existing HA states (strictly read-only)."""
    out: dict[str, float] = {}
    day_fallback: float | None = None
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith(("sensor.", "number.")) or "ebusd" not in eid:
            continue
        raw = str(getattr(st, "state", "") or "").strip()
        if not raw or raw.lower() in ("unknown", "unavailable", "none"):
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if "hc1heatcurve" in compact and "adaption" not in compact and 0.10 <= val <= 1.20:
            out["heating_curve"] = round(val, 2)
        elif "hc1summertemplimit" in compact and 10.0 <= val <= 25.0:
            out["summer_cutoff_c"] = round(val, 1)
        elif "z1actualroomtempdesired" in compact and 12.0 <= val <= 28.0:
            out["room_target_c"] = round(val, 1)
        elif "z1daytemp" in compact and 12.0 <= val <= 28.0:
            day_fallback = round(val, 1)
        elif ("z1nighttemp" in compact or "hc1nighttemp" in compact) and 12.0 <= val <= 28.0:
            out["offpeak_target_c"] = round(val, 1)
        elif "hwctempdesired" in compact and 35.0 <= val <= 70.0:
            out["dhw_setpoint_c"] = round(val, 1)
        elif (
            ("z1coolingtemp" in compact or "z1cooltempdesired" in compact or "hc1coolingtemp" in compact)
            and "timer" not in compact
            and "opmode" not in compact
            and "manual" not in compact
            and 15.0 <= val <= 30.0
        ):
            out["cooling_target_c"] = round(val, 1)
        elif "hc1minflowtempdesired" in compact and 7.0 <= val <= 25.0:
            out["min_flow_temp_c"] = round(val, 1)
        elif "yieldcoolday" in compact and 0.0 <= val <= 200.0:
            out["yield_cool_day_kwh"] = round(val, 2)
    if "room_target_c" not in out and day_fallback is not None:
        out["room_target_c"] = day_fallback
    return out


async def _async_maybe_poll_ebusd_night_temp(
    coordinator: GridIQCoordinator, ebus_settings: dict[str, float], now: datetime.datetime
) -> None:
    """If an eBUSd Z1NightTemp sensor exists in HA with state unknown, issue one read-only /get per 12h (never /set)."""
    if "offpeak_target_c" in ebus_settings:
        return
    hass = coordinator.hass
    if not hass.services.has_service("mqtt", "publish"):
        return
    has_unknown_night = False
    circuit: str | None = None
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith(("sensor.", "number.")) or "ebusd" not in eid:
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if "z1nighttemp" in compact or "hc1nighttemp" in compact:
            raw = str(getattr(st, "state", "") or "").strip().lower()
            if raw in ("", "unknown", "unavailable", "none"):
                has_unknown_night = True
                m = re.search(r"ebusd_([a-z0-9]+)_", eid)
                if m:
                    c = m.group(1)
                    circuit = "basv" if c.startswith("basv") else c
                break
    if not has_unknown_night or not circuit:
        return

    rt_key = "_ebusd_night_temp_poll_meta"
    meta = getattr(coordinator, rt_key, None)
    now_ts = now.timestamp()
    if isinstance(meta, dict) and (now_ts - float(meta.get("ts", 0))) < 43200.0:
        return
    setattr(coordinator, rt_key, {"ts": now_ts})

    prefix = str(coordinator.config.get("ebusd_prefix") or "ebusd").strip().strip("/") or "ebusd"
    try:
        await hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/{circuit}/Z1NightTemp/get", "payload": ""},
            blocking=False,
        )
    except Exception:  # noqa: BLE001
        pass


async def _async_maybe_poll_ebusd_cooling_temp(
    coordinator: GridIQCoordinator, ebus_settings: dict[str, float], now: datetime.datetime
) -> None:
    """If an eBUSd Z1CoolingTemp sensor exists in HA with state unknown, issue one read-only /get per 12h (never /set)."""
    if "cooling_target_c" in ebus_settings:
        return
    hass = coordinator.hass
    if not hass.services.has_service("mqtt", "publish"):
        return
    has_unknown_cool = False
    circuit: str | None = None
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith(("sensor.", "number.")) or "ebusd" not in eid:
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if "z1coolingtemp" in compact and "timer" not in compact and "opmode" not in compact:
            raw = str(getattr(st, "state", "") or "").strip().lower()
            if raw in ("", "unknown", "unavailable", "none"):
                has_unknown_cool = True
                m = re.search(r"ebusd_([a-z0-9]+)_", eid)
                if m:
                    c = m.group(1)
                    circuit = "basv" if c.startswith("basv") else c
                break
    if not has_unknown_cool or not circuit:
        return

    rt_key = "_ebusd_cool_temp_poll_meta"
    meta = getattr(coordinator, rt_key, None)
    now_ts = now.timestamp()
    if isinstance(meta, dict) and (now_ts - float(meta.get("ts", 0))) < 43200.0:
        return
    setattr(coordinator, rt_key, {"ts": now_ts})

    prefix = str(coordinator.config.get("ebusd_prefix") or "ebusd").strip().strip("/") or "ebusd"
    try:
        await hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/{circuit}/Z1CoolingTemp/get", "payload": ""},
            blocking=False,
        )
    except Exception:  # noqa: BLE001
        pass


async def async_predict_hp(coordinator: GridIQCoordinator) -> None:
    """Predict 24-hour heat pump electrical demand from weather, sensors & thermal envelope."""
    weather_eid = coordinator.get_entity_id(CONF_WEATHER_ENTITY)
    if not weather_eid:
        return

    try:
        resp = await coordinator.hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": weather_eid, "type": "hourly"},
            blocking=True,
            return_response=True,
        )
        hourly_forecasts = (resp or {}).get(weather_eid, {}).get("forecast", [])
    except Exception as err:
        _LOGGER.warning("GridIQ failed to fetch weather forecast from %s: %s", weather_eid, err)
        return

    controls = coordinator.controls
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    fidelity = _build_sensor_fidelity(coordinator, telemetry)

    offpeak_windows = get_offpeak_windows(coordinator)
    profile = get_heatpump_profile(str(controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL)))

    htc = _resolve_effective_htc(coordinator, caps)
    tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
    gamma = float(coordinator.storage.data.get("solar_gain_gamma", 330.0))

    if caps.is_advisory_only:
        coordinator.data["home_htc"] = round(htc, 1)
        coordinator.data["home_thermal_mass"] = round((tau * htc) / 1000.0, 2)

    if profile.is_custom:
        hp_max_kw = float(controls.get("hp_max_output", profile.max_output_kw))
        min_comp_kw = float(controls.get("hp_min_elec", profile.min_elec_w)) / 1000.0
        standby_kw = float(controls.get("hp_standby_power", profile.standby_w)) / 1000.0
    else:
        hp_max_kw = float(profile.max_output_kw)
        min_comp_kw = profile.min_elec_w / 1000.0
        standby_kw = profile.standby_w / 1000.0

    c_wh = tau * htc

    from .plan_overrides import get_active_plan_override

    _ov_hp = get_active_plan_override(coordinator)
    _hp_off_c = float(_ov_hp.get("hp_temp_offset_c", 0.0)) if _ov_hp else 0.0
    t_offpeak = max(14.0, float(controls.get("target_temp_offpeak", 21.5)) + _hp_off_c)
    t_standard = max(14.0, float(controls.get("target_temp_day", 21.0)) + _hp_off_c)
    t_cooling = float(controls.get("target_temp_cooling", 23.0))
    flow_cooling = float(controls.get("target_flow_cooling", 15.0))
    room_mod = (
        str(controls.get("hp_room_mod", "Active")).strip().title()
        if caps.supports_room_modulation_select
        else "Active"
    )
    manual_curve = float(controls.get("hp_heating_curve", 0.40))
    manual_summer_cutoff = float(controls.get("hp_summer_cutoff", 17.0))
    tl_state_pre = coordinator.storage.data.get("thermal_learning") or {}
    ebus_settings = read_ebus_controller_settings(coordinator.hass)
    has_auto_sync_src = bool(
        ebus_settings or coordinator.config.get(CONF_HP_FLOW_TARGET_BASELINE)
    )
    curve_auto_sync_on = bool(
        has_auto_sync_src and controls.get("hp_curve_auto_sync", True)
    )
    curve_source = "manual"
    curve = manual_curve
    summer_cutoff = manual_summer_cutoff
    if curve_auto_sync_on:
        if "heating_curve" in ebus_settings:
            curve = float(ebus_settings["heating_curve"])
            curve_source = "ebus_direct"
        else:
            learned_c = tl_state_pre.get("learned_curve")
            if learned_c is not None and int(tl_state_pre.get("curve_samples", 0)) >= 1:
                curve = max(0.10, min(1.20, float(learned_c)))
                curve_source = "auto_sync"
            elif (
                telemetry.controller_flow_target_c is not None
                and float(telemetry.controller_flow_target_c) > 18.0
                and telemetry.outdoor_temp_c is not None
                and (t_standard - float(telemetry.outdoor_temp_c)) >= 4.0
            ):
                inst_c = (float(telemetry.controller_flow_target_c) - t_standard) / ((t_standard - float(telemetry.outdoor_temp_c)) * 1.15)
                curve = round(max(0.10, min(1.20, inst_c)), 2)
                curve_source = "auto_sync"
        now_poll_dt = dt_util.now().replace(tzinfo=None)
        await _async_maybe_poll_ebusd_night_temp(coordinator, ebus_settings, now_poll_dt)
        await _async_maybe_poll_ebusd_cooling_temp(coordinator, ebus_settings, now_poll_dt)
        is_shadow_now = caps.is_advisory_only or not bool(controls.get("mpc_master_switch", False))
        if "summer_cutoff_c" in ebus_settings:
            summer_cutoff = float(ebus_settings["summer_cutoff_c"])
        if "room_target_c" in ebus_settings and is_shadow_now:
            t_standard = max(14.0, float(ebus_settings["room_target_c"]) + _hp_off_c)
        if "offpeak_target_c" in ebus_settings and is_shadow_now:
            t_offpeak = max(14.0, float(ebus_settings["offpeak_target_c"]) + _hp_off_c)
        if "cooling_target_c" in ebus_settings and is_shadow_now:
            t_cooling = float(ebus_settings["cooling_target_c"])

    cop_trim_samples = int(tl_state_pre.get("cop_trim_samples", 0))
    space_cop_trim = (
        max(0.75, min(1.20, float(tl_state_pre.get("space_cop_trim", 1.0))))
        if cop_trim_samples >= 3
        else 1.0
    )

    now = dt_util.now().replace(tzinfo=None)
    today_str = now.strftime("%Y-%m-%d")
    midnight_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_hour_dt = now.replace(minute=0, second=0, microsecond=0)

    is_now_offpeak = _is_slot_offpeak(
        now,
        offpeak_windows,
        external_offpeak_now=(
            coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
            if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE)
            else False
        ),
    )
    current_target_temp = t_offpeak if is_now_offpeak else t_standard

    # Progressive Outdoor Temp fallback: live sensor -> weather live temp -> 1st forecast -> 12°C
    weather_live_oat = _read_weather_temp(coordinator, weather_eid)
    first_fc_oat: float | None = None
    if hourly_forecasts and isinstance(hourly_forecasts[0], dict):
        raw_fc = hourly_forecasts[0].get("temperature")
        if raw_fc is not None:
            try:
                first_fc_oat = float(raw_fc)
            except (ValueError, TypeError):
                pass

    if telemetry.outdoor_temp_c is not None:
        live_oat = telemetry.outdoor_temp_c
    elif weather_live_oat is not None:
        live_oat = weather_live_oat
    elif first_fc_oat is not None:
        live_oat = first_fc_oat
    else:
        live_oat = 12.0

    # Progressive Indoor Temp fallback: live sensor -> active target setpoint
    if telemetry.indoor_temp_c is not None:
        live_t_in = telemetry.indoor_temp_c
    else:
        live_t_in = current_target_temp

    solcast_matrix = extract_solcast_matrix(coordinator)

    # Restore today's earlier hours from persistent storage first (survives HA restarts),
    # then merge any live in-memory rows before recomputing now.hour onward.
    master_cache: dict[str, dict[str, Any]] = {}
    for row in coordinator.storage.get_today_thermal_rows(today_str):
        dt_obj = parse_local_naive(row.get("datetime"))
        if dt_obj and dt_obj >= midnight_today:
            master_cache[str(row["datetime"])] = dict(row)

    for row in coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", []):
        dt_obj = parse_local_naive(row.get("datetime"))
        if dt_obj and dt_obj >= midnight_today:
            master_cache[str(row["datetime"])] = dict(row)

    rolling: list[dict[str, Any]] = [
        {
            "datetime": (start_hour_dt + datetime.timedelta(hours=i)).isoformat(),
            "temp_out": None,
            "condition": "cloudy",
        }
        for i in range(48)
    ]

    for fc in hourly_forecasts:
        dt_obj = parse_local_naive(fc.get("datetime"))
        if dt_obj is None:
            continue
        iso_key = dt_obj.replace(minute=0, second=0, microsecond=0).isoformat()
        for slot in rolling:
            if slot["datetime"] == iso_key:
                slot["temp_out"] = float(fc.get("temperature", live_oat))
                slot["condition"] = str(fc.get("condition", "cloudy"))

    # Anchor current hour to measured outdoor temp sensor when available
    if telemetry.outdoor_temp_c is not None and rolling:
        rolling[0]["temp_out"] = telemetry.outdoor_temp_c

    last_temp = live_oat
    for idx_r, slot in enumerate(rolling):
        if slot["temp_out"] is None:
            if idx_r >= 24 and rolling[idx_r - 24]["temp_out"] is not None:
                slot["temp_out"] = float(rolling[idx_r - 24]["temp_out"])
                slot["condition"] = str(rolling[idx_r - 24]["condition"])
            else:
                slot["temp_out"] = last_temp
        else:
            last_temp = float(slot["temp_out"])

    # Check if DHW optimizer scheduled the Heat Pump today
    dhw_attrs = coordinator.data.get("dhw_result_attrs", {})
    dhw_hour = -1
    dhw_elec_kwh = 0.0
    dhw_day2_elec_kwh = 0.0
    dhw_dur_mins = 45.0
    if "Heat Pump" in str(dhw_attrs.get("winning_strategy", "")):
        t_str = str(dhw_attrs.get("target_start_time", ""))
        if ":" in t_str:
            dhw_hour = int(t_str.split(":")[0])
            dhw_elec_kwh = float(dhw_attrs.get("expected_elec_kwh", 0.0))
            dhw_day2_elec_kwh = float(dhw_attrs.get("day2_expected_elec_kwh", dhw_elec_kwh))
            dhw_dur_mins = float(dhw_attrs.get("expected_duration_mins", 45.0))

    sim_t_in = live_t_in
    cooling_active = profile.supports_cooling and caps.supports_cooling
    current_hour_iso = start_hour_dt.isoformat()
    current_hour_pred_kw = standby_kw

    for slot in rolling:
        temp_out = float(slot["temp_out"])
        cond = str(slot["condition"])
        dt_str = str(slot["datetime"])
        slot_dt = datetime.datetime.fromisoformat(dt_str)
        hr = slot_dt.hour
        is_current_hour = dt_str == current_hour_iso

        op_first = _is_slot_offpeak(slot_dt, offpeak_windows)
        op_second = _is_slot_offpeak(slot_dt + datetime.timedelta(minutes=30), offpeak_windows)
        if op_first and op_second:
            h_target = t_offpeak
        elif op_first or op_second:
            h_target = (t_standard + t_offpeak) / 2.0
        else:
            h_target = t_standard

        if dt_str in solcast_matrix:
            solar_gain_w = min(4500.0, solcast_matrix[dt_str] * gamma)
        else:
            solar_gain_w = _fallback_solar_gain(hr, cond)

        free_heat_w = 400.0 + solar_gain_w
        t_asymp = temp_out + (free_heat_w / max(10.0, htc))
        decay = math.exp(-1.0 / tau)
        gain_per_wh = max(1e-9, (1.0 - decay) / max(10.0, htc))
        coasting_t_in = t_asymp + (sim_t_in - t_asymp) * decay

        avail_frac = max(0.0, 1.0 - (dhw_dur_mins / 60.0)) if hr == dhw_hour else 1.0
        cap_wh = hp_max_kw * 1000.0 * avail_frac

        base_flow = h_target + (curve * max(0.0, h_target - temp_out) * 1.15)
        overshoot = max(-2.0, min(3.0, coasting_t_in - h_target))
        flow_req = base_flow - (2.8 * overshoot) if room_mod == "Active" else base_flow
        flow_req = max(15.0, min(round(flow_req, 1), 55.0))

        heating_allowed = temp_out < summer_cutoff
        is_heating = heating_allowed and (
            coasting_t_in < (h_target + 0.125) if room_mod == "Expanded" else True
        )

        if is_heating:
            mode = "heating"
            hourly_flow = max(20.0, flow_req)
            # Anchor current hour COP lookup to measured flow temp when available & active
            if (
                is_current_hour
                and telemetry.flow_temp_c is not None
                and (telemetry.elec_power_kw >= 0.12 or telemetry.flow_temp_c > live_t_in + 2.0)
            ):
                hourly_flow = max(20.0, min(60.0, round(telemetry.flow_temp_c, 1)))

            eff = max(1.2, get_profile_cop(profile, temp_out, hourly_flow) * space_cop_trim)
            min_therm_kw = min_comp_kw * eff
            if coasting_t_in < h_target:
                # Exact 1-hour thermal input to climb from coasting_t_in to h_target (passive loss already included in coasting_t_in)
                raw_wh = (h_target - coasting_t_in) / gain_per_wh
            else:
                q_loss_w = htc * (coasting_t_in - temp_out)
                q_net_w = max(0.0, q_loss_w - free_heat_w)
                dt_nom = max(1.0, base_flow - h_target)
                dt_act = max(0.0, flow_req - coasting_t_in)
                raw_wh = q_net_w * min(1.0, dt_act / dt_nom)

            delivered_wh = min(raw_wh, cap_wh)
            heat_kw = delivered_wh / 1000.0

            if heat_kw >= min_therm_kw:
                space_kwh = heat_kw / eff
            elif heat_kw <= 0.01:
                space_kwh = standby_kw
                delivered_wh = 0.0
                heat_kw = 0.0
            else:
                run_frac = min(1.0, max(0.35, heat_kw / max(0.1, min_therm_kw)))
                space_kwh = (run_frac * min_comp_kw) + ((1.0 - run_frac) * standby_kw)
                delivered_wh = run_frac * min_therm_kw * 1000.0
                heat_kw = delivered_wh / 1000.0

            sim_t_in = coasting_t_in + (delivered_wh * gain_per_wh)
        elif cooling_active and coasting_t_in > t_cooling:
            mode = "cooling"
            hourly_flow = flow_cooling
            removed_wh = min((coasting_t_in - t_cooling) / gain_per_wh, cap_wh)
            heat_kw = removed_wh / 1000.0
            sim_t_in = coasting_t_in - (removed_wh * gain_per_wh)
            eff = get_profile_eer(profile, temp_out, hourly_flow) if heat_kw > 0 else 0.0
            min_cool_kw = min_comp_kw * max(1.0, eff)
            if heat_kw >= min_cool_kw:
                space_kwh = heat_kw / eff
            else:
                run_frac = min(1.0, heat_kw / min_cool_kw)
                space_kwh = (run_frac * min_comp_kw) + ((1.0 - run_frac) * standby_kw)
        else:
            mode = "standby"
            sim_t_in = coasting_t_in
            heat_kw = 0.0
            hourly_flow = 20.0
            eff = 0.0
            space_kwh = standby_kw

        slot_dhw_kwh = (dhw_elec_kwh if dt_obj.date() == now.date() else dhw_day2_elec_kwh) if hr == dhw_hour else 0.0
        elec_kwh = space_kwh + slot_dhw_kwh
        if is_current_hour:
            current_hour_pred_kw = round(elec_kwh, 2)

        master_cache[dt_str] = {
            "datetime": dt_str,
            "temp_out": round(temp_out, 1),
            "condition": cond,
            "operating_mode": mode,
            "target_flow": round(hourly_flow, 1),
            "energy_demand_kw": round(heat_kw, 2),
            "efficiency": round(eff, 2),
            "elec_demand_kwh": round(elec_kwh, 3),
            "simulated_t_in": round(sim_t_in, 2),
        }

    timeline = [master_cache[k] for k in sorted(master_cache.keys())]
    today_rows = [
        row for row in timeline if str(row.get("datetime", "")).startswith(today_str)
    ]
    coordinator.storage.save_today_thermal_rows(today_str, today_rows)
    await coordinator.storage.async_save()

    tot_kwh = 0.0
    offpeak_kwh = 0.0
    peak_kwh = 0.0

    for row in today_rows:
        dt_obj = datetime.datetime.fromisoformat(row["datetime"])
        kwh = float(row["elec_demand_kwh"])
        tot_kwh += kwh
        op_first = _is_slot_offpeak(dt_obj, offpeak_windows)
        op_second = _is_slot_offpeak(
            dt_obj + datetime.timedelta(minutes=30), offpeak_windows
        )
        if op_first and op_second:
            offpeak_kwh += kwh
        elif op_first or op_second:
            offpeak_kwh += kwh / 2.0
            peak_kwh += kwh / 2.0
        else:
            peak_kwh += kwh

    coordinator.data["predicted_hp_kwh"] = round(tot_kwh, 1)
    coordinator.data["predicted_hp_offpeak_kwh"] = round(offpeak_kwh, 1)
    coordinator.data["predicted_hp_peak_kwh"] = round(peak_kwh, 1)
    record_thermal_forecast_actual(
        coordinator,
        now=now,
        pred_t_in=float(master_cache.get(current_hour_iso, {}).get("simulated_t_in", live_t_in)),
        actual_t_in=telemetry.indoor_temp_c,
        pred_kwh=current_hour_pred_kw,
        actual_kwh=telemetry.elec_power_kw if telemetry.elec_power_kw is not None else None,
        oat=live_oat,
    )
    tl_payload = get_thermal_learner_payload(coordinator, now=now)
    coordinator.data["thermal_learner"] = tl_payload
    cal_advisor = compute_calibration_advisor(
        coordinator,
        now=now,
        rolling=rolling,
        master_cache=master_cache,
        solcast_matrix=solcast_matrix,
        tl_payload=tl_payload,
        caps=caps,
        profile=profile,
        live_t_in=live_t_in,
        t_standard=t_standard,
        htc=htc,
        tau=tau,
        gamma=gamma,
        curve=curve,
        summer_cutoff=summer_cutoff,
        hp_max_kw=hp_max_kw,
        space_cop_trim=space_cop_trim,
    )
    coordinator.data["predicted_hp_attrs"] = {
        "last_recalculated": now.isoformat(),
        "horizon_hours": 48,
        "thermal_learner": tl_payload,
        "calibration_advisor": cal_advisor,
        "heatpump_backend": adapter.adapter_id,
        "heatpump_adapter_name": adapter.display_name,
        "heatpump_capabilities": caps.to_dict(),
        "heatpump_model": profile.name,
        "profile_is_custom": profile.is_custom,
        "rated_output_kw": round(hp_max_kw, 1),
        "min_elec_w": round(min_comp_kw * 1000.0),
        "model_code": profile.model_code,
        "refrigerant": profile.refrigerant,
        "cop_a7_w35": round(get_profile_cop(profile, 7.0, 35.0), 2),
        "cop_data_source": profile.data_source,
        "cop_en14511_anchors": profile.en14511_anchors,
        "effective_htc_w_k": round(htc, 1),
        "effective_indoor_temp_c": round(live_t_in, 1),
        "effective_outdoor_temp_c": round(live_oat, 1),
        "indoor_temp_modelled": telemetry.indoor_temp_c is None,
        "outdoor_temp_modelled": telemetry.outdoor_temp_c is None,
        "current_hour_pred_kw": current_hour_pred_kw,
        "live_elec_kw": telemetry.elec_power_kw,
        "live_thermal_kw": telemetry.thermal_output_kw,
        "live_cop": telemetry.live_cop,
        "live_flow_temp_c": telemetry.flow_temp_c,
        "live_return_temp_c": telemetry.return_temp_c,
        "live_flow_rate_l_h": telemetry.flow_rate_l_h,
        "live_compressor_util_pct": telemetry.compressor_util_pct,
        "live_compressor_speed_rps": telemetry.compressor_speed_rps,
        "live_compressor_speed_unit": telemetry.compressor_speed_unit,
        "controller_flow_target_c": telemetry.controller_flow_target_c,
        "thermal_output_source": telemetry.thermal_output_source,
        "seasonal_cop_hc": telemetry.seasonal_cop_hc,
        "seasonal_cop_hwc": telemetry.seasonal_cop_hwc,
        "vaillant_diagnostics": dict(telemetry.diagnostics or {}),
        "live_dhw_temp_c": telemetry.dhw_temp_c,
        "operating_mode": telemetry.operating_mode.value,
        "effective_heating_curve": round(curve, 2),
        "curve_source": curve_source,
        "effective_summer_cutoff_c": round(summer_cutoff, 1),
        "effective_day_target_c": round(t_standard, 1),
        "effective_offpeak_target_c": round(t_offpeak, 1),
        "effective_cooling_target_c": round(t_cooling, 1),
        "effective_cooling_flow_c": round(flow_cooling, 1),
        "ebus_controller_settings": ebus_settings,
        "space_cop_trim": round(space_cop_trim, 3),
        "sensor_fidelity": fidelity,
        "today_peak_kwh": round(peak_kwh, 1),
        "today_offpeak_kwh": round(offpeak_kwh, 1),
        "hourly_data": timeline,
    }
    try:
        from .thermal_coopt import async_evaluate_coupled_thermal

        coupled = await async_evaluate_coupled_thermal(
            coordinator,
            now=now,
            start_hour_dt=start_hour_dt,
            rolling=rolling,
            master_cache=master_cache,
            live_t_in=live_t_in,
            t_standard=t_standard,
            t_offpeak=t_offpeak,
            htc=htc,
            tau=tau,
            gamma=gamma,
            curve=curve,
            summer_cutoff=summer_cutoff,
            room_mod=room_mod,
            hp_max_kw=hp_max_kw,
            min_comp_kw=min_comp_kw,
            standby_kw=standby_kw,
            space_cop_trim=space_cop_trim,
            profile=profile,
            solcast_matrix=solcast_matrix,
            fallback_solar_fn=_fallback_solar_gain,
            offpeak_windows=offpeak_windows,
            dhw_hour=dhw_hour,
            dhw_elec_kwh=dhw_elec_kwh,
            dhw_day2_elec_kwh=dhw_day2_elec_kwh,
            dhw_dur_mins=dhw_dur_mins,
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ coupled thermal strategy evaluation skipped: %s", err)
        coupled = {
            "available": False,
            "tariff_configured": bool(getattr(coordinator, "tariff_configured", False)),
            "reason": "evaluation_error",
            "execute_enabled": bool(controls.get("coupled_thermal_execute", False)),
            "active_execute_eligible": False,
            "strategies": [],
        }
    coordinator.data["coupled_thermal"] = coupled
    coordinator.data["tariff_configured"] = bool(coupled.get("tariff_configured", False))
    coordinator.data["predicted_hp_attrs"]["coupled_thermal"] = coupled
    coordinator.data["predicted_hp_attrs"]["tariff_configured"] = bool(
        coupled.get("tariff_configured", False)
    )


async def async_handback_mpc(
    coordinator: GridIQCoordinator, *, schedule_retry: bool = True
) -> None:
    """Restore saved heat pump settings with 3-way user-change check, settle polling, and safe retry."""
    storage = coordinator.storage
    baseline = storage.get_heatpump_baseline()
    if not baseline.get("mpc_has_written") and not baseline.get("handback_pending"):
        _cancel_mpc_handback_retry(coordinator)
        return

    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    target_attrs = dict(coordinator.data.get("active_target_attrs", {}))

    if not caps.is_advisory_only:
        hp_modified = storage.get_modified_heatpump_fields()
        if not hp_modified:
            if caps.supports_flow_temp_control:
                hp_modified = {"flow_setpoint"}
            elif caps.supports_room_temp_control:
                hp_modified = {"target_temp", "hvac_mode"}

        lw_map = baseline.get("last_written") if isinstance(baseline.get("last_written"), dict) else {}
        to_rewrite, offline, resolved = _reconcile_hp_state(
            adapter, coordinator.hass, coordinator.config, hp_modified, baseline, lw_map
        )
        for f_name in resolved:
            storage.clear_heatpump_field(f_name)
        if resolved:
            await storage.async_save()

        if to_rewrite or offline:
            restore_target = baseline.get("original_target_temp") if "target_temp" in to_rewrite else None
            restore_mode = baseline.get("original_hvac_mode") if "hvac_mode" in to_rewrite else None
            restore_flow = baseline.get("original_flow_setpoint") if "flow_setpoint" in to_rewrite else None
            restore_curve = baseline.get("original_heating_curve") if "heating_curve" in to_rewrite else None

            if to_rewrite:
                outcome = await adapter.async_execute_intent(
                    coordinator.hass,
                    coordinator.config,
                    HeatPumpIntent(
                        intent=HeatPumpIntentType.RESUME_AUTO,
                        target_temp_c=restore_target,
                        restore_hvac_mode=restore_mode,
                        restore_flow_temp_c=restore_flow,
                        restore_heating_curve=restore_curve,
                        reason="MPC switched off — restored saved heat pump settings.",
                        verify_after_write=False,
                    ),
                )
            else:
                outcome = DispatchOutcome(
                    applied=False,
                    reason_code="restore_target_unavailable",
                    decision_summary="Heat pump restore target unavailable; retaining baseline for retry.",
                )

            rem_fields = set(to_rewrite) | set(offline)
            if outcome.applied:
                lw_map = baseline.get("last_written") if isinstance(baseline.get("last_written"), dict) else {}
                rem_rw, rem_off, step_res = _reconcile_hp_state(
                    adapter, coordinator.hass, coordinator.config, rem_fields, baseline, lw_map
                )
                for f_name in step_res:
                    storage.clear_heatpump_field(f_name)
                if rem_rw and not rem_off and _RESTORE_VERIFY_TIMEOUT_SEC > 0:
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + _RESTORE_VERIFY_TIMEOUT_SEC
                    while rem_rw and not rem_off:
                        remaining_s = deadline - loop.time()
                        if remaining_s <= 0:
                            break
                        await asyncio.sleep(min(_RESTORE_VERIFY_POLL_SEC, remaining_s))
                        lw_map = baseline.get("last_written") if isinstance(baseline.get("last_written"), dict) else {}
                        rem_rw, rem_off, step_res = _reconcile_hp_state(
                            adapter, coordinator.hass, coordinator.config, rem_rw | rem_off, baseline, lw_map
                        )
                        for f_name in step_res:
                            storage.clear_heatpump_field(f_name)
                rem_fields = rem_rw | rem_off

            if not outcome.applied or rem_fields:
                baseline["handback_pending"] = True
                await storage.async_save()
                _LOGGER.warning(
                    "GridIQ MPC handback deferred (%s): %s (pending=%s)",
                    adapter.adapter_id,
                    outcome.decision_summary,
                    sorted(rem_fields),
                )
                if schedule_retry:
                    _cancel_mpc_handback_retry(coordinator)

                    @callback
                    def _retry_mpc_handback(_now: Any) -> None:
                        coordinator._mpc_handback_retry_unsub = None
                        if (
                            not coordinator.controls.get("mpc_master_switch", False)
                            and storage.get_heatpump_baseline().get("handback_pending")
                        ):
                            coordinator.hass.async_create_task(coordinator.async_handback_mpc())

                    coordinator._mpc_handback_retry_unsub = async_call_later(
                        coordinator.hass, _RESTORE_RETRY_DELAY_SEC, _retry_mpc_handback
                    )
                target_attrs["hardware_applied"] = False
                target_attrs["decision_reason_code"] = (
                    outcome.reason_code if not outcome.applied else "restore_verification_failed"
                )
                target_attrs["decision_summary"] = (
                    outcome.decision_summary
                    if not outcome.applied
                    else "Heat pump restore could not be confirmed yet — retaining saved baseline for retry."
                )
                coordinator.data["active_target_attrs"] = target_attrs
                return

            _LOGGER.info(
                "GridIQ MPC handback complete (%s): %s",
                adapter.adapter_id,
                outcome.decision_summary,
            )

    _cancel_mpc_handback_retry(coordinator)
    storage.clear_heatpump_baseline()
    await storage.async_save()

    target_attrs["hardware_applied"] = False
    target_attrs["decision_reason_code"] = "mpc_disabled"
    target_attrs["decision_summary"] = "MPC control off — heat pump follows its native controller."
    coordinator.data["active_target_attrs"] = target_attrs


def evaluate_tariff_preheat_coast(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    is_offpeak: bool,
    t_offpeak: float,
    t_day: float,
    t_in: float,
) -> tuple[float, str, str]:
    """Calculate tariff-aware Pre-Heat / Peak Coast room target using learned tau & deadtime."""
    if is_offpeak:
        return t_offpeak, "Off-Peak Boost", ""
    if not bool(coordinator.controls.get("thermal_preheat_enabled", True)):
        return t_day, "Standard Rate", ""

    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    sched = sim_attrs.get("schedule_48h") or sim_attrs.get("schedule") or []
    if not sched:
        return t_day, "Standard Rate", ""

    tl = get_thermal_learning_state(coordinator)
    tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
    deadtime_min = max(10.0, min(90.0, float(tl.get("emitter_deadtime_min", 30.0))))
    preheat_lead_min = max(60.0, deadtime_min + 45.0)

    cur_rate: float | None = None
    upcoming_rates: list[tuple[float, float]] = []
    for row in sched:
        if not isinstance(row, dict):
            continue
        r_dt = parse_local_naive(row.get("time") or row.get("start"))
        if r_dt is None:
            continue
        raw_p = row.get("import_p") if row.get("import_p") is not None else row.get("import_price_p")
        if raw_p is None:
            continue
        rate_p = float(raw_p)
        diff_min = (r_dt - now).total_seconds() / 60.0
        if -30.0 <= diff_min <= 0.0:
            cur_rate = rate_p
        elif 0.0 < diff_min <= 720.0:
            upcoming_rates.append((diff_min, rate_p))

    if cur_rate is None or not upcoming_rates:
        return t_day, "Standard Rate", ""

    all_p = sorted([cur_rate] + [r for _, r in upcoming_rates])
    med_p = all_p[len(all_p) // 2]
    low_ref = min(med_p, all_p[max(0, len(all_p) // 4)])
    if low_ref > 0.0 and cur_rate >= (low_ref * 1.35) and tau >= 25.0 and t_in >= (t_day - 0.5):
        return (
            round(t_day - 0.5, 1),
            "Peak Coast",
            f"Coasting through expensive peak ({cur_rate:.1f}p/kWh vs {low_ref:.1f}p baseline · tau {tau:.0f}h).",
        )

    peak_starts = [dm for dm, rp in upcoming_rates if cur_rate > 0.0 and rp >= (cur_rate * 1.35) and dm <= preheat_lead_min]
    if peak_starts:
        boost_c = 0.8 if tau >= 45.0 else 0.5
        mins_to_pk = int(round(min(peak_starts)))
        return (
            round(t_day + boost_c, 1),
            "Pre-Heat",
            f"Pre-heating +{boost_c:.1f}°C ({mins_to_pk} min ahead of peak · {deadtime_min:.0f}m emitter lag).",
        )

    return t_day, "Standard Rate", ""


async def async_run_mpc(coordinator: GridIQCoordinator) -> None:
    """15-minute hardware-agnostic MPC flow / room temperature controller."""
    controls = coordinator.controls
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    fidelity = _build_sensor_fidelity(coordinator, telemetry)

    from .plan_overrides import get_active_plan_override

    _ov_mpc = get_active_plan_override(coordinator)
    _mpc_off_c = float(_ov_mpc.get("hp_temp_offset_c", 0.0)) if _ov_mpc else 0.0
    t_offpeak = max(14.0, float(controls.get("target_temp_offpeak", 21.5)) + _mpc_off_c)
    t_day = max(14.0, float(controls.get("target_temp_day", 21.0)) + _mpc_off_c)

    now = dt_util.now().replace(tzinfo=None)
    is_native_offpeak = is_dt_in_offpeak(now, get_offpeak_windows(coordinator))
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_offpeak = is_native_offpeak or coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_offpeak = is_native_offpeak

    live_t_in_pre = (
        telemetry.indoor_temp_c
        if telemetry.indoor_temp_c is not None
        else coordinator.get_float(CONF_INDOOR_TEMP, t_day)
    )
    live_t_out_pre = (
        telemetry.outdoor_temp_c
        if telemetry.outdoor_temp_c is not None
        else (
            _read_weather_temp(coordinator, coordinator.get_entity_id(CONF_WEATHER_ENTITY))
            or coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0)
        )
    )
    tl_snap = update_passive_thermal_learner(
        coordinator,
        telemetry,
        get_heatpump_profile(str(controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL))),
        outdoor_temp_c=live_t_out_pre,
        indoor_temp_c=live_t_in_pre,
        now=now,
    )
    coordinator.data["thermal_learner"] = tl_snap

    t_target, active_mode, preheat_note = evaluate_tariff_preheat_coast(
        coordinator,
        now=now,
        is_offpeak=is_offpeak,
        t_offpeak=t_offpeak,
        t_day=t_day,
        t_in=live_t_in_pre,
    )
    coupled_snap = coordinator.data.get("coupled_thermal") or {}
    if (
        bool(controls.get("coupled_thermal_execute", False))
        and bool(coupled_snap.get("tariff_configured", False))
        and bool(coupled_snap.get("active_execute_eligible", False))
        and coupled_snap.get("active_target_c") is not None
    ):
        max_b = max(0.0, min(2.0, float(controls.get("coupled_max_boost_c", 0.5))))
        max_c = max(0.0, min(1.5, float(controls.get("coupled_max_coast_c", 0.5))))
        cand_t = float(coupled_snap["active_target_c"])
        t_target = round(max(t_day - max_c, min(t_day + max_b, cand_t)), 1)
        active_mode = f"Coupled: {coupled_snap.get('recommended_label', 'Optimal')}"
        preheat_note = str(coupled_snap.get("why") or preheat_note)

    target_attrs: dict[str, Any] = {
        "preheat_note": preheat_note,
        "thermal_learner_status": tl_snap.get("status", ""),
        "active_mode": active_mode,
        "heatpump_backend": adapter.adapter_id,
        "heatpump_adapter_name": adapter.display_name,
        "heatpump_capabilities": caps.to_dict(),
        "live_elec_kw": telemetry.elec_power_kw,
        "live_thermal_kw": telemetry.thermal_output_kw,
        "live_cop": telemetry.live_cop,
        "live_flow_temp_c": telemetry.flow_temp_c,
        "live_return_temp_c": telemetry.return_temp_c,
        "live_flow_rate_l_h": telemetry.flow_rate_l_h,
        "live_compressor_util_pct": telemetry.compressor_util_pct,
        "live_compressor_speed_rps": telemetry.compressor_speed_rps,
        "live_compressor_speed_unit": telemetry.compressor_speed_unit,
        "controller_flow_target_c": telemetry.controller_flow_target_c,
        "thermal_output_source": telemetry.thermal_output_source,
        "seasonal_cop_hc": telemetry.seasonal_cop_hc,
        "seasonal_cop_hwc": telemetry.seasonal_cop_hwc,
        "vaillant_diagnostics": dict(telemetry.diagnostics or {}),
        "operating_mode": telemetry.operating_mode.value,
        "sensor_fidelity": fidelity,
    }
    coordinator.data["active_target_temp"] = t_target

    # Belt-and-braces: finish any calibration test whose deadline has passed
    cal = coordinator.storage.get_calibration_test()
    if cal.get("active"):
        ends_at = parse_local_naive(cal.get("ends_at"))
        if ends_at is None or now >= ends_at:
            await async_complete_active_calibration_test(coordinator)
        else:
            target_attrs["hardware_applied"] = False
            target_attrs["decision_reason_code"] = "calibration_test_active"
            target_attrs["decision_summary"] = (
                f"Calibration test ({cal.get('test_type')}) active until {ends_at.strftime('%H:%M')} — MPC paused."
            )
            coordinator.data["active_target_attrs"] = target_attrs
            return

    if caps.is_advisory_only:
        target_attrs["hardware_applied"] = False
        target_attrs["decision_reason_code"] = "advisory_only"
        target_attrs["decision_summary"] = (
            f"Autonomous / Monitor-Only ({fidelity['level']} fidelity: "
            f"{fidelity['active_count']}/{fidelity['total_count']} sensors) — "
            "forecasting heat pump load & protecting battery runway."
        )
        coordinator.data["active_target_attrs"] = target_attrs
        return

    # Retry pending MPC handback if previous restore failed or entity was unavailable
    if not controls.get("mpc_master_switch", False):
        if coordinator.storage.get_heatpump_baseline().get("handback_pending"):
            await async_handback_mpc(coordinator)
            return
        target_attrs["hardware_applied"] = False
        target_attrs["decision_reason_code"] = "mpc_disabled"
        target_attrs["decision_summary"] = (
            "MPC control off — heat pump follows its native controller."
        )
        coordinator.data["active_target_attrs"] = target_attrs
        return

    # Snapshot original heat pump settings before GridIQ's first MPC write (never guess)
    hp_base = coordinator.storage.get_heatpump_baseline()
    if not hp_base.get("mpc_has_written"):
        snap = _snapshot_live_heatpump_state(coordinator)
        if caps.supports_flow_temp_control:
            can_capture = snap.get("original_flow_setpoint") is not None
        elif caps.supports_room_temp_control:
            can_capture = (
                snap.get("original_target_temp") is not None
                and snap.get("original_hvac_mode") is not None
            )
        else:
            can_capture = False

        if not can_capture:
            msg = "Cannot start MPC — original heat pump setpoint/mode is unavailable or unmapped."
            _LOGGER.warning("GridIQ %s (%s)", msg, adapter.adapter_id)
            target_attrs["hardware_applied"] = False
            target_attrs["decision_reason_code"] = "baseline_unavailable"
            target_attrs["decision_summary"] = msg
            coordinator.data["active_target_attrs"] = target_attrs
            return

        hp_base.update(snap)
        hp_base["mpc_has_written"] = True
        hp_base["handback_pending"] = False
        hp_base["captured_at"] = now.isoformat()
        await coordinator.storage.async_save()

    t_in = (
        telemetry.indoor_temp_c
        if telemetry.indoor_temp_c is not None
        else coordinator.get_float(CONF_INDOOR_TEMP, t_target)
    )
    t_out = (
        telemetry.outdoor_temp_c
        if telemetry.outdoor_temp_c is not None
        else (
            _read_weather_temp(coordinator, coordinator.get_entity_id(CONF_WEATHER_ENTITY))
            or coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0)
        )
    )
    htc = _resolve_effective_htc(coordinator, caps)
    k_emit = max(150.0, min(3000.0, float(get_thermal_learning_state(coordinator).get('k_emit_w_k', 800.0))))

    if caps.supports_flow_temp_control:
        heat_loss_w = htc * (t_target - t_out)
        error_w = (t_target - t_in) * 500.0
        req_w = max(0.0, heat_loss_w + error_w)

        flow = (
            max(20.0, min(round(t_in + (req_w / k_emit) + 2.5, 1), 45.0))
            if req_w > 0
            else 15.0
        )
        coordinator.storage.mark_heatpump_field_modified("flow_setpoint")
        coordinator.storage.record_heatpump_last_written("flow_setpoint", flow)
        await coordinator.storage.async_save()
        outcome = await adapter.async_execute_intent(
            coordinator.hass,
            coordinator.config,
            HeatPumpIntent(
                intent=HeatPumpIntentType.SET_FLOW_TEMP,
                target_temp_c=flow,
                reason=f"MPC flow target {flow:.1f}°C ({active_mode} · indoor target {t_target:.1f}°C).",
            ),
        )
        target_attrs["target_flow_temp_c"] = flow
    elif caps.supports_room_temp_control:
        coordinator.storage.mark_heatpump_field_modified("target_temp")
        coordinator.storage.record_heatpump_last_written("target_temp", t_target)
        clim_eid = coordinator.config.get("hp_climate_entity")
        clim_st = coordinator.hass.states.get(str(clim_eid)) if clim_eid else None
        if clim_st is not None and str(clim_st.state).strip().lower() == "off":
            coordinator.storage.mark_heatpump_field_modified("hvac_mode")
            coordinator.storage.record_heatpump_last_written("hvac_mode", "heat")
        await coordinator.storage.async_save()
        outcome = await adapter.async_execute_intent(
            coordinator.hass,
            coordinator.config,
            HeatPumpIntent(
                intent=HeatPumpIntentType.SET_ROOM_TEMP,
                target_temp_c=t_target,
                reason=f"MPC room target {t_target:.1f}°C ({active_mode}).",
            ),
        )
    else:
        target_attrs["hardware_applied"] = False
        target_attrs["decision_reason_code"] = "no_controllable_entity"
        target_attrs["decision_summary"] = (
            "No heat pump flow or climate entity configured for MPC control."
        )
        coordinator.data["active_target_attrs"] = target_attrs
        return

    target_attrs["hardware_applied"] = outcome.applied
    target_attrs["decision_reason_code"] = outcome.reason_code
    target_attrs["decision_summary"] = outcome.decision_summary
    coordinator.data["active_target_attrs"] = target_attrs


# -----------------------------------------------------------------------------
# PERSISTENT, DEADLINE-GUARDED THERMAL CALIBRATION TESTS (DECAY, STEP, EMITTER)
# -----------------------------------------------------------------------------
async def _async_restore_calibration_hvac(
    coordinator: GridIQCoordinator,
    cal_state: dict[str, Any],
    reason: str,
    *,
    schedule_retry: bool = True,
) -> None:
    """Restore exact pre-test HVAC settings with 3-way user-change check and settle polling."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)

    if not caps.is_advisory_only:
        cal_fields = set(cal_state.get("modified_fields") or [])
        if not cal_fields:
            cal_fields = {
                f_name
                for f_name, orig_key, _, _ in _HP_FIELD_SPECS
                if cal_state.get(orig_key) is not None
            }
        lw_map = cal_state.get("last_written") if isinstance(cal_state.get("last_written"), dict) else {}
        to_rewrite, offline, resolved = _reconcile_hp_state(
            adapter, coordinator.hass, coordinator.config, cal_fields, cal_state, lw_map
        )
        cal_state = dict(cal_state)
        for f_name in resolved:
            cal_fields.discard(f_name)
            for fn_k, orig_k, _, _ in _HP_FIELD_SPECS:
                if fn_k == f_name:
                    cal_state[orig_k] = None
        cal_state["modified_fields"] = sorted(cal_fields)

        if to_rewrite or offline:
            if to_rewrite:
                outcome = await adapter.async_execute_intent(
                    coordinator.hass,
                    coordinator.config,
                    HeatPumpIntent(
                        intent=HeatPumpIntentType.RESUME_AUTO,
                        target_temp_c=cal_state.get("original_target_temp") if "target_temp" in to_rewrite else None,
                        restore_hvac_mode=cal_state.get("original_hvac_mode") if "hvac_mode" in to_rewrite else None,
                        restore_flow_temp_c=cal_state.get("original_flow_setpoint") if "flow_setpoint" in to_rewrite else None,
                        restore_heating_curve=cal_state.get("original_heating_curve") if "heating_curve" in to_rewrite else None,
                        reason=reason,
                        verify_after_write=False,
                    ),
                )
            else:
                outcome = DispatchOutcome(
                    applied=False,
                    reason_code="restore_target_unavailable",
                    decision_summary="Calibration restore target unavailable; retaining snapshot for retry.",
                )

            rem_fields = set(to_rewrite) | set(offline)
            if outcome.applied:
                rem_rw, rem_off, step_res = _reconcile_hp_state(
                    adapter, coordinator.hass, coordinator.config, rem_fields, cal_state, lw_map
                )
                for f_name in step_res:
                    cal_fields.discard(f_name)
                if rem_rw and not rem_off and _RESTORE_VERIFY_TIMEOUT_SEC > 0:
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + _RESTORE_VERIFY_TIMEOUT_SEC
                    while rem_rw and not rem_off:
                        remaining_s = deadline - loop.time()
                        if remaining_s <= 0:
                            break
                        await asyncio.sleep(min(_RESTORE_VERIFY_POLL_SEC, remaining_s))
                        rem_rw, rem_off, step_res = _reconcile_hp_state(
                            adapter, coordinator.hass, coordinator.config, rem_rw | rem_off, cal_state, lw_map
                        )
                        for f_name in step_res:
                            cal_fields.discard(f_name)
                rem_fields = rem_rw | rem_off
                cal_state["modified_fields"] = sorted(cal_fields)

            if not outcome.applied or rem_fields:
                now = dt_util.now().replace(tzinfo=None, microsecond=0)
                cal = coordinator.storage.get_calibration_test()
                cal.update(cal_state)
                cal["active"] = True
                cal["restore_pending"] = True
                cal["ends_at"] = now.isoformat()
                coordinator.controls["cal_test_active"] = True
                await coordinator.storage.async_save()
                if schedule_retry:
                    coordinator.schedule_calibration_deadline(_RESTORE_RETRY_DELAY_SEC)
                _LOGGER.warning(
                    "GridIQ calibration HVAC restore deferred (%s): %s (pending=%s)",
                    adapter.adapter_id,
                    outcome.decision_summary,
                    sorted(rem_fields),
                )
                return

    coordinator.cancel_calibration_deadline()
    coordinator.storage.clear_calibration_test()
    coordinator.storage.data.pop("decay_snapshot", None)
    coordinator.controls["cal_test_active"] = False
    coordinator.controls["decay_cal_armed"] = False
    await coordinator.storage.async_save()


def _compute_decay_deadline(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> datetime.datetime:
    """Return mandatory end time for an overnight decay test (next sunrise or max 10h)."""
    max_end = now + datetime.timedelta(hours=_DECAY_TEST_MAX_HOURS)
    default_end = now + datetime.timedelta(hours=_DECAY_TEST_DEFAULT_HOURS)

    sun = coordinator.hass.states.get("sun.sun")
    if sun is not None:
        next_rising = parse_local_naive(sun.attributes.get("next_rising"))
        if next_rising is not None and next_rising > now + datetime.timedelta(minutes=30):
            return min(next_rising, max_end)
    return default_end


async def async_begin_decay_test(
    coordinator: GridIQCoordinator, immediate: bool = False
) -> None:
    """Arm or immediately begin a persisted, deadline-guarded overnight thermal decay test."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not (
        caps.supports_room_temp_control or caps.supports_flow_temp_control
    ):
        _LOGGER.info(
            "GridIQ Decay Test skipped — active heat pump adapter '%s' has no heating pause control",
            adapter.adapter_id,
        )
        return

    existing = coordinator.storage.get_calibration_test()
    if existing.get("active"):
        _LOGGER.warning(
            "GridIQ calibration test '%s' already active (ends %s); ignoring duplicate start",
            existing.get("test_type"),
            existing.get("ends_at"),
        )
        return

    sun = coordinator.hass.states.get("sun.sun")
    if not immediate and sun and sun.state != "below_horizon":
        coordinator.controls["decay_cal_armed"] = True
        coordinator.storage.set_persisted_control("decay_cal_armed", True)
        await coordinator.storage.async_save()
        return

    snap = _snapshot_live_heatpump_state(coordinator)
    has_orig_temp = snap.get("original_target_temp") is not None
    has_orig_mode = snap.get("original_hvac_mode") is not None
    # Safety invariant: NEVER start Decay Test without a readable original heating mode for safe restore
    # (and for non-eBUS climate adapters, require readable target_temp as well).
    if not has_orig_mode or (adapter.adapter_id != "vaillant_ebusd" and not has_orig_temp):
        _LOGGER.warning(
            "GridIQ Decay Test refused (%s) — cannot read original heating mode/setpoint for safe restore",
            adapter.adapter_id,
        )
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ends_at = _compute_decay_deadline(coordinator, now)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)

    start_in = (
        telemetry.indoor_temp_c
        if telemetry.indoor_temp_c is not None
        else coordinator.get_float(CONF_INDOOR_TEMP, 21.0)
    )
    start_out = (
        telemetry.outdoor_temp_c
        if telemetry.outdoor_temp_c is not None
        else (
            _read_weather_temp(coordinator, coordinator.get_entity_id(CONF_WEATHER_ENTITY))
            or coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0)
        )
    )

    mod_fields: list[str] = []
    lw_fields: dict[str, Any] = {}
    if has_orig_mode:
        mod_fields.append("hvac_mode")
        lw_fields["hvac_mode"] = "off"
    if has_orig_temp:
        mod_fields.append("target_temp")
        lw_fields["target_temp"] = 5.0

    cal = coordinator.storage.get_calibration_test()
    cal.update(
        {
            "active": True,
            "test_type": "decay",
            "started_at": now.isoformat(),
            "ends_at": ends_at.isoformat(),
            "start_indoor_temp": round(float(start_in), 2),
            "start_outdoor_temp": round(float(start_out), 2),
            "modified_fields": mod_fields,
            "last_written": lw_fields,
            **snap,
        }
    )
    coordinator.controls["decay_cal_armed"] = False
    coordinator.storage.set_persisted_control("decay_cal_armed", False)
    coordinator.controls["cal_test_active"] = True
    await coordinator.storage.async_save()

    coordinator.schedule_calibration_deadline((ends_at - now).total_seconds())

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.PAUSE_HEATING,
            target_temp_c=5.0 if has_orig_temp else None,
            modulation_mode="off" if has_orig_mode else None,
            reason=f"Overnight Decay Test active until {ends_at.strftime('%H:%M')} — space heating paused (DHW unaffected).",
        ),
    )


async def async_set_space_heating_pause(
    coordinator: GridIQCoordinator,
    *,
    pause: bool,
) -> dict[str, Any]:
    """Safely pause or resume space heating on demand (e.g. Vaillant eBUS test) with full baseline restore.

    Leaves all Hot Water (DHW) schedules untouched and auto-restores after a 4-hour safety deadline if paused.
    """
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not (
        caps.supports_room_temp_control or caps.supports_flow_temp_control
    ):
        return {
            "ok": False,
            "paused": False,
            "message": f"Heat pump adapter ({adapter.display_name}) is read-only — cannot pause/resume space heating.",
        }

    cal = coordinator.storage.get_calibration_test()
    if not pause:
        if cal.get("active"):
            await _async_restore_calibration_hvac(
                coordinator,
                dict(cal),
                reason="Manual space-heating pause ended — restored original pre-pause settings.",
            )
            still_pending = bool(coordinator.storage.get_calibration_test().get("restore_pending"))
            return {
                "ok": not still_pending,
                "paused": still_pending,
                "message": (
                    "Restore queued — waiting for eBUS readback confirmation."
                    if still_pending
                    else "Space heating restored to your saved normal settings."
                ),
            }
        outcome = await adapter.async_execute_intent(
            coordinator.hass,
            coordinator.config,
            HeatPumpIntent(
                intent=HeatPumpIntentType.RESUME_AUTO,
                restore_hvac_mode="auto",
                reason="Manual space-heating resume requested.",
                verify_after_write=False,
            ),
        )
        return {
            "ok": outcome.applied,
            "paused": not outcome.applied,
            "message": outcome.decision_summary,
        }

    if cal.get("active"):
        return {
            "ok": False,
            "paused": True,
            "message": f"A calibration/pause session ({cal.get('test_type')}) is already active.",
        }

    snap = _snapshot_live_heatpump_state(coordinator)
    has_orig_mode = snap.get("original_hvac_mode") is not None
    has_orig_temp = snap.get("original_target_temp") is not None
    if not has_orig_mode or (adapter.adapter_id != "vaillant_ebusd" and not has_orig_temp):
        return {
            "ok": False,
            "paused": False,
            "message": "Cannot read current heat pump mode/setpoint for safe restore — pause skipped.",
        }

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ends_at = now + datetime.timedelta(hours=4)
    mod_fields: list[str] = []
    lw_fields: dict[str, Any] = {}
    if has_orig_mode:
        mod_fields.append("hvac_mode")
        lw_fields["hvac_mode"] = "off"
    if has_orig_temp:
        mod_fields.append("target_temp")
        lw_fields["target_temp"] = 5.0

    cal.update(
        {
            "active": True,
            "test_type": "manual_pause",
            "started_at": now.isoformat(),
            "ends_at": ends_at.isoformat(),
            "modified_fields": mod_fields,
            "last_written": lw_fields,
            **snap,
        }
    )
    coordinator.controls["cal_test_active"] = True
    await coordinator.storage.async_save()
    coordinator.schedule_calibration_deadline((ends_at - now).total_seconds())

    outcome = await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.PAUSE_HEATING,
            target_temp_c=5.0 if has_orig_temp else None,
            modulation_mode="off" if has_orig_mode else None,
            reason=f"Manual space-heating pause active (auto-restores by {ends_at.strftime('%H:%M')}; DHW unaffected).",
        ),
    )
    if not outcome.applied:
        coordinator.cancel_calibration_deadline()
        coordinator.storage.clear_calibration_test()
        coordinator.controls["cal_test_active"] = False
        await coordinator.storage.async_save()
        return {"ok": False, "paused": False, "message": outcome.decision_summary}

    return {
        "ok": True,
        "paused": True,
        "ends_at": ends_at.strftime("%H:%M"),
        "message": outcome.decision_summary,
    }


async def async_complete_decay_test(coordinator: GridIQCoordinator) -> None:
    """Complete decay test, solve for Tau, and restore original pre-test heating settings."""
    cal = coordinator.storage.get_calibration_test()
    legacy_snap = coordinator.storage.data.get("decay_snapshot")

    if not cal.get("active") and not isinstance(legacy_snap, dict):
        coordinator.controls["cal_test_active"] = False
        return

    saved = dict(cal)
    if saved.get("restore_pending"):
        await _async_restore_calibration_hvac(
            coordinator,
            saved,
            reason="Decay Test complete — restored original pre-test heating settings.",
        )
        return
    adapter = resolve_heatpump_adapter(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    now = dt_util.now().replace(tzinfo=None, microsecond=0)

    start_raw = saved.get("started_at") or (
        legacy_snap.get("start_time") if isinstance(legacy_snap, dict) else None
    )
    start_dt = parse_local_naive(start_raw) or (now - datetime.timedelta(hours=6))
    start_in = float(
        saved.get("start_indoor_temp")
        if saved.get("start_indoor_temp") is not None
        else (legacy_snap.get("start_in", 21.0) if isinstance(legacy_snap, dict) else 21.0)
    )
    start_out = float(
        saved.get("start_outdoor_temp")
        if saved.get("start_outdoor_temp") is not None
        else (legacy_snap.get("start_out", 10.0) if isinstance(legacy_snap, dict) else 10.0)
    )
    end_in = (
        telemetry.indoor_temp_c
        if telemetry.indoor_temp_c is not None
        else coordinator.get_float(CONF_INDOOR_TEMP, 18.0)
    )
    end_out = (
        telemetry.outdoor_temp_c
        if telemetry.outdoor_temp_c is not None
        else (
            _read_weather_temp(coordinator, coordinator.get_entity_id(CONF_WEATHER_ENTITY))
            or coordinator.get_float(CONF_OUTDOOR_TEMP, 8.0)
        )
    )

    dt_hrs = max(0.5, (now - start_dt).total_seconds() / 3600.0)
    avg_out = (start_out + end_out) / 2.0

    try:
        ratio = (end_in - avg_out) / (start_in - avg_out)
        raw_tau = -dt_hrs / math.log(ratio) if 0.0 < ratio < 1.0 else 50.0
    except Exception:
        raw_tau = 50.0

    runs = list(coordinator.storage.data.get("tau_runs", []))
    runs.append(
        {
            "date": now.strftime("%Y-%m-%d"),
            "tau": round(raw_tau, 1),
            "duration_hrs": round(dt_hrs, 1),
            "start_in": round(start_in, 1),
            "end_in": round(end_in, 1),
            "avg_out": round(avg_out, 1),
        }
    )
    valid = [float(r["tau"]) for r in runs if 10.0 <= float(r.get("tau", 0)) <= 250.0]
    rolling_tau = (sum(valid) / len(valid)) if valid else raw_tau
    coordinator.storage.append_tau_run(runs[-1], rolling_tau)
    record_manual_calibration_anchor(coordinator, tau=rolling_tau)

    await _async_restore_calibration_hvac(
        coordinator,
        saved,
        reason="Decay Test complete — restored original pre-test heating settings.",
    )


async def async_step_response_test(coordinator: GridIQCoordinator) -> None:
    """Force heating boost for 2 hours to measure thermal mass, then restore original settings."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not caps.supports_room_temp_control:
        _LOGGER.info(
            "GridIQ Step Test skipped — active heat pump adapter '%s' lacks room temperature control",
            adapter.adapter_id,
        )
        return

    existing = coordinator.storage.get_calibration_test()
    if existing.get("active"):
        _LOGGER.warning(
            "GridIQ calibration test '%s' already active (ends %s); ignoring step test start",
            existing.get("test_type"),
            existing.get("ends_at"),
        )
        return

    snap = _snapshot_live_heatpump_state(coordinator)
    if snap.get("original_target_temp") is None or snap.get("original_hvac_mode") is None:
        _LOGGER.warning(
            "GridIQ Step Test refused (%s) — cannot read original room setpoint/mode for safe restore",
            adapter.adapter_id,
        )
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ends_at = now + datetime.timedelta(hours=_STEP_TEST_DURATION_HOURS)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)

    cal = coordinator.storage.get_calibration_test()
    cal.update(
        {
            "active": True,
            "test_type": "step",
            "started_at": now.isoformat(),
            "ends_at": ends_at.isoformat(),
            "start_indoor_temp": telemetry.indoor_temp_c,
            "start_outdoor_temp": telemetry.outdoor_temp_c,
            "modified_fields": ["target_temp"],
            "last_written": {"target_temp": 30.0},
            **snap,
        }
    )
    coordinator.controls["cal_test_active"] = True
    await coordinator.storage.async_save()

    coordinator.schedule_calibration_deadline((ends_at - now).total_seconds())

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.SET_ROOM_TEMP,
            target_temp_c=30.0,
            modulation_mode="manual",
            reason=(
                f"Step Response calibration test active until {ends_at.strftime('%H:%M')} "
                "— heating boost active."
            ),
        ),
    )


async def async_emitter_test(coordinator: GridIQCoordinator) -> None:
    """Hold 35C flow temperature for 2 hours to calibrate emitter output, then restore original settings."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not caps.supports_flow_temp_control:
        _LOGGER.info(
            "GridIQ Emitter Test skipped — active heat pump adapter '%s' lacks direct flow control",
            adapter.adapter_id,
        )
        return

    existing = coordinator.storage.get_calibration_test()
    if existing.get("active"):
        _LOGGER.warning(
            "GridIQ calibration test '%s' already active (ends %s); ignoring emitter test start",
            existing.get("test_type"),
            existing.get("ends_at"),
        )
        return

    snap = _snapshot_live_heatpump_state(coordinator)
    if snap.get("original_flow_setpoint") is None:
        _LOGGER.warning(
            "GridIQ Emitter Test refused (%s) — cannot read original flow setpoint for safe restore",
            adapter.adapter_id,
        )
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ends_at = now + datetime.timedelta(hours=_EMITTER_TEST_DURATION_HOURS)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)

    cal = coordinator.storage.get_calibration_test()
    cal.update(
        {
            "active": True,
            "test_type": "emitter",
            "started_at": now.isoformat(),
            "ends_at": ends_at.isoformat(),
            "start_indoor_temp": telemetry.indoor_temp_c,
            "start_outdoor_temp": telemetry.outdoor_temp_c,
            "modified_fields": ["flow_setpoint"],
            "last_written": {"flow_setpoint": 35.0},
            **snap,
        }
    )
    coordinator.controls["cal_test_active"] = True
    await coordinator.storage.async_save()

    coordinator.schedule_calibration_deadline((ends_at - now).total_seconds())

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.SET_FLOW_TEMP,
            target_temp_c=35.0,
            modulation_mode="manual",
            reason=(
                f"Emitter calibration test active until {ends_at.strftime('%H:%M')} "
                "— holding 35.0°C flow temperature."
            ),
        ),
    )


def _days_since_iso_date(raw: Any, now_date: datetime.date) -> int | None:
    """Return whole days elapsed since an ISO date/datetime string, or None if missing/unparseable."""
    if not raw:
        return None
    s = str(raw).strip()[:10]
    try:
        dt_d = datetime.date.fromisoformat(s)
        return max(0, (now_date - dt_d).days)
    except ValueError:
        return None


def _resolve_hourly_import_rates_p(coordinator: GridIQCoordinator, hours_dt: list[datetime.datetime]) -> list[float]:
    """Return approximate hourly electricity import prices (p/kWh) for calibration cost predictions."""
    sim_attrs = coordinator.data.get("simulator_attrs", {}) or {}
    rates_raw = sim_attrs.get("import_rates") or []
    rate_by_hour: dict[str, list[float]] = {}
    for pt in rates_raw:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                ts_ms = int(pt[0])
                p_val = float(pt[1])
                key = datetime.datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%dT%H")
                rate_by_hour.setdefault(key, []).append(p_val)
            except (ValueError, TypeError, OSError):
                continue
    fallback_p = 24.5
    offpeak_windows = get_offpeak_windows(coordinator)
    out: list[float] = []
    for dt_obj in hours_dt:
        key = dt_obj.strftime("%Y-%m-%dT%H")
        if key in rate_by_hour:
            vals = rate_by_hour[key]
            out.append(sum(vals) / len(vals))
        elif _is_slot_offpeak(dt_obj, offpeak_windows):
            out.append(7.5)
        else:
            out.append(fallback_p)
    return out


def compute_calibration_advisor(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    rolling: list[dict[str, Any]],
    master_cache: dict[str, dict[str, Any]],
    solcast_matrix: dict[str, float],
    tl_payload: dict[str, Any],
    caps: Any,
    profile: Any,
    live_t_in: float,
    t_standard: float,
    htc: float,
    tau: float,
    gamma: float,
    curve: float,
    summer_cutoff: float,
    hp_max_kw: float,
    space_cop_trim: float,
) -> dict[str, Any]:
    """Evaluate weather, solar, tariff, staleness, and comfort/cost guardrails to suggest at most one ideal calibration test."""
    cal_active = bool(coordinator.controls.get("cal_test_active", False)) or bool(
        coordinator.storage.get_calibration_test().get("active", False)
    )
    decay_armed = bool(coordinator.controls.get("decay_cal_armed", False))
    if cal_active or decay_armed:
        return {"available": False, "reason": "calibration_already_active"}

    today_d = now.date()
    curr_sym = "£"
    try:
        from ..currency import get_currency_symbol
        curr_sym = str(get_currency_symbol(coordinator.config) or "£")
    except Exception:
        curr_sym = "£"

    conf_pct = int(tl_payload.get("confidence_pct", 0) or 0)
    mae_24 = ((tl_payload.get("accuracy") or {}).get("last_24h") or {}).get("temp_mae_c")
    has_drift = (conf_pct < 75) or (mae_24 is not None and float(mae_24) > 0.45)

    solar_runs = list(coordinator.storage.data.get("solar_gain_runs", []) or [])
    tau_runs = list(coordinator.storage.data.get("tau_runs", []) or [])
    last_solar_days = _days_since_iso_date(solar_runs[-1].get("date") if solar_runs else None, today_d)
    last_tau_days = _days_since_iso_date(tau_runs[-1].get("date") if tau_runs else None, today_d)
    last_step_days = _days_since_iso_date(coordinator.storage.data.get("last_step_test_date"), today_d)
    last_emit_days = _days_since_iso_date(coordinator.storage.data.get("last_emitter_test_date"), today_d)

    next24 = rolling[:24]
    dts_24 = [datetime.datetime.fromisoformat(str(s["datetime"])) for s in next24]
    imp_24 = _resolve_hourly_import_rates_p(coordinator, dts_24)

    # 1. SOLAR GAIN CALIBRATOR
    solar_armed = bool(coordinator.controls.get("solar_gain_cal_enable", False))
    solar_needed = (not solar_armed) and (
        len(solar_runs) < 3 or (last_solar_days is not None and last_solar_days >= 90)
    )
    if solar_needed and next24:
        bright_slots: list[tuple[datetime.datetime, float, float]] = []
        for slot, dt_o in zip(next24[:18], dts_24[:18]):
            if not (9 <= dt_o.hour <= 16):
                continue
            dt_s = str(slot["datetime"])
            pv_kw = float(solcast_matrix.get(dt_s, 0.0))
            cond = str(slot.get("condition") or "").lower()
            oat = float(slot.get("temp_out") or 10.0)
            cache_row = master_cache.get(dt_s, {})
            heat_kw = float(cache_row.get("energy_demand_kw", 0.0))
            is_bright = pv_kw >= 2.0 or any(tok in cond for tok in ("sunny", "clear"))
            is_idle_heat = heat_kw <= 0.15 or oat >= (summer_cutoff - 1.0)
            if is_bright and is_idle_heat:
                bright_slots.append((dt_o, pv_kw, oat))
        if len(bright_slots) >= 2:
            peak_pv = max(x[1] for x in bright_slots)
            est_solar_w = min(3500.0, max(900.0, peak_pv * max(180.0, gamma)))
            decay_3h = math.exp(-3.0 / max(10.0, tau))
            avg_oat = sum(x[2] for x in bright_slots) / len(bright_slots)
            t_asymp = avg_oat + ((400.0 + est_solar_w) / max(50.0, htc))
            est_rise = max(0.2, min(1.5, (t_asymp - live_t_in) * (1.0 - decay_3h)))
            win_start = bright_slots[0][0].strftime("%H:%M")
            win_end = (bright_slots[-1][0] + datetime.timedelta(hours=1)).strftime("%H:%M")
            reason_tag = (
                f"Last solar calibration was {last_solar_days} days ago (seasonal sun angle refresh)."
                if last_solar_days is not None and len(solar_runs) >= 3
                else f"{len(solar_runs)} of 3 initial solar gain runs logged."
            )
            return {
                "available": True,
                "test_type": "solar_gain",
                "title": "Good Window for Solar Gain Calibration",
                "why": (
                    f"Bright sunshine is forecast between {win_start}–{win_end} while space heating is naturally idle. "
                    f"{reason_tag} Arming the passive Solar Gain Calibrator lets GridIQ measure how strongly sunshine warms your home without running the heat pump."
                ),
                "what_it_does": "Read-only observation — leaves heating untouched. Keep blinds/curtains open as normal.",
                "temp_impact_label": f"Natural sun warmth (~+{est_rise:.1f}°C)",
                "predicted_temp_delta_c": round(est_rise, 1),
                "predicted_end_temp_c": round(live_t_in + est_rise, 1),
                "cost_label": f"{curr_sym}0.00 (Free · Passive)",
                "est_net_cost_gbp": 0.0,
                "window_label": f"{win_start}–{win_end}",
                "action_kind": "toggle",
                "action_key": "solar_gain_cal_enable",
                "action_label": "Arm Solar Gain Calibrator",
                "requires_confirm": False,
                "stale_reason": reason_tag,
            }

    can_decay = (not caps.is_advisory_only) and (caps.supports_room_temp_control or caps.supports_flow_temp_control)
    can_step = (not caps.is_advisory_only) and caps.supports_room_temp_control
    can_emitter = (not caps.is_advisory_only) and caps.supports_flow_temp_control

    # 2. OVERNIGHT DECAY TEST
    decay_needed = can_decay and (
        len(tau_runs) < 3 or (last_tau_days is not None and last_tau_days >= 180 and has_drift)
    )
    if decay_needed and next24:
        night_slots = [
            (s, dt_o, p_i)
            for s, dt_o, p_i in zip(next24, dts_24, imp_24)
            if (dt_o.hour >= 22 or dt_o.hour < 6)
        ][:8]
        if len(night_slots) >= 6:
            avg_night_oat = sum(float(x[0].get("temp_out") or 8.0) for x in night_slots) / len(night_slots)
            delta_io = live_t_in - avg_night_oat
            if delta_io >= 8.0:
                dur_h = float(len(night_slots))
                t_asymp_n = avg_night_oat + (400.0 / max(50.0, htc))
                pred_end_t = t_asymp_n + (live_t_in - t_asymp_n) * math.exp(-dur_h / max(8.0, tau))
                pred_drop = max(0.0, live_t_in - pred_end_t)
                if pred_drop <= 2.5 and pred_end_t >= 17.5:
                    c_kwh_k = (max(8.0, tau) * max(50.0, htc)) / 1000.0
                    reheat_th_kwh = c_kwh_k * pred_drop
                    morn_oat = float(night_slots[-1][0].get("temp_out") or avg_night_oat)
                    fl_m = max(25.0, min(50.0, t_standard + curve * max(0.0, t_standard - morn_oat) * 1.15))
                    cop_m = max(1.8, get_profile_cop(profile, morn_oat, fl_m) * space_cop_trim)
                    morn_p = night_slots[-1][2]
                    avoided_elec = sum(
                        float(master_cache.get(str(x[0]["datetime"]), {}).get("elec_demand_kwh", 0.0)) * x[2]
                        for x in night_slots
                    )
                    reheat_cost_p = (reheat_th_kwh / cop_m) * morn_p
                    net_gbp = max(0.0, (reheat_cost_p - avoided_elec) / 100.0)
                    reason_tag = (
                        f"Last decay test was {last_tau_days} days ago and model accuracy has drifted."
                        if last_tau_days is not None and len(tau_runs) >= 3
                        else f"{len(tau_runs)} of 3 initial overnight decay runs logged."
                    )
                    sun_st = coordinator.hass.states.get("sun.sun")
                    sun_set_dt = parse_local_naive((sun_st.attributes or {}).get("next_setting")) if sun_st is not None else None
                    sun_rise_dt = parse_local_naive((sun_st.attributes or {}).get("next_rising")) if sun_st is not None else None
                    sunset_lbl = f"~{sun_set_dt.strftime('%H:%M')}" if sun_set_dt is not None else "sunset"
                    sunrise_lbl = f"~{sun_rise_dt.strftime('%H:%M')}" if sun_rise_dt is not None else "sunrise"
                    hp_adp = resolve_heatpump_adapter(coordinator.config)
                    return {
                        "available": True,
                        "test_type": "decay",
                        "title": "Good Night Ahead for Overnight Decay Test",
                        "sunset_label": sunset_lbl,
                        "sunrise_label": sunrise_lbl,
                        "adapter_id": getattr(hp_adp, "adapter_id", "generic_ha"),
                        "adapter_name": getattr(hp_adp, "display_name", "Heat Pump"),
                        "is_ebus": getattr(hp_adp, "adapter_id", "") == "vaillant_ebusd",
                        "why": (
                            f"Tonight averages {avg_night_oat:.1f}°C outside ({delta_io:.1f}°C indoor-outdoor gap) — cool enough for a clean insulation measurement without making the house cold. {reason_tag}"
                        ),
                        "what_it_does": "Pauses space heating from sunset until sunrise, logs natural heat loss (Tau), then automatically restores your normal settings.",
                        "temp_impact_label": f"~-{pred_drop:.1f}°C overnight (to ~{pred_end_t:.1f}°C by sunrise)",
                        "predicted_temp_delta_c": round(-pred_drop, 1),
                        "predicted_end_temp_c": round(pred_end_t, 1),
                        "cost_label": f"Est. ~{curr_sym}{net_gbp:.2f} net",
                        "est_net_cost_gbp": round(net_gbp, 2),
                        "window_label": "Tonight (Sunset → Sunrise)",
                        "action_kind": "button",
                        "action_key": "btn_start_decay_test",
                        "action_label": "Arm Overnight Decay Test",
                        "requires_confirm": True,
                        "stale_reason": reason_tag,
                    }

    # 3. STEP RESPONSE TEST
    step_needed = can_step and (
        (last_step_days is None and conf_pct < 75)
        or (last_step_days is not None and last_step_days >= 180 and has_drift)
    )
    if step_needed and len(next24) >= 2:
        oat_2h = (float(next24[0].get("temp_out") or 10.0) + float(next24[1].get("temp_out") or 10.0)) / 2.0
        pv_2h = (float(solcast_matrix.get(str(next24[0]["datetime"]), 0.0)) + float(solcast_matrix.get(str(next24[1]["datetime"]), 0.0))) / 2.0
        rate_2h = (imp_24[0] + imp_24[1]) / 2.0
        if oat_2h <= (summer_cutoff - 3.0) and (rate_2h <= 18.0 or pv_2h >= 2.0):
            fl_s = max(30.0, min(50.0, t_standard + curve * max(0.0, t_standard - oat_2h) * 1.25))
            cop_s = max(1.8, get_profile_cop(profile, oat_2h, fl_s) * space_cop_trim)
            elec_2h = (min(hp_max_kw, max(2.0, hp_max_kw * 0.75)) * 2.0) / cop_s
            eff_rate_p = min(rate_2h, 10.0) if pv_2h >= 2.0 else rate_2h
            est_cost_gbp = max(0.0, (elec_2h * eff_rate_p * 0.55) / 100.0)
            net_q_w = max(500.0, (min(hp_max_kw, max(2.0, hp_max_kw * 0.75)) * 1000.0) - htc * max(0.0, live_t_in - oat_2h))
            c_wh = max(1000.0, tau * htc)
            est_rise = max(0.4, min(3.5, (net_q_w * 2.0) / c_wh))
            if est_rise <= 2.5 and est_cost_gbp <= 1.00:
                reason_tag = (
                    f"Last step test was {last_step_days} days ago and model accuracy has drifted."
                    if last_step_days is not None
                    else f"Model readiness is {conf_pct}% and no step response test has been run yet."
                )
                cheap_note = f"surplus solar ({pv_2h:.1f} kW)" if pv_2h >= 2.0 else f"low tariff rate ({rate_2h:.1f}p/kWh)"
                return {
                    "available": True,
                    "test_type": "step",
                    "title": "Good Window for 2-Hour Step Response Test",
                    "why": f"Cool outdoor air ({oat_2h:.1f}°C) paired with {cheap_note} makes the next 2 hours an inexpensive time to measure how fast your rooms heat up. {reason_tag}",
                    "what_it_does": "Runs a controlled 2-hour heating boost to measure thermal mass response, then automatically restores your normal room target.",
                    "temp_impact_label": f"~+{est_rise:.1f}°C warm-up (to ~{live_t_in + est_rise:.1f}°C)",
                    "predicted_temp_delta_c": round(est_rise, 1),
                    "predicted_end_temp_c": round(live_t_in + est_rise, 1),
                    "cost_label": f"Est. ~{curr_sym}{est_cost_gbp:.2f} net",
                    "est_net_cost_gbp": round(est_cost_gbp, 2),
                    "window_label": "Next 2 Hours",
                    "action_kind": "button",
                    "action_key": "btn_run_step_test",
                    "action_label": "Run 2h Step Test",
                    "requires_confirm": True,
                    "stale_reason": reason_tag,
                }

    # 4. EMITTER TEST
    emitter_needed = can_emitter and (
        (last_emit_days is None and conf_pct < 75)
        or (last_emit_days is not None and last_emit_days >= 180 and has_drift)
    )
    if emitter_needed and len(next24) >= 2:
        oat_2h = (float(next24[0].get("temp_out") or 10.0) + float(next24[1].get("temp_out") or 10.0)) / 2.0
        pv_2h = (float(solcast_matrix.get(str(next24[0]["datetime"]), 0.0)) + float(solcast_matrix.get(str(next24[1]["datetime"]), 0.0))) / 2.0
        rate_2h = (imp_24[0] + imp_24[1]) / 2.0
        if oat_2h <= 12.0 and (rate_2h <= 18.0 or pv_2h >= 1.5):
            cop_35 = max(2.2, get_profile_cop(profile, oat_2h, 35.0) * space_cop_trim)
            est_th_2h = min(hp_max_kw * 2.0, max(2.0, (htc * max(4.0, live_t_in - oat_2h) / 1000.0) * 2.0))
            eff_rate_p = min(rate_2h, 10.0) if pv_2h >= 1.5 else rate_2h
            est_cost_gbp = max(0.0, ((est_th_2h / cop_35) * eff_rate_p) / 100.0)
            if est_cost_gbp <= 1.00:
                reason_tag = (
                    f"Last emitter test was {last_emit_days} days ago and model accuracy has drifted."
                    if last_emit_days is not None
                    else f"Model readiness is {conf_pct}% and no 35°C emitter test has been run yet."
                )
                cheap_note = f"solar support ({pv_2h:.1f} kW)" if pv_2h >= 1.5 else f"low tariff rate ({rate_2h:.1f}p/kWh)"
                return {
                    "available": True,
                    "test_type": "emitter",
                    "title": "Good Window for 2-Hour Emitter Calibration",
                    "why": f"Outdoor temperature ({oat_2h:.1f}°C) and {cheap_note} provide clean steady-state conditions to measure radiator / UFH heat output at 35°C flow. {reason_tag}",
                    "what_it_does": "Holds flow temperature steady at 35°C for 2 hours to calibrate emitter heat output, then automatically restores your original settings.",
                    "temp_impact_label": "Gentle indoor drift (~±0.4°C)",
                    "predicted_temp_delta_c": 0.0,
                    "predicted_end_temp_c": round(live_t_in, 1),
                    "cost_label": f"Est. ~{curr_sym}{est_cost_gbp:.2f} (2h run)",
                    "est_net_cost_gbp": round(est_cost_gbp, 2),
                    "window_label": "Next 2 Hours",
                    "action_kind": "button",
                    "action_key": "btn_run_emitter_test",
                    "action_label": "Run 2h Emitter Test",
                    "requires_confirm": True,
                    "stale_reason": reason_tag,
                }

    return {"available": False, "reason": "well_calibrated_or_no_ideal_window"}


async def async_complete_active_calibration_test(coordinator: GridIQCoordinator) -> None:
    """Finish whichever calibration test is currently active and restore pre-test settings."""
    cal = coordinator.storage.get_calibration_test()
    if not cal.get("active"):
        coordinator.controls["cal_test_active"] = False
        coordinator.cancel_calibration_deadline()
        return

    test_type = str(cal.get("test_type") or "decay")
    if test_type == "decay":
        await async_complete_decay_test(coordinator)
        return
    if test_type == "manual_pause":
        await _async_restore_calibration_hvac(
            coordinator,
            dict(cal),
            reason="Manual space-heating pause safety timer expired — restored original settings.",
        )
        return

    saved = dict(cal)
    coordinator.storage.record_calibration_test_date(test_type, dt_util.now().strftime("%Y-%m-%d"))
    await coordinator.storage.async_save()
    await _async_restore_calibration_hvac(
        coordinator,
        saved,
        reason=f"{test_type.title()} calibration test complete — restored original pre-test heating settings.",
    )


async def async_cancel_calibration_test(
    coordinator: GridIQCoordinator,
    reason: str = "cancelled",
    *,
    schedule_retry: bool = True,
) -> None:
    """Cancel an active calibration test immediately and restore saved pre-test heating settings."""
    cal = coordinator.storage.get_calibration_test()
    if not cal.get("active"):
        coordinator.controls["cal_test_active"] = False
        coordinator.cancel_calibration_deadline()
        return

    saved = dict(cal)
    test_type = str(saved.get("test_type") or "calibration")
    _LOGGER.info(
        "GridIQ cancelling active %s calibration test (%s) and restoring pre-test HVAC settings",
        test_type,
        reason,
    )
    await _async_restore_calibration_hvac(
        coordinator,
        saved,
        reason=f"{test_type.title()} test {reason} — restored original pre-test heating settings.",
        schedule_retry=schedule_retry,
    )


async def async_recover_calibration_test(coordinator: GridIQCoordinator) -> None:
    """Recover or finish a persisted thermal calibration test after an HA restart."""
    cal = coordinator.storage.get_calibration_test()
    if not cal.get("active"):
        coordinator.controls["cal_test_active"] = False
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    ends_at = parse_local_naive(cal.get("ends_at"))
    test_type = str(cal.get("test_type") or "decay")
    sun = coordinator.hass.states.get("sun.sun")

    if (
        ends_at is None
        or now >= ends_at
        or (test_type == "decay" and sun is not None and sun.state == "above_horizon")
    ):
        _LOGGER.info(
            "GridIQ startup recovery: %s calibration test deadline passed — completing and restoring heating",
            test_type,
        )
        await async_complete_active_calibration_test(coordinator)
        return

    remaining_sec = max(1.0, (ends_at - now).total_seconds())
    coordinator.controls["cal_test_active"] = True
    coordinator.schedule_calibration_deadline(remaining_sec)
    _LOGGER.info(
        "GridIQ startup recovery: re-armed %s calibration test restore timer (%.0f min remaining)",
        test_type,
        remaining_sec / 60.0,
    )
