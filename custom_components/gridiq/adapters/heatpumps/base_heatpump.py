"""Shared helpers and telemetry normalization for GridIQ heat pump adapters."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_MINS,
    CONF_DIVERTER_BOOST_TARGET,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    DEFAULT_DIVERTER_BOOST_MINS,
    DEFAULT_DIVERTER_BOOST_TARGET,
    CONF_HEAT_PUMP_POWER,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_COMPRESSOR_SPEED,
    CONF_HP_COMPRESSOR_UTIL,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_COP_HC,
    CONF_HP_COP_HWC,
    CONF_HP_DIAG_COMPRESSOR_HOURS,
    CONF_HP_DIAG_COMPRESSOR_STARTS,
    CONF_HP_DIAG_ENERGY_INTEGRAL,
    CONF_HP_DIAG_WATER_PRESSURE,
    CONF_HP_FLOW_RATE,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_OPERATING_STATE,
    CONF_HP_RETURN_TEMP,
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


def discover_myenergi_diverter_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Discover standalone myenergi Eddi solar diverter entities (Power CT, Operating Mode Select, Text Status)."""
    suggestions: dict[str, Any] = {}
    ent_reg = er.async_get(hass)
    mode_select_eid: str | None = None
    fallback_boost_eid: str | None = None

    for entry in ent_reg.entities.values():
        if getattr(entry, "disabled", False):
            continue
        eid = str(entry.entity_id)
        low = eid.lower()
        platform = str(getattr(entry, "platform", "") or "").lower()
        if platform != "myenergi" and "eddi" not in low:
            continue
        if "eddi" not in low:
            continue

        if (
            CONF_DIVERTER_POWER not in suggestions
            and eid.startswith("sensor.")
            and "power" in low
            and "ct" in low
        ):
            suggestions[CONF_DIVERTER_POWER] = eid
        elif (
            CONF_DIVERTER_POWER not in suggestions
            and eid.startswith("sensor.")
            and "power" in low
        ):
            suggestions[CONF_DIVERTER_POWER] = eid
        elif eid.startswith("select.") and "operating_mode" in low:
            mode_select_eid = eid
        elif (
            fallback_boost_eid is None
            and eid.startswith(("button.", "switch.", "select."))
            and ("boost" in low or "operating_mode" in low)
        ):
            fallback_boost_eid = eid
        elif (
            CONF_DIVERTER_STATUS_ENTITY not in suggestions
            and eid.startswith("sensor.")
            and low.endswith("_status")
        ):
            suggestions[CONF_DIVERTER_STATUS_ENTITY] = eid

    if mode_select_eid:
        suggestions[CONF_DIVERTER_BOOST_ENTITY] = mode_select_eid
    elif fallback_boost_eid:
        suggestions[CONF_DIVERTER_BOOST_ENTITY] = fallback_boost_eid

    return suggestions


def has_diverter_configured(config: dict[str, Any]) -> bool:
    """Return True if a solar immersion diverter (e.g. Eddi) is mapped."""
    return bool(config.get(CONF_DIVERTER_BOOST_ENTITY) or resolve_effective_diverter_power_entity(config))


def has_live_cop_configured(config: dict[str, Any]) -> bool:
    """Return True when electrical power plus thermal power (or physics flow/ΔT sensors) are mapped."""
    has_elec = bool(config.get(CONF_HEAT_PUMP_POWER))
    has_therm = bool(config.get(CONF_HP_THERMAL_POWER))
    has_physics = bool(
        config.get(CONF_HP_FLOW_RATE)
        and config.get(CONF_HP_FLOW_TEMP)
        and config.get(CONF_HP_RETURN_TEMP)
    )
    return has_elec and (has_therm or has_physics)


def is_cooling_configured(config: dict[str, Any], default: bool = False) -> bool:
    """Return True if cooling support is explicitly enabled in config."""
    if CONF_HP_COOLING_ENABLED in config:
        return bool(config[CONF_HP_COOLING_ENABLED])
    return default


def _parse_operating_state_text(raw: str, elec_kw: float) -> HeatPumpOperatingMode | None:
    """Map brand-agnostic & Vaillant eBUSd operating state strings (hwc, water, hc, defrost, cool) to canonical mode."""
    low = str(raw or "").strip().lower()
    if not low or low in ("unknown", "unavailable", "none", ""):
        return None
    if any(tok in low for tok in ("defrost", "deicing", "de-icing")):
        return HeatPumpOperatingMode.DEFROST
    if low in ("hwc", "water", "dhw", "hot_water", "hot water", "domestic_hot_water", "tank", "cylinder", "legionella") or any(
        tok in low for tok in ("hot water", "hot_water", "hwc", "dhw", "legionella")
    ):
        return HeatPumpOperatingMode.DHW
    if low in ("cool", "cooling") or "cool" in low:
        return HeatPumpOperatingMode.COOLING if elec_kw >= 0.08 else HeatPumpOperatingMode.STANDBY
    if low in ("hc", "heat", "heating", "space_heating", "space heating"):
        return HeatPumpOperatingMode.HEATING if elec_kw >= 0.06 else HeatPumpOperatingMode.STANDBY
    if low in ("off", "standby", "idle", "stop", "stopped"):
        return HeatPumpOperatingMode.STANDBY if elec_kw < 0.12 else HeatPumpOperatingMode.HEATING
    return None


def _find_live_operating_state(hass: HomeAssistant, config: dict[str, Any]) -> str | None:
    """Read configured CONF_HP_OPERATING_STATE or zero-config read-only eBUSd pumpstate/hcmode fallback."""
    op_eid = str(config.get(CONF_HP_OPERATING_STATE) or "").strip()
    if op_eid:
        st = hass.states.get(op_eid)
        if st is not None and str(st.state).strip().lower() not in ("unknown", "unavailable", "none", ""):
            return str(st.state).strip()
    best_prio = 99
    best_val: str | None = None
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith("sensor.") or "ebusd" not in eid:
            continue
        raw = str(getattr(st, "state", "") or "").strip()
        if not raw or raw.lower() in ("unknown", "unavailable", "none"):
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if "status01pumpstate" in compact and 1 < best_prio:
            best_prio = 1
            best_val = raw
        elif "setmodehcmode" in compact and 2 < best_prio:
            best_prio = 2
            best_val = raw
    return best_val


def infer_operating_mode(
    hass: HomeAssistant, config: dict[str, Any], elec_kw: float
) -> tuple[HeatPumpOperatingMode, str]:
    """Infer canonical heat pump operating mode from operating-state sensor, water_heater, climate, and power."""
    op_raw = _find_live_operating_state(hass, config)
    if op_raw is not None:
        parsed = _parse_operating_state_text(op_raw, elec_kw)
        if parsed is not None:
            return parsed, op_raw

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
        return_c = read_entity_float(hass, config.get(CONF_HP_RETURN_TEMP))
        flow_rate_raw = read_entity_float(hass, config.get(CONF_HP_FLOW_RATE))
        flow_rate_l_h: float | None = None
        if flow_rate_raw is not None:
            fr_st = hass.states.get(str(config.get(CONF_HP_FLOW_RATE) or ""))
            fr_unit = str((fr_st.attributes.get("unit_of_measurement") if fr_st else "") or "").strip().lower()
            if fr_unit in ("l/min", "l/m", "lpm", "l min-1", "liters/min", "litres/min"):
                flow_rate_l_h = flow_rate_raw * 60.0
            else:
                flow_rate_l_h = flow_rate_raw
        comp_util = read_entity_float(hass, config.get(CONF_HP_COMPRESSOR_UTIL))
        comp_speed = read_entity_float(hass, config.get(CONF_HP_COMPRESSOR_SPEED))
        comp_speed_unit: str | None = None
        if comp_speed is not None:
            cs_st = hass.states.get(str(config.get(CONF_HP_COMPRESSOR_SPEED) or ""))
            raw_cs_u = str((cs_st.attributes.get("unit_of_measurement") if cs_st else "") or "").strip()
            comp_speed_unit = raw_cs_u or "rps"
        flow_target_c = read_entity_float(hass, config.get(CONF_HP_FLOW_TARGET_BASELINE))
        cop_hc = read_entity_float(hass, config.get(CONF_HP_COP_HC))
        cop_hwc = read_entity_float(hass, config.get(CONF_HP_COP_HWC))

        therm_eid = str(config.get(CONF_HP_THERMAL_POWER) or "").strip()
        therm_raw = read_entity_power_kw(hass, therm_eid or None)
        therm_compact = "".join(ch for ch in therm_eid.lower() if ch.isalnum())
        is_current_yield = "currentyieldpower" in therm_compact
        has_comp_sensor = comp_util is not None or comp_speed is not None
        compressor_running = (
            (comp_util is not None and comp_util > 0.0)
            or (comp_speed is not None and comp_speed > 0.0)
            or (not has_comp_sensor and (elec_kw >= 0.15 or (flow_rate_l_h is not None and flow_rate_l_h > 100.0)))
        )

        mode, raw_status = infer_operating_mode(hass, config, elec_kw)
        # Strict defrost detection: reversed ΔT outside legitimate cooling, or cold outdoor air misreported as cooling
        if (
            mode != HeatPumpOperatingMode.COOLING
            and mode != HeatPumpOperatingMode.DEFROST
            and flow_c is not None
            and return_c is not None
            and elec_kw >= 0.20
            and flow_c < (return_c - 0.5)
        ):
            mode = HeatPumpOperatingMode.DEFROST
            if "defrost" not in raw_status.lower():
                raw_status = f"{raw_status} (defrost)"
        elif (
            mode == HeatPumpOperatingMode.COOLING
            and outdoor_c is not None
            and outdoor_c < 12.0
        ):
            mode = HeatPumpOperatingMode.DEFROST
            if "defrost" not in raw_status.lower():
                raw_status = f"{raw_status} (defrost)"

        skipped_zero_yield = bool(
            is_current_yield
            and therm_raw is not None
            and abs(therm_raw) <= 0.001
            and (compressor_running or elec_kw >= 0.15 or (flow_rate_l_h is not None and flow_rate_l_h > 100.0))
        )

        therm_kw: float | None = None
        thermal_source: str | None = None
        if mode == HeatPumpOperatingMode.DEFROST:
            thermal_source = "defrost_excluded"
        elif therm_raw is not None and not skipped_zero_yield:
            therm_kw = max(0.0, therm_raw)
            thermal_source = "sensor"
        elif (
            mode == HeatPumpOperatingMode.COOLING
            and flow_rate_l_h is not None
            and flow_rate_l_h > 0.0
            and flow_c is not None
            and return_c is not None
            and return_c > flow_c
        ):
            therm_kw = max(0.0, (flow_rate_l_h * (return_c - flow_c) * 1.163) / 1000.0)
            thermal_source = "physics_flow_dt"
        elif (
            mode != HeatPumpOperatingMode.COOLING
            and flow_rate_l_h is not None
            and flow_rate_l_h > 0.0
            and flow_c is not None
            and return_c is not None
            and flow_c > return_c
        ):
            therm_kw = max(0.0, (flow_rate_l_h * (flow_c - return_c) * 1.163) / 1000.0)
            thermal_source = "physics_flow_dt"
        elif skipped_zero_yield:
            thermal_source = "current_yield_skipped_zero"

        live_cop: float | None = None
        cop_gate = (
            ((comp_util is not None and comp_util > 0.0) or (comp_speed is not None and comp_speed > 0.0))
            if has_comp_sensor
            else (elec_kw >= 0.15)
        )
        if (
            mode != HeatPumpOperatingMode.DEFROST
            and therm_kw is not None
            and therm_kw > 0.05
            and elec_kw >= 0.05
            and cop_gate
        ):
            ratio = therm_kw / elec_kw
            if 0.5 <= ratio <= 10.0:
                live_cop = round(ratio, 2)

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

        diagnostics: dict[str, Any] = {}
        ei = read_entity_float(hass, config.get(CONF_HP_DIAG_ENERGY_INTEGRAL))
        wp = read_entity_float(hass, config.get(CONF_HP_DIAG_WATER_PRESSURE))
        ch = read_entity_float(hass, config.get(CONF_HP_DIAG_COMPRESSOR_HOURS))
        cs = read_entity_float(hass, config.get(CONF_HP_DIAG_COMPRESSOR_STARTS))
        if ei is not None:
            diagnostics["energy_integral_deg_min"] = round(ei, 1)
        if wp is not None:
            diagnostics["water_pressure_bar"] = round(wp, 2)
        if ch is not None:
            diagnostics["compressor_hours"] = round(ch, 1)
        if cs is not None:
            diagnostics["compressor_starts"] = int(round(cs))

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
            return_temp_c=round(return_c, 1) if return_c is not None else None,
            flow_rate_l_h=round(flow_rate_l_h, 1) if flow_rate_l_h is not None else None,
            compressor_util_pct=round(comp_util, 1) if comp_util is not None else None,
            compressor_speed_rps=round(comp_speed, 2) if comp_speed is not None else None,
            compressor_speed_unit=comp_speed_unit,
            controller_flow_target_c=round(flow_target_c, 1) if flow_target_c is not None else None,
            thermal_output_source=thermal_source,
            seasonal_cop_hc=round(cop_hc, 2) if cop_hc is not None else None,
            seasonal_cop_hwc=round(cop_hwc, 2) if cop_hwc is not None else None,
            diagnostics=diagnostics,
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

    async def _async_cancel_diverter(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Cancel an active GridIQ-owned immersion / solar diverter boost cleanly."""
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
            if is_myenergi_eddi and hass.services.has_service("myenergi", "myenergi_eddi_boost"):
                boost_target = str(
                    intent.diverter_target
                    or config.get(CONF_DIVERTER_BOOST_TARGET)
                    or DEFAULT_DIVERTER_BOOST_TARGET
                ).strip()
                await hass.services.async_call(
                    "myenergi",
                    "myenergi_eddi_boost",
                    {"entity_id": eid, "target": boost_target, "time": 0},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="eddi_diverter_cancelled",
                    decision_summary=intent.reason or f"Cancelled myenergi Eddi boost ({boost_target}, 0 min) via {eid}.",
                    details={"target": boost_target, "time": 0, "entity_id": eid},
                )

            if domain in ("switch", "input_boolean"):
                await hass.services.async_call(
                    domain, "turn_off", {"entity_id": eid}, blocking=True
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="diverter_switch_off",
                    decision_summary=intent.reason or f"Turned off immersion switch {eid}.",
                )
            if domain == "select":
                st = hass.states.get(eid)
                opts = list((st.attributes.get("options") or []) if st else [])
                target_opt = next(
                    (
                        o
                        for cand in ("Normal", "Stopped", "Auto", "Off")
                        for o in opts
                        if str(o).lower() == cand.lower()
                    ),
                    None,
                )
                if target_opt is not None:
                    await hass.services.async_call(
                        "select",
                        "select_option",
                        {"entity_id": eid, "option": target_opt},
                        blocking=True,
                    )
                    return DispatchOutcome(
                        applied=True,
                        reason_code="diverter_select_cancelled",
                        decision_summary=intent.reason or f"Returned diverter {eid} to {target_opt}.",
                    )
            return DispatchOutcome(
                applied=False,
                reason_code="diverter_cancel_unsupported",
                decision_summary=f"Diverter entity {eid} does not support remote cancel.",
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ failed to cancel diverter %s: %s", eid, err)
            return DispatchOutcome(
                applied=False,
                reason_code="diverter_cancel_failed",
                decision_summary=f"Failed to cancel diverter boost: {err}",
            )
