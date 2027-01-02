"""PhaseAssist Tier 1.5 — Smart Sheddable & Opportunistic Dump Loads.

Brand-agnostic, phase-aware load coordination for 1–3 optional controllable Home
Assistant switches (immersion heaters, hot tubs, workshop heaters, dehumidifiers):

1. PhaseAssist Tier 1.5 Emergency Shedding (before Tier 2 EV throttling):
   - Sheds ONLY `shed_only` / `both` loads assigned to an overloaded phase
     (`L1`/`L2`/`L3`) or `all` (3-Phase) in Priority order (1 -> 2 -> 3),
     leaving non-overloaded phases completely untouched.
   - Tracks strict ownership: only restores loads that GridIQ itself shed,
     after a 60-second cooldown and <90% soft-ceiling hysteresis.

2. Auto-Calculated RTE & Wear-Aware Opportunistic Dumping (zero manual sliders):
   - Always dumps on:
     * Negative / plunge import price (<= 0.0 p/kWh)
     * Active Free Energy / Power Up session
     * Genuine Clipped Solar (battery >= 98% and live PV - house > max_export + 0.15 kW)
   - Unclipped full-battery solar (battery >= 98%): automatically computes the
     true stored-energy replacement cost using live/learned inverter efficiency,
     battery DC RTE, and battery wear cost:
         P_stored = (P_offpeak / (eta_inv^2 * eta_batt_dc)) + W_wear
     Dumps ONLY when live export rate <= P_stored (never sacrificing profitable
     export cash).
   - Enforces a 5-minute (300 s) minimum ON/OFF dwell time during dumping to
     protect relays & compressors from passing-cloud chatter.
   - Strict ownership: only turns OFF dump switches that GridIQ turned ON.
   - Zero writes in Shadow Mode or Stop Mode, with clean handback on unload.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import logging
import time
from typing import TYPE_CHECKING, Any

from ..adapters.base import InverterTelemetry
from ..const import (
    CONF_SMART_LOAD1_NAME,
    CONF_SMART_LOAD1_PHASE,
    CONF_SMART_LOAD1_POWER_ENTITY,
    CONF_SMART_LOAD1_POWER_KW,
    CONF_SMART_LOAD1_PRIORITY,
    CONF_SMART_LOAD1_ROLE,
    CONF_SMART_LOAD1_STAGE2_POWER_KW,
    CONF_SMART_LOAD1_STAGE2_SWITCH,
    CONF_SMART_LOAD1_STAGE3_POWER_KW,
    CONF_SMART_LOAD1_STAGE3_SWITCH,
    CONF_SMART_LOAD1_SWITCH,
    SMART_LOAD_STAGED_STEP_DWELL_S,
    CONF_SMART_LOAD2_NAME,
    CONF_SMART_LOAD2_PHASE,
    CONF_SMART_LOAD2_POWER_ENTITY,
    CONF_SMART_LOAD2_POWER_KW,
    CONF_SMART_LOAD2_PRIORITY,
    CONF_SMART_LOAD2_ROLE,
    CONF_SMART_LOAD2_SWITCH,
    CONF_SMART_LOAD3_NAME,
    CONF_SMART_LOAD3_PHASE,
    CONF_SMART_LOAD3_POWER_ENTITY,
    CONF_SMART_LOAD3_POWER_KW,
    CONF_SMART_LOAD3_PRIORITY,
    CONF_SMART_LOAD3_ROLE,
    CONF_SMART_LOAD3_SWITCH,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_INVERTER_EFF,
    DEFAULT_MAX_EXPORT_RATE_KW,
    CONF_DIVERTER_BOOST_ENTITY,
    CONF_DIVERTER_BOOST_TARGET,
    DEFAULT_DIVERTER_BOOST_TARGET,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_ROUND_TRIP_EFF,
    SMART_LOAD_CLIPPED_MARGIN_KW,
    SMART_LOAD_DUMP_MIN_DWELL_S,
    SMART_LOAD_PHASE_ALL,
    SMART_LOAD_ROLE_BOTH,
    SMART_LOAD_ROLE_DUMP,
    SMART_LOAD_ROLE_SHED,
    SMART_LOAD_SHED_CLEAR_RATIO,
    SMART_LOAD_SHED_RESTORE_COOLDOWN_S,
)
from .battery_learner import (
    get_battery_temp_c,
    get_effective_battery_params,
    get_effective_charge_kw,
)
from .decision_timeline import record_decision_event
from .phase_assist import PhaseAssistState

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class SmartLoadSlot:
    """Normalized configuration for one optional controllable smart load."""

    slot_id: str
    name: str
    switch_entity: str
    nominal_kw: float
    power_entity: str | None
    phase: str  # "L1", "L2", "L3", or "all"
    role: str  # "shed_only", "dump_only", or "both"
    priority: int  # 1 (shed/dump first) .. 3
    stages: tuple[tuple[str, float], ...] = ()  # ((switch_eid, kw), ...) for 1–3 staged relays

    @property
    def is_staged(self) -> bool:
        return len(self.stages) > 1

    @property
    def total_staged_kw(self) -> float:
        return round(sum(kw for _, kw in self.stages), 2) if self.stages else self.nominal_kw


def select_staged_relay_mask(
    stage_kws: list[float] | tuple[float, ...],
    available_kw: float,
    current_mask: tuple[bool, ...] | None = None,
    *,
    force_full: bool = False,
) -> tuple[bool, ...]:
    """Select the optimal binary-weighted relay combination (<= available_kw, max kW, min transitions).

    Example: stages [1.0, 2.0] kW -> 0.0 / 1.0 / 2.0 / 3.0 kW; [1.0, 2.0, 4.0] -> 0..7 kW in 1 kW steps.
    """
    n = len(stage_kws)
    if n == 0:
        return ()
    if force_full:
        return tuple(True for _ in range(n))
    avail = max(0.0, float(available_kw))
    cur = current_mask if (current_mask is not None and len(current_mask) == n) else tuple(False for _ in range(n))
    best_mask = tuple(False for _ in range(n))
    best_kw = 0.0
    best_flips = sum(1 for c in cur if c)

    for bits in range(1 << n):
        mask = tuple(bool((bits >> idx) & 1) for idx in range(n))
        tot_kw = sum(float(stage_kws[idx]) for idx in range(n) if mask[idx])
        if tot_kw > avail + 0.05:
            continue
        flips = sum(1 for idx in range(n) if mask[idx] != cur[idx])
        if tot_kw > best_kw + 0.05 or (abs(tot_kw - best_kw) <= 0.05 and flips < best_flips):
            best_mask = mask
            best_kw = tot_kw
            best_flips = flips
    return best_mask


def _get_runtime(coordinator: GridIQCoordinator) -> dict[str, Any]:
    rt = getattr(coordinator, "_smart_loads_runtime", None)
    if not isinstance(rt, dict):
        rt = {
            "owned_dump": {},  # slot_id -> mono_ts turned ON by GridIQ
            "owned_shed": {},  # slot_id -> mono_ts turned OFF by GridIQ
            "last_toggle_mono": {},  # slot_id -> mono_ts of last dump toggle
            "last_actions": {},  # slot_id -> status string
        }
        coordinator._smart_loads_runtime = rt  # type: ignore[attr-defined]
    return rt


def get_configured_smart_loads(config: dict[str, Any]) -> list[SmartLoadSlot]:
    """Extract 0–3 configured smart load slots from merged ConfigEntry data+options."""
    specs = (
        (
            "load1",
            CONF_SMART_LOAD1_NAME,
            CONF_SMART_LOAD1_SWITCH,
            CONF_SMART_LOAD1_POWER_KW,
            CONF_SMART_LOAD1_POWER_ENTITY,
            CONF_SMART_LOAD1_PHASE,
            CONF_SMART_LOAD1_ROLE,
            CONF_SMART_LOAD1_PRIORITY,
            "Smart Load 1",
            1,
        ),
        (
            "load2",
            CONF_SMART_LOAD2_NAME,
            CONF_SMART_LOAD2_SWITCH,
            CONF_SMART_LOAD2_POWER_KW,
            CONF_SMART_LOAD2_POWER_ENTITY,
            CONF_SMART_LOAD2_PHASE,
            CONF_SMART_LOAD2_ROLE,
            CONF_SMART_LOAD2_PRIORITY,
            "Smart Load 2",
            2,
        ),
        (
            "load3",
            CONF_SMART_LOAD3_NAME,
            CONF_SMART_LOAD3_SWITCH,
            CONF_SMART_LOAD3_POWER_KW,
            CONF_SMART_LOAD3_POWER_ENTITY,
            CONF_SMART_LOAD3_PHASE,
            CONF_SMART_LOAD3_ROLE,
            CONF_SMART_LOAD3_PRIORITY,
            "Smart Load 3",
            3,
        ),
    )
    slots: list[SmartLoadSlot] = []
    for sid, k_name, k_sw, k_kw, k_peid, k_ph, k_role, k_pri, def_name, def_pri in specs:
        sw = str(config.get(k_sw) or "").strip()
        if not sw:
            continue
        name = str(config.get(k_name) or "").strip() or def_name
        try:
            nom_kw = max(0.1, float(config.get(k_kw) or 2.0))
        except (TypeError, ValueError):
            nom_kw = 2.0
        peid = str(config.get(k_peid) or "").strip() or None
        raw_ph = str(config.get(k_ph) or SMART_LOAD_PHASE_ALL).strip()
        phase = raw_ph if raw_ph in ("L1", "L2", "L3", SMART_LOAD_PHASE_ALL) else SMART_LOAD_PHASE_ALL
        raw_role = str(config.get(k_role) or SMART_LOAD_ROLE_BOTH).strip().lower()
        role = raw_role if raw_role in (SMART_LOAD_ROLE_SHED, SMART_LOAD_ROLE_DUMP, SMART_LOAD_ROLE_BOTH) else SMART_LOAD_ROLE_BOTH
        try:
            pri = max(1, min(3, int(round(float(config.get(k_pri) or def_pri)))))
        except (TypeError, ValueError):
            pri = def_pri
        stages_list: list[tuple[str, float]] = [(sw, round(nom_kw, 2))]
        if sid == "load1":
            for stg_sw_k, stg_kw_k in (
                (CONF_SMART_LOAD1_STAGE2_SWITCH, CONF_SMART_LOAD1_STAGE2_POWER_KW),
                (CONF_SMART_LOAD1_STAGE3_SWITCH, CONF_SMART_LOAD1_STAGE3_POWER_KW),
            ):
                s_eid = str(config.get(stg_sw_k) or "").strip()
                if s_eid and s_eid not in {x[0] for x in stages_list}:
                    try:
                        s_kw = max(0.1, float(config.get(stg_kw_k) or nom_kw))
                    except (TypeError, ValueError):
                        s_kw = nom_kw
                    stages_list.append((s_eid, round(s_kw, 2)))
        slots.append(
            SmartLoadSlot(
                slot_id=sid,
                name=name,
                switch_entity=sw,
                nominal_kw=round(sum(x[1] for x in stages_list), 2),
                power_entity=peid,
                phase=phase,
                role=role,
                priority=pri,
                stages=tuple(stages_list),
            )
        )
    slots.sort(key=lambda s: (s.priority, s.slot_id))
    return slots


def compute_dump_breakeven_export_p(coordinator: GridIQCoordinator) -> dict[str, float]:
    """Compute true stored-energy replacement cost (p/kWh) using live/learned AC RTE & wear.

    P_stored = (P_offpeak / (eta_inv^2 * eta_batt_dc)) + W_wear
    Unclipped full-battery solar is only diverted to dump loads when live export <= P_stored.
    """
    controls = coordinator.controls
    inv_eff = max(0.75, min(1.0, float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))))
    _, eff_combined_rte = get_effective_battery_params(coordinator)
    # get_effective_battery_params returns combined AC RTE (or learned AC RTE) when learned is active,
    # or falls back to nominal DC RTE * inv_eff^2 if we compute directly from controls when unlearned.
    batt_dc_rte = max(0.70, min(1.0, float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))))
    nominal_ac_rte = inv_eff * inv_eff * batt_dc_rte
    use_learned = bool(controls.get("apply_learned_battery", False))
    learned_rte = coordinator.storage.data.get("battery_learning", {}).get("learned_rte")
    if use_learned and learned_rte is not None:
        try:
            ac_rte = max(0.60, min(0.99, float(learned_rte)))
        except (TypeError, ValueError):
            ac_rte = nominal_ac_rte
    else:
        ac_rte = max(0.60, min(0.99, nominal_ac_rte))

    offpeak_raw = float(controls.get("offpeak_buy_price", DEFAULT_OFFPEAK_BUY_GBP))
    offpeak_p = offpeak_raw * 100.0 if offpeak_raw < 1.5 else offpeak_raw
    wear_raw = float(controls.get("battery_wear_cost", DEFAULT_BATTERY_WEAR_COST_GBP))
    wear_p = wear_raw * 100.0 if wear_raw < 1.0 else wear_raw

    breakeven_p = (max(0.0, offpeak_p) / ac_rte) + max(0.0, wear_p)
    return {
        "offpeak_buy_p": round(offpeak_p, 2),
        "ac_rte_pct": round(ac_rte * 100.0, 1),
        "wear_cost_p": round(wear_p, 2),
        "dump_breakeven_export_p": round(breakeven_p, 2),
    }


_SELECT_OFF_OPTIONS: tuple[str, ...] = ("stopped", "stop", "off", "paused", "disabled")
_SELECT_ON_OPTIONS: tuple[str, ...] = ("normal", "on", "active", "auto", "running", "enabled")


def _read_switch_on(coordinator: GridIQCoordinator, entity_id: str) -> bool | None:
    st = coordinator.hass.states.get(entity_id)
    if st is None:
        return None
    raw = str(st.state).strip().lower()
    if raw in ("unknown", "unavailable", "none", ""):
        return None
    if entity_id.startswith("select."):
        if raw in _SELECT_OFF_OPTIONS:
            return False
        return True
    return raw == "on"


def _read_load_power_kw(coordinator: GridIQCoordinator, slot: SmartLoadSlot) -> float:
    if slot.power_entity:
        st = coordinator.hass.states.get(slot.power_entity)
        if st is not None and str(st.state).strip().lower() not in ("unknown", "unavailable", "none", ""):
            try:
                val = abs(float(st.state))
                unit = str((st.attributes or {}).get("unit_of_measurement") or "").strip().lower()
                if unit == "w":
                    val /= 1000.0
                return round(val, 2)
            except (TypeError, ValueError):
                pass
    return slot.nominal_kw


async def _async_call_switch(coordinator: GridIQCoordinator, entity_id: str, turn_on: bool) -> bool:
    domain = entity_id.split(".", 1)[0]
    if domain == "select":
        if not coordinator.hass.services.has_service("select", "select_option"):
            return False
        st = coordinator.hass.states.get(entity_id)
        opts = [str(o) for o in ((st.attributes or {}).get("options") or [])] if st else []
        prefs = _SELECT_ON_OPTIONS if turn_on else _SELECT_OFF_OPTIONS
        chosen = None
        for want in prefs:
            match = next((o for o in opts if o.strip().lower() == want), None)
            if match is not None:
                chosen = match
                break
        if chosen is None:
            chosen = "Normal" if turn_on else "Stopped"
        try:
            if (
                not turn_on
                and "eddi" in entity_id.lower()
                and coordinator.hass.services.has_service("myenergi", "myenergi_eddi_boost")
            ):
                target_h = str(
                    coordinator.config.get(CONF_DIVERTER_BOOST_TARGET)
                    or DEFAULT_DIVERTER_BOOST_TARGET
                ).strip()
                try:
                    await coordinator.hass.services.async_call(
                        "myenergi",
                        "myenergi_eddi_boost",
                        {"entity_id": entity_id, "target": target_h, "time": 0},
                        blocking=True,
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GridIQ Smart Loads Eddi boost-cancel before shed failed: %s", err)

            await coordinator.hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": entity_id, "option": chosen},
                blocking=True,
            )
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ Smart Loads failed select_option(%s -> %s): %s", entity_id, chosen, err)
            return False

    svc_dom = "input_boolean" if domain == "input_boolean" else "switch"
    svc = "turn_on" if turn_on else "turn_off"
    if not coordinator.hass.services.has_service(svc_dom, svc):
        return False
    try:
        await coordinator.hass.services.async_call(
            svc_dom, svc, {"entity_id": entity_id}, blocking=True
        )
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridIQ Smart Loads failed %s.%s on %s: %s", svc_dom, svc, entity_id, err)
        return False


def is_entity_owned_dump(
    coordinator: GridIQCoordinator, entity_id: str | None
) -> bool:
    """Return True if GridIQ currently owns an active opportunistic dump on entity_id."""
    eid = str(entity_id or "").strip()
    if not eid:
        return False
    rt = _get_runtime(coordinator)
    owned = rt.get("owned_dump") or {}
    if not owned:
        return False
    for slot in get_configured_smart_loads(coordinator.config):
        if slot.switch_entity == eid and slot.slot_id in owned:
            return True
    return False


def is_entity_shed_by_phase_assist(
    coordinator: GridIQCoordinator, entity_id: str | None
) -> bool:
    """Return True if `entity_id` is currently held shed under PhaseAssist Tier 1.5."""
    eid = str(entity_id or "").strip()
    if not eid:
        return False
    rt = _get_runtime(coordinator)
    owned_shed = rt.get("owned_shed") or {}
    if not owned_shed:
        return False
    for slot in get_configured_smart_loads(coordinator.config):
        if slot.switch_entity == eid and slot.slot_id in owned_shed:
            return True
    return False


def _slot_matches_phases(slot: SmartLoadSlot, overloaded_phases: set[str]) -> bool:
    if not overloaded_phases:
        return False
    if slot.phase == SMART_LOAD_PHASE_ALL:
        return True
    return slot.phase in overloaded_phases


async def async_evaluate_smart_loads(
    coordinator: GridIQCoordinator,
    inv_tel: InverterTelemetry,
    pa_state: PhaseAssistState,
    *,
    current_soc_pct: float,
    import_rate_p: float,
    export_rate_p: float,
    free_energy_active: bool = False,
    curtail_threshold_p: float = 0.0,
    pv_curtailment_active: bool = False,
    neg_export_forecast_overflow_kwh: float = 0.0,
    expected_solar_surplus_kw: float = 0.0,
    shadow_active: bool = False,
    dispatcher_enabled: bool = True,
    mono_now: float | None = None,
) -> dict[str, Any]:
    """Run PhaseAssist Tier 1.5 shedding and RTE/wear-aware opportunistic dumping."""
    slots = get_configured_smart_loads(coordinator.config)
    econ = compute_dump_breakeven_export_p(coordinator)
    if not slots:
        res = {
            "configured_count": 0,
            "status": "Not Configured",
            "shed_count": 0,
            "dump_count": 0,
            "shed_power_kw": 0.0,
            "dump_mode_reason": "",
            "loads": [],
            **econ,
        }
        coordinator.data["smart_loads_status"] = "Not Configured"
        coordinator.data["smart_loads_attrs"] = res
        return res

    rt = _get_runtime(coordinator)
    now_m = float(time.monotonic() if mono_now is None else mono_now)
    can_write = bool((not shadow_active) and dispatcher_enabled)

    # 1. Identify which exact phases are overloaded / below clear band under PhaseAssist
    overloaded_phases: set[str] = set()
    unsafe_restore_phases: set[str] = set()
    if pa_state.enabled:
        fuse_lim = pa_state.fuse_soft_phase_kw
        pt_lim = pa_state.passthrough_soft_phase_kw
        if fuse_lim is not None:
            for ph, g_kw in pa_state.grid_phases_kw.items():
                if g_kw > fuse_lim:
                    overloaded_phases.add(ph)
                if g_kw >= fuse_lim * SMART_LOAD_SHED_CLEAR_RATIO:
                    unsafe_restore_phases.add(ph)
        if pt_lim is not None:
            for ph, l_kw in pa_state.load_phases_kw.items():
                if l_kw > pt_lim:
                    overloaded_phases.add(ph)
                if l_kw >= pt_lim * SMART_LOAD_SHED_CLEAR_RATIO:
                    unsafe_restore_phases.add(ph)
        cap_lim = getattr(pa_state, "capacity_limit_kw", None)
        if cap_lim is not None:
            tot_imp = sum(pa_state.grid_phases_kw.values())
            if tot_imp > cap_lim:
                overloaded_phases.update(pa_state.grid_phases_kw.keys() or ("L1",))
            if tot_imp >= cap_lim * SMART_LOAD_SHED_CLEAR_RATIO:
                unsafe_restore_phases.update(pa_state.grid_phases_kw.keys() or ("L1",))

    # 2. Evaluate opportunistic dump opportunity using live PV, battery charge taper & RTE/wear economics
    max_export_kw = max(0.0, float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)))
    pv_kw = max(0.0, float(inv_tel.pv_power_kw))
    home_kw = max(0.0, float(inv_tel.home_power_kw))
    net_pv_surplus_kw = max(0.0, pv_kw - home_kw)
    live_export_kw = max(0.0, -float(inv_tel.grid_power_kw))
    live_import_kw = max(0.0, float(inv_tel.grid_power_kw))

    batt_temp_c, _ = get_battery_temp_c(coordinator)
    curve_absorb_kw = max(0.0, float(get_effective_charge_kw(coordinator, current_soc_pct, batt_temp_c)))
    if inv_tel.bms_max_charge_kw is not None and float(inv_tel.bms_max_charge_kw) >= 0.0:
        max_absorb_kw = min(curve_absorb_kw, float(inv_tel.bms_max_charge_kw))
    else:
        max_absorb_kw = curve_absorb_kw

    cloud_backoff = bool(pv_curtailment_active and live_import_kw > 0.25)
    if cloud_backoff:
        effective_surplus_kw = 0.0
    elif pv_curtailment_active:
        effective_surplus_kw = max(net_pv_surplus_kw, max(0.0, float(expected_solar_surplus_kw)))
    else:
        effective_surplus_kw = net_pv_surplus_kw

    is_plunge = float(import_rate_p) <= 0.0
    is_neg_export = float(export_rate_p) < float(curtail_threshold_p)
    is_neg_export_taper_spill = bool(
        is_neg_export
        and (not cloud_backoff)
        and (effective_surplus_kw > (max_absorb_kw + SMART_LOAD_CLIPPED_MARGIN_KW))
    )
    is_neg_export_live_spill = bool(
        is_neg_export and (not cloud_backoff) and (live_export_kw > SMART_LOAD_CLIPPED_MARGIN_KW)
    )
    is_neg_export_forecast_overflow = bool(
        is_neg_export
        and (not cloud_backoff)
        and float(neg_export_forecast_overflow_kwh) > 0.5
        and effective_surplus_kw > 0.25
    )
    is_clipped_solar = bool(
        current_soc_pct >= 98.0
        and effective_surplus_kw > (max_export_kw + SMART_LOAD_CLIPPED_MARGIN_KW)
    )
    is_econ_solar = bool(
        current_soc_pct >= 98.0
        and float(export_rate_p) <= float(econ["dump_breakeven_export_p"])
    )

    dump_trigger_reason = ""
    if is_plunge:
        dump_trigger_reason = f"Negative/plunge import price ({import_rate_p:.1f}p/kWh)"
    elif free_energy_active:
        dump_trigger_reason = "Active Free Energy / Power Up session"
    elif is_neg_export_taper_spill:
        dump_trigger_reason = (
            f"Negative export ({export_rate_p:.1f}p/kWh) & battery charge taper "
            f"(max absorb {max_absorb_kw:.1f} kW vs {effective_surplus_kw:.1f} kW PV surplus)"
        )
    elif is_neg_export_live_spill:
        dump_trigger_reason = (
            f"Negative export ({export_rate_p:.1f}p/kWh) — soaking {live_export_kw:.1f} kW live grid spill"
        )
    elif is_neg_export_forecast_overflow:
        dump_trigger_reason = (
            f"Negative export ({export_rate_p:.1f}p/kWh) — pre-soaking "
            f"+{float(neg_export_forecast_overflow_kwh):.1f} kWh forecast solar overflow"
        )
    elif is_clipped_solar:
        dump_trigger_reason = (
            f"Clipped solar ({effective_surplus_kw:.1f} kW surplus > {max_export_kw:.1f} kW export cap)"
        )
    elif is_econ_solar:
        dump_trigger_reason = (
            f"Full-battery solar surplus (export {export_rate_p:.1f}p ≤ "
            f"{econ['dump_breakeven_export_p']:.1f}p stored replacement cost)"
        )

    if is_neg_export_taper_spill or is_neg_export_live_spill:
        avail_solar_dump_kw = max(
            live_export_kw,
            max(0.0, effective_surplus_kw - max_absorb_kw),
            effective_surplus_kw if current_soc_pct >= 98.0 else 0.0,
        )
    elif is_clipped_solar and not is_econ_solar:
        avail_solar_dump_kw = max(0.0, effective_surplus_kw - max_export_kw)
    else:
        avail_solar_dump_kw = effective_surplus_kw

    shed_count = 0
    dump_count = 0
    shed_power_kw = 0.0
    load_rows: list[dict[str, Any]] = []

    for slot in slots:
        if slot.is_staged:
            cur_mask = tuple(bool(_read_switch_on(coordinator, eid) is True) for eid, _ in slot.stages)
            stage_kws = [kw for _, kw in slot.stages]
            active_staged_kw = round(sum(kw for (_, kw), on in zip(slot.stages, cur_mask) if on), 2)
            live_kw = _read_load_power_kw(coordinator, slot) if any(cur_mask) else 0.0
            can_shed = slot.role in (SMART_LOAD_ROLE_SHED, SMART_LOAD_ROLE_BOTH)
            can_dump = slot.role in (SMART_LOAD_ROLE_DUMP, SMART_LOAD_ROLE_BOTH)
            is_owned_dump = slot.slot_id in rt["owned_dump"]
            phase_overloaded = _slot_matches_phases(slot, overloaded_phases)
            phase_unsafe_restore = _slot_matches_phases(slot, unsafe_restore_phases)
            last_tog = float(rt["last_toggle_mono"].get(slot.slot_id, -1e9))
            step_dwell_ok = (now_m - last_tog) >= SMART_LOAD_STAGED_STEP_DWELL_S
            state_label = "Idle"
            detail_note = ""

            # Staged Priority A: PhaseAssist single-step shedding (drops highest active stage first!)
            if phase_overloaded and (can_shed or is_owned_dump) and any(cur_mask):
                if can_write:
                    active_idxs = [idx for idx, on in enumerate(cur_mask) if on]
                    drop_idx = max(active_idxs, key=lambda idx: stage_kws[idx])
                    drop_eid, drop_kw = slot.stages[drop_idx]
                    if await _async_call_switch(coordinator, drop_eid, False):
                        new_mask = tuple(False if idx == drop_idx else on for idx, on in enumerate(cur_mask))
                        cur_mask = new_mask
                        active_staged_kw = round(sum(kw for (_, kw), on in zip(slot.stages, cur_mask) if on), 2)
                        rt["last_toggle_mono"][slot.slot_id] = now_m
                        if not any(cur_mask):
                            rt["owned_dump"].pop(slot.slot_id, None)
                        shed_count += 1
                        shed_power_kw += drop_kw
                        state_label = f"Shed Step ({sum(cur_mask)}/{len(slot.stages)} ON)"
                        detail_note = f"Shed stage {drop_idx + 1} ({drop_kw:.1f} kW) on {slot.name} under PhaseAssist."
                else:
                    shed_count += 1
                    state_label = "Would Shed Stage (Shadow/Stopped)"
            # Staged Priority C: Binary-weighted solar / negative-price stepping (0..total_staged_kw)
            elif can_dump and not phase_unsafe_restore:
                solar_only_dump = (not is_plunge) and (not free_energy_active)
                budget_kw = (avail_solar_dump_kw + active_staged_kw) if (solar_only_dump and is_owned_dump) else (avail_solar_dump_kw if solar_only_dump else slot.total_staged_kw)
                if dump_trigger_reason:
                    want_mask = select_staged_relay_mask(
                        stage_kws,
                        budget_kw,
                        cur_mask,
                        force_full=(not solar_only_dump),
                    )
                else:
                    want_mask = tuple(False for _ in slot.stages)

                want_any = any(want_mask)
                if want_mask != cur_mask and (is_owned_dump or want_any):
                    if step_dwell_ok and can_write:
                        changed_any = False
                        for idx, ((eid, _), want_on, was_on) in enumerate(zip(slot.stages, want_mask, cur_mask)):
                            if want_on != was_on:
                                if await _async_call_switch(coordinator, eid, want_on):
                                    changed_any = True
                        if changed_any:
                            cur_mask = want_mask
                            active_staged_kw = round(sum(kw for (_, kw), on in zip(slot.stages, cur_mask) if on), 2)
                            rt["last_toggle_mono"][slot.slot_id] = now_m
                            if any(cur_mask):
                                rt["owned_dump"][slot.slot_id] = now_m
                                dump_count += 1
                                if solar_only_dump:
                                    avail_solar_dump_kw = max(0.0, avail_solar_dump_kw - active_staged_kw)
                                state_label = f"Staged Dump ({active_staged_kw:.1f}/{slot.total_staged_kw:.1f} kW)"
                                detail_note = f"Stepped {slot.name} to {active_staged_kw:.1f} kW ({sum(cur_mask)}/{len(slot.stages)} relays ON)."
                            else:
                                rt["owned_dump"].pop(slot.slot_id, None)
                                state_label = "Idle"
                                detail_note = f"Stepped all stages OFF on {slot.name}."
                    elif not can_write and want_any:
                        state_label = f"Would Step ({sum(kw for kw, on in zip(stage_kws, want_mask) if on):.1f} kW)"
                    else:
                        if any(cur_mask):
                            dump_count += 1
                            state_label = f"Staged Dump ({active_staged_kw:.1f} kW · Dwell)"
                        else:
                            state_label = "Idle (2m Step Dwell)"
                elif any(cur_mask):
                    if is_owned_dump:
                        dump_count += 1
                        state_label = f"Staged Dump ({active_staged_kw:.1f}/{slot.total_staged_kw:.1f} kW)"
                    else:
                        state_label = f"Manual ON ({active_staged_kw:.1f} kW)"
            else:
                state_label = f"Manual ON ({active_staged_kw:.1f} kW)" if any(cur_mask) else "Idle"

            load_rows.append(
                {
                    "slot_id": slot.slot_id,
                    "name": slot.name,
                    "switch_entity": slot.switch_entity,
                    "phase": slot.phase,
                    "role": slot.role,
                    "priority": slot.priority,
                    "nominal_kw": slot.total_staged_kw,
                    "live_kw": live_kw if any(cur_mask) else 0.0,
                    "is_on": any(cur_mask),
                    "is_staged": True,
                    "staged_active_kw": active_staged_kw,
                    "staged_relays_on": sum(1 for x in cur_mask if x),
                    "staged_relays_total": len(slot.stages),
                    "gridiq_owned_dump": slot.slot_id in rt["owned_dump"],
                    "gridiq_owned_shed": slot.slot_id in rt["owned_shed"],
                    "state": state_label,
                    "detail": detail_note,
                }
            )
            continue

        sw_on = _read_switch_on(coordinator, slot.switch_entity)
        live_kw = _read_load_power_kw(coordinator, slot)
        can_shed = slot.role in (SMART_LOAD_ROLE_SHED, SMART_LOAD_ROLE_BOTH)
        can_dump = slot.role in (SMART_LOAD_ROLE_DUMP, SMART_LOAD_ROLE_BOTH)
        is_owned_dump = slot.slot_id in rt["owned_dump"]
        is_owned_shed = slot.slot_id in rt["owned_shed"]
        phase_overloaded = _slot_matches_phases(slot, overloaded_phases)
        phase_unsafe_restore = _slot_matches_phases(slot, unsafe_restore_phases)

        state_label = "Idle"
        detail_note = ""

        # --- PRIORITY A: PhaseAssist Tier 1.5 Shedding (Immediate on overloaded phase) ---
        if phase_overloaded and (can_shed or is_owned_dump):
            if sw_on is True:
                if can_write:
                    st_pre = coordinator.hass.states.get(slot.switch_entity)
                    pre_state_str = str(st_pre.state).strip() if st_pre else ""
                    ok = await _async_call_switch(coordinator, slot.switch_entity, False)
                    if ok:
                        if is_owned_dump:
                            rt["owned_dump"].pop(slot.slot_id, None)
                            rt["last_toggle_mono"][slot.slot_id] = now_m
                        else:
                            rt.setdefault("shed_prev_state", {})[slot.slot_id] = pre_state_str
                            rt["owned_shed"][slot.slot_id] = now_m
                        shed_count += 1
                        shed_power_kw += live_kw
                        state_label = "Shed (Smart Load)"
                        detail_note = (
                            f"Turned off {slot.name} ({live_kw:.1f} kW on {slot.phase}) under PhaseAssist overload protection "
                            f"before EV throttling."
                        )
                        record_decision_event(
                            coordinator,
                            category="loads",
                            title=f"Smart Load Shed: {slot.name} OFF",
                            detail=detail_note,
                            severity="warn",
                            dedupe_key=f"load_{slot.slot_id}",
                            signature=f"shed:{slot.phase}",
                            telemetry={"power_kw": live_kw, "phase": slot.phase},
                        )
                else:
                    state_label = "Would Shed (Shadow/Stopped)"
                    shed_count += 1
            elif is_owned_shed:
                shed_count += 1
                shed_power_kw += slot.nominal_kw
                state_label = "Shed (Smart Load)"

        # --- PRIORITY B: Restore GridIQ-shed load once phase clears + 60s cooldown ---
        elif is_owned_shed:
            shed_since = float(rt["owned_shed"].get(slot.slot_id, 0.0))
            if (not phase_unsafe_restore) and (now_m - shed_since >= SMART_LOAD_SHED_RESTORE_COOLDOWN_S):
                if can_write:
                    from .dhw_engine import is_diverter_export_guard_blocking
                    div_eid = str(coordinator.config.get(CONF_DIVERTER_BOOST_ENTITY) or "").strip()
                    keep_stopped_for_guard = bool(
                        div_eid
                        and slot.switch_entity == div_eid
                        and is_diverter_export_guard_blocking(coordinator)
                    )
                    prev_st = str((rt.get("shed_prev_state") or {}).pop(slot.slot_id, "")).strip().lower()
                    if keep_stopped_for_guard or prev_st in _SELECT_OFF_OPTIONS:
                        rt["owned_shed"].pop(slot.slot_id, None)
                        state_label = "Held Stopped (Export Guard)" if keep_stopped_for_guard else "Restored (Stopped)"
                        detail_note = (
                            f"Released PhaseAssist hold on {slot.name}; kept Stopped by Diverter Export Guard."
                            if keep_stopped_for_guard
                            else f"Released PhaseAssist hold on {slot.name} (was already Stopped before shedding)."
                        )
                    else:
                        ok = await _async_call_switch(coordinator, slot.switch_entity, True)
                        if ok:
                            rt["owned_shed"].pop(slot.slot_id, None)
                            state_label = "Restored"
                            detail_note = f"Restored {slot.name} ON after PhaseAssist {slot.phase} load cleared safely."
                            record_decision_event(
                                coordinator,
                                category="loads",
                                title=f"Smart Load Restore: {slot.name} ON",
                                detail=detail_note,
                                severity="ok",
                                dedupe_key=f"load_{slot.slot_id}",
                                signature="restored",
                            )
                else:
                    state_label = "Shed (Shadow/Stopped)"
                    shed_count += 1
            else:
                shed_count += 1
                shed_power_kw += slot.nominal_kw
                state_label = "Shed (Cooldown)"

        # --- PRIORITY C: Opportunistic Dumping (Zero-Slider Auto Economics + 5-min Dwell) ---
        elif can_dump and not phase_unsafe_restore:
            # Check if enough headroom exists on target phase before dumping
            has_phase_headroom = True
            if pa_state.enabled and pa_state.fuse_soft_phase_kw is not None:
                add_per_ph = (slot.nominal_kw / 3.0) if (slot.phase == SMART_LOAD_PHASE_ALL and coordinator.is_three_phase) else slot.nominal_kw
                check_phs = list(pa_state.grid_phases_kw.keys()) if slot.phase == SMART_LOAD_PHASE_ALL else [slot.phase]
                for ph in check_phs:
                    cur_g = pa_state.grid_phases_kw.get(ph, 0.0)
                    if (cur_g + add_per_ph) > pa_state.fuse_soft_phase_kw * 0.95:
                        has_phase_headroom = False
                        break

            # Solar surplus check only applies when dumping due to solar (not plunge/free energy)
            solar_only_dump = (not is_plunge) and (not free_energy_active)
            enough_energy = (not solar_only_dump) or (
                is_owned_dump and avail_solar_dump_kw + live_kw >= slot.nominal_kw * 0.5
            ) or (avail_solar_dump_kw >= slot.nominal_kw * 0.6)

            want_dump = bool(dump_trigger_reason and has_phase_headroom and enough_energy)
            last_tog = float(rt["last_toggle_mono"].get(slot.slot_id, -1e9))
            dwell_ok = (now_m - last_tog) >= SMART_LOAD_DUMP_MIN_DWELL_S

            if want_dump:
                if sw_on is False:
                    if dwell_ok and can_write:
                        ok = await _async_call_switch(coordinator, slot.switch_entity, True)
                        if ok:
                            rt["owned_dump"][slot.slot_id] = now_m
                            rt["last_toggle_mono"][slot.slot_id] = now_m
                            dump_count += 1
                            if solar_only_dump:
                                avail_solar_dump_kw = max(0.0, avail_solar_dump_kw - slot.nominal_kw)
                            state_label = "Dumping (ON)"
                            detail_note = f"Turned {slot.name} ON ({slot.nominal_kw:.1f} kW) — {dump_trigger_reason}."
                            record_decision_event(
                                coordinator,
                                category="loads",
                                title=f"Dump Load ON: {slot.name}",
                                detail=detail_note,
                                severity="ok",
                                dedupe_key=f"load_{slot.slot_id}",
                                signature=f"dump_on:{dump_trigger_reason[:24]}",
                                telemetry={"power_kw": slot.nominal_kw, "export_p": round(export_rate_p, 1)},
                            )
                    elif not can_write:
                        state_label = "Would Dump (Shadow/Stopped)"
                    else:
                        state_label = "Idle (5m Dwell)"
                elif is_owned_dump:
                    dump_count += 1
                    state_label = "Dumping (ON)"
                else:
                    # User manually turned it ON — leave it strictly alone!
                    state_label = "Manual ON"
            else:
                # Stop ONLY loads that GridIQ turned ON for dumping (respecting 5-min minimum ON dwell)
                if is_owned_dump:
                    if sw_on is True:
                        if dwell_ok and can_write:
                            ok = await _async_call_switch(coordinator, slot.switch_entity, False)
                            if ok:
                                rt["owned_dump"].pop(slot.slot_id, None)
                                rt["last_toggle_mono"][slot.slot_id] = now_m
                                state_label = "Idle"
                                off_cause = (
                                    f"cloud cover / grid import ({live_import_kw:.1f} kW) during PV curtailment"
                                    if cloud_backoff
                                    else (
                                        f"export rate recovered ({export_rate_p:.1f}p/kWh) or surplus cleared"
                                        if not is_neg_export
                                        else "solar surplus fell below load threshold"
                                    )
                                )
                                detail_note = f"Turned {slot.name} OFF — {off_cause}."
                                record_decision_event(
                                    coordinator,
                                    category="loads",
                                    title=f"Dump Load OFF: {slot.name}",
                                    detail=detail_note,
                                    severity="info",
                                    dedupe_key=f"load_{slot.slot_id}",
                                    signature="dump_off",
                                )
                        else:
                            dump_count += 1
                            state_label = "Dumping (Min Dwell)"
                    else:
                        # User manually turned off our dump load — relinquish ownership cleanly
                        rt["owned_dump"].pop(slot.slot_id, None)
                        state_label = "Idle"
                else:
                    state_label = "Manual ON" if sw_on is True else "Idle"
        else:
            state_label = "Manual ON" if sw_on is True else "Idle"

        load_rows.append(
            {
                "slot_id": slot.slot_id,
                "name": slot.name,
                "switch_entity": slot.switch_entity,
                "phase": slot.phase,
                "role": slot.role,
                "priority": slot.priority,
                "nominal_kw": slot.nominal_kw,
                "live_kw": live_kw if sw_on else 0.0,
                "is_on": bool(sw_on),
                "gridiq_owned_dump": slot.slot_id in rt["owned_dump"],
                "gridiq_owned_shed": slot.slot_id in rt["owned_shed"],
                "state": state_label,
                "detail": detail_note,
            }
        )

    if shed_count > 0:
        overall = f"Shedding ({shed_count} load{'s' if shed_count != 1 else ''})"
    elif dump_count > 0:
        overall = f"Dumping ({dump_count} load{'s' if dump_count != 1 else ''})"
    else:
        overall = f"Standby ({len(slots)} load{'s' if len(slots) != 1 else ''})"

    payload = {
        "configured_count": len(slots),
        "status": overall,
        "shed_count": shed_count,
        "dump_count": dump_count,
        "shed_power_kw": round(shed_power_kw, 2),
        "dump_mode_reason": dump_trigger_reason,
        "overloaded_phases": sorted(overloaded_phases),
        "loads": load_rows,
        "battery_max_absorb_kw": round(max_absorb_kw, 2),
        "pv_curtailment_active": bool(pv_curtailment_active),
        "neg_export_forecast_overflow_kwh": round(float(neg_export_forecast_overflow_kwh), 2),
        **econ,
    }
    coordinator.data["smart_loads_status"] = overall
    coordinator.data["smart_loads_attrs"] = payload
    return payload


async def async_handback_smart_loads(
    coordinator: GridIQCoordinator, *, reason: str = "GridIQ unloaded"
) -> int:
    """Cleanly release any GridIQ-owned smart loads on unload/stop (turns off GridIQ dumps, restores GridIQ sheds)."""
    slots = {s.slot_id: s for s in get_configured_smart_loads(coordinator.config)}
    rt = _get_runtime(coordinator)
    changed = 0

    for sid in list(rt["owned_dump"].keys()):
        slot = slots.get(sid)
        rt["owned_dump"].pop(sid, None)
        if slot:
            for eid, _ in (slot.stages or ((slot.switch_entity, slot.nominal_kw),)):
                if _read_switch_on(coordinator, eid) is True:
                    if await _async_call_switch(coordinator, eid, False):
                        changed += 1
            if changed > 0:
                record_decision_event(
                    coordinator,
                    category="loads",
                    title=f"Handback: {slot.name} OFF",
                    detail=f"Turned off GridIQ-dumped load ({reason}).",
                    severity="info",
                )

    for sid in list(rt["owned_shed"].keys()):
        slot = slots.get(sid)
        rt["owned_shed"].pop(sid, None)
        if slot and _read_switch_on(coordinator, slot.switch_entity) is False:
            if await _async_call_switch(coordinator, slot.switch_entity, True):
                changed += 1
                record_decision_event(
                    coordinator,
                    category="loads",
                    title=f"Handback: {slot.name} Restored ON",
                    detail=f"Restored GridIQ-shed load ({reason}).",
                    severity="info",
                )

    return changed
