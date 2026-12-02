"""Domestic Hot Water (DHW) cost optimizer and boost trigger."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..const import CONF_DHW_CYLINDER_TEMP, CONF_EBUSD_PREFIX

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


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

    buy_gbp = float(controls.get("offpeak_buy_price", 0.066))
    exp_gbp = float(controls.get("flat_export_price", 0.12))
    if buy_gbp > 1.0:
        buy_gbp /= 100.0
    if exp_gbp > 1.0:
        exp_gbp /= 100.0

    cop_night = 2.5
    cop_day = 4.0

    options = {
        "Heat Pump (Night Tariff)": {
            "cost": (thermal_kwh / cop_night) * buy_gbp,
            "time": "02:00:00",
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
    duration_mins = round((thermal_kwh / hp_power_kw) * 60.0)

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
