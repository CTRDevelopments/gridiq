"""Zero-touch Tesla Powerwall 2 / 3 adapter (`teslemetry` / `tesla_fleet` / `tesla_custom` / HA Core `powerwall`)."""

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
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_TESLA_POWERWALL,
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

_POWERWALL_PLATFORMS: tuple[str, ...] = ("teslemetry", "tesla_fleet", "powerwall", "tesla_custom")
_POWERWALL_TOKENS: tuple[str, ...] = ("powerwall", "energy_site", "tesla_energy")
_CAR_EXCLUDE_TOKENS: tuple[str, ...] = ("model_3", "model_y", "model_s", "model_x", "cybertruck", "vehicle", "wall_connector", "charger")

_POWERWALL_MODES: dict[str, tuple[str, ...]] = {
    "self_use": ("self_consumption", "self-powered", "self powered"),
    "hold": ("backup", "backup_only", "self_consumption"),
    "force_charge": ("backup", "self_consumption", "autonomous"),
    "force_export": ("autonomous", "time-based control", "time_based_control"),
}


def _filter_non_vehicle(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in cands if not any(tok in c["blob"] for tok in _CAR_EXCLUDE_TOKENS)]


class TeslaPowerwallInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for Tesla Powerwall 2 / 3 (Core `powerwall`, `teslemetry`, `tesla_fleet`)."""

    adapter_id = INVERTER_BACKEND_TESLA_POWERWALL
    display_name = "Tesla Powerwall 2 / 3 — `teslemetry` / `tesla_fleet` / Core `powerwall` (Auto-Detected)"
    platforms = _POWERWALL_PLATFORMS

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
                CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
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
        if _filter_non_vehicle(collect_platform_candidates(hass, platforms=("powerwall",))):
            return True
        cands = _filter_non_vehicle(collect_platform_candidates(hass, platforms=_POWERWALL_PLATFORMS))
        if any("backup_reserve" in c["blob"] or "powerwall" in c["blob"] or "percentage_charged" in c["blob"] for c in cands):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any("powerwall" in str(getattr(st, "entity_id", "")).lower() for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = _filter_non_vehicle(
            collect_candidates_with_state_fallback(
                hass, platforms=_POWERWALL_PLATFORMS, fallback_tokens=_POWERWALL_TOKENS
            )
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("percentage_charged", "powerwall_charge", "battery_percentage", "soc"),
            exclude=("reserve", "backup", "min", "max", "vehicle"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("powerwall_battery_now", "battery_power", "site_battery_power"),
            exclude=("energy", "import", "export", "daily", "vehicle"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr
            found[CONF_INVERT_BATTERY_POWER] = True

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("powerwall_solar_now", "solar_power"),
            exclude=("energy", "daily", "import", "export"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("powerwall_site_now", "grid_power", "site_power"),
            exclude=("energy", "daily", "import", "export", "status", "services"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("powerwall_load_now", "load_power", "home_power"),
            exclude=("energy", "daily", "import", "export"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        wm = match_best_entity(
            cands, domain="select",
            include_any=("operation_mode", "operating_mode", "work_mode"),
            exclude=("allow_export", "export"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("backup_reserve", "reserve_percentage", "min_soc"),
            exclude=("vehicle", "charge_limit"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        chg_sw = match_best_entity(
            cands, domain="switch",
            include_any=("allow_charging_from_grid", "grid_charging", "charge_from_grid"),
        )
        if chg_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = chg_sw

        exp_sel = match_best_entity(
            cands, domain="select",
            include_any=("allow_export", "export_rule"),
        )
        if exp_sel and exp_sel != wm:
            found[CONF_PLUGIN_CONTROL_ENABLE_ENTITY] = exp_sel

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
                decision_summary="Tesla Powerwall is running in Read-Only mode (Core powerwall telemetry only — add Teslemetry or Tesla Fleet for write control).",
            )

        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        exp_sel_eid = str(config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()

        itype = intent.intent
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(0.0, min(100.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s

        if itype == InverterIntentType.SAFE_PARK:
            if wm_eid and intent.restore_work_mode:
                ok_w, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="powerwall_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Tesla Powerwall restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                all_ok = all_ok and ok_sw
            if exp_sel_eid and exp_sel_eid.startswith(("select.", "input_select.")):
                pv_opt = resolve_select_option(hass, exp_sel_eid, ("pv_only", "solar_only", "never"))
                if pv_opt:
                    ok_e, _ = await self._async_set_select(hass, exp_sel_eid, pv_opt)
                    all_ok = all_ok and ok_e
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _POWERWALL_MODES["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="powerwall_self_use",
                decision_summary=intent.reason or "Tesla Powerwall in Self-Powered mode.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if chg_sw_eid:
                await self._async_set_switch(hass, chg_sw_eid, False)
            if min_soc_eid and intent.target_soc_pct is None:
                ok_s, _ = await self._async_set_number(hass, min_soc_eid, 100.0)
                all_ok = all_ok and ok_s
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _POWERWALL_MODES["hold"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="powerwall_hold",
                decision_summary=intent.reason or "Tesla Powerwall holding charge (Backup / Reserve).",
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
                opt = resolve_select_option(hass, wm_eid, _POWERWALL_MODES["force_charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="powerwall_force_charge",
                decision_summary=intent.reason or "Tesla Powerwall charging from grid.",
            )

        if chg_sw_eid:
            await self._async_set_switch(hass, chg_sw_eid, False)
        if exp_sel_eid and exp_sel_eid.startswith(("select.", "input_select.")):
            bat_opt = resolve_select_option(hass, exp_sel_eid, ("battery_ok", "everything", "all"))
            if bat_opt:
                ok_e, _ = await self._async_set_select(hass, exp_sel_eid, bat_opt)
                all_ok = all_ok and ok_e
        if min_soc_eid and intent.target_soc_pct is not None:
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(95.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _POWERWALL_MODES["force_export"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="powerwall_force_export",
            decision_summary=intent.reason or "Tesla Powerwall exporting in Time-Based Control (battery_ok).",
        )
