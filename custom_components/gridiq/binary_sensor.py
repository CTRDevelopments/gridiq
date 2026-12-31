"""Binary sensor platform for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GridIQCoordinator


@dataclass(frozen=True, kw_only=True)
class GridIQBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a GridIQ binary sensor entity."""

    requires_ev: bool = False
    requires_dual_ev: bool = False


BINARY_SENSORS: tuple[GridIQBinarySensorDescription, ...] = (
    GridIQBinarySensorDescription(
        key="ev_planned_charge_slot_active",
        name="EV Planned Charge Slot Active",
        icon="mdi:ev-station",
        requires_ev=True,
    ),
    GridIQBinarySensorDescription(
        key="ev2_planned_charge_slot_active",
        name="EV Wallbox 02 Planned Charge Slot Active",
        icon="mdi:ev-station",
        requires_ev=True,
        requires_dual_ev=True,
    ),
)


def active_binary_sensor_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQBinarySensorDescription, ...]:
    """Return active binary sensor descriptions for the coordinator's enabled modules."""
    return tuple(
        desc
        for desc in BINARY_SENSORS
        if (not desc.requires_ev or coordinator.ev_enabled)
        and (not desc.requires_dual_ev or coordinator.dual_ev_enabled)
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ binary sensor entities for a config entry."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = []
    for desc in active_binary_sensor_descriptions(coordinator):
        if desc.key in ("ev_planned_charge_slot_active", "ev2_planned_charge_slot_active"):
            entities.append(GridIQEVPlannedSlotBinarySensor(coordinator, desc))
    if entities:
        async_add_entities(entities)


class GridIQEVPlannedSlotBinarySensor(
    CoordinatorEntity[GridIQCoordinator], BinarySensorEntity
):
    """ON whenever GridIQ's 48h EV planner schedules EV charging now."""

    entity_description: GridIQBinarySensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQBinarySensorDescription | None = None,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description or BINARY_SENSORS[0]
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{self.entity_description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        if self.entity_description.key == "ev2_planned_charge_slot_active":
            return bool(self.coordinator.data.get("ev2_planned_slot_active"))
        if self.coordinator.data.get("ev_planned_slot_active"):
            return True
        ev_plan = self.coordinator.data.get("ev_plan")
        if isinstance(ev_plan, dict) and ev_plan.get("active_now"):
            return True
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ev_plan = self.coordinator.data.get("ev_plan")
        plan = ev_plan if isinstance(ev_plan, dict) else {}
        active_slot = plan.get("active_slot") if isinstance(plan.get("active_slot"), dict) else {}
        slots = plan.get("planned_slots") if isinstance(plan.get("planned_slots"), list) else []
        return {
            "vehicle_id": plan.get("vehicle_id"),
            "vehicle_name": plan.get("vehicle_name"),
            "plugged_in": bool(plan.get("plugged_in", False)),
            "ready_by_mode": plan.get("ready_by_mode"),
            "ready_by_iso": plan.get("ready_by_iso"),
            "ready_by_label": plan.get("ready_by_label"),
            "needed_kwh": plan.get("needed_kwh", 0.0),
            "planned_kwh": plan.get("planned_kwh", 0.0),
            "shortfall_kwh": plan.get("shortfall_kwh", 0.0),
            "est_cost_gbp": plan.get("est_cost_gbp", 0.0),
            "avg_rate_p": plan.get("avg_rate_p"),
            "max_price_p": plan.get("max_price_p"),
            "strict_max_price": bool(plan.get("strict_max_price", True)),
            "target_amps": active_slot.get("amps", 0),
            "planned_kw": active_slot.get("kw", 0.0),
            "slot_source": active_slot.get("source"),
            "summary": plan.get("summary", ""),
            "next_cheapest_preview": plan.get("next_cheapest_preview"),
            "planned_slots": slots[:16],
        }
