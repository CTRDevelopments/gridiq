"""Native sensor entities for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_BATTERY_POWER, CONF_GRID_POWER, CONF_HOME_POWER, CONF_PV_POWER, DOMAIN
from .coordinator import GridIQCoordinator


@dataclass(frozen=True, kw_only=True)
class GridIQSensorDescription(SensorEntityDescription):
    """Describes a GridIQ sensor entity."""

    value_key: str
    attrs_key: str | None = None
    requires_hp: bool = False
    requires_solcast: bool = False
    requires_smart_loads: bool = False
    requires_ev: bool = False
    requires_offgrid: bool = False


SENSORS: tuple[GridIQSensorDescription, ...] = (
    GridIQSensorDescription(
        key="total_home_power",
        name="Total Home Demand Power",
        icon="mdi:home-lightning-bolt",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="total_home_power_kw",
    ),
    GridIQSensorDescription(
        key="total_grid_power",
        name="Total Grid Power",
        icon="mdi:transmission-tower",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="total_grid_power_kw",
    ),
    GridIQSensorDescription(
        key="daily_grid_import",
        name="Daily Grid Import Energy",
        icon="mdi:transmission-tower-import",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_grid_import_kwh",
    ),
    GridIQSensorDescription(
        key="daily_grid_export",
        name="Daily Grid Export Energy",
        icon="mdi:transmission-tower-export",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_grid_export_kwh",
    ),
    GridIQSensorDescription(
        key="battery_power",
        name="Battery Power",
        icon="mdi:battery-charging-medium",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="battery_power_ha_kw",
    ),
    GridIQSensorDescription(
        key="solar_pv_power",
        name="Solar PV Power",
        icon="mdi:solar-power-variant",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="solar_pv_power_kw",
    ),
    GridIQSensorDescription(
        key="daily_solar_pv",
        name="Daily Solar PV Energy",
        icon="mdi:solar-power",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_pv_today_kwh",
    ),
    GridIQSensorDescription(
        key="daily_battery_charge",
        name="Daily Battery Charge Energy",
        icon="mdi:battery-arrow-up",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_battery_charge_kwh",
    ),
    GridIQSensorDescription(
        key="daily_battery_discharge",
        name="Daily Battery Discharge Energy",
        icon="mdi:battery-arrow-down",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_battery_discharge_kwh",
    ),
    GridIQSensorDescription(
        key="daily_home_consumption",
        name="Daily Home Consumption Energy",
        icon="mdi:home-lightning-bolt-outline",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_key="daily_home_consumption_kwh",
    ),
    GridIQSensorDescription(
        key="target_export_kw",
        name="Target Export Power",
        icon="mdi:transmission-tower-export",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        value_key="target_export_kw",
        attrs_key="target_export_attrs",
    ),
    GridIQSensorDescription(
        key="inverter_dispatch_command",
        name="Inverter Dispatch Command",
        icon="mdi:numeric",
        value_key="inverter_dispatch_command",
        attrs_key="inverter_dispatch_attrs",
    ),
    GridIQSensorDescription(
        key="grid_switch_debug",
        name="Grid Connection Status",
        icon="mdi:transmission-tower",
        value_key="grid_switch_debug",
        attrs_key="grid_switch_debug_attrs",
    ),
    GridIQSensorDescription(
        key="overnight_target_soc",
        name="Overnight Charge Target",
        icon="mdi:battery-charging-high",
        native_unit_of_measurement=PERCENTAGE,
        value_key="overnight_target_soc",
        attrs_key="overnight_target_attrs",
    ),
    GridIQSensorDescription(
        key="tariff_comparison_simulator",
        name="Tariff Strategy Simulator",
        icon="mdi:calculator-variant",
        value_key="simulator_state",
        attrs_key="simulator_attrs",
    ),
    GridIQSensorDescription(
        key="soc_forecast",
        name="SoC Trajectory Forecast",
        icon="mdi:battery-clock",
        native_unit_of_measurement=PERCENTAGE,
        value_key="soc_forecast_pct",
        attrs_key="soc_forecast_attrs",
    ),
    GridIQSensorDescription(
        key="daily_energy_hourly_usage",
        name="Daily Energy Hourly Usage",
        icon="mdi:chart-bar",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_key="daily_usage_today_kwh",
        attrs_key="daily_usage_attrs",
    ),
    GridIQSensorDescription(
        key="learned_battery_capacity",
        name="Learned Battery Capacity",
        icon="mdi:battery-check",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="learned_battery_capacity_kwh",
        attrs_key="learned_battery_capacity_attrs",
    ),
    GridIQSensorDescription(
        key="learned_battery_rte",
        name="Learned Round-Trip Efficiency",
        icon="mdi:battery-sync-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_key="learned_battery_rte_pct",
        attrs_key="learned_battery_rte_attrs",
    ),
    GridIQSensorDescription(
        key="phase_assist_status",
        name="PhaseAssist Status",
        icon="mdi:shield-lightning-bolt",
        value_key="phase_assist_status",
        attrs_key="phase_assist_attrs",
    ),
    GridIQSensorDescription(
        key="generator_status",
        name="Off-Grid Generator Status",
        icon="mdi:engine",
        value_key="generator_status",
        attrs_key="generator_attrs",
        requires_offgrid=True,
    ),
    GridIQSensorDescription(
        key="smart_loads_status",
        name="Smart Loads Status",
        icon="mdi:power-socket-uk",
        value_key="smart_loads_status",
        attrs_key="smart_loads_attrs",
        requires_smart_loads=True,
    ),
    GridIQSensorDescription(
        key="solar_damping_status",
        name="Solar Damping Status",
        icon="mdi:weather-sunny-alert",
        value_key="adaptivedamping_status",
        attrs_key="adaptivedamping_attrs",
        requires_solcast=True,
    ),
    # Native Daily Billing & Tariff Rate Sensors
    GridIQSensorDescription(
        key="active_import_rate",
        name="Active Import Rate",
        icon="mdi:cash-minus",
        native_unit_of_measurement="GBP/kWh",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value_key="active_import_rate_gbp",
        attrs_key="active_import_rate_attrs",
    ),
    GridIQSensorDescription(
        key="active_export_rate",
        name="Active Export Rate",
        icon="mdi:cash-fast",
        native_unit_of_measurement="GBP/kWh",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value_key="active_export_rate_gbp",
        attrs_key="active_export_rate_attrs",
    ),
    GridIQSensorDescription(
        key="daily_electricity_spend",
        name="Daily Electricity Spend",
        icon="mdi:currency-gbp",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_key="daily_electricity_spend_gbp",
        attrs_key="daily_electricity_spend_attrs",
    ),
    GridIQSensorDescription(
        key="daily_electricity_rebate",
        name="Daily Electricity Rebate",
        icon="mdi:cash-plus",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_key="daily_electricity_rebate_gbp",
        attrs_key="daily_electricity_rebate_attrs",
    ),
    GridIQSensorDescription(
        key="daily_net_electricity_cost",
        name="Daily Net Electricity Cost",
        icon="mdi:scale-balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_key="daily_net_electricity_cost_gbp",
        attrs_key="daily_net_electricity_cost_attrs",
    ),
    GridIQSensorDescription(
        key="yesterday_optimization_score",
        name="Yesterday Optimization Score",
        icon="mdi:trophy-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_key="yesterday_score_pct",
        attrs_key="yesterday_score_attrs",
    ),
    GridIQSensorDescription(
        key="verified_30d_savings",
        name="Verified 30-Day Savings",
        icon="mdi:piggy-bank-outline",
        device_class=None,
        native_unit_of_measurement="GBP",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="verified_30d_savings_gbp",
        attrs_key="verified_30d_savings_attrs",
    ),
    # Conditional EV Charging Sensors
    GridIQSensorDescription(
        key="ev_charging_status",
        name="EV Charging Status",
        icon="mdi:ev-station",
        value_key="ev_status",
        attrs_key="ev_status_attrs",
        requires_ev=True,
    ),
    GridIQSensorDescription(
        key="ev_detected_vehicle",
        name="EV Detected Vehicle",
        icon="mdi:car-electric",
        value_key="ev_detected_vehicle",
        requires_ev=True,
    ),
    GridIQSensorDescription(
        key="ev_session_cost",
        name="EV Session Cost",
        icon="mdi:currency-gbp",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_key="ev_session_cost_gbp",
        requires_ev=True,
    ),
    GridIQSensorDescription(
        key="ev_smart_slot_hours",
        name="EV Smart-Slot Hours Today",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_key="ev_smart_slot_hours",
        requires_ev=True,
    ),
    # Conditional Heat Pump & Thermal Sensors
    GridIQSensorDescription(
        key="active_target_temperature",
        name="Active Target Temperature",
        icon="mdi:home-thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_key="active_target_temp",
        attrs_key="active_target_attrs",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="predicted_heatpump_load",
        name="Predicted Heat Pump Load",
        icon="mdi:heat-pump-outline",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_key="predicted_hp_kwh",
        attrs_key="predicted_hp_attrs",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="predicted_hp_off_peak_usage",
        name="Predicted HP Off-Peak Usage",
        icon="mdi:piggy-bank",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_key="predicted_hp_offpeak_kwh",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="predicted_hp_on_peak_usage",
        name="Predicted HP On-Peak Usage",
        icon="mdi:fire-alert",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_key="predicted_hp_peak_kwh",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="home_htc",
        name="House Heat Loss Rate",
        icon="mdi:home-thermometer-outline",
        native_unit_of_measurement="W/K",
        value_key="home_htc",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="home_thermal_mass",
        name="House Thermal Mass",
        icon="mdi:weight-kilogram",
        native_unit_of_measurement="kWh/K",
        value_key="home_thermal_mass",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="solar_gain_coefficient",
        name="Passive Solar Gain Factor",
        icon="mdi:sun-thermometer",
        native_unit_of_measurement="W/kW",
        value_key="solar_gain_coeff",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="solar_calibrator_status",
        name="Solar Gain Calibrator Status",
        icon="mdi:solar-power",
        value_key="solar_calibrator_status",
        attrs_key="solar_calibrator_attrs",
        requires_hp=True,
    ),
    GridIQSensorDescription(
        key="dhw_optimization_result",
        name="DHW Optimization Result",
        icon="mdi:water-boiler-auto",
        value_key="dhw_result",
        attrs_key="dhw_result_attrs",
        requires_hp=True,
    ),
)


def active_sensor_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQSensorDescription, ...]:
    """Return active sensor descriptions for the coordinator's current module configuration."""
    return tuple(
        desc
        for desc in SENSORS
        if (not desc.requires_hp or coordinator.heat_pump_enabled)
        and (not desc.requires_solcast or coordinator.solcast_enabled)
        and (not desc.requires_smart_loads or coordinator.smart_loads_enabled)
        and (not desc.requires_ev or coordinator.ev_enabled)
        and (not desc.requires_offgrid or coordinator.is_offgrid_mode)
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ sensors."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        GridIQSensor(coordinator, desc)
        for desc in active_sensor_descriptions(coordinator)
    ]
    async_add_entities(entities)


class GridIQSensor(CoordinatorEntity[GridIQCoordinator], SensorEntity):
    """Representation of a GridIQ sensor."""

    entity_description: GridIQSensorDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {
            "active_soc",
            "active_soc_p10",
            "active_soc_p90",
            "active_power",
            "active_cost_running",
            "active_plan",
            "active_plan_tomorrow",
            "active_charge_sched",
            "active_export_sched",
            "t1_soc",
            "t1_power",
            "t1_cost_running",
            "t1_plan",
            "t1_plan_tomorrow",
            "t2_soc",
            "t2_power",
            "t2_cost_running",
            "t2_plan",
            "t2_plan_tomorrow",
            "t3_soc",
            "t3_power",
            "t3_cost_running",
            "t3_plan",
            "t3_plan_tomorrow",
            "t2_charge_sched",
            "t2_export_sched",
            "t3_charge_sched",
            "t3_export_sched",
            "hourly_data",
            "forecast",
            "hourly_forecast",
            "recent_runs",
            "planned_dispatches",
            "completed_dispatches",
            "vehicles",
        }
    )

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info
        if description.device_class == SensorDeviceClass.MONETARY or description.key == "verified_30d_savings":
            self._attr_native_unit_of_measurement = coordinator.currency_code
            if description.icon == "mdi:currency-gbp":
                cc = str(coordinator.currency_code or "GBP").upper()
                self._attr_icon = (
                    "mdi:currency-usd"
                    if cc in ("USD", "CAD", "AUD", "NZD")
                    else ("mdi:currency-eur" if cc == "EUR" else ("mdi:currency-gbp" if cc == "GBP" else "mdi:cash"))
                )
        elif description.native_unit_of_measurement == "GBP/kWh":
            self._attr_native_unit_of_measurement = f"{coordinator.currency_code}/kWh"

    @property
    def native_value(self) -> Any:
        if self.entity_description.value_key == "total_home_power_kw":
            return self.coordinator.get_power_kw(CONF_HOME_POWER, 0.0)
        if self.entity_description.value_key == "total_grid_power_kw":
            return self.coordinator.get_power_kw(CONF_GRID_POWER, 0.0)
        if self.entity_description.value_key == "battery_power_ha_kw":
            # HA Energy Dashboard Standard battery sign: +discharging / -charging
            val = round(-self.coordinator.get_power_kw(CONF_BATTERY_POWER, 0.0), 3)
            return 0.0 if val == 0.0 else val
        if self.entity_description.value_key == "solar_pv_power_kw":
            return round(max(0.0, self.coordinator.get_power_kw(CONF_PV_POWER, 0.0)), 3)
        return self.coordinator.data.get(self.entity_description.value_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.entity_description.attrs_key:
            return None
        return self.coordinator.data.get(self.entity_description.attrs_key)
