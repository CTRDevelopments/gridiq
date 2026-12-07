"""Overnight target SoC planner engine."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    DEFAULT_BATTERY_WEAR_COST_GBP,
)
from .helpers import (
    extract_rates_lookup,
    extract_solcast_hourly,
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    is_dt_in_offpeak,
    parse_local_naive,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


async def async_calculate_target(coordinator: GridIQCoordinator) -> None:
    """Calculate required off-peak charge target (%) for the active/upcoming off-peak window."""
    now = dt_util.now().replace(tzinfo=None)
    controls = coordinator.controls
    offpeak_windows = get_offpeak_windows(coordinator)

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
    wear_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    buy_price_p = buy_raw * 100.0 if buy_raw < 1.0 else buy_raw
    sell_price_p = sell_raw * 100.0 if sell_raw < 1.0 else sell_raw
    wear_cost_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw
    margin_mult = 1.0 + (float(controls.get("arbitrage_margin", 10.0)) / 100.0)

    is_flat_arb_profitable = sell_price_p > (buy_price_p * margin_mult + wear_cost_p)
    break_even_export_p = (buy_price_p / efficiency) * margin_mult + wear_cost_p

    base_load = coordinator.storage.data.get("hourly_load_profile", [1.0] * 24)
    hp_load_map: dict[tuple[datetime.date, int], float] = {}
    if coordinator.heat_pump_enabled and controls.get("hp_quarantine", True):
        hp_rows = coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", [])
        for row in hp_rows:
            dt_obj = parse_local_naive(row.get("datetime"))
            if dt_obj:
                hp_load_map[(dt_obj.date(), dt_obj.hour)] = float(
                    row.get("elec_demand_kwh", 0.0)
                )

    pv_today = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
    pv_tomorrow = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True
    )
    if sum(pv_tomorrow) == 0.0:
        pv_tomorrow = list(pv_today)

    export_lookup = extract_rates_lookup(coordinator, CONF_AGILE_EXPORT_RATES)

    # Resolve the active or next upcoming off-peak charging window
    active_span = get_active_offpeak_span(now, offpeak_windows)
    if active_span is not None:
        _, charge_end_dt = active_span
    else:
        next_start = get_next_offpeak_start(now, offpeak_windows, max_lookahead_hours=72)
        if next_start is not None:
            next_span = get_active_offpeak_span(next_start, offpeak_windows)
            charge_end_dt = (
                next_span[1]
                if next_span is not None
                else (next_start + datetime.timedelta(hours=6))
            )
        else:
            base = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if now.hour >= 6:
                base += datetime.timedelta(days=1)
            charge_end_dt = base + datetime.timedelta(hours=5, minutes=30)

    next_recharge_dt = get_next_offpeak_start(
        charge_end_dt, offpeak_windows, max_lookahead_hours=72
    )
    if next_recharge_dt is None or next_recharge_dt <= charge_end_dt:
        next_recharge_dt = charge_end_dt + datetime.timedelta(hours=18)

    # Sunday BMS 100% balancing calibration target; 95% on all other days
    target_day = charge_end_dt.date()
    arb_target_soc = 100.0 if target_day.weekday() == 6 else 95.0

    # Build 30-minute slots from charge_end_dt -> next_recharge_dt
    total_mins = max(30, int((next_recharge_dt - charge_end_dt).total_seconds() // 60))
    num_slots = max(1, (total_mins + 29) // 30)

    has_profitable_exp = False
    current_acc = 0.0
    min_acc = 0.0
    max_acc = 0.0

    for s in range(num_slots):
        slot_dt = charge_end_dt + datetime.timedelta(minutes=30 * s)
        h = slot_dt.hour
        d_key = slot_dt.date()
        pv_arr = pv_today if d_key == now.date() else pv_tomorrow
        pv_slot = pv_arr[h] / 2.0
        hp_slot = hp_load_map.get((d_key, h), 0.0) / 2.0
        ld_slot = (float(base_load[h]) / 2.0) + hp_slot

        current_acc += pv_slot - ld_slot
        min_acc = min(min_acc, current_acc)
        max_acc = max(max_acc, current_acc)

        if is_agile_mode and not is_dt_in_offpeak(slot_dt, offpeak_windows):
            rate = export_lookup.get(slot_dt)
            if rate is None:
                # Mirror simulator.py fallback when tomorrow's 16:00 rates aren't published yet
                rate = export_lookup.get(slot_dt - datetime.timedelta(days=1), 0.0)
            if float(rate) >= break_even_export_p:
                has_profitable_exp = True

    strat_a = (
        max(floor_kwh, min(floor_kwh - min_acc, battery_size_kwh)) / battery_size_kwh
    ) * 100.0
    strat_b = (
        max(floor_kwh, min(battery_size_kwh - max_acc, battery_size_kwh)) / battery_size_kwh
    ) * 100.0
    blended = (strat_a * (1.0 - bias_fraction)) + (strat_b * bias_fraction)

    if not is_agile_mode:
        active_arb = is_flat_arb_profitable
        active_final = max(blended, arb_target_soc) if active_arb else blended
    elif has_profitable_exp:
        active_arb = True
        active_final = max(blended, arb_target_soc)
    else:
        active_arb = False
        active_final = blended

    day_tag = "Tomorrow" if target_day > now.date() else "Today"
    if is_agile_mode:
        strat_name = (
            f"Agile Peak Arbitrage ({round(active_final):.0f}%)"
            if active_arb
            else f"Agile Solar Void ({day_tag})"
        )
    elif active_arb:
        strat_name = f"Arbitrage ({round(active_final):.0f}%)"
    else:
        strat_name = f"Solar Void ({day_tag})"

    coordinator.data["overnight_target_soc"] = round(active_final, 1)
    coordinator.data["is_arbitrage_profitable"] = active_arb
    coordinator.data["overnight_target_attrs"] = {
        "last_calculated": now.strftime("%Y-%m-%d %H:%M:%S"),
        "active_strategy": strat_name,
        "target_window_end": charge_end_dt.strftime("%a %H:%M"),
        "next_recharge_start": next_recharge_dt.strftime("%a %H:%M"),
        "is_agile_mode": is_agile_mode,
        "is_arbitrage_profitable": active_arb,
        "effective_break_even_export_p": round(break_even_export_p, 2),
        "strategy_a_lean_pct": round(active_a := strat_a, 1),
        "strategy_b_conservative_pct": round(active_b := strat_b, 1),
        "blended_soc_pct": round(blended, 1),
    }
