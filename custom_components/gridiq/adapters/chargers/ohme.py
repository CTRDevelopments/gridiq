"""Zero-touch Ohme EV Charger adapter (Official HA Core `ohme` + legacy custom Ohme)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_OHME,
    PHASE_SINGLE,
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
    read_str,
)
from ..inverters.solax_modbus import resolve_select_option
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_OHME_PLATFORMS: tuple[str, ...] = ("ohme",)

# Canonical Core HA `ohme` select.*_charge_mode options
_OHME_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "max_charge": ("max charge", "max_charge", "max"),
    "smart_charge": ("smart charge", "smart_charge", "smart"),
    "paused": ("paused", "pause", "stopped", "stop"),
}


class OhmeChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Ohme Home Pro / Home / Go / ePod via Home Assistant Core `ohme`.

    Core `ohme` exposes `select.*_charge_mode` (`Smart charge`, `Max charge`, `Paused` — available
    only while a vehicle is plugged in), `sensor.*_status` (`Unplugged`, `Pending approval`,
    `Plugged in`, `Charging`, `Finished charging`), and `sensor.*_power` (kW).
    Because Ohme does not expose a live amp-stepping control, `supports_current_modulation` is False
    and GridIQ cleanly starts/pauses sessions via `Max charge` / `Paused` while preserving
    `Smart charge` when a vehicle is set to Supplier Smart-Managed mode (e.g. IOG).
    """

    adapter_id = EV_BACKEND_OHME
    display_name = "Ohme EV Charger — Home Pro / Go / ePod (Auto-Detected)"
    platforms = _OHME_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=False,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=False,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose Ohme telemetry and mode-select control fields."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Ohme Core (or legacy custom Ohme) entities."""
        candidates = collect_platform_candidates(hass, _OHME_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_SINGLE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power", "power_draw"),
            prefer=("power", "power_draw"),
            exclude=("ct", "solar", "grid", "battery", "price", "cap"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain=("sensor", "binary_sensor"),
            include_any=("status", "car_connected", "connected"),
            prefer=("status", "car_connected"),
            prefer_domains=("sensor", "binary_sensor"),
            exclude=("online", "slot", "approval", "lock", "price", "solar", "sleep", "ct"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("charge_mode", "mode"),
            prefer=("charge_mode",),
            exclude=("vehicle", "car"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid
        else:
            # Legacy dan-r/HomeAssistant-Ohme switch fallback when Core select.*_charge_mode is absent
            sw_eid = match_best_entity(
                candidates,
                domain="switch",
                include_any=("max_charge", "charge"),
                prefer=("max_charge",),
                exclude=("pause", "lock", "approval", "price", "solar", "sleep"),
            )
            if sw_eid:
                discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        energy_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("energy_usage", "session_energy", "energy"),
            prefer=("energy_usage", "session_energy"),
            exclude=("ct", "grid", "solar", "price"),
            device_classes=("energy",),
            require_energy=True,
        )
        if energy_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = energy_eid

        return discovered

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Parse Ohme Core status states accurately into (ChargerState, label, connected, charging)."""
        norm_raw = (raw_status or "").strip()
        if norm_raw:
            norm = norm_raw.lower().replace("_", " ")
            if norm in ("unplugged", "disconnected", "off"):
                return ChargerState.DISCONNECTED, "Unplugged", False, False
            if norm in ("charging", "car charging"):
                return ChargerState.CHARGING, "Charging", True, True
            if norm in ("finished charging", "finished", "charged", "complete"):
                return ChargerState.CHARGED, "Finished charging", True, False
            if norm in ("plugged in", "pending approval", "paused", "connected", "on"):
                if power_kw > 0.35:
                    return ChargerState.CHARGING, "Charging", True, True
                return ChargerState.CONNECTED_IDLE, norm_raw, True, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Ohme is controllable via Core `select.*_charge_mode` or legacy switch."""
        return bool(
            config.get(CONF_EV_MODE_ENTITY)
            or config.get(CONF_EV_CHARGE_SWITCH_ENTITY)
        )

    def resolve_target_mode_option(
        self, hass: HomeAssistant, mode_eid: str, intent_type: ChargerIntentType
    ) -> str | None:
        """Resolve exact Ohme `select.*_charge_mode` option for START or STOP."""
        if intent_type == ChargerIntentType.START:
            return resolve_select_option(hass, mode_eid, _OHME_MODE_OPTIONS["max_charge"])
        if intent_type == ChargerIntentType.STOP:
            return resolve_select_option(hass, mode_eid, _OHME_MODE_OPTIONS["paused"])
        return None

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute ChargerIntent via Core Ohme `select.*_charge_mode` (Max charge / Paused)."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_display_lock",
                decision_summary="Display lock is not supported by Ohme chargers.",
            )

        if intent.intent == ChargerIntentType.SET_CURRENT:
            return DispatchOutcome(
                applied=True,
                reason_code="ohme_fixed_rate",
                decision_summary="Ohme chargers charge at fixed vehicle/wallbox rate (no amp modulation).",
            )

        mode_eid = str(config.get(CONF_EV_MODE_ENTITY) or "").strip()
        if not mode_eid:
            return await super().async_execute_intent(hass, config, intent)

        if intent.intent not in (ChargerIntentType.START, ChargerIntentType.STOP):
            return DispatchOutcome(
                applied=False,
                reason_code="unknown_intent",
                decision_summary=f"Unhandled Ohme charger intent: {intent.intent}",
            )

        st = hass.states.get(mode_eid)
        if st is None or str(st.state).strip().lower() in ("unavailable", "unknown", "none", ""):
            return DispatchOutcome(
                applied=False,
                reason_code="ohme_unplugged_unavailable",
                decision_summary="Ohme Charge Mode is unavailable (vehicle unplugged or charger offline).",
            )

        target_opt = self.resolve_target_mode_option(hass, mode_eid, intent.intent)
        if not target_opt:
            return DispatchOutcome(
                applied=False,
                reason_code="ohme_option_missing",
                decision_summary=f"Could not match Ohme charge_mode option for {intent.intent.value}.",
            )

        curr_str = (read_str(hass, mode_eid) or "").strip().lower()
        if curr_str == target_opt.strip().lower():
            return DispatchOutcome(
                applied=True,
                reason_code=(
                    "charge_started" if intent.intent == ChargerIntentType.START else "charge_stopped"
                ),
                decision_summary=intent.reason or f"Ohme already in {target_opt}.",
                details={"changed": False, "mode": target_opt},
            )

        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_eid, "option": target_opt},
                blocking=True,
            )
            return DispatchOutcome(
                applied=True,
                reason_code=(
                    "charge_started" if intent.intent == ChargerIntentType.START else "charge_stopped"
                ),
                decision_summary=intent.reason or f"Ohme set to {target_opt}.",
                details={"changed": True, "mode": target_opt},
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Ohme select_option(%s -> %s) failed: %s", mode_eid, target_opt, err)
            return DispatchOutcome(
                applied=False,
                reason_code="ohme_write_failed",
                decision_summary=f"Failed to set Ohme mode to {target_opt}: {err}",
            )
