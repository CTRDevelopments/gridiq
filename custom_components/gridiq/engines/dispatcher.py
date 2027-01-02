"""Real-time battery export dispatcher and hardware-agnostic ESS controller."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from ..adapters.base import (
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
)
from ..adapters.tariffs.base_tariff import ResolvedTariffRates
from ..const import (
    DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
    CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
    CONF_EXPORT_RATE_SENSOR,
    CONF_BATTERY_SOC,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_EV_POWER,
    CONF_EV_WIRING_POSITION,
    CONF_FREE_ENERGY_CALENDAR,
    EV_WIRING_AC_IN,
    EV_WIRING_SEPARATE_SUPPLY,
    CONF_SMART_SLOT_SENSOR,
    CONF_OFFPEAK_SCHEDULE,
    CONF_SMART_SLOT_WHOLE_HOUSE,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    BATTERY_PREHEAT_MAX_RUNTIME_MIN,
    BATTERY_PREHEAT_MIN_SLOT_KW,
    DEFAULT_BATTERY_PREHEAT_ENABLED,
    DEFAULT_BATTERY_PREHEAT_LEAD_MIN,
    DEFAULT_BATTERY_PREHEAT_TARGET_C,
    DEFAULT_HARDWARE_MIN_SOC,
    DEFAULT_CONTROL_SCOPE,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_MAX_GRID_CHARGE_SOC,
    DEFAULT_OFFPEAK_FINISH_BUFFER_MIN,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_PHASE_OVERLOAD_KW,
    DEFAULT_SMART_SLOT_WHOLE_HOUSE,
    GRID_MODE_OFF_GRID,
    GRID_MODE_ON_GRID,
)
from .battery_learner import (
    build_effective_rate_grid,
    estimate_tapered_charge_hours,
    get_battery_temp_c,
    get_effective_split_efficiencies,
    interpolate_grid_kw,
)
from .flexibility import (
    VPP_YIELD_POST_BUFFER_MIN,
    get_active_power_down_event,
    get_active_power_up_event,
    get_active_vpp_yield_event,
    resolve_session_import_cap_kwh,
)
from .decision_timeline import record_decision_event, record_dispatcher_transition
from .ev_engine import is_ev_handshake_active
from .phase_assist import (
    apply_phase_assist_to_charge_kw,
    async_evaluate_tier4_alert,
    evaluate_phase_assist,
)
from .load_forecaster import (
    compute_load_model,
    get_shadow_mode_status,
    predict_hourly_load_kwh,
)
from .helpers import (
    evaluate_smart_slot_verification,
    extract_free_energy_sessions,
    extract_rates_lookup,
    extract_solcast_hourly,
    extract_upcoming_smart_slot_starts,
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    is_supplier_smart_slot_sensor_on,
    parse_local_naive,
    resolve_offpeak_charge_mode,
)
from .inverter_adapter import (
    async_execute_inverter_intent,
    async_restore_battery_preheat,
    async_restore_inverter_extra_entities,
    async_restore_pv_curtailment,
    async_set_battery_preheat,
    async_set_pv_curtailment,
    capture_inverter_baseline,
    get_active_inverter_adapter,
    has_grid_setpoint_readback,
    read_charger_telemetry,
    read_inverter_telemetry,
    read_grid_connection_mode,
    read_grid_connection_raw_state,
    reconcile_inverter_baseline,
    write_ess_min_soc,
    write_grid_connection_mode,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

MAX_CAPPED_IMPORT_KW = 60.0
FREE_ENERGY_SAFETY_MARGIN = 0.97
SOFT_STOP_DELAY_SEC = 5
REPLAN_DRIFT_THRESHOLD_PCT = 7.0
POST_CONNECT_REASSERT_SEC = 45.0
PRECONNECT_LOOKAHEAD_SEC = 90
EV_EXPORT_FREEZE_THRESHOLD_KW = 0.5

_GRID_MODE_LABELS: dict[int, str] = {
    1: "Charger Only",
    2: "Off-Grid (Inverter Only)",
    3: "On-Grid (Connected)",
    4: "Off",
}

_GRID_MODE_OPTIONS: dict[int, str] = {
    1: "1 - Charger Only",
    2: "2 - Inverter Only",
    3: "3 - On",
    4: "4 - Off",
}


def _snap_soc(soc_pct: float, step_pct: int = 5, max_soc_pct: int = 100) -> int:
    """Clamp SoC to [0, max_soc_pct] and snap without exceeding max_writable_reserve_soc."""
    step = max(1, int(step_pct))
    upper = max(10, min(100, int(max_soc_pct)))
    clamped = max(0.0, min(float(upper), float(soc_pct)))
    snapped = int(round(clamped / step) * step)
    if snapped > upper:
        snapped = (upper // step) * step
    return snapped


def _snap_soc_5pct(soc_pct: float) -> int:
    """Backwards-compatible 5%-step SoC snapper."""
    return _snap_soc(soc_pct, step_pct=5)


def _resolve_effective_hw_min_soc(
    coordinator: GridIQCoordinator, terminal_floor_pct: float
) -> tuple[float, float]:
    """Return (hw_min_soc_pct, effective_terminal_floor_pct) respecting pre-existing user reserve (1–100%).

    In Shadow Mode (before any live write baseline is captured), honors:
    1. Explicit user Min SoC slider edits (`user_min_soc_explicit` or persisted `min_target_soc < 10%`), AND
    2. Live read-only inverter Min SoC entity readback when available,
    so Shadow Mode 48h plans match live plans identically instead of silently inflating to 10%.
    """
    baseline = coordinator.storage.get_inverter_baseline()
    orig = baseline.get("original_min_soc_pct")
    user_explicit = bool(baseline.get("user_min_soc_explicit", False))
    floor_clamped = max(1.0, min(100.0, float(terminal_floor_pct)))

    if not user_explicit:
        persisted = (
            (coordinator.storage.data or {}).get("persisted_controls") or {}
            if getattr(coordinator, "storage", None) is not None
            else {}
        )
        p_min = persisted.get("min_target_soc")
        if p_min is not None:
            try:
                if float(p_min) < DEFAULT_HARDWARE_MIN_SOC:
                    user_explicit = True
            except (TypeError, ValueError):
                pass

    if orig is None:
        try:
            adapter = get_active_inverter_adapter(coordinator)
            live_min = adapter.read_min_soc(coordinator.hass, coordinator.config)
            if live_min is not None and 1.0 <= float(live_min) <= 100.0:
                orig = float(live_min)
        except Exception:  # noqa: BLE001
            pass

    if orig is not None:
        orig_f = max(1.0, min(100.0, float(orig)))
        if user_explicit and floor_clamped < orig_f:
            hw_min = floor_clamped
            eff_terminal = floor_clamped
        else:
            hw_min = orig_f
            eff_terminal = max(floor_clamped, orig_f)
        return hw_min, eff_terminal

    if user_explicit and floor_clamped < DEFAULT_HARDWARE_MIN_SOC:
        return floor_clamped, floor_clamped
    return DEFAULT_HARDWARE_MIN_SOC, max(DEFAULT_HARDWARE_MIN_SOC, floor_clamped)


def _get_restore_kwargs(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return persisted baseline restore fields to attach to every InverterIntent."""
    baseline = coordinator.storage.get_inverter_baseline()
    max_chg_kw = float(coordinator.controls.get("max_charge_rate", 20.0))
    max_exp_kw = max(
        0.0,
        float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)),
    )
    return {
        "max_charge_rate_kw": max_chg_kw,
        "max_export_rate_kw": max_exp_kw,
        "restore_charge_limit": baseline.get("original_charge_limit"),
        "restore_discharge_limit": baseline.get("original_discharge_limit"),
        "restore_export_limit": baseline.get("original_export_limit"),
        "restore_work_mode": baseline.get("original_work_mode"),
        "pv_curtailment_active": bool(baseline.get("pv_curtailment_active", False)),
    }


def _get_active_sim_schedules(
    sim_attrs: dict[str, Any],
) -> tuple[list[Any], list[Any], list[Any], list[Any], list[Any]]:
    """Return (export_sched, charge_sched, soc_traj, plan_today, plan_tomorrow)."""
    exp_sched = list(
        sim_attrs.get("active_export_sched") or sim_attrs.get("t3_export_sched") or []
    )
    chg_sched = list(
        sim_attrs.get("active_charge_sched") or sim_attrs.get("t3_charge_sched") or []
    )
    soc_traj = list(sim_attrs.get("active_soc") or sim_attrs.get("t3_soc") or [])
    plan_today = list(sim_attrs.get("active_plan") or sim_attrs.get("t3_plan") or [])
    plan_tomorrow = list(
        sim_attrs.get("active_plan_tomorrow") or sim_attrs.get("t3_plan_tomorrow") or []
    )
    return exp_sched, chg_sched, soc_traj, plan_today, plan_tomorrow


def _resolve_charge_block_target_soc(
    plan_rows: list[Any],
    start_idx: int | None,
    fallback_soc: float,
    *,
    only_offpeak_block: bool = False,
    allow_offpeak_gap: bool = False,
) -> float:
    """Walk contiguous DP charge/hold slots from start_idx to find the block target SoC (%)."""
    if start_idx is None or start_idx < 0 or start_idx >= len(plan_rows):
        return fallback_soc

    best_soc: float | None = None
    last_idx = start_idx
    for k in range(start_idx, len(plan_rows)):
        row = plan_rows[k]
        if not isinstance(row, dict):
            break
        state_icon = str(row.get("state") or "")
        is_hold = bool(row.get("offpeak_hold"))
        win_type = str(row.get("window_type") or "")

        if k > start_idx:
            if only_offpeak_block and win_type not in ("offpeak", "free", "intelligent"):
                break
            if (not allow_offpeak_gap) and state_icon != "📥" and not is_hold:
                break

        raw_lim = row.get("limit")
        if raw_lim not in ("", None):
            try:
                lim_val = float(raw_lim)
                if best_soc is None or lim_val > best_soc:
                    best_soc = lim_val
            except (ValueError, TypeError):
                pass
        if state_icon == "📥" or is_hold or not allow_offpeak_gap:
            last_idx = k

    next_idx = last_idx + 1
    if next_idx < len(plan_rows) and isinstance(plan_rows[next_idx], dict):
        next_soc = plan_rows[next_idx].get("soc")
        if next_soc is not None:
            try:
                ns = float(next_soc)
                if best_soc is None or ns > best_soc:
                    best_soc = ns
            except (ValueError, TypeError):
                pass

    return best_soc if best_soc is not None else fallback_soc


def _dp_offpeak_block_has_charge(plan_rows: list[Any], start_idx: int | None) -> bool:
    """Return True if any remaining slot in the current contiguous off-peak block plans charging."""
    if start_idx is None or start_idx < 0 or start_idx >= len(plan_rows):
        return True
    for k in range(start_idx, len(plan_rows)):
        row = plan_rows[k]
        if not isinstance(row, dict):
            break
        win_type = str(row.get("window_type") or "")
        if k > start_idx and win_type not in ("offpeak", "free", "intelligent"):
            break
        if str(row.get("state") or "") == "📥" or bool(row.get("offpeak_hold")):
            return True
    return False


def _get_active_tariff_rates(coordinator: GridIQCoordinator) -> ResolvedTariffRates | None:
    """Return the active pairing's ResolvedTariffRates if available."""
    raw = coordinator.data.get("active_tariff_rates")
    return raw if isinstance(raw, ResolvedTariffRates) else None


def _resolve_dispatch_slot_minutes(
    coordinator: GridIQCoordinator,
    active_rates: ResolvedTariffRates | None = None,
    sim_attrs: dict[str, Any] | None = None,
) -> int:
    """Return active dispatch slot width in minutes (15 for 15-min EU spot schedules, 30 for UK)."""
    if active_rates is not None:
        sm = int(getattr(active_rates, "slot_minutes", 30) or 30)
        if sm == 15:
            return 15
    sa = sim_attrs if isinstance(sim_attrs, dict) else (coordinator.data.get("simulator_attrs") or {})
    if int(sa.get("slot_minutes") or 30) == 15:
        return 15
    return 30


def _infer_schedule_slot_ms(schedule: list[Any], fallback_ms: int = 1800000) -> int:
    """Infer slot duration in ms from consecutive DP schedule timestamps (900000 for 15m, 1800000 for 30m)."""
    if isinstance(schedule, list) and len(schedule) >= 2:
        try:
            diff = int(schedule[1][0]) - int(schedule[0][0])
            if diff in (900000, 1800000, 3600000):
                return diff
        except (TypeError, ValueError, IndexError):
            pass
    return fallback_ms


def _get_tariff_offpeak_span(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> tuple[bool, tuple[datetime.datetime, datetime.datetime] | None, datetime.datetime | None]:
    """Return (is_offpeak_now, active_span, next_offpeak_start) using active tariff or config windows."""
    rates = _get_active_tariff_rates(coordinator)
    if (
        rates is not None
        and rates.pairing_id != "custom_manual"
        and not rates.import_is_dynamic
        and len(rates.offpeak_mask) >= 96
    ):
        sm = _resolve_dispatch_slot_minutes(coordinator, active_rates=rates)
        spd = 1440 // sm
        n_mask = len(rates.offpeak_mask)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        slot_idx = min(spd - 1, max(0, (now.hour * (60 // sm)) + (now.minute // sm)))
        mask = rates.offpeak_mask

        if mask[slot_idx]:
            s_i = slot_idx
            while s_i > 0 and mask[s_i - 1]:
                s_i -= 1
            e_i = slot_idx + 1
            while e_i < n_mask and mask[e_i]:
                e_i += 1
            span_start = midnight + datetime.timedelta(minutes=sm * s_i)
            span_end = midnight + datetime.timedelta(minutes=sm * e_i)
            next_start = None
            for k in range(e_i, n_mask):
                if mask[k]:
                    next_start = midnight + datetime.timedelta(minutes=sm * k)
                    break
            return True, (span_start, span_end), next_start

        next_start = None
        for k in range(slot_idx + 1, n_mask):
            if mask[k]:
                next_start = midnight + datetime.timedelta(minutes=sm * k)
                break
        return False, None, next_start

    windows = get_offpeak_windows(coordinator)
    active_span = get_active_offpeak_span(now, windows)
    next_start = get_next_offpeak_start(now, windows, max_lookahead_hours=48)
    return active_span is not None, active_span, next_start


def _get_upcoming_on_grid_reason(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    lookahead_sec: int = PRECONNECT_LOOKAHEAD_SEC,
) -> str:
    """Return a non-empty reason if an On-Grid charge/export slot starts within lookahead_sec."""
    next_slot_dt = now + datetime.timedelta(seconds=lookahead_sec)

    # 1. Upcoming Free Energy session starting within lookahead window
    for st_dt, et_dt in extract_free_energy_sessions(coordinator):
        if now < st_dt <= next_slot_dt and next_slot_dt < et_dt:
            return "Pre-Connect: Free Energy Slot Starting"

    # 1B. Upcoming Supplier Smart Slot (e.g. Octopus IOG / EDF planned_dispatches) starting within lookahead window
    for st_dt, et_dt in extract_upcoming_smart_slot_starts(coordinator):
        if now < st_dt <= next_slot_dt and next_slot_dt < et_dt:
            return (
                f"Pre-Connect: Switching On-Grid ahead of upcoming supplier smart slot "
                f"({st_dt.strftime('%H:%M')}) — waiting for EV draw before charging house battery."
            )

    sm = _resolve_dispatch_slot_minutes(coordinator)
    slot_ms = sm * 60000
    current_slot_floor = now.replace(minute=(now.minute // sm) * sm, second=0, microsecond=0)
    next_slot_floor = next_slot_dt.replace(
        minute=(next_slot_dt.minute // sm) * sm, second=0, microsecond=0
    )
    if next_slot_floor <= current_slot_floor:
        return ""

    now_op, _, _ = _get_tariff_offpeak_span(coordinator, current_slot_floor)
    next_op, _, _ = _get_tariff_offpeak_span(coordinator, next_slot_floor)
    if (not now_op) and next_op:
        return f"Pre-Connect: Off-Peak Window Starting ({next_slot_floor.strftime('%H:%M')})"

    sim_attrs = coordinator.data.get("simulator_attrs", {})
    if sim_attrs.get("test_override_active", False):
        return ""

    exp_sched, chg_sched, _, _, _ = _get_active_sim_schedules(sim_attrs)
    eff_slot_ms = _infer_schedule_slot_ms(exp_sched or chg_sched, slot_ms)
    next_slot_ms = int(next_slot_dt.timestamp() * 1000)

    for pt in exp_sched:
        if pt[0] <= next_slot_ms < pt[0] + eff_slot_ms and float(pt[1]) <= -0.5:
            return (
                f"Pre-Connect: Scheduled {abs(float(pt[1])):.1f}kW Export "
                f"at {next_slot_floor.strftime('%H:%M')}"
            )

    for pt in chg_sched:
        if pt[0] <= next_slot_ms < pt[0] + eff_slot_ms and float(pt[1]) >= 0.5:
            return (
                f"Pre-Connect: Scheduled {float(pt[1]):.1f}kW Charge "
                f"at {next_slot_floor.strftime('%H:%M')}"
            )

    return ""


def _describe_active_export_horizon(
    export_schedule: list[Any], current_idx: int, active_kw: float
) -> str:
    """Walk contiguous 30-min export slots to report next power change and final stop time."""
    if current_idx < 0 or current_idx >= len(export_schedule):
        return ""

    slot_ms = _infer_schedule_slot_ms(export_schedule, 1800000)
    first_point = export_schedule[current_idx]
    prev_st_ms = int(first_point[0])
    change_lbl = ""
    change_kw = 0.0
    stop_ms = prev_st_ms + slot_ms

    for j in range(current_idx + 1, len(export_schedule)):
        pt = export_schedule[j]
        st_ms = int(pt[0])
        if st_ms != prev_st_ms + slot_ms:
            stop_ms = prev_st_ms + slot_ms
            break
        raw_kw = float(pt[1])
        next_kw = abs(raw_kw) if raw_kw < 0.0 else 0.0
        if next_kw <= 0.05:
            stop_ms = st_ms
            break
        if not change_lbl and abs(next_kw - active_kw) >= 0.2:
            change_lbl = datetime.datetime.fromtimestamp(st_ms / 1000.0).strftime("%H:%M")
            change_kw = next_kw
        prev_st_ms = st_ms
        stop_ms = st_ms + slot_ms

    stop_lbl = datetime.datetime.fromtimestamp(stop_ms / 1000.0).strftime("%H:%M")
    if change_lbl and change_lbl != stop_lbl:
        return f" until {change_lbl}, then {change_kw:.1f} kW until {stop_lbl}"
    return f" until {stop_lbl}"


def _describe_active_charge_horizon(
    charge_schedule: list[Any], current_idx: int, active_kw: float
) -> str:
    """Walk contiguous 30-min charge slots to report next power change and final stop time."""
    if current_idx < 0 or current_idx >= len(charge_schedule):
        return ""

    slot_ms = _infer_schedule_slot_ms(charge_schedule, 1800000)
    first_point = charge_schedule[current_idx]
    prev_st_ms = int(first_point[0])
    change_lbl = ""
    change_kw = 0.0
    stop_ms = prev_st_ms + slot_ms

    for j in range(current_idx + 1, len(charge_schedule)):
        pt = charge_schedule[j]
        st_ms = int(pt[0])
        if st_ms != prev_st_ms + slot_ms:
            stop_ms = prev_st_ms + slot_ms
            break
        next_kw = max(0.0, float(pt[1]))
        if next_kw < 0.5:
            stop_ms = st_ms
            break
        if not change_lbl and abs(next_kw - active_kw) >= 0.2:
            change_lbl = datetime.datetime.fromtimestamp(st_ms / 1000.0).strftime("%H:%M")
            change_kw = next_kw
        prev_st_ms = st_ms
        stop_ms = st_ms + slot_ms

    stop_lbl = datetime.datetime.fromtimestamp(stop_ms / 1000.0).strftime("%H:%M")
    if change_lbl and change_lbl != stop_lbl:
        return f" until {change_lbl}, then {change_kw:.1f} kW until {stop_lbl}"
    return f" until {stop_lbl}"


def _describe_next_scheduled_slot(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> str:
    """Return a concise description of the next DP-planned export/charge slot or off-peak window."""
    sim_attrs = coordinator.data.get("simulator_attrs", {})
    if not sim_attrs.get("test_override_active", False):
        _, _, _, today_rows, tomorrow_rows = _get_active_sim_schedules(sim_attrs)
        midnight_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        now_ms = int(now.timestamp() * 1000)

        for idx, row in enumerate([*today_rows, *tomorrow_rows]):
            if not isinstance(row, dict):
                continue
            st_ms = row.get("start_ms")
            if st_ms is not None:
                if int(st_ms) <= now_ms:
                    continue
            else:
                slot_dt = midnight_today + datetime.timedelta(minutes=30 * idx)
                if slot_dt <= now:
                    continue

            state_icon = str(row.get("state") or "")
            raw_time = str(row.get("time") or "").strip()
            time_lbl = raw_time.split()[-1] if raw_time else ""
            kw = float(row.get("kw") or 0.0)
            if state_icon == "📤" and kw > 0.1 and time_lbl:
                exp_p = float(row.get("export_p") or 0.0)
                return f"next export {kw:.1f} kW at {time_lbl} ({exp_p:.1f}p)"
            if state_icon == "📥" and kw > 0.1 and time_lbl:
                imp_p = float(row.get("import_p") or 0.0)
                return f"next charge {kw:.1f} kW at {time_lbl} ({imp_p:.1f}p)"

    _, _, next_op = _get_tariff_offpeak_span(coordinator, now)
    if next_op is not None:
        return f"Off-Peak at {next_op.strftime('%H:%M')}"
    return ""


async def _dispatch_inverter_intent(
    coordinator: GridIQCoordinator,
    intent: InverterIntent,
    *,
    signed_export_kw: float = 0.0,
    min_soc_pct: float | None = None,
) -> DispatchOutcome:
    """Execute an abstract InverterIntent and update legacy telemetry/register attributes."""
    adapter = get_active_inverter_adapter(coordinator)
    backend = adapter.adapter_id
    eff_caps = adapter.effective_capabilities(coordinator.config)

    charge_only_active = bool(getattr(coordinator, "is_charge_only_mode", False))
    if charge_only_active and intent.intent == InverterIntentType.FORCE_EXPORT:
        intent = replace(
            intent,
            intent=InverterIntentType.SELF_USE,
            target_power_kw=None,
            reason="Charge-Only Mode active — forced battery export suppressed (holding Self-Use).",
        )
        signed_export_kw = 0.0

    shadow_info = get_shadow_mode_status(coordinator)
    if shadow_info["active"] and intent.intent != InverterIntentType.SAFE_PARK:
        target_export_w = int(round(signed_export_kw * 1000.0))
        coordinator.data["inverter_dispatch_command"] = f"Shadow ({adapter.format_dispatch_display(intent, target_export_w)})"
        coordinator.data["inverter_dispatch_attrs"] = {
            "inverter_backend": backend,
            "intent": intent.intent.value,
            "shadow_mode_active": True,
            "would_command_export_w": target_export_w,
            "would_command_soc_pct": min_soc_pct if min_soc_pct is not None else intent.target_soc_pct,
            "display": f"Shadow Mode (Would {adapter.format_dispatch_display(intent, target_export_w)})",
        }
        would_txt = intent.reason or f"{intent.intent.value} ({signed_export_kw:+.2f} kW)"
        return DispatchOutcome(
            applied=False,
            reason_code="shadow_mode",
            decision_summary=f"Shadow Mode (read-only) — would: {would_txt}",
            details={"shadow_mode": shadow_info, "would_export_kw": round(signed_export_kw, 2)},
        )
    step_pct = eff_caps.min_soc_step_pct
    max_writable_soc = eff_caps.max_writable_reserve_soc

    # Never write Minimum SoC until original_min_soc_pct has actually been read and saved
    baseline = coordinator.storage.get_inverter_baseline()
    min_soc_readable = baseline.get("original_min_soc_pct") is not None
    from .secondary_battery import (
        async_execute_secondary_intent,
        compute_dual_battery_split,
        is_secondary_battery_enabled,
        read_secondary_battery_telemetry,
    )

    sec_split_intent: InverterIntent | None = None
    sec_split_meta: dict[str, Any] = {"enabled": False}
    if is_secondary_battery_enabled(coordinator.config) and intent.intent != InverterIntentType.SAFE_PARK:
        sec_tel = read_secondary_battery_telemetry(coordinator)
        p_tel = read_inverter_telemetry(coordinator)
        grid_pos_now = int(coordinator.data.get("grid_connection_mode_int", 1) or 1)
        outage_now = bool((coordinator.data.get("grid_outage") or {}).get("active", False))
        p_inv_eff = float(coordinator.controls.get("inverter_efficiency", 0.96) or 0.96)
        p_dc_eff = float(coordinator.controls.get("round_trip_efficiency", 0.92) or 0.92)
        p_rte_pct = (p_inv_eff * p_inv_eff * p_dc_eff) * 100.0
        p_chg_max = float(coordinator.controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW) or DEFAULT_MAX_CHARGE_RATE_KW)
        p_dis_max = float(coordinator.controls.get("inverter_offgrid_limit_kw", 7.0) or 7.0) * (3.0 if getattr(coordinator, "is_three_phase", False) else 1.0)
        p_floor = float(coordinator.controls.get("min_target_soc", 15.0) or 15.0)
        net_home_kw = max(0.0, float(p_tel.home_power_kw) - max(0.0, float(p_tel.pv_power_kw)))
        intent, sec_split_intent, sec_split_meta = compute_dual_battery_split(
            primary_intent=intent,
            primary_soc_pct=p_tel.battery_soc_pct,
            primary_eff_pct=p_rte_pct,
            primary_max_charge_kw=p_chg_max,
            primary_max_discharge_kw=p_dis_max,
            primary_floor_pct=p_floor,
            net_home_demand_kw=net_home_kw,
            secondary=sec_tel,
            is_islanded=(grid_pos_now == 2),
            grid_outage_active=outage_now,
        )
        if intent.intent == InverterIntentType.FORCE_EXPORT and intent.target_power_kw is not None:
            signed_export_kw = float(intent.target_power_kw)

    raw_fs_min = int(coordinator.config.get("hardware_failsafe_minutes", 0) or 0)
    eff_intent = (
        replace(intent, failsafe_minutes=raw_fs_min)
        if (raw_fs_min >= 30 and intent.failsafe_minutes is None and intent.intent != InverterIntentType.SAFE_PARK)
        else intent
    )
    eff_min_soc_pct = min_soc_pct
    if intent.intent != InverterIntentType.SAFE_PARK and not min_soc_readable:
        if intent.target_soc_pct is not None or min_soc_pct is not None:
            _LOGGER.debug(
                "GridIQ (%s): skipping Minimum SoC write because original_min_soc_pct has not been read yet",
                backend,
            )
            eff_intent = replace(intent, target_soc_pct=None)
            eff_min_soc_pct = None

    has_soc_target = (eff_min_soc_pct is not None) or (eff_intent.target_soc_pct is not None)
    snapped_soc_pct: int | None = None
    hw_soc_register_val: int | None = None
    if has_soc_target:
        eff_soc = (
            float(eff_min_soc_pct)
            if eff_min_soc_pct is not None
            else float(eff_intent.target_soc_pct)
        )
        snapped_soc_pct = _snap_soc(
            eff_soc, step_pct=step_pct, max_soc_pct=max_writable_soc
        )
        if eff_intent.target_soc_pct is not None:
            eff_intent = replace(eff_intent, target_soc_pct=float(snapped_soc_pct))
        hw_soc_register_val = snapped_soc_pct * 10

    target_export_w = max(-32000, min(32000, int(round(signed_export_kw * 1000.0))))

    outcome = await async_execute_inverter_intent(coordinator, eff_intent)
    reg_display = adapter.format_dispatch_display(eff_intent, target_export_w)

    coordinator.data["inverter_dispatch_command"] = reg_display
    coordinator.data["inverter_dispatch_attrs"] = {
        "inverter_backend": backend,
        "intent": eff_intent.intent.value,
        "applied": outcome.applied,
        "reason_code": outcome.reason_code,
        "decision_summary": outcome.decision_summary,
        "target_export_kw": signed_export_kw,
        "signed_grid_setpoint_w": -target_export_w,
        "target_min_soc_pct": snapped_soc_pct,
    }

    if (
        snapped_soc_pct is not None
        and 10 <= snapped_soc_pct <= 100
        and (snapped_soc_pct % 5 == 0)
    ):
        coordinator.controls["battery_min_soc"] = f"{snapped_soc_pct}%"

    if sec_split_meta.get("enabled"):
        await async_execute_secondary_intent(coordinator, sec_split_intent, sec_split_meta)

    return outcome


_INVERTER_RESTORE_RETRY_DELAY_SEC = 60.0
_RESTORE_VERIFY_TIMEOUT_SEC = 20.0
_RESTORE_VERIFY_POLL_SEC = 1.0


def _cancel_inverter_restore_retry(coordinator: GridIQCoordinator) -> None:
    """Cancel any scheduled inverter restore retry callback."""
    prev_unsub = getattr(coordinator, "_inv_restore_retry_unsub", None)
    if callable(prev_unsub):
        prev_unsub()
    coordinator._inv_restore_retry_unsub = None


def _cancel_smart_slot_verify_timer(coordinator: GridIQCoordinator) -> None:
    """Cancel any pending one-shot smart-slot verification confirmation callback."""
    prev_unsub = getattr(coordinator, "_smart_slot_verify_unsub", None)
    if callable(prev_unsub):
        prev_unsub()
    coordinator._smart_slot_verify_unsub = None


def _schedule_smart_slot_verify_timer(
    coordinator: GridIQCoordinator, delay_sec: float
) -> None:
    """Schedule a one-shot dispatcher re-run when EV draw confirmation finishes."""
    _cancel_smart_slot_verify_timer(coordinator)
    wait_s = max(2.0, min(65.0, float(delay_sec)))

    @callback
    def _on_verify_ready(_now: Any) -> None:
        coordinator._smart_slot_verify_unsub = None
        if coordinator.controls.get("dispatcher_enable", True) and not getattr(
            coordinator, "commissioning_active", False
        ):
            coordinator.hass.async_create_task(coordinator.async_run_dispatcher())

    coordinator._smart_slot_verify_unsub = async_call_later(
        coordinator.hass, wait_s, _on_verify_ready
    )


async def async_restore_inverter_baseline(
    coordinator: GridIQCoordinator,
    *,
    reason: str = "GridIQ Stopped — Restored Original Settings",
    clear_baseline: bool = False,
    only_modified: bool = False,
    schedule_retry: bool = True,
) -> DispatchOutcome | None:
    """Restore original inverter settings with 3-way user-change check, settle polling, and safe retry."""
    storage = coordinator.storage
    baseline = storage.get_inverter_baseline()
    has_saved = any(
        baseline.get(k) is not None
        for k in (
            "original_min_soc_pct",
            "original_charge_limit",
            "original_discharge_limit",
            "original_work_mode",
            "original_export_limit",
        )
    ) or bool(baseline.get("pv_curtailment_active")) or bool(baseline.get("extra_originals"))
    modified = storage.get_modified_inverter_fields()
    if (
        not has_saved
        and not baseline.get("active_control")
        and not baseline.get("restore_pending")
    ) or (only_modified and not modified and not baseline.get("pv_curtailment_active")):
        _cancel_inverter_restore_retry(coordinator)
        baseline["active_control"] = False
        baseline["restore_pending"] = False
        if clear_baseline:
            storage.clear_inverter_baseline()
        from .secondary_battery import async_restore_secondary_baseline

        await async_restore_secondary_baseline(
            coordinator,
            reason=reason,
            clear_baseline=clear_baseline,
        )
        return None

    from .secondary_battery import async_restore_secondary_baseline

    await async_restore_secondary_baseline(
        coordinator,
        reason=reason,
        clear_baseline=clear_baseline,
    )

    adapter = get_active_inverter_adapter(coordinator)

    to_rewrite, offline, rec_changed = reconcile_inverter_baseline(
        coordinator, only_modified=only_modified, clear_resolved=True
    )
    if rec_changed:
        await storage.async_save()

    curt_pending = bool(baseline.get("pv_curtailment_active"))
    if not to_rewrite and not offline and not curt_pending:
        await async_restore_battery_preheat(coordinator, reason=reason)
        _cancel_inverter_restore_retry(coordinator)
        if hasattr(coordinator, "_preheat_runtime"):
            coordinator._preheat_runtime["active"] = False
            coordinator._preheat_runtime["started_at"] = None
        baseline["active_control"] = False
        baseline["restore_pending"] = False
        if clear_baseline:
            storage.clear_inverter_baseline()
        await storage.async_save()
        return None

    restore_soc = (
        float(baseline["original_min_soc_pct"])
        if "min_soc" in to_rewrite and baseline.get("original_min_soc_pct") is not None
        else None
    )
    restore_chg = baseline.get("original_charge_limit") if "charge_limit" in to_rewrite else None
    restore_dis = baseline.get("original_discharge_limit") if "discharge_limit" in to_rewrite else None
    restore_exp = baseline.get("original_export_limit") if "export_limit" in to_rewrite else None
    restore_wm = baseline.get("original_work_mode") if "work_mode" in to_rewrite else None
    max_exp_ctrl = max(
        0.0,
        float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)),
    )

    grid_relay_ok = True
    if "grid_mode" in to_rewrite or "vebus_mode" in to_rewrite:
        grid_relay_ok, _ = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, reason, allow_during_shadow_handback=True
        )
    elif "grid_mode" in offline or "vebus_mode" in offline:
        grid_relay_ok = False

    extra_origs = baseline.get("extra_originals") if isinstance(baseline.get("extra_originals"), dict) else {}
    deferred_gate_eids = {
        e
        for e in (
            str(coordinator.config.get(CONF_SIGEN_REMOTE_EMS_SWITCH) or "").strip(),
            str(coordinator.config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip(),
        )
        if e
    }
    restore_extras_now: dict[str, Any] = {}
    deferred_extras: dict[str, Any] = {}
    for f_key in sorted(to_rewrite):
        if f_key.startswith("extra:"):
            eid = f_key[6:]
            if eid in extra_origs:
                if eid in deferred_gate_eids:
                    deferred_extras[eid] = extra_origs[eid]
                else:
                    restore_extras_now[eid] = extra_origs[eid]

    safe_park_intent = InverterIntent(
        intent=InverterIntentType.SAFE_PARK,
        target_power_kw=None,
        target_soc_pct=restore_soc,
        max_export_rate_kw=max_exp_ctrl if max_exp_ctrl > 0.0 else None,
        restore_charge_limit=restore_chg,
        restore_discharge_limit=restore_dis,
        restore_export_limit=restore_exp,
        restore_work_mode=restore_wm,
        restore_extras=restore_extras_now,
        pv_curtailment_active=bool(baseline.get("pv_curtailment_active", False)),
        reason=reason,
        verify_after_write=False,
    )

    core_non_relay_rw = {
        f for f in to_rewrite if f not in ("grid_mode", "vebus_mode") and not f.startswith("extra:")
    }
    if core_non_relay_rw:
        outcome = await _dispatch_inverter_intent(
            coordinator,
            safe_park_intent,
            signed_export_kw=0.0,
            min_soc_pct=restore_soc,
        )
    elif restore_extras_now or deferred_extras:
        outcome = DispatchOutcome(
            applied=True,
            reason_code="safe_park_extras_only",
            decision_summary=reason,
        )
    elif offline:
        outcome = DispatchOutcome(
            applied=False,
            reason_code="restore_target_unavailable",
            decision_summary="Inverter restore target unavailable; retaining baseline for retry.",
        )
    else:
        outcome = DispatchOutcome(
            applied=grid_relay_ok,
            reason_code="safe_park_applied" if grid_relay_ok else "grid_relay_restore_failed",
            decision_summary=reason,
        )

    extras_ok = True
    if restore_extras_now:
        extras_ok = await async_restore_inverter_extra_entities(coordinator, restore_extras_now)

    await async_restore_battery_preheat(coordinator, reason=reason)
    curt_ok = True
    if curt_pending:
        curt_out = await async_restore_pv_curtailment(coordinator, reason=reason)
        curt_ok = bool(curt_out.applied)

    if outcome.reason_code == "advisory_only":
        confirmed = bool(curt_ok and extras_ok)
        rem_rewrite: set[str] = set()
        rem_offline: set[str] = set()
    else:
        write_ok = bool(grid_relay_ok and outcome.applied and curt_ok and extras_ok)
        sp_has_rb = has_grid_setpoint_readback(coordinator)
        if write_ok and "grid_setpoint" in to_rewrite and not sp_has_rb:
            storage.clear_inverter_field("grid_setpoint")
        if write_ok and "fox_charge_period" in to_rewrite:
            storage.clear_inverter_field("fox_charge_period")

        deferred_field_keys = {f"extra:{eid}" for eid in deferred_extras}
        rem_rewrite, rem_offline, poll_changed = reconcile_inverter_baseline(
            coordinator, only_modified=only_modified, clear_resolved=True
        )
        non_def_rw = rem_rewrite - deferred_field_keys
        if write_ok and non_def_rw and not rem_offline and _RESTORE_VERIFY_TIMEOUT_SEC > 0:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + _RESTORE_VERIFY_TIMEOUT_SEC
            while non_def_rw and not rem_offline:
                remaining_s = deadline - loop.time()
                if remaining_s <= 0:
                    break
                await asyncio.sleep(min(_RESTORE_VERIFY_POLL_SEC, remaining_s))
                rem_rewrite, rem_offline, step_changed = reconcile_inverter_baseline(
                    coordinator, only_modified=only_modified, clear_resolved=True
                )
                poll_changed = poll_changed or step_changed
                non_def_rw = rem_rewrite - deferred_field_keys

        # Restore deferred master handover switches (e.g. Sigenergy remote_ems_enable OFF)
        # ONLY AFTER all primary settings & limits are confirmed restored!
        if deferred_extras and write_ok and not non_def_rw and not rem_offline:
            def_ok = await async_restore_inverter_extra_entities(coordinator, deferred_extras)
            write_ok = write_ok and def_ok
            rem_rewrite, rem_offline, def_changed = reconcile_inverter_baseline(
                coordinator, only_modified=only_modified, clear_resolved=True
            )
            poll_changed = poll_changed or def_changed
            if write_ok and rem_rewrite and not rem_offline and _RESTORE_VERIFY_TIMEOUT_SEC > 0:
                loop = asyncio.get_running_loop()
                deadline = loop.time() + _RESTORE_VERIFY_TIMEOUT_SEC
                while rem_rewrite and not rem_offline:
                    remaining_s = deadline - loop.time()
                    if remaining_s <= 0:
                        break
                    await asyncio.sleep(min(_RESTORE_VERIFY_POLL_SEC, remaining_s))
                    rem_rewrite, rem_offline, step_changed = reconcile_inverter_baseline(
                        coordinator, only_modified=only_modified, clear_resolved=True
                    )
                    poll_changed = poll_changed or step_changed

        if write_ok and "grid_setpoint" in rem_rewrite and not sp_has_rb:
            storage.clear_inverter_field("grid_setpoint")
            rem_rewrite.discard("grid_setpoint")
            poll_changed = True

        confirmed = bool(write_ok and not rem_rewrite and not rem_offline)
        if poll_changed:
            await storage.async_save()

    from ..repairs import ISSUE_BASELINE_RESTORE_PENDING, clear_repair_issue, raise_repair_issue

    if not confirmed:
        baseline["restore_pending"] = True
        await storage.async_save()
        raise_repair_issue(
            coordinator.hass,
            ISSUE_BASELINE_RESTORE_PENDING,
            translation_key=ISSUE_BASELINE_RESTORE_PENDING,
            severity="warning",
            translation_placeholders={
                "backend": str(adapter.display_name),
                "pending_fields": ", ".join(sorted(rem_rewrite | rem_offline)) or "inverter settings",
            },
        )
        fail_reason = (
            "grid_relay_restore_failed"
            if not grid_relay_ok
            else (
                "pv_curtailment_restore_failed"
                if not curt_ok
                else (
                    outcome.reason_code
                    if not outcome.applied
                    else "restore_verification_failed"
                )
            )
        )
        fail_summary = (
            "Inverter restore could not be confirmed (offline or readback mismatch) — retaining saved baseline for retry."
        )
        _LOGGER.warning(
            "GridIQ inverter baseline restore deferred (%s): %s (pending=%s offline=%s)",
            adapter.adapter_id,
            fail_summary,
            sorted(rem_rewrite),
            sorted(rem_offline),
        )
        if schedule_retry:
            _cancel_inverter_restore_retry(coordinator)

            @callback
            def _retry_inverter_restore(_now: Any) -> None:
                coordinator._inv_restore_retry_unsub = None
                if storage.get_inverter_baseline().get("restore_pending") and (
                    not coordinator.controls.get("dispatcher_enable", True)
                    or coordinator.controls.get("ess_mode") == "Stop"
                    or get_shadow_mode_status(coordinator)["active"]
                ):
                    coordinator.hass.async_create_task(coordinator.async_run_dispatcher())

            coordinator._inv_restore_retry_unsub = async_call_later(
                coordinator.hass,
                _INVERTER_RESTORE_RETRY_DELAY_SEC,
                _retry_inverter_restore,
            )
        return DispatchOutcome(
            applied=False,
            reason_code=fail_reason,
            decision_summary=fail_summary,
            details=outcome.details,
        )

    _cancel_inverter_restore_retry(coordinator)
    if hasattr(coordinator, "_preheat_runtime"):
        coordinator._preheat_runtime["active"] = False
        coordinator._preheat_runtime["started_at"] = None
    clear_repair_issue(coordinator.hass, ISSUE_BASELINE_RESTORE_PENDING)
    baseline["active_control"] = False
    baseline["restore_pending"] = False
    if clear_baseline:
        storage.clear_inverter_baseline()
    await storage.async_save()
    return outcome


def _apply_outcome_to_attrs(
    attrs: dict[str, Any],
    outcome: DispatchOutcome,
    *,
    default_summary: str,
    grid_relay_ok: bool = True,
    grid_relay_error: str = "",
) -> dict[str, Any]:
    """Attach localized decision_summary, reason_code, and hardware error visibility to attrs."""
    attrs["hardware_applied"] = outcome.applied and grid_relay_ok
    attrs["decision_reason_code"] = outcome.reason_code
    if outcome.reason_code == "shadow_mode":
        sh = outcome.details.get("shadow_mode") or {}
        attrs["shadow_mode_active"] = True
        attrs["shadow_mode_forced"] = bool(sh.get("forced", False))
        attrs["shadow_mode_manual"] = bool(sh.get("manual", False))
        attrs["shadow_mode_days_logged"] = int(sh.get("days_logged", 0))
        attrs["shadow_mode_min_days"] = int(sh.get("min_days", 7))
        attrs["shadow_mode_reason"] = str(sh.get("reason", ""))
        attrs["export_mode"] = (
            f"Shadow Mode ({sh.get('days_logged', 0)}/{sh.get('min_days', 7)}d Learning)"
            if sh.get("forced")
            else "Shadow Mode (Read-Only)"
        )
    else:
        attrs["shadow_mode_active"] = False

    if not grid_relay_ok and grid_relay_error:
        attrs["decision_summary"] = grid_relay_error
        attrs["debug_status"] = grid_relay_error
        attrs["decision_reason_code"] = "grid_relay_write_failed"
    elif not outcome.applied and outcome.reason_code == "shadow_mode":
        sh_msg = outcome.decision_summary or f"Shadow Mode (read-only) — would: {default_summary}"
        attrs["decision_summary"] = sh_msg
        attrs["debug_status"] = sh_msg
    elif not outcome.applied and outcome.reason_code == "advisory_only":
        attrs["decision_summary"] = f"{default_summary} (Advisory only — no inverter control entities)"
    elif not outcome.applied:
        err_msg = outcome.decision_summary or f"Hardware command failed ({outcome.reason_code})"
        attrs["decision_summary"] = err_msg
        attrs["debug_status"] = err_msg
    else:
        attrs["decision_summary"] = default_summary

    return attrs


async def _set_grid_connection_mode(
    coordinator: GridIQCoordinator,
    desired_mode: int,
    reason: str = "",
    *,
    allow_during_shadow_handback: bool = False,
) -> tuple[bool, bool]:
    """Switch Grid Relay mode (1=Charger, 2=Inverter, 3=On, 4=Off) with 5s soft-stop when supported."""
    adapter = get_active_inverter_adapter(coordinator)
    backend = adapter.adapter_id

    if get_shadow_mode_status(coordinator)["active"] and not allow_during_shadow_handback:
        coordinator.data["grid_switch_debug"] = "Shadow Mode (Read-Only)"
        return True, False

    if not adapter.capabilities.supports_island_mode:
        coordinator.data["grid_switch_debug"] = "On-Grid (Fixed)"
        coordinator.data["grid_switch_debug_attrs"] = {
            "inverter_backend": backend,
            "supports_island_mode": False,
            "read_sensor_raw": read_grid_connection_raw_state(coordinator),
            "read_sensor_int": None,
            "desired_mode": GRID_MODE_ON_GRID,
            "current_reason": reason or "Inverter does not support off-grid islanding",
            "last_transition": "N/A",
            "last_transition_time": "Never",
            "last_transition_reason": "N/A",
        }
        return True, False

    raw_pos = read_grid_connection_raw_state(coordinator)
    current_mode = read_grid_connection_mode(coordinator)

    mode_label = _GRID_MODE_LABELS.get(desired_mode, f"Mode {desired_mode}")
    prev_attrs = coordinator.data.get("grid_switch_debug_attrs", {})
    prev_transition = prev_attrs.get("last_transition", "None")
    prev_time = prev_attrs.get("last_transition_time", "Never")
    prev_reason = prev_attrs.get("last_transition_reason", "None")
    ok = True
    transitioned_from_offgrid = False

    if current_mode != desired_mode:
        if desired_mode in (GRID_MODE_OFF_GRID, 4) and current_mode not in (GRID_MODE_OFF_GRID, 4):
            _LOGGER.info(
                "GridIQ Soft-Stop (%s): Zeroing export for %ss before switching Grid Relay to %s",
                backend,
                SOFT_STOP_DELAY_SEC,
                mode_label,
            )
            await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=None,
                    reason="Soft-stop zeroing export before islanding",
                ),
                signed_export_kw=0.0,
                min_soc_pct=None,
            )
            await asyncio.sleep(SOFT_STOP_DELAY_SEC)

        if desired_mode != GRID_MODE_ON_GRID:
            coordinator.storage.mark_inverter_field_modified("grid_mode")
        ok = await write_grid_connection_mode(coordinator, desired_mode)
        if ok:
            if current_mode == GRID_MODE_OFF_GRID and desired_mode == GRID_MODE_ON_GRID:
                transitioned_from_offgrid = True
            prev_transition = f"{current_mode} -> {desired_mode} ({mode_label})"
            prev_time = str(dt_util.now().replace(microsecond=0))
            prev_reason = reason

    if desired_mode in _GRID_MODE_OPTIONS:
        coordinator.controls["inverter_grid_mode"] = _GRID_MODE_OPTIONS[desired_mode]

    coordinator.data["grid_switch_debug"] = mode_label
    coordinator.data["grid_switch_debug_attrs"] = {
        "inverter_backend": backend,
        "supports_island_mode": True,
        "read_sensor_raw": raw_pos,
        "read_sensor_int": current_mode,
        "desired_mode": desired_mode,
        "write_ok": ok,
        "current_reason": reason,
        "last_transition": prev_transition,
        "last_transition_time": prev_time,
        "last_transition_reason": prev_reason,
    }
    return ok, transitioned_from_offgrid


async def async_write_manual_grid_mode(
    coordinator: GridIQCoordinator, mode_int: int
) -> bool:
    """Directly write inverter grid-relay mode and pause Auto Dispatch across restarts."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        _LOGGER.info(
            "Ignoring Grid Relay mode write (%s) — inverter '%s' does not support islanding",
            mode_int,
            adapter.display_name,
        )
        return False

    if mode_int not in _GRID_MODE_LABELS:
        _LOGGER.warning("Ignoring invalid manual Grid Relay mode: %s", mode_int)
        return False

    async with coordinator._dispatch_lock:
        mode_label = _GRID_MODE_LABELS[mode_int]
        _LOGGER.info(
            "GridIQ Manual Override: Setting Grid Relay Mode -> %s (%s) and pausing Auto Dispatch",
            mode_int,
            mode_label,
        )
        ok, _ = await _set_grid_connection_mode(
            coordinator, mode_int, f"Manual Override ({mode_label})"
        )

        msg = (
            f"Manual Hardware Override: Grid mode set to {mode_label} — "
            "Auto Dispatch paused (tap Auto to resume)."
        )
        coordinator.controls["dispatcher_enable"] = False
        coordinator.controls["ess_mode"] = "Stop"
        coordinator._kill_switch_parked = True
        coordinator._manual_override_note = msg
        _cancel_inverter_restore_retry(coordinator)
        coordinator.storage.clear_inverter_baseline()
        coordinator.storage.update_dispatch_state(
            dispatcher_enable=False,
            ess_mode="Stop",
            kill_switch_parked=True,
            manual_override_note=msg,
        )
        await coordinator.storage.async_save()

        target_attrs = dict(coordinator.data.get("target_export_attrs", {}))
        target_attrs["ess_mode"] = "Stop"
        target_attrs["export_mode"] = "Manual Hardware Override"
        target_attrs["grid_connection_mode"] = mode_label
        target_attrs["decision_reason_code"] = "manual_grid_mode_override"
        target_attrs["debug_status"] = msg
        target_attrs["decision_summary"] = msg
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = target_attrs

        coordinator.async_set_updated_data(coordinator.data)
        return ok


async def async_write_manual_min_soc(
    coordinator: GridIQCoordinator, soc_pct: float
) -> bool:
    """Directly write ESS Minimum SoC from the native select."""
    adapter = get_active_inverter_adapter(coordinator)
    backend = adapter.adapter_id
    eff_caps = adapter.effective_capabilities(coordinator.config)
    snapped_soc_pct = _snap_soc(
        soc_pct,
        step_pct=eff_caps.min_soc_step_pct,
        max_soc_pct=eff_caps.max_writable_reserve_soc,
    )

    async with coordinator._dispatch_lock:
        _LOGGER.info(
            "GridIQ Manual Override (%s): Setting Battery Min Reserve SoC -> %d%%",
            backend,
            snapped_soc_pct,
        )
        ok = await write_ess_min_soc(
            coordinator, snapped_soc_pct, record_last_written=False
        )
        if 10 <= snapped_soc_pct <= 100 and (snapped_soc_pct % 5 == 0):
            coordinator.controls["battery_min_soc"] = f"{snapped_soc_pct}%"

        coordinator.storage.clear_inverter_field("min_soc")
        remaining_mods = coordinator.storage.get_modified_inverter_fields()
        inv_base = coordinator.storage.get_inverter_baseline()
        if not remaining_mods and not inv_base.get("pv_curtailment_active"):
            inv_base["restore_pending"] = False
            _cancel_inverter_restore_retry(coordinator)
        await coordinator.storage.async_save()

        reg_attrs = dict(coordinator.data.get("inverter_dispatch_attrs", {}))
        reg_attrs["inverter_backend"] = backend
        reg_attrs["target_min_soc_pct"] = snapped_soc_pct
        coordinator.data["inverter_dispatch_attrs"] = reg_attrs

        if not coordinator.controls.get("dispatcher_enable", True):
            msg = (
                f"Stopped (Manual Hold: ESS Min SoC @ {snapped_soc_pct}% — Auto Dispatch paused)."
            )
            coordinator._kill_switch_parked = True
            coordinator._manual_override_note = msg
            coordinator.storage.update_dispatch_state(
                dispatcher_enable=False,
                ess_mode="Stop",
                kill_switch_parked=True,
                manual_override_note=msg,
            )
            await coordinator.storage.async_save()

            target_attrs = dict(coordinator.data.get("target_export_attrs", {}))
            target_attrs["debug_status"] = msg
            target_attrs["decision_summary"] = msg
            coordinator.data["target_export_attrs"] = target_attrs

        coordinator.async_set_updated_data(coordinator.data)
        return ok


async def async_preconnect_grid(coordinator: GridIQCoordinator) -> None:
    """Pre-connect Grid Relay On-Grid 90s before a scheduled charge/export half-hour slot."""
    controls = coordinator.controls
    if not controls.get("dispatcher_enable", True) or get_shadow_mode_status(coordinator)["active"]:
        return
    if str(controls.get("ess_mode", "Auto")) != "Auto":
        return
    if not controls.get("off_grid_idle_enable", False):
        return

    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        return
    if read_grid_connection_mode(coordinator) != GRID_MODE_OFF_GRID:
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    reason = _get_upcoming_on_grid_reason(coordinator, now, PRECONNECT_LOOKAHEAD_SEC)
    if reason:
        _LOGGER.info(
            "GridIQ %s — switching Grid Relay On-Grid early for AC-In sync", reason
        )
        hw_min_soc_pct, _ = _resolve_effective_hw_min_soc(
            coordinator, float(controls.get("min_target_soc", 20.0))
        )
        await _set_grid_connection_mode(coordinator, GRID_MODE_ON_GRID, reason)
        await _dispatch_inverter_intent(
            coordinator,
            InverterIntent(
                intent=InverterIntentType.SELF_USE,
                target_power_kw=None,
                target_soc_pct=hw_min_soc_pct,
                reason=reason,
                **_get_restore_kwargs(coordinator),
            ),
            signed_export_kw=0.0,
            min_soc_pct=hw_min_soc_pct,
        )
        t_attrs = dict(coordinator.data.get("target_export_attrs") or {})
        t_attrs["grid_connection_mode"] = "On-Grid"
        t_attrs["export_mode"] = "Pre-Connect (On-Grid)"
        t_attrs["decision_reason_code"] = "preconnect_upcoming_slot"
        t_attrs["decision_summary"] = reason
        t_attrs["debug_status"] = reason
        coordinator.data["target_export_attrs"] = t_attrs
        record_decision_event(
            coordinator,
            category="inverter",
            title="Pre-Connect On-Grid for Upcoming Slot",
            detail=reason,
            severity="info",
            dedupe_key="preconnect_slot",
            signature=reason,
        )



def _find_upcoming_heavy_slot(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    lead_min: float,
    *,
    charge_only_mode: bool = False,
) -> tuple[str, float, str] | None:
    """Return (kind, kw, start_hhmm) if a heavy Charge/Export slot is active or starts within lead_min."""
    horizon_end = now + datetime.timedelta(minutes=max(15.0, float(lead_min)))
    now_ms = int(now.timestamp() * 1000)
    end_ms = int(horizon_end.timestamp() * 1000)
    sim_attrs = coordinator.data.get("simulator_attrs", {}) or {}

    if not sim_attrs.get("test_override_active", False):
        exp_sched, chg_sched, _, _, _ = _get_active_sim_schedules(sim_attrs)
        for pt in chg_sched:
            try:
                st_ms = int(pt[0])
                kw = float(pt[1])
            except (TypeError, ValueError, IndexError):
                continue
            if kw >= BATTERY_PREHEAT_MIN_SLOT_KW and (st_ms + 1800000) > now_ms and st_ms <= end_ms:
                lbl = datetime.datetime.fromtimestamp(st_ms / 1000.0).strftime("%H:%M")
                return ("charge", kw, lbl)

        if not charge_only_mode:
            for pt in exp_sched:
                try:
                    st_ms = int(pt[0])
                    kw = abs(float(pt[1])) if float(pt[1]) < 0.0 else 0.0
                except (TypeError, ValueError, IndexError):
                    continue
                if kw >= BATTERY_PREHEAT_MIN_SLOT_KW and (st_ms + 1800000) > now_ms and st_ms <= end_ms:
                    lbl = datetime.datetime.fromtimestamp(st_ms / 1000.0).strftime("%H:%M")
                    return ("export", kw, lbl)

    check_dt = now
    while check_dt <= horizon_end:
        is_op, _, _ = _get_tariff_offpeak_span(coordinator, check_dt)
        if is_op:
            return ("offpeak", float(coordinator.controls.get("max_charge_rate", 3.0)), check_dt.strftime("%H:%M"))
        check_dt += datetime.timedelta(minutes=15)

    return None


async def async_manage_battery_preheat(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    *,
    batt_temp_c: float,
    batt_temp_measured: bool,
    supports_battery_preheat: bool,
    shadow_active: bool,
    charge_only_mode: bool = False,
) -> dict[str, Any]:
    """Evaluate and safely drive native battery pack preheating before heavy cold-weather import/export."""
    rt = getattr(coordinator, "_preheat_runtime", None)
    if not isinstance(rt, dict):
        rt = {"active": False, "started_at": None, "cooldown_until": None}
        coordinator._preheat_runtime = rt  # type: ignore[attr-defined]

    controls = coordinator.controls
    enabled = bool(controls.get("battery_preheat_enable", DEFAULT_BATTERY_PREHEAT_ENABLED))
    target_c = float(controls.get("battery_preheat_target_temp", DEFAULT_BATTERY_PREHEAT_TARGET_C))
    lead_min = float(controls.get("battery_preheat_lead_min", DEFAULT_BATTERY_PREHEAT_LEAD_MIN))

    if not supports_battery_preheat:
        info = {
            "supported": False,
            "enabled": False,
            "active": False,
            "status": "Unsupported",
            "reason": "Active inverter does not advertise native battery heating.",
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    if shadow_active or (not enabled) or getattr(coordinator, "commissioning_active", False):
        if rt.get("active"):
            await async_restore_battery_preheat(
                coordinator,
                reason="Battery preheating paused (disabled or Shadow Mode active).",
            )
            rt["active"] = False
            rt["started_at"] = None
        status = "Paused (Shadow Mode)" if shadow_active else "Disabled"
        info = {
            "supported": True,
            "enabled": enabled,
            "active": False,
            "status": status,
            "reason": f"Battery preheating {status.lower()}.",
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    if not batt_temp_measured:
        if rt.get("active"):
            await async_set_battery_preheat(
                coordinator, False, reason="Battery temperature sensor unavailable — stopping preheat safely."
            )
            rt["active"] = False
            rt["started_at"] = None
        info = {
            "supported": True,
            "enabled": True,
            "active": False,
            "status": "Standby (No Temp Sensor)",
            "reason": "Waiting for valid battery temperature reading before preheating.",
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    started_at = rt.get("started_at")
    if rt.get("active") and isinstance(started_at, datetime.datetime):
        elapsed_min = (now - started_at).total_seconds() / 60.0
        if elapsed_min >= BATTERY_PREHEAT_MAX_RUNTIME_MIN:
            await async_set_battery_preheat(
                coordinator,
                False,
                reason=f"Battery preheating stopped — reached {int(BATTERY_PREHEAT_MAX_RUNTIME_MIN)} min safety limit.",
            )
            rt["active"] = False
            rt["started_at"] = None
            rt["cooldown_until"] = now + datetime.timedelta(minutes=60)
            info = {
                "supported": True,
                "enabled": True,
                "active": False,
                "status": "Safety Cutoff (2h Max)",
                "reason": f"Reached {int(BATTERY_PREHEAT_MAX_RUNTIME_MIN)} min max runtime at {batt_temp_c:.1f}°C; cooling down 60 min.",
                "target_temp_c": target_c,
                "lead_min": lead_min,
            }
            coordinator.data["battery_preheat"] = info
            return info

    cooldown_until = rt.get("cooldown_until")
    if isinstance(cooldown_until, datetime.datetime) and now < cooldown_until:
        info = {
            "supported": True,
            "enabled": True,
            "active": False,
            "status": "Safety Cooldown",
            "reason": f"Preheat safety cooldown active until {cooldown_until.strftime('%H:%M')}.",
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    if batt_temp_c >= target_c:
        if rt.get("active"):
            await async_set_battery_preheat(
                coordinator,
                False,
                reason=f"Battery reached target {batt_temp_c:.1f}°C (≥ {target_c:.0f}°C) — preheating complete.",
            )
            rt["active"] = False
            rt["started_at"] = None
        info = {
            "supported": True,
            "enabled": True,
            "active": False,
            "status": f"Warm ({batt_temp_c:.1f}°C ≥ {target_c:.0f}°C)",
            "reason": f"Pack temperature ({batt_temp_c:.1f}°C) is at or above target {target_c:.0f}°C.",
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    upcoming = _find_upcoming_heavy_slot(
        coordinator, now, lead_min, charge_only_mode=charge_only_mode
    )
    if upcoming is not None:
        slot_kind, slot_kw, slot_lbl = upcoming
        reason = (
            f"Preheating cold pack ({batt_temp_c:.1f}°C → {target_c:.0f}°C) "
            f"ahead of {slot_kind} ({slot_kw:.1f} kW at {slot_lbl})."
        )
        out = await async_set_battery_preheat(coordinator, True, reason=reason)
        if out.applied:
            if not rt.get("active"):
                rt["started_at"] = now
            rt["active"] = True
        info = {
            "supported": True,
            "enabled": True,
            "active": bool(rt.get("active")),
            "status": f"Preheating ({batt_temp_c:.1f}°C → {target_c:.0f}°C)" if rt.get("active") else "Preheat Write Failed",
            "reason": reason,
            "target_temp_c": target_c,
            "lead_min": lead_min,
        }
        coordinator.data["battery_preheat"] = info
        return info

    if rt.get("active"):
        await async_set_battery_preheat(
            coordinator,
            False,
            reason="Scheduled window finished — stopping battery preheating.",
        )
        rt["active"] = False
        rt["started_at"] = None
    info = {
        "supported": True,
        "enabled": True,
        "active": False,
        "status": f"Armed ({batt_temp_c:.1f}°C · Wait for Slot)",
        "reason": f"Cold ({batt_temp_c:.1f}°C < {target_c:.0f}°C), no ≥{BATTERY_PREHEAT_MIN_SLOT_KW:.0f} kW slot within {int(lead_min)} min.",
        "target_temp_c": target_c,
        "lead_min": lead_min,
    }
    coordinator.data["battery_preheat"] = info
    return info


def _compute_chronological_dynamic_floor_kwh(
    segments: list[tuple[float, float]],
    *,
    terminal_floor_kwh: float,
    battery_size_kwh: float,
    discharge_eff: float,
    charge_1way_eff: float,
) -> float:
    """Walk chronological (pv_kwh, demand_kwh) segments backward so solar timing & pack size are respected."""
    req_kwh = float(terminal_floor_kwh)
    cap_kwh = max(req_kwh + 0.1, float(battery_size_kwh))
    dis_eff = max(0.50, min(1.0, float(discharge_eff)))
    chg_eff = max(0.50, min(1.0, float(charge_1way_eff)))
    for seg_pv_kwh, seg_demand_kwh in reversed(segments):
        net_kwh = float(seg_pv_kwh) - float(seg_demand_kwh)
        if net_kwh < 0.0:
            req_kwh = min(cap_kwh, req_kwh + ((-net_kwh) / dis_eff))
        else:
            req_kwh = max(terminal_floor_kwh, req_kwh - (net_kwh * chg_eff))
    return req_kwh


def _estimate_neg_export_window_overflow_kwh(
    *,
    now: datetime.datetime,
    slot_idx_now: int,
    active_rates: ResolvedTariffRates | None,
    curtail_threshold_p: float,
    pv_today: list[float],
    pv_tomorrow: list[float],
    load_model: dict[str, Any],
    hass: Any,
    day_type_cache: dict[datetime.date, str],
    hp_hourly_load: dict[tuple[datetime.date, int], float],
    enable_hp_quarantine: bool,
    current_soc_pct: float,
    battery_size_kwh: float,
    charge_grid_6x7: list[list[float]],
    batt_temp_c: float,
    max_charge_rate_kw: float,
    charge_1way_eff: float,
) -> tuple[float, float]:
    """Return (forecast_overflow_kwh, current_hour_expected_surplus_kw) across active negative-export block."""
    today_date = now.date()
    h_now = now.hour
    hp_now = hp_hourly_load.get((today_date, h_now), 0.0) if enable_hp_quarantine else 0.0
    ld_now = predict_hourly_load_kwh(load_model, hass, now, day_type_cache=day_type_cache) + hp_now
    cur_surplus_kw = max(0.0, float(pv_today[h_now]) - ld_now)

    if active_rates is None or not active_rates.export_p or slot_idx_now >= len(active_rates.export_p):
        return 0.0, round(cur_surplus_kw, 2)
    if float(active_rates.export_p[slot_idx_now]) >= curtail_threshold_p:
        return 0.0, round(cur_surplus_kw, 2)

    sim_soc_kwh = max(0.0, min(battery_size_kwh, (current_soc_pct / 100.0) * battery_size_kwh))
    overflow_kwh = 0.0
    base_midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    eta_1way = max(0.50, min(1.0, float(charge_1way_eff)))

    sm_ov = int(getattr(active_rates, "slot_minutes", 30) or 30)
    sm_ov = 15 if sm_ov == 15 else 30
    hrs_ov = sm_ov / 60.0
    sph_ov = 60 // sm_ov
    max_look_ov = 12 * sph_ov
    for idx in range(slot_idx_now, min(len(active_rates.export_p), slot_idx_now + max_look_ov)):
        if float(active_rates.export_p[idx]) >= curtail_threshold_p:
            break
        slot_dt = base_midnight + datetime.timedelta(minutes=sm_ov * idx)
        h = slot_dt.hour
        d_key = slot_dt.date()
        pv_arr = pv_today if d_key == today_date else pv_tomorrow
        hp_slot = (hp_hourly_load.get((d_key, h), 0.0) if enable_hp_quarantine else 0.0) / float(sph_ov)
        ld_slot = (predict_hourly_load_kwh(load_model, hass, slot_dt, day_type_cache=day_type_cache) / float(sph_ov)) + hp_slot
        pv_slot = float(pv_arr[h]) / float(sph_ov)
        surplus = max(0.0, pv_slot - ld_slot)
        if surplus <= 0.0:
            continue
        soc_pct_sim = (sim_soc_kwh / max(1.0, battery_size_kwh)) * 100.0
        taper_kw = interpolate_grid_kw(charge_grid_6x7, soc_pct_sim, batt_temp_c, max_charge_rate_kw)
        max_slot_absorb_dc = min(max(0.0, battery_size_kwh - sim_soc_kwh), taper_kw * hrs_ov)
        absorbed_dc = min(surplus * eta_1way, max_slot_absorb_dc)
        sim_soc_kwh += absorbed_dc
        overflow_kwh += max(0.0, surplus - (absorbed_dc / eta_1way))

    return round(overflow_kwh, 2), round(cur_surplus_kw, 2)


async def async_manage_pv_curtailment(
    coordinator: GridIQCoordinator,
    *,
    export_rate_p: float,
    curtail_threshold_p: float,
    supports_pv_curtailment: bool,
    shadow_active: bool,
    dispatcher_enabled: bool,
    ess_mode: str,
) -> dict[str, Any]:
    """Transition-only Zero-Export PV Curtailment controller with Decision Timeline logging."""
    opt_in = bool(
        coordinator.config.get(
            CONF_ENABLE_NEG_EXPORT_CURTAILMENT,
            DEFAULT_ENABLE_NEG_EXPORT_CURTAILMENT,
        )
    )
    baseline = coordinator.storage.get_inverter_baseline()
    currently_active = bool(baseline.get("pv_curtailment_active", False))
    want_curtail = bool(
        opt_in
        and supports_pv_curtailment
        and (not shadow_active)
        and dispatcher_enabled
        and ess_mode == "Auto"
        and float(export_rate_p) < float(curtail_threshold_p)
    )

    if want_curtail and not currently_active:
        reason = (
            f"Export rate {export_rate_p:.1f}p/kWh < {curtail_threshold_p:.1f}p threshold — "
            "switched inverter to Zero-Export so solar still powers house, battery & smart loads without paid export."
        )
        out = await async_set_pv_curtailment(coordinator, True, reason=reason)
        if out.applied:
            await coordinator.storage.async_save()
            record_decision_event(
                coordinator,
                category="inverter",
                title="Zero-Export PV Curtailment Active",
                detail=reason,
                severity="warn",
                dedupe_key="pv_curtailment",
                signature="active",
                telemetry={
                    "export_rate_p": round(float(export_rate_p), 2),
                    "threshold_p": round(float(curtail_threshold_p), 2),
                },
            )
            return {"active": True, "enabled": opt_in, "status": "Active (Zero-Export)", "reason": reason}
        return {"active": False, "enabled": opt_in, "status": f"Failed ({out.reason_code})", "reason": out.decision_summary}

    if (not want_curtail) and currently_active:
        reason = (
            f"Export rate recovered to {export_rate_p:.1f}p/kWh (≥ {curtail_threshold_p:.1f}p) — "
            "restored inverter baseline export limit."
            if float(export_rate_p) >= float(curtail_threshold_p)
            else "Zero-export PV curtailment disabled or mode changed — restored inverter baseline export limit."
        )
        out = await async_restore_pv_curtailment(coordinator, reason=reason)
        if out.applied:
            await coordinator.storage.async_save()
            record_decision_event(
                coordinator,
                category="inverter",
                title="Zero-Export PV Curtailment Cleared",
                detail=reason,
                severity="ok",
                dedupe_key="pv_curtailment",
                signature="cleared",
                telemetry={"export_rate_p": round(float(export_rate_p), 2)},
            )
            return {"active": False, "enabled": opt_in, "status": "Standby", "reason": reason}
        return {"active": currently_active, "enabled": opt_in, "status": "Restore Pending", "reason": out.decision_summary}

    return {
        "active": currently_active,
        "enabled": opt_in,
        "status": (
            "Active (Zero-Export)"
            if currently_active
            else ("Standby" if (opt_in and supports_pv_curtailment) else ("Unsupported" if not supports_pv_curtailment else "Disabled"))
        ),
        "reason": "",
    }


async def async_execute_dispatch(coordinator: GridIQCoordinator) -> None:
    """Evaluate operating mode, unified DP schedule, battery state, EV draw, and phase loads."""
    if not getattr(coordinator, "inverter_battery_enabled", True):
        coordinator.data["dispatcher_status"] = "Heat-Pump / Module-Only Mode"
        coordinator.data["dispatcher_attrs"] = {
            **(coordinator.data.get("dispatcher_attrs") or {}),
            "mode": "module_only",
            "reason": "No home battery or inverter configured — inverter dispatch skipped.",
            "inverter_battery_enabled": False,
        }
        return

    if getattr(coordinator, "commissioning_active", False):
        _LOGGER.debug("GridIQ dispatcher paused while 2-minute hardware commissioning test is active")
        return
    if getattr(coordinator, "is_offgrid_mode", False):
        from .offgrid_generator import async_execute_offgrid_dispatch, get_generator_rated_kw

        og_payload = await async_execute_offgrid_dispatch(coordinator)
        coordinator.data["grid_switch_debug"] = (
            "Off-Grid (Generator Running)"
            if og_payload.get("running")
            else "Off-Grid (Solar + Battery)"
        )
        _og_adapter = get_active_inverter_adapter(coordinator)
        _og_caps = _og_adapter.effective_capabilities(coordinator.config)
        _og_tel = _og_adapter.read_telemetry(coordinator.hass, coordinator.config)
        _og_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
        _og_floor = float(coordinator.controls.get("min_target_soc", 20.0))
        _og_gen_lim = get_generator_rated_kw(coordinator) if og_payload.get("running") else None
        _og_pa = evaluate_phase_assist(
            coordinator,
            _og_tel,
            caps=_og_caps,
            current_soc_pct=_og_soc,
            hw_min_soc_pct=_og_floor,
            ev_power_kw=max(0.0, coordinator.get_power_kw(CONF_EV_POWER, 0.0)) if coordinator.ev_enabled else 0.0,
            max_charge_rate_kw=float(coordinator.controls.get("max_charge_rate", 20.0)),
            generator_limit_kw=_og_gen_lim,
        )
        coordinator.data["phase_assist_status"] = _og_pa.status
        coordinator.data["phase_assist_attrs"] = _og_pa.to_attrs()
        if getattr(coordinator, "smart_loads_enabled", False):
            from .smart_loads import async_evaluate_smart_loads

            await async_evaluate_smart_loads(
                coordinator,
                _og_tel,
                _og_pa,
                current_soc_pct=_og_soc,
                import_rate_p=0.0,
                export_rate_p=0.0,
                free_session_active=False,
                shadow_active=bool(get_shadow_mode_status(coordinator).get("active", False)),
            )
        return
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    now_ms = int(now.timestamp() * 1000)
    current_hour = now.hour
    today_date = now.date()
    _disp_rates_pre = _get_active_tariff_rates(coordinator)
    _disp_slot_min = _resolve_dispatch_slot_minutes(coordinator, active_rates=_disp_rates_pre)
    _disp_spd = 1440 // _disp_slot_min
    _disp_slot_ms = _disp_slot_min * 60000
    slot_idx_now = min(_disp_spd - 1, max(0, (now.hour * (60 // _disp_slot_min)) + (now.minute // _disp_slot_min)))

    controls = coordinator.controls
    adapter = get_active_inverter_adapter(coordinator)
    caps = adapter.effective_capabilities(coordinator.config)
    backend = adapter.adapter_id
    grid_sp_includes_house = caps.grid_setpoint_includes_house_load
    use_idle_buffer = caps.supports_idle_anti_import_buffer
    soc_step = caps.min_soc_step_pct

    sim_attrs = coordinator.data.get("simulator_attrs", {})
    active_rates = _get_active_tariff_rates(coordinator)
    active_strategy = str(
        sim_attrs.get("active_pairing_label")
        or (active_rates.label if active_rates else "")
        or controls.get("tariff_strategy", "Intelligent Octopus Go + Agile Outgoing")
    )

    from .plan_overrides import check_and_prune_expired_override, get_active_plan_override

    if check_and_prune_expired_override(coordinator, now=now):
        coordinator.hass.async_create_task(coordinator.storage.async_save())
        coordinator.hass.async_create_task(coordinator.async_run_tariff_simulation())
    plan_ov = get_active_plan_override(coordinator, now=now)
    coordinator.data["active_plan_override"] = plan_ov

    user_terminal_floor_pct = float(controls.get("min_target_soc", 20.0))
    if plan_ov and plan_ov.get("min_soc_floor_pct") is not None:
        user_terminal_floor_pct = max(user_terminal_floor_pct, float(plan_ov["min_soc_floor_pct"]))
    max_grid_charge_soc = float(
        controls.get("max_grid_charge_soc", DEFAULT_MAX_GRID_CHARGE_SOC)
    )
    if plan_ov and plan_ov.get("target_soc_pct") is not None:
        max_grid_charge_soc = max(max_grid_charge_soc, float(plan_ov["target_soc_pct"]))
    prev_floor_pct = float(
        coordinator.data.get("target_export_attrs", {}).get(
            "dynamic_reserve_floor_pct", user_terminal_floor_pct
        )
    )

    dispatcher_enabled = bool(controls.get("dispatcher_enable", True))
    ess_mode = str(controls.get("ess_mode", "Auto"))

    if (
        dispatcher_enabled
        and ess_mode == "Stop"
        and getattr(coordinator, "_kill_switch_parked", False)
    ):
        ess_mode = "Auto"
        controls["ess_mode"] = "Auto"

    # -------------------------------------------------------------------------
    # BRANCH 0: STOP / MASTER KILL SWITCH (ONE-SHOT RESTORE, PERSISTED ACROSS RESTARTS)
    # -------------------------------------------------------------------------
    if (not dispatcher_enabled) or ess_mode == "Stop":
        controls["dispatcher_enable"] = False
        controls["ess_mode"] = "Stop"

        baseline = coordinator.storage.get_inverter_baseline()
        restore_outcome: DispatchOutcome | None = None
        if not getattr(coordinator, "_kill_switch_parked", False) or baseline.get("restore_pending"):
            coordinator._manual_override_note = ""
            orig_soc = baseline.get("original_min_soc_pct")
            coordinator._last_restored_soc_pct = orig_soc
            _LOGGER.info(
                "GridIQ Stopped (%s): Restoring saved baseline (Min SoC=%s%%) and halting writes",
                backend,
                orig_soc if orig_soc is not None else "unchanged",
            )
            restore_outcome = await async_restore_inverter_baseline(
                coordinator,
                reason="GridIQ Stopped — Restored Original Settings",
                clear_baseline=True,
                only_modified=True,
                schedule_retry=True,
            )
            restore_ok = restore_outcome is None or restore_outcome.applied
            if restore_ok:
                coordinator._kill_switch_parked = True
                coordinator.storage.update_dispatch_state(
                    dispatcher_enable=False,
                    ess_mode="Stop",
                    kill_switch_parked=True,
                    manual_override_note="",
                )
            else:
                coordinator._kill_switch_parked = False
                coordinator.storage.update_dispatch_state(
                    dispatcher_enable=False,
                    ess_mode="Stop",
                    kill_switch_parked=False,
                    manual_override_note="",
                )
            await coordinator.storage.async_save()

        baseline = coordinator.storage.get_inverter_baseline()
        restore_pending = bool(baseline.get("restore_pending"))
        restored_soc = baseline.get("original_min_soc_pct")
        if restored_soc is None:
            restored_soc = getattr(coordinator, "_last_restored_soc_pct", None)
        active_manual_soc = (
            f"{int(round(float(restored_soc)))}%"
            if restored_soc is not None
            else str(controls.get("battery_min_soc", f"{int(DEFAULT_HARDWARE_MIN_SOC)}%"))
        )
        override_note = str(getattr(coordinator, "_manual_override_note", "") or "")
        if restore_pending:
            park_msg = (
                restore_outcome.decision_summary
                if restore_outcome is not None and restore_outcome.decision_summary
                else f"Stopped — Restore pending retry (saved Min SoC {active_manual_soc})."
            )
        else:
            park_msg = override_note or (
                f"Stopped — Inverter control halted (Min SoC {active_manual_soc}). "
                "Tap Auto to resume."
            )
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Stop",
            "active_strategy_mode": active_strategy,
            "export_mode": (
                "Stopped (Restore Pending)"
                if restore_pending
                else ("Manual Hardware Override" if override_note else "Stopped (Safe Park)")
            ),
            "grid_connection_mode": coordinator.data.get(
                "grid_switch_debug", "On-Grid (Writes Halted)"
            ),
            "dynamic_reserve_floor_pct": round(user_terminal_floor_pct, 1),
            "terminal_reserve_floor_pct": round(user_terminal_floor_pct, 1),
            "hardware_applied": not restore_pending,
            "decision_reason_code": (
                (restore_outcome.reason_code if restore_outcome is not None else "restore_pending")
                if restore_pending
                else ("manual_grid_mode_override" if override_note else "kill_switch_parked")
            ),
            "decision_summary": park_msg,
            "debug_status": park_msg,
        }
        return

    shadow_info = get_shadow_mode_status(coordinator, now=now)
    coordinator.data["shadow_mode"] = shadow_info
    if shadow_info["active"]:
        monitor = getattr(coordinator, "conflict_monitor", None)
        if monitor is not None:
            monitor.clear_adapter_expectations("inverter")
        # If transitioning from active live control into Shadow Mode, hand back the saved baseline once (retrying until verified)
        sh_base = coordinator.storage.get_inverter_baseline()
        if sh_base.get("active_control") or sh_base.get("restore_pending"):
            await async_restore_inverter_baseline(
                coordinator,
                reason="GridIQ Shadow Mode — Restored Original Inverter Settings",
                clear_baseline=True,
                only_modified=True,
                schedule_retry=True,
            )
            if monitor is not None:
                monitor.clear_adapter_expectations("inverter")
            await coordinator.storage.async_save()

    # Read normalized telemetry from active inverter & charger adapters
    inv_tel = read_inverter_telemetry(coordinator)
    charger_tel = read_charger_telemetry(coordinator)

    # -------------------------------------------------------------------------
    # SAFETY GUARD: SKIP DISPATCH WITHOUT WRITING IF BATTERY SOC IS UNAVAILABLE
    # -------------------------------------------------------------------------
    current_soc_pct: float | None = inv_tel.battery_soc_pct
    if current_soc_pct is None:
        current_soc_pct = coordinator.get_float_or_none(CONF_BATTERY_SOC)

    if current_soc_pct is None or not (0.0 <= current_soc_pct <= 100.0):
        msg = "Waiting for valid Battery SoC reading — dispatch skipped without inverter writes."
        _LOGGER.warning("GridIQ %s", msg)
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": ess_mode,
            "active_strategy_mode": active_strategy,
            "export_mode": "Paused (SoC Unavailable)",
            "grid_connection_mode": coordinator.data.get(
                "grid_switch_debug", "Unchanged"
            ),
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(user_terminal_floor_pct, 1),
            "hardware_applied": False,
            "decision_reason_code": "battery_soc_unavailable",
            "decision_summary": msg,
            "debug_status": msg,
        }
        return

    state_changed = False
    if not shadow_info["active"]:
        _cancel_inverter_restore_retry(coordinator)
        if coordinator.storage.get_inverter_baseline().get("restore_pending"):
            _, _, rec_ch = reconcile_inverter_baseline(
                coordinator, only_modified=True, clear_resolved=True
            )
            coordinator.storage.get_inverter_baseline()["restore_pending"] = False
            state_changed = True or rec_ch
    if coordinator._kill_switch_parked or coordinator._manual_override_note:
        coordinator._kill_switch_parked = False
        coordinator._manual_override_note = ""
        coordinator.storage.update_dispatch_state(
            dispatcher_enable=True,
            ess_mode=ess_mode,
            kill_switch_parked=False,
            manual_override_note="",
        )
        state_changed = True
    elif not coordinator.storage.get_dispatch_state().get("persisted"):
        coordinator.storage.update_dispatch_state(
            dispatcher_enable=True,
            ess_mode=ess_mode,
            kill_switch_parked=False,
            manual_override_note="",
        )
        state_changed = True

    # Capture fresh original inverter reserve / power limits / work mode before first write (skipped in Shadow Mode)
    if shadow_info["active"]:
        baseline = coordinator.storage.get_inverter_baseline()
        baseline_changed = False
    else:
        baseline, baseline_changed = capture_inverter_baseline(coordinator)
        if not baseline.get("active_control"):
            baseline["active_control"] = True
            baseline_changed = True

    if baseline_changed or state_changed:
        await coordinator.storage.async_save()

    hw_min_soc_pct, terminal_floor_pct = _resolve_effective_hw_min_soc(
        coordinator, user_terminal_floor_pct
    )
    restore_kw = _get_restore_kwargs(coordinator)

    battery_size_kwh, inverter_eff, battery_dc_rte = get_effective_split_efficiencies(
        coordinator
    )
    eta_ac_to_dc = inverter_eff * math.sqrt(max(0.50, min(1.0, battery_dc_rte)))
    battery_efficiency = eta_ac_to_dc
    max_charge_rate_kw = float(controls.get("max_charge_rate", 20.0))
    max_export_rate_kw = max(
        0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    )
    charge_only_mode = bool(getattr(coordinator, "is_charge_only_mode", False))
    if charge_only_mode or (plan_ov and plan_ov.get("block_export")):
        max_export_rate_kw = 0.0
    batt_temp_c, batt_temp_measured = get_battery_temp_c(coordinator)
    preheat_info = await async_manage_battery_preheat(
        coordinator,
        now,
        batt_temp_c=batt_temp_c,
        batt_temp_measured=batt_temp_measured,
        supports_battery_preheat=bool(caps.supports_battery_preheat),
        shadow_active=bool(shadow_info["active"]),
        charge_only_mode=charge_only_mode,
    )
    charge_grid_6x7, discharge_grid_6x7, _, _, _, _ = build_effective_rate_grid(
        coordinator
    )
    eff_max_chg_kw_now = interpolate_grid_kw(
        charge_grid_6x7, current_soc_pct, batt_temp_c, max_charge_rate_kw
    )
    eff_max_exp_kw_now = interpolate_grid_kw(
        discharge_grid_6x7, current_soc_pct, batt_temp_c, max_export_rate_kw
    )

    if current_soc_pct >= 99.5:
        coordinator.storage.data["last_full_soc_ts"] = now.isoformat()

    current_soc_kwh = (current_soc_pct / 100.0) * battery_size_kwh
    terminal_floor_kwh = (terminal_floor_pct / 100.0) * battery_size_kwh
    offpeak_charge_mode = resolve_offpeak_charge_mode(controls)
    gentle_offpeak_enabled = offpeak_charge_mode == "gentle"
    enable_hp_quarantine = coordinator.heat_pump_enabled and bool(
        controls.get("hp_quarantine", True)
    )

    ev_power_kw = max(
        0.0,
        charger_tel.power_kw
        if charger_tel.power_kw > 0.01
        else coordinator.get_power_kw(CONF_EV_POWER, 0.0),
    )
    handshake_active_now = is_ev_handshake_active(coordinator)
    ev_grid_funded_ac_out = bool(coordinator.data.get("ev_grid_funded_ac_out", False))

    from .capacity_tariff import update_capacity_peak_tracker

    total_grid_imp_now_kw = (
        sum(max(0.0, float(v)) for v in inv_tel.grid_phases_kw.values())
        if inv_tel.grid_phases_kw
        else max(0.0, float(inv_tel.grid_power_kw))
    )
    cap_snap = update_capacity_peak_tracker(
        coordinator, total_grid_import_kw=total_grid_imp_now_kw, now=now
    )
    coordinator.data["capacity_tariff"] = cap_snap

    max_phase_kw, phase_loads = coordinator.get_max_phase_kw()
    pa_state = evaluate_phase_assist(
        coordinator,
        inv_tel,
        caps=caps,
        current_soc_pct=current_soc_pct,
        hw_min_soc_pct=hw_min_soc_pct,
        ev_power_kw=ev_power_kw,
        ev_phase_map=charger_tel.phase_powers_kw,
        max_charge_rate_kw=eff_max_chg_kw_now,
        capacity_snapshot=cap_snap,
    )
    if not shadow_info["active"]:
        await async_evaluate_tier4_alert(coordinator, pa_state, now=now)
    # Opt-In Transition-Only Zero-Export PV Curtailment (evaluated before Smart Loads & Spill Guard)
    curtail_threshold_p = float(
        coordinator.config.get(
            CONF_NEG_EXPORT_CURTAIL_THRESHOLD_P,
            DEFAULT_NEG_EXPORT_CURTAIL_THRESHOLD_P,
        )
    )
    _live_imp_p = float(coordinator.data.get("active_import_rate_gbp") or 0.0) * 100.0
    _live_exp_p = float(
        coordinator.data.get("active_export_rate_gbp")
        if coordinator.data.get("active_export_rate_gbp") is not None
        else controls.get("flat_export_price", 0.12)
    ) * 100.0
    pv_curtail_info = await async_manage_pv_curtailment(
        coordinator,
        export_rate_p=_live_exp_p,
        curtail_threshold_p=curtail_threshold_p,
        supports_pv_curtailment=bool(caps.supports_pv_curtailment),
        shadow_active=bool(shadow_info["active"]),
        dispatcher_enabled=bool(controls.get("dispatcher_enable", True)),
        ess_mode=ess_mode,
    )

    # PhaseAssist Tier 1.5 — Smart Sheddable & Taper/RTE-Aware Dump Loads
    if coordinator.smart_loads_enabled:
        from .smart_loads import async_evaluate_smart_loads

        _free_up = get_active_power_up_event(coordinator, now=now) is not None or (
            bool(coordinator.get_entity_id(CONF_FREE_ENERGY_CALENDAR))
            and coordinator.get_str(CONF_FREE_ENERGY_CALENDAR, "").lower() == "on"
        )
        _neg_overflow_kwh = 0.0
        _exp_surplus_kw = 0.0
        if _live_exp_p < curtail_threshold_p or pv_curtail_info["active"]:
            _lm_sl = compute_load_model(coordinator, now=now)
            _dc_sl: dict[datetime.date, str] = {}
            _pv_t_sl = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
            _pv_n_sl = extract_solcast_hourly(coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True)
            if sum(_pv_n_sl) == 0.0:
                _pv_n_sl = list(_pv_t_sl)
            _hp_sl: dict[tuple[datetime.date, int], float] = {}
            if enable_hp_quarantine:
                for _r in coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", []):
                    _dt_r = parse_local_naive(_r.get("datetime"))
                    if _dt_r:
                        _hp_sl[(_dt_r.date(), _dt_r.hour)] = float(_r.get("elec_demand_kwh", 0.0))
            _rates_sl = coordinator.data.get("active_tariff_rates")
            _slot_sl = slot_idx_now
            _neg_overflow_kwh, _exp_surplus_kw = _estimate_neg_export_window_overflow_kwh(
                now=now,
                slot_idx_now=_slot_sl,
                active_rates=_rates_sl,
                curtail_threshold_p=curtail_threshold_p,
                pv_today=_pv_t_sl,
                pv_tomorrow=_pv_n_sl,
                load_model=_lm_sl,
                hass=coordinator.hass,
                day_type_cache=_dc_sl,
                hp_hourly_load=_hp_sl,
                enable_hp_quarantine=enable_hp_quarantine,
                current_soc_pct=current_soc_pct,
                battery_size_kwh=battery_size_kwh,
                charge_grid_6x7=charge_grid_6x7,
                batt_temp_c=batt_temp_c,
                max_charge_rate_kw=max_charge_rate_kw,
                charge_1way_eff=math.sqrt(max(0.50, min(1.0, battery_dc_rte))),
            )
        await async_evaluate_smart_loads(
            coordinator,
            inv_tel,
            pa_state,
            current_soc_pct=current_soc_pct,
            import_rate_p=_live_imp_p,
            export_rate_p=_live_exp_p,
            free_energy_active=_free_up,
            curtail_threshold_p=curtail_threshold_p,
            pv_curtailment_active=bool(pv_curtail_info["active"]),
            neg_export_forecast_overflow_kwh=_neg_overflow_kwh,
            expected_solar_surplus_kw=_exp_surplus_kw,
            shadow_active=bool(shadow_info["active"]),
            dispatcher_enabled=bool(controls.get("dispatcher_enable", True)),
        )
    if coordinator.heat_pump_enabled:
        from .dhw_engine import async_evaluate_cheap_slot_dhw_and_immersion
        _disp_free_cap = float(controls.get("free_energy_cap", 0.0) or 0.0)
        _disp_free_used = float((coordinator.data.get("dispatcher_attrs") or {}).get("free_energy_session_used_kwh", 0.0) or 0.0)
        await async_evaluate_cheap_slot_dhw_and_immersion(
            coordinator,
            now=now,
            import_rate_p=_live_imp_p,
            free_energy_active=_free_up,
            smart_slot_active=bool(coordinator.data.get("smart_slot_active", False)),
            free_cap_kwh=_disp_free_cap,
            free_used_kwh=_disp_free_used,
            shadow_active=bool(shadow_info["active"]),
            grid_outage_active=bool((coordinator.data.get("grid_outage") or {}).get("active", False)),
        )
    if coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY):
        from .dhw_engine import async_evaluate_diverter_export_guard
        _off_p_div = float(controls.get("offpeak_buy_price", 0.066))
        if _off_p_div <= 1.0:
            _off_p_div *= 100.0
        _force_exp_div = bool(
            str((coordinator.data.get("dispatcher_attrs") or {}).get("mode", "")).lower() in ("force_export", "export")
            or float(inv_tel.grid_power_kw or 0.0) <= -0.15
        )
        await async_evaluate_diverter_export_guard(
            coordinator,
            export_rate_p=_live_exp_p,
            offpeak_buy_rate_p=_off_p_div,
            grid_power_kw=float(inv_tel.grid_power_kw or 0.0),
            force_export_active=_force_exp_div,
            pv_curtailment_active=bool(pv_curtail_info["active"]),
            shadow_active=bool(shadow_info["active"]),
        )
    pa_state.islanded_ev_interlock_active = bool(getattr(coordinator, "_islanded_ev_reconnect_requested", False))
    coordinator.data["phase_assist_status"] = pa_state.status
    coordinator.data["phase_assist_attrs"] = pa_state.to_attrs()
    is_offgrid_overloaded = pa_state.is_offgrid_overloaded
    pa_non_batt_total_kw = max(0.0, sum(pa_state.grid_phases_kw.values()) - pa_state.batt_grid_ac_kw)
    is_ev_actively_charging = bool(
        ev_power_kw >= EV_EXPORT_FREEZE_THRESHOLD_KW
        and not (handshake_active_now and (not is_offgrid_overloaded) and ev_power_kw <= 4.8)
    )

    # -------------------------------------------------------------------------
    # BRANCH 0A: AUTOMATIC UTILITY GRID OUTAGE PROTECTION (BACKUP SAFE MODE)
    # -------------------------------------------------------------------------
    from .grid_outage import evaluate_grid_outage, get_grid_outage_payload

    outage_active_now, _outage_tr, outage_dirty = evaluate_grid_outage(coordinator)
    if outage_dirty:
        await coordinator.storage.async_save()
    outage_payload = get_grid_outage_payload(coordinator)
    if outage_active_now:
        act_o = outage_payload.get("active_outage") or {}
        dur_lbl = str(act_o.get("duration_label") or "0s")
        trig_lbl = str(act_o.get("trigger_state") or "Utility grid lost")
        summary = (
            f"Grid Power Outage Active ({dur_lbl}) — {trig_lbl}. "
            "Holding clean Self-Use for uninterrupted home backup & full solar recharge."
        )
        outcome = await _dispatch_inverter_intent(
            coordinator,
            InverterIntent(
                intent=InverterIntentType.SELF_USE,
                target_power_kw=None,
                target_soc_pct=hw_min_soc_pct,
                reason=summary,
                **restore_kw,
            ),
            signed_export_kw=0.0,
            min_soc_pct=hw_min_soc_pct,
        )
        attrs = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": ess_mode,
            "active_strategy_mode": active_strategy,
            "export_mode": "Grid Outage Protection",
            "grid_connection_mode": "Grid Lost (Backup)",
            "max_phase_load_kw": round(max_phase_kw, 2),
            "phase_loads_kw": phase_loads,
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "debug_status": summary,
            "grid_outage_active": True,
            "grid_outage": outage_payload,
        }
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary
        )
        return

    # -------------------------------------------------------------------------
    # BRANCH 0B: MANUAL FORCE CHARGE / FORCE EXPORT OVERRIDES
    # -------------------------------------------------------------------------
    if ess_mode == "Force Charge":
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, "Manual Override: Force Charge"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for Manual Force Charge."
            if not grid_relay_ok
            else ""
        )

        pa_allow_m, pa_cmd_m, pa_throt_m = apply_phase_assist_to_charge_kw(
            pa_state,
            desired_batt_ac_kw=eff_max_chg_kw_now,
            non_batt_total_kw=pa_non_batt_total_kw,
            caps=caps,
        )
        if not pa_allow_m:
            pa_intent_t = InverterIntentType.SELF_USE if pa_state.tier3_peak_shave_active else InverterIntentType.HOLD_BATTERY
            pa_soc_t = hw_min_soc_pct if pa_state.tier3_peak_shave_active else min(100.0, max(hw_min_soc_pct, current_soc_pct))
            summary = f"On-Grid, manual Force Charge paused by PhaseAssist — {pa_state.reason}"
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=pa_intent_t,
                    target_power_kw=None,
                    target_soc_pct=pa_soc_t,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=pa_soc_t,
            )
            export_mode_lbl = "PhaseAssist Peak Shaving" if pa_state.tier3_peak_shave_active else "Manual Charge Paused (PhaseAssist)"
        elif current_soc_pct >= 99.5:
            summary = "On-Grid, manual Force Charge active — battery full (100%). Tap Auto to resume."
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.HOLD_BATTERY,
                    target_power_kw=None,
                    target_soc_pct=100.0,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=100.0,
            )
            export_mode_lbl = "Manual Force Charge (Full)"
        else:
            summary = (
                f"On-Grid, manual Force Charge throttled to {pa_state.max_allowed_batt_charge_kw:.1f} kW by PhaseAssist (SoC {current_soc_pct:.1f}%)."
                if pa_throt_m and pa_cmd_m is not None
                else f"On-Grid, manual Force Charge to 100% (SoC {current_soc_pct:.1f}%). Tap Auto to resume schedule."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=pa_cmd_m,
                    target_soc_pct=100.0,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=-(pa_cmd_m or 0.0),
                min_soc_pct=100.0,
            )
            export_mode_lbl = "Manual Charge (PhaseAssist)" if pa_throt_m else "Manual Force Charge"

        attrs = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Force Charge",
            "active_strategy_mode": active_strategy,
            "export_mode": export_mode_lbl,
            "grid_connection_mode": "On-Grid",
            "max_phase_load_kw": round(max_phase_kw, 2),
            "phase_loads_kw": phase_loads,
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "debug_status": "Manual Override: Force Charge",
        }
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    if ess_mode == "Force Export":
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, "Manual Override: Force Export"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for Manual Force Export."
            if not grid_relay_ok
            else ""
        )

        if current_soc_pct <= hw_min_soc_pct:
            manual_exp_kw = 0.0
            summary = (
                f"On-Grid, manual Force Export paused — battery at minimum reserve floor "
                f"({current_soc_pct:.1f}% ≤ {hw_min_soc_pct:.0f}%). Tap Auto to resume."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=hw_min_soc_pct,
            )
            export_mode_lbl = "Manual Export Paused (Min SoC)"
        elif is_ev_actively_charging:
            manual_exp_kw = 0.0
            summary = (
                f"On-Grid, manual Force Export paused while EV is actively charging ({ev_power_kw:.1f} kW)."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=hw_min_soc_pct,
            )
            export_mode_lbl = "Manual Export Paused (EV Active)"
        elif max_export_rate_kw <= 0.0:
            manual_exp_kw = 0.0
            summary = (
                "On-Grid, manual Force Export blocked — Max Battery Export Rate is set to 0.0 kW."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=hw_min_soc_pct,
            )
            export_mode_lbl = "Manual Export Blocked (0 kW Limit)"
        else:
            manual_exp_kw = round(max_export_rate_kw, 2)
            summary = (
                f"On-Grid, manual Force Export at {manual_exp_kw:.1f} kW "
                f"(SoC {current_soc_pct:.1f}% → {hw_min_soc_pct:.0f}% floor). Tap Auto to resume."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_EXPORT,
                    target_power_kw=manual_exp_kw,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=manual_exp_kw,
                min_soc_pct=hw_min_soc_pct,
            )
            export_mode_lbl = "Manual Force Export"

        attrs = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Force Export",
            "active_strategy_mode": active_strategy,
            "export_mode": export_mode_lbl,
            "grid_connection_mode": "On-Grid",
            "max_phase_load_kw": round(max_phase_kw, 2),
            "phase_loads_kw": phase_loads,
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "ev_export_freeze_active": is_ev_actively_charging,
            "debug_status": "Manual Override: Force Export",
        }
        coordinator.data["target_export_kw"] = manual_exp_kw
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid and manual_exp_kw > 0.1:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # -------------------------------------------------------------------------
    # BRANCH 0C: ACTIVE TIMED PLAN OVERRIDE (STORM PREP / TIMED BOOST)
    # -------------------------------------------------------------------------
    if ess_mode == "Auto" and plan_ov and plan_ov.get("action") in ("charge", "export"):
        ov_act = str(plan_ov.get("action"))
        ov_lbl = str(plan_ov.get("label") or plan_ov.get("preset"))
        ov_ends = str(plan_ov.get("ends_label") or "")

        if ov_act == "charge":
            ov_target_soc = float(plan_ov.get("target_soc_pct") or 100.0)
            ov_floor_soc = max(
                hw_min_soc_pct,
                float(plan_ov.get("min_soc_floor_pct") or hw_min_soc_pct),
            )
            if current_soc_pct < ov_target_soc - 0.5:
                grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
                    coordinator, GRID_MODE_ON_GRID, f"Timed Override: {ov_lbl}"
                )
                grid_relay_err = (
                    f"Holding 0 W — failed reconnecting grid relay for {ov_lbl}."
                    if not grid_relay_ok
                    else ""
                )
                pa_allow_ov, pa_cmd_ov, pa_throt_ov = apply_phase_assist_to_charge_kw(
                    pa_state,
                    desired_batt_ac_kw=eff_max_chg_kw_now,
                    non_batt_total_kw=pa_non_batt_total_kw,
                    caps=caps,
                )
                if not pa_allow_ov:
                    ov_int = InverterIntentType.SELF_USE if pa_state.tier3_peak_shave_active else InverterIntentType.HOLD_BATTERY
                    hold_soc = hw_min_soc_pct if pa_state.tier3_peak_shave_active else min(100.0, max(ov_floor_soc, current_soc_pct))
                    summary = f"On-Grid, {ov_lbl} paused by PhaseAssist — {pa_state.reason} (until {ov_ends})."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=ov_int,
                            target_power_kw=None,
                            target_soc_pct=hold_soc,
                            reason=summary,
                            **_get_restore_kwargs(coordinator),
                        ),
                        signed_export_kw=0.0,
                        min_soc_pct=hold_soc,
                    )
                    ov_signed_kw = 0.0
                else:
                    chg_kw = pa_cmd_ov if (pa_throt_ov and pa_cmd_ov is not None) else max(0.0, eff_max_chg_kw_now)
                    ov_signed_kw = -round(chg_kw, 2)
                    pa_note = " (PhaseAssist throttled)" if pa_throt_ov else ""
                    summary = (
                        f"On-Grid, {ov_lbl} charging at {chg_kw:.1f} kW{pa_note} toward "
                        f"{ov_target_soc:.0f}% SoC (currently {current_soc_pct:.1f}%, until {ov_ends})."
                    )
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=chg_kw,
                            target_soc_pct=ov_target_soc,
                            reason=summary,
                            **_get_restore_kwargs(coordinator),
                        ),
                        signed_export_kw=ov_signed_kw,
                        min_soc_pct=ov_target_soc,
                    )
                attrs = {
                    "last_calculated": str(now),
                    "inverter_backend": backend,
                    "inverter_capabilities": caps.to_dict(),
                    "ess_mode": "Auto",
                    "active_strategy_mode": active_strategy,
                    "export_mode": f"Timed Override: {ov_lbl}",
                    "grid_connection_mode": "On-Grid",
                    "max_phase_load_kw": round(max_phase_kw, 2),
                    "phase_loads_kw": phase_loads,
                    "dynamic_reserve_floor_pct": round(ov_floor_soc, 1),
                    "terminal_reserve_floor_pct": round(ov_floor_soc, 1),
                    "hardware_min_soc_floor_pct": round(ov_floor_soc, 1),
                    "max_export_rate_kw": 0.0,
                    "active_plan_override": plan_ov,
                    "debug_status": f"{ov_lbl} (Charging → {ov_target_soc:.0f}%)",
                }
                coordinator.data["target_export_kw"] = ov_signed_kw
                coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
                    attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
                )
                if from_offgrid:
                    coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
                return

        elif ov_act == "export" and not is_ev_actively_charging and eff_max_exp_kw_now > 0.05:
            ov_floor_soc = max(
                hw_min_soc_pct,
                float(plan_ov.get("min_soc_floor_pct") or hw_min_soc_pct),
            )
            if current_soc_pct > ov_floor_soc + 0.5:
                grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
                    coordinator, GRID_MODE_ON_GRID, f"Timed Override: {ov_lbl}"
                )
                grid_relay_err = (
                    f"Holding 0 W — failed reconnecting grid relay for {ov_lbl}."
                    if not grid_relay_ok
                    else ""
                )
                exp_kw = round(eff_max_exp_kw_now, 2)
                summary = (
                    f"On-Grid, {ov_lbl} exporting {exp_kw:.1f} kW down to "
                    f"{ov_floor_soc:.0f}% reserve (currently {current_soc_pct:.1f}%, until {ov_ends})."
                )
                outcome = await _dispatch_inverter_intent(
                    coordinator,
                    InverterIntent(
                        intent=InverterIntentType.FORCE_EXPORT,
                        target_power_kw=exp_kw,
                        target_soc_pct=ov_floor_soc,
                        reason=summary,
                        **_get_restore_kwargs(coordinator),
                    ),
                    signed_export_kw=exp_kw,
                    min_soc_pct=ov_floor_soc,
                )
                attrs = {
                    "last_calculated": str(now),
                    "inverter_backend": backend,
                    "inverter_capabilities": caps.to_dict(),
                    "ess_mode": "Auto",
                    "active_strategy_mode": active_strategy,
                    "export_mode": f"Timed Override: {ov_lbl}",
                    "grid_connection_mode": "On-Grid",
                    "max_phase_load_kw": round(max_phase_kw, 2),
                    "phase_loads_kw": phase_loads,
                    "dynamic_reserve_floor_pct": round(ov_floor_soc, 1),
                    "terminal_reserve_floor_pct": round(ov_floor_soc, 1),
                    "hardware_min_soc_floor_pct": round(ov_floor_soc, 1),
                    "max_export_rate_kw": round(max_export_rate_kw, 2),
                    "active_plan_override": plan_ov,
                    "debug_status": f"{ov_lbl} (Exporting → {ov_floor_soc:.0f}%)",
                }
                coordinator.data["target_export_kw"] = exp_kw
                coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
                    attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
                )
                if from_offgrid:
                    coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
                return

    off_grid_idle_enabled = bool(
        caps.supports_island_mode and controls.get("off_grid_idle_enable", False)
    )

    if active_rates is not None and active_rates.import_p and active_rates.export_p:
        buy_price_p = min(active_rates.import_p[:_disp_spd])
        sell_price_p = max(active_rates.export_p[:_disp_spd])
    else:
        buy_price = float(controls.get("offpeak_buy_price", 0.066))
        sell_price = float(controls.get("flat_export_price", 0.12))
        buy_price_p = buy_price * 100.0 if buy_price < 1.0 else buy_price
        sell_price_p = sell_price * 100.0 if sell_price < 1.0 else sell_price

    idle_buffer_w = float(controls.get("idle_export_buffer", 100.0))
    idle_buffer_kw = idle_buffer_w / 1000.0

    # Extract active DP schedules (used across every tariff pairing)
    export_schedule, charge_schedule, planned_soc_trajectory, plan_today, plan_tomorrow = (
        _get_active_sim_schedules(sim_attrs)
    )
    has_dp_plan = bool(export_schedule) and not bool(
        sim_attrs.get("test_override_active", False)
    )

    # Locate current 30-min slot inside DP charge schedule & agenda rows
    dp_chg_kw = 0.0
    dp_chg_idx: int | None = None
    dp_slot_row: dict[str, Any] | None = None
    if has_dp_plan:
        for idx, pt in enumerate(charge_schedule):
            st_ms = pt[0]
            _c_slot_ms = _infer_schedule_slot_ms(charge_schedule, _disp_slot_ms)
            if st_ms <= now_ms < st_ms + _c_slot_ms:
                dp_chg_kw = max(0.0, float(pt[1]))
                dp_chg_idx = idx
                if idx < len(plan_today):
                    dp_slot_row = plan_today[idx]
                elif (idx - len(plan_today)) < len(plan_tomorrow):
                    dp_slot_row = plan_tomorrow[idx - len(plan_today)]
                break

    # -------------------------------------------------------------------------
    # BRANCH 0C: AXLE VPP EVENTS-ONLY YIELD GUARD (ZERO INVERTER WRITES)
    # -------------------------------------------------------------------------
    vpp_yield_ev = get_active_vpp_yield_event(coordinator, now=now)
    if vpp_yield_ev is not None:
        coordinator.storage.mark_flex_event_day(now.strftime("%Y-%m-%d"))
        resume_at = (vpp_yield_ev.end + datetime.timedelta(minutes=VPP_YIELD_POST_BUFFER_MIN)).strftime("%H:%M")
        summary = (
            f"Yielding inverter control to {vpp_yield_ev.label} "
            f"({vpp_yield_ev.start.strftime('%H:%M')}–{vpp_yield_ev.end.strftime('%H:%M')}) — "
            f"writes paused & conflict alerts muted until {resume_at}."
        )
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Auto",
            "active_strategy_mode": active_strategy,
            "export_mode": "VPP Yield (Events Only)",
            "grid_connection_mode": "Yielding to VPP",
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "hardware_applied": True,
            "decision_reason_code": "vpp_yield_paused",
            "decision_summary": summary,
            "debug_status": summary,
        }
        return

    # -------------------------------------------------------------------------
    # BRANCH 1: FORCE CHARGE & SMART-SLOT GUARDRAILS (ALWAYS ON-GRID)
    # -------------------------------------------------------------------------
    sessions = extract_free_energy_sessions(coordinator)
    is_in_free_window = False
    is_pre_free_window = False
    free_start_dt = None
    free_end_dt = None

    active_flex_up = get_active_power_up_event(coordinator, now=now)
    if active_flex_up is not None:
        coordinator.storage.mark_flex_event_day(now.strftime("%Y-%m-%d"))
        is_in_free_window = True
        free_start_dt = active_flex_up.start
        free_end_dt = active_flex_up.end
    else:
        for st_dt, et_dt in sessions:
            if st_dt.date() == today_date and et_dt > now:
                if st_dt <= now < et_dt:
                    is_in_free_window = True
                    free_start_dt = st_dt
                    free_end_dt = et_dt
                    break
                if now < st_dt and (free_start_dt is None or st_dt < free_start_dt):
                    is_pre_free_window = True
                    free_start_dt = st_dt
                    free_end_dt = et_dt

    is_native_offpeak, active_offpeak_span, next_native_offpeak = _get_tariff_offpeak_span(
        coordinator, now
    )
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_scheduled_offpeak = is_native_offpeak or coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_scheduled_offpeak = is_native_offpeak

    smart_slot_whole_house = bool(
        coordinator.config.get(
            CONF_SMART_SLOT_WHOLE_HOUSE, DEFAULT_SMART_SLOT_WHOLE_HOUSE
        )
    )
    has_smart_slot_sensor = bool(coordinator.get_entity_id(CONF_SMART_SLOT_SENSOR))
    supplier_slot_sensor_on = is_supplier_smart_slot_sensor_on(coordinator, now)
    # When a dedicated supplier slot sensor is configured, trust its live state directly
    # so a stale cached EV flag can never keep charging the battery after the slot ends.
    smart_slot_active = (
        bool(supplier_slot_sensor_on)
        if has_smart_slot_sensor
        else bool(coordinator.data.get("smart_slot_active", False))
    )
    margin_pct = float(controls.get("arbitrage_margin", 10.0))
    margin_multiplier = 1.0 + (margin_pct / 100.0)
    arbitrage_profitable = sell_price_p > (buy_price_p * margin_multiplier)

    ev_status_attrs = coordinator.data.get("ev_status_attrs")
    smart_cap_reached_now = bool(
        isinstance(ev_status_attrs, dict) and ev_status_attrs.get("smart_slot_cap_reached", False)
    )
    ss_ver = evaluate_smart_slot_verification(
        coordinator,
        now,
        ev_power_kw=ev_power_kw,
        smart_slot_active=smart_slot_active,
        is_scheduled_offpeak=is_scheduled_offpeak,
        handshake_active=is_ev_handshake_active(coordinator),
        smart_cap_reached=smart_cap_reached_now,
    )
    if ss_ver["status"] == "confirming" and ss_ver["confirm_seconds_remaining"] > 0:
        _schedule_smart_slot_verify_timer(
            coordinator, ss_ver["confirm_seconds_remaining"] + 1.0
        )
    else:
        _cancel_smart_slot_verify_timer(coordinator)

    if smart_slot_active and (not is_scheduled_offpeak) and smart_slot_whole_house and (
        ss_ver["status_changed"] or ss_ver["boundary_reset"]
    ):
        tl_title_map = {
            "verified": f"Smart Slot Verified ({ss_ver['slot_window']})",
            "confirming": f"Smart Slot Confirming EV Draw ({ss_ver['slot_window']})",
            "waiting": f"Smart Slot Waiting On-Grid ({ss_ver['slot_window']})",
            "cap_reached": f"Smart Slot Allowance Cap Reached ({ss_ver['slot_window']})",
            "trusted": f"Smart Slot Active ({ss_ver['slot_window']})",
        }
        tl_sev_map = {
            "verified": "ok",
            "confirming": "info",
            "waiting": "warn",
            "cap_reached": "warn",
            "trusted": "info",
        }
        record_decision_event(
            coordinator,
            category="inverter",
            title=tl_title_map.get(ss_ver["status"], "Supplier Smart Slot Update"),
            detail=ss_ver["reason"],
            severity=tl_sev_map.get(ss_ver["status"], "info"),
            dedupe_key="smart_slot_verify",
            signature=f"{ss_ver['slot_id']}|{ss_ver['status']}",
            telemetry={
                "slot_window": ss_ver["slot_window"],
                "ev_power_kw": ss_ver["ev_power_kw"],
                "verified_until": ss_ver["verified_until"],
            },
        )

    is_smart_slot_charge = bool(
        (not is_scheduled_offpeak)
        and smart_slot_active
        and smart_slot_whole_house
        and arbitrage_profitable
        and ss_ver["can_charge_battery"]
    )
    is_smart_slot_waiting_verify = bool(
        (not is_scheduled_offpeak)
        and smart_slot_active
        and smart_slot_whole_house
        and (not ss_ver["can_charge_battery"])
    )
    is_smart_slot_ev_hold = bool(
        (not is_scheduled_offpeak)
        and smart_slot_active
        and smart_slot_whole_house
        and ss_ver["can_charge_battery"]
        and (not arbitrage_profitable)
        and (is_ev_actively_charging or ev_grid_funded_ac_out)
    )

    # 1A: Calendar Free Energy / Octopus Power Up / Weekend Happy Hour Window
    if is_in_free_window and free_start_dt and free_end_dt:
        raw_cap_kwh = float(controls.get("free_energy_cap", 0.0))
        free_cap_kwh = resolve_session_import_cap_kwh(active_flex_up, raw_cap_kwh)
        free_session_label = (
            active_flex_up.label if active_flex_up is not None and active_flex_up.label else "Free Energy"
        )
        session_used_kwh = coordinator.get_free_energy_session_import_kwh(free_start_dt)
        free_end_lbl = free_end_dt.strftime("%H:%M")
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, "Force Charge: Free Energy Window"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for Free Energy."
            if not grid_relay_ok
            else ""
        )

        if free_cap_kwh > 0.0 and session_used_kwh >= free_cap_kwh:
            summary = (
                f"On-Grid, {free_session_label} cap reached ({session_used_kwh:.1f}/{free_cap_kwh:.1f} kWh — charging stopped)."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=hw_min_soc_pct,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Free Energy Cap Reached",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "free_energy_import_cap_kwh": free_cap_kwh,
                "free_energy_session_used_kwh": session_used_kwh,
            }
        elif free_cap_kwh > 0.0:
            rem_cap_kwh = max(0.0, (free_cap_kwh * FREE_ENERGY_SAFETY_MARGIN) - session_used_kwh)
            rem_hrs = max(0.0833, (free_end_dt - now).total_seconds() / 3600.0)
            target_import_kw = round(
                min(MAX_CAPPED_IMPORT_KW, rem_cap_kwh / rem_hrs),
                2,
            )
            summary = (
                f"On-Grid, {free_session_label} capped import at {target_import_kw:.2f} kW until {free_end_lbl} "
                f"({session_used_kwh:.1f}/{free_cap_kwh:.1f} kWh used)."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=target_import_kw,
                    target_soc_pct=hw_min_soc_pct if grid_sp_includes_house else 100.0,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=-target_import_kw,
                min_soc_pct=hw_min_soc_pct,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Capped Free Energy Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "free_energy_import_cap_kwh": free_cap_kwh,
                "free_energy_session_used_kwh": session_used_kwh,
                "target_import_kw": target_import_kw,
            }
        else:
            uncapped_tag = (
                " — uncapped"
                if (active_flex_up is not None and not active_flex_up.import_cap_applies)
                else ""
            )
            summary = f"On-Grid, forced charging to 100% until {free_end_lbl} ({free_session_label}{uncapped_tag})."
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=None,
                    target_soc_pct=100.0,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=100.0,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Force Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }

        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1A-Export: Active Grid Flexibility Power Down / Axle Self-Dispatch Export Window
    active_flex_down = get_active_power_down_event(coordinator, now=now)
    if active_flex_down is not None:
        coordinator.storage.mark_flex_event_day(now.strftime("%Y-%m-%d"))
    if active_flex_down is not None and not is_ev_actively_charging and not pa_state.tier3_peak_shave_active:
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, f"Flexibility Export: {active_flex_down.label}"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for {active_flex_down.label}."
            if not grid_relay_ok
            else ""
        )
        flex_end_lbl = active_flex_down.end.strftime("%H:%M")
        if current_soc_pct <= hw_min_soc_pct:
            flex_exp_kw = 0.0
            summary = (
                f"On-Grid, {active_flex_down.label} active until {flex_end_lbl} — "
                f"battery at hardware reserve ({current_soc_pct:.1f}% ≤ {hw_min_soc_pct:.0f}%)."
            )
            intent = InverterIntent(
                intent=InverterIntentType.SELF_USE,
                target_power_kw=None,
                target_soc_pct=hw_min_soc_pct,
                reason=summary,
                **restore_kw,
            )
            export_mode_lbl = "Flexibility Export (At Floor)"
        else:
            flex_exp_kw = round(min(max_export_rate_kw, eff_max_exp_kw_now), 2)
            summary = (
                f"On-Grid, {active_flex_down.label} (+{active_flex_down.reward_p_per_kwh:.0f}p/kWh) — "
                f"exporting {flex_exp_kw:.1f} kW until {flex_end_lbl} (floor {hw_min_soc_pct:.0f}%)."
            )
            intent = InverterIntent(
                intent=InverterIntentType.FORCE_EXPORT,
                target_power_kw=flex_exp_kw,
                target_soc_pct=hw_min_soc_pct,
                reason=summary,
                **restore_kw,
            )
            export_mode_lbl = "Flexibility Export"
        outcome = await _dispatch_inverter_intent(
            coordinator,
            intent,
            signed_export_kw=flex_exp_kw,
            min_soc_pct=hw_min_soc_pct,
        )
        attrs = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Auto",
            "debug_status": summary,
            "active_strategy_mode": active_strategy,
            "export_mode": export_mode_lbl,
            "grid_connection_mode": "On-Grid",
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "flex_event_label": active_flex_down.label,
            "flex_bonus_p_per_kwh": active_flex_down.reward_p_per_kwh,
        }
        coordinator.data["target_export_kw"] = flex_exp_kw
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1B: Scheduled Off-Peak Window (Gentle Spread / Just-In-Time Late Start / Full Rate)
    all_plan_rows = [*plan_today, *plan_tomorrow] if has_dp_plan else []
    dp_in_offpeak_hold = bool(dp_slot_row and dp_slot_row.get("offpeak_hold"))
    dp_block_has_charge = (
        (not has_dp_plan)
        or (dp_chg_kw >= 0.5)
        or dp_in_offpeak_hold
        or (offpeak_charge_mode == "jit" and _dp_offpeak_block_has_charge(all_plan_rows, dp_chg_idx))
    )
    dp_wants_offpeak_charge = (not has_dp_plan) or (dp_chg_kw >= 0.5) or dp_in_offpeak_hold
    if is_scheduled_offpeak and (dp_block_has_charge or is_ev_actively_charging):
        # Determine target SoC across the entire contiguous off-peak charge/hold block
        raw_target_soc = float(
            coordinator.data.get("overnight_target_soc", max_grid_charge_soc)
        )
        if has_dp_plan:
            raw_target_soc = _resolve_charge_block_target_soc(
                all_plan_rows,
                dp_chg_idx,
                raw_target_soc,
                only_offpeak_block=True,
                allow_offpeak_gap=(offpeak_charge_mode == "jit"),
            )
        raw_target_soc = max(hw_min_soc_pct, min(raw_target_soc, 100.0))

        # If DP wants 0 kW across the entire off-peak window while EV is charging, hold current SoC
        if has_dp_plan and (not dp_block_has_charge) and is_ev_actively_charging:
            raw_target_soc = max(terminal_floor_pct, current_soc_pct)

        snapped_target_soc = _snap_soc(raw_target_soc, step_pct=soc_step)
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, "Scheduled Off-Peak Charging"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for Off-Peak Charge."
            if not grid_relay_ok
            else ""
        )

        in_balancing_hold = False
        in_finish_hold = False
        use_jit_hold = False
        jit_active_charge = False
        use_gentle_throttle = False
        target_imp_kw = 0.0
        hold_end_label = active_offpeak_span[1].strftime("%H:%M") if active_offpeak_span else ""
        bulk_end_label = ""
        jit_start_label = ""
        batt_ac_kw_planned = 0.0

        is_100_balance_target = snapped_target_soc >= 99.5
        if active_offpeak_span is not None and dp_block_has_charge:
            win_start, win_end = active_offpeak_span
            total_win_hrs = (win_end - win_start).total_seconds() / 3600.0
            hold_hrs = (
                DEFAULT_OFFPEAK_HOLD_HOURS
                if (is_100_balance_target and total_win_hrs >= 3.0)
                else 0.0
            )
            finish_buf_min = 0 if hold_hrs > 0.0 else DEFAULT_OFFPEAK_FINISH_BUFFER_MIN
            bulk_end = win_end - datetime.timedelta(hours=hold_hrs, minutes=finish_buf_min)
            bulk_end_label = bulk_end.strftime("%H:%M")

            if offpeak_charge_mode == "gentle" and caps.supports_direct_charge_kw:
                if hold_hrs > 0.0 and now >= bulk_end:
                    in_balancing_hold = True
                    coordinator._gentle_offpeak_latched_full = False
                elif now >= bulk_end:
                    coordinator._gentle_offpeak_latched_full = False
                    if current_soc_pct >= (snapped_target_soc - 0.5):
                        in_finish_hold = True
                elif current_soc_pct < (snapped_target_soc - 0.5):
                    rem_bulk_hrs = max(0.0833, (bulk_end - now).total_seconds() / 3600.0)
                    dc_needed_kwh = max(
                        0.0, ((snapped_target_soc - current_soc_pct) / 100.0) * battery_size_kwh
                    )
                    tapered_min_hrs = estimate_tapered_charge_hours(
                        current_soc_pct,
                        float(snapped_target_soc),
                        battery_size_kwh,
                        battery_efficiency,
                        charge_grid_6x7,
                        temp_c=batt_temp_c,
                        fallback_max_kw=max_charge_rate_kw,
                    )
                    batt_ac_kw = (dc_needed_kwh / battery_efficiency) / rem_bulk_hrs
                    house_kw_now = max(0.0, inv_tel.home_power_kw)
                    ev_wiring = str(coordinator.config.get(CONF_EV_WIRING_POSITION) or "")
                    if ev_wiring == EV_WIRING_SEPARATE_SUPPLY:
                        total_ac_load_kw = house_kw_now
                    elif ev_wiring == EV_WIRING_AC_IN:
                        total_ac_load_kw = house_kw_now + ev_power_kw
                    else:
                        total_ac_load_kw = max(house_kw_now, ev_power_kw)
                    # Hysteresis + final-15m finish lock prevents Gentle <-> Full-Rate ping-pong near bulk_end
                    gentle_latched_full = bool(
                        getattr(coordinator, "_gentle_offpeak_latched_full", False)
                    )
                    enter_ratio = 0.78 if gentle_latched_full else 0.90
                    in_final_finish_sprint = rem_bulk_hrs <= 0.25
                    if (
                        not in_final_finish_sprint
                        and tapered_min_hrs < rem_bulk_hrs * enter_ratio
                        and batt_ac_kw < eff_max_chg_kw_now * 0.88
                    ):
                        coordinator._gentle_offpeak_latched_full = False
                        batt_ac_kw_planned = round(batt_ac_kw, 2)
                        desired_grid_kw = (
                            (batt_ac_kw + total_ac_load_kw)
                            if grid_sp_includes_house
                            else batt_ac_kw
                        )
                        use_gentle_throttle = True
                        target_imp_kw = round(
                            min(MAX_CAPPED_IMPORT_KW, max(2.0, desired_grid_kw))
                            if grid_sp_includes_house
                            else min(
                                MAX_CAPPED_IMPORT_KW,
                                eff_max_chg_kw_now,
                                max(2.0, desired_grid_kw),
                            ),
                            2,
                        )
                    else:
                        coordinator._gentle_offpeak_latched_full = True
            elif offpeak_charge_mode == "jit":
                if hold_hrs > 0.0 and now >= bulk_end:
                    in_balancing_hold = True
                    coordinator._gentle_offpeak_latched_full = False
                elif now >= bulk_end:
                    coordinator._gentle_offpeak_latched_full = False
                    if current_soc_pct >= (snapped_target_soc - 0.5):
                        in_finish_hold = True
                elif current_soc_pct < (snapped_target_soc - 0.5):
                    tapered_min_hrs = estimate_tapered_charge_hours(
                        current_soc_pct,
                        float(snapped_target_soc),
                        battery_size_kwh,
                        battery_efficiency,
                        charge_grid_6x7,
                        temp_c=batt_temp_c,
                        fallback_max_kw=max_charge_rate_kw,
                    )
                    jit_needed_hrs = (tapered_min_hrs * 1.10) + (10.0 / 60.0)
                    jit_start_dt = bulk_end - datetime.timedelta(hours=jit_needed_hrs)
                    jit_start_label = jit_start_dt.strftime("%H:%M")
                    if now < jit_start_dt:
                        use_jit_hold = True
                    else:
                        jit_active_charge = True

        coordinator.data["target_export_kw"] = 0.0
        until_end_suffix = f" until {hold_end_label}" if hold_end_label else ""
        if pa_state.tier3_peak_shave_active:
            summary = f"On-Grid, PhaseAssist Tier 3 peak shaving — {pa_state.reason}"
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=None,
                    target_soc_pct=hw_min_soc_pct,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=hw_min_soc_pct,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "PhaseAssist Peak Shaving",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "phase_assist_tier": pa_state.active_tier,
                "phase_assist_status": pa_state.status,
            }
        elif use_jit_hold:
            jit_hold_soc = max(
                hw_min_soc_pct,
                min(float(snapped_target_soc), float(int(current_soc_pct // soc_step) * soc_step)),
            )
            ev_note = f" (EV active {ev_power_kw:.1f} kW)" if is_ev_actively_charging else ""
            summary = (
                f"On-Grid, off-peak JIT hold at {current_soc_pct:.0f}% — "
                f"late charge starts ~{jit_start_label} → {snapped_target_soc}% by {bulk_end_label}{ev_note}."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.HOLD_BATTERY,
                    target_power_kw=None,
                    target_soc_pct=jit_hold_soc,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=0.0,
                min_soc_pct=jit_hold_soc,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Off-Peak JIT Hold",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "offpeak_charge_mode": offpeak_charge_mode,
                "jit_start_time": jit_start_label,
            }
        elif use_gentle_throttle:
            if grid_sp_includes_house and is_ev_actively_charging:
                ratchet_soc = float(
                    int(max(0.0, current_soc_pct - 2.0) // soc_step) * soc_step
                )
                gentle_min_soc = max(
                    hw_min_soc_pct, min(float(snapped_target_soc), ratchet_soc)
                )
            elif grid_sp_includes_house:
                gentle_min_soc = hw_min_soc_pct
            else:
                gentle_min_soc = float(snapped_target_soc)

            if grid_sp_includes_house and is_ev_actively_charging:
                summary = (
                    f"On-Grid, gentle off-peak charging at {batt_ac_kw_planned:.1f} kW "
                    f"(grid {target_imp_kw:.1f} kW incl. {ev_power_kw:.1f} kW EV) → "
                    f"{snapped_target_soc}% by {bulk_end_label}."
                )
            elif grid_sp_includes_house:
                summary = (
                    f"On-Grid, gentle off-peak charging at {batt_ac_kw_planned:.1f} kW "
                    f"(grid {target_imp_kw:.1f} kW) → {snapped_target_soc}% by {bulk_end_label}."
                )
            else:
                summary = (
                    f"On-Grid, gentle off-peak charging at {target_imp_kw:.1f} kW → "
                    f"{snapped_target_soc}% by {bulk_end_label}."
                )
            pa_allow_g, pa_cmd_g, pa_throt_g = apply_phase_assist_to_charge_kw(
                pa_state,
                desired_batt_ac_kw=batt_ac_kw_planned,
                non_batt_total_kw=pa_non_batt_total_kw,
                caps=caps,
            )
            if not pa_allow_g:
                summary = f"On-Grid, gentle off-peak charge held by PhaseAssist — {pa_state.reason}"
                hold_s = max(hw_min_soc_pct, min(float(snapped_target_soc), current_soc_pct))
                outcome = await _dispatch_inverter_intent(
                    coordinator,
                    InverterIntent(
                        intent=InverterIntentType.HOLD_BATTERY,
                        target_power_kw=None,
                        target_soc_pct=hold_s,
                        reason=summary,
                        **restore_kw,
                    ),
                    signed_export_kw=0.0,
                    min_soc_pct=hold_s,
                )
            else:
                eff_gentle_kw = pa_cmd_g if (pa_throt_g and pa_cmd_g is not None) else target_imp_kw
                if pa_throt_g:
                    summary = f"{summary} [PhaseAssist {pa_state.max_allowed_batt_charge_kw:.1f} kW cap]"
                outcome = await _dispatch_inverter_intent(
                    coordinator,
                    InverterIntent(
                        intent=InverterIntentType.FORCE_CHARGE,
                        target_power_kw=eff_gentle_kw,
                        target_soc_pct=gentle_min_soc,
                        reason=summary,
                        **restore_kw,
                    ),
                    signed_export_kw=-eff_gentle_kw,
                    min_soc_pct=gentle_min_soc,
                )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Gentle Off-Peak Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "offpeak_charge_mode": offpeak_charge_mode,
                "target_import_kw": target_imp_kw,
                "gentle_battery_charge_kw": batt_ac_kw_planned,
            }
        else:
            already_at_target = current_soc_pct >= (snapped_target_soc - 0.5)
            intent_type = (
                InverterIntentType.HOLD_BATTERY
                if ((in_balancing_hold or in_finish_hold or not dp_block_has_charge) and already_at_target)
                else InverterIntentType.FORCE_CHARGE
            )
            ev_note = f" (EV active {ev_power_kw:.1f} kW)" if is_ev_actively_charging else ""
            if in_balancing_hold:
                summary = f"On-Grid, off-peak 100% balancing hold at {snapped_target_soc}%{until_end_suffix}."
                mode_lbl = "Off-Peak 100% Balance Hold"
            elif in_finish_hold:
                summary = f"On-Grid, off-peak target reached at {snapped_target_soc}% (holding{until_end_suffix})."
                mode_lbl = "Off-Peak Target Hold"
            elif jit_active_charge:
                summary = f"On-Grid, JIT off-peak charging to {snapped_target_soc}% by {bulk_end_label}{ev_note}."
                mode_lbl = "JIT Off-Peak Charge"
            elif is_ev_actively_charging:
                summary = f"On-Grid, off-peak holding/charging to {snapped_target_soc}%{until_end_suffix}{ev_note}."
                mode_lbl = "Scheduled Charge"
            else:
                summary = f"On-Grid, scheduled off-peak charging to {snapped_target_soc}%{until_end_suffix}."
                mode_lbl = "Scheduled Charge"

            pa_cmd_op: float | None = None
            pa_soc_op: float = float(snapped_target_soc)
            if intent_type == InverterIntentType.FORCE_CHARGE:
                pa_allow_op, pa_cmd_op, pa_throt_op = apply_phase_assist_to_charge_kw(
                    pa_state,
                    desired_batt_ac_kw=eff_max_chg_kw_now,
                    non_batt_total_kw=pa_non_batt_total_kw,
                    caps=caps,
                )
                if not pa_allow_op:
                    intent_type = InverterIntentType.HOLD_BATTERY
                    pa_cmd_op = None
                    pa_soc_op = max(hw_min_soc_pct, min(float(snapped_target_soc), current_soc_pct))
                    mode_lbl = "Off-Peak Charge Paused (PhaseAssist)"
                    summary = f"On-Grid, off-peak charge paused by PhaseAssist — {pa_state.reason}"
                elif pa_throt_op and pa_cmd_op is not None:
                    mode_lbl = f"Off-Peak Charge (PhaseAssist {pa_state.max_allowed_batt_charge_kw:.1f} kW)"
                    summary = f"On-Grid, off-peak charging throttled to {pa_state.max_allowed_batt_charge_kw:.1f} kW by PhaseAssist → {snapped_target_soc}%{until_end_suffix}."
                    if grid_sp_includes_house:
                        pa_soc_op = hw_min_soc_pct
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=intent_type,
                    target_power_kw=pa_cmd_op,
                    target_soc_pct=pa_soc_op,
                    reason=summary,
                    **restore_kw,
                ),
                signed_export_kw=-(pa_cmd_op or 0.0),
                min_soc_pct=pa_soc_op,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": mode_lbl,
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "offpeak_charge_mode": offpeak_charge_mode,
                "battery_temp_c": round(batt_temp_c, 1),
                "battery_temp_measured": batt_temp_measured,
                "effective_max_charge_kw": round(eff_max_chg_kw_now, 2),
                "effective_max_export_kw": round(eff_max_exp_kw_now, 2),
            }

        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1C: Dynamic Supplier Smart Slot (Octopus IOG / EDF Smart Charge / Passive Slot)
    if is_smart_slot_charge or is_smart_slot_waiting_verify or is_smart_slot_ev_hold:
        grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
            coordinator, GRID_MODE_ON_GRID, "Dynamic Supplier Smart Slot"
        )
        grid_relay_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for Smart Slot."
            if not grid_relay_ok
            else ""
        )

        if is_smart_slot_charge:
            if ss_ver["status"] == "verified":
                summary = (
                    f"On-Grid, forced charging to 100% — supplier smart slot verified for "
                    f"{ss_ver['slot_window']} (EV draw confirmed; cheap off-peak rate locked until "
                    f"{ss_ver['verified_until']})."
                )
            else:
                summary = (
                    f"On-Grid, forced charging to 100% during supplier smart slot ({ss_ver['slot_window']})."
                )
            intent = InverterIntent(
                intent=InverterIntentType.FORCE_CHARGE,
                target_power_kw=None,
                target_soc_pct=100.0,
                reason=summary,
                **restore_kw,
            )
            hold_soc = 100.0
            export_mode_lbl = "Dynamic Smart Charge"
            ss_reason_code = (
                "smart_slot_verified_charge"
                if ss_ver["status"] == "verified"
                else "smart_slot_trusted_charge"
            )
        elif is_smart_slot_waiting_verify:
            hold_soc = float(_snap_soc(max(terminal_floor_pct, current_soc_pct), step_pct=soc_step))
            if ss_ver["status"] == "cap_reached":
                summary = (
                    f"On-Grid, holding battery at {int(round(hold_soc))}% — "
                    f"daily supplier smart-slot allowance reached during {ss_ver['slot_window']}; "
                    "peak rate applies (not grid-charging house battery)."
                )
                export_mode_lbl = "Smart Slot Cap Reached (Hold)"
                ss_reason_code = "smart_slot_cap_reached_hold"
            elif ss_ver["status"] == "confirming":
                summary = (
                    f"On-Grid, holding battery at {int(round(hold_soc))}% — "
                    f"supplier smart slot active ({ss_ver['slot_window']}), EV drawing {ev_power_kw:.1f} kW; "
                    f"confirming for {ss_ver['confirm_seconds_remaining']}s before charging house battery."
                )
                export_mode_lbl = "Smart Slot Confirming EV"
                ss_reason_code = "smart_slot_confirming_ev"
            else:
                summary = (
                    f"On-Grid, holding battery at {int(round(hold_soc))}% — "
                    f"{ss_ver['reason']}"
                )
                export_mode_lbl = "Smart Slot Waiting for EV"
                ss_reason_code = "smart_slot_waiting_ev"
            intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=None,
                target_soc_pct=hold_soc,
                reason=summary,
                **restore_kw,
            )
        else:
            hold_soc = float(_snap_soc(max(terminal_floor_pct, current_soc_pct), step_pct=soc_step))
            ver_suffix = (
                f" (cheap rate locked until {ss_ver['verified_until']})"
                if ss_ver["status"] == "verified" and ss_ver["verified_until"]
                else ""
            )
            summary = (
                f"On-Grid, holding battery at {int(round(hold_soc))}% "
                f"while EV charges in supplier smart slot ({ev_power_kw:.1f} kW){ver_suffix}."
            )
            intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=None,
                target_soc_pct=hold_soc,
                reason=summary,
                **restore_kw,
            )
            export_mode_lbl = "Smart Slot Battery Hold"
            ss_reason_code = "smart_slot_ev_hold"

        outcome = await _dispatch_inverter_intent(
            coordinator,
            intent,
            signed_export_kw=0.0,
            min_soc_pct=hold_soc,
        )
        attrs = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Auto",
            "debug_status": summary,
            "active_strategy_mode": active_strategy,
            "export_mode": export_mode_lbl,
            "grid_connection_mode": "On-Grid",
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "smart_slot_verification": ss_ver,
            "decision_reason_code": ss_reason_code,
        }
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1D: DP-Scheduled Charge Outside Fixed Off-Peak (Agile Cheap/Plunge, Cosy Dip, or Peak Top-Up)
    if has_dp_plan and dp_chg_kw >= 0.5:
        is_peak_topup_row = bool(dp_slot_row and dp_slot_row.get("peak_charge"))
        allow_this_chg = (not is_peak_topup_row) or bool(
            controls.get("peak_arbitrage_topup", False)
        )
        if allow_this_chg:
            slot_limit_soc = _resolve_charge_block_target_soc(
                [*plan_today, *plan_tomorrow],
                dp_chg_idx,
                max_grid_charge_soc,
                only_offpeak_block=False,
            )
            if isinstance(dp_slot_row, dict) and float(dp_slot_row.get("import_p") or 1.0) <= 0.0:
                slot_limit_soc = 100.0

            snapped_limit_soc = _snap_soc(
                min(100.0, max(terminal_floor_pct, slot_limit_soc)),
                step_pct=soc_step,
            )
            if current_soc_pct < (snapped_limit_soc - 0.5):
                chg_horizon_phrase = (
                    _describe_active_charge_horizon(charge_schedule, dp_chg_idx, dp_chg_kw)
                    if dp_chg_idx is not None
                    else ""
                )
                chg_label = "Peak Arbitrage Charge" if is_peak_topup_row else "Scheduled DP Charge"
                grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
                    coordinator,
                    GRID_MODE_ON_GRID,
                    f"{chg_label} ({dp_chg_kw:.1f}kW -> {snapped_limit_soc}%)",
                )
                grid_relay_err = (
                    f"Holding 0 W — failed reconnecting grid relay from '{read_grid_connection_raw_state(coordinator)}' for {chg_label}."
                    if not grid_relay_ok
                    else ""
                )
                coordinator.data["target_export_kw"] = 0.0
                pa_allow_dp, pa_cmd_dp, pa_throt_dp = apply_phase_assist_to_charge_kw(
                    pa_state,
                    desired_batt_ac_kw=dp_chg_kw,
                    non_batt_total_kw=pa_non_batt_total_kw,
                    caps=caps,
                )
                if not pa_allow_dp:
                    dp_int = InverterIntentType.SELF_USE if pa_state.tier3_peak_shave_active else InverterIntentType.HOLD_BATTERY
                    dp_soc_t = hw_min_soc_pct if pa_state.tier3_peak_shave_active else max(hw_min_soc_pct, current_soc_pct)
                    summary = f"On-Grid, scheduled charge paused by PhaseAssist — {pa_state.reason}"
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=dp_int,
                            target_power_kw=None,
                            target_soc_pct=dp_soc_t,
                            reason=summary,
                            **restore_kw,
                        ),
                        signed_export_kw=0.0,
                        min_soc_pct=dp_soc_t,
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": "PhaseAssist Peak Shaving" if pa_state.tier3_peak_shave_active else "Charge Paused (PhaseAssist)",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "phase_assist_tier": pa_state.active_tier,
                        "phase_assist_status": pa_state.status,
                    }
                elif pa_throt_dp and pa_cmd_dp is not None:
                    dp_soc_c = hw_min_soc_pct if grid_sp_includes_house else float(snapped_limit_soc)
                    summary = (
                        f"On-Grid, {chg_label.lower()} throttled to {pa_state.max_allowed_batt_charge_kw:.1f} kW "
                        f"by PhaseAssist → {snapped_limit_soc}%{chg_horizon_phrase}."
                    )
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=pa_cmd_dp,
                            target_soc_pct=dp_soc_c,
                            reason=summary,
                            **restore_kw,
                        ),
                        signed_export_kw=-pa_cmd_dp,
                        min_soc_pct=dp_soc_c,
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": f"{chg_label} (PhaseAssist)",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "scheduled_charge_kw": round(pa_state.max_allowed_batt_charge_kw or dp_chg_kw, 1),
                        "phase_assist_tier": pa_state.active_tier,
                        "phase_assist_status": pa_state.status,
                    }
                elif dp_chg_kw >= max_charge_rate_kw * 0.8 or not caps.supports_direct_charge_kw:
                    summary = f"On-Grid, {chg_label.lower()} to {snapped_limit_soc}%{chg_horizon_phrase}."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=None,
                            target_soc_pct=float(snapped_limit_soc),
                            reason=summary,
                            **restore_kw,
                        ),
                        signed_export_kw=0.0,
                        min_soc_pct=float(snapped_limit_soc),
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": chg_label,
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "scheduled_charge_kw": round(dp_chg_kw, 1),
                    }
                else:
                    target_imp_kw = round(
                        min(MAX_CAPPED_IMPORT_KW, max_charge_rate_kw, dp_chg_kw), 2
                    )
                    summary = f"On-Grid, {chg_label.lower()} at {target_imp_kw:.1f} kW → {snapped_limit_soc}%{chg_horizon_phrase}."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=target_imp_kw,
                            target_soc_pct=hw_min_soc_pct if grid_sp_includes_house else float(snapped_limit_soc),
                            reason=summary,
                            **restore_kw,
                        ),
                        signed_export_kw=-target_imp_kw,
                        min_soc_pct=hw_min_soc_pct,
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": chg_label,
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "target_import_kw": target_imp_kw,
                    }

                coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
                    attrs, outcome, default_summary=summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
                )
                if from_offgrid:
                    coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
                return

    # -------------------------------------------------------------------------
    # BRANCH 2: DYNAMIC RESERVE RUNWAY ENGINE
    # -------------------------------------------------------------------------
    sched_next = parse_local_naive(coordinator.get_attr(CONF_OFFPEAK_SCHEDULE, "next_event"))

    candidates: list[tuple[datetime.datetime, str]] = []
    if is_pre_free_window and free_start_dt and free_start_dt > now:
        candidates.append((free_start_dt, "Free Energy Session"))
    if next_native_offpeak is not None:
        candidates.append(
            (next_native_offpeak, f"Off-Peak ({next_native_offpeak.strftime('%H:%M')})")
        )
    if sched_next and sched_next > now:
        candidates.append((sched_next, f"Scheduled Off-Peak ({sched_next.strftime('%H:%M')})"))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        horizon_dt, recharge_label = candidates[0]
    else:
        horizon_dt = now.replace(hour=23, minute=59, second=0)
        recharge_label = "Midnight Horizon"

    load_model = compute_load_model(coordinator, now=now)
    load_day_cache: dict[datetime.date, str] = {}
    raw_pv_today = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)
    raw_pv_tomorrow = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True
    )
    if sum(raw_pv_tomorrow) == 0.0:
        raw_pv_tomorrow = list(raw_pv_today)

    hp_hourly_load: dict[tuple[datetime.date, int], float] = {}
    if enable_hp_quarantine:
        hp_rows = coordinator.data.get("predicted_hp_attrs", {}).get("hourly_data", [])
        for row in hp_rows:
            dt_obj = parse_local_naive(row.get("datetime"))
            if dt_obj:
                hp_hourly_load[(dt_obj.date(), dt_obj.hour)] = float(
                    row.get("elec_demand_kwh", 0.0)
                )

    solar_estimate_mode = str(controls.get("solar_forecast_estimate", "P50 (Expected)"))
    total_remaining_demand_kwh = 0.0
    total_remaining_pv_kwh = 0.0
    total_remaining_hp_load = 0.0
    runway_segments: list[tuple[float, float]] = []
    hours_to_recharge = max(0.1, (horizon_dt - now).total_seconds() / 3600.0)

    cursor_dt = now
    while cursor_dt < horizon_dt:
        next_hr_dt = cursor_dt.replace(minute=0, second=0, microsecond=0) + datetime.timedelta(
            hours=1
        )
        seg_end = min(horizon_dt, next_hr_dt)
        fraction = max(0.0, (seg_end - cursor_dt).total_seconds() / 3600.0)
        if fraction > 0.001:
            h = cursor_dt.hour
            d_key = cursor_dt.date()
            hp_kwh = hp_hourly_load.get((d_key, h), 0.0) if enable_hp_quarantine else 0.0
            pv_arr = raw_pv_today if d_key == today_date else raw_pv_tomorrow
            total_remaining_hp_load += hp_kwh * fraction
            res_hr_kwh = predict_hourly_load_kwh(
                load_model, coordinator.hass, cursor_dt, day_type_cache=load_day_cache
            )
            seg_dem = (res_hr_kwh + hp_kwh) * fraction
            seg_pv = float(pv_arr[h]) * fraction
            total_remaining_demand_kwh += seg_dem
            total_remaining_pv_kwh += seg_pv
            runway_segments.append((seg_pv, seg_dem))
        cursor_dt = seg_end

    credited_solar_kwh = total_remaining_pv_kwh
    eta_pv_1way = math.sqrt(max(0.50, min(1.0, battery_dc_rte)))
    dynamic_floor_kwh = _compute_chronological_dynamic_floor_kwh(
        runway_segments,
        terminal_floor_kwh=terminal_floor_kwh,
        battery_size_kwh=battery_size_kwh,
        discharge_eff=battery_efficiency,
        charge_1way_eff=eta_pv_1way,
    )
    dynamic_floor_pct = min(
        95.0, max(terminal_floor_pct, (dynamic_floor_kwh / battery_size_kwh) * 100.0)
    )

    # -------------------------------------------------------------------------
    # BRANCH 3: EXPORT ENGINE (UNIFIED 48H DP SCHEDULE WITH FLAT FALLBACK)
    # -------------------------------------------------------------------------
    target_export_kw = 0.0
    debug_status = "Preserving Battery"
    next_slot_txt = _describe_next_scheduled_slot(coordinator, now)
    next_suffix = f" · {next_slot_txt}" if next_slot_txt else ""
    decision_summary = f"On-Grid, holding battery for upcoming household demand{next_suffix}."

    if active_rates is not None and len(active_rates.export_p) > slot_idx_now:
        current_slot_export_p = float(active_rates.export_p[slot_idx_now])
    else:
        exp_lookup = extract_rates_lookup(coordinator, CONF_EXPORT_RATE_SENSOR)
        slot_dt_floor = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
        current_slot_export_p = exp_lookup.get(slot_dt_floor, sell_price_p)

    surplus_kwh = 0.0
    planned_target_soc_pct: float | None = None
    is_idle_anti_import_state = False

    if has_dp_plan:
        planned_export_kw = 0.0
        current_export_idx: int | None = None
        _e_slot_ms = _infer_schedule_slot_ms(export_schedule, _disp_slot_ms)
        slot_end_ms = now_ms + _e_slot_ms

        for idx, point in enumerate(export_schedule):
            st_ms = point[0]
            et_ms = st_ms + _e_slot_ms
            if st_ms <= now_ms < et_ms:
                raw_kw = float(point[1])
                planned_export_kw = abs(raw_kw) if raw_kw < 0.0 else 0.0
                current_export_idx = idx
                slot_end_ms = et_ms
                if planned_soc_trajectory and idx < len(planned_soc_trajectory):
                    s0 = float(planned_soc_trajectory[idx][1])
                    s1 = (
                        float(planned_soc_trajectory[idx + 1][1])
                        if (idx + 1) < len(planned_soc_trajectory)
                        else s0
                    )
                    prog = max(0.0, min(1.0, (now_ms - st_ms) / float(_e_slot_ms)))
                    planned_target_soc_pct = s0 + (prog * (s1 - s0))
                break

        if planned_target_soc_pct is not None:
            soc_drift = abs(current_soc_pct - planned_target_soc_pct)
            if soc_drift >= REPLAN_DRIFT_THRESHOLD_PCT:
                coordinator.request_drift_replan(
                    soc_drift, current_soc_pct, planned_target_soc_pct
                )

        target_export_kw = planned_export_kw
        debug_status = "Optimal 48h DP Schedule"
        decision_summary = (
            f"On-Grid, holding — current slot ({current_slot_export_p:.1f}p) not selected for export{next_suffix}."
        )

        if planned_target_soc_pct is not None and planned_export_kw > 0.0:
            rem_hours = max(1.0, (slot_end_ms - now_ms) / 60000.0) / 60.0
            avail_headroom_kwh = max(
                0.0, current_soc_kwh - ((dynamic_floor_pct / 100.0) * battery_size_kwh)
            )
            sustainable_kw = avail_headroom_kwh / rem_hours
            hp_kw_now = (
                hp_hourly_load.get((today_date, current_hour), 0.0)
                if enable_hp_quarantine
                else 0.0
            )
            total_house_kw = predict_hourly_load_kwh(load_model, coordinator.hass, now, day_type_cache=load_day_cache) + hp_kw_now
            max_allowable_kw = max(0.0, sustainable_kw - total_house_kw)
            horizon_phrase = (
                _describe_active_export_horizon(
                    export_schedule, current_export_idx, planned_export_kw
                )
                if current_export_idx is not None
                else ""
            )

            if max_allowable_kw < planned_export_kw:
                target_export_kw = max_allowable_kw
                debug_status = f"Throttled (Runway Floor: {target_export_kw:.1f}kW)"
                decision_summary = (
                    f"On-Grid, exporting {target_export_kw:.1f} kW at {current_slot_export_p:.1f}p{horizon_phrase} "
                    f"(throttled from {planned_export_kw:.1f} kW plan to protect {dynamic_floor_pct:.1f}% floor)."
                )
            else:
                target_export_kw = planned_export_kw
                debug_status = "Optimal Schedule (Discharging)"
                decision_summary = (
                    f"On-Grid, exporting {target_export_kw:.1f} kW at {current_slot_export_p:.1f}p{horizon_phrase} "
                    f"(SoC {current_soc_pct:.1f}% vs {dynamic_floor_pct:.1f}% floor)."
                )

        if target_export_kw <= 0.001 and current_soc_pct > dynamic_floor_pct:
            target_export_kw = idle_buffer_kw if use_idle_buffer else 0.0
            is_idle_anti_import_state = True
            debug_status = (
                f"Idle Anti-Import ({int(idle_buffer_w)}W)"
                if use_idle_buffer
                else "Self-Use (Idle)"
            )
            decision_summary = (
                f"On-Grid, holding — waiting for optimal export slot "
                f"(current {current_slot_export_p:.1f}p, SoC {current_soc_pct:.1f}%){next_suffix}."
            )
    else:
        # Fallback before first DP simulation finishes
        surplus_kwh = max(
            0.0, current_soc_kwh - ((dynamic_floor_pct / 100.0) * battery_size_kwh)
        )
        target_export_kw = (surplus_kwh / hours_to_recharge) if surplus_kwh > 0 else 0.0

        if target_export_kw <= 0.001 and current_soc_pct > dynamic_floor_pct:
            target_export_kw = idle_buffer_kw if use_idle_buffer else 0.0
            is_idle_anti_import_state = True
            debug_status = (
                f"Flat Idle Anti-Import ({int(idle_buffer_w)}W)"
                if use_idle_buffer
                else "Self-Use (Idle)"
            )
            until_txt = next_slot_txt or recharge_label
            decision_summary = (
                f"On-Grid, holding — no surplus above {dynamic_floor_pct:.1f}% runway floor until {until_txt}."
            )
        else:
            deplete_dt = now + datetime.timedelta(
                hours=surplus_kwh / max(0.05, target_export_kw)
            )
            stop_lbl = min(horizon_dt, deplete_dt).strftime("%H:%M")
            debug_status = f"Flat Export ({target_export_kw:.1f}kW)"
            decision_summary = (
                f"On-Grid, exporting {target_export_kw:.1f} kW flat spread until {stop_lbl} "
                f"({surplus_kwh:.1f} kWh surplus above {dynamic_floor_pct:.1f}% floor)."
            )

    # -------------------------------------------------------------------------
    # BRANCH 4: PHYSICAL GUARDRAILS, PASSIVE EV EXPORT FREEZE & OFF-GRID IDLE
    # -------------------------------------------------------------------------
    pv_now_kw = max(float(raw_pv_today[current_hour]), max(0.0, float(inv_tel.pv_power_kw)))
    load_now_kw = predict_hourly_load_kwh(load_model, coordinator.hass, now, day_type_cache=load_day_cache)

    is_neg_export_now = current_slot_export_p < curtail_threshold_p
    if current_soc_pct >= 98.0 and pv_now_kw > load_now_kw and max_export_rate_kw > 0.0:
        if is_neg_export_now:
            target_export_kw = 0.0
            is_idle_anti_import_state = False
            if pv_curtail_info["active"]:
                debug_status = f"Zero-Export PV Curtailment ({current_slot_export_p:.1f}p)"
                decision_summary = (
                    f"On-Grid, Zero-Export PV Curtailment active ({current_slot_export_p:.1f}p/kWh < "
                    f"{curtail_threshold_p:.1f}p) — solar supplying house & loads without paid export."
                )
            else:
                debug_status = f"Negative Export — Spill Guard Suppressed ({current_slot_export_p:.1f}p)"
                decision_summary = (
                    f"On-Grid, battery full ({current_soc_pct:.1f}%) — suppressed Spill Guard during "
                    f"negative export ({current_slot_export_p:.1f}p/kWh)."
                )
                record_decision_event(
                    coordinator,
                    category="inverter",
                    title="Negative Export — Spill Guard Suppressed",
                    detail=decision_summary,
                    severity="warn",
                    dedupe_key="neg_export_spill_guard",
                    signature="suppressed",
                    telemetry={"export_rate_p": round(current_slot_export_p, 2)},
                )
        else:
            solar_excess_kw = min(pv_now_kw - load_now_kw, max_export_rate_kw)
            if solar_excess_kw > idle_buffer_kw:
                target_export_kw = min(max(target_export_kw, solar_excess_kw), max_export_rate_kw)
                is_idle_anti_import_state = False
                debug_status = "Spill Guard (Exporting PV Surplus)"
                decision_summary = (
                    f"On-Grid, battery full ({current_soc_pct:.1f}%) — exporting {target_export_kw:.1f} kW PV surplus."
                )

    if current_soc_pct <= hw_min_soc_pct:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = f"Hardware Min SoC Protection ({hw_min_soc_pct:.0f}%, On-Grid)"
        decision_summary = (
            f"On-Grid, holding — battery at minimum reserve floor ({current_soc_pct:.1f}% ≤ {hw_min_soc_pct:.0f}%){next_suffix}."
        )
    elif current_soc_pct <= dynamic_floor_pct:
        target_export_kw = idle_buffer_kw if use_idle_buffer else 0.0
        is_idle_anti_import_state = True
        debug_status = (
            f"Runway Anti-Import ({int(idle_buffer_w)}W)"
            if use_idle_buffer
            else f"Holding (Runway Floor {dynamic_floor_pct:.1f}%)"
        )
        decision_summary = (
            f"On-Grid, holding battery ({current_soc_pct:.1f}% at {dynamic_floor_pct:.1f}% runway floor){next_suffix}."
        )

    if is_ev_actively_charging:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = f"Export Frozen (EV Charging {ev_power_kw:.1f}kW)"
        decision_summary = (
            f"On-Grid, export frozen while EV is actively charging ({ev_power_kw:.1f} kW)."
        )

    desired_grid_mode = GRID_MODE_ON_GRID
    grid_mode_reason = (
        f"EV Charging Active ({ev_power_kw:.1f}kW — On-Grid Export Frozen)"
        if is_ev_actively_charging
        else "Active Grid Export / On-Grid Mode"
    )

    if is_idle_anti_import_state and off_grid_idle_enabled:
        upcoming_on_grid = _get_upcoming_on_grid_reason(
            coordinator, now, PRECONNECT_LOOKAHEAD_SEC
        )
        if getattr(coordinator, "_islanded_ev_reconnect_requested", False):
            desired_grid_mode = GRID_MODE_ON_GRID
            grid_mode_reason = "Islanded EV Interlock — Reconnecting On-Grid"
            target_export_kw = 0.0
            debug_status = "On-Grid (Islanded EV Interlock)"
            decision_summary = "On-Grid — Islanded EV Interlock requested grid reconnect before EV charging."
        elif is_offgrid_overloaded:
            desired_grid_mode = GRID_MODE_ON_GRID
            grid_mode_reason = (
                f"Off-Grid Inverter Limit Fallback ({pa_state.max_load_phase_kw:.2f}kW > {pa_state.offgrid_limit_kw:.1f}kW)"
            )
            target_export_kw = idle_buffer_kw if use_idle_buffer else 0.0
            debug_status = f"On-Grid Inverter Limit ({pa_state.max_load_phase_kw:.1f}kW > {pa_state.offgrid_limit_kw:.1f}kW)"
            decision_summary = (
                f"On-Grid — AC load {pa_state.max_load_phase_kw:.1f} kW/ph exceeds "
                f"{pa_state.offgrid_limit_kw:.1f} kW off-grid inverter limit."
            )
        elif upcoming_on_grid:
            desired_grid_mode = GRID_MODE_ON_GRID
            grid_mode_reason = upcoming_on_grid
            target_export_kw = 0.0
            debug_status = upcoming_on_grid
            decision_summary = f"On-Grid — {upcoming_on_grid}."
        else:
            desired_grid_mode = GRID_MODE_OFF_GRID
            grid_mode_reason = "Off-Grid Idle Mode Active (Zero Grid Import)"
            target_export_kw = 0.0
            debug_status = "Off-Grid Islanded (Zero Import)"
            until_txt = next_slot_txt or recharge_label
            decision_summary = f"Off-Grid (0 W) — zero-import idle until {until_txt}."
    elif is_idle_anti_import_state and caps.supports_island_mode and not off_grid_idle_enabled:
        grid_mode_reason = f"Off-Grid Switch OFF (Holding {int(idle_buffer_w)}W Buffer)"

    grid_relay_ok, from_offgrid = await _set_grid_connection_mode(
        coordinator, desired_grid_mode, grid_mode_reason
    )
    grid_relay_err = (
        f"Holding 0 W — failed switching grid relay from '{read_grid_connection_raw_state(coordinator)}' "
        f"to '{_GRID_MODE_LABELS.get(desired_grid_mode, desired_grid_mode)}'."
        if not grid_relay_ok
        else ""
    )

    final_export_kw = round(max(0.0, min(target_export_kw, max_export_rate_kw)), 2)

    if desired_grid_mode == GRID_MODE_OFF_GRID and caps.supports_island_mode:
        final_intent = InverterIntent(
            intent=InverterIntentType.ISLAND_OFF_GRID,
            target_power_kw=None,
            target_soc_pct=hw_min_soc_pct,
            reason=decision_summary,
            **restore_kw,
        )
    elif is_idle_anti_import_state and not use_idle_buffer:
        final_intent = InverterIntent(
            intent=InverterIntentType.SELF_USE,
            target_power_kw=None,
            target_soc_pct=hw_min_soc_pct,
            reason=decision_summary,
            **restore_kw,
        )
    elif final_export_kw > 0.001:
        final_intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=final_export_kw,
            target_soc_pct=hw_min_soc_pct,
            reason=decision_summary,
            **restore_kw,
        )
    else:
        final_intent = InverterIntent(
            intent=InverterIntentType.SELF_USE,
            target_power_kw=None,
            target_soc_pct=hw_min_soc_pct,
            reason=decision_summary,
            **restore_kw,
        )

    outcome = await _dispatch_inverter_intent(
        coordinator,
        final_intent,
        signed_export_kw=final_export_kw,
        min_soc_pct=hw_min_soc_pct,
    )

    planned_soc_val = (
        round(planned_target_soc_pct, 1) if planned_target_soc_pct is not None else None
    )
    drift_val = round(current_soc_pct - planned_soc_val, 1) if planned_soc_val is not None else None

    attrs: dict[str, Any] = {
        "last_calculated": str(now),
        "inverter_backend": backend,
        "inverter_capabilities": caps.to_dict(),
        "ess_mode": "Auto",
        "active_strategy_mode": active_strategy,
        "export_mode": (
            "EV Export Freeze"
            if is_ev_actively_charging
            else (
                "Off-Grid Islanded"
                if desired_grid_mode == GRID_MODE_OFF_GRID
                else ("48h DP Optimized" if has_dp_plan else "Flat Spread")
            )
        ),
        "grid_connection_mode": (
            "Off-Grid (Inverter Only)" if desired_grid_mode == GRID_MODE_OFF_GRID else "On-Grid"
        ),
        "max_phase_load_kw": round(max_phase_kw, 2),
        "phase_loads_kw": phase_loads,
        "current_agile_export_rate_p": round(current_slot_export_p, 2),
        "planned_soc": planned_soc_val,
        "trajectory_drift": drift_val,
        "dynamic_reserve_floor_pct": round(dynamic_floor_pct, 1),
        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
        "hardware_min_soc_floor_pct": round(hw_min_soc_pct, 1),
        "runway_hours_remaining": round(hours_to_recharge, 1),
        "runway_horizon_target": recharge_label,
        "remaining_house_demand_kwh": round(total_remaining_demand_kwh, 2),
        "credited_solar_kwh": round(credited_solar_kwh, 2),
        "solar_forecast_estimate": solar_estimate_mode,
        "debug_hp_quarantine_kwh": round(total_remaining_hp_load, 2),
        "debug_hp_quarantine_active": enable_hp_quarantine,
        "max_export_rate_kw": round(max_export_rate_kw, 2),
        "control_scope": str(controls.get("control_scope", DEFAULT_CONTROL_SCOPE)),
        "charge_only_mode": charge_only_mode,
        "battery_temp_c": round(batt_temp_c, 1),
        "battery_temp_measured": batt_temp_measured,
        "battery_preheat_active": bool(preheat_info.get("active", False)),
        "battery_preheat_status": str(preheat_info.get("status", "Unsupported")),
        "pv_curtailment_active": bool(pv_curtail_info.get("active", False)),
        "pv_curtailment_status": str(pv_curtail_info.get("status", "Disabled")),
        "neg_export_curtail_threshold_p": round(curtail_threshold_p, 2),
        "phase_assist_enabled": pa_state.enabled,
        "phase_assist_tier": pa_state.active_tier,
        "phase_assist_status": pa_state.status,
        "effective_max_charge_kw": round(eff_max_chg_kw_now, 2),
        "effective_max_export_kw": round(eff_max_exp_kw_now, 2),
        "ev_export_freeze_active": is_ev_actively_charging,
        "active_plan_override": plan_ov,
        "debug_status": debug_status,
    }

    coordinator.data["target_export_kw"] = final_export_kw
    final_attrs = _apply_outcome_to_attrs(
        attrs, outcome, default_summary=decision_summary, grid_relay_ok=grid_relay_ok, grid_relay_error=grid_relay_err
    )
    coordinator.data["target_export_attrs"] = final_attrs
    record_dispatcher_transition(
        coordinator,
        export_mode=str(final_attrs.get("export_mode") or "Auto"),
        grid_mode=str(final_attrs.get("grid_connection_mode") or "On-Grid"),
        summary=str(final_attrs.get("decision_summary") or decision_summary),
        soc_pct=current_soc_pct,
        export_kw=final_export_kw,
        pa_tier=pa_state.active_tier,
        pa_status=pa_state.status,
        pa_reason=pa_state.reason,
        max_grid_phase_kw=pa_state.max_grid_phase_kw,
        fuse_soft_phase_kw=pa_state.fuse_soft_phase_kw,
    )

    if desired_grid_mode == GRID_MODE_ON_GRID and grid_relay_ok and getattr(coordinator, "_islanded_ev_reconnect_requested", False):
        coordinator._islanded_ev_reconnect_requested = False
        if coordinator.ev_enabled:
            coordinator.hass.async_create_task(coordinator.async_run_ev_controller())
    if from_offgrid and final_export_kw > 0.1:
        coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)


