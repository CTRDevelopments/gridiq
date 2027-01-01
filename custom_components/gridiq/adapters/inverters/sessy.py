"""Zero-touch Sessy Smart Battery adapter (`PimDoos/ha-sessy` Local Open API)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_SESSY,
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

_SESSY_PLATFORMS: tuple[str, ...] = ("sessy",)

_SESSY_STRATEGY_OPTIONS: dict[str, tuple[str, ...]] = {
    "api": ("power_strategy_api", "api", "open api", "open"),
    "self_use": ("power_strategy_nom", "nom", "zero on the meter", "self consumption"),
    "idle": ("power_strategy_idle", "idle", "standby", "off"),
}


class SessyInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected local Open API adapter for Sessy AC-coupled home batteries (`ha-sessy`)."""

    adapter_id = INVERTER_BACKEND_SESSY
    display_name = "Sessy — Smart Home Battery Local API (`ha-sessy`, Auto-Detected)"
    platforms = _SESSY_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=False,
        supports_island_mode=False,
        supports_three_phase=False,
        supports_split_grid_sensors=True,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
        max_writable_reserve_soc=95,
        supports_battery_temp=False,
    )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return bool(config.get(CONF_WORK_MODE_ENTITY) or config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY))

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        has_sp = bool(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_sp,
            supports_direct_charge_kw=has_sp,
            supports_hold_mode=self._has_any_control_entity(config),
            supports_min_soc_write=False,
            supports_island_mode=False,
            supports_three_phase=False,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=False,
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_SESSY_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any("sessy" in str(getattr(st, "entity_id", "")).lower() for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_SESSY_PLATFORMS, fallback_tokens=("sessy",)
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("state_of_charge", "soc"),
            exclude=("min", "max"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("output_power", "battery_power", "power"),
            exclude=("p1", "ct_", "meter", "grid", "renewable", "solar", "setpoint", "energy", "daily", "phase"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("renewable", "solar_power", "pv_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("p1_power", "ct_power", "net_power", "grid_power", "meter_power"),
            exclude=("energy", "daily", "phase", "setpoint"),
            device_classes=("power",),
        )
        if grid and grid != bpwr:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("home_power", "load_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        strat = match_best_entity(
            cands, domain="select",
            include_any=("power_strategy", "strategy", "mode"),
        )
        if strat:
            found[CONF_WORK_MODE_ENTITY] = strat

        sp = match_best_entity(
            cands, domain="number",
            include_any=("power_setpoint", "setpoint"),
            exclude=("grid_target", "min", "max"),
        )
        if sp:
            found[CONF_PLUGIN_POWER_SETPOINT_ENTITY] = sp

        return found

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
                decision_summary="Sessy is running in Read-Only mode (no control entities mapped).",
            )

        strat_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        sp_eid = str(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or "").strip()
        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if itype == InverterIntentType.SAFE_PARK:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if strat_eid and intent.restore_work_mode:
                ok_s, _ = await self._async_set_select(hass, strat_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_s
            return DispatchOutcome(
                applied=all_ok,
                reason_code="sessy_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Sessy restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if strat_eid:
                opt = resolve_select_option(hass, strat_eid, _SESSY_STRATEGY_OPTIONS["self_use"])
                if opt:
                    ok_s, _ = await self._async_set_select(hass, strat_eid, opt)
                    all_ok = all_ok and ok_s
            return DispatchOutcome(
                applied=all_ok,
                reason_code="sessy_self_use",
                decision_summary=intent.reason or "Sessy returned to NOM self-consumption.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if strat_eid:
                opt = resolve_select_option(hass, strat_eid, _SESSY_STRATEGY_OPTIONS["idle"]) or resolve_select_option(hass, strat_eid, _SESSY_STRATEGY_OPTIONS["api"])
                if opt:
                    ok_s, _ = await self._async_set_select(hass, strat_eid, opt)
                    all_ok = all_ok and ok_s
            return DispatchOutcome(
                applied=all_ok,
                reason_code="sessy_hold",
                decision_summary=intent.reason or "Sessy holding at 0 W (sleeping).",
            )

        if strat_eid:
            api_opt = resolve_select_option(hass, strat_eid, _SESSY_STRATEGY_OPTIONS["api"])
            if api_opt:
                ok_s, _ = await self._async_set_select(hass, strat_eid, api_opt)
                all_ok = all_ok and ok_s

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 2.2) * 1000.0)
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, round(-chg_w, 1))
                all_ok = all_ok and ok_sp
            return DispatchOutcome(
                applied=all_ok,
                reason_code="sessy_force_charge",
                decision_summary=intent.reason or f"Sessy charging at {chg_w / 1000.0:.2f} kW.",
            )

        dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 1.7) * 1000.0)
        if sp_eid:
            ok_sp, _ = await self._async_set_number(hass, sp_eid, round(dis_w, 1))
            all_ok = all_ok and ok_sp
        return DispatchOutcome(
            applied=all_ok,
            reason_code="sessy_force_export",
            decision_summary=intent.reason or f"Sessy discharging at {dis_w / 1000.0:.2f} kW.",
        )
