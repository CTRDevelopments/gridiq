"""Zero-touch GoodWe Inverter adapter for GridIQ (Built-In HA GoodWe & Experimental EMS Mode)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BMS_CHARGE_LIMIT_ENTITY,
    CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    CONF_GOODWE_CONTROL_METHOD,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_ECO_SOC_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_GOODWE_RATED_POWER_KW,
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
    CONF_WORK_MODE_ENTITY,
    DEFAULT_GOODWE_RATED_POWER_KW,
    GOODWE_CTRL_AUTO,
    GOODWE_CTRL_ECO,
    GOODWE_CTRL_EMS,
    INVERTER_BACKEND_GOODWE,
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

# Both official built-in HA GoodWe and mletenay experimental GoodWe EMS use domain "goodwe"
_GOODWE_PLATFORMS: tuple[str, ...] = ("goodwe",)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "wallbox",
)

# Canonical option matchers for Experimental GoodWe EMS Mode (select.*_ems_mode).
# Covers all option labels exposed by mletenay/home-assistant-goodwe-inverter and
# Predbat GoodWe EMS setups (e.g. dmacwalter/predbat-goodwe-ems):
# - Daylight charge prefers charge_pv / buy_power so solar PV is never curtailed.
# - Night charge prefers charge_battery / charge_bat for exact grid-charge tracking.
# - Export prefers discharge_pv / sell_power / export_ac (avoids discharge_battery PV throttling).
_GOODWE_EMS_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": ("auto", "self_use", "self use", "normal"),
    "hold": ("battery_standby", "battery standby", "standby", "conserve"),
    "force_charge_day": (
        "charge_pv",
        "charge pv",
        "buy_power",
        "buy power",
        "charge_battery",
        "charge battery",
        "charge_bat",
        "import_ac",
        "import ac",
    ),
    "force_charge_night": (
        "charge_battery",
        "charge battery",
        "charge_bat",
        "charge_pv",
        "charge pv",
        "import_ac",
        "import ac",
        "buy_power",
        "buy power",
    ),
    "force_export": (
        "discharge_pv",
        "discharge pv",
        "sell_power",
        "sell power",
        "export_ac",
        "export ac",
        "discharge_battery",
        "discharge battery",
    ),
}

# Canonical option matchers for Built-In GoodWe Operation Mode (select.*_inverter_operation_mode)
_GOODWE_OP_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": ("general", "general mode", "self_use", "self use"),
    "hold": ("backup", "backup mode", "off_grid_backup"),
    "force_charge": ("eco_charge", "eco charge", "eco charge mode"),
    "force_export": ("eco_discharge", "eco discharge", "eco discharge mode"),
}

_DAYLIGHT_PV_THRESHOLD_KW = 0.3


def is_goodwe_dod_entity(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Return True if entity_id represents Depth-of-Discharge (DoD %) rather than Min SoC (%).

    GoodWe's `number.*_depth_of_discharge_on_grid` uses DoD (80% DoD == 20% Min SoC).
    """
    if not entity_id:
        return False
    eid_l = str(entity_id).strip().lower()
    if any(tok in eid_l for tok in ("depth_of_discharge", "discharge_depth", "_dod", "dod_")):
        return True
    st = hass.states.get(str(entity_id))
    if st is not None and st.attributes:
        fname = str(st.attributes.get("friendly_name") or "").strip().lower()
        if "depth of discharge" in fname or "discharge depth" in fname or "dod" in fname:
            return True
    return False


def clamp_entity_bounds(hass: HomeAssistant, entity_id: str | None, value: float) -> float:
    """Clamp numeric target to a Home Assistant number entity's reported min/max bounds."""
    out = float(value)
    if not entity_id:
        return out
    st = hass.states.get(str(entity_id))
    attrs = dict(st.attributes) if (st is not None and st.attributes) else {}
    for bound_key, fn in (("min", max), ("max", min)):
        b_val = attrs.get(bound_key)
        if b_val is not None:
            try:
                out = fn(float(b_val), out)
            except (ValueError, TypeError):
                pass
    return out


class GoodWeInverterAdapter(BaseHAEntityInverterAdapter):
    """Zero-touch inverter adapter for GoodWe ET/EH/ES/EM/BT/BH hybrids.

    Compatible simultaneously with:
    - Experimental GoodWe EMS integration (`mletenay/home-assistant-goodwe-inverter` /
      Predbat EMS setups using `select.*_ems_mode` + `number.*_ems_power_limit` in Watts)
    - Built-in Home Assistant GoodWe integration (`select.*_inverter_operation_mode` +
      `number.*_eco_mode_power` % + `number.*_eco_mode_soc` %)

    Automatically handles:
    - Inverted `Depth of Discharge (on-grid)` (`DoD = 100 - Min SoC`) on read, write & restore
    - Keeping `inverter_operation_mode = general` when EMS Mode is active so modes never clash
    - Daylight-safe (`charge_pv` / `buy_power`) vs. night (`charge_battery`) EMS option selection
    - PV-safe export (`discharge_pv` / `sell_power`) to avoid `discharge_battery` PV throttling
    - GoodWe's standard sign conventions (`+` battery = discharge, `+` grid = export)
    """

    adapter_id = INVERTER_BACKEND_GOODWE
    display_name = "GoodWe — Built-In & EMS (Auto-Detected)"
    platforms = _GOODWE_PLATFORMS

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
        """Return ordered Config Flow keys for GoodWe telemetry and control."""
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
                CONF_GOODWE_CONTROL_METHOD,
                CONF_GOODWE_EMS_MODE_ENTITY,
                CONF_GOODWE_EMS_POWER_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_GOODWE_ECO_POWER_ENTITY,
                CONF_GOODWE_ECO_SOC_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_GOODWE_RATED_POWER_KW,
            )
        )
        return tuple(keys)

    def _effective_control_method(self, config: dict[str, Any]) -> str:
        """Resolve active GoodWe control path: EMS Mode (direct Watts) > Eco / Operation Mode."""
        configured = str(config.get(CONF_GOODWE_CONTROL_METHOD) or GOODWE_CTRL_AUTO)
        if configured in (GOODWE_CTRL_EMS, GOODWE_CTRL_ECO):
            return configured
        if config.get(CONF_GOODWE_EMS_MODE_ENTITY) and config.get(CONF_GOODWE_EMS_POWER_ENTITY):
            return GOODWE_CTRL_EMS
        return GOODWE_CTRL_ECO

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any GoodWe EMS, Operation Mode, or DoD control entity is configured."""
        return any(
            config.get(k)
            for k in (
                CONF_GOODWE_EMS_MODE_ENTITY,
                CONF_GOODWE_EMS_POWER_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_GOODWE_ECO_POWER_ENTITY,
                CONF_GOODWE_ECO_SOC_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def _is_daylight_pv_active(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> bool:
        """Return True when live PV generation is significant (>= 0.3 kW)."""
        pv_kw = max(0.0, read_power_kw(hass, config.get(CONF_PV_POWER), default=0.0))
        return pv_kw >= _DAYLIGHT_PV_THRESHOLD_KW

    def resolve_ems_charge_option(
        self, hass: HomeAssistant, config: dict[str, Any], ems_mode_eid: str
    ) -> str | None:
        """Pick daylight-safe (`charge_pv` / `buy_power`) or night (`charge_battery`) EMS option."""
        key = (
            "force_charge_day"
            if self._is_daylight_pv_active(hass, config)
            else "force_charge_night"
        )
        return resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS[key])

    def _resolve_rated_power_kw(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> float:
        """Resolve inverter rated AC power (kW) used to convert target kW into Eco Mode %."""
        cfg_rated = config.get(CONF_GOODWE_RATED_POWER_KW)
        if cfg_rated is not None:
            try:
                val = float(cfg_rated)
                if 1.0 <= val <= 50.0:
                    return val
            except (ValueError, TypeError):
                pass
        ems_eid = config.get(CONF_GOODWE_EMS_POWER_ENTITY)
        if ems_eid:
            st = hass.states.get(str(ems_eid))
            max_w = (st.attributes if st and st.attributes else {}).get("max")
            if max_w is not None:
                try:
                    w = float(max_w)
                    if 1000.0 <= w <= 50000.0:
                        return round(w / 1000.0, 2)
                except (ValueError, TypeError):
                    pass
        return DEFAULT_GOODWE_RATED_POWER_KW

    def get_work_mode_entity_id(self, config: dict[str, Any]) -> str | None:
        """Return GoodWe EMS Mode select in EMS mode, otherwise Operation Mode select."""
        if self._effective_control_method(config) == GOODWE_CTRL_EMS:
            val = config.get(CONF_GOODWE_EMS_MODE_ENTITY)
            return str(val) if val else None
        val = config.get(CONF_WORK_MODE_ENTITY)
        return str(val) if val else None

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Verify GoodWe restored mode, EMS power limit, and inverted DoD / Min SoC."""
        if not super().verify_restored(hass, config, intent):
            return False
        ems_pwr_eid = config.get(CONF_GOODWE_EMS_POWER_ENTITY)
        if ems_pwr_eid and intent.restore_charge_limit is not None:
            if not self._is_entity_available(hass, str(ems_pwr_eid)):
                return False
            cur = read_float(hass, str(ems_pwr_eid))
            expected = self._compute_aligned_number_target(hass, str(ems_pwr_eid), float(intent.restore_charge_limit))
            if cur is None or abs(cur - expected) > 5.0:
                return False
        return True

    def read_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> float | None:
        """Read current hardware Minimum SoC (%), converting GoodWe DoD (100 - DoD) automatically."""
        eid = config.get(CONF_MIN_SOC_ENTITY)
        if not eid:
            return None
        raw = read_float(hass, str(eid))
        if raw is None or not (0.0 <= raw <= 100.0):
            return None
        if is_goodwe_dod_entity(hass, str(eid)):
            return round(max(0.0, min(100.0, 100.0 - float(raw))), 1)
        return round(float(raw), 1)

    def convert_min_soc_to_hw(
        self, hass: HomeAssistant, config: dict[str, Any], soc_pct: float
    ) -> float:
        """Convert desired Minimum SoC (%) into the raw value expected by GoodWe's entity."""
        eid = config.get(CONF_MIN_SOC_ENTITY)
        max_soc = float(max(10, min(100, self.capabilities.max_writable_reserve_soc)))
        clamped_soc = max(0.0, min(max_soc, float(soc_pct)))
        if eid and is_goodwe_dod_entity(hass, str(eid)):
            dod_val = max(0.0, min(100.0, 100.0 - clamped_soc))
            return float(int(round(clamp_entity_bounds(hass, str(eid), dod_val))))
        return float(int(round(clamp_entity_bounds(hass, str(eid) if eid else None, clamped_soc))))

    def compute_eco_power_pct(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        target_kw: float | None,
    ) -> int:
        """Scale target power (kW) into GoodWe Eco Mode power percentage (1–100%).

        Never returns 0% during an active charge/discharge intent to avoid GoodWe firmware
        behaviour where eco_mode_power=0 silently falls back to autonomous charging.
        """
        if target_kw is None or target_kw <= 0.0:
            return 100
        rated_kw = max(1.0, self._resolve_rated_power_kw(hass, config))
        pct = int(round((float(target_kw) / rated_kw) * 100.0))
        return max(1, min(100, pct))

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover GoodWe telemetry, EMS Mode controls, Operation/Eco Mode, and DoD."""
        candidates = collect_platform_candidates(hass, _GOODWE_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery SoC (%) and Battery Power (W — GoodWe reports +discharge / -charge)
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_state_of_charge", "battery_soc", "soc"),
            prefer=("battery_state_of_charge", "battery_soc"),
            exclude=("limit", "target", "eco", "min", "max", "dod", "depth", "health", "soh", *_EV_EXCLUDE),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_power", "pbattery"),
            prefer=("battery_power", "pbattery1"),
            exclude=("limit", "max", "min", "eco", "ems", "charge_power", "discharge_power", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            discovered[CONF_INVERT_BATTERY_POWER] = True

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_temperature", "battery_temp"),
            prefer=("battery_temperature",),
            exclude=("inverter", "radiator", "air", "ambient", "module", *_EV_EXCLUDE),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_volt_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_voltage", "vbattery"),
            prefer=("battery_voltage", "vbattery1"),
            exclude=("pv", "grid", "ac", "backup", "bus", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_volt_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_volt_eid

        bms_chg_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_charge_current_limit",
                "bms_charge_limit",
                "battery_charge_limit",
                "charge_current_limit",
            ),
            prefer=("battery_charge_current_limit", "bms_charge_limit"),
            exclude=("discharge", "voltage", "soc", "eco", "ems", *_EV_EXCLUDE),
        )
        if bms_chg_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_chg_eid

        bms_dis_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_discharge_current_limit",
                "bms_discharge_limit",
                "battery_discharge_limit",
                "discharge_current_limit",
            ),
            prefer=("battery_discharge_current_limit", "bms_discharge_limit"),
            exclude=("voltage", "soc", "dod", "depth", "eco", "ems", *_EV_EXCLUDE),
        )
        if bms_dis_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dis_eid

        # 2. Solar PV live total power & daily generation
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("pv_power", "ppv"),
            prefer=("pv_power", "ppv"),
            exclude=(
                "pv1",
                "pv2",
                "pv3",
                "pv4",
                "pv_1",
                "pv_2",
                "pv_3",
                "pv_4",
                "voltage",
                "current",
                "today",
                "total",
                "energy",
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
            include_any=("today_s_pv_generation", "today_pv_generation", "pv_generation_today", "e_day"),
            prefer=("today_s_pv_generation", "today_pv_generation", "e_day"),
            exclude=("total", "lifetime", "power", "load", "export", "import", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid Power (GoodWe reports +export / -import -> invert_grid_power=True)
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("on_grid_export_power", "active_power", "grid_power", "pgrid"),
            prefer=("on_grid_export_power", "active_power", "grid_power"),
            exclude=(
                "l1",
                "l2",
                "l3",
                "phase",
                "limit",
                "reactive",
                "apparent",
                "today",
                "total",
                "energy",
                "backup",
                "load",
                "house",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = True

        # Optional 3-phase grid & load sensors (GoodWe ET / BT 3-phase)
        grid_3p = match_three_phase_family(
            candidates,
            families=(
                ("active_power", "on_grid", "grid_power", "meter_active_power"),
            ),
            exclude=("limit", "reactive", "apparent", "voltage", "current", "backup", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in grid_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_GRID_POWER_L1] = grid_3p["l1"]
            discovered[CONF_GRID_POWER_L2] = grid_3p["l2"]
            discovered[CONF_GRID_POWER_L3] = grid_3p["l3"]
            discovered[CONF_INVERT_GRID_POWER] = True

        load_3p = match_three_phase_family(
            candidates,
            families=(
                ("house_consumption", "load"),
            ),
            exclude=("grid", "export", "import", "pv", "battery", "voltage", "current", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in load_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_PHASE_L1] = load_3p["l1"]
            discovered[CONF_PHASE_L2] = load_3p["l2"]
            discovered[CONF_PHASE_L3] = load_3p["l3"]

        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("house_consumption", "total_load", "load_power", "load"),
            prefer=("house_consumption", "total_load"),
            exclude=(
                "l1",
                "l2",
                "l3",
                "backup",
                "today",
                "total_load_energy",
                "energy",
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

        grid_imp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("today_s_energy_import", "today_energy_import", "energy_buy_today", "e_load_day"),
            prefer=("today_s_energy_import", "today_energy_import"),
            exclude=("total", "export", "sell", "pv", "battery", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_imp_day:
            discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_day

        grid_exp_day = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("today_s_energy_export", "today_energy_export", "energy_sell_today"),
            prefer=("today_s_energy_export", "today_energy_export"),
            exclude=("total", "import", "buy", "pv", "battery", "power", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if grid_exp_day:
            discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_day

        # 4. Experimental EMS Mode Controls (mletenay/home-assistant-goodwe-inverter — preferred when present)
        ems_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("ems_mode", "ems_power_mode"),
            prefer=("ems_mode",),
            exclude=("operation_mode", "eco", *_EV_EXCLUDE),
        )
        if ems_mode_eid:
            discovered[CONF_GOODWE_EMS_MODE_ENTITY] = ems_mode_eid

        ems_pwr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("ems_power_limit", "ems_power"),
            prefer=("ems_power_limit",),
            exclude=("eco", "export_limit", "grid_export", *_EV_EXCLUDE),
        )
        if ems_pwr_eid:
            discovered[CONF_GOODWE_EMS_POWER_ENTITY] = ems_pwr_eid
            st = hass.states.get(ems_pwr_eid)
            max_w = (st.attributes if st and st.attributes else {}).get("max")
            if max_w is not None:
                try:
                    w = float(max_w)
                    if 1000.0 <= w <= 50000.0:
                        discovered[CONF_GOODWE_RATED_POWER_KW] = round(w / 1000.0, 2)
                except (ValueError, TypeError):
                    pass

        # 5. Built-In Operation Mode & Eco Power / SoC Controls
        op_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("inverter_operation_mode", "operation_mode", "work_mode"),
            prefer=("inverter_operation_mode", "operation_mode"),
            exclude=("ems", "grid_export", "safety", *_EV_EXCLUDE),
        )
        if op_mode_eid:
            discovered[CONF_WORK_MODE_ENTITY] = op_mode_eid

        eco_pwr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("eco_mode_power",),
            prefer=("eco_mode_power",),
            exclude=("ems", "export_limit", *_EV_EXCLUDE),
        )
        if eco_pwr_eid:
            discovered[CONF_GOODWE_ECO_POWER_ENTITY] = eco_pwr_eid

        eco_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("eco_mode_soc",),
            prefer=("eco_mode_soc",),
            exclude=("dod", "depth", *_EV_EXCLUDE),
        )
        if eco_soc_eid:
            discovered[CONF_GOODWE_ECO_SOC_ENTITY] = eco_soc_eid

        # 6. Depth of Discharge (On-Grid) — explicitly excludes Backup / Off-Grid DoD!
        dod_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("depth_of_discharge_on_grid", "depth_of_discharge", "discharge_depth"),
            prefer=("depth_of_discharge_on_grid", "depth_of_discharge"),
            exclude=("backup", "off_grid", "offline", "holding", "upper", *_EV_EXCLUDE),
        )
        if dod_eid:
            discovered[CONF_MIN_SOC_ENTITY] = dod_eid

        if ems_mode_eid and ems_pwr_eid:
            discovered[CONF_GOODWE_CONTROL_METHOD] = GOODWE_CTRL_EMS
        else:
            discovered[CONF_GOODWE_CONTROL_METHOD] = GOODWE_CTRL_AUTO

        return discovered

    async def _async_apply_goodwe_min_soc(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        soc_pct: float | None,
        actions: list[str],
    ) -> bool:
        """Write Minimum SoC (%) to GoodWe, translating to DoD (100 - SoC) when DoD entity mapped."""
        eid = config.get(CONF_MIN_SOC_ENTITY)
        if soc_pct is None or not eid:
            return False
        hw_val = self.convert_min_soc_to_hw(hass, config, float(soc_pct))
        ok, _ = await self._async_set_number(
            hass, str(eid), hw_val, step_override=1.0, tolerance=0.5
        )
        if ok:
            if is_goodwe_dod_entity(hass, str(eid)):
                actions.append(f"dod={int(round(hw_val))}% (min_soc={int(round(100.0 - hw_val))}%)")
            else:
                actions.append(f"min_soc={int(round(hw_val))}%")
        return ok

    async def _async_ensure_general_op_mode_for_ems(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        actions: list[str],
    ) -> None:
        """Keep GoodWe inverter_operation_mode in 'general' so EMS commands never clash with Eco/Backup."""
        op_mode_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "")
        if not op_mode_eid:
            return
        gen_opt = resolve_select_option(hass, op_mode_eid, _GOODWE_OP_OPTIONS["self_use"])
        if not gen_opt:
            return
        ok, changed = await self._async_set_select(hass, op_mode_eid, gen_opt)
        if ok and changed:
            actions.append(f"op_mode={gen_opt}")

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute abstract GridIQ intent via GoodWe EMS Mode or Operation/Eco Mode."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the GoodWe adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — no GoodWe control entities configured."
                ),
            )

        method = self._effective_control_method(config)
        if method == GOODWE_CTRL_EMS and config.get(CONF_GOODWE_EMS_MODE_ENTITY):
            return await self._async_execute_ems_mode(hass, config, intent)
        return await self._async_execute_eco_mode(hass, config, intent)

    async def _async_execute_ems_mode(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute intent using GoodWe Experimental EMS Mode (direct Watts, zero EEPROM wear)."""
        ems_mode_eid = str(config.get(CONF_GOODWE_EMS_MODE_ENTITY) or "")
        ems_pwr_eid = str(config.get(CONF_GOODWE_EMS_POWER_ENTITY) or "")
        actions: list[str] = []
        any_ok = False

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if intent.intent == InverterIntentType.SELF_USE:
                await self._async_ensure_general_op_mode_for_ems(hass, config, actions)
            if intent.intent != InverterIntentType.SAFE_PARK or intent.restore_work_mode:
                opt = (
                    intent.restore_work_mode
                    if intent.intent == InverterIntentType.SAFE_PARK
                    else resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["self_use"])
                )
                if opt:
                    ok, _ = await self._async_set_select(hass, ems_mode_eid, opt)
                    if ok:
                        actions.append(f"ems_mode={opt}")
                        any_ok = True
            if ems_pwr_eid and intent.restore_charge_limit is not None:
                ok, changed = await self._async_restore_raw_limit(
                    hass, ems_pwr_eid, intent.restore_charge_limit
                )
                if ok and changed:
                    actions.append(f"ems_power_restored={int(round(intent.restore_charge_limit))}W")
                any_ok = any_ok or ok
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_ems_self_use" if any_ok else "goodwe_ems_failed",
                decision_summary=intent.reason or f"GoodWe EMS Auto ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_EMS, "actions": actions},
            )

        # Active EMS control intents require inverter_operation_mode == general to avoid clashes
        await self._async_ensure_general_op_mode_for_ems(hass, config, actions)

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if ems_pwr_eid:
                ok, _ = await self._async_set_number(hass, ems_pwr_eid, 0.0, tolerance=5.0)
                if ok:
                    actions.append("ems_power=0W")
                    any_ok = True
            opt = resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["hold"])
            if opt:
                ok, _ = await self._async_set_select(hass, ems_mode_eid, opt)
                if ok:
                    actions.append(f"ems_mode={opt}")
                    any_ok = True
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_ems_hold" if any_ok else "goodwe_ems_failed",
                decision_summary=intent.reason or f"GoodWe EMS Standby ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_EMS, "actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            target_kw = (
                float(intent.target_power_kw)
                if intent.target_power_kw is not None and intent.target_power_kw > 0.0
                else (
                    float(intent.max_charge_rate_kw)
                    if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0
                    else self._resolve_rated_power_kw(hass, config)
                )
            )
            target_w = round(target_kw * 1000.0)
            if ems_pwr_eid:
                # 100 W deadband protects GoodWe Flash/EEPROM from minor power ripples
                ok, _ = await self._async_set_number(hass, ems_pwr_eid, target_w, tolerance=100.0)
                if ok:
                    actions.append(f"ems_power={int(target_w)}W")
                    any_ok = True
            opt = self.resolve_ems_charge_option(hass, config, ems_mode_eid)
            if opt:
                ok, _ = await self._async_set_select(hass, ems_mode_eid, opt)
                if ok:
                    actions.append(f"ems_mode={opt}")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_ems_charge" if any_ok else "goodwe_ems_failed",
                decision_summary=intent.reason or f"GoodWe EMS Charge ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_EMS, "actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            target_kw = (
                float(intent.target_power_kw)
                if intent.target_power_kw is not None and intent.target_power_kw > 0.0
                else (
                    float(intent.max_export_rate_kw)
                    if intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0
                    else self._resolve_rated_power_kw(hass, config)
                )
            )
            if config.get(CONF_HOME_POWER) or config.get(CONF_PHASE_L1) or config.get(CONF_PHASE_L2) or config.get(CONF_PHASE_L3):
                tel = self.read_telemetry(hass, config)
                net_house_kw = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
                target_kw = round((target_kw + net_house_kw) / 0.95, 3)
            target_w = round(target_kw * 1000.0)
            if ems_pwr_eid:
                # 100 W deadband protects GoodWe Flash/EEPROM from minor power ripples
                ok, _ = await self._async_set_number(hass, ems_pwr_eid, target_w, tolerance=100.0)
                if ok:
                    actions.append(f"ems_power={int(target_w)}W")
                    any_ok = True
            opt = resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["force_export"])
            if opt:
                ok, _ = await self._async_set_select(hass, ems_mode_eid, opt)
                if ok:
                    actions.append(f"ems_mode={opt}")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_ems_export" if any_ok else "goodwe_ems_failed",
                decision_summary=intent.reason or f"GoodWe EMS Export ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_EMS, "actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled GoodWe EMS intent: {intent.intent}",
        )

    async def _async_execute_eco_mode(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute intent via built-in GoodWe Operation Mode + Eco Power (%) + Eco SoC (%)."""
        op_mode_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "")
        eco_pwr_eid = str(config.get(CONF_GOODWE_ECO_POWER_ENTITY) or "")
        eco_soc_eid = str(config.get(CONF_GOODWE_ECO_SOC_ENTITY) or "")
        ems_mode_eid = str(config.get(CONF_GOODWE_EMS_MODE_ENTITY) or "")
        actions: list[str] = []
        any_ok = False
        # If mletenay EMS entity is also present while Operation/Eco mode is forced,
        # keep ems_mode in auto so EMS commands do not override Operation Mode.
        if ems_mode_eid and intent.intent != InverterIntentType.SAFE_PARK:
            auto_opt = resolve_select_option(hass, ems_mode_eid, _GOODWE_EMS_OPTIONS["self_use"])
            if auto_opt:
                ok_ems, chg_ems = await self._async_set_select(hass, ems_mode_eid, auto_opt)
                if ok_ems and chg_ems:
                    actions.append(f"ems_mode={auto_opt}")

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if op_mode_eid and (intent.intent != InverterIntentType.SAFE_PARK or intent.restore_work_mode):
                opt = (
                    intent.restore_work_mode
                    if intent.intent == InverterIntentType.SAFE_PARK
                    else resolve_select_option(hass, op_mode_eid, _GOODWE_OP_OPTIONS["self_use"])
                )
                if opt:
                    ok, _ = await self._async_set_select(hass, op_mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_general_applied" if any_ok else "no_matching_control",
                decision_summary=intent.reason or f"GoodWe General Mode ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_ECO, "actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if op_mode_eid:
                opt = resolve_select_option(hass, op_mode_eid, _GOODWE_OP_OPTIONS["hold"])
                if opt:
                    ok, _ = await self._async_set_select(hass, op_mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_backup_hold" if any_ok else "no_hold_control",
                decision_summary=intent.reason or f"GoodWe Backup Hold ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_ECO, "actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            if eco_soc_eid:
                target_soc = float(
                    intent.target_soc_pct if intent.target_soc_pct is not None else 100.0
                )
                target_soc = max(10.0, min(100.0, target_soc))
                ok, _ = await self._async_set_number(
                    hass, eco_soc_eid, target_soc, step_override=1.0, tolerance=0.5
                )
                if ok:
                    actions.append(f"eco_soc={int(round(target_soc))}%")
                    any_ok = True
            if eco_pwr_eid:
                pct = self.compute_eco_power_pct(hass, config, intent.target_power_kw)
                ok, _ = await self._async_set_number(
                    hass, eco_pwr_eid, float(pct), step_override=1.0, tolerance=0.5
                )
                if ok:
                    actions.append(f"eco_power={pct}%")
                    any_ok = True
            if op_mode_eid:
                opt = resolve_select_option(hass, op_mode_eid, _GOODWE_OP_OPTIONS["force_charge"])
                if opt:
                    ok, _ = await self._async_set_select(hass, op_mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_eco_charge" if any_ok else "no_charge_control",
                decision_summary=intent.reason or f"GoodWe Eco Charge ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_ECO, "actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            any_ok = await self._async_apply_goodwe_min_soc(
                hass, config, intent.target_soc_pct, actions
            ) or any_ok
            if eco_pwr_eid:
                pct = self.compute_eco_power_pct(hass, config, intent.target_power_kw)
                ok, _ = await self._async_set_number(
                    hass, eco_pwr_eid, float(pct), step_override=1.0, tolerance=0.5
                )
                if ok:
                    actions.append(f"eco_power={pct}%")
                    any_ok = True
            if op_mode_eid:
                opt = resolve_select_option(hass, op_mode_eid, _GOODWE_OP_OPTIONS["force_export"])
                if opt:
                    ok, _ = await self._async_set_select(hass, op_mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="goodwe_eco_discharge" if any_ok else "no_export_control",
                decision_summary=intent.reason or f"GoodWe Eco Discharge ({', '.join(actions)})",
                details={"control_method": GOODWE_CTRL_ECO, "actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled GoodWe Eco intent: {intent.intent}",
        )
