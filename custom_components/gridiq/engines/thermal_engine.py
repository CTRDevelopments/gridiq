"""Heat pump load prediction, hardware-agnostic MPC control, and thermal calibration."""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import (
    HeatPumpCapabilities,
    HeatPumpIntent,
    HeatPumpIntentType,
    HeatPumpTelemetry,
)
from ..adapters.registry import resolve_heatpump_adapter
from ..const import (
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
        coordinator.get_entity_id(CONF_HP_THERMAL_POWER)
        and telemetry.thermal_output_kw is not None
    )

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
    }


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

    t_offpeak = float(controls.get("target_temp_offpeak", 21.5))
    t_standard = float(controls.get("target_temp_day", 21.0))
    t_cooling = float(controls.get("target_temp_cooling", 23.0))
    flow_cooling = float(controls.get("target_flow_cooling", 15.0))
    room_mod = (
        str(controls.get("hp_room_mod", "Active")).strip().title()
        if caps.supports_room_modulation_select
        else "Active"
    )
    curve = float(controls.get("hp_heating_curve", 0.40))
    summer_cutoff = float(controls.get("hp_summer_cutoff", 17.0))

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

    # Anchor current hour to measured outdoor temp sensor when available
    if telemetry.outdoor_temp_c is not None and rolling:
        rolling[0]["temp_out"] = telemetry.outdoor_temp_c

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
            # Anchor current hour COP lookup to measured flow temp when available & active
            if (
                is_current_hour
                and telemetry.flow_temp_c is not None
                and (telemetry.elec_power_kw >= 0.12 or telemetry.flow_temp_c > live_t_in + 2.0)
            ):
                hourly_flow = max(20.0, min(60.0, round(telemetry.flow_temp_c, 1)))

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
        elif cooling_active and coasting_t_in > t_cooling:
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
    coordinator.data["predicted_hp_attrs"] = {
        "last_recalculated": now.isoformat(),
        "heatpump_backend": adapter.adapter_id,
        "heatpump_adapter_name": adapter.display_name,
        "heatpump_capabilities": caps.to_dict(),
        "heatpump_model": profile.name,
        "profile_is_custom": profile.is_custom,
        "rated_output_kw": round(hp_max_kw, 1),
        "min_elec_w": round(min_comp_kw * 1000.0),
        "refrigerant": profile.refrigerant,
        "cop_a7_w35": round(get_profile_cop(profile, 7.0, 35.0), 2),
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
        "live_dhw_temp_c": telemetry.dhw_temp_c,
        "operating_mode": telemetry.operating_mode.value,
        "sensor_fidelity": fidelity,
        "today_peak_kwh": round(peak_kwh, 1),
        "today_offpeak_kwh": round(offpeak_kwh, 1),
        "hourly_data": timeline,
    }


async def async_run_mpc(coordinator: GridIQCoordinator) -> None:
    """15-minute hardware-agnostic MPC flow / room temperature controller."""
    controls = coordinator.controls
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    fidelity = _build_sensor_fidelity(coordinator, telemetry)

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

    target_attrs: dict[str, Any] = {
        "active_mode": active_mode,
        "heatpump_backend": adapter.adapter_id,
        "heatpump_adapter_name": adapter.display_name,
        "heatpump_capabilities": caps.to_dict(),
        "live_elec_kw": telemetry.elec_power_kw,
        "live_thermal_kw": telemetry.thermal_output_kw,
        "live_cop": telemetry.live_cop,
        "live_flow_temp_c": telemetry.flow_temp_c,
        "operating_mode": telemetry.operating_mode.value,
        "sensor_fidelity": fidelity,
    }
    coordinator.data["active_target_temp"] = t_target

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

    if not controls.get("mpc_master_switch", False):
        if caps.supports_flow_temp_control:
            outcome = await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.RESUME_AUTO,
                    target_temp_c=t_target,
                    reason="MPC disabled — heat pump running in automatic mode.",
                ),
            )
            target_attrs["hardware_applied"] = outcome.applied
            target_attrs["decision_reason_code"] = outcome.reason_code
            target_attrs["decision_summary"] = outcome.decision_summary
        else:
            target_attrs["hardware_applied"] = True
            target_attrs["decision_reason_code"] = "mpc_disabled"
            target_attrs["decision_summary"] = "MPC control paused — native thermostat active."
        coordinator.data["active_target_attrs"] = target_attrs
        return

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
    k_emit = 800.0

    if caps.supports_flow_temp_control:
        heat_loss_w = htc * (t_target - t_out)
        error_w = (t_target - t_in) * 500.0
        req_w = max(0.0, heat_loss_w + error_w)

        flow = (
            max(20.0, min(round(t_in + (req_w / k_emit) + 2.5, 1), 45.0))
            if req_w > 0
            else 15.0
        )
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


async def async_begin_decay_test(
    coordinator: GridIQCoordinator, immediate: bool = False
) -> None:
    """Arm or immediately begin overnight thermal decay test."""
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

    sun = coordinator.hass.states.get("sun.sun")
    if not immediate and sun and sun.state != "below_horizon":
        coordinator.controls["decay_cal_armed"] = True
        return

    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    coordinator.controls["decay_cal_armed"] = False
    coordinator.controls["cal_test_active"] = True
    now = dt_util.now().replace(tzinfo=None)
    coordinator.storage.data["decay_snapshot"] = {
        "start_time": now.isoformat(),
        "start_in": (
            telemetry.indoor_temp_c
            if telemetry.indoor_temp_c is not None
            else coordinator.get_float(CONF_INDOOR_TEMP, 21.0)
        ),
        "start_out": (
            telemetry.outdoor_temp_c
            if telemetry.outdoor_temp_c is not None
            else coordinator.get_float(CONF_OUTDOOR_TEMP, 10.0)
        ),
    }
    await coordinator.storage.async_save()

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.PAUSE_HEATING,
            target_temp_c=5.0,
            reason="Overnight Decay Test started — heating paused until sunrise.",
        ),
    )


async def async_complete_decay_test(coordinator: GridIQCoordinator) -> None:
    """Complete decay test at sunrise, solve for Tau, restore heating, and save average."""
    coordinator.controls["cal_test_active"] = False
    snap = coordinator.storage.data.get("decay_snapshot")
    if not isinstance(snap, dict):
        return

    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)

    now = dt_util.now().replace(tzinfo=None)
    start_dt = parse_local_naive(snap.get("start_time")) or (
        now - datetime.timedelta(hours=6)
    )
    start_in = float(snap.get("start_in", 21.0))
    start_out = float(snap.get("start_out", 10.0))
    end_in = (
        telemetry.indoor_temp_c
        if telemetry.indoor_temp_c is not None
        else coordinator.get_float(CONF_INDOOR_TEMP, 18.0)
    )
    end_out = (
        telemetry.outdoor_temp_c
        if telemetry.outdoor_temp_c is not None
        else coordinator.get_float(CONF_OUTDOOR_TEMP, 8.0)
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
    await coordinator.storage.async_save()

    # Restore normal room setpoint / automatic heating at sunrise
    day_target = float(coordinator.controls.get("target_temp_day", 21.0))
    if not caps.is_advisory_only:
        if caps.supports_room_temp_control:
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.SET_ROOM_TEMP,
                    target_temp_c=day_target,
                    reason="Decay Test complete — restored normal daytime target.",
                ),
            )
        if caps.supports_flow_temp_control:
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.RESUME_AUTO,
                    target_temp_c=day_target,
                    reason="Decay Test complete — returned flow control to automatic.",
                ),
            )


async def async_step_response_test(coordinator: GridIQCoordinator) -> None:
    """Force heating boost to measure building thermal mass step response."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not caps.supports_room_temp_control:
        _LOGGER.info(
            "GridIQ Step Test skipped — active heat pump adapter '%s' lacks room temperature control",
            adapter.adapter_id,
        )
        return

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.SET_ROOM_TEMP,
            target_temp_c=30.0,
            modulation_mode="manual",
            reason="Step Response calibration test — heating boost active.",
        ),
    )


async def async_emitter_test(coordinator: GridIQCoordinator) -> None:
    """Hold 35C flow temperature to calibrate emitter output coefficient."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    if caps.is_advisory_only or not caps.supports_flow_temp_control:
        _LOGGER.info(
            "GridIQ Emitter Test skipped — active heat pump adapter '%s' lacks direct flow control",
            adapter.adapter_id,
        )
        return

    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.SET_FLOW_TEMP,
            target_temp_c=35.0,
            modulation_mode="manual",
            reason="Emitter calibration test — holding 35.0°C flow temperature.",
        ),
    )
