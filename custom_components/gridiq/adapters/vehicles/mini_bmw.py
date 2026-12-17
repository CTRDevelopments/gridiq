"""MINI & BMW CarData vehicle adapter (BavarianData / BimmerData Streamline / BMW CarData)."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ...const import EV_CONTROL_GRIDIQ
from ..base import VehicleCapabilities, VehiclePlugState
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
    VEHICLE_ADAPTER_MINI_BMW,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

# Active BMW/MINI CarData integrations in Home Assistant Marketplace (plus legacy fallback)
_MINI_BMW_PLATFORMS: tuple[str, ...] = (
    "bavariandata",
    "cardata",
    "bmw_cardata",
    "bmw_connected_drive",
)

# Account / hub devices exposed by CarData integrations that are not actual vehicles
_ACCOUNT_ONLY_TOKENS: tuple[str, ...] = (
    "stream_connection_status",
    "mapped_vehicles",
    "api_quota",
    "quota_remaining",
    "requests_remaining",
)


class MiniBMWVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for MINI & BMW EVs/PHEVs via BMW CarData (read-only telemetry stream).

    BMW Group replaced legacy ConnectedDrive polling with BMW CarData (live MQTT stream +
    50-call/day REST fallback). CarData is read-only by design, so GridIQ disables vehicle
    wake commands (`supports_wake=False`) and drives charging exclusively through the wallbox
    while reading live SoC, plug status, and GPS location from CarData entities.
    """

    adapter_id = VEHICLE_ADAPTER_MINI_BMW
    display_name = "MINI / BMW (CarData — BavarianData / BimmerData)"
    platforms = _MINI_BMW_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    # 32A supports 7.4 kW single-phase MINI Cooper SE / Aceman; 3-phase 11 kW vehicles self-limit to 16A/phase
    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = (
        "chargingactive",
        "charging_active",
        "chargingpaused",
        "charging_paused",
        "chargingended",
        "charging_ended",
        "chargingerror",
        "charging_error",
        "finished_fully_charged",
        "finished_not_full",
        "targetreached",
        "target_reached",
        "waiting_for_charging",
        "waitingforcharging",
        "initialization",
        "initialisation",
        "plugged_in",
        "pluggedin",
        "connected_not_charging",
        "charge_cable_connected",
        "plugged_in_not_charging",
    )
    extra_unplugged_tokens = (
        "nocharging",
        "no_charging",
        "not_connected",
        "notconnected",
        "disconnected",
        "unplugged",
        "no_plug",
        "invalid",
    )
    ambiguous_state_overrides = {
        "plugged_in_not_charging": VehiclePlugState.PLUGGED,
        "connected_not_charging": VehiclePlugState.PLUGGED,
        "waiting_for_charging": VehiclePlugState.PLUGGED,
        "waitingforcharging": VehiclePlugState.PLUGGED,
    }

    def _is_account_hub_device(self, dev_candidates: list[dict[str, Any]]) -> bool:
        """Exclude BavarianData / CarData account status devices with no vehicle sensors."""
        has_acct_marker = any(
            has_token(item["blob"], tok)
            for item in dev_candidates
            for tok in _ACCOUNT_ONLY_TOKENS
        )
        has_veh_marker = any(
            has_token(item["blob"], tok)
            for item in dev_candidates
            for tok in ("battery", "soc", "charging", "plug", "odometer", "mileage")
        )
        return has_acct_marker and not has_veh_marker

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all MINI & BMW CarData vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _MINI_BMW_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []

        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            if self._is_account_hub_device(dev_cands):
                continue

            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=(
                    "plug",
                    "charging_status",
                    "charging_state",
                    "charging_active",
                    "charge_cable",
                    "connector",
                    "charger",
                ),
                prefer=("plug", "charge_cable", "charging_status", "charging_state"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=(
                    "door",
                    "window",
                    "sunroof",
                    "lock",
                    "flap",
                    "target",
                    "rate",
                    "power",
                    "current",
                    "voltage",
                    "cost",
                    "history",
                    "session",
                    "mode",
                    "method",
                    "timer",
                    "time",
                    "remaining",
                ),
                device_classes=("plug",),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=(
                    "charging_level_hv",
                    "state_of_charge",
                    "battery_level",
                    "predicted_soc",
                    "extrapolated_soc",
                    "hv_soc",
                    "battery",
                    "soc",
                ),
                prefer=(
                    "charging_level_hv",
                    "state_of_charge",
                    "battery_level",
                    "predicted_soc",
                    "extrapolated_soc",
                    "soc",
                ),
                exclude=(
                    "energy_content",
                    "max_energy",
                    "maximum_battery",
                    "range",
                    "target",
                    "limit",
                    "charging",
                    "status",
                    "voltage",
                    "health",
                    "soh",
                    "temp",
                    "capacity",
                    "12v",
                    "aux",
                    "fuel",
                    "petrol",
                    "cost",
                    "consumption",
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
                    "position",
                    "tracker",
                    "mini",
                    "cooper",
                    "aceman",
                    "countryman",
                    "bmw",
                ),
                prefer=("location", "position"),
                exclude=("destination", "route"),
            )
            refresh = match_best_entity(
                dev_cands,
                domain="button",
                include_any=(
                    "refresh_rest",
                    "fetch_telematic",
                    "force_update",
                    "refresh",
                    "poll",
                ),
                prefer=("refresh_rest", "fetch_telematic", "refresh"),
                exclude=("software", "firmware", "token", "auth"),
            )

            profile: dict[str, Any] = {
                CONF_VEHICLE_ADAPTER: self.adapter_id,
                CONF_VEHICLE_NAME: resolve_device_name(hass, dev_id, "MINI / BMW"),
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
