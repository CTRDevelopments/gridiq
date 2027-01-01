"""Zero-touch local Modbus / MQTT adapters for Sunsynk & Deye hybrid inverters.

Supports local-only Home Assistant integrations (zero cloud dependency):
- `solarman` (`davidrapan/ha-solarman` & `StephanJoubert/home_assistant_solarman` — LAN port 8899)
- `mqtt` (`kellerza/sunsynk` Multi HA Add-On RS485 & Solar Assistant local MQTT)
- `esphome` (`slipx06` ESPHome RS485 Modbus)
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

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
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_PROG1_TIME_ENTITY,
    CONF_SUNSYNK_PROG2_TIME_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    INVERTER_BACKEND_DEYE,
    INVERTER_BACKEND_SUNSYNK,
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
    read_str,
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

_SUNSYNK_DEYE_PLATFORMS: tuple[str, ...] = (
    "solarman",
    "mqtt",
    "esphome",
    "sunsynk",
    "deye",
)
_EV_EXCLUDE: tuple[str, ...] = ("ev", "evcs", "evcharger", "wallbox")
_NOMINAL_48V_V = 51.2

# Signatures that uniquely identify a Sunsynk / Deye / Sol-Ark device on shared platforms (mqtt / esphome / solarman)
_BRAND_TOKENS: tuple[str, ...] = ("sunsynk", "deye", "sol_ark", "solark", "sol-ark")
_SIGNATURE_ENTITIES: tuple[str, ...] = (
    "prog1_capacity",
    "prog1_soc",
    "prog1_charge",
    "use_timer",
    "solar_sell",
    "priority_load",
    "max_sell_power",
    "system_mode_time_1",
)


def _normalize_hhmmss(raw: str | None) -> str | None:
    """Normalize time strings ('00:00', '00:00:00') to HH:MM:SS."""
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


def _filter_sunsynk_deye_candidates(
    hass: HomeAssistant,
) -> tuple[list[dict[str, Any]], bool, bool]:
    """Return (matching_candidates, has_sunsynk_hint, has_deye_hint) safely ignoring non-Deye MQTT/ESPHome devices."""
    all_cands = collect_platform_candidates(hass, _SUNSYNK_DEYE_PLATFORMS)
    if not all_cands:
        return [], False, False

    dev_reg = dr.async_get(hass)
    by_device: dict[str | None, list[dict[str, Any]]] = {}
    for cand in all_cands:
        by_device.setdefault(cand.get("device_id"), []).append(cand)

    matched: list[dict[str, Any]] = []
    has_sunsynk = False
    has_deye = False

    for dev_id, group in by_device.items():
        dev_blob = ""
        if dev_id:
            dev = dev_reg.async_get(dev_id)
            if dev is not None:
                dev_blob = f"{dev.manufacturer or ''} {dev.model or ''} {dev.name or ''} {dev.name_by_user or ''}".lower()

        group_blob = dev_blob + " " + " ".join(str(c.get("blob") or c.get("entity_id") or "") for c in group)
        is_dedicated_plat = any(c.get("platform") in ("sunsynk", "deye") for c in group)
        has_brand = any(tok in group_blob for tok in _BRAND_TOKENS)
        has_sig = any(sig in group_blob for sig in _SIGNATURE_ENTITIES)

        # Exclude Victron / Zigbee / unrelated Solarman (Solis/Sofar/GoodWe) devices on shared buses
        if not (is_dedicated_plat or has_brand or has_sig):
            continue
        if any(other in dev_blob for other in ("victron", "solis", "sofar", "goodwe", "solax", "growatt")):
            continue

        matched.extend(group)
        if "sunsynk" in group_blob:
            has_sunsynk = True
        if "deye" in group_blob:
            has_deye = True

    return matched, has_sunsynk, has_deye


class BaseSunsynkDeyeInverterAdapter(BaseHAEntityInverterAdapter):
    """Shared local Modbus / MQTT engine for Sunsynk & Deye hybrid inverters.

    Key hardware safety invariants:
    - Strict device filtering on shared `mqtt`, `esphome`, and `solarman` platforms so Victron MQTT
      or unrelated devices are never mis-detected.
    - Drives Time-of-Use Slot 1 (`use_timer = ON`, `prog1_time = 00:00`, `prog2_time = 23:55/23:59`),
      writing only when changed (zero EEPROM wear) and restoring the user's original ToU schedule
      and `solar_sell` / `use_timer` settings cleanly on `SAFE_PARK`.
    - PV-safe `HOLD_BATTERY`: turns `prog1_charge` (Grid Charge) OFF and zeroes discharge current limit
      (restoring rated max when returning to `SELF_USE`) so rooftop PV continues charging the battery.
    - Converts GridIQ `kW` targets to native DC Amps (`A`, via live pack voltage / 51.2 V fallback)
      or Watts (`W`) / `kW` with flash-saving write deadbands (`2 A` / `50 W` / `1%`).
    """

    platforms = _SUNSYNK_DEYE_PLATFORMS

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

    def __init__(self) -> None:
        super().__init__()
        self._orig_tou: dict[str, str] = {}

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for Sunsynk / Deye telemetry & ToU controls."""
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
                CONF_SUNSYNK_USE_TIMER_ENTITY,
                CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
                CONF_SUNSYNK_PROG1_SOC_ENTITY,
                CONF_SUNSYNK_SOLAR_SELL_ENTITY,
                CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_SUNSYNK_PROG1_TIME_ENTITY,
                CONF_SUNSYNK_PROG2_TIME_ENTITY,
            )
        )
        return tuple(keys)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            config.get(k)
            for k in (
                CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
                CONF_SUNSYNK_PROG1_SOC_ENTITY,
                CONF_SUNSYNK_SOLAR_SELL_ENTITY,
                CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Dynamically advertise capabilities based on mapped writable Sunsynk / Deye entities."""
        has_chg = bool(
            config.get(CONF_SUNSYNK_PROG1_CHARGE_ENTITY)
            or config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY)
        )
        has_exp = bool(
            config.get(CONF_SUNSYNK_SOLAR_SELL_ENTITY)
            or config.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY)
        )
        has_hold = bool(
            config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
            or config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY)
            or config.get(CONF_SUNSYNK_PROG1_CHARGE_ENTITY)
        )
        has_soc = bool(
            config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY) or config.get(CONF_MIN_SOC_ENTITY)
        )
        return InverterCapabilities(
            supports_direct_export_kw=has_exp,
            supports_direct_charge_kw=has_chg,
            supports_hold_mode=has_hold,
            supports_min_soc_write=has_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=False,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
            supports_pv_curtailment=bool(config.get(CONF_SUNSYNK_SOLAR_SELL_ENTITY) or config.get(CONF_EXPORT_LIMIT_ENTITY)),
            supports_bms_power_limits=bool(
                config.get(CONF_BMS_CHARGE_LIMIT_ENTITY)
                or config.get(CONF_BMS_DISCHARGE_LIMIT_ENTITY)
            ),
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Sunsynk / Deye local Solarman, kellerza/sunsynk MQTT, Solar Assistant & ESPHome entities."""
        candidates, _, _ = _filter_sunsynk_deye_candidates(hass)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery telemetry
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_soc", "battery_state_of_charge", "battery_capacity"),
            prefer=("battery_soc", "battery_state_of_charge"),
            exclude=("prog", "shutdown", "low", "restart", "cutoff", "cut_off", "ah", "kwh", "voltage", "current", "temp", *_EV_EXCLUDE),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_power", "batt_power"),
            prefer=("battery_power",),
            exclude=("charge_power", "discharge_power", "limit", "max", "rated", "daily", "total", "energy", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            # Note: kellerza/sunsynk & Solarman Deye often report battery_power as +discharging / -charging
            # (user can verify in 2-Min Commissioning Telemetry & Polarity check; default False for Solar Assistant)
            discovered[CONF_INVERT_BATTERY_POWER] = False

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_temperature", "battery_temp", "bms_temperature"),
            prefer=("battery_temperature", "battery_temp"),
            exclude=("inverter", "radiator", "dc_temp", "ac_temp", "ambient", "transformer", *_EV_EXCLUDE),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_v_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_voltage", "batt_voltage"),
            prefer=("battery_voltage",),
            exclude=("cell", "grid", "pv", "ac", "shutdown", "restart", "float", "absorption", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_v_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v_eid

        bms_ccl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_bms_charge_current", "bms_charge_current_limit", "battery_charge_current_limit"),
            prefer=("battery_bms_charge_current", "bms_charge_current_limit"),
            exclude=("discharge", *_EV_EXCLUDE),
            device_classes=("current",),
        )
        if bms_ccl_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_ccl_eid

        bms_dcl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_bms_discharge_current", "bms_discharge_current_limit", "battery_discharge_current_limit"),
            prefer=("battery_bms_discharge_current", "bms_discharge_current_limit"),
            exclude=(*_EV_EXCLUDE,),
            device_classes=("current",),
        )
        if bms_dcl_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dcl_eid

        # 2. Solar PV telemetry
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("pv_power", "total_pv_power", "solar_power", "pv_total_power"),
            prefer=("total_pv_power", "pv_power", "solar_power"),
            exclude=("pv1", "pv2", "pv3", "pv4", "pv_1", "pv_2", "pv_3", "daily", "today", "total_energy", "energy", "voltage", "current", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("day_pv_energy", "daily_production", "pv_energy_today", "daily_pv_energy", "solar_energy_today"),
            prefer=("day_pv_energy", "daily_production", "pv_energy_today"),
            exclude=("lifetime", "total", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid Power, Home Load & Daily Grid Energy
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("grid_ct_power", "grid_power", "total_grid_power", "grid_external_power"),
            prefer=("grid_ct_power", "total_grid_power", "grid_power"),
            exclude=("l1", "l2", "l3", "ld", "limit", "max", "sell", "daily", "today", "total_energy", "energy", "voltage", "frequency", "charge", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = False

        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("load_power", "total_load_power", "essential_power", "home_load"),
            prefer=("total_load_power", "load_power", "essential_power"),
            exclude=("l1", "l2", "l3", "non_essential", "aux", "daily", "today", "energy", "grid", "pv", "battery", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if home_pwr_eid:
            discovered[CONF_HOME_POWER] = home_pwr_eid

        grid_imp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("day_grid_import", "daily_energy_bought", "grid_import_today", "daily_grid_import"),
            prefer=("day_grid_import", "daily_energy_bought"),
            exclude=("lifetime", "total", "export", "sold", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_imp_day:
            discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_day

        grid_exp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("day_grid_export", "daily_energy_sold", "grid_export_today", "daily_grid_export"),
            prefer=("day_grid_export", "daily_energy_sold"),
            exclude=("lifetime", "total", "import", "bought", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_exp_day:
            discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_day

        # Optional 3-phase grid & load sensors
        grid_3p = match_three_phase_family(
            candidates,
            families=(("grid_power", "grid_ct_power", "grid_l"),),
            exclude=("voltage", "current", "frequency", "limit", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in grid_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_GRID_POWER_L1] = grid_3p["l1"]
            discovered[CONF_GRID_POWER_L2] = grid_3p["l2"]
            discovered[CONF_GRID_POWER_L3] = grid_3p["l3"]

        load_3p = match_three_phase_family(
            candidates,
            families=(("load_power", "load_l"),),
            exclude=("voltage", "current", "frequency", "grid", "pv", "battery", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in load_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_PHASE_L1] = load_3p["l1"]
            discovered[CONF_PHASE_L2] = load_3p["l2"]
            discovered[CONF_PHASE_L3] = load_3p["l3"]

        # 4. Writable Sunsynk / Deye Time-of-Use & Power Control Entities
        use_timer_eid = match_best_entity(
            candidates,
            domain=("switch", "select"),
            include_any=("use_timer", "time_of_use", "system_mode_time_of_use"),
            prefer=("use_timer", "time_of_use"),
            exclude=("prog", "start", "end", *_EV_EXCLUDE),
        )
        if use_timer_eid:
            discovered[CONF_SUNSYNK_USE_TIMER_ENTITY] = use_timer_eid

        prog1_chg_eid = match_best_entity(
            candidates,
            domain=("switch", "select"),
            include_any=(
                "prog1_charge",
                "program_1_charging",
                "time_of_use_1_grid_charge",
                "grid_charge_enabled",
                "battery_grid_charging",
            ),
            prefer=("prog1_charge", "program_1_charging", "time_of_use_1_grid_charge"),
            exclude=("prog2", "prog3", "prog4", "prog5", "prog6", "gen", "current", "power", "soc", "capacity", *_EV_EXCLUDE),
        )
        if prog1_chg_eid:
            discovered[CONF_SUNSYNK_PROG1_CHARGE_ENTITY] = prog1_chg_eid

        prog1_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("prog1_capacity", "prog1_soc", "program_1_soc", "program_1_capacity", "time_of_use_1_soc"),
            prefer=("prog1_capacity", "prog1_soc", "program_1_soc"),
            exclude=("prog2", "prog3", "prog4", "prog5", "prog6", "voltage", "power", *_EV_EXCLUDE),
        )
        if prog1_soc_eid:
            discovered[CONF_SUNSYNK_PROG1_SOC_ENTITY] = prog1_soc_eid

        solar_sell_eid = match_best_entity(
            candidates,
            domain=("switch", "select"),
            include_any=("solar_sell", "export_solar", "grid_export_enable", "sell_mode"),
            prefer=("solar_sell", "export_solar"),
            exclude=("power", "max", "limit", *_EV_EXCLUDE),
        )
        if solar_sell_eid:
            discovered[CONF_SUNSYNK_SOLAR_SELL_ENTITY] = solar_sell_eid

        max_sell_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_sell_power", "max_export_power", "solar_sell_max_power", "max_solar_sell_power"),
            prefer=("max_sell_power", "max_export_power"),
            exclude=("charge", "soc", "voltage", *_EV_EXCLUDE),
        )
        if max_sell_eid:
            discovered[CONF_SUNSYNK_MAX_SELL_POWER_ENTITY] = max_sell_eid

        chg_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "battery_max_grid_charge_current",
                "max_grid_charge_current",
                "grid_charge_battery_current",
                "battery_max_charge_current",
                "max_charge_current",
            ),
            prefer=("battery_max_grid_charge_current", "max_grid_charge_current", "battery_max_charge_current"),
            exclude=("discharge", "gen", "soc", "voltage", *_EV_EXCLUDE),
        )
        if chg_lim_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim_eid

        dis_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("battery_max_discharge_current", "max_discharge_current", "battery_discharge_current"),
            prefer=("battery_max_discharge_current", "max_discharge_current"),
            exclude=("soc", "voltage", *_EV_EXCLUDE),
        )
        if dis_lim_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("battery_low_capacity", "battery_shutdown_capacity", "battery_min_soc", "prog1_capacity"),
            prefer=("battery_low_capacity", "battery_min_soc", "prog1_capacity"),
            exclude=("voltage", "restart", "prog2", "prog3", *_EV_EXCLUDE),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        prog1_time_eid = match_best_entity(
            candidates,
            domain=("select", "time"),
            include_any=("prog1_time", "program_1_time", "time_of_use_1_time"),
            prefer=("prog1_time", "program_1_time"),
            exclude=("prog2", "prog3", "prog4", "prog5", "prog6", *_EV_EXCLUDE),
        )
        if prog1_time_eid:
            discovered[CONF_SUNSYNK_PROG1_TIME_ENTITY] = prog1_time_eid

        prog2_time_eid = match_best_entity(
            candidates,
            domain=("select", "time"),
            include_any=("prog2_time", "program_2_time", "time_of_use_2_time"),
            prefer=("prog2_time", "program_2_time"),
            exclude=("prog1", "prog3", "prog4", "prog5", "prog6", *_EV_EXCLUDE),
        )
        if prog2_time_eid:
            discovered[CONF_SUNSYNK_PROG2_TIME_ENTITY] = prog2_time_eid

        return discovered

    def convert_kw_to_entity_units(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        entity_id: str,
        kw_value: float,
    ) -> tuple[float, float]:
        """Convert kW target to native unit (A via live pack voltage / 51.2V, W, or kW) & deadband."""
        st = hass.states.get(entity_id)
        attrs = st.attributes if (st and st.attributes) else {}
        unit = str(attrs.get("unit_of_measurement", "")).strip().lower()
        kw = max(0.0, float(kw_value))

        if unit == "w":
            return float(round(kw * 1000.0)), 50.0
        if unit == "kw":
            return round(kw, 2), 0.05
        if unit == "a":
            v_live = read_float(hass, config.get(CONF_BATTERY_VOLTAGE_ENTITY))
            volts = v_live if (v_live is not None and 20.0 <= v_live <= 800.0) else _NOMINAL_48V_V
            amps = float(round((kw * 1000.0) / volts))
            return max(0.0, amps), 2.0

        mx = attrs.get("max")
        try:
            mx_f = float(mx) if mx is not None else 100.0
        except (ValueError, TypeError):
            mx_f = 100.0
        if mx_f > 500.0:
            return float(round(kw * 1000.0)), 50.0
        if mx_f <= 50.0:
            return round(kw, 2), 0.05
        v_live = read_float(hass, config.get(CONF_BATTERY_VOLTAGE_ENTITY))
        volts = v_live if (v_live is not None and 20.0 <= v_live <= 800.0) else _NOMINAL_48V_V
        return float(round((kw * 1000.0) / volts)), 2.0

    async def _async_set_bool_or_select(
        self,
        hass: HomeAssistant,
        entity_id: str,
        enable: bool,
        *,
        on_tokens: tuple[str, ...] = ("on", "enabled", "enable", "allow grid", "grid", "yes", "true"),
        off_tokens: tuple[str, ...] = ("off", "disabled", "disable", "no grid", "none", "no", "false"),
    ) -> tuple[bool, bool]:
        """Set a switch or select entity to its logical ON/OFF option."""
        dom = entity_id.split(".", 1)[0]
        if dom == "switch":
            return await self._async_set_switch(hass, entity_id, enable)
        if dom == "select":
            st = hass.states.get(entity_id)
            opts = list((st.attributes or {}).get("options") or []) if st else []
            tokens = on_tokens if enable else off_tokens
            chosen: str | None = None
            for tok in tokens:
                for opt in opts:
                    if str(opt).strip().lower() == tok:
                        chosen = str(opt)
                        break
                if chosen:
                    break
            if not chosen:
                for tok in tokens:
                    for opt in opts:
                        if tok in str(opt).strip().lower():
                            chosen = str(opt)
                            break
                    if chosen:
                        break
            if not chosen:
                chosen = "Enabled" if enable else "Disabled"
            return await self._async_set_select(hass, entity_id, chosen)
        return False, False

    async def _async_set_time_or_select(
        self, hass: HomeAssistant, entity_id: str, target_hhmmss: str
    ) -> tuple[bool, bool]:
        """Set a Sunsynk/Deye Prog time entity (`time.*` or `select.*`) only when changed."""
        dom = entity_id.split(".", 1)[0]
        if dom == "select":
            st = hass.states.get(entity_id)
            opts = list((st.attributes or {}).get("options") or []) if st else []
            hhmm = target_hhmmss[:5]
            chosen = hhmm
            if opts and hhmm not in opts:
                if hhmm == "00:00":
                    chosen = str(opts[0])
                elif hhmm.startswith("23:"):
                    chosen = str(opts[-1])
            return await self._async_set_select(hass, entity_id, chosen)

        if dom == "time":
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
                    "time", "set_value", {"entity_id": entity_id, "time": target_hhmmss}, blocking=True
                )
                return True, True
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Sunsynk/Deye time.set_value(%s -> %s) failed: %s", entity_id, target_hhmmss, err)
                return False, False
        return False, False

    def _snapshot_once(self, hass: HomeAssistant, entity_id: str) -> None:
        if entity_id and entity_id not in self._orig_tou:
            val = read_str(hass, entity_id)
            if val and val.lower() not in ("unknown", "unavailable"):
                self._orig_tou[entity_id] = val

    async def _async_ensure_24h_tou(
        self, hass: HomeAssistant, config: dict[str, Any], actions: list[str]
    ) -> bool:
        """Ensure Use Timer is ON and Prog1 spans 00:00..23:55/23:59 (snapshotting originals once)."""
        any_ok = False
        timer_eid = str(config.get(CONF_SUNSYNK_USE_TIMER_ENTITY) or "").strip()
        p1_t = str(config.get(CONF_SUNSYNK_PROG1_TIME_ENTITY) or "").strip()
        p2_t = str(config.get(CONF_SUNSYNK_PROG2_TIME_ENTITY) or "").strip()

        if p1_t:
            self._snapshot_once(hass, p1_t)
            ok, chg = await self._async_set_time_or_select(hass, p1_t, "00:00:00")
            any_ok = any_ok or ok
            if ok and chg:
                actions.append("prog1_time=00:00")
        if p2_t:
            self._snapshot_once(hass, p2_t)
            ok, chg = await self._async_set_time_or_select(hass, p2_t, "23:55:00")
            any_ok = any_ok or ok
            if ok and chg:
                actions.append("prog2_time=23:55")
        if timer_eid:
            self._snapshot_once(hass, timer_eid)
            ok, chg = await self._async_set_bool_or_select(hass, timer_eid, True)
            any_ok = any_ok or ok
            if ok and chg:
                actions.append("use_timer=on")
        return any_ok

    async def _async_restore_tou_baseline(
        self, hass: HomeAssistant, config: dict[str, Any], actions: list[str]
    ) -> bool:
        """Restore any snapshotted Sunsynk / Deye ToU times, Use Timer, and Solar Sell settings."""
        any_ok = False
        for key in (
            CONF_SUNSYNK_PROG1_TIME_ENTITY,
            CONF_SUNSYNK_PROG2_TIME_ENTITY,
        ):
            eid = str(config.get(key) or "").strip()
            if eid and eid in self._orig_tou:
                orig = self._orig_tou[eid]
                ok, chg = await self._async_set_time_or_select(
                    hass, eid, _normalize_hhmmss(orig) or orig
                )
                any_ok = any_ok or ok
                if ok:
                    self._orig_tou.pop(eid, None)
                    if chg:
                        actions.append(f"restored_{key}={orig[:5]}")

        for key in (CONF_SUNSYNK_SOLAR_SELL_ENTITY, CONF_SUNSYNK_USE_TIMER_ENTITY):
            eid = str(config.get(key) or "").strip()
            if eid and eid in self._orig_tou:
                orig = self._orig_tou[eid]
                orig_on = orig.strip().lower() in ("on", "enabled", "enable", "true", "1", "yes")
                ok, chg = await self._async_set_bool_or_select(hass, eid, orig_on)
                any_ok = any_ok or ok
                if ok:
                    self._orig_tou.pop(eid, None)
                    if chg:
                        actions.append(f"restored_{key}={orig}")

        max_sell_eid = str(config.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY) or "").strip()
        if max_sell_eid and max_sell_eid in self._orig_tou:
            orig_s = self._orig_tou[max_sell_eid]
            try:
                orig_f = float(orig_s)
                ok, chg = await self._async_set_number(hass, max_sell_eid, orig_f, tolerance=50.0 if orig_f > 100.0 else 0.05)
                any_ok = any_ok or ok
                if ok:
                    self._orig_tou.pop(max_sell_eid, None)
                    if chg:
                        actions.append(f"restored_max_sell={orig_s}")
            except ValueError:
                self._orig_tou.pop(max_sell_eid, None)
        return any_ok

    def read_min_soc(self, hass: HomeAssistant, config: dict[str, Any]) -> float | None:
        """Read current reserve SoC from min_soc_entity or Prog1 Target SoC fallback."""
        eid = str(config.get(CONF_MIN_SOC_ENTITY) or config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY) or "").strip()
        if not eid:
            return None
        val = read_float(hass, eid)
        return val if (val is not None and 0.0 <= val <= 100.0) else None

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Verify Sunsynk / Deye restored Prog1 Grid Charge switch, Prog1/Min SoC, and limits."""
        if not super().verify_restored(hass, config, intent):
            return False
        prog1_sw = config.get(CONF_SUNSYNK_PROG1_CHARGE_ENTITY)
        if prog1_sw:
            if not self._is_entity_available(hass, str(prog1_sw)):
                return False
            st_val = str(hass.states.get(str(prog1_sw)).state).strip().lower()
            if st_val in ("on", "true", "1", "enabled", "yes"):
                return False
        prog1_soc = config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY)
        if prog1_soc and intent.target_soc_pct is not None:
            if not self._is_entity_available(hass, str(prog1_soc)):
                return False
            cur_soc = read_float(hass, str(prog1_soc))
            expected = max(1.0, min(95.0, float(intent.target_soc_pct)))
            if cur_soc is None or abs(cur_soc - expected) > 1.0:
                return False
        return True

    def resolve_restore_limit_val(
        self,
        hass: HomeAssistant,
        lim_eid: str,
        raw_restore: Any,
        *,
        allow_max_lift: bool,
        only_if_zero: bool = True,
    ) -> float | None:
        """Return aligned value to restore a Sunsynk/Deye current/power limit entity."""
        if not lim_eid:
            return None
        if raw_restore is not None:
            return float(self._compute_aligned_number_target(hass, lim_eid, float(raw_restore)))
        if allow_max_lift:
            curr_d = read_float(hass, lim_eid)
            st_d = hass.states.get(lim_eid)
            mx_d = (st_d.attributes if st_d and st_d.attributes else {}).get("max")
            if curr_d is not None and mx_d is not None:
                try:
                    mx_f = float(mx_d)
                    if mx_f > 1.0 and ((curr_d <= 0.5) if only_if_zero else (curr_d < mx_f - 1.0)):
                        return float(self._compute_aligned_number_target(hass, lim_eid, mx_f))
                except (ValueError, TypeError):
                    pass
        return None

    def resolve_force_charge_val(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> tuple[float, float] | None:
        """Resolve (val, tol) for Sunsynk/Deye FORCE_CHARGE charge limit."""
        chg_lim = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        if not chg_lim:
            return None
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            return self.convert_kw_to_entity_units(hass, config, chg_lim, float(intent.target_power_kw))
        if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            return self.convert_kw_to_entity_units(hass, config, chg_lim, float(intent.max_charge_rate_kw))
        if intent.restore_charge_limit is not None:
            return float(intent.restore_charge_limit), 1.0
        return None

    def resolve_force_export_targets(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
        """Resolve ((max_sell_val, tol), (dis_lim_val, tol)) for Sunsynk/Deye FORCE_EXPORT."""
        max_sell = str(config.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY) or "").strip()
        dis_lim = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        target_kw = (
            float(intent.target_power_kw)
            if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0
            else float(intent.max_export_rate_kw or 3.6)
        )
        if max_sell:
            ms_pair = self.convert_kw_to_entity_units(hass, config, max_sell, target_kw)
            dis_lift = self.resolve_restore_limit_val(
                hass, dis_lim, intent.restore_discharge_limit, allow_max_lift=True, only_if_zero=False
            )
            return ms_pair, ((dis_lift, 1.0) if dis_lift is not None else None)

        gross_dis_kw = target_kw
        if config.get(CONF_HOME_POWER) or config.get(CONF_PHASE_L1) or config.get(CONF_PHASE_L2) or config.get(CONF_PHASE_L3):
            tel = self.read_telemetry(hass, config)
            net_house_kw = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
            gross_dis_kw = round((target_kw + net_house_kw) / 0.95, 3)
        if not dis_lim:
            return None, None
        return None, self.convert_kw_to_entity_units(hass, config, dis_lim, gross_dis_kw)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute GridIQ InverterIntent via Sunsynk / Deye local ToU & current/power controls."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the Sunsynk / Deye adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=f"Advisory only ({intent.intent.value}) — no Sunsynk/Deye writable control entities mapped.",
            )

        chg_sw = str(config.get(CONF_SUNSYNK_PROG1_CHARGE_ENTITY) or "").strip()
        prog1_soc = str(config.get(CONF_SUNSYNK_PROG1_SOC_ENTITY) or "").strip()
        sell_sw = str(config.get(CONF_SUNSYNK_SOLAR_SELL_ENTITY) or "").strip()
        max_sell = str(config.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY) or "").strip()
        chg_lim = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if chg_sw and (intent.intent != InverterIntentType.SAFE_PARK or intent.restore_extras is None):
                ok, chg = await self._async_set_bool_or_select(hass, chg_sw, False)
                any_ok = any_ok or ok
                if ok and chg:
                    actions.append("prog1_charge=off")
            if chg_lim and intent.restore_charge_limit is not None:
                ok, chg = await self._async_set_number(
                    hass, chg_lim, float(intent.restore_charge_limit), tolerance=1.0
                )
                any_ok = any_ok or ok
                if ok and chg:
                    actions.append(f"chg_lim={intent.restore_charge_limit}")
            if dis_lim:
                if intent.restore_discharge_limit is not None:
                    ok, chg = await self._async_set_number(
                        hass, dis_lim, float(intent.restore_discharge_limit), tolerance=1.0
                    )
                    any_ok = any_ok or ok
                    if ok and chg:
                        actions.append(f"dis_lim={intent.restore_discharge_limit}")
                elif intent.intent == InverterIntentType.SELF_USE:
                    curr_d = read_float(hass, dis_lim)
                    st_d = hass.states.get(dis_lim)
                    mx_d = (st_d.attributes if st_d and st_d.attributes else {}).get("max")
                    if curr_d is not None and curr_d <= 0.5 and mx_d is not None:
                        try:
                            mx_f = float(mx_d)
                            if mx_f > 1.0:
                                ok, chg = await self._async_set_number(hass, dis_lim, mx_f, tolerance=1.0)
                                any_ok = any_ok or ok
                                if ok and chg:
                                    actions.append(f"dis_lim={mx_f:g}")
                        except (ValueError, TypeError):
                            pass
            if intent.target_soc_pct is not None:
                clamped = max(1.0, min(95.0, float(intent.target_soc_pct)))
                soc_target_eid = prog1_soc or min_soc_eid
                if soc_target_eid:
                    ok, chg = await self._async_set_number(
                        hass, soc_target_eid, clamped, step_override=1.0, tolerance=0.5
                    )
                    any_ok = any_ok or ok
                    if ok and chg:
                        actions.append(f"soc={int(round(clamped))}%")
            if (
                intent.intent == InverterIntentType.SELF_USE
                and max_sell
                and not intent.pv_curtailment_active
                and max_sell in self._orig_tou
            ):
                try:
                    orig_ms = float(self._orig_tou[max_sell])
                    ok_ms, chg_ms = await self._async_set_number(hass, max_sell, orig_ms, tolerance=50.0 if orig_ms > 100.0 else 0.05)
                    any_ok = any_ok or ok_ms
                    if ok_ms and chg_ms:
                        actions.append(f"max_sell={orig_ms:g}")
                except (ValueError, TypeError):
                    pass
            if intent.intent == InverterIntentType.SAFE_PARK:
                if intent.restore_extras is None:
                    restored = await self._async_restore_tou_baseline(hass, config, actions)
                    any_ok = any_ok or restored
                else:
                    for _k in list(self._orig_tou.keys()):
                        if _k not in intent.restore_extras:
                            self._orig_tou.pop(_k, None)
            return DispatchOutcome(
                applied=any_ok,
                reason_code=f"{self.adapter_id}_self_use" if any_ok else f"{self.adapter_id}_write_failed",
                decision_summary=intent.reason or f"{self.display_name.split(' ')[0]} Self-Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            # PV-Safe Hold: Grid Charge OFF + Discharge Current Limit = 0 (or raise Prog1 SoC) so PV keeps charging!
            if chg_sw:
                ok, chg = await self._async_set_bool_or_select(hass, chg_sw, False)
                any_ok = any_ok or ok
                if ok and chg:
                    actions.append("prog1_charge=off")
            if dis_lim:
                ok, _ = await self._async_set_number(hass, dis_lim, 0.0, tolerance=0.5)
                if ok:
                    actions.append("dis_lim=0")
                    any_ok = True
            elif prog1_soc:
                await self._async_ensure_24h_tou(hass, config, actions)
                live_soc = read_float(hass, config.get(CONF_BATTERY_SOC))
                hold_pct = max(
                    10.0,
                    min(
                        95.0,
                        float(intent.target_soc_pct if intent.target_soc_pct is not None else (live_soc or 50.0)),
                    ),
                )
                ok, _ = await self._async_set_number(hass, prog1_soc, hold_pct, step_override=1.0, tolerance=0.5)
                if ok:
                    actions.append(f"prog1_soc={int(round(hold_pct))}%")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code=f"{self.adapter_id}_hold" if any_ok else f"{self.adapter_id}_write_failed",
                decision_summary=intent.reason or f"PV-Safe Battery Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            ok_tou = await self._async_ensure_24h_tou(hass, config, actions)
            any_ok = any_ok or ok_tou
            chg_pair = self.resolve_force_charge_val(hass, config, intent)
            if chg_lim and chg_pair is not None:
                val, tol = chg_pair
                ok, _ = await self._async_set_number(hass, chg_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"chg_lim={val:g}")
                    any_ok = True
            if prog1_soc:
                tgt_soc = max(20.0, min(100.0, float(intent.target_soc_pct or 100.0)))
                ok, _ = await self._async_set_number(hass, prog1_soc, tgt_soc, step_override=1.0, tolerance=0.5)
                if ok:
                    actions.append(f"prog1_soc={int(round(tgt_soc))}%")
                    any_ok = True
            if chg_sw:
                ok, _ = await self._async_set_bool_or_select(hass, chg_sw, True)
                if ok:
                    actions.append("prog1_charge=on")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code=f"{self.adapter_id}_charge" if any_ok else f"{self.adapter_id}_write_failed",
                decision_summary=intent.reason or f"Force Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            ok_tou = await self._async_ensure_24h_tou(hass, config, actions)
            any_ok = any_ok or ok_tou
            if chg_sw:
                await self._async_set_bool_or_select(hass, chg_sw, False)
            if sell_sw:
                self._snapshot_once(hass, sell_sw)
                ok, _ = await self._async_set_bool_or_select(hass, sell_sw, True)
                if ok:
                    actions.append("solar_sell=on")
                    any_ok = True
            ms_pair, dis_pair = self.resolve_force_export_targets(hass, config, intent)
            if max_sell and ms_pair is not None:
                self._snapshot_once(hass, max_sell)
                val_w, tol_w = ms_pair
                ok, _ = await self._async_set_number(hass, max_sell, val_w, tolerance=tol_w)
                if ok:
                    actions.append(f"max_sell={val_w:g}")
                    any_ok = True
            if dis_lim and dis_pair is not None:
                val_d, tol_d = dis_pair
                ok, _ = await self._async_set_number(hass, dis_lim, val_d, tolerance=tol_d)
                if ok:
                    actions.append(f"dis_lim={val_d:g}")
                    any_ok = True
            if prog1_soc:
                floor_soc = max(1.0, min(95.0, float(intent.target_soc_pct if intent.target_soc_pct is not None else 15.0)))
                ok, _ = await self._async_set_number(hass, prog1_soc, floor_soc, step_override=1.0, tolerance=0.5)
                if ok:
                    actions.append(f"prog1_soc={int(round(floor_soc))}%")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code=f"{self.adapter_id}_export" if any_ok else f"{self.adapter_id}_write_failed",
                decision_summary=intent.reason or f"Force Export ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled Sunsynk/Deye intent: {intent.intent}",
        )


    def read_export_limit_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> Any:
        if config.get(CONF_EXPORT_LIMIT_ENTITY):
            return super().read_export_limit_baseline(hass, config)
        sell_eid = str(config.get(CONF_SUNSYNK_SOLAR_SELL_ENTITY) or "").strip()
        if not sell_eid:
            return None
        st = hass.states.get(sell_eid)
        if st is None or str(st.state).strip().lower() in ("unknown", "unavailable", "none", ""):
            return None
        return str(st.state).strip().lower() == "on" if sell_eid.startswith("switch.") else str(st.state).strip()

    async def async_set_pv_curtailment(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        enable: bool,
        *,
        restore_value: Any = None,
        reason: str = "",
    ) -> DispatchOutcome:
        if config.get(CONF_EXPORT_LIMIT_ENTITY):
            return await super().async_set_pv_curtailment(
                hass, config, enable, restore_value=restore_value, reason=reason
            )
        sell_eid = str(config.get(CONF_SUNSYNK_SOLAR_SELL_ENTITY) or "").strip()
        if not sell_eid:
            return DispatchOutcome(
                applied=False,
                reason_code="pv_curtailment_not_configured",
                decision_summary="Sunsynk/Deye Solar Sell entity not configured.",
            )
        tmp_cfg = {**config, CONF_EXPORT_LIMIT_ENTITY: sell_eid}
        return await super().async_set_pv_curtailment(
            hass,
            tmp_cfg,
            enable,
            restore_value=(True if restore_value is None else restore_value),
            reason=reason,
        )


class SunsynkInverterAdapter(BaseSunsynkDeyeInverterAdapter):
    """Zero-touch local Modbus / MQTT adapter for Sunsynk hybrid inverters."""

    adapter_id = INVERTER_BACKEND_SUNSYNK
    display_name = "Sunsynk — Local Modbus / MQTT (Auto-Detected)"

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect a Sunsynk (or unlabelled Deye-family) inverter locally without matching Victron MQTT."""
        cands, has_sunsynk, has_deye = _filter_sunsynk_deye_candidates(hass)
        if not cands:
            return False
        return has_sunsynk or not has_deye


class DeyeInverterAdapter(BaseSunsynkDeyeInverterAdapter):
    """Zero-touch local Modbus / MQTT adapter for Deye hybrid inverters."""

    adapter_id = INVERTER_BACKEND_DEYE
    display_name = "Deye — Local Modbus / MQTT (Auto-Detected)"

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect a Deye inverter locally over Solarman V5, kellerza/sunsynk MQTT, Solar Assistant, or ESPHome."""
        cands, _, has_deye = _filter_sunsynk_deye_candidates(hass)
        return bool(cands and has_deye)
