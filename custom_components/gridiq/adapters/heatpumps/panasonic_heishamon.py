"""Panasonic Aquarea Local (HeishaMon / MQTT) heat pump adapter for GridIQ."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_POWER,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HEISHAMON_PREFIX,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_DIAG_COMPRESSOR_HOURS,
    CONF_HP_DIAG_COMPRESSOR_STARTS,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_OPERATING_STATE,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_ROOM_TEMP_SENSORS,
    CONF_WEATHER_ENTITY,
    HEATPUMP_BACKEND_PANASONIC_HEISHAMON,
)
from ..base import (
    DispatchOutcome,
    HeatPumpCapabilities,
    HeatPumpIntent,
    HeatPumpIntentType,
)
from .base_heatpump import (
    SharedHeatPumpAdapterBase,
    discover_myenergi_diverter_entities,
    has_diverter_configured,
    has_live_cop_configured,
    is_cooling_configured,
    read_entity_float,
)

_LOGGER = logging.getLogger(__name__)

_HEISHAMON_PLATFORMS: tuple[str, ...] = ("heishamon", "panasonic_aquarea_heishamon")
_INVALID_STATES: frozenset[str] = frozenset({"", "unknown", "unavailable", "none"})


def _is_shift_mode_entity(hass: HomeAssistant, entity_id: str) -> bool:
    """Return True when Z1_Heat_Request_Temp is in weather-curve shift mode (-5..+5°C) vs direct flow (20..55°C)."""
    st = hass.states.get(entity_id)
    if st is None:
        return False
    attrs = st.attributes or {}
    try:
        mx = attrs.get("max")
        mn = attrs.get("min")
        if mx is not None and float(mx) <= 10.0:
            return True
        if mn is not None and float(mn) < 0.0:
            return True
    except (TypeError, ValueError):
        pass
    val = read_entity_float(hass, entity_id)
    return val is not None and -6.0 <= val <= 6.0


def _clamp_number(hass: HomeAssistant, entity_id: str, value: float, default_min: float, default_max: float) -> float:
    lo, hi = default_min, default_max
    st = hass.states.get(entity_id)
    if st is not None and st.attributes:
        try:
            if st.attributes.get("min") is not None:
                lo = max(lo, float(st.attributes["min"]))
            if st.attributes.get("max") is not None:
                hi = min(hi, float(st.attributes["max"]))
        except (TypeError, ValueError):
            pass
    return round(max(lo, min(hi, float(value))), 1)


class PanasonicHeishaMonHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Local control & telemetry adapter for Panasonic Aquarea via HeishaMon (`heishamon` or MQTT).

    Handles Panasonic's two distinct `SetZ1HeatRequestTemperature` scales automatically:
    - Weather-compensation curve-shift mode (`-5` to `+5 °C` relative to baseline curve target)
    - Direct fixed flow target mode (`20` to `55 °C`)
    Always publishes MQTT fallback commands with `retain: false` per HeishaMon specification.
    """

    adapter_id = HEATPUMP_BACKEND_PANASONIC_HEISHAMON
    display_name = "Panasonic Aquarea Local (HeishaMon / MQTT)"
    platforms = _HEISHAMON_PLATFORMS

    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=True,
        supports_room_temp_control=False,
        supports_heating_curve_write=False,
        supports_room_modulation_select=False,
        supports_dhw_boost=True,
        supports_dhw_setpoint_write=True,
        supports_cooling=True,
        supports_diverter_boost=False,
        supports_live_cop=True,
        is_advisory_only=False,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if `heishamon` integration or `panasonic_heat_pump` MQTT entities exist."""
        ent_reg = er.async_get(hass)
        for entry in ent_reg.entities.values():
            if entry.disabled:
                continue
            plat = (entry.platform or "").lower()
            low = entry.entity_id.lower()
            if plat in _HEISHAMON_PLATFORMS or "heishamon" in low or "panasonic_heat_pump" in low or "aquarea_main_outlet" in low:
                return True
        return False

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Refine static capabilities from live configured entities and MQTT availability."""
        has_flow = bool(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or config.get(CONF_HEISHAMON_PREFIX))
        has_dhw = bool(
            config.get(CONF_HP_DHW_BOOST_ENTITY)
            or config.get(CONF_HP_WATER_HEATER_ENTITY)
            or config.get(CONF_HEISHAMON_PREFIX)
        )
        return HeatPumpCapabilities(
            supports_flow_temp_control=has_flow,
            supports_room_temp_control=bool(config.get(CONF_HP_CLIMATE_ENTITY)),
            supports_heating_curve_write=False,
            supports_room_modulation_select=False,
            supports_dhw_boost=has_dhw,
            supports_dhw_setpoint_write=has_dhw,
            supports_cooling=is_cooling_configured(config, default=True),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=False,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Ordered Config Flow fields for Panasonic Aquarea HeishaMon setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_HEISHAMON_PREFIX,
            CONF_HP_FLOW_SETPOINT_ENTITY,
            CONF_HP_WATER_HEATER_ENTITY,
            CONF_HP_DHW_BOOST_ENTITY,
            CONF_WEATHER_ENTITY,
            CONF_INDOOR_TEMP,
            CONF_OUTDOOR_TEMP,
            CONF_HEAT_PUMP_POWER,
            CONF_HP_THERMAL_POWER,
            CONF_HP_FLOW_TEMP,
            CONF_HP_RETURN_TEMP,
            CONF_DHW_CYLINDER_TEMP,
            CONF_HP_COOLING_ENABLED,
            CONF_DIVERTER_POWER,
            CONF_DIVERTER_BOOST_ENTITY,
            CONF_ROOM_TEMP_SENSORS,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover HeishaMon (`heishamon` / MQTT) telemetry and control entities."""
        suggestions: dict[str, Any] = {CONF_HEISHAMON_PREFIX: "panasonic_heat_pump"}
        ent_reg = er.async_get(hass)

        for entry in ent_reg.entities.values():
            if entry.disabled:
                continue
            eid = entry.entity_id
            low = eid.lower()
            plat = (entry.platform or "").lower()
            if plat not in _HEISHAMON_PLATFORMS and not any(tok in low for tok in ("heishamon", "panasonic_heat_pump", "aquarea")):
                continue

            if eid.startswith(("number.", "input_number.")) and CONF_HP_FLOW_SETPOINT_ENTITY not in suggestions:
                if any(tok in low for tok in ("z1_heat_request_temp", "z1_heat_request", "heat_request_temp", "main_target_temp")):
                    suggestions[CONF_HP_FLOW_SETPOINT_ENTITY] = eid
            elif eid.startswith(("switch.", "button.")) and CONF_HP_DHW_BOOST_ENTITY not in suggestions:
                if any(tok in low for tok in ("force_dhw", "dhw_force", "powerful_mode")):
                    suggestions[CONF_HP_DHW_BOOST_ENTITY] = eid
            elif eid.startswith("water_heater.") and CONF_HP_WATER_HEATER_ENTITY not in suggestions:
                suggestions[CONF_HP_WATER_HEATER_ENTITY] = eid
            elif eid.startswith("climate.") and CONF_HP_CLIMATE_ENTITY not in suggestions:
                suggestions[CONF_HP_CLIMATE_ENTITY] = eid
            elif eid.startswith("sensor."):
                if CONF_HEAT_PUMP_POWER not in suggestions and any(tok in low for tok in ("heat_power_consumption", "power_consumption", "xtop0")):
                    suggestions[CONF_HEAT_PUMP_POWER] = eid
                elif CONF_HP_THERMAL_POWER not in suggestions and any(tok in low for tok in ("heat_power_production", "power_production", "xtop3")):
                    suggestions[CONF_HP_THERMAL_POWER] = eid
                elif CONF_HP_FLOW_TEMP not in suggestions and any(tok in low for tok in ("main_outlet_temp", "z1_water_temp")) and "target" not in low:
                    suggestions[CONF_HP_FLOW_TEMP] = eid
                elif CONF_HP_RETURN_TEMP not in suggestions and "main_inlet_temp" in low:
                    suggestions[CONF_HP_RETURN_TEMP] = eid
                elif CONF_HP_FLOW_TARGET_BASELINE not in suggestions and any(tok in low for tok in ("main_target_temp", "z1_water_target_temp")):
                    suggestions[CONF_HP_FLOW_TARGET_BASELINE] = eid
                elif CONF_OUTDOOR_TEMP not in suggestions and "outside_temp" in low and "pipe" not in low and "curve" not in low:
                    suggestions[CONF_OUTDOOR_TEMP] = eid
                elif CONF_INDOOR_TEMP not in suggestions and "room_thermostat_temp" in low:
                    suggestions[CONF_INDOOR_TEMP] = eid
                elif CONF_DHW_CYLINDER_TEMP not in suggestions and "dhw_temp" in low and "target" not in low:
                    suggestions[CONF_DHW_CYLINDER_TEMP] = eid
                elif CONF_HP_FLOW_RATE not in suggestions and "pump_flow" in low:
                    suggestions[CONF_HP_FLOW_RATE] = eid
                elif CONF_HP_COMPRESSOR_SPEED not in suggestions and "compressor_freq" in low:
                    suggestions[CONF_HP_COMPRESSOR_SPEED] = eid
                elif CONF_HP_DIAG_COMPRESSOR_HOURS not in suggestions and "operations_hours" in low:
                    suggestions[CONF_HP_DIAG_COMPRESSOR_HOURS] = eid
                elif CONF_HP_DIAG_COMPRESSOR_STARTS not in suggestions and "operations_counter" in low:
                    suggestions[CONF_HP_DIAG_COMPRESSOR_STARTS] = eid
                elif CONF_HP_OPERATING_STATE not in suggestions and any(tok in low for tok in ("operating_mode_state", "threeway_valve_state")):
                    suggestions[CONF_HP_OPERATING_STATE] = eid

        for k, v in discover_myenergi_diverter_entities(hass).items():
            suggestions.setdefault(k, v)
        return suggestions

    def read_baseline(self, hass: HomeAssistant, config: dict[str, Any]) -> dict[str, Any]:
        """Snapshot live HeishaMon flow/shift setpoint and operating state for 3-way restore."""
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        orig_flow = read_entity_float(hass, flow_eid) if flow_eid else None
        orig_mode: str | None = None
        orig_room: float | None = None
        if clim_eid:
            st = hass.states.get(clim_eid)
            if st is not None and str(st.state).strip().lower() not in _INVALID_STATES:
                orig_mode = str(st.state).strip().lower()
                raw_t = (st.attributes or {}).get("temperature")
                if raw_t is not None:
                    try:
                        orig_room = round(float(raw_t), 1)
                    except (TypeError, ValueError):
                        pass
        elif orig_flow is not None:
            orig_mode = "heat"
        return {
            "original_hvac_mode": orig_mode,
            "original_target_temp": orig_room,
            "original_flow_setpoint": round(orig_flow, 1) if orig_flow is not None else None,
            "original_heating_curve": None,
        }

    def restore_service_available(self, hass: HomeAssistant) -> bool:
        """Return True when HA number/climate or MQTT publish service is ready."""
        return bool(
            hass.services.has_service("number", "set_value")
            or hass.services.has_service("mqtt", "publish")
        )

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Confirm HeishaMon flow/shift entity reflects restored baseline value."""
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        if intent.restore_flow_temp_c is not None and flow_eid:
            cur = read_entity_float(hass, flow_eid)
            if cur is None or abs(cur - float(intent.restore_flow_temp_c)) > 0.5:
                return False
        return True

    async def _async_mqtt_cmd(self, hass: HomeAssistant, config: dict[str, Any], cmd: str, payload: str) -> bool:
        if not hass.services.has_service("mqtt", "publish"):
            return False
        prefix = str(config.get(CONF_HEISHAMON_PREFIX) or "panasonic_heat_pump").strip("/") or "panasonic_heat_pump"
        await hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/commands/{cmd}", "payload": str(payload), "retain": False},
            blocking=True,
        )
        return True

    async def _async_write_flow_or_shift(
        self, hass: HomeAssistant, config: dict[str, Any], target_flow_c: float, *, raw_override: float | None = None
    ) -> tuple[bool, float, str]:
        """Write HeishaMon flow target or curve shift, auto-scaling when Z1_Heat_Request_Temp is in -5..+5°C shift mode."""
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        if flow_eid and flow_eid.startswith(("number.", "input_number.")):
            dom = flow_eid.split(".", 1)[0]
            if raw_override is not None:
                val = _clamp_number(hass, flow_eid, raw_override, -5.0, 60.0)
                mode_lbl = "shift" if _is_shift_mode_entity(hass, flow_eid) else "flow"
            elif _is_shift_mode_entity(hass, flow_eid):
                base_flow = read_entity_float(hass, config.get(CONF_HP_FLOW_TARGET_BASELINE)) or 35.0
                shift = round(float(target_flow_c) - float(base_flow))
                val = _clamp_number(hass, flow_eid, float(shift), -5.0, 5.0)
                mode_lbl = "shift"
            else:
                val = _clamp_number(hass, flow_eid, float(target_flow_c), 20.0, 55.0)
                mode_lbl = "flow"
            await hass.services.async_call(dom, "set_value", {"entity_id": flow_eid, "value": val}, blocking=True)
            return True, val, mode_lbl

        val = round(max(20.0, min(55.0, float(raw_override if raw_override is not None else target_flow_c))), 0)
        ok = await self._async_mqtt_cmd(hass, config, "SetZ1HeatRequestTemperature", f"{int(val)}")
        return ok, float(val), "mqtt_flow"

    async def async_execute_intent(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> DispatchOutcome:
        """Translate HeatPumpIntent commands into local Panasonic HeishaMon writes."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)

        try:
            if intent.intent == HeatPumpIntentType.SET_FLOW_TEMP:
                if intent.target_temp_c is None:
                    return DispatchOutcome(False, "missing_target_temp", "Flow intent missing target_temp_c.")
                ok, written, mode_lbl = await self._async_write_flow_or_shift(hass, config, float(intent.target_temp_c))
                return DispatchOutcome(
                    applied=ok,
                    reason_code=f"heishamon_{mode_lbl}_set" if ok else "heishamon_write_failed",
                    decision_summary=intent.reason or (f"Set Panasonic Aquarea {mode_lbl} target to {written:+.1f}°C." if mode_lbl == "shift" else f"Set Panasonic Aquarea flow target to {written:.1f}°C."),
                    details={"written": written, "mode": mode_lbl},
                )

            if intent.intent == HeatPumpIntentType.PAUSE_HEATING:
                flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
                if flow_eid and _is_shift_mode_entity(hass, flow_eid):
                    ok, written, mode_lbl = await self._async_write_flow_or_shift(hass, config, 20.0, raw_override=-5.0)
                else:
                    ok, written, mode_lbl = await self._async_write_flow_or_shift(hass, config, 20.0, raw_override=20.0)
                return DispatchOutcome(
                    applied=ok,
                    reason_code="heishamon_heating_paused" if ok else "heishamon_write_failed",
                    decision_summary=intent.reason or f"Paused Panasonic Aquarea space heating ({mode_lbl}={written:.1f}°C; DHW unaffected).",
                    details={"written": written, "mode": mode_lbl},
                )

            if intent.intent == HeatPumpIntentType.RESUME_AUTO:
                any_ok = False
                if intent.restore_flow_temp_c is not None:
                    ok, _, _ = await self._async_write_flow_or_shift(
                        hass, config, float(intent.restore_flow_temp_c), raw_override=float(intent.restore_flow_temp_c)
                    )
                    any_ok = any_ok or ok
                else:
                    flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
                    if flow_eid and _is_shift_mode_entity(hass, flow_eid):
                        ok, _, _ = await self._async_write_flow_or_shift(hass, config, 35.0, raw_override=0.0)
                        any_ok = any_ok or ok
                if intent.verify_after_write and not self.verify_restored(hass, config, intent):
                    return DispatchOutcome(False, "restore_verification_failed", "HeishaMon readback not yet confirmed.")
                return DispatchOutcome(
                    applied=any_ok or intent.restore_flow_temp_c is None,
                    reason_code="heishamon_auto_resumed",
                    decision_summary=intent.reason or "Restored Panasonic Aquarea to saved automatic baseline.",
                )

            if intent.intent == HeatPumpIntentType.BOOST_DHW:
                boost_eid = str(config.get(CONF_HP_DHW_BOOST_ENTITY) or "").strip()
                if boost_eid:
                    dom = boost_eid.split(".", 1)[0]
                    if dom == "switch":
                        await hass.services.async_call("switch", "turn_on", {"entity_id": boost_eid}, blocking=True)
                        return DispatchOutcome(True, "heishamon_dhw_boosted", intent.reason or f"Enabled Panasonic Force DHW ({boost_eid}).")
                    if dom == "button":
                        await hass.services.async_call("button", "press", {"entity_id": boost_eid}, blocking=True)
                        return DispatchOutcome(True, "heishamon_dhw_boosted", intent.reason or f"Pressed Panasonic Force DHW ({boost_eid}).")
                ok = await self._async_mqtt_cmd(hass, config, "SetForceDHW", "1")
                return DispatchOutcome(ok, "heishamon_dhw_boosted" if ok else "heishamon_write_failed", intent.reason or "Triggered Panasonic Force DHW via HeishaMon MQTT.")

            if intent.intent == HeatPumpIntentType.CANCEL_DHW_BOOST:
                boost_eid = str(config.get(CONF_HP_DHW_BOOST_ENTITY) or "").strip()
                if boost_eid and boost_eid.startswith("switch."):
                    await hass.services.async_call("switch", "turn_off", {"entity_id": boost_eid}, blocking=True)
                    return DispatchOutcome(True, "heishamon_dhw_cancelled", intent.reason or f"Cancelled Panasonic Force DHW ({boost_eid}).")
                ok = await self._async_mqtt_cmd(hass, config, "SetForceDHW", "0")
                return DispatchOutcome(ok, "heishamon_dhw_cancelled" if ok else "heishamon_write_failed", intent.reason or "Cancelled Panasonic Force DHW via HeishaMon MQTT.")

            if intent.intent == HeatPumpIntentType.SET_DHW_TEMP:
                if intent.target_temp_c is None:
                    return DispatchOutcome(False, "missing_dhw_temp", "DHW setpoint intent missing target_temp_c.")
                sp = max(40.0, min(65.0, round(float(intent.target_temp_c), 0)))
                wh_eid = str(config.get(CONF_HP_WATER_HEATER_ENTITY) or "").strip()
                if wh_eid and wh_eid.startswith("water_heater."):
                    await hass.services.async_call("water_heater", "set_temperature", {"entity_id": wh_eid, "temperature": sp}, blocking=True)
                    return DispatchOutcome(True, "heishamon_dhw_temp_set", intent.reason or f"Set Panasonic DHW target to {sp:.0f}°C.")
                ok = await self._async_mqtt_cmd(hass, config, "SetDHWTemp", f"{int(sp)}")
                return DispatchOutcome(ok, "heishamon_dhw_temp_set" if ok else "heishamon_write_failed", intent.reason or f"Set Panasonic DHW target to {sp:.0f}°C via MQTT.")

        except Exception as err:
            _LOGGER.warning("GridIQ Panasonic HeishaMon write failed (%s): %s", intent.intent, err)
            return DispatchOutcome(False, "heishamon_write_failed", f"Panasonic HeishaMon write failed: {err}")

        return DispatchOutcome(False, "unsupported_intent", f"Unsupported intent for Panasonic HeishaMon: {intent.intent.value}")
