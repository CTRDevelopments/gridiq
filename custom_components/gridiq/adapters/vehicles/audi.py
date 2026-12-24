"""Audi EV vehicle adapter (Audi Connect — audiconnect/audi_connect_ha) for GridIQ."""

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
    VEHICLE_ADAPTER_AUDI,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

# Active Audi Connect integration domain (audiconnect/audi_connect_ha) + legacy alias
_AUDI_PLATFORMS: tuple[str, ...] = (
    "audiconnect",
    "audi_connect",
)


class AudiVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Audi EVs & PHEVs via Audi Connect (`audiconnect`).

    Supports Q4 e-tron, Q6 e-tron, Q8 e-tron, e-tron GT, A6 e-tron, and TFSI e hybrids.
    Audi Connect cloud polling handles telemetry without separate vehicle wake commands,
    so GridIQ drives charging via the wallbox while tracking live SoC, plug/charging state,
    and GPS position.
    """

    adapter_id = VEHICLE_ADAPTER_AUDI
    display_name = "Audi (Audi Connect — Auto-Detected)"
    platforms = _AUDI_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    # 32A supports 7.4 kW single-phase UK charging; 11 kW 3-phase Audi OBCs self-limit to 16A/phase
    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "readyforcharging",
        "ready_for_charging",
        "charging",
        "charging_active",
        "charginginterrupted",
        "charging_interrupted",
        "conservation",
        "conserving",
        "chargepurposereachedandconservation",
        "chargepurposereachedandnotconservationcharging",
        "charge_purpose_reached",
        "connected",
        "plugged",
        "plugged_in",
        "active",
    )
    extra_unplugged_tokens = (
        "notreadyforcharging",
        "not_ready_for_charging",
        "disconnected",
        "unplugged",
        "no_cable",
        "nocable",
        "off",
        "error",
    )
    ambiguous_state_overrides = {
        "readyforcharging": VehiclePlugState.PLUGGED,
        "ready_for_charging": VehiclePlugState.PLUGGED,
        "charginginterrupted": VehiclePlugState.PLUGGED,
        "charging_interrupted": VehiclePlugState.PLUGGED,
        "conservation": VehiclePlugState.PLUGGED,
        "conserving": VehiclePlugState.PLUGGED,
        "notreadyforcharging": VehiclePlugState.UNPLUGGED,
        "not_ready_for_charging": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Audi Connect vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _AUDI_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []

        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            # Strictly exclude plug_lock_state (a lock sensor where on=unlocked!)
            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=(
                    "plug_state",
                    "plug_connected",
                    "plug_connection",
                    "charging_state",
                    "charging_status",
                    "external_power",
                    "charger_connected",
                    "plugged_in",
                ),
                prefer=("plug_state", "plug_connected", "charging_state", "external_power"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=(
                    "lock",
                    "door",
                    "window",
                    "sunroof",
                    "trunk",
                    "hood",
                    "bonnet",
                    "flap",
                    "climat",
                    "preheat",
                    "auxiliary",
                    "target",
                    "limit",
                    "power",
                    "rate",
                    "time",
                    "remaining",
                    "mode",
                    "timer",
                    "profile",
                ),
                device_classes=("plug",),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=(
                    "state_of_charge",
                    "battery_level",
                    "battery_percentage",
                    "soc",
                ),
                prefer=("state_of_charge", "battery_level", "soc"),
                exclude=(
                    "range",
                    "target",
                    "limit",
                    "charging",
                    "status",
                    "voltage",
                    "health",
                    "soh",
                    "temp",
                    "12v",
                    "aux",
                    "fuel",
                    "adblue",
                    "tank",
                    "consumption",
                ),
                device_classes=("battery",),
            )
            if not plugged and not soc:
                continue

            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("position", "location", "tracker", "audi", "etron", "e_tron"),
                prefer=("position", "location"),
                exclude=("destination", "route"),
            )
            refresh = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("refresh", "update", "poll"),
                prefer=("refresh_vehicle", "refresh_cloud", "refresh"),
                exclude=("software", "firmware", "token", "auth"),
            )

            profile: dict[str, Any] = {
                CONF_VEHICLE_ADAPTER: self.adapter_id,
                CONF_VEHICLE_NAME: resolve_device_name(hass, dev_id, "Audi EV"),
                CONF_VEHICLE_CONTROL: self.default_control_mode,
                CONF_VEHICLE_MAX_AMPS: self.default_max_amps,
            }
            if plugged:
                profile[CONF_VEHICLE_PLUGGED_ENTITY] = plugged
            if soc:
                profile[CONF_VEHICLE_SOC_ENTITY] = soc
            if tracker:
                profile[CONF_VEHICLE_TRACKER_ENTITY] = tracker
            if refresh:
                profile[CONF_VEHICLE_REFRESH_ENTITY] = refresh

            discovered.append(profile)

        return discovered
