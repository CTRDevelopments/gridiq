"""Reusable Home Assistant entity-based inverter adapter base class."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_DISCHARGE_POWER,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BMS_CHARGE_LIMIT_ENTITY,
    CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_HOME_POWER,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    PHASE_THREE,
)
from ..base import (
    BaseInverterAdapter,
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import read_energy_kwh, read_float, read_power_kw, read_str

_LOGGER = logging.getLogger(__name__)

# Additive shared field keys for HA entity-driven inverters (also exported in const.py)
CONF_GRID_IMPORT_POWER = "grid_import_power"
CONF_GRID_EXPORT_POWER = "grid_export_power"
CONF_INVERT_GRID_POWER = "invert_grid_power"
CONF_INVERT_BATTERY_POWER = "invert_battery_power"
CONF_WORK_MODE_ENTITY = "work_mode_entity"
CONF_MIN_SOC_ENTITY = "min_soc_entity"
CONF_CHARGE_POWER_LIMIT_ENTITY = "charge_power_limit_entity"
CONF_DISCHARGE_POWER_LIMIT_ENTITY = "discharge_power_limit_entity"
CONF_FORCE_CHARGE_SWITCH_ENTITY = "force_charge_switch_entity"
CONF_FORCE_DISCHARGE_SWITCH_ENTITY = "force_discharge_switch_entity"
CONF_MODE_OPT_SELF_USE = "mode_opt_self_use"
CONF_MODE_OPT_HOLD = "mode_opt_hold"
CONF_MODE_OPT_FORCE_CHARGE = "mode_opt_force_charge"
CONF_MODE_OPT_FORCE_DISCHARGE = "mode_opt_force_discharge"

_ZERO_EXPORT_INVERTED_TOKENS: tuple[str, ...] = (
    "zero_export",
    "zero-export",
    "curtail",
    "block_export",
    "disable_export",
    "prevent_export",
    "no_export",
    "no_feed",
    "limit_export",
)
_ZERO_EXPORT_SELECT_OFF: tuple[str, ...] = (
    "zero export",
    "zero_export",
    "zero export to ct",
    "zero export to load",
    "no export",
    "disabled",
    "disable",
    "off",
)
_ZERO_EXPORT_SELECT_ON: tuple[str, ...] = (
    "enabled",
    "enable",
    "normal",
    "unlimited",
    "feed in",
    "export",
    "on",
)


_INTENT_TO_OPT_KEY: dict[InverterIntentType, str] = {
    InverterIntentType.SELF_USE: CONF_MODE_OPT_SELF_USE,
    InverterIntentType.SAFE_PARK: CONF_MODE_OPT_SELF_USE,
    InverterIntentType.HOLD_BATTERY: CONF_MODE_OPT_HOLD,
    InverterIntentType.FORCE_CHARGE: CONF_MODE_OPT_FORCE_CHARGE,
    InverterIntentType.FORCE_EXPORT: CONF_MODE_OPT_FORCE_DISCHARGE,
}


class BaseHAEntityInverterAdapter(BaseInverterAdapter):
    """Base adapter for inverters controlled via native Home Assistant entities."""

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
    )

    # Subclasses (brand presets) can supply default select-option keywords per intent
    default_mode_options: dict[InverterIntentType, tuple[str, ...]] = {}

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Enable supports_pv_curtailment dynamically whenever CONF_EXPORT_LIMIT_ENTITY is mapped."""
        base_caps = super().effective_capabilities(config)
        if config.get(CONF_EXPORT_LIMIT_ENTITY) and not base_caps.supports_pv_curtailment:
            from dataclasses import replace
            return replace(base_caps, supports_pv_curtailment=True)
        return base_caps

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow keys for an entity-driven inverter."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_INVERT_BATTERY_POWER,
            CONF_BATTERY_TEMP,
            CONF_BATTERY_VOLTAGE_ENTITY,
            CONF_BMS_CHARGE_LIMIT_ENTITY,
            CONF_BMS_DISCHARGE_LIMIT_ENTITY,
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
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
                CONF_MODE_OPT_SELF_USE,
                CONF_MODE_OPT_HOLD,
                CONF_MODE_OPT_FORCE_CHARGE,
                CONF_MODE_OPT_FORCE_DISCHARGE,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Return empty discovery dict by default; brand subclasses override with strict rules."""
        return {}

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read and normalize battery, PV, grid, and home load telemetry."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        invert_grid = bool(config.get(CONF_INVERT_GRID_POWER, False))
        invert_batt = bool(config.get(CONF_INVERT_BATTERY_POWER, False))

        # 1. Battery SoC (%) and signed Battery Power (+ charging / - discharging)
        soc_val = read_float(hass, config.get(CONF_BATTERY_SOC))
        battery_soc_pct = (
            max(0.0, min(100.0, soc_val)) if soc_val is not None else None
        )
        if not config.get(CONF_BATTERY_POWER) and (
            config.get(CONF_BATTERY_CHARGE_POWER) or config.get(CONF_BATTERY_DISCHARGE_POWER)
        ):
            chg_eid = config.get(CONF_BATTERY_CHARGE_POWER)
            dis_eid = config.get(CONF_BATTERY_DISCHARGE_POWER)
            chg_kw = abs(read_power_kw(hass, str(chg_eid), default=0.0)) if chg_eid else 0.0
            dis_kw = abs(read_power_kw(hass, str(dis_eid), default=0.0)) if dis_eid else 0.0
            net_kw = (dis_kw - chg_kw) if invert_batt else (chg_kw - dis_kw)
            battery_power_kw = round(net_kw, 3)
        else:
            battery_power_kw = read_power_kw(
                hass, config.get(CONF_BATTERY_POWER), default=0.0, invert=invert_batt
            )
        battery_temp_c: float | None = None
        temp_eid = config.get(CONF_BATTERY_TEMP)
        if temp_eid:
            raw_temp = read_float(hass, str(temp_eid))
            if raw_temp is not None and raw_temp != 0.0:
                temp_st = hass.states.get(str(temp_eid))
                unit = str(
                    (temp_st.attributes if temp_st else {}).get("unit_of_measurement") or ""
                ).strip().lower()
                if unit in ("°f", "f"):
                    raw_temp = (raw_temp - 32.0) * (5.0 / 9.0)
                if -30.0 <= raw_temp <= 75.0:
                    battery_temp_c = round(float(raw_temp), 1)

        battery_voltage_v: float | None = None
        volt_eid = config.get(CONF_BATTERY_VOLTAGE_ENTITY)
        if volt_eid:
            raw_v = read_float(hass, str(volt_eid))
            if raw_v is not None and 10.0 <= raw_v <= 1000.0:
                battery_voltage_v = round(float(raw_v), 2)

        def _read_bms_limit_kw(limit_eid: Any) -> float | None:
            if not limit_eid:
                return None
            raw_val = read_float(hass, str(limit_eid))
            if raw_val is None or raw_val < 0.0:
                return None
            st = hass.states.get(str(limit_eid))
            unit = str(
                (st.attributes if st else {}).get("unit_of_measurement") or ""
            ).strip().lower()
            if unit == "kw":
                return round(float(raw_val), 3)
            if unit == "w":
                return round(float(raw_val) / 1000.0, 3)
            if unit in ("a", "amp", "amps"):
                if battery_voltage_v is None:
                    return None
                return round((float(raw_val) * battery_voltage_v) / 1000.0, 3)
            if battery_voltage_v is not None:
                return round((float(raw_val) * battery_voltage_v) / 1000.0, 3)
            return None

        bms_max_charge_kw = _read_bms_limit_kw(config.get(CONF_BMS_CHARGE_LIMIT_ENTITY))
        bms_max_discharge_kw = _read_bms_limit_kw(
            config.get(CONF_BMS_DISCHARGE_LIMIT_ENTITY)
        )

        # 2. Solar PV live power (kW) and daily yield (kWh)
        pv_power_kw = max(
            0.0, read_power_kw(hass, config.get(CONF_PV_POWER), default=0.0)
        )
        pv_daily_val = read_energy_kwh(hass, config.get(CONF_PV_DAILY), default=0.0)
        pv_daily_kwh = max(0.0, pv_daily_val if pv_daily_val is not None else 0.0)

        # 3. Grid power (+ importing / - exporting): 3-phase, split import/export, or signed
        grid_phases_kw: dict[str, float] = {}
        if is_three and any(
            config.get(k)
            for k in (CONF_GRID_POWER_L1, CONF_GRID_POWER_L2, CONF_GRID_POWER_L3)
        ):
            g1 = read_power_kw(
                hass, config.get(CONF_GRID_POWER_L1), default=0.0, invert=invert_grid
            )
            g2 = read_power_kw(
                hass, config.get(CONF_GRID_POWER_L2), default=0.0, invert=invert_grid
            )
            g3 = read_power_kw(
                hass, config.get(CONF_GRID_POWER_L3), default=0.0, invert=invert_grid
            )
            grid_phases_kw = {
                "L1": round(g1, 3),
                "L2": round(g2, 3),
                "L3": round(g3, 3),
            }
            grid_power_kw = g1 + g2 + g3
        elif config.get(CONF_GRID_IMPORT_POWER) or config.get(CONF_GRID_EXPORT_POWER):
            imp_kw = abs(
                read_power_kw(hass, config.get(CONF_GRID_IMPORT_POWER), default=0.0)
            )
            exp_kw = abs(
                read_power_kw(hass, config.get(CONF_GRID_EXPORT_POWER), default=0.0)
            )
            grid_power_kw = imp_kw - exp_kw
        else:
            grid_power_kw = read_power_kw(
                hass, config.get(CONF_GRID_POWER), default=0.0, invert=invert_grid
            )

        # 4. Household AC load: 3-phase sum, direct sensor, or energy-balance derivation
        load_phases_kw: dict[str, float] = {}
        home_power_derived = False
        if is_three and any(
            config.get(k) for k in (CONF_PHASE_L1, CONF_PHASE_L2, CONF_PHASE_L3)
        ):
            l1 = abs(read_power_kw(hass, config.get(CONF_PHASE_L1), default=0.0))
            l2 = abs(read_power_kw(hass, config.get(CONF_PHASE_L2), default=0.0))
            l3 = abs(read_power_kw(hass, config.get(CONF_PHASE_L3), default=0.0))
            load_phases_kw = {
                "L1": round(l1, 3),
                "L2": round(l2, 3),
                "L3": round(l3, 3),
            }
            home_power_kw = l1 + l2 + l3
        elif config.get(CONF_HOME_POWER) and read_str(hass, config.get(CONF_HOME_POWER)):
            home_power_kw = abs(
                read_power_kw(hass, config.get(CONF_HOME_POWER), default=0.0)
            )
        else:
            # Energy balance: PV + Grid_import = Home + Battery_charge
            home_power_kw = max(0.0, pv_power_kw + grid_power_kw - battery_power_kw)
            home_power_derived = True

        raw_mode = read_str(hass, config.get(CONF_WORK_MODE_ENTITY), "")

        return InverterTelemetry(
            battery_soc_pct=round(battery_soc_pct, 1)
            if battery_soc_pct is not None
            else None,
            battery_power_kw=round(battery_power_kw, 3),
            battery_temp_c=battery_temp_c,
            battery_voltage_v=battery_voltage_v,
            bms_max_charge_kw=bms_max_charge_kw,
            bms_max_discharge_kw=bms_max_discharge_kw,
            pv_power_kw=round(pv_power_kw, 3),
            pv_daily_kwh=round(pv_daily_kwh, 3),
            grid_power_kw=round(grid_power_kw, 3),
            home_power_kw=round(home_power_kw, 3),
            grid_phases_kw=grid_phases_kw,
            load_phases_kw=load_phases_kw,
            grid_connected=True,
            raw_mode=raw_mode,
            home_power_derived=home_power_derived,
        )

    def _resolve_mode_option(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        entity_id: str,
        intent_type: InverterIntentType,
    ) -> str | None:
        """Resolve desired select option from user config or adapter preset defaults."""
        candidates: list[str] = []
        opt_key = _INTENT_TO_OPT_KEY.get(intent_type)
        if opt_key:
            configured = str(config.get(opt_key) or "").strip()
            if configured:
                candidates.append(configured)
        candidates.extend(self.default_mode_options.get(intent_type, ()))
        if not candidates:
            return None

        state_obj = hass.states.get(entity_id)
        live_options = (
            list(state_obj.attributes.get("options") or [])
            if (state_obj is not None and state_obj.attributes)
            else []
        )
        if not live_options:
            return candidates[0]

        for wanted in candidates:
            w_norm = wanted.strip().lower()
            for opt in live_options:
                if str(opt).strip().lower() == w_norm:
                    return str(opt)

        for wanted in candidates:
            w_norm = wanted.strip().lower()
            if len(w_norm) <= 2:
                continue
            for opt in live_options:
                if w_norm in str(opt).strip().lower():
                    return str(opt)

        return None

    @staticmethod
    def _is_entity_available(hass: HomeAssistant, entity_id: str | None) -> bool:
        """Return True only when entity exists in HA and is not unknown/unavailable."""
        if not entity_id:
            return False
        st = hass.states.get(entity_id)
        return (
            st is not None
            and str(st.state).strip().lower() not in ("unknown", "unavailable", "")
        )

    @staticmethod
    def _compute_aligned_number_target(
        hass: HomeAssistant,
        entity_id: str,
        value: float,
        *,
        step_override: float | None = None,
    ) -> float:
        """Clamp and step-align a numeric target using the entity's min/max/step attributes."""
        st = hass.states.get(entity_id)
        attrs = dict(st.attributes) if (st is not None and st.attributes) else {}
        target = float(value)
        min_v = attrs.get("min")
        max_v = attrs.get("max")
        if min_v is not None:
            try:
                target = max(float(min_v), target)
            except (ValueError, TypeError):
                pass
        if max_v is not None:
            try:
                target = min(float(max_v), target)
            except (ValueError, TypeError):
                pass
        step = step_override or attrs.get("step")
        if step is not None:
            try:
                step_f = float(step)
                if step_f > 0:
                    target = round(target / step_f) * step_f
                    if step_f >= 1.0:
                        target = float(int(round(target)))
                    else:
                        target = round(target, 3)
            except (ValueError, TypeError):
                pass
        return target

    async def _async_set_select(
        self, hass: HomeAssistant, entity_id: str | None, option: str | None
    ) -> tuple[bool, bool]:
        """Set a select entity idempotently. Returns (ok, changed)."""
        if not entity_id or not option:
            return False, False
        if not self._is_entity_available(hass, entity_id):
            _LOGGER.warning("GridIQ cannot set %s to '%s': entity is unavailable", entity_id, option)
            return False, False
        st = hass.states.get(entity_id)
        if st is not None and str(st.state).strip().lower() == option.strip().lower():
            return True, False
        if not hass.services.has_service("select", "select_option"):
            _LOGGER.debug("select.select_option unavailable; skipping %s", entity_id)
            return False, False
        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": entity_id, "option": option},
                blocking=True,
            )
            return True, True
        except Exception as err:
            _LOGGER.error(
                "GridIQ failed setting %s to '%s': %s", entity_id, option, err
            )
            return False, False

    async def _async_set_switch(
        self, hass: HomeAssistant, entity_id: str | None, turn_on: bool
    ) -> tuple[bool, bool]:
        """Toggle a switch entity idempotently. Returns (ok, changed)."""
        if not entity_id:
            return False, False
        if not self._is_entity_available(hass, entity_id):
            _LOGGER.warning("GridIQ cannot toggle %s: entity is unavailable", entity_id)
            return False, False
        st = hass.states.get(entity_id)
        cur_on = bool(st is not None and str(st.state).strip().lower() == "on")
        if st is not None and cur_on == turn_on:
            return True, False
        domain = entity_id.split(".", 1)[0]
        svc_domain = "switch" if domain == "switch" else "homeassistant"
        service = "turn_on" if turn_on else "turn_off"
        if not hass.services.has_service(svc_domain, service):
            _LOGGER.debug("%s.%s unavailable; skipping %s", svc_domain, service, entity_id)
            return False, False
        try:
            await hass.services.async_call(
                svc_domain,
                service,
                {"entity_id": entity_id},
                blocking=True,
            )
            return True, True
        except Exception as err:
            _LOGGER.error(
                "GridIQ failed calling %s.%s on %s: %s",
                svc_domain,
                service,
                entity_id,
                err,
            )
            return False, False

    async def _async_set_number(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        value: float,
        *,
        step_override: float | None = None,
        tolerance: float = 0.05,
    ) -> tuple[bool, bool]:
        """Write a clamped, step-aligned number entity idempotently. Returns (ok, changed)."""
        if not entity_id:
            return False, False
        if not self._is_entity_available(hass, entity_id):
            _LOGGER.warning("GridIQ cannot set %s to %s: entity is unavailable", entity_id, value)
            return False, False
        st = hass.states.get(entity_id)
        attrs = dict(st.attributes) if (st is not None and st.attributes) else {}

        target = float(value)
        min_v = attrs.get("min")
        max_v = attrs.get("max")
        if min_v is not None:
            try:
                target = max(float(min_v), target)
            except (ValueError, TypeError):
                pass
        if max_v is not None:
            try:
                target = min(float(max_v), target)
            except (ValueError, TypeError):
                pass

        step = step_override or attrs.get("step")
        if step is not None:
            try:
                step_f = float(step)
                if step_f > 0:
                    target = round(target / step_f) * step_f
                    if step_f >= 1.0:
                        target = float(int(round(target)))
                    else:
                        target = round(target, 3)
            except (ValueError, TypeError):
                pass

        cur_val = read_float(hass, entity_id)
        if cur_val is not None and abs(cur_val - target) <= tolerance:
            return True, False

        domain = entity_id.split(".", 1)[0]
        svc_domain = "number" if domain == "number" else "input_number"
        if not hass.services.has_service(svc_domain, "set_value"):
            _LOGGER.debug("%s.set_value unavailable; skipping %s", svc_domain, entity_id)
            return False, False
        try:
            await hass.services.async_call(
                svc_domain,
                "set_value",
                {"entity_id": entity_id, "value": target},
                blocking=True,
            )
            return True, True
        except Exception as err:
            _LOGGER.error(
                "GridIQ failed setting %s to %s: %s", entity_id, target, err
            )
            return False, False

    async def _async_write_power_number(
        self, hass: HomeAssistant, entity_id: str | None, power_kw: float
    ) -> tuple[bool, bool]:
        """Write a power target (kW) scaled automatically to the entity's W or kW unit."""
        if not entity_id:
            return False, False
        st = hass.states.get(entity_id)
        attrs = dict(st.attributes) if (st is not None and st.attributes) else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        max_v = attrs.get("max")

        uses_watts = unit == "w"
        if not unit and max_v is not None:
            try:
                uses_watts = float(max_v) >= 500.0
            except (ValueError, TypeError):
                uses_watts = False

        if uses_watts:
            return await self._async_set_number(
                hass, entity_id, round(power_kw * 1000.0), tolerance=5.0
            )
        return await self._async_set_number(
            hass, entity_id, round(power_kw, 3), tolerance=0.05
        )

    async def _async_restore_raw_limit(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        saved_raw_value: float | None,
    ) -> tuple[bool, bool]:
        """Restore a previously saved raw numeric power/current limit entity value."""
        if not entity_id or saved_raw_value is None:
            return False, False
        st = hass.states.get(entity_id)
        unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip().lower()
        tol = 5.0 if unit == "w" else 0.05
        return await self._async_set_number(
            hass, entity_id, float(saved_raw_value), tolerance=tol
        )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if at least one writable control entity is configured."""
        return any(
            config.get(k)
            for k in (
                CONF_WORK_MODE_ENTITY,
                CONF_MIN_SOC_ENTITY,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                CONF_FORCE_CHARGE_SWITCH_ENTITY,
                CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
            )
        )

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Read back all restored HA inverter entities (including brand-specific mode & Min SoC conversions)."""
        if not self._has_any_control_entity(config):
            return True

        force_chg_sw = config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY)
        if force_chg_sw:
            if not self._is_entity_available(hass, str(force_chg_sw)):
                return False
            if str(hass.states.get(str(force_chg_sw)).state).strip().lower() != "off":
                return False

        force_dis_sw = config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY)
        if force_dis_sw:
            if not self._is_entity_available(hass, str(force_dis_sw)):
                return False
            if str(hass.states.get(str(force_dis_sw)).state).strip().lower() != "off":
                return False

        chg_pwr_eid = config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
        if chg_pwr_eid and intent.restore_charge_limit is not None:
            if not self._is_entity_available(hass, str(chg_pwr_eid)):
                return False
            st = hass.states.get(str(chg_pwr_eid))
            unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip().lower()
            tol = 5.0 if unit == "w" else (1.0 if unit in ("a", "%") else 0.05)
            expected = self._compute_aligned_number_target(hass, str(chg_pwr_eid), float(intent.restore_charge_limit))
            cur = read_float(hass, str(chg_pwr_eid))
            if cur is None or abs(cur - expected) > tol:
                return False

        dis_pwr_eid = config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
        if dis_pwr_eid and intent.restore_discharge_limit is not None:
            if not self._is_entity_available(hass, str(dis_pwr_eid)):
                return False
            st = hass.states.get(str(dis_pwr_eid))
            unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip().lower()
            tol = 5.0 if unit == "w" else (1.0 if unit in ("a", "%") else 0.05)
            expected = self._compute_aligned_number_target(hass, str(dis_pwr_eid), float(intent.restore_discharge_limit))
            cur = read_float(hass, str(dis_pwr_eid))
            if cur is None or abs(cur - expected) > tol:
                return False

        work_mode_eid = self.get_work_mode_entity_id(config)
        if work_mode_eid and intent.restore_work_mode:
            if not self._is_entity_available(hass, str(work_mode_eid)):
                return False
            cur_wm = str(hass.states.get(str(work_mode_eid)).state).strip().lower()
            if cur_wm != str(intent.restore_work_mode).strip().lower():
                return False

        min_soc_eid = config.get(CONF_MIN_SOC_ENTITY)
        if min_soc_eid and intent.target_soc_pct is not None:
            if not self._is_entity_available(hass, str(min_soc_eid)):
                return False
            max_soc = float(max(10, min(100, self.capabilities.max_writable_reserve_soc)))
            step = float(max(1, self.capabilities.min_soc_step_pct))
            target_soc = min(max_soc, float(intent.target_soc_pct))
            # Use adapter.read_min_soc() so GoodWe inverted DoD & custom scaling compare cleanly
            cur_soc = self.read_min_soc(hass, config)
            if cur_soc is None:
                return False
            if hasattr(self, "convert_min_soc_to_hw"):
                # Respect entity bounds via convert_min_soc_to_hw when brand uses custom conversion (e.g. GoodWe DoD)
                expected_soc = target_soc
            else:
                expected_soc = self._compute_aligned_number_target(
                    hass, str(min_soc_eid), target_soc, step_override=step
                )
            if abs(cur_soc - expected_soc) > 1.0:
                return False

        return True

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Translate abstract inverter intents into HA select, switch, and number calls."""
        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_island_mode",
                decision_summary="Off-grid islanding is not supported by this inverter profile.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary=(
                    f"Advisory only ({intent.intent.value}) — no writable inverter control entities configured."
                ),
            )

        work_mode_eid = config.get(CONF_WORK_MODE_ENTITY)
        min_soc_eid = config.get(CONF_MIN_SOC_ENTITY)
        chg_pwr_eid = config.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
        dis_pwr_eid = config.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
        force_chg_sw = config.get(CONF_FORCE_CHARGE_SWITCH_ENTITY)
        force_dis_sw = config.get(CONF_FORCE_DISCHARGE_SWITCH_ENTITY)

        actions: list[str] = []
        any_ok = False

        async def _apply_mode(target_intent: InverterIntentType) -> bool:
            if not work_mode_eid:
                return False
            if target_intent == InverterIntentType.SAFE_PARK and intent.restore_work_mode:
                ok, _ = await self._async_set_select(
                    hass, work_mode_eid, intent.restore_work_mode
                )
                if ok:
                    actions.append(f"mode={intent.restore_work_mode}")
                    return True
            opt = self._resolve_mode_option(hass, config, work_mode_eid, target_intent)
            if not opt:
                return False
            ok, _ = await self._async_set_select(hass, work_mode_eid, opt)
            if ok:
                actions.append(f"mode={opt}")
            return ok

        async def _apply_min_soc(soc_pct: float | None) -> bool:
            if soc_pct is None or not min_soc_eid:
                return False
            max_soc = float(max(10, min(100, self.capabilities.max_writable_reserve_soc)))
            clamped_soc = min(max_soc, float(soc_pct))
            step = float(max(1, self.capabilities.min_soc_step_pct))
            ok, _ = await self._async_set_number(
                hass, min_soc_eid, clamped_soc, step_override=step, tolerance=0.5
            )
            if ok:
                actions.append(f"min_soc={int(round(clamped_soc))}%")
            return ok

        async def _restore_charge_limit() -> bool:
            if not chg_pwr_eid or intent.restore_charge_limit is None:
                return False
            ok, changed = await self._async_restore_raw_limit(
                hass, chg_pwr_eid, intent.restore_charge_limit
            )
            if ok and changed:
                actions.append(f"charge_limit_restored={intent.restore_charge_limit:g}")
            return ok

        async def _restore_discharge_limit() -> bool:
            if not dis_pwr_eid or intent.restore_discharge_limit is None:
                return False
            ok, changed = await self._async_restore_raw_limit(
                hass, dis_pwr_eid, intent.restore_discharge_limit
            )
            if ok and changed:
                actions.append(f"discharge_limit_restored={intent.restore_discharge_limit:g}")
            return ok

        if intent.intent == InverterIntentType.SAFE_PARK:
            all_ok = True
            attempted = False
            if force_chg_sw:
                attempted = True
                ok, _ = await self._async_set_switch(hass, force_chg_sw, False)
                all_ok = all_ok and ok
            if force_dis_sw:
                attempted = True
                ok, _ = await self._async_set_switch(hass, force_dis_sw, False)
                all_ok = all_ok and ok
            if chg_pwr_eid and intent.restore_charge_limit is not None:
                attempted = True
                all_ok = all_ok and await _restore_charge_limit()
            if dis_pwr_eid and intent.restore_discharge_limit is not None:
                attempted = True
                all_ok = all_ok and await _restore_discharge_limit()
            if work_mode_eid and intent.restore_work_mode:
                attempted = True
                all_ok = all_ok and await _apply_mode(InverterIntentType.SAFE_PARK)
            if min_soc_eid and intent.target_soc_pct is not None:
                attempted = True
                all_ok = all_ok and await _apply_min_soc(intent.target_soc_pct)
            applied_ok = all_ok if attempted else True
            summary = intent.reason or (
                f"Restored original settings ({', '.join(actions)})" if actions else "Restored original settings"
            )
            return DispatchOutcome(
                applied=applied_ok,
                reason_code="safe_park_applied" if applied_ok else "restore_verification_failed",
                decision_summary=(
                    summary
                    if applied_ok
                    else "Inverter restore did not complete or readback did not match saved state."
                ),
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.SELF_USE:
            if force_chg_sw:
                ok, _ = await self._async_set_switch(hass, force_chg_sw, False)
                any_ok = any_ok or ok
            if force_dis_sw:
                ok, _ = await self._async_set_switch(hass, force_dis_sw, False)
                any_ok = any_ok or ok
            any_ok = await _restore_charge_limit() or any_ok
            any_ok = await _restore_discharge_limit() or any_ok
            any_ok = await _apply_mode(intent.intent) or any_ok
            any_ok = await _apply_min_soc(intent.target_soc_pct) or any_ok
            summary = intent.reason or (
                f"Self-Use active ({', '.join(actions)})" if actions else "Self-Use active"
            )
            return DispatchOutcome(
                applied=any_ok,
                reason_code="self_use_applied" if any_ok else "no_matching_control",
                decision_summary=summary,
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            if force_chg_sw:
                ok, _ = await self._async_set_switch(hass, force_chg_sw, False)
                any_ok = any_ok or ok
            if force_dis_sw:
                ok, _ = await self._async_set_switch(hass, force_dis_sw, False)
                any_ok = any_ok or ok
            await _restore_charge_limit()
            await _restore_discharge_limit()
            mode_ok = await _apply_mode(InverterIntentType.HOLD_BATTERY)
            soc_ok = await _apply_min_soc(intent.target_soc_pct)
            any_ok = mode_ok or soc_ok
            if not any_ok:
                return DispatchOutcome(
                    applied=False,
                    reason_code="no_hold_control",
                    decision_summary=(
                        "Hold battery requested, but no Hold work mode option or Minimum SoC entity is configured."
                    ),
                )
            summary = intent.reason or f"Holding battery ({', '.join(actions)})"
            return DispatchOutcome(
                applied=True,
                reason_code="hold_applied",
                decision_summary=summary,
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            if force_dis_sw:
                await self._async_set_switch(hass, force_dis_sw, False)
            await _restore_discharge_limit()
            if chg_pwr_eid:
                if intent.target_power_kw is not None and intent.target_power_kw > 0:
                    ok, _ = await self._async_write_power_number(
                        hass, chg_pwr_eid, intent.target_power_kw
                    )
                    if ok:
                        actions.append(f"charge={intent.target_power_kw:.2f}kW")
                        any_ok = True
                else:
                    # Full-rate charge: restore saved baseline limit instead of writing 0
                    any_ok = await _restore_charge_limit() or any_ok
            any_ok = await _apply_mode(InverterIntentType.FORCE_CHARGE) or any_ok
            if force_chg_sw:
                ok, _ = await self._async_set_switch(hass, force_chg_sw, True)
                if ok:
                    actions.append("force_charge=on")
                    any_ok = True
            if not any_ok:
                return DispatchOutcome(
                    applied=False,
                    reason_code="no_charge_control",
                    decision_summary=(
                        "Force charge requested, but no Force Charge work mode or switch is configured."
                    ),
                )
            summary = intent.reason or f"Force charging ({', '.join(actions)})"
            return DispatchOutcome(
                applied=True,
                reason_code="force_charge_applied",
                decision_summary=summary,
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            if force_chg_sw:
                await self._async_set_switch(hass, force_chg_sw, False)
            await _restore_charge_limit()
            any_ok = await _apply_min_soc(intent.target_soc_pct) or any_ok
            if dis_pwr_eid:
                if intent.target_power_kw is not None and intent.target_power_kw > 0:
                    ok, _ = await self._async_write_power_number(
                        hass, dis_pwr_eid, intent.target_power_kw
                    )
                    if ok:
                        actions.append(f"export={intent.target_power_kw:.2f}kW")
                        any_ok = True
                else:
                    any_ok = await _restore_discharge_limit() or any_ok
            any_ok = await _apply_mode(InverterIntentType.FORCE_EXPORT) or any_ok
            if force_dis_sw:
                ok, _ = await self._async_set_switch(hass, force_dis_sw, True)
                if ok:
                    actions.append("force_discharge=on")
                    any_ok = True
            if not any_ok:
                return DispatchOutcome(
                    applied=False,
                    reason_code="no_export_control",
                    decision_summary=(
                        "Force export requested, but no Force Discharge work mode, switch, or discharge power limit is configured."
                    ),
                )
            summary = intent.reason or f"Force exporting ({', '.join(actions)})"
            return DispatchOutcome(
                applied=True,
                reason_code="force_export_applied",
                decision_summary=summary,
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled inverter intent: {intent.intent}",
        )

    def read_export_limit_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> Any:
        """Read current value of mapped export-limit / zero-export entity before curtailing."""
        eid = str(config.get(CONF_EXPORT_LIMIT_ENTITY) or "").strip()
        if not eid:
            return None
        st = hass.states.get(eid)
        if st is None:
            return None
        raw = str(st.state).strip()
        if raw.lower() in ("unknown", "unavailable", "none", ""):
            return None
        dom = eid.split(".", 1)[0]
        if dom in ("number", "input_number"):
            val = read_float(hass, eid)
            return round(float(val), 2) if val is not None else None
        if dom in ("switch", "input_boolean"):
            return raw.lower() == "on"
        return raw

    async def async_set_pv_curtailment(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        enable: bool,
        *,
        restore_value: Any = None,
        reason: str = "",
    ) -> DispatchOutcome:
        """Set or restore zero-export PV curtailment via mapped CONF_EXPORT_LIMIT_ENTITY."""
        eid = str(config.get(CONF_EXPORT_LIMIT_ENTITY) or "").strip()
        if not eid:
            return DispatchOutcome(
                applied=False,
                reason_code="pv_curtailment_not_configured",
                decision_summary="No export limit / zero-export entity configured.",
            )
        dom = eid.split(".", 1)[0]
        low = eid.lower()
        st_cur = hass.states.get(eid)
        if st_cur is None or str(st_cur.state).strip().lower() in ("unknown", "unavailable", ""):
            return DispatchOutcome(
                applied=False,
                reason_code="entity_unavailable",
                decision_summary=f"Export limit entity {eid} is unavailable; skipping write.",
                details={"entity_id": eid},
            )
        try:
            if dom in ("number", "input_number"):
                st = st_cur
                attrs = (st.attributes or {}) if st else {}
                min_v = float(attrs.get("min", 0.0) or 0.0)
                max_v = float(attrs.get("max", 10000.0) or 10000.0)
                if enable:
                    target_val = max(min_v, 0.0)
                else:
                    if restore_value is not None:
                        try:
                            target_val = max(min_v, min(max_v, float(restore_value)))
                        except (TypeError, ValueError):
                            target_val = max_v
                    else:
                        target_val = max_v
                cur = read_float(hass, eid)
                unit_c = str(attrs.get("unit_of_measurement") or "").strip().lower()
                curt_tol = 0.05 if unit_c == "kw" else 0.5
                if cur is not None and abs(cur - target_val) <= curt_tol:
                    return DispatchOutcome(
                        applied=True,
                        reason_code="pv_curtailment_active" if enable else "pv_curtailment_cleared",
                        decision_summary=reason or f"Export limit already {target_val:g} on {eid}.",
                        details={"changed": False, "entity_id": eid, "value": target_val},
                    )
                await hass.services.async_call(
                    dom, "set_value", {"entity_id": eid, "value": target_val}, blocking=True
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="pv_curtailment_active" if enable else "pv_curtailment_cleared",
                    decision_summary=reason or f"Set {eid} to {target_val:g}.",
                    details={"changed": True, "entity_id": eid, "value": target_val},
                )

            if dom in ("switch", "input_boolean"):
                inverted = any(tok in low for tok in _ZERO_EXPORT_INVERTED_TOKENS)
                if enable:
                    want_on = bool(inverted)
                else:
                    want_on = bool(restore_value) if isinstance(restore_value, bool) else (not inverted)
                svc = "turn_on" if want_on else "turn_off"
                await hass.services.async_call(dom, svc, {"entity_id": eid}, blocking=True)
                return DispatchOutcome(
                    applied=True,
                    reason_code="pv_curtailment_active" if enable else "pv_curtailment_cleared",
                    decision_summary=reason or f"Set {eid} {'ON' if want_on else 'OFF'}.",
                    details={"changed": True, "entity_id": eid, "value": want_on},
                )

            if dom == "select":
                st = hass.states.get(eid)
                opts = [str(o) for o in ((st.attributes or {}).get("options") or [])] if st else []
                chosen = None
                if not enable and isinstance(restore_value, str) and restore_value.strip():
                    chosen = next(
                        (o for o in opts if o.strip().lower() == restore_value.strip().lower()),
                        restore_value.strip(),
                    )
                if chosen is None:
                    prefs = _ZERO_EXPORT_SELECT_OFF if enable else _ZERO_EXPORT_SELECT_ON
                    for want in prefs:
                        m_opt = next((o for o in opts if o.strip().lower() == want), None)
                        if m_opt is not None:
                            chosen = m_opt
                            break
                    if chosen is None:
                        for want in prefs:
                            m_opt = next((o for o in opts if want in o.strip().lower()), None)
                            if m_opt is not None:
                                chosen = m_opt
                                break
                if not chosen:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="pv_curtailment_option_missing",
                        decision_summary=f"Could not resolve {'zero-export' if enable else 'restore'} option on {eid}.",
                    )
                await hass.services.async_call(
                    "select", "select_option", {"entity_id": eid, "option": chosen}, blocking=True
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="pv_curtailment_active" if enable else "pv_curtailment_cleared",
                    decision_summary=reason or f"Set {eid} to '{chosen}'.",
                    details={"changed": True, "entity_id": eid, "value": chosen},
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ PV curtailment write failed on %s: %s", eid, err)
            return DispatchOutcome(
                applied=False,
                reason_code="pv_curtailment_write_failed",
                decision_summary=f"Failed to {'enable' if enable else 'clear'} PV curtailment on {eid}: {err}",
            )

        return DispatchOutcome(
            applied=False,
            reason_code="pv_curtailment_unsupported_domain",
            decision_summary=f"Unsupported export limit entity domain: {eid}",
        )
