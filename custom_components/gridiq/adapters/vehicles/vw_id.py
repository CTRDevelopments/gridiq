"""Volkswagen ID EV vehicle adapter (`volkswagen_we_connect_id`) for GridIQ."""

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
    VEHICLE_ADAPTER_VW_ID,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_VW_PLATFORMS: tuple[str, ...] = (
    "volkswagen_we_connect_id",
    "volkswagen_we_connect",
    "volkswagencarnet",
)


class VolkswagenIDVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Volkswagen ID.3 / ID.4 / ID.5 / ID.7 / ID. Buzz."""

    adapter_id = VEHICLE_ADAPTER_VW_ID
    display_name = "Volkswagen (We Connect ID — Auto-Detected)"
    platforms = _VW_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "connected",
        "readyforcharging",
        "ready_for_charging",
        "charging",
        "conservation",
        "chargepurposereachedandconservation",
        "plugged",
    )
    extra_unplugged_tokens = (
        "disconnected",
        "notreadyforcharging",
        "not_ready_for_charging",
        "unplugged",
        "off",
    )
    ambiguous_state_overrides = {
        "readyforcharging": VehiclePlugState.PLUGGED,
        "ready_for_charging": VehiclePlugState.PLUGGED,
        "conservation": VehiclePlugState.PLUGGED,
        "notreadyforcharging": VehiclePlugState.UNPLUGGED,
        "not_ready_for_charging": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Volkswagen We Connect ID vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _VW_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("sensor", "binary_sensor"),
                include_any=("plug_connection_state", "charging_state", "external_power", "plugged"),
                prefer=("plug_connection_state", "charging_state"),
                prefer_domains=("sensor", "binary_sensor"),
                exclude=("lock", "target", "limit", "mode", "rate", "power", "time"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("state_of_charge", "battery_level", "soc"),
                prefer=("state_of_charge", "battery_level"),
                exclude=("target", "min", "limit", "12v", "range", "distance"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("position", "location", "tracker", "vw", "id"),
                prefer=("position", "location"),
            )
            refresh_btn = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("refresh", "update", "poll"),
                prefer=("refresh",),
            )
            if not (plugged or soc):
                continue

            name = resolve_device_name(hass, dev_id, fallback="Volkswagen ID")
            discovered.append(
                {
                    CONF_VEHICLE_NAME: name,
                    CONF_VEHICLE_ADAPTER: self.adapter_id,
                    CONF_VEHICLE_CONTROL: self.default_control_mode,
                    CONF_VEHICLE_MAX_AMPS: self.default_max_amps,
                    CONF_VEHICLE_PLUGGED_ENTITY: plugged or "",
                    CONF_VEHICLE_SOC_ENTITY: soc or "",
                    CONF_VEHICLE_TRACKER_ENTITY: tracker or "",
                    CONF_VEHICLE_REFRESH_ENTITY: refresh_btn or "",
                }
            )
        return discovered
