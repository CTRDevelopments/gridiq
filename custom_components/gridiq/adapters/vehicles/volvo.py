"""Volvo EV vehicle adapter (Official HA Core `volvo` & `volvo2mqtt`) for GridIQ."""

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
    VEHICLE_ADAPTER_VOLVO,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_VOLVO_PLATFORMS: tuple[str, ...] = (
    "volvo",
    "volvo_cars",
    "volvo2mqtt",
)


class VolvoVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Volvo EX30, EX40 / XC40 Recharge, C40 & EX90."""

    adapter_id = VEHICLE_ADAPTER_VOLVO
    display_name = "Volvo (Official HA Volvo / Volvo2MQTT — Auto-Detected)"
    platforms = _VOLVO_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "connection_status_connected_ac",
        "connection_status_connected_dc",
        "connected_ac",
        "connected_dc",
        "connected",
        "charging",
        "done",
        "idle",
        "scheduled",
        "plugged",
    )
    extra_unplugged_tokens = (
        "connection_status_disconnected",
        "disconnected",
        "unplugged",
        "fault",
    )
    ambiguous_state_overrides = {
        "connection_status_connected_ac": VehiclePlugState.PLUGGED,
        "connection_status_connected_dc": VehiclePlugState.PLUGGED,
        "connected_ac": VehiclePlugState.PLUGGED,
        "connected_dc": VehiclePlugState.PLUGGED,
        "connection_status_disconnected": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Volvo EV vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _VOLVO_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("sensor", "binary_sensor"),
                include_any=("charging_connection_status", "connection_status", "charging_system_status", "charging_status"),
                prefer=("charging_connection_status", "connection_status"),
                prefer_domains=("sensor", "binary_sensor"),
                exclude=("power", "time", "limit", "target", "current", "fault"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("battery_charge_level", "battery_level", "battery", "soc"),
                prefer=("battery_charge_level", "battery_level"),
                exclude=("12v", "range", "distance", "target", "limit", "capacity", "power"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "tracker", "volvo"),
                prefer=("location",),
            )
            refresh_btn = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("refresh", "update"),
                prefer=("refresh",),
            )
            if not (plugged or soc):
                continue

            name = resolve_device_name(hass, dev_id, fallback="Volvo EV")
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
