"""Real-time battery export dispatcher and multi-inverter ESS controller."""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_BATTERY_SOC,
    CONF_EV_POWER,
    CONF_HOME_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_OFFPEAK_SCHEDULE,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    DEFAULT_HARDWARE_MIN_SOC,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_PHASE_OVERLOAD_KW,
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
    get_inverter_backend,
    read_vebus_mode,
    read_vebus_raw_state,
    write_ess_grid_setpoint,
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


def _snap_soc_5pct(soc_pct: float) -> int:
    """Clamp SoC to 0-100% and round to the nearest 5% step accepted by Victron ESS."""
    clamped = max(0.0, min(100.0, float(soc_pct)))
    return int(round(clamped / 5.0) * 5)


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


async def _set_ess_setpoints(
    coordinator: GridIQCoordinator, target_export_kw: float, target_min_soc_pct: float
) -> None:
    """Dispatch ESS Grid Setpoint and 5%-stepped Minimum SoC via active inverter backend."""
    backend = get_inverter_backend(coordinator)
    target_export_w = max(-32000, min(32000, int(round(target_export_kw * 1000.0))))
    modbus_export_val = (0 - target_export_w) % 65536
    snapped_soc_pct = _snap_soc_5pct(target_min_soc_pct)
    modbus_soc_val = snapped_soc_pct * 10

    coordinator.data["modbus_export_register"] = (
        f"{-target_export_w}W" if backend == "victron_gx" else str(modbus_export_val)
    )
    coordinator.data["modbus_register_attrs"] = {
        "inverter_backend": backend,
        "target_export_kw": target_export_kw,
        "signed_grid_setpoint_w": -target_export_w,
        "target_min_soc_pct": snapped_soc_pct,
        "modbus_min_soc_register": modbus_soc_val,
    }
    if 10 <= snapped_soc_pct <= 100:
        coordinator.controls["ess_min_soc"] = f"{snapped_soc_pct}%"

    await write_ess_grid_setpoint(coordinator, target_export_kw)
    await write_ess_min_soc(coordinator, snapped_soc_pct)


async def _set_vebus_grid_mode(
    coordinator: GridIQCoordinator, desired_mode: int, reason: str = ""
) -> tuple[bool, bool]:
    """Switch VE.Bus mode (1=Charger, 2=Inverter, 3=On, 4=Off) with 5s soft-stop."""
    backend = get_inverter_backend(coordinator)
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
            await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)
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
        "read_sensor_raw": raw_pos,
        "read_sensor_int": current_mode,
        "desired_mode": desired_mode,
        "current_reason": reason,
        "last_transition": prev_transition,
        "last_transition_time": prev_time,
        "last_transition_reason": prev_reason,
    }
    return ok, transitioned_from_offgrid


async def async_write_manual_vebus_mode(
    coordinator: GridIQCoordinator, mode_int: int
) -> bool:
    """Directly write VE.Bus mode from the native Victron Inverter Mode select."""
    if mode_int not in _VEBUS_MODE_LABELS:
        _LOGGER.warning("Ignoring invalid manual VE.Bus mode: %s", mode_int)
        return False

    async with coordinator._dispatch_lock:
        mode_label = _VEBUS_MODE_LABELS[mode_int]
        _LOGGER.info(
            "GridIQ Manual Override: Setting VE.Bus Mode -> %s (%s)",
            mode_int,
            mode_label,
        )
        ok, _ = await _set_vebus_grid_mode(
            coordinator, mode_int, f"Manual Override ({mode_label})"
        )
        coordinator.async_set_updated_data(coordinator.data)
        return ok


async def async_write_manual_min_soc(
    coordinator: GridIQCoordinator, soc_pct: float
) -> bool:
    """Directly write 5%-stepped ESS Minimum SoC from the native select."""
    snapped_soc_pct = _snap_soc_5pct(soc_pct)
    modbus_soc_val = snapped_soc_pct * 10
    backend = get_inverter_backend(coordinator)

    async with coordinator._dispatch_lock:
        _LOGGER.info(
            "GridIQ Manual Override (%s): Setting ESS Min SoC -> %d%%",
            backend,
            snapped_soc_pct,
        )
        ok = await write_ess_min_soc(coordinator, snapped_soc_pct)
        if 10 <= snapped_soc_pct <= 100:
            coordinator.controls["ess_min_soc"] = f"{snapped_soc_pct}%"

        reg_attrs = dict(coordinator.data.get("modbus_register_attrs", {}))
        reg_attrs["inverter_backend"] = backend
        reg_attrs["target_min_soc_pct"] = snapped_soc_pct
        reg_attrs["modbus_min_soc_register"] = modbus_soc_val
        coordinator.data["modbus_register_attrs"] = reg_attrs

        if not coordinator.controls.get("dispatcher_enable", True):
            target_attrs = dict(coordinator.data.get("target_export_attrs", {}))
            target_attrs["debug_status"] = (
                f"Disabled (Manual Override: ESS Min SoC @ {snapped_soc_pct}% — Auto Dispatch Halted)"
            )
            coordinator.data["target_export_attrs"] = target_attrs

        coordinator.async_set_updated_data(coordinator.data)
        return ok


async def async_preconnect_grid(coordinator: GridIQCoordinator) -> None:
    """Pre-connect VE.Bus On-Grid 90s before a scheduled charge/export half-hour slot."""
    controls = coordinator.controls
    if not controls.get("dispatcher_enable", True):
        return
    if not controls.get("off_grid_idle_enable", False):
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
        await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)


async def async_execute_dispatch(coordinator: GridIQCoordinator) -> None:
    """Evaluate tariffs, battery state, EV draw, and phase loads to dispatch ESS commands."""
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    now_ms = int(now.timestamp() * 1000)
    current_hour = now.hour
    today_date = now.date()

    controls = coordinator.controls
    backend = get_inverter_backend(coordinator)
    terminal_floor_pct = float(controls.get("min_target_soc", 20.0))
    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    prev_floor_pct = float(
        coordinator.data.get("target_export_attrs", {}).get(
            "dynamic_reserve_floor_pct", terminal_floor_pct
        )
    )

    # -------------------------------------------------------------------------
    # BRANCH 0: MASTER KILL SWITCH (ONE-SHOT SAFE PARK, THEN HALT WRITES)
    # -------------------------------------------------------------------------
    if not controls.get("dispatcher_enable", True):
        if not getattr(coordinator, "_kill_switch_parked", False):
            _LOGGER.info(
                "GridIQ Kill Switch OFF (%s): Parking On-Grid (0W export, %.0f%% Min SoC) and halting writes",
                backend,
                DEFAULT_HARDWARE_MIN_SOC,
            )
            await _set_vebus_grid_mode(
                coordinator, VEBUS_ON_GRID, "Master Kill Switch OFF (Safe Park)"
            )
            await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)
            coordinator._kill_switch_parked = True

        active_manual_soc = str(controls.get("ess_min_soc", f"{int(DEFAULT_HARDWARE_MIN_SOC)}%"))
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "active_strategy_mode": active_strategy,
            "export_mode": "Disabled (Kill Switch)",
            "grid_connection_mode": coordinator.data.get(
                "grid_switch_debug", "On-Grid (Writes Halted)"
            ),
            "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            "debug_status": (
                f"Disabled (Manual Park: ESS Min SoC @ {active_manual_soc} — Auto Dispatch Halted)"
            ),
        }
        return

    # Dispatcher is active — re-arm one-shot safe park for next kill-switch toggle
    coordinator._kill_switch_parked = False

    battery_size_kwh, battery_efficiency = get_effective_battery_params(coordinator)
    max_charge_rate_kw = float(controls.get("max_charge_rate", 20.0))
    current_soc_pct = coordinator.get_float(CONF_BATTERY_SOC, 50.0)
    current_soc_kwh = (current_soc_pct / 100.0) * battery_size_kwh
    terminal_floor_kwh = (terminal_floor_pct / 100.0) * battery_size_kwh
    gentle_offpeak_enabled = bool(controls.get("gentle_offpeak_charging", True))
    enable_hp_quarantine = coordinator.heat_pump_enabled and bool(
        controls.get("hp_quarantine", True)
    )

    ev_power_kw = max(0.0, coordinator.get_power_kw(CONF_EV_POWER, 0.0))
    is_ev_actively_charging = ev_power_kw >= EV_EXPORT_FREEZE_THRESHOLD_KW

    max_phase_kw, phase_loads = coordinator.get_max_phase_kw()
    is_phase_overloaded = max_phase_kw > DEFAULT_PHASE_OVERLOAD_KW
    off_grid_idle_enabled = bool(controls.get("off_grid_idle_enable", False))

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
    # BRANCH 1: FORCE CHARGE GUARDRAILS (ALWAYS ON-GRID)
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

    octopus_is_offpeak = coordinator.is_on(CONF_INTELLIGENT_DISPATCHING)
    margin_pct = float(controls.get("arbitrage_margin", 10.0))
    margin_multiplier = 1.0 + (margin_pct / 100.0)
    is_arbitrage_active = (
        (not is_scheduled_offpeak)
        and octopus_is_offpeak
        and (sell_price_p > (buy_price_p * margin_multiplier) or is_ev_actively_charging)
    )

    # 1A: Calendar Free Energy Window (Shared Cap across House Battery + EV)
    if is_in_free_window and free_start_dt and free_end_dt:
        free_cap_kwh = float(controls.get("free_energy_cap", 0.0))
        session_used_kwh = coordinator.get_free_energy_session_import_kwh(free_start_dt)
        _, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Force Charge: Free Energy Window"
        )

        if free_cap_kwh > 0.0 and session_used_kwh >= free_cap_kwh:
            coordinator.data["target_export_kw"] = 0.0
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": (
                    f"Free Energy Cap Reached ({session_used_kwh:.1f}/{free_cap_kwh:.1f}kWh — Charging Stopped)"
                ),
                "active_strategy_mode": active_strategy,
                "export_mode": "Free Energy Cap Reached",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "free_energy_import_cap_kwh": free_cap_kwh,
                "free_energy_session_used_kwh": session_used_kwh,
            }
            await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)
        elif free_cap_kwh > 0.0:
            rem_cap_kwh = max(0.0, (free_cap_kwh * FREE_ENERGY_SAFETY_MARGIN) - session_used_kwh)
            rem_hrs = max(0.0833, (free_end_dt - now).total_seconds() / 3600.0)
            target_import_kw = round(
                min(MAX_CAPPED_IMPORT_KW, rem_cap_kwh / rem_hrs),
                2,
            )
            coordinator.data["target_export_kw"] = 0.0
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": (
                    f"Free Energy Capped Import ({target_import_kw:.2f}kW · "
                    f"{session_used_kwh:.1f}/{free_cap_kwh:.1f}kWh Used)"
                ),
                "active_strategy_mode": active_strategy,
                "export_mode": "Capped Free Energy Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "free_energy_import_cap_kwh": free_cap_kwh,
                "free_energy_session_used_kwh": session_used_kwh,
                "target_import_kw": target_import_kw,
            }
            await _set_ess_setpoints(coordinator, -target_import_kw, DEFAULT_HARDWARE_MIN_SOC)
        else:
            coordinator.data["target_export_kw"] = 0.0
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": "Forced Charge (Free Energy Window - Uncapped 100%)",
                "active_strategy_mode": active_strategy,
                "export_mode": "Force Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }
            await _set_ess_setpoints(coordinator, 0.0, 100.0)
        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1B: Scheduled Off-Peak Window (Gentle Bulk Ramping + Final 1h Cell-Balancing Hold)
    if is_scheduled_offpeak:
        raw_target_soc = max(
            DEFAULT_HARDWARE_MIN_SOC,
            min(float(coordinator.data.get("overnight_target_soc", 95.0)), 100.0),
        )
        snapped_target_soc = _snap_soc_5pct(raw_target_soc)
        _, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Scheduled Off-Peak Charging"
        )

        in_balancing_hold = False
        use_gentle_throttle = False
        target_imp_kw = 0.0
        hold_end_label = ""
        bulk_end_label = ""

        # When EV is actively charging on AC-Out during Off-Peak, hold ESS Min SoC at
        # snapped_target_soc directly so the house battery fills/holds without draining into the EV.
        if (
            active_offpeak_span is not None
            and gentle_offpeak_enabled
            and not is_ev_actively_charging
        ):
            win_start, win_end = active_offpeak_span
            total_win_hrs = (win_end - win_start).total_seconds() / 3600.0
            hold_hrs = DEFAULT_OFFPEAK_HOLD_HOURS if total_win_hrs >= 3.0 else 0.0
            bulk_end = win_end - datetime.timedelta(hours=hold_hrs)
            hold_end_label = win_end.strftime("%H:%M")
            bulk_end_label = bulk_end.strftime("%H:%M")

            if hold_hrs > 0.0 and now >= bulk_end:
                in_balancing_hold = True
            elif current_soc_pct < (snapped_target_soc - 0.5) and not is_phase_overloaded:
                rem_bulk_hrs = max(0.25, (bulk_end - now).total_seconds() / 3600.0)
                dc_needed_kwh = max(
                    0.0, ((snapped_target_soc - current_soc_pct) / 100.0) * battery_size_kwh
                )
                batt_ac_kw = (dc_needed_kwh / battery_efficiency) / rem_bulk_hrs
                house_kw_now = max(0.0, coordinator.get_power_kw(CONF_HOME_POWER, 0.0))
                desired_grid_kw = batt_ac_kw + house_kw_now
                if desired_grid_kw < max_charge_rate_kw * 0.88:
                    use_gentle_throttle = True
                    target_imp_kw = round(
                        min(MAX_CAPPED_IMPORT_KW, max_charge_rate_kw, max(2.0, desired_grid_kw)),
                        2,
                    )

        coordinator.data["target_export_kw"] = 0.0
        if use_gentle_throttle:
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": (
                    f"Gentle Off-Peak Charge ({target_imp_kw:.1f}kW -> {snapped_target_soc}% by {bulk_end_label})"
                ),
                "active_strategy_mode": active_strategy,
                "export_mode": "Gentle Off-Peak Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                "target_import_kw": target_imp_kw,
            }
            await _set_ess_setpoints(coordinator, -target_imp_kw, DEFAULT_HARDWARE_MIN_SOC)
        else:
            status_msg = (
                f"Off-Peak Balancing Hold ({snapped_target_soc}% until {hold_end_label})"
                if in_balancing_hold
                else (
                    f"Scheduled Off-Peak Charge ({snapped_target_soc}% · EV Active {ev_power_kw:.1f}kW)"
                    if is_ev_actively_charging
                    else f"Scheduled Off-Peak Charge ({snapped_target_soc}%)"
                )
            )
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": status_msg,
                "active_strategy_mode": active_strategy,
                "export_mode": "Off-Peak Balancing Hold" if in_balancing_hold else "Scheduled Charge",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(terminal_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }
            await _set_ess_setpoints(coordinator, 0.0, snapped_target_soc)

        if from_offgrid:
            coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
        return

    # 1C: Dynamic Intelligent Dispatching Slot (Always fills house battery to 100%)
    if is_arbitrage_active:
        _, from_offgrid = await _set_vebus_grid_mode(
            coordinator, VEBUS_ON_GRID, "Dynamic Smart Charge Slot"
        )
        coordinator.data["target_export_kw"] = 0.0
        coordinator.data["target_export_attrs"] = {
            "last_calculated": str(now),
            "inverter_backend": backend,
            "debug_status": "Forced Charge (Dynamic Smart Slot - 100%)",
            "active_strategy_mode": active_strategy,
            "export_mode": "Dynamic Smart Charge",
            "grid_connection_mode": "On-Grid",
            "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
            "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
        }
        await _set_ess_setpoints(coordinator, 0.0, 100.0)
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
            slot_limit_soc = 100.0 if is_pure_agile else 95.0
            for idx, pt in enumerate(chg_sched):
                st_ms = pt[0]
                if st_ms <= now_ms < st_ms + 1800000:
                    sched_chg_kw = max(0.0, float(pt[1]))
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

            snapped_limit_soc = _snap_soc_5pct(min(100.0, max(terminal_floor_pct, slot_limit_soc)))
            if sched_chg_kw >= 0.5 and current_soc_pct < (snapped_limit_soc - 0.5):
                _, from_offgrid = await _set_vebus_grid_mode(
                    coordinator,
                    VEBUS_ON_GRID,
                    f"Scheduled Peak Arbitrage Top-Up ({sched_chg_kw:.1f}kW -> {snapped_limit_soc}%)",
                )
                coordinator.data["target_export_kw"] = 0.0
                if is_phase_overloaded:
                    coordinator.data["target_export_attrs"] = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "debug_status": f"Peak Top-Up Paused (Phase Overload {max_phase_kw:.1f}kW)",
                        "active_strategy_mode": active_strategy,
                        "export_mode": "Peak Charge Paused",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                    }
                    await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)
                elif sched_chg_kw >= max_charge_rate_kw * 0.8:
                    coordinator.data["target_export_attrs"] = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "debug_status": f"Peak Arbitrage Top-Up (Charging to {snapped_limit_soc}%)",
                        "active_strategy_mode": active_strategy,
                        "export_mode": "Peak Arbitrage Charge",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "scheduled_charge_kw": round(sched_chg_kw, 1),
                    }
                    await _set_ess_setpoints(coordinator, 0.0, snapped_limit_soc)
                else:
                    target_imp_kw = round(
                        min(MAX_CAPPED_IMPORT_KW, max_charge_rate_kw, sched_chg_kw), 2
                    )
                    coordinator.data["target_export_attrs"] = {
                        "last_calculated": str(now),
                        "inverter_backend": backend,
                        "debug_status": f"Peak Arbitrage Top-Up ({target_imp_kw:.1f}kW -> {snapped_limit_soc}%)",
                        "active_strategy_mode": active_strategy,
                        "export_mode": "Peak Arbitrage Charge",
                        "grid_connection_mode": "On-Grid",
                        "dynamic_reserve_floor_pct": round(prev_floor_pct, 1),
                        "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
                        "target_import_kw": target_imp_kw,
                    }
                    await _set_ess_setpoints(coordinator, -target_imp_kw, DEFAULT_HARDWARE_MIN_SOC)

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
        slot_end_ms = now_ms + 1800000

        for idx, point in enumerate(export_schedule):
            st_ms = point[0]
            et_ms = st_ms + 1800000
            if st_ms <= now_ms < et_ms:
                raw_kw = float(point[1])
                planned_export_kw = abs(raw_kw) if raw_kw < 0.0 else 0.0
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

            if max_allowable_kw < planned_export_kw:
                target_export_kw = max_allowable_kw
                debug_status = f"Throttled (Runway Floor: {target_export_kw:.1f}kW)"
            else:
                target_export_kw = planned_export_kw
                debug_status = "Optimal Schedule (Discharging)"

        if target_export_kw <= 0.001 and current_soc_pct > dynamic_floor_pct:
            target_export_kw = idle_buffer_kw
            is_idle_anti_import_state = True
            debug_status = f"Idle Anti-Import ({int(idle_buffer_w)}W)"
    else:
        current_slot_export_p = sell_price_p
        if now >= horizon_dt:
            await _set_vebus_grid_mode(coordinator, VEBUS_ON_GRID, "Past Horizon")
            coordinator.data["target_export_kw"] = 0.0
            coordinator.data["target_export_attrs"] = {
                "last_calculated": str(now),
                "inverter_backend": backend,
                "debug_status": "Past Horizon (0kW Export)",
                "grid_connection_mode": "On-Grid",
                "dynamic_reserve_floor_pct": round(dynamic_floor_pct, 1),
                "terminal_reserve_floor_pct": round(terminal_floor_pct, 1),
            }
            await _set_ess_setpoints(coordinator, 0.0, DEFAULT_HARDWARE_MIN_SOC)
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
            target_export_kw = idle_buffer_kw
            is_idle_anti_import_state = True
            debug_status = f"Flat Idle Anti-Import ({int(idle_buffer_w)}W)"
        else:
            debug_status = f"Flat Export ({target_export_kw:.1f}kW)"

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

    if current_soc_pct <= DEFAULT_HARDWARE_MIN_SOC:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = "Hardware Min SoC Protection (On-Grid)"
    elif current_soc_pct <= dynamic_floor_pct:
        target_export_kw = idle_buffer_kw
        is_idle_anti_import_state = True
        debug_status = f"Runway Anti-Import ({int(idle_buffer_w)}W)"

    # Universal Passive EV Export Freeze (triggered strictly by live ev_power_kw >= 0.5 kW;
    # leaves ESS Min SoC at hardware floor so house battery/solar cover AC-Out Boost first)
    if is_ev_actively_charging:
        target_export_kw = 0.0
        is_idle_anti_import_state = False
        debug_status = f"Export Frozen (EV Charging {ev_power_kw:.1f}kW)"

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
            target_export_kw = idle_buffer_kw
            debug_status = f"On-Grid Overload Guard ({max_phase_kw:.1f}kW > 7kW)"
        elif upcoming_on_grid:
            desired_vebus_mode = VEBUS_ON_GRID
            grid_mode_reason = upcoming_on_grid
            target_export_kw = 0.0
            debug_status = upcoming_on_grid
        else:
            desired_vebus_mode = VEBUS_OFF_GRID
            grid_mode_reason = "Off-Grid Idle Mode Active (Zero Grid Import)"
            target_export_kw = 0.0
            debug_status = "Off-Grid Islanded (Zero Import)"
    elif is_idle_anti_import_state and not off_grid_idle_enabled:
        grid_mode_reason = f"Off-Grid Switch OFF (Holding {int(idle_buffer_w)}W Buffer)"

    _, from_offgrid = await _set_vebus_grid_mode(coordinator, desired_vebus_mode, grid_mode_reason)

    final_export_kw = round(max(0.0, min(target_export_kw, DEFAULT_MAX_EXPORT_RATE_KW)), 2)
    planned_soc_val = (
        round(planned_target_soc_pct, 1) if planned_target_soc_pct is not None else None
    )
    drift_val = round(current_soc_pct - planned_soc_val, 1) if planned_soc_val is not None else None

    coordinator.data["target_export_kw"] = final_export_kw
    coordinator.data["target_export_attrs"] = {
        "last_calculated": str(now),
        "inverter_backend": backend,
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

    await _set_ess_setpoints(coordinator, final_export_kw, DEFAULT_HARDWARE_MIN_SOC)
    if from_offgrid and final_export_kw > 0.1:
        coordinator.schedule_post_connect_dispatch(POST_CONNECT_REASSERT_SEC)
