"""Overnight target SoC planner engine."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import CONF_AGILE_EXPORT_RATES, CONF_SOLCAST_TODAY, CONF_SOLCAST_TOMORROW
from .helpers import extract_rates_lookup, extract_solcast_hourly, parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


async def async_calculate_target(coordinator: GridIQCoordinator) -> None:
    """Calculate required overnight off-peak charge target (%) for Today/Tomorrow."""
    now = dt_util.now().replace(tzinfo=None)
    controls = coordinator.controls

    battery_size_kwh = float(controls.get("battery_capacity", 77.0))
    floor_pct = float(controls.get("min_target_soc", 20.0))
    floor_kwh = (floor_pct / 100.0) * battery_size_kwh
    bias_fraction = float(controls.get("confidence_bias", 50.0)) / 100.0
    efficiency = max(0.5, float(controls.get("round_trip_efficiency", 0.90)))
    max_export_rate_kw = 10.0

    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    is_agile_mode = "Agile" in active_strategy

    buy_raw = float(controls.get("offpeak_buy_price", 0.066))
    sell_raw = float(controls.get("flat_export_price", 0.12))
    buy_price_p = buy_raw * 100.0 if buy_raw < 1.0 else buy_raw
    sell_price_p = sell_raw * 100.0 if sell_raw < 1.0 else sell_raw
    margin_mult = 1.0 + (float(controls.get("arbitrage_margin", 10.0)) / 100.0)

    is_flat_arb_profitable = sell_price_p > (buy_price_p * margin_mult)
    break_even_export_p = (buy_price_p / efficiency) * margin_mult

    base_load = coordinator.storage.data.get("hourly_load_profile", [1.0] * 24)
    hp_load = [0.0] * 24
    if coordinator.heat_pump_enabled and controls.get("hp_quarantine", True):
        hp_rows = coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", [])
        for row in hp_rows[:24]:
            dt_obj = parse_local_naive(row.get("datetime"))
            if dt_obj and 0 <= dt_obj.hour < 24:
                hp_load[dt_obj.hour] = float(row.get("elec_demand_kwh", 0.0))

    export_lookup = extract_rates_lookup(coordinator, CONF_AGILE_EXPORT_RATES)

    def simulate_day(
        target_date: datetime.datetime, solcast_key: str
    ) -> tuple[float, float, float, float, bool]:
        arb_target_soc = 100.0 if target_date.weekday() == 6 else 95.0
        max_allowed_kwh = (arb_target_soc / 100.0) * battery_size_kwh
        raw_pv = extract_solcast_hourly(coordinator, solcast_key, apply_local_damping=True)

        current_acc = 0.0
        min_acc = 0.0
        max_acc = 0.0
        for h in range(5, 24):
            current_acc += raw_pv[h] - (float(base_load[h]) + hp_load[h])
            min_acc = min(min_acc, current_acc)
            max_acc = max(max_acc, current_acc)

        strat_a = (
            max(floor_kwh, min(floor_kwh - min_acc, battery_size_kwh)) / battery_size_kwh
        ) * 100.0
        strat_b = (
            max(floor_kwh, min(battery_size_kwh - max_acc, battery_size_kwh)) / battery_size_kwh
        ) * 100.0
        blended = (strat_a * (1.0 - bias_fraction)) + (strat_b * bias_fraction)

        if not is_agile_mode:
            chosen = arb_target_soc if is_flat_arb_profitable else blended
            return strat_a, strat_b, blended, chosen, is_flat_arb_profitable

        solar_slots = [0.0] * 48
        load_slots = [0.0] * 48
        target_export_slots = [0.0] * 48
        base_dt = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
        has_profitable_exp = False

        for h in range(24):
            solar_slots[h * 2] = raw_pv[h] / 2.0
            solar_slots[h * 2 + 1] = raw_pv[h] / 2.0
            tot_h = (float(base_load[h]) + hp_load[h]) / 2.0
            load_slots[h * 2] = tot_h
            load_slots[h * 2 + 1] = tot_h

        for s in range(48):
            slot_dt = base_dt + datetime.timedelta(minutes=30 * s)
            rate = export_lookup.get(slot_dt, 0.0)
            if s >= 10 and rate >= break_even_export_p:
                has_profitable_exp = True
                target_export_slots[s] = max_export_rate_kw * 0.5

        def can_survive(start_kwh: float) -> bool:
            cur = start_kwh
            for s in range(10, 48):
                cur = min(
                    max_allowed_kwh,
                    cur + solar_slots[s] - load_slots[s] - target_export_slots[s],
                )
                if cur < floor_kwh:
                    return False
            return True

        if has_profitable_exp:
            if can_survive(floor_kwh):
                opt_kwh = floor_kwh
            elif not can_survive(max_allowed_kwh):
                opt_kwh = max_allowed_kwh
            else:
                low, high = floor_kwh, max_allowed_kwh
                for _ in range(12):
                    mid = (low + high) / 2.0
                    if can_survive(mid):
                        high = mid
                    else:
                        low = mid
                opt_kwh = high
            dyn_pct = (opt_kwh / battery_size_kwh) * 100.0
            return strat_a, strat_b, blended, max(blended, dyn_pct), True

        return strat_a, strat_b, blended, blended, False

    t_a, t_b, t_blend, t_final, t_arb = simulate_day(now, CONF_SOLCAST_TODAY)
    tomorrow = now + datetime.timedelta(days=1)
    m_a, m_b, m_blend, m_final, m_arb = simulate_day(tomorrow, CONF_SOLCAST_TOMORROW)

    is_planning_tomorrow = now.hour >= 18
    active_final, active_a, active_b, active_blend, active_arb = (
        (m_final, m_a, m_b, m_blend, m_arb)
        if is_planning_tomorrow
        else (t_final, t_a, t_b, t_blend, t_arb)
    )
    day_tag = "Tomorrow" if is_planning_tomorrow else "Today"

    if is_agile_mode:
        strat_name = (
            f"Agile Peak Arbitrage ({round(active_final):.0f}%)"
            if active_arb
            else f"Agile Solar Void ({day_tag})"
        )
    elif active_arb:
        strat_name = "Arbitrage (Profitable)"
    else:
        strat_name = f"Solar Void ({day_tag})"

    coordinator.data["overnight_target_soc"] = round(active_final, 1)
    coordinator.data["is_arbitrage_profitable"] = active_arb
    coordinator.data["overnight_target_attrs"] = {
        "last_calculated": now.strftime("%Y-%m-%d %H:%M:%S"),
        "active_strategy": strat_name,
        "is_agile_mode": is_agile_mode,
        "is_arbitrage_profitable": active_arb,
        "effective_break_even_export_p": round(break_even_export_p, 2),
        "strategy_a_lean_pct": round(active_a, 1),
        "strategy_b_conservative_pct": round(active_b, 1),
        "blended_soc_pct": round(active_blend, 1),
    }
