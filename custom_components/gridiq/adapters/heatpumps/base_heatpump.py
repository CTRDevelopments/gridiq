"""Shared helpers and telemetry normalization for GridIQ heat pump adapters."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_MINS,
    CONF_DIVERTER_BOOST_TARGET,
    CONF_DIVERTER_POWER,
    DEFAULT_DIVERTER_BOOST_MINS,
    DEFAULT_DIVERTER_BOOST_TARGET,
    CONF_HEAT_PUMP_POWER,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_FLOW_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
)
from ..discovery import get_entity_platform
from ..base import (
    BaseHeatPumpAdapter,
    DispatchOutcome,
    HeatPumpIntent,
    HeatPumpOperatingMode,
    HeatPumpTelemetry,
)

_LOGGER = logging.getLogger(__name__)

_INVALID_STATES: frozenset[str] = frozenset({"", "unknown", "unavailable", "none"})


def read_entity_float(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Safely parse a numeric HA entity state, returning None if unavailable."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None:
        return None
    raw = str(st.state).strip().lower()
    if raw in _INVALID_STATES:
        return None
    try:
        cleaned = str(st.state).replace("°C", "").replace("°F", "").replace("°", "").strip()
        return float(cleaned)
    except (ValueError, TypeError):
        return None


def read_entity_power_kw(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Read a power sensor and normalize W or kW into kW."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None:
        return None
    val = read_entity_float(hass, entity_id)
    if val is None:
        return None
    unit = str(st.attributes.get("unit_of_measurement") or "").strip().lower()
    if unit == "kw":
        return val
    if unit == "w":
        return val / 1000.0
    return val / 1000.0 if abs(val) > 50.0 else val


def resolve_effective_diverter_power_entity(config: dict[str, Any]) -> str | None:
    """Return CONF_DIVERTER_POWER or auto-inherit a matching PhaseAssist Smart Load power sensor."""
    direct = str(config.get(CONF_DIVERTER_POWER) or "").strip()
    if direct:
        return direct
    boost_eid = str(config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
    if not boost_eid:
        return None
    from ...const import (
        CONF_SMART_LOAD1_POWER_ENTITY,
        CONF_SMART_LOAD1_SWITCH,
        CONF_SMART_LOAD2_POWER_ENTITY,
        CONF_SMART_LOAD2_SWITCH,
        CONF_SMART_LOAD3_POWER_ENTITY,
        CONF_SMART_LOAD3_SWITCH,
    )
    for k_sw, k_pwr in (
        (CONF_SMART_LOAD1_SWITCH, CONF_SMART_LOAD1_POWER_ENTITY),
        (CONF_SMART_LOAD2_SWITCH, CONF_SMART_LOAD2_POWER_ENTITY),
        (CONF_SMART_LOAD3_SWITCH, CONF_SMART_LOAD3_POWER_ENTITY),
    ):
        if str(config.get(k_sw) or "").strip() == boost_eid:
            pwr = str(config.get(k_pwr) or "").strip()
            if pwr:
                return pwr
    return None


def has_diverter_configured(config: dict[str, Any]) -> bool:
    """Return True if a solar immersion diverter (e.g. Eddi) is mapped."""
    return bool(config.get(CONF_DIVERTER_BOOST_ENTITY) or resolve_effective_diverter_power_entity(config))


def has_live_cop_configured(config: dict[str, Any]) -> bool:
    """Return True when both electrical and thermal output power sensors are mapped."""
    return bool(config.get(CONF_HEAT_PUMP_POWER) and config.get(CONF_HP_THERMAL_POWER))


def is_cooling_configured(config: dict[str, Any], default: bool = False) -> bool:
    """Return True if cooling support is explicitly enabled in config."""
    if CONF_HP_COOLING_ENABLED in config:
        return bool(config[CONF_HP_COOLING_ENABLED])
    return default


def infer_operating_mode(
    hass: HomeAssistant, config: dict[str, Any], elec_kw: float
) -> tuple[HeatPumpOperatingMode, str]:
    """Infer canonical heat pump operating mode from climate/water_heater state and power."""
    wh_eid = config.get(CONF_HP_WATER_HEATER_ENTITY)
    if wh_eid:
        wh_st = hass.states.get(str(wh_eid))
        if wh_st is not None:
            wh_state = str(wh_st.state).strip().lower()
            wh_action = str(wh_st.attributes.get("operation_mode") or "").strip().lower()
            if wh_state in ("performance", "high_demand", "heat_pump", "boost") and elec_kw >= 0.35:
                return HeatPumpOperatingMode.DHW, wh_st.state
            if "boost" in wh_action and elec_kw >= 0.35:
                return HeatPumpOperatingMode.DHW, wh_action

    clim_eid = config.get(CONF_HP_CLIMATE_ENTITY)
    if clim_eid:
        clim_st = hass.states.get(str(clim_eid))
        if clim_st is not None:
            raw_state = str(clim_st.state).strip().lower()
            hvac_action = str(clim_st.attributes.get("hvac_action") or "").strip().lower()
            if "defrost" in hvac_action or "defrost" in raw_state:
                return HeatPumpOperatingMode.DEFROST, hvac_action or clim_st.state
            if hvac_action in ("heating", "preheating"):
                return HeatPumpOperatingMode.HEATING, hvac_action
            if hvac_action == "cooling":
                return HeatPumpOperatingMode.COOLING, hvac_action
            if hvac_action in ("idle", "off"):
                return (
                    HeatPumpOperatingMode.HEATING if elec_kw >= 0.25 else HeatPumpOperatingMode.STANDBY,
                    hvac_action,
                )
            if raw_state == "off":
                return HeatPumpOperatingMode.OFF, clim_st.state
            if raw_state == "cool" and elec_kw >= 0.15:
                return HeatPumpOperatingMode.COOLING, clim_st.state

    if elec_kw >= 0.12:
        return HeatPumpOperatingMode.HEATING, "running"
    return HeatPumpOperatingMode.STANDBY, "standby"


class SharedHeatPumpAdapterBase(BaseHeatPumpAdapter):
    """Provides common telemetry reading and diverter boost execution for heat pump adapters."""

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> HeatPumpTelemetry:
        """Read normalized live electrical, thermal, COP, and temperature telemetry."""
        elec_raw = read_entity_power_kw(hass, config.get(CONF_HEAT_PUMP_POWER))
        elec_kw = max(0.0, elec_raw) if elec_raw is not None else 0.0

        therm_raw = read_entity_power_kw(hass, config.get(CONF_HP_THERMAL_POWER))
        therm_kw = max(0.0, therm_raw) if therm_raw is not None else None

        live_cop: float | None = None
        if therm_kw is not None and elec_kw >= 0.15 and therm_kw > 0.05:
            ratio = therm_kw / elec_kw
            if 0.5 <= ratio <= 10.0:
                live_cop = round(ratio, 2)

        indoor_c = read_entity_float(hass, config.get(CONF_INDOOR_TEMP))
        if indoor_c is None and config.get(CONF_HP_CLIMATE_ENTITY):
            clim_st = hass.states.get(str(config[CONF_HP_CLIMATE_ENTITY]))
            if clim_st is not None:
                cur = clim_st.attributes.get("current_temperature")
                if cur is not None:
                    try:
                        indoor_c = float(cur)
                    except (ValueError, TypeError):
                        pass

        outdoor_c = read_entity_float(hass, config.get(CONF_OUTDOOR_TEMP))
        flow_c = read_entity_float(hass, config.get(CONF_HP_FLOW_TEMP))

        dhw_c = read_entity_float(hass, config.get(CONF_DHW_CYLINDER_TEMP))
        if dhw_c is None and config.get(CONF_HP_WATER_HEATER_ENTITY):
            wh_st = hass.states.get(str(config[CONF_HP_WATER_HEATER_ENTITY]))
            if wh_st is not None:
                cur = wh_st.attributes.get("current_temperature")
                if cur is not None:
                    try:
                        dhw_c = float(cur)
                    except (ValueError, TypeError):
                        pass

        mode, raw_status = infer_operating_mode(hass, config, elec_kw)

        return HeatPumpTelemetry(
            elec_power_kw=round(elec_kw, 3),
            thermal_output_kw=round(therm_kw, 3) if therm_kw is not None else None,
            live_cop=live_cop,
            indoor_temp_c=round(indoor_c, 2) if indoor_c is not None else None,
            outdoor_temp_c=round(outdoor_c, 2) if outdoor_c is not None else None,
            flow_temp_c=round(flow_c, 1) if flow_c is not None else None,
            dhw_temp_c=round(dhw_c, 1) if dhw_c is not None else None,
            operating_mode=mode,
            raw_status=raw_status,
        )

    async def _async_boost_diverter(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Trigger a mapped immersion/solar diverter boost entity (e.g. Eddi)."""
        eid = str(config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
        if not eid:
            return DispatchOutcome(
                applied=False,
                reason_code="diverter_not_configured",
                decision_summary="No solar diverter boost entity configured.",
            )

        domain = eid.split(".", 1)[0] if "." in eid else ""
        is_myenergi_eddi = (
            "eddi" in eid.lower()
            or get_entity_platform(hass, eid) == "myenergi"
        )
        try:
            # Native CJNE/ha-myenergi Eddi boost service (`myenergi.myenergi_eddi_boost`)
            if is_myenergi_eddi and hass.services.has_service("myenergi", "myenergi_eddi_boost"):
                boost_target = str(
                    intent.diverter_target
                    or config.get(CONF_DIVERTER_BOOST_TARGET)
                    or DEFAULT_DIVERTER_BOOST_TARGET
                ).strip()
                boost_mins = max(
                    1,
                    min(
                        240,
                        int(
                            round(
                                float(
                                    intent.duration_mins
                                    if intent.duration_mins is not None
                                    else config.get(
                                        CONF_DIVERTER_BOOST_MINS,
                                        DEFAULT_DIVERTER_BOOST_MINS,
                                    )
                                )
                            )
                        ),
                    ),
                )
                await hass.services.async_call(
                    "myenergi",
                    "myenergi_eddi_boost",
                    {
                        "entity_id": eid,
                        "target": boost_target,
                        "time": boost_mins,
                    },
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="eddi_diverter_boosted",
                    decision_summary=(
                        intent.reason
                        or f"Triggered myenergi Eddi boost ({boost_target}, {boost_mins} min) via {eid}."
                    ),
                    details={"target": boost_target, "time": boost_mins, "entity_id": eid},
                )

            if domain == "button":
                await hass.services.async_call(
                    "button", "press", {"entity_id": eid}, blocking=True
                )
            elif domain in ("switch", "input_boolean"):
                await hass.services.async_call(
                    domain, "turn_on", {"entity_id": eid}, blocking=True
                )
            elif domain == "script":
                await hass.services.async_call(
                    "script", "turn_on", {"entity_id": eid}, blocking=True
                )
            elif domain == "select":
                st = hass.states.get(eid)
                opts = list((st.attributes.get("options") or []) if st else [])
                target_opt = None
                for cand in ("Boost", "Manual", "On", "Stopped"):
                    match = next((o for o in opts if str(o).lower() == cand.lower()), None)
                    if match and cand != "Stopped":
                        target_opt = match
                        break
                if target_opt is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="diverter_option_unknown",
                        decision_summary=f"Could not find a Boost option on {eid}.",
                    )
                await hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": eid, "option": target_opt},
                    blocking=True,
                )
            else:
                return DispatchOutcome(
                    applied=False,
                    reason_code="unsupported_diverter_domain",
                    decision_summary=f"Unsupported diverter boost entity domain: {eid}",
                )
        except Exception as err:
            _LOGGER.warning("GridIQ failed to boost diverter %s: %s", eid, err)
            return DispatchOutcome(
                applied=False,
                reason_code="diverter_write_failed",
                decision_summary=f"Failed to boost diverter ({err})",
            )

        return DispatchOutcome(
            applied=True,
            reason_code="diverter_boosted",
            decision_summary=intent.reason or f"Triggered diverter boost via {eid}.",
        )
