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
)
from .helpers import extract_solcast_matrix, parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


def _bilinear_interp(
    table: dict[float, dict[float, float]],
    x_keys: list[float],
    y_keys: list[float],
    x: float,
    y: float,
) -> float:
    x = max(x_keys[0], min(x, x_keys[-1]))
    y = max(y_keys[0], min(y, y_keys[-1]))

    x1 = next((k for k in reversed(x_keys) if k <= x), x_keys[0])
    x2 = next((k for k in x_keys if k >= x), x_keys[-1])
    y1 = next((k for k in reversed(y_keys) if k <= y), y_keys[0])
    y2 = next((k for k in y_keys if k >= y), y_keys[-1])

    def lerp(v: float, v1: float, v2: float, out1: float, out2: float) -> float:
        return out1 if v1 == v2 else out1 + (v - v1) * (out2 - out1) / (v2 - v1)

    q1 = lerp(y, y1, y2, table[x1][y1], table[x1][y2])
    q2 = lerp(y, y1, y2, table[x2][y1], table[x2][y2])
    return lerp(x, x1, x2, q1, q2)


def get_vaillant_cop(oat: float, flow: float) -> float:
    """Interpolate heating COP for an air-to-water heat pump."""
    cop_data = {
        -7.0: {25.0: 3.4, 30.0: 3.1, 35.0: 2.9, 40.0: 2.5, 45.0: 2.2, 50.0: 1.9, 55.0: 1.7, 60.0: 1.5},
        -2.0: {25.0: 4.1, 30.0: 3.7, 35.0: 3.4, 40.0: 3.0, 45.0: 2.6, 50.0: 2.2, 55.0: 1.9, 60.0: 1.7},
        2.0: {25.0: 5.0, 30.0: 4.5, 35.0: 4.1, 40.0: 3.5, 45.0: 3.0, 50.0: 2.6, 55.0: 2.3, 60.0: 2.0},
        7.0: {25.0: 6.0, 30.0: 5.3, 35.0: 4.8, 40.0: 4.1, 45.0: 3.5, 50.0: 3.0, 55.0: 2.6, 60.0: 2.3},
        12.0: {25.0: 7.5, 30.0: 6.8, 35.0: 6.2, 40.0: 5.1, 45.0: 4.3, 50.0: 3.7, 55.0: 3.2, 60.0: 2.8},
        17.0: {25.0: 8.5, 30.0: 7.8, 35.0: 7.0, 40.0: 5.9, 45.0: 5.1, 50.0: 4.4, 55.0: 3.8, 60.0: 3.3},
    }
    return _bilinear_interp(
        cop_data,
        [-7.0, -2.0, 2.0, 7.0, 12.0, 17.0],
        [25.0, 30.0, 35.0, 40.0, 45.0, 50.0, 55.0, 60.0],
        oat,
        flow,
    )


def get_vaillant_eer(oat: float, flow: float) -> float:
    """Interpolate cooling EER for an air-to-water heat pump."""
    eer_data = {
        20.0: {7.0: 3.5, 15.0: 4.8, 18.0: 5.2},
        25.0: {7.0: 3.1, 15.0: 4.3, 18.0: 4.7},
        30.0: {7.0: 2.8, 15.0: 3.8, 18.0: 4.2},
        35.0: {7.0: 2.4, 15.0: 3.2, 18.0: 3.6},
    }
    return _bilinear_interp(eer_data, [20.0, 25.0, 30.0, 35.0], [7.0, 15.0, 18.0], oat, flow)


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
    htc = float(coordinator.storage.data.get("home_htc", controls.get("design_htc", 350.0)))
    tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
    gamma = float(coordinator.storage.data.get("solar_gain_gamma", 330.0))
    hp_max_kw = float(controls.get("hp_max_output", 7.0))
    c_wh = tau * htc

    t_offpeak = float(controls.get("target_temp_offpeak", 21.5))
    t_standard = float(controls.get("target_temp_day", 21.0))
    t_cooling = float(controls.get("target_temp_cooling", 23.0))
    flow_cooling = float(controls.get("target_flow_cooling", 15.0))
    room_mod = str(controls.get("hp_room_mod", "Active")).strip().title()
    curve = float(controls.get("hp_heating_curve", 0.40))
    standby_kw = float(controls.get("hp_standby_power", 30.0)) / 1000.0
    min_comp_kw = float(controls.get("hp_min_elec", 350.0)) / 1000.0
    summer_cutoff = float(controls.get("hp_summer_cutoff", 17.0))

    live_oat = coordinator.get_float(CONF_OUTDOOR_TEMP, 12.0)
    live_t_in = coordinator.get_float(CONF_INDOOR_TEMP, 21.0)
    solcast_matrix = extract_solcast_matrix(coordinator)

    now = dt_util.now().replace(tzinfo=None)
    midnight_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_hour_dt = now.replace(minute=0, second=0, microsecond=0)

    # Preserve earlier hours of today from previous prediction runs
    master_cache: dict[str, dict[str, Any]] = {}
    for row in coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", []):
        dt_obj = parse_local_naive(row.get("datetime"))
        if dt_obj and dt_obj >= midnight_today:
            master_cache[row["datetime"]] = dict(row)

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
        hr = datetime.datetime.fromisoformat(dt_str).hour

        if hr in (23, 5):
            h_target = (t_standard + t_offpeak) / 2.0
        elif 0 <= hr < 5:
            h_target = t_offpeak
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
            eff = get_vaillant_cop(temp_out, hourly_flow)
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
        elif coasting_t_in > t_cooling:
            mode = "cooling"
            hourly_flow = flow_cooling
            removed_wh = min(c_wh * (coasting_t_in - t_cooling), cap_wh)
            heat_kw = removed_wh / 1000.0
            sim_t_in = coasting_t_in - (removed_wh / c_wh)
            eff = get_vaillant_eer(temp_out, hourly_flow) if heat_kw > 0 else 0.0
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
    tot_kwh = 0.0
    offpeak_kwh = 0.0
    peak_kwh = 0.0

    for row in timeline:
        dt_obj = datetime.datetime.fromisoformat(row["datetime"])
        if dt_obj.date() == now.date():
            kwh = float(row["elec_demand_kwh"])
            tot_kwh += kwh
            if dt_obj.hour in (23, 5):
                offpeak_kwh += kwh / 2.0
                peak_kwh += kwh / 2.0
            elif 0 <= dt_obj.hour < 5:
                offpeak_kwh += kwh
            else:
                peak_kwh += kwh

    coordinator.data["predicted_hp_kwh"] = round(tot_kwh, 1)
    coordinator.data["predicted_hp_offpeak_kwh"] = round(offpeak_kwh, 1)
    coordinator.data["predicted_hp_peak_kwh"] = round(peak_kwh, 1)
    coordinator.data["predicted_hp_attrs"] = {
        "last_recalculated": now.isoformat(),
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
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_offpeak = coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_offpeak = 0 <= now.hour < 5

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
