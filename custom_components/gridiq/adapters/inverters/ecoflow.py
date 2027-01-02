"""Zero-touch EcoFlow adapter (`ecoflow_energy` Local Modbus/Cloud, `ecoflow_cloud`, `ecoflow`, `ecoflow_local`, `ef_ble`).

Works seamlessly as either a Primary standalone system or a 1+1 Secondary supplemental battery across:
- **PowerOcean / PowerOcean Plus (Local 3-Phase Modbus & Enhanced):** `select.*battery_mode`
  (`Automatic` / `Hold` / `Charge` / `Discharge`), signed `number.*battery_power` (`-5000..5000 W`),
  `number.*backup_reserve`, and optional `switch.*modbus_control` master gate (enabled before writes,
  restored strictly LAST via deferred baseline restore only if GridIQ enabled it).
- **STREAM / PowerStream (Plug-In Balcony & AC Batteries):** `select.*power_supply_priority` /
  `work_mode`, `number.*custom_load_power` (discharge/output), `number.*ac_charging_power` (charge),
  `number.*backup_reserve_level` / `min_discharge_level`, and `sensor.*solar_in_power` / `pv_power`.
- **Delta 2 / Delta 2 Max / Delta 3 / Delta Pro / Delta Pro 3 / Delta Pro Ultra:** Split
  `total_in_power` / `total_out_power` (or `ac_in_power` / `ac_out_power`) derived into signed
  battery telemetry, `ac_charging_power`, `backup_reserve_level` / `min_discharge_level`, and
  `ac_charge_pause` / `backup_reserve_enabled` switches.

Frenck-hardened `SAFE_PARK`: NEVER overwrites untouched/user-edited `work_mode` when
`intent.restore_work_mode is None`, and never unconditionally disables a user's `modbus_control` switch.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_ECOFLOW,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import (
    collect_candidates_with_state_fallback,
    collect_platform_candidates,
    match_best_entity,
    read_float,
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

_ECOFLOW_PLATFORMS: tuple[str, ...] = (
    "ecoflow_energy",
    "ecoflow_cloud",
    "ecoflow_iot",
    "ecoflow_local",
    "ecoflow_api",
    "ecoflow",
    "ef_ble",
)
_ECOFLOW_TOKENS: tuple[str, ...] = (
    "ecoflow",
    "powerocean",
    "powerstream",
    "powerkit",
    "power_kit",
    "power_hub",
    "powerhub",
    "delta_pro",
    "delta_2",
    "delta_3",
    "stream_ac",
    "stream_ultra",
)

_ECOFLOW_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": (
        "automatic",
        "self-use",
        "self_use",
        "self use",
        "prioritize power supply",
        "auto",
        "normal",
    ),
    "hold": (
        "hold",
        "standby",
        "prioritize power storage",
        "backup",
        "idle",
    ),
    "force_charge": (
        "charge",
        "force_charge",
        "force charge",
        "prioritize power storage",
        "ac_charge",
    ),
    "force_export": (
        "discharge",
        "force_discharge",
        "force discharge",
        "prioritize power supply",
        "feed_in",
    ),
}


class EcoFlowInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for EcoFlow PowerOcean, STREAM, PowerStream & Delta systems."""

    adapter_id = INVERTER_BACKEND_ECOFLOW
    display_name = "EcoFlow — PowerOcean / STREAM / PowerStream / Delta (Auto-Detected)"
    platforms = _ECOFLOW_PLATFORMS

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
                CONF_MIN_SOC_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        return InverterCapabilities(
            supports_direct_export_kw=bool(
                config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
            ),
            supports_direct_charge_kw=bool(
                config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
            ),
            supports_hold_mode=self._has_any_control_entity(config),
            supports_min_soc_write=bool(config.get(CONF_MIN_SOC_ENTITY)),
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=True,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_ECOFLOW_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _ECOFLOW_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_ECOFLOW_PLATFORMS, fallback_tokens=_ECOFLOW_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_level", "main_battery_level", "battery_soc", "soc"),
            exclude=("min", "max", "backup", "reserve", "target", "slave", "extra", "remaining"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_power", "bat_power", "inverter_output_watts"),
            exclude=("grid", "home", "load", "solar", "pv", "in_power", "out_power", "energy", "daily", "setpoint", "limit"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr
        else:
            chg_p = match_best_entity(
                cands, domain="sensor",
                include_any=("total_in_power", "ac_in_power", "battery_charge_power"),
                exclude=("solar", "pv", "energy", "daily", "limit"),
                device_classes=("power",),
            )
            dis_p = match_best_entity(
                cands, domain="sensor",
                include_any=("total_out_power", "ac_out_power", "inverter_output", "battery_discharge_power"),
                exclude=("usb", "type_c", "dc_out", "energy", "daily", "limit"),
                device_classes=("power",),
            )
            if chg_p:
                found[CONF_BATTERY_CHARGE_POWER] = chg_p
            if dis_p:
                found[CONF_BATTERY_DISCHARGE_POWER] = dis_p

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("solar_in_power", "solar_power", "pv_power", "pv1_input_watts"),
            exclude=("energy", "daily", "volts", "current"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("grid_power", "smart_meter_power", "meter_power"),
            exclude=("energy", "daily", "volts", "freq"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("home_load", "home_power", "load_power"),
            exclude=("custom_load", "energy", "daily"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_temperature", "battery_temp", "cell_temp"),
            exclude=("inv", "slave", "extra"),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        # PowerOcean Local Modbus master switch
        mb_sw = match_best_entity(
            cands, domain="switch",
            include_any=("modbus_control", "local_control", "remote_control"),
        )
        if mb_sw:
            found[CONF_PLUGIN_CONTROL_ENABLE_ENTITY] = mb_sw

        wm = match_best_entity(
            cands, domain="select",
            include_any=("battery_mode", "work_mode", "power_supply_priority", "operating_mode"),
            exclude=("timeout", "screen", "beeper"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        # PowerOcean signed battery_power setpoint OR PowerStream custom_load_power
        sp = match_best_entity(
            cands, domain="number",
            include_any=("battery_power", "power_setpoint", "target_power"),
            exclude=("ac_charging", "charge_limit", "discharge_limit", "surplus", "soc", "reserve", "timeout"),
        )
        if sp:
            found[CONF_PLUGIN_POWER_SETPOINT_ENTITY] = sp

        chg_lim = match_best_entity(
            cands, domain="number",
            include_any=("ac_charging_power", "charge_power_limit", "max_charge_power", "charge_limit"),
            exclude=("level", "soc", "discharge", "timeout"),
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands, domain="number",
            include_any=("custom_load_power", "discharge_power_limit", "max_discharge_power", "feed_in_power"),
            exclude=("level", "soc", "ac_charging", "timeout"),
        )
        if dis_lim and dis_lim != sp:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("backup_reserve_level", "backup_reserve", "min_discharge_level", "min_soc"),
            exclude=("max", "generator", "enabled"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        fc_sw = match_best_entity(
            cands, domain="switch",
            include_any=("ac_charge", "charge_schedule", "force_charge"),
            exclude=("pause", "modbus"),
        )
        if fc_sw and fc_sw != mb_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = fc_sw

        return found

    def read_telemetry(self, hass: HomeAssistant, config: dict[str, Any]) -> InverterTelemetry:
        tel = super().read_telemetry(hass, config)
        if not config.get(CONF_BATTERY_POWER):
            chg_eid = str(config.get(CONF_BATTERY_CHARGE_POWER) or "").strip()
            dis_eid = str(config.get(CONF_BATTERY_DISCHARGE_POWER) or "").strip()
            if chg_eid or dis_eid:
                chg_kw = self._read_kw(hass, chg_eid) if chg_eid else 0.0
                dis_kw = self._read_kw(hass, dis_eid) if dis_eid else 0.0
                signed_kw = abs(chg_kw) - abs(dis_kw)
                if bool(config.get(CONF_INVERT_BATTERY_POWER, False)):
                    signed_kw = -signed_kw
                tel.battery_power_kw = round(signed_kw, 3)
        return tel

    def _read_kw(self, hass: HomeAssistant, eid: str) -> float:
        val = read_float(hass, eid)
        if val is None:
            return 0.0
        st = hass.states.get(eid)
        unit = str((st.attributes or {}).get("unit_of_measurement") or "W").strip().lower() if st else "w"
        return val if unit == "kw" else (val / 1000.0)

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
                decision_summary="EcoFlow is running in Read-Only mode (no control entities mapped).",
            )

        mb_eid = str(config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        sp_eid = str(config.get(CONF_PLUGIN_POWER_SETPOINT_ENTITY) or "").strip()
        chg_lim_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        fc_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()

        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(95.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s

        # SAFE_PARK (Frenck-hardened): NEVER overwrite untouched work_mode when restore_work_mode is None,
        # and leave PowerOcean modbus_control switch to deferred restore (last, only if GridIQ enabled it).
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
                ok_w, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="ecoflow_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "EcoFlow restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if fc_sw_eid:
                ok_fc, _ = await self._async_set_switch(hass, fc_sw_eid, False)
                all_ok = all_ok and ok_fc
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ECOFLOW_MODE_OPTIONS["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="ecoflow_self_use",
                decision_summary=intent.reason or "EcoFlow in Automatic / Self-Use mode.",
            )

        # Enable PowerOcean local Modbus control gate first if mapped
        if mb_eid and mb_eid.startswith(("switch.", "input_boolean.")):
            ok_mb, _ = await self._async_set_switch(hass, mb_eid, True)
            all_ok = all_ok and ok_mb

        if itype == InverterIntentType.HOLD_BATTERY:
            if fc_sw_eid:
                await self._async_set_switch(hass, fc_sw_eid, False)
            if dis_lim_eid:
                ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, 0.0)
                all_ok = all_ok and ok_dl
            if sp_eid:
                ok_sp, _ = await self._async_set_number(hass, sp_eid, 0.0)
                all_ok = all_ok and ok_sp
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ECOFLOW_MODE_OPTIONS["hold"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="ecoflow_hold",
                decision_summary=intent.reason or "EcoFlow holding at 0 W (sleeping).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 2.0) * 1000.0)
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
                opt = resolve_select_option(hass, wm_eid, _ECOFLOW_MODE_OPTIONS["force_charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            if fc_sw_eid:
                ok_fc, _ = await self._async_set_switch(hass, fc_sw_eid, True)
                all_ok = all_ok and ok_fc
            return DispatchOutcome(
                applied=all_ok,
                reason_code="ecoflow_force_charge",
                decision_summary=intent.reason or f"EcoFlow charging at {chg_w / 1000.0:.2f} kW.",
            )

        # FORCE_EXPORT / Peak Assist
        dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 0.8) * 1000.0)
        if fc_sw_eid:
            await self._async_set_switch(hass, fc_sw_eid, False)
        if dis_lim_eid:
            ok_dl, _ = await self._async_set_number(hass, dis_lim_eid, self._scale_for_entity(hass, dis_lim_eid, dis_w))
            all_ok = all_ok and ok_dl
        if sp_eid:
            ok_sp, _ = await self._async_set_number(hass, sp_eid, self._scale_for_entity(hass, sp_eid, dis_w))
            all_ok = all_ok and ok_sp
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _ECOFLOW_MODE_OPTIONS["force_export"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="ecoflow_force_export",
            decision_summary=intent.reason or f"EcoFlow discharging at {dis_w / 1000.0:.2f} kW.",
        )
