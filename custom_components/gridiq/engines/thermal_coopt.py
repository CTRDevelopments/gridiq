"""Coupled Thermal + Battery Strategy Optimizer & Read-Only Advisor.

Evaluates four comfort-bounded 48-hour space-heating strategies against the active
electricity tariff, learned building heat loss/mass/solar-gain/COP curves, optional
rooftop solar PV, and optional home battery DP planner:

1. ``current``       — Existing schedule (active sliders / eBUS targets in Shadow Mode)
2. ``flat``          — Steady day target throughout (lets battery & afternoon COP do the work)
3. ``gentle_shift``  — Modest pre-heat in cheap windows / coast in peaks (capped to comfort band)
4. ``deep_shift``    — Deeper tariff + mild/sunny solar-aware shift (flagged if outside comfort band)

Even when no electricity tariff is configured on a heat-pump-only setup, standard 48-hour
kWh forecasting and passive learning keep running unaffected; only cost comparison and
opt-in execution pause until a tariff is configured.
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.catalog import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    TARIFF_PAIRING_MAP,
)
from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_IMPORT_RATE_SENSOR,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OFFPEAK_WINDOWS,
    CONF_SKIP_TARIFF_SETUP,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_TARIFF_CONFIGURED,
    CONF_TARIFF_REGION,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_COUPLED_MAX_BOOST_C,
    DEFAULT_COUPLED_MAX_COAST_C,
    DEFAULT_COUPLED_MIN_SAVING_GBP,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    DEFAULT_MAX_EXPORT_RATE_KW,
)
from .battery_learner import get_effective_split_efficiencies
from .heatpump_profiles import HeatPumpProfile, get_profile_cop
from .helpers import (
    extract_solcast_hourly,
    is_dt_in_offpeak,
)
from .load_forecaster import build_load_forecast_horizon
from .simulator import _solve_single_pairing_dp
from .thermal_learner import get_thermal_learner_payload

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_STRATEGY_LABELS: dict[str, str] = {
    "current": "Current Schedule",
    "flat": "Flat Steady",
    "gentle_shift": "Gentle Tariff Shift",
    "deep_shift": "Deep / Solar Shift",
    "adaptive": "Adaptive Optimal",
}


def is_tariff_configured(coordinator: GridIQCoordinator) -> bool:
    """Return True when the user has configured an electricity tariff (or uses inverter/off-grid)."""
    cfg = coordinator.config
    if cfg.get(CONF_SKIP_TARIFF_SETUP) is True:
        return False
    explicit = cfg.get(CONF_TARIFF_CONFIGURED)
    if isinstance(explicit, bool):
        return explicit
    # Legacy upgrades without explicit flag:
    if getattr(coordinator, "inverter_battery_enabled", True) or getattr(
        coordinator, "is_offgrid_mode", False
    ):
        return True
    if cfg.get(CONF_IMPORT_RATE_SENSOR):
        return True
    if cfg.get(CONF_OFFPEAK_SCHEDULE):
        return True
    windows = cfg.get(CONF_OFFPEAK_WINDOWS)
    if isinstance(windows, list) and len(windows) > 0:
        return True
    raw_pid = str(cfg.get(CONF_ACTIVE_TARIFF_PAIRING) or "").strip()
    if raw_pid and raw_pid in TARIFF_PAIRING_MAP:
        return True
    return False


def resolve_thermal_topology(coordinator: GridIQCoordinator) -> str:
    """Classify the active home energy setup for cost scoring."""
    has_batt = bool(getattr(coordinator, "inverter_battery_enabled", False))
    has_pv = bool(getattr(coordinator, "solar_pv_enabled", False))
    if has_batt and has_pv:
        return "hp_solar_battery"
    if has_batt:
        return "hp_battery"
    if has_pv:
        return "hp_solar"
    return "hp_only"


def _percentile(sorted_vals: list[float], frac: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = max(0.0, min(1.0, frac)) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    w = pos - lo
    return sorted_vals[lo] * (1.0 - w) + sorted_vals[hi] * w


def _build_hourly_tariff_arrays(
    coordinator: GridIQCoordinator,
    start_hour_dt: datetime.datetime,
    offpeak_windows: list[dict[str, Any]],
) -> tuple[list[float], list[float], list[bool], str, dict[str, Any] | None]:
    """Return 48 hourly (import_p, export_p, cheap_mask, pairing_label, dp_rates_spec) aligned to start_hour_dt."""
    active_rates = coordinator.data.get("active_tariff_rates")
    midnight_today = start_hour_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    if active_rates is None:
        raw_pid = str(
            coordinator.config.get(CONF_ACTIVE_TARIFF_PAIRING)
            or DEFAULT_ACTIVE_TARIFF_PAIRING
        ).strip()
        if raw_pid not in TARIFF_PAIRING_MAP:
            raw_pid = DEFAULT_ACTIVE_TARIFF_PAIRING
        region = str(coordinator.config.get(CONF_TARIFF_REGION) or "C")
        try:
            active_rates = resolve_pairing_rates(
                coordinator,
                raw_pid,
                midnight_today,
                region=region,
                enable_agile_forecast=bool(
                    coordinator.config.get("enable_agile_forecast", False)
                ),
                is_active_pairing=True,
                num_slots=96,
                slot_minutes=30,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Coupled thermal tariff resolution skipped: %s", err)
            return [], [], [], "", None

    imp_slots = list(getattr(active_rates, "import_p", []) or [])
    exp_slots = list(getattr(active_rates, "export_p", []) or [])
    sm = int(getattr(active_rates, "slot_minutes", 30) or 30)
    slots_per_hr = max(1, 60 // sm)
    if len(imp_slots) < slots_per_hr * 24:
        return [], [], [], "", None

    imp_48: list[float] = []
    exp_48: list[float] = []
    cheap_48: list[bool] = []
    offpeak_mask_raw = list(getattr(active_rates, "offpeak_mask", []) or [])

    for h in range(48):
        dt_h = start_hour_dt + datetime.timedelta(hours=h)
        offset_min = int((dt_h - midnight_today).total_seconds() // 60)
        slot_start = max(0, offset_min // sm)
        if slot_start >= len(imp_slots):
            slot_start = slot_start % max(1, 1440 // sm)
        idxs = [min(len(imp_slots) - 1, slot_start + k) for k in range(slots_per_hr)]
        avg_imp = sum(float(imp_slots[i]) for i in idxs) / len(idxs)
        avg_exp = (
            sum(float(exp_slots[i]) for i in idxs) / len(idxs)
            if len(exp_slots) >= len(imp_slots)
            else 0.0
        )
        imp_48.append(round(avg_imp, 3))
        exp_48.append(round(avg_exp, 3))
        is_op = is_dt_in_offpeak(dt_h, offpeak_windows) or any(
            (i < len(offpeak_mask_raw) and bool(offpeak_mask_raw[i])) for i in idxs
        )
        cheap_48.append(is_op)

    sorted_imp = sorted(imp_48)
    med_p = _percentile(sorted_imp, 0.5)
    for h in range(48):
        if med_p > 0.0 and imp_48[h] <= (med_p * 0.72):
            cheap_48[h] = True
        elif imp_48[h] <= 0.0:
            cheap_48[h] = True

    label = str(getattr(active_rates, "label", "") or sim_attrs.get("active_pairing_label") or "Active Tariff")
    dp_rates_spec: dict[str, Any] = {
        "pairing_id": str(getattr(active_rates, "pairing_id", "active")),
        "label": label,
        "short_label": str(getattr(active_rates, "short_label", label)),
        "supplier": str(getattr(active_rates, "supplier", "")),
        "region": str(getattr(active_rates, "region", "")),
        "import_p": imp_slots,
        "export_p": exp_slots if len(exp_slots) == len(imp_slots) else [0.0] * len(imp_slots),
        "standing_charge_p": float(getattr(active_rates, "standing_charge_p", 0.0) or 0.0),
        "offpeak_mask": offpeak_mask_raw if len(offpeak_mask_raw) == len(imp_slots) else [False] * len(imp_slots),
        "confirmed_import_mask": list(getattr(active_rates, "confirmed_import_mask", []) or ([True] * len(imp_slots))),
        "confirmed_export_mask": list(getattr(active_rates, "confirmed_export_mask", []) or ([True] * len(imp_slots))),
        "import_source": str(getattr(active_rates, "import_source", "")),
        "export_source": str(getattr(active_rates, "export_source", "")),
        "import_is_dynamic": bool(getattr(active_rates, "import_is_dynamic", False)),
        "export_is_dynamic": bool(getattr(active_rates, "export_is_dynamic", False)),
        "supports_smart_slots": bool(getattr(active_rates, "supports_smart_slots", False)),
        "forecast_slots_count": int(getattr(active_rates, "forecast_slots_count", len(imp_slots))),
        "slot_minutes": sm,
    }
    return imp_48, exp_48, cheap_48, label, dp_rates_spec


def _build_candidate_targets(
    strategy_id: str,
    rolling: list[dict[str, Any]],
    imp_48: list[float],
    cheap_48: list[bool],
    *,
    t_standard: float,
    t_offpeak: float,
    max_boost_c: float,
    max_coast_c: float,
    offpeak_windows: list[dict[str, Any]],
    solcast_matrix: dict[str, float],
    gamma: float,
) -> tuple[list[float], list[str], float, float]:
    """Generate 48 hourly room targets, mode tags, max boost used, and max coast used."""
    sorted_imp = sorted(imp_48)
    med_p = _percentile(sorted_imp, 0.5)
    spread_p = (max(imp_48) - min(imp_48)) if imp_48 else 0.0
    is_flat_tariff = spread_p < 1.0

    oats = [float(slot.get("temp_out") or 10.0) for slot in rolling]
    oat_spread = (max(oats) - min(oats)) if oats else 0.0
    oat_70 = _percentile(sorted(oats), 0.70) if oats else 12.0

    targets: list[float] = []
    modes: list[str] = []
    boost_used = 0.0
    coast_used = 0.0

    gentle_boost = min(0.5, max(0.0, max_boost_c))
    gentle_coast = min(0.5, max(0.0, max_coast_c))
    deep_boost = max(1.0, max(0.0, max_boost_c))
    deep_coast = min(0.8, max(0.5, max_coast_c))

    prev_t = t_standard
    for h, slot in enumerate(rolling):
        dt_str = str(slot["datetime"])
        slot_dt = datetime.datetime.fromisoformat(dt_str)
        op_first = is_dt_in_offpeak(slot_dt, offpeak_windows)
        op_second = is_dt_in_offpeak(slot_dt + datetime.timedelta(minutes=30), offpeak_windows)
        p_h = imp_48[h] if h < len(imp_48) else med_p
        is_cheap = cheap_48[h] if h < len(cheap_48) else (op_first or op_second)
        is_peak = (not is_flat_tariff) and med_p > 0.0 and p_h >= (med_p * 1.25)
        is_plunge = p_h <= 2.0 or (med_p > 0.0 and p_h <= med_p * 0.45)
        solar_w = float(solcast_matrix.get(dt_str, 0.0)) * gamma
        is_mild_sunny = (oats[h] >= oat_70 and oat_spread >= 4.0) or solar_w >= 800.0

        if strategy_id == "current":
            if op_first and op_second:
                tgt, mode_lbl = t_offpeak, "Off-Peak"
            elif op_first or op_second:
                tgt, mode_lbl = (t_standard + t_offpeak) / 2.0, "Off-Peak Transition"
            else:
                tgt, mode_lbl = t_standard, "Standard Rate"
        elif strategy_id == "flat":
            tgt, mode_lbl = t_standard, "Flat Steady"
        elif strategy_id == "gentle_shift":
            if is_flat_tariff:
                if is_mild_sunny and gentle_boost > 0.0:
                    tgt = t_standard + min(0.3, gentle_boost)
                    mode_lbl = "Mild-Air COP Boost"
                else:
                    tgt = t_standard
                    mode_lbl = "Flat Steady"
            elif is_peak and gentle_coast > 0.0:
                tgt = t_standard - gentle_coast
                mode_lbl = "Peak Coast"
            elif is_cheap and gentle_boost > 0.0:
                tgt = t_standard + gentle_boost
                mode_lbl = "Off-Peak Pre-Heat"
            else:
                tgt = min(t_standard, prev_t + 0.25) if prev_t < t_standard - 0.05 else t_standard
                mode_lbl = "Soft Recovery" if tgt < t_standard - 0.05 else "Standard Rate"
        else:  # deep_shift
            solar_damp = 0.25 if solar_w >= 1400.0 else 0.0
            if is_peak and deep_coast > 0.0:
                tgt = t_standard - deep_coast
                mode_lbl = "Deep Peak Coast"
            elif (is_plunge or is_cheap) and deep_boost > 0.0:
                tgt = t_standard + max(0.0, deep_boost - solar_damp)
                mode_lbl = "Plunge Pre-Heat" if is_plunge else "Deep Pre-Heat"
            elif is_mild_sunny and deep_boost > 0.0 and (p_h <= med_p * 1.05 or is_flat_tariff):
                tgt = t_standard + max(0.0, min(0.7, deep_boost) - solar_damp)
                mode_lbl = "Solar / Mild COP Shift"
            else:
                tgt = min(t_standard, prev_t + 0.30) if prev_t < t_standard - 0.05 else t_standard
                mode_lbl = "Soft Recovery" if tgt < t_standard - 0.05 else "Standard Rate"

        tgt = round(max(14.0, min(26.0, tgt)), 2)
        targets.append(tgt)
        modes.append(mode_lbl)
        boost_used = max(boost_used, max(0.0, tgt - t_standard))
        coast_used = max(coast_used, max(0.0, t_standard - tgt))
        prev_t = tgt

    return targets, modes, round(boost_used, 2), round(coast_used, 2)


def _simulate_candidate_physics(
    rolling: list[dict[str, Any]],
    targets_48: list[float],
    imp_48: list[float],
    *,
    live_t_in: float,
    htc: float,
    tau: float,
    gamma: float,
    curve: float,
    summer_cutoff: float,
    room_mod: str,
    hp_max_kw: float,
    min_comp_kw: float,
    standby_kw: float,
    space_cop_trim: float,
    profile: HeatPumpProfile,
    solcast_matrix: dict[str, float],
    fallback_solar_fn: Any,
    now_date: datetime.date,
    dhw_hour: int,
    dhw_elec_kwh: float,
    dhw_day2_elec_kwh: float,
    dhw_dur_mins: float,
    penalty_end_dt: datetime.datetime | None = None,
    dhw_baseline_hour: int | None = None,
    dhw_flow_temp_c: float = 52.0,
) -> dict[str, Any]:
    """Run the 48-hour thermal envelope + dynamic COP model for one candidate target curve."""
    sim_t_in = live_t_in
    hourly_elec: list[float] = []
    hourly_space: list[float] = []
    hourly_temps: list[float] = []
    hourly_flows: list[float] = []
    tot_therm_kwh = 0.0
    tot_space_elec_kwh = 0.0
    tot_elec_kwh = 0.0
    backup_penalty_gbp = 0.0

    for idx, slot in enumerate(rolling):
        temp_out = float(slot["temp_out"])
        cond = str(slot["condition"])
        dt_str = str(slot["datetime"])
        slot_dt = datetime.datetime.fromisoformat(dt_str)
        hr = slot_dt.hour
        h_target = targets_48[idx]

        if dt_str in solcast_matrix:
            solar_gain_w = min(4500.0, solcast_matrix[dt_str] * gamma)
        else:
            solar_gain_w = float(fallback_solar_fn(hr, cond))

        free_heat_w = 400.0 + solar_gain_w
        t_asymp = temp_out + (free_heat_w / max(10.0, htc))
        decay = math.exp(-1.0 / tau)
        gain_per_wh = max(1e-9, (1.0 - decay) / max(10.0, htc))
        coasting_t_in = t_asymp + (sim_t_in - t_asymp) * decay

        avail_frac = max(0.0, 1.0 - (dhw_dur_mins / 60.0)) if hr == dhw_hour else 1.0
        cap_wh = hp_max_kw * 1000.0 * avail_frac

        base_flow = h_target + (curve * max(0.0, h_target - temp_out) * 1.15)
        overshoot = max(-2.0, min(3.0, coasting_t_in - h_target))
        flow_req = base_flow - (2.8 * overshoot) if room_mod == "Active" else base_flow
        flow_req = max(15.0, min(round(flow_req, 1), 55.0))

        is_heating = temp_out < summer_cutoff and (
            coasting_t_in < (h_target + 0.125) if room_mod == "Expanded" else True
        )
        if is_heating:
            hourly_flow = max(20.0, flow_req)
            eff = max(1.2, get_profile_cop(profile, temp_out, hourly_flow) * space_cop_trim)
            min_therm_kw = min_comp_kw * eff
            if coasting_t_in < h_target:
                raw_wh = (h_target - coasting_t_in) / gain_per_wh
            else:
                q_loss_w = htc * (coasting_t_in - temp_out)
                q_net_w = max(0.0, q_loss_w - free_heat_w)
                dt_nom = max(1.0, base_flow - h_target)
                dt_act = max(0.0, flow_req - coasting_t_in)
                raw_wh = q_net_w * min(1.0, dt_act / dt_nom)

            delivered_wh = min(raw_wh, cap_wh)
            # Only penalize true steady-state capacity shortfalls (not gradual thermal-mass warm-up)
            steady_loss_w = max(0.0, htc * (h_target - temp_out) - free_heat_w)
            if steady_loss_w > (cap_wh + 200.0) and idx < len(imp_48) and (penalty_end_dt is None or slot_dt < penalty_end_dt):
                short_kwh = (steady_loss_w - cap_wh) / 1000.0
                backup_penalty_gbp += short_kwh * (max(0.0, imp_48[idx]) / 100.0) * 0.65
            if hourly_flow > 50.0 and idx < len(imp_48) and (penalty_end_dt is None or slot_dt < penalty_end_dt):
                backup_penalty_gbp += 0.03

            heat_kw = delivered_wh / 1000.0
            if heat_kw >= min_therm_kw:
                space_kwh = heat_kw / eff
            elif heat_kw <= 0.01:
                space_kwh = standby_kw
                delivered_wh = 0.0
                heat_kw = 0.0
            else:
                run_frac = min(1.0, max(0.35, heat_kw / max(0.1, min_therm_kw)))
                space_kwh = (run_frac * min_comp_kw) + ((1.0 - run_frac) * standby_kw)
                delivered_wh = run_frac * min_therm_kw * 1000.0
                heat_kw = delivered_wh / 1000.0

            sim_t_in = coasting_t_in + (delivered_wh * gain_per_wh)
            tot_therm_kwh += heat_kw
            tot_space_elec_kwh += space_kwh
        else:
            hourly_flow = 20.0
            space_kwh = standby_kw
            sim_t_in = coasting_t_in

        if hr == dhw_hour:
            base_dhw_e = dhw_elec_kwh if slot_dt.date() == now_date else dhw_day2_elec_kwh
            # Scale candidate DHW electricity by forecast OAT COP vs baseline DHW hour so moving
            # DHW to warmer midday or milder late-night hours reflects genuine COP efficiency gain.
            if dhw_baseline_hour is not None and dhw_baseline_hour != dhw_hour:
                same_day_base = [
                    float(s.get("temp_out") or temp_out)
                    for s in rolling
                    if datetime.datetime.fromisoformat(str(s["datetime"])).hour == dhw_baseline_hour
                ]
                base_oat = same_day_base[0] if same_day_base else temp_out
                base_dhw_cop = max(1.4, get_profile_cop(profile, base_oat, dhw_flow_temp_c))
                cand_dhw_cop = max(1.4, get_profile_cop(profile, temp_out, dhw_flow_temp_c))
                slot_dhw_kwh = base_dhw_e * (base_dhw_cop / cand_dhw_cop)
            else:
                slot_dhw_kwh = base_dhw_e
        else:
            slot_dhw_kwh = 0.0
        elec_kwh = space_kwh + slot_dhw_kwh
        tot_elec_kwh += elec_kwh
        hourly_elec.append(round(elec_kwh, 4))
        hourly_space.append(round(space_kwh, 4))
        hourly_temps.append(round(sim_t_in, 2))
        hourly_flows.append(round(hourly_flow, 1))

    avg_cop = round(tot_therm_kwh / tot_space_elec_kwh, 2) if tot_space_elec_kwh >= 0.05 else 0.0
    return {
        "hourly_elec_kwh": hourly_elec,
        "hourly_space_kwh": hourly_space,
        "hourly_temps": hourly_temps,
        "hourly_flows": hourly_flows,
        "total_elec_kwh": round(tot_elec_kwh, 2),
        "total_therm_kwh": round(tot_therm_kwh, 2),
        "avg_cop": avg_cop,
        "min_temp_c": round(min(hourly_temps) if hourly_temps else live_t_in, 1),
        "max_temp_c": round(max(hourly_temps) if hourly_temps else live_t_in, 1),
        "end_temp_c": round(hourly_temps[-1] if hourly_temps else live_t_in, 2),
        "backup_penalty_gbp": round(backup_penalty_gbp, 4),
    }


def _compute_thermal_bank_adjustment_gbp(
    *,
    t_standard: float,
    end_temp_c: float,
    c_wh: float,
    avg_cop: float,
    imp_48: list[float],
) -> float:
    """Price end-of-horizon indoor temperature delta so coasting at hour 48 cannot cheat."""
    if not imp_48:
        return 0.0
    sorted_imp = sorted(imp_48)
    p_med = max(0.0, _percentile(sorted_imp, 0.5))
    p_low = max(0.0, _percentile(sorted_imp, 0.25))
    cop_eff = max(2.0, avg_cop if avg_cop > 1.2 else 3.5)
    delta_t = t_standard - end_temp_c
    equiv_elec_kwh = ((c_wh / 1000.0) * delta_t) / cop_eff
    if equiv_elec_kwh >= 0.0:
        return round(equiv_elec_kwh * (p_med / 100.0), 4)
    return round(equiv_elec_kwh * ((p_low * 0.70) / 100.0), 4)


def _score_candidate_direct(
    hourly_elec: list[float],
    imp_48: list[float],
    exp_48: list[float],
    pv_48: list[float],
    *,
    use_solar_opportunity_cost: bool,
) -> float:
    """Direct 48h electricity cost for HP-only or Solar+HP topologies (in GBP)."""
    cost_p = 0.0
    for h, hp_kwh in enumerate(hourly_elec):
        imp_p = imp_48[h] if h < len(imp_48) else 0.0
        exp_p = max(0.0, exp_48[h]) if h < len(exp_48) else 0.0
        if use_solar_opportunity_cost and h < len(pv_48) and pv_48[h] > 0.0:
            from_pv = min(hp_kwh, pv_48[h])
            from_grid = max(0.0, hp_kwh - from_pv)
            cost_p += (from_pv * exp_p) + (from_grid * imp_p)
        else:
            cost_p += hp_kwh * imp_p
    return round(cost_p / 100.0, 4)


def _build_coupled_dp_kwargs(
    coordinator: GridIQCoordinator,
    dp_rates_spec: dict[str, Any],
    start_hour_dt: datetime.datetime,
    master_cache: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Prepare shared battery DP arguments for apples-to-apples candidate scoring."""
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    controls = coordinator.controls
    midnight_today = start_hour_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    sm = int(dp_rates_spec.get("slot_minutes") or 30)
    sm = 15 if sm <= 15 else 30
    slots_per_hr = 60 // sm
    slots_per_day = 1440 // sm
    num_slots = slots_per_day * 2

    batt_cap_kwh, inv_eff, dc_rte = get_effective_split_efficiencies(coordinator)
    if batt_cap_kwh <= 0.5:
        batt_cap_kwh = float(controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH) or 0.0)
    if batt_cap_kwh <= 0.5:
        return None
    efficiency = round((inv_eff * inv_eff) * dc_rte, 4)

    floor_pct = float(controls.get("min_target_soc", 20.0))
    floor_kwh = (floor_pct / 100.0) * batt_cap_kwh
    max_grid_soc = max(min(100.0, floor_pct + 5.0), min(100.0, float(controls.get("max_grid_charge_soc", 95.0))))
    max_grid_charge_kwh = (max_grid_soc / 100.0) * batt_cap_kwh

    live_soc_pct = float(
        sim_attrs.get("midnight_start_soc_pct")
        if sim_attrs.get("midnight_start_soc_pct") is not None
        else max(floor_pct, 50.0)
    )
    start_kwh = max(floor_kwh, min(batt_cap_kwh, (live_soc_pct / 100.0) * batt_cap_kwh))

    now = dt_util.now().replace(tzinfo=None)
    house_48, _ = build_load_forecast_horizon(coordinator, midnight_today, hours=48, now=now)
    if getattr(coordinator, "solar_pv_enabled", True):
        pv_today = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
        pv_tom = extract_solcast_hourly(coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True)
        if sum(pv_tom) == 0.0:
            pv_tom = list(pv_today)
        pv_48 = (pv_today + pv_tom)[:48]
    else:
        pv_48 = []
    if len(pv_48) < 48:
        pv_48.extend([0.0] * (48 - len(pv_48)))

    solar_horizon = [pv_48[min(47, i // slots_per_hr)] / float(slots_per_hr) for i in range(num_slots)]
    base_load_hourly = [float(house_48[h]) if h < len(house_48) else 0.5 for h in range(48)]

    wear_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    wear_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw

    return {
        "dp_rates_spec": dp_rates_spec,
        "midnight_today": midnight_today,
        "start_hour_dt": start_hour_dt,
        "sm": sm,
        "slots_per_hr": slots_per_hr,
        "num_slots": num_slots,
        "start_kwh": start_kwh,
        "batt_cap_kwh": batt_cap_kwh,
        "floor_kwh": floor_kwh,
        "max_grid_charge_kwh": max_grid_charge_kwh,
        "max_charge_kw": float(controls.get("max_charge_rate", 10.0) or 10.0),
        "max_export_kw": max(0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW) or 0.0)),
        "efficiency": efficiency,
        "inv_eff": inv_eff,
        "dc_rte": dc_rte,
        "arbitrage_margin_pct": float(controls.get("arbitrage_margin", 10.0) or 10.0),
        "wear_p": wear_p,
        "high_soc_dwell_penalty_p": max(0.0, float(controls.get("high_soc_dwell_penalty", DEFAULT_HIGH_SOC_DWELL_PENALTY_P) or 0.0)),
        "peak_arbitrage_enabled": bool(controls.get("peak_arbitrage_topup", False)),
        "base_load_hourly": base_load_hourly,
        "solar_horizon": solar_horizon,
        "master_cache": {k: float(v.get("elec_demand_kwh", 0.0)) for k, v in master_cache.items()},
    }


def _score_candidate_dp(
    dp_ctx: dict[str, Any],
    rolling: list[dict[str, Any]],
    cand_hourly_elec: list[float],
) -> tuple[float, float]:
    """Run the 48h battery DP for one thermal candidate. Returns (total_48h_net_gbp, min_soc_pct)."""
    midnight_today: datetime.datetime = dp_ctx["midnight_today"]
    sm: int = dp_ctx["sm"]
    slots_per_hr: int = dp_ctx["slots_per_hr"]
    num_slots: int = dp_ctx["num_slots"]
    cand_map: dict[str, float] = dict(dp_ctx["master_cache"])
    for idx, slot in enumerate(rolling):
        cand_map[str(slot["datetime"])] = float(cand_hourly_elec[idx])

    load_horizon: list[float] = [0.0] * num_slots
    for idx in range(num_slots):
        slot_dt = midnight_today + datetime.timedelta(minutes=sm * idx)
        hr_idx = min(47, idx // slots_per_hr)
        base_slot = dp_ctx["base_load_hourly"][hr_idx] / float(slots_per_hr)
        hp_hr_kwh = cand_map.get(slot_dt.replace(minute=0, second=0, microsecond=0).isoformat(), 0.0)
        load_horizon[idx] = base_slot + (hp_hr_kwh / float(slots_per_hr))

    res = _solve_single_pairing_dp(
        dp_ctx["dp_rates_spec"],
        start_sim_dt=midnight_today,
        midnight_start_kwh=dp_ctx["start_kwh"],
        live_start_kwh=dp_ctx["start_kwh"],
        battery_capacity_kwh=dp_ctx["batt_cap_kwh"],
        floor_kwh=dp_ctx["floor_kwh"],
        max_grid_charge_kwh=dp_ctx["max_grid_charge_kwh"],
        max_charge_rate_kw=dp_ctx["max_charge_kw"],
        max_export_rate_kw=dp_ctx["max_export_kw"],
        efficiency_loss=dp_ctx["efficiency"],
        arbitrage_margin_pct=dp_ctx["arbitrage_margin_pct"],
        wear_cost_p=dp_ctx["wear_p"],
        gentle_offpeak_enabled=False,
        offpeak_hold_hours=0.0,
        peak_arbitrage_enabled=dp_ctx["peak_arbitrage_enabled"],
        weekly_balance_needed=False,
        load_horizon=load_horizon,
        solar_horizon=dp_ctx["solar_horizon"],
        free_session_horizon=[False] * num_slots,
        free_overlap_hrs_horizon=[0.0] * num_slots,
        free_cap_import_kwh_horizon=[0.0] * num_slots,
        intelligent_slot_horizon=[False] * num_slots,
        t_now=0,
        t_now_rem_hrs=sm / 60.0,
        is_active_pairing=True,
        actual_spend_today_gbp=0.0,
        actual_rebate_today_gbp=0.0,
        actual_slots=[],
        inverter_eff=dp_ctx["inv_eff"],
        battery_dc_rte=dp_ctx["dc_rte"],
        high_soc_dwell_penalty_p=dp_ctx["high_soc_dwell_penalty_p"],
        slot_minutes=sm,
    )
    soc_series = [
        float(s[1]) if isinstance(s, (list, tuple)) and len(s) >= 2 else float(s)
        for s in (res.get("soc") or [])
        if s is not None and (not isinstance(s, (list, tuple)) or (len(s) >= 2 and s[1] is not None))
    ]
    min_soc = round(min(soc_series), 1) if soc_series else round(float(res.get("min_soc_today_pct", 0.0)), 1)
    return float(res.get("total_48h_net_gbp", 0.0)), min_soc




def _compute_dhw_standing_loss_adj_gbp(
    *,
    dhw_hour: int,
    draw_hour: float,
    standing_u_w_k: float,
    dhw_setpoint_c: float,
    avg_dhw_cop: float,
    imp_48: list[float],
) -> float:
    """Price overnight/pre-draw-off cylinder heat loss (in £ over 48h) between charge end and expected draw-off."""
    wait_hrs = (draw_hour - float((dhw_hour + 1) % 24)) % 24.0
    if wait_hrs <= 0.5:
        return 0.0
    delta_t_amb = max(15.0, float(dhw_setpoint_c) - 20.0)
    loss_therm_kwh_per_day = (max(0.4, standing_u_w_k) * delta_t_amb * wait_hrs) / 1000.0
    cop_eff = max(1.8, avg_dhw_cop)
    p_low = max(0.0, _percentile(sorted(imp_48), 0.25)) if imp_48 else 15.0
    return round(2.0 * (loss_therm_kwh_per_day / cop_eff) * (p_low / 100.0), 4)


def _build_thermal_marginal_prices(
    imp_48: list[float],
    exp_48: list[float],
    pv_48: list[float],
    cheap_48: list[bool],
    *,
    topology: str,
    dp_ctx: dict[str, Any] | None,
) -> tuple[list[float], list[float] | None]:
    """Compute hourly marginal electricity prices (p/kWh) for the 48h Thermal DP.

    Returns (direct_marg_p_48, battery_marg_p_48):
    - direct_marg_p_48: Tariff import rate blended with solar export opportunity cost.
    - battery_marg_p_48: Battery-coupled marginal cost (off-peak refill/RTE during normal
      daytime hours, Agile export rate during genuine above-margin export peaks, direct rate on cheap slots).
    """
    n = len(imp_48)
    use_solar = topology in ("hp_solar", "hp_solar_battery")
    direct_p: list[float] = []
    for h in range(n):
        imp_h = float(imp_48[h])
        exp_h = max(0.0, float(exp_48[h])) if h < len(exp_48) else 0.0
        pv_h = float(pv_48[h]) if h < len(pv_48) else 0.0
        if use_solar and pv_h >= 0.4:
            # Surplus solar has opportunity cost = export rate (or import if cheaper/negative)
            direct_p.append(min(imp_h, exp_h) if imp_h > exp_h else imp_h)
        else:
            direct_p.append(imp_h)

    if dp_ctx is None or not imp_48:
        return direct_p, None

    eff_rt = max(0.60, min(1.0, float(dp_ctx.get("efficiency", 0.85))))
    wear_p = max(0.0, float(dp_ctx.get("wear_p", 0.0)))
    arb_margin = max(0.0, float(dp_ctx.get("arbitrage_margin_pct", 10.0))) / 100.0
    cheap_ref_p = min(imp_48)
    batt_stored_p = (max(0.0, cheap_ref_p) / eff_rt) + wear_p
    exp_hurdle_p = ((max(0.0, cheap_ref_p) / eff_rt) * (1.0 + arb_margin)) + wear_p + 2.0

    batt_p: list[float] = []
    for h in range(n):
        imp_h = float(imp_48[h])
        exp_h = max(0.0, float(exp_48[h])) if h < len(exp_48) else 0.0
        pv_h = float(pv_48[h]) if h < len(pv_48) else 0.0
        is_cheap_h = bool(cheap_48[h]) if h < len(cheap_48) else (imp_h <= cheap_ref_p + 0.5)
        if is_cheap_h or imp_h <= cheap_ref_p + 0.5:
            batt_p.append(imp_h)
        elif exp_h > exp_hurdle_p:
            # Genuine high-export window (e.g. Agile Outgoing peak): extra HP load displaces export revenue
            batt_p.append(exp_h)
        elif use_solar and pv_h >= 0.4:
            batt_p.append(min(imp_h, min(batt_stored_p, exp_h)))
        else:
            batt_p.append(min(imp_h, batt_stored_p))

    return direct_p, batt_p


def _solve_thermal_dp(
    rolling: list[dict[str, Any]],
    marg_p_48: list[float],
    *,
    live_t_in: float,
    t_standard: float,
    max_boost_c: float,
    max_coast_c: float,
    htc: float,
    tau: float,
    gamma: float,
    curve: float,
    summer_cutoff: float,
    room_mod: str,
    hp_max_kw: float,
    min_comp_kw: float,
    standby_kw: float,
    space_cop_trim: float,
    profile: HeatPumpProfile,
    solcast_matrix: dict[str, float],
    fallback_solar_fn: Any,
    dhw_hour: int,
    dhw_dur_mins: float,
    switch_pen_p: float = 1.5,
    allow_setback_ratio: float = 1.18,
) -> tuple[list[float], list[str], float, float]:
    """True 48-hour backwards Dynamic Programming solver for building thermal mass.

    State space: (indoor_temp_grid_idx, prev_regime in {0: coast, 1: hold, 2: boost}).
    Zero hard-coded clock brackets: pre-heat timing, coast windows, and midday COP pulses
    emerge directly from HTC, tau, solar gain, Vaillant/EN-14511 COP curve, and hourly
    marginal electricity prices (pence per thermal kWh).
    """
    n_hrs = len(rolling)
    t_min = round(max(14.0, t_standard - max(0.0, max_coast_c)), 2)
    t_max = round(min(26.0, t_standard + max(0.0, max_boost_c)), 2)
    span = max(0.0, t_max - t_min)
    if span < 0.09 or n_hrs == 0:
        return [round(t_standard, 2)] * n_hrs, ["DP Hold"] * n_hrs, 0.0, 0.0

    # Adaptive state resolution (0.1°C up to 1.6°C span, 0.15°C up to 2.5°C, 0.2°C up to 3.5°C)
    step_c = 0.1 if span <= 1.65 else (0.15 if span <= 2.55 else 0.2)
    n_states = max(3, int(round(span / step_c)) + 1)
    t_grid = [t_min + i * (span / (n_states - 1)) for i in range(n_states)]
    inv_step = (n_states - 1) / span

    act_set = {t_min, t_standard, t_max}
    if max_coast_c >= 0.4:
        act_set.add(round(t_standard - 0.5 * max_coast_c, 2))
    if max_boost_c >= 0.4:
        act_set.add(round(t_standard + 0.5 * max_boost_c, 2))
    actions = sorted(a for a in act_set if t_min - 1e-6 <= a <= t_max + 1e-6)
    act_regimes = [
        2 if a > t_standard + 0.05 else (0 if a < t_standard - 0.05 else 1)
        for a in actions
    ]

    decay = math.exp(-1.0 / max(2.0, tau))
    gain_per_wh = max(1e-9, (1.0 - decay) / max(10.0, htc))
    c_wh = max(1000.0, tau * htc)

    # Hourly pence per thermal kWh (combines electricity marginal cost AND outdoor-temp COP)
    heat_p_48: list[float] = []
    for h in range(n_hrs):
        oat_h = float(rolling[h].get("temp_out") or 7.0)
        fl_h = max(20.0, min(55.0, t_standard + curve * max(0.0, t_standard - oat_h) * 1.15))
        cop_h = max(1.2, get_profile_cop(profile, oat_h, fl_h) * space_cop_trim)
        p_h = float(marg_p_48[h]) if h < len(marg_p_48) else 15.0
        heat_p_48.append(p_h / cop_h)

    sorted_hp = sorted(heat_p_48)
    hp_low = max(0.2, _percentile(sorted_hp, 0.25))
    hp_med = max(0.2, _percentile(sorted_hp, 0.50))

    sorted_p = sorted(marg_p_48) if marg_p_48 else [15.0]
    p_med = max(1.0, _percentile(sorted_p, 0.50))
    p_low = max(1.0, _percentile(sorted_p, 0.25))
    oats = [float(slot.get("temp_out") or 7.0) for slot in rolling]
    med_oat = _percentile(sorted(oats), 0.50) if oats else 7.0
    fl_term = max(20.0, min(55.0, t_standard + curve * max(0.0, t_standard - med_oat) * 1.15))
    term_cop = max(1.5, get_profile_cop(profile, med_oat, fl_term) * space_cop_trim)

    # Prevent permanent thermostat setback cheat on flat/normal-rate hours while allowing free
    # coasting inside [t_min, t_standard] whenever heat_p_48[h] is genuinely elevated.
    base_hold_kwh = max(0.1, (max(0.0, htc * (t_standard - med_oat) - 400.0) / 1000.0) / term_cop)
    normal_setback_pen_p = max(1.5, base_hold_kwh * p_med * 0.45)

    v_next = [[0.0] * n_states for _ in range(3)]
    for s in range(n_states):
        dt = t_standard - t_grid[s]
        equiv_kwh = ((c_wh / 1000.0) * dt) / term_cop
        term_p = equiv_kwh * (p_med if equiv_kwh >= 0.0 else p_low * 0.70)
        v_next[0][s] = term_p
        v_next[1][s] = term_p
        v_next[2][s] = term_p

    policy = [[[0] * n_states for _ in range(3)] for _ in range(n_hrs)]
    n_act = len(actions)

    for h in range(n_hrs - 1, -1, -1):
        slot = rolling[h]
        temp_out = float(slot["temp_out"])
        cond = str(slot["condition"])
        dt_str = str(slot["datetime"])
        hr = datetime.datetime.fromisoformat(dt_str).hour
        p_h = float(marg_p_48[h]) if h < len(marg_p_48) else p_med
        is_expensive_heat_hr = heat_p_48[h] >= max(hp_low * allow_setback_ratio, hp_med * 1.08)

        if dt_str in solcast_matrix:
            solar_gain_w = min(4500.0, solcast_matrix[dt_str] * gamma)
        else:
            solar_gain_w = float(fallback_solar_fn(hr, cond))
        free_heat_w = 400.0 + solar_gain_w
        t_asymp = temp_out + (free_heat_w / max(10.0, htc))
        avail_frac = max(0.0, 1.0 - (dhw_dur_mins / 60.0)) if (dhw_hour >= 0 and hr == dhw_hour) else 1.0
        cap_wh = hp_max_kw * 1000.0 * avail_frac
        under_summer = temp_out < summer_cutoff
        base_flows = [a + (curve * max(0.0, a - temp_out) * 1.15) for a in actions]

        trans_cost = [[0.0] * n_act for _ in range(n_states)]
        trans_fut_reg = [[0.0] * n_act for _ in range(n_states)]

        for s in range(n_states):
            t_cur = t_grid[s]
            coasting_t = t_asymp + (t_cur - t_asymp) * decay
            for ai in range(n_act):
                a_tgt = actions[ai]
                a_reg = act_regimes[ai]
                if under_summer and (coasting_t < (a_tgt + 0.125) if room_mod == "Expanded" else True):
                    base_flow = base_flows[ai]
                    overshoot = max(-2.0, min(3.0, coasting_t - a_tgt))
                    flow_req = base_flow - (2.8 * overshoot) if room_mod == "Active" else base_flow
                    flow_req = max(15.0, min(round(flow_req, 1), 55.0))
                    hourly_flow = max(20.0, flow_req)
                    eff = max(1.2, get_profile_cop(profile, temp_out, hourly_flow) * space_cop_trim)
                    min_therm_kw = min_comp_kw * eff
                    if coasting_t < a_tgt:
                        raw_wh = (a_tgt - coasting_t) / gain_per_wh
                    else:
                        q_net_w = max(0.0, htc * (coasting_t - temp_out) - free_heat_w)
                        dt_nom = max(1.0, base_flow - a_tgt)
                        dt_act = max(0.0, flow_req - coasting_t)
                        raw_wh = q_net_w * min(1.0, dt_act / dt_nom)
                    delivered_wh = min(raw_wh, cap_wh)
                    heat_kw = delivered_wh / 1000.0
                    if heat_kw >= min_therm_kw:
                        space_kwh = heat_kw / eff
                    elif heat_kw <= 0.01:
                        space_kwh = standby_kw
                        delivered_wh = 0.0
                    else:
                        run_frac = min(1.0, max(0.35, heat_kw / max(0.1, min_therm_kw)))
                        space_kwh = (run_frac * min_comp_kw) + ((1.0 - run_frac) * standby_kw)
                        delivered_wh = run_frac * min_therm_kw * 1000.0
                    next_t = coasting_t + (delivered_wh * gain_per_wh)
                    flow_pen = 3.0 if hourly_flow > 50.0 else 0.0
                else:
                    space_kwh = standby_kw
                    next_t = coasting_t
                    flow_pen = 0.0

                slack_pen = 0.0
                if next_t < t_min:
                    slack_pen = (t_min - next_t) * 180.0
                elif next_t > t_max + 0.15:
                    slack_pen = (next_t - (t_max + 0.15)) * 120.0

                comf_pen = 0.0
                if a_reg == 0 and (not is_expensive_heat_hr):
                    if next_t < t_standard - 0.02:
                        comf_pen = normal_setback_pen_p * (1.0 + 1.5 * (t_standard - next_t))
                    else:
                        comf_pen = normal_setback_pen_p * 0.65

                sn = (next_t - t_min) * inv_step
                vn_row = v_next[a_reg]
                if sn <= 0.0:
                    vf = vn_row[0]
                elif sn >= n_states - 1:
                    vf = vn_row[n_states - 1]
                else:
                    sl = int(sn)
                    w = sn - sl
                    vf = (1.0 - w) * vn_row[sl] + w * vn_row[sl + 1]

                trans_cost[s][ai] = space_kwh * p_h + flow_pen + slack_pen + comf_pen
                trans_fut_reg[s][ai] = vf

        v_curr = [[1e15] * n_states for _ in range(3)]
        pol_h = policy[h]
        for prev_r in range(3):
            vc_r = v_curr[prev_r]
            ph_r = pol_h[prev_r]
            for s in range(n_states):
                best_c = 1e15
                best_ai = 0
                tc_s = trans_cost[s]
                tf_s = trans_fut_reg[s]
                for ai in range(n_act):
                    sw_p = switch_pen_p * abs(act_regimes[ai] - prev_r)
                    tot = tc_s[ai] + sw_p + tf_s[ai]
                    if tot < best_c:
                        best_c = tot
                        best_ai = ai
                vc_r[s] = best_c
                ph_r[s] = best_ai
        v_next = v_curr

    # Forward rollout from live_t_in starting in Hold regime (1)
    t_sim = live_t_in
    cur_reg = 1
    raw_targets: list[float] = []
    for h in range(n_hrs):
        sn = max(0.0, min(float(n_states - 1), (t_sim - t_min) * inv_step))
        s_idx = int(round(sn))
        ai = policy[h][cur_reg][s_idx]
        a_tgt = actions[ai]
        cur_reg = act_regimes[ai]
        raw_targets.append(round(a_tgt, 2))

        slot = rolling[h]
        temp_out = float(slot["temp_out"])
        cond = str(slot["condition"])
        dt_str = str(slot["datetime"])
        hr = datetime.datetime.fromisoformat(dt_str).hour
        solar_gain_w = (
            min(4500.0, solcast_matrix[dt_str] * gamma)
            if dt_str in solcast_matrix
            else float(fallback_solar_fn(hr, cond))
        )
        free_heat_w = 400.0 + solar_gain_w
        t_asymp = temp_out + (free_heat_w / max(10.0, htc))
        coasting_t = t_asymp + (t_sim - t_asymp) * decay
        avail_frac = max(0.0, 1.0 - (dhw_dur_mins / 60.0)) if (dhw_hour >= 0 and hr == dhw_hour) else 1.0
        cap_wh = hp_max_kw * 1000.0 * avail_frac
        if temp_out < summer_cutoff and (coasting_t < (a_tgt + 0.125) if room_mod == "Expanded" else True):
            base_flow = a_tgt + (curve * max(0.0, a_tgt - temp_out) * 1.15)
            overshoot = max(-2.0, min(3.0, coasting_t - a_tgt))
            flow_req = max(
                15.0,
                min(round(base_flow - (2.8 * overshoot) if room_mod == "Active" else base_flow, 1), 55.0),
            )
            eff = max(1.2, get_profile_cop(profile, temp_out, max(20.0, flow_req)) * space_cop_trim)
            min_therm_kw = min_comp_kw * eff
            if coasting_t < a_tgt:
                raw_wh = (a_tgt - coasting_t) / gain_per_wh
            else:
                q_net_w = max(0.0, htc * (coasting_t - temp_out) - free_heat_w)
                dt_nom = max(1.0, base_flow - a_tgt)
                dt_act = max(0.0, flow_req - coasting_t)
                raw_wh = q_net_w * min(1.0, dt_act / dt_nom)
            delivered_wh = min(raw_wh, cap_wh)
            heat_kw = delivered_wh / 1000.0
            if heat_kw <= 0.01:
                delivered_wh = 0.0
            elif heat_kw < min_therm_kw:
                run_frac = min(1.0, max(0.35, heat_kw / max(0.1, min_therm_kw)))
                delivered_wh = run_frac * min_therm_kw * 1000.0
            t_sim = coasting_t + (delivered_wh * gain_per_wh)
        else:
            t_sim = coasting_t

    # 1-hour anti-chatter smoothing (fill isolated 1h gaps between matching neighbors)
    targets = list(raw_targets)
    for i in range(1, len(targets) - 1):
        if abs(targets[i - 1] - targets[i + 1]) <= 0.05 and abs(targets[i] - targets[i - 1]) > 0.05:
            targets[i] = targets[i - 1]

    modes: list[str] = []
    boost_used = 0.0
    coast_used = 0.0
    for tgt in targets:
        if tgt > t_standard + 0.05:
            modes.append("DP Pre-Heat")
            boost_used = max(boost_used, tgt - t_standard)
        elif tgt < t_standard - 0.05:
            modes.append("DP Coast")
            coast_used = max(coast_used, t_standard - tgt)
        else:
            modes.append("DP Hold")
    return targets, modes, round(boost_used, 2), round(coast_used, 2)


def _build_adaptive_space_targets(
    pattern_id: str,
    rolling: list[dict[str, Any]],
    imp_48: list[float],
    cheap_48: list[bool],
    *,
    t_standard: float,
    boost_c: float,
    coast_c: float,
    solcast_matrix: dict[str, float],
    gamma: float,
) -> tuple[list[float], list[str], float, float]:
    """Generate comfort-bounded multi-pulse / overnight-banking / solar-surfing schedules with min 2h blocks."""
    sorted_imp = sorted(imp_48)
    med_p = _percentile(sorted_imp, 0.5)
    low_p = _percentile(sorted_imp, 0.25)
    high_p = _percentile(sorted_imp, 0.75)
    spread_p = (max(imp_48) - min(imp_48)) if imp_48 else 0.0
    is_flat = spread_p < 1.0
    oats = [float(slot.get("temp_out") or 10.0) for slot in rolling]
    oat_65 = _percentile(sorted(oats), 0.65) if oats else 12.0

    raw_states: list[int] = []
    for h, slot in enumerate(rolling):
        dt_str = str(slot["datetime"])
        hr = datetime.datetime.fromisoformat(dt_str).hour
        p_h = imp_48[h] if h < len(imp_48) else med_p
        is_cheap = bool(cheap_48[h]) if h < len(cheap_48) else (p_h <= low_p)
        is_peak = (not is_flat) and (p_h >= max(med_p * 1.20, high_p))
        solar_w = float(solcast_matrix.get(dt_str, 0.0)) * gamma
        is_midday_mild = (11 <= hr <= 15) and (oats[h] >= oat_65 or solar_w >= 650.0)

        if pattern_id == "steady_dhw_opt":
            raw_states.append(0)
        elif pattern_id == "overnight_bank":
            if (is_cheap or (0 <= hr <= 5 and p_h <= low_p + 1.0)) and boost_c > 0.0:
                raw_states.append(1)
            elif is_peak and coast_c > 0.0:
                raw_states.append(-1)
            else:
                raw_states.append(0)
        elif pattern_id == "two_pulse_coast":
            if is_cheap and boost_c > 0.0:
                raw_states.append(1)
            elif is_midday_mild and (not is_peak) and boost_c > 0.0:
                raw_states.append(1)
            elif (is_peak or (7 <= hr <= 10 and not is_cheap) or (16 <= hr <= 19 and not is_cheap)) and coast_c > 0.0:
                raw_states.append(-1)
            else:
                raw_states.append(0)
        else:
            if is_midday_mild and (not is_peak) and boost_c > 0.0:
                raw_states.append(1)
            elif (is_peak or (0 <= hr <= 4 and is_flat)) and coast_c > 0.0:
                raw_states.append(-1)
            else:
                raw_states.append(0)

    smoothed = list(raw_states)
    for i in range(1, len(smoothed) - 1):
        if smoothed[i] == 1 and smoothed[i - 1] != 1 and smoothed[i + 1] != 1:
            smoothed[i] = 0
        elif smoothed[i] == -1 and smoothed[i - 1] == 1 and smoothed[i + 1] == 1:
            smoothed[i] = 0

    targets: list[float] = []
    modes: list[str] = []
    boost_used = 0.0
    coast_used = 0.0
    for st_v in smoothed:
        if st_v > 0:
            tgt = t_standard + boost_c
            lbl = "Adaptive Pre-Heat"
        elif st_v < 0:
            tgt = t_standard - coast_c
            lbl = "Adaptive Coast"
        else:
            tgt = t_standard
            lbl = "Adaptive Hold"
        tgt = round(max(14.0, min(26.0, tgt)), 2)
        targets.append(tgt)
        modes.append(lbl)
        boost_used = max(boost_used, max(0.0, tgt - t_standard))
        coast_used = max(coast_used, max(0.0, t_standard - tgt))
    return targets, modes, round(boost_used, 2), round(coast_used, 2)


async def _async_run_adaptive_thermal_search(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    start_hour_dt: datetime.datetime,
    rolling: list[dict[str, Any]],
    imp_48: list[float],
    exp_48: list[float],
    pv_48: list[float],
    cheap_48: list[bool],
    dp_ctx: dict[str, Any] | None,
    topology: str,
    live_t_in: float,
    t_standard: float,
    max_boost_c: float,
    max_coast_c: float,
    htc: float,
    tau: float,
    gamma: float,
    curve: float,
    summer_cutoff: float,
    room_mod: str,
    hp_max_kw: float,
    min_comp_kw: float,
    standby_kw: float,
    space_cop_trim: float,
    profile: HeatPumpProfile,
    solcast_matrix: dict[str, float],
    fallback_solar_fn: Any,
    dhw_hour: int,
    dhw_elec_kwh: float,
    dhw_day2_elec_kwh: float,
    dhw_dur_mins: float,
    c_wh: float,
    confidence_pct: int,
    standard_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """2-stage adaptive Space + DHW risk-adjusted search (Stage 1 physics screen -> Stage 2 DP + P10 risk)."""
    from ..const import DEFAULT_STRATEGY_APPETITE_PCT
    from .thermal_learner import get_dhw_learning_summary

    if not rolling or not imp_48:
        return None

    controls = coordinator.controls
    appetite_pct = max(0.0, min(100.0, float(controls.get("strategy_appetite_pct", DEFAULT_STRATEGY_APPETITE_PCT))))
    risk_lambda = 0.85 - 0.73 * (appetite_pct / 100.0)
    if confidence_pct < 60:
        risk_lambda = min(1.0, risk_lambda + (60 - confidence_pct) * 0.005)
    risk_posture = "Cautious" if risk_lambda >= 0.65 else ("Savings-First" if risk_lambda <= 0.28 else "Balanced")

    dhw_learn = get_dhw_learning_summary(coordinator)
    standing_u = float(dhw_learn.get("standing_loss_u_w_k") or 2.2)
    dhw_setpoint_c = float(controls.get("dhw_setpoint", 50.0))
    is_wknd = now.weekday() >= 5
    # Anchor standing-loss cooling to realistic morning shower draw-off (07:00 wk / 08:30 wknd)
    # rather than an overnight controller heating timer (e.g. 02:00).
    raw_learned_hr = (
        dhw_learn.get("weekend_start_hour") if is_wknd else dhw_learn.get("weekday_start_hour")
    ) or dhw_learn.get("learned_start_hour")
    default_draw = 8.5 if is_wknd else 7.0
    draw_hour = float(raw_learned_hr) if (raw_learned_hr is not None and 6.0 <= float(raw_learned_hr) <= 22.0) else default_draw
    avg_dhw_cop = float((coordinator.data.get("dhw_result_attrs") or {}).get("effective_dhw_cop") or 3.0)
    dhw_flow_c = max(48.0, min(65.0, dhw_setpoint_c + 4.0))

    # Candidate DHW hours: baseline, end-of-offpeak (minimises pre-shower standing loss),
    # warmest midday/solar hour (max COP + solar), pre-evening-peak (15:00), and any free/plunge hour.
    day1_n = min(24, len(rolling))
    day1_hrs = [datetime.datetime.fromisoformat(str(rolling[i]["datetime"])).hour for i in range(day1_n)]
    min_day1_p = min(imp_48[:day1_n]) if day1_n else 7.0
    cheap_day1 = [i for i in range(day1_n) if cheap_48[i] and imp_48[i] <= (min_day1_p + 0.5)]
    # Pick the latest FULL cheap overnight hour before 07:00 (e.g. 04:00 @ 7p on IOG 23:30-05:30,
    # avoiding half-peak transition hours like 05:00 @ 17.2p!)
    late_op_cands = [day1_hrs[i] for i in cheap_day1 if 2 <= day1_hrs[i] <= 6]
    end_offpeak_clock = max(late_op_cands) if late_op_cands else (
        day1_hrs[min(range(day1_n), key=lambda i: (imp_48[i], abs(day1_hrs[i] - 4)))]
    )
    midday_indices = [i for i in range(day1_n) if 11 <= day1_hrs[i] <= 15]
    warmest_midday_clock = (
        day1_hrs[max(midday_indices, key=lambda i: float(rolling[i].get("temp_out") or 10.0) + 0.002 * pv_48[i])]
        if midday_indices
        else 13
    )
    valid_base_dhw_hr: int | None = (int(dhw_hour) % 24) if int(dhw_hour) >= 0 else None
    free_hrs = [day1_hrs[i] for i in range(day1_n) if imp_48[i] <= 0.05]
    if valid_base_dhw_hr is not None:
        dhw_set = {valid_base_dhw_hr, int(end_offpeak_clock) % 24, int(warmest_midday_clock) % 24, 15}
        if free_hrs:
            dhw_set.add(int(free_hrs[0]) % 24)
        dhw_candidates = sorted(dhw_set)
        base_dhw_loss_gbp = _compute_dhw_standing_loss_adj_gbp(
            dhw_hour=valid_base_dhw_hr,
            draw_hour=draw_hour,
            standing_u_w_k=standing_u,
            dhw_setpoint_c=dhw_setpoint_c,
            avg_dhw_cop=avg_dhw_cop,
            imp_48=imp_48,
        )
    else:
        # DHW is unscheduled / Separate — never wrap -1 % 24 to 23:00 or invent phantom DHW!
        dhw_candidates = [-1]
        base_dhw_loss_gbp = 0.0

    pattern_labels = {
        "thermal_dp": "Thermal DP",
        "thermal_dp_batt": "Thermal DP (Battery)",
        "steady_dhw_opt": "Steady + DHW Opt",
        "overnight_bank": "Overnight Bank",
        "two_pulse_coast": "2-Pulse + Coast",
        "solar_cop_surf": "Solar / Mild COP",
    }
    depth_levels = [
        (min(0.5, max_boost_c), min(0.5, max_coast_c)),
        (max_boost_c, max_coast_c),
    ]
    if abs(depth_levels[0][0] - depth_levels[1][0]) < 0.05 and abs(depth_levels[0][1] - depth_levels[1][1]) < 0.05:
        depth_levels = [depth_levels[1]]

    # For Overnight Bank, also include no-coast pre-heat (boost only) so Adaptive Optimal can
    # pair gentle/deep overnight banking with an optimal DHW slot without forced daytime coasting.
    overnight_depths = list(depth_levels)
    for b_only in (min(0.5, max_boost_c), max_boost_c):
        if b_only > 0.05 and not any(abs(d[0] - b_only) < 0.05 and d[1] < 0.05 for d in overnight_depths):
            overnight_depths.append((b_only, 0.0))

    penalty_end_dt = (dp_ctx["midnight_today"] + datetime.timedelta(hours=48)) if dp_ctx is not None else None
    stage1_results: list[dict[str, Any]] = []

    # 0. True 48-Hour Dynamic Thermal DP candidates (zero hard-coded clock brackets!)
    direct_marg_p, batt_marg_p = _build_thermal_marginal_prices(
        imp_48, exp_48, pv_48, cheap_48, topology=topology, dp_ctx=dp_ctx
    )
    dp_variants: list[tuple[str, list[float]]] = [("thermal_dp", direct_marg_p)]
    if batt_marg_p is not None:
        dp_variants.append(("thermal_dp_batt", batt_marg_p))

    dp_solve_dhw_hr = valid_base_dhw_hr if valid_base_dhw_hr is not None else -1
    for dp_pat_id, dp_prices in dp_variants:
        dp_targets, dp_modes, dp_b_used, dp_c_used = await coordinator.hass.async_add_executor_job(
            lambda _p=dp_prices: _solve_thermal_dp(
                rolling,
                _p,
                live_t_in=live_t_in,
                t_standard=t_standard,
                max_boost_c=max_boost_c,
                max_coast_c=max_coast_c,
                htc=htc,
                tau=tau,
                gamma=gamma,
                curve=curve,
                summer_cutoff=summer_cutoff,
                room_mod=room_mod,
                hp_max_kw=hp_max_kw,
                min_comp_kw=min_comp_kw,
                standby_kw=standby_kw,
                space_cop_trim=space_cop_trim,
                profile=profile,
                solcast_matrix=solcast_matrix,
                fallback_solar_fn=fallback_solar_fn,
                dhw_hour=dp_solve_dhw_hr,
                dhw_dur_mins=dhw_dur_mins,
            )
        )
        for cand_dhw_hr in dhw_candidates:
            phys = _simulate_candidate_physics(
                rolling,
                dp_targets,
                imp_48,
                live_t_in=live_t_in,
                htc=htc,
                tau=tau,
                gamma=gamma,
                curve=curve,
                summer_cutoff=summer_cutoff,
                room_mod=room_mod,
                hp_max_kw=hp_max_kw,
                min_comp_kw=min_comp_kw,
                standby_kw=standby_kw,
                space_cop_trim=space_cop_trim,
                profile=profile,
                solcast_matrix=solcast_matrix,
                fallback_solar_fn=fallback_solar_fn,
                now_date=now.date(),
                dhw_hour=cand_dhw_hr,
                dhw_elec_kwh=dhw_elec_kwh,
                dhw_day2_elec_kwh=dhw_day2_elec_kwh,
                dhw_dur_mins=dhw_dur_mins,
                penalty_end_dt=penalty_end_dt,
                dhw_baseline_hour=valid_base_dhw_hr,
                dhw_flow_temp_c=dhw_flow_c,
            )
            fast_cost = _score_candidate_direct(
                phys["hourly_elec_kwh"],
                imp_48,
                exp_48,
                pv_48,
                use_solar_opportunity_cost=(topology in ("hp_solar", "hp_solar_battery")),
            )
            if valid_base_dhw_hr is not None and cand_dhw_hr >= 0:
                raw_dhw_loss_gbp = _compute_dhw_standing_loss_adj_gbp(
                    dhw_hour=cand_dhw_hr,
                    draw_hour=draw_hour,
                    standing_u_w_k=standing_u,
                    dhw_setpoint_c=dhw_setpoint_c,
                    avg_dhw_cop=avg_dhw_cop,
                    imp_48=imp_48,
                )
                dhw_loss_gbp = round(raw_dhw_loss_gbp - base_dhw_loss_gbp, 4)
            else:
                dhw_loss_gbp = 0.0
            bank_adj = _compute_thermal_bank_adjustment_gbp(
                t_standard=t_standard,
                end_temp_c=phys["end_temp_c"],
                c_wh=c_wh,
                avg_cop=phys["avg_cop"],
                imp_48=imp_48,
            )
            stage1_results.append({
                "pattern_id": dp_pat_id,
                "pattern_label": pattern_labels[dp_pat_id],
                "dhw_hour": cand_dhw_hr,
                "targets": dp_targets,
                "modes": dp_modes,
                "boost_used": dp_b_used,
                "coast_used": dp_c_used,
                "phys": phys,
                "dhw_loss_gbp": dhw_loss_gbp,
                "fast_total": fast_cost + bank_adj + dhw_loss_gbp + phys["backup_penalty_gbp"],
            })

    for pat_id in ("steady_dhw_opt", "overnight_bank", "two_pulse_coast", "solar_cop_surf"):
        if pat_id == "steady_dhw_opt":
            pat_depths = [(0.0, 0.0)]
        elif pat_id == "overnight_bank":
            pat_depths = overnight_depths
        else:
            pat_depths = depth_levels
        for b_c, c_c in pat_depths:
            targets, modes, b_used, c_used = _build_adaptive_space_targets(
                pat_id,
                rolling,
                imp_48,
                cheap_48,
                t_standard=t_standard,
                boost_c=b_c,
                coast_c=c_c,
                solcast_matrix=solcast_matrix,
                gamma=gamma,
            )
            for cand_dhw_hr in dhw_candidates:
                phys = _simulate_candidate_physics(
                    rolling,
                    targets,
                    imp_48,
                    live_t_in=live_t_in,
                    htc=htc,
                    tau=tau,
                    gamma=gamma,
                    curve=curve,
                    summer_cutoff=summer_cutoff,
                    room_mod=room_mod,
                    hp_max_kw=hp_max_kw,
                    min_comp_kw=min_comp_kw,
                    standby_kw=standby_kw,
                    space_cop_trim=space_cop_trim,
                    profile=profile,
                    solcast_matrix=solcast_matrix,
                    fallback_solar_fn=fallback_solar_fn,
                    now_date=now.date(),
                    dhw_hour=cand_dhw_hr,
                    dhw_elec_kwh=dhw_elec_kwh,
                    dhw_day2_elec_kwh=dhw_day2_elec_kwh,
                    dhw_dur_mins=dhw_dur_mins,
                    penalty_end_dt=penalty_end_dt,
                    dhw_baseline_hour=valid_base_dhw_hr,
                    dhw_flow_temp_c=dhw_flow_c,
                )
                fast_cost = _score_candidate_direct(
                    phys["hourly_elec_kwh"],
                    imp_48,
                    exp_48,
                    pv_48,
                    use_solar_opportunity_cost=(topology in ("hp_solar", "hp_solar_battery")),
                )
                if valid_base_dhw_hr is not None and cand_dhw_hr >= 0:
                    raw_dhw_loss_gbp = _compute_dhw_standing_loss_adj_gbp(
                        dhw_hour=cand_dhw_hr,
                        draw_hour=draw_hour,
                        standing_u_w_k=standing_u,
                        dhw_setpoint_c=dhw_setpoint_c,
                        avg_dhw_cop=avg_dhw_cop,
                        imp_48=imp_48,
                    )
                    # Differential vs baseline dhw_hour so Adaptive Optimal is scored apples-to-apples
                    # against the 4 standard rows (0.00 when keeping the same DHW slot).
                    dhw_loss_gbp = round(raw_dhw_loss_gbp - base_dhw_loss_gbp, 4)
                else:
                    dhw_loss_gbp = 0.0
                bank_adj = _compute_thermal_bank_adjustment_gbp(
                    t_standard=t_standard,
                    end_temp_c=phys["end_temp_c"],
                    c_wh=c_wh,
                    avg_cop=phys["avg_cop"],
                    imp_48=imp_48,
                )
                stage1_results.append({
                    "pattern_id": pat_id,
                    "pattern_label": pattern_labels[pat_id],
                    "dhw_hour": cand_dhw_hr,
                    "targets": targets,
                    "modes": modes,
                    "boost_used": b_used,
                    "coast_used": c_used,
                    "phys": phys,
                    "dhw_loss_gbp": dhw_loss_gbp,
                    "fast_total": fast_cost + bank_adj + dhw_loss_gbp + phys["backup_penalty_gbp"],
                })

    if not stage1_results:
        return None

    stage1_results.sort(key=lambda item: item["fast_total"])
    # Guarantee pattern diversity in Stage 2 Battery DP so a battery-blind Stage 1 never drops
    # Steady + DHW Opt or shifted-DHW candidates before the real Battery DP evaluates them!
    finalists: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, float, float, int]] = set()
    def _add_fin(item: dict[str, Any]) -> None:
        k = (item["pattern_id"], float(item["boost_used"]), float(item["coast_used"]), int(item["dhw_hour"]))
        if k not in seen_keys:
            seen_keys.add(k)
            finalists.append(item)

    for pat_id in ("thermal_dp_batt", "thermal_dp", "steady_dhw_opt", "overnight_bank", "two_pulse_coast", "solar_cop_surf"):
        best_pat = next((r for r in stage1_results if r["pattern_id"] == pat_id), None)
        if best_pat is not None:
            _add_fin(best_pat)
    best_shifted_dhw = (
        next((r for r in stage1_results if int(r["dhw_hour"]) != valid_base_dhw_hr), None)
        if valid_base_dhw_hr is not None
        else None
    )
    if best_shifted_dhw is not None:
        _add_fin(best_shifted_dhw)
    for item in stage1_results:
        if len(finalists) >= 8:
            break
        _add_fin(item)

    rolling_p10 = [
        {**slot, "temp_out": float(slot.get("temp_out") or 10.0) - 2.0}
        for slot in rolling
    ]
    pv_48_p10 = [round(v * 0.55, 3) for v in pv_48]
    dp_ctx_p10: dict[str, Any] | None = None
    if dp_ctx is not None:
        dp_ctx_p10 = dict(dp_ctx)
        dp_ctx_p10["solar_horizon"] = [round(v * 0.55, 3) for v in dp_ctx["solar_horizon"]]
        dp_ctx_p10["base_load_hourly"] = [round(v * 1.12, 3) for v in dp_ctx["base_load_hourly"]]

    best_cand: dict[str, Any] | None = None
    for cand in finalists:
        phys = cand["phys"]
        end_temp_aligned = phys["end_temp_c"]
        min_soc_pct: float | None = None
        if dp_ctx is not None:
            dp_end_iso = (dp_ctx["midnight_today"] + datetime.timedelta(hours=47)).isoformat()
            for r_idx, r_slot in enumerate(rolling):
                if str(r_slot["datetime"]) == dp_end_iso and r_idx < len(phys["hourly_temps"]):
                    end_temp_aligned = float(phys["hourly_temps"][r_idx])
                    break
            p50_cost, min_soc_pct = await coordinator.hass.async_add_executor_job(
                _score_candidate_dp,
                dp_ctx,
                rolling,
                phys["hourly_elec_kwh"],
            )
            scoring_mode = "coupled_battery_dp"
            dp_end_dt = dp_ctx["midnight_today"] + datetime.timedelta(hours=48)
            compared_hours = max(12.0, min(48.0, (dp_end_dt - start_hour_dt).total_seconds() / 3600.0))
        else:
            p50_cost = _score_candidate_direct(
                phys["hourly_elec_kwh"],
                imp_48,
                exp_48,
                pv_48,
                use_solar_opportunity_cost=(topology == "hp_solar"),
            )
            scoring_mode = "solar_opportunity_cost" if topology == "hp_solar" else "direct_tariff"
            compared_hours = float(max(12, len(rolling)))

        phys_p10 = _simulate_candidate_physics(
            rolling_p10,
            cand["targets"],
            imp_48,
            live_t_in=live_t_in,
            htc=htc,
            tau=tau,
            gamma=gamma * 0.6,
            curve=curve,
            summer_cutoff=summer_cutoff,
            room_mod=room_mod,
            hp_max_kw=hp_max_kw,
            min_comp_kw=min_comp_kw,
            standby_kw=standby_kw,
            space_cop_trim=space_cop_trim,
            profile=profile,
            solcast_matrix={k: v * 0.55 for k, v in solcast_matrix.items()},
            fallback_solar_fn=fallback_solar_fn,
            now_date=now.date(),
            dhw_hour=cand["dhw_hour"],
            dhw_elec_kwh=dhw_elec_kwh * 1.08,
            dhw_day2_elec_kwh=dhw_day2_elec_kwh * 1.08,
            dhw_dur_mins=dhw_dur_mins,
            penalty_end_dt=penalty_end_dt,
            dhw_baseline_hour=valid_base_dhw_hr,
            dhw_flow_temp_c=dhw_flow_c,
        )
        p10_min_soc_pct: float | None = None
        if dp_ctx_p10 is not None:
            p10_cost, p10_min_soc_pct = await coordinator.hass.async_add_executor_job(
                _score_candidate_dp,
                dp_ctx_p10,
                rolling_p10,
                phys_p10["hourly_elec_kwh"],
            )
        else:
            p10_cost = _score_candidate_direct(
                phys_p10["hourly_elec_kwh"],
                imp_48,
                exp_48,
                pv_48_p10,
                use_solar_opportunity_cost=(topology == "hp_solar"),
            )

        bank_adj_gbp = _compute_thermal_bank_adjustment_gbp(
            t_standard=t_standard,
            end_temp_c=end_temp_aligned,
            c_wh=c_wh,
            avg_cop=phys["avg_cop"],
            imp_48=imp_48,
        )
        downside_regret_gbp = max(0.0, p10_cost - p50_cost)
        dhw_loss_gbp = float(cand["dhw_loss_gbp"])
        net_48h_gbp = round(p50_cost + bank_adj_gbp + dhw_loss_gbp + phys["backup_penalty_gbp"], 2)
        risk_score_gbp = round(net_48h_gbp + (risk_lambda * downside_regret_gbp), 4)

        hourly_agenda_modes = [
            {
                "datetime": str(rolling[i]["datetime"]),
                "mode": cand["modes"][i],
                "target_c": round(float(cand["targets"][i]), 1),
            }
            for i in range(min(len(rolling), len(cand["modes"])))
        ]
        row = {
            "id": "adaptive",
            "label": _STRATEGY_LABELS["adaptive"],
            "pattern_id": cand["pattern_id"],
            "pattern_label": cand["pattern_label"],
            "dhw_slot_hour": int(cand["dhw_hour"]) if int(cand["dhw_hour"]) >= 0 else None,
            "dhw_standing_loss_gbp": round(dhw_loss_gbp, 2),
            "p10_regret_gbp": round(downside_regret_gbp, 2),
            "p10_min_soc_pct": p10_min_soc_pct,
            "risk_score_gbp": risk_score_gbp,
            "risk_posture": risk_posture,
            "net_48h_gbp": net_48h_gbp,
            "energy_48h_gbp": round(p50_cost, 2),
            "thermal_bank_adj_gbp": round(bank_adj_gbp, 2),
            "backup_penalty_gbp": round(phys["backup_penalty_gbp"], 2),
            "hp_kwh_48h": phys["total_elec_kwh"],
            "avg_cop": phys["avg_cop"],
            "min_temp_c": phys["min_temp_c"],
            "max_temp_c": phys["max_temp_c"],
            "end_temp_c": round(end_temp_aligned, 1),
            "compared_hours": round(compared_hours, 1),
            "boost_used_c": cand["boost_used"],
            "coast_used_c": cand["coast_used"],
            "min_soc_pct": min_soc_pct,
            "within_comfort_band": bool(
                cand["boost_used"] <= max_boost_c + 1e-6
                and cand["coast_used"] <= max_coast_c + 1e-6
            ),
            "active_target_c": round(cand["targets"][0], 1) if cand["targets"] else round(t_standard, 1),
            "active_mode": cand["modes"][0] if cand["modes"] else "Adaptive Hold",
            "scoring_mode": scoring_mode,
            "hourly_modes": hourly_agenda_modes,
        }
        if best_cand is None or row["risk_score_gbp"] < best_cand["risk_score_gbp"]:
            best_cand = row

    # Cross-check against already-evaluated comfort-compliant standard rows on the exact same
    # risk-adjusted objective (net_48h_gbp + risk_lambda * p10_regret_gbp) so Adaptive Optimal
    # is guaranteed never to be dominated by Flat Steady, Gentle Tariff Shift, or Current Schedule!
    if standard_rows:
        std_pattern_map = {
            "flat": ("steady_dhw_opt", "Steady + DHW Opt"),
            "gentle_shift": ("overnight_bank", "Overnight Bank"),
            "deep_shift": ("two_pulse_coast", "2-Pulse + Coast"),
        }
        for s_row in standard_rows:
            s_boost = float(s_row.get("boost_used_c") or 0.0)
            s_coast = float(s_row.get("coast_used_c") or 0.0)
            if s_boost > max_boost_c + 1e-6 or s_coast > max_coast_c + 1e-6:
                continue
            s_net = float(s_row.get("net_48h_gbp") or 0.0)
            s_p10 = float(s_row.get("p10_regret_gbp") or 0.0)
            s_risk = round(s_net + (risk_lambda * s_p10), 4)
            if best_cand is None or s_risk < (float(best_cand["risk_score_gbp"]) - 1e-4):
                sid_k = str(s_row.get("id") or "")
                if sid_k == "current":
                    pat_id_s, pat_lbl_s = (
                        ("overnight_bank", "Overnight Bank")
                        if s_boost > 0.05
                        else ("steady_dhw_opt", "Steady + DHW Opt")
                    )
                else:
                    pat_id_s, pat_lbl_s = std_pattern_map.get(sid_k, ("overnight_bank", "Overnight Bank"))
                best_cand = {
                    **s_row,
                    "id": "adaptive",
                    "label": _STRATEGY_LABELS["adaptive"],
                    "pattern_id": pat_id_s,
                    "pattern_label": pat_lbl_s,
                    "dhw_standing_loss_gbp": 0.0,
                    "risk_score_gbp": s_risk,
                    "risk_posture": risk_posture,
                    "within_comfort_band": True,
                }

    return best_cand


async def async_evaluate_coupled_thermal(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime,
    start_hour_dt: datetime.datetime,
    rolling: list[dict[str, Any]],
    master_cache: dict[str, dict[str, Any]],
    live_t_in: float,
    t_standard: float,
    t_offpeak: float,
    htc: float,
    tau: float,
    gamma: float,
    curve: float,
    summer_cutoff: float,
    room_mod: str,
    hp_max_kw: float,
    min_comp_kw: float,
    standby_kw: float,
    space_cop_trim: float,
    profile: HeatPumpProfile,
    solcast_matrix: dict[str, float],
    fallback_solar_fn: Any,
    offpeak_windows: list[dict[str, Any]],
    dhw_hour: int,
    dhw_elec_kwh: float,
    dhw_day2_elec_kwh: float,
    dhw_dur_mins: float,
) -> dict[str, Any]:
    """Compare 4 comfort-bounded thermal strategies across the active home topology."""
    topology = resolve_thermal_topology(coordinator)
    controls = coordinator.controls
    execute_enabled = bool(controls.get("coupled_thermal_execute", False))
    adaptive_enabled = bool(controls.get("coupled_adaptive_search", False))
    max_boost_c = max(0.0, min(2.0, float(controls.get("coupled_max_boost_c", DEFAULT_COUPLED_MAX_BOOST_C))))
    max_coast_c = max(0.0, min(1.5, float(controls.get("coupled_max_coast_c", DEFAULT_COUPLED_MAX_COAST_C))))
    min_saving_gbp = max(0.0, min(2.0, float(controls.get("coupled_min_saving_gbp", DEFAULT_COUPLED_MIN_SAVING_GBP))))
    ledger = coordinator.storage.get_coupled_thermal_ledger()
    tl_meta = get_thermal_learner_payload(coordinator, now=now)
    readiness = {
        "confidence_pct": int(tl_meta.get("confidence_pct", 0) or 0),
        "mae_24h_c": (tl_meta.get("accuracy") or {}).get("mae_24h_c"),
        "kwh_mae_24h": (tl_meta.get("accuracy") or {}).get("kwh_mae_24h"),
    }

    if not is_tariff_configured(coordinator):
        return {
            "available": False,
            "tariff_configured": False,
            "reason": "tariff_not_configured",
            "topology": topology,
            "execute_enabled": False,
            "adaptive_enabled": adaptive_enabled,
            "active_execute_eligible": False,
            "max_boost_c": round(max_boost_c, 1),
            "max_coast_c": round(max_coast_c, 1),
            "min_saving_gbp": round(min_saving_gbp, 2),
            "readiness": readiness,
            "ledger": ledger,
            "strategies": [],
            "why": "Configure your electricity tariff in GridIQ settings to compare heating strategy costs.",
        }

    imp_48, exp_48, cheap_48, tariff_label, dp_rates_spec = _build_hourly_tariff_arrays(
        coordinator, start_hour_dt, offpeak_windows
    )
    if len(imp_48) < 24 or dp_rates_spec is None:
        return {
            "available": False,
            "tariff_configured": True,
            "reason": "rates_unavailable",
            "topology": topology,
            "execute_enabled": execute_enabled,
            "adaptive_enabled": adaptive_enabled,
            "active_execute_eligible": False,
            "max_boost_c": round(max_boost_c, 1),
            "max_coast_c": round(max_coast_c, 1),
            "min_saving_gbp": round(min_saving_gbp, 2),
            "readiness": readiness,
            "ledger": ledger,
            "strategies": [],
            "why": "Waiting for 48-hour tariff rate data before comparing heating strategies.",
        }

    pv_48: list[float] = []
    if topology in ("hp_solar", "hp_solar_battery"):
        pv_t = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
        pv_tm = extract_solcast_hourly(coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True)
        if sum(pv_tm) == 0.0:
            pv_tm = list(pv_t)
        all_pv = pv_t + pv_tm
        midnight = start_hour_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        for h in range(len(rolling)):
            hr_off = int(((start_hour_dt + datetime.timedelta(hours=h)) - midnight).total_seconds() // 3600)
            pv_48.append(float(all_pv[hr_off]) if 0 <= hr_off < len(all_pv) else 0.0)
    else:
        pv_48 = [0.0] * len(rolling)

    dp_ctx: dict[str, Any] | None = None
    if topology in ("hp_solar_battery", "hp_battery"):
        dp_ctx = _build_coupled_dp_kwargs(coordinator, dp_rates_spec, start_hour_dt, master_cache)

    c_wh = max(1000.0, tau * htc)
    candidates_out: list[dict[str, Any]] = []
    raw_by_id: dict[str, dict[str, Any]] = {}

    rolling_p10_std = [
        {**slot, "temp_out": float(slot.get("temp_out") or 10.0) - 2.0}
        for slot in rolling
    ]
    pv_48_p10_std = [round(v * 0.55, 3) for v in pv_48]
    solcast_p10_std = {k: v * 0.55 for k, v in solcast_matrix.items()}
    dp_ctx_p10_std: dict[str, Any] | None = None
    if dp_ctx is not None:
        dp_ctx_p10_std = dict(dp_ctx)
        dp_ctx_p10_std["solar_horizon"] = [round(v * 0.55, 3) for v in dp_ctx["solar_horizon"]]
        dp_ctx_p10_std["base_load_hourly"] = [round(v * 1.12, 3) for v in dp_ctx["base_load_hourly"]]

    for sid in ("current", "flat", "gentle_shift", "deep_shift"):
        targets, modes, boost_used, coast_used = _build_candidate_targets(
            sid,
            rolling,
            imp_48,
            cheap_48,
            t_standard=t_standard,
            t_offpeak=t_offpeak,
            max_boost_c=max_boost_c,
            max_coast_c=max_coast_c,
            offpeak_windows=offpeak_windows,
            solcast_matrix=solcast_matrix,
            gamma=gamma,
        )
        phys = _simulate_candidate_physics(
            rolling,
            targets,
            imp_48,
            live_t_in=live_t_in,
            htc=htc,
            tau=tau,
            gamma=gamma,
            curve=curve,
            summer_cutoff=summer_cutoff,
            room_mod=room_mod,
            hp_max_kw=hp_max_kw,
            min_comp_kw=min_comp_kw,
            standby_kw=standby_kw,
            space_cop_trim=space_cop_trim,
            profile=profile,
            solcast_matrix=solcast_matrix,
            fallback_solar_fn=fallback_solar_fn,
            now_date=now.date(),
            dhw_hour=dhw_hour,
            dhw_elec_kwh=dhw_elec_kwh,
            dhw_day2_elec_kwh=dhw_day2_elec_kwh,
            dhw_dur_mins=dhw_dur_mins,
            penalty_end_dt=(dp_ctx["midnight_today"] + datetime.timedelta(hours=48)) if dp_ctx is not None else None,
        )
        end_temp_aligned = phys["end_temp_c"]
        min_soc_pct: float | None = None
        if dp_ctx is not None:
            dp_end_iso = (dp_ctx["midnight_today"] + datetime.timedelta(hours=47)).isoformat()
            for r_idx, r_slot in enumerate(rolling):
                if str(r_slot["datetime"]) == dp_end_iso and r_idx < len(phys["hourly_temps"]):
                    end_temp_aligned = float(phys["hourly_temps"][r_idx])
                    break
            raw_cost_gbp, min_soc_pct = await coordinator.hass.async_add_executor_job(
                _score_candidate_dp,
                dp_ctx,
                rolling,
                phys["hourly_elec_kwh"],
            )
            scoring_mode = "coupled_battery_dp"
            dp_end_dt = dp_ctx["midnight_today"] + datetime.timedelta(hours=48)
            compared_hours = max(12.0, min(48.0, (dp_end_dt - start_hour_dt).total_seconds() / 3600.0))
        else:
            raw_cost_gbp = _score_candidate_direct(
                phys["hourly_elec_kwh"],
                imp_48,
                exp_48,
                pv_48,
                use_solar_opportunity_cost=(topology == "hp_solar"),
            )
            scoring_mode = "solar_opportunity_cost" if topology == "hp_solar" else "direct_tariff"
            compared_hours = float(max(12, len(rolling)))

        # Side-by-side P10 Cold+Cloudy stress test so users can compare brittleness across all rows
        phys_p10_s = _simulate_candidate_physics(
            rolling_p10_std,
            targets,
            imp_48,
            live_t_in=live_t_in,
            htc=htc,
            tau=tau,
            gamma=gamma * 0.6,
            curve=curve,
            summer_cutoff=summer_cutoff,
            room_mod=room_mod,
            hp_max_kw=hp_max_kw,
            min_comp_kw=min_comp_kw,
            standby_kw=standby_kw,
            space_cop_trim=space_cop_trim,
            profile=profile,
            solcast_matrix=solcast_p10_std,
            fallback_solar_fn=fallback_solar_fn,
            now_date=now.date(),
            dhw_hour=dhw_hour,
            dhw_elec_kwh=dhw_elec_kwh * 1.08,
            dhw_day2_elec_kwh=dhw_day2_elec_kwh * 1.08,
            dhw_dur_mins=dhw_dur_mins,
            penalty_end_dt=(dp_ctx["midnight_today"] + datetime.timedelta(hours=48)) if dp_ctx is not None else None,
        )
        p10_min_soc_s: float | None = None
        if dp_ctx_p10_std is not None:
            p10_cost_s, p10_min_soc_s = await coordinator.hass.async_add_executor_job(
                _score_candidate_dp,
                dp_ctx_p10_std,
                rolling_p10_std,
                phys_p10_s["hourly_elec_kwh"],
            )
        else:
            p10_cost_s = _score_candidate_direct(
                phys_p10_s["hourly_elec_kwh"],
                imp_48,
                exp_48,
                pv_48_p10_std,
                use_solar_opportunity_cost=(topology == "hp_solar"),
            )
        p10_regret_s = round(max(0.0, p10_cost_s - raw_cost_gbp), 2)

        bank_adj_gbp = _compute_thermal_bank_adjustment_gbp(
            t_standard=t_standard,
            end_temp_c=end_temp_aligned,
            c_wh=c_wh,
            avg_cop=phys["avg_cop"],
            imp_48=imp_48,
        )

        net_48h_gbp = round(raw_cost_gbp + bank_adj_gbp + phys["backup_penalty_gbp"], 2)
        within_band = (
            sid in ("current", "flat")
            or (boost_used <= max_boost_c + 1e-6 and coast_used <= max_coast_c + 1e-6)
        )
        row = {
            "id": sid,
            "label": _STRATEGY_LABELS[sid],
            "net_48h_gbp": net_48h_gbp,
            "energy_48h_gbp": round(raw_cost_gbp, 2),
            "thermal_bank_adj_gbp": round(bank_adj_gbp, 2),
            "backup_penalty_gbp": round(phys["backup_penalty_gbp"], 2),
            "hp_kwh_48h": phys["total_elec_kwh"],
            "avg_cop": phys["avg_cop"],
            "min_temp_c": phys["min_temp_c"],
            "max_temp_c": phys["max_temp_c"],
            "end_temp_c": round(end_temp_aligned, 1),
            "compared_hours": round(compared_hours, 1),
            "boost_used_c": boost_used,
            "coast_used_c": coast_used,
            "min_soc_pct": min_soc_pct,
            "p10_regret_gbp": p10_regret_s,
            "p10_min_soc_pct": p10_min_soc_s,
            "within_comfort_band": bool(within_band),
            "active_target_c": round(targets[0], 1) if targets else round(t_standard, 1),
            "active_mode": modes[0] if modes else "Standard Rate",
            "scoring_mode": scoring_mode,
            "dhw_slot_hour": (int(dhw_hour) % 24) if int(dhw_hour) >= 0 else None,
            "hourly_modes": [
                {"datetime": str(rolling[i]["datetime"]), "mode": modes[i], "target_c": round(float(targets[i]), 1)}
                for i in range(min(len(rolling), len(modes)))
            ],
        }
        candidates_out.append(row)
        raw_by_id[sid] = row

    if adaptive_enabled:
        adaptive_row = await _async_run_adaptive_thermal_search(
            coordinator,
            now=now,
            start_hour_dt=start_hour_dt,
            rolling=rolling,
            imp_48=imp_48,
            exp_48=exp_48,
            pv_48=pv_48,
            cheap_48=cheap_48,
            dp_ctx=dp_ctx,
            topology=topology,
            live_t_in=live_t_in,
            t_standard=t_standard,
            max_boost_c=max_boost_c,
            max_coast_c=max_coast_c,
            htc=htc,
            tau=tau,
            gamma=gamma,
            curve=curve,
            summer_cutoff=summer_cutoff,
            room_mod=room_mod,
            hp_max_kw=hp_max_kw,
            min_comp_kw=min_comp_kw,
            standby_kw=standby_kw,
            space_cop_trim=space_cop_trim,
            profile=profile,
            solcast_matrix=solcast_matrix,
            fallback_solar_fn=fallback_solar_fn,
            dhw_hour=dhw_hour,
            dhw_elec_kwh=dhw_elec_kwh,
            dhw_day2_elec_kwh=dhw_day2_elec_kwh,
            dhw_dur_mins=dhw_dur_mins,
            c_wh=c_wh,
            confidence_pct=int(readiness["confidence_pct"]),
            standard_rows=list(candidates_out),
        )
        if adaptive_row is not None:
            candidates_out.append(adaptive_row)
            raw_by_id["adaptive"] = adaptive_row

    day_scale = 24.0 / max(12.0, float(candidates_out[0].get("compared_hours", 48.0) if candidates_out else 48.0))
    cur_cost = raw_by_id["current"]["net_48h_gbp"]
    flat_cost = raw_by_id["flat"]["net_48h_gbp"]
    ref_regret = min(
        float(raw_by_id["current"].get("p10_regret_gbp") or 0.0),
        float(raw_by_id["flat"].get("p10_regret_gbp") or 0.0),
    )
    for row in candidates_out:
        row["delta_vs_current_48h_gbp"] = round(row["net_48h_gbp"] - cur_cost, 2)
        row["saving_vs_current_daily_gbp"] = round((cur_cost - row["net_48h_gbp"]) * day_scale, 2)
        extra_regret = float(row.get("p10_regret_gbp") or 0.0) - ref_regret
        row["p10_extra_vs_ref_gbp"] = round(extra_regret, 2)
        if extra_regret <= 0.15:
            row["robustness"] = "Robust"
        elif extra_regret <= 0.45:
            row["robustness"] = "Moderate"
        else:
            row["robustness"] = "Fragile"

    eligible = [r for r in candidates_out if r["within_comfort_band"]]
    best_eligible = min(eligible, key=lambda r: r["net_48h_gbp"])
    best_overall = min(candidates_out, key=lambda r: r["net_48h_gbp"])

    daily_saving_vs_cur = round((cur_cost - best_eligible["net_48h_gbp"]) * day_scale, 2)
    daily_saving_vs_flat = round((flat_cost - best_eligible["net_48h_gbp"]) * day_scale, 2)

    if best_eligible["id"] == "current" or daily_saving_vs_cur < min_saving_gbp:
        recommended_id = (
            "flat"
            if (flat_cost <= cur_cost + 0.02 and (cur_cost - flat_cost) * day_scale >= min_saving_gbp)
            else "current"
        )
        exec_eligible = False
    else:
        recommended_id = best_eligible["id"]
        exec_eligible = True

    rec_row = raw_by_id[recommended_id]
    if recommended_id == "current":
        if (
            best_overall["id"] != "current"
            and not best_overall["within_comfort_band"]
            and (cur_cost - best_overall["net_48h_gbp"]) * day_scale >= min_saving_gbp
        ):
            why = (
                f"Holding your current schedule within your +{max_boost_c:.1f}/-{max_coast_c:.1f}°C comfort band. "
                f"{best_overall['label']} could save ~£{(cur_cost - best_overall['net_48h_gbp']) * day_scale:.2f}/day if you widen your comfort limit."
            )
        else:
            why = (
                f"Current Schedule stays competitive — best shift saves ~£{max(0.0, daily_saving_vs_cur):.2f}/day "
                f"(below your £{min_saving_gbp:.2f}/day minimum threshold)."
            )
    elif recommended_id == "flat":
        why = (
            f"Flat Steady ({t_standard:.1f}°C) saves ~£{max(0.0, (cur_cost - flat_cost) * day_scale):.2f}/day over your current schedule "
            "by avoiding higher-flow COP loss and extra heat loss."
        )
    else:
        batt_note = (
            f" (battery floor {rec_row['min_soc_pct']:.0f}% SoC)"
            if rec_row["min_soc_pct"] is not None
            else ""
        )
        why = (
            f"{rec_row['label']} saves ~£{daily_saving_vs_cur:.2f}/day vs. Current "
            f"(~£{max(0.0, daily_saving_vs_flat):.2f}/day vs. Flat Steady){batt_note} "
            f"within your +{max_boost_c:.1f}/-{max_coast_c:.1f}°C comfort band."
        )

    today_str = now.strftime("%Y-%m-%d")
    coordinator.storage.record_coupled_thermal_day(
        today_str,
        {
            "recommended_id": recommended_id,
            "recommended_label": rec_row["label"],
            "daily_saving_gbp": max(0.0, round(daily_saving_vs_cur, 2)),
            "topology": topology,
            "confidence_pct": readiness["confidence_pct"],
        },
    )
    await coordinator.storage.async_save()
    ledger = coordinator.storage.get_coupled_thermal_ledger()

    return {
        "available": True,
        "tariff_configured": True,
        "tariff_label": tariff_label,
        "topology": topology,
        "scoring_mode": rec_row["scoring_mode"],
        "execute_enabled": execute_enabled,
        "adaptive_enabled": adaptive_enabled,
        "active_execute_eligible": bool(exec_eligible),
        "recommended_hourly_modes": rec_row.get("hourly_modes") or [],
        "recommended_dhw_hour": rec_row.get("dhw_slot_hour") if rec_row.get("dhw_slot_hour") is not None else (int(dhw_hour) % 24 if int(dhw_hour) >= 0 else None),
        "t_standard": round(t_standard, 1),
        "recommended_id": recommended_id,
        "recommended_label": rec_row["label"],
        "best_overall_id": best_overall["id"],
        "daily_saving_gbp": max(0.0, round(daily_saving_vs_cur, 2)),
        "active_target_c": rec_row["active_target_c"],
        "active_mode": rec_row["active_mode"],
        "max_boost_c": round(max_boost_c, 1),
        "max_coast_c": round(max_coast_c, 1),
        "min_saving_gbp": round(min_saving_gbp, 2),
        "readiness": readiness,
        "ledger": ledger,
        "why": why,
        "strategies": candidates_out,
    }
