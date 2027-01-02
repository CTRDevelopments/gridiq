"""48-hour unified multi-tariff dynamic programming simulator (executor-offloaded)."""

from __future__ import annotations

import datetime
from functools import partial
import logging
import math
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.base_tariff import ResolvedTariffRates
from ..adapters.tariffs.catalog import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    DEFAULT_COMPARE_TARIFF_PAIRINGS,
    TARIFF_PAIRING_MAP,
    get_pairing,
)
from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_BATTERY_SOC,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_SMART_SLOT_SENSOR,
    CONF_OUTDOOR_TEMP,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_WEATHER_ENTITY,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    HIGH_SOC_DWELL_CAP_PCT,
    CONF_PV_COUPLING,
    CONF_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_PV_COUPLING,
    PV_COUPLING_DC,
    DEFAULT_OFFPEAK_FINISH_BUFFER_MIN,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_SOLAR_FORECAST_ESTIMATE,
)
from .battery_learner import (
    SOC_BUCKETS,
    build_effective_rate_grid,
    estimate_tapered_charge_hours,
    get_battery_temp_c,
    get_effective_battery_params,
    get_effective_split_efficiencies,
    interpolate_grid_kw,
    project_battery_temp_horizon,
)
from .billing import _trapezoid_split_kwh, empty_slot_actuals
from .flexibility import (
    get_effective_flexibility_events,
    get_flexibility_payload,
    resolve_session_import_cap_kwh,
)
from .load_forecaster import build_load_forecast_horizon
from .helpers import (
    get_supplier_smart_slots,
    extract_free_energy_sessions,
    extract_solcast_hourly,
    parse_local_naive,
    resolve_offpeak_charge_mode,
    resolve_risk_scenario_weights,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)
FREE_ENERGY_SAFETY_MARGIN = 0.97
SOLAR_BALANCE_SKIP_DAYS = 6.0
# Convex I^2R thermal/conversion smoothing penalty (p/kWh at max export power).
# Spreads flat-tariff export gently across hours while yielding to >=0.25p/kWh Agile spikes.
EXPORT_QUADRATIC_LOSS_MAX_P_PER_KWH = 0.25

SPIKE_REPLAY_EXPORT_PRESET: dict[str, float] = {
    "06:30": 31.97, "07:00": 23.35, "07:30": 35.28, "08:00": 31.99,
    "08:30": 33.98, "09:00": 34.22, "09:30": 33.16, "10:00": 33.04,
    "10:30": 32.92, "11:00": 31.91, "11:30": 32.86, "12:00": 33.67,
    "12:30": 35.28, "13:00": 41.83, "13:30": 42.53, "14:00": 42.78,
    "14:30": 42.10, "15:00": 41.39, "15:30": 50.79, "16:00": 58.75,
    "16:30": 66.64, "17:00": 67.59, "17:30": 66.83, "18:00": 66.32,
    "18:30": 60.25, "19:00": 43.93, "19:30": 37.03, "20:00": 32.85,
    "20:30": 27.85, "21:00": 30.60, "21:30": 25.03, "22:00": 23.62,
    "22:30": 22.12,
}


def _get_entity_id_safe(coordinator: GridIQCoordinator, key: str) -> str | None:
    """Resolve configured entity_id from coordinator helper or config entry."""
    if hasattr(coordinator, "get_entity_id"):
        eid = coordinator.get_entity_id(key)
        if eid:
            return eid
    if hasattr(coordinator, "entry"):
        return coordinator.entry.options.get(key) or coordinator.entry.data.get(key)
    return None


def _get_unit_scale(coordinator: GridIQCoordinator, entity_id: str, is_power: bool) -> float:
    """Return multiplier converting entity raw unit to kWh (energy) or kW (power)."""
    st = coordinator.hass.states.get(entity_id)
    if not st:
        return 1.0
    unit = str(st.attributes.get("unit_of_measurement", "")).strip().lower()
    if is_power:
        if unit == "w":
            return 0.001
        if unit == "mw":
            return 1000.0
        return 1.0
    if unit == "wh":
        return 0.001
    if unit == "mwh":
        return 1000.0
    return 1.0


def _resolve_active_and_compare_pairings(
    coordinator: GridIQCoordinator,
) -> tuple[str, list[str]]:
    """Return (active_pairing_id, ordered_unique_pairing_ids) from config + legacy strategy."""
    cfg = coordinator.config
    raw_active = str(cfg.get("active_tariff_pairing") or "").strip()

    if not raw_active or raw_active not in TARIFF_PAIRING_MAP:
        strat = str(coordinator.controls.get("tariff_strategy", ""))
        if strat in TARIFF_PAIRING_MAP:
            raw_active = strat
        else:
            by_label = next(
                (pid for pid, p in TARIFF_PAIRING_MAP.items() if p.label == strat),
                None,
            )
            if by_label:
                raw_active = by_label
            elif "Pure Agile" in strat or "Agile Import" in strat:
                raw_active = "octopus_agile__agile_out"
            elif "Agile" in strat:
                raw_active = "octopus_iog__agile_out"
            elif "Outgoing" in strat:
                raw_active = "octopus_iog__outgoing_fixed"
            else:
                raw_active = DEFAULT_ACTIVE_TARIFF_PAIRING

    active_id = get_pairing(raw_active).pairing_id

    raw_compare = cfg.get("compare_tariff_pairings")
    if isinstance(raw_compare, (list, tuple)) and raw_compare:
        compare_ids = [
            str(pid) for pid in raw_compare if str(pid) in TARIFF_PAIRING_MAP
        ]
    else:
        compare_ids = list(DEFAULT_COMPARE_TARIFF_PAIRINGS)

    ordered: list[str] = [active_id]
    for pid in compare_ids:
        if pid not in ordered:
            ordered.append(pid)

    return active_id, ordered[:8]


def _extract_intelligent_dispatch_horizon(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    clock_slot: int,
    *,
    slot_minutes: int = 30,
) -> list[bool]:
    """Identify slots overlapping supplier smart dispatch windows (30-min UK or 15-min EU)."""
    sm = 15 if int(slot_minutes) == 15 else 30
    num_slots = (1440 // sm) * 2
    horizon = [False] * num_slots
    intel_eid = _get_entity_id_safe(coordinator, CONF_SMART_SLOT_SENSOR)
    if not intel_eid:
        return horizon

    st = coordinator.hass.states.get(intel_eid)
    if not st:
        return horizon

    _, smart_active, planned_smart, completed_slots, _ = get_supplier_smart_slots(coordinator)
    if smart_active and 0 <= clock_slot < num_slots:
        horizon[clock_slot] = True

    windows: list[tuple[datetime.datetime, datetime.datetime]] = []
    for item in (*planned_smart, *completed_slots):
        s_dt = parse_local_naive(item.get("start") or item.get("valid_from"))
        e_dt = parse_local_naive(item.get("end") or item.get("valid_to"))
        if s_dt and e_dt and e_dt > s_dt:
            windows.append((s_dt, e_dt))

    if windows:
        for idx in range(num_slots):
            slot_start = start_sim_dt + datetime.timedelta(minutes=sm * idx)
            slot_end = slot_start + datetime.timedelta(minutes=sm)
            for w_start, w_end in windows:
                ov_start = max(slot_start, w_start)
                ov_end = min(slot_end, w_end)
                if (ov_end - ov_start).total_seconds() >= 300.0:
                    horizon[idx] = True
                    break

    return horizon


async def _async_save_midnight_soc(
    coordinator: GridIQCoordinator, today_key: str, soc_pct: float
) -> None:
    """Persist today's 00:00 starting SoC in coordinator storage."""
    coordinator.storage.data["daily_midnight_soc"] = {
        "date": today_key,
        "soc_pct": round(soc_pct, 2),
    }
    save_fn = getattr(coordinator.storage, "async_save", None)
    if callable(save_fn):
        try:
            res = save_fn()
            if hasattr(res, "__await__"):
                await res
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not persist daily_midnight_soc: %s", err)


async def _async_resolve_midnight_soc_pct(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    live_start_pct: float,
    floor_pct: float,
    is_clock_midnight: bool,
) -> float:
    """Resolve today's true 00:00 battery SoC (%) via storage or HA Recorder."""
    today_key = start_sim_dt.strftime("%Y-%m-%d")

    if is_clock_midnight:
        await _async_save_midnight_soc(coordinator, today_key, live_start_pct)
        return live_start_pct

    cached = coordinator.storage.data.get("daily_midnight_soc")
    if isinstance(cached, dict) and cached.get("date") == today_key:
        val = cached.get("soc_pct")
        if val is not None:
            try:
                return max(0.0, min(100.0, float(val)))
            except (TypeError, ValueError):
                pass

    soc_entity_id = _get_entity_id_safe(coordinator, CONF_BATTERY_SOC)
    if soc_entity_id:
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.history import (
                state_changes_during_period,
            )

            start_utc = dt_util.as_utc(dt_util.start_of_local_day())
            end_utc = start_utc + datetime.timedelta(minutes=15)

            hist = await get_instance(coordinator.hass).async_add_executor_job(
                partial(
                    state_changes_during_period,
                    coordinator.hass,
                    start_utc,
                    end_time=end_utc,
                    entity_id=soc_entity_id,
                    no_attributes=True,
                    descending=False,
                    limit=1,
                    include_start_time_state=True,
                )
            )
            states = hist.get(soc_entity_id) if isinstance(hist, dict) else None
            if states:
                for st in states:
                    if st.state not in ("unknown", "unavailable", ""):
                        pct = max(0.0, min(100.0, float(st.state)))
                        await _async_save_midnight_soc(coordinator, today_key, pct)
                        return pct
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not fetch midnight SoC from recorder: %s", err)

    return floor_pct


def _extract_numeric_samples(
    states: list[Any] | None, scale: float = 1.0
) -> list[tuple[float, float]]:
    """Convert Recorder State objects to sorted (epoch_sec, float_val) tuples."""
    if not states:
        return []
    out: list[tuple[float, float]] = []
    for st in states:
        raw = getattr(st, "state", None)
        if raw in (None, "unknown", "unavailable", ""):
            continue
        try:
            val = float(raw) * scale
        except (TypeError, ValueError):
            continue
        ts = st.last_updated.timestamp()
        out.append((ts, val))
    out.sort(key=lambda item: item[0])
    return out


def _extract_bool_on_by_slot(
    states: list[Any] | None, boundary_ts: list[float]
) -> list[bool]:
    """Return True per 30-min slot where a binary_sensor was 'on' for >= 60s."""
    num_slots = max(0, len(boundary_ts) - 1)
    out = [False] * num_slots
    if not states or num_slots == 0:
        return out

    samples: list[tuple[float, bool]] = []
    for st in states:
        raw = str(getattr(st, "state", "")).strip().lower()
        if raw in ("unknown", "unavailable", ""):
            continue
        samples.append((st.last_updated.timestamp(), raw == "on"))
    samples.sort(key=lambda item: item[0])
    if not samples:
        return out

    idx = 0
    n = len(samples)
    prev_on = False
    while idx < n and samples[idx][0] <= boundary_ts[0]:
        prev_on = samples[idx][1]
        idx += 1

    for s_i in range(num_slots):
        t0 = boundary_ts[s_i]
        t1 = boundary_ts[s_i + 1]
        seg_ts = t0
        cur_on = prev_on
        on_sec = 0.0

        while idx < n and samples[idx][0] <= t1:
            curr_ts, curr_state = samples[idx]
            if cur_on and curr_ts > seg_ts:
                on_sec += curr_ts - seg_ts
            seg_ts = curr_ts
            cur_on = curr_state
            prev_on = curr_state
            idx += 1

        if cur_on and t1 > seg_ts:
            on_sec += t1 - seg_ts

        out[s_i] = on_sec >= 60.0
    return out


def _sample_at_boundaries(
    samples: list[tuple[float, float]], boundary_ts: list[float]
) -> list[float | None]:
    """Return last known numeric value at or before each boundary timestamp."""
    out: list[float | None] = [None] * len(boundary_ts)
    if not samples:
        return out
    idx = 0
    n = len(samples)
    last_val: float | None = None
    for b_i, ts in enumerate(boundary_ts):
        while idx < n and samples[idx][0] <= ts:
            last_val = samples[idx][1]
            idx += 1
        out[b_i] = last_val
    return out


def _integrate_meter_by_slot(
    samples: list[tuple[float, float]], boundary_ts: list[float]
) -> list[float]:
    """Compute positive kWh deltas per 30-min slot from a cumulative daily meter."""
    num_slots = max(0, len(boundary_ts) - 1)
    slot_kwh = [0.0] * num_slots
    if not samples or num_slots == 0:
        return slot_kwh

    idx = 0
    n = len(samples)
    v_prev: float | None = None
    while idx < n and samples[idx][0] <= boundary_ts[0]:
        v_prev = samples[idx][1]
        idx += 1

    for s_i in range(num_slots):
        end_ts = boundary_ts[s_i + 1]
        acc = 0.0
        while idx < n and samples[idx][0] <= end_ts:
            curr = samples[idx][1]
            if v_prev is not None:
                if curr > v_prev:
                    delta = curr - v_prev
                    if delta < 15.0:
                        acc += delta
                elif curr < v_prev and 0.0 < curr <= 1.0:
                    acc += curr
            v_prev = curr
            idx += 1
        slot_kwh[s_i] = round(acc, 5)
    return slot_kwh


def _integrate_power_by_slot(
    samples: list[tuple[float, float]], boundary_ts: list[float]
) -> tuple[list[float], list[float]]:
    """Trapezoidally integrate grid power (kW, +imp / -exp) into per-slot kWh."""
    num_slots = max(0, len(boundary_ts) - 1)
    imp_slots = [0.0] * num_slots
    exp_slots = [0.0] * num_slots
    if not samples or num_slots == 0:
        return imp_slots, exp_slots

    idx = 0
    n = len(samples)
    prev_kw: float | None = None
    while idx < n and samples[idx][0] <= boundary_ts[0]:
        prev_kw = samples[idx][1]
        idx += 1

    for s_i in range(num_slots):
        t0 = boundary_ts[s_i]
        t1 = boundary_ts[s_i + 1]
        imp_acc = 0.0
        exp_acc = 0.0
        seg_ts = t0
        seg_kw = prev_kw

        while idx < n and samples[idx][0] <= t1:
            curr_ts, curr_kw = samples[idx]
            if seg_kw is not None and curr_ts > seg_ts:
                dt_hrs = (curr_ts - seg_ts) / 3600.0
                if 0.0 < dt_hrs <= 0.5:
                    di, de = _trapezoid_split_kwh(seg_kw, curr_kw, dt_hrs)
                    imp_acc += di
                    exp_acc += de
            seg_ts = curr_ts
            seg_kw = curr_kw
            prev_kw = curr_kw
            idx += 1

        if seg_kw is not None and t1 > seg_ts:
            dt_hrs = (t1 - seg_ts) / 3600.0
            if 0.0 < dt_hrs <= 0.5:
                di, de = _trapezoid_split_kwh(seg_kw, seg_kw, dt_hrs)
                imp_acc += di
                exp_acc += de

        imp_slots[s_i] = round(imp_acc, 5)
        exp_slots[s_i] = round(exp_acc, 5)
    return imp_slots, exp_slots


async def _async_resolve_today_slot_actuals(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    t_now: int,
    active_rates: ResolvedTariffRates,
    free_session_horizon: list[bool],
    intelligent_slot_horizon: list[bool],
) -> list[dict[str, Any]]:
    """Return 48-slot today actuals, backfilling any missing completed slots from Recorder."""
    today_key = start_sim_dt.strftime("%Y-%m-%d")
    billing = coordinator.storage.data.get("daily_billing")
    if (
        isinstance(billing, dict)
        and billing.get("date") == today_key
        and isinstance(billing.get("slot_actuals"), list)
        and len(billing["slot_actuals"]) == 48
    ):
        slots = [dict(rec) for rec in billing["slot_actuals"]]
    else:
        slots = empty_slot_actuals()

    if t_now <= 0:
        return slots

    completed_count = min(48, t_now)
    needs_backfill = any(
        (not slots[i].get("has_data")) or (slots[i].get("start_soc") is None)
        for i in range(completed_count)
    )
    if not needs_backfill:
        return slots

    imp_eid = _get_entity_id_safe(coordinator, CONF_GRID_IMPORT_DAILY)
    exp_eid = _get_entity_id_safe(coordinator, CONF_GRID_EXPORT_DAILY)
    pwr_eid = None if getattr(coordinator, "is_three_phase", False) else _get_entity_id_safe(coordinator, CONF_GRID_POWER)
    soc_eid = _get_entity_id_safe(coordinator, CONF_BATTERY_SOC)
    intel_eid = _get_entity_id_safe(coordinator, CONF_SMART_SLOT_SENSOR)

    query_eids: list[str] = []
    if imp_eid:
        query_eids.append(imp_eid)
    if exp_eid:
        query_eids.append(exp_eid)
    if (not imp_eid or not exp_eid) and pwr_eid:
        query_eids.append(pwr_eid)
    if soc_eid:
        query_eids.append(soc_eid)
    if intel_eid:
        query_eids.append(intel_eid)

    if not query_eids:
        return slots

    imp_scale = _get_unit_scale(coordinator, imp_eid, is_power=False) if imp_eid else 1.0
    exp_scale = _get_unit_scale(coordinator, exp_eid, is_power=False) if exp_eid else 1.0
    pwr_scale = _get_unit_scale(coordinator, pwr_eid, is_power=True) if pwr_eid else 1.0

    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.history import (
            state_changes_during_period,
        )

        start_utc = dt_util.as_utc(dt_util.start_of_local_day())
        end_utc = dt_util.utcnow()

        def _fetch_all_history() -> dict[str, list[Any]]:
            results: dict[str, list[Any]] = {}
            for eid in query_eids:
                hist = state_changes_during_period(
                    coordinator.hass,
                    start_utc,
                    end_time=end_utc,
                    entity_id=eid,
                    no_attributes=True,
                    descending=False,
                    include_start_time_state=True,
                )
                if isinstance(hist, dict) and eid in hist:
                    results[eid] = hist[eid]
            return results

        hist_map = await get_instance(coordinator.hass).async_add_executor_job(
            _fetch_all_history
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not backfill half-hour slot actuals from recorder: %s", err)
        return slots

    boundary_ts = [
        (start_utc + datetime.timedelta(minutes=30 * i)).timestamp()
        for i in range(completed_count + 1)
    ]

    soc_samples = _extract_numeric_samples(hist_map.get(soc_eid), 1.0) if soc_eid else []
    soc_at = _sample_at_boundaries(soc_samples, boundary_ts)
    intel_by_slot = (
        _extract_bool_on_by_slot(hist_map.get(intel_eid), boundary_ts)
        if intel_eid
        else [False] * completed_count
    )

    imp_samples = _extract_numeric_samples(hist_map.get(imp_eid), imp_scale) if imp_eid else []
    exp_samples = _extract_numeric_samples(hist_map.get(exp_eid), exp_scale) if exp_eid else []
    pwr_samples = _extract_numeric_samples(hist_map.get(pwr_eid), pwr_scale) if pwr_eid else []

    meter_imp = _integrate_meter_by_slot(imp_samples, boundary_ts) if imp_samples else None
    meter_exp = _integrate_meter_by_slot(exp_samples, boundary_ts) if exp_samples else None
    pwr_imp, pwr_exp = (
        _integrate_power_by_slot(pwr_samples, boundary_ts)
        if pwr_samples and (meter_imp is None or meter_exp is None)
        else (None, None)
    )

    imp_kwh_by_slot = meter_imp if meter_imp is not None else pwr_imp
    exp_kwh_by_slot = meter_exp if meter_exp is not None else pwr_exp

    offpeak_rate_p = min(active_rates.import_p[:48]) if active_rates.import_p else 7.0
    backfilled_any = False
    for i in range(completed_count):
        rec = slots[i]
        if rec.get("start_soc") is None and soc_at[i] is not None:
            rec["start_soc"] = round(max(0.0, min(100.0, float(soc_at[i]))), 1)
            backfilled_any = True
        if rec.get("end_soc") is None and soc_at[i + 1] is not None:
            rec["end_soc"] = round(max(0.0, min(100.0, float(soc_at[i + 1]))), 1)
            backfilled_any = True

        if not rec.get("has_data") and (
            imp_kwh_by_slot is not None or exp_kwh_by_slot is not None
        ):
            is_free = free_session_horizon[i]
            is_op = active_rates.offpeak_mask[i]
            is_intel = (
                active_rates.supports_smart_slots
                and (not is_op)
                and (not is_free)
                and (intelligent_slot_horizon[i] or intel_by_slot[i])
            )
            if is_free:
                imp_p, imp_mode = 0.0, "Free Energy"
            elif is_intel:
                imp_p, imp_mode = offpeak_rate_p, "Intelligent Smart Slot"
            elif is_op:
                imp_p, imp_mode = active_rates.import_p[i], "Scheduled Off-Peak"
            else:
                imp_p = active_rates.import_p[i]
                imp_mode = "Agile Import" if active_rates.import_is_dynamic else "Peak"

            exp_p = active_rates.export_p[i]
            ikwh = float(imp_kwh_by_slot[i]) if imp_kwh_by_slot is not None else 0.0
            ekwh = float(exp_kwh_by_slot[i]) if exp_kwh_by_slot is not None else 0.0

            rec["import_kwh"] = round(ikwh, 5)
            rec["export_kwh"] = round(ekwh, 5)
            rec["import_gbp"] = round(ikwh * (imp_p / 100.0), 6)
            rec["export_gbp"] = round(ekwh * (exp_p / 100.0), 6)
            rec["import_mode"] = imp_mode
            rec["import_rate_p"] = round(imp_p, 2)
            rec["has_data"] = True
            backfilled_any = True

    if backfilled_any and isinstance(billing, dict) and billing.get("date") == today_key:
        billing["slot_actuals"] = [dict(rec) for rec in slots]
        save_fn = getattr(coordinator.storage, "async_save", None)
        if callable(save_fn):
            try:
                res = save_fn()
                if hasattr(res, "__await__"):
                    await res
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not persist backfilled slot_actuals: %s", err)

    return slots


def _is_solar_balanced_recently(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> bool:
    """Return True if battery naturally reached >=99.5% SoC within the past 6 days."""
    raw = coordinator.storage.data.get("last_full_soc_ts")
    if not raw:
        return False
    dt_obj = parse_local_naive(raw)
    if dt_obj is None:
        return False
    return (now - dt_obj).total_seconds() <= (SOLAR_BALANCE_SKIP_DAYS * 86400.0)



async def _async_build_outdoor_temp_horizon(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    *,
    slot_minutes: int = 30,
) -> list[float] | None:
    """Build 96 half-hour outdoor temperatures (°C) from weather forecast or live sensor."""
    live_out = coordinator.get_float_or_none(CONF_OUTDOOR_TEMP)
    weather_eid = coordinator.get_entity_id(CONF_WEATHER_ENTITY)
    if live_out is None and weather_eid:
        st = coordinator.hass.states.get(weather_eid)
        if st is not None and st.attributes.get("temperature") is not None:
            try:
                live_out = float(st.attributes["temperature"])
            except (ValueError, TypeError):
                live_out = None

    hourly_map: dict[datetime.datetime, float] = {}
    if weather_eid and coordinator.hass.services.has_service("weather", "get_forecasts"):
        try:
            resp = await coordinator.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weather_eid, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
            fc_list = (resp or {}).get(weather_eid, {}).get("forecast", [])
            for item in fc_list:
                if not isinstance(item, dict):
                    continue
                dt_obj = parse_local_naive(item.get("datetime"))
                raw_t = item.get("temperature")
                if dt_obj is not None and raw_t is not None:
                    try:
                        hourly_map[dt_obj.replace(minute=0, second=0, microsecond=0)] = float(raw_t)
                    except (ValueError, TypeError):
                        continue
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GridIQ battery thermal forecast skipped weather call: %s", err)

    if not hourly_map and live_out is None:
        return None

    fallback_t = (
        float(live_out)
        if live_out is not None
        else next(iter(hourly_map.values()))
    )
    horizon: list[float] = []
    last_t = fallback_t
    sm = 15 if int(slot_minutes) == 15 else 30
    num_slots = (1440 // sm) * 2
    for slot in range(num_slots):
        slot_hr = (start_sim_dt + datetime.timedelta(minutes=sm * slot)).replace(
            minute=0, second=0, microsecond=0
        )
        if slot_hr in hourly_map:
            last_t = hourly_map[slot_hr]
        horizon.append(round(last_t, 1))
    return horizon


def _solve_single_pairing_dp(
    rates_spec: dict[str, Any],
    *,
    start_sim_dt: datetime.datetime,
    midnight_start_kwh: float,
    live_start_kwh: float,
    battery_capacity_kwh: float,
    floor_kwh: float,
    max_grid_charge_kwh: float,
    max_charge_rate_kw: float,
    max_export_rate_kw: float,
    efficiency_loss: float,
    arbitrage_margin_pct: float,
    wear_cost_p: float,
    gentle_offpeak_enabled: bool,
    offpeak_hold_hours: float,
    peak_arbitrage_enabled: bool,
    weekly_balance_needed: bool,
    load_horizon: list[float],
    solar_horizon: list[float],
    free_session_horizon: list[bool],
    free_overlap_hrs_horizon: list[float],
    free_cap_import_kwh_horizon: list[float],
    intelligent_slot_horizon: list[bool],
    t_now: int,
    t_now_rem_hrs: float,
    is_active_pairing: bool,
    actual_spend_today_gbp: float,
    actual_rebate_today_gbp: float,
    actual_slots: list[dict[str, Any]],
    charge_grid_6x7: list[list[float]] | None = None,
    discharge_grid_6x7: list[list[float]] | None = None,
    batt_temp_horizon: list[float] | None = None,
    inverter_eff: float | None = None,
    battery_dc_rte: float | None = None,
    flex_export_bonus_p_horizon: list[float] | None = None,
    flex_power_up_mask: list[bool] | None = None,
    flex_power_down_mask: list[bool] | None = None,
    flex_vpp_yield_mask: list[bool] | None = None,
    flex_event_labels: list[str] | None = None,
    high_soc_dwell_penalty_p: float = 0.0,
    offpeak_charge_mode: str | None = None,
    dc_coupled_solar_clipping: bool = False,
    ac_export_cap_kw: float | None = None,
    neg_export_curtail_enabled: bool = False,
    neg_export_curtail_threshold_p: float = 0.0,
    slot_minutes: int | None = None,
    capacity_ceiling_kw: float = 0.0,
    capacity_rate_minor_per_kw: float = 0.0,
    capacity_night_weight: float = 1.0,
    capacity_top_n: int = 1,
    solar_horizon_p10: list[float] | None = None,
    solar_horizon_p90: list[float] | None = None,
    load_horizon_p10: list[float] | None = None,
    stochastic_weights: tuple[float, float, float] | None = None,
    inverter_ac_cap_kw: float | None = None,
) -> dict[str, Any]:
    """Run unified 48h backwards-induction DP (96x30m for UK or 192x15m for EU 15-min markets)."""
    import_p: list[float] = list(rates_spec["import_p"])
    base_export_p: list[float] = list(rates_spec["export_p"])
    sm = int(slot_minutes if slot_minutes is not None else rates_spec.get("slot_minutes") or (15 if len(import_p) >= 144 else 30))
    sm = 15 if sm <= 15 else 30
    slots_per_day = 1440 // sm
    num_slots = slots_per_day * 2
    base_slot_hrs = sm / 60.0
    slots_per_hr = 60 // sm

    flex_bonus_p: list[float] = (
        [max(0.0, float(x)) for x in flex_export_bonus_p_horizon[:num_slots]]
        if isinstance(flex_export_bonus_p_horizon, list) and len(flex_export_bonus_p_horizon) >= num_slots
        else [0.0] * num_slots
    )
    flex_up_mask: list[bool] = (
        [bool(x) for x in flex_power_up_mask[:num_slots]]
        if isinstance(flex_power_up_mask, list) and len(flex_power_up_mask) >= num_slots
        else [False] * num_slots
    )
    flex_down_mask: list[bool] = (
        [bool(x) for x in flex_power_down_mask[:num_slots]]
        if isinstance(flex_power_down_mask, list) and len(flex_power_down_mask) >= num_slots
        else [False] * num_slots
    )
    flex_yield_mask: list[bool] = (
        [bool(x) for x in flex_vpp_yield_mask[:num_slots]]
        if isinstance(flex_vpp_yield_mask, list) and len(flex_vpp_yield_mask) >= num_slots
        else [False] * num_slots
    )
    flex_labels: list[str] = (
        [str(x or "") for x in flex_event_labels[:num_slots]]
        if isinstance(flex_event_labels, list) and len(flex_event_labels) >= num_slots
        else [""] * num_slots
    )
    export_p: list[float] = [base_export_p[i] + flex_bonus_p[i] for i in range(num_slots)]
    offpeak_mask: list[bool] = list(rates_spec["offpeak_mask"])
    confirmed_imp: list[bool] = list(rates_spec["confirmed_import_mask"])
    confirmed_exp: list[bool] = list(rates_spec["confirmed_export_mask"])
    standing_charge_p = float(rates_spec["standing_charge_p"])
    supports_smart_slots = bool(rates_spec["supports_smart_slots"])
    import_is_dynamic = bool(rates_spec["import_is_dynamic"])
    export_is_dynamic = bool(rates_spec["export_is_dynamic"])

    snap_live = is_active_pairing and t_now > 0
    actual_usable = len(actual_slots) == slots_per_day
    actual_slots_count = (
        sum(1 for i in range(min(slots_per_day, t_now)) if actual_slots[i].get("has_data"))
        if (snap_live and actual_usable)
        else 0
    )
    has_complete_slot_actuals = snap_live and actual_usable and (actual_slots_count == min(slots_per_day, t_now))
    has_actual_billing = (actual_spend_today_gbp > 0.0) or (actual_rebate_today_gbp > 0.0)
    actual_net_spend_pence = (actual_spend_today_gbp - actual_rebate_today_gbp) * 100.0

    sorted_imp = sorted(import_p[:slots_per_day]) if len(import_p) >= slots_per_day else sorted(import_p)
    q25_imp_p = sorted_imp[max(0, int(len(sorted_imp) * 0.25) - 1)] if sorted_imp else 10.0
    min_imp_p = sorted_imp[0] if sorted_imp else 7.0
    max_imp_p = sorted_imp[-1] if sorted_imp else 28.0

    op_imp_rates = [import_p[i] for i in range(slots_per_day) if offpeak_mask[i]]
    if (not import_is_dynamic) and op_imp_rates:
        cheap_ref_imp_p = sum(op_imp_rates) / len(op_imp_rates)
    else:
        cheap_ref_imp_p = q25_imp_p

    # Apply smart slots ONLY to pairings whose import tariff supports supplier smart slots
    intel_mask = [
        bool(
            supports_smart_slots
            and intelligent_slot_horizon[i]
            and (not offpeak_mask[i])
            and (not free_session_horizon[i])
        )
        for i in range(num_slots)
    ]

    eff_import_p: list[float] = [
        0.0
        if free_session_horizon[i]
        else (min_imp_p if intel_mask[i] else import_p[i])
        for i in range(num_slots)
    ]

    eff_op_mode = (
        str(offpeak_charge_mode).strip().lower()
        if offpeak_charge_mode
        else ("gentle" if gentle_offpeak_enabled else "full")
    )
    if eff_op_mode not in ("gentle", "jit", "full"):
        eff_op_mode = "gentle" if gentle_offpeak_enabled else "full"
    hold_slots_cfg = max(0, int(round(offpeak_hold_hours * slots_per_hr)))
    min_bal_block_slots = max(3, int(round(1.5 * slots_per_hr)))
    min_hold_block_slots = max(6, int(round(3.0 * slots_per_hr)))

    balance_slots = [False] * num_slots
    balance_target_slot = -1
    if weekly_balance_needed:
        for day_idx in (0, 1):
            day_dt = start_sim_dt + datetime.timedelta(days=day_idx)
            if day_dt.weekday() != 6:
                continue
            d_start = day_idx * slots_per_day
            d_end = d_start + slots_per_day
            min_allowed = t_now if (snap_live and day_idx == 0) else d_start
            if min_allowed >= d_end:
                continue

            if not import_is_dynamic:
                runs: list[list[int]] = []
                cur_run: list[int] = []
                for s in range(min_allowed, d_end):
                    if offpeak_mask[s]:
                        cur_run.append(s)
                    elif cur_run:
                        runs.append(cur_run)
                        cur_run = []
                if cur_run:
                    runs.append(cur_run)

                chosen_run = next((r for r in runs if len(r) >= min_bal_block_slots), None)
                if chosen_run:
                    for s in chosen_run:
                        balance_slots[s] = True
                    if hold_slots_cfg > 0 and len(chosen_run) >= min_hold_block_slots:
                        balance_target_slot = chosen_run[-1 - hold_slots_cfg]
                    else:
                        balance_target_slot = chosen_run[-1]
            else:
                pre_peak_end = min(d_end, d_start + (18 * slots_per_hr))
                if min_allowed < pre_peak_end:
                    cheap_ranked = sorted(
                        range(min_allowed, pre_peak_end), key=lambda s: eff_import_p[s]
                    )[: 3 * slots_per_hr]
                    if cheap_ranked:
                        for s in cheap_ranked:
                            balance_slots[s] = True
                        balance_target_slot = max(cheap_ranked)
            break

    if sm == 15:
        state_step = max(0.10, min(0.25, battery_capacity_kwh / 80.0))
    else:
        state_step = max(0.2, battery_capacity_kwh / 50.0)
    num_states = int(round(battery_capacity_kwh / state_step)) + 1
    eff_temp_horizon = (
        list(batt_temp_horizon[:num_slots])
        if batt_temp_horizon and len(batt_temp_horizon) >= num_slots
        else [20.0] * num_slots
    )
    state_soc_pcts = [
        min(100.0, ((s_i * state_step) / max(0.1, battery_capacity_kwh)) * 100.0)
        for s_i in range(num_states)
    ]
    if charge_grid_6x7 is not None:
        slot_state_max_chg = [
            [
                interpolate_grid_kw(
                    charge_grid_6x7, state_soc_pcts[s_i], eff_temp_horizon[t_i], max_charge_rate_kw
                )
                for s_i in range(num_states)
            ]
            for t_i in range(num_slots)
        ]
    else:
        slot_state_max_chg = [[max_charge_rate_kw] * num_states for _ in range(num_slots)]
    if discharge_grid_6x7 is not None:
        slot_state_max_exp = [
            [
                interpolate_grid_kw(
                    discharge_grid_6x7, state_soc_pcts[s_i], eff_temp_horizon[t_i], max_export_rate_kw
                )
                for s_i in range(num_states)
            ]
            for t_i in range(num_slots)
        ]
    else:
        slot_state_max_exp = [[max_export_rate_kw] * num_states for _ in range(num_slots)]

    chg_actions = sorted(
        {
            round(-max_charge_rate_kw * frac, 2)
            for frac in (0.25, 0.5, 0.75, 1.0)
            if max_charge_rate_kw * frac >= 0.5
        }
    )
    # Finer low-C-rate export steps allow smooth linear spreading on flat export tariffs
    exp_actions = sorted(
        {
            round(max_export_rate_kw * frac, 2)
            for frac in (0.15, 0.30, 0.50, 0.75, 1.0)
            if max_export_rate_kw * frac >= 0.5
        }
        | ({round(max_export_rate_kw, 2)} if max_export_rate_kw >= 0.5 else set())
    )

    # Split one-way AC->DC, DC->AC, and DC-coupled PV->DC efficiencies
    if inverter_eff is not None and battery_dc_rte is not None:
        eff_inv = max(0.50, min(1.0, float(inverter_eff)))
        eff_dc_rt = max(0.50, min(1.0, float(battery_dc_rte)))
        eta_bat_1way = math.sqrt(eff_dc_rt)
        eta_ac_to_dc = eff_inv * eta_bat_1way
        eta_dc_to_ac = eta_bat_1way * eff_inv
        ac_rt_eff = eta_ac_to_dc * eta_dc_to_ac
    else:
        ac_rt_eff = max(0.50, min(1.0, float(efficiency_loss)))
        eta_bat_1way = math.sqrt(ac_rt_eff)
        eta_ac_to_dc = eta_bat_1way
        eta_dc_to_ac = eta_bat_1way

    margin_mult = 1.0 + max(0.0, arbitrage_margin_pct) / 100.0
    break_even_export_p = (
        (max(0.0, cheap_ref_imp_p) / ac_rt_eff) * margin_mult
        + (wear_cost_p / eta_dc_to_ac)
    )
    peak_charge_trigger_p = (
        (max(0.0, max_imp_p) / ac_rt_eff) * margin_mult
        + (wear_cost_p / eta_dc_to_ac)
    )
    export_margin_hurdle_p = (
        max(0.0, cheap_ref_imp_p) / ac_rt_eff
    ) * (max(0.0, arbitrage_margin_pct) / 100.0)
    inv_max_exp_kw = 1.0 / max(0.5, max_export_rate_kw)
    eff_clip_cap_kw = (
        float(ac_export_cap_kw)
        if ac_export_cap_kw is not None
        else float(max_export_rate_kw)
    )
    clip_solar_enabled = bool(dc_coupled_solar_clipping and eff_clip_cap_kw > 0.0)
    eff_inv_ac_cap_kw: float | None = (
        float(inverter_ac_cap_kw)
        if (inverter_ac_cap_kw is not None and float(inverter_ac_cap_kw) > 0.0)
        else None
    )

    def simulate_free_slot_step(
        soc_in: float,
        pv_kwh: float,
        ld_kwh: float,
        ov_hrs: float,
        cap_imp_kwh: float,
        slot_temp_c: float = 20.0,
    ) -> tuple[float, float, float, float]:
        new_soc = soc_in
        grid_imp = 0.0
        grid_exp = 0.0
        actual_chg = 0.0
        net = pv_kwh - ld_kwh
        slot_max_chg_kw = interpolate_grid_kw(
            charge_grid_6x7,
            (new_soc / max(0.1, battery_capacity_kwh)) * 100.0,
            slot_temp_c,
            max_charge_rate_kw,
        )

        if cap_imp_kwh > 0.0:
            if net < 0.0:
                deficit = -net
                grid_to_house = min(cap_imp_kwh, deficit)
                grid_imp += grid_to_house
                rem_grid = cap_imp_kwh - grid_to_house
                unserved = deficit - grid_to_house
                if unserved > 0.0:
                    house_ac_from_batt = min(
                        unserved, max(0.0, new_soc - floor_kwh) * eta_dc_to_ac
                    )
                    new_soc -= house_ac_from_batt / eta_dc_to_ac
                    grid_imp += unserved - house_ac_from_batt
            else:
                rem_grid = cap_imp_kwh
                sol_bat = min(net * eta_bat_1way, battery_capacity_kwh - new_soc)
                new_soc += sol_bat
                grid_exp += max(0.0, net - (sol_bat / eta_bat_1way))

            if rem_grid > 0.0:
                max_chg_grid = min(slot_max_chg_kw * ov_hrs, rem_grid)
                actual_chg = min(
                    max_chg_grid * eta_ac_to_dc,
                    max(0.0, battery_capacity_kwh - new_soc),
                )
                new_soc += actual_chg
                grid_imp += actual_chg / eta_ac_to_dc
        else:
            chg_req = min(
                slot_max_chg_kw * ov_hrs,
                max(0.0, (battery_capacity_kwh - new_soc) / eta_ac_to_dc),
            )
            actual_chg = chg_req * eta_ac_to_dc
            new_soc += actual_chg
            grid_imp += chg_req

            if net > 0.0:
                sol_bat = min(net * eta_bat_1way, battery_capacity_kwh - new_soc)
                new_soc += sol_bat
                grid_exp += max(0.0, net - (sol_bat / eta_bat_1way))
            else:
                house_ac_from_batt = min(
                    -net, max(0.0, new_soc - floor_kwh) * eta_dc_to_ac
                )
                new_soc -= house_ac_from_batt / eta_dc_to_ac
                grid_imp += (-net) - house_ac_from_batt

        return new_soc, grid_imp, grid_exp, actual_chg

    future_max_exp = [0.0] * num_slots
    future_has_flex_down = [False] * num_slots
    running_max = 0.0
    seen_flex_down = False
    for t in range(num_slots - 1, -1, -1):
        future_max_exp[t] = running_max
        future_has_flex_down[t] = seen_flex_down
        if export_p[t] > running_max:
            running_max = export_p[t]
        if flex_down_mask[t]:
            seen_flex_down = True

    # Terminal SoC valuation at slot 96 (per stored DC kWh -> AC delivered value)
    terminal_kwh_value_p = max(
        0.0, (max(0.0, cheap_ref_imp_p) * eta_dc_to_ac) - wear_cost_p
    )
    v_curr = [0.0] * num_states
    for s in range(num_states):
        soc_val = s * state_step
        floor_pen = max(0.0, floor_kwh - soc_val) * 500.0
        v_curr[s] = floor_pen - (soc_val * terminal_kwh_value_p)

    policy = [[0.0] * num_states for _ in range(num_slots)]

    # Backwards induction across all 96 half-hour slots (continuous across midnight)
    inv_step = 1.0 / state_step
    max_s_float = float(num_states - 1)
    cap_kwh = battery_capacity_kwh
    eff = ac_rt_eff
    dwell_rate_p = max(0.0, float(high_soc_dwell_penalty_p or 0.0))
    dwell_thresh_kwh = min(
        cap_kwh * (HIGH_SOC_DWELL_CAP_PCT / 100.0),
        max_grid_charge_kwh,
    )
    dwell_thresh_pct = round((dwell_thresh_kwh / cap_kwh) * 100.0, 1)

    use_stochastic = bool(
        stochastic_weights is not None
        and len(stochastic_weights) == 3
        and solar_horizon_p10 is not None
        and len(solar_horizon_p10) >= num_slots
        and load_horizon_p10 is not None
        and len(load_horizon_p10) >= num_slots
    )
    w_p50, w_p10, w_p90 = (
        (float(stochastic_weights[0]), float(stochastic_weights[1]), float(stochastic_weights[2]))
        if use_stochastic and stochastic_weights is not None
        else (1.0, 0.0, 0.0)
    )
    has_p90_solar = bool(solar_horizon_p90 is not None and len(solar_horizon_p90) >= num_slots)

    for t in range(num_slots - 1, -1, -1):
        v_next = v_curr
        v_curr = [1e12] * num_states

        is_free = free_session_horizon[t]
        is_intel = intel_mask[t]
        is_op = offpeak_mask[t]
        is_bal = balance_slots[t]
        p_imp = eff_import_p[t]
        p_exp = export_p[t]
        is_plunge = p_imp <= 0.0

        slot_hrs = t_now_rem_hrs if (snap_live and t == t_now) else base_slot_hrs
        inv_slot_hrs = 1.0 / max(0.05, slot_hrs)
        frac_rem = slot_hrs / base_slot_hrs
        pv = solar_horizon[t] * frac_rem
        ld = load_horizon[t] * frac_rem
        stoch_t = bool(use_stochastic and t >= t_now)
        if stoch_t:
            pv10_t = float(solar_horizon_p10[t]) * frac_rem  # type: ignore[index]
            ld10_t = float(load_horizon_p10[t]) * frac_rem  # type: ignore[index]
            pv90_t = (float(solar_horizon_p90[t]) * frac_rem) if has_p90_solar else pv  # type: ignore[index]
            # P90 upside applies ONLY to solar generation — never assumes night-time house load drops
            scenario_branches: tuple[tuple[float, float, float], ...] = (
                (w_p50, pv, ld),
                (w_p10, pv10_t, ld10_t),
                (w_p90, pv90_t, ld),
            )
        else:
            scenario_branches = ((1.0, pv, ld),)

        if is_free or is_intel or is_plunge or is_bal:
            grid_cap_kwh = cap_kwh
        else:
            grid_cap_kwh = max_grid_charge_kwh

        if is_free:
            current_actions = [0.0]
        else:
            cand: list[float] = [0.0]

            allow_charge = False
            if is_intel or is_plunge or is_op or is_bal or import_is_dynamic:
                allow_charge = True
            elif peak_arbitrage_enabled or future_has_flex_down[t]:
                slot_peak_trigger = (p_imp / eff) * margin_mult + wear_cost_p
                if future_max_exp[t] >= slot_peak_trigger and p_exp < slot_peak_trigger:
                    allow_charge = True

            if allow_charge:
                cand.extend(chg_actions)

            if (not is_intel) and (not is_plunge) and p_exp > max(0.2, wear_cost_p):
                cand.extend(exp_actions)

            current_actions = cand

        jit_nudge_p = (0.15 if eff_op_mode == "jit" else 0.05) * (num_slots - t) / float(num_slots)
        slot_hour_t = (start_sim_dt + datetime.timedelta(minutes=sm * t)).hour
        cap_weight_t = (
            float(capacity_night_weight)
            if (slot_hour_t >= 22 or slot_hour_t < 6)
            else 1.0
        )
        cap_pen_rate_p = (
            (float(capacity_rate_minor_per_kw) / float(max(1, int(capacity_top_n))))
            if (capacity_ceiling_kw > 0.0 and capacity_rate_minor_per_kw > 0.0)
            else 0.0
        )
        bal_end_here = t == balance_target_slot
        dwell_active_t = (dwell_rate_p > 0.0) and (not is_bal) and (not is_free)
        peak_eff_p = (
            (p_imp * margin_mult)
            if (not is_free and not is_op and not is_intel and not import_is_dynamic)
            else p_imp
        )

        for s_idx in range(num_states):
            soc = s_idx * state_step
            best_cost = 1e12
            best_act = 0.0

            for act in current_actions:
                total_c = 0.0
                for b_w, b_pv, b_ld in scenario_branches:
                    if b_w <= 0.0:
                        continue
                    new_soc = soc
                    grid_imp = 0.0
                    grid_exp = 0.0
                    act_dis = 0.0
                    bat_house = 0.0
                    voluntary_chg_grid_kwh = 0.0

                    if is_free:
                        new_soc, grid_imp, grid_exp, _ = simulate_free_slot_step(
                            new_soc,
                            b_pv,
                            b_ld,
                            min(free_overlap_hrs_horizon[t], slot_hrs),
                            free_cap_import_kwh_horizon[t] * frac_rem,
                            slot_temp_c=eff_temp_horizon[t],
                        )
                    else:
                        if act < 0.0:
                            eff_chg_kw = min(-act, slot_state_max_chg[t][s_idx])
                            chg_req = min(
                                eff_chg_kw * slot_hrs,
                                max(0.0, (grid_cap_kwh - new_soc) / eta_ac_to_dc),
                            )
                            act_chg = chg_req * eta_ac_to_dc
                            new_soc += act_chg
                            grid_imp += chg_req
                            voluntary_chg_grid_kwh = chg_req
                        elif act > 0.0:
                            eff_dis_kw = min(act, slot_state_max_exp[t][s_idx])
                            if eff_inv_ac_cap_kw is not None:
                                slot_net_load_ac = max(0.0, b_ld - b_pv)
                                max_ac_exp_kwh = max(
                                    0.0, (eff_inv_ac_cap_kw * slot_hrs) - slot_net_load_ac
                                )
                                want_exp_kwh = min(eff_dis_kw * slot_hrs, max_ac_exp_kwh)
                            else:
                                want_exp_kwh = eff_dis_kw * slot_hrs
                            grid_exp_delta = min(
                                want_exp_kwh,
                                max(0.0, new_soc - floor_kwh) * eta_dc_to_ac,
                            )
                            act_dis = grid_exp_delta / eta_dc_to_ac
                            new_soc -= act_dis
                            grid_exp += grid_exp_delta

                        net = b_pv - b_ld
                        if net > 0.0:
                            sol_bat = min(net * eta_bat_1way, cap_kwh - new_soc)
                            new_soc += sol_bat
                            grid_exp += max(0.0, net - (sol_bat / eta_bat_1way))
                        else:
                            deficit = -net
                            if act < 0.0:
                                grid_imp += deficit
                            else:
                                house_ac_cap_kwh = (
                                    min(deficit, eff_inv_ac_cap_kw * slot_hrs)
                                    if eff_inv_ac_cap_kw is not None
                                    else deficit
                                )
                                house_ac_from_batt = min(
                                    house_ac_cap_kwh, max(0.0, new_soc - floor_kwh) * eta_dc_to_ac
                                )
                                bat_house = house_ac_from_batt / eta_dc_to_ac
                                new_soc -= bat_house
                                grid_imp += deficit - house_ac_from_batt

                    wear_pen = (act_dis + bat_house) * wear_cost_p
                    exp_hurdle = act_dis * export_margin_hurdle_p
                    if act_dis > 0.0:
                        eff_exp_kw = act_dis * inv_slot_hrs
                        rate_pen = (
                            act_dis
                            * EXPORT_QUADRATIC_LOSS_MAX_P_PER_KWH
                            * min(1.0, eff_exp_kw * inv_max_exp_kw)
                        )
                    else:
                        rate_pen = 0.0
                    floor_pen = max(0.0, floor_kwh - new_soc) * 500.0
                    bal_pen = (
                        max(0.0, (cap_kwh * 0.995) - new_soc) * 80.0
                        if bal_end_here
                        else 0.0
                    )
                    if dwell_active_t:
                        avg_soc_kwh = 0.5 * (soc + new_soc)
                        dwell_pen = (
                            max(0.0, avg_soc_kwh - dwell_thresh_kwh)
                            * dwell_rate_p
                            * slot_hrs
                        )
                    else:
                        dwell_pen = 0.0

                    curtail_here = bool(neg_export_curtail_enabled and p_exp < neg_export_curtail_threshold_p)
                    curtail_tie_pen = 0.0
                    if curtail_here and grid_exp > 0.0:
                        paid_grid_exp = 0.0
                        curtail_tie_pen = grid_exp * 0.05
                    elif clip_solar_enabled:
                        paid_grid_exp = min(grid_exp, eff_clip_cap_kw * slot_hrs)
                    else:
                        paid_grid_exp = grid_exp
                    if cap_pen_rate_p > 0.0 and grid_imp > 0.0:
                        slot_imp_eff_kw = (grid_imp * inv_slot_hrs) * cap_weight_t
                        cap_breach_pen = max(0.0, slot_imp_eff_kw - capacity_ceiling_kw) * cap_pen_rate_p
                    else:
                        cap_breach_pen = 0.0

                    if voluntary_chg_grid_kwh > 0.0 and not (
                        is_op or is_intel or is_plunge or is_bal or import_is_dynamic
                    ):
                        invol_imp = max(0.0, grid_imp - voluntary_chg_grid_kwh)
                        dp_cost = (
                            (invol_imp * p_imp)
                            + (voluntary_chg_grid_kwh * (peak_eff_p + jit_nudge_p))
                            - (paid_grid_exp * p_exp)
                            + wear_pen
                            + exp_hurdle
                            + rate_pen
                            + floor_pen
                            + bal_pen
                            + dwell_pen
                            + curtail_tie_pen
                            + cap_breach_pen
                        )
                    else:
                        dp_cost = (
                            (grid_imp * p_imp)
                            + (voluntary_chg_grid_kwh * jit_nudge_p)
                            - (paid_grid_exp * p_exp)
                            + wear_pen
                            + exp_hurdle
                            + rate_pen
                            + floor_pen
                            + bal_pen
                            + dwell_pen
                            + curtail_tie_pen
                            + cap_breach_pen
                        )

                    s_norm = new_soc * inv_step
                    if s_norm <= 0.0:
                        v_fut = v_next[0]
                    elif s_norm >= max_s_float:
                        v_fut = v_next[num_states - 1]
                    else:
                        s_low = int(s_norm)
                        w = s_norm - s_low
                        v_fut = (1.0 - w) * v_next[s_low] + w * v_next[s_low + 1]

                    total_c += b_w * (dp_cost + v_fut)

                if total_c < best_cost:
                    best_cost = total_c
                    best_act = act

            v_curr[s_idx] = best_cost
            policy[t][s_idx] = best_act

    # -------------------------------------------------------------------------
    # FORWARD PASS: EXTRACT OPTIMAL ACTION SCHEDULE FROM DP POLICY
    # -------------------------------------------------------------------------
    plan_chg_kw = [0.0] * num_slots
    plan_exp_kw = [0.0] * num_slots
    plan_in_hold = [False] * num_slots
    dp_end_soc_kwh = [midnight_start_kwh] * num_slots

    soc_sim = midnight_start_kwh
    for t in range(num_slots):
        if snap_live and actual_usable and t < t_now and t < slots_per_day and actual_slots[t].get("has_data"):
            if actual_slots[t].get("end_soc") is not None:
                soc_sim = (float(actual_slots[t]["end_soc"]) / 100.0) * cap_kwh
            dp_end_soc_kwh[t] = soc_sim
            continue

        if snap_live and t == t_now:
            soc_sim = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_live and t == t_now) else base_slot_hrs
        frac_rem = slot_hrs / base_slot_hrs
        pv_t = solar_horizon[t] * frac_rem
        ld_t = load_horizon[t] * frac_rem
        is_free = free_session_horizon[t]
        is_intel = intel_mask[t]
        is_plunge = eff_import_p[t] <= 0.0
        is_bal = balance_slots[t]

        if is_free:
            soc_sim, _, _, act_chg = simulate_free_slot_step(
                soc_sim,
                pv_t,
                ld_t,
                min(free_overlap_hrs_horizon[t], slot_hrs),
                free_cap_import_kwh_horizon[t] * frac_rem,
                slot_temp_c=eff_temp_horizon[t],
            )
            plan_chg_kw[t] = round((act_chg / eta_ac_to_dc) / slot_hrs, 1)
            plan_exp_kw[t] = 0.0
        else:
            s_norm = max(0.0, min(max_s_float, soc_sim * inv_step))
            s_low = int(s_norm)
            s_high = min(num_states - 1, s_low + 1)
            w = s_norm - s_low
            p_low = policy[t][s_low]
            p_high = policy[t][s_high]
            if (p_low < 0.0 and p_high > 0.0) or (p_low > 0.0 and p_high < 0.0):
                opt_act = p_low if w < 0.5 else p_high
            else:
                opt_act = (1.0 - w) * p_low + w * p_high

            grid_cap_kwh = (
                cap_kwh if (is_intel or is_plunge or is_bal) else max_grid_charge_kwh
            )
            sim_soc_pct = (soc_sim / max(0.1, cap_kwh)) * 100.0
            slot_max_chg_f = interpolate_grid_kw(
                charge_grid_6x7, sim_soc_pct, eff_temp_horizon[t], max_charge_rate_kw
            )
            slot_max_exp_f = interpolate_grid_kw(
                discharge_grid_6x7, sim_soc_pct, eff_temp_horizon[t], max_export_rate_kw
            )
            if opt_act <= -0.5:
                plan_chg_kw[t] = round(min(abs(opt_act), slot_max_chg_f), 1)
                chg_req = min(
                    plan_chg_kw[t] * slot_hrs,
                    max(0.0, (grid_cap_kwh - soc_sim) / eta_ac_to_dc),
                )
                soc_sim += chg_req * eta_ac_to_dc
                if pv_t > ld_t:
                    soc_sim += min((pv_t - ld_t) * eta_bat_1way, cap_kwh - soc_sim)
            elif opt_act >= 0.5:
                eff_exp_cap_f = slot_max_exp_f
                if eff_inv_ac_cap_kw is not None:
                    net_house_kw_f = max(0.0, (ld_t - pv_t) / max(0.05, slot_hrs))
                    eff_exp_cap_f = min(eff_exp_cap_f, max(0.0, eff_inv_ac_cap_kw - net_house_kw_f))
                eff_plan_exp = round(min(opt_act, eff_exp_cap_f), 1)
                plan_exp_kw[t] = eff_plan_exp if eff_plan_exp >= 0.5 else 0.0
                grid_exp_delta = min(
                    plan_exp_kw[t] * slot_hrs,
                    max(0.0, soc_sim - floor_kwh) * eta_dc_to_ac,
                )
                soc_sim -= grid_exp_delta / eta_dc_to_ac
                net = pv_t - ld_t
                if net > 0.0:
                    soc_sim += min(net * eta_bat_1way, cap_kwh - soc_sim)
                else:
                    house_ac_lim = (
                        min(-net, eff_inv_ac_cap_kw * slot_hrs)
                        if eff_inv_ac_cap_kw is not None
                        else -net
                    )
                    house_ac = min(house_ac_lim, max(0.0, soc_sim - floor_kwh) * eta_dc_to_ac)
                    soc_sim -= house_ac / eta_dc_to_ac
            else:
                net = pv_t - ld_t
                if net > 0.0:
                    soc_sim += min(net * eta_bat_1way, cap_kwh - soc_sim)
                else:
                    house_ac = min(-net, max(0.0, soc_sim - floor_kwh) * eta_dc_to_ac)
                    soc_sim -= house_ac / eta_dc_to_ac

        dp_end_soc_kwh[t] = soc_sim

    # -------------------------------------------------------------------------
    # OFF-PEAK RAMPING & 100%-ONLY 1H BALANCE HOLD POST-PASS (PRESERVES DP TARGET)
    # -------------------------------------------------------------------------
    block_targets_kwh: dict[int, float] = {}
    block_has_100_hold: set[int] = set()
    if eff_op_mode in ("gentle", "jit") and not import_is_dynamic:
        i = 0
        while i < num_slots:
            if not offpeak_mask[i] or free_session_horizon[i]:
                i += 1
                continue
            b_start = i
            base_rate = eff_import_p[i]
            while (
                i < num_slots
                and offpeak_mask[i]
                and (not free_session_horizon[i])
                and abs(eff_import_p[i] - base_rate) <= 0.15
            ):
                i += 1
            b_end = i
            total_slots = b_end - b_start

            if total_slots < min_hold_block_slots:
                continue
            if not any(plan_chg_kw[k] >= 0.5 for k in range(b_start, b_end)):
                continue

            block_target_kwh = max(dp_end_soc_kwh[k] for k in range(b_start, b_end))
            is_100_balance_block = (
                (block_target_kwh >= cap_kwh * 0.992)
                or any(balance_slots[k] for k in range(b_start, b_end))
            )
            eff_hold = hold_slots_cfg if (is_100_balance_block and total_slots >= min_hold_block_slots) else 0
            bulk_end = max(b_start + 1, b_end - eff_hold)

            if eff_op_mode == "gentle":
                for k in range(b_start, b_end):
                    if snap_live and k < t_now:
                        continue
                    block_targets_kwh[k] = block_target_kwh
                    if eff_hold > 0:
                        block_has_100_hold.add(k)
                        if k >= bulk_end:
                            plan_in_hold[k] = True
            elif eff_hold > 0:
                for k in range(bulk_end, b_end):
                    if snap_live and k < t_now:
                        continue
                    block_targets_kwh[k] = block_target_kwh
                    block_has_100_hold.add(k)
                    plan_in_hold[k] = True

    # -------------------------------------------------------------------------
    # LEDGER ROLLOUT & HUMAN-READABLE AGENDA ROWS
    # -------------------------------------------------------------------------
    def _elapsed_slot_cost_pence(idx: int) -> float:
        if 0 <= idx < len(actual_slots) and actual_slots[idx].get("has_data"):
            rec = actual_slots[idx]
            return (
                float(rec.get("import_gbp", 0.0)) - float(rec.get("export_gbp", 0.0))
            ) * 100.0
        return 0.0

    raw_costs_p = [0.0] * num_slots
    clipped_solar_48h_kwh = 0.0
    curtailed_solar_48h_kwh = 0.0
    curtailed_slots_48h = 0
    rows: list[dict[str, Any]] = []
    soc_series: list[list[Any]] = []
    power_series: list[list[Any]] = []
    charge_sched: list[list[Any]] = []
    export_sched: list[list[Any]] = []

    soc_curr = midnight_start_kwh
    soc_end_today_kwh = midnight_start_kwh
    today_charge_target_soc = round((max_grid_charge_kwh / cap_kwh) * 100.0, 1)

    for idx in range(num_slots):
        slot_time = start_sim_dt + datetime.timedelta(minutes=sm * idx)
        epoch_ms = int(slot_time.timestamp() * 1000)
        is_free = free_session_horizon[idx]
        is_op = offpeak_mask[idx]
        is_intel = intel_mask[idx]
        is_bal = balance_slots[idx]
        p_imp = eff_import_p[idx]
        p_exp = export_p[idx]
        is_plunge = p_imp <= 0.0

        if snap_live and actual_usable and idx < t_now and idx < slots_per_day and actual_slots[idx].get("has_data"):
            rec = actual_slots[idx]
            act_imp_kwh = float(rec.get("import_kwh", 0.0))
            act_exp_kwh = float(rec.get("export_kwh", 0.0))
            act_imp_gbp = float(rec.get("import_gbp", 0.0))
            act_exp_gbp = float(rec.get("export_gbp", 0.0))
            act_cost_p = (act_imp_gbp - act_exp_gbp) * 100.0

            start_soc_pct = (
                round(float(rec["start_soc"]), 1)
                if rec.get("start_soc") is not None
                else round((soc_curr / cap_kwh) * 100.0, 1)
            )
            soc_curr = (
                (float(rec["end_soc"]) / 100.0) * cap_kwh
                if rec.get("end_soc") is not None
                else soc_curr
            )
            avg_exp_kw = round(act_exp_kwh * slots_per_hr, 1)
            avg_imp_kw = round(act_imp_kwh * slots_per_hr, 1)
            if avg_exp_kw >= 0.5 and act_exp_kwh >= act_imp_kwh:
                st_lbl, act_kw = "📤", avg_exp_kw
            elif avg_imp_kw >= 0.5:
                st_lbl, act_kw = "📥", avg_imp_kw
            else:
                st_lbl, act_kw = "─", 0.0

            rec_mode = str(rec.get("import_mode") or "")
            if rec_mode == "Free Energy" or is_free:
                w_type = "free"
            elif "Intelligent" in rec_mode or is_intel:
                w_type = "intelligent"
            elif is_op or "Off-Peak" in rec_mode:
                w_type = "offpeak"
            elif st_lbl == "📥":
                w_type = "peak_topup" if not import_is_dynamic else "offpeak"
            else:
                w_type = "peak"

            disp_imp_p = (
                round((act_imp_gbp / act_imp_kwh) * 100.0, 2)
                if act_imp_kwh > 0.05 and act_imp_gbp >= 0.0
                else round(p_imp, 2)
            )
            reason_txt = (
                f"Metered export {avg_exp_kw:.1f} kW ({act_exp_kwh:.2f} kWh) @ {p_exp:.1f}p/kWh"
                if st_lbl == "📤"
                else (
                    f"Metered import {avg_imp_kw:.1f} kW ({act_imp_kwh:.2f} kWh) @ {disp_imp_p:.1f}p/kWh"
                    if st_lbl == "📥"
                    else "Metered idle / self-consumption window"
                )
            )
            row = {
                "time": slot_time.strftime("%a %H:%M"),
                "start_ms": epoch_ms,
                "import_p": disp_imp_p,
                "export_p": round(p_exp, 2),
                "state": st_lbl,
                "kw": act_kw,
                "limit": "",
                "window_type": w_type,
                "peak_charge": (st_lbl == "📥") and (w_type == "peak_topup"),
                "offpeak_hold": False,
                "confirmed_imp": True,
                "confirmed_exp": True,
                "reason": reason_txt,
                "pv": round(solar_horizon[idx], 2),
                "load": round(load_horizon[idx], 2),
                "soc": start_soc_pct,
                "cost": 0.0,
                "total": 0.0,
                "actual": True,
                "actual_import_kwh": round(act_imp_kwh, 3),
                "actual_export_kwh": round(act_exp_kwh, 3),
            }
            raw_costs_p[idx] = act_cost_p
            soc_series.append([epoch_ms, start_soc_pct])
            rows.append(row)
            power_series.append([epoch_ms, round(avg_exp_kw - avg_imp_kw, 2)])
            charge_sched.append([epoch_ms, avg_imp_kw if st_lbl == "📥" else 0.0])
            export_sched.append([epoch_ms, round(-avg_exp_kw, 1) if st_lbl == "📤" else 0.0])
            if idx == slots_per_day - 1:
                soc_end_today_kwh = soc_curr
            continue

        if snap_live and idx == t_now:
            soc_curr = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_live and idx == t_now) else base_slot_hrs
        frac_rem = slot_hrs / base_slot_hrs
        slot_start_pct = round((soc_curr / cap_kwh) * 100.0, 1)
        soc_series.append([epoch_ms, slot_start_pct])

        ld = load_horizon[idx] * frac_rem
        pv = solar_horizon[idx] * frac_rem
        grid_imp = 0.0
        grid_exp = 0.0
        act_chg = 0.0
        act_dis = 0.0
        in_hold = plan_in_hold[idx]

        slot_temp_c = eff_temp_horizon[idx]
        if is_free:
            soc_curr, grid_imp, grid_exp, act_chg = simulate_free_slot_step(
                soc_curr,
                pv,
                ld,
                min(free_overlap_hrs_horizon[idx], slot_hrs),
                free_cap_import_kwh_horizon[idx] * frac_rem,
                slot_temp_c=slot_temp_c,
            )
        else:
            chg_kw = plan_chg_kw[idx]
            exp_kw = plan_exp_kw[idx]
            grid_cap_kwh = (
                cap_kwh if (is_intel or is_plunge or is_bal) else max_grid_charge_kwh
            )
            cur_soc_pct = (soc_curr / max(0.1, cap_kwh)) * 100.0
            slot_max_chg = interpolate_grid_kw(
                charge_grid_6x7, cur_soc_pct, slot_temp_c, max_charge_rate_kw
            )
            slot_max_exp = interpolate_grid_kw(
                discharge_grid_6x7, cur_soc_pct, slot_temp_c, max_export_rate_kw
            )

            if idx in block_targets_kwh:
                tgt_kwh = min(grid_cap_kwh, block_targets_kwh[idx])
                tgt_soc_pct = (tgt_kwh / max(0.1, cap_kwh)) * 100.0
                if in_hold:
                    chg_kw = slot_max_chg if soc_curr < tgt_kwh - 0.05 else 0.0
                else:
                    rem_bulk = 1
                    k_scan = idx + 1
                    while k_scan < num_slots and k_scan in block_targets_kwh and not plan_in_hold[k_scan]:
                        rem_bulk += 1
                        k_scan += 1
                    finish_buf_hrs = (
                        0.0
                        if idx in block_has_100_hold
                        else (DEFAULT_OFFPEAK_FINISH_BUFFER_MIN / 60.0)
                    )
                    rem_hrs = max(0.0833, slot_hrs + base_slot_hrs * max(0, rem_bulk - 1) - finish_buf_hrs)
                    dc_need = max(0.0, tgt_kwh - soc_curr)
                    taper_min_hrs = estimate_tapered_charge_hours(
                        cur_soc_pct,
                        tgt_soc_pct,
                        cap_kwh,
                        eta_ac_to_dc,
                        charge_grid_6x7,
                        temp_c=slot_temp_c,
                        fallback_max_kw=max_charge_rate_kw,
                    )
                    if dc_need <= 0.05:
                        chg_kw = 0.0
                    elif taper_min_hrs >= rem_hrs * 0.90:
                        chg_kw = slot_max_chg
                    else:
                        chg_kw = min(
                            slot_max_chg,
                            max(2.0, (dc_need / eta_ac_to_dc) / max(0.25, rem_hrs)),
                        )
                grid_cap_kwh = tgt_kwh
                exp_kw = 0.0

            grid_exp_voluntary = 0.0
            eff_chg_kw = min(chg_kw, slot_max_chg)
            if eff_chg_kw >= 0.5 and soc_curr < grid_cap_kwh - 0.02:
                chg_req = min(
                    eff_chg_kw * slot_hrs,
                    max(0.0, (grid_cap_kwh - soc_curr) / eta_ac_to_dc),
                )
                act_chg = chg_req * eta_ac_to_dc
                soc_curr += act_chg
                grid_imp += chg_req
                if pv > ld:
                    sol_bat = min((pv - ld) * eta_bat_1way, cap_kwh - soc_curr)
                    soc_curr += sol_bat
                    grid_exp += max(0.0, (pv - ld) - (sol_bat / eta_bat_1way))
                else:
                    grid_imp += ld - pv
            else:
                eff_exp_kw = min(exp_kw, slot_max_exp)
                if eff_inv_ac_cap_kw is not None:
                    net_house_kw_l = max(0.0, (ld - pv) / max(0.05, slot_hrs))
                    eff_exp_kw = min(eff_exp_kw, max(0.0, eff_inv_ac_cap_kw - net_house_kw_l))
                if eff_exp_kw >= 0.5:
                    grid_exp_voluntary = min(
                        eff_exp_kw * slot_hrs,
                        max(0.0, soc_curr - floor_kwh) * eta_dc_to_ac,
                    )
                    act_dis = grid_exp_voluntary / eta_dc_to_ac
                    soc_curr -= act_dis
                    grid_exp += grid_exp_voluntary

                net = pv - ld
                if net > 0.0:
                    sol_bat = min(net * eta_bat_1way, cap_kwh - soc_curr)
                    soc_curr += sol_bat
                    grid_exp += max(0.0, net - (sol_bat / eta_bat_1way))
                else:
                    house_ac_lim_l = (
                        min(-net, eff_inv_ac_cap_kw * slot_hrs)
                        if eff_inv_ac_cap_kw is not None
                        else -net
                    )
                    house_ac_from_batt = min(
                        house_ac_lim_l, max(0.0, soc_curr - floor_kwh) * eta_dc_to_ac
                    )
                    bat_house = house_ac_from_batt / eta_dc_to_ac
                    soc_curr -= bat_house
                    grid_imp += (-net) - house_ac_from_batt

        paid_grid_exp_fwd = grid_exp
        if neg_export_curtail_enabled and p_exp < neg_export_curtail_threshold_p:
            curtailed_slots_48h += 1
            if grid_exp > 0.0:
                curtailed_solar_48h_kwh += grid_exp
                paid_grid_exp_fwd = 0.0
        elif clip_solar_enabled:
            cap_slot_exp = eff_clip_cap_kw * slot_hrs
            if grid_exp > cap_slot_exp:
                clipped_solar_48h_kwh += grid_exp - cap_slot_exp
                paid_grid_exp_fwd = cap_slot_exp
        elapsed_p = _elapsed_slot_cost_pence(idx) if (snap_live and idx == t_now) else 0.0
        raw_costs_p[idx] = elapsed_p + (grid_imp * p_imp) - (paid_grid_exp_fwd * p_exp)

        exp_kw_act = round(grid_exp_voluntary / slot_hrs, 1) if grid_exp_voluntary > 0.02 else 0.0
        chg_kw_act = round((act_chg / eta_ac_to_dc) / slot_hrs, 1) if act_chg > 0.02 else 0.0
        is_peak_topup = (
            (not is_free)
            and (not is_op)
            and (not is_intel)
            and (not is_plunge)
            and (not import_is_dynamic)
            and (chg_kw_act >= 0.5)
        )

        st_lbl = "📥" if chg_kw_act >= 0.5 else ("📤" if exp_kw_act >= 0.5 else "─")
        active_kw = exp_kw_act if exp_kw_act >= 0.5 else chg_kw_act
        end_soc_pct = round((soc_curr / cap_kwh) * 100.0, 1)

        if idx < slots_per_day and st_lbl == "📥" and (is_op or is_bal):
            today_charge_target_soc = max(today_charge_target_soc, end_soc_pct)

        block_target_pct = (
            int(round((block_targets_kwh[idx] / cap_kwh) * 100.0))
            if idx in block_targets_kwh
            else None
        )

        is_flex_yield = flex_yield_mask[idx]
        is_flex_down = flex_down_mask[idx]
        is_flex_up = flex_up_mask[idx]
        flex_lbl = flex_labels[idx]
        if is_flex_yield:
            w_type = "vpp_yield"
            limit_val: int | str = ""
            lbl = flex_lbl or "Axle VPP (Events Only)"
            reason_txt = (
                f"{lbl} (+{flex_bonus_p[idx]:.0f}p/kWh bonus) — pre-charged; yielding inverter control to Axle"
                if flex_bonus_p[idx] > 0
                else f"{lbl} — yielding inverter control to Axle cloud"
            )
        elif is_free:
            w_type = "power_up" if is_flex_up else "free"
            limit_val = 100 if chg_kw_act >= 0.5 else ""
            lbl = flex_lbl or "Power Up"
            reason_txt = f"{lbl} (0.0p) — charging {chg_kw_act:.1f} kW toward 100%"
        elif is_intel:
            w_type = "intelligent"
            limit_val = 100 if chg_kw_act >= 0.5 else ""
            reason_txt = f"Supplier Smart Slot ({p_imp:.1f}p) — charging {chg_kw_act:.1f} kW toward 100%"
        elif is_plunge and chg_kw_act >= 0.5:
            w_type = "free"
            limit_val = 100
            reason_txt = f"Plunge / negative pricing ({p_imp:.1f}p) — 100% cap unlocked ({chg_kw_act:.1f} kW)"
        elif is_bal and chg_kw_act >= 0.5:
            w_type = "offpeak"
            limit_val = 100
            reason_txt = f"Weekly 100% cell-balance charge ({chg_kw_act:.1f} kW @ {p_imp:.1f}p)"
        elif is_peak_topup:
            w_type = "peak_topup"
            limit_val = min(100, max(20, int(((end_soc_pct + 4.9) // 5) * 5)))
            reason_txt = f"Daytime peak arbitrage top-up ({chg_kw_act:.1f} kW @ {p_imp:.1f}p) ahead of ≥{peak_charge_trigger_p:.1f}p export"
        elif is_op and chg_kw_act >= 0.5:
            w_type = "offpeak"
            limit_val = block_target_pct if block_target_pct is not None else int(round(end_soc_pct))
            reason_txt = (
                f"1h 100% cell-balancing hold ({chg_kw_act:.1f} kW float @ {p_imp:.1f}p)"
                if in_hold
                else (
                    f"Just-in-time off-peak charge ({chg_kw_act:.1f} kW @ {p_imp:.1f}p → {end_soc_pct:.0f}%)"
                    if eff_op_mode == "jit"
                    else f"Gentle off-peak charge ({chg_kw_act:.1f} kW @ {p_imp:.1f}p → {end_soc_pct:.0f}%)"
                )
            )
        elif st_lbl == "📥":
            w_type = "offpeak"
            limit_val = block_target_pct if block_target_pct is not None else int(round(end_soc_pct))
            reason_txt = f"Optimal low-cost slot charge ({chg_kw_act:.1f} kW @ {p_imp:.1f}p → {end_soc_pct:.0f}%)"
        elif is_flex_down:
            w_type = "power_down"
            limit_val = ""
            lbl = flex_lbl or "Power Down"
            base_p = base_export_p[idx]
            bon_p = flex_bonus_p[idx]
            reason_txt = (
                f"{lbl} ({base_p:.1f}p + {bon_p:.0f}p bonus = {p_exp:.1f}p/kWh) — exporting {exp_kw_act:.1f} kW"
                if exp_kw_act >= 0.5
                else f"{lbl} (+{bon_p:.0f}p/kWh bonus) — holding floor / covering load"
            )
        elif st_lbl == "📤":
            w_type = "peak"
            limit_val = ""
            dwell_note = (
                f", high-SoC dwell trim >{dwell_thresh_pct:.0f}%"
                if (dwell_rate_p > 0.0 and slot_start_pct > dwell_thresh_pct + 0.5)
                else ""
            )
            reason_txt = (
                f"Optimal 48h DP export ({exp_kw_act:.1f} kW @ {p_exp:.1f}p/kWh, "
                f"incl. {wear_cost_p:.1f}p wear{dwell_note})"
            )
        elif in_hold and block_target_pct is not None:
            w_type = "offpeak"
            limit_val = block_target_pct
            reason_txt = f"1h off-peak balance hold at {block_target_pct}% (@ {p_imp:.1f}p)"
        else:
            w_type = "offpeak" if is_op else "peak"
            limit_val = ""
            reason_txt = "Holding battery — waiting for better import/export spread or covering load"

        rows.append(
            {
                "time": slot_time.strftime("%a %H:%M"),
                "start_ms": epoch_ms,
                "import_p": round(p_imp, 2),
                "export_p": round(p_exp, 2),
                "flex_bonus_p": round(flex_bonus_p[idx], 1),
                "flex_yield": bool(is_flex_yield),
                "flex_label": flex_lbl,
                "state": st_lbl,
                "kw": active_kw,
                "limit": limit_val,
                "window_type": w_type,
                "peak_charge": is_peak_topup,
                "offpeak_hold": bool(in_hold),
                "confirmed_imp": bool(confirmed_imp[idx]),
                "confirmed_exp": bool(confirmed_exp[idx]),
                "reason": reason_txt,
                "pv": round(solar_horizon[idx], 2),
                "load": round(load_horizon[idx], 2),
                "soc": slot_start_pct,
                "cost": 0.0,
                "total": 0.0,
            }
        )
        power_series.append([epoch_ms, round((grid_exp - grid_imp) / slot_hrs, 2)])
        charge_sched.append([epoch_ms, chg_kw_act if chg_kw_act >= 0.5 else 0.0])
        export_sched.append([epoch_ms, round(-exp_kw_act, 1) if exp_kw_act >= 0.5 else 0.0])
        if idx == slots_per_day - 1:
            soc_end_today_kwh = soc_curr

    adjusted = list(raw_costs_p)
    if (
        snap_live
        and (not has_complete_slot_actuals)
        and has_actual_billing
    ):
        sim_past = sum(raw_costs_p[:t_now])
        if (
            sim_past > 1.0
            and actual_net_spend_pence > 0.0
            and 0.25 <= (actual_net_spend_pence / sim_past) <= 4.0
        ):
            factor = actual_net_spend_pence / sim_past
            for i in range(t_now):
                adjusted[i] = raw_costs_p[i] * factor
        else:
            diff = (actual_net_spend_pence - sim_past) / t_now
            for i in range(t_now):
                adjusted[i] = raw_costs_p[i] + diff

    plan_today: list[dict[str, Any]] = []
    plan_tomorrow: list[dict[str, Any]] = []
    cost_running: list[list[Any]] = []
    cum_today_gbp = 0.0

    for i in range(slots_per_day):
        c_gbp = adjusted[i] / 100.0
        cum_today_gbp += c_gbp
        rows[i]["cost"] = round(c_gbp, 2)
        rows[i]["total"] = round(cum_today_gbp, 2)
        plan_today.append(rows[i])
        cost_running.append([rows[i]["start_ms"], round(cum_today_gbp, 2)])

    cum_trow_gbp = 0.0
    for i in range(slots_per_day, num_slots):
        c_gbp = raw_costs_p[i] / 100.0
        cum_trow_gbp += c_gbp
        rows[i]["cost"] = round(c_gbp, 2)
        rows[i]["total"] = round(cum_trow_gbp, 2)
        plan_tomorrow.append(rows[i])
        cost_running.append([rows[i]["start_ms"], round(cum_today_gbp + cum_trow_gbp, 2)])

    standing_gbp = round(standing_charge_p / 100.0, 4)
    today_net_gbp = round(cum_today_gbp + standing_gbp, 2)
    tomorrow_net_gbp = round(cum_trow_gbp + standing_gbp, 2)
    total_48h_net_gbp = round(today_net_gbp + tomorrow_net_gbp, 2)

    end_of_day_soc_pct = round(max(0.0, min(100.0, (soc_end_today_kwh / cap_kwh) * 100.0)), 1)
    end_of_48h_soc_pct = round(max(0.0, min(100.0, (soc_curr / cap_kwh) * 100.0)), 1)
    today_soc_vals = [float(pt[1]) for pt in soc_series[:slots_per_day]] + [end_of_day_soc_pct]
    min_soc_today_pct = round(min(today_soc_vals), 1) if today_soc_vals else end_of_day_soc_pct
    max_soc_today_pct = round(max(today_soc_vals), 1) if today_soc_vals else end_of_day_soc_pct

    carryover_kwh = round(max(0.0, soc_end_today_kwh - floor_kwh), 1)
    carryover_note = ""
    if carryover_kwh >= 3.0 and (
        soc_end_today_kwh >= midnight_start_kwh + 2.5
        or (sum(import_p[slots_per_day:num_slots]) / float(slots_per_day)) > (sum(import_p[:slots_per_day]) / float(slots_per_day)) + 1.5
    ):
        carryover_note = f"Holding +{carryover_kwh:.1f} kWh for tomorrow"

    # Closed-loop P10 (Cloudy + High Load) & P90 (Sunny Solar) scenario rollouts along the optimal DP policy
    soc_p10_series: list[list[Any]] = []
    soc_p90_series: list[list[Any]] = []
    min_soc_p10_pct: float | None = None
    end_of_day_soc_p10_pct: float | None = None
    end_of_day_soc_p90_pct: float | None = None
    p10_peak_import_kwh = 0.0

    if (
        is_active_pairing
        and solar_horizon_p10 is not None
        and len(solar_horizon_p10) >= num_slots
        and load_horizon_p10 is not None
        and len(load_horizon_p10) >= num_slots
    ):
        def _rollout_closed_loop(
            sc_solar: list[float], sc_load: list[float], track_peak_imp: bool = False
        ) -> tuple[list[list[Any]], float, float, float]:
            series: list[list[Any]] = []
            sc_soc = midnight_start_kwh
            eod_soc_kwh = midnight_start_kwh
            min_future_pct = 100.0
            peak_imp_acc = 0.0

            for idx_s in range(num_slots):
                slot_dt_s = start_sim_dt + datetime.timedelta(minutes=sm * idx_s)
                ep_ms = int(slot_dt_s.timestamp() * 1000)

                if snap_live and actual_usable and idx_s < t_now and idx_s < slots_per_day and actual_slots[idx_s].get("has_data"):
                    act_row = actual_slots[idx_s]
                    start_p = float(act_row["start_soc"]) if act_row.get("start_soc") is not None else round((sc_soc / cap_kwh) * 100.0, 1)
                    series.append([ep_ms, round(max(0.0, min(100.0, start_p)), 1)])
                    if act_row.get("end_soc") is not None:
                        sc_soc = (float(act_row["end_soc"]) / 100.0) * cap_kwh
                    if idx_s == slots_per_day - 1:
                        eod_soc_kwh = sc_soc
                    continue

                if snap_live and idx_s == t_now:
                    sc_soc = live_start_kwh

                start_pct_s = round(max(0.0, min(100.0, (sc_soc / cap_kwh) * 100.0)), 1)
                series.append([ep_ms, start_pct_s])
                if idx_s >= t_now:
                    min_future_pct = min(min_future_pct, start_pct_s)

                s_hrs = t_now_rem_hrs if (snap_live and idx_s == t_now) else base_slot_hrs
                f_rem = s_hrs / base_slot_hrs
                pv_s = float(sc_solar[idx_s]) * f_rem
                ld_s = float(sc_load[idx_s]) * f_rem
                is_fr = free_session_horizon[idx_s]
                is_in = intel_mask[idx_s]
                is_op_s = offpeak_mask[idx_s]
                is_pl = eff_import_p[idx_s] <= 0.0
                is_bl = balance_slots[idx_s]
                g_imp = 0.0

                if is_fr:
                    sc_soc, g_imp, _, _ = simulate_free_slot_step(
                        sc_soc,
                        pv_s,
                        ld_s,
                        min(free_overlap_hrs_horizon[idx_s], s_hrs),
                        free_cap_import_kwh_horizon[idx_s] * f_rem,
                        slot_temp_c=eff_temp_horizon[idx_s],
                    )
                else:
                    s_n = max(0.0, min(max_s_float, sc_soc * inv_step))
                    sl = int(s_n)
                    sh = min(num_states - 1, sl + 1)
                    wt = s_n - sl
                    pl_a = policy[idx_s][sl]
                    ph_a = policy[idx_s][sh]
                    if (pl_a < 0.0 and ph_a > 0.0) or (pl_a > 0.0 and ph_a < 0.0):
                        act_s = pl_a if wt < 0.5 else ph_a
                    else:
                        act_s = (1.0 - wt) * pl_a + wt * ph_a

                    g_cap = cap_kwh if (is_in or is_pl or is_bl) else max_grid_charge_kwh
                    c_pct = (sc_soc / max(0.1, cap_kwh)) * 100.0
                    s_max_chg = interpolate_grid_kw(charge_grid_6x7, c_pct, eff_temp_horizon[idx_s], max_charge_rate_kw)
                    s_max_exp = interpolate_grid_kw(discharge_grid_6x7, c_pct, eff_temp_horizon[idx_s], max_export_rate_kw)

                    if act_s <= -0.5 and sc_soc < g_cap - 0.02:
                        e_chg = min(abs(act_s), s_max_chg)
                        c_req = min(e_chg * s_hrs, max(0.0, (g_cap - sc_soc) / eta_ac_to_dc))
                        sc_soc += c_req * eta_ac_to_dc
                        g_imp += c_req
                        if pv_s > ld_s:
                            sc_soc += min((pv_s - ld_s) * eta_bat_1way, cap_kwh - sc_soc)
                        else:
                            g_imp += ld_s - pv_s
                    else:
                        if act_s >= 0.5:
                            e_exp = min(act_s, s_max_exp)
                            g_exp_d = min(e_exp * s_hrs, max(0.0, sc_soc - floor_kwh) * eta_dc_to_ac)
                            sc_soc -= g_exp_d / eta_dc_to_ac
                        net_s = pv_s - ld_s
                        if net_s > 0.0:
                            sc_soc += min(net_s * eta_bat_1way, cap_kwh - sc_soc)
                        else:
                            h_batt = min(-net_s, max(0.0, sc_soc - floor_kwh) * eta_dc_to_ac)
                            sc_soc -= h_batt / eta_dc_to_ac
                            g_imp += (-net_s) - h_batt

                sc_soc = max(0.0, min(cap_kwh, sc_soc))
                if idx_s >= t_now:
                    end_p_s = round((sc_soc / cap_kwh) * 100.0, 1)
                    min_future_pct = min(min_future_pct, end_p_s)
                    if track_peak_imp and (not is_fr) and (not is_op_s) and (not is_in) and eff_import_p[idx_s] > (cheap_ref_imp_p + 2.0):
                        peak_imp_acc += g_imp
                if idx_s == slots_per_day - 1:
                    eod_soc_kwh = sc_soc

            eod_pct = round(max(0.0, min(100.0, (eod_soc_kwh / cap_kwh) * 100.0)), 1)
            return series, round(min_future_pct, 1), eod_pct, round(peak_imp_acc, 2)

        soc_p10_series, min_soc_p10_pct, end_of_day_soc_p10_pct, p10_peak_import_kwh = _rollout_closed_loop(
            solar_horizon_p10, load_horizon_p10, track_peak_imp=True
        )
        p90_sol_arr = solar_horizon_p90 if has_p90_solar else solar_horizon
        soc_p90_series, _, end_of_day_soc_p90_pct, _ = _rollout_closed_loop(
            p90_sol_arr, load_horizon, track_peak_imp=False  # type: ignore[arg-type]
        )

    return {
        "pairing_id": rates_spec["pairing_id"],
        "label": rates_spec["label"],
        "short_label": rates_spec["short_label"],
        "supplier": rates_spec["supplier"],
        "region": rates_spec["region"],
        "is_active": is_active_pairing,
        "import_source": rates_spec["import_source"],
        "export_source": rates_spec["export_source"],
        "import_is_dynamic": import_is_dynamic,
        "export_is_dynamic": export_is_dynamic,
        "forecast_slots_count": int(rates_spec["forecast_slots_count"]),
        "standing_charge_gbp": round(standing_gbp, 2),
        "today_energy_gbp": round(cum_today_gbp, 2),
        "tomorrow_energy_gbp": round(cum_trow_gbp, 2),
        "today_net_gbp": today_net_gbp,
        "tomorrow_net_gbp": tomorrow_net_gbp,
        "total_48h_net_gbp": total_48h_net_gbp,
        "end_of_day_soc_pct": end_of_day_soc_pct,
        "end_of_48h_soc_pct": end_of_48h_soc_pct,
        "min_soc_today_pct": min_soc_today_pct,
        "max_soc_today_pct": max_soc_today_pct,
        "carryover_kwh": carryover_kwh,
        "carryover_note": carryover_note,
        "weekly_balance_active": balance_target_slot >= 0,
        "break_even_export_p": round(break_even_export_p, 2),
        "peak_charge_trigger_p": round(peak_charge_trigger_p, 2),
        "actual_slots_used": actual_slots_count,
        "today_charge_target_soc": round(today_charge_target_soc, 1),
        "import_p": [round(v, 2) for v in import_p],
        "export_p": [round(v, 2) for v in export_p],
        "confirmed_import_mask": confirmed_imp,
        "confirmed_export_mask": confirmed_exp,
        "soc": soc_series,
        "power": power_series,
        "cost_running": cost_running,
        "plan": plan_today,
        "plan_tomorrow": plan_tomorrow,
        "charge_sched": charge_sched,
        "export_sched": export_sched,
        "clipped_solar_48h_kwh": round(clipped_solar_48h_kwh, 2),
        "dc_coupled_solar_clipping": clip_solar_enabled,
        "curtailed_solar_48h_kwh": round(curtailed_solar_48h_kwh, 2),
        "curtailed_slots_48h": curtailed_slots_48h,
        "neg_export_curtail_enabled": bool(neg_export_curtail_enabled),
        "slot_minutes": sm,
        "slots_per_day": slots_per_day,
        "stochastic_active": use_stochastic,
        "stochastic_weights": [round(w_p50, 2), round(w_p10, 2), round(w_p90, 2)] if use_stochastic else None,
        "soc_p10": soc_p10_series,
        "soc_p90": soc_p90_series,
        "min_soc_p10_pct": min_soc_p10_pct,
        "end_of_day_soc_p10_pct": end_of_day_soc_p10_pct,
        "end_of_day_soc_p90_pct": end_of_day_soc_p90_pct,
        "p10_peak_import_kwh": p10_peak_import_kwh,
    }


def _execute_multi_tariff_worker(
    start_sim_dt_ts: float,
    pairing_rate_specs: list[dict[str, Any]],
    active_pairing_id: str,
    midnight_start_kwh: float,
    live_start_kwh: float,
    battery_capacity_kwh: float,
    floor_kwh: float,
    max_grid_charge_kwh: float,
    max_charge_rate_kw: float,
    max_export_rate_kw: float,
    efficiency_loss: float,
    arbitrage_margin_pct: float,
    wear_cost_p: float,
    gentle_offpeak_enabled: bool,
    offpeak_hold_hours: float,
    peak_arbitrage_enabled: bool,
    weekly_balance_needed: bool,
    load_horizon: list[float],
    solar_horizon: list[float],
    free_session_horizon: list[bool],
    free_overlap_hrs_horizon: list[float],
    free_cap_import_kwh_horizon: list[float],
    intelligent_slot_horizon: list[bool],
    t_now: int,
    t_now_rem_hrs: float,
    actual_spend_today_gbp: float,
    actual_rebate_today_gbp: float,
    actual_slots: list[dict[str, Any]],
    charge_grid_6x7: list[list[float]] | None = None,
    discharge_grid_6x7: list[list[float]] | None = None,
    batt_temp_horizon: list[float] | None = None,
    outdoor_temp_horizon: list[float] | None = None,
    thermal_model: dict[str, Any] | None = None,
    batt_temp_measured: bool = False,
    inverter_eff: float | None = None,
    battery_dc_rte: float | None = None,
    flex_export_bonus_p_horizon: list[float] | None = None,
    flex_power_up_mask: list[bool] | None = None,
    flex_power_down_mask: list[bool] | None = None,
    flex_vpp_yield_mask: list[bool] | None = None,
    flex_event_labels: list[str] | None = None,
    high_soc_dwell_penalty_p: float = 0.0,
    offpeak_charge_mode: str | None = None,
    dc_coupled_solar_clipping: bool = False,
    ac_export_cap_kw: float | None = None,
    neg_export_curtail_enabled: bool = False,
    neg_export_curtail_threshold_p: float = 0.0,
    slot_minutes: int = 30,
    capacity_ceiling_kw: float = 0.0,
    capacity_rate_minor_per_kw: float = 0.0,
    capacity_night_weight: float = 1.0,
    capacity_top_n: int = 1,
    solar_horizon_p10: list[float] | None = None,
    solar_horizon_p90: list[float] | None = None,
    load_horizon_p10: list[float] | None = None,
    stochastic_weights: tuple[float, float, float] | None = None,
    inverter_ac_cap_kw: float | None = None,
) -> dict[str, Any]:
    """Run unified 48h DP across all configured tariff pairings in an executor thread."""
    start_sim_dt = datetime.datetime.fromtimestamp(start_sim_dt_ts)
    sm = 15 if int(slot_minutes) == 15 else 30
    num_slots = (1440 // sm) * 2
    slot_hrs_base = sm / 60.0
    comparisons: dict[str, dict[str, Any]] = {}
    self_heating_pass_used = False
    active_temp_horizon = list(batt_temp_horizon) if batt_temp_horizon else [20.0] * num_slots
    tm = thermal_model if isinstance(thermal_model, dict) else {}
    can_self_heat = (
        batt_temp_measured
        and outdoor_temp_horizon is not None
        and int(tm.get("heat_samples_count", 0)) >= 3
        and float(tm.get("k_heat") or 0.0) > 0.0
        and min(active_temp_horizon) < 18.0
    )

    for spec in pairing_rate_specs:
        pid = str(spec["pairing_id"])
        res = _solve_single_pairing_dp(
            spec,
            start_sim_dt=start_sim_dt,
            midnight_start_kwh=midnight_start_kwh,
            live_start_kwh=live_start_kwh,
            battery_capacity_kwh=battery_capacity_kwh,
            floor_kwh=floor_kwh,
            max_grid_charge_kwh=max_grid_charge_kwh,
            max_charge_rate_kw=max_charge_rate_kw,
            max_export_rate_kw=max_export_rate_kw,
            efficiency_loss=efficiency_loss,
            arbitrage_margin_pct=arbitrage_margin_pct,
            wear_cost_p=wear_cost_p,
            gentle_offpeak_enabled=gentle_offpeak_enabled,
            offpeak_hold_hours=offpeak_hold_hours,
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
            is_active_pairing=(pid == active_pairing_id),
            actual_spend_today_gbp=actual_spend_today_gbp,
            actual_rebate_today_gbp=actual_rebate_today_gbp,
            actual_slots=actual_slots,
            charge_grid_6x7=charge_grid_6x7,
            discharge_grid_6x7=discharge_grid_6x7,
            batt_temp_horizon=active_temp_horizon,
            inverter_eff=inverter_eff,
            battery_dc_rte=battery_dc_rte,
            flex_export_bonus_p_horizon=flex_export_bonus_p_horizon,
            flex_power_up_mask=flex_power_up_mask,
            flex_power_down_mask=flex_power_down_mask,
            flex_vpp_yield_mask=flex_vpp_yield_mask,
            flex_event_labels=flex_event_labels,
            high_soc_dwell_penalty_p=high_soc_dwell_penalty_p,
            offpeak_charge_mode=offpeak_charge_mode,
            dc_coupled_solar_clipping=dc_coupled_solar_clipping,
            ac_export_cap_kw=ac_export_cap_kw,
            neg_export_curtail_enabled=neg_export_curtail_enabled,
            neg_export_curtail_threshold_p=neg_export_curtail_threshold_p,
            slot_minutes=sm,
            capacity_ceiling_kw=capacity_ceiling_kw,
            capacity_rate_minor_per_kw=capacity_rate_minor_per_kw,
            capacity_night_weight=capacity_night_weight,
            capacity_top_n=capacity_top_n,
            solar_horizon_p10=solar_horizon_p10 if pid == active_pairing_id else None,
            solar_horizon_p90=solar_horizon_p90 if pid == active_pairing_id else None,
            load_horizon_p10=load_horizon_p10 if pid == active_pairing_id else None,
            stochastic_weights=stochastic_weights if pid == active_pairing_id else None,
            inverter_ac_cap_kw=inverter_ac_cap_kw,
        )

        # Conditional Pass 2: roll pack self-heating forward along Pass 1 schedule when cold
        if can_self_heat and charge_grid_6x7 is not None:
            pwr_96 = [
                max(
                    abs(float(res["charge_sched"][i][1])) if i < len(res["charge_sched"]) else 0.0,
                    abs(float(res["export_sched"][i][1])) if i < len(res["export_sched"]) else 0.0,
                )
                for i in range(num_slots)
            ]
            warmed_horizon = project_battery_temp_horizon(
                active_temp_horizon[0],
                outdoor_temp_horizon,
                tm,
                power_kw_horizon=pwr_96,
                slot_hours=slot_hrs_base,
                num_slots=num_slots,
                is_measured=True,
            )
            rate_shifted = False
            for i in range(num_slots):
                if pwr_96[i] < 0.5:
                    continue
                r0 = interpolate_grid_kw(charge_grid_6x7, 65.0, active_temp_horizon[i], max_charge_rate_kw)
                r1 = interpolate_grid_kw(charge_grid_6x7, 65.0, warmed_horizon[i], max_charge_rate_kw)
                if abs(r1 - r0) >= max(0.15, r0 * 0.05):
                    rate_shifted = True
                    break
            if rate_shifted:
                res = _solve_single_pairing_dp(
                    spec,
                    start_sim_dt=start_sim_dt,
                    midnight_start_kwh=midnight_start_kwh,
                    live_start_kwh=live_start_kwh,
                    battery_capacity_kwh=battery_capacity_kwh,
                    floor_kwh=floor_kwh,
                    max_grid_charge_kwh=max_grid_charge_kwh,
                    max_charge_rate_kw=max_charge_rate_kw,
                    max_export_rate_kw=max_export_rate_kw,
                    efficiency_loss=efficiency_loss,
                    arbitrage_margin_pct=arbitrage_margin_pct,
                    wear_cost_p=wear_cost_p,
                    gentle_offpeak_enabled=gentle_offpeak_enabled,
                    offpeak_hold_hours=offpeak_hold_hours,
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
                    is_active_pairing=(pid == active_pairing_id),
                    actual_spend_today_gbp=actual_spend_today_gbp,
                    actual_rebate_today_gbp=actual_rebate_today_gbp,
                    actual_slots=actual_slots,
                    charge_grid_6x7=charge_grid_6x7,
                    discharge_grid_6x7=discharge_grid_6x7,
                    batt_temp_horizon=warmed_horizon,
                    inverter_eff=inverter_eff,
                    battery_dc_rte=battery_dc_rte,
                    flex_export_bonus_p_horizon=flex_export_bonus_p_horizon,
                    flex_power_up_mask=flex_power_up_mask,
                    flex_power_down_mask=flex_power_down_mask,
                    flex_vpp_yield_mask=flex_vpp_yield_mask,
                    flex_event_labels=flex_event_labels,
                    high_soc_dwell_penalty_p=high_soc_dwell_penalty_p,
                    offpeak_charge_mode=offpeak_charge_mode,
                    dc_coupled_solar_clipping=dc_coupled_solar_clipping,
                    ac_export_cap_kw=ac_export_cap_kw,
                    neg_export_curtail_enabled=neg_export_curtail_enabled,
                    neg_export_curtail_threshold_p=neg_export_curtail_threshold_p,
                    slot_minutes=sm,
                    capacity_ceiling_kw=capacity_ceiling_kw,
                    capacity_rate_minor_per_kw=capacity_rate_minor_per_kw,
                    capacity_night_weight=capacity_night_weight,
                    capacity_top_n=capacity_top_n,
                    solar_horizon_p10=solar_horizon_p10 if pid == active_pairing_id else None,
                    solar_horizon_p90=solar_horizon_p90 if pid == active_pairing_id else None,
                    load_horizon_p10=load_horizon_p10 if pid == active_pairing_id else None,
                    stochastic_weights=stochastic_weights if pid == active_pairing_id else None,
                    inverter_ac_cap_kw=inverter_ac_cap_kw,
                )
                if pid == active_pairing_id:
                    self_heating_pass_used = True
                    active_temp_horizon = warmed_horizon

        comparisons[pid] = res

    best_today_id = min(
        comparisons.keys(), key=lambda k: comparisons[k]["today_net_gbp"]
    )
    best_48h_id = min(
        comparisons.keys(), key=lambda k: comparisons[k]["total_48h_net_gbp"]
    )
    active_res = comparisons[active_pairing_id]

    summaries: list[dict[str, Any]] = []
    for pid, res in comparisons.items():
        summaries.append(
            {
                "pairing_id": pid,
                "label": res["label"],
                "short_label": res["short_label"],
                "supplier": res["supplier"],
                "is_active": res["is_active"],
                "today_net_gbp": res["today_net_gbp"],
                "tomorrow_net_gbp": res["tomorrow_net_gbp"],
                "total_48h_net_gbp": res["total_48h_net_gbp"],
                "today_energy_gbp": res["today_energy_gbp"],
                "standing_charge_gbp": res["standing_charge_gbp"],
                "carryover_kwh": res["carryover_kwh"],
                "carryover_note": res["carryover_note"],
                "import_source": res["import_source"],
                "export_source": res["export_source"],
                "import_is_dynamic": res["import_is_dynamic"],
                "export_is_dynamic": res["export_is_dynamic"],
                "forecast_slots_count": res["forecast_slots_count"],
                "weekly_balance_active": res["weekly_balance_active"],
                "is_best_today": pid == best_today_id,
                "is_best_48h": pid == best_48h_id,
            }
        )

    return {
        "comparisons": comparisons,
        "comparison_summaries": summaries,
        "active_pairing_id": active_pairing_id,
        "best_today_pairing_id": best_today_id,
        "best_48h_pairing_id": best_48h_id,
        "active_res": active_res,
        "self_heating_pass_used": self_heating_pass_used,
        "batt_temp_min_48h": round(min(active_temp_horizon), 1),
        "batt_temp_max_48h": round(max(active_temp_horizon), 1),
    }


async def async_run_simulation(
    coordinator: GridIQCoordinator,
    override_export_rates: dict[str, float] | list[float] | None = None,
    test_spike_preset: bool = False,
) -> None:
    """Resolve regional multi-supplier tariffs and run unified 48h DP in executor."""
    bench_start = time.time()
    now = dt_util.now().replace(tzinfo=None)
    start_sim_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    controls = coordinator.controls
    cfg = coordinator.config

    test_override_active = bool(test_spike_preset or override_export_rates)
    if test_override_active and controls.get("dispatcher_enable", True):
        _LOGGER.warning(
            "Refusing to run test rate override while GridIQ Dispatcher is ON. "
            "Pause GridIQ Dispatcher first to prevent accidental peak grid imports."
        )
        return

    active_pairing_id, pairing_ids = _resolve_active_and_compare_pairings(coordinator)
    region = str(cfg.get("tariff_region") or "C")
    enable_agile_forecast = bool(cfg.get("enable_agile_forecast", False))

    from ..adapters.tariffs.eu_spot_adapter import detect_active_slot_minutes

    active_slot_min = detect_active_slot_minutes(coordinator, base_date=start_sim_dt.date())
    slots_per_day = 1440 // active_slot_min
    num_slots = slots_per_day * 2
    base_slot_hrs = active_slot_min / 60.0
    slots_per_hr = 60 // active_slot_min

    is_offgrid_mode = bool(getattr(coordinator, "is_offgrid_mode", False))
    resolved_map: dict[str, ResolvedTariffRates] = {}
    if is_offgrid_mode:
        from .offgrid_generator import (
            build_offgrid_rate_spec,
            compute_auto_bulk_cutoff_soc,
            get_generator_rated_kw,
        )

        og_rates = build_offgrid_rate_spec(
            coordinator,
            start_sim_dt,
            num_slots=num_slots,
            slot_minutes=active_slot_min,
        )
        active_pairing_id = og_rates.pairing_id
        pairing_ids = [og_rates.pairing_id]
        resolved_map[active_pairing_id] = og_rates
    else:
        for pid in pairing_ids:
            resolved_map[pid] = resolve_pairing_rates(
                coordinator,
                pid,
                start_sim_dt,
                region=region,
                enable_agile_forecast=enable_agile_forecast,
                is_active_pairing=(pid == active_pairing_id),
                num_slots=num_slots,
                slot_minutes=active_slot_min,
            )

    if test_override_active:
        preset_map = dict(SPIKE_REPLAY_EXPORT_PRESET) if test_spike_preset else {}
        if isinstance(override_export_rates, dict):
            for k, v in override_export_rates.items():
                preset_map[str(k).strip()] = float(v)
        for pid, r_obj in resolved_map.items():
            if pid != active_pairing_id and not r_obj.export_is_dynamic:
                continue
            for idx in range(slots_per_day):
                slot_time = start_sim_dt + datetime.timedelta(minutes=active_slot_min * idx)
                if isinstance(override_export_rates, list) and idx < len(override_export_rates):
                    r_obj.export_p[idx] = float(override_export_rates[idx])
                else:
                    hhmm = slot_time.strftime("%H:%M")
                    if hhmm in preset_map:
                        r_obj.export_p[idx] = preset_map[hhmm]
                    elif test_spike_preset:
                        r_obj.export_p[idx] = 20.0
                r_obj.confirmed_export_mask[idx] = True
            for idx in range(slots_per_day, num_slots):
                r_obj.export_p[idx] = r_obj.export_p[idx - slots_per_day]
                r_obj.confirmed_export_mask[idx] = True

    active_rates = resolved_map[active_pairing_id]

    wear_cost_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    wear_cost_p = wear_cost_raw * 100.0 if wear_cost_raw < 1.0 else wear_cost_raw

    battery_cap_kwh, inverter_eff, battery_dc_rte = get_effective_split_efficiencies(
        coordinator
    )
    efficiency = round((inverter_eff * inverter_eff) * battery_dc_rte, 4)
    max_charge_kw = float(controls.get("max_charge_rate", 20.0))
    physical_export_cap_kw = max(
        0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    )
    max_export_kw = physical_export_cap_kw
    phase_count = 3.0 if getattr(coordinator, "is_three_phase", False) else 1.0
    persisted_ctrls = (
        (coordinator.storage.data or {}).get("persisted_controls") or {}
        if getattr(coordinator, "storage", None) is not None
        else {}
    )
    user_set_inv_ac = (
        CONF_INVERTER_OFFGRID_LIMIT_KW in (coordinator.config or {})
        or "inverter_offgrid_limit_kw" in persisted_ctrls
    )
    raw_per_phase_ac = float(
        controls.get("inverter_offgrid_limit_kw", DEFAULT_INVERTER_OFFGRID_LIMIT_KW)
        or DEFAULT_INVERTER_OFFGRID_LIMIT_KW
    )
    total_inv_ac_kw = raw_per_phase_ac * phase_count
    if not user_set_inv_ac and max_export_kw > 0.0:
        total_inv_ac_kw = max(total_inv_ac_kw, max_export_kw)
    inverter_ac_cap_kw: float | None = total_inv_ac_kw if total_inv_ac_kw > 0.0 else None
    dc_coupled_solar_clipping = (
        str(coordinator.config.get(CONF_PV_COUPLING, DEFAULT_PV_COUPLING)).strip().lower()
        == PV_COUPLING_DC
    )
    neg_export_curtail_enabled = bool(
        coordinator.config.get(
            CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
            DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
        )
    )
    neg_export_curtail_threshold_p = float(
        coordinator.config.get(
            CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
            DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
        )
    )
    batt_temp_c, batt_temp_measured = get_battery_temp_c(coordinator)
    charge_grid_6x7, discharge_grid_6x7, _, _, _, _ = build_effective_rate_grid(
        coordinator
    )
    outdoor_temp_horizon = await _async_build_outdoor_temp_horizon(
        coordinator, start_sim_dt, slot_minutes=active_slot_min
    )
    bl_state = coordinator.storage.data.get("battery_learning", {})
    thermal_model = (
        dict(bl_state.get("thermal_model") or {})
        if isinstance(bl_state, dict)
        else {}
    )
    batt_temp_horizon = project_battery_temp_horizon(
        batt_temp_c,
        outdoor_temp_horizon,
        thermal_model,
        slot_hours=base_slot_hrs,
        num_slots=num_slots,
        is_measured=batt_temp_measured,
    )
    arbitrage_margin_pct = float(controls.get("arbitrage_margin", 10.0))
    high_soc_dwell_penalty_p = max(
        0.0,
        float(
            controls.get(
                "high_soc_dwell_penalty", DEFAULT_HIGH_SOC_DWELL_PENALTY_P
            )
        ),
    )
    offpeak_charge_mode = resolve_offpeak_charge_mode(controls)
    gentle_offpeak_enabled = offpeak_charge_mode == "gentle"
    peak_arbitrage_enabled = bool(controls.get("peak_arbitrage_topup", False))
    free_cap_kwh = float(controls.get("free_energy_cap", 0.0))
    solar_estimate_mode = str(
        controls.get("solar_forecast_estimate", DEFAULT_SOLAR_FORECAST_ESTIMATE)
    )

    from .plan_overrides import get_active_plan_override

    from .dispatcher import _resolve_effective_hw_min_soc

    plan_ov = get_active_plan_override(coordinator, now=now)
    _, floor_pct = _resolve_effective_hw_min_soc(
        coordinator, float(controls.get("min_target_soc", 20.0))
    )
    if plan_ov and plan_ov.get("min_soc_floor_pct") is not None:
        floor_pct = max(floor_pct, float(plan_ov["min_soc_floor_pct"]))
    floor_kwh = (floor_pct / 100.0) * battery_cap_kwh

    raw_max_grid_soc = float(controls.get("max_grid_charge_soc", 95.0))
    if plan_ov and plan_ov.get("target_soc_pct") is not None:
        raw_max_grid_soc = max(raw_max_grid_soc, float(plan_ov["target_soc_pct"]))
    max_grid_soc = max(
        min(100.0, floor_pct + 5.0),
        min(100.0, raw_max_grid_soc),
    )
    charge_only_mode = bool(getattr(coordinator, "is_charge_only_mode", False))
    if is_offgrid_mode:
        max_export_kw = 0.0
        _og_bulk = compute_auto_bulk_cutoff_soc(coordinator, now=now)
        max_grid_soc = max(min(100.0, floor_pct + 5.0), min(max_grid_soc, float(_og_bulk["bulk_cutoff_soc"])))
        max_charge_kw = min(max_charge_kw, get_generator_rated_kw(coordinator))
    elif charge_only_mode or (plan_ov and plan_ov.get("block_export")):
        max_export_kw = 0.0
    max_grid_charge_kwh = (max_grid_soc / 100.0) * battery_cap_kwh

    weekly_balance_enabled = bool(controls.get("weekly_balance_enabled", True))
    solar_balanced_recently = _is_solar_balanced_recently(coordinator, now)
    weekly_balance_needed = weekly_balance_enabled and (not solar_balanced_recently)

    live_soc_raw = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    soc_cold_start_fallback = live_soc_raw is None
    live_start_pct = float(live_soc_raw) if live_soc_raw is not None else 50.0
    from .secondary_battery import get_composite_battery_params

    comp_batt = get_composite_battery_params(
        coordinator,
        primary_cap_kwh=battery_cap_kwh,
        primary_soc_pct=live_start_pct if not soc_cold_start_fallback else None,
        primary_max_charge_kw=max_charge_kw,
        primary_max_export_kw=max_export_kw,
        primary_inv_ac_kw=inverter_ac_cap_kw,
        primary_floor_pct=floor_pct,
    )
    if comp_batt["enabled"] and comp_batt["online"]:
        battery_cap_kwh = float(comp_batt["total_cap_kwh"])
        if comp_batt["composite_soc_pct"] is not None:
            live_start_pct = float(comp_batt["composite_soc_pct"])
        max_charge_kw = float(comp_batt["total_max_charge_kw"])
        inverter_ac_cap_kw = comp_batt["total_inv_ac_kw"]
        floor_pct = float(comp_batt["composite_floor_pct"])
        floor_kwh = (floor_pct / 100.0) * battery_cap_kwh
        max_grid_charge_kwh = (max_grid_soc / 100.0) * battery_cap_kwh
    live_start_kwh = (live_start_pct / 100.0) * battery_cap_kwh

    clock_slot = min(num_slots - 1, max(0, int((now.hour * 60 + now.minute) // active_slot_min)))
    midnight_start_pct = await _async_resolve_midnight_soc_pct(
        coordinator,
        start_sim_dt,
        live_start_pct,
        floor_pct,
        is_clock_midnight=(clock_slot == 0),
    )
    midnight_start_kwh = (midnight_start_pct / 100.0) * battery_cap_kwh

    spend_attrs = coordinator.data.get("daily_electricity_spend_attrs", {})
    native_spend = float(
        spend_attrs.get("import_cost_gbp")
        if isinstance(spend_attrs, dict) and spend_attrs.get("import_cost_gbp") is not None
        else (coordinator.data.get("daily_electricity_spend_gbp", 0.0) or 0.0)
    )
    native_rebate = float(coordinator.data.get("daily_electricity_rebate_gbp", 0.0) or 0.0)
    actual_spend_gbp = coordinator.get_float(CONF_ACTUAL_SPEND_TODAY, native_spend)
    actual_rebate_gbp = coordinator.get_float(CONF_ACTUAL_REBATE_TODAY, native_rebate)

    flex_events = get_effective_flexibility_events(coordinator, now=now)
    flex_payload = get_flexibility_payload(coordinator, now=now)
    coordinator.data["flexibility"] = flex_payload
    free_sessions = extract_free_energy_sessions(coordinator)
    free_session_horizon = [False] * num_slots
    free_overlap_hrs_horizon = [0.0] * num_slots
    free_cap_import_kwh_horizon = [0.0] * num_slots
    flex_export_bonus_p_horizon = [0.0] * num_slots
    flex_power_up_mask = [False] * num_slots
    flex_power_down_mask = [False] * num_slots
    flex_vpp_yield_mask = [False] * num_slots
    flex_event_labels = [""] * num_slots

    for idx in range(num_slots):
        slot_start = start_sim_dt + datetime.timedelta(minutes=active_slot_min * idx)
        slot_end = slot_start + datetime.timedelta(minutes=active_slot_min)
        covered_by_flex_up = False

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
                covered_by_flex_up = True
                flex_power_up_mask[idx] = True
                free_session_horizon[idx] = True
                free_overlap_hrs_horizon[idx] = min(
                    base_slot_hrs, max(free_overlap_hrs_horizon[idx], ov_hrs)
                )
                eff_ev_cap = resolve_session_import_cap_kwh(ev, free_cap_kwh)
                if eff_ev_cap > 0.0:
                    sess_hrs = max(0.0833, (ev.end - ev.start).total_seconds() / 3600.0)
                    capped_kw = min(
                        30.0, (eff_ev_cap * FREE_ENERGY_SAFETY_MARGIN) / sess_hrs
                    )
                    free_cap_import_kwh_horizon[idx] = capped_kw * ov_hrs
                else:
                    # Explicitly uncapped (e.g. Octopus Power Up or Axle Import)
                    free_cap_import_kwh_horizon[idx] = 0.0
            elif ev.direction == "power_down":
                flex_power_down_mask[idx] = True
                eff_bonus = (
                    float(ev.effective_reward_p_per_kwh)
                    if (
                        ev.provider == "octopus"
                        and ev.baseline_days_sampled >= 3
                        and ev.effective_reward_p_per_kwh is not None
                    )
                    else float(ev.reward_p_per_kwh)
                )
                flex_export_bonus_p_horizon[idx] = max(
                    flex_export_bonus_p_horizon[idx], eff_bonus
                )

        if not covered_by_flex_up:
            for s_start, s_end in free_sessions:
                ov_start = max(slot_start, s_start)
                ov_end = min(slot_end, s_end)
                if ov_end > ov_start:
                    ov_hrs = (ov_end - ov_start).total_seconds() / 3600.0
                    free_session_horizon[idx] = True
                    free_overlap_hrs_horizon[idx] = min(
                        base_slot_hrs, free_overlap_hrs_horizon[idx] + ov_hrs
                    )
                    if free_cap_kwh > 0.0:
                        sess_hrs = max(0.0833, (s_end - s_start).total_seconds() / 3600.0)
                        capped_kw = min(
                            30.0, (free_cap_kwh * FREE_ENERGY_SAFETY_MARGIN) / sess_hrs
                        )
                        free_cap_import_kwh_horizon[idx] += capped_kw * ov_hrs

    intelligent_slot_horizon = (
        [False] * num_slots
        if test_override_active
        else _extract_intelligent_dispatch_horizon(
            coordinator, start_sim_dt, clock_slot, slot_minutes=active_slot_min
        )
    )

    outdoor_hourly_48 = (
        [outdoor_temp_horizon[min(num_slots - 1, h * slots_per_hr)] for h in range(48)]
        if outdoor_temp_horizon and len(outdoor_temp_horizon) >= num_slots
        else None
    )
    house_load_hourly_48, load_model_meta = build_load_forecast_horizon(
        coordinator,
        start_sim_dt,
        hours=48,
        outdoor_temp_horizon_hourly=outdoor_hourly_48,
        now=now,
    )
    enable_hp_quarantine = coordinator.heat_pump_enabled and bool(
        controls.get("hp_quarantine", True)
    )
    hp_hourly_map: dict[str, float] = {}
    if enable_hp_quarantine:
        hp_rows = coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", [])
        for row in hp_rows:
            dt_obj = parse_local_naive(row.get("datetime"))
            if dt_obj:
                hp_hourly_map[dt_obj.strftime("%Y-%m-%d %H")] = float(
                    row.get("elec_demand_kwh", 0.0)
                )

    risk_mode, risk_weights = resolve_risk_scenario_weights(solar_estimate_mode)
    p10_load_scale = float(load_model_meta.get("p10_load_scale", 1.10) or 1.10)
    p10_load_buffer_pct = float(load_model_meta.get("p10_load_buffer_pct", 10.0) or 10.0)
    p10_load_source = str(load_model_meta.get("p10_load_source") or "default")
    p10_load_days_sampled = int(load_model_meta.get("p10_load_days_sampled", 0) or 0)

    def _extract_48h_pv(mode_override: str | None) -> list[float]:
        d0 = extract_solcast_hourly(
            coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True, estimate_mode=mode_override
        )
        d1 = extract_solcast_hourly(
            coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True, estimate_mode=mode_override
        )
        if sum(d1) == 0.0:
            d1 = list(d0)
        return d0 + d1

    if risk_weights is not None:
        solcast_hourly = _extract_48h_pv("P50 (Expected)")
    else:
        solcast_hourly = _extract_48h_pv(solar_estimate_mode)

    solcast_hourly_p10 = _extract_48h_pv("P10 (Conservative)")
    solcast_hourly_p90 = _extract_48h_pv("P90 (Optimistic)")

    has_native_solar_bands = any(
        abs(solcast_hourly[h] - solcast_hourly_p10[h]) > 0.03
        or abs(solcast_hourly_p90[h] - solcast_hourly[h]) > 0.03
        for h in range(48)
    )
    solar_bands_synthesized = False
    if not has_native_solar_bands and sum(solcast_hourly) > 0.2:
        solcast_hourly_p10 = [round(v * 0.85, 4) for v in solcast_hourly]
        solcast_hourly_p90 = [round(v * 1.15, 4) for v in solcast_hourly]
        solar_bands_synthesized = True

    load_horizon = [0.0] * num_slots
    load_horizon_p10 = [0.0] * num_slots
    solar_horizon = [0.0] * num_slots
    solar_horizon_p10 = [0.0] * num_slots
    solar_horizon_p90 = [0.0] * num_slots
    for idx in range(num_slots):
        slot_time = start_sim_dt + datetime.timedelta(minutes=active_slot_min * idx)
        hr_idx = min(47, idx // slots_per_hr)
        base_slot = float(house_load_hourly_48[hr_idx]) / float(slots_per_hr)
        hp_slot = (
            (hp_hourly_map.get(slot_time.strftime("%Y-%m-%d %H"), 0.0) / float(slots_per_hr))
            if enable_hp_quarantine
            else 0.0
        )
        load_horizon[idx] = base_slot + hp_slot
        load_horizon_p10[idx] = (base_slot * p10_load_scale) + hp_slot
        solar_horizon[idx] = solcast_hourly[hr_idx] / float(slots_per_hr)
        solar_horizon_p10[idx] = min(solar_horizon[idx], solcast_hourly_p10[hr_idx] / float(slots_per_hr))
        solar_horizon_p90[idx] = max(solar_horizon[idx], solcast_hourly_p90[hr_idx] / float(slots_per_hr))

    # Schedule forward-scheduled deferrable appliances (15m native) and add queued kWh into load_horizon
    try:
        from .deferrable_loads import schedule_deferrable_appliances

        _def_pa_soft = None
        _def_fuse_a = float(controls.get("main_fuse_amps", 0.0) or 0.0)
        if _def_fuse_a > 0.0:
            _def_pa_soft = (_def_fuse_a * 230.0 / 1000.0) * (1.0 - (float(controls.get("phase_assist_margin_pct", 10.0) or 10.0) / 100.0))
        _def_res = schedule_deferrable_appliances(
            coordinator,
            start_sim_dt=start_sim_dt,
            now=now,
            import_p_slots=active_rates.import_p[:num_slots],
            export_p_slots=active_rates.export_p[:num_slots],
            solar_kwh_slots=solar_horizon,
            base_load_kwh_slots=load_horizon,
            slot_minutes=active_slot_min,
            fuse_soft_phase_kw=_def_pa_soft,
            free_session_slots=free_session_horizon,
            intelligent_slots=intelligent_slot_horizon,
            flex_export_bonus_p_slots=flex_export_bonus_p_horizon,
            supports_smart_slots=bool(active_rates.supports_smart_slots),
            flex_event_labels=flex_event_labels,
            is_three_phase=bool(getattr(coordinator, "is_three_phase", False)),
        )
        _def_adds = _def_res.get("load_add_slots") or []
        for idx_d in range(min(num_slots, len(_def_adds))):
            add_kwh = float(_def_adds[idx_d] or 0.0)
            if add_kwh > 0.0:
                load_horizon[idx_d] += add_kwh
                load_horizon_p10[idx_d] += add_kwh
    except Exception as _def_err:  # noqa: BLE001
        _LOGGER.debug("GridIQ deferrable appliance scheduler skipped: %s", _def_err)

    t_now = 0 if test_override_active else clock_slot
    slot_sec = float(active_slot_min * 60)
    elapsed_in_slot_sec = ((now.minute % active_slot_min) * 60) + now.second
    t_now_rem_hrs = (
        base_slot_hrs
        if t_now == 0
        else max(0.05, min(base_slot_hrs, (slot_sec - elapsed_in_slot_sec) / 3600.0))
    )

    actual_slots = (
        empty_slot_actuals(slots_per_day)
        if (test_override_active or active_slot_min == 15)
        else await _async_resolve_today_slot_actuals(
            coordinator,
            start_sim_dt,
            t_now,
            active_rates,
            free_session_horizon,
            intelligent_slot_horizon,
        )
    )

    pairing_rate_specs = [
        {
            "pairing_id": r.pairing_id,
            "label": r.label,
            "short_label": r.short_label,
            "supplier": r.supplier,
            "region": r.region,
            "import_p": r.import_p,
            "export_p": r.export_p,
            "standing_charge_p": r.standing_charge_p,
            "offpeak_mask": r.offpeak_mask,
            "confirmed_import_mask": r.confirmed_import_mask,
            "confirmed_export_mask": r.confirmed_export_mask,
            "import_source": r.import_source,
            "export_source": r.export_source,
            "import_is_dynamic": r.import_is_dynamic,
            "export_is_dynamic": r.export_is_dynamic,
            "supports_smart_slots": r.supports_smart_slots,
            "forecast_slots_count": r.forecast_slots_count,
            "slot_minutes": r.slot_minutes,
        }
        for r in resolved_map.values()
    ]

    from .capacity_tariff import get_capacity_tariff_snapshot

    cap_snap = get_capacity_tariff_snapshot(coordinator)
    cap_dp_ceiling_kw = float(cap_snap["active_ceiling_kw"]) if cap_snap.get("enabled") else 0.0
    cap_dp_rate_minor = float(cap_snap.get("rate_minor_per_kw_month") or 0.0) if cap_snap.get("enabled") else 0.0
    cap_dp_night_weight = float(cap_snap.get("night_weight") or 1.0)
    cap_dp_top_n = int(cap_snap.get("top_n") or 1)

    sim = await coordinator.hass.async_add_executor_job(
        _execute_multi_tariff_worker,
        start_sim_dt.timestamp(),
        pairing_rate_specs,
        active_pairing_id,
        midnight_start_kwh,
        live_start_kwh,
        battery_cap_kwh,
        floor_kwh,
        max_grid_charge_kwh,
        max_charge_kw,
        max_export_kw,
        efficiency,
        arbitrage_margin_pct,
        wear_cost_p,
        gentle_offpeak_enabled,
        DEFAULT_OFFPEAK_HOLD_HOURS,
        peak_arbitrage_enabled,
        weekly_balance_needed,
        load_horizon,
        solar_horizon,
        free_session_horizon,
        free_overlap_hrs_horizon,
        free_cap_import_kwh_horizon,
        intelligent_slot_horizon,
        t_now,
        t_now_rem_hrs,
        actual_spend_gbp,
        actual_rebate_gbp,
        actual_slots,
        charge_grid_6x7,
        discharge_grid_6x7,
        batt_temp_horizon,
        outdoor_temp_horizon,
        thermal_model,
        batt_temp_measured,
        inverter_eff,
        battery_dc_rte,
        flex_export_bonus_p_horizon,
        flex_power_up_mask,
        flex_power_down_mask,
        flex_vpp_yield_mask,
        flex_event_labels,
        high_soc_dwell_penalty_p,
        offpeak_charge_mode,
        dc_coupled_solar_clipping,
        physical_export_cap_kw,
        neg_export_curtail_enabled,
        neg_export_curtail_threshold_p,
        active_slot_min,
        cap_dp_ceiling_kw,
        cap_dp_rate_minor,
        cap_dp_night_weight,
        cap_dp_top_n,
        solar_horizon_p10,
        solar_horizon_p90,
        load_horizon_p10,
        risk_weights,
        inverter_ac_cap_kw,
    )

    comparisons: dict[str, dict[str, Any]] = sim["comparisons"]
    active_res: dict[str, Any] = sim["active_res"]

    # Layer Joint 48h EV Charge Planner on top of Pass 1 House Battery DP (House DP First!)
    ev_plan_payload: dict[str, Any] | None = None
    if getattr(coordinator, "ev_enabled", False) and not test_override_active:
        from .ev_planner import plan_ev_48h

        ev_attrs_live = coordinator.data.get("ev_status_attrs")
        ev_connected_now = bool(isinstance(ev_attrs_live, dict) and ev_attrs_live.get("charger_connected"))
        det_vid = ev_attrs_live.get("detected_vehicle_id") if isinstance(ev_attrs_live, dict) else None
        is_guest_now = det_vid == "guest"
        det_veh_dict = None
        if ev_connected_now and det_vid and not is_guest_now and isinstance(ev_attrs_live, dict):
            for v in ev_attrs_live.get("vehicles") or []:
                if isinstance(v, dict) and str(v.get("id")) == str(det_vid):
                    det_veh_dict = v
                    break
        caps_live = ev_attrs_live.get("charger_capabilities") if isinstance(ev_attrs_live, dict) else {}
        ch_min_a = int((caps_live or {}).get("min_amps") or 6)
        ch_max_a = int((caps_live or {}).get("max_amps") or 32)
        sess_kwh_live = float(ev_attrs_live.get("session_kwh") or 0.0) if isinstance(ev_attrs_live, dict) else 0.0
        pass1_combined_rows = list(active_res.get("plan") or []) + list(active_res.get("plan_tomorrow") or [])
        active_spec = next(
            (s for s in pairing_rate_specs if s["pairing_id"] == active_pairing_id),
            pairing_rate_specs[0],
        )
        ev_plan_payload = plan_ev_48h(
            coordinator,
            now=now,
            start_sim_dt=start_sim_dt,
            slot_minutes=active_slot_min,
            t_now=t_now,
            import_p=active_spec["import_p"],
            export_p=active_spec["export_p"],
            offpeak_mask=active_spec["offpeak_mask"],
            free_session_horizon=free_session_horizon,
            intelligent_slot_horizon=intelligent_slot_horizon,
            solar_horizon=solar_horizon,
            load_horizon=load_horizon,
            outdoor_temp_horizon=outdoor_temp_horizon,
            pass1_rows=pass1_combined_rows,
            charger_connected=ev_connected_now,
            detected_veh=det_veh_dict,
            is_guest=is_guest_now,
            session_kwh=sess_kwh_live,
            charger_min_amps=ch_min_a,
            charger_max_amps=ch_max_a,
        )
        coordinator.data["ev_plan"] = ev_plan_payload
        coordinator.data["ev_planned_slot_active"] = bool(ev_plan_payload.get("active_now", False))

        slot_ev_solar_kw = ev_plan_payload.get("slot_ev_solar_kw") or []
        slot_ev_ac_out_peak_kw = ev_plan_payload.get("slot_ev_ac_out_peak_kw") or []
        needs_pass2 = bool(
            ev_plan_payload.get("active")
            and (
                any(x >= 0.1 for x in slot_ev_solar_kw)
                or any(x >= 0.1 for x in slot_ev_ac_out_peak_kw)
            )
        )
        if needs_pass2:
            p2_solar = [
                max(0.0, solar_horizon[i] - (slot_ev_solar_kw[i] * base_slot_hrs))
                if i < len(slot_ev_solar_kw)
                else solar_horizon[i]
                for i in range(num_slots)
            ]
            p2_load = [
                load_horizon[i] + (slot_ev_ac_out_peak_kw[i] * base_slot_hrs)
                if i < len(slot_ev_ac_out_peak_kw)
                else load_horizon[i]
                for i in range(num_slots)
            ]
            active_res = await coordinator.hass.async_add_executor_job(
                lambda: _solve_single_pairing_dp(
                    active_spec,
                    start_sim_dt=start_sim_dt,
                    midnight_start_kwh=midnight_start_kwh,
                    live_start_kwh=live_start_kwh,
                    battery_capacity_kwh=battery_cap_kwh,
                    floor_kwh=floor_kwh,
                    max_grid_charge_kwh=max_grid_charge_kwh,
                    max_charge_rate_kw=max_charge_kw,
                    max_export_rate_kw=max_export_kw,
                    efficiency_loss=efficiency,
                    arbitrage_margin_pct=arbitrage_margin_pct,
                    wear_cost_p=wear_cost_p,
                    gentle_offpeak_enabled=gentle_offpeak_enabled,
                    offpeak_hold_hours=DEFAULT_OFFPEAK_HOLD_HOURS,
                    peak_arbitrage_enabled=peak_arbitrage_enabled,
                    weekly_balance_needed=weekly_balance_needed,
                    load_horizon=p2_load,
                    solar_horizon=p2_solar,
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
                    offpeak_charge_mode=offpeak_charge_mode,
                    dc_coupled_solar_clipping=dc_coupled_solar_clipping,
                    ac_export_cap_kw=physical_export_cap_kw,
                    inverter_ac_cap_kw=inverter_ac_cap_kw,
                    neg_export_curtail_enabled=neg_export_curtail_enabled,
                    neg_export_curtail_threshold_p=neg_export_curtail_threshold_p,
                    slot_minutes=active_slot_min,
                    capacity_ceiling_kw=cap_dp_ceiling_kw,
                    capacity_rate_minor_per_kw=cap_dp_rate_minor,
                    capacity_night_weight=cap_dp_night_weight,
                    capacity_top_n=cap_dp_top_n,
                    solar_horizon_p10=[
                        max(0.0, solar_horizon_p10[i] - (slot_ev_solar_kw[i] * base_slot_hrs))
                        if i < len(slot_ev_solar_kw)
                        else solar_horizon_p10[i]
                        for i in range(num_slots)
                    ],
                    solar_horizon_p90=[
                        max(0.0, solar_horizon_p90[i] - (slot_ev_solar_kw[i] * base_slot_hrs))
                        if i < len(slot_ev_solar_kw)
                        else solar_horizon_p90[i]
                        for i in range(num_slots)
                    ],
                    load_horizon_p10=[
                        load_horizon_p10[i] + (slot_ev_ac_out_peak_kw[i] * base_slot_hrs)
                        if i < len(slot_ev_ac_out_peak_kw)
                        else load_horizon_p10[i]
                        for i in range(num_slots)
                    ],
                    stochastic_weights=risk_weights,
                )
            )
            comparisons[active_pairing_id] = active_res

        slot_ev_g = ev_plan_payload.get("slot_ev_grid_kw") or []
        slot_ev_s = ev_plan_payload.get("slot_ev_solar_kw") or []
        slot_ev_src = ev_plan_payload.get("slot_ev_source") or []
        for idx_r, row in enumerate(list(active_res.get("plan") or []) + list(active_res.get("plan_tomorrow") or [])):
            if idx_r < len(slot_ev_g):
                ev_kw_r = round(float(slot_ev_g[idx_r]) + float(slot_ev_s[idx_r]), 1)
                if ev_kw_r >= 0.5:
                    row["ev_kw"] = ev_kw_r
                    row["ev_source"] = str(slot_ev_src[idx_r] or "planned")
                    row["ev_vehicle"] = ev_plan_payload.get("vehicle_name")

    coordinator.data["tariff_comparisons"] = comparisons
    coordinator.data["active_tariff_rates"] = active_rates
    coordinator.data["soc_forecast_pct"] = active_res["end_of_day_soc_pct"]
    coordinator.data["soc_forecast_attrs"] = {
        "source": "48h_dp_simulator",
        "active_pairing_id": active_pairing_id,
        "active_pairing_label": active_res["label"],
        "solar_forecast_estimate": solar_estimate_mode,
        "end_of_day_soc_pct": active_res["end_of_day_soc_pct"],
        "end_of_48h_soc_pct": active_res["end_of_48h_soc_pct"],
        "min_soc_today_pct": active_res["min_soc_today_pct"],
        "max_soc_today_pct": active_res["max_soc_today_pct"],
        "carryover_kwh": active_res["carryover_kwh"],
        "last_recalculated": now.strftime("%H:%M"),
    }

    t1_res = (
        comparisons.get("octopus_iog__outgoing_fixed")
        or comparisons.get("octopus_go__outgoing_fixed")
        or active_res
    )
    t2_res = comparisons.get("octopus_agile__agile_out") or active_res
    t3_res = active_res

    min_p10_pct = active_res.get("min_soc_p10_pct")
    eod_p10_pct = active_res.get("end_of_day_soc_p10_pct")
    eod_p90_pct = active_res.get("end_of_day_soc_p90_pct")
    p10_peak_imp = float(active_res.get("p10_peak_import_kwh") or 0.0)
    if risk_weights is not None:
        w_lbl = f"{int(round(risk_weights[0]*100))}/{int(round(risk_weights[1]*100))}/{int(round(risk_weights[2]*100))}"
        m_lbl = "Cautious" if risk_mode == "stochastic_cautious" else "Balanced"
        p10_note = f" · Cloudy P10 min {min_p10_pct:.0f}%" if min_p10_pct is not None else ""
        risk_summary = (
            f"Stochastic {m_lbl} ({w_lbl}) · Auto P10 load +{p10_load_buffer_pct:.0f}% "
            f"({p10_load_source}){p10_note}"
        )
    else:
        risk_summary = f"Deterministic {solar_estimate_mode} (single trajectory)"

    duration_ms = round((time.time() - bench_start) * 1000.0, 1)
    coordinator.data["simulator_state"] = (
        "Test Replay" if test_override_active else "Calculated"
    )
    coordinator.data["simulator_attrs"] = {
        "last_recalculated": now.strftime("%H:%M"),
        "slot_minutes": active_slot_min,
        "slots_per_day": slots_per_day,
        "capacity_tariff_enabled": bool(cap_snap.get("enabled", False)),
        "capacity_peak_ceiling_kw": round(cap_dp_ceiling_kw, 2),
        "charge_only_mode": charge_only_mode,
        "execution_time_ms": duration_ms,
        "test_override_active": test_override_active,
        "peak_arbitrage_enabled": peak_arbitrage_enabled,
        "tariff_region": region,
        "agile_forecast_enabled": enable_agile_forecast,
        "solar_forecast_estimate": solar_estimate_mode,
        "max_grid_charge_soc": round(max_grid_soc, 1),
        "high_soc_dwell_penalty_p": round(high_soc_dwell_penalty_p, 2),
        "high_soc_dwell_threshold_pct": round(min(HIGH_SOC_DWELL_CAP_PCT, max_grid_soc), 1),
        "weekly_balance_enabled": weekly_balance_enabled,
        "solar_balanced_recently": solar_balanced_recently,
        "weekly_balance_scheduled": active_res["weekly_balance_active"],
        "active_pairing_id": active_pairing_id,
        "active_pairing_label": active_res["label"],
        "active_import_source": active_rates.import_source,
        "active_export_source": active_rates.export_source,
        "best_today_pairing_id": sim["best_today_pairing_id"],
        "best_48h_pairing_id": sim["best_48h_pairing_id"],
        "comparison_summaries": sim["comparison_summaries"],
        "active_track": "t3",
        "effective_battery_capacity_kwh": round(battery_cap_kwh, 2),
        "effective_round_trip_efficiency": round(efficiency, 4),
        "effective_inverter_efficiency": round(inverter_eff, 4),
        "effective_battery_dc_rte": round(battery_dc_rte, 4),
        "battery_soc_cold_start_fallback": soc_cold_start_fallback,
        "battery_temp_c": round(batt_temp_c, 1),
        "battery_temp_measured": batt_temp_measured,
        "battery_temp_min_48h": sim.get("batt_temp_min_48h", round(batt_temp_c, 1)),
        "battery_temp_max_48h": sim.get("batt_temp_max_48h", round(batt_temp_c, 1)),
        "self_heating_pass_used": bool(sim.get("self_heating_pass_used", False)),
        "midnight_start_soc_pct": round(midnight_start_pct, 1),
        "end_of_day_soc_pct": active_res["end_of_day_soc_pct"],
        "end_of_48h_soc_pct": active_res["end_of_48h_soc_pct"],
        "has_tomorrow_export_rates": active_rates.has_tomorrow_export_confirmed,
        "has_tomorrow_import_rates": active_rates.has_tomorrow_import_confirmed,
        "free_energy_sessions_count": len(free_sessions),
        "flexibility_events": list(flex_payload.get("events") or []),
        "flexibility_active_count": int(flex_payload.get("active_count", 0)),
        "free_energy_import_cap_kwh": free_cap_kwh,
        "peak_charge_trigger_p": active_res["peak_charge_trigger_p"],
        "break_even_export_p": active_res["break_even_export_p"],
        "wear_cost_p": round(wear_cost_p, 2),
        "offpeak_charge_mode": offpeak_charge_mode,
        "load_day_type": load_model_meta["active_day_type"],
        "load_drift_factor": load_model_meta["drift"]["factor"],
        "load_thermal_active": load_model_meta["thermal"]["active"],
        "gentle_offpeak_enabled": gentle_offpeak_enabled,
        "offpeak_hold_hours": DEFAULT_OFFPEAK_HOLD_HOURS,
        "active_track_actual_slots_used": active_res["actual_slots_used"],
        "risk_optimization_mode": risk_mode,
        "risk_weights": list(risk_weights) if risk_weights is not None else None,
        "p10_load_scale": p10_load_scale,
        "p10_load_buffer_pct": p10_load_buffer_pct,
        "p10_load_source": p10_load_source,
        "p10_load_days_sampled": p10_load_days_sampled,
        "solar_bands_synthesized": solar_bands_synthesized,
        "min_soc_p10_pct": min_p10_pct,
        "end_of_day_soc_p10_pct": eod_p10_pct,
        "end_of_day_soc_p90_pct": eod_p90_pct,
        "p10_peak_import_kwh": round(p10_peak_imp, 2),
        "risk_summary": risk_summary,
        "active_soc": active_res["soc"],
        "active_soc_p10": active_res.get("soc_p10") or [],
        "active_soc_p90": active_res.get("soc_p90") or [],
        "active_power": active_res["power"],
        "active_cost_running": active_res["cost_running"],
        "active_plan": active_res["plan"],
        "active_plan_tomorrow": active_res["plan_tomorrow"],
        "active_charge_sched": active_res["charge_sched"],
        "active_export_sched": active_res["export_sched"],
        "igo_outgoing_octopus_net_pounds": t1_res["today_net_gbp"],
        "agile_import_output_net_pounds": t2_res["today_net_gbp"],
        "igo_agile_output_hybrid_net_pounds": t3_res["today_net_gbp"],
        "t3_soc": t3_res["soc"],
        "t3_power": t3_res["power"],
        "t3_cost_running": t3_res["cost_running"],
        "t3_plan": t3_res["plan"],
        "t3_plan_tomorrow": t3_res["plan_tomorrow"],
        "t3_charge_sched": t3_res["charge_sched"],
        "t3_export_sched": t3_res["export_sched"],
        "ev_plan": (
            {
                "active": ev_plan_payload.get("active", False),
                "plugged_in": ev_plan_payload.get("plugged_in", False),
                "active_now": ev_plan_payload.get("active_now", False),
                "vehicle_name": ev_plan_payload.get("vehicle_name"),
                "ready_by_label": ev_plan_payload.get("ready_by_label"),
                "planned_kwh": ev_plan_payload.get("planned_kwh", 0.0),
                "shortfall_kwh": ev_plan_payload.get("shortfall_kwh", 0.0),
                "est_cost_gbp": ev_plan_payload.get("est_cost_gbp", 0.0),
                "avg_rate_p": ev_plan_payload.get("avg_rate_p"),
                "summary": ev_plan_payload.get("summary", ""),
                "next_cheapest_preview": ev_plan_payload.get("next_cheapest_preview"),
            }
            if isinstance(ev_plan_payload, dict)
            else None
        ),
    }
