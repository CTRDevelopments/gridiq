"""Per-String Solar Learning & Independent String Fault Warnings ('String Doctor').

Learns two complementary baselines for each configured MPPT string (up to 8 strings):
1. Sky-Position Clear-Sky Profile (12 azimuth x 4 elevation = 48 cells, 12-68 deg elevation):
   Captures each string's unique pitch, orientation, and normal seasonal horizon shading
   without letting a sudden fault drag its own baseline down.
2. Sibling-String Ratio Matrix (12 azimuth bins, 60 deg E -> 300 deg W):
   Compares each string against the median of its peers in comparable units (% rated, W/panel,
   or kW). Because clouds dim every string together while a tripped DC isolator, blown fuse,
   failed optimizer, or new tree shadow hits only one string, sibling comparison catches
   single-string faults even on partly cloudy days.

Built-in false-positive guards automatically pause fault tracking during:
- Sun elevation below 12 deg (dawn/dusk/horizon clutter)
- Frost or snow risk (outdoor temperature below 1.0 C)
- Active export curtailment, DC clipping, or negative import/export prices
- Very low fleet solar output (< 0.15 kW total)
"""

from __future__ import annotations

import datetime
import logging
import statistics
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_BATTERY_SOC,
    CONF_HEALTH_PV_DROP_PCT,
    CONF_OUTDOOR_TEMP,
    CONF_WEATHER_ENTITY,
    DEFAULT_HEALTH_PV_DROP_PCT,
)
from .pv_strings import _read_entity_power_kw, get_configured_pv_strings
from .solar_damping import _approx_sun_position, _bin_index, _read_ha_sun_coords

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

# 12 azimuth bins (60 E -> 300 W, 20 deg width) x 4 elevation bins (12 -> 68 deg, 14 deg width) = 48 cells
STRING_AZ_EDGES: tuple[float, ...] = (
    60.0, 80.0, 100.0, 120.0, 140.0, 160.0, 180.0, 200.0, 220.0, 240.0, 260.0, 280.0, 300.0
)
STRING_AZ_LABELS: list[str] = [
    "60–80°", "80–100°", "100–120°", "120–140°", "140–160°", "160–180°",
    "180–200°", "200–220°", "220–240°", "240–260°", "260–280°", "280–300°",
]
STRING_EL_EDGES: tuple[float, ...] = (12.0, 26.0, 40.0, 54.0, 68.0)
STRING_EL_LABELS: list[str] = ["12–26°", "26–40°", "40–54°", "54–68°"]
TOTAL_SKY_CELLS = (len(STRING_AZ_EDGES) - 1) * (len(STRING_EL_EDGES) - 1)  # 48

MIN_SUN_ELEVATION_DEG = 12.0
FROST_GUARD_TEMP_C = 1.0
MIN_FLEET_PV_KW = 0.15
MIN_FAULT_DURATION_SEC = 90.0 * 60.0  # 90 minutes continuous underperformance
RECOVERY_CLEAR_SAMPLES = 2
MIN_READY_DAYS = 3
MIN_READY_SAMPLES_FAST = 6
MIN_READY_DAYS_FAST = 2
_MAX_STORED_DATES = 30
_OUTLIER_POISON_RATIO = 0.55


def _get_store(coordinator: GridIQCoordinator) -> dict[str, Any]:
    raw = coordinator.storage.data.get("pv_string_doctor")
    if not isinstance(raw, dict):
        raw = {}
        coordinator.storage.data["pv_string_doctor"] = raw
    return raw


def _default_string_record(name: str = "") -> dict[str, Any]:
    return {
        "name": name,
        "learned_days": [],
        "total_samples": 0,
        "sky_cells": {},       # "az:el" -> {"baseline_w": float, "samples": int, "days": [str]}
        "az_ratios": {},       # "az" -> {"ratio": float, "samples": int, "days": [str]}
        "underperf_since_ts": None,
        "underperf_samples": 0,
        "underperf_drop_pct": None,
        "underperf_mode": None,
        "underperf_peer_name": None,
        "underperf_expected_val": None,
        "underperf_expected_unit": "",
        "recovery_samples": 0,
        "fault_active": False,
        "last_status": "learning",
        "last_drop_pct": None,
        "last_mode": None,
        "last_expected_val": None,
        "last_expected_unit": "",
        "last_peer_name": None,
        "last_guard_reason": None,
        "last_updated_iso": None,
    }


def _get_string_record(store: dict[str, Any], power_entity: str, name: str) -> dict[str, Any]:
    rec = store.get(power_entity)
    if not isinstance(rec, dict):
        rec = _default_string_record(name)
        store[power_entity] = rec
    else:
        for k, v in _default_string_record(name).items():
            rec.setdefault(k, v)
        if name:
            rec["name"] = name
    return rec


def _peek_string_record(store: dict[str, Any], power_entity: str, name: str) -> dict[str, Any]:
    """Read-only lookup that never inserts missing records back into storage."""
    rec = store.get(power_entity)
    if not isinstance(rec, dict):
        return _default_string_record(name)
    out = _default_string_record(name)
    out.update(rec)
    if name:
        out["name"] = name
    return out


def _get_sun_position(
    coordinator: GridIQCoordinator, now_dt: datetime.datetime
) -> tuple[float, float]:
    az, el = _read_ha_sun_coords(coordinator)
    if az is not None and el is not None:
        return az, el
    lat = 52.85
    lon = -1.55
    cfg_obj = getattr(coordinator.hass, "config", None)
    if cfg_obj is not None:
        try:
            if getattr(cfg_obj, "latitude", None) is not None:
                lat = float(cfg_obj.latitude)
            if getattr(cfg_obj, "longitude", None) is not None:
                lon = float(cfg_obj.longitude)
        except (TypeError, ValueError):
            pass
    return _approx_sun_position(now_dt, lat_deg=lat, lon_deg=lon)


def _read_outdoor_temp_c(coordinator: GridIQCoordinator) -> float | None:
    eid = coordinator.get_entity_id(CONF_OUTDOOR_TEMP) if hasattr(coordinator, "get_entity_id") else coordinator.config.get(CONF_OUTDOOR_TEMP)
    if eid:
        st = coordinator.hass.states.get(str(eid))
        if st is not None and str(st.state).strip().lower() not in ("unknown", "unavailable", "none", ""):
            try:
                return float(st.state)
            except (TypeError, ValueError):
                pass
    w_eid = coordinator.get_entity_id(CONF_WEATHER_ENTITY) if hasattr(coordinator, "get_entity_id") else coordinator.config.get(CONF_WEATHER_ENTITY)
    if w_eid:
        st = coordinator.hass.states.get(str(w_eid))
        if st is not None and isinstance(getattr(st, "attributes", None), dict):
            raw_t = st.attributes.get("temperature")
            if raw_t is not None:
                try:
                    return float(raw_t)
                except (TypeError, ValueError):
                    pass
    return None


def _get_drop_threshold_pct(coordinator: GridIQCoordinator) -> float:
    try:
        val = float(coordinator.config.get(CONF_HEALTH_PV_DROP_PCT, DEFAULT_HEALTH_PV_DROP_PCT))
    except (TypeError, ValueError):
        val = float(DEFAULT_HEALTH_PV_DROP_PCT)
    return max(20.0, min(80.0, val))


def _check_environment_guards(
    coordinator: GridIQCoordinator,
    *,
    sun_el: float,
    total_pv_kw: float,
    inverter_offline: bool = False,
) -> str | None:
    """Return short guard reason string if learning/fault checks should pause, else None."""
    if inverter_offline:
        return "Inverter Offline"
    if sun_el < MIN_SUN_ELEVATION_DEG:
        return f"Low Sun ({sun_el:.0f}°)"
    temp_c = _read_outdoor_temp_c(coordinator)
    if temp_c is not None and temp_c < FROST_GUARD_TEMP_C:
        return f"Frost / Snow Risk ({temp_c:.1f}°C)"

    disp = coordinator.data.get("dispatcher_attrs") or {}
    reason_code = str(disp.get("decision_reason_code") or "").lower()
    if any(tok in reason_code for tok in ("curtail", "clip", "neg_export")):
        return "Export Curtailment / Clipping"

    imp_gbp = coordinator.data.get("active_import_rate_gbp")
    exp_gbp = coordinator.data.get("active_export_rate_gbp")
    if (exp_gbp is not None and float(exp_gbp) < 0.0) or (imp_gbp is not None and float(imp_gbp) < 0.0):
        return "Negative Tariff Rate"

    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    if float(sim_attrs.get("clipped_solar_48h_kwh") or 0.0) > 0.25:
        soc_now = (
            coordinator.get_float_or_none(CONF_BATTERY_SOC)
            if hasattr(coordinator, "get_float_or_none")
            else None
        )
        if soc_now is not None and soc_now >= 95.0:
            return "Battery Full / Clipping"

    if total_pv_kw < MIN_FLEET_PV_KW:
        return "Low Solar Output"
    return None


def _resolve_peer_unit(strings: list[dict[str, Any]]) -> tuple[str, float]:
    """Choose fair common comparison unit across strings: ('% rated'|'W/p'|'kW', min_peer_val)."""
    if len(strings) >= 2 and all(int(s.get("panels") or 0) > 0 and int(s.get("panel_wp") or 0) > 0 for s in strings):
        return "% rated", 10.0
    if len(strings) >= 2 and all(int(s.get("panels") or 0) > 0 for s in strings):
        return "W/p", 45.0
    return "kW", 0.25


def _string_unit_value(row: dict[str, Any], unit: str) -> float:
    p_w = float(row.get("power_w") or (float(row.get("power_kw") or 0.0) * 1000.0))
    panels = int(row.get("panels") or 0)
    wp = int(row.get("panel_wp") or 0)
    if unit == "% rated" and panels > 0 and wp > 0:
        return min(130.0, (p_w / float(panels * wp)) * 100.0)
    if unit == "W/p" and panels > 0:
        return p_w / float(panels)
    return p_w / 1000.0


def _sky_unit_value(row: dict[str, Any]) -> tuple[float, str, float]:
    """Return (val, unit_label, min_valid_val) for Layer 1 per-string clear-sky profile."""
    p_w = float(row.get("power_w") or (float(row.get("power_kw") or 0.0) * 1000.0))
    panels = int(row.get("panels") or 0)
    if panels > 0:
        return p_w / float(panels), "W/p", 35.0
    return p_w / 1000.0, "kW", 0.20


def _record_day(date_list: list[str], date_str: str) -> list[str]:
    if date_str not in date_list:
        date_list.append(date_str)
    return date_list[-_MAX_STORED_DATES:]


def _clear_pending_fault(rec: dict[str, Any]) -> None:
    rec["underperf_since_ts"] = None
    rec["underperf_samples"] = 0
    rec["underperf_drop_pct"] = None
    rec["underperf_mode"] = None
    rec["underperf_peer_name"] = None
    rec["underperf_expected_val"] = None
    rec["underperf_expected_unit"] = ""


def _is_bucket_ready(samples: int, days_count: int) -> bool:
    return days_count >= MIN_READY_DAYS or (
        samples >= MIN_READY_SAMPLES_FAST and days_count >= MIN_READY_DAYS_FAST
    )


def update_pv_string_doctor_sample(
    coordinator: GridIQCoordinator,
    *,
    now_dt: datetime.datetime | None = None,
    now_ts: float | None = None,
    inverter_offline: bool = False,
) -> dict[str, Any]:
    """Ingest one live PV string sample, refine sky/sibling profiles, and update fault timers."""
    strings = get_configured_pv_strings(coordinator.config)
    if not strings:
        return {"count": 0, "guard_reason": "No Strings", "active_faults": 0}

    dt_now = (now_dt or dt_util.now()).replace(tzinfo=None)
    ts = time.time() if now_ts is None else float(now_ts)
    date_str = dt_now.strftime("%Y-%m-%d")
    store = _get_store(coordinator)

    rows: list[dict[str, Any]] = []
    total_pv_kw = 0.0
    for s in strings:
        p_kw = _read_entity_power_kw(coordinator.hass, s["power_entity"])
        total_pv_kw += p_kw
        rows.append({**s, "power_kw": p_kw, "power_w": p_kw * 1000.0})

    sun_az, sun_el = _get_sun_position(coordinator, dt_now)
    guard_reason = _check_environment_guards(
        coordinator,
        sun_el=sun_el,
        total_pv_kw=total_pv_kw,
        inverter_offline=inverter_offline,
    )

    if guard_reason is not None:
        if sun_el < MIN_SUN_ELEVATION_DEG or inverter_offline:
            for r in rows:
                rec = _get_string_record(store, r["power_entity"], r["name"])
                _clear_pending_fault(rec)
                rec["recovery_samples"] = 0
                rec["last_guard_reason"] = guard_reason
                if not rec.get("fault_active"):
                    rec["last_status"] = "paused"
        else:
            for r in rows:
                rec = _get_string_record(store, r["power_entity"], r["name"])
                rec["last_guard_reason"] = guard_reason
                if not rec.get("fault_active"):
                    rec["last_status"] = "paused"
        return {
            "count": len(rows),
            "guard_reason": guard_reason,
            "active_faults": sum(
                1 for r in rows if _peek_string_record(store, r["power_entity"], r["name"]).get("fault_active")
            ),
        }

    az_idx = _bin_index(sun_az, STRING_AZ_EDGES)
    el_idx = _bin_index(sun_el, STRING_EL_EDGES)
    if az_idx is None or el_idx is None:
        return {"count": len(rows), "guard_reason": f"Sun Out of Arc ({sun_az:.0f}°/{sun_el:.0f}°)", "active_faults": 0}

    drop_thresh = _get_drop_threshold_pct(coordinator)
    clear_thresh = max(15.0, drop_thresh - 15.0)
    peer_unit, min_peer_val = _resolve_peer_unit(rows)
    peer_vals = [_string_unit_value(r, peer_unit) for r in rows]
    cell_key = f"{az_idx}:{el_idx}"
    az_key = str(az_idx)
    active_faults = 0

    for idx, r in enumerate(rows):
        rec = _get_string_record(store, r["power_entity"], r["name"])
        rec["last_guard_reason"] = None
        rec["last_updated_iso"] = dt_now.isoformat()

        eval_drop_pct: float | None = None
        eval_mode: str | None = None
        eval_expected: float | None = None
        eval_unit = ""
        eval_peer_name: str | None = None
        sibling_ready = False
        is_healthy_leader_over_dim_peer = False

        # Layer 2: Sibling-string ratio check (cloud-immune, preferred when >= 2 strings)
        if len(rows) >= 2:
            other_indices = [j for j in range(len(rows)) if j != idx]
            other_vals = [peer_vals[j] for j in other_indices]
            peer_ref = float(statistics.median(other_vals))
            cur_peer_val = peer_vals[idx]
            if peer_ref < min_peer_val and cur_peer_val >= min_peer_val:
                # Our string is producing normally while its peer(s) dropped very low (e.g. tripped isolator on a cloudy day)
                # Suppress Layer 1 clear-sky fallback so we never falsely blame the healthy leader string!
                is_healthy_leader_over_dim_peer = True
            elif peer_ref >= min_peer_val:
                obs_ratio = max(0.0, cur_peer_val / peer_ref)
                az_entry = rec["az_ratios"].get(az_key)
                if isinstance(az_entry, dict):
                    az_days = list(az_entry.get("days") or [])
                    az_samples = int(az_entry.get("samples") or 0)
                    if _is_bucket_ready(az_samples, len(az_days)):
                        sibling_ready = True
                        learned_ratio = float(az_entry.get("ratio") or 1.0)
                        expected_val = max(0.0, learned_ratio * peer_ref)
                        if expected_val > 0.01:
                            eval_drop_pct = ((expected_val - cur_peer_val) / expected_val) * 100.0
                            eval_mode = "sibling"
                            eval_expected = round(expected_val, 1 if peer_unit != "kW" else 2)
                            eval_unit = peer_unit
                            eval_peer_name = rows[other_indices[0]]["name"] if len(other_indices) == 1 else "Siblings"

                can_update_ratio = True
                if sibling_ready and isinstance(az_entry, dict):
                    if obs_ratio < float(az_entry.get("ratio") or 1.0) * _OUTLIER_POISON_RATIO:
                        can_update_ratio = False
                if can_update_ratio and 0.02 <= obs_ratio <= 4.0:
                    if not isinstance(az_entry, dict):
                        rec["az_ratios"][az_key] = {
                            "ratio": round(obs_ratio, 3),
                            "samples": 1,
                            "days": [date_str],
                        }
                    else:
                        n_prev = int(az_entry.get("samples") or 0)
                        alpha = 0.25 if n_prev < 6 else 0.10
                        prev_r = float(az_entry.get("ratio") or obs_ratio)
                        az_entry["ratio"] = round((1.0 - alpha) * prev_r + alpha * obs_ratio, 3)
                        az_entry["samples"] = n_prev + 1
                        az_entry["days"] = _record_day(list(az_entry.get("days") or []), date_str)
                    rec["total_samples"] = int(rec.get("total_samples") or 0) + 1
                    rec["learned_days"] = _record_day(list(rec.get("learned_days") or []), date_str)

        # Layer 1: Per-string clear-sky upper-envelope profile (single string or backup)
        sky_val, sky_unit, min_sky_val = _sky_unit_value(r)
        cell = rec["sky_cells"].get(cell_key)
        sky_ready = False
        if isinstance(cell, dict):
            c_days = list(cell.get("days") or [])
            c_samples = int(cell.get("samples") or 0)
            if _is_bucket_ready(c_samples, len(c_days)):
                sky_ready = True
                base_val = float(cell.get("baseline_w") or 0.0)
                if eval_drop_pct is None and not is_healthy_leader_over_dim_peer and base_val >= min_sky_val:
                    eval_drop_pct = ((base_val - sky_val) / base_val) * 100.0
                    eval_mode = "sky"
                    eval_expected = round(base_val, 1 if sky_unit != "kW" else 2)
                    eval_unit = sky_unit
                    eval_peer_name = None

        max_cap = float(r["panel_wp"]) * 1.25 if (sky_unit == "W/p" and int(r.get("panel_wp") or 0) > 0) else 25000.0
        if sky_val >= min_sky_val and sky_val <= max_cap:
            if not isinstance(cell, dict):
                rec["sky_cells"][cell_key] = {
                    "baseline_w": round(sky_val, 2),
                    "samples": 1,
                    "days": [date_str],
                }
            else:
                base_prev = float(cell.get("baseline_w") or sky_val)
                if sky_val > base_prev:
                    new_b = 0.65 * base_prev + 0.35 * sky_val
                    cell["baseline_w"] = round(new_b, 2)
                    cell["samples"] = int(cell.get("samples") or 0) + 1
                    cell["days"] = _record_day(list(cell.get("days") or []), date_str)
                elif sky_val >= base_prev * 0.70:
                    new_b = 0.92 * base_prev + 0.08 * sky_val
                    cell["baseline_w"] = round(new_b, 2)
                    cell["samples"] = int(cell.get("samples") or 0) + 1
                    cell["days"] = _record_day(list(cell.get("days") or []), date_str)
            if len(rows) < 2:
                rec["total_samples"] = int(rec.get("total_samples") or 0) + 1
                rec["learned_days"] = _record_day(list(rec.get("learned_days") or []), date_str)

        eff_thresh = drop_thresh if eval_mode == "sibling" else min(85.0, drop_thresh + 5.0)
        rec["last_drop_pct"] = round(eval_drop_pct, 1) if eval_drop_pct is not None else None
        rec["last_mode"] = eval_mode
        rec["last_expected_val"] = eval_expected
        rec["last_expected_unit"] = eval_unit
        rec["last_peer_name"] = eval_peer_name

        if is_healthy_leader_over_dim_peer:
            rec["fault_active"] = False
            _clear_pending_fault(rec)
            rec["recovery_samples"] = 0
            rec["last_status"] = "healthy"
            continue

        if eval_drop_pct is None:
            rec["last_status"] = "learning" if not (sibling_ready or sky_ready) else "healthy"
            continue

        if eval_drop_pct > eff_thresh:
            rec["recovery_samples"] = 0
            if rec.get("underperf_since_ts") is None:
                rec["underperf_since_ts"] = ts
                rec["underperf_samples"] = 1
            else:
                rec["underperf_samples"] = int(rec.get("underperf_samples") or 0) + 1
            rec["underperf_drop_pct"] = round(eval_drop_pct, 1)
            rec["underperf_mode"] = eval_mode
            rec["underperf_peer_name"] = eval_peer_name
            rec["underperf_expected_val"] = eval_expected
            rec["underperf_expected_unit"] = eval_unit

            dur_s = max(0.0, ts - float(rec["underperf_since_ts"]))
            if dur_s >= MIN_FAULT_DURATION_SEC and int(rec["underperf_samples"]) >= 2:
                rec["fault_active"] = True
                rec["last_status"] = "fault"
                active_faults += 1
            else:
                rec["last_status"] = "fault" if rec.get("fault_active") else "warning"
                if rec.get("fault_active"):
                    active_faults += 1
        elif eval_drop_pct < clear_thresh:
            rec["recovery_samples"] = int(rec.get("recovery_samples") or 0) + 1
            if rec["recovery_samples"] >= RECOVERY_CLEAR_SAMPLES or not rec.get("fault_active"):
                rec["fault_active"] = False
                _clear_pending_fault(rec)
                rec["last_status"] = "healthy"
            else:
                rec["last_status"] = "fault"
                active_faults += 1
        else:
            rec["recovery_samples"] = 0
            if rec.get("fault_active"):
                rec["last_status"] = "fault"
                active_faults += 1
            elif rec.get("underperf_since_ts") is not None:
                rec["last_status"] = "warning"
            else:
                rec["last_status"] = "healthy"

    return {"count": len(rows), "guard_reason": None, "active_faults": active_faults}


def _build_string_doctor_dict(
    rec: dict[str, Any],
    *,
    now_ts: float,
    overall_guard: str | None,
    sky_unit: str = "W/p",
    panel_wp: int = 0,
) -> dict[str, Any]:
    learned_days = len(list(rec.get("learned_days") or []))
    sky_cells = rec.get("sky_cells") if isinstance(rec.get("sky_cells"), dict) else {}
    az_ratios = rec.get("az_ratios") if isinstance(rec.get("az_ratios"), dict) else {}
    obs_cells = len(sky_cells)
    az_bins_learned = sum(
        1 for v in az_ratios.values()
        if isinstance(v, dict) and _is_bucket_ready(int(v.get("samples") or 0), len(list(v.get("days") or [])))
    )
    az_profile: list[float | None] = []
    for i in range(len(STRING_AZ_EDGES) - 1):
        entry = az_ratios.get(str(i))
        az_profile.append(round(float(entry["ratio"]), 2) if (isinstance(entry, dict) and entry.get("ratio") is not None) else None)

    fault_active = bool(rec.get("fault_active", False))
    under_since = rec.get("underperf_since_ts")
    dur_min = int(round(max(0.0, now_ts - float(under_since)) / 60.0)) if under_since is not None else 0
    drop_pct = rec.get("underperf_drop_pct") if (fault_active or under_since is not None) else rec.get("last_drop_pct")
    mode = rec.get("underperf_mode") if (fault_active or under_since is not None) else rec.get("last_mode")
    peer_name = rec.get("underperf_peer_name") if (fault_active or under_since is not None) else rec.get("last_peer_name")
    exp_val = rec.get("underperf_expected_val") if (fault_active or under_since is not None) else rec.get("last_expected_val")
    exp_unit = str((rec.get("underperf_expected_unit") if (fault_active or under_since is not None) else rec.get("last_expected_unit")) or "")
    guard = overall_guard or rec.get("last_guard_reason")

    if fault_active:
        status = "fault"
        ref_lbl = f"vs {peer_name}" if (mode == "sibling" and peer_name) else "vs Profile"
        badge = f"⚠ -{float(drop_pct or 0.0):.0f}% {ref_lbl}"
        detail = (
            f"Underperforming by {float(drop_pct or 0.0):.0f}% {ref_lbl} "
            f"(expected {exp_val} {exp_unit}) for {dur_min}m — check DC isolator, fuse, or new shading."
        )
    elif rec.get("last_status") == "warning" and under_since is not None:
        status = "warning"
        badge = f"Watching (-{float(drop_pct or 0.0):.0f}%)"
        detail = f"Monitoring drop of {float(drop_pct or 0.0):.0f}% ({dur_min}/90m before alerting)."
    elif learned_days < MIN_READY_DAYS and az_bins_learned == 0 and int(rec.get("total_samples") or 0) < MIN_READY_SAMPLES_FAST:
        status = "learning"
        badge = f"Learning ({learned_days}/{MIN_READY_DAYS}d)"
        detail = f"Collecting clear-sky & sibling baselines ({learned_days}/{MIN_READY_DAYS} days, {obs_cells}/{TOTAL_SKY_CELLS} sky cells)."
    elif guard:
        status = "paused"
        badge = f"Paused ({guard.split('(')[0].strip()})"
        detail = f"Checks paused: {guard}. Baseline intact ({learned_days}d, {obs_cells}/{TOTAL_SKY_CELLS} sky cells)."
    else:
        status = "healthy"
        badge = "Healthy"
        if drop_pct is not None:
            detail = f"Operating normally ({drop_pct:+.0f}% vs expected {exp_val} {exp_unit}; {learned_days}d learned)."
        else:
            detail = f"Operating normally ({learned_days}d learned, {obs_cells}/{TOTAL_SKY_CELLS} sky cells)."

    # Build 4 (elev) x 12 (az) per-string sky profile grid for the String Doctor 3D Sky Map switcher
    n_el = len(STRING_EL_EDGES) - 1
    n_az = len(STRING_AZ_EDGES) - 1
    raw_vals: list[float] = []
    for key_c, c_obj in sky_cells.items():
        if isinstance(c_obj, dict) and c_obj.get("baseline_w") is not None:
            raw_vals.append(float(c_obj["baseline_w"]))
    observed_peak = max(raw_vals) if raw_vals else 0.0
    ref_peak = float(panel_wp) if (sky_unit == "W/p" and panel_wp > 0) else observed_peak
    if ref_peak <= 0.0:
        ref_peak = observed_peak
    if observed_peak > ref_peak:
        ref_peak = observed_peak

    norm_grid: list[list[float | None]] = []
    raw_grid: list[list[float | None]] = []
    obs_grid: list[list[bool]] = []
    for e_i in range(n_el):
        n_row: list[float | None] = []
        r_row: list[float | None] = []
        o_row: list[bool] = []
        for a_i in range(n_az):
            c_obj = sky_cells.get(f"{a_i}:{e_i}")
            if isinstance(c_obj, dict) and c_obj.get("baseline_w") is not None:
                bv = float(c_obj["baseline_w"])
                r_row.append(round(bv, 1 if sky_unit != "kW" else 2))
                n_row.append(round(max(0.0, min(1.0, bv / ref_peak)), 3) if ref_peak > 0.0 else 0.0)
                o_row.append(True)
            else:
                r_row.append(None)
                n_row.append(None)
                o_row.append(False)
        norm_grid.append(n_row)
        raw_grid.append(r_row)
        obs_grid.append(o_row)

    sky_map = {
        "grid": norm_grid,
        "raw_grid": raw_grid,
        "observed": obs_grid,
        "unit": sky_unit,
        "peak_val": round(ref_peak, 1 if sky_unit != "kW" else 2),
        "observed_peak": round(observed_peak, 1 if sky_unit != "kW" else 2),
        "observed_cells": obs_cells,
        "total_cells": TOTAL_SKY_CELLS,
        "az_labels": STRING_AZ_LABELS,
        "el_labels": STRING_EL_LABELS,
        "az_mids": [70, 90, 110, 130, 150, 170, 190, 210, 230, 250, 270, 290],
        "el_mids": [19, 33, 47, 61],
    }

    return {
        "status": status,
        "badge": badge,
        "drop_pct": round(float(drop_pct), 1) if drop_pct is not None else None,
        "expected_val": exp_val,
        "expected_unit": exp_unit,
        "mode": mode,
        "peer_name": peer_name,
        "learned_days": learned_days,
        "observed_cells": obs_cells,
        "total_cells": TOTAL_SKY_CELLS,
        "az_bins_learned": az_bins_learned,
        "az_ratio_profile": az_profile,
        "sky_map": sky_map,
        "fault_active": fault_active,
        "fault_duration_min": dur_min,
        "guard_reason": guard,
        "detail": detail,
    }


def get_pv_string_doctor_snapshot(
    coordinator: GridIQCoordinator,
    strings_rows: list[dict[str, Any]] | None = None,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Return read-only per-string String Doctor diagnostics and top-level summary."""
    rows = strings_rows if strings_rows is not None else get_configured_pv_strings(coordinator.config)
    if not rows:
        return {
            "per_string": {},
            "summary": {
                "count": 0,
                "healthy_count": 0,
                "learning_count": 0,
                "warning_count": 0,
                "fault_count": 0,
                "paused_count": 0,
                "guard_reason": None,
                "az_labels": STRING_AZ_LABELS,
                "el_labels": STRING_EL_LABELS,
            },
        }
    ts = time.time() if now_ts is None else float(now_ts)
    store = _get_store(coordinator)
    per_string: dict[str, dict[str, Any]] = {}
    healthy = learning = warning = fault = paused = 0
    first_guard: str | None = None

    for r in rows:
        pe = str(r.get("power_entity") or "")
        nm = str(r.get("name") or "String")
        rec = _peek_string_record(store, pe, nm)
        _sky_u = "W/p" if int(r.get("panels") or 0) > 0 else "kW"
        _wp = int(r.get("panel_wp") or 0)
        d = _build_string_doctor_dict(
            rec,
            now_ts=ts,
            overall_guard=rec.get("last_guard_reason"),
            sky_unit=_sky_u,
            panel_wp=_wp,
        )
        per_string[pe] = d
        if d["status"] == "fault":
            fault += 1
        elif d["status"] == "warning":
            warning += 1
        elif d["status"] == "learning":
            learning += 1
        elif d["status"] == "paused":
            paused += 1
            if first_guard is None:
                first_guard = d["guard_reason"]
        else:
            healthy += 1

    return {
        "per_string": per_string,
        "summary": {
            "count": len(rows),
            "healthy_count": healthy,
            "learning_count": learning,
            "warning_count": warning,
            "fault_count": fault,
            "paused_count": paused,
            "guard_reason": first_guard,
            "az_labels": STRING_AZ_LABELS,
            "el_labels": STRING_EL_LABELS,
        },
    }


def reset_pv_string_doctor(
    coordinator: GridIQCoordinator, power_entity: str | None = None
) -> dict[str, Any]:
    """Reset learned String Doctor profiles for one string or all configured strings."""
    store = _get_store(coordinator)
    if power_entity:
        store.pop(str(power_entity), None)
    else:
        store.clear()
    return get_pv_string_doctor_snapshot(coordinator)
