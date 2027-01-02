"""Async Kraken REST tariff fetcher, UK postcode resolver, and Agile forecast stitcher."""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from ...const import (
    MARKET_REGION_EU,
    DEFAULT_MARKET_REGION,
    CONF_REFERENCE_FLAT_RATE,
    CONF_MARKET_REGION,
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_SMART_SLOT_SENSOR,
    CONF_TARIFF_REGION,
    DEFAULT_FLAT_EXPORT_GBP,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_PEAK_BUY_GBP,
    DEFAULT_STANDING_CHARGE_GBP,
    DEFAULT_TARIFF_REGION,
)
from ...engines.helpers import (
    extract_rates_lookup,
    get_offpeak_windows,
    is_dt_in_offpeak,
    read_standing_charge_p,
)
from .base_tariff import (
    UK_DNO_REGIONS,
    ResolvedTariffRates,
    TariffDirection,
    TariffProductSpec,
    TariffType,
)
from .catalog import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    OCTOPUS_KRAKEN_URL,
    get_pairing,
    get_product,
)

if TYPE_CHECKING:
    from ...coordinator import GridIQCoordinator
    from ...storage import GridIQStorage

_LOGGER = logging.getLogger(__name__)

_GSP_LOOKUP_URL = "https://api.octopus.energy/v1/industry/grid-supply-points/"
_AGILE_FORECAST_URL = "https://agileforecast.co.uk/api/{region}/?hours=72&high_low=true"
_AGILE_PREDICT_URL = "https://agilepredict.com/api/{region}?days=3&high_low=true"

_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=15)
_PRODUCT_LIST_TTL_SEC = 86400  # 24h cache for /v1/products/ catalog
_STATIC_RATE_TTL_SEC = 43200  # 12h cache for ToU / Flat tariffs
_DYNAMIC_RATE_TTL_SEC = 1800  # 30m throttle for dynamic Agile rates
_FORECAST_TTL_SEC = 3600  # 1h cache for community Agile forecasts


def _parse_hhmm_minutes(hhmm: str) -> int:
    """Convert 'HH:MM' to minutes since midnight (0..1440)."""
    parts = hhmm.strip().split(":")
    h = int(parts[0])
    m = int(parts[1]) if len(parts) > 1 else 0
    return (h * 60 + m) % 1440


def _slot_in_band(slot_min: int, start_hhmm: str, end_hhmm: str) -> bool:
    """Return True if local minute-of-day falls inside [start, end), supporting midnight wrap."""
    start_m = _parse_hhmm_minutes(start_hhmm)
    end_m = _parse_hhmm_minutes(end_hhmm)
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= slot_min < end_m
    return slot_min >= start_m or slot_min < end_m


def _parse_iso_to_local_naive(raw: Any) -> datetime.datetime | None:
    """Parse an ISO-8601 timestamp into local naive datetime."""
    if not raw:
        return None
    dt_obj = dt_util.parse_datetime(str(raw))
    if dt_obj is None:
        return None
    if dt_obj.tzinfo is not None:
        return dt_util.as_local(dt_obj).replace(tzinfo=None)
    return dt_obj


def _normalize_region(region: str | None) -> str:
    """Normalize a UK DNO region string ('_B' or 'b') to a valid single uppercase letter."""
    cleaned = str(region or "C").strip().upper().lstrip("_")
    return cleaned if cleaned in UK_DNO_REGIONS else "C"


async def _async_get_json(
    session: aiohttp.ClientSession, url: str
) -> Any | None:
    """Perform an anonymous GET request returning parsed JSON or None on failure."""
    try:
        async with session.get(url, timeout=_HTTP_TIMEOUT) as resp:
            if resp.status != 200:
                _LOGGER.debug("GridIQ tariff GET %s returned HTTP %s", url, resp.status)
                return None
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
        _LOGGER.debug("GridIQ tariff GET %s failed: %s", url, err)
        return None


async def async_resolve_postcode_to_dno(
    hass: HomeAssistant, postcode: str
) -> str | None:
    """Resolve a UK postcode (e.g. 'DE65 6BP') to a DNO region letter ('A'..'P')."""
    clean = "".join(ch for ch in str(postcode or "").upper() if ch.isalnum())
    if len(clean) < 5:
        return None
    session = async_get_clientsession(hass)
    url = f"{_GSP_LOOKUP_URL}?postcode={quote_plus(clean)}"
    payload = await _async_get_json(session, url)
    if not isinstance(payload, dict):
        return None
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        return None
    group_id = str(results[0].get("group_id", "")).strip().upper().lstrip("_")
    return group_id if group_id in UK_DNO_REGIONS else None


async def _async_fetch_kraken_product_list(
    session: aiohttp.ClientSession,
    base_url: str,
    cache_bucket: dict[str, Any],
    *,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Fetch and cache currently available residential products from a Kraken API endpoint."""
    now_utc = dt_util.utcnow()
    now_ts = now_utc.timestamp()
    cache_key = f"v2::{base_url}"
    entry = cache_bucket.get(cache_key)
    if (
        not force
        and isinstance(entry, dict)
        and isinstance(entry.get("products"), list)
        and (now_ts - float(entry.get("fetched_ts", 0))) < _PRODUCT_LIST_TTL_SEC
    ):
        return entry["products"]

    avail_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    brand_param = "&brand=OCTOPUS_ENERGY" if base_url == OCTOPUS_KRAKEN_URL else ""
    next_url: str | None = (
        f"{base_url}?is_business=false&available_at={avail_iso}{brand_param}&page_size=200"
    )

    products: list[dict[str, Any]] = []
    pages = 0
    while next_url and pages < 4:
        payload = await _async_get_json(session, next_url)
        if not isinstance(payload, dict):
            break
        results = payload.get("results")
        if isinstance(results, list):
            for item in results:
                if not isinstance(item, dict):
                    continue
                if item.get("is_business") or item.get("is_prepay"):
                    continue
                code = str(item.get("code") or "").strip()
                if code:
                    products.append(
                        {
                            "code": code,
                            "direction": str(item.get("direction") or "").upper(),
                            "available_from": item.get("available_from"),
                            "available_to": item.get("available_to"),
                        }
                    )
        next_url = payload.get("next")
        pages += 1

    # Fallback without available_at if a non-Octopus Kraken host rejects that query param
    if not products:
        fallback_url = f"{base_url}?is_business=false&page_size=200"
        payload = await _async_get_json(session, fallback_url)
        if isinstance(payload, dict) and isinstance(payload.get("results"), list):
            for item in payload["results"]:
                if not isinstance(item, dict):
                    continue
                if item.get("is_business") or item.get("is_prepay"):
                    continue
                code = str(item.get("code") or "").strip()
                if code:
                    products.append(
                        {
                            "code": code,
                            "direction": str(item.get("direction") or "").upper(),
                            "available_from": item.get("available_from"),
                            "available_to": item.get("available_to"),
                        }
                    )

    if products:
        cache_bucket[cache_key] = {
            "fetched_ts": now_ts,
            "products": products,
        }
        return products

    if isinstance(entry, dict) and isinstance(entry.get("products"), list):
        return entry["products"]
    return []


def _match_kraken_product_code(
    spec: TariffProductSpec, products: list[dict[str, Any]]
) -> str | None:
    """Pick the most recent active Kraken product code matching spec.product_code_prefixes."""
    if not spec.product_code_prefixes or not products:
        return None

    want_dir = "EXPORT" if spec.direction == TariffDirection.EXPORT else "IMPORT"
    now_utc = dt_util.utcnow()

    for prefix in spec.product_code_prefixes:
        pfx_u = prefix.upper()
        matches: list[tuple[str, str]] = []
        for item in products:
            code = str(item.get("code", "")).upper()
            if not code.startswith(pfx_u):
                continue
            item_dir = str(item.get("direction", "")).upper()
            if item_dir and item_dir != want_dir:
                continue
            avail_to = item.get("available_to")
            if avail_to:
                dt_to = dt_util.parse_datetime(str(avail_to))
                if dt_to is not None and dt_to < now_utc:
                    continue
            if pfx_u == "AGILE-" and "OUTGOING" in code:
                continue
            matches.append((str(item.get("available_from") or ""), str(item["code"])))

        if matches:
            matches.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
            return matches[0][1]

    return None


def _filter_direct_debit_results(raw_results: list[Any]) -> list[dict[str, Any]]:
    """Filter Kraken rate rows to prefer DIRECT_DEBIT when overlapping payment_method rows exist."""
    dicts = [item for item in raw_results if isinstance(item, dict)]
    has_dd = any(
        str(item.get("payment_method") or "").strip().upper() == "DIRECT_DEBIT"
        for item in dicts
    )
    if not has_dd:
        return dicts
    return [
        item
        for item in dicts
        if not item.get("payment_method")
        or str(item.get("payment_method") or "").strip().upper() == "DIRECT_DEBIT"
    ]


async def _async_fetch_product_rates(
    session: aiohttp.ClientSession,
    spec: TariffProductSpec,
    region: str,
    product_list_cache: dict[str, Any],
    rate_cache: dict[str, Any],
    *,
    force: bool = False,
) -> dict[str, Any] | None:
    """Fetch live Kraken unit rates and standing charge for a single TariffProductSpec."""
    if spec.is_custom or not spec.kraken_base_url:
        return None

    cache_key = f"{spec.product_id}__{region}"
    now_utc = dt_util.utcnow()
    now_ts = now_utc.timestamp()
    existing = rate_cache.get(cache_key)

    ttl = (
        _DYNAMIC_RATE_TTL_SEC
        if spec.tariff_type == TariffType.DYNAMIC
        else _STATIC_RATE_TTL_SEC
    )
    if (
        not force
        and isinstance(existing, dict)
        and (now_ts - float(existing.get("fetched_ts", 0))) < ttl
    ):
        if spec.tariff_type == TariffType.DYNAMIC:
            local_now = dt_util.now()
            tom_str = (local_now + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
            has_tom = any(
                str(r.get("valid_from", "")).startswith(tom_str)
                for r in (existing.get("rates") or [])
            )
            if has_tom or (local_now.hour < 16) or (local_now.hour == 16 and local_now.minute < 5):
                return existing
        else:
            return existing

    products = await _async_fetch_kraken_product_list(
        session, spec.kraken_base_url, product_list_cache, force=force
    )
    product_code = _match_kraken_product_code(spec, products)
    if not product_code:
        return existing if isinstance(existing, dict) else None

    detail_url = f"{spec.kraken_base_url}{product_code}/"
    detail = await _async_get_json(session, detail_url)
    if not isinstance(detail, dict):
        return existing if isinstance(existing, dict) else None

    reg_map = detail.get("single_register_electricity_tariffs") or {}
    reg_bucket = reg_map.get(f"_{region}") or reg_map.get(region)
    if not isinstance(reg_bucket, dict) or not reg_bucket:
        return existing if isinstance(existing, dict) else None

    tariff_info = (
        reg_bucket.get("direct_debit_monthly")
        or reg_bucket.get("varying")
        or next((v for v in reg_bucket.values() if isinstance(v, dict)), None)
    )
    if not isinstance(tariff_info, dict):
        return existing if isinstance(existing, dict) else None

    tariff_code = str(tariff_info.get("code") or "").strip()
    if not tariff_code:
        return existing if isinstance(existing, dict) else None

    standing_p = tariff_info.get("standing_charge_inc_vat")
    try:
        standing_charge_p = (
            float(standing_p) if standing_p is not None else spec.default_standing_p
        )
    except (ValueError, TypeError):
        standing_charge_p = spec.default_standing_p

    start_local = dt_util.start_of_local_day()
    period_from = dt_util.as_utc(start_local).strftime("%Y-%m-%dT%H:%M:%SZ")
    period_to = dt_util.as_utc(start_local + datetime.timedelta(hours=48)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    rates_url = (
        f"{spec.kraken_base_url}{product_code}/electricity-tariffs/"
        f"{tariff_code}/standard-unit-rates/"
        f"?period_from={period_from}&period_to={period_to}&page_size=250"
    )
    rates_payload = await _async_get_json(session, rates_url)
    raw_results = (
        rates_payload.get("results")
        if isinstance(rates_payload, dict) and isinstance(rates_payload.get("results"), list)
        else []
    )

    if not raw_results and spec.tariff_type != TariffType.DYNAMIC:
        fallback_url = (
            f"{spec.kraken_base_url}{product_code}/electricity-tariffs/"
            f"{tariff_code}/standard-unit-rates/?page_size=20"
        )
        fb_payload = await _async_get_json(session, fallback_url)
        if isinstance(fb_payload, dict) and isinstance(fb_payload.get("results"), list):
            raw_results = fb_payload["results"]

    # Kraken variable/SVT products (e.g. Flexible Octopus VAR-22-11-01) return overlapping
    # DIRECT_DEBIT and NON_DIRECT_DEBIT rows for identical windows; always prefer DIRECT_DEBIT.
    filtered_results = _filter_direct_debit_results(raw_results)

    compact_rates: list[dict[str, Any]] = []
    for item in filtered_results:
        if not isinstance(item, dict):
            continue
        val = item.get("value_inc_vat")
        if val is None:
            continue
        try:
            rate_p = round(float(val), 4)
        except (ValueError, TypeError):
            continue
        compact_rates.append(
            {
                "valid_from": item.get("valid_from"),
                "valid_to": item.get("valid_to"),
                "value_inc_vat": rate_p,
            }
        )

    if not compact_rates:
        return existing if isinstance(existing, dict) else None

    record = {
        "product_id": spec.product_id,
        "product_code": product_code,
        "tariff_code": tariff_code,
        "region": region,
        "standing_charge_p": round(standing_charge_p, 3),
        "fetched_ts": now_ts,
        "fetched_at": dt_util.now().strftime("%H:%M"),
        "rates": compact_rates,
    }
    rate_cache[cache_key] = record
    return record


async def _async_fetch_agile_forecast(
    session: aiohttp.ClientSession,
    region: str,
    rate_cache: dict[str, Any],
    *,
    force: bool = False,
) -> dict[str, Any] | None:
    """Fetch optional Days 2–3 Agile import predictions from agileforecast.co.uk."""
    cache_key = f"agile_forecast__{region}"
    now_ts = dt_util.utcnow().timestamp()
    existing = rate_cache.get(cache_key)
    if (
        not force
        and isinstance(existing, dict)
        and (now_ts - float(existing.get("fetched_ts", 0))) < _FORECAST_TTL_SEC
    ):
        return existing

    def _parse_agile_payload(raw_obj: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        raw_prices = (
            raw_obj[0].get("prices")
            if isinstance(raw_obj, list) and raw_obj and isinstance(raw_obj[0], dict)
            else (raw_obj.get("prices") if isinstance(raw_obj, dict) else None)
        )
        if not isinstance(raw_prices, list):
            return out
        for item in raw_prices:
            if not isinstance(item, dict):
                continue
            dt_str = item.get("date_time")
            pred = item.get("agile_pred")
            if not dt_str or pred is None:
                continue
            try:
                entry: dict[str, Any] = {
                    "date_time": str(dt_str),
                    "agile_pred": round(float(pred), 2),
                }
                if item.get("agile_low") is not None:
                    entry["agile_low"] = round(float(item["agile_low"]), 2)
                if item.get("agile_high") is not None:
                    entry["agile_high"] = round(float(item["agile_high"]), 2)
                if item.get("export_pred") is not None:
                    entry["export_pred"] = round(float(item["export_pred"]), 2)
                out.append(entry)
            except (ValueError, TypeError):
                continue
        return out

    source_name = "agileforecast"
    prices = _parse_agile_payload(
        await _async_get_json(session, _AGILE_FORECAST_URL.format(region=region))
    )
    if not prices:
        source_name = "agilepredict"
        prices = _parse_agile_payload(
            await _async_get_json(session, _AGILE_PREDICT_URL.format(region=region))
        )

    if not prices:
        return existing if isinstance(existing, dict) else None

    record = {
        "region": region,
        "source": source_name,
        "fetched_ts": now_ts,
        "fetched_at": dt_util.now().strftime("%H:%M"),
        "prices": prices,
    }
    rate_cache[cache_key] = record
    return record


async def async_refresh_tariff_cache(
    hass: HomeAssistant,
    storage: GridIQStorage,
    region: str,
    pairing_ids: list[str],
    *,
    include_agile_forecast: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Refresh Kraken regional tariff rates and optional Agile forecast into storage."""
    norm_region = _normalize_region(region)
    product_list_cache: dict[str, Any] = storage.data.setdefault("tariff_catalog_cache", {})
    rate_cache: dict[str, Any] = storage.data.setdefault("tariff_rate_cache", {})

    unique_products: dict[str, TariffProductSpec] = {}
    needs_agile_forecast = False
    for pid in pairing_ids:
        pairing = get_pairing(pid)
        if pairing.is_custom:
            continue
        imp_spec = get_product(pairing.import_product_id)
        exp_spec = get_product(pairing.export_product_id)
        unique_products[imp_spec.product_id] = imp_spec
        unique_products[exp_spec.product_id] = exp_spec
        if (
            imp_spec.product_id == "octopus_agile_import"
            or exp_spec.product_id == "octopus_agile_export"
        ):
            needs_agile_forecast = True

    # Always keep regional Flexible Octopus (SVT) fresh as the timing-invariant savings benchmark
    if unique_products:
        try:
            svt_spec = get_product("octopus_flexible_import")
            unique_products.setdefault(svt_spec.product_id, svt_spec)
        except KeyError:
            pass

    session = async_get_clientsession(hass)
    tasks = [
        _async_fetch_product_rates(
            session,
            spec,
            norm_region,
            product_list_cache,
            rate_cache,
            force=force,
        )
        for spec in unique_products.values()
    ]
    if include_agile_forecast and needs_agile_forecast:
        tasks.append(
            _async_fetch_agile_forecast(session, norm_region, rate_cache, force=force)
        )

    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)

    await storage.async_save()
    return {
        "region": norm_region,
        "products_checked": len(unique_products),
        "agile_forecast_enabled": bool(include_agile_forecast and needs_agile_forecast),
    }


def _evaluate_cached_kraken_slots(
    record: dict[str, Any] | None,
    start_sim_dt: datetime.datetime,
    num_slots: int = 96,
) -> tuple[list[float | None], float | None, str]:
    """Map cached Kraken valid_from/valid_to intervals onto 30-min local slots."""
    slots: list[float | None] = [None] * num_slots
    if not isinstance(record, dict):
        return slots, None, ""

    raw_rates = record.get("rates")
    if not isinstance(raw_rates, list) or not raw_rates:
        return slots, record.get("standing_charge_p"), str(record.get("fetched_at") or "")

    parsed_intervals: list[tuple[datetime.datetime | None, datetime.datetime | None, float]] = []
    for item in raw_rates:
        if not isinstance(item, dict) or item.get("value_inc_vat") is None:
            continue
        vf = _parse_iso_to_local_naive(item.get("valid_from"))
        vt = _parse_iso_to_local_naive(item.get("valid_to"))
        parsed_intervals.append((vf, vt, float(item["value_inc_vat"])))

    for idx in range(num_slots):
        slot_mid = start_sim_dt + datetime.timedelta(minutes=30 * idx + 15)
        for vf, vt, val_p in parsed_intervals:
            if (vf is None or vf <= slot_mid) and (vt is None or slot_mid < vt):
                slots[idx] = val_p
                break

    standing = record.get("standing_charge_p")
    return (
        slots,
        float(standing) if standing is not None else None,
        str(record.get("fetched_at") or ""),
    )


def _evaluate_agile_forecast_slots(
    record: dict[str, Any] | None,
    start_sim_dt: datetime.datetime,
    num_slots: int = 96,
) -> list[float | None]:
    """Map cached agileforecast.co.uk timestamps onto 30-min local slots."""
    slots: list[float | None] = [None] * num_slots
    if not isinstance(record, dict):
        return slots
    prices = record.get("prices")
    if not isinstance(prices, list):
        return slots

    lookup: dict[datetime.datetime, float] = {}
    for item in prices:
        if not isinstance(item, dict):
            continue
        dt_obj = _parse_iso_to_local_naive(item.get("date_time"))
        pred = item.get("agile_pred")
        if dt_obj is not None and pred is not None:
            key = dt_obj.replace(minute=(dt_obj.minute // 30) * 30, second=0, microsecond=0)
            lookup[key] = float(pred)

    for idx in range(num_slots):
        slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        if slot_dt in lookup:
            slots[idx] = lookup[slot_dt]
    return slots


def _evaluate_agile_export_forecast_slots(
    record: dict[str, Any] | None,
    start_sim_dt: datetime.datetime,
    num_slots: int = 96,
) -> list[float | None]:
    """Map cached Agile forecast timestamps onto Outgoing Agile export estimates (p/kWh)."""
    slots: list[float | None] = [None] * num_slots
    if not isinstance(record, dict):
        return slots
    prices = record.get("prices")
    if not isinstance(prices, list):
        return slots

    lookup: dict[datetime.datetime, float] = {}
    for item in prices:
        if not isinstance(item, dict):
            continue
        dt_obj = _parse_iso_to_local_naive(item.get("date_time"))
        if dt_obj is None:
            continue
        key = dt_obj.replace(minute=(dt_obj.minute // 30) * 30, second=0, microsecond=0)
        if item.get("export_pred") is not None:
            try:
                lookup[key] = round(float(item["export_pred"]), 2)
                continue
            except (TypeError, ValueError):
                pass
        pred_imp = item.get("agile_pred")
        if pred_imp is None:
            continue
        try:
            imp_p = float(pred_imp)
            in_peak = 16 <= key.hour < 19
            if in_peak:
                est_exp = max(0.0, (imp_p - 12.0) * 0.55 + 9.0)
            else:
                est_exp = max(0.0, imp_p * 0.45)
            lookup[key] = round(est_exp, 2)
        except (TypeError, ValueError):
            continue

    for idx in range(num_slots):
        slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        if slot_dt in lookup:
            slots[idx] = lookup[slot_dt]
    return slots


def _build_fallback_slots(
    spec: TariffProductSpec,
    start_sim_dt: datetime.datetime,
    num_slots: int = 96,
) -> tuple[list[float], list[bool]]:
    """Build 96-slot fallback rate & offpeak arrays from TariffProductSpec bands."""
    rates: list[float] = []
    offpeak: list[bool] = []
    for idx in range(num_slots):
        slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        slot_min = slot_dt.hour * 60 + slot_dt.minute
        matched_rate = spec.default_rate_p
        matched_op = False
        for band in spec.fallback_bands:
            if _slot_in_band(slot_min, band.start_hhmm, band.end_hhmm):
                matched_rate = band.rate_p
                matched_op = band.is_offpeak
                break
        rates.append(round(matched_rate, 3))
        offpeak.append(matched_op)
    return rates, offpeak


def _infer_offpeak_mask_from_rates(
    spec: TariffProductSpec,
    rates: list[float],
    start_sim_dt: datetime.datetime,
) -> list[bool]:
    """Derive off-peak slot flags from product bands or live Kraken/HA ToU step rates."""
    if spec.tariff_type == TariffType.FLAT:
        return [False] * len(rates)

    if spec.tariff_type == TariffType.DYNAMIC:
        sorted_r = sorted(rates[:48]) if len(rates) >= 48 else sorted(rates)
        q25 = sorted_r[max(0, int(len(sorted_r) * 0.25) - 1)] if sorted_r else 10.0
        return [r <= 0.0 or r <= q25 for r in rates]

    min_r = min(rates) if rates else 0.0
    max_r = max(rates) if rates else 0.0
    if (max_r - min_r) >= 2.0:
        cutoff = min_r + (max_r - min_r) * 0.25
        return [r <= cutoff for r in rates]

    _, fb_op = _build_fallback_slots(spec, start_sim_dt, len(rates))
    return fb_op


def resolve_pairing_rates(
    coordinator: GridIQCoordinator,
    pairing_id: str,
    start_sim_dt: datetime.datetime,
    *,
    region: str = "C",
    enable_agile_forecast: bool = False,
    is_active_pairing: bool = False,
    num_slots: int = 96,
    slot_minutes: int | None = None,
) -> ResolvedTariffRates:
    """Resolve 48h half-hourly import/export rates with active-account sensor & Kraken priority."""
    pairing = get_pairing(pairing_id)
    norm_region = _normalize_region(region)
    controls = coordinator.controls

    peak_raw = float(controls.get("peak_buy_price", DEFAULT_PEAK_BUY_GBP))
    op_raw = float(controls.get("offpeak_buy_price", DEFAULT_OFFPEAK_BUY_GBP))
    exp_raw = float(controls.get("flat_export_price", DEFAULT_FLAT_EXPORT_GBP))
    sc_raw = float(controls.get("standing_charge", DEFAULT_STANDING_CHARGE_GBP))
    manual_peak_p = peak_raw * 100.0 if peak_raw < 2.0 else peak_raw
    manual_op_p = op_raw * 100.0 if op_raw < 2.0 else op_raw
    manual_exp_p = exp_raw * 100.0 if exp_raw < 2.0 else exp_raw
    manual_sc_p = sc_raw * 100.0 if sc_raw < 5.0 else sc_raw

    # 1. Custom / Manual / European Spot HA-Sensor pairing
    if pairing.is_custom:
        from .eu_spot_adapter import extract_eu_spot_lookup

        offpeak_windows = get_offpeak_windows(coordinator)
        is_eu_spot = bool(
            pairing.is_international
            or str(coordinator.config.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower() == MARKET_REGION_EU
        )
        eff_slot_min = 15 if (slot_minutes == 15 or (slot_minutes is None and num_slots == 192)) else 30
        slots_per_day = 1440 // eff_slot_min
        eff_num_slots = (slots_per_day * 2) if (slot_minutes == 15 and num_slots == 96) else int(num_slots)

        native_slot_min = 30
        spot_src_tag = "ha_sensor"
        if is_eu_spot:
            ha_imp, native_slot_min, spot_fmt = extract_eu_spot_lookup(
                coordinator,
                CONF_IMPORT_RATE_SENSOR,
                direction="import",
                base_date=start_sim_dt.date(),
                slot_minutes=eff_slot_min,
            )
            ha_exp, _, _ = extract_eu_spot_lookup(
                coordinator,
                CONF_EXPORT_RATE_SENSOR,
                direction="export",
                base_date=start_sim_dt.date(),
                slot_minutes=eff_slot_min,
            )
            if not ha_exp and ha_imp and not coordinator.get_entity_id(CONF_EXPORT_RATE_SENSOR):
                from ...const import CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE
                if float(coordinator.config.get(CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE) or 0.0) != 0.0:
                    ha_exp, _, _ = extract_eu_spot_lookup(
                        coordinator,
                        CONF_IMPORT_RATE_SENSOR,
                        direction="export",
                        base_date=start_sim_dt.date(),
                        slot_minutes=eff_slot_min,
                    )
            if spot_fmt != "none":
                spot_src_tag = f"eu_spot_{spot_fmt}"
        else:
            ha_imp = extract_rates_lookup(coordinator, CONF_IMPORT_RATE_SENSOR)
            ha_exp = extract_rates_lookup(coordinator, CONF_EXPORT_RATE_SENSOR)
        ha_sc = read_standing_charge_p(coordinator)

        imp_out: list[float] = []
        exp_out: list[float] = []
        op_mask: list[bool] = []
        conf_imp: list[bool] = []
        conf_exp: list[bool] = []

        for idx in range(eff_num_slots):
            slot_dt = start_sim_dt + datetime.timedelta(minutes=eff_slot_min * idx)
            slot_lookup_dt = (
                slot_dt
                if eff_slot_min == 15
                else slot_dt.replace(minute=(slot_dt.minute // 30) * 30)
            )
            fallback_30_dt = slot_dt.replace(minute=(slot_dt.minute // 30) * 30)
            is_op = is_dt_in_offpeak(slot_dt, offpeak_windows)
            op_mask.append(is_op)
            if slot_lookup_dt in ha_imp:
                imp_out.append(float(ha_imp[slot_lookup_dt]))
                conf_imp.append(True)
            elif fallback_30_dt in ha_imp:
                imp_out.append(float(ha_imp[fallback_30_dt]))
                conf_imp.append(True)
            elif idx >= slots_per_day and (slot_lookup_dt - datetime.timedelta(days=1)) in ha_imp:
                imp_out.append(float(ha_imp[slot_lookup_dt - datetime.timedelta(days=1)]))
                conf_imp.append(False if is_eu_spot else True)
            elif idx >= slots_per_day and (fallback_30_dt - datetime.timedelta(days=1)) in ha_imp:
                imp_out.append(float(ha_imp[fallback_30_dt - datetime.timedelta(days=1)]))
                conf_imp.append(False if is_eu_spot else True)
            else:
                imp_out.append(manual_op_p if is_op else manual_peak_p)
                conf_imp.append(not bool(ha_imp))

            if slot_lookup_dt in ha_exp:
                exp_out.append(float(ha_exp[slot_lookup_dt]))
                conf_exp.append(True)
            elif fallback_30_dt in ha_exp:
                exp_out.append(float(ha_exp[fallback_30_dt]))
                conf_exp.append(True)
            elif idx >= slots_per_day and (slot_lookup_dt - datetime.timedelta(days=1)) in ha_exp:
                exp_out.append(float(ha_exp[slot_lookup_dt - datetime.timedelta(days=1)]))
                conf_exp.append(False if is_eu_spot else True)
            elif idx >= slots_per_day and (fallback_30_dt - datetime.timedelta(days=1)) in ha_exp:
                exp_out.append(float(ha_exp[fallback_30_dt - datetime.timedelta(days=1)]))
                conf_exp.append(False if is_eu_spot else True)
            else:
                exp_out.append(manual_exp_p)
                conf_exp.append(not bool(ha_exp))

        if is_eu_spot and ha_imp and not any(op_mask):
            op_mask = _infer_offpeak_mask_from_rates(imp_out)

        return ResolvedTariffRates(
            pairing_id=pairing.pairing_id,
            label=pairing.label,
            short_label=pairing.short_label,
            supplier=pairing.supplier,
            region="EU" if is_eu_spot else norm_region,
            import_p=imp_out,
            export_p=exp_out,
            standing_charge_p=round(ha_sc if ha_sc is not None else manual_sc_p, 2),
            offpeak_mask=op_mask,
            confirmed_import_mask=conf_imp,
            confirmed_export_mask=conf_exp,
            import_source=spot_src_tag if ha_imp else "manual",
            export_source=spot_src_tag if ha_exp else "manual",
            import_is_dynamic=bool(ha_imp or is_eu_spot),
            export_is_dynamic=bool(ha_exp),
            native_slot_minutes=native_slot_min,
            slot_minutes=eff_slot_min,
            supports_smart_slots=bool(coordinator.get_entity_id(CONF_SMART_SLOT_SENSOR)),
            fetched_at=dt_util.now().strftime("%H:%M"),
        )

    # 2. Catalog Pairing (Octopus / EDF / E.ON Next)
    imp_spec = get_product(pairing.import_product_id)
    exp_spec = get_product(pairing.export_product_id)
    rate_cache: dict[str, Any] = coordinator.storage.data.get("tariff_rate_cache", {}) or {}

    imp_rec = rate_cache.get(f"{imp_spec.product_id}__{norm_region}")
    exp_rec = rate_cache.get(f"{exp_spec.product_id}__{norm_region}")

    kraken_imp, kraken_sc, imp_fetched_at = _evaluate_cached_kraken_slots(
        imp_rec, start_sim_dt, num_slots
    )
    kraken_exp, _, exp_fetched_at = _evaluate_cached_kraken_slots(
        exp_rec, start_sim_dt, num_slots
    )

    # Active pairing can pull exact account-specific rates (e.g. BottlecapDave Loyal IOG 6.6p)
    ha_imp_lookup = (
        extract_rates_lookup(coordinator, CONF_IMPORT_RATE_SENSOR)
        if is_active_pairing
        else {}
    )
    ha_exp_lookup = (
        extract_rates_lookup(coordinator, CONF_EXPORT_RATE_SENSOR)
        if is_active_pairing
        else {}
    )
    ha_standing_p = read_standing_charge_p(coordinator) if is_active_pairing else None
    use_manual_override = bool(
        is_active_pairing and controls.get("manual_rate_override", False)
    )

    forecast_imp = (
        _evaluate_agile_forecast_slots(
            rate_cache.get(f"agile_forecast__{norm_region}"),
            start_sim_dt,
            num_slots,
        )
        if enable_agile_forecast and imp_spec.product_id == "octopus_agile_import"
        else [None] * num_slots
    )
    forecast_exp = (
        _evaluate_agile_export_forecast_slots(
            rate_cache.get(f"agile_forecast__{norm_region}"),
            start_sim_dt,
            num_slots,
        )
        if enable_agile_forecast and exp_spec.product_id == "octopus_agile_export"
        else [None] * num_slots
    )

    fb_imp, fb_op_mask = _build_fallback_slots(imp_spec, start_sim_dt, num_slots)
    fb_exp, _ = _build_fallback_slots(exp_spec, start_sim_dt, num_slots)

    # Stitch IMPORT leg:
    # Active HA account sensor -> Manual Override (if ON) -> Kraken Live -> Agile Forecast -> Repeat -> Fallback
    final_imp: list[float] = []
    conf_imp_mask: list[bool] = []
    used_kraken_imp = False
    used_ha_imp = False
    used_manual_imp = False
    forecast_slots_count = 0

    for idx in range(num_slots):
        slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        if slot_dt in ha_imp_lookup:
            final_imp.append(round(float(ha_imp_lookup[slot_dt]), 3))
            conf_imp_mask.append(True)
            used_ha_imp = True
        elif (
            idx >= 48
            and imp_spec.tariff_type != TariffType.DYNAMIC
            and (slot_dt - datetime.timedelta(days=1)) in ha_imp_lookup
        ):
            # Fixed ToU account rates (e.g. BottlecapDave Loyal IOG) repeat reliably onto tomorrow
            final_imp.append(
                round(float(ha_imp_lookup[slot_dt - datetime.timedelta(days=1)]), 3)
            )
            conf_imp_mask.append(True)
            used_ha_imp = True
        elif use_manual_override and imp_spec.tariff_type != TariffType.DYNAMIC:
            final_imp.append(round(manual_op_p if fb_op_mask[idx] else manual_peak_p, 3))
            conf_imp_mask.append(True)
            used_manual_imp = True
        elif kraken_imp[idx] is not None:
            final_imp.append(round(float(kraken_imp[idx]), 3))
            conf_imp_mask.append(True)
            used_kraken_imp = True
        elif forecast_imp[idx] is not None:
            final_imp.append(round(float(forecast_imp[idx]), 3))
            conf_imp_mask.append(False)
            forecast_slots_count += 1
        elif idx >= 48 and conf_imp_mask[idx - 48]:
            final_imp.append(final_imp[idx - 48])
            conf_imp_mask.append(imp_spec.tariff_type != TariffType.DYNAMIC)
        else:
            final_imp.append(fb_imp[idx])
            conf_imp_mask.append(False)

    # Stitch EXPORT leg:
    # Active HA account sensor -> Manual Override (flat exports only) -> Kraken Live -> Repeat -> Fallback
    final_exp: list[float] = []
    conf_exp_mask: list[bool] = []
    used_kraken_exp = False
    used_ha_exp = False
    used_manual_exp = False
    forecast_exp_slots_count = 0

    for idx in range(num_slots):
        slot_dt = start_sim_dt + datetime.timedelta(minutes=30 * idx)
        if slot_dt in ha_exp_lookup:
            final_exp.append(round(float(ha_exp_lookup[slot_dt]), 3))
            conf_exp_mask.append(True)
            used_ha_exp = True
        elif (
            idx >= 48
            and exp_spec.tariff_type != TariffType.DYNAMIC
            and (slot_dt - datetime.timedelta(days=1)) in ha_exp_lookup
        ):
            final_exp.append(
                round(float(ha_exp_lookup[slot_dt - datetime.timedelta(days=1)]), 3)
            )
            conf_exp_mask.append(True)
            used_ha_exp = True
        elif use_manual_override and exp_spec.tariff_type == TariffType.FLAT:
            final_exp.append(round(manual_exp_p, 3))
            conf_exp_mask.append(True)
            used_manual_exp = True
        elif kraken_exp[idx] is not None:
            final_exp.append(round(float(kraken_exp[idx]), 3))
            conf_exp_mask.append(True)
            used_kraken_exp = True
        elif forecast_exp[idx] is not None:
            final_exp.append(round(float(forecast_exp[idx]), 3))
            conf_exp_mask.append(False)
            forecast_exp_slots_count += 1
        elif idx >= 48 and conf_exp_mask[idx - 48]:
            final_exp.append(final_exp[idx - 48])
            conf_exp_mask.append(exp_spec.tariff_type != TariffType.DYNAMIC)
        else:
            final_exp.append(fb_exp[idx])
            conf_exp_mask.append(False)

    imp_source = (
        "ha_sensor"
        if used_ha_imp
        else (
            "manual"
            if used_manual_imp
            else (
                "kraken_live"
                if used_kraken_imp
                else ("agile_forecast" if forecast_slots_count > 0 else "fallback")
            )
        )
    )
    exp_source = (
        "ha_sensor"
        if used_ha_exp
        else (
            "manual"
            if used_manual_exp
            else (
                "kraken_live"
                if used_kraken_exp
                else ("agile_forecast" if forecast_exp_slots_count > 0 else "fallback")
            )
        )
    )

    if ha_standing_p is not None:
        standing_p = ha_standing_p
    elif use_manual_override:
        standing_p = manual_sc_p
    elif kraken_sc is not None:
        standing_p = kraken_sc
    else:
        standing_p = imp_spec.default_standing_p

    offpeak_mask = _infer_offpeak_mask_from_rates(imp_spec, final_imp, start_sim_dt)

    return ResolvedTariffRates(
        pairing_id=pairing.pairing_id,
        label=pairing.label,
        short_label=pairing.short_label,
        supplier=pairing.supplier,
        region=norm_region,
        import_p=final_imp,
        export_p=final_exp,
        standing_charge_p=round(standing_p, 2),
        offpeak_mask=offpeak_mask,
        confirmed_import_mask=conf_imp_mask,
        confirmed_export_mask=conf_exp_mask,
        import_source=imp_source,
        export_source=exp_source,
        import_is_dynamic=(imp_spec.tariff_type == TariffType.DYNAMIC),
        export_is_dynamic=(exp_spec.tariff_type == TariffType.DYNAMIC),
        supports_smart_slots=pairing.supports_smart_slots,
        forecast_slots_count=forecast_slots_count,
        fetched_at=imp_fetched_at or exp_fetched_at,
    )
# Ofgem GB Direct Debit electricity price cap averages (0% VAT on electricity Oct 2026 – Jun 2027)
_OFGEM_CAP_Q4_2026_RATE_P = 26.32
_OFGEM_CAP_Q4_2026_STANDING_P = 54.83
_OFGEM_CAP_Q1_2027_RATE_P = 32.69
_OFGEM_CAP_Q1_2027_STANDING_P = 54.77


def resolve_standard_flat_benchmark(
    coordinator: GridIQCoordinator,
    date_str: str | None = None,
) -> dict[str, Any]:
    """Resolve the timing-invariant Standard Variable flat-rate benchmark for Verified Savings.

    Priority:
      1. Live regional Flexible Octopus (VAR-22-11-01, DIRECT_DEBIT) from Kraken cache.
      2. Date-aware Ofgem GB Direct Debit price cap fallback for UK Kraken pairings.
      3. User's configured peak/flat unit rate & standing charge for Custom / non-UK setups.
    """
    cfg = coordinator.config if isinstance(coordinator.config, dict) else {}
    controls = coordinator.controls if isinstance(coordinator.controls, dict) else {}
    active_pid = str(cfg.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
    pairing = get_pairing(active_pid)
    region = _normalize_region(cfg.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)

    target_date = str(date_str or "").strip()
    if not target_date:
        target_date = dt_util.now().strftime("%Y-%m-%d")

    try:
        midday_dt = datetime.datetime.strptime(target_date, "%Y-%m-%d").replace(hour=12, minute=0)
    except ValueError:
        midday_dt = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0, tzinfo=None)

    market_region = str(cfg.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
    if market_region == MARKET_REGION_EU or pairing.is_international:
        ref_raw = cfg.get(CONF_REFERENCE_FLAT_RATE)
        if ref_raw not in (None, "", 0, 0.0):
            ref_val = float(ref_raw)
            unit_p = ref_val * 100.0 if ref_val < 5.0 else ref_val
        else:
            peak_raw = float(controls.get("peak_buy_price", DEFAULT_PEAK_BUY_GBP))
            unit_p = peak_raw * 100.0 if peak_raw < 5.0 else peak_raw
        sc_raw = float(controls.get("standing_charge", DEFAULT_STANDING_CHARGE_GBP))
        sc_p = sc_raw * 100.0 if sc_raw < 5.0 else sc_raw
        return {
            "unit_rate_p": round(unit_p, 2),
            "standing_charge_p": round(sc_p, 2),
            "label": "Reference Flat Rate",
            "source": "eu_reference_flat",
            "region": "EU",
        }

    rate_cache = (coordinator.storage.data or {}).get("tariff_rate_cache") or {}
    svt_rec = rate_cache.get(f"octopus_flexible_import__{region}")
    if isinstance(svt_rec, dict) and svt_rec.get("rates"):
        slots, sc_p, _fetched = _evaluate_cached_kraken_slots(svt_rec, midday_dt, num_slots=1)
        rate_p = slots[0]
        if rate_p is None:
            dd_rows = _filter_direct_debit_results(svt_rec.get("rates") or [])
            for row in dd_rows:
                if row.get("value_inc_vat") is not None:
                    rate_p = float(row["value_inc_vat"])
                    break
        if rate_p is not None and rate_p > 0:
            standing_p = float(sc_p) if sc_p is not None else (
                _OFGEM_CAP_Q1_2027_STANDING_P if target_date >= "2027-01-01" else _OFGEM_CAP_Q4_2026_STANDING_P
            )
            return {
                "unit_rate_p": round(float(rate_p), 2),
                "standing_charge_p": round(standing_p, 2),
                "label": f"Flexible Octopus ({region})",
                "source": "kraken_flexible",
                "region": region,
            }

    if not pairing.is_custom:
        if target_date >= "2027-01-01":
            return {
                "unit_rate_p": _OFGEM_CAP_Q1_2027_RATE_P,
                "standing_charge_p": _OFGEM_CAP_Q1_2027_STANDING_P,
                "label": "Ofgem SVT Cap (Jan 2027)",
                "source": "ofgem_cap_fallback",
                "region": region,
            }
        return {
            "unit_rate_p": _OFGEM_CAP_Q4_2026_RATE_P,
            "standing_charge_p": _OFGEM_CAP_Q4_2026_STANDING_P,
            "label": "Ofgem SVT Cap (Q4 2026)",
            "source": "ofgem_cap_fallback",
            "region": region,
        }

    peak_raw = float(controls.get("peak_buy_price", DEFAULT_PEAK_BUY_GBP))
    sc_raw = float(controls.get("standing_charge", DEFAULT_STANDING_CHARGE_GBP))
    unit_p = peak_raw * 100.0 if peak_raw < 2.0 else peak_raw
    sc_p = sc_raw * 100.0 if sc_raw < 5.0 else sc_raw
    return {
        "unit_rate_p": round(unit_p, 2),
        "standing_charge_p": round(sc_p, 2),
        "label": "Standard Flat Rate",
        "source": "custom_flat_fallback",
        "region": region,
    }
