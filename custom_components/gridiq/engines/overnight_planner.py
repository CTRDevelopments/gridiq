"""Overnight target SoC planner engine."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    CONF_BATTERY_SOC,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_TARIFF_REGION,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_MAX_GRID_CHARGE_SOC,
    DEFAULT_TARIFF_REGION,
    DEFAULT_WEEKLY_BALANCE_ENABLED,
)
from .battery_learner import (
    SOC_BUCKETS,
    build_effective_rate_curves,
    build_effective_rate_grid,
    estimate_tapered_charge_hours,
    get_battery_temp_c,
    get_effective_battery_params,
)
from .load_forecaster import compute_load_model, predict_hourly_load_kwh
from .helpers import (
    extract_solcast_hourly,
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    parse_local_naive,
)
from .simulator import (
    _is_solar_balanced_recently,
    _resolve_active_and_compare_pairings,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


async def async_calculate_target(coordinator: GridIQCoordinator) -> None:
    """Calculate required off-peak charge target (%) for the active/upcoming off-peak window."""
    now = dt_util.now().replace(tzinfo=None)
    start_sim_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    controls = coordinator.controls
    cfg = coordinator.config
    offpeak_windows = get_offpeak_windows(coordinator)

    battery_size_kwh, efficiency = get_effective_battery_params(coordinator)
    batt_temp_c, batt_temp_measured = get_battery_temp_c(coordinator)
    charge_grid_6x7, _, _, _, _, _ = build_effective_rate_grid(coordinator)
    charge_curve_slice, _ = build_effective_rate_curves(coordinator, temp_c=batt_temp_c)
    from .plan_overrides import get_active_plan_override

    from .dispatcher import _resolve_effective_hw_min_soc

    plan_ov = get_active_plan_override(coordinator, now=now)
    _, floor_pct = _resolve_effective_hw_min_soc(
        coordinator, float(controls.get("min_target_soc", 20.0))
    )
    if plan_ov and plan_ov.get("min_soc_floor_pct") is not None:
        floor_pct = max(floor_pct, float(plan_ov["min_soc_floor_pct"]))
    floor_kwh = (floor_pct / 100.0) * battery_size_kwh
    solar_estimate_mode = str(controls.get("solar_forecast_estimate", "P50 (Expected)"))

    raw_max_grid_soc = float(controls.get("max_grid_charge_soc", DEFAULT_MAX_GRID_CHARGE_SOC))
    if plan_ov and plan_ov.get("target_soc_pct") is not None:
        raw_max_grid_soc = max(raw_max_grid_soc, float(plan_ov["target_soc_pct"]))
    max_grid_soc = max(
        min(100.0, floor_pct + 5.0),
        min(100.0, raw_max_grid_soc),
    )
    weekly_balance_enabled = bool(
        controls.get("weekly_balance_enabled", DEFAULT_WEEKLY_BALANCE_ENABLED)
    )
    solar_balanced_recently = _is_solar_balanced_recently(coordinator, now)

    if getattr(coordinator, "is_offgrid_mode", False):
        from .offgrid_generator import compute_auto_bulk_cutoff_soc

        bulk = compute_auto_bulk_cutoff_soc(coordinator, now=now)
        tgt_soc = round(float(bulk["bulk_cutoff_soc"]), 1)
        coordinator.data["overnight_target_soc"] = tgt_soc
        coordinator.data["overnight_target_attrs"] = {
            "target_soc": tgt_soc,
            "reason": bulk["reason"],
            "offgrid_mode": True,
            "taper_knee_soc": bulk["taper_knee_soc"],
            "solar_headroom_soc": bulk["solar_headroom_soc"],
        }
        return
    active_pairing_id, _ = _resolve_active_and_compare_pairings(coordinator)
    region = str(cfg.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
    enable_agile_forecast = bool(
        cfg.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST)
    )

    active_rates = resolve_pairing_rates(
        coordinator,
        active_pairing_id,
        start_sim_dt,
        region=region,
        enable_agile_forecast=enable_agile_forecast,
        is_active_pairing=True,
        num_slots=96,
    )

    is_dynamic_export = active_rates.export_is_dynamic
    wear_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    wear_cost_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw
    margin_mult = 1.0 + (float(controls.get("arbitrage_margin", 10.0)) / 100.0)

    today_imp = active_rates.import_p[:48]
    offpeak_rates = [
        active_rates.import_p[i] for i in range(48) if active_rates.offpeak_mask[i]
    ]
    buy_price_p = (
        min(offpeak_rates)
        if offpeak_rates
        else (min(today_imp) if today_imp else 7.0)
    )
    sell_price_p = max(active_rates.export_p[:48]) if active_rates.export_p else 12.0

    charge_only_mode = bool(getattr(coordinator, "is_charge_only_mode", False))
    break_even_export_p = (max(0.0, buy_price_p) / efficiency) * margin_mult + wear_cost_p
    is_flat_arb_profitable = (not charge_only_mode) and (sell_price_p >= break_even_export_p)

    load_model = compute_load_model(coordinator, now=now)
    load_day_cache: dict[datetime.date, str] = {}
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
            base = start_sim_dt + (
                datetime.timedelta(days=1) if now.hour >= 6 else datetime.timedelta(0)
            )
            charge_end_dt = base + datetime.timedelta(hours=5, minutes=30)

    next_recharge_dt = get_next_offpeak_start(
        charge_end_dt, offpeak_windows, max_lookahead_hours=72
    )
    if next_recharge_dt is None or next_recharge_dt <= charge_end_dt:
        next_recharge_dt = charge_end_dt + datetime.timedelta(hours=18)

    target_day = charge_end_dt.date()
    sunday_balance_active = (
        target_day.weekday() == 6
        and weekly_balance_enabled
        and (not solar_balanced_recently)
    )
    arb_target_soc = 100.0 if sunday_balance_active else max_grid_soc

    total_mins = max(30, int((next_recharge_dt - charge_end_dt).total_seconds() // 60))
    num_slots = max(1, (total_mins + 29) // 30)

    curtail_thresh_p = float(
        cfg.get(CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P, DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P)
    )
    has_profitable_exp = False
    has_neg_export_solar = False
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
        res_hr_kwh = predict_hourly_load_kwh(
            load_model, coordinator.hass, slot_dt, day_type_cache=load_day_cache
        )
        ld_slot = (res_hr_kwh / 2.0) + hp_slot

        current_acc += pv_slot - ld_slot
        min_acc = min(min_acc, current_acc)
        max_acc = max(max_acc, current_acc)

        slot_offset = int((slot_dt - start_sim_dt).total_seconds() // 1800)
        if 0 <= slot_offset < 96:
            exp_rate = active_rates.export_p[slot_offset]
            is_op_slot = active_rates.offpeak_mask[slot_offset]
        else:
            fallback_idx = (slot_dt.hour * 2) + (slot_dt.minute // 30)
            exp_rate = active_rates.export_p[fallback_idx]
            is_op_slot = active_rates.offpeak_mask[fallback_idx]

        if (not charge_only_mode) and (not is_op_slot) and float(exp_rate) >= break_even_export_p:
            has_profitable_exp = True
        if (not is_op_slot) and float(exp_rate) < curtail_thresh_p and (pv_slot - ld_slot) > 0.05:
            has_neg_export_solar = True

    # Minimum SoC required to cover demand without dipping below floor_kwh under chosen P10/P50/P90 PV
    strat_a = (
        max(floor_kwh, min(floor_kwh - min_acc, battery_size_kwh)) / battery_size_kwh
    ) * 100.0
    # Maximum SoC that still leaves headroom to absorb midday solar surplus without spilling
    strat_b = (
        max(floor_kwh, min(battery_size_kwh - max_acc, battery_size_kwh)) / battery_size_kwh
    ) * 100.0
    solar_void_target = min(max_grid_soc, strat_a)

    neg_export_headroom_active = False
    if sunday_balance_active:
        active_arb = has_profitable_exp or is_flat_arb_profitable
        active_final = 100.0
    elif has_neg_export_solar:
        active_arb = has_profitable_exp if is_dynamic_export else is_flat_arb_profitable
        headroom_target = min(max_grid_soc, max(strat_a, strat_b))
        active_final = min(arb_target_soc, headroom_target) if active_arb else solar_void_target
        neg_export_headroom_active = True
    elif is_dynamic_export:
        active_arb = has_profitable_exp
        active_final = max(solar_void_target, arb_target_soc) if active_arb else solar_void_target
    else:
        active_arb = is_flat_arb_profitable
        active_final = max(solar_void_target, arb_target_soc) if active_arb else solar_void_target

    day_tag = "Tomorrow" if target_day > now.date() else "Today"
    if sunday_balance_active:
        strat_name = "Weekly Cell Balance (100%)"
    elif neg_export_headroom_active:
        strat_name = f"Negative-Export Solar Headroom ({round(active_final):.0f}%)"
    elif is_dynamic_export:
        strat_name = (
            f"Dynamic Arbitrage ({round(active_final):.0f}%)"
            if active_arb
            else f"Solar Void ({day_tag})"
        )
    elif active_arb:
        strat_name = f"Arbitrage ({round(active_final):.0f}%)"
    elif charge_only_mode:
        strat_name = f"Charge-Only Solar Void ({day_tag})"
    else:
        strat_name = f"Solar Void ({day_tag})"

    curr_soc_raw = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    est_from_soc = (
        max(0.0, min(100.0, curr_soc_raw))
        if curr_soc_raw is not None
        else floor_pct
    )
    est_charge_hrs = estimate_tapered_charge_hours(
        est_from_soc,
        active_final,
        battery_size_kwh,
        efficiency,
        charge_grid_6x7,
        temp_c=batt_temp_c,
        fallback_max_kw=float(controls.get("max_charge_rate", 20.0)),
    )

    coordinator.data["overnight_target_soc"] = round(active_final, 1)
    coordinator.data["is_arbitrage_profitable"] = active_arb
    coordinator.data["overnight_target_attrs"] = {
        "battery_temp_c": round(batt_temp_c, 1),
        "battery_temp_measured": batt_temp_measured,
        "estimated_tapered_charge_hrs": round(est_charge_hrs, 2),
        "charge_curve_kw": {
            SOC_BUCKETS[i][0]: charge_curve_slice[i] for i in range(len(SOC_BUCKETS))
        },
        "last_calculated": now.strftime("%Y-%m-%d %H:%M:%S"),
        "active_pairing_id": active_pairing_id,
        "active_pairing_label": active_rates.label,
        "active_strategy": strat_name,
        "solar_forecast_estimate": solar_estimate_mode,
        "target_window_end": charge_end_dt.strftime("%a %H:%M"),
        "next_recharge_start": next_recharge_dt.strftime("%a %H:%M"),
        "is_agile_mode": is_dynamic_export,
        "is_arbitrage_profitable": active_arb,
        "max_grid_charge_soc": round(max_grid_soc, 1),
        "weekly_balance_enabled": weekly_balance_enabled,
        "solar_balanced_recently": solar_balanced_recently,
        "sunday_balance_active": sunday_balance_active,
        "effective_break_even_export_p": round(break_even_export_p, 2),
        "strategy_a_lean_pct": round(strat_a, 1),
        "strategy_b_solar_void_cap_pct": round(strat_b, 1),
        "blended_soc_pct": round(solar_void_target, 1),
        "negative_export_headroom_active": neg_export_headroom_active,
    }
