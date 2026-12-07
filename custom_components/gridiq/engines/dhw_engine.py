"""Domestic Hot Water (DHW) cost optimizer and boost trigger."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import CONF_DHW_CYLINDER_TEMP, CONF_EBUSD_PREFIX
from .helpers import (
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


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
    """Compare Heat Pump Night, Heat Pump Day, and Solar Diverter DHW costs."""
    controls = coordinator.controls
    vol_liters = float(controls.get("dhw_volume", 300.0))
    target_temp = float(controls.get("dhw_setpoint", 50.0))
    current_temp = coordinator.get_float(CONF_DHW_CYLINDER_TEMP, 35.0)
    hp_power_kw = max(1.0, float(controls.get("hp_max_output", 7.0)))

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

    options = {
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
        "Solar Diverter (Eddi)": {
            "cost": thermal_kwh * exp_gbp,
            "time": "10:00:00",
            "elec_kwh": 0.0,
        },
    }

    winner = min(options.keys(), key=lambda k: options[k]["cost"])
    win_data = options[winner]

    coordinator.data["dhw_result"] = f"£{win_data['cost']:.2f}"
    coordinator.data["dhw_result_attrs"] = {
        "winning_strategy": winner,
        "target_start_time": win_data["time"],
        "thermal_energy_req_kwh": round(thermal_kwh, 2),
        "expected_elec_kwh": round(win_data["elec_kwh"], 3),
        "expected_duration_mins": duration_mins,
    }


async def async_boost_dhw(coordinator: GridIQCoordinator) -> None:
    """Trigger immediate DHW cylinder charge via eBUS/MQTT."""
    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/")
    setpoint = float(coordinator.controls.get("dhw_setpoint", 50.0))
    if coordinator.hass.services.has_service("mqtt", "publish"):
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/720/HwcOPMode/set", "payload": "manual"},
            blocking=True,
        )
        await coordinator.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/720/HwcTempDesired/set", "payload": str(setpoint)},
            blocking=True,
        )
