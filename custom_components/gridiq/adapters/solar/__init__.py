"""Solar forecast adapter registry for GridIQ."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ...const import (
    CONF_SOLAR_FORECAST_BACKEND,
    DEFAULT_SOLAR_FORECAST_BACKEND,
    SOLAR_BACKEND_FORECAST_SOLAR,
    SOLAR_BACKEND_GENERIC,
    SOLAR_BACKEND_OPEN_METEO,
    SOLAR_BACKEND_SOLCAST,
)
from .base_solar import (
    BaseSolarForecastAdapter,
    SolarForecastCapabilities,
    SolarForecastDay,
    select_estimate_band,
)
from .forecast_solar import ForecastSolarAdapter
from .generic_attr import GenericSolarAdapter
from .open_meteo import OpenMeteoSolarAdapter
from .solcast import SolcastSolarAdapter

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator

SOLAR_ADAPTERS: dict[str, BaseSolarForecastAdapter] = {
    SOLAR_BACKEND_SOLCAST: SolcastSolarAdapter(),
    SOLAR_BACKEND_OPEN_METEO: OpenMeteoSolarAdapter(),
    SOLAR_BACKEND_FORECAST_SOLAR: ForecastSolarAdapter(),
    SOLAR_BACKEND_GENERIC: GenericSolarAdapter(),
}


def get_solar_adapter(backend: str | None) -> BaseSolarForecastAdapter:
    """Resolve a solar forecast adapter instance by backend id (defaults to Solcast)."""
    key = str(backend or DEFAULT_SOLAR_FORECAST_BACKEND).strip().lower()
    return SOLAR_ADAPTERS.get(key, SOLAR_ADAPTERS[SOLAR_BACKEND_SOLCAST])


def resolve_solar_adapter(config: dict[str, Any] | None) -> BaseSolarForecastAdapter:
    """Resolve active solar forecast adapter from merged ConfigEntry data+options."""
    cfg = config if isinstance(config, dict) else {}
    return get_solar_adapter(cfg.get(CONF_SOLAR_FORECAST_BACKEND))


def get_solar_select_options() -> list[dict[str, str]]:
    """Return Config Flow dropdown options for Solar Forecast Provider."""
    return [
        {"value": adapter.adapter_id, "label": adapter.display_name}
        for adapter in SOLAR_ADAPTERS.values()
    ]


def build_solar_forecast_snapshot(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Build normalized WebSocket snapshot for Live & Solar tabs across all providers."""
    adapter = resolve_solar_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    enabled = adapter.is_configured(coordinator.config)
    if not enabled:
        return {
            "backend": adapter.adapter_id,
            "display_name": adapter.display_name,
            "short_label": adapter.short_label,
            "enabled": False,
            "capabilities": caps.to_dict(),
            "caveat": adapter.caveat_note,
            "today_kwh": 0.0,
            "tomorrow_kwh": None,
            "remaining_today_kwh": 0.0,
            "expected_to_now_kwh": 0.0,
            "hourly_raw_kwh": [0.0] * 24,
            "outlook_days": [],
        }

    today_day = adapter.get_day_forecast(coordinator, day_offset=0)
    tmrw_day = adapter.get_day_forecast(coordinator, day_offset=1)
    now = dt_util.now().replace(tzinfo=None)
    cur_h = now.hour
    hr_frac = now.minute / 60.0
    exp_to_now = sum(
        today_day.hourly_p50_kwh[h] * (hr_frac if h == cur_h else 1.0)
        for h in range(min(24, cur_h + 1))
    )
    today_tot = today_day.total_kwh
    rem_today = max(0.0, today_tot - exp_to_now)
    outlook = adapter.get_outlook_days(coordinator, max_days=7)

    return {
        "backend": adapter.adapter_id,
        "display_name": adapter.display_name,
        "short_label": adapter.short_label,
        "enabled": True,
        "capabilities": caps.to_dict(),
        "caveat": adapter.caveat_note,
        "today_kwh": round(today_tot, 2),
        "tomorrow_kwh": round(tmrw_day.total_kwh, 2) if any(v > 0.0 for v in tmrw_day.hourly_p50_kwh) else None,
        "remaining_today_kwh": round(rem_today, 2),
        "expected_to_now_kwh": round(exp_to_now, 2),
        "hourly_raw_kwh": [round(float(v), 3) for v in today_day.hourly_p50_kwh],
        "outlook_days": outlook,
    }


def discover_solar_entities(hass: HomeAssistant, backend: str | None) -> dict[str, Any]:
    """Run provider-specific auto-discovery."""
    return get_solar_adapter(backend).discover(hass)


__all__ = [
    "BaseSolarForecastAdapter",
    "SOLAR_ADAPTERS",
    "SolarForecastCapabilities",
    "SolarForecastDay",
    "build_solar_forecast_snapshot",
    "discover_solar_entities",
    "get_solar_adapter",
    "get_solar_select_options",
    "resolve_solar_adapter",
    "select_estimate_band",
]
