"""Zero-touch Zaptec EV Charger adapter (`custom-components/zaptec`)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_ZAPTEC,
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

_ZAPTEC_PLATFORMS: tuple[str, ...] = ("zaptec",)


class ZaptecChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Zaptec Go, Go 2, Home & Pro via `custom-components/zaptec`.

    Supports both:
    - `switch.*_charging` pause/resume + `number.*_charger_max_current` / `available_current`
    - 0 A current-limit pause fallback when only installation `available_current` is mapped
    - 30 s cloud write cooldown to protect Zaptec Portal API quotas.
    """

    adapter_id = EV_BACKEND_ZAPTEC
    display_name = "Zaptec EV Charger — Go / Go 2 / Pro (Auto-Detected)"
    platforms = _ZAPTEC_PLATFORMS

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
        """Expose Zaptec telemetry and control fields."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover `zaptec` charger entities."""
        candidates = collect_platform_candidates(hass, _ZAPTEC_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("charge_power", "charging_power", "_power"),
            prefer=("charge_power", "charging_power"),
            exclude=("max", "limit", "installation", "site"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("charger_mode", "operating_mode", "status"),
            prefer=("charger_mode", "operating_mode"),
            exclude=("online", "firmware", "update", "authorization", "authentication"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("_charging", "charging"),
            prefer=("_charging",),
            exclude=("cable", "lock", "permanent", "stand_alone", "authorization"),
        )
        if sw_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        curr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("charger_max_current", "available_current", "max_current"),
            prefer=("charger_max_current", "available_current"),
            exclude=("phase", "switch_current", "brightness", "min"),
        )
        if curr_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        sess_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("energy_meter", "session_energy", "total_charge"),
            prefer=("energy_meter", "session_energy"),
            exclude=("completed_session", "cost"),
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
        """Parse Zaptec `charger_mode` states cleanly."""
        low = str(raw_status or "").strip().lower()
        is_drawing = power_kw >= 0.35
        if low in ("disconnected", "offline", "unknown"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.DISCONNECTED, "Disconnected", False, False)
        if low in ("connected_charging", "charging"):
            return ChargerState.CHARGING, "Charging", True, True
        if low in ("connected_requesting", "connected_finished", "connected_idle", "waiting"):
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            if "finished" in low:
                return ChargerState.CHARGED, "Connected Finished", True, False
            return ChargerState.CONNECTED_IDLE, raw_status.replace("_", " ").title(), True, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute Zaptec intents — supporting 0 A current-limit pause when switch is absent."""
        if intent.intent == ChargerIntentType.STOP and not config.get(CONF_EV_CHARGE_SWITCH_ENTITY):
            curr_eid = str(config.get(CONF_EV_CURRENT_LIMIT_ENTITY) or "").strip()
            if curr_eid:
                st = hass.states.get(curr_eid)
                ent_min = (st.attributes or {}).get("min", 0) if st is not None else 0
                try:
                    if float(ent_min) <= 0.0:
                        await hass.services.async_call(
                            "number",
                            "set_value",
                            {"entity_id": curr_eid, "value": 0.0},
                            blocking=True,
                        )
                        return DispatchOutcome(
                            applied=True,
                            reason_code="zaptec_paused_0a",
                            decision_summary=intent.reason or "Zaptec charging paused via 0 A available current.",
                        )
                except Exception as err:
                    _LOGGER.warning("GridIQ Zaptec 0A pause failed on %s: %s", curr_eid, err)
        return await super().async_execute_intent(hass, config, intent)
