"""Smart Multi-EV Charging Controller Engine for GridIQ."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_BATTERY_SOC,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_HOME_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
    CONF_OFFPEAK_SCHEDULE,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PV_POWER,
    DEFAULT_EV_BOOST_AMPS,
    DEFAULT_EV_IOG_CAP_HOURS,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    DEFAULT_EV_SOLAR_BUFFER_SOC,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_FLAT_EXPORT_GBP,
    DEFAULT_OFFPEAK_BUY_GBP,
    EV_BACKEND_ADVISORY,
    EV_BACKEND_VICTRON_GX,
    EV_CONTROL_GRIDIQ,
    EV_CONTROL_OCTOPUS_IOG,
    EV_WIRING_AC_OUT,
    PHASE_SINGLE,
    PHASE_THREE,
    WEEKDAY_KEYS,
)
from .helpers import get_offpeak_windows, normalize_hhmm
from .inverter_adapter import read_evcs_display_control

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VOLTAGE_V = 230.0
_PLUGIN_PASSIVE_WAIT_S = 15.0
_DETECTION_GRACE_S = 60.0
_WAKE_MODEM_DELAY_S = 30.0
_POST_REFRESH_SETTLE_S = 5.0

_DISCONNECTED_TOKENS: tuple[str, ...] = (
    "disconnected",
    "unplugged",
    "not_plugged",
    "not plugged",
    "not_connected",
    "not connected",
    "no_cable",
    "no cable",
    "no_vehicle",
    "no vehicle",
    "awaiting_plug",
    "not_ready",
    "not ready",
    "off",
    "false",
    "0",
    "none",
)

_CONNECTED_TOKENS: tuple[str, ...] = (
    "connected",
    "plugged",
    "charging",
    "charged",
    "complete",
    "completed",
    "finished",
    "ready",
    "waiting",
    "paused",
    "stopped",
    "scheduled",
    "initializing",
    "initialising",
    "init",
    "conservation",
    "conditioning",
    "suspended",
    "delayed",
    "low_soc",
    "low soc",
    "on",
    "true",
    "1",
    "active",
    "finishing",
    "starting",
    "discharging",
)

# Victron EVCS numeric status codes
_VICTRON_EVCS_STATUS_MAP: dict[int, tuple[str, bool, bool]] = {
    # code: (label, connected, charging)
    0: ("Disconnected", False, False),
    1: ("Connected", True, False),
    2: ("Charging", True, True),
    3: ("Charged", True, False),
    4: ("Waiting for sun", True, False),
    5: ("Waiting for RFID", True, False),
    6: ("Waiting for start", True, False),
    7: ("Low SOC", True, False),
    8: ("Ground test error", True, False),
    9: ("Welded contacts error", True, False),
    10: ("CP input test error", True, False),
    11: ("Residual current error", True, False),
    12: ("Undervoltage error", True, False),
    13: ("Overvoltage error", True, False),
    14: ("Overheating error", True, False),
    20: ("Charging limit", True, False),
    21: ("Start charging", True, True),
    22: ("Switching to 3-phase", True, True),
    23: ("Switching to 1-phase", True, True),
    24: ("Stop charging", True, False),
}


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
            "iog_smart_charge_paused": False,
            "last_iog_window_id": None,
            "iog_used_seconds": 0.0,
        }
        coordinator._ev_runtime = rt  # type: ignore[attr-defined]
    return rt


def _parse_plugged_state(raw_state: str | None) -> bool | None:
    """Interpret binary_sensor or text/enum sensor state as plugged-in boolean."""
    if raw_state is None:
        return None
    norm = str(raw_state).strip().lower()
    if not norm or norm in ("unknown", "unavailable"):
        return None
    if norm in _DISCONNECTED_TOKENS or any(
        tok in norm
        for tok in (
            "disconnect",
            "unplug",
            "not_plug",
            "not plug",
            "no_cable",
            "no cable",
            "not_connect",
            "not connect",
            "not_ready",
            "not ready",
        )
    ):
        return False
    if norm in _CONNECTED_TOKENS or any(
        tok in norm
        for tok in (
            "charg",
            "plug",
            "connect",
            "ready",
            "wait",
            "pause",
            "schedul",
            "complet",
            "initializ",
            "initialis",
            "conserv",
            "condition",
            "suspend",
            "finish",
            "delay",
            "timer",
            "hold",
        )
    ):
        return True
    return None


def _parse_charger_status(
    raw_state: str | None, ev_power_kw: float
) -> tuple[str, bool, bool]:
    """Parse EV charger status into (display_label, connected, charging)."""
    if raw_state is not None:
        norm = str(raw_state).strip()
        if norm and norm.lower() not in ("unknown", "unavailable"):
            try:
                code = int(float(norm))
                if code in _VICTRON_EVCS_STATUS_MAP:
                    lbl, conn, chg = _VICTRON_EVCS_STATUS_MAP[code]
                    if ev_power_kw >= 0.35:
                        return lbl, True, True
                    return lbl, conn, chg
            except (ValueError, TypeError):
                pass

            low = norm.lower()
            if any(tok in low for tok in ("disconnect", "unplug", "not connected", "no vehicle")):
                if ev_power_kw >= 0.35:
                    return "Charging", True, True
                return norm, False, False
            if "charging" in low and "not charging" not in low and "stop" not in low:
                return norm, True, True
            if any(tok in low for tok in ("connect", "charged", "wait", "pause", "ready", "low soc", "limit", "stop")):
                return norm, True, ev_power_kw >= 0.35
            return norm, ev_power_kw >= 0.35, ev_power_kw >= 0.35

    if ev_power_kw >= 0.35:
        return "Charging", True, True
    return "Disconnected", False, False


def _read_tracker_home(coordinator: GridIQCoordinator, tracker_eid: str | None) -> bool | None:
    """Return True if tracker is 'home', False if explicitly away/other zone, None if unknown."""
    if not tracker_eid:
        return None
    st = coordinator.hass.states.get(tracker_eid)
    if st is None or st.state in ("unknown", "unavailable", None, ""):
        return None
    norm = str(st.state).strip().lower()
    if norm == "home":
        return True
    return False


def read_vehicle_profiles(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Read live state of configured EV1 & EV2 profiles with geofence veto applied."""
    cfg = coordinator.config
    specs = (
        (
            "ev1",
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
            "ev1_target_soc",
            16,
        ),
        (
            "ev2",
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
            "ev2_target_soc",
            32,
        ),
    )

    vehicles: list[dict[str, Any]] = []
    for (
        vid,
        k_name,
        k_ctrl,
        k_plug,
        k_soc,
        k_trk,
        k_wake,
        k_ref,
        k_amps,
        target_ctrl_key,
        default_amps,
    ) in specs:
        name = str(cfg.get(k_name) or "").strip()
        plug_eid = cfg.get(k_plug)
        soc_eid = cfg.get(k_soc)
        trk_eid = cfg.get(k_trk)
        wake_eid = cfg.get(k_wake)
        ref_eid = cfg.get(k_ref)

        if not any((name, plug_eid, soc_eid, trk_eid)):
            continue

        if not name:
            name = "Vehicle 1" if vid == "ev1" else "Vehicle 2"

        plug_st = coordinator.hass.states.get(plug_eid) if plug_eid else None
        plugged_raw = _parse_plugged_state(plug_st.state if plug_st else None)
        plugged_changed_ts = (
            plug_st.last_changed.timestamp() if plug_st and plug_st.last_changed else 0.0
        )

        home = _read_tracker_home(coordinator, trk_eid)

        # Hard geofence veto: a vehicle reporting Away cannot physically be plugged into home EVCS
        stale_away_veto = bool(plugged_raw is True and home is False)
        effective_plugged = False if home is False else plugged_raw

        soc_pct: float | None = None
        if soc_eid:
            soc_st = coordinator.hass.states.get(soc_eid)
            if soc_st and soc_st.state not in ("unknown", "unavailable", None, ""):
                try:
                    soc_pct = max(0.0, min(100.0, float(soc_st.state)))
                except (ValueError, TypeError):
                    pass

        target_soc = float(
            coordinator.controls.get(target_ctrl_key, DEFAULT_EV_TARGET_SOC)
        )
        max_amps = max(
            DEFAULT_EV_MIN_AMPS,
            min(DEFAULT_EV_MAX_AMPS, int(cfg.get(k_amps) or default_amps)),
        )

        vehicles.append(
            {
                "id": vid,
                "name": name,
                "control": str(cfg.get(k_ctrl) or EV_CONTROL_GRIDIQ),
                "max_amps": max_amps,
                "plugged_in": effective_plugged,
                "plugged_raw": plugged_raw,
                "plugged_changed_ts": plugged_changed_ts,
                "home": home,
                "stale_away_veto": stale_away_veto,
                "soc_pct": round(soc_pct, 1) if soc_pct is not None else None,
                "target_soc_pct": round(target_soc, 0),
                "wake_entity": wake_eid,
                "refresh_entity": ref_eid,
            }
        )

    return vehicles


async def _press_button(coordinator: GridIQCoordinator, entity_id: str | None) -> bool:
    """Press a Home Assistant button entity safely."""
    if not entity_id:
        return False
    if not coordinator.hass.services.has_service("button", "press"):
        return False
    try:
        await coordinator.hass.services.async_call(
            "button",
            "press",
            {"entity_id": entity_id},
            blocking=True,
        )
        return True
    except Exception as err:
        _LOGGER.warning("GridIQ failed pressing vehicle button %s: %s", entity_id, err)
        return False


async def async_refresh_ev_vehicles(
    coordinator: GridIQCoordinator,
    *,
    only_home: bool = False,
    reason: str = "manual",
) -> None:
    """Wake (if needed) and force-refresh vehicle telemetry without blocking HA event loop."""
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
        wake_targets: list[dict[str, Any]] = []
        direct_refresh_targets: list[dict[str, Any]] = []

        for veh in targets:
            if veh.get("wake_entity"):
                wake_targets.append(veh)
            elif veh.get("refresh_entity"):
                direct_refresh_targets.append(veh)

        # 1. Press Wake Up buttons (e.g. Tesla) and direct Refresh buttons (e.g. Porsche)
        for veh in wake_targets:
            _LOGGER.info(
                "GridIQ EV (%s): waking %s via %s",
                reason,
                veh["name"],
                veh["wake_entity"],
            )
            await _press_button(coordinator, veh["wake_entity"])

        for veh in direct_refresh_targets:
            _LOGGER.info(
                "GridIQ EV (%s): refreshing %s via %s",
                reason,
                veh["name"],
                veh["refresh_entity"],
            )
            await _press_button(coordinator, veh["refresh_entity"])

        # 2. If any vehicle needed Wake Up first, wait ~30s for modem then Force Data Update
        follow_up_refreshes = [v for v in wake_targets if v.get("refresh_entity")]
        if follow_up_refreshes:
            await asyncio.sleep(_WAKE_MODEM_DELAY_S)
            for veh in follow_up_refreshes:
                _LOGGER.info(
                    "GridIQ EV (%s): forcing data update for %s via %s",
                    reason,
                    veh["name"],
                    veh["refresh_entity"],
                )
                await _press_button(coordinator, veh["refresh_entity"])

        # 3. Allow fresh vehicle states to settle, then re-evaluate EV controller
        await asyncio.sleep(_POST_REFRESH_SETTLE_S)
    finally:
        rt["refresh_in_progress"] = False

    await coordinator.async_run_ev_controller()


def _parse_iog_dispatches(
    coordinator: GridIQCoordinator,
) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """Read Octopus Intelligent Dispatching state and planned/completed slots."""
    eid = coordinator.get_entity_id(CONF_INTELLIGENT_DISPATCHING)
    if not eid:
        return False, [], []
    st = coordinator.hass.states.get(eid)
    if st is None:
        return False, [], []

    iog_active = str(st.state).strip().lower() == "on"
    attrs = st.attributes or {}

    def _clean_slots(raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            start = item.get("start")
            end = item.get("end")
            if start and end:
                out.append(
                    {
                        "start": start.isoformat() if isinstance(start, datetime) else str(start),
                        "end": end.isoformat() if isinstance(end, datetime) else str(end),
                        "source": str(item.get("source") or "smart-charge"),
                    }
                )
        return out

    planned = _clean_slots(attrs.get("planned_dispatches"))
    completed = _clean_slots(attrs.get("completed_dispatches"))
    return iog_active, planned, completed


def _current_midday_window_id(now_local: datetime) -> str:
    """Return identifier for current midday-to-midday Intelligent Octopus Go 6h window."""
    anchor = now_local.date() if now_local.hour >= 12 else (now_local.date() - timedelta(days=1))
    return anchor.isoformat()


def _detect_vehicle(
    vehicles: list[dict[str, Any]],
    override: str,
    charger_connected: bool,
    connected_elapsed_s: float,
    refresh_in_progress: bool,
) -> tuple[dict[str, Any] | None, bool, bool]:
    """Determine active vehicle, returning (vehicle_dict_or_none, is_guest, detection_pending)."""
    if not charger_connected:
        return None, False, False

    ov_norm = str(override or "Auto-Detect").strip()
    if ov_norm and ov_norm != "Auto-Detect":
        if ov_norm.lower() == "guest":
            return None, True, False
        for veh in vehicles:
            if veh["name"].lower() == ov_norm.lower():
                return veh, False, False

    plugged = [v for v in vehicles if v.get("plugged_in") is True]
    if len(plugged) == 1:
        return plugged[0], False, False

    if len(plugged) > 1:
        plugged.sort(key=lambda v: float(v.get("plugged_changed_ts") or 0.0), reverse=True)
        return plugged[0], False, refresh_in_progress

    if refresh_in_progress or connected_elapsed_s < _DETECTION_GRACE_S:
        return None, False, True

    return None, True, False


async def _set_charger_state(
    coordinator: GridIQCoordinator,
    *,
    should_charge: bool,
    target_amps: int,
    manage_mode_manual: bool,
) -> None:
    """Write desired EVCS mode, current limit, and start/stop switch only on changes."""
    cfg = coordinator.config
    backend = str(cfg.get(CONF_EV_CHARGER_BACKEND) or EV_BACKEND_VICTRON_GX)
    if backend == EV_BACKEND_ADVISORY:
        return

    # 1. Ensure charger mode is Manual when GridIQ is actively steering start/stop & current
    mode_eid = coordinator.get_entity_id(CONF_EV_MODE_ENTITY)
    if manage_mode_manual and mode_eid and coordinator.hass.services.has_service("select", "select_option"):
        st = coordinator.hass.states.get(mode_eid)
        if st is not None:
            cur_mode = str(st.state).strip().lower()
            if cur_mode != "manual":
                opts = st.attributes.get("options") or []
                manual_opt = next((str(o) for o in opts if str(o).strip().lower() == "manual"), None)
                if manual_opt:
                    try:
                        await coordinator.hass.services.async_call(
                            "select",
                            "select_option",
                            {"entity_id": mode_eid, "option": manual_opt},
                            blocking=True,
                        )
                    except Exception as err:
                        _LOGGER.warning("GridIQ failed setting EVCS mode %s -> Manual: %s", mode_eid, err)

    # 2. Set current limit (A) before starting charge
    curr_eid = coordinator.get_entity_id(CONF_EV_CURRENT_LIMIT_ENTITY)
    if should_charge and target_amps >= DEFAULT_EV_MIN_AMPS and curr_eid:
        st = coordinator.hass.states.get(curr_eid)
        cur_val: float | None = None
        if st is not None and st.state not in ("unknown", "unavailable", None, ""):
            try:
                cur_val = float(st.state)
            except (ValueError, TypeError):
                pass
        if cur_val is None or abs(cur_val - float(target_amps)) >= 0.5:
            domain = curr_eid.split(".", 1)[0]
            svc_domain = "number" if domain == "number" else "input_number"
            if coordinator.hass.services.has_service(svc_domain, "set_value"):
                try:
                    await coordinator.hass.services.async_call(
                        svc_domain,
                        "set_value",
                        {"entity_id": curr_eid, "value": float(target_amps)},
                        blocking=True,
                    )
                except Exception as err:
                    _LOGGER.warning("GridIQ failed setting EV current %s -> %sA: %s", curr_eid, target_amps, err)

    # 3. Start / Stop switch
    sw_eid = coordinator.get_entity_id(CONF_EV_CHARGE_SWITCH_ENTITY)
    if sw_eid:
        st = coordinator.hass.states.get(sw_eid)
        cur_on = bool(st and str(st.state).strip().lower() == "on")
        if cur_on != should_charge:
            domain = sw_eid.split(".", 1)[0]
            svc_domain = "switch" if domain == "switch" else "homeassistant"
            service = "turn_on" if should_charge else "turn_off"
            if coordinator.hass.services.has_service(svc_domain, service):
                try:
                    await coordinator.hass.services.async_call(
                        svc_domain,
                        service,
                        {"entity_id": sw_eid},
                        blocking=True,
                    )
                except Exception as err:
                    _LOGGER.warning("GridIQ failed switching EV charger %s -> %s: %s", sw_eid, service, err)


async def _sync_iog_smart_charge_switch(
    coordinator: GridIQCoordinator, pause_for_solar: bool
) -> None:
    """Pause Octopus Smart Charge during profitable solar excess and restore afterward."""
    rt = _get_runtime(coordinator)
    sw_eid = coordinator.get_entity_id(CONF_INTELLIGENT_SMART_CHARGE_SWITCH)
    if not sw_eid:
        rt["iog_smart_charge_paused"] = False
        return

    st = coordinator.hass.states.get(sw_eid)
    if st is None:
        return
    is_on = str(st.state).strip().lower() == "on"

    if pause_for_solar:
        if is_on and coordinator.hass.services.has_service("switch", "turn_off"):
            try:
                await coordinator.hass.services.async_call(
                    "switch", "turn_off", {"entity_id": sw_eid}, blocking=True
                )
                rt["iog_smart_charge_paused"] = True
                _LOGGER.info("GridIQ EV: paused Octopus Smart Charge (%s) for profitable solar excess", sw_eid)
            except Exception as err:
                _LOGGER.warning("GridIQ failed pausing Octopus Smart Charge %s: %s", sw_eid, err)
    elif rt.get("iog_smart_charge_paused"):
        if not is_on and coordinator.hass.services.has_service("switch", "turn_on"):
            try:
                await coordinator.hass.services.async_call(
                    "switch", "turn_on", {"entity_id": sw_eid}, blocking=True
                )
                _LOGGER.info("GridIQ EV: restored Octopus Smart Charge (%s)", sw_eid)
            except Exception as err:
                _LOGGER.warning("GridIQ failed restoring Octopus Smart Charge %s: %s", sw_eid, err)
        rt["iog_smart_charge_paused"] = False


async def async_run_ev_controller(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Evaluate EV presence, geofence veto, solar/tariff rules, phase headroom, and hardware writes."""
    cfg = coordinator.config
    rt = _get_runtime(coordinator)
    now_local = dt_util.now()
    now_mono = time.monotonic()

    ev_backend = str(cfg.get(CONF_EV_CHARGER_BACKEND) or EV_BACKEND_VICTRON_GX)
    wiring_pos = str(cfg.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
    ev_phase_mode = str(cfg.get(CONF_EV_PHASE_MODE) or PHASE_THREE)
    ev_phases = 1 if ev_phase_mode == PHASE_SINGLE else 3

    ev_auto_enabled = bool(coordinator.controls.get("ev_automation_enable", True))
    allow_iog_solar = bool(coordinator.controls.get("ev_allow_iog_solar", True))
    ev_mode = str(coordinator.controls.get("ev_mode") or "Auto")
    vehicle_override = str(coordinator.controls.get("ev_vehicle_override") or "Auto-Detect")

    boost_amps = max(
        DEFAULT_EV_MIN_AMPS,
        min(DEFAULT_EV_MAX_AMPS, int(round(float(coordinator.controls.get("ev_boost_amps", DEFAULT_EV_BOOST_AMPS))))),
    )
    solar_buffer_soc = float(coordinator.controls.get("ev_solar_buffer_soc", DEFAULT_EV_SOLAR_BUFFER_SOC))
    phase_limit_kw = max(3.0, float(coordinator.controls.get("ev_phase_limit_kw", 11.0)))
    free_energy_cap_kwh = max(0.0, float(coordinator.controls.get("free_energy_cap", 0.0)))

    # 1. Live Charger Telemetry
    ev_power_kw = max(0.0, coordinator.get_power_kw(CONF_EV_POWER, 0.0))
    ev_p1 = max(0.0, coordinator.get_power_kw(CONF_EV_POWER_L1, 0.0))
    ev_p2 = max(0.0, coordinator.get_power_kw(CONF_EV_POWER_L2, 0.0))
    ev_p3 = max(0.0, coordinator.get_power_kw(CONF_EV_POWER_L3, 0.0))
    if ev_power_kw <= 0.01 and (ev_p1 + ev_p2 + ev_p3) > 0.05:
        ev_power_kw = ev_p1 + ev_p2 + ev_p3
    if ev_phases == 3 and ev_power_kw > 0.05 and (ev_p1 + ev_p2 + ev_p3) <= 0.01:
        ev_p1 = ev_p2 = ev_p3 = ev_power_kw / 3.0
    elif ev_phases == 1 and ev_p1 <= 0.01:
        ev_p1 = ev_power_kw

    raw_status = coordinator.get_str(CONF_EV_STATUS_ENTITY, "")
    charger_raw_status, charger_connected, charger_charging = _parse_charger_status(
        raw_status or None, ev_power_kw
    )

    actual_limit_a: float | None = None
    curr_eid = coordinator.get_entity_id(CONF_EV_CURRENT_LIMIT_ENTITY)
    if curr_eid:
        st_lim = coordinator.hass.states.get(curr_eid)
        if st_lim and st_lim.state not in ("unknown", "unavailable", None, ""):
            try:
                actual_limit_a = float(st_lim.state)
            except (ValueError, TypeError):
                pass

    disp_live = read_evcs_display_control(coordinator)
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
        rt["session_kwh"] = 0.0
        rt["session_solar_kwh"] = 0.0
        rt["session_cost_gbp"] = 0.0
    elif not charger_connected:
        rt["connected_since_mono"] = 0.0
        rt["plugin_refresh_done"] = False
        rt["solar_active"] = False
    rt["was_connected"] = charger_connected

    connected_elapsed_s = (
        max(0.0, now_mono - rt["connected_since_mono"])
        if charger_connected and rt["connected_since_mono"] > 0
        else 0.0
    )

    # Read tariffs & live energy context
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

    batt_soc = coordinator.get_float(CONF_BATTERY_SOC, 50.0)
    pv_kw = max(0.0, coordinator.get_power_kw(CONF_PV_POWER, 0.0))
    home_kw = max(0.0, coordinator.get_power_kw(CONF_HOME_POWER, 0.0))

    if charger_connected and ev_power_kw > 0.05 and dt_s > 0:
        d_kwh = (ev_power_kw * dt_s) / 3600.0
        rt["session_kwh"] += d_kwh
        non_ev_home = max(0.0, home_kw - ev_power_kw) if wiring_pos == EV_WIRING_AC_OUT else home_kw
        solar_avail = max(0.0, pv_kw - non_ev_home)
        solar_frac = min(1.0, solar_avail / max(0.05, ev_power_kw))
        rt["session_solar_kwh"] += d_kwh * solar_frac
        grid_frac = max(0.0, 1.0 - solar_frac)
        rt["session_cost_gbp"] += d_kwh * grid_frac * max(0.0, import_rate_gbp)

    # Prefer hardware session energy sensor when populated
    hw_session_kwh = coordinator.get_float(CONF_EV_SESSION_ENERGY_ENTITY, -1.0)
    session_kwh = hw_session_kwh if hw_session_kwh >= 0.0 else rt["session_kwh"]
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

    detected_veh, is_guest, detection_pending = _detect_vehicle(
        vehicles,
        vehicle_override,
        charger_connected,
        connected_elapsed_s,
        rt["refresh_in_progress"],
    )

    # 4. Octopus IOG 6-Hour Allowance Tracker & Windows
    iog_active, planned_dispatches, completed_dispatches = _parse_iog_dispatches(coordinator)
    in_offpeak = _is_in_offpeak_window(coordinator, now_local)
    free_cal_eid = coordinator.get_entity_id(CONF_FREE_ENERGY_CALENDAR)
    free_energy_active = bool(
        free_cal_eid and coordinator.get_str(CONF_FREE_ENERGY_CALENDAR, "").lower() == "on"
    )
    free_session_grid_kwh = float(
        coordinator.data.get("free_energy_session_grid_kwh") or 0.0
    )
    free_cap_reached = bool(
        free_energy_active
        and free_energy_cap_kwh > 0.0
        and free_session_grid_kwh >= free_energy_cap_kwh
    )

    win_id = _current_midday_window_id(now_local)
    if rt["last_iog_window_id"] != win_id:
        rt["last_iog_window_id"] = win_id
        rt["iog_used_seconds"] = 0.0
    if iog_active and charger_charging and dt_s > 0:
        rt["iog_used_seconds"] += dt_s

    iog_used_hours = round(rt["iog_used_seconds"] / 3600.0, 2)
    iog_cap_hours = DEFAULT_EV_IOG_CAP_HOURS
    iog_cap_reached = iog_used_hours >= iog_cap_hours

    # 5. 3-Phase Load Headroom & Overload Guard
    if coordinator.is_three_phase or ev_phases == 3:
        house_phases = {
            "L1": abs(coordinator.get_power_kw(CONF_PHASE_L1, 0.0)),
            "L2": abs(coordinator.get_power_kw(CONF_PHASE_L2, 0.0)),
            "L3": abs(coordinator.get_power_kw(CONF_PHASE_L3, 0.0)),
        }
        ev_phase_map = {"L1": round(ev_p1, 2), "L2": round(ev_p2, 2), "L3": round(ev_p3, 2)}
    else:
        house_phases = {"L1": abs(home_kw)}
        ev_phase_map = {"L1": round(ev_power_kw, 2)}

    max_non_ev_phase_kw = 0.0
    max_total_phase_kw = 0.0
    for ph, h_kw in house_phases.items():
        e_kw = ev_phase_map.get(ph, 0.0)
        tot_kw = max(h_kw, e_kw) if wiring_pos == EV_WIRING_AC_OUT else (h_kw + e_kw)
        non_ev_kw = max(0.0, tot_kw - e_kw)
        max_non_ev_phase_kw = max(max_non_ev_phase_kw, non_ev_kw)
        max_total_phase_kw = max(max_total_phase_kw, tot_kw)

    headroom_kw = max(0.0, phase_limit_kw - max_non_ev_phase_kw)
    phase_guard_max_amps = int((headroom_kw * 1000.0) / _VOLTAGE_V)

    # 6. Charging Decision Engine
    veh_max_amps = int(detected_veh["max_amps"]) if detected_veh else DEFAULT_EV_MAX_AMPS
    veh_soc = detected_veh["soc_pct"] if detected_veh else None
    veh_target_soc = float(detected_veh["target_soc_pct"]) if detected_veh else DEFAULT_EV_TARGET_SOC
    veh_control = detected_veh["control"] if detected_veh else EV_CONTROL_GRIDIQ
    soc_reached = veh_soc is not None and veh_soc >= veh_target_soc

    # Excess solar calculation with 2% battery buffer hysteresis
    non_ev_total_kw = (
        max(0.0, home_kw - ev_power_kw) if wiring_pos == EV_WIRING_AC_OUT else home_kw
    )
    surplus_solar_kw = max(0.0, pv_kw - non_ev_total_kw)
    min_solar_kw = (DEFAULT_EV_MIN_AMPS * _VOLTAGE_V * ev_phases) / 1000.0
    buf_threshold = (solar_buffer_soc - 2.0) if rt["solar_active"] else solar_buffer_soc
    solar_ready = batt_soc >= buf_threshold and surplus_solar_kw >= (min_solar_kw * 0.9)
    solar_amps = int((surplus_solar_kw * 1000.0) / (_VOLTAGE_V * ev_phases))

    should_charge = False
    desired_amps = 0
    manage_mode_manual = True
    pause_iog_for_solar = False
    status_label = "Disconnected"
    reason = "No vehicle connected to EV charger."

    if not ev_auto_enabled:
        status_label = "Manual (Paused)"
        reason = "EV Automation is OFF — manual Victron app & display control active."
        manage_mode_manual = False
    elif not charger_connected:
        status_label = "Disconnected"
        reason = "Plug in a vehicle to begin automatic identification and scheduling."
        manage_mode_manual = False
    elif free_cap_reached:
        status_label = "Free Cap Reached"
        reason = f"Shared Free Energy cap ({free_energy_cap_kwh:.1f} kWh) reached — charging stopped."
    elif ev_mode == "Hold / Stop":
        status_label = "Held (Manual)"
        reason = "EV Charge Mode set to Hold / Stop."
    elif ev_mode == "Boost Now":
        should_charge = True
        desired_amps = min(boost_amps, veh_max_amps)
        status_label = "Boost Charging"
        reason = f"Boost Now active at {desired_amps}A ({(desired_amps * _VOLTAGE_V * ev_phases / 1000.0):.1f} kW)."
    elif soc_reached:
        status_label = "Target SoC Reached"
        reason = f"{detected_veh['name']} reached {veh_soc:.0f}% (target {veh_target_soc:.0f}%)."
    elif detection_pending and not iog_active:
        status_label = "Identifying Vehicle"
        reason = (
            "Refreshing home vehicle telemetry to confirm which car is plugged in."
            if rt["refresh_in_progress"]
            else "Waiting for plugged-in vehicle telemetry to report."
        )
    elif ev_mode == "Solar Excess":
        if solar_ready:
            rt["solar_active"] = True
            should_charge = True
            desired_amps = max(DEFAULT_EV_MIN_AMPS, min(veh_max_amps, solar_amps))
            pause_iog_for_solar = veh_control == EV_CONTROL_OCTOPUS_IOG and allow_iog_solar
            status_label = "Solar Excess Charging"
            reason = f"Charging from {surplus_solar_kw:.1f} kW surplus PV (house battery {batt_soc:.0f}% ≥ {solar_buffer_soc:.0f}%)."
        else:
            rt["solar_active"] = False
            status_label = "Waiting for Solar"
            reason = f"Need battery ≥ {solar_buffer_soc:.0f}% (now {batt_soc:.0f}%) and ≥ {min_solar_kw:.1f} kW surplus PV."
    else:
        # Auto Mode
        if veh_control == EV_CONTROL_OCTOPUS_IOG:
            if free_energy_active:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Free Energy Charging"
                reason = "Octopus Free Energy session active."
            elif iog_active and not iog_cap_reached:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Octopus IOG Active"
                reason = f"Intelligent Octopus Go slot active ({iog_used_hours:.1f}/{iog_cap_hours:.0f}h used)."
            elif in_offpeak:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Off-Peak Charging"
                reason = "Standard off-peak window active."
            elif allow_iog_solar and solar_profitable and solar_ready:
                rt["solar_active"] = True
                should_charge = True
                desired_amps = max(DEFAULT_EV_MIN_AMPS, min(veh_max_amps, solar_amps))
                pause_iog_for_solar = True
                status_label = "Solar Excess (IOG)"
                reason = f"Export ({current_export_rate_p:.1f}p) ≤ Off-Peak ({offpeak_buy_rate_p:.1f}p); using {surplus_solar_kw:.1f} kW surplus PV."
            else:
                rt["solar_active"] = False
                status_label = "IOG Cap Reached" if iog_cap_reached else "Waiting for IOG Slot"
                reason = (
                    "6-hour IOG allowance reached — holding until off-peak."
                    if iog_cap_reached
                    else "Holding outside off-peak — awaiting next Octopus Intelligent Go slot."
                )
        else:
            # GridIQ Smart-Managed Vehicle (or Guest)
            if free_energy_active:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Free Energy Charging"
                reason = "Octopus Free Energy session active."
            elif iog_active or in_offpeak:
                should_charge = True
                desired_amps = veh_max_amps
                status_label = "Off-Peak Charging" if in_offpeak else "Cheap Slot Charging"
                reason = "Charging at cheap off-peak / dynamic tariff rate."
            elif solar_profitable and solar_ready:
                rt["solar_active"] = True
                should_charge = True
                desired_amps = max(DEFAULT_EV_MIN_AMPS, min(veh_max_amps, solar_amps))
                status_label = "Solar Excess Charging"
                reason = f"Profitable solar excess ({surplus_solar_kw:.1f} kW PV, battery {batt_soc:.0f}%)."
            else:
                rt["solar_active"] = False
                status_label = "Holding for Off-Peak"
                reason = (
                    f"Holding during peak rate (export {current_export_rate_p:.1f}p > off-peak {offpeak_buy_rate_p:.1f}p)."
                    if not solar_profitable
                    else "Waiting for off-peak window or excess solar above house battery buffer."
                )

    # Apply 3-phase overload guard clamp
    throttled_by_phase_guard = False
    target_amps = desired_amps
    if should_charge:
        if phase_guard_max_amps < DEFAULT_EV_MIN_AMPS:
            should_charge = False
            target_amps = 0
            throttled_by_phase_guard = True
            status_label = "Paused (Phase Guard)"
            reason = f"Phase load {max_non_ev_phase_kw:.1f} kW leaves insufficient headroom below {phase_limit_kw:.1f} kW limit."
        elif desired_amps > phase_guard_max_amps:
            target_amps = max(DEFAULT_EV_MIN_AMPS, phase_guard_max_amps)
            throttled_by_phase_guard = True

    # 7. Execute Hardware Writes (only when EV Automation is ON)
    if ev_auto_enabled:
        await _sync_iog_smart_charge_switch(coordinator, pause_iog_for_solar)
        await _set_charger_state(
            coordinator,
            should_charge=should_charge,
            target_amps=target_amps,
            manage_mode_manual=manage_mode_manual,
        )
    else:
        await _sync_iog_smart_charge_switch(coordinator, False)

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

    attrs: dict[str, Any] = {
        "ev_backend": ev_backend,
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
        "detection_pending": detection_pending,
        "vehicle_soc_pct": veh_soc,
        "vehicle_target_soc_pct": veh_target_soc,
        "target_amps": target_amps if should_charge else 0,
        "actual_current_limit_a": actual_limit_a,
        "display_control_enabled": disp_live,
        "ev_mode": ev_mode,
        "ev_automation_enabled": ev_auto_enabled,
        "session_kwh": round(session_kwh, 2),
        "session_solar_pct": round(session_solar_pct, 0),
        "session_cost_gbp": round(rt["session_cost_gbp"], 2),
        "iog_active": iog_active,
        "iog_used_hours": iog_used_hours,
        "iog_cap_hours": iog_cap_hours,
        "iog_cap_reached": iog_cap_reached,
        "iog_smart_charge_paused_by_gridiq": bool(rt.get("iog_smart_charge_paused", False)),
        "planned_dispatches": planned_dispatches,
        "completed_dispatches": completed_dispatches,
        "current_export_rate_p": current_export_rate_p,
        "offpeak_buy_rate_p": offpeak_buy_rate_p,
        "solar_profitable": solar_profitable,
        "throttled_by_phase_guard": throttled_by_phase_guard,
        "max_phase_load_kw": round(max_total_phase_kw, 2),
        "phase_limit_kw": round(phase_limit_kw, 1),
        "free_energy_cap_reached": free_cap_reached,
        "free_energy_session_grid_kwh": round(free_session_grid_kwh, 2),
        "free_energy_cap_kwh": round(free_energy_cap_kwh, 1),
        "refresh_in_progress": bool(rt["refresh_in_progress"]),
        "last_vehicle_refresh": rt["last_refresh_iso"],
        "reason": reason,
        "last_updated": now_local.isoformat(),
        "vehicles": [
            {
                "id": v["id"],
                "name": v["name"],
                "control": v["control"],
                "max_amps": v["max_amps"],
                "plugged_in": v["plugged_in"],
                "home": v["home"],
                "stale_away_veto": v["stale_away_veto"],
                "soc_pct": v["soc_pct"],
                "target_soc_pct": v["target_soc_pct"],
                "has_refresh": bool(v.get("wake_entity") or v.get("refresh_entity")),
            }
            for v in vehicles
        ],
    }

    coordinator.data["ev_status"] = status_label
    coordinator.data["ev_status_attrs"] = attrs
    coordinator.data["ev_detected_vehicle"] = detected_name
    coordinator.data["ev_session_cost_gbp"] = round(rt["session_cost_gbp"], 2)
    coordinator.data["ev_iog_smart_hours"] = iog_used_hours
    coordinator.data["ev_grid_funded_ac_out"] = bool(
        ev_auto_enabled
        and wiring_pos == EV_WIRING_AC_OUT
        and should_charge
        and ev_mode != "Boost Now"
        and not rt["solar_active"]
    )
    return attrs


# Backwards-compatible alias
async_execute_ev_control = async_run_ev_controller
