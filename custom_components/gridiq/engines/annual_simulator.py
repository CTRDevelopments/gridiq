"""12-Month Annual What-If & ROI Simulator, 4-Season Playbook & Tariff/Sizing Tournament."""

from __future__ import annotations

import calendar
import datetime
import logging
import math
import time
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from ..adapters.tariffs.catalog import TARIFF_PAIRINGS, get_pairing, get_product
from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    ANNUAL_CACHE_MAX_AGE_DAYS,
    ANNUAL_SAVED_RUNS_MAX,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_HEATPUMP_MODEL,
    CONF_TARIFF_REGION,
    DEFAULT_ANNUAL_ELECTRICITY_INFLATION_PCT,
    DEFAULT_ANNUAL_EV_WEEKLY_KWH,
    DEFAULT_ANNUAL_REALITY_HAIRCUT_PCT,
    DEFAULT_ANNUAL_SOLAR_FADE_PCT,
    DEFAULT_ANNUAL_SYSTEM_COST_GBP,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_DESIGN_HTC,
    DEFAULT_DHW_SETPOINT,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_HEATPUMP_MODEL,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    DEFAULT_INVERTER_EFF,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_OFFPEAK_HOLD_HOURS,
    DEFAULT_ROUND_TRIP_EFF,
    DEFAULT_STRATEGY_APPETITE_PCT,
    DEFAULT_SUMMER_CUTOFF,
    DEFAULT_TARGET_TEMP_DAY,
    DEFAULT_TARIFF_REGION,
    OFFPEAK_MODE_FULL,
    OFFPEAK_MODE_GENTLE,
    OFFPEAK_MODE_JIT,
)
from .battery_learner import (
    build_effective_rate_grid,
    get_effective_split_efficiencies,
    project_battery_temp_horizon,
)
from .heatpump_profiles import get_heatpump_profile
from .helpers import resolve_offpeak_charge_mode
from .load_forecaster import compute_load_model
from .simulator import (
    _resolve_active_and_compare_pairings,
    _solve_single_pairing_dp,
)
from .solar_damping import (
    SKY_AZ_EDGES,
    SKY_EL_EDGES,
    _approx_sun_position,
    _bin_index,
    _get_location_lat_lon,
    get_solar_damping_payload,
)
from .what_if import (
    _OPT_DOMAINS,
    SAFE_STRATEGY_META,
    TACTICAL_AUTO_KEYS,
    _describe_tactical_profile,
    _format_ctrl_val,
    _replay_committed_plan_open_loop,
    _values_differ,
    get_what_if_defaults,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
_KRAKEN_BASE_URL = "https://api.oegb-kraken.energy/v1/products"
_MONTH_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Representative seasonal months for the 4-Season Strategy Playbook
_SEASON_DEFS: tuple[tuple[str, tuple[int, ...], str], ...] = (
    ("Winter", (12, 1, 2), "Cold · Low Sun"),
    ("Spring", (3, 4, 5), "Mild · Rising Sun"),
    ("Summer", (6, 7, 8), "Warm · Peak Sun"),
    ("Autumn", (9, 10, 11), "Cool · Fading Sun"),
)


def get_annual_progress(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return live progress snapshot for in-flight Annual ROI, Playbook, or Tournament runs."""
    raw = getattr(coordinator, "_annual_progress", None)
    if not isinstance(raw, dict):
        return {"running": False, "pct": 0, "done": 0, "total": 0, "stage": "", "task": ""}
    return dict(raw)


def _set_progress(
    coordinator: GridIQCoordinator,
    *,
    running: bool,
    pct: int,
    done: int,
    total: int,
    stage: str,
    task: str,
) -> None:
    coordinator._annual_progress = {
        "running": bool(running),
        "pct": max(0, min(100, int(pct))),
        "done": max(0, int(done)),
        "total": max(1, int(total)),
        "stage": str(stage),
        "task": str(task),
    }


def get_annual_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return cached annual simulation, 4-season playbook, tournament & saved runs for UI hydration."""
    store = coordinator.storage.data
    cache = store.get("annual_sim_cache") or {}
    return {
        "last_simulation": dict(store.get("last_annual_simulation") or {}),
        "last_playbook": dict(store.get("last_seasonal_playbook") or {}),
        "last_tournament": dict(store.get("last_annual_tournament") or {}),
        "saved_runs": list(store.get("annual_saved_runs") or []),
        "cache_summary": {
            "has_weather": bool(cache.get("weather_days")),
            "weather_source": str(cache.get("weather_source") or ""),
            "fetched_at": str(cache.get("fetched_at") or ""),
            "agile_days_cached": len((cache.get("agile_history") or {})),
        },
        "defaults": {
            "sample_mode": "fast",
            "weekly_ev_kwh": DEFAULT_ANNUAL_EV_WEEKLY_KWH,
            "include_heat_pump": bool(coordinator.heat_pump_enabled),
            "system_cost_gbp": DEFAULT_ANNUAL_SYSTEM_COST_GBP,
            "inflation_pct": DEFAULT_ANNUAL_ELECTRICITY_INFLATION_PCT,
            "solar_fade_pct": DEFAULT_ANNUAL_SOLAR_FADE_PCT,
            "reality_haircut_pct": DEFAULT_ANNUAL_REALITY_HAIRCUT_PCT,
        },
    }


def _fmt_gbp_plain(val: float) -> str:
    v = round(float(val), 2)
    return f"-£{abs(v):.2f}" if v < -0.004 else f"£{abs(v):.2f}"


# -----------------------------------------------------------------------------
# 1. WEATHER ARCHIVE (OPEN-METEO + CLIMATOLOGY FALLBACK) & PV CALIBRATION
# -----------------------------------------------------------------------------
def _generate_fallback_weather_days(
    end_date: datetime.date,
    lat_deg: float,
    lon_deg: float,
) -> list[dict[str, Any]]:
    """Build 365 deterministic latitude-aware hourly weather days when Open-Meteo is unreachable."""
    lat_adj = max(-6.0, min(6.0, (52.5 - abs(lat_deg)) * 0.45))
    days: list[dict[str, Any]] = []
    start_date = end_date - datetime.timedelta(days=364)
    for offset in range(365):
        d = start_date + datetime.timedelta(days=offset)
        doy = d.timetuple().tm_yday
        season_t = -math.cos(2.0 * math.pi * (doy - 18) / 365.0)
        wave = math.sin(offset * 0.61) * 2.8 + math.cos(offset * 1.13) * 1.6
        t_mean = 10.5 + lat_adj + (7.2 * season_t) + wave
        diurnal = 3.2 + max(0.0, 2.2 * season_t)
        cloud_factor = max(0.28, min(1.0, 0.66 + 0.28 * math.sin(offset * 0.93 + 0.7)))

        temps: list[float] = []
        irr_wm2: list[float] = []
        for h in range(24):
            t_h = t_mean - diurnal * math.cos(2.0 * math.pi * (h - 3) / 24.0)
            temps.append(round(t_h, 1))
            _, el = _approx_sun_position(
                datetime.datetime(d.year, d.month, d.day, h, 30), lat_deg, lon_deg
            )
            if el > 0.5:
                clear_wm2 = 980.0 * math.sin(math.radians(el)) * (0.78 + 0.22 * max(0.0, season_t))
                irr_wm2.append(round(max(0.0, clear_wm2 * cloud_factor), 1))
            else:
                irr_wm2.append(0.0)

        days.append(
            {
                "date": d.isoformat(),
                "month": d.month,
                "weekday": d.weekday(),
                "temps": temps,
                "irr_wm2": irr_wm2,
                "t_mean": round(sum(temps) / 24.0, 2),
                "irr_sum": round(sum(irr_wm2), 1),
            }
        )
    return days


async def _async_get_annual_weather(
    coordinator: GridIQCoordinator,
    *,
    force_refresh: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch and cache 12 months of hourly weather from Open-Meteo archive (30-day TTL)."""
    lat, lon = _get_location_lat_lon(coordinator)
    lat_key = f"{lat:.2f},{lon:.2f}"
    cache = coordinator.storage.data.setdefault("annual_sim_cache", {})
    cached_days = cache.get("weather_days")
    cached_at = float(cache.get("weather_fetched_ts") or 0.0)
    age_days = (time.time() - cached_at) / 86400.0 if cached_at > 0 else 999.0

    if (
        (not force_refresh)
        and isinstance(cached_days, list)
        and len(cached_days) >= 300
        and cache.get("lat_lon_key") == lat_key
        and age_days < ANNUAL_CACHE_MAX_AGE_DAYS
    ):
        return cached_days, str(cache.get("weather_source") or "open_meteo_archive")

    end_date = dt_util.now().date() - datetime.timedelta(days=5)
    start_date = end_date - datetime.timedelta(days=364)
    tilt_deg = max(15, min(50, round(abs(lat) * 0.72)))

    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "hourly": "temperature_2m,shortwave_radiation,global_tilted_irradiance",
        "tilt": str(tilt_deg),
        "azimuth": "0",
        "timezone": "GMT",
    }

    parsed_days: list[dict[str, Any]] = []
    source = "open_meteo_archive"
    try:
        session = async_get_clientsession(coordinator.hass)
        async with session.get(_OPEN_METEO_ARCHIVE_URL, params=params, timeout=25) as resp:
            if resp.status == 200:
                payload = await resp.json()
                hourly = payload.get("hourly") or {}
                times = hourly.get("time") or []
                temps = hourly.get("temperature_2m") or []
                gti = hourly.get("global_tilted_irradiance") or []
                ghi = hourly.get("shortwave_radiation") or []
                by_date: dict[str, dict[str, list[float]]] = {}
                for idx, t_str in enumerate(times):
                    if not isinstance(t_str, str) or len(t_str) < 13:
                        continue
                    d_str = t_str[:10]
                    bucket = by_date.setdefault(d_str, {"temps": [10.0] * 24, "irr": [0.0] * 24})
                    try:
                        hr = int(t_str[11:13])
                    except ValueError:
                        continue
                    if 0 <= hr < 24:
                        tv = temps[idx] if idx < len(temps) else None
                        iv = gti[idx] if (idx < len(gti) and gti[idx] is not None) else (
                            ghi[idx] if idx < len(ghi) else 0.0
                        )
                        bucket["temps"][hr] = round(float(tv) if tv is not None else 10.0, 1)
                        bucket["irr"][hr] = round(max(0.0, float(iv or 0.0)), 1)

                for d_str in sorted(by_date.keys()):
                    try:
                        d_obj = datetime.date.fromisoformat(d_str)
                    except ValueError:
                        continue
                    b = by_date[d_str]
                    parsed_days.append(
                        {
                            "date": d_str,
                            "month": d_obj.month,
                            "weekday": d_obj.weekday(),
                            "temps": b["temps"],
                            "irr_wm2": b["irr"],
                            "t_mean": round(sum(b["temps"]) / 24.0, 2),
                            "irr_sum": round(sum(b["irr"]), 1),
                        }
                    )
            else:
                _LOGGER.debug("Open-Meteo archive returned HTTP %s; using climatology fallback", resp.status)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Open-Meteo archive unavailable (%s); using seasonal climatology fallback", err)

    if len(parsed_days) < 300:
        parsed_days = _generate_fallback_weather_days(end_date, lat, lon)
        source = "seasonal_fallback"

    cache["weather_days"] = parsed_days
    cache["weather_source"] = source
    cache["weather_fetched_ts"] = time.time()
    cache["fetched_at"] = dt_util.now().strftime("%Y-%m-%d %H:%M")
    cache["lat_lon_key"] = lat_key
    await coordinator.storage.async_save()
    return parsed_days, source


def _estimate_effective_pv_kwp(
    coordinator: GridIQCoordinator,
    weather_days: list[dict[str, Any]],
) -> tuple[float, str]:
    """Auto-calibrate effective solar array scale (kWp) from Solcast/PV history (fallback 8.0 kWp)."""
    store = coordinator.storage.data
    fc_hist = store.get("solcast_daily_history") or {}
    pv_hist = store.get("pv_daily_history") or {}

    peak_hr_kwh = 0.0
    for arr in fc_hist.values():
        if isinstance(arr, list) and arr:
            peak_hr_kwh = max(peak_hr_kwh, max(float(v or 0.0) for v in arr))
    for cum in pv_hist.values():
        if isinstance(cum, list) and len(cum) == 24:
            for h in range(1, 24):
                if cum[h] is not None and cum[h - 1] is not None:
                    diff = max(0.0, float(cum[h]) - float(cum[h - 1]))
                    if diff < 35.0:
                        peak_hr_kwh = max(peak_hr_kwh, diff)

    if peak_hr_kwh >= 0.8:
        now_m = dt_util.now().month
        m_peaks = [max(d["irr_wm2"]) for d in weather_days if d.get("month") == now_m and d.get("irr_wm2")]
        ref_wm2 = max(350.0, max(m_peaks) if m_peaks else 650.0)
        est_kwp = (peak_hr_kwh * 1000.0) / max(300.0, ref_wm2 * 0.86)
        est_kwp = round(max(1.5, min(30.0, est_kwp)), 1)
        return est_kwp, "auto_calibrated"

    if coordinator.solcast_enabled:
        return 8.0, "default_8kwp"
    return 0.0, "no_pv_detected"


def _build_sky_transmittance_lookup(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Snapshot Option B 3D Sky Map grid so annual solar reflects real horizon obstructions."""
    try:
        sd = get_solar_damping_payload(coordinator)
        sky = sd.get("sky_map") or {}
        grid = sky.get("grid") or []
        return {
            "grid": grid,
            "has_grid": bool(isinstance(grid, list) and len(grid) == 7 and len(grid[0]) == 12),
        }
    except Exception:  # noqa: BLE001
        return {"grid": [], "has_grid": False}


def _apply_sky_transmittance(
    d_date: datetime.date,
    hour: int,
    raw_kwh: float,
    sky_lookup: dict[str, Any],
    lat: float,
    lon: float,
) -> float:
    if raw_kwh <= 0.005 or not sky_lookup.get("has_grid"):
        return raw_kwh
    az, el = _approx_sun_position(
        datetime.datetime(d_date.year, d_date.month, d_date.day, hour, 30), lat, lon
    )
    if el <= 0.5:
        return 0.0
    el_i = _bin_index(el, SKY_EL_EDGES)
    az_i = _bin_index(az, SKY_AZ_EDGES)
    if el_i is None or az_i is None:
        return raw_kwh
    try:
        trans = float(sky_lookup["grid"][el_i][az_i])
        return round(raw_kwh * max(0.15, min(1.0, trans)), 4)
    except (IndexError, TypeError, ValueError):
        return raw_kwh


# -----------------------------------------------------------------------------
# 2. HISTORICAL REGIONAL KRAKEN AGILE FETCHER (WITH 30-DAY CACHE & FALLBACK)
# -----------------------------------------------------------------------------
def _extract_product_codes_for_pairing(pairing_id: str) -> tuple[str | None, str | None]:
    """Safely extract (import_product_code, export_product_code) from catalog."""
    pairing = get_pairing(pairing_id)
    imp_code = None
    exp_code = None
    try:
        imp_prod_id = getattr(pairing, "import_product_id", None) or getattr(pairing, "import_id", None)
        exp_prod_id = getattr(pairing, "export_product_id", None) or getattr(pairing, "export_id", None)
        if imp_prod_id:
            imp_p = get_product(str(imp_prod_id))
            raw_c = (
                getattr(imp_p, "product_code", None)
                or getattr(imp_p, "code", None)
                or getattr(imp_p, "api_code", None)
            )
            if raw_c and "AGILE" in str(raw_c).upper():
                imp_code = str(raw_c)
        if exp_prod_id:
            exp_p = get_product(str(exp_prod_id))
            raw_c = (
                getattr(exp_p, "product_code", None)
                or getattr(exp_p, "code", None)
                or getattr(exp_p, "api_code", None)
            )
            if raw_c and "AGILE" in str(raw_c).upper():
                exp_code = str(raw_c)
    except Exception:  # noqa: BLE001
        pass
    pid_low = pairing_id.lower()
    if imp_code is None and "agile" in pid_low.split("_vs_")[0].split("+")[0]:
        if pid_low.startswith("agile") or "_agile" in pid_low.split("__")[0]:
            imp_code = "AGILE-FLEX-22-11-25"
    if exp_code is None and ("agile_out" in pid_low or "agile-out" in pid_low or pid_low.endswith("agile")):
        exp_code = "AGILE-OUTGOING-19-05-13"
    return imp_code, exp_code


async def _async_fetch_kraken_year_rates(
    coordinator: GridIQCoordinator,
    product_code: str,
    region: str,
    start_date: datetime.date,
    end_date: datetime.date,
) -> dict[str, list[float]]:
    """Fetch paginated trailing 12m regional half-hourly rates (p/kWh) keyed by YYYY-MM-DD."""
    cache = coordinator.storage.data.setdefault("annual_sim_cache", {})
    agile_cache: dict[str, Any] = cache.setdefault("agile_history", {})
    ckey = f"{product_code}:{region.upper()}"
    entry = agile_cache.get(ckey)
    if (
        isinstance(entry, dict)
        and (time.time() - float(entry.get("fetched_ts") or 0.0)) / 86400.0 < ANNUAL_CACHE_MAX_AGE_DAYS
        and len(entry.get("by_date") or {}) >= 120
    ):
        return entry["by_date"]

    tariff_code = f"E-1R-{product_code}-{region.upper()}"
    url = f"{_KRAKEN_BASE_URL}/{product_code}/electricity-tariffs/{tariff_code}/standard-unit-rates/"
    period_from = f"{start_date.isoformat()}T00:00:00Z"
    period_to = f"{(end_date + datetime.timedelta(days=1)).isoformat()}T00:00:00Z"

    by_date: dict[str, list[float | None]] = {}
    try:
        session = async_get_clientsession(coordinator.hass)
        next_url: str | None = url
        next_params: dict[str, Any] | None = {
            "period_from": period_from,
            "period_to": period_to,
            "page_size": 1500,
        }
        for _ in range(14):
            if not next_url:
                break
            async with session.get(next_url, params=next_params, timeout=20) as resp:
                if resp.status != 200:
                    break
                data = await resp.json()
            for item in data.get("results") or []:
                vf = item.get("valid_from")
                val = item.get("value_inc_vat")
                if not isinstance(vf, str) or val is None or len(vf) < 16:
                    continue
                d_str = vf[:10]
                try:
                    hh = int(vf[11:13])
                    mm = int(vf[14:16])
                except ValueError:
                    continue
                slot_i = min(47, max(0, hh * 2 + (1 if mm >= 30 else 0)))
                arr = by_date.setdefault(d_str, [None] * 48)
                arr[slot_i] = round(float(val), 3)
            next_url = data.get("next")
            next_params = None
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Kraken annual history fetch skipped for %s: %s", ckey, err)

    clean_map: dict[str, list[float]] = {}
    for d_str, raw_arr in by_date.items():
        valid = [v for v in raw_arr if v is not None]
        if len(valid) < 24:
            continue
        avg_v = sum(valid) / len(valid)
        clean_map[d_str] = [round(float(v) if v is not None else avg_v, 3) for v in raw_arr]

    if len(clean_map) >= 120:
        agile_cache[ckey] = {"fetched_ts": time.time(), "by_date": clean_map}
        await coordinator.storage.async_save()
    return clean_map


# -----------------------------------------------------------------------------
# 3. STRATIFIED SAMPLING & HEAT PUMP / EV / COUNTERFACTUAL PHYSICS
# -----------------------------------------------------------------------------
def _select_sample_days(
    weather_days: list[dict[str, Any]],
    sample_mode: str,
) -> list[tuple[dict[str, Any], float]]:
    """Return list of (day_record, calendar_weight_days) summing cleanly to ~365 days."""
    if sample_mode == "full":
        return [(d, 1.0) for d in weather_days]

    by_month: dict[int, list[dict[str, Any]]] = {m: [] for m in range(1, 13)}
    for d in weather_days:
        m = int(d.get("month", 1))
        if 1 <= m <= 12:
            by_month[m].append(d)

    samples: list[tuple[dict[str, Any], float]] = []
    for m in range(1, 13):
        m_days = by_month[m]
        if not m_days:
            continue
        ref_year = int(str(m_days[0]["date"])[:4])
        cal_days = calendar.monthrange(ref_year, m)[1]
        wk_days = [d for d in m_days if int(d.get("weekday", 0)) < 5] or m_days
        we_days = [d for d in m_days if int(d.get("weekday", 0)) >= 5] or m_days

        cal_we = round(cal_days * (2.0 / 7.0), 2)
        cal_wk = max(1.0, cal_days - cal_we)

        by_irr = sorted(wk_days, key=lambda x: float(x.get("irr_sum", 0.0)))
        by_temp = sorted(wk_days, key=lambda x: float(x.get("t_mean", 10.0)))
        we_by_irr = sorted(we_days, key=lambda x: float(x.get("irr_sum", 0.0)))

        sunny_wk = by_irr[-1]
        typical_wk = by_irr[len(by_irr) // 2]
        cold_wk = by_temp[0]
        rep_we = we_by_irr[len(we_by_irr) // 2]

        samples.append((sunny_wk, round(cal_wk * 0.25, 3)))
        samples.append((typical_wk, round(cal_wk * 0.50, 3)))
        samples.append((cold_wk, round(cal_wk * 0.25, 3)))
        samples.append((rep_we, round(cal_we, 3)))

    return samples


def _estimate_hp_hourly_kwh(
    temps_24: list[float],
    irr_24: list[float],
    *,
    htc_w_per_k: float,
    solar_gamma: float,
    target_temp_c: float,
    summer_cutoff_c: float,
    max_output_kw: float,
    dhw_setpoint_c: float,
    offpeak_mask_48: list[bool],
    cop_fn: Any = None,
) -> list[float]:
    """Estimate hourly heat pump + DHW electrical demand (kWh/h) from outdoor temps & solar gain."""
    out: list[float] = [0.0] * 24
    t_avg = sum(temps_24) / 24.0

    dhw_hr = 3
    for h in range(24):
        if h * 2 < len(offpeak_mask_48) and offpeak_mask_48[h * 2]:
            dhw_hr = h
            break

    for h in range(24):
        t_out = float(temps_24[h])
        elec_space = 0.0
        if t_avg < summer_cutoff_c and t_out < target_temp_c - 0.5:
            loss_kw = (htc_w_per_k * (target_temp_c - t_out)) / 1000.0
            sol_gain_kw = min(loss_kw * 0.45, (solar_gamma * max(0.0, float(irr_24[h]))) / 1_000_000.0)
            thermal_kw = max(0.0, min(max_output_kw, loss_kw - sol_gain_kw))
            if cop_fn is not None:
                try:
                    cop = float(cop_fn(t_out))
                except Exception:  # noqa: BLE001
                    cop = 2.6 + max(0.0, min(2.5, (t_out + 3.0) * 0.14))
            else:
                cop = max(1.7, min(5.0, 2.45 + 0.135 * t_out))
            elec_space = thermal_kw / max(1.5, cop)

        elec_dhw = 0.0
        if h == dhw_hr:
            dhw_thermal = 6.2 + max(0.0, (dhw_setpoint_c - 45.0) * 0.12)
            dhw_cop = max(1.6, min(3.4, 2.1 + 0.06 * t_out))
            elec_dhw = dhw_thermal / dhw_cop

        out[h] = round(elec_space + elec_dhw, 3)
    return out


def _simulate_basic_timer_day(
    *,
    import_p: list[float],
    export_p: list[float],
    offpeak_mask: list[bool],
    standing_charge_p: float,
    load_48: list[float],
    solar_48: list[float],
    battery_cap_kwh: float,
    floor_kwh: float,
    max_grid_charge_kwh: float,
    max_charge_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    start_soc_kwh: float,
) -> dict[str, Any]:
    """Simple off-peak timer battery run in 2-day periodic steady state (Day 2 measured)."""
    eta_bat_1way = math.sqrt(max(0.5, battery_dc_rte))
    eta_ac_to_dc = inverter_eff * eta_bat_1way
    eta_dc_to_ac = inverter_eff * eta_bat_1way

    # Warm up on Day 1 (steps 0..47), measure Day 2 (steps 48..95) so leftover battery SoC
    # carries over naturally across identical days instead of overbilling refilling from floor!
    soc = max(floor_kwh, min(battery_cap_kwh, start_soc_kwh))
    cost_p = 0.0
    grid_imp_kwh = 0.0
    grid_exp_kwh = 0.0
    chg_kwh = 0.0
    dis_kwh = 0.0

    for step in range(96):
        i = step % 48
        pv = float(solar_48[i])
        ld = float(load_48[i])
        imp_r = float(import_p[i])
        exp_r = float(export_p[i])
        is_op = bool(offpeak_mask[i])
        g_imp = 0.0
        g_exp = 0.0

        if is_op and soc < max_grid_charge_kwh - 0.05:
            req = min(max_charge_kw * 0.5, max(0.0, (max_grid_charge_kwh - soc) / eta_ac_to_dc))
            act = req * eta_ac_to_dc
            soc += act
            g_imp += req
            if step >= 48:
                chg_kwh += act
            if pv > ld:
                sb = min((pv - ld) * eta_bat_1way, max(0.0, battery_cap_kwh - soc))
                soc += sb
                if step >= 48:
                    chg_kwh += sb
                g_exp += max(0.0, (pv - ld) - (sb / eta_bat_1way))
            else:
                g_imp += ld - pv
        else:
            net = pv - ld
            if net >= 0.0:
                sb = min(net * eta_bat_1way, max(0.0, battery_cap_kwh - soc))
                soc += sb
                if step >= 48:
                    chg_kwh += sb
                g_exp += max(0.0, net - (sb / eta_bat_1way))
            else:
                from_bat = min(-net, max(0.0, soc - floor_kwh) * eta_dc_to_ac)
                act_d = from_bat / eta_dc_to_ac
                soc -= act_d
                if step >= 48:
                    dis_kwh += act_d
                g_imp += (-net) - from_bat

        if step >= 48:
            grid_imp_kwh += g_imp
            grid_exp_kwh += g_exp
            cost_p += (g_imp * imp_r) - (g_exp * exp_r)

    net_gbp = (cost_p + standing_charge_p) / 100.0
    efc = (chg_kwh + dis_kwh) / max(1.0, 2.0 * battery_cap_kwh)
    return {
        "net_gbp": net_gbp,
        "grid_imp_kwh": grid_imp_kwh,
        "grid_exp_kwh": grid_exp_kwh,
        "efc": efc,
    }


def _compute_payback_projection(
    *,
    system_cost_gbp: float,
    year1_savings_gbp: float,
    annual_cycles: float,
    annual_dwell_hrs: float,
    inflation_pct: float,
    is_nmc: bool = False,
    solar_fade_pct: float = DEFAULT_ANNUAL_SOLAR_FADE_PCT,
    solar_share: float = 0.25,
    battery_share: float = 0.65,
) -> dict[str, Any]:
    """Build 15-year battery + solar degradation-adjusted cashflow & SoH projection."""
    cal_fade = 0.014 if is_nmc else 0.008
    cyc_fade = 0.00009 if is_nmc else 0.000035
    dwell_factor = 1.0 + min(0.5, (annual_dwell_hrs / 8760.0) * (1.2 if is_nmc else 0.4))
    annual_fade = min(0.045, (cal_fade * dwell_factor) + (annual_cycles * cyc_fade))

    pv_fade = max(0.0, min(0.03, float(solar_fade_pct) / 100.0))
    s_share = max(0.0, min(1.0, float(solar_share)))
    b_share = max(0.0, min(1.0 - s_share, float(battery_share)))
    t_share = max(0.0, 1.0 - s_share - b_share)  # EV / pure tariff shift (non-degrading)

    infl = max(0.0, min(0.15, float(inflation_pct) / 100.0))
    years: list[dict[str, Any]] = []
    cum = -max(0.0, float(system_cost_gbp))
    payback_year: float | None = None

    for y in range(1, 16):
        batt_soh = max(0.65, 1.0 - annual_fade * (y - 0.5))
        pv_soh = max(0.70, 1.0 - pv_fade * (y - 0.5))
        cap_eff = t_share + (s_share * pv_soh) + (b_share * batt_soh)
        sav_y = year1_savings_gbp * cap_eff * ((1.0 + infl) ** (y - 1))
        prev_cum = cum
        cum += sav_y
        if payback_year is None and system_cost_gbp > 0.0 and cum >= 0.0 and sav_y > 0.0:
            frac = (-prev_cum) / sav_y
            payback_year = round((y - 1) + frac, 1)
        years.append(
            {
                "year": y,
                "savings_gbp": round(sav_y, 0),
                "cumulative_gbp": round(cum, 0),
                "soh_pct": round(max(65.0, (1.0 - annual_fade * y) * 100.0), 1),
                "pv_soh_pct": round(max(70.0, (1.0 - pv_fade * y) * 100.0), 1),
            }
        )

    year10_soh = years[9]["soh_pct"] if len(years) >= 10 else 90.0
    year15_pv_soh = years[-1]["pv_soh_pct"] if years else 92.5
    return {
        "system_cost_gbp": round(max(0.0, float(system_cost_gbp)), 0),
        "inflation_pct": round(float(inflation_pct), 1),
        "annual_fade_pct": round(annual_fade * 100.0, 2),
        "solar_fade_pct": round(pv_fade * 100.0, 2),
        "payback_years": payback_year,
        "year10_soh_pct": year10_soh,
        "year15_pv_soh_pct": year15_pv_soh,
        "year15_net_gbp": round(cum, 0),
        "series": years,
    }


def _resolve_day_rates_spec(
    base_spec: dict[str, Any],
    day_str: str,
    agile_imp_map: dict[str, list[float]] | None,
    agile_exp_map: dict[str, list[float]] | None,
) -> dict[str, Any]:
    imp_48 = (agile_imp_map or {}).get(day_str) or base_spec["import_p"][:48]
    exp_48 = (agile_exp_map or {}).get(day_str) or base_spec["export_p"][:48]
    imp_48 = list(imp_48[:48])
    exp_48 = list(exp_48[:48])
    if len(imp_48) < 48:
        imp_48 = (imp_48 + base_spec["import_p"][:48])[:48]
    if len(exp_48) < 48:
        exp_48 = (exp_48 + base_spec["export_p"][:48])[:48]
    return {
        **base_spec,
        "import_p": imp_48 + imp_48,
        "export_p": exp_48 + exp_48,
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
    }


def _compute_annual_reality_haircut_pct(
    coordinator: GridIQCoordinator,
    requested_pct: float | None,
) -> float:
    if requested_pct is not None:
        return round(max(0.0, min(25.0, float(requested_pct))), 1)
    return float(DEFAULT_ANNUAL_REALITY_HAIRCUT_PCT)


def _run_annual_eval_sync(
    *,
    sample_days: list[tuple[dict[str, Any], float]],
    base_rates_spec: dict[str, Any],
    agile_imp_map: dict[str, list[float]] | None,
    agile_exp_map: dict[str, list[float]] | None,
    eval_base_load_fn: Any,
    hp_cfg: dict[str, Any] | None,
    pv_kwp: float,
    solar_scale: float,
    sky_lookup: dict[str, Any],
    lat: float,
    lon: float,
    weekly_ev_kwh: float,
    battery_cap_kwh: float,
    floor_pct: float,
    max_grid_soc: float,
    max_charge_kw: float,
    max_export_kw: float,
    inverter_eff: float,
    battery_dc_rte: float,
    arbitrage_margin_pct: float,
    wear_cost_p: float,
    offpeak_mode_key: str,
    peak_arbitrage_enabled: bool,
    high_soc_dwell_penalty_p: float,
    charge_grid_6x7: list[list[float]] | None,
    discharge_grid_6x7: list[list[float]] | None,
    thermal_model: dict[str, Any],
    progress_cb: Any = None,
    seasonal_tactical_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Core pure-Python 12-month weighted counterfactual runner (executor-safe)."""
    eff_ac_to_ac = round((inverter_eff * inverter_eff) * battery_dc_rte, 4)
    ev_daily_kwh = max(0.0, float(weekly_ev_kwh)) / 7.0
    offpeak_mask_48 = list(base_rates_spec["offpeak_mask"][:48])

    ev_op_slots = [i for i in range(48) if offpeak_mask_48[i]]
    if not ev_op_slots:
        ev_op_slots = [0, 1, 2, 3, 4, 5, 6, 7]

    months: dict[int, dict[str, float]] = {
        m: {
            "weight": 0.0,
            "no_sys_gbp": 0.0,
            "pv_only_gbp": 0.0,
            "basic_gbp": 0.0,
            "gridiq_gbp": 0.0,
            "solar_kwh": 0.0,
            "load_kwh": 0.0,
            "hp_kwh": 0.0,
            "ev_kwh": 0.0,
            "import_kwh": 0.0,
            "export_kwh": 0.0,
            "direct_pv_kwh": 0.0,
            "cycles": 0.0,
            "dwell_hrs": 0.0,
            "ev_smart_save_gbp": 0.0,
            "pv_self_save_gbp": 0.0,
            "offpeak_shift_save_gbp": 0.0,
            "arb_export_save_gbp": 0.0,
        }
        for m in range(1, 13)
    }

    terr_cost_sum = [[0.0] * 24 for _ in range(12)]
    terr_surp_sum = [[0.0] * 24 for _ in range(12)]
    terr_soc_sum = [[0.0] * 24 for _ in range(12)]
    terr_w_sum = [0.0] * 12

    n_total = len(sample_days)
    for s_idx, (day_rec, weight) in enumerate(sample_days):
        d_str = str(day_rec["date"])
        d_obj = datetime.date.fromisoformat(d_str)
        m = d_obj.month
        d_type = "weekend" if d_obj.weekday() >= 5 else "weekday"
        temps_24 = day_rec["temps"]
        irr_24 = day_rec["irr_wm2"]

        d_floor_pct = floor_pct
        d_max_grid_soc = max_grid_soc
        d_op_mode = offpeak_mode_key
        d_peak_arb = peak_arbitrage_enabled
        d_arb_margin = arbitrage_margin_pct
        if seasonal_tactical_map:
            season_name = (
                "Winter" if m in (12, 1, 2)
                else ("Spring" if m in (3, 4, 5) else ("Summer" if m in (6, 7, 8) else "Autumn"))
            )
            stac = seasonal_tactical_map.get(season_name)
            if stac:
                d_floor_pct = float(stac.get("min_target_soc", floor_pct))
                d_max_grid_soc = float(stac.get("max_grid_charge_soc", max_grid_soc))
                d_op_mode = resolve_offpeak_charge_mode(stac)
                d_peak_arb = bool(stac.get("peak_arbitrage_topup", peak_arbitrage_enabled))
                d_arb_margin = float(stac.get("arbitrage_margin", arbitrage_margin_pct))

        d_floor_kwh = (d_floor_pct / 100.0) * battery_cap_kwh
        d_max_grid_kwh = (max(d_floor_pct + 5.0, min(100.0, d_max_grid_soc)) / 100.0) * battery_cap_kwh

        rates_spec = _resolve_day_rates_spec(base_rates_spec, d_str, agile_imp_map, agile_exp_map)
        imp_48 = rates_spec["import_p"][:48]
        exp_48 = rates_spec["export_p"][:48]
        op_48 = rates_spec["offpeak_mask"][:48]
        standing_p = float(rates_spec["standing_charge_p"])

        pv_24: list[float] = []
        for h in range(24):
            raw_pv = max(0.0, (float(irr_24[h]) / 1000.0) * pv_kwp * 0.86 * solar_scale)
            pv_24.append(_apply_sky_transmittance(d_obj, h, raw_pv, sky_lookup, lat, lon))

        res_24 = [max(0.05, float(eval_base_load_fn(d_type, h, float(temps_24[h])))) for h in range(24)]

        if hp_cfg is not None:
            hp_24 = _estimate_hp_hourly_kwh(
                temps_24,
                irr_24,
                htc_w_per_k=float(hp_cfg["htc"]),
                solar_gamma=float(hp_cfg["gamma"]),
                target_temp_c=float(hp_cfg["target_temp_c"]),
                summer_cutoff_c=float(hp_cfg["summer_cutoff_c"]),
                max_output_kw=float(hp_cfg["max_output_kw"]),
                dhw_setpoint_c=float(hp_cfg["dhw_setpoint_c"]),
                offpeak_mask_48=op_48,
                cop_fn=hp_cfg.get("cop_fn"),
            )
        else:
            hp_24 = [0.0] * 24

        ev_48_smart = [0.0] * 48
        ev_slot_smart = ev_daily_kwh / max(1, len(ev_op_slots))
        for si in ev_op_slots:
            ev_48_smart[si] = ev_slot_smart

        solar_48 = [pv_24[i // 2] / 2.0 for i in range(48)]
        load_48 = [(res_24[i // 2] + hp_24[i // 2]) / 2.0 + ev_48_smart[i] for i in range(48)]
        load_no_ev_48 = [(res_24[i // 2] + hp_24[i // 2]) / 2.0 for i in range(48)]

        avg_imp_p = sum(imp_48) / 48.0
        peak_vals = [imp_48[i] for i in range(48) if not op_48[i]]
        basic_ev_rate_p = (sum(peak_vals) / len(peak_vals)) if peak_vals else avg_imp_p
        no_sys_energy_p = sum(load_no_ev_48[i] * imp_48[i] for i in range(48)) + (ev_daily_kwh * basic_ev_rate_p)
        no_sys_gbp = (no_sys_energy_p + standing_p) / 100.0
        ev_smart_save_gbp = max(0.0, (ev_daily_kwh * basic_ev_rate_p - sum(ev_48_smart[i] * imp_48[i] for i in range(48))) / 100.0)

        pv_only_energy_p = 0.0
        direct_pv_kwh = 0.0
        for i in range(48):
            d_use = min(load_48[i], solar_48[i])
            direct_pv_kwh += d_use
            imp_i = max(0.0, load_48[i] - solar_48[i])
            exp_i = max(0.0, solar_48[i] - load_48[i])
            pv_only_energy_p += (imp_i * imp_48[i]) - (exp_i * exp_48[i])
        pv_only_gbp = (pv_only_energy_p + standing_p) / 100.0
        pv_self_save_gbp = max(0.0, no_sys_gbp - pv_only_gbp - ev_smart_save_gbp)

        basic_res = _simulate_basic_timer_day(
            import_p=imp_48,
            export_p=exp_48,
            offpeak_mask=op_48,
            standing_charge_p=standing_p,
            load_48=load_48,
            solar_48=solar_48,
            battery_cap_kwh=battery_cap_kwh,
            floor_kwh=d_floor_kwh,
            max_grid_charge_kwh=d_max_grid_kwh,
            max_charge_kw=max_charge_kw,
            inverter_eff=inverter_eff,
            battery_dc_rte=battery_dc_rte,
            start_soc_kwh=d_floor_kwh,
        )

        start_dt = datetime.datetime(d_obj.year, d_obj.month, d_obj.day, 0, 0, 0)
        out_96 = [float(temps_24[(i % 48) // 2]) for i in range(96)]
        batt_temp_96 = project_battery_temp_horizon(
            max(0.0, float(temps_24[0]) + 4.0), out_96, thermal_model, is_measured=True
        )
        dp_res = _solve_single_pairing_dp(
            rates_spec,
            start_sim_dt=start_dt,
            midnight_start_kwh=d_floor_kwh,
            live_start_kwh=d_floor_kwh,
            battery_capacity_kwh=battery_cap_kwh,
            floor_kwh=d_floor_kwh,
            max_grid_charge_kwh=d_max_grid_kwh,
            max_charge_rate_kw=max_charge_kw,
            max_export_rate_kw=max_export_kw,
            efficiency_loss=eff_ac_to_ac,
            arbitrage_margin_pct=d_arb_margin,
            wear_cost_p=wear_cost_p,
            gentle_offpeak_enabled=(d_op_mode == "gentle"),
            offpeak_hold_hours=DEFAULT_OFFPEAK_HOLD_HOURS,
            peak_arbitrage_enabled=d_peak_arb,
            weekly_balance_needed=(d_obj.weekday() == 6),
            load_horizon=load_48 + load_48,
            solar_horizon=solar_48 + solar_48,
            free_session_horizon=[False] * 96,
            free_overlap_hrs_horizon=[0.0] * 96,
            free_cap_import_kwh_horizon=[0.0] * 96,
            intelligent_slot_horizon=[False] * 96,
            t_now=0,
            t_now_rem_hrs=0.5,
            is_active_pairing=True,
            actual_spend_today_gbp=0.0,
            actual_rebate_today_gbp=0.0,
            actual_slots=[],
            charge_grid_6x7=charge_grid_6x7,
            discharge_grid_6x7=discharge_grid_6x7,
            batt_temp_horizon=batt_temp_96,
            inverter_eff=inverter_eff,
            battery_dc_rte=battery_dc_rte,
            high_soc_dwell_penalty_p=high_soc_dwell_penalty_p,
            offpeak_charge_mode=d_op_mode,
        )

        plan_48 = list(dp_res.get("plan") or [])
        gridiq_gbp = float(dp_res.get("today_net_gbp", basic_res["net_gbp"]))
        # Energy-conserving normalization: credit any positive Day-1 carryover above d_floor_kwh
        # at the DP terminal value so sunny days carrying SoC into Day 2 are accounted fairly.
        end_day1_kwh = (float(dp_res.get("end_of_day_soc_pct", d_floor_pct)) / 100.0) * battery_cap_kwh
        delta_soc_kwh = end_day1_kwh - d_floor_kwh
        if abs(delta_soc_kwh) > 0.05:
            op_rates_d = [imp_48[k] for k in range(48) if op_48[k]]
            cheap_ref_p = min(op_rates_d) if op_rates_d else min(imp_48)
            eta_dc_ac = inverter_eff * math.sqrt(max(0.5, battery_dc_rte))
            term_val_p = max(0.0, (max(0.0, cheap_ref_p) * eta_dc_ac) - wear_cost_p)
            gridiq_gbp -= (delta_soc_kwh * term_val_p) / 100.0
        soc_48 = [float(r.get("soc", 20.0)) for r in plan_48[:48]]
        day_efc = sum(abs(soc_48[i] - soc_48[i - 1]) for i in range(1, len(soc_48))) / 200.0 if len(soc_48) > 1 else 0.0
        day_dwell = sum(0.5 for s in soc_48 if s >= 90.0)
        day_imp = 0.0
        day_exp = 0.0
        day_pv_consumed = 0.0
        for i, row in enumerate(plan_48[:48]):
            st = row.get("state")
            kw = float(row.get("kw", 0.0))
            soc_pct_i = float(row.get("soc", 0.0))
            pv_i = float(solar_48[i])
            ld_i = float(load_48[i])

            # Direct PV served to load + excess PV stored into remaining battery headroom
            # (keeps grid-to-grid Agile arbitrage exports separate from solar self-consumption!)
            pv_direct_i = min(pv_i, ld_i)
            pv_excess_i = max(0.0, pv_i - ld_i)
            if pv_excess_i > 0.0:
                if st == "📤" or soc_pct_i >= 99.0:
                    pv_to_batt_i = 0.0
                else:
                    headroom_kwh = max(0.0, battery_cap_kwh * (1.0 - soc_pct_i / 100.0))
                    if st == "📥":
                        # Reserve headroom taken by scheduled AC grid charging in this half-hour
                        headroom_kwh = max(0.0, headroom_kwh - (kw * 0.5 * inverter_eff))
                    pv_to_batt_i = min(pv_excess_i, headroom_kwh)
            else:
                pv_to_batt_i = 0.0
            day_pv_consumed += pv_direct_i + pv_to_batt_i

            if st == "📤":
                day_exp += kw * 0.5
            elif st == "📥":
                day_imp += kw * 0.5
            elif pv_i > ld_i and soc_pct_i >= 99.0:
                day_exp += pv_i - ld_i
            elif ld_i > pv_i and soc_pct_i <= d_floor_pct + 1.0:
                day_imp += ld_i - pv_i

        offpeak_shift_save = max(0.0, pv_only_gbp - basic_res["net_gbp"])
        arb_export_save = max(0.0, basic_res["net_gbp"] - gridiq_gbp)

        mb = months[m]
        mb["weight"] += weight
        mb["no_sys_gbp"] += no_sys_gbp * weight
        mb["pv_only_gbp"] += pv_only_gbp * weight
        mb["basic_gbp"] += basic_res["net_gbp"] * weight
        mb["gridiq_gbp"] += gridiq_gbp * weight
        mb["solar_kwh"] += sum(pv_24) * weight
        mb["load_kwh"] += sum(load_48) * weight
        mb["hp_kwh"] += sum(hp_24) * weight
        mb["ev_kwh"] += ev_daily_kwh * weight
        mb["import_kwh"] += day_imp * weight
        mb["export_kwh"] += day_exp * weight
        mb["direct_pv_kwh"] += day_pv_consumed * weight
        mb["cycles"] += day_efc * weight
        mb["dwell_hrs"] += day_dwell * weight
        mb["ev_smart_save_gbp"] += ev_smart_save_gbp * weight
        mb["pv_self_save_gbp"] += pv_self_save_gbp * weight
        mb["offpeak_shift_save_gbp"] += offpeak_shift_save * weight
        mb["arb_export_save_gbp"] += arb_export_save * weight

        mi = m - 1
        terr_w_sum[mi] += weight
        for h in range(24):
            c0 = float(plan_48[h * 2].get("cost", 0.0)) if h * 2 < len(plan_48) else 0.0
            c1 = float(plan_48[h * 2 + 1].get("cost", 0.0)) if h * 2 + 1 < len(plan_48) else 0.0
            s0 = float(plan_48[h * 2].get("soc", 20.0)) if h * 2 < len(plan_48) else 20.0
            s1 = float(plan_48[h * 2 + 1].get("soc", 20.0)) if h * 2 + 1 < len(plan_48) else 20.0
            surp = pv_24[h] - (res_24[h] + hp_24[h])
            terr_cost_sum[mi][h] += (c0 + c1) * weight
            terr_surp_sum[mi][h] += surp * weight
            terr_soc_sum[mi][h] += (0.5 * (s0 + s1)) * weight

        if progress_cb is not None:
            progress_cb(s_idx + 1, n_total, _MONTH_SHORT[m - 1])

    monthly_rows: list[dict[str, Any]] = []
    tot_no_sys = tot_pv_only = tot_basic = tot_gridiq = 0.0
    tot_solar = tot_load = tot_hp = tot_ev = tot_imp = tot_exp = tot_direct_pv = 0.0
    tot_cyc = tot_dwell = 0.0
    vs_ev = vs_pv = vs_shift = vs_arb = 0.0

    for m in range(1, 13):
        mb = months[m]
        tot_no_sys += mb["no_sys_gbp"]
        tot_pv_only += mb["pv_only_gbp"]
        tot_basic += mb["basic_gbp"]
        tot_gridiq += mb["gridiq_gbp"]
        tot_solar += mb["solar_kwh"]
        tot_load += mb["load_kwh"]
        tot_hp += mb["hp_kwh"]
        tot_ev += mb["ev_kwh"]
        tot_imp += mb["import_kwh"]
        tot_exp += mb["export_kwh"]
        tot_direct_pv += mb["direct_pv_kwh"]
        tot_cyc += mb["cycles"]
        tot_dwell += mb["dwell_hrs"]
        vs_ev += mb["ev_smart_save_gbp"]
        vs_pv += mb["pv_self_save_gbp"]
        vs_shift += mb["offpeak_shift_save_gbp"]
        vs_arb += mb["arb_export_save_gbp"]

        monthly_rows.append(
            {
                "month": m,
                "label": _MONTH_SHORT[m - 1],
                "days": round(mb["weight"], 1),
                "no_sys_gbp": round(mb["no_sys_gbp"], 2),
                "pv_only_gbp": round(mb["pv_only_gbp"], 2),
                "basic_gbp": round(mb["basic_gbp"], 2),
                "gridiq_gbp": round(mb["gridiq_gbp"], 2),
                "solar_kwh": round(mb["solar_kwh"], 0),
                "load_kwh": round(mb["load_kwh"], 0),
                "hp_kwh": round(mb["hp_kwh"], 0),
                "ev_kwh": round(mb["ev_kwh"], 0),
                "import_kwh": round(mb["import_kwh"], 0),
                "export_kwh": round(mb["export_kwh"], 0),
            }
        )

    terr_cost = [[round(terr_cost_sum[mi][h] / max(1e-6, terr_w_sum[mi]), 3) for h in range(24)] for mi in range(12)]
    terr_surp = [[round(terr_surp_sum[mi][h] / max(1e-6, terr_w_sum[mi]), 2) for h in range(24)] for mi in range(12)]
    terr_soc = [[round(terr_soc_sum[mi][h] / max(1e-6, terr_w_sum[mi]), 1) for h in range(24)] for mi in range(12)]

    total_savings = tot_no_sys - tot_gridiq
    gridiq_bonus = tot_basic - tot_gridiq
    pv_self_cons_pct = round(max(0.0, min(100.0, (tot_direct_pv / max(1.0, tot_solar)) * 100.0)), 1) if tot_solar > 1.0 else 0.0
    self_suff_pct = round(max(0.0, min(100.0, (tot_direct_pv / max(1.0, tot_load)) * 100.0)), 1) if tot_load > 1.0 else 0.0

    return {
        "annual": {
            "no_sys_gbp": round(tot_no_sys, 2),
            "pv_only_gbp": round(tot_pv_only, 2),
            "basic_gbp": round(tot_basic, 2),
            "gridiq_gbp": round(tot_gridiq, 2),
            "savings_vs_no_sys_gbp": round(total_savings, 2),
            "gridiq_bonus_vs_basic_gbp": round(gridiq_bonus, 2),
            "solar_kwh": round(tot_solar, 0),
            "load_kwh": round(tot_load, 0),
            "hp_kwh": round(tot_hp, 0),
            "ev_kwh": round(tot_ev, 0),
            "import_kwh": round(tot_imp, 0),
            "export_kwh": round(tot_exp, 0),
            "cycles_yr": round(tot_cyc, 1),
            "dwell_hrs_yr": round(tot_dwell, 0),
            "self_sufficiency_pct": self_suff_pct,
            "solar_self_consumption_pct": pv_self_cons_pct,
        },
        "value_streams": {
            "solar_self_consumption_gbp": round(vs_pv, 0),
            "offpeak_shift_gbp": round(vs_shift, 0),
            "ev_smart_charging_gbp": round(vs_ev, 0),
            "peak_export_arbitrage_gbp": round(vs_arb, 0),
        },
        "monthly": monthly_rows,
        "terrain_3d": {
            "months": list(_MONTH_SHORT),
            "cost_grid": terr_cost,
            "surplus_grid": terr_surp,
            "soc_grid": terr_soc,
        },
    }


def _build_hp_cfg(coordinator: GridIQCoordinator, include_hp: bool) -> dict[str, Any] | None:
    if not include_hp:
        return None
    store = coordinator.storage.data
    controls = coordinator.controls
    hp_model_name = str(controls.get("heatpump_model") or DEFAULT_HEATPUMP_MODEL)
    hp_prof = get_heatpump_profile(hp_model_name)
    cop_fn = getattr(hp_prof, "cop_at_temp", None) or getattr(hp_prof, "estimate_cop", None)
    return {
        "htc": float(store.get("home_htc", DEFAULT_DESIGN_HTC)),
        "gamma": float(store.get("solar_gain_gamma", store.get("solar_gain_coeff", 330.0))),
        "target_temp_c": float(controls.get("target_temp_day", DEFAULT_TARGET_TEMP_DAY)),
        "summer_cutoff_c": float(controls.get("hp_summer_cutoff", DEFAULT_SUMMER_CUTOFF)),
        "max_output_kw": float(controls.get("hp_max_output", getattr(hp_prof, "max_output_kw", 7.0))),
        "dhw_setpoint_c": float(controls.get("dhw_setpoint", DEFAULT_DHW_SETPOINT)),
        "cop_fn": cop_fn if callable(cop_fn) else None,
    }


def _build_base_rates_spec_for_pairing(
    coordinator: GridIQCoordinator,
    pairing_id: str,
    active_pid: str,
) -> dict[str, Any]:
    region = str(coordinator.config.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
    en_agile_fc = bool(coordinator.config.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST))
    start_dt = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    r = resolve_pairing_rates(
        coordinator,
        pairing_id,
        start_dt,
        region=region,
        enable_agile_forecast=en_agile_fc,
        is_active_pairing=(pairing_id == active_pid),
        num_slots=96,
    )
    return {
        "pairing_id": r.pairing_id,
        "label": r.label,
        "short_label": r.short_label,
        "supplier": r.supplier,
        "region": r.region,
        "import_p": list(r.import_p),
        "export_p": list(r.export_p),
        "standing_charge_p": float(r.standing_charge_p),
        "offpeak_mask": list(r.offpeak_mask),
        "confirmed_import_mask": [True] * 96,
        "confirmed_export_mask": [True] * 96,
        "import_source": r.import_source,
        "export_source": r.export_source,
        "import_is_dynamic": bool(r.import_is_dynamic),
        "export_is_dynamic": bool(r.export_is_dynamic),
        "supports_smart_slots": bool(r.supports_smart_slots),
        "forecast_slots_count": int(r.forecast_slots_count),
    }


# -----------------------------------------------------------------------------
# 4. PUBLIC ASYNC ENTRYPOINTS (ANNUAL ROI, PLAYBOOK, TOURNAMENT, SAVED RUNS)
# -----------------------------------------------------------------------------
async def async_run_annual_simulation(
    coordinator: GridIQCoordinator,
    options: dict[str, Any] | None = None,
    *,
    force_refresh_cache: bool = False,
) -> dict[str, Any]:
    """Run 12-Month Annual What-If & ROI Simulation completely stateless in executor."""
    opts = dict(options or {})
    sample_mode = "full" if str(opts.get("sample_mode") or "fast").lower() == "full" else "fast"
    weekly_ev_kwh = max(0.0, min(400.0, float(opts.get("weekly_ev_kwh", DEFAULT_ANNUAL_EV_WEEKLY_KWH))))
    include_hp = bool(opts.get("include_heat_pump", coordinator.heat_pump_enabled))
    system_cost_gbp = max(0.0, min(150000.0, float(opts.get("system_cost_gbp", DEFAULT_ANNUAL_SYSTEM_COST_GBP))))
    inflation_pct = max(0.0, min(15.0, float(opts.get("inflation_pct", DEFAULT_ANNUAL_ELECTRICITY_INFLATION_PCT))))
    solar_fade_pct = max(0.0, min(2.0, float(opts.get("solar_fade_pct", DEFAULT_ANNUAL_SOLAR_FADE_PCT))))
    haircut_pct = _compute_annual_reality_haircut_pct(coordinator, opts.get("reality_haircut_pct"))

    _set_progress(
        coordinator, running=True, pct=3, done=0, total=48 if sample_mode == "fast" else 365,
        stage="Fetching 12-month weather archive…", task="annual",
    )

    try:
        weather_days, weather_source = await _async_get_annual_weather(
            coordinator, force_refresh=force_refresh_cache
        )
        defaults = get_what_if_defaults(coordinator)["values"]
        wi_ovr = dict(opts.get("overrides") or {})
        merged = {**defaults, **wi_ovr}

        active_pid, _ = _resolve_active_and_compare_pairings(coordinator)
        pid = str(merged.get("tariff_pairing_id") or active_pid)
        base_rates_spec = _build_base_rates_spec_for_pairing(coordinator, pid, active_pid)
        region = str(coordinator.config.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)

        _set_progress(
            coordinator, running=True, pct=8, done=0, total=48 if sample_mode == "fast" else 365,
            stage="Matching historical tariff rates…", task="annual",
        )
        imp_code, exp_code = _extract_product_codes_for_pairing(pid)
        start_d = datetime.date.fromisoformat(str(weather_days[0]["date"]))
        end_d = datetime.date.fromisoformat(str(weather_days[-1]["date"]))
        agile_imp_map = None
        agile_exp_map = None
        tariff_src = "fixed_tou_profile"
        if base_rates_spec["import_is_dynamic"] and imp_code:
            agile_imp_map = await _async_fetch_kraken_year_rates(coordinator, imp_code, region, start_d, end_d)
            if agile_imp_map:
                tariff_src = "kraken_agile_history"
        if base_rates_spec["export_is_dynamic"] and exp_code:
            agile_exp_map = await _async_fetch_kraken_year_rates(coordinator, exp_code, region, start_d, end_d)
            if agile_exp_map:
                tariff_src = "kraken_agile_history"

        sample_days = _select_sample_days(weather_days, sample_mode)
        total_steps = max(1, len(sample_days))
        _set_progress(
            coordinator, running=True, pct=12, done=0, total=total_steps,
            stage=f"Simulating {total_steps} {'sample ' if sample_mode == 'fast' else ''}days…", task="annual",
        )

        lat, lon = _get_location_lat_lon(coordinator)
        pv_kwp, pv_src = _estimate_effective_pv_kwp(coordinator, weather_days)
        solar_scale = max(0.0, min(2.0, float(merged.get("solar_scale_pct", 100.0)) / 100.0))
        sky_lookup = _build_sky_transmittance_lookup(coordinator)
        load_model = compute_load_model(coordinator)
        eval_base_load_fn = load_model["_eval_base_plus_thermal"]
        hp_cfg = _build_hp_cfg(coordinator, include_hp)

        live_cap_kwh, live_inv_eff, live_dc_rte = get_effective_split_efficiencies(coordinator)
        batt_cap_kwh = max(5.0, min(250.0, float(merged.get("battery_capacity", live_cap_kwh))))
        max_chg_kw = max(0.5, min(50.0, float(merged.get("max_charge_rate", 20.0))))
        max_exp_kw = max(0.0, min(50.0, float(merged.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))))
        inv_eff = max(0.75, min(1.0, float(merged.get("inverter_efficiency", live_inv_eff))))
        dc_rte = max(0.50, min(1.0, float(merged.get("round_trip_efficiency", live_dc_rte))))
        wear_raw = float(merged.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
        wear_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw

        charge_grid, discharge_grid, _, _, _, _ = build_effective_rate_grid(coordinator)
        if not bool(merged.get("apply_learned_battery", False)):
            charge_grid = None
            discharge_grid = None
        bl_state = coordinator.storage.data.get("battery_learning", {})
        thermal_model = dict(bl_state.get("thermal_model") or {}) if isinstance(bl_state, dict) else {}

        def _prog(done_i: int, tot_i: int, m_lbl: str) -> None:
            pct_now = min(98, max(12, int(round(12 + (done_i / max(1, tot_i)) * 86))))
            _set_progress(
                coordinator, running=True, pct=pct_now, done=done_i, total=tot_i,
                stage=f"{m_lbl} · {done_i}/{tot_i} days", task="annual",
            )

        res = await coordinator.hass.async_add_executor_job(
            lambda: _run_annual_eval_sync(
                sample_days=sample_days,
                base_rates_spec=base_rates_spec,
                agile_imp_map=agile_imp_map,
                agile_exp_map=agile_exp_map,
                eval_base_load_fn=eval_base_load_fn,
                hp_cfg=hp_cfg,
                pv_kwp=pv_kwp,
                solar_scale=solar_scale,
                sky_lookup=sky_lookup,
                lat=lat,
                lon=lon,
                weekly_ev_kwh=weekly_ev_kwh,
                battery_cap_kwh=batt_cap_kwh,
                floor_pct=float(merged.get("min_target_soc", 20.0)),
                max_grid_soc=float(merged.get("max_grid_charge_soc", 95.0)),
                max_charge_kw=max_chg_kw,
                max_export_kw=max_exp_kw,
                inverter_eff=inv_eff,
                battery_dc_rte=dc_rte,
                arbitrage_margin_pct=float(merged.get("arbitrage_margin", 10.0)),
                wear_cost_p=wear_p,
                offpeak_mode_key=resolve_offpeak_charge_mode(merged),
                peak_arbitrage_enabled=bool(merged.get("peak_arbitrage_topup", False)),
                high_soc_dwell_penalty_p=float(merged.get("high_soc_dwell_penalty", DEFAULT_HIGH_SOC_DWELL_PENALTY_P)),
                charge_grid_6x7=charge_grid,
                discharge_grid_6x7=discharge_grid,
                thermal_model=thermal_model,
                progress_cb=_prog,
            )
        )

        ann = res["annual"]
        ideal_sav = float(ann["savings_vs_no_sys_gbp"])
        ideal_bonus = float(ann["gridiq_bonus_vs_basic_gbp"])
        haircut_frac = haircut_pct / 100.0
        realistic_sav = round(ideal_sav - (max(0.0, ideal_bonus) * haircut_frac * 2.0), 0)
        realistic_sav = round(max(0.0, min(ideal_sav, realistic_sav)), 0)
        realistic_bill = round(float(ann["no_sys_gbp"]) - realistic_sav, 0)

        is_nmc = float(merged.get("high_soc_dwell_penalty", 0.0)) >= 0.18
        vs = res.get("value_streams") or {}
        vs_pv_val = max(0.0, float(vs.get("solar_self_consumption_gbp", 0.0)))
        vs_batt_val = max(0.0, float(vs.get("offpeak_shift_gbp", 0.0))) + max(0.0, float(vs.get("peak_export_arbitrage_gbp", 0.0)))
        vs_ev_val = max(0.0, float(vs.get("ev_smart_charging_gbp", 0.0)))
        vs_tot = vs_pv_val + vs_batt_val + vs_ev_val
        sol_share = (vs_pv_val / vs_tot) if vs_tot > 1.0 else (0.25 if pv_kwp > 0.1 else 0.0)
        batt_share = (vs_batt_val / vs_tot) if vs_tot > 1.0 else 0.65
        payback = _compute_payback_projection(
            system_cost_gbp=system_cost_gbp,
            year1_savings_gbp=max(0.0, ideal_sav),
            annual_cycles=float(ann["cycles_yr"]),
            annual_dwell_hrs=float(ann["dwell_hrs_yr"]),
            inflation_pct=inflation_pct,
            is_nmc=is_nmc,
            solar_fade_pct=solar_fade_pct,
            solar_share=sol_share,
            battery_share=batt_share,
        )

        sav_txt = f"saves ~£{ideal_sav:,.0f}/yr vs. no solar/battery" if ideal_sav >= 0 else f"£{abs(ideal_sav):,.0f}/yr above no-system baseline"
        pb_txt = f" · est. payback {payback['payback_years']:.1f} yrs" if payback["payback_years"] is not None else ""
        brain_headline = (
            f"Projected annual net bill is {_fmt_gbp_plain(ann['gridiq_gbp'])} — "
            f"{sav_txt} (including ~£{max(0.0, ideal_bonus):,.0f}/yr extra from GridIQ vs. a standard off-peak timer){pb_txt}."
        )
        src_txt = "Open-Meteo archive" if weather_source == "open_meteo_archive" else "seasonal fallback"
        tar_txt = "matched Kraken Agile history" if tariff_src == "kraken_agile_history" else "current tariff shape"
        brain_subline = (
            f"{base_rates_spec['label']} · {batt_cap_kwh:.0f} kWh · {pv_kwp:.1f} kWp ({pv_src.replace('_', ' ')}) · "
            f"{len(sample_days)} {'sample ' if sample_mode == 'fast' else ''}days · {src_txt} · {tar_txt} · "
            f"Realistic band: £{realistic_sav:,.0f}–£{ideal_sav:,.0f}/yr saved."
        )

        payload = {
            "sample_mode": sample_mode,
            "days_simulated": len(sample_days),
            "tariff_pairing_id": pid,
            "tariff_label": base_rates_spec["label"],
            "battery_cap_kwh": round(batt_cap_kwh, 1),
            "max_export_kw": round(max_exp_kw, 1),
            "pv_kwp": pv_kwp,
            "weekly_ev_kwh": round(weekly_ev_kwh, 1),
            "include_heat_pump": include_hp,
            "weather_source": weather_source,
            "tariff_source": tariff_src,
            "reality_band": {
                "haircut_pct": haircut_pct,
                "ideal_savings_gbp": round(ideal_sav, 0),
                "realistic_savings_gbp": realistic_sav,
                "ideal_bill_gbp": round(float(ann["gridiq_gbp"]), 0),
                "realistic_bill_gbp": realistic_bill,
            },
            "payback": payback,
            "brain_headline": brain_headline,
            "brain_subline": brain_subline,
            "generated_at": dt_util.now().strftime("%Y-%m-%d %H:%M"),
            **res,
        }

        coordinator.storage.data["last_annual_simulation"] = payload
        await coordinator.storage.async_save()
        return payload
    finally:
        _set_progress(
            coordinator, running=False, pct=100, done=0, total=1, stage="Complete", task="annual"
        )


async def async_run_seasonal_playbook(
    coordinator: GridIQCoordinator,
    *,
    appetite_pct: float | None = None,
    weekly_ev_kwh: float = DEFAULT_ANNUAL_EV_WEEKLY_KWH,
    include_hp: bool | None = None,
) -> dict[str, Any]:
    """Run beta.15's 2-stage open-loop P10 optimizer on 4 seasonal anchor days (Winter/Spring/Summer/Autumn)."""
    _set_progress(coordinator, running=True, pct=4, done=0, total=4, stage="Preparing 4 seasonal anchors…", task="playbook")
    try:
        weather_days, weather_source = await _async_get_annual_weather(coordinator)
        appetite = max(
            0.0,
            min(
                100.0,
                float(appetite_pct if appetite_pct is not None else coordinator.controls.get("strategy_appetite_pct", DEFAULT_STRATEGY_APPETITE_PCT)),
            ),
        )
        alpha = appetite / 100.0
        use_hp = coordinator.heat_pump_enabled if include_hp is None else bool(include_hp)
        defaults = get_what_if_defaults(coordinator)["values"]
        active_pid, _ = _resolve_active_and_compare_pairings(coordinator)
        base_rates_spec = _build_base_rates_spec_for_pairing(coordinator, active_pid, active_pid)

        lat, lon = _get_location_lat_lon(coordinator)
        pv_kwp, _ = _estimate_effective_pv_kwp(coordinator, weather_days)
        sky_lookup = _build_sky_transmittance_lookup(coordinator)
        load_model = compute_load_model(coordinator)
        eval_base_load_fn = load_model["_eval_base_plus_thermal"]
        hp_cfg = _build_hp_cfg(coordinator, use_hp)
        live_cap_kwh, live_inv_eff, live_dc_rte = get_effective_split_efficiencies(coordinator)
        eff_ac_to_ac = round((live_inv_eff * live_inv_eff) * live_dc_rte, 4)
        wear_raw = float(defaults["battery_wear_cost"])
        wear_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw
        fixed_dwell_p = max(0.0, float(defaults["high_soc_dwell_penalty"]))
        charge_grid, discharge_grid, _, _, _, _ = build_effective_rate_grid(coordinator)
        bl_state = coordinator.storage.data.get("battery_learning", {})
        thermal_model = dict(bl_state.get("thermal_model") or {}) if isinstance(bl_state, dict) else {}
        ev_daily_kwh = max(0.0, float(weekly_ev_kwh)) / 7.0
        op_48 = list(base_rates_spec["offpeak_mask"][:48])
        ev_op_slots = [i for i in range(48) if op_48[i]] or list(range(8))

        current_tac = {k: defaults[k] for k in TACTICAL_AUTO_KEYS}
        now_month = dt_util.now().month
        cur_season_name = (
            "Winter" if now_month in (12, 1, 2)
            else ("Spring" if now_month in (3, 4, 5) else ("Summer" if now_month in (6, 7, 8) else "Autumn"))
        )

        anchors: list[tuple[str, str, dict[str, Any]]] = []
        for s_name, s_months, s_desc in _SEASON_DEFS:
            pool = [d for d in weather_days if int(d.get("month", 0)) in s_months]
            if not pool:
                continue
            pool_sorted = sorted(pool, key=lambda x: float(x.get("irr_sum", 0.0)))
            anchors.append((s_name, s_desc, pool_sorted[len(pool_sorted) // 2]))

        def _solve_playbook_sync() -> list[dict[str, Any]]:
            w_risk = 1.60 * (1.0 - alpha) + 0.15 * alpha
            w_dwell = 0.08 * (1.0 - alpha) + 0.005 * alpha
            w_cycle = 0.70 * (1.0 - alpha) + 0.05 * alpha
            w_floor = 0.15 * (1.0 - alpha)

            results: list[dict[str, Any]] = []
            for s_idx, (s_name, s_desc, day_rec) in enumerate(anchors):
                pct_base = 8 + int((s_idx / max(1, len(anchors))) * 86)
                _set_progress(
                    coordinator, running=True, pct=pct_base, done=s_idx, total=len(anchors),
                    stage=f"Optimising {s_name} playbook…", task="playbook",
                )
                d_obj = datetime.date.fromisoformat(str(day_rec["date"]))
                temps_24 = day_rec["temps"]
                irr_24 = day_rec["irr_wm2"]
                p50_24 = [
                    _apply_sky_transmittance(d_obj, h, max(0.0, (float(irr_24[h]) / 1000.0) * pv_kwp * 0.86), sky_lookup, lat, lon)
                    for h in range(24)
                ]
                p10_24 = [round(v * 0.55, 4) for v in p50_24]
                res_24 = [max(0.05, float(eval_base_load_fn("weekday", h, float(temps_24[h])))) for h in range(24)]
                hp_24 = _estimate_hp_hourly_kwh(
                    temps_24, irr_24,
                    htc_w_per_k=float(hp_cfg["htc"]), solar_gamma=float(hp_cfg["gamma"]),
                    target_temp_c=float(hp_cfg["target_temp_c"]), summer_cutoff_c=float(hp_cfg["summer_cutoff_c"]),
                    max_output_kw=float(hp_cfg["max_output_kw"]), dhw_setpoint_c=float(hp_cfg["dhw_setpoint_c"]),
                    offpeak_mask_48=op_48, cop_fn=hp_cfg.get("cop_fn"),
                ) if hp_cfg else [0.0] * 24

                ev_48 = [0.0] * 48
                for si in ev_op_slots:
                    ev_48[si] = ev_daily_kwh / len(ev_op_slots)
                load_48 = [(res_24[i // 2] + hp_24[i // 2]) / 2.0 + ev_48[i] for i in range(48)]
                load_96 = load_48 + load_48
                stress_load_96 = [v * 1.15 for v in load_96]
                sol_p50_96 = [p50_24[i // 2] / 2.0 for i in range(48)] * 2
                sol_p10_96 = [p10_24[i // 2] / 2.0 for i in range(48)] * 2
                out_96 = [float(temps_24[(i % 48) // 2]) for i in range(96)]
                bt_96 = project_battery_temp_horizon(max(0.0, float(temps_24[0]) + 4.0), out_96, thermal_model, is_measured=True)
                start_dt = datetime.datetime(d_obj.year, d_obj.month, d_obj.day, 0, 0, 0)

                memo: dict[tuple[Any, ...], dict[str, Any]] = {}

                def _eval_tac(tac: dict[str, Any]) -> dict[str, Any]:
                    clean = dict(tac)
                    clean["min_target_soc"] = max(10.0, min(50.0, float(clean["min_target_soc"])))
                    clean["max_grid_charge_soc"] = max(min(100.0, clean["min_target_soc"] + 20.0), min(100.0, float(clean["max_grid_charge_soc"])))
                    ck = tuple(clean[k] for k in TACTICAL_AUTO_KEYS)
                    if ck in memo:
                        return memo[ck]
                    sm = str(clean["solar_forecast_estimate"])
                    if sm.startswith("P10"):
                        cand_sol = sol_p10_96
                    elif sm.startswith("P90"):
                        cand_sol = [min(pv_kwp * 0.5, v * 1.25) for v in sol_p50_96]
                    elif sm.startswith("Auto"):
                        cand_sol = [0.65 * sol_p50_96[i] + 0.35 * sol_p10_96[i] for i in range(96)]
                    else:
                        cand_sol = sol_p50_96

                    fl_kwh = (float(clean["min_target_soc"]) / 100.0) * live_cap_kwh
                    mg_kwh = (float(clean["max_grid_charge_soc"]) / 100.0) * live_cap_kwh
                    dp_r = _solve_single_pairing_dp(
                        base_rates_spec, start_sim_dt=start_dt,
                        midnight_start_kwh=fl_kwh + 0.08 * live_cap_kwh,
                        live_start_kwh=fl_kwh + 0.08 * live_cap_kwh,
                        battery_capacity_kwh=live_cap_kwh, floor_kwh=fl_kwh, max_grid_charge_kwh=mg_kwh,
                        max_charge_rate_kw=float(defaults["max_charge_rate"]),
                        max_export_rate_kw=float(defaults["max_export_rate"]),
                        efficiency_loss=eff_ac_to_ac, arbitrage_margin_pct=float(clean["arbitrage_margin"]),
                        wear_cost_p=wear_p, gentle_offpeak_enabled=(resolve_offpeak_charge_mode(clean) == "gentle"),
                        offpeak_hold_hours=DEFAULT_OFFPEAK_HOLD_HOURS, peak_arbitrage_enabled=bool(clean["peak_arbitrage_topup"]),
                        weekly_balance_needed=False, load_horizon=load_96, solar_horizon=cand_sol,
                        free_session_horizon=[False] * 96, free_overlap_hrs_horizon=[0.0] * 96,
                        free_cap_import_kwh_horizon=[0.0] * 96, intelligent_slot_horizon=[False] * 96,
                        t_now=0, t_now_rem_hrs=0.5, is_active_pairing=True,
                        actual_spend_today_gbp=0.0, actual_rebate_today_gbp=0.0, actual_slots=[],
                        charge_grid_6x7=charge_grid, discharge_grid_6x7=discharge_grid, batt_temp_horizon=bt_96,
                        inverter_eff=live_inv_eff, battery_dc_rte=live_dc_rte,
                        high_soc_dwell_penalty_p=fixed_dwell_p, offpeak_charge_mode=resolve_offpeak_charge_mode(clean),
                    )
                    plan_96 = list(dp_r.get("plan") or []) + list(dp_r.get("plan_tomorrow") or [])
                    exp_rep = _replay_committed_plan_open_loop(
                        plan_96, real_solar_96=sol_p50_96, real_load_96=load_96,
                        rates_spec=base_rates_spec, battery_cap_kwh=live_cap_kwh,
                        floor_pct=float(clean["min_target_soc"]), max_grid_soc=float(clean["max_grid_charge_soc"]),
                        max_charge_kw=float(defaults["max_charge_rate"]), max_export_kw=float(defaults["max_export_rate"]),
                        inverter_eff=live_inv_eff, battery_dc_rte=live_dc_rte, wear_cost_p=wear_p,
                        midnight_start_pct=float(clean["min_target_soc"]) + 8.0,
                        live_start_pct=float(clean["min_target_soc"]) + 8.0,
                        t_now=0, t_now_rem_hrs=0.5, actual_slots=[],
                        flex_export_bonus_p_horizon=[0.0] * 96, flex_vpp_yield_mask=[False] * 96,
                    )
                    st_rep = _replay_committed_plan_open_loop(
                        plan_96, real_solar_96=sol_p10_96, real_load_96=stress_load_96,
                        rates_spec=base_rates_spec, battery_cap_kwh=live_cap_kwh,
                        floor_pct=float(clean["min_target_soc"]), max_grid_soc=float(clean["max_grid_charge_soc"]),
                        max_charge_kw=float(defaults["max_charge_rate"]), max_export_kw=float(defaults["max_export_rate"]),
                        inverter_eff=live_inv_eff, battery_dc_rte=live_dc_rte, wear_cost_p=wear_p,
                        midnight_start_pct=float(clean["min_target_soc"]) + 8.0,
                        live_start_pct=float(clean["min_target_soc"]) + 8.0,
                        t_now=0, t_now_rem_hrs=0.5, actual_slots=[],
                        flex_export_bonus_p_horizon=[0.0] * 96, flex_vpp_yield_mask=[False] * 96,
                    )
                    regret = max(0.0, st_rep["econ_adj_48h_gbp"] - exp_rep["econ_adj_48h_gbp"])
                    score = exp_rep["econ_adj_48h_gbp"] + w_risk * regret + w_dwell * exp_rep["dwell_hrs"] + w_cycle * exp_rep["cycles_48h"] + w_floor * st_rep["floor_exposure_hrs"]
                    out = {
                        "tactical": clean,
                        "profile": _describe_tactical_profile(clean),
                        "expected_day_gbp": round(exp_rep["cash_48h_gbp"] / 2.0, 2),
                        "score": round(score, 3),
                        "regret_gbp": round(regret, 2),
                        "dwell_hrs": exp_rep["dwell_hrs"],
                    }
                    memo[ck] = out
                    return out

                base_res = _eval_tac(current_tac)
                seeds = [
                    current_tac,
                    {"offpeak_charge_mode": OFFPEAK_MODE_GENTLE, "solar_forecast_estimate": "P10 (Conservative)", "min_target_soc": 25.0, "max_grid_charge_soc": 95.0, "peak_arbitrage_topup": False, "arbitrage_margin": 10.0},
                    {"offpeak_charge_mode": OFFPEAK_MODE_JIT, "solar_forecast_estimate": "Auto (Risk-Blended)", "min_target_soc": 20.0, "max_grid_charge_soc": 80.0, "peak_arbitrage_topup": False, "arbitrage_margin": 10.0},
                    {"offpeak_charge_mode": OFFPEAK_MODE_JIT, "solar_forecast_estimate": "P50 (Expected)", "min_target_soc": 15.0, "max_grid_charge_soc": 90.0, "peak_arbitrage_topup": True, "arbitrage_margin": 5.0},
                    {"offpeak_charge_mode": OFFPEAK_MODE_FULL, "solar_forecast_estimate": "P50 (Expected)", "min_target_soc": 12.0, "max_grid_charge_soc": 100.0, "peak_arbitrage_topup": True, "arbitrage_margin": 0.0},
                ]
                best = min((_eval_tac(s) for s in seeds), key=lambda r: r["score"])
                for knob, dom in _OPT_DOMAINS.items():
                    for val in dom:
                        if not _values_differ(knob, best["tactical"][knob], val):
                            continue
                        trial = dict(best["tactical"])
                        trial[knob] = val
                        cand = _eval_tac(trial)
                        if cand["score"] < best["score"] - 1e-4:
                            best = cand

                changes = [
                    {
                        "key": k,
                        "label": SAFE_STRATEGY_META[k]["label"],
                        "new_value": best["tactical"][k],
                        "summary": f"{SAFE_STRATEGY_META[k]['label']}: {_format_ctrl_val(k, current_tac[k])} → {_format_ctrl_val(k, best['tactical'][k])}",
                    }
                    for k in TACTICAL_AUTO_KEYS
                    if _values_differ(k, current_tac[k], best["tactical"][k])
                ]
                season_uplift_yr = round((base_res["expected_day_gbp"] - best["expected_day_gbp"]) * 91.25, 0)
                results.append(
                    {
                        "season": s_name,
                        "desc": s_desc,
                        "is_current_season": (s_name == cur_season_name),
                        "anchor_date": str(day_rec["date"]),
                        "profile": best["profile"],
                        "tactical": best["tactical"],
                        "season_uplift_gbp": season_uplift_yr,
                        "regret_gbp": best["regret_gbp"],
                        "dwell_hrs": best["dwell_hrs"],
                        "changes": changes,
                    }
                )
            return results

        seasons = await coordinator.hass.async_add_executor_job(_solve_playbook_sync)
        total_uplift = round(sum(float(s["season_uplift_gbp"]) for s in seasons), 0)
        cur_s = next((s for s in seasons if s["is_current_season"]), seasons[0] if seasons else None)
        payload = {
            "appetite_pct": round(appetite, 0),
            "appetite_label": "Protective" if appetite <= 30 else ("Profit-First" if appetite >= 70 else "Balanced"),
            "current_season": cur_season_name,
            "estimated_annual_uplift_gbp": total_uplift,
            "weather_source": weather_source,
            "seasons": seasons,
            "current_season_changes": cur_s["changes"] if cur_s else [],
            "current_season_tactical": cur_s["tactical"] if cur_s else {},
            "generated_at": dt_util.now().strftime("%Y-%m-%d %H:%M"),
        }
        coordinator.storage.data["last_seasonal_playbook"] = payload
        await coordinator.storage.async_save()
        return payload
    finally:
        _set_progress(coordinator, running=False, pct=100, done=4, total=4, stage="Complete", task="playbook")


async def async_run_annual_tournament(
    coordinator: GridIQCoordinator,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run regional UK Tariff Tournament + Battery Sizing Sweet-Spot + G98/G99 Export Value sweep."""
    opts = dict(options or {})
    weekly_ev_kwh = max(0.0, min(400.0, float(opts.get("weekly_ev_kwh", DEFAULT_ANNUAL_EV_WEEKLY_KWH))))
    include_hp = bool(opts.get("include_heat_pump", coordinator.heat_pump_enabled))
    _set_progress(coordinator, running=True, pct=3, done=0, total=10, stage="Loading cached 12m weather…", task="tournament")

    try:
        weather_days, weather_source = await _async_get_annual_weather(coordinator)
        sample_days = _select_sample_days(weather_days, "fast")
        fast_24 = [sample_days[i] for i in range(len(sample_days)) if (i % 4) in (1, 3)]
        scaled_24: list[tuple[dict[str, Any], float]] = []
        for idx in range(0, len(fast_24), 2):
            if idx + 1 < len(fast_24):
                wk_d, _ = fast_24[idx]
                we_d, _ = fast_24[idx + 1]
                orig_month_w = sum(w for d, w in sample_days if d["month"] == wk_d["month"])
                scaled_24.append((wk_d, round(orig_month_w * (5.0 / 7.0), 3)))
                scaled_24.append((we_d, round(orig_month_w * (2.0 / 7.0), 3)))

        defaults = get_what_if_defaults(coordinator)["values"]
        active_pid, _ = _resolve_active_and_compare_pairings(coordinator)
        lat, lon = _get_location_lat_lon(coordinator)
        pv_kwp, _ = _estimate_effective_pv_kwp(coordinator, weather_days)
        sky_lookup = _build_sky_transmittance_lookup(coordinator)
        load_model = compute_load_model(coordinator)
        eval_base_load_fn = load_model["_eval_base_plus_thermal"]
        hp_cfg = _build_hp_cfg(coordinator, include_hp)
        live_cap_kwh, live_inv_eff, live_dc_rte = get_effective_split_efficiencies(coordinator)
        max_chg_kw = float(defaults["max_charge_rate"])
        max_exp_kw = float(defaults["max_export_rate"])
        wear_raw = float(defaults["battery_wear_cost"])
        wear_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw
        charge_grid, discharge_grid, _, _, _, _ = build_effective_rate_grid(coordinator)
        bl_state = coordinator.storage.data.get("battery_learning", {})
        thermal_model = dict(bl_state.get("thermal_model") or {}) if isinstance(bl_state, dict) else {}

        candidate_pids: list[str] = [active_pid]
        for p in TARIFF_PAIRINGS:
            if p.pairing_id not in candidate_pids and len(candidate_pids) < 6:
                candidate_pids.append(p.pairing_id)

        batt_mults = (0.5, 1.0, 1.5, 2.0)
        exp_limits = sorted(set([3.68, round(max_exp_kw, 1), 15.0, 30.0]))
        total_jobs = len(candidate_pids) + len(batt_mults) + len(exp_limits)
        job_i = 0

        region = str(coordinator.config.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
        start_d = datetime.date.fromisoformat(str(weather_days[0]["date"]))
        end_d = datetime.date.fromisoformat(str(weather_days[-1]["date"]))
        spec_packs: list[tuple[str, dict[str, Any], Any, Any]] = []
        for pid in candidate_pids:
            bs = _build_base_rates_spec_for_pairing(coordinator, pid, active_pid)
            imp_c, exp_c = _extract_product_codes_for_pairing(pid)
            a_imp = await _async_fetch_kraken_year_rates(coordinator, imp_c, region, start_d, end_d) if (bs["import_is_dynamic"] and imp_c) else None
            a_exp = await _async_fetch_kraken_year_rates(coordinator, exp_c, region, start_d, end_d) if (bs["export_is_dynamic"] and exp_c) else None
            spec_packs.append((pid, bs, a_imp, a_exp))

        def _run_sweeps_sync() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
            nonlocal job_i
            common_kw = dict(
                sample_days=scaled_24,
                eval_base_load_fn=eval_base_load_fn,
                hp_cfg=hp_cfg,
                pv_kwp=pv_kwp,
                solar_scale=1.0,
                sky_lookup=sky_lookup,
                lat=lat,
                lon=lon,
                weekly_ev_kwh=weekly_ev_kwh,
                floor_pct=float(defaults["min_target_soc"]),
                max_grid_soc=float(defaults["max_grid_charge_soc"]),
                inverter_eff=live_inv_eff,
                battery_dc_rte=live_dc_rte,
                arbitrage_margin_pct=float(defaults["arbitrage_margin"]),
                wear_cost_p=wear_p,
                offpeak_mode_key=resolve_offpeak_charge_mode(defaults),
                peak_arbitrage_enabled=bool(defaults["peak_arbitrage_topup"]),
                high_soc_dwell_penalty_p=float(defaults["high_soc_dwell_penalty"]),
                charge_grid_6x7=charge_grid,
                discharge_grid_6x7=discharge_grid,
                thermal_model=thermal_model,
            )

            tariff_rows: list[dict[str, Any]] = []
            active_bill = 0.0
            for pid, bs, a_imp, a_exp in spec_packs:
                job_i += 1
                _set_progress(
                    coordinator, running=True, pct=min(96, int(round(10 + (job_i / total_jobs) * 86))),
                    done=job_i, total=total_jobs, stage=f"Tariff: {bs['short_label']}", task="tournament",
                )
                r = _run_annual_eval_sync(
                    base_rates_spec=bs, agile_imp_map=a_imp, agile_exp_map=a_exp,
                    battery_cap_kwh=live_cap_kwh, max_charge_kw=max_chg_kw, max_export_kw=max_exp_kw,
                    **common_kw,
                )
                bill = float(r["annual"]["gridiq_gbp"])
                if pid == active_pid:
                    active_bill = bill
                tariff_rows.append(
                    {
                        "pairing_id": pid,
                        "label": bs["label"],
                        "short_label": bs["short_label"],
                        "is_active": (pid == active_pid),
                        "annual_bill_gbp": round(bill, 0),
                        "savings_vs_no_sys_gbp": round(float(r["annual"]["savings_vs_no_sys_gbp"]), 0),
                        "cycles_yr": float(r["annual"]["cycles_yr"]),
                    }
                )
            for row in tariff_rows:
                row["delta_vs_active_gbp"] = round(row["annual_bill_gbp"] - active_bill, 0)
            tariff_rows.sort(key=lambda x: x["annual_bill_gbp"])

            _, act_bs, act_aimp, act_aexp = spec_packs[0]
            sizing_rows: list[dict[str, Any]] = []
            prev_kwh = None
            prev_bill = None
            for mult in batt_mults:
                cap_i = round(max(10.0, min(200.0, live_cap_kwh * mult)), 1)
                job_i += 1
                _set_progress(
                    coordinator, running=True, pct=min(96, int(round(10 + (job_i / total_jobs) * 86))),
                    done=job_i, total=total_jobs, stage=f"Battery size: {cap_i:.0f} kWh", task="tournament",
                )
                r = _run_annual_eval_sync(
                    base_rates_spec=act_bs, agile_imp_map=act_aimp, agile_exp_map=act_aexp,
                    battery_cap_kwh=cap_i, max_charge_kw=max_chg_kw, max_export_kw=max_exp_kw,
                    **common_kw,
                )
                bill = float(r["annual"]["gridiq_gbp"])
                marg = round((prev_bill - bill) / max(1.0, cap_i - prev_kwh), 2) if (prev_kwh is not None and cap_i > prev_kwh) else 0.0
                sizing_rows.append(
                    {
                        "mult": mult,
                        "capacity_kwh": cap_i,
                        "is_current": abs(mult - 1.0) < 0.01,
                        "annual_bill_gbp": round(bill, 0),
                        "delta_vs_current_gbp": round(bill - active_bill, 0),
                        "marginal_gbp_per_kwh_yr": marg,
                        "cycles_yr": float(r["annual"]["cycles_yr"]),
                    }
                )
                prev_kwh = cap_i
                prev_bill = bill

            export_rows: list[dict[str, Any]] = []
            g98_bill = None
            for lim_kw in exp_limits:
                job_i += 1
                _set_progress(
                    coordinator, running=True, pct=min(98, int(round(10 + (job_i / total_jobs) * 86))),
                    done=job_i, total=total_jobs, stage=f"DNO Export: {lim_kw:.1f} kW", task="tournament",
                )
                r = _run_annual_eval_sync(
                    base_rates_spec=act_bs, agile_imp_map=act_aimp, agile_exp_map=act_aexp,
                    battery_cap_kwh=live_cap_kwh, max_charge_kw=max_chg_kw, max_export_kw=lim_kw,
                    **common_kw,
                )
                bill = float(r["annual"]["gridiq_gbp"])
                if abs(lim_kw - 3.68) < 0.1:
                    g98_bill = bill
                lbl = "G98 (3.68 kW)" if abs(lim_kw - 3.68) < 0.05 else (f"Current ({lim_kw:.1f} kW)" if abs(lim_kw - max_exp_kw) < 0.05 else f"{lim_kw:.0f} kW")
                export_rows.append(
                    {
                        "export_kw": lim_kw,
                        "label": lbl,
                        "is_current": abs(lim_kw - max_exp_kw) < 0.05,
                        "annual_bill_gbp": round(bill, 0),
                        "delta_vs_current_gbp": round(bill - active_bill, 0),
                    }
                )
            if g98_bill is not None:
                for er in export_rows:
                    er["value_vs_g98_gbp"] = round(g98_bill - er["annual_bill_gbp"], 0)
            return tariff_rows, sizing_rows, export_rows

        tariff_rows, sizing_rows, export_rows = await coordinator.hass.async_add_executor_job(_run_sweeps_sync)
        payload = {
            "tariffs": tariff_rows,
            "sizing": sizing_rows,
            "dno_export": export_rows,
            "weather_source": weather_source,
            "generated_at": dt_util.now().strftime("%Y-%m-%d %H:%M"),
        }
        coordinator.storage.data["last_annual_tournament"] = payload
        await coordinator.storage.async_save()
        return payload
    finally:
        _set_progress(coordinator, running=False, pct=100, done=10, total=10, stage="Complete", task="tournament")


async def async_save_annual_run(
    coordinator: GridIQCoordinator,
    label: str = "",
) -> list[dict[str, Any]]:
    """Pin the latest 12-month simulation snapshot into saved runs (max 5)."""
    last_sim = coordinator.storage.data.get("last_annual_simulation") or {}
    if not last_sim or "annual" not in last_sim:
        return list(coordinator.storage.data.get("annual_saved_runs") or [])

    runs: list[dict[str, Any]] = list(coordinator.storage.data.get("annual_saved_runs") or [])
    ann = last_sim["annual"]
    auto_lbl = f"{last_sim.get('battery_cap_kwh', 0):.0f} kWh · {last_sim.get('tariff_label', 'Tariff')}"
    snap = {
        "id": uuid.uuid4().hex[:8],
        "label": (str(label).strip()[:48] or auto_lbl),
        "tariff_label": str(last_sim.get("tariff_label") or ""),
        "battery_cap_kwh": last_sim.get("battery_cap_kwh", 0),
        "max_export_kw": last_sim.get("max_export_kw", 0),
        "pv_kwp": last_sim.get("pv_kwp", 0),
        "gridiq_gbp": ann.get("gridiq_gbp", 0),
        "savings_vs_no_sys_gbp": ann.get("savings_vs_no_sys_gbp", 0),
        "gridiq_bonus_vs_basic_gbp": ann.get("gridiq_bonus_vs_basic_gbp", 0),
        "cycles_yr": ann.get("cycles_yr", 0),
        "self_sufficiency_pct": ann.get("self_sufficiency_pct", 0),
        "payback_years": (last_sim.get("payback") or {}).get("payback_years"),
        "saved_at": dt_util.now().strftime("%Y-%m-%d %H:%M"),
    }
    runs.insert(0, snap)
    runs = runs[:ANNUAL_SAVED_RUNS_MAX]
    coordinator.storage.data["annual_saved_runs"] = runs
    await coordinator.storage.async_save()
    return runs


async def async_delete_annual_run(
    coordinator: GridIQCoordinator,
    run_id: str,
) -> list[dict[str, Any]]:
    """Remove a pinned annual run snapshot by id."""
    runs: list[dict[str, Any]] = [
        r for r in (coordinator.storage.data.get("annual_saved_runs") or [])
        if str(r.get("id")) != str(run_id)
    ]
    coordinator.storage.data["annual_saved_runs"] = runs
    await coordinator.storage.async_save()
    return runs
