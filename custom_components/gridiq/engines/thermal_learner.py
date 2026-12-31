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
    CONF_HEAT_PUMP_POWER,
    CONF_HOME_FLOOR_AREA_M2,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_PV_POWER,
    CONF_SOLCAST_TODAY,
    DEFAULT_DESIGN_HTC,
    DEFAULT_HEATPUMP_MODEL,
    THERMAL_COP_MAX_VALID,
    THERMAL_COP_MIN_VALID,
    THERMAL_MIN_DELTA_T_C,
)
from .heatpump_profiles import HeatPumpProfile, get_heatpump_profile, get_profile_cop, get_profile_eer
from .helpers import extract_solcast_matrix, parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_HTC_MIN, _HTC_MAX = 40.0, 800.0
_TAU_MIN, _TAU_MAX = 4.0, 120.0
_GAMMA_MIN, _GAMMA_MAX = 50.0, 1200.0
_KEMIT_MIN, _KEMIT_MAX = 150.0, 3000.0
_DEADTIME_MIN, _DEADTIME_MAX = 5.0, 120.0
_DHW_STRAT_MIN, _DHW_STRAT_MAX = 0.30, 1.15
_COP_TRIM_MIN, _COP_TRIM_MAX = 0.75, 1.20
_CURVE_MIN, _CURVE_MAX = 0.10, 1.20
_COP_OAT_BINS: tuple[int, ...] = (-5, 0, 5, 10, 15)
_COP_FLOW_BINS: tuple[int, ...] = (25, 30, 35, 40, 45, 50, 55)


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
    tl.setdefault("dhw_strat_factor", 1.0)
    tl.setdefault("dhw_strat_samples", 0)
    tl.setdefault("dhw_cycle", None)
    tl.setdefault("dhw_run_hours", [])
    tl.setdefault("dhw_run_hours_weekday", [])
    tl.setdefault("dhw_run_hours_weekend", [])
    tl.setdefault("dhw_cycle_history", [])
    tl.setdefault("dhw_loss_samples", 0)
    tl.setdefault("dhw_loss_nights", 0)
    tl.setdefault("dhw_loss_dates", [])
    tl.setdefault("dhw_loss_u_w_k", None)
    tl.setdefault("dhw_loss_k_hr", None)
    tl.setdefault("dhw_loss_cool_c_hr", None)
    tl.setdefault("dhw_loss_kwh_24h", None)
    tl.setdefault("dhw_loss_tracker", None)
    tl.setdefault("learned_curve", None)
    tl.setdefault("curve_samples", 0)
    tl.setdefault("space_cop_trim", 1.0)
    tl.setdefault("cop_trim_samples", 0)
    tl.setdefault("cop_grid", {})
    tl.setdefault("last_comp_util", None)
    tl.setdefault("normal_flow_rate_l_h", None)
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
    is_cooling = operating_mode == HeatPumpOperatingMode.COOLING
    if is_cooling:
        if outdoor_temp_c is not None and outdoor_temp_c < 12.0:
            return False, "cold_outdoor_defrost_guard", 0.0, None
        if (
            flow_temp_c is not None
            and return_temp_c is not None
            and elec_kw >= 0.20
            and flow_temp_c > (return_temp_c + 0.5)
        ):
            return False, "flow_above_return_cooling", 0.0, None
    elif (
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
            return False, f"implausible_{'eer' if is_cooling else 'cop'}_{cop:.2f}", 0.0, None
        if thermal_kw > max(5.0, float(profile.max_output_kw) * 1.45):
            return False, "thermal_exceeds_rated_max", 0.0, None
        return (
            True,
            "measured_cooling_meter" if is_cooling else "measured_heat_meter",
            round(float(thermal_kw), 3),
            round(float(cop), 2),
        )

    if is_cooling:
        eff_flow = float(flow_temp_c) if flow_temp_c is not None else 15.0
        model_eer = float(get_profile_eer(profile, outdoor_temp_c, eff_flow))
        if model_eer < THERMAL_COP_MIN_VALID or model_eer > THERMAL_COP_MAX_VALID:
            return False, "invalid_model_eer", 0.0, None
        est_cool = elec_kw * model_eer
        return True, "estimated_en14511_eer", round(est_cool, 3), round(model_eer, 2)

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
        e_tot = t_tot = e_sp = t_sp = e_dhw = t_dhw = e_cool = t_cool = 0.0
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
            e_cool += float(row.get("cool_elec_kwh") or 0.0)
            t_cool += float(row.get("cool_therm_kwh") or 0.0)
            v_cnt += int(row.get("valid_samples") or 0)
            r_cnt += int(row.get("rejected_samples") or 0)
        return {
            "spf": round(t_tot / e_tot, 2) if e_tot >= 0.05 else None,
            "space_spf": round(t_sp / e_sp, 2) if e_sp >= 0.05 else None,
            "dhw_spf": round(t_dhw / e_dhw, 2) if e_dhw >= 0.05 else None,
            "cooling_eer": round(t_cool / e_cool, 2) if e_cool >= 0.05 else None,
            "cool_elec_kwh": round(e_cool, 2),
            "cool_therm_kwh": round(t_cool, 2),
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


def _nearest_bin(val: float, bins: tuple[int, ...]) -> int:
    return min(bins, key=lambda b: abs(val - float(b)))


def _update_dhw_cycle_tracker(
    coordinator: GridIQCoordinator,
    tl: dict[str, Any],
    telemetry: HeatPumpTelemetry,
    *,
    elec_kw: float,
    eff_therm_kw: float,
    dt_hrs: float,
    now_dt: datetime.datetime,
) -> None:
    """Passively learn DHW cylinder stratification factor (k_dhw) & observed run hour from completed DHW cycles."""
    is_dhw_run = (
        telemetry.operating_mode == HeatPumpOperatingMode.DHW
        and elec_kw >= 0.15
    )
    active = tl.get("dhw_cycle")
    cyl_temp = telemetry.dhw_temp_c

    if is_dhw_run:
        if not isinstance(active, dict):
            tl["dhw_cycle"] = {
                "start_iso": now_dt.isoformat(),
                "start_hour": round(now_dt.hour + (now_dt.minute / 60.0), 2),
                "start_temp_c": round(float(cyl_temp), 2) if cyl_temp is not None else None,
                "max_temp_c": round(float(cyl_temp), 2) if cyl_temp is not None else None,
                "elec_kwh": round(elec_kw * max(0.0, dt_hrs), 4),
                "therm_kwh": round(max(0.0, eff_therm_kw) * max(0.0, dt_hrs), 4),
            }
        else:
            active["elec_kwh"] = round(float(active.get("elec_kwh", 0.0)) + elec_kw * max(0.0, dt_hrs), 4)
            active["therm_kwh"] = round(float(active.get("therm_kwh", 0.0)) + max(0.0, eff_therm_kw) * max(0.0, dt_hrs), 4)
            if cyl_temp is not None:
                if active.get("start_temp_c") is None:
                    active["start_temp_c"] = round(float(cyl_temp), 2)
                prev_max = active.get("max_temp_c")
                active["max_temp_c"] = round(
                    max(float(prev_max), float(cyl_temp)) if prev_max is not None else float(cyl_temp),
                    2,
                )
        return

    if isinstance(active, dict):
        st_dt = parse_local_naive(active.get("start_iso"))
        dur_min = ((now_dt - st_dt).total_seconds() / 60.0) if st_dt is not None else 0.0
        e_kwh = float(active.get("elec_kwh", 0.0))
        q_kwh = float(active.get("therm_kwh", 0.0))
        t_start = active.get("start_temp_c")
        t_end = cyl_temp if cyl_temp is not None else active.get("max_temp_c")
        if t_end is not None and active.get("max_temp_c") is not None:
            t_end = max(float(t_end), float(active["max_temp_c"]))

        if dur_min >= 10.0 and e_kwh >= 0.15:
            start_hr_val = round(float(active.get("start_hour", now_dt.hour)), 2)
            run_hrs = list(tl.get("dhw_run_hours") or [])
            run_hrs.append(start_hr_val)
            tl["dhw_run_hours"] = run_hrs[-14:]
            day_dt = st_dt or now_dt
            if day_dt.weekday() < 5:
                wk_hrs = list(tl.get("dhw_run_hours_weekday") or [])
                wk_hrs.append(start_hr_val)
                tl["dhw_run_hours_weekday"] = wk_hrs[-14:]
            else:
                we_hrs = list(tl.get("dhw_run_hours_weekend") or [])
                we_hrs.append(start_hr_val)
                tl["dhw_run_hours_weekend"] = we_hrs[-14:]

            cyc_hist = list(tl.get("dhw_cycle_history") or [])
            cyc_rec: dict[str, Any] = {
                "date": now_dt.strftime("%Y-%m-%d"),
                "start_hour": round(float(active.get("start_hour", now_dt.hour)), 2),
                "dur_min": round(dur_min, 1),
                "elec_kwh": round(e_kwh, 3),
                "therm_kwh": round(q_kwh, 3),
            }
            if t_start is not None and t_end is not None:
                delta_t_c = float(t_end) - float(t_start)
                cyc_rec["delta_t_c"] = round(delta_t_c, 1)
                vol_l = max(50.0, float(coordinator.controls.get("dhw_volume", 300.0)))
                if delta_t_c >= 4.0 and q_kwh >= 0.5:
                    q_mixed = vol_l * 0.00116 * delta_t_c
                    if q_mixed > 0.5:
                        k_sample = max(_DHW_STRAT_MIN, min(_DHW_STRAT_MAX, q_kwh / q_mixed))
                        n_prev = int(tl.get("dhw_strat_samples", 0))
                        alpha = 0.25 if n_prev < 5 else 0.12
                        cur_k = float(tl.get("dhw_strat_factor", 1.0)) if n_prev > 0 else k_sample
                        tl["dhw_strat_factor"] = round((1.0 - alpha) * cur_k + alpha * k_sample, 3)
                        tl["dhw_strat_samples"] = n_prev + 1
                        cyc_rec["k_sample"] = round(k_sample, 3)
            cyc_hist.append(cyc_rec)
            tl["dhw_cycle_history"] = cyc_hist[-14:]
        tl["dhw_cycle"] = None



def classify_dhw_erp_band(loss_kwh_24h: float, volume_l: float = 250.0) -> dict[str, str]:
    """Classify DHW cylinder standing loss (kWh/24h at 60C vs 20C) into EU/UK ErP Band A+..E."""
    v = max(50.0, float(volume_l or 250.0))
    v04 = v ** 0.4
    max_ap = (5.5 + 3.16 * v04) * 0.024
    max_a = (8.5 + 4.25 * v04) * 0.024
    max_b = (12.0 + 5.93 * v04) * 0.024
    max_c = (16.66 + 8.33 * v04) * 0.024
    max_d = (21.0 + 10.33 * v04) * 0.024
    loss = max(0.0, float(loss_kwh_24h))
    if loss <= max_ap:
        return {"band": "A+", "label": "ErP Band A+ (Ultra-Insulated)"}
    if loss <= max_a:
        return {"band": "A", "label": "ErP Band A (Excellent)"}
    if loss <= max_b:
        return {"band": "B", "label": "ErP Band B (Good)"}
    if loss <= max_c:
        return {"band": "C", "label": "ErP Band C (Standard)"}
    if loss <= max_d:
        return {"band": "D", "label": "ErP Band D (Fair — Check Pipework)"}
    return {"band": "E", "label": "ErP Band E (High Loss — Inspect Insulation)"}


def _default_dhw_prior_u_w_k(volume_l: float) -> float:
    """Return ErP Band C standing-loss prior U_dhw (W/C) before overnight samples accumulate."""
    v = max(50.0, float(volume_l or 250.0))
    watts_40k = 14.5 + 7.2 * (v ** 0.4)
    return round(watts_40k / 40.0, 3)


def _update_dhw_standing_loss_learner(
    coordinator: GridIQCoordinator,
    tl: dict[str, Any],
    telemetry: HeatPumpTelemetry,
    now_dt: datetime.datetime,
    *,
    diverter_power_kw: float = 0.0,
) -> None:
    """Passively learn DHW cylinder standing loss (U_dhw & kWh/24h) during quiet overnight hours."""
    cyl_temp = telemetry.dhw_temp_c
    if cyl_temp is None:
        return

    now_ts = now_dt.timestamp()
    tracker = tl.get("dhw_loss_tracker")
    if not isinstance(tracker, dict):
        tracker = {"last_heat_end_ts": None, "seg_start_ts": None, "seg_start_c": None, "last_ts": None, "last_c": None}
        tl["dhw_loss_tracker"] = tracker

    is_dhw_or_div = (
        telemetry.operating_mode == HeatPumpOperatingMode.DHW
        or float(diverter_power_kw or 0.0) > 0.1
    )
    if is_dhw_or_div:
        tracker["last_heat_end_ts"] = now_ts
        tracker["seg_start_ts"] = None
        tracker["seg_start_c"] = None
        tracker["last_ts"] = None
        tracker["last_c"] = None
        return

    def _finalize_segment() -> None:
        st_ts = tracker.get("seg_start_ts")
        en_ts = tracker.get("last_ts")
        st_c = tracker.get("seg_start_c")
        en_c = tracker.get("last_c")
        tracker["seg_start_ts"] = None
        tracker["seg_start_c"] = None
        tracker["last_ts"] = None
        tracker["last_c"] = None
        if st_ts is None or en_ts is None or st_c is None or en_c is None:
            return
        dur_hr = (float(en_ts) - float(st_ts)) / 3600.0
        drop_c = float(st_c) - float(en_c)
        if dur_hr < 1.5 or drop_c <= 0.05:
            return
        cool_c_hr = drop_c / dur_hr
        if cool_c_hr > 1.8:
            return
        amb_c = float(telemetry.indoor_temp_c) if telemetry.indoor_temp_c is not None else 20.0
        amb_c = max(10.0, min(28.0, amb_c))
        d_start = float(st_c) - amb_c
        d_end = float(en_c) - amb_c
        if d_start <= 8.0 or d_end <= 5.0 or d_end >= d_start:
            return
        k_hr = -math.log(d_end / d_start) / dur_hr
        if not (0.001 <= k_hr <= 0.06):
            return
        vol_l = max(50.0, float(coordinator.controls.get("dhw_volume", 300.0)))
        c_dhw_wh_k = vol_l * 1.163
        u_w_k = max(0.4, min(12.0, k_hr * c_dhw_wh_k))
        n_prev = int(tl.get("dhw_loss_samples", 0))
        alpha = 0.30 if n_prev < 5 else 0.14
        prev_u = float(tl["dhw_loss_u_w_k"]) if tl.get("dhw_loss_u_w_k") is not None else u_w_k
        prev_k = float(tl["dhw_loss_k_hr"]) if tl.get("dhw_loss_k_hr") is not None else k_hr
        prev_rate = float(tl["dhw_loss_cool_c_hr"]) if tl.get("dhw_loss_cool_c_hr") is not None else cool_c_hr
        new_u = (1.0 - alpha) * prev_u + alpha * u_w_k
        new_k = (1.0 - alpha) * prev_k + alpha * k_hr
        new_rate = (1.0 - alpha) * prev_rate + alpha * cool_c_hr
        tl["dhw_loss_u_w_k"] = round(new_u, 3)
        tl["dhw_loss_k_hr"] = round(new_k, 5)
        tl["dhw_loss_cool_c_hr"] = round(new_rate, 3)
        tl["dhw_loss_kwh_24h"] = round(0.96 * new_u, 2)
        tl["dhw_loss_samples"] = n_prev + 1
        d_str = now_dt.strftime("%Y-%m-%d")
        dates = list(tl.get("dhw_loss_dates") or [])
        if d_str not in dates:
            dates.append(d_str)
            tl["dhw_loss_dates"] = dates[-30:]
            tl["dhw_loss_nights"] = len(tl["dhw_loss_dates"])

    if not (0 <= now_dt.hour < 6):
        _finalize_segment()
        return

    last_heat_end = tracker.get("last_heat_end_ts")
    if last_heat_end is not None and (now_ts - float(last_heat_end)) < (45.0 * 60.0):
        return

    is_disturbed = (
        telemetry.operating_mode in (HeatPumpOperatingMode.DEFROST, HeatPumpOperatingMode.HEATING)
        or float(telemetry.elec_power_kw or 0.0) > 0.35
    )
    if is_disturbed:
        _finalize_segment()
        return

    prev_ts = tracker.get("last_ts")
    prev_c = tracker.get("last_c")
    if prev_ts is None or prev_c is None:
        tracker["seg_start_ts"] = now_ts
        tracker["seg_start_c"] = float(cyl_temp)
        tracker["last_ts"] = now_ts
        tracker["last_c"] = float(cyl_temp)
        return

    dt_min = (now_ts - float(prev_ts)) / 60.0
    if dt_min <= 0.5:
        return
    if dt_min > 90.0:
        _finalize_segment()
        tracker["seg_start_ts"] = now_ts
        tracker["seg_start_c"] = float(cyl_temp)
        tracker["last_ts"] = now_ts
        tracker["last_c"] = float(cyl_temp)
        return

    step_drop = float(prev_c) - float(cyl_temp)
    max_step_drop = max(0.8, 1.0 * (dt_min / 30.0))
    if step_drop > max_step_drop or step_drop < -0.3:
        _finalize_segment()
        return

    tracker["last_ts"] = now_ts
    tracker["last_c"] = float(cyl_temp)
    seg_hrs = (now_ts - float(tracker["seg_start_ts"])) / 3600.0
    if seg_hrs >= 3.0:
        _finalize_segment()
        tracker["seg_start_ts"] = now_ts
        tracker["seg_start_c"] = float(cyl_temp)
        tracker["last_ts"] = now_ts
        tracker["last_c"] = float(cyl_temp)


def get_dhw_learning_summary(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return learned DHW stratification factor, observed run hour, and rolling 7-day DHW energy."""
    tl = get_thermal_learning_state(coordinator)
    n_strat = int(tl.get("dhw_strat_samples", 0))
    strat = float(tl.get("dhw_strat_factor", 1.0)) if n_strat > 0 else 1.0
    def _med_half_hr(vals: list[float]) -> float | None:
        if not vals:
            return None
        sv = sorted(vals)
        return round(sv[len(sv) // 2] * 2.0) / 2.0

    run_hrs = [float(h) for h in (tl.get("dhw_run_hours") or []) if h is not None]
    wk_hrs = [float(h) for h in (tl.get("dhw_run_hours_weekday") or []) if h is not None]
    we_hrs = [float(h) for h in (tl.get("dhw_run_hours_weekend") or []) if h is not None]
    learned_hr = _med_half_hr(run_hrs)
    weekday_hr = _med_half_hr(wk_hrs)
    weekend_hr = _med_half_hr(we_hrs)

    daily = tl.get("spf_daily") or {}
    recent_days = sorted(daily.keys())[-7:]
    dhw_days_e = [float((daily[d] or {}).get("dhw_elec_kwh", 0.0)) for d in recent_days if float((daily[d] or {}).get("dhw_elec_kwh", 0.0)) >= 0.1]
    dhw_days_q = [float((daily[d] or {}).get("dhw_therm_kwh", 0.0)) for d in recent_days if float((daily[d] or {}).get("dhw_therm_kwh", 0.0)) >= 0.2]
    if not dhw_days_e:
        cyc_hist = list(tl.get("dhw_cycle_history") or [])[-7:]
        dhw_days_e = [float(c.get("elec_kwh", 0.0)) for c in cyc_hist if float(c.get("elec_kwh", 0.0)) >= 0.1]
        dhw_days_q = [float(c.get("therm_kwh", 0.0)) for c in cyc_hist if float(c.get("therm_kwh", 0.0)) >= 0.2]

    vol_l = max(50.0, float(coordinator.controls.get("dhw_volume", 300.0)))
    n_loss = int(tl.get("dhw_loss_samples", 0))
    is_loss_learned = n_loss > 0 and tl.get("dhw_loss_u_w_k") is not None
    u_w_k = float(tl["dhw_loss_u_w_k"]) if is_loss_learned else _default_dhw_prior_u_w_k(vol_l)
    loss_kwh_24h = (
        float(tl["dhw_loss_kwh_24h"])
        if (is_loss_learned and tl.get("dhw_loss_kwh_24h") is not None)
        else round(0.96 * u_w_k, 2)
    )
    cool_c_hr = (
        float(tl["dhw_loss_cool_c_hr"])
        if (is_loss_learned and tl.get("dhw_loss_cool_c_hr") is not None)
        else round((u_w_k * 30.0) / (vol_l * 1.163), 3)
    )
    erp = classify_dhw_erp_band(loss_kwh_24h, vol_l)
    offpeak_gbp = float(coordinator.controls.get("offpeak_buy_price", 0.07) or 0.07)
    loss_cost_day = round((loss_kwh_24h / 2.8) * max(0.0, offpeak_gbp), 2)

    return {
        "strat_factor": round(strat, 2),
        "strat_samples": n_strat,
        "learned_start_hour": learned_hr,
        "learned_start_samples": len(run_hrs),
        "weekday_start_hour": weekday_hr,
        "weekday_start_samples": len(wk_hrs),
        "weekend_start_hour": weekend_hr,
        "weekend_start_samples": len(we_hrs),
        "rolling_7d_dhw_elec_kwh": round(sum(dhw_days_e) / len(dhw_days_e), 3) if dhw_days_e else None,
        "rolling_7d_dhw_therm_kwh": round(sum(dhw_days_q) / len(dhw_days_q), 2) if dhw_days_q else None,
        "standing_loss_learned": is_loss_learned,
        "standing_loss_samples": n_loss,
        "standing_loss_nights": int(tl.get("dhw_loss_nights", 0)),
        "standing_loss_u_w_k": round(u_w_k, 3),
        "standing_loss_cool_c_hr": round(cool_c_hr, 2),
        "standing_loss_kwh_24h": round(loss_kwh_24h, 2),
        "standing_loss_erp_band": erp["band"],
        "standing_loss_erp_label": erp["label"],
        "standing_loss_cost_day_gbp": loss_cost_day,
    }


def build_real_world_cop_map_payload(
    coordinator: GridIQCoordinator,
    tl: dict[str, Any],
) -> dict[str, Any]:
    """Build 5x7 (Outdoor Temp x Flow Temp) real-world Space COP surface payload for the Learning tab."""
    cfg = coordinator.config
    has_live_cop_sensors = bool(
        cfg.get(CONF_HEAT_PUMP_POWER)
        and (
            cfg.get(CONF_HP_THERMAL_POWER)
            or (cfg.get(CONF_HP_FLOW_TEMP) and cfg.get(CONF_HP_RETURN_TEMP) and cfg.get(CONF_HP_FLOW_RATE))
        )
    )
    n_trim = int(tl.get("cop_trim_samples", 0))
    trim = round(float(tl.get("space_cop_trim", 1.0)), 3) if n_trim > 0 else 1.0
    available = bool(has_live_cop_sensors or n_trim > 0)
    if not available:
        return {
            "available": False,
            "trim_factor": 1.0,
            "trim_pct": 0.0,
            "samples": 0,
            "oat_bins": list(_COP_OAT_BINS),
            "flow_bins": list(_COP_FLOW_BINS),
            "datasheet_grid": [],
            "effective_grid": [],
            "measured_counts": [],
        }

    profile = get_heatpump_profile(str(coordinator.controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL)))
    raw_grid = tl.get("cop_grid") or {}
    ds_grid: list[list[float]] = []
    eff_grid: list[list[float]] = []
    cnt_grid: list[list[int]] = []

    for oat in _COP_OAT_BINS:
        ds_row: list[float] = []
        eff_row: list[float] = []
        cnt_row: list[int] = []
        for flw in _COP_FLOW_BINS:
            ds_cop = round(max(1.0, float(get_profile_cop(profile, float(oat), float(flw)))), 2)
            cell = raw_grid.get(f"{oat}_{flw}")
            if isinstance(cell, dict) and int(cell.get("n", 0)) >= 2 and cell.get("cop") is not None:
                w_meas = min(1.0, int(cell["n"]) / 6.0)
                trimmed_ds = ds_cop * trim
                eff_cop = round((w_meas * float(cell["cop"])) + ((1.0 - w_meas) * trimmed_ds), 2)
                cnt = int(cell["n"])
            else:
                eff_cop = round(ds_cop * trim, 2)
                cnt = int(cell.get("n", 0)) if isinstance(cell, dict) else 0
            ds_row.append(ds_cop)
            eff_row.append(max(1.0, min(7.5, eff_cop)))
            cnt_row.append(cnt)
        ds_grid.append(ds_row)
        eff_grid.append(eff_row)
        cnt_grid.append(cnt_row)

    return {
        "available": True,
        "trim_factor": round(trim, 3),
        "trim_pct": round((trim - 1.0) * 100.0, 1),
        "samples": n_trim,
        "oat_bins": list(_COP_OAT_BINS),
        "flow_bins": list(_COP_FLOW_BINS),
        "datasheet_grid": ds_grid,
        "effective_grid": eff_grid,
        "measured_counts": cnt_grid,
    }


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
            "cool_elec_kwh": 0.0,
            "cool_therm_kwh": 0.0,
            "valid_samples": 0,
            "rejected_samples": 0,
        },
    )
    if dt_hrs > 0.0 and elec_kw >= 0.08:
        if is_valid and eff_therm_kw > 0.0:
            de = elec_kw * dt_hrs
            dth = eff_therm_kw * dt_hrs
            if telemetry.operating_mode == HeatPumpOperatingMode.COOLING:
                # Keep cooling EER completely separate from heating/DHW SPF
                d_row["cool_elec_kwh"] = round(float(d_row.get("cool_elec_kwh", 0.0)) + de, 4)
                d_row["cool_therm_kwh"] = round(float(d_row.get("cool_therm_kwh", 0.0)) + dth, 4)
                d_row["valid_samples"] = int(d_row.get("valid_samples", 0)) + 1
            elif telemetry.operating_mode != HeatPumpOperatingMode.DEFROST:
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

    _update_dhw_cycle_tracker(
        coordinator,
        tl,
        telemetry,
        elec_kw=elec_kw,
        eff_therm_kw=eff_therm_kw,
        dt_hrs=dt_hrs,
        now_dt=now_dt,
    )
    _div_kw = 0.0
    try:
        from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity

        _div_eid = resolve_effective_diverter_power_entity(coordinator.config)
        if _div_eid:
            _div_st = coordinator.hass.states.get(_div_eid)
            if _div_st is not None and str(_div_st.state).strip().lower() not in ("unknown", "unavailable", ""):
                _v = float(_div_st.state)
                _u = str(_div_st.attributes.get("unit_of_measurement") or "W").strip().lower()
                _div_kw = _v if _u == "kw" else (_v / 1000.0)
    except Exception:  # noqa: BLE001
        _div_kw = 0.0
    _update_dhw_standing_loss_learner(
        coordinator,
        tl,
        telemetry,
        now_dt,
        diverter_power_kw=_div_kw,
    )

    if (
        telemetry.flow_rate_l_h is not None
        and telemetry.flow_rate_l_h >= 250.0
        and elec_kw >= 0.45
        and telemetry.operating_mode not in (HeatPumpOperatingMode.DEFROST, HeatPumpOperatingMode.COOLING)
    ):
        prev_fr = tl.get("normal_flow_rate_l_h")
        tl["normal_flow_rate_l_h"] = round(
            float(telemetry.flow_rate_l_h)
            if prev_fr is None
            else (0.90 * float(prev_fr) + 0.10 * float(telemetry.flow_rate_l_h)),
            1,
        )

    if (
        telemetry.controller_flow_target_c is not None
        and float(telemetry.controller_flow_target_c) > 18.0
        and t_out is not None
        and telemetry.operating_mode not in (HeatPumpOperatingMode.DHW, HeatPumpOperatingMode.COOLING, HeatPumpOperatingMode.DEFROST)
    ):
        h_ref = float(coordinator.controls.get("target_temp_day", 20.5))
        if (h_ref - float(t_out)) >= 4.0 and float(telemetry.controller_flow_target_c) > h_ref + 1.0:
            raw_c = (float(telemetry.controller_flow_target_c) - h_ref) / ((h_ref - float(t_out)) * 1.15)
            sample_c = max(_CURVE_MIN, min(_CURVE_MAX, raw_c))
            n_c = int(tl.get("curve_samples", 0))
            a_c = 0.25 if n_c < 6 else 0.08
            cur_c = float(tl["learned_curve"]) if tl.get("learned_curve") is not None else sample_c
            tl["learned_curve"] = round((1.0 - a_c) * cur_c + a_c * sample_c, 2)
            tl["curve_samples"] = n_c + 1

    prev_t_in = tl.get("last_t_in")
    prev_flow_c = tl.get("last_flow_temp")
    prev_comp_util = tl.get("last_comp_util")
    tl["last_flow_temp"] = telemetry.flow_temp_c
    tl["last_elec_kw"] = round(elec_kw, 3)
    tl["last_comp_util"] = telemetry.compressor_util_pct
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

    if telemetry.operating_mode == HeatPumpOperatingMode.COOLING:
        tl["disturbance_reason"] = "Cooling cycle active"
        tl["idle_start_iso"] = None
        tl["cold_start_iso"] = None
        tl["last_status"] = "Paused (Cooling active — EER tracked separately)"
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

    has_comp_gate = (
        telemetry.compressor_speed_rps is not None
        or telemetry.compressor_util_pct is not None
    )
    if has_comp_gate:
        comp_off = (
            (telemetry.compressor_speed_rps is not None and float(telemetry.compressor_speed_rps) <= 0.5)
            or (telemetry.compressor_util_pct is not None and float(telemetry.compressor_util_pct) <= 1.0)
        )
        is_heating_active = (not comp_off) and elec_kw >= 0.12 and eff_therm_kw >= 0.35
    else:
        is_heating_active = elec_kw >= 0.15 and eff_therm_kw >= 0.4

    is_ramping_transient = bool(
        (
            prev_flow_c is not None
            and telemetry.flow_temp_c is not None
            and abs(float(telemetry.flow_temp_c) - float(prev_flow_c)) > 2.5
        )
        or (
            prev_comp_util is not None
            and telemetry.compressor_util_pct is not None
            and float(prev_comp_util) <= 2.0
            and float(telemetry.compressor_util_pct) > 15.0
        )
    )

    if (
        is_heating_active
        and not is_ramping_transient
        and telemetry.operating_mode == HeatPumpOperatingMode.HEATING
        and telemetry.thermal_output_kw is not None
        and telemetry.live_cop is not None
        and elec_kw >= 0.25
        and telemetry.flow_temp_c is not None
        and t_out is not None
    ):
        meas_cop = max(1.0, min(7.5, float(telemetry.live_cop)))
        ds_cop = max(1.2, float(get_profile_cop(profile, float(t_out), float(telemetry.flow_temp_c))))
        ratio_cop = max(0.70, min(1.25, meas_cop / ds_cop))
        n_cop = int(tl.get("cop_trim_samples", 0))
        a_cop = _blend_alpha(n_cop)
        cur_trim = float(tl.get("space_cop_trim", 1.0)) if n_cop > 0 else 1.0
        new_trim = max(_COP_TRIM_MIN, min(_COP_TRIM_MAX, (1.0 - a_cop) * cur_trim + a_cop * ratio_cop))
        tl["space_cop_trim"] = round(new_trim, 3)
        tl["cop_trim_samples"] = n_cop + 1

        ob = _nearest_bin(float(t_out), _COP_OAT_BINS)
        fb = _nearest_bin(float(telemetry.flow_temp_c), _COP_FLOW_BINS)
        cgrid = tl.setdefault("cop_grid", {})
        ckey = f"{ob}_{fb}"
        cell = cgrid.get(ckey) or {"cop": meas_cop, "n": 0}
        cn = int(cell.get("n", 0))
        ca = 0.25 if cn < 6 else 0.10
        cgrid[ckey] = {
            "cop": round((1.0 - ca) * float(cell.get("cop", meas_cop)) + ca * meas_cop, 2) if cn > 0 else round(meas_cop, 2),
            "n": cn + 1,
        }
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

        if not is_ramping_transient and telemetry.flow_temp_c is not None and (telemetry.flow_temp_c - t_in) >= 3.0:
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

    if is_heating_active and not is_ramping_transient and solar_wm2 < 80.0 and prev_t_in is not None and dt_hrs >= 0.05:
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
        "dhw_learning": get_dhw_learning_summary(coordinator),
        "curve_auto_sync": {
            "available": bool(coordinator.config.get(CONF_HP_FLOW_TARGET_BASELINE)),
            "enabled": bool(coordinator.controls.get("hp_curve_auto_sync", True)),
            "learned_curve": tl.get("learned_curve"),
            "samples": int(tl.get("curve_samples", 0)),
        },
        "cop_map": build_real_world_cop_map_payload(coordinator, tl),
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
