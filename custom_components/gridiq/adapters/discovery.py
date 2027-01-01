"""Shared entity discovery, strict matching, telemetry parsing, and diagnostics."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

_LOGGER = logging.getLogger(__name__)

_LOGGED_UNKNOWN_STATES: set[tuple[str, str]] = set()
_MAX_LOGGED_UNKNOWN_STATES = 500


def has_token(blob: str, token: str) -> bool:
    """Match whole token so short words like 'ev' do not match inside 'device'."""
    if not token:
        return False
    if "_" in token or " " in token or "-" in token:
        return token in blob
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", blob))


def parse_csv_tokens(raw: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Parse a comma/semicolon-separated string or iterable into normalized lowercase tokens."""
    if not raw:
        return ()
    if isinstance(raw, (list, tuple, set)):
        parts = [str(item).strip().lower() for item in raw]
    else:
        parts = [p.strip().lower() for p in re.split(r"[,;\n]+", str(raw))]
    return tuple(p for p in parts if p)


def resolve_device_name(
    hass: HomeAssistant, device_id: str | None, fallback: str
) -> str:
    """Resolve user-assigned or integration device name from HA Device Registry."""
    if not device_id:
        return fallback
    dev_reg = dr.async_get(hass)
    dev = dev_reg.async_get(device_id)
    if dev is None:
        return fallback
    return str(dev.name_by_user or dev.name or fallback).strip() or fallback


def get_entity_platform(hass: HomeAssistant, entity_id: str | None) -> str:
    """Return the owning HA integration platform for an entity_id, or 'unknown'."""
    if not entity_id:
        return "unknown"
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(entity_id)
    if entry and entry.platform:
        return str(entry.platform)
    return "unknown"


def log_unknown_state_once(
    hass: HomeAssistant,
    entity_id: str | None,
    raw_state: str | None,
    *,
    context: str = "vehicle_plug",
) -> None:
    """Log an unrecognized state string once per (entity_id, raw_state) with enum options."""
    if not entity_id or raw_state is None:
        return
    norm = str(raw_state).strip()
    if not norm or norm.lower() in ("unknown", "unavailable"):
        return

    cache_key = (entity_id, norm.lower())
    if cache_key in _LOGGED_UNKNOWN_STATES:
        return
    if len(_LOGGED_UNKNOWN_STATES) >= _MAX_LOGGED_UNKNOWN_STATES:
        _LOGGED_UNKNOWN_STATES.clear()
    _LOGGED_UNKNOWN_STATES.add(cache_key)

    platform = get_entity_platform(hass, entity_id)
    state_obj = hass.states.get(entity_id)
    options = (
        state_obj.attributes.get("options")
        if (state_obj is not None and state_obj.attributes)
        else None
    )
    if options:
        _LOGGER.warning(
            "GridIQ [%s]: unrecognized state '%s' from %s (platform=%s, enum options=%s). "
            "You can map this state in custom state overrides or report it for preset support.",
            context,
            norm,
            entity_id,
            platform,
            list(options),
        )
    else:
        _LOGGER.warning(
            "GridIQ [%s]: unrecognized state '%s' from %s (platform=%s). "
            "You can map this state in custom state overrides or report it for preset support.",
            context,
            norm,
            entity_id,
            platform,
        )


def collect_platform_candidates(
    hass: HomeAssistant,
    platforms: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Build normalized Entity Registry candidate dicts for the given integration platforms."""
    ent_reg = er.async_get(hass)
    candidates: list[dict[str, Any]] = []

    for entry in ent_reg.entities.values():
        if entry.disabled:
            continue
        if platforms is not None and entry.platform not in platforms:
            continue

        state_obj = hass.states.get(entry.entity_id)
        attrs = dict(state_obj.attributes) if (state_obj and state_obj.attributes) else {}

        dclass = str(
            getattr(entry, "device_class", None)
            or getattr(entry, "original_device_class", None)
            or attrs.get("device_class")
            or ""
        ).lower()
        unit = str(
            getattr(entry, "unit_of_measurement", None)
            or attrs.get("unit_of_measurement")
            or ""
        ).lower()
        name_part = str(
            getattr(entry, "name", None)
            or getattr(entry, "original_name", None)
            or (state_obj.name if state_obj else "")
            or ""
        ).lower()
        uid_part = str(entry.unique_id or "").lower()
        eid_part = entry.entity_id.lower()
        blob = f"{uid_part} {eid_part} {name_part}"

        raw_options = attrs.get("options") or []
        options_lower = tuple(str(opt).strip().lower() for opt in raw_options)

        has_live = bool(
            state_obj is not None
            and state_obj.state not in ("unknown", "unavailable", None, "")
        )

        candidates.append(
            {
                "entity_id": entry.entity_id,
                "domain": entry.domain,
                "platform": entry.platform or "",
                "device_id": entry.device_id,
                "device_class": dclass,
                "unit": unit,
                "blob": blob,
                "has_live_state": has_live,
                "options": tuple(str(opt) for opt in raw_options),
                "options_lower": options_lower,
                "attributes": attrs,
            }
        )

    return candidates


def collect_candidates_with_state_fallback(
    hass: HomeAssistant,
    platforms: tuple[str, ...],
    fallback_tokens: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Collect entity candidates for integration platforms, falling back to state token scan for MQTT/YAML."""
    cands = collect_platform_candidates(hass, platforms=platforms)
    seen = {c["entity_id"] for c in cands}
    if not fallback_tokens:
        return cands
    all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
    for st in all_states:
        eid = str(getattr(st, "entity_id", "") or "")
        if not eid or eid in seen or "." not in eid:
            continue
        attrs = dict(st.attributes) if getattr(st, "attributes", None) else {}
        fname = str(attrs.get("friendly_name") or "")
        blob = f"{eid} {fname}".lower()
        if not any(tok in blob for tok in fallback_tokens):
            continue
        domain = eid.split(".", 1)[0]
        dclass = str(attrs.get("device_class") or "").lower()
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        raw_opts = attrs.get("options")
        opts_l = tuple(str(o).strip().lower() for o in raw_opts) if isinstance(raw_opts, (list, tuple)) else ()
        has_live = str(getattr(st, "state", "") or "").strip().lower() not in ("", "unknown", "unavailable", "none")
        cands.append(
            {
                "entity_id": eid,
                "domain": domain,
                "platform": "state_fallback",
                "device_id": None,
                "device_class": dclass,
                "unit": unit,
                "blob": blob,
                "has_live_state": has_live,
                "options": tuple(str(o) for o in raw_opts) if isinstance(raw_opts, (list, tuple)) else (),
                "options_lower": opts_l,
                "attributes": attrs,
            }
        )
        seen.add(eid)
    return cands


def is_power_candidate(item: dict[str, Any]) -> bool:
    """Return True if candidate represents an electrical power sensor (W, kW, MW)."""
    return bool(
        item["device_class"] == "power"
        or item["unit"] in ("w", "kw", "mw")
        or has_token(item["blob"], "power")
    )


def is_energy_candidate(item: dict[str, Any]) -> bool:
    """Return True if candidate represents an electrical energy sensor (Wh, kWh, MWh)."""
    return bool(
        item["device_class"] == "energy"
        or item["unit"] in ("wh", "kwh", "mwh")
        or has_token(item["blob"], "energy")
    )


def _options_contain_phrase(options_lower: tuple[str, ...], phrase: str) -> bool:
    """Return True if any option equals or contains the normalized phrase."""
    norm = phrase.strip().lower()
    if not norm:
        return False
    alt_space = norm.replace("_", " ")
    alt_under = norm.replace(" ", "_")
    for opt in options_lower:
        if opt in (norm, alt_space, alt_under):
            return True
        if len(norm) > 2 and (norm in opt or alt_space in opt or alt_under in opt):
            return True
    return False


def match_best_entity(
    candidates: list[dict[str, Any]],
    *,
    domain: str | tuple[str, ...],
    include_any: tuple[str, ...] = (),
    include_all: tuple[str, ...] = (),
    prefer: tuple[str, ...] = (),
    prefer_domains: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    device_classes: tuple[str, ...] = (),
    require_power: bool = False,
    require_energy: bool = False,
    require_options_all: tuple[str, ...] = (),
    require_options_any: tuple[str, ...] = (),
    device_id: str | None = None,
) -> str | None:
    """Score entity registry candidates strictly and return the highest-scoring entity_id."""
    domains = (domain,) if isinstance(domain, str) else domain
    best_eid: str | None = None
    best_score = 0

    for item in candidates:
        if item["domain"] not in domains:
            continue
        if device_id is not None and item["device_id"] != device_id:
            continue

        blob = item["blob"]
        if any(has_token(blob, bad) for bad in exclude):
            continue
        if include_all and not all(has_token(blob, req) for req in include_all):
            continue
        if include_any and not any(has_token(blob, inc) for inc in include_any):
            continue
        if require_power and not is_power_candidate(item):
            continue
        if require_energy and not is_energy_candidate(item):
            continue

        opts_lower = item["options_lower"]
        if require_options_all and not all(
            _options_contain_phrase(opts_lower, req) for req in require_options_all
        ):
            continue
        if require_options_any and not any(
            _options_contain_phrase(opts_lower, req) for req in require_options_any
        ):
            continue

        score = 10
        if device_classes and item["device_class"] in device_classes:
            score += 8
        if prefer_domains and item["domain"] in prefer_domains:
            idx = prefer_domains.index(item["domain"])
            score += max(4, 14 - (idx * 5))
        for pref in prefer:
            if has_token(blob, pref):
                score += 5
        if item["has_live_state"]:
            score += 3

        if score > best_score:
            best_score = score
            best_eid = item["entity_id"]

    return best_eid


def match_three_phase_family(
    candidates: list[dict[str, Any]],
    *,
    families: tuple[tuple[str, ...], ...],
    prefer: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    require_power: bool = True,
) -> dict[str, str]:
    """Match L1, L2, and L3 from the same sensor naming family before falling back.

    Returns a dict with keys 'l1', 'l2', 'l3' for matched phases.
    """
    # 1. Try each prioritized family where all 3 phases exist consistently
    for family_tokens in families:
        matched: dict[str, str] = {}
        for phase in ("l1", "l2", "l3"):
            eid = match_best_entity(
                candidates,
                domain="sensor",
                include_all=(phase,),
                include_any=family_tokens,
                prefer=prefer,
                exclude=exclude,
                device_classes=("power",) if require_power else (),
                require_power=require_power,
            )
            if eid:
                matched[phase] = eid
        if len(matched) == 3:
            return matched

    # 2. Partial fallback across all families if fewer than 3 phases matched in one family
    all_family_tokens = tuple(tok for fam in families for tok in fam)
    fallback: dict[str, str] = {}
    for phase in ("l1", "l2", "l3"):
        eid = match_best_entity(
            candidates,
            domain="sensor",
            include_all=(phase,),
            include_any=all_family_tokens,
            prefer=prefer,
            exclude=exclude,
            device_classes=("power",) if require_power else (),
            require_power=require_power,
        )
        if eid:
            fallback[phase] = eid
    return fallback


def merge_discovered_defaults(
    existing: dict[str, Any],
    discovered: dict[str, Any],
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Merge discovered entities into config without clobbering user selections unless requested."""
    merged = dict(existing)
    for key, value in discovered.items():
        if value in (None, ""):
            continue
        if overwrite or not merged.get(key):
            merged[key] = value
    return merged


def read_str(hass: HomeAssistant, entity_id: str | None, default: str = "") -> str:
    """Read live state string from Home Assistant, returning default if missing/unavailable."""
    if not entity_id:
        return default
    st = hass.states.get(entity_id)
    if st is None or st.state in ("unknown", "unavailable", None):
        return default
    return str(st.state).strip()


def read_float(
    hass: HomeAssistant, entity_id: str | None, default: float | None = None
) -> float | None:
    """Read live numeric state from Home Assistant safely."""
    raw = read_str(hass, entity_id, "")
    if not raw:
        return default
    try:
        return float(raw)
    except (ValueError, TypeError):
        return default


def read_power_kw(
    hass: HomeAssistant,
    entity_id: str | None,
    *,
    default: float = 0.0,
    invert: bool = False,
) -> float:
    """Read a power sensor and normalize to kW with optional sign inversion."""
    if not entity_id:
        return default
    st = hass.states.get(entity_id)
    if st is None or st.state in ("unknown", "unavailable", None, ""):
        return default
    try:
        val = float(st.state)
    except (ValueError, TypeError):
        return default

    unit = str((st.attributes or {}).get("unit_of_measurement") or "").strip().lower()
    if unit == "w":
        val /= 1000.0
    elif unit == "mw":
        val *= 1000.0
    elif unit != "kw" and abs(val) > 100.0:
        # Defensive heuristic when a sensor omits unit_of_measurement and reports Watts
        val /= 1000.0

    return -val if invert else val


def read_energy_kwh(
    hass: HomeAssistant,
    entity_id: str | None,
    *,
    default: float | None = None,
) -> float | None:
    """Read an energy sensor and normalize to kWh."""
    if not entity_id:
        return default
    st = hass.states.get(entity_id)
    if st is None or st.state in ("unknown", "unavailable", None, ""):
        return default
    try:
        val = float(st.state)
    except (ValueError, TypeError):
        return default

    unit = str((st.attributes or {}).get("unit_of_measurement") or "").strip().lower()
    if unit == "wh":
        val /= 1000.0
    elif unit == "mwh":
        val *= 1000.0
    return val
