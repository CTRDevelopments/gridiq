"""Hybrid "Explain This Plan" Engine (Zero-LLM Instant Explainers + HA Conversation Agents).

Provides two layers inside the GridIQ Energy card without storing API keys
or running heavy models directly on low-RAM hosts (e.g. Home Assistant Blue / Pi):

1. Layer 1 — Built-In Zero-LLM Instant Explainer (`gridiq_builtin`):
   Answers the 6 most common plan questions (current action, export stop / reserve floor,
   next charge window, EV charging status, today's/yesterday's savings, and hardware health)
   directly from GridIQ's live DP plan, Decision Timeline, EV planner, and Savings Ledger.
   Runs in <5 ms with zero RAM/CPU overhead and zero risk of hallucinated numbers.

2. Layer 2 — Optional Free-Form Chat via Home Assistant Native Conversation Agents:
   Auto-detects any LLM Conversation Agent the user already connected in Home Assistant
   (Google Gemini, OpenAI / ChatGPT, Anthropic Claude, local LAN Ollama, llama.cpp, etc.),
   defaulting automatically to the first configured LLM agent (excluding HA's built-in
   rule-based `conversation.home_assistant` intent parser). Sends a compact, pre-reasoned
   plan brief via HA's public `conversation.process` service so even small 4B-8B local
   models give accurate, grounded answers — falling back cleanly to Layer 1 on timeout/error.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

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


def _infer_topic_from_question(question: str) -> str:
    """Route a free-form question to the closest deterministic topic when no LLM is active."""
    q = str(question or "").strip().lower()
    if any(k in q for k in ("export", "sell", "dump", "stop export", "discharge", "floor", "reserve")):
        return "why_export_stop"
    if any(k in q for k in ("charge", "cheap", "off-peak", "offpeak", "tonight", "overnight", "target")):
        return "next_charge"
    if any(k in q for k in ("ev", "car", "charger", "ohme", "zappi", "hypervolt", "ocpp", "tesla", "plug")):
        return "ev_status"
    if any(k in q for k in ("saving", "ledger", "score", "cost", "spend", "bill", "oracle", "profit", "yesterday")):
        return "savings_check"
    if any(k in q for k in ("health", "warn", "alert", "conflict", "error", "fault", "offline", "quarantine")):
        return "health_check"
    return "why_now"


def build_deterministic_explanation(
    coordinator: GridIQCoordinator,
    *,
    topic: str | None = None,
    question: str = "",
) -> str:
    """Generate a fast, accurate, plain-English explanation directly from GridIQ's live state."""
    eff_topic = str(topic or "").strip().lower() or _infer_topic_from_question(question)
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
    soc_txt = f"{float(soc_pct):.0f}%" if soc_pct is not None else "unknown SoC"
    cur_mode = str(disp.get("current_action") or disp.get("mode") or "Self-Use")
    imp_p = tariff.get("current_import_p")
    exp_p = tariff.get("current_export_p")
    rate_txt = (
        f"Import {float(imp_p):.1f}p · Export {float(exp_p):.1f}p/kWh"
        if imp_p is not None and exp_p is not None
        else "Active tariff rates loaded"
    )
    blocks = list(plan.get("blocks") or [])
    events = list(timeline.get("events") or [])

    if eff_topic == "why_now":
        lines = [
            f"Right now GridIQ is in **{cur_mode}** with the battery at **{soc_txt}** ({rate_txt})."
        ]
        if disp.get("shadow_mode_active"):
            lines.append("• **Shadow Mode is active** — GridIQ is planning and scoring without writing to your inverter.")
        if disp.get("override_active"):
            lines.append(f"• **Plan Override active:** {disp.get('override_label') or 'Manual override'}.")
        reason = str((coordinator.data.get("target_export_attrs") or {}).get("reason") or "").strip()
        if reason:
            lines.append(f"• **Current dispatch reason:** {reason}")
        if events:
            latest = events[0]
            lines.append(f"• **Latest transition ({latest.get('time', '')}):** {latest.get('title', '')} — {latest.get('detail', '')}")
        if blocks:
            nxt = blocks[0]
            lines.append(
                f"• **Current/next plan block ({nxt.get('start', '')}–{nxt.get('end', '')}):** {nxt.get('action', '')} "
                f"(SoC {nxt.get('start_soc_pct', '?')}% → {nxt.get('end_soc_pct', '?')}%)."
            )
        return "\n".join(lines)

    if eff_topic == "why_export_stop":
        min_soc = float(controls.get("min_target_soc", 15.0))
        max_exp = float(controls.get("max_export_rate", 0.0))
        inv_ac = float(controls.get("inverter_offgrid_limit_kw", 7.0))
        exp_blocks = [b for b in blocks if "export" in str(b.get("action") or "").lower()]
        lines = [f"Battery is currently at **{soc_txt}** (End-of-Day Min SoC floor: **{min_soc:.0f}%**, Max Export Rate DNO/G99: **{max_exp:.1f} kW**, Inverter AC Rating: **{inv_ac:.1f} kW/ph**)."]
        if max_exp <= 0.05:
            lines.append("• Voluntary battery export is disabled because **Max Export Rate (DNO / G99)** is set to `0.0 kW`.")
        elif exp_blocks:
            b0 = exp_blocks[0]
            lines.append(
                f"• **Next planned export window:** {b0.get('start', '')}–{b0.get('end', '')} "
                f"({b0.get('action', 'Export')}, SoC {b0.get('start_soc_pct', '?')}% → {b0.get('end_soc_pct', '?')}%)."
            )
            lines.append(
                f"• Export stops at **{b0.get('end_soc_pct', min_soc)}% SoC** to keep enough stored energy for upcoming house load until the next cheaper refill window (plus your {min_soc:.0f}% reserve floor and wear/margin threshold)."
            )
        else:
            lines.append(
                "• **No voluntary export is scheduled in the next 24 hours** — keeping stored energy for household load (avoiding higher import rates) beats the net export spread after inverter/battery losses and wear cost."
            )
        exp_events = [e for e in events if "export" in f"{e.get('title', '')} {e.get('detail', '')}".lower()]
        if exp_events:
            ev0 = exp_events[0]
            lines.append(f"• **Recent export event ({ev0.get('time', '')}):** {ev0.get('title', '')} — {ev0.get('detail', '')}")
        return "\n".join(lines)

    if eff_topic == "next_charge":
        max_grid_soc = float(controls.get("max_grid_charge_soc", 95.0))
        max_chg = float(controls.get("max_charge_rate", 7.0))
        chg_blocks = [b for b in blocks if "charge" in str(b.get("action") or "").lower()]
        target_soc = (coordinator.data.get("overnight_target_attrs") or {}).get("target_soc_pct")
        lines = [f"Battery is at **{soc_txt}** (Max Grid Charge SoC: **{max_grid_soc:.0f}%**, Max Charge Rate: **{max_chg:.1f} kW**)."]
        if target_soc is not None:
            lines.append(f"• **Planned overnight target SoC:** {float(target_soc):.0f}%.")
        if chg_blocks:
            c0 = chg_blocks[0]
            lines.append(
                f"• **Next charge window:** {c0.get('start', '')}–{c0.get('end', '')} "
                f"({c0.get('action', 'Charge')}, SoC {c0.get('start_soc_pct', '?')}% → {c0.get('end_soc_pct', '?')}%)."
            )
            if len(chg_blocks) > 1:
                c1 = chg_blocks[1]
                lines.append(f"• **Following charge window:** {c1.get('start', '')}–{c1.get('end', '')} ({c1.get('start_soc_pct', '?')}% → {c1.get('end_soc_pct', '?')}%).")
        else:
            lines.append("• **No grid charge window is scheduled in the next 24 hours** — solar forecast and current battery reserve already cover predicted demand.")
        return "\n".join(lines)

    if eff_topic == "ev_status":
        if not coordinator.ev_enabled:
            return "The EV Charging module is currently disabled in GridIQ configuration."
        ev_mode = str(ev.get("status") or ev.get("mode") or "Idle")
        ev_soc = ev.get("vehicle_soc_pct")
        ev_pwr = ev.get("charger_power_kw")
        ev_attrs = coordinator.data.get("ev_status_attrs") or {}
        ev_reason = str(ev_attrs.get("decision_reason") or ev_attrs.get("reason") or "").strip()
        lines = [
            f"EV charger status: **{ev_mode}**"
            + (f" ({float(ev_pwr):.2f} kW)" if ev_pwr is not None else "")
            + (f" · Vehicle SoC: **{float(ev_soc):.0f}%**" if ev_soc is not None else "")
            + "."
        ]
        if ev_reason:
            lines.append(f"• **Reason:** {ev_reason}")
        if ev_attrs.get("target_soc_pct") is not None:
            lines.append(f"• **Target SoC:** {float(ev_attrs['target_soc_pct']):.0f}% (departure {ev_attrs.get('ready_by') or 'configured schedule'}).")
        ev_events = [e for e in events if e.get("category") == "ev"]
        if ev_events:
            e0 = ev_events[0]
            lines.append(f"• **Latest EV event ({e0.get('time', '')}):** {e0.get('title', '')} — {e0.get('detail', '')}")
        return "\n".join(lines)

    if eff_topic == "savings_check":
        today = savings.get("today") or {}
        yday = savings.get("yesterday") or {}
        roll = savings.get("rolling_summary") or {}
        lines = []
        if today:
            lines.append(
                f"• **Today so far:** Spend {curr}{float(today.get('spend_gbp', 0.0)):.2f} · "
                f"Export rebate {curr}{float(today.get('rebate_gbp', 0.0)):.2f} · "
                f"Net **{curr}{float(today.get('net_cost_gbp', 0.0)):.2f}**."
            )
        if yday and yday.get("date"):
            lines.append(
                f"• **Yesterday ({yday.get('date')}):** Actual {curr}{float(yday.get('actual_adj_net_gbp', yday.get('actual_net_gbp', 0.0))):.2f} "
                f"vs Best Possible {curr}{float(yday.get('oracle_net_gbp', 0.0)):.2f} · "
                f"Score **{yday.get('score_pct', '?')}% ({yday.get('grade', '-')})** · "
                f"Saved **{curr}{float(yday.get('savings_vs_standard_gbp', 0.0)):.2f}** vs Standard Variable."
            )
        if roll.get("days_logged"):
            lines.append(
                f"• **Recent {roll.get('days_logged')}-day total:** Saved **{curr}{float(roll.get('saved_vs_standard_gbp', 0.0)):.2f}** vs Standard "
                f"(avg score {roll.get('avg_score_pct', '?')}%)."
            )
        if not lines:
            lines.append("Savings tracking is active — the first completed day's verified score will appear after midnight rollover.")
        return "\n".join(lines)

    # health_check
    conflicts = health.get("adapter_conflicts") or []
    alerts = health.get("active_alerts") or []
    lines = [f"Overall hardware status: **{health.get('overall_status', 'ok').upper()}**."]
    if conflicts:
        lines.append(f"• **Adapter conflicts ({len(conflicts)}):** " + "; ".join(str(c.get("summary") or c.get("entity_label") or "") for c in conflicts[:3]))
    else:
        lines.append("• **Adapter Conflict Monitor:** Clean — no external apps fighting GridIQ.")
    if alerts:
        lines.append(f"• **Active health alerts ({len(alerts)}):** " + "; ".join(str(a.get("title") or a.get("message") or "") for a in alerts[:3]))
    else:
        lines.append("• **System health alerts:** None active.")
    if hp and coordinator.heat_pump_enabled:
        lines.append(f"• **Heat Pump:** {hp.get('operating_mode', 'Standby')} · Indoor {hp.get('indoor_temp_c', '?')}°C.")
    return "\n".join(lines)


def _build_compact_llm_context(coordinator: GridIQCoordinator) -> str:
    """Build a compact (~600-token) pre-reasoned JSON context brief safe for both cloud and small 4B-8B local LLMs."""
    status = build_system_status_payload(coordinator)
    plan = build_plan_summary(coordinator, day="today")
    timeline = build_decision_timeline_summary(coordinator, limit=8)
    savings = build_savings_summary(coordinator, days_limit=3)
    health = build_health_check_summary(coordinator)
    brief = {
        "currency": resolve_currency_spec(coordinator.hass, coordinator.config).symbol or "£",
        "now": dt_util.now().strftime("%Y-%m-%d %H:%M"),
        "battery": status.get("battery"),
        "dispatcher": status.get("dispatcher"),
        "tariff": status.get("tariff"),
        "ev": status.get("ev") if coordinator.ev_enabled else None,
        "heat_pump": status.get("heat_pump") if coordinator.heat_pump_enabled else None,
        "next_24h_blocks": (plan.get("blocks") or [])[:12],
        "recent_decisions": (timeline.get("events") or [])[:6],
        "savings": {
            "today": savings.get("today"),
            "yesterday": savings.get("yesterday"),
        },
        "health_status": health.get("overall_status"),
        "conflicts": len(health.get("adapter_conflicts") or []),
    }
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
) -> dict[str, Any]:
    """Answer a user's question about the GridIQ plan using either Built-In Instant or an HA LLM Conversation Agent."""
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

    if chosen_id == BUILTIN_AGENT_ID or not chosen_meta.get("is_llm"):
        ans = build_deterministic_explanation(coordinator, topic=topic, question=q_clean)
        return {
            "ok": True,
            "question": q_clean,
            "answer": ans,
            "mode": "builtin",
            "agent_id": BUILTIN_AGENT_ID,
            "agent_label": "GridIQ Instant (Local)",
            "fallback_used": False,
            "time": now_str,
        }

    context_json = _build_compact_llm_context(coordinator)
    prompt = (
        "You are GridIQ's read-only home energy plan explainer. Answer the user's question concisely "
        "(3-5 short sentences or bullets) in plain English using ONLY the verified telemetry JSON below. "
        "Do not invent numbers or claim to change any hardware settings.\n\n"
        f"GRIDIQ_STATE_JSON: {context_json}\n\n"
        f"USER_QUESTION: {q_clean}"
    )
    try:
        resp = await asyncio.wait_for(
            coordinator.hass.services.async_call(
                "conversation",
                "process",
                {"text": prompt, "agent_id": chosen_id},
                blocking=True,
                return_response=True,
            ),
            timeout=_LLM_CALL_TIMEOUT_SEC,
        )
        speech = _extract_conversation_speech(resp)
        if speech:
            return {
                "ok": True,
                "question": q_clean,
                "answer": speech,
                "mode": "llm",
                "agent_id": chosen_id,
                "agent_label": f"{chosen_meta.get('name')} ({chosen_meta.get('provider')})",
                "fallback_used": False,
                "time": now_str,
            }
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ Plan Explainer LLM call (%s) fell back to built-in: %s", chosen_id, err)

    fallback_ans = build_deterministic_explanation(coordinator, topic=topic, question=q_clean)
    return {
        "ok": True,
        "question": q_clean,
        "answer": f"{fallback_ans}\n\n_(Answered via GridIQ Instant local fallback because {chosen_meta.get('name')} did not return a response.)_",
        "mode": "builtin_fallback",
        "agent_id": chosen_id,
        "agent_label": "GridIQ Instant (Fallback)",
        "fallback_used": True,
        "time": now_str,
    }
