"""Per-String Solar PV (MPPT) Auto-Discovery, Normalization & Local Daily Yield Fallback.

Supports dynamic multi-string solar comparison across Victron MPPT RS trackers
(`PV tracker <Name> power` + `Tracker <Name> yield today`), Sigenergy SigenStor
(`pv1_power`..`pv4_power` + `mySigen` roof names), SolaX, FoxESS, GoodWe, GivEnergy,
Sunsynk/Deye, Luxpower/EG4, SolarEdge, and Generic HA sensors.
"""

from __future__ import annotations

import logging
import re
import time
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import CONF_PV_STRINGS

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

MAX_PV_STRINGS = 8
_SENTINEL_MAX_WATTS = 60000.0
_UNAVAILABLE = frozenset({"", "unknown", "unavailable", "none"})

_ADAPTER_PV_PLATFORMS: dict[str, tuple[str, ...]] = {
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
}

_PV_POWER_EXCLUDE_TOKENS: tuple[str, ...] = (
    "gridiq",
    "max_power",
    "max power",
    "peak_power",
    "rated",
    "capacity",
    "limit",
    "yield",
    "energy",
    "daily",
    "today",
    "yesterday",
    "total",
    "voltage",
    "current",
    "operation_mode",
    "operation mode",
    "state",
    "status",
    "battery",
    "grid",
    "load",
    "home",
    "evcs",
    "charger",
    "vehicle",
    "heat_pump",
    "diverter",
    "forecast",
    "solcast",
    "open_meteo",
)

_PV_YIELD_EXCLUDE_TOKENS: tuple[str, ...] = (
    "gridiq",
    "yesterday",
    "total",
    "lifetime",
    "system_yield",
    "system yield",
    "month",
    "year",
    "power",
    "voltage",
    "current",
    "battery",
    "grid",
    "load",
    "home",
    "evcs",
    "charger",
    "forecast",
    "solcast",
)

# Match Victron `pv_tracker_<name>_power` OR standard `pv1_power`, `pv_2_power`, `mppt_1_power`, `string_1_power`, `pv_string_2_power`
_RE_VICTRON_TRACKER_PWR = re.compile(r"pv[_\s]+tracker[_\s]+(.+?)[_\s]+power(?:[_\s]+\d+)?$", re.I)
_RE_VICTRON_TRACKER_YIELD = re.compile(r"tracker[_\s]+(.+?)[_\s]+yield[_\s]+today(?:[_\s]+\d+)?$", re.I)
_RE_NUMBERED_PV_PWR = re.compile(
    r"(?:^|[_\s])(?:pv|mppt|pv[_\s]*string|solar[_\s]*string|string)[_\s]*([1-9])(?:[_\s]+(?:dc[_\s]+)?)?power(?:[_\s]+\d+)?$",
    re.I,
)
_RE_NUMBERED_PV_YIELD = re.compile(
    r"(?:^|[_\s])(?:pv|mppt|pv[_\s]*string|solar[_\s]*string|string)[_\s]*([1-9])[_\s]+(?:daily[_\s]+)?(?:yield|energy|generation)(?:[_\s]+(?:today|daily))?(?:[_\s]+\d+)?$",
    re.I,
)


def _is_power_unit_or_class(unit: str, dclass: str) -> bool:
    u = unit.strip().lower()
    dc = dclass.strip().lower()
    return dc == "power" or u in ("w", "kw", "watt", "watts")


def _is_energy_unit_or_class(unit: str, dclass: str) -> bool:
    u = unit.strip().lower()
    dc = dclass.strip().lower()
    return dc == "energy" or u in ("kwh", "wh", "mwh")


def _extract_string_label_and_key(entity_id: str, friendly_name: str) -> tuple[str, str] | None:
    """Return (clean_label, match_key) if entity looks like a per-string PV power sensor, else None."""
    low_eid = entity_id.lower()
    low_fn = friendly_name.lower()
    blob = f"{low_eid} {low_fn}"
    if any(tok in blob for tok in _PV_POWER_EXCLUDE_TOKENS):
        return None

    # 1. Victron SmartSolar MPPT RS tracker format: "PV tracker Back power" / "PV tracker Garage power"
    m_v = _RE_VICTRON_TRACKER_PWR.search(friendly_name) or _RE_VICTRON_TRACKER_PWR.search(
        entity_id.split(".", 1)[-1].replace("_", " ")
    )
    if m_v:
        raw_lbl = re.sub(r"[_\s]+", " ", m_v.group(1)).strip()
        if raw_lbl:
            label = raw_lbl if any(c.isupper() for c in raw_lbl) else raw_lbl.title()
            key = re.sub(r"[^a-z0-9]+", "_", raw_lbl.lower()).strip("_")
            return label, f"tracker_{key}"

    # 2. Standard numbered MPPT / PV string format: PV1 Power, MPPT 2 Power, PV String 3 Power
    m_n = _RE_NUMBERED_PV_PWR.search(entity_id.split(".", 1)[-1]) or _RE_NUMBERED_PV_PWR.search(friendly_name)
    if m_n:
        num = m_n.group(1)
        clean_fn = re.sub(r"\b(?:dc\s+)?power\b", "", friendly_name, flags=re.I).strip(" -_:")
        clean_fn = re.sub(
            r"^(?:sigen|sigenergy|inverter|solax|foxess|goodwe|givenergy|sunsynk|deye|luxpower|solaredge|victron)[\s_-]*",
            "",
            clean_fn,
            flags=re.I,
        ).strip(" -_:")
        label = clean_fn if clean_fn and len(clean_fn) <= 24 else f"PV{num}"
        return label, f"pv{num}"

    return None


def _extract_yield_key(entity_id: str, friendly_name: str) -> str | None:
    """Return matching string key for a per-string daily yield/energy sensor, else None."""
    low_eid = entity_id.lower()
    low_fn = friendly_name.lower()
    blob = f"{low_eid} {low_fn}"
    if any(tok in blob for tok in _PV_YIELD_EXCLUDE_TOKENS):
        return None
    if "today" not in blob and "daily" not in blob:
        return None

    m_v = _RE_VICTRON_TRACKER_YIELD.search(friendly_name) or _RE_VICTRON_TRACKER_YIELD.search(
        entity_id.split(".", 1)[-1].replace("_", " ")
    )
    if m_v:
        raw_lbl = re.sub(r"[^a-z0-9]+", "_", m_v.group(1).lower()).strip("_")
        if raw_lbl:
            return f"tracker_{raw_lbl}"

    m_n = _RE_NUMBERED_PV_YIELD.search(entity_id.split(".", 1)[-1]) or _RE_NUMBERED_PV_YIELD.search(friendly_name)
    if m_n:
        return f"pv{m_n.group(1)}"

    return None


def _trailing_dup_suffix(entity_id: str) -> int:
    """Extract Home Assistant duplicate entity suffix `_2`, `_3`, else 1."""
    m = re.search(r"_(\d+)$", entity_id.lower())
    return int(m.group(1)) if m else 1


def _collect_pv_candidates(hass: Any, adapter_id: str | None) -> list[dict[str, Any]]:
    """Collect enabled sensor candidates scoped to inverter platform(s), with HA-state fallback."""
    from ..adapters.discovery import collect_platform_candidates

    aid = str(adapter_id or "").strip().lower()
    platforms = _ADAPTER_PV_PLATFORMS.get(aid)
    cands: list[dict[str, Any]] = []
    if platforms:
        cands = [c for c in collect_platform_candidates(hass, platforms) if c.get("domain") == "sensor"]

    if not cands:
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "")
            if not eid.startswith("sensor.") or "gridiq" in eid.lower():
                continue
            attrs = dict(st.attributes) if isinstance(getattr(st, "attributes", None), dict) else {}
            fname = str(attrs.get("friendly_name") or eid.split(".", 1)[-1].replace("_", " "))
            st_val = str(getattr(st, "state", "") or "")
            cands.append(
                {
                    "entity_id": eid,
                    "domain": "sensor",
                    "platform": "",
                    "device_id": None,
                    "device_class": str(attrs.get("device_class") or "").lower(),
                    "unit": str(attrs.get("unit_of_measurement") or ""),
                    "blob": f"{eid.lower()} {fname.lower()}",
                    "has_live_state": st_val.lower() not in _UNAVAILABLE,
                    "attributes": attrs,
                    "state": st_val,
                }
            )
    return cands


def count_disabled_pv_string_entities(hass: Any, adapter_id: str | None = None) -> int:
    """Count disabled per-string PV power sensors in HA's Entity Registry for helpful Config Flow hints."""
    try:
        ent_reg = er.async_get(hass)
    except Exception:  # noqa: BLE001
        return 0
    entities = getattr(ent_reg, "entities", None)
    if not isinstance(entities, dict):
        return 0

    aid = str(adapter_id or "").strip().lower()
    platforms = set(_ADAPTER_PV_PLATFORMS.get(aid) or ())
    count = 0
    for entry in entities.values():
        if getattr(entry, "domain", "") != "sensor":
            continue
        if not getattr(entry, "disabled_by", None):
            continue
        plat = str(getattr(entry, "platform", "") or "").lower()
        if platforms and plat and plat not in platforms:
            continue
        eid = str(getattr(entry, "entity_id", "") or "")
        fname = str(getattr(entry, "name", None) or getattr(entry, "original_name", None) or "")
        if _extract_string_label_and_key(eid, fname) is not None:
            count += 1
    return count


def discover_pv_strings(
    hass: Any,
    adapter_id: str | None = None,
) -> list[dict[str, Any]]:
    """Auto-discover enabled per-string PV power sensors (+ matching daily yield sensors).

    - Ignores unavailable/unknown or Modbus sentinel (>60 kW) sensors.
    - Disambiguates duplicate names cleanly (e.g. 'Garage' x2 -> 'Garage 1', 'Garage 2').
    - Auto-pairs matching per-string daily yield sensors (including `_2` duplicate suffixes).
    """
    cands = _collect_pv_candidates(hass, adapter_id)
    if not cands:
        return []

    power_hits: list[dict[str, Any]] = []
    yield_by_key: dict[tuple[Any, str], list[dict[str, Any]]] = {}

    for c in cands:
        eid = str(c["entity_id"])
        attrs = c.get("attributes") if isinstance(c.get("attributes"), dict) else {}
        fname = str(attrs.get("friendly_name") or eid.split(".", 1)[-1].replace("_", " "))
        unit = str(c.get("unit") or attrs.get("unit_of_measurement") or "")
        dclass = str(c.get("device_class") or attrs.get("device_class") or "")
        dev_id = c.get("device_id")

        if _is_power_unit_or_class(unit, dclass):
            parsed = _extract_string_label_and_key(eid, fname)
            if parsed is not None:
                st = hass.states.get(eid)
                raw_s = str(st.state) if st is not None else str(c.get("state") or "")
                if raw_s.strip().lower() in _UNAVAILABLE:
                    continue
                try:
                    val = float(raw_s)
                    val_w = val * 1000.0 if unit.strip().lower() == "kw" else val
                    if abs(val_w) >= _SENTINEL_MAX_WATTS:
                        continue
                except (TypeError, ValueError):
                    continue
                label, mkey = parsed
                power_hits.append(
                    {
                        "entity_id": eid,
                        "label": label,
                        "match_key": mkey,
                        "device_id": dev_id,
                        "dup_idx": _trailing_dup_suffix(eid),
                    }
                )
        elif _is_energy_unit_or_class(unit, dclass):
            ykey = _extract_yield_key(eid, fname)
            if ykey is not None:
                yield_by_key.setdefault((dev_id, ykey), []).append(
                    {"entity_id": eid, "dup_idx": _trailing_dup_suffix(eid)}
                )

    if not power_hits:
        return []

    power_hits.sort(key=lambda r: (r["match_key"], r["dup_idx"], r["entity_id"]))

    label_totals: dict[str, int] = {}
    for h in power_hits:
        lk = h["label"].lower()
        label_totals[lk] = label_totals.get(lk, 0) + 1
    label_seen: dict[str, int] = {}

    used_yields: set[str] = set()
    results: list[dict[str, Any]] = []
    for idx, h in enumerate(power_hits[:MAX_PV_STRINGS], start=1):
        lk = h["label"].lower()
        if label_totals[lk] > 1:
            label_seen[lk] = label_seen.get(lk, 0) + 1
            final_name = f"{h['label']} {label_seen[lk]}"
        else:
            final_name = h["label"]

        daily_eid: str | None = None
        y_list = list(
            yield_by_key.get((h["device_id"], h["match_key"]))
            or yield_by_key.get((None, h["match_key"]))
            or []
        )
        y_list.sort(key=lambda y: (y["dup_idx"], y["entity_id"]))
        for y in y_list:
            if y["entity_id"] not in used_yields and y["dup_idx"] == h["dup_idx"]:
                daily_eid = y["entity_id"]
                used_yields.add(daily_eid)
                break
        if daily_eid is None:
            for y in y_list:
                if y["entity_id"] not in used_yields:
                    daily_eid = y["entity_id"]
                    used_yields.add(daily_eid)
                    break

        results.append(
            {
                "id": f"pv{idx}",
                "name": final_name,
                "power_entity": h["entity_id"],
                "daily_entity": daily_eid,
                "panels": 0,
                "panel_wp": 0,
            }
        )

    return results


def get_configured_pv_strings(config: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return normalized list of configured PV strings from ConfigEntry."""
    if not isinstance(config, dict):
        return []
    raw = config.get(CONF_PV_STRINGS)
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw[:MAX_PV_STRINGS], start=1):
        if not isinstance(item, dict):
            continue
        pe = str(item.get("power_entity") or "").strip()
        if not pe:
            continue
        de = str(item.get("daily_entity") or "").strip() or None
        name = str(item.get("name") or "").strip() or f"String {idx}"
        try:
            panels = max(0, min(200, int(item.get("panels") or 0)))
        except (TypeError, ValueError):
            panels = 0
        try:
            panel_wp = max(0, min(1500, int(item.get("panel_wp") or 0)))
        except (TypeError, ValueError):
            panel_wp = 0
        out.append(
            {
                "id": str(item.get("id") or f"pv{idx}"),
                "name": name,
                "power_entity": pe,
                "daily_entity": de,
                "panels": panels,
                "panel_wp": panel_wp,
            }
        )
    return out


def _read_entity_power_kw(hass: Any, entity_id: str) -> float:
    st = hass.states.get(entity_id)
    if st is None:
        return 0.0
    raw_s = str(getattr(st, "state", "") or "").strip()
    if raw_s.lower() in _UNAVAILABLE:
        return 0.0
    try:
        val = float(raw_s)
    except ValueError:
        return 0.0
    attrs = getattr(st, "attributes", None) or {}
    unit = str(attrs.get("unit_of_measurement") or "W").strip().lower()
    kw = val if unit == "kw" else (val / 1000.0)
    if kw < 0.0 or kw > 60.0:
        return 0.0
    return round(kw, 3)


def _read_entity_energy_kwh(hass: Any, entity_id: str | None) -> float | None:
    if not entity_id:
        return None
    st = hass.states.get(entity_id)
    if st is None:
        return None
    raw_s = str(getattr(st, "state", "") or "").strip()
    if raw_s.lower() in _UNAVAILABLE:
        return None
    try:
        val = float(raw_s)
    except ValueError:
        return None
    attrs = getattr(st, "attributes", None) or {}
    unit = str(attrs.get("unit_of_measurement") or "kWh").strip().lower()
    if unit == "wh":
        kwh = val / 1000.0
    elif unit == "mwh":
        kwh = val * 1000.0
    else:
        kwh = val
    return round(max(0.0, kwh), 3)


def integrate_pv_strings_sample(
    coordinator: GridIQCoordinator,
    *,
    now_ts: float | None = None,
) -> None:
    """Integrate local daily kWh fallback for any configured PV string lacking a daily yield sensor."""
    strings = get_configured_pv_strings(coordinator.config)
    if not strings:
        return

    ts = time.time() if now_ts is None else float(now_ts)
    today_str = dt_util.now().strftime("%Y-%m-%d")
    store_map = coordinator.storage.data.get("pv_strings_daily")
    if not isinstance(store_map, dict) or store_map.get("date") != today_str:
        store_map = {"date": today_str, "kwh": {}}
        coordinator.storage.data["pv_strings_daily"] = store_map

    rt = getattr(coordinator, "_pv_strings_rt", None)
    if not isinstance(rt, dict):
        rt = {"last_ts": ts}
        coordinator._pv_strings_rt = rt  # type: ignore[attr-defined]
        return

    dt_s = max(0.0, min(600.0, ts - float(rt.get("last_ts") or ts)))
    rt["last_ts"] = ts
    if dt_s <= 0.0:
        return

    kwh_bucket = store_map.setdefault("kwh", {})
    for s in strings:
        if s.get("daily_entity"):
            continue
        p_kw = _read_entity_power_kw(coordinator.hass, s["power_entity"])
        if p_kw > 0.005:
            prev = float(kwh_bucket.get(s["power_entity"]) or 0.0)
            kwh_bucket[s["power_entity"]] = round(prev + (p_kw * dt_s / 3600.0), 4)


def get_pv_strings_snapshot(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Build normalized live PV string comparison payload for WebSocket, UI cards & Assist."""
    strings = get_configured_pv_strings(coordinator.config)
    if not strings:
        return {
            "count": 0,
            "total_kw": 0.0,
            "total_daily_kwh": 0.0,
            "has_panels": False,
            "has_rated_wp": False,
            "strings": [],
        }

    today_str = dt_util.now().strftime("%Y-%m-%d")
    store_map = coordinator.storage.data.get("pv_strings_daily")
    local_kwh_map = (
        store_map.get("kwh", {})
        if (isinstance(store_map, dict) and store_map.get("date") == today_str)
        else {}
    )

    rows: list[dict[str, Any]] = []
    total_kw = 0.0
    total_daily_kwh = 0.0
    for s in strings:
        p_kw = _read_entity_power_kw(coordinator.hass, s["power_entity"])
        p_w = round(p_kw * 1000.0, 1)
        sensor_daily = _read_entity_energy_kwh(coordinator.hass, s.get("daily_entity"))
        daily_kwh = (
            sensor_daily
            if sensor_daily is not None
            else round(float(local_kwh_map.get(s["power_entity"]) or 0.0), 2)
        )
        panels = int(s.get("panels") or 0)
        panel_wp = int(s.get("panel_wp") or 0)
        rated_kw = round((panels * panel_wp) / 1000.0, 2) if (panels > 0 and panel_wp > 0) else 0.0
        w_per_panel = round(p_w / panels, 1) if panels > 0 else None
        pct_rated = (
            round(min(130.0, (p_w / float(panels * panel_wp)) * 100.0), 1)
            if (panels > 0 and panel_wp > 0)
            else None
        )
        total_kw += p_kw
        total_daily_kwh += daily_kwh
        rows.append(
            {
                "id": s["id"],
                "name": s["name"],
                "power_entity": s["power_entity"],
                "daily_entity": s.get("daily_entity"),
                "panels": panels,
                "panel_wp": panel_wp,
                "rated_kw": rated_kw,
                "power_kw": round(p_kw, 3),
                "power_w": p_w,
                "daily_kwh": round(daily_kwh, 2),
                "daily_source": "sensor" if sensor_daily is not None else "integrated",
                "watts_per_panel": w_per_panel,
                "pct_rated": pct_rated,
            }
        )

    for r in rows:
        r["share_pct"] = round((r["power_kw"] / total_kw) * 100.0, 1) if total_kw > 0.01 else 0.0

    from .string_doctor import get_pv_string_doctor_snapshot

    doc_snap = get_pv_string_doctor_snapshot(coordinator, rows)
    for r in rows:
        r["doctor"] = doc_snap["per_string"].get(r["power_entity"])

    return {
        "count": len(rows),
        "total_kw": round(total_kw, 2),
        "total_daily_kwh": round(total_daily_kwh, 2),
        "has_panels": any(r["panels"] > 0 for r in rows),
        "has_rated_wp": any(r["panels"] > 0 and r["panel_wp"] > 0 for r in rows),
        "string_doctor": doc_snap["summary"],
        "strings": rows,
    }
