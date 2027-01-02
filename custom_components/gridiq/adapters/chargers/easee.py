"""Zero-touch Easee EV Charger adapter (`nordicopen/easee_hass`)."""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_EASEE,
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
    read_float,
)
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_EASEE_PLATFORMS: tuple[str, ...] = ("easee",)


class EaseeChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Easee Home / Charge / Lite via `nordicopen/easee_hass`.

    Flash-safe control architecture (recommended by `easee_hass` maintainers):
    - Current modulation (`6-32 A`): calls `easee.set_charger_dynamic_limit` (RAM-only,
      never `easee.set_charger_max_limit` which wears flash memory) with a 30 s cooldown.
    - Pause / Resume: calls `easee.action_command` (`pause` / `resume`) or `0 A` dynamic
      limit fallback, avoiding destructive `switch.*_is_enabled` toggling when possible.
    """

    adapter_id = EV_BACKEND_EASEE
    display_name = "Easee EV Charger — Home / Charge / Lite (Auto-Detected)"
    platforms = _EASEE_PLATFORMS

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
        """Expose Easee telemetry and control fields."""
        return (
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        )

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Auto-discover `easee` charger entities (excluding Equalizer site meters)."""
        candidates = collect_platform_candidates(hass, _EASEE_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE,
        }

        power_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("_power", "charging_power", "power"),
            prefer=("_power", "charging_power"),
            exclude=("equalizer", "import", "export", "grid", "max", "reactive", "site", "circuit"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("_status", "status"),
            prefer=("_status",),
            exclude=("equalizer", "online", "reason", "update", "led"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        limit_eid = match_best_entity(
            candidates,
            domain=("sensor", "number"),
            include_any=("dynamic_charger_limit", "dynamic_circuit_limit"),
            prefer=("dynamic_charger_limit", "dynamic_circuit_limit"),
            exclude=("max_charger_limit", "offline", "equalizer"),
        )
        if limit_eid:
            discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = limit_eid

        sw_eid = match_best_entity(
            candidates,
            domain="switch",
            include_any=("charger_enabled", "is_enabled"),
            prefer=("charger_enabled", "is_enabled"),
            exclude=("equalizer", "schedule", "smart", "surplus", "cable", "touch", "idle"),
        )
        if sw_eid:
            discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

        sess_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("session_energy", "energy_per_hour", "lifetime_energy"),
            prefer=("session_energy",),
            exclude=("equalizer", "cost", "day", "month", "year"),
            device_classes=("energy",),
            require_energy=True,
        )
        if sess_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = sess_eid

        return discovered

    def _resolve_device_id(self, hass: HomeAssistant, config: dict[str, Any]) -> str | None:
        """Resolve Easee HA device_id from any mapped Easee entity for service calls."""
        ent_reg = er.async_get(hass)
        for key in (
            CONF_EV_STATUS_ENTITY,
            CONF_EV_POWER,
            CONF_EV_CURRENT_LIMIT_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        ):
            eid = str(config.get(key) or "").strip()
            if not eid:
                continue
            entry = ent_reg.entities.get(eid)
            dev_id = getattr(entry, "device_id", None) if entry is not None else None
            if dev_id:
                return str(dev_id)
        return None

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Easee can control via `easee.*` device services even with only status/power mapped."""
        return bool(
            config.get(CONF_EV_STATUS_ENTITY)
            or config.get(CONF_EV_POWER)
            or config.get(CONF_EV_CHARGE_SWITCH_ENTITY)
            or config.get(CONF_EV_CURRENT_LIMIT_ENTITY)
        )

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Parse Easee charger status states cleanly."""
        low = str(raw_status or "").strip().lower()
        is_drawing = power_kw >= 0.35
        if low in ("disconnected", "offline", "standalone"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.DISCONNECTED, "Disconnected", False, False)
        if low == "charging":
            return ChargerState.CHARGING, "Charging", True, True
        if low in ("awaiting_start", "awaiting_authentication", "ready_to_charge", "paused", "de_authenticating"):
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.CONNECTED_IDLE, raw_status.replace("_", " ").title(), True, False)
        if low == "completed":
            return (ChargerState.CHARGING, "Charging", True, True) if is_drawing else (ChargerState.CHARGED, "Completed", True, False)
        if low == "error":
            return ChargerState.FAULT, "Error", False, False
        return super()._parse_status(hass, config, raw_status, power_kw)

    async def _async_easee_set_dynamic_limit(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        target_amps: int,
        *,
        bypass_cooldown: bool = False,
    ) -> tuple[bool, bool, bool]:
        """Set volatile dynamic charger current limit via `easee.set_charger_dynamic_limit` (Flash-safe)."""
        clamped = max(0, min(self.capabilities.max_amps, int(round(target_amps))))
        if 0 < clamped < self.capabilities.min_amps:
            clamped = self.capabilities.min_amps

        limit_eid = str(config.get(CONF_EV_CURRENT_LIMIT_ENTITY) or "").strip()
        cur_val = read_float(hass, limit_eid) if limit_eid else None
        if cur_val is not None and abs(cur_val - float(clamped)) < 0.5:
            return True, False, False

        now_m = time.monotonic()
        last_key = f"easee_dyn:{limit_eid or 'dev'}"
        last_ts = self._last_current_write_mono.get(last_key, 0.0)
        if not bypass_cooldown and (now_m - last_ts) < self.capabilities.min_write_interval_s:
            return True, False, True

        dev_id = self._resolve_device_id(hass, config)
        if dev_id and hass.services.has_service("easee", "set_charger_dynamic_limit"):
            try:
                await hass.services.async_call(
                    "easee",
                    "set_charger_dynamic_limit",
                    {"device_id": dev_id, "current": int(clamped)},
                    blocking=True,
                )
                self._last_current_write_mono[last_key] = now_m
                return True, True, False
            except Exception as err:
                _LOGGER.warning("GridIQ Easee dynamic limit call failed (%sA): %s", clamped, err)
                return False, False, False

        if limit_eid and limit_eid.startswith(("number.", "input_number.")):
            return await self._async_set_current_amps(
                hass, config, max(self.capabilities.min_amps, clamped), bypass_cooldown=bypass_cooldown
            )
        return False, False, False

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Execute Easee charging intents via Flash-safe dynamic limit & pause/resume services."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_display_lock",
                decision_summary="Display lock is not supported by Easee chargers.",
            )

        dev_id = self._resolve_device_id(hass, config)
        has_action_svc = bool(dev_id and hass.services.has_service("easee", "action_command"))
        has_dyn_svc = bool(dev_id and hass.services.has_service("easee", "set_charger_dynamic_limit"))

        if intent.intent == ChargerIntentType.STOP:
            if has_action_svc:
                try:
                    await hass.services.async_call(
                        "easee",
                        "action_command",
                        {"device_id": dev_id, "action_command": "pause"},
                        blocking=True,
                    )
                    return DispatchOutcome(
                        applied=True,
                        reason_code="easee_paused",
                        decision_summary=intent.reason or "Easee charging paused via action_command.",
                    )
                except Exception as err:
                    _LOGGER.warning("GridIQ Easee pause failed: %s", err)
            if has_dyn_svc:
                ok, _, _ = await self._async_easee_set_dynamic_limit(hass, config, 0, bypass_cooldown=True)
                return DispatchOutcome(
                    applied=ok,
                    reason_code="easee_paused_0a" if ok else "easee_stop_failed",
                    decision_summary=intent.reason or "Easee charging paused (0 A dynamic limit).",
                )
            return await super().async_execute_intent(hass, config, intent)

        if intent.intent == ChargerIntentType.START:
            amps = max(self.capabilities.min_amps, min(self.capabilities.max_amps, int(intent.target_amps or 6)))
            lim_ok, _, cool_skip = await self._async_easee_set_dynamic_limit(
                hass, config, amps, bypass_cooldown=bool(intent.bypass_cooldown)
            )
            act_ok = False
            if has_action_svc:
                try:
                    await hass.services.async_call(
                        "easee",
                        "action_command",
                        {"device_id": dev_id, "action_command": "resume"},
                        blocking=True,
                    )
                    act_ok = True
                except Exception as err:
                    _LOGGER.warning("GridIQ Easee resume failed: %s", err)
            elif config.get(CONF_EV_CHARGE_SWITCH_ENTITY):
                act_ok, _ = await self._async_set_charge_switch(hass, config, True)
            applied = lim_ok or act_ok
            return DispatchOutcome(
                applied=applied,
                reason_code="easee_started_cooldown" if (applied and cool_skip) else ("easee_started" if applied else "easee_start_failed"),
                decision_summary=intent.reason or f"Easee charging active ({amps}A dynamic limit).",
                details={"target_amps": amps, "cooldown_skipped": cool_skip},
            )

        if intent.intent == ChargerIntentType.SET_CURRENT:
            amps = max(self.capabilities.min_amps, min(self.capabilities.max_amps, int(intent.target_amps or 6)))
            ok, changed, cool_skip = await self._async_easee_set_dynamic_limit(
                hass, config, amps, bypass_cooldown=bool(intent.bypass_cooldown)
            )
            return DispatchOutcome(
                applied=ok,
                reason_code="current_cooldown_deferred" if cool_skip else ("current_updated" if ok else "current_update_failed"),
                decision_summary=intent.reason or f"Easee dynamic current limit set to {amps}A.",
                details={"target_amps": amps, "changed": changed, "cooldown_skipped": cool_skip},
            )

        return await super().async_execute_intent(hass, config, intent)
