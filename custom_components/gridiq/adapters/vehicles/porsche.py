"""Porsche Connect & My Porsche Connect vehicle adapter for GridIQ."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ...const import EV_CONTROL_GRIDIQ
from ..base import VehicleCapabilities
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
    CONF_VEHICLE_WAKE_ENTITY,
    VEHICLE_ADAPTER_PORSCHE,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_PORSCHE_PLATFORMS: tuple[str, ...] = (
    "porscheconnect",
    "myporscheconnect",
    "porsche_connect",
)


class PorscheVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Porsche Connect / My Porsche EVs (Taycan, Macan EV, E-Hybrid)."""

    adapter_id = VEHICLE_ADAPTER_PORSCHE
    display_name = "Porsche (Porsche Connect / My Porsche)"
    platforms = _PORSCHE_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "initializing",
        "initialising",
        "init",
        "initialising charging",
        "initializing charging",
        "conservation",
        "conditioning",
        "charging_active",
        "charging_completed",
        "charging_paused",
        "charging_stopped",
        "direct_charging",
    )
    extra_unplugged_tokens = (
        "not_plugged",
        "not plugged",
        "unplugged",
        "disconnected",
    )

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Porsche Connect / My Porsche vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _PORSCHE_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []

        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=(
                    "plug_state",
                    "plugged_in",
                    "charging_status",
                    "charging_state",
                    "charger",
                ),
                prefer=("plug", "charging_status", "charging_state"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=(
                    "door",
                    "lock",
                    "flap",
                    "port",
                    "target",
                    "rate",
                    "power",
                    "ends",
                    "mode",
                    "profile",
                    "timer",
                ),
                device_classes=("plug",),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("state_of_charge", "battery", "soc"),
                prefer=("state_of_charge", "battery"),
                exclude=(
                    "range",
                    "target",
                    "limit",
                    "charging",
                    "status",
                    "voltage",
                    "health",
                    "temp",
                ),
                device_classes=("battery",),
            )
            if not plugged and not soc:
                continue

            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=(
                    "location",
                    "tracker",
                    "taycan",
                    "macan",
                    "cayenne",
                    "panamera",
                    "porsche",
                ),
                prefer=("location",),
                exclude=("destination", "route"),
            )
            wake = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("wake_up", "wake up", "wake"),
                prefer=("wake_up", "wake"),
                exclude=("software", "update", "horn", "flash"),
            )
            refresh = match_best_entity(
                dev_cands,
                domain="button",
                include_any=(
                    "get_current_vehicle_information",
                    "get current vehicle information",
                    "force_data_update",
                    "force_update",
                    "update_data",
                    "refresh",
                    "poll",
                ),
                prefer=("get_current_vehicle_information", "refresh"),
                exclude=("software", "firmware"),
            )

            profile: dict[str, Any] = {
                CONF_VEHICLE_ADAPTER: self.adapter_id,
                CONF_VEHICLE_NAME: resolve_device_name(hass, dev_id, "Porsche"),
                CONF_VEHICLE_CONTROL: self.default_control_mode,
                CONF_VEHICLE_MAX_AMPS: self.default_max_amps,
            }
            if plugged:
                profile[CONF_VEHICLE_PLUGGED_ENTITY] = plugged
            if soc:
                profile[CONF_VEHICLE_SOC_ENTITY] = soc
            if tracker:
                profile[CONF_VEHICLE_TRACKER_ENTITY] = tracker
            if wake:
                profile[CONF_VEHICLE_WAKE_ENTITY] = wake
            if refresh:
                profile[CONF_VEHICLE_REFRESH_ENTITY] = refresh

            discovered.append(profile)

        return discovered
