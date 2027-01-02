"""Zero-touch SolarEdge Local Modbus TCP adapter (`solaredge_modbus_multi` & `solaredge_modbus`, NO cloud)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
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
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_COMMAND_TIMEOUT_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    DEFAULT_SE_COMMAND_TIMEOUT_SEC,
    INVERTER_BACKEND_SOLAREDGE,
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
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

# Local Modbus TCP integrations ONLY — explicitly excludes slow/rate-limited SolarEdge Cloud ("solaredge")
_SOLAREDGE_LOCAL_PLATFORMS: tuple[str, ...] = (
    "solaredge_modbus_multi",
    "solaredge_modbus",
)
_EV_EXCLUDE: tuple[str, ...] = ("ev", "evcs", "evcharger", "wallbox")

# Canonical option matchers spanning WillCodeForCats/solaredge-modbus-multi & binsentsu/solaredge_modbus
_SE_CONTROL_MODE_REMOTE: tuple[str, ...] = (
    "remote control",
    "remote",
)
_SE_AC_CHARGE_ALLOW: tuple[str, ...] = (
    "always allowed",
    "unlimited",
    "always allow",
)
_SE_COMMAND_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": (
        "maximize self consumption",
        "maximise self-consumption",
        "maximise self consumption",
        "maximize self-consumption",
        "self consumption",
    ),
    # PV-safe Hold: freezes battery discharge while still letting rooftop solar charge the battery
    "hold": (
        "charge from solar power only",
        "charge from pv first",
        "solar only",
        "charge from solar only",
        "off",
    ),
    "force_charge": (
        "charge from solar power and grid",
        "charge from solar power & grid",
        "charge from pv and ac",
        "charge from solar and grid",
        "charge from pv + ac",
    ),
    "force_export": (
        "discharge to maximize export",
        "discharge to maximise export",
        "maximise export",
        "maximize export",
    ),
}


def is_solaredge_dc_power_entity(entity_id: str | None) -> bool:
    """Return True if entity_id is a raw SolarEdge inverter DC power register (PV minus battery DC)."""
    if not entity_id:
        return False
    low = str(entity_id).lower()
    return ("dc_power" in low) and ("b1_" not in low) and ("battery" not in low)


class SolarEdgeInverterAdapter(BaseHAEntityInverterAdapter):
    """Zero-touch local Modbus TCP adapter for SolarEdge hybrid inverters + StorEdge/Home Battery.

    Supports both `WillCodeForCats/solaredge-modbus-multi` and `binsentsu/home-assistant-solaredge-modbus`
    (plus Core `solaredge_modbus` in read-only / Shadow Mode) with ZERO cloud dependency:
    - Automatically compensates DC-coupled `i1_dc_power` (`PV = max(0, i1_dc_power + b1_dc_power)`) and
      derives whole-home consumption (`PV + Grid - Battery`) so users need zero manual template YAML.
    - Sets `CONF_INVERT_GRID_POWER = True` automatically for SolarEdge export meters (`+` export / `-` import).
    - Uses `storage_command_mode` + 1-hour `storage_command_timeout` keepalive (`requires_keepalive_refresh=True`)
      while keeping `storage_default_mode = Maximize Self Consumption` as an automatic hardware fail-safe
      if Home Assistant ever restarts or loses network access.
    - Uses PV-safe `Charge from Solar Power Only` for `HOLD_BATTERY` (never blocking solar charging).
    """

    adapter_id = INVERTER_BACKEND_SOLAREDGE
    display_name = "SolarEdge — Local Modbus TCP (Auto-Detected, No Cloud)"
    platforms = _SOLAREDGE_LOCAL_PLATFORMS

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
        max_writable_reserve_soc=95,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for SolarEdge Local Modbus telemetry & storage control."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_INVERT_BATTERY_POWER,
            CONF_BATTERY_TEMP,
            CONF_BATTERY_VOLTAGE_ENTITY,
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
                CONF_SE_CONTROL_MODE_ENTITY,
                CONF_SE_AC_CHARGE_POLICY_ENTITY,
                CONF_SE_COMMAND_MODE_ENTITY,
                CONF_SE_DEFAULT_MODE_ENTITY,
                CONF_SE_COMMAND_TIMEOUT_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )
        return tuple(keys)

    def get_work_mode_entity_id(self, config: dict[str, Any]) -> str | None:
        """Return SolarEdge storage command mode select entity."""
        val = config.get(CONF_SE_COMMAND_MODE_ENTITY)
        return str(val) if val else None

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any SolarEdge storage mode or limit control entity is configured."""
        return any(
            config.get(k)
            for k in (
                CONF_SE_COMMAND_MODE_ENTITY,
                CONF_SE_DEFAULT_MODE_ENTITY,
                CONF_SE_CONTROL_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Dynamically advertise writable controls based on configured SolarEdge storage entities."""
        has_mode = bool(
            config.get(CONF_SE_COMMAND_MODE_ENTITY)
            or config.get(CONF_SE_DEFAULT_MODE_ENTITY)
        )
        has_chg = bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY))
        has_dis = bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY))
        has_min_soc = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_mode or has_dis,
            supports_direct_charge_kw=has_mode or has_chg,
            supports_hold_mode=has_mode or has_dis,
            supports_min_soc_write=has_min_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=False,
            requires_keepalive_refresh=bool(config.get(CONF_SE_COMMAND_MODE_ENTITY)),
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
            supports_bms_power_limits=False,
        )

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read normalized telemetry with automatic SolarEdge DC-coupled PV & home-load calculation."""
        tel = super().read_telemetry(hass, config)
        pv_eid = config.get(CONF_PV_POWER)
        batt_eid = config.get(CONF_BATTERY_POWER)
        if pv_eid and batt_eid and is_solaredge_dc_power_entity(str(pv_eid)):
            # On DC-coupled SolarEdge hybrids, i1_dc_power = PV - battery_charge -> PV = max(0, dc + batt)
            raw_dc_kw = read_power_kw(hass, str(pv_eid), default=0.0)
            true_pv_kw = max(0.0, raw_dc_kw + tel.battery_power_kw)
            tel.pv_power_kw = round(true_pv_kw, 3)
            if tel.home_power_derived or not config.get(CONF_HOME_POWER):
                tel.home_power_kw = round(
                    max(0.0, tel.pv_power_kw + tel.grid_power_kw - tel.battery_power_kw), 3
                )
                tel.home_power_derived = True
        return tel

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover SolarEdge Local Modbus telemetry & storage control entities (zero cloud)."""
        candidates = collect_platform_candidates(hass, _SOLAREDGE_LOCAL_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery telemetry (solaredge_modbus_multi `b1_*` & binsentsu `battery1_*`)
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("state_of_energy", "state_of_charge", "battery1_state_of_charge", "b1_state_of_energy"),
            prefer=("b1_state_of_energy", "battery1_state_of_charge", "state_of_energy"),
            exclude=("health", "soh", "backup", "reserve", "limit", *_EV_EXCLUDE),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("b1_dc_power", "battery1_power", "battery_power"),
            prefer=("b1_dc_power", "battery1_power"),
            exclude=("max", "limit", "rated", "charge_limit", "discharge_limit", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid
            # SolarEdge Modbus battery power uses +charging / -discharging (matches GridIQ native!)
            discovered[CONF_INVERT_BATTERY_POWER] = False

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("b1_average_temperature", "battery1_temp", "b1_temperature"),
            prefer=("b1_average_temperature", "battery1_temp"),
            exclude=("max", "inverter", "heatsink", *_EV_EXCLUDE),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_v_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("b1_dc_voltage", "battery1_voltage"),
            prefer=("b1_dc_voltage", "battery1_voltage"),
            exclude=("i1_", "m1_", "grid", "ac", *_EV_EXCLUDE),
            device_classes=("voltage",),
        )
        if batt_v_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_v_eid

        # 2. Solar PV power (prefer inverter i1_dc_power -> auto-compensated with b1_dc_power in read_telemetry)
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("i1_dc_power", "dc_power", "i1_ac_power", "ac_power"),
            prefer=("i1_dc_power", "dc_power", "i1_ac_power"),
            exclude=("m1_", "m2_", "b1_", "b2_", "battery", "meter", "reactive", "apparent", "limit", "phase", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        # 3. Export / Import Meter (m1_ac_power uses +export / -import -> CONF_INVERT_GRID_POWER = True!)
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("m1_ac_power", "meter_ac_power", "grid_power"),
            prefer=("m1_ac_power",),
            exclude=("power_a", "power_b", "power_c", "phase_a", "phase_b", "phase_c", "l1", "l2", "l3", "reactive", "apparent", "limit", *_EV_EXCLUDE),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid
            discovered[CONF_INVERT_GRID_POWER] = True

        # Optional 3-phase meter sensors (`m1_ac_power_a/b/c` or `_l1/l2/l3`)
        grid_3p = match_three_phase_family(
            candidates,
            families=(("m1_ac_power", "meter_ac_power"),),
            exclude=("reactive", "apparent", "voltage", "current", "limit", *_EV_EXCLUDE),
            require_power=True,
        )
        if all(k in grid_3p for k in ("l1", "l2", "l3")):
            discovered[CONF_GRID_POWER_L1] = grid_3p["l1"]
            discovered[CONF_GRID_POWER_L2] = grid_3p["l2"]
            discovered[CONF_GRID_POWER_L3] = grid_3p["l3"]
            discovered[CONF_INVERT_GRID_POWER] = True

        # 4. Writable Storage Control Entities (Power Control Open Protocol)
        ctrl_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("storage_control_mode",),
            prefer=("i1_storage_control_mode", "storage_control_mode"),
            exclude=(*_EV_EXCLUDE,),
        )
        if ctrl_mode_eid:
            discovered[CONF_SE_CONTROL_MODE_ENTITY] = ctrl_mode_eid

        ac_pol_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("storage_ac_charge_policy",),
            prefer=("i1_storage_ac_charge_policy", "storage_ac_charge_policy"),
            exclude=(*_EV_EXCLUDE,),
        )
        if ac_pol_eid:
            discovered[CONF_SE_AC_CHARGE_POLICY_ENTITY] = ac_pol_eid

        cmd_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("storage_command_mode", "storage_remote_command_mode"),
            prefer=("i1_storage_command_mode", "storage_command_mode", "storage_remote_command_mode"),
            exclude=("default", *_EV_EXCLUDE),
        )
        if cmd_mode_eid:
            discovered[CONF_SE_COMMAND_MODE_ENTITY] = cmd_mode_eid

        def_mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("storage_default_mode",),
            prefer=("i1_storage_default_mode", "storage_default_mode"),
            exclude=(*_EV_EXCLUDE,),
        )
        if def_mode_eid:
            discovered[CONF_SE_DEFAULT_MODE_ENTITY] = def_mode_eid

        timeout_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("storage_command_timeout", "storage_remote_command_timeout"),
            prefer=("i1_storage_command_timeout", "storage_command_timeout"),
            exclude=(*_EV_EXCLUDE,),
        )
        if timeout_eid:
            discovered[CONF_SE_COMMAND_TIMEOUT_ENTITY] = timeout_eid

        chg_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("storage_charge_limit", "storage_ac_charge_limit"),
            prefer=("i1_storage_charge_limit", "storage_charge_limit"),
            exclude=("discharge", "policy", *_EV_EXCLUDE),
        )
        if chg_lim_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim_eid

        dis_lim_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("storage_discharge_limit",),
            prefer=("i1_storage_discharge_limit", "storage_discharge_limit"),
            exclude=(*_EV_EXCLUDE,),
        )
        if dis_lim_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("storage_backup_reserved", "storage_backup_reserve"),
            prefer=("i1_storage_backup_reserved", "storage_backup_reserved"),
            exclude=(*_EV_EXCLUDE,),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        return discovered

    def _active_mode_entity(self, config: dict[str, Any]) -> str:
        """Return primary writable command mode entity (command_mode preferred over default_mode)."""
        return str(
            config.get(CONF_SE_COMMAND_MODE_ENTITY)
            or config.get(CONF_SE_DEFAULT_MODE_ENTITY)
            or ""
        ).strip()

    def resolve_mode_option(
        self, hass: HomeAssistant, mode_eid: str, intent_type: InverterIntentType
    ) -> str | None:
        """Resolve exact SolarEdge select option label for a GridIQ intent."""
        if intent_type in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            return resolve_select_option(hass, mode_eid, _SE_COMMAND_OPTIONS["self_use"])
        if intent_type == InverterIntentType.HOLD_BATTERY:
            return resolve_select_option(hass, mode_eid, _SE_COMMAND_OPTIONS["hold"])
        if intent_type == InverterIntentType.FORCE_CHARGE:
            return resolve_select_option(hass, mode_eid, _SE_COMMAND_OPTIONS["force_charge"])
        if intent_type == InverterIntentType.FORCE_EXPORT:
            return resolve_select_option(hass, mode_eid, _SE_COMMAND_OPTIONS["force_export"])
        return None

    async def _async_ensure_remote_control(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        actions: list[str],
        *,
        need_ac_charge: bool = False,
    ) -> bool:
        """Ensure Storage Default Mode = Self Consumption (fail-safe), Control Mode = Remote Control, and AC Policy."""
        # 1. Keep storage_default_mode on Maximize Self Consumption as automatic 1h timeout fail-safe
        def_eid = str(config.get(CONF_SE_DEFAULT_MODE_ENTITY) or "").strip()
        cmd_eid = str(config.get(CONF_SE_COMMAND_MODE_ENTITY) or "").strip()
        if def_eid and cmd_eid:
            su_opt = resolve_select_option(hass, def_eid, _SE_COMMAND_OPTIONS["self_use"])
            if su_opt:
                ok, changed = await self._async_set_select(hass, def_eid, su_opt)
                if ok and changed:
                    actions.append(f"default_mode={su_opt}")

        # 2. Ensure Storage Control Mode = Remote Control
        ctrl_eid = str(config.get(CONF_SE_CONTROL_MODE_ENTITY) or "").strip()
        if ctrl_eid:
            rem_opt = resolve_select_option(hass, ctrl_eid, _SE_CONTROL_MODE_REMOTE)
            if rem_opt:
                ok, changed = await self._async_set_select(hass, ctrl_eid, rem_opt)
                if not ok:
                    return False
                if changed:
                    actions.append(f"control_mode={rem_opt}")

        # 3. For Grid Charge, ensure Storage AC Charge Policy = Always Allowed / Unlimited
        if need_ac_charge:
            pol_eid = str(config.get(CONF_SE_AC_CHARGE_POLICY_ENTITY) or "").strip()
            if pol_eid:
                pol_opt = resolve_select_option(hass, pol_eid, _SE_AC_CHARGE_ALLOW)
                if pol_opt:
                    ok, changed = await self._async_set_select(hass, pol_eid, pol_opt)
                    if ok and changed:
                        actions.append(f"ac_policy={pol_opt}")

        return True

    async def _async_refresh_timeout(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        actions: list[str],
        *,
        failsafe_minutes: int | None = None,
    ) -> bool:
        """Refresh SolarEdge storage_command_timeout (default 3600s or configured failsafe_minutes)."""
        to_eid = str(config.get(CONF_SE_COMMAND_TIMEOUT_ENTITY) or "").strip()
        if not to_eid:
            return False
        target_sec = (
            max(1800, min(7200, int(failsafe_minutes) * 60))
            if (failsafe_minutes is not None and int(failsafe_minutes) >= 30)
            else int(DEFAULT_SE_COMMAND_TIMEOUT_SEC)
        )
        ok, changed = await self._async_set_number(
            hass, to_eid, float(target_sec), tolerance=120.0
        )
        if ok and changed:
            actions.append(f"timeout={target_sec}s")
        return ok

    def _convert_kw_to_entity_units(
        self, hass: HomeAssistant, entity_id: str, kw_value: float
    ) -> float:
        """Convert kW target to match SolarEdge limit entity's native unit (Watts by default)."""
        st = hass.states.get(entity_id)
        unit = str((st.attributes if st and st.attributes else {}).get("unit_of_measurement", "W")).strip().lower()
        if unit == "kw":
            return round(max(0.0, float(kw_value)), 2)
        return float(round(max(0.0, float(kw_value)) * 1000.0))

    def _resolve_se_entity_max_kw(self, hass: HomeAssistant, eid: str) -> float | None:
        st = hass.states.get(eid) if eid else None
        if st is None or not st.attributes:
            return None
        try:
            mx = float(st.attributes.get("max"))
            if mx <= 0.0:
                return None
            u = str(st.attributes.get("unit_of_measurement") or "").strip().lower()
            return (mx / 1000.0) if (u == "w" or (not u and mx > 100.0)) else mx
        except (ValueError, TypeError):
            return None

    def resolve_force_charge_kw(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> float:
        """Resolve SolarEdge FORCE_CHARGE target kW (target -> max_charge_rate_kw -> entity max -> 5.0)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            return float(intent.target_power_kw)
        if intent.max_charge_rate_kw is not None and float(intent.max_charge_rate_kw) > 0.0:
            return float(intent.max_charge_rate_kw)
        chg_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        ent_max = self._resolve_se_entity_max_kw(hass, chg_eid)
        return ent_max if ent_max is not None else 5.0

    def resolve_force_export_kw(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> float:
        """Resolve SolarEdge gross battery discharge kW on FORCE_EXPORT (adds net house load)."""
        if intent.target_power_kw is not None and float(intent.target_power_kw) > 0.0:
            target_kw = float(intent.target_power_kw)
        elif intent.max_export_rate_kw is not None and float(intent.max_export_rate_kw) > 0.0:
            target_kw = float(intent.max_export_rate_kw)
        else:
            dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
            ent_max = self._resolve_se_entity_max_kw(hass, dis_eid)
            target_kw = ent_max if ent_max is not None else 5.0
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
        """Execute abstract GridIQ intent via SolarEdge Local Modbus Power Control Open Protocol."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by the SolarEdge Local Modbus adapter.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — no SolarEdge storage control entities configured."
                ),
            )

        mode_eid = self._active_mode_entity(config)
        chg_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        actions: list[str] = []
        any_ok = False

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            if intent.intent == InverterIntentType.SELF_USE:
                await self._async_ensure_remote_control(hass, config, actions, need_ac_charge=False)
            if chg_eid and intent.restore_charge_limit is not None:
                ok, changed = await self._async_set_number(
                    hass, chg_eid, float(intent.restore_charge_limit), tolerance=25.0
                )
                if ok and changed:
                    actions.append(f"chg_lim={int(round(intent.restore_charge_limit))}")
                any_ok = any_ok or ok
            if dis_eid:
                if intent.restore_discharge_limit is not None:
                    ok, changed = await self._async_set_number(
                        hass, dis_eid, float(intent.restore_discharge_limit), tolerance=25.0
                    )
                    if ok and changed:
                        actions.append(f"dis_lim={int(round(intent.restore_discharge_limit))}")
                    any_ok = any_ok or ok
                elif intent.intent == InverterIntentType.SELF_USE:
                    curr_dis = read_float(hass, dis_eid)
                    st_dis = hass.states.get(dis_eid)
                    max_attr = (st_dis.attributes if st_dis and st_dis.attributes else {}).get("max")
                    if curr_dis is not None and curr_dis <= 10.0 and max_attr is not None:
                        try:
                            mx_v = float(max_attr)
                            if mx_v > 10.0:
                                ok, changed = await self._async_set_number(hass, dis_eid, mx_v, tolerance=25.0)
                                if ok and changed:
                                    actions.append(f"dis_lim={int(round(mx_v))}")
                                any_ok = any_ok or ok
                        except (ValueError, TypeError):
                            pass
            if mode_eid and (intent.intent != InverterIntentType.SAFE_PARK or intent.restore_work_mode):
                opt = (
                    intent.restore_work_mode
                    if intent.intent == InverterIntentType.SAFE_PARK
                    else self.resolve_mode_option(hass, mode_eid, intent.intent)
                )
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(0.0, min(95.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"backup_reserve={int(round(clamped))}%")
                any_ok = any_ok or ok
            if intent.intent == InverterIntentType.SELF_USE:
                await self._async_refresh_timeout(hass, config, actions, failsafe_minutes=intent.failsafe_minutes)
            return DispatchOutcome(
                applied=any_ok,
                reason_code="solaredge_self_use" if any_ok else "solaredge_write_failed",
                decision_summary=intent.reason or f"SolarEdge Self-Use ({', '.join(actions)})",
                details={"actions": actions},
            )

        if not await self._async_ensure_remote_control(
            hass,
            config,
            actions,
            need_ac_charge=(intent.intent == InverterIntentType.FORCE_CHARGE),
        ):
            return DispatchOutcome(
                applied=False,
                reason_code="solaredge_remote_control_failed",
                decision_summary="Failed switching SolarEdge Storage Control Mode to Remote Control.",
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            await self._async_refresh_timeout(hass, config, actions, failsafe_minutes=intent.failsafe_minutes)
            if mode_eid:
                opt = self.resolve_mode_option(hass, mode_eid, InverterIntentType.HOLD_BATTERY)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            if (not any_ok) and dis_eid:
                ok, _ = await self._async_set_number(hass, dis_eid, 0.0, tolerance=25.0)
                if ok:
                    actions.append("dis_lim=0W")
                    any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="solaredge_hold" if any_ok else "solaredge_write_failed",
                decision_summary=intent.reason or f"SolarEdge PV-Safe Hold ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            target_kw = self.resolve_force_charge_kw(hass, config, intent)
            await self._async_refresh_timeout(hass, config, actions, failsafe_minutes=intent.failsafe_minutes)
            if chg_eid:
                val = self._convert_kw_to_entity_units(hass, chg_eid, target_kw)
                ok, _ = await self._async_set_number(hass, chg_eid, val, tolerance=50.0)
                if ok:
                    actions.append(f"chg_lim={int(round(val))}")
                    any_ok = True
            if mode_eid:
                opt = self.resolve_mode_option(hass, mode_eid, InverterIntentType.FORCE_CHARGE)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="solaredge_charge" if any_ok else "solaredge_write_failed",
                decision_summary=intent.reason or f"SolarEdge Grid Charge ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            target_kw = self.resolve_force_export_kw(hass, config, intent)
            await self._async_refresh_timeout(hass, config, actions, failsafe_minutes=intent.failsafe_minutes)
            if min_soc_eid and intent.target_soc_pct is not None:
                clamped = max(0.0, min(95.0, float(intent.target_soc_pct)))
                ok, changed = await self._async_set_number(
                    hass, min_soc_eid, clamped, step_override=1.0, tolerance=0.5
                )
                if ok and changed:
                    actions.append(f"backup_reserve={int(round(clamped))}%")
                any_ok = any_ok or ok
            if dis_eid:
                val = self._convert_kw_to_entity_units(hass, dis_eid, target_kw)
                ok, _ = await self._async_set_number(hass, dis_eid, val, tolerance=50.0)
                if ok:
                    actions.append(f"dis_lim={int(round(val))}")
                    any_ok = True
            if mode_eid:
                opt = self.resolve_mode_option(hass, mode_eid, InverterIntentType.FORCE_EXPORT)
                if opt:
                    ok, _ = await self._async_set_select(hass, mode_eid, opt)
                    if ok:
                        actions.append(f"mode={opt}")
                        any_ok = True
            return DispatchOutcome(
                applied=any_ok,
                reason_code="solaredge_export" if any_ok else "solaredge_write_failed",
                decision_summary=intent.reason or f"SolarEdge Export ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled SolarEdge intent: {intent.intent}",
        )
