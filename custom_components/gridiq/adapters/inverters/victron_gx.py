"""Native Victron GX / Venus OS inverter adapter for GridIQ."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ...const import (
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_TEMP,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BMS_CHARGE_LIMIT_ENTITY,
    CONF_BMS_DISCHARGE_LIMIT_ENTITY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HOME_POWER,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    INVERTER_BACKEND_VICTRON_GX,
    PHASE_THREE,
)
from ..base import (
    DispatchOutcome,
    InverterCapabilities,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
)
from ..discovery import (
    read_float,
    collect_platform_candidates,
    match_best_entity,
    match_three_phase_family,
    read_str,
)
from .base_ha_entity import BaseHAEntityInverterAdapter

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "charge_station",
    "charging_station",
)

VEBUS_OPTION_KEYWORDS: dict[int, tuple[str, ...]] = {
    1: ("charger_only", "charger only", "1"),
    2: ("inverter_only", "inverter only", "off_grid", "off-grid", "2"),
    3: ("on", "on_grid", "on-grid", "3"),
    4: ("off", "4"),
}


def snap_victron_min_soc(soc_pct: float) -> int:
    """Snap ESS Minimum SoC to Victron's 5% register increments (clamped 0..100%)."""
    snapped = int(round(float(soc_pct) / 5.0) * 5)
    return max(0, min(100, snapped))


def parse_vebus_mode_value(raw_state: str | None) -> int | None:
    """Parse a Victron VE.Bus mode string or numeric register into canonical mode (1..4)."""
    if not raw_state:
        return None
    raw_norm = str(raw_state).strip().lower()
    if raw_norm in ("unknown", "unavailable", ""):
        return None
    for mode_int, keywords in VEBUS_OPTION_KEYWORDS.items():
        if raw_norm in keywords or any(
            kw in raw_norm for kw in keywords if len(kw) > 2
        ):
            return mode_int
    try:
        val = int(float(raw_norm))
        return val if val in VEBUS_OPTION_KEYWORDS else None
    except (ValueError, TypeError):
        return None


def resolve_vebus_select_option(
    hass: HomeAssistant, entity_id: str, desired_mode: int
) -> str | None:
    """Match canonical VE.Bus mode (1..4) against the target select entity's live options."""
    keywords = VEBUS_OPTION_KEYWORDS.get(desired_mode, ())
    if not keywords:
        return None
    st = hass.states.get(entity_id)
    options = (
        list(st.attributes.get("options") or [])
        if (st is not None and st.attributes)
        else []
    )
    for opt in options:
        if str(opt).strip().lower() in keywords:
            return str(opt)
    for opt in options:
        opt_norm = str(opt).strip().lower()
        if any(kw in opt_norm for kw in keywords if len(kw) > 2):
            return str(opt)
    return keywords[0]


class VictronGXInverterAdapter(BaseHAEntityInverterAdapter):
    """Inverter adapter for the native Home Assistant Victron GX / MQTT integration."""

    adapter_id = INVERTER_BACKEND_VICTRON_GX
    display_name = "Victron GX / MQTT (Auto-Detected)"
    platforms = _VICTRON_PLATFORMS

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
        """Format live signed grid setpoint in Watts for the dispatch register sensor."""
        return f"{-target_export_w}W"

    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return Victron GX specific telemetry and ESS control keys."""
        is_three = config.get(CONF_PHASE_MODE) == PHASE_THREE
        keys: list[str] = [
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_BATTERY_TEMP,
            CONF_BATTERY_VOLTAGE_ENTITY,
            CONF_BMS_CHARGE_LIMIT_ENTITY,
            CONF_BMS_DISCHARGE_LIMIT_ENTITY,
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
                CONF_GX_GRID_SETPOINT_ENTITY,
                CONF_GX_MIN_SOC_ENTITY,
                CONF_GX_VEBUS_MODE_ENTITY,
                CONF_GRID_SWITCH_POSITION,
            )
        )
        return tuple(keys)

    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Strictly discover Victron GX telemetry, consistent 3-phase families, and ESS controls."""
        candidates = collect_platform_candidates(hass, _VICTRON_PLATFORMS)
        if not candidates:
            return {}

        discovered: dict[str, Any] = {}

        # 1. Battery SoC (%) and Battery DC Power (W/kW)
        soc_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_soc",
                "system_soc",
                "soc",
                "state_of_charge",
                "state of charge",
                "battery_percentage",
            ),
            prefer=("gx_device", "system_0", "system", "battery"),
            exclude=(
                "minimum",
                "min_soc",
                "active_soc",
                "target",
                "limit",
                "cell",
                *_EV_EXCLUDE,
            ),
            device_classes=("battery",),
        )
        if soc_eid:
            discovered[CONF_BATTERY_SOC] = soc_eid

        batt_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "battery_power",
                "dc_battery_power",
                "battery power",
                "dc power",
            ),
            prefer=("gx_device", "system_0", "system", "battery"),
            exclude=(
                "voltage",
                "current",
                "temperature",
                "soc",
                "energy",
                "yield",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if batt_pwr_eid:
            discovered[CONF_BATTERY_POWER] = batt_pwr_eid

        batt_temp_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "minimum_cell_temperature",
                "min_cell_temperature",
                "minimum cell temperature",
                "battery_temperature",
                "battery_temp",
            ),
            prefer=(
                "minimum_cell_temperature",
                "min_cell",
                "minimum",
                "battery_temperature",
                "battery",
                "bms",
            ),
            exclude=(
                "maximum",
                "max_cell",
                "cell_id",
                "cell id",
                "alarm",
                "inverter",
                "ambient",
                "outdoor",
                "indoor",
                "room",
                "heat_pump",
                "mppt",
                *_EV_EXCLUDE,
            ),
            device_classes=("temperature",),
        )
        if batt_temp_eid:
            discovered[CONF_BATTERY_TEMP] = batt_temp_eid

        batt_volt_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("dc_bus_voltage", "dc_battery_voltage", "battery_voltage"),
            prefer=("dc_bus_voltage", "dc_battery_voltage", "battery_voltage"),
            exclude=(
                "cell",
                "minimum",
                "maximum",
                "limit",
                "cvl",
                "alarm",
                "pv",
                "solar",
                "grid",
                *_EV_EXCLUDE,
            ),
            device_classes=("voltage",),
        )
        if batt_volt_eid:
            discovered[CONF_BATTERY_VOLTAGE_ENTITY] = batt_volt_eid

        bms_ccl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "charge_current_limit",
                "charge current limit",
                "bms_charge_current_limit",
                "ccl",
            ),
            prefer=("charge_current_limit", "ccl", "battery", "bms"),
            exclude=("discharge", "ac_input", "grid", "alarm", *_EV_EXCLUDE),
            device_classes=("current", "power"),
        )
        if bms_ccl_eid:
            discovered[CONF_BMS_CHARGE_LIMIT_ENTITY] = bms_ccl_eid

        bms_dcl_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "discharge_current_limit",
                "discharge current limit",
                "bms_discharge_current_limit",
                "dcl",
            ),
            prefer=("discharge_current_limit", "dcl", "battery", "bms"),
            exclude=("ac_input", "grid", "alarm", *_EV_EXCLUDE),
            device_classes=("current", "power"),
        )
        if bms_dcl_eid:
            discovered[CONF_BMS_DISCHARGE_LIMIT_ENTITY] = bms_dcl_eid

        # 2. Solar PV Live Power (W/kW) and Daily PV Yield (kWh)
        pv_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "pv_power",
                "solar_power",
                "pv power",
                "solar power",
                "dc_pv",
            ),
            prefer=("gx_device", "system_0", "system", "total", "dc"),
            exclude=(
                "voltage",
                "current",
                "yield",
                "energy",
                "daily",
                "today",
                "forecast",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if pv_pwr_eid:
            discovered[CONF_PV_POWER] = pv_pwr_eid

        pv_daily_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "yield_today",
                "pv_yield",
                "solar_yield",
                "daily_pv",
                "solar_today",
            ),
            prefer=("yield_today", "today", "daily"),
            exclude=("yesterday", "total", "lifetime", "power", "gx_device_pv_energy", "pv_energy", *_EV_EXCLUDE),
            device_classes=("energy",),
            require_energy=True,
        )
        if pv_daily_eid:
            discovered[CONF_PV_DAILY] = pv_daily_eid

        # 3. Grid Power (Total + Consistent L1/L2/L3 Family)
        grid_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=("grid_power", "grid power", "ac_in_power"),
            prefer=("gx_device", "system_0", "system", "grid", "total"),
            exclude=(
                "setpoint",
                "energy",
                "import",
                "export",
                "forward",
                "reverse",
                "frequency",
                "voltage",
                "current",
                "l1",
                "l2",
                "l3",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if grid_pwr_eid:
            discovered[CONF_GRID_POWER] = grid_pwr_eid

        grid_phase_map = match_three_phase_family(
            candidates,
            families=(
                ("grid_power", "grid power", "grid"),
                ("ac_in", "ac in", "ac_input", "ac input"),
            ),
            prefer=("gx_device", "system_0", "system", "grid", "power"),
            exclude=(
                "setpoint",
                "energy",
                "import",
                "export",
                "forward",
                "reverse",
                "frequency",
                "voltage",
                "current",
                "consumption",
                "loads",
                "critical",
                "ac_out",
                "ac out",
                "pv",
                "solar",
                "battery",
                *_EV_EXCLUDE,
            ),
            require_power=True,
        )
        for phase_tok, conf_key in (
            ("l1", CONF_GRID_POWER_L1),
            ("l2", CONF_GRID_POWER_L2),
            ("l3", CONF_GRID_POWER_L3),
        ):
            if grid_phase_map.get(phase_tok):
                discovered[conf_key] = grid_phase_map[phase_tok]

        # 4. Total Home / AC Consumption + Consistent L1/L2/L3 Load Family
        home_pwr_eid = match_best_entity(
            candidates,
            domain="sensor",
            include_any=(
                "ac_consumption",
                "ac consumption",
                "consumption_power",
                "consumption power",
                "ac_loads",
                "ac loads",
                "loads_power",
                "home_power",
                "consumption",
            ),
            prefer=("gx_device", "system_0", "system", "total", "ac_consumption"),
            exclude=(
                "energy",
                "l1",
                "l2",
                "l3",
                "grid",
                "ac_in",
                "ac in",
                "pv",
                "battery",
                *_EV_EXCLUDE,
            ),
            device_classes=("power",),
            require_power=True,
        )
        if home_pwr_eid:
            discovered[CONF_HOME_POWER] = home_pwr_eid

        load_phase_map = match_three_phase_family(
            candidates,
            families=(
                ("consumption_power", "consumption power", "ac_consumption", "ac consumption", "consumption"),
                ("critical_loads", "critical loads", "ac_out", "ac out", "ac_output", "ac output"),
                ("ac_loads", "ac loads", "loads", "load"),
            ),
            prefer=("gx_device", "system_0", "system", "consumption", "power"),
            exclude=(
                "voltage",
                "current",
                "energy",
                "frequency",
                "grid",
                "ac_in",
                "ac in",
                "ac_input",
                "ac input",
                "pv",
                "solar",
                "battery",
                "inverter",
                "genset",
                "generator",
                *_EV_EXCLUDE,
            ),
            require_power=True,
        )
        for phase_tok, conf_key in (
            ("l1", CONF_PHASE_L1),
            ("l2", CONF_PHASE_L2),
            ("l3", CONF_PHASE_L3),
        ):
            if load_phase_map.get(phase_tok):
                discovered[conf_key] = load_phase_map[phase_tok]

        # 5. Writable Victron GX ESS Controls
        setpoint_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "grid_setpoint",
                "ac_power_setpoint",
                "ess_grid_setpoint",
                "grid setpoint",
                "ess_setpoint",
            ),
            prefer=("gx_device", "system_0", "system", "settings", "ess"),
            exclude=("battery", "soc", "current", *_EV_EXCLUDE),
        )
        if setpoint_eid:
            discovered[CONF_GX_GRID_SETPOINT_ENTITY] = setpoint_eid

        feed_in_eid = match_best_entity(
            candidates,
            domain=("number", "switch"),
            include_any=(
                "max_feed_in",
                "maximum_system_grid_feed_in",
                "grid_feed_in_limit",
                "excess_solar_feed_in",
                "feed_in_excess",
                "dc_coupled_pv_feed_in",
            ),
            prefer=("max_feed_in", "maximum_system_grid_feed_in", "excess_solar_feed_in"),
            exclude=("setpoint", "battery", "soc", *_EV_EXCLUDE),
        )
        if feed_in_eid:
            discovered[CONF_EXPORT_LIMIT_ENTITY] = feed_in_eid

        min_soc_eid = match_best_entity(
            candidates,
            domain="number",
            include_any=(
                "ess_min_soc_limit",
                "min_soc_limit",
                "minimum_soc",
                "min_soc",
                "minimum soc",
                "min soc",
            ),
            prefer=("gx_device", "system_0", "system", "settings", "ess", "batterylife"),
            exclude=("active", "generator", *_EV_EXCLUDE),
        )
        if min_soc_eid:
            discovered[CONF_GX_MIN_SOC_ENTITY] = min_soc_eid

        # Strictly require live VE.Bus inverter options ('inverter_only' AND 'charger_only')
        vebus_mode_eid = match_best_entity(
            candidates,
            domain="select",
            prefer=("vebus", "inverter", "multiplus", "quattro", "switch_position", "mode"),
            exclude=(
                "vrm",
                "portal",
                "access",
                "ess_mode",
                "ess mode",
                "dess_mode",
                "dess mode",
                "charge_mode",
                "charger_mode",
                "chargers",
                "solar",
                "mppt",
                "relay",
                "generator",
                "dvcc",
                "bms",
                "display",
                *_EV_EXCLUDE,
            ),
            require_options_all=("inverter_only", "charger_only"),
        )
        if vebus_mode_eid:
            discovered[CONF_GX_VEBUS_MODE_ENTITY] = vebus_mode_eid

        return discovered

    def read_vebus_mode(self, hass: HomeAssistant, config: dict[str, Any]) -> int | None:
        """Read canonical VE.Bus mode (1..4) from GX select entity or fallback sensor."""
        mode_eid = config.get(CONF_GX_VEBUS_MODE_ENTITY)
        if mode_eid:
            parsed = parse_vebus_mode_value(read_str(hass, mode_eid))
            if parsed is not None:
                return parsed
        return parse_vebus_mode_value(read_str(hass, config.get(CONF_GRID_SWITCH_POSITION)))

    def read_vebus_raw_state(self, hass: HomeAssistant, config: dict[str, Any]) -> str:
        """Return raw diagnostic string for the VE.Bus mode entity or switch sensor."""
        mode_eid = config.get(CONF_GX_VEBUS_MODE_ENTITY)
        if mode_eid:
            val = read_str(hass, mode_eid)
            if val:
                return val
        return read_str(hass, config.get(CONF_GRID_SWITCH_POSITION))

    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read normalized Victron GX telemetry including live VE.Bus island state."""
        telemetry = super().read_telemetry(hass, config)
        mode = self.read_vebus_mode(hass, config)
        telemetry.raw_mode = self.read_vebus_raw_state(hass, config)
        telemetry.grid_connected = mode not in (2, 4)
        return telemetry

    async def async_write_grid_setpoint(
        self, hass: HomeAssistant, config: dict[str, Any], signed_grid_w: float
    ) -> bool:
        """Write ESS Grid Setpoint in Watts (+import / -export) to Victron GX number entity."""
        setpoint_eid = config.get(CONF_GX_GRID_SETPOINT_ENTITY)
        if not setpoint_eid:
            _LOGGER.warning("Victron GX Grid Setpoint entity not configured; skipping write")
            return False
        clamped_w = float(max(-65000, min(65000, int(round(signed_grid_w)))))
        ok, _ = await self._async_set_number(
            hass, setpoint_eid, clamped_w, step_override=1.0, tolerance=5.0
        )
        return ok

    async def async_write_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any], soc_pct: float
    ) -> bool:
        """Write 5%-stepped ESS Minimum SoC (%) to Victron GX number entity."""
        min_soc_eid = config.get(CONF_GX_MIN_SOC_ENTITY)
        if not min_soc_eid:
            _LOGGER.warning("Victron GX ESS Min SoC entity not configured; skipping write")
            return False
        max_soc = float(max(10, min(100, self.capabilities.max_writable_reserve_soc)))
        snapped = float(snap_victron_min_soc(min(max_soc, float(soc_pct))))
        ok, _ = await self._async_set_number(
            hass, min_soc_eid, snapped, step_override=5.0, tolerance=0.5
        )
        return ok

    async def async_write_vebus_mode(
        self, hass: HomeAssistant, config: dict[str, Any], desired_mode: int
    ) -> bool:
        """Write VE.Bus inverter switch mode (1=Charger, 2=Inverter, 3=On, 4=Off)."""
        mode_eid = config.get(CONF_GX_VEBUS_MODE_ENTITY)
        if not mode_eid:
            _LOGGER.warning("Victron GX VE.Bus Mode entity not configured; skipping write")
            return False
        option = resolve_vebus_select_option(hass, mode_eid, desired_mode)
        if not option:
            return False
        ok, _ = await self._async_set_select(hass, mode_eid, option)
        return ok

    def _has_any_control_entity(self, config: dict[str, Any]) -> bool:
        """Return True if any Victron GX control entity is mapped."""
        return any(
            config.get(k)
            for k in (
                CONF_GX_GRID_SETPOINT_ENTITY,
                CONF_GX_MIN_SOC_ENTITY,
                CONF_GX_VEBUS_MODE_ENTITY,
            )
        )

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Read back Victron GX Grid Setpoint and Minimum SoC to confirm restoration."""
        setpoint_eid = config.get(CONF_GX_GRID_SETPOINT_ENTITY)
        if setpoint_eid:
            if not self._is_entity_available(hass, str(setpoint_eid)):
                return False
            cur_sp = read_float(hass, str(setpoint_eid))
            if cur_sp is None or abs(cur_sp - 0.0) > 5.0:
                return False
        min_soc_eid = config.get(CONF_GX_MIN_SOC_ENTITY)
        if intent.target_soc_pct is not None and min_soc_eid:
            if not self._is_entity_available(hass, str(min_soc_eid)):
                return False
            cur_soc = self.read_min_soc(hass, config)
            max_soc = float(max(10, min(100, self.capabilities.max_writable_reserve_soc)))
            expected_soc = float(snap_victron_min_soc(min(max_soc, float(intent.target_soc_pct))))
            if cur_soc is None or abs(cur_soc - expected_soc) > 0.5:
                return False
        return True

    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Translate abstract GridIQ InverterIntent into Victron GX ESS commands."""
        actions: list[str] = []

        if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
            await self.async_write_grid_setpoint(hass, config, 0.0)
            details: dict[str, Any] = {"vebus_mode": 2, "grid_setpoint_w": 0}
            if intent.target_soc_pct is not None and config.get(CONF_GX_MIN_SOC_ENTITY):
                if await self.async_write_min_soc(hass, config, intent.target_soc_pct):
                    details["min_soc_pct"] = snap_victron_min_soc(intent.target_soc_pct)
            ok = await self.async_write_vebus_mode(hass, config, 2)
            if ok:
                return DispatchOutcome(
                    applied=True,
                    reason_code="islanded_off_grid",
                    decision_summary=intent.reason or "Islanded off-grid (VE.Bus Inverter Only, 0 W)",
                    details=details,
                )
            return DispatchOutcome(
                applied=False,
                reason_code="vebus_island_failed",
                decision_summary="Failed switching Victron VE.Bus to Inverter Only — check VE.Bus Mode entity.",
            )

        # Active grid-connected intents require VE.Bus mode = On (3); SAFE_PARK leaves untouched VE.Bus alone
        if (
            intent.intent != InverterIntentType.SAFE_PARK
            and config.get(CONF_GX_VEBUS_MODE_ENTITY)
        ):
            current_mode = self.read_vebus_mode(hass, config)
            if current_mode != 3:
                reconnected = await self.async_write_vebus_mode(hass, config, 3)
                if not reconnected:
                    return DispatchOutcome(
                        applied=False,
                        reason_code="vebus_reconnect_failed",
                        decision_summary=(
                            f"Holding 0 W — failed switching VE.Bus from '{self.read_vebus_raw_state(hass, config)}' to On."
                        ),
                    )
                actions.append("vebus=On")

        if intent.intent in (InverterIntentType.SELF_USE, InverterIntentType.SAFE_PARK):
            ok_sp = await self.async_write_grid_setpoint(hass, config, 0.0)
            if ok_sp:
                actions.append("setpoint=0W")
            ok_soc = True
            if intent.target_soc_pct is not None and config.get(CONF_GX_MIN_SOC_ENTITY):
                ok_soc = await self.async_write_min_soc(hass, config, intent.target_soc_pct)
                if ok_soc:
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            ok_all = bool(ok_sp and ok_soc)
            return DispatchOutcome(
                applied=ok_all,
                reason_code=(
                    "self_use_applied"
                    if ok_all
                    else (
                        "restore_verification_failed"
                        if (intent.intent == InverterIntentType.SAFE_PARK and ok_sp and ok_soc)
                        else "setpoint_write_failed"
                    )
                ),
                decision_summary=(
                    intent.reason or f"Self-Use ({', '.join(actions)})"
                    if ok_all
                    else "Victron GX write failed or readback did not match saved state."
                ),
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.HOLD_BATTERY:
            ok_sp = await self.async_write_grid_setpoint(hass, config, 0.0)
            if ok_sp:
                actions.append("setpoint=0W")
            ok_soc = False
            if intent.target_soc_pct is not None and config.get(CONF_GX_MIN_SOC_ENTITY):
                ok_soc = await self.async_write_min_soc(hass, config, intent.target_soc_pct)
                if ok_soc:
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            return DispatchOutcome(
                applied=ok_sp or ok_soc,
                reason_code="hold_applied" if (ok_sp or ok_soc) else "hold_write_failed",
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
            if intent.target_soc_pct is not None and config.get(CONF_GX_MIN_SOC_ENTITY):
                if await self.async_write_min_soc(hass, config, intent.target_soc_pct):
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            return DispatchOutcome(
                applied=ok_sp,
                reason_code="force_charge_applied" if ok_sp else "charge_write_failed",
                decision_summary=intent.reason or f"Force charging ({', '.join(actions)})",
                details={"actions": actions},
            )

        if intent.intent == InverterIntentType.FORCE_EXPORT:
            export_w = (
                max(0.0, float(intent.target_power_kw) * 1000.0)
                if intent.target_power_kw is not None
                else 0.0
            )
            if intent.target_soc_pct is not None and config.get(CONF_GX_MIN_SOC_ENTITY):
                if await self.async_write_min_soc(hass, config, intent.target_soc_pct):
                    actions.append(f"min_soc={snap_victron_min_soc(intent.target_soc_pct)}%")
            ok_sp = await self.async_write_grid_setpoint(hass, config, -export_w)
            if ok_sp:
                actions.append(f"setpoint=-{int(round(export_w))}W")
            return DispatchOutcome(
                applied=ok_sp,
                reason_code="force_export_applied" if ok_sp else "export_write_failed",
                decision_summary=intent.reason or f"Exporting ({', '.join(actions)})",
                details={"actions": actions},
            )

        return DispatchOutcome(
            applied=False,
            reason_code="unknown_intent",
            decision_summary=f"Unhandled Victron GX intent: {intent.intent}",
        )
