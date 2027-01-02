"""MG / SAIC EV vehicle adapter (`saic-python-mqtt-gateway`) for GridIQ."""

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
    VEHICLE_ADAPTER_MG_SAIC,
    BaseHAVehicleAdapter,
    group_candidates_by_device,
)

_MG_SAIC_PLATFORMS: tuple[str, ...] = ("saic_mqtt", "saic", "mqtt")
_MG_BRAND_TOKENS: tuple[str, ...] = ("saic", "mg4", "mg5", "mg_zs", "mgzs", "mg_ev", "mgev", "cyberster", "lsj")


class MGSAICVehicleAdapter(BaseHAVehicleAdapter):
    """Vehicle adapter for MG4, MG5, MG ZS EV & Cyberster via SAIC MQTT Gateway."""

    adapter_id = VEHICLE_ADAPTER_MG_SAIC
    display_name = "MG / SAIC (SAIC MQTT Gateway — Auto-Detected)"
    platforms = ("saic_mqtt", "saic")

    capabilities = VehicleCapabilities(
        supports_wake=False,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps = 32
    default_control_mode = EV_CONTROL_GRIDIQ

    extra_plugged_tokens = ("on", "true", "plugged", "connected", "charging")
    extra_unplugged_tokens = ("off", "false", "unplugged", "disconnected")
    ambiguous_state_overrides = {
        "on": VehiclePlugState.PLUGGED,
        "off": VehiclePlugState.UNPLUGGED,
    }

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True when SAIC/MG MQTT Gateway vehicle entities exist in HA."""
        return bool(self.discover(hass))

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover MG / SAIC EV devices exposed by SAIC MQTT Gateway."""
        all_cands = collect_platform_candidates(hass, _MG_SAIC_PLATFORMS)
        if not all_cands:
            return []

        discovered: list[dict[str, Any]] = []
        for dev_id, dev_cands in group_candidates_by_device(all_cands).items():
            # For generic `mqtt` platform, strictly filter to SAIC/MG device or entity signatures
            dev_name = resolve_device_name(hass, dev_id, fallback="")
            blob = f"{dev_name} " + " ".join(
                f"{c.get('entity_id', '')} {c.get('name', '')} {c.get('platform', '')}"
                for c in dev_cands
            )
            low_blob = blob.lower()
            is_saic_platform = any(
                str(c.get("platform") or "").lower() in ("saic_mqtt", "saic")
                for c in dev_cands
            )
            if not is_saic_platform and not any(tok in low_blob for tok in _MG_BRAND_TOKENS):
                continue

            plugged = match_best_entity(
                dev_cands,
                domain=("binary_sensor", "sensor"),
                include_any=("charger_connected", "battery_charging", "plugged", "charging"),
                prefer=("charger_connected", "battery_charging"),
                prefer_domains=("binary_sensor", "sensor"),
                exclude=("power", "current", "voltage", "target", "limit", "mode", "schedule", "door", "lock"),
            )
            soc = match_best_entity(
                dev_cands,
                domain="sensor",
                include_any=("_soc", "battery_soc", "state_of_charge", "battery_level"),
                prefer=("_soc", "battery_soc"),
                exclude=("target", "12v", "auxiliary", "aux", "range", "soh", "health", "kwh"),
                device_classes=("battery",),
            )
            tracker = match_best_entity(
                dev_cands,
                domain="device_tracker",
                include_any=("location", "position", "tracker", "mg", "saic"),
                prefer=("location", "position"),
            )
            refresh_btn = match_best_entity(
                dev_cands,
                domain=("button", "switch"),
                include_any=("refresh", "force_refresh", "gateway_refresh"),
                prefer=("refresh",),
            )
            if not (plugged or soc):
                continue

            name = dev_name or "MG4 EV"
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
