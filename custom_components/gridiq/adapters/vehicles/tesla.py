"""Tesla vehicle adapter (Tesla Custom / Fleet / Teslemetry / Tessie) for GridIQ."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ...const import EV_CONTROL_GRIDIQ, EV_CONTROL_OCTOPUS_IOG
from ..base import VehicleCapabilities, VehiclePlugState, has_any_platform
from ..discovery import (
    collect_platform_candidates,
    has_token,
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
    VEHICLE_ADAPTER_TESLA,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_TESLA_PLATFORMS: tuple[str, ...] = (
    "tesla_custom",
    "tesla_fleet",
    "teslemetry",
    "tessie",
)
_OCTOPUS_PLATFORMS: tuple[str, ...] = ("octopus_energy",)
_NON_VEHICLE_TOKENS: tuple[str, ...] = (
    "powerwall",
    "wall_connector",
    "energy_site",
    "backup_reserve",
    "grid_power",
    "solar_power",
    "storm_watch",
)


class TeslaVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Tesla integrations with Wake + 30s modem settle + Refresh."""

    adapter_id = VEHICLE_ADAPTER_TESLA
    display_name = "Tesla (Custom / Fleet / Teslemetry / Tessie)"
    platforms = _TESLA_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=True,
        supports_force_refresh=True,
        wake_settle_s=30.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 16
    default_control_mode = EV_CONTROL_OCTOPUS_IOG

    # Tesla reports 'NoPower' when plugged into an unpowered / paused EV charger
    ambiguous_state_overrides = {
        "nopower": VehiclePlugState.PLUGGED,
        "no_power": VehiclePlugState.PLUGGED,
        "no power": VehiclePlugState.PLUGGED,
    }

    def _is_energy_site_device(self, dev_candidates: list[dict[str, Any]]) -> bool:
        """Exclude Tesla Powerwall, Wall Connector, and Energy Site devices."""
        return any(
            has_token(item["blob"], tok)
            for item in dev_candidates
            for tok in _NON_VEHICLE_TOKENS
        )

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Tesla vehicle devices present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _TESLA_PLATFORMS)
        if not candidates:
            return []

        default_control = (
            EV_CONTROL_OCTOPUS_IOG
            if has_any_platform(hass, _OCTOPUS_PLATFORMS)
            else EV_CONTROL_GRIDIQ
        )
        discovered: list[dict[str, Any]] = []

        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            if self._is_energy_site_device(dev_cands):
                continue

            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=(
                    "charge_cable",
                    "plugged_in",
                    "charger",
                    "charging_state",
                    "charging_status",
                ),
                prefer=("charge_cable", "plugged", "charger"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=(
                    "door",
                    "lock",
                    "heater",
                    "flap",
                    "port",
                    "switch",
                    "power",
                    "current",
                    "voltage",
                    "limit",
                    "rate",
                ),
                device_classes=("plug",),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("battery_level", "battery", "soc", "state_of_charge"),
                prefer=("battery_level", "battery"),
                exclude=(
                    "range",
                    "usable",
                    "heater",
                    "limit",
                    "target",
                    "charging",
                    "power",
                ),
                device_classes=("battery",),
            )
            if not plugged and not soc:
                continue

            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "tracker", "tesla", "model"),
                prefer=("location",),
                exclude=("destination", "route", "origin"),
            )
            wake = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("wake_up", "wake up", "wake"),
                prefer=("wake_up", "wake"),
                exclude=("software", "update", "sentry", "horn", "flash"),
            )
            refresh = match_best_entity(
                dev_cands,
                domain="button",
                include_any=(
                    "force_data_update",
                    "force data update",
                    "force_update",
                    "update_data",
                    "refresh",
                    "poll",
                ),
                prefer=("force_data_update", "force_update", "refresh"),
                exclude=("software", "firmware"),
            )

            profile: dict[str, Any] = {
                CONF_VEHICLE_ADAPTER: self.adapter_id,
                CONF_VEHICLE_NAME: resolve_device_name(hass, dev_id, "Tesla"),
                CONF_VEHICLE_CONTROL: default_control,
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
