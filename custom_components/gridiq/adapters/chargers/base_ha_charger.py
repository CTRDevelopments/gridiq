"""Reusable Home Assistant entity-based EV charger adapter base class."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    PHASE_SINGLE,
    PHASE_THREE,
)
from ..base import (
    BaseChargerAdapter,
    ChargerCapabilities,
    ChargerIntent,
    ChargerIntentType,
    ChargerState,
    ChargerTelemetry,
    DispatchOutcome,
)
from ..discovery import (
    log_unknown_state_once,
    parse_csv_tokens,
    read_energy_kwh,
    read_float,
    read_power_kw,
    read_str,
)

_LOGGER = logging.getLogger(__name__)

# Additive shared field keys for custom charger status mapping (also exported in const.py)
CONF_EV_CHARGER_CONNECTED_STATES = "ev_charger_connected_states"
CONF_EV_CHARGER_CHARGING_STATES = "ev_charger_charging_states"
CONF_EV_CHARGER_DISCONNECTED_STATES = "ev_charger_disconnected_states"

_ACTIVE_POWER_THRESHOLD_KW = 0.35

_DISCONNECTED_TOKENS: tuple[str, ...] = (
    "disconnected",
    "unplugged",
    "not_connected",
    "not connected",
    "no_vehicle",
    "no vehicle",
    "no_car",
    "no car",
    "available",
    "awaiting_plug",
    "idle_disconnected",
    "ready_to_connect",
)

_FAULT_TOKENS: tuple[str, ...] = (
    "fault",
    "error",
    "overheat",
    "overvoltage",
    "undervoltage",
    "residual",
    "welded",
    "ground_test",
    "ground test",
)

_CHARGED_TOKENS: tuple[str, ...] = (
    "charged",
    "complete",
    "completed",
    "finished",
    "finishing",
    "charge_complete",
)

_CONNECTED_IDLE_TOKENS: tuple[str, ...] = (
    "connected",
    "plugged",
    "preparing",
    "waiting",
    "paused",
    "suspended",
    "suspendedev",
    "suspendedevse",
    "stopped",
    "stop charging",
    "not charging",
    "not_charging",
    "scheduled",
    "ready",
    "low soc",
    "low_soc",
    "charging limit",
    "charging_limit",
    "delayed",
)


class BaseHAChargerAdapter(BaseChargerAdapter):
    """Base adapter for EV chargers controlled via Home Assistant entities."""

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=DEFAULT_EV_MIN_AMPS,
        max_amps=DEFAULT_EV_MAX_AMPS,
        amp_step=1,
        min_write_interval_s=15.0,
    )

    # Subclasses can provide integer status code mappings:
    # code -> (ChargerState, display_label, connected, charging)
    numeric_status_map: dict[int, tuple[ChargerState, str, bool, bool]] = {}

    # Option keywords matched when switching charger mode select into Manual
    manual_mode_keywords: tuple[str, ...] = ("manual",)

    def __init__(self) -> None:
        self._last_current_write_mono: dict[str, float] = {}

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow keys for a generic HA EV charger."""
        is_three = config.get(CONF_EV_PHASE_MODE, PHASE_THREE) == PHASE_THREE
        keys: list[str] = [
            CONF_EV_WIRING_POSITION,
            CONF_EV_PHASE_MODE,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_SESSION_ENERGY_ENTITY,
        ]
        if is_three:
            keys.extend((CONF_EV_POWER_L1, CONF_EV_POWER_L2, CONF_EV_POWER_L3))

        keys.extend(
            (
                CONF_EV_CHARGE_SWITCH_ENTITY,
                CONF_EV_CURRENT_LIMIT_ENTITY,
                CONF_EV_MODE_ENTITY,
                CONF_EV_CHARGER_CONNECTED_STATES,
                CONF_EV_CHARGER_CHARGING_STATES,
                CONF_EV_CHARGER_DISCONNECTED_STATES,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Return empty discovery dict by default; brand subclasses override."""
        return {}

    def _parse_status(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        raw_status: str,
        power_kw: float,
    ) -> tuple[ChargerState, str, bool, bool]:
        """Parse charger status into (ChargerState, display_label, connected, charging)."""
        is_drawing = power_kw >= _ACTIVE_POWER_THRESHOLD_KW
        norm = raw_status.strip()

        if not norm:
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.DISCONNECTED, "Disconnected", False, False

        low = norm.lower()

        # 1. User-supplied custom state overrides take highest precedence
        custom_dis = parse_csv_tokens(config.get(CONF_EV_CHARGER_DISCONNECTED_STATES))
        custom_chg = parse_csv_tokens(config.get(CONF_EV_CHARGER_CHARGING_STATES))
        custom_conn = parse_csv_tokens(config.get(CONF_EV_CHARGER_CONNECTED_STATES))

        if custom_dis and low in custom_dis:
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.DISCONNECTED, norm, False, False
        if custom_chg and low in custom_chg:
            return ChargerState.CHARGING, norm, True, True
        if custom_conn and low in custom_conn:
            if is_drawing:
                return ChargerState.CHARGING, norm, True, True
            return ChargerState.CONNECTED_IDLE, norm, True, False

        # 2. Brand-specific numeric status codes (e.g. Victron EVCS)
        if self.numeric_status_map:
            try:
                code = int(float(norm))
                if code in self.numeric_status_map:
                    st_enum, label, conn, chg = self.numeric_status_map[code]
                    if is_drawing:
                        return ChargerState.CHARGING, label, True, True
                    return st_enum, label, conn, chg
            except (ValueError, TypeError):
                pass

        # 3. Universal text / enum matching
        if any(tok in low for tok in _FAULT_TOKENS):
            return ChargerState.FAULT, norm, True, False

        if low in _DISCONNECTED_TOKENS or any(
            tok in low for tok in ("disconnect", "unplug", "not connected", "no vehicle")
        ):
            if is_drawing:
                return ChargerState.CHARGING, "Charging", True, True
            return ChargerState.DISCONNECTED, norm, False, False

        if any(tok in low for tok in _CHARGED_TOKENS):
            if is_drawing:
                return ChargerState.CHARGING, norm, True, True
            return ChargerState.CHARGED, norm, True, False

        if (
            "charging" in low
            and "not charging" not in low
            and "not_charging" not in low
            and "stop" not in low
            and "limit" not in low
        ):
            return ChargerState.CHARGING, norm, True, True

        if any(tok in low for tok in _CONNECTED_IDLE_TOKENS):
            if is_drawing:
                return ChargerState.CHARGING, norm, True, True
            return ChargerState.CONNECTED_IDLE, norm, True, False

        # 4. Unrecognized state: log once for diagnostics and fall back to live power
        log_unknown_state_once(
            hass,
            config.get(CONF_EV_STATUS_ENTITY),
            norm,
            context="ev_charger_status",
        )
        if is_drawing:
            return ChargerState.CHARGING, norm, True, True
        return ChargerState.UNKNOWN, norm, False, False

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> ChargerTelemetry:
        """Read and normalize live EV charger power, phase loads, session kWh, and status."""
        ev_phase_mode = str(config.get(CONF_EV_PHASE_MODE) or PHASE_THREE)
        ev_phases = 1 if ev_phase_mode == PHASE_SINGLE else 3

        ev_power_kw = max(
            0.0, read_power_kw(hass, config.get(CONF_EV_POWER), default=0.0)
        )
        p1 = max(0.0, read_power_kw(hass, config.get(CONF_EV_POWER_L1), default=0.0))
        p2 = max(0.0, read_power_kw(hass, config.get(CONF_EV_POWER_L2), default=0.0))
        p3 = max(0.0, read_power_kw(hass, config.get(CONF_EV_POWER_L3), default=0.0))

        if ev_power_kw <= 0.01 and (p1 + p2 + p3) > 0.05:
            ev_power_kw = p1 + p2 + p3
        if ev_phases == 3 and ev_power_kw > 0.05 and (p1 + p2 + p3) <= 0.01:
            p1 = p2 = p3 = ev_power_kw / 3.0
        elif ev_phases == 1 and p1 <= 0.01:
            p1 = ev_power_kw

        if ev_phases == 3:
            phase_powers = {"L1": round(p1, 2), "L2": round(p2, 2), "L3": round(p3, 2)}
        else:
            phase_powers = {"L1": round(p1, 2)}

        raw_status = read_str(hass, config.get(CONF_EV_STATUS_ENTITY), "")
        state_enum, label, connected, charging = self._parse_status(
            hass, config, raw_status, ev_power_kw
        )

        session_kwh = read_energy_kwh(
            hass, config.get(CONF_EV_SESSION_ENERGY_ENTITY), default=None
        )
        if session_kwh is not None:
            session_kwh = round(max(0.0, session_kwh), 3)

        current_limit_a = read_float(
            hass, config.get(CONF_EV_CURRENT_LIMIT_ENTITY), default=None
        )

        return ChargerTelemetry(
            state=state_enum,
            connected=connected,
            charging=charging,
            power_kw=round(ev_power_kw, 3),
            phase_powers_kw=phase_powers,
            session_kwh=session_kwh,
            current_limit_a=current_limit_a,
            display_lock_enabled=None,
            raw_status=label,
        )

    def _clamp_amps(self, hass: HomeAssistant, entity_id: str, amps: int) -> int:
        """Clamp target amps to adapter capabilities and live entity min/max/step."""
        low = self.capabilities.min_amps
        high = self.capabilities.max_amps
        step = max(1, self.capabilities.amp_step)

        st = hass.states.get(entity_id)
        if st is not None and st.attributes:
            ent_min = st.attributes.get("min")
            ent_max = st.attributes.get("max")
            ent_step = st.attributes.get("step")
            try:
                if ent_min is not None:
                    low = max(low, int(round(float(ent_min))))
                if ent_max is not None:
                    high = min(high, int(round(float(ent_max))))
                if ent_step is not None and float(ent_step) >= 1.0:
                    step = max(step, int(round(float(ent_step))))
            except (ValueError, TypeError):
                pass

        clamped = max(low, min(high, int(round(amps))))
        if step > 1:
            clamped = int(round(clamped / step) * step)
            clamped = max(low, min(high, clamped))
        return clamped

    async def _async_ensure_manual_mode(
        self, hass: HomeAssistant, config: dict[str, Any], *, settle_s: float = 0.0
    ) -> bool:
        """Switch charger mode select to Manual when GridIQ is actively steering."""
        mode_eid = config.get(CONF_EV_MODE_ENTITY)
        if not mode_eid or not hass.services.has_service("select", "select_option"):
            return True

        st = hass.states.get(mode_eid)
        if st is None:
            return False
        cur_mode = str(st.state).strip().lower()
        if cur_mode in self.manual_mode_keywords:
            return True

        opts = (st.attributes or {}).get("options") or []
        target_opt = next(
            (str(o) for o in opts if str(o).strip().lower() in self.manual_mode_keywords),
            None,
        )
        if not target_opt:
            return True

        try:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_eid, "option": target_opt},
                blocking=True,
            )
            if settle_s > 0.0:
                await asyncio.sleep(settle_s)
            return True
        except Exception as err:
            _LOGGER.warning(
                "GridIQ failed setting EV charger mode %s -> '%s': %s",
                mode_eid,
                target_opt,
                err,
            )
            return False

    async def _async_set_current_amps(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        target_amps: int,
        *,
        bypass_cooldown: bool = False,
    ) -> tuple[bool, bool, bool]:
        """Set EV charger current limit (A). Returns (ok, changed, skipped_cooldown)."""
        curr_eid = config.get(CONF_EV_CURRENT_LIMIT_ENTITY)
        if not curr_eid or not self.capabilities.supports_current_modulation:
            return False, False, False

        clamped = self._clamp_amps(hass, curr_eid, target_amps)
        cur_val = read_float(hass, curr_eid)
        if cur_val is not None and abs(cur_val - float(clamped)) < 0.5:
            return True, False, False

        now_mono = time.monotonic()
        last_mono = self._last_current_write_mono.get(curr_eid, 0.0)
        if (
            not bypass_cooldown
            and last_mono > 0.0
            and (now_mono - last_mono) < self.capabilities.min_write_interval_s
        ):
            return True, False, True

        domain = curr_eid.split(".", 1)[0]
        svc_domain = "number" if domain == "number" else "input_number"
        if not hass.services.has_service(svc_domain, "set_value"):
            return False, False, False

        try:
            await hass.services.async_call(
                svc_domain,
                "set_value",
                {"entity_id": curr_eid, "value": float(clamped)},
                blocking=True,
            )
            self._last_current_write_mono[curr_eid] = now_mono
            return True, True, False
        except Exception as err:
            _LOGGER.warning(
                "GridIQ failed setting EV current %s -> %sA: %s",
                curr_eid,
                clamped,
                err,
            )
            return False, False, False

    async def _async_set_charge_switch(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        should_charge: bool,
        *,
        force_write: bool = False,
    ) -> tuple[bool, bool]:
        """Turn EV charger start/stop switch ON or OFF (force_write bypasses cached HA state)."""
        sw_eid = config.get(CONF_EV_CHARGE_SWITCH_ENTITY)
        if not sw_eid:
            return False, False

        st = hass.states.get(sw_eid)
        cur_on = bool(st is not None and str(st.state).strip().lower() == "on")
        if not force_write and st is not None and cur_on == should_charge:
            return True, False

        domain = sw_eid.split(".", 1)[0]
        svc_domain = "switch" if domain == "switch" else "homeassistant"
        service = "turn_on" if should_charge else "turn_off"
        if not hass.services.has_service(svc_domain, service):
            return False, False

        try:
            await hass.services.async_call(
                svc_domain,
                service,
                {"entity_id": sw_eid},
                blocking=True,
            )
            return True, True
        except Exception as err:
            _LOGGER.warning(
                "GridIQ failed calling %s.%s on %s: %s",
                svc_domain,
                service,
                sw_eid,
                err,
            )
            return False, False

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if a charge switch or current limit entity is configured."""
        return bool(
            config.get(CONF_EV_CHARGE_SWITCH_ENTITY)
            or config.get(CONF_EV_CURRENT_LIMIT_ENTITY)
        )

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Translate abstract ChargerIntent into HA switch, number, and select calls."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            return DispatchOutcome(
                applied=False,
                reason_code="unsupported_display_lock",
                decision_summary="Display lock is not supported by this EV charger.",
            )

        if not self._has_any_control_entity(config):
            return DispatchOutcome(
                applied=False,
                reason_code="advisory_only",
                decision_summary="Advisory only — no writable EV charger switch or current entity configured.",
            )

        if intent.manage_mode_manual:
            await self._async_ensure_manual_mode(
                hass, config, settle_s=1.5 if intent.bypass_cooldown else 0.0
            )

        if intent.intent == ChargerIntentType.STOP:
            ok, changed = await self._async_set_charge_switch(
                hass, config, False, force_write=intent.force_switch_write
            )
            if not ok and not config.get(CONF_EV_CHARGE_SWITCH_ENTITY):
                return DispatchOutcome(
                    applied=False,
                    reason_code="no_stop_switch",
                    decision_summary="Stop requested, but no EV charger start/stop switch is configured.",
                )
            return DispatchOutcome(
                applied=ok,
                reason_code="charge_stopped" if ok else "stop_failed",
                decision_summary=intent.reason or "EV charging stopped.",
                details={"changed": changed},
            )

        if intent.intent == ChargerIntentType.START:
            sw_eid = config.get(CONF_EV_CHARGE_SWITCH_ENTITY)
            was_off = True
            if sw_eid:
                st = hass.states.get(sw_eid)
                was_off = not bool(st is not None and str(st.state).strip().lower() == "on")

            curr_ok = False
            cooldown_skipped = False
            if intent.target_amps >= self.capabilities.min_amps and config.get(
                CONF_EV_CURRENT_LIMIT_ENTITY
            ):
                curr_ok, _, cooldown_skipped = await self._async_set_current_amps(
                    hass,
                    config,
                    intent.target_amps,
                    bypass_cooldown=bool(was_off or intent.bypass_cooldown),
                )

            sw_ok, _ = await self._async_set_charge_switch(
                hass, config, True, force_write=intent.force_switch_write
            )
            applied = sw_ok or curr_ok
            return DispatchOutcome(
                applied=applied,
                reason_code=(
                    "charge_started_cooldown"
                    if applied and cooldown_skipped
                    else ("charge_started" if applied else "start_failed")
                ),
                decision_summary=intent.reason
                or f"EV charging active ({intent.target_amps}A).",
                details={
                    "target_amps": intent.target_amps,
                    "cooldown_skipped": cooldown_skipped,
                },
            )

        if intent.intent == ChargerIntentType.SET_CURRENT:
            ok, changed, cooldown_skipped = await self._async_set_current_amps(
                hass, config, intent.target_amps, bypass_cooldown=intent.bypass_cooldown
            )
            return DispatchOutcome(
                applied=ok,
                reason_code=(
                    "current_cooldown_deferred"
                    if cooldown_skipped
                    else ("current_updated" if ok else "current_update_failed")
                ),
                decision_summary=intent.reason
                or f"EV current target {intent.target_amps}A.",
                details={
                    "target_amps": intent.target_amps,
                    "changed": changed,
                    "cooldown_skipped": cooldown_skipped,
                },
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled charger intent: {intent.intent}",
        )
