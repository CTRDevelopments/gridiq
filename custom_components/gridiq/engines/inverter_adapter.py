"""Hardware adapter bridge & supplier-agnostic discovery helpers for GridIQ engines."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..adapters.base import (
    BaseChargerAdapter,
    BaseInverterAdapter,
    ChargerIntent,
    ChargerIntentType,
    ChargerTelemetry,
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
    has_any_platform,
)
from ..adapters.discovery import (
    collect_platform_candidates,
    has_token,
    match_best_entity,
    read_float,
    read_str,
)
from ..adapters.inverters.base_ha_entity import BaseHAEntityInverterAdapter
from ..adapters.inverters.solax_modbus import (
    _MODE1_OPTIONS,
    _WORK_MODE_OPTIONS,
    resolve_effective_charge_kw,
    resolve_effective_export_kw,
    resolve_select_option,
)
from ..adapters.inverters.victron_gx import snap_victron_min_soc
from ..adapters.registry import (
    discover_all_vehicles,
    get_charger_adapter,
    get_inverter_adapter,
    get_vehicle_adapter,
    resolve_charger_adapter,
    resolve_inverter_adapter,
)
from ..adapters.vehicles.base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_CONTROL,
    CONF_VEHICLE_MAX_AMPS,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_REFRESH_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    CONF_VEHICLE_TRACKER_ENTITY,
    CONF_VEHICLE_WAKE_ENTITY,
)
from .helpers import reconcile_baseline_field
from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EV1_ADAPTER,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_ADAPTER,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODE_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
    CONF_MIN_SOC_ENTITY,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
    CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_SOLAX_RC_POWER_ENTITY,
    CONF_WORK_MODE_ENTITY,
    EV_BACKEND_VICTRON_GX,
    INVERTER_BACKEND_SOLAX_MODBUS,
    INVERTER_BACKEND_MODBUS,
    INVERTER_BACKEND_VICTRON_GX,
    SOLAX_CTRL_MODE1,
    SOLAX_CTRL_SOFAR_PASSIVE,
    VEBUS_ON_GRID,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_OCTOPUS_PLATFORMS: tuple[str, ...] = ("octopus_energy",)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "charge_station",
    "charging_station",
)


def _record_expected_write(
    coordinator: GridIQCoordinator,
    conf_key: str,
    expected: Any,
    *,
    adapter: str | None = None,
) -> None:
    """Inform the conflict monitor of an outgoing GridIQ adapter write."""
    monitor = getattr(coordinator, "conflict_monitor", None)
    if monitor is None:
        return
    eid = coordinator.config.get(conf_key)
    if not eid:
        return
    monitor.record_expected_write(
        entity_id=str(eid),
        expected=expected,
        adapter=adapter,
    )


def _record_vebus_expected(
    coordinator: GridIQCoordinator, expected: Any
) -> None:
    """Record VE.Bus mode expectation on the writable GX select (never double-watch read-only sensor)."""
    if coordinator.config.get(CONF_GX_VEBUS_MODE_ENTITY):
        _record_expected_write(
            coordinator, CONF_GX_VEBUS_MODE_ENTITY, expected, adapter="inverter"
        )
    else:
        _record_expected_write(
            coordinator, CONF_GRID_SWITCH_POSITION, expected, adapter="inverter"
        )


def capture_inverter_baseline(coordinator: GridIQCoordinator) -> tuple[dict[str, Any], bool]:
    """Snapshot original inverter Min SoC, power limits, and work mode before GridIQ's first write.

    Returns (baseline_dict, changed_flag). Skips capture while GridIQ is stopped/parked.
    """
    baseline = coordinator.storage.get_inverter_baseline()
    if getattr(coordinator, "_kill_switch_parked", False) or not coordinator.controls.get(
        "dispatcher_enable", True
    ):
        return baseline, False

    hass = coordinator.hass
    cfg = coordinator.config
    adapter = get_active_inverter_adapter(coordinator)
    changed = False

    if baseline.get("original_min_soc_pct") is None:
        val = adapter.read_min_soc(hass, cfg)
        if val is not None and 0.0 <= val <= 100.0:
            baseline["original_min_soc_pct"] = round(float(val), 1)
            changed = True

    if baseline.get("original_charge_limit") is None:
        chg_eid = cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY)
        if chg_eid:
            val = read_float(hass, str(chg_eid))
            if val is not None and val >= 0.0:
                baseline["original_charge_limit"] = round(float(val), 3)
                changed = True

    if baseline.get("original_discharge_limit") is None:
        dis_eid = cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY)
        if dis_eid:
            val = read_float(hass, str(dis_eid))
            if val is not None and val >= 0.0:
                baseline["original_discharge_limit"] = round(float(val), 3)
                changed = True

    if baseline.get("original_work_mode") is None:
        wm_eid = cfg.get(CONF_WORK_MODE_ENTITY)
        if wm_eid:
            wm_val = read_str(hass, str(wm_eid))
            if wm_val:
                baseline["original_work_mode"] = wm_val
                changed = True

    if changed:
        baseline["active_control"] = True
        if not baseline.get("captured_at"):
            baseline["captured_at"] = dt_util.now().replace(microsecond=0).isoformat()
        _LOGGER.info(
            "GridIQ captured pre-control inverter baseline: min_soc=%s%%, chg_lim=%s, dis_lim=%s, work_mode=%s",
            baseline.get("original_min_soc_pct"),
            baseline.get("original_charge_limit"),
            baseline.get("original_discharge_limit"),
            baseline.get("original_work_mode"),
        )

    return baseline, changed


def _pre_record_solax_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
    intent_key: str,
    target_kw: float | None,
    min_soc_val: float | None,
) -> None:
    """Pre-record expected SolaX Modbus writes (Mode 1 RAM, Sofar Passive, or Work Mode)."""
    hass = coordinator.hass
    cfg = coordinator.config
    method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )

    if method == SOLAX_CTRL_MODE1:
        rc_mode_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        if intent_key in ("self_use", "safe_park", "idle", "normal"):
            desired_key, target_w = "disabled", 0.0
        elif intent_key in ("hold_battery", "hold"):
            desired_key = (
                "no_discharge"
                if (
                    rc_mode_eid
                    and resolve_select_option(
                        hass, rc_mode_eid, _MODE1_OPTIONS["no_discharge"]
                    )
                )
                else "battery_control"
            )
            target_w = 0.0
        elif intent_key in ("force_charge", "charge"):
            desired_key = "battery_control"
            target_w = resolve_effective_charge_kw(intent) * 1000.0
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            desired_key = "grid_control"
            target_w = -resolve_effective_export_kw(intent) * 1000.0
        else:
            desired_key, target_w = "disabled", 0.0

        if rc_mode_eid:
            opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS[desired_key])
            if opt:
                _record_expected_write(
                    coordinator, CONF_SOLAX_RC_MODE_ENTITY, opt, adapter="inverter"
                )
        if desired_key != "disabled":
            _record_expected_write(
                coordinator,
                CONF_SOLAX_RC_POWER_ENTITY,
                float(round(target_w)),
                adapter="inverter",
            )
        elif cfg.get(CONF_WORK_MODE_ENTITY):
            su_opt = (
                intent.restore_work_mode
                if intent_key == "safe_park" and intent.restore_work_mode
                else resolve_select_option(
                    hass, str(cfg[CONF_WORK_MODE_ENTITY]), _WORK_MODE_OPTIONS["self_use"]
                )
            )
            if su_opt:
                _record_expected_write(
                    coordinator, CONF_WORK_MODE_ENTITY, su_opt, adapter="inverter"
                )

        if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
            clamped = float(max(10, min(100, int(round(float(min_soc_val))))))
            _record_expected_write(
                coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter"
            )
        return

    if method == SOLAX_CTRL_SOFAR_PASSIVE:
        wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
        if intent_key in ("self_use", "safe_park", "idle", "normal"):
            if wm_eid:
                su_opt = (
                    intent.restore_work_mode
                    if intent_key == "safe_park" and intent.restore_work_mode
                    else resolve_select_option(
                        hass, wm_eid, _WORK_MODE_OPTIONS["self_use"]
                    )
                )
                if su_opt:
                    _record_expected_write(
                        coordinator, CONF_WORK_MODE_ENTITY, su_opt, adapter="inverter"
                    )
            if min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
                clamped = float(max(10, min(100, int(round(float(min_soc_val))))))
                _record_expected_write(
                    coordinator, CONF_MIN_SOC_ENTITY, clamped, adapter="inverter"
                )
            return

        if wm_eid:
            pas_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS["passive"])
            if pas_opt:
                _record_expected_write(
                    coordinator, CONF_WORK_MODE_ENTITY, pas_opt, adapter="inverter"
                )

        if intent_key in ("hold_battery", "hold"):
            desired_grid_w, min_batt_w, max_batt_w = 0.0, 0.0, 10000.0
        elif intent_key in ("force_charge", "charge"):
            pwr_w = resolve_effective_charge_kw(intent) * 1000.0
            desired_grid_w = 0.0
            max_batt_w = max(500.0, pwr_w)
            min_batt_w = max(0.0, max_batt_w - 500.0)
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            pwr_w = resolve_effective_export_kw(intent) * 1000.0
            desired_grid_w = -max(500.0, pwr_w)
            max_batt_w = 0.0
            min_batt_w = -max(500.0, pwr_w)
        else:
            desired_grid_w, min_batt_w, max_batt_w = 0.0, -10000.0, 10000.0

        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
            float(round(desired_grid_w)),
            adapter="inverter",
        )
        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_MAX_BATT_ENTITY,
            float(round(max_batt_w)),
            adapter="inverter",
        )
        _record_expected_write(
            coordinator,
            CONF_SOLAX_PASSIVE_MIN_BATT_ENTITY,
            float(round(min_batt_w)),
            adapter="inverter",
        )
        return

    # Standard Work Mode + Min SoC + Rate Limits
    wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
    mode_map = {
        "self_use": "self_use",
        "safe_park": "self_use",
        "idle": "self_use",
        "normal": "self_use",
        "hold_battery": "hold",
        "hold": "hold",
        "force_charge": "force_charge",
        "charge": "force_charge",
        "force_export": "force_export",
        "export": "force_export",
        "force_discharge": "force_export",
        "discharge": "force_export",
    }
    mode_key = mode_map.get(intent_key, "self_use")
    if wm_eid:
        opt = (
            intent.restore_work_mode
            if intent_key == "safe_park" and intent.restore_work_mode
            else resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS[mode_key])
        )
        if opt:
            _record_expected_write(
                coordinator, CONF_WORK_MODE_ENTITY, opt, adapter="inverter"
            )

    if intent_key in ("hold_battery", "hold") and cfg.get(CONF_MIN_SOC_ENTITY):
        hold_soc = float(min_soc_val) if min_soc_val is not None else 100.0
        _record_expected_write(
            coordinator,
            CONF_MIN_SOC_ENTITY,
            float(max(10, min(100, int(round(hold_soc))))),
            adapter="inverter",
        )
    elif min_soc_val is not None and cfg.get(CONF_MIN_SOC_ENTITY):
        _record_expected_write(
            coordinator,
            CONF_MIN_SOC_ENTITY,
            float(max(10, min(100, int(round(float(min_soc_val)))))),
            adapter="inverter",
        )

    if cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
        chg_eid = str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY])
        if intent_key in ("force_charge", "charge") and target_kw is not None and target_kw > 0.0:
            st = hass.states.get(chg_eid)
            unit = str((st.attributes if st else {}).get("unit_of_measurement", "")).lower()
            if unit == "w":
                _record_expected_write(
                    coordinator,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    float(round(abs(float(target_kw)) * 1000.0)),
                    adapter="inverter",
                )
            elif unit == "kw":
                _record_expected_write(
                    coordinator,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    round(abs(float(target_kw)), 2),
                    adapter="inverter",
                )
        elif intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )

    if cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
        dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
        if (
            intent_key in ("force_export", "export", "force_discharge", "discharge")
            and target_kw is not None
            and target_kw > 0.0
        ):
            st = hass.states.get(dis_eid)
            unit = str((st.attributes if st else {}).get("unit_of_measurement", "")).lower()
            if unit == "w":
                _record_expected_write(
                    coordinator,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    float(round(abs(float(target_kw)) * 1000.0)),
                    adapter="inverter",
                )
            elif unit == "kw":
                _record_expected_write(
                    coordinator,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    round(abs(float(target_kw)), 2),
                    adapter="inverter",
                )
        elif intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )


def _pre_record_inverter_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseInverterAdapter,
    intent: InverterIntent,
) -> None:
    """Pre-record expected inverter writes BEFORE awaiting service calls to avoid state_changed races."""
    adapter_id = getattr(adapter, "adapter_id", "")
    if adapter_id == "advisory":
        return

    raw_intent = getattr(intent, "intent", "")
    intent_key = str(
        getattr(raw_intent, "value", getattr(raw_intent, "name", raw_intent))
    ).strip().lower()
    target_kw = getattr(intent, "target_power_kw", None)
    is_victron_gx = adapter_id == INVERTER_BACKEND_VICTRON_GX

    min_soc_val = next(
        (
            v
            for v in (
                getattr(intent, "min_soc_pct", None),
                getattr(intent, "min_soc", None),
                getattr(intent, "reserve_soc_pct", None),
                getattr(intent, "target_soc_pct", None),
            )
            if v is not None
        ),
        None,
    )

    if adapter_id == INVERTER_BACKEND_SOLAX_MODBUS:
        _pre_record_solax_intent(
            coordinator, adapter, intent, intent_key, target_kw, min_soc_val
        )
        return

    if min_soc_val is not None:
        if coordinator.config.get(CONF_GX_MIN_SOC_ENTITY):
            expected_soc = (
                float(snap_victron_min_soc(float(min_soc_val)))
                if is_victron_gx
                else float(min_soc_val)
            )
            _record_expected_write(
                coordinator, CONF_GX_MIN_SOC_ENTITY, expected_soc, adapter="inverter"
            )
        elif coordinator.config.get(CONF_MIN_SOC_ENTITY):
            _record_expected_write(
                coordinator, CONF_MIN_SOC_ENTITY, float(min_soc_val), adapter="inverter"
            )

    if intent_key in ("island_off_grid", "off_grid", "inverter_only", "island"):
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, 0.0, adapter="inverter"
        )
        _record_vebus_expected(coordinator, "inverter_only")
        return

    if intent_key in ("connect_on_grid", "on_grid", "grid_connect"):
        _record_vebus_expected(coordinator, "on")
        return

    if is_victron_gx and coordinator.config.get(CONF_GX_VEBUS_MODE_ENTITY):
        _record_vebus_expected(coordinator, "on")

    def _expected_power_for_entity(conf_key: str, kw_val: float) -> float:
        eid = coordinator.config.get(conf_key)
        if not eid:
            return kw_val
        st = coordinator.hass.states.get(str(eid))
        attrs = dict(st.attributes) if (st is not None and st.attributes) else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip().lower()
        uses_watts = unit == "w"
        if not unit and attrs.get("max") is not None:
            try:
                uses_watts = float(attrs["max"]) >= 500.0
            except (ValueError, TypeError):
                uses_watts = False
        return float(round(abs(kw_val) * 1000.0)) if uses_watts else round(abs(kw_val), 3)

    if intent_key in ("force_export", "export", "force_discharge", "discharge"):
        exp_w = -int(round(abs(float(target_kw or 0.0)) * 1000.0))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(exp_w), adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, True, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
        if target_kw is not None and target_kw > 0.0:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                _expected_power_for_entity(CONF_DISCHARGE_POWER_LIMIT_ENTITY, float(target_kw)),
                adapter="inverter",
            )
        elif intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )
    elif intent_key in ("force_charge", "charge"):
        chg_w = int(round(abs(float(target_kw or 0.0)) * 1000.0))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(chg_w), adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, True, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )
        if target_kw is not None and target_kw > 0.0:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                _expected_power_for_entity(CONF_CHARGE_POWER_LIMIT_ENTITY, float(target_kw)),
                adapter="inverter",
            )
        elif intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
    elif intent_key in ("self_use", "safe_park", "hold_battery", "hold", "idle", "normal"):
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, 0.0, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        _record_expected_write(
            coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
        )
        if intent.restore_charge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_CHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_charge_limit),
                adapter="inverter",
            )
        if intent.restore_discharge_limit is not None:
            _record_expected_write(
                coordinator,
                CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                float(intent.restore_discharge_limit),
                adapter="inverter",
            )


def _pre_record_charger_intent(
    coordinator: GridIQCoordinator,
    adapter: BaseChargerAdapter,
    intent: ChargerIntent,
) -> None:
    """Pre-record expected EV charger writes BEFORE awaiting service calls."""
    if getattr(adapter, "adapter_id", "") == "advisory":
        return

    raw_intent = getattr(intent, "intent", "")
    intent_key = str(
        getattr(raw_intent, "value", getattr(raw_intent, "name", raw_intent))
    ).strip().lower()
    target_amps = next(
        (
            v
            for v in (
                getattr(intent, "amps", None),
                getattr(intent, "target_amps", None),
                getattr(intent, "current_amps", None),
            )
            if v is not None
        ),
        None,
    )
    target_mode = getattr(intent, "mode", None) or getattr(intent, "charger_mode", None)
    display_enabled = next(
        (
            v
            for v in (
                getattr(intent, "display_enabled", None),
                getattr(intent, "enabled", None),
            )
            if v is not None
        ),
        None,
    )

    if intent_key in ("start_charge", "start", "charge", "charge_now", "enable"):
        _record_expected_write(
            coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, True, adapter="ev"
        )
        if target_amps is not None:
            _record_expected_write(
                coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
            )
    elif intent_key in ("stop_charge", "stop", "pause", "disable"):
        _record_expected_write(
            coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, False, adapter="ev"
        )
    elif intent_key in ("set_current", "set_amps", "set_current_limit") and target_amps is not None:
        _record_expected_write(
            coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
        )
    elif intent_key in ("set_mode", "mode") and target_mode:
        _record_expected_write(
            coordinator, CONF_EV_MODE_ENTITY, str(target_mode), adapter="ev"
        )
    elif (
        intent_key in ("set_display_lock", "display_lock", "set_display_control", "display_control")
        and display_enabled is not None
    ):
        _record_expected_write(
            coordinator,
            CONF_EV_DISPLAY_CONTROL_SENSOR,
            bool(display_enabled),
            adapter="ev",
        )


# ---------------------------------------------------------------------------
# Integration Presence Checks
# ---------------------------------------------------------------------------


def has_victron_gx_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active victron_gx (or victron_mqtt) entry."""
    return get_inverter_adapter(INVERTER_BACKEND_VICTRON_GX).is_available(hass)


def has_octopus_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active octopus_energy integration."""
    return has_any_platform(hass, _OCTOPUS_PLATFORMS)


def has_victron_evcs(hass: HomeAssistant) -> bool:
    """Return True if a Victron EV Charging Station is present in Victron GX entities."""
    return get_charger_adapter(EV_BACKEND_VICTRON_GX).is_available(hass)


# ---------------------------------------------------------------------------
# Adapter-Scoped & Tariff Entity Discovery
# ---------------------------------------------------------------------------


def discover_inverter_entities(
    hass: HomeAssistant, adapter_id: str | None
) -> dict[str, Any]:
    """Run scoped discovery for the selected Inverter / Battery System adapter."""
    adapter = get_inverter_adapter(adapter_id)
    discovered = dict(adapter.discover(hass))

    if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX:
        candidates = collect_platform_candidates(hass, _VICTRON_PLATFORMS)
        if candidates:
            grid_imp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_import", "energy_from_grid", "grid_forward", "from_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "export", "to_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_imp_eid:
                discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_eid

            grid_exp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_export", "energy_to_grid", "grid_reverse", "to_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "import", "from_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_exp_eid:
                discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_eid

    return discovered


def discover_victron_gx_entities(hass: HomeAssistant) -> dict[str, str]:
    """Backwards-compatible wrapper for Victron GX scoped discovery."""
    return {
        k: str(v)
        for k, v in discover_inverter_entities(hass, INVERTER_BACKEND_VICTRON_GX).items()
        if v is not None
    }


def discover_charger_entities(
    hass: HomeAssistant, adapter_id: str | None
) -> dict[str, Any]:
    """Run scoped discovery for the selected EV Charger adapter."""
    return dict(get_charger_adapter(adapter_id).discover(hass))


def discover_victron_evcs_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Backwards-compatible wrapper for Victron EVCS scoped discovery."""
    return discover_charger_entities(hass, EV_BACKEND_VICTRON_GX)


def discover_vehicle_entities_for_adapter(
    hass: HomeAssistant, adapter_id: str | None
) -> list[dict[str, Any]]:
    """Run scoped discovery for a specific EV Vehicle Make adapter."""
    return list(get_vehicle_adapter(adapter_id).discover(hass))


def discover_iog_smart_charge_switch(hass: HomeAssistant) -> str | None:
    """Return supplier smart-charge pause switch if exposed (e.g. Octopus Energy)."""
    candidates = collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    if not candidates:
        return None
    return match_best_entity(
        candidates,
        domain="switch",
        include_any=("intelligent_smart_charge", "smart_charge"),
        prefer=("intelligent", "octopus"),
        exclude=("bump",),
    )


def discover_octopus_energy_entities(hass: HomeAssistant) -> dict[str, str]:
    """Scan Home Assistant for optional dynamic rate, smart-slot & Power Up calendar entities."""
    candidates = collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    discovered: dict[str, str] = {}

    if candidates:
        import_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and not any(
                has_token(c["blob"], bad)
                for bad in ("export", "gas", "standing", "previous", "next")
            )
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if import_rate_candidates:
            def _rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "electricity"):
                    score += 5
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            import_rate_candidates.sort(key=_rate_score, reverse=True)
            discovered[CONF_AGILE_IMPORT_RATES] = import_rate_candidates[0]["entity_id"]

        export_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and has_token(c["blob"], "export")
            and not any(
                has_token(c["blob"], bad)
                for bad in ("gas", "standing", "previous", "next")
            )
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if export_rate_candidates:
            def _exp_rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            export_rate_candidates.sort(key=_exp_rate_score, reverse=True)
            discovered[CONF_AGILE_EXPORT_RATES] = export_rate_candidates[0]["entity_id"]

        iog_dispatch = match_best_entity(
            candidates,
            domain="binary_sensor",
            include_any=("intelligent_dispatching", "dispatching"),
            prefer=("intelligent", "octopus"),
            exclude=("off_peak",),
        )
        if iog_dispatch:
            discovered[CONF_INTELLIGENT_DISPATCHING] = iog_dispatch

    cal_candidates: list[tuple[int, str]] = []
    for st in hass.states.async_all("calendar"):
        blob = f"{st.entity_id} {st.name or ''}".lower()
        if any(
            bad in blob
            for bad in ("power_down", "power down", "saving_session", "saving session")
        ):
            continue

        score = 0
        if "octoplus_power_up" in blob or "power_up" in blob or "power up" in blob:
            score += 40
        if any(
            tok in blob
            for tok in (
                "free_electricity",
                "free electricity",
                "free_energy",
                "free energy",
                "happy_hour",
                "happy hour",
            )
        ):
            score += 25

        if score == 0:
            continue

        if "octopus_energy" in st.entity_id.lower():
            score += 10
        if st.state not in ("unknown", "unavailable"):
            score += 5
        cal_candidates.append((score, st.entity_id))

    if cal_candidates:
        cal_candidates.sort(key=lambda item: item[0], reverse=True)
        discovered[CONF_FREE_ENERGY_CALENDAR] = cal_candidates[0][1]

    return discovered


def discover_ev_vehicles(hass: HomeAssistant) -> dict[str, Any]:
    """Discover registered EV vehicles across all vehicle adapters into ev1/ev2 config slots."""
    profiles = discover_all_vehicles(hass)
    discovered: dict[str, Any] = {}

    smart_sw = discover_iog_smart_charge_switch(hass)
    if smart_sw:
        discovered[CONF_INTELLIGENT_SMART_CHARGE_SWITCH] = smart_sw

    slots = (
        (
            CONF_EV1_ADAPTER,
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
        ),
        (
            CONF_EV2_ADAPTER,
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
        ),
    )

    for idx, prof in enumerate(profiles[:2]):
        (
            k_adapter,
            k_name,
            k_ctrl,
            k_plug,
            k_soc,
            k_trk,
            k_wake,
            k_ref,
            k_amps,
        ) = slots[idx]
        if prof.get(CONF_VEHICLE_ADAPTER):
            discovered[k_adapter] = prof[CONF_VEHICLE_ADAPTER]
        if prof.get(CONF_VEHICLE_NAME):
            discovered[k_name] = prof[CONF_VEHICLE_NAME]
        if prof.get(CONF_VEHICLE_CONTROL):
            discovered[k_ctrl] = prof[CONF_VEHICLE_CONTROL]
        if prof.get(CONF_VEHICLE_MAX_AMPS):
            discovered[k_amps] = prof[CONF_VEHICLE_MAX_AMPS]
        if prof.get(CONF_VEHICLE_PLUGGED_ENTITY):
            discovered[k_plug] = prof[CONF_VEHICLE_PLUGGED_ENTITY]
        if prof.get(CONF_VEHICLE_SOC_ENTITY):
            discovered[k_soc] = prof[CONF_VEHICLE_SOC_ENTITY]
        if prof.get(CONF_VEHICLE_TRACKER_ENTITY):
            discovered[k_trk] = prof[CONF_VEHICLE_TRACKER_ENTITY]
        if prof.get(CONF_VEHICLE_WAKE_ENTITY):
            discovered[k_wake] = prof[CONF_VEHICLE_WAKE_ENTITY]
        if prof.get(CONF_VEHICLE_REFRESH_ENTITY):
            discovered[k_ref] = prof[CONF_VEHICLE_REFRESH_ENTITY]

    return discovered


# ---------------------------------------------------------------------------
# Active Adapter Resolution, Telemetry & Intent Dispatch
# ---------------------------------------------------------------------------


def get_active_inverter_adapter(coordinator: GridIQCoordinator) -> BaseInverterAdapter:
    """Return the active inverter adapter instance for this coordinator."""
    return resolve_inverter_adapter(coordinator.config)


def get_active_charger_adapter(coordinator: GridIQCoordinator) -> BaseChargerAdapter:
    """Return the active EV charger adapter instance for this coordinator."""
    return resolve_charger_adapter(coordinator.config)


def get_inverter_backend(coordinator: GridIQCoordinator) -> str:
    """Return active inverter adapter_id ('victron_gx', 'solax_modbus', 'victron_modbus', or 'generic_manual')."""
    return get_active_inverter_adapter(coordinator).adapter_id


def read_inverter_telemetry(coordinator: GridIQCoordinator) -> InverterTelemetry:
    """Read normalized live electrical telemetry from the active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


def read_charger_telemetry(coordinator: GridIQCoordinator) -> ChargerTelemetry:
    """Read normalized live EV charger telemetry from the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


def _read_avail_state_str(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return stripped entity state string, or None when missing/unknown/unavailable."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None:
        return None
    raw = str(st.state).strip()
    if raw.lower() in ("unknown", "unavailable", ""):
        return None
    return raw


def _expected_limit_target(
    adapter: BaseInverterAdapter, hass: HomeAssistant, eid: str, raw_orig: Any
) -> tuple[float, float]:
    """Return (aligned_expected_value, tolerance) for a numeric charge/discharge limit entity."""
    st = hass.states.get(str(eid))
    unit = str((st.attributes if st else {}).get("unit_of_measurement") or "").strip().lower()
    tol = 5.0 if unit == "w" else 0.05
    expected = float(raw_orig)
    if hasattr(adapter, "_compute_aligned_number_target"):
        expected = float(adapter._compute_aligned_number_target(hass, str(eid), expected))
    return expected, tol


def has_grid_setpoint_readback(coordinator: GridIQCoordinator) -> bool:
    """Return True when active inverter exposes a readable Grid Setpoint entity."""
    adapter = get_active_inverter_adapter(coordinator)
    return bool(
        adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX
        and coordinator.config.get(CONF_GX_GRID_SETPOINT_ENTITY)
    )


def _record_inverter_intent_writes(
    coordinator: GridIQCoordinator, adapter: BaseInverterAdapter, intent: InverterIntent
) -> None:
    """Mark fields modified and persist last_written values before an active inverter write."""
    storage = coordinator.storage
    cfg = coordinator.config
    hass = coordinator.hass
    solax_method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )

    if intent.target_soc_pct is not None:
        storage.mark_inverter_field_modified("min_soc")
        if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
            storage.record_inverter_last_written(
                "min_soc", float(snap_victron_min_soc(float(intent.target_soc_pct)))
            )
        elif cfg.get(CONF_MIN_SOC_ENTITY) and hasattr(adapter, "_compute_aligned_number_target"):
            step = float(max(1, adapter.capabilities.min_soc_step_pct))
            clamped = (
                float(max(10, min(100, int(round(float(intent.target_soc_pct))))))
                if solax_method
                else float(intent.target_soc_pct)
            )
            aligned = adapter._compute_aligned_number_target(
                hass, str(cfg[CONF_MIN_SOC_ENTITY]), clamped, step_override=step
            )
            storage.record_inverter_last_written("min_soc", float(aligned))
        else:
            storage.record_inverter_last_written("min_soc", float(intent.target_soc_pct))

    if intent.intent == InverterIntentType.ISLAND_OFF_GRID:
        storage.mark_inverter_field_modified("vebus_mode")
        storage.record_inverter_last_written("vebus_mode", 2)
        storage.mark_inverter_field_modified("grid_setpoint")
        storage.record_inverter_last_written("grid_setpoint", 0.0)
        return

    if intent.intent not in (
        InverterIntentType.FORCE_CHARGE,
        InverterIntentType.FORCE_EXPORT,
        InverterIntentType.HOLD_BATTERY,
        InverterIntentType.SELF_USE,
    ):
        return

    storage.mark_inverter_field_modified("grid_setpoint")
    if intent.intent == InverterIntentType.FORCE_CHARGE:
        sp_w = max(0.0, float(intent.target_power_kw) * 1000.0) if intent.target_power_kw is not None else 0.0
    elif intent.intent == InverterIntentType.FORCE_EXPORT:
        sp_w = -max(0.0, float(intent.target_power_kw) * 1000.0) if intent.target_power_kw is not None else 0.0
    else:
        sp_w = 0.0
    if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
        storage.record_inverter_last_written("grid_setpoint", float(int(round(sp_w))))

    if solax_method == SOLAX_CTRL_MODE1:
        rc_mode_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        if rc_mode_eid:
            if intent.intent == InverterIntentType.SELF_USE:
                desired_key = "disabled"
            elif intent.intent == InverterIntentType.HOLD_BATTERY:
                desired_key = (
                    "no_discharge"
                    if resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS["no_discharge"])
                    else "battery_control"
                )
            elif intent.intent == InverterIntentType.FORCE_CHARGE:
                desired_key = "battery_control"
            else:
                desired_key = "grid_control"
            opt = resolve_select_option(hass, rc_mode_eid, _MODE1_OPTIONS[desired_key])
            storage.mark_inverter_field_modified("rc_mode")
            if opt:
                storage.record_inverter_last_written("rc_mode", opt)
        if intent.intent == InverterIntentType.SELF_USE and cfg.get(CONF_WORK_MODE_ENTITY):
            wm_opt = resolve_select_option(
                hass, str(cfg[CONF_WORK_MODE_ENTITY]), _WORK_MODE_OPTIONS["self_use"]
            )
            storage.mark_inverter_field_modified("work_mode")
            if wm_opt:
                storage.record_inverter_last_written("work_mode", wm_opt)
        return

    if solax_method == SOLAX_CTRL_SOFAR_PASSIVE:
        wm_eid = str(cfg.get(CONF_WORK_MODE_ENTITY) or "")
        if wm_eid:
            opt_key = "self_use" if intent.intent == InverterIntentType.SELF_USE else "passive"
            wm_opt = resolve_select_option(hass, wm_eid, _WORK_MODE_OPTIONS[opt_key])
            storage.mark_inverter_field_modified("work_mode")
            if wm_opt:
                storage.record_inverter_last_written("work_mode", wm_opt)
        return

    # Standard Work Mode / Generic HA adapters (always mark work_mode for legacy baseline contract)
    storage.mark_inverter_field_modified("work_mode")
    if cfg.get(CONF_WORK_MODE_ENTITY):
        wm_eid = str(cfg[CONF_WORK_MODE_ENTITY])
        wm_opt = None
        if hasattr(adapter, "_resolve_mode_option") and not solax_method:
            wm_opt = adapter._resolve_mode_option(hass, cfg, wm_eid, intent.intent)
        elif solax_method:
            key_map = {
                InverterIntentType.SELF_USE: "self_use",
                InverterIntentType.HOLD_BATTERY: "hold",
                InverterIntentType.FORCE_CHARGE: "force_charge",
                InverterIntentType.FORCE_EXPORT: "force_export",
            }
            wm_opt = resolve_select_option(
                hass, wm_eid, _WORK_MODE_OPTIONS[key_map.get(intent.intent, "self_use")]
            )
        if wm_opt:
            storage.record_inverter_last_written("work_mode", wm_opt)

    if intent.intent == InverterIntentType.FORCE_CHARGE and intent.target_power_kw and cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
        chg_eid = str(cfg[CONF_CHARGE_POWER_LIMIT_ENTITY])
        chg_st = hass.states.get(chg_eid)
        unit = str((chg_st.attributes if chg_st else {}).get("unit_of_measurement", "")).strip().lower()
        raw_val = None
        if unit == "w":
            raw_val = float(round(abs(intent.target_power_kw) * 1000.0))
        elif unit == "kw":
            raw_val = float(round(abs(intent.target_power_kw), 2))
        if raw_val is not None:
            if hasattr(adapter, "_compute_aligned_number_target"):
                raw_val = float(adapter._compute_aligned_number_target(hass, chg_eid, raw_val))
            storage.mark_inverter_field_modified("charge_limit")
            storage.record_inverter_last_written("charge_limit", raw_val)

    if intent.intent == InverterIntentType.FORCE_EXPORT and intent.target_power_kw and cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
        dis_eid = str(cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY])
        dis_st = hass.states.get(dis_eid)
        unit = str((dis_st.attributes if dis_st else {}).get("unit_of_measurement", "")).strip().lower()
        raw_val = None
        if unit == "w":
            raw_val = float(round(abs(intent.target_power_kw) * 1000.0))
        elif unit == "kw":
            raw_val = float(round(abs(intent.target_power_kw), 2))
        if raw_val is not None:
            if hasattr(adapter, "_compute_aligned_number_target"):
                raw_val = float(adapter._compute_aligned_number_target(hass, dis_eid, raw_val))
            storage.mark_inverter_field_modified("discharge_limit")
            storage.record_inverter_last_written("discharge_limit", raw_val)


def reconcile_inverter_baseline(
    coordinator: GridIQCoordinator,
    *,
    only_modified: bool = True,
    clear_resolved: bool = True,
) -> tuple[set[str], set[str], bool]:
    """Compare each tracked inverter field against original and last_written values.

    Returns (fields_to_rewrite, fields_offline, storage_changed).
    Clears fields that already match original or were manually changed by the user.
    """
    hass = coordinator.hass
    cfg = coordinator.config
    storage = coordinator.storage
    baseline = storage.get_inverter_baseline()
    adapter = get_active_inverter_adapter(coordinator)
    solax_method = (
        adapter._effective_control_method(cfg)
        if hasattr(adapter, "_effective_control_method")
        else ""
    )
    modified = storage.get_modified_inverter_fields()
    changed = False

    # SolaX Mode 1 RAM and Sofar Passive never write charge/discharge limits; drop any stale flags
    if solax_method in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE):
        for unused_lim in ("charge_limit", "discharge_limit"):
            if unused_lim in modified:
                storage.clear_inverter_field(unused_lim)
                modified.discard(unused_lim)
                changed = True

    def _tracked(field_name: str, orig_val: Any) -> bool:
        if only_modified:
            return field_name in modified
        return field_name in modified or orig_val is not None

    to_rewrite: set[str] = set()
    offline: set[str] = set()

    def _handle(field_name: str, status: str) -> None:
        nonlocal changed
        if status in ("clear_ok", "clear_user_changed"):
            if status == "clear_user_changed":
                _LOGGER.info(
                    "GridIQ restore (%s): leaving '%s' untouched because user changed it",
                    adapter.adapter_id,
                    field_name,
                )
            if clear_resolved:
                storage.clear_inverter_field(field_name)
                changed = True
        elif status == "offline":
            offline.add(field_name)
        else:
            to_rewrite.add(field_name)

    # 1. Minimum SoC
    orig_soc = baseline.get("original_min_soc_pct")
    min_soc_eid = (
        cfg.get(CONF_GX_MIN_SOC_ENTITY)
        if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX
        else cfg.get(CONF_MIN_SOC_ENTITY)
    )
    if _tracked("min_soc", orig_soc):
        if orig_soc is None or not min_soc_eid:
            if clear_resolved and "min_soc" in modified:
                storage.clear_inverter_field("min_soc")
                changed = True
        else:
            if adapter.adapter_id in (INVERTER_BACKEND_VICTRON_GX, INVERTER_BACKEND_MODBUS):
                exp_soc = float(snap_victron_min_soc(float(orig_soc)))
                cur_soc = adapter.read_min_soc(hass, cfg)
            elif solax_method:
                clamped = float(max(10, min(100, int(round(float(orig_soc))))))
                exp_soc = float(
                    adapter._compute_aligned_number_target(
                        hass, str(min_soc_eid), clamped, step_override=1.0
                    )
                )
                cur_soc = read_float(hass, str(min_soc_eid))
            else:
                step = float(max(1, adapter.capabilities.min_soc_step_pct))
                exp_soc = float(
                    adapter._compute_aligned_number_target(
                        hass, str(min_soc_eid), float(orig_soc), step_override=step
                    )
                )
                cur_soc = read_float(hass, str(min_soc_eid))
            lw_soc = storage.get_inverter_last_written("min_soc")
            _handle("min_soc", reconcile_baseline_field(cur_soc, exp_soc, lw_soc, tol=0.5))

    # 2. Charge & Discharge Power Limits (skipped on SolaX Mode 1 / Sofar Passive)
    if solax_method not in (SOLAX_CTRL_MODE1, SOLAX_CTRL_SOFAR_PASSIVE):
        for f_name, orig_key, conf_key in (
            ("charge_limit", "original_charge_limit", CONF_CHARGE_POWER_LIMIT_ENTITY),
            ("discharge_limit", "original_discharge_limit", CONF_DISCHARGE_POWER_LIMIT_ENTITY),
        ):
            orig_lim = baseline.get(orig_key)
            lim_eid = cfg.get(conf_key)
            if _tracked(f_name, orig_lim):
                if orig_lim is None or not lim_eid:
                    if clear_resolved and f_name in modified:
                        storage.clear_inverter_field(f_name)
                        changed = True
                else:
                    exp_lim, tol = _expected_limit_target(adapter, hass, str(lim_eid), orig_lim)
                    cur_lim = read_float(hass, str(lim_eid))
                    lw_lim = storage.get_inverter_last_written(f_name)
                    _handle(f_name, reconcile_baseline_field(cur_lim, exp_lim, lw_lim, tol=tol))

    # 3. Work Mode
    orig_wm = baseline.get("original_work_mode")
    wm_eid = cfg.get(CONF_WORK_MODE_ENTITY)
    if _tracked("work_mode", orig_wm):
        if orig_wm is None or not wm_eid:
            if clear_resolved and "work_mode" in modified:
                storage.clear_inverter_field("work_mode")
                changed = True
        else:
            cur_wm = _read_avail_state_str(hass, str(wm_eid))
            lw_wm = storage.get_inverter_last_written("work_mode")
            _handle("work_mode", reconcile_baseline_field(cur_wm, orig_wm, lw_wm, is_str=True))

    # 4. SolaX Mode 1 Remote Control Mode
    if solax_method == SOLAX_CTRL_MODE1 and "rc_mode" in modified:
        rc_eid = str(cfg.get(CONF_SOLAX_RC_MODE_ENTITY) or "")
        dis_opt = resolve_select_option(hass, rc_eid, _MODE1_OPTIONS["disabled"]) if rc_eid else None
        if not rc_eid or not dis_opt:
            if clear_resolved:
                storage.clear_inverter_field("rc_mode")
                changed = True
        else:
            cur_rc = _read_avail_state_str(hass, rc_eid)
            lw_rc = storage.get_inverter_last_written("rc_mode")
            _handle(
                "rc_mode",
                reconcile_baseline_field(cur_rc, dis_opt, lw_rc, is_str=True),
            )

    # 5. Grid Setpoint (only verifiable when adapter exposes a GX Grid Setpoint entity)
    if "grid_setpoint" in modified:
        if has_grid_setpoint_readback(coordinator):
            sp_eid = cfg.get(CONF_GX_GRID_SETPOINT_ENTITY)
            cur_sp = read_float(hass, str(sp_eid))
            lw_sp = storage.get_inverter_last_written("grid_setpoint")
            _handle("grid_setpoint", reconcile_baseline_field(cur_sp, 0.0, lw_sp, tol=5.0))
        else:
            to_rewrite.add("grid_setpoint")

    # 6. VE.Bus Mode (only when island mode is supported and a readback entity exists)
    if "vebus_mode" in modified:
        has_vb_rb = bool(
            adapter.capabilities.supports_island_mode
            and (cfg.get(CONF_GX_VEBUS_MODE_ENTITY) or cfg.get(CONF_GRID_SWITCH_POSITION))
        )
        if has_vb_rb:
            cur_vb = read_vebus_mode(coordinator)
            lw_vb = storage.get_inverter_last_written("vebus_mode")
            _handle(
                "vebus_mode",
                reconcile_baseline_field(cur_vb, VEBUS_ON_GRID, lw_vb, tol=0.1),
            )
        elif clear_resolved:
            storage.clear_inverter_field("vebus_mode")
            changed = True

    return to_rewrite, offline, changed


async def async_execute_inverter_intent(
    coordinator: GridIQCoordinator, intent: InverterIntent
) -> DispatchOutcome:
    """Execute an abstract InverterIntent via the active inverter adapter and mark fields before writing."""
    adapter = get_active_inverter_adapter(coordinator)
    _pre_record_inverter_intent(coordinator, adapter, intent)
    can_write = not (
        isinstance(adapter, BaseHAEntityInverterAdapter)
        and not adapter._has_any_control_entity(coordinator.config)
    )
    if can_write and intent.intent != InverterIntentType.SAFE_PARK:
        _record_inverter_intent_writes(coordinator, adapter, intent)
    outcome = await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )
    return outcome


async def async_execute_charger_intent(
    coordinator: GridIQCoordinator, intent: ChargerIntent
) -> DispatchOutcome:
    """Execute an abstract ChargerIntent via the active EV charger adapter and pre-record expectation."""
    adapter = get_active_charger_adapter(coordinator)
    _pre_record_charger_intent(coordinator, adapter, intent)
    return await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )


# ---------------------------------------------------------------------------
# Backwards-Compatible Low-Level Hardware Wrappers
# ---------------------------------------------------------------------------


def read_vebus_mode(coordinator: GridIQCoordinator) -> int | None:
    """Read live VE.Bus inverter switch position (1..4) when supported by active adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_mode"):
        return adapter.read_vebus_mode(coordinator.hass, coordinator.config)
    raw_pos = coordinator.get_str(CONF_GRID_SWITCH_POSITION, "")
    try:
        return int(float(raw_pos)) if raw_pos else None
    except ValueError:
        return None


def read_vebus_raw_state(coordinator: GridIQCoordinator) -> str:
    """Return raw diagnostic string for the inverter operating / VE.Bus mode."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_raw_state"):
        return str(adapter.read_vebus_raw_state(coordinator.hass, coordinator.config))
    return read_inverter_telemetry(coordinator).raw_mode


def read_evcs_display_control(coordinator: GridIQCoordinator) -> bool | None:
    """Read EV charger Display Lock state when supported by the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return None
    if hasattr(adapter, "read_display_control"):
        return adapter.read_display_control(coordinator.hass, coordinator.config)
    return adapter.read_telemetry(coordinator.hass, coordinator.config).display_lock_enabled


async def write_evcs_display_control(
    coordinator: GridIQCoordinator, enabled: bool
) -> bool:
    """Write EV charger Display Lock state via ChargerIntent."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return False
    outcome = await async_execute_charger_intent(
        coordinator,
        ChargerIntent(
            intent=ChargerIntentType.SET_DISPLAY_LOCK,
            display_enabled=bool(enabled),
        ),
    )
    return outcome.applied


async def write_ess_grid_setpoint(
    coordinator: GridIQCoordinator, target_export_kw: float
) -> bool:
    """Write ESS Grid Setpoint (+export_kw -> negative grid W) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_grid_setpoint"):
        signed_grid_w = float(-int(round(target_export_kw * 1000.0)))
        _record_expected_write(
            coordinator, CONF_GX_GRID_SETPOINT_ENTITY, signed_grid_w, adapter="inverter"
        )
        return await adapter.async_write_grid_setpoint(
            coordinator.hass, coordinator.config, signed_grid_w
        )

    if target_export_kw > 0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=float(target_export_kw),
        )
    elif target_export_kw < -0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=abs(float(target_export_kw)),
        )
    else:
        intent = InverterIntent(intent=InverterIntentType.SELF_USE)

    outcome = await async_execute_inverter_intent(coordinator, intent)
    return True if outcome.reason_code == "advisory_only" else outcome.applied


async def write_ess_min_soc(
    coordinator: GridIQCoordinator,
    snapped_soc_pct: int,
    *,
    record_last_written: bool = True,
) -> bool:
    """Write ESS Minimum SoC (%) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_min_soc"):
        expected_soc = float(snap_victron_min_soc(float(snapped_soc_pct)))
        if record_last_written:
            coordinator.storage.mark_inverter_field_modified("min_soc")
            coordinator.storage.record_inverter_last_written("min_soc", expected_soc)
        _record_expected_write(
            coordinator, CONF_GX_MIN_SOC_ENTITY, expected_soc, adapter="inverter"
        )
        return await adapter.async_write_min_soc(
            coordinator.hass, coordinator.config, expected_soc
        )

    min_soc_eid = coordinator.config.get(CONF_MIN_SOC_ENTITY)
    if not min_soc_eid or not isinstance(adapter, BaseHAEntityInverterAdapter):
        return True
    if record_last_written:
        coordinator.storage.mark_inverter_field_modified("min_soc")
        coordinator.storage.record_inverter_last_written("min_soc", float(snapped_soc_pct))
    _record_expected_write(
        coordinator, CONF_MIN_SOC_ENTITY, float(snapped_soc_pct), adapter="inverter"
    )
    ok, _ = await adapter._async_set_number(
        coordinator.hass,
        str(min_soc_eid),
        float(snapped_soc_pct),
        tolerance=0.5,
    )
    return ok


async def write_vebus_mode(
    coordinator: GridIQCoordinator,
    desired_mode: int,
    *,
    record_last_written: bool = True,
) -> bool:
    """Switch VE.Bus inverter mode (1=Charger, 2=Inverter, 3=On, 4=Off) when supported."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        return True
    if hasattr(adapter, "async_write_vebus_mode"):
        if record_last_written and int(desired_mode) != VEBUS_ON_GRID:
            coordinator.storage.mark_inverter_field_modified("vebus_mode")
            coordinator.storage.record_inverter_last_written("vebus_mode", int(desired_mode))
        _record_vebus_expected(coordinator, int(desired_mode))
        return await adapter.async_write_vebus_mode(
            coordinator.hass, coordinator.config, int(desired_mode)
        )
    return True
