"""Zero-touch Marstek Venus Battery adapter (`marstek_venus_modbus` / `marstek_modbus_suite` / `marstek_local_api`).

Works seamlessly as either a Primary standalone battery or a 1+1 Secondary supplemental battery.
Frenck & Sigenergy-hardened hardware safety invariants:
- Enables the RS485 Control Mode master switch (`plugin_control_enable_entity`) before writing
  active commands, and NEVER unconditionally turns it off on `SAFE_PARK` (deferred restore turns
  it off LAST only if GridIQ originally captured it `off` and enabled it itself).
- On `SAFE_PARK`, NEVER overwrites an untouched or user-edited `work_mode` when
  `intent.restore_work_mode is None`.
- Writes BOTH max charge/discharge ceiling AND active power setpoint registers so firmware
  never clamps or ignores GridIQ commands.
- Enforces Venus's 12% minimum reserve SoC floor.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_MARSTEK_VENUS,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
)
from ..discovery import (
    collect_candidates_with_state_fallback,
    collect_platform_candidates,
    match_best_entity,
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

_MARSTEK_PLATFORMS: tuple[str, ...] = (
    "marstek_venus_modbus",
    "marstek_modbus_suite",
    "marstek_modbus",
    "marstek_local_api",
    "marstek",
)
_MARSTEK_FALLBACK_TOKENS: tuple[str, ...] = ("marstek", "venus_e", "venus_d", "venus_c", "venus_a")

_MARSTEK_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": ("anti_feed", "anti-feed", "self_consumption", "self consumption", "auto", "ai", "normal"),
    "hold": ("standby", "stop", "idle", "manual", "hold", "backup"),
    "force_charge": ("force_charge", "force charge", "charge", "manual", "ups"),
    "force_export": ("force_discharge", "force discharge", "discharge", "manual", "export"),
}


class MarstekVenusInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected local Modbus TCP / Local API adapter for Marstek Venus (A/C/D/E) batteries."""

    adapter_id = INVERTER_BACKEND_MARSTEK_VENUS
    display_name = "Marstek Venus — Local Modbus TCP / Local API (Auto-Detected)"
    platforms = _MARSTEK_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=False,
        supports_split_grid_sensors=True,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
        max_writable_reserve_soc=95,
        supports_battery_temp=True,
    )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            config.get(k)
            for k in (
                CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
                CONF_PLUGIN_POWER_SETPOINT_ENTITY,
                CONF_WORK_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        has_ctrl = self._has_any_control_entity(config)
        return InverterCapabilities(
            supports_direct_export_kw=bool(
                config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
            ),
            supports_direct_charge_kw=bool(
                config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
            ),
            supports_hold_mode=has_ctrl,
            supports_min_soc_write=bool(config.get(CONF_MIN_SOC_ENTITY)),
            supports_island_mode=False,
            supports_three_phase=False,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_MARSTEK_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any("marstek" in str(getattr(st, "entity_id", "")).lower() for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_MARSTEK_PLATFORMS, fallback_tokens=_MARSTEK_FALLBACK_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_soc", "soc", "state_of_charge"),
            exclude=("min", "max", "target", "backup", "cutoff"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("ac_power", "battery_power", "inverter_power", "active_power"),
            exclude=("grid", "home", "load", "pv", "solar", "max", "limit", "setpoint", "total_energy", "daily"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("pv_power", "solar_power"),
            exclude=("daily", "total", "energy"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("grid_power", "meter_power", "ct_power"),
            exclude=("daily", "total", "energy", "voltage", "freq"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("home_power", "load_power", "house_power"),
            exclude=("daily", "total", "energy"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_temp", "cell_temp", "internal_temp"),
            exclude=("inverter", "mosfet"),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        rs485_sw = match_best_entity(
            cands, domain="switch",
            include_any=("rs485_control", "rs485_steuermodus", "rs485", "control_mode", "modbus_control"),
        )
        if rs485_sw:
            found[CONF_PLUGIN_CONTROL_ENABLE_ENTITY] = rs485_sw

        wm = match_best_entity(
            cands, domain="select",
            include_any=("user_work_mode", "force_mode", "work_mode", "benutzer_modus", "operating_mode"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        sp = match_best_entity(
            cands, domain="number",
            include_any=("power_setpoint", "set_power", "forged_power", "entladeleistung_einstellen", "discharge_power_set", "charge_power_set"),
            exclude=("max", "limit", "soc"),
        )
        if sp:
            found[CONF_PLUGIN_POWER_SETPOINT_ENTITY] = sp

        chg_lim = match_best_entity(
            cands, domain="number",
            include_any=("max_charge_power", "charge_power_limit", "maximale_ladeleistung"),
            exclude=("soc", "discharge", "entlade"),
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands, domain="number",
            include_any=("max_discharge_power", "discharge_power_limit", "maximale_entladeleistung"),
            exclude=("soc", "max_charge_power", "charge_power_limit", "ladeleistung"),
        )
        if dis_lim and dis_lim != sp:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("min_soc", "discharge_cutoff", "backup_soc", "reserve_soc"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        fc_sw = match_best_entity(
            cands, domain="switch",
            include_any=("force_charge", "grid_charge", "charge_enable"),
            exclude=("rs485", "discharge"),
        )
        if fc_sw and fc_sw != rs485_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = fc_sw

        fd_sw = match_best_entity(
            cands, domain="switch",
            include_any=("force_discharge", "discharge_enable"),
            exclude=("rs485",),
        )
        if fd_sw and fd_sw != rs485_sw:
            found[CONF_FORCE_DISCHARGE_SWITCH_ENTITY] = fd_sw

        return found

    def _scale_for_entity(self, hass: HomeAssistant, eid: str, watts: float) -> float:
        st = hass.states.get(eid)
        unit = str((st.attributes or {}).get("unit_of_measurement") or "W").strip().lower() if st else "w"
        return round(watts / 1000.0, 3) if unit == "kw" else round(watts, 1)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="read_only_no_control_entities",
                decision_summary="Marstek Venus is running in Read-Only mode (no control entities mapped).",
            )

        rs485_eid = str(config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        sp_eid = str(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or "").strip()
        chg_lim_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        fc_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        fd_sw_eid = str(config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY) or "").strip()

        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            soc_val = max(12.0, min(95.0, float(intent.target_soc_pct)))
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, soc_val)
            all_ok = all_ok and ok_s

        if itype == InverterIntentType.SAFE_PARK:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if chg_lim_eid and intent.restore_charge_limit is not None:
                ok_cl, _ = await self._async_set_number(hass, chg_lim_eid, float(intent.restore_charge_limit))
                all_ok = all_ok and ok_cl
            if dis_lim_eid and intent.restore_discharge_limit is not None:
                ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_dl
            if wm_eid and intent.restore_work_mode:
                ok_wm, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_wm
            return DispatchOutcome(
                applied=all_ok,
                reason_code="marstek_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Marstek Venus restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if fc_sw_eid:
                ok_fc, _ = await self._async_set_switch(hass, fc_sw_eid, False)
                all_ok = all_ok and ok_fc
            if fd_sw_eid:
                ok_fd, _ = await self._async_set_switch(hass, fd_sw_eid, False)
                all_ok = all_ok and ok_fd
            if chg_lim_eid and intent.restore_charge_limit is not None:
                ok_cl, _ = await self._async_set_number(hass, chg_lim_eid, float(intent.restore_charge_limit))
                all_ok = all_ok and ok_cl
            if dis_lim_eid and intent.restore_discharge_limit is not None:
                ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_dl
            if wm_eid:
                wm_opt = resolve_select_option(hass, wm_eid, _MARSTEK_MODE_OPTIONS["self_use"])
                if wm_opt:
                    ok_wm, _ = await self._async_set_select(hass, wm_eid, wm_opt)
                    all_ok = all_ok and ok_wm
            return DispatchOutcome(
                applied=all_ok,
                reason_code="marstek_self_use",
                decision_summary=intent.reason or "Marstek Venus in passive self-consumption.",
            )

        if rs485_eid:
            ok_rs, _ = await self._async_set_switch(hass, rs485_eid, True)
            all_ok = all_ok and ok_rs

        if itype == InverterIntentType.HOLD_BATTERY:
            if fc_sw_eid:
                await self._async_set_switch(hass, fc_sw_eid, False)
            if fd_sw_eid:
                await self._async_set_switch(hass, fd_sw_eid, False)
            if dis_lim_eid:
                ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, 0.0)
                all_ok = all_ok and ok_dl
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if wm_eid:
                hold_opt = resolve_select_option(hass, wm_eid, _MARSTEK_MODE_OPTIONS["hold"])
                if hold_opt:
                    ok_wm, _ = await self._async_set_select(hass, wm_eid, hold_opt)
                    all_ok = all_ok and ok_wm
            return DispatchOutcome(
                applied=all_ok,
                reason_code="marstek_hold",
                decision_summary=intent.reason or "Marstek Venus holding at 0 W (sleeping).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 2.5) * 1000.0)
            if fd_sw_eid:
                await self._async_set_switch(hass, fd_sw_eid, False)
            if chg_lim_eid:
                ok_cl, _ = await self._async_set_number(hass, chg_lim_eid, self._scale_for_entity(hass, chg_lim_eid, chg_w))
                all_ok = all_ok and ok_cl
            if sp_eid:
                st_sp = hass.states.get(sp_eid)
                is_signed = float((st_sp.attributes or {}).get("min", 0.0)) < 0.0 if st_sp else False
                sp_val = self._scale_for_entity(hass, sp_eid, -chg_w if is_signed else chg_w)
                ok_sp, _ = await self._async_set_number(hass, sp_eid, sp_val)
                all_ok = all_ok and ok_sp
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _MARSTEK_MODE_OPTIONS["force_charge"])
                if opt:
                    ok_wm, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_wm
            if fc_sw_eid:
                ok_fc, _ = await self._async_set_switch(hass, fc_sw_eid, True)
                all_ok = all_ok and ok_fc
            return DispatchOutcome(
                applied=all_ok,
                reason_code="marstek_force_charge",
                decision_summary=intent.reason or f"Marstek Venus charging at {chg_w / 1000.0:.2f} kW.",
            )

        dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 2.5) * 1000.0)
        if fc_sw_eid:
            await self._async_set_switch(hass, fc_sw_eid, False)
        if dis_lim_eid:
            ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, self._scale_for_entity(hass, dis_lim_eid, dis_w))
            all_ok = all_ok and ok_dl
        if sp_eid:
            ok_sp, _ = await self._async_set_number(hass, sp_eid, self._scale_for_entity(hass, sp_eid, dis_w))
            all_ok = all_ok and ok_sp
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _MARSTEK_MODE_OPTIONS["force_export"])
            if opt:
                ok_wm, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_wm
        if fd_sw_eid:
            ok_fd, _ = await self._async_set_switch(hass, fd_sw_eid, True)
            all_ok = all_ok and ok_fd
        return DispatchOutcome(
            applied=all_ok,
            reason_code="marstek_force_export",
            decision_summary=intent.reason or f"Marstek Venus discharging at {dis_w / 1000.0:.2f} kW.",
        )
