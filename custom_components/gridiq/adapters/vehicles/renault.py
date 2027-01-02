"""Renault EV vehicle adapter (Official Home Assistant Core `renault`) for GridIQ."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ...const import EV_CONTROL_GRIDIQ
from ..base import VehicleCapabilities, VehiclePlugState
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
    resolve_device_name,
)
from .base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_CONTROL,
    CONF_VEHICLE_MAX_AMPS,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_REFRESH_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    CONF_VEHICLE_TRACKER_ENTITY,
    VEHICLE_ADAPTER_RENAULT,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_RENAULT_PLATFORMS: tuple[str, ...] = ("renault",)


class RenaultVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Renault 5 E-Tech, Megane E-Tech, Scenic E-Tech & Zoe."""

    adapter_id = VEHICLE_ADAPTER_RENAULT
    display_name = "Renault (Official HA Renault — Auto-Detected)"
    platforms = _RENAULT_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=False,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "plugged",
        "plugged_in",
        "in_progress",
        "charge_in_progress",
        "waiting_for_a_planned_charge",
        "waiting_for_current_charge",
        "charge_ended",
        "flap_open",
        "on",
    )
    extra_unplugged_tokens = (
        "unplugged",
        "not_in_charge",
        "disconnected",
        "off",
        "unavailable",
    )
    ambiguous_state_overrides = {
        "plugged": VehiclePlugState.PLUGGED,
        "charge_in_progress": VehiclePlugState.PLUGGED,
        "in_progress": VehiclePlugState.PLUGGED,
        "waiting_for_a_planned_charge": VehiclePlugState.PLUGGED,
        "waiting_for_current_charge": VehiclePlugState.PLUGGED,
        "charge_ended": VehiclePlugState.PLUGGED,
        "unplugged": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all official HA Renault vehicles."""
        candidates = collect_platform_candidates(hass, _RENAULT_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=("plugged_in", "plug_state", "charging_state", "charging"),
                prefer=("plugged_in", "plug_state", "charging_state"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=("power", "remaining", "time", "error", "mode", "schedule"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("battery_level", "battery", "soc"),
                prefer=("battery_level",),
                exclude=("temperature", "available_energy", "autonomy", "range", "12v", "capacity"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "tracker", "renault"),
                prefer=("location",),
            )
            if not (plugged or soc):
                continue

            name = resolve_device_name(hass, dev_id, fallback="Renault EV")
            discovered.append(
                {
                    CONF_VEHICLE_NAME: name,
                    CONF_VEHICLE_ADAPTER: self.adapter_id,
                    CONF_VEHICLE_CONTROL: self.default_control_mode,
                    CONF_VEHICLE_MAX_AMPS: self.default_max_amps,
                    CONF_VEHICLE_PLUGGED_ENTITY: plugged or "",
                    CONF_VEHICLE_SOC_ENTITY: soc or "",
                    CONF_VEHICLE_TRACKER_ENTITY: tracker or "",
                    CONF_VEHICLE_REFRESH_ENTITY: "",
                }
            )
        return discovered
