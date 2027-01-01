"""Utility Grid Outage Detection, 90-Day Backup Ledger & Automatic Outage Safety Protection.

Features:
- Event-driven sub-second detection of short utility cutouts (e.g. 15-35s village outages)
  via an optional Grid Outage / Backup Status sensor (binary alarm, gateway status text,
  or grid-side voltage/frequency sensor).
- False-positive guard: ignores planned Victron Off-Grid Idle islanding initiated by GridIQ.
- Brief 2-second confirmation debounce to filter single-sample Modbus glitches while still
  capturing genuine short blackouts down to the exact second.
- Live backup impact tracking (elapsed seconds, home kWh kept running, peak kW, SoC start -> end).
- Persisted 90-day rolling Grid Outage Ledger in GridIQStorage + Decision Timeline logging.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import CONF_GRID_OUTAGE_SENSOR, DOMAIN

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

OUTAGE_RETENTION_DAYS = 90
OUTAGE_DEBOUNCE_SEC = 2.0
OUTAGE_BANNER_TTL_SEC = 86400.0  # Show recent recovered outage banner on Live card for 24h until dismissed

_UNAVAILABLE = frozenset({"", "unknown", "unavailable", "none"})

_ALARM_ENTITY_TOKENS = (
    "grid_lost",
    "grid_loss",
    "grid_fail",
    "grid_fault",
    "outage",
    "blackout",
    "power_fail",
    "power_loss",
    "eps_mode",
    "eps_active",
    "backup_active",
    "off_grid_active",
    "island_mode",
    "alarm",
)

_OUTAGE_STATES = frozenset(
    {
        "off_grid",
        "off-grid",
        "off grid",
        "off-grid auto",
        "off_grid_auto",
        "off grid auto",
        "off grid (auto)",
        "off-grid (auto)",
        "off_grid_(auto)",
        "off-grid manual",
        "off_grid_manual",
        "off grid manual",
        "off grid (manual)",
        "off-grid (manual)",
        "off_grid_(manual)",
        "island",
        "islanded",
        "islanding",
        "eps",
        "eps_mode",
        "backup",
        "backup_mode",
        "grid_lost",
        "grid lost",
        "lost",
        "disconnected",
        "fault",
        "alarm",
        "outage",
        "blackout",
        "no_grid",
        "no grid",
        "normal(off-grid)",
        "normal (off-grid)",
        "eps mode",
        "open",
    }
)

_ONLINE_STATES = frozenset(
    {
        "on_grid",
        "normal(on-grid)",
        "normal (on-grid)",
        "closed",
        "on-grid",
        "on grid",
        "connected",
        "grid_connected",
        "normal",
        "ok",
        "online",
        "grid_ok",
        "grid ok",
        "no_alarm",
        "no alarm",
        "clear",
    }
)


def format_duration_compact(seconds: float | int) -> str:
    """Format outage duration cleanly: '35s', '4m 12s', '1h 22m'."""
    sec = max(0, int(round(float(seconds or 0))))
    if sec < 60:
        return f"{sec}s"
    mins, rem_s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem_s}s" if rem_s > 0 else f"{mins}m"
    hrs, rem_m = divmod(mins, 60)
    return f"{hrs}h {rem_m}m" if rem_m > 0 else f"{hrs}h"


def _get_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    rt = getattr(coordinator, "_grid_outage_runtime", None)
    if not isinstance(rt, dict):
        rt = {
            "active": False,
            "pending_start_ts": None,
            "start_ts": None,
            "start_iso": None,
            "last_tick_ts": None,
            "start_soc_pct": None,
            "backed_up_kwh": 0.0,
            "peak_home_kw": 0.0,
            "trigger_state": "",
            "sensor_entity_id": "",
        }
        coordinator._grid_outage_runtime = rt  # type: ignore[attr-defined]
    return rt


def _is_alarm_polarity_entity(entity_id: str, friendly_name: str = "") -> bool:
    comb = f"{entity_id} {friendly_name}".lower()
    return any(tok in comb for tok in _ALARM_ENTITY_TOKENS)


def is_intentional_gridiq_island(
    coordinator: GridIQCoordinator,
    entity_id: str = "",
) -> bool:
    """Return True when GridIQ itself intentionally opened the grid relay (Victron Off-Grid Idle).

    Note: Victron's built-in 'Grid lost' alarm fires whenever the inverter ignores AC-In
    (including intentional Off-Grid Idle), so only true upstream voltage/frequency sensors
    bypass intentional-island suppression.
    """
    if not getattr(coordinator, "supports_island_mode", False):
        return False
    low_eid = str(entity_id or "").lower()
    if any(tok in low_eid for tok in ("voltage", "volt", "freq", "hertz")):
        return False
    gs_debug = str(coordinator.data.get("grid_switch_debug") or "").lower()
    disp_attrs = coordinator.data.get("target_export_attrs") or {}
    grid_mode = str(disp_attrs.get("grid_connection_mode") or "").lower()
    offgrid_idle_on = bool(coordinator.controls.get("off_grid_idle_enable", False))
    return bool(
        offgrid_idle_on
        and ("off-grid" in gs_debug or "inverter only" in gs_debug or "off-grid" in grid_mode)
    )


def classify_grid_outage_state(
    entity_id: str,
    raw_state: Any,
    attrs: dict[str, Any] | None = None,
    *,
    currently_active: bool = False,
) -> tuple[bool | None, str]:
    """Classify a Home Assistant entity state as (is_outage_or_none, reason_label)."""
    if raw_state is None:
        return None, "missing"
    s_raw = str(raw_state).strip()
    s_low = s_raw.lower()
    if s_low in _UNAVAILABLE:
        return None, "unavailable"

    a = attrs if isinstance(attrs, dict) else {}
    unit = str(a.get("unit_of_measurement") or "").strip().lower()
    dev_cls = str(a.get("device_class") or "").strip().lower()
    friendly = str(a.get("friendly_name") or "")

    if unit in ("v", "volt", "volts") or dev_cls == "voltage":
        try:
            v = float(s_raw)
        except ValueError:
            return None, "non_numeric_voltage"
        lo_trip = 190.0 if currently_active else 180.0
        hi_trip = 258.0 if currently_active else 265.0
        if v < lo_trip or v > hi_trip:
            return True, f"Grid voltage out of bounds ({v:.1f} V)"
        return False, f"Grid voltage normal ({v:.1f} V)"

    if unit in ("hz", "hertz") or dev_cls == "frequency":
        try:
            hz = float(s_raw)
        except ValueError:
            return None, "non_numeric_freq"
        lo_f = 49.0 if currently_active else 48.5
        hi_f = 51.0 if currently_active else 51.5
        if hz < lo_f or hz > hi_f:
            return True, f"Grid frequency out of bounds ({hz:.2f} Hz)"
        return False, f"Grid frequency normal ({hz:.2f} Hz)"

    if s_low in _OUTAGE_STATES:
        return True, f"Grid status '{s_raw}'"
    if s_low in _ONLINE_STATES:
        return False, f"Grid status '{s_raw}'"
    # Substring fallback for firmware variants like "Off Grid (Auto)" or "On Grid (Normal)"
    if any(tok in s_low for tok in ("off grid", "off-grid", "off_grid")):
        return True, f"Grid status '{s_raw}'"
    if any(tok in s_low for tok in ("on grid", "on-grid", "on_grid")):
        return False, f"Grid status '{s_raw}'"

    is_alarm = _is_alarm_polarity_entity(entity_id, friendly)
    if s_low in ("on", "true", "yes", "1", "2"):
        if is_alarm:
            return True, f"Grid outage alarm '{s_raw}'"
        return False, f"Grid connected '{s_raw}'"
    if s_low in ("off", "false", "no", "0"):
        if is_alarm:
            return False, f"Grid alarm clear '{s_raw}'"
        return True, f"Grid disconnected '{s_raw}'"

    return None, f"unrecognized '{s_raw}'"


def is_grid_outage_active(coordinator: GridIQCoordinator) -> bool:
    """Return True whenever an involuntary utility grid outage is currently active."""
    rt = _get_runtime(coordinator)
    return bool(rt.get("active", False))


def get_grid_outage_payload(
    coordinator: GridIQCoordinator,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Return complete Grid Outage status, live banner metadata, and 90-day ledger."""
    ts = time.time() if now_ts is None else float(now_ts)
    sensor_eid = str(coordinator.config.get(CONF_GRID_OUTAGE_SENSOR) or "").strip()
    rt = _get_runtime(coordinator)
    outages = coordinator.storage.prune_grid_outages(now_ts=ts)

    active = bool(rt.get("active", False))
    active_outage: dict[str, Any] | None = None
    if active and rt.get("start_ts") is not None:
        dur_s = max(0, int(round(ts - float(rt["start_ts"]))))
        active_outage = {
            "start_ts": float(rt["start_ts"]),
            "start_iso": str(rt.get("start_iso") or ""),
            "duration_sec": dur_s,
            "duration_label": format_duration_compact(dur_s),
            "backed_up_kwh": round(float(rt.get("backed_up_kwh") or 0.0), 3),
            "peak_home_kw": round(float(rt.get("peak_home_kw") or 0.0), 2),
            "start_soc_pct": rt.get("start_soc_pct"),
            "trigger_state": str(rt.get("trigger_state") or ""),
        }

    last_outage = outages[0] if outages else None
    total_dur_90d = sum(int(o.get("duration_sec") or 0) for o in outages)
    total_kwh_90d = round(sum(float(o.get("backed_up_kwh") or 0.0) for o in outages), 2)

    dismissed_id = str(coordinator.storage.data.get("grid_outage_banner_dismissed_id") or "")
    recent_banner = False
    if active:
        recent_banner = True
    elif isinstance(last_outage, dict):
        end_ts = float(last_outage.get("end_ts") or last_outage.get("start_ts") or 0.0)
        oid = str(last_outage.get("id") or "")
        if (ts - end_ts) <= OUTAGE_BANNER_TTL_SEC and oid != dismissed_id:
            recent_banner = True

    return {
        "sensor_configured": bool(sensor_eid),
        "sensor_entity_id": sensor_eid or None,
        "active": active,
        "active_outage": active_outage,
        "last_outage": last_outage,
        "outages_90d": outages,
        "count_90d": len(outages),
        "total_duration_90d_sec": total_dur_90d,
        "total_duration_90d_label": format_duration_compact(total_dur_90d),
        "total_backed_up_kwh_90d": total_kwh_90d,
        "banner_visible": recent_banner,
    }


def evaluate_grid_outage(
    coordinator: GridIQCoordinator,
    *,
    now_ts: float | None = None,
    bypass_debounce: bool = False,
) -> tuple[bool, bool, bool]:
    """Evaluate grid outage sensor state, integrate backup kWh, and manage 90-day ledger."""
    ts = time.time() if now_ts is None else float(now_ts)
    sensor_eid = str(coordinator.config.get(CONF_GRID_OUTAGE_SENSOR) or "").strip()
    rt = _get_runtime(coordinator)

    if not sensor_eid:
        if rt.get("active"):
            rt["active"] = False
            rt["pending_start_ts"] = None
        payload = get_grid_outage_payload(coordinator, now_ts=ts)
        coordinator.data["grid_outage"] = payload
        coordinator.data["grid_outage_active"] = False
        return False, False, False

    st = coordinator.hass.states.get(sensor_eid)
    raw_state = st.state if st is not None else None
    attrs = dict(st.attributes) if (st is not None and isinstance(st.attributes, dict)) else {}

    classified, reason = classify_grid_outage_state(
        sensor_eid,
        raw_state,
        attrs,
        currently_active=bool(rt.get("active")),
    )
    if classified is True and is_intentional_gridiq_island(coordinator, sensor_eid):
        classified = False
        reason = "Intentional GridIQ Off-Grid Idle"

    home_kw = max(0.0, float(coordinator.data.get("home_power_kw") or 0.0))
    soc_raw = coordinator.data.get("battery_soc")
    if soc_raw is None:
        soc_raw = coordinator.get_float_or_none("battery_soc")
    soc_pct = round(float(soc_raw), 1) if soc_raw is not None else None

    transitioned = False
    dirty = False

    if classified is True:
        if not rt["active"]:
            if bypass_debounce:
                confirmed = True
            else:
                if rt.get("pending_start_ts") is None:
                    rt["pending_start_ts"] = ts
                confirmed = (ts - float(rt["pending_start_ts"])) >= OUTAGE_DEBOUNCE_SEC

            if confirmed:
                start_t = float(rt.get("pending_start_ts") or ts)
                rt["active"] = True
                rt["start_ts"] = start_t
                rt["start_iso"] = dt_util.now().strftime("%d %b %H:%M")
                rt["last_tick_ts"] = ts
                rt["start_soc_pct"] = soc_pct
                rt["backed_up_kwh"] = 0.0
                rt["peak_home_kw"] = round(home_kw, 2)
                rt["trigger_state"] = reason
                rt["sensor_entity_id"] = sensor_eid
                rt["pending_start_ts"] = None
                transitioned = True
                _LOGGER.warning(
                    "GridIQ Grid Outage detected on %s (%s) — activating backup protection",
                    sensor_eid,
                    reason,
                )
                try:
                    from .decision_timeline import record_decision_event

                    record_decision_event(
                        coordinator,
                        category="inverter",
                        severity="warning",
                        title="Grid Power Outage Detected",
                        detail=f"{reason} — holding Self-Use & pausing EV charging to protect backup battery.",
                        signature="grid_outage_active",
                    )
                except Exception:  # noqa: BLE001
                    pass
        else:
            prev_ts = float(rt.get("last_tick_ts") or ts)
            dt_s = max(0.0, min(600.0, ts - prev_ts))
            if dt_s > 0.0 and home_kw > 0.0:
                rt["backed_up_kwh"] = float(rt.get("backed_up_kwh") or 0.0) + (home_kw * dt_s / 3600.0)
            rt["peak_home_kw"] = max(float(rt.get("peak_home_kw") or 0.0), round(home_kw, 2))
            rt["last_tick_ts"] = ts

    elif classified is False:
        rt["pending_start_ts"] = None
        if rt.get("active"):
            prev_ts = float(rt.get("last_tick_ts") or ts)
            dt_s = max(0.0, min(600.0, ts - prev_ts))
            if dt_s > 0.0 and home_kw > 0.0:
                rt["backed_up_kwh"] = float(rt.get("backed_up_kwh") or 0.0) + (home_kw * dt_s / 3600.0)
            start_t = float(rt.get("start_ts") or ts)
            dur_s = max(1, int(round(ts - start_t)))
            backed_kwh = round(float(rt.get("backed_up_kwh") or 0.0), 3)
            peak_kw = round(max(float(rt.get("peak_home_kw") or 0.0), home_kw), 2)
            start_soc = rt.get("start_soc_pct")
            end_soc = soc_pct

            rec = coordinator.storage.record_grid_outage(
                start_ts=start_t,
                end_ts=ts,
                start_label=str(rt.get("start_iso") or dt_util.now().strftime("%d %b %H:%M")),
                end_label=dt_util.now().strftime("%d %b %H:%M"),
                duration_sec=dur_s,
                duration_label=format_duration_compact(dur_s),
                backed_up_kwh=backed_kwh,
                peak_home_kw=peak_kw,
                start_soc_pct=start_soc,
                end_soc_pct=end_soc,
                trigger_state=str(rt.get("trigger_state") or ""),
                sensor_entity_id=sensor_eid,
            )
            rt["active"] = False
            rt["start_ts"] = None
            rt["last_tick_ts"] = None
            transitioned = True
            dirty = True
            _LOGGER.info(
                "GridIQ Grid Outage restored after %s (%.3f kWh backed up, peak %.1f kW)",
                rec["duration_label"],
                backed_kwh,
                peak_kw,
            )
            try:
                from .decision_timeline import record_decision_event

                soc_txt = (
                    f" · SoC {start_soc:.0f}%→{end_soc:.0f}%"
                    if (start_soc is not None and end_soc is not None)
                    else ""
                )
                record_decision_event(
                    coordinator,
                    category="inverter",
                    severity="info",
                    title=f"Grid Restored ({rec['duration_label']} outage protected)",
                    detail=f"Backed up {backed_kwh:.2f} kWh (peak {peak_kw:.1f} kW{soc_txt}) — resuming normal GridIQ schedule.",
                    signature=f"grid_outage_restored_{rec['id']}",
                )
            except Exception:  # noqa: BLE001
                pass

    payload = get_grid_outage_payload(coordinator, now_ts=ts)
    coordinator.data["grid_outage"] = payload
    coordinator.data["grid_outage_active"] = bool(payload["active"])
    return bool(payload["active"]), transitioned, dirty


# ---------------------------------------------------------------------------
# Auto-Discovery of Grid Outage / Backup Status Sensors across Inverter Brands
# ---------------------------------------------------------------------------

_ADAPTER_OUTAGE_PLATFORMS: dict[str, tuple[str, ...]] = {
    "victron_gx": ("victron_gx", "victron_mqtt", "mqtt", "modbus"),
    "victron_modbus": ("modbus", "victron_gx", "victron_mqtt"),
    "sigenergy": ("sigen",),
    "goodwe": ("goodwe",),
    "givenergy": ("givenergy_local", "mqtt"),
    "foxess": ("foxess_modbus",),
    "solax_modbus": ("solax_modbus",),
    "solis_modbus": ("solax_modbus", "solis_modbus", "solarman"),
    "growatt_modbus": ("solax_modbus", "growatt_server", "solarman"),
    "sofar_modbus": ("solax_modbus", "solarman"),
    "sunsynk": ("sunsynk", "solarman", "esphome", "mqtt", "modbus"),
    "deye": ("sunsynk", "solarman", "esphome", "mqtt", "modbus"),
    "luxpower": ("luxpower", "luxpower_modbus", "luxpower_sna", "eg4_web_monitor", "solarman"),
    "solaredge": ("solaredge_modbus", "solaredge_modbus_multi", "solaredge"),
    "anker_solix": ("anker_solix",),
    "marstek_venus": ("marstek_venus_modbus", "marstek_modbus_suite", "marstek_modbus", "marstek_local_api", "marstek"),
    "zendure_solarflow": ("zendure_ha", "zendure_zensdk", "zendure"),
    "hoymiles_ms_a2": ("hoymiles_ms_a2", "hoymiles_ms", "hoymiles", "mqtt"),
    "sessy": ("sessy",),
    "ecoflow": ("ecoflow_energy", "ecoflow_cloud", "ecoflow_local", "ecoflow_api", "ecoflow", "ef_ble"),
    "huawei_solar": ("huawei_solar",),
    "fronius": ("fronius", "fronius_modbus", "fronius_gen24_modbus", "sunspec"),
    "enphase_envoy": ("enphase_envoy",),
    "tesla_powerwall": ("powerwall", "teslemetry", "tesla_fleet", "tesla_custom"),
}

_OUTAGE_STATUS_INCLUDE: tuple[str, ...] = (
    "plant_grid_connection_status",
    "grid_connection_status",
    "grid_lost",
    "grid_loss",
    "plant_grid_status",
    "grid_status",
    "on_grid_status",
    "grid_connected",
    "grid_relay_status",
    "grid_relay",
    "grid_state",
    "eps_mode",
    "eps_status",
    "eps_active",
    "backup_mode",
    "off_grid_status",
    "off_grid_state",
    "grid_failure",
    "grid_fault",
    "grid_alarm",
)

_BINARY_OUTAGE_EXTRA_INCLUDE: tuple[str, ...] = (
    "grid_power",
    "grid_available",
    "grid_ok",
    "mains_power",
)

_OUTAGE_STATUS_EXCLUDE: tuple[str, ...] = (
    "gridiq",
    "evcs",
    "wallbox",
    "charger",
    "vehicle",
    "car_",
    "heat_pump",
    "heatpump",
    "switch_position",
    "vebus_mode",
    "power",
    "energy",
    "current",
    "import",
    "export",
    "price",
    "rate",
    "tariff",
    "cost",
    "setpoint",
    "limit",
    "soc",
    "today",
    "daily",
    "total",
    "count",
    "duration",
    "battery",
)

_GRID_VOLTAGE_INCLUDE: tuple[str, ...] = (
    "grid_l1_voltage",
    "grid_voltage_l1",
    "grid_voltage",
    "on_grid_voltage",
    "vgrid",
    "r_volt",
    "rvolt",
    "ac_voltage_an",
    "ac_input_voltage_l1",
    "ac_in_voltage_l1",
    "ac_input_l1_voltage",
    "ac_in_l1_voltage",
    "ac_input_voltage",
    "ac_in_voltage",
    "mains_voltage",
    "utility_voltage",
    "grid_meter_voltage",
)

_GRID_VOLTAGE_EXCLUDE: tuple[str, ...] = (
    "gridiq",
    "battery",
    "batt",
    "dc_",
    "_dc",
    "pv_",
    "_pv",
    "solar",
    "mppt",
    "string",
    "cell",
    "output",
    "ac_out",
    "load",
    "eps",
    "backup",
    "ups",
    "evcs",
    "charger",
    "vehicle",
    "car_",
    "min_",
    "max_",
    "limit",
    "setpoint",
    "l2",
    "l3",
)


def discover_grid_outage_sensor(
    hass: Any,
    adapter_id: str | None = None,
    *,
    off_grid_idle_enabled: bool = False,
) -> str | None:
    """Auto-discover the best Grid Outage / Backup Status sensor for the active inverter adapter.

    - Scopes strictly to the active inverter's HA integration platform(s) first (avoiding
      unrelated devices), then falls back to all HA states only for generic/modbus setups.
    - When Victron Off-Grid Idle is enabled, prefers an upstream grid-side AC input voltage
      sensor over Victron's built-in Grid Lost alarm (which also triggers during intentional
      Off-Grid Idle islanding).
    - Never matches battery/PV/DC/AC-Out/load/EV/GridIQ entities.
    """
    from ..adapters.discovery import collect_platform_candidates, match_best_entity

    aid = str(adapter_id or "").strip().lower()
    platforms = _ADAPTER_OUTAGE_PLATFORMS.get(aid)

    candidates: list[dict[str, Any]] = []
    if platforms:
        candidates = collect_platform_candidates(hass, platforms)

    # Also inspect raw HA states for matching entities when platform registry isn't populated
    # (e.g. YAML Modbus/MQTT sensors or Generic HA adapter)
    if not candidates:
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "")
            if not eid.startswith(("binary_sensor.", "sensor.")):
                continue
            low_eid = eid.lower()
            if "gridiq" in low_eid:
                continue
            attrs = dict(st.attributes) if isinstance(getattr(st, "attributes", None), dict) else {}
            fname = str(attrs.get("friendly_name") or "")
            domain = eid.split(".", 1)[0]
            opts_raw = attrs.get("options") if isinstance(attrs.get("options"), (list, tuple)) else ()
            opts_low = tuple(str(o).strip().lower() for o in opts_raw)
            st_val = str(getattr(st, "state", "") or "")
            candidates.append(
                {
                    "entity_id": eid,
                    "domain": domain,
                    "platform": "",
                    "device_id": None,
                    "device_class": str(attrs.get("device_class") or "").lower(),
                    "unit": str(attrs.get("unit_of_measurement") or ""),
                    "blob": f"{low_eid} {fname.lower()}",
                    "has_live_state": st_val not in ("unknown", "unavailable", ""),
                    "options": tuple(str(o) for o in opts_raw),
                    "options_lower": opts_low,
                    "attributes": attrs,
                }
            )

    if not candidates:
        return None

    def _find_status() -> str | None:
        # Prefer binary_sensor alarms/indicators first (allowing SolarEdge binary_sensor.*_grid_power),
        # then text grid_status / relay sensors (excluding numeric power sensors).
        bin_exclude = tuple(tok for tok in _OUTAGE_STATUS_EXCLUDE if tok != "power")
        hit_bin = match_best_entity(
            candidates,
            domain="binary_sensor",
            include_any=(*_OUTAGE_STATUS_INCLUDE, *_BINARY_OUTAGE_EXTRA_INCLUDE),
            prefer=(
                "grid_lost",
                "grid_status",
                "grid_connected",
                "grid_power",
                "grid_relay_status",
                "eps_mode",
                "eps_status",
            ),
            exclude=bin_exclude,
        )
        if hit_bin:
            return hit_bin
        return match_best_entity(
            candidates,
            domain="sensor",
            include_any=_OUTAGE_STATUS_INCLUDE,
            prefer=(
                "plant_grid_connection_status",
                "grid_connection_status",
                "plant_grid_status",
                "grid_lost",
                "grid_status",
                "on_grid_status",
                "grid_connected",
                "grid_relay_status",
                "eps_mode",
                "eps_status",
            ),
            exclude=_OUTAGE_STATUS_EXCLUDE,
        )

    def _find_grid_voltage() -> str | None:
        # Only match genuine voltage sensors (unit V or device_class voltage) on the grid/AC-in side
        volt_cands = [
            c
            for c in candidates
            if c.get("domain") == "sensor"
            and (
                str(c.get("device_class") or "").lower() == "voltage"
                or str(c.get("unit") or "").strip().lower() in ("v", "volt", "volts")
            )
        ]
        if not volt_cands:
            return None
        return match_best_entity(
            volt_cands,
            domain="sensor",
            include_any=_GRID_VOLTAGE_INCLUDE,
            prefer=(
                "grid_voltage",
                "grid_l1_voltage",
                "grid_voltage_l1",
                "on_grid_voltage",
                "vgrid",
                "r_volt",
                "rvolt",
                "ac_voltage_an",
                "ac_input_voltage_l1",
                "ac_in_voltage_l1",
                "ac_input_voltage",
                "ac_in_voltage",
            ),
            exclude=_GRID_VOLTAGE_EXCLUDE,
        )

    is_victron_island = aid in ("victron_gx", "victron_modbus") and bool(off_grid_idle_enabled)
    if is_victron_island:
        return _find_grid_voltage() or _find_status()
    return _find_status() or _find_grid_voltage()
