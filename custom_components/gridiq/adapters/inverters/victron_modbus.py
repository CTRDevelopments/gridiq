"""Direct Victron GX / Cerbo Modbus TCP inverter adapter for GridIQ."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_SLAVE_ID,
    CONF_HOME_POWER,
    CONF_MIN_SOC_ENTITY,
    CONF_MODBUS_HUB,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_VEBUS_SLAVE_ID,
    INVERTER_BACKEND_MODBUS,
    PHASE_THREE,
    REG_GRID_SETPOINT,
    REG_MIN_SOC,
    REG_VEBUS_SWITCH,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import collect_platform_candidates, match_best_entity, read_float, read_str
from .base_ha_entity import BaseHAEntityInverterAdapter
from .victron_gx import parse_vebus_mode_value, snap_victron_min_soc

_LOGGER = logging.getLogger(__name__)


class VictronModbusInverterAdapter(BaseHAEntityInverterAdapter):
    """Inverter adapter writing directly to Victron Cerbo GX & VE.Bus Modbus registers."""

    adapter_id = INVERTER_BACKEND_MODBUS
    display_name = "Victron GX / Cerbo (Direct Modbus TCP)"
    platforms = ("modbus",)

    capabilities = InverterCapabilities(
        supports_direct_export_kw=True,
        supports_direct_charge_kw=True,
        supports_hold_mode=True,
        supports_min_soc_write=True,
        supports_island_mode=True,
        supports_three_phase=True,
        supports_split_grid_sensors=False,
        requires_keepalive_refresh=False,
        grid_setpoint_includes_house_load=True,
        supports_idle_anti_import_buffer=True,
        min_soc_step_pct=5,
    )

    def format_dispatch_display(
        self, intent: InverterIntent, target_export_w: int
    ) -> str:
        """Format unsigned 16-bit Modbus Register 2700 value for the dispatch register sensor."""
        return str((0 - target_export_w) % 65536)

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return Modbus TCP hub/slave parameters and telemetry fields."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_PV_POWER,
            CONF_PV_DAILY,
        ]
        if is_three:
            keys.extend(
                (
                    CONF_GRID_POWER_L1,
                    CONF_GRID_POWER_L2,
                    CONF_GRID_POWER_L3,
                    CONF_PHASE_L1,
                    CONF_PHASE_L2,
                    CONF_PHASE_L3,
                )
            )
        else:
            keys.extend((CONF_GRID_POWER, CONF_HOME_POWER))

        keys.extend(
            (
                CONF_MODBUS_HUB,
                CONF_GX_SLAVE_ID,
                CONF_VEBUS_SLAVE_ID,
                CONF_MIN_SOC_ENTITY,
                CONF_GRID_SWITCH_POSITION,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Discover optional Modbus Reg 2901 Minimum SoC readback entity if configured in HA."""
        candidates = collect_platform_candidates(hass, self.platforms)
        if not candidates:
            return {}
        discovered: dict[str, Any] = {}
        min_soc_eid = match_best_entity(
            candidates,
            domain=("sensor", "number", "input_number"),
            include_any=("ess_minimum_soc", "minimum_soc", "min_soc", "2901"),
            prefer=("victron", "ess", "minimum_soc", "2901"),
            exclude=("ev", "evcs", "target", "battery_soc"),
        )
        if min_soc_eid:
            discovered[CONF_MIN_SOC_ENTITY] = min_soc_eid
        return discovered

    def read_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> float | None:
        """Read current ESS Minimum SoC (%) from mapped Register 2901 sensor/number."""
        eid = config.get(CONF_MIN_SOC_ENTITY)
        if not eid:
            return None
        val = read_float(hass, str(eid))
        if val is None:
            return None
        st = hass.states.get(str(eid))
        unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip()
        if unit != "%" and 100.0 < val <= 1000.0:
            val = val / 10.0
        if 0.0 <= val <= 100.0:
            return round(float(val), 1)
        return None

    def read_vebus_mode(self, hass: HomeAssistant, config: dict[str, Any]) -> int | None:
        """Read VE.Bus switch position (1..4) from configured Modbus readback sensor."""
        return parse_vebus_mode_value(read_str(hass, config.get(CONF_GRID_SWITCH_POSITION)))

    def read_vebus_raw_state(self, hass: HomeAssistant, config: dict[str, Any]) -> str:
        """Return raw diagnostic string for the VE.Bus switch position sensor."""
        return read_str(hass, config.get(CONF_GRID_SWITCH_POSITION))

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read normalized telemetry plus Modbus VE.Bus island status."""
        telemetry = super().read_telemetry(hass, config)
        mode = self.read_vebus_mode(hass, config)
        telemetry.raw_mode = self.read_vebus_raw_state(hass, config)
        telemetry.grid_connected = mode not in (2, 4)
        return telemetry

    async def _async_write_register(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        slave: int,
        address: int,
        value: int,
    ) -> bool:
        """Write a single Modbus holding register via Home Assistant's modbus service."""
        if not hass.services.has_service("modbus", "write_register"):
            _LOGGER.debug("modbus.write_register unavailable; skipping reg %s", address)
            return False

        hub = str(config.get(CONF_MODBUS_HUB) or "victron").strip()
        try:
            await hass.services.async_call(
                "modbus",
                "write_register",
                {
                    "hub": hub,
                    "address": int(address),
                    "value": int(value),
                    "slave": int(slave),
                },
                blocking=True,
            )
            return True
        except Exception as err:
            _LOGGER.error(
                "GridIQ Modbus write failed (hub=%s, slave=%s, reg=%s, val=%s): %s",
                hub,
                slave,
                address,
                value,
                err,
            )
            return False

    async def async_write_grid_setpoint(
        self, hass: HomeAssistant, config: dict[str, Any], signed_grid_w: float
    ) -> bool:
        """Write signed 16-bit ESS Grid Setpoint (+import / -export) to Register 2700."""
        clamped_w = max(-32000, min(32000, int(round(signed_grid_w))))
        gx_slave = int(config.get(CONF_GX_SLAVE_ID, 100))
        reg_val = clamped_w % 65536
        return await self._async_write_register(
            hass, config, gx_slave, REG_GRID_SETPOINT, reg_val
        )

    async def async_write_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any], soc_pct: float
    ) -> bool:
        """Write 5%-stepped ESS Minimum SoC (0.1% scale) to Register 2901."""
        snapped = snap_victron_min_soc(soc_pct)
        gx_slave = int(config.get(CONF_GX_SLAVE_ID, 100))
        return await self._async_write_register(
            hass, config, gx_slave, REG_MIN_SOC, snapped * 10
        )

    async def async_write_vebus_mode(
        self, hass: HomeAssistant, config: dict[str, Any], desired_mode: int
    ) -> bool:
        """Write VE.Bus switch mode (1..4) to Register 33."""
        vebus_slave = int(config.get(CONF_VEBUS_SLAVE_ID, 227))
        return await self._async_write_register(
            hass, config, vebus_slave, REG_VEBUS_SWITCH, int(desired_mode)
        )

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Victron Modbus TCP writes holding registers directly via modbus.write_register."""
        return True

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Verify restored Victron Modbus settings via mapped readback sensors."""
        if intent.target_soc_pct is not None and config.get(CONF_MIN_SOC_ENTITY):
            cur_soc = self.read_min_soc(hass, config)
            expected_soc = float(snap_victron_min_soc(intent.target_soc_pct))
            if cur_soc is None or abs(cur_soc - expected_soc) > 0.5:
                return False
        return True

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Translate abstract GridIQ InverterIntent into Victron Modbus TCP writes."""
        actions: list[str] = []

        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            await self.async_write_grid_setpoint(hass, config, 0.0)
            details: dict[str, Any] = {"vebus_mode": 2, "grid_setpoint_w": 0}
            if intent.target_soc_pct is not None:
                if await self.async_write_min_soc(hass, config, intent.target_soc_pct):
                    details["min_soc_pct"] = snap_victron_min_soc(intent.target_soc_pct)
            ok = await self.async_write_vebus_mode(hass, config, 2)
            return DispatchOutcome(
                applied=ok,
                reason_code="islanded_off_grid" if ok else "vebus_island_failed",
                decision_summary=(
                    intent.reason or "Islanded off-grid (VE.Bus Reg 33 = 2, 0 W)"
                    if ok
                    else "Modbus write failed switching VE.Bus to Inverter Only."
                ),
                details=details,
            )

        if intent.intent != InverterIntentType.SAFE_PARK:
            current_mode = self.read_vebus_mode(hass, config)
            if current_mode is not None and current_mode != 3:
                if not await self.async_write_vebus_mode(hass, config, 3):
                    return DispatchOutcome(
                        applied=False,
                        reason_code="vebus_reconnect_failed",
                        decision_summary="Holding 0 W — Modbus write failed switching VE.Bus back to On.",
                    )
                actions.append("vebus=On")

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            ok_sp = await self.async_write_grid_setpoint(hass, config, 0.0)
            if ok_sp:
                actions.append("setpoint=0W")
            ok_soc = True
            if intent.target_soc_pct is not None:
                ok_soc = await self.async_write_min_soc(hass, config, intent.target_soc_pct)
                if ok_soc:
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            ok_all = bool(ok_sp and ok_soc)
            if intent.intent == InverterIntentType.SAFE_PARK and ok_all and intent.verify_after_write:
                ok_all = self.verify_restored(hass, config, intent)
            return DispatchOutcome(
                applied=ok_all,
                reason_code=(
                    "self_use_applied"
                    if ok_all
                    else (
                        "restore_verification_failed"
                        if (intent.intent == InverterIntentType.SAFE_PARK and ok_sp and ok_soc)
                        else "modbus_write_failed"
                    )
                ),
                decision_summary=(
                    intent.reason or f"Self-Use ({', '.join(actions)})"
                    if ok_all
                    else "Victron Modbus write failed or readback did not match saved state."
                ),
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            ok_sp = await self.async_write_grid_setpoint(hass, config, 0.0)
            if ok_sp:
                actions.append("setpoint=0W")
            ok_soc = False
            if intent.target_soc_pct is not None:
                ok_soc = await self.async_write_min_soc(hass, config, intent.target_soc_pct)
                if ok_soc:
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            return DispatchOutcome(
                applied=ok_sp or ok_soc,
                reason_code="hold_applied" if (ok_sp or ok_soc) else "modbus_write_failed",
                decision_summary=intent.reason or f"Holding battery ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_CHARGE:
            charge_w = (
                max(0.0, float(intent.target_power_kw) * 1000.0)
                if intent.target_power_kw is not None
                else 0.0
            )
            ok_sp = await self.async_write_grid_setpoint(hass, config, charge_w)
            if ok_sp:
                actions.append(f"setpoint=+{int(round(charge_w))}W")
            ok_soc = True
            if intent.target_soc_pct is not None:
                ok_soc = await self.async_write_min_soc(hass, config, intent.target_soc_pct)
                if ok_soc:
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            ok_all = bool(ok_sp and ok_soc)
            return DispatchOutcome(
                applied=ok_all,
                reason_code="force_charge_applied" if ok_all else "modbus_write_failed",
                decision_summary=intent.reason or f"Force charging ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            export_w = (
                max(0.0, float(intent.target_power_kw) * 1000.0)
                if intent.target_power_kw is not None
                else 0.0
            )
            if intent.target_soc_pct is not None:
                if await self.async_write_min_soc(hass, config, intent.target_soc_pct):
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            ok_sp = await self.async_write_grid_setpoint(hass, config, -export_w)
            if ok_sp:
                actions.append(f"setpoint=-{int(round(export_w))}W")
            return DispatchOutcome(
                applied=ok_sp,
                reason_code="force_export_applied" if ok_sp else "modbus_write_failed",
                decision_summary=intent.reason or f"Exporting ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled Victron Modbus intent: {intent.intent}",
        )
