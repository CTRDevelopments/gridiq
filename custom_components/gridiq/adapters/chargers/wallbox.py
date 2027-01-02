"""Zero-touch Wallbox EV Charger adapter (official HA `wallbox` & local MQTT bridge)."""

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
    EV_BACKEND_WALLBOX,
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
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_WALLBOX_PLATFORMS: tuple[str, ...] = ("wallbox",)


class WallboxChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Wallbox Pulsar Plus / Commander 2 / Copper SB.

    Handles official HA `wallbox` integration quirks cleanly:
    - Status `"Ready"` means **Unplugged / Disconnected** on Wallbox (unlike generic/OCPP
      chargers where "ready" means plugged-in standby).
    - `switch.*_pause_resume` intentionally goes `unavailable` when unplugged or locked;
      GridIQ treats that gracefully instead of raising false write failures.
    - Supports `number.*_max_charging_current` (`6-32 A`, 1P/3P, 30 s cooldown).
    """

    adapter_id = EV_BACKEND_WALLBOX
    display_name = "Wallbox EV Charger — Pulsar Plus / Commander 2 / Copper SB (Auto-Detected)"
    platforms = _WALLBOX_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose Wallbox telemetry, pause/resume switch, max current, and solar mode."""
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
        """Auto-discover official `wallbox` integration entities."""
        candidates = collect_platform_candidates(hass, _WALLBOX_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("charging_power", "power"),
            prefer=("charging_power",),
            exclude=("max", "limit", "available", "grid", "solar"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("status_description", "status"),
            prefer=("status_description",),
            exclude=("lock", "firmware", "update", "depot"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("pause_resume", "pause", "charging"),
            prefer=("pause_resume",),
            exclude=("lock", "eco", "solar"),
        )
        if sw_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        curr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_charging_current", "max_current"),
            prefer=("max_charging_current",),
            exclude=("available", "icp", "min"),
        )
        if curr_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("solar_charging", "eco_smart"),
            prefer=("solar_charging",),
            exclude=("lock",),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

        sess_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("added_energy", "session_energy"),
            prefer=("added_energy",),
            exclude=("cost", "range", "total", "cumulative"),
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
        """Parse Wallbox `status_description` strings (where 'Ready' = Unplugged!)."""
        low = str(raw_status or "").strip().lower()
        is_drawing = power_kw >= 0.35

        if low in ("ready", "disconnected", "locked", "locked, car disconnected", "offline", "updating"):
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.DISCONNECTED, raw_status or "Ready (Unplugged)", False, False

        if low in ("charging", "discharging"):
            return ChargerState.CHARGING, raw_status, True, True

        if any(
            tok in low
            for tok in (
                "waiting for car",
                "waiting in queue",
                "paused",
                "scheduled",
                "connected",
                "eco-smart",
                "power sharing",
                "power boost",
                "locked, car connected",
            )
        ):
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.CONNECTED_IDLE, raw_status, True, False

        return super()._parse_status(hass, config, raw_status, power_kw)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Handle Wallbox `pause_resume` switch being unavailable when unplugged or locked."""
        sw_eid = str(config.get(CONF_EV_CHARGE_SWITCH_ENTITY) or "").strip()
        if intent.intent == ChargerIntentType.STOP and sw_eid:
            st = hass.states.get(sw_eid)
            if st is not None and str(st.state).strip().lower() in ("unavailable", "unknown"):
                tel = self.read_telemetry(hass, config)
                if not tel.charging:
                    return DispatchOutcome(
                        applied=True,
                        reason_code="wallbox_already_idle",
                        decision_summary="Wallbox already idle/unplugged (pause_resume switch unavailable).",
                    )
        return await super().async_execute_intent(hass, config, intent)
