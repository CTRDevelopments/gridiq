"""Samsung EHS Local (NASA RS-485 / Modbus) heat pump adapter for GridIQ."""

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
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_FLOW_TEMP,
    CONF_HP_OPERATING_STATE,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_ROOM_TEMP_SENSORS,
    CONF_WEATHER_ENTITY,
    HEATPUMP_BACKEND_SAMSUNG_EHS,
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

_SAMSUNG_DEDICATED_PLATFORMS: frozenset[str] = frozenset({"samsungehs", "ehs_sentinel", "heatsync", "samsung_ehs"})
_SAMSUNG_GENERIC_PLATFORMS: frozenset[str] = frozenset({"esphome", "mqtt", "modbus"})
_SAMSUNG_BRAND_TOKENS: tuple[str, ...] = ("samsungehs", "samsung_ehs", "samsung_nasa", "ehs_sentinel", "ehs_mono", "ehs_tdm", "climatehub", "nasa_")
_INVALID_STATES: frozenset[str] = frozenset({"", "unknown", "unavailable", "none"})


def _is_samsung_ehs_entry(entry: Any) -> bool:
    plat = (getattr(entry, "platform", "") or "").lower()
    if plat in _SAMSUNG_DEDICATED_PLATFORMS:
        return True
    if plat in _SAMSUNG_GENERIC_PLATFORMS:
        blob = f"{getattr(entry, 'entity_id', '')} {getattr(entry, 'original_name', '') or ''}".lower()
        return any(tok in blob for tok in _SAMSUNG_BRAND_TOKENS)
    return False


class SamsungEHSHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Local control & telemetry adapter for Samsung EHS (Mono HTQ / R290 Gen 7 / R32 Gen 6 / ClimateHub).

    Works out of the box with local NASA RS-485 & Modbus bridges:
    - `pantherale0/ha-samsungehs` (`samsungehs`)
    - `HeatSync` / `esphome-samsung-nasa` / `nasactl` MQTT / Intesis Modbus.
    Space heating (`climate.*` / flow `number.*`) and DHW (`water_heater.*` Eco/Heat Pump/Performance)
    remain strictly decoupled, with full Frenck 3-way baseline restore.
    """

    adapter_id = HEATPUMP_BACKEND_SAMSUNG_EHS
    display_name = "Samsung EHS Local (NASA RS-485 / Modbus)"
    platforms = tuple(_SAMSUNG_DEDICATED_PLATFORMS)

    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=True,
        supports_room_temp_control=True,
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
        """Return True if any Samsung EHS local bridge entities are registered in HA."""
        ent_reg = er.async_get(hass)
        return any(
            not entry.disabled and _is_samsung_ehs_entry(entry)
            for entry in ent_reg.entities.values()
        )

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Advertise exact capabilities based on mapped Samsung EHS entities."""
        return HeatPumpCapabilities(
            supports_flow_temp_control=bool(config.get(CONF_HP_FLOW_SETPOINT_ENTITY)),
            supports_room_temp_control=bool(config.get(CONF_HP_CLIMATE_ENTITY)),
            supports_heating_curve_write=False,
            supports_room_modulation_select=False,
            supports_dhw_boost=bool(config.get(CONF_HP_WATER_HEATER_ENTITY) or config.get(CONF_HP_DHW_BOOST_ENTITY)),
            supports_dhw_setpoint_write=bool(config.get(CONF_HP_WATER_HEATER_ENTITY)),
            supports_cooling=is_cooling_configured(config, default=True),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=False,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Ordered Config Flow fields for Samsung EHS Local setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_HP_CLIMATE_ENTITY,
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
        """Auto-discover local Samsung EHS NASA / Modbus entities."""
        suggestions: dict[str, Any] = {}
        ent_reg = er.async_get(hass)

        for entry in ent_reg.entities.values():
            if entry.disabled or not _is_samsung_ehs_entry(entry):
                continue
            eid = entry.entity_id
            low = eid.lower()
            if eid.startswith("climate.") and CONF_HP_CLIMATE_ENTITY not in suggestions:
                if "zone_2" not in low and "z2" not in low and "dhw" not in low:
                    suggestions[CONF_HP_CLIMATE_ENTITY] = eid
            elif eid.startswith("water_heater.") and CONF_HP_WATER_HEATER_ENTITY not in suggestions:
                suggestions[CONF_HP_WATER_HEATER_ENTITY] = eid
            elif eid.startswith(("number.", "input_number.")) and CONF_HP_FLOW_SETPOINT_ENTITY not in suggestions:
                if any(tok in low for tok in ("water_outlet_target", "flow_target", "water_law_target", "target_water_temp", "zone_1_water_target")):
                    suggestions[CONF_HP_FLOW_SETPOINT_ENTITY] = eid
            elif eid.startswith(("switch.", "button.")) and CONF_HP_DHW_BOOST_ENTITY not in suggestions:
                if any(tok in low for tok in ("dhw_boost", "dhw_force", "dhw_power", "hot_water_boost")):
                    suggestions[CONF_HP_DHW_BOOST_ENTITY] = eid
            elif eid.startswith("sensor."):
                if CONF_HEAT_PUMP_POWER not in suggestions and any(tok in low for tok in ("power_consumption", "electric_power", "input_power", "instantaneous_power")):
                    suggestions[CONF_HEAT_PUMP_POWER] = eid
                elif CONF_HP_THERMAL_POWER not in suggestions and any(tok in low for tok in ("heat_output", "thermal_power", "heating_power", "produced_power")):
                    suggestions[CONF_HP_THERMAL_POWER] = eid
                elif CONF_HP_FLOW_TEMP not in suggestions and any(tok in low for tok in ("water_out", "flow_temp", "leaving_water", "tw2")) and "target" not in low:
                    suggestions[CONF_HP_FLOW_TEMP] = eid
                elif CONF_HP_RETURN_TEMP not in suggestions and any(tok in low for tok in ("water_in", "return_temp", "entering_water", "tw1")):
                    suggestions[CONF_HP_RETURN_TEMP] = eid
                elif CONF_OUTDOOR_TEMP not in suggestions and any(tok in low for tok in ("outdoor_temp", "outside_temp", "ambient_temp")):
                    suggestions[CONF_OUTDOOR_TEMP] = eid
                elif CONF_INDOOR_TEMP not in suggestions and any(tok in low for tok in ("indoor_temp", "room_temp")) and "target" not in low:
                    suggestions[CONF_INDOOR_TEMP] = eid
                elif CONF_DHW_CYLINDER_TEMP not in suggestions and any(tok in low for tok in ("dhw_temp", "tank_temp", "hot_water_temp")) and "target" not in low:
                    suggestions[CONF_DHW_CYLINDER_TEMP] = eid
                elif CONF_HP_FLOW_RATE not in suggestions and "flow_rate" in low:
                    suggestions[CONF_HP_FLOW_RATE] = eid
                elif CONF_HP_COMPRESSOR_SPEED not in suggestions and any(tok in low for tok in ("compressor_freq", "compressor_speed")):
                    suggestions[CONF_HP_COMPRESSOR_SPEED] = eid
                elif CONF_HP_OPERATING_STATE not in suggestions and any(tok in low for tok in ("operation_mode", "operating_mode", "3way_valve")):
                    suggestions[CONF_HP_OPERATING_STATE] = eid

        for k, v in discover_myenergi_diverter_entities(hass).items():
            suggestions.setdefault(k, v)
        return suggestions

    def read_baseline(self, hass: HomeAssistant, config: dict[str, Any]) -> dict[str, Any]:
        """Snapshot live Samsung EHS climate mode/temp and flow setpoint for 3-way restore."""
        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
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
        orig_flow = read_entity_float(hass, flow_eid) if flow_eid else None
        return {
            "original_hvac_mode": orig_mode,
            "original_target_temp": orig_room,
            "original_flow_setpoint": round(orig_flow, 1) if orig_flow is not None else None,
            "original_heating_curve": None,
        }

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Confirm Samsung EHS entities reflect restored baseline."""
        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        if intent.restore_hvac_mode and clim_eid:
            st = hass.states.get(clim_eid)
            if st is None or str(st.state).strip().lower() != str(intent.restore_hvac_mode).strip().lower():
                return False
        if intent.target_temp_c is not None and clim_eid:
            st = hass.states.get(clim_eid)
            raw_t = (st.attributes or {}).get("temperature") if st is not None else None
            try:
                if raw_t is None or abs(float(raw_t) - float(intent.target_temp_c)) > 0.25:
                    return False
            except (TypeError, ValueError):
                return False
        if intent.restore_flow_temp_c is not None and flow_eid:
            cur = read_entity_float(hass, flow_eid)
            if cur is None or abs(cur - float(intent.restore_flow_temp_c)) > 0.5:
                return False
        return True

    async def async_execute_intent(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> DispatchOutcome:
        """Translate HeatPumpIntent commands into local Samsung EHS HA entity writes."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)

        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        wh_eid = str(config.get(CONF_HP_WATER_HEATER_ENTITY) or "").strip()
        dhw_boost_eid = str(config.get(CONF_HP_DHW_BOOST_ENTITY) or "").strip()

        try:
            if intent.intent == HeatPumpIntentType.SET_FLOW_TEMP:
                if not flow_eid or intent.target_temp_c is None:
                    return DispatchOutcome(False, "missing_flow_entity", "Samsung EHS flow setpoint entity not configured.")
                val = round(max(15.0, min(65.0, float(intent.target_temp_c))), 1)
                dom = flow_eid.split(".", 1)[0]
                if dom in ("number", "input_number"):
                    await hass.services.async_call(dom, "set_value", {"entity_id": flow_eid, "value": val}, blocking=True)
                    return DispatchOutcome(True, "samsung_flow_set", intent.reason or f"Set Samsung EHS flow target to {val:.1f}°C.")
                return DispatchOutcome(False, "invalid_flow_domain", f"Unsupported flow domain: {dom}")

            if intent.intent == HeatPumpIntentType.SET_ROOM_TEMP:
                if not clim_eid or intent.target_temp_c is None:
                    return DispatchOutcome(False, "missing_climate_entity", "Samsung EHS climate entity not configured.")
                val = round(max(10.0, min(30.0, float(intent.target_temp_c))), 1)
                st = hass.states.get(clim_eid)
                if st is not None and str(st.state).strip().lower() == "off":
                    await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": clim_eid, "hvac_mode": "heat"}, blocking=True)
                await hass.services.async_call("climate", "set_temperature", {"entity_id": clim_eid, "temperature": val}, blocking=True)
                return DispatchOutcome(True, "samsung_room_set", intent.reason or f"Set Samsung EHS room target to {val:.1f}°C.")

            if intent.intent == HeatPumpIntentType.PAUSE_HEATING:
                if clim_eid:
                    await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": clim_eid, "hvac_mode": "off"}, blocking=True)
                    return DispatchOutcome(True, "samsung_heating_paused", intent.reason or "Paused Samsung EHS space heating (DHW unaffected).")
                if flow_eid and flow_eid.startswith(("number.", "input_number.")):
                    await hass.services.async_call(flow_eid.split(".", 1)[0], "set_value", {"entity_id": flow_eid, "value": 20.0}, blocking=True)
                    return DispatchOutcome(True, "samsung_heating_paused", intent.reason or "Set Samsung EHS flow target to 20°C setback (DHW unaffected).")
                return DispatchOutcome(False, "missing_climate_entity", "No Samsung EHS space-heating control entity configured.")

            if intent.intent == HeatPumpIntentType.RESUME_AUTO:
                any_ok = False
                if clim_eid and intent.restore_hvac_mode:
                    await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": clim_eid, "hvac_mode": str(intent.restore_hvac_mode)}, blocking=True)
                    any_ok = True
                if clim_eid and intent.target_temp_c is not None:
                    await hass.services.async_call("climate", "set_temperature", {"entity_id": clim_eid, "temperature": round(float(intent.target_temp_c), 1)}, blocking=True)
                    any_ok = True
                if flow_eid and intent.restore_flow_temp_c is not None and flow_eid.startswith(("number.", "input_number.")):
                    await hass.services.async_call(flow_eid.split(".", 1)[0], "set_value", {"entity_id": flow_eid, "value": round(float(intent.restore_flow_temp_c), 1)}, blocking=True)
                    any_ok = True
                if intent.verify_after_write and not self.verify_restored(hass, config, intent):
                    return DispatchOutcome(False, "restore_verification_failed", "Samsung EHS readback has not confirmed restored baseline yet.")
                return DispatchOutcome(any_ok, "samsung_auto_resumed" if any_ok else "samsung_noop", intent.reason or "Restored Samsung EHS to saved settings.")

            if intent.intent == HeatPumpIntentType.BOOST_DHW:
                if dhw_boost_eid:
                    dom = dhw_boost_eid.split(".", 1)[0]
                    if dom == "switch":
                        await hass.services.async_call("switch", "turn_on", {"entity_id": dhw_boost_eid}, blocking=True)
                        return DispatchOutcome(True, "samsung_dhw_boosted", intent.reason or f"Triggered Samsung EHS DHW boost ({dhw_boost_eid}).")
                    if dom == "button":
                        await hass.services.async_call("button", "press", {"entity_id": dhw_boost_eid}, blocking=True)
                        return DispatchOutcome(True, "samsung_dhw_boosted", intent.reason or f"Triggered Samsung EHS DHW boost ({dhw_boost_eid}).")
                if wh_eid:
                    st = hass.states.get(wh_eid)
                    ops = [str(o).lower() for o in ((st.attributes or {}).get("operation_list") or [])] if st else []
                    chosen = next((m for m in ("performance", "heat_pump", "eco") if m in ops), "heat_pump")
                    await hass.services.async_call("water_heater", "set_operation_mode", {"entity_id": wh_eid, "operation_mode": chosen}, blocking=True)
                    if intent.target_temp_c is not None:
                        sp = max(40.0, min(65.0, round(float(intent.target_temp_c), 0)))
                        await hass.services.async_call("water_heater", "set_temperature", {"entity_id": wh_eid, "temperature": sp}, blocking=True)
                    return DispatchOutcome(True, "samsung_dhw_boosted", intent.reason or f"Set Samsung EHS DHW mode to {chosen}.")
                return DispatchOutcome(False, "missing_dhw_entity", "No Samsung EHS water_heater or DHW boost entity configured.")

            if intent.intent == HeatPumpIntentType.CANCEL_DHW_BOOST:
                if dhw_boost_eid and dhw_boost_eid.startswith("switch."):
                    await hass.services.async_call("switch", "turn_off", {"entity_id": dhw_boost_eid}, blocking=True)
                    return DispatchOutcome(True, "samsung_dhw_cancelled", intent.reason or "Ended Samsung EHS DHW boost.")
                if wh_eid:
                    st = hass.states.get(wh_eid)
                    ops = [str(o).lower() for o in ((st.attributes or {}).get("operation_list") or [])] if st else []
                    chosen = next((m for m in ("eco", "heat_pump") if m in ops), "eco")
                    await hass.services.async_call("water_heater", "set_operation_mode", {"entity_id": wh_eid, "operation_mode": chosen}, blocking=True)
                    return DispatchOutcome(True, "samsung_dhw_cancelled", intent.reason or f"Returned Samsung EHS DHW to {chosen} mode.")
                return DispatchOutcome(False, "missing_dhw_entity", "No Samsung EHS DHW entity configured.")

            if intent.intent == HeatPumpIntentType.SET_DHW_TEMP:
                if not wh_eid or intent.target_temp_c is None:
                    return DispatchOutcome(False, "missing_dhw_entity", "Samsung EHS water_heater entity not configured.")
                sp = max(40.0, min(65.0, round(float(intent.target_temp_c), 0)))
                await hass.services.async_call("water_heater", "set_temperature", {"entity_id": wh_eid, "temperature": sp}, blocking=True)
                return DispatchOutcome(True, "samsung_dhw_temp_set", intent.reason or f"Set Samsung EHS DHW target to {sp:.0f}°C.")

        except Exception as err:
            _LOGGER.warning("GridIQ Samsung EHS write failed (%s): %s", intent.intent, err)
            return DispatchOutcome(False, "samsung_write_failed", f"Samsung EHS write failed: {err}")

        return DispatchOutcome(False, "unsupported_intent", f"Unsupported intent for Samsung EHS: {intent.intent.value}")
