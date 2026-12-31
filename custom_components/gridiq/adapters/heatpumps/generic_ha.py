"""Generic Home Assistant and Autonomous / Monitor-Only heat pump adapters for GridIQ."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    CONF_HP_OPERATING_STATE,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_COMPRESSOR_UTIL,
    CONF_HP_COP_HC,
    CONF_HP_COP_HWC,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_DIAG_COMPRESSOR_HOURS,
    CONF_HP_DIAG_COMPRESSOR_STARTS,
    CONF_HP_DIAG_ENERGY_INTEGRAL,
    CONF_HP_DIAG_WATER_PRESSURE,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_HEATING_CURVE_ENTITY,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_ROOM_TEMP_SENSORS,
    CONF_WEATHER_ENTITY,
    HEATPUMP_BACKEND_GENERIC,
    HEATPUMP_BACKEND_MONITOR,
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

# Well-known Home Assistant air-to-water heat pump integration platforms used for
# conservative entity discovery in Generic HA mode.
_KNOWN_HP_PLATFORMS: frozenset[str] = frozenset(
    {
        "mypyllant",
        "melcloud",
        "daikin",
        "daikin_onecta",
        "nibe_heatpump",
        "vicare",
        "samsung_ac",
        "panasonic_cc",
        "aquarea",
    }
)


def _clamp_to_entity_bounds(
    hass: HomeAssistant,
    entity_id: str,
    value: float,
    min_attr: str = "min",
    max_attr: str = "max",
    default_min: float = 0.0,
    default_max: float = 100.0,
) -> float:
    """Clamp value to the target HA entity's advertised min/max attributes."""
    lo = default_min
    hi = default_max
    st = hass.states.get(entity_id)
    if st is not None:
        raw_lo = st.attributes.get(min_attr)
        raw_hi = st.attributes.get(max_attr)
        try:
            if raw_lo is not None:
                lo = float(raw_lo)
        except (ValueError, TypeError):
            pass
        try:
            if raw_hi is not None:
                hi = float(raw_hi)
        except (ValueError, TypeError):
            pass
    if hi < lo:
        lo, hi = default_min, default_max
    return max(lo, min(hi, value))


class GenericHAHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Entity-driven adapter for any heat pump integrated into Home Assistant."""

    adapter_id = HEATPUMP_BACKEND_GENERIC
    display_name = "Home Assistant Entities (myVAILLANT / MELCloud / Daikin / NIBE / Samsung / Panasonic)"
    platforms = ()
    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=False,
        supports_room_temp_control=True,
        supports_heating_curve_write=False,
        supports_room_modulation_select=False,
        supports_dhw_boost=False,
        supports_dhw_setpoint_write=False,
        supports_cooling=False,
        supports_diverter_boost=False,
        supports_live_cop=False,
        is_advisory_only=False,
    )

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Dynamically advertise only controls backed by mapped HA entities."""
        has_flow = bool(config.get(CONF_HP_FLOW_SETPOINT_ENTITY))
        has_room = bool(config.get(CONF_HP_CLIMATE_ENTITY))
        has_curve = bool(config.get(CONF_HP_HEATING_CURVE_ENTITY))
        has_wh = bool(config.get(CONF_HP_WATER_HEATER_ENTITY))
        has_dhw_boost = bool(config.get(CONF_HP_DHW_BOOST_ENTITY) or has_wh)

        return HeatPumpCapabilities(
            supports_flow_temp_control=has_flow,
            supports_room_temp_control=has_room,
            supports_heating_curve_write=has_curve,
            supports_room_modulation_select=False,
            supports_dhw_boost=has_dhw_boost,
            supports_dhw_setpoint_write=has_wh,
            supports_cooling=is_cooling_configured(config, default=False),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=False,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow field keys for Generic HA Heat Pump setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_WEATHER_ENTITY,
            CONF_INDOOR_TEMP,
            CONF_OUTDOOR_TEMP,
            CONF_HEAT_PUMP_POWER,
            CONF_HP_THERMAL_POWER,
            CONF_HP_FLOW_TEMP,
            CONF_DHW_CYLINDER_TEMP,
            CONF_HP_CLIMATE_ENTITY,
            CONF_HP_FLOW_SETPOINT_ENTITY,
            CONF_HP_HEATING_CURVE_ENTITY,
            CONF_HP_WATER_HEATER_ENTITY,
            CONF_HP_DHW_BOOST_ENTITY,
            CONF_HP_COOLING_ENABLED,
            CONF_DIVERTER_POWER,
            CONF_DIVERTER_BOOST_ENTITY,
            CONF_ROOM_TEMP_SENSORS,
        )

    def read_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> dict[str, Any]:
        """Read live climate mode, room setpoint, flow setpoint, and heating curve."""
        snap: dict[str, Any] = {
            "original_hvac_mode": None,
            "original_target_temp": None,
            "original_flow_setpoint": None,
            "original_heating_curve": None,
        }
        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        if clim_eid:
            st = hass.states.get(clim_eid)
            if st is not None and str(st.state).strip().lower() not in ("unknown", "unavailable", ""):
                snap["original_hvac_mode"] = str(st.state)
                raw_t = st.attributes.get("temperature")
                if raw_t is not None:
                    try:
                        snap["original_target_temp"] = round(float(raw_t), 1)
                    except (ValueError, TypeError):
                        pass

        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        if flow_eid:
            st_f = hass.states.get(flow_eid)
            if st_f is not None:
                raw_f = (
                    st_f.attributes.get("temperature")
                    if flow_eid.startswith("climate.")
                    else st_f.state
                )
                if raw_f not in (None, "unknown", "unavailable", ""):
                    try:
                        snap["original_flow_setpoint"] = round(float(raw_f), 1)
                    except (ValueError, TypeError):
                        pass

        curve_eid = str(config.get(CONF_HP_HEATING_CURVE_ENTITY) or "").strip()
        if curve_eid:
            val_c = read_entity_float(hass, curve_eid)
            if val_c is not None:
                snap["original_heating_curve"] = round(val_c, 2)

        return snap

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Verify target entities are available and reflect restored values."""
        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        curve_eid = str(config.get(CONF_HP_HEATING_CURVE_ENTITY) or "").strip()

        if flow_eid and intent.restore_flow_temp_c is not None:
            st_f = hass.states.get(flow_eid)
            if st_f is None or str(st_f.state).strip().lower() in ("unknown", "unavailable", ""):
                return False
            raw_f = (
                st_f.attributes.get("temperature")
                if flow_eid.startswith("climate.")
                else st_f.state
            )
            try:
                if raw_f is None or abs(float(raw_f) - float(intent.restore_flow_temp_c)) > 0.15:
                    return False
            except (ValueError, TypeError):
                return False

        if curve_eid and intent.restore_heating_curve is not None:
            val_c = read_entity_float(hass, curve_eid)
            if val_c is None or abs(val_c - float(intent.restore_heating_curve)) > 0.02:
                return False

        if clim_eid and (intent.target_temp_c is not None or intent.restore_hvac_mode):
            st_c = hass.states.get(clim_eid)
            if st_c is None or str(st_c.state).strip().lower() in ("unknown", "unavailable", ""):
                return False
            if intent.restore_hvac_mode:
                if str(st_c.state).strip().lower() != str(intent.restore_hvac_mode).strip().lower():
                    return False
            if intent.target_temp_c is not None:
                raw_t = st_c.attributes.get("temperature")
                if raw_t is not None:
                    try:
                        if abs(float(raw_t) - float(intent.target_temp_c)) > 0.15:
                            return False
                    except (ValueError, TypeError):
                        return False

        return True

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Conservatively discover entities from known HA heat pump & diverter platforms."""
        suggestions: dict[str, Any] = {}
        ent_reg = er.async_get(hass)

        for entry in ent_reg.entities.values():
            if entry.disabled:
                continue
            eid = entry.entity_id
            low = eid.lower()
            platform = (entry.platform or "").lower()

            if platform in _KNOWN_HP_PLATFORMS:
                if CONF_HP_CLIMATE_ENTITY not in suggestions and eid.startswith("climate."):
                    suggestions[CONF_HP_CLIMATE_ENTITY] = eid
                elif CONF_HP_WATER_HEATER_ENTITY not in suggestions and eid.startswith(
                    "water_heater."
                ):
                    suggestions[CONF_HP_WATER_HEATER_ENTITY] = eid
                elif (
                    CONF_HP_HEATING_CURVE_ENTITY not in suggestions
                    and eid.startswith("number.")
                    and "curve" in low
                ):
                    suggestions[CONF_HP_HEATING_CURVE_ENTITY] = eid
                elif (
                    CONF_HP_FLOW_SETPOINT_ENTITY not in suggestions
                    and eid.startswith("number.")
                    and any(tok in low for tok in ("flow_temp", "leaving_water", "target_flow"))
                ):
                    suggestions[CONF_HP_FLOW_SETPOINT_ENTITY] = eid
                elif (
                    CONF_HP_DHW_BOOST_ENTITY not in suggestions
                    and eid.startswith(("button.", "switch."))
                    and any(tok in low for tok in ("boost", "hot_water", "dhw"))
                ):
                    suggestions[CONF_HP_DHW_BOOST_ENTITY] = eid
                elif eid.startswith("sensor."):
                    if (
                        CONF_HP_FLOW_TEMP not in suggestions
                        and any(tok in low for tok in ("flow_temp", "leaving_water"))
                        and "target" not in low
                        and "desired" not in low
                    ):
                        suggestions[CONF_HP_FLOW_TEMP] = eid
                    elif (
                        CONF_DHW_CYLINDER_TEMP not in suggestions
                        and any(
                            tok in low
                            for tok in (
                                "domestic_hot_water",
                                "dhw_temp",
                                "tank_temp",
                                "cylinder_temp",
                            )
                        )
                    ):
                        suggestions[CONF_DHW_CYLINDER_TEMP] = eid
                    elif (
                        CONF_OUTDOOR_TEMP not in suggestions
                        and any(tok in low for tok in ("outdoor_temp", "outside_temp"))
                    ):
                        suggestions[CONF_OUTDOOR_TEMP] = eid
                    elif (
                        CONF_HP_THERMAL_POWER not in suggestions
                        and any(tok in low for tok in ("heat_output", "thermal_power", "yield_power"))
                    ):
                        suggestions[CONF_HP_THERMAL_POWER] = eid

        for k, v in discover_myenergi_diverter_entities(hass).items():
            suggestions.setdefault(k, v)

        return suggestions

    async def _async_set_number_entity(
        self,
        hass: HomeAssistant,
        entity_id: str,
        value: float,
        default_min: float,
        default_max: float,
    ) -> float:
        """Write a clamped float to a number or input_number entity."""
        domain = entity_id.split(".", 1)[0]
        clamped = _clamp_to_entity_bounds(
            hass,
            entity_id,
            value,
            min_attr="min",
            max_attr="max",
            default_min=default_min,
            default_max=default_max,
        )
        await hass.services.async_call(
            domain,
            "set_value",
            {"entity_id": entity_id, "value": round(clamped, 2)},
            blocking=True,
        )
        return clamped

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Translate abstract HeatPumpIntent commands into generic HA service calls."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)

        clim_eid = str(config.get(CONF_HP_CLIMATE_ENTITY) or "").strip()
        flow_eid = str(config.get(CONF_HP_FLOW_SETPOINT_ENTITY) or "").strip()
        curve_eid = str(config.get(CONF_HP_HEATING_CURVE_ENTITY) or "").strip()
        wh_eid = str(config.get(CONF_HP_WATER_HEATER_ENTITY) or "").strip()
        boost_eid = str(config.get(CONF_HP_DHW_BOOST_ENTITY) or "").strip()

        try:
            if intent.intent == HeatPumpIntentType.SET_FLOW_TEMP:
                if not flow_eid:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="flow_entity_not_configured",
                        decision_summary="No flow temperature setpoint entity configured.",
                    )
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_target_temp",
                        decision_summary="Flow temperature intent missing target_temp_c.",
                    )
                domain = flow_eid.split(".", 1)[0]
                if domain in ("number", "input_number"):
                    written = await self._async_set_number_entity(
                        hass, flow_eid, float(intent.target_temp_c), 15.0, 60.0
                    )
                elif domain == "climate":
                    written = _clamp_to_entity_bounds(
                        hass,
                        flow_eid,
                        float(intent.target_temp_c),
                        min_attr="min_temp",
                        max_attr="max_temp",
                        default_min=15.0,
                        default_max=60.0,
                    )
                    await hass.services.async_call(
                        "climate",
                        "set_temperature",
                        {"entity_id": flow_eid, "temperature": round(written, 1)},
                        blocking=True,
                    )
                else:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="unsupported_flow_domain",
                        decision_summary=f"Unsupported flow setpoint entity: {flow_eid}",
                    )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_flow_temp_set",
                    decision_summary=intent.reason or f"Set flow target to {written:.1f}°C.",
                    details={"flow_temp_c": round(written, 1)},
                )

            if intent.intent == HeatPumpIntentType.SET_ROOM_TEMP:
                if not clim_eid:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="climate_not_configured",
                        decision_summary="No heat pump climate entity configured.",
                    )
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_target_temp",
                        decision_summary="Room temperature intent missing target_temp_c.",
                    )
                clim_st = hass.states.get(clim_eid)
                if clim_st is not None and str(clim_st.state).lower() == "off":
                    modes = [str(m).lower() for m in (clim_st.attributes.get("hvac_modes") or [])]
                    for desired in ("heat", "auto", "heat_cool"):
                        if desired in modes:
                            await hass.services.async_call(
                                "climate",
                                "set_hvac_mode",
                                {"entity_id": clim_eid, "hvac_mode": desired},
                                blocking=True,
                            )
                            break
                written = _clamp_to_entity_bounds(
                    hass,
                    clim_eid,
                    float(intent.target_temp_c),
                    min_attr="min_temp",
                    max_attr="max_temp",
                    default_min=5.0,
                    default_max=30.0,
                )
                await hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": clim_eid, "temperature": round(written, 1)},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_room_temp_set",
                    decision_summary=intent.reason or f"Set room target to {written:.1f}°C.",
                    details={"room_temp_c": round(written, 1)},
                )

            if intent.intent == HeatPumpIntentType.PAUSE_HEATING:
                if not clim_eid:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="climate_not_configured",
                        decision_summary="No heat pump climate entity configured to pause heating.",
                    )
                clim_st = hass.states.get(clim_eid)
                modes = [
                    str(m).lower()
                    for m in ((clim_st.attributes.get("hvac_modes") or []) if clim_st else [])
                ]
                if "off" in modes and intent.target_temp_c is None:
                    await hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": clim_eid, "hvac_mode": "off"},
                        blocking=True,
                    )
                    return DispatchOutcome(
                        applied=True,
                        reason_code="ha_heating_off",
                        decision_summary=intent.reason or "Switched heat pump climate entity Off.",
                    )
                setback = _clamp_to_entity_bounds(
                    hass,
                    clim_eid,
                    float(intent.target_temp_c if intent.target_temp_c is not None else 5.0),
                    min_attr="min_temp",
                    max_attr="max_temp",
                    default_min=5.0,
                    default_max=15.0,
                )
                await hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": clim_eid, "temperature": round(setback, 1)},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_heating_setback",
                    decision_summary=intent.reason or f"Set heat pump setback to {setback:.1f}°C.",
                )

            if intent.intent == HeatPumpIntentType.RESUME_AUTO:
                def _entity_available(eid: str) -> bool:
                    st_obj = hass.states.get(eid)
                    return (
                        st_obj is not None
                        and str(st_obj.state).strip().lower() not in ("unknown", "unavailable", "")
                    )

                if flow_eid and intent.restore_flow_temp_c is not None and not _entity_available(flow_eid):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_target_unavailable",
                        decision_summary=f"Flow entity {flow_eid} unavailable; retaining baseline for retry.",
                    )
                if curve_eid and intent.restore_heating_curve is not None and not _entity_available(curve_eid):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_target_unavailable",
                        decision_summary=f"Heating curve entity {curve_eid} unavailable; retaining baseline for retry.",
                    )
                if (
                    clim_eid
                    and (intent.target_temp_c is not None or intent.restore_hvac_mode)
                    and not _entity_available(clim_eid)
                ):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_target_unavailable",
                        decision_summary=f"Climate entity {clim_eid} unavailable; retaining baseline for retry.",
                    )

                acted = False
                if flow_eid and intent.restore_flow_temp_c is not None:
                    domain = flow_eid.split(".", 1)[0]
                    if domain in ("number", "input_number"):
                        await self._async_set_number_entity(
                            hass, flow_eid, float(intent.restore_flow_temp_c), 15.0, 60.0
                        )
                        acted = True
                    elif domain == "climate":
                        written_f = _clamp_to_entity_bounds(
                            hass,
                            flow_eid,
                            float(intent.restore_flow_temp_c),
                            min_attr="min_temp",
                            max_attr="max_temp",
                            default_min=15.0,
                            default_max=60.0,
                        )
                        await hass.services.async_call(
                            "climate",
                            "set_temperature",
                            {"entity_id": flow_eid, "temperature": round(written_f, 1)},
                            blocking=True,
                        )
                        acted = True

                if curve_eid and intent.restore_heating_curve is not None:
                    await self._async_set_number_entity(
                        hass, curve_eid, float(intent.restore_heating_curve), 0.1, 1.5
                    )
                    acted = True

                if clim_eid:
                    clim_st = hass.states.get(clim_eid)
                    avail_modes = [
                        str(m).lower()
                        for m in ((clim_st.attributes.get("hvac_modes") or []) if clim_st else [])
                    ]
                    restore_mode = (
                        str(intent.restore_hvac_mode).strip().lower()
                        if intent.restore_hvac_mode
                        else None
                    )

                    # Always restore saved temperature (including when hvac_mode was 'off') before setting mode
                    if intent.target_temp_c is not None:
                        written = _clamp_to_entity_bounds(
                            hass,
                            clim_eid,
                            float(intent.target_temp_c),
                            min_attr="min_temp",
                            max_attr="max_temp",
                            default_min=5.0,
                            default_max=30.0,
                        )
                        await hass.services.async_call(
                            "climate",
                            "set_temperature",
                            {"entity_id": clim_eid, "temperature": round(written, 1)},
                            blocking=True,
                        )
                        acted = True

                    # Restore exact saved HVAC mode (including 'off'); never turn on a thermostat that was off
                    if restore_mode and (not avail_modes or restore_mode in avail_modes):
                        await hass.services.async_call(
                            "climate",
                            "set_hvac_mode",
                            {"entity_id": clim_eid, "hvac_mode": restore_mode},
                            blocking=True,
                        )
                        acted = True

                if not acted:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="no_restore_target",
                        decision_summary="No saved heat pump settings to restore.",
                    )
                if intent.verify_after_write and not self.verify_restored(hass, config, intent):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_verification_failed",
                        decision_summary="Heat pump restore readback did not match saved state; retaining baseline for retry.",
                    )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_settings_restored",
                    decision_summary=intent.reason
                    or "Restored saved heat pump mode and setpoint.",
                )

            if intent.intent == HeatPumpIntentType.SET_HEATING_CURVE:
                if not curve_eid:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="curve_not_configured",
                        decision_summary="No heating curve entity configured.",
                    )
                if intent.heating_curve is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_heating_curve",
                        decision_summary="Heating curve intent missing heating_curve.",
                    )
                written = await self._async_set_number_entity(
                    hass, curve_eid, float(intent.heating_curve), 0.1, 1.5
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_curve_set",
                    decision_summary=intent.reason or f"Set heating curve to {written:.2f}.",
                )

            if intent.intent == HeatPumpIntentType.SET_ROOM_MODULATION:
                return DispatchOutcome(
                    applied=False,
                    reason_code="unsupported_by_adapter",
                    decision_summary="Room modulation mode is not exposed by Generic HA Heat Pump adapter.",
                )

            if intent.intent == HeatPumpIntentType.BOOST_DHW:
                acted = False
                if wh_eid and intent.target_temp_c is not None:
                    setpoint = _clamp_to_entity_bounds(
                        hass,
                        wh_eid,
                        float(intent.target_temp_c),
                        min_attr="min_temp",
                        max_attr="max_temp",
                        default_min=35.0,
                        default_max=65.0,
                    )
                    await hass.services.async_call(
                        "water_heater",
                        "set_temperature",
                        {"entity_id": wh_eid, "temperature": round(setpoint, 1)},
                        blocking=True,
                    )
                    acted = True

                if boost_eid:
                    b_domain = boost_eid.split(".", 1)[0]
                    if b_domain == "button":
                        await hass.services.async_call(
                            "button", "press", {"entity_id": boost_eid}, blocking=True
                        )
                        acted = True
                    elif b_domain in ("switch", "input_boolean", "script"):
                        await hass.services.async_call(
                            b_domain, "turn_on", {"entity_id": boost_eid}, blocking=True
                        )
                        acted = True
                    elif b_domain == "select":
                        st = hass.states.get(boost_eid)
                        opts = list((st.attributes.get("options") or []) if st else [])
                        chosen = next(
                            (
                                o
                                for o in opts
                                if any(
                                    tok in str(o).lower()
                                    for tok in (
                                        "boost",
                                        "performance",
                                        "high_demand",
                                        "manual",
                                        "on",
                                    )
                                )
                            ),
                            None,
                        )
                        if chosen is not None:
                            await hass.services.async_call(
                                "select",
                                "select_option",
                                {"entity_id": boost_eid, "option": chosen},
                                blocking=True,
                            )
                            acted = True
                elif wh_eid:
                    wh_st = hass.states.get(wh_eid)
                    op_list = list(
                        (wh_st.attributes.get("operation_list") or []) if wh_st else []
                    )
                    chosen_op = next(
                        (
                            op
                            for op in op_list
                            if any(
                                tok in str(op).lower()
                                for tok in (
                                    "boost",
                                    "performance",
                                    "high_demand",
                                    "heat_pump",
                                    "on",
                                )
                            )
                        ),
                        None,
                    )
                    if chosen_op is not None:
                        await hass.services.async_call(
                            "water_heater",
                            "set_operation_mode",
                            {"entity_id": wh_eid, "operation_mode": chosen_op},
                            blocking=True,
                        )
                        acted = True

                if not acted:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="dhw_boost_not_configured",
                        decision_summary="No DHW boost or water heater entity configured.",
                    )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_dhw_boosted",
                    decision_summary=intent.reason
                    or "Triggered DHW boost via Home Assistant entity.",
                )

            if intent.intent == HeatPumpIntentType.CANCEL_DHW_BOOST:
                acted = False
                if boost_eid:
                    b_domain = boost_eid.split(".", 1)[0]
                    if b_domain in ("switch", "input_boolean"):
                        await hass.services.async_call(
                            b_domain, "turn_off", {"entity_id": boost_eid}, blocking=True
                        )
                        acted = True
                    elif b_domain == "select":
                        st = hass.states.get(boost_eid)
                        opts = list((st.attributes.get("options") or []) if st else [])
                        chosen = next(
                            (o for cand in ("auto", "eco", "normal", "off") for o in opts if str(o).lower() == cand),
                            None,
                        )
                        if chosen is not None:
                            await hass.services.async_call(
                                "select", "select_option", {"entity_id": boost_eid, "option": chosen}, blocking=True
                            )
                            acted = True
                elif wh_eid:
                    wh_st = hass.states.get(wh_eid)
                    op_list = list((wh_st.attributes.get("operation_list") or []) if wh_st else [])
                    chosen_op = next(
                        (op for cand in ("eco", "auto", "normal", "off") for op in op_list if str(op).lower() == cand),
                        None,
                    )
                    if chosen_op is not None:
                        await hass.services.async_call(
                            "water_heater",
                            "set_operation_mode",
                            {"entity_id": wh_eid, "operation_mode": chosen_op},
                            blocking=True,
                        )
                        acted = True
                return DispatchOutcome(
                    applied=acted,
                    reason_code="ha_dhw_boost_cancelled" if acted else "dhw_cancel_unsupported",
                    decision_summary=(
                        intent.reason or "Cancelled DHW boost via Home Assistant entity."
                        if acted
                        else "Configured DHW boost entity does not support remote cancel."
                    ),
                )

            if intent.intent == HeatPumpIntentType.SET_DHW_TEMP:
                if not wh_eid:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="water_heater_not_configured",
                        decision_summary="No water heater entity configured.",
                    )
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_dhw_temp",
                        decision_summary="DHW setpoint intent missing target_temp_c.",
                    )
                setpoint = _clamp_to_entity_bounds(
                    hass,
                    wh_eid,
                    float(intent.target_temp_c),
                    min_attr="min_temp",
                    max_attr="max_temp",
                    default_min=35.0,
                    default_max=65.0,
                )
                await hass.services.async_call(
                    "water_heater",
                    "set_temperature",
                    {"entity_id": wh_eid, "temperature": round(setpoint, 1)},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ha_dhw_temp_set",
                    decision_summary=intent.reason or f"Set DHW target to {setpoint:.0f}°C.",
                )

        except Exception as err:
            _LOGGER.warning("GridIQ Generic HA heat pump write failed (%s): %s", intent.intent, err)
            return DispatchOutcome(
                applied=False,
                reason_code="ha_heatpump_write_failed",
                decision_summary=f"Heat pump command failed: {err}",
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unsupported_intent",
            decision_summary=f"Unsupported heat pump intent: {intent.intent.value}",
        )


class MonitorHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Read-only adapter for autonomous heat pumps: forecasts demand & protects battery runway."""

    adapter_id = HEATPUMP_BACKEND_MONITOR
    display_name = "Autonomous / Monitor-Only (No Control — Forecast & Battery Reserve)"
    platforms = ()
    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=False,
        supports_room_temp_control=False,
        supports_heating_curve_write=False,
        supports_room_modulation_select=False,
        supports_dhw_boost=False,
        supports_dhw_setpoint_write=False,
        supports_cooling=False,
        supports_diverter_boost=False,
        supports_live_cop=False,
        is_advisory_only=True,
    )

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Advertise read-only telemetry flags while keeping all control writes disabled."""
        return HeatPumpCapabilities(
            supports_flow_temp_control=False,
            supports_room_temp_control=False,
            supports_heating_curve_write=False,
            supports_room_modulation_select=False,
            supports_dhw_boost=False,
            supports_dhw_setpoint_write=False,
            supports_cooling=is_cooling_configured(config, default=False),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=True,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return telemetry-only Config Flow field keys for Autonomous / Monitor-Only setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_WEATHER_ENTITY,
            CONF_INDOOR_TEMP,
            CONF_OUTDOOR_TEMP,
            CONF_HEAT_PUMP_POWER,
            CONF_HP_THERMAL_POWER,
            CONF_HP_FLOW_TEMP,
            CONF_HP_RETURN_TEMP,
            CONF_HP_FLOW_RATE,
            CONF_HP_COMPRESSOR_UTIL,
            CONF_HP_COMPRESSOR_SPEED,
            CONF_HP_FLOW_TARGET_BASELINE,
            CONF_DHW_CYLINDER_TEMP,
            CONF_HP_COP_HC,
            CONF_HP_COP_HWC,
            CONF_HP_DIAG_ENERGY_INTEGRAL,
            CONF_HP_DIAG_WATER_PRESSURE,
            CONF_HP_DIAG_COMPRESSOR_HOURS,
            CONF_HP_DIAG_COMPRESSOR_STARTS,
            CONF_HP_OPERATING_STATE,
            CONF_HP_COOLING_ENABLED,
            CONF_DIVERTER_POWER,
            CONF_DIVERTER_BOOST_ENTITY,
            CONF_DIVERTER_STATUS_ENTITY,
            CONF_ROOM_TEMP_SENSORS,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-detect read-only heat pump sensors (eBUSd + known HA platforms, never HP control entities) and standalone Eddi diverter."""
        from .vaillant_ebusd import discover_vaillant_ebusd_readonly

        suggestions: dict[str, Any] = dict(discover_vaillant_ebusd_readonly(hass))
        readonly_keys = {
            CONF_HEAT_PUMP_POWER,
            CONF_HP_THERMAL_POWER,
            CONF_HP_FLOW_TEMP,
            CONF_DHW_CYLINDER_TEMP,
            CONF_INDOOR_TEMP,
            CONF_OUTDOOR_TEMP,
        }
        for k, v in GenericHAHeatPumpAdapter().discover(hass).items():
            if k in readonly_keys and str(v).startswith(("sensor.", "binary_sensor.")):
                suggestions.setdefault(k, v)
        for k, v in discover_myenergi_diverter_entities(hass).items():
            suggestions.setdefault(k, v)
        return suggestions

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Refuse all heat pump writes in Monitor-Only mode while allowing standalone decoupled diverter control."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)
        return DispatchOutcome(
            applied=False,
            reason_code="advisory_only",
            decision_summary="Autonomous / Monitor-Only mode active — forecasting and battery quarantine running without heat pump writes.",
        )
