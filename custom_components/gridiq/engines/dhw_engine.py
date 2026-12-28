"""Domestic Hot Water (DHW) cost optimizer and hardware-agnostic boost trigger."""

from __future__ import annotations

import asyncio
import datetime
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import HeatPumpIntent, HeatPumpIntentType
from ..adapters.registry import resolve_heatpump_adapter
from ..const import (
    CONF_DHW_CYLINDER_TEMP,
    CONF_DHW_SCHEDULE_ENTITY,
    CONF_EBUSD_PREFIX,
    DEFAULT_DHW_CUSTOM_START_HOUR,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_MINS,
    CONF_DIVERTER_BOOST_TARGET,
    CONF_DIVERTER_EXPORT_GUARD,
    CONF_DIVERTER_POWER,
    CONF_DIVERTER_STATUS_ENTITY,
    DEFAULT_DIVERTER_BOOST_MINS,
    DEFAULT_DIVERTER_EXPORT_GUARD,
    DEFAULT_DIVERTER_BOOST_TARGET,
    DEFAULT_HEATPUMP_MODEL,
)
from .heatpump_profiles import get_heatpump_profile, get_profile_cop
from .helpers import (
    get_active_offpeak_span,
    get_next_offpeak_start,
    get_offpeak_windows,
    is_dt_in_offpeak,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_FIXED_DHW_SLOTS: dict[str, tuple[int, float, str]] = {
    "Morning (06:00)": (6, 2.8, "Heat Pump (Scheduled 06:00)"),
    "Midday (13:00)": (13, 4.0, "Heat Pump (Scheduled 13:00)"),
    "Evening (17:00)": (17, 3.2, "Heat Pump (Scheduled 17:00)"),
}


def _resolve_offpeak_dhw_start(
    coordinator: GridIQCoordinator, duration_mins: int
) -> str:
    """Pick an optimal start HH:MM:SS inside the user's configured off-peak period."""
    now = dt_util.now().replace(tzinfo=None)
    windows = get_offpeak_windows(coordinator)
    span = get_active_offpeak_span(now, windows)
    if span is None:
        nxt = get_next_offpeak_start(now, windows, max_lookahead_hours=48)
        if nxt is not None:
            span = get_active_offpeak_span(nxt, windows)

    if span is None:
        return "02:00:00"

    win_start, win_end = span
    run_mins = max(30, duration_mins)
    # Aim to finish ~30 minutes before off-peak ends, clamped to window start
    ideal_start = win_end - datetime.timedelta(minutes=run_mins + 30)
    chosen_start = max(win_start, ideal_start)
    if chosen_start >= win_end:
        chosen_start = win_start
    return chosen_start.strftime("%H:%M:00")


_EBUSD_DAY_NAMES: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def _format_hour_hhmmss(hour_float: float) -> str:
    """Format a float hour (e.g. 4.5 -> '04:30:00') cleanly."""
    h_clamped = max(0.0, min(23.5, float(hour_float)))
    hh = int(h_clamped)
    mm = int(round((h_clamped - hh) * 60.0))
    if mm >= 60:
        hh = (hh + 1) % 24
        mm = 0
    return f"{hh:02d}:{mm:02d}:00"


def _parse_timer_start_hhmm(raw: str) -> str | None:
    """Extract first HH:MM start time from an eBUSd HwcTimer string (e.g. '04:30;05:30;-;-')."""
    txt = str(raw or "").strip()
    if not txt or txt.lower() in ("unknown", "unavailable", "none", "-", "-:-"):
        return None
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", txt)
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}:00"


def _detect_ebusd_controller_circuit(hass: Any) -> str | None:
    """Detect the Vaillant controller circuit name (basv, 720, 700, ctlv2) from existing read-only eBUSd sensors."""
    found_circuits: set[str] = set()
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith("sensor.") or "ebusd" not in eid:
            continue
        m = re.search(r"ebusd_([a-z0-9]+)_", eid)
        if m:
            found_circuits.add(m.group(1))
    for preferred in ("basv", "basv3", "720", "700", "ctlv2", "ctlv3"):
        if preferred in found_circuits:
            return "basv" if preferred.startswith("basv") else preferred
    return None


def _resolve_controller_dhw_setpoint(
    coordinator: GridIQCoordinator,
) -> tuple[float | None, str]:
    """Read DHW target temperature (HwcTempDesired) passively from eBUSd sensors/numbers (never writes)."""
    hass = coordinator.hass
    candidates: list[tuple[int, float]] = []
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith(("sensor.", "number.")) or "ebusd" not in eid:
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if "hwctempdesired" not in compact:
            continue
        raw_s = str(getattr(st, "state", "") or "").strip()
        if not raw_s or raw_s.lower() in ("unknown", "unavailable", "none"):
            continue
        try:
            val = float(raw_s)
        except (TypeError, ValueError):
            continue
        if 35.0 <= val <= 70.0:
            prio = 0 if eid.startswith("sensor.") else 1
            candidates.append((prio, round(val, 1)))
    if candidates:
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1], "Controller (eBUSd)"
    return None, ""


async def _async_maybe_poll_ebusd_dhw_timer(
    coordinator: GridIQCoordinator,
    now: datetime.datetime,
    *,
    poll_timer: bool = True,
    poll_setpoint: bool = False,
) -> bool:
    """Built-in read-only eBUSd /get refresh for HwcTimer_<Day> and HwcTempDesired (zero user setup, never writes /set)."""
    hass = coordinator.hass
    if not hass.services.has_service("mqtt", "publish"):
        return False
    circuit = _detect_ebusd_controller_circuit(hass)
    if not circuit:
        return False

    rt_key = "_ebusd_dhw_timer_poll_meta"
    meta = getattr(coordinator, rt_key, None)
    today_key = now.strftime("%Y-%m-%d")
    now_ts = now.timestamp()
    # Rate-limit: wait 12h if already polled & resolved, or 5 min if still unknown so transient bus delays recover
    cooldown_s = 300.0 if poll_timer else 43200.0
    if isinstance(meta, dict) and meta.get("date") == today_key and (now_ts - float(meta.get("ts", 0))) < cooldown_s:
        return False

    prefix = str(coordinator.config.get(CONF_EBUSD_PREFIX) or "ebusd").strip().strip("/") or "ebusd"
    today_day = _EBUSD_DAY_NAMES[now.weekday()]
    tom_day = _EBUSD_DAY_NAMES[(now.weekday() + 1) % 7]
    setattr(coordinator, rt_key, {"date": today_key, "ts": now_ts})

    topics: list[str] = []
    if poll_timer:
        topics.append(f"{prefix}/{circuit}/HwcTimer_{today_day}/get")
        topics.append(f"{prefix}/{circuit}/HwcTimer_{tom_day}/get")
    if poll_setpoint:
        topics.append(f"{prefix}/{circuit}/HwcTempDesired/get")

    published = False
    for topic in topics:
        try:
            await hass.services.async_call(
                "mqtt",
                "publish",
                {"topic": topic, "payload": ""},
                blocking=False,
            )
            published = True
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GridIQ read-only eBUSd /get skipped (%s): %s", topic, err)
            break
    return published


def _resolve_controller_dhw_start(
    coordinator: GridIQCoordinator, now: datetime.datetime
) -> tuple[str | None, str]:
    """Read upcoming DHW start time from mapped CONF_DHW_SCHEDULE_ENTITY or live Vaillant eBUSd HwcTimer sensors."""
    hass = coordinator.hass
    sched_eid = str(coordinator.config.get(CONF_DHW_SCHEDULE_ENTITY) or "").strip()
    if sched_eid:
        st = hass.states.get(sched_eid)
        if st is not None:
            attrs = st.attributes or {}
            if sched_eid.startswith("schedule."):
                nxt = attrs.get("next_event")
                if nxt is not None:
                    try:
                        dt_nxt = (
                            nxt
                            if isinstance(nxt, datetime.datetime)
                            else datetime.datetime.fromisoformat(str(nxt).replace("Z", "+00:00"))
                        )
                        return dt_nxt.strftime("%H:%M:00"), "HA Schedule"
                    except Exception:  # noqa: BLE001
                        pass
            parsed = _parse_timer_start_hhmm(str(st.state))
            if parsed:
                return parsed, "Schedule Sensor"

    today_name = _EBUSD_DAY_NAMES[now.weekday()].lower()
    # Collect matching eBUSd timer sensors, skipping `_to` / `_to_2` / `_to_3` end-time entities
    # and ranking `_from` -> `_from_2` -> `_from_3` -> combined sensor cleanly.
    candidates: list[tuple[int, str, str]] = []
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if not eid.startswith("sensor.") or "ebusd" not in eid:
            continue
        compact = re.sub(r"[^a-z0-9]+", "", eid)
        if ("hwctimer" not in compact and "hwtimer" not in compact) or today_name not in compact:
            continue
        if re.search(r"_to(?:_\d+)?$", eid):
            continue
        m_from = re.search(r"_from(?:_(\d+))?$", eid)
        if m_from:
            slot_idx = int(m_from.group(1)) if m_from.group(1) else 1
            prio = slot_idx
        else:
            prio = 10
        candidates.append((prio, eid, str(getattr(st, "state", "") or "")))

    candidates.sort(key=lambda item: (item[0], item[1]))
    for _prio, _eid, raw_state in candidates:
        parsed = _parse_timer_start_hhmm(raw_state)
        if parsed:
            return parsed, "Controller Timer (eBUSd)"

    return None, ""


def _resolve_dhw_cops(
    coordinator: GridIQCoordinator,
    profile: Any,
    telemetry: Any,
    outdoor_temp_c: float,
) -> tuple[float, float, str]:
    """Resolve realistic night & day DHW COPs from measured seasonal SPF / unit COP or EN 14511 W55 curve."""
    base_w55_ref = max(1.8, float(get_profile_cop(profile, 7.0, 52.0)))
    oat_night = max(-10.0, min(22.0, outdoor_temp_c - 2.0))
    oat_day = max(-8.0, min(25.0, outdoor_temp_c + 2.5))
    curve_night = max(1.6, float(get_profile_cop(profile, oat_night, 52.0)))
    curve_day = max(1.8, float(get_profile_cop(profile, oat_day, 52.0)))

    measured_dhw_cop: float | None = None
    source = "EN 14511 W55 Profile"
    try:
        from .thermal_learner import compute_spf_summary
        spf_sum = compute_spf_summary(coordinator)
        spf_dhw = (spf_sum.get("seasonal") or {}).get("dhw_spf")
        if spf_dhw is not None and 1.5 <= float(spf_dhw) <= 5.5:
            measured_dhw_cop = float(spf_dhw)
            source = "Measured DHW SPF"
    except Exception:  # noqa: BLE001
        pass

    if measured_dhw_cop is None and telemetry.seasonal_cop_hwc is not None:
        if 1.5 <= float(telemetry.seasonal_cop_hwc) <= 5.5:
            measured_dhw_cop = float(telemetry.seasonal_cop_hwc)
            source = "Unit Seasonal DHW COP"

    if measured_dhw_cop is not None:
        cop_night = max(1.6, min(5.5, measured_dhw_cop * (curve_night / base_w55_ref)))
        cop_day = max(1.8, min(5.8, measured_dhw_cop * (curve_day / base_w55_ref)))
        return round(cop_night, 2), round(cop_day, 2), source

    return round(curve_night, 2), round(curve_day, 2), source


async def async_run_dhw_optimizer(coordinator: GridIQCoordinator) -> None:
    """Compare Heat Pump / Diverter DHW costs or model an autonomous DHW timer schedule."""
    controls = coordinator.controls
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    telemetry = adapter.read_telemetry(coordinator.hass, coordinator.config)
    profile = get_heatpump_profile(
        str(controls.get("heatpump_model", DEFAULT_HEATPUMP_MODEL))
    )

    from .plan_overrides import get_active_plan_override

    _ov_dhw = get_active_plan_override(coordinator)
    if _ov_dhw and _ov_dhw.get("pause_dhw"):
        coordinator.data["dhw_result"] = "Paused (Away)"
        coordinator.data["dhw_result_attrs"] = {
            "recommended_method": "Paused (Holiday / Away Override)",
            "recommended_start": None,
            "plan_override": _ov_dhw.get("label"),
        }
        return

    schedule_mode = str(controls.get("hp_dhw_schedule", "Auto (Optimizer)"))
    vol_liters = float(controls.get("dhw_volume", 300.0))
    manual_target_temp = float(controls.get("dhw_setpoint", 50.0))
    now = dt_util.now().replace(tzinfo=None)
    ctrl_time_str, ctrl_time_src = _resolve_controller_dhw_start(coordinator, now)
    ctrl_dhw_target_c, ctrl_dhw_target_src = _resolve_controller_dhw_setpoint(coordinator)

    want_timer_poll = (schedule_mode == "Controller / HA Schedule") and (ctrl_time_str is None)
    want_setpoint_poll = ctrl_dhw_target_c is None
    if want_timer_poll or want_setpoint_poll:
        did_poll = await _async_maybe_poll_ebusd_dhw_timer(
            coordinator,
            now,
            poll_timer=want_timer_poll,
            poll_setpoint=want_setpoint_poll,
        )
        if did_poll:
            # Give eBUSd ~1.2s to answer the bus read over MQTT, then re-read HA states immediately
            if getattr(coordinator.hass, "is_running", False):
                await asyncio.sleep(1.2)
            if ctrl_time_str is None:
                ctrl_time_str, ctrl_time_src = _resolve_controller_dhw_start(coordinator, now)
            if ctrl_dhw_target_c is None:
                ctrl_dhw_target_c, ctrl_dhw_target_src = _resolve_controller_dhw_setpoint(coordinator)

    is_shadow_now = caps.is_advisory_only or not bool(controls.get("mpc_master_switch", False))
    if ctrl_dhw_target_c is not None and controls.get("hp_curve_auto_sync", True) and (is_shadow_now or schedule_mode == "Controller / HA Schedule"):
        target_temp = ctrl_dhw_target_c
        dhw_setpoint_source = ctrl_dhw_target_src
    else:
        target_temp = manual_target_temp
        dhw_setpoint_source = "Dashboard Setpoint"

    has_cylinder_sensor = telemetry.dhw_temp_c is not None
    if has_cylinder_sensor and telemetry.dhw_temp_c is not None:
        current_temp = telemetry.dhw_temp_c
    else:
        fallback_temp = min(35.0, max(20.0, target_temp - 15.0))
        current_temp = (
            coordinator.get_float(CONF_DHW_CYLINDER_TEMP, fallback_temp)
            if coordinator.get_entity_id(CONF_DHW_CYLINDER_TEMP)
            else fallback_temp
        )

    from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity

    diverter_available = caps.supports_diverter_boost or bool(
        resolve_effective_diverter_power_entity(coordinator.config)
    )
    prev_attrs = dict(coordinator.data.get("dhw_result_attrs") or {})

    # Separate / gas / immersion-only water heating: exclude DHW from heat pump load
    if schedule_mode == "None / Separate":
        attrs: dict[str, Any] = {
            "winning_strategy": "None / Separate Water Heater",
            "target_start_time": "",
            "thermal_energy_req_kwh": 0.0,
            "expected_elec_kwh": 0.0,
            "expected_duration_mins": 0,
            "cylinder_temp_c": round(current_temp, 1) if has_cylinder_sensor else None,
            "has_cylinder_sensor": has_cylinder_sensor,
            "cylinder_temp_modelled": not has_cylinder_sensor,
            "dhw_schedule_mode": schedule_mode,
            "diverter_available": diverter_available,
            "heatpump_backend": adapter.adapter_id,
            "supports_dhw_boost": caps.supports_dhw_boost,
        }
        coordinator.data["dhw_result"] = "£0.00"
        coordinator.data["dhw_result_attrs"] = attrs
        return

    hp_power_kw = max(
        1.0,
        float(controls.get("hp_max_output", profile.max_output_kw))
        if profile.is_custom
        else float(profile.max_output_kw),
    )

    from .thermal_learner import get_dhw_learning_summary

    dhw_learn = get_dhw_learning_summary(coordinator)
    strat_factor = float(dhw_learn["strat_factor"]) if int(dhw_learn["strat_samples"]) >= 1 else 1.0
    raw_mixed_kwh = (
        0.0
        if current_temp >= target_temp
        else vol_liters * 0.00116 * (target_temp - current_temp)
    )
    thermal_kwh = raw_mixed_kwh * strat_factor
    duration_mins = round((thermal_kwh / hp_power_kw) * 60.0)

    buy_gbp = float(controls.get("offpeak_buy_price", 0.066))
    exp_gbp = float(controls.get("flat_export_price", 0.12))
    if buy_gbp > 1.0:
        buy_gbp /= 100.0
    if exp_gbp > 1.0:
        exp_gbp /= 100.0

    eff_oat = float(telemetry.outdoor_temp_c) if telemetry.outdoor_temp_c is not None else 9.0
    cop_night, cop_day, cop_source = _resolve_dhw_cops(coordinator, profile, telemetry, eff_oat)
    offpeak_start_str = _resolve_offpeak_dhw_start(coordinator, duration_mins)
    offpeak_windows = get_offpeak_windows(coordinator)

    dhw_time_source = "Off-Peak Optimizer"
    effective_cop = cop_night

    if schedule_mode == "Controller / HA Schedule":
        chosen_time = ctrl_time_str or offpeak_start_str
        dhw_time_source = ctrl_time_src if ctrl_time_str else "Off-Peak Fallback (No Timer Read)"
        slot_hr = int(chosen_time.split(":")[0])
        slot_min = int(chosen_time.split(":")[1])
        slot_dt = now.replace(hour=slot_hr, minute=slot_min, second=0, microsecond=0)
        in_op = is_dt_in_offpeak(slot_dt, offpeak_windows)
        effective_cop = cop_day if 10 <= slot_hr <= 16 else cop_night
        slot_rate = buy_gbp if in_op else exp_gbp
        elec_kwh = thermal_kwh / effective_cop
        winner = f"Heat Pump ({dhw_time_source})"
        win_data = {"cost": elec_kwh * slot_rate, "time": chosen_time, "elec_kwh": elec_kwh}
    elif schedule_mode == "Learned (Controller Pattern)":
        is_weekend = now.weekday() >= 5
        day_hr = dhw_learn.get("weekend_start_hour") if is_weekend else dhw_learn.get("weekday_start_hour")
        day_n = int(dhw_learn.get("weekend_start_samples" if is_weekend else "weekday_start_samples", 0))
        if day_hr is not None and day_n >= 1:
            chosen_time = _format_hour_hhmmss(float(day_hr))
            day_tag = "Weekend" if is_weekend else "Weekday"
            dhw_time_source = f"Learned {day_tag} ({day_n} runs)"
        elif dhw_learn["learned_start_hour"] is not None:
            chosen_time = _format_hour_hhmmss(float(dhw_learn["learned_start_hour"]))
            dhw_time_source = f"Learned ({dhw_learn['learned_start_samples']} runs)"
        else:
            chosen_time = ctrl_time_str or offpeak_start_str
            dhw_time_source = ctrl_time_src if ctrl_time_str else "Off-Peak Fallback (Learning)"
        slot_hr = int(chosen_time.split(":")[0])
        slot_min = int(chosen_time.split(":")[1])
        slot_dt = now.replace(hour=slot_hr, minute=slot_min, second=0, microsecond=0)
        in_op = is_dt_in_offpeak(slot_dt, offpeak_windows)
        effective_cop = cop_day if 10 <= slot_hr <= 16 else cop_night
        slot_rate = buy_gbp if in_op else exp_gbp
        elec_kwh = thermal_kwh / effective_cop
        winner = f"Heat Pump ({dhw_time_source})"
        win_data = {"cost": elec_kwh * slot_rate, "time": chosen_time, "elec_kwh": elec_kwh}
    elif schedule_mode == "Custom Time":
        custom_hr = float(controls.get("dhw_custom_start_hour", DEFAULT_DHW_CUSTOM_START_HOUR))
        chosen_time = _format_hour_hhmmss(custom_hr)
        dhw_time_source = "Custom Time"
        slot_hr = int(chosen_time.split(":")[0])
        slot_min = int(chosen_time.split(":")[1])
        slot_dt = now.replace(hour=slot_hr, minute=slot_min, second=0, microsecond=0)
        in_op = is_dt_in_offpeak(slot_dt, offpeak_windows)
        effective_cop = cop_day if 10 <= slot_hr <= 16 else cop_night
        slot_rate = buy_gbp if in_op else exp_gbp
        elec_kwh = thermal_kwh / effective_cop
        winner = f"Heat Pump (Custom {chosen_time[:5]})"
        win_data = {"cost": elec_kwh * slot_rate, "time": chosen_time, "elec_kwh": elec_kwh}
    elif schedule_mode == "Off-Peak (Night)":
        effective_cop = cop_night
        dhw_time_source = "Off-Peak Window"
        elec_kwh = thermal_kwh / cop_night
        winner = "Heat Pump (Scheduled Off-Peak)"
        win_data = {
            "cost": elec_kwh * buy_gbp,
            "time": offpeak_start_str,
            "elec_kwh": elec_kwh,
        }
    elif schedule_mode in _FIXED_DHW_SLOTS:
        slot_hr, _legacy_cop, slot_label = _FIXED_DHW_SLOTS[schedule_mode]
        effective_cop = cop_day if 10 <= slot_hr <= 16 else cop_night
        dhw_time_source = schedule_mode
        slot_dt = now.replace(hour=slot_hr, minute=0, second=0, microsecond=0)
        slot_rate = buy_gbp if is_dt_in_offpeak(slot_dt, offpeak_windows) else exp_gbp
        elec_kwh = thermal_kwh / effective_cop
        winner = slot_label
        win_data = {
            "cost": elec_kwh * slot_rate,
            "time": f"{slot_hr:02d}:00:00",
            "elec_kwh": elec_kwh,
        }
    else:
        options: dict[str, dict[str, Any]] = {
            "Heat Pump (Off-Peak Tariff)": {
                "cost": (thermal_kwh / cop_night) * buy_gbp,
                "time": offpeak_start_str,
                "elec_kwh": thermal_kwh / cop_night,
                "cop": cop_night,
                "src": "Off-Peak Optimizer",
            },
            "Heat Pump (Day / Battery)": {
                "cost": (thermal_kwh / cop_day) * exp_gbp,
                "time": "13:00:00",
                "elec_kwh": thermal_kwh / cop_day,
                "cop": cop_day,
                "src": "Day Optimizer (13:00)",
            },
        }
        if diverter_available:
            options["Solar Diverter (Eddi)"] = {
                "cost": thermal_kwh * exp_gbp,
                "time": "10:00:00",
                "elec_kwh": 0.0,
                "cop": 1.0,
                "src": "Solar Diverter (10:00)",
            }

        winner = min(options.keys(), key=lambda k: options[k]["cost"])
        win_data = options[winner]
        effective_cop = float(win_data.get("cop", cop_night))
        dhw_time_source = str(win_data.get("src", "Optimizer"))

    rolling_7d_e = dhw_learn.get("rolling_7d_dhw_elec_kwh")
    if rolling_7d_e is not None and float(rolling_7d_e) >= 0.15:
        day2_elec_kwh = float(rolling_7d_e)
    elif float(win_data["elec_kwh"]) >= 0.15:
        day2_elec_kwh = float(win_data["elec_kwh"])
    else:
        nom_q = vol_liters * 0.00116 * 15.0 * strat_factor
        day2_elec_kwh = nom_q / max(1.5, effective_cop)

    attrs = {
        "winning_strategy": winner,
        "target_start_time": win_data["time"],
        "dhw_time_source": dhw_time_source,
        "controller_schedule_detected": bool(ctrl_time_str),
        "controller_schedule_time": ctrl_time_str or "",
        "controller_dhw_setpoint_c": ctrl_dhw_target_c,
        "effective_dhw_setpoint_c": round(target_temp, 1),
        "dhw_setpoint_source": dhw_setpoint_source,
        "thermal_energy_req_kwh": round(thermal_kwh, 2),
        "expected_elec_kwh": round(win_data["elec_kwh"], 3),
        "day2_expected_elec_kwh": round(day2_elec_kwh, 3),
        "expected_duration_mins": duration_mins,
        "cylinder_temp_c": round(current_temp, 1),
        "has_cylinder_sensor": has_cylinder_sensor,
        "cylinder_temp_modelled": not has_cylinder_sensor,
        "dhw_schedule_mode": schedule_mode,
        "dhw_strat_factor": round(strat_factor, 2),
        "dhw_strat_samples": int(dhw_learn["strat_samples"]),
        "dhw_learned_pattern": {
            "overall_time": _format_hour_hhmmss(float(dhw_learn["learned_start_hour"]))[:5] if dhw_learn.get("learned_start_hour") is not None else "",
            "overall_samples": int(dhw_learn.get("learned_start_samples", 0)),
            "weekday_time": _format_hour_hhmmss(float(dhw_learn["weekday_start_hour"]))[:5] if dhw_learn.get("weekday_start_hour") is not None else "",
            "weekday_samples": int(dhw_learn.get("weekday_start_samples", 0)),
            "weekend_time": _format_hour_hhmmss(float(dhw_learn["weekend_start_hour"]))[:5] if dhw_learn.get("weekend_start_hour") is not None else "",
            "weekend_samples": int(dhw_learn.get("weekend_start_samples", 0)),
        },
        "effective_dhw_cop": round(effective_cop, 2),
        "dhw_cop_source": cop_source,
        "diverter_available": diverter_available,
        "heatpump_backend": adapter.adapter_id,
        "supports_dhw_boost": caps.supports_dhw_boost,
    }
    if "last_boost_summary" in prev_attrs:
        attrs["last_boost_summary"] = prev_attrs["last_boost_summary"]
        attrs["last_boost_applied"] = prev_attrs.get("last_boost_applied")

    coordinator.data["dhw_result"] = f"£{win_data['cost']:.2f}"
    coordinator.data["dhw_result_attrs"] = attrs


async def async_boost_dhw(coordinator: GridIQCoordinator) -> None:
    """Trigger immediate DHW cylinder charge via the active heat pump adapter (blocked in Shadow Mode)."""
    adapter = resolve_heatpump_adapter(coordinator.config)
    if not bool(coordinator.controls.get("mpc_master_switch", False)):
        attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
        attrs["last_boost_applied"] = False
        attrs["last_boost_reason_code"] = "shadow_mode_active"
        attrs["last_boost_summary"] = (
            "Blocked DHW boost — Heat Pump Control Mode is in Shadow / Autonomous (Read-Only)."
        )
        coordinator.data["dhw_result_attrs"] = attrs
        return
    setpoint = float(coordinator.controls.get("dhw_setpoint", 50.0))

    outcome = await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.BOOST_DHW,
            target_temp_c=setpoint,
            reason=f"Triggered DHW boost to {setpoint:.0f}°C.",
        ),
    )

    if not outcome.applied:
        _LOGGER.info(
            "GridIQ DHW boost (%s): %s (%s)",
            adapter.adapter_id,
            outcome.decision_summary,
            outcome.reason_code,
        )

    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    attrs["last_boost_applied"] = outcome.applied
    attrs["last_boost_reason_code"] = outcome.reason_code
    attrs["last_boost_summary"] = outcome.decision_summary
    coordinator.data["dhw_result_attrs"] = attrs


async def async_boost_diverter(coordinator: GridIQCoordinator) -> None:
    """Trigger optional solar diverter immersion boost via the active adapter (blocked if shed by PhaseAssist)."""
    from .smart_loads import is_entity_shed_by_phase_assist

    div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
    if div_eid and is_entity_shed_by_phase_assist(coordinator, div_eid):
        attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
        attrs["last_diverter_applied"] = False
        attrs["last_diverter_summary"] = (
            "Blocked diverter boost — currently turned off by PhaseAssist overload protection."
        )
        coordinator.data["dhw_result_attrs"] = attrs
        return

    adapter = resolve_heatpump_adapter(coordinator.config)
    target = str(
        coordinator.controls.get("diverter_boost_target")
        or coordinator.config.get(CONF_DIVERTER_BOOST_TARGET)
        or DEFAULT_DIVERTER_BOOST_TARGET
    )
    mins = int(
        round(
            float(
                coordinator.config.get(
                    CONF_DIVERTER_BOOST_MINS, DEFAULT_DIVERTER_BOOST_MINS
                )
            )
        )
    )

    outcome = await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        HeatPumpIntent(
            intent=HeatPumpIntentType.BOOST_DIVERTER,
            diverter_target=target,
            duration_mins=mins,
            reason=f"Triggered solar diverter boost ({target}, {mins} min).",
        ),
    )

    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    attrs["last_diverter_applied"] = outcome.applied
    attrs["last_diverter_summary"] = outcome.decision_summary
    coordinator.data["dhw_result_attrs"] = attrs


def is_diverter_export_guard_blocking(coordinator: GridIQCoordinator) -> bool:
    """Return True if the Diverter Export Guard is currently holding the diverter Stopped."""
    attrs = coordinator.data.get("dhw_result_attrs") or {}
    return bool(attrs.get("diverter_export_guard_active", False))


async def async_evaluate_diverter_export_guard(
    coordinator: GridIQCoordinator,
    *,
    export_rate_p: float,
    offpeak_buy_rate_p: float,
    grid_power_kw: float = 0.0,
    force_export_active: bool = False,
    pv_curtailment_active: bool = False,
    shadow_active: bool = False,
) -> dict[str, Any]:
    """Prevent uncommanded solar diverter immersion heating when exporting beats 1.0 COP immersion."""
    from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity
    from .decision_timeline import record_decision_event
    from .smart_loads import _async_call_switch, _read_switch_on, is_entity_owned_dump

    div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
    guard_enabled = bool(
        coordinator.controls.get(
            "diverter_export_guard",
            coordinator.config.get(CONF_DIVERTER_EXPORT_GUARD, DEFAULT_DIVERTER_EXPORT_GUARD),
        )
    )
    attrs = dict(coordinator.data.get("dhw_result_attrs") or {})
    if not div_eid or not guard_enabled:
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = "Disabled" if div_eid else "No diverter control entity"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "disabled"}

    if is_entity_owned_dump(coordinator, div_eid):
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = "Allowed (GridIQ dump active)"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "owned_dump"}

    hp_dhw_cop = 3.5
    try:
        tl = coordinator.storage.get_thermal_learner() if hasattr(coordinator, "storage") else {}
        spf_dhw = ((tl.get("spf") or {}).get("seasonal") or {}).get("dhw_spf")
        if spf_dhw is not None and 1.5 <= float(spf_dhw) <= 6.0:
            hp_dhw_cop = float(spf_dhw)
    except Exception:  # noqa: BLE001
        pass

    immersion_beats_export = (
        pv_curtailment_active
        or (export_rate_p <= 0.0 and not force_export_active)
        or (
            not force_export_active
            and export_rate_p > 0.0
            and offpeak_buy_rate_p > 0.0
            and (export_rate_p * hp_dhw_cop) <= offpeak_buy_rate_p
        )
    )
    if immersion_beats_export:
        attrs["diverter_export_guard_active"] = False
        attrs["diverter_export_guard_reason"] = (
            f"Immersion allowed (export {export_rate_p:.1f}p vs HP {hp_dhw_cop:.1f} COP)"
        )
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": False, "action": "allowed"}

    status_eid = str(coordinator.config.get(CONF_DIVERTER_STATUS_ENTITY) or "").strip()
    if status_eid:
        st_obj = coordinator.hass.states.get(status_eid)
        raw_status = str(st_obj.state if st_obj else "").strip().lower()
        if "boost" in raw_status:
            attrs["diverter_export_guard_active"] = False
            attrs["diverter_export_guard_reason"] = "Manual boost in progress — left untouched"
            coordinator.data["dhw_result_attrs"] = attrs
            return {"active": False, "action": "manual_boost_preserved"}

    sw_on = _read_switch_on(coordinator, div_eid)
    pwr_eid = resolve_effective_diverter_power_entity(coordinator.config)
    div_kw = max(0.0, coordinator.get_power_kw(pwr_eid, 0.0)) if pwr_eid else 0.0
    uncommanded_active = (sw_on is True) or (div_kw >= 0.05)

    attrs["diverter_export_guard_active"] = True
    reason_txt = (
        f"Export ({export_rate_p:.1f}p/kWh) beats 1.0 COP immersion vs {hp_dhw_cop:.1f} COP heat pump DHW"
        if not force_export_active
        else "Forced export active — blocking uncommanded immersion diversion"
    )
    attrs["diverter_export_guard_reason"] = reason_txt

    if not uncommanded_active:
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": True, "action": "already_stopped", "reason": reason_txt}

    if shadow_active:
        attrs["diverter_export_guard_reason"] = f"Would stop diverter (Shadow Mode): {reason_txt}"
        coordinator.data["dhw_result_attrs"] = attrs
        return {"active": True, "action": "shadow_only", "reason": reason_txt}

    ok = await _async_call_switch(coordinator, div_eid, False)
    if ok:
        record_decision_event(
            coordinator,
            category="loads",
            title="Diverter Export Guard: Set to Stopped",
            detail=f"{reason_txt} (live draw {div_kw:.2f} kW).",
            severity="info",
            dedupe_key="diverter_export_guard",
            signature="stopped_for_export",
            telemetry={"export_rate_p": round(export_rate_p, 2), "diverter_kw": round(div_kw, 2), "hp_dhw_cop": round(hp_dhw_cop, 2)},
        )
    coordinator.data["dhw_result_attrs"] = attrs
    return {"active": True, "action": "stopped" if ok else "write_failed", "reason": reason_txt}
