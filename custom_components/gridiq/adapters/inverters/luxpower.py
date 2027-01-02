"""Zero-touch LuxPower Local Modbus TCP adapter (ant0nkr, LuxPython_DEV, LuxPower-Advanced & EG4 Local)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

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
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_INVERT_GRID_POWER,
    CONF_LUX_AC_CHARGE_END1,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_START1,
    CONF_LUX_BATTERY_CHARGE_POWER,
    CONF_LUX_BATTERY_DISCHARGE_POWER,
    CONF_LUX_DISCHARGE_END1,
    CONF_LUX_DISCHARGE_START1,
    CONF_LUX_RATED_POWER_KW,
    CONF_MIN_SOC_ENTITY,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    DEFAULT_LUX_RATED_POWER_KW,
    INVERTER_BACKEND_LUXPOWER,
    PHASE_THREE,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
    match_three_phase_family,
    read_float,
    read_power_kw,
    read_str,
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

# Unified local-only LuxPower / EG4 Modbus TCP integrations (port 8000 / local RS485 — no cloud required)
_LUXPOWER_LOCAL_PLATFORMS: tuple[str, ...] = (
    "luxpower",
    "luxpower_modbus",
    "luxpower_sna",
    "eg4_web_monitor",
)
_EV_EXCLUDE: tuple[str, ...] = ("ev", "evcs", "evcharger", "wallbox")
_NOMINAL_48V_BATTERY_V = 51.2
_SLOT_OPEN_START = "00:00:00"
_SLOT_OPEN_END = "23:59:00"


def _normalize_hhmmss(raw: str | None) -> str | None:
    """Normalize HA time state strings ('00:00', '00:00:00', '23:59') to HH:MM:SS."""
    if not raw:
        return None
    s = str(raw).strip()
    if s.lower() in ("unknown", "unavailable", "none", ""):
        return None
    parts = s.split(":")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}:00"
    if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}:{int(parts[2]):02d}"
    return None


class LuxPowerInverterAdapter(BaseHAEntityInverterAdapter):
    """Zero-touch local Modbus TCP adapter for LuxPower (LXP / ACS / SNA / 12K / EG4) inverters.

    Key hardware safety invariants:
    - Auto-discovers entities across `ant0nkr/luxpower-ha-integration`, `LuxPython_DEV` /
      `LuxPower-Advanced`, `luxpower_sna`, and local `eg4_web_monitor` as a single clean option.
    - Supports both signed and split unsigned Grid & Battery power sensors with zero template YAML.
    - Strictly prioritizes BMS Min Cell Temperature (reg 104) to avoid the constant 2 °C dummy
      external temperature probe reading on unwired inverters.
    - Excludes `quick_charge` and `half_hour` switches when discovering the AC Charge Enable switch.
    - Opens Slot 1 (`00:00:00`–`23:59:00`) automatically before enabling AC Charge or Forced Discharge
      (only writing if not already open, protecting EEPROM) and restores the user's original Slot 1
      time windows cleanly on `SAFE_PARK`.
    - Handles `kW`, `W`, `%` (of rated power), and `A` (DC amps via live pack voltage) limits
      automatically with flash-saving write deadbands.
    - Implements PV-safe `HOLD_BATTERY` by turning AC Charge & Forced Discharge OFF and zeroing
      the discharge power/current limit (restoring rated discharge power when returning to `SELF_USE`).
    """

    adapter_id = INVERTER_BACKEND_LUXPOWER
    display_name = "LuxPower — Local Modbus TCP (Auto-Detected, No Cloud)"
    platforms = _LUXPOWER_LOCAL_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=True,
        supports_split_grid_sensors=True,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
        max_writable_reserve_soc=95,
    )

    def __init__(self) -> None:
        super().__init__()
        self._original_slot_times: dict[str, str] = {}

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for LuxPower telemetry, switches, limits & Slot 1 windows."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_LUX_BATTERY_CHARGE_POWER,
            CONF_LUX_BATTERY_DISCHARGE_POWER,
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
            keys.extend(
                (
                    CONF_GRID_POWER,
                    CONF_GRID_IMPORT_POWER,
                    CONF_GRID_EXPORT_POWER,
                    CONF_INVERT_GRID_POWER,
                    CONF_HOME_POWER,
                )
            )

        keys.extend(
            (
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_LUX_AC_CHARGE_SOC_ENTITY,
                CONF_LUX_AC_CHARGE_START1,
                CONF_LUX_AC_CHARGE_END1,
                CONF_LUX_DISCHARGE_START1,
                CONF_LUX_DISCHARGE_END1,
                CONF_LUX_RATED_POWER_KW,
            )
        )
        return tuple(keys)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any LuxPower switch or writable limit entity is configured."""
        return any(
            config.get(k)
            for k in (
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Dynamically advertise writable controls (gracefully read-only in ant0nkr Read-Only Mode)."""
        has_chg = bool(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY))
        has_exp = bool(config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY))
        has_dis_lim = bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY))
        has_min_soc = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_exp,
            supports_direct_charge_kw=has_chg,
            supports_hold_mode=has_dis_lim or has_chg or has_exp,
            supports_min_soc_write=has_min_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=True,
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

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read normalized telemetry, seamlessly supporting split Battery Charge/Discharge & Grid Import/Export."""
        tel = super().read_telemetry(hass, config)

        # If signed CONF_BATTERY_POWER is absent, derive +charging / -discharging from split unsigned sensors
        if not config.get(CONF_BATTERY_POWER):
            chg_eid = config.get(CONF_LUX_BATTERY_CHARGE_POWER)
            dis_eid = config.get(CONF_LUX_BATTERY_DISCHARGE_POWER)
            if chg_eid or dis_eid:
                chg_kw = max(0.0, read_power_kw(hass, str(chg_eid), default=0.0)) if chg_eid else 0.0
                dis_kw = max(0.0, read_power_kw(hass, str(dis_eid), default=0.0)) if dis_eid else 0.0
                tel.battery_power_kw = round(chg_kw - dis_kw, 3)
                if tel.home_power_derived or not config.get(CONF_HOME_POWER):
                    tel.home_power_kw = round(
                        max(0.0, tel.pv_power_kw + tel.grid_power_kw - tel.battery_power_kw), 3
                    )
                    tel.home_power_derived = True

        return tel

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover LuxPower Local Modbus telemetry, switches, limits & Slot 1 time windows."""
        candidates = collect_platform_candidates(hass, _LUXPOWER_LOCAL_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery telemetry
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_soc", "battery_state_of_charge", "state_of_charge", "lux_battery"),
            prefer=("battery_soc", "battery_state_of_charge"),
            exclude=("cut_off", "cutoff", "eod", "limit", "end", "backup", "voltage", "current", "power", "temp", "energy", "charge", "discharge", *_EV_EXCLUDE),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_flow", "battery_power"),
            prefer=("battery_flow", "battery_power"),
            exclude=("charge", "discharge", "limit", "max", "rated", "available", "daily", "total", "energy", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            discovered[CONF_INVERT_BATTERY_POWER] = False

        # Split unsigned battery charge / discharge power sensors (common in LuxPython_DEV & ant0nkr)
        batt_chg_pwr = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_charge_power", "battery_charging_power", "lux_battery_charge"),
            prefer=("battery_charge_power", "battery_charging_power"),
            exclude=("limit", "max", "rate", "daily", "today", "total", "energy", "ac_charge", "soc", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_chg_pwr:
            discovered[CONF_LUX_BATTERY_CHARGE_POWER] = batt_chg_pwr

        batt_dis_pwr = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_discharge_power", "battery_discharging_power", "lux_battery_discharge"),
            prefer=("battery_discharge_power", "battery_discharging_power"),
            exclude=("limit", "max", "rate", "daily", "today", "total", "energy", "forced", "soc", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_dis_pwr:
            discovered[CONF_LUX_BATTERY_DISCHARGE_POWER] = batt_dis_pwr

        # Strictly prefer BMS Min Cell Temp (avoids 2°C dummy external probe bug on unwired LuxPower inverters!)
        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("bms_min_cell_temp", "min_cell_temperature", "min_cell_temp", "battery_temp"),
            prefer=("bms_min_cell_temp", "min_cell_temperature", "min_cell_temp"),
            exclude=("max_cell", "inverter", "radiator", "internal", "ambient", *_EV_EXCLUDE),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_v_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_voltage", "lux_battery_voltage"),
            prefer=("battery_voltage",),
            exclude=("cell", "grid", "pv", "eps", "ac", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_v_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v_eid

        bms_ccl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("bms_charge_current_limit", "max_charge_current_limit", "bms_max_charge_current"),
            prefer=("bms_charge_current_limit", "bms_max_charge_current"),
            exclude=("discharge", *_EV_EXCLUDE),
            device_classes=("current", "power"),
        )
        if bms_ccl_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_ccl_eid

        bms_dcl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("bms_discharge_current_limit", "max_discharge_current_limit", "bms_max_discharge_current"),
            prefer=("bms_discharge_current_limit", "bms_max_discharge_current"),
            exclude=(*_EV_EXCLUDE,),
            device_classes=("current", "power"),
        )
        if bms_dcl_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dcl_eid

        # 2. Solar PV telemetry
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("pv_power", "solar_output", "solar_power", "pv_total_power"),
            prefer=("solar_output", "pv_power", "pv_total_power"),
            exclude=("pv1", "pv2", "pv3", "pv4", "pv_1", "pv_2", "pv_3", "string", "daily", "today", "total_energy", "energy", "voltage", "current", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("solar_output_daily", "pv_energy_today", "daily_pv_energy", "pv_daily"),
            prefer=("solar_output_daily", "pv_energy_today", "daily_pv_energy"),
            exclude=("pv1", "pv2", "pv3", "pv_1", "pv_2", "lifetime", "total", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid Power (signed OR split import/export), Home Consumption & Daily Grid Energy
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("grid_flow", "grid_power", "net_grid_power"),
            prefer=("grid_flow", "grid_power"),
            exclude=("import", "export", "from_grid", "to_grid", "daily", "today", "total", "energy", "limit", "voltage", "frequency", "l1", "l2", "l3", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = False

        grid_imp_pwr = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_from_grid", "grid_import_power", "import_from_grid"),
            prefer=("power_from_grid", "grid_import_power"),
            exclude=("daily", "today", "total", "energy", "export", "to_grid", "limit", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if grid_imp_pwr:
            discovered[CONF_GRID_IMPORT_POWER] = grid_imp_pwr

        grid_exp_pwr = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_to_grid", "grid_export_power", "export_to_grid"),
            prefer=("power_to_grid", "grid_export_power"),
            exclude=("daily", "today", "total", "energy", "import", "from_grid", "limit", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if grid_exp_pwr:
            discovered[CONF_GRID_EXPORT_POWER] = grid_exp_pwr

        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("home_consumption", "consumption_power", "load_power", "power_to_home"),
            prefer=("home_consumption", "consumption_power", "power_to_home"),
            exclude=("daily", "today", "total", "energy", "eps", "backup", "grid", "pv", "battery", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if home_pwr_eid:
            discovered[CONF_HOME_POWER] = home_pwr_eid

        grid_imp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_from_grid_daily", "grid_import_today", "daily_grid_import", "energy_imported_today"),
            prefer=("power_from_grid_daily", "grid_import_today", "daily_grid_import"),
            exclude=("lifetime", "total", "export", "to_grid", "power_w", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_imp_day:
            discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_day

        grid_exp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_to_grid_daily", "grid_export_today", "daily_grid_export", "energy_exported_today"),
            prefer=("power_to_grid_daily", "grid_export_today", "daily_grid_export"),
            exclude=("lifetime", "total", "import", "from_grid", "power_w", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_exp_day:
            discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_day

        # Optional 3-phase grid sensors
        grid_3p = match_three_phase_family(
            candidates,
            families=(("grid_power", "grid_active_power"),),
            exclude=("voltage", "current", "reactive", "apparent", "limit", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in grid_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_GRID_POWER_L1] = grid_3p["l1"]
            discovered[CONF_GRID_POWER_L2] = grid_3p["l2"]
            discovered[CONF_GRID_POWER_L3] = grid_3p["l3"]

        # 4. Writable Control Switches (strictly exclude quick_charge & half_hour temporary switches!)
        ac_chg_sw = match_best_entity(
            candidates,
            domain="switch",
            include_any=("ac_charge_enable", "ac_charging", "ac_charge"),
            prefer=("ac_charge_enable", "ac_charging", "ac_charge"),
            exclude=("quick_charge", "quick", "half_hour", "charge_first", "pv", "eps", "forced_discharge", *_EV_EXCLUDE),
        )
        if ac_chg_sw:
            discovered[CONF_FORCE_CHARGE_SWITCH_ENTITY] = ac_chg_sw

        force_dis_sw = match_best_entity(
            candidates,
            domain="switch",
            include_any=("forced_discharge_enable", "force_discharge_enable", "forced_discharge", "force_discharge"),
            prefer=("forced_discharge_enable", "forced_discharge"),
            exclude=("ac_charge", "quick_charge", "charge_first", "eps", "grid_peak", *_EV_EXCLUDE),
        )
        if force_dis_sw:
            discovered[CONF_FORCE_DISCHARGE_SWITCH_ENTITY] = force_dis_sw

        # 5. Writable Charge / Discharge Power Limits (prefer ant0nkr native kW entities over %/A)
        chg_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "ac_charge_power_kw",
                "ac_charge_power_rate",
                "ac_charge_power",
                "charge_power_rate",
                "battery_charge_current",
            ),
            prefer=("ac_charge_power_kw", "ac_charge_power", "ac_charge_power_rate"),
            exclude=("discharge", "soc", "voltage", "start", "end", "time", "pv", *_EV_EXCLUDE),
        )
        if chg_lim_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim_eid
            st = hass.states.get(chg_lim_eid)
            if st and st.attributes:
                u = str(st.attributes.get("unit_of_measurement", "")).strip().lower()
                mx = st.attributes.get("max")
                if u == "kw" and mx is not None:
                    try:
                        mx_f = float(mx)
                        if 1.0 <= mx_f <= 50.0:
                            discovered[CONF_LUX_RATED_POWER_KW] = round(mx_f, 2)
                    except (ValueError, TypeError):
                        pass

        dis_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "forced_discharge_power_kw",
                "force_discharge_power_rate",
                "forced_discharge_power",
                "discharge_power_rate",
                "battery_discharge_current",
            ),
            prefer=("forced_discharge_power_kw", "forced_discharge_power", "discharge_power_rate"),
            exclude=("soc", "voltage", "start", "end", "time", "cut_off", "cutoff", *_EV_EXCLUDE),
        )
        if dis_lim_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "on_grid_eod_soc",
                "on_grid_cut_off_soc",
                "discharge_cut_off_soc",
                "discharge_cutoff_soc",
                "eod_soc",
            ),
            prefer=("on_grid_eod_soc", "on_grid_cut_off_soc", "discharge_cut_off_soc"),
            exclude=("off_grid", "eps", "ac_charge", "forced_discharge_soc", "voltage", *_EV_EXCLUDE),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        ac_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("ac_charge_soc_limit", "ac_charge_end_soc", "ac_charging_soc_limit"),
            prefer=("ac_charge_soc_limit", "ac_charge_end_soc"),
            exclude=("discharge", "voltage", *_EV_EXCLUDE),
        )
        if ac_soc_eid:
            discovered[CONF_LUX_AC_CHARGE_SOC_ENTITY] = ac_soc_eid

        # 6. Optional Slot 1 Time Entities (opened to 00:00-23:59 only when active & restored on SAFE_PARK)
        ac_start1 = match_best_entity(
            candidates,
            domain="time",
            include_any=("ac_charging_start_time_1", "ac_charge_start1", "ac_charge_start_1", "ac_charge_start_time_1"),
            prefer=("ac_charging_start_time_1", "ac_charge_start1"),
            exclude=("end_time", "end1", "end_1", "time_2", "time_3", "start2", "start3", "start_2", "start_3", "discharge", "charge_first", *_EV_EXCLUDE),
        )
        if ac_start1:
            discovered[CONF_LUX_AC_CHARGE_START1] = ac_start1

        ac_end1 = match_best_entity(
            candidates,
            domain="time",
            include_any=("ac_charging_end_time_1", "ac_charge_end1", "ac_charge_end_1", "ac_charge_end_time_1"),
            prefer=("ac_charging_end_time_1", "ac_charge_end1"),
            exclude=("start_time", "start1", "start_1", "time_2", "time_3", "end2", "end3", "end_2", "end_3", "discharge", "charge_first", *_EV_EXCLUDE),
        )
        if ac_end1:
            discovered[CONF_LUX_AC_CHARGE_END1] = ac_end1

        dis_start1 = match_best_entity(
            candidates,
            domain="time",
            include_any=("forced_discharge_start_time_1", "force_discharge_start1", "forced_discharge_start_1"),
            prefer=("forced_discharge_start_time_1", "force_discharge_start1"),
            exclude=("end_time", "end1", "end_1", "time_2", "time_3", "start2", "start3", "start_2", "start_3", "ac_charge", *_EV_EXCLUDE),
        )
        if dis_start1:
            discovered[CONF_LUX_DISCHARGE_START1] = dis_start1

        dis_end1 = match_best_entity(
            candidates,
            domain="time",
            include_any=("forced_discharge_end_time_1", "force_discharge_end1", "forced_discharge_end_1"),
            prefer=("forced_discharge_end_time_1", "force_discharge_end1"),
            exclude=("start_time", "start1", "start_1", "time_2", "time_3", "end2", "end3", "end_2", "end_3", "ac_charge", *_EV_EXCLUDE),
        )
        if dis_end1:
            discovered[CONF_LUX_DISCHARGE_END1] = dis_end1

        return discovered

    def convert_kw_to_entity_units(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        entity_id: str,
        kw_value: float,
    ) -> tuple[float, float]:
        """Convert kW target to entity's native unit (kW, W, %, or A) and return (target_val, deadband)."""
        st = hass.states.get(entity_id)
        attrs = st.attributes if (st and st.attributes) else {}
        unit = str(attrs.get("unit_of_measurement", "")).strip().lower()
        kw = max(0.0, float(kw_value))

        if unit == "kw":
            return round(kw, 2), 0.05
        if unit == "w":
            return float(round(kw * 1000.0)), 50.0
        if unit == "%":
            rated_kw = max(1.0, float(config.get(CONF_LUX_RATED_POWER_KW) or DEFAULT_LUX_RATED_POWER_KW))
            pct = max(0.0, min(100.0, round((kw / rated_kw) * 100.0)))
            return float(pct), 2.0
        if unit == "a":
            v_live = read_float(hass, config.get(CONF_BATTERY_VOLTAGE_ENTITY))
            volts = v_live if (v_live is not None and 20.0 <= v_live <= 800.0) else _NOMINAL_48V_BATTERY_V
            amps = float(round((kw * 1000.0) / volts))
            return max(0.0, amps), 2.0

        # Heuristic fallback when unit_of_measurement is omitted
        mx = attrs.get("max")
        try:
            mx_f = float(mx) if mx is not None else 100.0
        except (ValueError, TypeError):
            mx_f = 100.0
        if mx_f > 500.0:
            return float(round(kw * 1000.0)), 50.0
        if mx_f <= 50.0:
            return round(kw, 2), 0.05
        rated_kw = max(1.0, float(config.get(CONF_LUX_RATED_POWER_KW) or DEFAULT_LUX_RATED_POWER_KW))
        return float(max(0.0, min(100.0, round((kw / rated_kw) * 100.0)))), 2.0

    async def _async_set_time_entity(
        self, hass: HomeAssistant, entity_id: str, target_hhmmss: str
    ) -> tuple[bool, bool]:
        """Set a Home Assistant `time.*` entity only if it differs from target_hhmmss (zero EEPROM wear)."""
        st_t = hass.states.get(entity_id)
        if st_t is None or str(st_t.state).strip().lower() in ("unknown", "unavailable", ""):
            return False, False
        curr = _normalize_hhmmss(read_str(hass, entity_id))
        if curr == target_hhmmss:
            return True, False
        if not hass.services.has_service("time", "set_value"):
            return False, False
        try:
            await hass.services.async_call(
                "time",
                "set_value",
                {"entity_id": entity_id, "time": target_hhmmss},
                blocking=True,
            )
            return True, True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("LuxPower time.set_value(%s -> %s) failed: %s", entity_id, target_hhmmss, err)
            return False, False

    async def _async_ensure_slot1_open(
        self,
        hass: HomeAssistant,
        start_eid: str,
        end_eid: str,
        actions: list[str],
        label: str,
        *,
        failsafe_minutes: int | None = None,
    ) -> None:
        """Snapshot original Slot 1 window once and open to 00:00:00-23:59:00 or bounded expiring window."""
        target_start = _SLOT_OPEN_START
        target_end = _SLOT_OPEN_END
        if failsafe_minutes is not None and int(failsafe_minutes) >= 30:
            now_dt = dt_util.now().replace(tzinfo=None, second=0, microsecond=0)
            now_min = now_dt.hour * 60 + now_dt.minute
            cur_s = _normalize_hhmmss(read_str(hass, start_eid)) if start_eid else None
            cur_e = _normalize_hhmmss(read_str(hass, end_eid)) if end_eid else None
            if cur_s and cur_e and (cur_s, cur_e) != (_SLOT_OPEN_START, _SLOT_OPEN_END):
                cs_m = int(cur_s[:2]) * 60 + int(cur_s[3:5])
                ce_m = int(cur_e[:2]) * 60 + int(cur_e[3:5])
                if cs_m <= now_min and (ce_m - now_min) >= 20 and (ce_m - now_min) <= int(failsafe_minutes) + 15:
                    return
            s_min = max(0, now_min - 5)
            e_min = min(1439, now_min + int(failsafe_minutes))
            if e_min <= s_min + 10:
                s_min = max(0, e_min - 30)
            target_start = f"{s_min // 60:02d}:{s_min % 60:02d}:00"
            target_end = f"{e_min // 60:02d}:{e_min % 60:02d}:00"

        for eid, target in ((start_eid, target_start), (end_eid, target_end)):
            if not eid:
                continue
            if eid not in self._original_slot_times:
                orig = _normalize_hhmmss(read_str(hass, eid))
                if orig is not None:
                    self._original_slot_times[eid] = orig
            ok, changed = await self._async_set_time_entity(hass, eid, target)
            if ok and changed:
                actions.append(f"{label}_slot1={target[:5]}")

    async def _async_restore_slot1_windows(
        self, hass: HomeAssistant, config: dict[str, Any], actions: list[str]
    ) -> None:
        """Restore any Slot 1 time entities that GridIQ previously opened."""
        for key in (
            CONF_LUX_AC_CHARGE_START1,
            CONF_LUX_AC_CHARGE_END1,
            CONF_LUX_DISCHARGE_START1,
            CONF_LUX_DISCHARGE_END1,
        ):
            eid = str(config.get(key) or "").strip()
            if not eid or eid not in self._original_slot_times:
                continue
            orig = self._original_slot_times[eid]
            ok, changed = await self._async_set_time_entity(hass, eid, orig)
            if ok:
                self._original_slot_times.pop(eid, None)
                if changed:
                    actions.append(f"restored_{key}={orig[:5]}")

    def resolve_force_charge_kw(self, config: dict[str, Any], intent: InverterIntent) -> float:
        """Resolve LuxPower FORCE_CHARGE target kW (target -> max_charge_rate_kw -> rated kW)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            return float(intent.target_power_kw)
        if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            return float(intent.max_charge_rate_kw)
        return float(config.get(CONF_LUX_RATED_POWER_KW) or DEFAULT_LUX_RATED_POWER_KW)

    def resolve_force_export_kw(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> float:
        """Resolve LuxPower gross battery discharge kW on FORCE_EXPORT (adds net house load)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
            target_kw = float(intent.max_export_rate_kw)
        else:
            target_kw = float(config.get(CONF_LUX_RATED_POWER_KW) or DEFAULT_LUX_RATED_POWER_KW)
        if config.get(CONF_HOME_POWER) or config.get(CONF_PHASE_L1) or config.get(CONF_PHASE_L2) or config.get(CONF_PHASE_L3):
            tel = self.read_telemetry(hass, config)
            net_house_kw = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
            return round((target_kw + net_house_kw) / 0.95, 3)
        return target_kw

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute abstract GridIQ intent via LuxPower Local Modbus switches, limits & Slot 1 windows."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the LuxPower Local Modbus adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — LuxPower integration is in Read-Only mode "
                    "or no control switches/limits are configured."
                ),
            )

        chg_sw = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        dis_sw = str(config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY) or "").strip()
        chg_lim = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        ac_soc_eid = str(config.get(CONF_LUX_AC_CHARGE_SOC_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if chg_sw:
                ok, changed = await self._async_set_switch(hass, chg_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("ac_charge=off")
            if dis_sw:
                ok, changed = await self._async_set_switch(hass, dis_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("forced_discharge=off")
            if chg_lim and intent.restore_charge_limit is not None:
                ok, changed = await self._async_set_number(
                    hass, chg_lim, float(intent.restore_charge_limit), tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"chg_lim={intent.restore_charge_limit}")
                any_ok = any_ok or ok
            if dis_lim:
                if intent.restore_discharge_limit is not None:
                    ok, changed = await self._async_set_number(
                        hass, dis_lim, float(intent.restore_discharge_limit), tolerance=0.5
                    )
                    if ok and changed:
                        actions.append(f"dis_lim={intent.restore_discharge_limit}")
                    any_ok = any_ok or ok
                elif intent.intent == InverterIntentType.SELF_USE:
                    curr_dis = read_float(hass, dis_lim)
                    st_dis = hass.states.get(dis_lim)
                    max_attr = (st_dis.attributes if st_dis and st_dis.attributes else {}).get("max")
                    if curr_dis is not None and curr_dis <= 0.1 and max_attr is not None:
                        try:
                            max_val = float(max_attr)
                            if max_val > 0.1:
                                ok, changed = await self._async_set_number(
                                    hass, dis_lim, max_val, tolerance=0.5
                                )
                                if ok and changed:
                                    actions.append(f"dis_lim={max_val}")
                                any_ok = any_ok or ok
                        except (ValueError, TypeError):
                            pass
            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(1.0, min(95.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"eod_soc={int(round(clamped))}%")
                any_ok = any_ok or ok
            if intent.intent == InverterIntentType.SAFE_PARK:
                if intent.restore_extras is None:
                    await self._async_restore_slot1_windows(hass, config, actions)
                else:
                    for _k in list(self._original_slot_times.keys()):
                        if _k not in intent.restore_extras:
                            self._original_slot_times.pop(_k, None)
            return DispatchOutcome(
                applied=any_ok,
                reason_code="luxpower_self_use" if any_ok else "luxpower_write_failed",
                decision_summary=intent.reason or f"LuxPower Self-Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            # PV-safe Hold: both switches OFF + discharge power/current limit = 0 (solar can still charge!)
            if chg_sw:
                ok, changed = await self._async_set_switch(hass, chg_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("ac_charge=off")
            if dis_sw:
                ok, changed = await self._async_set_switch(hass, dis_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("forced_discharge=off")
            if dis_lim:
                ok, _ = await self._async_set_number(hass, dis_lim, 0.0, tolerance=0.5)
                if ok:
                    actions.append("dis_lim=0")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="luxpower_hold" if any_ok else "luxpower_write_failed",
                decision_summary=intent.reason or f"LuxPower PV-Safe Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            target_kw = self.resolve_force_charge_kw(config, intent)
            if dis_sw:
                await self._async_set_switch(hass, dis_sw, False)
            await self._async_ensure_slot1_open(
                hass,
                str(config.get(CONF_LUX_AC_CHARGE_START1) or "").strip(),
                str(config.get(CONF_LUX_AC_CHARGE_END1) or "").strip(),
                actions,
                "ac_chg",
                failsafe_minutes=intent.failsafe_minutes,
            )
            if ac_soc_eid:
                c_soc = max(20.0, min(100.0, float(intent.target_soc_pct or 100.0)))
                ok, changed = await self._async_set_number(
                    hass, ac_soc_eid, c_soc, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"ac_soc={int(round(c_soc))}%")
                any_ok = any_ok or ok
            if chg_lim:
                val, tol = self.convert_kw_to_entity_units(hass, config, chg_lim, target_kw)
                ok, _ = await self._async_set_number(hass, chg_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"chg_lim={val}")
                    any_ok = True
            if chg_sw:
                ok, _ = await self._async_set_switch(hass, chg_sw, True)
                if ok:
                    actions.append("ac_charge=on")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="luxpower_charge" if any_ok else "luxpower_write_failed",
                decision_summary=intent.reason or f"LuxPower AC Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            target_kw = self.resolve_force_export_kw(hass, config, intent)
            if chg_sw:
                await self._async_set_switch(hass, chg_sw, False)
            await self._async_ensure_slot1_open(
                hass,
                str(config.get(CONF_LUX_DISCHARGE_START1) or "").strip(),
                str(config.get(CONF_LUX_DISCHARGE_END1) or "").strip(),
                actions,
                "dis",
                failsafe_minutes=intent.failsafe_minutes,
            )
            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(1.0, min(95.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"eod_soc={int(round(clamped))}%")
                any_ok = any_ok or ok
            if dis_lim:
                val, tol = self.convert_kw_to_entity_units(hass, config, dis_lim, target_kw)
                ok, _ = await self._async_set_number(hass, dis_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"dis_lim={val}")
                    any_ok = True
            if dis_sw:
                ok, _ = await self._async_set_switch(hass, dis_sw, True)
                if ok:
                    actions.append("forced_discharge=on")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="luxpower_export" if any_ok else "luxpower_write_failed",
                decision_summary=intent.reason or f"LuxPower Forced Export ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled LuxPower intent: {intent.intent}",
        )
