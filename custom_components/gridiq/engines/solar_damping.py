"""Adaptive hourly Solcast damping tuner backed by persistent storage."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import CONF_PV_DAILY, CONF_SOLCAST_TODAY
from .helpers import extract_solcast_hourly

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


def hydrate_damping_state(coordinator: GridIQCoordinator) -> None:
    """Populate Solar Damping Status attributes from persistent storage on startup."""
    storage = coordinator.storage.data
    factors = list(storage.get("solar_damping_factors", [1.0] * 24))
    if len(factors) != 24:
        factors = [1.0] * 24

    deltas = list(storage.get("solar_damping_deltas", [0.0] * 24))
    if len(deltas) != 24:
        deltas = [0.0] * 24

    pv_hist = storage.get("pv_daily_history", {})
    fc_hist = storage.get("solcast_daily_history", {})
    today_str = dt_util.now().strftime("%Y-%m-%d")
    stored_days = storage.get("solar_damping_completed_days")
    if stored_days is None:
        stored_days = sum(
            1 for d in pv_hist.keys() if d < today_str and d in fc_hist
        )

    history_days = max(1, int(coordinator.controls.get("damping_history", 10)))
    last_status = storage.get("solar_damping_last_status")
    if last_status and coordinator.data.get("adaptivedamping_status") == "Ready":
        coordinator.data["adaptivedamping_status"] = str(last_status)

    coordinator.data["adaptivedamping_attrs"] = {
        "factors": factors,
        "deltas": deltas,
        "completed_days": int(stored_days),
        "history_days_target": history_days,
        "last_updated": storage.get("solar_damping_last_updated"),
    }


def record_hourly_pv_snapshot(
    coordinator: GridIQCoordinator, now: datetime.datetime | None = None
) -> None:
    """Snapshot live cumulative PV and matching undampened Solcast forecast for today."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None)

    if "factors" not in coordinator.data.get("adaptivedamping_attrs", {}):
        hydrate_damping_state(coordinator)

    date_str = now.strftime("%Y-%m-%d")
    hour = now.hour
    controls = coordinator.controls

    # 1. Record cumulative daily PV reading (skip if sensor unavailable)
    pv_daily = coordinator.get_float(CONF_PV_DAILY, -1.0)
    if pv_daily >= 0.0:
        pv_hist: dict[str, list[float | None]] = coordinator.storage.data.setdefault(
            "pv_daily_history", {}
        )
        day_cum = pv_hist.get(date_str)
        if not isinstance(day_cum, list) or len(day_cum) != 24:
            day_cum = [None] * 24
            pv_hist[date_str] = day_cum

        if hour == 0:
            # Guard against stale yesterday total before midnight meter reset
            if pv_daily <= 0.5:
                day_cum[0] = round(pv_daily, 3)
            elif day_cum[0] is None:
                day_cum[0] = 0.0
        else:
            if hour == 1 and day_cum[0] is None:
                day_cum[0] = 0.0
            prev_val = day_cum[hour]
            if prev_val is None:
                day_cum[hour] = round(pv_daily, 3)
            else:
                day_cum[hour] = round(max(float(prev_val), pv_daily), 3)

    # 2. Snapshot today's hourly Solcast forecast (un-dampening if pushed to Solcast API)
    solcast_hourly = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TODAY, apply_local_damping=False
    )
    if sum(solcast_hourly) > 0.01:
        api_write_active = bool(controls.get("damping_write_enable", False))
        pushed_factors = coordinator.storage.data.get("solcast_api_pushed_factors")
        use_pushed = (
            api_write_active
            and isinstance(pushed_factors, list)
            and len(pushed_factors) == 24
        )

        fc_hist: dict[str, list[float]] = coordinator.storage.data.setdefault(
            "solcast_daily_history", {}
        )
        day_fc = fc_hist.get(date_str)
        if not isinstance(day_fc, list) or len(day_fc) != 24:
            day_fc = [0.0] * 24
            fc_hist[date_str] = day_fc

        for h in range(24):
            val = float(solcast_hourly[h])
            if use_pushed:
                factor = max(0.2, min(1.0, float(pushed_factors[h])))
                val = val / factor
            # Refresh current/future hours with latest revisions; preserve past hours
            if val > 0.0 and (h >= hour or float(day_fc[h]) <= 0.0):
                day_fc[h] = round(val, 3)


async def async_recalculate_damping(coordinator: GridIQCoordinator) -> None:
    """Compare completed days' actual hourly PV against matching Solcast forecasts."""
    now = dt_util.now().replace(tzinfo=None)
    today_str = now.strftime("%Y-%m-%d")
    controls = coordinator.controls
    history_days = max(1, int(controls.get("damping_history", 10)))
    delta_scale = float(controls.get("damping_delta_scale", 0.33))

    pv_hist: dict[str, list[float | None]] = coordinator.storage.data.setdefault(
        "pv_daily_history", {}
    )
    fc_hist: dict[str, list[float]] = coordinator.storage.data.setdefault(
        "solcast_daily_history", {}
    )

    # Prune completed history to configured window (keep today untouched)
    completed_days = sorted(d for d in pv_hist.keys() if d < today_str)
    while len(completed_days) > history_days:
        old_day = completed_days.pop(0)
        pv_hist.pop(old_day, None)
        fc_hist.pop(old_day, None)

    completed_fc_days = sorted(d for d in fc_hist.keys() if d < today_str)
    while len(completed_fc_days) > history_days:
        fc_hist.pop(completed_fc_days.pop(0), None)

    # Energy-weighted accumulation across paired completed days
    sum_actual = [0.0] * 24
    sum_forecast = [0.0] * 24
    valid_counts = [0] * 24
    paired_days_used = 0

    for day_str in completed_days:
        cum_arr = pv_hist.get(day_str)
        fc_arr = fc_hist.get(day_str)
        if (
            not isinstance(cum_arr, list)
            or len(cum_arr) != 24
            or not isinstance(fc_arr, list)
            or len(fc_arr) != 24
        ):
            continue

        # Skip days where PV telemetry was completely dead/offline
        recorded_vals = [float(v) for v in cum_arr if v is not None]
        if not recorded_vals or max(recorded_vals) <= 0.05:
            continue

        day_contributed = False
        for h in range(24):
            fc_kwh = float(fc_arr[h])
            if fc_kwh <= 0.15:
                continue

            if h == 0:
                if cum_arr[0] is None:
                    continue
                actual_kwh = max(0.0, float(cum_arr[0]))
            else:
                if cum_arr[h] is None or cum_arr[h - 1] is None:
                    continue
                actual_kwh = max(0.0, float(cum_arr[h]) - float(cum_arr[h - 1]))

            sum_actual[h] += actual_kwh
            sum_forecast[h] += fc_kwh
            valid_counts[h] += 1
            day_contributed = True

        if day_contributed:
            paired_days_used += 1

    last_factors = list(coordinator.storage.data.get("solar_damping_factors", [1.0] * 24))
    if len(last_factors) != 24:
        last_factors = [1.0] * 24
    new_factors = list(last_factors)
    changed = False

    for h in range(24):
        if valid_counts[h] > 0 and sum_forecast[h] > 0.15:
            raw_ratio = sum_actual[h] / sum_forecast[h]
            clamped_ratio = max(0.2, min(1.0, raw_ratio))
            delta = clamped_ratio - float(last_factors[h])
            new_factors[h] = round(
                max(0.2, min(1.0, float(last_factors[h]) + (delta_scale * delta))), 3
            )
            changed = True

    if changed:
        deltas = [round(new_factors[h] - float(last_factors[h]), 3) for h in range(24)]
        coordinator.storage.data["solar_damping_deltas"] = deltas
    else:
        deltas = list(coordinator.storage.data.get("solar_damping_deltas", [0.0] * 24))
        if len(deltas) != 24:
            deltas = [0.0] * 24

    coordinator.storage.data["solar_damping_factors"] = new_factors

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
            coordinator.storage.data["solcast_api_pushed_factors"] = list(new_factors)
            status = "Pushed to Solcast API"
        except Exception as err:
            _LOGGER.warning("Failed to push damping to Solcast API: %s", err)
            status = "Local Updated (API Error)"

    last_updated_str = now.strftime("%Y-%m-%d %H:%M")
    coordinator.storage.data["solar_damping_completed_days"] = paired_days_used
    coordinator.storage.data["solar_damping_last_updated"] = last_updated_str
    coordinator.storage.data["solar_damping_last_status"] = status
    await coordinator.storage.async_save()

    coordinator.data["adaptivedamping_status"] = status
    coordinator.data["adaptivedamping_attrs"] = {
        "factors": new_factors,
        "deltas": deltas,
        "completed_days": paired_days_used,
        "history_days_target": history_days,
        "last_updated": last_updated_str,
    }
