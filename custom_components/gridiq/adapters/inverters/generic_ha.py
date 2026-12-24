"""Universal Generic Home Assistant Inverter adapter for GridIQ."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from ...const import INVERTER_BACKEND_GENERIC
from ..base import InverterCapabilities, InverterIntentType
from .base_ha_entity import BaseHAEntityInverterAdapter


class GenericHAInverterAdapter(BaseHAEntityInverterAdapter):
    """Universal entity-based inverter adapter (works in active control or advisory mode)."""

    adapter_id = INVERTER_BACKEND_GENERIC
    display_name = "Generic Home Assistant Inverter (Entities / Advisory)"
    platforms = ()

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=False,
        supports_three_phase=True,
        supports_split_grid_sensors=True,
        requires_keepalive_refresh=False,
        min_soc_step_pct=1,
    )

    # Sensible cross-brand option keywords used when a work_mode select entity is mapped
    # and the user leaves individual mode option overrides blank.
    default_mode_options = {
        InverterIntentType.SELF_USE: (
            "self use",
            "self-use",
            "self_use",
            "self consumption",
            "eco",
            "normal",
            "general",
            "automatic",
        ),
        InverterIntentType.SAFE_PARK: (
            "self use",
            "self-use",
            "self_use",
            "normal",
            "eco",
        ),
        InverterIntentType.HOLD_BATTERY: (
            "backup",
            "hold",
            "pause",
            "battery hold",
            "standby",
            "peak shaving",
        ),
        InverterIntentType.FORCE_CHARGE: (
            "force charge",
            "force_charge",
            "forced charge",
            "charge",
            "ac charge",
            "grid charge",
        ),
        InverterIntentType.FORCE_EXPORT: (
            "force discharge",
            "force_discharge",
            "forced discharge",
            "feed-in first",
            "feedin first",
            "export",
            "discharge",
        ),
    }

    def is_available(self, hass: HomeAssistant) -> bool:
        """Generic HA inverter is always available as a universal fallback."""
        return True
