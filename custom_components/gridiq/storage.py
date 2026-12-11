"""Persistent storage manager for GridIQ profiles, damping, and calibration."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    DEFAULT_DESIGN_HTC,
    DEFAULT_HOME_TAU,
    DEFAULT_SOLAR_GAIN_GAMMA,
    STORAGE_KEY,
    STORAGE_VERSION,
)


def _default_data() -> dict[str, Any]:
    """Return initial default structure for GridIQ persistent storage."""
    return {
        # 24-hour rolling average household base load (kWh per hour 00..23)
        "hourly_load_profile": [1.0] * 24,
        # Date-keyed daily cumulative/hourly load records {"YYYY-MM-DD": [24 floats]}
        "daily_usage_history": {},
        # Today's incremental hourly household usage [24 floats]
        "today_hourly_usage": [0.0] * 24,
        # 24-hour solar forecast damping multipliers (0.0 .. 1.0)
        "solar_damping_factors": [1.0] * 24,
        # Date-keyed daily PV generation records {"YYYY-MM-DD": [24 floats]}
        "pv_daily_history": {},
        # Single-day restart-proof PV yield accumulator (auto-reset at midnight)
        "today_pv_tracker": {
            "date": "",
            "accumulated_kwh": 0.0,
            "last_raw_kwh": None,
        },
        # Single-day thermal hourly timeline cache (max 24 rows, auto-wiped at midnight)
        "today_thermal_cache": {
            "date": "",
            "rows": [],
        },
        # Thermal envelope calibration history & learned constants
        "home_htc": DEFAULT_DESIGN_HTC,
        "home_tau": DEFAULT_HOME_TAU,
        "solar_gain_gamma": DEFAULT_SOLAR_GAIN_GAMMA,
        "tau_runs": [],
        "solar_gain_runs": [],
        "daily_billing": {},
        # Passive battery usable capacity & round-trip efficiency learner state
        "battery_learning": {
            "learned_capacity_kwh": None,
            "learned_rte": None,
            "capacity_samples_count": 0,
            "rte_samples_count": 0,
            "capacity_runs": [],
            "rte_runs": [],
        },
    }


class GridIQStorage:
    """Manages persistent GridIQ data inside Home Assistant .storage."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: dict[str, Any] = _default_data()

    async def async_load(self) -> dict[str, Any]:
        """Load persisted data from disk, merging any missing default keys."""
        stored = await self._store.async_load()
        defaults = _default_data()
        if isinstance(stored, dict):
            defaults.update(stored)
        self.data = defaults
        return self.data

    async def async_save(self) -> None:
        """Persist current data to disk."""
        await self._store.async_save(self.data)

    def get_today_thermal_rows(self, date_str: str) -> list[dict[str, Any]]:
        """Return cached thermal hourly rows for today (wiping stale prior-day entries)."""
        cache = self.data.get("today_thermal_cache")
        if isinstance(cache, dict) and cache.get("date") == date_str:
            rows = cache.get("rows")
            if isinstance(rows, list):
                return [dict(r) for r in rows if isinstance(r, dict)]
        self.data["today_thermal_cache"] = {"date": date_str, "rows": []}
        return []

    def save_today_thermal_rows(
        self, date_str: str, rows: list[dict[str, Any]]
    ) -> None:
        """Persist today's thermal hourly rows only (capped at 24 hourly slots)."""
        today_only = [
            dict(r)
            for r in rows
            if isinstance(r, dict) and str(r.get("datetime", "")).startswith(date_str)
        ]
        self.data["today_thermal_cache"] = {
            "date": date_str,
            "rows": today_only[:24],
        }

    def update_today_pv_kwh(
        self,
        date_str: str,
        *,
        hour: int = 12,
        raw_pv_kwh: float | None = None,
        fallback_delta_kwh: float = 0.0,
    ) -> float:
        """Track cumulative daily PV yield across mid-day HA restarts and sensor resets."""
        tracker = self.data.get("today_pv_tracker")
        if not isinstance(tracker, dict) or tracker.get("date") != date_str:
            if raw_pv_kwh is not None and raw_pv_kwh >= 0.0:
                raw_val = float(raw_pv_kwh)
                # Guard against an upstream sensor that has not yet reset to 0 right after midnight
                if hour < 4 and raw_val > 0.5:
                    tracker = {
                        "date": date_str,
                        "accumulated_kwh": 0.0,
                        "last_raw_kwh": round(raw_val, 4),
                    }
                else:
                    tracker = {
                        "date": date_str,
                        "accumulated_kwh": round(raw_val, 4),
                        "last_raw_kwh": round(raw_val, 4),
                    }
            else:
                init_val = max(0.0, float(fallback_delta_kwh))
                tracker = {
                    "date": date_str,
                    "accumulated_kwh": round(init_val, 4),
                    "last_raw_kwh": None,
                }
            self.data["today_pv_tracker"] = tracker
            return round(float(tracker["accumulated_kwh"]), 3)

        acc = float(tracker.get("accumulated_kwh") or 0.0)
        last_raw = tracker.get("last_raw_kwh")

        if raw_pv_kwh is not None and raw_pv_kwh >= 0.0:
            raw_val = float(raw_pv_kwh)
            if last_raw is None:
                acc = max(acc, raw_val)
            elif raw_val >= float(last_raw) - 0.001:
                delta = max(0.0, raw_val - float(last_raw))
                acc = max(acc + delta, raw_val)
            else:
                # Upstream daily PV sensor reset mid-day (e.g. after HA restart):
                # keep pre-restart yield and add post-restart generation on top.
                acc += raw_val
            tracker["accumulated_kwh"] = round(acc, 4)
            tracker["last_raw_kwh"] = round(raw_val, 4)
        elif fallback_delta_kwh > 0.0:
            acc += float(fallback_delta_kwh)
            tracker["accumulated_kwh"] = round(acc, 4)

        self.data["today_pv_tracker"] = tracker
        return round(acc, 3)

    def update_hourly_usage(
        self, date_str: str, hour: int, kwh: float, history_days: int = 14
    ) -> None:
        """Record an hourly household usage sample and recompute the rolling profile."""
        if not (0 <= hour < 24) or kwh < 0:
            return

        history: dict[str, list[float]] = self.data.setdefault("daily_usage_history", {})
        day_arr = history.setdefault(date_str, [0.0] * 24)
        day_arr[hour] = round(kwh, 3)
        self.data["today_hourly_usage"] = list(day_arr)

        # Prune older days beyond history_days
        sorted_dates = sorted(history.keys())
        while len(sorted_dates) > max(1, history_days):
            oldest = sorted_dates.pop(0)
            history.pop(oldest, None)

        # Recompute rolling average across retained days
        profile = [0.0] * 24
        counts = [0] * 24
        for _, vals in history.items():
            for h in range(24):
                if vals[h] > 0:
                    profile[h] += vals[h]
                    counts[h] += 1

        current_profile = self.data.get("hourly_load_profile", [1.0] * 24)
        self.data["hourly_load_profile"] = [
            round(profile[h] / counts[h], 3) if counts[h] > 0 else current_profile[h]
            for h in range(24)
        ]

    def append_tau_run(self, run: dict[str, Any], rolling_avg_tau: float) -> None:
        """Append a thermal decay calibration run and update rolling Tau."""
        runs: list[dict[str, Any]] = self.data.setdefault("tau_runs", [])
        runs.append(run)
        if len(runs) > 30:
            runs.pop(0)
        self.data["home_tau"] = round(rolling_avg_tau, 1)

    def append_solar_gain_run(self, run: dict[str, Any], rolling_avg_gamma: float) -> None:
        """Append a passive solar gain calibration run and update Gamma."""
        runs: list[dict[str, Any]] = self.data.setdefault("solar_gain_runs", [])
        runs.append(run)
        if len(runs) > 30:
            runs.pop(0)
        self.data["solar_gain_gamma"] = round(rolling_avg_gamma, 1)
