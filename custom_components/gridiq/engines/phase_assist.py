"""Brand-agnostic Whole-Home Main Fuse "PhaseAssist" & Islanded EV Interlock.

Provides soft electrical load coordination across single-phase and three-phase homes
for ALL inverter architectures (grid-parallel hybrids, inline pass-through inverters,
and whole-home backup gateways) with zero hardcoded brand IDs:

- Tier 1: Smoothly throttles AC battery charging to tightest-phase headroom using
  anti-oscillation non-battery load subtraction, N_inv-aware 3-phase scaling,
  and a universal < 0.4 kW floor (never emits FORCE_CHARGE(0.0 kW)).
- Tier 2: Feeds remaining per-phase Main Fuse & optional Pass-Through headroom
  directly into the EV charger controller for coordinated amp throttling / pause.
- Tier 3: Releases HOLD_BATTERY / FORCE_CHARGE cleanly to SELF_USE (never negative
  forced export) when grid import still exceeds the soft ceiling with SoC above reserve.
- Tier 4: Fires sustained-overload push/panel alerts (>= 30s) bypassing quiet hours
  with 15-minute cooldown and automatic resolution updates.
- Dedicated Off-Grid Inverter Limit & Handshake-Safe Islanded EV Interlock:
  Separates off-grid continuous inverter rating from on-grid main fuse limits,
  pauses unexpected high-power EV charging while islanded and commands On-Grid
  simultaneously, while preserving the 8s 6A supplier-smart EV plug-in handshake.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr, entity_registry as er

from ..adapters.base import InverterCapabilities, InverterTelemetry
from ..const import (
    CONF_BATTERY_SOC,
    CONF_EV_POWER,
    CONF_EV_WIRING_POSITION,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_HOME_POWER,
    CONF_INVERTER_OFFGRID_LIMIT_KW,
    CONF_INVERTER_PASSTHROUGH_AMPS,
    CONF_INVERTER_PHASE_COUNT,
    CONF_MAIN_FUSE_AMPS,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_ASSIST_ALERTS,
    CONF_PHASE_ASSIST_MARGIN_PCT,
    DEFAULT_INVERTER_EFF,
    DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_INVERTER_PASSTHROUGH_AMPS,
    DEFAULT_INVERTER_PHASE_COUNT,
    DEFAULT_MAIN_FUSE_AMPS,
    DEFAULT_PHASE_ASSIST_ALERTS,
    DEFAULT_PHASE_ASSIST_MARGIN_PCT,
    EV_WIRING_AC_IN,
    EV_WIRING_AC_OUT,
    EV_WIRING_SEPARATE_SUPPLY,
    PHASE_ASSIST_CLEAR_RATIO,
    PHASE_ASSIST_DEADBAND_KW,
    PHASE_ASSIST_MIN_CHARGE_FLOOR_KW,
    PHASE_ASSIST_NOMINAL_VOLTAGE_V,
    PHASE_ASSIST_RAMP_COOLDOWN_S,
    PHASE_ASSIST_TIER4_COOLDOWN_S,
    PHASE_ASSIST_TIER4_SUSTAINED_S,
)
from .flexibility import (
    FLEX_NOTIFY_PERSISTENT,
    _async_deliver_notification,
    resolve_flex_notify_targets,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_PHASE_ASSIST_ALERT_TAG = "gridiq_phase_assist_overload"


@dataclass
class PhaseAssistState:
    """Computed whole-home fuse, optional pass-through, and off-grid guard snapshot."""

    enabled: bool = False
    active_tier: int = 0
    status: str = "Standby (Off)"
    reason: str = "Main Fuse PhaseAssist is disabled (set Main Fuse Amps > 0 to enable)."
    fuse_amps: float = 0.0
    margin_pct: float = DEFAULT_PHASE_ASSIST_MARGIN_PCT
    fuse_soft_phase_kw: float | None = None
    passthrough_amps: float = 0.0
    passthrough_soft_phase_kw: float | None = None
    offgrid_limit_kw: float = DEFAULT_INVERTER_OFFGRID_LIMIT_KW
    inverter_phase_count: int = 1
    grid_phases_kw: dict[str, float] = field(default_factory=dict)
    load_phases_kw: dict[str, float] = field(default_factory=dict)
    max_grid_phase_kw: float = 0.0
    max_load_phase_kw: float = 0.0
    max_non_batt_phase_kw: float = 0.0
    batt_grid_ac_kw: float = 0.0
    fuse_headroom_phase_kw: float | None = None
    passthrough_headroom_phase_kw: float | None = None
    max_allowed_batt_charge_kw: float | None = None
    tier1_battery_pause: bool = False
    tier1_battery_throttled: bool = False
    tier2_ev_max_amps: int | None = None
    tier3_peak_shave_active: bool = False
    tier4_alert_active: bool = False
    is_offgrid_overloaded: bool = False
    islanded_ev_interlock_active: bool = False
    over_fuse_soft_limit: bool = False
    over_passthrough_soft_limit: bool = False
    capacity_guard_enabled: bool = False
    capacity_limit_kw: float | None = None
    capacity_headroom_kw: float | None = None
    capacity_billed_peak_kw: float = 0.0
    over_capacity_limit: bool = False

    def to_attrs(self) -> dict[str, Any]:
        """Serialize PhaseAssist snapshot for Home Assistant sensor attributes."""
        d = asdict(self)
        for k in (
            "fuse_soft_phase_kw",
            "passthrough_soft_phase_kw",
            "offgrid_limit_kw",
            "max_grid_phase_kw",
            "max_load_phase_kw",
            "max_non_batt_phase_kw",
            "batt_grid_ac_kw",
            "fuse_headroom_phase_kw",
            "passthrough_headroom_phase_kw",
            "max_allowed_batt_charge_kw",
            "capacity_limit_kw",
            "capacity_headroom_kw",
            "capacity_billed_peak_kw",
        ):
            if d.get(k) is not None:
                d[k] = round(float(d[k]), 2)
        return d


def _get_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    rt = getattr(coordinator, "_pa_runtime", None)
    if not isinstance(rt, dict):
        rt = {
            "last_batt_cap_kw": None,
            "last_cutback_mono": 0.0,
            "tier3_active": False,
            "overload_since_mono": None,
            "tier4_alert_sent_mono": 0.0,
            "tier4_alert_active": False,
            "last_alert_phase_kw": 0.0,
        }
        coordinator._pa_runtime = rt  # type: ignore[attr-defined]
    return rt


def get_phase_assist_settings(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Read active PhaseAssist settings from live controls (falling back to config defaults)."""
    controls = coordinator.controls
    cfg = coordinator.config

    def _flt(ctrl_key: str, conf_key: str, default: float) -> float:
        raw = controls.get(ctrl_key)
        if raw is None:
            raw = cfg.get(conf_key, default)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return float(default)

    fuse_amps = max(0.0, _flt("main_fuse_amps", CONF_MAIN_FUSE_AMPS, DEFAULT_MAIN_FUSE_AMPS))
    margin_pct = max(
        70.0,
        min(
            100.0,
            _flt("phase_assist_margin_pct", CONF_PHASE_ASSIST_MARGIN_PCT, DEFAULT_PHASE_ASSIST_MARGIN_PCT),
        ),
    )
    passthrough_amps = max(
        0.0,
        _flt("inverter_passthrough_amps", CONF_INVERTER_PASSTHROUGH_AMPS, DEFAULT_INVERTER_PASSTHROUGH_AMPS),
    )
    offgrid_limit_kw = max(
        1.0,
        _flt("inverter_offgrid_limit_kw", CONF_INVERTER_OFFGRID_LIMIT_KW, DEFAULT_INVERTER_OFFGRID_LIMIT_KW),
    )
    raw_phase_cnt = str(cfg.get(CONF_INVERTER_PHASE_COUNT) or DEFAULT_INVERTER_PHASE_COUNT).strip().lower()
    if raw_phase_cnt == "1":
        inv_phases = 1
    elif raw_phase_cnt == "3":
        inv_phases = 3
    else:
        inv_phases = 3 if coordinator.is_three_phase else 1

    alerts_raw = controls.get("phase_assist_alerts")
    if alerts_raw is None:
        alerts_raw = cfg.get(CONF_PHASE_ASSIST_ALERTS, DEFAULT_PHASE_ASSIST_ALERTS)
    alerts_enabled = bool(alerts_raw)

    fuse_soft_kw = (
        (fuse_amps * PHASE_ASSIST_NOMINAL_VOLTAGE_V / 1000.0) * (margin_pct / 100.0)
        if fuse_amps > 0.0
        else None
    )
    passthrough_soft_kw = (
        (passthrough_amps * PHASE_ASSIST_NOMINAL_VOLTAGE_V / 1000.0) * (margin_pct / 100.0)
        if passthrough_amps > 0.0
        else None
    )

    return {
        "fuse_amps": fuse_amps,
        "margin_pct": margin_pct,
        "fuse_soft_phase_kw": fuse_soft_kw,
        "passthrough_amps": passthrough_amps,
        "passthrough_soft_phase_kw": passthrough_soft_kw,
        "offgrid_limit_kw": offgrid_limit_kw,
        "inverter_phase_count": inv_phases,
        "alerts_enabled": alerts_enabled,
        "enabled": bool(fuse_amps > 0.0 or passthrough_amps > 0.0),
    }


def detect_inverter_model_hint(hass: Any, config: dict[str, Any]) -> str:
    """Read-only HA Device Registry hint showing detected inverter model (never alters control logic)."""
    try:
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
    except Exception:  # noqa: BLE001
        return ""

    for key in (CONF_BATTERY_SOC, CONF_GRID_POWER, CONF_GRID_POWER_L1, CONF_HOME_POWER):
        eid = config.get(key)
        if not eid:
            continue
        entry = ent_reg.async_get(str(eid))
        if entry is None or not entry.device_id:
            continue
        dev = dev_reg.async_get(entry.device_id)
        if dev is None:
            continue
        mfg = str(getattr(dev, "manufacturer", "") or "").strip()
        mdl = str(getattr(dev, "model", "") or "").strip()
        if mfg or mdl:
            label = f"{mfg} {mdl}".strip()
            return f"Detected inverter device: {label}"
    return ""


def _read_grid_and_load_phases(
    coordinator: GridIQCoordinator, inv_tel: InverterTelemetry
) -> tuple[dict[str, float], dict[str, float]]:
    """Extract normalized per-phase grid import (kW >= 0) and AC load (kW >= 0) maps."""
    if coordinator.is_three_phase:
        if inv_tel.grid_phases_kw:
            grid_phases = {
                ph: max(0.0, float(val))
                for ph, val in inv_tel.grid_phases_kw.items()
            }
        elif any(coordinator.get_entity_id(k) for k in (CONF_GRID_POWER_L1, CONF_GRID_POWER_L2, CONF_GRID_POWER_L3)):
            grid_phases = {
                "L1": max(0.0, coordinator.get_power_kw(CONF_GRID_POWER_L1, 0.0)),
                "L2": max(0.0, coordinator.get_power_kw(CONF_GRID_POWER_L2, 0.0)),
                "L3": max(0.0, coordinator.get_power_kw(CONF_GRID_POWER_L3, 0.0)),
            }
        elif inv_tel.load_phases_kw:
            grid_phases = {
                ph: max(0.0, abs(float(val)))
                for ph, val in inv_tel.load_phases_kw.items()
            }
        else:
            per_ph = max(0.0, float(inv_tel.grid_power_kw)) / 3.0
            grid_phases = {"L1": per_ph, "L2": per_ph, "L3": per_ph}

        if inv_tel.load_phases_kw:
            load_phases = {
                ph: abs(float(val))
                for ph, val in inv_tel.load_phases_kw.items()
            }
        else:
            load_phases = {
                "L1": abs(coordinator.get_power_kw(CONF_PHASE_L1, 0.0)),
                "L2": abs(coordinator.get_power_kw(CONF_PHASE_L2, 0.0)),
                "L3": abs(coordinator.get_power_kw(CONF_PHASE_L3, 0.0)),
            }
        return grid_phases, load_phases

    grid_kw = max(0.0, float(inv_tel.grid_power_kw))
    home_kw = abs(float(inv_tel.home_power_kw))
    return {"L1": grid_kw}, {"L1": home_kw}


def evaluate_phase_assist(
    coordinator: GridIQCoordinator,
    inv_tel: InverterTelemetry,
    *,
    caps: InverterCapabilities,
    current_soc_pct: float | None = None,
    hw_min_soc_pct: float = 10.0,
    ev_power_kw: float = 0.0,
    ev_phase_map: dict[str, float] | None = None,
    max_charge_rate_kw: float | None = None,
    capacity_snapshot: dict[str, Any] | None = None,
    generator_limit_kw: float | None = None,
    mono_now: float | None = None,
) -> PhaseAssistState:
    """Evaluate brand-agnostic 4-tier Whole-Home PhaseAssist & Off-Grid inverter ceiling."""
    settings = get_phase_assist_settings(coordinator)
    rt = _get_runtime(coordinator)
    now_m = float(time.monotonic() if mono_now is None else mono_now)

    grid_phases, load_phases = _read_grid_and_load_phases(coordinator, inv_tel)
    max_grid_phase_kw = max(grid_phases.values(), default=0.0)
    max_load_phase_kw = max(load_phases.values(), default=0.0)
    total_grid_import_kw = sum(grid_phases.values())

    inv_phases = int(settings["inverter_phase_count"])
    fuse_soft_kw: float | None = settings["fuse_soft_phase_kw"]
    pt_soft_kw: float | None = settings["passthrough_soft_phase_kw"]
    offgrid_limit_kw: float = float(settings["offgrid_limit_kw"])
    is_offgrid_overloaded = max_load_phase_kw > offgrid_limit_kw

    # Anti-oscillation: recover non-battery grid demand by backing out grid-funded AC battery charging
    # (excluding DC solar PV charging so rooftop solar never skews grid headroom)
    inv_eff = max(0.80, min(1.0, float(coordinator.controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))))
    batt_chg_dc_kw = max(0.0, float(inv_tel.battery_power_kw))
    pv_kw = max(0.0, float(inv_tel.pv_power_kw))
    batt_grid_ac_kw = min(
        total_grid_import_kw,
        max(0.0, batt_chg_dc_kw - pv_kw) / inv_eff,
    )
    batt_grid_per_phase_kw = batt_grid_ac_kw / float(inv_phases)

    non_batt_grid_phases: dict[str, float] = {}
    for ph, g_kw in grid_phases.items():
        if inv_phases == 3 or ph == "L1":
            non_batt_grid_phases[ph] = max(0.0, g_kw - batt_grid_per_phase_kw)
        else:
            non_batt_grid_phases[ph] = max(0.0, g_kw)
    max_non_batt_phase_kw = max(non_batt_grid_phases.values(), default=0.0)

    cap_enabled = bool(capacity_snapshot and capacity_snapshot.get("enabled"))
    cap_limit_kw: float | None = (
        float(capacity_snapshot["realtime_power_limit_kw"])
        if cap_enabled and capacity_snapshot.get("realtime_power_limit_kw") is not None
        else None
    )
    if generator_limit_kw is not None and float(generator_limit_kw) > 0.0:
        gen_soft_kw = round(float(generator_limit_kw) * (float(settings["margin_pct"]) / 100.0), 2)
        gen_phase_kw = round(gen_soft_kw / float(inv_phases), 2)
        fuse_soft_kw = gen_phase_kw if fuse_soft_kw is None else min(fuse_soft_kw, gen_phase_kw)
        cap_enabled = True
        cap_limit_kw = gen_soft_kw if cap_limit_kw is None else min(cap_limit_kw, gen_soft_kw)
    non_batt_total_kw = sum(non_batt_grid_phases.values())
    pa_enabled = bool(settings["enabled"] or (cap_enabled and cap_limit_kw is not None))

    state = PhaseAssistState(
        enabled=pa_enabled,
        capacity_guard_enabled=cap_enabled,
        capacity_limit_kw=cap_limit_kw,
        capacity_billed_peak_kw=float((capacity_snapshot or {}).get("billed_peak_kw") or 0.0),
        fuse_amps=float(settings["fuse_amps"]),
        margin_pct=float(settings["margin_pct"]),
        fuse_soft_phase_kw=fuse_soft_kw,
        passthrough_amps=float(settings["passthrough_amps"]),
        passthrough_soft_phase_kw=pt_soft_kw,
        offgrid_limit_kw=offgrid_limit_kw,
        inverter_phase_count=inv_phases,
        grid_phases_kw={k: round(v, 2) for k, v in grid_phases.items()},
        load_phases_kw={k: round(v, 2) for k, v in load_phases.items()},
        max_grid_phase_kw=max_grid_phase_kw,
        max_load_phase_kw=max_load_phase_kw,
        max_non_batt_phase_kw=max_non_batt_phase_kw,
        batt_grid_ac_kw=batt_grid_ac_kw,
        is_offgrid_overloaded=is_offgrid_overloaded,
        tier4_alert_active=bool(rt.get("tier4_alert_active", False)),
    )

    if not pa_enabled:
        state.status = "Standby (Off)"
        state.reason = "Main Fuse PhaseAssist is off — set Main Fuse Amps > 0 or enable Capacity Tariff Peak Shaving."
        return state

    # 1. Per-phase Main Fuse / Pass-Through headroom + Whole-Home Capacity Tariff headroom
    if fuse_soft_kw is not None:
        state.fuse_headroom_phase_kw = max(0.0, fuse_soft_kw - max_non_batt_phase_kw)
        state.over_fuse_soft_limit = max_grid_phase_kw > fuse_soft_kw
    if pt_soft_kw is not None:
        state.passthrough_headroom_phase_kw = max(0.0, pt_soft_kw - max_load_phase_kw)
        state.over_passthrough_soft_limit = max_load_phase_kw > pt_soft_kw
    if cap_limit_kw is not None:
        state.capacity_headroom_kw = max(0.0, cap_limit_kw - non_batt_total_kw)
        state.over_capacity_limit = total_grid_import_kw > cap_limit_kw

    # 2. Tier 1 — Dynamic Battery AC Charge Ceiling (tightest of Main Fuse & Capacity Tariff limit)
    if fuse_soft_kw is not None or cap_limit_kw is not None:
        cap_candidates: list[float] = []
        if fuse_soft_kw is not None:
            cap_candidates.append(float(inv_phases) * float(state.fuse_headroom_phase_kw or 0.0))
        if cap_limit_kw is not None:
            cap_candidates.append(float(state.capacity_headroom_kw or 0.0))
        raw_batt_cap_kw = min(cap_candidates)
        prev_cap = rt.get("last_batt_cap_kw")
        if prev_cap is not None:
            if raw_batt_cap_kw < prev_cap - 0.05:
                rt["last_cutback_mono"] = now_m
                eff_batt_cap_kw = raw_batt_cap_kw
            elif (
                (now_m - float(rt.get("last_cutback_mono") or 0.0)) < PHASE_ASSIST_RAMP_COOLDOWN_S
                or abs(raw_batt_cap_kw - prev_cap) < PHASE_ASSIST_DEADBAND_KW
            ):
                eff_batt_cap_kw = prev_cap
            else:
                eff_batt_cap_kw = raw_batt_cap_kw
        else:
            eff_batt_cap_kw = raw_batt_cap_kw
            if (
                raw_batt_cap_kw < PHASE_ASSIST_MIN_CHARGE_FLOOR_KW
                or state.over_fuse_soft_limit
                or (max_charge_rate_kw is not None and raw_batt_cap_kw < float(max_charge_rate_kw) - 0.1)
            ):
                rt["last_cutback_mono"] = now_m

        if eff_batt_cap_kw < PHASE_ASSIST_MIN_CHARGE_FLOOR_KW:
            state.max_allowed_batt_charge_kw = 0.0
            state.tier1_battery_pause = True
            state.tier1_battery_throttled = True
        else:
            if (
                not caps.supports_direct_charge_kw
                and max_charge_rate_kw is not None
                and eff_batt_cap_kw < float(max_charge_rate_kw)
            ):
                state.max_allowed_batt_charge_kw = 0.0
                state.tier1_battery_pause = True
                state.tier1_battery_throttled = True
            else:
                state.max_allowed_batt_charge_kw = round(eff_batt_cap_kw, 2)
                if max_charge_rate_kw is not None and eff_batt_cap_kw < float(max_charge_rate_kw) - 0.1:
                    state.tier1_battery_throttled = True
        rt["last_batt_cap_kw"] = eff_batt_cap_kw

    # 3. Tier 2 — Coordinated Per-Phase EV Max Amps Budget (non-EV, non-battery load subtracted)
    wiring = str(coordinator.config.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
    if wiring == EV_WIRING_SEPARATE_SUPPLY:
        ev_power_kw = 0.0
        ev_phase_map = {}
    ev_map = dict(ev_phase_map or {})
    if not ev_map and ev_power_kw > 0.01:
        if coordinator.is_three_phase:
            ev_map = {ph: ev_power_kw / 3.0 for ph in ("L1", "L2", "L3")}
        else:
            ev_map = {"L1": ev_power_kw}

    tightest_ev_headroom_kw: float | None = None
    for ph, non_batt_kw in non_batt_grid_phases.items():
        e_kw = max(0.0, float(ev_map.get(ph, 0.0)))
        non_ev_non_batt_kw = max(0.0, non_batt_kw - e_kw)
        if fuse_soft_kw is not None:
            ev_h = max(0.0, fuse_soft_kw - non_ev_non_batt_kw)
            tightest_ev_headroom_kw = (
                ev_h if tightest_ev_headroom_kw is None else min(tightest_ev_headroom_kw, ev_h)
            )
    if pt_soft_kw is not None and wiring == EV_WIRING_AC_OUT:
        for ph, l_kw in load_phases.items():
            e_kw = max(0.0, float(ev_map.get(ph, 0.0)))
            non_ev_load_kw = max(0.0, l_kw - e_kw)
            ev_h = max(0.0, pt_soft_kw - non_ev_load_kw)
            tightest_ev_headroom_kw = (
                ev_h if tightest_ev_headroom_kw is None else min(tightest_ev_headroom_kw, ev_h)
            )

    if cap_limit_kw is not None:
        ev_total_kw = max(0.0, float(ev_power_kw))
        non_ev_non_batt_total_kw = max(0.0, non_batt_total_kw - ev_total_kw)
        cap_ev_total_h = max(0.0, cap_limit_kw - non_ev_non_batt_total_kw)
        ev_phase_div = 3.0 if (coordinator.is_three_phase and len(ev_map) >= 3) else 1.0
        cap_ev_per_ph = cap_ev_total_h / ev_phase_div
        tightest_ev_headroom_kw = (
            cap_ev_per_ph if tightest_ev_headroom_kw is None else min(tightest_ev_headroom_kw, cap_ev_per_ph)
        )

    if tightest_ev_headroom_kw is not None:
        state.tier2_ev_max_amps = max(0, int((tightest_ev_headroom_kw * 1000.0) / PHASE_ASSIST_NOMINAL_VOLTAGE_V))

    # 4. Tier 3 — Active Peak Shaving (Release HOLD_BATTERY -> SELF_USE; NEVER negative forced export!)
    over_now = False
    below_clear = True
    if fuse_soft_kw is not None:
        if max_non_batt_phase_kw > fuse_soft_kw:
            over_now = True
        if max_non_batt_phase_kw >= fuse_soft_kw * PHASE_ASSIST_CLEAR_RATIO:
            below_clear = False
    if pt_soft_kw is not None:
        if max_load_phase_kw > pt_soft_kw:
            over_now = True
        if max_load_phase_kw >= pt_soft_kw * PHASE_ASSIST_CLEAR_RATIO:
            below_clear = False
    if cap_limit_kw is not None:
        if non_batt_total_kw > cap_limit_kw:
            over_now = True
        if non_batt_total_kw >= cap_limit_kw * PHASE_ASSIST_CLEAR_RATIO:
            below_clear = False

    has_battery_energy = current_soc_pct is None or float(current_soc_pct) > (float(hw_min_soc_pct) + 0.5)
    if over_now and has_battery_energy:
        rt["tier3_active"] = True
    elif rt.get("tier3_active") and (below_clear or not has_battery_energy):
        rt["tier3_active"] = False
    state.tier3_peak_shave_active = bool(rt.get("tier3_active") and has_battery_energy)

    # Summarize highest active tier & human-readable status
    if state.tier4_alert_active:
        state.active_tier = 4
        state.status = "Tier 4 — Sustained Overload Alert"
        state.reason = (
            f"Sustained overload ({max_grid_phase_kw:.1f} kW/ph > "
            f"{(fuse_soft_kw or pt_soft_kw or 0.0):.1f} kW ceiling) — alert sent."
        )
    elif state.tier3_peak_shave_active:
        state.active_tier = 3
        cap_triggered = bool(cap_limit_kw is not None and non_batt_total_kw > cap_limit_kw and not state.over_fuse_soft_limit)
        state.status = "Tier 3 — Capacity Peak Shaving" if cap_triggered else "Tier 3 — Peak Shaving (Self-Use)"
        if cap_triggered:
            state.reason = (
                f"Whole-home import {non_batt_total_kw:.1f} kW exceeds {cap_limit_kw:.1f} kW capacity peak budget "
                f"— releasing battery to Self-Use discharge assist."
            )
        else:
            lim = fuse_soft_kw if (fuse_soft_kw is not None and max_non_batt_phase_kw > fuse_soft_kw) else (pt_soft_kw or 0.0)
            state.reason = (
                f"Non-battery load {max_non_batt_phase_kw:.1f} kW/ph exceeds {lim:.1f} kW soft ceiling "
                f"— releasing battery to Self-Use discharge assist."
            )
    elif state.tier1_battery_pause:
        state.active_tier = 1
        cap_tight = bool(cap_limit_kw is not None and (fuse_soft_kw is None or (state.capacity_headroom_kw or 0.0) <= float(inv_phases) * float(state.fuse_headroom_phase_kw or 0.0)))
        state.status = "Tier 1 — Capacity Peak Pause" if cap_tight else "Tier 1 — Battery Charge Paused"
        state.reason = (
            f"No battery charge headroom within {cap_limit_kw:.1f} kW monthly capacity peak budget "
            f"(whole-home {non_batt_total_kw:.1f} kW) — holding battery cleanly."
            if cap_tight and cap_limit_kw is not None
            else (
                f"No battery charge headroom ({max_non_batt_phase_kw:.1f} kW/ph vs "
                f"{(fuse_soft_kw or 0.0):.1f} kW fuse limit) — holding battery cleanly."
            )
        )
    elif state.tier1_battery_throttled:
        state.active_tier = 1
        cap_tight = bool(cap_limit_kw is not None and (fuse_soft_kw is None or (state.capacity_headroom_kw or 0.0) <= float(inv_phases) * float(state.fuse_headroom_phase_kw or 0.0)))
        state.status = f"Tier 1 — Battery Throttled ({state.max_allowed_batt_charge_kw:.1f} kW)"
        state.reason = (
            f"Capping battery charge to {state.max_allowed_batt_charge_kw:.1f} kW "
            f"to protect {cap_limit_kw:.1f} kW monthly capacity peak budget."
            if cap_tight and cap_limit_kw is not None
            else (
                f"Capping battery charge to {state.max_allowed_batt_charge_kw:.1f} kW "
                f"to keep tightest phase within {(fuse_soft_kw or 0.0):.1f} kW soft fuse ceiling."
            )
        )
    else:
        state.active_tier = 0
        if fuse_soft_kw is None and pt_soft_kw is None and cap_limit_kw is not None:
            state.status = f"OK ({total_grid_import_kw:.1f} / {cap_limit_kw:.1f} kW peak)"
            state.reason = f"Whole-home import {total_grid_import_kw:.1f} kW within {cap_limit_kw:.1f} kW capacity peak budget."
        else:
            lim_lbl = f"{fuse_soft_kw:.1f} kW/ph" if fuse_soft_kw is not None else f"{(pt_soft_kw or 0.0):.1f} kW/ph"
            state.status = f"OK ({max_grid_phase_kw:.1f} / {lim_lbl})"
            state.reason = f"Tightest phase {max_grid_phase_kw:.1f} kW within {lim_lbl} soft ceiling."

    return state


def apply_phase_assist_to_charge_kw(
    pg: PhaseAssistState,
    *,
    desired_batt_ac_kw: float,
    non_batt_total_kw: float,
    caps: InverterCapabilities,
) -> tuple[bool, float | None, bool]:
    """Clamp a desired battery AC charge rate against PhaseAssist (brand-agnostic).

    Returns (allow_charge, command_target_power_kw, was_throttled):
    - If allow_charge is False: caller MUST emit HOLD_BATTERY or SELF_USE (NEVER FORCE_CHARGE(0.0)!).
    - If caps.grid_setpoint_includes_house_load is True: command_target_power_kw is TOTAL grid import kW.
    - Otherwise: command_target_power_kw is BATTERY charge power kW alone.
    """
    if not pg.enabled or pg.max_allowed_batt_charge_kw is None:
        return True, None, False

    if pg.tier3_peak_shave_active or pg.tier1_battery_pause or pg.max_allowed_batt_charge_kw < PHASE_ASSIST_MIN_CHARGE_FLOOR_KW:
        return False, 0.0, True

    allowed_batt_kw = float(pg.max_allowed_batt_charge_kw)
    if desired_batt_ac_kw <= allowed_batt_kw + 0.05:
        return True, None, False

    if caps.grid_setpoint_includes_house_load:
        cmd_kw = round(max(PHASE_ASSIST_MIN_CHARGE_FLOOR_KW, non_batt_total_kw + allowed_batt_kw), 2)
    else:
        cmd_kw = round(max(PHASE_ASSIST_MIN_CHARGE_FLOOR_KW, allowed_batt_kw), 2)
    return True, cmd_kw, True


async def async_evaluate_tier4_alert(
    coordinator: GridIQCoordinator,
    pg: PhaseAssistState,
    *,
    now: datetime.datetime | None = None,
    mono_now: float | None = None,
) -> bool:
    """Send Tier 4 sustained-overload safety alert (>= 30s) and resolved clear notification."""
    rt = _get_runtime(coordinator)
    settings = get_phase_assist_settings(coordinator)
    now_m = float(time.monotonic() if mono_now is None else mono_now)

    if not pg.enabled or not settings["alerts_enabled"]:
        rt["overload_since_mono"] = None
        rt["tier4_alert_active"] = False
        pg.tier4_alert_active = False
        return False

    fuse_soft = pg.fuse_soft_phase_kw
    pt_soft = pg.passthrough_soft_phase_kw
    breached = bool(pg.over_fuse_soft_limit or pg.over_passthrough_soft_limit)
    below_clear = True
    if fuse_soft is not None and pg.max_grid_phase_kw >= fuse_soft * PHASE_ASSIST_CLEAR_RATIO:
        below_clear = False
    if pt_soft is not None and pg.max_load_phase_kw >= pt_soft * PHASE_ASSIST_CLEAR_RATIO:
        below_clear = False

    targets = resolve_flex_notify_targets(coordinator)
    if not targets:
        targets = [FLEX_NOTIFY_PERSISTENT]

    if breached:
        if rt.get("overload_since_mono") is None:
            rt["overload_since_mono"] = now_m
            return False

        sustained_s = now_m - float(rt["overload_since_mono"])
        if sustained_s >= PHASE_ASSIST_TIER4_SUSTAINED_S:
            last_sent = float(rt.get("tier4_alert_sent_mono") or 0.0)
            if (not rt.get("tier4_alert_active")) or (now_m - last_sent >= PHASE_ASSIST_TIER4_COOLDOWN_S):
                peak_kw = max(pg.max_grid_phase_kw, pg.max_load_phase_kw)
                lim_kw = (
                    fuse_soft
                    if (fuse_soft is not None and pg.over_fuse_soft_limit)
                    else (pt_soft or 0.0)
                )
                lim_lbl = f"{int(pg.fuse_amps)}A main fuse" if pg.over_fuse_soft_limit else f"{int(pg.passthrough_amps)}A pass-through"
                title = "GridIQ PhaseAssist: Sustained Overload Warning"
                msg = (
                    f"Tightest phase load is {peak_kw:.1f} kW ({peak_kw * 1000.0 / PHASE_ASSIST_NOMINAL_VOLTAGE_V:.0f} A), "
                    f"exceeding your {lim_kw:.1f} kW soft ceiling ({lim_lbl}) for {int(sustained_s)}s "
                    f"with controllable loads throttled. Consider reducing heavy household appliances."
                )
                await _async_deliver_notification(
                    coordinator.hass,
                    targets,
                    title=title,
                    message=msg,
                    tag=_PHASE_ASSIST_ALERT_TAG,
                )
                rt["tier4_alert_sent_mono"] = now_m
                rt["tier4_alert_active"] = True
                rt["last_alert_phase_kw"] = peak_kw
            pg.tier4_alert_active = True
            pg.active_tier = 4
            pg.status = "Tier 4 — Sustained Overload Alert"
            return True
        return False

    rt["overload_since_mono"] = None
    if rt.get("tier4_alert_active") and below_clear:
        rt["tier4_alert_active"] = False
        pg.tier4_alert_active = False
        lim_kw = fuse_soft if fuse_soft is not None else (pt_soft or 0.0)
        await _async_deliver_notification(
            coordinator.hass,
            targets,
            title="GridIQ PhaseAssist: Load Back Within Safe Margin",
            message=(
                f"Resolved — tightest phase load has returned to {pg.max_grid_phase_kw:.1f} kW "
                f"(safely below your {lim_kw:.1f} kW soft ceiling)."
            ),
            tag=_PHASE_ASSIST_ALERT_TAG,
        )
    return False


def evaluate_islanded_ev_interlock(
    *,
    is_islanded: bool,
    offgrid_limit_kw: float,
    max_load_phase_kw: float,
    ev_power_kw: float,
    should_charge: bool,
    handshake_active: bool,
    handshake_eligible: bool,
    handshake_low_amps: int = 6,
) -> dict[str, Any]:
    """Handshake-safe Islanded EV Interlock decision (3-case guard)."""
    if not is_islanded:
        return {
            "pause_ev": False,
            "defer_handshake": False,
            "allow_handshake_offgrid": False,
            "request_on_grid": False,
            "reason": "",
        }

    hs_phase_kw = (max(6, int(handshake_low_amps)) * PHASE_ASSIST_NOMINAL_VOLTAGE_V) / 1000.0
    if handshake_active and max_load_phase_kw <= offgrid_limit_kw and ev_power_kw <= (hs_phase_kw * 3.0 + 0.6):
        return {
            "pause_ev": False,
            "defer_handshake": False,
            "allow_handshake_offgrid": True,
            "request_on_grid": False,
            "reason": "Allowing 8s low-power EV plug-in handshake within off-grid headroom.",
        }

    if handshake_eligible and not should_charge:
        if (max_load_phase_kw + hs_phase_kw) <= offgrid_limit_kw:
            return {
                "pause_ev": False,
                "defer_handshake": False,
                "allow_handshake_offgrid": True,
                "request_on_grid": False,
                "reason": "Launching 8s low-power EV plug-in handshake within off-grid headroom.",
            }
        return {
            "pause_ev": False,
            "defer_handshake": True,
            "allow_handshake_offgrid": False,
            "request_on_grid": True,
            "reason": (
                f"Deferring EV plug-in handshake while islanded ({max_load_phase_kw:.1f} + {hs_phase_kw:.1f} kW "
                f"> {offgrid_limit_kw:.1f} kW off-grid limit) — switching On-Grid first."
            ),
        }

    if should_charge or ev_power_kw >= 0.5:
        return {
            "pause_ev": True,
            "defer_handshake": True,
            "allow_handshake_offgrid": False,
            "request_on_grid": True,
            "reason": (
                f"Islanded EV Interlock — pausing EV charger while inverter switches back On-Grid "
                f"(off-grid limit {offgrid_limit_kw:.1f} kW/ph)."
            ),
        }

    return {
        "pause_ev": False,
        "defer_handshake": False,
        "allow_handshake_offgrid": False,
        "request_on_grid": False,
        "reason": "",
    }
