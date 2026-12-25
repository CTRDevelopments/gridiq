"""Passive Online Thermal Learner, Rolling SPF Tracker & Accuracy Ledger (v0.8.0-beta.53).

Pure-Python online physics estimation (<1 ms per cycle, zero heavy ML dependencies) that works
passively whether GridIQ controls the heat pump or the user stays on their OEM controller:
- Learns HTC (W/°C), thermal time constant tau (h), solar gain gamma, emitter constant k_emit (W/°C),
  and emitter deadtime (min) in isolated physical operating windows.
- Enforces a 5.0 °C minimum indoor-outdoor ΔT gate before updating HTC/tau.
- Applies energy-balance validation (rejects COP < 0.8 or > 8.0, defrost reversals, stale reads)
  before updating either Rolling SPF (Today / 7-Day / 30-Day / Seasonal) or building physics.
- Disturbance guards automatically pause learning during Open Window drops, DHW/Defrost runs,
  and Wood-Burner / Auxiliary Heat events.
- Tracks 48-hour Forecast-vs-Actual indoor temp & kWh accuracy (1h / 4h / 8h MAE).
- Supports optional 14-day HA recorder history bootstrap and one-click Reset.
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import HeatPumpOperatingMode, HeatPumpTelemetry
from ..const import (
    CONF_HOME_FLOOR_AREA_M2,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_PV_POWER,
    CONF_SOLCAST_TODAY,
    DEFAULT_DESIGN_HTC,
    THERMAL_COP_MAX_VALID,
    THERMAL_COP_MIN_VALID,
    THERMAL_MIN_DELTA_T_C,
)
from .heatpump_profiles import HeatPumpProfile, get_profile_cop
from .helpers import extract_solcast_matrix, parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_HTC_MIN, _HTC_MAX = 40.0, 800.0
_TAU_MIN, _TAU_MAX = 4.0, 120.0
_GAMMA_MIN, _GAMMA_MAX = 50.0, 1200.0
_KEMIT_MIN, _KEMIT_MAX = 150.0, 3000.0
_DEADTIME_MIN, _DEADTIME_MAX = 5.0, 120.0


def get_thermal_learning_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return mutable persistent thermal learning state dict."""
    tl = coordinator.storage.data.setdefault("thermal_learning", {})
    tl.setdefault("enabled", True)
    tl.setdefault("k_emit_w_k", 800.0)
    tl.setdefault("emitter_deadtime_min", 30.0)
    tl.setdefault("htc_samples", 0)
    tl.setdefault("tau_samples", 0)
    tl.setdefault("gamma_samples", 0)
    tl.setdefault("k_emit_samples", 0)
    tl.setdefault("deadtime_samples", 0)
    tl.setdefault("last_status", "Waiting for first thermal samples")
    tl.setdefault("disturbance_reason", "")
    tl.setdefault("disturbance_until_iso", None)
    tl.setdefault("idle_start_iso", None)
    tl.setdefault("idle_start_t_in", None)
    tl.setdefault("idle_out_temps", [])
    tl.setdefault("cold_start_iso", None)
    tl.setdefault("cold_start_t_in", None)
    tl.setdefault("cold_start_trough_t_in", None)
    tl.setdefault("last_t_in", None)
    tl.setdefault("last_flow_temp", None)
    tl.setdefault("last_elec_kw", None)
    tl.setdefault("last_sample_iso", None)
    tl.setdefault("bootstrapped_at_iso", None)
    tl.setdefault("spf_daily", {})
    tl.setdefault("calibration_history", [])
    return tl


def _blend_alpha(sample_count: int) -> float:
    """Faster blending for first 10 clean samples (0.15), tapering to 0.05 once mature."""
    return 0.15 if sample_count < 10 else 0.05


def validate_energy_balance(
    *,
    elec_kw: float,
    thermal_kw: float | None,
    flow_temp_c: float | None,
    return_temp_c: float | None = None,
    operating_mode: HeatPumpOperatingMode,
    profile: HeatPumpProfile,
    outdoor_temp_c: float,
    prev_flow_temp_c: float | None = None,
) -> tuple[bool, str, float, float | None]:
    """Validate live heat pump energy balance before updating SPF or building physics.

    Returns (is_valid, reason_code, effective_thermal_kw, effective_cop).
    """
    if elec_kw < 0.0:
        return False, "negative_elec_power", 0.0, None
    if operating_mode == HeatPumpOperatingMode.DEFROST:
        return False, "defrost_active", 0.0, None
    if (
        flow_temp_c is not None
        and return_temp_c is not None
        and elec_kw >= 0.20
        and flow_temp_c < (return_temp_c - 0.5)
    ):
        return False, "flow_below_return_defrost", 0.0, None
    if (
        prev_flow_temp_c is not None
        and flow_temp_c is not None
        and elec_kw >= 0.35
        and (prev_flow_temp_c - flow_temp_c) >= 4.0
    ):
        return False, "sudden_flow_drop_defrost", 0.0, None

    if elec_kw < 0.08:
        return True, "standby", 0.0, None

    if thermal_kw is not None and thermal_kw > 0.0:
        cop = thermal_kw / max(0.05, elec_kw)
        if cop < THERMAL_COP_MIN_VALID or cop > THERMAL_COP_MAX_VALID:
            return False, f"implausible_cop_{cop:.2f}", 0.0, None
        if thermal_kw > max(5.0, float(profile.max_output_kw) * 1.45):
            return False, "thermal_exceeds_rated_max", 0.0, None
        return True, "measured_heat_meter", round(float(thermal_kw), 3), round(float(cop), 2)

    eff_flow = float(flow_temp_c) if flow_temp_c is not None else 35.0
    model_cop = float(get_profile_cop(profile, outdoor_temp_c, eff_flow))
    if model_cop < THERMAL_COP_MIN_VALID or model_cop > THERMAL_COP_MAX_VALID:
        return False, "invalid_model_cop", 0.0, None
    est_therm = elec_kw * model_cop
    return True, "estimated_en14511_cop", round(est_therm, 3), round(model_cop, 2)


def compute_insulation_rating(htc_w_k: float, floor_area_m2: float | None) -> dict[str, Any] | None:
    """Translate raw HTC (W/°C) + floor area (m²) into a plain-English A–G insulation grade."""
    if floor_area_m2 is None or floor_area_m2 <= 10.0:
        return None
    specific_loss = float(htc_w_k) / float(floor_area_m2)
    if specific_loss <= 0.85:
        grade, desc = "A", "Passivhaus / Very High Insulation"
    elif specific_loss <= 1.25:
        grade, desc = "B", "Well Insulated Modern Home"
    elif specific_loss <= 1.70:
        grade, desc = "C", "Good Insulation"
    elif specific_loss <= 2.25:
        grade, desc = "D", "Average UK Insulation"
    elif specific_loss <= 2.90:
        grade, desc = "E", "Below Average Insulation"
    elif specific_loss <= 3.70:
        grade, desc = "F", "Poor Insulation (High Heat Loss)"
    else:
        grade, desc = "G", "Very High Heat Loss"
    return {
        "grade": grade,
        "label": desc,
        "w_per_m2_k": round(specific_loss, 2),
        "floor_area_m2": round(float(floor_area_m2), 0),
    }


def compute_spf_summary(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Compute Today, 7-Day, 30-Day & Seasonal SPF (Overall, Space Heating & DHW split)."""
    now_dt = (now or dt_util.now()).replace(tzinfo=None)
    today_d = now_dt.date()
    tl = get_thermal_learning_state(coordinator)
    daily: dict[str, Any] = tl.get("spf_daily") or {}

    def _agg(max_days: int | None) -> dict[str, Any]:
        e_tot = t_tot = e_sp = t_sp = e_dhw = t_dhw = 0.0
        v_cnt = r_cnt = 0
        for d_str, row in daily.items():
            if not isinstance(row, dict):
                continue
            try:
                d_obj = datetime.date.fromisoformat(d_str)
            except ValueError:
                continue
            age = (today_d - d_obj).days
            if age < 0 or (max_days is not None and age >= max_days):
                continue
            e_tot += float(row.get("elec_kwh") or 0.0)
            t_tot += float(row.get("therm_kwh") or 0.0)
            e_sp += float(row.get("space_elec_kwh") or 0.0)
            t_sp += float(row.get("space_therm_kwh") or 0.0)
            e_dhw += float(row.get("dhw_elec_kwh") or 0.0)
            t_dhw += float(row.get("dhw_therm_kwh") or 0.0)
            v_cnt += int(row.get("valid_samples") or 0)
            r_cnt += int(row.get("rejected_samples") or 0)
        return {
            "spf": round(t_tot / e_tot, 2) if e_tot >= 0.05 else None,
            "space_spf": round(t_sp / e_sp, 2) if e_sp >= 0.05 else None,
            "dhw_spf": round(t_dhw / e_dhw, 2) if e_dhw >= 0.05 else None,
            "elec_kwh": round(e_tot, 2),
            "therm_kwh": round(t_tot, 2),
            "valid_samples": v_cnt,
            "rejected_samples": r_cnt,
        }

    return {
        "today": _agg(1),
        "days_7": _agg(7),
        "days_30": _agg(30),
        "seasonal": _agg(None),
    }


def _estimate_solar_wm2(coordinator: GridIQCoordinator, now_dt: datetime.datetime) -> float:
    """Estimate current solar irradiance (W/m²) from Solcast matrix or live PV power proxy."""
    sm = extract_solcast_matrix(coordinator, CONF_SOLCAST_TODAY)
    hr_iso = now_dt.replace(minute=0, second=0, microsecond=0).isoformat()
    if hr_iso in sm:
        return max(0.0, float(sm[hr_iso]) * 140.0)
    pv_kw = max(0.0, coordinator.get_power_kw(CONF_PV_POWER, 0.0))
    return pv_kw * 140.0


def update_passive_thermal_learner(
    coordinator: GridIQCoordinator,
    telemetry: HeatPumpTelemetry,
    profile: HeatPumpProfile,
    *,
    outdoor_temp_c: float | None = None,
    indoor_temp_c: float | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Run one passive background thermal learning + SPF validation tick (<1 ms, OEM-controller safe)."""
    now_dt = (now or dt_util.now()).replace(tzinfo=None, microsecond=0)
    today_str = now_dt.strftime("%Y-%m-%d")
    tl = get_thermal_learning_state(coordinator)

    t_in = (
        float(indoor_temp_c)
        if indoor_temp_c is not None
        else (
            telemetry.indoor_temp_c
            if telemetry.indoor_temp_c is not None
            else coordinator.get_float_or_none(CONF_INDOOR_TEMP)
        )
    )
    t_out = (
        float(outdoor_temp_c)
        if outdoor_temp_c is not None
        else (
            telemetry.outdoor_temp_c
            if telemetry.outdoor_temp_c is not None
            else coordinator.get_float_or_none(CONF_OUTDOOR_TEMP)
        )
    )
    elec_kw = max(0.0, float(telemetry.elec_power_kw or 0.0))
    prev_iso = parse_local_naive(tl.get("last_sample_iso"))
    dt_hrs = 0.0
    if prev_iso is not None:
        raw_dt = (now_dt - prev_iso).total_seconds() / 3600.0
        if 0.02 <= raw_dt <= 1.5:
            dt_hrs = raw_dt

    eff_oat = t_out if t_out is not None else 10.0
    is_valid, val_reason, eff_therm_kw, eff_cop = validate_energy_balance(
        elec_kw=elec_kw,
        thermal_kw=telemetry.thermal_output_kw,
        flow_temp_c=telemetry.flow_temp_c,
        return_temp_c=getattr(telemetry, "return_temp_c", None),
        operating_mode=telemetry.operating_mode,
        profile=profile,
        outdoor_temp_c=eff_oat,
        prev_flow_temp_c=tl.get("last_flow_temp"),
    )

    daily = tl.setdefault("spf_daily", {})
    d_row = daily.setdefault(
        today_str,
        {
            "elec_kwh": 0.0,
            "therm_kwh": 0.0,
            "space_elec_kwh": 0.0,
            "space_therm_kwh": 0.0,
            "dhw_elec_kwh": 0.0,
            "dhw_therm_kwh": 0.0,
            "valid_samples": 0,
            "rejected_samples": 0,
        },
    )
    if dt_hrs > 0.0 and elec_kw >= 0.08:
        if is_valid and eff_therm_kw > 0.0:
            de = elec_kw * dt_hrs
            dth = eff_therm_kw * dt_hrs
            d_row["elec_kwh"] = round(float(d_row.get("elec_kwh", 0.0)) + de, 4)
            d_row["therm_kwh"] = round(float(d_row.get("therm_kwh", 0.0)) + dth, 4)
            if telemetry.operating_mode == HeatPumpOperatingMode.DHW:
                d_row["dhw_elec_kwh"] = round(float(d_row.get("dhw_elec_kwh", 0.0)) + de, 4)
                d_row["dhw_therm_kwh"] = round(float(d_row.get("dhw_therm_kwh", 0.0)) + dth, 4)
            else:
                d_row["space_elec_kwh"] = round(float(d_row.get("space_elec_kwh", 0.0)) + de, 4)
                d_row["space_therm_kwh"] = round(float(d_row.get("space_therm_kwh", 0.0)) + dth, 4)
            d_row["valid_samples"] = int(d_row.get("valid_samples", 0)) + 1
        elif not is_valid:
            d_row["rejected_samples"] = int(d_row.get("rejected_samples", 0)) + 1

    if len(daily) > 365:
        for old_k in sorted(daily.keys())[:-365]:
            daily.pop(old_k, None)

    prev_t_in = tl.get("last_t_in")
    tl["last_flow_temp"] = telemetry.flow_temp_c
    tl["last_elec_kw"] = round(elec_kw, 3)
    tl["last_sample_iso"] = now_dt.isoformat()
    if t_in is not None:
        tl["last_t_in"] = round(t_in, 3)

    if not tl.get("enabled", True):
        tl["last_status"] = "Paused by user"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    if t_in is None or t_out is None:
        tl["last_status"] = "Waiting for indoor & outdoor temperature sensors"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    solar_wm2 = _estimate_solar_wm2(coordinator, now_dt)
    dist_until = parse_local_naive(tl.get("disturbance_until_iso"))

    if telemetry.operating_mode in (HeatPumpOperatingMode.DHW, HeatPumpOperatingMode.DEFROST) or (
        not is_valid and "defrost" in val_reason
    ):
        tl["disturbance_reason"] = "DHW / Defrost cycle active"
        tl["disturbance_until_iso"] = (now_dt + datetime.timedelta(minutes=15)).isoformat()
        tl["idle_start_iso"] = None
        tl["cold_start_iso"] = None
        tl["last_status"] = "Paused (DHW / Defrost active)"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    if prev_t_in is not None and dt_hrs >= 0.05:
        rate_c_per_hr = (t_in - float(prev_t_in)) / dt_hrs
        cur_tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
        expected_cool_rate = max(0.15, max(0.0, t_in - t_out) / cur_tau)
        if rate_c_per_hr < -0.80 or (rate_c_per_hr < -0.35 and abs(rate_c_per_hr) > (expected_cool_rate * 3.0)):
            tl["disturbance_reason"] = f"Open window / rapid cooling ({rate_c_per_hr:.2f} °C/h)"
            tl["disturbance_until_iso"] = (now_dt + datetime.timedelta(minutes=45)).isoformat()
            tl["idle_start_iso"] = None
            tl["cold_start_iso"] = None
            tl["last_status"] = "Paused (Open Window detected)"
            return get_thermal_learner_payload(coordinator, now=now_dt)

        if elec_kw < 0.12 and solar_wm2 < 120.0 and rate_c_per_hr >= 0.30:
            tl["disturbance_reason"] = f"Unmetered aux heat / wood burner (+{rate_c_per_hr:.2f} °C/h while HP idle)"
            tl["disturbance_until_iso"] = (now_dt + datetime.timedelta(minutes=45)).isoformat()
            tl["idle_start_iso"] = None
            tl["cold_start_iso"] = None
            tl["last_status"] = "Paused (Aux Heat / Wood Burner detected)"
            return get_thermal_learner_payload(coordinator, now=now_dt)

    if dist_until is not None and now_dt < dist_until:
        tl["last_status"] = f"Settling after {tl.get('disturbance_reason') or 'disturbance'}"
        return get_thermal_learner_payload(coordinator, now=now_dt)
    tl["disturbance_reason"] = ""
    tl["disturbance_until_iso"] = None

    if not is_valid:
        tl["last_status"] = f"Skipped sample (energy-balance check: {val_reason})"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    delta_t = t_in - t_out
    cur_htc = float(coordinator.storage.data.get("home_htc", DEFAULT_DESIGN_HTC))
    cur_tau = max(10.0, float(coordinator.storage.data.get("home_tau", 94.0)))
    cur_gamma = float(coordinator.storage.data.get("solar_gain_gamma", 330.0))
    cur_kemit = float(tl.get("k_emit_w_k", 800.0))
    cur_dead = float(tl.get("emitter_deadtime_min", 30.0))

    is_heating_active = elec_kw >= 0.15 and eff_therm_kw >= 0.4
    if not is_heating_active:
        if tl.get("idle_start_iso") is None:
            tl["idle_start_iso"] = now_dt.isoformat()
            tl["idle_start_t_in"] = round(t_in, 3)
            tl["idle_out_temps"] = [round(t_out, 2)]
        else:
            outs = list(tl.get("idle_out_temps") or [])
            outs.append(round(t_out, 2))
            tl["idle_out_temps"] = outs[-48:]
            idle_start = parse_local_naive(tl.get("idle_start_iso"))
            if idle_start is not None:
                idle_hrs = (now_dt - idle_start).total_seconds() / 3600.0
                t0 = float(tl.get("idle_start_t_in") or t_in)
                avg_out = sum(outs) / len(outs)
                if (
                    idle_hrs >= 1.5
                    and solar_wm2 < 80.0
                    and (t0 - avg_out) >= THERMAL_MIN_DELTA_T_C
                    and (t0 - t_in) >= 0.25
                    and (t_in - avg_out) > 1.0
                ):
                    ratio = (t_in - avg_out) / (t0 - avg_out)
                    if 0.05 < ratio < 0.99:
                        sample_tau = max(_TAU_MIN, min(_TAU_MAX, -idle_hrs / math.log(ratio)))
                        alpha = _blend_alpha(int(tl.get("tau_samples", 0)))
                        new_tau = round((1.0 - alpha) * cur_tau + alpha * sample_tau, 1)
                        coordinator.storage.data["home_tau"] = new_tau
                        tl["tau_samples"] = int(tl.get("tau_samples", 0)) + 1
                        tl["idle_start_iso"] = now_dt.isoformat()
                        tl["idle_start_t_in"] = round(t_in, 3)
                        tl["idle_out_temps"] = [round(t_out, 2)]
        tl["cold_start_iso"] = None
    else:
        idle_start = parse_local_naive(tl.get("idle_start_iso"))
        if idle_start is not None:
            idle_min = (now_dt - idle_start).total_seconds() / 60.0
            if idle_min >= 60.0:
                tl["cold_start_iso"] = now_dt.isoformat()
                tl["cold_start_t_in"] = round(t_in, 3)
                tl["cold_start_trough_t_in"] = round(t_in, 3)
            tl["idle_start_iso"] = None
            tl["idle_out_temps"] = []

        cs_dt = parse_local_naive(tl.get("cold_start_iso"))
        if cs_dt is not None:
            trough = min(float(tl.get("cold_start_trough_t_in") or t_in), t_in)
            tl["cold_start_trough_t_in"] = round(trough, 3)
            el_min = (now_dt - cs_dt).total_seconds() / 60.0
            if (t_in - trough) >= 0.15 and _DEADTIME_MIN <= el_min <= _DEADTIME_MAX:
                alpha = _blend_alpha(int(tl.get("deadtime_samples", 0)))
                tl["emitter_deadtime_min"] = round((1.0 - alpha) * cur_dead + alpha * el_min, 1)
                tl["deadtime_samples"] = int(tl.get("deadtime_samples", 0)) + 1
                tl["cold_start_iso"] = None
            elif el_min > _DEADTIME_MAX:
                tl["cold_start_iso"] = None

        if telemetry.flow_temp_c is not None and (telemetry.flow_temp_c - t_in) >= 3.0:
            sample_kemit = max(
                _KEMIT_MIN,
                min(_KEMIT_MAX, (eff_therm_kw * 1000.0) / (telemetry.flow_temp_c - t_in)),
            )
            alpha = _blend_alpha(int(tl.get("k_emit_samples", 0)))
            tl["k_emit_w_k"] = round((1.0 - alpha) * cur_kemit + alpha * sample_kemit, 1)
            tl["k_emit_samples"] = int(tl.get("k_emit_samples", 0)) + 1

    if delta_t < THERMAL_MIN_DELTA_T_C:
        tl["last_status"] = f"Waiting for colder weather (ΔT {delta_t:.1f} °C < 5.0 °C gate)"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    if is_heating_active and solar_wm2 < 80.0 and prev_t_in is not None and dt_hrs >= 0.05:
        d_tin_dt = (t_in - float(prev_t_in)) / dt_hrs
        if abs(d_tin_dt) <= 0.35:
            q_internal_w = 350.0
            c_wh = cur_tau * cur_htc
            q_storage_w = c_wh * d_tin_dt
            q_net_loss_w = (eff_therm_kw * 1000.0) + q_internal_w - q_storage_w
            if q_net_loss_w > 150.0:
                sample_htc = max(_HTC_MIN, min(_HTC_MAX, q_net_loss_w / delta_t))
                alpha = _blend_alpha(int(tl.get("htc_samples", 0)))
                new_htc = round((1.0 - alpha) * cur_htc + alpha * sample_htc, 1)
                coordinator.storage.data["home_htc"] = new_htc
                tl["htc_samples"] = int(tl.get("htc_samples", 0)) + 1

    if (
        solar_wm2 >= 200.0
        and int(tl.get("htc_samples", 0)) >= 3
        and prev_t_in is not None
        and dt_hrs >= 0.05
    ):
        d_tin_dt = (t_in - float(prev_t_in)) / dt_hrs
        c_wh = cur_tau * cur_htc
        q_expected_loss_w = cur_htc * delta_t
        q_actual_delivered_w = (eff_therm_kw * 1000.0) + 350.0
        q_solar_inferred_w = (c_wh * d_tin_dt) + q_expected_loss_w - q_actual_delivered_w
        if q_solar_inferred_w > 100.0:
            solcast_kw_proxy = max(0.5, solar_wm2 / 140.0)
            sample_gamma = max(_GAMMA_MIN, min(_GAMMA_MAX, q_solar_inferred_w / solcast_kw_proxy))
            alpha = _blend_alpha(int(tl.get("gamma_samples", 0)))
            coordinator.storage.data["solar_gain_gamma"] = round(
                (1.0 - alpha) * cur_gamma + alpha * sample_gamma, 1
            )
            tl["gamma_samples"] = int(tl.get("gamma_samples", 0)) + 1

    tl["last_status"] = f"Learning active (ΔT {delta_t:.1f} °C)"
    return get_thermal_learner_payload(coordinator, now=now_dt)


def record_manual_calibration_anchor(
    coordinator: GridIQCoordinator,
    *,
    htc: float | None = None,
    tau: float | None = None,
    k_emit: float | None = None,
) -> None:
    """Record high-confidence anchor when user runs optional manual Decay/Step/Emitter test."""
    tl = get_thermal_learning_state(coordinator)
    if htc is not None and _HTC_MIN <= float(htc) <= _HTC_MAX:
        coordinator.storage.data["home_htc"] = round(float(htc), 1)
        tl["htc_samples"] = max(int(tl.get("htc_samples", 0)) + 5, 8)
    if tau is not None and _TAU_MIN <= float(tau) <= _TAU_MAX:
        coordinator.storage.data["home_tau"] = round(float(tau), 1)
        tl["tau_samples"] = max(int(tl.get("tau_samples", 0)) + 5, 8)
    if k_emit is not None and _KEMIT_MIN <= float(k_emit) <= _KEMIT_MAX:
        tl["k_emit_w_k"] = round(float(k_emit), 1)
        tl["k_emit_samples"] = max(int(tl.get("k_emit_samples", 0)) + 5, 8)
    tl["last_status"] = "Anchored from manual calibration test"


def record_thermal_forecast_actual(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    pred_t_in: float | None,
    actual_t_in: float | None,
    pred_kwh: float | None,
    actual_kwh: float | None,
    oat: float | None,
) -> None:
    """Append/update hourly predicted vs. actual point in rolling 48h calibration accuracy ledger."""
    tl = get_thermal_learning_state(coordinator)
    hist: list[dict[str, Any]] = list(tl.get("calibration_history") or [])
    hr_key = now.replace(minute=0, second=0, microsecond=0).isoformat()
    row = {
        "time": hr_key,
        "pred_t_in": round(float(pred_t_in), 2) if pred_t_in is not None else None,
        "actual_t_in": round(float(actual_t_in), 2) if actual_t_in is not None else None,
        "pred_kwh": round(float(pred_kwh), 3) if pred_kwh is not None else None,
        "actual_kwh": round(float(actual_kwh), 3) if actual_kwh is not None else None,
        "oat": round(float(oat), 1) if oat is not None else None,
    }
    if hist and hist[-1].get("time") == hr_key:
        hist[-1] = row
    else:
        hist.append(row)
    tl["calibration_history"] = hist[-48:]


def get_thermal_learner_payload(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Build clean UI & diagnostic payload for Thermal 2.0 (Passive Learner + SPF + Accuracy)."""
    tl = get_thermal_learning_state(coordinator)
    htc = float(coordinator.storage.data.get("home_htc", DEFAULT_DESIGN_HTC))
    tau = float(coordinator.storage.data.get("home_tau", 94.0))
    gamma = float(coordinator.storage.data.get("solar_gain_gamma", 330.0))
    k_emit = float(tl.get("k_emit_w_k", 800.0))
    deadtime = float(tl.get("emitter_deadtime_min", 30.0))

    n_htc = int(tl.get("htc_samples", 0))
    n_tau = int(tl.get("tau_samples", 0))
    n_kemit = int(tl.get("k_emit_samples", 0))
    n_dead = int(tl.get("deadtime_samples", 0))
    n_gamma = int(tl.get("gamma_samples", 0))
    total_samples = n_htc + n_tau + n_kemit + n_dead + n_gamma

    conf_pct = round(
        min(
            100.0,
            (min(1.0, n_htc / 15.0) * 35.0)
            + (min(1.0, n_tau / 8.0) * 25.0)
            + (min(1.0, n_kemit / 10.0) * 20.0)
            + (min(1.0, n_dead / 5.0) * 10.0)
            + (min(1.0, n_gamma / 6.0) * 10.0),
        ),
        0,
    )

    raw_area = coordinator.config.get(CONF_HOME_FLOOR_AREA_M2)
    area_m2 = float(raw_area) if raw_area not in (None, "", 0, 0.0) else None
    insulation = compute_insulation_rating(htc, area_m2)

    hist = list(tl.get("calibration_history") or [])
    valid_err = [
        (
            abs(float(r["pred_t_in"]) - float(r["actual_t_in"])),
            abs(float(r["pred_kwh"]) - float(r["actual_kwh"])),
        )
        for r in hist
        if r.get("pred_t_in") is not None
        and r.get("actual_t_in") is not None
        and r.get("pred_kwh") is not None
        and r.get("actual_kwh") is not None
    ]

    def _mae(n_last: int) -> dict[str, float | None]:
        sl = valid_err[-n_last:] if valid_err else []
        if not sl:
            return {"temp_mae_c": None, "kwh_mae": None}
        return {
            "temp_mae_c": round(sum(x[0] for x in sl) / len(sl), 2),
            "kwh_mae": round(sum(x[1] for x in sl) / len(sl), 2),
        }

    return {
        "enabled": bool(tl.get("enabled", True)),
        "status": str(tl.get("last_status") or "Learning active"),
        "disturbance_reason": str(tl.get("disturbance_reason") or ""),
        "confidence_pct": int(conf_pct),
        "total_samples": total_samples,
        "samples": {
            "htc": n_htc,
            "tau": n_tau,
            "k_emit": n_kemit,
            "deadtime": n_dead,
            "gamma": n_gamma,
        },
        "htc_w_k": round(htc, 1),
        "tau_hours": round(tau, 1),
        "solar_gain_gamma": round(gamma, 1),
        "k_emit_w_k": round(k_emit, 1),
        "emitter_deadtime_min": round(deadtime, 1),
        "insulation_rating": insulation,
        "spf": compute_spf_summary(coordinator, now=now),
        "accuracy": {
            "last_1h": _mae(1),
            "last_4h": _mae(4),
            "last_8h": _mae(8),
            "last_24h": _mae(24),
            "points": len(hist),
            "history": hist[-24:],
        },
        "bootstrapped_at": tl.get("bootstrapped_at_iso"),
    }


async def async_reset_thermal_learner(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Reset passive thermal learner samples, SPF ledger & calibration history to clean defaults."""
    coordinator.storage.data["thermal_learning"] = {
        "enabled": True,
        "k_emit_w_k": 800.0,
        "emitter_deadtime_min": 30.0,
        "htc_samples": 0,
        "tau_samples": 0,
        "gamma_samples": 0,
        "k_emit_samples": 0,
        "deadtime_samples": 0,
        "last_status": "Model reset — waiting for fresh samples",
        "disturbance_reason": "",
        "disturbance_until_iso": None,
        "idle_start_iso": None,
        "idle_start_t_in": None,
        "idle_out_temps": [],
        "cold_start_iso": None,
        "cold_start_t_in": None,
        "cold_start_trough_t_in": None,
        "last_t_in": None,
        "last_flow_temp": None,
        "last_elec_kw": None,
        "last_sample_iso": None,
        "bootstrapped_at_iso": None,
        "spf_daily": {},
        "calibration_history": [],
    }
    await coordinator.storage.async_save()
    return get_thermal_learner_payload(coordinator)


async def async_bootstrap_thermal_learner_from_history(
    coordinator: GridIQCoordinator,
    *,
    days: int = 14,
) -> dict[str, Any]:
    """Optionally scan up to 14 days of HA recorder history to seed HTC & tau immediately."""
    in_eid = coordinator.get_entity_id(CONF_INDOOR_TEMP)
    out_eid = coordinator.get_entity_id(CONF_OUTDOOR_TEMP)
    tl = get_thermal_learning_state(coordinator)
    now_dt = dt_util.now().replace(tzinfo=None, microsecond=0)

    if not in_eid or not out_eid:
        tl["last_status"] = "Bootstrap skipped (map indoor & outdoor temperature sensors first)"
        return get_thermal_learner_payload(coordinator, now=now_dt)

    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.history import get_significant_states

        end_utc = dt_util.utcnow()
        start_utc = end_utc - datetime.timedelta(days=max(1, min(30, int(days))))
        rec = get_instance(coordinator.hass)
        hist = await rec.async_add_executor_job(
            get_significant_states,
            coordinator.hass,
            start_utc,
            end_utc,
            [in_eid, out_eid],
        )
        in_states = hist.get(in_eid, []) if isinstance(hist, dict) else []
        out_states = hist.get(out_eid, []) if isinstance(hist, dict) else []
        if len(in_states) >= 12 and len(out_states) >= 6:
            in_pts: list[tuple[datetime.datetime, float]] = []
            for s in in_states:
                try:
                    v = float(s.state)
                    ts = s.last_changed.replace(tzinfo=None)
                    in_pts.append((ts, v))
                except (ValueError, TypeError, AttributeError):
                    continue
            out_vals = []
            for s in out_states:
                try:
                    out_vals.append(float(s.state))
                except (ValueError, TypeError, AttributeError):
                    continue
            avg_oat = (sum(out_vals) / len(out_vals)) if out_vals else 8.0
            seeded_taus: list[float] = []
            for idx in range(len(in_pts) - 1):
                t0_dt, t0_v = in_pts[idx]
                t1_dt, t1_v = in_pts[idx + 1]
                dt_h = (t1_dt - t0_dt).total_seconds() / 3600.0
                if (
                    1.5 <= dt_h <= 8.0
                    and t0_dt.hour in (22, 23, 0, 1, 2, 3)
                    and (t0_v - avg_oat) >= THERMAL_MIN_DELTA_T_C
                    and (t0_v - t1_v) >= 0.3
                    and (t1_v - avg_oat) > 1.0
                ):
                    ratio = (t1_v - avg_oat) / (t0_v - avg_oat)
                    if 0.1 < ratio < 0.99:
                        seeded_taus.append(max(_TAU_MIN, min(_TAU_MAX, -dt_h / math.log(ratio))))
            if seeded_taus:
                med_tau = sorted(seeded_taus)[len(seeded_taus) // 2]
                coordinator.storage.data["home_tau"] = round(med_tau, 1)
                tl["tau_samples"] = max(int(tl.get("tau_samples", 0)), min(8, len(seeded_taus)))
        tl["bootstrapped_at_iso"] = now_dt.isoformat()
        tl["last_status"] = "Bootstrapped from HA history"
        await coordinator.storage.async_save()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ thermal history bootstrap unavailable: %s", err)
        tl["bootstrapped_at_iso"] = now_dt.isoformat()
        tl["last_status"] = "Live passive learning active"
    return get_thermal_learner_payload(coordinator, now=now_dt)
