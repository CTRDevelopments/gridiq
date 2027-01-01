"""Warn-only adapter conflict, external-change attribution & write-verification monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import datetime
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, Event, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EV_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODE_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_FOX_MAX_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SOC_ENTITY,
    CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY,
    CONF_GIV_ECO_SWITCH_ENTITY,
    CONF_GIV_PAUSE_MODE_ENTITY,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_ECO_SOC_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_HEATING_CURVE_ENTITY,
    CONF_HP_WATER_HEATER_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SOLAX_BATTERY_HEATING_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_WORK_MODE_ENTITY,
    DOMAIN,
    EV_CONTROL_SUPPLIER_SMART,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_DEFAULT_GRACE_SEC = 20.0
_REVERT_WINDOW_SEC = 65.0
_OWN_CONTEXT_TTL_SEC = 90.0
_UNAVAILABLE_STATES = frozenset({"unknown", "unavailable", "", "none"})

_GRID_MODE_CANONICAL: dict[str, str] = {
    "1": "charger_only",
    "1 - charger only": "charger_only",
    "charger only": "charger_only",
    "charger_only": "charger_only",
    "2": "inverter_only",
    "2 - inverter only": "inverter_only",
    "inverter only": "inverter_only",
    "inverter_only": "inverter_only",
    "off-grid": "inverter_only",
    "off_grid": "inverter_only",
    "3": "on",
    "3 - on": "on",
    "on": "on",
    "on-grid": "on",
    "on_grid": "on",
    "4": "off",
    "4 - off": "off",
    "off": "off",
}

_BOOL_TRUE = frozenset({"on", "true", "1", "yes", "enabled", "active"})
_BOOL_FALSE = frozenset({"off", "false", "0", "no", "disabled", "inactive"})

# (config_key, adapter_group, human_label, value_kind, tolerance, settle_sec, unit)
_WATCH_SPECS: tuple[tuple[str, str, str, str, float, float, str], ...] = (
    # Inverter / ESS — Victron GX & Generic
    (CONF_GX_GRID_SETPOINT_ENTITY, "inverter", "ESS Grid Setpoint", "number", 75.0, 20.0, "W"),
    (CONF_GX_MIN_SOC_ENTITY, "inverter", "ESS Minimum SoC", "number", 2.5, 20.0, "%"),
    (CONF_GX_VEBUS_MODE_ENTITY, "inverter", "VE.Bus Mode", "grid_mode", 0.0, 25.0, ""),
    (CONF_GRID_SWITCH_POSITION, "inverter", "VE.Bus Switch Position", "grid_mode", 0.0, 25.0, ""),
    # Inverter / ESS — SolaX Modbus (Mode 1 RAM & Sofar Passive)
    (CONF_SOLAX_RC_MODE_ENTITY, "inverter", "SolaX Remote Control Mode", "text", 0.0, 30.0, ""),
    (CONF_SOLAX_RC_POWER_ENTITY, "inverter", "SolaX Remote Active Power", "number", 75.0, 30.0, "W"),
    (CONF_SOLAX_PASSIVE_GRID_ENTITY, "inverter", "Sofar Passive Grid Power", "number", 75.0, 30.0, "W"),
    (CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY, "inverter", "Sofar Passive Max Battery", "number", 75.0, 30.0, "W"),
    (CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY, "inverter", "Sofar Passive Min Battery", "number", 75.0, 30.0, "W"),
    (CONF_SOLAX_BATTERY_HEATING_ENTITY, "inverter", "SolaX Battery Heating", "bool", 0.0, 35.0, ""),
    # Inverter / ESS — GoodWe (EMS Mode & Eco Mode)
    (CONF_GOODWE_EMS_MODE_ENTITY, "inverter", "GoodWe EMS Mode", "text", 0.0, 35.0, ""),
    (CONF_GOODWE_EMS_POWER_ENTITY, "inverter", "GoodWe EMS Power Limit", "number", 75.0, 35.0, "W"),
    (CONF_GOODWE_ECO_POWER_ENTITY, "inverter", "GoodWe Eco Power", "number", 2.0, 35.0, "%"),
    (CONF_GOODWE_ECO_SOC_ENTITY, "inverter", "GoodWe Eco Target SoC", "number", 2.0, 35.0, "%"),
    # Inverter / ESS — Sigenergy SigenStor (Remote EMS)
    (CONF_SIGEN_REMOTE_EMS_SWITCH, "inverter", "Sigenergy Remote EMS Enable", "bool", 0.0, 35.0, ""),
    (CONF_SIGEN_EMS_MODE_ENTITY, "inverter", "Sigenergy Remote EMS Mode", "text", 0.0, 35.0, ""),
    (CONF_SIGEN_CHARGE_CUTOFF_SOC_ENTITY, "inverter", "Sigenergy Charge Cutoff SoC", "number", 2.0, 35.0, "%"),
    # Inverter / ESS — SolarEdge Local Modbus (Power Control Open Protocol)
    (CONF_SE_CONTROL_MODE_ENTITY, "inverter", "SolarEdge Storage Control Mode", "text", 0.0, 35.0, ""),
    (CONF_SE_AC_CHARGE_POLICY_ENTITY, "inverter", "SolarEdge AC Charge Policy", "text", 0.0, 35.0, ""),
    (CONF_SE_COMMAND_MODE_ENTITY, "inverter", "SolarEdge Storage Command Mode", "text", 0.0, 35.0, ""),
    (CONF_SE_DEFAULT_MODE_ENTITY, "inverter", "SolarEdge Storage Default Mode", "text", 0.0, 35.0, ""),
    # Inverter / ESS — FoxESS Local Modbus (`foxess_modbus`; mode/min_soc/limits watched in shared section)
    (CONF_FOX_MAX_SOC_ENTITY, "inverter", "FoxESS Max SoC", "number", 2.0, 35.0, "%"),
    # Inverter / ESS — GivEnergy Local (GivTCP / givenergy_local; mode/switches/limits watched in shared section)
    (CONF_GIV_PAUSE_MODE_ENTITY, "inverter", "GivEnergy Battery Pause Mode", "text", 0.0, 35.0, ""),
    (CONF_GIV_CHARGE_TARGET_SOC_ENTITY, "inverter", "GivEnergy Charge Target SoC", "number", 2.0, 35.0, "%"),
    (CONF_GIV_CHARGE_TARGET_SWITCH_ENTITY, "inverter", "GivEnergy Charge Target Switch", "bool", 0.0, 35.0, ""),
    (CONF_GIV_ECO_SWITCH_ENTITY, "inverter", "GivEnergy Eco Mode Switch", "bool", 0.0, 35.0, ""),
    # Inverter / ESS — LuxPower Local Modbus (AC Charge End SoC; switches/limits watched in shared section)
    (CONF_LUX_AC_CHARGE_SOC_ENTITY, "inverter", "LuxPower AC Charge End SoC", "number", 2.0, 35.0, "%"),
    # Inverter / ESS — Sunsynk & Deye Local Modbus / MQTT
    (CONF_SUNSYNK_USE_TIMER_ENTITY, "inverter", "Sunsynk/Deye Use Timer", "bool", 0.0, 35.0, ""),
    (CONF_SUNSYNK_PROG1_CHARGE_ENTITY, "inverter", "Sunsynk/Deye Prog1 Grid Charge", "bool", 0.0, 35.0, ""),
    (CONF_SUNSYNK_PROG1_SOC_ENTITY, "inverter", "Sunsynk/Deye Prog1 Target SoC", "number", 2.0, 35.0, "%"),
    (CONF_SUNSYNK_SOLAR_SELL_ENTITY, "inverter", "Sunsynk/Deye Solar Sell", "bool", 0.0, 35.0, ""),
    (CONF_SUNSYNK_MAX_SELL_POWER_ENTITY, "inverter", "Sunsynk/Deye Max Sell Power", "number", 75.0, 35.0, "W"),
    # Inverter / ESS — Shared Work Mode & Limits
    (CONF_WORK_MODE_ENTITY, "inverter", "Inverter Work Mode", "text", 0.0, 35.0, ""),
    (CONF_MIN_SOC_ENTITY, "inverter", "Battery Minimum SoC", "number", 2.5, 35.0, "%"),
    (CONF_CHARGE_POWER_LIMIT_ENTITY, "inverter", "Charge Power Limit", "number", 75.0, 35.0, ""),
    (CONF_DISCHARGE_POWER_LIMIT_ENTITY, "inverter", "Discharge Power Limit", "number", 75.0, 35.0, ""),
    (CONF_FORCE_CHARGE_SWITCH_ENTITY, "inverter", "Force Charge Switch", "bool", 0.0, 30.0, ""),
    (CONF_FORCE_DISCHARGE_SWITCH_ENTITY, "inverter", "Force Discharge Switch", "bool", 0.0, 30.0, ""),
    (CONF_EXPORT_LIMIT_ENTITY, "inverter", "Export Limit / Zero-Export", "text", 0.0, 30.0, ""),
    # EV Charger
    (CONF_EV_CHARGE_SWITCH_ENTITY, "ev", "EV Charge Switch", "bool", 0.0, 25.0, ""),
    (CONF_EV_CURRENT_LIMIT_ENTITY, "ev", "EV Current Limit", "number", 0.6, 25.0, "A"),
    (CONF_EV_MODE_ENTITY, "ev", "EV Charger Mode", "text", 0.0, 25.0, ""),
    (CONF_EV_ACTIVATION_MODE_ENTITY, "ev", "EV Activation Mode", "text", 0.0, 35.0, ""),
    (CONF_EV_DISPLAY_CONTROL_SENSOR, "ev", "EVCS Display Lock", "bool", 0.0, 20.0, ""),
    # Heat Pump
    (CONF_HP_CLIMATE_ENTITY, "thermal", "Heat Pump Climate", "text", 0.0, 45.0, ""),
    (CONF_HP_FLOW_SETPOINT_ENTITY, "thermal", "HP Flow Setpoint", "number", 0.6, 45.0, "°C"),
    (CONF_HP_HEATING_CURVE_ENTITY, "thermal", "HP Heating Curve", "number", 0.05, 45.0, ""),
    (CONF_HP_WATER_HEATER_ENTITY, "thermal", "DHW Cylinder Mode", "text", 0.0, 45.0, ""),
)


@dataclass
class _WatchedMeta:
    entity_id: str
    adapter: str
    label: str
    kind: str
    tolerance: float
    settle_sec: float
    unit: str


@dataclass
class _WriteExpectation:
    entity_id: str
    adapter: str
    label: str
    kind: str
    tolerance: float
    unit: str
    expected: Any
    previous: Any
    written_ts: float
    grace_until: float
    confirmed: bool = False
    confirmed_ts: float = 0.0
    fail_streak: int = 0
    context_id: str | None = None


def _norm_grid_mode(raw: Any) -> str:
    txt = str(raw if raw is not None else "").strip().lower()
    if txt in _GRID_MODE_CANONICAL:
        return _GRID_MODE_CANONICAL[txt]
    try:
        num = str(int(round(float(txt))))
        return _GRID_MODE_CANONICAL.get(num, txt)
    except (ValueError, TypeError):
        return txt


def _norm_bool(raw: Any) -> bool | None:
    if isinstance(raw, bool):
        return raw
    txt = str(raw if raw is not None else "").strip().lower()
    if txt in _BOOL_TRUE:
        return True
    if txt in _BOOL_FALSE:
        return False
    return None


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        return float(str(raw).strip())
    except (ValueError, TypeError):
        return None


def _values_match(actual: Any, expected: Any, kind: str, tolerance: float) -> bool:
    """Compare live entity state against GridIQ's expected value with kind-aware tolerance."""
    if actual is None or expected is None:
        return False
    a_str = str(actual).strip().lower()
    if a_str in _UNAVAILABLE_STATES:
        return False

    if kind == "number":
        a_f = _parse_float(actual)
        e_f = _parse_float(expected)
        if a_f is None or e_f is None:
            return False
        # Handle W vs kW unit mismatch gracefully if one side is scaled by 1000
        if abs(a_f - e_f) <= tolerance:
            return True
        if abs(e_f) >= 50.0 and abs(a_f) <= 50.0 and abs(a_f * 1000.0 - e_f) <= tolerance:
            return True
        return False

    if kind == "bool":
        a_b = _norm_bool(actual)
        e_b = _norm_bool(expected)
        return a_b is not None and e_b is not None and a_b == e_b

    if kind == "grid_mode":
        return _norm_grid_mode(actual) == _norm_grid_mode(expected)

    e_str = str(expected).strip().lower()
    return a_str == e_str or a_str.replace("_", " ") == e_str.replace("_", " ")


def _format_val(val: Any, kind: str, unit: str) -> str:
    """Format a setting value concisely for warning banners and the 24h log."""
    if val is None:
        return "—"
    s = str(val).strip()
    if s.lower() in _UNAVAILABLE_STATES:
        return "Unavailable"
    if kind == "number":
        f = _parse_float(val)
        if f is not None:
            num_txt = f"{f:.0f}" if abs(f) >= 100 or abs(f - round(f)) < 0.05 else f"{f:.1f}"
            return f"{num_txt}{unit}" if unit else num_txt
    if kind == "grid_mode":
        canon = _norm_grid_mode(val)
        pretty = {
            "charger_only": "Charger Only",
            "inverter_only": "Inverter Only (Off-Grid)",
            "on": "On (On-Grid)",
            "off": "Off",
        }
        return pretty.get(canon, s)
    if kind == "bool":
        b = _norm_bool(val)
        if b is not None:
            return "On" if b else "Off"
    return s


class AdapterConflictMonitor:
    """Monitors controlled adapter entities for external overrides and dropped writes."""

    def __init__(self, coordinator: GridIQCoordinator) -> None:
        self._coordinator = coordinator
        self._watched: dict[str, _WatchedMeta] = {}
        self._expectations: dict[str, _WriteExpectation] = {}
        self._own_contexts: dict[str, float] = {}
        self._last_valid_value: dict[str, str] = {}
        self._settle_unsubs: dict[str, Callable[[], None]] = {}
        self._state_unsub: Callable[[], None] | None = None

    def async_setup(self) -> None:
        """Register state listener across all mapped controllable adapter entities."""
        self.async_unload()
        cfg = self._coordinator.config
        self._watched.clear()

        _KW_AWARE_KEYS = {
            CONF_CHARGE_POWER_LIMIT_ENTITY,
            CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            CONF_EXPORT_LIMIT_ENTITY,
            CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        }
        for conf_key, adapter, label, kind, tol, settle_sec, unit in _WATCH_SPECS:
            if adapter == "ev" and not self._coordinator.ev_enabled:
                continue
            if adapter == "thermal" and not self._coordinator.heat_pump_enabled:
                continue
            eid = cfg.get(conf_key)
            if not eid:
                continue
            eid_str = str(eid).strip()
            if not eid_str or eid_str in self._watched:
                continue
            st = self._coordinator.hass.states.get(eid_str)
            eff_kind, eff_tol, eff_unit = kind, tol, unit
            if conf_key in _KW_AWARE_KEYS:
                dom = eid_str.split(".", 1)[0]
                if conf_key == CONF_EXPORT_LIMIT_ENTITY and dom in ("number", "input_number"):
                    eff_kind = "number"
                    eff_tol = 75.0
                if eff_kind == "number":
                    eff_tol, eff_unit = self._resolve_power_limit_tolerance(st, eff_tol, eff_unit)
            self._watched[eid_str] = _WatchedMeta(
                entity_id=eid_str,
                adapter=adapter,
                label=label,
                kind=eff_kind,
                tolerance=eff_tol,
                settle_sec=settle_sec,
                unit=eff_unit,
            )
            if st is not None and str(st.state).strip().lower() not in _UNAVAILABLE_STATES:
                self._last_valid_value[eid_str] = str(st.state)

        if self._watched:
            self._state_unsub = async_track_state_change_event(
                self._coordinator.hass,
                list(self._watched.keys()),
                self._handle_state_changed,
            )

        self._publish_summary()

    def async_unload(self) -> None:
        """Cancel state listeners and pending settle timers."""
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        for unsub in self._settle_unsubs.values():
            unsub()
        self._settle_unsubs.clear()

    @staticmethod
    def _resolve_power_limit_tolerance(
        st: Any, default_tol: float, default_unit: str
    ) -> tuple[float, str]:
        """Scale 75 W power-limit tolerance down to 0.15 kW for kW-denominated entities (e.g. Sigenergy)."""
        if st is None or not getattr(st, "attributes", None):
            return default_tol, default_unit
        attrs = st.attributes
        raw_u = str(attrs.get("unit_of_measurement") or "").strip()
        low_u = raw_u.lower()
        if low_u == "kw":
            return 0.15, "kW"
        if low_u == "w":
            return 75.0, "W"
        if low_u in ("%", "a"):
            return (2.0 if low_u == "%" else 1.5), raw_u
        max_attr = _parse_float(attrs.get("max"))
        if max_attr is not None and max_attr <= 250.0:
            return 0.15, (raw_u or "kW")
        return default_tol, (raw_u or default_unit)

    def register_context(self, context: Context | None = None) -> Context:
        """Create and register a GridIQ Context for tagging adapter service calls."""
        ctx = context or Context()
        now_ts = time.monotonic()
        self._own_contexts[ctx.id] = now_ts
        stale = [
            cid
            for cid, ts in self._own_contexts.items()
            if (now_ts - ts) > _OWN_CONTEXT_TTL_SEC
        ]
        for cid in stale:
            self._own_contexts.pop(cid, None)
        return ctx

    def record_expected_write(
        self,
        *,
        entity_id: str | None,
        expected: Any,
        adapter: str | None = None,
        label: str | None = None,
        kind: str | None = None,
        tolerance: float | None = None,
        settle_sec: float | None = None,
        context_id: str | None = None,
    ) -> None:
        """Record an outgoing GridIQ write and arm its one-way read-back verification timer."""
        if not entity_id:
            return
        eid = str(entity_id).strip()
        meta = self._watched.get(eid)
        if meta is None:
            return

        now_ts = time.monotonic()
        if context_id:
            self._own_contexts[context_id] = now_ts

        cur_st = self._coordinator.hass.states.get(eid)
        prev_val = (
            str(cur_st.state)
            if cur_st is not None and str(cur_st.state).strip().lower() not in _UNAVAILABLE_STATES
            else self._last_valid_value.get(eid)
        )

        if meta.kind == "number" and meta.tolerance >= 50.0 and cur_st is not None:
            dyn_tol, dyn_unit = self._resolve_power_limit_tolerance(cur_st, meta.tolerance, meta.unit)
            if dyn_tol != meta.tolerance or dyn_unit != meta.unit:
                meta = _WatchedMeta(
                    entity_id=meta.entity_id,
                    adapter=meta.adapter,
                    label=meta.label,
                    kind=meta.kind,
                    tolerance=dyn_tol,
                    settle_sec=meta.settle_sec,
                    unit=dyn_unit,
                )
                self._watched[eid] = meta
        eff_kind = kind or meta.kind
        eff_tol = meta.tolerance if tolerance is None else float(tolerance)
        eff_settle = meta.settle_sec if settle_sec is None else float(settle_sec)
        already_matched = _values_match(prev_val, expected, eff_kind, eff_tol)

        prev_exp = self._expectations.get(eid)
        prev_streak = prev_exp.fail_streak if prev_exp is not None else 0

        exp = _WriteExpectation(
            entity_id=eid,
            adapter=adapter or meta.adapter,
            label=label or meta.label,
            kind=eff_kind,
            tolerance=eff_tol,
            unit=meta.unit,
            expected=expected,
            previous=prev_val,
            written_ts=now_ts,
            grace_until=now_ts + max(_DEFAULT_GRACE_SEC, eff_settle),
            confirmed=already_matched,
            confirmed_ts=now_ts if already_matched else 0.0,
            fail_streak=0 if already_matched else prev_streak,
            context_id=context_id,
        )
        self._expectations[eid] = exp

        if already_matched:
            resolved = self._coordinator.storage.resolve_adapter_write_warnings(
                eid, dt_util.now().strftime("%H:%M")
            )
            if resolved:
                self._publish_summary()
                self._coordinator.hass.async_create_task(
                    self._coordinator.storage.async_save()
                )
            self._cancel_settle_timer(eid)
            return

        self._cancel_settle_timer(eid)

        @callback
        def _on_settle_expired(_now: datetime.datetime) -> None:
            self._settle_unsubs.pop(eid, None)
            self._coordinator.hass.async_create_task(
                self._async_verify_settled_write(eid, exp.written_ts)
            )

        self._settle_unsubs[eid] = async_call_later(
            self._coordinator.hass, eff_settle, _on_settle_expired
        )

    def _cancel_settle_timer(self, entity_id: str) -> None:
        unsub = self._settle_unsubs.pop(entity_id, None)
        if unsub is not None:
            unsub()

    def clear_adapter_expectations(self, adapter: str) -> None:
        """Cancel pending settle timers & clear stale write expectations for an adapter."""
        for eid, meta in list(self._watched.items()):
            if meta.adapter == adapter:
                self._cancel_settle_timer(eid)
                self._expectations.pop(eid, None)

    def _is_adapter_guard_suppressed(self, adapter: str) -> bool:
        """Suppress false alarms when GridIQ is paused, in Shadow Mode, commissioning, or yielding control."""
        if adapter in ("inverter", "ev") and (
            getattr(self._coordinator, "commissioning_active", False)
            or time.monotonic() < float(getattr(self._coordinator, "_commissioning_grace_until", 0.0))
        ):
            return True
        controls = self._coordinator.controls
        if adapter == "inverter":
            if not controls.get("dispatcher_enable", True):
                return True
            if str(controls.get("ess_mode", "Auto")) != "Auto":
                return True
            from .load_forecaster import get_shadow_mode_status
            if get_shadow_mode_status(self._coordinator)["active"]:
                return True
            from .flexibility import get_active_vpp_yield_event
            if get_active_vpp_yield_event(self._coordinator) is not None:
                return True
            return False

        if adapter == "ev":
            from .ev_engine import is_ev_handshake_active
            if is_ev_handshake_active(self._coordinator):
                return True
            if not controls.get("ev_automation_enable", True):
                return True
            ev_attrs = self._coordinator.data.get("ev_status_attrs") or {}
            if str(ev_attrs.get("active_control") or "") == EV_CONTROL_SUPPLIER_SMART:
                return True
            if bool(ev_attrs.get("smart_slot_active", False)):
                return True
            return False

        if adapter == "thermal":
            return not (
                bool(controls.get("mpc_master_switch", False))
                or bool(controls.get("dhw_auto_schedule", False))
            )

        return False

    @callback
    def _handle_state_changed(self, event: Event) -> None:
        """Inspect every state transition on watched controllable adapter entities."""
        entity_id = str(event.data.get("entity_id") or "")
        new_state: State | None = event.data.get("new_state")
        old_state: State | None = event.data.get("old_state")
        meta = self._watched.get(entity_id)
        if meta is None or new_state is None:
            return

        new_raw = str(new_state.state).strip()
        old_raw = str(old_state.state).strip() if old_state is not None else ""
        if new_raw == old_raw:
            return

        # Ignore availability dropouts / reconnects returning to the same pre-outage value
        if new_raw.lower() in _UNAVAILABLE_STATES:
            return
        prev_valid = self._last_valid_value.get(entity_id)
        self._last_valid_value[entity_id] = new_raw
        if old_raw.lower() in _UNAVAILABLE_STATES and prev_valid is not None:
            if _values_match(new_raw, prev_valid, meta.kind, meta.tolerance):
                return

        if self._is_adapter_guard_suppressed(meta.adapter):
            return

        exp = self._expectations.get(entity_id)
        if exp is None:
            return

        now_mono = time.monotonic()
        ctx = event.context
        is_own_ctx = bool(
            ctx is not None
            and (
                ctx.id in self._own_contexts
                or (ctx.parent_id and ctx.parent_id in self._own_contexts)
            )
        )

        # Case 1: Live state now matches GridIQ's expected target
        if _values_match(new_raw, exp.expected, exp.kind, exp.tolerance):
            exp.confirmed = True
            exp.confirmed_ts = now_mono
            exp.fail_streak = 0
            self._cancel_settle_timer(entity_id)
            resolved = self._coordinator.storage.resolve_adapter_write_warnings(
                entity_id, dt_util.now().strftime("%H:%M")
            )
            if resolved:
                self._publish_summary()
                self._coordinator.hass.async_create_task(
                    self._coordinator.storage.async_save()
                )
            return

        if is_own_ctx:
            return

        if self._is_adapter_guard_suppressed(meta.adapter):
            return

        # Case 2: Optimistic revert — hit expected value briefly then snapped back to exact previous
        if (
            exp.confirmed
            and (now_mono - exp.confirmed_ts) <= _REVERT_WINDOW_SEC
            and exp.previous is not None
            and _values_match(new_raw, exp.previous, exp.kind, exp.tolerance)
            and (ctx is None or (not ctx.user_id and not ctx.parent_id))
        ):
            self._coordinator.hass.async_create_task(
                self._async_record_conflict(
                    meta=meta,
                    exp=exp,
                    actual_raw=new_raw,
                    kind="reverted",
                    context=ctx,
                )
            )
            return

        # During active settle grace window, wait for settle timer unless an HA user/automation intervened
        if now_mono <= exp.grace_until and (ctx is None or (not ctx.user_id and not ctx.parent_id)):
            return

        # Case 3: External change detected (either another HA user/automation or external app/panel)
        self._coordinator.hass.async_create_task(
            self._async_record_conflict(
                meta=meta,
                exp=exp,
                actual_raw=new_raw,
                kind="external_change",
                context=ctx,
            )
        )

    async def _async_verify_settled_write(
        self, entity_id: str, written_ts: float
    ) -> None:
        """Check one-way read-back after settle_sec to flag unreceived/ignored writes."""
        exp = self._expectations.get(entity_id)
        meta = self._watched.get(entity_id)
        if exp is None or meta is None or exp.written_ts != written_ts or exp.confirmed:
            return

        if self._is_adapter_guard_suppressed(meta.adapter):
            return

        st = self._coordinator.hass.states.get(entity_id)
        cur_raw = str(st.state).strip() if st is not None else "unavailable"

        if _values_match(cur_raw, exp.expected, exp.kind, exp.tolerance):
            exp.confirmed = True
            exp.confirmed_ts = time.monotonic()
            exp.fail_streak = 0
            resolved = self._coordinator.storage.resolve_adapter_write_warnings(
                entity_id, dt_util.now().strftime("%H:%M")
            )
            if resolved:
                self._publish_summary()
                await self._coordinator.storage.async_save()
            return

        exp.fail_streak += 1
        is_unavail = cur_raw.lower() in _UNAVAILABLE_STATES
        if not is_unavail and exp.fail_streak < 2:
            _LOGGER.debug(
                "GridIQ write verification: %s still %s (expected %s); awaiting next retry before warning",
                entity_id,
                cur_raw,
                exp.expected,
            )
            return

        exp_fmt = _format_val(exp.expected, exp.kind, exp.unit)
        act_fmt = _format_val(cur_raw, exp.kind, exp.unit)
        source = (
            "Device / Integration Offline"
            if is_unavail
            else "Device Did Not Apply Command"
        )
        summary = (
            f"{meta.label} is unavailable; GridIQ command ({exp_fmt}) could not be applied."
            if is_unavail
            else f"{meta.label} remained at {act_fmt} after GridIQ sent {exp_fmt}."
        )

        now_iso = dt_util.now().strftime("%H:%M")
        rec = self._coordinator.storage.record_adapter_event(
            adapter=meta.adapter,
            entity_id=meta.entity_id,
            entity_label=meta.label,
            kind="not_received",
            expected=exp_fmt,
            actual=act_fmt,
            source=source,
            summary=summary,
            now_iso=now_iso,
        )
        self._publish_summary()
        await self._coordinator.storage.async_save()
        self._mirror_to_logbook(rec)

    async def _async_attribute_source(self, context: Context | None) -> str:
        """Identify which HA user, automation, script, or external app changed the entity."""
        if context is None:
            return "External App / Device Hardware"

        hass = self._coordinator.hass

        if context.user_id:
            try:
                user = await hass.auth.async_get_user(context.user_id)
                if user is not None and user.name:
                    return f"HA User: {user.name}"
            except Exception:  # noqa: BLE001
                pass
            return "HA User (UI / API)"

        target_ids = {cid for cid in (context.id, context.parent_id) if cid}
        if target_ids:
            for domain_prefix, label_prefix in (
                ("automation", "Automation"),
                ("script", "Script"),
            ):
                for st in hass.states.async_all(domain_prefix):
                    st_ctx = st.context
                    if st_ctx is None:
                        continue
                    if st_ctx.id in target_ids or (
                        st_ctx.parent_id and st_ctx.parent_id in target_ids
                    ):
                        return f"{label_prefix}: {st.name or st.entity_id}"

        if context.parent_id:
            return "Home Assistant (Automation / Integration)"

        return "External App / Device Hardware"

    async def _async_record_conflict(
        self,
        *,
        meta: _WatchedMeta,
        exp: _WriteExpectation,
        actual_raw: str,
        kind: str,
        context: Context | None,
    ) -> None:
        """Attribute, persist, log, and push an external conflict or device revert event."""
        source = (
            "Device Reverted / Rejected Setting"
            if kind == "reverted"
            else await self._async_attribute_source(context)
        )
        exp_fmt = _format_val(exp.expected, exp.kind, exp.unit)
        act_fmt = _format_val(actual_raw, exp.kind, exp.unit)

        if kind == "reverted":
            summary = f"{meta.label} reverted from {exp_fmt} back to {act_fmt} on device poll."
        else:
            summary = f"{meta.label} changed from {exp_fmt} to {act_fmt} ({source})."

        now_iso = dt_util.now().strftime("%H:%M")
        rec = self._coordinator.storage.record_adapter_event(
            adapter=meta.adapter,
            entity_id=meta.entity_id,
            entity_label=meta.label,
            kind=kind,
            expected=exp_fmt,
            actual=act_fmt,
            source=source,
            summary=summary,
            now_iso=now_iso,
        )
        _LOGGER.warning("GridIQ Adapter Monitor [%s]: %s", rec.get("kind"), summary)
        self._publish_summary()
        await self._coordinator.storage.async_save()
        self._mirror_to_logbook(rec)

    def _mirror_to_logbook(self, rec: dict[str, Any]) -> None:
        """Mirror high-signal adapter events into Home Assistant's Activity / Logbook."""
        try:
            from homeassistant.components.logbook import async_log_entry

            async_log_entry(
                self._coordinator.hass,
                name="GridIQ Adapter Monitor",
                message=str(rec.get("summary") or "Adapter conflict detected"),
                domain=DOMAIN,
                entity_id=rec.get("entity_id"),
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not mirror adapter event to HA logbook: %s", err)

    def get_payload(self, adapter: str | None = None) -> dict[str, Any]:
        """Return active warnings, 24h & 90d event history, and 90-day Grid Outage Ledger."""
        from .grid_outage import get_grid_outage_payload

        now_ts = time.time()
        events_90d = self._coordinator.storage.prune_adapter_events(now_ts=now_ts)
        if adapter:
            filtered_90d = [ev for ev in events_90d if ev.get("adapter") == adapter]
        else:
            filtered_90d = list(events_90d)
        cutoff_24h = now_ts - 86400.0
        filtered_24h = [
            ev
            for ev in filtered_90d
            if float(ev.get("last_seen_ts", ev.get("first_seen_ts", 0.0))) >= cutoff_24h
        ]
        active = [ev for ev in filtered_24h if ev.get("status") == "active"]
        outage_payload = get_grid_outage_payload(self._coordinator, now_ts=now_ts)
        return {
            "active_warnings": active,
            "events_24h": filtered_24h,
            "events_90d": filtered_90d,
            "active_count": len(active),
            "total_24h_count": len(filtered_24h),
            "total_90d_count": len(filtered_90d),
            "watched_count": len(self._watched),
            "grid_outages": outage_payload,
        }

    def _publish_summary(self) -> None:
        """Push lightweight health counters onto coordinator.data so all 3 cards react instantly."""
        payload = self.get_payload()
        latest_ts = (
            payload["events_24h"][0].get("last_seen_ts", 0)
            if payload["events_24h"]
            else 0
        )
        ev_active = sum(
            1 for ev in payload["active_warnings"] if ev.get("adapter") == "ev"
        )
        hp_active = sum(
            1 for ev in payload["active_warnings"] if ev.get("adapter") == "thermal"
        )

        self._coordinator.data["adapter_health"] = {
            "active_count": payload["active_count"],
            "ev_active_count": ev_active,
            "thermal_active_count": hp_active,
            "total_24h_count": payload["total_24h_count"],
            "total_90d_count": payload["total_90d_count"],
            "watched_count": payload["watched_count"],
            "active_warnings": payload["active_warnings"][:10],
            "latest_event_ts": latest_ts,
            "grid_outages": payload["grid_outages"],
        }

        for attr_key, scoped_count in (
            ("target_export_attrs", payload["active_count"]),
            ("ev_status_attrs", ev_active),
            ("active_target_attrs", hp_active),
        ):
            cur = self._coordinator.data.get(attr_key)
            if isinstance(cur, dict):
                updated = dict(cur)
                updated["adapter_active_warnings"] = scoped_count
                updated["adapter_log_count_24h"] = payload["total_24h_count"]
                updated["adapter_health_ts"] = latest_ts
                self._coordinator.data[attr_key] = updated

        if hasattr(self._coordinator, "async_set_updated_data"):
            self._coordinator.async_set_updated_data(self._coordinator.data)

    async def async_dismiss(
        self, *, event_id: str | None = None, adapter: str | None = None
    ) -> int:
        """Dismiss active warning(s) without deleting them from the 24h log."""
        changed = self._coordinator.storage.dismiss_adapter_events(
            event_id=event_id, adapter=adapter
        )
        if changed:
            await self._coordinator.storage.async_save()
            self._publish_summary()
        return changed

    async def async_clear_log(self) -> int:
        """Clear the rolling 24h adapter event log."""
        removed = self._coordinator.storage.clear_adapter_events()
        await self._coordinator.storage.async_save()
        self._publish_summary()
        return removed
