"""Passive battery usable capacity (kWh) and round-trip efficiency (RTE) learner."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_PV_POWER,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_ROUND_TRIP_EFF,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_MIN_SWING_PCT = 25.0
_MAX_SAMPLE_GAP_HRS = 0.25
_ACTIVE_POWER_THRESHOLD_KW = 0.4
_CAPACITY_OUTLIER_BAND = 0.15
_MIN_VALID_RTE = 0.65
_MAX_VALID_RTE = 0.98
_EWMA_ALPHA = 0.15
_MAX_LOOP_HOURS = 36.0


def get_effective_battery_params(coordinator: GridIQCoordinator) -> tuple[float, float]:
    """Return (battery_capacity_kwh, round_trip_efficiency) honoring opt-in learned stats."""
    controls = coordinator.controls
    nominal_cap = float(controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    nominal_rte = max(0.5, float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF)))

    if not bool(controls.get("apply_learned_battery", False)):
        return nominal_cap, nominal_rte

    state = coordinator.storage.data.get("battery_learning", {})
    if not isinstance(state, dict):
        return nominal_cap, nominal_rte

    learned_cap = state.get("learned_capacity_kwh")
    learned_rte = state.get("learned_rte")

    eff_cap = (
        float(learned_cap)
        if learned_cap is not None and float(learned_cap) > 1.0
        else nominal_cap
    )
    eff_rte = (
        max(0.5, min(1.0, float(learned_rte)))
        if learned_rte is not None and _MIN_VALID_RTE <= float(learned_rte) <= _MAX_VALID_RTE
        else nominal_rte
    )
    return eff_cap, eff_rte


def _ensure_learning_bucket(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return mutable battery_learning dict from storage with all required keys."""
    bucket = coordinator.storage.data.setdefault("battery_learning", {})
    bucket.setdefault("learned_capacity_kwh", None)
    bucket.setdefault("learned_rte", None)
    bucket.setdefault("capacity_samples_count", 0)
    bucket.setdefault("rte_samples_count", 0)
    bucket.setdefault("capacity_runs", [])
    bucket.setdefault("rte_runs", [])
    return bucket


def _publish_learning_telemetry(
    coordinator: GridIQCoordinator, bucket: dict[str, Any], now: datetime.datetime
) -> None:
    """Mirror learned capacity and RTE values onto coordinator.data for HA sensors & UI."""
    learned_cap = bucket.get("learned_capacity_kwh")
    learned_rte = bucket.get("learned_rte")
    cap_count = int(bucket.get("capacity_samples_count", 0))
    rte_count = int(bucket.get("rte_samples_count", 0))

    nominal_cap = float(coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    nominal_rte = float(coordinator.controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))
    applied = bool(coordinator.controls.get("apply_learned_battery", False))

    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    seg_start_soc = getattr(coordinator, "_batt_seg_start_soc", None)
    loop_active = bool(getattr(coordinator, "_batt_loop_active", False))
    loop_start_soc = getattr(coordinator, "_batt_loop_start_soc", None)
    loop_peak_soc = getattr(coordinator, "_batt_loop_peak_soc", None)

    coordinator.data["learned_battery_capacity_kwh"] = (
        round(float(learned_cap), 2) if learned_cap is not None else None
    )
    coordinator.data["learned_battery_capacity_attrs"] = {
        "samples_count": cap_count,
        "nominal_capacity_kwh": round(nominal_cap, 1),
        "applied_to_planner": applied and learned_cap is not None,
        "active_segment_direction": seg_dir or "idle",
        "active_segment_start_soc": seg_start_soc,
        "recent_runs": list(bucket.get("capacity_runs", []))[-10:],
        "last_updated": now.isoformat(),
    }

    coordinator.data["learned_battery_rte_pct"] = (
        round(float(learned_rte) * 100.0, 1) if learned_rte is not None else None
    )
    coordinator.data["learned_battery_rte_attrs"] = {
        "learned_rte_ratio": round(float(learned_rte), 4) if learned_rte is not None else None,
        "samples_count": rte_count,
        "nominal_rte_pct": round(nominal_rte * 100.0, 1),
        "applied_to_planner": applied and learned_rte is not None,
        "closed_loop_tracking": loop_active,
        "loop_start_soc": loop_start_soc,
        "loop_peak_soc": loop_peak_soc,
        "recent_runs": list(bucket.get("rte_runs", []))[-10:],
        "last_updated": now.isoformat(),
    }


def _finalize_capacity_segment(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    end_soc: float,
    now: datetime.datetime,
) -> bool:
    """Evaluate a completed contiguous charge or discharge segment for usable capacity."""
    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    start_soc = getattr(coordinator, "_batt_seg_start_soc", None)
    dc_kwh = float(getattr(coordinator, "_batt_seg_dc_kwh", 0.0))

    if seg_dir is None or start_soc is None:
        return False

    delta_soc = abs(end_soc - float(start_soc))
    if delta_soc < _MIN_SWING_PCT or dc_kwh <= 1.0:
        return False

    est_cap_kwh = dc_kwh / (delta_soc / 100.0)
    nominal_cap = float(coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    min_cap = nominal_cap * (1.0 - _CAPACITY_OUTLIER_BAND)
    max_cap = nominal_cap * (1.0 + _CAPACITY_OUTLIER_BAND)

    if not (min_cap <= est_cap_kwh <= max_cap):
        _LOGGER.debug(
            "GridIQ battery learner rejected capacity outlier %.2f kWh (nominal=%.1f kWh, ΔSoC=%.1f%%)",
            est_cap_kwh,
            nominal_cap,
            delta_soc,
        )
        return False

    prev_learned = bucket.get("learned_capacity_kwh")
    if prev_learned is None:
        smoothed = est_cap_kwh
    else:
        smoothed = ((1.0 - _EWMA_ALPHA) * float(prev_learned)) + (_EWMA_ALPHA * est_cap_kwh)

    bucket["learned_capacity_kwh"] = round(smoothed, 2)
    bucket["capacity_samples_count"] = int(bucket.get("capacity_samples_count", 0)) + 1

    runs: list[dict[str, Any]] = bucket.setdefault("capacity_runs", [])
    runs.append(
        {
            "date": now.strftime("%Y-%m-%d %H:%M"),
            "direction": "Charge" if seg_dir == "chg" else "Discharge",
            "start_soc": round(float(start_soc), 1),
            "end_soc": round(end_soc, 1),
            "delta_soc": round(delta_soc, 1),
            "dc_kwh": round(dc_kwh, 2),
            "measured_cap_kwh": round(est_cap_kwh, 2),
            "smoothed_cap_kwh": round(smoothed, 2),
        }
    )
    if len(runs) > 10:
        del runs[:-10]

    _LOGGER.info(
        "GridIQ learned battery capacity sample: %.2f kWh (ΔSoC %.1f%%, smoothed=%.2f kWh)",
        est_cap_kwh,
        delta_soc,
        smoothed,
    )
    return True


def update_battery_learning(
    coordinator: GridIQCoordinator, now: datetime.datetime | None = None
) -> bool:
    """Integrate battery DC/AC power over the elapsed interval and update capacity & RTE."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None)

    bucket = _ensure_learning_bucket(coordinator)

    curr_soc = coordinator.get_float(CONF_BATTERY_SOC, -1.0)
    if not (0.0 <= curr_soc <= 100.0):
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    # Battery DC power (+ charging, - discharging)
    batt_dc_kw = coordinator.get_power_kw(CONF_BATTERY_POWER, 0.0)
    # Whole-home AC power balance into the inverter/battery system: P_grid + P_pv - P_home
    grid_kw = coordinator.get_power_kw(CONF_GRID_POWER, 0.0)
    pv_kw = max(0.0, coordinator.get_power_kw(CONF_PV_POWER, 0.0))
    home_kw = max(0.0, coordinator.get_power_kw(CONF_HOME_POWER, 0.0))
    ac_batt_kw = grid_kw + pv_kw - home_kw

    prev_ts: datetime.datetime | None = getattr(coordinator, "_batt_learn_prev_ts", None)
    prev_soc: float | None = getattr(coordinator, "_batt_learn_prev_soc", None)
    prev_dc_kw: float = float(getattr(coordinator, "_batt_learn_prev_dc_kw", batt_dc_kw))
    prev_ac_kw: float = float(getattr(coordinator, "_batt_learn_prev_ac_kw", ac_batt_kw))

    coordinator._batt_learn_prev_ts = now
    coordinator._batt_learn_prev_soc = curr_soc
    coordinator._batt_learn_prev_dc_kw = batt_dc_kw
    coordinator._batt_learn_prev_ac_kw = ac_batt_kw

    if prev_ts is None or prev_soc is None:
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    dt_hrs = (now - prev_ts).total_seconds() / 3600.0
    if dt_hrs <= 0.0 or dt_hrs > _MAX_SAMPLE_GAP_HRS:
        # Reset in-flight segments if telemetry stalled
        coordinator._batt_seg_dir = None
        coordinator._batt_loop_active = False
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    # Reject impossible single-step BMS SoC jumps (> 12% in <= 15 min)
    if abs(curr_soc - prev_soc) > 12.0:
        coordinator._batt_seg_dir = None
        coordinator._batt_loop_active = False
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    avg_dc_kw = 0.5 * (prev_dc_kw + batt_dc_kw)
    avg_ac_kw = 0.5 * (prev_ac_kw + ac_batt_kw)
    dirty = False

    # -------------------------------------------------------------------------
    # 1. CONTIGUOUS SINGLE-DIRECTION SEGMENT -> USABLE CAPACITY (kWh)
    # -------------------------------------------------------------------------
    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    if abs(avg_dc_kw) >= _ACTIVE_POWER_THRESHOLD_KW:
        cur_dir = "chg" if avg_dc_kw > 0.0 else "dis"
        if seg_dir is None:
            coordinator._batt_seg_dir = cur_dir
            coordinator._batt_seg_start_soc = prev_soc
            coordinator._batt_seg_dc_kwh = 0.0
        elif seg_dir != cur_dir:
            if _finalize_capacity_segment(coordinator, bucket, prev_soc, now):
                dirty = True
            coordinator._batt_seg_dir = cur_dir
            coordinator._batt_seg_start_soc = prev_soc
            coordinator._batt_seg_dc_kwh = 0.0

        coordinator._batt_seg_dc_kwh = float(getattr(coordinator, "_batt_seg_dc_kwh", 0.0)) + (
            abs(avg_dc_kw) * dt_hrs
        )
    elif seg_dir is not None:
        # Battery entered idle / balancing hold -> evaluate segment accumulated so far
        if _finalize_capacity_segment(coordinator, bucket, curr_soc, now):
            dirty = True
        coordinator._batt_seg_dir = None
        coordinator._batt_seg_start_soc = None
        coordinator._batt_seg_dc_kwh = 0.0

    # -------------------------------------------------------------------------
    # 2. CLOSED-LOOP SoC CYCLE -> END-TO-END ROUND-TRIP EFFICIENCY (RTE %)
    # -------------------------------------------------------------------------
    loop_active = bool(getattr(coordinator, "_batt_loop_active", False))
    if not loop_active:
        if avg_dc_kw >= 0.5:
            coordinator._batt_loop_active = True
            coordinator._batt_loop_start_soc = prev_soc
            coordinator._batt_loop_peak_soc = max(prev_soc, curr_soc)
            coordinator._batt_loop_ac_in_kwh = 0.0
            coordinator._batt_loop_ac_out_kwh = 0.0
            coordinator._batt_loop_hours = 0.0
            loop_active = True

    if loop_active:
        loop_hours = float(getattr(coordinator, "_batt_loop_hours", 0.0)) + dt_hrs
        ac_in = float(getattr(coordinator, "_batt_loop_ac_in_kwh", 0.0))
        ac_out = float(getattr(coordinator, "_batt_loop_ac_out_kwh", 0.0))
        start_soc = float(getattr(coordinator, "_batt_loop_start_soc", curr_soc))
        peak_soc = max(float(getattr(coordinator, "_batt_loop_peak_soc", curr_soc)), curr_soc)

        if avg_ac_kw > 0.0:
            ac_in += avg_ac_kw * dt_hrs
        elif avg_ac_kw < 0.0:
            ac_out += abs(avg_ac_kw) * dt_hrs

        coordinator._batt_loop_hours = loop_hours
        coordinator._batt_loop_ac_in_kwh = ac_in
        coordinator._batt_loop_ac_out_kwh = ac_out
        coordinator._batt_loop_peak_soc = peak_soc

        swing_pct = peak_soc - start_soc
        if swing_pct >= _MIN_SWING_PCT and curr_soc <= (start_soc + 1.0) and avg_dc_kw <= 0.0:
            cap_ref = float(
                bucket.get("learned_capacity_kwh")
                or coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH)
            )
            residual_dc_kwh = ((curr_soc - start_soc) / 100.0) * cap_ref
            adj_ac_out = ac_out + (residual_dc_kwh * 0.95)
            if ac_in > 2.0 and adj_ac_out > 1.0:
                est_rte = adj_ac_out / ac_in
                if _MIN_VALID_RTE <= est_rte <= _MAX_VALID_RTE:
                    prev_rte = bucket.get("learned_rte")
                    smoothed_rte = (
                        est_rte
                        if prev_rte is None
                        else ((1.0 - _EWMA_ALPHA) * float(prev_rte)) + (_EWMA_ALPHA * est_rte)
                    )
                    bucket["learned_rte"] = round(smoothed_rte, 4)
                    bucket["rte_samples_count"] = int(bucket.get("rte_samples_count", 0)) + 1

                    rte_runs: list[dict[str, Any]] = bucket.setdefault("rte_runs", [])
                    rte_runs.append(
                        {
                            "date": now.strftime("%Y-%m-%d %H:%M"),
                            "start_soc": round(start_soc, 1),
                            "peak_soc": round(peak_soc, 1),
                            "end_soc": round(curr_soc, 1),
                            "ac_in_kwh": round(ac_in, 2),
                            "ac_out_kwh": round(adj_ac_out, 2),
                            "measured_rte_pct": round(est_rte * 100.0, 1),
                            "smoothed_rte_pct": round(smoothed_rte * 100.0, 1),
                        }
                    )
                    if len(rte_runs) > 10:
                        del rte_runs[:-10]

                    _LOGGER.info(
                        "GridIQ learned battery RTE sample: %.1f%% (swing %.1f%% -> %.1f%%, smoothed=%.1f%%)",
                        est_rte * 100.0,
                        start_soc,
                        peak_soc,
                        smoothed_rte * 100.0,
                    )
                    dirty = True
            coordinator._batt_loop_active = False
        elif loop_hours > _MAX_LOOP_HOURS or curr_soc < (start_soc - 2.5):
            coordinator._batt_loop_active = False

    _publish_learning_telemetry(coordinator, bucket, now)
    return dirty
