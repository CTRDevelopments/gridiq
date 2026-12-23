"""Generic / Custom Solar Forecast Entity adapter (`wh_period`, `watts`, or Solcast-shaped attrs)."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ...const import (
    CONF_SOLAR_FORECAST_ENTITIES,
    SOLAR_BACKEND_GENERIC,
)
from .base_solar import (
    BaseSolarForecastAdapter,
    SolarForecastCapabilities,
    SolarForecastDay,
    _normalize_entity_list,
    _parse_hourly_series_from_attrs,
)

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator


class GenericSolarAdapter(BaseSolarForecastAdapter):
    """Catch-all adapter summing 1..N custom/template forecast sensors."""

    adapter_id = SOLAR_BACKEND_GENERIC
    display_name = "Generic / Custom Solar Forecast Entity (No P10/P90 Bands by Default)"
    short_label = "Solar Forecast"
    caveat_note = (
        "Reads wh_period, watts, detailedHourly, or detailedForecast from any user-selected sensor(s). "
        "Two-way API dampening sync is disabled (local 24h shading damping still runs inside GridIQ), and "
        "Clear-Day PV Drop alerts use a stricter ≥55% threshold unless P10 confidence bands are provided."
    )
    platforms = ()
    capabilities = SolarForecastCapabilities(
        supports_confidence_bands=False,
        supports_external_dampening_write=False,
        supports_manual_poll=False,
        supports_sub_hourly=True,
        supports_multi_entity_sum=True,
        fetch_mode="state_attr",
    )

    def is_configured(self, config: dict[str, Any]) -> bool:
        return bool(_normalize_entity_list(config.get(CONF_SOLAR_FORECAST_ENTITIES)))

    def _collect_all(
        self, coordinator: GridIQCoordinator
    ) -> tuple[dict[datetime.date, list[float]], dict[datetime.date, dict[str, float]], dict[datetime.date, list[float]] | None]:
        sum_h: dict[datetime.date, list[float]] = {}
        sum_s: dict[datetime.date, dict[str, float]] = {}
        sum_p10: dict[datetime.date, list[float]] = {}
        any_p10 = False
        for eid in _normalize_entity_list(coordinator.config.get(CONF_SOLAR_FORECAST_ENTITIES)):
            st = coordinator.hass.states.get(eid)
            if st is None:
                continue
            h_map, s_map, p10_map = _parse_hourly_series_from_attrs(getattr(st, "attributes", None) or {})
            for d, arr in h_map.items():
                dst = sum_h.setdefault(d, [0.0] * 24)
                for h in range(24):
                    dst[h] = round(dst[h] + arr[h], 4)
            for d, smap in s_map.items():
                dst_s = sum_s.setdefault(d, {})
                for k, v in smap.items():
                    dst_s[k] = round(dst_s.get(k, 0.0) + v, 4)
            if p10_map:
                any_p10 = True
                for d, arr in p10_map.items():
                    dst = sum_p10.setdefault(d, [0.0] * 24)
                    for h in range(24):
                        dst[h] = round(dst[h] + arr[h], 4)
        return sum_h, sum_s, (sum_p10 if any_p10 else None)

    def get_day_forecast(
        self,
        coordinator: GridIQCoordinator,
        day_offset: int = 0,
    ) -> SolarForecastDay:
        target_d = dt_util.now().date() + datetime.timedelta(days=day_offset)
        sum_h, sum_s, sum_p10 = self._collect_all(coordinator)
        return SolarForecastDay(
            date_str=target_d.isoformat(),
            hourly_p50_kwh=list(sum_h.get(target_d, [0.0] * 24)),
            hourly_p10_kwh=list(sum_p10[target_d]) if (sum_p10 and target_d in sum_p10) else None,
            sub_hourly_kwh=dict(sum_s.get(target_d, {})),
            provider_id=self.adapter_id,
        )

    def get_confidence_ratio(
        self,
        coordinator: GridIQCoordinator,
        h_start: int,
        h_end: int,
    ) -> float | None:
        today_d = dt_util.now().date()
        sum_h, _, sum_p10 = self._collect_all(coordinator)
        if not sum_p10 or today_d not in sum_p10 or today_d not in sum_h:
            return None
        p50_sum = float(sum_h[today_d][h_start]) + float(sum_h[today_d][h_end])
        p10_sum = float(sum_p10[today_d][h_start]) + float(sum_p10[today_d][h_end])
        if p50_sum <= 0.2:
            return None
        return p10_sum / p50_sum

    def get_outlook_days(
        self,
        coordinator: GridIQCoordinator,
        max_days: int = 7,
    ) -> list[dict[str, Any]]:
        today = dt_util.now().date()
        sum_h, _, sum_p10 = self._collect_all(coordinator)
        out: list[dict[str, Any]] = []
        for off in range(max_days):
            dt_d = today + datetime.timedelta(days=off)
            if dt_d not in sum_h:
                continue
            out.append(
                {
                    "offset": off,
                    "label": "Today" if off == 0 else dt_d.strftime("%a"),
                    "date_short": f"{dt_d.day} {dt_d.strftime('%b')}",
                    "kwh": round(sum(sum_h[dt_d]), 2),
                    "p10": round(sum(sum_p10[dt_d]), 2) if (sum_p10 and dt_d in sum_p10) else None,
                    "p90": None,
                }
            )
        return out
