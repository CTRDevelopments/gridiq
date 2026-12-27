"""Domestic Hot Water (DHW) cost optimizer and hardware-agnostic boost trigger."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import HeatPumpIntent, HeatPumpIntentType
from ..adapters.registry import resolve_heatpump_adapter
from ..const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_MINS,
    CONF_DIVERTER_BOOST_TARGET,
    CONF_DIVERTER_EXPORT_GUARD,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    DEFAULT_DIVERTER_BOOST_MINS,
    DEFAULT_DIVERTER_EXPORT_GUARD,
    DEFAULT_DIVERTER_BOOST_TARGET,
    DEFAULT_HEATPUMP_MODEL,
)
from .heatpump_profiles import get_heatpump_profile
from .helpers import (
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    is_dt_in_offpeak,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_FIXED_DHW_SLOTS: dict[str, tuple[int, float, str]] = {
    "Morning (06:00)": (6, 2.8, "Heat Pump (Scheduled 06:00)"),
    "Midday (13:00)": (13, 4.0, "Heat Pump (Scheduled 13:00)"),
    "Evening (17:00)": (17, 3.2, "Heat Pump (Scheduled 17:00)"),
}


def _resolve_offpeak_dhw_start(
    coordinator: GridIQCoordinator, duration_mins: int
) -> str:
    """Pick an optimal start HH:MM:SS inside the user's configured off-peak period."""
    now = dt_util.now().replace(tzinfo=None)
    windows = get_offpeak_windows(coordinator)
    span = get_active_offpeak_span(now, windows)
    if span is None:
        nxt = get_next_offpeak_start(now, windows, max_lookahead_hours=48)
        if nxt is not None:
            span = get_active_offpeak_span(nxt, windows)

    if span is None:
        return "02:00:00"

    win_start, win_end = span
    run_mins = max(30, duration_mins)
    # Aim to finish ~30 minutes before off-peak ends, clamped to window start
    ideal_start = win_end - datetime.timedelta(minutes=run_mins + 30)
    chosen_start = max(win_start, ideal_start)
    if chosen_start >= win_end:
        chosen_start = win_start
    return chosen_start.strftime("%H:%M:00")


async def async_run_dhw_optimizer(coordinator: GridIQCoordinator) -> None:
    """Compare Heat Pump / Diverter DHW costs or model an autonomous DHW timer schedule."""
    controls = coordinator.controls
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    profile = get_heatpump_profile(
        str(controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL))
    )

    from .plan_overrides import get_active_plan_override

    _ov_dhw = get_active_plan_override(coordinator)
    if _ov_dhw and _ov_dhw.get("pause_dhw"):
        coordinator.data["dhw_result"] = "Paused (Away)"
        coordinator.data["dhw_result_attrs"] = {
            "recommended_method": "Paused (Holiday / Away Override)",
            "recommended_start": None,
            "plan_override": _ov_dhw.get("label"),
        }
        return

    schedule_mode = str(controls.get("hp_dhw_schedule", "Auto (Optimizer)"))
    vol_liters = float(controls.get("dhw_volume", 300.0))
    target_temp = float(controls.get("dhw_setpoint", 50.0))

    has_cylinder_sensor = telemetry.dhw_temp_c is not None
    if has_cylinder_sensor and telemetry.dhw_temp_c is not None:
        current_temp = telemetry.dhw_temp_c
    else:
        fallback_temp = min(35.0, max(20.0, target_temp - 15.0))
        current_temp = (
            coordinator.get_float(CONF_DHW_CYLINDER_TEMP, fallback_temp)
            if coordinator.get_entity_id(CONF_DHW_CYLINDER_TEMP)
            else fallback_temp
        )

    from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity

    diverter_available = caps.supports_diverter_boost or bool(
        resolve_effective_diverter_power_entity(coordinator.config)
    )
    prev_attrs = dict(coordinator.data.get("dhw_result_attrs") or {})

    # Separate / gas / immersion-only water heating: exclude DHW from heat pump load
    if schedule_mode == "None / Separate":
        attrs: dict[str, Any] = {
            "winning_strategy": "None / Separate Water Heater",
            "target_start_time": "",
            "thermal_energy_req_kwh": 0.0,
            "expected_elec_kwh": 0.0,
            "expected_duration_mins": 0,
            "cylinder_temp_c": round(current_temp, 1) if has_cylinder_sensor else None,
            "has_cylinder_sensor": has_cylinder_sensor,
            "cylinder_temp_modelled": not has_cylinder_sensor,
            "dhw_schedule_mode": schedule_mode,
            "diverter_available": diverter_available,
            "heatpump_backend": adapter.adapter_id,
            "supports_dhw_boost": caps.supports_dhw_boost,
        }
        coordinator.data["dhw_result"] = "£0.00"
        coordinator.data["dhw_result_attrs"] = attrs
        return

    hp_power_kw = max(
        1.0,
        float(controls.get("hp_max_output", profile.max_output_kw))
        if profile.is_custom
        else float(profile.max_output_kw),
    )

    thermal_kwh = (
        0.0
        if current_temp >= target_temp
        else vol_liters * 0.00116 * (target_temp - current_temp)
    )
    duration_mins = round((thermal_kwh / hp_power_kw) * 60.0)

    buy_gbp = float(controls.get("offpeak_buy_price", 0.066))
    exp_gbp = float(controls.get("flat_export_price", 0.12))
    if buy_gbp > 1.0:
        buy_gbp /= 100.0
    if exp_gbp > 1.0:
        exp_gbp /= 100.0

    cop_night = 2.5
    cop_day = 4.0
    offpeak_start_str = _resolve_offpeak_dhw_start(coordinator, duration_mins)
    now = dt_util.now().replace(tzinfo=None)
    offpeak_windows = get_offpeak_windows(coordinator)

    if schedule_mode == "Off-Peak (Night)":
        elec_kwh = thermal_kwh / cop_night
        winner = "Heat Pump (Scheduled Off-Peak)"
        win_data = {
            "cost": elec_kwh * buy_gbp,
            "time": offpeak_start_str,
            "elec_kwh": elec_kwh,
        }
    elif schedule_mode in _FIXED_DHW_SLOTS:
        slot_hr, slot_cop, slot_label = _FIXED_DHW_SLOTS[schedule_mode]
        slot_dt = now.replace(hour=slot_hr, minute=0, second=0, microsecond=0)
        slot_rate = buy_gbp if is_dt_in_offpeak(slot_dt, offpeak_windows) else exp_gbp
        elec_kwh = thermal_kwh / slot_cop
        winner = slot_label
        win_data = {
            "cost": elec_kwh * slot_rate,
            "time": f"{slot_hr:02d}:00:00",
            "elec_kwh": elec_kwh,
        }
    else:
        options: dict[str, dict[str, Any]] = {
            "Heat Pump (Off-Peak Tariff)": {
                "cost": (thermal_kwh / cop_night) * buy_gbp,
                "time": offpeak_start_str,
                "elec_kwh": thermal_kwh / cop_night,
            },
            "Heat Pump (Day / Battery)": {
                "cost": (thermal_kwh / cop_day) * exp_gbp,
                "time": "13:00:00",
                "elec_kwh": thermal_kwh / cop_day,
            },
        }
        if diverter_available:
            options["Solar Diverter (Eddi)"] = {
                "cost": thermal_kwh * exp_gbp,
                "time": "10:00:00",
                "elec_kwh": 0.0,
            }

        winner = min(options.keys(), key=lambda k: options[k]["cost"])
        win_data = options[winner]

    attrs = {
        "winning_strategy": winner,
        "target_start_time": win_data["time"],
        "thermal_energy_req_kwh": round(thermal_kwh, 2),
        "expected_elec_kwh": round(win_data["elec_kwh"], 3),
        "expected_duration_mins": duration_mins,
        "cylinder_temp_c": round(current_temp, 1),
        "has_cylinder_sensor": has_cylinder_sensor,
        "cylinder_temp_modelled": not has_cylinder_sensor,
        "dhw_schedule_mode": schedule_mode,
        "diverter_available": diverter_available,
        "heatpump_backend": adapter.adapter_id,
        "supports_dhw_boost": caps.supports_dhw_boost,
    }
    if "last_boost_summary" in prev_attrs:
        attrs["last_boost_summary"] = prev_attrs["last_boost_summary"]
        attrs["last_boost_applied"] = prev_attrs.get("last_boost_applied")

    coordinator.data["dhw_result"] = f"£{win_data['cost']:.2f}"
    coordinator.data["dhw_result_attrs"] = attrs


async def async_boost_dhw(coordinator: GridIQCoordinator) -> None:
    """Trigger immediate DHW cylinder charge via the active heat pump adapter."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    setpoint = float(coordinator.controls.get("dhw_setpoint", 50.0))

    outcome = await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.BOOST_DHW,
            target_temp_c=setpoint,
            reason=f"Triggered DHW boost to {setpoint:.0f}°C.",
        ),
    )

    if not outcome.applied:
        _LOGGER.info(
            "GridIQ DHW boost (%s): %s (%s)",
            adapter.adapter_id,
            outcome.decision_summary,
            outcome.reason_code,
        )

    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    attrs["last_boost_applied"] = outcome.applied
    attrs["last_boost_reason_code"] = outcome.reason_code
    attrs["last_boost_summary"] = outcome.decision_summary
    coordinator.data["dhw_result_attrs"] = attrs


async def async_boost_diverter(coordinator: GridIQCoordinator) -> None:
    """Trigger optional solar diverter immersion boost via the active adapter (blocked if shed by PhaseAssist)."""
    from .smart_loads import is_entity_shed_by_phase_assist

    div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
    if div_eid and is_entity_shed_by_phase_assist(coordinator, div_eid):
        attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
        attrs["last_diverter_applied"] = False
        attrs["last_diverter_summary"] = (
            "Blocked diverter boost — currently turned off by PhaseAssist overload protection."
        )
        coordinator.data["dhw_result_attrs"] = attrs
        return

    adapter = resolve_heatpump_adapter(coordinator.config)
    target = str(
        coordinator.controls.get("diverter_boost_target")
        or coordinator.config.get(CONF_DIVERTER_BOOST_TARGET)
        or DEFAULT_DIVERTER_BOOST_TARGET
    )
    mins = int(
        round(
            float(
                coordinator.config.get(
                    CONF_DIVERTER_BOOST_MINS, DEFAULT_DIVERTER_BOOST_MINS
                )
            )
        )
    )

    outcome = await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.BOOST_DIVERTER,
            diverter_target=target,
            duration_mins=mins,
            reason=f"Triggered solar diverter boost ({target}, {mins} min).",
        ),
    )

    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    attrs["last_diverter_applied"] = outcome.applied
    attrs["last_diverter_summary"] = outcome.decision_summary
    coordinator.data["dhw_result_attrs"] = attrs


def is_diverter_export_guard_blocking(coordinator: GridIQCoordinator) -> bool:
    """Return True if the Diverter Export Guard is currently holding the diverter Stopped."""
    attrs = coordinator.data.get("dhw_result_attrs") or {}
    return bool(attrs.get("diverter_export_guard_active", False))


async def async_evaluate_diverter_export_guard(
    coordinator: GridIQCoordinator,
    *,
    export_rate_p: float,
    offpeak_buy_rate_p: float,
    grid_power_kw: float = 0.0,
    force_export_active: bool = False,
    pv_curtailment_active: bool = False,
    shadow_active: bool = False,
) -> dict[str, Any]:
    """Prevent uncommanded solar diverter immersion heating when exporting beats 1.0 COP immersion."""
    from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity
    from .decision_timeline import record_decision_event
    from .smart_loads import _async_call_switch, _read_switch_on, is_entity_owned_dump

    div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
    guard_enabled = bool(
        coordinator.controls.get(
            "diverter_export_guard",
            coordinator.config.get(CONF_DIVERTER_EXPORT_GUARD, DEFAULT_DIVERTER_EXPORT_GUARD),
        )
    )
    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    if not div_eid or not guard_enabled:
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = "Disabled" if div_eid else "No diverter control entity"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "disabled"}

    if is_entity_owned_dump(coordinator, div_eid):
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = "Allowed (GridIQ dump active)"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "owned_dump"}

    hp_dhw_cop = 3.5
    try:
        tl = coordinator.storage.get_thermal_learner() if hasattr(coordinator, "storage") else {}
        spf_dhw = ((tl.get("spf") or {}).get("seasonal") or {}).get("dhw_spf")
        if spf_dhw is not None and 1.5 <= float(spf_dhw) <= 6.0:
            hp_dhw_cop = float(spf_dhw)
    except Exception:  # noqa: BLE001
        pass

    immersion_beats_export = (
        pv_curtailment_active
        or (export_rate_p <= 0.0 and not force_export_active)
        or (
            not force_export_active
            and export_rate_p > 0.0
            and offpeak_buy_rate_p > 0.0
            and (export_rate_p * hp_dhw_cop) <= offpeak_buy_rate_p
        )
    )
    if immersion_beats_export:
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = (
            f"Immersion allowed (export {export_rate_p:.1f}p vs HP {hp_dhw_cop:.1f} COP)"
        )
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "allowed"}

    status_eid = str(coordinator.config.get(CONF_DIVERTER_STATUS_ENTITY) or "").strip()
    if status_eid:
        st_obj = coordinator.hass.states.get(status_eid)
        raw_status = str(st_obj.state if st_obj else "").strip().lower()
        if "boost" in raw_status:
            attrs["diverter_export_guard_active"] = False
            attrs["diverter_export_guard_reason"] = "Manual boost in progress — left untouched"
            coordinator.data["dhw_result_attrs"] = attrs
            return {"active": False, "action": "manual_boost_preserved"}

    sw_on = _read_switch_on(coordinator, div_eid)
    pwr_eid = resolve_effective_diverter_power_entity(coordinator.config)
    div_kw = max(0.0, coordinator.get_power_kw(pwr_eid, 0.0)) if pwr_eid else 0.0
    uncommanded_active = (sw_on is True) or (div_kw >= 0.05)

    attrs["diverter_export_guard_active"] = True
    reason_txt = (
        f"Export ({export_rate_p:.1f}p/kWh) beats 1.0 COP immersion vs {hp_dhw_cop:.1f} COP heat pump DHW"
        if not force_export_active
        else "Forced export active — blocking uncommanded immersion diversion"
    )
    attrs["diverter_export_guard_reason"] = reason_txt

    if not uncommanded_active:
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": True, "action": "already_stopped", "reason": reason_txt}

    if shadow_active:
        attrs["diverter_export_guard_reason"] = f"Would stop diverter (Shadow Mode): {reason_txt}"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": True, "action": "shadow_only", "reason": reason_txt}

    ok = await _async_call_switch(coordinator, div_eid, False)
    if ok:
        record_decision_event(
            coordinator,
            category="loads",
            title="Diverter Export Guard: Set to Stopped",
            detail=f"{reason_txt} (live draw {div_kw:.2f} kW).",
            severity="info",
            dedupe_key="diverter_export_guard",
            signature="stopped_for_export",
            telemetry={"export_rate_p": round(export_rate_p, 2), "diverter_kw": round(div_kw, 2), "hp_dhw_cop": round(hp_dhw_cop, 2)},
        )
    coordinator.data["dhw_result_attrs"] = attrs
    return {"active": True, "action": "stopped" if ok else "write_failed", "reason": reason_txt}
