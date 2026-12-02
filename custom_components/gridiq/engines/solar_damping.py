"""Adaptive hourly Solcast damping tuner backed by persistent storage."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import CONF_PV_DAILY, CONF_SOLCAST_TODAY
from .helpers import extract_solcast_hourly

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_recalculate_damping(coordinator: GridIQCoordinator) -> None:
    """Compare actual hourly PV generation against Solcast and update damping factors."""
    now = dt_util.now().replace(tzinfo=None)
    controls = coordinator.controls
    history_days = max(1, int(controls.get("damping_history", 10)))
    delta_scale = float(controls.get("damping_delta_scale", 0.33))

    # Record today's current cumulative PV reading into storage history
    date_str = now.strftime("%Y-%m-%d")
    pv_daily = max(0.0, coordinator.get_float(CONF_PV_DAILY, 0.0))
    pv_hist: dict[str, list[float]] = coordinator.storage.data.setdefault("pv_daily_history", {})
    day_cum = pv_hist.setdefault(date_str, [0.0] * 24)
    day_cum[now.hour] = round(pv_daily, 3)

    # Prune old days
    sorted_days = sorted(pv_hist.keys())
    while len(sorted_days) > history_days:
        pv_hist.pop(sorted_days.pop(0), None)

    # Compute average incremental hourly generation across retained days
    inc_totals = [0.0] * 24
    inc_counts = [0] * 24
    for _, cum_arr in pv_hist.items():
        for h in range(24):
            val = float(cum_arr[h]) if h == 0 else max(0.0, float(cum_arr[h]) - float(cum_arr[h - 1]))
            if val > 0.01:
                inc_totals[h] += val
                inc_counts[h] += 1

    undampened_forecast = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TODAY, apply_local_damping=False
    )
    last_factors = list(coordinator.storage.data.get("solar_damping_factors", [1.0] * 24))
    new_factors = list(last_factors)
    changed = False

    for h in range(24):
        if inc_counts[h] > 0 and undampened_forecast[h] > 0.15:
            avg_actual = inc_totals[h] / inc_counts[h]
            raw_ratio = avg_actual / undampened_forecast[h]
            delta = raw_ratio - float(last_factors[h])
            new_factors[h] = round(
                max(0.2, min(1.0, float(last_factors[h]) + (delta_scale * delta))), 3
            )
            changed = True

    coordinator.storage.data["solar_damping_factors"] = new_factors
    await coordinator.storage.async_save()

    status = "Updated" if changed else "Insufficient History"
    if (
        changed
        and controls.get("damping_write_enable", False)
        and coordinator.hass.services.has_service("solcast_solar", "set_dampening")
    ):
        damp_csv = ",".join(str(x) for x in new_factors)
        try:
            await coordinator.hass.services.async_call(
                "solcast_solar", "set_dampening", {"damp_factor": damp_csv}, blocking=True
            )
            status = "Pushed to Solcast API"
        except Exception as err:
            _LOGGER.warning("Failed to push damping to Solcast API: %s", err)
            status = "Local Updated (API Error)"

    coordinator.data["adaptivedamping_status"] = status
    coordinator.data["adaptivedamping_attrs"] = {
        "factors": new_factors,
        "last_updated": now.isoformat(),
    }
