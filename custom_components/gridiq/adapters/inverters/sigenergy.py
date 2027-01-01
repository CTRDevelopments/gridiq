"""Auto-detected Sigenergy SigenStor adapter (TypQxQ/Sigenergy-Local-Modbus, domain `sigen`)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BMS_CHARGE_LIMIT_ENTITY,
    CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_INVERT_GRID_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    INVERTER_BACKEND_SIGENERGY,
    PHASE_THREE,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
    match_three_phase_family,
    read_float,
    read_power_kw,
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

_SIGEN_PLATFORMS: tuple[str, ...] = ("sigen",)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "ac_charger",
    "dc_charger",
    "evac",
    "evdc",
    "wallbox",
)

# Sigenergy Modbus Protocol V2.9 placeholder 'not set' value (0xFFFFFFFF / 1000 = 4,294,967.295 kW)
_SIGEN_UNSET_SENTINEL_KW = 100000.0
_DAYLIGHT_PV_THRESHOLD_KW = 0.3

# Exact Remote EMS Control Mode option matchers (register 40031, TypQxQ/Sigenergy-Local-Modbus v2.x)
_SIGEN_EMS_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": (
        "maximum self consumption",
        "maximum self-consumption",
        "max self consumption",
        "self consumption",
    ),
    "charge_grid_first": (
        "command charging (grid first)",
        "command charging (consume grid",
        "command charging grid first",
    ),
    "charge_pv_first": (
        "command charging (pv first)",
        "command charging (consume pv",
        "command charging pv first",
    ),
    "discharge_pv_first": (
        "command discharging (pv first)",
        "command discharging (output from pv",
        "command discharging pv first",
    ),
    "discharge_ess_first": (
        "command discharging (ess first)",
        "command discharging (output from ess",
        "command discharging ess first",
    ),
}


def sanitize_sigen_limit_kw(raw_val: float | None) -> float | None:
    """Filter Sigenergy's 0xFFFFFFFF (4,294,967.295 kW) placeholder 'not set' value."""
    if raw_val is None:
        return None
    if raw_val < 0.0 or raw_val >= _SIGEN_UNSET_SENTINEL_KW:
        return None
    return raw_val


def _is_sigen_unset_sentinel(raw_val: float | None) -> bool:
    """Return True when raw_val is Sigenergy's 0xFFFFFFFF placeholder 'not set' value."""
    if raw_val is None:
        return False
    try:
        return float(raw_val) >= _SIGEN_UNSET_SENTINEL_KW
    except (ValueError, TypeError):
        return False


def _resolve_sigen_entity_max_kw(hass: HomeAssistant, entity_id: str) -> float | None:
    """Read a valid, sanitized rated `max` attribute from a Sigenergy limit number entity."""
    st = hass.states.get(entity_id)
    max_attr = (st.attributes if st and st.attributes else {}).get("max")
    if max_attr is None:
        return None
    try:
        max_val = sanitize_sigen_limit_kw(float(max_attr))
        if max_val is not None and max_val > 0.1:
            return max_val
    except (ValueError, TypeError):
        pass
    return None


class SigenergyInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for Sigenergy SigenStor via `TypQxQ/Sigenergy-Local-Modbus` (`sigen`).

    Key hardware safety rules:
    - Turns `switch.sigen_plant_remote_ems_*` ON first and waits for `select.*_remote_ems_control_mode`
      to clear its brief `unavailable` pause before issuing mode writes.
    - Never writes `discharge_cut_off_state_of_charge = 100%` for Hold (`HOLD_BATTERY`), because
      SigenStor firmware treats 100% discharge cutoff in Maximum Self Consumption as a forced
      full-rate grid-charge trigger; instead freezes discharge cleanly via `ess_max_discharging_limit = 0 kW`.
    - Filters Sigenergy's `0xFFFFFFFF` (`4,294,967.295 kW`) placeholder 'not set' value on read & restore.
    - Selects PV-First modes during daylight (`PV >= 0.3 kW`) and Grid-First / ESS-First at night.
    - Works in Read-Only / Shadow Mode even before write access is enabled in `sigen`.
    """

    adapter_id = INVERTER_BACKEND_SIGENERGY
    display_name = "Sigenergy SigenStor — Local Modbus (Auto-Detected)"
    platforms = _SIGEN_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=True,
        supports_split_grid_sensors=False,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
        max_writable_reserve_soc=95,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for Sigenergy SigenStor telemetry & Remote EMS."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_INVERT_BATTERY_POWER,
            CONF_BATTERY_TEMP,
            CONF_BATTERY_VOLTAGE_ENTITY,
            CONF_BMS_CHARGE_LIMIT_ENTITY,
            CONF_BMS_DISCHARGE_LIMIT_ENTITY,
            CONF_PV_POWER,
            CONF_PV_DAILY,
        ]
        if is_three:
            keys.extend(
                (
                    CONF_GRID_POWER_L1,
                    CONF_GRID_POWER_L2,
                    CONF_GRID_POWER_L3,
                    CONF_INVERT_GRID_POWER,
                    CONF_PHASE_L1,
                    CONF_PHASE_L2,
                    CONF_PHASE_L3,
                )
            )
        else:
            keys.extend((CONF_GRID_POWER, CONF_INVERT_GRID_POWER, CONF_HOME_POWER))

        keys.extend(
            (
                CONF_SIGEN_REMOTE_EMS_SWITCH,
                CONF_SIGEN_EMS_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
            )
        )
        return tuple(keys)

    def get_work_mode_entity_id(self, config: dict[str, Any]) -> str | None:
        """Return Sigenergy Remote EMS control mode select entity."""
        val = config.get(CONF_SIGEN_EMS_MODE_ENTITY)
        return str(val) if val else None

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any Sigenergy Remote EMS or limit entity is configured."""
        return any(
            config.get(k)
            for k in (
                CONF_SIGEN_REMOTE_EMS_SWITCH,
                CONF_SIGEN_EMS_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Dynamically advertise writable controls based on configured Sigenergy entities."""
        has_ems = bool(config.get(CONF_SIGEN_EMS_MODE_ENTITY))
        has_chg = bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY))
        has_dis = bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY))
        has_min_soc = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_ems or has_dis,
            supports_direct_charge_kw=has_ems or has_chg,
            supports_hold_mode=has_ems or has_dis,
            supports_min_soc_write=has_min_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=False,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
            supports_bms_power_limits=bool(
                config.get(CONF_BMS_CHARGE_LIMIT_ENTITY)
                or config.get(CONF_BMS_DISCHARGE_LIMIT_ENTITY)
            ),
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Sigenergy SigenStor plant telemetry and Remote EMS controls."""
        candidates = collect_platform_candidates(hass, _SIGEN_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery telemetry (prefer plant-level aggregates over single-inverter entities)
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_state_of_charge", "ess_soc", "battery_soc", "state_of_charge"),
            prefer=("plant", "battery_state_of_charge", "ess_soc"),
            exclude=("backup", "cut_off", "cutoff", "target", "limit", "min", "max", *_EV_EXCLUDE),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_power", "ess_power"),
            prefer=("plant", "battery_power", "ess_power"),
            exclude=("charge_power", "discharge_power", "limit", "max", "rated", "available", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            discovered[CONF_INVERT_BATTERY_POWER] = False

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("ess_min_cell_temperature", "min_cell_temperature", "battery_temperature", "ess_temperature"),
            prefer=("min_cell_temperature", "battery_temperature"),
            exclude=("max", "inverter", "internal", "ambient", *_EV_EXCLUDE),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_v_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_voltage", "ess_voltage"),
            prefer=("plant", "battery_voltage"),
            exclude=("cell", "grid", "pv", "phase", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_v_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v_eid

        bms_ccl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("ess_available_max_charging_power", "max_charging_power", "available_max_charging"),
            prefer=("plant", "available_max_charging_power"),
            exclude=("limit", "setting", *_EV_EXCLUDE),
            device_classes=("power", "current"),
        )
        if bms_ccl_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_ccl_eid

        bms_dcl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("ess_available_max_discharging_power", "max_discharging_power", "available_max_discharging"),
            prefer=("plant", "available_max_discharging_power"),
            exclude=("limit", "setting", *_EV_EXCLUDE),
            device_classes=("power", "current"),
        )
        if bms_dcl_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dcl_eid

        # 2. Solar PV telemetry
        # Prefer combined plant PV (includes any third-party inverter on a meter, e.g.
        # `sensor.sigen_plant_pv_power`) over Sigenergy-only (`sigen_pv_power`) or `third_party_pv_power`.
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("plant_pv_power", "pv_power", "photovoltaic_power"),
            prefer=("plant_pv_power", "plant", "pv_power"),
            exclude=(
                "sigen_pv_power",
                "third_party",
                "pv1",
                "pv2",
                "pv3",
                "pv4",
                "string",
                "daily",
                "total",
                "energy",
                "limit",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        ) or match_best_entity(
            candidates,
            domain="sensor",
            include_any=("plant_pv_power", "pv_power", "photovoltaic_power"),
            prefer=("plant", "pv_power"),
            exclude=("third_party", "pv1", "pv2", "pv3", "pv4", "string", "daily", "total", "energy", "limit", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("daily_pv_energy", "pv_daily_energy", "daily_solar"),
            prefer=("plant_daily_pv_energy", "plant", "daily_pv_energy"),
            exclude=("sigen_pv", "third_party", "total", "lifetime", "accumulated", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        ) or match_best_entity(
            candidates,
            domain="sensor",
            include_any=("daily_pv_energy", "pv_daily_energy", "daily_solar"),
            prefer=("plant", "daily_pv_energy"),
            exclude=("third_party", "total", "lifetime", "accumulated", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid, Home Load & Daily Grid Energy telemetry
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("grid_sensor_active_power", "grid_active_power", "grid_power"),
            prefer=("plant", "grid_sensor_active_power"),
            exclude=(
                "phase",
                "l1",
                "l2",
                "l3",
                "a_active",
                "b_active",
                "c_active",
                "reactive",
                "apparent",
                "import",
                "export",
                "limit",
                "energy",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = False

        grid_3p = match_three_phase_family(
            candidates,
            families=(("grid_sensor", "grid_active_power"),),
            exclude=("reactive", "apparent", "voltage", "current", "limit", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in grid_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_GRID_POWER_L1] = grid_3p["l1"]
            discovered[CONF_GRID_POWER_L2] = grid_3p["l2"]
            discovered[CONF_GRID_POWER_L3] = grid_3p["l3"]
            discovered[CONF_INVERT_GRID_POWER] = False

        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("consumed_power", "general_load_power", "total_load_power", "load_power"),
            prefer=("plant", "consumed_power"),
            exclude=("daily", "total", "energy", "backup", "grid", "pv", "battery", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if home_pwr_eid:
            discovered[CONF_HOME_POWER] = home_pwr_eid

        grid_imp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("daily_grid_import_energy", "daily_import_energy", "grid_import_daily"),
            prefer=("plant", "daily_grid_import_energy"),
            exclude=("total", "lifetime", "export", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_imp_day:
            discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_day

        grid_exp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("daily_grid_export_energy", "daily_export_energy", "grid_export_daily"),
            prefer=("plant", "daily_grid_export_energy"),
            exclude=("total", "lifetime", "import", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_exp_day:
            discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_day

        # 4. Remote EMS Controls (present once write mode is enabled in `sigen`)
        ems_sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=(
                "remote_ems_enable",
                "remote_ems_controled_by_home_assistant",
                "remote_ems_controlled_by_home_assistant",
                "remote_ems",
            ),
            prefer=("plant", "remote_ems_enable", "remote_ems_controled"),
            exclude=("independent", "phase", *_EV_EXCLUDE),
        )
        if ems_sw_eid:
            discovered[CONF_SIGEN_REMOTE_EMS_SWITCH] = ems_sw_eid

        ems_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("remote_ems_control_mode", "ems_control_mode"),
            prefer=("plant", "remote_ems_control_mode"),
            exclude=(*_EV_EXCLUDE,),
        )
        if ems_mode_eid:
            discovered[CONF_SIGEN_EMS_MODE_ENTITY] = ems_mode_eid

        chg_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("ess_max_charging_limit", "max_charging_limit"),
            prefer=("plant", "ess_max_charging_limit"),
            exclude=("grid", "pv", "soc", "cut_off", *_EV_EXCLUDE),
        )
        if chg_lim_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim_eid

        dis_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("ess_max_discharging_limit", "max_discharging_limit"),
            prefer=("plant", "ess_max_discharging_limit"),
            exclude=("grid", "pv", "soc", "cut_off", *_EV_EXCLUDE),
        )
        if dis_lim_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "ess_discharge_cut_off_state_of_charge",
                "discharge_cut_off_soc",
                "ess_backup_state_of_charge",
                "backup_state_of_charge",
            ),
            prefer=("plant", "discharge_cut_off", "backup_state_of_charge"),
            exclude=("ess_charge_cut_off", "plant_charge_cut_off", "grid", *_EV_EXCLUDE),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        chg_cutoff_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("ess_charge_cut_off_state_of_charge", "charge_cut_off_soc"),
            prefer=("plant", "charge_cut_off"),
            exclude=("discharge", *_EV_EXCLUDE),
        )
        if chg_cutoff_eid:
            discovered[CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY] = chg_cutoff_eid

        exp_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("grid_export_limitation", "export_limitation", "max_export_power"),
            prefer=("plant", "grid_export_limitation"),
            exclude=("soc", "cut_off", "ess_max_discharging", *_EV_EXCLUDE),
        )
        if exp_lim_eid:
            discovered[CONF_EXPORT_LIMIT_ENTITY] = exp_lim_eid

        return discovered

    def resolve_ems_option(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        mode_eid: str,
        intent_type: InverterIntentType,
    ) -> str | None:
        """Select daylight-aware Sigenergy Remote EMS Control Mode option."""
        pv_kw = max(0.0, read_power_kw(hass, config.get(CONF_PV_POWER), default=0.0))
        is_daylight = pv_kw >= _DAYLIGHT_PV_THRESHOLD_KW

        if intent_type in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            return resolve_select_option(hass, mode_eid, _SIGEN_EMS_OPTIONS["self_use"])
        if intent_type == InverterIntentType.FORCE_CHARGE:
            primary = "charge_pv_first" if is_daylight else "charge_grid_first"
            fallback = "charge_grid_first" if is_daylight else "charge_pv_first"
            return resolve_select_option(hass, mode_eid, _SIGEN_EMS_OPTIONS[primary]) or resolve_select_option(
                hass, mode_eid, _SIGEN_EMS_OPTIONS[fallback]
            )
        if intent_type == InverterIntentType.FORCE_EXPORT:
            primary = "discharge_pv_first" if is_daylight else "discharge_ess_first"
            fallback = "discharge_ess_first" if is_daylight else "discharge_pv_first"
            return resolve_select_option(hass, mode_eid, _SIGEN_EMS_OPTIONS[primary]) or resolve_select_option(
                hass, mode_eid, _SIGEN_EMS_OPTIONS[fallback]
            )
        return None

    async def _async_ensure_remote_ems_enabled(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        actions: list[str],
    ) -> bool:
        """Turn on Remote EMS switch and wait briefly for mode select to leave unavailable state."""
        sw_eid = str(config.get(CONF_SIGEN_REMOTE_EMS_SWITCH) or "").strip()
        mode_eid = str(config.get(CONF_SIGEN_EMS_MODE_ENTITY) or "").strip()
        if not sw_eid:
            return True

        st = hass.states.get(sw_eid)
        was_on = bool(st is not None and str(st.state).strip().lower() == "on")
        if not was_on:
            ok, changed = await self._async_set_switch(hass, sw_eid, True)
            if not ok:
                return False
            if changed:
                actions.append("remote_ems=on")
            if mode_eid:
                for _ in range(10):
                    mst = hass.states.get(mode_eid)
                    if mst is not None and str(mst.state).strip().lower() not in (
                        "unavailable",
                        "unknown",
                        "none",
                        "",
                    ):
                        break
                    await asyncio.sleep(0.25)
        return True

    def _convert_kw_to_entity_units(
        self, hass: HomeAssistant, entity_id: str, kw_value: float
    ) -> float:
        """Convert kW target to match the Sigenergy number entity's native unit (kW or W)."""
        st = hass.states.get(entity_id)
        unit = str((st.attributes if st and st.attributes else {}).get("unit_of_measurement", "")).strip().lower()
        if unit == "w":
            return round(max(0.0, float(kw_value)) * 1000.0, 1)
        return round(max(0.0, float(kw_value)), 3)

    async def _async_write_sigen_min_soc(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        target_soc: float | None,
        actions: list[str],
        *,
        is_hold: bool = False,
    ) -> bool:
        """Write Min SoC safely — NEVER writing 100% (which forces grid-charge on SigenStor!)."""
        min_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        if not min_eid or target_soc is None:
            return False
        clamped = max(0.0, min(95.0, float(target_soc)))
        if is_hold:
            live_soc = read_float(hass, config.get(CONF_BATTERY_SOC))
            if live_soc is not None:
                clamped = min(clamped, max(1.0, live_soc - 2.0))
        ok, changed = await self._async_set_number(
            hass, min_eid, clamped, step_override=1.0, tolerance=0.5
        )
        if ok and changed:
            actions.append(f"min_soc={int(round(clamped))}%")
        return ok

    @staticmethod
    def has_numeric_export_limit(config: dict[str, Any]) -> str:
        """Return configured numeric grid_export_limitation entity_id, or empty string."""
        eid = str(config.get(CONF_EXPORT_LIMIT_ENTITY) or "").strip()
        if eid and eid.split(".", 1)[0] in ("number", "input_number"):
            return eid
        return ""

    def resolve_restore_limit_value(
        self,
        hass: HomeAssistant,
        lim_eid: str,
        raw_restore: Any,
        *,
        allow_max_lift: bool,
    ) -> float | None:
        """Compute exact value to write when restoring a SigenStor charge/discharge limit entity."""
        if not lim_eid:
            return None
        rest_val = sanitize_sigen_limit_kw(raw_restore)
        if rest_val is not None:
            return float(self._compute_aligned_number_target(hass, lim_eid, rest_val))
        if allow_max_lift or _is_sigen_unset_sentinel(raw_restore):
            curr_lim = sanitize_sigen_limit_kw(read_float(hass, lim_eid))
            max_val = _resolve_sigen_entity_max_kw(hass, lim_eid)
            if curr_lim is not None and max_val is not None and curr_lim < (max_val - 0.05):
                return float(self._compute_aligned_number_target(hass, lim_eid, max_val))
        return None

    def resolve_restore_export_limit_value(
        self,
        hass: HomeAssistant,
        exp_eid: str,
        raw_restore: Any,
        *,
        max_export_rate_kw: float | None,
        allow_max_lift: bool,
    ) -> float | None:
        """Compute exact value to write when restoring `grid_export_limitation`.

        - Finite pre-control baseline (e.g. 10.0 kW): restores that exact DNO limit.
        - Unset 0xFFFFFFFF placeholder (4294967.295) or omitted on SELF_USE: restores to
          `Max Export Rate (DNO / G99)` (clamped to entity max) whenever > 0 kW so a prior
          partial-export target (e.g. 4.6 kW) is never left behind while keeping a safe
          DNO ceiling. Falls back to entity max only when Max Export Rate == 0 kW (preventing
          accidental solar PV curtailment). Leaves entity untouched if it already reads the
          native 0xFFFFFFFF placeholder.
        """
        if not exp_eid:
            return None
        rest_val = sanitize_sigen_limit_kw(raw_restore)
        if rest_val is not None:
            return float(self._compute_aligned_number_target(hass, exp_eid, rest_val))
        if allow_max_lift or _is_sigen_unset_sentinel(raw_restore):
            curr_lim = sanitize_sigen_limit_kw(read_float(hass, exp_eid))
            if curr_lim is None:
                return None
            max_val = _resolve_sigen_entity_max_kw(hass, exp_eid)
            if max_export_rate_kw is not None and float(max_export_rate_kw) > 0.0:
                target_u = self._convert_kw_to_entity_units(hass, exp_eid, float(max_export_rate_kw))
                if max_val is not None:
                    target_u = min(target_u, max_val)
            else:
                target_u = max_val
            if target_u is not None and curr_lim < (target_u - 0.05):
                return float(self._compute_aligned_number_target(hass, exp_eid, target_u))
        return None

    def resolve_force_charge_value(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> float | None:
        """Compute exact value (in entity units) written to ess_max_charging_limit on FORCE_CHARGE."""
        chg_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        if not chg_eid:
            return None
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            target_kw = float(intent.max_charge_rate_kw)
        else:
            ent_max = _resolve_sigen_entity_max_kw(hass, chg_eid)
            target_kw = ent_max if ent_max is not None else 5.0
        val = self._convert_kw_to_entity_units(hass, chg_eid, target_kw)
        return float(self._compute_aligned_number_target(hass, chg_eid, val))

    def resolve_force_export_targets(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> tuple[float | None, float | None]:
        """Compute exact (export_limit_val, discharge_limit_val) in entity units for FORCE_EXPORT."""
        exp_eid = self.has_numeric_export_limit(config)
        dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()

        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
            target_kw = float(intent.max_export_rate_kw)
        else:
            ent_max = _resolve_sigen_entity_max_kw(hass, exp_eid or dis_eid) if (exp_eid or dis_eid) else None
            target_kw = ent_max if ent_max is not None else 5.0

        if exp_eid:
            dno_orig = sanitize_sigen_limit_kw(intent.restore_export_limit)
            if dno_orig is not None and dno_orig > 0.0:
                st_e = hass.states.get(exp_eid)
                u_e = str((st_e.attributes if st_e else {}).get("unit_of_measurement") or "").strip().lower()
                dno_kw = (dno_orig / 1000.0) if u_e == "w" else dno_orig
                target_kw = min(target_kw, dno_kw)
            if intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
                target_kw = min(target_kw, float(intent.max_export_rate_kw))
            exp_val = float(
                self._compute_aligned_number_target(
                    hass, exp_eid, self._convert_kw_to_entity_units(hass, exp_eid, target_kw)
                )
            )
            dis_lift = self.resolve_restore_limit_value(
                hass, dis_eid, intent.restore_discharge_limit, allow_max_lift=True
            )
            return exp_val, dis_lift

        gross_dis_kw = target_kw
        has_load_sensor = bool(
            config.get(CONF_HOME_POWER)
            or config.get(CONF_PHASE_L1)
            or config.get(CONF_PHASE_L2)
            or config.get(CONF_PHASE_L3)
        )
        if has_load_sensor:
            tel = self.read_telemetry(hass, config)
            net_house_kw = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
            gross_dis_kw = round((target_kw + net_house_kw) / 0.95, 3)

        if not dis_eid:
            return None, None
        dis_val = float(
            self._compute_aligned_number_target(
                hass, dis_eid, self._convert_kw_to_entity_units(hass, dis_eid, gross_dis_kw)
            )
        )
        return None, dis_val

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute abstract GridIQ intent via Sigenergy Local Modbus Remote EMS."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the Sigenergy adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — Sigenergy integration is in Read-Only mode "
                    "or no Remote EMS control entities are configured."
                ),
            )

        mode_eid = str(config.get(CONF_SIGEN_EMS_MODE_ENTITY) or "").strip()
        chg_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        exp_eid = self.has_numeric_export_limit(config)
        chg_soc_eid = str(config.get(CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        async def _restore_export_limit_if_needed(allow_max_lift: bool) -> None:
            nonlocal any_ok
            if not exp_eid or intent.pv_curtailment_active:
                return
            rest_exp = self.resolve_restore_export_limit_value(
                hass,
                exp_eid,
                intent.restore_export_limit,
                max_export_rate_kw=intent.max_export_rate_kw,
                allow_max_lift=allow_max_lift,
            )
            if rest_exp is not None:
                ok_e, chg_e = await self._async_set_number(hass, exp_eid, rest_exp, tolerance=0.05)
                if ok_e and chg_e:
                    actions.append(f"exp_lim={rest_exp:.2f}")
                any_ok = any_ok or ok_e

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if intent.intent == InverterIntentType.SELF_USE:
                await self._async_ensure_remote_ems_enabled(hass, config, actions)
            if mode_eid and (intent.intent != InverterIntentType.SAFE_PARK or intent.restore_work_mode):
                opt = (
                    intent.restore_work_mode
                    if intent.intent == InverterIntentType.SAFE_PARK
                    else self.resolve_ems_option(hass, config, mode_eid, intent.intent)
                )
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"ems_mode={opt}")
                        any_ok = True
            allow_lift = intent.intent == InverterIntentType.SELF_USE
            for lim_eid, raw_restore, act_prefix in (
                (chg_eid, intent.restore_charge_limit, "chg_lim"),
                (dis_eid, intent.restore_discharge_limit, "dis_lim"),
            ):
                rest_val = self.resolve_restore_limit_value(
                    hass, lim_eid, raw_restore, allow_max_lift=allow_lift
                )
                if rest_val is not None:
                    ok, changed = await self._async_set_number(
                        hass, lim_eid, rest_val, tolerance=0.05
                    )
                    if ok and changed:
                        actions.append(f"{act_prefix}={rest_val:.2f}")
                    any_ok = any_ok or ok
            await _restore_export_limit_if_needed(allow_max_lift=allow_lift)
            any_ok = (
                await self._async_write_sigen_min_soc(
                    hass, config, intent.target_soc_pct, actions, is_hold=False
                )
                or any_ok
            )
            return DispatchOutcome(
                applied=any_ok,
                reason_code="sigen_self_use" if any_ok else "sigen_write_failed",
                decision_summary=intent.reason or f"Sigenergy Self-Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        if not await self._async_ensure_remote_ems_enabled(hass, config, actions):
            return DispatchOutcome(
                applied=False,
                reason_code="sigen_remote_ems_failed",
                decision_summary="Failed to enable Sigenergy Remote EMS switch.",
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if mode_eid:
                opt = self.resolve_ems_option(hass, config, mode_eid, InverterIntentType.HOLD_BATTERY)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"ems_mode={opt}")
                        any_ok = True
            if dis_eid:
                ok, _ = await self._async_set_number(hass, dis_eid, 0.0, tolerance=0.05)
                if ok:
                    actions.append("dis_lim=0.0")
                    any_ok = True
            await _restore_export_limit_if_needed(allow_max_lift=True)
            any_ok = (
                await self._async_write_sigen_min_soc(
                    hass, config, intent.target_soc_pct, actions, is_hold=True
                )
                or any_ok
            )
            return DispatchOutcome(
                applied=any_ok,
                reason_code="sigen_hold" if any_ok else "sigen_write_failed",
                decision_summary=intent.reason or f"Sigenergy Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            if chg_soc_eid and intent.target_soc_pct is not None:
                c_soc = max(20.0, min(100.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, chg_soc_eid, c_soc, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"chg_cutoff={int(round(c_soc))}%")
                any_ok = any_ok or ok
            chg_val = self.resolve_force_charge_value(hass, config, intent)
            if chg_eid and chg_val is not None:
                ok, _ = await self._async_set_number(hass, chg_eid, chg_val, tolerance=0.05)
                if ok:
                    actions.append(f"chg_lim={chg_val}")
                    any_ok = True
            await _restore_export_limit_if_needed(allow_max_lift=True)
            if mode_eid:
                opt = self.resolve_ems_option(hass, config, mode_eid, InverterIntentType.FORCE_CHARGE)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"ems_mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="sigen_charge" if any_ok else "sigen_write_failed",
                decision_summary=intent.reason or f"Sigenergy Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            exp_val, dis_val = self.resolve_force_export_targets(hass, config, intent)
            any_ok = (
                await self._async_write_sigen_min_soc(
                    hass, config, intent.target_soc_pct, actions, is_hold=False
                )
                or any_ok
            )
            if dis_eid and dis_val is not None:
                ok, _ = await self._async_set_number(hass, dis_eid, dis_val, tolerance=0.05)
                if ok:
                    actions.append(f"dis_lim={dis_val}")
                    any_ok = True
            if exp_eid and exp_val is not None:
                ok, _ = await self._async_set_number(hass, exp_eid, exp_val, tolerance=0.05)
                if ok:
                    actions.append(f"exp_lim={exp_val}")
                    any_ok = True
            if mode_eid:
                opt = self.resolve_ems_option(hass, config, mode_eid, InverterIntentType.FORCE_EXPORT)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"ems_mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="sigen_export" if any_ok else "sigen_write_failed",
                decision_summary=intent.reason or f"Sigenergy Export ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled Sigenergy intent: {intent.intent}",
        )
