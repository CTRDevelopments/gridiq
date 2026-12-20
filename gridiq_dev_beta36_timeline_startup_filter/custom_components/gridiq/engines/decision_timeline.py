"""Rolling 24-hour Causal Decision Timeline ("Why Did GridIQ Do That?").

Captures meaningful state, mode, tier, load-coordination, and external-event
transitions across Inverter, EV, PhaseAssist, Thermal, and Smart Loads without
spamming duplicate 5-minute polling ticks. Persisted cleanly in GridIQStorage.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

TIMELINE_CATEGORIES: tuple[str, ...] = (
    "inverter",
    "ev",
    "phase_assist",
    "thermal",
    "loads",
)


def _get_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    rt = getattr(coordinator, "_timeline_runtime", None)
    if not isinstance(rt, dict):
        rt = {
            "last_signatures": {},
            "last_ev_power_kw": 0.0,
            "external_stop_flagged": False,
        }
        coordinator._timeline_runtime = rt  # type: ignore[attr-defined]
    return rt


def _latest_persisted_title(coordinator: GridIQCoordinator, category: str) -> str | None:
    """Return the most recent persisted event title for `category` (used to avoid restart duplicates)."""
    raw = coordinator.storage.data.get("decision_timeline")
    if not isinstance(raw, list):
        return None
    for item in raw:
        if isinstance(item, dict) and item.get("category") == category:
            t = item.get("title")
            return str(t).strip() if t else None
    return None


def record_decision_event(
    coordinator: GridIQCoordinator,
    *,
    category: str,
    title: str,
    detail: str,
    severity: str = "info",
    dedupe_key: str | None = None,
    signature: str | None = None,
    telemetry: dict[str, Any] | None = None,
    now_ts: float | None = None,
    now_iso: str | None = None,
) -> dict[str, Any] | None:
    """Record a single causal decision event if its transition signature changed."""
    cat = str(category or "inverter").strip().lower()
    if cat not in TIMELINE_CATEGORIES:
        cat = "inverter"
    rt = _get_runtime(coordinator)

    if dedupe_key and signature is not None:
        if rt["last_signatures"].get(dedupe_key) == signature:
            return None
        rt["last_signatures"][dedupe_key] = signature

    ts = float(time.time() if now_ts is None else now_ts)
    if now_iso:
        iso_str = now_iso
        time_lbl = now_iso[11:19] if len(now_iso) >= 19 else now_iso
    else:
        now_local = dt_util.now()
        iso_str = now_local.isoformat(timespec="seconds")
        time_lbl = now_local.strftime("%H:%M:%S")

    ev: dict[str, Any] = {
        "id": f"{int(ts * 1000)}_{cat}",
        "ts": ts,
        "iso": iso_str,
        "time": time_lbl,
        "category": cat,
        "severity": str(severity or "info"),
        "title": str(title).strip(),
        "detail": str(detail).strip(),
    }
    if telemetry:
        ev["telemetry"] = dict(telemetry)

    coordinator.storage.append_decision_event(ev, now_ts=ts)
    coordinator.data["latest_decision_event"] = ev
    return ev


def record_dispatcher_transition(
    coordinator: GridIQCoordinator,
    *,
    export_mode: str,
    grid_mode: str,
    summary: str,
    soc_pct: float | None = None,
    export_kw: float = 0.0,
    pa_tier: int = 0,
    pa_status: str = "",
    pa_reason: str = "",
    max_grid_phase_kw: float = 0.0,
    fuse_soft_phase_kw: float | None = None,
    now_ts: float | None = None,
) -> None:
    """Log Inverter mode/grid transitions and PhaseAssist tier transitions cleanly."""
    mode_lbl = str(export_mode or "Auto").strip()
    grid_lbl = str(grid_mode or "On-Grid").strip()
    inv_sig = f"{mode_lbl}|{grid_lbl}"
    sev = "warn" if ("Paused" in mode_lbl or "Overload" in mode_lbl or "Shadow" in mode_lbl) else "info"
    if "Off-Grid" in grid_lbl:
        sev = "purple"
    elif "Charge" in mode_lbl or "Export" in mode_lbl or "Peak Shaving" in mode_lbl:
        sev = "ok"

    rt = _get_runtime(coordinator)
    inv_title = f"{mode_lbl} ({grid_lbl})"
    if rt["last_signatures"].get("inverter_mode") is None and _latest_persisted_title(coordinator, "inverter") == inv_title:
        rt["last_signatures"]["inverter_mode"] = inv_sig
    else:
        record_decision_event(
            coordinator,
            category="inverter",
            title=inv_title,
            detail=summary or f"Switched to {inv_title}.",
            severity=sev,
            dedupe_key="inverter_mode",
            signature=inv_sig,
            telemetry={
                "soc_pct": round(float(soc_pct), 1) if soc_pct is not None else None,
                "export_kw": round(float(export_kw), 2),
            },
            now_ts=now_ts,
        )

    # Track PhaseAssist tier transitions (0 <-> 1/2/3/4)
    prev_pa_sig = rt["last_signatures"].get("phase_assist_tier")
    cur_pa_sig = str(int(pa_tier))
    if prev_pa_sig is None:
        # Don't log Tier 0 standby noise on fresh startup; record baseline silently unless active
        if int(pa_tier) == 0:
            rt["last_signatures"]["phase_assist_tier"] = "0"
            return
    if prev_pa_sig != cur_pa_sig:
        pa_sev = "danger" if pa_tier >= 4 else ("warn" if pa_tier >= 1 else "ok")
        pa_title = (
            pa_status
            if pa_tier >= 1
            else "PhaseAssist Returned to Safe Margin"
        )
        lim_str = f"{fuse_soft_phase_kw:.1f} kW/ph" if fuse_soft_phase_kw else "ceiling"
        pa_detail = (
            pa_reason
            if pa_tier >= 1
            else f"Tightest phase {max_grid_phase_kw:.1f} kW back within {lim_str}."
        )
        record_decision_event(
            coordinator,
            category="phase_assist",
            title=pa_title,
            detail=pa_detail,
            severity=pa_sev,
            dedupe_key="phase_assist_tier",
            signature=cur_pa_sig,
            telemetry={
                "tier": int(pa_tier),
                "max_grid_phase_kw": round(float(max_grid_phase_kw), 2),
                "fuse_soft_phase_kw": round(float(fuse_soft_phase_kw), 2) if fuse_soft_phase_kw else None,
            },
            now_ts=now_ts,
        )


def record_ev_transition(
    coordinator: GridIQCoordinator,
    *,
    status_label: str,
    reason: str,
    vehicle_name: str,
    ev_power_kw: float,
    charger_connected: bool,
    switch_is_on: bool | None,
    should_charge: bool,
    target_amps: int,
    throttled: bool = False,
    interlock_active: bool = False,
    now_ts: float | None = None,
) -> None:
    """Log EV state transitions AND detect external EV stops (e.g. Kraken/Tesla stopping early)."""
    rt = _get_runtime(coordinator)
    ev_sig = f"{status_label}|{vehicle_name}|{int(bool(throttled))}|{int(bool(interlock_active))}"
    prev_ev_sig = rt["last_signatures"].get("ev_status")
    is_idle_disconnected = (not charger_connected) or str(status_label).strip().lower() == "disconnected"
    ev_title = f"EV: {status_label}" + (f" — {vehicle_name}" if vehicle_name and vehicle_name != "Disconnected" else "")
    if prev_ev_sig is None and is_idle_disconnected:
        # Suppress idle startup "EV: Disconnected" noise; seed baseline silently so real plug/unplug transitions still log.
        rt["last_signatures"]["ev_status"] = ev_sig
        rt["external_stop_flagged"] = False
        rt["last_ev_power_kw"] = float(ev_power_kw)
        return
    sev = "warn" if (throttled or interlock_active or "Paused" in status_label) else (
        "ok" if ("Charging" in status_label or "Slot Active" in status_label or "Handshake" in status_label) else "info"
    )
    if prev_ev_sig is None and _latest_persisted_title(coordinator, "ev") == ev_title:
        rt["last_signatures"]["ev_status"] = ev_sig
    else:
        record_decision_event(
            coordinator,
            category="ev",
            title=ev_title,
            detail=reason or status_label,
            severity=sev,
            dedupe_key="ev_status",
            signature=ev_sig,
            telemetry={
                "power_kw": round(float(ev_power_kw), 2),
                "target_amps": int(target_amps),
            },
            now_ts=now_ts,
        )

    # Causal external-stop detector: EV was drawing >= 0.5 kW and dropped to < 0.25 kW
    # while GridIQ still wants charging AND the wallbox switch stayed ON!
    prev_kw = float(rt.get("last_ev_power_kw") or 0.0)
    if ev_power_kw >= 0.5:
        rt["external_stop_flagged"] = False
    elif (
        charger_connected
        and should_charge
        and switch_is_on is True
        and prev_kw >= 0.5
        and ev_power_kw < 0.25
        and not rt.get("external_stop_flagged")
    ):
        rt["external_stop_flagged"] = True
        record_decision_event(
            coordinator,
            category="ev",
            title=f"EV Stopped Externally ({vehicle_name or 'Vehicle'})",
            detail=(
                f"EV draw dropped from {prev_kw:.1f} kW to {ev_power_kw:.1f} kW while wallbox switch "
                f"remained ON ({status_label}) — stopped by supplier API (e.g. Octopus Kraken) or vehicle limit, not GridIQ."
            ),
            severity="info",
            telemetry={"prev_kw": round(prev_kw, 2), "now_kw": round(float(ev_power_kw), 2)},
            now_ts=now_ts,
        )
    if not charger_connected:
        rt["external_stop_flagged"] = False
    rt["last_ev_power_kw"] = float(ev_power_kw)


def get_decision_timeline_payload(
    coordinator: GridIQCoordinator,
    *,
    category: str | None = None,
    limit: int = 150,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Return pruned 24h decision timeline events for WebSocket & UI consumption."""
    items = coordinator.storage.prune_decision_timeline(now_ts=now_ts)
    cat_norm = str(category or "").strip().lower()
    if cat_norm and cat_norm != "all" and cat_norm in TIMELINE_CATEGORIES:
        filtered = [e for e in items if e.get("category") == cat_norm]
    else:
        filtered = list(items)
    lim = max(1, min(250, int(limit or 150)))
    latest = items[0] if items else None
    coordinator.data["latest_decision_event"] = latest
    counts: dict[str, int] = {c: 0 for c in TIMELINE_CATEGORIES}
    for e in items:
        c = str(e.get("category") or "")
        if c in counts:
            counts[c] += 1
    return {
        "events": filtered[:lim],
        "total_24h": len(items),
        "counts": counts,
        "latest": latest,
    }


async def async_clear_decision_timeline(coordinator: GridIQCoordinator) -> int:
    """Clear 24h causal decision timeline and persist immediately."""
    removed = coordinator.storage.clear_decision_timeline()
    rt = _get_runtime(coordinator)
    rt["last_signatures"].clear()
    coordinator.data["latest_decision_event"] = None
    await coordinator.storage.async_save()
    return removed
