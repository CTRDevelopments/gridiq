"""Universal 2-Relay SG Ready (BWP v1.1 / v1.0) heat pump adapter for GridIQ."""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_POWER,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HP_COOLING_ENABLED,
    CONF_HP_FLOW_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SG_READY_ALLOW_BLOCK,
    CONF_SG_READY_ALLOW_STATE4,
    CONF_SG_READY_INVERT_LOGIC,
    CONF_SG_READY_SG1_SWITCH,
    CONF_SG_READY_SG2_SWITCH,
    CONF_WEATHER_ENTITY,
    DEFAULT_SG_READY_MIN_DWELL_S,
    HEATPUMP_BACKEND_SG_READY,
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
)

_LOGGER = logging.getLogger(__name__)

# BWP SG Ready truth table: state_num -> (SG1_logical, SG2_logical)
SG_READY_STATES: dict[int, tuple[bool, bool]] = {
    1: (True, False),   # State 1: Blocked / Load-Shed (SG1=1, SG2=0) — opt-in only!
    2: (False, False),  # State 2: Normal / Free Running (SG1=0, SG2=0) — safe default
    3: (False, True),   # State 3: Boost / Recommended ON (SG1=0, SG2=1)
    4: (True, True),    # State 4: Classic v1.0 Forced ON (SG1=1, SG2=1) — opt-in only (v1.1 treats 1,1 as Lock!)
}


class SGReadyHeatPumpAdapter(SharedHeatPumpAdapterBase):
    """Universal 2-relay BWP SG Ready heat pump adapter (works with any SG Ready brand).

    Safety & BWP v1.1 compliance built in:
    - Safe default: **Boost-only (`State 2 ↔ State 3`)** unless user explicitly opts in to
      `Allow Peak Blocking (State 1)` or `Allow Classic v1.0 Forced ON (State 4)`.
    - Mandatory BWP 10-minute (`600 s`) compressor anti-short-cycle dwell/cooldown between
      non-Normal state activations (while `RESUME_AUTO` handback to Normal `(0, 0)` always runs immediately).
    - Optional NC relay logic inversion (`sg_ready_invert_logic`).
    """

    adapter_id = HEATPUMP_BACKEND_SG_READY
    display_name = "Universal 2-Relay SG Ready (Shelly / Victron / ESPHome Contacts)"
    platforms = ()

    capabilities = HeatPumpCapabilities(
        supports_flow_temp_control=False,
        supports_room_temp_control=True,
        supports_heating_curve_write=False,
        supports_room_modulation_select=False,
        supports_dhw_boost=True,
        supports_dhw_setpoint_write=False,
        supports_cooling=False,
        supports_diverter_boost=False,
        supports_live_cop=False,
        is_advisory_only=False,
    )

    def __init__(self) -> None:
        self._last_state_change_mono: dict[str, float] = {}
        self._last_sg_state: dict[str, int] = {}

    def is_available(self, hass: HomeAssistant) -> bool:
        """SG Ready uses user-selected generic relays, so it is never auto-selected over dedicated brand adapters."""
        return False

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """SG Ready relays are mapped explicitly by the user; return any detected diverter only."""
        return dict(discover_myenergi_diverter_entities(hass))

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Advertise Boost & optional Block capabilities once at least SG2 (or SG1) relay is mapped."""
        has_sg1 = bool(str(config.get(CONF_SG_READY_SG1_SWITCH) or "").strip())
        has_sg2 = bool(str(config.get(CONF_SG_READY_SG2_SWITCH) or "").strip())
        has_any = has_sg1 or has_sg2
        return HeatPumpCapabilities(
            supports_flow_temp_control=False,
            supports_room_temp_control=has_any,
            supports_heating_curve_write=False,
            supports_room_modulation_select=False,
            supports_dhw_boost=has_sg2,
            supports_dhw_setpoint_write=False,
            supports_cooling=is_cooling_configured(config, default=False),
            supports_diverter_boost=has_diverter_configured(config),
            supports_live_cop=has_live_cop_configured(config),
            is_advisory_only=not has_any,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Ordered Config Flow fields for 2-Relay SG Ready setups."""
        return (
            CONF_HEATPUMP_MODEL,
            CONF_SG_READY_SG1_SWITCH,
            CONF_SG_READY_SG2_SWITCH,
            CONF_SG_READY_ALLOW_BLOCK,
            CONF_SG_READY_ALLOW_STATE4,
            CONF_SG_READY_INVERT_LOGIC,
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

    def _read_relay_logical(self, hass: HomeAssistant, eid: str | None, invert: bool) -> bool | None:
        if not eid:
            return False
        st = hass.states.get(str(eid))
        if st is None:
            return None
        low = str(st.state).strip().lower()
        if low in ("unknown", "unavailable", "none", ""):
            return None
        phys_on = low == "on"
        return (not phys_on) if invert else phys_on

    def read_sg_state(self, hass: HomeAssistant, config: dict[str, Any]) -> int | None:
        """Read current live SG Ready operating state (1..4) from SG1 & SG2 relays."""
        sg1_eid = str(config.get(CONF_SG_READY_SG1_SWITCH) or "").strip() or None
        sg2_eid = str(config.get(CONF_SG_READY_SG2_SWITCH) or "").strip() or None
        invert = bool(config.get(CONF_SG_READY_INVERT_LOGIC, False))
        sg1 = self._read_relay_logical(hass, sg1_eid, invert)
        sg2 = self._read_relay_logical(hass, sg2_eid, invert)
        if sg1 is None or sg2 is None:
            return None
        for st_num, (l1, l2) in SG_READY_STATES.items():
            if (sg1, sg2) == (l1, l2):
                return st_num
        return 2

    def read_baseline(self, hass: HomeAssistant, config: dict[str, Any]) -> dict[str, Any]:
        """Read live SG Ready state as `sg_state_<N>` for clean Frenck 3-way restore."""
        cur = self.read_sg_state(hass, config)
        return {
            "original_hvac_mode": f"sg_state_{cur}" if cur is not None else None,
            "original_target_temp": None,
            "original_flow_setpoint": None,
            "original_heating_curve": None,
        }

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Verify SG Ready relays are back in expected baseline state (default State 2 Normal)."""
        want = 2
        if intent.restore_hvac_mode and str(intent.restore_hvac_mode).startswith("sg_state_"):
            try:
                want = int(str(intent.restore_hvac_mode).split("_")[-1])
            except ValueError:
                want = 2
        return self.read_sg_state(hass, config) == want

    async def _async_apply_sg_state(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        target_state: int,
        *,
        bypass_dwell: bool = False,
        reason: str = "",
    ) -> DispatchOutcome:
        """Drive SG1 and SG2 relays to target SG Ready state (1..4) with 10-min BWP dwell guard."""
        sg1_eid = str(config.get(CONF_SG_READY_SG1_SWITCH) or "").strip()
        sg2_eid = str(config.get(CONF_SG_READY_SG2_SWITCH) or "").strip()
        if not sg1_eid and not sg2_eid:
            return DispatchOutcome(False, "sg_ready_unconfigured", "No SG Ready relay switches configured.")

        allow_block = bool(config.get(CONF_SG_READY_ALLOW_BLOCK, False))
        allow_s4 = bool(config.get(CONF_SG_READY_ALLOW_STATE4, False))
        invert = bool(config.get(CONF_SG_READY_INVERT_LOGIC, False))

        if target_state == 1 and not allow_block:
            return DispatchOutcome(
                False,
                "sg_ready_block_disabled",
                "SG Ready State 1 (Peak Block) is disabled — enable Allow Peak Blocking in Configure → Heat Pump to opt in.",
            )
        if target_state == 4 and not allow_s4:
            target_state = 3

        if target_state in (1, 4) and not sg1_eid:
            return DispatchOutcome(False, "sg_ready_missing_sg1", f"SG Ready State {target_state} requires SG1 relay switch.")
        if target_state in (3, 4) and not sg2_eid:
            return DispatchOutcome(False, "sg_ready_missing_sg2", f"SG Ready State {target_state} requires SG2 relay switch.")

        cur_state = self.read_sg_state(hass, config)
        cache_key = f"{sg1_eid}|{sg2_eid}"
        now_m = time.monotonic()
        if cur_state == target_state:
            self._last_sg_state[cache_key] = target_state
            return DispatchOutcome(
                True,
                f"sg_ready_state_{target_state}",
                reason or f"SG Ready already in State {target_state}.",
                details={"sg_state": target_state, "changed": False},
            )

        last_ts = self._last_state_change_mono.get(cache_key, -1e9)
        if not bypass_dwell and (now_m - last_ts) < DEFAULT_SG_READY_MIN_DWELL_S:
            rem_s = int(round(DEFAULT_SG_READY_MIN_DWELL_S - (now_m - last_ts)))
            return DispatchOutcome(
                True,
                "sg_ready_dwell_hold",
                f"Holding SG Ready State {cur_state or 2} ({rem_s}s left in BWP 10-min compressor protection dwell).",
                details={"sg_state": cur_state or 2, "requested_state": target_state, "dwell_remaining_s": rem_s},
            )

        log1, log2 = SG_READY_STATES[target_state]
        phys1 = (not log1) if invert else log1
        phys2 = (not log2) if invert else log2

        for eid, want_on in ((sg1_eid, phys1), (sg2_eid, phys2)):
            if not eid:
                continue
            dom = eid.split(".", 1)[0]
            svc = "turn_on" if want_on else "turn_off"
            await hass.services.async_call(dom, svc, {"entity_id": eid}, blocking=True)

        self._last_state_change_mono[cache_key] = now_m
        self._last_sg_state[cache_key] = target_state
        lbls = {1: "Blocked (State 1)", 2: "Normal (State 2)", 3: "Boost (State 3)", 4: "Forced ON (State 4)"}
        return DispatchOutcome(
            True,
            f"sg_ready_state_{target_state}",
            reason or f"Set SG Ready heat pump to {lbls[target_state]} (SG1={int(log1)}, SG2={int(log2)}).",
            details={"sg_state": target_state, "sg1": int(log1), "sg2": int(log2), "changed": True},
        )

    async def async_execute_intent(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> DispatchOutcome:
        """Translate GridIQ HeatPumpIntent into BWP SG Ready relay states."""
        if intent.intent == HeatPumpIntentType.BOOST_DIVERTER:
            return await self._async_boost_diverter(hass, config, intent)
        if intent.intent == HeatPumpIntentType.CANCEL_DIVERTER:
            return await self._async_cancel_diverter(hass, config, intent)

        if intent.intent == HeatPumpIntentType.RESUME_AUTO:
            want = 2
            if intent.restore_hvac_mode and str(intent.restore_hvac_mode).startswith("sg_state_"):
                try:
                    want = int(str(intent.restore_hvac_mode).split("_")[-1])
                except ValueError:
                    want = 2
            return await self._async_apply_sg_state(
                hass, config, want, bypass_dwell=True, reason=intent.reason or "Returned SG Ready relays to Normal (State 2)."
            )

        if intent.intent == HeatPumpIntentType.PAUSE_HEATING:
            return await self._async_apply_sg_state(
                hass, config, 1, bypass_dwell=False, reason=intent.reason or "SG Ready State 1 (Blocked / Load-Shed)."
            )

        if intent.intent in (HeatPumpIntentType.BOOST_DHW, HeatPumpIntentType.SET_ROOM_TEMP, HeatPumpIntentType.SET_FLOW_TEMP):
            want = 4 if str(intent.modulation_mode or "").lower() == "forced" else 3
            return await self._async_apply_sg_state(
                hass, config, want, bypass_dwell=False, reason=intent.reason or f"SG Ready Boost (State {want})."
            )

        if intent.intent == HeatPumpIntentType.CANCEL_DHW_BOOST:
            return await self._async_apply_sg_state(
                hass, config, 2, bypass_dwell=False, reason=intent.reason or "Ended SG Ready Boost → Normal (State 2)."
            )

        return DispatchOutcome(False, "unsupported_intent", f"Unsupported intent for SG Ready: {intent.intent.value}")
