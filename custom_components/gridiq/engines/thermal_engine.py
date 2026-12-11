"""Heat pump load prediction, Vaillant MPC flow control, and thermal calibration."""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_EBUSD_PREFIX,
    CONF_INDOOR_TEMP,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OUTDOOR_TEMP,
    CONF_WEATHER_ENTITY,
    DEFAULT_HEATPUMP_MODEL,
)
from .heatpump_profiles import (
    get_heatpump_profile,
    get_profile_cop,
    get_profile_eer,
)
from .helpers import (
    extract_solcast_matrix,
    get_offpeak_windows,
    is_dt_in_offpeak,
    parse_local_naive,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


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


async def async_predict_hp(coordinator: GridIQCoordinator) -> None:
    """Predict 24-hour heat pump electrical demand from weather & thermal envelope."""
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
    offpeak_windows = get_offpeak_windows(coordinator)
    profile = get_heatpump_profile(str(controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL)))

    htc = float(coordinator.storage.data.get("home_htc", controls.get("design_htc", 350.0)))
    tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
    gamma = float(coordinator.storage.data.get("solar_gain_gamma", 330.0))

    if profile.is_custom:
        hp_max_kw = float(controls.get("hp_max_output", profile.max_output_kw))
        min_comp_kw = float(controls.get("hp_min_elec", profile.min_elec_w)) / 1000.0
        standby_kw = float(controls.get("hp_standby_power", profile.standby_w)) / 1000.0
    else:
        hp_max_kw = float(controls.get("hp_max_output", profile.max_output_kw))
        min_comp_kw = profile.min_elec_w / 1000.0
        standby_kw = profile.standby_w / 1000.0

    c_wh = tau * htc

    t_offpeak = float(controls.get("target_temp_offpeak", 21.5))
    t_standard = float(controls.get("target_temp_day", 21.0))
    t_cooling = float(controls.get("target_temp_cooling", 23.0))
    flow_cooling = float(controls.get("target_flow_cooling", 15.0))
    room_mod = str(controls.get("hp_room_mod", "Active")).strip().title()
    curve = float(controls.get("hp_heating_curve", 0.40))
    summer_cutoff = float(controls.get("hp_summer_cutoff", 17.0))

    live_oat = coordinator.get_float(CONF_OUTDOOR_TEMP, 12.0)
    live_t_in = coordinator.get_float(CONF_INDOOR_TEMP, 21.0)
    solcast_matrix = extract_solcast_matrix(coordinator)

    now = dt_util.now().replace(tzinfo=None)
    today_str = now.strftime("%Y-%m-%d")
    midnight_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_hour_dt = now.replace(minute=0, second=0, microsecond=0)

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
        for i in range(24)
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

    last_temp = live_oat
    for slot in rolling:
        if slot["temp_out"] is None:
            slot["temp_out"] = last_temp
        else:
            last_temp = float(slot["temp_out"])

    # Check if DHW optimizer scheduled the Heat Pump today
    dhw_attrs = coordinator.data.get("dhw_result_attrs", {})
    dhw_hour = -1
    dhw_elec_kwh = 0.0
    dhw_dur_mins = 45.0
    if "Heat Pump" in str(dhw_attrs.get("winning_strategy", "")):
        t_str = str(dhw_attrs.get("target_start_time", ""))
        if ":" in t_str:
            dhw_hour = int(t_str.split(":")[0])
            dhw_elec_kwh = float(dhw_attrs.get("expected_elec_kwh", 0.0))
            dhw_dur_mins = float(dhw_attrs.get("expected_duration_mins", 45.0))

    sim_t_in = live_t_in
    for slot in rolling:
        temp_out = float(slot["temp_out"])
        cond = str(slot["condition"])
        dt_str = str(slot["datetime"])
        slot_dt = datetime.datetime.fromisoformat(dt_str)
        hr = slot_dt.hour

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
        coasting_t_in = t_asymp + (sim_t_in - t_asymp) * math.exp(-1.0 / tau)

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
            eff = get_profile_cop(profile, temp_out, hourly_flow)
            min_therm_kw = min_comp_kw * eff
            q_loss_w = htc * (coasting_t_in - temp_out)
            q_net_w = q_loss_w - free_heat_w

            if coasting_t_in < h_target:
                raw_wh = max(0.0, q_net_w) + c_wh * (h_target - coasting_t_in)
            else:
                dt_nom = max(1.0, base_flow - h_target)
                dt_act = max(0.0, flow_req - coasting_t_in)
                raw_wh = max(0.0, q_net_w * min(1.0, dt_act / dt_nom))

            delivered_wh = min(raw_wh, cap_wh)
            heat_kw = delivered_wh / 1000.0

            if heat_kw >= min_therm_kw:
                space_kwh = heat_kw / eff
            else:
                run_frac = min(1.0, max(0.35, heat_kw / max(0.1, min_therm_kw)))
                space_kwh = (run_frac * min_comp_kw) + ((1.0 - run_frac) * standby_kw)
                delivered_wh = run_frac * min_therm_kw * 1000.0
                heat_kw = delivered_wh / 1000.0

            sim_t_in = coasting_t_in + ((delivered_wh + free_heat_w - q_loss_w) / c_wh)
        elif profile.supports_cooling and coasting_t_in > t_cooling:
            mode = "cooling"
            hourly_flow = flow_cooling
            removed_wh = min(c_wh * (coasting_t_in - t_cooling), cap_wh)
            heat_kw = removed_wh / 1000.0
            sim_t_in = coasting_t_in - (removed_wh / c_wh)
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

        elec_kwh = space_kwh + (dhw_elec_kwh if hr == dhw_hour else 0.0)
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
    coordinator.data["predicted_hp_attrs"] = {
        "last_recalculated": now.isoformat(),
        "heatpump_model": profile.name,
        "refrigerant": profile.refrigerant,
        "cop_a7_w35": round(get_profile_cop(profile, 7.0, 35.0), 2),
        "today_peak_kwh": round(peak_kwh, 1),
        "today_offpeak_kwh": round(offpeak_kwh, 1),
        "hourly_data": timeline,
    }


async def async_run_mpc(coordinator: GridIQCoordinator) -> None:
    """15-minute Vaillant eBUS/MQTT weather-compensation flow controller."""
    controls = coordinator.controls
    t_offpeak = float(controls.get("target_temp_offpeak", 21.5))
    t_day = float(controls.get("target_temp_day", 21.0))

    now = dt_util.now().replace(tzinfo=None)
    is_native_offpeak = is_dt_in_offpeak(now, get_offpeak_windows(coordinator))
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_offpeak = is_native_offpeak or coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_offpeak = is_native_offpeak

    t_target = t_offpeak if is_offpeak else t_day
    active_mode = "Off-Peak Boost" if is_offpeak else "Standard Rate"
    coordinator.data["active_target_temp"] = t_target
    coordinator.data["active_target_attrs"] = {"active_mode": active_mode}

    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/")
    if not coordinator.hass.services.has_service("mqtt", "publish"):
        return

    if not controls.get("mpc_master_switch", False):
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/bai/SetModeOverride", "payload": "auto"},
            blocking=True,
        )
        return

    t_in = coordinator.get_float(CONF_INDOOR_TEMP, 21.0)
    t_out = coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0)
    htc = float(coordinator.storage.data.get("home_htc", 350.0))
    k_emit = 800.0

    heat_loss_w = htc * (t_target - t_out)
    error_w = (t_target - t_in) * 500.0
    req_w = max(0.0, heat_loss_w + error_w)

    if req_w > 0:
        flow = max(20.0, min(round(t_in + (req_w / k_emit) + 2.5, 1), 45.0))
        payload = str(flow)
    else:
        payload = "15.0"

    await coordinator.hass.services.async_call(
        "mqtt",
        "publish",
        {"topic": f"{prefix}/bai/FlowTempDesired/set", "payload": payload},
        blocking=True,
    )


async def async_begin_decay_test(
    coordinator: GridIQCoordinator, immediate: bool = False
) -> None:
    """Arm or immediately begin overnight thermal decay test."""
    sun = coordinator.hass.states.get("sun.sun")
    if not immediate and sun and sun.state != "below_horizon":
        coordinator.controls["decay_cal_armed"] = True
        return

    coordinator.controls["decay_cal_armed"] = False
    coordinator.controls["cal_test_active"] = True
    now = dt_util.now().replace(tzinfo=None)
    coordinator.storage.data["decay_snapshot"] = {
        "start_time": now.isoformat(),
        "start_in": coordinator.get_float(CONF_INDOOR_TEMP, 21.0),
        "start_out": coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0),
    }
    await coordinator.storage.async_save()

    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/")
    if coordinator.hass.services.has_service("mqtt", "publish"):
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/720/Hc1DayTemp/set", "payload": "5.0"},
            blocking=True,
        )


async def async_complete_decay_test(coordinator: GridIQCoordinator) -> None:
    """Complete decay test at sunrise, solve for Tau, and save rolling average."""
    coordinator.controls["cal_test_active"] = False
    snap = coordinator.storage.data.get("decay_snapshot")
    if not isinstance(snap, dict):
        return

    now = dt_util.now().replace(tzinfo=None)
    start_dt = parse_local_naive(snap.get("start_time")) or (
        now - datetime.timedelta(hours=6)
    )
    start_in = float(snap.get("start_in", 21.0))
    start_out = float(snap.get("start_out", 10.0))
    end_in = coordinator.get_float(CONF_INDOOR_TEMP, 18.0)
    end_out = coordinator.get_float(CONF_OUTDOOR_TEMP, 8.0)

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
    await coordinator.storage.async_save()


async def async_step_response_test(coordinator: GridIQCoordinator) -> None:
    """Force heating boost to measure building thermal mass step response."""
    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/")
    if coordinator.hass.services.has_service("mqtt", "publish"):
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/720/Hc1ManualOPMode/set", "payload": "manual"},
            blocking=True,
        )
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/720/Hc1DayTemp/set", "payload": "30.0"},
            blocking=True,
        )


async def async_emitter_test(coordinator: GridIQCoordinator) -> None:
    """Hold 35C flow temperature to calibrate emitter output coefficient."""
    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/")
    if coordinator.hass.services.has_service("mqtt", "publish"):
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/bai/SetModeOverride", "payload": "manual"},
            blocking=True,
        )
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/bai/FlowTempDesired/set", "payload": "35.0"},
            blocking=True,
        )
