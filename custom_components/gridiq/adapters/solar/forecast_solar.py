"""HA Core Forecast.Solar adapter (async `forecast_solar.get_forecast` cache + fallback attrs)."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ...const import (
    CONF_FORECAST_SOLAR_ENTRY_IDS,
    CONF_FORECAST_SOLAR_SHIFT_BACK_1H,
    CONF_SOLAR_FORECAST_ENTITIES,
    DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H,
    SOLAR_BACKEND_FORECAST_SOLAR,
)
from .base_solar import (
    BaseSolarForecastAdapter,
    SolarForecastCapabilities,
    SolarForecastDay,
    _normalize_entity_list,
    _parse_hourly_series_from_attrs,
    _parse_watts_or_wh_mapping,
)

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


class ForecastSolarAdapter(BaseSolarForecastAdapter):
    """Adapter for Home Assistant Core Forecast.Solar (`forecast_solar.get_forecast` on HA 2026.9+)."""

    adapter_id = SOLAR_BACKEND_FORECAST_SOLAR
    display_name = "Forecast.Solar (HA Built-In · HA 2026.9+ · No P10/P90 Bands)"
    short_label = "Forecast.Solar"
    caveat_note = (
        "Single deterministic forecast only (no P10/P90 confidence bands). Free public tier is hourly and single-plane "
        "(multi-plane & 15-min require a paid Forecast.Solar plan). Two-way API dampening sync is disabled "
        "(local 24h shading damping still runs inside GridIQ), and Clear-Day PV Drop alerts use a stricter ≥55% threshold. "
        "Toggle 'Shift -1h' below only if your HA build's timestamps appear shifted +1h forward."
    )
    platforms = ("forecast_solar",)
    capabilities = SolarForecastCapabilities(
        supports_confidence_bands=False,
        supports_external_dampening_write=False,
        supports_manual_poll=False,
        supports_sub_hourly=False,
        supports_multi_entity_sum=True,
        fetch_mode="service_action",
    )

    def is_configured(self, config: dict[str, Any]) -> bool:
        return bool(
            _normalize_entity_list(config.get(CONF_FORECAST_SOLAR_ENTRY_IDS))
            or _normalize_entity_list(config.get(CONF_SOLAR_FORECAST_ENTITIES))
        )

    def _get_cached_days(
        self, coordinator: GridIQCoordinator
    ) -> dict[str, dict[str, Any]]:
        mem = coordinator.data.get("solar_forecast_cache")
        if isinstance(mem, dict) and mem.get("days"):
            return dict(mem["days"])
        persisted = (coordinator.storage.data or {}).get("solar_forecast_cache")
        if isinstance(persisted, dict) and persisted.get("days"):
            return dict(persisted["days"])
        return {}

    async def async_refresh_cache(
        self,
        coordinator: GridIQCoordinator,
        *,
        force: bool = False,
    ) -> bool:
        """Invoke HA 2026.9+ `forecast_solar.get_forecast` action (`config_entry`, `resolution`) and cache daily arrays."""
        hass = coordinator.hass
        cfg = coordinator.config
        shift_hrs = 1 if bool(cfg.get(CONF_FORECAST_SOLAR_SHIFT_BACK_1H, DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H)) else 0

        sum_hourly: dict[datetime.date, list[float]] = {}
        sum_sub: dict[datetime.date, dict[str, float]] = {}

        if hass.services.has_service("forecast_solar", "get_forecast"):
            entry_ids = _normalize_entity_list(cfg.get(CONF_FORECAST_SOLAR_ENTRY_IDS))
            if not entry_ids and hasattr(hass, "config_entries") and hasattr(hass.config_entries, "async_entries"):
                try:
                    entry_ids = [
                        str(e.entry_id)
                        for e in hass.config_entries.async_entries("forecast_solar")
                        if not getattr(e, "disabled_by", None)
                    ]
                except Exception:  # noqa: BLE001
                    entry_ids = []

            for eid in entry_ids or [None]:
                payload: dict[str, Any] = {"resolution": "raw"}
                if eid:
                    # Official HA Core 2026.9+ parameter name is `config_entry`
                    payload["config_entry"] = eid
                try:
                    resp = await hass.services.async_call(
                        "forecast_solar",
                        "get_forecast",
                        payload,
                        blocking=True,
                        return_response=True,
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GridIQ forecast_solar.get_forecast call failed (%s): %s", eid, err)
                    continue
                if not isinstance(resp, dict):
                    continue
                containers: list[dict[str, Any]] = []
                if isinstance(resp.get("wh_period"), dict) or isinstance(resp.get("watts"), dict):
                    containers.append(resp)
                else:
                    for val in resp.values():
                        if isinstance(val, dict) and (
                            isinstance(val.get("wh_period"), dict) or isinstance(val.get("watts"), dict)
                        ):
                            containers.append(val)
                for box in containers:
                    if isinstance(box.get("wh_period"), dict) and box["wh_period"]:
                        h_map, s_map = _parse_watts_or_wh_mapping(
                            box["wh_period"], is_watts=False, shift_back_hours=shift_hrs
                        )
                    else:
                        h_map, s_map = _parse_watts_or_wh_mapping(
                            box.get("watts"), is_watts=True, shift_back_hours=shift_hrs
                        )
                    for d, arr in h_map.items():
                        dst = sum_hourly.setdefault(d, [0.0] * 24)
                        for h in range(24):
                            dst[h] = round(dst[h] + arr[h], 4)
                    for d, smap in s_map.items():
                        dst_s = sum_sub.setdefault(d, {})
                        for k, v in smap.items():
                            dst_s[k] = round(dst_s.get(k, 0.0) + v, 4)

        if not sum_hourly:
            for s_eid in _normalize_entity_list(cfg.get(CONF_SOLAR_FORECAST_ENTITIES)):
                st = hass.states.get(s_eid)
                if st is None:
                    continue
                h_map, s_map, _ = _parse_hourly_series_from_attrs(
                    getattr(st, "attributes", None) or {},
                    shift_back_hours=shift_hrs,
                )
                for d, arr in h_map.items():
                    dst = sum_hourly.setdefault(d, [0.0] * 24)
                    for h in range(24):
                        dst[h] = round(dst[h] + arr[h], 4)
                for d, smap in s_map.items():
                    dst_s = sum_sub.setdefault(d, {})
                    for k, v in smap.items():
                        dst_s[k] = round(dst_s.get(k, 0.0) + v, 4)

        if not sum_hourly:
            return False

        cache_obj = {
            "provider_id": self.adapter_id,
            "fetched_at": dt_util.now().replace(tzinfo=None).isoformat(timespec="minutes"),
            "days": {
                d.isoformat(): {
                    "hourly_p50_kwh": list(arr),
                    "sub_hourly_kwh": dict(sum_sub.get(d, {})),
                }
                for d, arr in sorted(sum_hourly.items())
            },
        }
        coordinator.data["solar_forecast_cache"] = cache_obj
        coordinator.storage.data["solar_forecast_cache"] = cache_obj
        try:
            await coordinator.storage.async_save()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GridIQ could not persist solar_forecast_cache: %s", err)
        return True

    def get_day_forecast(
        self,
        coordinator: GridIQCoordinator,
        day_offset: int = 0,
    ) -> SolarForecastDay:
        target_d = dt_util.now().date() + datetime.timedelta(days=day_offset)
        d_key = target_d.isoformat()
        cached_days = self._get_cached_days(coordinator)
        if d_key in cached_days:
            rec = cached_days[d_key]
            arr = rec.get("hourly_p50_kwh") or [0.0] * 24
            return SolarForecastDay(
                date_str=d_key,
                hourly_p50_kwh=[round(max(0.0, float(v)), 4) for v in arr[:24]] + [0.0] * max(0, 24 - len(arr)),
                sub_hourly_kwh=dict(rec.get("sub_hourly_kwh") or {}),
                provider_id=self.adapter_id,
            )
        shift_hrs = 1 if bool(coordinator.config.get(CONF_FORECAST_SOLAR_SHIFT_BACK_1H, DEFAULT_FORECAST_SOLAR_SHIFT_BACK_1H)) else 0
        p50 = [0.0] * 24
        sub: dict[str, float] = {}
        for s_eid in _normalize_entity_list(coordinator.config.get(CONF_SOLAR_FORECAST_ENTITIES)):
            st = coordinator.hass.states.get(s_eid)
            if st is None:
                continue
            h_map, s_map, _ = _parse_hourly_series_from_attrs(
                getattr(st, "attributes", None) or {},
                shift_back_hours=shift_hrs,
            )
            if target_d in h_map:
                for h in range(24):
                    p50[h] = round(p50[h] + h_map[target_d][h], 4)
            for k, v in s_map.get(target_d, {}).items():
                sub[k] = round(sub.get(k, 0.0) + v, 4)
        return SolarForecastDay(
            date_str=d_key,
            hourly_p50_kwh=p50,
            sub_hourly_kwh=sub,
            provider_id=self.adapter_id,
        )

    def get_outlook_days(
        self,
        coordinator: GridIQCoordinator,
        max_days: int = 7,
    ) -> list[dict[str, Any]]:
        today = dt_util.now().date()
        cached_days = self._get_cached_days(coordinator)
        out: list[dict[str, Any]] = []
        for off in range(max_days):
            dt_d = today + datetime.timedelta(days=off)
            d_key = dt_d.isoformat()
            if d_key not in cached_days:
                continue
            arr = cached_days[d_key].get("hourly_p50_kwh") or []
            out.append(
                {
                    "offset": off,
                    "label": "Today" if off == 0 else dt_d.strftime("%a"),
                    "date_short": f"{dt_d.day} {dt_d.strftime('%b')}",
                    "kwh": round(sum(max(0.0, float(v)) for v in arr), 2),
                    "p10": None,
                    "p90": None,
                }
            )
        return out

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        found: dict[str, Any] = {}
        if hasattr(hass, "config_entries") and hasattr(hass.config_entries, "async_entries"):
            try:
                eids = [
                    str(e.entry_id)
                    for e in hass.config_entries.async_entries("forecast_solar")
                    if not getattr(e, "disabled_by", None)
                ]
                if eids:
                    found[CONF_FORECAST_SOLAR_ENTRY_IDS] = eids
            except Exception:  # noqa: BLE001
                pass
        return found
