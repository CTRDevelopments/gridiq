"""Hybrid "Explain This Plan" Engine (Zero-LLM Instant Explainers + Multi-Turn HA Conversation Agents).

Provides two read-only layers inside the GridIQ Energy card without storing API keys
or running heavy models directly on low-RAM hosts (e.g. Home Assistant Blue / Pi):

1. Layer 1 — Built-In Zero-LLM Instant Explainer (`gridiq_builtin`):
   Answers the 7 most common questions (current action, export stop / reserve floor,
   next charge window, EV status, today's & yesterday's savings, warnings/conflicts,
   and a full read-only "Review my setup" configuration audit) in <5 ms with zero
   hallucinated numbers.

2. Layer 2 — Multi-Turn Free-Form Chat via Home Assistant Native Conversation Agents:
   Auto-detects any LLM Conversation Agent connected in Home Assistant (Google Gemini,
   OpenAI / ChatGPT, Anthropic Claude, LAN Ollama, llama.cpp, etc.), passes a compact
   plain-English telemetry brief, preserves HA `conversation_id` across follow-up turns,
   and falls back cleanly to Layer 1 on timeout/error.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..const import CONF_INVERTER_OFFGRID_LIMIT_KW
from ..currency import resolve_currency_spec
from ..llm_api import (
    build_decision_timeline_summary,
    build_health_check_summary,
    build_plan_summary,
    build_savings_summary,
    build_system_status_payload,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

BUILTIN_AGENT_ID = "gridiq_builtin"
_LLM_CALL_TIMEOUT_SEC = 28.0

QUICK_EXPLAIN_TOPICS: tuple[dict[str, str], ...] = (
    {"id": "why_now", "label": "Why this action now?"},
    {"id": "why_export_stop", "label": "Why stop exporting?"},
    {"id": "next_charge", "label": "Next charge & target?"},
    {"id": "ev_status", "label": "Why is EV paused/charging?"},
    {"id": "savings_check", "label": "Today's savings & score?"},
    {"id": "health_check", "label": "Any warnings or conflicts?"},
    {"id": "review_setup", "label": "Review my setup"},
)

_NON_LLM_CONVERSATION_IDS: tuple[str, ...] = (
    "conversation.home_assistant",
)


def _classify_agent_provider(entity_id: str, friendly_name: str) -> str:
    """Return a clean human-friendly provider label for a conversation.* entity."""
    blob = f"{entity_id} {friendly_name}".lower()
    if "gemini" in blob or "google" in blob:
        return "Google Gemini"
    if "anthropic" in blob or "claude" in blob:
        return "Anthropic Claude"
    if "openai" in blob or "chatgpt" in blob or "gpt" in blob:
        return "OpenAI / ChatGPT"
    if "ollama" in blob:
        return "Ollama (Local)"
    if "llama" in blob or "local" in blob:
        return "Local LLM"
    if "openrouter" in blob:
        return "OpenRouter"
    if "groq" in blob:
        return "Groq"
    return "HA AI Agent"


def list_available_conversation_agents(hass: HomeAssistant) -> dict[str, Any]:
    """Discover configured Home Assistant LLM Conversation Agents (excluding basic rule-based Assist)."""
    agents: list[dict[str, Any]] = [
        {
            "agent_id": BUILTIN_AGENT_ID,
            "name": "GridIQ Instant (Zero-LLM · Local)",
            "provider": "Built-In",
            "is_llm": False,
        }
    ]
    llm_agents: list[dict[str, Any]] = []

    try:
        states = hass.states.async_all("conversation")
    except Exception:  # noqa: BLE001
        states = []
        raw_states = getattr(hass.states, "_states", None)
        if isinstance(raw_states, dict):
            states = [st for eid, st in raw_states.items() if str(eid).startswith("conversation.")]

    for st in sorted(states, key=lambda s: str(getattr(s, "entity_id", ""))):
        eid = str(getattr(st, "entity_id", "") or "").strip()
        if not eid or eid in _NON_LLM_CONVERSATION_IDS:
            continue
        state_val = str(getattr(st, "state", "") or "").strip().lower()
        if state_val in ("unavailable",):
            continue
        attrs = getattr(st, "attributes", None) or {}
        fname = str(attrs.get("friendly_name") or eid.split(".", 1)[-1].replace("_", " ").title()).strip()
        provider = _classify_agent_provider(eid, fname)
        entry = {
            "agent_id": eid,
            "name": fname,
            "provider": provider,
            "is_llm": True,
        }
        llm_agents.append(entry)
        agents.append(entry)

    default_agent_id = llm_agents[0]["agent_id"] if llm_agents else BUILTIN_AGENT_ID
    return {
        "agents": agents,
        "default_agent_id": default_agent_id,
        "has_llm_agent": bool(llm_agents),
        "quick_topics": list(QUICK_EXPLAIN_TOPICS),
    }


def _infer_topic_from_question(question: str, last_topic: str | None = None) -> str:
    """Route a free-form question to the closest deterministic topic when Built-In Instant is used."""
    q = str(question or "").strip().lower()
    if any(k in q for k in ("review", "audit", "optimal", "config", "setup", "tuning", "settings", "improve")):
        return "review_setup"
    if any(k in q for k in ("export", "sell", "dump", "stop export", "discharge", "floor", "reserve")):
        return "why_export_stop"
    if any(k in q for k in ("charge", "cheap", "off-peak", "offpeak", "tonight", "overnight", "target")):
        return "next_charge"
    if any(k in q for k in ("ev", "car", "charger", "ohme", "zappi", "hypervolt", "ocpp", "tesla", "plug")):
        return "ev_status"
    if any(k in q for k in ("saving", "ledger", "score", "cost", "spend", "bill", "best possible", "profit", "yesterday", "today")):
        return "savings_check"
    if any(k in q for k in ("health", "warn", "alert", "conflict", "error", "fault", "offline")):
        return "health_check"
    if last_topic and any(k in q for k in ("tomorrow", "more", "why", "detail", "what about", "explain")):
        return last_topic
    return "why_now"


def build_setup_review(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Run a strictly read-only, plain-English configuration and tuning audit."""
    curr = str(resolve_currency_spec(coordinator.hass, coordinator.config).symbol or "£")
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    controls = coordinator.controls if isinstance(getattr(coordinator, "controls", None), dict) else {}
    data = coordinator.data if isinstance(getattr(coordinator, "data", None), dict) else {}
    stor = getattr(coordinator, "storage", None)
    stor_data = (stor.data or {}) if stor is not None else {}
    persisted = stor_data.get("persisted_controls") or {}

    findings: list[dict[str, str]] = []
    strengths: list[str] = []

    def _add(severity: str, area: str, summary: str, suggestion: str) -> None:
        findings.append(
            {
                "severity": severity,
                "area": area,
                "summary": summary,
                "suggestion": suggestion,
            }
        )

    # 1. Inverter Continuous AC Rating vs Max Export Rate (DNO / G99)
    max_exp = float(controls.get("max_export_rate", 0.0) or 0.0)
    max_chg = float(controls.get("max_charge_rate", 0.0) or 0.0)
    batt_cap = float(controls.get("battery_capacity", 20.0) or 20.0)
    user_set_ac = CONF_INVERTER_OFFGRID_LIMIT_KW in cfg or "inverter_offgrid_limit_kw" in persisted
    inv_ac = float(controls.get("inverter_offgrid_limit_kw", 7.0) or 7.0)
    phases = 3 if str(cfg.get("phase_mode") or "single").lower() == "three" else 1
    total_inv_ac = inv_ac * phases

    if not user_set_ac:
        _add(
            "warn",
            "Inverter AC Rating",
            "Your Inverter Continuous AC Rating has not been explicitly saved yet.",
            "Open Settings -> Devices & Services -> GridIQ -> Configure -> Inverter, Battery & Grid and enter your inverter's real per-phase kW rating.",
        )
    elif max_exp > 0.1 and total_inv_ac < max_exp - 0.1:
        _add(
            "warn",
            "Export vs Inverter Rating",
            f"Total Inverter AC Rating ({total_inv_ac:.1f} kW) is lower than Max Export Rate ({max_exp:.1f} kW).",
            "Check both values under Hardware & Limits — your inverter cannot export more than its continuous AC rating minus live house load.",
        )
    else:
        strengths.append(f"Inverter AC Rating ({total_inv_ac:.1f} kW total) and Export Limit ({max_exp:.1f} kW) are aligned.")

    # 2. Battery Learning & Efficiency Alignment
    bl = stor_data.get("battery_learning") if isinstance(stor_data.get("battery_learning"), dict) else {}
    cap_samples = int(bl.get("capacity_samples_count", 0) or 0)
    rte_samples = int(bl.get("rte_samples_count", 0) or 0)
    learned_rte = bl.get("learned_rte")
    apply_learned = bool(controls.get("apply_learned_battery", False))
    nom_inv = float(controls.get("inverter_efficiency", 0.96) or 0.96)
    nom_dc = float(controls.get("round_trip_efficiency", 0.92) or 0.92)
    nom_ac_rte = (nom_inv * nom_inv) * nom_dc

    if (cap_samples >= 3 or rte_samples >= 1) and not apply_learned:
        _add(
            "tip",
            "Learned Battery Stats",
            f"GridIQ has learned from {cap_samples} capacity cycles and {rte_samples} round-trip loops, but Apply Learned Battery Stats is currently OFF.",
            "Turn on Apply Learned Battery Stats under Learning -> Battery Health & Learning so the 48-hour schedule uses your measured capacity and efficiency.",
        )
    elif learned_rte is not None and abs(float(learned_rte) - nom_ac_rte) >= 0.05 and not apply_learned:
        _add(
            "tip",
            "Efficiency Mismatch",
            f"Measured round-trip efficiency ({float(learned_rte) * 100:.1f}%) differs from your manual nominal setting ({nom_ac_rte * 100:.1f}%).",
            "Enable Apply Learned Battery Stats or adjust your nominal Inverter / Battery DC efficiency sliders.",
        )
    elif apply_learned and (cap_samples > 0 or rte_samples > 0):
        strengths.append("Learned battery capacity and efficiency are actively applied to your 48-hour schedule.")

    # 3. Battery Wear Cost & Export Spread Sanity
    wear_p = float(controls.get("battery_wear_cost", 0.02) or 0.0) * 100.0
    margin_pct = float(controls.get("arbitrage_margin", 10.0) or 0.0)
    if wear_p >= 6.0 and max_exp > 0.5:
        _add(
            "tip",
            "Battery Wear Cost",
            f"Battery Wear Cost is relatively high ({wear_p:.1f}p/kWh) alongside a {margin_pct:.0f}% minimum profit margin.",
            "Double-check that your wear cost isn't blocking profitable off-peak charging or peak export trades.",
        )

    # 4. Shadow Mode & Tariff Watchdog
    from .load_forecaster import get_shadow_mode_status

    sh = get_shadow_mode_status(coordinator)
    if sh.get("active") and not sh.get("auto_enforced"):
        _add(
            "info",
            "Shadow Mode Active",
            "GridIQ is currently in manual Shadow Mode (planning and scoring only, without sending commands to your inverter).",
            "Switch Shadow Mode off under Settings once you are happy with the planned schedule.",
        )

    savings = build_savings_summary(coordinator, days_limit=7)
    wd = savings.get("tariff_watchdog") or {}
    if wd.get("consider_switching") and float(wd.get("switch_monthly_savings_gbp", 0.0) or 0.0) > 1.0:
        _add(
            "tip",
            "Tariff Watchdog",
            f"Based on your verified usage, {wd.get('best_pairing_label')} could save around {curr}{float(wd['switch_monthly_savings_gbp']):.2f}/month over {wd.get('active_pairing_label')}.",
            "Review the Tariff Watchdog breakdown inside the Verified Savings Ledger.",
        )

    # 5. Household Load Learning Holiday/Anomaly Hygiene
    load_snap = data.get("load_learning") if isinstance(data.get("load_learning"), dict) else {}
    excl_cnt = int(load_snap.get("excluded_days_count", 0) or 0)
    if excl_cnt > 0:
        strengths.append(f"Holiday & unusual-day filter is protecting your 7-day load profiles ({excl_cnt} unusual/holiday day(s) automatically excluded).")

    # 6. Thermal Calibration & Coupled Strategy
    if getattr(coordinator, "heat_pump_enabled", False):
        hp_attrs = data.get("predicted_hp_attrs") if isinstance(data.get("predicted_hp_attrs"), dict) else {}
        cal_adv = hp_attrs.get("calibration_advisor") if isinstance(hp_attrs.get("calibration_advisor"), dict) else {}
        if cal_adv.get("available"):
            _add(
                "tip",
                "Heat Pump Calibration",
                str(cal_adv.get("title") or "A good weather window is available to refresh your home heat-loss model."),
                "Check the banner on the GridIQ Thermal Live tab to approve or snooze the suggested test.",
            )

    # 7. System Health & External App Conflicts
    health = build_health_check_summary(coordinator)
    conflicts = health.get("adapter_conflicts") or []
    alerts = health.get("active_alerts") or []
    if conflicts:
        _add(
            "warn",
            "External App Conflicts",
            f"{len(conflicts)} active external control conflict(s) detected in the last 24 hours.",
            "Check Settings -> System Actions & Adapter Health to see which app or schedule is competing with GridIQ.",
        )
    else:
        strengths.append("No external app conflicts or system health alerts are active.")
    if alerts:
        _add(
            "warn",
            "Active Health Alerts",
            f"{len(alerts)} system health alert(s) currently need attention.",
            "Review the Health Check panel under Settings.",
        )

    # 8. Charge Rate vs Pack Size check
    if batt_cap >= 40.0 and max_chg > 0.0 and (batt_cap / max_chg) > 12.0:
        _add(
            "info",
            "Charge Speed vs Battery Size",
            f"At {max_chg:.1f} kW, a full refill of your {batt_cap:.0f} kWh battery takes more than 12 hours.",
            "Confirm Max Charge Rate reflects your inverter's real safe charging speed so overnight windows aren't under-utilized.",
        )

    overall = "needs_attention" if any(f["severity"] == "warn" for f in findings) else ("good_with_tips" if findings else "optimal")
    return {
        "overall_status": overall,
        "findings_count": len(findings),
        "findings": findings,
        "strengths": strengths,
        "read_only": True,
    }


def build_deterministic_explanation(
    coordinator: GridIQCoordinator,
    *,
    topic: str | None = None,
    question: str = "",
    last_topic: str | None = None,
) -> str:
    """Generate a fast, accurate, plain-English explanation directly from GridIQ's live state."""
    eff_topic = str(topic or "").strip().lower() or _infer_topic_from_question(question, last_topic=last_topic)
    curr = str(resolve_currency_spec(coordinator.hass, coordinator.config).symbol or "£")
    status = build_system_status_payload(coordinator)
    plan = build_plan_summary(coordinator, day="today")
    timeline = build_decision_timeline_summary(coordinator, limit=6)
    savings = build_savings_summary(coordinator, days_limit=7)
    health = build_health_check_summary(coordinator)

    batt = status.get("battery") or {}
    disp = status.get("dispatcher") or {}
    tariff = status.get("tariff") or {}
    ev = status.get("ev") or {}
    hp = status.get("heat_pump") or {}
    controls = coordinator.controls or {}

    soc_pct = batt.get("soc_pct")
    soc_txt = f"{float(soc_pct):.0f}%" if soc_pct is not None else "unknown charge level"
    cur_mode = str(disp.get("current_action") or disp.get("mode") or "Self-Use")
    imp_p = tariff.get("current_import_p")
    exp_p = tariff.get("current_export_p")
    rate_txt = (
        f"Import {float(imp_p):.1f}p · Export {float(exp_p):.1f}p/kWh"
        if imp_p is not None and exp_p is not None
        else "Active tariff rates loaded"
    )
    blocks = list(plan.get("today_blocks") or plan.get("blocks") or [])
    events = list(timeline.get("events") or [])

    if eff_topic == "review_setup":
        rev = build_setup_review(coordinator)
        lines = []
        if rev["findings"]:
            lines.append(f"I reviewed your GridIQ setup and found **{len(rev['findings'])} item(s)** worth checking:")
            for f in rev["findings"][:6]:
                icon = "⚠️" if f["severity"] == "warn" else ("💡" if f["severity"] == "tip" else "ℹ️")
                lines.append(f"{icon} **{f['area']}:** {f['summary']} {f['suggestion']}")
        else:
            lines.append("✅ **Your GridIQ setup looks well-tuned** — no configuration mismatches or conflicts found.")
        if rev["strengths"]:
            lines.append("• **Looking good:** " + " ".join(rev["strengths"][:3]))
        return "\n".join(lines)

    if eff_topic == "why_now":
        lines = [
            f"Right now GridIQ is in **{cur_mode}** with the battery at **{soc_txt}** ({rate_txt})."
        ]
        if disp.get("shadow_mode_active"):
            lines.append("• **Shadow Mode is active** — GridIQ is planning and scoring without sending commands to your inverter.")
        if disp.get("override_active"):
            lines.append(f"• **Plan Override active:** {disp.get('override_label') or 'Manual override'}.")
        reason = str((coordinator.data.get("target_export_attrs") or {}).get("reason") or "").strip()
        if reason:
            lines.append(f"• **Current reason:** {reason}")
        if events:
            latest = events[0]
            lines.append(f"• **Latest change ({latest.get('time', '')}):** {latest.get('title', '')} — {latest.get('detail', '')}")
        if blocks:
            nxt = blocks[0]
            lines.append(
                f"• **Current/next planned window ({nxt.get('start', '')}–{nxt.get('end', '')}):** {nxt.get('action', '')} "
                f"(battery {nxt.get('start_soc_pct', '?')}% → {nxt.get('end_soc_pct', '?')}%)."
            )
        return "\n".join(lines)

    if eff_topic == "why_export_stop":
        min_soc = float(controls.get("min_target_soc", 15.0))
        max_exp = float(controls.get("max_export_rate", 0.0))
        inv_ac = float(controls.get("inverter_offgrid_limit_kw", 7.0))
        exp_blocks = [b for b in blocks if "export" in str(b.get("action") or "").lower()]
        lines = [f"Your battery is currently at **{soc_txt}** (End-of-Day Minimum Reserve: **{min_soc:.0f}%**, Max Export Rate: **{max_exp:.1f} kW**, Inverter AC Rating: **{inv_ac:.1f} kW/ph**)."]
        if max_exp <= 0.05:
            lines.append("• Voluntary battery export is turned off because **Max Export Rate (DNO / G99)** is set to `0.0 kW`.")
        elif exp_blocks:
            b0 = exp_blocks[0]
            lines.append(
                f"• **Next planned export window:** {b0.get('start', '')}–{b0.get('end', '')} "
                f"({b0.get('action', 'Export')}, battery {b0.get('start_soc_pct', '?')}% → {b0.get('end_soc_pct', '?')}%)."
            )
            lines.append(
                f"• Export stops at **{b0.get('end_soc_pct', min_soc)}%** to keep enough stored energy for upcoming house demand until the next cheaper charge window (plus your {min_soc:.0f}% reserve floor and wear/margin threshold)."
            )
        else:
            lines.append(
                "• **No voluntary export is planned over the next 24 hours** — keeping stored energy for household load (avoiding higher import rates) saves more than exporting after conversion losses and battery wear."
            )
        exp_events = [e for e in events if "export" in f"{e.get('title', '')} {e.get('detail', '')}".lower()]
        if exp_events:
            ev0 = exp_events[0]
            lines.append(f"• **Recent export note ({ev0.get('time', '')}):** {ev0.get('title', '')} — {ev0.get('detail', '')}")
        return "\n".join(lines)

    if eff_topic == "next_charge":
        max_grid_soc = float(controls.get("max_grid_charge_soc", 95.0))
        max_chg = float(controls.get("max_charge_rate", 7.0))
        chg_blocks = [b for b in blocks if "charge" in str(b.get("action") or "").lower()]
        target_soc = (coordinator.data.get("overnight_target_attrs") or {}).get("target_soc_pct")
        lines = [f"Your battery is at **{soc_txt}** (Max Grid Charge Level: **{max_grid_soc:.0f}%**, Max Charge Rate: **{max_chg:.1f} kW**)."]
        if target_soc is not None:
            lines.append(f"• **Planned overnight target:** {float(target_soc):.0f}%.")
        if chg_blocks:
            c0 = chg_blocks[0]
            lines.append(
                f"• **Next charge window:** {c0.get('start', '')}–{c0.get('end', '')} "
                f"({c0.get('action', 'Charge')}, battery {c0.get('start_soc_pct', '?')}% → {c0.get('end_soc_pct', '?')}%)."
            )
            if len(chg_blocks) > 1:
                c1 = chg_blocks[1]
                lines.append(f"• **Following charge window:** {c1.get('start', '')}–{c1.get('end', '')} ({c1.get('start_soc_pct', '?')}% → {c1.get('end_soc_pct', '?')}%).")
        else:
            lines.append("• **No grid charge window is planned in the next 24 hours** — solar forecast and your current battery reserve already cover predicted demand.")
        return "\n".join(lines)

    if eff_topic == "ev_status":
        if not coordinator.ev_enabled:
            return "The EV Charging module is currently disabled in GridIQ settings."
        ev_mode = str(ev.get("status") or ev.get("mode") or "Idle")
        ev_soc = ev.get("vehicle_soc_pct")
        ev_pwr = ev.get("charger_power_kw")
        ev_attrs = coordinator.data.get("ev_status_attrs") or {}
        ev_reason = str(ev_attrs.get("decision_reason") or ev_attrs.get("reason") or "").strip()
        lines = [
            f"EV charger status: **{ev_mode}**"
            + (f" ({float(ev_pwr):.2f} kW)" if ev_pwr is not None else "")
            + (f" · Car battery: **{float(ev_soc):.0f}%**" if ev_soc is not None else "")
            + "."
        ]
        if ev_reason:
            lines.append(f"• **Reason:** {ev_reason}")
        if ev_attrs.get("target_soc_pct") is not None:
            lines.append(f"• **Target charge:** {float(ev_attrs['target_soc_pct']):.0f}% (ready by {ev_attrs.get('ready_by') or 'configured schedule'}).")
        ev_events = [e for e in events if e.get("category") == "ev"]
        if ev_events:
            e0 = ev_events[0]
            lines.append(f"• **Latest EV event ({e0.get('time', '')}):** {e0.get('title', '')} — {e0.get('detail', '')}")
        return "\n".join(lines)

    if eff_topic == "savings_check":
        today = savings.get("today") or {}
        yday = savings.get("yesterday") or {}
        lines = []
        if today:
            lines.append(
                f"• **Today so far:** Import cost {curr}{float(today.get('spend_gbp', 0.0)):.2f} · "
                f"Export credit {curr}{float(today.get('export_credit_gbp', 0.0)):.2f} · "
                f"Running net **{curr}{float(today.get('net_cost_gbp', 0.0)):.2f}**."
            )
        if yday and yday.get("date"):
            lines.append(
                f"• **Yesterday ({yday.get('date')}):** Actual {curr}{float(yday.get('actual_net_gbp', 0.0)):.2f} "
                f"vs Best Possible {curr}{float(yday.get('best_possible_net_gbp', 0.0)):.2f} · "
                f"Daily Score **{yday.get('daily_score_pct', '?')}% ({yday.get('grade', '-')})** · "
                f"Saved **{curr}{float(yday.get('savings_vs_standard_tariff_gbp', 0.0)):.2f}** vs Standard Tariff "
                f"(+{curr}{float(yday.get('gridiq_gain_vs_basic_timer_gbp', 0.0)):.2f} vs Basic Timer)."
            )
        if int(savings.get("live_days_30d") or 0) > 0:
            lines.append(
                f"• **Last 30 days ({savings.get('live_days_30d')} live days):** Saved **{curr}{float(savings.get('total_savings_vs_standard_tariff_30d_gbp', 0.0)):.2f}** vs Standard Tariff "
                f"(average Daily Score {savings.get('avg_score_30d', '?')}%)."
            )
        if not lines:
            lines.append("Savings tracking is active — your first verified Daily Score will appear after midnight rollover.")
        return "\n".join(lines)

    # health_check
    conflicts = health.get("adapter_conflicts") or []
    alerts = health.get("active_alerts") or []
    lines = [f"Overall hardware status: **{health.get('overall_status', 'ok').upper()}**."]
    if conflicts:
        lines.append(f"• **External app conflicts ({len(conflicts)}):** " + "; ".join(str(c.get("summary") or c.get("entity_label") or "") for c in conflicts[:3]))
    else:
        lines.append("• **External app conflicts:** None — no other apps or schedules are fighting GridIQ.")
    if alerts:
        lines.append(f"• **Active health alerts ({len(alerts)}):** " + "; ".join(str(a.get("title") or a.get("message") or "") for a in alerts[:3]))
    else:
        lines.append("• **System health alerts:** None active.")
    if hp and coordinator.heat_pump_enabled:
        lines.append(f"• **Heat Pump:** {hp.get('operating_mode', 'Standby')} · Indoor {hp.get('indoor_temp_c', '?')}°C.")
    return "\n".join(lines)


def _build_compact_llm_context(
    coordinator: GridIQCoordinator,
    *,
    include_setup_review: bool = False,
) -> str:
    """Build a compact plain-English JSON telemetry brief safe for both cloud and small 4B-8B local LLMs."""
    status = build_system_status_payload(coordinator)
    plan = build_plan_summary(coordinator, day="today")
    timeline = build_decision_timeline_summary(coordinator, limit=8)
    savings = build_savings_summary(coordinator, days_limit=3)
    health = build_health_check_summary(coordinator)
    brief: dict[str, Any] = {
        "currency": resolve_currency_spec(coordinator.hass, coordinator.config).symbol or "£",
        "now": dt_util.now().strftime("%Y-%m-%d %H:%M"),
        "battery": status.get("battery"),
        "controller": status.get("dispatcher"),
        "tariff": status.get("tariff"),
        "ev": status.get("ev") if coordinator.ev_enabled else None,
        "heat_pump": status.get("heat_pump") if coordinator.heat_pump_enabled else None,
        "next_24h_schedule": (plan.get("today_blocks") or [])[:12],
        "recent_changes": (timeline.get("events") or [])[:6],
        "savings": {
            "today_running_bill": savings.get("today"),
            "yesterday_verified": savings.get("yesterday"),
            "rolling_30d_saved_vs_standard_gbp": savings.get("total_savings_vs_standard_tariff_30d_gbp"),
            "rolling_30d_avg_daily_score_pct": savings.get("avg_score_30d"),
        },
        "health_status": health.get("overall_status"),
        "external_conflicts": len(health.get("adapter_conflicts") or []),
    }
    if include_setup_review:
        brief["setup_review"] = build_setup_review(coordinator)
    return json.dumps(brief, separators=(",", ":"), default=str)


def _extract_conversation_speech(resp: Any) -> str | None:
    """Extract plain text speech reply from HA `conversation.process` service response."""
    if not isinstance(resp, dict):
        return None
    inner = resp.get("response")
    if isinstance(inner, dict):
        speech = inner.get("speech")
        if isinstance(speech, dict):
            plain = speech.get("plain")
            if isinstance(plain, dict) and plain.get("speech"):
                return str(plain["speech"]).strip()
            if isinstance(plain, str) and plain.strip():
                return plain.strip()
    if isinstance(resp.get("speech"), str) and resp["speech"].strip():
        return resp["speech"].strip()
    return None


async def async_explain_plan(
    coordinator: GridIQCoordinator,
    *,
    question: str = "",
    topic: str | None = None,
    agent_id: str | None = None,
    conversation_id: str | None = None,
    history: list[dict[str, str]] | None = None,
    last_topic: str | None = None,
) -> dict[str, Any]:
    """Answer a user's question about the GridIQ plan using Built-In Instant or a multi-turn HA LLM Agent."""
    now_str = dt_util.now().strftime("%H:%M")
    info = list_available_conversation_agents(coordinator.hass)
    agents_by_id = {a["agent_id"]: a for a in info["agents"]}

    req_agent = str(agent_id or "").strip()
    if not req_agent or req_agent == "auto":
        chosen_id = info["default_agent_id"]
    elif req_agent in agents_by_id:
        chosen_id = req_agent
    else:
        chosen_id = BUILTIN_AGENT_ID

    chosen_meta = agents_by_id.get(
        chosen_id,
        {"agent_id": BUILTIN_AGENT_ID, "name": "GridIQ Instant", "provider": "Built-In", "is_llm": False},
    )

    q_clean = str(question or "").strip()
    if not q_clean and topic:
        q_clean = next((t["label"] for t in QUICK_EXPLAIN_TOPICS if t["id"] == topic), str(topic))

    eff_topic = str(topic or "").strip().lower() or _infer_topic_from_question(q_clean, last_topic=last_topic)

    if chosen_id == BUILTIN_AGENT_ID or not chosen_meta.get("is_llm"):
        ans = build_deterministic_explanation(
            coordinator,
            topic=eff_topic,
            question=q_clean,
            last_topic=last_topic,
        )
        return {
            "ok": True,
            "question": q_clean,
            "answer": ans,
            "mode": "builtin",
            "agent_id": BUILTIN_AGENT_ID,
            "agent_label": "GridIQ Instant (Local)",
            "conversation_id": None,
            "topic": eff_topic,
            "fallback_used": False,
            "time": now_str,
        }

    include_review = eff_topic == "review_setup" or any(
        k in q_clean.lower() for k in ("review", "audit", "optimal", "config", "setup", "tuning", "settings")
    )
    context_json = _build_compact_llm_context(coordinator, include_setup_review=include_review)
    conv_id_in = str(conversation_id or "").strip() or None

    recap_lines: list[str] = []
    if isinstance(history, list) and history and not conv_id_in:
        for turn in history[-2:]:
            if isinstance(turn, dict) and turn.get("q") and turn.get("a"):
                recap_lines.append(f"Previous Q: {str(turn['q'])[:160]}\nPrevious A: {str(turn['a'])[:240]}")
    recap_block = ("\n\nRECENT_CHAT:\n" + "\n".join(recap_lines)) if recap_lines else ""

    prompt = (
        "You are GridIQ's read-only home energy assistant. Answer concisely (3-5 short sentences or bullets) "
        "in friendly, plain everyday English for a homeowner using ONLY the verified data below. "
        "NEVER use internal developer jargon like 'Oracle', 'hindsight', 'DP', 'MPC', 'EWMA', 'sentinel', "
        "'regret', or 'deadband' — say 'Best Possible', 'Daily Score', '48-hour schedule', 'heating control', "
        "and 'battery charge level' instead. Do not invent numbers or claim to change settings.\n\n"
        f"GRIDIQ_STATE_JSON: {context_json}{recap_block}\n\n"
        f"USER_QUESTION: {q_clean}"
    )

    svc_data: dict[str, Any] = {"text": prompt, "agent_id": chosen_id}
    if conv_id_in:
        svc_data["conversation_id"] = conv_id_in

    try:
        resp = await asyncio.wait_for(
            coordinator.hass.services.async_call(
                "conversation",
                "process",
                svc_data,
                blocking=True,
                return_response=True,
            ),
            timeout=_LLM_CALL_TIMEOUT_SEC,
        )
        speech = _extract_conversation_speech(resp)
        conv_id_out = (
            str(resp.get("conversation_id") or "").strip()
            if isinstance(resp, dict)
            else ""
        ) or conv_id_in
        if speech:
            return {
                "ok": True,
                "question": q_clean,
                "answer": speech,
                "mode": "llm",
                "agent_id": chosen_id,
                "agent_label": f"{chosen_meta.get('name')} ({chosen_meta.get('provider')})",
                "conversation_id": conv_id_out,
                "topic": eff_topic,
                "fallback_used": False,
                "time": now_str,
            }
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ Plan Explainer LLM call (%s) fell back to built-in: %s", chosen_id, err)

    fallback_ans = build_deterministic_explanation(
        coordinator,
        topic=eff_topic,
        question=q_clean,
        last_topic=last_topic,
    )
    return {
        "ok": True,
        "question": q_clean,
        "answer": f"{fallback_ans}\n\n_(Answered via GridIQ Instant local fallback because {chosen_meta.get('name')} did not return a response.)_",
        "mode": "builtin_fallback",
        "agent_id": chosen_id,
        "agent_label": "GridIQ Instant (Fallback)",
        "conversation_id": conv_id_in,
        "topic": eff_topic,
        "fallback_used": True,
        "time": now_str,
    }
