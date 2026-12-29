"""Zero-touch Anker SOLIX Battery/Inverter adapter (`anker_solix_official` Local Modbus TCP & `ha-anker-solix`)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_ANKER_POWER_DIRECTION_ENTITY,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_GRID_EXPORT_POWER,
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
    INVERTER_BACKEND_ANKER_SOLIX,
    PHASE_THREE,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
)
from ..discovery import (
    read_float,
    collect_platform_candidates,
    match_best_entity,
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

_ANKER_INVERTER_PLATFORMS: tuple[str, ...] = (
    "anker_solix_official",
    "anker_solix",
    "anker_solix_x1",
    "anker_x1",
)

_EV_EXCLUDE_TOKENS: tuple[str, ...] = (
    "ev_charger",
    "a5191",
    "wallbox",
    "evse",
    "vehicle",
    "v1_charger",
    "solix_v1",
)

_ANKER_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "third_party": (
        "third-party controlled",
        "third_party_control",
        "third party",
        "manual",
        "custom",
    ),
    "self_use": (
        "self-consumption",
        "self_consumption",
        "self consumption",
        "smart",
        "smartmeter",
        "smart_meter",
        "auto",
        "automatic",
    ),
    "backup": (
        "backup",
        "hold",
        "standby",
        "reserve",
    ),
    "charge": (
        "charge",
        "ac_charge",
        "force_charge",
        "emergency",
    ),
    "discharge": (
        "discharge",
        "feed_in",
        "export",
        "force_discharge",
    ),
}

_ANKER_DIRECTION_OPTIONS: dict[str, tuple[str, ...]] = {
    "charge": ("charge", "charging", "ac_charge", "grid_charge"),
    "discharge": ("discharge", "discharging", "export", "feed"),
    "standby": ("standby", "stop", "idle", "off", "none"),
}


def _is_non_ev_candidate(c: dict[str, Any]) -> bool:
    blob = f"{c.get('entity_id', '')} {c.get('name', '')}".lower()
    return not any(tok in blob for tok in _EV_EXCLUDE_TOKENS)


class AnkerSolixInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for Anker SOLIX battery & hybrid inverter systems.

    Supports both:
    - Anker SOLIX Official Local Modbus TCP (`anker_solix_official`): Solarbank 4 / Max AC /
      Max / XE / Power Dock (and Solarbank 1/2/3 via Power Dock proxy) with `operating_mode`
      (`Third-Party Controlled`), `battery_power_direction`, signed or unsigned
      `battery_power_setpoint` (register 10071), and reserve SoC.
    - Community `ha-anker-solix` (`anker_solix`) & X1 Modbus (`anker_solix_x1` / `anker_x1`):
      Solarbank 1/2/2 AC/3, Power Dock AE100, and SOLIX X1 HES (`usage_mode`,
      `system_output_preset`, `backup_charge` switch, `min_soc` / `reserve_soc`).

    Works cleanly in Read-Only / Shadow Mode even when no writable controls are mapped.
    """

    adapter_id = INVERTER_BACKEND_ANKER_SOLIX
    display_name = "Anker SOLIX — Solarbank / Max AC / Power Dock / X1 (Auto-Detected)"
    platforms = _ANKER_INVERTER_PLATFORMS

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

    default_mode_options = {
        InverterIntentType.SELF_USE: _ANKER_MODE_OPTIONS["self_use"],
        InverterIntentType.SAFE_PARK: _ANKER_MODE_OPTIONS["self_use"],
        InverterIntentType.HOLD_BATTERY: _ANKER_MODE_OPTIONS["backup"],
        InverterIntentType.FORCE_CHARGE: _ANKER_MODE_OPTIONS["charge"],
        InverterIntentType.FORCE_EXPORT: _ANKER_MODE_OPTIONS["discharge"],
    }

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if an Anker SOLIX battery/inverter integration is present (not EV-only)."""
        candidates = [
            c
            for c in collect_platform_candidates(hass, _ANKER_INVERTER_PLATFORMS)
            if _is_non_ev_candidate(c)
        ]
        return bool(candidates)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow keys for Anker SOLIX telemetry & control."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_BATTERY_CHARGE_POWER,
            CONF_BATTERY_DISCHARGE_POWER,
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
                CONF_WORK_MODE_ENTITY,
                CONF_ANKER_POWER_DIRECTION_ENTITY,
                CONF_ANKER_POWER_SETPOINT_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
            )
        )
        return tuple(keys)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            config.get(k)
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_ANKER_POWER_DIRECTION_ENTITY,
                CONF_ANKER_POWER_SETPOINT_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        has_mode = bool(config.get(CONF_WORK_MODE_ENTITY))
        has_sp = bool(config.get(CONF_ANKER_POWER_SETPOINT_ENTITY))
        has_chg = bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or has_sp)
        has_dis = bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or has_sp)
        has_min_soc = bool(config.get(CONF_MIN_SOC_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_dis or has_mode,
            supports_direct_charge_kw=has_chg or has_mode,
            supports_hold_mode=has_mode or has_sp or has_dis,
            supports_min_soc_write=has_min_soc,
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_pv_curtailment=bool(config.get(CONF_EXPORT_LIMIT_ENTITY)),
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Anker SOLIX Official Modbus TCP & community ha-anker-solix entities."""
        candidates = [
            c
            for c in collect_platform_candidates(hass, _ANKER_INVERTER_PLATFORMS)
            if _is_non_ev_candidate(c)
        ]
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_soc", "state_of_charge", "soc"),
            prefer=("current_battery_soc", "battery_soc", "state_of_charge"),
            exclude=("min", "max", "reserve", "backup", "target", "limit", "cutoff"),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_chg_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_charging_power", "battery_charge_power", "charging_power", "charge_power"),
            prefer=("battery_charging_power", "battery_charge_power", "charging_power"),
            exclude=("discharge", "discharging", "max", "limit", "setpoint", "pv", "solar", "grid", "home", "load", "meter", "ev"),
            device_classes=("power",),
            require_power=True,
        )
        batt_dis_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_discharging_power", "battery_discharge_power", "discharging_power", "discharge_power"),
            prefer=("battery_discharging_power", "battery_discharge_power", "discharging_power"),
            exclude=("charging", "charge_power", "max", "limit", "setpoint", "pv", "solar", "grid", "home", "load", "meter", "ev"),
            device_classes=("power",),
            require_power=True,
        )
        batt_p_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_power", "solarbank_power", "ess_power"),
            prefer=("battery_power", "solarbank_power", "ess_power"),
            exclude=(
                "charging_power",
                "charge_power",
                "discharging_power",
                "discharge_power",
                "max",
                "limit",
                "setpoint",
                "pv",
                "solar",
                "grid",
                "home",
                "load",
                "meter",
            ),
            device_classes=("power",),
            require_power=True,
        )
        if batt_chg_eid and batt_dis_eid:
            # Official local Modbus TCP exposes separate positive charge & discharge sensors
            discovered[CONF_BATTERY_CHARGE_POWER] = batt_chg_eid
            discovered[CONF_BATTERY_DISCHARGE_POWER] = batt_dis_eid
        elif batt_p_eid:
            # Community ha-anker-solix exposes a single signed battery_power sensor
            discovered[CONF_BATTERY_POWER] = batt_p_eid
        else:
            if batt_chg_eid:
                discovered[CONF_BATTERY_CHARGE_POWER] = batt_chg_eid
            if batt_dis_eid:
                discovered[CONF_BATTERY_DISCHARGE_POWER] = batt_dis_eid

        pv_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("solar_power", "pv_power", "total_pv", "pv_generation"),
            prefer=("total_pv_power", "solar_power", "pv_power"),
            exclude=("energy", "yield", "daily", "today", "total_energy", "max", "limit"),
            device_classes=("power",),
            require_power=True,
        )
        if pv_eid:
            discovered[CONF_PV_POWER] = pv_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("solar_energy", "pv_energy", "pv_yield", "solar_yield", "daily_pv"),
            prefer=("pv_energy_today", "solar_energy_today", "daily_pv"),
            exclude=("grid", "battery", "home", "load", "total_lifetime"),
            device_classes=("energy",),
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        grid_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("grid_power", "main_meter", "smart_meter", "ct_total", "grid_active_power"),
            prefer=("main_meter_total_power", "grid_power", "smart_meter_power"),
            exclude=("import", "export", "to_grid", "from_grid", "max", "limit", "energy", "l1", "l2", "l3"),
            device_classes=("power",),
            require_power=True,
        )
        if grid_eid:
            discovered[CONF_GRID_POWER] = grid_eid
        else:
            imp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_to_home", "grid_import", "from_grid"),
                exclude=("energy", "today", "total"),
                device_classes=("power",),
                require_power=True,
            )
            exp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("to_grid", "grid_export", "feed_in"),
                exclude=("energy", "today", "total", "limit"),
                device_classes=("power",),
                require_power=True,
            )
            if imp_eid:
                discovered[CONF_GRID_IMPORT_POWER] = imp_eid
            if exp_eid:
                discovered[CONF_GRID_EXPORT_POWER] = exp_eid

        home_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("home_load", "home_power", "load_power", "house_load", "consumption_power"),
            prefer=("home_load", "load_power", "home_power"),
            exclude=("preset", "max", "limit", "energy", "today", "total"),
            device_classes=("power",),
            require_power=True,
        )
        if home_eid:
            discovered[CONF_HOME_POWER] = home_eid

        temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("battery_temp", "temperature"),
            prefer=("battery_temperature", "battery_temp"),
            exclude=("ambient", "outdoor", "room"),
            device_classes=("temperature",),
        )
        if temp_eid:
            discovered[CONF_BATTERY_TEMP] = temp_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("operating_mode", "usage_mode", "work_mode", "control_mode"),
            prefer=("operating_mode", "usage_mode", "control_mode"),
            exclude=("direction", "price", "tariff", "led"),
        )
        if mode_eid:
            discovered[CONF_WORK_MODE_ENTITY] = mode_eid

        dir_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("power_direction", "battery_power_direction", "charge_discharge_direction"),
            prefer=("battery_power_direction", "power_direction"),
        )
        if dir_eid:
            discovered[CONF_ANKER_POWER_DIRECTION_ENTITY] = dir_eid

        sp_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "battery_power_setpoint",
                "charge_discharge_setpoint",
                "specified_discharge",
                "system_output_preset",
                "output_preset",
                "home_load_preset",
            ),
            prefer=("battery_power_setpoint", "charge_discharge_setpoint", "system_output_preset"),
            exclude=("soc", "voltage", "current", "temp"),
        )
        if sp_eid:
            discovered[CONF_ANKER_POWER_SETPOINT_ENTITY] = sp_eid

        chg_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_charge_power", "charge_power_limit", "ac_charge_power"),
            prefer=("max_charge_power", "charge_power_limit"),
            exclude=("soc", "setpoint", "discharge"),
        )
        if chg_eid:
            discovered[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_eid

        dis_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_discharge_power", "discharge_power_limit", "max_output_power"),
            prefer=("max_discharge_power", "discharge_power_limit"),
            exclude=("soc", "setpoint"),
        )
        if dis_eid:
            discovered[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("min_soc", "soc_min", "reserve_soc", "backup_soc", "discharge_soc"),
            prefer=("soc_min", "min_soc", "backup_soc", "reserve_soc"),
            exclude=("max", "charge_limit", "enable"),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid

        chg_sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("backup_charge", "manual_backup", "emergency_charge", "ac_charge"),
            prefer=("backup_charge", "manual_backup"),
            exclude=("export", "led", "cloud"),
        )
        if chg_sw_eid:
            discovered[CONF_FORCE_CHARGE_SWITCH_ENTITY] = chg_sw_eid

        return discovered

    async def _async_write_anker_setpoint(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        *,
        direction: str,
        watts: float,
    ) -> bool:
        """Write Anker SOLIX power direction & setpoint cleanly (supports signed register 10071 or split direction+power)."""
        sp_eid = str(config.get(CONF_ANKER_POWER_SETPOINT_ENTITY) or "").strip()
        dir_eid = str(config.get(CONF_ANKER_POWER_DIRECTION_ENTITY) or "").strip()
        if not sp_eid:
            return False

        st = hass.states.get(sp_eid)
        attrs = (st.attributes or {}) if st is not None else {}
        unit = str(attrs.get("unit_of_measurement") or "W").strip().lower()
        min_attr = float(attrs.get("min", 0.0))
        is_signed = min_attr < 0.0

        mag_val = (watts / 1000.0) if unit == "kw" else watts
        mag_val = max(0.0, mag_val)

        if dir_eid:
            dir_opt = resolve_select_option(
                hass, dir_eid, _ANKER_DIRECTION_OPTIONS.get(direction, ())
            )
            if dir_opt:
                await self._async_set_select(hass, dir_eid, dir_opt)

        if is_signed:
            if direction == "charge":
                signed_val = -mag_val
            elif direction == "discharge":
                signed_val = mag_val
            else:
                signed_val = 0.0
            ok, _ = await self._async_set_number(hass, sp_eid, signed_val)
            return ok

        target_val = 0.0 if direction == "standby" else mag_val
        ok, _ = await self._async_set_number(hass, sp_eid, target_val)
        return ok

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Execute GridIQ inverter intents on Anker SOLIX Official Modbus TCP or ha-anker-solix."""
        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="read_only_no_control_entities",
                decision_summary="Anker SOLIX is running in Read-Only mode (no control entities mapped).",
            )

        mode_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        sp_eid = str(config.get(CONF_ANKER_POWER_SETPOINT_ENTITY) or "").strip()
        chg_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_lim_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()

        if not sp_eid and not chg_sw_eid and not config.get(CONF_ANKER_POWER_DIRECTION_ENTITY):
            return await super().async_execute_intent(hass, config, intent)

        writes = 0
        itype = intent.intent
        target_kw = float(intent.target_power_kw) if intent.target_power_kw is not None else 0.0
        target_w = abs(target_kw) * 1000.0

        async def _set_mode(kind: str, *, explicit: str | None = None) -> bool:
            if not mode_eid:
                return False
            opt = explicit or resolve_select_option(hass, mode_eid, _ANKER_MODE_OPTIONS.get(kind, ()))
            if not opt:
                return False
            ok_m, _ = await self._async_set_select(hass, mode_eid, opt)
            return ok_m

        ok_soc = True
        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            soc_clamped = max(5.0, min(95.0, float(intent.target_soc_pct)))
            ok_soc, _ = await self._async_set_number(hass, min_soc_eid, soc_clamped)
            if ok_soc:
                writes += 1

        if itype == InverterIntentType.SAFE_PARK:
            all_ok = ok_soc
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                all_ok = all_ok and ok_sw
            if sp_eid:
                all_ok = all_ok and await self._async_write_anker_setpoint(
                    hass, config, direction="standby", watts=0.0
                )
            if mode_eid and intent.restore_work_mode:
                all_ok = all_ok and await _set_mode("self_use", explicit=intent.restore_work_mode)
            elif mode_eid and not intent.restore_work_mode:
                all_ok = all_ok and await _set_mode("self_use")
            applied_ok = bool(all_ok)
            return DispatchOutcome(
                applied=applied_ok,
                reason_code="anker_safe_park" if applied_ok else "restore_verification_failed",
                decision_summary=(
                    intent.reason or "Anker SOLIX restored to saved settings."
                    if applied_ok
                    else "Anker SOLIX restore failed or readback did not match saved state."
                ),
            )

        if itype == InverterIntentType.SELF_USE:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                if ok_sw:
                    writes += 1
            if sp_eid and await self._async_write_anker_setpoint(
                hass, config, direction="standby", watts=0.0
            ):
                writes += 1
            if await _set_mode("self_use"):
                writes += 1
            return DispatchOutcome(
                applied=writes > 0,
                reason_code="anker_self_use" if writes > 0 else "anker_write_failed",
                decision_summary=intent.reason or "Anker SOLIX set to Self-Consumption.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                if ok_sw:
                    writes += 1
            if sp_eid:
                if await _set_mode("third_party"):
                    writes += 1
                if await self._async_write_anker_setpoint(
                    hass, config, direction="standby", watts=0.0
                ):
                    writes += 1
            elif await _set_mode("backup"):
                writes += 1
            elif dis_lim_eid:
                ok_dl, _ = await self._async_write_power_number(hass, dis_lim_eid, 0.0)
                if ok_dl:
                    writes += 1
            return DispatchOutcome(
                applied=writes > 0,
                reason_code="anker_hold" if writes > 0 else "anker_hold_noop",
                decision_summary=intent.reason or "Anker SOLIX holding battery (0 W discharge).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            charge_w = max(200.0, target_w or (float(intent.max_charge_rate_kw or 2.0) * 1000.0))
            if sp_eid:
                if await _set_mode("third_party"):
                    writes += 1
                if await self._async_write_anker_setpoint(
                    hass, config, direction="charge", watts=charge_w
                ):
                    writes += 1
            elif chg_sw_eid:
                if chg_lim_eid:
                    ok_cl, _ = await self._async_write_power_number(hass, chg_lim_eid, charge_w)
                    if ok_cl:
                        writes += 1
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, True)
                if ok_sw:
                    writes += 1
            elif await _set_mode("charge"):
                writes += 1
            return DispatchOutcome(
                applied=writes > 0,
                reason_code="anker_force_charge" if writes > 0 else "anker_charge_noop",
                decision_summary=intent.reason or f"Anker SOLIX charging at {charge_w / 1000.0:.2f} kW.",
            )

        if itype == InverterIntentType.FORCE_EXPORT:
            export_w = max(200.0, target_w or (float(intent.max_export_rate_kw or 2.0) * 1000.0))
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                if ok_sw:
                    writes += 1
            if sp_eid:
                if await _set_mode("third_party"):
                    writes += 1
                if await self._async_write_anker_setpoint(
                    hass, config, direction="discharge", watts=export_w
                ):
                    writes += 1
            elif await _set_mode("discharge"):
                writes += 1
            elif dis_lim_eid:
                ok_dl, _ = await self._async_write_power_number(hass, dis_lim_eid, export_w)
                if ok_dl:
                    writes += 1
            return DispatchOutcome(
                applied=writes > 0,
                reason_code="anker_force_export" if writes > 0 else "anker_export_noop",
                decision_summary=intent.reason or f"Anker SOLIX discharging at {export_w / 1000.0:.2f} kW.",
            )

        return await super().async_execute_intent(hass, config, intent)
