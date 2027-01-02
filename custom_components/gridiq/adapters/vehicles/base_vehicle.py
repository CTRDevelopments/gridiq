"""Reusable Home Assistant EV vehicle adapter base class."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    DEFAULT_EV_TARGET_SOC,
    EV_CONTROL_GRIDIQ,
)
from ..base import (
    BaseVehicleAdapter,
    VehicleCapabilities,
    VehicleLocationState,
    VehiclePlugState,
    VehicleTelemetry,
)
from ..discovery import (
    log_unknown_state_once,
    parse_csv_tokens,
    read_float,
    read_str,
)

_LOGGER = logging.getLogger(__name__)

# Additive vehicle adapter IDs (also exported in const.py)
VEHICLE_ADAPTER_TESLA = "tesla"
VEHICLE_ADAPTER_PORSCHE = "porsche"
VEHICLE_ADAPTER_MINI_BMW = "mini_bmw"
VEHICLE_ADAPTER_AUDI = "audi"
VEHICLE_ADAPTER_SKODA = "skoda"
VEHICLE_ADAPTER_KIA_HYUNDAI = "kia_hyundai"
VEHICLE_ADAPTER_VW_ID = "vw_id"
VEHICLE_ADAPTER_RENAULT = "renault"
VEHICLE_ADAPTER_VOLVO = "volvo"
VEHICLE_ADAPTER_POLESTAR = "polestar"
VEHICLE_ADAPTER_MG_SAIC = "mg_saic"
VEHICLE_ADAPTER_GENERIC = "generic_ev"

# Normalized per-vehicle config keys (used by adapters, ev_engine, and future subentries)
CONF_VEHICLE_ID = "vehicle_id"
CONF_VEHICLE_ADAPTER = "vehicle_adapter"
CONF_VEHICLE_NAME = "vehicle_name"
CONF_VEHICLE_CONTROL = "vehicle_control_mode"
CONF_VEHICLE_PLUGGED_ENTITY = "vehicle_plugged_entity"
CONF_VEHICLE_SOC_ENTITY = "vehicle_soc_entity"
CONF_VEHICLE_TRACKER_ENTITY = "vehicle_tracker_entity"
CONF_VEHICLE_WAKE_ENTITY = "vehicle_wake_entity"
CONF_VEHICLE_REFRESH_ENTITY = "vehicle_refresh_entity"
CONF_VEHICLE_MAX_AMPS = "vehicle_max_amps"
CONF_VEHICLE_PLUGGED_STATES = "vehicle_plugged_states"
CONF_VEHICLE_UNPLUGGED_STATES = "vehicle_unplugged_states"

_AMBIGUOUS_RAW_STATES: tuple[str, ...] = (
    "not_charging",
    "not charging",
    "idle",
    "standby",
)

_UNPLUGGED_EXACT: tuple[str, ...] = (
    "disconnected",
    "unplugged",
    "not_plugged",
    "not plugged",
    "not_plugged_in",
    "not plugged in",
    "not_connected",
    "not connected",
    "no_cable",
    "no cable",
    "no_vehicle",
    "no vehicle",
    "awaiting_plug",
    "not_ready",
    "not ready",
    "notreadyforcharging",
    "off",
    "false",
    "0",
    "none",
)

_UNPLUGGED_SUBSTRINGS: tuple[str, ...] = (
    "disconnect",
    "unplug",
    "not_plug",
    "not plug",
    "no_cable",
    "no cable",
    "not_connect",
    "not connect",
    "not_ready",
    "not ready",
    "notready",
)

_PLUGGED_EXACT: tuple[str, ...] = (
    "connected",
    "plugged",
    "plugged_in",
    "plugged in",
    "charging",
    "charged",
    "complete",
    "completed",
    "finished",
    "finishing",
    "ready",
    "readyforcharging",
    "waiting",
    "paused",
    "stopped",
    "scheduled",
    "initializing",
    "initialising",
    "init",
    "conservation",
    "conditioning",
    "suspended",
    "delayed",
    "low_soc",
    "low soc",
    "starting",
    "discharging",
    "active",
    "on",
    "true",
    "1",
)

_PLUGGED_SUBSTRINGS: tuple[str, ...] = (
    "charg",
    "plug",
    "connect",
    "ready",
    "wait",
    "pause",
    "schedul",
    "complet",
    "initializ",
    "initialis",
    "conserv",
    "condition",
    "suspend",
    "finish",
    "delay",
    "timer",
    "hold",
)


def group_candidates_by_device(
    candidates: list[dict[str, Any]],
) -> dict[str | None, list[dict[str, Any]]]:
    """Group Entity Registry candidates by device_id to support multi-car households."""
    grouped: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
    for item in candidates:
        grouped[item.get("device_id")].append(item)
    return dict(grouped)


class BaseHAVehicleAdapter(BaseVehicleAdapter):
    """Base adapter for EV vehicle integrations exposed via Home Assistant entities."""

    capabilities = VehicleCapabilities(
        supports_wake=True,
        supports_force_refresh=True,
        wake_settle_s=0.0,
        supports_custom_state_lists=True,
    )

    default_max_amps: int = 16
    default_control_mode: str = EV_CONTROL_GRIDIQ

    # Subclasses can declare brand-specific state overrides for exact/ambiguous strings
    ambiguous_state_overrides: dict[str, VehiclePlugState] = {}
    extra_plugged_tokens: tuple[str, ...] = ()
    extra_unplugged_tokens: tuple[str, ...] = ()

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow keys for a vehicle slot."""
        keys: list[str] = [
            CONF_VEHICLE_NAME,
            CONF_VEHICLE_CONTROL,
            CONF_VEHICLE_PLUGGED_ENTITY,
            CONF_VEHICLE_SOC_ENTITY,
            CONF_VEHICLE_TRACKER_ENTITY,
        ]
        if self.capabilities.supports_wake:
            keys.append(CONF_VEHICLE_WAKE_ENTITY)
        if self.capabilities.supports_force_refresh:
            keys.append(CONF_VEHICLE_REFRESH_ENTITY)
        keys.append(CONF_VEHICLE_MAX_AMPS)
        if self.capabilities.supports_custom_state_lists:
            keys.extend((CONF_VEHICLE_PLUGGED_STATES, CONF_VEHICLE_UNPLUGGED_STATES))
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Return discovered vehicle dicts; brand subclasses override with strict rules."""
        return []

    def parse_plug_state(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        raw_state: str | None,
        *,
        custom_plugged: tuple[str, ...] = (),
        custom_unplugged: tuple[str, ...] = (),
    ) -> VehiclePlugState:
        """Normalize binary_sensor or text/enum vehicle plug state with diagnostics."""
        if raw_state is None:
            return VehiclePlugState.UNKNOWN
        norm = str(raw_state).strip().lower()
        if not norm or norm in ("unknown", "unavailable"):
            return VehiclePlugState.UNKNOWN

        # 1. User-supplied custom state overrides take highest priority
        if custom_unplugged and norm in custom_unplugged:
            return VehiclePlugState.UNPLUGGED
        if custom_plugged and norm in custom_plugged:
            return VehiclePlugState.PLUGGED

        # 2. Brand-specific exact overrides (resolves cross-brand ambiguous words)
        if norm in self.ambiguous_state_overrides:
            return self.ambiguous_state_overrides[norm]

        # 3. Brand-specific token lists
        if self.extra_unplugged_tokens and norm in self.extra_unplugged_tokens:
            return VehiclePlugState.UNPLUGGED
        if self.extra_plugged_tokens and norm in self.extra_plugged_tokens:
            return VehiclePlugState.PLUGGED

        # 4. Prevent ambiguous strings like 'not_charging' from matching 'charg' substring
        if norm in _AMBIGUOUS_RAW_STATES:
            log_unknown_state_once(hass, entity_id, raw_state, context="vehicle_plug")
            return VehiclePlugState.UNKNOWN

        # 5. Universal disconnected tokens (evaluated before connected)
        if norm in _UNPLUGGED_EXACT or any(
            tok in norm for tok in _UNPLUGGED_SUBSTRINGS
        ):
            return VehiclePlugState.UNPLUGGED

        # 6. Universal connected tokens
        if norm in _PLUGGED_EXACT or any(tok in norm for tok in _PLUGGED_SUBSTRINGS):
            return VehiclePlugState.PLUGGED

        # 7. Unrecognized state: log once (deduplicated, with enum options if available)
        log_unknown_state_once(hass, entity_id, raw_state, context="vehicle_plug")
        return VehiclePlugState.UNKNOWN

    def read_location_state(
        self, hass: HomeAssistant, tracker_eid: str | None
    ) -> VehicleLocationState:
        """Read canonical HOME / AWAY / UNKNOWN presence from a device_tracker."""
        raw = read_str(hass, tracker_eid, "").lower()
        if not raw:
            return VehicleLocationState.UNKNOWN
        if raw == "home":
            return VehicleLocationState.HOME
        return VehicleLocationState.AWAY

    def read_telemetry(
        self,
        hass: HomeAssistant,
        vehicle_cfg: dict[str, Any],
        target_soc_pct: float = DEFAULT_EV_TARGET_SOC,
    ) -> VehicleTelemetry:
        """Read normalized plug state, SoC, geofence veto, and refresh capabilities."""
        vid = str(vehicle_cfg.get(CONF_VEHICLE_ID) or "ev1")
        name = str(vehicle_cfg.get(CONF_VEHICLE_NAME) or "").strip() or vid.upper()
        control_mode = str(
            vehicle_cfg.get(CONF_VEHICLE_CONTROL) or self.default_control_mode
        )

        plug_eid = vehicle_cfg.get(CONF_VEHICLE_PLUGGED_ENTITY)
        soc_eid = vehicle_cfg.get(CONF_VEHICLE_SOC_ENTITY)
        trk_eid = vehicle_cfg.get(CONF_VEHICLE_TRACKER_ENTITY)
        wake_eid = vehicle_cfg.get(CONF_VEHICLE_WAKE_ENTITY)
        ref_eid = vehicle_cfg.get(CONF_VEHICLE_REFRESH_ENTITY)

        custom_plugged = parse_csv_tokens(vehicle_cfg.get(CONF_VEHICLE_PLUGGED_STATES))
        custom_unplugged = parse_csv_tokens(
            vehicle_cfg.get(CONF_VEHICLE_UNPLUGGED_STATES)
        )

        plug_st = hass.states.get(plug_eid) if plug_eid else None
        raw_plug = (
            str(plug_st.state).strip()
            if (plug_st is not None and plug_st.state not in (None, ""))
            else None
        )
        plug_changed_ts = (
            plug_st.last_changed.timestamp()
            if (plug_st is not None and plug_st.last_changed is not None)
            else 0.0
        )

        parsed_plug = self.parse_plug_state(
            hass,
            plug_eid,
            raw_plug,
            custom_plugged=custom_plugged,
            custom_unplugged=custom_unplugged,
        )
        location_state = self.read_location_state(hass, trk_eid)

        # Hard geofence veto: a car confirmed Away cannot be plugged into the home charger
        stale_away_veto = bool(
            parsed_plug == VehiclePlugState.PLUGGED
            and location_state == VehicleLocationState.AWAY
        )
        effective_plug = (
            VehiclePlugState.UNPLUGGED
            if location_state == VehicleLocationState.AWAY
            else parsed_plug
        )

        soc_raw = read_float(hass, soc_eid)
        soc_pct = (
            round(max(0.0, min(100.0, soc_raw)), 1) if soc_raw is not None else None
        )

        try:
            raw_amps = int(vehicle_cfg.get(CONF_VEHICLE_MAX_AMPS) or self.default_max_amps)
        except (ValueError, TypeError):
            raw_amps = self.default_max_amps
        max_amps = max(DEFAULT_EV_MIN_AMPS, min(DEFAULT_EV_MAX_AMPS, raw_amps))

        return VehicleTelemetry(
            vehicle_id=vid,
            name=name,
            adapter_id=self.adapter_id,
            control_mode=control_mode,
            max_amps=max_amps,
            plug_state=effective_plug,
            raw_plug_state=raw_plug,
            plug_last_changed_ts=plug_changed_ts,
            location_state=location_state,
            stale_away_veto=stale_away_veto,
            soc_pct=soc_pct,
            target_soc_pct=round(float(target_soc_pct), 0),
            has_wake=bool(wake_eid),
            has_refresh=bool(ref_eid),
        )

    async def _async_press_button(
        self, hass: HomeAssistant, entity_id: str | None
    ) -> bool:
        """Press a Home Assistant button entity safely."""
        if not entity_id or not hass.services.has_service("button", "press"):
            return False
        try:
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": entity_id},
                blocking=True,
            )
            return True
        except Exception as err:
            _LOGGER.warning(
                "GridIQ failed pressing vehicle button %s: %s", entity_id, err
            )
            return False

    async def async_wake_and_refresh(
        self,
        hass: HomeAssistant,
        vehicle_cfg: dict[str, Any],
        *,
        reason: str = "manual",
    ) -> bool:
        """Wake the vehicle (if configured), wait for modem settle, then force-refresh."""
        name = str(vehicle_cfg.get(CONF_VEHICLE_NAME) or "EV").strip()
        wake_eid = vehicle_cfg.get(CONF_VEHICLE_WAKE_ENTITY)
        ref_eid = vehicle_cfg.get(CONF_VEHICLE_REFRESH_ENTITY)

        if not wake_eid and not ref_eid:
            return False

        any_pressed = False
        if wake_eid:
            _LOGGER.info(
                "GridIQ EV (%s): waking %s via %s", reason, name, wake_eid
            )
            woke = await self._async_press_button(hass, wake_eid)
            any_pressed = any_pressed or woke
            if ref_eid and self.capabilities.wake_settle_s > 0:
                await asyncio.sleep(self.capabilities.wake_settle_s)

        if ref_eid:
            _LOGGER.info(
                "GridIQ EV (%s): refreshing %s via %s", reason, name, ref_eid
            )
            refreshed = await self._async_press_button(hass, ref_eid)
            any_pressed = any_pressed or refreshed

        return any_pressed
