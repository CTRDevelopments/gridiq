"""Strictly read-only Home Assistant Assist & MCP LLM API exposure for GridIQ.

Opt-in per config entry (`enable_llm_api`, default False). When enabled on at least one
loaded GridIQ hub, registers the scoped `GridIQ (Read-Only)` API (`id = "gridiq_read_only"`)
with Home Assistant's `homeassistant.helpers.llm` registry so Assist conversation agents
(Ollama, Gemini, Claude, OpenAI, etc.) and Home Assistant's built-in Model Context Protocol
integration can answer questions such as "Why did GridIQ export at 16:30?" with zero API keys
inside GridIQ.

Security & privacy invariants:
- Strictly read-only: zero hardware writes, zero overrides, zero control mutations.
- Strict field allowlist: never returns `coordinator.config`, postcodes, API tokens,
  notification targets, or raw `storage.data`.
- Live gate check inside every tool call (`async_call`) so disabling `enable_llm_api` blocks
  even conversation-cached `APIInstance` handles immediately (Home Assistant 2026.11+).
- Declares `integration = "gridiq"`, human-readable `title`, `ToolAnnotations(read_only=True,
  destructive=False, idempotent=True, open_world=False)`, and returns `llm.ToolResult(data=...)`
  when available (HA 2026.10+), falling back cleanly to plain dict returns on older releases.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    CONF_ENABLE_LLM_API,
    CONF_PV_COUPLING,
    DEFAULT_ENABLE_LLM_API,
    DEFAULT_PV_COUPLING,
    DOMAIN,
    LLM_API_ID,
    LLM_API_NAME,
    VERSION,
)
from .diagnostics import run_health_checks
from .engines.decision_timeline import (
    TIMELINE_CATEGORIES,
    get_decision_timeline_payload,
)
from .engines.plan_overrides import get_active_plan_override
from .engines.savings_ledger import get_savings_ledger_payload

try:
    from homeassistant.helpers import llm as ha_llm
except ImportError:  # pragma: no cover - defensive fallback on minimal runtimes
    ha_llm = None  # type: ignore[assignment]

_LOGGER = logging.getLogger(__name__)

_TIME_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

API_PROMPT = (
    "You have read-only access to GridIQ Energy Controller live status, 24-hour decision log, "
    "48-hour energy plan, verified savings vs a Basic Off-Peak Timer and Standard Tariff, "
    "system health checks, and a configuration review audit. You CANNOT change settings, toggle modes, "
    "or send hardware commands. Use `gridiq_explain_decisions` with `around_time` (e.g. '16:30') to "
    "answer 'why did GridIQ...' questions, `gridiq_get_plan` for upcoming charge/export schedules, "
    "`gridiq_get_savings_summary` for today's running bill and verified daily scores, and "
    "`gridiq_review_setup` when asked to review settings or tuning. Always reply in plain, everyday "
    "English for homeowners: say 'Best Possible' instead of 'Oracle', 'Daily Score' instead of "
    "'hindsight score', '48-hour schedule' instead of 'DP', and 'heating control' instead of 'MPC'."
)


def is_llm_api_enabled(coordinator: Any) -> bool:
    """Return True if this GridIQ config entry has opted into read-only Assist/MCP exposure."""
    cfg = getattr(coordinator, "config", None)
    if isinstance(cfg, dict):
        return bool(cfg.get(CONF_ENABLE_LLM_API, DEFAULT_ENABLE_LLM_API))
    return False


def _get_loaded_coordinators(hass: HomeAssistant) -> dict[str, Any]:
    domain_data = hass.data.get(DOMAIN, {})
    return {
        k: v
        for k, v in domain_data.items()
        if hasattr(v, "entry") and hasattr(v, "storage") and hasattr(v, "config")
    }


def get_enabled_llm_coordinators(hass: HomeAssistant) -> dict[str, Any]:
    """Return loaded GridIQ coordinators where `enable_llm_api` is explicitly enabled."""
    return {
        eid: coord
        for eid, coord in _get_loaded_coordinators(hass).items()
        if is_llm_api_enabled(coord)
    }


def _resolve_coordinator(
    hass: HomeAssistant,
    entry_id: str | None = None,
    *,
    require_llm_enabled: bool = True,
) -> Any:
    """Resolve one GridIQ coordinator (optionally requiring `enable_llm_api=True`)."""
    pool = (
        get_enabled_llm_coordinators(hass)
        if require_llm_enabled
        else _get_loaded_coordinators(hass)
    )
    if not pool:
        if require_llm_enabled:
            raise HomeAssistantError(
                "GridIQ Read-Only AI access is disabled. Enable 'AI Assistant / Assist & MCP "
                "(Read-Only)' under Settings -> Devices & Services -> GridIQ -> Configure."
            )
        raise HomeAssistantError("No active GridIQ hub found.")

    clean_eid = str(entry_id or "").strip()
    if clean_eid:
        coord = pool.get(clean_eid)
        if coord is None:
            raise HomeAssistantError(
                f"GridIQ hub '{clean_eid}' not found or AI access is disabled for it."
            )
        return coord

    if len(pool) == 1:
        return next(iter(pool.values()))

    available = ", ".join(sorted(pool.keys()))
    raise HomeAssistantError(
        f"Multiple GridIQ hubs are enabled ({available}); specify entry_id."
    )


def _wrap_tool_result(payload: dict[str, Any]) -> Any:
    """Return `llm.ToolResult(data=payload)` on HA 2026.10+, else plain dict fallback."""
    tool_result_cls = getattr(ha_llm, "ToolResult", None) if ha_llm is not None else None
    if tool_result_cls is not None:
        return tool_result_cls(data=payload)
    return payload


def _parse_hhmm_minutes(raw: str | None) -> int | None:
    if not raw:
        return None
    m = _TIME_HHMM_RE.match(str(raw).strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _row_action_label(row: dict[str, Any]) -> str:
    st = str(row.get("state") or "")
    w_type = str(row.get("window_type") or "")
    if st == "📥":
        if w_type == "peak_topup":
            return "peak_topup_charge"
        if w_type == "free":
            return "free_charge"
        if w_type == "intelligent":
            return "smart_slot_charge"
        return "charge"
    if st == "📤":
        return "export"
    if row.get("offpeak_hold"):
        return "balance_hold"
    if w_type == "vpp_yield":
        return "vpp_yield"
    return "hold_self_use"


def _row_time_hhmm(row: dict[str, Any]) -> str:
    raw = str(row.get("time") or "").strip()
    if len(raw) >= 5 and ":" in raw:
        return raw[-5:]
    return raw


def _compress_plan_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compress 30-min DP schedule rows into compact contiguous action blocks for LLMs."""
    if not isinstance(rows, list) or not rows:
        return []

    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def _slot_end_hhmm(start_hhmm: str) -> str:
        mins = _parse_hhmm_minutes(start_hhmm)
        if mins is None:
            return start_hhmm
        end_m = (mins + 30) % (24 * 60)
        return f"{end_m // 60:02d}:{end_m % 60:02d}"

    for r in rows:
        if not isinstance(r, dict):
            continue
        act = _row_action_label(r)
        w_type = str(r.get("window_type") or "")
        is_actual = bool(r.get("actual", False))
        t_start = _row_time_hhmm(r)
        kw = float(r.get("kw") or 0.0)
        imp_p = float(r.get("import_p") or 0.0)
        exp_p = float(r.get("export_p") or 0.0)
        soc = r.get("soc")
        reason = str(r.get("reason") or "")

        if cur is not None and cur["_key"] == (act, w_type, is_actual):
            cur["end"] = _slot_end_hhmm(t_start)
            cur["_slots"] += 1
            cur["_kw_sum"] += kw
            cur["_imp_sum"] += imp_p
            cur["_exp_sum"] += exp_p
            if soc is not None:
                cur["end_soc_pct"] = round(float(soc), 1)
            continue

        if cur is not None:
            blocks.append(_finalize_block(cur))

        cur = {
            "_key": (act, w_type, is_actual),
            "_slots": 1,
            "_kw_sum": kw,
            "_imp_sum": imp_p,
            "_exp_sum": exp_p,
            "start": t_start,
            "end": _slot_end_hhmm(t_start),
            "action": act,
            "actual": is_actual,
            "start_soc_pct": round(float(soc), 1) if soc is not None else None,
            "end_soc_pct": round(float(soc), 1) if soc is not None else None,
            "reason": reason,
        }

    if cur is not None:
        blocks.append(_finalize_block(cur))
    return blocks


def _finalize_block(b: dict[str, Any]) -> dict[str, Any]:
    n = max(1, int(b["_slots"]))
    out: dict[str, Any] = {
        "start": b["start"],
        "end": b["end"],
        "action": b["action"],
        "avg_kw": round(b["_kw_sum"] / n, 1),
        "avg_import_p": round(b["_imp_sum"] / n, 1),
        "avg_export_p": round(b["_exp_sum"] / n, 1),
        "start_soc_pct": b["start_soc_pct"],
        "end_soc_pct": b["end_soc_pct"],
        "slots": n,
    }
    if b["actual"]:
        out["actual"] = True
    if b["reason"]:
        out["reason"] = b["reason"][:140]
    return out


# ---------------------------------------------------------------------------
# Pure, strictly allowlisted read-only payload builders (shared by LLM & HA services)
# ---------------------------------------------------------------------------


def build_system_status_payload(coordinator: Any) -> dict[str, Any]:
    """Return compact live GridIQ status without config secrets, tokens, or postcodes."""
    data = coordinator.data if isinstance(getattr(coordinator, "data", None), dict) else {}
    controls = coordinator.controls if isinstance(getattr(coordinator, "controls", None), dict) else {}
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    disp = data.get("target_export_attrs") if isinstance(data.get("target_export_attrs"), dict) else (data.get("dispatcher_attrs") if isinstance(data.get("dispatcher_attrs"), dict) else {})
    sim = data.get("simulator_attrs") if isinstance(data.get("simulator_attrs"), dict) else {}
    ev_attrs = data.get("ev_status_attrs") if isinstance(data.get("ev_status_attrs"), dict) else {}

    imp_gbp = data.get("active_import_rate_gbp")
    exp_gbp = data.get("active_export_rate_gbp")

    active_ov = get_active_plan_override(coordinator)
    ov_summary = None
    if isinstance(active_ov, dict):
        ov_summary = {
            "preset": active_ov.get("preset"),
            "label": active_ov.get("label"),
            "expires_at": active_ov.get("expires_at"),
            "note": active_ov.get("note"),
        }

    batt_ha_kw = data.get("battery_power_ha_kw")  # HA Energy Dashboard sign: +discharge / -charge
    soc_pct = None
    try:
        raw_soc = coordinator.get_float_or_none("battery_soc")
        if raw_soc is not None:
            soc_pct = round(float(raw_soc), 1)
    except Exception:  # noqa: BLE001
        pass

    return {
        "version": VERSION,
        "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        "operating_mode": str(controls.get("ess_mode", "Auto")),
        "dispatcher_enabled": bool(controls.get("dispatcher_enable", True)),
        "shadow_mode_active": bool(disp.get("shadow_mode_active", controls.get("shadow_mode", False))),
        "export_mode": str(disp.get("export_mode") or ""),
        "grid_connection_mode": str(disp.get("grid_connection_mode") or ""),
        "debug_status": str(disp.get("debug_status") or data.get("debug_status") or "Standing By"),
        "decision_summary": str(disp.get("decision_summary") or ""),
        "decision_reason_code": str(disp.get("decision_reason_code") or ""),
        "runway_hours_remaining": disp.get("runway_hours_remaining"),
        "runway_horizon_target": disp.get("runway_horizon_target"),
        "telemetry": {
            "battery_soc_pct": soc_pct,
            "battery_power_kw_ha_sign": batt_ha_kw,
            "solar_pv_power_kw": data.get("solar_pv_power_kw"),
            "grid_power_kw_import_positive": data.get("total_grid_power_kw"),
            "home_power_kw": data.get("total_home_power_kw"),
            "daily_grid_import_kwh": data.get("daily_grid_import_kwh"),
            "daily_grid_export_kwh": data.get("daily_grid_export_kwh"),
            "daily_pv_today_kwh": data.get("daily_pv_today_kwh"),
            "daily_home_consumption_kwh": data.get("daily_home_consumption_kwh"),
        },
        "rates": {
            "active_pairing_label": sim.get("active_pairing_label"),
            "import_rate_p_kwh": round(float(imp_gbp) * 100.0, 2) if imp_gbp is not None else None,
            "export_rate_p_kwh": round(float(exp_gbp) * 100.0, 2) if exp_gbp is not None else None,
            "today_spend_gbp": data.get("daily_electricity_spend_gbp"),
            "today_rebate_gbp": data.get("daily_electricity_rebate_gbp"),
            "today_net_cost_gbp": data.get("daily_net_electricity_cost_gbp"),
        },
        "modules": {
            "pv_coupling": str(cfg.get(CONF_PV_COUPLING, DEFAULT_PV_COUPLING)),
            "clipped_solar_48h_kwh": sim.get("clipped_solar_48h_kwh"),
            "ev_enabled": bool(getattr(coordinator, "ev_enabled", False)),
            "ev_status": data.get("ev_status") if getattr(coordinator, "ev_enabled", False) else None,
            "ev_power_kw": (
                ev_attrs.get("ev_power_kw")
                if ev_attrs.get("ev_power_kw") is not None
                else ev_attrs.get("power_kw")
            ) if getattr(coordinator, "ev_enabled", False) else None,
            "ev_vehicles": [
                {
                    "name": v.get("name"),
                    "plugged_in": v.get("plugged_in"),
                    "soc_pct": v.get("soc_pct"),
                    "cached_soc_pct": v.get("cached_soc_pct"),
                    "soc_is_cached": bool(v.get("soc_is_cached", False)),
                    "soc_updated_at": v.get("soc_updated_at"),
                }
                for v in (ev_attrs.get("vehicles") or [])
                if isinstance(v, dict)
            ] if getattr(coordinator, "ev_enabled", False) else None,
            "ev_plan": (
                {
                    "active": (data.get("ev_plan") or {}).get("active"),
                    "active_now": (data.get("ev_plan") or {}).get("active_now"),
                    "vehicle_name": (data.get("ev_plan") or {}).get("vehicle_name"),
                    "ready_by_label": (data.get("ev_plan") or {}).get("ready_by_label"),
                    "planned_kwh": (data.get("ev_plan") or {}).get("planned_kwh"),
                    "shortfall_kwh": (data.get("ev_plan") or {}).get("shortfall_kwh"),
                    "est_cost_gbp": (data.get("ev_plan") or {}).get("est_cost_gbp"),
                    "summary": (data.get("ev_plan") or {}).get("summary"),
                }
                if isinstance(data.get("ev_plan"), dict)
                else None
            ),
            "smart_slot_verification": (
                disp.get("smart_slot_verification")
                or data.get("smart_slot_verification")
                or ev_attrs.get("smart_slot_verification")
            ),
            "heat_pump_enabled": bool(getattr(coordinator, "heat_pump_enabled", False)),
            "predicted_hp_kwh": data.get("predicted_hp_kwh") if getattr(coordinator, "heat_pump_enabled", False) else None,
            "phase_assist_status": data.get("phase_assist_status"),
            "smart_loads_status": data.get("smart_loads_status") if getattr(coordinator, "smart_loads_enabled", False) else None,
            "grid_outage": data.get("grid_outage") if isinstance(data.get("grid_outage"), dict) and (data["grid_outage"].get("sensor_configured") or data["grid_outage"].get("count_90d", 0) > 0) else None,
            "pv_strings": data.get("pv_strings") if isinstance(data.get("pv_strings"), dict) and int(data["pv_strings"].get("count", 0)) > 0 else None,
            "ev_bay2": ev_attrs.get("bay2") if (getattr(coordinator, "dual_ev_enabled", False) and isinstance(ev_attrs.get("bay2"), dict)) else None,
        },
        "active_plan_override": ov_summary,
    }


def build_decision_timeline_summary(
    coordinator: Any,
    *,
    category: str | None = None,
    around_time: str | None = None,
    window_minutes: int = 90,
    limit: int = 12,
) -> dict[str, Any]:
    """Return a compact, optionally time-filtered 24h causal decision timeline."""
    cat_clean = str(category or "all").strip().lower()
    if cat_clean not in ("all", *TIMELINE_CATEGORIES):
        cat_clean = "all"
    lim = max(1, min(50, int(limit or 12)))
    win_m = max(15, min(720, int(window_minutes or 90)))

    payload = get_decision_timeline_payload(
        coordinator,
        category=cat_clean,
        limit=150 if around_time else lim,
    )
    raw_events = list(payload.get("events") or [])
    target_mins = _parse_hhmm_minutes(around_time)

    if target_mins is not None:
        matched: list[tuple[int, dict[str, Any]]] = []
        for ev in raw_events:
            ev_t = str(ev.get("time") or "")
            ev_mins = _parse_hhmm_minutes(ev_t[:5])
            if ev_mins is None:
                continue
            raw_diff = abs(ev_mins - target_mins)
            diff = min(raw_diff, (24 * 60) - raw_diff)
            if diff <= win_m:
                matched.append((diff, ev))
        matched.sort(key=lambda pair: pair[0])
        selected = [ev for _, ev in matched[:lim]]
    else:
        selected = raw_events[:lim]

    compact_events = [
        {
            "time": e.get("time"),
            "iso": e.get("iso"),
            "category": e.get("category"),
            "severity": e.get("severity"),
            "title": e.get("title"),
            "detail": e.get("detail"),
        }
        for e in selected
    ]
    return {
        "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        "category_filter": cat_clean,
        "around_time": around_time if target_mins is not None else None,
        "window_minutes": win_m if target_mins is not None else None,
        "total_24h_events": int(payload.get("total_24h", 0)),
        "counts_by_category": payload.get("counts", {}),
        "events": compact_events,
    }


def build_plan_summary(
    coordinator: Any,
    *,
    day: str = "today",
) -> dict[str, Any]:
    """Return compressed 48h DP schedule blocks & key thresholds without dumping 96 raw rows."""
    data = coordinator.data if isinstance(getattr(coordinator, "data", None), dict) else {}
    sim = data.get("simulator_attrs") if isinstance(data.get("simulator_attrs"), dict) else {}
    day_clean = str(day or "today").strip().lower()
    if day_clean not in ("today", "tomorrow", "48h"):
        day_clean = "today"

    active_pid = str(sim.get("active_pairing_id") or "")
    comp_rows = sim.get("comparison_summaries") if isinstance(sim.get("comparison_summaries"), list) else []
    active_comp = next(
        (c for c in comp_rows if isinstance(c, dict) and str(c.get("pairing_id")) == active_pid),
        None,
    )

    out: dict[str, Any] = {
        "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        "active_pairing_label": sim.get("active_pairing_label"),
        "last_recalculated": sim.get("last_recalculated"),
        "offpeak_charge_mode": sim.get("offpeak_charge_mode"),
        "solar_forecast_estimate": sim.get("solar_forecast_estimate"),
        "risk_optimization": {
            "mode": sim.get("risk_optimization_mode"),
            "weights": sim.get("risk_weights"),
            "p10_load_buffer_pct": sim.get("p10_load_buffer_pct"),
            "p10_load_source": sim.get("p10_load_source"),
            "min_soc_p10_pct": sim.get("min_soc_p10_pct"),
            "end_of_day_soc_p10_pct": sim.get("end_of_day_soc_p10_pct"),
            "end_of_day_soc_p90_pct": sim.get("end_of_day_soc_p90_pct"),
            "p10_peak_import_kwh": sim.get("p10_peak_import_kwh"),
            "summary": sim.get("risk_summary"),
        } if sim.get("risk_optimization_mode") else None,
        "break_even_export_p": sim.get("break_even_export_p"),
        "peak_charge_trigger_p": sim.get("peak_charge_trigger_p"),
        "end_of_day_soc_pct": sim.get("end_of_day_soc_pct"),
        "end_of_48h_soc_pct": sim.get("end_of_48h_soc_pct"),
        "has_tomorrow_import_rates": sim.get("has_tomorrow_import_rates"),
        "has_tomorrow_export_rates": sim.get("has_tomorrow_export_rates"),
        "clipped_solar_48h_kwh": sim.get("clipped_solar_48h_kwh"),
        "today_net_gbp": active_comp.get("today_net_gbp") if active_comp else None,
        "tomorrow_net_gbp": active_comp.get("tomorrow_net_gbp") if active_comp else None,
        "carryover_kwh": active_comp.get("carryover_kwh") if active_comp else None,
        "carryover_note": active_comp.get("carryover_note") if active_comp else None,
    }
    if isinstance(sim.get("ev_plan"), dict):
        out["ev_plan"] = sim.get("ev_plan")
    if day_clean in ("today", "48h"):
        out["today_blocks"] = _compress_plan_rows(list(sim.get("active_plan") or []))
    if day_clean in ("tomorrow", "48h"):
        out["tomorrow_blocks"] = _compress_plan_rows(list(sim.get("active_plan_tomorrow") or []))
    if comp_rows:
        out["tariff_comparison_top3"] = [
            {
                "label": c.get("label"),
                "today_net_gbp": c.get("today_net_gbp"),
                "total_48h_net_gbp": c.get("total_48h_net_gbp"),
                "is_active": bool(c.get("is_active")),
                "is_best_48h": bool(c.get("is_best_48h")),
            }
            for c in sorted(
                (r for r in comp_rows if isinstance(r, dict)),
                key=lambda x: float(x.get("total_48h_net_gbp") or 9999.0),
            )[:3]
        ]
    return out


def build_savings_summary(
    coordinator: Any,
    *,
    days_limit: int = 7,
) -> dict[str, Any]:
    """Return today's running bill plus verified savings vs Basic Timer & Standard Tariff and Tariff Watchdog."""
    lim = max(1, min(30, int(days_limit or 7)))
    lg = get_savings_ledger_payload(coordinator)
    yday = lg.get("yesterday")
    wd = lg.get("tariff_watchdog") or {}
    recent_days = list(lg.get("days") or [])[-lim:]

    # Live running totals for today so AI assistants always see today's bill (not "unavailable")
    data = coordinator.data if isinstance(getattr(coordinator, "data", None), dict) else {}
    stor = getattr(coordinator, "storage", None)
    billing = ((stor.data or {}).get("daily_billing") or {}) if stor is not None else {}
    today_spend = data.get("daily_electricity_spend_gbp")
    today_rebate = data.get("daily_electricity_rebate_gbp")
    today_net = data.get("daily_net_electricity_cost_gbp")
    if today_spend is None and isinstance(billing, dict) and billing.get("date"):
        st_chg = float(billing.get("standing_charge_gbp", 0.0) or 0.0)
        today_spend = round(float(billing.get("import_cost_gbp", 0.0) or 0.0) + st_chg, 2)
    if today_rebate is None and isinstance(billing, dict) and billing.get("date"):
        today_rebate = round(float(billing.get("rebate_gbp", 0.0) or 0.0), 2)
    if today_net is None and (today_spend is not None or today_rebate is not None):
        today_net = round(float(today_spend or 0.0) - float(today_rebate or 0.0), 2)

    today_summary: dict[str, Any] | None = None
    if today_net is not None or (isinstance(billing, dict) and billing.get("date")):
        today_summary = {
            "date": str(billing.get("date") or ""),
            "spend_gbp": round(float(today_spend or 0.0), 2),
            "export_credit_gbp": round(float(today_rebate or 0.0), 2),
            "net_cost_gbp": round(float(today_net or 0.0), 2),
            "import_kwh": round(float(billing.get("import_kwh", 0.0) or 0.0), 2),
            "export_kwh": round(float(billing.get("export_kwh", 0.0) or 0.0), 2),
            "note": "Running total for today so far; verified Daily Score is calculated at midnight.",
        }

    return {
        "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        "today": today_summary,
        "live_days_30d": lg.get("live_days_30d", 0),
        "shadow_days_30d": lg.get("shadow_days_30d", 0),
        "avg_score_30d": lg.get("avg_score_30d"),
        "avg_grade_30d": lg.get("avg_grade_30d"),
        "avg_gap_to_best_possible_30d_gbp": lg.get("avg_regret_30d_gbp"),
        "gridiq_gain_vs_basic_timer_30d_gbp": lg.get("gridiq_gain_vs_basic_timer_30d_gbp", 0.0),
        "basic_timer_legacy_days_30d": lg.get("basic_timer_legacy_days_30d", 0),
        "total_savings_vs_standard_tariff_30d_gbp": lg.get("total_savings_vs_standard_tariff_30d_gbp", 0.0),
        "total_savings_vs_standard_tariff_all_gbp": lg.get("total_savings_vs_standard_tariff_all_gbp", 0.0),
        "standard_tariff_benchmark": lg.get("standard_tariff_benchmark"),
        "shadow_potential_30d_gbp": lg.get("shadow_potential_30d_gbp", 0.0),
        "yesterday": (
            {
                "date": yday.get("date"),
                "operating_mode": yday.get("operating_mode"),
                "actual_net_gbp": yday.get("actual_adj_net_gbp", yday.get("actual_net_gbp")),
                "cash_net_gbp": yday.get("actual_net_gbp"),
                "best_possible_net_gbp": yday.get("oracle_net_gbp"),
                "daily_score_pct": yday.get("score_pct"),
                "grade": yday.get("grade"),
                "gap_to_best_possible_gbp": yday.get("regret_gbp"),
                "savings_vs_standard_tariff_gbp": yday.get("savings_vs_standard_tariff_gbp"),
                "gridiq_gain_vs_basic_timer_gbp": yday.get("gridiq_gain_vs_basic_timer_gbp"),
                "basic_timer_legacy_fallback": bool(yday.get("basic_timer_legacy_fallback", False)),
                "reason_label": yday.get("reason_label"),
            }
            if isinstance(yday, dict)
            else None
        ),
        "tariff_watchdog": {
            "active_pairing_label": wd.get("active_pairing_label"),
            "best_pairing_label": wd.get("best_pairing_label"),
            "consider_switching": bool(wd.get("consider_switching", False)),
            "switch_monthly_savings_gbp": wd.get("switch_monthly_savings_gbp", 0.0),
            "rankings_top3": list(wd.get("rankings") or [])[:3],
        },
        "recent_days": [
            {
                "date": d.get("date"),
                "operating_mode": d.get("operating_mode"),
                "actual_net_gbp": d.get("actual_net_gbp"),
                "vs_standard_gbp": d.get("savings_vs_standard_tariff_gbp"),
                "vs_basic_timer_gbp": d.get("gridiq_gain_vs_basic_timer_gbp"),
                "score_pct": d.get("score_pct"),
                "grade": d.get("grade"),
                "legacy_fallback": bool(d.get("basic_timer_legacy_fallback", False)),
                "reason": d.get("reason_label"),
            }
            for d in recent_days
            if isinstance(d, dict)
        ],
    }


def build_health_check_summary(coordinator: Any) -> dict[str, Any]:
    """Return Tier 2 read-only Health Checks + compact active 24h adapter conflict summary."""
    hc = run_health_checks(coordinator)
    stor = getattr(coordinator, "storage", None)
    raw_events = (
        stor.get_adapter_events()
        if stor is not None and hasattr(stor, "get_adapter_events")
        else []
    )
    active_conflicts = [
        {
            "adapter": e.get("adapter"),
            "label": e.get("label") or e.get("entity_label"),
            "summary": e.get("summary") or e.get("message") or e.get("detail"),
        }
        for e in (raw_events if isinstance(raw_events, list) else [])
        if isinstance(e, dict) and not e.get("dismissed") and e.get("active", True)
    ]
    return {
        "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        **hc,
        "active_conflict_count": len(active_conflicts),
        "active_conflicts": active_conflicts[:5],
    }


# ---------------------------------------------------------------------------
# Home Assistant LLM API & 5 Read-Only Tool Subclasses (HA 2026.10+ compatible)
# ---------------------------------------------------------------------------

if ha_llm is not None:
    _TOOL_ANNOTATIONS_CLS = getattr(ha_llm, "ToolAnnotations", None)
    _READ_ONLY_ANNOTATIONS = (
        _TOOL_ANNOTATIONS_CLS(
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        )
        if _TOOL_ANNOTATIONS_CLS is not None
        else None
    )

    class _BaseGridIQReadOnlyTool(ha_llm.Tool):
        """Shared base enforcing `integration = 'gridiq'` & read-only MCP annotations."""

        integration = DOMAIN
        if _READ_ONLY_ANNOTATIONS is not None:
            annotations = _READ_ONLY_ANNOTATIONS

    class GridIQSystemStatusTool(_BaseGridIQReadOnlyTool):
        """Read-only live battery, solar, grid, tariff, EV, heat pump, and dispatch status."""

        name = "gridiq_get_system_status"
        title = "Get GridIQ System Status"
        description = (
            "Get live GridIQ Energy Controller status including battery SoC, solar PV, grid & home "
            "power, active import/export rates, operating mode, runway, EV/heat pump status, and "
            "active plan override. Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                return _wrap_tool_result(build_system_status_payload(coord))
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQExplainDecisionsTool(_BaseGridIQReadOnlyTool):
        """Read-only 24h causal Decision Timeline ('Why did GridIQ do that?')."""

        name = "gridiq_explain_decisions"
        title = "Explain GridIQ Decisions"
        description = (
            "Explain GridIQ's recent decisions from the 24-hour Decision Timeline "
            "(e.g. 'Why did GridIQ export at 16:30?' or 'Why did the EV pause?'). Supports "
            "optional category and HH:MM around_time filtering. Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("around_time"): str,
                vol.Optional("window_minutes", default=90): vol.All(
                    vol.Coerce(int), vol.Range(min=15, max=720)
                ),
                vol.Optional("category", default="all"): vol.In(
                    ("all", *TIMELINE_CATEGORIES)
                ),
                vol.Optional("limit", default=12): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=50)
                ),
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                return _wrap_tool_result(
                    build_decision_timeline_summary(
                        coord,
                        category=args.get("category"),
                        around_time=args.get("around_time"),
                        window_minutes=int(args.get("window_minutes", 90)),
                        limit=int(args.get("limit", 12)),
                    )
                )
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQGetPlanTool(_BaseGridIQReadOnlyTool):
        """Read-only compressed 48h DP schedule blocks & rate thresholds."""

        name = "gridiq_get_plan"
        title = "Get GridIQ 48h Plan"
        description = (
            "Get GridIQ's optimized charge/export schedule compressed into readable time blocks "
            "for today, tomorrow, or the full 48h horizon, plus break-even export rate, carryover "
            "kWh, and top tariff comparisons. Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("day", default="today"): vol.In(("today", "tomorrow", "48h")),
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                return _wrap_tool_result(
                    build_plan_summary(coord, day=str(args.get("day", "today")))
                )
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQGetSavingsSummaryTool(_BaseGridIQReadOnlyTool):
        """Read-only Verified Savings vs Basic Timer & Standard Tariff + Tariff Watchdog."""

        name = "gridiq_get_savings_summary"
        title = "Get GridIQ Savings Summary"
        description = (
            "Get today's running electricity cost and export credit, verified rolling 30-day savings "
            "against a Basic Off-Peak Timer and Standard Variable tariff, yesterday's Daily Score, "
            "grade, and Best Possible benchmark, plus the 30-day Tariff Watchdog comparison. Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("days_limit", default=7): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=30)
                ),
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                return _wrap_tool_result(
                    build_savings_summary(coord, days_limit=int(args.get("days_limit", 7)))
                )
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQGetHealthCheckTool(_BaseGridIQReadOnlyTool):
        """Read-only Tier 2 Health Check & active 24h adapter conflict summary."""

        name = "gridiq_get_health_check"
        title = "Run GridIQ Health Check"
        description = (
            "Run GridIQ's read-only System Health Check (telemetry sensors, power direction checks, "
            "dispatch readiness, external app conflicts, tariff rates, recorder health, and "
            "commissioning scorecard status). Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                return _wrap_tool_result(build_health_check_summary(coord))
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQReviewSetupTool(_BaseGridIQReadOnlyTool):
        """Read-only configuration & tuning audit ('Review my GridIQ setup')."""

        name = "gridiq_review_setup"
        title = "Review GridIQ Setup & Tuning"
        description = (
            "Run a read-only audit of the homeowner's GridIQ settings and tuning (inverter AC rating vs "
            "export limit, battery efficiency learning, wear cost vs tariff spread, Tariff Watchdog "
            "opportunities, Shadow Mode, holiday/unusual load exclusions, thermal calibration, and health "
            "warnings). Strictly read-only."
        )
        parameters = vol.Schema(
            {
                vol.Optional("entry_id"): str,
            }
        )

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: Any,
            llm_context: Any,
        ) -> Any:
            args = getattr(tool_input, "tool_args", {}) or {}
            try:
                coord = _resolve_coordinator(hass, args.get("entry_id"), require_llm_enabled=True)
                from .engines.plan_explainer import build_setup_review

                return _wrap_tool_result(build_setup_review(coord))
            except HomeAssistantError as err:
                return _wrap_tool_result({"error": str(err)})

    class GridIQReadOnlyAPI(ha_llm.API):
        """Scoped read-only Home Assistant LLM API exposing GridIQ's 6 explanation & audit tools."""

        def __init__(self, hass: HomeAssistant) -> None:
            super().__init__(hass=hass, id=LLM_API_ID, name=LLM_API_NAME)
            self._tools: list[Any] = [
                GridIQSystemStatusTool(),
                GridIQExplainDecisionsTool(),
                GridIQGetPlanTool(),
                GridIQGetSavingsSummaryTool(),
                GridIQGetHealthCheckTool(),
                GridIQReviewSetupTool(),
            ]

        async def async_get_api_instance(self, llm_context: Any) -> Any:
            return ha_llm.APIInstance(
                api=self,
                api_prompt=API_PROMPT,
                llm_context=llm_context,
                tools=list(self._tools),
            )


def sync_llm_api_registration(hass: HomeAssistant) -> bool:
    """Register `GridIQ (Read-Only)` iff >=1 loaded hub enables `enable_llm_api`; unregister otherwise."""
    if ha_llm is None or not hasattr(ha_llm, "async_register_api"):
        return False

    domain_data = hass.data.setdefault(DOMAIN, {})
    has_enabled = bool(get_enabled_llm_coordinators(hass))
    unreg = domain_data.get("_llm_api_unreg")

    if has_enabled:
        if unreg is None:
            api = GridIQReadOnlyAPI(hass)
            unreg_cb = ha_llm.async_register_api(hass, api)
            domain_data["_llm_api_unreg"] = unreg_cb if callable(unreg_cb) else True
            _LOGGER.info("GridIQ registered opt-in Read-Only Assist/MCP API (%s)", LLM_API_ID)
        return True

    if unreg is not None:
        if callable(unreg):
            try:
                unreg()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GridIQ LLM API unregister error: %s", err)
        domain_data.pop("_llm_api_unreg", None)
        _LOGGER.info("GridIQ unregistered Read-Only Assist/MCP API (%s)", LLM_API_ID)
    return False
