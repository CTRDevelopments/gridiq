"""Multi-inverter adapter layer & zero-touch Victron GX / EVCS / Octopus / Vehicle discovery."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODBUS_HUB,
    CONF_EV_MODBUS_SLAVE_ID,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_SLAVE_ID,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HOME_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
    CONF_INVERTER_BACKEND,
    CONF_MODBUS_HUB,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_VEBUS_SLAVE_ID,
    DEFAULT_EV_MODBUS_HUB,
    DEFAULT_EV_MODBUS_SLAVE,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_OCTOPUS_IOG,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    PHASE_SINGLE,
    PHASE_THREE,
    REG_EVCS_CONTROL_VIA_DISPLAY,
    REG_GRID_SETPOINT,
    REG_MIN_SOC,
    REG_VEBUS_SWITCH,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_OCTOPUS_PLATFORMS: tuple[str, ...] = ("octopus_energy",)
_TESLA_PLATFORMS: tuple[str, ...] = ("tesla_custom", "tesla_fleet", "teslemetry", "tessie")
_PORSCHE_PLATFORMS: tuple[str, ...] = ("porscheconnect", "porsche_connect")

_EVCS_IDENTIFIERS: tuple[str, ...] = (
    "evcharger",
    "ev_charger",
    "evcs",
    "charging_station",
    "charge_station",
    "ev_charging",
    "wallbox",
)

_VEBUS_OPTION_KEYWORDS: dict[int, tuple[str, ...]] = {
    1: ("charger_only", "charger only", "1"),
    2: ("inverter_only", "inverter only", "off_grid", "off-grid", "2"),
    3: ("on", "on_grid", "on-grid", "3"),
    4: ("off", "4"),
}


def has_victron_gx_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active victron_gx (or victron_mqtt) entry."""
    for domain_name in _VICTRON_PLATFORMS:
        if hass.config_entries.async_entries(domain_name):
            return True
    ent_reg = er.async_get(hass)
    return any(
        entry.platform in _VICTRON_PLATFORMS and not entry.disabled
        for entry in ent_reg.entities.values()
    )


def has_octopus_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active octopus_energy integration."""
    for domain_name in _OCTOPUS_PLATFORMS:
        if hass.config_entries.async_entries(domain_name):
            return True
    ent_reg = er.async_get(hass)
    return any(
        entry.platform in _OCTOPUS_PLATFORMS and not entry.disabled
        for entry in ent_reg.entities.values()
    )


def has_victron_evcs(hass: HomeAssistant) -> bool:
    """Return True if a Victron EV Charging Station is present in Victron GX entities."""
    ent_reg = er.async_get(hass)
    for entry in ent_reg.entities.values():
        if entry.platform not in _VICTRON_PLATFORMS or entry.disabled:
            continue
        blob = f"{entry.unique_id or ''} {entry.entity_id} {entry.name or ''} {entry.original_name or ''}".lower()
        if any(tok in blob for tok in _EVCS_IDENTIFIERS):
            return True
    return False


def _has_token(blob: str, token: str) -> bool:
    """Match whole token so short tokens like 'ev' do not match inside 'device'."""
    if "_" in token or " " in token:
        return token in blob
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", blob))


def _collect_platform_candidates(
    hass: HomeAssistant, platforms: tuple[str, ...]
) -> list[dict[str, Any]]:
    """Build normalized entity registry candidate dicts for the given integration platforms."""
    ent_reg = er.async_get(hass)
    candidates: list[dict[str, Any]] = []

    for entry in ent_reg.entities.values():
        if entry.platform not in platforms or entry.disabled:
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
        has_live = bool(
            state_obj is not None
            and state_obj.state not in ("unknown", "unavailable", None, "")
        )
        candidates.append(
            {
                "entity_id": entry.entity_id,
                "domain": entry.domain,
                "device_id": entry.device_id,
                "device_class": dclass,
                "unit": unit,
                "blob": blob,
                "has_live_state": has_live,
                "attributes": attrs,
            }
        )
    return candidates


def _is_power_candidate(item: dict[str, Any]) -> bool:
    """Return True if candidate represents an electrical power sensor (W or kW)."""
    return bool(
        item["device_class"] == "power"
        or item["unit"] in ("w", "kw")
        or _has_token(item["blob"], "power")
    )


def _match_best_entity(
    candidates: list[dict[str, Any]],
    *,
    domain: str | tuple[str, ...],
    include_any: tuple[str, ...],
    include_all: tuple[str, ...] = (),
    prefer: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    device_classes: tuple[str, ...] = (),
    require_power: bool = False,
) -> str | None:
    """Score entity registry candidates and return the highest-scoring entity_id."""
    domains = (domain,) if isinstance(domain, str) else domain
    best_eid: str | None = None
    best_score = 0

    for item in candidates:
        if item["domain"] not in domains:
            continue
        blob = item["blob"]
        if any(_has_token(blob, bad) for bad in exclude):
            continue
        if include_all and not all(_has_token(blob, req) for req in include_all):
            continue
        if include_any and not any(_has_token(blob, inc) for inc in include_any):
            continue
        if require_power and not _is_power_candidate(item):
            continue

        score = 10
        if device_classes and item["device_class"] in device_classes:
            score += 8
        for pref in prefer:
            if _has_token(blob, pref):
                score += 5
        if item["has_live_state"]:
            score += 3

        if score > best_score:
            best_score = score
            best_eid = item["entity_id"]

    return best_eid


def _discover_vebus_mode_select(
    candidates: list[dict[str, Any]], ev_exclude: tuple[str, ...]
) -> str | None:
    """Find Victron VE.Bus Inverter Mode select entity via options or name tokens."""
    best_eid: str | None = None
    best_score = 0
    bad_tokens = (
        "ess_mode",
        "ess mode",
        "dess_mode",
        "dess mode",
        "charge_mode",
        "charger_mode",
        "chargers",
        "solar",
        "mppt",
        "relay",
        "generator",
        "dvcc",
        "bms",
        "display",
        "led",
        "light",
        *ev_exclude,
    )

    for item in candidates:
        if item["domain"] != "select":
            continue
        blob = item["blob"]
        if any(_has_token(blob, bad) for bad in bad_tokens):
            continue

        raw_opts = item["attributes"].get("options") or []
        opts_norm = " ".join(str(o).strip().lower() for o in raw_opts)
        has_vebus_options = (
            ("inverter_only" in opts_norm or "inverter only" in opts_norm)
            and ("charger_only" in opts_norm or "charger only" in opts_norm)
        )
        has_mode_token = any(
            _has_token(blob, tok)
            for tok in (
                "vebus_mode",
                "inverter_mode",
                "switch_position",
                "vebus mode",
                "inverter mode",
                "inverter_switch",
                "mode",
            )
        )
        if not has_vebus_options and not has_mode_token:
            continue

        score = 10
        if has_vebus_options:
            score += 30
        for pref in ("vebus", "inverter", "multiplus", "quattro", "gx_device", "switch_position"):
            if _has_token(blob, pref):
                score += 5
        if item["has_live_state"]:
            score += 3

        if score > best_score:
            best_score = score
            best_eid = item["entity_id"]

    return best_eid


def discover_victron_gx_entities(hass: HomeAssistant) -> dict[str, str]:
    """Scan Home Assistant's Entity Registry for Victron GX telemetry and ESS controls."""
    candidates = _collect_platform_candidates(hass, _VICTRON_PLATFORMS)
    if not candidates:
        return {}

    discovered: dict[str, str] = {}
    ev_exclude = ("ev", "evcs", "evcharger", "ev_charger", "charge_station", "charging_station")

    # 1. Battery State of Charge (%) and Battery DC Power (W/kW)
    soc_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=(
            "battery_soc",
            "system_soc",
            "soc",
            "state_of_charge",
            "state of charge",
            "battery_percentage",
        ),
        prefer=("gx_device", "system_0", "system", "battery"),
        exclude=("minimum", "min_soc", "active_soc", "target", "limit", "cell", *ev_exclude),
        device_classes=("battery",),
    )
    if soc_eid:
        discovered[CONF_BATTERY_SOC] = soc_eid

    batt_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("battery_power", "dc_battery_power", "battery power", "dc power"),
        prefer=("gx_device", "system_0", "system", "battery"),
        exclude=("voltage", "current", "temperature", "soc", "energy", "yield", *ev_exclude),
        device_classes=("power",),
    )
    if batt_pwr_eid:
        discovered[CONF_BATTERY_POWER] = batt_pwr_eid

    # 2. Solar PV Live Power (W/kW) and Daily PV Yield (kWh)
    pv_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("pv_power", "solar_power", "pv power", "solar power", "dc_pv"),
        prefer=("gx_device", "system_0", "system", "total", "dc"),
        exclude=("voltage", "current", "yield", "energy", "daily", "today", "forecast", *ev_exclude),
        device_classes=("power",),
    )
    if pv_pwr_eid:
        discovered[CONF_PV_POWER] = pv_pwr_eid

    pv_daily_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("yield_today", "pv_yield", "solar_yield", "daily_pv", "pv_energy"),
        prefer=("today", "daily", "gx_device", "system_0", "system"),
        exclude=("yesterday", "total", "lifetime", "power", *ev_exclude),
        device_classes=("energy",),
    )
    if pv_daily_eid:
        discovered[CONF_PV_DAILY] = pv_daily_eid

    # 3. Grid Live Power (Total + Per-Phase L1/L2/L3) & Optional Daily Import/Export Meters
    grid_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("grid_power", "grid power", "ac_in_power"),
        prefer=("gx_device", "system_0", "system", "grid", "total"),
        exclude=(
            "setpoint",
            "energy",
            "import",
            "export",
            "forward",
            "reverse",
            "frequency",
            "voltage",
            "current",
            "l1",
            "l2",
            "l3",
            *ev_exclude,
        ),
        device_classes=("power",),
    )
    if grid_pwr_eid:
        discovered[CONF_GRID_POWER] = grid_pwr_eid

    for grid_phase_key, phase_tok in (
        (CONF_GRID_POWER_L1, "l1"),
        (CONF_GRID_POWER_L2, "l2"),
        (CONF_GRID_POWER_L3, "l3"),
    ):
        gp_eid = _match_best_entity(
            candidates,
            domain="sensor",
            include_all=(phase_tok,),
            include_any=("grid", "ac_in", "ac in", "ac_input", "ac input"),
            prefer=("gx_device", "system_0", "system", "grid", "power"),
            exclude=(
                "setpoint",
                "energy",
                "import",
                "export",
                "forward",
                "reverse",
                "frequency",
                "voltage",
                "current",
                "consumption",
                "loads",
                "ac_out",
                "ac out",
                "pv",
                "solar",
                "battery",
                *ev_exclude,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if gp_eid:
            discovered[grid_phase_key] = gp_eid

    grid_imp_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("grid_import", "energy_from_grid", "grid_forward", "from_grid"),
        prefer=("today", "daily", "grid", "system"),
        exclude=("power", "setpoint", "export", "to_grid", *ev_exclude),
        device_classes=("energy",),
    )
    if grid_imp_eid:
        discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_eid

    grid_exp_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("grid_export", "energy_to_grid", "grid_reverse", "to_grid"),
        prefer=("today", "daily", "grid", "system"),
        exclude=("power", "setpoint", "import", "from_grid", *ev_exclude),
        device_classes=("energy",),
    )
    if grid_exp_eid:
        discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_eid

    # 4. Total Home / AC Consumption Power & Per-Phase L1/L2/L3 Loads (AC-Out / Consumption only)
    home_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=(
            "ac_consumption",
            "ac consumption",
            "consumption_power",
            "ac_loads",
            "ac loads",
            "loads_power",
            "home_power",
            "consumption",
        ),
        prefer=("gx_device", "system_0", "system", "total", "ac_consumption"),
        exclude=("energy", "l1", "l2", "l3", "grid", "ac_in", "ac in", "pv", "battery", *ev_exclude),
        device_classes=("power",),
    )
    if home_pwr_eid:
        discovered[CONF_HOME_POWER] = home_pwr_eid

    for phase_key, phase_tok in (
        (CONF_PHASE_L1, "l1"),
        (CONF_PHASE_L2, "l2"),
        (CONF_PHASE_L3, "l3"),
    ):
        p_eid = _match_best_entity(
            candidates,
            domain="sensor",
            include_all=(phase_tok,),
            include_any=(
                "consumption",
                "loads",
                "load",
                "ac_out",
                "ac out",
                "ac_output",
                "ac output",
                "ac",
                "home",
            ),
            prefer=(
                "gx_device",
                "system_0",
                "system",
                "ac_consumption",
                "consumption",
                "ac_loads",
                "loads",
                "ac_out",
            ),
            exclude=(
                "voltage",
                "current",
                "energy",
                "frequency",
                "grid",
                "ac_in",
                "ac in",
                "ac_input",
                "ac input",
                "pv",
                "solar",
                "battery",
                "inverter",
                "genset",
                "generator",
                *ev_exclude,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if p_eid:
            discovered[phase_key] = p_eid

    # 5. Writable Victron GX ESS Controls (Grid Setpoint, ESS Min SoC Limit, VE.Bus Mode)
    setpoint_eid = _match_best_entity(
        candidates,
        domain="number",
        include_any=(
            "grid_setpoint",
            "ac_power_setpoint",
            "ess_grid_setpoint",
            "grid setpoint",
            "ess_setpoint",
        ),
        prefer=("gx_device", "system_0", "system", "settings", "ess"),
        exclude=("battery", "soc", "current", *ev_exclude),
    )
    if setpoint_eid:
        discovered[CONF_GX_GRID_SETPOINT_ENTITY] = setpoint_eid

    min_soc_eid = _match_best_entity(
        candidates,
        domain="number",
        include_any=(
            "ess_min_soc_limit",
            "min_soc_limit",
            "minimum_soc",
            "min_soc",
            "minimum soc",
            "min soc",
        ),
        prefer=("gx_device", "system_0", "system", "settings", "ess", "batterylife"),
        exclude=("active", "generator", *ev_exclude),
    )
    if min_soc_eid:
        discovered[CONF_GX_MIN_SOC_ENTITY] = min_soc_eid

    vebus_mode_eid = _discover_vebus_mode_select(candidates, ev_exclude)
    if vebus_mode_eid:
        discovered[CONF_GX_VEBUS_MODE_ENTITY] = vebus_mode_eid

    return discovered


def discover_victron_evcs_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Scan Victron GX entities for a Victron EV Charging Station (+ Modbus Reg 5050 sensor)."""
    all_victron = _collect_platform_candidates(hass, _VICTRON_PLATFORMS)
    evcs_candidates = [
        c for c in all_victron if any(tok in c["blob"] for tok in _EVCS_IDENTIFIERS)
    ]

    discovered: dict[str, Any] = {}

    if evcs_candidates:
        ev_pwr = _match_best_entity(
            evcs_candidates,
            domain="sensor",
            include_any=(
                "ac_power",
                "charging_power",
                "charge_power",
                "total_power",
                "power",
            ),
            prefer=("total", "ac_power", "charging_power", "evcharger", "ev_charger"),
            exclude=(
                "l1",
                "l2",
                "l3",
                "max",
                "limit",
                "energy",
                "session",
                "voltage",
                "current",
                "setpoint",
            ),
            device_classes=("power",),
        )
        if ev_pwr:
            discovered[CONF_EV_POWER] = ev_pwr

        for phase_key, phase_tok in (
            (CONF_EV_POWER_L1, "l1"),
            (CONF_EV_POWER_L2, "l2"),
            (CONF_EV_POWER_L3, "l3"),
        ):
            p_eid = _match_best_entity(
                evcs_candidates,
                domain="sensor",
                include_any=(
                    f"power_{phase_tok}",
                    f"{phase_tok}_power",
                    f"power {phase_tok}",
                ),
                prefer=("evcharger", "ev_charger", "evcs", "power"),
                exclude=("voltage", "current", "energy", "frequency", "max", "limit"),
                device_classes=("power",),
            )
            if p_eid:
                discovered[phase_key] = p_eid

        if discovered.get(CONF_EV_POWER_L2) or discovered.get(CONF_EV_POWER_L3):
            discovered[CONF_EV_PHASE_MODE] = PHASE_THREE
        elif discovered.get(CONF_EV_POWER) or discovered.get(CONF_EV_POWER_L1):
            discovered[CONF_EV_PHASE_MODE] = PHASE_SINGLE

        status_eid = _match_best_entity(
            evcs_candidates,
            domain="sensor",
            include_any=("status", "charging_status", "charge_status", "state"),
            prefer=("evcharger", "ev_charger", "evcs", "status"),
            exclude=("power", "energy", "current", "voltage", "mode", "display", "auto"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        session_eid = _match_best_entity(
            evcs_candidates,
            domain="sensor",
            include_any=(
                "session_energy",
                "charged_energy",
                "charging_energy",
                "energy_session",
                "session",
                "energy",
            ),
            prefer=("session", "charged", "forward", "evcharger", "ev_charger"),
            exclude=("total", "lifetime", "power", "current", "voltage", "time"),
            device_classes=("energy",),
        )
        if session_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = session_eid

        switch_eid = _match_best_entity(
            evcs_candidates,
            domain="switch",
            include_any=("start_stop", "startstop", "charging", "charge", "enable"),
            prefer=("start", "charging", "evcharger", "ev_charger"),
            exclude=("auto", "display", "screen", "led", "light", "lock", "cp_auto"),
        )
        if switch_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = switch_eid

        current_eid = _match_best_entity(
            evcs_candidates,
            domain="number",
            include_any=(
                "set_current",
                "charge_current",
                "charging_current",
                "max_current",
                "current_limit",
                "current",
            ),
            prefer=("set_current", "charging_current", "charge_current", "evcharger", "ev_charger"),
            exclude=("min", "minimum", "backup", "voltage", "power", "brightness"),
        )
        if current_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = current_eid

        mode_eid = _match_best_entity(
            evcs_candidates,
            domain="select",
            include_any=("charge_mode", "charger_mode", "mode"),
            prefer=("evcharger", "ev_charger", "evcs", "mode"),
            exclude=("vebus", "ess", "display", "led", "light"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

    for st in hass.states.async_all("sensor"):
        eid_low = st.entity_id.lower()
        name_low = str(st.name or "").lower()
        if "control_via_display" in eid_low or "control via display" in name_low:
            discovered[CONF_EV_DISPLAY_CONTROL_SENSOR] = st.entity_id
            break

    return discovered


def discover_iog_smart_charge_switch(hass: HomeAssistant) -> str | None:
    """Return BottlecapDave Octopus Intelligent Smart Charge switch entity_id if present."""
    candidates = _collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    if not candidates:
        return None
    return _match_best_entity(
        candidates,
        domain="switch",
        include_any=("intelligent_smart_charge", "smart_charge"),
        prefer=("intelligent", "octopus"),
        exclude=("bump",),
    )


def discover_octopus_energy_entities(hass: HomeAssistant) -> dict[str, str]:
    """Scan Home Assistant for BottlecapDave octopus_energy whole-house tariff entities."""
    candidates = _collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    discovered: dict[str, str] = {}

    if candidates:
        import_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and not any(_has_token(c["blob"], bad) for bad in ("export", "gas", "standing", "previous", "next"))
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(_has_token(c["blob"], tok) for tok in ("current_rate", "current_day_rates", "agile"))
            )
        ]
        if import_rate_candidates:
            def _rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if _has_token(item["blob"], "current_rate"):
                    score += 8
                if _has_token(item["blob"], "electricity"):
                    score += 5
                if _has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            import_rate_candidates.sort(key=_rate_score, reverse=True)
            discovered[CONF_AGILE_IMPORT_RATES] = import_rate_candidates[0]["entity_id"]

        export_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and _has_token(c["blob"], "export")
            and not any(_has_token(c["blob"], bad) for bad in ("gas", "standing", "previous", "next"))
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(_has_token(c["blob"], tok) for tok in ("current_rate", "current_day_rates", "agile"))
            )
        ]
        if export_rate_candidates:
            def _exp_rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if _has_token(item["blob"], "current_rate"):
                    score += 8
                if _has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            export_rate_candidates.sort(key=_exp_rate_score, reverse=True)
            discovered[CONF_AGILE_EXPORT_RATES] = export_rate_candidates[0]["entity_id"]

        iog_dispatch = _match_best_entity(
            candidates,
            domain="binary_sensor",
            include_any=("intelligent_dispatching", "dispatching"),
            prefer=("intelligent", "octopus"),
            exclude=("off_peak",),
        )
        if iog_dispatch:
            discovered[CONF_INTELLIGENT_DISPATCHING] = iog_dispatch

    for st in hass.states.async_all("calendar"):
        blob = f"{st.entity_id} {st.name or ''}".lower()
        if any(tok in blob for tok in ("free_energy", "free_electricity", "free energy", "free electricity", "octoplus", "octopus")):
            discovered[CONF_FREE_ENERGY_CALENDAR] = st.entity_id
            break

    return discovered


def _device_friendly_name(
    hass: HomeAssistant, device_id: str | None, fallback: str
) -> str:
    """Resolve human-friendly vehicle name from HA Device Registry."""
    if not device_id:
        return fallback
    dev_reg = dr.async_get(hass)
    dev = dev_reg.async_get(device_id)
    if dev is None:
        return fallback
    return str(dev.name_by_user or dev.name or fallback).strip() or fallback


def discover_ev_vehicles(hass: HomeAssistant) -> dict[str, Any]:
    """Scan HA for Tesla (tesla_custom/fleet) and Porsche (porscheconnect) vehicle profiles."""
    profiles: list[dict[str, Any]] = []

    tesla_cands = _collect_platform_candidates(hass, _TESLA_PLATFORMS)
    if tesla_cands:
        plugged = _match_best_entity(
            tesla_cands,
            domain=("binary_sensor", "sensor"),
            include_any=("charger", "plugged_in", "charge_cable", "charging_status"),
            prefer=("charger", "plugged"),
            exclude=("door", "lock", "heater", "flap", "port", "switch"),
        )
        soc = _match_best_entity(
            tesla_cands,
            domain="sensor",
            include_any=("battery", "battery_level", "soc", "state_of_charge"),
            prefer=("battery",),
            exclude=("range", "usable", "heater", "limit", "target", "charging"),
            device_classes=("battery",),
        )
        tracker = _match_best_entity(
            tesla_cands,
            domain="device_tracker",
            include_any=("location", "tracker", "tesla", "model"),
            prefer=("location",),
            exclude=("destination",),
        )
        wake = _match_best_entity(
            tesla_cands,
            domain="button",
            include_any=("wake_up", "wake up", "wake"),
            prefer=("wake_up", "wake"),
            exclude=("software", "update", "sentry", "horn", "flash"),
        )
        refresh = _match_best_entity(
            tesla_cands,
            domain="button",
            include_any=(
                "force_data_update",
                "force data update",
                "force_update",
                "update_data",
                "refresh",
                "poll",
            ),
            prefer=("force_data_update", "force_update", "refresh"),
            exclude=("software", "firmware"),
        )
        if plugged or soc:
            dev_id = next(
                (c["device_id"] for c in tesla_cands if c["entity_id"] in (plugged, soc) and c["device_id"]),
                None,
            )
            profiles.append(
                {
                    "name": _device_friendly_name(hass, dev_id, "Tesla"),
                    "control": (
                        EV_CONTROL_OCTOPUS_IOG
                        if has_octopus_energy_integration(hass)
                        else EV_CONTROL_GRIDIQ
                    ),
                    "plugged": plugged,
                    "soc": soc,
                    "tracker": tracker,
                    "wake": wake,
                    "refresh": refresh,
                    "max_amps": 16,
                }
            )

    porsche_cands = _collect_platform_candidates(hass, _PORSCHE_PLATFORMS)
    if porsche_cands:
        plugged = _match_best_entity(
            porsche_cands,
            domain=("sensor", "binary_sensor"),
            include_any=("charging_status", "plug_state", "plugged_in", "charger"),
            prefer=("charging_status", "plug"),
            exclude=("door", "lock", "flap", "port", "target", "rate", "power"),
        )
        soc = _match_best_entity(
            porsche_cands,
            domain="sensor",
            include_any=("state_of_charge", "battery", "soc"),
            prefer=("state_of_charge", "battery"),
            exclude=("range", "target", "limit", "charging", "status"),
            device_classes=("battery",),
        )
        tracker = _match_best_entity(
            porsche_cands,
            domain="device_tracker",
            include_any=("location", "tracker", "taycan", "porsche"),
            prefer=("location",),
            exclude=("destination",),
        )
        wake = _match_best_entity(
            porsche_cands,
            domain="button",
            include_any=("wake_up", "wake up", "wake"),
            prefer=("wake_up", "wake"),
            exclude=("software", "update", "horn", "flash"),
        )
        refresh = _match_best_entity(
            porsche_cands,
            domain="button",
            include_any=(
                "get_current_vehicle_information",
                "get current vehicle information",
                "force_data_update",
                "force_update",
                "update_data",
                "refresh",
                "poll",
            ),
            prefer=("get_current_vehicle_information", "refresh"),
            exclude=("software", "firmware"),
        )
        if plugged or soc:
            dev_id = next(
                (c["device_id"] for c in porsche_cands if c["entity_id"] in (plugged, soc) and c["device_id"]),
                None,
            )
            profiles.append(
                {
                    "name": _device_friendly_name(hass, dev_id, "Porsche"),
                    "control": EV_CONTROL_GRIDIQ,
                    "plugged": plugged,
                    "soc": soc,
                    "tracker": tracker,
                    "wake": wake,
                    "refresh": refresh,
                    "max_amps": 32,
                }
            )

    discovered: dict[str, Any] = {}
    iog_sw = discover_iog_smart_charge_switch(hass)
    if iog_sw:
        discovered[CONF_INTELLIGENT_SMART_CHARGE_SWITCH] = iog_sw

    slots = (
        (
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
        ),
        (
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
        ),
    )

    for idx, prof in enumerate(profiles[:2]):
        k_name, k_ctrl, k_plug, k_soc, k_trk, k_wake, k_ref, k_amps = slots[idx]
        discovered[k_name] = prof["name"]
        discovered[k_ctrl] = prof["control"]
        discovered[k_amps] = prof["max_amps"]
        if prof["plugged"]:
            discovered[k_plug] = prof["plugged"]
        if prof["soc"]:
            discovered[k_soc] = prof["soc"]
        if prof["tracker"]:
            discovered[k_trk] = prof["tracker"]
        if prof["wake"]:
            discovered[k_wake] = prof["wake"]
        if prof["refresh"]:
            discovered[k_ref] = prof["refresh"]

    return discovered


def get_inverter_backend(coordinator: GridIQCoordinator) -> str:
    """Return active inverter control backend ('victron_gx', 'victron_modbus', or 'generic_manual')."""
    explicit = coordinator.config.get(CONF_INVERTER_BACKEND)
    if explicit in (
        INVERTER_BACKEND_VICTRON_GX,
        INVERTER_BACKEND_MODBUS,
        INVERTER_BACKEND_GENERIC,
    ):
        return str(explicit)

    if any(
        coordinator.get_entity_id(k)
        for k in (
            CONF_GX_GRID_SETPOINT_ENTITY,
            CONF_GX_MIN_SOC_ENTITY,
            CONF_GX_VEBUS_MODE_ENTITY,
        )
    ):
        return INVERTER_BACKEND_VICTRON_GX
    return INVERTER_BACKEND_MODBUS


def _resolve_select_option_for_mode(
    coordinator: GridIQCoordinator, entity_id: str, desired_mode: int
) -> str | None:
    """Match canonical VE.Bus mode (1..4) against the target select entity's options list."""
    state_obj = coordinator.hass.states.get(entity_id)
    keywords = _VEBUS_OPTION_KEYWORDS.get(desired_mode, ())
    if not keywords:
        return None

    options = (state_obj.attributes.get("options") if state_obj else None) or []
    for opt in options:
        opt_norm = str(opt).strip().lower()
        if opt_norm in keywords:
            return str(opt)
    for opt in options:
        opt_norm = str(opt).strip().lower()
        if any(kw in opt_norm for kw in keywords if len(kw) > 2):
            return str(opt)
    return keywords[0]


def read_vebus_mode(coordinator: GridIQCoordinator) -> int | None:
    """Read live VE.Bus inverter switch position (1..4) from Victron GX or Modbus sensor."""
    backend = get_inverter_backend(coordinator)

    if backend == INVERTER_BACKEND_VICTRON_GX:
        mode_eid = coordinator.get_entity_id(CONF_GX_VEBUS_MODE_ENTITY)
        if mode_eid:
            state_obj = coordinator.hass.states.get(mode_eid)
            if state_obj is not None and state_obj.state not in ("unknown", "unavailable", None):
                raw_norm = str(state_obj.state).strip().lower()
                for mode_int, keywords in _VEBUS_OPTION_KEYWORDS.items():
                    if raw_norm in keywords or any(
                        kw in raw_norm for kw in keywords if len(kw) > 2
                    ):
                        return mode_int

    raw_pos = coordinator.get_str(CONF_GRID_SWITCH_POSITION, "")
    try:
        return int(float(raw_pos)) if raw_pos else None
    except ValueError:
        return None


def read_vebus_raw_state(coordinator: GridIQCoordinator) -> str:
    """Return raw diagnostic string for the VE.Bus mode entity or sensor."""
    backend = get_inverter_backend(coordinator)
    if backend == INVERTER_BACKEND_VICTRON_GX:
        mode_eid = coordinator.get_entity_id(CONF_GX_VEBUS_MODE_ENTITY)
        if mode_eid:
            st = coordinator.hass.states.get(mode_eid)
            if st is not None:
                return str(st.state)
    return coordinator.get_str(CONF_GRID_SWITCH_POSITION, "")


async def _write_number_entity(
    coordinator: GridIQCoordinator, entity_id: str, value: float
) -> bool:
    """Write a numeric setpoint to a Home Assistant number entity."""
    if not coordinator.hass.services.has_service("number", "set_value"):
        _LOGGER.debug("number.set_value service unavailable; skipping %s", entity_id)
        return False
    try:
        await coordinator.hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )
        return True
    except Exception as err:
        _LOGGER.error("GridIQ failed setting %s to %s: %s", entity_id, value, err)
        return False


async def _write_modbus_register(
    coordinator: GridIQCoordinator,
    slave: int,
    address: int,
    value: int,
    *,
    hub_override: str | None = None,
) -> bool:
    """Write a single holding register via Home Assistant's modbus service."""
    if not coordinator.hass.services.has_service("modbus", "write_register"):
        _LOGGER.debug("Modbus service unavailable; skipping register %s write", address)
        return False

    hub = hub_override or str(coordinator.config.get(CONF_MODBUS_HUB, "victron"))
    try:
        await coordinator.hass.services.async_call(
            "modbus",
            "write_register",
            {
                "hub": hub,
                "address": int(address),
                "value": int(value),
                "slave": int(slave),
            },
            blocking=True,
        )
        return True
    except Exception as err:
        _LOGGER.error(
            "GridIQ Modbus write failed (hub=%s, slave=%s, reg=%s, val=%s): %s",
            hub,
            slave,
            address,
            value,
            err,
        )
        return False


def read_evcs_display_control(coordinator: GridIQCoordinator) -> bool | None:
    """Read Victron EVCS 'Control via Display' state from Modbus Reg 5050 sensor (1=enabled, 0=locked)."""
    eid = coordinator.get_entity_id(CONF_EV_DISPLAY_CONTROL_SENSOR)
    if not eid:
        return None
    st = coordinator.hass.states.get(eid)
    if st is None or st.state in ("unknown", "unavailable", None, ""):
        return None
    raw = str(st.state).strip().lower()
    if raw in ("on", "true", "enabled"):
        return True
    if raw in ("off", "false", "disabled"):
        return False
    try:
        return int(float(raw)) != 0
    except ValueError:
        return None


async def write_evcs_display_control(
    coordinator: GridIQCoordinator, enabled: bool
) -> bool:
    """Write Victron EVCS Modbus holding register 5050 (1=display enabled, 0=display locked)."""
    hub = str(coordinator.config.get(CONF_EV_MODBUS_HUB) or DEFAULT_EV_MODBUS_HUB).strip()
    if not hub:
        return False
    slave = int(coordinator.config.get(CONF_EV_MODBUS_SLAVE_ID) or DEFAULT_EV_MODBUS_SLAVE)
    return await _write_modbus_register(
        coordinator,
        slave,
        REG_EVCS_CONTROL_VIA_DISPLAY,
        1 if enabled else 0,
        hub_override=hub,
    )


async def write_ess_grid_setpoint(
    coordinator: GridIQCoordinator, target_export_kw: float
) -> bool:
    """Write ESS Grid Setpoint (+import / -export) via active inverter backend."""
    backend = get_inverter_backend(coordinator)
    if backend == INVERTER_BACKEND_GENERIC:
        return True

    target_export_w = max(-32000, min(32000, int(round(target_export_kw * 1000.0))))
    signed_grid_w = 0 - target_export_w

    if backend == INVERTER_BACKEND_VICTRON_GX:
        setpoint_eid = coordinator.get_entity_id(CONF_GX_GRID_SETPOINT_ENTITY)
        if not setpoint_eid:
            _LOGGER.warning("Victron GX Grid Setpoint entity not configured; skipping write")
            return False
        return await _write_number_entity(coordinator, setpoint_eid, float(signed_grid_w))

    gx_slave = int(coordinator.config.get(CONF_GX_SLAVE_ID, 100))
    modbus_export_val = signed_grid_w % 65536
    return await _write_modbus_register(
        coordinator, gx_slave, REG_GRID_SETPOINT, modbus_export_val
    )


async def write_ess_min_soc(
    coordinator: GridIQCoordinator, snapped_soc_pct: int
) -> bool:
    """Write 5%-stepped ESS Minimum SoC (%) via active inverter backend."""
    backend = get_inverter_backend(coordinator)
    if backend == INVERTER_BACKEND_GENERIC:
        return True

    if backend == INVERTER_BACKEND_VICTRON_GX:
        min_soc_eid = coordinator.get_entity_id(CONF_GX_MIN_SOC_ENTITY)
        if not min_soc_eid:
            _LOGGER.warning("Victron GX ESS Min SoC entity not configured; skipping write")
            return False
        return await _write_number_entity(coordinator, min_soc_eid, float(snapped_soc_pct))

    gx_slave = int(coordinator.config.get(CONF_GX_SLAVE_ID, 100))
    modbus_soc_val = int(snapped_soc_pct) * 10
    return await _write_modbus_register(
        coordinator, gx_slave, REG_MIN_SOC, modbus_soc_val
    )


async def write_vebus_mode(
    coordinator: GridIQCoordinator, desired_mode: int
) -> bool:
    """Switch VE.Bus inverter mode (1=Charger, 2=Inverter, 3=On, 4=Off) via active backend."""
    backend = get_inverter_backend(coordinator)
    if backend == INVERTER_BACKEND_GENERIC:
        return True

    if backend == INVERTER_BACKEND_VICTRON_GX:
        mode_eid = coordinator.get_entity_id(CONF_GX_VEBUS_MODE_ENTITY)
        if not mode_eid:
            _LOGGER.warning("Victron GX VE.Bus Mode entity not configured; skipping write")
            return False
        option = _resolve_select_option_for_mode(coordinator, mode_eid, desired_mode)
        if not option or not coordinator.hass.services.has_service("select", "select_option"):
            return False
        try:
            await coordinator.hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_eid, "option": option},
                blocking=True,
            )
            return True
        except Exception as err:
            _LOGGER.error(
                "GridIQ failed setting Victron GX VE.Bus mode %s to '%s': %s",
                mode_eid,
                option,
                err,
            )
            return False

    vebus_slave = int(coordinator.config.get(CONF_VEBUS_SLAVE_ID, 227))
    return await _write_modbus_register(
        coordinator, vebus_slave, REG_VEBUS_SWITCH, desired_mode
    )
