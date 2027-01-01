"""SolaX Power Modbus inverter adapter for GridIQ (SolaX, Solis, Growatt, Sofar, Qcells)."""

from __future__ import annotations

from dataclasses import replace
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
    CONF_SOLAX_BATTERY_HEATING_ENTITY,
    CONF_SOLAX_CONTROL_METHOD,
    CONF_SOLAX_HEATING_END1_ENTITY,
    CONF_SOLAX_HEATING_START1_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
    CONF_SOLAX_RC_DURATION_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SOLAX_RC_TRIGGER_ENTITY,
    CONF_WORK_MODE_ENTITY,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    INVERTER_BACKEND_GROWATT,
    INVERTER_BACKEND_SOFAR,
    INVERTER_BACKEND_SOLAX_MODBUS,
    INVERTER_BACKEND_SOLIS,
    PHASE_THREE,
    SOLAX_CTRL_AUTO,
    SOLAX_CTRL_MODE1,
    SOLAX_CTRL_SOFAR_PASSIVE,
    SOLAX_CTRL_WORK_MODE,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import (
    read_float,
    collect_platform_candidates,
    match_best_entity,
    match_three_phase_family,
    read_str,
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

_SOLAX_PLATFORMS: tuple[str, ...] = ("solax_modbus",)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "wallbox",
)

# Autorepeat duration (seconds) spans two 5-min GridIQ ticks while failing safe if HA stops.
_MODE1_AUTOREPEAT_SECONDS: float = 600.0

# Canonical keyword matchers against live HA select options across SolaX / Solis / Growatt / Sofar
_MODE1_OPTIONS: dict[str, tuple[str, ...]] = {
    "disabled": ("disabled", "disable"),
    "grid_control": ("enabled grid control", "grid control"),
    "battery_control": ("enabled battery control", "battery control"),
    "no_discharge": ("enabled no discharge", "no discharge"),
    "self_use": ("enabled self use", "self use"),
    "feedin": ("enabled feedin priority", "feedin priority"),
}

_WORK_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": (
        "self use",
        "self-use",
        "self use mode",
        "load first",
        "auto mode",
        "general",
    ),
    "hold": (
        "back up mode",
        "backup mode",
        "backup/reserve",
        "backup",
        "reserve",
        "feedin priority",
        "feed-in priority",
    ),
    "force_charge": (
        "force time use",
        "battery first",
        "timed charge/discharge",
        "force charge",
        "manual",
    ),
    "force_export": (
        "feedin priority",
        "feed-in priority",
        "grid first",
        "force discharge",
        "export first",
    ),
    "passive": (
        "passive mode",
        "passive",
    ),
}


def resolve_select_option(
    hass: HomeAssistant, entity_id: str, candidates: tuple[str, ...]
) -> str | None:
    """Match a desired logical mode against a select entity's live options list."""
    st = hass.states.get(entity_id)
    options = (
        list(st.attributes.get("options") or [])
        if (st is not None and st.attributes)
        else []
    )
    if not options:
        return None

    norm_cands = [str(w).strip().lower() for w in candidates if str(w).strip()]
    # Exact case-insensitive match first
    for want in norm_cands:
        for opt in options:
            if str(opt).strip().lower() == want:
                return str(opt)

    # Substring match fallback (e.g. "Self-Use - No Timed Charge/Discharge")
    for want in norm_cands:
        for opt in options:
            opt_norm = str(opt).strip().lower()
            if want in opt_norm:
                return str(opt)
    return None


def _needs_grid_polarity_invert(entity_id: str | None) -> bool:
    """SolaX measured_power / feedin_power is +export/-import; GridIQ expects +import/-export."""
    if not entity_id:
        return False
    low = entity_id.lower()
    if "measured_power" in low or "feedin" in low or "feed_in" in low:
        return True
    return False


def resolve_effective_charge_kw(intent: InverterIntent) -> float:
    """Resolve positive charge power (kW) for Mode 1 / Passive where 0 W would hold instead of charge."""
    if intent.target_power_kw is not None and intent.target_power_kw > 0.0:
        return abs(float(intent.target_power_kw))
    if intent.max_charge_rate_kw is not None and intent.max_charge_rate_kw > 0.0:
        return abs(float(intent.max_charge_rate_kw))
    return float(DEFAULT_MAX_CHARGE_RATE_KW)


def resolve_effective_export_kw(intent: InverterIntent) -> float:
    """Resolve positive export power (kW) for Mode 1 / Passive."""
    if intent.target_power_kw is not None and intent.target_power_kw > 0.0:
        return abs(float(intent.target_power_kw))
    if intent.max_export_rate_kw is not None and intent.max_export_rate_kw > 0.0:
        return abs(float(intent.max_export_rate_kw))
    return float(DEFAULT_MAX_EXPORT_RATE_KW)


class SolaxModbusInverterAdapter(BaseHAEntityInverterAdapter):
    """Inverter adapter for wills106/homeassistant-solax-modbus (SolaX, Solis, Growatt, Sofar)."""

    adapter_id = INVERTER_BACKEND_SOLAX_MODBUS
    display_name = "SolaX — Local Modbus (Auto-Detected)"
    platforms = _SOLAX_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=True,
        supports_split_grid_sensors=False,
        requires_keepalive_refresh=True,
        min_soc_step_pct=1,
        supports_battery_preheat=False,
    )

    def __init__(self) -> None:
        super().__init__()
        self._orig_heat_state: dict[str, str] = {}

    @staticmethod
    def _solax_family_brand_hint(hass: HomeAssistant, platforms: tuple[str, ...]) -> str:
        """Inspect entity IDs on solax_modbus / solis_modbus to distinguish SolaX, Solis, Growatt & Sofar."""
        cands = collect_platform_candidates(hass, platforms)
        if not cands:
            return ""
        blob = " ".join(str(c.get("blob") or c.get("entity_id") or "").lower() for c in cands)
        if any(c.get("platform") == "solis_modbus" for c in cands) or "solis" in blob:
            return "solis"
        if any(c.get("platform") in ("growatt_local", "growatt_modbus") for c in cands) or "growatt" in blob:
            return "growatt"
        if "sofar" in blob or "passive_desired_grid_power" in blob:
            return "sofar"
        return "solax"

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True for genuine SolaX (or unlabelled solax_modbus) installs; yield to Solis/Growatt/Sofar."""
        if not super().is_available(hass):
            return False
        hint = self._solax_family_brand_hint(hass, self.platforms)
        return hint in ("", "solax")

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Advertise native battery preheating ONLY when a SolaX battery_heating entity is mapped."""
        base = super().effective_capabilities(config)
        has_heat = bool(config.get(CONF_SOLAX_BATTERY_HEATING_ENTITY))
        if has_heat == base.supports_battery_preheat:
            return base
        return InverterCapabilities(
            supports_direct_export_kw=base.supports_direct_export_kw,
            supports_direct_charge_kw=base.supports_direct_charge_kw,
            supports_hold_mode=base.supports_hold_mode,
            supports_min_soc_write=base.supports_min_soc_write,
            supports_island_mode=base.supports_island_mode,
            supports_three_phase=base.supports_three_phase,
            supports_split_grid_sensors=base.supports_split_grid_sensors,
            requires_keepalive_refresh=base.requires_keepalive_refresh,
            grid_setpoint_includes_house_load=base.grid_setpoint_includes_house_load,
            supports_idle_anti_import_buffer=base.supports_idle_anti_import_buffer,
            min_soc_step_pct=base.min_soc_step_pct,
            max_writable_reserve_soc=base.max_writable_reserve_soc,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            supports_battery_temp=base.supports_battery_temp,
            supports_bms_power_limits=base.supports_bms_power_limits,
            supports_battery_preheat=has_heat,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return SolaX Modbus telemetry and control configuration keys."""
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
                CONF_SOLAX_CONTROL_METHOD,
                CONF_SOLAX_RC_MODE_ENTITY,
                CONF_SOLAX_RC_POWER_ENTITY,
                CONF_SOLAX_RC_DURATION_ENTITY,
                CONF_SOLAX_RC_TRIGGER_ENTITY,
                CONF_SOLAX_PASSIVE_GRID_ENTITY,
                CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_SOLAX_BATTERY_HEATING_ENTITY,
                CONF_SOLAX_HEATING_START1_ENTITY,
                CONF_SOLAX_HEATING_END1_ENTITY,
            )
        )
        return tuple(keys)

    def _effective_control_method(self, config: dict[str, Any]) -> str:
        """Resolve active control mechanism: Mode 1 RAM > Sofar Passive > Work Mode."""
        configured = str(config.get(CONF_SOLAX_CONTROL_METHOD) or SOLAX_CTRL_AUTO)
        if configured in (
            SOLAX_CTRL_MODE1,
            SOLAX_CTRL_SOFAR_PASSIVE,
            SOLAX_CTRL_WORK_MODE,
        ):
            return configured

        if (
            config.get(CONF_SOLAX_RC_MODE_ENTITY)
            and config.get(CONF_SOLAX_RC_POWER_ENTITY)
            and config.get(CONF_SOLAX_RC_TRIGGER_ENTITY)
        ):
            return SOLAX_CTRL_MODE1

        if (
            config.get(CONF_SOLAX_PASSIVE_GRID_ENTITY)
            and config.get(CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY)
            and config.get(CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY)
            and config.get(CONF_SOLAX_PASSIVE_UPDATE_ENTITY)
        ):
            return SOLAX_CTRL_SOFAR_PASSIVE

        return SOLAX_CTRL_WORK_MODE

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover solax_modbus telemetry, Mode 1 RAM controls, Sofar Passive, and Work Mode."""
        candidates = collect_platform_candidates(hass, self.platforms)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery SoC (%) and Battery Power (W)
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_capacity",
                "battery_soc",
                "soc",
                "state_of_charge",
            ),
            prefer=("battery_capacity", "battery_soc", "pm_"),
            exclude=(
                "minimum",
                "min_soc",
                "discharge",
                "charge_limit",
                "target",
                "kwh",
                "remaining",
                "voltage",
                "temp",
                *_EV_EXCLUDE,
            ),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_power_charge",
                "battery_power",
                "battery_charge_power",
            ),
            prefer=("battery_power_charge", "pm_battery_power_charge", "battery_power"),
            exclude=(
                "voltage",
                "current",
                "temp",
                "soc",
                "energy",
                "yield",
                "max",
                "min",
                "limit",
                "passive",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            discovered[CONF_INVERT_BATTERY_POWER] = False

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "cell_temp_min",
                "min_cell_temp",
                "minimum_cell_temperature",
                "battery_temperature",
                "bms_temperature",
                "battery_temp",
            ),
            prefer=("cell_temp_min", "min_cell", "battery_temperature", "bms_temperature"),
            exclude=(
                "max_cell",
                "maximum",
                "cell_id",
                "inverter",
                "radiator",
                "ambient",
                "inner",
                *_EV_EXCLUDE,
            ),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_volt_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_voltage", "bms_voltage"),
            prefer=("battery_voltage", "bms_voltage"),
            exclude=("cell", "max", "min", "limit", "charge", "discharge", "pv", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_volt_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_volt_eid

        bms_ccl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "bms_charge_max_current",
                "bms_max_charge_current",
                "battery_charge_max_current",
                "max_charge_current",
            ),
            prefer=("bms_charge_max_current", "bms_max_charge_current"),
            exclude=("discharge", "grid", *_EV_EXCLUDE),
            device_classes=("current", "power"),
        )
        if bms_ccl_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_ccl_eid

        bms_dcl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "bms_discharge_max_current",
                "bms_max_discharge_current",
                "battery_discharge_max_current",
                "max_discharge_current",
            ),
            prefer=("bms_discharge_max_current", "bms_max_discharge_current"),
            exclude=("grid", *_EV_EXCLUDE),
            device_classes=("current", "power"),
        )
        if bms_dcl_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dcl_eid

        # 2. Solar PV Live Power (W) and Daily PV Energy (kWh)
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "pv_power_total",
                "pm_total_pv_power",
                "pv_power",
                "solar_power",
                "total_pv_power",
            ),
            prefer=("pm_total_pv_power", "pv_power_total", "total"),
            exclude=(
                "pv_power_1",
                "pv_power_2",
                "pv_power_3",
                "pv_power_4",
                "voltage",
                "current",
                "energy",
                "yield",
                "today",
                "daily",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "today_s_solar_energy",
                "today_s_yield",
                "solar_energy_today",
                "pv_energy_today",
                "yield_today",
                "daily_solar",
            ),
            prefer=("today_s_solar_energy", "today_s_yield", "today"),
            exclude=(
                "yesterday",
                "month",
                "year",
                "total_solar",
                "lifetime",
                "import",
                "export",
                "power",
                *_EV_EXCLUDE,
            ),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid Power (Single-phase + 3-phase family) with polarity auto-detection
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "measured_power",
                "grid_power",
                "feedin_power",
                "active_grid_power",
            ),
            prefer=("measured_power", "grid_power", "feedin_power"),
            exclude=(
                "l1",
                "l2",
                "l3",
                "r",
                "s",
                "t",
                "energy",
                "import_energy",
                "export_energy",
                "today",
                "total_import",
                "total_export",
                "limit",
                "setpoint",
                "passive",
                "remotecontrol",
                "voltage",
                "current",
                "frequency",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = _needs_grid_polarity_invert(grid_pwr_eid)

        grid_phase_map = match_three_phase_family(
            candidates,
            families=(
                ("measured_power", "feedin_power", "grid_power"),
                ("grid", "meter"),
            ),
            prefer=("measured_power", "grid_power", "power"),
            exclude=(
                "energy",
                "voltage",
                "current",
                "frequency",
                "house_load",
                "consumption",
                "inverter",
                "pv",
                "battery",
                *_EV_EXCLUDE,
            ),
            require_power=True,
        )
        for phase_tok, conf_key in (
            ("l1", CONF_GRID_POWER_L1),
            ("l2", CONF_GRID_POWER_L2),
            ("l3", CONF_GRID_POWER_L3),
        ):
            if grid_phase_map.get(phase_tok):
                discovered[conf_key] = grid_phase_map[phase_tok]
        if grid_phase_map.get("l1") and CONF_INVERT_GRID_POWER not in discovered:
            discovered[CONF_INVERT_GRID_POWER] = _needs_grid_polarity_invert(
                grid_phase_map["l1"]
            )

        # 4. Home Load Power (Single-phase + 3-phase family)
        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "pm_total_house_load",
                "house_load",
                "load_power",
                "consumption_power",
                "ac_load",
            ),
            prefer=("pm_total_house_load", "house_load", "load_power"),
            exclude=(
                "l1",
                "l2",
                "l3",
                "energy",
                "today",
                "daily",
                "backup",
                "eps",
                "grid",
                "pv",
                "battery",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if home_pwr_eid:
            discovered[CONF_HOME_POWER] = home_pwr_eid

        load_phase_map = match_three_phase_family(
            candidates,
            families=(
                ("house_load", "load_power", "consumption"),
                ("pm_activepower", "inverter_power"),
            ),
            prefer=("house_load", "load_power", "power"),
            exclude=(
                "energy",
                "voltage",
                "current",
                "frequency",
                "grid",
                "measured",
                "pv",
                "battery",
                *_EV_EXCLUDE,
            ),
            require_power=True,
        )
        for phase_tok, conf_key in (
            ("l1", CONF_PHASE_L1),
            ("l2", CONF_PHASE_L2),
            ("l3", CONF_PHASE_L3),
        ):
            if load_phase_map.get(phase_tok):
                discovered[conf_key] = load_phase_map[phase_tok]

        # 5A. SolaX Gen4+ Mode 1 Remote Control (autorepeat — strictly exclude _direct)
        rc_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("remotecontrol_power_control", "remote_control_power_control"),
            prefer=("remotecontrol_power_control",),
            exclude=("direct", "mode_8", "mode8", *_EV_EXCLUDE),
        )
        if rc_mode_eid:
            discovered[CONF_SOLAX_RC_MODE_ENTITY] = rc_mode_eid

        rc_power_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("remotecontrol_active_power", "remote_control_active_power"),
            prefer=("remotecontrol_active_power",),
            exclude=("direct", "reactive", "limit", *_EV_EXCLUDE),
        )
        if rc_power_eid:
            discovered[CONF_SOLAX_RC_POWER_ENTITY] = rc_power_eid

        rc_dur_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "remotecontrol_autorepeat_duration",
                "remote_control_autorepeat_duration",
            ),
            prefer=("autorepeat_duration",),
            exclude=("direct", *_EV_EXCLUDE),
        )
        if rc_dur_eid:
            discovered[CONF_SOLAX_RC_DURATION_ENTITY] = rc_dur_eid

        rc_trig_eid = match_best_entity(
            candidates,
            domain="button",
            include_any=("remotecontrol_trigger", "remote_control_trigger"),
            prefer=("remotecontrol_trigger",),
            exclude=("direct", *_EV_EXCLUDE),
        )
        if rc_trig_eid:
            discovered[CONF_SOLAX_RC_TRIGGER_ENTITY] = rc_trig_eid

        # 5B. Sofar HYD Passive Mode entities
        passive_grid_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("passive_desired_grid_power", "desired_grid_power"),
            prefer=("passive_desired_grid_power",),
            exclude=("timeout", *_EV_EXCLUDE),
        )
        if passive_grid_eid:
            discovered[CONF_SOLAX_PASSIVE_GRID_ENTITY] = passive_grid_eid

        passive_max_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("passive_max_battery_power", "passive_maximum_battery_power"),
            prefer=("passive_max",),
            exclude=("timeout", *_EV_EXCLUDE),
        )
        if passive_max_eid:
            discovered[CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY] = passive_max_eid

        passive_min_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("passive_min_battery_power", "passive_minimum_battery_power"),
            prefer=("passive_min",),
            exclude=("timeout", *_EV_EXCLUDE),
        )
        if passive_min_eid:
            discovered[CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY] = passive_min_eid

        passive_btn_eid = match_best_entity(
            candidates,
            domain="button",
            include_any=(
                "passive_update_battery_charge_discharge",
                "passive_update_battery",
            ),
            prefer=("passive_update_battery",),
            exclude=("timeout", *_EV_EXCLUDE),
        )
        if passive_btn_eid:
            discovered[CONF_SOLAX_PASSIVE_UPDATE_ENTITY] = passive_btn_eid

        # 5C. Standard Work Mode, Min SoC, and Charge/Discharge Rate Limits
        work_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=(
                "charger_use_mode",
                "energy_storage_mode",
                "storage_mode_control",
                "energy_storage_control_switch",
                "work_mode",
            ),
            prefer=(
                "charger_use_mode",
                "energy_storage_mode",
                "storage_mode_control",
                "energy_storage_control_switch",
            ),
            exclude=("remotecontrol", "eps", "timeout", "lock", *_EV_EXCLUDE),
        )
        if work_mode_eid:
            discovered[CONF_WORK_MODE_ENTITY] = work_mode_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "selfuse_discharge_min_soc",
                "battery_minimum_capacity",
                "discharge_min_soc",
                "overdischarge_soc",
                "min_soc",
            ),
            prefer=(
                "selfuse_discharge_min_soc",
                "battery_minimum_capacity",
                "overdischarge_soc",
            ),
            exclude=("backup", "eps", "force", "charge", "voltage", *_EV_EXCLUDE),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        chg_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "battery_charge_max_power",
                "max_charge_power",
                "battery_charge_max_current",
                "charge_rate",
            ),
            prefer=("battery_charge_max_power", "battery_charge_max_current"),
            exclude=("passive", "remotecontrol", "grid", *_EV_EXCLUDE),
        )
        if chg_lim_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim_eid

        dis_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "battery_discharge_max_power",
                "max_discharge_power",
                "battery_discharge_max_current",
                "discharge_rate",
            ),
            prefer=("battery_discharge_max_power", "battery_discharge_max_current"),
            exclude=("passive", "remotecontrol", "grid", *_EV_EXCLUDE),
        )
        if dis_lim_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim_eid

        # 5D. Native SolaX T-BAT / T30 Heated Pack Controls (optional — Gen4+ heated batteries only)
        heat_eid = match_best_entity(
            candidates,
            domain=("select", "switch"),
            include_any=("battery_heating",),
            prefer=("battery_heating",),
            exclude=("start", "end", "time", "period", "power", "status", "temp", *_EV_EXCLUDE),
        )
        if heat_eid:
            discovered[CONF_SOLAX_BATTERY_HEATING_ENTITY] = heat_eid

        heat_s1_eid = match_best_entity(
            candidates,
            domain=("time", "select"),
            include_any=(
                "battery_heating_start_time_1",
                "battery_heating_period_1_start",
                "battery_heating_start_1",
                "battery_heating_start1",
            ),
            prefer=("battery_heating_start_time_1", "battery_heating_period_1_start"),
            exclude=("end_time", "end_1", "end1", "time_2", "period_2", "start_2", "start2", *_EV_EXCLUDE),
        )
        if heat_s1_eid:
            discovered[CONF_SOLAX_HEATING_START1_ENTITY] = heat_s1_eid

        heat_e1_eid = match_best_entity(
            candidates,
            domain=("time", "select"),
            include_any=(
                "battery_heating_end_time_1",
                "battery_heating_period_1_end",
                "battery_heating_end_1",
                "battery_heating_end1",
            ),
            prefer=("battery_heating_end_time_1", "battery_heating_period_1_end"),
            exclude=("start_time", "start_1", "start1", "time_2", "period_2", "end_2", "end2", *_EV_EXCLUDE),
        )
        if heat_e1_eid:
            discovered[CONF_SOLAX_HEATING_END1_ENTITY] = heat_e1_eid

        discovered[CONF_SOLAX_CONTROL_METHOD] = SOLAX_CTRL_AUTO
        return discovered

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read normalized SolaX Modbus telemetry with active control mode diagnostics."""
        telemetry = super().read_telemetry(hass, config)
        method = self._effective_control_method(config)
        if method == SOLAX_CTRL_MODE1 and config.get(CONF_SOLAX_RC_MODE_ENTITY):
            rc_state = read_str(hass, config.get(CONF_SOLAX_RC_MODE_ENTITY))
            wm_state = read_str(hass, config.get(CONF_WORK_MODE_ENTITY))
            telemetry.raw_mode = (
                f"RC: {rc_state}"
                if rc_state and rc_state.lower() != "disabled"
                else (wm_state or rc_state)
            )
        else:
            telemetry.raw_mode = read_str(hass, config.get(CONF_WORK_MODE_ENTITY))

        telemetry.grid_connected = "off-grid" not in telemetry.raw_mode.lower()
        return telemetry

    async def _async_press_button(self, hass: HomeAssistant, entity_id: str) -> bool:
        """Press an HA button entity to commit buffered SolaX / Sofar Modbus writes."""
        st = hass.states.get(entity_id)
        if st is not None and str(st.state).strip().lower() == "unavailable":
            _LOGGER.warning("SolaX Modbus button unavailable (%s)", entity_id)
            return False
        try:
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": entity_id},
                blocking=True,
            )
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("SolaX Modbus button press failed (%s): %s", entity_id, err)
            return False

    async def _async_write_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any], soc_pct: float
    ) -> bool:
        """Write Min SoC (%) only when value differs (protects EEPROM on older inverters)."""
        min_soc_eid = config.get(CONF_MIN_SOC_ENTITY)
        if not min_soc_eid:
            return False
        clamped = float(max(1, min(100, int(round(soc_pct)))))
        ok, _ = await self._async_set_number(
            hass, str(min_soc_eid), clamped, step_override=1.0, tolerance=0.5
        )
        return ok

    # ------------------------------------------------------------------
    # Path A: SolaX Gen4+ Mode 1 Remote Control (RAM-only, zero EEPROM wear)
    # ------------------------------------------------------------------
    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any SolaX Mode 1, Sofar Passive, or Work Mode control entity is mapped."""
        return any(
            config.get(k)
            for k in (
                CONF_SOLAX_RC_MODE_ENTITY,
                CONF_SOLAX_PASSIVE_GRID_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            )
        )

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Read back restored SolaX / Solis / Growatt / Sofar entities to confirm match."""
        method = self._effective_control_method(config)
        if method == SOLAX_CTRL_MODE1:
            rc_mode_eid = str(config.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
            if rc_mode_eid:
                if not self._is_entity_available(hass, rc_mode_eid):
                    return False
                dis_opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS["disabled"])
                if dis_opt and str(hass.states.get(rc_mode_eid).state).strip().lower() != dis_opt.strip().lower():
                    return False
        check_intent = (
            replace(intent, restore_charge_limit=None, restore_discharge_limit=None)
            if method in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE)
            else intent
        )
        return super().verify_restored(hass, config, check_intent)

    async def _async_execute_mode1(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        rc_mode_eid = str(config.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        rc_pwr_eid = str(config.get(CONF_SOLAX_RC_POWER_ENTITY) or "")
        rc_dur_eid = str(config.get(CONF_SOLAX_RC_DURATION_ENTITY) or "")
        rc_trig_eid = str(config.get(CONF_SOLAX_RC_TRIGGER_ENTITY) or "")

        if not (rc_mode_eid and rc_pwr_eid and rc_trig_eid):
            return DispatchOutcome(
                applied=False,
                reason_code="solax_mode1_unconfigured",
                decision_summary="SolaX Mode 1 entities missing — map Power Control, Active Power, and Trigger.",
            )

        actions: list[str] = []

        # Map intent -> (logical Mode 1 option, active_power_w)
        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            desired_key = "disabled"
            target_w = 0.0
        elif intent.intent == InverterIntentType.HOLD_BATTERY:
            desired_key = (
                "no_discharge"
                if resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS["no_discharge"])
                else "battery_control"
            )
            target_w = 0.0
        elif intent.intent == InverterIntentType.FORCE_CHARGE:
            desired_key = "battery_control"
            target_w = resolve_effective_charge_kw(intent) * 1000.0
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            desired_key = "grid_control"
            target_w = -resolve_effective_export_kw(intent) * 1000.0
        else:
            desired_key = "disabled"
            target_w = 0.0

        opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS[desired_key])
        if not opt:
            return DispatchOutcome(
                applied=False,
                reason_code="solax_mode1_option_missing",
                decision_summary=f"Option for '{desired_key}' not found on {rc_mode_eid}.",
            )

        ok_mode, _ = await self._async_set_select(hass, rc_mode_eid, opt)
        if ok_mode:
            actions.append(f"rc_mode={opt}")

        if desired_key != "disabled":
            ok_pwr, _ = await self._async_set_number(
                hass, rc_pwr_eid, round(target_w), step_override=10.0, tolerance=25.0
            )
            if ok_pwr:
                actions.append(f"active_power={int(round(target_w))}W")
            if rc_dur_eid:
                ok_dur, _ = await self._async_set_number(
                    hass,
                    rc_dur_eid,
                    _MODE1_AUTOREPEAT_SECONDS,
                    step_override=1.0,
                    tolerance=30.0,
                )
                if ok_dur:
                    actions.append(f"autorepeat={int(_MODE1_AUTOREPEAT_SECONDS)}s")
        else:
            wm_eid = config.get(CONF_WORK_MODE_ENTITY)
            ok_wm = True
            if wm_eid:
                restore_opt = (
                    intent.restore_work_mode
                    if intent.intent == InverterIntentType.SAFE_PARK
                    else resolve_select_option(hass, str(wm_eid), _WORK_MODE_OPTIONS["self_use"])
                )
                if restore_opt:
                    ok_wm, _ = await self._async_set_select(hass, str(wm_eid), restore_opt)

        ok_trig = await self._async_press_button(hass, rc_trig_eid)
        if ok_trig:
            actions.append("triggered")

        ok_soc = True
        if intent.target_soc_pct is not None and config.get(CONF_MIN_SOC_ENTITY):
            ok_soc = await self._async_write_min_soc(hass, config, intent.target_soc_pct)
            if ok_soc:
                actions.append(f"min_soc={int(round(intent.target_soc_pct))}%")

        if intent.intent == InverterIntentType.SAFE_PARK:
            applied = bool(ok_mode and ok_trig and ok_wm and ok_soc)
        else:
            applied = bool(ok_mode and ok_trig and ok_soc)
        return DispatchOutcome(
            applied=applied,
            reason_code=f"solax_mode1_{desired_key}" if applied else "solax_mode1_failed",
            decision_summary=intent.reason or f"SolaX Mode 1 ({', '.join(actions)})",
            details={"control_method": SOLAX_CTRL_MODE1, "actions": actions},
        )

    # ------------------------------------------------------------------
    # Path B: Sofar HYD Passive Mode (Desired Grid + Min/Max Batt + Commit Button)
    # ------------------------------------------------------------------
    async def _async_execute_sofar_passive(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "")
        grid_eid = str(config.get(CONF_SOLAX_PASSIVE_GRID_ENTITY) or "")
        max_b_eid = str(config.get(CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY) or "")
        min_b_eid = str(config.get(CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY) or "")
        btn_eid = str(config.get(CONF_SOLAX_PASSIVE_UPDATE_ENTITY) or "")

        actions: list[str] = []

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if wm_eid or intent.intent == InverterIntentType.SAFE_PARK:
                target_opt = None
                if wm_eid:
                    if intent.intent == InverterIntentType.SAFE_PARK:
                        target_opt = intent.restore_work_mode or None
                    else:
                        target_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS["self_use"])
                ok = True
                if target_opt:
                    ok, _ = await self._async_set_select(hass, wm_eid, target_opt)
                    if ok:
                        actions.append(f"mode={target_opt}")
                ok_soc = True
                if intent.target_soc_pct is not None and config.get(CONF_MIN_SOC_ENTITY):
                    ok_soc = await self._async_write_min_soc(hass, config, intent.target_soc_pct)
                if target_opt or intent.intent == InverterIntentType.SAFE_PARK:
                    ok_all = bool(ok and ok_soc)
                    return DispatchOutcome(
                        applied=ok_all,
                        reason_code="sofar_self_use" if ok else "sofar_mode_failed",
                        decision_summary=intent.reason or f"Sofar Self-Use ({', '.join(actions)})",
                        details={"control_method": SOLAX_CTRL_SOFAR_PASSIVE, "actions": actions},
                    )

        if wm_eid:
            pas_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS["passive"])
            if pas_opt:
                ok_m, _ = await self._async_set_select(hass, wm_eid, pas_opt)
                if ok_m:
                    actions.append(f"mode={pas_opt}")

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            # Prevent battery discharge: Desired Grid 0W, Min Batt 0W, Max Batt +10kW (PV can charge)
            desired_grid_w, min_batt_w, max_batt_w = 0.0, 0.0, 10000.0
        elif intent.intent == InverterIntentType.FORCE_CHARGE:
            pwr_w = resolve_effective_charge_kw(intent) * 1000.0
            desired_grid_w = 0.0
            max_batt_w = max(500.0, pwr_w)
            min_batt_w = max(0.0, max_batt_w - 500.0)
        elif intent.intent == InverterIntentType.FORCE_EXPORT:
            pwr_w = resolve_effective_export_kw(intent) * 1000.0
            desired_grid_w = -max(500.0, pwr_w)
            max_batt_w = 0.0
            min_batt_w = -max(500.0, pwr_w)
        else:
            desired_grid_w, min_batt_w, max_batt_w = 0.0, -10000.0, 10000.0

        ok_g, _ = await self._async_set_number(hass, grid_eid, round(desired_grid_w), tolerance=25.0)
        ok_hi, _ = await self._async_set_number(hass, max_b_eid, round(max_batt_w), tolerance=25.0)
        ok_lo, _ = await self._async_set_number(hass, min_b_eid, round(min_batt_w), tolerance=25.0)
        ok_btn = await self._async_press_button(hass, btn_eid)

        actions.extend(
            (
                f"grid={int(round(desired_grid_w))}W",
                f"batt=[{int(round(min_batt_w))}..{int(round(max_batt_w))}]W",
                "committed" if ok_btn else "commit_failed",
            )
        )
        applied = bool(ok_g and ok_hi and ok_lo and ok_btn)
        return DispatchOutcome(
            applied=applied,
            reason_code="sofar_passive_applied" if applied else "sofar_passive_failed",
            decision_summary=intent.reason or f"Sofar Passive ({', '.join(actions)})",
            details={"control_method": SOLAX_CTRL_SOFAR_PASSIVE, "actions": actions},
        )

    # ------------------------------------------------------------------
    # Path C: Standard Work Mode + Min SoC + Rate Limits (SolaX Gen2/3, Solis, Growatt)
    # ------------------------------------------------------------------
    async def _async_execute_work_mode(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "")
        chg_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "")
        dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "")
        actions: list[str] = []

        intent_map = {
            InverterIntentType.SELF_USE: "self_use",
            InverterIntentType.SAFE_PARK: "self_use",
            InverterIntentType.HOLD_BATTERY: "hold",
            InverterIntentType.FORCE_CHARGE: "force_charge",
            InverterIntentType.FORCE_EXPORT: "force_export",
        }
        mode_key = intent_map.get(intent.intent, "self_use")
        applied = False

        if wm_eid:
            opt = (
                intent.restore_work_mode
                if intent.intent == InverterIntentType.SAFE_PARK
                else resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS[mode_key])
            )
            if opt:
                ok, _ = await self._async_set_select(hass, wm_eid, opt)
                if ok:
                    applied = True
                    actions.append(f"mode={opt}")

        if intent.target_soc_pct is not None and config.get(CONF_MIN_SOC_ENTITY):
            if await self._async_write_min_soc(hass, config, intent.target_soc_pct):
                applied = True
                actions.append(f"min_soc={int(round(intent.target_soc_pct))}%")

        # Restore or apply Charge Power Limit (never write 0 on full-rate charge)
        if chg_eid:
            if (
                intent.intent == InverterIntentType.FORCE_CHARGE
                and intent.target_power_kw is not None
                and intent.target_power_kw > 0.0
            ):
                chg_st = hass.states.get(chg_eid)
                unit = str((chg_st.attributes if chg_st else {}).get("unit_of_measurement", "")).lower()
                if unit == "w":
                    ok_lim, _ = await self._async_set_number(
                        hass, chg_eid, round(abs(intent.target_power_kw) * 1000.0), tolerance=50.0
                    )
                    if ok_lim:
                        applied = True
                        actions.append(f"chg_limit={int(round(abs(intent.target_power_kw) * 1000.0))}W")
                elif unit == "kw":
                    ok_lim, _ = await self._async_set_number(
                        hass, chg_eid, round(abs(intent.target_power_kw), 2), tolerance=0.1
                    )
                    if ok_lim:
                        applied = True
                        actions.append(f"chg_limit={abs(intent.target_power_kw):.1f}kW")
            elif intent.restore_charge_limit is not None:
                ok_r, changed_r = await self._async_restore_raw_limit(
                    hass, chg_eid, intent.restore_charge_limit
                )
                if ok_r:
                    applied = True
                    if changed_r:
                        actions.append(f"chg_limit_restored={intent.restore_charge_limit:g}")

        # Restore or apply Discharge Power Limit (never write 0 on unthrottled export)
        if dis_eid:
            if (
                intent.intent == InverterIntentType.FORCE_EXPORT
                and intent.target_power_kw is not None
                and intent.target_power_kw > 0.0
            ):
                dis_st = hass.states.get(dis_eid)
                unit = str((dis_st.attributes if dis_st else {}).get("unit_of_measurement", "")).lower()
                if unit == "w":
                    ok_lim, _ = await self._async_set_number(
                        hass, dis_eid, round(abs(intent.target_power_kw) * 1000.0), tolerance=50.0
                    )
                    if ok_lim:
                        applied = True
                        actions.append(f"dis_limit={int(round(abs(intent.target_power_kw) * 1000.0))}W")
                elif unit == "kw":
                    ok_lim, _ = await self._async_set_number(
                        hass, dis_eid, round(abs(intent.target_power_kw), 2), tolerance=0.1
                    )
                    if ok_lim:
                        applied = True
                        actions.append(f"dis_limit={abs(intent.target_power_kw):.1f}kW")
            elif intent.restore_discharge_limit is not None:
                ok_r, changed_r = await self._async_restore_raw_limit(
                    hass, dis_eid, intent.restore_discharge_limit
                )
                if ok_r:
                    applied = True
                    if changed_r:
                        actions.append(f"dis_limit_restored={intent.restore_discharge_limit:g}")

        return DispatchOutcome(
            applied=applied,
            reason_code=f"solax_workmode_{mode_key}" if applied else "solax_workmode_failed",
            decision_summary=intent.reason or f"SolaX Work Mode ({', '.join(actions)})",
            details={"control_method": SOLAX_CTRL_WORK_MODE, "actions": actions},
        )


    async def _async_set_heating_window_entity(
        self, hass: HomeAssistant, entity_id: str, target_val: str
    ) -> tuple[bool, bool]:
        """Write a SolaX heating time window entity (supports both HA `time.*` and `select.*`)."""
        dom = entity_id.split(".", 1)[0]
        curr = read_str(hass, entity_id) or ""
        if dom == "select":
            st = hass.states.get(entity_id)
            opts = list((st.attributes or {}).get("options") or []) if st else []
            chosen = target_val
            if opts and target_val not in opts:
                if target_val.startswith("00:00"):
                    chosen = str(opts[0])
                elif target_val.startswith("23:"):
                    chosen = str(opts[-1])
            if curr.strip() == chosen.strip():
                return True, False
            return await self._async_set_select(hass, entity_id, chosen)

        if dom == "time":
            norm_curr = curr.strip()
            if len(norm_curr) == 5:
                norm_curr = f"{norm_curr}:00"
            norm_tgt = target_val if len(target_val) == 8 else f"{target_val}:00"
            if norm_curr == norm_tgt:
                return True, False
            if not hass.services.has_service("time", "set_value"):
                return False, False
            try:
                await hass.services.async_call(
                    "time",
                    "set_value",
                    {"entity_id": entity_id, "time": norm_tgt},
                    blocking=True,
                )
                return True, True
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("SolaX time.set_value(%s -> %s) failed: %s", entity_id, norm_tgt, err)
                return False, False
        return False, False

    async def _async_set_heating_enable_entity(
        self, hass: HomeAssistant, entity_id: str, enable: bool
    ) -> tuple[bool, bool]:
        """Toggle SolaX `battery_heating` entity (supports both `select` Enabled/Disabled & `switch` on/off)."""
        dom = entity_id.split(".", 1)[0]
        if dom == "switch":
            return await self._async_set_switch(hass, entity_id, enable)
        if dom == "select":
            cands = ("enabled", "enable", "on", "active") if enable else ("disabled", "disable", "off", "inactive")
            opt = resolve_select_option(hass, entity_id, cands)
            if not opt:
                opt = "Enabled" if enable else "Disabled"
            return await self._async_set_select(hass, entity_id, opt)
        return False, False

    async def async_set_battery_preheat(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        enable: bool,
        reason: str = "",
    ) -> DispatchOutcome:
        """Enable or disable SolaX native battery pack preheating, managing Period 1 window safely."""
        heat_eid = str(config.get(CONF_SOLAX_BATTERY_HEATING_ENTITY) or "").strip()
        if not heat_eid:
            return DispatchOutcome(
                applied=False,
                reason_code="battery_preheat_unconfigured",
                decision_summary="No SolaX battery_heating entity configured.",
            )

        s1_eid = str(config.get(CONF_SOLAX_HEATING_START1_ENTITY) or "").strip()
        e1_eid = str(config.get(CONF_SOLAX_HEATING_END1_ENTITY) or "").strip()
        actions: list[str] = []

        if enable:
            if heat_eid not in self._orig_heat_state:
                orig_h = read_str(hass, heat_eid)
                if orig_h and orig_h.lower() not in ("unknown", "unavailable"):
                    self._orig_heat_state[heat_eid] = orig_h
            for w_eid, open_val in ((s1_eid, "00:00:00"), (e1_eid, "23:59:00")):
                if not w_eid:
                    continue
                if w_eid not in self._orig_heat_state:
                    orig_w = read_str(hass, w_eid)
                    if orig_w and orig_w.lower() not in ("unknown", "unavailable"):
                        self._orig_heat_state[w_eid] = orig_w
                ok_w, chg_w = await self._async_set_heating_window_entity(hass, w_eid, open_val)
                if ok_w and chg_w:
                    actions.append(f"{w_eid.split('.')[-1]}={open_val[:5]}")

            ok_h, chg_h = await self._async_set_heating_enable_entity(hass, heat_eid, True)
            if ok_h and chg_h:
                actions.append("battery_heating=on")
            return DispatchOutcome(
                applied=ok_h,
                reason_code="solax_preheat_on" if ok_h else "solax_preheat_failed",
                decision_summary=reason or f"SolaX Battery Preheating ON ({', '.join(actions) or 'active'})",
                details={"actions": actions},
            )

        ok_h, chg_h = await self._async_set_heating_enable_entity(hass, heat_eid, False)
        if ok_h and chg_h:
            actions.append("battery_heating=off")
        for w_eid in (s1_eid, e1_eid):
            if w_eid and w_eid in self._orig_heat_state:
                orig_w = self._orig_heat_state.pop(w_eid)
                ok_w, chg_w = await self._async_set_heating_window_entity(hass, w_eid, orig_w)
                if ok_w and chg_w:
                    actions.append(f"restored_{w_eid.split('.')[-1]}={orig_w[:5]}")
        self._orig_heat_state.pop(heat_eid, None)
        return DispatchOutcome(
            applied=ok_h,
            reason_code="solax_preheat_off" if ok_h else "solax_preheat_failed",
            decision_summary=reason or f"SolaX Battery Preheating OFF ({', '.join(actions) or 'idle'})",
            details={"actions": actions},
        )

    async def async_restore_battery_preheat(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        reason: str = "",
    ) -> DispatchOutcome:
        """Restore original SolaX battery heating state & Period 1 window if GridIQ modified them."""
        if not self._orig_heat_state:
            return DispatchOutcome(
                applied=False,
                reason_code="solax_preheat_untouched",
                decision_summary="SolaX battery heating was not modified by GridIQ.",
            )
        heat_eid = str(config.get(CONF_SOLAX_BATTERY_HEATING_ENTITY) or "").strip()
        s1_eid = str(config.get(CONF_SOLAX_HEATING_START1_ENTITY) or "").strip()
        e1_eid = str(config.get(CONF_SOLAX_HEATING_END1_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        if heat_eid and heat_eid in self._orig_heat_state:
            orig_h = self._orig_heat_state[heat_eid]
            orig_is_on = orig_h.strip().lower() in ("on", "enabled", "enable", "true", "1", "active")
            ok_h, chg_h = await self._async_set_heating_enable_entity(hass, heat_eid, orig_is_on)
            any_ok = any_ok or ok_h
            if ok_h:
                self._orig_heat_state.pop(heat_eid, None)
                if chg_h:
                    actions.append(f"restored_heating={orig_h}")

        for w_eid in (s1_eid, e1_eid):
            if w_eid and w_eid in self._orig_heat_state:
                orig_w = self._orig_heat_state[w_eid]
                ok_w, chg_w = await self._async_set_heating_window_entity(hass, w_eid, orig_w)
                any_ok = any_ok or ok_w
                if ok_w:
                    self._orig_heat_state.pop(w_eid, None)
                    if chg_w:
                        actions.append(f"restored_{w_eid.split('.')[-1]}={orig_w[:5]}")
        return DispatchOutcome(
            applied=any_ok,
            reason_code="solax_preheat_restored" if any_ok else "solax_preheat_restore_noop",
            decision_summary=reason or f"Restored SolaX battery heating baseline ({', '.join(actions)})",
            details={"actions": actions},
        )

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute GridIQ InverterIntent via Mode 1 RAM, Sofar Passive, or Work Mode."""
        if intent.intent == InverterIntentType.SAFE_PARK and self._orig_heat_state:
            await self.async_restore_battery_preheat(hass, config, reason=intent.reason)
        method = self._effective_control_method(config)
        if method == SOLAX_CTRL_MODE1:
            return await self._async_execute_mode1(hass, config, intent)
        if method == SOLAX_CTRL_SOFAR_PASSIVE:
            return await self._async_execute_sofar_passive(hass, config, intent)
        return await self._async_execute_work_mode(hass, config, intent)


class SolisModbusInverterAdapter(SolaxModbusInverterAdapter):
    """Zero-touch local Modbus adapter for Solis hybrid inverters (`solis_modbus` & `solax_modbus`)."""

    adapter_id = INVERTER_BACKEND_SOLIS
    display_name = "Solis — Local Modbus (Auto-Detected)"
    platforms: tuple[str, ...] = ("solis_modbus", "solax_modbus")

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect standalone `solis_modbus` or a Solis inverter configured via `solax_modbus`."""
        return self._solax_family_brand_hint(hass, self.platforms) == "solis"

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Solis does not expose SolaX-native battery_heating preheat controls."""
        return BaseHAEntityInverterAdapter.effective_capabilities(self, config)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose clean Solis Work Mode, Min SoC & Rate Limit fields without SolaX/Sofar clutter."""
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
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Solis local Modbus entities (prefers `solis_modbus`, supports `solax_modbus`)."""
        found = super().discover(hass)
        for k in (
            CONF_SOLAX_BATTERY_HEATING_ENTITY,
            CONF_SOLAX_HEATING_START1_ENTITY,
            CONF_SOLAX_HEATING_END1_ENTITY,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
            CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
            CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
            CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
        ):
            found.pop(k, None)
        return found


class GrowattModbusInverterAdapter(SolaxModbusInverterAdapter):
    """Zero-touch local Modbus adapter for Growatt hybrid inverters (`solax_modbus` / local Modbus)."""

    adapter_id = INVERTER_BACKEND_GROWATT
    display_name = "Growatt — Local Modbus (Auto-Detected)"
    platforms: tuple[str, ...] = ("growatt_local", "growatt_modbus", "solax_modbus")

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect local Growatt Modbus integrations or a Growatt inverter configured via `solax_modbus`."""
        return self._solax_family_brand_hint(hass, self.platforms) == "growatt"

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Growatt does not expose SolaX-native battery_heating preheat controls."""
        return BaseHAEntityInverterAdapter.effective_capabilities(self, config)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose clean Growatt Work Mode, Min SoC & Rate Limit fields without SolaX/Sofar clutter."""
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
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Growatt local Modbus entities cleanly."""
        found = super().discover(hass)
        for k in (
            CONF_SOLAX_BATTERY_HEATING_ENTITY,
            CONF_SOLAX_HEATING_START1_ENTITY,
            CONF_SOLAX_HEATING_END1_ENTITY,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
            CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
            CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
            CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
        ):
            found.pop(k, None)
        return found


class SofarModbusInverterAdapter(SolaxModbusInverterAdapter):
    """Zero-touch local Modbus adapter for Sofar HYD inverters (Passive Mode & Work Mode)."""

    adapter_id = INVERTER_BACKEND_SOFAR
    display_name = "Sofar — Local Modbus (Auto-Detected)"
    platforms: tuple[str, ...] = ("solax_modbus",)

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect a Sofar inverter configured via `solax_modbus`."""
        return self._solax_family_brand_hint(hass, self.platforms) == "sofar"

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Sofar does not expose SolaX-native battery_heating preheat controls."""
        return BaseHAEntityInverterAdapter.effective_capabilities(self, config)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose Sofar Passive Mode & Work Mode fields without SolaX Mode 1 / Battery Heating clutter."""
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
                CONF_SOLAX_PASSIVE_GRID_ENTITY,
                CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
                CONF_SOLAX_PASSIVE_UPDATE_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Sofar HYD local Modbus entities."""
        found = super().discover(hass)
        for k in (
            CONF_SOLAX_RC_MODE_ENTITY,
            CONF_SOLAX_RC_POWER_ENTITY,
            CONF_SOLAX_RC_DURATION_ENTITY,
            CONF_SOLAX_RC_TRIGGER_ENTITY,
            CONF_SOLAX_BATTERY_HEATING_ENTITY,
            CONF_SOLAX_HEATING_START1_ENTITY,
            CONF_SOLAX_HEATING_END1_ENTITY,
        ):
            found.pop(k, None)
        return found
