"""Kia / Hyundai / Genesis EV vehicle adapter (`Hyundai-Kia-Connect/kia_uvo`) for GridIQ."""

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
    VEHICLE_ADAPTER_KIA_HYUNDAI,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_KIA_HYUNDAI_PLATFORMS: tuple[str, ...] = (
    "kia_uvo",
    "hyundai_bluelink",
)


class KiaHyundaiVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for Kia, Hyundai & Genesis EVs via `kia_uvo`.

    Supports EV6, EV9, EV3, Niro EV, IONIQ 5, IONIQ 6, Kona Electric, and GV60/GV70.
    Respects `kia_uvo` 12V-battery-safe polling defaults (optional force-refresh only when needed).
    """

    adapter_id = VEHICLE_ADAPTER_KIA_HYUNDAI
    display_name = "Kia / Hyundai / Genesis (Kia Uvo / Bluelink — Auto-Detected)"
    platforms = _KIA_HYUNDAI_PLATFORMS

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = ("plugged", "plugged_in", "charging", "connected", "ac", "dc", "on")
    extra_unplugged_tokens = ("unplugged", "disconnected", "not_plugged", "off")
    ambiguous_state_overrides = {
        "on": VehiclePlugState.PLUGGED,
        "off": VehiclePlugState.UNPLUGGED,
    }

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all Kia / Hyundai / Genesis vehicles present in Home Assistant."""
        candidates = collect_platform_candidates(hass, _KIA_HYUNDAI_PLATFORMS)
        if not candidates:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(candidates).items():
            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=("ev_battery_plug", "plugged_in", "ev_battery_charge", "charging"),
                prefer=("ev_battery_plug", "plugged_in", "ev_battery_charge"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=("12v", "door", "hood", "trunk", "lock", "climate", "defrost", "target", "limit", "power"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("ev_battery_level", "battery_level", "soc"),
                prefer=("ev_battery_level", "battery_level"),
                exclude=("12v", "car_battery", "target", "limit", "range", "distance", "fuel"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "tracker", "kia", "hyundai", "ev6", "ioniq", "niro", "kona"),
                prefer=("location",),
            )
            refresh_btn = match_best_entity(
                dev_cands,
                domain="button",
                include_any=("force_update", "force_refresh", "update", "refresh"),
                prefer=("force_update", "force_refresh"),
            )
            if not (plugged or soc):
                continue

            name = resolve_device_name(hass, dev_id, fallback="Kia / Hyundai EV")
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
