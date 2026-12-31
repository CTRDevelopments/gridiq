"""Victron EV Charging Station (Victron GX + Modbus Reg 5050) charger adapter."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODBUS_HUB,
    CONF_EV_MODBUS_SLAVE_ID,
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
    DEFAULT_EV_MODBUS_HUB,
    DEFAULT_EV_MODBUS_SLAVE,
    EV_BACKEND_VICTRON_GX,
    PHASE_SINGLE,
    PHASE_THREE,
    REG_EVCS_CONTROL_VIA_DISPLAY,
)
from ..base import (
    ChargerCapabilities,
    ChargerIntent,
    ChargerIntentType,
    ChargerState,
    ChargerTelemetry,
    DispatchOutcome,
)
from ..discovery import collect_platform_candidates, match_best_entity, read_str
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_EVCS_IDENTIFIERS: tuple[str, ...] = (
    "evcharger",
    "ev_charger",
    "evcs",
    "charging_station",
    "charge_station",
    "ev_charging",
    "wallbox",
)


class VictronEVCSChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for the Victron EV Charging Station via Victron GX."""

    adapter_id = EV_BACKEND_VICTRON_GX
    display_name = "Victron EV Charging Station (Victron GX Auto-Detect)"
    platforms = _VICTRON_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=True,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=DEFAULT_EV_MIN_AMPS,
        max_amps=DEFAULT_EV_MAX_AMPS,
        amp_step=1,
        min_write_interval_s=15.0,
    )

    numeric_status_map: dict[int, tuple[ChargerState, str, bool, bool]] = {
        0: (ChargerState.DISCONNECTED, "Disconnected", False, False),
        1: (ChargerState.CONNECTED_IDLE, "Connected", True, False),
        2: (ChargerState.CHARGING, "Charging", True, True),
        3: (ChargerState.CHARGED, "Charged", True, False),
        4: (ChargerState.CONNECTED_IDLE, "Waiting for sun", True, False),
        5: (ChargerState.CONNECTED_IDLE, "Waiting for RFID", True, False),
        6: (ChargerState.CONNECTED_IDLE, "Waiting for start", True, False),
        7: (ChargerState.CONNECTED_IDLE, "Low SOC", True, False),
        8: (ChargerState.FAULT, "Ground test error", True, False),
        9: (ChargerState.FAULT, "Welded contacts error", True, False),
        10: (ChargerState.FAULT, "CP input test error", True, False),
        11: (ChargerState.FAULT, "Residual current error", True, False),
        12: (ChargerState.FAULT, "Undervoltage error", True, False),
        13: (ChargerState.FAULT, "Overvoltage error", True, False),
        14: (ChargerState.FAULT, "Overheating error", True, False),
        20: (ChargerState.CONNECTED_IDLE, "Charging limit", True, False),
        21: (ChargerState.CHARGING, "Start charging", True, True),
        22: (ChargerState.CHARGING, "Switching to 3-phase", True, True),
        23: (ChargerState.CHARGING, "Switching to 1-phase", True, True),
        24: (ChargerState.CONNECTED_IDLE, "Stop charging", True, False),
    }

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if a Victron EV Charging Station exists in Victron GX entities."""
        ent_reg = er.async_get(hass)
        for entry in ent_reg.entities.values():
            if entry.platform not in _VICTRON_PLATFORMS or entry.disabled:
                continue
            blob = (
                f"{entry.unique_id or ''} {entry.entity_id} "
                f"{entry.name or ''} {entry.original_name or ''}"
            ).lower()
            if any(tok in blob for tok in _EVCS_IDENTIFIERS):
                return True
        return False

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return Victron EVCS telemetry, control, and Modbus Reg 5050 Display Lock fields."""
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
                CONF_EV_MODBUS_HUB,
                CONF_EV_MODBUS_SLAVE_ID,
                CONF_EV_DISPLAY_CONTROL_SENSOR,
            )
        )
        return tuple(keys)

    def _discover_from_candidates(
        self,
        hass: HomeAssistant,
        evcs_candidates: list[dict[str, Any]],
        *,
        include_modbus_display_sensor: bool = True,
    ) -> dict[str, Any]:
        """Discover Victron EVCS entities from a pre-scoped candidate list (one device)."""

        discovered: dict[str, Any] = {}

        if evcs_candidates:
            ev_pwr = match_best_entity(
                evcs_candidates,
                domain="sensor",
                include_any=(
                    "ac_power",
                    "charging_power",
                    "charge_power",
                    "total_power",
                    "power",
                ),
                prefer=("total", "ac_power", "charging_power", "evcharger", "ev_charger"),
                exclude=(
                    "l1",
                    "l2",
                    "l3",
                    "max",
                    "limit",
                    "energy",
                    "session",
                    "voltage",
                    "current",
                    "setpoint",
                ),
                device_classes=("power",),
                require_power=True,
            )
            if ev_pwr:
                discovered[CONF_EV_POWER] = ev_pwr

            for phase_key, phase_tok in (
                (CONF_EV_POWER_L1, "l1"),
                (CONF_EV_POWER_L2, "l2"),
                (CONF_EV_POWER_L3, "l3"),
            ):
                p_eid = match_best_entity(
                    evcs_candidates,
                    domain="sensor",
                    include_all=(phase_tok,),
                    include_any=("power", "ac_power", "charge", "ev"),
                    prefer=("evcharger", "ev_charger", "evcs", "power"),
                    exclude=("voltage", "current", "energy", "frequency", "max", "limit"),
                    device_classes=("power",),
                    require_power=True,
                )
                if p_eid:
                    discovered[phase_key] = p_eid

            if discovered.get(CONF_EV_POWER_L2) or discovered.get(CONF_EV_POWER_L3):
                discovered[CONF_EV_PHASE_MODE] = PHASE_THREE
            elif discovered.get(CONF_EV_POWER) or discovered.get(CONF_EV_POWER_L1):
                discovered[CONF_EV_PHASE_MODE] = PHASE_SINGLE

            status_eid = match_best_entity(
                evcs_candidates,
                domain="sensor",
                include_any=("status", "charging_status", "charge_status", "state"),
                prefer=("evcharger", "ev_charger", "evcs", "status"),
                exclude=("power", "energy", "current", "voltage", "mode", "display", "auto"),
            )
            if status_eid:
                discovered[CONF_EV_STATUS_ENTITY] = status_eid

            session_eid = match_best_entity(
                evcs_candidates,
                domain="sensor",
                include_any=(
                    "session_energy",
                    "charged_energy",
                    "charging_energy",
                    "energy_session",
                    "session",
                    "energy",
                ),
                prefer=("session", "charged", "forward", "evcharger", "ev_charger"),
                exclude=("total", "lifetime", "power", "current", "voltage", "time"),
                device_classes=("energy",),
                require_energy=True,
            )
            if session_eid:
                discovered[CONF_EV_SESSION_ENERGY_ENTITY] = session_eid

            switch_eid = match_best_entity(
                evcs_candidates,
                domain="switch",
                include_any=("start_stop", "startstop", "charging", "charge", "enable"),
                prefer=("start", "charging", "evcharger", "ev_charger"),
                exclude=("auto", "display", "screen", "led", "light", "lock", "cp_auto"),
            )
            if switch_eid:
                discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = switch_eid

            current_eid = match_best_entity(
                evcs_candidates,
                domain="number",
                include_any=(
                    "charge_current_setpoint",
                    "current_setpoint",
                    "set_current",
                    "charge_current",
                    "charging_current",
                    "current_limit",
                    "current",
                ),
                prefer=(
                    "charge_current_setpoint",
                    "current_setpoint",
                    "setpoint",
                    "set_current",
                    "charging_current",
                    "charge_current",
                    "evcharger",
                    "ev_charger",
                ),
                exclude=(
                    "min",
                    "minimum",
                    "max",
                    "maximum",
                    "max_current",
                    "max_charge",
                    "max_charging",
                    "backup",
                    "voltage",
                    "power",
                    "brightness",
                ),
            )
            if current_eid:
                discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = current_eid

            # Prefer strict options match ('manual' AND 'auto'), falling back to charge_mode name
            mode_eid = match_best_entity(
                evcs_candidates,
                domain="select",
                prefer=("charge_mode", "charger_mode", "evcharger", "ev_charger", "mode"),
                exclude=("vebus", "ess", "display", "led", "light", "vrm", "portal"),
                require_options_all=("manual", "auto"),
            ) or match_best_entity(
                evcs_candidates,
                domain="select",
                include_any=("charge_mode", "charger_mode"),
                prefer=("evcharger", "ev_charger", "evcs"),
                exclude=("vebus", "ess", "display", "led", "light", "vrm", "portal"),
            )
            if mode_eid:
                discovered[CONF_EV_MODE_ENTITY] = mode_eid

        # Detect optional Modbus Reg 5050 'Control via Display' readback sensor
        for st in hass.states.async_all("sensor"):
            eid_low = st.entity_id.lower()
            name_low = str(st.name or "").lower()
            if "control_via_display" in eid_low or "control via display" in name_low:
                discovered[CONF_EV_DISPLAY_CONTROL_SENSOR] = st.entity_id
                break

        return discovered

    def discover_all_devices(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover all distinct Victron EVCS devices on Cerbo GX (grouped by HA device_id)."""
        all_victron = collect_platform_candidates(hass, _VICTRON_PLATFORMS)
        evcs_candidates = [
            c for c in all_victron if any(tok in c["blob"] for tok in _EVCS_IDENTIFIERS)
        ]
        if not evcs_candidates:
            return []

        by_dev: dict[str, list[dict[str, Any]]] = {}
        no_dev: list[dict[str, Any]] = []
        for c in evcs_candidates:
            did = c.get("device_id")
            if did:
                by_dev.setdefault(str(did), []).append(c)
            else:
                no_dev.append(c)

        if not by_dev and no_dev:
            import re as _re

            for c in no_dev:
                eid = str(c.get("entity_id") or "").lower()
                m_dup = _re.search(r"_(\d+)$", eid)
                grp = f"dup_{m_dup.group(1)}" if m_dup else "dup_1"
                by_dev.setdefault(grp, []).append(c)
        elif by_dev and no_dev:
            first_key = next(iter(by_dev))
            by_dev[first_key].extend(no_dev)

        devices: list[dict[str, Any]] = []
        for dev_key, grp_cands in by_dev.items():
            d = self._discover_from_candidates(
                hass, grp_cands, include_modbus_display_sensor=(len(devices) == 0)
            )
            if any(
                d.get(k)
                for k in (
                    CONF_EV_POWER,
                    CONF_EV_STATUS_ENTITY,
                    CONF_EV_CHARGE_SWITCH_ENTITY,
                    CONF_EV_CURRENT_LIMIT_ENTITY,
                )
            ):
                d["_device_id"] = dev_key
                devices.append(d)

        devices.sort(
            key=lambda d: (
                0 if d.get(CONF_EV_PHASE_MODE) == PHASE_THREE else 1,
                str(d.get(CONF_EV_POWER) or d.get(CONF_EV_STATUS_ENTITY) or ""),
            )
        )
        return devices

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Discover primary Victron EVCS entities from Victron GX plus optional Reg 5050 sensor."""
        devices = self.discover_all_devices(hass)
        if devices:
            primary = dict(devices[0])
            primary.pop("_device_id", None)
            return primary
        return self._discover_from_candidates(hass, [], include_modbus_display_sensor=True)

    def read_display_control(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> bool | None:
        """Read Victron EVCS 'Control via Display' state from Reg 5050 sensor (1=enabled, 0=locked)."""
        raw = read_str(hass, config.get(CONF_EV_DISPLAY_CONTROL_SENSOR), "").lower()
        if not raw:
            return None
        if raw in ("on", "true", "enabled"):
            return True
        if raw in ("off", "false", "disabled"):
            return False
        try:
            return int(float(raw)) != 0
        except (ValueError, TypeError):
            return None

    async def async_write_display_control(
        self, hass: HomeAssistant, config: dict[str, Any], enabled: bool
    ) -> bool:
        """Write Victron EVCS Modbus holding register 5050 (1=enabled, 0=locked)."""
        hub = str(config.get(CONF_EV_MODBUS_HUB) or DEFAULT_EV_MODBUS_HUB).strip()
        if not hub or not hass.services.has_service("modbus", "write_register"):
            return False
        slave = int(config.get(CONF_EV_MODBUS_SLAVE_ID) or DEFAULT_EV_MODBUS_SLAVE)
        try:
            await hass.services.async_call(
                "modbus",
                "write_register",
                {
                    "hub": hub,
                    "address": int(REG_EVCS_CONTROL_VIA_DISPLAY),
                    "value": 1 if enabled else 0,
                    "slave": slave,
                },
                blocking=True,
            )
            return True
        except Exception as err:
            _LOGGER.error(
                "GridIQ EVCS Display Lock Modbus write failed (hub=%s, slave=%s, reg=%s): %s",
                hub,
                slave,
                REG_EVCS_CONTROL_VIA_DISPLAY,
                err,
            )
            return False

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> ChargerTelemetry:
        """Read Victron EVCS telemetry including live Display Lock readback."""
        telemetry = super().read_telemetry(hass, config)
        telemetry.display_lock_enabled = self.read_display_control(hass, config)
        return telemetry

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Handle Victron EVCS Modbus Reg 5050 Display Lock and delegate charge intents."""
        if intent.intent == ChargerIntentType.SET_DISPLAY_LOCK:
            if intent.display_enabled is None:
                return DispatchOutcome(
                    applied=False,
                    reason_code="invalid_display_lock_intent",
                    decision_summary="Display lock intent missing target boolean state.",
                )
            ok = await self.async_write_display_control(
                hass, config, bool(intent.display_enabled)
            )
            state_txt = "unlocked (enabled)" if intent.display_enabled else "locked"
            return DispatchOutcome(
                applied=ok,
                reason_code="display_lock_updated" if ok else "display_lock_failed",
                decision_summary=(
                    f"EVCS display {state_txt}."
                    if ok
                    else f"Failed writing EVCS display lock ({state_txt}) via Modbus Reg 5050."
                ),
                details={"display_enabled": bool(intent.display_enabled)},
            )

        return await super().async_execute_intent(hass, config, intent)
