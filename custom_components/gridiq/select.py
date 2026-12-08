"""Persistent select entities for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_HEATPUMP_MODEL,
    DEFAULT_HEATPUMP_MODEL,
    DOMAIN,
    ROOM_MOD_MODES,
    STRATEGIES,
)
from .coordinator import GridIQCoordinator
from .engines.heatpump_profiles import HEATPUMP_MODEL_OPTIONS, get_heatpump_profile

ESS_MIN_SOC_OPTIONS: list[str] = [f"{pct}%" for pct in range(10, 105, 5)]


@dataclass(frozen=True, kw_only=True)
class GridIQSelectDescription(SelectEntityDescription):
    """Describes a GridIQ persistent select entity."""

    control_key: str
    default_option: str
    requires_hp: bool = False
    trigger_dispatch: bool = False


SELECTS: tuple[GridIQSelectDescription, ...] = (
    GridIQSelectDescription(
        key="tariff_strategy",
        name="Active Tariff Strategy",
        icon="mdi:strategy",
        options=STRATEGIES,
        control_key="tariff_strategy",
        default_option=STRATEGIES[0],
        trigger_dispatch=True,
    ),
    GridIQSelectDescription(
        key="victron_mode",
        name="Victron Inverter Mode",
        icon="mdi:power-plug",
        options=["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"],
        control_key="victron_mode",
        default_option="3 - On",
    ),
    GridIQSelectDescription(
        key="ess_min_soc",
        name="Victron ESS Minimum SoC",
        icon="mdi:battery-lock",
        options=ESS_MIN_SOC_OPTIONS,
        control_key="ess_min_soc",
        default_option="10%",
    ),
    GridIQSelectDescription(
        key="heatpump_model",
        name="Heat Pump Model",
        icon="mdi:heat-pump",
        options=HEATPUMP_MODEL_OPTIONS,
        control_key="heatpump_model",
        default_option=DEFAULT_HEATPUMP_MODEL,
        requires_hp=True,
    ),
    GridIQSelectDescription(
        key="hp_room_temp_mod",
        name="Room Temperature Modulation",
        icon="mdi:thermostat-auto",
        options=ROOM_MOD_MODES,
        control_key="hp_room_mod",
        default_option=ROOM_MOD_MODES[0],
        requires_hp=True,
    ),
    GridIQSelectDescription(
        key="eddi_boost_target",
        name="Eddi Boost Heater Element",
        icon="mdi:water-boiler",
        options=["Heater 1", "Heater 2"],
        control_key="eddi_boost_target",
        default_option="Heater 1",
        requires_hp=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridIQ select entities."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        GridIQSelect(coordinator, desc)
        for desc in SELECTS
        if not desc.requires_hp or coordinator.heat_pump_enabled
    ]
    async_add_entities(entities)


class GridIQSelect(CoordinatorEntity[GridIQCoordinator], SelectEntity, RestoreEntity):
    """Persistent select entity backed by RestoreEntity."""

    entity_description: GridIQSelectDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridIQCoordinator,
        description: GridIQSelectDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info
        self._fallback_option = str(
            coordinator.controls.get(description.control_key, description.default_option)
        )

    def _apply_heatpump_profile_specs(self, model_name: str) -> None:
        """Sync rated output and modulation specs when a named heat pump profile is active."""
        profile = get_heatpump_profile(model_name)
        if not profile.is_custom:
            self.coordinator.controls["hp_max_output"] = profile.max_output_kw
            self.coordinator.controls["hp_min_elec"] = profile.min_elec_w
            self.coordinator.controls["hp_standby_power"] = profile.standby_w

    @property
    def current_option(self) -> str | None:
        """Reflect live coordinator control value so automated & manual changes stay synced."""
        val = str(
            self.coordinator.controls.get(
                self.entity_description.control_key, self._fallback_option
            )
        )
        if val in (self.entity_description.options or []):
            return val
        return self._fallback_option

    async def async_added_to_hass(self) -> None:
        """Restore previous selected option on Home Assistant restart."""
        await super().async_added_to_hass()
        if self.entity_description.key == "heatpump_model":
            configured = self.coordinator.config.get(CONF_HEATPUMP_MODEL)
            if configured in (self.entity_description.options or []):
                self._fallback_option = str(configured)
                self.coordinator.controls["heatpump_model"] = self._fallback_option
                self._apply_heatpump_profile_specs(self._fallback_option)
                return

        last_state = await self.async_get_last_state()
        if (
            last_state is not None
            and last_state.state in (self.entity_description.options or [])
        ):
            self._fallback_option = last_state.state
        self.coordinator.controls[self.entity_description.control_key] = (
            self._fallback_option
        )
        if self.entity_description.key == "heatpump_model":
            self._apply_heatpump_profile_specs(self._fallback_option)

    async def async_select_option(self, option: str) -> None:
        """Change the selected option and dispatch direct overrides when applicable."""
        self._fallback_option = option
        self.coordinator.controls[self.entity_description.control_key] = option
        self.async_write_ha_state()

        if self.entity_description.key == "heatpump_model":
            self._apply_heatpump_profile_specs(option)
            await self.coordinator.async_optimize_dhw()
            await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
            return

        if self.entity_description.key == "victron_mode":
            try:
                mode_int = int(option.split("-", 1)[0].strip())
            except (ValueError, IndexError):
                return
            from .engines.dispatcher import async_write_manual_vebus_mode

            await async_write_manual_vebus_mode(self.coordinator, mode_int)
            return

        if self.entity_description.key == "ess_min_soc":
            try:
                soc_pct = float(option.replace("%", "").strip())
            except ValueError:
                return
            from .engines.dispatcher import async_write_manual_min_soc

            await async_write_manual_min_soc(self.coordinator, soc_pct)
            return

        if self.entity_description.trigger_dispatch:
            await self.coordinator.async_run_dispatcher()
