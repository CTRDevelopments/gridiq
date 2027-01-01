"""Zero-touch Enphase IQ Gateway + IQ Battery adapter (HA Core `enphase_envoy`)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_ENPHASE_ENVOY,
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

_ENPHASE_PLATFORMS: tuple[str, ...] = ("enphase_envoy",)
_ENPHASE_TOKENS: tuple[str, ...] = ("envoy_", "enphase_envoy", "iq_battery")

_ENPHASE_MODES: dict[str, tuple[str, ...]] = {
    "self_use": ("self_consumption", "self-consumption", "self consumption"),
    "hold": ("backup", "full_backup", "full backup"),
    "force_charge": ("backup", "full_backup", "savings"),
    "force_export": ("savings", "savings_mode", "self_consumption"),
}


class EnphaseEnvoyInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected HA Core `enphase_envoy` adapter for Enphase IQ Gateway + IQ Battery."""

    adapter_id = INVERTER_BACKEND_ENPHASE_ENVOY
    display_name = "Enphase IQ Gateway / IQ Battery — HA Core (`enphase_envoy`, Auto-Detected)"
    platforms = _ENPHASE_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=False,
        supports_direct_charge_kw=False,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=True,
        supports_split_grid_sensors=False,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
        max_writable_reserve_soc=100,
        supports_battery_temp=False,
    )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            config.get(k)
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        return InverterCapabilities(
            supports_direct_export_kw=False,
            supports_direct_charge_kw=False,
            supports_hold_mode=bool(config.get(CONF_WORK_MODE_ENTITY) or config.get(CONF_MIN_SOC_ENTITY)),
            supports_min_soc_write=bool(config.get(CONF_MIN_SOC_ENTITY)),
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=False,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=100,
            supports_battery_temp=False,
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_ENPHASE_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _ENPHASE_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_ENPHASE_PLATFORMS, fallback_tokens=_ENPHASE_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("battery", "state_of_charge", "soc"),
            exclude=("reserve", "capacity", "power", "energy", "encharge_"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("aggregate_battery_power", "battery_power", "encharge_power"),
            exclude=("energy", "daily", "lifetime", "capacity"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr
            found[CONF_INVERT_BATTERY_POWER] = True

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("current_power_production", "power_production", "solar_production"),
            exclude=("energy", "today", "seven", "lifetime", "l1", "l2", "l3"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("current_net_power_consumption", "net_power_consumption", "grid_power"),
            exclude=("energy", "today", "lifetime", "l1", "l2", "l3"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("current_power_consumption", "power_consumption", "home_power"),
            exclude=("net_power", "energy", "today", "lifetime", "l1", "l2", "l3"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        wm = match_best_entity(
            cands, domain="select",
            include_any=("storage_mode", "battery_mode", "profile"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("reserve_battery_level", "battery_reserve", "min_soc"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        chg_sw = match_best_entity(
            cands, domain="switch",
            include_any=("charge_from_grid", "grid_charge"),
        )
        if chg_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = chg_sw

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
                decision_summary="Enphase IQ Battery is running in Read-Only mode (no storage controls mapped).",
            )

        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()

        itype = intent.intent
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(100.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s

        if itype == InverterIntentType.SAFE_PARK:
            if wm_eid and intent.restore_work_mode:
                ok_w, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="enphase_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Enphase IQ Battery restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                all_ok = all_ok and ok_sw
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ENPHASE_MODES["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="enphase_self_use",
                decision_summary=intent.reason or "Enphase IQ Battery in Self-Consumption mode.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if chg_sw_eid:
                await self._async_set_switch(hass, chg_sw_eid, False)
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ENPHASE_MODES["hold"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="enphase_hold",
                decision_summary=intent.reason or "Enphase IQ Battery holding charge (Backup mode).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, True)
                all_ok = all_ok and ok_sw
            if min_soc_eid:
                target_soc = max(10.0, min(100.0, float(intent.target_soc_pct or 100.0)))
                ok_s, _ = await self._async_set_number(hass, min_soc_eid, target_soc)
                all_ok = all_ok and ok_s
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ENPHASE_MODES["force_charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="enphase_force_charge",
                decision_summary=intent.reason or "Enphase IQ Battery charging from grid.",
            )

        if chg_sw_eid:
            await self._async_set_switch(hass, chg_sw_eid, False)
        if min_soc_eid and intent.target_soc_pct is not None:
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(95.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _ENPHASE_MODES["force_export"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="enphase_force_export",
            decision_summary=intent.reason or "Enphase IQ Battery discharging in Savings mode.",
        )
