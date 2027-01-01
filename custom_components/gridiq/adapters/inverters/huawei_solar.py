"""Zero-touch Huawei SUN2000 + LUNA2000 adapter (`wlcrs/huawei_solar` Local Modbus TCP).

Supports single-phase and 3-phase Huawei SUN2000 inverters paired with LUNA2000 batteries
in either Primary standalone mode or the 1+1 Secondary Battery slot:
- Zero-touch discovery of `battery_state_of_capacity` (SoC), `battery_charge_discharge_power`
  (signed W, + charging / - discharging), `input_power` (PV), `power_meter_active_power`
  (auto-inverted: Huawei meter reports + export / - import, normalized to GridIQ + import / - export),
  `working_mode`, `charge_from_grid`, `battery_end_of_discharge_soc`, `maximum_charging_power`,
  and `maximum_discharging_power`.
- Full Frenck & Sigenergy safety compliance:
  - `SAFE_PARK` with `restore_work_mode=None` NEVER overwrites an untouched/user-edited `working_mode`.
  - `charge_from_grid` switch is tracked in `extra_originals` and restored via deferred baseline restore
    only if GridIQ changed it.
  - Both `charge_limit` and `discharge_limit` are tracked and restored cleanly after `FORCE_CHARGE`,
    `HOLD_BATTERY`, or `FORCE_EXPORT`.
  - Forced override modes are never saved or restored as resting baselines.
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
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_INVERT_GRID_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_PV_POWER,
    CONF_WORK_MODE_ENTITY,
    INVERTER_BACKEND_HUAWEI_SOLAR,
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

_HUAWEI_PLATFORMS: tuple[str, ...] = ("huawei_solar",)
_HUAWEI_TOKENS: tuple[str, ...] = ("huawei_solar", "sun2000", "luna2000", "power_meter_active_power")

_HUAWEI_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "self_use": ("maximise_self_consumption", "maximum_self_consumption", "maximise self consumption", "self_consumption", "auto"),
    "hold": ("time_of_use_luna2000", "time_of_use", "tou", "maximise_self_consumption"),
    "force_charge": ("time_of_use_luna2000", "time_of_use", "fully_fed_to_grid", "maximise_self_consumption"),
    "force_export": ("fully_fed_to_grid", "fully fed to grid", "fed_to_grid", "time_of_use_luna2000"),
}


class HuaweiSolarInverterAdapter(BaseHAEntityInverterAdapter):
    """Auto-detected Local Modbus TCP adapter for Huawei SUN2000 + LUNA2000 (`wlcrs/huawei_solar`)."""

    adapter_id = INVERTER_BACKEND_HUAWEI_SOLAR
    display_name = "Huawei SUN2000 / LUNA2000 — Local Modbus TCP (`huawei_solar`, Auto-Detected)"
    platforms = _HUAWEI_PLATFORMS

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
            supports_direct_charge_kw=bool(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY)),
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
        if collect_platform_candidates(hass, platforms=_HUAWEI_PLATFORMS):
            return True
        all_states = hass.states.async_all() if hasattr(hass.states, "async_all") else []
        return any(any(tok in str(getattr(st, "entity_id", "")).lower() for tok in _HUAWEI_TOKENS) for st in all_states)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        cands = collect_candidates_with_state_fallback(
            hass, platforms=_HUAWEI_PLATFORMS, fallback_tokens=_HUAWEI_TOKENS
        )
        found: dict[str, Any] = {}

        soc = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_state_of_capacity", "state_of_capacity", "battery_soc", "soc"),
            exclude=("end_of", "backup", "min", "max", "cutoff", "pack_1", "pack_2"),
            device_classes=("battery",),
        )
        if soc:
            found[CONF_BATTERY_SOC] = soc

        bpwr = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_charge_discharge_power", "charge_discharge_power", "battery_power"),
            exclude=("day", "total", "energy", "limit", "max", "pack_1", "pack_2"),
            device_classes=("power",),
        )
        if bpwr:
            found[CONF_BATTERY_POWER] = bpwr

        pv = match_best_entity(
            cands, domain="sensor",
            include_any=("inverter_input_power", "input_power", "pv_power", "active_power"),
            exclude=("power_meter", "meter", "grid", "battery", "reactive", "peak", "energy", "daily"),
            device_classes=("power",),
        )
        if pv:
            found[CONF_PV_POWER] = pv

        grid = match_best_entity(
            cands, domain="sensor",
            include_any=("power_meter_active_power", "grid_active_power", "grid_power"),
            exclude=("phase_a", "phase_b", "phase_c", "reactive", "energy", "daily", "exported", "consumption"),
            device_classes=("power",),
        )
        if grid:
            found[CONF_GRID_POWER] = grid
            if "power_meter_active_power" in grid.lower():
                found[CONF_INVERT_GRID_POWER] = True

        home = match_best_entity(
            cands, domain="sensor",
            include_any=("house_consumption", "home_power", "load_power"),
            exclude=("energy", "daily", "meter"),
            device_classes=("power",),
        )
        if home:
            found[CONF_HOME_POWER] = home

        btemp = match_best_entity(
            cands, domain="sensor",
            include_any=("battery_temperature", "battery_temp"),
            exclude=("inverter", "internal"),
            device_classes=("temperature",),
        )
        if btemp:
            found[CONF_BATTERY_TEMP] = btemp

        wm = match_best_entity(
            cands, domain="select",
            include_any=("battery_working_mode", "working_mode", "work_mode"),
            exclude=("storage", "grid_code"),
        )
        if wm:
            found[CONF_WORK_MODE_ENTITY] = wm

        chg_sw = match_best_entity(
            cands, domain="switch",
            include_any=("battery_charge_from_grid", "charge_from_grid", "ac_charge"),
        )
        if chg_sw:
            found[CONF_FORCE_CHARGE_SWITCH_ENTITY] = chg_sw

        min_soc = match_best_entity(
            cands, domain="number",
            include_any=("battery_end_of_discharge_soc", "end_of_discharge_soc", "backup_power_soc", "min_soc"),
            exclude=("end_of_charge", "cutoff"),
        )
        if min_soc:
            found[CONF_MIN_SOC_ENTITY] = min_soc

        chg_lim = match_best_entity(
            cands, domain="number",
            include_any=("battery_maximum_charging_power", "maximum_charging_power", "max_charge_power"),
            exclude=("discharging", "grid"),
        )
        if chg_lim:
            found[CONF_CHARGE_POWER_LIMIT_ENTITY] = chg_lim

        dis_lim = match_best_entity(
            cands, domain="number",
            include_any=("battery_maximum_discharging_power", "maximum_discharging_power", "max_discharge_power"),
            exclude=("maximum_charging_power", "max_charge_power"),
        )
        if dis_lim:
            found[CONF_DISCHARGE_POWER_LIMIT_ENTITY] = dis_lim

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
                decision_summary="Huawei SUN2000/LUNA2000 is running in Read-Only mode (no control entities mapped).",
            )

        wm_eid = str(config.get(CONF_WORK_MODE_ENTITY) or "").strip()
        chg_sw_eid = str(config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY) or "").strip()
        min_soc_eid = str(config.get(CONF_MIN_SOC_ENTITY) or "").strip()
        chg_lim_eid = str(config.get(CONF_CHARGE_POWER_LIMIT_ENTITY) or "").strip()
        dis_lim_eid = str(config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) or "").strip()

        itype = intent.intent
        target_w = abs(float(intent.target_power_kw or 0.0)) * 1000.0
        all_ok = True

        if intent.target_soc_pct is not None and min_soc_eid and itype in (
            InverterIntentType.SELF_USE,
            InverterIntentType.SAFE_PARK,
            InverterIntentType.HOLD_BATTERY,
        ):
            st_s = hass.states.get(min_soc_eid)
            max_attr = float((st_s.attributes or {}).get("max", 95.0)) if st_s else 95.0
            min_attr = float((st_s.attributes or {}).get("min", 0.0)) if st_s else 0.0
            soc_val = max(min_attr, min(max_attr, float(intent.target_soc_pct)))
            ok_s, _ = await self._async_set_number(hass, min_soc_eid, soc_val)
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
                reason_code="huawei_safe_park" if all_ok else "restore_verification_failed",
                decision_summary=intent.reason or "Huawei LUNA2000 restored to saved settings.",
            )

        if itype == InverterIntentType.SELF_USE:
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, False)
                all_ok = all_ok and ok_sw
            if dis_lim_eid and intent.restore_discharge_limit is not None:
                ok_d, _ = await self._async_set_number(hass, dis_lim_eid, float(intent.restore_discharge_limit))
                all_ok = all_ok and ok_d
            elif dis_lim_eid:
                st_d = hass.states.get(dis_lim_eid)
                max_d = float((st_d.attributes or {}).get("max", 5000.0)) if st_d else 5000.0
                if float(st_d.state or 0.0) < 1.0 if (st_d and str(st_d.state).replace(".", "", 1).isdigit()) else False:
                    ok_d, _ = await self._async_set_number(hass, dis_lim_eid, max_d)
                    all_ok = all_ok and ok_d
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _HUAWEI_MODE_OPTIONS["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="huawei_self_use",
                decision_summary=intent.reason or "Huawei LUNA2000 in Maximise Self Consumption.",
            )

        if itype == InverterIntentType.HOLD_BATTERY:
            if chg_sw_eid:
                await self._async_set_switch(hass, chg_sw_eid, False)
            if dis_lim_eid:
                ok_d, _ = await self._async_set_number(hass, dis_lim_eid, 0.0)
                all_ok = all_ok and ok_d
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _HUAWEI_MODE_OPTIONS["self_use"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="huawei_hold",
                decision_summary=intent.reason or "Huawei LUNA2000 holding battery (0 W discharge limit).",
            )

        if itype == InverterIntentType.FORCE_CHARGE:
            chg_w = target_w if target_w > 0.0 else (float(intent.max_charge_rate_kw or 5.0) * 1000.0)
            if dis_lim_eid:
                await self._async_set_number(hass, dis_lim_eid, 0.0)
            if chg_lim_eid:
                ok_c, _ = await self._async_set_number(hass, chg_lim_eid, self._scale_for_entity(hass, chg_lim_eid, chg_w))
                all_ok = all_ok and ok_c
            if chg_sw_eid:
                ok_sw, _ = await self._async_set_switch(hass, chg_sw_eid, True)
                all_ok = all_ok and ok_sw
            if wm_eid:
                opt = resolve_select_option(hass, wm_eid, _HUAWEI_MODE_OPTIONS["force_charge"])
                if opt:
                    ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                    all_ok = all_ok and ok_w
            return DispatchOutcome(
                applied=all_ok,
                reason_code="huawei_force_charge",
                decision_summary=intent.reason or f"Huawei LUNA2000 charging at {chg_w / 1000.0:.2f} kW.",
            )

        dis_w = target_w if target_w > 0.0 else (float(intent.max_export_rate_kw or 5.0) * 1000.0)
        if chg_sw_eid:
            await self._async_set_switch(hass, chg_sw_eid, False)
        if dis_lim_eid:
            ok_d, _ = await self._async_set_number(hass, dis_lim_eid, self._scale_for_entity(hass, dis_lim_eid, dis_w))
            all_ok = all_ok and ok_d
        if wm_eid:
            opt = resolve_select_option(hass, wm_eid, _HUAWEI_MODE_OPTIONS["force_export"])
            if opt:
                ok_w, _ = await self._async_set_select(hass, wm_eid, opt)
                all_ok = all_ok and ok_w
        return DispatchOutcome(
            applied=all_ok,
            reason_code="huawei_force_export",
            decision_summary=intent.reason or f"Huawei LUNA2000 exporting at {dis_w / 1000.0:.2f} kW.",
        )
