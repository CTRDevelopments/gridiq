"""Config flow and Options flow for GridIQ Energy Controller."""

from __future__ import annotations

from typing import Any
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_ACTUAL_REBATE_TODAY,
    CONF_ACTUAL_SPEND_TODAY,
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_DHW_CYLINDER_TEMP,
    CONF_EBUSD_PREFIX,
    CONF_EDDI_POWER,
    CONF_ENABLE_HEAT_PUMP,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_EV_POWER,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_SLAVE_ID,
    CONF_HEAT_PUMP_POWER,
    CONF_HOME_POWER,
    CONF_INDOOR_TEMP,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_MODBUS_HUB,
    CONF_NET_COST_TODAY,
    CONF_OFFPEAK_SCHEDULE,
    CONF_OUTDOOR_TEMP,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_ROOM_TEMP_SENSORS,
    CONF_SOLCAST_POLL_INTERVAL,
    CONF_SOLCAST_TODAY,
    CONF_SOLCAST_TOMORROW,
    CONF_VEBUS_SLAVE_ID,
    CONF_WEATHER_ENTITY,
    DOMAIN,
    PHASE_SINGLE,
    PHASE_THREE,
    SOLCAST_POLL_2H_DAYLIGHT,
    SOLCAST_POLL_30M,
    SOLCAST_POLL_4H_DAYLIGHT,
    SOLCAST_POLL_DISABLED,
    SOLCAST_POLL_HOURLY_30,
    SOLCAST_POLL_HOURLY_DAYLIGHT,
)


def _entity_sel(
    domain: str | list[str],
    device_class: str | None = None,
    multiple: bool = False,
) -> selector.EntitySelector:
    cfg = selector.EntitySelectorConfig(domain=domain, multiple=multiple)
    if device_class:
        cfg = selector.EntitySelectorConfig(
            domain=domain, device_class=device_class, multiple=multiple
        )
    return selector.EntitySelector(cfg)


def _opt_suggested(defaults: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Return suggested_value dict for optional fields so empty fields can be cleared cleanly."""
    val = defaults.get(key)
    if val in (None, ""):
        return None
    return {"suggested_value": val}


def _core_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_BATTERY_SOC, default=defaults.get(CONF_BATTERY_SOC, vol.UNDEFINED)
            ): _entity_sel("sensor", "battery"),
            vol.Required(
                CONF_BATTERY_POWER, default=defaults.get(CONF_BATTERY_POWER, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Required(
                CONF_PV_POWER, default=defaults.get(CONF_PV_POWER, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Required(
                CONF_PV_DAILY, default=defaults.get(CONF_PV_DAILY, vol.UNDEFINED)
            ): _entity_sel("sensor", "energy"),
            vol.Required(
                CONF_GRID_POWER, default=defaults.get(CONF_GRID_POWER, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_GRID_IMPORT_DAILY,
                description=_opt_suggested(defaults, CONF_GRID_IMPORT_DAILY),
            ): _entity_sel("sensor", "energy"),
            vol.Optional(
                CONF_GRID_EXPORT_DAILY,
                description=_opt_suggested(defaults, CONF_GRID_EXPORT_DAILY),
            ): _entity_sel("sensor", "energy"),
            vol.Required(
                CONF_HOME_POWER, default=defaults.get(CONF_HOME_POWER, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Required(
                CONF_PHASE_MODE, default=defaults.get(CONF_PHASE_MODE, PHASE_SINGLE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": PHASE_SINGLE, "label": "Single-Phase Supply"},
                        {"value": PHASE_THREE, "label": "Three-Phase Supply (L1 / L2 / L3)"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_ENABLE_HEAT_PUMP, default=defaults.get(CONF_ENABLE_HEAT_PUMP, False)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_ENABLE_OFF_GRID_IDLE, default=defaults.get(CONF_ENABLE_OFF_GRID_IDLE, False)
            ): selector.BooleanSelector(),
        }
    )


def _three_phase_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_PHASE_L1, default=defaults.get(CONF_PHASE_L1, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Required(
                CONF_PHASE_L2, default=defaults.get(CONF_PHASE_L2, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
            vol.Required(
                CONF_PHASE_L3, default=defaults.get(CONF_PHASE_L3, vol.UNDEFINED)
            ): _entity_sel("sensor", "power"),
        }
    )


def _tariffs_schema(defaults: dict[str, Any]) -> vol.Schema:
    schema: dict[Any, Any] = {
        vol.Optional(
            CONF_SOLCAST_TODAY,
            description=_opt_suggested(defaults, CONF_SOLCAST_TODAY),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_SOLCAST_TOMORROW,
            description=_opt_suggested(defaults, CONF_SOLCAST_TOMORROW),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_SOLCAST_POLL_INTERVAL,
            default=defaults.get(CONF_SOLCAST_POLL_INTERVAL, SOLCAST_POLL_DISABLED),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    {
                        "value": SOLCAST_POLL_DISABLED,
                        "label": "Disabled (Use Solcast Auto-Update)",
                    },
                    {
                        "value": SOLCAST_POLL_30M,
                        "label": "Every 30 Minutes (:00 / :30 — 48 calls/day)",
                    },
                    {
                        "value": SOLCAST_POLL_HOURLY_30,
                        "label": "Hourly at :30 (24 calls/day)",
                    },
                    {
                        "value": SOLCAST_POLL_HOURLY_DAYLIGHT,
                        "label": "Hourly at :30 (Daylight Only)",
                    },
                    {
                        "value": SOLCAST_POLL_2H_DAYLIGHT,
                        "label": "Every 2 Hours at :30 (Daylight Only — Free Tier Friendly)",
                    },
                    {
                        "value": SOLCAST_POLL_4H_DAYLIGHT,
                        "label": "Every 4 Hours at :30 (Daylight Only)",
                    },
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            CONF_AGILE_IMPORT_RATES,
            description=_opt_suggested(defaults, CONF_AGILE_IMPORT_RATES),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_AGILE_EXPORT_RATES,
            description=_opt_suggested(defaults, CONF_AGILE_EXPORT_RATES),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_OFFPEAK_SCHEDULE,
            description=_opt_suggested(defaults, CONF_OFFPEAK_SCHEDULE),
        ): _entity_sel(["schedule", "binary_sensor"]),
        vol.Optional(
            CONF_INTELLIGENT_DISPATCHING,
            description=_opt_suggested(defaults, CONF_INTELLIGENT_DISPATCHING),
        ): _entity_sel("binary_sensor"),
        vol.Optional(
            CONF_FREE_ENERGY_CALENDAR,
            description=_opt_suggested(defaults, CONF_FREE_ENERGY_CALENDAR),
        ): _entity_sel("calendar"),
        vol.Optional(
            CONF_ACTUAL_SPEND_TODAY,
            description=_opt_suggested(defaults, CONF_ACTUAL_SPEND_TODAY),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_ACTUAL_REBATE_TODAY,
            description=_opt_suggested(defaults, CONF_ACTUAL_REBATE_TODAY),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_NET_COST_TODAY,
            description=_opt_suggested(defaults, CONF_NET_COST_TODAY),
        ): _entity_sel("sensor"),
        vol.Optional(
            CONF_EV_POWER,
            description=_opt_suggested(defaults, CONF_EV_POWER),
        ): _entity_sel("sensor", "power"),
        vol.Optional(
            CONF_EDDI_POWER,
            description=_opt_suggested(defaults, CONF_EDDI_POWER),
        ): _entity_sel("sensor", "power"),
        vol.Required(
            CONF_MODBUS_HUB, default=defaults.get(CONF_MODBUS_HUB, "victron")
        ): selector.TextSelector(),
        vol.Required(
            CONF_GX_SLAVE_ID, default=defaults.get(CONF_GX_SLAVE_ID, 100)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Required(
            CONF_VEBUS_SLAVE_ID, default=defaults.get(CONF_VEBUS_SLAVE_ID, 227)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=255, step=1, mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Optional(
            CONF_GRID_SWITCH_POSITION,
            description=_opt_suggested(defaults, CONF_GRID_SWITCH_POSITION),
        ): _entity_sel("sensor"),
    }
    return vol.Schema(schema)


def _thermal_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_WEATHER_ENTITY, default=defaults.get(CONF_WEATHER_ENTITY, vol.UNDEFINED)
            ): _entity_sel("weather"),
            vol.Required(
                CONF_INDOOR_TEMP, default=defaults.get(CONF_INDOOR_TEMP, vol.UNDEFINED)
            ): _entity_sel("sensor", "temperature"),
            vol.Required(
                CONF_OUTDOOR_TEMP, default=defaults.get(CONF_OUTDOOR_TEMP, vol.UNDEFINED)
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_HEAT_PUMP_POWER,
                description=_opt_suggested(defaults, CONF_HEAT_PUMP_POWER),
            ): _entity_sel("sensor", "power"),
            vol.Optional(
                CONF_DHW_CYLINDER_TEMP,
                description=_opt_suggested(defaults, CONF_DHW_CYLINDER_TEMP),
            ): _entity_sel("sensor", "temperature"),
            vol.Optional(
                CONF_EBUSD_PREFIX, default=defaults.get(CONF_EBUSD_PREFIX, "ebusd")
            ): selector.TextSelector(),
            vol.Optional(
                CONF_ROOM_TEMP_SENSORS, default=defaults.get(CONF_ROOM_TEMP_SENSORS, [])
            ): _entity_sel("sensor", "temperature", multiple=True),
        }
    )


class GridIQConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the multi-step setup wizard for GridIQ."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 1: Core energy telemetry & supply topology."""
        if user_input is not None:
            self._data.update(user_input)
            if self._data.get(CONF_PHASE_MODE) == PHASE_THREE:
                return await self.async_step_three_phase()
            return await self.async_step_tariffs()

        return self.async_show_form(
            step_id="user",
            data_schema=_core_schema(self._data),
        )

    async def async_step_three_phase(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 2 (Conditional): Three-phase individual L1/L2/L3 load sensors."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_tariffs()

        return self.async_show_form(
            step_id="three_phase",
            data_schema=_three_phase_schema(self._data),
        )

    async def async_step_tariffs(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 3: Tariffs, solar forecasts, and inverter Modbus configuration."""
        if user_input is not None:
            self._data.update(user_input)
            if self._data.get(CONF_ENABLE_HEAT_PUMP):
                return await self.async_step_thermal()
            return self._create_gridiq_entry()

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(self._data),
        )

    async def async_step_thermal(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 4 (Conditional): Heat pump thermal modeling & weather forecast."""
        if user_input is not None:
            self._data.update(user_input)
            return self._create_gridiq_entry()

        return self.async_show_form(
            step_id="thermal",
            data_schema=_thermal_schema(self._data),
        )

    def _create_gridiq_entry(self) -> FlowResult:
        return self.async_create_entry(title="GridIQ Energy Controller", data=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> GridIQOptionsFlowHandler:
        return GridIQOptionsFlowHandler()


class GridIQOptionsFlowHandler(config_entries.OptionsFlow):
    """Allow users to reconfigure GridIQ entity mappings after initial setup."""

    def __init__(self) -> None:
        self._updated: dict[str, Any] = {}

    def _current_config(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    def _store_step(self, user_input: dict[str, Any], optional_keys: tuple[str, ...]) -> None:
        """Merge submitted values and explicitly clear removed optional entities."""
        self._updated.update(user_input)
        for key in optional_keys:
            if key not in user_input:
                self._updated[key] = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = self._current_config()
        if user_input is not None:
            self._store_step(
                user_input,
                (CONF_GRID_IMPORT_DAILY, CONF_GRID_EXPORT_DAILY),
            )
            if self._updated.get(CONF_PHASE_MODE) == PHASE_THREE:
                return await self.async_step_three_phase()
            return await self.async_step_tariffs()

        return self.async_show_form(
            step_id="init",
            data_schema=_core_schema(current),
        )

    async def async_step_three_phase(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = {**self._current_config(), **self._updated}
        if user_input is not None:
            self._updated.update(user_input)
            return await self.async_step_tariffs()

        return self.async_show_form(
            step_id="three_phase",
            data_schema=_three_phase_schema(current),
        )

    async def async_step_tariffs(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = {**self._current_config(), **self._updated}
        if user_input is not None:
            self._store_step(
                user_input,
                (
                    CONF_SOLCAST_TODAY,
                    CONF_SOLCAST_TOMORROW,
                    CONF_AGILE_IMPORT_RATES,
                    CONF_AGILE_EXPORT_RATES,
                    CONF_OFFPEAK_SCHEDULE,
                    CONF_INTELLIGENT_DISPATCHING,
                    CONF_FREE_ENERGY_CALENDAR,
                    CONF_ACTUAL_SPEND_TODAY,
                    CONF_ACTUAL_REBATE_TODAY,
                    CONF_NET_COST_TODAY,
                    CONF_EV_POWER,
                    CONF_EDDI_POWER,
                    CONF_GRID_SWITCH_POSITION,
                ),
            )
            if self._updated.get(CONF_ENABLE_HEAT_PUMP):
                return await self.async_step_thermal()
            return self.async_create_entry(title="", data=self._updated)

        return self.async_show_form(
            step_id="tariffs",
            data_schema=_tariffs_schema(current),
        )

    async def async_step_thermal(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = {**self._current_config(), **self._updated}
        if user_input is not None:
            self._store_step(
                user_input,
                (CONF_HEAT_PUMP_POWER, CONF_DHW_CYLINDER_TEMP, CONF_EBUSD_PREFIX),
            )
            return self.async_create_entry(title="", data=self._updated)

        return self.async_show_form(
            step_id="thermal",
            data_schema=_thermal_schema(current),
        )
