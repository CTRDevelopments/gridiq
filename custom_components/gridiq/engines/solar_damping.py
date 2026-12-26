"""Adaptive hourly Solcast damping tuner backed by persistent storage."""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import CONF_PV_DAILY, CONF_SOLCAST_TODAY
from .helpers import extract_solcast_hourly

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

# Option B: 3D Sky Obstruction Map bins (Sun Azimuth 60° E -> 300° W x Sun Elevation 0° -> 65°)
SKY_AZ_EDGES: tuple[float, ...] = (60.0, 80.0, 100.0, 120.0, 140.0, 160.0, 180.0, 200.0, 220.0, 240.0, 260.0, 280.0, 300.0)
SKY_AZ_MIDS: list[float] = [70.0, 90.0, 110.0, 130.0, 150.0, 170.0, 190.0, 210.0, 230.0, 250.0, 270.0, 290.0]
SKY_AZ_LABELS: list[str] = ["60–80°", "80–100°", "100–120°", "120–140°", "140–160°", "160–180°", "180–200°", "200–220°", "220–240°", "240–260°", "260–280°", "280–300°"]

SKY_EL_EDGES: tuple[float, ...] = (0.0, 8.0, 16.0, 25.0, 35.0, 45.0, 55.0, 65.0)
SKY_EL_MIDS: list[float] = [4.0, 12.0, 20.5, 30.0, 40.0, 50.0, 60.0]
SKY_EL_LABELS: list[str] = ["0–8°", "8–16°", "16–25°", "25–35°", "35–45°", "45–55°", "55–65°"]


def _bin_index(val: float, edges: tuple[float, ...]) -> int | None:
    if val < edges[0] or val > edges[-1]:
        return None
    for i in range(len(edges) - 1):
        if edges[i] <= val <= edges[i + 1]:
            return i
    return len(edges) - 2


def _read_ha_sun_coords(coordinator: GridIQCoordinator) -> tuple[float | None, float | None]:
    """Read live (azimuth_deg, elevation_deg) from Home Assistant's built-in sun.sun entity."""
    st = coordinator.hass.states.get("sun.sun")
    if st is None or not getattr(st, "attributes", None):
        return None, None
    try:
        az = st.attributes.get("azimuth")
        el = st.attributes.get("elevation")
        if az is not None and el is not None:
            return round(float(az), 1), round(float(el), 1)
    except (ValueError, TypeError):
        pass
    return None, None


def _approx_sun_position(
    dt_local: datetime.datetime,
    lat_deg: float = 52.85,
    lon_deg: float = -1.55,
) -> tuple[float, float]:
    """Compute approximate (azimuth_deg, elevation_deg) for local time dt_local (fallback/arc)."""
    doy = dt_local.timetuple().tm_yday
    hr_dec = dt_local.hour + (dt_local.minute / 60.0)
    # Approximate solar declination (degrees) & equation of time (minutes)
    b_rad = math.radians((360.0 / 365.0) * (doy - 81))
    decl_deg = 23.44 * math.sin(b_rad)
    eot_min = 9.87 * math.sin(2.0 * b_rad) - 7.53 * math.cos(b_rad) - 1.5 * math.sin(b_rad)
    # Approximate UK/local solar noon offset
    tz_offset_hrs = 1.0 if (3 < dt_local.month < 10) else 0.0
    solar_time = hr_dec + ((4.0 * (lon_deg - 15.0 * tz_offset_hrs) + eot_min) / 60.0)
    ha_deg = 15.0 * (solar_time - 12.0)

    lat_r = math.radians(lat_deg)
    decl_r = math.radians(decl_deg)
    ha_r = math.radians(ha_deg)

    sin_el = (math.sin(lat_r) * math.sin(decl_r)) + (
        math.cos(lat_r) * math.cos(decl_r) * math.cos(ha_r)
    )
    sin_el = max(-1.0, min(1.0, sin_el))
    el_r = math.asin(sin_el)
    el_deg = math.degrees(el_r)

    cos_el = max(1e-6, math.cos(el_r))
    cos_az = (math.sin(decl_r) - math.sin(lat_r) * sin_el) / (math.cos(lat_r) * cos_el)
    cos_az = max(-1.0, min(1.0, cos_az))
    az_deg = math.degrees(math.acos(cos_az))
    if ha_deg > 0.0:
        az_deg = 360.0 - az_deg
    return round(az_deg, 1), round(el_deg, 1)


def _get_location_lat_lon(coordinator: GridIQCoordinator) -> tuple[float, float]:
    cfg = getattr(coordinator.hass, "config", None)
    try:
        lat = float(getattr(cfg, "latitude", 52.85) or 52.85)
        lon = float(getattr(cfg, "longitude", -1.55) or -1.55)
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            return lat, lon
    except (ValueError, TypeError):
        pass
    return 52.85, -1.55


def _record_sky_grid_observation(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    actual_hour_kwh: float,
    forecast_hour_kwh: float,
    *,
    use_live_sun: bool = True,
) -> None:
    """Update the Azimuth x Elevation sky transmittance grid from a live/completed sunlit hour.

    Pass `use_live_sun=False` when replaying historical completed hours so midnight/evening runs
    compute each hour's true historical solar angle instead of reading nighttime live `sun.sun`.
    """
    if forecast_hour_kwh <= 0.15 or actual_hour_kwh < 0.0:
        return
    az: float | None = None
    el: float | None = None
    if use_live_sun:
        az, el = _read_ha_sun_coords(coordinator)
    if az is None or el is None:
        lat, lon = _get_location_lat_lon(coordinator)
        az, el = _approx_sun_position(now.replace(minute=30), lat, lon)
    if el < 1.0:
        return
    el_idx = _bin_index(el, SKY_EL_EDGES)
    az_idx = _bin_index(az, SKY_AZ_EDGES)
    if el_idx is None or az_idx is None:
        return

    sky_grid: dict[str, dict[str, Any]] = coordinator.storage.data.setdefault("solar_sky_grid", {})
    history_days = max(1, min(30, int(coordinator.controls.get("damping_history", 10))))
    day_key = now.strftime("%Y-%m-%d")
    key = f"{el_idx}:{az_idx}"
    rec = sky_grid.get(key)
    if not isinstance(rec, dict):
        rec = {"days": [], "sum_actual": 0.0, "sum_forecast": 0.0, "samples": 0, "trans": 1.0}

    days_list: list[dict[str, Any]] = list(rec.get("days") or [])
    updated_same_day = False
    for entry in days_list:
        if isinstance(entry, dict) and entry.get("date") == day_key:
            entry["actual"] = round(float(entry.get("actual", 0.0)) + actual_hour_kwh, 3)
            entry["forecast"] = round(float(entry.get("forecast", 0.0)) + forecast_hour_kwh, 3)
            updated_same_day = True
            break
    if not updated_same_day:
        days_list.append(
            {
                "date": day_key,
                "actual": round(actual_hour_kwh, 3),
                "forecast": round(forecast_hour_kwh, 3),
            }
        )

    days_list.sort(key=lambda d: str(d.get("date", "")))
    if len(days_list) > history_days:
        days_list = days_list[-history_days:]

    tot_act = round(sum(float(d.get("actual", 0.0)) for d in days_list), 3)
    tot_fc = round(sum(float(d.get("forecast", 0.0)) for d in days_list), 3)
    rec["days"] = days_list
    rec["sum_actual"] = tot_act
    rec["sum_forecast"] = tot_fc
    rec["samples"] = len(days_list)
    ratio = tot_act / max(0.05, tot_fc)
    rec["trans"] = round(max(0.15, min(1.0, ratio)), 3)
    sky_grid[key] = rec


def _backfill_sky_grid_from_history(
    coordinator: GridIQCoordinator,
    today_str: str,
) -> bool:
    """Populate solar_sky_grid from any unprocessed completed paired PV/Solcast days.

    Uses each historical hour's exact analytical sun position (`use_live_sun=False`) and tracks
    processed dates in `solar_sky_grid_recorded_days` so repeated Tune Solcast runs never double-count.
    """
    store = coordinator.storage.data
    pv_hist = store.get("pv_daily_history")
    fc_hist = store.get("solcast_daily_history")
    if not isinstance(pv_hist, dict) or not isinstance(fc_hist, dict):
        return False

    recorded_raw = store.get("solar_sky_grid_recorded_days")
    recorded_days: list[str] = (
        [str(d) for d in recorded_raw if isinstance(d, str)]
        if isinstance(recorded_raw, list)
        else []
    )
    recorded_set = set(recorded_days)

    # If sky_grid was previously empty due to the pre-beta.36 live-sun bug, allow full re-seed
    if not store.get("solar_sky_grid"):
        recorded_days = []
        recorded_set = set()

    added_any = False
    for day_str in sorted(d for d in pv_hist.keys() if isinstance(d, str) and d < today_str):
        if day_str in recorded_set:
            continue
        cum_arr = pv_hist.get(day_str)
        fc_arr = fc_hist.get(day_str)
        if (
            not isinstance(cum_arr, list)
            or len(cum_arr) != 24
            or not isinstance(fc_arr, list)
            or len(fc_arr) != 24
        ):
            continue
        recorded_vals = [float(v) for v in cum_arr if v is not None]
        if not recorded_vals or max(recorded_vals) <= 0.05:
            continue
        try:
            d_obj = datetime.date.fromisoformat(day_str)
        except ValueError:
            continue

        day_hit = False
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
            _record_sky_grid_observation(
                coordinator,
                datetime.datetime(d_obj.year, d_obj.month, d_obj.day, h, 30),
                actual_kwh,
                fc_kwh,
                use_live_sun=False,
            )
            day_hit = True

        if day_hit:
            recorded_days.append(day_str)
            recorded_set.add(day_str)
            added_any = True

    if added_any:
        if len(recorded_days) > 400:
            recorded_days = recorded_days[-400:]
        store["solar_sky_grid_recorded_days"] = recorded_days
    return added_any


def resolve_sky_damping_factors_for_date(
    coordinator: GridIQCoordinator,
    target_date: datetime.date,
) -> list[float | None]:
    """Pull 24 hourly shading factors directly from the 3D Sky Map for target_date."""
    store = coordinator.storage.data
    sky_store = store.get("solar_sky_grid") or {}
    if not sky_store:
        return [None] * 24

    history_days = max(1, min(30, int(coordinator.controls.get("damping_history", 10))))
    lat, lon = _get_location_lat_lon(coordinator)
    out: list[float | None] = [None] * 24

    for h in range(24):
        dt_h = datetime.datetime(target_date.year, target_date.month, target_date.day, h, 30)
        az_h, el_h = _approx_sun_position(dt_h, lat, lon)
        if el_h < 1.0:
            continue
        el_i = _bin_index(el_h, SKY_EL_EDGES)
        az_i = _bin_index(az_h, SKY_AZ_EDGES)
        if el_i is None or az_i is None:
            continue
        rec = sky_store.get(f"{el_i}:{az_i}")
        if not isinstance(rec, dict):
            continue
        days_list = rec.get("days")
        if isinstance(days_list, list) and days_list:
            recent = sorted(days_list, key=lambda d: str(d.get("date", "")))[-history_days:]
            tot_act = sum(float(d.get("actual", 0.0)) for d in recent)
            tot_fc = sum(float(d.get("forecast", 0.0)) for d in recent)
            if tot_fc > 0.15:
                out[h] = round(max(0.20, min(1.0, tot_act / tot_fc)), 3)
        elif int(rec.get("samples", 0)) >= 1:
            out[h] = round(max(0.20, min(1.0, float(rec.get("trans", 1.0)))), 3)
    return out


def get_solar_damping_payload(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Return full Solar Damping 2D + Option B 3D Sky Obstruction Map payload for WebSocket & UI."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None, microsecond=0)
    elif now.tzinfo is not None:
        now = now.replace(tzinfo=None, microsecond=0)

    store = coordinator.storage.data
    if not store.get("solar_sky_grid"):
        _backfill_sky_grid_from_history(coordinator, now.strftime("%Y-%m-%d"))
    raw_factors = store.get("solar_damping_factors", [1.0] * 24)
    factors = [
        round(max(0.1, min(1.0, float(raw_factors[h]))), 3) if h < len(raw_factors) else 1.0
        for h in range(24)
    ]
    raw_deltas = store.get("solar_damping_deltas", [0.0] * 24)
    deltas = [
        round(float(raw_deltas[h]), 3) if h < len(raw_deltas) else 0.0
        for h in range(24)
    ]

    solcast_raw = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=False)
    solcast_damped = extract_solcast_hourly(coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True)

    # Determine daylight window automatically from Solcast or active damped hours
    active_hrs = [
        h for h in range(24)
        if float(solcast_raw[h]) > 0.03 or float(factors[h]) < 0.995 or abs(float(deltas[h])) >= 0.0005
    ]
    if active_hrs:
        daylight_start = max(0, min(active_hrs) - 1)
        daylight_end = min(23, max(active_hrs) + 1)
    else:
        daylight_start, daylight_end = 6, 20

    lat, lon = _get_location_lat_lon(coordinator)
    n_el = len(SKY_EL_MIDS)
    n_az = len(SKY_AZ_MIDS)
    sky_store = store.get("solar_sky_grid") or {}

    grid: list[list[float]] = [[1.0] * n_az for _ in range(n_el)]
    observed: list[list[bool]] = [[False] * n_az for _ in range(n_el)]
    samples: list[list[int]] = [[0] * n_az for _ in range(n_el)]
    observed_cells = 0

    # 1. Seed day-1 sky profile by projecting existing 24h damping factors onto today's solar azimuths
    az_seed_vals: dict[int, list[tuple[float, float]]] = {}
    today_arc: list[dict[str, Any]] = []
    for h in range(24):
        dt_h = now.replace(hour=h, minute=30, second=0, microsecond=0)
        az_h, el_h = _approx_sun_position(dt_h, lat, lon)
        if el_h > 0.5:
            az_i = _bin_index(az_h, SKY_AZ_EDGES)
            if az_i is not None:
                az_seed_vals.setdefault(az_i, []).append((el_h, factors[h]))
            today_arc.append({
                "hour": h,
                "az": az_h,
                "el": el_h,
                "trans": factors[h],
            })

    # Project horizon obstructions: lower elevations at a shaded azimuth remain shaded;
    # higher elevations clear obstructions smoothly above the observed shading angle!
    for az_i in range(n_az):
        pts = az_seed_vals.get(az_i)
        if not pts:
            continue
        avg_el = sum(p[0] for p in pts) / len(pts)
        min_fac = min(p[1] for p in pts)
        if min_fac >= 0.995:
            continue
        for el_i, el_mid in enumerate(SKY_EL_MIDS):
            if el_mid <= avg_el + 4.0:
                grid[el_i][az_i] = round(min_fac, 3)
            else:
                # Smoothly clear obstruction above the shaded sun angle (over ~20° rise)
                clear_frac = min(1.0, (el_mid - (avg_el + 4.0)) / 20.0)
                grid[el_i][az_i] = round(min_fac + (1.0 - min_fac) * clear_frac, 3)

    # 2. Overlay real accumulated Azimuth x Elevation observations (turns cells solid white!)
    for el_i in range(n_el):
        for az_i in range(n_az):
            rec = sky_store.get(f"{el_i}:{az_i}")
            if isinstance(rec, dict) and int(rec.get("samples", 0)) >= 1:
                grid[el_i][az_i] = round(max(0.15, min(1.0, float(rec.get("trans", 1.0)))), 3)
                samples[el_i][az_i] = int(rec.get("samples", 0))
                observed[el_i][az_i] = True
                observed_cells += 1

    # 3. Live sun coordinates (prefer HA sun.sun, fallback to analytical)
    live_az, live_el = _read_ha_sun_coords(coordinator)
    sun_from_ha = live_az is not None and live_el is not None
    if not sun_from_ha:
        live_az, live_el = _approx_sun_position(now, lat, lon)
    live_trans = factors[now.hour] if 0 <= now.hour < 24 else 1.0
    if live_el >= 0.0:
        el_i = _bin_index(live_el, SKY_EL_EDGES)
        az_i = _bin_index(live_az, SKY_AZ_EDGES)
        if el_i is not None and az_i is not None:
            live_trans = grid[el_i][az_i]

    return {
        "factors": factors,
        "deltas": deltas,
        "solcast_raw": [round(float(v), 2) for v in solcast_raw],
        "provider_id": str(getattr(coordinator, "solar_adapter", None).adapter_id if getattr(coordinator, "solar_adapter", None) else "solcast"),
        "solcast_damped": [round(float(v), 2) for v in solcast_damped],
        "daylight_start": daylight_start,
        "daylight_end": daylight_end,
        "completed_days": int(store.get("solar_damping_completed_days") or 0),
        "damping_source": "sky_map" if observed_cells > 0 else "hourly",
        "cell_history_days": max(1, min(30, int(coordinator.controls.get("damping_history", 10)))),
        "last_updated": store.get("solar_damping_last_updated"),
        "sky_map": {
            "az_labels": SKY_AZ_LABELS,
            "az_mids": SKY_AZ_MIDS,
            "el_labels": SKY_EL_LABELS,
            "el_mids": SKY_EL_MIDS,
            "grid": grid,
            "observed": observed,
            "samples": samples,
            "observed_cells": observed_cells,
            "total_cells": n_el * n_az,
            "today_arc": today_arc,
            "live_sun": {
                "az": live_az,
                "el": live_el,
                "trans": round(float(live_trans), 3),
                "above_horizon": bool(live_el > 0.0),
                "hour": now.hour,
                "from_ha": sun_from_ha,
            },
        },
    }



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
    _backfill_sky_grid_from_history(coordinator, today_str)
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

    _backfill_sky_grid_from_history(coordinator, today_str)

    last_factors = list(coordinator.storage.data.get("solar_damping_factors", [1.0] * 24))
    if len(last_factors) != 24:
        last_factors = [1.0] * 24
    new_factors = list(last_factors)
    changed = False

    sky_today_factors = resolve_sky_damping_factors_for_date(coordinator, now.date())

    for h in range(24):
        sky_val = sky_today_factors[h]
        if sky_val is not None:
            clamped_ratio = max(0.2, min(1.0, float(sky_val)))
            delta = clamped_ratio - float(last_factors[h])
            new_factors[h] = round(
                max(0.2, min(1.0, float(last_factors[h]) + (delta_scale * delta))), 3
            )
            changed = True
        elif valid_counts[h] > 0 and sum_forecast[h] > 0.15:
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
    from ..adapters.solar import resolve_solar_adapter

    _sol_adapter = resolve_solar_adapter(coordinator.config)
    _sol_caps = _sol_adapter.effective_capabilities(coordinator.config)
    if (
        changed
        and _sol_caps.supports_external_dampening_write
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
