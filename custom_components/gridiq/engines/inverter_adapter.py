"""Multi-inverter adapter layer & Home Assistant Victron GX auto-discovery."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ..const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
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
    CONF_INVERTER_BACKEND,
    CONF_MODBUS_HUB,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_VEBUS_SLAVE_ID,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    REG_GRID_SETPOINT,
    REG_MIN_SOC,
    REG_VEBUS_SWITCH,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")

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


def _has_token(blob: str, token: str) -> bool:
    """Match whole token so short tokens like 'ev' do not match inside 'device'."""
    if "_" in token or " " in token:
        return token in blob
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", blob))


def _match_best_entity(
    candidates: list[dict[str, Any]],
    *,
    domain: str,
    include_any: tuple[str, ...],
    prefer: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    device_classes: tuple[str, ...] = (),
) -> str | None:
    """Score Victron GX entity registry candidates and return the highest-scoring entity_id."""
    best_eid: str | None = None
    best_score = 0

    for item in candidates:
        if item["domain"] != domain:
            continue
        blob = item["blob"]
        if any(_has_token(blob, bad) for bad in exclude):
            continue
        if not any(_has_token(blob, inc) for inc in include_any):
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


def discover_victron_gx_entities(hass: HomeAssistant) -> dict[str, str]:
    """Scan Home Assistant's Entity Registry for Victron GX telemetry and ESS controls."""
    ent_reg = er.async_get(hass)
    candidates: list[dict[str, Any]] = []

    for entry in ent_reg.entities.values():
        if entry.platform not in _VICTRON_PLATFORMS or entry.disabled:
            continue
        state_obj = hass.states.get(entry.entity_id)
        dclass = str(
            entry.device_class
            or entry.original_device_class
            or (state_obj.attributes.get("device_class") if state_obj else "")
            or ""
        ).lower()
        name_part = str(
            entry.name
            or entry.original_name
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
                "device_class": dclass,
                "blob": blob,
                "has_live_state": has_live,
            }
        )

    if not candidates:
        return {}

    discovered: dict[str, str] = {}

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
        exclude=("minimum", "min_soc", "active_soc", "target", "limit", "cell", "ev", "evcs"),
        device_classes=("battery",),
    )
    if soc_eid:
        discovered[CONF_BATTERY_SOC] = soc_eid

    batt_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("battery_power", "dc_battery_power", "battery power", "dc power"),
        prefer=("gx_device", "system_0", "system", "battery"),
        exclude=("voltage", "current", "temperature", "soc", "energy", "yield", "ev", "evcs"),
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
        exclude=("voltage", "current", "yield", "energy", "daily", "today", "forecast"),
        device_classes=("power",),
    )
    if pv_pwr_eid:
        discovered[CONF_PV_POWER] = pv_pwr_eid

    pv_daily_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("yield_today", "pv_yield", "solar_yield", "daily_pv", "pv_energy"),
        prefer=("today", "daily", "gx_device", "system_0", "system"),
        exclude=("yesterday", "total", "lifetime", "power"),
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
            include_any=(
                f"grid_power_{phase_tok}",
                f"grid_{phase_tok}_power",
                f"grid power {phase_tok}",
                f"ac_in_{phase_tok}_power",
            ),
            prefer=("gx_device", "system_0", "system", "grid"),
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
            ),
            device_classes=("power",),
        )
        if gp_eid:
            discovered[grid_phase_key] = gp_eid

    grid_imp_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("grid_import", "energy_from_grid", "grid_forward", "from_grid"),
        prefer=("today", "daily", "grid", "system"),
        exclude=("power", "setpoint", "export", "to_grid"),
        device_classes=("energy",),
    )
    if grid_imp_eid:
        discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_eid

    grid_exp_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=("grid_export", "energy_to_grid", "grid_reverse", "to_grid"),
        prefer=("today", "daily", "grid", "system"),
        exclude=("power", "setpoint", "import", "from_grid"),
        device_classes=("energy",),
    )
    if grid_exp_eid:
        discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_eid

    # 4. Total Home / AC Consumption Power & Per-Phase L1/L2/L3 Loads
    home_pwr_eid = _match_best_entity(
        candidates,
        domain="sensor",
        include_any=(
            "ac_consumption",
            "consumption_power",
            "ac_loads",
            "loads_power",
            "home_power",
            "consumption",
        ),
        prefer=("gx_device", "system_0", "system", "total", "ac_consumption"),
        exclude=("energy", "l1", "l2", "l3", "grid", "pv", "battery", "ev", "evcs"),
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
            include_any=(f"consumption_{phase_tok}", f"loads_{phase_tok}", f"{phase_tok}_power"),
            prefer=("gx_device", "system_0", "system", "consumption", "loads"),
            exclude=("voltage", "current", "energy", "frequency", "grid", "pv"),
            device_classes=("power",),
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
        exclude=("battery", "soc", "current", "ev", "evcs"),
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
        exclude=("active", "ev", "evcs", "generator"),
    )
    if min_soc_eid:
        discovered[CONF_GX_MIN_SOC_ENTITY] = min_soc_eid

    vebus_mode_eid = _match_best_entity(
        candidates,
        domain="select",
        include_any=(
            "vebus_mode",
            "inverter_mode",
            "switch_position",
            "vebus mode",
            "inverter mode",
            "inverter_switch",
        ),
        prefer=("vebus", "inverter", "multiplus", "quattro", "gx_device"),
        exclude=(
            "ess_mode",
            "charger",
            "chargers",
            "charge_mode",
            "ev",
            "evcs",
            "relay",
            "generator",
            "dvcc",
            "bms",
        ),
    )
    if vebus_mode_eid:
        discovered[CONF_GX_VEBUS_MODE_ENTITY] = vebus_mode_eid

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
    coordinator: GridIQCoordinator, slave: int, address: int, value: int
) -> bool:
    """Write a single holding register via Home Assistant's modbus service."""
    if not coordinator.hass.services.has_service("modbus", "write_register"):
        _LOGGER.debug("Modbus service unavailable; skipping register %s write", address)
        return False

    hub = str(coordinator.config.get(CONF_MODBUS_HUB, "victron"))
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
