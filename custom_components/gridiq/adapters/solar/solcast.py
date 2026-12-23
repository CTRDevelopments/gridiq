"""Solcast PV Forecast adapter (Recommended Default — P10/P50/P90 + 2-Way Shading Sync)."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ...const import (
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    SOLAR_BACKEND_SOLCAST,
)
from ...engines.helpers import parse_local_naive
from .base_solar import (
    BaseSolarForecastAdapter,
    SolarForecastCapabilities,
    SolarForecastDay,
)

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


class SolcastSolarAdapter(BaseSolarForecastAdapter):
    """Adapter reading Solcast Today/Tomorrow entities (detailedHourly & detailedForecast)."""

    adapter_id = SOLAR_BACKEND_SOLCAST
    display_name = "Solcast PV Forecast (Recommended — P10/P50/P90 + 2-Way Shading Sync)"
    short_label = "Solcast"
    caveat_note = ""
    platforms = ("solcast_solar",)
    capabilities = SolarForecastCapabilities(
        supports_confidence_bands=True,
        supports_external_dampening_write=True,
        supports_manual_poll=True,
        supports_sub_hourly=True,
        supports_multi_entity_sum=False,
        fetch_mode="state_attr",
    )

    def is_configured(self, config: dict[str, Any]) -> bool:
        return bool(config.get(CONF_SOLCAST_TODAY))

    def get_day_forecast(
        self,
        coordinator: GridIQCoordinator,
        day_offset: int = 0,
    ) -> SolarForecastDay:
        conf_key = CONF_SOLCAST_TODAY if day_offset == 0 else CONF_SOLCAST_TOMORROW
        today_d = dt_util.now().date()
        target_d = today_d + datetime.timedelta(days=day_offset)
        p50 = [0.0] * 24
        p10 = [0.0] * 24
        p90 = [0.0] * 24
        sub: dict[str, float] = {}
        has_p10 = False
        has_p90 = False

        raw_hourly = coordinator.get_attr(conf_key, "detailedHourly", None)
        if isinstance(raw_hourly, list) and raw_hourly:
            for h in range(min(24, len(raw_hourly))):
                slot = raw_hourly[h]
                if not isinstance(slot, dict):
                    continue
                v50 = max(0.0, float(slot.get("pv_estimate") or 0.0))
                p50[h] = v50
                if slot.get("pv_estimate10") is not None:
                    has_p10 = True
                    p10[h] = max(0.0, float(slot.get("pv_estimate10") or 0.0))
                else:
                    p10[h] = v50
                if slot.get("pv_estimate90") is not None:
                    has_p90 = True
                    p90[h] = max(0.0, float(slot.get("pv_estimate90") or 0.0))
                else:
                    p90[h] = v50
        else:
            raw_half = coordinator.get_attr(conf_key, "detailedForecast", None)
            if isinstance(raw_half, list) and raw_half:
                for slot in raw_half:
                    if not isinstance(slot, dict):
                        continue
                    dt_obj = parse_local_naive(slot.get("period_start"))
                    if dt_obj is None or not (0 <= dt_obj.hour < 24):
                        continue
                    v50 = max(0.0, float(slot.get("pv_estimate") or 0.0)) / 2.0
                    p50[dt_obj.hour] += v50
                    if slot.get("pv_estimate10") is not None:
                        has_p10 = True
                        p10[dt_obj.hour] += max(0.0, float(slot.get("pv_estimate10") or 0.0)) / 2.0
                    else:
                        p10[dt_obj.hour] += v50
                    if slot.get("pv_estimate90") is not None:
                        has_p90 = True
                        p90[dt_obj.hour] += max(0.0, float(slot.get("pv_estimate90") or 0.0)) / 2.0
                    else:
                        p90[dt_obj.hour] += v50

        raw_half = coordinator.get_attr(conf_key, "detailedForecast", None)
        if isinstance(raw_half, list) and raw_half:
            for slot in raw_half:
                if not isinstance(slot, dict):
                    continue
                dt_obj = parse_local_naive(slot.get("period_start"))
                if dt_obj is None:
                    continue
                iso_k = dt_obj.replace(second=0, microsecond=0).isoformat(timespec="minutes")
                sub[iso_k] = round(max(0.0, float(slot.get("pv_estimate") or 0.0)) / 2.0, 4)

        return SolarForecastDay(
            date_str=target_d.isoformat(),
            hourly_p50_kwh=[round(v, 4) for v in p50],
            hourly_p10_kwh=[round(v, 4) for v in p10] if has_p10 else None,
            hourly_p90_kwh=[round(v, 4) for v in p90] if has_p90 else None,
            sub_hourly_kwh=sub,
            provider_id=self.adapter_id,
        )

    def get_confidence_ratio(
        self,
        coordinator: GridIQCoordinator,
        h_start: int,
        h_end: int,
    ) -> float | None:
        sol_eid = coordinator.get_entity_id(CONF_SOLCAST_TODAY)
        st_sol = coordinator.hass.states.get(sol_eid) if sol_eid else None
        attrs_sol = (st_sol.attributes or {}) if st_sol else {}
        p50_sum = 0.0
        p10_sum = 0.0
        date_str = dt_util.now().strftime("%Y-%m-%d")

        detailed_h = attrs_sol.get("detailedHourly")
        if isinstance(detailed_h, list) and len(detailed_h) > h_end:
            for h_idx in (h_start, h_end):
                slot = detailed_h[h_idx]
                if isinstance(slot, dict):
                    p50_val = float(slot.get("pv_estimate") or 0.0)
                    p10_raw = slot.get("pv_estimate10")
                    p50_sum += p50_val
                    p10_sum += float(p10_raw) if p10_raw is not None else p50_val
        else:
            detailed_f = attrs_sol.get("detailedForecast")
            if isinstance(detailed_f, list) and detailed_f:
                for slot in detailed_f:
                    if not isinstance(slot, dict):
                        continue
                    p_start = parse_local_naive(slot.get("period_start"))
                    if p_start is None or p_start.strftime("%Y-%m-%d") != date_str:
                        continue
                    if p_start.hour in (h_start, h_end):
                        p50_val = float(slot.get("pv_estimate") or 0.0) / 2.0
                        p10_raw = slot.get("pv_estimate10")
                        p50_sum += p50_val
                        p10_sum += (float(p10_raw) / 2.0) if p10_raw is not None else p50_val

        if p50_sum <= 0.2:
            return None
        return p10_sum / p50_sum

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for st in hass.states.async_all("sensor"):
            low = st.entity_id.lower()
            if "solcast" in low and low.endswith("forecast_today") and CONF_SOLCAST_TODAY not in found:
                found[CONF_SOLCAST_TODAY] = st.entity_id
            elif "solcast" in low and low.endswith("forecast_tomorrow") and CONF_SOLCAST_TOMORROW not in found:
                found[CONF_SOLCAST_TOMORROW] = st.entity_id
        return found
