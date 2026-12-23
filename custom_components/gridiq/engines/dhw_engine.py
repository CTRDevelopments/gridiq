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
    CONF_DIVERTER_POWER,
    DEFAULT_DIVERTER_BOOST_MINS,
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
            "Blocked diverter boost — currently shed by PhaseAssist Tier 1.5 overload protection."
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
