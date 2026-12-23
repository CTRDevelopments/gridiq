"""European / International Dynamic Spot Price Adapter (Nord Pool, EPEX Spot, ENTSO-e, Tibber).

Phase 1 (Foundation):
- Auto-discovers Nord Pool (Core & HACS), EPEX Spot (`ha_epex_spot`), ENTSO-e (`hass-entso-e`),
  and Tibber (`tibber` / `tibber_data`) sensors in Home Assistant.
- Parses 15-minute (96/day, post-Oct-2025 EU SDAC MTU), 30-minute (48/day), and 60-minute (24/day)
  schedules — including DST 92/100-slot and 23/25-hour transition days — preserving native
  quarter-hourly timestamps for Phase 2 while resampling cleanly into GridIQ's 48-slot/day grid.
- Applies optional retail tariff overlay (VAT %, fixed import surcharge, export feed-in fee such as
  Dutch terugleverkosten, and 24-hour DSO transport fee schedules).
"""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EU_DSO_HOURLY_FEES,
    CONF_EU_EXPORT_SURCHARGE,
    CONF_EU_EXPORT_VAT_APPLIES,
    CONF_EU_IMPORT_SURCHARGE,
    CONF_EU_SPOT_IS_ALL_IN,
    CONF_EU_VAT_PCT,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    DEFAULT_EU_DSO_HOURLY_FEES,
    DEFAULT_EU_EXPORT_SURCHARGE,
    DEFAULT_EU_EXPORT_VAT_APPLIES,
    DEFAULT_EU_IMPORT_SURCHARGE,
    DEFAULT_EU_SPOT_IS_ALL_IN,
    DEFAULT_EU_VAT_PCT,
)
from ...engines.helpers import parse_local_naive
from ..discovery import collect_platform_candidates, match_best_entity

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_EU_SPOT_PLATFORMS: tuple[str, ...] = (
    "nordpool",
    "epex_spot",
    "entsoe",
    "entso_e",
    "tibber",
    "tibber_data",
)


def parse_dso_hourly_fees_minor(raw: Any) -> list[float]:
    """Parse 24-hour DSO transport fee schedule (major currency/kWh CSV) into 24 minor-unit values."""
    if raw is None:
        return [0.0] * 24
    if isinstance(raw, (int, float)):
        v = float(raw) * 100.0
        return [round(v, 4)] * 24
    txt = str(raw).strip()
    if not txt:
        return [0.0] * 24
    parts = [p.strip() for p in txt.replace(";", ",").split(",") if p.strip()]
    vals: list[float] = []
    for p in parts:
        try:
            vals.append(float(p))
        except ValueError:
            continue
    if not vals:
        return [0.0] * 24
    if len(vals) == 1:
        return [round(vals[0] * 100.0, 4)] * 24
    out = [0.0] * 24
    for h in range(24):
        out[h] = round(vals[h % len(vals)] * 100.0, 4)
    return out


def _detect_price_scale_to_minor(unit_str: str, values: list[float]) -> float:
    """Return multiplier converting raw sensor prices into minor currency units per kWh (e.g. ct/kWh)."""
    u = str(unit_str or "").strip().lower()
    if "/mwh" in u or "mwh" in u:
        return 0.1
    if any(tok in u for tok in ("ct/", "cent", "öre", "øre", "p/", "gr/", "rp/")):
        return 1.0
    if any(tok in u for tok in ("eur/", "€/kwh", "sek/", "nok/", "dkk/", "gbp/", "£/kwh", "usd/", "pln/", "chf/", "aud/", "/kwh")):
        return 100.0
    if not values:
        return 100.0
    max_abs = max(abs(v) for v in values)
    if max_abs > 150.0:
        return 0.1
    if max_abs <= 15.0:
        return 100.0
    return 1.0


def extract_spot_rates_from_state(
    state: Any,
    *,
    base_date: datetime.date,
) -> dict[str, Any]:
    """Parse Nord Pool / EPEX Spot / ENTSO-e / Tibber / generic rate state into normalized slots."""
    if state is None:
        return {
            "half_hour_minor": {},
            "quarter_hour_minor": {},
            "native_slot_minutes": 30,
            "source_format": "none",
        }

    attrs = getattr(state, "attributes", None) or {}
    unit = str(attrs.get("unit_of_measurement") or attrs.get("price_unit") or "")

    entries: list[tuple[datetime.datetime, int, float]] = []
    source_format = "generic"

    def _add_dict_list(items: Any, fmt_label: str) -> None:
        nonlocal source_format, unit
        if not isinstance(items, list) or not items:
            return
        added_any = False
        for item in items:
            if not isinstance(item, dict):
                continue
            st_raw = (
                item.get("start")
                or item.get("start_time")
                or item.get("startsAt")
                or item.get("time")
                or item.get("valid_from")
                or item.get("from")
            )
            et_raw = (
                item.get("end")
                or item.get("end_time")
                or item.get("valid_to")
                or item.get("to")
            )
            val_raw = (
                item.get("price_per_kwh")
                if item.get("price_per_kwh") is not None
                else (
                    item.get("price_ct_per_kwh")
                    if item.get("price_ct_per_kwh") is not None
                    else (
                        item.get("total")
                        if item.get("total") is not None
                        else (
                            item.get("value")
                            if item.get("value") is not None
                            else (
                                item.get("price")
                                if item.get("price") is not None
                                else item.get("value_inc_vat")
                            )
                        )
                    )
                )
            )
            if st_raw is None or val_raw is None:
                continue
            dt_st = parse_local_naive(st_raw)
            if dt_st is None:
                continue
            try:
                num_val = float(val_raw)
            except (TypeError, ValueError):
                continue
            if item.get("price_per_kwh") is None and item.get("price_ct_per_kwh") is not None:
                if not unit:
                    unit = "ct/kWh"
            dur_min = 60
            if et_raw is not None:
                dt_et = parse_local_naive(et_raw)
                if dt_et is not None and dt_et > dt_st:
                    dur_min = max(15, min(60, int(round((dt_et - dt_st).total_seconds() / 60.0))))
            else:
                dur_min = 0
            entries.append((dt_st.replace(second=0, microsecond=0), dur_min, num_val))
            added_any = True
        if added_any:
            source_format = fmt_label

    if isinstance(attrs.get("raw_today"), list):
        _add_dict_list(attrs.get("raw_today"), "nordpool")
        _add_dict_list(attrs.get("raw_tomorrow"), "nordpool")
    if not entries and isinstance(attrs.get("prices_today"), list):
        _add_dict_list(attrs.get("prices_today"), "entsoe")
        _add_dict_list(attrs.get("prices_tomorrow"), "entsoe")
    if not entries and isinstance(attrs.get("data"), list):
        _add_dict_list(attrs.get("data"), "epex_spot")
    if not entries and isinstance(attrs.get("today"), list) and attrs["today"] and isinstance(attrs["today"][0], dict):
        _add_dict_list(attrs.get("today"), "tibber")
        _add_dict_list(attrs.get("tomorrow"), "tibber")
    if not entries:
        for key in ("rates", "prices"):
            if isinstance(attrs.get(key), list):
                _add_dict_list(attrs.get(key), "generic")
                if entries:
                    break

    if not entries:
        for day_offset, key in ((0, "today"), (1, "tomorrow")):
            arr = attrs.get(key)
            if not isinstance(arr, list) or not arr or isinstance(arr[0], dict):
                continue
            n = len(arr)
            step_m = 15 if n >= 88 else (30 if n >= 44 else 60)
            day_start = datetime.datetime.combine(
                base_date + datetime.timedelta(days=day_offset), datetime.time(0, 0)
            )
            for idx, val_raw in enumerate(arr):
                if val_raw is None:
                    continue
                try:
                    num_val = float(val_raw)
                except (TypeError, ValueError):
                    continue
                entries.append((day_start + datetime.timedelta(minutes=idx * step_m), step_m, num_val))
            if entries:
                source_format = "nordpool_array"

    if not entries:
        return {
            "half_hour_minor": {},
            "quarter_hour_minor": {},
            "native_slot_minutes": 30,
            "source_format": source_format,
        }

    entries.sort(key=lambda x: x[0])
    inferred_step = 60
    diffs = [
        int(round((entries[i + 1][0] - entries[i][0]).total_seconds() / 60.0))
        for i in range(len(entries) - 1)
        if 10 <= (entries[i + 1][0] - entries[i][0]).total_seconds() / 60.0 <= 65
    ]
    if diffs:
        min_diff = min(diffs)
        inferred_step = 15 if min_diff <= 20 else (30 if min_diff <= 40 else 60)

    explicit_durs = [d for _, d, _ in entries if d > 0]
    native_slot_min = min(explicit_durs) if explicit_durs else inferred_step
    native_slot_min = 15 if native_slot_min <= 20 else (30 if native_slot_min <= 40 else 60)

    scale = _detect_price_scale_to_minor(unit, [v for _, _, v in entries])

    qh_map: dict[datetime.datetime, float] = {}
    hh_buckets: dict[datetime.datetime, list[float]] = {}

    for st_dt, dur_m, raw_v in entries:
        eff_dur = dur_m if dur_m > 0 else native_slot_min
        minor_v = round(raw_v * scale, 4)
        steps_15 = max(1, int(round(eff_dur / 15.0)))
        for k in range(steps_15):
            q_dt = (st_dt + datetime.timedelta(minutes=15 * k)).replace(second=0, microsecond=0)
            q_dt = q_dt.replace(minute=(q_dt.minute // 15) * 15)
            qh_map[q_dt] = minor_v
            h_dt = q_dt.replace(minute=(q_dt.minute // 30) * 30)
            hh_buckets.setdefault(h_dt, []).append(minor_v)

    hh_map = {k: round(sum(vs) / len(vs), 4) for k, vs in hh_buckets.items() if vs}
    return {
        "half_hour_minor": hh_map,
        "quarter_hour_minor": qh_map,
        "native_slot_minutes": native_slot_min,
        "source_format": source_format,
    }


def apply_eu_retail_overlay(
    raw_minor: float,
    *,
    hour: int,
    direction: str,
    config: dict[str, Any],
    dso_hourly_minor: list[float] | None = None,
) -> float:
    """Convert raw spot price (minor/kWh) to retail import/export rate using optional VAT/DSO/surcharge."""
    is_all_in = bool(config.get(CONF_EU_SPOT_IS_ALL_IN, DEFAULT_EU_SPOT_IS_ALL_IN))
    vat_pct = max(0.0, min(50.0, float(config.get(CONF_EU_VAT_PCT, DEFAULT_EU_VAT_PCT) or 0.0)))
    imp_sur_minor = float(config.get(CONF_EU_IMPORT_SURCHARGE, DEFAULT_EU_IMPORT_SURCHARGE) or 0.0) * 100.0
    exp_sur_minor = float(config.get(CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE) or 0.0) * 100.0
    exp_vat = bool(config.get(CONF_EU_EXPORT_VAT_APPLIES, DEFAULT_EU_EXPORT_VAT_APPLIES))

    if direction == "export":
        base = float(raw_minor) + exp_sur_minor
        if (not is_all_in) and exp_vat and vat_pct > 0.0:
            base *= 1.0 + (vat_pct / 100.0)
        return round(base, 4)

    if is_all_in:
        return round(float(raw_minor), 4)

    dso_arr = dso_hourly_minor if dso_hourly_minor and len(dso_hourly_minor) == 24 else parse_dso_hourly_fees_minor(
        config.get(CONF_EU_DSO_HOURLY_FEES, DEFAULT_EU_DSO_HOURLY_FEES)
    )
    dso_m = float(dso_arr[hour % 24])
    net = float(raw_minor) + imp_sur_minor + dso_m
    if vat_pct > 0.0:
        net *= 1.0 + (vat_pct / 100.0)
    return round(net, 4)


def extract_eu_spot_lookup(
    coordinator: GridIQCoordinator,
    conf_key: str,
    *,
    direction: str = "import",
    base_date: datetime.date | None = None,
    slot_minutes: int = 30,
) -> tuple[dict[datetime.datetime, float], int, str]:
    """Read & overlay an EU/International spot price entity into {slot_dt: minor_per_kwh} (15m or 30m)."""
    eid = coordinator.get_entity_id(conf_key)
    if not eid:
        return {}, 30, "none"
    st = coordinator.hass.states.get(eid)
    if st is None:
        return {}, 30, "none"

    b_date = base_date or datetime.date.today()
    parsed = extract_spot_rates_from_state(st, base_date=b_date)
    raw_map: dict[datetime.datetime, float] = (
        parsed["quarter_hour_minor"] if int(slot_minutes) == 15 else parsed["half_hour_minor"]
    )
    if not raw_map:
        return {}, parsed["native_slot_minutes"], parsed["source_format"]

    cfg = coordinator.config if isinstance(coordinator.config, dict) else {}
    dso_arr = parse_dso_hourly_fees_minor(cfg.get(CONF_EU_DSO_HOURLY_FEES, DEFAULT_EU_DSO_HOURLY_FEES))
    out = {
        dt_k: apply_eu_retail_overlay(
            val,
            hour=dt_k.hour,
            direction=direction,
            config=cfg,
            dso_hourly_minor=dso_arr,
        )
        for dt_k, val in raw_map.items()
    }
    return out, int(parsed["native_slot_minutes"]), str(parsed["source_format"])


def detect_active_slot_minutes(
    coordinator: GridIQCoordinator,
    *,
    base_date: datetime.date | None = None,
) -> int:
    """Return 15 for European/International installs backed by a native 15-min spot feed, else 30."""
    from ...const import CONF_MARKET_REGION, DEFAULT_MARKET_REGION, MARKET_REGION_EU

    cfg = coordinator.config if isinstance(coordinator.config, dict) else {}
    is_eu = (
        str(cfg.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
        == MARKET_REGION_EU
    ) or bool(getattr(coordinator, "is_international", False))
    if not is_eu:
        return 30

    b_date = base_date or datetime.date.today()
    for conf_key in (CONF_IMPORT_RATE_SENSOR, CONF_EXPORT_RATE_SENSOR):
        eid = coordinator.get_entity_id(conf_key)
        if not eid:
            continue
        st = coordinator.hass.states.get(eid)
        if st is None:
            continue
        parsed = extract_spot_rates_from_state(st, base_date=b_date)
        if int(parsed.get("native_slot_minutes") or 30) == 15 and parsed.get("quarter_hour_minor"):
            return 15
    return 30


def discover_eu_spot_entities(hass: HomeAssistant) -> dict[str, str]:
    """Auto-discover Nord Pool, EPEX Spot, ENTSO-e, or Tibber price sensors in Home Assistant."""
    discovered: dict[str, str] = {}
    cands = collect_platform_candidates(hass, _EU_SPOT_PLATFORMS)
    if not cands:
        for st in hass.states.async_all("sensor"):
            low = st.entity_id.lower()
            attrs = st.attributes or {}
            if any(
                tok in low for tok in ("nordpool", "epex_spot", "entsoe", "entso_e", "tibber")
            ) or any(
                k in attrs for k in ("raw_today", "prices_today")
            ):
                cands.append(
                    {
                        "entity_id": st.entity_id,
                        "domain": "sensor",
                        "platform": "",
                        "friendly_name": str(attrs.get("friendly_name") or ""),
                        "device_class": str(attrs.get("device_class") or ""),
                        "unit": str(attrs.get("unit_of_measurement") or ""),
                    }
                )
    if not cands:
        return discovered

    imp_eid = match_best_entity(
        cands,
        domain="sensor",
        include_any=(
            "electricity_price",
            "market_price",
            "spot_price",
            "nordpool",
            "epex_spot",
            "entsoe",
            "current_electricity_market_price",
            "price",
        ),
        prefer=("nordpool", "epex_spot_data_net_price", "epex_spot_data_market_price", "electricity_price", "average_electricity_price_today"),
        exclude=("export", "feed_in", "sell", "highest", "lowest", "rank", "quantile", "average", "min", "max"),
    )
    if not imp_eid:
        imp_eid = match_best_entity(
            cands,
            domain="sensor",
            include_any=("nordpool", "epex_spot", "entsoe", "tibber", "price"),
            exclude=("export", "feed_in", "sell", "rank", "quantile"),
        )
    if imp_eid:
        discovered[CONF_IMPORT_RATE_SENSOR] = imp_eid

    exp_eid = match_best_entity(
        cands,
        domain="sensor",
        include_any=("export", "feed_in", "sell_price", "injection"),
        prefer=("export", "feed_in", "injection"),
        exclude=("rank", "quantile", "min", "max"),
    )
    if exp_eid and exp_eid != imp_eid:
        discovered[CONF_EXPORT_RATE_SENSOR] = exp_eid

    return discovered
