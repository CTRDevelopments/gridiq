"""Guided 2-Minute Hardware Commissioning Self-Test & Persistent Scorecard (Inverter & EV Charger)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.base import (
    ChargerIntent,
    ChargerIntentType,
    HeatPumpIntent,
    HeatPumpIntentType,
    InverterIntent,
    InverterIntentType,
)
from ..const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DHW_CYLINDER_TEMP,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_TARGET,
    CONF_DIVERTER_STATUS_ENTITY,
    CONF_EBUSD_OPERATING_MODE_ENTITY,
    CONF_EBUSD_PREFIX,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_HEATPUMP_BACKEND,
    CONF_HP_CLIMATE_ENTITY,
    CONF_HP_DHW_BOOST_ENTITY,
    CONF_HP_FLOW_SETPOINT_ENTITY,
    CONF_HP_WATER_HEATER_ENTITY,
    DEFAULT_DIVERTER_BOOST_TARGET,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER_BACKEND,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_MODE_ENTITY,
    CONF_EV_POWER,
    CONF_EV_STATUS_ENTITY,
    CONF_GOODWE_ECO_POWER_ENTITY,
    CONF_GOODWE_EMS_MODE_ENTITY,
    CONF_GOODWE_EMS_POWER_ENTITY,
    CONF_GRID_POWER,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_HOME_POWER,
    CONF_INVERTER_BACKEND,
    CONF_MIN_SOC_ENTITY,
    CONF_PV_POWER,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_LUX_AC_CHARGE_SOC_ENTITY,
    CONF_LUX_AC_CHARGE_START1,
    CONF_LUX_DISCHARGE_START1,
    CONF_SE_AC_CHARGE_POLICY_ENTITY,
    CONF_SE_COMMAND_MODE_ENTITY,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
    CONF_SUNSYNK_PROG1_SOC_ENTITY,
    CONF_SUNSYNK_SOLAR_SELL_ENTITY,
    CONF_SUNSYNK_USE_TIMER_ENTITY,
    CONF_SE_CONTROL_MODE_ENTITY,
    CONF_SE_DEFAULT_MODE_ENTITY,
    CONF_SIGEN_EMS_MODE_ENTITY,
    CONF_SIGEN_REMOTE_EMS_SWITCH,
    CONF_SOLAX_PASSIVE_GRID_ENTITY,
    CONF_SOLAX_RC_MODE_ENTITY,
    CONF_WORK_MODE_ENTITY,
    CONTROL_SCOPE_CHARGE_ONLY,
    DEFAULT_CONTROL_SCOPE,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
)
from .inverter_adapter import (
    async_execute_charger_intent,
    capture_inverter_baseline,
    get_active_charger_adapter,
    get_active_inverter_adapter,
    read_charger_telemetry,
    read_inverter_telemetry,
)
from .load_forecaster import get_shadow_mode_status

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

DEFAULT_TEST_PULSE_KW = 1.5
DEFAULT_SETTLE_SEC = 30.0
WATCHDOG_TIMEOUT_SEC = 55.0
POST_RESTORE_CONFLICT_GRACE_SEC = 20.0
OFF_GRID_SAFE_LOAD_MAX_KW = 3.0
OFF_GRID_SAFE_MIN_SOC_PCT = 25.0


def compute_hardware_fingerprint(config: dict[str, Any], domain: str) -> str:
    """Compute a stable fingerprint of mapped hardware entities to detect config drift."""
    if domain == "ev_charger":
        keys = (
            CONF_EV_CHARGER_BACKEND,
            CONF_EV_POWER,
            CONF_EV_STATUS_ENTITY,
            CONF_EV_MODE_ENTITY,
            CONF_EV_CHARGE_SWITCH_ENTITY,
            CONF_EV_CURRENT_LIMIT_ENTITY,
        )
    elif domain == "heat_pump":
        keys = (
            CONF_HEATPUMP_BACKEND,
            CONF_EBUSD_PREFIX,
            CONF_EBUSD_OPERATING_MODE_ENTITY,
            CONF_HP_CLIMATE_ENTITY,
            CONF_HP_FLOW_SETPOINT_ENTITY,
            CONF_HP_WATER_HEATER_ENTITY,
            CONF_HP_DHW_BOOST_ENTITY,
            CONF_DHW_CYLINDER_TEMP,
            CONF_DIVERTER_BOOST_ENTITY,
            CONF_DIVERTER_BOOST_TARGET,
        )
    else:
        keys = (
            CONF_INVERTER_BACKEND,
            CONF_BATTERY_SOC,
            CONF_BATTERY_POWER,
            CONF_PV_POWER,
            CONF_GRID_POWER,
            CONF_HOME_POWER,
            CONF_GX_GRID_SETPOINT_ENTITY,
            CONF_GX_MIN_SOC_ENTITY,
            CONF_GX_VEBUS_MODE_ENTITY,
            CONF_GRID_SWITCH_POSITION,
            CONF_WORK_MODE_ENTITY,
            CONF_MIN_SOC_ENTITY,
            CONF_CHARGE_POWER_LIMIT_ENTITY,
            CONF_DISCHARGE_POWER_LIMIT_ENTITY,
            CONF_SOLAX_RC_MODE_ENTITY,
            CONF_SOLAX_PASSIVE_GRID_ENTITY,
            CONF_GOODWE_EMS_MODE_ENTITY,
            CONF_GOODWE_EMS_POWER_ENTITY,
            CONF_GOODWE_ECO_POWER_ENTITY,
            CONF_SIGEN_REMOTE_EMS_SWITCH,
            CONF_SIGEN_EMS_MODE_ENTITY,
            CONF_SE_CONTROL_MODE_ENTITY,
            CONF_SE_AC_CHARGE_POLICY_ENTITY,
            CONF_SE_COMMAND_MODE_ENTITY,
            CONF_SE_DEFAULT_MODE_ENTITY,
            CONF_FORCE_CHARGE_SWITCH_ENTITY,
            CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
            CONF_LUX_AC_CHARGE_SOC_ENTITY,
            CONF_LUX_AC_CHARGE_START1,
            CONF_LUX_DISCHARGE_START1,
            CONF_SUNSYNK_USE_TIMER_ENTITY,
            CONF_SUNSYNK_PROG1_CHARGE_ENTITY,
            CONF_SUNSYNK_PROG1_SOC_ENTITY,
            CONF_SUNSYNK_SOLAR_SELL_ENTITY,
            CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
        )
    payload = {k: config.get(k) for k in keys if config.get(k) is not None}
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _make_step(step_id: str, title: str, *, opt_in: bool = False) -> dict[str, Any]:
    return {
        "id": step_id,
        "title": title,
        "status": "pending",
        "opt_in": opt_in,
        "evidence": "",
        "diagnosis": "",
        "confirm_prompt": "",
        "metrics": {},
    }


def build_inverter_test_plan(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Build dynamic, capability-driven Inverter commissioning test plan."""
    adapter = get_active_inverter_adapter(coordinator)
    caps = adapter.effective_capabilities(coordinator.config)
    steps: list[dict[str, Any]] = [
        _make_step("telemetry_balance", "Telemetry & Polarity Check (Read-Only)"),
    ]
    if caps.supports_min_soc_write:
        steps.append(_make_step("min_soc_write", "Minimum SoC / Reserve Write"))
    if caps.supports_direct_charge_kw:
        steps.append(_make_step("force_charge", "Force Charge Pulse (~1.5 kW)"))
    if caps.supports_hold_mode:
        steps.append(_make_step("hold_battery", "Hold / Battery Standby"))
    if caps.supports_direct_export_kw:
        steps.append(_make_step("force_export", "Force Export Pulse (~1.5 kW)"))
    offgrid_enabled = bool(
        coordinator.config.get(CONF_ENABLE_OFF_GRID_IDLE, False)
        or coordinator.controls.get("off_grid_idle_enable", False)
    )
    if caps.supports_island_mode and offgrid_enabled:
        steps.append(
            _make_step("off_grid_island", "Off-Grid Islanding (Opt-In)", opt_in=True)
        )
    return steps


def build_ev_charger_test_plan(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Build dynamic, capability-driven EV Charger commissioning test plan."""
    adapter = get_active_charger_adapter(coordinator)
    caps = adapter.capabilities
    steps: list[dict[str, Any]] = [
        _make_step("ev_telemetry", "Charger Telemetry & Plug Check (Read-Only)"),
        _make_step("ev_start", "Start Charge Pulse"),
    ]
    if caps.supports_current_modulation:
        steps.append(_make_step("ev_modulate", "Current Modulation Step (+2A)"))
    steps.append(_make_step("ev_stop", "Stop / Pause Charge"))
    return steps


def build_heat_pump_test_plan(coordinator: GridIQCoordinator) -> list[dict[str, Any]]:
    """Build dynamic, non-short-cycling Heat Pump & Diverter commissioning test plan."""
    from ..adapters.registry import resolve_heatpump_adapter

    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    steps: list[dict[str, Any]] = [
        _make_step("hp_telemetry", "Heat Pump Telemetry & Readback Check (Read-Only)"),
    ]
    if not caps.is_advisory_only and (caps.supports_flow_temp_control or caps.supports_room_temp_control):
        steps.append(
            _make_step("hp_setpoint_handshake", "Space / Flow Setpoint Write & Restore")
        )
    if not caps.is_advisory_only and caps.supports_dhw_boost:
        steps.append(
            _make_step("hp_dhw_boost_cancel", "1× Hot Water (DHW) Start & Cancel")
        )
    if caps.supports_diverter_boost and bool(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY)):
        steps.append(
            _make_step("hp_diverter_boost_cancel", "Immersion / Solar Diverter Start & Cancel")
        )
    return steps


def _summarize_scorecard(
    domain: str,
    adapter_id: str,
    adapter_name: str,
    fingerprint: str,
    control_scope: str,
    steps: list[dict[str, Any]],
    state: str,
) -> dict[str, Any]:
    """Summarize step outcomes into a persistent scorecard with Charge-Only bridge eligibility."""
    passed_cnt = sum(1 for s in steps if s["status"] in ("passed", "confirmed"))
    failed_cnt = sum(1 for s in steps if s["status"] in ("failed", "failed_overridden"))
    skipped_cnt = sum(1 for s in steps if s["status"] == "skipped")
    applicable_cnt = max(1, len(steps) - skipped_cnt)

    charge_step = next((s for s in steps if s["id"] == "force_charge"), None)
    export_step = next((s for s in steps if s["id"] == "force_export"), None)
    charge_ok = charge_step is not None and charge_step["status"] in ("passed", "confirmed")
    export_not_passed = export_step is not None and export_step["status"] in (
        "skipped",
        "failed",
        "failed_overridden",
    )
    charge_only_ready = domain == "inverter" and charge_ok and export_not_passed

    if failed_cnt == 0 and passed_cnt > 0 and state == "completed":
        if control_scope == CONTROL_SCOPE_CHARGE_ONLY and domain == "inverter":
            badge = f"Charge-Only Verified ({passed_cnt}/{applicable_cnt})"
        else:
            lbl = "Inverter Verified" if domain == "inverter" else ("Heat Pump Verified" if domain == "heat_pump" else "Charger Verified")
            badge = f"{lbl} ({passed_cnt}/{applicable_cnt})"
        overall = "verified"
    elif failed_cnt > 0:
        badge = f"Test Halted ({passed_cnt}/{applicable_cnt} passed)"
        overall = "failed"
    else:
        badge = f"Incomplete ({passed_cnt}/{applicable_cnt})"
        overall = "incomplete"

    return {
        "domain": domain,
        "adapter_id": adapter_id,
        "adapter_name": adapter_name,
        "fingerprint": fingerprint,
        "control_scope": control_scope,
        "overall": overall,
        "badge": badge,
        "passed_count": passed_cnt,
        "failed_count": failed_cnt,
        "skipped_count": skipped_cnt,
        "applicable_count": applicable_cnt,
        "charge_only_bridge_ready": charge_only_ready,
        "completed_at": dt_util.now().replace(microsecond=0).isoformat(),
        "steps": [dict(s) for s in steps],
    }


def _decorate_persisted_card(
    coordinator: GridIQCoordinator, domain: str, raw_card: dict[str, Any] | None
) -> dict[str, Any] | None:
    if not isinstance(raw_card, dict):
        return None
    card = dict(raw_card)
    curr_fp = compute_hardware_fingerprint(coordinator.config, domain)
    drift = bool(card.get("fingerprint") and card.get("fingerprint") != curr_fp)
    card["drift_detected"] = drift
    if drift:
        card["drift_note"] = "Hardware Changed — Re-Test Recommended"
    return card


def get_commissioning_state(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return active commissioning runner state plus persisted inverter & EV scorecards."""
    cards = coordinator.storage.get_commissioning_scorecards()
    inv_card = _decorate_persisted_card(coordinator, "inverter", cards.get("inverter"))
    ev_card = _decorate_persisted_card(coordinator, "ev_charger", cards.get("ev_charger"))
    hp_card = _decorate_persisted_card(coordinator, "heat_pump", cards.get("heat_pump"))
    sess = getattr(coordinator, "_commissioning_session", None)
    active_sess = None
    if isinstance(sess, dict):
        s_list = [dict(s) for s in (sess.get("steps") or [])]
        passed_so_far = sum(1 for s in s_list if s.get("status") in ("passed", "confirmed"))
        active_sess = {
            "domain": sess.get("domain"),
            "state": sess.get("state"),
            "current_index": sess.get("current_index", 0),
            "passed_count": passed_so_far,
            "total_steps": len(s_list),
            "control_scope": sess.get("control_scope"),
            "was_shadow_mode": bool(sess.get("was_shadow_mode", False)),
            "steps": s_list,
            "message": str(sess.get("message") or ""),
        }
    return {
        "active": bool(getattr(coordinator, "_commissioning_active", False)),
        "control_scope": str(coordinator.controls.get("control_scope", DEFAULT_CONTROL_SCOPE)),
        "charge_only_mode": bool(getattr(coordinator, "is_charge_only_mode", False)),
        "session": active_sess,
        "scorecards": {
            "inverter": inv_card,
            "ev_charger": ev_card,
            "heat_pump": hp_card,
        },
        "planned_steps": {
            "inverter": [s["title"] for s in build_inverter_test_plan(coordinator)],
            "ev_charger": [s["title"] for s in build_ev_charger_test_plan(coordinator)]
            if coordinator.ev_enabled
            else [],
            "heat_pump": [s["title"] for s in build_heat_pump_test_plan(coordinator)]
            if coordinator.heat_pump_enabled
            else [],
        },
    }


def _cancel_watchdog(sess: dict[str, Any] | None) -> None:
    if not isinstance(sess, dict):
        return
    wd = sess.pop("_watchdog_task", None)
    if wd is not None and not wd.done():
        wd.cancel()


def _cancel_runner_task(sess: dict[str, Any] | None) -> None:
    if not isinstance(sess, dict):
        return
    rt = sess.pop("_runner_task", None)
    cur_t = None
    try:
        cur_t = asyncio.current_task()
    except RuntimeError:
        pass
    if rt is not None and rt is not cur_t and not rt.done():
        rt.cancel()


def _publish_live_progress(coordinator: GridIQCoordinator) -> dict[str, Any]:
    payload = get_commissioning_state(coordinator)
    coordinator.data["commissioning"] = payload
    coordinator.async_set_updated_data(coordinator.data)
    return payload


async def _async_restore_hardware_baseline(
    coordinator: GridIQCoordinator, domain: str, sess: dict[str, Any]
) -> None:
    """Immediately restore inverter, EV charger, or heat pump back to pre-test snapshot."""
    if domain == "heat_pump":
        from ..adapters.registry import resolve_heatpump_adapter

        adapter = resolve_heatpump_adapter(coordinator.config)
        if sess.get("_hp_dhw_touched"):
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.CANCEL_DHW_BOOST,
                    reason="Commissioning test restore (end 1x DHW boost)",
                ),
            )
            sess["_hp_dhw_touched"] = False
        if sess.get("_hp_diverter_touched"):
            div_target = str(
                coordinator.controls.get("diverter_boost_target")
                or coordinator.config.get(CONF_DIVERTER_BOOST_TARGET)
                or DEFAULT_DIVERTER_BOOST_TARGET
            )
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.CANCEL_DIVERTER,
                    diverter_target=div_target,
                    duration_mins=0,
                    reason="Commissioning test restore (cancel immersion boost)",
                ),
            )
            sess["_hp_diverter_touched"] = False
        if sess.get("_hp_setpoint_touched"):
            base_hp = sess.get("pre_hp_baseline") or {}
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.RESUME_AUTO,
                    target_temp_c=base_hp.get("original_target_temp"),
                    restore_flow_temp_c=base_hp.get("original_flow_setpoint"),
                    restore_hvac_mode=base_hp.get("original_hvac_mode"),
                    restore_heating_curve=base_hp.get("original_heating_curve"),
                    reason="Commissioning test restore (restore saved heat pump baseline)",
                ),
            )
            sess["_hp_setpoint_touched"] = False
        return

    if domain == "ev_charger":
        adapter = get_active_charger_adapter(coordinator)
        pre_charging = bool(sess.get("pre_ev_charging", False))
        pre_amps = int(sess.get("pre_ev_amps") or adapter.capabilities.min_amps)
        if pre_charging:
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                ChargerIntent(
                    intent=ChargerIntentType.START,
                    target_amps=pre_amps,
                    reason="Commissioning test restore (resume prior charge)",
                ),
            )
        else:
            await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                ChargerIntent(
                    intent=ChargerIntentType.STOP,
                    reason="Commissioning test restore (stop pulse)",
                ),
            )
        return

    adapter = get_active_inverter_adapter(coordinator)
    base = sess.get("pre_baseline") or coordinator.storage.get_inverter_baseline()
    await adapter.async_execute_intent(
        coordinator.hass,
        coordinator.config,
        InverterIntent(
            intent=InverterIntentType.SAFE_PARK,
            target_soc_pct=base.get("original_min_soc_pct"),
            restore_work_mode=base.get("original_work_mode"),
            restore_charge_limit=base.get("original_charge_limit"),
            restore_discharge_limit=base.get("original_discharge_limit"),
            reason="Commissioning test baseline restore",
        ),
    )


async def _async_finalize_session(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    *,
    final_state: str,
    message: str,
) -> dict[str, Any]:
    """Restore hardware, persist ticked scorecard, re-arm normal dispatcher & return cleanly."""
    _cancel_watchdog(sess)
    _cancel_runner_task(sess)
    domain = str(sess.get("domain") or "inverter")
    try:
        await _async_restore_hardware_baseline(coordinator, domain, sess)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridIQ commissioning restore error (%s): %s", domain, err)

    sess["state"] = final_state
    sess["message"] = message

    if domain == "heat_pump":
        from ..adapters.registry import resolve_heatpump_adapter

        adapter = resolve_heatpump_adapter(coordinator.config)
    elif domain == "inverter":
        adapter = get_active_inverter_adapter(coordinator)
    else:
        adapter = get_active_charger_adapter(coordinator)

    card = _summarize_scorecard(
        domain=domain,
        adapter_id=adapter.adapter_id,
        adapter_name=adapter.display_name,
        fingerprint=compute_hardware_fingerprint(coordinator.config, domain),
        control_scope=str(sess.get("control_scope") or DEFAULT_CONTROL_SCOPE),
        steps=list(sess.get("steps") or []),
        state=final_state,
    )
    coordinator.storage.save_commissioning_scorecard(domain, card)
    await coordinator.storage.async_save()

    cm_adapter = "thermal" if domain == "heat_pump" else ("ev" if domain == "ev_charger" else "inverter")
    coordinator._commissioning_grace_until = time.monotonic() + POST_RESTORE_CONFLICT_GRACE_SEC
    if hasattr(coordinator, "conflict_monitor") and coordinator.conflict_monitor is not None:
        coordinator.conflict_monitor.clear_adapter_expectations(cm_adapter)
    coordinator._commissioning_active = False
    state_payload = get_commissioning_state(coordinator)
    coordinator.data["commissioning"] = state_payload
    coordinator.async_set_updated_data(coordinator.data)
    return state_payload


def _arm_step_watchdog(
    coordinator: GridIQCoordinator, sess: dict[str, Any], timeout_s: float = WATCHDOG_TIMEOUT_SEC
) -> None:
    """Arm hard backend watchdog so hardware can NEVER remain stuck if browser disconnects."""
    _cancel_watchdog(sess)

    async def _watchdog_coro() -> None:
        try:
            await asyncio.sleep(timeout_s)
        except asyncio.CancelledError:
            return
        if getattr(coordinator, "_commissioning_session", None) is sess and sess.get("state") in (
            "running",
            "awaiting_confirm",
            "awaiting_opt_in",
        ):
            _LOGGER.warning(
                "GridIQ commissioning watchdog expired after %.0fs — auto-restoring hardware baseline",
                timeout_s,
            )
            await _async_finalize_session(
                coordinator,
                sess,
                final_state="aborted",
                message=f"Auto-restored hardware safely after {int(timeout_s)}s inactivity watchdog.",
            )

    try:
        sess["_watchdog_task"] = asyncio.create_task(_watchdog_coro())
    except RuntimeError:
        pass


async def _async_run_inverter_step(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    step: dict[str, Any],
    *,
    poll_interval_s: float = 1.0,
    settle_sec: float = DEFAULT_SETTLE_SEC,
) -> str:
    """Execute one inverter commissioning step. Returns 'next' | 'awaiting_confirm' | 'halted'."""
    adapter = get_active_inverter_adapter(coordinator)
    hass = coordinator.hass
    cfg = coordinator.config
    controls = coordinator.controls
    caps = adapter.effective_capabilities(cfg)
    sid = step["id"]
    step["status"] = "running"
    step["diagnosis"] = ""
    step["confirm_prompt"] = ""

    if sid == "telemetry_balance":
        tel = read_inverter_telemetry(coordinator)
        soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
        if soc is None:
            step["status"] = "failed"
            step["evidence"] = "Battery State of Charge sensor is unavailable or non-numeric."
            step["diagnosis"] = "Check your Battery SoC entity under Configure → Inverter, Battery & Grid."
            return "halted"
        pv_kw = max(0.0, tel.pv_power_kw)
        grid_kw = tel.grid_power_kw
        batt_kw = tel.battery_power_kw
        home_kw = max(0.0, tel.home_power_kw)
        expected_home = pv_kw + grid_kw - batt_kw
        imbalance = abs(expected_home - home_kw)
        max_flow = max(1.0, pv_kw, abs(grid_kw), abs(batt_kw), home_kw)
        tol = max(0.85, 0.35 * max_flow)
        step["metrics"] = {
            "soc_pct": round(soc, 1),
            "pv_kw": round(pv_kw, 2),
            "grid_kw": round(grid_kw, 2),
            "battery_kw": round(batt_kw, 2),
            "home_kw": round(home_kw, 2),
            "imbalance_kw": round(imbalance, 2),
        }
        if (not tel.home_power_derived) and imbalance > tol:
            step["status"] = "failed"
            step["evidence"] = (
                f"Energy balance mismatch of {imbalance:.2f} kW "
                f"(PV {pv_kw:.2f} + Grid {grid_kw:+.2f} − Battery {batt_kw:+.2f} = {expected_home:.2f} kW vs Home {home_kw:.2f} kW)."
            )
            step["diagnosis"] = (
                "Likely cause: Grid Power or Battery Power sign is inverted — check Invert Grid/Battery Power Sign under Configure."
            )
            return "halted"
        step["status"] = "passed"
        step["evidence"] = (
            f"All telemetry live & balanced — SoC {soc:.1f}%, PV {pv_kw:.2f} kW, "
            f"Grid {grid_kw:+.2f} kW, Battery {batt_kw:+.2f} kW, Home {home_kw:.2f} kW."
        )
        return "next"

    if sid == "min_soc_write":
        tel = read_inverter_telemetry(coordinator)
        base = sess.get("pre_baseline") or {}
        orig_soc = base.get("original_min_soc_pct")
        if orig_soc is None:
            step["status"] = "skipped"
            step["evidence"] = "Minimum SoC skipped — original reserve sensor could not be read safely."
            return "next"
        nudge_step = max(5.0, float(caps.min_soc_step_pct))
        live_soc = float(tel.battery_soc_pct)
        cand_up = float(orig_soc) + nudge_step
        cand_dn = float(orig_soc) - nudge_step
        if cand_up <= min(90.0, live_soc - 5.0):
            test_soc = cand_up
        elif cand_dn >= 10.0:
            test_soc = cand_dn
        else:
            step["status"] = "skipped"
            step["evidence"] = f"Minimum SoC skipped — no safe nudge margin around {orig_soc:.0f}% (live SoC {live_soc:.0f}%)."
            return "next"

        out = await adapter.async_execute_intent(
            hass,
            cfg,
            InverterIntent(
                intent=InverterIntentType.SELF_USE,
                target_soc_pct=test_soc,
                reason=f"Commissioning Min SoC test ({orig_soc:.0f}% -> {test_soc:.0f}%)",
            ),
        )
        await _async_restore_hardware_baseline(coordinator, "inverter", sess)
        step["metrics"] = {"original_soc_pct": orig_soc, "tested_soc_pct": test_soc}
        if not out.applied:
            step["status"] = "failed"
            step["evidence"] = f"Minimum SoC write rejected ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Confirm your inverter integration is not in Read-Only mode and Min SoC entity is writable."
            return "halted"
        step["status"] = "passed"
        step["evidence"] = (
            f"Minimum SoC write passed — nudged reserve from {orig_soc:.0f}% to {test_soc:.0f}% and restored {orig_soc:.0f}% cleanly."
        )
        return "next"

    if sid == "force_charge":
        before = read_inverter_telemetry(coordinator)
        if before.battery_soc_pct >= 92.0:
            step["status"] = "skipped"
            step["evidence"] = f"Force Charge skipped — battery SoC is {before.battery_soc_pct:.0f}% (already near full)."
            return "next"
        max_chg = max(0.5, float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW)))
        pulse_kw = round(min(DEFAULT_TEST_PULSE_KW, max_chg), 2)
        cmd_kw = (
            round(min(max_chg, pulse_kw + max(0.0, before.home_power_kw)), 2)
            if caps.grid_setpoint_includes_house_load
            else pulse_kw
        )
        # CRITICAL: On Victron ESS (grid_setpoint_includes_house_load), NEVER raise min_soc above live_soc
        # during a gentle 1.5 kW test pulse, or ESS Recharge latches at full 20 kW inverter power!
        chg_target_soc = (
            None
            if caps.grid_setpoint_includes_house_load
            else min(95.0, before.battery_soc_pct + 10.0)
        )
        out = await adapter.async_execute_intent(
            hass,
            cfg,
            InverterIntent(
                intent=InverterIntentType.FORCE_CHARGE,
                target_power_kw=cmd_kw,
                target_soc_pct=chg_target_soc,
                reason=f"Commissioning Force Charge pulse ({pulse_kw:.1f} kW)",
            ),
        )
        if not out.applied:
            await _async_restore_hardware_baseline(coordinator, "inverter", sess)
            step["status"] = "failed"
            step["evidence"] = f"Force Charge command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Check that inverter write mode / Remote EMS is enabled and control entities are mapped."
            return "halted"

        chg_settle = max(settle_sec, 35.0) if (not before.grid_connected and poll_interval_s > 0) else settle_sec
        elapsed = 0.0
        after = before
        batt_delta = 0.0
        grid_delta = 0.0
        while elapsed < chg_settle:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_inverter_telemetry(coordinator)
            batt_delta = after.battery_power_kw - before.battery_power_kw
            grid_delta = after.grid_power_kw - before.grid_power_kw
            if batt_delta >= 0.50 or after.battery_power_kw >= max(0.50, pulse_kw * 0.45):
                break
            if batt_delta <= -0.50:
                break

        await _async_restore_hardware_baseline(coordinator, "inverter", sess)
        # Give high-power inverters up to 8s to ramp back down before starting Hold / Standby
        if poll_interval_s > 0:
            ramp_elapsed = 0.0
            while ramp_elapsed < 8.0:
                await asyncio.sleep(poll_interval_s)
                ramp_elapsed += max(poll_interval_s, 1.0)
                cur_t = read_inverter_telemetry(coordinator)
                if cur_t.battery_power_kw <= 0.60:
                    break
        step["metrics"] = {
            "command_kw": pulse_kw,
            "before_batt_kw": round(before.battery_power_kw, 2),
            "after_batt_kw": round(after.battery_power_kw, 2),
            "batt_delta_kw": round(batt_delta, 2),
            "grid_delta_kw": round(grid_delta, 2),
        }
        if batt_delta >= 0.50 or after.battery_power_kw >= max(0.50, pulse_kw * 0.45):
            step["status"] = "passed"
            step["evidence"] = (
                f"Force Charge passed — commanded {pulse_kw:.1f} kW charge; battery moved from "
                f"{before.battery_power_kw:+.2f} kW to {after.battery_power_kw:+.2f} kW "
                f"({batt_delta:+.2f} kW delta, grid {grid_delta:+.2f} kW)."
            )
            return "next"
        if batt_delta <= -0.50:
            step["status"] = "failed"
            step["evidence"] = (
                f"Force Charge failed — commanded {pulse_kw:.1f} kW charge, but battery moved from "
                f"{before.battery_power_kw:+.2f} kW to {after.battery_power_kw:+.2f} kW (discharging direction)."
            )
            step["diagnosis"] = (
                "Likely cause: Invert Battery Power Sign needs toggling under Configure → Inverter, Battery & Grid."
            )
            return "halted"

        step["status"] = "failed"
        step["evidence"] = (
            f"Force Charge failed — commanded {pulse_kw:.1f} kW charge, but battery stayed at "
            f"{after.battery_power_kw:+.2f} kW (delta {batt_delta:+.2f} kW after {int(settle_sec)}s)."
        )
        step["diagnosis"] = (
            "Likely cause: inverter integration is in Read-Only Mode, BMS is limiting charge, or another EMS overrides GridIQ."
        )
        return "halted"

    if sid == "hold_battery":
        before = read_inverter_telemetry(coordinator)
        out = await adapter.async_execute_intent(
            hass,
            cfg,
            InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_soc_pct=min(95.0, max(10.0, before.battery_soc_pct)),
                reason="Commissioning Hold / Standby test",
            ),
        )
        if not out.applied:
            await _async_restore_hardware_baseline(coordinator, "inverter", sess)
            step["status"] = "failed"
            step["evidence"] = f"Hold / Standby command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Verify inverter Hold / Standby control entity is mapped and writable."
            return "halted"

        max_chg_cfg = max(1.0, float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW)))
        hold_tol_kw = round(max(0.45, min(0.75, max_chg_cfg * 0.035)), 2)
        elapsed = 0.0
        after = before
        hold_settle = min(30.0, settle_sec)
        while elapsed < hold_settle:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_inverter_telemetry(coordinator)
            if abs(after.battery_power_kw) <= hold_tol_kw:
                break

        await _async_restore_hardware_baseline(coordinator, "inverter", sess)
        step["metrics"] = {
            "before_batt_kw": round(before.battery_power_kw, 2),
            "after_batt_kw": round(after.battery_power_kw, 2),
            "tolerance_kw": hold_tol_kw,
        }
        if abs(after.battery_power_kw) <= hold_tol_kw:
            step["status"] = "passed"
            step["evidence"] = (
                f"Hold / Standby passed — battery settled from {before.battery_power_kw:+.2f} kW "
                f"to {after.battery_power_kw:+.2f} kW (within ±{hold_tol_kw:.2f} kW standby band)."
            )
            return "next"
        step["status"] = "failed"
        step["evidence"] = (
            f"Hold / Standby failed — battery remained at {after.battery_power_kw:+.2f} kW "
            f"(expected within ±{hold_tol_kw:.2f} kW)."
        )
        step["diagnosis"] = "Check whether your inverter requires a separate standby work mode or discharge limit entity."
        return "halted"

    if sid == "force_export":
        if str(sess.get("control_scope") or DEFAULT_CONTROL_SCOPE) == CONTROL_SCOPE_CHARGE_ONLY:
            step["status"] = "skipped"
            step["evidence"] = "Force Export skipped — Charge-Only Mode (No Forced Export) is active."
            return "next"
        before = read_inverter_telemetry(coordinator)
        if before.battery_soc_pct <= 25.0:
            step["status"] = "skipped"
            step["evidence"] = f"Force Export skipped — battery SoC is {before.battery_soc_pct:.0f}% (below 25% safe export test floor)."
            return "next"
        max_exp = max(0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)))
        if max_exp < 0.5:
            step["status"] = "skipped"
            step["evidence"] = f"Force Export skipped — Max Export Rate is set to {max_exp:.1f} kW."
            return "next"
        pulse_kw = round(min(DEFAULT_TEST_PULSE_KW, max_exp), 2)
        out = await adapter.async_execute_intent(
            hass,
            cfg,
            InverterIntent(
                intent=InverterIntentType.FORCE_EXPORT,
                target_power_kw=pulse_kw,
                target_soc_pct=max(15.0, before.battery_soc_pct - 10.0),
                reason=f"Commissioning Force Export pulse ({pulse_kw:.1f} kW)",
            ),
        )
        if not out.applied:
            await _async_restore_hardware_baseline(coordinator, "inverter", sess)
            step["status"] = "failed"
            step["evidence"] = f"Force Export command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Check export enable / G99 export limit in your inverter app, or switch to Charge-Only Mode."
            return "halted"

        elapsed = 0.0
        after = before
        batt_delta = 0.0
        grid_delta = 0.0
        while elapsed < settle_sec:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_inverter_telemetry(coordinator)
            batt_delta = after.battery_power_kw - before.battery_power_kw
            grid_delta = after.grid_power_kw - before.grid_power_kw
            if batt_delta <= -0.50 or grid_delta <= -0.50:
                break
            if batt_delta >= 0.50:
                break

        await _async_restore_hardware_baseline(coordinator, "inverter", sess)
        step["metrics"] = {
            "command_kw": pulse_kw,
            "before_batt_kw": round(before.battery_power_kw, 2),
            "after_batt_kw": round(after.battery_power_kw, 2),
            "batt_delta_kw": round(batt_delta, 2),
            "before_grid_kw": round(before.grid_power_kw, 2),
            "after_grid_kw": round(after.grid_power_kw, 2),
            "grid_delta_kw": round(grid_delta, 2),
        }
        if batt_delta <= -0.50 or grid_delta <= -0.50:
            step["status"] = "passed"
            step["evidence"] = (
                f"Force Export passed — commanded {pulse_kw:.1f} kW export; battery shifted "
                f"{before.battery_power_kw:+.2f} kW → {after.battery_power_kw:+.2f} kW "
                f"and grid shifted {before.grid_power_kw:+.2f} kW → {after.grid_power_kw:+.2f} kW."
            )
            return "next"
        step["status"] = "failed"
        step["evidence"] = (
            f"Force Export failed — commanded {pulse_kw:.1f} kW export, but battery moved {batt_delta:+.2f} kW "
            f"and grid moved {grid_delta:+.2f} kW after {int(settle_sec)}s."
        )
        step["diagnosis"] = (
            "Likely cause: inverter export is capped/disabled (zero-export setting) or Grid Power sign is inverted. "
            "You can still use GridIQ safely in Charge-Only Mode."
        )
        return "halted"

    if sid == "off_grid_island":
        before = read_inverter_telemetry(coordinator)
        if before.home_power_kw > OFF_GRID_SAFE_LOAD_MAX_KW:
            step["status"] = "skipped"
            step["evidence"] = (
                f"Off-Grid Islanding skipped for safety — live house load is {before.home_power_kw:.2f} kW "
                f"(above {OFF_GRID_SAFE_LOAD_MAX_KW:.1f} kW safe relay-open limit)."
            )
            return "next"
        if before.battery_soc_pct < OFF_GRID_SAFE_MIN_SOC_PCT:
            step["status"] = "skipped"
            step["evidence"] = (
                f"Off-Grid Islanding skipped for safety — battery SoC is {before.battery_soc_pct:.0f}% "
                f"(below {OFF_GRID_SAFE_MIN_SOC_PCT:.0f}% floor)."
            )
            return "next"

        out = await adapter.async_execute_intent(
            hass,
            cfg,
            InverterIntent(
                intent=InverterIntentType.ISLAND_OFF_GRID,
                reason="Commissioning Off-Grid Islanding test",
            ),
        )
        if not out.applied:
            await _async_restore_hardware_baseline(coordinator, "inverter", sess)
            step["status"] = "failed"
            step["evidence"] = f"Off-Grid command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Confirm your VE.Bus / Inverter Mode control entity is writable."
            return "halted"

        has_switch_readback = bool(
            cfg.get(CONF_GRID_SWITCH_POSITION) or cfg.get(CONF_GX_VEBUS_MODE_ENTITY)
        )
        elapsed = 0.0
        after = before
        island_settle = min(15.0, settle_sec)
        auto_ok = False
        while elapsed < island_settle:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_inverter_telemetry(coordinator)
            if (not after.grid_connected) and abs(after.grid_power_kw) <= 0.06:
                auto_ok = True
                break

        step["metrics"] = {
            "before_grid_kw": round(before.grid_power_kw, 2),
            "after_grid_kw": round(after.grid_power_kw, 2),
            "grid_connected": after.grid_connected,
        }
        if auto_ok:
            await _async_restore_hardware_baseline(coordinator, "inverter", sess)
            step["status"] = "passed"
            step["evidence"] = (
                f"Off-Grid Islanding passed — switch readback confirmed Inverter Only and grid flow dropped "
                f"from {before.grid_power_kw:+.2f} kW to {after.grid_power_kw:+.2f} kW, then restored On-Grid."
            )
            return "next"

        if not has_switch_readback:
            step["status"] = "awaiting_confirm"
            step["confirm_prompt"] = (
                f"GridIQ sent Inverter Only (Off-Grid). Live grid reads {after.grid_power_kw:+.2f} kW — "
                "check your inverter display or VRM/app: did it switch off-grid?"
            )
            return "awaiting_confirm"

        await _async_restore_hardware_baseline(coordinator, "inverter", sess)
        step["status"] = "failed"
        step["evidence"] = (
            f"Off-Grid Islanding failed — switch still reported grid_connected={after.grid_connected} "
            f"with grid power {after.grid_power_kw:+.2f} kW."
        )
        step["diagnosis"] = "Verify VE.Bus mode register / GX switch entity permissions and confirm no external override."
        return "halted"

    step["status"] = "skipped"
    step["evidence"] = f"Unknown step '{sid}' skipped."
    return "next"


async def _async_run_ev_step(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    step: dict[str, Any],
    *,
    poll_interval_s: float = 1.0,
    settle_sec: float = 20.0,
) -> str:
    """Execute one EV Charger commissioning step. Returns 'next' | 'awaiting_confirm' | 'halted'."""
    adapter = get_active_charger_adapter(coordinator)
    hass = coordinator.hass
    cfg = coordinator.config
    caps = adapter.capabilities
    sid = step["id"]
    step["status"] = "running"
    step["diagnosis"] = ""
    step["confirm_prompt"] = ""

    if sid == "ev_telemetry":
        tel = read_charger_telemetry(coordinator)
        sess["pre_ev_charging"] = bool(tel.charging)
        sess["pre_ev_amps"] = int(tel.current_limit_a or caps.min_amps)
        step["metrics"] = {
            "raw_status": tel.raw_status,
            "connected": tel.connected,
            "charging": tel.charging,
            "power_kw": round(tel.power_kw, 2),
        }
        if not tel.connected:
            step["status"] = "failed"
            step["evidence"] = (
                f"No vehicle plugged in (charger status: '{tel.raw_status or 'Disconnected'}', {tel.power_kw:.2f} kW)."
            )
            step["diagnosis"] = "Plug a vehicle into your EV charger before running active start/stop commissioning tests."
            return "halted"
        step["status"] = "passed"
        step["evidence"] = (
            f"Charger telemetry live & vehicle connected — status '{tel.raw_status or 'Connected'}', "
            f"power {tel.power_kw:.2f} kW."
        )
        return "next"

    if sid == "ev_start":
        before = read_charger_telemetry(coordinator)
        test_amps = max(6, caps.min_amps)
        out = await adapter.async_execute_intent(
            hass,
            cfg,
            ChargerIntent(
                intent=ChargerIntentType.START,
                target_amps=test_amps,
                reason=f"Commissioning EV Start pulse ({test_amps}A)",
            ),
        )
        if not out.applied:
            step["status"] = "failed"
            step["evidence"] = f"EV Start command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Check your EV charger control entity (Mode Select or Start/Stop Switch) under Configure → EV."
            return "halted"

        elapsed = 0.0
        after = before
        while elapsed < settle_sec:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_charger_telemetry(coordinator)
            if after.charging or after.power_kw >= 0.80:
                break

        step["metrics"] = {
            "before_kw": round(before.power_kw, 2),
            "after_kw": round(after.power_kw, 2),
            "charging": after.charging,
        }
        if after.charging or after.power_kw >= 0.80:
            step["status"] = "passed"
            step["evidence"] = (
                f"Start Charge passed — commanded START ({test_amps}A); charger reported "
                f"'{after.raw_status or 'Charging'}' at {after.power_kw:.2f} kW."
            )
            return "next"

        step["status"] = "awaiting_confirm"
        step["confirm_prompt"] = (
            f"GridIQ sent Start Charge to {adapter.display_name}, but live power is still {after.power_kw:.2f} kW "
            "(some cloud chargers take 30–60s to refresh). Did your charger/car begin charging?"
        )
        return "awaiting_confirm"

    if sid == "ev_modulate":
        before = read_charger_telemetry(coordinator)
        step_amps = min(caps.max_amps, max(8, caps.min_amps + 2))
        out = await async_execute_charger_intent(
            coordinator,
            ChargerIntent(
                intent=ChargerIntentType.SET_CURRENT,
                target_amps=step_amps,
                reason=f"Commissioning EV Current step ({step_amps}A)",
            ),
        )
        if not out.applied:
            await _async_restore_hardware_baseline(coordinator, "ev_charger", sess)
            step["status"] = "failed"
            step["evidence"] = f"Current Modulation failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Check your EV Current Limit entity under Configure → EV Charging."
            return "halted"

        elapsed = 0.0
        after = before
        mod_settle = min(15.0, settle_sec)
        while elapsed < mod_settle:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_charger_telemetry(coordinator)
            if (
                after.current_limit_a is not None
                and abs(after.current_limit_a - step_amps) <= 0.5
            ) or (after.power_kw - before.power_kw >= 0.30):
                break

        step["metrics"] = {
            "target_amps": step_amps,
            "readback_amps": after.current_limit_a,
            "after_kw": round(after.power_kw, 2),
        }
        step["status"] = "passed"
        step["evidence"] = (
            f"Current Modulation passed — stepped current limit to {step_amps}A "
            f"(readback: {after.current_limit_a if after.current_limit_a is not None else step_amps}A, {after.power_kw:.2f} kW)."
        )
        return "next"

    if sid == "ev_stop":
        before = read_charger_telemetry(coordinator)
        out = await adapter.async_execute_intent(
            hass,
            cfg,
            ChargerIntent(
                intent=ChargerIntentType.STOP,
                reason="Commissioning EV Stop / Pause test",
            ),
        )
        if not out.applied:
            step["status"] = "failed"
            step["evidence"] = f"EV Stop command failed ({out.reason_code}: {out.decision_summary})."
            step["diagnosis"] = "Verify charger stop/pause control entity is writable."
            return "halted"

        elapsed = 0.0
        after = before
        stop_settle = min(15.0, settle_sec)
        while elapsed < stop_settle:
            if poll_interval_s > 0:
                await asyncio.sleep(poll_interval_s)
            elapsed += max(poll_interval_s, 1.0)
            after = read_charger_telemetry(coordinator)
            if (not after.charging) and after.power_kw <= 0.25:
                break

        step["metrics"] = {
            "before_kw": round(before.power_kw, 2),
            "after_kw": round(after.power_kw, 2),
            "charging": after.charging,
        }
        if (not after.charging) and after.power_kw <= 0.25:
            step["status"] = "passed"
            step["evidence"] = (
                f"Stop / Pause passed — charger dropped from {before.power_kw:.2f} kW "
                f"to {after.power_kw:.2f} kW ('{after.raw_status or 'Paused'}')."
            )
            return "next"

        step["status"] = "awaiting_confirm"
        step["confirm_prompt"] = (
            f"GridIQ sent Stop / Pause, but telemetry still shows {after.power_kw:.2f} kW. "
            "Did your charger/car pause charging?"
        )
        return "awaiting_confirm"

    step["status"] = "skipped"
    step["evidence"] = f"Unknown EV step '{sid}' skipped."
    return "next"


def _find_ebusd_hwc_sfmode_entity(hass: Any) -> str | None:
    """Locate an optional eBUSd HwcSFMode readback entity in Home Assistant states."""
    if not hasattr(hass.states, "async_all"):
        return None
    for st in hass.states.async_all():
        eid = str(getattr(st, "entity_id", "") or "").lower()
        if "ebusd" in eid and "hwcsfmode" in eid.replace("_", ""):
            return str(st.entity_id)
    return None


async def _async_run_heat_pump_step(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    step: dict[str, Any],
    *,
    poll_interval_s: float = 1.0,
    settle_sec: float = 15.0,
) -> str:
    """Execute one non-short-cycling Heat Pump / Diverter control-plane commissioning step."""
    from ..adapters.heatpumps.base_heatpump import resolve_effective_diverter_power_entity
    from ..adapters.registry import resolve_heatpump_adapter
    from .dhw_engine import _detect_ebusd_controller_circuit

    sid = step["id"]
    adapter = resolve_heatpump_adapter(coordinator.config)
    caps = adapter.effective_capabilities(coordinator.config)
    tel = adapter.read_telemetry(coordinator.hass, coordinator.config)

    if sid == "hp_telemetry":
        circuit = (
            _detect_ebusd_controller_circuit(coordinator.hass)
            if adapter.adapter_id == "vaillant_ebusd"
            else None
        )
        base_hp = adapter.read_baseline(coordinator.hass, coordinator.config)
        sess["pre_hp_baseline"] = dict(base_hp)
        sess["hp_circuit"] = circuit

        has_any_temp = any(
            v is not None
            for v in (tel.outdoor_temp_c, tel.indoor_temp_c, tel.dhw_temp_c, tel.flow_temp_c)
        )
        if not has_any_temp:
            step["status"] = "failed"
            step["evidence"] = "No live heat pump temperatures (outdoor, indoor, flow, or cylinder) reported."
            step["diagnosis"] = (
                "Verify your heat pump sensors in GridIQ → Configure → Heat Pump & Thermal Modeling "
                "and confirm your heat pump integration is online."
            )
            return "halt"

        if adapter.adapter_id == "vaillant_ebusd" and not coordinator.hass.services.has_service("mqtt", "publish"):
            step["status"] = "failed"
            step["evidence"] = "Home Assistant mqtt.publish service is unavailable for Vaillant eBUSd writes."
            step["diagnosis"] = "Confirm the MQTT integration is loaded and connected to your eBUSd broker."
            return "halt"

        parts = []
        if circuit:
            parts.append(f"Circuit {circuit}")
        if tel.outdoor_temp_c is not None:
            parts.append(f"OAT {tel.outdoor_temp_c:.1f}°C")
        if tel.indoor_temp_c is not None:
            parts.append(f"Indoor {tel.indoor_temp_c:.1f}°C")
        if tel.dhw_temp_c is not None:
            parts.append(f"DHW {tel.dhw_temp_c:.1f}°C")
        if tel.flow_temp_c is not None:
            parts.append(f"Flow {tel.flow_temp_c:.1f}°C")
        step["status"] = "passed"
        step["evidence"] = f"{adapter.display_name} online ({' · '.join(parts)})."
        step["metrics"] = {"circuit": circuit, "baseline": dict(base_hp)}
        return "next"

    if sid == "hp_setpoint_handshake":
        base_hp = dict(sess.get("pre_hp_baseline") or adapter.read_baseline(coordinator.hass, coordinator.config))
        sess["pre_hp_baseline"] = base_hp
        orig_room = base_hp.get("original_target_temp")
        orig_flow = base_hp.get("original_flow_setpoint")

        if caps.supports_room_temp_control and orig_room is not None:
            mode_kind = "room"
            orig_val = float(orig_room)
            nudge_val = round(orig_val + 0.5, 1) if orig_val <= 24.5 else round(orig_val - 0.5, 1)
            intent = HeatPumpIntent(
                intent=HeatPumpIntentType.SET_ROOM_TEMP,
                target_temp_c=nudge_val,
                reason=f"Commissioning handshake (+0.5°C nudge to {nudge_val:.1f}°C)",
            )
            field_k = "original_target_temp"
        elif caps.supports_flow_temp_control and orig_flow is not None:
            mode_kind = "flow"
            orig_val = float(orig_flow)
            nudge_val = round(orig_val + 1.0, 1) if orig_val <= 50.0 else round(orig_val - 1.0, 1)
            intent = HeatPumpIntent(
                intent=HeatPumpIntentType.SET_FLOW_TEMP,
                target_temp_c=nudge_val,
                reason=f"Commissioning handshake (+1.0°C flow nudge to {nudge_val:.1f}°C)",
            )
            field_k = "original_flow_setpoint"
        else:
            step["status"] = "failed"
            step["evidence"] = "Original room or flow setpoint readback is unavailable — refusing to write blindly."
            step["diagnosis"] = (
                "Map a readable room/flow setpoint entity so GridIQ can verify writes and safely restore your baseline."
            )
            return "halt"

        outcome = await adapter.async_execute_intent(coordinator.hass, coordinator.config, intent)
        if not outcome.applied:
            step["status"] = "failed"
            step["evidence"] = outcome.decision_summary
            step["diagnosis"] = (
                "Check eBUSd write permissions (ensure eBUSd is not running with --readonly) "
                "or confirm the mapped climate/number entity accepts service calls."
            )
            return "halt"
        sess["_hp_setpoint_touched"] = True

        echo_ok = False
        deadline = time.monotonic() + min(15.0, float(settle_sec))
        while True:
            cur_base = adapter.read_baseline(coordinator.hass, coordinator.config)
            cur_v = cur_base.get(field_k)
            if cur_v is not None and abs(float(cur_v) - nudge_val) <= 0.2:
                echo_ok = True
                break
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(poll_interval_s)

        if echo_ok:
            await _async_restore_hardware_baseline(coordinator, "heat_pump", sess)
            step["status"] = "passed"
            step["evidence"] = (
                f"Confirmed {mode_kind} target write {orig_val:.1f}°C → {nudge_val:.1f}°C "
                f"and restored baseline ({orig_val:.1f}°C) cleanly."
            )
            return "next"

        step["status"] = "awaiting_confirm"
        step["confirm_prompt"] = (
            f"Sent {mode_kind} target nudge {orig_val:.1f}°C → {nudge_val:.1f}°C, "
            "but readback has not echoed yet. Did your heat pump controller show the change? "
            "Click Yes, Confirmed to immediately restore your saved baseline."
        )
        return "awaiting_confirm"

    if sid == "hp_dhw_boost_cancel":
        sf_eid = (
            _find_ebusd_hwc_sfmode_entity(coordinator.hass)
            if adapter.adapter_id == "vaillant_ebusd"
            else (
                str(coordinator.config.get(CONF_HP_DHW_BOOST_ENTITY) or "").strip()
                or str(coordinator.config.get(CONF_HP_WATER_HEATER_ENTITY) or "").strip()
                or None
            )
        )
        outcome_on = await adapter.async_execute_intent(
            coordinator.hass,
            coordinator.config,
            HeatPumpIntent(
                intent=HeatPumpIntentType.BOOST_DHW,
                reason="Commissioning 1x DHW boost start check",
            ),
        )
        if not outcome_on.applied:
            step["status"] = "failed"
            step["evidence"] = outcome_on.decision_summary
            step["diagnosis"] = (
                "Verify eBUSd exposes HwcSFMode/set on your controller circuit "
                "or map a DHW boost entity in Heat Pump settings."
            )
            return "halt"
        sess["_hp_dhw_touched"] = True

        echo_on = False
        if sf_eid:
            deadline = time.monotonic() + min(12.0, float(settle_sec))
            while True:
                st_obj = coordinator.hass.states.get(sf_eid)
                raw = str(st_obj.state if st_obj else "").strip().lower()
                if any(tok in raw for tok in ("load", "boost", "on", "performance", "high_demand", "manual")):
                    echo_on = True
                    break
                if time.monotonic() >= deadline:
                    break
                await asyncio.sleep(poll_interval_s)

        if echo_on:
            outcome_off = await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.CANCEL_DHW_BOOST,
                    reason="Commissioning 1x DHW boost cancel check",
                ),
            )
            sess["_hp_dhw_touched"] = False
            if not outcome_off.applied:
                step["status"] = "failed"
                step["evidence"] = f"DHW boost started, but cancel failed: {outcome_off.decision_summary}"
                step["diagnosis"] = "Confirm HwcSFMode/set accepts 'auto' or check your DHW boost entity."
                return "halt"
            circ_txt = f" ({sess.get('hp_circuit')})" if sess.get("hp_circuit") else ""
            step["status"] = "passed"
            step["evidence"] = f"Confirmed 1× DHW boost start & clean cancel{circ_txt} via {sf_eid}."
            return "next"

        step["status"] = "awaiting_confirm"
        step["confirm_prompt"] = (
            f"{outcome_on.decision_summary} No live DHW boost readback sensor confirmed it yet — "
            "check your heat pump display/app for 1× Hot Water Charge, then click Yes, Confirmed to cancel cleanly."
        )
        return "awaiting_confirm"

    if sid == "hp_diverter_boost_cancel":
        div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
        div_target = str(
            coordinator.controls.get("diverter_boost_target")
            or coordinator.config.get(CONF_DIVERTER_BOOST_TARGET)
            or DEFAULT_DIVERTER_BOOST_TARGET
        )
        pwr_eid = resolve_effective_diverter_power_entity(coordinator.config)
        st_eid = str(coordinator.config.get(CONF_DIVERTER_STATUS_ENTITY) or "").strip() or div_eid
        pre_kw = max(0.0, coordinator.get_power_kw(pwr_eid, 0.0)) if pwr_eid else 0.0

        outcome_on = await adapter.async_execute_intent(
            coordinator.hass,
            coordinator.config,
            HeatPumpIntent(
                intent=HeatPumpIntentType.BOOST_DIVERTER,
                diverter_target=div_target,
                duration_mins=1,
                reason=f"Commissioning 1-min immersion boost check ({div_target})",
            ),
        )
        if not outcome_on.applied:
            step["status"] = "failed"
            step["evidence"] = outcome_on.decision_summary
            step["diagnosis"] = "Confirm your Eddi / immersion entity is online and accepts boost commands."
            return "halt"
        sess["_hp_diverter_touched"] = True

        echo_div = False
        cur_kw = pre_kw
        deadline = time.monotonic() + min(12.0, float(settle_sec))
        while True:
            if pwr_eid:
                cur_kw = max(0.0, coordinator.get_power_kw(pwr_eid, 0.0))
                if (cur_kw - pre_kw) >= 0.25 or cur_kw >= 0.5:
                    echo_div = True
                    break
            if st_eid:
                st_obj = coordinator.hass.states.get(st_eid)
                raw = str(st_obj.state if st_obj else "").strip().lower()
                if any(tok in raw for tok in ("boost", "heating", "on", "manual")):
                    echo_div = True
                    break
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(poll_interval_s)

        if echo_div:
            outcome_off = await adapter.async_execute_intent(
                coordinator.hass,
                coordinator.config,
                HeatPumpIntent(
                    intent=HeatPumpIntentType.CANCEL_DIVERTER,
                    diverter_target=div_target,
                    duration_mins=0,
                    reason=f"Commissioning immersion cancel ({div_target}, 0 min)",
                ),
            )
            sess["_hp_diverter_touched"] = False
            pwr_txt = f" ({pre_kw:.2f} → {cur_kw:.2f} kW)" if pwr_eid else ""
            step["status"] = "passed"
            step["evidence"] = (
                f"Confirmed immersion boost ({div_target}){pwr_txt} and cancelled cleanly "
                f"({outcome_off.reason_code})."
            )
            return "next"

        step["status"] = "awaiting_confirm"
        step["confirm_prompt"] = (
            f"Sent 1-min immersion boost ({div_target}) via {div_eid}, awaiting live echo. "
            "Did your Eddi / immersion activate? Click Yes, Confirmed to cancel immediately."
        )
        return "awaiting_confirm"

    step["status"] = "skipped"
    step["evidence"] = f"Unknown heat pump step '{sid}' skipped."
    return "next"


async def _async_advance_session(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    *,
    poll_interval_s: float = 1.0,
    settle_sec: float = DEFAULT_SETTLE_SEC,
) -> dict[str, Any]:
    """Run steps sequentially until completion, opt-in pause, human confirm pause, or fail-fast halt."""
    steps: list[dict[str, Any]] = sess["steps"]
    domain = str(sess["domain"])

    while sess["current_index"] < len(steps):
        idx = int(sess["current_index"])
        step = steps[idx]

        if step.get("opt_in") and not step.get("_opt_in_approved"):
            sess["state"] = "awaiting_opt_in"
            tel = read_inverter_telemetry(coordinator)
            step["status"] = "awaiting_opt_in"
            step["confirm_prompt"] = (
                f"Run optional Off-Grid Islanding test? Live house load is {tel.home_power_kw:.2f} kW "
                f"(SoC {tel.battery_soc_pct:.0f}%). Switching AC-in off briefly may cause a slight light blink."
            )
            sess["message"] = "Awaiting opt-in confirmation for Off-Grid Islanding test."
            _arm_step_watchdog(coordinator, sess)
            payload = get_commissioning_state(coordinator)
            coordinator.data["commissioning"] = payload
            coordinator.async_set_updated_data(coordinator.data)
            return payload

        sess["state"] = "running"
        step["status"] = "running"
        sess["message"] = f"Running step {idx + 1}/{len(steps)}: {step['title']}…"
        _publish_live_progress(coordinator)
        _arm_step_watchdog(coordinator, sess)
        if domain == "inverter":
            res = await _async_run_inverter_step(
                coordinator, sess, step, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        elif domain == "heat_pump":
            res = await _async_run_heat_pump_step(
                coordinator, sess, step, poll_interval_s=poll_interval_s, settle_sec=min(15.0, settle_sec)
            )
        else:
            res = await _async_run_ev_step(
                coordinator, sess, step, poll_interval_s=poll_interval_s, settle_sec=min(20.0, settle_sec)
            )

        if res == "next":
            sess["current_index"] = idx + 1
            _publish_live_progress(coordinator)
            continue

        if res == "awaiting_confirm":
            sess["state"] = "awaiting_confirm"
            sess["message"] = step.get("confirm_prompt") or "Please confirm hardware state."
            _arm_step_watchdog(coordinator, sess)
            payload = get_commissioning_state(coordinator)
            coordinator.data["commissioning"] = payload
            coordinator.async_set_updated_data(coordinator.data)
            return payload

        _cancel_watchdog(sess)
        sess["state"] = "halted_on_fail"
        sess["message"] = step.get("evidence") or f"Step '{step['title']}' failed."
        payload = get_commissioning_state(coordinator)
        coordinator.data["commissioning"] = payload
        coordinator.async_set_updated_data(coordinator.data)
        return payload

    return await _async_finalize_session(
        coordinator,
        sess,
        final_state="completed",
        message="Hardware commissioning test finished — baseline restored cleanly.",
    )


def _spawn_background_advance(
    coordinator: GridIQCoordinator,
    sess: dict[str, Any],
    *,
    poll_interval_s: float,
    settle_sec: float,
) -> dict[str, Any]:
    """Kick off _async_advance_session in the background and immediately return reset pending state."""
    _cancel_runner_task(sess)
    initial_payload = _publish_live_progress(coordinator)

    async def _bg_run() -> None:
        try:
            await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        except asyncio.CancelledError:
            return
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("GridIQ background commissioning error: %s", err)
            await _async_finalize_session(
                coordinator,
                sess,
                final_state="aborted",
                message=f"Commissioning aborted unexpectedly ({err}) — baseline restored.",
            )

    sess["_runner_task"] = asyncio.create_task(_bg_run())
    return initial_payload


async def async_start_commissioning(
    coordinator: GridIQCoordinator,
    *,
    domain: str = "inverter",
    shadow_unlock_confirmed: bool = False,
    poll_interval_s: float = 1.0,
    settle_sec: float = DEFAULT_SETTLE_SEC,
    background: bool = False,
) -> dict[str, Any]:
    """Start a guided 2-minute Inverter or EV Charger hardware self-test."""
    raw_dom = str(domain).strip().lower()
    if raw_dom in ("ev", "ev_charger", "charger"):
        dom = "ev_charger"
    elif raw_dom in ("hp", "heat_pump", "heatpump", "thermal"):
        dom = "heat_pump"
    else:
        dom = "inverter"
    sh = get_shadow_mode_status(coordinator)
    if dom == "inverter" and sh["active"] and not shadow_unlock_confirmed:
        return {
            "ok": False,
            "requires_shadow_unlock": True,
            "message": (
                "Shadow Mode is active — confirm temporary single-test write unlock (up to 2 minutes, "
                "immediately restored and returned to Shadow Mode when finished)."
            ),
            "commissioning": get_commissioning_state(coordinator),
        }
    if dom == "heat_pump" and not bool(coordinator.controls.get("mpc_master_switch", False)) and not shadow_unlock_confirmed:
        from ..adapters.registry import resolve_heatpump_adapter

        hp_caps = resolve_heatpump_adapter(coordinator.config).effective_capabilities(coordinator.config)
        if not hp_caps.is_advisory_only:
            return {
                "ok": False,
                "requires_shadow_unlock": True,
                "message": (
                    "Heat Pump is in Shadow / Read-Only mode — confirm temporary single-test write unlock "
                    "(checks setpoint, 1× DHW start/cancel, and optional immersion, then restores immediately)."
                ),
                "commissioning": get_commissioning_state(coordinator),
            }

    prev_sess = getattr(coordinator, "_commissioning_session", None)
    if isinstance(prev_sess, dict):
        _cancel_watchdog(prev_sess)
        _cancel_runner_task(prev_sess)

    pre_base = None
    if dom == "inverter":
        base_dict, _ = capture_inverter_baseline(coordinator)
        pre_base = dict(base_dict)

    if dom == "inverter":
        steps = build_inverter_test_plan(coordinator)
    elif dom == "heat_pump":
        steps = build_heat_pump_test_plan(coordinator)
    else:
        steps = build_ev_charger_test_plan(coordinator)

    sess: dict[str, Any] = {
        "domain": dom,
        "state": "running",
        "current_index": 0,
        "control_scope": str(coordinator.controls.get("control_scope", DEFAULT_CONTROL_SCOPE)),
        "was_shadow_mode": bool(sh["active"]),
        "pre_baseline": pre_base,
        "steps": steps,
        "message": f"Running {dom} commissioning checks…",
    }
    cm_adapter = "thermal" if dom == "heat_pump" else ("ev" if dom == "ev_charger" else "inverter")
    coordinator._commissioning_session = sess
    coordinator._commissioning_active = True
    if hasattr(coordinator, "conflict_monitor") and coordinator.conflict_monitor is not None:
        coordinator.conflict_monitor.clear_adapter_expectations(cm_adapter)

    if background:
        state = _spawn_background_advance(
            coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
        )
        return {"ok": True, "commissioning": state}
    state = await _async_advance_session(
        coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
    )
    return {"ok": True, "commissioning": state}


async def async_commissioning_action(
    coordinator: GridIQCoordinator,
    *,
    action: str,
    poll_interval_s: float = 1.0,
    settle_sec: float = DEFAULT_SETTLE_SEC,
    background: bool = False,
) -> dict[str, Any]:
    """Handle user decisions during a paused/halted commissioning test or Go Live in Charge-Only bridge."""
    act = str(action or "").strip().lower()

    if act == "go_live_charge_only":
        coordinator.controls["control_scope"] = CONTROL_SCOPE_CHARGE_ONLY
        coordinator.storage.set_persisted_control("control_scope", CONTROL_SCOPE_CHARGE_ONLY)
        coordinator.controls["shadow_mode"] = False
        coordinator.storage.set_persisted_control("shadow_mode", False)
        coordinator.storage.data["shadow_mode_bypass_min_days"] = True
        await coordinator.storage.async_save()
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
        await coordinator.async_run_dispatcher()
        return {
            "ok": True,
            "control_scope": CONTROL_SCOPE_CHARGE_ONLY,
            "commissioning": get_commissioning_state(coordinator),
        }

    sess = getattr(coordinator, "_commissioning_session", None)
    if not isinstance(sess, dict):
        return {
            "ok": False,
            "message": "No active hardware commissioning session.",
            "commissioning": get_commissioning_state(coordinator),
        }

    steps: list[dict[str, Any]] = sess.get("steps") or []
    idx = int(sess.get("current_index", 0))
    step = steps[idx] if 0 <= idx < len(steps) else None
    domain = str(sess.get("domain") or "inverter")

    if act == "stop_and_restore":
        state = await _async_finalize_session(
            coordinator,
            sess,
            final_state="aborted",
            message="Test stopped — original hardware baseline restored cleanly.",
        )
        return {"ok": True, "commissioning": state}

    if step is None:
        state = await _async_finalize_session(
            coordinator,
            sess,
            final_state="completed",
            message="Hardware commissioning test finished.",
        )
        return {"ok": True, "commissioning": state}

    if act == "run_opt_in":
        step["_opt_in_approved"] = True
        sess["state"] = "running"
        state = (
            _spawn_background_advance(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
            if background
            else await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        )
        return {"ok": True, "commissioning": state}

    if act == "skip_step":
        await _async_restore_hardware_baseline(coordinator, domain, sess)
        step["status"] = "skipped"
        step["evidence"] = f"{step['title']} skipped by user."
        sess["current_index"] = idx + 1
        sess["state"] = "running"
        state = (
            _spawn_background_advance(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
            if background
            else await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        )
        return {"ok": True, "commissioning": state}

    if act == "confirm_pass":
        await _async_restore_hardware_baseline(coordinator, domain, sess)
        step["status"] = "confirmed"
        step["evidence"] = f"{step['title']} passed (User Confirmed) — baseline restored cleanly."
        sess["current_index"] = idx + 1
        sess["state"] = "running"
        state = (
            _spawn_background_advance(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
            if background
            else await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        )
        return {"ok": True, "commissioning": state}

    if act == "confirm_fail":
        await _async_restore_hardware_baseline(coordinator, domain, sess)
        step["status"] = "failed"
        step["evidence"] = f"{step['title']} failed — user reported hardware did not respond."
        step["diagnosis"] = "Verify integration write permissions and check entity mapping under Configure."
        sess["state"] = "halted_on_fail"
        sess["message"] = step["evidence"]
        _cancel_watchdog(sess)
        payload = get_commissioning_state(coordinator)
        coordinator.data["commissioning"] = payload
        coordinator.async_set_updated_data(coordinator.data)
        return {"ok": True, "commissioning": payload}

    if act == "retry_step":
        step["status"] = "pending"
        step["evidence"] = ""
        step["diagnosis"] = ""
        sess["state"] = "running"
        state = (
            _spawn_background_advance(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
            if background
            else await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        )
        return {"ok": True, "commissioning": state}

    if act == "override_continue":
        step["status"] = "failed_overridden"
        sess["current_index"] = idx + 1
        sess["state"] = "running"
        state = (
            _spawn_background_advance(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
            if background
            else await _async_advance_session(
                coordinator, sess, poll_interval_s=poll_interval_s, settle_sec=settle_sec
            )
        )
        return {"ok": True, "commissioning": state}

    return {
        "ok": False,
        "message": f"Unknown commissioning action '{action}'.",
        "commissioning": get_commissioning_state(coordinator),
    }
