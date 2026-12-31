"""Dual EV Wallbox Orchestration: Split Wiring, Asymmetric PhaseAssist & 1P->3P Solar Cascading."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from ..adapters.base import (
    ChargerIntent,
    ChargerIntentType,
    ChargerTelemetry,
)
from ..adapters.registry import resolve_charger2_adapter
from ..const import (
    CONF_ENABLE_SECOND_EV_CHARGER,
    CONF_EV_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER2_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGER2_BACKEND,
    CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
    CONF_EV_CHARGER2_DISPLAY_CONTROL_SENSOR,
    CONF_EV_CHARGER2_MODBUS_HUB,
    CONF_EV_CHARGER2_MODBUS_SLAVE_ID,
    CONF_EV_CHARGER2_MODE_ENTITY,
    CONF_EV_CHARGER2_NAME,
    CONF_EV_CHARGER2_PHASE_LINE,
    CONF_EV_CHARGER2_PHASE_MODE,
    CONF_EV_CHARGER2_POWER,
    CONF_EV_CHARGER2_POWER_L1,
    CONF_EV_CHARGER2_POWER_L2,
    CONF_EV_CHARGER2_POWER_L3,
    CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY,
    CONF_EV_CHARGER2_STATUS_ENTITY,
    CONF_EV_CHARGER2_WIRING_POSITION,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODBUS_HUB,
    CONF_EV_MODBUS_SLAVE_ID,
    CONF_EV_MODE_ENTITY,
    CONF_EV_PHASE_LINE,
    CONF_EV_PHASE_MODE,
    CONF_EV_POWER,
    CONF_EV_POWER_L1,
    CONF_EV_POWER_L2,
    CONF_EV_POWER_L3,
    CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_STATUS_ENTITY,
    CONF_EV_WIRING_POSITION,
    DEFAULT_EV_BOOST_AMPS,
    DEFAULT_EV_DUAL_PRIORITY,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_MIN_AMPS,
    EV_WIRING_AC_IN,
    EV_WIRING_AC_OUT,
    EV_WIRING_GRID_DIRECT,
    EV_WIRING_SEPARATE_SUPPLY,
    PHASE_SINGLE,
    PHASE_THREE,
)
from .phase_assist import PHASE_ASSIST_NOMINAL_VOLTAGE_V

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_MIN_1P_SOLAR_KW = (DEFAULT_EV_MIN_AMPS * PHASE_ASSIST_NOMINAL_VOLTAGE_V) / 1000.0  # ~1.38 kW

_CHARGER2_REMAP: dict[str, str] = {
    CONF_EV_CHARGER2_BACKEND: "ev_charger_backend",
    CONF_EV_CHARGER2_WIRING_POSITION: CONF_EV_WIRING_POSITION,
    CONF_EV_CHARGER2_PHASE_MODE: CONF_EV_PHASE_MODE,
    CONF_EV_CHARGER2_POWER: CONF_EV_POWER,
    CONF_EV_CHARGER2_POWER_L1: CONF_EV_POWER_L1,
    CONF_EV_CHARGER2_POWER_L2: CONF_EV_POWER_L2,
    CONF_EV_CHARGER2_POWER_L3: CONF_EV_POWER_L3,
    CONF_EV_CHARGER2_STATUS_ENTITY: CONF_EV_STATUS_ENTITY,
    CONF_EV_CHARGER2_SESSION_ENERGY_ENTITY: CONF_EV_SESSION_ENERGY_ENTITY,
    CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY: CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY: CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_CHARGER2_MODE_ENTITY: CONF_EV_MODE_ENTITY,
    CONF_EV_CHARGER2_ACTIVATION_MODE_ENTITY: CONF_EV_ACTIVATION_MODE_ENTITY,
    CONF_EV_CHARGER2_MODBUS_HUB: CONF_EV_MODBUS_HUB,
    CONF_EV_CHARGER2_MODBUS_SLAVE_ID: CONF_EV_MODBUS_SLAVE_ID,
    CONF_EV_CHARGER2_DISPLAY_CONTROL_SENSOR: CONF_EV_DISPLAY_CONTROL_SENSOR,
}

_CHARGER1_KEYS_TO_CLEAR: tuple[str, ...] = tuple(_CHARGER2_REMAP.values())


def is_dual_ev_enabled(config: dict[str, Any] | None) -> bool:
    """Return True when a second EV wallbox (Bay 2) is configured and enabled."""
    if not isinstance(config, dict):
        return False
    if bool(config.get(CONF_ENABLE_SECOND_EV_CHARGER, False)):
        return True
    return any(
        bool(str(config.get(k) or "").strip())
        for k in (
            CONF_EV_CHARGER2_POWER,
            CONF_EV_CHARGER2_STATUS_ENTITY,
            CONF_EV_CHARGER2_CHARGE_SWITCH_ENTITY,
            CONF_EV_CHARGER2_CURRENT_LIMIT_ENTITY,
        )
    )


def get_wiring_label(wiring: str) -> str:
    """Return concise plain-English badge label for charger wiring topology."""
    w = str(wiring or EV_WIRING_AC_OUT).strip().lower()
    if w == EV_WIRING_SEPARATE_SUPPLY:
        return "Separate Supply"
    if w == EV_WIRING_GRID_DIRECT:
        return "Grid Direct"
    if w == EV_WIRING_AC_IN:
        return "AC-In (Grid Side)"
    return "AC-Out (Inverter)"


def get_bay_phase_info(
    config: dict[str, Any], bay_num: int
) -> tuple[int, str, str]:
    """Return (phases_count, phase_label, wiring_position) for Bay 1 or Bay 2."""
    if bay_num == 2:
        pm = str(config.get(CONF_EV_CHARGER2_PHASE_MODE) or PHASE_SINGLE)
        phases = 1 if pm == PHASE_SINGLE else 3
        line = str(config.get(CONF_EV_CHARGER2_PHASE_LINE) or "L1").upper()
        if line not in ("L1", "L2", "L3"):
            line = "L1"
        wiring = str(config.get(CONF_EV_CHARGER2_WIRING_POSITION) or EV_WIRING_AC_OUT)
        return phases, ("3P" if phases == 3 else f"1P {line}"), wiring

    pm = str(config.get(CONF_EV_PHASE_MODE) or PHASE_THREE)
    phases = 1 if pm == PHASE_SINGLE else 3
    line = str(config.get(CONF_EV_PHASE_LINE) or "L1").upper()
    if line not in ("L1", "L2", "L3"):
        line = "L1"
    wiring = str(config.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
    return phases, ("3P" if phases == 3 else f"1P {line}"), wiring


def build_charger2_config_view(config: dict[str, Any]) -> dict[str, Any]:
    """Build a remapped config dict presenting Bay 2 keys as standard ChargerAdapter keys."""
    view = dict(config)
    for k in _CHARGER1_KEYS_TO_CLEAR:
        view.pop(k, None)
    for src_k, dst_k in _CHARGER2_REMAP.items():
        if src_k in config and config.get(src_k) not in (None, ""):
            view[dst_k] = config[src_k]
    if not view.get(CONF_EV_PHASE_MODE):
        view[CONF_EV_PHASE_MODE] = PHASE_SINGLE
    if not view.get(CONF_EV_WIRING_POSITION):
        view[CONF_EV_WIRING_POSITION] = EV_WIRING_AC_OUT
    return view


def read_charger2_telemetry(coordinator: GridIQCoordinator) -> ChargerTelemetry:
    """Read normalized telemetry for Wallbox 02 using its configured charger adapter."""
    cfg_view = build_charger2_config_view(coordinator.config)
    adapter = resolve_charger2_adapter(coordinator.config)
    return adapter.read_telemetry(coordinator.hass, cfg_view)


def compute_dual_phase_assist_split(
    *,
    non_ev_grid_phases_kw: dict[str, float],
    non_ev_ac_out_phases_kw: dict[str, float],
    fuse_soft_kw: float | None,
    passthrough_soft_kw: float | None,
    bay1_want_amps: int,
    bay1_phases: int,
    bay1_phase_line: str,
    bay1_wiring: str,
    bay2_want_amps: int,
    bay2_phases: int,
    bay2_phase_line: str,
    bay2_wiring: str,
    priority_mode: str = DEFAULT_EV_DUAL_PRIORITY,
    bay1_deadline_urgent: bool = False,
    bay2_deadline_urgent: bool = False,
    min_amps: int = DEFAULT_EV_MIN_AMPS,
    bay1_separate_fuse_amps: int | None = None,
    bay2_separate_fuse_amps: int | None = None,
) -> dict[str, Any]:
    """Split per-phase Main Fuse & AC-Out pass-through headroom across two EV wallboxes."""
    kw_per_amp = PHASE_ASSIST_NOMINAL_VOLTAGE_V / 1000.0

    def _bay_lines(phases: int, line: str) -> tuple[str, ...]:
        if phases == 3:
            return ("L1", "L2", "L3")
        ln = line.upper() if line.upper() in ("L1", "L2", "L3") else "L1"
        return (ln,)

    b1_lines = _bay_lines(bay1_phases, bay1_phase_line)
    b2_lines = _bay_lines(bay2_phases, bay2_phase_line)

    def _individual_cap_amps(
        lines: tuple[str, ...], wiring: str, sep_fuse_a: int | None
    ) -> int:
        if wiring == EV_WIRING_SEPARATE_SUPPLY:
            if sep_fuse_a is not None and int(sep_fuse_a) > 0:
                return max(0, min(DEFAULT_EV_MAX_AMPS, int(sep_fuse_a)))
            return DEFAULT_EV_MAX_AMPS
        cap_kw: float | None = None
        for ph in lines:
            if fuse_soft_kw is not None:
                h_fuse = max(0.0, fuse_soft_kw - max(0.0, float(non_ev_grid_phases_kw.get(ph, 0.0))))
                cap_kw = h_fuse if cap_kw is None else min(cap_kw, h_fuse)
            if passthrough_soft_kw is not None and wiring == EV_WIRING_AC_OUT:
                h_pt = max(0.0, passthrough_soft_kw - max(0.0, float(non_ev_ac_out_phases_kw.get(ph, 0.0))))
                cap_kw = h_pt if cap_kw is None else min(cap_kw, h_pt)
        if cap_kw is None:
            return DEFAULT_EV_MAX_AMPS
        return max(0, int((cap_kw / kw_per_amp) + 1e-6))

    cap1 = _individual_cap_amps(b1_lines, bay1_wiring, bay1_separate_fuse_amps)
    cap2 = _individual_cap_amps(b2_lines, bay2_wiring, bay2_separate_fuse_amps)

    a1 = min(max(0, int(bay1_want_amps)), cap1)
    a2 = min(max(0, int(bay2_want_amps)), cap2)
    if 0 < a1 < min_amps:
        a1 = 0
    if 0 < a2 < min_amps:
        a2 = 0

    independent_supplies = bool(
        bay1_wiring == EV_WIRING_SEPARATE_SUPPLY or bay2_wiring == EV_WIRING_SEPARATE_SUPPLY
    )
    shared_phases = () if independent_supplies else tuple(ph for ph in b1_lines if ph in b2_lines)
    throttled = (a1 < bay1_want_amps) or (a2 < bay2_want_amps)
    limiting_phase: str | None = None

    if a1 > 0 and a2 > 0 and shared_phases:
        shared_cap_a: int | None = None
        for ph in shared_phases:
            ph_cap_kw: float | None = None
            if fuse_soft_kw is not None:
                ph_cap_kw = max(0.0, fuse_soft_kw - max(0.0, float(non_ev_grid_phases_kw.get(ph, 0.0))))
            if (
                passthrough_soft_kw is not None
                and bay1_wiring == EV_WIRING_AC_OUT
                and bay2_wiring == EV_WIRING_AC_OUT
            ):
                pt_kw = max(0.0, passthrough_soft_kw - max(0.0, float(non_ev_ac_out_phases_kw.get(ph, 0.0))))
                ph_cap_kw = pt_kw if ph_cap_kw is None else min(ph_cap_kw, pt_kw)
            if ph_cap_kw is not None:
                ph_a = max(0, int((ph_cap_kw / kw_per_amp) + 1e-6))
                if shared_cap_a is None or ph_a < shared_cap_a:
                    shared_cap_a = ph_a
                    limiting_phase = ph

        if shared_cap_a is not None and (a1 + a2) > shared_cap_a:
            throttled = True
            if priority_mode == "Wallbox 01 First":
                order = 1
            elif priority_mode == "Wallbox 02 First":
                order = 2
            elif priority_mode == "Balanced Split":
                order = 0
            else:
                order = 2 if (bay2_deadline_urgent and not bay1_deadline_urgent) else 1

            if shared_cap_a < min_amps:
                a1, a2 = 0, 0
            elif shared_cap_a < (2 * min_amps):
                if order == 2:
                    a2 = min(a2, shared_cap_a)
                    a1 = 0
                else:
                    a1 = min(a1, shared_cap_a)
                    a2 = 0
            else:
                if order == 0:
                    half = shared_cap_a // 2
                    t1 = min(a1, max(min_amps, half))
                    t2 = min(a2, shared_cap_a - t1)
                    if t2 < min_amps:
                        t2 = min_amps
                        t1 = min(a1, shared_cap_a - t2)
                    rem = shared_cap_a - (t1 + t2)
                    if rem > 0 and t1 < a1:
                        add = min(rem, a1 - t1)
                        t1 += add
                        rem -= add
                    if rem > 0 and t2 < a2:
                        t2 += min(rem, a2 - t2)
                    a1, a2 = t1, t2
                elif order == 2:
                    a2 = min(a2, shared_cap_a - min_amps)
                    a1 = min(a1, max(0, shared_cap_a - a2))
                    if a1 < min_amps:
                        a1 = 0
                        a2 = min(bay2_want_amps, cap2, shared_cap_a)
                else:
                    a1 = min(a1, shared_cap_a - min_amps)
                    a2 = min(a2, max(0, shared_cap_a - a1))
                    if a2 < min_amps:
                        a2 = 0
                        a1 = min(bay1_want_amps, cap1, shared_cap_a)

    return {
        "bay1_amps": int(a1),
        "bay2_amps": int(a2),
        "bay1_cap_amps": int(cap1),
        "bay2_cap_amps": int(cap2),
        "throttled": bool(throttled),
        "limiting_phase": limiting_phase,
        "shared_phases": list(shared_phases),
        "independent_supplies": independent_supplies,
        "total_kw": round(((a1 * bay1_phases) + (a2 * bay2_phases)) * kw_per_amp, 2),
    }


def allocate_dual_solar_cascade(
    *,
    solar_surplus_kw: float,
    bay1_eligible: bool,
    bay1_phases: int,
    bay1_max_amps: int,
    bay2_eligible: bool,
    bay2_phases: int,
    bay2_max_amps: int,
    priority_mode: str = DEFAULT_EV_DUAL_PRIORITY,
    min_amps: int = DEFAULT_EV_MIN_AMPS,
    bay1_wiring: str = EV_WIRING_AC_OUT,
    bay2_wiring: str = EV_WIRING_AC_OUT,
) -> dict[str, Any]:
    """Allocate available solar surplus across two EV bays with smart 1P -> 3P cascading."""
    kw_per_amp = PHASE_ASSIST_NOMINAL_VOLTAGE_V / 1000.0
    surplus = max(0.0, float(solar_surplus_kw))

    had_any_req = bool(bay1_eligible or bay2_eligible)
    if bay1_wiring == EV_WIRING_SEPARATE_SUPPLY:
        bay1_eligible = False
    if bay2_wiring == EV_WIRING_SEPARATE_SUPPLY:
        bay2_eligible = False

    def _min_kw(ph: int) -> float:
        return min_amps * ph * kw_per_amp

    def _kw_to_amps(kw: float, ph: int, max_a: int) -> int:
        if kw < _min_kw(ph):
            return 0
        return max(min_amps, min(max_a, int((kw / (ph * kw_per_amp)) + 1e-6)))

    if not bay1_eligible and not bay2_eligible:
        lbl = "Independent Supply (No Solar Share)" if had_any_req else "No Solar-Eligible EV"
        return {"bay1_amps": 0, "bay2_amps": 0, "cascade_state": lbl}
    if bay1_eligible and not bay2_eligible:
        b1_a = _kw_to_amps(surplus, bay1_phases, bay1_max_amps)
        return {"bay1_amps": b1_a, "bay2_amps": 0, "cascade_state": "Bay 1 Solar" if b1_a > 0 else "Below Min Start"}
    if bay2_eligible and not bay1_eligible:
        b2_a = _kw_to_amps(surplus, bay2_phases, bay2_max_amps)
        return {"bay1_amps": 0, "bay2_amps": b2_a, "cascade_state": "Bay 2 Solar" if b2_a > 0 else "Below Min Start"}

    m1 = _min_kw(bay1_phases)
    m2 = _min_kw(bay2_phases)

    if bay1_phases != bay2_phases:
        one_is_1p = bay1_phases == 1
        kw_1p_min = m1 if one_is_1p else m2
        kw_3p_min = m2 if one_is_1p else m1
        max_1p_a = bay1_max_amps if one_is_1p else bay2_max_amps
        max_3p_a = bay2_max_amps if one_is_1p else bay1_max_amps

        if surplus < kw_1p_min:
            return {"bay1_amps": 0, "bay2_amps": 0, "cascade_state": "Below 1P Min (1.38 kW)"}
        if surplus < kw_3p_min:
            a_1p = _kw_to_amps(surplus, 1, max_1p_a)
            if one_is_1p:
                return {"bay1_amps": a_1p, "bay2_amps": 0, "cascade_state": "1P Low-Sun Capture (Bay 1)"}
            return {"bay1_amps": 0, "bay2_amps": a_1p, "cascade_state": "1P Low-Sun Capture (Bay 2)"}

        if surplus >= (kw_3p_min + kw_1p_min):
            if priority_mode == "Wallbox 02 First" and not one_is_1p:
                a_1p = _kw_to_amps(surplus - kw_3p_min, 1, max_1p_a)
                rem = max(0.0, surplus - a_1p * kw_per_amp)
                a_3p = _kw_to_amps(rem, 3, max_3p_a)
            else:
                a_3p = _kw_to_amps(surplus - kw_1p_min, 3, max_3p_a)
                rem = max(0.0, surplus - a_3p * 3 * kw_per_amp)
                a_1p = _kw_to_amps(rem, 1, max_1p_a)
            if one_is_1p:
                return {"bay1_amps": a_1p, "bay2_amps": a_3p, "cascade_state": "Dual 1P + 3P Cascade"}
            return {"bay1_amps": a_3p, "bay2_amps": a_1p, "cascade_state": "Dual 1P + 3P Cascade"}

        prefer_1p = (priority_mode == "Wallbox 01 First" and one_is_1p) or (
            priority_mode == "Wallbox 02 First" and not one_is_1p
        )
        if prefer_1p:
            a_1p = _kw_to_amps(surplus, 1, max_1p_a)
            return (
                {"bay1_amps": a_1p, "bay2_amps": 0, "cascade_state": "1P Priority Solar"}
                if one_is_1p
                else {"bay1_amps": 0, "bay2_amps": a_1p, "cascade_state": "1P Priority Solar"}
            )
        a_3p = _kw_to_amps(surplus, 3, max_3p_a)
        return (
            {"bay1_amps": 0, "bay2_amps": a_3p, "cascade_state": "3P Cascade Active"}
            if one_is_1p
            else {"bay1_amps": a_3p, "bay2_amps": 0, "cascade_state": "3P Cascade Active"}
        )

    if surplus < m1:
        return {"bay1_amps": 0, "bay2_amps": 0, "cascade_state": "Below Min Start"}
    if priority_mode == "Balanced Split" and surplus >= (m1 + m2):
        half = surplus / 2.0
        b1_a = _kw_to_amps(half, bay1_phases, bay1_max_amps)
        rem = max(0.0, surplus - b1_a * bay1_phases * kw_per_amp)
        b2_a = _kw_to_amps(rem, bay2_phases, bay2_max_amps)
        return {"bay1_amps": b1_a, "bay2_amps": b2_a, "cascade_state": "Balanced Dual Solar"}
    if priority_mode == "Wallbox 02 First":
        b2_a = _kw_to_amps(surplus, bay2_phases, bay2_max_amps)
        rem = max(0.0, surplus - b2_a * bay2_phases * kw_per_amp)
        b1_a = _kw_to_amps(rem, bay1_phases, bay1_max_amps)
        return {"bay1_amps": b1_a, "bay2_amps": b2_a, "cascade_state": "Bay 2 -> Bay 1 Cascade"}
    b1_a = _kw_to_amps(surplus, bay1_phases, bay1_max_amps)
    rem = max(0.0, surplus - b1_a * bay1_phases * kw_per_amp)
    b2_a = _kw_to_amps(rem, bay2_phases, bay2_max_amps)
    return {"bay1_amps": b1_a, "bay2_amps": b2_a, "cascade_state": "Bay 1 -> Bay 2 Cascade"}


def _get_bay2_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    rt = getattr(coordinator, "_ev2_runtime", None)
    if not isinstance(rt, dict):
        rt = {
            "last_tick_mono": 0.0,
            "session_kwh": 0.0,
            "session_solar_kwh": 0.0,
            "session_cost_gbp": 0.0,
            "last_connected": False,
        }
        coordinator._ev2_runtime = rt  # type: ignore[attr-defined]
    return rt


async def async_evaluate_and_dispatch_charger2(
    coordinator: GridIQCoordinator,
    *,
    vehicles: list[dict[str, Any]],
    bay1_vehicle_id: str | None,
    bay1_amps: int,
    bay1_charging: bool,
    bay1_power_kw: float,
    bay1_wiring: str,
    bay1_phases: int,
    bay1_phase_line: str,
    bay1_deadline_urgent: bool,
    in_offpeak: bool,
    smart_slot_active: bool,
    free_energy_active: bool,
    solar_surplus_kw: float,
    solar_profitable: bool,
    grid_outage_active: bool,
    is_islanded_now: bool,
    active_import_gbp: float,
    non_ev_grid_phases_kw: dict[str, float],
    non_ev_ac_out_phases_kw: dict[str, float],
    fuse_soft_kw: float | None,
    passthrough_soft_kw: float | None,
    shadow_mode_active: bool,
    ev_auto_enabled: bool,
) -> dict[str, Any]:
    """Evaluate telemetry, vehicle match, PhaseAssist split, solar cascade & dispatch for Wallbox 02."""
    cfg = coordinator.config
    rt = _get_bay2_runtime(coordinator)
    now_mono = time.monotonic()
    dt_s = 0.0
    if rt["last_tick_mono"] > 0:
        dt_s = max(0.0, min(300.0, now_mono - rt["last_tick_mono"]))
    rt["last_tick_mono"] = now_mono

    bay2_name = str(cfg.get(CONF_EV_CHARGER2_NAME) or "Wallbox 02").strip() or "Wallbox 02"
    bay2_phases, bay2_phase_lbl, bay2_wiring = get_bay_phase_info(cfg, 2)
    bay2_phase_line = str(cfg.get(CONF_EV_CHARGER2_PHASE_LINE) or "L1").upper()
    if bay2_phase_line not in ("L1", "L2", "L3"):
        bay2_phase_line = "L1"

    adapter2 = resolve_charger2_adapter(cfg)
    caps2 = adapter2.capabilities
    min_a = max(DEFAULT_EV_MIN_AMPS, caps2.min_amps)
    max_a = min(DEFAULT_EV_MAX_AMPS, caps2.max_amps)

    tel2 = read_charger2_telemetry(coordinator)
    ev2_mode = str(coordinator.controls.get("ev2_mode") or "Auto")
    ev2_override = str(coordinator.controls.get("ev2_vehicle_override") or "Auto-Detect")
    priority_mode = str(coordinator.controls.get("ev_dual_priority") or DEFAULT_EV_DUAL_PRIORITY)
    boost2_a = max(
        min_a,
        min(max_a, int(round(float(coordinator.controls.get("ev2_boost_amps", DEFAULT_EV_BOOST_AMPS))))),
    )

    if not tel2.connected:
        rt["session_kwh"] = 0.0
        rt["session_solar_kwh"] = 0.0
        rt["session_cost_gbp"] = 0.0
    elif dt_s > 0 and tel2.power_kw > 0.05:
        dkwh = tel2.power_kw * (dt_s / 3600.0)
        rt["session_kwh"] += dkwh
        if bay2_wiring != EV_WIRING_SEPARATE_SUPPLY and solar_surplus_kw > 0.2 and not in_offpeak:
            rt["session_solar_kwh"] += dkwh
        rt["session_cost_gbp"] += dkwh * max(0.0, active_import_gbp)
    rt["last_connected"] = tel2.connected
    session_kwh = tel2.session_kwh if tel2.session_kwh is not None else rt["session_kwh"]

    veh2: dict[str, Any] | None = None
    if ev2_override not in ("Auto-Detect", "Guest"):
        for v in vehicles:
            if v.get("name") == ev2_override:
                veh2 = v
                break
    elif ev2_override == "Auto-Detect" and tel2.connected:
        for v in vehicles:
            if v.get("id") == bay1_vehicle_id:
                continue
            if v.get("plugged_in") and v.get("home", True) and not v.get("stale_away_veto"):
                veh2 = v
                break
        if veh2 is None:
            cands = [
                v for v in vehicles
                if v.get("id") != bay1_vehicle_id and v.get("home", True) and not v.get("stale_away_veto")
            ]
            if len(cands) == 1:
                veh2 = cands[0]

    veh2_name = str(veh2["name"]) if veh2 else ("Guest EV" if tel2.connected else "Empty Bay")
    veh2_soc = veh2.get("soc_pct") if veh2 else None
    veh2_target = float(veh2.get("target_soc_pct") or 80.0) if veh2 else 80.0
    veh2_max_a = min(max_a, int(veh2.get("max_amps") or max_a)) if veh2 else max_a
    soc_reached = veh2_soc is not None and float(veh2_soc) >= veh2_target

    want_charge = False
    want_amps = 0
    status_label = "Disconnected"
    reason = "Bay 2 empty — ready."
    cascade_state = "Idle"

    if not tel2.connected:
        want_charge = False
        want_amps = 0
    elif grid_outage_active and bay2_wiring == EV_WIRING_AC_OUT:
        status_label = "Paused (Grid Outage)"
        reason = f"{bay2_name} on AC-Out paused automatically during utility grid outage."
    elif is_islanded_now and bay2_wiring == EV_WIRING_AC_OUT:
        status_label = "Paused (Off-Grid)"
        reason = f"{bay2_name} on AC-Out paused while inverter is islanded."
    elif ev2_mode == "Hold / Stop":
        status_label = "Hold / Stopped"
        reason = f"{bay2_name} held by user mode override."
    elif soc_reached and ev2_mode != "Boost Now":
        status_label = "Target SoC Reached"
        reason = f"{veh2_name} reached {veh2_target:.0f}% target."
    elif ev2_mode == "Boost Now":
        want_charge = True
        want_amps = min(veh2_max_a, boost2_a)
        status_label = "Boost Charging"
        reason = f"Manual Boost on {bay2_name} at {want_amps}A."
    elif ev2_mode == "Solar Excess":
        if bay2_wiring == EV_WIRING_SEPARATE_SUPPLY:
            cascade_state = "Independent Supply (No Solar Share)"
            status_label = "Independent Supply (No Solar)"
            reason = f"{bay2_name} is on a separate supply/meter and cannot draw behind-the-meter house solar."
        else:
            casc = allocate_dual_solar_cascade(
                solar_surplus_kw=solar_surplus_kw,
                bay1_eligible=False,
                bay1_phases=bay1_phases,
                bay1_max_amps=max_a,
                bay2_eligible=True,
                bay2_phases=bay2_phases,
                bay2_max_amps=veh2_max_a,
                priority_mode=priority_mode,
                min_amps=min_a,
                bay1_wiring=bay1_wiring,
                bay2_wiring=bay2_wiring,
            )
            cascade_state = casc["cascade_state"]
            if casc["bay2_amps"] >= min_a:
                want_charge = True
                want_amps = casc["bay2_amps"]
                status_label = "Solar Excess"
                reason = f"{cascade_state} ({want_amps}A · {bay2_phase_lbl})."
            else:
                status_label = "Waiting (Solar)"
                reason = f"Waiting for solar surplus ({cascade_state})."
    else:
        if free_energy_active or in_offpeak or smart_slot_active:
            want_charge = True
            want_amps = veh2_max_a
            status_label = (
                "Free Energy Charge"
                if free_energy_active
                else ("Smart Slot Charge" if smart_slot_active else "Off-Peak Charge")
            )
            reason = f"Scheduled cheap window on {bay2_name} ({bay2_phase_lbl})."
        elif bay2_wiring != EV_WIRING_SEPARATE_SUPPLY and solar_profitable and solar_surplus_kw >= _MIN_1P_SOLAR_KW:
            casc = allocate_dual_solar_cascade(
                solar_surplus_kw=solar_surplus_kw,
                bay1_eligible=bool(bay1_charging and bay1_wiring != EV_WIRING_SEPARATE_SUPPLY),
                bay1_phases=bay1_phases,
                bay1_max_amps=max_a,
                bay2_eligible=True,
                bay2_phases=bay2_phases,
                bay2_max_amps=veh2_max_a,
                priority_mode=priority_mode,
                min_amps=min_a,
                bay1_wiring=bay1_wiring,
                bay2_wiring=bay2_wiring,
            )
            cascade_state = casc["cascade_state"]
            if casc["bay2_amps"] >= min_a:
                want_charge = True
                want_amps = casc["bay2_amps"]
                status_label = "Solar Cascade"
                reason = f"{cascade_state} ({want_amps}A · {bay2_phase_lbl})."
            else:
                status_label = "Waiting (Tariff/Solar)"
                reason = f"Holding until off-peak or ≥{_MIN_1P_SOLAR_KW:.1f} kW solar surplus."
        else:
            status_label = "Waiting (Off-Peak)"
            reason = f"Holding {veh2_name} on {bay2_name} until cheap window."

    pa_split = compute_dual_phase_assist_split(
        non_ev_grid_phases_kw=non_ev_grid_phases_kw,
        non_ev_ac_out_phases_kw=non_ev_ac_out_phases_kw,
        fuse_soft_kw=fuse_soft_kw,
        passthrough_soft_kw=passthrough_soft_kw,
        bay1_want_amps=bay1_amps if bay1_charging else 0,
        bay1_phases=bay1_phases,
        bay1_phase_line=bay1_phase_line,
        bay1_wiring=bay1_wiring,
        bay2_want_amps=want_amps if want_charge else 0,
        bay2_phases=bay2_phases,
        bay2_phase_line=bay2_phase_line,
        bay2_wiring=bay2_wiring,
        priority_mode=priority_mode,
        bay1_deadline_urgent=bay1_deadline_urgent,
        bay2_deadline_urgent=bool(veh2 is not None and (veh2_soc or 0) < veh2_target - 25),
        min_amps=min_a,
        bay1_separate_fuse_amps=int(cfg.get("ev_separate_fuse_amps") or 0) or None,
        bay2_separate_fuse_amps=int(cfg.get("ev_charger2_separate_fuse_amps") or 0) or None,
    )
    final_amps = pa_split["bay2_amps"]
    final_charge = bool(want_charge and final_amps >= min_a)
    throttled2 = bool(want_charge and final_amps < want_amps)
    if want_charge and not final_charge:
        status_label = "Paused (PhaseAssist)"
        reason = f"PhaseAssist protecting {pa_split.get('limiting_phase') or bay2_phase_line} main fuse / AC-Out limit."
    elif throttled2:
        reason = f"{reason} (PhaseAssist cap {final_amps}A on {pa_split.get('limiting_phase') or bay2_phase_line})"

    if ev_auto_enabled and not shadow_mode_active:
        cfg_view = build_charger2_config_view(cfg)
        intent = (
            ChargerIntent(intent=ChargerIntentType.START, target_amps=final_amps, reason=reason)
            if final_charge
            else ChargerIntent(intent=ChargerIntentType.STOP, target_amps=0, reason=reason)
        )
        try:
            await adapter2.async_execute_intent(coordinator.hass, cfg_view, intent)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ Dual EV: Wallbox 02 dispatch error: %s", err)

    session_solar_pct = (
        int(round((rt["session_solar_kwh"] / max(0.01, rt["session_kwh"])) * 100.0))
        if rt["session_kwh"] > 0.05
        else 0
    )
    bay2_planned_active = bool(final_charge and ev2_mode == "Auto")
    coordinator.data["ev2_planned_slot_active"] = bay2_planned_active

    return {
        "bay_num": 2,
        "name": bay2_name,
        "backend": adapter2.adapter_id,
        "wiring": bay2_wiring,
        "wiring_label": get_wiring_label(bay2_wiring),
        "phases": bay2_phases,
        "phase_label": bay2_phase_lbl,
        "phase_line": bay2_phase_line,
        "connected": bool(tel2.connected),
        "charging": bool(tel2.charging or (final_charge and tel2.power_kw > 0.1)),
        "power_kw": round(float(tel2.power_kw), 2),
        "target_amps": int(final_amps if final_charge else 0),
        "actual_limit_a": tel2.current_limit_a,
        "mode": ev2_mode,
        "status": status_label,
        "reason": reason,
        "vehicle_id": veh2.get("id") if veh2 else None,
        "vehicle_name": veh2_name,
        "vehicle_soc_pct": veh2_soc,
        "target_soc_pct": veh2_target,
        "session_kwh": round(float(session_kwh), 2),
        "session_cost_gbp": round(float(rt["session_cost_gbp"]), 2),
        "session_solar_pct": max(0, min(100, session_solar_pct)),
        "throttled_by_phase_guard": throttled2,
        "planned_slot_active": bay2_planned_active,
        "phase_assist_split": pa_split,
        "solar_cascade_state": cascade_state,
        "priority_mode": priority_mode,
    }
