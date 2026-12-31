"""Joint 48-hour EV Charge Planner, 2-Parameter Efficiency Learner & 5x5 Thermal/SoC Acceptance Model.

House-Battery-DP-First Layering:
- Pass 1 runs GridIQ's native 48h house-battery DP untouched, giving the house battery first claim
  on off-peak charging, weekly 100% cell balancing, solar-to-battery self-use, and peak exports.
- When a GridIQ Smart or Guest EV is plugged in, `plan_ev_48h` layers EV charging on top of Pass 1:
    * Reserves remaining PhaseAssist fuse/pass-through headroom after Pass 1 house battery charging
      so EV and house battery charge simultaneously in cheap slots without starving the house pack.
    * Only claims surplus solar left over after house load and house battery buffer (`ev_solar_buffer_soc`).
    * Routes around Pass 1 peak export & Saving Session windows.
- Pass 2 re-solves the active pairing DP only when EV solar absorption or urgent AC-Out peak EV
  load interacts with the house battery, keeping RTE, battery wear, and peak exports optimal.
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_EV1_CAPACITY_KWH,
    CONF_EV1_PROFILE,
    CONF_EV2_CAPACITY_KWH,
    CONF_EV2_PROFILE,
    CONF_EV_EXTRA_VEHICLES,
    CONF_EV_PHASE_MODE,
    CONF_EV_WIRING_POSITION,
    CONF_VEHICLE_CAPACITY_KWH,
    CONF_VEHICLE_PROFILE,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    DEFAULT_EV_SOLAR_BUFFER_SOC,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_INVERTER_EFF,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_ROUND_TRIP_EFF,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_SUPPLIER_SMART,
    EV_WIRING_AC_OUT,
    EV_WIRING_SEPARATE_SUPPLY,
    PHASE_SINGLE,
    PHASE_THREE,
)
from .ev_profiles import (
    DEFAULT_EV_AWAKE_KW,
    DEFAULT_EV_CAPACITY_KWH,
    DEFAULT_EV_OBC_EFF,
    EV_PROFILE_CUSTOM,
    get_ev_profile,
    guess_ev_profile_id_from_name,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)
_VOLTAGE_V = 230.0

EV_TEMP_EDGES_C: tuple[float, ...] = (0.0, 5.0, 12.0, 22.0)
EV_TEMP_LABELS: tuple[str, ...] = ("<0°C", "0–5°C", "5–12°C", "12–22°C", ">22°C")
EV_SOC_EDGES_PCT: tuple[float, ...] = (20.0, 70.0, 85.0, 95.0)
EV_SOC_LABELS: tuple[str, ...] = ("0–20%", "20–70%", "70–85%", "85–95%", "95–100%")

EV_PRIOR_5X5: tuple[tuple[float, ...], ...] = (
    (0.76, 0.80, 0.78, 0.70, 0.45),
    (0.86, 0.90, 0.88, 0.78, 0.50),
    (0.95, 0.97, 0.96, 0.85, 0.55),
    (0.99, 1.00, 0.99, 0.88, 0.58),
    (0.95, 0.96, 0.95, 0.84, 0.54),
)

_MIN_AWAKE_KW = 0.05
_MAX_AWAKE_KW = 0.80
_KPACK_CLAMP_FRAC = 0.20
_PASSIVE_MIN_DELTA_SOC_GLOBAL = 15.0
_PASSIVE_MIN_DELTA_SOC_CELL = 4.0
_PASSIVE_MIN_POWER_KW_GLOBAL = 4.5
_PASSIVE_MAX_END_SOC_GLOBAL = 95.0
_PASSIVE_MIN_TEMP_C_GLOBAL = 5.0

CAL_STEP_DELTAS_SOC: tuple[tuple[str, float], ...] = (
    ("high", 6.0),
    ("mid", 5.0),
    ("low", 4.0),
)
CAL_MIN_START_SOC = 20.0
CAL_MAX_START_SOC = 78.0
CAL_ABORT_MAX_SOC = 82.0
CAL_POWER_DEV_ABORT_FRAC = 0.25


def _temp_band_idx(temp_c: float | None) -> int:
    if temp_c is None:
        return 3
    t = float(temp_c)
    for idx, edge in enumerate(EV_TEMP_EDGES_C):
        if t < edge:
            return idx
    return len(EV_TEMP_EDGES_C)


def _soc_band_idx(soc_pct: float | None) -> int:
    if soc_pct is None:
        return 1
    s = float(soc_pct)
    for idx, edge in enumerate(EV_SOC_EDGES_PCT):
        if s < edge:
            return idx
    return len(EV_SOC_EDGES_PCT)


def resolve_vehicle_capacity_and_profile(
    coordinator: GridIQCoordinator,
    vehicle_id: str,
    vehicle_name: str | None = None,
) -> tuple[str, float, float, float]:
    """Return (profile_id, usable_kwh, default_obc_eff, default_awake_kw) for a vehicle."""
    cfg = coordinator.config
    vid = str(vehicle_id or "guest").lower()

    plan_cfg = coordinator.storage.get_ev_plan_config(vid)
    prof_id: str | None = plan_cfg.get("profile_id")
    cap_override = plan_cfg.get("capacity_kwh")

    if vid == "ev1":
        prof_id = prof_id or cfg.get(CONF_EV1_PROFILE)
        if cap_override is None:
            cap_override = cfg.get(CONF_EV1_CAPACITY_KWH)
    elif vid == "ev2":
        prof_id = prof_id or cfg.get(CONF_EV2_PROFILE)
        if cap_override is None:
            cap_override = cfg.get(CONF_EV2_CAPACITY_KWH)
    elif vid.startswith("ev") and vid != "guest":
        extras = cfg.get(CONF_EV_EXTRA_VEHICLES)
        if isinstance(extras, list):
            try:
                idx = int(vid[2:]) - 3
                if 0 <= idx < len(extras) and isinstance(extras[idx], dict):
                    prof_id = prof_id or extras[idx].get(CONF_VEHICLE_PROFILE)
                    if cap_override is None:
                        cap_override = extras[idx].get(CONF_VEHICLE_CAPACITY_KWH)
            except (ValueError, TypeError):
                pass

    if not prof_id or prof_id == EV_PROFILE_CUSTOM:
        guessed = guess_ev_profile_id_from_name(vehicle_name)
        if not prof_id:
            prof_id = guessed

    prof = get_ev_profile(prof_id)
    usable_kwh = prof.usable_kwh
    if cap_override is not None:
        try:
            c_val = float(cap_override)
            if 10.0 <= c_val <= 250.0:
                usable_kwh = round(c_val, 1)
        except (TypeError, ValueError):
            pass

    return prof.profile_id, usable_kwh, prof.default_obc_eff, prof.default_awake_kw


def get_default_ev_plan_config(vehicle_id: str) -> dict[str, Any]:
    """Return clean default per-vehicle 48h charge plan config."""
    is_guest = str(vehicle_id or "").lower() == "guest"
    return {
        "ready_by_mode": "flexible" if is_guest else "daily",
        "ready_by_time": "07:00",
        "ready_by_date": None,
        "add_kwh": 20.0 if is_guest else 25.0,
        "max_price_p": None,
        "strict_max_price": True,
        "profile_id": None,
        "capacity_kwh": None,
    }


def _default_learning_record(
    usable_kwh: float,
    default_obc_eff: float = DEFAULT_EV_OBC_EFF,
    default_awake_kw: float = DEFAULT_EV_AWAKE_KW,
) -> dict[str, Any]:
    spec_kpack = round(usable_kwh / max(0.75, default_obc_eff), 2)
    return {
        "k_pack_kwh": spec_kpack,
        "spec_k_pack_kwh": spec_kpack,
        "p_awake_kw": round(default_awake_kw, 3),
        "usable_kwh": round(usable_kwh, 1),
        "sessions_learned": 0,
        "calibrated": False,
        "last_calibrated_iso": None,
        "points": [],
        "grid_5x5": [[round(v, 3) for v in row] for row in EV_PRIOR_5X5],
        "counts_5x5": [[0 for _ in range(5)] for _ in range(5)],
    }


def get_ev_learning_record(
    coordinator: GridIQCoordinator,
    vehicle_id: str,
    vehicle_name: str | None = None,
) -> dict[str, Any]:
    """Return initialized per-vehicle 2-parameter + 5x5 learning record."""
    _, usable_kwh, obc_eff, awake_kw = resolve_vehicle_capacity_and_profile(
        coordinator, vehicle_id, vehicle_name
    )
    raw = coordinator.storage.get_ev_learning(vehicle_id)
    base = _default_learning_record(usable_kwh, obc_eff, awake_kw)
    if not isinstance(raw, dict) or not raw:
        return base

    out = dict(base)
    out["spec_k_pack_kwh"] = base["spec_k_pack_kwh"]
    out["usable_kwh"] = base["usable_kwh"]
    for k in ("k_pack_kwh", "p_awake_kw", "sessions_learned", "calibrated", "last_calibrated_iso"):
        if raw.get(k) is not None:
            out[k] = raw[k]
    if isinstance(raw.get("points"), list):
        out["points"] = list(raw["points"][-24:])
    if isinstance(raw.get("grid_5x5"), list) and len(raw["grid_5x5"]) == 5:
        rows_g = [
            [round(max(0.25, min(1.05, float(c))), 3) for c in row[:5]]
            for row in raw["grid_5x5"]
            if isinstance(row, list) and len(row) >= 5
        ]
        if len(rows_g) == 5:
            out["grid_5x5"] = rows_g
    if isinstance(raw.get("counts_5x5"), list) and len(raw["counts_5x5"]) == 5:
        rows_c = [
            [max(0, int(c)) for c in row[:5]]
            for row in raw["counts_5x5"]
            if isinstance(row, list) and len(row) >= 5
        ]
        if len(rows_c) == 5:
            out["counts_5x5"] = rows_c

    spec_k = float(out["spec_k_pack_kwh"])
    out["k_pack_kwh"] = round(
        max(spec_k * (1.0 - _KPACK_CLAMP_FRAC), min(spec_k * (1.0 + _KPACK_CLAMP_FRAC), float(out["k_pack_kwh"]))),
        2,
    )
    out["p_awake_kw"] = round(
        max(_MIN_AWAKE_KW, min(_MAX_AWAKE_KW, float(out["p_awake_kw"]))),
        3,
    )
    return out


def fit_two_param_efficiency(
    points: list[dict[str, Any]],
    *,
    spec_k_pack_kwh: float,
    prior_awake_kw: float = DEFAULT_EV_AWAKE_KW,
) -> tuple[float, float, bool]:
    """Fit P_wall = K_pack * r_soc + P_awake safely with physical clamps."""
    valid: list[tuple[float, float]] = []
    for pt in points:
        try:
            p = float(pt["p_wall_kw"])
            r = float(pt["r_soc_per_hr"])
        except (KeyError, TypeError, ValueError):
            continue
        if p >= 0.8 and r > 0.002:
            valid.append((p, r))

    k_lo = spec_k_pack_kwh * (1.0 - _KPACK_CLAMP_FRAC)
    k_hi = spec_k_pack_kwh * (1.0 + _KPACK_CLAMP_FRAC)
    if not valid:
        return round(spec_k_pack_kwh, 2), round(prior_awake_kw, 3), False

    powers = [p for p, _ in valid]
    p_spread = max(powers) - min(powers)

    if len(valid) >= 3 and p_spread >= 2.5:
        n = float(len(valid))
        mean_r = sum(r for _, r in valid) / n
        mean_p = sum(p for p, _ in valid) / n
        var_r = sum((r - mean_r) ** 2 for _, r in valid)
        if var_r > 1e-8:
            cov_rp = sum((r - mean_r) * (p - mean_p) for p, r in valid)
            k_fit = cov_rp / var_r
            a_fit = mean_p - (k_fit * mean_r)
            a_clamped = max(_MIN_AWAKE_KW, min(_MAX_AWAKE_KW, a_fit))
            if abs(a_clamped - a_fit) > 1e-6:
                k_fit = sum((p - a_clamped) * r for p, r in valid) / sum(r * r for _, r in valid)
            k_clamped = max(k_lo, min(k_hi, k_fit))
            return round(k_clamped, 2), round(a_clamped, 3), True

    a_fixed = max(_MIN_AWAKE_KW, min(_MAX_AWAKE_KW, prior_awake_kw))
    slopes = [(p - a_fixed) / r for p, r in valid if p > a_fixed + 0.3]
    if not slopes:
        return round(spec_k_pack_kwh, 2), round(a_fixed, 3), False
    k_mean = sum(slopes) / len(slopes)
    k_clamped = max(k_lo, min(k_hi, k_mean))
    return round(k_clamped, 2), round(a_fixed, 3), False


def get_effective_acceptance_5x5(
    learning_rec: dict[str, Any],
    temp_c: float | None,
    soc_pct: float | None,
) -> float:
    """Return effective acceptance multiplier (0.25-1.05) blended smoothly from 5x5 grid."""
    t_idx = _temp_band_idx(temp_c)
    s_idx = _soc_band_idx(soc_pct)
    grid = learning_rec.get("grid_5x5") or EV_PRIOR_5X5
    counts = learning_rec.get("counts_5x5") or [[0] * 5 for _ in range(5)]

    val = float(grid[t_idx][s_idx])
    cnt = int(counts[t_idx][s_idx])
    if cnt >= 2:
        return max(0.25, min(1.05, val))

    prior_val = float(EV_PRIOR_5X5[t_idx][s_idx])
    num = prior_val * 2.0 + (val * cnt * 2.0)
    den = 2.0 + (cnt * 2.0)
    for dt in (-1, 0, 1):
        for ds in (-1, 0, 1):
            if dt == 0 and ds == 0:
                continue
            nt, ns = t_idx + dt, s_idx + ds
            if 0 <= nt < 5 and 0 <= ns < 5 and int(counts[nt][ns]) > 0:
                n_prior = max(0.25, float(EV_PRIOR_5X5[nt][ns]))
                n_obs = float(grid[nt][ns])
                scaled = prior_val * (n_obs / n_prior)
                w = 0.7 if (dt == 0 or ds == 0) else 0.35
                num += scaled * w
                den += w
    return max(0.25, min(1.05, num / max(1e-6, den)))


def estimate_ev_efficiency_at_power(
    learning_rec: dict[str, Any],
    p_wall_kw: float,
    *,
    temp_c: float | None = 15.0,
    soc_pct: float | None = 50.0,
) -> float:
    """Return total wall-to-battery efficiency (0.35-0.97) at p_wall_kw."""
    p = max(0.5, float(p_wall_kw))
    usable = max(10.0, float(learning_rec.get("usable_kwh") or DEFAULT_EV_CAPACITY_KWH))
    k_pack = max(10.0, float(learning_rec.get("k_pack_kwh") or (usable / DEFAULT_EV_OBC_EFF)))
    p_awake = max(_MIN_AWAKE_KW, min(_MAX_AWAKE_KW, float(learning_rec.get("p_awake_kw") or DEFAULT_EV_AWAKE_KW)))
    obc_eff = min(0.98, max(0.65, usable / k_pack))
    acc = get_effective_acceptance_5x5(learning_rec, temp_c, soc_pct)
    net_power = max(0.05, (p - p_awake) * obc_eff)
    temp_pen = min(1.0, acc / max(0.25, float(EV_PRIOR_5X5[3][_soc_band_idx(soc_pct)])))
    eff = (net_power * temp_pen) / p
    return round(max(0.35, min(0.97, eff)), 4)


def estimate_ev_charge_time_and_grid_kwh(
    learning_rec: dict[str, Any],
    *,
    start_soc_pct: float,
    target_soc_pct: float,
    p_wall_kw: float,
    temp_c: float | None = 15.0,
) -> tuple[float, float]:
    """Integrate charge time (hours) and grid kWh across 5% SoC steps using 2-param + 5x5 model."""
    s0 = max(0.0, min(100.0, float(start_soc_pct)))
    s1 = max(s0, min(100.0, float(target_soc_pct)))
    if s1 <= s0 + 0.1:
        return 0.0, 0.0

    k_pack = max(10.0, float(learning_rec.get("k_pack_kwh") or (DEFAULT_EV_CAPACITY_KWH / DEFAULT_EV_OBC_EFF)))
    p_awake = max(_MIN_AWAKE_KW, min(_MAX_AWAKE_KW, float(learning_rec.get("p_awake_kw") or DEFAULT_EV_AWAKE_KW)))
    p_base = max(1.0, float(p_wall_kw))

    total_hrs = 0.0
    total_grid_kwh = 0.0
    cur = s0
    while cur < s1 - 1e-6:
        nxt = min(s1, cur + 5.0)
        mid = 0.5 * (cur + nxt)
        ds_frac = (nxt - cur) / 100.0
        acc = get_effective_acceptance_5x5(learning_rec, temp_c, mid)
        if mid >= 85.0:
            eff_wall = max(p_awake + 0.4, p_base * acc)
            eff_net = max(0.25, eff_wall - p_awake)
        else:
            eff_wall = p_base
            eff_net = max(0.25, (p_base - p_awake) * acc)
        dt_h = (k_pack * ds_frac) / eff_net
        total_hrs += dt_h
        total_grid_kwh += eff_wall * dt_h
        cur = nxt

    return round(total_hrs, 2), round(total_grid_kwh, 2)


def record_passive_ev_learning_sample(
    coordinator: GridIQCoordinator,
    *,
    vehicle_id: str,
    vehicle_name: str,
    start_soc_pct: float,
    end_soc_pct: float,
    grid_kwh: float,
    duration_hrs: float,
    avg_power_kw: float,
    temp_c: float | None,
) -> dict[str, Any] | None:
    """Update per-vehicle 5x5 grid and (when cleanly gated) 2-parameter efficiency model."""
    delta_soc = float(end_soc_pct) - float(start_soc_pct)
    if delta_soc < _PASSIVE_MIN_DELTA_SOC_CELL or duration_hrs < 0.15 or avg_power_kw < 1.0 or grid_kwh < 0.5:
        return None

    rec = get_ev_learning_record(coordinator, vehicle_id, vehicle_name)
    r_soc = (delta_soc / 100.0) / duration_hrs
    soc_mid = 0.5 * (start_soc_pct + end_soc_pct)
    t_idx = _temp_band_idx(temp_c)
    s_idx = _soc_band_idx(soc_mid)

    k_pack = float(rec["k_pack_kwh"])
    p_awake = float(rec["p_awake_kw"])
    expected_r = max(0.005, (avg_power_kw - p_awake) / max(10.0, k_pack))
    obs_acc = max(0.30, min(1.05, r_soc / expected_r))
    prior_cell = float(EV_PRIOR_5X5[t_idx][s_idx])
    obs_acc = max(prior_cell * 0.70, min(min(1.05, prior_cell * 1.30), obs_acc))
    old_cell = float(rec["grid_5x5"][t_idx][s_idx])
    old_cnt = int(rec["counts_5x5"][t_idx][s_idx])
    alpha = 0.35 if old_cnt < 3 else 0.20
    rec["grid_5x5"][t_idx][s_idx] = round(((1.0 - alpha) * old_cell) + (alpha * obs_acc), 3)
    rec["counts_5x5"][t_idx][s_idx] = old_cnt + 1

    clean_global = (
        delta_soc >= _PASSIVE_MIN_DELTA_SOC_GLOBAL
        and avg_power_kw >= _PASSIVE_MIN_POWER_KW_GLOBAL
        and end_soc_pct <= _PASSIVE_MAX_END_SOC_GLOBAL
        and (temp_c is None or float(temp_c) >= _PASSIVE_MIN_TEMP_C_GLOBAL)
    )
    if clean_global:
        rec["points"].append(
            {
                "p_wall_kw": round(avg_power_kw, 2),
                "r_soc_per_hr": round(r_soc, 5),
                "temp_c": round(float(temp_c), 1) if temp_c is not None else None,
                "soc_mid": round(soc_mid, 1),
                "source": "passive",
            }
        )
        rec["points"] = rec["points"][-24:]
        k_new, a_new, _ = fit_two_param_efficiency(
            rec["points"],
            spec_k_pack_kwh=float(rec["spec_k_pack_kwh"]),
            prior_awake_kw=float(rec["p_awake_kw"]),
        )
        ema = 0.35 if int(rec["sessions_learned"]) < 3 else 0.20
        rec["k_pack_kwh"] = round(((1.0 - ema) * float(rec["k_pack_kwh"])) + (ema * k_new), 2)
        rec["p_awake_kw"] = round(((1.0 - ema) * float(rec["p_awake_kw"])) + (ema * a_new), 3)
        rec["sessions_learned"] = int(rec["sessions_learned"]) + 1

    coordinator.storage.set_ev_learning(vehicle_id, rec)
    return rec


def build_ev_learning_summary(
    coordinator: GridIQCoordinator,
    vehicle_id: str,
    vehicle_name: str,
    *,
    ev_phases: int = 3,
    veh_max_amps: int = 32,
    outdoor_temp_c: float | None = None,
) -> dict[str, Any]:
    """Build compact UI + LLM learning & 5x5 surface payload for one vehicle."""
    rec = get_ev_learning_record(coordinator, vehicle_id, vehicle_name)
    cal = coordinator.storage.get_ev_calibration()
    cal_for_this = cal if str(cal.get("vehicle_id") or "") == str(vehicle_id) else {"state": "idle"}

    amp_points = sorted({6, min(16, veh_max_amps), min(32, veh_max_amps)})
    eff_curve = []
    for amps in amp_points:
        p_kw = round((amps * _VOLTAGE_V * ev_phases) / 1000.0, 2)
        eff_pct = round(
            estimate_ev_efficiency_at_power(rec, p_kw, temp_c=outdoor_temp_c, soc_pct=50.0) * 100.0,
            1,
        )
        eff_curve.append({"amps": amps, "kw": p_kw, "eff_pct": eff_pct})

    ref_kw = round((min(veh_max_amps, 16 if ev_phases == 3 else 32) * _VOLTAGE_V * ev_phases) / 1000.0, 2)
    ref_eff_pct = round(
        estimate_ev_efficiency_at_power(rec, ref_kw, temp_c=15.0, soc_pct=50.0) * 100.0,
        1,
    )
    measured_cells = sum(1 for row in rec["counts_5x5"] for c in row if int(c) > 0)

    return {
        "vehicle_id": vehicle_id,
        "vehicle_name": vehicle_name,
        "usable_kwh": rec["usable_kwh"],
        "k_pack_kwh": rec["k_pack_kwh"],
        "p_awake_kw": rec["p_awake_kw"],
        "ref_eff_pct": ref_eff_pct,
        "sessions_learned": int(rec["sessions_learned"]),
        "calibrated": bool(rec["calibrated"]),
        "last_calibrated_iso": rec.get("last_calibrated_iso"),
        "measured_cells": measured_cells,
        "total_cells": 25,
        "temp_labels": list(EV_TEMP_LABELS),
        "soc_labels": list(EV_SOC_LABELS),
        "grid_5x5": rec["grid_5x5"],
        "counts_5x5": rec["counts_5x5"],
        "eff_curve": eff_curve,
        "calibration": cal_for_this,
    }


def compute_calibration_amp_steps(
    charger_min_amps: int,
    max_amps: int,
    ev_phases: int,
) -> tuple[int, int, int]:
    """Compute (high_a, mid_a, low_a) calibration current steps with good power spread."""
    hi = max(charger_min_amps + 4, int(max_amps))
    lo = max(charger_min_amps, 8 if ev_phases == 1 else 6)
    if lo >= hi - 2:
        lo = charger_min_amps
    mid = max(lo + 1, min(hi - 1, int(round((hi + lo) / 2.0))))
    return hi, mid, lo


def arm_ev_calibration(
    coordinator: GridIQCoordinator,
    *,
    vehicle_id: str,
    vehicle_name: str,
    run_now: bool = False,
    charger_min_amps: int = DEFAULT_EV_MIN_AMPS,
    max_amps: int = DEFAULT_EV_MAX_AMPS,
    ev_phases: int = 3,
    supports_current_modulation: bool = True,
    has_live_soc: bool = True,
    live_soc_pct: float | None = None,
) -> dict[str, Any]:
    """Arm (or immediately start) the edge-triggered High->Mid->Low EV calibration routine."""
    if not supports_current_modulation:
        return {"ok": False, "error": "Charger does not support live current modulation (required for multi-power calibration)."}
    if not has_live_soc:
        return {"ok": False, "error": "Selected vehicle needs a live SoC sensor to calibrate."}
    if live_soc_pct is not None and not (CAL_MIN_START_SOC <= live_soc_pct <= CAL_MAX_START_SOC):
        return {
            "ok": False,
            "error": f"Vehicle SoC ({live_soc_pct:.0f}%) must be between {int(CAL_MIN_START_SOC)}% and {int(CAL_MAX_START_SOC)}% to avoid top-end taper.",
        }

    hi, mid, lo = compute_calibration_amp_steps(charger_min_amps, max_amps, ev_phases)
    state = {
        "state": "armed",
        "run_now": bool(run_now),
        "vehicle_id": str(vehicle_id),
        "vehicle_name": str(vehicle_name),
        "steps_amps": {"high": hi, "mid": mid, "low": lo},
        "current_step": None,
        "step_start_soc": None,
        "step_start_ts": None,
        "step_grid_kwh": 0.0,
        "warmup_start_soc": None,
        "completed_steps": [],
        "armed_iso": dt_util.now().isoformat(timespec="seconds"),
        "message": (
            f"Starting multi-power calibration now ({hi}A → {mid}A → {lo}A) — pinning initial SoC edge."
            if run_now
            else f"Armed for next off-peak window ({hi}A → {mid}A → {lo}A, ~15% SoC total)."
        ),
    }
    coordinator.storage.set_ev_calibration(state)
    return {"ok": True, "calibration": state}


def cancel_ev_calibration(
    coordinator: GridIQCoordinator, reason: str = "Cancelled by user."
) -> dict[str, Any]:
    """Cancel an armed or running EV calibration cleanly."""
    state = {"state": "idle", "vehicle_id": None, "message": reason}
    coordinator.storage.set_ev_calibration(state)
    return {"ok": True, "calibration": state}


def step_ev_calibration_machine(
    coordinator: GridIQCoordinator,
    *,
    now_ts: float,
    dt_s: float,
    charger_connected: bool,
    detected_veh: dict[str, Any] | None,
    ev_power_kw: float,
    ev_phases: int,
    in_offpeak: bool,
    free_energy_active: bool,
    phase_assist_throttled: bool,
    outdoor_temp_c: float | None,
    is_supplier_slot_active: bool,
) -> tuple[bool, int, str, str, bool]:
    """Advance active/armed EV calibration state machine."""
    cal = coordinator.storage.get_ev_calibration()
    st = str(cal.get("state") or "idle")
    if st not in ("armed", "warmup", "step_high", "step_mid", "step_low"):
        return False, 0, "", "", False

    target_vid = str(cal.get("vehicle_id") or "")
    run_now = bool(cal.get("run_now", False))
    steps_amps = cal.get("steps_amps") or {"high": 32, "mid": 16, "low": 8}

    def _abort(msg: str) -> tuple[bool, int, str, str, bool]:
        cal["state"] = "aborted"
        cal["message"] = msg
        coordinator.storage.set_ev_calibration(cal)
        return False, 0, "", msg, True

    if not charger_connected:
        if st == "armed":
            return False, 0, "", "", False
        return _abort("EV calibration aborted: vehicle unplugged.")

    if detected_veh is None or str(detected_veh.get("id")) != target_vid:
        if st == "armed":
            return False, 0, "", "", False
        return _abort("EV calibration aborted: different vehicle detected.")

    live_soc = detected_veh.get("soc_pct")
    if live_soc is None:
        if st == "armed":
            return False, 0, "", "", False
        return _abort("EV calibration aborted: live vehicle SoC became unavailable.")
    soc = float(live_soc)

    if st == "armed":
        if is_supplier_slot_active and not in_offpeak:
            return False, 0, "", "", False
        if not (run_now or in_offpeak or free_energy_active):
            return False, 0, "", "", False
        if not (CAL_MIN_START_SOC <= soc <= CAL_MAX_START_SOC):
            return _abort(
                f"EV calibration aborted: SoC {soc:.0f}% outside {int(CAL_MIN_START_SOC)}–{int(CAL_MAX_START_SOC)}% linear window."
            )
        cal["state"] = "warmup"
        cal["current_step"] = "warmup"
        cal["warmup_start_soc"] = soc
        cal["step_start_ts"] = now_ts
        cal["step_grid_kwh"] = 0.0
        cal["completed_steps"] = []
        hi_a = int(steps_amps.get("high", 32))
        cal["message"] = f"Warm-up at {hi_a}A — waiting for next +1% SoC tick to pin exact edge (now {soc:.0f}%)."
        coordinator.storage.set_ev_calibration(cal)
        return True, hi_a, "EV Calibration (Warm-Up)", cal["message"], True

    if phase_assist_throttled:
        return _abort("EV calibration aborted: PhaseAssist Tier 2 intervened to protect main fuse.")
    if soc >= CAL_ABORT_MAX_SOC:
        return _abort(f"EV calibration aborted: reached {soc:.0f}% SoC (entering top-end taper zone).")
    if not (run_now or in_offpeak or free_energy_active):
        return _abort("EV calibration aborted: off-peak window ended before completion.")

    if st == "warmup":
        hi_a = int(steps_amps.get("high", 32))
        ws = float(cal.get("warmup_start_soc") or soc)
        if soc >= ws + 1.0:
            cal["state"] = "step_high"
            cal["current_step"] = "high"
            cal["step_start_soc"] = soc
            cal["step_start_ts"] = now_ts
            cal["step_grid_kwh"] = 0.0
            cal["message"] = f"Step 1/3 (High {hi_a}A): pinned edge at {soc:.0f}%, targeting {soc + 6.0:.0f}%."
            coordinator.storage.set_ev_calibration(cal)
            return True, hi_a, f"EV Calibration 1/3 ({hi_a}A)", cal["message"], True
        if now_ts - float(cal.get("step_start_ts") or now_ts) > 2700.0:
            return _abort("EV calibration aborted: no SoC tick received after 45 min warm-up.")
        return True, hi_a, "EV Calibration (Warm-Up)", str(cal.get("message") or ""), False

    step_key = st.replace("step_", "")
    step_idx = {"high": 0, "mid": 1, "low": 2}[step_key]
    step_amps = int(steps_amps.get(step_key, 16))
    req_delta = float(CAL_STEP_DELTAS_SOC[step_idx][1])
    expected_kw = (step_amps * _VOLTAGE_V * ev_phases) / 1000.0

    if dt_s > 0 and ev_power_kw > 0.1:
        cal["step_grid_kwh"] = float(cal.get("step_grid_kwh") or 0.0) + ((ev_power_kw * dt_s) / 3600.0)

    elapsed_s = max(0.0, now_ts - float(cal.get("step_start_ts") or now_ts))
    if elapsed_s >= 90.0 and expected_kw >= 1.5 and ev_power_kw > 0.1:
        if abs(ev_power_kw - expected_kw) / expected_kw > CAL_POWER_DEV_ABORT_FRAC:
            return _abort(
                f"EV calibration aborted: measured {ev_power_kw:.1f} kW deviated >25% from {expected_kw:.1f} kW target."
            )

    start_soc = float(cal.get("step_start_soc") or soc)
    gained = soc - start_soc
    if gained >= req_delta:
        dur_hrs = max(0.02, elapsed_s / 3600.0)
        step_kwh = float(cal.get("step_grid_kwh") or 0.0)
        avg_p = (step_kwh / dur_hrs) if step_kwh > 0.05 else max(ev_power_kw, expected_kw)
        r_soc = (gained / 100.0) / dur_hrs
        completed = list(cal.get("completed_steps") or [])
        completed.append(
            {
                "step": step_key,
                "amps": step_amps,
                "p_wall_kw": round(avg_p, 2),
                "r_soc_per_hr": round(r_soc, 5),
                "gained_soc": round(gained, 1),
                "duration_min": round(dur_hrs * 60.0, 1),
                "grid_kwh": round(step_kwh, 2),
            }
        )
        cal["completed_steps"] = completed

        if step_idx < 2:
            next_key = CAL_STEP_DELTAS_SOC[step_idx + 1][0]
            next_amps = int(steps_amps.get(next_key, 8))
            next_req = float(CAL_STEP_DELTAS_SOC[step_idx + 1][1])
            cal["state"] = f"step_{next_key}"
            cal["current_step"] = next_key
            cal["step_start_soc"] = soc
            cal["step_start_ts"] = now_ts
            cal["step_grid_kwh"] = 0.0
            cal["message"] = (
                f"Step {step_idx + 2}/3 ({next_key.title()} {next_amps}A): "
                f"edge pinned at {soc:.0f}%, targeting {soc + next_req:.0f}%."
            )
            coordinator.storage.set_ev_calibration(cal)
            return True, next_amps, f"EV Calibration {step_idx + 2}/3 ({next_amps}A)", cal["message"], True

        rec = get_ev_learning_record(coordinator, target_vid, str(cal.get("vehicle_name") or ""))
        k_fit, a_fit, separated = fit_two_param_efficiency(
            completed,
            spec_k_pack_kwh=float(rec["spec_k_pack_kwh"]),
            prior_awake_kw=float(rec["p_awake_kw"]),
        )
        rec["k_pack_kwh"] = k_fit
        rec["p_awake_kw"] = a_fit
        rec["calibrated"] = True
        rec["sessions_learned"] = max(int(rec["sessions_learned"]) + 1, 3)
        rec["last_calibrated_iso"] = dt_util.now().isoformat(timespec="seconds")
        rec["points"] = (list(rec.get("points") or []) + completed)[-24:]
        t_idx = _temp_band_idx(outdoor_temp_c)
        s_idx = _soc_band_idx(soc - 5.0)
        rec["counts_5x5"][t_idx][s_idx] = max(1, int(rec["counts_5x5"][t_idx][s_idx]) + 1)
        coordinator.storage.set_ev_learning(target_vid, rec)

        eff_hi = round(
            estimate_ev_efficiency_at_power(rec, completed[0]["p_wall_kw"], temp_c=outdoor_temp_c, soc_pct=50.0) * 100.0,
            1,
        )
        cal["state"] = "complete"
        cal["current_step"] = None
        cal["result"] = {
            "k_pack_kwh": k_fit,
            "p_awake_kw": a_fit,
            "eff_high_pct": eff_hi,
            "separated_both_params": separated,
        }
        cal["message"] = (
            f"Calibration complete: K_pack {k_fit:.1f} kWh · Awake {a_fit:.2f} kW · "
            f"Eff {eff_hi:.0f}% at {completed[0]['amps']}A."
        )
        coordinator.storage.set_ev_calibration(cal)
        return False, 0, "", cal["message"], True

    status = f"EV Calibration {step_idx + 1}/3 ({step_amps}A)"
    msg = f"Step {step_idx + 1}/3 ({step_key.title()} {step_amps}A): {soc:.0f}% → {start_soc + req_delta:.0f}% (+{gained:.0f}/{req_delta:.0f}%)."
    cal["message"] = msg
    return True, step_amps, status, msg, False


def resolve_ready_by_deadline(
    plan_cfg: dict[str, Any],
    now_naive: datetime.datetime,
    horizon_end: datetime.datetime,
) -> tuple[datetime.datetime | None, str, str, bool]:
    """Resolve Ready-By deadline from Daily / One-Shot Date / Flexible mode."""
    mode = str(plan_cfg.get("ready_by_mode") or "daily").strip().lower()
    if mode not in ("daily", "date", "flexible"):
        mode = "daily"
    raw_t = str(plan_cfg.get("ready_by_time") or "07:00").strip()
    try:
        hh, mm = [int(p) for p in raw_t.split(":")[:2]]
        hh = max(0, min(23, hh))
        mm = 30 if mm >= 30 else 0
    except (ValueError, TypeError):
        hh, mm = 7, 0

    if mode == "flexible":
        return None, "flexible", "Flexible (Cheap / Off-Peak Only)", False

    if mode == "date":
        raw_d = str(plan_cfg.get("ready_by_date") or "").strip()
        try:
            d_obj = datetime.date.fromisoformat(raw_d)
            dt_cand = datetime.datetime(d_obj.year, d_obj.month, d_obj.day, hh, mm)
            if dt_cand <= now_naive:
                mode = "daily"
                expired = True
            else:
                clamped = min(horizon_end, dt_cand)
                hrs_away = max(0.5, (clamped - now_naive).total_seconds() / 3600.0)
                lbl = f"{dt_cand.strftime('%a %d %b, %H:%M')} ({hrs_away:.0f}h window)"
                return clamped, "date", lbl, False
        except (ValueError, TypeError):
            mode = "daily"
            expired = True
    else:
        expired = False

    cand_today = now_naive.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if cand_today <= now_naive + datetime.timedelta(minutes=5):
        cand_next = cand_today + datetime.timedelta(days=1)
    else:
        cand_next = cand_today
    clamped = min(horizon_end, cand_next)
    hrs_away = max(0.5, (clamped - now_naive).total_seconds() / 3600.0)
    day_word = "Today" if cand_next.date() == now_naive.date() else "Tomorrow"
    lbl = f"{day_word}, {cand_next.strftime('%H:%M')} (Daily · {hrs_away:.0f}h window)"
    return clamped, "daily", lbl, expired


def _compute_phase_headroom_kw(
    coordinator: GridIQCoordinator,
    base_home_kw: float,
    ev_phases: int,
    wiring_pos: str,
    *,
    house_batt_chg_kw: float = 0.0,
) -> float | None:
    """Return remaining EV power ceiling (kW) after house load and prioritized Pass 1 house battery charge."""
    if wiring_pos == EV_WIRING_SEPARATE_SUPPLY:
        return None
    controls = coordinator.controls
    margin = max(50.0, min(100.0, float(controls.get("phase_assist_margin_pct", 90.0) or 90.0))) / 100.0
    fuse_a = float(controls.get("main_fuse_amps", 0.0) or 0.0)
    pass_a = float(controls.get("inverter_passthrough_amps", 0.0) or 0.0)

    per_phase_limits: list[float] = []
    if fuse_a > 0.0:
        per_phase_limits.append((fuse_a * _VOLTAGE_V / 1000.0) * margin)
    if pass_a > 0.0 and wiring_pos == EV_WIRING_AC_OUT:
        per_phase_limits.append((pass_a * _VOLTAGE_V / 1000.0) * margin)
    if not per_phase_limits:
        return None

    soft_phase_kw = min(per_phase_limits)
    total_site_kw = soft_phase_kw * float(ev_phases)
    return max(0.0, total_site_kw - max(0.0, base_home_kw) - max(0.0, house_batt_chg_kw))


def plan_ev_48h(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    start_sim_dt: datetime.datetime,
    slot_minutes: int,
    t_now: int,
    import_p: list[float],
    export_p: list[float],
    offpeak_mask: list[bool],
    free_session_horizon: list[bool],
    intelligent_slot_horizon: list[bool],
    solar_horizon: list[float],
    load_horizon: list[float],
    outdoor_temp_horizon: list[float],
    pass1_rows: list[dict[str, Any]] | None = None,
    charger_connected: bool = False,
    detected_veh: dict[str, Any] | None = None,
    is_guest: bool = False,
    session_kwh: float = 0.0,
    charger_min_amps: int = DEFAULT_EV_MIN_AMPS,
    charger_max_amps: int = DEFAULT_EV_MAX_AMPS,
) -> dict[str, Any]:
    """Plan optimal 48-hour EV charging slots layered cleanly on top of Pass 1 House Battery DP."""
    sm = 15 if int(slot_minutes) == 15 else 30
    slot_hrs = sm / 60.0
    num_slots = len(import_p)
    horizon_end = start_sim_dt + datetime.timedelta(minutes=sm * num_slots)
    now_naive = now.replace(tzinfo=None) if now.tzinfo is not None else now

    cfg = coordinator.config
    controls = coordinator.controls
    ev_phase_mode = str(cfg.get(CONF_EV_PHASE_MODE) or PHASE_THREE)
    ev_phases = 1 if ev_phase_mode == PHASE_SINGLE else 3
    wiring_pos = str(cfg.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
    solar_buf_soc = float(controls.get("ev_solar_buffer_soc", DEFAULT_EV_SOLAR_BUFFER_SOC) or DEFAULT_EV_SOLAR_BUFFER_SOC)

    slot_ev_grid_kw = [0.0] * num_slots
    slot_ev_solar_kw = [0.0] * num_slots
    slot_ev_ac_out_peak_kw = [0.0] * num_slots
    slot_ev_source = [""] * num_slots

    future_indices = [i for i in range(max(0, t_now), num_slots)]
    next_preview: dict[str, Any] | None = None
    if future_indices:
        min_future_p = min(
            0.0 if free_session_horizon[i] else float(import_p[i])
            for i in future_indices
        )
        cheap_idxs = [
            i for i in future_indices
            if (0.0 if free_session_horizon[i] else float(import_p[i])) <= (min_future_p + 0.5)
        ]
        if cheap_idxs:
            first_i = cheap_idxs[0]
            end_i = first_i
            while (end_i + 1) in cheap_idxs and (end_i - first_i) < (12 if sm == 30 else 24):
                end_i += 1
            s_dt = start_sim_dt + datetime.timedelta(minutes=sm * first_i)
            e_dt = start_sim_dt + datetime.timedelta(minutes=sm * (end_i + 1))
            next_preview = {
                "start": s_dt.isoformat(),
                "end": e_dt.isoformat(),
                "label": f"{s_dt.strftime('%a %H:%M')}–{e_dt.strftime('%H:%M')} @ {min_future_p:.1f}p/kWh",
                "rate_p": round(min_future_p, 2),
            }

    if not charger_connected or (detected_veh is None and not is_guest):
        return {
            "active": False,
            "plugged_in": False,
            "active_now": False,
            "active_slot": None,
            "vehicle_id": None,
            "vehicle_name": "Disconnected",
            "control_mode": None,
            "ready_by_mode": None,
            "ready_by_iso": None,
            "ready_by_label": None,
            "needed_kwh": 0.0,
            "planned_kwh": 0.0,
            "shortfall_kwh": 0.0,
            "est_cost_gbp": 0.0,
            "avg_rate_p": None,
            "max_price_p": None,
            "strict_max_price": True,
            "planned_slots": [],
            "slot_ev_grid_kw": slot_ev_grid_kw,
            "slot_ev_solar_kw": slot_ev_solar_kw,
            "slot_ev_ac_out_peak_kw": slot_ev_ac_out_peak_kw,
            "slot_ev_source": slot_ev_source,
            "next_cheapest_preview": next_preview,
            "summary": (
                f"No EV plugged in · Next cheapest window: {next_preview['label']}"
                if next_preview
                else "No EV plugged in."
            ),
        }

    veh_id = "guest" if is_guest else str(detected_veh["id"])
    veh_name = "Guest" if is_guest else str(detected_veh.get("name") or "EV")
    veh_control = EV_CONTROL_GRIDIQ if is_guest else str(detected_veh.get("control") or EV_CONTROL_GRIDIQ)
    is_supplier = veh_control in (EV_CONTROL_SUPPLIER_SMART, "octopus_iog")
    veh_max_amps = (
        charger_max_amps
        if is_guest
        else min(charger_max_amps, int(detected_veh.get("max_amps") or charger_max_amps))
    )
    veh_max_kw = (veh_max_amps * _VOLTAGE_V * ev_phases) / 1000.0
    min_solar_kw = (charger_min_amps * _VOLTAGE_V * ev_phases) / 1000.0

    if is_supplier:
        planned_slots: list[dict[str, Any]] = []
        tot_kwh = 0.0
        tot_cost_p = 0.0
        for idx in range(max(0, t_now), num_slots):
            if intelligent_slot_horizon[idx]:
                home_kw = load_horizon[idx] / slot_hrs
                p1_row = pass1_rows[idx] if (pass1_rows and idx < len(pass1_rows)) else None
                p1_chg_kw = float(p1_row.get("kw") or 0.0) if (p1_row and p1_row.get("state") == "📥") else 0.0
                pa_kw = _compute_phase_headroom_kw(
                    coordinator, home_kw, ev_phases, wiring_pos, house_batt_chg_kw=p1_chg_kw
                )
                slot_kw = min(veh_max_kw, pa_kw) if pa_kw is not None else veh_max_kw
                if slot_kw >= min_solar_kw * 0.9:
                    kwh_s = round(slot_kw * slot_hrs, 2)
                    p_r = min(import_p[: min(len(import_p), 1440 // sm)]) if import_p else 7.0
                    slot_ev_grid_kw[idx] = round(slot_kw, 2)
                    slot_ev_source[idx] = "supplier_smart"
                    s_dt = start_sim_dt + datetime.timedelta(minutes=sm * idx)
                    e_dt = s_dt + datetime.timedelta(minutes=sm)
                    amps_s = max(charger_min_amps, min(veh_max_amps, int(round((slot_kw * 1000.0) / (_VOLTAGE_V * ev_phases)))))
                    planned_slots.append(
                        {
                            "slot_idx": idx,
                            "start": s_dt.isoformat(),
                            "end": e_dt.isoformat(),
                            "amps": amps_s,
                            "kw": round(slot_kw, 2),
                            "kwh": kwh_s,
                            "rate_p": round(p_r, 2),
                            "cost_gbp": round((kwh_s * p_r) / 100.0, 2),
                            "source": "supplier_smart",
                        }
                    )
                    tot_kwh += kwh_s
                    tot_cost_p += kwh_s * p_r
        active_slot = next((s for s in planned_slots if s["slot_idx"] == t_now), None)
        return {
            "active": True,
            "plugged_in": True,
            "active_now": active_slot is not None,
            "active_slot": active_slot,
            "vehicle_id": veh_id,
            "vehicle_name": veh_name,
            "control_mode": "supplier_smart",
            "ready_by_mode": "supplier",
            "ready_by_iso": None,
            "ready_by_label": "Managed by Supplier App",
            "needed_kwh": round(tot_kwh, 2),
            "planned_kwh": round(tot_kwh, 2),
            "shortfall_kwh": 0.0,
            "est_cost_gbp": round(tot_cost_p / 100.0, 2),
            "avg_rate_p": round(tot_cost_p / tot_kwh, 2) if tot_kwh > 0.05 else None,
            "max_price_p": None,
            "strict_max_price": True,
            "planned_slots": planned_slots,
            "slot_ev_grid_kw": slot_ev_grid_kw,
            "slot_ev_solar_kw": slot_ev_solar_kw,
            "slot_ev_ac_out_peak_kw": slot_ev_ac_out_peak_kw,
            "slot_ev_source": slot_ev_source,
            "next_cheapest_preview": next_preview,
            "summary": (
                f"{veh_name}: {len(planned_slots)} supplier smart slot(s) synced to 48h battery plan ({tot_kwh:.1f} kWh)."
                if planned_slots
                else f"{veh_name}: schedule managed by supplier app (awaiting slots)."
            ),
        }

    stored_cfg = coordinator.storage.get_ev_plan_config(veh_id)
    plan_cfg = {**get_default_ev_plan_config(veh_id), **stored_cfg}
    deadline_dt, eff_mode, ready_lbl, expired = resolve_ready_by_deadline(
        plan_cfg, now_naive, horizon_end
    )
    if expired:
        plan_cfg["ready_by_mode"] = "daily"
        plan_cfg["ready_by_date"] = None
        coordinator.storage.set_ev_plan_config(veh_id, plan_cfg)

    strict_max = bool(plan_cfg.get("strict_max_price", True))
    raw_max_p = plan_cfg.get("max_price_p")
    offpeak_ref_p = round(float(controls.get("offpeak_buy_price", DEFAULT_OFFPEAK_BUY_GBP)) * 100.0, 2)
    today_imp = import_p[: min(num_slots, 1440 // sm)]
    sorted_imp = sorted(today_imp) if today_imp else [offpeak_ref_p]
    q25_p = sorted_imp[max(0, int(len(sorted_imp) * 0.25) - 1)]
    auto_cheap_ceiling_p = max(offpeak_ref_p + 0.5, q25_p + 0.2)
    eff_max_price_p = float(raw_max_p) if raw_max_p is not None else auto_cheap_ceiling_p

    learning_rec = get_ev_learning_record(coordinator, veh_id, veh_name)
    live_soc = None if is_guest else detected_veh.get("soc_pct")
    cached_soc = None if is_guest else detected_veh.get("cached_soc_pct")
    eff_soc = live_soc if live_soc is not None else cached_soc
    target_soc = DEFAULT_EV_TARGET_SOC if is_guest else float(detected_veh.get("target_soc_pct") or DEFAULT_EV_TARGET_SOC)
    has_soc_goal = (not is_guest) and (eff_soc is not None)

    avg_temp_c = (
        sum(outdoor_temp_horizon[max(0, t_now): min(num_slots, t_now + 16)]) / max(1, min(num_slots, t_now + 16) - max(0, t_now))
        if outdoor_temp_horizon
        else 12.0
    )

    if has_soc_goal:
        _, needed_grid_kwh = estimate_ev_charge_time_and_grid_kwh(
            learning_rec,
            start_soc_pct=float(eff_soc),
            target_soc_pct=target_soc,
            p_wall_kw=veh_max_kw,
            temp_c=avg_temp_c,
        )
        goal_desc = f"{float(eff_soc):.0f}% → {target_soc:.0f}%"
    else:
        add_kwh = max(0.0, float(plan_cfg.get("add_kwh") or 0.0))
        if add_kwh > 0.0:
            needed_grid_kwh = max(0.0, round(add_kwh - max(0.0, float(session_kwh)), 2))
            goal_desc = f"+{add_kwh:.0f} kWh goal ({max(0.0, session_kwh):.1f} added)"
        else:
            needed_grid_kwh = 60.0
            goal_desc = "Cheap slots (no kWh cap)"

    if needed_grid_kwh <= 0.1:
        return {
            "active": True,
            "plugged_in": True,
            "active_now": False,
            "active_slot": None,
            "vehicle_id": veh_id,
            "vehicle_name": veh_name,
            "control_mode": "guest" if is_guest else "gridiq_smart",
            "ready_by_mode": eff_mode,
            "ready_by_time": plan_cfg.get("ready_by_time", "07:00"),
            "ready_by_date": plan_cfg.get("ready_by_date"),
            "ready_by_iso": deadline_dt.isoformat() if deadline_dt else None,
            "ready_by_label": ready_lbl,
            "goal_desc": goal_desc,
            "needed_kwh": 0.0,
            "planned_kwh": 0.0,
            "shortfall_kwh": 0.0,
            "est_cost_gbp": 0.0,
            "avg_rate_p": None,
            "max_price_p": round(eff_max_price_p, 1) if raw_max_p is not None else None,
            "effective_max_price_p": round(eff_max_price_p, 1),
            "strict_max_price": strict_max,
            "planned_slots": [],
            "slot_ev_grid_kw": slot_ev_grid_kw,
            "slot_ev_solar_kw": slot_ev_solar_kw,
            "slot_ev_ac_out_peak_kw": slot_ev_ac_out_peak_kw,
            "slot_ev_source": slot_ev_source,
            "next_cheapest_preview": next_preview,
            "summary": f"{veh_name}: charge goal reached ({goal_desc}).",
        }

    inv_raw = float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))
    inv_eff = max(0.75, min(0.99, inv_raw / 100.0 if inv_raw > 1.5 else inv_raw))
    dc_raw = float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))
    dc_rte = max(0.75, min(0.99, dc_raw / 100.0 if dc_raw > 1.5 else dc_raw))
    w_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    wear_p = w_raw * (100.0 if w_raw < 1.0 else 1.0)
    batt_rte_total = max(0.60, (inv_eff ** 2) * dc_rte)
    batt_replace_p = (min(sorted_imp) / batt_rte_total) + wear_p

    if deadline_dt is not None:
        end_idx = min(
            num_slots,
            max(t_now + 1, int(math.ceil((deadline_dt - start_sim_dt).total_seconds() / (sm * 60.0)))),
        )
    else:
        end_idx = num_slots

    candidates: list[dict[str, Any]] = []
    for idx in range(max(0, t_now), end_idx):
        p_imp = 0.0 if free_session_horizon[idx] else float(import_p[idx])
        p_exp = float(export_p[idx])
        is_op = bool(offpeak_mask[idx])
        is_intel = bool(intelligent_slot_horizon[idx])
        is_free = bool(free_session_horizon[idx])
        home_kw = load_horizon[idx] / slot_hrs
        pv_kw = solar_horizon[idx] / slot_hrs
        surplus_pv_kw = max(0.0, pv_kw - home_kw)

        p1_row = pass1_rows[idx] if (pass1_rows and idx < len(pass1_rows)) else None
        p1_exporting = bool(p1_row and p1_row.get("state") == "📤")
        p1_chg_kw = float(p1_row.get("kw") or 0.0) if (p1_row and p1_row.get("state") == "📥") else 0.0
        p1_soc_pct = float(p1_row.get("soc")) if (p1_row and p1_row.get("soc") is not None) else 100.0
        export_opp_p = p_exp if p1_exporting else 0.0

        pa_kw = _compute_phase_headroom_kw(
            coordinator, home_kw, ev_phases, wiring_pos, house_batt_chg_kw=p1_chg_kw
        )
        max_slot_kw = min(veh_max_kw, pa_kw) if pa_kw is not None else veh_max_kw
        if max_slot_kw < min_solar_kw * 0.9:
            continue

        solar_profitable_slot = p_exp <= (offpeak_ref_p + 0.2)
        house_batt_buffered = p1_soc_pct >= solar_buf_soc
        if is_free:
            eff_cost_p = -10.0
            slot_kw = max_slot_kw
            src = "free_energy"
            display_rate_p = 0.0
        elif is_intel:
            eff_cost_p = p_imp
            slot_kw = max_slot_kw
            src = "smart_slot"
            display_rate_p = p_imp
        elif solar_profitable_slot and house_batt_buffered and surplus_pv_kw >= (min_solar_kw * 0.9) and not is_op:
            eff_cost_p = p_exp
            slot_kw = min(max_slot_kw, surplus_pv_kw)
            src = "solar_excess"
            display_rate_p = p_exp
        else:
            eff_cost_p = max(p_imp, export_opp_p)
            if p1_exporting and p_exp > p_imp:
                eff_cost_p = p_exp + 15.0
            if p1_chg_kw >= 0.5:
                eff_cost_p += 0.05
            slot_kw = max_slot_kw
            src = "offpeak" if is_op else ("cheap_dynamic" if p_imp <= eff_max_price_p else "peak_forced")
            display_rate_p = p_imp

        within_price_cap = (
            is_free
            or is_intel
            or is_op
            or src == "solar_excess"
            or (display_rate_p <= eff_max_price_p + 1e-6)
        )
        if eff_mode == "flexible" and not within_price_cap:
            continue
        if strict_max and not within_price_cap:
            continue

        slot_temp = outdoor_temp_horizon[idx] if idx < len(outdoor_temp_horizon) else avg_temp_c
        acc = get_effective_acceptance_5x5(learning_rec, slot_temp, eff_soc if has_soc_goal else 50.0)
        deliverable_kwh = round(slot_kw * slot_hrs * (acc if (eff_soc or 50.0) >= 85.0 else 1.0), 3)
        if deliverable_kwh <= 0.05:
            continue

        candidates.append(
            {
                "slot_idx": idx,
                "eff_cost_p": eff_cost_p,
                "within_cap": within_price_cap,
                "kw": round(slot_kw, 2),
                "kwh": deliverable_kwh,
                "rate_p": round(display_rate_p, 2),
                "source": src,
                "is_ac_out_peak": bool(wiring_pos == EV_WIRING_AC_OUT and src == "peak_forced" and batt_replace_p < p_imp),
            }
        )

    candidates.sort(key=lambda c: (0 if c["within_cap"] else 1, round(c["eff_cost_p"], 3), c["slot_idx"]))

    chosen: list[dict[str, Any]] = []
    remaining = needed_grid_kwh
    for cand in candidates:
        if remaining <= 0.05:
            break
        take_kwh = min(remaining, cand["kwh"])
        frac = min(1.0, take_kwh / max(0.05, cand["kwh"]))
        slot_kw = min(cand["kw"], max(min_solar_kw, round(cand["kw"] * frac, 2)))
        amps_s = max(
            charger_min_amps,
            min(veh_max_amps, int(round((slot_kw * 1000.0) / (_VOLTAGE_V * ev_phases)))),
        )
        actual_kw = round((amps_s * _VOLTAGE_V * ev_phases) / 1000.0, 2)
        actual_kwh = round(min(remaining, actual_kw * slot_hrs), 2)
        idx = cand["slot_idx"]
        s_dt = start_sim_dt + datetime.timedelta(minutes=sm * idx)
        e_dt = s_dt + datetime.timedelta(minutes=sm)

        if cand["source"] == "solar_excess":
            slot_ev_solar_kw[idx] = actual_kw
        else:
            slot_ev_grid_kw[idx] = actual_kw
            if cand["is_ac_out_peak"]:
                slot_ev_ac_out_peak_kw[idx] = actual_kw
        slot_ev_source[idx] = cand["source"]

        chosen.append(
            {
                "slot_idx": idx,
                "start": s_dt.isoformat(),
                "end": e_dt.isoformat(),
                "amps": amps_s,
                "kw": actual_kw,
                "kwh": actual_kwh,
                "rate_p": cand["rate_p"],
                "cost_gbp": round((actual_kwh * cand["rate_p"]) / 100.0, 2),
                "source": cand["source"],
            }
        )
        remaining = max(0.0, remaining - actual_kwh)

    chosen.sort(key=lambda s: s["slot_idx"])
    planned_kwh = round(sum(s["kwh"] for s in chosen), 2)
    shortfall_kwh = round(max(0.0, needed_grid_kwh - planned_kwh), 2) if (has_soc_goal or float(plan_cfg.get("add_kwh") or 0.0) > 0.0) else 0.0
    tot_cost_p = sum(s["kwh"] * s["rate_p"] for s in chosen)
    est_cost_gbp = round(tot_cost_p / 100.0, 2)
    avg_rate_p = round(tot_cost_p / planned_kwh, 2) if planned_kwh > 0.05 else None
    active_slot = next((s for s in chosen if s["slot_idx"] == t_now), None)
    hrs_total = round(len(chosen) * slot_hrs, 1)

    if shortfall_kwh > 0.5:
        cap_txt = f"≤ {eff_max_price_p:.1f}p" if strict_max else "before deadline"
        summary = (
            f"Shortfall: only {planned_kwh:.1f}/{needed_grid_kwh:.1f} kWh available {cap_txt} "
            f"by {ready_lbl} (short {shortfall_kwh:.1f} kWh)."
        )
    elif chosen:
        summary = (
            f"Plan: {planned_kwh:.1f} kWh ({hrs_total:.1f}h) by {ready_lbl} · "
            f"avg {avg_rate_p:.1f}p (£{est_cost_gbp:.2f})"
        )
    else:
        summary = f"No slots ≤ {eff_max_price_p:.1f}p available before {ready_lbl}."

    return {
        "active": True,
        "plugged_in": True,
        "active_now": active_slot is not None,
        "active_slot": active_slot,
        "vehicle_id": veh_id,
        "vehicle_name": veh_name,
        "control_mode": "guest" if is_guest else "gridiq_smart",
        "ready_by_mode": eff_mode,
        "ready_by_time": plan_cfg.get("ready_by_time", "07:00"),
        "ready_by_date": plan_cfg.get("ready_by_date"),
        "ready_by_iso": deadline_dt.isoformat() if deadline_dt else None,
        "ready_by_label": ready_lbl,
        "goal_desc": goal_desc,
        "needed_kwh": round(needed_grid_kwh, 2),
        "planned_kwh": planned_kwh,
        "shortfall_kwh": shortfall_kwh,
        "est_cost_gbp": est_cost_gbp,
        "avg_rate_p": avg_rate_p,
        "max_price_p": round(eff_max_price_p, 1) if raw_max_p is not None else None,
        "effective_max_price_p": round(eff_max_price_p, 1),
        "strict_max_price": strict_max,
        "planned_slots": chosen,
        "slot_ev_grid_kw": slot_ev_grid_kw,
        "slot_ev_solar_kw": slot_ev_solar_kw,
        "slot_ev_ac_out_peak_kw": slot_ev_ac_out_peak_kw,
        "slot_ev_source": slot_ev_source,
        "next_cheapest_preview": next_preview,
        "summary": summary,
    }
