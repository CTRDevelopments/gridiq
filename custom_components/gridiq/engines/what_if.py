"""Stateless 48-Hour What-If Scenario Sandbox & Risk-vs-Reward Daily Strategy Auto-Optimizer."""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.catalog import TARIFF_PAIRINGS, get_pairing
from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    CONF_BATTERY_SOC,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_TARIFF_REGION,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    DEFAULT_INVERTER_EFF,
    DEFAULT_LOAD_DRIFT_CAP_PCT,
    DEFAULT_LOAD_FORECAST_SCALING_PCT,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_OFFPEAK_CHARGE_MODE,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_ROUND_TRIP_EFF,
    DEFAULT_SMART_LOAD_FORECASTER,
    DEFAULT_SOLAR_FORECAST_ESTIMATE,
    DEFAULT_STRATEGY_APPETITE_PCT,
    DEFAULT_TARIFF_REGION,
    OFFPEAK_MODE_FULL,
    OFFPEAK_MODE_GENTLE,
    OFFPEAK_MODE_JIT,
)
from .battery_learner import (
    build_effective_rate_grid,
    get_battery_temp_c,
    get_effective_split_efficiencies,
    project_battery_temp_horizon,
)
from .flexibility import get_effective_flexibility_events, resolve_session_import_cap_kwh
from .helpers import (
    extract_free_energy_sessions,
    extract_solcast_hourly,
    parse_local_naive,
    resolve_offpeak_charge_mode,
)
from .load_forecaster import build_load_forecast_horizon
from .simulator import (
    FREE_ENERGY_SAFETY_MARGIN,
    SPIKE_REPLAY_EXPORT_PRESET,
    _async_build_outdoor_temp_horizon,
    _async_resolve_midnight_soc_pct,
    _async_resolve_today_slot_actuals,
    _extract_intelligent_dispatch_horizon,
    _is_solar_balanced_recently,
    _resolve_active_and_compare_pairings,
    _solve_single_pairing_dp,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

# Strict server-side allowlist of non-hardware, non-DNO strategy knobs safe to promote to live
SAFE_STRATEGY_META: dict[str, dict[str, Any]] = {
    "offpeak_charge_mode": {
        "label": "Off-Peak Mode",
        "kind": "select",
        "options": (OFFPEAK_MODE_GENTLE, OFFPEAK_MODE_JIT, OFFPEAK_MODE_FULL),
    },
    "solar_forecast_estimate": {
        "label": "Solar Estimate",
        "kind": "select",
        "options": ("Auto (Risk-Blended)", "Auto (Risk-Cautious)", "P10 (Conservative)", "P50 (Expected)", "P90 (Optimistic)"),
    },
    "min_target_soc": {"label": "Min SoC", "kind": "float", "min": 1.0, "max": 50.0, "fmt": "{:.0f}%"},
    "max_grid_charge_soc": {"label": "Max Grid SoC", "kind": "float", "min": 80.0, "max": 100.0, "fmt": "{:.0f}%"},
    "high_soc_dwell_penalty": {"label": "Dwell Penalty", "kind": "float", "min": 0.0, "max": 1.0, "fmt": "{:.2f}p"},
    "battery_wear_cost": {"label": "Wear Cost", "kind": "float", "min": 0.0, "max": 0.25, "fmt": "pence"},
    "arbitrage_margin": {"label": "Profit Margin", "kind": "float", "min": 0.0, "max": 50.0, "fmt": "{:.0f}%"},
    "peak_arbitrage_topup": {"label": "Peak Top-Up", "kind": "bool"},
    "weekly_balance_enabled": {"label": "Weekly 100% Balance", "kind": "bool"},
    "smart_load_forecaster": {"label": "Smart Load Forecaster", "kind": "bool"},
    "load_forecast_scaling": {"label": "Load Scaling", "kind": "float", "min": 80.0, "max": 130.0, "fmt": "{:.0f}%"},
    "load_drift_cap": {"label": "Live Drift Cap", "kind": "float", "min": 0.0, "max": 40.0, "fmt": "±{:.0f}%"},
    "hp_quarantine": {"label": "HP Quarantine", "kind": "bool"},
}

# Hypothetical-only keys (hardware, DNO limits, tariff swaps, weather stress tests) — NEVER written to live
HYPOTHETICAL_LABELS: dict[str, str] = {
    "battery_capacity": "Battery Size",
    "max_charge_rate": "Max Charge Rate",
    "max_export_rate": "Max Export Rate",
    "inverter_efficiency": "Inverter Efficiency",
    "round_trip_efficiency": "Battery DC Efficiency",
    "apply_learned_battery": "Apply Learned Battery Stats",
    "tariff_pairing_id": "Tariff Pairing",
    "flat_import_override_p": "Flat Import Override",
    "flat_export_override_p": "Flat Export Override",
    "spike_replay_65p": "65p Spike Replay",
    "solar_scale_pct": "Solar Yield Scale",
    "outdoor_temp_shift_c": "Outdoor Temp Shift",
    "extra_ev_kwh": "Overnight EV Charge",
    "free_window_preset": "Free Energy Event",
}

# Tactical subset tuned by the Daily Risk-vs-Reward Auto-Optimizer.
# Keeps physical/DNO limits AND battery-chemistry degradation parameters
# (battery_wear_cost, high_soc_dwell_penalty, inverter/DC efficiencies) strictly fixed!
TACTICAL_AUTO_KEYS: tuple[str, ...] = (
    "offpeak_charge_mode",
    "solar_forecast_estimate",
    "min_target_soc",
    "max_grid_charge_soc",
    "peak_arbitrage_topup",
    "arbitrage_margin",
)

_OPT_DOMAINS: dict[str, tuple[Any, ...]] = {
    "max_grid_charge_soc": (80.0, 85.0, 90.0, 95.0, 100.0),
    "min_target_soc": (10.0, 15.0, 20.0, 25.0, 30.0),
    "solar_forecast_estimate": (
        "P10 (Conservative)",
        "Auto (Risk-Blended)",
        "P50 (Expected)",
        "P90 (Optimistic)",
    ),
    "offpeak_charge_mode": (
        OFFPEAK_MODE_GENTLE,
        OFFPEAK_MODE_JIT,
        OFFPEAK_MODE_FULL,
    ),
    "peak_arbitrage_topup": (False, True),
    "arbitrage_margin": (0.0, 5.0, 10.0, 20.0),
}


def _format_ctrl_val(key: str, val: Any) -> str:
    meta = SAFE_STRATEGY_META.get(key)
    if not meta:
        return str(val)
    kind = meta["kind"]
    if kind == "bool":
        return "ON" if bool(val) else "OFF"
    if kind == "select":
        s = str(val)
        if s == OFFPEAK_MODE_GENTLE:
            return "Gentle"
        if s == OFFPEAK_MODE_JIT:
            return "Just-In-Time"
        if s == OFFPEAK_MODE_FULL:
            return "Full Rate"
        if s.startswith("Auto"):
            return "Auto (Risk-Blended)"
        return s.split(" ")[0]
    fmt = meta.get("fmt", "{:.1f}")
    fval = float(val)
    if fmt == "pence":
        return f"{fval * 100.0:.1f}p"
    if key == "high_soc_dwell_penalty" and fval <= 0.001:
        return "Off"
    if key == "load_drift_cap" and fval <= 0.1:
        return "Off"
    return fmt.format(fval)


def _values_differ(key: str, old_val: Any, new_val: Any) -> bool:
    meta = SAFE_STRATEGY_META.get(key)
    if not meta:
        return old_val != new_val
    if meta["kind"] == "bool":
        return bool(old_val) != bool(new_val)
    if meta["kind"] == "float":
        return abs(float(old_val) - float(new_val)) > 1e-4
    return str(old_val) != str(new_val)


def get_what_if_defaults(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return current live control values + tariff catalog options for the What-If Sandbox UI."""
    controls = coordinator.controls
    active_pid, _ = _resolve_active_and_compare_pairings(coordinator)
    return {
        "values": {
            # Safe strategy knobs
            "offpeak_charge_mode": str(controls.get("offpeak_charge_mode", DEFAULT_OFFPEAK_CHARGE_MODE)),
            "solar_forecast_estimate": str(controls.get("solar_forecast_estimate", DEFAULT_SOLAR_FORECAST_ESTIMATE)),
            "min_target_soc": float(controls.get("min_target_soc", 20.0)),
            "max_grid_charge_soc": float(controls.get("max_grid_charge_soc", 95.0)),
            "high_soc_dwell_penalty": float(controls.get("high_soc_dwell_penalty", DEFAULT_HIGH_SOC_DWELL_PENALTY_P)),
            "battery_wear_cost": float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP)),
            "arbitrage_margin": float(controls.get("arbitrage_margin", 10.0)),
            "peak_arbitrage_topup": bool(controls.get("peak_arbitrage_topup", False)),
            "weekly_balance_enabled": bool(controls.get("weekly_balance_enabled", True)),
            "smart_load_forecaster": bool(controls.get("smart_load_forecaster", DEFAULT_SMART_LOAD_FORECASTER)),
            "load_forecast_scaling": float(controls.get("load_forecast_scaling", DEFAULT_LOAD_FORECAST_SCALING_PCT)),
            "load_drift_cap": float(controls.get("load_drift_cap", DEFAULT_LOAD_DRIFT_CAP_PCT)),
            "hp_quarantine": bool(controls.get("hp_quarantine", True)),
            # Hypothetical hardware & DNO knobs
            "battery_capacity": float(controls.get("battery_capacity", 77.0)),
            "max_charge_rate": float(controls.get("max_charge_rate", 20.0)),
            "max_export_rate": float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)),
            "inverter_efficiency": float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF)),
            "round_trip_efficiency": float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF)),
            "apply_learned_battery": bool(controls.get("apply_learned_battery", False)),
            # Hypothetical tariff, weather & stress knobs
            "tariff_pairing_id": active_pid,
            "flat_import_override_p": None,
            "flat_export_override_p": None,
            "spike_replay_65p": False,
            "solar_scale_pct": 100.0,
            "outdoor_temp_shift_c": 0.0,
            "extra_ev_kwh": 0.0,
            "free_window_preset": "none",
        },
        "pairings": [
            {"id": p.pairing_id, "label": p.label, "supplier": p.supplier}
            for p in TARIFF_PAIRINGS
        ],
        "strategy_appetite_pct": float(controls.get("strategy_appetite_pct", DEFAULT_STRATEGY_APPETITE_PCT)),
        "daily_auto_optimize_strategy": bool(controls.get("daily_auto_optimize_strategy", False)),
        "last_recommendation": dict(coordinator.storage.data.get("last_strategy_recommendation") or {}),
    }


def _compute_no_battery_bill_gbp(
    import_p: list[float],
    export_p: list[float],
    standing_charge_p: float,
    load_horizon: list[float],
    solar_horizon: list[float],
) -> tuple[float, float]:
    """Compute exact 48h & Today electricity bill (GBP) with zero battery storage."""
    today_p = 0.0
    trow_p = 0.0
    for idx in range(96):
        net = float(load_horizon[idx]) - float(solar_horizon[idx])
        cost_p = (net * float(import_p[idx])) if net >= 0.0 else (net * float(export_p[idx]))
        if idx < 48:
            today_p += cost_p
        else:
            trow_p += cost_p
    standing_gbp = standing_charge_p / 100.0
    today_gbp = round((today_p / 100.0) + standing_gbp, 2)
    total_48h_gbp = round(((today_p + trow_p) / 100.0) + (2.0 * standing_gbp), 2)
    return today_gbp, total_48h_gbp


def _compute_efc_from_soc(soc_series: list[float]) -> float:
    """Compute true Equivalent Full Cycles from a 96-slot SoC % curve (200% total |ΔSoC| = 1.0 cyc)."""
    if len(soc_series) < 2:
        return 0.0
    total_delta = sum(abs(float(soc_series[i]) - float(soc_series[i - 1])) for i in range(1, len(soc_series)))
    return round(total_delta / 200.0, 2)


def _extract_dp_kpis(
    res: dict[str, Any],
    battery_cap_kwh: float,
    floor_pct: float,
    import_p: list[float],
    offpeak_mask: list[bool],
) -> dict[str, Any]:
    """Extract rich financial, risk, and battery longevity KPIs from a 96-slot DP solve."""
    plan = list(res.get("plan") or res.get("plan_today") or []) + list(res.get("plan_tomorrow") or [])
    chg_kwh = 0.0
    exp_kwh = 0.0
    peak_imp_kwh = 0.0
    dwell_hi_hrs = 0.0
    floor_hrs = 0.0
    soc_series: list[float] = []
    exp_series: list[float] = []
    chg_series: list[float] = []

    for idx, row in enumerate(plan[:96]):
        soc_v = float(row.get("soc", 0.0))
        soc_series.append(round(soc_v, 1))
        st = row.get("state")
        kw = float(row.get("kw", 0.0))
        if st == "📥":
            chg_kwh += kw * 0.5
            chg_series.append(round(kw, 2))
            exp_series.append(0.0)
        elif st == "📤":
            exp_kwh += kw * 0.5
            exp_series.append(round(kw, 2))
            chg_series.append(0.0)
        else:
            exp_series.append(0.0)
            chg_series.append(0.0)

        if soc_v >= 90.0:
            dwell_hi_hrs += 0.5
        if soc_v <= floor_pct + 1.5:
            floor_hrs += 0.5
            # Rough proxy for peak-rate grid reliance when pinned on floor
            if idx < len(offpeak_mask) and not offpeak_mask[idx] and float(import_p[idx]) > 15.0:
                net_def = max(0.0, float(row.get("load", 0.0)) - float(row.get("pv", 0.0)))
                peak_imp_kwh += net_def

    efc = _compute_efc_from_soc(soc_series)
    peak_soc = round(max(soc_series), 1) if soc_series else 0.0
    min_soc = round(min(soc_series), 1) if soc_series else 0.0

    return {
        "today_net_gbp": round(float(res.get("today_net_gbp", 0.0)), 2),
        "tomorrow_net_gbp": round(float(res.get("tomorrow_net_gbp", 0.0)), 2),
        "total_48h_net_gbp": round(float(res.get("total_48h_net_gbp", 0.0)), 2),
        "charge_kwh_48h": round(chg_kwh, 1),
        "export_kwh_48h": round(exp_kwh, 1),
        "peak_import_kwh_48h": round(peak_imp_kwh, 1),
        "estimated_cycles_48h": efc,
        "high_soc_dwell_hrs": round(dwell_hi_hrs, 1),
        "floor_exposure_hrs": round(floor_hrs, 1),
        "peak_soc_pct": peak_soc,
        "min_soc_pct": min_soc,
        "end_of_48h_soc_pct": round(float(res.get("end_of_48h_soc_pct", 0.0)), 1),
        "soc_96": soc_series,
        "export_kw_96": exp_series,
        "charge_kw_96": chg_series,
    }


def _build_rates_spec(
    coordinator: GridIQCoordinator,
    pairing_id: str,
    start_sim_dt: datetime.datetime,
    active_pairing_id: str,
    *,
    flat_import_override_p: float | None = None,
    flat_export_override_p: float | None = None,
    spike_replay_65p: bool = False,
) -> dict[str, Any]:
    cfg = coordinator.config
    region = str(cfg.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
    enable_agile_forecast = bool(cfg.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST))
    r = resolve_pairing_rates(
        coordinator,
        pairing_id,
        start_sim_dt,
        region=region,
        enable_agile_forecast=enable_agile_forecast,
        is_active_pairing=(pairing_id == active_pairing_id),
        num_slots=96,
    )
    imp_p = list(r.import_p)
    exp_p = list(r.export_p)
    conf_exp = list(r.confirmed_export_mask)

    if flat_import_override_p is not None:
        v = max(-50.0, min(200.0, float(flat_import_override_p)))
        imp_p = [v] * 96
    if flat_export_override_p is not None:
        v = max(0.0, min(200.0, float(flat_export_override_p)))
        exp_p = [v] * 96
        conf_exp = [True] * 96
    if spike_replay_65p:
        for idx in range(96):
            slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
            hhmm = slot_time.strftime("%H:%M")
            if hhmm in SPIKE_REPLAY_EXPORT_PRESET:
                exp_p[idx] = float(SPIKE_REPLAY_EXPORT_PRESET[hhmm])
                conf_exp[idx] = True

    return {
        "pairing_id": r.pairing_id,
        "label": r.label,
        "short_label": r.short_label,
        "supplier": r.supplier,
        "region": r.region,
        "import_p": imp_p,
        "export_p": exp_p,
        "standing_charge_p": r.standing_charge_p,
        "offpeak_mask": list(r.offpeak_mask),
        "confirmed_import_mask": list(r.confirmed_import_mask),
        "confirmed_export_mask": conf_exp,
        "import_source": "sandbox_override" if flat_import_override_p is not None else r.import_source,
        "export_source": "sandbox_spike" if spike_replay_65p else ("sandbox_override" if flat_export_override_p is not None else r.export_source),
        "import_is_dynamic": r.import_is_dynamic,
        "export_is_dynamic": bool(r.export_is_dynamic or spike_replay_65p),
        "supports_smart_slots": r.supports_smart_slots,
        "forecast_slots_count": r.forecast_slots_count,
    }


def _evaluate_scenario_sync(
    *,
    start_sim_dt: datetime.datetime,
    rates_spec: dict[str, Any],
    midnight_start_pct: float,
    live_start_pct: float,
    battery_cap_kwh: float,
    floor_pct: float,
    max_grid_soc: float,
    max_charge_kw: float,
    max_export_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    arbitrage_margin_pct: float,
    wear_cost_p: float,
    offpeak_mode_key: str,
    peak_arbitrage_enabled: bool,
    weekly_balance_needed: bool,
    high_soc_dwell_penalty_p: float,
    load_horizon: list[float],
    solar_horizon: list[float],
    free_session_horizon: list[bool],
    free_overlap_hrs_horizon: list[float],
    free_cap_import_kwh_horizon: list[float],
    intelligent_slot_horizon: list[bool],
    t_now: int,
    t_now_rem_hrs: float,
    actual_spend_gbp: float,
    actual_rebate_gbp: float,
    actual_slots: list[dict[str, Any]],
    charge_grid_6x7: list[list[float]] | None,
    discharge_grid_6x7: list[list[float]] | None,
    batt_temp_horizon: list[float] | None,
    flex_export_bonus_p_horizon: list[float],
    flex_power_up_mask: list[bool],
    flex_power_down_mask: list[bool],
    flex_vpp_yield_mask: list[bool],
    flex_event_labels: list[str],
    return_plan: bool = False,
) -> dict[str, Any]:
    """Pure-Python single-scenario DP solve suitable for executor thread."""
    eff_ac_to_ac = round((inverter_eff * inverter_eff) * battery_dc_rte, 4)
    floor_kwh = (floor_pct / 100.0) * battery_cap_kwh
    max_grid_kwh = (max(floor_pct + 5.0, min(100.0, max_grid_soc)) / 100.0) * battery_cap_kwh
    res = _solve_single_pairing_dp(
        rates_spec,
        start_sim_dt=start_sim_dt,
        midnight_start_kwh=(midnight_start_pct / 100.0) * battery_cap_kwh,
        live_start_kwh=(live_start_pct / 100.0) * battery_cap_kwh,
        battery_capacity_kwh=battery_cap_kwh,
        floor_kwh=floor_kwh,
        max_grid_charge_kwh=max_grid_kwh,
        max_charge_rate_kw=max_charge_kw,
        max_export_rate_kw=max_export_kw,
        efficiency_loss=eff_ac_to_ac,
        arbitrage_margin_pct=arbitrage_margin_pct,
        wear_cost_p=wear_cost_p,
        gentle_offpeak_enabled=(offpeak_mode_key == "gentle"),
        offpeak_hold_hours=DEFAULT_OFFPEAK_HOLD_HOURS,
        peak_arbitrage_enabled=peak_arbitrage_enabled,
        weekly_balance_needed=weekly_balance_needed,
        load_horizon=load_horizon,
        solar_horizon=solar_horizon,
        free_session_horizon=free_session_horizon,
        free_overlap_hrs_horizon=free_overlap_hrs_horizon,
        free_cap_import_kwh_horizon=free_cap_import_kwh_horizon,
        intelligent_slot_horizon=intelligent_slot_horizon,
        t_now=t_now,
        t_now_rem_hrs=t_now_rem_hrs,
        is_active_pairing=True,
        actual_spend_today_gbp=actual_spend_gbp,
        actual_rebate_today_gbp=actual_rebate_gbp,
        actual_slots=actual_slots,
        charge_grid_6x7=charge_grid_6x7,
        discharge_grid_6x7=discharge_grid_6x7,
        batt_temp_horizon=batt_temp_horizon,
        inverter_eff=inverter_eff,
        battery_dc_rte=battery_dc_rte,
        flex_export_bonus_p_horizon=flex_export_bonus_p_horizon,
        flex_power_up_mask=flex_power_up_mask,
        flex_power_down_mask=flex_power_down_mask,
        flex_vpp_yield_mask=flex_vpp_yield_mask,
        flex_event_labels=flex_event_labels,
        high_soc_dwell_penalty_p=high_soc_dwell_penalty_p,
        offpeak_charge_mode=offpeak_mode_key,
    )
    kpis = _extract_dp_kpis(
        res,
        battery_cap_kwh=battery_cap_kwh,
        floor_pct=floor_pct,
        import_p=rates_spec["import_p"],
        offpeak_mask=rates_spec["offpeak_mask"],
    )
    if return_plan:
        kpis["_plan_96"] = list(res.get("plan") or res.get("plan_today") or []) + list(
            res.get("plan_tomorrow") or []
        )
    return kpis


async def _async_prepare_shared_context(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
) -> dict[str, Any]:
    """Read-only snapshot of live 48h environment (never mutates coordinator state)."""
    start_sim_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    controls = coordinator.controls
    active_pid, _ = _resolve_active_and_compare_pairings(coordinator)
    live_rates_spec = _build_rates_spec(coordinator, active_pid, start_sim_dt, active_pid)

    clock_slot = min(95, max(0, int((now.hour * 60 + now.minute) / 30)))
    elapsed_in_slot_sec = ((now.minute % 30) * 60) + now.second
    t_now_rem_hrs = 0.5 if clock_slot == 0 else max(0.05, min(0.5, (1800.0 - elapsed_in_slot_sec) / 3600.0))

    live_soc_raw = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    live_start_pct = float(live_soc_raw) if live_soc_raw is not None else 50.0
    floor_pct = float(controls.get("min_target_soc", 20.0))
    midnight_start_pct = await _async_resolve_midnight_soc_pct(
        coordinator, start_sim_dt, live_start_pct, floor_pct, is_clock_midnight=(clock_slot == 0)
    )

    outdoor_temp_horizon = await _async_build_outdoor_temp_horizon(coordinator, start_sim_dt)
    batt_temp_c, batt_temp_measured = get_battery_temp_c(coordinator)
    bl_state = coordinator.storage.data.get("battery_learning", {})
    thermal_model = dict(bl_state.get("thermal_model") or {}) if isinstance(bl_state, dict) else {}

    # Flexibility & Free sessions
    flex_events = get_effective_flexibility_events(coordinator, now=now)
    free_sessions = extract_free_energy_sessions(coordinator)
    free_cap_kwh = float(controls.get("free_energy_cap", 0.0))
    free_session_horizon = [False] * 96
    free_overlap_hrs_horizon = [0.0] * 96
    free_cap_import_kwh_horizon = [0.0] * 96
    flex_export_bonus_p_horizon = [0.0] * 96
    flex_power_up_mask = [False] * 96
    flex_power_down_mask = [False] * 96
    flex_vpp_yield_mask = [False] * 96
    flex_event_labels = [""] * 96

    for idx in range(96):
        slot_start = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        slot_end = slot_start + datetime.timedelta(minutes=30)
        covered_up = False
        for ev in flex_events:
            ov_start = max(slot_start, ev.start)
            ov_end = min(slot_end, ev.end)
            if ov_end <= ov_start:
                continue
            ov_hrs = (ov_end - ov_start).total_seconds() / 3600.0
            if not flex_event_labels[idx]:
                flex_event_labels[idx] = ev.label
            if ev.provider == "axle" and ev.dispatch_mode == "events_only":
                flex_vpp_yield_mask[idx] = True
            if ev.direction == "power_up":
                covered_up = True
                flex_power_up_mask[idx] = True
                free_session_horizon[idx] = True
                free_overlap_hrs_horizon[idx] = min(0.5, max(free_overlap_hrs_horizon[idx], ov_hrs))
                eff_cap = resolve_session_import_cap_kwh(ev, free_cap_kwh)
                if eff_cap > 0.0:
                    sess_hrs = max(0.0833, (ev.end - ev.start).total_seconds() / 3600.0)
                    capped_kw = min(30.0, (eff_cap * FREE_ENERGY_SAFETY_MARGIN) / sess_hrs)
                    free_cap_import_kwh_horizon[idx] = capped_kw * ov_hrs
                else:
                    free_cap_import_kwh_horizon[idx] = 0.0
            elif ev.direction == "power_down":
                flex_power_down_mask[idx] = True
                eff_bonus = (
                    float(ev.effective_reward_p_per_kwh)
                    if (ev.provider == "octopus" and ev.baseline_days_sampled >= 3 and ev.effective_reward_p_per_kwh is not None)
                    else float(ev.reward_p_per_kwh)
                )
                flex_export_bonus_p_horizon[idx] = max(flex_export_bonus_p_horizon[idx], eff_bonus)
        if not covered_up:
            for s_start, s_end in free_sessions:
                ov_start = max(slot_start, s_start)
                ov_end = min(slot_end, s_end)
                if ov_end > ov_start:
                    ov_hrs = (ov_end - ov_start).total_seconds() / 3600.0
                    free_session_horizon[idx] = True
                    free_overlap_hrs_horizon[idx] = min(0.5, free_overlap_hrs_horizon[idx] + ov_hrs)
                    if free_cap_kwh > 0.0:
                        sess_hrs = max(0.0833, (s_end - s_start).total_seconds() / 3600.0)
                        capped_kw = min(30.0, (free_cap_kwh * FREE_ENERGY_SAFETY_MARGIN) / sess_hrs)
                        free_cap_import_kwh_horizon[idx] += capped_kw * ov_hrs

    intelligent_slot_horizon = _extract_intelligent_dispatch_horizon(coordinator, start_sim_dt, clock_slot)

    # Pre-extract HP hourly map
    hp_hourly_map: dict[str, float] = {}
    if coordinator.heat_pump_enabled:
        for row in coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", []):
            dt_obj = parse_local_naive(row.get("datetime"))
            if dt_obj:
                hp_hourly_map[dt_obj.strftime("%Y-%m-%d %H")] = float(row.get("elec_demand_kwh", 0.0))

    # Pre-extract all 4 Solcast bands so What-If & Auto-Optimizer can switch bands instantly
    pv_by_mode: dict[str, list[float]] = {}
    for mode_name in ("Auto (Risk-Blended)", "Auto (Risk-Cautious)", "P10 (Conservative)", "P50 (Expected)", "P90 (Optimistic)"):
        pv_t = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True, estimate_mode=mode_name)
        pv_tm = extract_solcast_hourly(coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True, estimate_mode=mode_name)
        if sum(pv_tm) == 0.0:
            pv_tm = list(pv_t)
        pv_by_mode[mode_name] = [float((pv_t + pv_tm)[min(47, i // 2)]) / 2.0 for i in range(96)]

    # Actual billing & slots
    spend_attrs = coordinator.data.get("daily_electricity_spend_attrs", {})
    native_spend = float(
        spend_attrs.get("import_cost_gbp")
        if isinstance(spend_attrs, dict) and spend_attrs.get("import_cost_gbp") is not None
        else (coordinator.data.get("daily_electricity_spend_gbp", 0.0) or 0.0)
    )
    native_rebate = float(coordinator.data.get("daily_electricity_rebate_gbp", 0.0) or 0.0)

    # Resolve ResolvedTariffRates-like object for actual_slots helper
    active_rates_obj = resolve_pairing_rates(
        coordinator,
        active_pid,
        start_sim_dt,
        region=str(coordinator.config.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION),
        enable_agile_forecast=bool(coordinator.config.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST)),
        is_active_pairing=True,
        num_slots=96,
    )
    actual_slots = await _async_resolve_today_slot_actuals(
        coordinator, start_sim_dt, clock_slot, active_rates_obj, free_session_horizon, intelligent_slot_horizon
    )

    charge_grid_6x7, discharge_grid_6x7, _, _, _, _ = build_effective_rate_grid(coordinator)

    return {
        "now": now,
        "start_sim_dt": start_sim_dt,
        "active_pid": active_pid,
        "live_rates_spec": live_rates_spec,
        "clock_slot": clock_slot,
        "t_now_rem_hrs": t_now_rem_hrs,
        "live_start_pct": live_start_pct,
        "midnight_start_pct": midnight_start_pct,
        "outdoor_temp_horizon": outdoor_temp_horizon,
        "batt_temp_c": batt_temp_c,
        "batt_temp_measured": batt_temp_measured,
        "thermal_model": thermal_model,
        "free_session_horizon": free_session_horizon,
        "free_overlap_hrs_horizon": free_overlap_hrs_horizon,
        "free_cap_import_kwh_horizon": free_cap_import_kwh_horizon,
        "intelligent_slot_horizon": intelligent_slot_horizon,
        "flex_export_bonus_p_horizon": flex_export_bonus_p_horizon,
        "flex_power_up_mask": flex_power_up_mask,
        "flex_power_down_mask": flex_power_down_mask,
        "flex_vpp_yield_mask": flex_vpp_yield_mask,
        "flex_event_labels": flex_event_labels,
        "hp_hourly_map": hp_hourly_map,
        "pv_by_mode": pv_by_mode,
        "actual_spend_gbp": native_spend,
        "actual_rebate_gbp": native_rebate,
        "actual_slots": actual_slots,
        "charge_grid_6x7": charge_grid_6x7,
        "discharge_grid_6x7": discharge_grid_6x7,
        "solar_balanced_recently": _is_solar_balanced_recently(coordinator, now),
    }


def _build_load_horizon_with_temp(
    coordinator: GridIQCoordinator,
    ctx: dict[str, Any],
    *,
    smart_enabled: bool,
    load_scaling_pct: float,
    drift_cap_pct: float,
    hp_quarantine: bool,
    outdoor_temp_shift_c: float = 0.0,
    extra_ev_kwh: float = 0.0,
    offpeak_mask: list[bool] | None = None,
) -> tuple[list[float], list[float] | None]:
    """Build 96-slot load horizon & shifted outdoor temperature horizon without mutating controls."""
    base_out = ctx["outdoor_temp_horizon"]
    if base_out is not None:
        shifted_out = [round(float(t) + outdoor_temp_shift_c, 1) for t in base_out]
    elif abs(outdoor_temp_shift_c) > 0.01:
        shifted_out = [round(12.0 + outdoor_temp_shift_c, 1)] * 96
    else:
        shifted_out = None

    out_hourly_48 = [shifted_out[min(95, h * 2)] for h in range(48)] if shifted_out else None

    # Temporarily evaluate with a shallow copy of controls (never mutating coordinator.controls!)
    orig_controls = coordinator.controls
    tmp_controls = dict(orig_controls)
    tmp_controls["smart_load_forecaster"] = smart_enabled
    tmp_controls["load_forecast_scaling"] = load_scaling_pct
    tmp_controls["load_drift_cap"] = drift_cap_pct
    coordinator.controls = tmp_controls
    try:
        house_48, _ = build_load_forecast_horizon(
            coordinator,
            ctx["start_sim_dt"],
            hours=48,
            outdoor_temp_horizon_hourly=out_hourly_48,
            now=ctx["now"],
        )
    finally:
        coordinator.controls = orig_controls

    hp_map = ctx["hp_hourly_map"]
    start_dt = ctx["start_sim_dt"]
    use_hp = bool(coordinator.heat_pump_enabled and hp_quarantine)
    horizon = [0.0] * 96
    for idx in range(96):
        slot_dt = start_dt + datetime.timedelta(minutes=30 * idx)
        base_slot = float(house_48[min(47, idx // 2)]) / 2.0
        hp_slot = (hp_map.get(slot_dt.strftime("%Y-%m-%d %H"), 0.0) / 2.0) if use_hp else 0.0
        horizon[idx] = base_slot + hp_slot

    # Optional hypothetical overnight EV charge distributed across upcoming off-peak slots
    if extra_ev_kwh > 0.1:
        mask = offpeak_mask or ctx["live_rates_spec"]["offpeak_mask"]
        op_slots = [i for i in range(ctx["clock_slot"], 96) if i < len(mask) and mask[i]]
        if not op_slots:
            op_slots = [i for i in range(max(ctx["clock_slot"], 48), min(96, max(ctx["clock_slot"], 48) + 12))]
        if op_slots:
            per_slot = float(extra_ev_kwh) / len(op_slots)
            for i in op_slots:
                horizon[i] += per_slot

    return horizon, shifted_out


async def async_run_what_if(
    coordinator: GridIQCoordinator,
    overrides: dict[str, Any] | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Run completely isolated 48h What-If DP comparison against Live Baseline & No-Battery."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None, microsecond=0)
    elif now.tzinfo is not None:
        now = now.replace(tzinfo=None, microsecond=0)

    ovr = dict(overrides or {})
    defaults = get_what_if_defaults(coordinator)["values"]
    merged = {**defaults, **ovr}
    ctx = await _async_prepare_shared_context(coordinator, now)

    # 1. Build Live Baseline inputs
    live_cap_kwh, live_inv_eff, live_dc_rte = get_effective_split_efficiencies(coordinator)
    live_load_96, live_out_96 = _build_load_horizon_with_temp(
        coordinator,
        ctx,
        smart_enabled=bool(defaults["smart_load_forecaster"]),
        load_scaling_pct=float(defaults["load_forecast_scaling"]),
        drift_cap_pct=float(defaults["load_drift_cap"]),
        hp_quarantine=bool(defaults["hp_quarantine"]),
    )
    live_sol_mode = str(defaults["solar_forecast_estimate"])
    live_solar_96 = list(ctx["pv_by_mode"].get(live_sol_mode, ctx["pv_by_mode"]["P50 (Expected)"]))
    live_batt_temp_96 = project_battery_temp_horizon(
        ctx["batt_temp_c"], live_out_96, ctx["thermal_model"], is_measured=ctx["batt_temp_measured"]
    )
    live_wear_raw = float(defaults["battery_wear_cost"])
    live_wear_p = live_wear_raw * 100.0 if live_wear_raw < 1.0 else live_wear_raw

    # 2. Build What-If Scenario inputs
    wi_pid = str(merged.get("tariff_pairing_id") or ctx["active_pid"])
    flat_imp_ovr = merged.get("flat_import_override_p")
    flat_exp_ovr = merged.get("flat_export_override_p")
    flat_imp_ovr = float(flat_imp_ovr) if flat_imp_ovr not in (None, "") else None
    flat_exp_ovr = float(flat_exp_ovr) if flat_exp_ovr not in (None, "") else None
    spike_65p = bool(merged.get("spike_replay_65p", False))

    wi_rates_spec = _build_rates_spec(
        coordinator,
        wi_pid,
        ctx["start_sim_dt"],
        ctx["active_pid"],
        flat_import_override_p=flat_imp_ovr,
        flat_export_override_p=flat_exp_ovr,
        spike_replay_65p=spike_65p,
    )
    temp_shift_c = max(-10.0, min(10.0, float(merged.get("outdoor_temp_shift_c", 0.0))))
    extra_ev_kwh = max(0.0, min(100.0, float(merged.get("extra_ev_kwh", 0.0))))
    wi_load_96, wi_out_96 = _build_load_horizon_with_temp(
        coordinator,
        ctx,
        smart_enabled=bool(merged["smart_load_forecaster"]),
        load_scaling_pct=float(merged["load_forecast_scaling"]),
        drift_cap_pct=float(merged["load_drift_cap"]),
        hp_quarantine=bool(merged["hp_quarantine"]),
        outdoor_temp_shift_c=temp_shift_c,
        extra_ev_kwh=extra_ev_kwh,
        offpeak_mask=wi_rates_spec["offpeak_mask"],
    )
    wi_sol_mode = str(merged.get("solar_forecast_estimate", live_sol_mode))
    sol_scale = max(0.0, min(2.0, float(merged.get("solar_scale_pct", 100.0)) / 100.0))
    wi_solar_base = ctx["pv_by_mode"].get(wi_sol_mode, ctx["pv_by_mode"]["P50 (Expected)"])
    wi_solar_96 = [round(v * sol_scale, 4) for v in wi_solar_base]

    wi_batt_temp_96 = project_battery_temp_horizon(
        ctx["batt_temp_c"] + (temp_shift_c * 0.35),
        wi_out_96,
        ctx["thermal_model"],
        is_measured=ctx["batt_temp_measured"],
    )

    # Hypothetical Free Energy / Power Up injection
    wi_free_hor = list(ctx["free_session_horizon"])
    wi_free_ov = list(ctx["free_overlap_hrs_horizon"])
    wi_free_cap = list(ctx["free_cap_import_kwh_horizon"])
    wi_flex_up = list(ctx["flex_power_up_mask"])
    free_preset = str(merged.get("free_window_preset", "none")).lower()
    if free_preset in ("happy_hour_1h", "power_up_2h"):
        # Inject tomorrow 13:00-14:00 (slots 74..75) or 13:00-15:00 (slots 74..77)
        span_slots = [74, 75] if free_preset == "happy_hour_1h" else [74, 75, 76, 77]
        for s_idx in span_slots:
            wi_free_hor[s_idx] = True
            wi_free_ov[s_idx] = 0.5
            wi_flex_up[s_idx] = True
            wi_free_cap[s_idx] = (16.0 * FREE_ENERGY_SAFETY_MARGIN * 0.5) if free_preset == "happy_hour_1h" else 0.0

    # Hardware / efficiency overrides
    wi_cap_kwh = max(5.0, min(250.0, float(merged["battery_capacity"])))
    wi_max_chg = max(0.5, min(50.0, float(merged["max_charge_rate"])))
    wi_max_exp = max(0.0, min(50.0, float(merged["max_export_rate"])))
    wi_inv_eff = max(0.75, min(1.0, float(merged["inverter_efficiency"])))
    wi_dc_rte = max(0.50, min(1.0, float(merged["round_trip_efficiency"])))
    wi_wear_raw = float(merged["battery_wear_cost"])
    wi_wear_p = wi_wear_raw * 100.0 if wi_wear_raw < 1.0 else wi_wear_raw

    # Scale rate curves proportionally if hypothetical max charge/export changed or learned disabled
    use_learned = bool(merged["apply_learned_battery"])
    if use_learned and ctx["charge_grid_6x7"] is not None:
        chg_ratio = wi_max_chg / max(0.5, float(defaults["max_charge_rate"]))
        exp_ratio = wi_max_exp / max(0.1, float(defaults["max_export_rate"])) if float(defaults["max_export_rate"]) > 0.05 else 1.0
        wi_chg_grid = [[round(v * chg_ratio, 2) for v in row] for row in ctx["charge_grid_6x7"]]
        wi_dis_grid = [[round(v * exp_ratio, 2) for v in row] for row in ctx["discharge_grid_6x7"]]
    else:
        wi_chg_grid = None
        wi_dis_grid = None

    def _run_both_sync() -> tuple[dict[str, Any], dict[str, Any]]:
        live_kpi = _evaluate_scenario_sync(
            start_sim_dt=ctx["start_sim_dt"],
            rates_spec=ctx["live_rates_spec"],
            midnight_start_pct=ctx["midnight_start_pct"],
            live_start_pct=ctx["live_start_pct"],
            battery_cap_kwh=live_cap_kwh,
            floor_pct=float(defaults["min_target_soc"]),
            max_grid_soc=float(defaults["max_grid_charge_soc"]),
            max_charge_kw=float(defaults["max_charge_rate"]),
            max_export_kw=float(defaults["max_export_rate"]),
            inverter_eff=live_inv_eff,
            battery_dc_rte=live_dc_rte,
            arbitrage_margin_pct=float(defaults["arbitrage_margin"]),
            wear_cost_p=live_wear_p,
            offpeak_mode_key=resolve_offpeak_charge_mode(defaults),
            peak_arbitrage_enabled=bool(defaults["peak_arbitrage_topup"]),
            weekly_balance_needed=bool(defaults["weekly_balance_enabled"]) and (not ctx["solar_balanced_recently"]),
            high_soc_dwell_penalty_p=float(defaults["high_soc_dwell_penalty"]),
            load_horizon=live_load_96,
            solar_horizon=live_solar_96,
            free_session_horizon=ctx["free_session_horizon"],
            free_overlap_hrs_horizon=ctx["free_overlap_hrs_horizon"],
            free_cap_import_kwh_horizon=ctx["free_cap_import_kwh_horizon"],
            intelligent_slot_horizon=ctx["intelligent_slot_horizon"],
            t_now=ctx["clock_slot"],
            t_now_rem_hrs=ctx["t_now_rem_hrs"],
            actual_spend_gbp=ctx["actual_spend_gbp"],
            actual_rebate_gbp=ctx["actual_rebate_gbp"],
            actual_slots=ctx["actual_slots"],
            charge_grid_6x7=ctx["charge_grid_6x7"],
            discharge_grid_6x7=ctx["discharge_grid_6x7"],
            batt_temp_horizon=live_batt_temp_96,
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"],
            flex_power_up_mask=ctx["flex_power_up_mask"],
            flex_power_down_mask=ctx["flex_power_down_mask"],
            flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
            flex_event_labels=ctx["flex_event_labels"],
            return_plan=True,
        )
        wi_kpi = _evaluate_scenario_sync(
            start_sim_dt=ctx["start_sim_dt"],
            rates_spec=wi_rates_spec,
            midnight_start_pct=ctx["midnight_start_pct"],
            live_start_pct=ctx["live_start_pct"],
            battery_cap_kwh=wi_cap_kwh,
            floor_pct=float(merged["min_target_soc"]),
            max_grid_soc=float(merged["max_grid_charge_soc"]),
            max_charge_kw=wi_max_chg,
            max_export_kw=wi_max_exp,
            inverter_eff=wi_inv_eff,
            battery_dc_rte=wi_dc_rte,
            arbitrage_margin_pct=float(merged["arbitrage_margin"]),
            wear_cost_p=wi_wear_p,
            offpeak_mode_key=resolve_offpeak_charge_mode(merged),
            peak_arbitrage_enabled=bool(merged["peak_arbitrage_topup"]),
            weekly_balance_needed=bool(merged["weekly_balance_enabled"]) and (not ctx["solar_balanced_recently"]),
            high_soc_dwell_penalty_p=float(merged["high_soc_dwell_penalty"]),
            load_horizon=wi_load_96,
            solar_horizon=wi_solar_96,
            free_session_horizon=wi_free_hor,
            free_overlap_hrs_horizon=wi_free_ov,
            free_cap_import_kwh_horizon=wi_free_cap,
            intelligent_slot_horizon=ctx["intelligent_slot_horizon"],
            t_now=ctx["clock_slot"],
            t_now_rem_hrs=ctx["t_now_rem_hrs"],
            actual_spend_gbp=ctx["actual_spend_gbp"],
            actual_rebate_gbp=ctx["actual_rebate_gbp"],
            actual_slots=ctx["actual_slots"],
            charge_grid_6x7=wi_chg_grid,
            discharge_grid_6x7=wi_dis_grid,
            batt_temp_horizon=wi_batt_temp_96,
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"],
            flex_power_up_mask=wi_flex_up,
            flex_power_down_mask=ctx["flex_power_down_mask"],
            flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
            flex_event_labels=ctx["flex_event_labels"],
            return_plan=True,
        )
        live_plan = live_kpi.pop("_plan_96", [])
        wi_plan = wi_kpi.pop("_plan_96", [])
        p50_sol = list(ctx["pv_by_mode"]["P50 (Expected)"])
        p10_sol = list(ctx["pv_by_mode"]["P10 (Conservative)"])
        wi_p50_sol = [round(v * sol_scale, 4) for v in p50_sol]
        wi_p10_sol = [round(v * sol_scale, 4) for v in p10_sol]
        live_exp_rep = _replay_committed_plan_open_loop(
            live_plan, real_solar_96=p50_sol, real_load_96=live_load_96,
            rates_spec=ctx["live_rates_spec"], battery_cap_kwh=live_cap_kwh,
            floor_pct=float(defaults["min_target_soc"]), max_grid_soc=float(defaults["max_grid_charge_soc"]),
            max_charge_kw=float(defaults["max_charge_rate"]), max_export_kw=float(defaults["max_export_rate"]),
            inverter_eff=live_inv_eff, battery_dc_rte=live_dc_rte, wear_cost_p=live_wear_p,
            midnight_start_pct=ctx["midnight_start_pct"], live_start_pct=ctx["live_start_pct"],
            t_now=ctx["clock_slot"], t_now_rem_hrs=ctx["t_now_rem_hrs"], actual_slots=ctx["actual_slots"],
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"], flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
        )
        live_stress_rep = _replay_committed_plan_open_loop(
            live_plan, real_solar_96=p10_sol, real_load_96=[round(v * 1.15, 4) for v in live_load_96],
            rates_spec=ctx["live_rates_spec"], battery_cap_kwh=live_cap_kwh,
            floor_pct=float(defaults["min_target_soc"]), max_grid_soc=float(defaults["max_grid_charge_soc"]),
            max_charge_kw=float(defaults["max_charge_rate"]), max_export_kw=float(defaults["max_export_rate"]),
            inverter_eff=live_inv_eff, battery_dc_rte=live_dc_rte, wear_cost_p=live_wear_p,
            midnight_start_pct=ctx["midnight_start_pct"], live_start_pct=ctx["live_start_pct"],
            t_now=ctx["clock_slot"], t_now_rem_hrs=ctx["t_now_rem_hrs"], actual_slots=ctx["actual_slots"],
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"], flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
        )
        wi_exp_rep = _replay_committed_plan_open_loop(
            wi_plan, real_solar_96=wi_p50_sol, real_load_96=wi_load_96,
            rates_spec=wi_rates_spec, battery_cap_kwh=wi_cap_kwh,
            floor_pct=float(merged["min_target_soc"]), max_grid_soc=float(merged["max_grid_charge_soc"]),
            max_charge_kw=wi_max_chg, max_export_kw=wi_max_exp,
            inverter_eff=wi_inv_eff, battery_dc_rte=wi_dc_rte, wear_cost_p=wi_wear_p,
            midnight_start_pct=ctx["midnight_start_pct"], live_start_pct=ctx["live_start_pct"],
            t_now=ctx["clock_slot"], t_now_rem_hrs=ctx["t_now_rem_hrs"], actual_slots=ctx["actual_slots"],
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"], flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
        )
        wi_stress_rep = _replay_committed_plan_open_loop(
            wi_plan, real_solar_96=wi_p10_sol, real_load_96=[round(v * 1.15, 4) for v in wi_load_96],
            rates_spec=wi_rates_spec, battery_cap_kwh=wi_cap_kwh,
            floor_pct=float(merged["min_target_soc"]), max_grid_soc=float(merged["max_grid_charge_soc"]),
            max_charge_kw=wi_max_chg, max_export_kw=wi_max_exp,
            inverter_eff=wi_inv_eff, battery_dc_rte=wi_dc_rte, wear_cost_p=wi_wear_p,
            midnight_start_pct=ctx["midnight_start_pct"], live_start_pct=ctx["live_start_pct"],
            t_now=ctx["clock_slot"], t_now_rem_hrs=ctx["t_now_rem_hrs"], actual_slots=ctx["actual_slots"],
            flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"], flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
        )
        live_kpi["stress_regret_gbp"] = round(max(0.0, live_stress_rep["econ_adj_48h_gbp"] - live_exp_rep["econ_adj_48h_gbp"]), 2)
        live_kpi["stress_floor_exposure_hrs"] = live_stress_rep["floor_exposure_hrs"]
        live_kpi["stress_peak_import_kwh"] = live_stress_rep["peak_import_kwh"]
        wi_kpi["stress_regret_gbp"] = round(max(0.0, wi_stress_rep["econ_adj_48h_gbp"] - wi_exp_rep["econ_adj_48h_gbp"]), 2)
        wi_kpi["stress_floor_exposure_hrs"] = wi_stress_rep["floor_exposure_hrs"]
        wi_kpi["stress_peak_import_kwh"] = wi_stress_rep["peak_import_kwh"]
        return live_kpi, wi_kpi

    live_kpi, wi_kpi = await coordinator.hass.async_add_executor_job(_run_both_sync)
    nobatt_today_gbp, nobatt_48h_gbp = _compute_no_battery_bill_gbp(
        wi_rates_spec["import_p"],
        wi_rates_spec["export_p"],
        float(wi_rates_spec["standing_charge_p"]),
        wi_load_96,
        wi_solar_96,
    )

    # Explicit itemised diff for Safe Strategy Knobs vs Skipped Hypothetical Overrides
    safe_changes: list[dict[str, Any]] = []
    for k, meta in SAFE_STRATEGY_META.items():
        if _values_differ(k, defaults[k], merged[k]):
            safe_changes.append({
                "key": k,
                "label": meta["label"],
                "old_value": defaults[k],
                "new_value": merged[k],
                "old_display": _format_ctrl_val(k, defaults[k]),
                "new_display": _format_ctrl_val(k, merged[k]),
                "summary": f"{meta['label']}: {_format_ctrl_val(k, defaults[k])} → {_format_ctrl_val(k, merged[k])}",
            })

    skipped_hypothetical: list[str] = []
    for hk, hlabel in HYPOTHETICAL_LABELS.items():
        dv = defaults.get(hk)
        mv = merged.get(hk)
        if hk in ("flat_import_override_p", "flat_export_override_p"):
            if mv not in (None, ""):
                skipped_hypothetical.append(hlabel)
        elif isinstance(dv, bool):
            if bool(dv) != bool(mv):
                skipped_hypothetical.append(hlabel)
        elif isinstance(dv, (int, float)):
            if abs(float(dv) - float(mv)) > 1e-4:
                skipped_hypothetical.append(hlabel)
        elif str(dv) != str(mv):
            skipped_hypothetical.append(hlabel)

    today_lbl = now.strftime("%a %d %b")
    tmrw_lbl = (now + datetime.timedelta(days=1)).strftime("%a %d %b")
    horizon_label = f"Today ({today_lbl}) + Tomorrow ({tmrw_lbl})"
    end_48h = ctx["start_sim_dt"] + datetime.timedelta(hours=48)
    remaining_hours = round(max(1.0, (end_48h - now).total_seconds() / 3600.0), 1)
    conf_imp = wi_rates_spec.get("confirmed_import_mask") or []
    conf_exp = wi_rates_spec.get("confirmed_export_mask") or []
    tomorrow_rates_confirmed = bool(
        len(conf_imp) >= 96 and all(conf_imp[48:96]) and len(conf_exp) >= 96 and all(conf_exp[48:96])
    )
    has_any_change = bool(safe_changes or skipped_hypothetical)
    wi_brain_head, wi_brain_sub = _build_strategy_brain_summary(
        baseline={
            "expected_48h_gbp": live_kpi["total_48h_net_gbp"],
            "stress_regret_gbp": live_kpi.get("stress_regret_gbp", 0.0),
            "dwell_hrs": live_kpi["high_soc_dwell_hrs"],
            "cycles_48h": live_kpi["estimated_cycles_48h"],
        },
        recommended={
            "name": "your What-If scenario",
            "expected_48h_gbp": wi_kpi["total_48h_net_gbp"],
            "stress_regret_gbp": wi_kpi.get("stress_regret_gbp", 0.0),
            "dwell_hrs": wi_kpi["high_soc_dwell_hrs"],
            "cycles_48h": wi_kpi["estimated_cycles_48h"],
        },
        changes=safe_changes if has_any_change else [],
        horizon_label=horizon_label,
        remaining_hours=remaining_hours,
        tomorrow_rates_confirmed=tomorrow_rates_confirmed,
        appetite_pct=None,
        appetite_label=wi_rates_spec["label"],
        candidates_evaluated=None,
        is_what_if=True,
        has_any_change=has_any_change,
    )
    return {
        "sandbox": True,
        "clock_slot": ctx["clock_slot"],
        "tariff_label": wi_rates_spec["label"],
        "horizon_label": horizon_label,
        "remaining_hours": remaining_hours,
        "tomorrow_rates_confirmed": tomorrow_rates_confirmed,
        "brain_headline": wi_brain_head,
        "brain_subline": wi_brain_sub,
        "live": live_kpi,
        "what_if": wi_kpi,
        "no_battery": {
            "today_net_gbp": nobatt_today_gbp,
            "total_48h_net_gbp": nobatt_48h_gbp,
            "savings_vs_no_battery_48h_gbp": round(nobatt_48h_gbp - wi_kpi["total_48h_net_gbp"], 2),
        },
        "delta": {
            "today_gbp": round(wi_kpi["today_net_gbp"] - live_kpi["today_net_gbp"], 2),
            "total_48h_gbp": round(wi_kpi["total_48h_net_gbp"] - live_kpi["total_48h_net_gbp"], 2),
            "cycles_48h": round(wi_kpi["estimated_cycles_48h"] - live_kpi["estimated_cycles_48h"], 2),
            "dwell_hrs": round(wi_kpi["high_soc_dwell_hrs"] - live_kpi["high_soc_dwell_hrs"], 1),
        },
        "safe_changes": safe_changes,
        "skipped_hypothetical": skipped_hypothetical,
        "generated_at": now.isoformat(),
    }


async def async_apply_safe_strategy(
    coordinator: GridIQCoordinator,
    strategy_overrides: dict[str, Any],
) -> dict[str, Any]:
    """Apply ONLY server-side allowlisted SAFE_STRATEGY_KEYS to live controls & persist to storage."""
    applied: list[dict[str, Any]] = []
    rejected: list[str] = []

    for key, raw_val in (strategy_overrides or {}).items():
        if key not in SAFE_STRATEGY_META:
            rejected.append(str(key))
            continue
        meta = SAFE_STRATEGY_META[key]
        kind = meta["kind"]
        if kind == "bool":
            clean_val: Any = bool(raw_val)
        elif kind == "select":
            s_val = str(raw_val)
            if s_val not in meta["options"]:
                rejected.append(str(key))
                continue
            clean_val = s_val
        else:
            try:
                f_val = float(raw_val)
            except (ValueError, TypeError):
                rejected.append(str(key))
                continue
            clean_val = max(float(meta["min"]), min(float(meta["max"]), f_val))

        old_val = coordinator.controls.get(key)
        if _values_differ(key, old_val, clean_val):
            coordinator.controls[key] = clean_val
            coordinator.storage.set_persisted_control(key, clean_val)
            if key == "offpeak_charge_mode":
                is_gentle = clean_val == OFFPEAK_MODE_GENTLE
                coordinator.controls["gentle_offpeak_charging"] = is_gentle
                coordinator.storage.set_persisted_control("gentle_offpeak_charging", is_gentle)
            if key == "min_target_soc":
                coordinator.storage.get_inverter_baseline()["user_min_soc_explicit"] = True
            applied.append({
                "key": key,
                "label": meta["label"],
                "old_display": _format_ctrl_val(key, old_val),
                "new_display": _format_ctrl_val(key, clean_val),
                "summary": f"{meta['label']}: {_format_ctrl_val(key, old_val)} → {_format_ctrl_val(key, clean_val)}",
            })

    if applied:
        await coordinator.storage.async_save()
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
        if coordinator.controls.get("dispatcher_enable", True):
            await coordinator.async_run_dispatcher()
        coordinator.async_set_updated_data(coordinator.data)

    return {
        "applied_count": len(applied),
        "applied": applied,
        "rejected": rejected,
    }


def _replay_committed_plan_open_loop(
    plan_96: list[dict[str, Any]],
    *,
    real_solar_96: list[float],
    real_load_96: list[float],
    rates_spec: dict[str, Any],
    battery_cap_kwh: float,
    floor_pct: float,
    max_grid_soc: float,
    max_charge_kw: float,
    max_export_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    wear_cost_p: float,
    midnight_start_pct: float,
    live_start_pct: float,
    t_now: int,
    t_now_rem_hrs: float,
    actual_slots: list[dict[str, Any]],
    flex_export_bonus_p_horizon: list[float],
    flex_vpp_yield_mask: list[bool],
) -> dict[str, Any]:
    """Replay a candidate's FROZEN 96-slot committed schedule open-loop against a realized world.

    The battery follows the planned charge/export schedule from the candidate's forecast belief,
    clipped strictly by physical battery capacity and floor_kwh. If afternoon clouds (P10) or
    higher load (+15%) drain the battery to floor_kwh early, voluntary export stops and any
    remaining house deficit must be imported from the grid at that slot's real import rate.
    """
    cap_kwh = max(1.0, float(battery_cap_kwh))
    floor_kwh = (max(10.0, float(floor_pct)) / 100.0) * cap_kwh
    default_grid_cap_kwh = (max(floor_pct + 5.0, min(100.0, float(max_grid_soc))) / 100.0) * cap_kwh

    eff_inv = max(0.75, min(1.0, float(inverter_eff)))
    dc_rte = max(0.50, min(1.0, float(battery_dc_rte)))
    eta_bat_1way = math.sqrt(dc_rte)
    eta_ac_to_dc = eff_inv * eta_bat_1way
    eta_dc_to_ac = eff_inv * eta_bat_1way

    import_p = rates_spec["import_p"]
    export_p = rates_spec["export_p"]
    offpeak_mask = rates_spec["offpeak_mask"]
    standing_gbp = float(rates_spec.get("standing_charge_p", 0.0)) / 100.0

    op_rates = [float(import_p[i]) for i in range(min(96, len(import_p))) if i < len(offpeak_mask) and offpeak_mask[i]]
    cheap_ref_imp_p = min(op_rates) if op_rates else (min(import_p) if import_p else 7.0)
    terminal_kwh_value_p = max(0.0, (max(0.0, cheap_ref_imp_p) * eta_dc_to_ac) - float(wear_cost_p))

    soc_curr = (float(midnight_start_pct) / 100.0) * cap_kwh
    live_start_kwh = (float(live_start_pct) / 100.0) * cap_kwh

    today_cost_p = 0.0
    total_cost_p = 0.0
    peak_imp_kwh = 0.0
    dwell_hi_hrs = 0.0
    floor_hrs = 0.0
    peak_soc_pct = 0.0
    soc_series: list[float] = []
    exp_series: list[float] = []

    for idx in range(min(96, len(plan_96))):
        if idx == t_now and t_now > 0:
            soc_curr = live_start_kwh

        row = plan_96[idx]
        p_imp = float(import_p[idx]) if idx < len(import_p) else 25.0
        p_exp = (float(export_p[idx]) if idx < len(export_p) else 12.0) + (
            float(flex_export_bonus_p_horizon[idx]) if idx < len(flex_export_bonus_p_horizon) else 0.0
        )
        is_op = bool(offpeak_mask[idx]) if idx < len(offpeak_mask) else False

        # Past slots before now use historical/actual slot costs unchanged across candidates
        if idx < t_now:
            if idx < len(actual_slots) and actual_slots[idx].get("has_data"):
                rec = actual_slots[idx]
                slot_c = (float(rec.get("import_gbp", 0.0)) - float(rec.get("export_gbp", 0.0))) * 100.0
            else:
                slot_c = float(row.get("cost", 0.0)) * 100.0
            total_cost_p += slot_c
            if idx < 48:
                today_cost_p += slot_c
            soc_pct_past = float(row.get("soc", 0.0))
            soc_series.append(round(soc_pct_past, 1))
            exp_series.append(round(float(row.get("kw", 0.0)), 2) if row.get("state") == "📤" else 0.0)
            if soc_pct_past >= 90.0:
                dwell_hi_hrs += 0.5
            peak_soc_pct = max(peak_soc_pct, soc_pct_past)
            continue

        slot_hrs = t_now_rem_hrs if idx == t_now else 0.5
        frac = slot_hrs / 0.5
        pv = max(0.0, float(real_solar_96[idx])) * frac
        ld = max(0.0, float(real_load_96[idx])) * frac

        state = str(row.get("state") or "─")
        plan_kw = max(0.0, float(row.get("kw") or 0.0))
        is_yield = bool(flex_vpp_yield_mask[idx]) if idx < len(flex_vpp_yield_mask) else False

        # Resolve committed charge target ceiling for this slot
        raw_lim = row.get("limit")
        if raw_lim not in (None, ""):
            try:
                grid_cap_kwh = (max(0.0, min(100.0, float(raw_lim))) / 100.0) * cap_kwh
            except (ValueError, TypeError):
                grid_cap_kwh = default_grid_cap_kwh
        else:
            grid_cap_kwh = default_grid_cap_kwh

        soc_start_pct = (soc_curr / cap_kwh) * 100.0
        grid_imp = 0.0
        grid_exp = 0.0
        grid_exp_vol = 0.0

        if not is_yield and state == "📥" and plan_kw >= 0.5 and soc_curr < grid_cap_kwh - 0.02:
            eff_chg_kw = min(plan_kw, float(max_charge_kw))
            chg_req = min(
                eff_chg_kw * slot_hrs,
                max(0.0, (grid_cap_kwh - soc_curr) / eta_ac_to_dc),
            )
            act_chg = chg_req * eta_ac_to_dc
            soc_curr += act_chg
            grid_imp += chg_req
            if pv > ld:
                sol_bat = min((pv - ld) * eta_bat_1way, max(0.0, cap_kwh - soc_curr))
                soc_curr += sol_bat
                grid_exp += max(0.0, (pv - ld) - (sol_bat / eta_bat_1way))
            else:
                grid_imp += ld - pv
        else:
            if not is_yield and state == "📤" and plan_kw >= 0.5:
                eff_exp_kw = min(plan_kw, float(max_export_kw))
                grid_exp_vol = min(
                    eff_exp_kw * slot_hrs,
                    max(0.0, soc_curr - floor_kwh) * eta_dc_to_ac,
                )
                act_dis = grid_exp_vol / eta_dc_to_ac
                soc_curr -= act_dis
                grid_exp += grid_exp_vol

            net = pv - ld
            if net > 0.0:
                sol_bat = min(net * eta_bat_1way, max(0.0, cap_kwh - soc_curr))
                soc_curr += sol_bat
                grid_exp += max(0.0, net - (sol_bat / eta_bat_1way))
            else:
                house_ac_from_batt = min(-net, max(0.0, soc_curr - floor_kwh) * eta_dc_to_ac)
                bat_house = house_ac_from_batt / eta_dc_to_ac
                soc_curr -= bat_house
                shortfall = (-net) - house_ac_from_batt
                grid_imp += shortfall
                if shortfall > 0.01 and (not is_op) and p_imp > 15.0:
                    peak_imp_kwh += shortfall

        slot_c = (grid_imp * p_imp) - (grid_exp * p_exp)
        total_cost_p += slot_c
        if idx < 48:
            today_cost_p += slot_c

        soc_series.append(round(soc_start_pct, 1))
        exp_series.append(round(grid_exp_vol / max(0.05, slot_hrs), 2) if grid_exp_vol > 0.02 else 0.0)
        soc_pct = (soc_curr / cap_kwh) * 100.0
        peak_soc_pct = max(peak_soc_pct, soc_start_pct, soc_pct)
        if soc_pct >= 90.0:
            dwell_hi_hrs += slot_hrs
        if soc_curr <= floor_kwh + (0.015 * cap_kwh):
            floor_hrs += slot_hrs

    today_cash_gbp = round((today_cost_p / 100.0) + standing_gbp, 2)
    cash_48h_gbp = round((total_cost_p / 100.0) + (2.0 * standing_gbp), 2)
    terminal_credit_gbp = ((soc_curr - live_start_kwh) * terminal_kwh_value_p) / 100.0
    econ_adj_48h_gbp = round(cash_48h_gbp - terminal_credit_gbp, 3)
    efc = _compute_efc_from_soc(soc_series)

    return {
        "today_net_gbp": today_cash_gbp,
        "cash_48h_gbp": cash_48h_gbp,
        "econ_adj_48h_gbp": econ_adj_48h_gbp,
        "end_soc_pct": round((soc_curr / cap_kwh) * 100.0, 1),
        "peak_soc_pct": round(peak_soc_pct, 1),
        "peak_import_kwh": round(peak_imp_kwh, 2),
        "cycles_48h": efc,
        "dwell_hrs": round(dwell_hi_hrs, 1),
        "floor_exposure_hrs": round(floor_hrs, 1),
        "soc_96": soc_series,
        "export_kw_96": exp_series,
    }


def _describe_tactical_profile(tac: dict[str, Any], is_current: bool = False) -> str:
    if is_current:
        return "Current Live"
    cap_txt = f"{int(round(float(tac['max_grid_charge_soc'])))}% Cap"
    mode_s = _format_ctrl_val("offpeak_charge_mode", tac["offpeak_charge_mode"])
    sol_s = _format_ctrl_val("solar_forecast_estimate", tac["solar_forecast_estimate"])
    if sol_s.startswith("Auto"):
        sol_s = "Auto PV"
    return f"{cap_txt} · {mode_s} · {sol_s}"


def get_optimize_progress(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return live progress snapshot for an in-flight Mode 2 Strategy Auto-Optimize run."""
    raw = getattr(coordinator, "_opt_progress", None)
    if not isinstance(raw, dict):
        return {"running": False, "pct": 0, "done": 0, "total": 0, "stage": ""}
    return dict(raw)


def _fmt_gbp_plain(val: float) -> str:
    v = round(float(val), 2)
    return f"-£{abs(v):.2f}" if v < -0.004 else f"£{abs(v):.2f}"


def _build_strategy_brain_summary(
    *,
    baseline: dict[str, Any],
    recommended: dict[str, Any],
    changes: list[dict[str, Any]],
    horizon_label: str,
    remaining_hours: float,
    tomorrow_rates_confirmed: bool,
    appetite_pct: float | None,
    appetite_label: str,
    candidates_evaluated: int | None,
    is_what_if: bool = False,
    has_any_change: bool | None = None,
) -> tuple[str, str]:
    """Build a Live-tab Brain-style plain-English verdict for Mode 1 What-If or Mode 2 Auto-Optimize."""
    rem_txt = f"{remaining_hours:.0f}h remaining"
    rate_txt = "Tomorrow rates confirmed" if tomorrow_rates_confirmed else "Tomorrow rates estimated (confirm ~16:00)"
    any_chg = bool(has_any_change) if has_any_change is not None else bool(changes)

    if not any_chg:
        if is_what_if:
            headline = (
                f"What-If matches your current live settings "
                f"({_fmt_gbp_plain(baseline['expected_48h_gbp'])} expected 48h net)."
            )
            subline = f"Covers {horizon_label} ({rem_txt}) · Tariff: {appetite_label} · {rate_txt} · Tweak any slider or preset to compare."
        else:
            headline = (
                f"Current live settings are already optimal for 48h "
                f"({_fmt_gbp_plain(baseline['expected_48h_gbp'])} expected net)."
            )
            subline = (
                f"Covers {horizon_label} ({rem_txt}) · {candidates_evaluated} plans tested "
                f"for {appetite_pct:.0f}% {appetite_label} · {rate_txt} · Hardware & battery chemistry unchanged."
            )
        return headline, subline

    b_exp = float(baseline["expected_48h_gbp"])
    r_exp = float(recommended["expected_48h_gbp"])
    save_gbp = round(b_exp - r_exp, 2)

    b_risk = float(baseline["stress_regret_gbp"])
    r_risk = float(recommended["stress_regret_gbp"])
    risk_drop = round(b_risk - r_risk, 2)

    b_dwell = float(baseline["dwell_hrs"])
    r_dwell = float(recommended["dwell_hrs"])
    d_dwell = round(r_dwell - b_dwell, 1)

    b_cyc = float(baseline["cycles_48h"])
    r_cyc = float(recommended["cycles_48h"])
    d_cyc = round(r_cyc - b_cyc, 2)

    # Plain-English financial sentence (dates live cleanly in subline)
    if b_exp >= 0.0 and r_exp < 0.0:
        money_part = (
            f"turns your expected 48h bill from a £{b_exp:.2f} cost "
            f"into £{abs(r_exp):.2f} profit (saves £{save_gbp:.2f})"
        )
    elif save_gbp >= 0.05:
        money_part = (
            f"saves £{save_gbp:.2f} over 48h "
            f"({_fmt_gbp_plain(b_exp)} → {_fmt_gbp_plain(r_exp)})"
        )
    elif save_gbp <= -0.05:
        money_part = (
            f"trades £{abs(save_gbp):.2f} of expected 48h bill ({_fmt_gbp_plain(b_exp)} → {_fmt_gbp_plain(r_exp)}) "
            f"for stronger protection"
        )
    else:
        money_part = f"keeps your expected 48h bill steady ({_fmt_gbp_plain(r_exp)})"

    # Separate benefits vs trade-offs so the sentence reads naturally
    gains: list[str] = []
    tradeoffs: list[str] = []
    if risk_drop >= 0.05:
        gains.append(f"cuts cloudy-day risk by £{risk_drop:.2f}")
    elif risk_drop <= -0.05:
        tradeoffs.append(f"adding £{abs(risk_drop):.2f} cloudy-day risk")

    if d_dwell <= -0.5:
        gains.append(f"cuts >90% SoC dwell by {abs(d_dwell):.1f}h")
    elif d_dwell >= 0.5:
        tradeoffs.append(f"adding +{d_dwell:.1f}h above 90% SoC")

    if not gains and not tradeoffs and abs(d_cyc) >= 0.03:
        if d_cyc < 0:
            gains.append(f"saves {abs(d_cyc):.2f} battery cycles")
        else:
            tradeoffs.append(f"using +{d_cyc:.2f} battery cycles")

    gain_txt = f" and {' and '.join(gains)}" if gains else ""
    trade_txt = f", while {' and '.join(tradeoffs)}" if tradeoffs else ""
    prefix = "Your What-If scenario" if is_what_if else f"Switching to {recommended['name']}"
    headline = f"{prefix} {money_part}{gain_txt}{trade_txt}."
    if is_what_if:
        subline = f"Covers {horizon_label} ({rem_txt}) · Tariff: {appetite_label} · {rate_txt} · Read-only sandbox."
    else:
        subline = (
            f"Covers {horizon_label} ({rem_txt}) · {candidates_evaluated} plans tested for "
            f"{appetite_pct:.0f}% {appetite_label} · {rate_txt} · Hardware & battery chemistry unchanged."
        )
    return headline, subline


async def async_optimize_daily_strategy(
    coordinator: GridIQCoordinator,
    *,
    appetite_pct: float | None = None,
    apply_changes: bool = False,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Optimize tactical strategy via 2-stage coordinate descent & open-loop P10 stress replay.

    Keeps physical/DNO limits AND battery-chemistry degradation settings (battery_wear_cost,
    high_soc_dwell_penalty, efficiencies) strictly frozen at the user's configured values.
    """
    if now is None:
        now = dt_util.now().replace(tzinfo=None, microsecond=0)
    elif now.tzinfo is not None:
        now = now.replace(tzinfo=None, microsecond=0)

    # Reset progress immediately at entry so repeat runs never flash a stale 100% or stall
    total_planned_steps = 10 + (2 * sum(len(d) - 1 for d in _OPT_DOMAINS.values()))
    coordinator._opt_progress = {
        "running": True,
        "pct": 3,
        "done": 0,
        "total": total_planned_steps,
        "stage": "Preparing 48h forecasts…",
    }

    appetite = (
        float(appetite_pct)
        if appetite_pct is not None
        else float(coordinator.controls.get("strategy_appetite_pct", DEFAULT_STRATEGY_APPETITE_PCT))
    )
    appetite = max(0.0, min(100.0, appetite))
    alpha = appetite / 100.0  # 0.0 = Protective/Longevity, 0.5 = Balanced, 1.0 = Profit-First

    defaults = get_what_if_defaults(coordinator)["values"]
    ctx = await _async_prepare_shared_context(coordinator, now)
    live_cap_kwh, live_inv_eff, live_dc_rte = get_effective_split_efficiencies(coordinator)
    live_wear_raw = float(defaults["battery_wear_cost"])
    live_wear_p = live_wear_raw * 100.0 if live_wear_raw < 1.0 else live_wear_raw
    # User's fixed battery-chemistry dwell penalty (NEVER mutated by Mode 2)
    fixed_dwell_pen_p = max(0.0, float(defaults["high_soc_dwell_penalty"]))

    exp_load_96, live_out_96 = _build_load_horizon_with_temp(
        coordinator,
        ctx,
        smart_enabled=bool(defaults["smart_load_forecaster"]),
        load_scaling_pct=float(defaults["load_forecast_scaling"]),
        drift_cap_pct=float(defaults["load_drift_cap"]),
        hp_quarantine=bool(defaults["hp_quarantine"]),
    )
    stress_load_96 = [round(v * 1.15, 4) for v in exp_load_96]
    p50_solar_96 = list(ctx["pv_by_mode"]["P50 (Expected)"])
    p10_solar_96 = list(ctx["pv_by_mode"]["P10 (Conservative)"])
    live_batt_temp_96 = project_battery_temp_horizon(
        ctx["batt_temp_c"], live_out_96, ctx["thermal_model"], is_measured=ctx["batt_temp_measured"]
    )
    weekly_bal = bool(defaults["weekly_balance_enabled"]) and (not ctx["solar_balanced_recently"])

    coordinator._opt_progress = {
        "running": True,
        "pct": 6,
        "done": 0,
        "total": total_planned_steps,
        "stage": "Stage 1/2: Sweeping anchor strategies…",
    }

    current_tac = {k: defaults[k] for k in TACTICAL_AUTO_KEYS}
    current_key = tuple(current_tac[k] for k in TACTICAL_AUTO_KEYS)

    # Broad Stage-1 seed portfolio spanning 80%->100% cap, 10%->30% floor, all modes & solar bands
    stage1_seeds: list[dict[str, Any]] = [
        dict(current_tac),
        {
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,
            "solar_forecast_estimate": "Auto (Risk-Blended)",
            "min_target_soc": 20.0,
            "max_grid_charge_soc": 80.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_GENTLE,
            "solar_forecast_estimate": "P50 (Expected)",
            "min_target_soc": 15.0,
            "max_grid_charge_soc": 80.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,
            "solar_forecast_estimate": "Auto (Risk-Blended)",
            "min_target_soc": 20.0,
            "max_grid_charge_soc": 85.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_GENTLE,
            "solar_forecast_estimate": "P10 (Conservative)",
            "min_target_soc": 25.0,
            "max_grid_charge_soc": 90.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,
            "solar_forecast_estimate": "Auto (Risk-Blended)",
            "min_target_soc": 20.0,
            "max_grid_charge_soc": 90.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_GENTLE,
            "solar_forecast_estimate": "Auto (Risk-Blended)",
            "min_target_soc": 20.0,
            "max_grid_charge_soc": 95.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 10.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_JIT,
            "solar_forecast_estimate": "P50 (Expected)",
            "min_target_soc": 15.0,
            "max_grid_charge_soc": 95.0,
            "peak_arbitrage_topup": True,
            "arbitrage_margin": 5.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_FULL,
            "solar_forecast_estimate": "P50 (Expected)",
            "min_target_soc": 10.0,
            "max_grid_charge_soc": 100.0,
            "peak_arbitrage_topup": True,
            "arbitrage_margin": 0.0,
        },
        {
            "offpeak_charge_mode": OFFPEAK_MODE_GENTLE,
            "solar_forecast_estimate": "P10 (Conservative)",
            "min_target_soc": 30.0,
            "max_grid_charge_soc": 100.0,
            "peak_arbitrage_topup": False,
            "arbitrage_margin": 20.0,
        },
    ]

    def _run_two_stage_search_sync() -> tuple[dict[str, Any], dict[str, Any], int]:
        # Weights shift smoothly with Strategy Appetite (0.0 Protective -> 1.0 Profit-First)
        w_risk = 1.60 * (1.0 - alpha) + 0.15 * alpha
        w_dwell = 0.08 * (1.0 - alpha) + 0.005 * alpha
        w_cycle = 0.70 * (1.0 - alpha) + 0.05 * alpha
        w_floor = 0.15 * (1.0 - alpha)

        memo: dict[tuple[Any, ...], dict[str, Any]] = {}
        stage_label = ["Stage 1/2: Sweeping anchor strategies…"]
        steps_done = [0]

        def _tick_progress() -> None:
            steps_done[0] += 1
            pct_now = min(98, max(6, int(round(6 + (steps_done[0] / max(1, total_planned_steps)) * 92))))
            coordinator._opt_progress = {
                "running": True,
                "pct": pct_now,
                "done": len(memo),
                "total": total_planned_steps,
                "stage": stage_label[0],
            }

        def _eval_one(tac: dict[str, Any]) -> dict[str, Any]:
            # Enforce hard safety bounds: floor >= 10%, ceiling >= floor + 20%
            clean = dict(tac)
            clean["min_target_soc"] = max(10.0, min(50.0, float(clean["min_target_soc"])))
            clean["max_grid_charge_soc"] = max(
                min(100.0, clean["min_target_soc"] + 20.0),
                min(100.0, float(clean["max_grid_charge_soc"])),
            )
            clean["arbitrage_margin"] = max(0.0, min(50.0, float(clean["arbitrage_margin"])))
            clean["peak_arbitrage_topup"] = bool(clean["peak_arbitrage_topup"])

            ckey = tuple(clean[k] for k in TACTICAL_AUTO_KEYS)
            if ckey in memo:
                return memo[ckey]

            sol_mode = str(clean["solar_forecast_estimate"])
            cand_sol_96 = list(ctx["pv_by_mode"].get(sol_mode, p50_solar_96))

            # 1. Solve candidate's COMMITTED 96-slot plan under its own forecast belief
            plan_kpi = _evaluate_scenario_sync(
                start_sim_dt=ctx["start_sim_dt"],
                rates_spec=ctx["live_rates_spec"],
                midnight_start_pct=ctx["midnight_start_pct"],
                live_start_pct=ctx["live_start_pct"],
                battery_cap_kwh=live_cap_kwh,
                floor_pct=float(clean["min_target_soc"]),
                max_grid_soc=float(clean["max_grid_charge_soc"]),
                max_charge_kw=float(defaults["max_charge_rate"]),
                max_export_kw=float(defaults["max_export_rate"]),
                inverter_eff=live_inv_eff,
                battery_dc_rte=live_dc_rte,
                arbitrage_margin_pct=float(clean["arbitrage_margin"]),
                wear_cost_p=live_wear_p,
                offpeak_mode_key=resolve_offpeak_charge_mode(clean),
                peak_arbitrage_enabled=bool(clean["peak_arbitrage_topup"]),
                weekly_balance_needed=weekly_bal,
                high_soc_dwell_penalty_p=fixed_dwell_pen_p,
                load_horizon=exp_load_96,
                solar_horizon=cand_sol_96,
                free_session_horizon=ctx["free_session_horizon"],
                free_overlap_hrs_horizon=ctx["free_overlap_hrs_horizon"],
                free_cap_import_kwh_horizon=ctx["free_cap_import_kwh_horizon"],
                intelligent_slot_horizon=ctx["intelligent_slot_horizon"],
                t_now=ctx["clock_slot"],
                t_now_rem_hrs=ctx["t_now_rem_hrs"],
                actual_spend_gbp=ctx["actual_spend_gbp"],
                actual_rebate_gbp=ctx["actual_rebate_gbp"],
                actual_slots=ctx["actual_slots"],
                charge_grid_6x7=ctx["charge_grid_6x7"],
                discharge_grid_6x7=ctx["discharge_grid_6x7"],
                batt_temp_horizon=live_batt_temp_96,
                flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"],
                flex_power_up_mask=ctx["flex_power_up_mask"],
                flex_power_down_mask=ctx["flex_power_down_mask"],
                flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
                flex_event_labels=ctx["flex_event_labels"],
                return_plan=True,
            )
            committed_plan = plan_kpi["_plan_96"]

            # 2. Replay that EXACT frozen schedule open-loop against Expected Reality (P50 + Smart Load)
            exp_rep = _replay_committed_plan_open_loop(
                committed_plan,
                real_solar_96=p50_solar_96,
                real_load_96=exp_load_96,
                rates_spec=ctx["live_rates_spec"],
                battery_cap_kwh=live_cap_kwh,
                floor_pct=float(clean["min_target_soc"]),
                max_grid_soc=float(clean["max_grid_charge_soc"]),
                max_charge_kw=float(defaults["max_charge_rate"]),
                max_export_kw=float(defaults["max_export_rate"]),
                inverter_eff=live_inv_eff,
                battery_dc_rte=live_dc_rte,
                wear_cost_p=live_wear_p,
                midnight_start_pct=ctx["midnight_start_pct"],
                live_start_pct=ctx["live_start_pct"],
                t_now=ctx["clock_slot"],
                t_now_rem_hrs=ctx["t_now_rem_hrs"],
                actual_slots=ctx["actual_slots"],
                flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"],
                flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
            )

            # 3. Replay that EXACT frozen schedule open-loop against Stress Reality (P10 + 1.15x Load)
            stress_rep = _replay_committed_plan_open_loop(
                committed_plan,
                real_solar_96=p10_solar_96,
                real_load_96=stress_load_96,
                rates_spec=ctx["live_rates_spec"],
                battery_cap_kwh=live_cap_kwh,
                floor_pct=float(clean["min_target_soc"]),
                max_grid_soc=float(clean["max_grid_charge_soc"]),
                max_charge_kw=float(defaults["max_charge_rate"]),
                max_export_kw=float(defaults["max_export_rate"]),
                inverter_eff=live_inv_eff,
                battery_dc_rte=live_dc_rte,
                wear_cost_p=live_wear_p,
                midnight_start_pct=ctx["midnight_start_pct"],
                live_start_pct=ctx["live_start_pct"],
                t_now=ctx["clock_slot"],
                t_now_rem_hrs=ctx["t_now_rem_hrs"],
                actual_slots=ctx["actual_slots"],
                flex_export_bonus_p_horizon=ctx["flex_export_bonus_p_horizon"],
                flex_vpp_yield_mask=ctx["flex_vpp_yield_mask"],
            )

            stress_regret_gbp = max(
                0.0, stress_rep["econ_adj_48h_gbp"] - exp_rep["econ_adj_48h_gbp"]
            )
            composite_cost = (
                exp_rep["econ_adj_48h_gbp"]
                + (w_risk * stress_regret_gbp)
                + (w_dwell * exp_rep["dwell_hrs"])
                + (w_cycle * exp_rep["cycles_48h"])
                + (w_floor * stress_rep["floor_exposure_hrs"])
            )
            rec = {
                "name": _describe_tactical_profile(clean, is_current=(ckey == current_key)),
                "tactical": clean,
                "today_net_gbp": exp_rep["today_net_gbp"],
                "expected_48h_gbp": exp_rep["cash_48h_gbp"],
                "total_48h_net_gbp": exp_rep["cash_48h_gbp"],
                "expected_adj_48h_gbp": round(exp_rep["econ_adj_48h_gbp"], 2),
                "stress_48h_gbp": stress_rep["cash_48h_gbp"],
                "stress_regret_gbp": round(stress_regret_gbp, 2),
                "stress_peak_import_kwh": stress_rep["peak_import_kwh"],
                "cycles_48h": exp_rep["cycles_48h"],
                "dwell_hrs": exp_rep["dwell_hrs"],
                "peak_soc_pct": exp_rep["peak_soc_pct"],
                "floor_exposure_hrs": stress_rep["floor_exposure_hrs"],
                "soc_96": exp_rep["soc_96"],
                "export_kw_96": exp_rep["export_kw_96"],
                "composite_score": round(composite_cost, 3),
            }
            memo[ckey] = rec
            return rec

        # Stage 1: Evaluate diverse anchor portfolio
        baseline_rec = _eval_one(current_tac)
        _tick_progress()
        stage1_results = [baseline_rec]
        for seed in stage1_seeds[1:]:
            stage1_results.append(_eval_one(seed))
            _tick_progress()

        # Stage 2: Coordinate-descent polish across every tactical knob from top 2 Stage-1 winners
        stage_label[0] = "Stage 2/2: Polishing individual settings…"
        top_seeds = sorted(stage1_results, key=lambda r: r["composite_score"])[:2]
        global_best = top_seeds[0]
        for start_rec in top_seeds:
            cur_best = start_rec
            for knob, domain in _OPT_DOMAINS.items():
                knob_best = cur_best
                for val in domain:
                    if not _values_differ(knob, cur_best["tactical"][knob], val):
                        continue
                    trial = dict(cur_best["tactical"])
                    trial[knob] = val
                    cand_rec = _eval_one(trial)
                    _tick_progress()
                    if cand_rec["composite_score"] < knob_best["composite_score"] - 1e-4:
                        knob_best = cand_rec
                cur_best = knob_best
            if cur_best["composite_score"] < global_best["composite_score"]:
                global_best = cur_best

        return baseline_rec, global_best, len(memo)

    try:
        baseline_rec, best, candidates_evaluated = await coordinator.hass.async_add_executor_job(
            _run_two_stage_search_sync
        )
    finally:
        coordinator._opt_progress = {
            "running": False,
            "pct": 100,
            "done": int(getattr(coordinator, "_opt_progress", {}).get("done", 0)),
            "total": int(getattr(coordinator, "_opt_progress", {}).get("total", total_planned_steps)),
            "stage": "Complete",
        }

    # Small hysteresis (£0.08 composite improvement) so live settings don't churn over forecast noise
    if best["name"] != "Current Live" and (baseline_rec["composite_score"] - best["composite_score"]) < 0.08:
        best = baseline_rec

    changes: list[dict[str, Any]] = []
    for k in TACTICAL_AUTO_KEYS:
        if _values_differ(k, current_tac[k], best["tactical"][k]):
            meta = SAFE_STRATEGY_META[k]
            changes.append({
                "key": k,
                "label": meta["label"],
                "old_value": current_tac[k],
                "new_value": best["tactical"][k],
                "old_display": _format_ctrl_val(k, current_tac[k]),
                "new_display": _format_ctrl_val(k, best["tactical"][k]),
                "summary": f"{meta['label']}: {_format_ctrl_val(k, current_tac[k])} → {_format_ctrl_val(k, best['tactical'][k])}",
            })

    applied_result = None
    if apply_changes and changes:
        applied_result = await async_apply_safe_strategy(coordinator, best["tactical"])

    appetite_lbl = (
        "Protective"
        if appetite <= 30.0
        else ("Profit-First" if appetite >= 70.0 else "Balanced")
    )
    today_lbl = now.strftime("%a %d %b")
    tmrw_lbl = (now + datetime.timedelta(days=1)).strftime("%a %d %b")
    horizon_label = f"Today ({today_lbl}) + Tomorrow ({tmrw_lbl})"
    end_48h = ctx["start_sim_dt"] + datetime.timedelta(hours=48)
    remaining_hours = round(max(1.0, (end_48h - now).total_seconds() / 3600.0), 1)
    conf_imp = ctx["live_rates_spec"].get("confirmed_import_mask") or []
    conf_exp = ctx["live_rates_spec"].get("confirmed_export_mask") or []
    tomorrow_rates_confirmed = bool(
        len(conf_imp) >= 96 and all(conf_imp[48:96]) and len(conf_exp) >= 96 and all(conf_exp[48:96])
    )
    brain_headline, brain_subline = _build_strategy_brain_summary(
        baseline=baseline_rec,
        recommended=best,
        changes=changes,
        horizon_label=horizon_label,
        remaining_hours=remaining_hours,
        tomorrow_rates_confirmed=tomorrow_rates_confirmed,
        appetite_pct=round(appetite, 0),
        appetite_label=appetite_lbl,
        candidates_evaluated=candidates_evaluated,
    )
    nobatt_today_gbp, nobatt_48h_gbp = _compute_no_battery_bill_gbp(
        ctx["live_rates_spec"]["import_p"],
        ctx["live_rates_spec"]["export_p"],
        float(ctx["live_rates_spec"]["standing_charge_p"]),
        exp_load_96,
        p50_solar_96,
    )
    payload = {
        "appetite_pct": round(appetite, 0),
        "appetite_label": appetite_lbl,
        "recommended_profile": best["name"],
        "recommended_tactical": best["tactical"],
        "candidates_evaluated": candidates_evaluated,
        "stress_method": "open_loop_p10_115pct",
        "clock_slot": ctx["clock_slot"],
        "tariff_label": ctx["live_rates_spec"]["label"],
        "horizon_label": horizon_label,
        "remaining_hours": remaining_hours,
        "tomorrow_rates_confirmed": tomorrow_rates_confirmed,
        "brain_headline": brain_headline,
        "brain_subline": brain_subline,
        "no_battery": {
            "today_net_gbp": nobatt_today_gbp,
            "total_48h_net_gbp": nobatt_48h_gbp,
            "savings_vs_no_battery_48h_gbp": round(nobatt_48h_gbp - float(best["expected_48h_gbp"]), 2),
        },
        "baseline": baseline_rec,
        "recommended": best,
        "changes": changes,
        "auto_applied": bool(apply_changes and applied_result and applied_result["applied_count"] > 0),
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
    }
    coordinator.storage.data["last_strategy_recommendation"] = payload
    coordinator.data["strategy_recommendation"] = payload
    if apply_changes:
        await coordinator.storage.async_save()
    return payload
