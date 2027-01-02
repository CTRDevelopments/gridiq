"""Persistent switch entities for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_HP_FLOW_TARGET_BASELINE,
    DEFAULT_FLEX_AUTO_JOIN_OCTOPLUS,
    DEFAULT_FLEX_EVENT_NOTIFICATIONS,
    DEFAULT_HEALTH_ALERTS_ENABLED,
    DEFAULT_MANUAL_RATE_OVERRIDE,
    DEFAULT_PHASE_ASSIST_ALERTS,
    DEFAULT_BATTERY_PREHEAT_ENABLED,
    DEFAULT_COUPLED_ADAPTIVE_SEARCH,
    DEFAULT_COUPLED_THERMAL_EXECUTE,
    DEFAULT_DHW_SMART_SLOT_BOOST,
    DEFAULT_DAILY_AUTO_OPTIMIZE_STRATEGY,
    DEFAULT_SHADOW_MODE,
    DEFAULT_SMART_LOAD_FORECASTER,
    DEFAULT_WEEKLY_BALANCE_ENABLED,
    DOMAIN,
)
from .coordinator import GridIQCoordinator
from .engines.inverter_adapter import (
    read_evcs_display_control,
    write_evcs_display_control,
)


@dataclass(frozen=True, kw_only=True)
class GridIQSwitchDescription(SwitchEntityDescription):
    """Describes a GridIQ persistent switch entity."""

    control_key: str
    default_on: bool = False
    requires_hp: bool = False
    requires_ev: bool = False
    requires_island_mode: bool = False
    requires_battery_preheat: bool = False
    requires_display_lock: bool = False
    requires_octopus: bool = False
    requires_flexibility: bool = False
    requires_flex_notifications: bool = False
    requires_health_alerts: bool = False
    requires_solar_dampening_write: bool = False
    requires_diverter: bool = False
    requires_flow_target: bool = False
    trigger_billing: bool = False
    trigger_overnight: bool = False
    trigger_dispatch: bool = False
    trigger_simulation: bool = False
    trigger_ev: bool = False


SWITCHES: tuple[GridIQSwitchDescription, ...] = (
    GridIQSwitchDescription(
        key="dispatcher",
        name="Dispatcher Enable",
        icon="mdi:engine",
        control_key="dispatcher_enable",
        default_on=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="shadow_mode",
        name="Shadow Mode (Read-Only Learning)",
        icon="mdi:ghost-outline",
        control_key="shadow_mode",
        default_on=DEFAULT_SHADOW_MODE,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="off_grid_idle",
        name="Off-Grid Idle Mode",
        icon="mdi:transmission-tower-off",
        control_key="off_grid_idle_enable",
        default_on=False,
        requires_island_mode=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="peak_arbitrage_topup",
        name="Daytime Peak Top-Up",
        icon="mdi:battery-charging-high",
        control_key="peak_arbitrage_topup",
        default_on=False,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="battery_preheat_enable",
        name="Battery Preheat Enable",
        icon="mdi:radiator",
        control_key="battery_preheat_enable",
        default_on=DEFAULT_BATTERY_PREHEAT_ENABLED,
        requires_battery_preheat=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="phase_assist_alerts",
        name="PhaseAssist Overload Alerts",
        icon="mdi:bell-alert",
        control_key="phase_assist_alerts",
        default_on=DEFAULT_PHASE_ASSIST_ALERTS,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="weekly_balance_enabled",
        name="Weekly 100% Balance Charge",
        icon="mdi:battery-check",
        control_key="weekly_balance_enabled",
        default_on=DEFAULT_WEEKLY_BALANCE_ENABLED,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="manual_rate_override",
        name="Manual Active Rate Override",
        icon="mdi:cash-edit",
        control_key="manual_rate_override",
        default_on=DEFAULT_MANUAL_RATE_OVERRIDE,
        trigger_billing=True,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="daily_auto_optimize_strategy",
        name="Daily Auto-Optimize Strategy",
        icon="mdi:auto-fix",
        control_key="daily_auto_optimize_strategy",
        default_on=DEFAULT_DAILY_AUTO_OPTIMIZE_STRATEGY,
    ),
    GridIQSwitchDescription(
        key="smart_load_forecaster",
        name="Smart Load Forecaster",
        icon="mdi:home-analytics",
        control_key="smart_load_forecaster",
        default_on=DEFAULT_SMART_LOAD_FORECASTER,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="apply_learned_battery",
        name="Apply Learned Battery Stats",
        icon="mdi:battery-sync",
        control_key="apply_learned_battery",
        default_on=False,
        trigger_overnight=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="solcast_api_write",
        name="Push Shading Factors to Solcast",
        icon="mdi:cloud-upload",
        control_key="damping_write_enable",
        default_on=False,
        requires_solar_dampening_write=True,
    ),
    GridIQSwitchDescription(
        key="flex_auto_join_octoplus",
        name="Auto-Join Octoplus Power Down",
        icon="mdi:lightning-bolt-circle",
        control_key="flex_auto_join_octoplus",
        default_on=DEFAULT_FLEX_AUTO_JOIN_OCTOPLUS,
        requires_octopus=True,
        trigger_simulation=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="flex_event_notifications",
        name="Grid Flexibility Event Alerts",
        icon="mdi:bell-ring-outline",
        control_key="flex_event_notifications",
        default_on=DEFAULT_FLEX_EVENT_NOTIFICATIONS,
        requires_flexibility=True,
        requires_flex_notifications=True,
    ),
    GridIQSwitchDescription(
        key="health_alerts",
        name="Proactive Health Alerts",
        icon="mdi:heart-pulse",
        control_key="health_alerts_enabled",
        default_on=DEFAULT_HEALTH_ALERTS_ENABLED,
        requires_health_alerts=True,
    ),
    # Conditional EV Charging Switches
    GridIQSwitchDescription(
        key="ev_automation_enable",
        name="EV Automation Enable",
        icon="mdi:ev-station",
        control_key="ev_automation_enable",
        default_on=True,
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQSwitchDescription(
        key="ev_display_control",
        name="EVCS Display Control",
        icon="mdi:monitor-lock",
        control_key="ev_display_control",
        default_on=True,
        requires_ev=True,
        requires_display_lock=True,
        trigger_ev=True,
    ),
    GridIQSwitchDescription(
        key="ev_allow_smart_tariff_solar",
        name="EV Allow Solar on Smart-Tariff Car",
        icon="mdi:solar-power-variant",
        control_key="ev_allow_smart_tariff_solar",
        default_on=True,
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQSwitchDescription(
        key="ev_pause_supplier_for_export",
        name="EV Pause Supplier Charge for High Export",
        icon="mdi:transmission-tower-export",
        control_key="ev_pause_supplier_for_export",
        default_on=False,
        requires_ev=True,
        trigger_ev=True,
    ),
    # Conditional Heat Pump & Thermal Switches
    GridIQSwitchDescription(
        key="hp_battery_quarantine",
        name="HP Battery Reserve",
        icon="mdi:shield-home",
        control_key="hp_quarantine",
        default_on=True,
        requires_hp=True,
        trigger_dispatch=True,
    ),
    GridIQSwitchDescription(
        key="mpc_master_switch",
        name="MPC AI Flow Control",
        icon="mdi:brain",
        control_key="mpc_master_switch",
        default_on=False,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="dhw_auto_schedule",
        name="DHW Auto-Schedule",
        icon="mdi:water-boiler-auto",
        control_key="dhw_auto_schedule",
        default_on=True,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="solar_calibration_armed",
        name="Solar Gain Calibrator Armed",
        icon="mdi:shield-check",
        control_key="solar_cal_armed",
        default_on=True,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="thermal_decay_armed",
        name="Thermal Decay Test Armed",
        icon="mdi:weather-sunset-down",
        control_key="decay_cal_armed",
        default_on=False,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="diverter_export_guard",
        name="Solar Diverter Export Guard",
        icon="mdi:water-boiler-off",
        control_key="diverter_export_guard",
        default_on=False,
        requires_diverter=True,
    ),
    GridIQSwitchDescription(
        key="hp_curve_auto_sync",
        name="Auto-Sync Settings from Heat Pump",
        icon="mdi:chart-bell-curve-cumulative",
        control_key="hp_curve_auto_sync",
        default_on=True,
        requires_hp=True,
        requires_flow_target=True,
    ),
    GridIQSwitchDescription(
        key="coupled_thermal_execute",
        name="Coupled Thermal Auto-Execute",
        icon="mdi:home-lightning-bolt-outline",
        control_key="coupled_thermal_execute",
        default_on=DEFAULT_COUPLED_THERMAL_EXECUTE,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="coupled_adaptive_search",
        name="Adaptive Heating & DHW Search (Sim)",
        icon="mdi:auto-fix",
        control_key="coupled_adaptive_search",
        default_on=DEFAULT_COUPLED_ADAPTIVE_SEARCH,
        requires_hp=True,
    ),
    GridIQSwitchDescription(
        key="dhw_smart_slot_boost",
        name="Smart / Free-Energy DHW Boost",
        icon="mdi:water-boiler-auto",
        control_key="dhw_smart_slot_boost",
        default_on=DEFAULT_DHW_SMART_SLOT_BOOST,
        requires_hp=True,
    ),
)


def active_switch_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQSwitchDescription, ...]:
    """Return active switch descriptions for the coordinator's current module configuration."""
    return tuple(
        desc
        for desc in SWITCHES
        if (not desc.requires_hp or coordinator.heat_pump_enabled)
        and (not desc.requires_ev or coordinator.ev_enabled)
        and (not desc.requires_island_mode or coordinator.supports_island_mode)
        and (not desc.requires_battery_preheat or coordinator.supports_battery_preheat)
        and (not desc.requires_display_lock or coordinator.supports_display_lock)
        and (not desc.requires_octopus or coordinator.is_octopus_tariff)
        and (not desc.requires_flexibility or coordinator.flexibility_enabled)
        and (not desc.requires_flex_notifications or coordinator.flex_notifications_configured)
        and (not desc.requires_health_alerts or coordinator.health_alerts_configured)
        and (not desc.requires_solar_dampening_write or coordinator.solar_forecast_capabilities.supports_external_dampening_write)
        and (not desc.requires_diverter or bool(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY)))
        and (not desc.requires_flow_target or bool(coordinator.config.get(CONF_HP_FLOW_TARGET_BASELINE)))
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ switches."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        GridIQSwitch(coordinator, desc)
        for desc in active_switch_descriptions(coordinator)
    ]
    async_add_entities(entities)


class GridIQSwitch(CoordinatorEntity[GridIQCoordinator], SwitchEntity, RestoreEntity):
    """Persistent switch entity backed by RestoreEntity."""

    entity_description: GridIQSwitchDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQSwitchDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info
        self._display_hold_until: float = 0.0
        self._attr_is_on = bool(
            coordinator.controls.get(description.control_key, description.default_on)
        )

    @property
    def is_on(self) -> bool | None:
        """Keep live switches synced with coordinator control state."""
        if (
            self.entity_description.key == "ev_display_control"
            and self.coordinator.supports_display_lock
            and time.monotonic() >= self._display_hold_until
        ):
            live_disp = read_evcs_display_control(self.coordinator)
            if live_disp is not None:
                self._attr_is_on = live_disp
                self.coordinator.controls["ev_display_control"] = live_disp
        elif self.entity_description.key == "dispatcher":
            self._attr_is_on = bool(
                self.coordinator.controls.get("dispatcher_enable", self._attr_is_on)
            )
        elif self.entity_description.key == "shadow_mode":
            from .engines.load_forecaster import get_shadow_mode_status

            self._attr_is_on = bool(get_shadow_mode_status(self.coordinator).get("active", False))
        return self._attr_is_on

    async def async_added_to_hass(self) -> None:
        """Restore previous switch state on Home Assistant restart."""
        await super().async_added_to_hass()
        if (
            self.entity_description.key == "ev_display_control"
            and self.coordinator.supports_display_lock
        ):
            live_disp = read_evcs_display_control(self.coordinator)
            if live_disp is not None:
                self._attr_is_on = live_disp
                self.coordinator.controls["ev_display_control"] = live_disp
                return

        if self.entity_description.key == "dispatcher":
            d_state = self.coordinator.storage.get_dispatch_state()
            if d_state.get("persisted"):
                self._attr_is_on = bool(d_state.get("dispatcher_enable", True))
                self.coordinator.controls["dispatcher_enable"] = self._attr_is_on
                return
            last_state = await self.async_get_last_state()
            if last_state is not None and last_state.state in (STATE_ON, STATE_OFF):
                self._attr_is_on = last_state.state == STATE_ON
                self.coordinator.controls["dispatcher_enable"] = self._attr_is_on
                if not self._attr_is_on:
                    # Upgrade safety: already stopped before restart -> stay parked without writing
                    self.coordinator.controls["ess_mode"] = "Stop"
                    self.coordinator._kill_switch_parked = True
                    self.coordinator.storage.update_dispatch_state(
                        dispatcher_enable=False,
                        ess_mode="Stop",
                        kill_switch_parked=True,
                    )
                    await self.coordinator.storage.async_save()
            return

        ctrl_key = self.entity_description.control_key
        storage = self.coordinator.storage
        if (
            self.entity_description.key != "thermal_calibration_active"
            and storage.has_persisted_control(ctrl_key)
        ):
            self._attr_is_on = bool(storage.get_persisted_control(ctrl_key))
        else:
            last_state = await self.async_get_last_state()
            if last_state is not None and last_state.state in (STATE_ON, STATE_OFF):
                self._attr_is_on = last_state.state == STATE_ON
                if self.entity_description.key not in ("thermal_calibration_active", "ev_display_control"):
                    storage.set_persisted_control(ctrl_key, self._attr_is_on)
                    self.coordinator._controls_migration_dirty = True
        self.coordinator.controls[ctrl_key] = self._attr_is_on

    async def _async_apply_post_toggle(self) -> None:
        """Run downstream billing, planner, simulation, and dispatch hooks."""
        desc = self.entity_description
        if desc.trigger_billing:
            self.coordinator._billing_rates_cache = None
            await self.coordinator.async_update_billing(settle_previous_rates=True)
        if desc.trigger_overnight:
            await self.coordinator.async_calculate_overnight_target()
        if desc.trigger_simulation:
            await self.coordinator.async_run_tariff_simulation()
        if desc.trigger_dispatch:
            await self.coordinator.async_run_dispatcher()
        if desc.trigger_ev:
            await self.coordinator.async_run_ev_controller()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        if (
            self.entity_description.key == "coupled_thermal_execute"
            and not getattr(self.coordinator, "tariff_configured", True)
        ):
            self._attr_is_on = False
            self.coordinator.controls["coupled_thermal_execute"] = False
            self.async_write_ha_state()
            return
        self._attr_is_on = True
        self.coordinator.controls[self.entity_description.control_key] = True

        if self.entity_description.key == "dispatcher":
            if str(self.coordinator.controls.get("ess_mode", "Auto")) == "Stop":
                self.coordinator.controls["ess_mode"] = "Auto"
            self.coordinator._kill_switch_parked = False
            self.coordinator._manual_override_note = ""
            self.coordinator.storage.update_dispatch_state(
                dispatcher_enable=True,
                ess_mode=str(self.coordinator.controls.get("ess_mode", "Auto")),
                kill_switch_parked=False,
                manual_override_note="",
            )
            await self.coordinator.storage.async_save()
        elif self.entity_description.key == "shadow_mode":
            monitor = getattr(self.coordinator, "conflict_monitor", None)
            if monitor is not None:
                monitor.clear_adapter_expectations("inverter")
        elif (
            self.entity_description.key == "ev_display_control"
            and self.coordinator.supports_display_lock
        ):
            self._display_hold_until = time.monotonic() + 10.0
            await write_evcs_display_control(self.coordinator, True)

        if self.entity_description.key not in ("dispatcher", "thermal_calibration_active", "ev_display_control"):
            self.coordinator.storage.set_persisted_control(self.entity_description.control_key, True)
            await self.coordinator.storage.async_save()

        self.async_write_ha_state()

        if self.entity_description.key == "mpc_master_switch":
            await self.coordinator.async_optimize_dhw()
            await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_run_mpc_loop()
            return

        if self.entity_description.key in ("coupled_thermal_execute", "coupled_adaptive_search"):
            await self.coordinator.async_predict_heatpump_load()
            if self.coordinator.controls.get("mpc_master_switch", False):
                await self.coordinator.async_run_mpc_loop()
            return
        if self.entity_description.key == "dhw_smart_slot_boost":
            await self.coordinator.async_evaluate_cheap_dhw_and_immersion()
            return

        if self.entity_description.key == "flex_auto_join_octoplus":
            await self.coordinator.async_refresh_flexibility(trigger_replan=False)

        await self._async_apply_post_toggle()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        was_on = bool(
            self.coordinator.controls.get(
                self.entity_description.control_key, self._attr_is_on
            )
        )
        self._attr_is_on = False
        self.coordinator.controls[self.entity_description.control_key] = False

        if self.entity_description.key == "dispatcher":
            self.coordinator.controls["ess_mode"] = "Stop"
            self.coordinator.storage.update_dispatch_state(
                dispatcher_enable=False,
                ess_mode="Stop",
            )
            await self.coordinator.storage.async_save()
        elif self.entity_description.key == "shadow_mode":
            self.coordinator.storage.set_shadow_mode_bypass(True)
        elif (
            self.entity_description.key == "ev_display_control"
            and self.coordinator.supports_display_lock
        ):
            self._display_hold_until = time.monotonic() + 10.0
            await write_evcs_display_control(self.coordinator, False)
        elif (
            self.entity_description.key == "ev_automation_enable"
            and self.coordinator.supports_display_lock
        ):
            self._display_hold_until = time.monotonic() + 10.0
            await write_evcs_display_control(self.coordinator, True)
            self.coordinator.controls["ev_display_control"] = True

        if self.entity_description.key not in ("dispatcher", "thermal_calibration_active", "ev_display_control"):
            self.coordinator.storage.set_persisted_control(self.entity_description.control_key, False)
            await self.coordinator.storage.async_save()

        self.async_write_ha_state()

        if self.entity_description.key == "mpc_master_switch":
            if was_on or self.coordinator.storage.get_heatpump_baseline().get("mpc_has_written"):
                await self.coordinator.async_handback_mpc()
            await self.coordinator.async_optimize_dhw()
        elif self.entity_description.key in ("coupled_thermal_execute", "coupled_adaptive_search"):
            await self.coordinator.async_predict_heatpump_load()
            if self.coordinator.controls.get("mpc_master_switch", False):
                await self.coordinator.async_run_mpc_loop()
            return
        elif self.entity_description.key == "dhw_smart_slot_boost":
            await self.coordinator.async_evaluate_cheap_dhw_and_immersion()
            return

        if (
            self.entity_description.key == "thermal_decay_armed"
            and self.coordinator.storage.get_calibration_test().get("active")
        ):
            await self.coordinator.async_cancel_calibration_test(reason="disarmed")
            return

        await self._async_apply_post_toggle()
