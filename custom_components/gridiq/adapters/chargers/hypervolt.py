"""Zero-touch Hypervolt EV Charger adapter (`gndean/home-assistant-hypervolt-charger`)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_ACTIVATION_MODE_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_HYPERVOLT,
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

_HYPERVOLT_PLATFORMS: tuple[str, ...] = ("hypervolt_charger",)

_HV_ACTIVATION_OPTIONS: dict[str, tuple[str, ...]] = {
    "plug_and_charge": ("plug and charge", "plug_and_charge", "plug & charge"),
    "schedule": ("schedule", "scheduled"),
}

_HV_CHARGE_MODE_OPTIONS: dict[str, tuple[str, ...]] = {
    "boost": ("boost",),
    "eco": ("eco",),
    "super_eco": ("super eco", "super_eco"),
}


class HypervoltChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Hypervolt Home 2.0 / 3.0 / 3 Pro via `hypervolt_charger`.

    Uses the modern recommended Hypervolt control pattern (never the deprecated Charging switch):
    - `select.*_activation_mode`: `Plug and Charge` to allow charging, `Schedule` to hold off.
    - `select.*_charge_mode`: `Boost` (ensured on `START` when mapped), `Eco`, `Super Eco`.
    - `number.*_max_current`: Live amp modulation (`6-32 A`, 30 s cooldown).

    Safety & upstream quirks handled:
    - Octopus IOG Lockout Guard: If `activation_mode` currently reads `Octopus` (Octopus-managed),
      GridIQ leaves controls untouched and returns `hypervolt_octopus_locked` cleanly.
    - Handles `session_energy_total_increasing` reporting `unknown` between sessions cleanly.
    """

    adapter_id = EV_BACKEND_HYPERVOLT
    display_name = "Hypervolt EV Charger — Home 2.0 / 3.0 / 3 Pro (Auto-Detected)"
    platforms = _HYPERVOLT_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=False,
        min_amps=6,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Expose Hypervolt telemetry, activation_mode, charge_mode, and max_current fields."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_ACTIVATION_MODE_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover `hypervolt_charger` entities (strictly avoiding deprecated charging switch)."""
        candidates = collect_platform_candidates(hass, _HYPERVOLT_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_SINGLE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("ev_power", "charging_power", "power"),
            prefer=("ev_power", "charging_power"),
            exclude=("ct", "grid", "solar", "max", "limit", "led"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain=("sensor", "binary_sensor"),
            include_any=("charging_readiness", "car_plugged", "plugged", "status"),
            prefer=("charging_readiness", "car_plugged"),
            prefer_domains=("sensor", "binary_sensor"),
            exclude=("lock", "online", "led", "mode", "schedule", "session"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        act_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("activation_mode",),
            prefer=("activation_mode",),
            exclude=("led", "lock"),
        )
        if act_eid:
            discovered[CONF_EV_ACTIVATION_MODE_ENTITY] = act_eid

        mode_eid = match_best_entity(
            candidates,
            domain="select",
            include_any=("charge_mode",),
            prefer=("charge_mode",),
            exclude=("activation", "led", "lock"),
        )
        if mode_eid:
            discovered[CONF_EV_MODE_ENTITY] = mode_eid

        curr_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=("max_current", "current_limit", "charging_current"),
            prefer=("max_current",),
            exclude=("led", "brightness", "ct"),
        )
        if curr_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        energy_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("session_energy", "session_energy_total_increasing", "energy"),
            prefer=("session_energy",),
            exclude=("ct", "grid", "solar", "lifetime", "total_energy"),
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
        """Parse Hypervolt `charging_readiness` & `car_plugged` states accurately."""
        norm_raw = (raw_status or "").strip()
        if norm_raw:
            norm = norm_raw.lower().replace("_", " ")
            if norm in ("not ready", "unplugged", "disconnected", "off", "false", "no car"):
                return ChargerState.DISCONNECTED, norm_raw, False, False
            if norm in ("charging", "force ready"):
                if norm == "charging" or power_kw > 0.35:
                    return ChargerState.CHARGING, "Charging", True, True
                return ChargerState.CONNECTED_IDLE, norm_raw, True, False
            if norm in ("ready", "plugged", "plugged in", "on", "true", "car connected"):
                if power_kw > 0.35:
                    return ChargerState.CHARGING, "Charging", True, True
                return ChargerState.CONNECTED_IDLE, norm_raw, True, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        return bool(
            config.get(CONF_EV_ACTIVATION_MODE_ENTITY)
            or config.get(CONF_EV_CURRENT_LIMIT_ENTITY)
            or config.get(CONF_EV_MODE_ENTITY)
        )

    @staticmethod
    def _is_octopus_locked(hass: HomeAssistant, act_eid: str) -> bool:
        if not act_eid:
            return False
        cur = (read_str(hass, act_eid) or "").strip().lower()
        return "octopus" in cur

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute ChargerIntent via Hypervolt activation_mode + charge_mode + max_current."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_display_lock",
                decision_summary="Display lock is not supported by Hypervolt chargers.",
            )

        act_eid = str(config.get(CONF_EV_ACTIVATION_MODE_ENTITY) or "").strip()
        mode_eid = str(config.get(CONF_EV_MODE_ENTITY) or "").strip()
        curr_eid = str(config.get(CONF_EV_CURRENT_LIMIT_ENTITY) or "").strip()

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary="No Hypervolt control entities configured.",
            )

        if self._is_octopus_locked(hass, act_eid):
            return DispatchOutcome(
                applied=False,
                reason_code="hypervolt_octopus_locked",
                decision_summary="Hypervolt is currently in Octopus-managed Activation Mode; skipping HA write.",
            )

        # 1. SET_CURRENT only
        if intent.intent == ChargerIntentType.SET_CURRENT:
            if not curr_eid or int(intent.target_amps or 0) <= 0:
                return DispatchOutcome(
                    applied=False,
                    reason_code="current_entity_missing",
                    decision_summary="Hypervolt Max Current entity not configured.",
                )
            ok, changed, skipped_cd = await self._async_set_current_amps(
                hass, config, int(intent.target_amps), bypass_cooldown=bool(intent.bypass_cooldown)
            )
            return DispatchOutcome(
                applied=ok,
                reason_code=(
                    "cooldown_active"
                    if skipped_cd
                    else ("current_updated" if ok else "hypervolt_write_failed")
                ),
                decision_summary=intent.reason or f"Hypervolt max current set to {int(intent.target_amps)} A.",
                details={"changed": changed, "amps": int(intent.target_amps), "skipped_cooldown": skipped_cd},
            )

        # 2. START: set amps (if requested), ensure Boost charge_mode, then Plug and Charge
        if intent.intent == ChargerIntentType.START:
            actions: list[str] = []
            any_ok = False
            if curr_eid and int(intent.target_amps or 0) > 0:
                ok_c, chg_c, _ = await self._async_set_current_amps(
                    hass, config, int(intent.target_amps), bypass_cooldown=bool(intent.bypass_cooldown)
                )
                any_ok = any_ok or ok_c
                if ok_c and chg_c:
                    actions.append(f"amps={int(intent.target_amps)}A")

            if mode_eid:
                boost_opt = resolve_select_option(hass, mode_eid, _HV_CHARGE_MODE_OPTIONS["boost"])
                if boost_opt:
                    curr_m = (read_str(hass, mode_eid) or "").strip().lower()
                    if curr_m != boost_opt.strip().lower():
                        try:
                            await hass.services.async_call(
                                "select",
                                "select_option",
                                {"entity_id": mode_eid, "option": boost_opt},
                                blocking=True,
                            )
                            actions.append(f"charge_mode={boost_opt}")
                            any_ok = True
                        except Exception as err:  # noqa: BLE001
                            _LOGGER.warning("Hypervolt charge_mode(%s) failed: %s", boost_opt, err)
                    else:
                        any_ok = True

            if act_eid:
                pac_opt = resolve_select_option(
                    hass, act_eid, _HV_ACTIVATION_OPTIONS["plug_and_charge"]
                )
                if not pac_opt:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="hypervolt_option_missing",
                        decision_summary="Could not match 'Plug and Charge' on Hypervolt activation_mode.",
                    )
                curr_a = (read_str(hass, act_eid) or "").strip().lower()
                if curr_a != pac_opt.strip().lower():
                    try:
                        await hass.services.async_call(
                            "select",
                            "select_option",
                            {"entity_id": act_eid, "option": pac_opt},
                            blocking=True,
                        )
                        actions.append(f"activation={pac_opt}")
                        any_ok = True
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning("Hypervolt activation_mode(%s) failed: %s", pac_opt, err)
                        return DispatchOutcome(
                            applied=False,
                            reason_code="hypervolt_write_failed",
                            decision_summary=f"Failed to set Hypervolt to {pac_opt}: {err}",
                        )
                else:
                    any_ok = True

            return DispatchOutcome(
                applied=any_ok,
                reason_code="charge_started" if any_ok else "hypervolt_write_failed",
                decision_summary=intent.reason or f"Hypervolt started ({', '.join(actions) or 'already active'}).",
                details={"actions": actions},
            )

        # 3. STOP: switch activation_mode -> Schedule (pauses charging cleanly without deprecated switch)
        if intent.intent == ChargerIntentType.STOP:
            if not act_eid:
                return DispatchOutcome(
                    applied=False,
                    reason_code="hypervolt_activation_missing",
                    decision_summary="Hypervolt Activation Mode entity not configured.",
                )
            sched_opt = resolve_select_option(hass, act_eid, _HV_ACTIVATION_OPTIONS["schedule"])
            if not sched_opt:
                return DispatchOutcome(
                    applied=False,
                    reason_code="hypervolt_option_missing",
                    decision_summary="Could not match 'Schedule' on Hypervolt activation_mode.",
                )
            curr_a = (read_str(hass, act_eid) or "").strip().lower()
            if curr_a == sched_opt.strip().lower():
                return DispatchOutcome(
                    applied=True,
                    reason_code="charge_stopped",
                    decision_summary=intent.reason or f"Hypervolt already in {sched_opt}.",
                    details={"changed": False, "activation": sched_opt},
                )
            try:
                await hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": act_eid, "option": sched_opt},
                    blocking=True,
                )
                return DispatchOutcome(
                    applied=True,
                    reason_code="charge_stopped",
                    decision_summary=intent.reason or f"Hypervolt set to {sched_opt}.",
                    details={"changed": True, "activation": sched_opt},
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Hypervolt activation_mode(%s) failed: %s", sched_opt, err)
                return DispatchOutcome(
                    applied=False,
                    reason_code="hypervolt_write_failed",
                    decision_summary=f"Failed to set Hypervolt to {sched_opt}: {err}",
                )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled Hypervolt intent: {intent.intent}",
        )
