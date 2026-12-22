"""Action button entities for GridIQ Energy Controller."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GridIQCoordinator


@dataclass(frozen=True, kw_only=True)
class GridIQButtonDescription(ButtonEntityDescription):
    """Describes a GridIQ action button entity."""

    action_fn: Callable[[GridIQCoordinator], Coroutine[Any, Any, None]]
    requires_hp: bool = False


BUTTONS: tuple[GridIQButtonDescription, ...] = (
    GridIQButtonDescription(
        key="dispatch_now",
        name="Dispatch Now",
        icon="mdi:lightning-bolt",
        action_fn=lambda c: c.async_run_dispatcher(),
    ),
    GridIQButtonDescription(
        key="calc_target",
        name="Calculate Overnight Target",
        icon="mdi:calculator-variant",
        action_fn=lambda c: c.async_calculate_overnight_target(),
    ),
    GridIQButtonDescription(
        key="tune_solcast",
        name="Tune Solcast Damping",
        icon="mdi:weather-sunny-alert",
        action_fn=lambda c: c.async_update_solar_damping(),
    ),
    GridIQButtonDescription(
        key="run_tariff_sim",
        name="Run Tariff Simulation",
        icon="mdi:matrix",
        action_fn=lambda c: c.async_run_tariff_simulation(),
    ),
    # Conditional Heat Pump & Thermal Action Buttons
    GridIQButtonDescription(
        key="predict_hp",
        name="Predict Heat Pump Load",
        icon="mdi:heat-pump-outline",
        action_fn=lambda c: c.async_predict_heatpump_load(),
        requires_hp=True,
    ),
    GridIQButtonDescription(
        key="optimize_dhw",
        name="Optimize DHW Schedule",
        icon="mdi:water-boiler-auto",
        action_fn=lambda c: c.async_optimize_dhw(),
        requires_hp=True,
    ),
    GridIQButtonDescription(
        key="boost_dhw",
        name="Trigger Hot Water Boost",
        icon="mdi:water-boiler",
        action_fn=lambda c: c.async_trigger_dhw_boost(),
        requires_hp=True,
    ),
    GridIQButtonDescription(
        key="start_decay_test",
        name="Start Thermal Decay Test",
        icon="mdi:snowflake-thermometer",
        action_fn=lambda c: c.async_start_decay_test(immediate=False),
        requires_hp=True,
    ),
    GridIQButtonDescription(
        key="run_step_test",
        name="Run Step Response Test",
        icon="mdi:chart-bell-curve-cumulative",
        action_fn=lambda c: c.async_run_step_test(),
        requires_hp=True,
    ),
    GridIQButtonDescription(
        key="run_emitter_test",
        name="Run Emitter Calibration Test",
        icon="mdi:radiator",
        action_fn=lambda c: c.async_run_emitter_test(),
        requires_hp=True,
    ),
)


def active_button_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQButtonDescription, ...]:
    """Return active button descriptions for the coordinator's current module configuration."""
    return tuple(
        desc
        for desc in BUTTONS
        if not desc.requires_hp or coordinator.heat_pump_enabled
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ action buttons."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        GridIQButton(coordinator, desc)
        for desc in active_button_descriptions(coordinator)
    ]
    async_add_entities(entities)


class GridIQButton(CoordinatorEntity[GridIQCoordinator], ButtonEntity):
    """Action button entity for GridIQ."""

    entity_description: GridIQButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQButtonDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Execute the button's coordinator action."""
        await self.entity_description.action_fn(self.coordinator)
