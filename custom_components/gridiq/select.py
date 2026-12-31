"""Persistent select entities for GridIQ Energy Controller."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .adapters.registry import resolve_heatpump_adapter, resolve_inverter_adapter
from .adapters.tariffs import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    TARIFF_PAIRINGS,
    get_pairing,
)
from .const import (
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV_EXTRA_VEHICLES,
    CONF_HEATPUMP_MODEL,
    CONTROL_SCOPE_OPTIONS,
    DEFAULT_CONTROL_SCOPE,
    DEFAULT_HEATPUMP_MODEL,
    DEFAULT_OFFPEAK_CHARGE_MODE,
    DOMAIN,
    OFFPEAK_MODE_FULL,
    OFFPEAK_MODE_GENTLE,
    OFFPEAK_MODE_JIT,
    DEFAULT_DIVERTER_CHEAP_BOOST_MODE,
    DEFAULT_EV_DUAL_PRIORITY,
    DIVERTER_CHEAP_BOOST_MODES,
    EV_DUAL_PRIORITY_MODES,
    EV_MODES,
    ROOM_MOD_MODES,
)
from .coordinator import GridIQCoordinator
from .engines.heatpump_profiles import HEATPUMP_MODEL_OPTIONS, get_heatpump_profile

ESS_MODES: list[str] = ["Auto", "Force Charge", "Force Export", "Stop"]
ESS_MIN_SOC_OPTIONS: list[str] = [f"{pct}%" for pct in range(0, 105, 5)]
OFFPEAK_CHARGE_MODES: list[str] = [
    OFFPEAK_MODE_GENTLE,
    OFFPEAK_MODE_JIT,
    OFFPEAK_MODE_FULL,
]
SOLAR_FORECAST_ESTIMATES: list[str] = [
    "Auto (Risk-Blended)",
    "Auto (Risk-Cautious)",
    "P10 (Conservative)",
    "P50 (Expected)",
    "P90 (Optimistic)",
]
TARIFF_PAIRING_LABELS: list[str] = [p.label for p in TARIFF_PAIRINGS]
_LABEL_TO_PAIRING_ID: dict[str, str] = {p.label: p.pairing_id for p in TARIFF_PAIRINGS}
HP_DHW_SCHEDULES: list[str] = [
    "Auto (Optimizer)",
    "Controller / HA Schedule",
    "Learned (Controller Pattern)",
    "Custom Time",
    "Off-Peak (Night)",
    "Morning (06:00)",
    "Midday (13:00)",
    "Evening (17:00)",
    "None / Separate",
]


@dataclass(frozen=True, kw_only=True)
class GridIQSelectDescription(SelectEntityDescription):
    """Describes a GridIQ persistent select entity."""

    control_key: str
    default_option: str
    requires_hp: bool = False
    requires_ev: bool = False
    requires_dual_ev: bool = False
    requires_island_mode: bool = False
    requires_min_soc_write: bool = False
    requires_diverter: bool = False
    trigger_dispatch: bool = False
    trigger_ev: bool = False
    trigger_thermal: bool = False


SELECTS: tuple[GridIQSelectDescription, ...] = (
    GridIQSelectDescription(
        key="ess_mode",
        name="Operating Mode",
        icon="mdi:tune-variant",
        options=ESS_MODES,
        control_key="ess_mode",
        default_option="Auto",
        trigger_dispatch=True,
    ),
    GridIQSelectDescription(
        key="control_scope",
        name="Inverter Control Scope",
        icon="mdi:shield-half-full",
        options=CONTROL_SCOPE_OPTIONS,
        control_key="control_scope",
        default_option=DEFAULT_CONTROL_SCOPE,
        trigger_dispatch=True,
    ),
    GridIQSelectDescription(
        key="tariff_strategy",
        name="Active Tariff Pairing",
        icon="mdi:strategy",
        options=TARIFF_PAIRING_LABELS,
        control_key="tariff_strategy",
        default_option=get_pairing(DEFAULT_ACTIVE_TARIFF_PAIRING).label,
        trigger_dispatch=True,
    ),
    GridIQSelectDescription(
        key="offpeak_charge_mode",
        name="Off-Peak Charge Mode",
        icon="mdi:battery-charging-medium",
        options=OFFPEAK_CHARGE_MODES,
        control_key="offpeak_charge_mode",
        default_option=DEFAULT_OFFPEAK_CHARGE_MODE,
    ),
    GridIQSelectDescription(
        key="solar_forecast_estimate",
        name="Solar Forecast Estimate",
        icon="mdi:weather-sunny",
        options=SOLAR_FORECAST_ESTIMATES,
        control_key="solar_forecast_estimate",
        default_option="P50 (Expected)",
    ),
    GridIQSelectDescription(
        key="inverter_grid_mode",
        name="Inverter Grid Mode",
        icon="mdi:power-plug",
        options=["1 - Charger Only", "2 - Inverter Only", "3 - On", "4 - Off"],
        control_key="inverter_grid_mode",
        default_option="3 - On",
        requires_island_mode=True,
    ),
    GridIQSelectDescription(
        key="battery_min_soc",
        name="Battery Minimum Reserve SoC",
        icon="mdi:battery-lock",
        options=ESS_MIN_SOC_OPTIONS,
        control_key="battery_min_soc",
        default_option="10%",
        requires_min_soc_write=True,
    ),
    # Conditional EV Charging Selects
    GridIQSelectDescription(
        key="ev_mode",
        name="EV Charge Mode",
        icon="mdi:car-electric",
        options=EV_MODES,
        control_key="ev_mode",
        default_option=EV_MODES[0],
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQSelectDescription(
        key="ev_vehicle_override",
        name="EV Vehicle Selection",
        icon="mdi:car-multiple",
        options=["Auto-Detect", "Guest"],
        control_key="ev_vehicle_override",
        default_option="Auto-Detect",
        requires_ev=True,
        trigger_ev=True,
    ),
    GridIQSelectDescription(
        key="ev2_mode",
        name="EV Wallbox 02 Charge Mode",
        icon="mdi:car-electric",
        options=EV_MODES,
        control_key="ev2_mode",
        default_option=EV_MODES[0],
        requires_ev=True,
        requires_dual_ev=True,
        trigger_ev=True,
    ),
    GridIQSelectDescription(
        key="ev2_vehicle_override",
        name="EV Wallbox 02 Vehicle Selection",
        icon="mdi:car-multiple",
        options=["Auto-Detect", "Guest"],
        control_key="ev2_vehicle_override",
        default_option="Auto-Detect",
        requires_ev=True,
        requires_dual_ev=True,
        trigger_ev=True,
    ),
    GridIQSelectDescription(
        key="ev_dual_priority",
        name="Dual EV Priority Mode",
        icon="mdi:priority-high",
        options=EV_DUAL_PRIORITY_MODES,
        control_key="ev_dual_priority",
        default_option=DEFAULT_EV_DUAL_PRIORITY,
        requires_ev=True,
        requires_dual_ev=True,
        trigger_ev=True,
    ),
    # Conditional Heat Pump Selects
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
        trigger_thermal=True,
    ),
    GridIQSelectDescription(
        key="hp_dhw_schedule",
        name="DHW Schedule Mode",
        icon="mdi:water-boiler-auto",
        options=HP_DHW_SCHEDULES,
        control_key="hp_dhw_schedule",
        default_option=HP_DHW_SCHEDULES[0],
        requires_hp=True,
        trigger_thermal=True,
    ),
    GridIQSelectDescription(
        key="diverter_boost_target",
        name="Solar Diverter Boost Target",
        icon="mdi:water-boiler",
        options=["Heater 1", "Heater 2"],
        control_key="diverter_boost_target",
        default_option="Heater 1",
        requires_hp=True,
        requires_diverter=True,
    ),
    GridIQSelectDescription(
        key="diverter_cheap_boost_mode",
        name="Immersion Boost on Cheap/Free Slots",
        icon="mdi:lightning-bolt-circle",
        options=DIVERTER_CHEAP_BOOST_MODES,
        control_key="diverter_cheap_boost_mode",
        default_option=DEFAULT_DIVERTER_CHEAP_BOOST_MODE,
        requires_hp=True,
        requires_diverter=True,
        trigger_thermal=True,
    ),
)


def _build_ev_vehicle_options(coordinator: GridIQCoordinator) -> list[str]:
    """Build dynamic dropdown options matching configured EV profiles."""
    cfg = coordinator.config
    opts: list[str] = ["Auto-Detect"]

    specs = (
        (
            CONF_EV1_NAME,
            (CONF_EV1_PLUGGED_ENTITY, CONF_EV1_SOC_ENTITY, CONF_EV1_TRACKER_ENTITY),
            "Vehicle 1",
        ),
        (
            CONF_EV2_NAME,
            (CONF_EV2_PLUGGED_ENTITY, CONF_EV2_SOC_ENTITY, CONF_EV2_TRACKER_ENTITY),
            "Vehicle 2",
        ),
    )

    for k_name, entity_keys, fallback_name in specs:
        name = str(cfg.get(k_name) or "").strip()
        if not name and any(cfg.get(k) for k in entity_keys):
            name = fallback_name
        if name and name not in opts:
            opts.append(name)

    extra_raw = cfg.get(CONF_EV_EXTRA_VEHICLES)
    if isinstance(extra_raw, list):
        for idx, item in enumerate(extra_raw, start=3):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name and any(item.get(k) for k in ("plugged_entity", "soc_entity", "tracker_entity")):
                name = f"Vehicle {idx}"
            if name and name not in opts:
                opts.append(name)

    if "Guest" not in opts:
        opts.append("Guest")
    return opts


def active_select_descriptions(
    coordinator: GridIQCoordinator,
) -> tuple[GridIQSelectDescription, ...]:
    """Return active select descriptions for the coordinator's current module configuration."""
    inv_caps = resolve_inverter_adapter(coordinator.config).capabilities
    hp_caps = resolve_heatpump_adapter(coordinator.config).effective_capabilities(
        coordinator.config
    )
    return tuple(
        desc
        for desc in SELECTS
        if (not desc.requires_hp or coordinator.heat_pump_enabled)
        and (not desc.requires_ev or coordinator.ev_enabled)
        and (not desc.requires_dual_ev or coordinator.dual_ev_enabled)
        and (not desc.requires_island_mode or coordinator.supports_island_mode)
        and (not desc.requires_min_soc_write or inv_caps.supports_min_soc_write)
        and (not desc.requires_diverter or hp_caps.supports_diverter_boost)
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
        for desc in active_select_descriptions(coordinator)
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

    @property
    def options(self) -> list[str]:
        """Return dynamic vehicle list for EV selection, or static options otherwise."""
        if self.entity_description.key in ("ev_vehicle_override", "ev2_vehicle_override"):
            return _build_ev_vehicle_options(self.coordinator)
        return list(self.entity_description.options or [])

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
        opts = self.options
        val = str(
            self.coordinator.controls.get(
                self.entity_description.control_key, self._fallback_option
            )
        )
        if val in opts:
            return val
        if self._fallback_option in opts:
            return self._fallback_option
        return opts[0] if opts else None

    async def async_added_to_hass(self) -> None:
        """Restore previous selected option on Home Assistant restart."""
        await super().async_added_to_hass()
        opts = self.options

        if self.entity_description.key == "ess_mode":
            d_state = self.coordinator.storage.get_dispatch_state()
            if d_state.get("persisted"):
                saved_mode = str(d_state.get("ess_mode") or "Auto")
                if saved_mode in opts:
                    self._fallback_option = saved_mode
                self.coordinator.controls["ess_mode"] = self._fallback_option
                self.coordinator.controls["dispatcher_enable"] = (
                    self._fallback_option != "Stop"
                )
                return

            last_state = await self.async_get_last_state()
            if last_state is not None and last_state.state in opts:
                self._fallback_option = last_state.state
            elif not self.coordinator.controls.get("dispatcher_enable", True):
                self._fallback_option = "Stop"
            elif self._fallback_option not in opts and opts:
                self._fallback_option = opts[0]

            # Respect dispatcher=off if switch restored first
            if not self.coordinator.controls.get("dispatcher_enable", True):
                self._fallback_option = "Stop"

            self.coordinator.controls["ess_mode"] = self._fallback_option
            if self._fallback_option == "Stop":
                self.coordinator.controls["dispatcher_enable"] = False
                self.coordinator._kill_switch_parked = True
                self.coordinator.storage.update_dispatch_state(
                    dispatcher_enable=False,
                    ess_mode="Stop",
                    kill_switch_parked=True,
                )
                await self.coordinator.storage.async_save()
            else:
                self.coordinator.controls["dispatcher_enable"] = True
            return

        if self.entity_description.key == "tariff_strategy":
            configured_pid = (
                self.coordinator.entry.options.get(CONF_ACTIVE_TARIFF_PAIRING)
                or self.coordinator.entry.data.get(CONF_ACTIVE_TARIFF_PAIRING)
            )
            if configured_pid:
                pairing = get_pairing(str(configured_pid))
                self._fallback_option = pairing.label
                self.coordinator.controls["tariff_strategy"] = pairing.label
                self.coordinator.controls["active_tariff_pairing_override"] = None
                return

        if self.entity_description.key == "heatpump_model":
            configured = self.coordinator.config.get(CONF_HEATPUMP_MODEL)
            if configured in opts:
                self._fallback_option = str(configured)
                self.coordinator.controls["heatpump_model"] = self._fallback_option
                self._apply_heatpump_profile_specs(self._fallback_option)
                return

        ctrl_key = self.entity_description.control_key
        storage = self.coordinator.storage
        non_persisted_selects = ("inverter_grid_mode", "battery_min_soc", "tariff_strategy", "heatpump_model")
        if self.entity_description.key not in non_persisted_selects and storage.has_persisted_control(ctrl_key):
            saved_opt = str(storage.get_persisted_control(ctrl_key) or "")
            if saved_opt in opts:
                self._fallback_option = saved_opt
            elif self._fallback_option not in opts and opts:
                self._fallback_option = opts[0]
        else:
            last_state = await self.async_get_last_state()
            if last_state is not None and last_state.state in opts:
                self._fallback_option = last_state.state
                if self.entity_description.key not in non_persisted_selects:
                    storage.set_persisted_control(ctrl_key, self._fallback_option)
                    self.coordinator._controls_migration_dirty = True
            elif (
                self.entity_description.key == "offpeak_charge_mode"
                and storage.has_persisted_control("gentle_offpeak_charging")
                and not bool(storage.get_persisted_control("gentle_offpeak_charging", True))
                and OFFPEAK_MODE_FULL in opts
            ):
                # Preserve legacy pre-select Gentle=OFF user preference seamlessly
                self._fallback_option = OFFPEAK_MODE_FULL
                storage.set_persisted_control(ctrl_key, OFFPEAK_MODE_FULL)
                self.coordinator._controls_migration_dirty = True
            elif self._fallback_option not in opts and opts:
                self._fallback_option = opts[0]

        self.coordinator.controls[ctrl_key] = (
            self._fallback_option
        )
        if self.entity_description.key == "offpeak_charge_mode":
            self.coordinator.controls["gentle_offpeak_charging"] = (
                self._fallback_option == OFFPEAK_MODE_GENTLE
            )
        if self.entity_description.key == "tariff_strategy":
            restored_pid = _LABEL_TO_PAIRING_ID.get(self._fallback_option)
            if restored_pid:
                self.coordinator.controls["active_tariff_pairing_override"] = restored_pid
        if self.entity_description.key == "heatpump_model":
            self._apply_heatpump_profile_specs(self._fallback_option)

    async def async_select_option(self, option: str) -> None:
        """Change the selected option and dispatch direct overrides when applicable."""
        self._fallback_option = option
        self.coordinator.controls[self.entity_description.control_key] = option

        if self.entity_description.key == "ess_mode":
            if option == "Stop":
                self.coordinator.controls["dispatcher_enable"] = False
                self.coordinator.storage.update_dispatch_state(
                    dispatcher_enable=False,
                    ess_mode="Stop",
                )
            else:
                self.coordinator.controls["dispatcher_enable"] = True
                self.coordinator._kill_switch_parked = False
                self.coordinator._manual_override_note = ""
                self.coordinator.storage.update_dispatch_state(
                    dispatcher_enable=True,
                    ess_mode=option,
                    kill_switch_parked=False,
                    manual_override_note="",
                )
            await self.coordinator.storage.async_save()

        if self.entity_description.key not in ("ess_mode", "inverter_grid_mode", "battery_min_soc", "tariff_strategy", "heatpump_model"):
            self.coordinator.storage.set_persisted_control(self.entity_description.control_key, option)
            if self.entity_description.key == "offpeak_charge_mode":
                self.coordinator.controls["gentle_offpeak_charging"] = (option == OFFPEAK_MODE_GENTLE)
                self.coordinator.storage.set_persisted_control("gentle_offpeak_charging", option == OFFPEAK_MODE_GENTLE)
            await self.coordinator.storage.async_save()

        self.async_write_ha_state()

        if self.entity_description.key == "offpeak_charge_mode":
            await self.coordinator.async_run_tariff_simulation()
            await self.coordinator.async_run_dispatcher()
            return

        if self.entity_description.key == "solar_forecast_estimate":
            if self.coordinator.heat_pump_enabled:
                await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
            await self.coordinator.async_run_dispatcher()
            if self.coordinator.ev_enabled:
                await self.coordinator.async_run_ev_controller()
            return

        if self.entity_description.key == "tariff_strategy":
            chosen_pid = _LABEL_TO_PAIRING_ID.get(option)
            if chosen_pid:
                self.coordinator.controls["active_tariff_pairing_override"] = chosen_pid
                self.coordinator._billing_rates_cache = None
                await self.coordinator.async_refresh_tariffs(force=False)
                await self.coordinator.async_update_billing(settle_previous_rates=True)
                await self.coordinator.async_calculate_overnight_target()
                await self.coordinator.async_run_tariff_simulation()
                await self.coordinator.async_run_dispatcher()
            return

        if self.entity_description.key == "heatpump_model":
            self._apply_heatpump_profile_specs(option)
            await self.coordinator.async_optimize_dhw()
            await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
            return

        if self.entity_description.key == "inverter_grid_mode":
            if not self.coordinator.supports_island_mode:
                return
            try:
                mode_int = int(option.split("-", 1)[0].strip())
            except (ValueError, IndexError):
                return
            from .engines.dispatcher import async_write_manual_grid_mode

            await async_write_manual_grid_mode(self.coordinator, mode_int)
            return

        if self.entity_description.key == "battery_min_soc":
            try:
                soc_pct = float(option.replace("%", "").strip())
            except ValueError:
                return
            from .engines.dispatcher import async_write_manual_min_soc

            await async_write_manual_min_soc(self.coordinator, soc_pct)
            return

        if self.entity_description.trigger_thermal:
            await self.coordinator.async_optimize_dhw()
            await self.coordinator.async_predict_heatpump_load()
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
            return

        if self.entity_description.key == "control_scope":
            await self.coordinator.async_calculate_overnight_target()
            await self.coordinator.async_run_tariff_simulation()
        if self.entity_description.trigger_dispatch:
            await self.coordinator.async_run_dispatcher()
        if self.entity_description.trigger_ev:
            await self.coordinator.async_run_ev_controller()
