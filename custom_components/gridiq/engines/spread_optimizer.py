"""Flat-export solar spreading kernel optimizer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import CONF_BATTERY_SOC, CONF_SOLCAST_TODAY, DEFAULT_MAX_EXPORT_RATE_KW
from .helpers import extract_solcast_hourly

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

CANDIDATE_KERNELS: dict[str, list[float]] = {
    "Modular: Flat": [1, 1, 1, 1, 1],
    "Modular: None": [0, 0, 10, 0, 0],
    "Modular: Gentle": [1, 2, 2, 2, 1],
    "Modular: Default": [1, 2, 4, 2, 1],
    "Modular: Peaky": [1, 3, 6, 3, 1],
    "Modular: Spiky": [0, 1, 8, 1, 0],
    "Modular: Inverse": [3, 2, 0, 2, 3],
}


async def async_optimize_kernel(coordinator: GridIQCoordinator) -> None:
    """Evaluate candidate discharge kernels and select the optimal flat-export curve."""
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    controls = coordinator.controls

    w_peak = float(controls.get("opt_weight_export", 4.0))
    w_soc = float(controls.get("opt_weight_soc", 1.0))
    batt_kwh = float(controls.get("battery_capacity", 77.0))
    min_soc_pct = float(controls.get("min_target_soc", 20.0))
    min_soc_kwh = (min_soc_pct / 100.0) * batt_kwh
    init_soc_kwh = (coordinator.get_float(CONF_BATTERY_SOC, 50.0) / 100.0) * batt_kwh

    raw_pv = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
    house_load = coordinator.storage.data.get("hourly_load_profile", [1.0] * 24)

    cur_hr = now.hour
    end_hr = 23
    rem_hours = max(0.5, float(end_hr - cur_hr + 1))

    rem_load = sum(float(house_load[h]) for h in range(cur_hr, 24))
    rem_pv = sum(raw_pv[h] for h in range(cur_hr, 24))

    best_name = "Modular: Default"
    best_score = -999999.0
    best_spread = [0.0] * 24
    best_final_soc_pct = (init_soc_kwh / batt_kwh) * 100.0
    results: list[dict[str, Any]] = []

    all_candidates: list[tuple[str, list[float] | None]] = [
        (name, weights) for name, weights in CANDIDATE_KERNELS.items()
    ] + [("Global Flat", None)]

    for name, weights in all_candidates:
        spread_kw = [0.0] * 24
        if weights is not None:
            tot_w = sum(weights) or 1.0
            norm_k = [w / tot_w for w in weights]
            offset = len(norm_k) // 2
            for h in range(24):
                if raw_pv[h] > 0:
                    for i, w in enumerate(norm_k):
                        th = h + i - offset
                        if 0 <= th < 24:
                            spread_kw[th] += raw_pv[h] * w
            surplus = max(0.0, init_soc_kwh - rem_load - min_soc_kwh)
        else:
            surplus = max(0.0, init_soc_kwh + rem_pv - rem_load - min_soc_kwh)

        bg_rate = min(DEFAULT_MAX_EXPORT_RATE_KW, surplus / rem_hours)
        sim_soc = init_soc_kwh
        min_sim_soc = sim_soc
        peak_exp = 0.0

        for h in range(cur_hr, 24):
            exp = max(0.0, min(DEFAULT_MAX_EXPORT_RATE_KW, bg_rate + spread_kw[h]))
            peak_exp = max(peak_exp, exp)
            sim_soc = max(0.0, min(batt_kwh, sim_soc + raw_pv[h] - float(house_load[h]) - exp))
            min_sim_soc = min(min_sim_soc, sim_soc)

        min_pct = (min_sim_soc / batt_kwh) * 100.0
        score = (w_soc * min_sim_soc) - (w_peak * peak_exp)
        results.append(
            {
                "kernel_name": name,
                "cost": round(score, 2),
                "peak_export_kw": round(peak_exp, 2),
                "min_soc_pct": round(min_pct, 1),
            }
        )
        if score > best_score:
            best_score = score
            best_name = name
            best_spread = spread_kw
            best_final_soc_pct = (sim_soc / batt_kwh) * 100.0

    coordinator.data["optimizer_best_kernel"] = best_name
    coordinator.data["optimizer_attrs"] = {
        "best_kernel": best_name,
        "best_cost": round(best_score, 2),
        "results": results,
        "last_run": str(now),
    }
    coordinator.data["soc_forecast_pct"] = round(best_final_soc_pct, 1)
    coordinator.data["solar_spreading_kw"] = round(best_spread[cur_hr], 2)
    coordinator.data["solar_spreading_attrs"] = {
        "hourly_rates": [round(x, 3) for x in best_spread],
        "kernel": best_name,
    }
