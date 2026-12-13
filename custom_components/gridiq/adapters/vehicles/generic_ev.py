"""Universal Generic EV vehicle adapter for GridIQ."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from ...const import EV_CONTROL_GRIDIQ
from ..base import VehicleCapabilities
from .base_vehicle import VEHICLE_ADAPTER_GENERIC, BaseHAVehicleAdapter


class GenericEVVehicleAdapter(BaseHAVehicleAdapter):
    """Universal EV adapter working with any Home Assistant vehicle integration."""

    adapter_id = VEHICLE_ADAPTER_GENERIC
    display_name = "Generic EV (Any Home Assistant Vehicle)"
    platforms = ()

    capabilities = VehicleCapabilities(
        supports_wake=True,
        supports_force_refresh=True,
        wake_settle_s=20.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    def is_available(self, hass: HomeAssistant) -> bool:
        """Generic EV adapter is always available as a universal fallback."""
        return True
