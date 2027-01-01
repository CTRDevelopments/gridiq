"""Weekday/Weekend Smart Household Load Forecaster with HDD/CDD Thermal Scaling & Live Drift."""

from __future__ import annotations

import datetime
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_OUTDOOR_TEMP,
    CONF_WEATHER_ENTITY,
    DEFAULT_LOAD_DRIFT_CAP_PCT,
    DEFAULT_LOAD_FORECAST_SCALING_PCT,
    DEFAULT_SHADOW_MIN_HISTORY_DAYS,
    DEFAULT_SHADOW_MODE,
    DEFAULT_SMART_LOAD_FORECASTER,
    LOAD_COOL_BASE_C,
    LOAD_HEAT_BASE_C,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_RECENCY_HALF_LIFE_DAYS = 14.0
_MIN_THERMAL_SAMPLES = 18
_MIN_THERMAL_TEMP_SPAN_C = 3.5
_MIN_THERMAL_CORR_R = 0.25
_MAX_THERMAL_SLOPE_KW_PER_C = 0.35
_DRIFT_MIN_HOURS = 3
_DRIFT_MIN_BASELINE_KWH = 1.5
_DRIFT_DECAY_HOURS = 8.0
_DOW_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DOW_LABELS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DOW_SHRINKAGE_K = 2.0
_ANOMALY_DEV_FRAC = 0.40
_ANOMALY_MIN_NORMAL_DAYS = 6
_OVERRIDE_EXCLUDE_MIN_HOURS = 4.0

LOAD_SURFACE_TEMP_MIDS: list[float] = [-2.5, 2.5, 7.5, 12.5, 17.5, 22.5]
LOAD_SURFACE_TEMP_LABELS: list[str] = ["<0°C", "0–5°C", "5–10°C", "10–15°C", "15–20°C", "≥20°C"]
LOAD_SURFACE_HOUR_MIDS: list[float] = [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0]
LOAD_SURFACE_HOUR_LABELS: list[str] = [
    "00–02", "02–04", "04–06", "06–08", "08–10", "10–12",
    "12–14", "14–16", "16–18", "18–20", "20–22", "22–24",
]

_THERMAL_BANDS: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("overnight", tuple(range(0, 6))),
    ("daytime", tuple(range(6, 17))),
    ("evening", tuple(range(17, 24))),
)


def _hour_to_band(hour: int) -> str:
    if hour < 6:
        return "overnight"
    if hour < 17:
        return "daytime"
    return "evening"


def _temp_to_surface_idx(temp_c: float) -> int:
    if temp_c < 0.0:
        return 0
    if temp_c < 5.0:
        return 1
    if temp_c < 10.0:
        return 2
    if temp_c < 15.0:
        return 3
    if temp_c < 20.0:
        return 4
    return 5


def get_live_outdoor_temp_c(coordinator: GridIQCoordinator) -> float | None:
    """Read live outdoor temperature (°C) from configured outdoor sensor or weather entity."""
    val = coordinator.get_float_or_none(CONF_OUTDOOR_TEMP)
    if val is not None and -40.0 <= val <= 60.0:
        return round(float(val), 1)
    weather_eid = coordinator.get_entity_id(CONF_WEATHER_ENTITY)
    if weather_eid:
        st = coordinator.hass.states.get(weather_eid)
        if st is not None and st.attributes and st.attributes.get("temperature") is not None:
            try:
                t_val = float(st.attributes["temperature"])
                if -40.0 <= t_val <= 60.0:
                    return round(t_val, 1)
            except (ValueError, TypeError):
                pass
    return None


def resolve_day_type(
    hass: Any,
    target_date: datetime.date,
    *,
    today_date: datetime.date | None = None,
) -> tuple[str, bool, str | None]:
    """Return (day_type, is_holiday, workday_entity_id) for target_date."""
    ref_today = today_date or dt_util.now().date()
    delta_days = (target_date - ref_today).days
    is_calendar_weekend = target_date.weekday() >= 5

    matched_eid: str | None = None
    matched_state: str | None = None
    try:
        for st in hass.states.async_all("binary_sensor"):
            eid_low = str(getattr(st, "entity_id", "") or "").lower()
            if "workday" not in eid_low:
                continue
            attrs = getattr(st, "attributes", None) or {}
            if "workdays" not in attrs and "days_offset" not in attrs and "excludes" not in attrs:
                continue
            try:
                offset = int(attrs.get("days_offset", 0))
            except (ValueError, TypeError):
                offset = 0
            if offset == delta_days:
                raw_st = str(getattr(st, "state", "") or "").strip().lower()
                if raw_st in ("on", "off"):
                    matched_eid = str(st.entity_id)
                    matched_state = raw_st
                    break
    except Exception:  # noqa: BLE001
        matched_eid = None
        matched_state = None

    if matched_state == "off":
        return "weekend", (not is_calendar_weekend), matched_eid
    if matched_state == "on":
        return "weekday", False, matched_eid

    return ("weekend" if is_calendar_weekend else "weekday"), False, matched_eid


def _weighted_trimmed_mean(pairs: list[tuple[float, float]]) -> float:
    """Compute recency-weighted mean with symmetric outlier trimming."""
    if not pairs:
        return 0.0
    if len(pairs) <= 2:
        w_sum = sum(w for _, w in pairs)
        return sum(v * w for v, w in pairs) / max(1e-6, w_sum)

    sorted_p = sorted(pairs, key=lambda x: x[0])
    n = len(sorted_p)
    trim = max(1, n // 8) if n >= 5 else 0
    core = sorted_p[trim : n - trim] if trim > 0 and (n - 2 * trim) >= 1 else sorted_p

    vals = [v for v, _ in core]
    if len(vals) >= 6:
        q1 = vals[len(vals) // 4]
        q3 = vals[(3 * len(vals)) // 4]
        iqr = max(0.15, q3 - q1)
        lo_bound = max(0.0, q1 - 1.8 * iqr)
        hi_bound = q3 + 1.8 * iqr
        core = [(min(hi_bound, max(lo_bound, v)), w) for v, w in core]

    w_sum = sum(w for _, w in core)
    return sum(v * w for v, w in core) / max(1e-6, w_sum)


def _fit_degree_day_slope(
    samples: list[tuple[float, float, float]],
) -> tuple[float, float]:
    """Fit constrained non-negative slope (kWh/h per °C) & Pearson r."""
    if len(samples) < 8:
        return 0.0, 0.0
    xs = [s[0] for s in samples]
    ys = [s[1] for s in samples]
    ws = [s[2] for s in samples]
    if max(xs) - min(xs) < _MIN_THERMAL_TEMP_SPAN_C:
        return 0.0, 0.0

    w_tot = sum(ws)
    if w_tot <= 1e-6:
        return 0.0, 0.0
    mx = sum(x * w for x, w in zip(xs, ws)) / w_tot
    my = sum(y * w for y, w in zip(ys, ws)) / w_tot

    var_x = sum(w * ((x - mx) ** 2) for x, w in zip(xs, ws))
    var_y = sum(w * ((y - my) ** 2) for y, w in zip(ys, ws))
    if var_x <= 1e-6 or var_y <= 1e-6:
        return 0.0, 0.0

    cov_xy = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws))
    corr_r = cov_xy / math.sqrt(var_x * var_y)
    if corr_r < _MIN_THERMAL_CORR_R:
        return 0.0, round(corr_r, 3)

    slope = cov_xy / var_x
    slope = max(0.0, min(_MAX_THERMAL_SLOPE_KW_PER_C, slope))
    return round(slope, 4), round(corr_r, 3)


def compute_load_model(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Compute Weekday/Weekend base profiles, HDD/CDD thermal slopes, and live intraday drift."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None, microsecond=0)
    elif now.tzinfo is not None:
        now = now.replace(tzinfo=None, microsecond=0)

    today_date = now.date()
    today_str = today_date.strftime("%Y-%m-%d")
    store = coordinator.storage.data

    history: dict[str, list[float]] = store.get("daily_usage_history") or {}
    temps_hist: dict[str, list[float | None]] = store.get("daily_usage_temps") or {}
    types_hist: dict[str, str] = store.get("daily_usage_day_types") or {}
    legacy_profile_raw = store.get("hourly_load_profile") or [1.0] * 24
    legacy_profile = [
        round(max(0.05, float(legacy_profile_raw[h])), 3)
        if h < len(legacy_profile_raw)
        else 1.0
        for h in range(24)
    ]

    excl_hist: dict[str, str] = store.get("excluded_usage_days") or {}
    ov_hrs_hist: dict[str, dict[str, float]] = store.get("override_usage_hours") or {}

    # Pass 1: collect candidate days & evaluate Holiday / Plan-Override / Manual flags
    raw_days: list[dict[str, Any]] = []
    for d_str, vals in history.items():
        if d_str == today_str or not isinstance(vals, list) or len(vals) != 24:
            continue
        try:
            d_obj = datetime.date.fromisoformat(d_str)
        except ValueError:
            continue
        age_days = max(0, (today_date - d_obj).days)
        if age_days > 60:
            continue
        active_hrs = sum(1 for h in range(24) if float(vals[h] or 0.0) > 0.01)
        if active_hrs == 0:
            continue
        day_total = round(sum(max(0.0, float(vals[h] or 0.0)) for h in range(24)), 2)
        weight = math.pow(0.5, age_days / _RECENCY_HALF_LIFE_DAYS)
        dow_idx = d_obj.weekday()
        cal_parent = "weekend" if dow_idx >= 5 else "weekday"
        stored_type = types_hist.get(d_str)
        is_hol_day = stored_type == "holiday"
        if stored_type in ("weekday", "weekend"):
            parent_type = stored_type
        else:
            parent_type = cal_parent

        manual_flag = excl_hist.get(d_str)
        ov_row = ov_hrs_hist.get(d_str) if isinstance(ov_hrs_hist.get(d_str), dict) else {}
        ov_guests_h = float(ov_row.get("guests", 0.0) or 0.0)
        ov_away_h = float(ov_row.get("away", 0.0) or 0.0)

        excl_reason: str | None = None
        if manual_flag == "manual":
            excl_reason = "manual"
        elif manual_flag != "include":
            if is_hol_day:
                excl_reason = "holiday"
            elif ov_guests_h >= _OVERRIDE_EXCLUDE_MIN_HOURS:
                excl_reason = "guests"
            elif ov_away_h >= _OVERRIDE_EXCLUDE_MIN_HOURS:
                excl_reason = "away"

        t_arr = temps_hist.get(d_str)
        raw_days.append(
            {
                "date": d_str,
                "d_obj": d_obj,
                "dow_idx": dow_idx,
                "parent_type": parent_type,
                "weight": weight,
                "vals": vals,
                "t_arr": t_arr if (isinstance(t_arr, list) and len(t_arr) == 24) else None,
                "active_hrs": active_hrs,
                "total_kwh": day_total,
                "manual_flag": manual_flag,
                "excl_reason": excl_reason,
            }
        )

    # Pass 2: Automatic +-40% whole-day anomaly guard per parent bucket (catches Twixmas / hosting spikes)
    for p_kind in ("weekday", "weekend"):
        complete_totals = sorted(
            r["total_kwh"]
            for r in raw_days
            if r["parent_type"] == p_kind
            and r["excl_reason"] is None
            and r["active_hrs"] >= 18
            and r["total_kwh"] > 0.5
        )
        if len(complete_totals) >= _ANOMALY_MIN_NORMAL_DAYS:
            mid = len(complete_totals) // 2
            med = (
                complete_totals[mid]
                if len(complete_totals) % 2 == 1
                else 0.5 * (complete_totals[mid - 1] + complete_totals[mid])
            )
            lo_cut = med * (1.0 - _ANOMALY_DEV_FRAC)
            hi_cut = med * (1.0 + _ANOMALY_DEV_FRAC)
            for r in raw_days:
                if (
                    r["parent_type"] == p_kind
                    and r["excl_reason"] is None
                    and r["manual_flag"] != "include"
                    and r["active_hrs"] >= 18
                    and (r["total_kwh"] < lo_cut or r["total_kwh"] > hi_cut)
                ):
                    r["excl_reason"] = "anomaly"

    wk_buckets: list[list[tuple[float, float]]] = [[] for _ in range(24)]
    we_buckets: list[list[tuple[float, float]]] = [[] for _ in range(24)]
    all_buckets: list[list[tuple[float, float]]] = [[] for _ in range(24)]
    dow_buckets: list[list[list[tuple[float, float]]]] = [[[] for _ in range(24)] for _ in range(7)]
    weekday_dates: set[str] = set()
    weekend_dates: set[str] = set()
    dow_dates: list[set[str]] = [set() for _ in range(7)]
    parsed_days: list[tuple[str, datetime.date, str, float, list[float], list[float | None] | None]] = []
    excluded_days_count = 0

    for r in raw_days:
        if r["excl_reason"] is not None:
            excluded_days_count += 1
            continue
        d_str = r["date"]
        d_obj = r["d_obj"]
        d_type = r["parent_type"]
        dow_idx = r["dow_idx"]
        weight = r["weight"]
        vals = r["vals"]
        for h in range(24):
            v = float(vals[h] or 0.0)
            if v > 0.01:
                all_buckets[h].append((v, weight))
                dow_buckets[dow_idx][h].append((v, weight))
                if d_type == "weekend":
                    we_buckets[h].append((v, weight))
                else:
                    wk_buckets[h].append((v, weight))
        if d_type == "weekend":
            weekend_dates.add(d_str)
        else:
            weekday_dates.add(d_str)
        dow_dates[dow_idx].add(d_str)
        parsed_days.append((d_str, d_obj, d_type, weight, vals, r["t_arr"]))

    combined_profile = [
        round(_weighted_trimmed_mean(all_buckets[h]), 3)
        if all_buckets[h]
        else legacy_profile[h]
        for h in range(24)
    ]

    weekday_profile: list[float] = []
    weekend_profile: list[float] = []
    for h in range(24):
        wk_n = len(wk_buckets[h])
        we_n = len(we_buckets[h])
        if wk_n >= 2:
            wk_val = _weighted_trimmed_mean(wk_buckets[h])
        elif wk_n == 1:
            wk_val = 0.65 * wk_buckets[h][0][0] + 0.35 * combined_profile[h]
        else:
            wk_val = combined_profile[h]

        if we_n >= 2:
            we_val = _weighted_trimmed_mean(we_buckets[h])
        elif we_n == 1:
            we_val = 0.65 * we_buckets[h][0][0] + 0.35 * combined_profile[h]
        else:
            we_val = combined_profile[h]

        weekday_profile.append(round(max(0.05, wk_val), 3))
        weekend_profile.append(round(max(0.05, we_val), 3))

    # Build 7 individual Mon..Sun profiles with smooth sample-count shrinkage toward parent Weekday/Weekend
    dow_profiles_by_idx: list[list[float]] = []
    for dow_idx in range(7):
        parent_arr = weekend_profile if dow_idx >= 5 else weekday_profile
        prof: list[float] = []
        for h in range(24):
            pts = dow_buckets[dow_idx][h]
            n_pts = len(pts)
            if n_pts > 0:
                raw_d = _weighted_trimmed_mean(pts)
                w_d = n_pts / (n_pts + _DOW_SHRINKAGE_K)
                blended = (w_d * raw_d) + ((1.0 - w_d) * parent_arr[h])
            else:
                blended = parent_arr[h]
            prof.append(round(max(0.05, blended), 3))
        dow_profiles_by_idx.append(prof)

    dow_profiles: dict[str, list[float]] = {_DOW_KEYS[i]: dow_profiles_by_idx[i] for i in range(7)}
    dow_days: dict[str, int] = {_DOW_KEYS[i]: len(dow_dates[i]) for i in range(7)}

    reason_labels = {
        "manual": "Excluded",
        "holiday": "Holiday",
        "guests": "Guests",
        "away": "Away",
        "anomaly": "Unusual Day",
    }
    recent_days_meta: list[dict[str, Any]] = []
    for r in sorted(raw_days, key=lambda x: x["date"], reverse=True)[:21]:
        d_obj = r["d_obj"]
        ex_r = r["excl_reason"]
        recent_days_meta.append(
            {
                "date": r["date"],
                "label": d_obj.strftime("%a %d %b"),
                "dow_key": _DOW_KEYS[r["dow_idx"]],
                "total_kwh": round(float(r["total_kwh"]), 1),
                "excluded": ex_r is not None,
                "reason": ex_r or "normal",
                "reason_label": reason_labels.get(ex_r, "Included") if ex_r else "Included",
                "manual_override": r["manual_flag"],
            }
        )

    heat_band_samples: dict[str, list[tuple[float, float, float]]] = {
        "overnight": [],
        "daytime": [],
        "evening": [],
    }
    cool_band_samples: dict[str, list[tuple[float, float, float]]] = {
        "overnight": [],
        "daytime": [],
        "evening": [],
    }
    all_heat_samples: list[tuple[float, float, float]] = []
    all_cool_samples: list[tuple[float, float, float]] = []
    observed_temps: list[float] = []
    observed_grid: list[list[bool]] = [[False] * 12 for _ in range(6)]
    band_temp_vals: dict[str, list[float]] = {"overnight": [], "daytime": [], "evening": []}

    for _, _, d_type, weight, vals, t_arr in parsed_days:
        if t_arr is None:
            continue
        base_arr = weekend_profile if d_type == "weekend" else weekday_profile
        for h in range(24):
            raw_t = t_arr[h]
            v = float(vals[h] or 0.0)
            if raw_t is None or v <= 0.01:
                continue
            t_c = float(raw_t)
            observed_temps.append(t_c)
            observed_grid[_temp_to_surface_idx(t_c)][h // 2] = True
            band = _hour_to_band(h)
            band_temp_vals[band].append(t_c)
            resid = v - base_arr[h]
            hdd = max(0.0, LOAD_HEAT_BASE_C - t_c)
            cdd = max(0.0, t_c - LOAD_COOL_BASE_C)
            heat_band_samples[band].append((hdd, resid, weight))
            cool_band_samples[band].append((cdd, resid, weight))
            all_heat_samples.append((hdd, resid, weight))
            all_cool_samples.append((cdd, resid, weight))

    temp_samples = len(observed_temps)
    temp_span_c = round((max(observed_temps) - min(observed_temps)), 1) if len(observed_temps) >= 2 else 0.0
    mean_obs_temp_c = round(sum(observed_temps) / len(observed_temps), 1) if observed_temps else LOAD_HEAT_BASE_C

    band_heat_slopes: dict[str, float] = {"overnight": 0.0, "daytime": 0.0, "evening": 0.0}
    band_cool_slopes: dict[str, float] = {"overnight": 0.0, "daytime": 0.0, "evening": 0.0}
    band_ref_hdd: dict[str, float] = {"overnight": 0.0, "daytime": 0.0, "evening": 0.0}
    band_ref_cdd: dict[str, float] = {"overnight": 0.0, "daytime": 0.0, "evening": 0.0}
    global_heat_r = 0.0
    global_cool_r = 0.0

    if temp_samples >= _MIN_THERMAL_SAMPLES and temp_span_c >= _MIN_THERMAL_TEMP_SPAN_C:
        global_heat_slope, global_heat_r = _fit_degree_day_slope(all_heat_samples)
        global_cool_slope, global_cool_r = _fit_degree_day_slope(all_cool_samples)
        for b_name, _ in _THERMAL_BANDS:
            b_temps = band_temp_vals[b_name]
            if b_temps:
                band_ref_hdd[b_name] = sum(max(0.0, LOAD_HEAT_BASE_C - t) for t in b_temps) / len(b_temps)
                band_ref_cdd[b_name] = sum(max(0.0, t - LOAD_COOL_BASE_C) for t in b_temps) / len(b_temps)
            if len(heat_band_samples[b_name]) >= 10:
                s_h, _ = _fit_degree_day_slope(heat_band_samples[b_name])
                band_heat_slopes[b_name] = s_h if s_h > 0.0 else round(global_heat_slope * 0.7, 4)
            else:
                band_heat_slopes[b_name] = global_heat_slope

            if len(cool_band_samples[b_name]) >= 10:
                s_c, _ = _fit_degree_day_slope(cool_band_samples[b_name])
                band_cool_slopes[b_name] = s_c if s_c > 0.0 else round(global_cool_slope * 0.7, 4)
            else:
                band_cool_slopes[b_name] = global_cool_slope

    heat_slope_avg = round(
        (band_heat_slopes["overnight"] * 6.0 + band_heat_slopes["daytime"] * 11.0 + band_heat_slopes["evening"] * 7.0) / 24.0,
        4,
    )
    cool_slope_avg = round(
        (band_cool_slopes["overnight"] * 6.0 + band_cool_slopes["daytime"] * 11.0 + band_cool_slopes["evening"] * 7.0) / 24.0,
        4,
    )
    thermal_active = bool(heat_slope_avg >= 0.005 or cool_slope_avg >= 0.005)

    active_day_type, is_holiday, workday_eid = resolve_day_type(
        coordinator.hass, today_date, today_date=today_date
    )

    controls = coordinator.controls
    smart_enabled = bool(controls.get("smart_load_forecaster", DEFAULT_SMART_LOAD_FORECASTER))
    scaling_pct = max(
        50.0,
        min(
            150.0,
            float(controls.get("load_forecast_scaling", DEFAULT_LOAD_FORECAST_SCALING_PCT)),
        ),
    )
    drift_cap_pct = max(
        0.0,
        min(
            50.0,
            float(controls.get("load_drift_cap", DEFAULT_LOAD_DRIFT_CAP_PCT)),
        ),
    )
    from .plan_overrides import get_active_plan_override

    ov = get_active_plan_override(coordinator, now=now)
    ov_load_mult = float(ov.get("load_scale_mult", 1.0)) if ov else 1.0
    scale_mult = max(0.30, min(2.00, (scaling_pct / 100.0) * ov_load_mult))

    def _eval_base_plus_thermal(
        d_type: str,
        hour: int,
        temp_c: float | None,
        dow_idx: int | None = None,
    ) -> float:
        if dow_idx is not None and 0 <= dow_idx < 7:
            base_val = dow_profiles_by_idx[dow_idx][hour]
        else:
            base_val = (
                weekend_profile[hour]
                if d_type == "weekend"
                else weekday_profile[hour]
            )
        if temp_c is None or not thermal_active:
            return base_val
        band = _hour_to_band(hour)
        hdd_delta = max(0.0, LOAD_HEAT_BASE_C - temp_c) - band_ref_hdd[band]
        cdd_delta = max(0.0, temp_c - LOAD_COOL_BASE_C) - band_ref_cdd[band]
        adj = (band_heat_slopes[band] * hdd_delta) + (band_cool_slopes[band] * cdd_delta)
        return max(base_val * 0.35, min(base_val * 2.5, base_val + adj))

    today_actual_raw = store.get("today_hourly_usage") or [0.0] * 24
    today_actual = [
        round(max(0.0, float(today_actual_raw[h])), 3)
        if h < len(today_actual_raw)
        else 0.0
        for h in range(24)
    ]
    today_temps = temps_hist.get(today_str)
    live_temp_c = get_live_outdoor_temp_c(coordinator)

    completed_hours = 0
    actual_sum = 0.0
    expected_sum = 0.0
    for h in range(0, min(24, now.hour)):
        obs_v = today_actual[h]
        if obs_v <= 0.005:
            continue
        t_h = (
            float(today_temps[h])
            if (isinstance(today_temps, list) and h < len(today_temps) and today_temps[h] is not None)
            else live_temp_c
        )
        today_dow_idx = 6 if is_holiday else today_date.weekday()
        exp_v = _eval_base_plus_thermal(active_day_type, h, t_h, dow_idx=today_dow_idx)
        if exp_v > 0.01:
            completed_hours += 1
            actual_sum += obs_v
            expected_sum += exp_v

    drift_factor = 1.0
    raw_drift_ratio = 1.0
    drift_active = False
    if (
        drift_cap_pct > 0.0
        and completed_hours >= _DRIFT_MIN_HOURS
        and expected_sum >= _DRIFT_MIN_BASELINE_KWH
    ):
        raw_drift_ratio = actual_sum / expected_sum
        cap_frac = drift_cap_pct / 100.0
        drift_factor = max(1.0 - cap_frac, min(1.0 + cap_frac, raw_drift_ratio))
        drift_active = abs(drift_factor - 1.0) >= 0.01

    # Auto-derive household P10 high-load multiplier from empirical 85th percentile of completed daily totals
    day_load_ratios: list[float] = []
    for _d_str, _d_obj, d_type, _weight, vals, t_arr in parsed_days:
        valid_hrs = sum(1 for h in range(24) if float(vals[h] or 0.0) > 0.01)
        if valid_hrs < 18:
            continue
        actual_day_kwh = sum(max(0.0, float(vals[h] or 0.0)) for h in range(24))
        exp_day_kwh = sum(
            _eval_base_plus_thermal(d_type, h, t_arr[h] if t_arr is not None else None)
            for h in range(24)
        )
        if actual_day_kwh >= 1.0 and exp_day_kwh >= 1.0:
            day_load_ratios.append(actual_day_kwh / exp_day_kwh)

    if len(day_load_ratios) >= 7:
        sr = sorted(day_load_ratios)
        pos = 0.85 * (len(sr) - 1)
        lo_i = int(math.floor(pos))
        hi_i = min(len(sr) - 1, lo_i + 1)
        frac = pos - lo_i
        p85_ratio = sr[lo_i] * (1.0 - frac) + sr[hi_i] * frac
        p10_load_scale = round(max(1.05, min(1.25, p85_ratio)), 3)
        p10_load_source = "learned"
    else:
        p10_load_scale = 1.10
        p10_load_source = "default"
    p10_load_buffer_pct = round((p10_load_scale - 1.0) * 100.0, 1)

    return {
        "now": now,
        "today_date": today_date,
        "smart_enabled": smart_enabled,
        "scaling_pct": round(scaling_pct, 1),
        "scale_mult": scale_mult,
        "drift_cap_pct": round(drift_cap_pct, 1),
        "legacy_profile": legacy_profile,
        "combined_profile": combined_profile,
        "weekday_profile": weekday_profile,
        "weekend_profile": weekend_profile,
        "weekday_days": len(weekday_dates),
        "weekend_days": len(weekend_dates),
        "dow_profiles": dow_profiles,
        "dow_days": dow_days,
        "active_dow_key": _DOW_KEYS[6 if is_holiday else today_date.weekday()],
        "excluded_days_count": excluded_days_count,
        "recent_days": recent_days_meta,
        "active_day_type": active_day_type,
        "is_holiday": is_holiday,
        "workday_entity": workday_eid,
        "today_actual": today_actual,
        "live_temp_c": live_temp_c,
        "thermal": {
            "active": thermal_active,
            "heat_base_c": LOAD_HEAT_BASE_C,
            "cool_base_c": LOAD_COOL_BASE_C,
            "heat_slope_avg": heat_slope_avg,
            "cool_slope_avg": cool_slope_avg,
            "band_heat_slopes": band_heat_slopes,
            "band_cool_slopes": band_cool_slopes,
            "band_ref_hdd": band_ref_hdd,
            "band_ref_cdd": band_ref_cdd,
            "heat_corr_r": global_heat_r,
            "cool_corr_r": global_cool_r,
            "temp_samples": temp_samples,
            "temp_span_c": temp_span_c,
            "mean_obs_temp_c": mean_obs_temp_c,
        },
        "drift": {
            "active": drift_active,
            "factor": round(drift_factor, 3),
            "raw_ratio": round(raw_drift_ratio, 3),
            "completed_hours": completed_hours,
            "cap_pct": round(drift_cap_pct, 1),
        },
        "p10_load_scale": p10_load_scale,
        "p10_load_buffer_pct": p10_load_buffer_pct,
        "p10_load_source": p10_load_source,
        "p10_load_days_sampled": len(day_load_ratios),
        "observed_grid": observed_grid,
        "_eval_base_plus_thermal": _eval_base_plus_thermal,
    }


def predict_hourly_load_kwh(
    model: dict[str, Any],
    hass: Any,
    slot_dt: datetime.datetime,
    *,
    outdoor_temp_c: float | None = None,
    day_type_cache: dict[datetime.date, str] | None = None,
) -> float:
    """Predict residual household load (kWh) for a single future/current hour slot_dt."""
    hr = slot_dt.hour
    scale_mult = float(model["scale_mult"])
    if not model["smart_enabled"]:
        return round(max(0.05, float(model["legacy_profile"][hr]) * scale_mult), 3)

    d_date = slot_dt.date()
    today_date: datetime.date = model["today_date"]
    is_hol = False
    if d_date == today_date:
        d_type = str(model["active_day_type"])
        is_hol = bool(model.get("is_holiday", False))
    elif day_type_cache is not None and d_date in day_type_cache:
        cached = day_type_cache[d_date]
        if cached == "holiday":
            d_type = "weekend"
            is_hol = True
        else:
            d_type = cached
    else:
        d_type, is_hol, _ = resolve_day_type(hass, d_date, today_date=today_date)
        if day_type_cache is not None:
            day_type_cache[d_date] = "holiday" if is_hol else d_type

    dow_idx = 6 if is_hol else d_date.weekday()
    t_c = outdoor_temp_c if outdoor_temp_c is not None else model["live_temp_c"]
    base_therm = model["_eval_base_plus_thermal"](d_type, hr, t_c, dow_idx=dow_idx)

    drift_mult = 1.0
    drift = model["drift"]
    now_dt: datetime.datetime = model["now"]
    if drift["active"] and d_date == today_date and hr >= now_dt.hour:
        hrs_ahead = max(0.0, float(hr - now_dt.hour))
        decay = max(0.0, 1.0 - (hrs_ahead / _DRIFT_DECAY_HOURS))
        drift_mult = 1.0 + (float(drift["factor"]) - 1.0) * decay

    return round(max(0.05, base_therm * drift_mult * scale_mult), 3)


def build_load_forecast_horizon(
    coordinator: GridIQCoordinator,
    start_dt: datetime.datetime,
    *,
    hours: int = 48,
    outdoor_temp_horizon_hourly: list[float | None] | None = None,
    now: datetime.datetime | None = None,
) -> tuple[list[float], dict[str, Any]]:
    """Build an N-hour residual household load forecast (kWh/h) + computed model metadata."""
    model = compute_load_model(coordinator, now=now)
    day_type_cache: dict[datetime.date, str] = {}
    out: list[float] = []
    for i in range(max(1, hours)):
        dt_h = start_dt + datetime.timedelta(hours=i)
        t_h = (
            outdoor_temp_horizon_hourly[i]
            if (outdoor_temp_horizon_hourly is not None and i < len(outdoor_temp_horizon_hourly))
            else None
        )
        out.append(
            predict_hourly_load_kwh(
                model,
                coordinator.hass,
                dt_h,
                outdoor_temp_c=t_h,
                day_type_cache=day_type_cache,
            )
        )
    return out, model


def get_load_learning_payload(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Return JSON-serializable Household Load Learning payload for WebSocket & 3D Surface plot."""
    model = compute_load_model(coordinator, now=now)
    now_dt: datetime.datetime = model["now"]
    today_midnight = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    eval_fn = model["_eval_base_plus_thermal"]
    scale_mult = float(model["scale_mult"])

    day_type_cache: dict[datetime.date, str] = {model["today_date"]: model["active_day_type"]}
    today_forecast = [
        predict_hourly_load_kwh(
            model,
            coordinator.hass,
            today_midnight + datetime.timedelta(hours=h),
            day_type_cache=day_type_cache,
        )
        for h in range(24)
    ]

    surface_weekday: list[list[float]] = []
    surface_weekend: list[list[float]] = []
    max_kw = 1.0
    for t_mid in LOAD_SURFACE_TEMP_MIDS:
        wk_row: list[float] = []
        we_row: list[float] = []
        for b in range(12):
            h0 = b * 2
            h1 = h0 + 1
            v_wk = 0.5 * (eval_fn("weekday", h0, t_mid) + eval_fn("weekday", h1, t_mid)) * scale_mult
            v_we = 0.5 * (eval_fn("weekend", h0, t_mid) + eval_fn("weekend", h1, t_mid)) * scale_mult
            wk_row.append(round(v_wk, 2))
            we_row.append(round(v_we, 2))
            max_kw = max(max_kw, v_wk, v_we)
        surface_weekday.append(wk_row)
        surface_weekend.append(we_row)

    max_kw_ceil = round(max(1.5, math.ceil(max_kw * 2.0) / 2.0), 1)
    live_temp = model["live_temp_c"]
    cur_hr = now_dt.hour
    live_pred_kw = today_forecast[cur_hr] if 0 <= cur_hr < 24 else 1.0

    tmrw_date = model["today_date"] + datetime.timedelta(days=1)
    tmrw_day_type, tmrw_is_holiday, _ = resolve_day_type(
        coordinator.hass, tmrw_date, today_date=model["today_date"]
    )

    return {
        "smart_enabled": bool(model["smart_enabled"]),
        "scaling_pct": model["scaling_pct"],
        "drift_cap_pct": model["drift_cap_pct"],
        "active_day_type": model["active_day_type"],
        "is_holiday": bool(model["is_holiday"]),
        "tomorrow_day_type": tmrw_day_type,
        "tomorrow_is_holiday": bool(tmrw_is_holiday),
        "workday_entity": model["workday_entity"],
        "weekday_days": model["weekday_days"],
        "weekend_days": model["weekend_days"],
        "weekday_daily_kwh": round(sum(model["weekday_profile"]) * scale_mult, 1),
        "weekend_daily_kwh": round(sum(model["weekend_profile"]) * scale_mult, 1),
        "today_forecast_kwh": round(sum(today_forecast), 1),
        "weekday_profile": [round(v * scale_mult, 3) for v in model["weekday_profile"]],
        "weekend_profile": [round(v * scale_mult, 3) for v in model["weekend_profile"]],
        "combined_profile": [round(v * scale_mult, 3) for v in model["combined_profile"]],
        "dow_profiles": {
            k: [round(v * scale_mult, 3) for v in arr]
            for k, arr in (model.get("dow_profiles") or {}).items()
        },
        "dow_daily_kwh": {
            k: round(sum(arr) * scale_mult, 1)
            for k, arr in (model.get("dow_profiles") or {}).items()
        },
        "dow_days": dict(model.get("dow_days") or {}),
        "active_dow_key": model.get("active_dow_key") or _DOW_KEYS[model["today_date"].weekday()],
        "tomorrow_dow_key": _DOW_KEYS[6 if tmrw_is_holiday else tmrw_date.weekday()],
        "excluded_days_count": int(model.get("excluded_days_count", 0)),
        "recent_days": list(model.get("recent_days") or []),
        "today_forecast": today_forecast,
        "today_actual": model["today_actual"],
        "thermal": {
            "active": bool(model["thermal"]["active"]),
            "heat_base_c": model["thermal"]["heat_base_c"],
            "cool_base_c": model["thermal"]["cool_base_c"],
            "heat_slope_avg": model["thermal"]["heat_slope_avg"],
            "cool_slope_avg": model["thermal"]["cool_slope_avg"],
            "band_heat_slopes": model["thermal"]["band_heat_slopes"],
            "band_cool_slopes": model["thermal"]["band_cool_slopes"],
            "temp_samples": model["thermal"]["temp_samples"],
            "temp_span_c": model["thermal"]["temp_span_c"],
            "mean_obs_temp_c": model["thermal"]["mean_obs_temp_c"],
        },
        "drift": model["drift"],
        "p10_load_scale": model["p10_load_scale"],
        "p10_load_buffer_pct": model["p10_load_buffer_pct"],
        "p10_load_source": model["p10_load_source"],
        "p10_load_days_sampled": model["p10_load_days_sampled"],
        "surface": {
            "temp_mids": LOAD_SURFACE_TEMP_MIDS,
            "temp_labels": LOAD_SURFACE_TEMP_LABELS,
            "hour_mids": LOAD_SURFACE_HOUR_MIDS,
            "hour_labels": LOAD_SURFACE_HOUR_LABELS,
            "weekday_grid": surface_weekday,
            "weekend_grid": surface_weekend,
            "observed_grid": model["observed_grid"],
            "max_kw": max_kw_ceil,
            "live_temp_c": live_temp if live_temp is not None else 12.5,
            "live_temp_measured": live_temp is not None,
            "live_hour": cur_hr + (now_dt.minute / 60.0),
            "live_predicted_kw": round(live_pred_kw, 2),
        },
        "heat_pump_separated": bool(coordinator.heat_pump_enabled),
        "last_updated": now_dt.isoformat(),
    }


def count_completed_usage_days(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> int:
    """Count distinct completed historical days (excluding today) with valid home usage data."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None)
    today_date = now.date()
    today_str = today_date.strftime("%Y-%m-%d")
    history = (coordinator.storage.data or {}).get("daily_usage_history") or {}
    if not isinstance(history, dict):
        return 0
    valid_days = 0
    for d_str, vals in history.items():
        if d_str == today_str or not isinstance(vals, list) or len(vals) != 24:
            continue
        try:
            d_obj = datetime.date.fromisoformat(str(d_str))
        except ValueError:
            continue
        age_days = max(0, (today_date - d_obj).days)
        if age_days > 45:
            continue
        if any(float(v or 0.0) > 0.01 for v in vals):
            valid_days += 1
    return valid_days


def get_shadow_mode_status(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Evaluate effective Shadow Mode (read-only learning) state.

    Shadow Mode is active when either:
    1. Manually enabled via the Shadow Mode toggle (`controls["shadow_mode"] == True`), OR
    2. Auto-enforced because fewer than `DEFAULT_SHADOW_MIN_HISTORY_DAYS` (7 full Mon-Sun days)
       of completed home usage history exist and the user has not explicitly clicked Go Live Early.
    """
    min_days = int(DEFAULT_SHADOW_MIN_HISTORY_DAYS)
    days_logged = count_completed_usage_days(coordinator, now=now)
    bypass = coordinator.storage.get_shadow_mode_bypass()
    manual = bool(coordinator.controls.get("shadow_mode", DEFAULT_SHADOW_MODE))
    forced = (days_logged < min_days) and (not bypass)
    active = manual or forced
    days_rem = max(0, min_days - days_logged)

    if forced and manual:
        reason = f"Learning Home Usage ({days_logged}/{min_days} days) & Manual Shadow Mode ON — zero inverter writes."
    elif forced:
        reason = (
            f"Auto-Learning ({days_logged}/{min_days} days logged) — GridIQ is building your weekday/weekend "
            f"load & solar profile before taking live inverter control ({days_rem}d remaining)."
        )
    elif manual:
        reason = "Shadow Mode enabled manually — running full 48h DP planning & learning with zero inverter writes."
    else:
        reason = "Live Control active."

    return {
        "active": active,
        "manual": manual,
        "forced": forced,
        "bypass_min_days": bypass,
        "days_logged": days_logged,
        "min_days": min_days,
        "days_remaining": days_rem,
        "reason": reason,
    }
