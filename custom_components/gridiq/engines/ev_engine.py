"""Smart Multi-EV Charging Controller Engine for GridIQ."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import (
    ChargerIntent,
    ChargerIntentType,
    VehicleLocationState,
    VehiclePlugState,
)
from ..adapters.registry import resolve_vehicle_adapter
from ..adapters.vehicles.base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_CONTROL,
    CONF_VEHICLE_ID,
    CONF_VEHICLE_MAX_AMPS,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_PLUGGED_STATES,
    CONF_VEHICLE_REFRESH_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    CONF_VEHICLE_TRACKER_ENTITY,
    CONF_VEHICLE_UNPLUGGED_STATES,
    CONF_VEHICLE_WAKE_ENTITY,
)
from ..const import (
    CONF_OUTDOOR_TEMP,
    CONF_EV1_ADAPTER,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_PLUGGED_STATES,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_UNPLUGGED_STATES,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_ADAPTER,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_PLUGGED_STATES,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_UNPLUGGED_STATES,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_EXTRA_VEHICLES,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_WIRING_POSITION,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_SMART_SLOT_SENSOR,
    CONF_SMART_CHARGE_SWITCH,
    CONF_OFFPEAK_SCHEDULE,
    CONF_SMART_SLOT_CAP_HOURS,
    CONF_SMART_SLOT_PASSIVE_WALLBOX,
    CONF_SMART_SLOT_WHOLE_HOUSE,
    DEFAULT_EV_BOOST_AMPS,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    DEFAULT_EV_SOLAR_BUFFER_SOC,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_FLAT_EXPORT_GBP,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_SMART_SLOT_CAP_HOURS,
    DEFAULT_SMART_SLOT_PASSIVE_WALLBOX,
    DEFAULT_SMART_SLOT_WHOLE_HOUSE,
    EV_BACKEND_ADVISORY,
    EV_BACKEND_MYENERGI_ZAPPI,
    EV_BACKEND_OHME,
    EV_BACKEND_VICTRON_GX,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_SUPPLIER_SMART,
    EV_WIRING_AC_OUT,
    EV_WIRING_SEPARATE_SUPPLY,
    PHASE_SINGLE,
    PHASE_THREE,
    WEEKDAY_KEYS,
)
from .flexibility import get_active_power_up_event, resolve_session_import_cap_kwh
from .ev_planner import (
    build_ev_learning_summary,
    get_default_ev_plan_config,
    record_passive_ev_learning_sample,
    resolve_vehicle_capacity_and_profile,
    step_ev_calibration_machine,
)
from .helpers import evaluate_smart_slot_verification, get_offpeak_windows, get_supplier_smart_slots, normalize_hhmm
from .decision_timeline import record_decision_event, record_ev_transition
from .phase_assist import evaluate_islanded_ev_interlock, evaluate_phase_assist
from .inverter_adapter import (
    async_execute_charger_intent,
    get_active_inverter_adapter,
    read_grid_connection_mode,
    get_active_charger_adapter,
    read_charger_telemetry,
    read_inverter_telemetry,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VOLTAGE_V = 230.0
_PLUGIN_PASSIVE_WAIT_S = 15.0
_DETECTION_GRACE_S = 60.0
_POST_REFRESH_SETTLE_S = 5.0
_PLUGIN_HANDSHAKE_DURATION_S = 8.0
_PLUGIN_HANDSHAKE_WAKE_TIMEOUT_S = 20.0
_PLUGIN_HANDSHAKE_HOLD_S = 5.0
_PLUGIN_HANDSHAKE_POWER_KW = 0.30
_PLUGIN_HANDSHAKE_GRACE_S = 10.0
_PLUGIN_HANDSHAKE_MAX_ATTEMPTS = 2
_PLUGIN_HANDSHAKE_RETRY_NO_POWER_S = 120.0  # 2 min retry if car stayed asleep (<0.3 kW)
_PLUGIN_HANDSHAKE_RETRY_NO_SLOTS_S = 300.0  # 5 min retry if power confirmed but no upcoming dispatches (covers 3m BottlecapDave poll)


def _is_in_offpeak_window(coordinator: GridIQCoordinator, now_local: datetime) -> bool:
    """Return True if external off-peak sensor is ON or now_local falls inside a configured window."""
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE) and coordinator.is_on(CONF_OFFPEAK_SCHEDULE):
        return True

    windows = get_offpeak_windows(coordinator)
    if not windows:
        return False

    cur_mins = (now_local.hour * 60) + now_local.minute
    today_key = WEEKDAY_KEYS[now_local.weekday()]
    yesterday_key = WEEKDAY_KEYS[(now_local.weekday() - 1) % 7]

    for win in windows:
        if not isinstance(win, dict):
            continue
        try:
            sh, sm = map(int, normalize_hhmm(win.get("start")).split(":"))
            eh, em = map(int, normalize_hhmm(win.get("end")).split(":"))
        except (ValueError, TypeError, AttributeError):
            continue
        start_m = (sh * 60) + sm
        end_m = (eh * 60) + em
        days = [str(d).lower() for d in (win.get("days") or WEEKDAY_KEYS)]

        if start_m < end_m:
            if today_key in days and start_m <= cur_mins < end_m:
                return True
        elif start_m > end_m:
            if (today_key in days and cur_mins >= start_m) or (
                yesterday_key in days and cur_mins < end_m
            ):
                return True

    return False


def _get_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return mutable per-coordinator EV runtime state dictionary."""
    rt = getattr(coordinator, "_ev_runtime", None)
    if rt is None:
        rt = {
            "was_connected": False,
            "connected_since_mono": 0.0,
            "plugin_refresh_done": False,
            "refresh_in_progress": False,
            "last_refresh_iso": None,
            "last_refresh_reason": None,
            "last_tick_mono": 0.0,
            "session_kwh": 0.0,
            "session_solar_kwh": 0.0,
            "session_cost_gbp": 0.0,
            "solar_active": False,
            "smart_charge_paused": False,
        "smart_charge_pause_reason": "",
        "learn_start_soc": None,
        "learn_start_ts": None,
        "learn_grid_kwh": 0.0,
        "learn_veh_id": None,
        "learn_veh_name": None,
            "last_smart_window_id": None,
            "smart_used_seconds": 0.0,
            "last_smart_slot_active": None,
            "plugin_handshake_done": False,
            "plugin_handshake_in_progress": False,
            "plugin_handshake_grace_until": 0.0,
            "plugin_handshake_task": None,
            "plugin_handshake_result": "idle",
            "plugin_handshake_skip_reason": "",
            "plugin_handshake_skip_logged": False,
            "plugin_handshake_attempts": 0,
            "plugin_handshake_vehicle_id": None,
            "plugin_handshake_completed_mono": None,
            "plugin_handshake_last_power_confirmed": False,
            "last_detected_vehicle_id": None,
        }
        coordinator._ev_runtime = rt  # type: ignore[attr-defined]
    return rt


def _build_vehicle_slot_configs(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Build normalized per-vehicle config dicts from ev1/ev2 ConfigEntry keys."""
    cfg = coordinator.config
    specs = (
        (
            "ev1",
            CONF_EV1_ADAPTER,
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
            CONF_EV1_PLUGGED_STATES,
            CONF_EV1_UNPLUGGED_STATES,
            "ev1_target_soc",
            16,
        ),
        (
            "ev2",
            CONF_EV2_ADAPTER,
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
            CONF_EV2_PLUGGED_STATES,
            CONF_EV2_UNPLUGGED_STATES,
            "ev2_target_soc",
            32,
        ),
    )

    slot_configs: list[dict[str, Any]] = []
    for (
        vid,
        k_adapter,
        k_name,
        k_ctrl,
        k_plug,
        k_soc,
        k_trk,
        k_wake,
        k_ref,
        k_amps,
        k_plug_states,
        k_unplug_states,
        target_ctrl_key,
        default_amps,
    ) in specs:
        name = str(cfg.get(k_name) or "").strip()
        plug_eid = cfg.get(k_plug)
        soc_eid = cfg.get(k_soc)
        trk_eid = cfg.get(k_trk)

        if not any((name, plug_eid, soc_eid, trk_eid)):
            continue

        if not name:
            name = "Vehicle 1" if vid == "ev1" else "Vehicle 2"

        slot_configs.append(
            {
                CONF_VEHICLE_ID: vid,
                CONF_VEHICLE_ADAPTER: cfg.get(k_adapter),
                CONF_VEHICLE_NAME: name,
                CONF_VEHICLE_CONTROL: str(cfg.get(k_ctrl) or EV_CONTROL_GRIDIQ),
                CONF_VEHICLE_PLUGGED_ENTITY: plug_eid,
                CONF_VEHICLE_SOC_ENTITY: soc_eid,
                CONF_VEHICLE_TRACKER_ENTITY: trk_eid,
                CONF_VEHICLE_WAKE_ENTITY: cfg.get(k_wake),
                CONF_VEHICLE_REFRESH_ENTITY: cfg.get(k_ref),
                CONF_VEHICLE_MAX_AMPS: cfg.get(k_amps) or default_amps,
                CONF_VEHICLE_PLUGGED_STATES: cfg.get(k_plug_states),
                CONF_VEHICLE_UNPLUGGED_STATES: cfg.get(k_unplug_states),
                "_target_soc_pct": float(
                    coordinator.controls.get(target_ctrl_key, DEFAULT_EV_TARGET_SOC)
                ),
            }
        )

    extra_raw = cfg.get(CONF_EV_EXTRA_VEHICLES)
    if isinstance(extra_raw, list):
        for idx, item in enumerate(extra_raw, start=3):
            if not isinstance(item, dict):
                continue
            vid = str(item.get("id") or f"ev{idx}").strip().lower() or f"ev{idx}"
            name = str(item.get("name") or "").strip()
            plug_eid = item.get("plugged_entity")
            soc_eid = item.get("soc_entity")
            trk_eid = item.get("tracker_entity")
            if not any((name, plug_eid, soc_eid, trk_eid)):
                continue
            if not name:
                name = f"Vehicle {idx}"
            target_ctrl_key = f"{vid}_target_soc"
            slot_configs.append(
                {
                    CONF_VEHICLE_ID: vid,
                    CONF_VEHICLE_ADAPTER: item.get("adapter"),
                    CONF_VEHICLE_NAME: name,
                    CONF_VEHICLE_CONTROL: str(item.get("control") or EV_CONTROL_GRIDIQ),
                    CONF_VEHICLE_PLUGGED_ENTITY: plug_eid,
                    CONF_VEHICLE_SOC_ENTITY: soc_eid,
                    CONF_VEHICLE_TRACKER_ENTITY: trk_eid,
                    CONF_VEHICLE_WAKE_ENTITY: item.get("wake_entity"),
                    CONF_VEHICLE_REFRESH_ENTITY: item.get("refresh_entity"),
                    CONF_VEHICLE_MAX_AMPS: item.get("max_amps") or 32,
                    CONF_VEHICLE_PLUGGED_STATES: item.get("plugged_states"),
                    CONF_VEHICLE_UNPLUGGED_STATES: item.get("unplugged_states"),
                    "_target_soc_pct": float(
                        coordinator.controls.get(target_ctrl_key, DEFAULT_EV_TARGET_SOC)
                    ),
                }
            )

    return slot_configs


def read_vehicle_profiles(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Read live state of configured EV profiles and cache last-known SoC for sleeping vehicles."""
    vehicles: list[dict[str, Any]] = []
    now_iso = dt_util.now().replace(microsecond=0).isoformat()
    cache_dirty = False

    for veh_cfg in _build_vehicle_slot_configs(coordinator):
        adapter = resolve_vehicle_adapter(veh_cfg, coordinator.hass)
        tel = adapter.read_telemetry(
            coordinator.hass,
            veh_cfg,
            target_soc_pct=float(veh_cfg["_target_soc_pct"]),
        )

        if tel.plug_state == VehiclePlugState.PLUGGED:
            plugged_bool: bool | None = True
        elif tel.plug_state == VehiclePlugState.UNPLUGGED:
            plugged_bool = False
        else:
            plugged_bool = None

        if tel.location_state == VehicleLocationState.HOME:
            home_bool: bool | None = True
        elif tel.location_state == VehicleLocationState.AWAY:
            home_bool = False
        else:
            home_bool = None

        soc_eid = veh_cfg.get(CONF_VEHICLE_SOC_ENTITY)
        raw_soc_st = coordinator.hass.states.get(soc_eid) if soc_eid else None
        raw_soc_state = str(raw_soc_st.state).strip() if raw_soc_st is not None else None
        cached_soc_pct: float | None = None
        soc_updated_at: str | None = None
        soc_is_cached = False

        if tel.soc_pct is not None:
            cached_soc_pct = tel.soc_pct
            soc_updated_at = now_iso
            if coordinator.storage.update_vehicle_soc_cache(
                tel.vehicle_id, tel.soc_pct, now_iso
            ):
                cache_dirty = True
        else:
            cached = coordinator.storage.get_vehicle_cache(tel.vehicle_id)
            if cached and cached.get("soc_pct") is not None:
                try:
                    cached_soc_pct = round(float(cached["soc_pct"]), 1)
                    soc_updated_at = str(cached.get("updated_at") or "") or None
                    soc_is_cached = True
                except (TypeError, ValueError):
                    cached_soc_pct = None

        vehicles.append(
            {
                "id": tel.vehicle_id,
                "name": tel.name,
                "adapter_id": tel.adapter_id,
                "control": tel.control_mode,
                "max_amps": tel.max_amps,
                "plugged_in": plugged_bool,
                "plug_state": tel.plug_state.value,
                "raw_plug_state": tel.raw_plug_state,
                "plugged_changed_ts": tel.plug_last_changed_ts,
                "home": home_bool,
                "stale_away_veto": tel.stale_away_veto,
                "soc_pct": tel.soc_pct,
                "cached_soc_pct": cached_soc_pct,
                "soc_is_cached": soc_is_cached,
                "soc_updated_at": soc_updated_at,
                "has_soc_entity": bool(soc_eid),
                "raw_soc_state": raw_soc_state,
                "target_soc_pct": tel.target_soc_pct,
                "wake_entity": veh_cfg.get(CONF_VEHICLE_WAKE_ENTITY),
                "refresh_entity": veh_cfg.get(CONF_VEHICLE_REFRESH_ENTITY),
                "_cfg": veh_cfg,
                "_adapter": adapter,
            }
        )

    if cache_dirty:
        coordinator._ev_soc_cache_dirty = True  # type: ignore[attr-defined]
    return vehicles


async def async_refresh_ev_vehicles(
    coordinator: GridIQCoordinator,
    *,
    only_home: bool = False,
    reason: str = "manual",
) -> None:
    """Run per-vehicle wake and force-refresh choreography concurrently via vehicle adapters."""
    rt = _get_runtime(coordinator)
    if rt["refresh_in_progress"]:
        _LOGGER.debug("GridIQ EV vehicle refresh already in progress; skipping (%s)", reason)
        return

    vehicles = read_vehicle_profiles(coordinator)
    targets = [
        v
        for v in vehicles
        if (v.get("wake_entity") or v.get("refresh_entity"))
        and (not only_home or v.get("home") is not False)
    ]
    if not targets:
        _LOGGER.debug("GridIQ EV refresh (%s): no eligible vehicle wake/refresh buttons", reason)
        return

    rt["refresh_in_progress"] = True
    rt["last_refresh_reason"] = reason
    rt["last_refresh_iso"] = dt_util.now().isoformat()

    try:
        tasks = [
            veh["_adapter"].async_wake_and_refresh(
                coordinator.hass, veh["_cfg"], reason=reason
            )
            for veh in targets
        ]
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.sleep(_POST_REFRESH_SETTLE_S)
    finally:
        rt["refresh_in_progress"] = False

    await coordinator.async_run_ev_controller()


def _parse_supplier_dispatches(
    coordinator: GridIQCoordinator,
) -> tuple[bool, bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """Read optional supplier smart-slot sensor (Octopus IOG, EDF Smart Charge, or E.ON Next Home).

    Returns (has_sensor, slot_active, planned_dispatches, completed_dispatches), excluding Boost slots.
    """
    has_s, active, planned, completed, _ = get_supplier_smart_slots(coordinator)
    return has_s, active, planned, completed


def _count_upcoming_supplier_dispatches(
    coordinator: GridIQCoordinator,
    planned_dispatches: list[dict[str, Any]],
    now_local: datetime,
) -> int:
    """Count upcoming supplier smart-charging slots across both today and tomorrow.

    BottlecapDave's Octopus Energy `intelligent_dispatching` sensor populates `planned_dispatches`
    (and `next_start`/`next_end`) with all upcoming Octopus-allocated dispatches regardless of
    midnight rollover. Any slot ending in the future (today or tomorrow) counts as scheduled so
    GridIQ will NOT fire a duplicate handshake retry when Octopus allocated tomorrow's slots.
    """
    now_utc = dt_util.as_utc(now_local)
    upcoming = 0
    for slot in planned_dispatches:
        end_raw = slot.get("end")
        if not end_raw:
            continue
        end_dt = dt_util.parse_datetime(str(end_raw))
        if end_dt is None:
            # Conservatively treat unparseable planned slot as upcoming to prevent duplicate pulsing
            upcoming += 1
            continue
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=now_local.tzinfo)
        if dt_util.as_utc(end_dt) > now_utc:
            upcoming += 1

    if upcoming > 0:
        return upcoming

    # Secondary check: BottlecapDave also exposes next_start / next_end attributes
    eid = coordinator.get_entity_id(CONF_SMART_SLOT_SENSOR)
    st = coordinator.hass.states.get(eid) if eid else None
    attrs = (st.attributes or {}) if st is not None else {}
    for key in ("next_end", "next_start", "next_slot_start"):
        raw_ts = attrs.get(key)
        if not raw_ts:
            continue
        ts_dt = dt_util.parse_datetime(str(raw_ts))
        if ts_dt is not None:
            if ts_dt.tzinfo is None:
                ts_dt = ts_dt.replace(tzinfo=now_local.tzinfo)
            if dt_util.as_utc(ts_dt) > now_utc:
                return 1
    return 0


def _current_midday_window_id(now_local: datetime) -> str:
    """Return identifier for current midday-to-midday supplier allowance window."""
    anchor = now_local.date() if now_local.hour >= 12 else (now_local.date() - timedelta(days=1))
    return anchor.isoformat()


def _detect_vehicle(
    vehicles: list[dict[str, Any]],
    override: str,
    charger_connected: bool,
    connected_elapsed_s: float,
    refresh_in_progress: bool,
) -> tuple[dict[str, Any] | None, bool, bool, bool]:
    """Identify active vehicle.

    Returns (vehicle_dict_or_none, is_guest, detection_pending, inferred_single_home).
    """
    if not charger_connected:
        return None, False, False, False

    ov_norm = str(override or "Auto-Detect").strip()
    if ov_norm and ov_norm != "Auto-Detect":
        if ov_norm.lower() == "guest":
            return None, True, False, False
        for veh in vehicles:
            if veh["name"].lower() == ov_norm.lower():
                return veh, False, False, False

    # 1. Explicit plug sensor match
    plugged = [v for v in vehicles if v.get("plugged_in") is True]
    if len(plugged) == 1:
        return plugged[0], False, False, False

    if len(plugged) > 1:
        plugged.sort(key=lambda v: float(v.get("plugged_changed_ts") or 0.0), reverse=True)
        return plugged[0], False, refresh_in_progress, False

    # 2. Grace window while sleeping car integrations update or refresh completes
    any_has_plug_entity = any(
        v.get("_cfg", {}).get(CONF_VEHICLE_PLUGGED_ENTITY) for v in vehicles
    )
    if any_has_plug_entity and (
        refresh_in_progress or connected_elapsed_s < _DETECTION_GRACE_S
    ):
        return None, False, True, False

    # 3. Single-car-at-home inference when plug state is unknown/unconfigured (never overrides explicit UNPLUGGED)
    home_unknown = [
        v
        for v in vehicles
        if v.get("plugged_in") is None and v.get("home") is not False
    ]
    home_any = [v for v in vehicles if v.get("home") is not False]
    if len(home_unknown) == 1 and len(home_any) == 1:
        return home_unknown[0], False, False, True

    return None, True, False, False


async def _sync_supplier_smart_charge_switch(
    coordinator: GridIQCoordinator,
    should_pause: bool,
    *,
    pause_reason: str = "solar_excess",
) -> None:
    """Pause optional supplier Smart Charge switch (Octopus / EDF) when requested and restore afterward."""
    rt = _get_runtime(coordinator)
    sw_eid = coordinator.get_entity_id(CONF_SMART_CHARGE_SWITCH)
    if not sw_eid:
        rt["smart_charge_paused"] = False
        rt["smart_charge_pause_reason"] = ""
        return

    st = coordinator.hass.states.get(sw_eid)
    if st is None:
        return
    raw_st = str(st.state).strip().lower()
    if raw_st in ("unknown", "unavailable", ""):
        return
    is_on = raw_st == "on"

    if should_pause:
        if is_on and coordinator.hass.services.has_service("switch", "turn_off"):
            try:
                await coordinator.hass.services.async_call(
                    "switch", "turn_off", {"entity_id": sw_eid}, blocking=True
                )
                rt["smart_charge_paused"] = True
                rt["smart_charge_pause_reason"] = pause_reason
                _LOGGER.info(
                    "GridIQ EV: paused supplier Smart Charge (%s) for %s",
                    sw_eid,
                    pause_reason,
                )
            except Exception as err:
                _LOGGER.warning("GridIQ failed pausing supplier Smart Charge %s: %s", sw_eid, err)
        elif rt.get("smart_charge_paused"):
            rt["smart_charge_pause_reason"] = pause_reason
    elif rt.get("smart_charge_paused"):
        if not is_on and coordinator.hass.services.has_service("switch", "turn_on"):
            try:
                await coordinator.hass.services.async_call(
                    "switch", "turn_on", {"entity_id": sw_eid}, blocking=True
                )
                _LOGGER.info("GridIQ EV: restored supplier Smart Charge (%s)", sw_eid)
            except Exception as err:
                _LOGGER.warning("GridIQ failed restoring supplier Smart Charge %s: %s", sw_eid, err)
        rt["smart_charge_paused"] = False
        rt["smart_charge_pause_reason"] = ""



def is_ev_handshake_active(coordinator: GridIQCoordinator) -> bool:
    """Return True while the 8s EV plug-in handshake (or post-stop decay grace) is active."""
    rt = getattr(coordinator, "_ev_runtime", None)
    if not isinstance(rt, dict):
        return False
    if rt.get("plugin_handshake_in_progress"):
        return True
    return time.monotonic() < float(rt.get("plugin_handshake_grace_until") or 0.0)


async def async_run_plugin_handshake(
    coordinator: GridIQCoordinator,
    *,
    low_amps: int,
    restore_amps: int,
    supports_current_modulation: bool,
    duration_s: float | None = None,
    wake_timeout_s: float = _PLUGIN_HANDSHAKE_WAKE_TIMEOUT_S,
    hold_s: float = _PLUGIN_HANDSHAKE_HOLD_S,
    poll_interval_s: float = 1.0,
) -> None:
    """Run a power-confirmed low-amp AC handshake pulse on plug-in so supplier-smart EVs register cleanly.

    Forces Manual mode + 6A current limit (bypassing cooldown) + switch ON, waits up to `wake_timeout_s`
    (default 20s) for live AC power flow (>=0.30 kW or charging status) so sleeping EVs close contactors,
    holds for `hold_s` (5s) of confirmed flow, then commands STOP and restores `restore_amps`.
    """
    rt = _get_runtime(coordinator)
    rt["plugin_handshake_in_progress"] = True
    rt["plugin_handshake_result"] = "running"
    rt["plugin_handshake_skip_reason"] = ""
    _LOGGER.info(
        "GridIQ EV: starting supplier-smart plug-in handshake at %dA (wake<=%.0fs, hold %.0fs, restore %dA)",
        low_amps,
        wake_timeout_s if duration_s is None else duration_s,
        hold_s,
        restore_amps,
    )
    power_confirmed = False
    peak_kw = 0.0
    try:
        await async_execute_charger_intent(
            coordinator,
            ChargerIntent(
                intent=ChargerIntentType.START,
                target_amps=low_amps,
                manage_mode_manual=True,
                bypass_cooldown=True,
                force_switch_write=True,
                reason=f"Supplier-smart EV plug-in handshake at {low_amps}A",
            ),
        )
        if duration_s is not None:
            if duration_s > 0:
                await asyncio.sleep(duration_s)
            tel = read_charger_telemetry(coordinator)
            peak_kw = max(peak_kw, float(tel.power_kw or 0.0))
            power_confirmed = bool(peak_kw >= _PLUGIN_HANDSHAKE_POWER_KW or tel.charging)
            rt["plugin_handshake_result"] = "confirmed_power" if power_confirmed else "fixed_pulse_complete"
        else:
            deadline = time.monotonic() + max(1.0, float(wake_timeout_s))
            step = max(0.05, float(poll_interval_s))
            while time.monotonic() < deadline:
                tel = read_charger_telemetry(coordinator)
                peak_kw = max(peak_kw, float(tel.power_kw or 0.0))
                if peak_kw >= _PLUGIN_HANDSHAKE_POWER_KW or tel.charging:
                    power_confirmed = True
                    _LOGGER.info(
                        "GridIQ EV: handshake power confirmed (%.2f kW, status=%s) — holding %.0fs",
                        peak_kw,
                        tel.raw_status,
                        hold_s,
                    )
                    if hold_s > 0:
                        await asyncio.sleep(hold_s)
                    break
                await asyncio.sleep(min(step, max(0.05, deadline - time.monotonic())))
            rt["plugin_handshake_result"] = (
                f"confirmed_power ({peak_kw:.1f} kW)"
                if power_confirmed
                else f"timeout_no_power ({int(round(wake_timeout_s))}s)"
            )
    except asyncio.CancelledError:
        rt["plugin_handshake_result"] = "cancelled"
        _LOGGER.debug("GridIQ EV: plug-in handshake cancelled")
        raise
    except Exception as err:  # noqa: BLE001
        rt["plugin_handshake_result"] = f"error: {err}"
        _LOGGER.warning("GridIQ EV: plug-in handshake pulse error: %s", err)
    finally:
        try:
            await async_execute_charger_intent(
                coordinator,
                ChargerIntent(
                    intent=ChargerIntentType.STOP,
                    target_amps=0,
                    manage_mode_manual=True,
                    bypass_cooldown=True,
                    force_switch_write=True,
                    reason="Plug-in handshake complete — holding charger off until smart slot",
                ),
            )
            if supports_current_modulation and restore_amps >= low_amps:
                await async_execute_charger_intent(
                    coordinator,
                    ChargerIntent(
                        intent=ChargerIntentType.SET_CURRENT,
                        target_amps=restore_amps,
                        manage_mode_manual=False,
                        bypass_cooldown=True,
                        reason=f"Restoring EV charger current limit to {restore_amps}A after plug-in handshake",
                    ),
                )
        except Exception as restore_err:  # noqa: BLE001
            _LOGGER.warning("GridIQ EV: plug-in handshake restore error: %s", restore_err)

        rt["plugin_handshake_in_progress"] = False
        rt["plugin_handshake_last_power_confirmed"] = bool(power_confirmed)
        rt["plugin_handshake_completed_mono"] = time.monotonic()
        rt["plugin_handshake_grace_until"] = rt["plugin_handshake_completed_mono"] + _PLUGIN_HANDSHAKE_GRACE_S
        rt["plugin_handshake_task"] = None
        if hasattr(coordinator, "_ev_last_power_active"):
            coordinator._ev_last_power_active = False
        if hasattr(coordinator, "_ev_last_power_kw"):
            coordinator._ev_last_power_kw = 0.0
        _LOGGER.info(
            "GridIQ EV: plug-in handshake complete (%s) — charger held OFF and armed at %dA",
            rt.get("plugin_handshake_result", "done"),
            restore_amps,
        )


async def async_run_ev_controller(
    coordinator: GridIQCoordinator,
    *,
    trigger_dispatcher_on_slot_change: bool = True,
) -> dict[str, Any]:
    """Evaluate EV presence, geofence veto, solar/tariff rules, phase headroom, and adapter intents."""
    if getattr(coordinator, "commissioning_active", False):
        _LOGGER.debug("GridIQ EV controller paused while hardware commissioning test is active")
        return dict(coordinator.data.get("ev_status_attrs") or {})
    cfg = coordinator.config
    rt = _get_runtime(coordinator)
    now_local = dt_util.now()
    now_mono = time.monotonic()

    charger_adapter = get_active_charger_adapter(coordinator)
    charger_caps = charger_adapter.capabilities
    ev_backend = str(cfg.get(CONF_EV_CHARGER_BACKEND) or charger_adapter.adapter_id or EV_BACKEND_VICTRON_GX)
    wiring_pos = str(cfg.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
    is_separate_supply = wiring_pos == EV_WIRING_SEPARATE_SUPPLY
    ev_phase_mode = str(cfg.get(CONF_EV_PHASE_MODE) or PHASE_THREE)
    ev_phases = 1 if ev_phase_mode == PHASE_SINGLE else 3

    charger_min_amps = max(DEFAULT_EV_MIN_AMPS, charger_caps.min_amps)
    charger_max_amps = min(DEFAULT_EV_MAX_AMPS, charger_caps.max_amps)

    ev_auto_enabled = bool(coordinator.controls.get("ev_automation_enable", True))
    allow_supplier_solar = bool(coordinator.controls.get("ev_allow_smart_tariff_solar", True))
    pause_supplier_for_export_opt = bool(coordinator.controls.get("ev_pause_supplier_for_export", False))
    ev_mode = str(coordinator.controls.get("ev_mode") or "Auto")
    vehicle_override = str(coordinator.controls.get("ev_vehicle_override") or "Auto-Detect")

    boost_amps = max(
        charger_min_amps,
        min(
            charger_max_amps,
            int(round(float(coordinator.controls.get("ev_boost_amps", DEFAULT_EV_BOOST_AMPS)))),
        ),
    )
    solar_buffer_soc = float(coordinator.controls.get("ev_solar_buffer_soc", DEFAULT_EV_SOLAR_BUFFER_SOC))
    free_energy_cap_kwh = max(0.0, float(coordinator.controls.get("free_energy_cap", 0.0)))

    # Supplier-agnostic tariff settings (safe defaults for existing configs)
    smart_slot_cap_hours = max(
        0.0,
        float(cfg.get(CONF_SMART_SLOT_CAP_HOURS, DEFAULT_SMART_SLOT_CAP_HOURS)),
    )
    smart_slot_whole_house = bool(
        cfg.get(CONF_SMART_SLOT_WHOLE_HOUSE, DEFAULT_SMART_SLOT_WHOLE_HOUSE)
    )
    smart_slot_passive_wallbox = bool(
        cfg.get(CONF_SMART_SLOT_PASSIVE_WALLBOX, DEFAULT_SMART_SLOT_PASSIVE_WALLBOX)
    )

    # 1. Normalized Live Charger & Inverter Telemetry via Active Adapters
    charger_tel = read_charger_telemetry(coordinator)
    inv_tel = read_inverter_telemetry(coordinator)

    ev_power_kw = charger_tel.power_kw
    ev_phase_map = dict(charger_tel.phase_powers_kw)
    charger_raw_status = charger_tel.raw_status
    charger_connected = charger_tel.connected
    charger_charging = charger_tel.charging
    actual_limit_a = charger_tel.current_limit_a

    disp_live = charger_tel.display_lock_enabled
    if disp_live is None:
        disp_live = bool(coordinator.controls.get("ev_display_control", True))

    # 2. Session Transitions & Energy / Cost Integration
    dt_s = 0.0
    if rt["last_tick_mono"] > 0:
        dt_s = max(0.0, min(300.0, now_mono - rt["last_tick_mono"]))
    rt["last_tick_mono"] = now_mono

    if charger_connected and not rt["was_connected"]:
        rt["connected_since_mono"] = now_mono
        rt["plugin_refresh_done"] = False
        rt["plugin_handshake_done"] = False
        rt["plugin_handshake_result"] = "pending"
        rt["plugin_handshake_skip_reason"] = ""
        rt["plugin_handshake_skip_logged"] = False
        rt["plugin_handshake_attempts"] = 0
        rt["plugin_handshake_vehicle_id"] = None
        rt["plugin_handshake_completed_mono"] = None
        rt["plugin_handshake_last_power_confirmed"] = False
        rt["last_detected_vehicle_id"] = None
        rt["session_kwh"] = 0.0
        rt["session_solar_kwh"] = 0.0
        rt["session_cost_gbp"] = 0.0
        rt["learn_start_soc"] = None
        rt["learn_start_ts"] = None
        rt["learn_grid_kwh"] = 0.0
    elif not charger_connected:
        raw_dis = str(charger_raw_status or "").strip().lower()
        explicit_unplug = any(tok in raw_dis for tok in ("disconnect", "unplug", "no vehicle", "no car"))
        if rt.get("plugin_handshake_in_progress") and not explicit_unplug:
            # Ignore momentary unknown/unavailable EVCS status flicker while handshake contactors close
            charger_connected = True
        else:
            rt["connected_since_mono"] = 0.0
            rt["plugin_refresh_done"] = False
            rt["plugin_handshake_done"] = False
            rt["plugin_handshake_result"] = "idle"
            rt["plugin_handshake_skip_reason"] = ""
            rt["plugin_handshake_skip_logged"] = False
            rt["plugin_handshake_attempts"] = 0
            rt["plugin_handshake_vehicle_id"] = None
            rt["plugin_handshake_completed_mono"] = None
            rt["plugin_handshake_last_power_confirmed"] = False
            if rt.get("last_detected_vehicle_id") == "guest":
                g_cfg = coordinator.storage.get_ev_plan_config("guest")
                if g_cfg.get("ready_by_mode") == "date":
                    g_cfg["ready_by_mode"] = "flexible"
                    g_cfg["ready_by_date"] = None
                    coordinator.storage.set_ev_plan_config("guest", g_cfg)
                    coordinator._ev_soc_cache_dirty = True  # type: ignore[attr-defined]
            rt["last_detected_vehicle_id"] = None
            rt["solar_active"] = False
            hs_task = rt.get("plugin_handshake_task")
            if hs_task is not None and not hs_task.done():
                hs_task.cancel()
                rt["plugin_handshake_task"] = None
    rt["was_connected"] = charger_connected

    connected_elapsed_s = (
        max(0.0, now_mono - rt["connected_since_mono"])
        if charger_connected and rt["connected_since_mono"] > 0
        else 0.0
    )

    import_rate_gbp = float(coordinator.data.get("active_import_rate_gbp") or 0.0)
    export_rate_gbp = float(
        coordinator.data.get("active_export_rate_gbp")
        if coordinator.data.get("active_export_rate_gbp") is not None
        else coordinator.controls.get("flat_export_price", DEFAULT_FLAT_EXPORT_GBP)
    )
    offpeak_rate_gbp = float(
        coordinator.controls.get("offpeak_buy_price", DEFAULT_OFFPEAK_BUY_GBP)
    )
    current_export_rate_p = round(export_rate_gbp * 100.0, 2)
    offpeak_buy_rate_p = round(offpeak_rate_gbp * 100.0, 2)
    solar_profitable = export_rate_gbp <= (offpeak_rate_gbp + 0.002)

    batt_soc = inv_tel.battery_soc_pct
    pv_kw = max(0.0, inv_tel.pv_power_kw)
    home_kw = max(0.0, inv_tel.home_power_kw)

    if charger_connected and ev_power_kw > 0.05 and dt_s > 0:
        d_kwh = (ev_power_kw * dt_s) / 3600.0
        rt["session_kwh"] += d_kwh
        if is_separate_supply:
            solar_frac = 0.0
        else:
            non_ev_home = max(0.0, home_kw - ev_power_kw) if wiring_pos == EV_WIRING_AC_OUT else home_kw
            solar_avail = max(0.0, pv_kw - non_ev_home)
            solar_frac = min(1.0, solar_avail / max(0.05, ev_power_kw))
        rt["session_solar_kwh"] += d_kwh * solar_frac
        grid_frac = max(0.0, 1.0 - solar_frac)
        rt["session_cost_gbp"] += d_kwh * grid_frac * max(0.0, import_rate_gbp)

    session_kwh = (
        charger_tel.session_kwh
        if charger_tel.session_kwh is not None
        else rt["session_kwh"]
    )
    session_solar_pct = (
        min(100.0, (rt["session_solar_kwh"] / max(0.01, rt["session_kwh"])) * 100.0)
        if rt["session_kwh"] > 0.02
        else 0.0
    )

    # 3. Vehicle Profiles + Geofence Veto + One-Shot Plug-In Wake/Refresh Trigger
    vehicles = read_vehicle_profiles(coordinator)
    plugged_valid = [v for v in vehicles if v.get("plugged_in") is True]

    if (
        charger_connected
        and vehicle_override == "Auto-Detect"
        and not rt["plugin_refresh_done"]
        and not rt["refresh_in_progress"]
        and connected_elapsed_s >= _PLUGIN_PASSIVE_WAIT_S
        and len(plugged_valid) != 1
    ):
        has_refreshable_home = any(
            (v.get("wake_entity") or v.get("refresh_entity")) and v.get("home") is not False
            for v in vehicles
        )
        rt["plugin_refresh_done"] = True
        if has_refreshable_home:
            _LOGGER.info(
                "GridIQ EV: plug-in identification unresolved (%d vehicles matched after %.0fs); triggering one-shot wake/refresh for home EVs",
                len(plugged_valid),
                connected_elapsed_s,
            )
            coordinator.hass.async_create_task(
                async_refresh_ev_vehicles(coordinator, only_home=True, reason="plug_in")
            )

    detected_veh, is_guest, detection_pending, inferred_single_home = _detect_vehicle(
        vehicles,
        vehicle_override,
        charger_connected,
        connected_elapsed_s,
        rt["refresh_in_progress"],
    )

    # 4. Supplier Smart-Slot Sensor, Passive Wallbox Detection & Allowance Cap
    has_slot_sensor, sensor_slot_active, planned_dispatches, completed_dispatches = (
        _parse_supplier_dispatches(coordinator)
    )
    in_offpeak = _is_in_offpeak_window(coordinator, now_local)
    active_flex_up = get_active_power_up_event(
        coordinator, now=now_local.replace(tzinfo=None, microsecond=0)
    )
    free_cal_eid = coordinator.get_entity_id(CONF_FREE_ENERGY_CALENDAR)
    free_energy_active = bool(
        active_flex_up is not None
        or (free_cal_eid and coordinator.get_str(CONF_FREE_ENERGY_CALENDAR, "").lower() == "on")
    )
    effective_free_cap_kwh = resolve_session_import_cap_kwh(
        active_flex_up, free_energy_cap_kwh
    )
    free_session_grid_kwh = float(
        coordinator.data.get("free_energy_session_grid_kwh") or 0.0
    )
    free_cap_reached = bool(
        free_energy_active
        and effective_free_cap_kwh > 0.0
        and free_session_grid_kwh >= effective_free_cap_kwh
    )

    veh_control = detected_veh["control"] if detected_veh else EV_CONTROL_GRIDIQ
    is_supplier_managed_veh = veh_control == EV_CONTROL_SUPPLIER_SMART

    # Passive wallbox mode: supplier-managed EV on a tariff with no HA slot sensor (e.g. E.ON Next Drive Smart)
    passive_wallbox_eligible = bool(
        charger_connected
        and is_supplier_managed_veh
        and not has_slot_sensor
        and smart_slot_passive_wallbox
    )
    passive_slot_active = bool(
        passive_wallbox_eligible
        and charger_charging
        and not in_offpeak
        and not free_energy_active
        and not rt["solar_active"]
        and ev_mode == "Auto"
    )

    smart_slot_active = bool(sensor_slot_active or passive_slot_active)

    win_id = _current_midday_window_id(now_local)
    if rt["last_smart_window_id"] != win_id:
        rt["last_smart_window_id"] = win_id
        rt["smart_used_seconds"] = 0.0
    if smart_slot_active and charger_charging and dt_s > 0:
        rt["smart_used_seconds"] += dt_s

    smart_used_hours = round(rt["smart_used_seconds"] / 3600.0, 2)
    smart_cap_enabled = smart_slot_cap_hours > 0.0
    smart_cap_reached = bool(smart_cap_enabled and smart_used_hours >= smart_slot_cap_hours)

    # 5. Brand-Agnostic Whole-Home PhaseAssist (Sole Per-Phase EV Overload Controller)
    if inv_tel.load_phases_kw:
        house_phases = {
            ph: abs(float(val)) for ph, val in inv_tel.load_phases_kw.items()
        }
    else:
        house_phases = {"L1": abs(home_kw)}

    max_non_ev_phase_kw = 0.0
    max_total_phase_kw = 0.0
    for ph, h_kw in house_phases.items():
        e_kw = 0.0 if is_separate_supply else ev_phase_map.get(ph, 0.0)
        tot_kw = max(h_kw, e_kw) if wiring_pos == EV_WIRING_AC_OUT else (h_kw + e_kw)
        non_ev_kw = max(0.0, tot_kw - e_kw)
        max_non_ev_phase_kw = max(max_non_ev_phase_kw, non_ev_kw)
        max_total_phase_kw = max(max_total_phase_kw, tot_kw)

    inv_adapter = get_active_inverter_adapter(coordinator)
    inv_caps = inv_adapter.effective_capabilities(coordinator.config)
    pa_ev = evaluate_phase_assist(
        coordinator,
        inv_tel,
        caps=inv_caps,
        ev_power_kw=0.0 if is_separate_supply else ev_power_kw,
        ev_phase_map={} if is_separate_supply else ev_phase_map,
        max_charge_rate_kw=float(coordinator.controls.get("max_charge_rate", 20.0)),
    )
    # Effective per-phase soft ceiling from PhaseAssist (bypassed for Separate Supply independent fuses)
    sep_fuse_a = int(cfg.get("ev_separate_fuse_amps") or 0) if is_separate_supply else 0
    pa_limits_kw = (
        [(sep_fuse_a * _VOLTAGE_V) / 1000.0] if sep_fuse_a > 0 else []
    ) if is_separate_supply else [
        lim
        for lim in (
            pa_ev.fuse_soft_phase_kw,
            pa_ev.passthrough_soft_phase_kw if wiring_pos == EV_WIRING_AC_OUT else None,
        )
        if lim is not None and lim > 0.0
    ]
    effective_phase_limit_kw: float | None = min(pa_limits_kw) if pa_limits_kw else None
    if is_separate_supply:
        phase_guard_max_amps: int | None = sep_fuse_a if sep_fuse_a > 0 else None
    else:
        phase_guard_max_amps = (
            int(pa_ev.tier2_ev_max_amps)
            if (pa_ev.enabled and pa_ev.tier2_ev_max_amps is not None)
            else None
        )

    # 6. Charging Decision Engine
    veh_max_amps = (
        min(charger_max_amps, int(detected_veh["max_amps"]))
        if detected_veh
        else charger_max_amps
    )
    veh_soc = detected_veh["soc_pct"] if detected_veh else None
    veh_target_soc = (
        float(detected_veh["target_soc_pct"]) if detected_veh else DEFAULT_EV_TARGET_SOC
    )
    soc_reached = veh_soc is not None and veh_soc >= veh_target_soc

    # Excess solar calculation with 2% battery buffer hysteresis
    non_ev_total_kw = (
        max(0.0, home_kw - ev_power_kw) if wiring_pos == EV_WIRING_AC_OUT else home_kw
    )
    surplus_solar_kw = max(0.0, pv_kw - non_ev_total_kw)
    min_solar_kw = (charger_min_amps * _VOLTAGE_V * ev_phases) / 1000.0
    buf_threshold = (solar_buffer_soc - 2.0) if rt["solar_active"] else solar_buffer_soc
    solar_ready = (
        (not is_separate_supply)
        and batt_soc is not None
        and batt_soc >= buf_threshold
        and surplus_solar_kw >= (min_solar_kw * 0.9)
    )
    solar_amps = int((surplus_solar_kw * 1000.0) / (_VOLTAGE_V * ev_phases))
    if not charger_caps.supports_current_modulation:
        solar_amps = veh_max_amps

    should_charge = False
    desired_amps = 0
    manage_mode_manual = True
    pause_supplier_for_solar = False
    pause_supplier_for_export = False
    passive_standby = False
    status_label = "Disconnected"
    reason = "No vehicle connected to EV charger."

    # Optional (opt-in): pause Octopus / EDF Smart Charge switch during sunny daytime surplus
    # when exporting direct solar beats overnight off-peak by the user's configured profit margin.
    # Direct PV -> Grid now vs Grid -> EV tonight never cycles the house battery (inverter & EV
    # charger efficiencies cancel on both sides), so break-even is purely R_export > R_offpeak,
    # gated by the user's arbitrage_margin % (min 0.2p anti-flap deadband) and genuine surplus PV.
    has_smart_switch = bool(coordinator.get_entity_id(CONF_SMART_CHARGE_SWITCH))
    already_export_paused = bool(
        rt.get("smart_charge_paused") and rt.get("smart_charge_pause_reason") == "solar_export"
    )
    margin_pct = max(0.0, float(coordinator.controls.get("arbitrage_margin", 10.0) or 0.0))
    export_hurdle_p = (
        offpeak_buy_rate_p
        if already_export_paused
        else (offpeak_buy_rate_p + max(0.2, abs(offpeak_buy_rate_p) * (margin_pct / 100.0)))
    )
    export_beats_offpeak = (
        not solar_profitable
        and current_export_rate_p > export_hurdle_p
    )
    pv_export_active = surplus_solar_kw >= (0.2 if already_export_paused else 0.5)
    export_pause_eligible = bool(
        pause_supplier_for_export_opt
        and ev_auto_enabled
        and has_smart_switch
        and ev_mode == "Auto"
        and not in_offpeak
        and not free_energy_active
        and export_beats_offpeak
        and pv_export_active
        and (
            sensor_slot_active
            or already_export_paused
            or (charger_charging and (is_supplier_managed_veh or ev_backend == EV_BACKEND_ADVISORY))
        )
    )

    if not ev_auto_enabled:
        status_label = "Manual (Paused)"
        reason = "EV Automation is OFF — manual charger app and display control active."
        manage_mode_manual = False
    elif not charger_connected:
        status_label = "Disconnected"
        reason = "Plug in a vehicle to begin automatic identification and scheduling."
        manage_mode_manual = False
    elif (not is_separate_supply) and bool(coordinator.data.get("grid_outage_active", False)):
        should_charge = False
        desired_amps = 0
        passive_standby = False
        status_label = "Paused (Grid Outage)"
        reason = "Utility grid outage active — pausing EV charging to protect home backup battery."
    elif (not is_separate_supply) and free_cap_reached:
        status_label = "Free Cap Reached"
        cap_lbl = active_flex_up.label if (active_flex_up is not None and active_flex_up.label) else "Shared Free Energy"
        reason = f"{cap_lbl} cap ({effective_free_cap_kwh:.1f} kWh) reached — charging stopped."
    elif ev_mode == "Hold / Stop":
        status_label = "Held (Manual)"
        reason = "EV Charge Mode set to Hold / Stop."
    elif ev_mode == "Boost Now":
        should_charge = True
        desired_amps = min(boost_amps, veh_max_amps)
        status_label = "Boost Charging"
        reason = (
            f"Boost Now active at {desired_amps}A "
            f"({(desired_amps * _VOLTAGE_V * ev_phases / 1000.0):.1f} kW)."
        )
    elif soc_reached:
        status_label = "Target SoC Reached"
        reason = f"{detected_veh['name']} reached {veh_soc:.0f}% (target {veh_target_soc:.0f}%)."
    elif detection_pending and not sensor_slot_active:
        status_label = "Identifying Vehicle"
        reason = (
            "Refreshing home vehicle telemetry to confirm which car is plugged in."
            if rt["refresh_in_progress"]
            else "Waiting for plugged-in vehicle telemetry to report."
        )
    elif ev_mode == "Solar Excess":
        if is_separate_supply:
            rt["solar_active"] = False
            status_label = "Independent Supply (No Solar)"
            reason = "Charger sits on a separate supply/meter and cannot draw behind-the-meter house solar."
        elif solar_ready:
            rt["solar_active"] = True
            should_charge = True
            desired_amps = max(charger_min_amps, min(veh_max_amps, solar_amps))
            pause_supplier_for_solar = is_supplier_managed_veh and allow_supplier_solar
            status_label = "Solar Excess Charging"
            reason = (
                f"Charging from {surplus_solar_kw:.1f} kW surplus PV "
                f"(house battery {batt_soc:.0f}% ≥ {solar_buffer_soc:.0f}%)."
            )
        else:
            rt["solar_active"] = False
            status_label = "Waiting for Solar"
            batt_txt = f"now {batt_soc:.0f}%" if batt_soc is not None else "unavailable"
            reason = (
                f"Need battery ≥ {solar_buffer_soc:.0f}% ({batt_txt}) "
                f"and ≥ {min_solar_kw:.1f} kW surplus PV."
            )
    else:
        # Auto Mode
        if is_supplier_managed_veh:
            if free_energy_active:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Free Energy Charging"
                reason = "Free Energy session active."
            elif export_pause_eligible:
                should_charge = False
                pause_supplier_for_export = True
                status_label = "Export Priority (Smart Charge Paused)"
                reason = (
                    f"Opt-in high-export pause: export ({current_export_rate_p:.1f}p) > "
                    f"off-peak hurdle ({export_hurdle_p:.1f}p) with {surplus_solar_kw:.1f} kW surplus PV — "
                    "pausing supplier Smart Charge until export/surplus drops or off-peak begins."
                )
            elif sensor_slot_active and not smart_cap_reached:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Smart Slot Active"
                cap_txt = (
                    f" ({smart_used_hours:.1f}/{smart_slot_cap_hours:.0f}h used)"
                    if smart_cap_enabled
                    else ""
                )
                reason = f"Supplier smart charging slot active{cap_txt}."
            elif in_offpeak:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Off-Peak Charging"
                reason = "Standard off-peak window active."
            elif allow_supplier_solar and solar_profitable and solar_ready:
                rt["solar_active"] = True
                should_charge = True
                desired_amps = max(charger_min_amps, min(veh_max_amps, solar_amps))
                pause_supplier_for_solar = True
                status_label = "Solar Excess"
                reason = (
                    f"Export ({current_export_rate_p:.1f}p) ≤ Off-Peak ({offpeak_buy_rate_p:.1f}p); "
                    f"using {surplus_solar_kw:.1f} kW surplus PV."
                )
            elif passive_wallbox_eligible and not smart_cap_reached:
                # No external supplier slot sensor (e.g. E.ON Next Drive Smart):
                # Keep wallbox enabled so the supplier app can start/stop the car directly.
                rt["solar_active"] = False
                should_charge = True
                desired_amps = veh_max_amps
                if charger_charging:
                    status_label = "Supplier Slot Active"
                    reason = (
                        "Passive wallbox mode: EV drawing power under supplier control "
                        "— holding home battery."
                        if smart_slot_whole_house
                        else "Passive wallbox mode: EV drawing power under supplier control."
                    )
                else:
                    passive_standby = True
                    status_label = "Ready (Supplier App)"
                    reason = (
                        "No supplier slot sensor configured — wallbox armed so your supplier app "
                        "can start smart slots directly."
                    )
            else:
                rt["solar_active"] = False
                status_label = "Slot Cap Reached" if smart_cap_reached else "Waiting for Smart Slot"
                reason = (
                    f"{smart_slot_cap_hours:.0f}-hour smart-slot allowance reached — holding until off-peak."
                    if smart_cap_reached
                    else "Holding outside off-peak — awaiting next supplier smart charging slot."
                )
        else:
            # GridIQ Smart-Managed Vehicle (or Guest): honour 48h EV Plan when computed, else reactive fallback
            ev_plan_live = coordinator.data.get("ev_plan")
            curr_vid_plan = "guest" if is_guest else (str(detected_veh["id"]) if detected_veh else None)
            plan_matches_car = bool(
                isinstance(ev_plan_live, dict)
                and ev_plan_live.get("active")
                and ev_plan_live.get("plugged_in")
                and curr_vid_plan is not None
                and str(ev_plan_live.get("vehicle_id")) == curr_vid_plan
            )
            plan_active_slot = (
                ev_plan_live.get("active_slot")
                if (plan_matches_car and isinstance(ev_plan_live.get("active_slot"), dict))
                else None
            )
            p_cfg_live = coordinator.storage.get_ev_plan_config(curr_vid_plan or "guest")
            add_kwh_goal = float(p_cfg_live.get("add_kwh") or 0.0) if (is_guest or veh_soc is None) else 0.0
            add_kwh_reached = bool(
                plan_matches_car and add_kwh_goal > 0.0 and session_kwh >= (add_kwh_goal - 0.05)
            )

            if add_kwh_reached:
                rt["solar_active"] = False
                status_label = "Charge Goal Reached"
                reason = f"Delivered {session_kwh:.1f}/{add_kwh_goal:.0f} kWh goal."
            elif free_energy_active:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Free Energy Charging"
                reason = "Free Energy session active."
            elif plan_active_slot is not None:
                p_src = str(plan_active_slot.get("source") or "offpeak")
                p_amps = max(charger_min_amps, min(veh_max_amps, int(plan_active_slot.get("amps") or veh_max_amps)))
                if p_src == "solar_excess":
                    if solar_ready:
                        rt["solar_active"] = True
                        should_charge = True
                        desired_amps = max(charger_min_amps, min(veh_max_amps, solar_amps))
                        status_label = "Solar Excess Charging"
                        reason = f"48h EV plan solar slot ({surplus_solar_kw:.1f} kW surplus PV)."
                    else:
                        rt["solar_active"] = False
                        status_label = "Waiting for Planned Solar"
                        reason = "48h EV plan scheduled solar excess — waiting for live surplus PV above buffer."
                else:
                    rt["solar_active"] = False
                    should_charge = True
                    desired_amps = p_amps
                    status_label = (
                        "Planned Urgent Charge"
                        if p_src == "peak_forced"
                        else ("Off-Peak Charging" if in_offpeak else "Planned Cheap Charge")
                    )
                    reason = (
                        f"48h EV plan active: {p_amps}A @ {float(plan_active_slot.get('rate_p') or 0.0):.1f}p "
                        f"({ev_plan_live.get('summary') or 'scheduled slot'})."
                    )
            elif (sensor_slot_active and smart_slot_whole_house) or (in_offpeak and not plan_matches_car):
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Off-Peak Charging" if in_offpeak else "Cheap Slot Charging"
                reason = "Charging at cheap off-peak / supplier bonus tariff rate."
            elif solar_profitable and solar_ready:
                rt["solar_active"] = True
                should_charge = True
                desired_amps = max(charger_min_amps, min(veh_max_amps, solar_amps))
                status_label = "Solar Excess Charging"
                reason = f"Profitable solar excess ({surplus_solar_kw:.1f} kW PV, battery {batt_soc:.0f}%)."
            elif plan_matches_car and (ev_plan_live.get("planned_slots") or []):
                rt["solar_active"] = False
                nxt_s = ev_plan_live["planned_slots"][0]
                nxt_t = str(nxt_s.get("start") or "")[11:16]
                nxt_r = float(nxt_s.get("rate_p") or 0.0)
                status_label = "Holding for Planned Slot"
                reason = f"48h EV plan: waiting for {nxt_t} @ {nxt_r:.1f}p ({ev_plan_live.get('summary') or ''})."
            else:
                rt["solar_active"] = False
                status_label = "Holding for Off-Peak"
                reason = (
                    f"Holding during peak rate (export {current_export_rate_p:.1f}p > off-peak {offpeak_buy_rate_p:.1f}p)."
                    if not solar_profitable
                    else "Waiting for off-peak window or excess solar above house battery buffer."
                )

    if inferred_single_home and detected_veh is not None:
        raw_p = detected_veh.get("raw_plug_state")
        hint = f' (plug sensor "{raw_p}")' if raw_p else ""
        reason = f"{reason} [Inferred {detected_veh['name']} as only EV at home{hint}]"

    # 6A. Off-Peak Armed Multi-Power EV Calibration Override (High -> Mid -> Low)
    outdoor_temp_live = coordinator.get_float_or_none(CONF_OUTDOOR_TEMP)
    if ev_auto_enabled and ev_mode == "Auto" and charger_caps.supports_current_modulation:
        cal_active, cal_amps, cal_status, cal_msg, cal_dirty = step_ev_calibration_machine(
            coordinator,
            now_ts=now_local.timestamp(),
            dt_s=dt_s,
            charger_connected=charger_connected,
            detected_veh=detected_veh,
            ev_power_kw=ev_power_kw,
            ev_phases=ev_phases,
            in_offpeak=in_offpeak,
            free_energy_active=free_energy_active,
            phase_assist_throttled=bool(
                phase_guard_max_amps is not None and phase_guard_max_amps < charger_min_amps
            ),
            outdoor_temp_c=outdoor_temp_live,
            is_supplier_slot_active=bool(sensor_slot_active),
        )
        if cal_dirty:
            coordinator._ev_soc_cache_dirty = True  # type: ignore[attr-defined]
        if cal_active:
            should_charge = True
            desired_amps = max(charger_min_amps, min(veh_max_amps, cal_amps))
            status_label = cal_status
            reason = cal_msg

    # 6B-Learn. Passive Background 5x5 + 2-Parameter EV Learning Tracker
    if charger_connected and detected_veh is not None and veh_soc is not None and ev_power_kw >= 0.8:
        if rt.get("learn_start_soc") is None or rt.get("learn_veh_id") != detected_veh["id"]:
            rt["learn_start_soc"] = float(veh_soc)
            rt["learn_start_ts"] = now_local.timestamp()
            rt["learn_grid_kwh"] = 0.0
            rt["learn_veh_id"] = detected_veh["id"]
            rt["learn_veh_name"] = detected_veh["name"]
        elif dt_s > 0:
            rt["learn_grid_kwh"] = float(rt.get("learn_grid_kwh") or 0.0) + ((ev_power_kw * dt_s) / 3600.0)
    elif rt.get("learn_start_soc") is not None:
        end_soc_sample = veh_soc
        if end_soc_sample is not None and rt.get("learn_start_ts") is not None:
            dur_h = max(0.0, (now_local.timestamp() - float(rt["learn_start_ts"])) / 3600.0)
            g_kwh = float(rt.get("learn_grid_kwh") or 0.0)
            if dur_h >= 0.15 and g_kwh >= 0.5:
                if record_passive_ev_learning_sample(
                    coordinator,
                    vehicle_id=str(rt.get("learn_veh_id") or "ev1"),
                    vehicle_name=str(rt.get("learn_veh_name") or "EV"),
                    start_soc_pct=float(rt["learn_start_soc"]),
                    end_soc_pct=float(end_soc_sample),
                    grid_kwh=g_kwh,
                    duration_hrs=dur_h,
                    avg_power_kw=g_kwh / dur_h,
                    temp_c=outdoor_temp_live,
                ) is not None:
                    coordinator._ev_soc_cache_dirty = True  # type: ignore[attr-defined]
        rt["learn_start_soc"] = None
        rt["learn_start_ts"] = None
        rt["learn_grid_kwh"] = 0.0

    # Apply unified PhaseAssist Tier 2 EV overload clamp (only when PhaseAssist is armed)
    throttled_by_phase_guard = False
    target_amps = desired_amps
    if should_charge and phase_guard_max_amps is not None:
        if phase_guard_max_amps < charger_min_amps:
            should_charge = False
            target_amps = 0
            throttled_by_phase_guard = True
            passive_standby = False
            status_label = "Paused (PhaseAssist)"
            lim_txt = f"{effective_phase_limit_kw:.1f} kW/ph" if effective_phase_limit_kw is not None else "PhaseAssist"
            reason = (
                f"PhaseAssist Tier 2: tightest phase non-EV load leaves {phase_guard_max_amps}A headroom "
                f"below {lim_txt} soft ceiling (min {charger_min_amps}A required)."
            )
        elif charger_caps.supports_current_modulation and desired_amps > phase_guard_max_amps:
            target_amps = max(charger_min_amps, phase_guard_max_amps)
            throttled_by_phase_guard = True

    # 6B. Handshake-Safe Islanded EV Interlock, Vehicle-Swap Reset & Bounded Handshake Retry
    upcoming_planned_count = _count_upcoming_supplier_dispatches(
        coordinator, planned_dispatches, now_local
    )
    curr_veh_id = detected_veh["id"] if detected_veh else None
    prev_veh_id = rt.get("last_detected_vehicle_id")
    prev_hs_veh_id = rt.get("plugin_handshake_vehicle_id")

    # Handle rapid vehicle swap (e.g. non-IOG EV -> Tesla) where charger never reported Disconnected:
    # reset handshake state immediately so the newly connected supplier-smart EV gets Pulse #1.
    vehicle_swapped_to_supplier = bool(
        charger_connected
        and is_supplier_managed_veh
        and curr_veh_id is not None
        and not rt.get("plugin_handshake_in_progress")
        and (
            (prev_veh_id is not None and prev_veh_id != curr_veh_id)
            or (prev_hs_veh_id is not None and prev_hs_veh_id != curr_veh_id)
        )
    )
    if vehicle_swapped_to_supplier:
        _LOGGER.info(
            "GridIQ EV: vehicle swap detected (%s -> %s); resetting plug-in handshake state for supplier-smart EV",
            prev_veh_id or prev_hs_veh_id,
            curr_veh_id,
        )
        rt["connected_since_mono"] = now_mono
        rt["plugin_handshake_done"] = False
        rt["plugin_handshake_result"] = "pending_swap"
        rt["plugin_handshake_skip_reason"] = ""
        rt["plugin_handshake_skip_logged"] = False
        rt["plugin_handshake_attempts"] = 0
        rt["plugin_handshake_vehicle_id"] = None
        rt["plugin_handshake_completed_mono"] = None
        rt["plugin_handshake_last_power_confirmed"] = False
        record_decision_event(
            coordinator,
            category="ev",
            title=f"EV Swapped to {detected_veh['name']} — Re-arming Handshake",
            detail=(
                f"Detected switch from {prev_veh_id or prev_hs_veh_id} to supplier-smart vehicle "
                f"{detected_veh['name']} without an observed unplug — triggering fresh plug-in handshake."
            ),
            severity="info",
            telemetry={"prev_vehicle": prev_veh_id or prev_hs_veh_id, "vehicle": curr_veh_id},
        )
    elif (
        charger_connected
        and curr_veh_id is not None
        and rt.get("plugin_handshake_done")
        and prev_hs_veh_id is None
        and prev_veh_id is None
    ):
        # Bind an early unidentified plug-in handshake to the first vehicle identified in this session
        rt["plugin_handshake_vehicle_id"] = curr_veh_id

    if charger_connected and curr_veh_id is not None:
        rt["last_detected_vehicle_id"] = curr_veh_id

    has_home_supplier_smart_ev = any(
        v.get("control") == EV_CONTROL_SUPPLIER_SMART and v.get("home") is not False
        for v in vehicles
    )
    low_hs_amps = max(DEFAULT_EV_MIN_AMPS, charger_min_amps)
    supplier_handshake_candidate = bool(
        is_supplier_managed_veh or (detected_veh is None and has_home_supplier_smart_ev)
    )

    # Bounded Failsafe Retry (max 2 pulses per vehicle session):
    # - 2 min retry if Pulse #1 timed out without drawing >=0.3 kW (car stayed asleep)
    # - 5 min retry if Pulse #1 drew power, confirmed supplier-smart EV is plugged in,
    #   and BottlecapDave / supplier sensor still reports ZERO upcoming dispatches (today OR tomorrow)
    hs_attempts = int(rt.get("plugin_handshake_attempts") or 0)
    raw_completed_mono = rt.get("plugin_handshake_completed_mono")
    hs_power_ok = bool(rt.get("plugin_handshake_last_power_confirmed", False))
    hs_retry_wait_s = (
        _PLUGIN_HANDSHAKE_RETRY_NO_SLOTS_S
        if hs_power_ok
        else _PLUGIN_HANDSHAKE_RETRY_NO_POWER_S
    )
    if raw_completed_mono is not None:
        hs_anchor_mono: float | None = float(raw_completed_mono)
    elif float(rt.get("connected_since_mono") or 0.0) > 0:
        hs_anchor_mono = float(rt.get("connected_since_mono") or 0.0)
    else:
        hs_anchor_mono = None
    since_last_hs_s = max(0.0, now_mono - hs_anchor_mono) if hs_anchor_mono is not None else 0.0
    veh_actually_full = bool(veh_soc is not None and veh_soc >= 99.0 and hs_power_ok)

    handshake_retry_due = bool(
        charger_connected
        and is_supplier_managed_veh
        and has_slot_sensor
        and not sensor_slot_active
        and upcoming_planned_count == 0
        and not in_offpeak
        and not veh_actually_full
        and rt.get("plugin_handshake_done")
        and not rt.get("plugin_handshake_in_progress")
        and hs_attempts < _PLUGIN_HANDSHAKE_MAX_ATTEMPTS
        and hs_anchor_mono is not None
        and since_last_hs_s >= hs_retry_wait_s
    )

    # Note: Do NOT block supplier-smart handshakes on GridIQ local `soc_reached` — Octopus/supplier
    # manages the true target SoC and sleeping vehicle SoC sensors are often stale on plug-in.
    hs_skip_reason = ""
    if (
        charger_connected
        and supplier_handshake_candidate
        and (not rt["plugin_handshake_done"] or handshake_retry_due)
        and not rt["plugin_handshake_in_progress"]
    ):
        if not ev_auto_enabled:
            hs_skip_reason = "EV Automation is OFF"
        elif ev_backend in (EV_BACKEND_ADVISORY, EV_BACKEND_OHME, EV_BACKEND_MYENERGI_ZAPPI):
            hs_skip_reason = f"Managed directly by {ev_backend}"
        elif ev_mode != "Auto":
            hs_skip_reason = f"EV Mode is {ev_mode}"
        elif should_charge:
            hs_skip_reason = f"Charging immediately ({status_label})"
        elif pause_supplier_for_export:
            hs_skip_reason = "Paused for high-value solar export"
        elif smart_cap_reached or free_cap_reached:
            hs_skip_reason = "Daily/session allowance cap reached"
        elif throttled_by_phase_guard or (phase_guard_max_amps is not None and phase_guard_max_amps < charger_min_amps):
            hs_skip_reason = f"Insufficient PhaseAssist headroom ({phase_guard_max_amps}A < {charger_min_amps}A)"

    handshake_eligible = bool(
        ev_auto_enabled
        and ev_backend not in (EV_BACKEND_ADVISORY, EV_BACKEND_OHME, EV_BACKEND_MYENERGI_ZAPPI)
        and charger_connected
        and not should_charge
        and not pause_supplier_for_export
        and ev_mode == "Auto"
        and not smart_cap_reached
        and not free_cap_reached
        and not throttled_by_phase_guard
        and (phase_guard_max_amps is None or phase_guard_max_amps >= charger_min_amps)
        and supplier_handshake_candidate
    )
    # Skip initial pulse if BottlecapDave already sees upcoming dispatches (today or tomorrow)
    if (
        handshake_eligible
        and not rt["plugin_handshake_done"]
        and not vehicle_swapped_to_supplier
        and upcoming_planned_count > 0
    ):
        handshake_eligible = False
        rt["plugin_handshake_done"] = True
        rt["plugin_handshake_result"] = f"skipped_existing_dispatches ({upcoming_planned_count})"
        rt["plugin_handshake_vehicle_id"] = curr_veh_id

    want_handshake_now = bool(
        handshake_eligible
        and (not rt["plugin_handshake_done"] or handshake_retry_due)
        and not rt["plugin_handshake_in_progress"]
    )
    is_islanded_now = bool(
        (not is_separate_supply)
        and inv_caps.supports_island_mode
        and ((not inv_tel.grid_connected) or read_grid_connection_mode(coordinator) == 2)
    )
    interlock = evaluate_islanded_ev_interlock(
        is_islanded=is_islanded_now,
        offgrid_limit_kw=pa_ev.offgrid_limit_kw,
        max_load_phase_kw=pa_ev.max_load_phase_kw,
        ev_power_kw=ev_power_kw,
        should_charge=should_charge,
        handshake_active=is_ev_handshake_active(coordinator),
        handshake_eligible=want_handshake_now,
        handshake_low_amps=low_hs_amps,
    )
    islanded_interlock_active = False
    if interlock["request_on_grid"]:
        coordinator._islanded_ev_reconnect_requested = True
        coordinator.hass.async_create_task(coordinator.async_run_dispatcher())
    elif not is_islanded_now:
        coordinator._islanded_ev_reconnect_requested = False

    if interlock["pause_ev"]:
        should_charge = False
        target_amps = 0
        passive_standby = False
        islanded_interlock_active = True
        status_label = "Paused (Islanded EV Interlock)"
        reason = interlock["reason"]
    elif interlock["defer_handshake"]:
        want_handshake_now = False
        handshake_eligible = False
        islanded_interlock_active = True
        status_label = "Awaiting On-Grid (Handshake)"
        reason = interlock["reason"]

    if want_handshake_now:
        is_retry_pulse = bool(handshake_retry_due and hs_attempts >= 1)
        rt["plugin_handshake_done"] = True
        rt["plugin_handshake_in_progress"] = True
        rt["plugin_handshake_attempts"] = hs_attempts + 1
        rt["plugin_handshake_vehicle_id"] = curr_veh_id
        restore_hs_amps = max(low_hs_amps, min(charger_max_amps, int(veh_max_amps)))
        rt["plugin_handshake_task"] = coordinator.hass.async_create_task(
            async_run_plugin_handshake(
                coordinator,
                low_amps=low_hs_amps,
                restore_amps=restore_hs_amps,
                supports_current_modulation=bool(charger_caps.supports_current_modulation),
            )
        )
        if is_retry_pulse:
            wait_min = int(round(hs_retry_wait_s / 60.0))
            retry_cause = (
                f"no upcoming dispatches (today/tomorrow) {wait_min}m after power-confirmed pulse"
                if hs_power_ok
                else f"initial pulse drew <{_PLUGIN_HANDSHAKE_POWER_KW:.1f} kW {wait_min}m ago"
            )
            _LOGGER.info(
                "GridIQ EV: triggering bounded handshake retry (%d/%d) for %s (%s)",
                rt["plugin_handshake_attempts"],
                _PLUGIN_HANDSHAKE_MAX_ATTEMPTS,
                detected_veh["name"] if detected_veh else "EV",
                retry_cause,
            )
            record_decision_event(
                coordinator,
                category="ev",
                title=f"EV Handshake Retry ({rt['plugin_handshake_attempts']}/{_PLUGIN_HANDSHAKE_MAX_ATTEMPTS})",
                detail=(
                    f"Re-pulsing {detected_veh['name'] if detected_veh else 'EV'} at {low_hs_amps}A because "
                    f"{retry_cause}. Bounded to {_PLUGIN_HANDSHAKE_MAX_ATTEMPTS} pulses max per session."
                ),
                severity="info",
                telemetry={
                    "attempt": rt["plugin_handshake_attempts"],
                    "low_amps": low_hs_amps,
                    "prev_power_confirmed": hs_power_ok,
                    "upcoming_dispatches": upcoming_planned_count,
                },
            )
            status_label = f"Plug-In Handshake (Retry {rt['plugin_handshake_attempts']}/{_PLUGIN_HANDSHAKE_MAX_ATTEMPTS})"
            reason = (
                f"Failsafe handshake retry ({rt['plugin_handshake_attempts']}/{_PLUGIN_HANDSHAKE_MAX_ATTEMPTS}) at {low_hs_amps}A: "
                f"{retry_cause}; then holding OFF at {restore_hs_amps}A."
            )
        else:
            status_label = "Plug-In Handshake"
            reason = (
                f"Running power-confirmed handshake at {low_hs_amps}A (up to {int(_PLUGIN_HANDSHAKE_WAKE_TIMEOUT_S)}s wake + "
                f"{int(_PLUGIN_HANDSHAKE_HOLD_S)}s hold) so supplier smart charging registers vehicle, then holding OFF at {restore_hs_amps}A."
            )
    elif hs_skip_reason:
        rt["plugin_handshake_skip_reason"] = hs_skip_reason
        if not rt.get("plugin_handshake_skip_logged"):
            rt["plugin_handshake_skip_logged"] = True
            _LOGGER.info("GridIQ EV: supplier-smart plug-in handshake skipped (%s)", hs_skip_reason)

    # 7. Execute Hardware Intents via Active Charger Adapter (only when EV Automation is ON)
    charger_outcome_code = "automation_paused"
    if rt.get("plugin_handshake_in_progress"):
        charger_outcome_code = "plugin_handshake_active"
        cur_att = int(rt.get("plugin_handshake_attempts") or 1)
        status_label = (
            f"Plug-In Handshake (Retry {cur_att}/{_PLUGIN_HANDSHAKE_MAX_ATTEMPTS})"
            if cur_att > 1
            else "Plug-In Handshake"
        )
    elif ev_auto_enabled and ev_backend != EV_BACKEND_ADVISORY:
        want_pause_sw = bool(pause_supplier_for_solar or pause_supplier_for_export)
        sw_reason = "solar_export" if pause_supplier_for_export else "solar_excess"
        await _sync_supplier_smart_charge_switch(
            coordinator, want_pause_sw, pause_reason=sw_reason
        )
        intent = ChargerIntent(
            intent=ChargerIntentType.START if should_charge else ChargerIntentType.STOP,
            target_amps=target_amps if should_charge else 0,
            manage_mode_manual=manage_mode_manual,
            reason=reason,
        )
        outcome = await async_execute_charger_intent(coordinator, intent)
        charger_outcome_code = outcome.reason_code
    elif ev_auto_enabled and ev_backend == EV_BACKEND_ADVISORY:
        # In Monitor-Only / Advisory mode, never touch wallbox hardware; only toggle the mapped
        # Octopus / EDF Smart Charge switch when the user explicitly opts into high-export pause.
        if export_pause_eligible:
            pause_supplier_for_export = True
            status_label = "Export Priority (Smart Charge Paused)"
            reason = (
                f"Opt-in high-export pause: export ({current_export_rate_p:.1f}p) > "
                f"off-peak hurdle ({export_hurdle_p:.1f}p) with {surplus_solar_kw:.1f} kW surplus PV — "
                "pausing supplier Smart Charge until export/surplus drops or off-peak begins."
            )
        await _sync_supplier_smart_charge_switch(
            coordinator, pause_supplier_for_export, pause_reason="solar_export"
        )
        charger_outcome_code = (
            "smart_charge_paused_for_export" if pause_supplier_for_export else "advisory_only"
        )
    else:
        await _sync_supplier_smart_charge_switch(coordinator, False)
        if ev_backend == EV_BACKEND_ADVISORY:
            charger_outcome_code = "advisory_only"

    # 8. Publish Sensor State & Card Telemetry Attributes
    if not charger_connected:
        detected_name = "Disconnected"
        detected_id = None
    elif detected_veh is not None:
        detected_name = detected_veh["name"]
        detected_id = detected_veh["id"]
    elif is_guest:
        detected_name = "Guest"
        detected_id = "guest"
    else:
        detected_name = "Identifying…"
        detected_id = None

    # Hold AC-Out home battery only when EV is actually funded by a cheap/free grid slot
    # (never while sitting idle in passive wallbox standby at 0 kW, or on an EV-only tariff)
    ev_plan_cur = coordinator.data.get("ev_plan")
    ev_plan_slot_now = (
        ev_plan_cur.get("active_slot")
        if (isinstance(ev_plan_cur, dict) and ev_plan_cur.get("active_now"))
        else None
    )
    planned_cheap_grid = bool(
        isinstance(ev_plan_slot_now, dict)
        and str(ev_plan_slot_now.get("source") or "") in ("offpeak", "cheap_dynamic", "free_energy", "smart_slot", "supplier_smart")
    )
    grid_funded_slot = bool(
        in_offpeak
        or free_energy_active
        or (smart_slot_active and smart_slot_whole_house)
        or planned_cheap_grid
    )
    ev_grid_funded_ac_out = bool(
        ev_auto_enabled
        and wiring_pos == EV_WIRING_AC_OUT
        and should_charge
        and not passive_standby
        and grid_funded_slot
        and ev_mode != "Boost Now"
        and not rt["solar_active"]
    )

    attrs: dict[str, Any] = {
        "ev_backend": ev_backend,
        "charger_capabilities": charger_caps.to_dict(),
        "charger_outcome_code": charger_outcome_code,
        "wiring_position": wiring_pos,
        "ev_phases": ev_phases,
        "ev_power_kw": round(ev_power_kw, 2),
        "ev_phase_powers_kw": ev_phase_map,
        "charger_raw_status": charger_raw_status,
        "charger_connected": charger_connected,
        "charger_charging": charger_charging,
        "detected_vehicle_id": detected_id,
        "detected_vehicle_name": detected_name,
        "detected_vehicle_control": veh_control if charger_connected else None,
        "detected_vehicle_inferred": inferred_single_home,
        "detected_vehicle_raw_plug_state": (
            detected_veh.get("raw_plug_state") if detected_veh else None
        ),
        "detection_pending": detection_pending,
        "vehicle_soc_pct": veh_soc,
        "vehicle_cached_soc_pct": (
            detected_veh.get("cached_soc_pct") if detected_veh else None
        ),
        "vehicle_soc_is_cached": bool(
            detected_veh.get("soc_is_cached", False) if detected_veh else False
        ),
        "vehicle_soc_updated_at": (
            detected_veh.get("soc_updated_at") if detected_veh else None
        ),
        "vehicle_target_soc_pct": veh_target_soc,
        "target_amps": target_amps if should_charge else 0,
        "actual_current_limit_a": actual_limit_a,
        "display_control_enabled": disp_live,
        "ev_mode": ev_mode,
        "ev_automation_enabled": ev_auto_enabled,
        "session_kwh": round(session_kwh, 2),
        "session_solar_pct": round(session_solar_pct, 0),
        "session_cost_gbp": round(rt["session_cost_gbp"], 2),
        "smart_slot_active": smart_slot_active,
        "smart_slot_passive_mode": passive_wallbox_eligible,
        "smart_slot_whole_house": smart_slot_whole_house,
        "smart_slot_used_hours": smart_used_hours,
        "smart_slot_cap_hours": smart_slot_cap_hours,
        "smart_slot_cap_reached": smart_cap_reached,
        "smart_slot_paused_by_gridiq": bool(rt.get("smart_charge_paused", False)),
        "smart_slot_pause_reason": str(rt.get("smart_charge_pause_reason") or ""),
        "planned_dispatches": planned_dispatches,
        "completed_dispatches": completed_dispatches,
        "current_export_rate_p": current_export_rate_p,
        "offpeak_buy_rate_p": offpeak_buy_rate_p,
        "solar_profitable": solar_profitable,
        "throttled_by_phase_guard": throttled_by_phase_guard,
        "islanded_ev_interlock_active": islanded_interlock_active,
        "phase_assist_enabled": pa_ev.enabled,
        "phase_assist_status": pa_ev.status,
        "phase_assist_ev_max_amps": pa_ev.tier2_ev_max_amps,
        "plugin_handshake_done": bool(rt.get("plugin_handshake_done", False)),
        "plugin_handshake_in_progress": bool(rt.get("plugin_handshake_in_progress", False)),
        "plugin_handshake_result": str(rt.get("plugin_handshake_result", "idle")),
        "plugin_handshake_skip_reason": str(rt.get("plugin_handshake_skip_reason", "")),
        "plugin_handshake_attempts": int(rt.get("plugin_handshake_attempts", 0)),
        "plugin_handshake_vehicle_id": rt.get("plugin_handshake_vehicle_id"),
        "upcoming_planned_dispatches_count": upcoming_planned_count,
        "max_phase_load_kw": round(max_total_phase_kw, 2),
        "phase_limit_kw": round(effective_phase_limit_kw, 1) if effective_phase_limit_kw is not None else None,
        "free_energy_cap_reached": free_cap_reached,
        "free_energy_session_grid_kwh": round(free_session_grid_kwh, 2),
        "free_energy_cap_kwh": round(effective_free_cap_kwh, 1),
        "refresh_in_progress": bool(rt["refresh_in_progress"]),
        "last_vehicle_refresh": rt["last_refresh_iso"],
        "reason": reason,
        "last_updated": now_local.isoformat(),
        "vehicles": [
            {
                "id": v["id"],
                "name": v["name"],
                "adapter_id": v["adapter_id"],
                "control": v["control"],
                "max_amps": v["max_amps"],
                "plugged_in": v["plugged_in"],
                "plug_state": v["plug_state"],
                "raw_plug_state": v["raw_plug_state"],
                "home": v["home"],
                "stale_away_veto": v["stale_away_veto"],
                "soc_pct": v["soc_pct"],
                "cached_soc_pct": v.get("cached_soc_pct"),
                "soc_is_cached": bool(v.get("soc_is_cached", False)),
                "soc_updated_at": v.get("soc_updated_at"),
                "has_soc_entity": bool(v.get("has_soc_entity", False)),
                "raw_soc_state": v.get("raw_soc_state"),
                "target_soc_pct": v["target_soc_pct"],
                "has_refresh": bool(v.get("wake_entity") or v.get("refresh_entity")),
                "profile_id": resolve_vehicle_capacity_and_profile(coordinator, v["id"], v["name"])[0],
                "usable_kwh": resolve_vehicle_capacity_and_profile(coordinator, v["id"], v["name"])[1],
                "plan_config": {
                    **get_default_ev_plan_config(v["id"]),
                    **coordinator.storage.get_ev_plan_config(v["id"]),
                },
                "learning": build_ev_learning_summary(
                    coordinator,
                    v["id"],
                    v["name"],
                    ev_phases=ev_phases,
                    veh_max_amps=int(v.get("max_amps") or 32),
                    outdoor_temp_c=outdoor_temp_live,
                ),
            }
            for v in vehicles
        ],
        "guest_plan_config": {
            **get_default_ev_plan_config("guest"),
            **coordinator.storage.get_ev_plan_config("guest"),
        },
        "ev_plan": coordinator.data.get("ev_plan"),
        "ev_calibration": coordinator.storage.get_ev_calibration(),
        "dual_ev_enabled": bool(coordinator.dual_ev_enabled),
        "charger1_name": str(cfg.get("ev_charger1_name") or "Wallbox 01"),
        "bay2": None,
        "bays": [],
    }

    if coordinator.dual_ev_enabled:
        from .dual_ev import async_evaluate_and_dispatch_charger2, get_bay_phase_info, get_wiring_label

        _b1_phases, _b1_ph_lbl, _b1_wiring = get_bay_phase_info(cfg, 1)
        _b1_line = str(cfg.get("ev_phase_line") or "L1").upper()
        _non_ev_grid = {
            ph: max(0.0, float(pa_ev.grid_phases_kw.get(ph, 0.0)) - (0.0 if _b1_wiring == EV_WIRING_SEPARATE_SUPPLY else float(ev_phase_map.get(ph, 0.0))))
            for ph in ("L1", "L2", "L3")
        }
        _non_ev_ac_out = {
            ph: max(0.0, float(pa_ev.load_phases_kw.get(ph, 0.0)) - (float(ev_phase_map.get(ph, 0.0)) if _b1_wiring == EV_WIRING_AC_OUT else 0.0))
            for ph in ("L1", "L2", "L3")
        }
        _bay2_res = await async_evaluate_and_dispatch_charger2(
            coordinator,
            vehicles=vehicles,
            bay1_vehicle_id=detected_veh.get("id") if detected_veh else None,
            bay1_amps=target_amps if should_charge else 0,
            bay1_charging=bool(should_charge),
            bay1_power_kw=ev_power_kw,
            bay1_wiring=_b1_wiring,
            bay1_phases=_b1_phases,
            bay1_phase_line=_b1_line,
            bay1_deadline_urgent=bool(isinstance(ev_plan_cur, dict) and ev_plan_cur.get("active_now")),
            in_offpeak=bool(in_offpeak),
            smart_slot_active=bool(smart_slot_active),
            free_energy_active=bool(free_energy_active),
            solar_surplus_kw=max(0.0, float(inv_tel.pv_power_kw or 0.0) - max(0.0, float(inv_tel.home_power_kw or 0.0) - (ev_power_kw if _b1_wiring == EV_WIRING_AC_OUT else 0.0))),
            solar_profitable=bool(solar_profitable),
            grid_outage_active=bool(coordinator.data.get("grid_outage_active", False)),
            is_islanded_now=bool(is_islanded_now),
            active_import_gbp=float(import_rate_gbp),
            non_ev_grid_phases_kw=_non_ev_grid,
            non_ev_ac_out_phases_kw=_non_ev_ac_out,
            fuse_soft_kw=pa_ev.fuse_soft_kw,
            passthrough_soft_kw=pa_ev.passthrough_soft_kw,
            shadow_mode_active=bool(
                coordinator.is_shadow_mode_active()
                if hasattr(coordinator, "is_shadow_mode_active")
                else coordinator.controls.get("shadow_mode", False)
            ),
            ev_auto_enabled=bool(ev_auto_enabled),
        )
        attrs["bay2"] = _bay2_res
        attrs["bays"] = [
            {
                "bay_num": 1,
                "name": str(cfg.get("ev_charger1_name") or "Wallbox 01"),
                "backend": ev_backend,
                "wiring": _b1_wiring,
                "wiring_label": get_wiring_label(_b1_wiring),
                "phases": _b1_phases,
                "phase_label": _b1_ph_lbl,
                "connected": bool(charger_connected),
                "charging": bool(charger_charging),
                "power_kw": round(ev_power_kw, 2),
                "target_amps": int(target_amps if should_charge else 0),
                "actual_limit_a": actual_limit_a,
                "mode": ev_mode,
                "status": status_label,
                "reason": reason,
                "vehicle_id": detected_veh.get("id") if detected_veh else None,
                "vehicle_name": detected_name,
                "vehicle_soc_pct": veh_soc,
                "target_soc_pct": veh_target_soc,
                "session_kwh": round(session_kwh, 2),
                "session_cost_gbp": round(rt["session_cost_gbp"], 2),
                "session_solar_pct": int(round(session_solar_pct)),
                "throttled_by_phase_guard": bool(throttled_by_phase_guard),
            },
            _bay2_res,
        ]
        attrs["total_ev_power_kw"] = round(ev_power_kw + float(_bay2_res.get("power_kw") or 0.0), 2)

    coordinator.data["ev_status"] = status_label
    coordinator.data["ev_status_attrs"] = attrs
    sw_eid_tl = coordinator.get_entity_id(CONF_EV_CHARGE_SWITCH_ENTITY)
    sw_st_tl = coordinator.hass.states.get(sw_eid_tl) if sw_eid_tl else None
    sw_on_tl = (str(sw_st_tl.state).strip().lower() == "on") if sw_st_tl is not None else None
    record_ev_transition(
        coordinator,
        status_label=status_label,
        reason=reason,
        vehicle_name=detected_name,
        ev_power_kw=ev_power_kw,
        charger_connected=charger_connected,
        switch_is_on=sw_on_tl,
        should_charge=should_charge,
        target_amps=target_amps if should_charge else 0,
        throttled=throttled_by_phase_guard,
        interlock_active=islanded_interlock_active,
    )
    coordinator.data["ev_detected_vehicle"] = detected_name
    coordinator.data["ev_session_cost_gbp"] = round(rt["session_cost_gbp"], 2)
    coordinator.data["ev_smart_slot_hours"] = smart_used_hours
    if getattr(coordinator, "_ev_soc_cache_dirty", False):
        coordinator._ev_soc_cache_dirty = False  # type: ignore[attr-defined]
        await coordinator.storage.async_save()

    ss_ver_ev = evaluate_smart_slot_verification(
        coordinator,
        now_local.replace(tzinfo=None),
        ev_power_kw=ev_power_kw,
        smart_slot_active=smart_slot_active,
        is_scheduled_offpeak=in_offpeak,
        handshake_active=is_ev_handshake_active(coordinator),
        smart_cap_reached=smart_cap_reached,
    )
    attrs["smart_slot_verification"] = ss_ver_ev
    prev_ss_verified = rt.get("last_smart_slot_verified")
    curr_ss_verified = bool(ss_ver_ev["can_charge_battery"])
    rt["last_smart_slot_verified"] = curr_ss_verified

    prev_smart_slot = rt.get("last_smart_slot_active")
    rt["last_smart_slot_active"] = smart_slot_active
    coordinator.data["smart_slot_active"] = smart_slot_active
    coordinator.data["smart_slot_whole_house"] = smart_slot_whole_house
    coordinator.data["ev_grid_funded_ac_out"] = ev_grid_funded_ac_out
    coordinator.data["ev_planned_slot_active"] = bool(
        (isinstance(ev_plan_cur, dict) and ev_plan_cur.get("active_now"))
        or (should_charge and ev_mode == "Auto" and not passive_standby)
    )

    slot_flipped = prev_smart_slot is not None and prev_smart_slot != smart_slot_active
    verify_flipped = (
        prev_ss_verified is not None
        and prev_ss_verified != curr_ss_verified
        and smart_slot_active
        and smart_slot_whole_house
    )
    if (
        trigger_dispatcher_on_slot_change
        and (slot_flipped or verify_flipped)
        and coordinator.controls.get("dispatcher_enable", True)
        and not getattr(coordinator, "commissioning_active", False)
    ):
        _LOGGER.info(
            "GridIQ EV: smart slot state changed (active=%s, verified=%s); immediately dispatching inverter",
            smart_slot_active,
            curr_ss_verified,
        )
        coordinator.hass.async_create_task(coordinator.async_run_dispatcher())
    return attrs


# Backwards-compatible alias
async_execute_ev_control = async_run_ev_controller
