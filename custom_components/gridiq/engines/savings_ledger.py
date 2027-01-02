"""Verified Daily Savings Ledger, End-of-Day Hindsight Oracle Score & 30-Day Tariff Watchdog."""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING, Any

from ..adapters.tariffs.catalog import DEFAULT_ACTIVE_TARIFF_PAIRING, get_pairing
from ..adapters.tariffs.kraken_fetcher import resolve_standard_flat_benchmark
from ..const import (
    CONF_ACTIVE_TARIFF_PAIRING,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_HARDWARE_MIN_SOC,
    DEFAULT_INVERTER_EFF,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_MAX_GRID_CHARGE_SOC,
    DEFAULT_ROUND_TRIP_EFF,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_QUIET_DAY_ORACLE_GAIN_GBP = 0.20
_SWITCH_MIN_LIVE_DAYS = 14
_SWITCH_MIN_MONTHLY_GAIN_GBP = 10.0


def _letter_grade(score_pct: float) -> str:
    """Map 0-100 optimization capture score to a clean letter grade."""
    if score_pct >= 95.0:
        return "A+"
    if score_pct >= 85.0:
        return "A"
    if score_pct >= 72.0:
        return "B"
    if score_pct >= 55.0:
        return "C"
    return "D"


def _expand_24_to_48(hourly_24: list[float]) -> list[float]:
    """Expand 24 hourly kWh values into 48 half-hourly kWh slots."""
    out: list[float] = []
    for h in range(24):
        v = max(0.0, float(hourly_24[h])) if h < len(hourly_24) else 0.0
        half = v * 0.5
        out.append(half)
        out.append(half)
    return out


def _normalize_48(vals: list[float] | None, fallback: float) -> list[float]:
    """Normalize a 48-slot numeric sequence."""
    if isinstance(vals, list) and len(vals) >= 48:
        return [float(vals[i]) for i in range(48)]
    if isinstance(vals, list) and len(vals) == 24:
        out: list[float] = []
        for v in vals:
            fv = float(v)
            out.append(fv)
            out.append(fv)
        return out
    return [float(fallback)] * 48


def simulate_no_battery_day(
    *,
    load_48: list[float],
    solar_48: list[float],
    import_p: list[float],
    export_p: list[float],
    standing_charge_p: float,
) -> dict[str, float]:
    """Counterfactual 1: Exact actual load, solar & prices with zero battery storage."""
    imp_kwh = 0.0
    exp_kwh = 0.0
    cost_p = float(standing_charge_p)
    for i in range(48):
        pv = max(0.0, float(solar_48[i]))
        ld = max(0.0, float(load_48[i]))
        if pv >= ld:
            exp = pv - ld
            exp_kwh += exp
            cost_p -= exp * float(export_p[i])
        else:
            imp = ld - pv
            imp_kwh += imp
            cost_p += imp * float(import_p[i])
    return {
        "net_gbp": round(cost_p / 100.0, 4),
        "import_kwh": round(imp_kwh, 3),
        "export_kwh": round(exp_kwh, 3),
    }


def simulate_self_use_day(
    *,
    load_48: list[float],
    solar_48: list[float],
    import_p: list[float],
    export_p: list[float],
    standing_charge_p: float,
    start_soc_kwh: float,
    battery_cap_kwh: float,
    floor_kwh: float,
    max_charge_kw: float,
    max_discharge_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    refill_rate_gbp_per_kwh: float,
) -> dict[str, float]:
    """Counterfactual 2: Manufacturer Self-Use battery (solar-only charge, cover load, zero arbitrage)."""
    eta_bat = math.sqrt(max(0.5, float(battery_dc_rte)))
    eta_ch = max(0.5, float(inverter_eff)) * eta_bat
    eta_dis = max(0.5, float(inverter_eff)) * eta_bat
    cap = max(1.0, float(battery_cap_kwh))
    floor = max(0.0, min(cap, float(floor_kwh)))
    soc = max(floor, min(cap, float(start_soc_kwh)))
    max_ch_slot = max(0.5, float(max_charge_kw)) * 0.5
    max_dis_slot = max(0.5, float(max_discharge_kw)) * 0.5

    imp_kwh = 0.0
    exp_kwh = 0.0
    cost_p = float(standing_charge_p)

    for i in range(48):
        pv = max(0.0, float(solar_48[i]))
        ld = max(0.0, float(load_48[i]))
        net = pv - ld
        if net >= 0.0:
            max_in_ac = min(max_ch_slot, max(0.0, (cap - soc) / eta_ch))
            ch_ac = min(net, max_in_ac)
            soc = min(cap, soc + ch_ac * eta_ch)
            exp = max(0.0, net - ch_ac)
            exp_kwh += exp
            cost_p -= exp * float(export_p[i])
        else:
            need = -net
            avail_ac = min(max_dis_slot, max(0.0, (soc - floor) * eta_dis))
            dis_ac = min(need, avail_ac)
            soc = max(floor, soc - dis_ac / eta_dis)
            imp = max(0.0, need - dis_ac)
            imp_kwh += imp
            cost_p += imp * float(import_p[i])

    raw_net_gbp = cost_p / 100.0
    soc_adj_gbp = (start_soc_kwh - soc) * refill_rate_gbp_per_kwh
    return {
        "raw_net_gbp": round(raw_net_gbp, 4),
        "adj_net_gbp": round(raw_net_gbp + soc_adj_gbp, 4),
        "end_soc_pct": round((soc / cap) * 100.0, 1),
        "import_kwh": round(imp_kwh, 3),
        "export_kwh": round(exp_kwh, 3),
    }


def simulate_standard_flat_day(
    *,
    load_48: list[float],
    flat_unit_rate_p: float,
    standing_charge_p: float,
) -> dict[str, float]:
    """Counterfactual 1B: Timing-invariant Standard Variable flat-rate tariff with No Solar and No Battery.

    Only bills the electricity actually consumed by household devices (load_48), never buying energy
    for export arbitrage, and is 100% immune to Heat Pump / EV / Cosy time-of-day load-shifting skew.
    """
    total_load_kwh = sum(max(0.0, float(x)) for x in load_48[:48])
    cost_p = float(standing_charge_p) + total_load_kwh * max(0.0, float(flat_unit_rate_p))
    return {
        "net_gbp": round(cost_p / 100.0, 4),
        "import_kwh": round(total_load_kwh, 3),
        "export_kwh": 0.0,
    }


def simulate_basic_timer_day(
    *,
    load_48: list[float],
    solar_48: list[float],
    import_p: list[float],
    export_p: list[float],
    standing_charge_p: float,
    start_soc_kwh: float,
    battery_cap_kwh: float,
    floor_kwh: float,
    max_grid_charge_kwh: float,
    max_charge_kw: float,
    max_discharge_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    refill_rate_gbp_per_kwh: float,
) -> dict[str, float]:
    """Counterfactual 2B: Same Solar + Battery + Active Tariff on a basic Basic Off-Peak Inverter Timer.

    Charges the battery from the grid up to max_grid_charge_kwh during off-peak slots (detected from
    a >=2p spread in import_p) and runs pure Self-Use outside off-peak (zero dynamic target sizing,
    zero forced peak export arbitrage). On flat tariffs, reduces cleanly to Self-Use.
    """
    eta_bat = math.sqrt(max(0.5, float(battery_dc_rte)))
    eta_ch = max(0.5, float(inverter_eff)) * eta_bat
    eta_dis = max(0.5, float(inverter_eff)) * eta_bat
    cap = max(1.0, float(battery_cap_kwh))
    floor = max(0.0, min(cap, float(floor_kwh)))
    grid_cap = max(floor, min(cap, float(max_grid_charge_kwh)))
    soc = max(floor, min(cap, float(start_soc_kwh)))
    max_ch_slot = max(0.5, float(max_charge_kw)) * 0.5
    max_dis_slot = max(0.5, float(max_discharge_kw)) * 0.5

    rates_48 = [float(import_p[i]) for i in range(48)]
    min_r = min(rates_48) if rates_48 else 0.0
    max_r = max(rates_48) if rates_48 else 0.0
    has_tou_spread = (max_r - min_r) >= 2.0
    offpeak_cutoff = min_r + (max_r - min_r) * 0.25

    imp_kwh = 0.0
    exp_kwh = 0.0
    cost_p = float(standing_charge_p)

    for i in range(48):
        pv = max(0.0, float(solar_48[i]))
        ld = max(0.0, float(load_48[i]))
        imp_r = rates_48[i]
        exp_r = float(export_p[i])
        is_offpeak = has_tou_spread and (imp_r <= offpeak_cutoff or imp_r <= 0.0)

        if is_offpeak:
            net_pv = pv - ld
            if net_pv >= 0.0:
                max_in_ac = min(max_ch_slot, max(0.0, (cap - soc) / eta_ch))
                ch_ac = min(net_pv, max_in_ac)
                soc = min(cap, soc + ch_ac * eta_ch)
                rem_ch_ac = max(0.0, max_ch_slot - ch_ac)
                grid_ch_ac = min(rem_ch_ac, max(0.0, (grid_cap - soc) / eta_ch))
                soc = min(cap, soc + grid_ch_ac * eta_ch)
                exp = max(0.0, net_pv - ch_ac)
                if grid_ch_ac > 0.0:
                    imp_kwh += grid_ch_ac
                    cost_p += grid_ch_ac * imp_r
                if exp > 0.0:
                    exp_kwh += exp
                    cost_p -= exp * exp_r
            else:
                load_grid = -net_pv
                grid_ch_ac = min(max_ch_slot, max(0.0, (grid_cap - soc) / eta_ch))
                soc = min(cap, soc + grid_ch_ac * eta_ch)
                tot_imp = load_grid + grid_ch_ac
                imp_kwh += tot_imp
                cost_p += tot_imp * imp_r
        else:
            net = pv - ld
            if net >= 0.0:
                max_in_ac = min(max_ch_slot, max(0.0, (cap - soc) / eta_ch))
                ch_ac = min(net, max_in_ac)
                soc = min(cap, soc + ch_ac * eta_ch)
                exp = max(0.0, net - ch_ac)
                exp_kwh += exp
                cost_p -= exp * exp_r
            else:
                need = -net
                avail_ac = min(max_dis_slot, max(0.0, (soc - floor) * eta_dis))
                dis_ac = min(need, avail_ac)
                soc = max(floor, soc - dis_ac / eta_dis)
                imp = max(0.0, need - dis_ac)
                imp_kwh += imp
                cost_p += imp * imp_r

    raw_net_gbp = cost_p / 100.0
    soc_adj_gbp = (start_soc_kwh - soc) * refill_rate_gbp_per_kwh
    return {
        "raw_net_gbp": round(raw_net_gbp, 4),
        "adj_net_gbp": round(raw_net_gbp + soc_adj_gbp, 4),
        "end_soc_pct": round((soc / cap) * 100.0, 1),
        "import_kwh": round(imp_kwh, 3),
        "export_kwh": round(exp_kwh, 3),
    }


def solve_hindsight_oracle_day(
    *,
    load_48: list[float],
    solar_48: list[float],
    import_p: list[float],
    export_p: list[float],
    standing_charge_p: float,
    start_soc_kwh: float,
    battery_cap_kwh: float,
    floor_kwh: float,
    max_grid_charge_kwh: float,
    max_charge_kw: float,
    max_export_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    wear_cost_p: float,
    refill_rate_gbp_per_kwh: float,
    pv_coupling: str = "ac_coupled",
) -> dict[str, float]:
    """Counterfactual 3: Perfect-Hindsight 48-slot DP Oracle with identical SoC normalization."""
    cap = max(1.0, float(battery_cap_kwh))
    floor = max(0.0, min(cap, float(floor_kwh)))
    max_grid_cap = max(floor, min(cap, float(max_grid_charge_kwh)))
    inv_e = max(0.5, float(inverter_eff))
    eta_bat = math.sqrt(max(0.5, float(battery_dc_rte)))
    eta_ch = inv_e * eta_bat
    eta_dis = inv_e * eta_bat
    is_dc_coupled = str(pv_coupling or "").strip().lower() == "dc_coupled"
    max_ch_slot = max(0.5, float(max_charge_kw)) * 0.5
    max_exp_slot = max(0.5, float(max_export_kw)) * 0.5
    wear = max(0.0, float(wear_cost_p))
    refill_p = float(refill_rate_gbp_per_kwh) * 100.0

    n_steps = 100
    span = max(0.5, cap - floor)
    step_kwh = span / n_steps
    soc_grid = [floor + s * step_kwh for s in range(n_steps + 1)]
    max_grid_idx = min(n_steps, max(0, int(round((max_grid_cap - floor) / step_kwh))))

    dp_next = [(start_soc_kwh - soc_grid[s]) * refill_p for s in range(n_steps + 1)]
    policy: list[list[int]] = [[s for s in range(n_steps + 1)] for _ in range(48)]

    for t in range(47, -1, -1):
        pv = max(0.0, float(solar_48[t]))
        ld = max(0.0, float(load_48[t]))
        imp_r = float(import_p[t])
        exp_r = float(export_p[t])
        net_pv = pv - ld

        dp_curr = [1e15] * (n_steps + 1)
        pol_t = policy[t]

        max_ch_states = max(1, int(math.ceil((max_ch_slot * eta_ch) / step_kwh)) + 1)
        max_dis_states = max(1, int(math.ceil((max_exp_slot / eta_dis) / step_kwh)) + 1)

        for s in range(n_steps + 1):
            soc_now = soc_grid[s]
            lo = max(0, s - max_dis_states)
            hi = min(n_steps, s + max_ch_states)
            best_cost = 1e15
            best_ns = s

            for ns in range(lo, hi + 1):
                delta_soc = soc_grid[ns] - soc_now
                if delta_soc > 1e-6:
                    # On DC-coupled MPPT systems, surplus solar charges battery on DC bus (eta_bat only)
                    if is_dc_coupled and net_pv > 0.0:
                        dc_from_pv = min(delta_soc, net_pv * eta_bat)
                        pv_used_ac = dc_from_pv / eta_bat
                        rem_dc = max(0.0, delta_soc - dc_from_pv)
                        ac_from_grid = rem_dc / eta_ch
                        if (pv_used_ac + ac_from_grid) > max_ch_slot + 1e-6:
                            continue
                        grid_net = ac_from_grid - max(0.0, net_pv - pv_used_ac)
                    else:
                        ac_needed_for_batt = delta_soc / eta_ch
                        if ac_needed_for_batt > max_ch_slot + 1e-6:
                            continue
                        grid_net = ac_needed_for_batt - net_pv
                    if grid_net > 1e-6 and ns > max_grid_idx and s <= max_grid_idx:
                        continue
                    slot_wear = delta_soc * wear
                elif delta_soc < -1e-6:
                    draw_soc = -delta_soc
                    ac_from_batt = draw_soc * eta_dis
                    if ac_from_batt > max_exp_slot + max(0.0, -net_pv) + 1e-6:
                        continue
                    grid_net = -net_pv - ac_from_batt
                    if -grid_net > max_exp_slot + 1e-6:
                        continue
                    slot_wear = draw_soc * wear
                else:
                    grid_net = -net_pv
                    slot_wear = 0.0

                if grid_net >= 0.0:
                    slot_cost = grid_net * imp_r + slot_wear
                else:
                    slot_cost = grid_net * exp_r + slot_wear

                total_c = slot_cost + dp_next[ns]
                if total_c < best_cost:
                    best_cost = total_c
                    best_ns = ns

            dp_curr[s] = best_cost
            pol_t[s] = best_ns

        dp_next = dp_curr

    start_idx = min(n_steps, max(0, int(round((start_soc_kwh - floor) / step_kwh))))
    cur_s = start_idx
    raw_cost_p = float(standing_charge_p)
    for t in range(48):
        ns = policy[t][cur_s]
        delta_soc = soc_grid[ns] - soc_grid[cur_s]
        net_pv = max(0.0, float(solar_48[t])) - max(0.0, float(load_48[t]))
        if delta_soc > 1e-6:
            if is_dc_coupled and net_pv > 0.0:
                dc_from_pv = min(delta_soc, net_pv * eta_bat)
                pv_used_ac = dc_from_pv / eta_bat
                rem_dc = max(0.0, delta_soc - dc_from_pv)
                grid_net = (rem_dc / eta_ch) - max(0.0, net_pv - pv_used_ac)
            else:
                grid_net = (delta_soc / eta_ch) - net_pv
        elif delta_soc < -1e-6:
            grid_net = -net_pv - ((-delta_soc) * eta_dis)
        else:
            grid_net = -net_pv
        if grid_net >= 0.0:
            raw_cost_p += grid_net * float(import_p[t])
        else:
            raw_cost_p += grid_net * float(export_p[t])
        cur_s = ns

    end_soc_kwh = soc_grid[cur_s]
    raw_net_gbp = raw_cost_p / 100.0
    soc_adj_gbp = (start_soc_kwh - end_soc_kwh) * refill_rate_gbp_per_kwh
    return {
        "raw_net_gbp": round(raw_net_gbp, 4),
        "adj_net_gbp": round(raw_net_gbp + soc_adj_gbp, 4),
        "end_soc_pct": round((end_soc_kwh / cap) * 100.0, 1),
    }


def _score_comparison_tariffs(
    slot_actuals: list[dict[str, Any]],
    compare_tariff_rates: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Score yesterday's actual metered 48-slot import/export on every cached comparison tariff."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(slot_actuals, list) or len(slot_actuals) != 48:
        return out
    if not isinstance(compare_tariff_rates, dict):
        return out

    for pid, spec in compare_tariff_rates.items():
        if not isinstance(spec, dict):
            continue
        imp_arr = spec.get("import_p")
        exp_arr = spec.get("export_p")
        if not (isinstance(imp_arr, list) and len(imp_arr) >= 48 and isinstance(exp_arr, list) and len(exp_arr) >= 48):
            continue
        standing_p = float(spec.get("standing_p", 60.0))
        cost_p = standing_p
        for i in range(48):
            s = slot_actuals[i] if isinstance(slot_actuals[i], dict) else {}
            cost_p += float(s.get("import_kwh", 0.0)) * float(imp_arr[i])
            cost_p -= float(s.get("export_kwh", 0.0)) * float(exp_arr[i])
        out[str(pid)] = {
            "label": str(spec.get("label") or pid),
            "net_gbp": round(cost_p / 100.0, 2),
        }
    return out


def compute_daily_hindsight_entry(
    *,
    date_str: str,
    actual_spend_gbp: float,
    actual_rebate_gbp: float,
    import_kwh: float,
    export_kwh: float,
    standing_charge_gbp: float,
    load_48: list[float],
    solar_48: list[float],
    import_p: list[float],
    export_p: list[float],
    start_soc_pct: float,
    end_soc_pct: float,
    battery_cap_kwh: float,
    floor_soc_pct: float,
    max_grid_charge_soc_pct: float,
    max_charge_kw: float,
    max_export_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    wear_cost_p: float,
    operating_mode: str = "live",
    active_pairing_id: str = "",
    active_pairing_label: str = "",
    forecast_load_kwh: float | None = None,
    forecast_pv_kwh: float | None = None,
    slot_actuals: list[dict[str, Any]] | None = None,
    compare_tariff_rates: dict[str, dict[str, Any]] | None = None,
    standard_unit_rate_p: float | None = None,
    standard_standing_charge_p: float | None = None,
    standard_tariff_label: str = "Standard Variable (SVT)",
    pv_coupling: str = "ac_coupled",
    meter_vs_sensor_load_delta_kwh: float = 0.0,
) -> dict[str, Any]:
    """Compute a complete verified daily savings & end-of-day hindsight score record."""
    cap = max(1.0, float(battery_cap_kwh))
    floor_kwh = cap * max(0.0, min(95.0, float(floor_soc_pct))) / 100.0
    max_grid_kwh = cap * max(floor_soc_pct, min(100.0, float(max_grid_charge_soc_pct))) / 100.0
    s_soc_pct = max(0.0, min(100.0, float(start_soc_pct)))
    e_soc_pct = max(0.0, min(100.0, float(end_soc_pct)))
    start_soc_kwh = cap * (s_soc_pct / 100.0)
    end_soc_kwh = cap * (e_soc_pct / 100.0)

    eta_ac_to_dc = max(0.5, float(inverter_eff)) * math.sqrt(max(0.5, float(battery_dc_rte)))
    sorted_imp = sorted(float(x) for x in import_p[:48])
    # Use the 4th cheapest half-hour (2h mark) so 3h/4h off-peak tariffs (e.g. Octopus Go)
    # always resolve to their true off-peak refill rate instead of spilling into Peak.
    ref_cheap_p = sorted_imp[min(3, len(sorted_imp) - 1)] if sorted_imp else 7.0
    refill_rate_gbp = max(0.01, (ref_cheap_p / 100.0) / eta_ac_to_dc)

    standing_p = float(standing_charge_gbp) * 100.0
    actual_net_raw = float(actual_spend_gbp) - float(actual_rebate_gbp)
    actual_soc_adj_gbp = (start_soc_kwh - end_soc_kwh) * refill_rate_gbp
    actual_net_adj = actual_net_raw + actual_soc_adj_gbp

    no_batt = simulate_no_battery_day(
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        standing_charge_p=standing_p,
    )
    naive = simulate_self_use_day(
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        standing_charge_p=standing_p,
        start_soc_kwh=start_soc_kwh,
        battery_cap_kwh=cap,
        floor_kwh=floor_kwh,
        max_charge_kw=max_charge_kw,
        max_discharge_kw=max_export_kw,
        inverter_eff=inverter_eff,
        battery_dc_rte=battery_dc_rte,
        refill_rate_gbp_per_kwh=refill_rate_gbp,
    )
    # Pure cash-optimum Hindsight Oracle (wear_cost_p=0.0 so wear tax never blocks
    # profitable arbitrage trades that the real battery actually executed).
    oracle = solve_hindsight_oracle_day(
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        standing_charge_p=standing_p,
        start_soc_kwh=start_soc_kwh,
        battery_cap_kwh=cap,
        floor_kwh=floor_kwh,
        max_grid_charge_kwh=max_grid_kwh,
        max_charge_kw=max_charge_kw,
        max_export_kw=max_export_kw,
        inverter_eff=inverter_eff,
        battery_dc_rte=battery_dc_rte,
        wear_cost_p=0.0,
        refill_rate_gbp_per_kwh=refill_rate_gbp,
        pv_coupling=pv_coupling,
    )

    # Timing-invariant Standard Variable flat-rate benchmark (No Solar / No Battery)
    if standard_unit_rate_p is not None and float(standard_unit_rate_p) > 0:
        std_rate_p = float(standard_unit_rate_p)
    else:
        std_rate_p = 32.69 if str(date_str) >= "2027-01-01" else 26.32
    std_standing_p = (
        float(standard_standing_charge_p)
        if standard_standing_charge_p is not None and float(standard_standing_charge_p) >= 0
        else standing_p
    )
    std_flat = simulate_standard_flat_day(
        load_48=load_48,
        flat_unit_rate_p=std_rate_p,
        standing_charge_p=std_standing_p,
    )
    basic_timer = simulate_basic_timer_day(
        load_48=load_48,
        solar_48=solar_48,
        import_p=import_p,
        export_p=export_p,
        standing_charge_p=standing_p,
        start_soc_kwh=start_soc_kwh,
        battery_cap_kwh=cap,
        floor_kwh=floor_kwh,
        max_grid_charge_kwh=max_grid_kwh,
        max_charge_kw=max_charge_kw,
        max_discharge_kw=max_export_kw,
        inverter_eff=inverter_eff,
        battery_dc_rte=battery_dc_rte,
        refill_rate_gbp_per_kwh=refill_rate_gbp,
    )

    no_batt_net = float(no_batt["net_gbp"])
    std_flat_net = float(std_flat["net_gbp"])
    naive_adj_net = float(naive["adj_net_gbp"])
    basic_timer_adj_net = float(basic_timer["adj_net_gbp"])
    oracle_adj_net = float(oracle["adj_net_gbp"])

    savings_vs_no_batt = round(no_batt_net - actual_net_adj, 2)
    savings_vs_standard = round(std_flat_net - actual_net_adj, 2)
    gain_vs_self_use = round(naive_adj_net - actual_net_adj, 2)
    gain_vs_basic_timer = round(basic_timer_adj_net - actual_net_adj, 2)
    oracle_gain = max(0.0, naive_adj_net - oracle_adj_net)
    regret_gbp = round(max(0.0, actual_net_adj - oracle_adj_net), 2)

    if oracle_gain >= _QUIET_DAY_ORACLE_GAIN_GBP:
        raw_score = 100.0 * ((naive_adj_net - actual_net_adj) / oracle_gain)
        score_pct = round(max(0.0, min(100.0, raw_score)), 1)
        scoring_basis = "capture"
    else:
        score_pct = round(max(0.0, min(100.0, 100.0 - regret_gbp * 100.0)), 1)
        scoring_basis = "quiet_day"

    grade = _letter_grade(score_pct)
    mode_norm = str(operating_mode or "live").strip().lower()
    if mode_norm not in ("live", "shadow", "override", "partial"):
        mode_norm = "live"

    shadow_potential_gbp = (
        round(max(0.0, (actual_net_adj - oracle_adj_net) * 0.90), 2)
        if mode_norm == "shadow"
        else 0.0
    )

    actual_load_kwh = round(sum(max(0.0, float(x)) for x in load_48), 2)
    actual_pv_kwh = round(sum(max(0.0, float(x)) for x in solar_48), 2)

    if mode_norm == "partial":
        reason_code = "partial_day"
        reason_label = "Partial Day (Mid-Day Install / Upgrade — Excluded from 30d Avg)"
    elif mode_norm == "shadow":
        reason_code = "shadow_mode"
        reason_label = (
            f"Shadow Mode (Potential +£{shadow_potential_gbp:.2f} if Live)"
            if shadow_potential_gbp >= 0.05
            else "Shadow Mode (Read-Only Learning)"
        )
    elif mode_norm == "override":
        reason_code = "manual_override"
        reason_label = "Manual / Timed Override Active"
    elif regret_gbp <= 0.15 or score_pct >= 92.0:
        reason_code = "spot_on"
        reason_label = "Spot On"
    elif (
        forecast_pv_kwh is not None
        and forecast_pv_kwh > 0.5
        and abs(actual_pv_kwh - float(forecast_pv_kwh)) >= max(2.0, 0.25 * float(forecast_pv_kwh))
    ):
        diff_pv = actual_pv_kwh - float(forecast_pv_kwh)
        reason_code = "solar_forecast_miss"
        reason_label = f"Solar Forecast Miss ({diff_pv:+.1f} kWh)"
    elif (
        forecast_load_kwh is not None
        and forecast_load_kwh > 1.0
        and (actual_load_kwh - float(forecast_load_kwh)) >= max(3.0, 0.20 * float(forecast_load_kwh))
    ):
        diff_ld = actual_load_kwh - float(forecast_load_kwh)
        reason_code = "load_spike"
        reason_label = f"Unexpected Load Spike (+{diff_ld:.1f} kWh)"
    else:
        reason_code = "timing_spread"
        reason_label = "Timing / Rate Spread Gap"

    score_display = (
        "Partial Day (Excluded)"
        if mode_norm == "partial"
        else (
            f"Shadow · +£{shadow_potential_gbp:.2f} potential"
            if mode_norm == "shadow"
            else f"{score_pct:.0f}% ({grade}) · £{regret_gbp:.2f} from Oracle"
        )
    )

    tariff_actuals = _score_comparison_tariffs(
        slot_actuals or [], compare_tariff_rates or {}
    )
    if active_pairing_id and active_pairing_id not in tariff_actuals:
        tariff_actuals[active_pairing_id] = {
            "label": active_pairing_label or active_pairing_id,
            "net_gbp": round(actual_net_raw, 2),
        }

    return {
        "date": date_str,
        "operating_mode": mode_norm,
        "active_pairing_id": active_pairing_id,
        "active_pairing_label": active_pairing_label,
        "actual_spend_gbp": round(float(actual_spend_gbp), 2),
        "actual_rebate_gbp": round(float(actual_rebate_gbp), 2),
        "actual_net_gbp": round(actual_net_raw, 2),
        "actual_adj_net_gbp": round(actual_net_adj, 2),
        "soc_adj_gbp": round(actual_soc_adj_gbp, 2),
        "start_soc_pct": round(s_soc_pct, 1),
        "end_soc_pct": round(e_soc_pct, 1),
        "import_kwh": round(float(import_kwh), 2),
        "export_kwh": round(float(export_kwh), 2),
        "load_kwh": actual_load_kwh,
        "pv_kwh": actual_pv_kwh,
        "no_battery_net_gbp": round(no_batt_net, 2),
        "standard_tariff_net_gbp": round(std_flat_net, 2),
        "standard_tariff_rate_p": round(std_rate_p, 2),
        "standard_tariff_standing_p": round(std_standing_p, 2),
        "standard_tariff_label": str(standard_tariff_label or "Standard Variable (SVT)"),
        "naive_battery_net_gbp": round(naive_adj_net, 2),
        "basic_timer_net_gbp": round(basic_timer_adj_net, 2),
        "oracle_raw_net_gbp": round(float(oracle["raw_net_gbp"]), 2),
        "oracle_net_gbp": round(oracle_adj_net, 2),
        "refill_rate_p_kwh": round(refill_rate_gbp * 100.0, 2),
        "savings_vs_no_battery_gbp": savings_vs_no_batt,
        "savings_vs_standard_tariff_gbp": savings_vs_standard,
        "gridiq_gain_vs_self_use_gbp": gain_vs_self_use,
        "gridiq_gain_vs_basic_timer_gbp": gain_vs_basic_timer,
        "regret_gbp": regret_gbp,
        "score_pct": score_pct,
        "grade": grade,
        "scoring_basis": scoring_basis,
        "score_display": score_display,
        "shadow_potential_gbp": shadow_potential_gbp,
        "reason_code": reason_code,
        "reason_label": reason_label,
        "meter_vs_sensor_load_delta_kwh": round(float(meter_vs_sensor_load_delta_kwh), 2),
        "tariff_actuals": tariff_actuals,
    }


def record_completed_day_ledger(
    coordinator: GridIQCoordinator,
    prev_day: dict[str, Any],
) -> dict[str, Any] | None:
    """Compute and persist a completed day's hindsight score & savings record at midnight rollover."""
    date_str = str(prev_day.get("date") or "").strip()
    if not date_str:
        return None

    import_kwh = float(prev_day.get("import_kwh", 0.0))
    export_kwh = float(prev_day.get("export_kwh", 0.0))
    spend_gbp = float(prev_day.get("spend_gbp", 0.0))
    rebate_gbp = float(prev_day.get("rebate_gbp", 0.0))
    standing_gbp = float(prev_day.get("standing_charge_gbp", 0.60))

    if import_kwh <= 0.01 and export_kwh <= 0.01 and spend_gbp <= standing_gbp + 0.01:
        return None

    pv_hist = (coordinator.storage.data or {}).get("pv_daily_history") or {}
    load_hist = (coordinator.storage.data or {}).get("daily_usage_history") or {}
    slots = prev_day.get("slot_actuals") or []
    has_48_slots = isinstance(slots, list) and len(slots) == 48

    slot_pv_48 = (
        [max(0.0, float((slots[i] or {}).get("pv_kwh", 0.0))) for i in range(48)]
        if has_48_slots
        else []
    )
    raw_pv_24 = pv_hist.get(date_str)
    if sum(slot_pv_48) > 0.05:
        solar_48 = slot_pv_48
    elif isinstance(raw_pv_24, list) and len(raw_pv_24) == 24:
        solar_48 = _expand_24_to_48([float(v or 0.0) for v in raw_pv_24])
    else:
        solar_48 = [0.0] * 48

    # Prefer conserved per-slot total load_kwh (includes House + Heat Pump + EV + Diverter!)
    # so Actual, No Battery, Self-Use, and Oracle always optimize the exact same total kWh.
    slot_load_48 = (
        [max(0.0, float((slots[i] or {}).get("load_kwh", 0.0))) for i in range(48)]
        if has_48_slots
        else []
    )
    raw_load_24 = load_hist.get(date_str)
    if sum(slot_load_48) > 0.1:
        load_48 = slot_load_48
    elif isinstance(raw_load_24, list) and len(raw_load_24) == 24 and sum(float(v or 0.0) for v in raw_load_24) > 0.1:
        load_48 = _expand_24_to_48([float(v or 0.0) for v in raw_load_24])
    elif has_48_slots:
        load_48 = [
            max(
                0.0,
                float((slots[i] or {}).get("import_kwh", 0.0))
                - float((slots[i] or {}).get("export_kwh", 0.0))
                + solar_48[i],
            )
            for i in range(48)
        ]
    else:
        est_slot = max(0.1, (import_kwh - export_kwh + sum(solar_48)) / 48.0)
        load_48 = [est_slot] * 48

    controls = coordinator.controls
    imp_p = _normalize_48(
        prev_day.get("slot_import_rates_p"),
        float(controls.get("peak_buy_price", 0.275)) * 100.0,
    )
    exp_p = _normalize_48(
        prev_day.get("slot_export_rates_p"),
        float(controls.get("flat_export_price", 0.12)) * 100.0,
    )

    cap_kwh = float(controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    if controls.get("apply_learned_battery"):
        learned_cap = coordinator.data.get("learned_battery_capacity_kwh")
        if learned_cap is not None and float(learned_cap) > 1.0:
            cap_kwh = float(learned_cap)

    floor_soc = float(controls.get("min_target_soc", max(20.0, DEFAULT_HARDWARE_MIN_SOC)))
    max_grid_soc = float(controls.get("max_grid_charge_soc", DEFAULT_MAX_GRID_CHARGE_SOC))
    max_chg = float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW))
    max_exp = float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    # Prefer learned split efficiencies when available so Oracle matches real inverter physics
    try:
        from .battery_learner import get_effective_split_efficiencies

        _, eff_inv, eff_dc = get_effective_split_efficiencies(coordinator)
        inv_eff = float(eff_inv)
        dc_rte = float(eff_dc)
    except Exception:  # noqa: BLE001
        inv_eff = float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))
        dc_rte = float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))
    wear_p = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP)) * 100.0

    start_soc = float(prev_day.get("start_soc_pct") if prev_day.get("start_soc_pct") is not None else floor_soc)
    end_soc = float(prev_day.get("end_soc_pct") if prev_day.get("end_soc_pct") is not None else start_soc)

    start_soc_slot = prev_day.get("start_soc_slot")
    metered_slots = (
        sum(1 for s in slots if isinstance(s, dict) and s.get("has_data"))
        if has_48_slots
        else 48
    )
    is_partial_day = bool(
        start_soc_slot is not None and (int(start_soc_slot) > 4 or metered_slots < 36)
    )
    if is_partial_day:
        # Avoid inventing a bogus mid-day SoC penalty when tracking began after 02:00
        start_soc = end_soc

    # Expand Oracle SoC envelope to cover any real SoC states actually visited by the battery
    # (e.g. during Manual / Timed Override days) so the Oracle is never artificially handicapped.
    observed_socs: list[float] = [start_soc, end_soc]
    if has_48_slots:
        for s in slots:
            if not isinstance(s, dict):
                continue
            for sk in ("start_soc", "end_soc"):
                sv = s.get(sk)
                if sv is not None:
                    try:
                        observed_socs.append(float(sv))
                    except (TypeError, ValueError):
                        pass
    floor_soc = max(0.0, min(floor_soc, min(observed_socs)))
    max_grid_soc = min(100.0, max(max_grid_soc, max(observed_socs)))

    # Expand Oracle charge/export power limits to observed slot peaks so Manual/Override days
    # never artificially handicap the Hindsight Oracle below what the hardware actually delivered.
    if has_48_slots:
        for s in slots:
            if not isinstance(s, dict):
                continue
            try:
                obs_imp_kw = float(s.get("import_kwh", 0.0)) * 2.0
                obs_exp_kw = float(s.get("export_kwh", 0.0)) * 2.0
                if obs_imp_kw > max_chg:
                    max_chg = min(60.0, obs_imp_kw)
                if obs_exp_kw > max_exp:
                    max_exp = min(60.0, obs_exp_kw)
            except (TypeError, ValueError):
                pass

    # Reconcile integrated slot load_48 against metered daily energy conservation.
    # Physics law: import - export + solar + delta_soc_ac = true_load + battery_cycling_losses (>= true_load).
    # Therefore `metered_upper_kwh` is an UPPER BOUND on true household load:
    # - Scaling DOWN when raw_load_total > metered_upper_kwh removes integration overestimate.
    # - NEVER scale UP into the cycling-loss band, because that injects real battery heat losses
    #   into load_48 and causes the Hindsight Oracle to pay RTE losses twice!
    raw_load_total = sum(load_48)
    meter_vs_sensor_delta_kwh = 0.0
    if not is_partial_day and raw_load_total > 0.5 and (import_kwh > 0.1 or export_kwh > 0.1):
        eta_one = max(0.5, inv_eff * math.sqrt(max(0.5, dc_rte)))
        eta_rt = max(0.55, min(0.99, eta_one * eta_one))
        delta_soc_kwh = ((start_soc - end_soc) / 100.0) * cap_kwh
        batt_ac_delivered = (delta_soc_kwh * eta_one) if delta_soc_kwh >= 0.0 else (delta_soc_kwh / eta_one)
        metered_upper_kwh = import_kwh - export_kwh + sum(solar_48) + batt_ac_delivered
        if metered_upper_kwh > 0.5:
            # Estimate real battery cycling heat losses from continuous per-slot SoC trajectory
            # (requiring >= 4 continuous moving slots so sparse/discontinuous synthetic fixtures
            # are not over-deducted).
            slot_chg_dc = 0.0
            slot_dis_dc = 0.0
            continuous_moving_slots = 0
            if has_48_slots:
                prev_end_soc: float | None = None
                for s_rec in slots:
                    if not isinstance(s_rec, dict):
                        continue
                    s0 = s_rec.get("start_soc")
                    s1 = s_rec.get("end_soc")
                    if s0 is not None and s1 is not None:
                        try:
                            f0, f1 = float(s0), float(s1)
                            is_cont = prev_end_soc is None or abs(f0 - prev_end_soc) <= 5.0
                            prev_end_soc = f1
                            d_pct = f1 - f0
                            if is_cont and abs(d_pct) >= 0.05:
                                continuous_moving_slots += 1
                                d_kwh = (d_pct / 100.0) * cap_kwh
                                if d_kwh > 0.0:
                                    slot_chg_dc += d_kwh
                                else:
                                    slot_dis_dc += -d_kwh
                        except (TypeError, ValueError):
                            pass

            if continuous_moving_slots >= 4 and (slot_chg_dc + slot_dis_dc) > 1.0:
                est_cycle_loss_kwh = (
                    slot_chg_dc * ((1.0 / eta_one) - 1.0)
                    + slot_dis_dc * (1.0 - eta_one)
                )
                conserved_ceiling_kwh = max(0.5, metered_upper_kwh - est_cycle_loss_kwh)
            else:
                conserved_ceiling_kwh = metered_upper_kwh

            meter_vs_sensor_delta_kwh = round(raw_load_total - conserved_ceiling_kwh, 3)
            if raw_load_total > conserved_ceiling_kwh * 1.01:
                down_scale = conserved_ceiling_kwh / raw_load_total
                if 0.65 <= down_scale < 0.995:
                    load_48 = [round(v * down_scale, 5) for v in load_48]
            elif raw_load_total < metered_upper_kwh:
                soc_span_kwh = ((max(observed_socs) - min(observed_socs)) / 100.0) * cap_kwh
                plausible_cycle_kwh = max(soc_span_kwh, min(cap_kwh * 1.5, import_kwh + export_kwh))
                net_load_floor_kwh = max(0.5, metered_upper_kwh - plausible_cycle_kwh * (1.0 - eta_rt))
                if raw_load_total < net_load_floor_kwh * 0.95:
                    up_scale = net_load_floor_kwh / raw_load_total
                    if 1.01 <= up_scale <= 1.35:
                        load_48 = [round(v * up_scale, 5) for v in load_48]

    sh_ticks = int(prev_day.get("shadow_ticks", 0))
    ov_ticks = int(prev_day.get("override_ticks", 0))
    lv_ticks = int(prev_day.get("live_ticks", 0))
    tot_ticks = max(1, sh_ticks + ov_ticks + lv_ticks)
    if is_partial_day:
        op_mode = "partial"
    elif sh_ticks / tot_ticks >= 0.5:
        op_mode = "shadow"
    elif ov_ticks / tot_ticks >= 0.25:
        op_mode = "override"
    else:
        op_mode = "live"

    active_pid = str(
        prev_day.get("active_pairing_id")
        or coordinator.config.get(CONF_ACTIVE_TARIFF_PAIRING)
        or DEFAULT_ACTIVE_TARIFF_PAIRING
    )
    active_lbl = str(prev_day.get("active_pairing_label") or get_pairing(active_pid).label)
    std_bench = resolve_standard_flat_benchmark(coordinator, date_str)

    entry = compute_daily_hindsight_entry(
        date_str=date_str,
        actual_spend_gbp=spend_gbp,
        actual_rebate_gbp=rebate_gbp,
        import_kwh=import_kwh,
        export_kwh=export_kwh,
        standing_charge_gbp=standing_gbp,
        load_48=load_48,
        solar_48=solar_48,
        import_p=imp_p,
        export_p=exp_p,
        start_soc_pct=start_soc,
        end_soc_pct=end_soc,
        battery_cap_kwh=cap_kwh,
        floor_soc_pct=floor_soc,
        max_grid_charge_soc_pct=max_grid_soc,
        max_charge_kw=max_chg,
        max_export_kw=max_exp,
        inverter_eff=inv_eff,
        battery_dc_rte=dc_rte,
        wear_cost_p=wear_p,
        operating_mode=op_mode,
        active_pairing_id=active_pid,
        active_pairing_label=active_lbl,
        forecast_load_kwh=prev_day.get("forecast_load_kwh"),
        forecast_pv_kwh=prev_day.get("forecast_pv_kwh"),
        slot_actuals=prev_day.get("slot_actuals"),
        compare_tariff_rates=prev_day.get("compare_tariff_rates"),
        standard_unit_rate_p=std_bench["unit_rate_p"],
        standard_standing_charge_p=std_bench["standing_charge_p"],
        standard_tariff_label=std_bench["label"],
        pv_coupling=str(coordinator.config.get("pv_coupling") or "ac_coupled"),
        meter_vs_sensor_load_delta_kwh=meter_vs_sensor_delta_kwh,
    )

    coordinator.storage.upsert_savings_ledger_entry(entry)
    publish_ledger_sensor_state(coordinator)
    _LOGGER.info(
        "GridIQ Verified Savings Ledger recorded %s (%s): Actual £%.2f, Score %s (%s)",
        date_str,
        op_mode,
        entry["actual_net_gbp"],
        entry["score_display"],
        entry["reason_label"],
    )
    return entry


def _enrich_ledger_row_baselines(
    row: dict[str, Any],
    coordinator: GridIQCoordinator,
) -> dict[str, Any]:
    """Return a shallow copy of a ledger row with honest Standard Tariff & Basic Timer fields populated.

    Ensures pre-upgrade historical days immediately display timing-invariant Standard Tariff savings
    (computed from their stored load_kwh and actual_adj_net_gbp) without losing history.
    """
    out = dict(row)
    if out.get("savings_vs_standard_tariff_gbp") is None:
        bench = resolve_standard_flat_benchmark(coordinator, str(out.get("date") or ""))
        if out.get("load_kwh") is not None and out.get("actual_adj_net_gbp") is not None:
            std_net = (
                float(bench["standing_charge_p"])
                + max(0.0, float(out["load_kwh"])) * float(bench["unit_rate_p"])
            ) / 100.0
            out["standard_tariff_net_gbp"] = round(std_net, 2)
            out["standard_tariff_rate_p"] = bench["unit_rate_p"]
            out["standard_tariff_standing_p"] = bench["standing_charge_p"]
            out["standard_tariff_label"] = bench["label"]
            out["savings_vs_standard_tariff_gbp"] = round(
                std_net - float(out["actual_adj_net_gbp"]), 2
            )
        else:
            out["savings_vs_standard_tariff_gbp"] = round(
                float(out.get("savings_vs_no_battery_gbp", 0.0)), 2
            )
            out.setdefault("standard_tariff_rate_p", bench["unit_rate_p"])
            out.setdefault("standard_tariff_label", bench["label"])
    if out.get("gridiq_gain_vs_basic_timer_gbp") is None:
        out["gridiq_gain_vs_basic_timer_gbp"] = round(
            float(out.get("gridiq_gain_vs_self_use_gbp", 0.0)), 2
        )
        out["basic_timer_legacy_fallback"] = True
    return out


def get_savings_ledger_payload(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Build rolling 7d / 30d / all-time verified savings, hindsight score & tariff watchdog payload."""
    raw_ledger = [r for r in coordinator.storage.get_savings_ledger() if isinstance(r, dict)]
    ledger = [_enrich_ledger_row_baselines(r, coordinator) for r in raw_ledger]
    std_bench = resolve_standard_flat_benchmark(coordinator)
    recent_30 = ledger[-30:]
    recent_7 = ledger[-7:]

    live_30 = [r for r in recent_30 if r.get("operating_mode") not in ("shadow", "partial")]
    shadow_30 = [r for r in recent_30 if r.get("operating_mode") == "shadow"]
    live_7 = [r for r in recent_7 if r.get("operating_mode") not in ("shadow", "partial")]

    def _sum_key(rows: list[dict[str, Any]], key: str) -> float:
        return round(sum(float(r.get(key, 0.0)) for r in rows), 2)

    avg_score_30d = (
        round(sum(float(r.get("score_pct", 0.0)) for r in live_30) / len(live_30), 1)
        if live_30
        else None
    )
    avg_score_7d = (
        round(sum(float(r.get("score_pct", 0.0)) for r in live_7) / len(live_7), 1)
        if live_7
        else None
    )
    avg_regret_30d = (
        round(sum(float(r.get("regret_gbp", 0.0)) for r in live_30) / len(live_30), 2)
        if live_30
        else 0.0
    )

    latest = ledger[-1] if ledger else None
    latest_live = next((r for r in reversed(ledger) if r.get("operating_mode") not in ("shadow", "partial")), None)

    active_pid = str(
        coordinator.config.get(CONF_ACTIVE_TARIFF_PAIRING)
        or DEFAULT_ACTIVE_TARIFF_PAIRING
    )
    active_label = get_pairing(active_pid).label
    tariff_totals: dict[str, dict[str, Any]] = {}
    for rec in live_30:
        t_map = rec.get("tariff_actuals")
        if not isinstance(t_map, dict):
            continue
        for pid, info in t_map.items():
            if not isinstance(info, dict):
                continue
            bucket = tariff_totals.setdefault(
                str(pid),
                {"pairing_id": str(pid), "label": str(info.get("label") or pid), "net_gbp": 0.0, "days": 0},
            )
            bucket["net_gbp"] = round(bucket["net_gbp"] + float(info.get("net_gbp", 0.0)), 2)
            bucket["days"] += 1

    watchdog_rows = sorted(
        [b for b in tariff_totals.values() if b["days"] > 0],
        key=lambda x: x["net_gbp"] / max(1, x["days"]),
    )
    active_bucket = tariff_totals.get(active_pid)
    best_bucket = watchdog_rows[0] if watchdog_rows else None
    consider_switching = False
    switch_monthly_savings_gbp = 0.0
    if (
        best_bucket is not None
        and active_bucket is not None
        and best_bucket["pairing_id"] != active_pid
        and best_bucket["days"] >= _SWITCH_MIN_LIVE_DAYS
        and active_bucket["days"] >= _SWITCH_MIN_LIVE_DAYS
    ):
        active_daily = active_bucket["net_gbp"] / active_bucket["days"]
        best_daily = best_bucket["net_gbp"] / best_bucket["days"]
        monthly_diff = round((active_daily - best_daily) * 30.0, 2)
        if monthly_diff >= _SWITCH_MIN_MONTHLY_GAIN_GBP:
            consider_switching = True
            switch_monthly_savings_gbp = monthly_diff

    return {
        "total_days_logged": len(ledger),
        "live_days_all": len([r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")]),
        "first_date": str(ledger[0].get("date") or "") if ledger else "",
        "last_date": str(ledger[-1].get("date") or "") if ledger else "",
        "total_actual_cost_all_gbp": _sum_key(
            [r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")],
            "actual_net_gbp",
        ),
        "gridiq_gain_vs_basic_timer_7d_gbp": _sum_key(
            [r for r in live_30[-7:]], "gridiq_gain_vs_basic_timer_gbp"
        ),
        "gridiq_gain_vs_basic_timer_365d_gbp": _sum_key(
            [r for r in ledger[-365:] if r.get("operating_mode") not in ("shadow", "partial")],
            "gridiq_gain_vs_basic_timer_gbp",
        ),
        "live_days_30d": len(live_30),
        "shadow_days_30d": len(shadow_30),
        "avg_score_30d": avg_score_30d,
        "avg_grade_30d": _letter_grade(avg_score_30d) if avg_score_30d is not None else None,
        "avg_score_7d": avg_score_7d,
        "avg_regret_30d_gbp": avg_regret_30d,
        "total_savings_vs_standard_tariff_30d_gbp": _sum_key(live_30, "savings_vs_standard_tariff_gbp"),
        "gridiq_gain_vs_basic_timer_30d_gbp": _sum_key(live_30, "gridiq_gain_vs_basic_timer_gbp"),
        "basic_timer_legacy_days_30d": sum(1 for r in live_30 if r.get("basic_timer_legacy_fallback")),
        "total_savings_vs_standard_tariff_all_gbp": _sum_key(
            [r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")],
            "savings_vs_standard_tariff_gbp",
        ),
        "gridiq_gain_vs_basic_timer_all_gbp": _sum_key(
            [r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")],
            "gridiq_gain_vs_basic_timer_gbp",
        ),
        "standard_tariff_benchmark": std_bench,
        "total_savings_vs_no_battery_30d_gbp": _sum_key(live_30, "savings_vs_no_battery_gbp"),
        "gridiq_gain_vs_self_use_30d_gbp": _sum_key(live_30, "gridiq_gain_vs_self_use_gbp"),
        "total_savings_vs_no_battery_all_gbp": _sum_key(
            [r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")],
            "savings_vs_no_battery_gbp",
        ),
        "gridiq_gain_vs_self_use_all_gbp": _sum_key(
            [r for r in ledger if r.get("operating_mode") not in ("shadow", "partial")],
            "gridiq_gain_vs_self_use_gbp",
        ),
        "shadow_potential_30d_gbp": _sum_key(shadow_30, "shadow_potential_gbp"),
        "yesterday": latest,
        "latest_live": latest_live,
        "tariff_watchdog": {
            "active_pairing_id": active_pid,
            "active_pairing_label": active_label,
            "min_days_required": _SWITCH_MIN_LIVE_DAYS,
            "min_monthly_gain_gbp": _SWITCH_MIN_MONTHLY_GAIN_GBP,
            "best_pairing_id": best_bucket["pairing_id"] if best_bucket else active_pid,
            "best_pairing_label": best_bucket["label"] if best_bucket else active_label,
            "consider_switching": consider_switching,
            "switch_monthly_savings_gbp": switch_monthly_savings_gbp,
            "rankings": watchdog_rows[:6],
        },
        "days": recent_30,
    }


def publish_ledger_sensor_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Synchronize coordinator sensor data dicts from the persisted Verified Savings Ledger."""
    payload = get_savings_ledger_payload(coordinator)
    coordinator.data["savings_ledger"] = payload

    yday = payload.get("yesterday")
    if isinstance(yday, dict):
        coordinator.data["yesterday_score_pct"] = yday.get("score_pct")
        coordinator.data["yesterday_score_attrs"] = {
            "date": yday.get("date"),
            "grade": yday.get("grade"),
            "score_display": yday.get("score_display"),
            "regret_gbp": yday.get("regret_gbp"),
            "operating_mode": yday.get("operating_mode"),
            "actual_net_gbp": yday.get("actual_net_gbp"),
            "standard_tariff_net_gbp": yday.get("standard_tariff_net_gbp"),
            "standard_tariff_rate_p": yday.get("standard_tariff_rate_p"),
            "standard_tariff_label": yday.get("standard_tariff_label"),
            "basic_timer_net_gbp": yday.get("basic_timer_net_gbp"),
            "no_battery_net_gbp": yday.get("no_battery_net_gbp"),
            "naive_battery_net_gbp": yday.get("naive_battery_net_gbp"),
            "oracle_net_gbp": yday.get("oracle_net_gbp"),
            "savings_vs_standard_tariff_gbp": yday.get("savings_vs_standard_tariff_gbp"),
            "gridiq_gain_vs_basic_timer_gbp": yday.get("gridiq_gain_vs_basic_timer_gbp"),
            "savings_vs_no_battery_gbp": yday.get("savings_vs_no_battery_gbp"),
            "gridiq_gain_vs_self_use_gbp": yday.get("gridiq_gain_vs_self_use_gbp"),
            "shadow_potential_gbp": yday.get("shadow_potential_gbp"),
            "reason_code": yday.get("reason_code"),
            "reason_label": yday.get("reason_label"),
        }
    else:
        coordinator.data["yesterday_score_pct"] = None
        coordinator.data["yesterday_score_attrs"] = {
            "status": "Awaiting first completed midnight rollover",
        }

    wd = payload.get("tariff_watchdog") or {}
    std_b = payload.get("standard_tariff_benchmark") or {}
    coordinator.data["verified_30d_savings_gbp"] = payload["gridiq_gain_vs_basic_timer_30d_gbp"]
    coordinator.data["verified_30d_savings_attrs"] = {
        "live_days_30d": payload["live_days_30d"],
        "shadow_days_30d": payload["shadow_days_30d"],
        "avg_score_30d": payload["avg_score_30d"],
        "avg_grade_30d": payload["avg_grade_30d"],
        "avg_regret_30d_gbp": payload["avg_regret_30d_gbp"],
        "total_savings_vs_standard_tariff_30d_gbp": payload["total_savings_vs_standard_tariff_30d_gbp"],
        "gridiq_gain_vs_basic_timer_30d_gbp": payload["gridiq_gain_vs_basic_timer_30d_gbp"],
        "basic_timer_legacy_days_30d": payload["basic_timer_legacy_days_30d"],
        "standard_tariff_rate_p": std_b.get("unit_rate_p"),
        "standard_tariff_standing_p": std_b.get("standing_charge_p"),
        "standard_tariff_label": std_b.get("label"),
        "gridiq_gain_vs_self_use_30d_gbp": payload["gridiq_gain_vs_self_use_30d_gbp"],
        "total_savings_vs_no_battery_30d_gbp": payload["total_savings_vs_no_battery_30d_gbp"],
        "shadow_potential_30d_gbp": payload["shadow_potential_30d_gbp"],
        "best_verified_tariff_label": wd.get("best_pairing_label"),
        "consider_switching": bool(wd.get("consider_switching", False)),
        "switch_monthly_savings_gbp": float(wd.get("switch_monthly_savings_gbp", 0.0)),
    }
    return payload
