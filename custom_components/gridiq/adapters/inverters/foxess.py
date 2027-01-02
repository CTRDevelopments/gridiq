"""Zero-touch FoxESS Local Modbus adapter (`nathanmarlor/foxess_modbus` — no cloud)."""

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
    CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_FOX_RATED_POWER_KW,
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
    DEFAULT_FOX_RATED_POWER_KW,
    INVERTER_BACKEND_FOXESS,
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
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

_FOXESS_PLATFORMS: tuple[str, ...] = ("foxess_modbus",)
_HV_NOMINAL_BATTERY_V = 200.0  # FoxESS EP/ECS/EQ stacks are high-voltage (~100–400 V), NOT 51.2 V
_FOX_MIN_RESERVE_SOC = 10.0
_FOX_MAX_RESERVE_SOC = 98.0  # Safe reserve clamp across H1/H3/KH/H3-Pro firmware


def _match_select_option(options: list[str], preferred: tuple[str, ...]) -> str | None:
    """Case/punctuation-insensitive match against a select entity's exact available options."""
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


class FoxESSInverterAdapter(BaseHAEntityInverterAdapter):
    """Zero-touch local adapter for FoxESS Hybrid/AC inverters via `foxess_modbus` (RS485 or Direct LAN TCP).

    Covers FoxESS H1 (incl. AC1, AIO-H1, G2), P1, H3 (incl. AC3, AIO-H3), H3 PRO, H3 Smart,
    KH (KH7–KH10.5), and EVO series through `nathanmarlor/foxess_modbus` with zero cloud dependency.

    Key hardware & firmware safety invariants:
    - Auto-aligns polarity for `invbatpower` (+discharging / -charging -> invert for GridIQ)
      and signed `grid_ct` (+export / -import -> invert for GridIQ), while preferring unsigned
      split `grid_consumption` / `feed_in` sensors when exposed cleanly.
    - Uses live `invbatvolt` (20–800 V range) with a 200 V high-voltage fallback (never 51.2 V)
      when converting target kW to `max_charge_current` / `max_discharge_current` (Amps).
    - Prefers `force_charge_power` / `force_discharge_power` (W/kW) over amp sliders when exposed.
    - Clamps `min_soc_on_grid` writes to `[10%, 98%]` and `max_soc` writes to `[10%, 100%]`.
    - Implements PV-safe `HOLD_BATTERY` using `Back-up` work mode (and optional `0` discharge
      limit) so solar PV continues charging the battery while battery discharge to house/grid halts.
    - Supports optional `foxess_modbus.update_charge_period` (when an inverter device ID is
      configured) using single-day `00:00`–`23:59` windows (FoxESS charge periods cannot straddle
      midnight), disabling it cleanly on `SELF_USE` / `FORCE_EXPORT` / `SAFE_PARK`.
    """

    adapter_id = INVERTER_BACKEND_FOXESS
    display_name = "FoxESS — Local Modbus (H1 / H3 / AIO / KH / Pro / Smart, No Cloud)"
    platforms = _FOXESS_PLATFORMS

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
        self._charge_period_active: bool = False
        self._orig_max_soc: float | None = None

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect FoxESS only when `foxess_modbus` entities exist in Home Assistant."""
        try:
            states = hass.states.async_all()
        except Exception:  # noqa: BLE001
            return False

        for st in states:
            if get_entity_platform(hass, st.entity_id) == "foxess_modbus":
                return True
        return False

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for FoxESS telemetry, modes, SoC & power/current limits."""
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
                CONF_MIN_SOC_ENTITY,
                CONF_FOX_MAX_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
                CONF_FOX_RATED_POWER_KW,
            ]
        )
        return tuple(keys)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            str(config.get(k) or "").strip()
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_FOX_MAX_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Report live FoxESS capabilities based on configured control entities."""
        has_mode = bool(config.get(CONF_WORK_MODE_ENTITY))
        has_chg = has_mode or bool(
            config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
            or config.get(CONF_FOX_MAX_SOC_ENTITY)
            or config.get(CONF_FOX_CHARGE_PERIOD_INVERTER_ID)
        )
        has_exp = has_mode or bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY))
        has_hold = has_mode or bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY))
        has_min = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_exp,
            supports_direct_charge_kw=has_chg,
            supports_hold_mode=has_hold,
            supports_min_soc_write=has_min,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            min_soc_step_pct=1,
            max_writable_reserve_soc=98,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover `foxess_modbus` telemetry, sign polarity, modes, SoC bounds & limits."""
        found: dict[str, Any] = {}
        cands = collect_platform_candidates(hass, _FOXESS_PLATFORMS)
        if not cands:
            return found

        # 1. Core Battery Telemetry
        soc = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_soc", "bat_soc", "soc"),
            prefer=("battery_soc",),
            exclude=("min", "max", "reserve", "cutoff", "on_grid", "power", "voltage", "temp", "kwh", "today", "total"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        batt_pwr = match_best_entity(
            cands,
            domain="sensor",
            include_any=("invbatpower", "battery_power"),
            prefer=("invbatpower", "battery_power"),
            exclude=("charge_power", "discharge_power", "force_charge", "force_discharge", "today", "total", "kwh", "limit"),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr:
            found[CONF_BATTERY_POWER] = batt_pwr
            # `foxess_modbus` `invbatpower` is signed +discharging / -charging -> invert for GridIQ (+charging)
            if "invbatpower" in batt_pwr.lower() or "foxess_modbus" in batt_pwr.lower():
                found[CONF_INVERT_BATTERY_POWER] = True

        batt_temp = match_best_entity(
            cands,
            domain="sensor",
            include_any=("battery_temp", "bat_temp", "bms_temp"),
            prefer=("battery_temp",),
            exclude=("inverter", "ambient", "internal", "heatsink", "boost", "radiator", "min", "max"),
            device_classes=("temperature",),
        )
        if batt_temp:
            found[CONF_BATTERY_TEMP] = batt_temp

        batt_v = match_best_entity(
            cands,
            domain="sensor",
            include_any=("invbatvolt", "battery_voltage", "bat_volt"),
            prefer=("invbatvolt", "battery_voltage"),
            exclude=("pv", "grid", "eps", "rvolt", "svolt", "tvolt", "cell"),
            device_classes=("voltage",),
        )
        if batt_v:
            found[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v

        # 2. Solar PV Telemetry
        pv_pwr = match_best_entity(
            cands,
            domain="sensor",
            include_any=("pv_power_now", "pv_power", "solar_power"),
            prefer=("pv_power_now", "pv_power"),
            exclude=("pv1", "pv2", "pv3", "pv4", "string", "voltage", "current", "today", "total", "kwh", "limit"),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr:
            found[CONF_PV_POWER] = pv_pwr

        pv_daily = match_best_entity(
            cands,
            domain="sensor",
            include_any=("solar_energy_today", "pv_energy_today", "yield_today"),
            prefer=("solar_energy_today",),
            exclude=("total", "lifetime", "power", "pv1", "pv2", "pv3", "pv4"),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily:
            found[CONF_PV_DAILY] = pv_daily

        # 3. Grid & Load Telemetry (3-phase R/S/T, signed grid_ct, or split grid_consumption/feed_in)
        g_3p = match_three_phase_family(
            cands,
            families=(("meter_power",), ("grid_ct",), ("grid_power",)),
            exclude=("voltage", "current", "frequency", "today", "total", "energy", "meter2"),
            require_power=True,
        )
        if len(g_3p) == 3:
            found[CONF_GRID_POWER_L1] = g_3p["l1"]
            found[CONF_GRID_POWER_L2] = g_3p["l2"]
            found[CONF_GRID_POWER_L3] = g_3p["l3"]
            # FoxESS signed Meter Power R/S/T & Grid CT read +export / -import -> invert for GridIQ
            if any(tok in g_3p["l1"].lower() for tok in ("meter_power", "grid_ct")):
                found[CONF_INVERT_GRID_POWER] = True
        else:
            imp_pwr = match_best_entity(
                cands,
                domain="sensor",
                include_any=("grid_consumption",),
                exclude=("energy", "today", "total", "kwh", "_r", "_s", "_t", "meter2"),
                device_classes=("power",),
                require_power=True,
            )
            exp_pwr = match_best_entity(
                cands,
                domain="sensor",
                include_any=("feed_in",),
                exclude=("energy", "today", "total", "kwh", "_r", "_s", "_t", "meter2"),
                device_classes=("power",),
                require_power=True,
            )
            if imp_pwr or exp_pwr:
                if imp_pwr:
                    found[CONF_GRID_IMPORT_POWER] = imp_pwr
                if exp_pwr:
                    found[CONF_GRID_EXPORT_POWER] = exp_pwr
            else:
                grid_ct = match_best_entity(
                    cands,
                    domain="sensor",
                    include_any=("grid_ct", "meter_power", "grid_power"),
                    prefer=("grid_ct", "grid_power"),
                    exclude=("voltage", "current", "frequency", "today", "total", "energy", "meter2", "_r", "_s", "_t"),
                    device_classes=("power",),
                    require_power=True,
                )
                if grid_ct:
                    found[CONF_GRID_POWER] = grid_ct
                    # FoxESS `grid_ct` / `meter_power` HA sensors expose +export / -import -> invert for GridIQ
                    if any(tok in grid_ct.lower() for tok in ("grid_ct", "meter_power")):
                        found[CONF_INVERT_GRID_POWER] = True

        p_3p = match_three_phase_family(
            cands,
            families=(("load_power",),),
            exclude=("voltage", "current", "today", "total", "energy"),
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
                include_any=("load_power", "house_load", "home_power"),
                prefer=("load_power",),
                exclude=("today", "total", "kwh", "energy", "_r", "_s", "_t", "eps"),
                device_classes=("power",),
                require_power=True,
            )
            if home_pwr:
                found[CONF_HOME_POWER] = home_pwr

        imp_day = match_best_entity(
            cands,
            domain="sensor",
            include_any=("grid_consumption_energy_today", "grid_consumption_today", "grid_import_today"),
            exclude=("total", "lifetime", "power"),
            device_classes=("energy",),
            require_energy=True,
        )
        if imp_day:
            found[CONF_GRID_IMPORT_DAILY] = imp_day

        exp_day = match_best_entity(
            cands,
            domain="sensor",
            include_any=("feed_in_energy_today", "feed_in_today", "grid_export_today"),
            exclude=("total", "lifetime", "power"),
            device_classes=("energy",),
            require_energy=True,
        )
        if exp_day:
            found[CONF_GRID_EXPORT_DAILY] = exp_day

        # 4. Work Mode, Reserve SoC & Max SoC Controls
        work_mode = match_best_entity(
            cands,
            domain="select",
            include_any=("work_mode", "manual_work_mode"),
            prefer=("work_mode",),
            exclude=("charge_period", "schedule", "scheduler"),
        )
        if work_mode:
            found[CONF_WORK_MODE_ENTITY] = work_mode

        min_soc = match_best_entity(
            cands,
            domain="number",
            include_any=("min_soc_on_grid", "min_soc"),
            prefer=("min_soc_on_grid",),
            exclude=("max_soc", "off_grid", "eps", "charge_period", "cutoff"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        max_soc = match_best_entity(
            cands,
            domain="number",
            include_any=("max_soc",),
            exclude=("min_soc", "off_grid", "eps", "charge_period"),
        )
        if max_soc:
            found[CONF_FOX_MAX_SOC_ENTITY] = max_soc

        # 5. Power / Current Limits (prefer explicit force_charge_power / force_discharge_power W/kW over A sliders)
        chg_lim = match_best_entity(
            cands,
            domain="number",
            include_any=("force_charge_power",),
            exclude=("discharge", "soc", "time", "period"),
        ) or match_best_entity(
            cands,
            domain="number",
            include_any=("max_charge_current", "charge_power_limit"),
            exclude=("discharge", "soc", "time", "period", "bms"),
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands,
            domain="number",
            include_any=("force_discharge_power",),
            exclude=("charge", "soc", "time", "period"),
        ) or match_best_entity(
            cands,
            domain="number",
            include_any=("max_discharge_current", "discharge_power_limit"),
            exclude=("soc", "time", "period", "bms", "min_soc"),
        )
        if dis_lim:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

        exp_lim = match_best_entity(
            cands,
            domain="number",
            include_any=("export_power_limit", "export_limit", "grid_export_limit"),
            exclude=("charge", "discharge", "soc", "time", "period", "import"),
        )
        if exp_lim:
            found[CONF_EXPORT_LIMIT_ENTITY] = exp_lim

        return found

    @staticmethod
    def has_numeric_export_limit(config: dict[str, Any]) -> str:
        """Return configured numeric FoxESS export_power_limit entity_id, or empty string."""
        eid = str(config.get(CONF_EXPORT_LIMIT_ENTITY) or "").strip()
        if eid and eid.split(".", 1)[0] in ("number", "input_number"):
            return eid
        return ""

    def resolve_restore_limit_val(
        self,
        hass: HomeAssistant,
        lim_eid: str,
        raw_restore: Any,
        *,
        allow_max_lift: bool,
        only_if_zero: bool = True,
    ) -> float | None:
        """Return aligned value to restore a FoxESS charge/discharge limit entity, or None."""
        if not lim_eid:
            return None
        if raw_restore is not None:
            return float(self._compute_aligned_number_target(hass, lim_eid, float(raw_restore)))
        if allow_max_lift:
            curr_val = read_float(hass, lim_eid)
            st = hass.states.get(lim_eid)
            max_attr = (st.attributes if st and st.attributes else {}).get("max")
            if curr_val is not None and max_attr is not None:
                try:
                    max_val = float(max_attr)
                    if max_val > 0.1 and (
                        (curr_val <= 0.1) if only_if_zero else (curr_val < max_val - 0.1)
                    ):
                        return float(self._compute_aligned_number_target(hass, lim_eid, max_val))
                except (ValueError, TypeError):
                    pass
        return None

    def resolve_restore_export_limit_val(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        exp_eid: str,
        raw_restore: Any,
        *,
        max_export_rate_kw: float | None,
        allow_max_lift: bool,
    ) -> float | None:
        """Return value to restore FoxESS numeric export_power_limit cleanly (respecting DNO ceiling)."""
        if not exp_eid:
            return None
        if raw_restore is not None:
            return float(self._compute_aligned_number_target(hass, exp_eid, float(raw_restore)))
        if allow_max_lift:
            curr_val = read_float(hass, exp_eid)
            st = hass.states.get(exp_eid)
            max_attr = (st.attributes if st and st.attributes else {}).get("max")
            try:
                max_val = float(max_attr) if max_attr is not None else None
            except (ValueError, TypeError):
                max_val = None
            if max_export_rate_kw is not None and float(max_export_rate_kw) > 0.0:
                target_u, _ = self.convert_kw_to_entity_units(hass, config, exp_eid, float(max_export_rate_kw))
                if max_val is not None:
                    target_u = min(target_u, max_val)
            else:
                target_u = max_val
            if curr_val is not None and target_u is not None and curr_val < (target_u - 0.1):
                return float(self._compute_aligned_number_target(hass, exp_eid, target_u))
        return None

    def resolve_force_charge_kw(self, config: dict[str, Any], intent: InverterIntent) -> float:
        """Resolve FoxESS FORCE_CHARGE target kW (target -> max_charge_rate_kw -> rated kW)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            return float(intent.target_power_kw)
        if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            return float(intent.max_charge_rate_kw)
        return float(config.get(CONF_FOX_RATED_POWER_KW) or DEFAULT_FOX_RATED_POWER_KW)

    def resolve_force_export_targets(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
        """Resolve ((exp_val, exp_tol), (dis_val, dis_tol)) for FoxESS FORCE_EXPORT."""
        exp_eid = self.has_numeric_export_limit(config)
        dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
            target_kw = float(intent.max_export_rate_kw)
        else:
            target_kw = float(config.get(CONF_FOX_RATED_POWER_KW) or DEFAULT_FOX_RATED_POWER_KW)

        if exp_eid:
            if intent.restore_export_limit is not None:
                try:
                    dno_raw = float(intent.restore_export_limit)
                    st_e = hass.states.get(exp_eid)
                    u_e = str((st_e.attributes if st_e else {}).get("unit_of_measurement") or "").strip().lower()
                    dno_kw = (dno_raw / 1000.0) if (u_e == "w" or (not u_e and dno_raw > 100.0)) else dno_raw
                    if dno_kw > 0.0:
                        target_kw = min(target_kw, dno_kw)
                except (ValueError, TypeError):
                    pass
            if intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
                target_kw = min(target_kw, float(intent.max_export_rate_kw))
            exp_val, exp_tol = self.convert_kw_to_entity_units(hass, config, exp_eid, target_kw)
            dis_lift = self.resolve_restore_limit_val(
                hass, dis_eid, intent.restore_discharge_limit, allow_max_lift=True, only_if_zero=False
            )
            return (exp_val, exp_tol), ((dis_lift, 0.5) if dis_lift is not None else None)

        gross_dis_kw = target_kw
        if config.get(CONF_HOME_POWER) or config.get(CONF_PHASE_L1) or config.get(CONF_PHASE_L2) or config.get(CONF_PHASE_L3):
            tel = self.read_telemetry(hass, config)
            net_house_kw = max(0.0, float(tel.home_power_kw) - max(0.0, float(tel.pv_power_kw)))
            gross_dis_kw = round((target_kw + net_house_kw) / 0.95, 3)
        if not dis_eid:
            return None, None
        return None, self.convert_kw_to_entity_units(hass, config, dis_eid, gross_dis_kw)

    def convert_kw_to_entity_units(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        entity_id: str,
        target_kw: float,
    ) -> tuple[float, float]:
        """Convert kW to native FoxESS entity units (W, kW, A via HV invbatvolt, or %) and return (value, deadband)."""
        st = hass.states.get(entity_id)
        attrs = (st.attributes or {}) if st else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        max_attr = attrs.get("max")
        rated_kw = max(
            1.0, float(config.get(CONF_FOX_RATED_POWER_KW) or DEFAULT_FOX_RATED_POWER_KW)
        )
        eid_low = entity_id.lower()

        if unit == "w" or (not unit and max_attr is not None and float(max_attr) >= 500.0):
            return round(max(0.0, target_kw) * 1000.0, 0), 75.0
        if unit == "kw":
            return round(max(0.0, target_kw), 2), 0.075
        if unit == "a" or "current" in eid_low:
            v_eid = str(config.get(CONF_BATTERY_VOLTAGE_ENTITY) or "").strip()
            batt_v = read_float(hass, v_eid) if v_eid else None
            eff_v = batt_v if (batt_v is not None and 20.0 <= batt_v <= 800.0) else _HV_NOMINAL_BATTERY_V
            amps = max(0.0, (target_kw * 1000.0) / eff_v)
            return round(amps, 1), 1.0
        if unit == "%":
            pct = max(0.0, min(100.0, (target_kw / rated_kw) * 100.0))
            return round(pct, 0), 2.0
        return round(max(0.0, target_kw) * 1000.0, 0), 75.0

    async def _async_select_mode(
        self,
        hass: HomeAssistant,
        mode_eid: str,
        preferred: tuple[str, ...],
        actions: list[str],
    ) -> bool:
        if not mode_eid:
            return False
        st = hass.states.get(mode_eid)
        options = [str(o) for o in ((st.attributes or {}).get("options") or [])] if st else []
        opt = _match_select_option(options, preferred) or preferred[0]
        ok, changed = await self._async_set_select(hass, mode_eid, opt)
        if ok and changed:
            actions.append(f"work_mode={opt}")
        return ok

    async def _async_update_charge_period(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        *,
        enable_force_charge: bool,
        enable_charge_from_grid: bool,
        start_hhmm: str,
        end_hhmm: str,
        actions: list[str],
    ) -> bool:
        """Optionally invoke `foxess_modbus.update_charge_period` if user mapped an inverter ID."""
        inv_id = str(config.get(CONF_FOX_CHARGE_PERIOD_INVERTER_ID) or "").strip()
        if not inv_id:
            return False
        if not hass.services.has_service("foxess_modbus", "update_charge_period"):
            return False
        try:
            await hass.services.async_call(
                "foxess_modbus",
                "update_charge_period",
                {
                    "inverter": inv_id,
                    "charge_period": 1,
                    "enable_force_charge": bool(enable_force_charge),
                    "enable_charge_from_grid": bool(enable_charge_from_grid),
                    "start": start_hhmm,
                    "end": end_hhmm,
                },
                blocking=True,
            )
            self._charge_period_active = bool(enable_force_charge)
            actions.append(
                f"charge_period1={'on' if enable_force_charge else 'off'}"
            )
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ FoxESS: update_charge_period failed for %s: %s", inv_id, err)
            return False

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute abstract GridIQ intent via `foxess_modbus` local entities & optional charge period."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the FoxESS adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — FoxESS integration has no writable "
                    "control entities configured."
                ),
            )

        mode_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        max_soc_eid = str(config.get(CONF_FOX_MAX_SOC_ENTITY) or "").strip()
        chg_lim = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        exp_lim = self.has_numeric_export_limit(config)
        actions: list[str] = []
        any_ok = False

        async def _restore_fox_export_limit(allow_lift: bool) -> None:
            nonlocal any_ok
            if not exp_lim or intent.pv_curtailment_active:
                return
            rest_e = self.resolve_restore_export_limit_val(
                hass, config, exp_lim, intent.restore_export_limit,
                max_export_rate_kw=intent.max_export_rate_kw, allow_max_lift=allow_lift,
            )
            if rest_e is not None:
                ok_e, chg_e = await self._async_set_number(hass, exp_lim, rest_e, tolerance=50.0 if rest_e > 100.0 else 0.05)
                if ok_e and chg_e:
                    actions.append(f"exp_lim={rest_e:g}")
                any_ok = any_ok or ok_e

        # ------------------------------------------------------------------
        # 1. SELF_USE & SAFE_PARK
        # ------------------------------------------------------------------
        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if self._charge_period_active or intent.intent == InverterIntentType.SAFE_PARK:
                ok_cp = await self._async_update_charge_period(
                    hass,
                    config,
                    enable_force_charge=False,
                    enable_charge_from_grid=False,
                    start_hhmm="00:00",
                    end_hhmm="00:00",
                    actions=actions,
                )
                any_ok = any_ok or ok_cp

            if mode_eid:
                if intent.intent == InverterIntentType.SAFE_PARK:
                    if intent.restore_work_mode:
                        ok, _ = await self._async_set_select(hass, mode_eid, intent.restore_work_mode)
                        if ok:
                            actions.append(f"mode={intent.restore_work_mode}")
                            any_ok = True
                else:
                    ok = await self._async_select_mode(
                        hass, mode_eid, ("Self Use", "Self-Use", "SelfUse"), actions
                    )
                    any_ok = any_ok or ok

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
                    # Recover automatically if prior HOLD_BATTERY zeroed discharge limit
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

            await _restore_fox_export_limit(allow_lift=(intent.intent == InverterIntentType.SELF_USE))

            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(_FOX_MIN_RESERVE_SOC, min(_FOX_MAX_RESERVE_SOC, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"min_soc={int(round(clamped))}%")
                any_ok = any_ok or ok

            if max_soc_eid and intent.intent == InverterIntentType.SAFE_PARK:
                restore_mx = None
                if isinstance(intent.restore_extras, dict) and max_soc_eid in intent.restore_extras:
                    try:
                        restore_mx = float(intent.restore_extras[max_soc_eid])
                    except (ValueError, TypeError):
                        restore_mx = None
                elif intent.restore_extras is None and self._orig_max_soc is not None:
                    restore_mx = float(self._orig_max_soc)
                if restore_mx is not None:
                    ok, changed = await self._async_set_number(
                        hass, max_soc_eid, restore_mx, step_override=1.0, tolerance=0.5
                    )
                    if ok:
                        self._orig_max_soc = None
                        if changed:
                            actions.append(f"max_soc={int(round(restore_mx))}%")
                        any_ok = True

            return DispatchOutcome(
                applied=any_ok,
                reason_code="foxess_self_use" if any_ok else "foxess_write_failed",
                decision_summary=intent.reason or f"FoxESS Self Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        # ------------------------------------------------------------------
        # 2. HOLD_BATTERY (PV-Safe Hold via Back-up mode; solar still charges battery)
        # ------------------------------------------------------------------
        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if self._charge_period_active:
                await self._async_update_charge_period(
                    hass,
                    config,
                    enable_force_charge=False,
                    enable_charge_from_grid=False,
                    start_hhmm="00:00",
                    end_hhmm="00:00",
                    actions=actions,
                )

            if mode_eid:
                ok = await self._async_select_mode(
                    hass, mode_eid, ("Back-up", "Backup", "Back Up", "Self Use"), actions
                )
                any_ok = any_ok or ok

            # Zero discharge limit as defence-in-depth when writable (PV continues charging freely)
            if dis_lim:
                ok, _ = await self._async_set_number(hass, dis_lim, 0.0, tolerance=0.5)
                if ok:
                    actions.append("dis_lim=0")
                    any_ok = True

            await _restore_fox_export_limit(allow_lift=True)
            return DispatchOutcome(
                applied=any_ok,
                reason_code="foxess_hold" if any_ok else "foxess_write_failed",
                decision_summary=intent.reason or f"FoxESS PV-Safe Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        # ------------------------------------------------------------------
        # 3. FORCE_CHARGE (Work Mode = Force Charge + optional Charge Period 1)
        # ------------------------------------------------------------------
        if intent.intent == InverterIntentType.FORCE_CHARGE:
            target_kw = self.resolve_force_charge_kw(config, intent)
            await _restore_fox_export_limit(allow_lift=True)
            if max_soc_eid and intent.target_soc_pct is not None:
                if self._orig_max_soc is None:
                    cur_mx = read_float(hass, max_soc_eid)
                    if cur_mx is not None and 10.0 <= cur_mx <= 100.0:
                        self._orig_max_soc = float(cur_mx)
                t_soc = max(_FOX_MIN_RESERVE_SOC, min(100.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, max_soc_eid, t_soc, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"max_soc={int(round(t_soc))}%")
                any_ok = any_ok or ok

            if chg_lim:
                val, tol = self.convert_kw_to_entity_units(hass, config, chg_lim, target_kw)
                ok, _ = await self._async_set_number(hass, chg_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"chg_lim={val}")
                    any_ok = True

            # Optional single-day charge period (bounded expiring window when hardware_failsafe_minutes is enabled)
            cp_start = "00:00"
            cp_end = "23:59"
            if intent.failsafe_minutes is not None and int(intent.failsafe_minutes) >= 30:
                now_dt = dt_util.now().replace(tzinfo=None, second=0, microsecond=0)
                now_min = now_dt.hour * 60 + now_dt.minute
                s_min = max(0, now_min - 5)
                e_min = min(1439, now_min + int(intent.failsafe_minutes))
                if e_min <= s_min + 10:
                    s_min = max(0, e_min - 30)
                cp_start = f"{s_min // 60:02d}:{s_min % 60:02d}"
                cp_end = f"{e_min // 60:02d}:{e_min % 60:02d}"
            ok_cp = await self._async_update_charge_period(
                hass,
                config,
                enable_force_charge=True,
                enable_charge_from_grid=True,
                start_hhmm=cp_start,
                end_hhmm=cp_end,
                actions=actions,
            )
            any_ok = any_ok or ok_cp

            if mode_eid:
                ok = await self._async_select_mode(
                    hass, mode_eid, ("Force Charge", "Forced Charge", "Back-up"), actions
                )
                any_ok = any_ok or ok

            return DispatchOutcome(
                applied=any_ok,
                reason_code="foxess_charge" if any_ok else "foxess_write_failed",
                decision_summary=intent.reason or f"FoxESS Force Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        # ------------------------------------------------------------------
        # 4. FORCE_EXPORT (Force Discharge, fallback Feed-in First + 10-98% Min SoC)
        # ------------------------------------------------------------------
        if intent.intent == InverterIntentType.FORCE_EXPORT:
            exp_pair, dis_pair = self.resolve_force_export_targets(hass, config, intent)
            if self._charge_period_active:
                await self._async_update_charge_period(
                    hass,
                    config,
                    enable_force_charge=False,
                    enable_charge_from_grid=False,
                    start_hhmm="00:00",
                    end_hhmm="00:00",
                    actions=actions,
                )

            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(_FOX_MIN_RESERVE_SOC, min(_FOX_MAX_RESERVE_SOC, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"min_soc={int(round(clamped))}%")
                any_ok = any_ok or ok

            if dis_lim and dis_pair is not None:
                val, tol = dis_pair
                ok, _ = await self._async_set_number(hass, dis_lim, val, tolerance=tol)
                if ok:
                    actions.append(f"dis_lim={val}")
                    any_ok = True

            if exp_lim and exp_pair is not None:
                val_e, tol_e = exp_pair
                ok, _ = await self._async_set_number(hass, exp_lim, val_e, tolerance=tol_e)
                if ok:
                    actions.append(f"exp_lim={val_e}")
                    any_ok = True

            if mode_eid:
                ok = await self._async_select_mode(
                    hass,
                    mode_eid,
                    ("Force Discharge", "Forced Discharge", "Feed-in First", "Feed-in Priority"),
                    actions,
                )
                any_ok = any_ok or ok

            return DispatchOutcome(
                applied=any_ok,
                reason_code="foxess_export" if any_ok else "foxess_write_failed",
                decision_summary=intent.reason or f"FoxESS Force Discharge ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled FoxESS intent: {intent.intent}",
        )
