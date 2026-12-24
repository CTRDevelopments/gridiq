"""Zero-touch myenergi Zappi EV Charger adapter (`CJNE/ha-myenergi`, cloud API)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_MYENERGI_ZAPPI,
    PHASE_SINGLE,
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
    read_str,
)
from ..inverters.solax_modbus import resolve_select_option
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_MYENERGI_PLATFORMS: tuple[str, ...] = ("myenergi",)

_ZAPPI_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "fast": ("fast", "boost"),
    "eco_plus": ("eco+", "eco plus", "ecoplus"),
    "eco": ("eco",),
    "stopped": ("stopped", "stop"),
}


def _is_zappi_candidate(cand: dict[str, Any]) -> bool:
    """Return True if a `myenergi` candidate belongs to a Zappi (strictly excluding Eddi/Harvi/Libbi)."""
    blob = f"{cand.get('entity_id', '')} {cand.get('friendly_name', '')}".lower()
    if any(other in blob for other in ("eddi", "harvi", "libbi")):
        return False
    return "zappi" in blob


class MyenergiZappiChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for myenergi Zappi (v2 / v2.1) via `CJNE/ha-myenergi`.

    Uses `select.*_charge_mode` (`Stopped`, `Fast`, `Eco`, `Eco+`), `sensor.*_plug_status`
    (`EV Connected`, `Waiting for EV`, `Charging`, `EV Disconnected`), `sensor.*_status`
    (`Paused`, `Charging`, `Boosting`, `Completed`), and internal CT power / session energy.

    Because Zappi does not expose a live amp slider, `supports_current_modulation` is False:
    - `START` defaults to `Fast` (full power during GridIQ-scheduled cheap/free windows).
    - `STOP` selects `Stopped` and cancels any active manual boost via `myenergi.myenergi_stop_boost`.
    - Enforces a 30-second minimum write interval for myenergi cloud rate-limit hygiene.
    """

    adapter_id = EV_BACKEND_MYENERGI_ZAPPI
    display_name = "myenergi Zappi EV Charger — Fast / Eco+ / Stop (Auto-Detected)"
    platforms = _MYENERGI_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=False,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def is_available(self, hass: HomeAssistant) -> bool:
        """Detect Zappi strictly (returns False on Eddi-only or Harvi-only myenergi hubs)."""
        cands = collect_platform_candidates(hass, _MYENERGI_PLATFORMS)
        return any(_is_zappi_candidate(c) for c in cands)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose Zappi telemetry and mode-select control fields."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover myenergi Zappi entities (strictly ignoring Eddi/Harvi/Libbi)."""
        raw_cands = collect_platform_candidates(hass, _MYENERGI_PLATFORMS)
        candidates = [c for c in raw_cands if _is_zappi_candidate(c)]
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_SINGLE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("power_charging", "power_ct_internal_load", "internal_load", "charging_power", "power"),
            prefer=("power_charging", "power_ct_internal_load"),
            exclude=("grid", "generation", "solar", "home", "export", "import", "ct_grid", "eddi", "harvi", "libbi"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("plug_status", "charger_status", "status"),
            prefer=("plug_status", "charger_status"),
            exclude=("lock", "pin", "online", "phase", "green", "priority", "mode"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("charge_mode", "mode"),
            prefer=("charge_mode",),
            exclude=("phase", "priority", "eddi", "libbi"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

        energy_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("charge_added_session", "session_energy", "energy_used_today", "energy_charged"),
            prefer=("charge_added_session", "session_energy"),
            exclude=("grid", "export", "import", "green", "generated", "diverted"),
            device_classes=("energy",),
            require_energy=True,
        )
        if energy_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = energy_eid

        return discovered

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Parse Zappi plug_status & charger_status states cleanly."""
        norm_raw = (raw_status or "").strip()
        if norm_raw:
            norm = norm_raw.lower().replace("_", " ")
            if norm in ("ev disconnected", "disconnected", "unplugged"):
                return ChargerState.DISCONNECTED, "EV Disconnected", False, False
            if norm in ("charging", "boosting"):
                return ChargerState.CHARGING, norm_raw, True, True
            if norm in ("completed", "complete", "finished"):
                return ChargerState.CHARGED, "Completed", True, False
            if norm in ("ev connected", "waiting for ev", "paused", "connected", "waiting for surplus"):
                if power_kw > 0.35:
                    return ChargerState.CHARGING, "Charging", True, True
                return ChargerState.CONNECTED_IDLE, norm_raw, True, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return bool(config.get(CONF_EV_MODE_ENTITY))

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute ChargerIntent via Zappi `select.*_charge_mode` (START -> Fast, STOP -> Stopped)."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_display_lock",
                decision_summary="Display lock is not supported by myenergi Zappi.",
            )

        if intent.intent == ChargerIntentType.SET_CURRENT:
            return DispatchOutcome(
                applied=True,
                reason_code="zappi_fixed_rate",
                decision_summary="myenergi Zappi does not expose live amp stepping (managed via Fast / Stopped).",
            )

        mode_eid = str(config.get(CONF_EV_MODE_ENTITY) or "").strip()
        if not mode_eid:
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary="Zappi Charge Mode select entity not configured.",
            )

        if intent.intent not in (ChargerIntentType.START, ChargerIntentType.STOP):
            return DispatchOutcome(
                applied=False,
                reason_code="unknown_intent",
                decision_summary=f"Unhandled Zappi intent: {intent.intent}",
            )

        st = hass.states.get(mode_eid)
        if st is None or str(st.state).strip().lower() in ("unavailable", "unknown", "none", ""):
            return DispatchOutcome(
                applied=False,
                reason_code="zappi_unavailable",
                decision_summary="Zappi Charge Mode entity is unavailable (cloud/hub offline).",
            )

        key = "fast" if intent.intent == ChargerIntentType.START else "stopped"
        target_opt = resolve_select_option(hass, mode_eid, _ZAPPI_MODE_OPTIONS[key])
        if not target_opt:
            return DispatchOutcome(
                applied=False,
                reason_code="zappi_option_missing",
                decision_summary=f"Could not match Zappi charge_mode option for {key}.",
            )

        curr_str = (read_str(hass, mode_eid) or "").strip().lower()
        if curr_str == target_opt.strip().lower():
            return DispatchOutcome(
                applied=True,
                reason_code=(
                    "charge_started" if intent.intent == ChargerIntentType.START else "charge_stopped"
                ),
                decision_summary=intent.reason or f"Zappi already in {target_opt}.",
                details={"changed": False, "mode": target_opt},
            )

        try:
            if intent.intent == ChargerIntentType.STOP and hass.services.has_service(
                "myenergi", "myenergi_stop_boost"
            ):
                status_eid = str(config.get(CONF_EV_STATUS_ENTITY) or "").strip()
                cur_status = (read_str(hass, status_eid) or "").strip().lower() if status_eid else ""
                if "boost" in cur_status:
                    try:
                        await hass.services.async_call(
                            "myenergi",
                            "myenergi_stop_boost",
                            {"entity_id": mode_eid},
                            blocking=True,
                        )
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug("Zappi myenergi_stop_boost optional cancel failed: %s", err)

            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_eid, "option": target_opt},
                blocking=True,
            )
            return DispatchOutcome(
                applied=True,
                reason_code=(
                    "charge_started" if intent.intent == ChargerIntentType.START else "charge_stopped"
                ),
                decision_summary=intent.reason or f"Zappi set to {target_opt}.",
                details={"changed": True, "mode": target_opt},
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Zappi select_option(%s -> %s) failed: %s", mode_eid, target_opt, err)
            return DispatchOutcome(
                applied=False,
                reason_code="zappi_write_failed",
                decision_summary=f"Failed to set Zappi mode to {target_opt}: {err}",
            )
