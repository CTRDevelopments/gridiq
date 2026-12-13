"""Universal Generic HA and Advisory-only EV charger adapters for GridIQ."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    EV_BACKEND_ADVISORY,
    EV_BACKEND_GENERIC,
    PHASE_THREE,
)
from ..base import ChargerCapabilities, ChargerIntent, DispatchOutcome
from .base_ha_charger import (
    CONF_EV_CHARGER_CHARGING_STATES,
    CONF_EV_CHARGER_CONNECTED_STATES,
    CONF_EV_CHARGER_DISCONNECTED_STATES,
    BaseHAChargerAdapter,
)


class GenericHAChargerAdapter(BaseHAChargerAdapter):
    """Universal switch + optional current-limit EV charger adapter for any HA wallbox."""

    adapter_id = EV_BACKEND_GENERIC
    display_name = "Generic Home Assistant EV Charger (Switch / Current Limit)"
    platforms = ()

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=DEFAULT_EV_MIN_AMPS,
        max_amps=DEFAULT_EV_MAX_AMPS,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Generic HA EV charger is always available as a universal fallback."""
        return True


class AdvisoryChargerAdapter(BaseHAChargerAdapter):
    """Read-only EV charger telemetry adapter that never writes to hardware."""

    adapter_id = EV_BACKEND_ADVISORY
    display_name = "Monitor / Advisory Only (No Charger Writes)"
    platforms = ()

    capabilities = ChargerCapabilities(
        supports_current_modulation=False,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=DEFAULT_EV_MIN_AMPS,
        max_amps=DEFAULT_EV_MAX_AMPS,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Advisory charger mode is always available."""
        return True

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose telemetry and status-mapping fields only (no writable controls)."""
        is_three = config.get(CONF_EV_PHASE_MODE, PHASE_THREE) == PHASE_THREE
        keys: list[str] = [
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        ]
        if is_three:
            keys.extend((CONF_EV_POWER_L1, CONF_EV_POWER_L2, CONF_EV_POWER_L3))
        keys.extend(
            (
                CONF_EV_CHARGER_CONNECTED_STATES,
                CONF_EV_CHARGER_CHARGING_STATES,
                CONF_EV_CHARGER_DISCONNECTED_STATES,
            )
        )
        return tuple(keys)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Never issue hardware writes in advisory mode."""
        return DispatchOutcome(
            applied=False,
            reason_code="advisory_only",
            decision_summary="Advisory only — charger hardware writes are disabled.",
        )
