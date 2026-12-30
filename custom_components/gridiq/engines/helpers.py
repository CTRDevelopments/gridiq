"""Shared parsing, off-peak window, and forecast extraction helpers for GridIQ engines."""

from __future__ import annotations

import datetime
import json
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.base_tariff import TariffType
from ..adapters.tariffs.catalog import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    TARIFF_PAIRING_MAP,
    get_pairing,
    get_product,
)
from ..const import (
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_OFFPEAK_WINDOWS,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_STANDING_CHARGE_SENSOR,
    DEFAULT_OFFPEAK_WINDOWS,
    WEEKDAY_KEYS,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_DAY_LABELS: dict[str, str] = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}


def normalize_hhmm(raw: Any) -> str:
    """Normalize a TimeSelector or string value ('23:30:00' / '23:30') into 'HH:MM'."""
    parts = str(raw or "00:00").strip().split(":")
    try:
        hour = int(parts[0]) % 24
        minute = int(parts[1]) % 60 if len(parts) > 1 else 0
    except (ValueError, TypeError):
        return "00:00"
    return f"{hour:02d}:{minute:02d}"


def _hhmm_to_minutes(hhmm: str) -> int:
    """Convert 'HH:MM' into minutes since midnight (0..1439)."""
    norm = normalize_hhmm(hhmm)
    h_str, m_str = norm.split(":")
    return int(h_str) * 60 + int(m_str)


def _slot_to_hhmm(slot_idx: int) -> str:
    """Convert a half-hour slot index (0..48) to 'HH:MM' (48 wraps cleanly to '00:00')."""
    mins = (slot_idx % 48) * 30
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _mask_48_to_windows(mask_48: list[bool]) -> list[dict[str, Any]]:
    """Convert a 48-slot daily boolean off-peak mask into merged HH:MM window dicts."""
    if not mask_48 or len(mask_48) < 48 or not any(mask_48[:48]):
        return []
    if all(mask_48[:48]):
        return []

    runs: list[tuple[int, int]] = []
    idx = 0
    while idx < 48:
        if not mask_48[idx]:
            idx += 1
            continue
        start = idx
        while idx < 48 and mask_48[idx]:
            idx += 1
        runs.append((start, idx))

    if len(runs) >= 2 and runs[0][0] == 0 and runs[-1][1] == 48:
        merged_wrap = (runs[-1][0], runs[0][1])
        runs = [merged_wrap, *runs[1:-1]]

    return [
        {
            "start": _slot_to_hhmm(s),
            "end": _slot_to_hhmm(e),
            "days": list(WEEKDAY_KEYS),
        }
        for s, e in runs
    ]


def normalize_offpeak_windows(raw_windows: Any) -> list[dict[str, Any]]:
    """Validate and normalize configured off-peak periods."""
    if raw_windows is None:
        return [dict(w) for w in DEFAULT_OFFPEAK_WINDOWS]
    if not isinstance(raw_windows, list):
        return [dict(w) for w in DEFAULT_OFFPEAK_WINDOWS]

    cleaned: list[dict[str, Any]] = []
    for item in raw_windows:
        if not isinstance(item, dict):
            continue
        start_s = normalize_hhmm(item.get("start"))
        end_s = normalize_hhmm(item.get("end"))
        if start_s == end_s:
            continue
        raw_days = item.get("days")
        if isinstance(raw_days, list) and raw_days:
            days = [
                d
                for d in WEEKDAY_KEYS
                if str(d).lower() in {str(x).lower() for x in raw_days}
            ]
        else:
            days = list(WEEKDAY_KEYS)
        if not days:
            continue
        cleaned.append({"start": start_s, "end": end_s, "days": days})
    return cleaned


def get_offpeak_windows(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Return off-peak windows from the active catalog tariff (or manual config for Custom)."""
    raw_pid = str(coordinator.config.get(CONF_ACTIVE_TARIFF_PAIRING) or "").strip()
    if not raw_pid or raw_pid not in TARIFF_PAIRING_MAP:
        strat = str(coordinator.controls.get("tariff_strategy", ""))
        by_label = next(
            (pid for pid, p in TARIFF_PAIRING_MAP.items() if p.label == strat),
            None,
        )
        raw_pid = by_label or DEFAULT_ACTIVE_TARIFF_PAIRING

    pairing = get_pairing(raw_pid)
    if pairing.is_custom:
        return normalize_offpeak_windows(coordinator.config.get(CONF_OFFPEAK_WINDOWS))

    imp_spec = get_product(pairing.import_product_id)
    if imp_spec.tariff_type in (TariffType.DYNAMIC, TariffType.FLAT):
        return []

    active_rates = coordinator.data.get("active_tariff_rates")
    if (
        active_rates is not None
        and getattr(active_rates, "pairing_id", None) == pairing.pairing_id
        and not getattr(active_rates, "import_is_dynamic", False)
    ):
        mask = getattr(active_rates, "offpeak_mask", None)
        if isinstance(mask, list) and len(mask) >= 48:
            live_windows = _mask_48_to_windows(mask[:48])
            if live_windows:
                return live_windows

    return [
        {
            "start": normalize_hhmm(band.start_hhmm),
            "end": normalize_hhmm(band.end_hhmm),
            "days": list(WEEKDAY_KEYS),
        }
        for band in imp_spec.fallback_bands
        if band.is_offpeak
    ]


def _expand_window_spans(
    ref_date: datetime.date,
    windows: list[dict[str, Any]],
    day_offsets: tuple[int, ...],
) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Expand configured windows into merged concrete (start_dt, end_dt) intervals."""
    raw_spans: list[tuple[datetime.datetime, datetime.datetime]] = []
    for d_off in day_offsets:
        base_date = ref_date + datetime.timedelta(days=d_off)
        day_key = WEEKDAY_KEYS[base_date.weekday()]
        for win in windows:
            days = set(win.get("days") or WEEKDAY_KEYS)
            if day_key not in days:
                continue
            start_s = normalize_hhmm(win.get("start"))
            end_s = normalize_hhmm(win.get("end"))
            if start_s == end_s:
                continue
            sh, sm = map(int, start_s.split(":"))
            eh, em = map(int, end_s.split(":"))
            start_dt = datetime.datetime.combine(base_date, datetime.time(sh, sm))
            end_dt = datetime.datetime.combine(base_date, datetime.time(eh, em))
            if end_dt <= start_dt:
                end_dt += datetime.timedelta(days=1)
            raw_spans.append((start_dt, end_dt))

    if not raw_spans:
        return []

    raw_spans.sort(key=lambda s: s[0])
    merged: list[tuple[datetime.datetime, datetime.datetime]] = [raw_spans[0]]
    for st, et in raw_spans[1:]:
        prev_st, prev_et = merged[-1]
        if st <= prev_et:
            merged[-1] = (prev_st, max(prev_et, et))
        else:
            merged.append((st, et))
    return merged


def is_dt_in_offpeak(
    dt_naive: datetime.datetime, windows: list[dict[str, Any]]
) -> bool:
    """Return True if local naive datetime falls inside any configured off-peak period."""
    cur_min = dt_naive.hour * 60 + dt_naive.minute
    today_day = WEEKDAY_KEYS[dt_naive.weekday()]
    yest_day = WEEKDAY_KEYS[(dt_naive.weekday() - 1) % 7]

    for win in windows:
        start_min = _hhmm_to_minutes(str(win.get("start", "00:00")))
        end_min = _hhmm_to_minutes(str(win.get("end", "00:00")))
        if start_min == end_min:
            continue
        days = set(win.get("days") or WEEKDAY_KEYS)
        if start_min < end_min:
            if today_day in days and start_min <= cur_min < end_min:
                return True
        else:
            if (today_day in days and cur_min >= start_min) or (
                yest_day in days and cur_min < end_min
            ):
                return True
    return False


def get_active_offpeak_span(
    dt_naive: datetime.datetime, windows: list[dict[str, Any]]
) -> tuple[datetime.datetime, datetime.datetime] | None:
    """Return (window_start_dt, window_end_dt) if dt_naive is inside an off-peak period."""
    for st, et in _expand_window_spans(dt_naive.date(), windows, (-1, 0)):
        if st <= dt_naive < et:
            return (st, et)
    return None


def get_next_offpeak_start(
    dt_naive: datetime.datetime,
    windows: list[dict[str, Any]],
    max_lookahead_hours: int = 72,
) -> datetime.datetime | None:
    """Return the start datetime of the next upcoming off-peak period after dt_naive."""
    limit_dt = dt_naive + datetime.timedelta(hours=max_lookahead_hours)
    for st, _ in _expand_window_spans(dt_naive.date(), windows, (-1, 0, 1, 2, 3)):
        if dt_naive < st <= limit_dt:
            return st
    return None


def format_offpeak_window(win: dict[str, Any]) -> str:
    """Format a single off-peak period for display in Config/Options Flow."""
    start_s = normalize_hhmm(win.get("start"))
    end_s = normalize_hhmm(win.get("end"))
    days = [d for d in WEEKDAY_KEYS if d in set(win.get("days") or WEEKDAY_KEYS)]
    if len(days) == 7:
        day_str = "Every day"
    elif days == ["mon", "tue", "wed", "thu", "fri"]:
        day_str = "Weekdays"
    elif days == ["sat", "sun"]:
        day_str = "Weekends"
    else:
        day_str = ", ".join(_DAY_LABELS[d] for d in days)
    return f"{start_s}–{end_s} ({day_str})"


def format_offpeak_windows_summary(windows: list[dict[str, Any]]) -> str:
    """Return a bulleted summary of configured off-peak periods."""
    if not windows:
        return "No off-peak periods configured (all hours treated as Peak unless Agile or Smart Slot active)."
    return "\n".join(f"• {format_offpeak_window(w)}" for w in windows)


def parse_local_naive(val: Any) -> datetime.datetime | None:
    """Convert an ISO string or aware/naive datetime into a local naive datetime."""
    if not val:
        return None
    if isinstance(val, datetime.datetime):
        if val.tzinfo is not None:
            return dt_util.as_local(val).replace(tzinfo=None)
        return val
    if isinstance(val, str):
        parsed = dt_util.parse_datetime(val)
        if parsed is not None:
            if parsed.tzinfo is not None:
                return dt_util.as_local(parsed).replace(tzinfo=None)
            return parsed
        try:
            clean = val.split("+")[0].replace("Z", "").replace(" ", "T")
            return datetime.datetime.fromisoformat(clean)
        except ValueError:
            return None
    return None


SOLCAST_AUTO_SPREAD_FLOOR = 0.15
SOLCAST_AUTO_SPREAD_SPAN = 0.60
SOLCAST_AUTO_MAX_P10_WEIGHT = 0.75


def resolve_offpeak_charge_mode(controls: dict[str, Any]) -> str:
    """Resolve active off-peak charging strategy: 'gentle', 'jit', or 'full'.

    Honors the mutually-exclusive offpeak_charge_mode select while staying
    backwards-compatible with legacy automations/tests toggling gentle_offpeak_charging.
    """
    raw = str(controls.get("offpeak_charge_mode") or "").strip().lower()
    if "just-in-time" in raw or "jit" in raw or "late" in raw:
        return "jit"
    if "full" in raw or "immediate" in raw:
        return "full"
    if not bool(controls.get("gentle_offpeak_charging", True)):
        return "full"
    return "gentle"


def resolve_solcast_estimate_key(raw_mode: Any) -> str:
    """Map UI Solar Forecast Estimate selection to the matching Solcast band or auto blend."""
    txt = str(raw_mode or "").strip().lower()
    if "auto" in txt or "blend" in txt or "risk" in txt or "cautious" in txt:
        return "auto_blended"
    if "p10" in txt or "10" in txt or "conservative" in txt:
        return "pv_estimate10"
    if "p90" in txt or "90" in txt or "optimistic" in txt:
        return "pv_estimate90"
    return "pv_estimate"


def resolve_risk_scenario_weights(
    raw_mode: Any,
) -> tuple[str, tuple[float, float, float] | None]:
    """Map Solar Forecast Estimate mode to (risk_mode_id, (w_p50, w_p10, w_p90) or None).

    - Auto (Risk-Cautious): 55% Expected (P50), 40% Cloudy+High-Load (P10), 5% Sunny-Solar (P90)
    - Auto (Risk-Blended):  75% Expected (P50), 20% Cloudy+High-Load (P10), 5% Sunny-Solar (P90)
    - Deterministic P50 / P10 / P90: None (single-trajectory DP)
    """
    txt = str(raw_mode or "").strip().lower()
    if "cautious" in txt:
        return "stochastic_cautious", (0.55, 0.40, 0.05)
    if "auto" in txt or "blend" in txt or "risk" in txt:
        return "stochastic_balanced", (0.75, 0.20, 0.05)
    if "p10" in txt or "10" in txt or "conservative" in txt:
        return "deterministic_p10", None
    if "p90" in txt or "90" in txt or "optimistic" in txt:
        return "deterministic_p90", None
    return "deterministic_p50", None


def compute_spread_blended_pv(p50: float, p10: float | None) -> float:
    """Blend P50 smoothly toward P10 only when relative P50-P10 cloud uncertainty is wide.

    - Clear/high-confidence slots (spread <= 15%): trusts 100% P50.
    - Changeable cloud cover (15% < spread < 75%): ramps linearly toward P10.
    - Extreme uncertainty (spread >= 75%): caps at 75% P10 / 25% P50.
    """
    p50_val = max(0.0, float(p50 or 0.0))
    if p50_val <= 0.01 or p10 is None:
        return p50_val
    p10_val = max(0.0, min(p50_val, float(p10)))  # Guard against inverted inputs
    rel_spread = (p50_val - p10_val) / p50_val
    if rel_spread <= SOLCAST_AUTO_SPREAD_FLOOR:
        return p50_val
    ramp = min(1.0, (rel_spread - SOLCAST_AUTO_SPREAD_FLOOR) / SOLCAST_AUTO_SPREAD_SPAN)
    w_p10 = ramp * SOLCAST_AUTO_MAX_P10_WEIGHT
    return round(((1.0 - w_p10) * p50_val) + (w_p10 * p10_val), 4)


def _read_solcast_slot_value(slot: dict[str, Any], estimate_key: str) -> float:
    """Read the chosen Solcast estimate band (Auto/P10/P50/P90), falling back to P50."""
    if estimate_key == "auto_blended":
        try:
            p50 = max(0.0, float(slot.get("pv_estimate") or 0.0))
        except (TypeError, ValueError):
            return 0.0
        raw_p10 = slot.get("pv_estimate10")
        if raw_p10 is None:
            return p50
        try:
            p10 = max(0.0, float(raw_p10))
        except (TypeError, ValueError):
            return p50
        return compute_spread_blended_pv(p50, p10)

    raw = slot.get(estimate_key)
    if raw is None:
        raw = slot.get("pv_estimate", 0.0)
    try:
        return max(0.0, float(raw or 0.0))
    except (TypeError, ValueError):
        return 0.0


def extract_solcast_hourly(
    coordinator: GridIQCoordinator,
    conf_key: str = CONF_SOLCAST_TODAY,
    apply_local_damping: bool = True,
    estimate_mode: str | None = None,
) -> list[float]:
    """Extract 24 hourly PV kWh estimates from the active solar forecast adapter (Solcast / Open-Meteo / Forecast.Solar / Generic)."""
    from ..adapters.solar import resolve_solar_adapter, select_estimate_band

    adapter = resolve_solar_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    mode = (
        estimate_mode
        if estimate_mode is not None
        else coordinator.controls.get("solar_forecast_estimate", "P50 (Expected)")
    )
    day_offset = 1 if conf_key == CONF_SOLCAST_TOMORROW else 0
    day = adapter.get_day_forecast(coordinator, day_offset=day_offset)

    hourly = [
        round(
            select_estimate_band(
                day.hourly_p50_kwh[h],
                day.hourly_p10_kwh[h] if day.hourly_p10_kwh else None,
                day.hourly_p90_kwh[h] if day.hourly_p90_kwh else None,
                mode,
            ),
            4,
        )
        for h in range(24)
    ]

    api_write_active = bool(
        caps.supports_external_dampening_write
        and coordinator.controls.get("damping_write_enable", False)
    )
    if apply_local_damping and not api_write_active:
        factors = coordinator.storage.data.get("solar_damping_factors", [1.0] * 24)
        sky_factors: list[float | None] = [None] * 24
        try:
            from .solar_damping import resolve_sky_damping_factors_for_date

            d_target = datetime.date.fromisoformat(day.date_str)
            sky_factors = resolve_sky_damping_factors_for_date(coordinator, d_target)
        except Exception:  # noqa: BLE001
            sky_factors = [None] * 24
        for h in range(24):
            raw_f = (
                sky_factors[h]
                if sky_factors[h] is not None
                else (factors[h] if isinstance(factors, list) and h < len(factors) else 1.0)
            )
            hourly[h] = round(hourly[h] * max(0.1, min(1.0, float(raw_f))), 4)

    return hourly


def extract_solcast_matrix(
    coordinator: GridIQCoordinator,
    estimate_mode: str | None = None,
) -> dict[str, float]:
    """Build an ISO-hour keyed map of PV generation (kW) across Today and Tomorrow from the active solar adapter."""
    from ..adapters.solar import resolve_solar_adapter, select_estimate_band

    adapter = resolve_solar_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    mode = (
        estimate_mode
        if estimate_mode is not None
        else coordinator.controls.get("solar_forecast_estimate", "P50 (Expected)")
    )
    matrix: dict[str, float] = {}
    factors = coordinator.storage.data.get("solar_damping_factors", [1.0] * 24)
    apply_local = not (
        caps.supports_external_dampening_write
        and coordinator.controls.get("damping_write_enable", False)
    )

    for day_offset in (0, 1):
        day = adapter.get_day_forecast(coordinator, day_offset=day_offset)
        try:
            d_obj = datetime.date.fromisoformat(day.date_str)
        except ValueError:
            continue
        sky_factors_m: list[float | None] = [None] * 24
        if apply_local:
            try:
                from .solar_damping import resolve_sky_damping_factors_for_date

                sky_factors_m = resolve_sky_damping_factors_for_date(coordinator, d_obj)
            except Exception:  # noqa: BLE001
                sky_factors_m = [None] * 24
        for h in range(24):
            val = select_estimate_band(
                day.hourly_p50_kwh[h],
                day.hourly_p10_kwh[h] if day.hourly_p10_kwh else None,
                day.hourly_p90_kwh[h] if day.hourly_p90_kwh else None,
                mode,
            )
            if apply_local:
                raw_fm = (
                    sky_factors_m[h]
                    if sky_factors_m[h] is not None
                    else (factors[h] if isinstance(factors, list) and h < len(factors) else 1.0)
                )
                val *= max(0.1, min(1.0, float(raw_fm)))
            hr_key = datetime.datetime.combine(d_obj, datetime.time(h, 0)).isoformat()
            matrix[hr_key] = round(val, 4)

    return matrix


def _parse_rates_from_state(state_obj: Any) -> dict[datetime.datetime, float]:
    """Parse half-hourly rate slots from an HA State object into {local_naive_dt: pence_inc_vat}."""
    lookup: dict[datetime.datetime, float] = {}
    if state_obj is None:
        return lookup

    attrs = getattr(state_obj, "attributes", None) or {}
    raw_slots = (
        attrs.get("rates")
        or attrs.get("all_rates")
        or attrs.get("results")
        or attrs.get("data")
    )
    if not isinstance(raw_slots, list) or not raw_slots:
        return lookup

    parsed_pairs: list[tuple[datetime.datetime, float]] = []
    for slot in raw_slots:
        if not isinstance(slot, dict):
            continue
        start_raw = slot.get("start") or slot.get("valid_from") or slot.get("from")
        end_raw = slot.get("end") or slot.get("valid_to") or slot.get("to")
        val_raw = slot.get("value_inc_vat")
        if val_raw is None:
            val_raw = slot.get("value")
        if val_raw is None:
            val_raw = slot.get("rate")
        if not start_raw or val_raw is None:
            continue
        dt_obj = parse_local_naive(start_raw)
        if dt_obj is None:
            continue
        try:
            num_val = float(val_raw)
        except (ValueError, TypeError):
            continue
        key = dt_obj.replace(minute=(dt_obj.minute // 30) * 30, second=0, microsecond=0)
        end_dt = parse_local_naive(end_raw) if end_raw else None
        # Expand multi-hour ToU rate windows (e.g. E.ON Next Home 00:00-06:00 / 06:00-00:00)
        # into individual 30-minute slots while leaving standard 30-min Octopus/EDF entries unchanged.
        if end_dt is not None and end_dt > (key + datetime.timedelta(minutes=30)):
            cur = key
            steps = 0
            while cur < end_dt and steps < 96:
                parsed_pairs.append((cur, num_val))
                cur += datetime.timedelta(minutes=30)
                steps += 1
        else:
            parsed_pairs.append((key, num_val))

    if not parsed_pairs:
        return lookup

    # Auto-detect GBP/kWh (BottlecapDave Octopus Energy uses £/kWh, e.g. 0.066) vs pence/kWh
    unit = str(attrs.get("unit_of_measurement", "")).strip().lower()
    max_abs = max(abs(v) for _, v in parsed_pairs)
    is_gbp = (
        "gbp" in unit
        or "£" in unit
        or (not ("p/" in unit or unit == "p") and max_abs <= 2.5)
    )
    scale = 100.0 if is_gbp else 1.0

    for key, val in parsed_pairs:
        lookup[key] = round(val * scale, 4)
    return lookup


def extract_rates_lookup(
    coordinator: GridIQCoordinator, conf_key: str
) -> dict[datetime.datetime, float]:
    """Parse half-hourly rate slots (pence/kWh), auto-merging BottlecapDave next_day_rates."""
    eid = coordinator.get_entity_id(conf_key)
    if not eid:
        return {}

    lookup = _parse_rates_from_state(coordinator.hass.states.get(eid))

    # Automatically merge companion BottlecapDave next_day_rates / current_day_rates event entity
    companion_eids: list[str] = []
    if "_current_day_rates" in eid:
        companion_eids.append(eid.replace("_current_day_rates", "_next_day_rates"))
    elif "_next_day_rates" in eid:
        companion_eids.append(eid.replace("_next_day_rates", "_current_day_rates"))
    elif "_current_rate" in eid:
        base_suffix = eid.split(".", 1)[-1].replace("_current_rate", "")
        companion_eids.append(f"event.{base_suffix}_current_day_rates")
        companion_eids.append(f"event.{base_suffix}_next_day_rates")

    for comp_eid in companion_eids:
        st = coordinator.hass.states.get(comp_eid)
        if st is not None:
            comp_map = _parse_rates_from_state(st)
            for k, v in comp_map.items():
                lookup.setdefault(k, v)

    return lookup


def read_standing_charge_p(coordinator: GridIQCoordinator) -> float | None:
    """Read optional HA account standing charge sensor normalized to pence/day."""
    eid = coordinator.get_entity_id(CONF_STANDING_CHARGE_SENSOR)
    if not eid:
        return None
    st = coordinator.hass.states.get(eid)
    if st is None or st.state in ("unknown", "unavailable", None, ""):
        return None
    try:
        raw = float(str(st.state).replace("£", "").replace("p", "").strip())
    except (ValueError, TypeError):
        return None
    if raw < 0.0:
        return None
    unit = str(st.attributes.get("unit_of_measurement", "")).strip().lower()
    if "gbp" in unit or "£" in unit or (not ("p/" in unit or unit == "p") and raw < 5.0):
        return round(raw * 100.0, 3)
    return round(raw, 3)


def extract_free_energy_sessions(
    coordinator: GridIQCoordinator,
) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Extract all active/upcoming Free Energy / Power Up windows from calendar + event entities."""
    seen: set[tuple[datetime.datetime, datetime.datetime]] = set()

    def _ingest_list(raw_list: Any) -> None:
        if isinstance(raw_list, str):
            try:
                raw_list = json.loads(raw_list)
            except ValueError:
                return
        if not isinstance(raw_list, list):
            return
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            st = parse_local_naive(item.get("start") or item.get("start_time"))
            et = parse_local_naive(item.get("end") or item.get("end_time"))
            if st and et and st < et:
                seen.add((st, et))

    # 1. Calendar entity attributes (standard HA + custom calendars)
    _ingest_list(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "sessions", None))
    _ingest_list(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "events", None))
    st_single = parse_local_naive(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "start_time"))
    et_single = parse_local_naive(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "end_time"))
    if st_single and et_single and st_single < et_single:
        seen.add((st_single, et_single))

    # 2. Companion BottlecapDave event.*_octoplus_power_up_events (catches stacked Happy Hours)
    cal_eid = coordinator.get_entity_id(CONF_FREE_ENERGY_CALENDAR) or ""
    if cal_eid.startswith("calendar."):
        base = cal_eid[len("calendar.") :]
        companion_eids = [f"event.{base}_events"]
        if "octoplus_free_electricity_session" in base:
            companion_eids.append(
                f"event.{base.replace('octoplus_free_electricity_session', 'octoplus_power_up')}_events"
            )
        for comp_eid in companion_eids:
            comp_st = coordinator.hass.states.get(comp_eid)
            if comp_st is not None:
                _ingest_list(comp_st.attributes.get("events"))
                _ingest_list(comp_st.attributes.get("sessions"))

    return sorted(seen, key=lambda span: span[0])


def values_match(
    a: Any, b: Any, *, tol: float = 0.0, is_str: bool = False
) -> bool:
    """Compare two hardware values with numeric tolerance or case-insensitive string equality."""
    if a is None or b is None:
        return False
    if is_str:
        return str(a).strip().lower() == str(b).strip().lower()
    try:
        return abs(float(a) - float(b)) <= tol
    except (ValueError, TypeError):
        return str(a).strip().lower() == str(b).strip().lower()


def reconcile_baseline_field(
    current: Any,
    original: Any,
    last_written: Any,
    *,
    tol: float = 0.0,
    is_str: bool = False,
) -> str:
    """Classify a pending baseline field as 'offline', 'clear_ok', 'clear_user_changed', or 'rewrite'.

    - current is None -> 'offline' (device unavailable/unknown; retain baseline and retry)
    - current == original -> 'clear_ok' (restore confirmed; clear saved field)
    - last_written is known and current != last_written -> 'clear_user_changed' (user edited it; leave untouched & clear)
    - otherwise -> 'rewrite' (still at GridIQ's last written value, or legacy baseline without last_written)
    """
    if current is None:
        return "offline"
    if original is not None and values_match(current, original, tol=tol, is_str=is_str):
        return "clear_ok"
    if last_written is not None and not values_match(
        current, last_written, tol=tol, is_str=is_str
    ):
        return "clear_user_changed"
    return "rewrite"


def is_boost_dispatch_source(source: Any) -> bool:
    """Return True if a Kraken dispatch source represents full-rate Boost/Bump or Test charging."""
    low = str(source or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in ("bump", "boost", "test-charge", "test_charge"))


def _find_eon_next_companion_states(
    hass: Any, slot_eid: str
) -> tuple[Any | None, Any | None]:
    """Locate companion E.ON Next Home `next_dispatch_start` (slots) & `cheap_rate` entities."""
    low_slot = str(slot_eid or "").lower()
    slot_is_eon = "eon_next" in low_slot or "e_on_next" in low_slot or "slot_active" in low_slot
    ent_reg = None
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        if ent_reg is not None:
            slot_ent = ent_reg.async_get(slot_eid)
            if slot_ent is not None and getattr(slot_ent, "platform", None) == "eon_next_home":
                slot_is_eon = True
    except Exception:  # noqa: BLE001
        ent_reg = None

    if not slot_is_eon:
        return None, None

    window_start_st = None
    cheap_rate_st = None

    if ent_reg is not None:
        for entry in ent_reg.entities.values():
            if getattr(entry, "platform", None) != "eon_next_home":
                continue
            uid = str(getattr(entry, "unique_id", "") or "").lower()
            eid = str(getattr(entry, "entity_id", "") or "")
            if entry.domain == "sensor" and uid.endswith("_next_dispatch_start") and "fleet_" not in uid:
                st = hass.states.get(eid)
                if st is not None:
                    window_start_st = st
            elif entry.domain == "binary_sensor" and uid.endswith("_electricity_cheap_rate"):
                st = hass.states.get(eid)
                if st is not None:
                    cheap_rate_st = st

    if window_start_st is None:
        for st in hass.states.async_all("sensor"):
            eid_l = str(st.entity_id).lower()
            attrs = st.attributes if isinstance(st.attributes, dict) else {}
            if isinstance(attrs.get("slots"), list) and (
                "smart_charge_window_start" in eid_l
                or "next_dispatch_start" in eid_l
                or (("eon_next" in eid_l or "e_on_next" in eid_l) and "slot_count" in attrs)
            ):
                window_start_st = st
                break

    if cheap_rate_st is None:
        for st in hass.states.async_all("binary_sensor"):
            eid_l = str(st.entity_id).lower()
            attrs = st.attributes if isinstance(st.attributes, dict) else {}
            if eid_l.endswith("_cheap_rate") and "reason" in attrs and (
                "eon_next" in eid_l or "e_on_next" in eid_l
            ):
                cheap_rate_st = st
                break

    return window_start_st, cheap_rate_st


def get_supplier_smart_slots(
    coordinator: Any,
    now: datetime.datetime | None = None,
) -> tuple[bool, bool, list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Read supplier smart-slot telemetry across Octopus, EDF, and E.ON Next Home.

    - Merges companion E.ON Next Home `smart_charge_window_start` (`slots` attribute) when the
      mapped binary sensor only exposes `current_slot_end` / `next_slot_start`.
    - Excludes full-rate Boost / Bump / Test dispatches (`source` containing `bump`/`boost`/`test-charge`)
      and honors E.ON Next Home's `cheap_rate` sensor so a manual Boost never triggers cheap-rate
      house-battery charging or billing.

    Returns (has_sensor, smart_slot_active, planned_smart_slots, completed_slots, is_boost_only).
    """
    from ..const import CONF_SMART_SLOT_SENSOR

    eid = coordinator.get_entity_id(CONF_SMART_SLOT_SENSOR)
    if not eid:
        return False, False, [], [], False
    st = coordinator.hass.states.get(eid)
    if st is None:
        return True, False, [], [], False

    raw_on = str(st.state).strip().lower() == "on"
    attrs = st.attributes if isinstance(st.attributes, dict) else {}
    now_naive = (
        now.replace(tzinfo=None)
        if now is not None
        else dt_util.now().replace(tzinfo=None)
    )

    def _clean(raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            start = item.get("start") or item.get("valid_from")
            end = item.get("end") or item.get("valid_to")
            if start and end:
                out.append(
                    {
                        "start": start.isoformat() if isinstance(start, datetime.datetime) else str(start),
                        "end": end.isoformat() if isinstance(end, datetime.datetime) else str(end),
                        "source": str(item.get("source") or "smart-charge"),
                    }
                )
        return out

    raw_planned = _clean(
        attrs.get("planned_dispatches")
        or attrs.get("plannedDispatches")
        or attrs.get("slots")
        or attrs.get("dispatches")
    )
    completed = _clean(
        attrs.get("completed_dispatches") or attrs.get("completedDispatches")
    )

    win_start_st, cheap_rate_st = _find_eon_next_companion_states(coordinator.hass, eid)
    if not raw_planned and win_start_st is not None and isinstance(win_start_st.attributes, dict):
        raw_planned = _clean(win_start_st.attributes.get("slots"))

    planned_smart = [s for s in raw_planned if not is_boost_dispatch_source(s.get("source"))]

    smart_slot_active = raw_on
    is_boost_only = False

    if raw_on:
        # 1. Companion E.ON Next Home `cheap_rate` sensor is OFF during full-rate Boost slots
        if cheap_rate_st is not None:
            cr_state = str(cheap_rate_st.state).strip().lower()
            if cr_state == "off":
                smart_slot_active = False
                is_boost_only = True

        # 2. Explicit slot source check: if slots cover `now` and ALL covering slots are Boost/Bump/Test
        if smart_slot_active and raw_planned:
            covering_smart = False
            covering_boost = False
            for slot in raw_planned:
                s_dt = parse_local_naive(slot.get("start"))
                e_dt = parse_local_naive(slot.get("end"))
                if s_dt and e_dt and s_dt <= now_naive < e_dt:
                    if is_boost_dispatch_source(slot.get("source")):
                        covering_boost = True
                    else:
                        covering_smart = True
            if covering_boost and not covering_smart:
                smart_slot_active = False
                is_boost_only = True

    return True, smart_slot_active, planned_smart, completed, is_boost_only


def is_supplier_smart_slot_sensor_on(
    coordinator: Any, now: datetime.datetime | None = None
) -> bool:
    """Return True if CONF_SMART_SLOT_SENSOR is ON for a genuine cheap smart slot (never Boost)."""
    has_s, active, _, _, _ = get_supplier_smart_slots(coordinator, now=now)
    return bool(has_s and active)


def extract_upcoming_smart_slot_starts(
    coordinator: Any,
) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Return sorted local-naive (start_dt, end_dt) smart-slot spans (Boost slots excluded)."""
    from ..const import CONF_SMART_SLOT_SENSOR

    eid = coordinator.get_entity_id(CONF_SMART_SLOT_SENSOR)
    if not eid:
        return []
    st = coordinator.hass.states.get(eid)
    if st is None or not isinstance(st.attributes, dict):
        return []
    attrs = st.attributes
    seen: set[tuple[datetime.datetime, datetime.datetime]] = set()

    _, _, planned_smart, _, _ = get_supplier_smart_slots(coordinator)
    for item in planned_smart:
        s_dt = parse_local_naive(item.get("start"))
        e_dt = parse_local_naive(item.get("end"))
        if s_dt and e_dt and s_dt < e_dt:
            seen.add((s_dt, e_dt))

    if not seen:
        ns = parse_local_naive(attrs.get("next_start"))
        ne = parse_local_naive(attrs.get("next_end"))
        if ns and ne and ns < ne:
            seen.add((ns, ne))
        else:
            # E.ON Next Home `EonNextSlotActiveBinarySensor` exposes `next_slot_start`
            ns_eon = parse_local_naive(attrs.get("next_slot_start"))
            if ns_eon is not None:
                # Only use bare `next_slot_start` fallback when companion slots did not mark it as Boost
                win_start_st, _ = _find_eon_next_companion_states(coordinator.hass, eid)
                has_explicit_slots = bool(
                    win_start_st is not None
                    and isinstance(win_start_st.attributes, dict)
                    and isinstance(win_start_st.attributes.get("slots"), list)
                    and len(win_start_st.attributes.get("slots") or []) > 0
                )
                if not has_explicit_slots:
                    seen.add((ns_eon, ns_eon + datetime.timedelta(minutes=30)))

    return sorted(seen, key=lambda span: span[0])


def _get_smart_slot_verify_rt(coordinator: Any) -> dict[str, Any]:
    rt = getattr(coordinator, "_smart_slot_verify_rt", None)
    if not isinstance(rt, dict):
        rt = {
            "slot_id": "",
            "verified_slot_id": "",
            "verified_until": "",
            "draw_started_ts": None,
            "last_status": "idle",
        }
        coordinator._smart_slot_verify_rt = rt
    return rt


def evaluate_smart_slot_verification(
    coordinator: Any,
    now: datetime.datetime,
    *,
    ev_power_kw: float,
    smart_slot_active: bool,
    is_scheduled_offpeak: bool,
    handshake_active: bool = False,
    smart_cap_reached: bool = False,
) -> dict[str, Any]:
    """Verify real EV charging draw (>= 0.5 kW for 60s) inside each 30-min daytime smart slot."""
    from ..const import (
        CONF_EV_POWER,
        CONF_SMART_SLOT_VERIFY_EV_DRAW,
        DEFAULT_SMART_SLOT_VERIFY_EV_DRAW,
        SMART_SLOT_VERIFY_DURATION_SEC,
        SMART_SLOT_VERIFY_MIN_EV_KW,
    )

    now_naive = now.replace(tzinfo=None) if now.tzinfo is not None else now
    slot_start = now_naive.replace(minute=(now_naive.minute // 30) * 30, second=0, microsecond=0)
    slot_end = slot_start + datetime.timedelta(minutes=30)
    slot_id = slot_start.strftime("%Y-%m-%d %H:%M")
    slot_window = f"{slot_start.strftime('%H:%M')}–{slot_end.strftime('%H:%M')}"
    verified_until = slot_end.strftime("%H:%M")

    rt = _get_smart_slot_verify_rt(coordinator)
    prev_slot_id = str(rt.get("slot_id") or "")
    prev_verified_id = str(rt.get("verified_slot_id") or "")
    prev_status = str(rt.get("last_status") or "idle")
    boundary_reset = False

    if prev_slot_id and prev_slot_id != slot_id:
        rt["draw_started_ts"] = None
        if prev_verified_id and prev_verified_id != slot_id:
            rt["verified_slot_id"] = ""
            rt["verified_until"] = ""
            boundary_reset = True
    rt["slot_id"] = slot_id

    verify_cfg = bool(
        coordinator.config.get(
            CONF_SMART_SLOT_VERIFY_EV_DRAW, DEFAULT_SMART_SLOT_VERIFY_EV_DRAW
        )
    )
    has_ev_power_sensor = bool(coordinator.get_entity_id(CONF_EV_POWER))
    verify_active = bool(verify_cfg and has_ev_power_sensor)
    ev_kw = round(max(0.0, float(ev_power_kw or 0.0)), 2)

    def _finish(
        *,
        status: str,
        verified: bool,
        can_charge_battery: bool,
        confirm_remaining: int,
        reason: str,
        handshake_ignored: bool = False,
        latched_until: str | None = None,
    ) -> dict[str, Any]:
        status_changed = status != prev_status
        rt["last_status"] = status
        payload = {
            "status": status,
            "verified": verified,
            "can_charge_battery": can_charge_battery,
            "verify_enabled": verify_active,
            "verify_setting": verify_cfg,
            "has_ev_power_sensor": has_ev_power_sensor,
            "slot_id": slot_id,
            "slot_window": slot_window,
            "verified_until": latched_until,
            "ev_power_kw": ev_kw,
            "min_ev_kw": SMART_SLOT_VERIFY_MIN_EV_KW,
            "confirm_duration_sec": int(SMART_SLOT_VERIFY_DURATION_SEC),
            "confirm_seconds_remaining": int(max(0, confirm_remaining)),
            "handshake_ignored": handshake_ignored,
            "boundary_reset": boundary_reset,
            "status_changed": status_changed,
            "reason": reason,
        }
        coordinator.data["smart_slot_verification"] = payload
        return payload

    if is_scheduled_offpeak or not smart_slot_active:
        rt["draw_started_ts"] = None
        latched_here = str(rt.get("verified_slot_id") or "") == slot_id
        return _finish(
            status="idle",
            verified=latched_here,
            can_charge_battery=False,
            confirm_remaining=0,
            latched_until=verified_until if latched_here else None,
            reason=(
                "Standard scheduled off-peak window active."
                if is_scheduled_offpeak
                else "No daytime supplier smart slot active."
            ),
        )

    if smart_cap_reached:
        rt["draw_started_ts"] = None
        return _finish(
            status="cap_reached",
            verified=False,
            can_charge_battery=False,
            confirm_remaining=0,
            reason=(
                f"Supplier smart-slot allowance cap reached during {slot_window} — "
                "peak rate applies; holding house battery instead of grid-charging."
            ),
        )

    if not verify_active:
        return _finish(
            status="trusted",
            verified=True,
            can_charge_battery=True,
            confirm_remaining=0,
            latched_until=verified_until,
            reason=(
                f"Supplier smart slot {slot_window} trusted directly "
                f"({'EV draw verification disabled' if not verify_cfg else 'no EV power sensor configured'})."
            ),
        )

    if str(rt.get("verified_slot_id") or "") == slot_id:
        return _finish(
            status="verified",
            verified=True,
            can_charge_battery=True,
            confirm_remaining=0,
            latched_until=verified_until,
            reason=(
                f"Supplier smart slot verified for {slot_window} "
                f"(EV draw confirmed; cheap off-peak rate locked until {verified_until})."
            ),
        )

    if handshake_active:
        rt["draw_started_ts"] = None
        return _finish(
            status="waiting",
            verified=False,
            can_charge_battery=False,
            confirm_remaining=int(SMART_SLOT_VERIFY_DURATION_SEC),
            handshake_ignored=True,
            reason=(
                f"Supplier smart slot active ({slot_window}), ignoring 8s EV plug-in wake pulse — "
                f"waiting for sustained EV draw (>= {SMART_SLOT_VERIFY_MIN_EV_KW:.1f} kW for "
                f"{int(SMART_SLOT_VERIFY_DURATION_SEC)}s) before charging house battery."
            ),
        )

    if ev_kw >= SMART_SLOT_VERIFY_MIN_EV_KW:
        now_ts = now_naive.timestamp()
        if rt.get("draw_started_ts") is None:
            rt["draw_started_ts"] = now_ts
        elapsed = max(0.0, now_ts - float(rt["draw_started_ts"]))
        if elapsed >= SMART_SLOT_VERIFY_DURATION_SEC:
            rt["verified_slot_id"] = slot_id
            rt["verified_until"] = verified_until
            return _finish(
                status="verified",
                verified=True,
                can_charge_battery=True,
                confirm_remaining=0,
                latched_until=verified_until,
                reason=(
                    f"Supplier smart slot verified for {slot_window} "
                    f"(EV drawing {ev_kw:.1f} kW confirmed for {int(SMART_SLOT_VERIFY_DURATION_SEC)}s; "
                    f"cheap off-peak rate locked until {verified_until})."
                ),
            )
        rem = max(1, int(round(SMART_SLOT_VERIFY_DURATION_SEC - elapsed)))
        return _finish(
            status="confirming",
            verified=False,
            can_charge_battery=False,
            confirm_remaining=rem,
            reason=(
                f"Supplier smart slot active ({slot_window}), EV drawing {ev_kw:.1f} kW — "
                f"staying On-Grid and confirming for {rem}s more before charging house battery."
            ),
        )

    rt["draw_started_ts"] = None
    reset_prefix = (
        f"New 30-min slot {slot_window} started — "
        if boundary_reset
        else f"Supplier smart slot active ({slot_window}) — "
    )
    return _finish(
        status="waiting",
        verified=False,
        can_charge_battery=False,
        confirm_remaining=int(SMART_SLOT_VERIFY_DURATION_SEC),
        reason=(
            f"{reset_prefix}staying On-Grid and waiting for confirmed EV draw "
            f"(>= {SMART_SLOT_VERIFY_MIN_EV_KW:.1f} kW for {int(SMART_SLOT_VERIFY_DURATION_SEC)}s) "
            "before charging house battery."
        ),
    )


def is_smart_slot_verified_for_billing(
    coordinator: Any, now: datetime.datetime
) -> bool:
    """Return True if a daytime smart slot should be billed at off-peak in this 30-min block."""
    from ..const import (
        CONF_EV_POWER,
        CONF_SMART_SLOT_VERIFY_EV_DRAW,
        DEFAULT_SMART_SLOT_VERIFY_EV_DRAW,
    )

    ev_attrs = coordinator.data.get("ev_status_attrs")
    if isinstance(ev_attrs, dict) and ev_attrs.get("smart_slot_cap_reached"):
        return False

    verify_cfg = bool(
        coordinator.config.get(
            CONF_SMART_SLOT_VERIFY_EV_DRAW, DEFAULT_SMART_SLOT_VERIFY_EV_DRAW
        )
    )
    has_ev_power_sensor = bool(coordinator.get_entity_id(CONF_EV_POWER))
    if not verify_cfg or not has_ev_power_sensor:
        return True

    now_naive = now.replace(tzinfo=None) if now.tzinfo is not None else now
    slot_start = now_naive.replace(minute=(now_naive.minute // 30) * 30, second=0, microsecond=0)
    slot_id = slot_start.strftime("%Y-%m-%d %H:%M")
    rt = getattr(coordinator, "_smart_slot_verify_rt", None)
    if isinstance(rt, dict) and str(rt.get("verified_slot_id") or "") == slot_id:
        return True
    return False
