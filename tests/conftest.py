"""Pytest fixtures and lightweight Home Assistant test harness for GridIQ."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import sys
import types
from typing import Any

try:
    import pytest
except ImportError:  # pragma: no cover
    pytest = types.SimpleNamespace(
        fixture=lambda fn: fn,
        mark=types.SimpleNamespace(asyncio=lambda fn: fn),
    )


def _install_ha_stubs_if_needed() -> None:
    """Install minimal Home Assistant and dependency stubs when running outside HA core."""
    import enum as _enum

    if not hasattr(_enum, "StrEnum"):
        class StrEnum(str, _enum.Enum):
            """Backport of Python 3.11+ StrEnum for older local test runners."""

            def __str__(self) -> str:
                return str(self.value)

        _enum.StrEnum = StrEnum  # type: ignore[attr-defined]

    if "voluptuous" not in sys.modules:
        vol_mod = types.ModuleType("voluptuous")

        class Invalid(Exception):
            pass

        class _Marker:
            def __init__(
                self, key: Any, default: Any = None, description: Any = None
            ) -> None:
                self.schema = key
                self.default = default
                self.description = description

            def __hash__(self) -> int:
                return hash(self.schema)

            def __eq__(self, other: Any) -> bool:
                return getattr(other, "schema", other) == self.schema

        class Schema:
            def __init__(self, schema: Any, extra: Any = None) -> None:
                self.schema = schema

            def __call__(self, data: Any) -> Any:
                return data

        vol_mod.Invalid = Invalid
        vol_mod.Marker = _Marker
        vol_mod.Schema = Schema
        vol_mod.Optional = _Marker
        vol_mod.Required = _Marker
        vol_mod.All = lambda *a, **kw: (lambda v: v)
        vol_mod.Any = lambda *a, **kw: (lambda v: v)
        vol_mod.Coerce = lambda t: t
        vol_mod.Range = lambda **kw: (lambda v: v)
        vol_mod.Length = lambda **kw: (lambda v: v)
        vol_mod.Match = lambda *a, **kw: (lambda v: v)
        vol_mod.In = lambda container, msg=None: (lambda v: v)
        vol_mod.UNDEFINED = object()
        vol_mod.PREVENT_EXTRA = "prevent"
        sys.modules["voluptuous"] = vol_mod

    if "aiohttp" not in sys.modules:
        aio_pkg = types.ModuleType("aiohttp")
        aio_pkg.ClientTimeout = lambda **kw: None
        aio_pkg.ClientSession = type("ClientSession", (), {})
        aio_pkg.ClientError = Exception
        sys.modules["aiohttp"] = aio_pkg

    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    # homeassistant.const
    const_mod = types.ModuleType("homeassistant.const")
    const_mod.STATE_ON = "on"
    const_mod.STATE_OFF = "off"
    const_mod.PERCENTAGE = "%"

    class _Platform:
        SENSOR = "sensor"
        SWITCH = "switch"
        NUMBER = "number"
        SELECT = "select"
        BUTTON = "button"
        BINARY_SENSOR = "binary_sensor"

    class _UnitOfPower:
        WATT = "W"
        KILO_WATT = "kW"

    class _UnitOfEnergy:
        WATT_HOUR = "Wh"
        KILO_WATT_HOUR = "kWh"

    class _UnitOfTemperature:
        CELSIUS = "°C"

    class _UnitOfElectricCurrent:
        AMPERE = "A"

    class _UnitOfTime:
        HOURS = "h"

    const_mod.Platform = _Platform
    const_mod.UnitOfPower = _UnitOfPower
    const_mod.UnitOfEnergy = _UnitOfEnergy
    const_mod.UnitOfTemperature = _UnitOfTemperature
    const_mod.UnitOfElectricCurrent = _UnitOfElectricCurrent
    const_mod.UnitOfTime = _UnitOfTime
    sys.modules["homeassistant.const"] = const_mod

    # homeassistant.util.dt
    util_mod = types.ModuleType("homeassistant.util")
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.now = lambda: datetime.datetime(2026, 12, 14, 14, 0, 0)
    dt_mod.utcnow = lambda: datetime.datetime(
        2026, 12, 14, 14, 0, 0, tzinfo=datetime.timezone.utc
    )
    dt_mod.as_local = lambda d: d.replace(tzinfo=None) if getattr(d, "tzinfo", None) else d
    dt_mod.as_utc = lambda d: d.replace(tzinfo=datetime.timezone.utc)
    dt_mod.start_of_local_day = lambda d=None: (d or dt_mod.now()).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    def _parse_dt(val: str) -> datetime.datetime | None:
        try:
            return datetime.datetime.fromisoformat(val.replace("Z", "+00:00"))
        except ValueError:
            return None

    dt_mod.parse_datetime = _parse_dt
    util_mod.dt = dt_mod
    sys.modules["homeassistant.util"] = util_mod
    sys.modules["homeassistant.util.dt"] = dt_mod

    # homeassistant.core
    core_mod = types.ModuleType("homeassistant.core")

    @dataclass
    class State:
        entity_id: str
        state: str
        attributes: dict[str, Any] = field(default_factory=dict)
        last_changed: datetime.datetime = field(
            default_factory=lambda: datetime.datetime(2026, 12, 14, 13, 0, 0)
        )
        last_updated: datetime.datetime = field(
            default_factory=lambda: datetime.datetime(2026, 12, 14, 13, 0, 0)
        )
        context: Any = None

        @property
        def name(self) -> str:
            return str(self.attributes.get("friendly_name") or self.entity_id)

    class Context:
        def __init__(
            self,
            user_id: str | None = None,
            parent_id: str | None = None,
            context_id: str = "ctx_1",
        ) -> None:
            self.id = context_id
            self.user_id = user_id
            self.parent_id = parent_id

    class Event:
        def __init__(self, data: dict[str, Any], context: Context | None = None) -> None:
            self.data = data
            self.context = context

    class HomeAssistant:
        pass

    class ServiceCall:
        def __init__(self, data: dict[str, Any]) -> None:
            self.data = data

    core_mod.State = State
    core_mod.Context = Context
    core_mod.Event = Event
    core_mod.HomeAssistant = HomeAssistant
    class SupportsResponse:
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    core_mod.ServiceCall = ServiceCall
    core_mod.SupportsResponse = SupportsResponse
    def _callback(fn: Any) -> Any:
        setattr(fn, "_hass_callback", True)
        return fn

    core_mod.callback = _callback
    sys.modules["homeassistant.core"] = core_mod

    # homeassistant.exceptions
    exc_mod = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    exc_mod.HomeAssistantError = HomeAssistantError
    sys.modules["homeassistant.exceptions"] = exc_mod

    # homeassistant.config_entries & data_entry_flow
    ce_mod = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        def __init__(
            self,
            entry_id: str = "test_entry",
            data: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
            version: int = 2,
        ) -> None:
            self.entry_id = entry_id
            self.data = dict(data or {})
            self.options = dict(options or {})
            self.version = version

        def async_on_unload(self, cb: Any) -> None:
            pass

        def add_update_listener(self, cb: Any) -> Any:
            return cb

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

    class OptionsFlow:
        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders or {},
            }

        def async_show_menu(
            self,
            *,
            step_id: str,
            menu_options: list[str] | dict[str, str],
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "menu",
                "step_id": step_id,
                "menu_options": menu_options,
                "description_placeholders": description_placeholders or {},
            }

    ce_mod.ConfigEntry = ConfigEntry
    ce_mod.ConfigFlow = ConfigFlow
    ce_mod.OptionsFlow = OptionsFlow
    sys.modules["homeassistant.config_entries"] = ce_mod

    def_mod = types.ModuleType("homeassistant.data_entry_flow")
    def_mod.FlowResult = dict
    sys.modules["homeassistant.data_entry_flow"] = def_mod

    # homeassistant.components.*
    comp_mod = types.ModuleType("homeassistant.components")
    ws_mod = types.ModuleType("homeassistant.components.websocket_api")
    ws_mod.websocket_command = lambda schema: (lambda fn: fn)
    ws_mod.async_response = lambda fn: fn
    ws_mod.ActiveConnection = type("ActiveConnection", (), {})
    ws_mod.async_register_command = lambda *a, **kw: None
    fe_mod = types.ModuleType("homeassistant.components.frontend")
    fe_mod.add_extra_js_url = lambda *a, **kw: None
    http_mod = types.ModuleType("homeassistant.components.http")
    http_mod.StaticPathConfig = lambda *a, **kw: None
    comp_mod.__path__ = []  # mark as package

    @dataclass(frozen=True, kw_only=True)
    class _BaseEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None
        entity_category: Any = None
        device_class: Any = None
        native_unit_of_measurement: str | None = None
        native_min_value: float | None = None
        native_max_value: float | None = None
        native_step: float | None = None
        mode: Any = None
        options: list[str] | None = None

    class _BaseEntity:
        _attr_native_value: float | None = None
        _attr_is_on: bool | None = None

        @property
        def native_min_value(self) -> float | None:
            return getattr(self.entity_description, "native_min_value", None)

        @property
        def native_max_value(self) -> float | None:
            return getattr(self.entity_description, "native_max_value", None)

        @property
        def native_value(self) -> float | None:
            return self._attr_native_value

        @property
        def is_on(self) -> bool | None:
            return self._attr_is_on

        async def async_added_to_hass(self) -> None:
            return None

        def async_write_ha_state(self) -> None:
            return None

    class RestoreEntity:
        async def async_get_last_state(self) -> Any:
            return None

    num_mod = types.ModuleType("homeassistant.components.number")
    num_mod.NumberEntity = _BaseEntity
    num_mod.NumberEntityDescription = _BaseEntityDescription
    num_mod.NumberMode = types.SimpleNamespace(AUTO="auto", BOX="box", SLIDER="slider")

    sw_mod = types.ModuleType("homeassistant.components.switch")
    sw_mod.SwitchEntity = _BaseEntity
    sw_mod.SwitchEntityDescription = _BaseEntityDescription

    btn_mod = types.ModuleType("homeassistant.components.button")
    btn_mod.ButtonEntity = _BaseEntity
    btn_mod.ButtonEntityDescription = _BaseEntityDescription

    sel_mod = types.ModuleType("homeassistant.components.select")
    sel_mod.SelectEntity = _BaseEntity
    sel_mod.SelectEntityDescription = _BaseEntityDescription

    bs_mod = types.ModuleType("homeassistant.components.binary_sensor")
    bs_mod.BinarySensorEntity = _BaseEntity
    bs_mod.BinarySensorEntityDescription = _BaseEntityDescription
    bs_mod.BinarySensorDeviceClass = types.SimpleNamespace(
        BATTERY_CHARGING="battery_charging", PLUG="plug", POWER="power", RUNNING="running"
    )

    @dataclass(frozen=True, kw_only=True)
    class _SensorEntityDescription(_BaseEntityDescription):
        device_class: Any = None
        native_unit_of_measurement: Any = None
        state_class: Any = None
        suggested_display_precision: int | None = None

    sens_mod = types.ModuleType("homeassistant.components.sensor")

    class _SensorDeviceClass:
        POWER = "power"
        ENERGY = "energy"
        ENERGY_STORAGE = "energy_storage"
        MONETARY = "monetary"
        DURATION = "duration"
        TEMPERATURE = "temperature"

    class _SensorStateClass:
        MEASUREMENT = "measurement"
        TOTAL = "total"
        TOTAL_INCREASING = "total_increasing"

    sens_mod.SensorDeviceClass = _SensorDeviceClass
    sens_mod.SensorStateClass = _SensorStateClass
    sens_mod.SensorEntity = _BaseEntity
    sens_mod.SensorEntityDescription = _SensorEntityDescription

    rs_mod = types.ModuleType("homeassistant.helpers.restore_state")
    rs_mod.RestoreEntity = RestoreEntity

    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = Any

    sys.modules["homeassistant.components"] = comp_mod
    sys.modules["homeassistant.components.websocket_api"] = ws_mod
    sys.modules["homeassistant.components.frontend"] = fe_mod
    sys.modules["homeassistant.components.http"] = http_mod
    sys.modules["homeassistant.components.number"] = num_mod
    sys.modules["homeassistant.components.switch"] = sw_mod
    sys.modules["homeassistant.components.button"] = btn_mod
    sys.modules["homeassistant.components.select"] = sel_mod
    sys.modules["homeassistant.components.binary_sensor"] = bs_mod
    diag_mod = types.ModuleType("homeassistant.components.diagnostics")
    diag_mod.REDACTED = "**REDACTED**"

    def _async_redact_data(data: Any, to_redact: Any) -> Any:
        keys = set(to_redact)
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if k in keys else _async_redact_data(v, keys))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [_async_redact_data(v, keys) for v in data]
        return data

    diag_mod.async_redact_data = _async_redact_data

    sys.modules["homeassistant.components.sensor"] = sens_mod
    sys.modules["homeassistant.components.diagnostics"] = diag_mod
    sys.modules["homeassistant.helpers.restore_state"] = rs_mod
    sys.modules["homeassistant.helpers.entity_platform"] = ep_mod

    # homeassistant.helpers.*
    helpers_mod = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers_mod

    storage_mod = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        def __init__(self, hass: Any, version: int, key: str) -> None:
            self._data: dict[str, Any] | None = None

        async def async_load(self) -> dict[str, Any] | None:
            return self._data

        async def async_save(self, data: dict[str, Any]) -> None:
            self._data = data

    storage_mod.Store = Store
    sys.modules["homeassistant.helpers.storage"] = storage_mod

    er_mod = types.ModuleType("homeassistant.helpers.entity_registry")

    @dataclass
    class RegistryEntry:
        entity_id: str
        platform: str = ""
        unique_id: str = ""
        disabled: bool = False
        device_id: str | None = None
        domain: str = ""
        device_class: str | None = None
        original_device_class: str | None = None
        unit_of_measurement: str | None = None
        name: str | None = None
        original_name: str | None = None
        config_entry_id: str | None = None

        def __post_init__(self) -> None:
            if not self.domain and "." in self.entity_id:
                self.domain = self.entity_id.split(".", 1)[0]

    class EntityRegistry:
        def __init__(self) -> None:
            self.entities: dict[str, RegistryEntry] = {}

        def async_get(self, entity_id: str) -> RegistryEntry | None:
            return self.entities.get(entity_id)

        def async_get_entity_id(
            self, domain: str, platform: str, unique_id: str
        ) -> str | None:
            for eid, item in self.entities.items():
                if item.domain == domain and item.platform == platform and item.unique_id == unique_id:
                    return eid
            return None

        def async_update_entity(self, entity_id: str, **kwargs: Any) -> RegistryEntry | None:
            item = self.entities.get(entity_id)
            if item is None:
                return None
            if "new_unique_id" in kwargs and kwargs["new_unique_id"] is not None:
                item.unique_id = str(kwargs["new_unique_id"])
            return item

        def async_remove(self, entity_id: str) -> None:
            self.entities.pop(entity_id, None)

    _DEFAULT_ER = EntityRegistry()
    er_mod.EntityRegistry = EntityRegistry
    er_mod.RegistryEntry = RegistryEntry
    er_mod.async_get = lambda hass: getattr(hass, "_entity_registry", _DEFAULT_ER)
    er_mod.async_entries_for_config_entry = lambda reg, eid: [
        e for e in reg.entities.values() if e.config_entry_id == eid
    ]
    sys.modules["homeassistant.helpers.entity_registry"] = er_mod

    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceInfo(dict):
        pass

    class DeviceRegistry:
        def async_get(self, device_id: str) -> Any:
            return None

    dr_mod.DeviceInfo = DeviceInfo
    dr_mod.async_get = lambda hass: DeviceRegistry()
    sys.modules["homeassistant.helpers.device_registry"] = dr_mod

    llm_mod = types.ModuleType("homeassistant.helpers.llm")

    @dataclass
    class LLMContext:
        platform: str = "conversation"
        context: Any = None
        language: str = "en"
        assistant: str = "conversation"
        device_id: str | None = None

    @dataclass
    class ToolInput:
        tool_name: str
        tool_args: dict[str, Any] = field(default_factory=dict)
        id: str = "call_1"
        external: bool = False

    @dataclass
    class ToolResult:
        data: dict[str, Any] = field(default_factory=dict)
        error: bool = False

    @dataclass
    class ToolAnnotations:
        read_only: bool = False
        destructive: bool = True
        idempotent: bool = False
        open_world: bool = True

    class Tool:
        name: str = ""
        title: str | None = None
        description: str = ""
        integration: str = ""
        annotations: Any = None
        parameters: Any = None

        async def async_call(self, hass: Any, tool_input: Any, llm_context: Any) -> Any:
            raise NotImplementedError

    @dataclass
    class APIInstance:
        api: Any
        api_prompt: str
        llm_context: Any
        tools: list[Any]

    class API:
        def __init__(self, hass: Any, id: str, name: str) -> None:
            self.hass = hass
            self.id = id
            self.name = name

        async def async_get_api_instance(self, llm_context: Any) -> APIInstance:
            raise NotImplementedError

    def _async_register_api(hass: Any, api: API) -> Any:
        reg = getattr(hass, "_llm_apis", None)
        if reg is None:
            reg = {}
            hass._llm_apis = reg
        reg[api.id] = api

        def _unregister() -> None:
            reg.pop(api.id, None)

        return _unregister

    llm_mod.LLMContext = LLMContext
    llm_mod.ToolInput = ToolInput
    llm_mod.ToolResult = ToolResult
    llm_mod.ToolAnnotations = ToolAnnotations
    llm_mod.Tool = Tool
    llm_mod.APIInstance = APIInstance
    llm_mod.API = API
    llm_mod.async_register_api = _async_register_api
    sys.modules["homeassistant.helpers.llm"] = llm_mod

    event_mod = types.ModuleType("homeassistant.helpers.event")
    event_mod.async_call_later = lambda hass, delay, cb: (lambda: None)
    event_mod.async_track_state_change_event = lambda hass, eids, cb: (lambda: None)
    event_mod.async_track_time_change = lambda hass, cb, **kw: (lambda: None)
    event_mod.async_track_time_interval = lambda hass, cb, interval: (lambda: None)
    sys.modules["homeassistant.helpers.event"] = event_mod

    duc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item: Any) -> Any:
            return cls

        def __init__(
            self, hass: Any, logger: Any, name: str = "", update_interval: Any = None
        ) -> None:
            self.hass = hass
            self.data: dict[str, Any] = {}

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data

    duc_mod.DataUpdateCoordinator = DataUpdateCoordinator
    class CoordinatorEntity:
        def __class_getitem__(cls, item: Any) -> Any:
            return cls

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

        async def async_added_to_hass(self) -> None:
            return None

    duc_mod.CoordinatorEntity = CoordinatorEntity
    sys.modules["homeassistant.helpers.update_coordinator"] = duc_mod

    sel_mod = types.ModuleType("homeassistant.helpers.selector")
    for cls_name in (
        "EntitySelector",
        "EntitySelectorConfig",
        "SelectSelector",
        "SelectSelectorConfig",
        "SelectSelectorMode",
        "BooleanSelector",
        "TextSelector",
        "TextSelectorConfig",
        "TextSelectorType",
        "NumberSelector",
        "NumberSelectorConfig",
        "NumberSelectorMode",
        "TimeSelector",
    ):
        setattr(
            sel_mod,
            cls_name,
            type(
                cls_name,
                (),
                {
                    "__init__": lambda self, *a, **kw: None,
                    "DROPDOWN": "dropdown",
                    "LIST": "list",
                    "BOX": "box",
                },
            ),
        )
    sel_mod.TextSelectorType.PASSWORD = "password"
    sel_mod.TextSelectorType.TEXT = "text"
    sys.modules["homeassistant.helpers.selector"] = sel_mod

    aio_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_mod.async_get_clientsession = lambda hass: None
    sys.modules["homeassistant.helpers.aiohttp_client"] = aio_mod

    cv_mod = types.ModuleType("homeassistant.helpers.config_validation")
    cv_mod.string = str
    cv_mod.boolean = bool
    sys.modules["homeassistant.helpers.config_validation"] = cv_mod

    svc_mod = types.ModuleType("homeassistant.helpers.service")
    svc_mod.async_register_admin_service = lambda *a, **kw: None
    sys.modules["homeassistant.helpers.service"] = svc_mod

    ir_mod = types.ModuleType("homeassistant.helpers.issue_registry")

    class IssueSeverity:
        WARNING = "warning"
        ERROR = "error"
        CRITICAL = "critical"

    def _async_create_issue(
        hass: Any,
        domain: str,
        issue_id: str,
        *,
        is_fixable: bool = False,
        is_persistent: bool = False,
        severity: str = "warning",
        translation_key: str = "",
        translation_placeholders: dict[str, str] | None = None,
        **_kwargs: Any,
    ) -> None:
        reg = getattr(hass, "_repair_issues", None)
        if reg is None:
            reg = {}
            hass._repair_issues = reg
        reg[(domain, issue_id)] = {
            "domain": domain,
            "issue_id": issue_id,
            "is_fixable": is_fixable,
            "is_persistent": is_persistent,
            "severity": severity,
            "translation_key": translation_key,
            "translation_placeholders": dict(translation_placeholders or {}),
        }

    def _async_delete_issue(hass: Any, domain: str, issue_id: str) -> None:
        reg = getattr(hass, "_repair_issues", None)
        if isinstance(reg, dict):
            reg.pop((domain, issue_id), None)

    ir_mod.IssueSeverity = IssueSeverity
    ir_mod.async_create_issue = _async_create_issue
    ir_mod.async_delete_issue = _async_delete_issue
    sys.modules["homeassistant.helpers.issue_registry"] = ir_mod
    helpers_mod.issue_registry = ir_mod


_install_ha_stubs_if_needed()


class FakeStates:
    """In-memory Home Assistant state machine for deterministic tests."""

    def __init__(self) -> None:
        from homeassistant.core import State

        self._State = State
        self._states: dict[str, State] = {}

    def set(
        self,
        entity_id: str,
        state: Any,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        self._states[entity_id] = self._State(
            entity_id=entity_id,
            state=str(state),
            attributes=dict(attributes or {}),
        )

    def get(self, entity_id: str | None) -> Any:
        if not entity_id:
            return None
        return self._states.get(entity_id)

    def async_all(self, domain: str | None = None) -> list[Any]:
        if domain is None:
            return list(self._states.values())
        prefix = f"{domain}."
        return [st for eid, st in self._states.items() if eid.startswith(prefix)]

    def async_entity_ids(self, domain: str | None = None) -> list[str]:
        return [st.entity_id for st in self.async_all(domain)]


class FakeServices:
    """In-memory Home Assistant service registry recording every service call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._available: set[tuple[str, str]] = {
            ("number", "set_value"),
            ("input_number", "set_value"),
            ("select", "select_option"),
            ("input_select", "select_option"),
            ("switch", "turn_on"),
            ("switch", "turn_off"),
            ("button", "press"),
            ("climate", "set_temperature"),
            ("climate", "set_hvac_mode"),
            ("water_heater", "set_temperature"),
            ("water_heater", "set_operation_mode"),
            ("modbus", "write_register"),
            ("mqtt", "publish"),
            ("persistent_notification", "create"),
            ("notify", "send_message"),
        }
        self.on_call: Any = None
        self._handlers: dict[tuple[str, str], Any] = {}

    def async_register(
        self,
        domain: str,
        service: str,
        handler: Any,
        schema: Any = None,
        supports_response: Any = None,
    ) -> None:
        self._available.add((domain, service))
        self._handlers[(domain, service)] = (handler, supports_response is not None)

    def set_available(self, domain: str, service: str, available: bool) -> None:
        if available:
            self._available.add((domain, service))
        else:
            self._available.discard((domain, service))

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self._available

    def async_services(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for dom, svc in sorted(self._available):
            out.setdefault(dom, {})[svc] = True
        return out

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        return_response: bool = False,
        target: dict[str, Any] | None = None,
    ) -> Any:
        import inspect
        payload = dict(service_data or {})
        if target and "entity_id" in target and "entity_id" not in payload:
            payload["entity_id"] = target["entity_id"]
        self.calls.append((domain, service, payload))
        entry = self._handlers.get((domain, service))
        if entry is not None:
            if isinstance(entry, tuple):
                handler, wrap_call = entry
            else:
                handler, wrap_call = entry, False
            if callable(handler):
                arg = payload
                if wrap_call:
                    from homeassistant.core import ServiceCall

                    arg = ServiceCall(payload)
                res = handler(arg)
                if inspect.isawaitable(res):
                    return await res
                return res
        if callable(self.on_call):
            return self.on_call(domain, service, payload)
        return None


class FakeConfigEntries:
    """Minimal config_entries stub for adapter platform availability checks & migrations."""

    def async_entries(self, domain: str | None = None) -> list[Any]:
        return []

    def async_update_entry(
        self,
        entry: Any,
        *,
        data: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
        version: int | None = None,
    ) -> bool:
        if data is not None:
            entry.data = dict(data)
        if options is not None:
            entry.options = dict(options)
        if version is not None:
            entry.version = int(version)
        return True


class FakeHass:
    """Minimal HomeAssistant stand-in for fast unit & integration tests."""

    def __init__(self) -> None:
        from homeassistant.helpers.entity_registry import EntityRegistry

        self.states = FakeStates()
        self.services = FakeServices()
        self.config_entries = FakeConfigEntries()
        self.data: dict[str, Any] = {}
        self._entity_registry = EntityRegistry()
        self._tasks: list[Any] = []

    def async_create_task(self, coro: Any) -> Any:
        self._tasks.append(coro)
        return coro

    async def async_add_executor_job(self, func: Any, *args: Any) -> Any:
        return func(*args)


@pytest.fixture
def fake_hass() -> FakeHass:
    """Return a clean FakeHass instance."""
    return FakeHass()
