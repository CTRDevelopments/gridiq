"""Zero-touch Tesla Wall Connector (Gen 3 / Universal) adapter with optional Tesla vehicle control delegation."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    EV_BACKEND_TESLA_WALL_CONNECTOR,
    PHASE_SINGLE,
    PHASE_THREE,
)
from ..base import (
    ChargerCapabilities,
    ChargerIntent,
    ChargerState,
    ChargerTelemetry,
    DispatchOutcome,
)
from ..discovery import (
    collect_platform_candidates,
    match_best_entity,
    read_float,
    read_str,
)
from .base_ha_charger import BaseHAChargerAdapter

_LOGGER = logging.getLogger(__name__)

_TWC_PLATFORMS: tuple[str, ...] = ("tesla_wall_connector",)
_TESLA_CONTROL_PLATFORMS: tuple[str, ...] = (
    "tesla_fleet",
    "teslemetry",
    "tessie",
    "tesla_custom",
)


class TeslaWallConnectorChargerAdapter(BaseHAChargerAdapter):
    """EV charger adapter for Tesla Wall Connector Gen 3 / Universal (`tesla_wall_connector`).

    Home Assistant's local LAN `tesla_wall_connector` integration provides real-time telemetry
    (`vehicle_connected`, `contactor_closed`, `status`, `vehicle_current`, `grid_voltage`,
    `phase_a/b/c_current`, `session_energy`) — its local HTTP API is read-only.

    - Live power: uses a mapped power sensor if present, otherwise computes live kW directly
      from `tesla_wall_connector` phase/vehicle current × voltage sensors automatically.
    - Active control: when optional Tesla vehicle control entities (`switch.*_charge` and/or
      `number.*_charging_amps` from Tesla Fleet / Tessie / Teslemetry) are mapped (or
      auto-discovered), GridIQ modulates charging through those entities while anchoring
      plug-in status and live power locally to the Wall Connector.
    - Telemetry-only fallback: when no control entities are mapped (e.g. non-Tesla EV),
      runs cleanly in read-only monitoring mode with zero failed write attempts.
    """

    adapter_id = EV_BACKEND_TESLA_WALL_CONNECTOR
    display_name = "Tesla Wall Connector — Gen 3 / Universal (Local Telemetry + Optional Control)"
    platforms = _TWC_PLATFORMS

    capabilities = ChargerCapabilities(
        supports_current_modulation=True,
        supports_display_lock=False,
        supports_phase_switching=False,
        supports_three_phase=True,
        min_amps=5,
        max_amps=32,
        amp_step=1,
        min_write_interval_s=30.0,
    )

    def effective_capabilities(self, config: dict[str, Any]) -> ChargerCapabilities:
        """Advertise live current modulation only when a delegated current-limit entity is mapped."""
        has_curr = bool(config.get(CONF_EV_CURRENT_LIMIT_ENTITY))
        return ChargerCapabilities(
            supports_current_modulation=has_curr,
            supports_display_lock=False,
            supports_phase_switching=False,
            supports_three_phase=True,
            min_amps=5,
            max_amps=32,
            amp_step=1,
            min_write_interval_s=30.0,
        )

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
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
        """Auto-discover local `tesla_wall_connector` telemetry + optional Tesla vehicle charge controls."""
        twc_cands = collect_platform_candidates(hass, _TWC_PLATFORMS)
        if not twc_cands:
            return {}

        has_3p = any(
            any(tok in str(c.get("entity_id", "")).lower() for tok in ("phase_b_current", "phase_c_current"))
            for c in twc_cands
        )
        discovered: dict[str, Any] = {
            CONF_EV_PHASE_MODE: PHASE_THREE if has_3p else PHASE_SINGLE,
        }

        power_eid = match_best_entity(
            twc_cands,
            domain="sensor",
            include_any=("power", "charging_power"),
            exclude=("energy", "voltage", "current", "max", "limit"),
            device_classes=("power",),
            require_power=True,
        )
        if power_eid:
            discovered[CONF_EV_POWER] = power_eid

        status_eid = match_best_entity(
            twc_cands,
            domain=("sensor", "binary_sensor"),
            include_any=("status", "vehicle_connected", "contactor_closed"),
            prefer=("status", "vehicle_connected"),
            prefer_domains=("sensor", "binary_sensor"),
            exclude=("uptime", "wifi", "mcu", "handle", "pcb", "voltage", "current"),
        )
        if status_eid:
            discovered[CONF_EV_STATUS_ENTITY] = status_eid

        sess_eid = match_best_entity(
            twc_cands,
            domain="sensor",
            include_any=("session_energy",),
            prefer=("session_energy",),
            device_classes=("energy",),
        )
        if sess_eid:
            discovered[CONF_EV_SESSION_ENERGY_ENTITY] = sess_eid

        veh_cands = collect_platform_candidates(hass, _TESLA_CONTROL_PLATFORMS)
        if veh_cands:
            sw_eid = match_best_entity(
                veh_cands,
                domain="switch",
                include_any=("charge", "charger"),
                prefer=("charge", "charger"),
                exclude=("port", "door", "sentry", "climate", "defrost", "heated", "grid", "storm", "backup", "export"),
            )
            if sw_eid:
                discovered[CONF_EV_CHARGE_SWITCH_ENTITY] = sw_eid

            curr_eid = match_best_entity(
                veh_cands,
                domain="number",
                include_any=("charging_amps", "charge_current", "charging_current"),
                prefer=("charging_amps", "charge_current"),
                exclude=("limit", "soc", "reserve", "backup"),
            )
            if curr_eid:
                discovered[CONF_EV_CURRENT_LIMIT_ENTITY] = curr_eid

        return discovered

    def _compute_twc_power_kw(self, hass: HomeAssistant) -> tuple[float | None, float | None]:
        """Compute live power (kW) & current (A) from local `tesla_wall_connector` current & voltage sensors."""
        twc_cands = collect_platform_candidates(hass, _TWC_PLATFORMS)
        if not twc_cands:
            return None, None

        contactor_eid = match_best_entity(
            twc_cands,
            domain="binary_sensor",
            include_any=("contactor_closed",),
        )
        if contactor_eid:
            c_state = (read_str(hass, contactor_eid) or "").strip().lower()
            if c_state in ("off", "false", "0"):
                return 0.0, 0.0

        total_w = 0.0
        total_a = 0.0
        phase_hits = 0
        for ph in ("phase_a", "phase_b", "phase_c"):
            c_eid = match_best_entity(twc_cands, domain="sensor", include_any=(f"{ph}_current",))
            v_eid = match_best_entity(twc_cands, domain="sensor", include_any=(f"{ph}_voltage",))
            c_val = read_float(hass, c_eid) if c_eid else None
            v_val = read_float(hass, v_eid) if v_eid else None
            if c_val is not None and c_val >= 0.0:
                eff_v = v_val if (v_val is not None and 100.0 <= v_val <= 280.0) else 230.0
                total_w += c_val * eff_v
                total_a = max(total_a, c_val)
                phase_hits += 1

        if phase_hits > 0:
            return round(total_w / 1000.0, 3), round(total_a, 1)

        vc_eid = match_best_entity(twc_cands, domain="sensor", include_any=("vehicle_current",))
        gv_eid = match_best_entity(twc_cands, domain="sensor", include_any=("grid_voltage",))
        vc = read_float(hass, vc_eid) if vc_eid else None
        if vc is not None and vc >= 0.0:
            gv = read_float(hass, gv_eid) if gv_eid else None
            eff_v = gv if (gv is not None and 100.0 <= gv <= 280.0) else 230.0
            return round((vc * eff_v) / 1000.0, 3), round(vc, 1)

        return None, None

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> ChargerTelemetry:
        """Read Tesla Wall Connector telemetry, synthesizing live power from current × voltage when needed."""
        tel = super().read_telemetry(hass, config)

        if not config.get(CONF_EV_POWER) or tel.power_kw == 0.0:
            calc_kw, calc_amps = self._compute_twc_power_kw(hass)
            if calc_kw is not None and (not config.get(CONF_EV_POWER) or calc_kw > 0.05):
                tel.power_kw = calc_kw
            if calc_amps is not None and tel.current_limit_a is None:
                tel.current_limit_a = calc_amps

        raw_st = (tel.raw_status or "").strip().lower()
        if tel.power_kw >= 0.20 or raw_st in ("charging", "charging_reduced", "starting"):
            tel.state = ChargerState.CHARGING
        elif raw_st in ("connected", "waiting_for_car", "waiting", "paused", "finished", "ready_to_charge", "on"):
            tel.state = ChargerState.CONNECTED
        elif raw_st in ("ready", "not_connected", "disconnected", "off", "booting"):
            tel.state = ChargerState.DISCONNECTED

        return tel

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Delegate control to mapped Tesla vehicle entities, or return clean read-only outcome."""
        if not config.get(CONF_EV_CHARGE_SWITCH_ENTITY) and not config.get(CONF_EV_CURRENT_LIMIT_ENTITY):
            return DispatchOutcome(
                applied=False,
                reason_code="telemetry_only",
                decision_summary=(
                    "Tesla Wall Connector local LAN API is read-only — map Tesla vehicle charge/amps "
                    "entities in EV Settings to enable active GridIQ control."
                ),
            )
        return await super().async_execute_intent(hass, config, intent)
