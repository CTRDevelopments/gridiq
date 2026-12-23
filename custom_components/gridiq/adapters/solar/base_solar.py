"""Abstract contract & shared helpers for GridIQ solar forecast adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ...engines.helpers import (
    compute_spread_blended_pv,
    parse_local_naive,
    resolve_solcast_estimate_key,
)

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator


@dataclass(frozen=True)
class SolarForecastCapabilities:
    """Feature flags advertised by a solar forecast provider adapter."""

    supports_confidence_bands: bool = False
    supports_external_dampening_write: bool = False
    supports_manual_poll: bool = False
    supports_sub_hourly: bool = False
    supports_multi_entity_sum: bool = False
    fetch_mode: str = "state_attr"  # "state_attr" | "service_action"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SolarForecastDay:
    """Normalized 24-hour + optional sub-hourly PV generation forecast for one calendar day."""

    date_str: str
    hourly_p50_kwh: list[float] = field(default_factory=lambda: [0.0] * 24)
    hourly_p10_kwh: list[float] | None = None
    hourly_p90_kwh: list[float] | None = None
    sub_hourly_kwh: dict[str, float] = field(default_factory=dict)
    provider_id: str = "solcast"
    source_note: str = ""

    @property
    def total_kwh(self) -> float:
        return round(sum(max(0.0, float(v)) for v in self.hourly_p50_kwh), 3)


def _normalize_entity_list(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [p.strip() for p in raw.split(",") if p.strip()]
    if isinstance(raw, (list, tuple, set)):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def _parse_watts_or_wh_mapping(
    raw_map: Any,
    *,
    is_watts: bool,
    shift_back_hours: int = 0,
) -> tuple[dict[datetime.date, list[float]], dict[datetime.date, dict[str, float]]]:
    """Parse `{iso_timestamp: W_or_Wh}` dicts (Open-Meteo / Forecast.Solar) into hourly & sub-hourly kWh."""
    if not isinstance(raw_map, dict) or not raw_map:
        return {}, {}

    pts: list[tuple[datetime.datetime, float]] = []
    for k, v in raw_map.items():
        dt_obj = parse_local_naive(k)
        if dt_obj is None or v is None:
            continue
        try:
            num = max(0.0, float(v))
        except (TypeError, ValueError):
            continue
        if shift_back_hours:
            dt_obj = dt_obj - datetime.timedelta(hours=shift_back_hours)
        pts.append((dt_obj.replace(second=0, microsecond=0), num))

    if not pts:
        return {}, {}

    pts.sort(key=lambda x: x[0])
    diffs = [
        int(round((pts[i + 1][0] - pts[i][0]).total_seconds() / 60.0))
        for i in range(len(pts) - 1)
        if 10 <= (pts[i + 1][0] - pts[i][0]).total_seconds() / 60.0 <= 120
    ]
    step_min = min(diffs) if diffs else 60
    step_min = 15 if step_min <= 20 else (30 if step_min <= 45 else 60)
    step_hrs = step_min / 60.0

    hourly_by_date: dict[datetime.date, list[float]] = {}
    sub_by_date: dict[datetime.date, dict[str, float]] = {}

    for dt_obj, val in pts:
        kwh = (val / 1000.0) * step_hrs if is_watts else (val / 1000.0)
        d = dt_obj.date()
        arr = hourly_by_date.setdefault(d, [0.0] * 24)
        arr[dt_obj.hour] = round(arr[dt_obj.hour] + kwh, 4)
        if step_min < 60:
            sub_map = sub_by_date.setdefault(d, {})
            iso_k = dt_obj.isoformat(timespec="minutes")
            sub_map[iso_k] = round(sub_map.get(iso_k, 0.0) + kwh, 4)

    return hourly_by_date, sub_by_date


def _parse_hourly_series_from_attrs(
    attrs: dict[str, Any],
    *,
    shift_back_hours: int = 0,
) -> tuple[dict[datetime.date, list[float]], dict[datetime.date, dict[str, float]], dict[datetime.date, list[float]] | None]:
    """Parse Open-Meteo / Forecast.Solar / generic sensor attributes into (p50_by_date, sub_by_date, p10_by_date)."""
    wh_period = attrs.get("wh_period")
    if isinstance(wh_period, dict) and wh_period:
        h_map, s_map = _parse_watts_or_wh_mapping(
            wh_period, is_watts=False, shift_back_hours=shift_back_hours
        )
        if h_map:
            return h_map, s_map, None

    watts = attrs.get("watts")
    if isinstance(watts, dict) and watts:
        h_map, s_map = _parse_watts_or_wh_mapping(
            watts, is_watts=True, shift_back_hours=shift_back_hours
        )
        if h_map:
            return h_map, s_map, None

    detailed_h = attrs.get("detailedHourly")
    p50_by_date: dict[datetime.date, list[float]] = {}
    p10_by_date: dict[datetime.date, list[float]] = {}
    sub_by_date: dict[datetime.date, dict[str, float]] = {}
    has_p10 = False

    if isinstance(detailed_h, list) and detailed_h:
        for slot in detailed_h:
            if not isinstance(slot, dict):
                continue
            dt_obj = parse_local_naive(slot.get("period_start"))
            if dt_obj is None:
                continue
            d = dt_obj.date()
            p50 = max(0.0, float(slot.get("pv_estimate") or 0.0))
            p50_by_date.setdefault(d, [0.0] * 24)[dt_obj.hour] = round(p50, 4)
            if slot.get("pv_estimate10") is not None:
                has_p10 = True
                p10 = max(0.0, float(slot.get("pv_estimate10") or 0.0))
                p10_by_date.setdefault(d, [0.0] * 24)[dt_obj.hour] = round(p10, 4)
        return p50_by_date, sub_by_date, (p10_by_date if has_p10 else None)

    detailed_f = attrs.get("detailedForecast")
    if isinstance(detailed_f, list) and detailed_f:
        for slot in detailed_f:
            if not isinstance(slot, dict):
                continue
            dt_obj = parse_local_naive(slot.get("period_start"))
            if dt_obj is None:
                continue
            d = dt_obj.date()
            p50 = max(0.0, float(slot.get("pv_estimate") or 0.0)) / 2.0
            p50_by_date.setdefault(d, [0.0] * 24)[dt_obj.hour] += p50
            iso_k = dt_obj.replace(second=0, microsecond=0).isoformat(timespec="minutes")
            s_map = sub_by_date.setdefault(d, {})
            s_map[iso_k] = round(s_map.get(iso_k, 0.0) + p50, 4)
            if slot.get("pv_estimate10") is not None:
                has_p10 = True
                p10 = max(0.0, float(slot.get("pv_estimate10") or 0.0)) / 2.0
                p10_by_date.setdefault(d, [0.0] * 24)[dt_obj.hour] += p10
        for d in p50_by_date:
            p50_by_date[d] = [round(v, 4) for v in p50_by_date[d]]
        for d in p10_by_date:
            p10_by_date[d] = [round(v, 4) for v in p10_by_date[d]]
        return p50_by_date, sub_by_date, (p10_by_date if has_p10 else None)

    return {}, {}, None


def select_estimate_band(
    p50: float,
    p10: float | None,
    p90: float | None,
    estimate_mode: Any,
) -> float:
    """Resolve P50 / P10 / P90 / Auto (Risk-Blended); falls back to P50 when bands are missing."""
    key = resolve_solcast_estimate_key(estimate_mode)
    if key == "auto_blended":
        return compute_spread_blended_pv(p50, p10)
    if key == "pv_estimate10":
        return max(0.0, float(p10 if p10 is not None else p50))
    if key == "pv_estimate90":
        return max(0.0, float(p90 if p90 is not None else p50))
    return max(0.0, float(p50 or 0.0))


class BaseSolarForecastAdapter(ABC):
    """Contract implemented by every GridIQ solar forecast adapter."""

    adapter_id: str = ""
    display_name: str = ""
    short_label: str = ""
    caveat_note: str = ""
    platforms: tuple[str, ...] = ()
    capabilities: SolarForecastCapabilities = SolarForecastCapabilities()

    def effective_capabilities(self, config: dict[str, Any]) -> SolarForecastCapabilities:
        return self.capabilities

    @abstractmethod
    def is_configured(self, config: dict[str, Any]) -> bool:
        """Return True if required entities/entries are mapped for this provider."""

    @abstractmethod
    def get_day_forecast(
        self,
        coordinator: GridIQCoordinator,
        day_offset: int = 0,
    ) -> SolarForecastDay:
        """Return normalized SolarForecastDay for today (0) or tomorrow (1)."""

    def get_outlook_days(
        self,
        coordinator: GridIQCoordinator,
        max_days: int = 7,
    ) -> list[dict[str, Any]]:
        today = dt_util.now().date()
        items: list[dict[str, Any]] = []
        for off in range(min(2, max_days)):
            day = self.get_day_forecast(coordinator, day_offset=off)
            if day.total_kwh <= 0.0 and off >= 1 and not any(v > 0.0 for v in day.hourly_p50_kwh):
                continue
            dt_d = today + datetime.timedelta(days=off)
            items.append(
                {
                    "offset": off,
                    "label": "Today" if off == 0 else dt_d.strftime("%a"),
                    "date_short": f"{dt_d.day} {dt_d.strftime('%b')}",
                    "kwh": round(day.total_kwh, 2),
                    "p10": round(sum(day.hourly_p10_kwh), 2) if day.hourly_p10_kwh else None,
                    "p90": round(sum(day.hourly_p90_kwh), 2) if day.hourly_p90_kwh else None,
                }
            )
        return items

    def get_confidence_ratio(
        self,
        coordinator: GridIQCoordinator,
        h_start: int,
        h_end: int,
    ) -> float | None:
        return None

    async def async_refresh_cache(
        self,
        coordinator: GridIQCoordinator,
        *,
        force: bool = False,
    ) -> bool:
        return False

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        return {}
