"""Vaillant eBUSd / MQTT heat pump control adapter for GridIQ."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_EBUSD_OPERATING_MODE_ENTITY,
    CONF_EBUSD_PREFIX,
    CONF_EBUSD_ROOM_SETPOINT_ENTITY,
    CONF_DIVERTER_POWER,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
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
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_FLOW_TARGET_BASELINE,
    CONF_HP_FLOW_TEMP,
    CONF_HP_OPERATING_STATE,
    CONF_HP_HEATING_CURVE_ENTITY,
    CONF_HP_RETURN_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_ROOM_TEMP_SENSORS,
    CONF_WEATHER_ENTITY,
    HEATPUMP_BACKEND_VAILLANT_EBUSD,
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

_INVALID_STATES: frozenset[str] = frozenset({"", "unknown", "unavailable", "none"})


def _read_available_str(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return stripped entity state if available and valid, else None."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None:
        return None
    raw = str(st.state).strip()
    if raw.lower() in _INVALID_STATES:
        return None
    return raw




_READONLY_DOMAINS: frozenset[str] = frozenset({"sensor", "binary_sensor"})

_VAILLANT_EBUSD_READONLY_RULES: tuple[
    tuple[str, tuple[tuple[int, re.Pattern[str]], ...], re.Pattern[str] | None], ...
] = (
    (CONF_HEAT_PUMP_POWER, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*rundataelectricpowerconsumption")), (2, re.compile(r"^ebusd_(?:hmux0|hmu)_.*currentconsumedpower"))), None),
    (CONF_HP_THERMAL_POWER, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*rundatathermalpower")), (2, re.compile(r"^ebusd_(?:hmux0|hmu)_.*currentyieldpower"))), None),
    (CONF_HP_FLOW_TEMP, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*rundataflowtemp")), (2, re.compile(r"^ebusd_(?:basv|700|ctlv2)_.*hc1flowtemp"))), re.compile(r"desired|target|setpoint")),
    (CONF_HP_RETURN_TEMP, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*rundatareturntemp")),), re.compile(r"desired|target|setpoint")),
    (CONF_HP_FLOW_RATE, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*buildingcircuitflow")),), None),
    (CONF_HP_COMPRESSOR_UTIL, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*currentcompressorutil")),), None),
    (CONF_HP_COMPRESSOR_SPEED, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*rundatacompressorspeed")),), None),
    (CONF_OUTDOOR_TEMP, ((1, re.compile(r"^ebusd_(?:basv|700|ctlv2)_.*displayedoutsidetemp")), (2, re.compile(r"^ebusd_(?:hmux0|hmu)_.*airintaketemp"))), None),
    (CONF_INDOOR_TEMP, ((1, re.compile(r"^ebusd_(?:basv|700|ctlv2)_.*z1roomtemp")),), re.compile(r"desired|target|setpoint")),
    (CONF_HP_FLOW_TARGET_BASELINE, ((1, re.compile(r"^ebusd_(?:basv|700|ctlv2)_.*hc1actualflowtempdesired")),), None),
    (CONF_DHW_CYLINDER_TEMP, ((1, re.compile(r"^ebusd_(?:basv|700|ctlv2)_.*hwcstoragetemp")),), None),
    (CONF_HP_COP_HC, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*cophc")),), None),
    (CONF_HP_COP_HWC, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*cophwc")),), None),
    (CONF_HP_DIAG_ENERGY_INTEGRAL, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*energyintegral")),), None),
    (CONF_HP_DIAG_WATER_PRESSURE, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*(?:flowpressure|waterpressure)")),), None),
    (CONF_HP_DIAG_COMPRESSOR_HOURS, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*compressorhours")),), None),
    (CONF_HP_DIAG_COMPRESSOR_STARTS, ((1, re.compile(r"^ebusd_[a-z0-9]+_.*compressorstarts")),), None),
    (CONF_HP_OPERATING_STATE, ((1, re.compile(r"^ebusd_(?:hmux0|hmu)_.*status01pumpstate")), (2, re.compile(r"^ebusd_(?:hmux0|hmu)_.*setmodehcmode")), (3, re.compile(r"^ebusd_(?:hmux0|hmu)_.*statuscode"))), None),
)

_CORE_VAILLANT_READONLY_KEYS: frozenset[str] = frozenset({
    CONF_HEAT_PUMP_POWER, CONF_HP_THERMAL_POWER, CONF_HP_FLOW_TEMP, CONF_HP_RETURN_TEMP,
    CONF_HP_FLOW_RATE, CONF_HP_COMPRESSOR_UTIL, CONF_HP_COMPRESSOR_SPEED,
    CONF_OUTDOOR_TEMP, CONF_INDOOR_TEMP, CONF_HP_FLOW_TARGET_BASELINE, CONF_DHW_CYLINDER_TEMP,
})


def normalize_ebusd_entity_suffix(entity_id: str) -> str | None:
    """Normalize a read-only Vaillant eBUSd entity ID (sensor.* / binary_sensor.* only)."""
    if not entity_id or "." not in entity_id:
        return None
    domain, obj_id = entity_id.strip().lower().split(".", 1)
    if domain not in _READONLY_DOMAINS:
        return None
    idx = obj_id.find("ebusd_")
    if idx < 0:
        return None
    trimmed = obj_id[idx:]
    while trimmed.endswith("_value"):
        trimmed = trimmed[:-6]
    m = re.match(r"^(ebusd_[a-z0-9]+)_(.*)$", trimmed)
    if not m:
        return None
    prefix, tail = m.group(1), m.group(2)
    tail_compact = re.sub(r"[^a-z0-9]+", "", tail)
    if not tail_compact:
        return None
    return f"{prefix}_{tail_compact}"


def _is_entity_live(hass: HomeAssistant, entity_id: str) -> bool:
    return _read_available_str(hass, entity_id) is not None


def _collect_readonly_ebusd_candidates(hass: HomeAssistant) -> list[tuple[str, str]]:
    seen: set[str] = set()
    disabled: set[str] = set()
    candidates: list[tuple[str, str]] = []
    try:
        ent_reg = er.async_get(hass)
        for entry in ent_reg.entities.values():
            eid = str(entry.entity_id)
            if getattr(entry, "disabled", False):
                disabled.add(eid)
                continue
            norm = normalize_ebusd_entity_suffix(eid)
            if norm and eid not in seen:
                seen.add(eid)
                candidates.append((eid, norm))
    except Exception:
        pass
    try:
        for st in hass.states.async_all():
            eid = str(st.entity_id)
            if eid in seen or eid in disabled:
                continue
            norm = normalize_ebusd_entity_suffix(eid)
            if norm:
                seen.add(eid)
                candidates.append((eid, norm))
    except Exception:
        pass
    return candidates


def discover_vaillant_ebusd_readonly(hass: HomeAssistant) -> dict[str, Any]:
    """Read-only Vaillant eBUSd MQTT sensor auto-detector (v0.8.0-beta.55)."""
    candidates = _collect_readonly_ebusd_candidates(hass)
    if not candidates:
        return {}
    suggestions: dict[str, Any] = {}
    for conf_key, patterns, exclude_re in _VAILLANT_EBUSD_READONLY_RULES:
        ranked: list[tuple[int, int, str]] = []
        for eid, norm in candidates:
            if exclude_re is not None and exclude_re.search(norm):
                continue
            best_prio: int | None = None
            for prio, pat in patterns:
                if pat.search(norm):
                    best_prio = prio
                    break
            if best_prio is None:
                continue
            is_live = _is_entity_live(hass, eid)
            if conf_key == CONF_HP_THERMAL_POWER and best_prio == 2 and is_live:
                cur_val = read_entity_float(hass, eid)
                if cur_val is not None and abs(cur_val) <= 0.001:
                    continue
            ranked.append((0 if is_live else 1, best_prio, eid))
        if ranked:
            ranked.sort(key=lambda item: (item[0], item[1], item[2]))
            suggestions[conf_key] = ranked[0][2]
    return suggestions


def has_vaillant_ebusd_readonly_sensors(hass: HomeAssistant) -> bool:
    found = discover_vaillant_ebusd_readonly(hass)
    return any(k in found for k in _CORE_VAILLANT_READONLY_KEYS)


class VaillantEBUSDHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Control adapter for Vaillant heat pumps connected via eBUSd over MQTT."""

    adapter_id = HEATPUMP_BACKEND_VAILLANT_EBUSD
    display_name = "Vaillant Direct Local (eBUSd / MQTT)"
    platforms = ("mqtt",)
    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=True,
        supports_room_temp_control=True,
        supports_heating_curve_write=True,
        supports_room_modulation_select=True,
        supports_dhw_boost=True,
        supports_dhw_setpoint_write=True,
        supports_cooling=True,
        supports_diverter_boost=False,
        supports_live_cop=False,
        is_advisory_only=False,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True only if MQTT publish is available and eBUSd entities exist."""
        if not hass.services.has_service("mqtt", "publish"):
            return False
        ent_reg = er.async_get(hass)
        return any(
            not entry.disabled
            and (
                "ebusd" in entry.entity_id.lower()
                or "vr720" in entry.entity_id.lower()
                or "sensocomfort" in entry.entity_id.lower()
            )
            for entry in ent_reg.entities.values()
        )

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Refine static Vaillant eBUSd capabilities with optional mapped sensors."""
        return HeatPumpCapabilities(
            supports_flow_temp_control=True,
            supports_room_temp_control=True,
            supports_heating_curve_write=True,
            supports_room_modulation_select=True,
            supports_dhw_boost=True,
            supports_dhw_setpoint_write=True,
            supports_cooling=is_cooling_configured(config, default=True),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=False,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow field keys for Vaillant eBUSd setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_EBUSD_PREFIX,
            CONF_EBUSD_OPERATING_MODE_ENTITY,
            CONF_EBUSD_ROOM_SETPOINT_ENTITY,
            CONF_HP_FLOW_SETPOINT_ENTITY,
            CONF_HP_HEATING_CURVE_ENTITY,
            CONF_WEATHER_ENTITY,
            CONF_INDOOR_TEMP,
            CONF_OUTDOOR_TEMP,
            CONF_HEAT_PUMP_POWER,
            CONF_HP_THERMAL_POWER,
            CONF_HP_FLOW_TEMP,
            CONF_DHW_CYLINDER_TEMP,
            CONF_HP_COOLING_ENABLED,
            CONF_DIVERTER_POWER,
            CONF_DIVERTER_BOOST_ENTITY,
            CONF_ROOM_TEMP_SENSORS,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Discover all ranked eBUSd heat pump telemetry, writable control entities, and optional Eddi diverter."""
        suggestions: dict[str, Any] = dict(discover_vaillant_ebusd_readonly(hass))
        ent_reg = er.async_get(hass)

        for entry in ent_reg.entities.values():
            if entry.disabled:
                continue
            eid = entry.entity_id
            low = eid.lower()
            platform = (entry.platform or "").lower()

            if "ebusd" in low or platform == "mqtt":
                if (
                    CONF_EBUSD_OPERATING_MODE_ENTITY not in suggestions
                    and "ebusd" in low
                    and eid.startswith(("select.", "sensor."))
                    and any(
                        tok in low
                        for tok in ("z1opmode", "hc1manualopmode", "hc1opmode", "setmodeoverride")
                    )
                ):
                    suggestions[CONF_EBUSD_OPERATING_MODE_ENTITY] = eid
                elif (
                    CONF_EBUSD_ROOM_SETPOINT_ENTITY not in suggestions
                    and "ebusd" in low
                    and eid.startswith(("number.", "input_number.", "sensor."))
                    and any(tok in low for tok in ("z1daytemp", "hc1daytemp", "hc1roomtempdesired", "z1roomtempdesired"))
                ):
                    suggestions[CONF_EBUSD_ROOM_SETPOINT_ENTITY] = eid
                elif (
                    CONF_HP_FLOW_SETPOINT_ENTITY not in suggestions
                    and "ebusd" in low
                    and eid.startswith(("number.", "input_number.", "sensor."))
                    and any(tok in low for tok in ("flowtempdesired", "hc1flowtempdesired"))
                ):
                    suggestions[CONF_HP_FLOW_SETPOINT_ENTITY] = eid
                elif (
                    CONF_HP_HEATING_CURVE_ENTITY not in suggestions
                    and "ebusd" in low
                    and eid.startswith(("number.", "input_number.", "sensor."))
                    and any(tok in low for tok in ("hc1heatcurve", "heatcurve"))
                ):
                    suggestions[CONF_HP_HEATING_CURVE_ENTITY] = eid
            if eid.startswith("sensor.") and ("ebusd" in low or platform == "mqtt"):
                if (
                    CONF_DHW_CYLINDER_TEMP not in suggestions
                    and "ebusd" in low
                    and any(tok in low for tok in ("hwcstoragetemp", "hwctemp", "dhw_temp"))
                ):
                    suggestions[CONF_DHW_CYLINDER_TEMP] = eid
                elif (
                    CONF_HP_FLOW_TEMP not in suggestions
                    and "ebusd" in low
                    and any(tok in low for tok in ("flowtemp", "hc1actualflowtemp"))
                    and "desired" not in low
                ):
                    suggestions[CONF_HP_FLOW_TEMP] = eid
                elif (
                    CONF_OUTDOOR_TEMP not in suggestions
                    and "ebusd" in low
                    and any(tok in low for tok in ("outsidetemp", "outdoortemp", "displayedoutsidetemp"))
                ):
                    suggestions[CONF_OUTDOOR_TEMP] = eid
                elif (
                    CONF_HP_THERMAL_POWER not in suggestions
                    and "ebusd" in low
                    and any(tok in low for tok in ("currentyieldpower", "heatoutput", "thermal_power"))
                ):
                    suggestions[CONF_HP_THERMAL_POWER] = eid

        for k, v in discover_myenergi_diverter_entities(hass).items():
            suggestions.setdefault(k, v)

        return suggestions

    def _find_readback_entity(
        self, hass: HomeAssistant, config: dict[str, Any], conf_key: str, tokens: tuple[str, ...]
    ) -> str | None:
        mapped = str(config.get(conf_key) or "").strip()
        if mapped:
            return mapped
        for st in hass.states.async_all():
            low = st.entity_id.lower()
            if "ebusd" in low and any(tok in low for tok in tokens):
                return st.entity_id
        return None

    def _resolve_space_mode_register(
        self, hass: HomeAssistant, config: dict[str, Any], circuit: str
    ) -> tuple[str, str | None]:
        """Return (ebusd_register_name, readback_entity_id) for space-heating operating mode.

        Supports both sensoCOMFORT (`z1OpMode` on `basv`/`ctlv2`/`720`) and VRC 700 (`Hc1ManualOPMode`/`Hc1OpMode`).
        Never touches Hot Water (`Hwc*`) registers.
        """
        mode_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_OPERATING_MODE_ENTITY, ("z1opmode", "hc1manualopmode", "hc1opmode")
        )
        low = (mode_eid or "").lower()
        if "z1opmode" in low:
            return "z1OpMode", mode_eid
        if "hc1opmode" in low and "manual" not in low:
            return "Hc1OpMode", mode_eid
        if "hc1manualopmode" in low:
            return "Hc1ManualOPMode", mode_eid
        if circuit.startswith(("basv", "ctlv")):
            return "z1OpMode", mode_eid
        return "Hc1ManualOPMode", mode_eid

    def _resolve_space_room_register(
        self, hass: HomeAssistant, config: dict[str, Any], circuit: str
    ) -> tuple[str, str | None]:
        """Return (ebusd_register_name, readback_entity_id) for space-heating room setpoint."""
        room_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_ROOM_SETPOINT_ENTITY, ("z1daytemp", "hc1daytemp", "hc1roomtempdesired", "z1roomtempdesired")
        )
        low = (room_eid or "").lower()
        if "z1daytemp" in low:
            return "z1DayTemp", room_eid
        if "hc1daytemp" in low:
            return "Hc1DayTemp", room_eid
        if circuit.startswith(("basv", "ctlv")):
            return "z1DayTemp", room_eid
        return "Hc1DayTemp", room_eid

    def read_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> dict[str, Any]:
        """Read live eBUSd operating mode, room setpoint, flow setpoint, and curve without guessing."""
        mode_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_OPERATING_MODE_ENTITY, ("z1opmode", "hc1manualopmode", "hc1opmode")
        )
        room_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_ROOM_SETPOINT_ENTITY, ("z1daytemp", "hc1daytemp", "hc1roomtempdesired", "z1roomtempdesired")
        )
        flow_eid = self._find_readback_entity(
            hass, config, CONF_HP_FLOW_SETPOINT_ENTITY, ("flowtempdesired", "hc1flowtempdesired")
        )
        curve_eid = self._find_readback_entity(
            hass, config, CONF_HP_HEATING_CURVE_ENTITY, ("hc1heatcurve", "heatcurve")
        )
        mode_val = _read_available_str(hass, mode_eid)
        room_val = read_entity_float(hass, room_eid)
        flow_val = read_entity_float(hass, flow_eid)
        curve_val = read_entity_float(hass, curve_eid)
        return {
            "original_hvac_mode": mode_val,
            "original_target_temp": round(room_val, 1) if room_val is not None else None,
            "original_flow_setpoint": round(flow_val, 1) if flow_val is not None else None,
            "original_heating_curve": round(curve_val, 2) if curve_val is not None else None,
        }

    def restore_service_available(self, hass: HomeAssistant) -> bool:
        """Return True when MQTT publish is registered for eBUSd handback."""
        return hass.services.has_service("mqtt", "publish")

    def _restore_targets_available(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Return True if MQTT publish and every relevant eBUSd readback entity are available."""
        if not hass.services.has_service("mqtt", "publish"):
            return False
        mode_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_OPERATING_MODE_ENTITY, ("z1opmode", "hc1manualopmode", "hc1opmode")
        )
        if intent.restore_hvac_mode and mode_eid and _read_available_str(hass, mode_eid) is None:
            return False
        room_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_ROOM_SETPOINT_ENTITY, ("z1daytemp", "hc1daytemp", "hc1roomtempdesired", "z1roomtempdesired")
        )
        if intent.target_temp_c is not None and room_eid and read_entity_float(hass, room_eid) is None:
            return False
        flow_eid = self._find_readback_entity(
            hass, config, CONF_HP_FLOW_SETPOINT_ENTITY, ("flowtempdesired", "hc1flowtempdesired")
        )
        if intent.restore_flow_temp_c is not None and flow_eid and read_entity_float(hass, flow_eid) is None:
            return False
        curve_eid = self._find_readback_entity(
            hass, config, CONF_HP_HEATING_CURVE_ENTITY, ("hc1heatcurve", "heatcurve")
        )
        if intent.restore_heating_curve is not None and curve_eid and read_entity_float(hass, curve_eid) is None:
            return False
        return True

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Verify that mapped/discovered eBUSd readback entities reflect the restored values."""
        if not self._restore_targets_available(hass, config, intent):
            return False
        mode_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_OPERATING_MODE_ENTITY, ("z1opmode", "hc1manualopmode", "hc1opmode")
        )
        if intent.restore_hvac_mode and mode_eid:
            cur_mode = _read_available_str(hass, mode_eid)
            if cur_mode is None or cur_mode.lower() != str(intent.restore_hvac_mode).strip().lower():
                return False
        room_eid = self._find_readback_entity(
            hass, config, CONF_EBUSD_ROOM_SETPOINT_ENTITY, ("z1daytemp", "hc1daytemp", "hc1roomtempdesired", "z1roomtempdesired")
        )
        if intent.target_temp_c is not None and room_eid:
            cur_room = read_entity_float(hass, room_eid)
            if cur_room is None or abs(cur_room - float(intent.target_temp_c)) > 0.15:
                return False
        flow_eid = self._find_readback_entity(
            hass, config, CONF_HP_FLOW_SETPOINT_ENTITY, ("flowtempdesired", "hc1flowtempdesired")
        )
        if intent.restore_flow_temp_c is not None and flow_eid:
            cur_flow = read_entity_float(hass, flow_eid)
            if cur_flow is None or abs(cur_flow - float(intent.restore_flow_temp_c)) > 0.15:
                return False
        curve_eid = self._find_readback_entity(
            hass, config, CONF_HP_HEATING_CURVE_ENTITY, ("hc1heatcurve", "heatcurve")
        )
        if intent.restore_heating_curve is not None and curve_eid:
            cur_curve = read_entity_float(hass, curve_eid)
            if cur_curve is None or abs(cur_curve - float(intent.restore_heating_curve)) > 0.02:
                return False
        return True

    async def _async_mqtt_publish(
        self, hass: HomeAssistant, topic: str, payload: str
    ) -> None:
        """Publish an eBUSd MQTT command payload."""
        await hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": topic, "payload": payload},
            blocking=True,
        )

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Translate abstract HeatPumpIntent commands into Vaillant eBUSd MQTT writes."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)

        if not hass.services.has_service("mqtt", "publish"):
            return DispatchOutcome(
                applied=False,
                reason_code="mqtt_unavailable",
                decision_summary="MQTT publish service is unavailable for Vaillant eBUSd.",
            )

        prefix = str(config.get(CONF_EBUSD_PREFIX, "ebusd")).strip("/") or "ebusd"
        from ...engines.dhw_engine import _detect_ebusd_controller_circuit

        circuit = _detect_ebusd_controller_circuit(hass) or "720"

        try:
            if intent.intent == HeatPumpIntentType.SET_FLOW_TEMP:
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_target_temp",
                        decision_summary="Flow temperature intent missing target_temp_c.",
                    )
                flow_val = max(15.0, min(60.0, round(float(intent.target_temp_c), 1)))
                if str(intent.modulation_mode or "").lower() == "manual":
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/bai/SetModeOverride", "manual"
                    )
                await self._async_mqtt_publish(
                    hass, f"{prefix}/bai/FlowTempDesired/set", f"{flow_val:.1f}"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_flow_set",
                    decision_summary=intent.reason or f"Set Vaillant flow target to {flow_val:.1f}°C.",
                    details={"flow_temp_c": flow_val},
                )

            if intent.intent == HeatPumpIntentType.RESUME_AUTO:
                if not self._restore_targets_available(hass, config, intent):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_target_unavailable",
                        decision_summary="Vaillant eBUSd readback entity or MQTT unavailable; retaining baseline for retry.",
                    )
                await self._async_mqtt_publish(
                    hass, f"{prefix}/bai/SetModeOverride", "auto"
                )
                mode_reg, _ = self._resolve_space_mode_register(hass, config, circuit)
                room_reg, _ = self._resolve_space_room_register(hass, config, circuit)
                if intent.restore_hvac_mode:
                    mode_payload = str(intent.restore_hvac_mode).strip().lower()
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/{mode_reg}/set", mode_payload
                    )
                if intent.target_temp_c is not None:
                    room_val = max(5.0, min(30.0, round(float(intent.target_temp_c), 1)))
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/{room_reg}/set", f"{room_val:.1f}"
                    )
                if intent.restore_flow_temp_c is not None:
                    flow_val = max(15.0, min(60.0, round(float(intent.restore_flow_temp_c), 1)))
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/bai/FlowTempDesired/set", f"{flow_val:.1f}"
                    )
                if intent.restore_heating_curve is not None:
                    curve_val = max(0.1, min(1.5, round(float(intent.restore_heating_curve), 2)))
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/Hc1HeatCurve/set", f"{curve_val:.2f}"
                    )
                if intent.verify_after_write and not self.verify_restored(hass, config, intent):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="restore_verification_failed",
                        decision_summary="Vaillant eBUSd readback has not confirmed restored values yet; retaining baseline for retry.",
                    )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_auto_resumed",
                    decision_summary=intent.reason
                    or "Returned Vaillant heat pump to saved automatic settings.",
                )

            if intent.intent == HeatPumpIntentType.PAUSE_HEATING:
                mode_reg, mode_eid = self._resolve_space_mode_register(hass, config, circuit)
                room_reg, room_eid = self._resolve_space_room_register(hass, config, circuit)
                paused_via: list[str] = []
                # Prefer native space-heating zone OFF (`z1OpMode=off` / `Hc1ManualOPMode=off`) — leaves Hwc* DHW schedules untouched!
                if mode_eid or intent.modulation_mode == "off":
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/{mode_reg}/set", "off"
                    )
                    paused_via.append(f"{circuit}/{mode_reg}=off")
                if room_eid or not paused_via:
                    setback = (
                        float(intent.target_temp_c)
                        if intent.target_temp_c is not None
                        else 5.0
                    )
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/{room_reg}/set", f"{setback:.1f}"
                    )
                    paused_via.append(f"{circuit}/{room_reg}={setback:.1f}°C")
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_heating_paused",
                    decision_summary=intent.reason or f"Paused Vaillant space heating over eBUS ({', '.join(paused_via)}; DHW unaffected).",
                    details={"circuit": circuit, "paused_via": paused_via},
                )

            if intent.intent == HeatPumpIntentType.SET_ROOM_TEMP:
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_target_temp",
                        decision_summary="Room temperature intent missing target_temp_c.",
                    )
                room_val = max(5.0, min(30.0, round(float(intent.target_temp_c), 1)))
                if str(intent.modulation_mode or "").lower() == "manual":
                    await self._async_mqtt_publish(
                        hass, f"{prefix}/{circuit}/Hc1ManualOPMode/set", "manual"
                    )
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/Hc1DayTemp/set", f"{room_val:.1f}"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_room_temp_set",
                    decision_summary=intent.reason or f"Set Vaillant room target to {room_val:.1f}°C.",
                    details={"room_temp_c": room_val},
                )

            if intent.intent == HeatPumpIntentType.SET_HEATING_CURVE:
                if intent.heating_curve is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_heating_curve",
                        decision_summary="Heating curve intent missing heating_curve.",
                    )
                curve_val = max(0.1, min(1.5, round(float(intent.heating_curve), 2)))
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/Hc1HeatCurve/set", f"{curve_val:.2f}"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_curve_set",
                    decision_summary=intent.reason or f"Set Vaillant heating curve to {curve_val:.2f}.",
                )

            if intent.intent == HeatPumpIntentType.SET_ROOM_MODULATION:
                mode_str = str(intent.modulation_mode or "active").strip().lower()
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/Hc1RoomTempModKind/set", mode_str
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_room_mod_set",
                    decision_summary=intent.reason or f"Set Vaillant room modulation to {mode_str}.",
                )

            if intent.intent == HeatPumpIntentType.BOOST_DHW:
                # Native one-time cylinder charge via HwcSFMode=load (leaves HwcOpMode & HwcTempDesired untouched)
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/HwcSFMode/set", "load"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_dhw_boosted",
                    decision_summary=intent.reason or f"Triggered Vaillant 1x DHW charge ({circuit}/HwcSFMode = load).",
                    details={"circuit": circuit, "topic": f"{prefix}/{circuit}/HwcSFMode/set", "payload": "load"},
                )

            if intent.intent == HeatPumpIntentType.CANCEL_DHW_BOOST:
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/HwcSFMode/set", "auto"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_dhw_boost_cancelled",
                    decision_summary=intent.reason or f"Ended Vaillant DHW boost ({circuit}/HwcSFMode = auto).",
                    details={"circuit": circuit, "topic": f"{prefix}/{circuit}/HwcSFMode/set", "payload": "auto"},
                )

            if intent.intent == HeatPumpIntentType.SET_DHW_TEMP:
                if intent.target_temp_c is None:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="missing_dhw_temp",
                        decision_summary="DHW setpoint intent missing target_temp_c.",
                    )
                setpoint = max(35.0, min(65.0, round(float(intent.target_temp_c), 1)))
                await self._async_mqtt_publish(
                    hass, f"{prefix}/{circuit}/HwcTempDesired/set", f"{setpoint:.1f}"
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="ebusd_dhw_temp_set",
                    decision_summary=intent.reason or f"Set Vaillant DHW target to {setpoint:.0f}°C.",
                )

        except Exception as err:
            _LOGGER.warning("GridIQ Vaillant eBUSd write failed (%s): %s", intent.intent, err)
            return DispatchOutcome(
                applied=False,
                reason_code="ebusd_write_failed",
                decision_summary=f"Vaillant eBUSd MQTT write failed: {err}",
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unsupported_intent",
            decision_summary=f"Unsupported heat pump intent: {intent.intent.value}",
        )
