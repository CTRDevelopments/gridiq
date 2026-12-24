"""Škoda EV vehicle adapter (Official HA Škoda & MySkoda) for GridIQ."""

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
    VEHICLE_ADAPTER_SKODA,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

# Official HA Core integration (`skoda`) + community `myskoda` & legacy `skodaconnect`
_SKODA_PLATFORMS: tuple[str, ...] = (
    "skoda",
    "myskoda",
    "skodaconnect",
)


class SkodaVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Škoda EVs & PHEVs (Enyaq, Elroq, Superb iV, Octavia iV).

    Supports both Home Assistant's official Core Škoda integration (`skoda`, B2C public API)
    and legacy/community MySkoda integrations (`myskoda` / `skodaconnect`).
    Polls the Škoda cloud without waking the car (`supports_wake=False`) while GridIQ
    manages wallbox power and reads live SoC, plug status, and GPS location.
    """

    adapter_id = VEHICLE_ADAPTER_SKODA
    display_name = "Škoda (Official Škoda / MySkoda — Auto-Detected)"
    platforms = _SKODA_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    # 32A supports 7.4 kW single-phase UK charging; 11 kW 3-phase Enyaq/Elroq self-limits to 16A/phase
    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "ready_for_charging",
        "readyforcharging",
        "charging",
        "conserving",
        "conservation",
        "charging_interrupted",
        "charginginterrupted",
        "charging_completed",
        "charge_purpose_reached",
        "connected",
        "plugged",
        "plugged_in",
    )
    extra_unplugged_tokens = (
        "not_ready_for_charging",
        "notreadyforcharging",
        "no_cable",
        "nocable",
        "disconnected",
        "unplugged",
        "off",
    )
    ambiguous_state_overrides = {
        "ready_for_charging": VehiclePlugState.PLUGGED,
        "readyforcharging": VehiclePlugState.PLUGGED,
        "conserving": VehiclePlugState.PLUGGED,
        "conservation": VehiclePlugState.PLUGGED,
        "charging_interrupted": VehiclePlugState.PLUGGED,
        "charginginterrupted": VehiclePlugState.PLUGGED,
        "not_ready_for_charging": VehiclePlugState.UNPLUGGED,
        "notreadyforcharging": VehiclePlugState.UNPLUGGED,
        "no_cable": VehiclePlugState.UNPLUGGED,
        "nocable": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Official Škoda & MySkoda vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _SKODA_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []

        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            # Prefer binary_sensor.*_charger_connected (device_class: plug); strictly exclude charger_lock!
            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=(
                    "charger_connected",
                    "plug_connected",
                    "plugged_in",
                    "charge_cable",
                    "charging_state",
                    "charging_status",
                    "plug_state",
                ),
                prefer=(
                    "charger_connected",
                    "plug_connected",
                    "plugged_in",
                    "charging_state",
                    "charging_status",
                ),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=(
                    "lock",
                    "door",
                    "window",
                    "sunroof",
                    "bonnet",
                    "trunk",
                    "flap",
                    "protection",
                    "reachable",
                    "motion",
                    "light",
                    "target",
                    "limit",
                    "power",
                    "rate",
                    "time",
                    "remaining",
                    "type",
                    "mode",
                    "care",
                ),
                device_classes=("plug",),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=(
                    "battery_percentage",
                    "battery_level",
                    "state_of_charge",
                    "battery_soc",
                    "soc",
                ),
                prefer=(
                    "battery_percentage",
                    "battery_level",
                    "state_of_charge",
                    "soc",
                ),
                exclude=(
                    "target",
                    "limit",
                    "range",
                    "power",
                    "rate",
                    "time",
                    "remaining",
                    "protection",
                    "voltage",
                    "health",
                    "soh",
                    "temp",
                    "12v",
                    "aux",
                    "fuel",
                    "gas",
                    "adblue",
                    "consumption",
                ),
                device_classes=("battery",),
            )
            if not plugged and not soc:
                continue

            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("device_tracker", "position", "location", "skoda", "enyaq", "elroq"),
                prefer=("position", "location", "device_tracker"),
                exclude=("destination", "route"),
            )
            refresh = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("refresh", "update", "poll"),
                prefer=("refresh", "update"),
                exclude=("software", "firmware", "token", "auth"),
            )

            profile: dict[str, Any] = {
                CONF_VEHICLE_ADAPTER: self.adapter_id,
                CONF_VEHICLE_NAME: resolve_device_name(hass, dev_id, "Škoda EV"),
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
