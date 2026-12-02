"""Shared parsing and forecast extraction helpers for GridIQ engines."""

from __future__ import annotations

import datetime
import json
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_FREE_ENERGY_CALENDAR,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator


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


def extract_solcast_hourly(
    coordinator: GridIQCoordinator,
    conf_key: str = CONF_SOLCAST_TODAY,
    apply_local_damping: bool = True,
) -> list[float]:
    """Extract 24 hourly PV kWh estimates from Solcast sensor attributes."""
    hourly = [0.0] * 24
    raw_hourly = coordinator.get_attr(conf_key, "detailedHourly", None)
    if isinstance(raw_hourly, list) and raw_hourly:
        for h in range(min(24, len(raw_hourly))):
            slot = raw_hourly[h]
            if isinstance(slot, dict):
                hourly[h] = float(slot.get("pv_estimate", 0.0) or 0.0)
    else:
        raw_half = coordinator.get_attr(conf_key, "detailedForecast", None)
        if isinstance(raw_half, list) and raw_half:
            for slot in raw_half:
                if not isinstance(slot, dict):
                    continue
                dt_obj = parse_local_naive(slot.get("period_start"))
                if dt_obj is not None and 0 <= dt_obj.hour < 24:
                    hourly[dt_obj.hour] += float(slot.get("pv_estimate", 0.0) or 0.0) / 2.0

    # Apply learned local damping multipliers when API write-back is disabled
    if apply_local_damping and not coordinator.controls.get("damping_write_enable", False):
        factors = coordinator.storage.data.get("solar_damping_factors", [1.0] * 24)
        if isinstance(factors, list) and len(factors) == 24:
            hourly = [round(hourly[h] * float(factors[h]), 4) for h in range(24)]

    return hourly


def extract_solcast_matrix(coordinator: GridIQCoordinator) -> dict[str, float]:
    """Build an ISO-hour keyed map of PV generation (kW) across Today and Tomorrow."""
    matrix: dict[str, float] = {}
    factors = coordinator.storage.data.get("solar_damping_factors", [1.0] * 24)
    apply_local = not coordinator.controls.get("damping_write_enable", False)

    for conf_key in (CONF_SOLCAST_TODAY, CONF_SOLCAST_TOMORROW):
        detailed = coordinator.get_attr(conf_key, "detailedForecast", None)
        if isinstance(detailed, list) and detailed:
            for slot in detailed:
                if not isinstance(slot, dict):
                    continue
                dt_obj = parse_local_naive(slot.get("period_start"))
                if dt_obj is None:
                    continue
                hr_key = dt_obj.replace(minute=0, second=0, microsecond=0).isoformat()
                val = float(slot.get("pv_estimate", 0.0) or 0.0) / 2.0
                if apply_local and len(factors) == 24:
                    val *= float(factors[dt_obj.hour])
                matrix[hr_key] = matrix.get(hr_key, 0.0) + val
            continue

        raw_hourly = coordinator.get_attr(conf_key, "detailedHourly", None)
        if isinstance(raw_hourly, list) and raw_hourly:
            for slot in raw_hourly:
                if not isinstance(slot, dict):
                    continue
                dt_obj = parse_local_naive(slot.get("period_start"))
                if dt_obj is None:
                    continue
                hr_key = dt_obj.replace(minute=0, second=0, microsecond=0).isoformat()
                val = float(slot.get("pv_estimate", 0.0) or 0.0)
                if apply_local and len(factors) == 24:
                    val *= float(factors[dt_obj.hour])
                matrix[hr_key] = val

    return matrix


def extract_rates_lookup(
    coordinator: GridIQCoordinator, conf_key: str
) -> dict[datetime.datetime, float]:
    """Parse half-hourly rate slots into {local_naive_dt: pence_inc_vat}."""
    lookup: dict[datetime.datetime, float] = {}
    raw_slots = coordinator.get_attr(conf_key, "results", None)
    if not raw_slots:
        raw_slots = coordinator.get_attr(conf_key, "rates", [])
    if not isinstance(raw_slots, list):
        return lookup

    for slot in raw_slots:
        if not isinstance(slot, dict):
            continue
        dt_obj = parse_local_naive(slot.get("valid_from") or slot.get("start"))
        if dt_obj is not None:
            key = dt_obj.replace(second=0, microsecond=0)
            lookup[key] = float(slot.get("value_inc_vat", 0.0) or 0.0)
    return lookup


def extract_free_energy_sessions(
    coordinator: GridIQCoordinator,
) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Extract active/upcoming Free Energy windows from the mapped calendar entity."""
    sessions: list[tuple[datetime.datetime, datetime.datetime]] = []
    raw_sess = coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "sessions", None)
    if isinstance(raw_sess, str):
        try:
            raw_sess = json.loads(raw_sess)
        except ValueError:
            raw_sess = None

    if isinstance(raw_sess, list):
        for item in raw_sess:
            if not isinstance(item, dict):
                continue
            st = parse_local_naive(item.get("start"))
            et = parse_local_naive(item.get("end"))
            if st and et and st < et:
                sessions.append((st, et))

    if not sessions:
        st = parse_local_naive(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "start_time"))
        et = parse_local_naive(coordinator.get_attr(CONF_FREE_ENERGY_CALENDAR, "end_time"))
        if st and et and st < et:
            sessions.append((st, et))

    return sessions
