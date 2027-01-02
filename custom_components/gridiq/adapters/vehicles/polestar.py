"""Polestar EV vehicle adapter (`polestar` / `polestar_api` / `polestar_soc`) for GridIQ."""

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
    VEHICLE_ADAPTER_POLESTAR,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_POLESTAR_PLATFORMS: tuple[str, ...] = (
    "polestar",
    "polestar_api",
    "polestar_soc",
)


class PolestarVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Polestar 2, Polestar 3 & Polestar 4."""

    adapter_id = VEHICLE_ADAPTER_POLESTAR
    display_name = "Polestar (Polestar API — Auto-Detected)"
    platforms = _POLESTAR_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "charger_connection_status_connected",
        "connected",
        "charging",
        "done",
        "scheduled",
        "smart_charging",
        "plugged",
    )
    extra_unplugged_tokens = (
        "charger_connection_status_disconnected",
        "disconnected",
        "unplugged",
        "idle",
    )
    ambiguous_state_overrides = {
        "charger_connection_status_connected": VehiclePlugState.PLUGGED,
        "charger_connection_status_disconnected": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Polestar vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _POLESTAR_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("sensor", "binary_sensor"),
                include_any=("charger_connection_status", "charging_connection_status", "charging_status", "connected"),
                prefer=("charger_connection_status", "charging_connection_status", "charging_status"),
                prefer_domains=("sensor", "binary_sensor"),
                exclude=("power", "time", "limit", "current", "target"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("battery_charge_level", "battery_level", "battery_soc", "soc"),
                prefer=("battery_charge_level", "battery_level", "battery_soc"),
                exclude=("12v", "range", "distance", "target", "limit", "power"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "position", "tracker", "polestar"),
                prefer=("location", "position"),
            )
            refresh_btn = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("refresh", "update"),
                prefer=("refresh",),
            )
            if not (plugged or soc):
                continue

            name = resolve_device_name(hass, dev_id, fallback="Polestar 2")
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
