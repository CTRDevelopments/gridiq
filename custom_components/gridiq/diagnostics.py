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
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    GEN_CTRL_VICTRON_MODBUS,
    GEN_CTRL_ADVISORY,
    CONF_SEC_INVERTER_BACKEND,
    CONF_SEC_BATTERY_SOC,
    CONF_SEC_BATTERY_POWER,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GEN_START_SWITCH,
    CONF_GEN_POWER_ENTITY,
    CONF_GEN_CONTROL_METHOD,
    CONF_ENABLE_SECONDARY_BATTERY,
    CONF_EV_POWER,
    CONF_FLEX_NOTIFY_TARGETS,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_HEAT_PUMP_POWER,
    CONF_HOME_POWER,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_POWER,
    CONF_TARIFF_POSTCODE,
    DOMAIN,
    PHASE_THREE,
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


_FALLBACK_UNRECORDED_ATTRS: frozenset[str] = frozenset(
    {
        "active_soc",
        "active_power",
        "active_cost_running",
        "active_plan",
        "active_plan_tomorrow",
        "active_charge_sched",
        "active_export_sched",
        "t1_soc",
        "t1_power",
        "t1_cost_running",
        "t1_plan",
        "t1_plan_tomorrow",
        "t2_soc",
        "t2_power",
        "t2_cost_running",
        "t2_plan",
        "t2_plan_tomorrow",
        "t3_soc",
        "t3_power",
        "t3_cost_running",
        "t3_plan",
        "t3_plan_tomorrow",
        "t2_charge_sched",
        "t2_export_sched",
        "t3_charge_sched",
        "t3_export_sched",
        "hourly_data",
        "forecast",
        "hourly_forecast",
        "recent_runs",
        "planned_dispatches",
        "completed_dispatches",
        "vehicles",
    }
)


def _get_unrecorded_attributes() -> frozenset[str]:
    """Return GridIQSensor._unrecorded_attributes so recorder hygiene matches HA's SQLite DB."""
    try:
        from .sensor import GridIQSensor

        attrs = getattr(GridIQSensor, "_unrecorded_attributes", None)
        if isinstance(attrs, (frozenset, set)):
            return frozenset(attrs)
    except Exception:  # noqa: BLE001
        pass
    return _FALLBACK_UNRECORDED_ATTRS


def _get_commissioning_scorecards(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Read live commissioning scorecards using the same source of truth as the UI card."""
    try:
        from .engines.commissioning import get_commissioning_state

        comm_state = get_commissioning_state(coordinator)
        if isinstance(comm_state, dict) and isinstance(comm_state.get("scorecards"), dict):
            return dict(comm_state["scorecards"])
    except Exception:  # noqa: BLE001
        pass

    stor = (
        coordinator.storage.data
        if isinstance(getattr(coordinator, "storage", None), object)
        and isinstance(getattr(coordinator.storage, "data", None), dict)
        else {}
    )
    # storage.py persists under singular "commissioning_scorecard"
    for key in ("commissioning_scorecard", "commissioning_scorecards"):
        raw = stor.get(key)
        if isinstance(raw, dict):
            return dict(raw)
    return {}


def _get_active_rate_gbp(coordinator: GridIQCoordinator, kind: str) -> float | None:
    """Read live import/export GBP rate from coordinator.data (with legacy fallback)."""
    data = coordinator.data if isinstance(getattr(coordinator, "data", None), dict) else {}
    val = data.get(f"active_{kind}_rate_gbp")
    if val is None:
        val = data.get(f"active_{kind}_rate")
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _is_three_phase_config(coordinator: GridIQCoordinator) -> bool:
    """Return True when the coordinator is configured for 3-phase supply topology."""
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    return bool(getattr(coordinator, "is_three_phase", False)) or (
        str(cfg.get(CONF_PHASE_MODE) or "").strip().lower() == PHASE_THREE
    )


def _is_entity_live(hass: HomeAssistant, eid: str | None) -> bool:
    if not eid:
        return False
    st = hass.states.get(eid)
    return st is not None and str(st.state).strip().lower() not in _UNAVAILABLE_STATES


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
        is_three = _is_three_phase_config(coordinator)
        active_checks: list[tuple[str, str]] = []
        is_offgrid_diag = bool(getattr(coordinator, "is_offgrid_mode", False))
        if is_three:
            if not is_offgrid_diag:
                active_checks.extend(
                    [
                        ("Grid Power L1", CONF_GRID_POWER_L1),
                        ("Grid Power L2", CONF_GRID_POWER_L2),
                        ("Grid Power L3", CONF_GRID_POWER_L3),
                    ]
                )
            active_checks.extend(
                [
                    ("Load Power L1", CONF_PHASE_L1),
                    ("Load Power L2", CONF_PHASE_L2),
                    ("Load Power L3", CONF_PHASE_L3),
                ]
            )
        else:
            if not is_offgrid_diag:
                has_split_grid = bool(
                    coordinator.get_entity_id(CONF_GRID_IMPORT_POWER)
                    or coordinator.get_entity_id(CONF_GRID_EXPORT_POWER)
                )
                if has_split_grid:
                    active_checks.extend(
                        [
                            ("Grid Import Power", CONF_GRID_IMPORT_POWER),
                            ("Grid Export Power", CONF_GRID_EXPORT_POWER),
                        ]
                    )
                else:
                    active_checks.append(("Grid Power", CONF_GRID_POWER))
            active_checks.append(("Home Power", CONF_HOME_POWER))

        active_checks.extend(
            [
                ("Battery Power", CONF_BATTERY_POWER),
                ("Battery Charge Power", CONF_BATTERY_CHARGE_POWER),
                ("Battery Discharge Power", CONF_BATTERY_DISCHARGE_POWER),
                ("Solar PV", CONF_PV_POWER),
                ("EV Power", CONF_EV_POWER),
                ("Heat Pump", CONF_HEAT_PUMP_POWER),
            ]
        )

        missing_opt: list[str] = []
        for lbl, key in active_checks:
            eid = coordinator.get_entity_id(key)
            if not eid:
                continue
            if not _is_entity_live(hass, eid):
                missing_opt.append(f"{lbl} ({eid})")

        stale_note = ""
        stale_grid_eid = coordinator.get_entity_id(CONF_GRID_POWER) if is_three else None
        if stale_grid_eid and not _is_entity_live(hass, stale_grid_eid):
            stale_note = f" (ignoring unused single-phase mapping {stale_grid_eid})"

        if missing_opt:
            _add(
                "sensors_available",
                "Core Telemetry Sensors",
                "warn",
                f"Battery SoC is live ({soc_st.state}%), but mapped sensor(s) are unavailable: {', '.join(missing_opt)}.",
                "Verify the source integration(s) are online in Home Assistant.",
            )
        else:
            topo_lbl = "3-phase" if is_three else "single-phase"
            _add(
                "sensors_available",
                "Core Telemetry Sensors",
                "ok",
                f"Battery SoC ({soc_st.state}%) and all active {topo_lbl} power sensors are reporting cleanly{stale_note}.",
            )

    # 2. Live Power Balance & Polarity Sanity Check (via active inverter adapter — supports 3-phase & split meters)
    # Standard signed physics: PV_kW + Grid_Import_kW - Batt_Charge_kW ≈ Home_kW
    # (GridIQ internal convention: battery_power >0 charging, <0 discharging; grid_power >0 import, <0 export)
    is_three = _is_three_phase_config(coordinator)
    grid_ready = (
        all(
            _is_entity_live(hass, coordinator.get_entity_id(k))
            for k in (CONF_GRID_POWER_L1, CONF_GRID_POWER_L2, CONF_GRID_POWER_L3)
        )
        if is_three
        else (
            _is_entity_live(hass, coordinator.get_entity_id(CONF_GRID_IMPORT_POWER))
            or _is_entity_live(hass, coordinator.get_entity_id(CONF_GRID_EXPORT_POWER))
            or _is_entity_live(hass, coordinator.get_entity_id(CONF_GRID_POWER))
        )
    )
    batt_ready = (
        _is_entity_live(hass, coordinator.get_entity_id(CONF_BATTERY_POWER))
        or _is_entity_live(hass, coordinator.get_entity_id(CONF_BATTERY_CHARGE_POWER))
        or _is_entity_live(hass, coordinator.get_entity_id(CONF_BATTERY_DISCHARGE_POWER))
    )
    home_ready = (
        all(
            _is_entity_live(hass, coordinator.get_entity_id(k))
            for k in (CONF_PHASE_L1, CONF_PHASE_L2, CONF_PHASE_L3)
        )
        if is_three
        else _is_entity_live(hass, coordinator.get_entity_id(CONF_HOME_POWER))
    )
    inv_tel = None
    if grid_ready and batt_ready and home_ready:
        try:
            from .engines.inverter_adapter import read_inverter_telemetry

            inv_tel = read_inverter_telemetry(coordinator)
        except Exception:  # noqa: BLE001
            inv_tel = None

    if inv_tel is not None and not inv_tel.home_power_derived:
        pv_val = max(0.0, float(inv_tel.pv_power_kw))
        grid_kw = float(inv_tel.grid_power_kw)
        batt_kw = float(inv_tel.battery_power_kw)
        home_kw = float(inv_tel.home_power_kw)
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
    elif inv_tel is not None and inv_tel.home_power_derived:
        _add(
            "power_balance",
            "Power Balance & Sign Polarity",
            "info",
            "Skipped live power-balance check because Home Load is derived from PV + Grid − Battery (no dedicated AC load meter).",
        )
    else:
        _add(
            "power_balance",
            "Power Balance & Sign Polarity",
            "info",
            "Skipped live power-balance check because one or more active power sensors are unmapped or unavailable.",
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
    imp_rate = _get_active_rate_gbp(coordinator, "import")
    exp_rate = _get_active_rate_gbp(coordinator, "export")
    if getattr(coordinator, "is_offgrid_mode", False):
        _add(
            "tariffs_and_forecasts",
            "Tariff Rates & Forecasts",
            "ok",
            "Off-Grid (Solar + Generator) mode active — utility tariffs and standing charges cleanly bypassed.",
        )
    elif imp_rate is None and exp_rate is None:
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
    # Exclude GridIQSensor._unrecorded_attributes so only attributes actually persisted to HA's SQLite recorder are measured.
    unrecorded_attrs = _get_unrecorded_attributes()
    oversized: list[str] = []
    sim_rec_sz = 0
    sim_raw_sz = 0
    for attr_key, label in (
        ("simulator_attrs", "Tariff Simulator"),
        ("dispatcher_attrs", "Dispatcher"),
        ("ev_status_attrs", "EV Status"),
    ):
        payload = coordinator.data.get(attr_key)
        if isinstance(payload, dict) and payload:
            recorded_payload = {
                k: v for k, v in payload.items() if k not in unrecorded_attrs
            }
            try:
                rec_sz = len(json.dumps(recorded_payload, default=str).encode("utf-8"))
                raw_sz = len(json.dumps(payload, default=str).encode("utf-8"))
            except (TypeError, ValueError):
                rec_sz = 0
                raw_sz = 0
            if attr_key == "simulator_attrs":
                sim_rec_sz = rec_sz
                sim_raw_sz = raw_sz
            if rec_sz >= HA_RECORDER_ATTR_WARN_BYTES:
                oversized.append(f"{label} ({rec_sz:,} B recorded / {HA_RECORDER_ATTR_LIMIT_BYTES:,} B limit)")

    if oversized:
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "warn",
            f"Recorded sensor attributes approaching Home Assistant's 16 KB recorder ceiling: {', '.join(oversized)}.",
            "Share a Diagnostics Bundle on GitHub so oversized recorded attributes can be moved to _unrecorded_attributes / WebSocket.",
        )
    elif not getattr(coordinator, "last_update_success", True):
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "warn",
            "Last coordinator refresh reported an error; check Home Assistant Logs for gridiq warnings.",
        )
    else:
        excl_bytes = max(0, sim_raw_sz - sim_rec_sz)
        size_note = (
            f" (Tariff Simulator: {sim_rec_sz:,} B recorded; {excl_bytes:,} B unrecorded arrays excluded from DB)"
            if sim_raw_sz > 0
            else ""
        )
        _add(
            "recorder_hygiene",
            "Polling & HA 16 KB Attribute Hygiene",
            "ok",
            f"Coordinator polling healthy and recorded sensor attributes well within Home Assistant's 16 KB recorder limit{size_note}.",
        )

    # 7. Hardware Commissioning Status (shared source of truth with Hardware Commissioning UI card)
    comm_scorecards = _get_commissioning_scorecards(coordinator)
    inv_sc = comm_scorecards.get("inverter") if isinstance(comm_scorecards, dict) else None
    ev_sc = comm_scorecards.get("ev_charger") if isinstance(comm_scorecards, dict) else None
    if isinstance(inv_sc, dict) and inv_sc.get("drift_detected"):
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "warn",
            f"Hardware drift detected since last verification: {inv_sc.get('drift_note') or 'entity list changed'}.",
            "Re-run the 2-Minute Hardware Test in Controls → Hardware Commissioning & Scorecard.",
        )
    elif isinstance(ev_sc, dict) and ev_sc.get("drift_detected"):
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "warn",
            f"EV Charger drift detected since last verification: {ev_sc.get('drift_note') or 'charger entity changed'}.",
            "Re-run Test EV Charger in Controls → Hardware Commissioning & Scorecard.",
        )
    elif isinstance(inv_sc, dict) and inv_sc.get("overall") == "verified":
        parts = [str(inv_sc.get("badge") or "Inverter Verified")]
        if isinstance(ev_sc, dict) and ev_sc.get("overall") == "verified":
            parts.append(str(ev_sc.get("badge") or "EV Charger Verified"))
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "ok",
            f"{' · '.join(parts)}.",
        )
    elif isinstance(inv_sc, dict) and inv_sc.get("overall") == "failed":
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "warn",
            f"Last Inverter Hardware Commissioning Test did not pass ({inv_sc.get('badge') or 'failed'}).",
            "Re-run Test Inverter (2 min) in Controls → Hardware Commissioning & Scorecard after checking wiring/polarity.",
        )
    else:
        _add(
            "commissioning",
            "Hardware Commissioning Scorecard",
            "info",
            "2-Minute Hardware Commissioning Test has not been completed yet.",
            "Run Test Inverter (2 min) in Controls → Hardware Commissioning & Scorecard to verify live watt responses.",
        )

    # 8. Off-Grid Solar + Generator Audit (emitted only in Off-Grid mode)
    if getattr(coordinator, "is_offgrid_mode", False):
        cfg_og = coordinator.config or {}
        gen_method = str(cfg_og.get(CONF_GEN_CONTROL_METHOD) or GEN_CTRL_ADVISORY)
        gen_sw = str(cfg_og.get(CONF_GEN_START_SWITCH) or "").strip()
        og_data = coordinator.data.get("offgrid") if isinstance(coordinator.data.get("offgrid"), dict) else {}
        stale_grid_ctrl = [
            k
            for k in (CONF_GX_GRID_SETPOINT_ENTITY, CONF_GX_VEBUS_MODE_ENTITY)
            if cfg_og.get(k)
        ]
        if og_data.get("fault_active"):
            _add(
                "offgrid_generator",
                "Off-Grid Generator Controller",
                "error",
                f"Generator start fault active: {og_data.get('fault_reason') or 'no output within 3 minutes'}.",
                "Inspect fuel level, starter battery, and transfer switch before clearing lockout.",
            )
        elif gen_method not in (GEN_CTRL_ADVISORY, GEN_CTRL_VICTRON_MODBUS) and not _is_entity_live(hass, gen_sw):
            _add(
                "offgrid_generator",
                "Off-Grid Generator Controller",
                "warn",
                f"Generator control ({gen_method}) has missing or unavailable start switch ({gen_sw or 'unmapped'}).",
                "Map a live Generator Manual Start switch under Configure → Tariffs & Forecasts, or switch to Monitor Only.",
            )
        elif stale_grid_ctrl:
            _add(
                "offgrid_generator",
                "Off-Grid Generator Controller",
                "warn",
                f"Off-Grid mode is active ({gen_method}) while grid-tied Victron ESS entities remain mapped ({', '.join(stale_grid_ctrl)}).",
                "Clear unused ESS control entities under Configure → Inverter, Battery & Grid if you want pure off-grid monitoring.",
            )
        else:
            og_st = str(og_data.get("status") or ("Monitor Only" if gen_method == GEN_CTRL_ADVISORY else "Standby"))
            _add(
                "offgrid_generator",
                "Off-Grid Generator Controller",
                "ok",
                f"Off-Grid mode ({gen_method}) healthy · {og_st}.",
            )

    # 9. Secondary Battery (1+1 Dual-Inverter) Audit (emitted only when enabled)
    if bool((coordinator.config or {}).get(CONF_ENABLE_SECONDARY_BATTERY, False)):
        cfg_sec = coordinator.config or {}
        sec_backend = str(cfg_sec.get(CONF_SEC_INVERTER_BACKEND) or "generic_manual")
        sec_soc_eid = str(cfg_sec.get(CONF_SEC_BATTERY_SOC) or "").strip()
        pri_soc_eid = str(cfg_sec.get(CONF_BATTERY_SOC) or "").strip()
        sec_data = coordinator.data.get("secondary_battery") if isinstance(coordinator.data.get("secondary_battery"), dict) else {}
        if sec_soc_eid and pri_soc_eid and sec_soc_eid == pri_soc_eid:
            _add(
                "secondary_battery",
                "Secondary Battery (1+1)",
                "error",
                f"Secondary Battery SoC ({sec_soc_eid}) is mapped to the same entity as Primary Battery SoC.",
                "Map the second battery's own SoC sensor under Configure → Secondary Battery / Inverter.",
            )
        elif not sec_soc_eid or not _is_entity_live(hass, sec_soc_eid):
            _add(
                "secondary_battery",
                "Secondary Battery (1+1)",
                "warn",
                f"Secondary Battery ({sec_backend}) SoC sensor ({sec_soc_eid or 'unmapped'}) is unavailable — safely falling back to Primary only.",
                "Verify the secondary battery integration is online or update Secondary SoC under Configure → Secondary Battery / Inverter.",
            )
        else:
            sec_role = str(sec_data.get("role_status") or ("Online" if sec_data.get("online", True) else "Offline"))
            _add(
                "secondary_battery",
                "Secondary Battery (1+1)",
                "ok",
                f"Secondary Battery ({sec_backend}) live · {sec_role} (zero-circulation bus lock active).",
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
            "solar_forecast_backend": getattr(getattr(coordinator, "solar_adapter", None), "adapter_id", "solcast"),
            "solar_capabilities": (
                coordinator.solar_forecast_capabilities.to_dict()
                if hasattr(getattr(coordinator, "solar_forecast_capabilities", None), "to_dict")
                else {}
            ),
            "pv_coupling": str((coordinator.config or {}).get("pv_coupling", "ac_coupled")),
            "smart_loads_enabled": bool(getattr(coordinator, "smart_loads_enabled", False)),
            "offgrid_mode": bool(getattr(coordinator, "is_offgrid_mode", False)),
            "offgrid_visual_scene": str(getattr(coordinator, "offgrid_visual_scene", "home")),
            "secondary_battery_enabled": bool((coordinator.config or {}).get(CONF_ENABLE_SECONDARY_BATTERY, False)),
            "secondary_battery_backend": str((coordinator.config or {}).get(CONF_SEC_INVERTER_BACKEND) or ""),
        },
        "live_entities": _snapshot_configured_entities(hass, coordinator),
        "coordinator_snapshot": {
            "debug_status": disp_attrs.get("debug_status") or coordinator.data.get("debug_status"),
            "decision_summary": disp_attrs.get("decision_summary"),
            "decision_reason_code": disp_attrs.get("decision_reason_code"),
            "hardware_applied": disp_attrs.get("hardware_applied"),
            "target_export_kw": coordinator.data.get("target_export_kw"),
            "overnight_target_soc": coordinator.data.get("overnight_target_soc"),
            "active_import_rate_gbp": _get_active_rate_gbp(coordinator, "import"),
            "active_export_rate_gbp": _get_active_rate_gbp(coordinator, "export"),
            "grid_switch_debug": coordinator.data.get("grid_switch_debug"),
            "phase_assist_status": coordinator.data.get("phase_assist_status"),
            "phase_assist_attrs": coordinator.data.get("phase_assist_attrs"),
            "smart_loads_status": coordinator.data.get("smart_loads_status"),
            "smart_loads_attrs": coordinator.data.get("smart_loads_attrs"),
            "offgrid": coordinator.data.get("offgrid"),
            "secondary_battery": coordinator.data.get("secondary_battery"),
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
        "commissioning": _get_commissioning_scorecards(coordinator),
        "storage_summary": {
            "shadow_mode_bypass": bool(stor.get("shadow_mode_bypass", False)),
            "active_plan_override": stor.get("active_plan_override"),
            "home_tau": stor.get("home_tau"),
            "home_htc": stor.get("home_htc"),
            "solar_sky_cells_observed": len(sky_grid),
            "baseline_keys_saved": sorted(list((stor.get("inverter_baseline") or {}).keys()))
            if isinstance(stor.get("inverter_baseline"), dict)
            else [],
            "secondary_baseline_keys": sorted(list(((stor.get("hardware_baselines") or {}).get("secondary_inverter") or {}).keys()))
            if isinstance((stor.get("hardware_baselines") or {}).get("secondary_inverter"), dict)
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
