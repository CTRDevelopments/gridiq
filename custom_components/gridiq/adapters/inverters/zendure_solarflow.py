"""Zero-touch Zendure SolarFlow adapter (`zendure_ha` / `zendure_zensdk` / local MQTT)."""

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
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_INVERT_BATTERY_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_ZENDURE_SOLARFLOW,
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

_ZENDURE_PLATFORMS: tuple[str, ...] = ("zendure_ha", "zendure_zensdk", "zendure")
_ZENDURE_TOKENS: tuple[str, ...] = (
    "zendure", "solarflow", "hyper_2000", "sf2400", "sf1600", "sf800", "hub1200", "hub2000", "ace1500"
)

_ZENDURE_AC_MODES: dict[str, tuple[str, ...]] = {
    "charge": ("input", "input mode", "ac_input", "charge", "ac charge"),
    "discharge": ("output", "output mode", "ac_output", "discharge", "manual"),
    "standby": ("standby", "off", "stop", "idle", "output"),
    "self_use": ("auto", "smart", "output", "standby", "normal"),
}


def check_zendure_vendor_hems_active(hass: HomeAssistant, config: dict[str, Any]) -> tuple[bool, str | None]:
    """Return (is_conflict, entity_id) if Zendure's own HEMS / Smart Matching manager is enabled."""
    hems_eid = str(config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
    if not hems_eid:
        return False, None
    st = hass.states.get(hems_eid)
    if st is None:
        return False, hems_eid
    val = str(st.state or "").strip().lower()
    if val in ("on", "true", "active", "smart", "smart_matching", "smart matching", "hems", "auto"):
        return True, hems_eid
    return False, hems_eid


class ZendureSolarFlowInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected adapter for Zendure SolarFlow (800 Pro / 2400 AC / Hyper 2000 / Hub)."""

    adapter_id = INVERTER_BACKEND_ZENDURE_SOLARFLOW
    display_name = "Zendure SolarFlow — 800 Pro / 2400 AC / Hyper 2000 (Auto-Detected)"
    platforms = _ZENDURE_PLATFORMS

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
                CONF_WORK_MODE_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_MIN_SOC_ENTITY,
            )
        )

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        return InverterCapabilities(
            supports_direct_export_kw=bool(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)),
            supports_direct_charge_kw=bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)),
            supports_hold_mode=self._has_any_control_entity(config),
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
        if collect_platform_candidates(hass, platforms=_ZENDURE_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _ZENDURE_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_ZENDURE_PLATFORMS, fallback_tokens=_ZENDURE_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("electric_level", "battery_soc", "soc"),
            exclude=("min", "max", "set", "target"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_power", "pack_power"),
            exclude=("input", "output", "solar", "pv", "home", "grid", "limit"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr
        else:
            chg_p = match_best_entity(
                cands, domain="sensor",
                include_any=("pack_input_power", "battery_charge_power", "grid_input_power"),
                exclude=("limit", "max", "solar", "discharge"),
                device_classes=("power",),
            )
            dis_p = match_best_entity(
                cands, domain="sensor",
                include_any=("output_pack_power", "output_home_power", "battery_discharge_power"),
                exclude=("limit", "max", "solar"),
                device_classes=("power",),
            )
            if chg_p:
                found[CONF_BATTERY_CHARGE_POWER] = chg_p
            if dis_p:
                found[CONF_BATTERY_DISCHARGE_POWER] = dis_p

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("solar_input_power", "pv_power", "solar_power"),
            exclude=("daily", "total", "energy"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("grid_power", "p1_power", "meter_power"),
            exclude=("input", "daily", "energy"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("home_power", "load_power", "output_home_power"),
            exclude=("limit", "daily", "energy"),
            device_classes=("power",),
        )
        if home and home != found.get(CONF_BATTERY_DISCHARGE_POWER):
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_temp", "pack_temp", "max_temp"),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        ac_mode = match_best_entity(
            cands, domain="select",
            include_any=("ac_mode", "operating_mode", "work_mode", "mode_ac"),
        )
        if ac_mode:
            found[CONF_WORK_MODE_ENTITY] = ac_mode

        inp_lim = match_best_entity(
            cands, domain="number",
            include_any=("input_limit", "charge_limit", "ac_input_limit"),
            exclude=("discharge", "output"),
        )
        if inp_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = inp_lim

        out_lim = match_best_entity(
            cands, domain="number",
            include_any=("output_limit", "discharge_limit", "ac_output_limit"),
            exclude=("input",),
        )
        if out_lim:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = out_lim

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("min_soc", "min_discharge", "reserve_soc"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        hems = match_best_entity(
            cands, domain=("switch", "select"),
            include_any=("zendure_manager", "smart_matching", "smart_mode", "hems"),
        )
        if hems and hems != ac_mode:
            found[CONF_PLUGIN_CONTROL_ENABLE_ENTITY] = hems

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
                decision_summary="Zendure SolarFlow is running in Read-Only mode (no control entities mapped).",
            )

        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        inp_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        out_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        hems_eid = str(config.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()

        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if itype != InverterIntentType.SAFE_PARK and hems_eid:
            hems_active, _ = check_zendure_vendor_hems_active(hass, config)
            if hems_active:
                dom = hems_eid.split(".", 1)[0]
                if dom in ("switch", "input_boolean"):
                    await self._async_set_switch(hass, hems_eid, False)
                elif dom in ("select", "input_select"):
                    off_opt = resolve_select_option(hass, hems_eid, ("off", "manual", "disabled", "none"))
                    if off_opt:
                        await self._async_set_select(hass, hems_eid, off_opt)
                    else:
                        _LOGGER.warning(
                            "GridIQ Zendure vendor HEMS (%s) is still active — disable Zendure Manager / Smart Matching so GridIQ owns power limits cleanly.",
                            hems_eid,
                        )

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, max(5.0, min(95.0, float(intent.target_soc_pct))))
            all_ok = all_ok and ok_s

        if itype == InverterIntentType.SAFE_PARK:
            if inp_eid and intent.restore_charge_limit is not None:
                ok_i, _ = await self._async_set_number(hass, inp_eid, float(intent.restore_charge_limit))
                all_ok = all_ok and ok_i
            if out_eid and intent.restore_discharge_limit is not None:
                ok_o, _ = await self._async_set_number(hass, out_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_o
            if wm_eid and intent.restore_work_mode:
                ok_w, _ = await self._async_set_select(hass, wm_eid, intent.restore_work_mode)
                all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="zendure_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Zendure SolarFlow restored to saved settings.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if inp_eid:
                ok_i, _ = await self._async_set_number(hass, inp_eid, 0.0)
                all_ok = all_ok and ok_i
            if out_eid:
                ok_o, _ = await self._async_set_number(hass, out_eid, 0.0)
                all_ok = all_ok and ok_o
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ZENDURE_AC_MODES["standby"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="zendure_hold",
                decision_summary=intent.reason or "Zendure SolarFlow holding at 0 W (sleeping).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 1.2) * 1000.0)
            if out_eid:
                await self._async_set_number(hass, out_eid, 0.0)
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ZENDURE_AC_MODES["charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            if inp_eid:
                ok_i, _ = await self._async_set_number(hass, inp_eid, self._scale_for_entity(hass, inp_eid, chg_w))
                all_ok = all_ok and ok_i
            return DispatchOutcome(
                applied=all_ok,
                reason_code="zendure_force_charge",
                decision_summary=intent.reason or f"Zendure SolarFlow charging at {chg_w / 1000.0:.2f} kW.",
            )

        if itype == InverterIntentType.FORCE_EXPORT:
            dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 0.8) * 1000.0)
            if inp_eid:
                await self._async_set_number(hass, inp_eid, 0.0)
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _ZENDURE_AC_MODES["discharge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            if out_eid:
                ok_o, _ = await self._async_set_number(hass, out_eid, self._scale_for_entity(hass, out_eid, dis_w))
                all_ok = all_ok and ok_o
            return DispatchOutcome(
                applied=all_ok,
                reason_code="zendure_force_export",
                decision_summary=intent.reason or f"Zendure SolarFlow discharging at {dis_w / 1000.0:.2f} kW.",
            )

        if inp_eid:
            await self._async_set_number(hass, inp_eid, 0.0)
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _ZENDURE_AC_MODES["self_use"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="zendure_self_use",
            decision_summary=intent.reason or "Zendure SolarFlow in Self-Use mode.",
        )
