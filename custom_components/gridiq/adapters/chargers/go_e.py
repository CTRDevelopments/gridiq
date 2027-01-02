"""Zero-touch Local go-e Charger adapter (`goecharger_api2`, `goecharger_mqtt`, `goecharger`)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_GO_E,
    PHASE_THREE,
)
from ..base import (
    ChargerCapabilities,
    ChargerIntent,
    ChargerIntentType,
    ChargerState,
    DispatchOutcome,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
)
from ..inverters.solax_modbus import resolve_select_option
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_GOE_PLATFORMS: tuple[str, ...] = ("goecharger_api2", "goecharger_mqtt", "goecharger")

_GOE_FRC_OPTIONS: dict[str, tuple[str, ...]] = {
    "stop": ("don't charge", "dont charge", "off", "1", "stop"),
    "charge": ("charge", "2", "force charge", "neutral", "0"),
}


class GoEChargerAdapter(BaseHAChargerAdapter):
    """100% Local LAN/MQTT EV charger adapter for go-e Charger Gemini / Home+ / HOMEfix.

    Supports:
    - Local `goecharger_api2` (HACS), `goecharger_mqtt`, and `goecharger` integrations
    - Fast 10 s local amp stepping (`number.*_amp` `6-32 A`)
    - Native `switch.*_allow_charging` / `alw` OR `select.*_frc` (`Force state`) control
    - Hardware 1P / 3P phase switching capability (`psm`)
    - Clean parsing of go-e numeric & text car states (`1`=Idle/Unplugged, `2`=Charging,
      `3`=WaitCar, `4`=Complete).
    """

    adapter_id = EV_BACKEND_GO_E
    display_name = "go-e Charger — Gemini / Home+ / HOMEfix (Local LAN / MQTT)"
    platforms = _GOE_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=True,
        supports_three_phase=True,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=10.0,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose go-e telemetry, allow_charging switch, force-state select, and amp limit."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover local `goecharger_api2` / `goecharger_mqtt` / `goecharger` entities."""
        candidates = collect_platform_candidates(hass, _GOE_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("nrg_11", "power_total", "charging_power", "p_all"),
            prefer=("nrg_11", "power_total", "charging_power"),
            exclude=("max", "limit", "pv", "grid", "home"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("car_value", "car_state", "_car", "status"),
            prefer=("car_value", "car_state", "_car"),
            exclude=("error", "model", "firmware", "led", "access", "lock", "card"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("allow_charging", "_alw", "charging"),
            prefer=("allow_charging", "_alw"),
            exclude=("led", "lock", "awp", "eco", "boost", "cloud"),
        )
        if sw_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        curr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("_amp", "requested_current", "max_current", "charging_current"),
            prefer=("_amp", "requested_current"),
            exclude=("ama", "acu", "min", "phase", "eco", "pv", "grid"),
        )
        if curr_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("_frc", "force_state", "logic_mode"),
            prefer=("_frc", "force_state"),
            exclude=("psm", "phase", "led", "lock", "access"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

        sess_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("_wh", "session_energy", "energy_since_car_connected", "charged_energy"),
            prefer=("_wh", "energy_since_car_connected", "session_energy"),
            exclude=("eto", "total", "lifetime"),
            device_classes=("energy",),
            require_energy=True,
        )
        if sess_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = sess_eid

        return discovered

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Parse go-e `car_value` / `car_state` numeric (1..4) and text states cleanly."""
        low = str(raw_status or "").strip().lower()
        is_drawing = power_kw >= 0.35

        if low in ("1", "idle", "unknown/error", "no_car", "ready_no_car", "disconnected"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.DISCONNECTED, "Idle (Unplugged)", False, False)
        if low in ("2", "charging"):
            return ChargerState.CHARGING, "Charging", True, True
        if low in ("3", "waitcar", "wait_car", "waiting for car", "waiting_for_car"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.CONNECTED_IDLE, "Waiting for Car", True, False)
        if low in ("4", "complete", "finished", "charging finished", "complete_no_power"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.CHARGED, "Complete", True, False)
        return super()._parse_status(hass, config, raw_status, power_kw)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute go-e intents via `allow_charging` switch OR `select.*_frc` fallback + `number.*_amp`."""
        sw_eid = str(config.get(CONF_EV_CHARGE_SWITCH_ENTITY) or "").strip()
        frc_eid = str(config.get(CONF_EV_MODE_ENTITY) or "").strip()

        if not sw_eid and frc_eid and intent.intent in (ChargerIntentType.STOP, ChargerIntentType.START):
            if intent.intent == ChargerIntentType.STOP:
                opt = resolve_select_option(hass, frc_eid, _GOE_FRC_OPTIONS["stop"])
                if opt:
                    await hass.services.async_call(
                        "select", "select_option", {"entity_id": frc_eid, "option": opt}, blocking=True
                    )
                    return DispatchOutcome(
                        applied=True,
                        reason_code="goe_frc_stopped",
                        decision_summary=intent.reason or f"go-e charging stopped (frc={opt}).",
                    )
            else:
                curr_ok = False
                if intent.target_amps >= self.capabilities.min_amps and config.get(CONF_EV_CURRENT_LIMIT_ENTITY):
                    curr_ok, _, _ = await self._async_set_current_amps(
                        hass, config, intent.target_amps, bypass_cooldown=bool(intent.bypass_cooldown)
                    )
                opt = resolve_select_option(hass, frc_eid, _GOE_FRC_OPTIONS["charge"])
                if opt:
                    await hass.services.async_call(
                        "select", "select_option", {"entity_id": frc_eid, "option": opt}, blocking=True
                    )
                    return DispatchOutcome(
                        applied=True,
                        reason_code="goe_frc_started",
                        decision_summary=intent.reason or f"go-e charging active ({intent.target_amps}A · frc={opt}).",
                        details={"target_amps": intent.target_amps, "curr_ok": curr_ok},
                    )
        return await super().async_execute_intent(hass, config, intent)
