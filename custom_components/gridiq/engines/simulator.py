"""48-hour 3-track dynamic programming tariff simulator (executor-offloaded)."""

from __future__ import annotations

import datetime
from functools import partial
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_BATTERY_SOC,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_OFFPEAK_HOLD_HOURS,
)
from .battery_learner import get_effective_battery_params
from .billing import _trapezoid_split_kwh, empty_slot_actuals
from .helpers import (
    extract_free_energy_sessions,
    extract_rates_lookup,
    extract_solcast_hourly,
    get_offpeak_windows,
    is_dt_in_offpeak,
    parse_local_naive,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)
FREE_ENERGY_SAFETY_MARGIN = 0.97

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


def _extract_intelligent_dispatch_horizon(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    clock_slot: int,
) -> list[bool]:
    """Identify 30-min slots overlapping Intelligent Octopus Go smart dispatch windows."""
    horizon = [False] * 96
    intel_eid = _get_entity_id_safe(coordinator, CONF_INTELLIGENT_DISPATCHING)
    if not intel_eid:
        return horizon

    st = coordinator.hass.states.get(intel_eid)
    if not st:
        return horizon

    if str(st.state).strip().lower() == "on" and 0 <= clock_slot < 96:
        horizon[clock_slot] = True

    attrs = st.attributes or {}
    windows: list[tuple[datetime.datetime, datetime.datetime]] = []
    for attr_key in ("planned_dispatches", "completed_dispatches", "dispatches"):
        items = attrs.get(attr_key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            s_dt = parse_local_naive(item.get("start") or item.get("valid_from"))
            e_dt = parse_local_naive(item.get("end") or item.get("valid_to"))
            if s_dt and e_dt and e_dt > s_dt:
                windows.append((s_dt, e_dt))

    if windows:
        for idx in range(96):
            slot_start = start_sim_dt + datetime.timedelta(minutes=30 * idx)
            slot_end = slot_start + datetime.timedelta(minutes=30)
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
    active_track: str,
    go_peak_p: float,
    go_offpeak_p: float,
    outgoing_flat_p: float,
    agile_imp_horizon: list[float],
    agile_exp_horizon: list[float],
    free_session_horizon: list[bool],
    intelligent_slot_horizon: list[bool],
    offpeak_windows: list[dict[str, Any]],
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
    pwr_eid = _get_entity_id_safe(coordinator, CONF_GRID_POWER)
    soc_eid = _get_entity_id_safe(coordinator, CONF_BATTERY_SOC)
    intel_eid = _get_entity_id_safe(coordinator, CONF_INTELLIGENT_DISPATCHING)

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
            slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * i)
            is_offpeak = is_dt_in_offpeak(slot_dt, offpeak_windows)
            is_free = free_session_horizon[i]
            is_intel = (not is_offpeak) and (not is_free) and (
                intelligent_slot_horizon[i] or intel_by_slot[i]
            )

            if active_track == "t2":
                imp_p = 0.0 if is_free else agile_imp_horizon[i]
                exp_p = agile_exp_horizon[i]
                imp_mode = "Free Energy" if is_free else "Agile Import"
            elif active_track == "t3":
                if is_free:
                    imp_p, imp_mode = 0.0, "Free Energy"
                elif is_offpeak:
                    imp_p, imp_mode = go_offpeak_p, "Scheduled Off-Peak"
                elif is_intel:
                    imp_p, imp_mode = go_offpeak_p, "Intelligent Smart Slot"
                else:
                    imp_p, imp_mode = go_peak_p, "Peak"
                exp_p = agile_exp_horizon[i]
            else:
                if is_free:
                    imp_p, imp_mode = 0.0, "Free Energy"
                elif is_offpeak:
                    imp_p, imp_mode = go_offpeak_p, "Scheduled Off-Peak"
                elif is_intel:
                    imp_p, imp_mode = go_offpeak_p, "Intelligent Smart Slot"
                else:
                    imp_p, imp_mode = go_peak_p, "Peak"
                exp_p = outgoing_flat_p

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


def _execute_simulation_worker(
    start_sim_dt_ts: float,
    midnight_start_kwh: float,
    live_start_kwh: float,
    target_charge_kwh: float,
    target_charge_soc: float,
    battery_capacity_kwh: float,
    floor_kwh: float,
    max_charge_rate_kw: float,
    max_export_rate_kw: float,
    efficiency_loss: float,
    go_peak_p: float,
    go_offpeak_p: float,
    outgoing_flat_export_p: float,
    arbitrage_margin_pct: float,
    wear_cost_p: float,
    gentle_offpeak_enabled: bool,
    offpeak_hold_hours: float,
    offpeak_windows: list[dict[str, Any]],
    peak_arbitrage_enabled: bool,
    load_horizon: list[float],
    solar_horizon: list[float],
    agile_imp_horizon: list[float],
    agile_exp_horizon: list[float],
    free_session_horizon: list[bool],
    free_overlap_hrs_horizon: list[float],
    free_cap_import_kwh_horizon: list[float],
    intelligent_slot_horizon: list[bool],
    dynamic_export_threshold: float,
    cheap_or_free_slots: list[tuple[float, int]],
    t_now: int,
    t_now_rem_hrs: float,
    active_track: str,
    actual_spend_today_gbp: float,
    actual_rebate_today_gbp: float,
    actual_slots: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run 96-slot (48h) multi-track simulation in a background worker thread."""
    start_sim_dt = datetime.datetime.fromtimestamp(start_sim_dt_ts)
    is_midday_replan = t_now > 0
    actual_net_spend_pence = (actual_spend_today_gbp - actual_rebate_today_gbp) * 100.0
    has_actual_billing = (actual_spend_today_gbp > 0.0) or (actual_rebate_today_gbp > 0.0)
    actual_slots_count = sum(
        1 for i in range(min(48, t_now)) if actual_slots[i].get("has_data")
    )
    has_complete_slot_actuals = is_midday_replan and (actual_slots_count == min(48, t_now))

    # Precompute extended off-peak flags (-48..144) so midnight/horizon boundary blocks
    # know their true start/end times and 1-hour balancing hold windows cleanly.
    offpeak_ext: dict[int, bool] = {
        i: is_dt_in_offpeak(
            start_sim_dt + datetime.timedelta(minutes=30 * i), offpeak_windows
        )
        for i in range(-48, 145)
    }
    offpeak_horizon: list[bool] = [offpeak_ext[i] for i in range(96)]

    hold_slots_cfg = max(0, int(round(offpeak_hold_hours * 2.0)))
    offpeak_block_meta: list[tuple[int, int, int] | None] = [None] * 96
    for i in range(96):
        if not offpeak_horizon[i]:
            continue
        b_start = i
        while b_start > -48 and offpeak_ext.get(b_start - 1, False):
            b_start -= 1
        b_end = i + 1
        while b_end < 144 and offpeak_ext.get(b_end, False):
            b_end += 1
        total_slots = b_end - b_start
        # Apply 1-hour balancing hold on main blocks >= 3.0 hours (6 slots); skip on short slots
        eff_hold = hold_slots_cfg if total_slots >= 6 else 0
        bulk_end = max(b_start + 1, b_end - eff_hold)
        offpeak_block_meta[i] = (b_start, b_end, bulk_end)

    def _slot_hhmm(slot_idx: int) -> str:
        return (start_sim_dt + datetime.timedelta(minutes=30 * slot_idx)).strftime("%H:%M")

    def _compute_offpeak_charge_kw(
        idx_slot: int,
        current_soc_kwh: float,
        target_kwh: float,
        slot_hrs: float,
    ) -> tuple[float, bool]:
        """Return (charge_rate_kw, in_balancing_hold) for a scheduled off-peak slot."""
        meta = offpeak_block_meta[idx_slot]
        if not gentle_offpeak_enabled or meta is None:
            return max_charge_rate_kw, False
        _, b_end, bulk_end = meta
        in_hold = (bulk_end < b_end) and (idx_slot >= bulk_end)
        if in_hold:
            # Final 1h balancing/absorption hold: maintain target SoC smoothly
            return max_charge_rate_kw, True
        if (target_kwh - current_soc_kwh) <= 0.05:
            return 0.0, False
        rem_bulk_slots = max(1, bulk_end - idx_slot)
        rem_bulk_hrs = slot_hrs + 0.5 * max(0, rem_bulk_slots - 1)
        net_bulk_load = 0.0
        for k in range(idx_slot, bulk_end):
            k_idx = k if k < 96 else (48 + (k % 48))
            frac_k = (slot_hrs / 0.5) if k == idx_slot else 1.0
            net_bulk_load += max(
                0.0, (load_horizon[k_idx] - solar_horizon[k_idx]) * frac_k
            )
        dc_needed = max(0.0, (target_kwh - current_soc_kwh) + net_bulk_load)
        ac_needed_kw = (dc_needed / efficiency_loss) / max(0.25, rem_bulk_hrs)
        return min(max_charge_rate_kw, max(2.0, ac_needed_kw)), False

    def _actual_slot_metrics(
        idx: int,
        slot_time: datetime.datetime,
        import_p: float,
        export_p: float,
        fallback_soc_kwh: float,
        pv_kwh: float,
        load_kwh: float,
        is_offpeak: bool,
        track_id: str,
    ) -> tuple[float, float, dict[str, Any], float, float, float]:
        """Build actual past slot row/cost/power from recorded meter data."""
        rec = actual_slots[idx]
        act_imp_kwh = float(rec.get("import_kwh", 0.0))
        act_exp_kwh = float(rec.get("export_kwh", 0.0))
        act_imp_gbp = float(rec.get("import_gbp", 0.0))
        act_exp_gbp = float(rec.get("export_gbp", 0.0))
        act_cost_pence = (act_imp_gbp - act_exp_gbp) * 100.0

        start_soc_pct = (
            round(float(rec["start_soc"]), 1)
            if rec.get("start_soc") is not None
            else round((fallback_soc_kwh / battery_capacity_kwh) * 100.0, 1)
        )
        end_soc_kwh = (
            (float(rec["end_soc"]) / 100.0) * battery_capacity_kwh
            if rec.get("end_soc") is not None
            else fallback_soc_kwh
        )

        avg_exp_kw = round(act_exp_kwh * 2.0, 1)
        avg_imp_kw = round(act_imp_kwh * 2.0, 1)

        if avg_exp_kw >= 0.5 and act_exp_kwh >= act_imp_kwh:
            state_lbl = "📤"
            active_kw = avg_exp_kw
        elif avg_imp_kw >= 0.5:
            state_lbl = "📥"
            active_kw = avg_imp_kw
        else:
            state_lbl = "─"
            active_kw = 0.0

        eff_imp_p = (
            (act_imp_gbp / act_imp_kwh) * 100.0
            if act_imp_kwh > 0.05 and act_imp_gbp >= 0.0
            else None
        )
        rec_mode = str(rec.get("import_mode") or "")

        if rec_mode == "Free Energy" or free_session_horizon[idx]:
            window_type = "free"
        elif "Intelligent" in rec_mode or (
            track_id != "t2" and (not is_offpeak) and intelligent_slot_horizon[idx]
        ):
            window_type = "intelligent"
        elif is_offpeak or "Off-Peak" in rec_mode:
            window_type = "offpeak"
        elif state_lbl == "📥" and eff_imp_p is not None and eff_imp_p <= 0.1:
            window_type = "free"
        elif (
            state_lbl == "📥"
            and track_id != "t2"
            and eff_imp_p is not None
            and eff_imp_p <= (go_offpeak_p + 1.5)
        ):
            window_type = "intelligent"
        elif state_lbl == "📥":
            window_type = "peak_topup" if track_id != "t2" else "offpeak"
        else:
            window_type = "peak"

        if eff_imp_p is not None:
            display_import_p = round(eff_imp_p, 2)
        elif rec.get("import_rate_p") is not None:
            display_import_p = round(float(rec["import_rate_p"]), 2)
        elif window_type == "free":
            display_import_p = 0.0
        elif window_type == "intelligent":
            display_import_p = round(go_offpeak_p, 2)
        else:
            display_import_p = round(import_p, 2)

        if state_lbl == "📥":
            if window_type in ("free", "intelligent"):
                limit_val: int | str = 100
            elif window_type == "offpeak":
                limit_val = int(target_charge_soc)
            else:
                limit_val = ""
        else:
            limit_val = ""

        if state_lbl == "📤":
            reason_txt = (
                f"Metered export {avg_exp_kw:.1f} kW ({act_exp_kwh:.2f} kWh) @ {export_p:.1f}p/kWh"
            )
        elif state_lbl == "📥":
            if window_type == "free":
                reason_txt = (
                    f"Metered Free Energy charge {avg_imp_kw:.1f} kW ({act_imp_kwh:.2f} kWh) @ 0.0p/kWh"
                )
            elif window_type == "intelligent":
                reason_txt = (
                    f"Metered Intelligent Go Smart Slot {avg_imp_kw:.1f} kW ({act_imp_kwh:.2f} kWh) @ {display_import_p:.1f}p/kWh"
                )
            elif window_type == "offpeak":
                reason_txt = (
                    f"Metered off-peak charge {avg_imp_kw:.1f} kW ({act_imp_kwh:.2f} kWh) @ {display_import_p:.1f}p/kWh"
                )
            else:
                reason_txt = (
                    f"Metered daytime arbitrage top-up {avg_imp_kw:.1f} kW ({act_imp_kwh:.2f} kWh) @ {display_import_p:.1f}p/kWh"
                )
        else:
            reason_txt = "Metered idle / self-consumption window"

        row = {
            "time": slot_time.strftime("%a %H:%M"),
            "import_p": display_import_p,
            "export_p": round(export_p, 2),
            "state": state_lbl,
            "kw": active_kw,
            "limit": limit_val,
            "window_type": window_type,
            "peak_charge": (state_lbl == "📥") and (window_type == "peak_topup"),
            "offpeak_hold": False,
            "reason": reason_txt,
            "pv": round(pv_kwh, 2),
            "load": round(load_kwh, 2),
            "soc": start_soc_pct,
            "cost": 0.0,
            "total": 0.0,
            "actual": True,
            "actual_import_kwh": round(act_imp_kwh, 3),
            "actual_export_kwh": round(act_exp_kwh, 3),
        }
        net_power_kw = round(avg_exp_kw - avg_imp_kw, 2)
        chg_sched_kw = avg_imp_kw if state_lbl == "📥" else 0.0
        exp_sched_kw = round(-avg_exp_kw, 1) if state_lbl == "📤" else 0.0
        return act_cost_pence, end_soc_kwh, row, net_power_kw, chg_sched_kw, exp_sched_kw

    def _elapsed_slot_cost_pence(idx: int) -> float:
        """Return already-incurred net cost (pence) for the elapsed part of slot t_now."""
        if 0 <= idx < len(actual_slots) and actual_slots[idx].get("has_data"):
            rec = actual_slots[idx]
            return (float(rec.get("import_gbp", 0.0)) - float(rec.get("export_gbp", 0.0))) * 100.0
        return 0.0

    # 0. Precompute Dynamic Reserve Runway Floors across all 96 half-hour slots
    runway_floor_kwh = [floor_kwh] * 96
    for t in range(96):
        if offpeak_horizon[t] or free_session_horizon[t]:
            runway_floor_kwh[t] = floor_kwh
            continue
        day_end = 48 if t < 48 else 96
        horizon_slot = max(t, day_end - 1)
        for s in range(t + 1, min(96, t + 48)):
            if offpeak_horizon[s] or free_session_horizon[s]:
                horizon_slot = s
                break
        if t < horizon_slot:
            unserved = sum(
                max(0.0, load_horizon[k] - solar_horizon[k])
                for k in range(t, horizon_slot)
            )
            runway_floor_kwh[t] = min(
                battery_capacity_kwh, floor_kwh + (unserved / efficiency_loss)
            )

    # -------------------------------------------------------------------------
    # TRACK 1: BASELINE (CONFIGURED OFF-PEAK + OUTGOING FLAT EXPORT)
    # -------------------------------------------------------------------------
    snap_t1 = is_midday_replan and active_track == "t1"
    soc_track1 = midnight_start_kwh
    billing_peak_load = [load_horizon[s] for s in range(48) if not offpeak_horizon[s]]
    billing_peak_solar = [solar_horizon[s] for s in range(48) if not offpeak_horizon[s]]
    daytime_hours = len(billing_peak_load) * 0.5
    surplus_baseline = (
        target_charge_kwh + sum(billing_peak_solar) - sum(billing_peak_load) - floor_kwh
    )
    static_discharge_kw = (
        max(0.0, min(max_export_rate_kw, surplus_baseline / daytime_hours))
        if daytime_hours > 0
        else 0.0
    )

    if snap_t1 and t_now < 48:
        rem_peak_slots = [s for s in range(t_now, 48) if not offpeak_horizon[s]]
        rem_hrs = sum(t_now_rem_hrs if s == t_now else 0.5 for s in rem_peak_slots)
        if rem_hrs > 0.0:
            rem_load = sum(
                load_horizon[s] * (t_now_rem_hrs / 0.5 if s == t_now else 1.0)
                for s in rem_peak_slots
            )
            rem_solar = sum(
                solar_horizon[s] * (t_now_rem_hrs / 0.5 if s == t_now else 1.0)
                for s in rem_peak_slots
            )
            rem_surplus = live_start_kwh + rem_solar - rem_load - floor_kwh
            static_discharge_kw_live = max(
                0.0, min(max_export_rate_kw, rem_surplus / rem_hrs)
            )
        else:
            static_discharge_kw_live = 0.0
    else:
        static_discharge_kw_live = static_discharge_kw

    t1_raw_costs = [0.0] * 96
    t1_rows: list[dict[str, Any]] = []
    t1_soc: list[list[Any]] = []
    t1_power: list[list[Any]] = []

    for idx in range(96):
        slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        epoch_ms = int(slot_time.timestamp() * 1000)
        is_offpeak = offpeak_horizon[idx]
        is_free = free_session_horizon[idx]
        is_intelligent = (not is_offpeak) and (not is_free) and intelligent_slot_horizon[idx]
        price_rate = (
            0.0 if is_free else (go_offpeak_p if (is_offpeak or is_intelligent) else go_peak_p)
        )

        if snap_t1 and idx < t_now and idx < 48 and actual_slots[idx].get("has_data"):
            cost_p, end_soc, row, net_kw, _, _ = _actual_slot_metrics(
                idx,
                slot_time,
                price_rate,
                outgoing_flat_export_p,
                soc_track1,
                solar_horizon[idx],
                load_horizon[idx],
                is_offpeak,
                track_id="t1",
            )
            soc_track1 = end_soc
            t1_raw_costs[idx] = cost_p
            t1_soc.append([epoch_ms, row["soc"]])
            t1_rows.append(row)
            t1_power.append([epoch_ms, net_kw])
            continue

        if snap_t1 and idx == t_now:
            soc_track1 = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_t1 and idx == t_now) else 0.5
        frac_rem = slot_hrs / 0.5

        slot_start_pct = round((soc_track1 / battery_capacity_kwh) * 100.0, 1)
        t1_soc.append([epoch_ms, slot_start_pct])

        load = load_horizon[idx] * frac_rem
        solar = solar_horizon[idx] * frac_rem
        grid_imp = 0.0
        grid_exp = 0.0
        act_chg = 0.0
        act_dis = 0.0

        is_cheap_chg = is_offpeak or is_intelligent or is_free
        cap_t1 = battery_capacity_kwh if (is_intelligent or is_free) else target_charge_kwh
        in_hold_t1 = False
        if is_offpeak:
            chg_rate_kw, in_hold_t1 = _compute_offpeak_charge_kw(
                idx, soc_track1, cap_t1, slot_hrs
            )
        else:
            chg_rate_kw = max_charge_rate_kw

        forced_chg = (
            min(
                chg_rate_kw * slot_hrs,
                max(0.0, (cap_t1 - soc_track1) / efficiency_loss),
            )
            if (is_cheap_chg and cap_t1 > soc_track1)
            else 0.0
        )
        headroom_t1 = max(0.0, soc_track1 - runway_floor_kwh[idx])
        eff_dis_kw = static_discharge_kw_live if (snap_t1 and idx < 48) else static_discharge_kw
        forced_exp = 0.0 if is_cheap_chg else min(eff_dis_kw * slot_hrs, headroom_t1)

        if forced_chg > 0:
            act_chg = min(forced_chg * efficiency_loss, battery_capacity_kwh - soc_track1)
            soc_track1 += act_chg
            grid_imp += act_chg / efficiency_loss

        if forced_exp > 0:
            act_dis = min(forced_exp, headroom_t1)
            soc_track1 -= act_dis
            grid_exp += act_dis

        net_house = solar - load
        if net_house > 0:
            sol_bat = min(net_house, battery_capacity_kwh - soc_track1)
            soc_track1 += sol_bat
            grid_exp += net_house - sol_bat
        else:
            bat_house = min(abs(net_house), max(0.0, soc_track1 - floor_kwh))
            soc_track1 -= bat_house
            grid_imp += abs(net_house) - bat_house

        elapsed_p = _elapsed_slot_cost_pence(idx) if (snap_t1 and idx == t_now) else 0.0
        t1_raw_costs[idx] = (
            elapsed_p + (grid_imp * price_rate) - (grid_exp * outgoing_flat_export_p)
        )

        dis_kw_rate = (act_dis / slot_hrs) if act_dis > 0.02 else 0.0
        chg_kw_rate = ((act_chg / efficiency_loss) / slot_hrs) if act_chg > 0.02 else 0.0
        state_lbl = (
            "📥" if chg_kw_rate >= 0.5 else ("📤" if dis_kw_rate >= 1.0 else "─")
        )
        active_kw = (
            round(dis_kw_rate, 1)
            if dis_kw_rate >= 0.5
            else (round(chg_kw_rate, 1) if chg_kw_rate >= 0.5 else 0.0)
        )
        t1_win = (
            "free"
            if is_free
            else ("intelligent" if is_intelligent else ("offpeak" if is_offpeak else "peak"))
        )

        if state_lbl == "📤":
            t1_reason = (
                f"Flat Outgoing export ({active_kw:.1f} kW @ {outgoing_flat_export_p:.1f}p/kWh) "
                f"above {round((runway_floor_kwh[idx]/battery_capacity_kwh)*100)}% runway floor"
            )
        elif state_lbl == "📥":
            if is_free:
                t1_reason = f"Free Electricity window (0.0p) — charging at {active_kw:.1f} kW toward 100%"
            elif is_intelligent:
                t1_reason = f"Intelligent Go Smart Slot ({price_rate:.1f}p) — charging at {active_kw:.1f} kW toward 100%"
            elif in_hold_t1 and offpeak_block_meta[idx] is not None:
                _, b_end, bulk_end = offpeak_block_meta[idx]
                t1_reason = (
                    f"1h cell-balancing hold ({_slot_hhmm(bulk_end)}–{_slot_hhmm(b_end)}) — "
                    f"maintaining {int(target_charge_soc)}% SoC ({active_kw:.1f} kW float)"
                )
            elif gentle_offpeak_enabled and offpeak_block_meta[idx] is not None:
                _, b_end, bulk_end = offpeak_block_meta[idx]
                hold_note = (
                    f" for 1h balance hold until {_slot_hhmm(b_end)}"
                    if bulk_end < b_end
                    else ""
                )
                t1_reason = (
                    f"Gentle off-peak spread ({active_kw:.1f} kW @ {price_rate:.1f}p) — "
                    f"targets {int(target_charge_soc)}% by {_slot_hhmm(bulk_end)}{hold_note}"
                )
            else:
                t1_reason = f"Off-peak charge ({active_kw:.1f} kW @ {price_rate:.1f}p) to reach {int(target_charge_soc)}%"
        else:
            t1_reason = "Holding battery for household load runway"

        t1_rows.append(
            {
                "time": slot_time.strftime("%a %H:%M"),
                "import_p": round(price_rate, 2),
                "export_p": round(outgoing_flat_export_p, 2),
                "state": state_lbl,
                "kw": active_kw,
                "limit": (
                    100
                    if ((is_free or is_intelligent) and chg_kw_rate >= 0.5)
                    else (int(target_charge_soc) if (is_offpeak and chg_kw_rate >= 0.5) else "")
                ),
                "window_type": t1_win,
                "peak_charge": False,
                "offpeak_hold": bool(in_hold_t1 and state_lbl == "📥"),
                "reason": t1_reason,
                "pv": round(solar_horizon[idx], 2),
                "load": round(load_horizon[idx], 2),
                "soc": slot_start_pct,
                "cost": 0.0,
                "total": 0.0,
            }
        )
        t1_power.append([epoch_ms, round((grid_exp - grid_imp) / slot_hrs, 2)])

    # -------------------------------------------------------------------------
    # TRACK 2: PURE AGILE JIT
    # -------------------------------------------------------------------------
    jit_chg_kw = [0.0] * 96
    jit_exp_kw = [0.0] * 96
    snap_t2 = is_midday_replan and active_track == "t2"

    for idx in range(96):
        if agile_exp_horizon[idx] >= dynamic_export_threshold:
            jit_exp_kw[idx] = max_export_rate_kw

    for _, idx in cheap_or_free_slots:
        if snap_t2 and idx < t_now:
            continue
        jit_chg_kw[idx] = max_charge_rate_kw
        temp_soc = midnight_start_kwh
        overfilled = False
        for s in range(96):
            if snap_t2 and s == t_now:
                temp_soc = live_start_kwh
            sh = t_now_rem_hrs if (snap_t2 and s == t_now) else 0.5
            fr = sh / 0.5
            delta = (
                (jit_chg_kw[s] * sh * efficiency_loss)
                + ((solar_horizon[s] - load_horizon[s]) * fr)
                - (jit_exp_kw[s] * sh)
            )
            temp_soc += delta
            if temp_soc > battery_capacity_kwh:
                overfilled = True
                break
        if overfilled:
            jit_chg_kw[idx] = 0.0

    temp_soc = midnight_start_kwh
    for idx in range(96):
        if snap_t2 and idx == t_now:
            temp_soc = live_start_kwh
        sh = t_now_rem_hrs if (snap_t2 and idx == t_now) else 0.5
        fr = sh / 0.5
        temp_soc += (
            (solar_horizon[idx] - load_horizon[idx]) * fr
            - (jit_exp_kw[idx] * sh)
            + (jit_chg_kw[idx] * sh * efficiency_loss)
        )
        if temp_soc < floor_kwh:
            deficit = floor_kwh - temp_soc
            earliest_slot = t_now if (snap_t2 and idx >= t_now) else 0
            while deficit > 0.001:
                cheapest_slot = -1
                cheapest_price = 99999.0
                for s in range(earliest_slot, idx + 1):
                    s_hrs = t_now_rem_hrs if (snap_t2 and s == t_now) else 0.5
                    space = (max_charge_rate_kw * s_hrs) - (jit_chg_kw[s] * s_hrs)
                    if space > 0.001 and agile_imp_horizon[s] < cheapest_price:
                        cheapest_price = agile_imp_horizon[s]
                        cheapest_slot = s
                if cheapest_slot == -1:
                    break
                s_hrs = t_now_rem_hrs if (snap_t2 and cheapest_slot == t_now) else 0.5
                space = (max_charge_rate_kw * s_hrs) - (jit_chg_kw[cheapest_slot] * s_hrs)
                added = min(deficit, space * efficiency_loss)
                jit_chg_kw[cheapest_slot] += (added / efficiency_loss) / s_hrs
                deficit -= added
            temp_soc = floor_kwh

    soc_track2 = midnight_start_kwh
    t2_raw_costs = [0.0] * 96
    t2_rows: list[dict[str, Any]] = []
    t2_soc: list[list[Any]] = []
    t2_power: list[list[Any]] = []
    t2_charge_sched: list[list[Any]] = []
    t2_export_sched: list[list[Any]] = []

    for idx in range(96):
        slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        epoch_ms = int(slot_time.timestamp() * 1000)

        if snap_t2 and idx < t_now and idx < 48 and actual_slots[idx].get("has_data"):
            cost_p, end_soc, row, net_kw, chg_s, exp_s = _actual_slot_metrics(
                idx,
                slot_time,
                agile_imp_horizon[idx],
                agile_exp_horizon[idx],
                soc_track2,
                solar_horizon[idx],
                load_horizon[idx],
                is_offpeak=False,
                track_id="t2",
            )
            soc_track2 = end_soc
            t2_raw_costs[idx] = cost_p
            t2_soc.append([epoch_ms, row["soc"]])
            t2_rows.append(row)
            t2_power.append([epoch_ms, net_kw])
            t2_charge_sched.append([epoch_ms, chg_s])
            t2_export_sched.append([epoch_ms, exp_s])
            continue

        if snap_t2 and idx == t_now:
            soc_track2 = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_t2 and idx == t_now) else 0.5
        frac_rem = slot_hrs / 0.5

        slot_start_pct = round((soc_track2 / battery_capacity_kwh) * 100.0, 1)
        t2_soc.append([epoch_ms, slot_start_pct])

        load = load_horizon[idx] * frac_rem
        solar = solar_horizon[idx] * frac_rem
        chg_kw = jit_chg_kw[idx]
        exp_kw = jit_exp_kw[idx]

        grid_imp = 0.0
        grid_exp = 0.0
        act_chg = 0.0
        act_dis = 0.0

        if chg_kw > 0:
            act_chg = min(
                chg_kw * slot_hrs * efficiency_loss, battery_capacity_kwh - soc_track2
            )
            soc_track2 += act_chg
            grid_imp += act_chg / efficiency_loss

        if exp_kw > 0:
            act_dis = min(exp_kw * slot_hrs, max(0.0, soc_track2 - floor_kwh))
            soc_track2 -= act_dis
            grid_exp += act_dis

        net_house = solar - load
        if net_house > 0:
            sol_bat = min(net_house, battery_capacity_kwh - soc_track2)
            soc_track2 += sol_bat
            grid_exp += net_house - sol_bat
        else:
            bat_house = min(abs(net_house), max(0.0, soc_track2 - floor_kwh))
            soc_track2 -= bat_house
            grid_imp += abs(net_house) - bat_house

        elapsed_p = _elapsed_slot_cost_pence(idx) if (snap_t2 and idx == t_now) else 0.0
        t2_raw_costs[idx] = (
            elapsed_p
            + (grid_imp * agile_imp_horizon[idx])
            - (grid_exp * agile_exp_horizon[idx])
        )

        dis_kw_rate = (act_dis / slot_hrs) if act_dis > 0.02 else 0.0
        chg_kw_rate = ((act_chg / efficiency_loss) / slot_hrs) if act_chg > 0.02 else 0.0
        state_lbl = (
            "📥" if chg_kw_rate >= 0.5 else ("📤" if dis_kw_rate >= 1.0 else "─")
        )
        active_kw = (
            round(dis_kw_rate, 1)
            if dis_kw_rate >= 0.5
            else (round(chg_kw_rate, 1) if chg_kw_rate >= 0.5 else 0.0)
        )
        t2_win = (
            "free"
            if (free_session_horizon[idx] or agile_imp_horizon[idx] <= 0.0)
            else ("offpeak" if chg_kw_rate >= 0.5 else "peak")
        )
        if state_lbl == "📤":
            t2_reason = f"Agile top-20% export window ({agile_exp_horizon[idx]:.1f}p ≥ {dynamic_export_threshold:.1f}p)"
        elif state_lbl == "📥":
            t2_reason = (
                f"Agile plunge/free import ({agile_imp_horizon[idx]:.1f}p)"
                if agile_imp_horizon[idx] <= 0.0
                else f"JIT cheapest Agile slot ({agile_imp_horizon[idx]:.1f}p) to cover upcoming load"
            )
        else:
            t2_reason = "Idle — waiting for cheaper Agile import or peak export window"

        t2_rows.append(
            {
                "time": slot_time.strftime("%a %H:%M"),
                "import_p": round(agile_imp_horizon[idx], 2),
                "export_p": round(agile_exp_horizon[idx], 2),
                "state": state_lbl,
                "kw": active_kw,
                "limit": 100 if chg_kw_rate >= 0.5 else "",
                "window_type": t2_win,
                "peak_charge": False,
                "offpeak_hold": False,
                "reason": t2_reason,
                "pv": round(solar_horizon[idx], 2),
                "load": round(load_horizon[idx], 2),
                "soc": slot_start_pct,
                "cost": 0.0,
                "total": 0.0,
            }
        )
        t2_power.append([epoch_ms, round((grid_exp - grid_imp) / slot_hrs, 2)])
        t2_charge_sched.append([epoch_ms, round(chg_kw_rate, 1) if chg_kw_rate >= 0.5 else 0.0])
        t2_export_sched.append([epoch_ms, round(-dis_kw_rate, 1) if dis_kw_rate >= 1.0 else 0.0])

    # -------------------------------------------------------------------------
    # TRACK 3: DYNAMIC PROGRAMMING HYBRID (OFF-PEAK IMPORT + AGILE EXPORT + WEAR)
    # -------------------------------------------------------------------------
    def simulate_free_slot_step(
        soc_in: float, pv_kwh: float, ld_kwh: float, ov_hrs: float, cap_imp_kwh: float
    ) -> tuple[float, float, float, float]:
        new_soc = soc_in
        grid_imp = 0.0
        grid_exp = 0.0
        actual_chg = 0.0
        net = pv_kwh - ld_kwh

        if cap_imp_kwh > 0.0:
            if net < 0.0:
                deficit = -net
                grid_to_house = min(cap_imp_kwh, deficit)
                grid_imp += grid_to_house
                rem_grid = cap_imp_kwh - grid_to_house
                unserved = deficit - grid_to_house
                if unserved > 0.0:
                    bat_house = min(unserved, max(0.0, new_soc - floor_kwh))
                    new_soc -= bat_house
                    grid_imp += unserved - bat_house
            else:
                rem_grid = cap_imp_kwh
                sol_bat = min(net, battery_capacity_kwh - new_soc)
                new_soc += sol_bat
                grid_exp += net - sol_bat

            if rem_grid > 0.0:
                max_chg_grid = min(max_charge_rate_kw * ov_hrs, rem_grid)
                actual_chg = min(
                    max_chg_grid * efficiency_loss, max(0.0, battery_capacity_kwh - new_soc)
                )
                new_soc += actual_chg
                grid_imp += actual_chg / efficiency_loss
        else:
            chg_req = min(
                max_charge_rate_kw * ov_hrs,
                max(0.0, (battery_capacity_kwh - new_soc) / efficiency_loss),
            )
            actual_chg = chg_req * efficiency_loss
            new_soc += actual_chg
            grid_imp += chg_req

            if net > 0.0:
                sol_bat = min(net, battery_capacity_kwh - new_soc)
                new_soc += sol_bat
                grid_exp += net - sol_bat
            else:
                bat_house = min(-net, max(0.0, new_soc - floor_kwh))
                new_soc -= bat_house
                grid_imp += -net - bat_house

        return new_soc, grid_imp, grid_exp, actual_chg

    snap_t3 = is_midday_replan and active_track == "t3"

    state_step = 2.0
    num_states = int(battery_capacity_kwh / state_step) + 1
    peak_charge_actions = sorted(
        {
            round(-max_charge_rate_kw, 1),
            round(-max_charge_rate_kw / 2.0, 1),
            round(-max(1.0, max_charge_rate_kw / 4.0), 1),
        }
    )
    peak_cap_kwh = min(battery_capacity_kwh, max(target_charge_kwh, 0.95 * battery_capacity_kwh))
    max_peak_lim_pct = min(
        100, max(95, int(round((peak_cap_kwh / battery_capacity_kwh) * 100.0)))
    )

    margin_mult = 1.0 + max(0.0, arbitrage_margin_pct) / 100.0
    break_even_export_p = (go_offpeak_p / efficiency_loss) * 1.05 + wear_cost_p
    peak_charge_trigger_p = (go_peak_p / efficiency_loss) * margin_mult + wear_cost_p
    effective_peak_chg_p = go_peak_p * margin_mult

    next_cheap_slot = [96] * 96
    for t in range(95, -1, -1):
        if t + 1 < 96 and (
            offpeak_horizon[t + 1]
            or free_session_horizon[t + 1]
            or intelligent_slot_horizon[t + 1]
        ):
            next_cheap_slot[t] = t + 1
        elif t + 1 < 96:
            next_cheap_slot[t] = next_cheap_slot[t + 1]

    terminal_kwh_value_p = max(0.0, (go_offpeak_p / efficiency_loss) - wear_cost_p)
    v_curr = [0.0] * num_states
    for s in range(num_states):
        soc_val = s * state_step
        v_curr[s] = 1e6 if soc_val < floor_kwh else -(soc_val * terminal_kwh_value_p)

    policy = [[0.0] * num_states for _ in range(96)]

    for t in range(95, -1, -1):
        v_next = v_curr
        v_curr = [1e9] * num_states

        is_offpeak = offpeak_horizon[t]
        is_free = free_session_horizon[t]
        is_intelligent = (not is_offpeak) and (not is_free) and intelligent_slot_horizon[t]
        slot_hrs = t_now_rem_hrs if (snap_t3 and t == t_now) else 0.5
        frac_rem = slot_hrs / 0.5

        pv = solar_horizon[t] * frac_rem
        ld = load_horizon[t] * frac_rem
        p_exp = agile_exp_horizon[t]
        p_imp = 0.0 if is_free else (go_offpeak_p if (is_offpeak or is_intelligent) else go_peak_p)

        horizon_limit = 48 if t < 48 else 96
        has_subsequent_free = any(free_session_horizon[t + 1 : horizon_limit])
        cheap_bound = min(horizon_limit, next_cheap_slot[t])
        has_profitable_spike_ahead = (
            peak_arbitrage_enabled
            and (not is_offpeak)
            and (not is_free)
            and (not is_intelligent)
            and any(agile_exp_horizon[k] >= peak_charge_trigger_p for k in range(t + 1, cheap_bound))
        )

        if is_offpeak or is_free or is_intelligent:
            current_actions = [0.0]
        else:
            cand: list[float] = [0.0]
            if has_subsequent_free:
                if p_exp > max(0.5, wear_cost_p):
                    cand.extend([5.0, 10.0])
            elif p_exp >= break_even_export_p:
                cand.extend([5.0, 10.0])
            if has_profitable_spike_ahead and p_exp < peak_charge_trigger_p:
                cand.extend(peak_charge_actions)
            current_actions = cand

        jit_delay_p = 0.05 * max(0, cheap_bound - t) / 48.0

        min_s_idx = int(floor_kwh / state_step)
        for s_idx in range(min_s_idx, num_states):
            soc = float(s_idx * state_step)
            best_cost = 1e9
            best_act = 0.0

            for act in current_actions:
                new_soc = soc
                grid_imp = 0.0
                grid_exp = 0.0
                act_dis = 0.0
                bat_house = 0.0
                voluntary_peak_grid_kwh = 0.0

                if is_free:
                    new_soc, grid_imp, grid_exp, _ = simulate_free_slot_step(
                        new_soc,
                        pv,
                        ld,
                        min(free_overlap_hrs_horizon[t], slot_hrs),
                        free_cap_import_kwh_horizon[t] * frac_rem,
                    )
                else:
                    if is_offpeak or is_intelligent:
                        cap_t = battery_capacity_kwh if is_intelligent else target_charge_kwh
                        if is_offpeak:
                            rate_kw, _ = _compute_offpeak_charge_kw(
                                t, new_soc, cap_t, slot_hrs
                            )
                        else:
                            rate_kw = max_charge_rate_kw
                        chg_req = min(
                            rate_kw * slot_hrs,
                            max(0.0, (cap_t - new_soc) / efficiency_loss),
                        )
                        act_chg = chg_req * efficiency_loss
                        new_soc += act_chg
                        grid_imp += chg_req
                    elif act < 0.0:
                        chg_kw_cand = abs(act)
                        chg_req = min(
                            chg_kw_cand * slot_hrs,
                            max(0.0, (peak_cap_kwh - new_soc) / efficiency_loss),
                        )
                        act_chg = chg_req * efficiency_loss
                        new_soc += act_chg
                        grid_imp += chg_req
                        voluntary_peak_grid_kwh = chg_req

                    if act > 0.0:
                        act_dis = min(act * slot_hrs, max(0.0, new_soc - runway_floor_kwh[t]))
                        new_soc -= act_dis
                        grid_exp += act_dis

                    net = pv - ld
                    if net > 0:
                        sol_bat = min(net, battery_capacity_kwh - new_soc)
                        new_soc += sol_bat
                        grid_exp += net - sol_bat
                    else:
                        bat_house = min(-net, max(0.0, new_soc - floor_kwh))
                        new_soc -= bat_house
                        grid_imp += -net - bat_house

                wear_penalty_p = (act_dis + bat_house) * wear_cost_p
                if voluntary_peak_grid_kwh > 0.0:
                    involuntary_imp = max(0.0, grid_imp - voluntary_peak_grid_kwh)
                    dp_slot_cost = (
                        (involuntary_imp * p_imp)
                        + (voluntary_peak_grid_kwh * (effective_peak_chg_p + jit_delay_p))
                        - (grid_exp * p_exp)
                        + wear_penalty_p
                    )
                else:
                    dp_slot_cost = (grid_imp * p_imp) - (grid_exp * p_exp) + wear_penalty_p

                s_norm = max(0.0, min(float(num_states - 1), new_soc / state_step))
                s_low = int(s_norm)
                s_high = min(num_states - 1, s_low + 1)
                w = s_norm - float(s_low)
                v_future = (1.0 - w) * v_next[s_low] + w * v_next[s_high]

                total_cost = dp_slot_cost + v_future
                if total_cost < best_cost:
                    best_cost = total_cost
                    best_act = act

            v_curr[s_idx] = best_cost
            policy[t][s_idx] = best_act

    track3_export_kw = [0.0] * 96
    track3_charge_kw = [0.0] * 96
    track3_in_hold = [False] * 96
    soc_sim = midnight_start_kwh

    for t in range(96):
        is_offpeak = offpeak_horizon[t]
        is_free = free_session_horizon[t]
        is_intelligent = (not is_offpeak) and (not is_free) and intelligent_slot_horizon[t]

        if snap_t3 and t < t_now and t < 48 and actual_slots[t].get("has_data"):
            if actual_slots[t].get("end_soc") is not None:
                soc_sim = (float(actual_slots[t]["end_soc"]) / 100.0) * battery_capacity_kwh
            continue

        if snap_t3 and t == t_now:
            soc_sim = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_t3 and t == t_now) else 0.5
        frac_rem = slot_hrs / 0.5
        pv_t = solar_horizon[t] * frac_rem
        ld_t = load_horizon[t] * frac_rem

        if is_free:
            soc_sim, _, _, act_chg = simulate_free_slot_step(
                soc_sim,
                pv_t,
                ld_t,
                min(free_overlap_hrs_horizon[t], slot_hrs),
                free_cap_import_kwh_horizon[t] * frac_rem,
            )
            track3_charge_kw[t] = round((act_chg / efficiency_loss) / slot_hrs, 1)
            track3_export_kw[t] = 0.0
        else:
            if is_offpeak or is_intelligent:
                cap_target = battery_capacity_kwh if is_intelligent else target_charge_kwh
                if is_offpeak:
                    rate_kw, in_hold = _compute_offpeak_charge_kw(
                        t, soc_sim, cap_target, slot_hrs
                    )
                    track3_charge_kw[t] = rate_kw
                    track3_in_hold[t] = in_hold
                else:
                    track3_charge_kw[t] = max_charge_rate_kw
                track3_export_kw[t] = 0.0
            else:
                s_norm = max(0.0, min(float(num_states - 1), soc_sim / state_step))
                s_low = int(s_norm)
                s_high = min(num_states - 1, s_low + 1)
                w = s_norm - float(s_low)
                p_low = policy[t][s_low]
                p_high = policy[t][s_high]
                if (p_low < 0.0 and p_high > 0.0) or (p_low > 0.0 and p_high < 0.0):
                    opt_action = p_low if w < 0.5 else p_high
                else:
                    opt_action = (1.0 - w) * p_low + w * p_high

                if opt_action < -0.5:
                    track3_charge_kw[t] = round(abs(opt_action), 1)
                    track3_export_kw[t] = 0.0
                elif opt_action > 0.5:
                    track3_export_kw[t] = round(opt_action, 1)
                    track3_charge_kw[t] = 0.0
                else:
                    track3_charge_kw[t] = 0.0
                    track3_export_kw[t] = 0.0

            if track3_charge_kw[t] > 0:
                cap_target = (
                    battery_capacity_kwh
                    if is_intelligent
                    else (target_charge_kwh if is_offpeak else peak_cap_kwh)
                )
                soc_sim += min(
                    track3_charge_kw[t] * slot_hrs * efficiency_loss,
                    max(0.0, cap_target - soc_sim),
                )
            if track3_export_kw[t] > 0:
                soc_sim -= min(
                    track3_export_kw[t] * slot_hrs, max(0.0, soc_sim - runway_floor_kwh[t])
                )

            net = pv_t - ld_t
            if net > 0:
                soc_sim += min(net, battery_capacity_kwh - soc_sim)
            else:
                soc_sim -= min(abs(net), max(0.0, soc_sim - floor_kwh))

    soc_track3 = midnight_start_kwh
    t3_raw_costs = [0.0] * 96
    t3_rows: list[dict[str, Any]] = []
    t3_soc: list[list[Any]] = []
    t3_power: list[list[Any]] = []
    t3_charge_sched: list[list[Any]] = []
    t3_export_sched: list[list[Any]] = []

    for idx in range(96):
        slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        epoch_ms = int(slot_time.timestamp() * 1000)
        is_offpeak = offpeak_horizon[idx]
        is_free = free_session_horizon[idx]
        is_intelligent = (not is_offpeak) and (not is_free) and intelligent_slot_horizon[idx]
        price_rate = (
            0.0 if is_free else (go_offpeak_p if (is_offpeak or is_intelligent) else go_peak_p)
        )

        if snap_t3 and idx < t_now and idx < 48 and actual_slots[idx].get("has_data"):
            cost_p, end_soc, row, net_kw, chg_s, exp_s = _actual_slot_metrics(
                idx,
                slot_time,
                price_rate,
                agile_exp_horizon[idx],
                soc_track3,
                solar_horizon[idx],
                load_horizon[idx],
                is_offpeak=is_offpeak,
                track_id="t3",
            )
            soc_track3 = end_soc
            t3_raw_costs[idx] = cost_p
            t3_soc.append([epoch_ms, row["soc"]])
            t3_rows.append(row)
            t3_power.append([epoch_ms, net_kw])
            t3_charge_sched.append([epoch_ms, chg_s])
            t3_export_sched.append([epoch_ms, exp_s])
            continue

        if snap_t3 and idx == t_now:
            soc_track3 = live_start_kwh

        slot_hrs = t_now_rem_hrs if (snap_t3 and idx == t_now) else 0.5
        frac_rem = slot_hrs / 0.5

        slot_start_pct = round((soc_track3 / battery_capacity_kwh) * 100.0, 1)
        t3_soc.append([epoch_ms, slot_start_pct])

        load = load_horizon[idx] * frac_rem
        solar = solar_horizon[idx] * frac_rem
        grid_imp = 0.0
        grid_exp = 0.0
        act_chg = 0.0
        act_dis = 0.0

        h_chg_kw = track3_charge_kw[idx]
        h_exp_kw = track3_export_kw[idx]
        in_hold_t3 = track3_in_hold[idx]

        if is_free:
            soc_track3, grid_imp, grid_exp, act_chg = simulate_free_slot_step(
                soc_track3,
                solar,
                load,
                min(free_overlap_hrs_horizon[idx], slot_hrs),
                free_cap_import_kwh_horizon[idx] * frac_rem,
            )
        else:
            if h_chg_kw > 0:
                cap_target = (
                    battery_capacity_kwh
                    if is_intelligent
                    else (target_charge_kwh if is_offpeak else peak_cap_kwh)
                )
                act_chg = min(
                    h_chg_kw * slot_hrs * efficiency_loss, max(0.0, cap_target - soc_track3)
                )
                soc_track3 += act_chg
                grid_imp += act_chg / efficiency_loss

            if h_exp_kw > 0:
                act_dis = min(h_exp_kw * slot_hrs, max(0.0, soc_track3 - runway_floor_kwh[idx]))
                soc_track3 -= act_dis
                grid_exp += act_dis

            net_house = solar - load
            if net_house > 0:
                sol_bat = min(net_house, battery_capacity_kwh - soc_track3)
                soc_track3 += sol_bat
                grid_exp += net_house - sol_bat
            else:
                bat_house = min(abs(net_house), max(0.0, soc_track3 - floor_kwh))
                soc_track3 -= bat_house
                grid_imp += abs(net_house) - bat_house

        elapsed_p = _elapsed_slot_cost_pence(idx) if (snap_t3 and idx == t_now) else 0.0
        t3_raw_costs[idx] = (
            elapsed_p + (grid_imp * price_rate) - (grid_exp * agile_exp_horizon[idx])
        )

        export_kw_actual = round(act_dis / slot_hrs, 1) if act_dis > 0.02 else 0.0
        charge_kw_actual = (
            round((act_chg / efficiency_loss) / slot_hrs, 1) if act_chg > 0.02 else 0.0
        )
        is_peak_charge = (
            (not is_free)
            and (not is_offpeak)
            and (not is_intelligent)
            and (charge_kw_actual >= 0.5)
        )
        state_lbl = (
            "📥" if charge_kw_actual >= 0.5 else ("📤" if export_kw_actual >= 1.0 else "─")
        )
        active_kw = export_kw_actual if export_kw_actual >= 0.5 else charge_kw_actual

        end_soc_pct = round((soc_track3 / battery_capacity_kwh) * 100.0, 1)
        snapped_peak_lim = min(max_peak_lim_pct, max(20, int(((end_soc_pct + 4.9) // 5) * 5)))

        floor_pct_here = round((runway_floor_kwh[idx] / battery_capacity_kwh) * 100.0)
        if is_free:
            limit_val: int | str = 100
            t3_win = "free"
            t3_reason = f"Free Electricity session (0.0p) — charging at {charge_kw_actual:.1f} kW toward 100%"
        elif is_intelligent:
            limit_val = 100 if charge_kw_actual >= 0.5 else ""
            t3_win = "intelligent"
            t3_reason = f"Intelligent Go Smart Slot ({price_rate:.1f}p) — charging at {charge_kw_actual:.1f} kW toward 100%"
        elif is_offpeak:
            limit_val = int(target_charge_soc) if charge_kw_actual >= 0.5 else ""
            t3_win = "offpeak"
            if in_hold_t3 and offpeak_block_meta[idx] is not None:
                _, b_end, bulk_end = offpeak_block_meta[idx]
                t3_reason = (
                    f"1h cell-balancing hold ({_slot_hhmm(bulk_end)}–{_slot_hhmm(b_end)}) — "
                    f"holding {int(target_charge_soc)}% SoC ({charge_kw_actual:.1f} kW float)"
                )
            elif charge_kw_actual >= 0.5:
                if gentle_offpeak_enabled and offpeak_block_meta[idx] is not None:
                    _, b_end, bulk_end = offpeak_block_meta[idx]
                    hold_note = (
                        f" for 1h balance hold until {_slot_hhmm(b_end)}"
                        if bulk_end < b_end
                        else ""
                    )
                    t3_reason = (
                        f"Gentle off-peak spread ({charge_kw_actual:.1f} kW @ {price_rate:.1f}p) — "
                        f"targets {int(target_charge_soc)}% by {_slot_hhmm(bulk_end)}{hold_note}"
                    )
                else:
                    t3_reason = (
                        f"Off-peak charge ({charge_kw_actual:.1f} kW @ {price_rate:.1f}p) "
                        f"to reach {int(target_charge_soc)}%"
                    )
            else:
                t3_reason = f"Off-peak target ({int(target_charge_soc)}%) already met — maintaining SoC"
        elif is_peak_charge:
            limit_val = snapped_peak_lim
            t3_win = "peak_topup"
            t3_reason = (
                f"Daytime arbitrage top-up ({charge_kw_actual:.1f} kW @ {price_rate:.1f}p) "
                f"ahead of ≥{peak_charge_trigger_p:.1f}p export spike"
            )
        elif state_lbl == "📤":
            limit_val = ""
            t3_win = "peak"
            t3_reason = (
                f"Agile spike export ({export_kw_actual:.1f} kW @ {agile_exp_horizon[idx]:.1f}p "
                f"> {break_even_export_p:.1f}p break-even incl. {wear_cost_p:.1f}p wear)"
            )
        else:
            limit_val = ""
            t3_win = "peak"
            if agile_exp_horizon[idx] < break_even_export_p:
                t3_reason = (
                    f"Holding — {agile_exp_horizon[idx]:.1f}p export below "
                    f"{break_even_export_p:.1f}p break-even (charge + {wear_cost_p:.1f}p wear)"
                )
            else:
                t3_reason = (
                    f"Holding reserve for evening load runway ({floor_pct_here}% floor) or higher spike"
                )

        t3_rows.append(
            {
                "time": slot_time.strftime("%a %H:%M"),
                "import_p": round(price_rate, 2),
                "export_p": round(agile_exp_horizon[idx], 2),
                "state": state_lbl,
                "kw": active_kw,
                "limit": limit_val,
                "window_type": t3_win,
                "peak_charge": is_peak_charge,
                "offpeak_hold": bool(in_hold_t3 and state_lbl == "📥"),
                "reason": t3_reason,
                "pv": round(solar_horizon[idx], 2),
                "load": round(load_horizon[idx], 2),
                "soc": slot_start_pct,
                "cost": 0.0,
                "total": 0.0,
            }
        )
        t3_power.append([epoch_ms, round((grid_exp - grid_imp) / slot_hrs, 2)])
        t3_charge_sched.append(
            [epoch_ms, charge_kw_actual if charge_kw_actual >= 0.5 else 0.0]
        )
        t3_export_sched.append(
            [epoch_ms, round(-export_kw_actual, 1) if export_kw_actual >= 1.0 else 0.0]
        )

    # Ground-Truth Anchoring (Active Track Only) & Cumulative Ledgers
    def compile_ledgers(
        raw_costs: list[float], rows: list[dict[str, Any]], anchor_to_actual: bool
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[list[Any]], float]:
        adjusted = list(raw_costs)
        if (
            is_midday_replan
            and anchor_to_actual
            and (not has_complete_slot_actuals)
            and has_actual_billing
        ):
            sim_past = sum(raw_costs[:t_now])
            if (
                sim_past > 1.0
                and actual_net_spend_pence > 0.0
                and 0.25 <= (actual_net_spend_pence / sim_past) <= 4.0
            ):
                factor = actual_net_spend_pence / sim_past
                for i in range(t_now):
                    adjusted[i] = raw_costs[i] * factor
            else:
                diff = (actual_net_spend_pence - sim_past) / t_now
                for i in range(t_now):
                    adjusted[i] = raw_costs[i] + diff

        plan_today: list[dict[str, Any]] = []
        plan_tomorrow: list[dict[str, Any]] = []
        cost_running: list[list[Any]] = []
        cum_today = 0.0

        for i in range(48):
            c_gbp = adjusted[i] / 100.0
            cum_today += c_gbp
            rows[i]["cost"] = round(c_gbp, 2)
            rows[i]["total"] = round(cum_today, 2)
            plan_today.append(rows[i])
            ms = int((start_sim_dt + datetime.timedelta(minutes=30 * i)).timestamp() * 1000)
            cost_running.append([ms, round(cum_today, 2)])

        cum_trow = 0.0
        for i in range(48, 96):
            c_gbp = raw_costs[i] / 100.0
            cum_trow += c_gbp
            rows[i]["cost"] = round(c_gbp, 2)
            rows[i]["total"] = round(cum_trow, 2)
            plan_tomorrow.append(rows[i])
            ms = int((start_sim_dt + datetime.timedelta(minutes=30 * i)).timestamp() * 1000)
            cost_running.append([ms, round(cum_today + cum_trow, 2)])

        return plan_today, plan_tomorrow, cost_running, cum_today * 100.0

    t1_plan, t1_plan_trow, t1_run, bal1 = compile_ledgers(
        t1_raw_costs, t1_rows, active_track == "t1"
    )
    t2_plan, t2_plan_trow, t2_run, bal2 = compile_ledgers(
        t2_raw_costs, t2_rows, active_track == "t2"
    )
    t3_plan, t3_plan_trow, t3_run, bal3 = compile_ledgers(
        t3_raw_costs, t3_rows, active_track == "t3"
    )

    return {
        "balance_track1_pence": bal1,
        "balance_track2_pence": bal2,
        "balance_track3_pence": bal3,
        "peak_charge_trigger_p": round(peak_charge_trigger_p, 2),
        "break_even_export_p": round(break_even_export_p, 2),
        "wear_cost_p": round(wear_cost_p, 2),
        "gentle_offpeak_enabled": gentle_offpeak_enabled,
        "offpeak_hold_hours": offpeak_hold_hours,
        "offpeak_windows_count": len(offpeak_windows),
        "active_track_actual_slots_used": actual_slots_count,
        "t1_soc": t1_soc,
        "t1_power": t1_power,
        "t1_cost_running": t1_run,
        "t1_plan": t1_plan,
        "t1_plan_tomorrow": t1_plan_trow,
        "t2_soc": t2_soc,
        "t2_power": t2_power,
        "t2_cost_running": t2_run,
        "t2_plan": t2_plan,
        "t2_plan_tomorrow": t2_plan_trow,
        "t3_soc": t3_soc,
        "t3_power": t3_power,
        "t3_cost_running": t3_run,
        "t3_plan": t3_plan,
        "t3_plan_tomorrow": t3_plan_trow,
        "t2_charge_sched": t2_charge_sched,
        "t2_export_sched": t2_export_sched,
        "t3_charge_sched": t3_charge_sched,
        "t3_export_sched": t3_export_sched,
    }


async def async_run_simulation(
    coordinator: GridIQCoordinator,
    override_export_rates: dict[str, float] | list[float] | None = None,
    test_spike_preset: bool = False,
) -> None:
    """Gather inputs on the event loop and offload 48h DP simulation to executor."""
    bench_start = time.time()
    now = dt_util.now().replace(tzinfo=None)
    start_sim_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    controls = coordinator.controls
    offpeak_windows = get_offpeak_windows(coordinator)

    test_override_active = bool(test_spike_preset or override_export_rates)
    if test_override_active and controls.get("dispatcher_enable", True):
        _LOGGER.warning(
            "Refusing to run test rate override while GridIQ Dispatcher is ON. "
            "Pause GridIQ Dispatcher first to prevent accidental peak grid imports."
        )
        return

    strategy = str(controls.get("tariff_strategy", ""))
    if "Pure Agile" in strategy or "Agile Import" in strategy:
        active_track = "t2"
    elif "Agile" in strategy:
        active_track = "t3"
    else:
        active_track = "t1"

    go_peak = float(controls.get("peak_buy_price", 0.3426))
    go_offpeak = float(controls.get("offpeak_buy_price", 0.066))
    flat_exp = float(controls.get("flat_export_price", 0.12))
    wear_cost_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))

    go_peak_p = go_peak * 100.0 if go_peak < 1.0 else go_peak
    go_offpeak_p = go_offpeak * 100.0 if go_offpeak < 1.0 else go_offpeak
    outgoing_flat_p = flat_exp * 100.0 if flat_exp < 1.0 else flat_exp
    wear_cost_p = wear_cost_raw * 100.0 if wear_cost_raw < 1.0 else wear_cost_raw

    battery_cap_kwh, efficiency = get_effective_battery_params(coordinator)
    max_charge_kw = float(controls.get("max_charge_rate", 20.0))
    arbitrage_margin_pct = float(controls.get("arbitrage_margin", 10.0))
    gentle_offpeak_enabled = bool(controls.get("gentle_offpeak_charging", True))
    peak_arbitrage_enabled = bool(controls.get("peak_arbitrage_topup", False))
    free_cap_kwh = float(controls.get("free_energy_cap", 0.0))

    floor_pct = float(controls.get("min_target_soc", 20.0))
    floor_kwh = (floor_pct / 100.0) * battery_cap_kwh

    target_charge_soc = float(coordinator.data.get("overnight_target_soc", 95.0))
    target_charge_kwh = (target_charge_soc / 100.0) * battery_cap_kwh

    live_start_pct = coordinator.get_float(CONF_BATTERY_SOC, 50.0)
    live_start_kwh = (live_start_pct / 100.0) * battery_cap_kwh

    clock_slot = min(95, max(0, int((now.hour * 60 + now.minute) / 30)))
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

    free_sessions = extract_free_energy_sessions(coordinator)
    free_session_horizon = [False] * 96
    free_overlap_hrs_horizon = [0.0] * 96
    free_cap_import_kwh_horizon = [0.0] * 96

    for idx in range(96):
        slot_start = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        slot_end = slot_start + datetime.timedelta(minutes=30)
        for s_start, s_end in free_sessions:
            ov_start = max(slot_start, s_start)
            ov_end = min(slot_end, s_end)
            if ov_end > ov_start:
                ov_hrs = (ov_end - ov_start).total_seconds() / 3600.0
                free_session_horizon[idx] = True
                free_overlap_hrs_horizon[idx] = min(
                    0.5, free_overlap_hrs_horizon[idx] + ov_hrs
                )
                if free_cap_kwh > 0.0:
                    sess_hrs = max(0.0833, (s_end - s_start).total_seconds() / 3600.0)
                    capped_kw = min(
                        30.0, (free_cap_kwh * FREE_ENERGY_SAFETY_MARGIN) / sess_hrs
                    )
                    free_cap_import_kwh_horizon[idx] += capped_kw * ov_hrs

    intelligent_slot_horizon = (
        [False] * 96
        if test_override_active
        else _extract_intelligent_dispatch_horizon(coordinator, start_sim_dt, clock_slot)
    )

    house_load_hourly = coordinator.storage.data.get("hourly_load_profile", [1.0] * 24)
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

    pv_today = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
    pv_tomorrow = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True
    )
    if sum(pv_tomorrow) == 0.0:
        pv_tomorrow = list(pv_today)
    solcast_hourly = pv_today + pv_tomorrow

    imp_lookup = extract_rates_lookup(coordinator, CONF_AGILE_IMPORT_RATES)
    exp_lookup = extract_rates_lookup(coordinator, CONF_AGILE_EXPORT_RATES)

    agile_imp_horizon: list[float] = []
    agile_exp_horizon: list[float] = []
    load_horizon = [0.0] * 96
    solar_horizon = [0.0] * 96

    raw_imp: list[float | None] = [None] * 96
    raw_exp: list[float | None] = [None] * 96

    for idx in range(96):
        slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        hr = slot_time.hour
        hr_idx = min(47, idx // 2)
        base_slot = float(house_load_hourly[hr]) / 2.0
        hp_slot = (
            (hp_hourly_map.get(slot_time.strftime("%Y-%m-%d %H"), 0.0) / 2.0)
            if enable_hp_quarantine
            else 0.0
        )
        load_horizon[idx] = base_slot + hp_slot
        solar_horizon[idx] = solcast_hourly[hr_idx] / 2.0
        raw_imp[idx] = imp_lookup.get(slot_time)
        raw_exp[idx] = exp_lookup.get(slot_time)

    if test_override_active:
        preset_map = dict(SPIKE_REPLAY_EXPORT_PRESET) if test_spike_preset else {}
        if isinstance(override_export_rates, dict):
            for k, v in override_export_rates.items():
                preset_map[str(k).strip()] = float(v)
        for idx in range(48):
            slot_time = start_sim_dt + datetime.timedelta(minutes=30 * idx)
            if isinstance(override_export_rates, list) and idx < len(override_export_rates):
                raw_exp[idx] = float(override_export_rates[idx])
            else:
                hhmm = slot_time.strftime("%H:%M")
                if hhmm in preset_map:
                    raw_exp[idx] = preset_map[hhmm]
                elif test_spike_preset:
                    raw_exp[idx] = 20.0
        for idx in range(48, 96):
            raw_exp[idx] = raw_exp[idx - 48]

    has_tomorrow_imp = any(raw_imp[i] is not None for i in range(48, 96))
    has_tomorrow_exp = any(raw_exp[i] is not None for i in range(48, 96))

    for idx in range(96):
        imp_v = raw_imp[idx]
        if imp_v is None:
            prev_i = idx - 48
            imp_v = (
                raw_imp[prev_i]
                if (prev_i >= 0 and raw_imp[prev_i] is not None)
                else go_peak_p
            )
        agile_imp_horizon.append(float(imp_v))

        exp_v = raw_exp[idx]
        if exp_v is None:
            prev_i = idx - 48
            exp_v = (
                raw_exp[prev_i]
                if (prev_i >= 0 and raw_exp[prev_i] is not None)
                else outgoing_flat_p
            )
        agile_exp_horizon.append(float(exp_v))

    billing_prices = sorted(agile_exp_horizon[:48])
    dynamic_export_threshold = billing_prices[int(len(billing_prices) * 0.8)]
    cheap_or_free_slots = [
        (agile_imp_horizon[idx], idx) for idx in range(96) if agile_imp_horizon[idx] <= 0.0
    ]
    cheap_or_free_slots.sort()

    t_now = 0 if test_override_active else clock_slot
    elapsed_in_slot_sec = ((now.minute % 30) * 60) + now.second
    t_now_rem_hrs = (
        0.5
        if t_now == 0
        else max(0.05, min(0.5, (1800.0 - elapsed_in_slot_sec) / 3600.0))
    )

    actual_slots = (
        empty_slot_actuals()
        if test_override_active
        else await _async_resolve_today_slot_actuals(
            coordinator,
            start_sim_dt,
            t_now,
            active_track,
            go_peak_p,
            go_offpeak_p,
            outgoing_flat_p,
            agile_imp_horizon,
            agile_exp_horizon,
            free_session_horizon,
            intelligent_slot_horizon,
            offpeak_windows,
        )
    )

    sim = await coordinator.hass.async_add_executor_job(
        _execute_simulation_worker,
        start_sim_dt.timestamp(),
        midnight_start_kwh,
        live_start_kwh,
        target_charge_kwh,
        target_charge_soc,
        battery_cap_kwh,
        floor_kwh,
        max_charge_kw,
        DEFAULT_MAX_EXPORT_RATE_KW,
        efficiency,
        go_peak_p,
        go_offpeak_p,
        outgoing_flat_p,
        arbitrage_margin_pct,
        wear_cost_p,
        gentle_offpeak_enabled,
        DEFAULT_OFFPEAK_HOLD_HOURS,
        offpeak_windows,
        peak_arbitrage_enabled,
        load_horizon,
        solar_horizon,
        agile_imp_horizon,
        agile_exp_horizon,
        free_session_horizon,
        free_overlap_hrs_horizon,
        free_cap_import_kwh_horizon,
        intelligent_slot_horizon,
        dynamic_export_threshold,
        cheap_or_free_slots,
        t_now,
        t_now_rem_hrs,
        active_track,
        actual_spend_gbp,
        actual_rebate_gbp,
        actual_slots,
    )

    duration_ms = round((time.time() - bench_start) * 1000.0, 1)
    coordinator.data["simulator_state"] = (
        "Test Replay" if test_override_active else "Calculated"
    )
    coordinator.data["simulator_attrs"] = {
        "last_recalculated": now.strftime("%H:%M"),
        "execution_time_ms": duration_ms,
        "test_override_active": test_override_active,
        "peak_arbitrage_enabled": peak_arbitrage_enabled,
        "active_track": active_track,
        "effective_battery_capacity_kwh": round(battery_cap_kwh, 2),
        "effective_round_trip_efficiency": round(efficiency, 4),
        "midnight_start_soc_pct": round(midnight_start_pct, 1),
        "has_tomorrow_export_rates": has_tomorrow_exp,
        "has_tomorrow_import_rates": has_tomorrow_imp,
        "free_energy_sessions_count": len(free_sessions),
        "free_energy_import_cap_kwh": free_cap_kwh,
        "igo_outgoing_octopus_net_pounds": round(sim["balance_track1_pence"] / 100.0, 2),
        "agile_import_output_net_pounds": round(sim["balance_track2_pence"] / 100.0, 2),
        "igo_agile_output_hybrid_net_pounds": round(sim["balance_track3_pence"] / 100.0, 2),
        **sim,
    }
