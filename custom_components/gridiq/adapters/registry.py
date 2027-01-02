"""Central hardware adapter registry for GridIQ inverters, EV chargers, vehicles, and heat pumps."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ..const import (
    CONF_EBUSD_PREFIX,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CHARGER2_BACKEND,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HEATPUMP_BACKEND,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_INVERTER_BACKEND,
    CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_GIV_CHARGE_START1,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_START1,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_ANKER_POWER_DIRECTION_ENTITY,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    EV_BACKEND_GENERIC,
    EV_BACKEND_ANKER_SOLIX_V1,
    EV_BACKEND_HYPERVOLT,
    EV_BACKEND_TESLA_WALL_CONNECTOR,
    EV_BACKEND_MYENERGI_ZAPPI,
    EV_BACKEND_OCPP,
    EV_BACKEND_OHME,
    EV_BACKEND_VICTRON_GX,
    HEATPUMP_BACKEND_GENERIC,
    HEATPUMP_BACKEND_MONITOR,
    HEATPUMP_BACKEND_PANASONIC_HEISHAMON,
    HEATPUMP_BACKEND_SAMSUNG_EHS,
    HEATPUMP_BACKEND_SG_READY,
    HEATPUMP_BACKEND_VAILLANT_EBUSD,
    INVERTER_BACKEND_GENERIC,
    INVERTER_BACKEND_ANKER_SOLIX,
    INVERTER_BACKEND_ENPHASE_ENVOY,
    INVERTER_BACKEND_FRONIUS,
    INVERTER_BACKEND_HUAWEI_SOLAR,
    INVERTER_BACKEND_TESLA_POWERWALL,
    INVERTER_BACKEND_ECOFLOW,
    INVERTER_BACKEND_HOYMILES_MS_A2,
    INVERTER_BACKEND_MARSTEK_VENUS,
    INVERTER_BACKEND_SESSY,
    INVERTER_BACKEND_ZENDURE_SOLARFLOW,
    INVERTER_BACKEND_DEYE,
    INVERTER_BACKEND_FOXESS,
    INVERTER_BACKEND_GIVENERGY,
    INVERTER_BACKEND_GOODWE,
    INVERTER_BACKEND_GROWATT,
    INVERTER_BACKEND_LUXPOWER,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_SIGENERGY,
    INVERTER_BACKEND_SOFAR,
    INVERTER_BACKEND_SOLAREDGE,
    INVERTER_BACKEND_SOLAX_MODBUS,
    INVERTER_BACKEND_SOLIS,
    INVERTER_BACKEND_SUNSYNK,
    INVERTER_BACKEND_VICTRON_GX,
)
from .base import (
    BaseChargerAdapter,
    BaseHeatPumpAdapter,
    BaseInverterAdapter,
    BaseVehicleAdapter,
)
from .chargers.generic_ha import AdvisoryChargerAdapter, GenericHAChargerAdapter
from .chargers.anker_solix_ev import AnkerSolixV1ChargerAdapter
from .chargers.hypervolt import HypervoltChargerAdapter
from .chargers.tesla_wall_connector import TeslaWallConnectorChargerAdapter
from .chargers.easee import EaseeChargerAdapter
from .chargers.zaptec import ZaptecChargerAdapter
from .chargers.wallbox import WallboxChargerAdapter
from .chargers.go_e import GoEChargerAdapter
from .chargers.myenergi_zappi import MyenergiZappiChargerAdapter
from .chargers.ocpp import OCPPChargerAdapter
from .chargers.ohme import OhmeChargerAdapter
from .chargers.victron_evcs import VictronEVCSChargerAdapter
from .discovery import get_entity_platform
from .heatpumps.generic_ha import GenericHAHeatPumpAdapter, MonitorHeatPumpAdapter
from .heatpumps.panasonic_heishamon import PanasonicHeishaMonHeatPumpAdapter
from .heatpumps.samsung_ehs import SamsungEHSHeatPumpAdapter
from .heatpumps.sg_ready import SGReadyHeatPumpAdapter
from .heatpumps.vaillant_ebusd import (
    VaillantEBUSDHeatPumpAdapter,
    has_vaillant_ebusd_readonly_sensors,
)
from .inverters.generic_ha import GenericHAInverterAdapter
from .inverters.anker_solix import AnkerSolixInverterAdapter
from .inverters.enphase_envoy import EnphaseEnvoyInverterAdapter
from .inverters.fronius import FroniusInverterAdapter
from .inverters.huawei_solar import HuaweiSolarInverterAdapter
from .inverters.tesla_powerwall import TeslaPowerwallInverterAdapter
from .inverters.ecoflow import EcoFlowInverterAdapter
from .inverters.hoymiles_ms_a2 import HoymilesMSA2InverterAdapter
from .inverters.marstek_venus import MarstekVenusInverterAdapter
from .inverters.sessy import SessyInverterAdapter
from .inverters.zendure_solarflow import ZendureSolarFlowInverterAdapter
from .inverters.foxess import FoxESSInverterAdapter
from .inverters.givenergy import GivEnergyInverterAdapter
from .inverters.goodwe import GoodWeInverterAdapter
from .inverters.luxpower import LuxPowerInverterAdapter
from .inverters.sigenergy import SigenergyInverterAdapter
from .inverters.solaredge import SolarEdgeInverterAdapter
from .inverters.solax_modbus import (
    GrowattModbusInverterAdapter,
    SofarModbusInverterAdapter,
    SolaxModbusInverterAdapter,
    SolisModbusInverterAdapter,
)
from .inverters.sunsynk_deye import DeyeInverterAdapter, SunsynkInverterAdapter
from .inverters.victron_gx import VictronGXInverterAdapter
from .inverters.victron_modbus import VictronModbusInverterAdapter
from .vehicles.base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    VEHICLE_ADAPTER_GENERIC,
)
from .vehicles.audi import AudiVehicleAdapter
from .vehicles.generic_ev import GenericEVVehicleAdapter
from .vehicles.mini_bmw import MiniBMWVehicleAdapter
from .vehicles.porsche import PorscheVehicleAdapter
from .vehicles.skoda import SkodaVehicleAdapter
from .vehicles.tesla import TeslaVehicleAdapter
from .vehicles.kia_hyundai import KiaHyundaiVehicleAdapter
from .vehicles.vw_id import VolkswagenIDVehicleAdapter
from .vehicles.renault import RenaultVehicleAdapter
from .vehicles.volvo import VolvoVehicleAdapter
from .vehicles.polestar import PolestarVehicleAdapter
from .vehicles.mg_saic import MGSAICVehicleAdapter

# Ordered lists control dropdown presentation order in Setup Wizard & Options Flow.
# Zero-touch integrations appear first; generic / advisory fallbacks always appear last.
_INVERTER_ADAPTERS: tuple[BaseInverterAdapter, ...] = (
    VictronGXInverterAdapter(),
    GivEnergyInverterAdapter(),
    FoxESSInverterAdapter(),
    SolaxModbusInverterAdapter(),
    SolisModbusInverterAdapter(),
    GrowattModbusInverterAdapter(),
    SofarModbusInverterAdapter(),
    GoodWeInverterAdapter(),
    SigenergyInverterAdapter(),
    SolarEdgeInverterAdapter(),
    LuxPowerInverterAdapter(),
    SunsynkInverterAdapter(),
    DeyeInverterAdapter(),
    HuaweiSolarInverterAdapter(),
    FroniusInverterAdapter(),
    EnphaseEnvoyInverterAdapter(),
    TeslaPowerwallInverterAdapter(),
    AnkerSolixInverterAdapter(),
    MarstekVenusInverterAdapter(),
    ZendureSolarFlowInverterAdapter(),
    HoymilesMSA2InverterAdapter(),
    SessyInverterAdapter(),
    EcoFlowInverterAdapter(),
    VictronModbusInverterAdapter(),
    GenericHAInverterAdapter(),
)

_CHARGER_ADAPTERS: tuple[BaseChargerAdapter, ...] = (
    VictronEVCSChargerAdapter(),
    OhmeChargerAdapter(),
    MyenergiZappiChargerAdapter(),
    HypervoltChargerAdapter(),
    AnkerSolixV1ChargerAdapter(),
    TeslaWallConnectorChargerAdapter(),
    EaseeChargerAdapter(),
    ZaptecChargerAdapter(),
    WallboxChargerAdapter(),
    GoEChargerAdapter(),
    OCPPChargerAdapter(),
    GenericHAChargerAdapter(),
    AdvisoryChargerAdapter(),
)

_VEHICLE_ADAPTERS: tuple[BaseVehicleAdapter, ...] = (
    TeslaVehicleAdapter(),
    PorscheVehicleAdapter(),
    MiniBMWVehicleAdapter(),
    AudiVehicleAdapter(),
    SkodaVehicleAdapter(),
    KiaHyundaiVehicleAdapter(),
    VolkswagenIDVehicleAdapter(),
    RenaultVehicleAdapter(),
    VolvoVehicleAdapter(),
    PolestarVehicleAdapter(),
    MGSAICVehicleAdapter(),
    GenericEVVehicleAdapter(),
)

_HEATPUMP_ADAPTERS: tuple[BaseHeatPumpAdapter, ...] = (
    VaillantEBUSDHeatPumpAdapter(),
    PanasonicHeishaMonHeatPumpAdapter(),
    SamsungEHSHeatPumpAdapter(),
    SGReadyHeatPumpAdapter(),
    GenericHAHeatPumpAdapter(),
    MonitorHeatPumpAdapter(),
)

_INVERTER_MAP: dict[str, BaseInverterAdapter] = {
    adapter.adapter_id: adapter for adapter in _INVERTER_ADAPTERS
}
_CHARGER_MAP: dict[str, BaseChargerAdapter] = {
    adapter.adapter_id: adapter for adapter in _CHARGER_ADAPTERS
}
_VEHICLE_MAP: dict[str, BaseVehicleAdapter] = {
    adapter.adapter_id: adapter for adapter in _VEHICLE_ADAPTERS
}
_HEATPUMP_MAP: dict[str, BaseHeatPumpAdapter] = {
    adapter.adapter_id: adapter for adapter in _HEATPUMP_ADAPTERS
}


# ---------------------------------------------------------------------------
# Inverter / Battery System Registry
# ---------------------------------------------------------------------------


def list_inverter_adapters() -> tuple[BaseInverterAdapter, ...]:
    """Return all registered inverter adapters in UI display order."""
    return _INVERTER_ADAPTERS


def get_inverter_select_options() -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options for Inverter / Battery System."""
    return [
        {"value": adapter.adapter_id, "label": adapter.display_name}
        for adapter in _INVERTER_ADAPTERS
    ]


def get_inverter_adapter(adapter_id: str | None) -> BaseInverterAdapter:
    """Return the inverter adapter for adapter_id, falling back to Generic HA."""
    if adapter_id and adapter_id in _INVERTER_MAP:
        return _INVERTER_MAP[adapter_id]
    return _INVERTER_MAP[INVERTER_BACKEND_GENERIC]


def resolve_inverter_adapter(config: dict[str, Any]) -> BaseInverterAdapter:
    """Resolve the active inverter adapter from a GridIQ config dict."""
    explicit = config.get(CONF_INVERTER_BACKEND)
    if explicit and str(explicit) in _INVERTER_MAP:
        return _INVERTER_MAP[str(explicit)]

    # Backwards-compatible inference for older ConfigEntry records
    if any(
        config.get(k)
        for k in (
            CONF_GX_GRID_SETPOINT_ENTITY,
            CONF_GX_MIN_SOC_ENTITY,
            CONF_GX_VEBUS_MODE_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_VICTRON_GX]

    if any(
        config.get(k)
        for k in (
            CONF_SOLAX_RC_MODE_ENTITY,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_SOLAX_MODBUS]

    if any(
        config.get(k)
        for k in (
            CONF_GOODWE_EMS_MODE_ENTITY,
            CONF_GOODWE_ECO_POWER_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_GOODWE]

    if any(
        config.get(k)
        for k in (
            CONF_SIGEN_REMOTE_EMS_SWITCH,
            CONF_SIGEN_EMS_MODE_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_SIGENERGY]

    if any(
        config.get(k)
        for k in (
            CONF_SE_COMMAND_MODE_ENTITY,
            CONF_SE_CONTROL_MODE_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_SOLAREDGE]

    if any(
        config.get(k)
        for k in (
            CONF_LUX_AC_CHARGE_SOC_ENTITY,
            CONF_LUX_AC_CHARGE_START1,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_LUXPOWER]

    if any(
        config.get(k)
        for k in (
            CONF_GIV_PAUSE_MODE_ENTITY,
            CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
            CONF_GIV_CHARGE_START1,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_GIVENERGY]

    if any(
        config.get(k)
        for k in (
            CONF_FOX_MAX_SOC_ENTITY,
            CONF_FOX_CHARGE_PERIOD_INVERTER_ID,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_FOXESS]

    if any(
        config.get(k)
        for k in (
            CONF_SUNSYNK_USE_TIMER_ENTITY,
            CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
            CONF_SUNSYNK_PROG1_SOC_ENTITY,
        )
    ):
        return _INVERTER_MAP[INVERTER_BACKEND_SUNSYNK]

    return _INVERTER_MAP[INVERTER_BACKEND_MODBUS]


def detect_default_inverter_adapter_id(hass: HomeAssistant) -> str:
    """Return the best initial inverter choice based on installed HA integrations."""
    for adapter in _INVERTER_ADAPTERS:
        if adapter.adapter_id == INVERTER_BACKEND_GENERIC:
            continue
        if adapter.is_available(hass):
            return adapter.adapter_id
    return INVERTER_BACKEND_GENERIC


# ---------------------------------------------------------------------------
# EV Charger Registry
# ---------------------------------------------------------------------------


def list_charger_adapters() -> tuple[BaseChargerAdapter, ...]:
    """Return all registered EV charger adapters in UI display order."""
    return _CHARGER_ADAPTERS


def get_charger_select_options() -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options for EV Charger."""
    return [
        {"value": adapter.adapter_id, "label": adapter.display_name}
        for adapter in _CHARGER_ADAPTERS
    ]


def get_charger_adapter(adapter_id: str | None) -> BaseChargerAdapter:
    """Return the EV charger adapter for adapter_id, falling back to Generic HA."""
    if adapter_id and adapter_id in _CHARGER_MAP:
        return _CHARGER_MAP[adapter_id]
    return _CHARGER_MAP[EV_BACKEND_GENERIC]


def resolve_charger_adapter(config: dict[str, Any]) -> BaseChargerAdapter:
    """Resolve the active EV charger adapter from a GridIQ config dict."""
    explicit = config.get(CONF_EV_CHARGER_BACKEND)
    if explicit and str(explicit) in _CHARGER_MAP:
        return _CHARGER_MAP[str(explicit)]
    return _CHARGER_MAP[EV_BACKEND_VICTRON_GX]


def resolve_charger2_adapter(config: dict[str, Any]) -> BaseChargerAdapter:
    """Resolve the secondary EV wallbox (Bay 2) charger adapter from ConfigEntry."""
    explicit = config.get(CONF_EV_CHARGER2_BACKEND) or config.get(CONF_EV_CHARGER_BACKEND)
    if explicit and str(explicit) in _CHARGER_MAP:
        return _CHARGER_MAP[str(explicit)]
    return resolve_charger_adapter(config)


def discover_all_chargers(
    hass: HomeAssistant, backend_id: str | None = None
) -> list[dict[str, Any]]:
    """Return all discovered wallbox entity dicts (supporting twin/multi Victron EVCS)."""
    adapter = get_charger_adapter(backend_id)
    if hasattr(adapter, "discover_all_devices"):
        return list(adapter.discover_all_devices(hass))
    single = adapter.discover(hass)
    return [single] if single else []


def detect_default_charger_adapter_id(hass: HomeAssistant) -> str:
    """Return the best initial EV charger choice based on installed HA integrations."""
    for adapter in _CHARGER_ADAPTERS:
        if adapter.adapter_id in (EV_BACKEND_GENERIC,):
            continue
        if adapter.platforms and adapter.is_available(hass):
            return adapter.adapter_id
    return EV_BACKEND_GENERIC


def has_any_detected_ev_charger(hass: HomeAssistant) -> bool:
    """Return True if any brand-specific EV charger integration is detected."""
    return any(
        adapter.platforms and adapter.is_available(hass)
        for adapter in _CHARGER_ADAPTERS
    )


# ---------------------------------------------------------------------------
# EV Vehicle Registry
# ---------------------------------------------------------------------------


def list_vehicle_adapters() -> tuple[BaseVehicleAdapter, ...]:
    """Return all registered EV vehicle adapters in UI display order."""
    return _VEHICLE_ADAPTERS


def get_vehicle_select_options() -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options for Vehicle Make."""
    return [
        {"value": adapter.adapter_id, "label": adapter.display_name}
        for adapter in _VEHICLE_ADAPTERS
    ]


def get_vehicle_adapter(adapter_id: str | None) -> BaseVehicleAdapter:
    """Return the vehicle adapter for adapter_id, falling back to Generic EV."""
    if adapter_id and adapter_id in _VEHICLE_MAP:
        return _VEHICLE_MAP[adapter_id]
    return _VEHICLE_MAP[VEHICLE_ADAPTER_GENERIC]


def resolve_vehicle_adapter(
    vehicle_cfg: dict[str, Any], hass: HomeAssistant | None = None
) -> BaseVehicleAdapter:
    """Resolve the active vehicle adapter from a vehicle config dict or HA entity platform."""
    explicit = vehicle_cfg.get(CONF_VEHICLE_ADAPTER)
    if explicit and str(explicit) in _VEHICLE_MAP:
        return _VEHICLE_MAP[str(explicit)]

    # Infer make automatically for legacy configs that did not store vehicle_adapter
    if hass is not None:
        for key in (CONF_VEHICLE_PLUGGED_ENTITY, CONF_VEHICLE_SOC_ENTITY):
            eid = vehicle_cfg.get(key)
            if not eid:
                continue
            platform = get_entity_platform(hass, str(eid))
            if platform != "unknown":
                for adapter in _VEHICLE_ADAPTERS:
                    if platform in adapter.platforms:
                        return adapter

    # Secondary name-based hint when entity registry platform is unavailable
    name_low = str(vehicle_cfg.get(CONF_VEHICLE_NAME) or "").strip().lower()
    if name_low:
        for adapter in _VEHICLE_ADAPTERS:
            if adapter.adapter_id != VEHICLE_ADAPTER_GENERIC and adapter.adapter_id in name_low:
                return adapter

    return _VEHICLE_MAP[VEHICLE_ADAPTER_GENERIC]


def discover_all_vehicles(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Run discovery across all brand vehicle adapters and return deduplicated profiles."""
    discovered: list[dict[str, Any]] = []
    seen_entities: set[str] = set()

    for adapter in _VEHICLE_ADAPTERS:
        if not adapter.platforms:
            continue
        for profile in adapter.discover(hass):
            key_eid = str(
                profile.get(CONF_VEHICLE_PLUGGED_ENTITY)
                or profile.get(CONF_VEHICLE_SOC_ENTITY)
                or ""
            )
            if key_eid and key_eid in seen_entities:
                continue
            if key_eid:
                seen_entities.add(key_eid)
            discovered.append(profile)

    return discovered


# ---------------------------------------------------------------------------
# Heat Pump Registry
# ---------------------------------------------------------------------------


def list_heatpump_adapters() -> tuple[BaseHeatPumpAdapter, ...]:
    """Return all registered heat pump adapters in UI display order."""
    return _HEATPUMP_ADAPTERS


def get_heatpump_select_options() -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options for Heat Pump Control."""
    return [
        {"value": adapter.adapter_id, "label": adapter.display_name}
        for adapter in _HEATPUMP_ADAPTERS
    ]


def get_heatpump_adapter(adapter_id: str | None) -> BaseHeatPumpAdapter:
    """Return the heat pump adapter for adapter_id, falling back to Generic HA."""
    if adapter_id and adapter_id in _HEATPUMP_MAP:
        return _HEATPUMP_MAP[adapter_id]
    return _HEATPUMP_MAP[HEATPUMP_BACKEND_GENERIC]


def resolve_heatpump_adapter(config: dict[str, Any]) -> BaseHeatPumpAdapter:
    """Resolve the active heat pump adapter from a GridIQ config dict."""
    explicit = config.get(CONF_HEATPUMP_BACKEND)
    if explicit and str(explicit) in _HEATPUMP_MAP:
        return _HEATPUMP_MAP[str(explicit)]

    # Backwards-compatible inference for older ConfigEntry records
    has_generic_entities = any(
        config.get(k)
        for k in (
            CONF_HP_CLIMATE_ENTITY,
            CONF_HP_FLOW_SETPOINT_ENTITY,
            CONF_HP_WATER_HEATER_ENTITY,
            CONF_HP_DHW_BOOST_ENTITY,
        )
    )
    if has_generic_entities and not config.get(CONF_EBUSD_PREFIX):
        return _HEATPUMP_MAP[HEATPUMP_BACKEND_GENERIC]

    return _HEATPUMP_MAP[HEATPUMP_BACKEND_VAILLANT_EBUSD]


def detect_default_heatpump_adapter_id(hass: HomeAssistant) -> str:
    """Return the best initial heat pump adapter, defaulting Vaillant eBUSd sensors to Shadow Mode."""
    if has_vaillant_ebusd_readonly_sensors(hass):
        return HEATPUMP_BACKEND_MONITOR
    for adapter in _HEATPUMP_ADAPTERS:
        if adapter.adapter_id in (HEATPUMP_BACKEND_GENERIC, HEATPUMP_BACKEND_MONITOR):
            continue
        if adapter.is_available(hass):
            return adapter.adapter_id
    return HEATPUMP_BACKEND_GENERIC


# ---------------------------------------------------------------------------
# Combined Capabilities Snapshot (WebSocket / Frontend)
# ---------------------------------------------------------------------------


def get_active_capabilities(
    hass: HomeAssistant, config: dict[str, Any]
) -> dict[str, Any]:
    """Return serializable capability profiles for the currently configured hardware."""
    inverter = resolve_inverter_adapter(config)
    charger = resolve_charger_adapter(config)
    heatpump = resolve_heatpump_adapter(config)

    return {
        "inverter_adapter": inverter.adapter_id,
        "inverter_name": inverter.display_name,
        "inverter_capabilities": inverter.effective_capabilities(config).to_dict(),
        "charger_adapter": charger.adapter_id,
        "charger_name": charger.display_name,
        "charger_capabilities": charger.capabilities.to_dict(),
        "heatpump_adapter": heatpump.adapter_id,
        "heatpump_name": heatpump.display_name,
        "heatpump_capabilities": heatpump.effective_capabilities(config).to_dict(),
        "available_inverters": get_inverter_select_options(),
        "available_chargers": get_charger_select_options(),
        "available_vehicles": get_vehicle_select_options(),
        "available_heatpumps": get_heatpump_select_options(),
    }
