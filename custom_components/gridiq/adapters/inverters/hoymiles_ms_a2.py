"""Zero-touch Hoymiles MS-A2 / HiBattery Local MQTT adapter."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_HOYMILES_MS_A2,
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

_HOYMILES_PLATFORMS: tuple[str, ...] = ("hoymiles_ms_a2", "hoymiles_ms", "hoymiles")
_HOYMILES_TOKENS: tuple[str, ...] = ("msa_", "msa-", "ms_a2", "hoymiles_ms", "hibattery")

_HOYMILES_EMS_OPTIONS: dict[str, tuple[str, ...]] = {
    "general": ("general", "self_consumption", "auto", "normal"),
    "mqtt_ctrl": ("mqtt_ctrl", "mqtt", "manual", "remote"),
}


class HoymilesMSA2InverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected Local MQTT adapter for Hoymiles MS-A2 / HiBattery AC plug-in batteries."""

    adapter_id = INVERTER_BACKEND_HOYMILES_MS_A2
    display_name = "Hoymiles MS-A2 / HiBattery — Local MQTT (Auto-Detected)"
    platforms = _HOYMILES_PLATFORMS

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=False,
        supports_island_mode=False,
        supports_three_phase=False,
        supports_split_grid_sensors=True,
        requires_keepalive_refresh=True,
        min_soc_step_pct=1,
        max_writable_reserve_soc=95,
        supports_battery_temp=True,
    )

    def __init__(self) -> None:
        self._last_power_ctrl_by_eid: dict[str, float] = {}

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return bool(config.get(CONF_WORK_MODE_ENTITY) or config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY))

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        has_sp = bool(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY))
        return InverterCapabilities(
            supports_direct_export_kw=has_sp,
            supports_direct_charge_kw=has_sp,
            supports_hold_mode=self._has_any_control_entity(config),
            supports_min_soc_write=bool(config.get(CONF_MIN_SOC_ENTITY)),
            supports_island_mode=False,
            supports_three_phase=False,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=has_sp,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_HOYMILES_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _HOYMILES_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_HOYMILES_PLATFORMS, fallback_tokens=_HOYMILES_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("soc", "battery_soc", "state_of_charge"),
            exclude=("min", "max", "cutoff"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("sys_bat_p", "bat_p", "battery_power", "grid_on_p"),
            exclude=("pv", "solar", "plug", "energy"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("sys_pv_p", "pv_p", "pv_power", "solar_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("grid_power", "meter_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("sys_plug_p", "home_power", "load_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("bat_temp", "battery_temp", "temp"),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        ems = match_best_entity(
            cands, domain="select",
            include_any=("ems_mode", "work_mode", "operating_mode"),
        )
        if ems:
            found[CONF_WORK_MODE_ENTITY] = ems

        pctrl = match_best_entity(
            cands, domain="number",
            include_any=("power_ctrl", "power_setpoint", "active_power"),
        )
        if pctrl:
            found[CONF_PLUGIN_POWER_SETPOINT_ENTITY] = pctrl

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("min_soc", "discharge_cutoff", "reserve_soc"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        return found

    def _apply_keepalive_dither(self, hass: HomeAssistant, eid: str, target_w: float) -> float:
        st = hass.states.get(eid)
        step = float((st.attributes or {}).get("step", 0.1)) if st else 0.1
        dither = 0.1 if step <= 0.1 else min(1.0, step)
        prev = self._last_power_ctrl_by_eid.get(eid)
        val = round(target_w, 1)
        if prev is not None and abs(prev - val) < 1e-4:
            max_v = float((st.attributes or {}).get("max", 2000.0)) if st else 2000.0
            val = round(val - dither if (val + dither) > max_v else val + dither, 1)
        self._last_power_ctrl_by_eid[eid] = val
        return val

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
                decision_summary="Hoymiles MS-A2 is running in Read-Only mode (no control entities mapped).",
            )

        ems_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        pctrl_eid = str(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or "").strip()
        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if itype == InverterIntentType.SAFE_PARK:
            if pctrl_eid:
                self._last_power_ctrl_by_eid.pop(pctrl_eid, None)
                ok_p, _ = await self._async_set_number(hass, pctrl_eid, 0.0)
                all_ok = all_ok and ok_p
            if ems_eid and intent.restore_work_mode:
                ok_m, _ = await self._async_set_select(hass, ems_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_m
            return DispatchOutcome(
                applied=all_ok,
                reason_code="hoymiles_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Hoymiles MS-A2 restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if pctrl_eid:
                self._last_power_ctrl_by_eid.pop(pctrl_eid, None)
                ok_p, _ = await self._async_set_number(hass, pctrl_eid, 0.0)
                all_ok = all_ok and ok_p
            if ems_eid:
                opt = resolve_select_option(hass, ems_eid, _HOYMILES_EMS_OPTIONS["general"])
                if opt:
                    ok_m, _ = await self._async_set_select(hass, ems_eid, opt)
                    all_ok = all_ok and ok_m
            return DispatchOutcome(
                applied=all_ok,
                reason_code="hoymiles_self_use",
                decision_summary=intent.reason or "Hoymiles MS-A2 returned to general self-consumption.",
            )

        if ems_eid:
            mqtt_opt = resolve_select_option(hass, ems_eid, _HOYMILES_EMS_OPTIONS["mqtt_ctrl"])
            if mqtt_opt:
                ok_m, _ = await self._async_set_select(hass, ems_eid, mqtt_opt)
                all_ok = all_ok and ok_m

        if itype == InverterIntentType.HOLD_BATTERY:
            cmd_w = 0.0
            reason_code = "hoymiles_hold"
            summary = intent.reason or "Hoymiles MS-A2 holding at 0 W (sleeping)."
        elif itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 1.0) * 1000.0)
            cmd_w = -chg_w
            reason_code = "hoymiles_force_charge"
            summary = intent.reason or f"Hoymiles MS-A2 charging at {chg_w / 1000.0:.2f} kW."
        else:
            dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 0.8) * 1000.0)
            cmd_w = dis_w
            reason_code = "hoymiles_force_export"
            summary = intent.reason or f"Hoymiles MS-A2 discharging at {dis_w / 1000.0:.2f} kW."

        if pctrl_eid:
            val_w = self._apply_keepalive_dither(hass, pctrl_eid, cmd_w)
            ok_p, _ = await self._async_set_number(hass, pctrl_eid, val_w)
            all_ok = all_ok and ok_p

        return DispatchOutcome(
            applied=all_ok,
            reason_code=reason_code,
            decision_summary=summary,
        )
