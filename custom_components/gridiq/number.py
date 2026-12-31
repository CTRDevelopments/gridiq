"""Persistent number/slider entities for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DEFAULT_ARBITRAGE_MARGIN_PCT,
    DEFAULT_BATTERY_PREHEAT_LEAD_MIN,
    DEFAULT_BATTERY_PREHEAT_TARGET_C,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_COUPLED_MAX_BOOST_C,
    DEFAULT_COUPLED_MAX_COAST_C,
    DEFAULT_COUPLED_MIN_SAVING_GBP,
    DEFAULT_DAMPING_DELTA_SCALE,
    DEFAULT_DAMPING_HISTORY_DAYS,
    DEFAULT_DESIGN_HTC,
    DEFAULT_DHW_CUSTOM_START_HOUR,
    DEFAULT_DHW_SETPOINT,
    DEFAULT_DHW_VOLUME_L,
    DEFAULT_EV_BOOST_AMPS,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    DEFAULT_EV_SOLAR_BUFFER_SOC,
    CONF_EV_EXTRA_VEHICLES,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_FLAT_EXPORT_GBP,
    DEFAULT_FLEX_EXPORT_BONUS_P,
    DEFAULT_HEATING_CURVE,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    DEFAULT_HP_MAX_OUTPUT_KW,
    DEFAULT_IDLE_EXPORT_BUFFER_W,
    DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_INVERTER_PASSTHROUGH_AMPS,
    DEFAULT_MAIN_FUSE_AMPS,
    DEFAULT_PHASE_ASSIST_MARGIN_PCT,
    DEFAULT_LOAD_DRIFT_CAP_PCT,
    DEFAULT_LOAD_FORECAST_SCALING_PCT,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_MAX_GRID_CHARGE_SOC,
    DEFAULT_MIN_TARGET_SOC,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_PEAK_BUY_GBP,
    DEFAULT_ROUND_TRIP_EFF,
    DEFAULT_STANDING_CHARGE_GBP,
    DEFAULT_STRATEGY_APPETITE_PCT,
    DEFAULT_SUMMER_CUTOFF,
    DEFAULT_TARGET_FLOW_COOLING,
    DEFAULT_TARGET_TEMP_COOLING,
    DEFAULT_TARGET_TEMP_DAY,
    DEFAULT_TARGET_TEMP_OFFPEAK,
    DOMAIN,
)
from .coordinator import GridIQCoordinator


@dataclass(frozen=True, kw_only=True)
class GridIQNumberDescription(NumberEntityDescription):
    """Describes a GridIQ persistent number entity."""

    control_key: str
    default_value: float
    requires_hp: bool = False
    requires_ev: bool = False
    requires_dual_ev: bool = False
    requires_flexibility: bool = False
    requires_battery_preheat: bool = False
    requires_island_mode: bool = False
    trigger_billing: bool = False
    trigger_overnight: bool = False
    trigger_dispatch: bool = False
    trigger_simulation: bool = False
    trigger_ev: bool = False
    trigger_thermal: bool = False


NUMBERS: tuple[GridIQNumberDescription, ...] = (
    GridIQNumberDescription(
        key="battery_size",
        name="Battery Capacity",
        icon="mdi:battery-high",
        native_min_value=5.0,
        native_max_value=200.0,
        native_step=1.0,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        mode=NumberMode.SLIDER,
        control_key="battery_capacity",
        default_value=DEFAULT_BATTERY_SIZE_KWH,
    ),
    GridIQNumberDescription(
        key="end_of_day_min_soc",
        name="End-of-Day Min SoC",
        icon="mdi:battery-arrow-down",
        native_min_value=1.0,
        native_max_value=50.0,
        native_step=1.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="min_target_soc",
        default_value=DEFAULT_MIN_TARGET_SOC,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="max_grid_charge_soc",
        name="Max Grid Charge SoC",
        icon="mdi:battery-charging-90",
        native_min_value=80.0,
        native_max_value=100.0,
        native_step=1.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="max_grid_charge_soc",
        default_value=DEFAULT_MAX_GRID_CHARGE_SOC,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="max_charge_rate",
        name="Max Battery Charge Rate",
        icon="mdi:flash-auto",
        native_min_value=1.0,
        native_max_value=30.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        mode=NumberMode.SLIDER,
        control_key="max_charge_rate",
        default_value=DEFAULT_MAX_CHARGE_RATE_KW,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="max_export_rate",
        name="Max Battery Export Rate",
        icon="mdi:battery-arrow-up",
        native_min_value=0.0,
        native_max_value=30.0,
        native_step=0.1,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        mode=NumberMode.SLIDER,
        control_key="max_export_rate",
        default_value=DEFAULT_MAX_EXPORT_RATE_KW,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="free_energy_import_cap",
        name="Free Energy Import Cap",
        icon="mdi:meter-electric",
        native_min_value=0.0,
        native_max_value=50.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        mode=NumberMode.SLIDER,
        control_key="free_energy_cap",
        default_value=0.0,
        trigger_dispatch=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="main_fuse_amps",
        name="Main Fuse Rating (Per Phase)",
        icon="mdi:fuse",
        native_min_value=0.0,
        native_max_value=200.0,
        native_step=5.0,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.SLIDER,
        control_key="main_fuse_amps",
        default_value=DEFAULT_MAIN_FUSE_AMPS,
        trigger_dispatch=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="phase_assist_margin_pct",
        name="PhaseAssist Soft Margin",
        icon="mdi:shield-percent",
        native_min_value=75.0,
        native_max_value=100.0,
        native_step=1.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="phase_assist_margin_pct",
        default_value=DEFAULT_PHASE_ASSIST_MARGIN_PCT,
        trigger_dispatch=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="inverter_passthrough_amps",
        name="Inverter Pass-Through Limit (Optional)",
        icon="mdi:electric-switch",
        native_min_value=0.0,
        native_max_value=200.0,
        native_step=5.0,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.SLIDER,
        control_key="inverter_passthrough_amps",
        default_value=DEFAULT_INVERTER_PASSTHROUGH_AMPS,
        trigger_dispatch=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="inverter_offgrid_limit_kw",
        name="Inverter AC Rating (Per Phase)",
        icon="mdi:flash-outline",
        native_min_value=1.0,
        native_max_value=30.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        mode=NumberMode.SLIDER,
        control_key="inverter_offgrid_limit_kw",
        default_value=DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
        requires_island_mode=False,
        trigger_simulation=True,
        trigger_dispatch=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="idle_export_buffer",
        name="Idle Export Buffer",
        icon="mdi:transmission-tower-export",
        native_min_value=0.0,
        native_max_value=500.0,
        native_step=10.0,
        native_unit_of_measurement=UnitOfPower.WATT,
        mode=NumberMode.SLIDER,
        control_key="idle_export_buffer",
        default_value=DEFAULT_IDLE_EXPORT_BUFFER_W,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="peak_buy_price",
        name="Peak Buy Price",
        icon="mdi:flash-alert",
        native_min_value=0.0,
        native_max_value=1.50,
        native_step=0.001,
        native_unit_of_measurement="GBP/kWh",
        mode=NumberMode.BOX,
        control_key="peak_buy_price",
        default_value=DEFAULT_PEAK_BUY_GBP,
        trigger_billing=True,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="offpeak_buy_price",
        name="Off-Peak Buy Price",
        icon="mdi:flash",
        native_min_value=0.0,
        native_max_value=0.50,
        native_step=0.001,
        native_unit_of_measurement="GBP/kWh",
        mode=NumberMode.BOX,
        control_key="offpeak_buy_price",
        default_value=DEFAULT_OFFPEAK_BUY_GBP,
        trigger_billing=True,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="flat_export_rebate",
        name="Flat Export Rebate",
        icon="mdi:transmission-tower-export",
        native_min_value=0.0,
        native_max_value=1.00,
        native_step=0.005,
        native_unit_of_measurement="GBP/kWh",
        mode=NumberMode.BOX,
        control_key="flat_export_price",
        default_value=DEFAULT_FLAT_EXPORT_GBP,
        trigger_billing=True,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="standing_charge",
        name="Daily Standing Charge",
        icon="mdi:cash-clock",
        native_min_value=0.0,
        native_max_value=2.00,
        native_step=0.005,
        native_unit_of_measurement="GBP/d",
        mode=NumberMode.BOX,
        control_key="standing_charge",
        default_value=DEFAULT_STANDING_CHARGE_GBP,
        trigger_billing=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="minimum_profit_margin",
        name="Minimum Profit Margin",
        icon="mdi:percent-circle-outline",
        native_min_value=0.0,
        native_max_value=50.0,
        native_step=1.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="arbitrage_margin",
        default_value=DEFAULT_ARBITRAGE_MARGIN_PCT,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="flex_export_bonus_p",
        name="Flexibility Export Bonus",
        icon="mdi:flash-triangle",
        native_min_value=0.0,
        native_max_value=400.0,
        native_step=5.0,
        native_unit_of_measurement="p/kWh",
        mode=NumberMode.SLIDER,
        control_key="flex_export_bonus_p",
        default_value=DEFAULT_FLEX_EXPORT_BONUS_P,
        requires_flexibility=True,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="battery_wear_cost",
        name="Battery Wear Cost",
        icon="mdi:battery-heart-outline",
        native_min_value=0.0,
        native_max_value=0.25,
        native_step=0.001,
        native_unit_of_measurement="GBP/kWh",
        mode=NumberMode.BOX,
        control_key="battery_wear_cost",
        default_value=DEFAULT_BATTERY_WEAR_COST_GBP,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="strategy_appetite_pct",
        name="Strategy Risk-Profit Appetite",
        icon="mdi:scale-balance",
        native_min_value=0.0,
        native_max_value=100.0,
        native_step=5.0,
        native_unit_of_measurement="%",
        mode=NumberMode.SLIDER,
        control_key="strategy_appetite_pct",
        default_value=DEFAULT_STRATEGY_APPETITE_PCT,
    ),
    GridIQNumberDescription(
        key="load_forecast_scaling",
        name="Load Forecast Scaling",
        icon="mdi:tune-vertical",
        native_min_value=80.0,
        native_max_value=130.0,
        native_step=5.0,
        native_unit_of_measurement="%",
        mode=NumberMode.SLIDER,
        control_key="load_forecast_scaling",
        default_value=DEFAULT_LOAD_FORECAST_SCALING_PCT,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="load_drift_cap",
        name="Live Load Drift Cap",
        icon="mdi:chart-timeline-variant",
        native_min_value=0.0,
        native_max_value=40.0,
        native_step=5.0,
        native_unit_of_measurement="%",
        mode=NumberMode.SLIDER,
        control_key="load_drift_cap",
        default_value=DEFAULT_LOAD_DRIFT_CAP_PCT,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="high_soc_dwell_penalty",
        name="Full-Charge Penalty",
        icon="mdi:battery-clock-outline",
        native_min_value=0.0,
        native_max_value=1.0,
        native_step=0.05,
        native_unit_of_measurement="p/kWh/h",
        mode=NumberMode.SLIDER,
        control_key="high_soc_dwell_penalty",
        default_value=DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="round_trip_efficiency",
        name="Battery Round-Trip Efficiency",
        icon="mdi:battery-sync",
        native_min_value=0.50,
        native_max_value=1.00,
        native_step=0.01,
        mode=NumberMode.SLIDER,
        control_key="round_trip_efficiency",
        default_value=DEFAULT_ROUND_TRIP_EFF,
        trigger_overnight=True,
        trigger_simulation=True,
    ),
    GridIQNumberDescription(
        key="damping_history_days",
        name="Damping History (Days)",
        icon="mdi:calendar-range",
        native_min_value=1.0,
        native_max_value=30.0,
        native_step=1.0,
        native_unit_of_measurement="d",
        mode=NumberMode.SLIDER,
        control_key="damping_history",
        default_value=float(DEFAULT_DAMPING_HISTORY_DAYS),
    ),
    GridIQNumberDescription(
        key="damping_delta_scale",
        name="Damping Step Speed",
        icon="mdi:tune-vertical",
        native_min_value=0.0,
        native_max_value=1.0,
        native_step=0.01,
        mode=NumberMode.SLIDER,
        control_key="damping_delta_scale",
        default_value=DEFAULT_DAMPING_DELTA_SCALE,
    ),
    # Conditional EV Charging Parameters
    GridIQNumberDescription(
        key="ev_boost_amps",
        name="EV Boost Charge Current",
        icon="mdi:current-ac",
        native_min_value=float(DEFAULT_EV_MIN_AMPS),
        native_max_value=float(DEFAULT_EV_MAX_AMPS),
        native_step=1.0,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.SLIDER,
        control_key="ev_boost_amps",
        default_value=float(DEFAULT_EV_BOOST_AMPS),
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="ev2_boost_amps",
        name="EV Wallbox 02 Boost Charge Current",
        icon="mdi:current-ac",
        native_min_value=float(DEFAULT_EV_MIN_AMPS),
        native_max_value=float(DEFAULT_EV_MAX_AMPS),
        native_step=1.0,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.SLIDER,
        control_key="ev2_boost_amps",
        default_value=float(DEFAULT_EV_BOOST_AMPS),
        requires_ev=True,
        requires_dual_ev=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="ev_solar_buffer_soc",
        name="EV Solar House Battery Buffer",
        icon="mdi:battery-charging-90",
        native_min_value=50.0,
        native_max_value=100.0,
        native_step=5.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="ev_solar_buffer_soc",
        default_value=DEFAULT_EV_SOLAR_BUFFER_SOC,
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="ev1_target_soc",
        name="EV Vehicle 1 Target SoC",
        icon="mdi:battery-charging-80",
        native_min_value=20.0,
        native_max_value=100.0,
        native_step=5.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="ev1_target_soc",
        default_value=DEFAULT_EV_TARGET_SOC,
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQNumberDescription(
        key="ev2_target_soc",
        name="EV Vehicle 2 Target SoC",
        icon="mdi:battery-charging-80",
        native_min_value=20.0,
        native_max_value=100.0,
        native_step=5.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        control_key="ev2_target_soc",
        default_value=DEFAULT_EV_TARGET_SOC,
        requires_ev=True,
        trigger_ev=True,
    ),
    # Conditional Heat Pump & Thermal Parameters
    GridIQNumberDescription(
        key="target_temp_offpeak",
        name="Off-Peak Boost Temperature",
        icon="mdi:thermometer-plus",
        native_min_value=18.0,
        native_max_value=24.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="target_temp_offpeak",
        default_value=DEFAULT_TARGET_TEMP_OFFPEAK,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="target_temp_day",
        name="Standard Day Temperature",
        icon="mdi:thermometer",
        native_min_value=17.0,
        native_max_value=23.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="target_temp_day",
        default_value=DEFAULT_TARGET_TEMP_DAY,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="target_temp_cooling",
        name="Cooling Room Target Temperature",
        icon="mdi:snowflake-thermometer",
        native_min_value=18.0,
        native_max_value=27.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="target_temp_cooling",
        default_value=DEFAULT_TARGET_TEMP_COOLING,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="target_flow_cooling",
        name="Cooling Flow Temperature",
        icon="mdi:coolant-temperature",
        native_min_value=12.0,
        native_max_value=22.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="target_flow_cooling",
        default_value=DEFAULT_TARGET_FLOW_COOLING,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="hp_heating_curve",
        name="Heat Pump Heating Curve",
        icon="mdi:chart-bell-curve",
        native_min_value=0.1,
        native_max_value=1.2,
        native_step=0.05,
        mode=NumberMode.SLIDER,
        control_key="hp_heating_curve",
        default_value=DEFAULT_HEATING_CURVE,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="hp_summer_cutoff",
        name="Summer Cutoff Temperature",
        icon="mdi:sun-thermometer",
        native_min_value=12.0,
        native_max_value=22.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="hp_summer_cutoff",
        default_value=DEFAULT_SUMMER_CUTOFF,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="hp_max_output",
        name="Heat Pump Thermal Capacity",
        icon="mdi:heat-pump-outline",
        native_min_value=3.0,
        native_max_value=16.0,
        native_step=0.5,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        mode=NumberMode.SLIDER,
        control_key="hp_max_output",
        default_value=DEFAULT_HP_MAX_OUTPUT_KW,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="battery_preheat_target_temp",
        name="Battery Preheat Target Temp",
        icon="mdi:thermometer-chevron-up",
        native_min_value=5.0,
        native_max_value=20.0,
        native_step=1.0,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="battery_preheat_target_temp",
        default_value=DEFAULT_BATTERY_PREHEAT_TARGET_C,
        requires_battery_preheat=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="battery_preheat_lead_min",
        name="Battery Preheat Lead Time",
        icon="mdi:clock-start",
        native_min_value=15.0,
        native_max_value=120.0,
        native_step=15.0,
        native_unit_of_measurement="min",
        mode=NumberMode.SLIDER,
        control_key="battery_preheat_lead_min",
        default_value=DEFAULT_BATTERY_PREHEAT_LEAD_MIN,
        requires_battery_preheat=True,
        trigger_dispatch=True,
    ),
    GridIQNumberDescription(
        key="dhw_setpoint",
        name="DHW Cylinder Setpoint",
        icon="mdi:water-thermometer",
        native_min_value=40.0,
        native_max_value=60.0,
        native_step=1.0,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="dhw_setpoint",
        default_value=DEFAULT_DHW_SETPOINT,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="dhw_volume",
        name="DHW Cylinder Volume",
        icon="mdi:water-boiler",
        native_min_value=150.0,
        native_max_value=500.0,
        native_step=10.0,
        native_unit_of_measurement="L",
        mode=NumberMode.SLIDER,
        control_key="dhw_volume",
        default_value=DEFAULT_DHW_VOLUME_L,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="dhw_custom_start_hour",
        name="DHW Custom Start Time",
        icon="mdi:clock-outline",
        native_min_value=0.0,
        native_max_value=23.5,
        native_step=0.5,
        native_unit_of_measurement="h",
        mode=NumberMode.SLIDER,
        control_key="dhw_custom_start_hour",
        default_value=DEFAULT_DHW_CUSTOM_START_HOUR,
        requires_hp=True,
        trigger_thermal=True,
    ),
    GridIQNumberDescription(
        key="solar_cal_alpha",
        name="Solar Gain Filter Alpha",
        icon="mdi:sine-wave",
        native_min_value=0.05,
        native_max_value=1.0,
        native_step=0.05,
        mode=NumberMode.SLIDER,
        control_key="solar_cal_alpha",
        default_value=0.50,
        requires_hp=True,
    ),
    GridIQNumberDescription(
        key="design_htc",
        name="Design Heat Loss Coefficient",
        icon="mdi:calculator",
        native_min_value=50.0,
        native_max_value=1000.0,
        native_step=5.0,
        native_unit_of_measurement="W/K",
        mode=NumberMode.BOX,
        control_key="design_htc",
        default_value=DEFAULT_DESIGN_HTC,
        requires_hp=True,
        trigger_thermal=True,
    ),
    GridIQNumberDescription(
        key="coupled_max_boost_c",
        name="Coupled Max Pre-Heat Boost",
        icon="mdi:thermometer-plus",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="coupled_max_boost_c",
        default_value=DEFAULT_COUPLED_MAX_BOOST_C,
        requires_hp=True,
        trigger_thermal=True,
    ),
    GridIQNumberDescription(
        key="coupled_max_coast_c",
        name="Coupled Max Peak Coast",
        icon="mdi:thermometer-minus",
        native_min_value=0.0,
        native_max_value=1.5,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        control_key="coupled_max_coast_c",
        default_value=DEFAULT_COUPLED_MAX_COAST_C,
        requires_hp=True,
        trigger_thermal=True,
    ),
    GridIQNumberDescription(
        key="coupled_min_saving_gbp",
        name="Coupled Min Daily Saving",
        icon="mdi:currency-gbp",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=0.05,
        native_unit_of_measurement="£",
        mode=NumberMode.SLIDER,
        control_key="coupled_min_saving_gbp",
        default_value=DEFAULT_COUPLED_MIN_SAVING_GBP,
        requires_hp=True,
        trigger_thermal=True,
    ),
)


def active_number_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQNumberDescription, ...]:
    """Return active number descriptions for the coordinator's current module configuration."""
    base = [
        desc
        for desc in NUMBERS
        if (not desc.requires_hp or coordinator.heat_pump_enabled)
        and (not desc.requires_ev or coordinator.ev_enabled)
        and (not desc.requires_dual_ev or coordinator.dual_ev_enabled)
        and (not desc.requires_flexibility or coordinator.flexibility_enabled)
        and (not desc.requires_battery_preheat or coordinator.supports_battery_preheat)
        and (not desc.requires_island_mode or coordinator.supports_island_mode)
    ]
    if coordinator.ev_enabled:
        extra_raw = coordinator.config.get(CONF_EV_EXTRA_VEHICLES)
        if isinstance(extra_raw, list):
            for idx, item in enumerate(extra_raw, start=3):
                if not isinstance(item, dict):
                    continue
                if not any(item.get(k) for k in ("name", "plugged_entity", "soc_entity", "tracker_entity")):
                    continue
                vid = str(item.get("id") or f"ev{idx}").strip().lower() or f"ev{idx}"
                key = f"{vid}_target_soc"
                base.append(
                    GridIQNumberDescription(
                        key=key,
                        name=f"EV Vehicle {idx} Target SoC",
                        icon="mdi:battery-charging-80",
                        native_min_value=20.0,
                        native_max_value=100.0,
                        native_step=5.0,
                        native_unit_of_measurement=PERCENTAGE,
                        mode=NumberMode.SLIDER,
                        control_key=key,
                        default_value=DEFAULT_EV_TARGET_SOC,
                        requires_ev=True,
                        trigger_ev=True,
                    )
                )
    return tuple(base)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ number entities."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        GridIQNumber(coordinator, desc)
        for desc in active_number_descriptions(coordinator)
    ]
    async_add_entities(entities)


class GridIQNumber(CoordinatorEntity[GridIQCoordinator], NumberEntity, RestoreEntity):
    """Persistent number entity backed by RestoreEntity."""

    entity_description: GridIQNumberDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQNumberDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info
        self._attr_native_value = float(
            coordinator.controls.get(description.control_key, description.default_value)
        )

    async def async_added_to_hass(self) -> None:
        """Restore previous numeric value (GridIQStorage first, then HA RestoreEntity)."""
        await super().async_added_to_hass()
        ctrl_key = self.entity_description.control_key
        storage = self.coordinator.storage
        if storage.has_persisted_control(ctrl_key):
            try:
                val = float(storage.get_persisted_control(ctrl_key))
                if self.native_min_value is not None:
                    val = max(float(self.native_min_value), val)
                if self.native_max_value is not None:
                    val = min(float(self.native_max_value), val)
                self._attr_native_value = val
            except (ValueError, TypeError):
                pass
        else:
            last_state = await self.async_get_last_state()
            if last_state is not None and last_state.state not in ("unknown", "unavailable"):
                try:
                    val = float(last_state.state)
                    self._attr_native_value = val
                    storage.set_persisted_control(ctrl_key, val)
                    self.coordinator._controls_migration_dirty = True
                except (ValueError, TypeError):
                    pass
        self.coordinator.controls[ctrl_key] = self._attr_native_value

    async def async_set_native_value(self, value: float) -> None:
        """Update numeric value, persist to GridIQStorage, and notify coordinator."""
        ctrl_key = self.entity_description.control_key
        self._attr_native_value = float(value)
        self.coordinator.controls[ctrl_key] = self._attr_native_value
        self.coordinator.storage.set_persisted_control(ctrl_key, self._attr_native_value)

        if self.entity_description.key == "end_of_day_min_soc":
            inv_base = self.coordinator.storage.get_inverter_baseline()
            inv_base["user_min_soc_explicit"] = True
        await self.coordinator.storage.async_save()

        self.async_write_ha_state()
        desc = self.entity_description
        if desc.trigger_thermal and self.coordinator.heat_pump_enabled:
            await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
            return
        if desc.trigger_billing:
            self.coordinator._billing_rates_cache = None
            await self.coordinator.async_update_billing(settle_previous_rates=True)
        if desc.trigger_overnight:
            await self.coordinator.async_calculate_overnight_target()
        if desc.trigger_simulation:
            await self.coordinator.async_run_tariff_simulation()
        if desc.trigger_dispatch:
            await self.coordinator.async_run_dispatcher()
        if desc.trigger_ev and self.coordinator.ev_enabled:
            await self.coordinator.async_run_ev_controller()
