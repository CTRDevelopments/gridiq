"""Off-Grid Solar + Generator Engine (Phase A — v0.8.0-beta.52).

Provides:
- Weekday & Weekend Favourable Hours vs. Quiet Hours schedule evaluation
- Automated Bulk Cutoff SoC from GridIQ's learned 7x6 (SoC x Temp) charge taper curve + solar forecast headroom
- Small-pack / oversized-generator short-cycle auto-cap & front-page advisory
- Synthetic zero-export 48-hour rate schedule for GridIQ's existing DP optimizer
- Generator start/stop control via Victron GX Manual Start switch, Victron Modbus Reg 3500 (Unit ID 100), or Generic HA switch
- Strict GridIQ start-ownership safety (never cuts short manual / Cerbo GX-started runs)
- 3-minute failed-start / out-of-fuel watchdog with 60-minute lockout & Decision Timeline logging
"""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..adapters.tariffs.base_tariff import ResolvedTariffRates
from ..const import (
    DEFAULT_GEN_SERVICE_INTERVAL_HRS,
    DEFAULT_GEN_FUEL_PRICE_PER_L,
    DEFAULT_GEN_FUEL_L_PER_HR,
    DEFAULT_GEN_EXERCISE_INTERVAL_DAYS,
    DEFAULT_GEN_EXERCISE_DURATION_MIN,
    DEFAULT_GEN_COHEAT_ENABLED,
    CONF_GEN_SERVICE_INTERVAL_HRS,
    CONF_GEN_FUEL_PRICE_PER_L,
    CONF_GEN_FUEL_L_PER_HR,
    CONF_GEN_EXERCISE_INTERVAL_DAYS,
    CONF_GEN_EXERCISE_DURATION_MIN,
    CONF_GEN_COHEAT_ENABLED,
    CONF_BATTERY_SOC,
    CONF_GEN_BULK_CUTOFF_MODE,
    CONF_GEN_BULK_MAX_SOC,
    CONF_GEN_CONTROL_METHOD,
    CONF_GEN_FAV_WEEKDAY_END,
    CONF_GEN_FAV_WEEKDAY_START,
    CONF_GEN_FAV_WEEKEND_END,
    CONF_GEN_FAV_WEEKEND_START,
    CONF_GEN_FUEL_COST_PER_KWH,
    CONF_GEN_MIN_COOLDOWN_MIN,
    CONF_GEN_MIN_RUNTIME_MIN,
    CONF_GEN_POWER_ENTITY,
    CONF_GEN_QUIET_EMERGENCY_SOC,
    CONF_GEN_RATED_KW,
    CONF_GEN_START_SWITCH,
    CONF_GRID_POWER,
    CONF_GX_SLAVE_ID,
    CONF_MODBUS_HUB,
    CONF_SOLCAST_TOMORROW,
    DEFAULT_GEN_BULK_CUTOFF_MODE,
    DEFAULT_GEN_BULK_MAX_SOC,
    DEFAULT_GEN_CONTROL_METHOD,
    DEFAULT_GEN_FAV_WEEKDAY_END,
    DEFAULT_GEN_FAV_WEEKDAY_START,
    DEFAULT_GEN_FAV_WEEKEND_END,
    DEFAULT_GEN_FAV_WEEKEND_START,
    DEFAULT_GEN_FUEL_COST_PER_KWH,
    DEFAULT_GEN_MIN_COOLDOWN_MIN,
    DEFAULT_GEN_MIN_RUNTIME_MIN,
    DEFAULT_GEN_QUIET_EMERGENCY_SOC,
    DEFAULT_GEN_RATED_KW,
    GEN_CTRL_ADVISORY,
    GEN_CTRL_VICTRON_MODBUS,
    GEN_FAULT_LOCKOUT_SEC,
    GEN_MIN_ACTIVE_KW,
    GEN_START_WATCHDOG_SEC,
    REG_VICTRON_GEN_MANUAL_START,
)
from .battery_learner import build_effective_rate_curves, get_battery_temp_c
from .decision_timeline import record_decision_event
from .helpers import extract_solcast_hourly, parse_local_naive
from .inverter_adapter import get_active_inverter_adapter
from .load_forecaster import get_shadow_mode_status

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)
_DEFAULT_VICTRON_HUB = "victron"
_DEFAULT_VICTRON_GX_SLAVE = 100


def parse_hhmm_minutes(raw: Any, fallback_min: int) -> int:
    """Parse 'HH:MM' string into minutes since midnight [0..1439]."""
    txt = str(raw or "").strip()
    if ":" not in txt:
        return fallback_min
    parts = txt.split(":", 1)
    try:
        hh = int(parts[0])
        mm = int(parts[1][:2])
    except (ValueError, TypeError):
        return fallback_min
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh * 60 + mm
    if hh == 24 and mm == 0:
        return 1439
    return fallback_min


def is_favourable_time(
    dt_obj: datetime.datetime,
    config: dict[str, Any],
) -> bool:
    """Return True if local datetime falls inside configured Weekday or Weekend Favourable Hours."""
    is_weekend = dt_obj.weekday() >= 5
    if is_weekend:
        start_m = parse_hhmm_minutes(
            config.get(CONF_GEN_FAV_WEEKEND_START, DEFAULT_GEN_FAV_WEEKEND_START), 9 * 60
        )
        end_m = parse_hhmm_minutes(
            config.get(CONF_GEN_FAV_WEEKEND_END, DEFAULT_GEN_FAV_WEEKEND_END), 20 * 60
        )
    else:
        start_m = parse_hhmm_minutes(
            config.get(CONF_GEN_FAV_WEEKDAY_START, DEFAULT_GEN_FAV_WEEKDAY_START), 8 * 60
        )
        end_m = parse_hhmm_minutes(
            config.get(CONF_GEN_FAV_WEEKDAY_END, DEFAULT_GEN_FAV_WEEKDAY_END), 20 * 60
        )

    cur_m = dt_obj.hour * 60 + dt_obj.minute
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= cur_m < end_m
    return cur_m >= start_m or cur_m < end_m


def _is_shoulder_time(dt_obj: datetime.datetime, config: dict[str, Any]) -> bool:
    """Return True if within 60 minutes just outside the Favourable Hours window."""
    if is_favourable_time(dt_obj, config):
        return False
    prev_h = dt_obj - datetime.timedelta(minutes=60)
    next_h = dt_obj + datetime.timedelta(minutes=60)
    return is_favourable_time(prev_h, config) or is_favourable_time(next_h, config)


def discover_victron_generator_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Auto-discover Victron GX / MQTT generator manual-start switch and AC power sensor."""
    found: dict[str, Any] = {}
    for st in hass.states.async_all("switch"):
        eid = st.entity_id
        low = eid.lower()
        friendly = str((st.attributes or {}).get("friendly_name") or "").lower()
        if any(tok in low or tok in friendly for tok in ("generator", "genset")):
            if any(
                k in low or k in friendly
                for k in ("manual_start", "manual start", "start_generator", "start generator")
            ):
                if "auto" not in low and "quiet" not in low and "soc" not in low:
                    found[CONF_GEN_START_SWITCH] = eid
                    break

    for st in hass.states.async_all("sensor"):
        eid = st.entity_id
        low = eid.lower()
        attrs = st.attributes or {}
        dc = str(attrs.get("device_class") or "").lower()
        unit = str(attrs.get("unit_of_measurement") or "").lower()
        if any(tok in low for tok in ("generator", "genset")) and (
            dc == "power" or unit in ("w", "kw")
        ):
            if "power" in low and "l1" not in low and "l2" not in low and "l3" not in low:
                found[CONF_GEN_POWER_ENTITY] = eid
                break
    return found


def get_offgrid_gen_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return mutable persistent off-grid generator runtime/watchdog state."""
    st = coordinator.storage.data.setdefault("offgrid_gen_state", {})
    st.setdefault("gridiq_started", False)
    st.setdefault("started_at_iso", None)
    st.setdefault("stopped_at_iso", None)
    st.setdefault("fault_active", False)
    st.setdefault("fault_reason", "")
    st.setdefault("fault_lockout_until_iso", None)
    st.setdefault("today_date", "")
    st.setdefault("today_runtime_min", 0.0)
    st.setdefault("today_starts", 0)
    st.setdefault("today_fuel_l", 0.0)
    st.setdefault("today_fuel_cost", 0.0)
    st.setdefault("today_kwh", 0.0)
    st.setdefault("lifetime_runtime_hours", 0.0)
    st.setdefault("lifetime_starts", 0)
    st.setdefault("lifetime_fuel_l", 0.0)
    st.setdefault("lifetime_fuel_cost", 0.0)
    st.setdefault("hours_since_service", 0.0)
    st.setdefault("last_service_iso", None)
    st.setdefault("last_run_iso", None)
    st.setdefault("exercise_active", False)
    st.setdefault("exercise_started_iso", None)
    st.setdefault("coheat_active", False)
    st.setdefault("daily_history", {})
    st.setdefault("last_sample_iso", None)
    return st


def get_generator_rated_kw(coordinator: GridIQCoordinator) -> float:
    """Return configured generator continuous rated output (kW)."""
    raw = coordinator.config.get(CONF_GEN_RATED_KW, DEFAULT_GEN_RATED_KW)
    try:
        return max(0.5, min(100.0, float(raw)))
    except (TypeError, ValueError):
        return DEFAULT_GEN_RATED_KW


def get_generator_power_kw(coordinator: GridIQCoordinator) -> tuple[float, bool]:
    """Return (live_generator_power_kw, has_power_sensor). Uses dedicated gen sensor or AC-In fallback."""
    cfg = coordinator.config
    gen_eid = str(cfg.get(CONF_GEN_POWER_ENTITY) or "").strip()
    if gen_eid:
        val = coordinator.get_power_kw(CONF_GEN_POWER_ENTITY, None)
        if val is not None:
            return max(0.0, float(val)), True
    grid_eid = str(cfg.get(CONF_GRID_POWER) or "").strip()
    if grid_eid:
        val = coordinator.get_power_kw(CONF_GRID_POWER, None)
        if val is not None:
            return max(0.0, float(val)), True
    return 0.0, False


def compute_auto_bulk_cutoff_soc(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Calculate automated generator bulk cutoff SoC from charge taper curve + solar forecast headroom."""
    cfg = coordinator.config
    controls = coordinator.controls
    mode = str(cfg.get(CONF_GEN_BULK_CUTOFF_MODE, DEFAULT_GEN_BULK_CUTOFF_MODE)).strip().lower()
    user_cap = max(
        50.0,
        min(100.0, float(cfg.get(CONF_GEN_BULK_MAX_SOC, DEFAULT_GEN_BULK_MAX_SOC) or DEFAULT_GEN_BULK_MAX_SOC)),
    )
    floor_pct = max(1.0, min(50.0, float(controls.get("min_target_soc", 20.0))))

    if mode == "manual":
        eff = max(floor_pct + 10.0, user_cap)
        return {
            "mode": "manual",
            "bulk_cutoff_soc": round(min(100.0, eff), 1),
            "taper_knee_soc": round(user_cap, 1),
            "solar_headroom_soc": round(user_cap, 1),
            "reason": f"Manual bulk ceiling ({eff:.0f}%)",
        }

    gen_kw = get_generator_rated_kw(coordinator)
    max_chg_kw = max(0.5, float(controls.get("max_charge_rate", gen_kw)))
    nominal_bulk_kw = min(gen_kw, max_chg_kw)
    taper_thresh_kw = max(0.4, nominal_bulk_kw * 0.45)

    batt_temp_c, _ = get_battery_temp_c(coordinator)
    charge_curve, _ = build_effective_rate_curves(coordinator, temp_c=batt_temp_c)

    bl_state = coordinator.storage.data.get("battery_learning", {})
    rc_chg = (bl_state.get("rate_curves") or {}).get("charge") if isinstance(bl_state, dict) else {}
    has_learned_curve = bool(isinstance(rc_chg, dict) and len(rc_chg) >= 3)

    taper_knee = 85.0
    if has_learned_curve and isinstance(charge_curve, list) and len(charge_curve) >= 7:
        bucket_socs = (10.0, 25.0, 40.0, 55.0, 70.0, 82.0, 92.0)
        peak_curve_kw = max(0.5, max(float(v) for v in charge_curve[:5]))
        eff_thresh = min(taper_thresh_kw, peak_curve_kw * 0.55)
        taper_knee = 90.0
        for b_soc, b_kw in zip(bucket_socs, charge_curve):
            if b_soc >= 65.0 and float(b_kw) < eff_thresh:
                taper_knee = max(70.0, b_soc - 2.0)
                break
        adapter = get_active_inverter_adapter(coordinator)
        tel = adapter.read_telemetry(coordinator.hass, cfg)
        bms_ccl = getattr(tel, "bms_max_charge_kw", None)
        curr_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
        if (
            bms_ccl is not None
            and curr_soc is not None
            and curr_soc >= 75.0
            and float(bms_ccl) < taper_thresh_kw
        ):
            taper_knee = min(taper_knee, round(float(curr_soc), 1))

    cap_kwh = max(1.0, float(controls.get("battery_capacity", 20.0)))
    solar_headroom_soc = user_cap
    if coordinator.solar_forecast_enabled:
        pv_tmrw = extract_solcast_hourly(coordinator, CONF_SOLCAST_TOMORROW, apply_local_damping=True)
        tmrw_solar_kwh = sum(max(0.0, float(v)) for v in pv_tmrw)
        est_day_load_kwh = max(2.0, min(cap_kwh * 0.45, 10.0))
        surplus_solar_kwh = max(0.0, tmrw_solar_kwh - est_day_load_kwh)
        if surplus_solar_kwh > 0.5:
            headroom_pct = min(30.0, (surplus_solar_kwh / cap_kwh) * 55.0)
            solar_headroom_soc = max(floor_pct + 25.0, min(user_cap, 95.0 - headroom_pct))

    eff_cutoff = max(floor_pct + 15.0, min(user_cap, taper_knee, solar_headroom_soc))
    eff_cutoff = round(max(50.0, min(100.0, eff_cutoff)), 1)

    parts = [f"taper knee {taper_knee:.0f}%"]
    if solar_headroom_soc < user_cap - 0.5:
        parts.append(f"solar headroom {solar_headroom_soc:.0f}%")
    if user_cap < 100.0:
        parts.append(f"cap {user_cap:.0f}%")
    return {
        "mode": "auto",
        "bulk_cutoff_soc": eff_cutoff,
        "taper_knee_soc": round(taper_knee, 1),
        "solar_headroom_soc": round(solar_headroom_soc, 1),
        "reason": f"Auto {eff_cutoff:.0f}% ({', '.join(parts)})",
    }


def compute_short_cycle_advisory(
    coordinator: GridIQCoordinator,
    *,
    bulk_cutoff_soc: float | None = None,
) -> dict[str, Any]:
    """Detect when pack bulk fill time is shorter than configured Minimum Run Time and cap safely."""
    cfg = coordinator.config
    controls = coordinator.controls
    cap_kwh = max(1.0, float(controls.get("battery_capacity", 20.0)))
    floor_pct = max(1.0, min(50.0, float(controls.get("min_target_soc", 20.0))))
    cutoff = (
        float(bulk_cutoff_soc)
        if bulk_cutoff_soc is not None
        else float(compute_auto_bulk_cutoff_soc(coordinator)["bulk_cutoff_soc"])
    )
    gen_kw = get_generator_rated_kw(coordinator)
    max_chg_kw = max(0.5, float(controls.get("max_charge_rate", gen_kw)))
    eff_chg_kw = max(0.3, min(gen_kw, max_chg_kw))
    min_run_cfg = max(10, int(cfg.get(CONF_GEN_MIN_RUNTIME_MIN, DEFAULT_GEN_MIN_RUNTIME_MIN) or DEFAULT_GEN_MIN_RUNTIME_MIN))

    bulk_kwh = max(0.2, cap_kwh * max(5.0, cutoff - floor_pct) / 100.0)
    est_fill_min = round((bulk_kwh / eff_chg_kw) * 60.0, 1)

    if est_fill_min < float(min_run_cfg):
        eff_min_run = max(10, int(round(est_fill_min * 0.85)))
        warning = (
            f"Your {cap_kwh:.1f} kWh bank fills from {floor_pct:.0f}% to {cutoff:.0f}% in ~{est_fill_min:.0f} min "
            f"on a {gen_kw:.1f} kW generator — shorter than your {min_run_cfg} min minimum run time. "
            f"GridIQ stops cleanly at bulk cutoff (~{eff_min_run} min effective min); consider lowering "
            f"Minimum Run Time or pairing a Smart Load (e.g. immersion heater) while running."
        )
        return {
            "short_cycle_risk": True,
            "est_bulk_fill_min": est_fill_min,
            "configured_min_runtime_min": min_run_cfg,
            "effective_min_runtime_min": eff_min_run,
            "warning": warning,
        }

    return {
        "short_cycle_risk": False,
        "est_bulk_fill_min": est_fill_min,
        "configured_min_runtime_min": min_run_cfg,
        "effective_min_runtime_min": min_run_cfg,
        "warning": "",
    }


def build_offgrid_rate_spec(
    coordinator: GridIQCoordinator,
    start_sim_dt: datetime.datetime,
    *,
    num_slots: int = 96,
    slot_minutes: int = 30,
) -> ResolvedTariffRates:
    """Build synthetic zero-export 48h ResolvedTariffRates encoding fuel cost + quiet-hours penalty."""
    cfg = coordinator.config
    fuel_major = max(
        0.05,
        float(cfg.get(CONF_GEN_FUEL_COST_PER_KWH, DEFAULT_GEN_FUEL_COST_PER_KWH) or DEFAULT_GEN_FUEL_COST_PER_KWH),
    )
    fuel_minor = round(fuel_major * 100.0, 2)
    shoulder_minor = round(fuel_minor * 1.25, 2)
    quiet_minor = round(max(fuel_minor * 25.0, 500.0), 2)

    import_p: list[float] = []
    export_p: list[float] = [0.0] * num_slots
    fav_mask: list[bool] = []
    confirmed: list[bool] = [True] * num_slots

    for idx in range(num_slots):
        dt_s = start_sim_dt + datetime.timedelta(minutes=idx * slot_minutes)
        if is_favourable_time(dt_s, cfg):
            import_p.append(fuel_minor)
            fav_mask.append(True)
        elif _is_shoulder_time(dt_s, cfg):
            import_p.append(shoulder_minor)
            fav_mask.append(False)
        else:
            import_p.append(quiet_minor)
            fav_mask.append(False)

    return ResolvedTariffRates(
        pairing_id="offgrid_solar_generator",
        label="Off-Grid (Solar + Generator)",
        short_label="Off-Grid Gen",
        supplier="Off-Grid",
        region="OFFGRID",
        import_p=import_p,
        export_p=export_p,
        standing_charge_p=0.0,
        offpeak_mask=fav_mask,
        confirmed_import_mask=confirmed,
        confirmed_export_mask=confirmed,
        import_source="Off-Grid Fuel & Quiet-Hours Schedule",
        export_source="Off-Grid (Zero Export)",
        import_is_dynamic=False,
        export_is_dynamic=False,
        native_slot_minutes=slot_minutes,
        slot_minutes=slot_minutes,
    )


async def _async_command_generator(
    coordinator: GridIQCoordinator,
    start: bool,
) -> tuple[bool, str]:
    """Execute Start (True) or Stop (False) via configured control path. Never touches ESS Reg 2700/2901."""
    cfg = coordinator.config
    hass = coordinator.hass
    method = str(cfg.get(CONF_GEN_CONTROL_METHOD, DEFAULT_GEN_CONTROL_METHOD)).strip().lower()

    if method == GEN_CTRL_ADVISORY:
        return True, "advisory_only"

    if method == GEN_CTRL_VICTRON_MODBUS:
        hub = str(cfg.get(CONF_MODBUS_HUB) or _DEFAULT_VICTRON_HUB).strip()
        slave = int(cfg.get(CONF_GX_SLAVE_ID, _DEFAULT_VICTRON_GX_SLAVE) or _DEFAULT_VICTRON_GX_SLAVE)
        if not hass.services.has_service("modbus", "write_register"):
            return False, "modbus.write_register unavailable"
        try:
            await hass.services.async_call(
                "modbus",
                "write_register",
                {
                    "hub": hub,
                    "address": REG_VICTRON_GEN_MANUAL_START,
                    "slave": slave,
                    "value": 1 if start else 0,
                },
                blocking=True,
            )
            return True, f"modbus_reg_{REG_VICTRON_GEN_MANUAL_START}={'1' if start else '0'}"
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ Off-Grid Victron Reg 3500 write failed: %s", err)
            return False, f"modbus_error: {err}"

    sw_eid = str(cfg.get(CONF_GEN_START_SWITCH) or "").strip()
    if not sw_eid:
        return False, "no_start_switch_configured"
    domain = sw_eid.split(".", 1)[0] if "." in sw_eid else "switch"
    svc = "turn_on" if start else "turn_off"
    if not hass.services.has_service(domain, svc):
        return False, f"{domain}.{svc} unavailable"
    try:
        await hass.services.async_call(domain, svc, {"entity_id": sw_eid}, blocking=True)
        return True, f"{sw_eid}->{svc}"
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridIQ Off-Grid generator switch %s %s failed: %s", sw_eid, svc, err)
        return False, f"switch_error: {err}"


def _is_switch_on(coordinator: GridIQCoordinator) -> bool | None:
    sw_eid = str(coordinator.config.get(CONF_GEN_START_SWITCH) or "").strip()
    if not sw_eid:
        return None
    st = coordinator.hass.states.get(sw_eid)
    if st is None:
        return None
    s = str(st.state).strip().lower()
    if s in ("on", "true", "1"):
        return True
    if s in ("off", "false", "0"):
        return False
    return None


def _find_next_planned_gen_run(coordinator: GridIQCoordinator, now: datetime.datetime) -> str | None:
    """Scan simulator 48h schedule for the next planned generator charge slot."""
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    sched = sim_attrs.get("schedule_48h") or sim_attrs.get("schedule") or []
    now_iso = now.replace(second=0, microsecond=0).isoformat()
    for row in sched:
        if not isinstance(row, dict):
            continue
        act = str(row.get("action") or "").lower()
        t_str = str(row.get("time") or row.get("start") or "")
        if act in ("charge", "force_charge") and t_str >= now_iso:
            dt_r = parse_local_naive(t_str)
            if dt_r is not None:
                day_lbl = "Today" if dt_r.date() == now.date() else "Tomorrow"
                return f"{day_lbl} {dt_r.strftime('%H:%M')}"
    return None


def _rollup_30d_gen_stats(st: dict[str, Any], today_date: datetime.date) -> dict[str, float]:
    """Sum runtime, starts, fuel litres & fuel cost across the last 30 days."""
    hist = st.get("daily_history") or {}
    r_min = f_l = f_cost = kwh = 0.0
    starts = 0
    for d_str, row in hist.items():
        if not isinstance(row, dict):
            continue
        try:
            d_obj = datetime.date.fromisoformat(d_str)
        except ValueError:
            continue
        age = (today_date - d_obj).days
        if 0 <= age < 30:
            r_min += float(row.get("runtime_min") or 0.0)
            starts += int(row.get("starts") or 0)
            f_l += float(row.get("fuel_l") or 0.0)
            f_cost += float(row.get("fuel_cost") or 0.0)
            kwh += float(row.get("kwh") or 0.0)
    return {
        "runtime_hours": round(r_min / 60.0, 2),
        "starts": int(starts),
        "fuel_l": round(f_l, 2),
        "fuel_cost": round(f_cost, 2),
        "kwh": round(kwh, 2),
    }


async def async_log_generator_service(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Mark generator oil/service complete — resets hours_since_service to 0 and logs timeline event."""
    now_dt = dt_util.now().replace(tzinfo=None, microsecond=0)
    st = get_offgrid_gen_state(coordinator)
    prev_hrs = round(float(st.get("hours_since_service") or 0.0), 1)
    st["hours_since_service"] = 0.0
    st["last_service_iso"] = now_dt.isoformat()
    await coordinator.storage.async_save()
    record_decision_event(
        coordinator,
        category="inverter",
        title="Generator Service Logged",
        detail=f"Service / oil change recorded after {prev_hrs:.1f} h — service counter reset to 0 h.",
        severity="ok",
        dedupe_key="offgrid_service",
        signature=now_dt.isoformat(),
    )
    og_cur = coordinator.data.get("offgrid_generator")
    if isinstance(og_cur, dict):
        og_cur["hours_since_service"] = 0.0
        og_cur["service_due_soon"] = False
        og_cur["service_overdue"] = False
        og_cur["last_service_iso"] = st["last_service_iso"]
    return {
        "ok": True,
        "hours_since_service": 0.0,
        "last_service_iso": st["last_service_iso"],
    }


async def _async_manage_generator_coheating(
    coordinator: GridIQCoordinator,
    *,
    gen_running: bool,
    gen_kw: float,
    gen_rated_kw: float,
    shadow_active: bool,
) -> bool:
    """Opportunistically run DHW diverter / immersion while generator is warm with spare kW headroom."""
    cfg = coordinator.config
    st = get_offgrid_gen_state(coordinator)
    enabled = bool(cfg.get(CONF_GEN_COHEAT_ENABLED, DEFAULT_GEN_COHEAT_ENABLED))
    if not enabled:
        st["coheat_active"] = False
        return False

    from ..const import CONF_DHW_CYLINDER_TEMP, CONF_DIVERTER_BOOST_ENTITY, CONF_SMART_LOAD1_SWITCH

    target_sw = str(cfg.get(CONF_DIVERTER_BOOST_ENTITY) or cfg.get(CONF_SMART_LOAD1_SWITCH) or "").strip()
    if not target_sw:
        st["coheat_active"] = False
        return False

    cyl_temp = coordinator.get_float_or_none(CONF_DHW_CYLINDER_TEMP)
    dhw_setpoint = float(coordinator.controls.get("dhw_setpoint", 50.0))
    needs_heat = True if cyl_temp is None else (cyl_temp < (dhw_setpoint - 3.0))
    has_headroom = gen_running and (gen_kw < gen_rated_kw * 0.75)
    overloaded = (not gen_running) or (gen_kw > gen_rated_kw * 0.85) or (cyl_temp is not None and cyl_temp >= dhw_setpoint)

    domain = target_sw.split(".", 1)[0] if "." in target_sw else "switch"
    if has_headroom and needs_heat and not shadow_active:
        if not st.get("coheat_active") and coordinator.hass.services.has_service(domain, "turn_on"):
            try:
                await coordinator.hass.services.async_call(domain, "turn_on", {"entity_id": target_sw}, blocking=True)
                st["coheat_active"] = True
                record_decision_event(
                    coordinator,
                    category="loads",
                    title="Generator Co-Heating Active",
                    detail=f"Turned on {target_sw} while generator is warm ({gen_kw:.1f}/{gen_rated_kw:.1f} kW).",
                    severity="info",
                    dedupe_key="offgrid_coheat",
                    signature="on",
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GridIQ generator co-heating on failed: %s", err)
        return bool(st.get("coheat_active"))

    if overloaded and st.get("coheat_active") and not shadow_active:
        if coordinator.hass.services.has_service(domain, "turn_off"):
            try:
                await coordinator.hass.services.async_call(domain, "turn_off", {"entity_id": target_sw}, blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GridIQ generator co-heating off failed: %s", err)
        st["coheat_active"] = False
    return bool(st.get("coheat_active"))


async def async_execute_offgrid_dispatch(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Execute Off-Grid Solar + Generator dispatch without touching grid-tied ESS registers."""
    now_dt = (now or dt_util.now()).replace(tzinfo=None, microsecond=0)
    today_str = now_dt.strftime("%Y-%m-%d")
    cfg = coordinator.config
    controls = coordinator.controls
    st = get_offgrid_gen_state(coordinator)

    if st.get("today_date") != today_str:
        st["today_date"] = today_str
        st["today_runtime_min"] = 0.0
        st["today_starts"] = 0
        st["today_fuel_l"] = 0.0
        st["today_fuel_cost"] = 0.0
        st["today_kwh"] = 0.0

    gen_kw, has_gen_pwr = get_generator_power_kw(coordinator)
    gen_rated_kw = get_generator_rated_kw(coordinator)
    sw_on = _is_switch_on(coordinator)
    gen_running = bool((has_gen_pwr and gen_kw >= GEN_MIN_ACTIVE_KW) or (sw_on is True and not has_gen_pwr))

    fuel_l_per_hr = max(0.1, float(cfg.get(CONF_GEN_FUEL_L_PER_HR, DEFAULT_GEN_FUEL_L_PER_HR) or DEFAULT_GEN_FUEL_L_PER_HR))
    fuel_price_l = max(0.0, float(cfg.get(CONF_GEN_FUEL_PRICE_PER_L, DEFAULT_GEN_FUEL_PRICE_PER_L) or DEFAULT_GEN_FUEL_PRICE_PER_L))
    service_interval_h = max(0.0, float(cfg.get(CONF_GEN_SERVICE_INTERVAL_HRS, DEFAULT_GEN_SERVICE_INTERVAL_HRS) or 0.0))
    ex_interval_days = max(0, int(cfg.get(CONF_GEN_EXERCISE_INTERVAL_DAYS, DEFAULT_GEN_EXERCISE_INTERVAL_DAYS) or 0))
    ex_duration_min = max(10, min(120, int(cfg.get(CONF_GEN_EXERCISE_DURATION_MIN, DEFAULT_GEN_EXERCISE_DURATION_MIN) or DEFAULT_GEN_EXERCISE_DURATION_MIN)))

    last_s = parse_local_naive(st.get("last_sample_iso"))
    if gen_running:
        st["last_run_iso"] = now_dt.isoformat()
        if last_s is not None:
            dt_min = max(0.0, min(15.0, (now_dt - last_s).total_seconds() / 60.0))
            dt_hr = dt_min / 60.0
            load_frac = max(0.25, min(1.0, (gen_kw / gen_rated_kw) if has_gen_pwr else 0.70))
            d_fuel_l = dt_hr * fuel_l_per_hr * (0.35 + 0.65 * load_frac)
            d_fuel_cost = d_fuel_l * fuel_price_l
            d_kwh = (gen_kw if has_gen_pwr else (gen_rated_kw * 0.70)) * dt_hr

            st["today_runtime_min"] = round(float(st.get("today_runtime_min") or 0.0) + dt_min, 1)
            st["today_fuel_l"] = round(float(st.get("today_fuel_l") or 0.0) + d_fuel_l, 2)
            st["today_fuel_cost"] = round(float(st.get("today_fuel_cost") or 0.0) + d_fuel_cost, 2)
            st["today_kwh"] = round(float(st.get("today_kwh") or 0.0) + d_kwh, 2)
            st["lifetime_runtime_hours"] = round(float(st.get("lifetime_runtime_hours") or 0.0) + dt_hr, 2)
            st["lifetime_fuel_l"] = round(float(st.get("lifetime_fuel_l") or 0.0) + d_fuel_l, 2)
            st["lifetime_fuel_cost"] = round(float(st.get("lifetime_fuel_cost") or 0.0) + d_fuel_cost, 2)
            st["hours_since_service"] = round(float(st.get("hours_since_service") or 0.0) + dt_hr, 2)

            dh = st.setdefault("daily_history", {})
            d_ent = dh.setdefault(today_str, {"runtime_min": 0.0, "starts": 0, "fuel_l": 0.0, "fuel_cost": 0.0, "kwh": 0.0})
            d_ent["runtime_min"] = st["today_runtime_min"]
            d_ent["starts"] = int(st.get("today_starts") or 0)
            d_ent["fuel_l"] = st["today_fuel_l"]
            d_ent["fuel_cost"] = st["today_fuel_cost"]
            d_ent["kwh"] = st["today_kwh"]
            if len(dh) > 90:
                for old_k in sorted(dh.keys())[:-90]:
                    dh.pop(old_k, None)
    st["last_sample_iso"] = now_dt.isoformat()

    curr_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    floor_pct = max(1.0, min(50.0, float(controls.get("min_target_soc", 20.0))))
    bulk_info = compute_auto_bulk_cutoff_soc(coordinator, now=now_dt)
    bulk_cutoff_soc = float(bulk_info["bulk_cutoff_soc"])
    short_cycle = compute_short_cycle_advisory(coordinator, bulk_cutoff_soc=bulk_cutoff_soc)
    eff_min_run_min = int(short_cycle["effective_min_runtime_min"])
    min_cool_min = max(5, int(cfg.get(CONF_GEN_MIN_COOLDOWN_MIN, DEFAULT_GEN_MIN_COOLDOWN_MIN) or DEFAULT_GEN_MIN_COOLDOWN_MIN))
    emerg_soc = max(0.0, min(30.0, float(cfg.get(CONF_GEN_QUIET_EMERGENCY_SOC, DEFAULT_GEN_QUIET_EMERGENCY_SOC) or 0.0)))
    in_fav = is_favourable_time(now_dt, cfg)

    shadow_state = get_shadow_mode_status(coordinator)
    shadow_active = bool(shadow_state.get("active", False))
    dispatcher_enabled = bool(controls.get("dispatcher_enable", True))
    ess_mode = str(controls.get("ess_mode", "Auto"))
    next_run_lbl = _find_next_planned_gen_run(coordinator, now_dt)

    lockout_dt = parse_local_naive(st.get("fault_lockout_until_iso"))
    in_lockout = bool(lockout_dt is not None and now_dt < lockout_dt)
    if not in_lockout and st.get("fault_active") and lockout_dt is not None:
        st["fault_active"] = False
        st["fault_reason"] = ""
        st["fault_lockout_until_iso"] = None

    if has_gen_pwr and gen_kw >= GEN_MIN_ACTIVE_KW and st.get("fault_active"):
        st["fault_active"] = False
        st["fault_reason"] = ""
        st["fault_lockout_until_iso"] = None
        in_lockout = False

    started_dt = parse_local_naive(st.get("started_at_iso"))
    stopped_dt = parse_local_naive(st.get("stopped_at_iso"))
    elapsed_run_sec = (now_dt - started_dt).total_seconds() if started_dt else 0.0
    elapsed_off_sec = (now_dt - stopped_dt).total_seconds() if stopped_dt else 999999.0
    gridiq_owns = bool(st.get("gridiq_started", False))

    coheat_active = await _async_manage_generator_coheating(
        coordinator,
        gen_running=gen_running,
        gen_kw=gen_kw,
        gen_rated_kw=gen_rated_kw,
        shadow_active=shadow_active,
    )

    hrs_since_svc = round(float(st.get("hours_since_service") or 0.0), 1)
    svc_remaining_h = round(max(0.0, service_interval_h - hrs_since_svc), 1) if service_interval_h > 0.0 else None
    svc_overdue = bool(service_interval_h > 0.0 and hrs_since_svc >= service_interval_h)
    svc_due_soon = bool(
        service_interval_h > 0.0
        and not svc_overdue
        and svc_remaining_h is not None
        and svc_remaining_h <= max(10.0, service_interval_h * 0.10)
    )
    last_run_dt = parse_local_naive(st.get("last_run_iso") or st.get("started_at_iso"))
    days_since_run = round((now_dt - last_run_dt).total_seconds() / 86400.0, 1) if last_run_dt else None
    exercise_due = bool(
        ex_interval_days > 0
        and days_since_run is not None
        and days_since_run >= float(ex_interval_days)
    )
    stats_30d = _rollup_30d_gen_stats(st, now_dt.date())

    def _publish(status_lbl: str, r_code: str, summ: str, applied: bool = True) -> dict[str, Any]:
        payload = {
            "enabled": True,
            "status": status_lbl,
            "reason_code": r_code,
            "decision_summary": summ,
            "running": gen_running,
            "power_kw": round(gen_kw, 2),
            "rated_kw": round(gen_rated_kw, 2),
            "gridiq_started": bool(st.get("gridiq_started", False)),
            "in_favourable_hours": in_fav,
            "bulk_cutoff_soc": bulk_cutoff_soc,
            "bulk_cutoff_mode": bulk_info["mode"],
            "bulk_cutoff_reason": bulk_info["reason"],
            "taper_knee_soc": bulk_info["taper_knee_soc"],
            "solar_headroom_soc": bulk_info["solar_headroom_soc"],
            "min_runtime_min": int(short_cycle["configured_min_runtime_min"]),
            "effective_min_runtime_min": eff_min_run_min,
            "min_cooldown_min": min_cool_min,
            "quiet_emergency_soc": emerg_soc,
            "short_cycle_risk": bool(short_cycle["short_cycle_risk"]),
            "short_cycle_warning": str(short_cycle["warning"]),
            "est_bulk_fill_min": float(short_cycle["est_bulk_fill_min"]),
            "today_runtime_min": round(float(st.get("today_runtime_min") or 0.0), 1),
            "today_starts": int(st.get("today_starts") or 0),
            "today_fuel_l": round(float(st.get("today_fuel_l") or 0.0), 2),
            "today_fuel_cost": round(float(st.get("today_fuel_cost") or 0.0), 2),
            "today_kwh": round(float(st.get("today_kwh") or 0.0), 2),
            "stats_30d": stats_30d,
            "lifetime_runtime_hours": round(float(st.get("lifetime_runtime_hours") or 0.0), 1),
            "lifetime_starts": int(st.get("lifetime_starts") or 0),
            "lifetime_fuel_l": round(float(st.get("lifetime_fuel_l") or 0.0), 1),
            "lifetime_fuel_cost": round(float(st.get("lifetime_fuel_cost") or 0.0), 2),
            "hours_since_service": hrs_since_svc,
            "service_interval_hours": service_interval_h,
            "service_remaining_hours": svc_remaining_h,
            "service_due_soon": svc_due_soon,
            "service_overdue": svc_overdue,
            "last_service_iso": st.get("last_service_iso"),
            "days_since_last_run": days_since_run,
            "exercise_interval_days": ex_interval_days,
            "exercise_duration_min": ex_duration_min,
            "exercise_due": exercise_due,
            "exercise_active": bool(st.get("exercise_active", False)),
            "coheat_enabled": bool(cfg.get(CONF_GEN_COHEAT_ENABLED, DEFAULT_GEN_COHEAT_ENABLED)),
            "coheat_active": coheat_active,
            "fault_active": bool(st.get("fault_active", False)),
            "fault_reason": str(st.get("fault_reason") or ""),
            "fault_lockout_until": st.get("fault_lockout_until_iso"),
            "next_run_time": next_run_lbl,
            "visual_scene": coordinator.offgrid_visual_scene,
            "weekday_window": f"{cfg.get(CONF_GEN_FAV_WEEKDAY_START, DEFAULT_GEN_FAV_WEEKDAY_START)}–{cfg.get(CONF_GEN_FAV_WEEKDAY_END, DEFAULT_GEN_FAV_WEEKDAY_END)}",
            "weekend_window": f"{cfg.get(CONF_GEN_FAV_WEEKEND_START, DEFAULT_GEN_FAV_WEEKEND_START)}–{cfg.get(CONF_GEN_FAV_WEEKEND_END, DEFAULT_GEN_FAV_WEEKEND_END)}",
            "hardware_applied": applied,
        }
        coordinator.data["offgrid_generator"] = payload
        coordinator.data["generator_status"] = status_lbl
        coordinator.data["generator_attrs"] = payload
        coordinator.data["debug_status"] = f"Off-Grid: {status_lbl}"
        coordinator.data["dispatcher_status"] = f"Off-Grid: {status_lbl}"
        coordinator.data["dispatcher_attrs"] = {
            "debug_status": f"Off-Grid: {status_lbl}",
            "decision_summary": summ,
            "decision_reason_code": r_code,
            "hardware_applied": applied,
            "ess_mode": ess_mode,
            "offgrid_mode": True,
            "generator_running": gen_running,
            "generator_power_kw": round(gen_kw, 2),
        }
        return payload

    if curr_soc is None:
        return _publish("Sensor Unavailable", "offgrid_soc_unavailable", "Waiting for valid Battery SoC reading before controlling generator.", True)

    if (not dispatcher_enabled) or ess_mode == "Stop":
        if gridiq_owns:
            ok, note = await _async_command_generator(coordinator, False)
            st["gridiq_started"] = False
            st["stopped_at_iso"] = now_dt.isoformat()
            await coordinator.storage.async_save()
            record_decision_event(
                coordinator,
                category="inverter",
                title="Generator Stopped (GridIQ Paused)",
                detail=f"Stopped GridIQ-managed generator run ({note}).",
                severity="info",
                dedupe_key="offgrid_gen",
                signature="stopped_pause",
            )
            return _publish("Paused", "offgrid_paused", "Dispatcher paused — stopped GridIQ-managed generator run.", ok)
        return _publish("Paused", "offgrid_paused", "Dispatcher paused — generator automation idle.", True)

    if gridiq_owns and has_gen_pwr and gen_kw < GEN_MIN_ACTIVE_KW and elapsed_run_sec >= GEN_START_WATCHDOG_SEC:
        ok, note = await _async_command_generator(coordinator, False)
        lockout_until = now_dt + datetime.timedelta(seconds=GEN_FAULT_LOCKOUT_SEC)
        st["gridiq_started"] = False
        st["stopped_at_iso"] = now_dt.isoformat()
        st["fault_active"] = True
        st["fault_reason"] = (
            f"Generator produced {gen_kw:.2f} kW (< {GEN_MIN_ACTIVE_KW:.1f} kW) for "
            f"{int(elapsed_run_sec // 60)} min after start command — check fuel, breaker, or starter."
        )
        st["fault_lockout_until_iso"] = lockout_until.isoformat()
        await coordinator.storage.async_save()
        record_decision_event(
            coordinator,
            category="inverter",
            title="Generator Start Fault (Locked Out 60m)",
            detail=st["fault_reason"],
            severity="error",
            dedupe_key="offgrid_gen",
            signature="start_fault",
        )
        return _publish("Start Fault", "offgrid_gen_start_fault", st["fault_reason"], ok)

    if gen_running and not gridiq_owns:
        return _publish(
            "Running (Manual / External)",
            "offgrid_external_run",
            f"Generator running at {gen_kw:.1f} kW (started externally / by Cerbo GX) — GridIQ will not interrupt it.",
            True,
        )

    manual_force_start = ess_mode == "Force Charge"

    dp_wants_charge = False
    sim_attrs = coordinator.data.get("simulator_attrs") or {}
    sched = sim_attrs.get("schedule_48h") or sim_attrs.get("schedule") or []
    cur_slot_min = int(sim_attrs.get("slot_minutes") or 30)
    cur_slot_start = now_dt.replace(minute=(now_dt.minute // cur_slot_min) * cur_slot_min, second=0)
    cur_iso = cur_slot_start.isoformat()
    for row in sched:
        if isinstance(row, dict) and str(row.get("time") or row.get("start") or "").startswith(cur_iso[:16]):
            if str(row.get("action") or "").lower() in ("charge", "force_charge"):
                dp_wants_charge = True
            break

    emergency_trigger = bool((not in_fav) and emerg_soc > 0.0 and curr_soc <= emerg_soc)
    low_soc_fav_trigger = bool(in_fav and curr_soc <= floor_pct)

    if gridiq_owns:
        hard_stop_full = curr_soc >= 98.0
        reached_cutoff = curr_soc >= bulk_cutoff_soc and not manual_force_start
        min_run_met = elapsed_run_sec >= (eff_min_run_min * 60)

        should_stop = False
        stop_reason = ""
        if hard_stop_full:
            should_stop = True
            stop_reason = f"Battery reached {curr_soc:.0f}% (pack full)."
        elif st.get("exercise_active") and elapsed_run_sec >= (ex_duration_min * 60):
            should_stop = True
            stop_reason = f"Summer exercise run complete ({ex_duration_min} min)."
        elif reached_cutoff and (min_run_met or short_cycle["short_cycle_risk"]):
            should_stop = True
            stop_reason = f"Reached {bulk_info['reason']} ({curr_soc:.0f}%)."
        elif (not manual_force_start) and (not in_fav) and (not emergency_trigger) and min_run_met and curr_soc >= max(floor_pct + 10.0, emerg_soc + 15.0):
            should_stop = True
            stop_reason = f"Entered Quiet Hours with safe reserve ({curr_soc:.0f}%)."
        elif (not manual_force_start) and (not dp_wants_charge) and (not low_soc_fav_trigger) and (not emergency_trigger) and min_run_met and curr_soc >= (floor_pct + 15.0):
            should_stop = True
            stop_reason = f"Planned bulk run complete ({curr_soc:.0f}% · {int(elapsed_run_sec // 60)}m run)."

        if should_stop:
            if shadow_active:
                st["gridiq_started"] = False
                st["exercise_active"] = False
                st["stopped_at_iso"] = now_dt.isoformat()
                await coordinator.storage.async_save()
                return _publish("Shadow Mode", "offgrid_shadow_stop", f"Shadow Mode: would stop generator — {stop_reason}", False)
            ok, note = await _async_command_generator(coordinator, False)
            st["gridiq_started"] = False
            st["exercise_active"] = False
            st["stopped_at_iso"] = now_dt.isoformat()
            await coordinator.storage.async_save()
            record_decision_event(
                coordinator,
                category="inverter",
                title="Generator Stopped",
                detail=f"{stop_reason} ({note})",
                severity="ok",
                dedupe_key="offgrid_gen",
                signature="stopped",
            )
            return _publish("Standby", "offgrid_gen_stopped", stop_reason, ok)

        rem_min = max(0, int(round((eff_min_run_min * 60 - elapsed_run_sec) / 60.0)))
        rem_txt = f" · min run {rem_min}m left" if rem_min > 0 else ""
        return _publish(
            f"Running ({gen_kw:.1f} kW)" if has_gen_pwr else "Running",
            "offgrid_gen_running",
            f"Bulk charging toward {bulk_cutoff_soc:.0f}% ({bulk_info['reason']}{rem_txt}).",
            True,
        )

    if in_lockout:
        return _publish(
            "Start Fault (Locked Out)",
            "offgrid_gen_lockout",
            f"Automatic retry locked out until {lockout_dt.strftime('%H:%M')} after failed start.",
            False,
        )

    want_start = False
    start_reason = ""
    if manual_force_start and curr_soc < 98.0:
        want_start = True
        start_reason = f"Manual Force Charge requested (SoC {curr_soc:.0f}%)."
    elif emergency_trigger:
        want_start = True
        start_reason = f"Quiet-Hours Emergency Low-SoC Override ({curr_soc:.0f}% ≤ {emerg_soc:.0f}%)."
    elif in_fav and (dp_wants_charge or low_soc_fav_trigger) and curr_soc < (bulk_cutoff_soc - 2.0):
        want_start = True
        start_reason = (
            f"Planned favourable-hours bulk charge ({curr_soc:.0f}% → {bulk_cutoff_soc:.0f}% · {bulk_info['reason']})."
            if dp_wants_charge
            else f"Battery reached reserve floor ({curr_soc:.0f}% ≤ {floor_pct:.0f}%) during favourable hours."
        )
    elif in_fav and exercise_due and (curr_soc < 96.0 or bool(cfg.get(CONF_GEN_COHEAT_ENABLED, DEFAULT_GEN_COHEAT_ENABLED))):
        want_start = True
        st["exercise_active"] = True
        st["exercise_started_iso"] = now_dt.isoformat()
        start_reason = f"Scheduled {ex_duration_min}-min summer exercise run ({days_since_run:.0f} days since last run)." 

    if want_start:
        if (not manual_force_start) and (not emergency_trigger) and elapsed_off_sec < (min_cool_min * 60):
            cool_rem = max(1, int(round((min_cool_min * 60 - elapsed_off_sec) / 60.0)))
            return _publish(
                "Cooldown",
                "offgrid_gen_cooldown",
                f"Engine cooldown active ({cool_rem} min remaining before restart).",
                True,
            )

        if shadow_active:
            return _publish(
                "Shadow Mode",
                "offgrid_shadow_start",
                f"Shadow Mode: would start generator — {start_reason}",
                False,
            )

        ok, note = await _async_command_generator(coordinator, True)
        if ok:
            st["gridiq_started"] = True
            st["started_at_iso"] = now_dt.isoformat()
            st["last_run_iso"] = now_dt.isoformat()
            st["today_starts"] = int(st.get("today_starts") or 0) + 1
            st["lifetime_starts"] = int(st.get("lifetime_starts") or 0) + 1
            await coordinator.storage.async_save()
            record_decision_event(
                coordinator,
                category="inverter",
                title="Generator Started",
                detail=f"{start_reason} ({note})",
                severity="info",
                dedupe_key="offgrid_gen",
                signature="started",
            )
            return _publish("Starting", "offgrid_gen_starting", start_reason, True)
        return _publish("Control Unavailable", "offgrid_gen_cmd_failed", f"Could not command generator start ({note}).", False)

    if not in_fav:
        nxt = f" · Next run {next_run_lbl}" if next_run_lbl else ""
        return _publish(
            "Quiet Hours",
            "offgrid_quiet_hours",
            f"Quiet hours active — generator held off (SoC {curr_soc:.0f}%{nxt}).",
            True,
        )

    nxt = f" · Next planned run {next_run_lbl}" if next_run_lbl else " · Solar covers upcoming demand"
    return _publish(
        "Standby",
        "offgrid_standby",
        f"Standing by in favourable hours (SoC {curr_soc:.0f}% · Bulk cutoff {bulk_cutoff_soc:.0f}%{nxt}).",
        True,
    )
