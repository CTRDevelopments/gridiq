"""Zero-touch Anker SOLIX V1 Smart EV Charger adapter (`anker_solix_v1` Local Modbus TCP & `ha-anker-solix` A5191)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_ANKER_SOLIX_V1,
    PHASE_SINGLE,
    PHASE_THREE,
)
from ..base import (
    ChargerCapabilities,
    ChargerIntent,
    ChargerIntentType,
    DispatchOutcome,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
)
from ..inverters.solax_modbus import resolve_select_option
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_ANKER_V1_DEDICATED_PLATFORMS: tuple[str, ...] = ("anker_solix_v1",)
_ANKER_SHARED_PLATFORMS: tuple[str, ...] = ("anker_solix",)
_ANKER_EV_PLATFORMS: tuple[str, ...] = ("anker_solix_v1", "anker_solix")

_EV_INCLUDE_TOKENS: tuple[str, ...] = (
    "ev_charger",
    "a5191",
    "solix_v1",
    "v1_ev",
    "wallbox",
    "evse",
    "charging_current",
    "max_current",
)

_SOLARBANK_EXCLUDE_TOKENS: tuple[str, ...] = (
    "solarbank",
    "power_dock",
    "smart_meter",
    "smartmeter",
    "smart_plug",
    "solix_x1",
    "battery_soc",
    "pv_",
    "solar_power",
    "grid_power",
)

_ANKER_V1_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "manual": ("manual", "fast", "plug and charge", "plug_and_charge", "standard", "charge"),
    "solar": ("solar", "eco", "surplus", "pv"),
    "stopped": ("paused", "pause", "stop", "stopped", "idle", "off"),
}


def _collect_anker_ev_candidates(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Collect Anker SOLIX V1 EV Charger entities while strictly excluding Solarbank/battery entities."""
    dedicated = collect_platform_candidates(hass, _ANKER_V1_DEDICATED_PLATFORMS)
    shared = [
        c
        for c in collect_platform_candidates(hass, _ANKER_SHARED_PLATFORMS)
        if any(
            tok in f"{c.get('entity_id', '')} {c.get('name', '')}".lower()
            for tok in _EV_INCLUDE_TOKENS
        )
        and not any(
            ex in f"{c.get('entity_id', '')} {c.get('name', '')}".lower()
            for ex in _SOLARBANK_EXCLUDE_TOKENS
        )
    ]
    return dedicated + shared


class AnkerSolixV1ChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Anker SOLIX V1 Smart EV Charger (A5191).

    Supports both:
    - Local Modbus TCP (`stomko11/ha-anker-solix-v1`) — local LAN start/stop and 6–32 A control.
    - Community `thomluther/ha-anker-solix` (A5191 MQTT/Cloud EV charger entities).
    """

    adapter_id = EV_BACKEND_ANKER_SOLIX_V1
    display_name = "Anker SOLIX V1 Smart EV Charger — Local Modbus / MQTT (Auto-Detected)"
    platforms = _ANKER_EV_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True only when dedicated `anker_solix_v1` or Anker A5191 EV entities exist."""
        return bool(_collect_anker_ev_candidates(hass))

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover Anker SOLIX V1 EV Charger entities."""
        candidates = _collect_anker_ev_candidates(hass)
        if not candidates:
            return {}

        has_three_phase = any(
            any(tok in str(c.get("entity_id", "")).lower() for tok in ("_l2", "_l3", "phase_b", "phase_c", "3_phase"))
            for c in candidates
        )
        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE if has_three_phase else PHASE_SINGLE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("charging_power", "ev_power", "power"),
            prefer=("charging_power", "ev_power", "power"),
            exclude=("max", "limit", "solar", "grid", "battery", "energy"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain=("sensor", "binary_sensor"),
            include_any=("status", "state", "plugged", "connected", "charging"),
            prefer=("charging_status", "status", "plugged"),
            prefer_domains=("sensor", "binary_sensor"),
            exclude=("online", "lock", "led", "mode", "schedule", "session", "error", "fault"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("charging", "charge", "start_stop", "enable"),
            prefer=("charging", "charge"),
            exclude=("led", "lock", "boost", "solar", "rfid", "auto"),
        )
        if sw_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        curr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_current", "charging_current", "current_limit", "charge_current", "amps"),
            prefer=("max_current", "charging_current", "current_limit"),
            exclude=("voltage", "power", "soc", "phase"),
        )
        if curr_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("charge_mode", "usage_mode", "operating_mode", "mode"),
            prefer=("charge_mode", "usage_mode", "operating_mode"),
            exclude=("phase", "led", "rfid"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

        sess_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("session_energy", "charged_energy", "charge_energy"),
            prefer=("session_energy", "charged_energy"),
            exclude=("total", "lifetime"),
            device_classes=("energy",),
        )
        if sess_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = sess_eid

        return discovered

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Apply Anker SOLIX V1 mode select + start/stop switch + live 6–32 A modulation."""
        mode_eid = str(config.get(CONF_EV_MODE_ENTITY) or "").strip()
        if mode_eid and intent.intent in (
            ChargerIntentType.START,
            ChargerIntentType.SET_CURRENT,
        ):
            opt = resolve_select_option(hass, mode_eid, _ANKER_V1_MODE_OPTIONS["manual"])
            if opt:
                try:
                    await hass.services.async_call(
                        "select",
                        "select_option",
                        {"entity_id": mode_eid, "option": opt},
                        blocking=True,
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Anker SOLIX V1 mode select skipped (%s): %s", mode_eid, err)
        elif mode_eid and intent.intent == ChargerIntentType.STOP and not config.get(CONF_EV_CHARGE_SWITCH_ENTITY):
            opt = resolve_select_option(hass, mode_eid, _ANKER_V1_MODE_OPTIONS["stopped"])
            if opt:
                await hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": mode_eid, "option": opt},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="anker_v1_stopped",
                    decision_summary=intent.reason or f"Paused Anker SOLIX V1 ({opt}).",
                )

        return await super().async_execute_intent(hass, config, intent)
