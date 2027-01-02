"""Proactive Health & Anomaly Push Alerts (Local Extension of Tier 2 Diagnostics).

Strictly opt-in (`enable_health_alerts`, default False) with its own separate target
list (`health_notify_targets`) and quick-mute switch (`switch.gridiq_health_alerts`).

Anti-spam & UK-weather false-positive guards:
- Episode deduplication: fires once per active fault episode, never every 5 minutes.
- Coalescing: simultaneous new faults combine into a single grouped push alert.
- Resolution pings: sends one calm "Resolved" update using the same Companion App `tag`.
- Quiet hours (`22:30-06:59`): holds non-critical advisories until 07:00 unless
  `health_alerts_bypass_quiet_critical` is explicitly enabled for inverter offline faults.
- 4 core checks:
  1. Inverter / core telemetry offline (>30 min continuous debounce)
  2. Overnight charge missed target (>15% short after off-peak ends; 10-150 min window
     so 05:30 IOG misses held during quiet hours still fire at 07:00; suppressed in
     Shadow Mode, Stop/Manual mode, Timed Override, EV-only priority, or offline fault)
  3. Clear-day PV output drop (>35% below damped Solcast across >=2 completed daylight
     hours with >=1.5 kWh expected yield & high Solcast confidence p10/p50 >= 0.70;
     suppressed during clipping, negative-price pauses, PV-Safe Hold, or offline fault)
  4. Persistent external automation conflict / tug-of-war from `conflict_monitor.py`
"""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    PHASE_THREE,
    CONF_PHASE_MODE,
    CONF_GRID_POWER_L3,
    CONF_GRID_POWER_L2,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_ENABLE_HEALTH_ALERTS,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
    CONF_HEALTH_NOTIFY_TARGETS,
    CONF_HEALTH_OFFLINE_MIN,
    CONF_HEALTH_OVERNIGHT_MISS_PCT,
    CONF_HEALTH_PV_DROP_PCT,
    CONF_SOLCAST_TODAY,
    DEFAULT_ENABLE_HEALTH_ALERTS,
    DEFAULT_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
    DEFAULT_HEALTH_ALERTS_ENABLED,
    DEFAULT_HEALTH_OFFLINE_MIN,
    DEFAULT_HEALTH_OVERNIGHT_MISS_PCT,
    DEFAULT_HEALTH_PV_DROP_PCT,
)
from .helpers import extract_solcast_hourly, get_offpeak_windows, parse_local_naive
from .load_forecaster import get_shadow_mode_status
from .notifications import (
    async_deliver_notification,
    is_quiet_hours,
    resolve_notify_targets,
)
from .plan_overrides import get_active_plan_override

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_UNAVAILABLE_STATES = frozenset({"unknown", "unavailable", "none", ""})
_PV_CHECK_MIN_EXPECTED_KWH = 1.5
_PV_CLEAR_CONFIDENCE_RATIO = 0.70
_HEALTH_GROUP = "gridiq-health-alerts"


def resolve_health_notify_targets(coordinator: GridIQCoordinator) -> list[str]:
    """Resolve explicitly selected Proactive Health Alert targets (separate from Flexibility)."""
    enabled = bool(
        coordinator.config.get(CONF_ENABLE_HEALTH_ALERTS, DEFAULT_ENABLE_HEALTH_ALERTS)
    )
    return resolve_notify_targets(
        coordinator.hass,
        coordinator.config.get(CONF_HEALTH_NOTIFY_TARGETS),
        enabled=enabled,
    )


def _norm_now(now: datetime.datetime | None) -> datetime.datetime:
    if now is None:
        return dt_util.now().replace(tzinfo=None, microsecond=0)
    if now.tzinfo is not None:
        return now.replace(tzinfo=None, microsecond=0)
    return now.replace(microsecond=0)


def _sensor_is_unavailable(coordinator: GridIQCoordinator, conf_key: str) -> tuple[bool, str | None]:
    eid = coordinator.get_entity_id(conf_key)
    if not eid:
        return False, None
    st = coordinator.hass.states.get(eid)
    if st is None or str(st.state).strip().lower() in _UNAVAILABLE_STATES:
        return True, eid
    return False, eid


def _check_inverter_offline(
    coordinator: GridIQCoordinator,
    state: dict[str, Any],
    now: datetime.datetime,
) -> dict[str, Any] | None:
    """Detect core inverter telemetry unavailable continuously past the debounce threshold."""
    offline_min = max(
        5,
        min(
            240,
            int(round(float(coordinator.config.get(CONF_HEALTH_OFFLINE_MIN, DEFAULT_HEALTH_OFFLINE_MIN)))),
        ),
    )
    core_keys: list[str] = [CONF_BATTERY_SOC]
    if coordinator.get_entity_id(CONF_BATTERY_POWER):
        core_keys.append(CONF_BATTERY_POWER)
    else:
        for bk in (CONF_BATTERY_CHARGE_POWER, CONF_BATTERY_DISCHARGE_POWER):
            if coordinator.get_entity_id(bk):
                core_keys.append(bk)
    is_three = bool(getattr(coordinator, "is_three_phase", False)) or (
        str(coordinator.config.get(CONF_PHASE_MODE) or "").strip().lower() == PHASE_THREE
    )
    if is_three:
        for gk in (CONF_GRID_POWER_L1, CONF_GRID_POWER_L2, CONF_GRID_POWER_L3):
            if coordinator.get_entity_id(gk):
                core_keys.append(gk)
    else:
        has_split = bool(
            coordinator.get_entity_id(CONF_GRID_IMPORT_POWER)
            or coordinator.get_entity_id(CONF_GRID_EXPORT_POWER)
        )
        if has_split:
            for gk in (CONF_GRID_IMPORT_POWER, CONF_GRID_EXPORT_POWER):
                if coordinator.get_entity_id(gk):
                    core_keys.append(gk)
        elif coordinator.get_entity_id(CONF_GRID_POWER):
            core_keys.append(CONF_GRID_POWER)

    missing_eids: list[str] = []
    for k in core_keys:
        unavail, eid = _sensor_is_unavailable(coordinator, k)
        if unavail and eid:
            missing_eids.append(eid)

    if not missing_eids:
        state["offline_since_iso"] = None
        return None

    since_iso = state.get("offline_since_iso")
    since_dt = parse_local_naive(since_iso) if since_iso else None
    if since_dt is None or since_dt > now:
        state["offline_since_iso"] = now.isoformat()
        return None

    elapsed_min = (now - since_dt).total_seconds() / 60.0
    if elapsed_min < float(offline_min):
        return None

    return {
        "episode_id": "inverter_offline",
        "fingerprint": f"offline:{','.join(sorted(missing_eids))}",
        "critical": True,
        "title": "Inverter Telemetry Offline",
        "detail": (
            f"Core sensor(s) unavailable for {int(round(elapsed_min))} min: "
            f"{', '.join(missing_eids[:3])}."
        ),
    }


def _check_generator_service_due(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
) -> dict[str, Any] | None:
    """Surface Off-Grid generator service / oil-change overdue reminder as a health alert."""
    if not getattr(coordinator, "is_offgrid_mode", False):
        return None
    from ..const import CONF_GEN_SERVICE_INTERVAL_HRS, DEFAULT_GEN_SERVICE_INTERVAL_HRS

    interval_h = float(coordinator.config.get(CONF_GEN_SERVICE_INTERVAL_HRS, DEFAULT_GEN_SERVICE_INTERVAL_HRS) or 0.0)
    if interval_h <= 0.0:
        return None
    og = coordinator.storage.data.get("offgrid_gen_state") or {}
    hrs = float(og.get("hours_since_service") or 0.0)
    if hrs < interval_h:
        return None
    return {
        "episode_id": f"gen_service_due:{now.strftime('%Y-%m')}",
        "fingerprint": f"gen_service_due:{int(interval_h)}",
        "critical": False,
        "title": "Generator Service / Oil Change Due",
        "detail": (
            f"Generator has logged {hrs:.1f} h since its last service "
            f"(interval: {interval_h:.0f} h). Complete maintenance and tap Mark Service Done in GridIQ Controls."
        ),
    }


def _check_generator_start_fault(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
) -> dict[str, Any] | None:
    """Surface Off-Grid 3-minute generator failed-start watchdog fault as a push alert."""
    if not getattr(coordinator, "is_offgrid_mode", False):
        return None
    og = coordinator.storage.data.get("offgrid_gen_state") or {}
    if not og.get("fault_active"):
        return None
    detail = str(og.get("fault_reason") or "Generator failed to produce power after start command — check fuel or breaker.")
    return {
        "episode_id": f"gen_start_fault:{now.strftime('%Y-%m-%d')}",
        "fingerprint": f"gen_start_fault:{now.strftime('%Y-%m-%d')}",
        "critical": True,
        "title": "Generator Failed to Start",
        "detail": detail,
    }


def _check_overnight_miss(
    coordinator: GridIQCoordinator,
    state: dict[str, Any],
    now: datetime.datetime,
    *,
    inverter_offline: bool,
) -> dict[str, Any] | None:
    """Check after off-peak closes if battery missed overnight target by > threshold."""
    if inverter_offline or getattr(coordinator, "is_offgrid_mode", False):
        return None
    if get_shadow_mode_status(coordinator)["active"]:
        return None
    controls = coordinator.controls
    if not bool(controls.get("dispatcher_enable", True)):
        return None
    if str(controls.get("ess_mode", "Auto")) != "Auto":
        return None
    if get_active_plan_override(coordinator, now=now) is not None:
        return None

    disp = coordinator.data.get("dispatcher_attrs") or {}
    reason_code = str(disp.get("decision_reason_code") or "").lower()
    if any(tok in reason_code for tok in ("ev_only", "override", "shadow", "stop", "commissioning")):
        return None

    target_soc = float(coordinator.data.get("overnight_target_soc") or 0.0)
    if target_soc < 30.0:
        return None

    soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    if soc is None:
        return None

    miss_thresh = max(
        5.0,
        min(
            50.0,
            float(coordinator.config.get(CONF_HEALTH_OVERNIGHT_MISS_PCT, DEFAULT_HEALTH_OVERNIGHT_MISS_PCT)),
        ),
    )

    # 10..150 min post-offpeak window so 05:30 IOG misses held in quiet hours deliver cleanly at 07:00
    windows = get_offpeak_windows(coordinator)
    recent_end: datetime.datetime | None = None
    for win in windows:
        try:
            eh, em = (int(x) for x in str(win.get("end", "05:30")).split(":")[:2])
        except (TypeError, ValueError):
            continue
        end_dt = now.replace(hour=eh, minute=em, second=0, microsecond=0)
        mins_since = (now - end_dt).total_seconds() / 60.0
        if 10.0 <= mins_since <= 150.0:
            recent_end = end_dt
            break

    if recent_end is None:
        return None

    today_str = now.strftime("%Y-%m-%d")
    shortfall = target_soc - float(soc)
    if shortfall <= miss_thresh:
        state["last_overnight_checked_date"] = today_str
        return None

    return {
        "episode_id": f"overnight_miss:{today_str}",
        "fingerprint": f"overnight:{today_str}",
        "critical": False,
        "title": "Overnight Charge Missed Target",
        "detail": (
            f"Battery reached {soc:.0f}% vs {target_soc:.0f}% target "
            f"({shortfall:.0f}% short after {recent_end.strftime('%H:%M')} off-peak end)."
        ),
    }


def _check_clear_day_pv_drop(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    *,
    inverter_offline: bool,
) -> dict[str, Any] | None:
    """Detect clear-day PV fault (>35% below damped Solcast across >=2 completed daylight hours)."""
    if inverter_offline or not getattr(coordinator, "solcast_enabled", False):
        return None
    if now.hour < 11 or now.hour > 16:
        return None

    disp = coordinator.data.get("dispatcher_attrs") or {}
    reason_code = str(disp.get("decision_reason_code") or "").lower()
    if any(tok in reason_code for tok in ("hold", "curtail", "clip", "neg_export")):
        return None
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    if float(sim_attrs.get("clipped_solar_48h_kwh") or 0.0) > 0.25:
        soc_now = coordinator.get_float_or_none(CONF_BATTERY_SOC)
        if soc_now is not None and soc_now >= 96.0:
            return None
    imp_gbp = coordinator.data.get("active_import_rate_gbp")
    exp_gbp = coordinator.data.get("active_export_rate_gbp")
    if (exp_gbp is not None and float(exp_gbp) < 0.0) or (imp_gbp is not None and float(imp_gbp) < 0.0):
        return None

    date_str = now.strftime("%Y-%m-%d")
    pv_hist = coordinator.storage.data.get("pv_daily_history", {}).get(date_str)
    if not isinstance(pv_hist, list) or len(pv_hist) != 24:
        return None

    h_end = now.hour - 1
    h_start = h_end - 1  # Two completed consecutive hours: [h_start, h_end]
    if h_start < 9:
        return None
    c_before = pv_hist[h_start - 1]
    c_after = pv_hist[h_end]
    if c_before is None or c_after is None:
        return None
    actual_2h = max(0.0, float(c_after) - float(c_before))

    from ..adapters.solar import resolve_solar_adapter

    solar_adapter = resolve_solar_adapter(coordinator.config)
    solar_caps = solar_adapter.effective_capabilities(coordinator.config)
    provider_label = solar_adapter.short_label or "Solar Forecast"

    damped_hourly = extract_solcast_hourly(
        coordinator, CONF_SOLCAST_TODAY, apply_local_damping=True
    )
    expected_2h = float(damped_hourly[h_start]) + float(damped_hourly[h_end])
    conf_ratio = solar_adapter.get_confidence_ratio(coordinator, h_start, h_end)
    has_bands = bool(solar_caps.supports_confidence_bands or conf_ratio is not None)

    min_expected_kwh = _PV_CHECK_MIN_EXPECTED_KWH if has_bands else max(_PV_CHECK_MIN_EXPECTED_KWH, 2.0)
    if expected_2h < min_expected_kwh:
        return None

    if conf_ratio is not None and conf_ratio < _PV_CLEAR_CONFIDENCE_RATIO:
        return None

    drop_pct = ((expected_2h - actual_2h) / expected_2h) * 100.0
    cfg_drop_pct = max(
        15.0,
        min(
            80.0,
            float(coordinator.config.get(CONF_HEALTH_PV_DROP_PCT, DEFAULT_HEALTH_PV_DROP_PCT)),
        ),
    )
    drop_thresh = cfg_drop_pct if has_bands else max(cfg_drop_pct, 55.0)
    if drop_pct <= drop_thresh:
        return None

    title_lbl = "Clear-Day Solar Output Drop" if has_bands else "Large Solar Output Drop"
    return {
        "episode_id": f"pv_drop:{date_str}",
        "fingerprint": f"pv_drop:{date_str}",
        "critical": False,
        "title": title_lbl,
        "detail": (
            f"PV generated {actual_2h:.2f} kWh vs {expected_2h:.2f} kWh damped {provider_label} "
            f"({drop_pct:.0f}% low across {h_start:02d}:00–{h_end + 1:02d}:00) — check inverter/strings."
        ),
    }


def _check_pv_string_doctor_faults(
    coordinator: GridIQCoordinator,
    *,
    inverter_offline: bool,
) -> list[dict[str, Any]]:
    """Emit independent per-string fault alerts from String Doctor (with auto-resolve)."""
    if inverter_offline:
        return []
    from .pv_strings import get_configured_pv_strings
    from .string_doctor import get_pv_string_doctor_snapshot

    strings = get_configured_pv_strings(coordinator.config)
    if not strings:
        return []
    doc_snap = get_pv_string_doctor_snapshot(coordinator, strings)
    faults: list[dict[str, Any]] = []
    for s in strings:
        d = doc_snap["per_string"].get(s["power_entity"]) or {}
        if not d.get("fault_active"):
            continue
        sid = str(s.get("id") or s["power_entity"])
        sname = str(s.get("name") or sid)
        drop_pct = float(d.get("drop_pct") or 0.0)
        mode = d.get("mode")
        peer_name = d.get("peer_name") or "sibling strings"
        dur_min = int(d.get("fault_duration_min") or 0)
        if mode == "sibling":
            cmp_txt = f"{drop_pct:.0f}% below learned ratio vs {peer_name}"
        else:
            cmp_txt = f"{drop_pct:.0f}% below its learned sky profile"
        faults.append(
            {
                "episode_id": f"pv_string_fault:{sid}",
                "fingerprint": f"pv_string_fault:{sid}",
                "critical": False,
                "title": f"Solar String Underperforming ({sname})",
                "detail": (
                    f"{sname} is {cmp_txt} for {dur_min}m "
                    "— check DC isolator, string fuse, optimizer, or new shading."
                ),
            }
        )
    return faults


def _check_external_conflicts(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
) -> list[dict[str, Any]]:
    """Surface persistent external automation conflicts / tug-of-war from conflict_monitor."""
    cm = getattr(coordinator, "conflict_monitor", None)
    if cm is None or not hasattr(cm, "get_payload"):
        return []
    payload = cm.get_payload()
    active = payload.get("active_warnings") or []
    out: list[dict[str, Any]] = []
    now_ts = now.timestamp()
    for ev in active:
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get("kind") or "")
        occ = int(ev.get("occurrences") or ev.get("count") or 1)
        first_ts = float(ev.get("first_seen_ts") or ev.get("last_seen_ts") or now_ts)
        age_min = max(0.0, (now_ts - first_ts) / 60.0)
        is_persistent = (kind == "tug_of_war") or (occ >= 2) or (age_min >= 15.0)
        if not is_persistent:
            continue
        eid = str(ev.get("entity_id") or ev.get("entity_label") or "unknown")
        lbl = str(ev.get("entity_label") or eid)
        summary = str(ev.get("summary") or f"External conflict detected on {lbl}.")
        out.append(
            {
                "episode_id": f"conflict:{eid}",
                "fingerprint": f"conflict:{eid}:{kind}",
                "critical": False,
                "title": f"External Conflict: {lbl}",
                "detail": summary,
            }
        )
    return out


def _check_heatpump_health_alerts(
    coordinator: GridIQCoordinator,
    state: dict[str, Any],
    now_local: datetime.datetime,
) -> list[dict[str, Any]]:
    """Evaluate strictly sensor-gated Heat Pump pressure, short-cycling & hydraulics alerts."""
    if not getattr(coordinator, "heat_pump_enabled", False):
        return []
    from ..adapters.base import HeatPumpOperatingMode
    from ..adapters.registry import resolve_heatpump_adapter

    adapter = resolve_heatpump_adapter(coordinator.config)
    tel = adapter.read_telemetry(coordinator.hass, coordinator.config)
    hp_state = state.setdefault("heatpump_health", {})
    faults: list[dict[str, Any]] = []
    now_ts = now_local.timestamp()

    bar_val = (tel.diagnostics or {}).get("water_pressure_bar")
    if bar_val is not None:
        bar = float(bar_val)
        p_hist = [
            pt for pt in list(hp_state.get("pressure_history") or [])
            if isinstance(pt, dict) and (now_ts - float(pt.get("ts", 0))) <= 86400.0
        ]
        if not p_hist or (now_ts - float(p_hist[-1].get("ts", 0))) >= 600.0:
            p_hist.append({"ts": round(now_ts, 0), "bar": round(bar, 2)})
        hp_state["pressure_history"] = p_hist[-160:]
        max_24h = max((float(pt["bar"]) for pt in p_hist), default=bar)

        if bar < 0.8:
            since = hp_state.get("low_pressure_since_ts")
            if since is None:
                hp_state["low_pressure_since_ts"] = now_ts
                since = now_ts
            if (now_ts - float(since)) >= 900.0:
                is_crit = bar < 0.5
                faults.append(
                    {
                        "episode_id": "hp_water_pressure",
                        "fingerprint": f"hp_pressure:{'crit' if is_crit else 'warn'}",
                        "title": "Heat Pump Water Pressure Critical" if is_crit else "Heat Pump Water Pressure Low",
                        "detail": (
                            f"Heating loop pressure is {bar:.2f} bar (below {'0.5' if is_crit else '0.8'} bar for 15+ min). "
                            "Check expansion vessel, bleed valves, or top up the filling loop."
                        ),
                        "critical": is_crit,
                    }
                )
        else:
            hp_state["low_pressure_since_ts"] = None
            if (max_24h - bar) >= 0.40:
                faults.append(
                    {
                        "episode_id": "hp_water_pressure_drop",
                        "fingerprint": "hp_pressure_drop",
                        "title": "Heat Pump Pressure Drop Detected",
                        "detail": (
                            f"Heating loop pressure dropped by {max_24h - bar:.2f} bar in 24h "
                            f"(from {max_24h:.2f} to {bar:.2f} bar). Inspect for leaks or PRV discharge."
                        ),
                        "critical": False,
                    }
                )

    starts_val = (tel.diagnostics or {}).get("compressor_starts")
    if starts_val is not None and tel.operating_mode not in (HeatPumpOperatingMode.DHW, HeatPumpOperatingMode.DEFROST):
        starts = int(round(float(starts_val)))
        s_hist = [
            pt for pt in list(hp_state.get("starts_history") or [])
            if isinstance(pt, dict) and (now_ts - float(pt.get("ts", 0))) <= 12600.0
        ]
        if not s_hist or (now_ts - float(s_hist[-1].get("ts", 0))) >= 300.0:
            s_hist.append({"ts": round(now_ts, 0), "starts": starts})
        hp_state["starts_history"] = s_hist[-48:]
        if len(s_hist) >= 2:
            span_hrs = (float(s_hist[-1]["ts"]) - float(s_hist[0]["ts"])) / 3600.0
            delta_starts = int(s_hist[-1]["starts"]) - int(s_hist[0]["starts"])
            if span_hrs >= 2.5 and delta_starts > 0:
                rate_per_hr = delta_starts / span_hrs
                if rate_per_hr >= 4.0:
                    faults.append(
                        {
                            "episode_id": "hp_short_cycling",
                            "fingerprint": "hp_short_cycling",
                            "title": "Heat Pump Short-Cycling Detected",
                            "detail": (
                                f"Compressor recorded {delta_starts} starts in {span_hrs:.1f}h "
                                f"({rate_per_hr:.1f} starts/hr). Check TRVs/zone valves are open and review weather curve."
                            ),
                            "critical": False,
                        }
                    )

    is_running_steady = (
        tel.elec_power_kw > 0.50
        and tel.operating_mode != HeatPumpOperatingMode.DEFROST
    )
    if is_running_steady:
        run_since = hp_state.get("hp_run_since_ts")
        if run_since is None:
            hp_state["hp_run_since_ts"] = now_ts
            run_since = now_ts
        if (now_ts - float(run_since)) >= 600.0:
            issues: list[str] = []
            if tel.flow_rate_l_h is not None:
                fr = float(tel.flow_rate_l_h)
                tl_st = coordinator.storage.data.get("thermal_learning") or {}
                norm_fr = tl_st.get("normal_flow_rate_l_h")
                low_thr = max(400.0, float(norm_fr) * 0.50) if norm_fr is not None else 400.0
                if fr < low_thr:
                    issues.append(f"flow rate is {fr:.0f} l/h (expected ≥ {low_thr:.0f} l/h)")
            if tel.flow_temp_c is not None and tel.return_temp_c is not None:
                dt_c = float(tel.flow_temp_c) - float(tel.return_temp_c)
                if dt_c > 10.0:
                    issues.append(f"flow/return ΔT is high at {dt_c:.1f}°C (> 10°C — possible strainer or valve restriction)")
                elif dt_c < 1.0:
                    issues.append(f"flow/return ΔT is unusually low at {dt_c:.1f}°C (< 1°C — check circulation pump or sensors)")
            if issues:
                faults.append(
                    {
                        "episode_id": "hp_hydraulics_flow",
                        "fingerprint": "hp_hydraulics_flow",
                        "title": "Heat Pump Hydraulics / Flow Warning",
                        "detail": (
                            f"While running at {tel.elec_power_kw:.2f} kW for 10+ min: "
                            + "; ".join(issues)
                            + "."
                        ),
                        "critical": False,
                    }
                )
    else:
        hp_state["hp_run_since_ts"] = None

    return faults


async def async_evaluate_health_alerts(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Evaluate the 4 debounced anomaly checks and dispatch coalesced episode push alerts."""
    if not bool(
        coordinator.config.get(CONF_ENABLE_HEALTH_ALERTS, DEFAULT_ENABLE_HEALTH_ALERTS)
    ):
        return {"sent": 0, "resolved": 0, "active": 0, "skipped": "disabled_in_config"}
    if not bool(
        coordinator.controls.get("health_alerts_enabled", DEFAULT_HEALTH_ALERTS_ENABLED)
    ):
        return {"sent": 0, "resolved": 0, "active": 0, "skipped": "muted"}

    targets = resolve_health_notify_targets(coordinator)
    if not targets:
        return {"sent": 0, "resolved": 0, "active": 0, "skipped": "no_targets"}

    now_local = _norm_now(now)
    state = coordinator.storage.get_health_alerts_state()
    active_eps: dict[str, dict[str, Any]] = state["active_episodes"]
    dirty = False

    prev_offline = state.get("offline_since_iso")
    current_faults: dict[str, dict[str, Any]] = {}

    f_off = _check_inverter_offline(coordinator, state, now_local)
    if state.get("offline_since_iso") != prev_offline:
        dirty = True
    from ..repairs import ISSUE_INVERTER_OFFLINE, clear_repair_issue, raise_repair_issue

    if f_off:
        current_faults[f_off["episode_id"]] = f_off
        raise_repair_issue(
            coordinator.hass,
            ISSUE_INVERTER_OFFLINE,
            translation_key=ISSUE_INVERTER_OFFLINE,
            severity="error",
            translation_placeholders={"detail": str(f_off.get("detail") or "Core inverter sensors unavailable")},
        )
    else:
        clear_repair_issue(coordinator.hass, ISSUE_INVERTER_OFFLINE)

    f_ov = _check_overnight_miss(
        coordinator, state, now_local, inverter_offline=bool(f_off)
    )
    if f_ov:
        current_faults[f_ov["episode_id"]] = f_ov

    f_pv = _check_clear_day_pv_drop(
        coordinator, now_local, inverter_offline=bool(f_off)
    )
    if f_pv:
        current_faults[f_pv["episode_id"]] = f_pv

    f_gen = _check_generator_start_fault(coordinator, now_local)
    if f_gen:
        current_faults[f_gen["episode_id"]] = f_gen
    f_svc = _check_generator_service_due(coordinator, now_local)
    if f_svc:
        current_faults[f_svc["episode_id"]] = f_svc

    for f_cf in _check_external_conflicts(coordinator, now_local):
        current_faults[f_cf["episode_id"]] = f_cf

    for f_hp in _check_heatpump_health_alerts(coordinator, state, now_local):
        current_faults[f_hp["episode_id"]] = f_hp

    for f_sd in _check_pv_string_doctor_faults(coordinator, inverter_offline=bool(f_off)):
        current_faults[f_sd["episode_id"]] = f_sd

    quiet = is_quiet_hours(now_local)
    bypass_quiet_critical = bool(
        coordinator.config.get(
            CONF_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
            DEFAULT_HEALTH_ALERTS_BYPASS_QUIET_CRITICAL,
        )
    )

    to_notify: list[dict[str, Any]] = []
    for ep_id, fault in current_faults.items():
        existing = active_eps.get(ep_id)
        if existing is None:
            active_eps[ep_id] = {
                "fingerprint": fault["fingerprint"],
                "title": fault["title"],
                "detail": fault["detail"],
                "critical": bool(fault["critical"]),
                "first_seen": now_local.isoformat(),
                "notified": False,
            }
            dirty = True
            existing = active_eps[ep_id]
        if not existing.get("notified"):
            if (not quiet) or (fault["critical"] and bypass_quiet_critical):
                to_notify.append(fault)

    resolved_titles: list[str] = []
    for ep_id in list(active_eps.keys()):
        if ep_id in current_faults:
            continue
        if ep_id.startswith(("overnight_miss:", "pv_drop:")):
            ep_date = ep_id.split(":", 1)[1]
            if ep_date == now_local.strftime("%Y-%m-%d"):
                continue
            active_eps.pop(ep_id, None)
            dirty = True
            continue
        ep_rec = active_eps.pop(ep_id, None)
        dirty = True
        if isinstance(ep_rec, dict) and ep_rec.get("notified"):
            resolved_titles.append(str(ep_rec.get("title") or ep_id))

    sent_alerts = 0
    sent_resolved = 0

    if to_notify:
        if len(to_notify) == 1:
            f0 = to_notify[0]
            title = f"⚠️ GridIQ Health Alert: {f0['title']}"
            body = f0["detail"]
            tag = f"gridiq-health-{f0['episode_id']}"
        else:
            title = f"⚠️ GridIQ Health Alert ({len(to_notify)} issues)"
            body = " • ".join(f"{f['title']}: {f['detail']}" for f in to_notify)
            tag = "gridiq-health-summary"
        delivered = await async_deliver_notification(
            coordinator.hass,
            targets,
            title=title,
            message=body,
            tag=tag,
            group=_HEALTH_GROUP,
        )
        if delivered > 0:
            for f in to_notify:
                if f["episode_id"] in active_eps:
                    active_eps[f["episode_id"]]["notified"] = True
                    active_eps[f["episode_id"]]["notified_at"] = now_local.isoformat()
            dirty = True
            sent_alerts = len(to_notify)

    if resolved_titles and not quiet:
        res_title = "✅ GridIQ Health Resolved"
        res_body = f"Back to normal: {', '.join(resolved_titles)}."
        res_tag = (
            "gridiq-health-inverter_offline"
            if len(resolved_titles) == 1 and "Offline" in resolved_titles[0]
            else "gridiq-health-summary"
        )
        delivered = await async_deliver_notification(
            coordinator.hass,
            targets,
            title=res_title,
            message=res_body,
            tag=res_tag,
            group=_HEALTH_GROUP,
        )
        if delivered > 0:
            sent_resolved = len(resolved_titles)

    if dirty and hasattr(coordinator.storage, "async_save"):
        await coordinator.storage.async_save()

    return {
        "sent": sent_alerts,
        "resolved": sent_resolved,
        "active": len(active_eps),
        "quiet_hours": quiet,
    }


async def async_send_test_health_alert(
    coordinator: GridIQCoordinator,
) -> dict[str, Any]:
    """Send an immediate test notification to verify Health Alert delivery."""
    if not bool(
        coordinator.config.get(CONF_ENABLE_HEALTH_ALERTS, DEFAULT_ENABLE_HEALTH_ALERTS)
    ):
        return {
            "ok": False,
            "delivered": 0,
            "targets": [],
            "message": "Proactive Health Alerts are turned off — enable them under Configure → Proactive Health Alerts and pick your device(s).",
        }
    targets = resolve_health_notify_targets(coordinator)
    if not targets:
        return {
            "ok": False,
            "delivered": 0,
            "targets": [],
            "message": "No Health Alert devices selected — choose your phone or HA Notifications Panel under Configure → Proactive Health Alerts.",
        }
    delivered = await async_deliver_notification(
        coordinator.hass,
        targets,
        title="🩺 GridIQ Health Alerts Ready",
        message="Proactive Health & Anomaly Push Alerts are active. You will only be notified once per genuine fault episode (quiet hours 22:30–07:00).",
        tag="gridiq-health-test",
        group=_HEALTH_GROUP,
    )
    return {
        "ok": delivered > 0,
        "delivered": delivered,
        "targets": targets,
        "message": (
            f"Test health alert sent to {delivered} target(s)."
            if delivered > 0
            else "No matching Home Assistant notify service was available."
        ),
    }
