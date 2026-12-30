"""Binary sensor platform for GridIQ Energy Controller."""

from __future__ import annotations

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


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ binary sensor entities for a config entry."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = []
    if coordinator.ev_enabled:
        entities.append(GridIQEVPlannedSlotBinarySensor(coordinator))
    if entities:
        async_add_entities(entities)


class GridIQEVPlannedSlotBinarySensor(
    CoordinatorEntity[GridIQCoordinator], BinarySensorEntity
):
    """ON whenever GridIQ's 48h EV planner schedules EV charging now."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GridIQCoordinator) -> None:
        super().__init__(coordinator)
        self.entity_description = BinarySensorEntityDescription(
            key="ev_planned_charge_slot_active",
            name="EV Planned Charge Slot Active",
            icon="mdi:ev-station",
        )
        self._attr_unique_id = f"{coordinator.entry.entry_id}_ev_planned_charge_slot_active"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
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
