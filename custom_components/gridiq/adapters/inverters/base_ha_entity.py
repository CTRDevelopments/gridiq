"""Reusable Home Assistant entity-based inverter adapter base class."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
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

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow keys for an entity-driven inverter."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_INVERT_BATTERY_POWER,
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
        battery_power_kw = read_power_kw(
            hass, config.get(CONF_BATTERY_POWER), default=0.0, invert=invert_batt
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
        """Read back all restored HA inverter entities and confirm they match saved values."""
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
            tol = 5.0 if unit == "w" else 0.05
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
            tol = 5.0 if unit == "w" else 0.05
            expected = self._compute_aligned_number_target(hass, str(dis_pwr_eid), float(intent.restore_discharge_limit))
            cur = read_float(hass, str(dis_pwr_eid))
            if cur is None or abs(cur - expected) > tol:
                return False

        work_mode_eid = config.get(CONF_WORK_MODE_ENTITY)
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
            step = float(max(1, self.capabilities.min_soc_step_pct))
            expected_soc = self._compute_aligned_number_target(
                hass, str(min_soc_eid), float(intent.target_soc_pct), step_override=step
            )
            cur_soc = read_float(hass, str(min_soc_eid))
            if cur_soc is None or abs(cur_soc - expected_soc) > 0.5:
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
            step = float(max(1, self.capabilities.min_soc_step_pct))
            ok, _ = await self._async_set_number(
                hass, min_soc_eid, soc_pct, step_override=step, tolerance=0.5
            )
            if ok:
                actions.append(f"min_soc={int(round(soc_pct))}%")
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
            applied_ok = (all_ok if attempted else True) and (
                self.verify_restored(hass, config, intent) if intent.verify_after_write else True
            )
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
