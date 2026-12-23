"""Monthly Capacity-Tariff Peak Tracker & Pacing Engine (Phase 3 — EU Peak Shaving).

Supports real-world European grid capacity tariffs cleanly in a single opt-in module:
- Belgium (Flanders `Capaciteitstarief`): 15-min interval, Top-1 monthly peak, 2.5 kW minimum floor,
  total grid import across all phases (solar export excluded), ~€4.5-4.8/kW/month.
- Sweden (`Effektavgift`, e.g. Ellevio / Vattenfall / E.ON): 60-min interval, Top-3 distinct-day peaks,
  optional 50% night weight (22:00-06:00), ~45-81 SEK/kW/month.
- Norway (`Effektledd` / `Kapasitetsledd`): 60-min interval, Top-3 distinct-day peaks, target kW tier cap.

Strictly opt-in (`enable_capacity_tariff = False` by default) so UK installs have zero overhead.
"""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_CAPACITY_FLOOR_KW,
    CONF_CAPACITY_NIGHT_WEIGHT,
    CONF_CAPACITY_RATE_PER_KW_MONTH,
    CONF_CAPACITY_TARGET_KW,
    CONF_CAPACITY_TOP_N_PEAKS,
    CONF_CAPACITY_WINDOW_MIN,
    CONF_ENABLE_CAPACITY_TARIFF,
    DEFAULT_CAPACITY_FLOOR_KW,
    DEFAULT_CAPACITY_NIGHT_WEIGHT,
    DEFAULT_CAPACITY_RATE_PER_KW_MONTH,
    DEFAULT_CAPACITY_TARGET_KW,
    DEFAULT_CAPACITY_TOP_N_PEAKS,
    DEFAULT_CAPACITY_WINDOW_MIN,
    DEFAULT_ENABLE_CAPACITY_TARIFF,
)
from .helpers import parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_MAX_SAMPLE_GAP_SEC = 900.0


def is_capacity_night_hour(hour: int) -> bool:
    """Return True during standard Nordic capacity night-discount hours (22:00-05:59)."""
    h = int(hour) % 24
    return h >= 22 or h < 6


def get_capacity_tariff_settings(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Read normalized opt-in Monthly Capacity-Tariff settings from config."""
    cfg = coordinator.config if isinstance(coordinator.config, dict) else {}
    enabled = bool(cfg.get(CONF_ENABLE_CAPACITY_TARIFF, DEFAULT_ENABLE_CAPACITY_TARIFF))
    raw_win = int(round(float(cfg.get(CONF_CAPACITY_WINDOW_MIN, DEFAULT_CAPACITY_WINDOW_MIN) or DEFAULT_CAPACITY_WINDOW_MIN)))
    window_min = 60 if raw_win >= 45 else 15
    top_n = max(1, min(5, int(round(float(cfg.get(CONF_CAPACITY_TOP_N_PEAKS, DEFAULT_CAPACITY_TOP_N_PEAKS) or DEFAULT_CAPACITY_TOP_N_PEAKS)))))
    floor_kw = max(0.5, min(50.0, float(cfg.get(CONF_CAPACITY_FLOOR_KW, DEFAULT_CAPACITY_FLOOR_KW) or DEFAULT_CAPACITY_FLOOR_KW)))
    target_kw = max(0.0, min(100.0, float(cfg.get(CONF_CAPACITY_TARGET_KW, DEFAULT_CAPACITY_TARGET_KW) or 0.0)))
    rate_major = max(0.0, float(cfg.get(CONF_CAPACITY_RATE_PER_KW_MONTH, DEFAULT_CAPACITY_RATE_PER_KW_MONTH) or 0.0))
    night_weight = max(0.25, min(1.0, float(cfg.get(CONF_CAPACITY_NIGHT_WEIGHT, DEFAULT_CAPACITY_NIGHT_WEIGHT) or 1.0)))
    return {
        "enabled": enabled,
        "window_min": window_min,
        "top_n": top_n,
        "floor_kw": round(floor_kw, 2),
        "target_kw": round(target_kw, 2),
        "rate_per_kw_month": round(rate_major, 3),
        "rate_minor_per_kw_month": round(rate_major * 100.0, 2),
        "night_weight": round(night_weight, 2),
    }


def _compute_peak_metrics(
    daily_peaks_kw: dict[str, float],
    *,
    top_n: int,
    floor_kw: float,
    target_kw: float,
    current_interval_eff_kw: float = 0.0,
) -> tuple[float, float, list[float]]:
    """Return (billed_peak_kw, active_ceiling_kw, top_peaks_list) from month daily peaks."""
    vals = sorted(
        (max(0.0, float(v)) for v in daily_peaks_kw.values()),
        reverse=True,
    )
    top_peaks = vals[:top_n]
    if not top_peaks:
        billed_kw = max(floor_kw, current_interval_eff_kw)
    else:
        billed_kw = max(floor_kw, sum(top_peaks) / float(len(top_peaks)))

    base_target = max(floor_kw, target_kw)
    if top_n == 1:
        locked_kw = top_peaks[0] if top_peaks else 0.0
        active_ceiling_kw = max(base_target, locked_kw)
    else:
        marginal_kw = top_peaks[top_n - 1] if len(top_peaks) >= top_n else 0.0
        active_ceiling_kw = max(base_target, marginal_kw)

    return round(billed_kw, 2), round(active_ceiling_kw, 2), [round(v, 2) for v in top_peaks]


def _norm_local(now: datetime.datetime | None) -> datetime.datetime:
    if now is None:
        return dt_util.now().replace(tzinfo=None, microsecond=0)
    if now.tzinfo is not None:
        return now.replace(tzinfo=None, microsecond=0)
    return now.replace(microsecond=0)


def update_capacity_peak_tracker(
    coordinator: GridIQCoordinator,
    *,
    total_grid_import_kw: float,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Integrate positive grid import across the active 15m/60m billing window and return live pacing budget."""
    settings = get_capacity_tariff_settings(coordinator)
    if not settings["enabled"]:
        return {
            "enabled": False,
            "billed_peak_kw": 0.0,
            "active_ceiling_kw": 0.0,
            "interval_avg_kw": 0.0,
            "realtime_power_limit_kw": None,
            "top_peaks_kw": [],
            **settings,
        }

    now_dt = _norm_local(now)
    win_min = int(settings["window_min"])
    win_hrs = win_min / 60.0
    top_n = int(settings["top_n"])
    floor_kw = float(settings["floor_kw"])
    target_kw = float(settings["target_kw"])
    night_w = float(settings["night_weight"])

    month_key = now_dt.strftime("%Y-%m")
    day_key = now_dt.strftime("%Y-%m-%d")
    win_start = now_dt.replace(minute=(now_dt.minute // win_min) * win_min, second=0, microsecond=0)
    interval_key = win_start.strftime("%Y-%m-%dT%H:%M")

    st = coordinator.storage.get_capacity_tariff_state()
    if st.get("month_key") != month_key:
        st["month_key"] = month_key
        st["interval_key"] = interval_key
        st["interval_import_kwh"] = 0.0
        st["daily_peaks_kw"] = {}
        st["last_sample_iso"] = now_dt.isoformat()
        st["last_import_kw"] = max(0.0, float(total_grid_import_kw))

    imp_kw = max(0.0, float(total_grid_import_kw))
    prev_iso = st.get("last_sample_iso")
    prev_dt = parse_local_naive(prev_iso) if prev_iso else None
    prev_kw = max(0.0, float(st.get("last_import_kw") or 0.0))

    prev_int_key = str(st.get("interval_key") or "")
    if prev_int_key and prev_int_key != interval_key:
        prev_kwh = max(0.0, float(st.get("interval_import_kwh") or 0.0))
        if prev_dt is not None and prev_dt < win_start:
            tail_sec = min(_MAX_SAMPLE_GAP_SEC, max(0.0, (win_start - prev_dt).total_seconds()))
            prev_kwh += prev_kw * (tail_sec / 3600.0)
        prev_start_dt = parse_local_naive(prev_int_key)
        prev_day = prev_int_key[:10]
        prev_w = night_w if (prev_start_dt is not None and is_capacity_night_hour(prev_start_dt.hour)) else 1.0
        prev_eff_kw = (prev_kwh / win_hrs) * prev_w
        if prev_day.startswith(month_key):
            old_day_max = float(st["daily_peaks_kw"].get(prev_day, 0.0))
            if prev_eff_kw > old_day_max:
                st["daily_peaks_kw"][prev_day] = round(prev_eff_kw, 3)

        st["interval_key"] = interval_key
        head_sec = min(_MAX_SAMPLE_GAP_SEC, max(0.0, (now_dt - win_start).total_seconds()))
        st["interval_import_kwh"] = round(imp_kw * (head_sec / 3600.0), 5)
    else:
        st["interval_key"] = interval_key
        if prev_dt is not None and now_dt > prev_dt:
            dt_sec = min(_MAX_SAMPLE_GAP_SEC, (now_dt - prev_dt).total_seconds())
            d_kwh = 0.5 * (prev_kw + imp_kw) * (dt_sec / 3600.0)
            st["interval_import_kwh"] = round(
                max(0.0, float(st.get("interval_import_kwh") or 0.0)) + d_kwh, 5
            )

    st["last_sample_iso"] = now_dt.isoformat()
    st["last_import_kw"] = round(imp_kw, 3)

    cur_weight = night_w if is_capacity_night_hour(now_dt.hour) else 1.0
    elapsed_sec = max(1.0, (now_dt - win_start).total_seconds())
    rem_sec = max(30.0, (win_min * 60.0) - elapsed_sec)
    cur_kwh = max(0.0, float(st.get("interval_import_kwh") or 0.0))
    interval_avg_kw = cur_kwh / win_hrs
    interval_eff_kw = interval_avg_kw * cur_weight

    if interval_eff_kw > float(st["daily_peaks_kw"].get(day_key, 0.0)):
        st["daily_peaks_kw"][day_key] = round(interval_eff_kw, 3)

    billed_peak_kw, active_ceiling_kw, top_peaks = _compute_peak_metrics(
        st["daily_peaks_kw"],
        top_n=top_n,
        floor_kw=floor_kw,
        target_kw=target_kw,
        current_interval_eff_kw=interval_eff_kw,
    )

    allowed_eff_kwh = active_ceiling_kw * win_hrs
    allowed_raw_kwh = allowed_eff_kwh / max(0.25, cur_weight)
    rem_raw_kwh = max(0.0, allowed_raw_kwh - cur_kwh)
    paced_kw = rem_raw_kwh / (rem_sec / 3600.0)
    max_raw_cap = (active_ceiling_kw / max(0.25, cur_weight)) * 1.35
    realtime_power_limit_kw = round(max(0.0, min(max_raw_cap, paced_kw)), 2)

    return {
        "enabled": True,
        "month_key": month_key,
        "interval_key": interval_key,
        "interval_import_kwh": round(cur_kwh, 3),
        "interval_avg_kw": round(interval_avg_kw, 2),
        "interval_eff_kw": round(interval_eff_kw, 2),
        "active_weight": round(cur_weight, 2),
        "billed_peak_kw": billed_peak_kw,
        "active_ceiling_kw": active_ceiling_kw,
        "realtime_power_limit_kw": realtime_power_limit_kw,
        "top_peaks_kw": top_peaks,
        "estimated_monthly_fee": round(billed_peak_kw * float(settings["rate_per_kw_month"]), 2),
        **settings,
    }


def get_capacity_tariff_snapshot(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Read-only snapshot of current Monthly Capacity-Tariff metrics (for DP & WebSocket)."""
    settings = get_capacity_tariff_settings(coordinator)
    if not settings["enabled"]:
        return {
            "enabled": False,
            "billed_peak_kw": 0.0,
            "active_ceiling_kw": 0.0,
            "top_peaks_kw": [],
            **settings,
        }
    st = coordinator.storage.get_capacity_tariff_state()
    billed_kw, ceiling_kw, top_peaks = _compute_peak_metrics(
        st.get("daily_peaks_kw") or {},
        top_n=int(settings["top_n"]),
        floor_kw=float(settings["floor_kw"]),
        target_kw=float(settings["target_kw"]),
    )
    return {
        "enabled": True,
        "month_key": str(st.get("month_key") or ""),
        "billed_peak_kw": billed_kw,
        "active_ceiling_kw": ceiling_kw,
        "top_peaks_kw": top_peaks,
        "estimated_monthly_fee": round(billed_kw * float(settings["rate_per_kw_month"]), 2),
        **settings,
    }
