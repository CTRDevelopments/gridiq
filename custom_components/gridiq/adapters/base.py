"""Base contracts, capability flags, telemetry models, and dispatch intents for GridIQ."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


class InverterIntentType(StrEnum):
    """Hardware-agnostic operating intents for an inverter / ESS."""

    SELF_USE = "self_use"
    HOLD_BATTERY = "hold_battery"
    FORCE_CHARGE = "force_charge"
    FORCE_EXPORT = "force_export"
    ISLAND_OFF_GRID = "island_off_grid"
    SAFE_PARK = "safe_park"


class ChargerState(StrEnum):
    """Canonical EV charger connection and charging states."""

    DISCONNECTED = "disconnected"
    CONNECTED_IDLE = "connected_idle"
    CHARGING = "charging"
    CHARGED = "charged"
    FAULT = "fault"
    UNKNOWN = "unknown"


class ChargerIntentType(StrEnum):
    """Hardware-agnostic control intents for an EV charger."""

    STOP = "stop"
    START = "start"
    SET_CURRENT = "set_current"
    SET_DISPLAY_LOCK = "set_display_lock"


class VehiclePlugState(StrEnum):
    """Canonical plug-in state reported by a vehicle integration."""

    PLUGGED = "plugged"
    UNPLUGGED = "unplugged"
    UNKNOWN = "unknown"


class VehicleLocationState(StrEnum):
    """Canonical geofence presence state for a vehicle."""

    HOME = "home"
    AWAY = "away"
    UNKNOWN = "unknown"


class HeatPumpOperatingMode(StrEnum):
    """Canonical operating states reported by a heat pump integration."""

    HEATING = "heating"
    DHW = "dhw"
    COOLING = "cooling"
    DEFROST = "defrost"
    STANDBY = "standby"
    OFF = "off"
    UNKNOWN = "unknown"


class HeatPumpIntentType(StrEnum):
    """Hardware-agnostic control intents for a heat pump / DHW / diverter system."""

    SET_FLOW_TEMP = "set_flow_temp"
    SET_ROOM_TEMP = "set_room_temp"
    SET_HEATING_CURVE = "set_heating_curve"
    SET_ROOM_MODULATION = "set_room_modulation"
    BOOST_DHW = "boost_dhw"
    CANCEL_DHW_BOOST = "cancel_dhw_boost"
    SET_DHW_TEMP = "set_dhw_temp"
    BOOST_DIVERTER = "boost_diverter"
    CANCEL_DIVERTER = "cancel_diverter"
    PAUSE_HEATING = "pause_heating"
    RESUME_AUTO = "resume_auto"


@dataclass(frozen=True)
class InverterCapabilities:
    """Feature flags advertised by an inverter adapter."""

    supports_direct_export_kw: bool = False
    supports_direct_charge_kw: bool = False
    supports_hold_mode: bool = False
    supports_min_soc_write: bool = False
    supports_island_mode: bool = False
    supports_three_phase: bool = False
    supports_split_grid_sensors: bool = False
    requires_keepalive_refresh: bool = False
    grid_setpoint_includes_house_load: bool = False
    supports_idle_anti_import_buffer: bool = False
    min_soc_step_pct: int = 1
    max_writable_reserve_soc: int = 100
    supports_battery_temp: bool = False
    supports_bms_power_limits: bool = False
    supports_battery_preheat: bool = False
    supports_pv_curtailment: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize capabilities for WebSocket / frontend exposure."""
        return asdict(self)


@dataclass(frozen=True)
class ChargerCapabilities:
    """Feature flags and electrical limits advertised by an EV charger adapter."""

    supports_current_modulation: bool = False
    supports_display_lock: bool = False
    supports_phase_switching: bool = False
    supports_three_phase: bool = False
    min_amps: int = 6
    max_amps: int = 32
    amp_step: int = 1
    min_write_interval_s: float = 15.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize capabilities for WebSocket / frontend exposure."""
        return asdict(self)


@dataclass(frozen=True)
class VehicleCapabilities:
    """Feature flags and refresh choreography advertised by a vehicle adapter."""

    supports_wake: bool = False
    supports_force_refresh: bool = False
    wake_settle_s: float = 0.0
    supports_custom_state_lists: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize capabilities for WebSocket / frontend exposure."""
        return asdict(self)


@dataclass(frozen=True)
class HeatPumpCapabilities:
    """Feature flags advertised by a heat pump control adapter."""

    supports_flow_temp_control: bool = False
    supports_room_temp_control: bool = False
    supports_heating_curve_write: bool = False
    supports_room_modulation_select: bool = False
    supports_dhw_boost: bool = False
    supports_dhw_setpoint_write: bool = False
    supports_cooling: bool = False
    supports_diverter_boost: bool = False
    supports_live_cop: bool = False
    is_advisory_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize capabilities for WebSocket / frontend exposure."""
        return asdict(self)


@dataclass
class InverterTelemetry:
    """Normalized live electrical telemetry from any inverter adapter.

    Sign conventions:
    - battery_power_kw: positive (+) charging, negative (-) discharging
    - grid_power_kw: positive (+) importing from grid, negative (-) exporting to grid
    """

    battery_soc_pct: float | None = None
    battery_power_kw: float = 0.0
    battery_temp_c: float | None = None
    battery_voltage_v: float | None = None
    bms_max_charge_kw: float | None = None
    bms_max_discharge_kw: float | None = None
    pv_power_kw: float = 0.0
    pv_daily_kwh: float = 0.0
    grid_power_kw: float = 0.0
    home_power_kw: float = 0.0
    grid_phases_kw: dict[str, float] = field(default_factory=dict)
    load_phases_kw: dict[str, float] = field(default_factory=dict)
    grid_connected: bool = True
    raw_mode: str = ""
    home_power_derived: bool = False


@dataclass
class ChargerTelemetry:
    """Normalized live telemetry from any EV charger adapter."""

    state: ChargerState = ChargerState.DISCONNECTED
    connected: bool = False
    charging: bool = False
    power_kw: float = 0.0
    phase_powers_kw: dict[str, float] = field(default_factory=dict)
    session_kwh: float | None = None
    current_limit_a: float | None = None
    display_lock_enabled: bool | None = None
    raw_status: str = ""


@dataclass
class VehicleTelemetry:
    """Normalized live telemetry from any EV vehicle adapter."""

    vehicle_id: str
    name: str
    adapter_id: str
    control_mode: str
    max_amps: int
    plug_state: VehiclePlugState = VehiclePlugState.UNKNOWN
    raw_plug_state: str | None = None
    plug_last_changed_ts: float = 0.0
    location_state: VehicleLocationState = VehicleLocationState.UNKNOWN
    stale_away_veto: bool = False
    soc_pct: float | None = None
    target_soc_pct: float = 80.0
    has_wake: bool = False
    has_refresh: bool = False


@dataclass
class HeatPumpTelemetry:
    """Normalized live telemetry from any heat pump adapter."""

    elec_power_kw: float = 0.0
    thermal_output_kw: float | None = None
    live_cop: float | None = None
    indoor_temp_c: float | None = None
    outdoor_temp_c: float | None = None
    flow_temp_c: float | None = None
    dhw_temp_c: float | None = None
    operating_mode: HeatPumpOperatingMode = HeatPumpOperatingMode.UNKNOWN
    raw_status: str = ""
    return_temp_c: float | None = None
    flow_rate_l_h: float | None = None
    compressor_util_pct: float | None = None
    compressor_speed_rps: float | None = None
    compressor_speed_unit: str | None = None
    controller_flow_target_c: float | None = None
    thermal_output_source: str | None = None
    seasonal_cop_hc: float | None = None
    seasonal_cop_hwc: float | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InverterIntent:
    """Abstract dispatch command issued by GridIQ core engines to an inverter.

    Power semantics:
    - target_power_kw=None means unthrottled / full rate (or leave limit unchanged).
    - target_power_kw>0 means explicit charge or export rate in kW.
    - max_charge_rate_kw / max_export_rate_kw supply the configured full-rate
      charge and export ceilings for adapters requiring explicit numeric targets.
    - restore_* fields carry the user's pre-GridIQ baseline values to restore when
      leaving a rate-limited slot or parking/unloading.
    """

    intent: InverterIntentType
    target_power_kw: float | None = None
    target_soc_pct: float | None = None
    max_charge_rate_kw: float | None = None
    max_export_rate_kw: float | None = None
    restore_charge_limit: float | None = None
    restore_discharge_limit: float | None = None
    restore_export_limit: Any = None
    restore_work_mode: str | None = None
    restore_extras: dict[str, Any] | None = None
    pv_curtailment_active: bool = False
    failsafe_minutes: int | None = None
    reason: str = ""
    verify_after_write: bool = True


@dataclass(frozen=True)
class ChargerIntent:
    """Abstract control command issued by GridIQ EV engine to a charger."""

    intent: ChargerIntentType
    target_amps: int = 0
    display_enabled: bool | None = None
    manage_mode_manual: bool = True
    bypass_cooldown: bool = False
    force_switch_write: bool = False
    reason: str = ""


@dataclass(frozen=True)
class HeatPumpIntent:
    """Abstract control command issued by GridIQ thermal/DHW engines."""

    intent: HeatPumpIntentType
    target_temp_c: float | None = None
    heating_curve: float | None = None
    modulation_mode: str | None = None
    duration_mins: int | None = None
    diverter_target: str | None = None
    restore_hvac_mode: str | None = None
    restore_flow_temp_c: float | None = None
    restore_heating_curve: float | None = None
    reason: str = ""
    verify_after_write: bool = True


@dataclass(frozen=True)
class DispatchOutcome:
    """Structured execution result surfaced to sensors and dashboard cards."""

    applied: bool
    reason_code: str
    decision_summary: str
    details: dict[str, Any] = field(default_factory=dict)


def has_any_platform(hass: HomeAssistant, platforms: tuple[str, ...]) -> bool:
    """Return True if any listed HA integration platform has active entries or entities."""
    if not platforms:
        return False
    for domain_name in platforms:
        if hass.config_entries.async_entries(domain_name):
            return True
    ent_reg = er.async_get(hass)
    return any(
        entry.platform in platforms and not entry.disabled
        for entry in ent_reg.entities.values()
    )


class BaseInverterAdapter(ABC):
    """Contract implemented by every inverter / battery system adapter."""

    adapter_id: str = ""
    display_name: str = ""
    platforms: tuple[str, ...] = ()
    capabilities: InverterCapabilities = InverterCapabilities()

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if this adapter's underlying HA integration is present."""
        return has_any_platform(hass, self.platforms)

    def effective_capabilities(self, config: dict[str, Any]) -> InverterCapabilities:
        """Return runtime capabilities gated by configured optional telemetry streams."""
        from ..const import (
            CONF_BATTERY_TEMP,
            CONF_BMS_CHARGE_LIMIT_ENTITY,
            CONF_BMS_DISCHARGE_LIMIT_ENTITY,
        )

        has_temp = bool(config.get(CONF_BATTERY_TEMP))
        has_bms_limits = bool(
            config.get(CONF_BMS_CHARGE_LIMIT_ENTITY)
            or config.get(CONF_BMS_DISCHARGE_LIMIT_ENTITY)
        )
        return replace(
            self.capabilities,
            supports_battery_temp=has_temp,
            supports_bms_power_limits=has_bms_limits,
        )

    def read_min_soc(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> float | None:
        """Read current hardware Minimum SoC (%) when a readable entity is mapped."""
        from ..const import CONF_GX_MIN_SOC_ENTITY, CONF_MIN_SOC_ENTITY
        from .discovery import read_float

        eid = config.get(CONF_GX_MIN_SOC_ENTITY) or config.get(CONF_MIN_SOC_ENTITY)
        if not eid:
            return None
        val = read_float(hass, str(eid))
        if val is not None and 0.0 <= val <= 100.0:
            return round(float(val), 1)
        return None

    def get_work_mode_entity_id(self, config: dict[str, Any]) -> str | None:
        """Return the primary work-mode select entity ID used for baseline capture & restore."""
        from ..const import CONF_WORK_MODE_ENTITY

        val = config.get(CONF_WORK_MODE_ENTITY)
        return str(val) if val else None

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: InverterIntent
    ) -> bool:
        """Verify by reading back hardware state that restored inverter values match."""
        return True

    def format_dispatch_display(
        self, intent: InverterIntent, target_export_w: int
    ) -> str:
        """Return adapter-specific display string for the dispatch register sensor."""
        return str(intent.intent.value)

    @abstractmethod
    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow field keys applicable to this inverter."""

    @abstractmethod
    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Return strictly verified entity suggestions for this inverter brand."""

    @abstractmethod
    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> InverterTelemetry:
        """Read and normalize live inverter, battery, PV, grid, and load telemetry."""

    @abstractmethod
    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: InverterIntent,
    ) -> DispatchOutcome:
        """Translate an abstract InverterIntent into hardware writes."""

    async def async_set_battery_preheat(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        enable: bool,
        reason: str = "",
    ) -> DispatchOutcome:
        """Enable or disable native battery pack preheating when supported by the adapter."""
        return DispatchOutcome(
            applied=False,
            reason_code="battery_preheat_unsupported",
            decision_summary=reason or "Battery preheating is not supported by this inverter adapter.",
        )

    def read_export_limit_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> Any:
        """Read current export limit / solar-sell baseline before GridIQ curtails PV export."""
        return None

    async def async_set_pv_curtailment(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        enable: bool,
        *,
        restore_value: Any = None,
        reason: str = "",
    ) -> DispatchOutcome:
        """Enable or disable Zero-Export PV Curtailment (transition-only, EEPROM-safe)."""
        return DispatchOutcome(
            applied=False,
            reason_code="pv_curtailment_unsupported",
            decision_summary=reason or "Zero-export PV curtailment is not supported by this inverter adapter.",
        )

    async def async_restore_battery_preheat(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        reason: str = "",
    ) -> DispatchOutcome:
        """Restore original native battery heating switch/schedule baseline if modified."""
        return DispatchOutcome(
            applied=False,
            reason_code="battery_preheat_unsupported",
            decision_summary=reason or "Battery preheating restore not required.",
        )


class BaseChargerAdapter(ABC):
    """Contract implemented by every EV charger adapter."""

    adapter_id: str = ""
    display_name: str = ""
    platforms: tuple[str, ...] = ()
    capabilities: ChargerCapabilities = ChargerCapabilities()

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if this charger's underlying HA integration is present."""
        return has_any_platform(hass, self.platforms)

    @abstractmethod
    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow field keys applicable to this charger."""

    @abstractmethod
    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Return strictly verified entity suggestions for this charger brand."""

    @abstractmethod
    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> ChargerTelemetry:
        """Read and normalize live EV charger status, power, and limits."""

    @abstractmethod
    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: ChargerIntent,
    ) -> DispatchOutcome:
        """Translate an abstract ChargerIntent into charger commands."""


class BaseVehicleAdapter(ABC):
    """Contract implemented by every EV vehicle make/profile adapter."""

    adapter_id: str = ""
    display_name: str = ""
    platforms: tuple[str, ...] = ()
    capabilities: VehicleCapabilities = VehicleCapabilities()

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if this vehicle make's HA integration is present."""
        return has_any_platform(hass, self.platforms)

    @abstractmethod
    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered shared Config Flow field keys applicable to this vehicle."""

    @abstractmethod
    def discover(self, hass: HomeAssistant) -> list[dict[str, Any]]:
        """Discover one or more vehicle profiles exposed by this integration."""

    @abstractmethod
    def read_telemetry(
        self,
        hass: HomeAssistant,
        vehicle_cfg: dict[str, Any],
        target_soc_pct: float,
    ) -> VehicleTelemetry:
        """Read and normalize live vehicle plug state, SoC, and location."""

    @abstractmethod
    async def async_wake_and_refresh(
        self,
        hass: HomeAssistant,
        vehicle_cfg: dict[str, Any],
        *,
        reason: str = "manual",
    ) -> bool:
        """Execute wake and/or force-refresh actions for this vehicle."""


class BaseHeatPumpAdapter(ABC):
    """Contract implemented by every heat pump / DHW control adapter."""

    adapter_id: str = ""
    display_name: str = ""
    platforms: tuple[str, ...] = ()
    capabilities: HeatPumpCapabilities = HeatPumpCapabilities()

    def is_available(self, hass: HomeAssistant) -> bool:
        """Return True if this heat pump's underlying HA integration is present."""
        return has_any_platform(hass, self.platforms)

    def effective_capabilities(self, config: dict[str, Any]) -> HeatPumpCapabilities:
        """Return runtime capabilities refined by the entities mapped in config."""
        return self.capabilities

    def restore_service_available(self, hass: HomeAssistant) -> bool:
        """Return True when the underlying transport service required for handback is available."""
        return True

    def read_baseline(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> dict[str, Any]:
        """Read current live HVAC mode, room setpoint, flow setpoint, and curve."""
        return {
            "original_hvac_mode": None,
            "original_target_temp": None,
            "original_flow_setpoint": None,
            "original_heating_curve": None,
        }

    def verify_restored(
        self, hass: HomeAssistant, config: dict[str, Any], intent: HeatPumpIntent
    ) -> bool:
        """Return True when target entities are available and reflect restored values."""
        return True

    @abstractmethod
    def field_keys(self, config: dict[str, Any]) -> tuple[str, ...]:
        """Return ordered Config Flow field keys applicable to this heat pump."""

    @abstractmethod
    def discover(self, hass: HomeAssistant) -> dict[str, Any]:
        """Return strictly verified entity suggestions for this heat pump brand."""

    @abstractmethod
    def read_telemetry(
        self, hass: HomeAssistant, config: dict[str, Any]
    ) -> HeatPumpTelemetry:
        """Read and normalize live heat pump power, temperatures, COP, and mode."""

    @abstractmethod
    async def async_execute_intent(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        intent: HeatPumpIntent,
    ) -> DispatchOutcome:
        """Translate an abstract HeatPumpIntent into HA service calls."""
