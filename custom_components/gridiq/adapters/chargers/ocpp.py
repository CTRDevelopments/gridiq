"""Zero-touch Universal OCPP EV Charger adapter (`lbbrhzn/ocpp` — OCPP 1.6J / 2.0.1 / 2.1)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_OCPP,
    PHASE_SINGLE,
    PHASE_THREE,
)
from ..base import (
    ChargerCapabilities,
    ChargerIntent,
    ChargerIntentType,
    ChargerState,
    DispatchOutcome,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
    match_three_phase_family,
    read_str,
)
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_OCPP_PLATFORMS: tuple[str, ...] = ("ocpp",)
_ACTIVE_POWER_THRESHOLD_KW = 0.35


class OCPPChargerAdapter(BaseHAChargerAdapter):
    """Universal local EV charger adapter for Home Assistant's OCPP Central System (`lbbrhzn/ocpp`).

    Works with any OCPP 1.6J, 2.0.1, or 2.1 wallbox connected directly to Home Assistant
    (Wallbox, Easee, Zaptec, SyncEV, Alfen, ABB Terra, EVEC, CTEK, EN+ Caro/Cord, Project EV,
    Rolec, Zappi OCPP models, etc.) with zero manufacturer cloud dependency.

    Key hardware & protocol safety invariants:
    - Strictly excludes charger-level `availability` switches and `reset` buttons during discovery
      so GridIQ never marks a wallbox out-of-service or reboots it.
    - Prefers `number.*_maximum_current` (persistent & always available) over
      `number.*_session_current_limit` (transaction-scoped, unavailable when idle), falling back
      to `session_current_limit` only if `maximum_current` is absent.
    - Uses a conservative 30-second minimum interval between current-limit writes to protect
      sensitive OCPP wallbox firmware from rapid charging-profile floods.
    - Gracefully starts `switch.*_charge_control` even if a mapped `session_current_limit`
      entity is temporarily `unavailable` before the transaction begins.
    """

    adapter_id = EV_BACKEND_OCPP
    display_name = "Universal OCPP Charger — 1.6J / 2.0.1 / 2.1 (Auto-Detected, Local)"
    platforms = _OCPP_PLATFORMS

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

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose OCPP telemetry, start/stop switch, and amp-limit fields."""
        keys: list[str] = [
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
        ]
        if config.get(CONF_EV_PHASE_MODE) == PHASE_THREE:
            keys.extend([CONF_EV_POWER_L1, CONF_EV_POWER_L2, CONF_EV_POWER_L3])
        keys.extend(
            [
                CONF_EV_STATUS_ENTITY,
                CONF_EV_SESSION_ENERGY_ENTITY,
                CONF_EV_CHARGE_SWITCH_ENTITY,
                CONF_EV_CURRENT_LIMIT_ENTITY,
            ]
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover `lbbrhzn/ocpp` connector status, power, energy, charge control & current limit."""
        candidates = collect_platform_candidates(hass, _OCPP_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Active import power (prefer total active import; optionally detect 3-phase power sensors)
        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_active_import", "active_power", "power"),
            prefer=("power_active_import",),
            exclude=(
                "reactive",
                "offered",
                "export",
                "max",
                "limit",
                "l1",
                "l2",
                "l3",
                "phase",
                "soc",
                "latency",
            ),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        p_3p = match_three_phase_family(
            candidates,
            families=(("power_active_import",), ("power",)),
            exclude=("reactive", "offered", "export", "max", "limit"),
            require_power=True,
        )
        if len(p_3p) == 3:
            discovered[CONF_EV_PHASE_MODE] = PHASE_THREE
            discovered[CONF_EV_POWER_L1] = p_3p["l1"]
            discovered[CONF_EV_POWER_L2] = p_3p["l2"]
            discovered[CONF_EV_POWER_L3] = p_3p["l3"]
        else:
            discovered[CONF_EV_PHASE_MODE] = PHASE_SINGLE

        # 2. Connector Status (Available / Preparing / Charging / SuspendedEV / SuspendedEVSE / Finishing / Faulted)
        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("status_connector", "connector_status", "status"),
            prefer=("status_connector", "connector_status"),
            exclude=(
                "availability",
                "error",
                "stop",
                "reason",
                "firmware",
                "version",
                "latency",
                "heartbeat",
                "reconnect",
                "id_tag",
                "transaction",
                "grid",
            ),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        # 3. Session or cumulative active import energy register
        energy_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "energy_session",
                "session_energy",
                "energy_active_import_register",
                "energy_active_import",
            ),
            prefer=("energy_session", "session_energy", "energy_active_import_register"),
            exclude=("reactive", "export", "offered", "power", "meter_start"),
            device_classes=("energy",),
            require_energy=True,
        )
        if energy_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = energy_eid

        # 4. Start/Stop switch — strictly exclude `availability` (station disable) and `reset`!
        switch_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("charge_control", "charging_enabled", "start_stop"),
            prefer=("charge_control",),
            exclude=("availability", "reset", "unlock", "cable", "lock", "auth", "free", "eco", "solar"),
        )
        if switch_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = switch_eid

        # 5. Amp limit — prefer persistent `maximum_current` over transaction-only `session_current_limit`
        amp_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("maximum_current", "max_current", "current_limit"),
            prefer=("maximum_current",),
            exclude=("session_current_limit", "voltage", "power", "offered", "min", "cable"),
        ) or match_best_entity(
            candidates,
            domain="number",
            include_any=("session_current_limit",),
            exclude=("voltage", "power", "offered", "min", "cable"),
        )
        if amp_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = amp_eid

        return discovered

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Handle OCPP-specific `Reserved` and `Unavailable` states alongside standard base parsing."""
        low = raw_status.strip().lower()
        is_drawing = power_kw >= _ACTIVE_POWER_THRESHOLD_KW
        if low == "reserved":
            if is_drawing:
                return ChargerState.CHARGING, raw_status.strip(), True, True
            return ChargerState.CONNECTED_IDLE, raw_status.strip(), True, False
        if low in ("unavailable", "offline"):
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.UNKNOWN, raw_status.strip(), False, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute GridIQ charger intents safely across OCPP `charge_control` & current limit entities."""
        if intent.intent == ChargerIntentType.START:
            curr_eid = config.get(CONF_EV_CURRENT_LIMIT_ENTITY)
            if curr_eid and "session_current_limit" in str(curr_eid).lower():
                # `session_current_limit` is often unavailable before the transaction starts;
                # start charging via `charge_control` cleanly instead of blocking on the number write.
                curr_state = read_str(hass, curr_eid, "")
                if not curr_state:
                    sw_ok, _ = await self._async_set_charge_switch(
                        hass, config, True, force_write=intent.force_switch_write
                    )
                    return DispatchOutcome(
                        applied=sw_ok,
                        reason_code="charge_started" if sw_ok else "start_failed",
                        decision_summary=intent.reason
                        or f"OCPP charge started ({intent.target_amps}A deferred until session active).",
                        details={
                            "target_amps": intent.target_amps,
                            "session_limit_deferred": True,
                        },
                    )
        return await super().async_execute_intent(hass, config, intent)
