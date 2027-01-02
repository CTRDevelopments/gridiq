"""Zero-touch GivEnergy Local adapter (GivTCP v2/v3 MQTT & givenergy_local Modbus)."""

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
    CONF_GIV_CHARGE_END1,
    CONF_GIV_CHARGE_START1,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
    CONF_GIV_DISCHARGE_END1,
    CONF_GIV_DISCHARGE_START1,
    CONF_GIV_ECO_SWITCH_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GIV_RATED_POWER_KW,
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
    CONF_MIN_SOC_ENTITY,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    DEFAULT_GIV_RATED_POWER_KW,
    INVERTER_BACKEND_GIVENERGY,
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
    get_entity_platform,
    match_best_entity,
    match_three_phase_family,
    read_float,
    read_str,
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

# Local-only GivEnergy ecosystems: givenergy_local (HACS local Modbus) + GivTCP v2/v3 (MQTT discovery)
_GIVENERGY_PLATFORMS: tuple[str, ...] = ("givenergy_local", "mqtt")
_EV_EXCLUDE: tuple[str, ...] = ("ev", "evcs", "evcharger", "wallbox")
_NOMINAL_BATTERY_V = 51.2
_GIV_MIN_RESERVE_SOC = 4.0
_GIV_MAX_RESERVE_SOC = 98.0  # Gen 2/3 & AIO firmware safety cap
_SLOT_OPEN_START_HHMM = "00:00"
_SLOT_OPEN_END_HHMM = "23:59"


def _normalize_hhmm(raw: str | None) -> str | None:
    """Normalize HA time or GivTCP select strings ('00:00', '00:00:00', '23:59') to HH:MM."""
    if not raw:
        return None
    s = str(raw).strip()
    if s.lower() in ("unknown", "unavailable", "none", ""):
        return None
    parts = s.split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    return None


def _is_givenergy_mqtt_entity(entity_id: str, friendly_name: str = "") -> bool:
    """Return True if an MQTT entity clearly belongs to GivTCP / GivEnergy (never generic MQTT)."""
    eid_l = entity_id.lower()
    fn_l = friendly_name.lower()
    if any(tok in eid_l for tok in _EV_EXCLUDE):
        return False
    return any(
        tok in eid_l or tok in fn_l
        for tok in ("givtcp", "givenergy", "giv_tcp", "giv_energy")
    )


def _match_select_option(options: list[str], preferred: tuple[str, ...]) -> str | None:
    """Case/space-insensitive match against a select entity's exact available options."""
    if not options:
        return None
    norm_map: dict[str, str] = {}
    for opt in options:
        key = "".join(ch for ch in str(opt).lower() if ch.isalnum())
        norm_map.setdefault(key, str(opt))
    for pref in preferred:
        pkey = "".join(ch for ch in pref.lower() if ch.isalnum())
        if pkey in norm_map:
            return norm_map[pkey]
    for pref in preferred:
        pkey = "".join(ch for ch in pref.lower() if ch.isalnum())
        for nkey, orig in norm_map.items():
            if pkey and pkey in nkey:
                return orig
    return None


class GivEnergyInverterAdapter(BaseHAEntityInverterAdapter):
    """Zero-touch local adapter for GivEnergy (Gen 1–3 Hybrid, AC 3.0 & All-in-One) via GivTCP or givenergy_local.

    Key hardware safety invariants:
    - Auto-discovers entities across GivTCP v2/v3 (MQTT auto-discovery), `cdpuk/givenergy-local`,
      and `dewet22/givenergy-hass` (`givenergy_local`) with zero cloud dependency.
    - Overrides `is_available()` so generic MQTT brokers never trigger false GivEnergy detection.
    - Auto-aligns GivTCP's inverted signed polarity (`Grid_Power` +export/-import and
      `Battery_Power` +discharge/-charge) during zero-touch discovery.
    - Clamps Battery Reserve SoC to `[4%, 98%]` for Gen 2/3 & AIO firmware safety.
    - Handles both GivTCP `select.` and `givenergy_local` `time.` Slot 1 windows seamlessly,
      opening `00:00`–`23:59` only when needed (EEPROM-friendly) and restoring original Slot 1
      windows cleanly on `SAFE_PARK`.
    - Implements PV-safe `HOLD_BATTERY` by turning both Charge & Discharge schedules OFF, selecting
      `Eco (Paused)` / `PauseDischarge` where available, and zeroing `Discharge Power Limit` to `0 W`
      so solar PV continues charging the battery freely while battery discharge is frozen.
    """

    adapter_id = INVERTER_BACKEND_GIVENERGY
    display_name = "GivEnergy — Local GivTCP / GivEnergy Local (Auto-Detected, No Cloud)"
    platforms = _GIVENERGY_PLATFORMS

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
        max_writable_reserve_soc=98,
    )

    def __init__(self) -> None:
        super().__init__()
        self._original_slot_times: dict[str, str] = {}

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect GivEnergy only when `givenergy_local` or GivTCP/GivEnergy MQTT entities exist."""
        try:
            states = hass.states.async_all()
        except Exception:  # noqa: BLE001
            return False

        for st in states:
            eid = st.entity_id
            plat = get_entity_platform(hass, eid)
            if plat == "givenergy_local":
                return True
            fn = str((st.attributes or {}).get("friendly_name", ""))
            if _is_givenergy_mqtt_entity(eid, fn):
                return True
        return False

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for GivEnergy telemetry, modes, switches, limits & Slot 1."""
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
                [
                    CONF_GRID_POWER_L1,
                    CONF_GRID_POWER_L2,
                    CONF_GRID_POWER_L3,
                    CONF_INVERT_GRID_POWER,
                    CONF_PHASE_L1,
                    CONF_PHASE_L2,
                    CONF_PHASE_L3,
                ]
            )
        else:
            keys.extend(
                [
                    CONF_GRID_POWER,
                    CONF_GRID_IMPORT_POWER,
                    CONF_GRID_EXPORT_POWER,
                    CONF_INVERT_GRID_POWER,
                    CONF_HOME_POWER,
                ]
            )
        keys.extend(
            [
                CONF_GRID_IMPORT_DAILY,
                CONF_GRID_EXPORT_DAILY,
                CONF_WORK_MODE_ENTITY,
                CONF_GIV_PAUSE_MODE_ENTITY,
                CONF_GIV_ECO_SWITCH_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
                CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_GIV_CHARGE_START1,
                CONF_GIV_CHARGE_END1,
                CONF_GIV_DISCHARGE_START1,
                CONF_GIV_DISCHARGE_END1,
                CONF_GIV_RATED_POWER_KW,
            ]
        )
        return tuple(keys)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            str(config.get(k) or "").strip()
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_GIV_PAUSE_MODE_ENTITY,
                CONF_GIV_ECO_SWITCH_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Report live GivEnergy capabilities based on configured control entities."""
        has_chg_ctrl = bool(
            config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY)
            or config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
            or config.get(CONF_GIV_CHARGE_TARGET_SOC_ENTITY)
        )
        has_exp_ctrl = bool(
            config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY)
            or config.get(CONF_WORK_MODE_ENTITY)
            or config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
        )
        has_hold_ctrl = bool(
            config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
            or config.get(CONF_GIV_PAUSE_MODE_ENTITY)
            or config.get(CONF_WORK_MODE_ENTITY)
            or config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY)
        )
        has_min_soc = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_exp_ctrl,
            supports_direct_charge_kw=has_chg_ctrl,
            supports_hold_mode=has_hold_ctrl,
            supports_min_soc_write=has_min_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            min_soc_step_pct=1,
            max_writable_reserve_soc=98,
        )

    def _collect_givenergy_candidates(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Collect GivEnergy candidates strictly from `givenergy_local` or GivTCP/GivEnergy MQTT."""
        raw = collect_platform_candidates(hass, _GIVENERGY_PLATFORMS)
        filtered: list[dict[str, Any]] = []
        for item in raw:
            eid = str(item.get("entity_id", ""))
            blob = str(item.get("blob", ""))
            plat = str(item.get("platform", ""))
            if any(tok in eid.lower() for tok in _EV_EXCLUDE):
                continue
            if plat == "givenergy_local" or _is_givenergy_mqtt_entity(eid, blob):
                filtered.append(item)
        return filtered

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover GivTCP v2/v3 and givenergy_local telemetry, polarity, switches, limits & Slot 1."""
        found: dict[str, Any] = {}
        cands = self._collect_givenergy_candidates(hass)
        if not cands:
            return found

        # 1. Core Battery Telemetry
        soc = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_soc", "soc", "state_of_charge"),
            prefer=("battery_soc", "soc"),
            exclude=("target", "reserve", "cutoff", "kwh", "slot", "limit", "min", "max", "power", "voltage") + _EV_EXCLUDE,
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        batt_pwr = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_power",),
            exclude=("charge_power", "discharge_power", "reserve", "cutoff", "limit", "mode", "today", "total", "kwh") + _EV_EXCLUDE,
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr:
            found[CONF_BATTERY_POWER] = batt_pwr
            # GivTCP & GivEnergy Modbus signed Battery_Power is +discharging / -charging -> invert for GridIQ
            if "givtcp" in batt_pwr.lower() or "givenergy" in batt_pwr.lower():
                found[CONF_INVERT_BATTERY_POWER] = True

        batt_temp = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_temperature", "bms_temperature", "battery_temp", "cell_temp"),
            exclude=("invertor", "inverter", "heatsink", "ambient", "outdoor", "room", "dhw") + _EV_EXCLUDE,
            device_classes=("temperature",),
        )
        if batt_temp:
            found[CONF_BATTERY_TEMP] = batt_temp

        batt_v = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_voltage", "bms_voltage"),
            exclude=("pv", "grid", "ac", "string", "cell") + _EV_EXCLUDE,
            device_classes=("voltage",),
        )
        if batt_v:
            found[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v

        # 2. Solar PV Telemetry
        pv_pwr = match_best_entity(
            cands,
            domain="sensor",
            include_any=("pv_power", "solar_power"),
            exclude=("string_1", "string_2", "string1", "string2", "voltage", "current", "today", "total", "kwh") + _EV_EXCLUDE,
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr:
            found[CONF_PV_POWER] = pv_pwr

        pv_daily = match_best_entity(
            cands,
            domain="sensor",
            include_any=("pv_energy_today", "pv_today", "solar_energy_today", "solar_today"),
            exclude=("total", "lifetime", "string", "power") + _EV_EXCLUDE,
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily:
            found[CONF_PV_DAILY] = pv_daily

        # 3. Grid & Load Telemetry (3-phase, signed, or split unsigned import/export)
        g_3p = match_three_phase_family(
            cands,
            families=(("grid_power",), ("grid",)),
            exclude=("voltage", "current", "frequency", "today", "total", "energy") + _EV_EXCLUDE,
            require_power=True,
        )
        if len(g_3p) == 3:
            found[CONF_GRID_POWER_L1] = g_3p["l1"]
            found[CONF_GRID_POWER_L2] = g_3p["l2"]
            found[CONF_GRID_POWER_L3] = g_3p["l3"]
            if "givtcp" in g_3p["l1"].lower():
                found[CONF_INVERT_GRID_POWER] = True
        else:
            grid_pwr = match_best_entity(
                cands,
                domain="sensor",
                include_any=("grid_power",),
                exclude=("import_power", "export_power", "voltage", "current", "frequency", "today", "total", "kwh") + _EV_EXCLUDE,
                device_classes=("power",),
                require_power=True,
            )
            if grid_pwr:
                found[CONF_GRID_POWER] = grid_pwr
                # GivTCP Grid_Power is +export / -import -> invert for GridIQ (+import / -export)
                if "givtcp" in grid_pwr.lower():
                    found[CONF_INVERT_GRID_POWER] = True
            else:
                imp_pwr = match_best_entity(
                    cands,
                    domain="sensor",
                    include_any=("import_power", "grid_import_power"),
                    exclude=("today", "total", "kwh", "energy") + _EV_EXCLUDE,
                    device_classes=("power",),
                    require_power=True,
                )
                exp_pwr = match_best_entity(
                    cands,
                    domain="sensor",
                    include_any=("export_power", "grid_export_power"),
                    exclude=("today", "total", "kwh", "energy") + _EV_EXCLUDE,
                    device_classes=("power",),
                    require_power=True,
                )
                if imp_pwr:
                    found[CONF_GRID_IMPORT_POWER] = imp_pwr
                if exp_pwr:
                    found[CONF_GRID_EXPORT_POWER] = exp_pwr

        p_3p = match_three_phase_family(
            cands,
            families=(("load_power",), ("consumption_power", "house_load")),
            exclude=("voltage", "current", "today", "total", "energy") + _EV_EXCLUDE,
            require_power=True,
        )
        if len(p_3p) == 3:
            found[CONF_PHASE_L1] = p_3p["l1"]
            found[CONF_PHASE_L2] = p_3p["l2"]
            found[CONF_PHASE_L3] = p_3p["l3"]
        else:
            home_pwr = match_best_entity(
                cands,
                domain="sensor",
                include_any=("load_power", "consumption_power", "house_load", "home_power"),
                exclude=("self_consumption", "eps", "today", "total", "kwh") + _EV_EXCLUDE,
                device_classes=("power",),
                require_power=True,
            )
            if home_pwr:
                found[CONF_HOME_POWER] = home_pwr

        imp_day = match_best_entity(
            cands,
            domain="sensor",
            include_any=("import_energy_today", "grid_import_today", "grid_import_energy_today"),
            exclude=("total", "lifetime", "power") + _EV_EXCLUDE,
            device_classes=("energy",),
            require_energy=True,
        )
        if imp_day:
            found[CONF_GRID_IMPORT_DAILY] = imp_day

        exp_day = match_best_entity(
            cands,
            domain="sensor",
            include_any=("export_energy_today", "grid_export_today", "grid_export_energy_today"),
            exclude=("total", "lifetime", "power") + _EV_EXCLUDE,
            device_classes=("energy",),
            require_energy=True,
        )
        if exp_day:
            found[CONF_GRID_EXPORT_DAILY] = exp_day

        # 4. Mode, Pause Mode & Eco Controls
        work_mode = match_best_entity(
            cands,
            domain="select",
            include_any=("battery_power_mode", "battery_mode", "mode"),
            prefer=("battery_power_mode", "mode"),
            exclude=("pause", "rate", "slot", "eco", "charge_slot", "discharge_slot") + _EV_EXCLUDE,
        )
        if work_mode:
            found[CONF_WORK_MODE_ENTITY] = work_mode

        pause_mode = match_best_entity(
            cands,
            domain="select",
            include_any=("battery_pause_mode", "pause_mode"),
            exclude=("slot", "start", "end", "temp") + _EV_EXCLUDE,
        )
        if pause_mode:
            found[CONF_GIV_PAUSE_MODE_ENTITY] = pause_mode

        eco_sw = match_best_entity(
            cands,
            domain="switch",
            include_any=("battery_eco_mode", "enable_eco_mode", "eco_mode"),
            exclude=("pause", "slot") + _EV_EXCLUDE,
        )
        if eco_sw:
            found[CONF_GIV_ECO_SWITCH_ENTITY] = eco_sw

        # 5. Charge & Discharge Schedule Switches
        chg_sw = match_best_entity(
            cands,
            domain="switch",
            include_any=("enable_charge_schedule", "battery_ac_charging", "enable_charge"),
            prefer=("enable_charge_schedule", "battery_ac_charging"),
            exclude=("target", "limit", "upper", "slot", "pause", "force_charge", "discharge") + _EV_EXCLUDE,
        )
        if chg_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = chg_sw

        dis_sw = match_best_entity(
            cands,
            domain="switch",
            include_any=("enable_discharge_schedule", "battery_dc_discharging"),
            prefer=("enable_discharge_schedule", "battery_dc_discharging"),
            exclude=("slot", "pause", "force_discharge", "charge_schedule") + _EV_EXCLUDE,
        ) or match_best_entity(
            cands,
            domain="switch",
            include_any=("enable_discharge",),
            exclude=("slot", "pause", "force_discharge", "charge") + _EV_EXCLUDE,
        )
        if dis_sw:
            found[CONF_FORCE_DISCHARGE_SWITCH_ENTITY] = dis_sw

        chg_tgt_sw = match_best_entity(
            cands,
            domain="switch",
            include_any=("enable_charge_target", "battery_ac_charge_limit", "enable_ac_charge_upper_limit"),
            exclude=("schedule", "discharge") + _EV_EXCLUDE,
        )
        if chg_tgt_sw:
            found[CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY] = chg_tgt_sw

        # 6. SoC & Power Limit Numbers
        chg_soc = match_best_entity(
            cands,
            domain="number",
            include_any=("charge_target_soc", "target_soc", "battery_ac_charge_limit", "charge_soc_limit_1"),
            prefer=("charge_target_soc", "target_soc"),
            exclude=("slot_2", "slot_3", "slot2", "slot3", "export", "discharge", "reserve", "cutoff") + _EV_EXCLUDE,
        )
        if chg_soc:
            found[CONF_GIV_CHARGE_TARGET_SOC_ENTITY] = chg_soc

        min_soc = match_best_entity(
            cands,
            domain="number",
            include_any=(
                "battery_power_reserve",
                "battery_soc_reserve",
                "battery_reserve",
                "battery_cutoff_limit",
                "battery_power_cutoff",
            ),
            prefer=("battery_power_reserve", "battery_soc_reserve"),
            exclude=("slot_2", "slot_3", "slot2", "slot3", "min_power_reserve", "charge", "target") + _EV_EXCLUDE,
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        chg_lim = match_best_entity(
            cands,
            domain="number",
            include_any=(
                "battery_charge_rate",
                "battery_charge_power_limit",
                "battery_charge_rate_limit",
                "inverter_charge_power_percentage",
            ),
            prefer=("battery_charge_rate", "battery_charge_power_limit"),
            exclude=("discharge", "time", "soc", "slot", "target") + _EV_EXCLUDE,
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands,
            domain="number",
            include_any=(
                "battery_discharge_rate",
                "battery_discharge_power_limit",
                "battery_discharge_rate_limit",
                "inverter_discharge_power_percentage",
            ),
            prefer=("battery_discharge_rate", "battery_discharge_power_limit"),
            exclude=("time", "soc", "slot", "target", "cutoff", "reserve") + _EV_EXCLUDE,
        )
        if dis_lim:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

        # 7. Slot 1 Start/End (works for both GivTCP select.* and givenergy_local time.*)
        c_s1 = match_best_entity(
            cands,
            domain=("select", "time"),
            include_any=("charge_start_time_slot_1", "charge_slot_1_start", "ac_charge_slot_1_start"),
            exclude=("discharge", "export", "pause", "slot_2", "slot_3", "slot2", "slot3", "end") + _EV_EXCLUDE,
        )
        c_e1 = match_best_entity(
            cands,
            domain=("select", "time"),
            include_any=("charge_end_time_slot_1", "charge_slot_1_end", "ac_charge_slot_1_end"),
            exclude=("discharge", "export", "pause", "slot_2", "slot_3", "slot2", "slot3", "start") + _EV_EXCLUDE,
        )
        d_s1 = match_best_entity(
            cands,
            domain=("select", "time"),
            include_any=("discharge_start_time_slot_1", "discharge_slot_1_start", "export_slot_1_start"),
            exclude=("pause", "slot_2", "slot_3", "slot2", "slot3", "end") + _EV_EXCLUDE,
        )
        d_e1 = match_best_entity(
            cands,
            domain=("select", "time"),
            include_any=("discharge_end_time_slot_1", "discharge_slot_1_end", "export_slot_1_end"),
            exclude=("pause", "slot_2", "slot_3", "slot2", "slot3", "start") + _EV_EXCLUDE,
        )
        if c_s1:
            found[CONF_GIV_CHARGE_START1] = c_s1
        if c_e1:
            found[CONF_GIV_CHARGE_END1] = c_e1
        if d_s1:
            found[CONF_GIV_DISCHARGE_START1] = d_s1
        if d_e1:
            found[CONF_GIV_DISCHARGE_END1] = d_e1

        return found

    def convert_kw_to_entity_units(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        entity_id: str,
        target_kw: float,
    ) -> tuple[float, float]:
        """Convert kW to native GivEnergy entity units (W, kW, %, or A) and return (value, deadband)."""
        st = hass.states.get(entity_id)
        attrs = (st.attributes or {}) if st else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        max_attr = attrs.get("max")
        rated_kw = max(
            1.0, float(config.get(CONF_GIV_RATED_POWER_KW) or DEFAULT_GIV_RATED_POWER_KW)
        )
        eid_low = entity_id.lower()

        if unit == "w" or (not unit and max_attr is not None and float(max_attr) >= 500.0):
            return round(max(0.0, target_kw) * 1000.0, 0), 75.0
        if unit == "kw":
            return round(max(0.0, target_kw), 2), 0.075
        if unit == "%" or "percent" in eid_low or (
            "rate_limit" in eid_low and max_attr is not None and float(max_attr) <= 100.0
        ):
            pct = max(0.0, min(100.0, (target_kw / rated_kw) * 100.0))
            return round(pct, 0), 2.0
        if unit == "a":
            v_eid = str(config.get(CONF_BATTERY_VOLTAGE_ENTITY) or "").strip()
            batt_v = read_float(hass, v_eid) if v_eid else None
            eff_v = batt_v if (batt_v is not None and 20.0 <= batt_v <= 600.0) else _NOMINAL_BATTERY_V
            amps = max(0.0, (target_kw * 1000.0) / eff_v)
            return round(amps, 0), 2.0
        return round(max(0.0, target_kw) * 1000.0, 0), 75.0

    async def _async_set_slot_time(
        self,
        hass: HomeAssistant,
        entity_id: str,
        target_hhmm: str,
    ) -> tuple[bool, bool]:
        """Write a Slot 1 time onto either a GivTCP `select.` or `givenergy_local` `time.` entity."""
        if not entity_id:
            return False, False
        st = hass.states.get(entity_id)
        curr_norm = _normalize_hhmm(st.state if st else None)
        tgt_norm = _normalize_hhmm(target_hhmm)
        if not tgt_norm:
            return False, False
        if curr_norm == tgt_norm:
            return True, False

        if entity_id.startswith("select."):
            options = [str(o) for o in ((st.attributes or {}).get("options") or [])] if st else []
            chosen: str | None = None
            for opt in options:
                if _normalize_hhmm(opt) == tgt_norm:
                    chosen = opt
                    break
            if chosen is None and tgt_norm == "23:59":
                for fallback in ("23:55", "23:45", "23:30", "23:00"):
                    for opt in options:
                        if _normalize_hhmm(opt) == fallback:
                            chosen = opt
                            break
                    if chosen is not None:
                        break
            if chosen is None:
                chosen = f"{tgt_norm}:00" if any(len(o.split(":")) == 3 for o in options) else tgt_norm
            if curr_norm == _normalize_hhmm(chosen):
                return True, False
            return await self._async_set_select(hass, entity_id, chosen)

        domain = entity_id.split(".", 1)[0]
        if domain != "time":
            return False, False
        st_t = hass.states.get(entity_id)
        if st_t is None or str(st_t.state).strip().lower() in ("unknown", "unavailable", ""):
            return False, False
        try:
            await hass.services.async_call(
                "time",
                "set_value",
                {"entity_id": entity_id, "time": f"{tgt_norm}:00"},
                blocking=True,
            )
            return True, True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ GivEnergy: failed to set %s to %s: %s", entity_id, tgt_norm, err)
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
        """Open Slot 1 to 00:00-23:59 (default) or a flash-safe bounded expiring window when failsafe_minutes is set."""
        target_start = _SLOT_OPEN_START_HHMM
        target_end = _SLOT_OPEN_END_HHMM
        if failsafe_minutes is not None and int(failsafe_minutes) >= 30:
            now_dt = dt_util.now().replace(tzinfo=None, second=0, microsecond=0)
            now_min = now_dt.hour * 60 + now_dt.minute
            cur_s = _normalize_hhmm(read_str(hass, start_eid)) if start_eid else None
            cur_e = _normalize_hhmm(read_str(hass, end_eid)) if end_eid else None
            if cur_s and cur_e and (cur_s, cur_e) != (_SLOT_OPEN_START_HHMM, _SLOT_OPEN_END_HHMM):
                cs_m = int(cur_s[:2]) * 60 + int(cur_s[3:5])
                ce_m = int(cur_e[:2]) * 60 + int(cur_e[3:5])
                if cs_m <= now_min and (ce_m - now_min) >= 20 and (ce_m - now_min) <= int(failsafe_minutes) + 15:
                    return
            s_min = max(0, now_min - 5)
            e_min = min(1439, now_min + int(failsafe_minutes))
            if e_min <= s_min + 10:
                s_min = max(0, e_min - 30)
            target_start = f"{s_min // 60:02d}:{s_min % 60:02d}"
            target_end = f"{e_min // 60:02d}:{e_min % 60:02d}"

        for eid, target, suffix in (
            (start_eid, target_start, "start1"),
            (end_eid, target_end, "end1"),
        ):
            if not eid:
                continue
            curr = read_str(hass, eid)
            curr_norm = _normalize_hhmm(curr)
            if curr_norm and eid not in self._original_slot_times and curr_norm != target:
                self._original_slot_times[eid] = curr_norm
            ok, changed = await self._async_set_slot_time(hass, eid, target)
            if ok and changed:
                actions.append(f"{label}_{suffix}={target}")

    async def _async_restore_slot1_windows(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        actions: list[str],
    ) -> None:
        """Restore the user's original Slot 1 time windows on SAFE_PARK."""
        for key in (
            CONF_GIV_CHARGE_START1,
            CONF_GIV_CHARGE_END1,
            CONF_GIV_DISCHARGE_START1,
            CONF_GIV_DISCHARGE_END1,
        ):
            eid = str(config.get(key) or "").strip()
            if not eid or eid not in self._original_slot_times:
                continue
            orig = self._original_slot_times[eid]
            ok, changed = await self._async_set_slot_time(hass, eid, orig)
            if ok:
                self._original_slot_times.pop(eid, None)
                if changed:
                    actions.append(f"restored_{key}={orig}")

    async def _async_select_matched(
        self,
        hass: HomeAssistant,
        entity_id: str,
        preferred: tuple[str, ...],
        actions: list[str],
        label: str,
    ) -> bool:
        """Match and apply a preferred select option against live options (EEPROM-safe deadband)."""
        if not entity_id:
            return False
        st = hass.states.get(entity_id)
        options = [str(o) for o in ((st.attributes or {}).get("options") or [])] if st else []
        opt = _match_select_option(options, preferred) or preferred[0]
        ok, changed = await self._async_set_select(hass, entity_id, opt)
        if ok and changed:
            actions.append(f"{label}={opt}")
        return ok

    def resolve_force_charge_kw(self, config: dict[str, Any], intent: InverterIntent) -> float:
        """Resolve GivEnergy FORCE_CHARGE target kW (target -> max_charge_rate_kw -> rated kW)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            return float(intent.target_power_kw)
        if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            return float(intent.max_charge_rate_kw)
        return float(config.get(CONF_GIV_RATED_POWER_KW) or DEFAULT_GIV_RATED_POWER_KW)

    def resolve_force_export_kw(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> float:
        """Resolve GivEnergy gross battery discharge kW on FORCE_EXPORT (adds net house load)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
            target_kw = float(intent.max_export_rate_kw)
        else:
            target_kw = float(config.get(CONF_GIV_RATED_POWER_KW) or DEFAULT_GIV_RATED_POWER_KW)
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
        """Execute abstract GridIQ intent via GivTCP / givenergy_local entities."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the GivEnergy adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — GivEnergy integration is in Read-Only mode "
                    "or no control entities are configured."
                ),
            )

        mode_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        pause_eid = str(config.get(CONF_GIV_PAUSE_MODE_ENTITY) or "").strip()
        eco_sw = str(config.get(CONF_GIV_ECO_SWITCH_ENTITY) or "").strip()
        chg_sw = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        dis_sw = str(config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY) or "").strip()
        chg_soc_eid = str(config.get(CONF_GIV_CHARGE_TARGET_SOC_ENTITY) or "").strip()
        chg_tgt_sw = str(config.get(CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_lim = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if chg_sw:
                ok, changed = await self._async_set_switch(hass, chg_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("charge_sched=off")
            if dis_sw:
                ok, changed = await self._async_set_switch(hass, dis_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("discharge_sched=off")
            if pause_eid:
                ok = await self._async_select_matched(
                    hass, pause_eid, ("Disabled", "Not Paused", "Off"), actions, "pause"
                )
                any_ok = any_ok or ok
            if mode_eid:
                if intent.intent == InverterIntentType.SAFE_PARK:
                    if intent.restore_work_mode:
                        ok, _ = await self._async_set_select(hass, mode_eid, intent.restore_work_mode)
                        if ok:
                            actions.append(f"mode={intent.restore_work_mode}")
                            any_ok = True
                else:
                    ok = await self._async_select_matched(
                        hass, mode_eid, ("Eco", "Self Consumption", "Dynamic"), actions, "mode"
                    )
                    any_ok = any_ok or ok
            elif eco_sw and intent.intent != InverterIntentType.SAFE_PARK:
                ok, changed = await self._async_set_switch(hass, eco_sw, True)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("eco_mode=on")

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
                clamped = max(_GIV_MIN_RESERVE_SOC, min(_GIV_MAX_RESERVE_SOC, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"reserve={int(round(clamped))}%")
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
                reason_code="givenergy_self_use" if any_ok else "givenergy_write_failed",
                decision_summary=intent.reason or f"GivEnergy Eco Self-Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if chg_sw:
                ok, changed = await self._async_set_switch(hass, chg_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("charge_sched=off")
            if dis_sw:
                ok, changed = await self._async_set_switch(hass, dis_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("discharge_sched=off")
            if mode_eid:
                st_m = hass.states.get(mode_eid)
                m_opts = [str(o) for o in ((st_m.attributes or {}).get("options") or [])] if st_m else []
                eco_paused = _match_select_option(m_opts, ("Eco (Paused)",))
                if eco_paused:
                    ok, changed = await self._async_set_select(hass, mode_eid, eco_paused)
                    if ok:
                        any_ok = True
                        if changed:
                            actions.append(f"mode={eco_paused}")
                else:
                    ok = await self._async_select_matched(
                        hass, mode_eid, ("Eco", "Self Consumption", "Dynamic"), actions, "mode"
                    )
                    any_ok = any_ok or ok
            elif eco_sw:
                ok, changed = await self._async_set_switch(hass, eco_sw, True)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("eco_mode=on")

            if pause_eid:
                ok = await self._async_select_matched(
                    hass, pause_eid, ("PauseDischarge", "Pause Discharge"), actions, "pause"
                )
                any_ok = any_ok or ok

            if dis_lim:
                ok, _ = await self._async_set_number(hass, dis_lim, 0.0, tolerance=0.5)
                if ok:
                    actions.append("dis_lim=0")
                    any_ok = True

            return DispatchOutcome(
                applied=any_ok,
                reason_code="givenergy_hold" if any_ok else "givenergy_write_failed",
                decision_summary=intent.reason or f"GivEnergy PV-Safe Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            target_kw = self.resolve_force_charge_kw(config, intent)
            if dis_sw:
                await self._async_set_switch(hass, dis_sw, False)
            if pause_eid:
                await self._async_select_matched(
                    hass, pause_eid, ("Disabled", "Not Paused", "Off"), actions, "pause"
                )
            if mode_eid:
                ok = await self._async_select_matched(
                    hass, mode_eid, ("Eco", "Self Consumption", "Dynamic"), actions, "mode"
                )
                any_ok = any_ok or ok
            elif eco_sw:
                ok, _ = await self._async_set_switch(hass, eco_sw, True)
                any_ok = any_ok or ok

            await self._async_ensure_slot1_open(
                hass,
                str(config.get(CONF_GIV_CHARGE_START1) or "").strip(),
                str(config.get(CONF_GIV_CHARGE_END1) or "").strip(),
                actions,
                "chg",
                failsafe_minutes=intent.failsafe_minutes,
            )

            target_soc = max(_GIV_MIN_RESERVE_SOC, min(100.0, float(intent.target_soc_pct or 100.0)))
            if chg_soc_eid:
                ok, changed = await self._async_set_number(
                    hass, chg_soc_eid, target_soc, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"target_soc={int(round(target_soc))}%")
                any_ok = any_ok or ok
            if chg_tgt_sw:
                want_limit_sw = target_soc < 99.5
                ok, changed = await self._async_set_switch(hass, chg_tgt_sw, want_limit_sw)
                if ok and changed:
                    actions.append(f"charge_target_sw={'on' if want_limit_sw else 'off'}")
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
                    actions.append("charge_sched=on")
                    any_ok = True

            return DispatchOutcome(
                applied=any_ok,
                reason_code="givenergy_charge" if any_ok else "givenergy_write_failed",
                decision_summary=intent.reason or f"GivEnergy AC Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            target_kw = self.resolve_force_export_kw(hass, config, intent)
            if chg_sw:
                await self._async_set_switch(hass, chg_sw, False)
            if pause_eid:
                await self._async_select_matched(
                    hass, pause_eid, ("Disabled", "Not Paused", "Off"), actions, "pause"
                )

            await self._async_ensure_slot1_open(
                hass,
                str(config.get(CONF_GIV_DISCHARGE_START1) or "").strip(),
                str(config.get(CONF_GIV_DISCHARGE_END1) or "").strip(),
                actions,
                "dis",
                failsafe_minutes=intent.failsafe_minutes,
            )

            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(_GIV_MIN_RESERVE_SOC, min(_GIV_MAX_RESERVE_SOC, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"reserve={int(round(clamped))}%")
                any_ok = any_ok or ok

            if dis_lim:
                val, tol = self.convert_kw_to_entity_units(hass, config, dis_lim, target_kw)
                ok, _ = await self._async_set_number(hass, dis_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"dis_lim={val}")
                    any_ok = True

            if mode_eid:
                ok = await self._async_select_matched(
                    hass, mode_eid, ("Timed Export", "Export", "Timed Discharge"), actions, "mode"
                )
                any_ok = any_ok or ok
            elif eco_sw:
                ok, changed = await self._async_set_switch(hass, eco_sw, False)
                if ok:
                    any_ok = True
                    if changed:
                        actions.append("eco_mode=off")

            if dis_sw:
                ok, _ = await self._async_set_switch(hass, dis_sw, True)
                if ok:
                    actions.append("discharge_sched=on")
                    any_ok = True

            return DispatchOutcome(
                applied=any_ok,
                reason_code="givenergy_export" if any_ok else "givenergy_write_failed",
                decision_summary=intent.reason or f"GivEnergy Timed Export ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled GivEnergy intent: {intent.intent}",
        )
