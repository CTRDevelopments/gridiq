"""Real-time battery export dispatcher and hardware-agnostic ESS controller."""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import (
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
)
from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_BATTERY_SOC,
    CONF_EV_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_OFFPEAK_SCHEDULE,
    CONF_SMART_SLOT_WHOLE_HOUSE,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    DEFAULT_HARDWARE_MIN_SOC,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_PHASE_OVERLOAD_KW,
    DEFAULT_SMART_SLOT_WHOLE_HOUSE,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    VEBUS_OFF_GRID,
    VEBUS_ON_GRID,
)
from .battery_learner import get_effective_battery_params
from .helpers import (
    extract_free_energy_sessions,
    extract_rates_lookup,
    extract_solcast_hourly,
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    is_dt_in_offpeak,
    parse_local_naive,
)
from .inverter_adapter import (
    async_execute_inverter_intent,
    get_active_inverter_adapter,
    read_charger_telemetry,
    read_inverter_telemetry,
    read_vebus_mode,
    read_vebus_raw_state,
    write_ess_min_soc,
    write_vebus_mode,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

MAX_CAPPED_IMPORT_KW = 30.0
FREE_ENERGY_SAFETY_MARGIN = 0.97
SOFT_STOP_DELAY_SEC = 5
REPLAN_DRIFT_THRESHOLD_PCT = 7.0
POST_CONNECT_REASSERT_SEC = 45.0
PRECONNECT_LOOKAHEAD_SEC = 90
EV_EXPORT_FREEZE_THRESHOLD_KW = 0.5

_VICTRON_BACKENDS: tuple[str, ...] = (
    INVERTER_BACKEND_VICTRON_GX,
    INVERTER_BACKEND_MODBUS,
)

_VEBUS_MODE_LABELS: dict[int, str] = {
    1: "Charger Only",
    2: "Off-Grid (Inverter Only)",
    3: "On-Grid (Connected)",
    4: "Off",
}

_VEBUS_MODE_OPTIONS: dict[int, str] = {
    1: "1 - Charger Only",
    2: "2 - Inverter Only",
    3: "3 - On",
    4: "4 - Off",
}


def _snap_soc(soc_pct: float, step_pct: int = 5) -> int:
    """Clamp SoC to 0-100% and snap to the inverter's supported step increment."""
    step = max(1, int(step_pct))
    clamped = max(0.0, min(100.0, float(soc_pct)))
    return int(round(clamped / step) * step)


def _snap_soc_5pct(soc_pct: float) -> int:
    """Backwards-compatible 5%-step SoC snapper."""
    return _snap_soc(soc_pct, step_pct=5)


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

    # Only check half-hour slot transitions when approaching the next :00 or :30 boundary
    current_slot_floor = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
    next_slot_floor = next_slot_dt.replace(
        minute=(next_slot_dt.minute // 30) * 30, second=0, microsecond=0
    )
    if next_slot_floor <= current_slot_floor:
        return ""

    # 2. Upcoming configured off-peak charging window
    offpeak_windows = get_offpeak_windows(coordinator)
    if (not is_dt_in_offpeak(current_slot_floor, offpeak_windows)) and is_dt_in_offpeak(
        next_slot_floor, offpeak_windows
    ):
        return f"Pre-Connect: Off-Peak Window Starting ({next_slot_floor.strftime('%H:%M')})"

    # 3. Upcoming Agile export or daytime peak charge slot (skip during replay tests)
    sim_attrs = coordinator.data.get("simulator_attrs", {})
    if sim_attrs.get("test_override_active", False):
        return ""

    controls = coordinator.controls
    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    use_agile = (
        "Agile Output" in active_strategy
        or "Agile Export" in active_strategy
        or "Pure Agile" in active_strategy
    )
    if not use_agile:
        return ""

    is_pure_agile = "Pure Agile" in active_strategy or "Agile Import" in active_strategy
    exp_key = "t2_export_sched" if is_pure_agile else "t3_export_sched"
    chg_key = "t2_charge_sched" if is_pure_agile else "t3_charge_sched"
    next_slot_ms = int(next_slot_dt.timestamp() * 1000)

    for pt in sim_attrs.get(exp_key, []):
        if pt[0] <= next_slot_ms < pt[0] + 1800000 and float(pt[1]) <= -0.5:
            return (
                f"Pre-Connect: Scheduled {abs(float(pt[1])):.1f}kW Export "
                f"at {next_slot_floor.strftime('%H:%M')}"
            )

    if is_pure_agile or bool(controls.get("peak_arbitrage_topup", False)):
        for pt in sim_attrs.get(chg_key, []):
            if pt[0] <= next_slot_ms < pt[0] + 1800000 and float(pt[1]) >= 0.5:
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

    first_point = export_schedule[current_idx]
    prev_st_ms = int(first_point[0])
    change_lbl = ""
    change_kw = 0.0
    stop_ms = prev_st_ms + 1800000

    for j in range(current_idx + 1, len(export_schedule)):
        pt = export_schedule[j]
        st_ms = int(pt[0])
        if st_ms != prev_st_ms + 1800000:
            stop_ms = prev_st_ms + 1800000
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
        stop_ms = st_ms + 1800000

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

    first_point = charge_schedule[current_idx]
    prev_st_ms = int(first_point[0])
    change_lbl = ""
    change_kw = 0.0
    stop_ms = prev_st_ms + 1800000

    for j in range(current_idx + 1, len(charge_schedule)):
        pt = charge_schedule[j]
        st_ms = int(pt[0])
        if st_ms != prev_st_ms + 1800000:
            stop_ms = prev_st_ms + 1800000
            break
        next_kw = max(0.0, float(pt[1]))
        if next_kw < 0.5:
            stop_ms = st_ms
            break
        if not change_lbl and abs(next_kw - active_kw) >= 0.2:
            change_lbl = datetime.datetime.fromtimestamp(st_ms / 1000.0).strftime("%H:%M")
            change_kw = next_kw
        prev_st_ms = st_ms
        stop_ms = st_ms + 1800000

    stop_lbl = datetime.datetime.fromtimestamp(stop_ms / 1000.0).strftime("%H:%M")
    if change_lbl and change_lbl != stop_lbl:
        return f" until {change_lbl}, then {change_kw:.1f} kW until {stop_lbl}"
    return f" until {stop_lbl}"


def _describe_next_scheduled_slot(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> str:
    """Return a concise description of the next planned export/charge slot or off-peak window."""
    sim_attrs = coordinator.data.get("simulator_attrs", {})
    controls = coordinator.controls
    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    use_agile = (
        "Agile Output" in active_strategy
        or "Agile Export" in active_strategy
        or "Pure Agile" in active_strategy
    )

    if use_agile and not sim_attrs.get("test_override_active", False):
        is_pure_agile = "Pure Agile" in active_strategy or "Agile Import" in active_strategy
        plan_key = "t2_plan" if is_pure_agile else "t3_plan"
        today_rows = list(sim_attrs.get(plan_key, []) or [])
        tomorrow_rows = list(sim_attrs.get(f"{plan_key}_tomorrow", []) or [])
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
                return f"next charge {kw:.1f} kW at {time_lbl}"

    next_op = get_next_offpeak_start(now, get_offpeak_windows(coordinator), max_lookahead_hours=48)
    if next_op is not None:
        return f"Off-Peak at {next_op.strftime('%H:%M')}"
    return ""


async def _dispatch_inverter_intent(
    coordinator: GridIQCoordinator,
    intent: InverterIntent,
    *,
    signed_export_kw: float = 0.0,
    min_soc_pct: float = DEFAULT_HARDWARE_MIN_SOC,
) -> DispatchOutcome:
    """Execute an abstract InverterIntent and update legacy telemetry/register attributes."""
    adapter = get_active_inverter_adapter(coordinator)
    backend = adapter.adapter_id
    step_pct = adapter.capabilities.min_soc_step_pct

    snapped_soc_pct = _snap_soc(min_soc_pct, step_pct=step_pct)
    target_export_w = max(-32000, min(32000, int(round(signed_export_kw * 1000.0))))
    modbus_export_val = (0 - target_export_w) % 65536
    modbus_soc_val = snapped_soc_pct * 10

    outcome = await async_execute_inverter_intent(coordinator, intent)

    if backend == INVERTER_BACKEND_MODBUS:
        reg_display = str(modbus_export_val)
    elif backend == INVERTER_BACKEND_VICTRON_GX:
        reg_display = f"{-target_export_w}W"
    else:
        reg_display = f"{intent.intent.value}"

    coordinator.data["modbus_export_register"] = reg_display
    coordinator.data["modbus_register_attrs"] = {
        "inverter_backend": backend,
        "intent": intent.intent.value,
        "applied": outcome.applied,
        "reason_code": outcome.reason_code,
        "decision_summary": outcome.decision_summary,
        "target_export_kw": signed_export_kw,
        "signed_grid_setpoint_w": -target_export_w,
        "target_min_soc_pct": snapped_soc_pct,
        "modbus_min_soc_register": modbus_soc_val,
    }

    if 10 <= snapped_soc_pct <= 100 and (snapped_soc_pct % 5 == 0):
        coordinator.controls["ess_min_soc"] = f"{snapped_soc_pct}%"

    return outcome


def _apply_outcome_to_attrs(
    attrs: dict[str, Any],
    outcome: DispatchOutcome,
    *,
    default_summary: str,
    vebus_ok: bool = True,
    vebus_error: str = "",
) -> dict[str, Any]:
    """Attach localized decision_summary, reason_code, and hardware error visibility to attrs."""
    attrs["hardware_applied"] = outcome.applied and vebus_ok
    attrs["decision_reason_code"] = outcome.reason_code

    if not vebus_ok and vebus_error:
        attrs["decision_summary"] = vebus_error
        attrs["debug_status"] = vebus_error
        attrs["decision_reason_code"] = "grid_relay_write_failed"
    elif not outcome.applied and outcome.reason_code == "advisory_only":
        attrs["decision_summary"] = f"{default_summary} (Advisory only — no inverter control entities)"
    elif not outcome.applied:
        err_msg = outcome.decision_summary or f"Hardware command failed ({outcome.reason_code})"
        attrs["decision_summary"] = err_msg
        attrs["debug_status"] = err_msg
    else:
        attrs["decision_summary"] = default_summary

    return attrs


async def _set_vebus_grid_mode(
    coordinator: GridIQCoordinator, desired_mode: int, reason: str = ""
) -> tuple[bool, bool]:
    """Switch VE.Bus mode (1=Charger, 2=Inverter, 3=On, 4=Off) with 5s soft-stop when supported."""
    adapter = get_active_inverter_adapter(coordinator)
    backend = adapter.adapter_id

    if not adapter.capabilities.supports_island_mode:
        coordinator.data["grid_switch_debug"] = "On-Grid (Fixed)"
        coordinator.data["grid_switch_debug_attrs"] = {
            "inverter_backend": backend,
            "supports_island_mode": False,
            "read_sensor_raw": read_vebus_raw_state(coordinator),
            "read_sensor_int": None,
            "desired_mode": VEBUS_ON_GRID,
            "current_reason": reason or "Inverter does not support off-grid islanding",
            "last_transition": "N/A",
            "last_transition_time": "Never",
            "last_transition_reason": "N/A",
        }
        return True, False

    raw_pos = read_vebus_raw_state(coordinator)
    current_mode = read_vebus_mode(coordinator)

    mode_label = _VEBUS_MODE_LABELS.get(desired_mode, f"Mode {desired_mode}")
    prev_attrs = coordinator.data.get("grid_switch_debug_attrs", {})
    prev_transition = prev_attrs.get("last_transition", "None")
    prev_time = prev_attrs.get("last_transition_time", "Never")
    prev_reason = prev_attrs.get("last_transition_reason", "None")
    ok = True
    transitioned_from_offgrid = False

    if current_mode != desired_mode:
        if desired_mode in (VEBUS_OFF_GRID, 4) and current_mode not in (VEBUS_OFF_GRID, 4):
            _LOGGER.info(
                "GridIQ Soft-Stop (%s): Zeroing export for %ss before switching VE.Bus to %s",
                backend,
                SOFT_STOP_DELAY_SEC,
                mode_label,
            )
            await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason="Soft-stop zeroing export before islanding",
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            )
            await asyncio.sleep(SOFT_STOP_DELAY_SEC)

        ok = await write_vebus_mode(coordinator, desired_mode)
        if ok:
            if current_mode == VEBUS_OFF_GRID and desired_mode == VEBUS_ON_GRID:
                transitioned_from_offgrid = True
            prev_transition = f"{current_mode} -> {desired_mode} ({mode_label})"
            prev_time = str(dt_util.now().replace(microsecond=0))
            prev_reason = reason

    if desired_mode in _VEBUS_MODE_OPTIONS:
        coordinator.controls["victron_mode"] = _VEBUS_MODE_OPTIONS[desired_mode]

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


async def async_write_manual_vebus_mode(
    coordinator: GridIQCoordinator, mode_int: int
) -> bool:
    """Directly write VE.Bus mode and pause Auto Dispatch so the manual override is held."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        _LOGGER.info(
            "Ignoring VE.Bus mode write (%s) — inverter '%s' does not support islanding",
            mode_int,
            adapter.display_name,
        )
        return False

    if mode_int not in _VEBUS_MODE_LABELS:
        _LOGGER.warning("Ignoring invalid manual VE.Bus mode: %s", mode_int)
        return False

    async with coordinator._dispatch_lock:
        mode_label = _VEBUS_MODE_LABELS[mode_int]
        _LOGGER.info(
            "GridIQ Manual Override: Setting VE.Bus Mode -> %s (%s) and pausing Auto Dispatch",
            mode_int,
            mode_label,
        )
        ok, _ = await _set_vebus_grid_mode(
            coordinator, mode_int, f"Manual Override ({mode_label})"
        )

        # Pause automated dispatching without running Safe Park so the 5-min loop
        # does not overwrite the user's manual VE.Bus selection.
        coordinator.controls["dispatcher_enable"] = False
        coordinator.controls["ess_mode"] = "Stop"
        coordinator._kill_switch_parked = True

        msg = (
            f"Manual Hardware Override: VE.Bus set to {mode_label} — "
            "Auto Dispatch paused (tap Auto to resume)."
        )
        coordinator._manual_override_note = msg

        target_attrs = dict(coordinator.data.get("target_export_attrs", {}))
        target_attrs["ess_mode"] = "Stop"
        target_attrs["export_mode"] = "Manual Hardware Override"
        target_attrs["grid_connection_mode"] = mode_label
        target_attrs["decision_reason_code"] = "manual_vebus_override"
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
    snapped_soc_pct = _snap_soc(soc_pct, step_pct=adapter.capabilities.min_soc_step_pct)
    modbus_soc_val = snapped_soc_pct * 10

    async with coordinator._dispatch_lock:
        _LOGGER.info(
            "GridIQ Manual Override (%s): Setting ESS Min SoC -> %d%%",
            backend,
            snapped_soc_pct,
        )
        ok = await write_ess_min_soc(coordinator, snapped_soc_pct)
        if 10 <= snapped_soc_pct <= 100 and (snapped_soc_pct % 5 == 0):
            coordinator.controls["ess_min_soc"] = f"{snapped_soc_pct}%"

        reg_attrs = dict(coordinator.data.get("modbus_register_attrs", {}))
        reg_attrs["inverter_backend"] = backend
        reg_attrs["target_min_soc_pct"] = snapped_soc_pct
        reg_attrs["modbus_min_soc_register"] = modbus_soc_val
        coordinator.data["modbus_register_attrs"] = reg_attrs

        if not coordinator.controls.get("dispatcher_enable", True):
            msg = (
                f"Stopped (Manual Hold: ESS Min SoC @ {snapped_soc_pct}% — Auto Dispatch paused)."
            )
            coordinator._manual_override_note = msg
            target_attrs = dict(coordinator.data.get("target_export_attrs", {}))
            target_attrs["debug_status"] = msg
            target_attrs["decision_summary"] = msg
            coordinator.data["target_export_attrs"] = target_attrs

        coordinator.async_set_updated_data(coordinator.data)
        return ok


async def async_preconnect_grid(coordinator: GridIQCoordinator) -> None:
    """Pre-connect VE.Bus On-Grid 90s before a scheduled charge/export half-hour slot."""
    controls = coordinator.controls
    if not controls.get("dispatcher_enable", True):
        return
    if str(controls.get("ess_mode", "Auto")) != "Auto":
        return
    if not controls.get("off_grid_idle_enable", False):
        return

    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        return
    if read_vebus_mode(coordinator) != VEBUS_OFF_GRID:
        return

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    reason = _get_upcoming_on_grid_reason(coordinator, now, PRECONNECT_LOOKAHEAD_SEC)
    if reason:
        _LOGGER.info(
            "GridIQ %s — switching VE.Bus On-Grid early for AC-In sync", reason
        )
        await _set_vebus_grid_mode(coordinator, VEBUS_ON_GRID, reason)
        await _dispatch_inverter_intent(
            coordinator,
            InverterIntent(
                intent=InverterIntentType.SELF_USE,
                target_power_kw=0.0,
                target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                reason=reason,
            ),
            signed_export_kw=0.0,
            min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
        )


async def async_execute_dispatch(coordinator: GridIQCoordinator) -> None:
    """Evaluate operating mode, tariffs, battery state, EV draw, and phase loads."""
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    now_ms = int(now.timestamp() * 1000)
    current_hour = now.hour
    today_date = now.date()

    controls = coordinator.controls
    adapter = get_active_inverter_adapter(coordinator)
    caps = adapter.capabilities
    backend = adapter.adapter_id
    is_victron = backend in _VICTRON_BACKENDS
    soc_step = caps.min_soc_step_pct

    terminal_floor_pct = float(controls.get("min_target_soc", 20.0))
    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    prev_floor_pct = float(
        coordinator.data.get("target_export_attrs", {}).get(
            "dynamic_reserve_floor_pct", terminal_floor_pct
        )
    )

    dispatcher_enabled = bool(controls.get("dispatcher_enable", True))
    ess_mode = str(controls.get("ess_mode", "Auto"))

    # If the user re-enabled the Dispatcher switch directly while parked in Stop, resume Auto
    if (
        dispatcher_enabled
        and ess_mode == "Stop"
        and getattr(coordinator, "_kill_switch_parked", False)
    ):
        ess_mode = "Auto"
        controls["ess_mode"] = "Auto"

    # -------------------------------------------------------------------------
    # BRANCH 0: STOP / MASTER KILL SWITCH (ONE-SHOT SAFE PARK, THEN HALT WRITES)
    # -------------------------------------------------------------------------
    if (not dispatcher_enabled) or ess_mode == "Stop":
        controls["dispatcher_enable"] = False
        controls["ess_mode"] = "Stop"

        if not getattr(coordinator, "_kill_switch_parked", False):
            coordinator._manual_override_note = ""
            _LOGGER.info(
                "GridIQ Stopped (%s): Parking On-Grid (0W export, %.0f%% Min SoC) and halting writes",
                backend,
                DEFAULT_HARDWARE_MIN_SOC,
            )
            await _set_vebus_grid_mode(
                coordinator, VEBUS_ON_GRID, "GridIQ Stopped (Safe Park)"
            )
            await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SAFE_PARK,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason="GridIQ Stopped — Safe Park",
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            )
            coordinator._kill_switch_parked = True

        active_manual_soc = str(controls.get("ess_min_soc", f"{int(DEFAULT_HARDWARE_MIN_SOC)}%"))
        override_note = str(getattr(coordinator, "_manual_override_note", "") or "")
        park_msg = override_note or (
            f"Stopped — On-Grid Safe Park (0 W export, Min SoC {active_manual_soc}). "
            "Tap Auto to resume."
        )
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "inverter_capabilities": caps.to_dict(),
            "ess_mode": "Stop",
            "active_strategy_mode": active_strategy,
            "export_mode": "Manual Hardware Override" if override_note else "Stopped (Safe Park)",
            "grid_connection_mode": coordinator.data.get(
                "grid_switch_debug", "On-Grid (Writes Halted)"
            ),
            "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "hardware_applied": True,
            "decision_reason_code": "manual_vebus_override" if override_note else "kill_switch_parked",
            "decision_summary": park_msg,
            "debug_status": park_msg,
        }
        return

    # Dispatcher is active — clear manual park state so next Stop triggers a clean Safe Park
    coordinator._kill_switch_parked = False
    coordinator._manual_override_note = ""

    # Read normalized telemetry from active inverter & charger adapters
    inv_tel = read_inverter_telemetry(coordinator)
    charger_tel = read_charger_telemetry(coordinator)

    battery_size_kwh, battery_efficiency = get_effective_battery_params(coordinator)
    max_charge_rate_kw = float(controls.get("max_charge_rate", 20.0))
    current_soc_pct = (
        inv_tel.battery_soc_pct
        if inv_tel.battery_soc_pct is not None
        else coordinator.get_float(CONF_BATTERY_SOC, 50.0)
    )
    current_soc_kwh = (current_soc_pct / 100.0) * battery_size_kwh
    terminal_floor_kwh = (terminal_floor_pct / 100.0) * battery_size_kwh
    gentle_offpeak_enabled = bool(controls.get("gentle_offpeak_charging", True))
    enable_hp_quarantine = coordinator.heat_pump_enabled and bool(
        controls.get("hp_quarantine", True)
    )

    ev_power_kw = max(
        0.0,
        charger_tel.power_kw
        if charger_tel.power_kw > 0.01
        else coordinator.get_power_kw(CONF_EV_POWER, 0.0),
    )
    is_ev_actively_charging = ev_power_kw >= EV_EXPORT_FREEZE_THRESHOLD_KW
    ev_grid_funded_ac_out = bool(coordinator.data.get("ev_grid_funded_ac_out", False))

    max_phase_kw, phase_loads = coordinator.get_max_phase_kw()
    is_phase_overloaded = max_phase_kw > DEFAULT_PHASE_OVERLOAD_KW

    # -------------------------------------------------------------------------
    # BRANCH 0B: MANUAL FORCE CHARGE / FORCE EXPORT OVERRIDES
    # -------------------------------------------------------------------------
    if ess_mode == "Force Charge":
        vebus_ok, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Manual Override: Force Charge"
        )
        vebus_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Manual Force Charge."
            if not vebus_ok
            else ""
        )

        if is_phase_overloaded:
            summary = (
                f"On-Grid, manual Force Charge paused — phase load {max_phase_kw:.1f} kW "
                f"exceeds {DEFAULT_PHASE_OVERLOAD_KW:.1f} kW limit."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            )
            export_mode_lbl = "Manual Charge Paused (Overload)"
        elif current_soc_pct >= 99.5:
            summary = "On-Grid, manual Force Charge active — battery full (100%). Tap Auto to resume."
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.HOLD_BATTERY,
                    target_power_kw=0.0,
                    target_soc_pct=100.0,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=100.0,
            )
            export_mode_lbl = "Manual Force Charge (Full)"
        else:
            summary = (
                f"On-Grid, manual Force Charge to 100% (SoC {current_soc_pct:.1f}%). "
                "Tap Auto to resume schedule."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=0.0,
                    target_soc_pct=100.0,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=100.0,
            )
            export_mode_lbl = "Manual Force Charge"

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
            attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    if ess_mode == "Force Export":
        vebus_ok, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Manual Override: Force Export"
        )
        vebus_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Manual Force Export."
            if not vebus_ok
            else ""
        )

        if current_soc_pct <= DEFAULT_HARDWARE_MIN_SOC:
            manual_exp_kw = 0.0
            summary = (
                f"On-Grid, manual Force Export paused — battery at hardware minimum floor "
                f"({current_soc_pct:.1f}% ≤ {DEFAULT_HARDWARE_MIN_SOC:.0f}%). Tap Auto to resume."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            )
            export_mode_lbl = "Manual Export Paused (EV Active)"
        else:
            manual_exp_kw = round(float(DEFAULT_MAX_EXPORT_RATE_KW), 2)
            summary = (
                f"On-Grid, manual Force Export at {manual_exp_kw:.1f} kW "
                f"(SoC {current_soc_pct:.1f}% → {DEFAULT_HARDWARE_MIN_SOC:.0f}% floor). Tap Auto to resume."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_EXPORT,
                    target_power_kw=manual_exp_kw,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=manual_exp_kw,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
            attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
        )
        if from_offgrid and manual_exp_kw > 0.1:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    off_grid_idle_enabled = bool(
        caps.supports_island_mode and controls.get("off_grid_idle_enable", False)
    )

    use_agile_export = (
        "Agile Output" in active_strategy
        or "Agile Export" in active_strategy
        or "Pure Agile" in active_strategy
    )

    buy_price = float(controls.get("offpeak_buy_price", 0.066))
    sell_price = float(controls.get("flat_export_price", 0.12))
    buy_price_p = buy_price * 100.0 if buy_price < 1.0 else buy_price
    sell_price_p = sell_price * 100.0 if sell_price < 1.0 else sell_price

    idle_buffer_w = float(controls.get("idle_export_buffer", 100.0))
    idle_buffer_kw = idle_buffer_w / 1000.0

    offpeak_windows = get_offpeak_windows(coordinator)

    # -------------------------------------------------------------------------
    # BRANCH 1: FORCE CHARGE & SMART-SLOT GUARDRAILS (ALWAYS ON-GRID)
    # -------------------------------------------------------------------------
    sessions = extract_free_energy_sessions(coordinator)
    is_in_free_window = False
    is_pre_free_window = False
    free_start_dt = None
    free_end_dt = None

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

    active_offpeak_span = get_active_offpeak_span(now, offpeak_windows)
    is_native_offpeak = active_offpeak_span is not None
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_scheduled_offpeak = is_native_offpeak or coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_scheduled_offpeak = is_native_offpeak

    # Supplier-agnostic bonus slot detection (Octopus IOG sensor OR E.ON passive wallbox slot)
    smart_slot_whole_house = bool(
        coordinator.config.get(
            CONF_SMART_SLOT_WHOLE_HOUSE, DEFAULT_SMART_SLOT_WHOLE_HOUSE
        )
    )
    supplier_slot_sensor_on = coordinator.is_on(CONF_INTELLIGENT_DISPATCHING)
    smart_slot_active = bool(
        supplier_slot_sensor_on or coordinator.data.get("smart_slot_active", False)
    )
    margin_pct = float(controls.get("arbitrage_margin", 10.0))
    margin_multiplier = 1.0 + (margin_pct / 100.0)
    arbitrage_profitable = sell_price_p > (buy_price_p * margin_multiplier)

    is_smart_slot_charge = bool(
        (not is_scheduled_offpeak)
        and smart_slot_active
        and smart_slot_whole_house
        and arbitrage_profitable
    )
    is_smart_slot_ev_hold = bool(
        (not is_scheduled_offpeak)
        and smart_slot_active
        and smart_slot_whole_house
        and (not arbitrage_profitable)
        and (is_ev_actively_charging or ev_grid_funded_ac_out)
    )

    # 1A: Calendar Free Energy Window (Shared Cap across House Battery + EV)
    if is_in_free_window and free_start_dt and free_end_dt:
        free_cap_kwh = float(controls.get("free_energy_cap", 0.0))
        session_used_kwh = coordinator.get_free_energy_session_import_kwh(free_start_dt)
        free_end_lbl = free_end_dt.strftime("%H:%M")
        vebus_ok, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Force Charge: Free Energy Window"
        )
        vebus_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Free Energy."
            if not vebus_ok
            else ""
        )

        if free_cap_kwh > 0.0 and session_used_kwh >= free_cap_kwh:
            summary = (
                f"On-Grid, Free Energy cap reached ({session_used_kwh:.1f}/{free_cap_kwh:.1f} kWh — charging stopped)."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
                f"On-Grid, Free Energy capped import at {target_import_kw:.2f} kW until {free_end_lbl} "
                f"({session_used_kwh:.1f}/{free_cap_kwh:.1f} kWh used)."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=target_import_kw,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC if is_victron else 100.0,
                    reason=summary,
                ),
                signed_export_kw=-target_import_kw,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
            summary = f"On-Grid, forced charging to 100% until {free_end_lbl} (Free Energy session)."
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=0.0,
                    target_soc_pct=100.0,
                    reason=summary,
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
            attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1B: Scheduled Off-Peak Window (Gentle Bulk Ramping + Final 1h Cell-Balancing Hold)
    if is_scheduled_offpeak:
        raw_target_soc = max(
            DEFAULT_HARDWARE_MIN_SOC,
            min(float(coordinator.data.get("overnight_target_soc", 95.0)), 100.0),
        )
        snapped_target_soc = _snap_soc(raw_target_soc, step_pct=soc_step)
        vebus_ok, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Scheduled Off-Peak Charging"
        )
        vebus_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Off-Peak Charge."
            if not vebus_ok
            else ""
        )

        in_balancing_hold = False
        use_gentle_throttle = False
        target_imp_kw = 0.0
        hold_end_label = active_offpeak_span[1].strftime("%H:%M") if active_offpeak_span else ""
        bulk_end_label = ""

        # When EV is actively charging on AC-Out during Off-Peak, hold/charge directly to
        # snapped_target_soc so the house battery fills without draining into the EV.
        if (
            active_offpeak_span is not None
            and gentle_offpeak_enabled
            and caps.supports_direct_charge_kw
            and not is_ev_actively_charging
        ):
            win_start, win_end = active_offpeak_span
            total_win_hrs = (win_end - win_start).total_seconds() / 3600.0
            hold_hrs = DEFAULT_OFFPEAK_HOLD_HOURS if total_win_hrs >= 3.0 else 0.0
            bulk_end = win_end - datetime.timedelta(hours=hold_hrs)
            bulk_end_label = bulk_end.strftime("%H:%M")

            if hold_hrs > 0.0 and now >= bulk_end:
                in_balancing_hold = True
            elif current_soc_pct < (snapped_target_soc - 0.5) and not is_phase_overloaded:
                rem_bulk_hrs = max(0.25, (bulk_end - now).total_seconds() / 3600.0)
                dc_needed_kwh = max(
                    0.0, ((snapped_target_soc - current_soc_pct) / 100.0) * battery_size_kwh
                )
                batt_ac_kw = (dc_needed_kwh / battery_efficiency) / rem_bulk_hrs
                house_kw_now = max(0.0, inv_tel.home_power_kw)
                desired_grid_kw = batt_ac_kw + house_kw_now if is_victron else batt_ac_kw
                if desired_grid_kw < max_charge_rate_kw * 0.88:
                    use_gentle_throttle = True
                    target_imp_kw = round(
                        min(MAX_CAPPED_IMPORT_KW, max_charge_rate_kw, max(2.0, desired_grid_kw)),
                        2,
                    )

        coordinator.data["target_export_kw"] = 0.0
        until_end_suffix = f" until {hold_end_label}" if hold_end_label else ""
        if use_gentle_throttle:
            summary = (
                f"On-Grid, gentle off-peak charging at {target_imp_kw:.1f} kW → {snapped_target_soc}% by {bulk_end_label}."
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.FORCE_CHARGE,
                    target_power_kw=target_imp_kw,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC if is_victron else float(snapped_target_soc),
                    reason=summary,
                ),
                signed_export_kw=-target_imp_kw,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
                "target_import_kw": target_imp_kw,
            }
        else:
            already_at_target = current_soc_pct >= (snapped_target_soc - 0.5)
            intent_type = (
                InverterIntentType.HOLD_BATTERY
                if (in_balancing_hold and already_at_target)
                else InverterIntentType.FORCE_CHARGE
            )
            summary = (
                f"On-Grid, off-peak balancing hold at {snapped_target_soc}%{until_end_suffix}."
                if in_balancing_hold
                else (
                    f"On-Grid, off-peak charging to {snapped_target_soc}%{until_end_suffix} (EV active {ev_power_kw:.1f} kW)."
                    if is_ev_actively_charging
                    else f"On-Grid, scheduled off-peak charging to {snapped_target_soc}%{until_end_suffix}."
                )
            )
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=intent_type,
                    target_power_kw=0.0,
                    target_soc_pct=float(snapped_target_soc),
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=float(snapped_target_soc),
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "active_strategy_mode": active_strategy,
                "export_mode": "Off-Peak Balancing Hold" if in_balancing_hold else "Scheduled Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }

        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1C: Dynamic Supplier Smart Slot (Octopus IOG or E.ON Next Drive Smart Passive Slot)
    if is_smart_slot_charge or is_smart_slot_ev_hold:
        vebus_ok, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Dynamic Supplier Smart Slot"
        )
        vebus_err = (
            f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Smart Slot."
            if not vebus_ok
            else ""
        )

        if is_smart_slot_charge:
            summary = "On-Grid, forced charging to 100% during supplier smart slot."
            intent = InverterIntent(
                intent=InverterIntentType.FORCE_CHARGE,
                target_power_kw=0.0,
                target_soc_pct=100.0,
                reason=summary,
            )
            hold_soc = 100.0
            export_mode_lbl = "Dynamic Smart Charge"
        else:
            hold_soc = float(_snap_soc(max(terminal_floor_pct, current_soc_pct), step_pct=soc_step))
            summary = (
                f"On-Grid, holding battery at {int(round(hold_soc))}% "
                f"while EV charges in supplier smart slot ({ev_power_kw:.1f} kW)."
            )
            intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=0.0,
                target_soc_pct=hold_soc,
                reason=summary,
            )
            export_mode_lbl = "Smart Slot Battery Hold"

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
        }
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
            attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
        )
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1D: Scheduled Daytime Charge (Hybrid Peak Arbitrage Top-Up or Pure Agile JIT)
    sim_attrs = coordinator.data.get("simulator_attrs", {})
    if use_agile_export:
        is_pure_agile = "Pure Agile" in active_strategy or "Agile Import" in active_strategy
        allow_daytime_chg = is_pure_agile or bool(controls.get("peak_arbitrage_topup", False))
        if allow_daytime_chg and not sim_attrs.get("test_override_active", False):
            chg_key = "t2_charge_sched" if is_pure_agile else "t3_charge_sched"
            plan_key = "t2_plan" if is_pure_agile else "t3_plan"
            plan_tom_key = f"{plan_key}_tomorrow"
            chg_sched = sim_attrs.get(chg_key, [])
            plan_today = sim_attrs.get(plan_key, [])
            plan_tomorrow = sim_attrs.get(plan_tom_key, [])

            sched_chg_kw = 0.0
            current_chg_idx: int | None = None
            slot_limit_soc = 100.0 if is_pure_agile else 95.0
            for idx, pt in enumerate(chg_sched):
                st_ms = pt[0]
                if st_ms <= now_ms < st_ms + 1800000:
                    sched_chg_kw = max(0.0, float(pt[1]))
                    current_chg_idx = idx
                    slot_row = None
                    if idx < len(plan_today):
                        slot_row = plan_today[idx]
                    elif (idx - len(plan_today)) < len(plan_tomorrow):
                        slot_row = plan_tomorrow[idx - len(plan_today)]
                    if isinstance(slot_row, dict):
                        raw_lim = slot_row.get("limit")
                        if raw_lim not in ("", None):
                            try:
                                slot_limit_soc = float(raw_lim)
                            except (ValueError, TypeError):
                                pass
                    break

            snapped_limit_soc = _snap_soc(
                min(100.0, max(terminal_floor_pct, slot_limit_soc)),
                step_pct=soc_step,
            )
            if sched_chg_kw >= 0.5 and current_soc_pct < (snapped_limit_soc - 0.5):
                chg_horizon_phrase = (
                    _describe_active_charge_horizon(chg_sched, current_chg_idx, sched_chg_kw)
                    if current_chg_idx is not None
                    else ""
                )
                vebus_ok, from_offgrid = await _set_vebus_grid_mode(
                    coordinator,
                    VEBUS_ON_GRID,
                    f"Scheduled Peak Arbitrage Top-Up ({sched_chg_kw:.1f}kW -> {snapped_limit_soc}%)",
                )
                vebus_err = (
                    f"Holding 0 W — failed reconnecting grid relay from '{read_vebus_raw_state(coordinator)}' for Peak Top-Up."
                    if not vebus_ok
                    else ""
                )
                coordinator.data["target_export_kw"] = 0.0
                if is_phase_overloaded:
                    summary = f"On-Grid, peak top-up paused (phase overload {max_phase_kw:.1f} kW)."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.SELF_USE,
                            target_power_kw=0.0,
                            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                            reason=summary,
                        ),
                        signed_export_kw=0.0,
                        min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": "Peak Charge Paused",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                    }
                elif sched_chg_kw >= max_charge_rate_kw * 0.8 or not caps.supports_direct_charge_kw:
                    summary = f"On-Grid, peak arbitrage top-up charging to {snapped_limit_soc}%{chg_horizon_phrase}."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=0.0,
                            target_soc_pct=float(snapped_limit_soc),
                            reason=summary,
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
                        "export_mode": "Peak Arbitrage Charge",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "scheduled_charge_kw": round(sched_chg_kw, 1),
                    }
                else:
                    target_imp_kw = round(
                        min(MAX_CAPPED_IMPORT_KW, max_charge_rate_kw, sched_chg_kw), 2
                    )
                    summary = f"On-Grid, peak arbitrage top-up at {target_imp_kw:.1f} kW → {snapped_limit_soc}%{chg_horizon_phrase}."
                    outcome = await _dispatch_inverter_intent(
                        coordinator,
                        InverterIntent(
                            intent=InverterIntentType.FORCE_CHARGE,
                            target_power_kw=target_imp_kw,
                            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC if is_victron else float(snapped_limit_soc),
                            reason=summary,
                        ),
                        signed_export_kw=-target_imp_kw,
                        min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    )
                    attrs = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "inverter_capabilities": caps.to_dict(),
                        "ess_mode": "Auto",
                        "debug_status": summary,
                        "active_strategy_mode": active_strategy,
                        "export_mode": "Peak Arbitrage Charge",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "target_import_kw": target_imp_kw,
                    }

                coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
                    attrs, outcome, default_summary=summary, vebus_ok=vebus_ok, vebus_error=vebus_err
                )
                if from_offgrid:
                    coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
                return

    # -------------------------------------------------------------------------
    # BRANCH 2: DYNAMIC RESERVE RUNWAY ENGINE (NATIVE OFF-PEAK WINDOWS)
    # -------------------------------------------------------------------------
    next_native_offpeak = get_next_offpeak_start(now, offpeak_windows, max_lookahead_hours=48)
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

    house_load_forecast = coordinator.storage.data.get("hourly_load_profile", [1.0] * 24)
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

    solar_derate_pct = float(controls.get("solar_derate", 80.0)) / 100.0
    total_remaining_demand_kwh = 0.0
    total_remaining_pv_kwh = 0.0
    total_remaining_hp_load = 0.0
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
            total_remaining_demand_kwh += (float(house_load_forecast[h]) + hp_kwh) * fraction
            total_remaining_pv_kwh += pv_arr[h] * fraction
        cursor_dt = seg_end

    credited_solar_kwh = total_remaining_pv_kwh * solar_derate_pct
    unserved_demand_kwh = max(0.0, total_remaining_demand_kwh - credited_solar_kwh)
    battery_energy_required_kwh = unserved_demand_kwh / battery_efficiency

    dynamic_floor_kwh = terminal_floor_kwh + battery_energy_required_kwh
    dynamic_floor_pct = min(
        95.0, max(terminal_floor_pct, (dynamic_floor_kwh / battery_size_kwh) * 100.0)
    )

    # -------------------------------------------------------------------------
    # BRANCH 3: EXPORT ENGINE (AGILE TRAJECTORY VS FLAT SPREAD)
    # -------------------------------------------------------------------------
    target_export_kw = 0.0
    debug_status = "Preserving Battery"
    next_slot_txt = _describe_next_scheduled_slot(coordinator, now)
    next_suffix = f" · {next_slot_txt}" if next_slot_txt else ""
    decision_summary = f"On-Grid, holding battery for upcoming household demand{next_suffix}."
    current_slot_export_p = 0.0
    surplus_kwh = 0.0
    planned_target_soc_pct: float | None = None
    is_idle_anti_import_state = False

    if use_agile_export:
        is_pure_agile = "Pure Agile" in active_strategy or "Agile Import" in active_strategy
        sched_key = "t2_export_sched" if is_pure_agile else "t3_export_sched"
        soc_key = "t2_soc" if is_pure_agile else "t3_soc"

        export_schedule = sim_attrs.get(sched_key, [])
        planned_soc_trajectory = sim_attrs.get(soc_key, [])

        planned_export_kw = 0.0
        current_export_idx: int | None = None
        slot_end_ms = now_ms + 1800000

        for idx, point in enumerate(export_schedule):
            st_ms = point[0]
            et_ms = st_ms + 1800000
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
                    prog = max(0.0, min(1.0, (now_ms - st_ms) / 1800000.0))
                    planned_target_soc_pct = s0 + (prog * (s1 - s0))
                break

        exp_lookup = extract_rates_lookup(coordinator, CONF_AGILE_EXPORT_RATES)
        slot_dt_floor = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
        current_slot_export_p = exp_lookup.get(slot_dt_floor, sell_price_p)

        if planned_target_soc_pct is not None and not sim_attrs.get("test_override_active", False):
            soc_drift = abs(current_soc_pct - planned_target_soc_pct)
            if soc_drift >= REPLAN_DRIFT_THRESHOLD_PCT:
                coordinator.request_drift_replan(
                    soc_drift, current_soc_pct, planned_target_soc_pct
                )

        target_export_kw = planned_export_kw
        debug_status = "Optimal Schedule"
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
            total_house_kw = float(house_load_forecast[current_hour]) + hp_kw_now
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
            target_export_kw = idle_buffer_kw if is_victron else 0.0
            is_idle_anti_import_state = True
            debug_status = (
                f"Idle Anti-Import ({int(idle_buffer_w)}W)"
                if is_victron
                else "Self-Use (Idle)"
            )
            decision_summary = (
                f"On-Grid, holding — waiting for higher-value export slot "
                f"(current {current_slot_export_p:.1f}p, SoC {current_soc_pct:.1f}%){next_suffix}."
            )
    else:
        current_slot_export_p = sell_price_p
        if now >= horizon_dt:
            vebus_ok, _ = await _set_vebus_grid_mode(coordinator, VEBUS_ON_GRID, "Past Horizon")
            summary = "On-Grid, past horizon (0 kW export)."
            outcome = await _dispatch_inverter_intent(
                coordinator,
                InverterIntent(
                    intent=InverterIntentType.SELF_USE,
                    target_power_kw=0.0,
                    target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
                    reason=summary,
                ),
                signed_export_kw=0.0,
                min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            )
            attrs = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "inverter_capabilities": caps.to_dict(),
                "ess_mode": "Auto",
                "debug_status": summary,
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(dynamic_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }
            coordinator.data["target_export_kw"] = 0.0
            coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
                attrs, outcome, default_summary=summary, vebus_ok=vebus_ok
            )
            return

        surplus_kwh = max(
            0.0, current_soc_kwh - ((dynamic_floor_pct / 100.0) * battery_size_kwh)
        )
        background_rate_kw = (surplus_kwh / hours_to_recharge) if surplus_kwh > 0 else 0.0
        spread_hourly = coordinator.data.get("solar_spreading_attrs", {}).get(
            "hourly_rates", [0.0] * 24
        )
        spread_kw = float(spread_hourly[current_hour]) if len(spread_hourly) == 24 else 0.0
        target_export_kw = background_rate_kw + spread_kw

        if target_export_kw <= 0.001 and current_soc_pct > dynamic_floor_pct:
            target_export_kw = idle_buffer_kw if is_victron else 0.0
            is_idle_anti_import_state = True
            debug_status = (
                f"Flat Idle Anti-Import ({int(idle_buffer_w)}W)"
                if is_victron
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
    pv_now_kw = raw_pv_today[current_hour]
    load_now_kw = float(house_load_forecast[current_hour])

    if current_soc_pct >= 98.0 and pv_now_kw > load_now_kw:
        solar_excess_kw = pv_now_kw - load_now_kw
        if solar_excess_kw > idle_buffer_kw:
            target_export_kw = max(target_export_kw, solar_excess_kw)
            is_idle_anti_import_state = False
            debug_status = "Spill Guard (Exporting PV Surplus)"
            decision_summary = (
                f"On-Grid, battery full ({current_soc_pct:.1f}%) — exporting {target_export_kw:.1f} kW PV surplus."
            )

    if current_soc_pct <= DEFAULT_HARDWARE_MIN_SOC:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = "Hardware Min SoC Protection (On-Grid)"
        decision_summary = (
            f"On-Grid, holding — battery at hardware minimum floor ({current_soc_pct:.1f}% ≤ {DEFAULT_HARDWARE_MIN_SOC:.0f}%){next_suffix}."
        )
    elif current_soc_pct <= dynamic_floor_pct:
        target_export_kw = idle_buffer_kw if is_victron else 0.0
        is_idle_anti_import_state = True
        debug_status = (
            f"Runway Anti-Import ({int(idle_buffer_w)}W)"
            if is_victron
            else f"Holding (Runway Floor {dynamic_floor_pct:.1f}%)"
        )
        decision_summary = (
            f"On-Grid, holding battery ({current_soc_pct:.1f}% at {dynamic_floor_pct:.1f}% runway floor){next_suffix}."
        )

    # Universal Passive EV Export Freeze (triggered strictly by live ev_power_kw >= 0.5 kW)
    if is_ev_actively_charging:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = f"Export Frozen (EV Charging {ev_power_kw:.1f}kW)"
        decision_summary = (
            f"On-Grid, export frozen while EV is actively charging ({ev_power_kw:.1f} kW)."
        )

    desired_vebus_mode = VEBUS_ON_GRID
    grid_mode_reason = (
        f"EV Charging Active ({ev_power_kw:.1f}kW — On-Grid Export Frozen)"
        if is_ev_actively_charging
        else "Active Grid Export / On-Grid Mode"
    )

    if is_idle_anti_import_state and off_grid_idle_enabled:
        upcoming_on_grid = _get_upcoming_on_grid_reason(
            coordinator, now, PRECONNECT_LOOKAHEAD_SEC
        )
        if is_phase_overloaded:
            desired_vebus_mode = VEBUS_ON_GRID
            grid_mode_reason = (
                f"Phase Overload Fallback ({max_phase_kw:.2f}kW > {DEFAULT_PHASE_OVERLOAD_KW}kW)"
            )
            target_export_kw = idle_buffer_kw if is_victron else 0.0
            debug_status = f"On-Grid Overload Guard ({max_phase_kw:.1f}kW > 7kW)"
            decision_summary = (
                f"On-Grid — phase load {max_phase_kw:.1f} kW exceeds "
                f"{DEFAULT_PHASE_OVERLOAD_KW:.1f} kW off-grid threshold."
            )
        elif upcoming_on_grid:
            desired_vebus_mode = VEBUS_ON_GRID
            grid_mode_reason = upcoming_on_grid
            target_export_kw = 0.0
            debug_status = upcoming_on_grid
            decision_summary = f"On-Grid — {upcoming_on_grid}."
        else:
            desired_vebus_mode = VEBUS_OFF_GRID
            grid_mode_reason = "Off-Grid Idle Mode Active (Zero Grid Import)"
            target_export_kw = 0.0
            debug_status = "Off-Grid Islanded (Zero Import)"
            until_txt = next_slot_txt or recharge_label
            decision_summary = f"Off-Grid (0 W) — zero-import idle until {until_txt}."
    elif is_idle_anti_import_state and caps.supports_island_mode and not off_grid_idle_enabled:
        grid_mode_reason = f"Off-Grid Switch OFF (Holding {int(idle_buffer_w)}W Buffer)"

    vebus_ok, from_offgrid = await _set_vebus_grid_mode(
        coordinator, desired_vebus_mode, grid_mode_reason
    )
    vebus_err = (
        f"Holding 0 W — failed switching grid relay from '{read_vebus_raw_state(coordinator)}' "
        f"to '{_VEBUS_MODE_LABELS.get(desired_vebus_mode, desired_vebus_mode)}'."
        if not vebus_ok
        else ""
    )

    final_export_kw = round(max(0.0, min(target_export_kw, DEFAULT_MAX_EXPORT_RATE_KW)), 2)

    # Select abstract InverterIntent based on island state & export target
    if desired_vebus_mode == VEBUS_OFF_GRID and caps.supports_island_mode:
        final_intent = InverterIntent(
            intent=InverterIntentType.ISLAND_OFF_GRID,
            target_power_kw=0.0,
            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            reason=decision_summary,
        )
    elif is_idle_anti_import_state and not is_victron:
        final_intent = InverterIntent(
            intent=InverterIntentType.SELF_USE,
            target_power_kw=0.0,
            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            reason=decision_summary,
        )
    elif final_export_kw > 0.001:
        final_intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=final_export_kw,
            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            reason=decision_summary,
        )
    else:
        final_intent = InverterIntent(
            intent=InverterIntentType.SELF_USE,
            target_power_kw=0.0,
            target_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
            reason=decision_summary,
        )

    outcome = await _dispatch_inverter_intent(
        coordinator,
        final_intent,
        signed_export_kw=final_export_kw,
        min_soc_pct=DEFAULT_HARDWARE_MIN_SOC,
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
                if desired_vebus_mode == VEBUS_OFF_GRID
                else ("Dynamic Agile Prioritized" if use_agile_export else "Flat Spread")
            )
        ),
        "grid_connection_mode": (
            "Off-Grid (Inverter Only)" if desired_vebus_mode == VEBUS_OFF_GRID else "On-Grid"
        ),
        "max_phase_load_kw": round(max_phase_kw, 2),
        "phase_loads_kw": phase_loads,
        "current_agile_export_rate_p": round(current_slot_export_p, 2),
        "planned_soc": planned_soc_val,
        "trajectory_drift": drift_val,
        "dynamic_reserve_floor_pct": round(dynamic_floor_pct, 1),
        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
        "runway_hours_remaining": round(hours_to_recharge, 1),
        "runway_horizon_target": recharge_label,
        "remaining_house_demand_kwh": round(total_remaining_demand_kwh, 2),
        "credited_solar_kwh": round(credited_solar_kwh, 2),
        "debug_hp_quarantine_kwh": round(total_remaining_hp_load, 2),
        "debug_hp_quarantine_active": enable_hp_quarantine,
        "ev_export_freeze_active": is_ev_actively_charging,
        "debug_status": debug_status,
    }

    coordinator.data["target_export_kw"] = final_export_kw
    coordinator.data["target_export_attrs"] = _apply_outcome_to_attrs(
        attrs, outcome, default_summary=decision_summary, vebus_ok=vebus_ok, vebus_error=vebus_err
    )

    if from_offgrid and final_export_kw > 0.1:
        coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
