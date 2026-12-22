"""Home Assistant diagnostics, Tier 2 Health Checks, and compact Debug/Replay Bundle for GridIQ."""
from __future__ import annotations

from dataclasses import asdict
import datetime
import json
import re
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

try:
    from homeassistant.components.diagnostics import (
        REDACTED,
        async_redact_data,
    )
except ImportError:  # pragma: no cover - defensive fallback for minimal runtimes
    REDACTED = "**REDACTED**"

    def async_redact_data(data: Any, to_redact: set[str] | frozenset[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: (REDACTED if k in to_redact else async_redact_data(v, to_redact))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(v, to_redact) for v in data]
        return data


from .adapters.registry import resolve_charger_adapter, resolve_inverter_adapter
from .const import (
    CONF_AXLE_API_TOKEN,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_EV_POWER,
    CONF_FLEX_NOTIFY_TARGETS,
    CONF_GRID_POWER,
    CONF_HEAT_PUMP_POWER,
    CONF_HOME_POWER,
    CONF_PV_POWER,
    CONF_TARIFF_POSTCODE,
    DOMAIN,
    VERSION,
)

if TYPE_CHECKING:
    from .coordinator import GridIQCoordinator

DIAGNOSTICS_SCHEMA_VERSION = "1.0"
HA_RECORDER_ATTR_WARN_BYTES = 14_500
HA_RECORDER_ATTR_LIMIT_BYTES = 16_384

TO_REDACT: frozenset[str] = frozenset(
    {
        CONF_AXLE_API_TOKEN,
        CONF_TARIFF_POSTCODE,
        CONF_FLEX_NOTIFY_TARGETS,
        "api_key",
        "api_token",
        "token",
        "access_token",
        "refresh_token",
        "password",
        "secret",
        "postcode",
        "postal_code",
        "latitude",
        "longitude",
        "email",
        "account_id",
        "account_number",
        "mpan",
        "mprn",
        "serial",
        "serial_number",
        "vin",
        "notify_targets",
    }
)

_UK_POSTCODE_RE = re.compile(
    r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b",
    re.IGNORECASE,
)
_LONG_TOKEN_RE = re.compile(r"\b(?:sk_|pk_|Bearer\s+|eyJ)[A-Za-z0-9._-]{16,}\b")

_UNAVAILABLE_STATES = frozenset({"unknown", "unavailable", "none", ""})


def _scrub_string(val: str) -> str:
    """Scrub embedded UK postcodes or bearer/API token strings inside free-text values."""
    out = _LONG_TOKEN_RE.sub(REDACTED, val)
    out = _UK_POSTCODE_RE.sub(REDACTED, out)
    return out


def _deep_redact(obj: Any) -> Any:
    """Apply Home Assistant async_redact_data plus recursive sensitive-key & string scrubbing."""
    redacted = async_redact_data(obj, TO_REDACT)

    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for k, v in node.items():
                k_low = str(k).lower()
                if k_low in TO_REDACT or any(
                    tok in k_low
                    for tok in ("token", "secret", "password", "postcode", "api_key", "mpan", "mprn")
                ):
                    cleaned[k] = REDACTED
                else:
                    cleaned[k] = _walk(v)
            return cleaned
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, tuple):
            return [_walk(v) for v in node]
        if isinstance(node, str):
            return _scrub_string(node)
        if isinstance(node, (datetime.datetime, datetime.date)):
            return node.isoformat()
        return node

    return _walk(redacted)


def _compact_attr_value(val: Any, *, depth: int = 0) -> Any:
    """Trim deeply nested or very large attributes so live_entities stays compact."""
    if depth >= 3:
        return str(val)[:120]
    if isinstance(val, (int, float, bool)) or val is None:
        return val
    if isinstance(val, str):
        return val if len(val) <= 240 else f"{val[:240]}… ({len(val)} chars)"
    if isinstance(val, list):
        if len(val) <= 6:
            return [_compact_attr_value(v, depth=depth + 1) for v in val]
        return f"<list len={len(val)}>"
    if isinstance(val, dict):
        if len(val) <= 12:
            return {str(k): _compact_attr_value(v, depth=depth + 1) for k, v in val.items()}
        return f"<dict keys={len(val)}>"
    return str(val)[:120]


def _snapshot_configured_entities(hass: HomeAssistant, coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Capture a compact, redacted state snapshot of every configured GridIQ input entity."""
    snap: dict[str, Any] = {}
    cfg = coordinator.config if isinstance(coordinator.config, dict) else {}
    seen_eids: set[str] = set()

    for conf_key, raw_val in sorted(cfg.items()):
        if not isinstance(raw_val, str) or "." not in raw_val:
            continue
        if raw_val.startswith("http"):
            continue
        eid = raw_val.strip()
        if not eid or eid in seen_eids:
            continue
        seen_eids.add(eid)
        st = hass.states.get(eid)
        if st is None:
            snap[eid] = {"conf_key": conf_key, "state": None, "present": False}
            continue
        attrs = dict(st.attributes) if isinstance(st.attributes, dict) else {}
        compact_attrs = {
            str(k): _compact_attr_value(v)
            for k, v in attrs.items()
            if str(k)
            in (
                "unit_of_measurement",
                "device_class",
                "state_class",
                "friendly_name",
                "options",
                "min",
                "max",
                "step",
                "current_temperature",
                "temperature",
                "hvac_action",
            )
        }
        snap[eid] = {
            "conf_key": conf_key,
            "state": st.state,
            "present": True,
            "attributes": compact_attrs,
        }
    return snap


def _read_kw_from_state(hass: HomeAssistant, eid: str | None) -> float | None:
    if not eid:
        return None
    st = hass.states.get(eid)
    if st is None or str(st.state).strip().lower() in _UNAVAILABLE_STATES:
        return None
    try:
        val = float(st.state)
    except (TypeError, ValueError):
        return None
    unit = str((st.attributes or {}).get("unit_of_measurement", "")).strip().lower()
    if unit == "w":
        return val / 1000.0
    if unit == "mw":
        return val * 1000.0
    if not unit and abs(val) > 50.0:
        return val / 1000.0
    return val


def run_health_checks(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Run read-only Tier 2 automated self-diagnostics across sensors, polarity, dispatch, and recorder hygiene."""
    hass = coordinator.hass
    checks: list[dict[str, Any]] = []

    def _add(check_id: str, title: str, status: str, detail: str, action_hint: str = "") -> None:
        checks.append(
            {
                "id": check_id,
                "title": title,
                "status": status,  # "ok" | "info" | "warn" | "error"
                "detail": detail,
                "action_hint": action_hint,
            }
        )

    # 1. Core & Optional Sensor Availability
    soc_eid = coordinator.get_entity_id(CONF_BATTERY_SOC)
    soc_st = hass.states.get(soc_eid) if soc_eid else None
    soc_ok = soc_st is not None and str(soc_st.state).strip().lower() not in _UNAVAILABLE_STATES
    if not soc_eid:
        _add(
            "sensors_available",
            "Core Telemetry Sensors",
            "error",
            "Battery SoC entity is not configured — GridIQ cannot optimize or safely dispatch.",
            "Open Settings → Devices & Services → GridIQ → Configure → Inverter, Battery & Grid and map Battery SoC.",
        )
    elif not soc_ok:
        _add(
            "sensors_available",
            "Core Telemetry Sensors",
            "error",
            f"Battery SoC ({soc_eid}) is currently '{soc_st.state if soc_st else 'missing'}' — dispatching is safely paused.",
            "Check your inverter integration connection; GridIQ will resume automatically once SoC recovers.",
        )
    else:
        missing_opt: list[str] = []
        for lbl, key in (
            ("Grid Power", CONF_GRID_POWER),
            ("Home Power", CONF_HOME_POWER),
            ("Solar PV", CONF_PV_POWER),
            ("EV Power", CONF_EV_POWER),
            ("Heat Pump", CONF_HEAT_PUMP_POWER),
        ):
            eid = coordinator.get_entity_id(key)
            if not eid:
                continue
            st = hass.states.get(eid)
            if st is None or str(st.state).strip().lower() in _UNAVAILABLE_STATES:
                missing_opt.append(f"{lbl} ({eid})")
        if missing_opt:
            _add(
                "sensors_available",
                "Core Telemetry Sensors",
                "warn",
                f"Battery SoC is live ({soc_st.state}%), but mapped sensor(s) are unavailable: {', '.join(missing_opt)}.",
                "Verify the source integration(s) are online in Home Assistant.",
            )
        else:
            _add(
                "sensors_available",
                "Core Telemetry Sensors",
                "ok",
                f"Battery SoC ({soc_st.state}%) and all mapped power sensors are reporting cleanly.",
            )

    # 2. Live Power Balance & Polarity Sanity Check
    # Standard signed physics: PV_kW + Grid_Import_kW - Batt_Charge_kW ≈ Home_kW
    # (GridIQ internal convention: battery_power >0 charging, <0 discharging; grid_power >0 import, <0 export)
    pv_kw = _read_kw_from_state(hass, coordinator.get_entity_id(CONF_PV_POWER))
    grid_kw = _read_kw_from_state(hass, coordinator.get_entity_id(CONF_GRID_POWER))
    batt_kw = _read_kw_from_state(hass, coordinator.get_entity_id(CONF_BATTERY_POWER))
    home_kw = _read_kw_from_state(hass, coordinator.get_entity_id(CONF_HOME_POWER))
    if grid_kw is not None and batt_kw is not None and home_kw is not None:
        # Apply configured invert flags if present on coordinator
        if bool(coordinator.config.get("invert_grid_power", False)):
            grid_kw = -grid_kw
        if bool(coordinator.config.get("invert_battery_power", False)):
            batt_kw = -batt_kw
        pv_val = max(0.0, pv_kw or 0.0)
        residual = abs((pv_val + grid_kw - batt_kw) - home_kw)
        max_flow = max(1.0, abs(pv_val), abs(grid_kw), abs(batt_kw), abs(home_kw))
        if residual > max(1.5, 0.35 * max_flow):
            flip_batt_res = abs((pv_val + grid_kw + batt_kw) - home_kw)
            flip_grid_res = abs((pv_val - grid_kw - batt_kw) - home_kw)
            if abs(batt_kw) >= 0.4 and flip_batt_res < min(0.6, residual * 0.3):
                _add(
                    "power_balance",
                    "Power Balance & Sign Polarity",
                    "warn",
                    f"Possible inverted Battery Power sign (balance error {residual:.2f} kW drops to {flip_batt_res:.2f} kW if flipped).",
                    "Verify live Battery charge/discharge direction or toggle Invert Battery Power Sign in Configure → Inverter, Battery & Grid.",
                )
            elif abs(grid_kw) >= 0.4 and flip_grid_res < min(0.6, residual * 0.3):
                _add(
                    "power_balance",
                    "Power Balance & Sign Polarity",
                    "warn",
                    f"Possible inverted Grid Power sign (balance error {residual:.2f} kW drops to {flip_grid_res:.2f} kW if flipped).",
                    "Verify live Grid import/export direction or toggle Invert Grid Power Sign in Configure → Inverter, Battery & Grid.",
                )
            else:
                _add(
                    "power_balance",
                    "Power Balance & Sign Polarity",
                    "info",
                    f"Live power balance delta is {residual:.2f} kW (PV {pv_val:.2f}, Grid {grid_kw:+.2f}, Batt {batt_kw:+.2f}, Home {home_kw:.2f} kW) — normal during fast load transients or unmetered sub-loads.",
                )
        else:
            _add(
                "power_balance",
                "Power Balance & Sign Polarity",
                "ok",
                f"Live power balance agrees within {residual:.2f} kW (PV {pv_val:.2f}, Grid {grid_kw:+.2f}, Batt {batt_kw:+.2f}, Home {home_kw:.2f} kW).",
            )
    else:
        _add(
            "power_balance",
            "Power Balance & Sign Polarity",
            "info",
            "Skipped live power-balance check because one or more power sensors are unmapped or unavailable.",
        )

    # 3. Dispatch Readiness, Shadow Mode & Read-Only Guard
    disp_attrs = coordinator.data.get("dispatcher_attrs") or {}
    hw_applied = disp_attrs.get("hardware_applied", True)
    reason_code = str(disp_attrs.get("decision_reason_code") or "")
    ess_mode = str(coordinator.controls.get("ess_mode", "Auto"))
    shadow_on = bool(coordinator.controls.get("shadow_mode", False))
    if ess_mode == "Stop" or not bool(coordinator.controls.get("dispatcher_enable", True)):
        _add(
            "dispatch_readiness",
            "Inverter Control Readiness",
            "warn",
            "GridIQ automated dispatching is currently stopped (Manual / Stop mode active).",
            "Switch System Control Mode back to Auto when ready to resume optimization.",
        )
    elif shadow_on or reason_code == "shadow_mode":
        _add(
            "dispatch_readiness",
            "Inverter Control Readiness",
            "info",
            "Shadow Mode is active — full 48h DP planning & paper-trading running with zero hardware writes.",
        )
    elif hw_applied is False and reason_code not in ("advisory_only", "shadow_mode"):
        _add(
            "dispatch_readiness",
            "Inverter Control Readiness",
            "warn",
            f"Last dispatch cycle could not apply hardware writes ({reason_code or 'read-only / missing writable entity'}).",
            "Disable Read-Only mode in your inverter integration and run Configure → Rediscover Inverter Entities.",
        )
    else:
        _add(
            "dispatch_readiness",
            "Inverter Control Readiness",
            "ok",
            f"Dispatcher active in {ess_mode} mode; inverter writes healthy.",
        )

    # 4. Adapter Conflict Monitor
    ac_events = coordinator.storage.get_adapter_events() if hasattr(coordinator.storage, "get_adapter_events") else []
    active_conflicts = [e for e in ac_events if isinstance(e, dict) and not e.get("dismissed") and e.get("active", True)]
    if active_conflicts:
        _add(
            "adapter_conflicts",
            "Adapter Conflict Monitor",
            "warn",
            f"{len(active_conflicts)} active external-writer conflict warning(s) detected in the last 24h.",
            "Expand Adapter Health & 24h Log below to inspect which integration or automation overwrote GridIQ's settings.",
        )
    else:
        _add(
            "adapter_conflicts",
            "Adapter Conflict Monitor",
            "ok",
            "No active external-writer conflicts detected.",
        )

    # 5. Tariffs & Forecast Readiness
    imp_rate = coordinator.data.get("active_import_rate")
    exp_rate = coordinator.data.get("active_export_rate")
    if imp_rate is None and exp_rate is None:
        _add(
            "tariffs_and_forecasts",
            "Tariff Rates & Forecasts",
            "warn",
            "Active import and export rates are not populated yet.",
            "Run Refresh Tariffs or verify your tariff selection under Configure → Tariffs & Forecasts.",
        )
    else:
        imp_txt = f"{float(imp_rate) * 100:.1f}p" if imp_rate is not None else "—"
        exp_txt = f"{float(exp_rate) * 100:.1f}p" if exp_rate is not None else "—"
        _add(
            "tariffs_and_forecasts",
            "Tariff Rates & Forecasts",
            "ok",
            f"Live rates active (Import {imp_txt}/kWh · Export {exp_txt}/kWh).",
        )

    # 6. Polling, Clock Alignment & HA 16 KB Recorder Attribute Hygiene
    oversized: list[str] = []
    for attr_key, label in (
        ("simulator_attrs", "Tariff Simulator"),
        ("dispatcher_attrs", "Dispatcher"),
        ("ev_status_attrs", "EV Status"),
    ):
        payload = coordinator.data.get(attr_key)
        if isinstance(payload, dict) and payload:
            try:
                sz = len(json.dumps(payload, default=str).encode("utf-8"))
            except (TypeError, ValueError):
                sz = 0
            if sz >= HA_RECORDER_ATTR_WARN_BYTES:
                oversized.append(f"{label} ({sz:,} B / {HA_RECORDER_ATTR_LIMIT_BYTES:,} B limit)")

    if oversized:
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "warn",
            f"Sensor attribute payload approaching Home Assistant's 16 KB recorder ceiling: {', '.join(oversized)}.",
            "Download a Debug Bundle and attach it to a GitHub Issue so large attributes can be moved to WebSocket.",
        )
    elif not getattr(coordinator, "last_update_success", True):
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "warn",
            "Last coordinator refresh reported an error; check Home Assistant Logs for gridiq warnings.",
        )
    else:
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "ok",
            "Coordinator polling healthy and all sensor attributes well within Home Assistant's 16 KB recorder limit.",
        )

    # 7. Hardware Commissioning Status
    comm_data = coordinator.storage.data.get("commissioning_scorecards", {}) if isinstance(coordinator.storage.data, dict) else {}
    inv_sc = comm_data.get("inverter") if isinstance(comm_data, dict) else None
    if isinstance(inv_sc, dict) and inv_sc.get("drift_detected"):
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "warn",
            f"Hardware drift detected since last verification: {inv_sc.get('drift_note') or 'entity list changed'}.",
            "Re-run the 2-Minute Hardware Test in Controls → Hardware Commissioning & Scorecard.",
        )
    elif isinstance(inv_sc, dict) and inv_sc.get("overall") == "verified":
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "ok",
            f"Inverter verified ({inv_sc.get('badge') or 'all steps passed'}).",
        )
    else:
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "info",
            "2-Minute Hardware Commissioning Test has not been completed yet.",
            "Run Test Inverter (2 min) in Controls → Hardware Commissioning & Scorecard to verify live watt responses.",
        )

    errors = sum(1 for c in checks if c["status"] == "error")
    warnings = sum(1 for c in checks if c["status"] == "warn")
    passed = sum(1 for c in checks if c["status"] == "ok")
    overall = "error" if errors else ("warning" if warnings else "healthy")
    return {
        "overall": overall,
        "passed": passed,
        "warnings": warnings,
        "errors": errors,
        "total": len(checks),
        "checks": checks,
    }


def _build_compact_plan_summary(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Extract a compact 48h DP plan summary suitable for deterministic local replay."""
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    active_id = str(sim_attrs.get("active_pairing_id") or "")
    plans = sim_attrs.get("plans") if isinstance(sim_attrs.get("plans"), dict) else {}
    active_plan = plans.get(active_id) if active_id and isinstance(plans.get(active_id), dict) else None

    compact_slots: list[dict[str, Any]] = []
    if isinstance(active_plan, dict):
        raw_slots = active_plan.get("slots") or active_plan.get("schedule") or []
        if isinstance(raw_slots, list):
            for s in raw_slots[:96]:
                if not isinstance(s, dict):
                    continue
                compact_slots.append(
                    {
                        "t": s.get("time") or s.get("start") or s.get("slot"),
                        "act": s.get("action") or s.get("mode"),
                        "soc": s.get("soc") if s.get("soc") is not None else s.get("target_soc"),
                        "imp_p": s.get("import_p") if s.get("import_p") is not None else s.get("import_rate_p"),
                        "exp_p": s.get("export_p") if s.get("export_p") is not None else s.get("export_rate_p"),
                    }
                )
    return {
        "active_pairing_id": active_id,
        "active_pairing_label": sim_attrs.get("active_pairing_label"),
        "slot_count": len(compact_slots),
        "slots": compact_slots,
    }


def build_diagnostics_bundle(
    hass: HomeAssistant,
    coordinator: GridIQCoordinator,
    *,
    summary_only: bool = False,
) -> dict[str, Any]:
    """Build a compact, fully redacted diagnostics & replay bundle."""
    now_iso = dt_util.utcnow().isoformat()
    health = run_health_checks(coordinator)

    base_meta = {
        "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
        "generated_at_utc": now_iso,
        "integration": {
            "domain": DOMAIN,
            "version": VERSION,
            "entry_id": getattr(coordinator.entry, "entry_id", "unknown"),
        },
        "health_checks": health,
    }
    if summary_only:
        return _deep_redact(base_meta)

    inv_adapter = resolve_inverter_adapter(coordinator.config)
    inv_caps = inv_adapter.effective_capabilities(coordinator.config)
    chg_adapter = resolve_charger_adapter(coordinator.config)

    from .engines.decision_timeline import get_decision_timeline_payload

    timeline = get_decision_timeline_payload(coordinator, limit=100)
    ac_events = (
        coordinator.storage.get_adapter_events()
        if hasattr(coordinator.storage, "get_adapter_events")
        else []
    )

    disp_attrs = coordinator.data.get("dispatcher_attrs") or {}
    stor = coordinator.storage.data if isinstance(coordinator.storage.data, dict) else {}
    sky_grid = stor.get("solar_sky_grid") if isinstance(stor.get("solar_sky_grid"), dict) else {}

    bundle: dict[str, Any] = {
        **base_meta,
        "config": dict(coordinator.config) if isinstance(coordinator.config, dict) else {},
        "controls": dict(coordinator.controls) if isinstance(coordinator.controls, dict) else {},
        "capabilities": {
            "inverter_backend": getattr(inv_adapter, "adapter_id", "unknown"),
            "inverter": asdict(inv_caps) if hasattr(inv_caps, "__dataclass_fields__") else {},
            "charger_backend": getattr(chg_adapter, "adapter_id", "unknown"),
            "charger": asdict(chg_adapter.capabilities)
            if hasattr(chg_adapter.capabilities, "__dataclass_fields__")
            else {},
            "three_phase": bool(getattr(coordinator, "is_three_phase", False)),
            "heat_pump_enabled": bool(getattr(coordinator, "heat_pump_enabled", False)),
            "ev_enabled": bool(getattr(coordinator, "ev_enabled", False)),
            "solcast_enabled": bool(getattr(coordinator, "solcast_enabled", False)),
            "pv_coupling": str((coordinator.config or {}).get("pv_coupling", "ac_coupled")),
            "smart_loads_enabled": bool(getattr(coordinator, "smart_loads_enabled", False)),
        },
        "live_entities": _snapshot_configured_entities(hass, coordinator),
        "coordinator_snapshot": {
            "debug_status": disp_attrs.get("debug_status") or coordinator.data.get("debug_status"),
            "decision_summary": disp_attrs.get("decision_summary"),
            "decision_reason_code": disp_attrs.get("decision_reason_code"),
            "hardware_applied": disp_attrs.get("hardware_applied"),
            "target_export_kw": coordinator.data.get("target_export_kw"),
            "overnight_target_soc": coordinator.data.get("overnight_target_soc"),
            "active_import_rate": coordinator.data.get("active_import_rate"),
            "active_export_rate": coordinator.data.get("active_export_rate"),
            "grid_switch_debug": coordinator.data.get("grid_switch_debug"),
            "phase_assist_status": coordinator.data.get("phase_assist_status"),
            "phase_assist_attrs": coordinator.data.get("phase_assist_attrs"),
            "smart_loads_status": coordinator.data.get("smart_loads_status"),
            "smart_loads_attrs": coordinator.data.get("smart_loads_attrs"),
            "ev_status": coordinator.data.get("ev_status"),
            "ev_status_attrs": {
                k: v
                for k, v in (coordinator.data.get("ev_status_attrs") or {}).items()
                if k != "vehicles"
            },
        },
        "plan_summary": _build_compact_plan_summary(coordinator),
        "decision_timeline_24h": timeline,
        "adapter_events_24h": ac_events[-50:] if isinstance(ac_events, list) else [],
        "commissioning": stor.get("commissioning_scorecards", {}),
        "storage_summary": {
            "shadow_mode_bypass": bool(stor.get("shadow_mode_bypass", False)),
            "active_plan_override": stor.get("active_plan_override"),
            "home_tau": stor.get("home_tau"),
            "home_htc": stor.get("home_htc"),
            "solar_sky_cells_observed": len(sky_grid),
            "baseline_keys_saved": sorted(list((stor.get("inverter_baseline") or {}).keys()))
            if isinstance(stor.get("inverter_baseline"), dict)
            else [],
            "daily_ledger_days": len(stor.get("savings_ledger", []))
            if isinstance(stor.get("savings_ledger"), list)
            else 0,
        },
    }
    return _deep_redact(bundle)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return Home Assistant native diagnostics for a GridIQ config entry."""
    domain_data = hass.data.get(DOMAIN, {})
    coordinator: GridIQCoordinator | None = domain_data.get(entry.entry_id)
    if coordinator is None:
        return _deep_redact(
            {
                "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
                "generated_at_utc": dt_util.utcnow().isoformat(),
                "integration": {
                    "domain": DOMAIN,
                    "version": VERSION,
                    "entry_id": entry.entry_id,
                },
                "error": "GridIQ coordinator is not currently loaded for this entry.",
                "entry_data": dict(entry.data),
                "entry_options": dict(entry.options),
            }
        )
    return build_diagnostics_bundle(hass, coordinator, summary_only=False)
