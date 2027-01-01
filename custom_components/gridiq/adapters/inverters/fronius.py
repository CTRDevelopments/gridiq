"""Zero-touch Fronius GEN24 / Symo / Primo adapter (HA Core `fronius` + Local Modbus / SunSpec)."""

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
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_FRONIUS,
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
)
from .base_ha_entity import BaseHAEntityInverterAdapter
from .solax_modbus import resolve_select_option

_LOGGER = logging.getLogger(__name__)

_FRONIUS_PLATFORMS: tuple[str, ...] = ("fronius", "fronius_modbus", "fronius_gen24_modbus", "sunspec")
_FRONIUS_TOKENS: tuple[str, ...] = ("fronius", "solarnet", "gen24", "symo_gen24", "primo_gen24")

_FRONIUS_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": ("automatic", "auto", "normal", "self_consumption", "0"),
    "hold": ("discharge_limit", "hold", "standby", "charge_and_discharge_limit", "2"),
    "force_charge": ("force_charge", "charge_limit", "charge", "1"),
    "force_export": ("force_discharge", "discharge", "export", "3"),
}


class FroniusInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for Fronius GEN24 / Symo / Primo (HA Core + Modbus TCP / SunSpec)."""

    adapter_id = INVERTER_BACKEND_FRONIUS
    display_name = "Fronius GEN24 / Symo / Primo — HA Core & Local Modbus (Auto-Detected)"
    platforms = _FRONIUS_PLATFORMS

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
        supports_battery_temp=True,
    )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return any(
            config.get(k)
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        has_ctrl = self._has_any_control_entity(config)
        return InverterCapabilities(
            supports_direct_export_kw=bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or config.get(CONF_WORK_MODE_ENTITY)),
            supports_direct_charge_kw=bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or config.get(CONF_WORK_MODE_ENTITY)),
            supports_hold_mode=has_ctrl,
            supports_min_soc_write=bool(config.get(CONF_MIN_SOC_ENTITY)),
            supports_island_mode=False,
            supports_three_phase=True,
            supports_split_grid_sensors=False,
            requires_keepalive_refresh=False,
            min_soc_step_pct=1,
            max_writable_reserve_soc=95,
            supports_battery_temp=bool(config.get(CONF_BATTERY_TEMP)),
        )

    def is_available(self, hass: HomeAssistant) -> bool:
        if collect_platform_candidates(hass, platforms=_FRONIUS_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _FRONIUS_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_FRONIUS_PLATFORMS, fallback_tokens=_FRONIUS_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("state_of_charge", "battery_soc", "soc"),
            exclude=("min", "max", "reserve", "target", "cutoff"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("power_battery", "battery_power", "dc_power_battery"),
            exclude=("energy", "daily", "limit", "max", "charge_rate", "discharge_rate"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr
            found[CONF_INVERT_BATTERY_POWER] = True

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("power_photovoltaics", "pv_power", "power_ac_fronius", "solar_power"),
            exclude=("energy", "daily", "total", "year", "battery", "grid", "load"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("power_grid", "smart_meter_power_real", "power_real_sum", "grid_power"),
            exclude=("phase", "l1", "l2", "l3", "energy", "daily", "reactive", "apparent"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("power_load", "home_power", "load_power"),
            exclude=("energy", "daily"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("temperature_cell", "battery_temperature", "battery_temp"),
            exclude=("inverter",),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        wm = match_best_entity(
            cands, domain="select",
            include_any=("storage_control_mode", "battery_control_mode", "storctl_mod", "work_mode"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("minimum_reserve", "minrsvpct", "backup_reserve", "min_soc"),
            exclude=("max",),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        chg_lim = match_best_entity(
            cands, domain="number",
            include_any=("maximum_charge_power", "max_charge_rate", "charge_power_limit", "inwrte"),
            exclude=("discharge", "soc"),
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands, domain="number",
            include_any=("maximum_discharge_power", "max_discharge_rate", "discharge_power_limit", "outwrte"),
            exclude=("maximum_charge", "max_charge", "soc"),
        )
        if dis_lim:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

        grid_chg_sw = match_best_entity(
            cands, domain="switch",
            include_any=("allow_grid_charging", "grid_charging", "charge_from_grid"),
        )
        if grid_chg_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = grid_chg_sw

        return found

    def read_telemetry(self, hass: HomeAssistant, config: dict[str, Any]) -> InverterTelemetry:
        tel = super().read_telemetry(hass, config)
        tel.home_power_kw = abs(tel.home_power_kw)
        return tel

    def _scale_for_entity(self, hass: HomeAssistant, eid: str, watts: float, rated_w: float = 10000.0) -> float:
        st = hass.states.get(eid)
        attrs = (st.attributes or {}) if st else {}
        unit = str(attrs.get("unit_of_measurement") or "W").strip().lower()
        if unit == "%":
            return round(max(0.0, min(100.0, (watts / max(500.0, rated_w)) * 100.0)), 1)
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
                decision_summary="Fronius is running in Read-Only mode (Solar API telemetry only — enable Fronius Modbus/SunSpec controls to write).",
            )

        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_lim_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        grid_chg_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()

        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        rated_w = max(3000.0, float(intent.max_charge_rate_kw or intent.max_export_rate_kw or 6.0) * 1000.0)
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(95.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s

        if itype == InverterIntentType.SAFE_PARK:
            if chg_lim_eid and intent.restore_charge_limit is not None:
                ok_c, _ = await self._async_set_number(hass, chg_lim_eid, float(intent.restore_charge_limit))
                all_ok = all_ok and ok_c
            if dis_lim_eid and intent.restore_discharge_limit is not None:
                ok_d, _ = await self._async_set_number(hass, dis_lim_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_d
            if wm_eid and intent.restore_work_mode:
                ok_w, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="fronius_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Fronius GEN24 restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if grid_chg_eid:
                ok_sw, _ = await self._async_set_switch(hass, grid_chg_eid, False)
                all_ok = all_ok and ok_sw
            if dis_lim_eid and intent.restore_discharge_limit is not None:
                ok_d, _ = await self._async_set_number(hass, dis_lim_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_d
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _FRONIUS_MODE_OPTIONS["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="fronius_self_use",
                decision_summary=intent.reason or "Fronius GEN24 in Automatic self-consumption.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if grid_chg_eid:
                await self._async_set_switch(hass, grid_chg_eid, False)
            if dis_lim_eid:
                ok_d, _ = await self._async_set_number(hass, dis_lim_eid, 0.0)
                all_ok = all_ok and ok_d
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _FRONIUS_MODE_OPTIONS["hold"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="fronius_hold",
                decision_summary=intent.reason or "Fronius GEN24 holding battery (0 W discharge limit).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else rated_w
            if grid_chg_eid:
                ok_sw, _ = await self._async_set_switch(hass, grid_chg_eid, True)
                all_ok = all_ok and ok_sw
            if chg_lim_eid:
                ok_c, _ = await self._async_set_number(hass, chg_lim_eid, self._scale_for_entity(hass, chg_lim_eid, chg_w, rated_w))
                all_ok = all_ok and ok_c
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _FRONIUS_MODE_OPTIONS["force_charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="fronius_force_charge",
                decision_summary=intent.reason or f"Fronius GEN24 charging at {chg_w / 1000.0:.2f} kW.",
            )

        dis_w = target_w if target_w > 0.0 else rated_w
        if grid_chg_eid:
            await self._async_set_switch(hass, grid_chg_eid, False)
        if dis_lim_eid:
            ok_d, _ = await self._async_set_number(hass, dis_lim_eid, self._scale_for_entity(hass, dis_lim_eid, dis_w, rated_w))
            all_ok = all_ok and ok_d
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _FRONIUS_MODE_OPTIONS["force_export"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="fronius_force_export",
            decision_summary=intent.reason or f"Fronius GEN24 discharging at {dis_w / 1000.0:.2f} kW.",
        )
