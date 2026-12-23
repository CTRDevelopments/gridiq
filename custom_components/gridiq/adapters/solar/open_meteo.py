"""Open-Meteo Solar Forecast adapter (Free · 15-min capable · multi-plane summing)."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ...const import (
    CONF_SOLAR_FORECAST_ENTITIES,
    SOLAR_BACKEND_OPEN_METEO,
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


class OpenMeteoSolarAdapter(BaseSolarForecastAdapter):
    """Adapter summing 1..N Open-Meteo Solar Forecast plane sensors (`watts` / `wh_period`)."""

    adapter_id = SOLAR_BACKEND_OPEN_METEO
    display_name = "Open-Meteo Solar Forecast (Free · Multi-Plane · No P10/P90 Bands)"
    short_label = "Open-Meteo"
    caveat_note = (
        "Single deterministic forecast only (no P10/P90 confidence bands). Auto (Risk-Blended) uses the single "
        "expected curve, two-way API dampening sync is disabled (local 24h shading damping still runs inside GridIQ), "
        "and Clear-Day PV Drop alerts use a stricter ≥55% threshold to reduce cloudy-day false alarms."
    )
    platforms = ("open_meteo_solar_forecast",)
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

    def _collect_all_days(
        self, coordinator: GridIQCoordinator
    ) -> tuple[dict[datetime.date, list[float]], dict[datetime.date, dict[str, float]]]:
        eids = _normalize_entity_list(coordinator.config.get(CONF_SOLAR_FORECAST_ENTITIES))
        sum_hourly: dict[datetime.date, list[float]] = {}
        sum_sub: dict[datetime.date, dict[str, float]] = {}
        for eid in eids:
            st = coordinator.hass.states.get(eid)
            if st is None:
                continue
            attrs = getattr(st, "attributes", None) or {}
            h_map, s_map, _ = _parse_hourly_series_from_attrs(attrs)
            for d, arr in h_map.items():
                dst = sum_hourly.setdefault(d, [0.0] * 24)
                for h in range(24):
                    dst[h] = round(dst[h] + arr[h], 4)
            for d, smap in s_map.items():
                dst_s = sum_sub.setdefault(d, {})
                for k, val in smap.items():
                    dst_s[k] = round(dst_s.get(k, 0.0) + val, 4)
        return sum_hourly, sum_sub

    def get_day_forecast(
        self,
        coordinator: GridIQCoordinator,
        day_offset: int = 0,
    ) -> SolarForecastDay:
        target_d = dt_util.now().date() + datetime.timedelta(days=day_offset)
        sum_hourly, sum_sub = self._collect_all_days(coordinator)
        arr = sum_hourly.get(target_d, [0.0] * 24)
        return SolarForecastDay(
            date_str=target_d.isoformat(),
            hourly_p50_kwh=list(arr),
            hourly_p10_kwh=None,
            hourly_p90_kwh=None,
            sub_hourly_kwh=dict(sum_sub.get(target_d, {})),
            provider_id=self.adapter_id,
        )

    def get_outlook_days(
        self,
        coordinator: GridIQCoordinator,
        max_days: int = 7,
    ) -> list[dict[str, Any]]:
        today = dt_util.now().date()
        sum_hourly, _ = self._collect_all_days(coordinator)
        out: list[dict[str, Any]] = []
        for off in range(max_days):
            dt_d = today + datetime.timedelta(days=off)
            if dt_d not in sum_hourly:
                continue
            out.append(
                {
                    "offset": off,
                    "label": "Today" if off == 0 else dt_d.strftime("%a"),
                    "date_short": f"{dt_d.day} {dt_d.strftime('%b')}",
                    "kwh": round(sum(sum_hourly[dt_d]), 2),
                    "p10": None,
                    "p90": None,
                }
            )
        return out

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        eids: list[str] = []
        for st in hass.states.async_all("sensor"):
            attrs = getattr(st, "attributes", None) or {}
            low = st.entity_id.lower()
            has_series = isinstance(attrs.get("wh_period"), dict) or isinstance(attrs.get("watts"), dict)
            if has_series and ("open_meteo" in low or "energy_production_today" in low or "power_production" in low):
                eids.append(st.entity_id)
        if eids:
            return {CONF_SOLAR_FORECAST_ENTITIES: sorted(set(eids))}
        return {}
