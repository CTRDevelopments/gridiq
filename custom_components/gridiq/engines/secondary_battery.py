"""Universal 1+1 Secondary Battery / Supplemental Inverter Coordinator.

Coordinates a Primary Inverter (grid balancer) alongside an optional Secondary Battery /
Supplemental AC-Coupled Inverter (using any of GridIQ's 16 existing inverter adapters)
under a single shared grid target:

- Composite Virtual Pack: Aggregates capacities, kWh-weighted SoC, live battery power,
  and optional Secondary PV power so the 48-hour schedule, Household Load Forecaster,
  Billing, Savings Ledger, and PhaseAssist stay accurate without 2D DP slowdown.
- Zero-Circulation Bus Sign-Lock: Guarantees Secondary can NEVER charge while Primary
  is discharging (or vice versa), preventing battery-to-battery circulation losses.
- Idle Tare Sleep & Priority Merit Order: Keeps Secondary asleep in HOLD (0 W) during
  low loads to avoid 50-100 W continuous inverter standby losses and dual-CT hunting,
  waking it for peak assist, parallel DNO export, tight off-peak charging, or when
  Primary reaches its SoC limits.
- Islanding / Outage & Offline Safety: Automatically parks Secondary at HOLD (0 W)
  whenever Primary is islanded or during a Grid Power Outage, and sheds cleanly when
  Secondary goes offline.
- Independent 3-Way Baseline Capture & Verified Restore: Captures and restores
  Secondary's own pre-control work mode, min SoC, and power limits on Stop / Shadow
  Mode / Unload without touching Primary's baseline.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..adapters.base import (
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
)
from ..adapters.discovery import read_float, read_str
from ..adapters.registry import get_inverter_adapter
from ..const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_ENABLE_SECONDARY_BATTERY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_INVERTER_BACKEND,
    CONF_INVERT_BATTERY_POWER,
    CONF_ANKER_POWER_SETPOINT_ENTITY,
    CONF_MIN_SOC_ENTITY,
    CONF_PLUGIN_CONTROL_ENABLE_ENTITY,
    CONF_PLUGIN_POWER_SETPOINT_ENTITY,
    CONF_PV_POWER,
    CONF_SEC_BATTERY_CAPACITY_KWH,
    CONF_SEC_BATTERY_NAME,
    CONF_SEC_BATTERY_POWER,
    CONF_SEC_BATTERY_SOC,
    CONF_SEC_CHARGE_LIMIT_ENTITY,
    CONF_SEC_DISCHARGE_LIMIT_ENTITY,
    CONF_SEC_EFFICIENCY_PCT,
    CONF_SEC_FORCE_CHARGE_SWITCH,
    CONF_SEC_CONTROL_ENABLE_ENTITY,
    CONF_SEC_FORCE_DISCHARGE_SWITCH,
    CONF_SEC_INVERTER_BACKEND,
    CONF_SEC_POWER_SETPOINT_ENTITY,
    CONF_SEC_INVERT_BATTERY_POWER,
    CONF_SEC_MAX_CHARGE_KW,
    CONF_SEC_MAX_DISCHARGE_KW,
    CONF_SEC_MAX_SOC_PCT,
    CONF_SEC_MIN_SOC_ENTITY,
    CONF_SEC_MIN_SOC_PCT,
    CONF_SEC_PRIORITY_MODE,
    CONF_SEC_PV_POWER,
    CONF_SEC_WAKE_THRESHOLD_KW,
    CONF_SEC_WIRING_POSITION,
    CONF_SEC_WORK_MODE_ENTITY,
    CONF_WORK_MODE_ENTITY,
    DEFAULT_SEC_BATTERY_CAPACITY_KWH,
    DEFAULT_SEC_BATTERY_NAME,
    DEFAULT_SEC_EFFICIENCY_PCT,
    DEFAULT_SEC_MAX_CHARGE_KW,
    DEFAULT_SEC_MAX_DISCHARGE_KW,
    DEFAULT_SEC_MAX_SOC_PCT,
    DEFAULT_SEC_MIN_SOC_PCT,
    DEFAULT_SEC_PRIORITY_MODE,
    DEFAULT_SEC_WAKE_THRESHOLD_KW,
    DEFAULT_SEC_WIRING_POSITION,
    INVERTER_BACKEND_GENERIC,
    SEC_PRIORITY_BALANCED_SOC,
    SEC_PRIORITY_HIGHEST_EFF,
    SEC_PRIORITY_PRIMARY_FIRST,
    SEC_WIRING_AC_OUT,
)
from .inverter_adapter import (
    _read_avail_state_str,
    reconcile_baseline_field,
    sanitize_baseline_work_mode,
)
from .load_forecaster import get_shadow_mode_status

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class SecondaryBatteryTelemetry:
    """Normalized live telemetry snapshot for the optional Secondary Battery."""

    enabled: bool = False
    online: bool = False
    name: str = DEFAULT_SEC_BATTERY_NAME
    backend_id: str = INVERTER_BACKEND_GENERIC
    soc_pct: float | None = None
    battery_power_kw: float = 0.0
    pv_power_kw: float = 0.0
    capacity_kwh: float = DEFAULT_SEC_BATTERY_CAPACITY_KWH
    max_charge_kw: float = DEFAULT_SEC_MAX_CHARGE_KW
    max_discharge_kw: float = DEFAULT_SEC_MAX_DISCHARGE_KW
    min_soc_pct: float = DEFAULT_SEC_MIN_SOC_PCT
    max_soc_pct: float = DEFAULT_SEC_MAX_SOC_PCT
    efficiency_pct: float = DEFAULT_SEC_EFFICIENCY_PCT
    priority_mode: str = DEFAULT_SEC_PRIORITY_MODE
    wake_threshold_kw: float = DEFAULT_SEC_WAKE_THRESHOLD_KW
    wiring_position: str = DEFAULT_SEC_WIRING_POSITION


def is_secondary_battery_enabled(config: dict[str, Any] | None) -> bool:
    """Return True when the optional 1+1 Secondary Battery slot is enabled."""
    if not isinstance(config, dict):
        return False
    return bool(config.get(CONF_ENABLE_SECONDARY_BATTERY, False))


def build_secondary_adapter_config(config: dict[str, Any]) -> dict[str, Any]:
    """Map `sec_*` config keys into a standard virtual inverter config dict for any of GridIQ's 16 adapters."""
    backend = str(config.get(CONF_SEC_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC).strip()
    mapped: dict[str, Any] = {
        CONF_INVERTER_BACKEND: backend,
        CONF_INVERT_BATTERY_POWER: bool(config.get(CONF_SEC_INVERT_BATTERY_POWER, False)),
    }
    key_pairs = (
        (CONF_SEC_BATTERY_SOC, CONF_BATTERY_SOC),
        (CONF_SEC_BATTERY_POWER, CONF_BATTERY_POWER),
        (CONF_SEC_PV_POWER, CONF_PV_POWER),
        (CONF_SEC_WORK_MODE_ENTITY, CONF_WORK_MODE_ENTITY),
        (CONF_SEC_MIN_SOC_ENTITY, CONF_MIN_SOC_ENTITY),
        (CONF_SEC_CHARGE_LIMIT_ENTITY, CONF_CHARGE_POWER_LIMIT_ENTITY),
        (CONF_SEC_DISCHARGE_LIMIT_ENTITY, CONF_DISCHARGE_POWER_LIMIT_ENTITY),
        (CONF_SEC_FORCE_CHARGE_SWITCH, CONF_FORCE_CHARGE_SWITCH_ENTITY),
        (CONF_SEC_FORCE_DISCHARGE_SWITCH, CONF_FORCE_DISCHARGE_SWITCH_ENTITY),
        (CONF_SEC_CONTROL_ENABLE_ENTITY, CONF_PLUGIN_CONTROL_ENABLE_ENTITY),
        (CONF_SEC_POWER_SETPOINT_ENTITY, CONF_PLUGIN_POWER_SETPOINT_ENTITY),
    )
    for sec_k, std_k in key_pairs:
        val = config.get(sec_k)
        if val:
            mapped[std_k] = val
    if config.get(CONF_SEC_POWER_SETPOINT_ENTITY):
        mapped[CONF_ANKER_POWER_SETPOINT_ENTITY] = config[CONF_SEC_POWER_SETPOINT_ENTITY]
    return mapped


def discover_secondary_battery_entities(hass: HomeAssistant, backend_id: str) -> dict[str, Any]:
    """Run zero-touch discovery for a chosen Secondary Battery adapter and map into `sec_*` keys."""
    adapter = get_inverter_adapter(backend_id)
    raw = adapter.discover(hass) or {}
    out: dict[str, Any] = {}
    rev_map = (
        (CONF_BATTERY_SOC, CONF_SEC_BATTERY_SOC),
        (CONF_BATTERY_POWER, CONF_SEC_BATTERY_POWER),
        (CONF_PV_POWER, CONF_SEC_PV_POWER),
        (CONF_WORK_MODE_ENTITY, CONF_SEC_WORK_MODE_ENTITY),
        (CONF_MIN_SOC_ENTITY, CONF_SEC_MIN_SOC_ENTITY),
        (CONF_CHARGE_POWER_LIMIT_ENTITY, CONF_SEC_CHARGE_LIMIT_ENTITY),
        (CONF_DISCHARGE_POWER_LIMIT_ENTITY, CONF_SEC_DISCHARGE_LIMIT_ENTITY),
        (CONF_FORCE_CHARGE_SWITCH_ENTITY, CONF_SEC_FORCE_CHARGE_SWITCH),
        (CONF_FORCE_DISCHARGE_SWITCH_ENTITY, CONF_SEC_FORCE_DISCHARGE_SWITCH),
        (CONF_PLUGIN_CONTROL_ENABLE_ENTITY, CONF_SEC_CONTROL_ENABLE_ENTITY),
        (CONF_PLUGIN_POWER_SETPOINT_ENTITY, CONF_SEC_POWER_SETPOINT_ENTITY),
        (CONF_ANKER_POWER_SETPOINT_ENTITY, CONF_SEC_POWER_SETPOINT_ENTITY),
    )
    for src_k, dst_k in rev_map:
        if raw.get(src_k) and dst_k not in out:
            out[dst_k] = raw[src_k]
    return out


def _read_kw_entity(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Read a power entity in kW (auto-scaling W -> kW)."""
    if not entity_id:
        return None
    st = hass.states.get(str(entity_id))
    if st is None or str(st.state).strip().lower() in ("unknown", "unavailable", "none", ""):
        return None
    try:
        val = float(st.state)
    except (TypeError, ValueError):
        return None
    unit = str((st.attributes or {}).get("unit_of_measurement") or "").strip().lower()
    if unit == "w":
        return val / 1000.0
    if unit == "kw":
        return val
    return val / 1000.0 if abs(val) > 50.0 else val


def read_secondary_battery_telemetry(coordinator: GridIQCoordinator) -> SecondaryBatteryTelemetry:
    """Read normalized live telemetry for the Secondary Battery (returns disabled snapshot when off)."""
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    if not is_secondary_battery_enabled(cfg):
        return SecondaryBatteryTelemetry(enabled=False)

    hass = coordinator.hass
    backend = str(cfg.get(CONF_SEC_INVERTER_BACKEND) or INVERTER_BACKEND_GENERIC).strip()
    soc_eid = str(cfg.get(CONF_SEC_BATTERY_SOC) or "").strip()
    pwr_eid = str(cfg.get(CONF_SEC_BATTERY_POWER) or "").strip()
    pv_eid = str(cfg.get(CONF_SEC_PV_POWER) or "").strip()

    soc_val = read_float(hass, soc_eid) if soc_eid else None
    if soc_val is not None and not (0.0 <= soc_val <= 100.0):
        soc_val = None

    pwr_kw = _read_kw_entity(hass, pwr_eid) if pwr_eid else None
    if pwr_kw is not None and bool(cfg.get(CONF_SEC_INVERT_BATTERY_POWER, False)):
        pwr_kw = -pwr_kw

    pv_kw = _read_kw_entity(hass, pv_eid) if pv_eid else 0.0
    pv_kw = max(0.0, float(pv_kw or 0.0))

    online = (soc_val is not None) if soc_eid else (pwr_kw is not None if pwr_eid else False)

    return SecondaryBatteryTelemetry(
        enabled=True,
        online=online,
        name=str(cfg.get(CONF_SEC_BATTERY_NAME) or DEFAULT_SEC_BATTERY_NAME).strip() or DEFAULT_SEC_BATTERY_NAME,
        backend_id=backend,
        soc_pct=round(float(soc_val), 1) if soc_val is not None else None,
        battery_power_kw=round(float(pwr_kw or 0.0), 3),
        pv_power_kw=round(pv_kw, 3),
        capacity_kwh=max(0.5, float(cfg.get(CONF_SEC_BATTERY_CAPACITY_KWH, DEFAULT_SEC_BATTERY_CAPACITY_KWH) or DEFAULT_SEC_BATTERY_CAPACITY_KWH)),
        max_charge_kw=max(0.1, float(cfg.get(CONF_SEC_MAX_CHARGE_KW, DEFAULT_SEC_MAX_CHARGE_KW) or DEFAULT_SEC_MAX_CHARGE_KW)),
        max_discharge_kw=max(0.1, float(cfg.get(CONF_SEC_MAX_DISCHARGE_KW, DEFAULT_SEC_MAX_DISCHARGE_KW) or DEFAULT_SEC_MAX_DISCHARGE_KW)),
        min_soc_pct=max(1.0, min(90.0, float(cfg.get(CONF_SEC_MIN_SOC_PCT, DEFAULT_SEC_MIN_SOC_PCT) or DEFAULT_SEC_MIN_SOC_PCT))),
        max_soc_pct=max(50.0, min(100.0, float(cfg.get(CONF_SEC_MAX_SOC_PCT, DEFAULT_SEC_MAX_SOC_PCT) or DEFAULT_SEC_MAX_SOC_PCT))),
        efficiency_pct=max(60.0, min(99.0, float(cfg.get(CONF_SEC_EFFICIENCY_PCT, DEFAULT_SEC_EFFICIENCY_PCT) or DEFAULT_SEC_EFFICIENCY_PCT))),
        priority_mode=str(cfg.get(CONF_SEC_PRIORITY_MODE) or DEFAULT_SEC_PRIORITY_MODE).strip().lower(),
        wake_threshold_kw=max(0.0, float(cfg.get(CONF_SEC_WAKE_THRESHOLD_KW, DEFAULT_SEC_WAKE_THRESHOLD_KW) or 0.0)),
        wiring_position=str(cfg.get(CONF_SEC_WIRING_POSITION) or DEFAULT_SEC_WIRING_POSITION).strip().lower(),
    )


def get_composite_battery_params(
    coordinator: GridIQCoordinator,
    *,
    primary_cap_kwh: float,
    primary_soc_pct: float | None,
    primary_max_charge_kw: float,
    primary_max_export_kw: float,
    primary_inv_ac_kw: float | None,
    primary_floor_pct: float,
) -> dict[str, Any]:
    """Return composite 1+1 virtual pack parameters for the 48-hour schedule when Secondary is enabled."""
    sec = read_secondary_battery_telemetry(coordinator)
    if not sec.enabled or not sec.online:
        return {
            "enabled": sec.enabled,
            "online": sec.online,
            "total_cap_kwh": primary_cap_kwh,
            "composite_soc_pct": primary_soc_pct,
            "total_max_charge_kw": primary_max_charge_kw,
            "total_max_export_kw": primary_max_export_kw,
            "total_inv_ac_kw": primary_inv_ac_kw,
            "composite_floor_pct": primary_floor_pct,
            "secondary": sec,
        }

    cap1 = max(0.5, float(primary_cap_kwh))
    cap2 = max(0.5, float(sec.capacity_kwh))
    total_cap = round(cap1 + cap2, 2)

    if primary_soc_pct is not None and sec.soc_pct is not None:
        comp_soc: float | None = round(((cap1 * float(primary_soc_pct)) + (cap2 * float(sec.soc_pct))) / total_cap, 1)
    else:
        comp_soc = primary_soc_pct

    total_chg = round(max(0.1, float(primary_max_charge_kw)) + sec.max_charge_kw, 2)
    total_inv_ac = (
        round(float(primary_inv_ac_kw) + sec.max_discharge_kw, 2)
        if primary_inv_ac_kw is not None
        else None
    )
    comp_floor = round(
        ((cap1 * float(primary_floor_pct)) + (cap2 * float(sec.min_soc_pct))) / total_cap,
        1,
    )

    return {
        "enabled": True,
        "online": True,
        "total_cap_kwh": total_cap,
        "composite_soc_pct": comp_soc,
        "total_max_charge_kw": total_chg,
        "total_max_export_kw": primary_max_export_kw,
        "total_inv_ac_kw": total_inv_ac,
        "composite_floor_pct": comp_floor,
        "secondary": sec,
    }


def compute_dual_battery_split(
    *,
    primary_intent: InverterIntent,
    primary_soc_pct: float | None,
    primary_eff_pct: float,
    primary_max_charge_kw: float,
    primary_max_discharge_kw: float,
    primary_floor_pct: float,
    net_home_demand_kw: float,
    secondary: SecondaryBatteryTelemetry,
    is_islanded: bool = False,
    grid_outage_active: bool = False,
) -> tuple[InverterIntent, InverterIntent | None, dict[str, Any]]:
    """Split a shared GridIQ target cleanly across Primary and Secondary with ZERO battery-to-battery circulation."""
    if not secondary.enabled:
        return primary_intent, None, {"enabled": False}

    base_meta: dict[str, Any] = {
        "enabled": True,
        "online": secondary.online,
        "name": secondary.name,
        "backend_id": secondary.backend_id,
        "soc_pct": secondary.soc_pct,
        "battery_power_kw": secondary.battery_power_kw,
        "pv_power_kw": secondary.pv_power_kw,
        "capacity_kwh": secondary.capacity_kwh,
        "priority_mode": secondary.priority_mode,
        "wiring_position": secondary.wiring_position,
        "role_status": "Offline",
        "allocated_kw": 0.0,
        "bus_direction": "idle",
    }

    if not secondary.online:
        base_meta["role_status"] = "Offline (Primary covering)"
        return primary_intent, None, base_meta

    if is_islanded or grid_outage_active:
        why = (
            "Primary off-grid / grid outage — parking Secondary at 0 W Hold to protect backup bus."
            if secondary.wiring_position == SEC_WIRING_AC_OUT
            else "Grid outage / islanding active — parking Secondary at 0 W Hold."
        )
        sec_intent = InverterIntent(
            intent=InverterIntentType.HOLD_BATTERY,
            target_power_kw=0.0,
            reason=why,
        )
        base_meta["role_status"] = "Parked (0 W · Island/Outage Guard)"
        base_meta["bus_direction"] = "hold"
        return primary_intent, sec_intent, base_meta

    p_soc = float(primary_soc_pct) if primary_soc_pct is not None else 50.0
    s_soc = float(secondary.soc_pct) if secondary.soc_pct is not None else 50.0
    p_can_dis = p_soc > (float(primary_floor_pct) + 1.0)
    s_can_dis = s_soc > (secondary.min_soc_pct + 1.0)
    s_can_chg = s_soc < (secondary.max_soc_pct - 1.0)

    if primary_intent.intent == InverterIntentType.SAFE_PARK:
        base_meta["role_status"] = "Restoring"
        return primary_intent, None, base_meta

    if primary_intent.intent == InverterIntentType.HOLD_BATTERY:
        sec_intent = InverterIntent(
            intent=InverterIntentType.HOLD_BATTERY,
            target_power_kw=0.0,
            reason="Shared Hold — Secondary sleeping at 0 W.",
        )
        base_meta["role_status"] = "Sleeping (0 W · Hold)"
        base_meta["bus_direction"] = "hold"
        return primary_intent, sec_intent, base_meta

    if primary_intent.intent == InverterIntentType.FORCE_CHARGE:
        total_req_kw = (
            abs(float(primary_intent.target_power_kw))
            if primary_intent.target_power_kw is not None and primary_intent.target_power_kw > 0.0
            else (primary_max_charge_kw + secondary.max_charge_kw)
        )
        if not s_can_chg:
            sec_intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=0.0,
                reason=f"Secondary reached max SoC ({secondary.max_soc_pct:.0f}%) — sleeping at 0 W.",
            )
            base_meta["role_status"] = "Full (Sleeping 0 W)"
            base_meta["bus_direction"] = "charge"
            return primary_intent, sec_intent, base_meta

        sec_first = (
            secondary.priority_mode == SEC_PRIORITY_HIGHEST_EFF
            and secondary.efficiency_pct > float(primary_eff_pct) + 1.0
        )
        if sec_first:
            sec_kw = min(secondary.max_charge_kw, total_req_kw)
            prim_kw = max(0.0, min(primary_max_charge_kw, total_req_kw - sec_kw))
        elif secondary.priority_mode == SEC_PRIORITY_BALANCED_SOC:
            cap_sum = max(0.5, primary_max_charge_kw + secondary.max_charge_kw)
            sec_share = secondary.max_charge_kw / cap_sum
            sec_kw = min(secondary.max_charge_kw, round(total_req_kw * sec_share, 2))
            prim_kw = min(primary_max_charge_kw, round(max(0.0, total_req_kw - sec_kw), 2))
        else:
            if p_soc >= 95.0:
                prim_kw = min(primary_max_charge_kw, max(0.0, total_req_kw - secondary.max_charge_kw))
                sec_kw = min(secondary.max_charge_kw, total_req_kw)
            else:
                prim_kw = min(primary_max_charge_kw, total_req_kw)
                overflow = max(0.0, total_req_kw - prim_kw)
                sec_kw = min(secondary.max_charge_kw, overflow) if overflow >= 0.4 else (
                    min(secondary.max_charge_kw, total_req_kw) if primary_intent.target_power_kw is None else 0.0
                )

        if sec_kw < 0.4:
            sec_intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=0.0,
                reason="Primary covers charge target — Secondary sleeping at 0 W.",
            )
            base_meta["role_status"] = "Sleeping (0 W · Primary Charging)"
            base_meta["bus_direction"] = "charge"
            return primary_intent, sec_intent, base_meta

        sec_intent = InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=round(sec_kw, 2),
            target_soc_pct=secondary.max_soc_pct,
            max_charge_rate_kw=secondary.max_charge_kw,
            reason=f"Parallel cheap charge ({sec_kw:.2f} kW, shared bus sign-locked).",
        )
        base_meta["role_status"] = f"Charging ({sec_kw:.1f} kW)"
        base_meta["allocated_kw"] = round(sec_kw, 2)
        base_meta["bus_direction"] = "charge"
        return primary_intent, sec_intent, base_meta

    if primary_intent.intent == InverterIntentType.FORCE_EXPORT:
        total_exp_kw = (
            abs(float(primary_intent.target_power_kw))
            if primary_intent.target_power_kw is not None and primary_intent.target_power_kw > 0.0
            else float(primary_intent.max_export_rate_kw or primary_max_discharge_kw)
        )
        if not s_can_dis:
            sec_intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=0.0,
                reason=f"Secondary at floor ({secondary.min_soc_pct:.0f}%) — sleeping at 0 W.",
            )
            base_meta["role_status"] = "At Reserve (0 W)"
            base_meta["bus_direction"] = "discharge"
            return primary_intent, sec_intent, base_meta

        sec_first = (
            secondary.priority_mode == SEC_PRIORITY_HIGHEST_EFF
            and secondary.efficiency_pct > float(primary_eff_pct) + 1.0
        )
        if not p_can_dis or sec_first:
            sec_kw = min(secondary.max_discharge_kw, total_exp_kw)
            prim_kw = max(0.0, min(primary_max_discharge_kw, total_exp_kw - sec_kw))
        elif secondary.priority_mode == SEC_PRIORITY_BALANCED_SOC:
            cap_sum = max(0.5, primary_max_discharge_kw + secondary.max_discharge_kw)
            sec_kw = min(secondary.max_discharge_kw, round(total_exp_kw * (secondary.max_discharge_kw / cap_sum), 2))
            prim_kw = min(primary_max_discharge_kw, round(max(0.0, total_exp_kw - sec_kw), 2))
        else:
            prim_kw = min(primary_max_discharge_kw, total_exp_kw)
            overflow = max(0.0, total_exp_kw - prim_kw)
            sec_kw = min(secondary.max_discharge_kw, overflow) if overflow >= 0.4 else 0.0

        if sec_kw < 0.4:
            sec_intent = InverterIntent(
                intent=InverterIntentType.HOLD_BATTERY,
                target_power_kw=0.0,
                reason="Primary covers full export target — Secondary sleeping at 0 W.",
            )
            base_meta["role_status"] = "Sleeping (0 W · Primary Exporting)"
            base_meta["bus_direction"] = "discharge"
            return primary_intent, sec_intent, base_meta

        sec_intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=round(sec_kw, 2),
            target_soc_pct=secondary.min_soc_pct,
            max_export_rate_kw=secondary.max_discharge_kw,
            reason=f"Parallel export boost ({sec_kw:.2f} kW within shared DNO cap).",
        )
        adj_primary = InverterIntent(
            intent=primary_intent.intent,
            target_power_kw=round(max(0.0, prim_kw), 2),
            target_soc_pct=primary_intent.target_soc_pct,
            max_charge_rate_kw=primary_intent.max_charge_rate_kw,
            max_export_rate_kw=primary_intent.max_export_rate_kw,
            restore_charge_limit=primary_intent.restore_charge_limit,
            restore_discharge_limit=primary_intent.restore_discharge_limit,
            restore_export_limit=primary_intent.restore_export_limit,
            restore_work_mode=primary_intent.restore_work_mode,
            restore_extras=primary_intent.restore_extras,
            pv_curtailment_active=primary_intent.pv_curtailment_active,
            reason=primary_intent.reason,
            verify_after_write=primary_intent.verify_after_write,
        )
        base_meta["role_status"] = f"Exporting ({sec_kw:.1f} kW)"
        base_meta["allocated_kw"] = round(-sec_kw, 2)
        base_meta["bus_direction"] = "discharge"
        return adj_primary, sec_intent, base_meta

    demand_kw = max(0.0, float(net_home_demand_kw))
    needs_assist = False
    assist_kw = 0.0
    if s_can_dis:
        if not p_can_dis and demand_kw >= max(0.4, secondary.wake_threshold_kw * 0.5):
            needs_assist = True
            assist_kw = min(secondary.max_discharge_kw, demand_kw)
        elif demand_kw > max(primary_max_discharge_kw, secondary.wake_threshold_kw):
            overflow = demand_kw - primary_max_discharge_kw
            if overflow >= 0.4:
                needs_assist = True
                assist_kw = min(secondary.max_discharge_kw, overflow)
        elif (
            secondary.priority_mode == SEC_PRIORITY_HIGHEST_EFF
            and secondary.efficiency_pct > float(primary_eff_pct) + 1.0
            and demand_kw >= max(0.5, secondary.wake_threshold_kw)
        ):
            needs_assist = True
            assist_kw = min(secondary.max_discharge_kw, demand_kw * 0.85)

    if needs_assist and assist_kw >= 0.4:
        sec_intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=round(assist_kw, 2),
            target_soc_pct=secondary.min_soc_pct,
            max_export_rate_kw=secondary.max_discharge_kw,
            reason=f"Peak load assist ({assist_kw:.2f} kW) while Primary balances grid.",
        )
        base_meta["role_status"] = f"Assisting ({assist_kw:.1f} kW)"
        base_meta["allocated_kw"] = round(-assist_kw, 2)
        base_meta["bus_direction"] = "discharge"
        return primary_intent, sec_intent, base_meta

    sec_intent = InverterIntent(
        intent=InverterIntentType.HOLD_BATTERY,
        target_power_kw=0.0,
        reason="Low load — Secondary sleeping at 0 W (saving idle draw & preventing dual-CT circulation).",
    )
    base_meta["role_status"] = "Sleeping (0 W · Idle Save)"
    base_meta["bus_direction"] = "self_use"
    return primary_intent, sec_intent, base_meta


def capture_secondary_baseline(coordinator: GridIQCoordinator) -> tuple[dict[str, Any], bool]:
    """Capture original Secondary Battery settings before GridIQ's first write (sanitizing forced modes)."""
    baseline = coordinator.storage.get_secondary_inverter_baseline()
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    if not is_secondary_battery_enabled(cfg):
        return baseline, False
    if getattr(coordinator, "_kill_switch_parked", False) or not coordinator.controls.get("dispatcher_enable", True):
        return baseline, False

    hass = coordinator.hass
    sec_cfg = build_secondary_adapter_config(cfg)
    adapter = get_inverter_adapter(sec_cfg.get(CONF_INVERTER_BACKEND))
    changed = False

    if baseline.get("original_min_soc_pct") is None:
        val = adapter.read_min_soc(hass, sec_cfg)
        if val is not None and 0.0 <= val <= 100.0:
            baseline["original_min_soc_pct"] = round(float(val), 1)
            changed = True

    if baseline.get("original_charge_limit") is None and sec_cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY):
        val = read_float(hass, str(sec_cfg[CONF_CHARGE_POWER_LIMIT_ENTITY]))
        if val is not None and val >= 0.0:
            baseline["original_charge_limit"] = round(float(val), 3)
            changed = True

    if baseline.get("original_discharge_limit") is None and sec_cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY):
        val = read_float(hass, str(sec_cfg[CONF_DISCHARGE_POWER_LIMIT_ENTITY]))
        if val is not None and val >= 0.0:
            baseline["original_discharge_limit"] = round(float(val), 3)
            changed = True

    if baseline.get("original_work_mode") is None:
        wm_eid = adapter.get_work_mode_entity_id(sec_cfg)
        if wm_eid:
            wm_val = read_str(hass, str(wm_eid))
            if wm_val:
                safe_wm, _ = sanitize_baseline_work_mode(hass, adapter, sec_cfg, str(wm_eid), wm_val)
                if safe_wm:
                    baseline["original_work_mode"] = safe_wm
                    changed = True

    ctrl_en_eid = str(sec_cfg.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
    if ctrl_en_eid:
        extra_origs = baseline.setdefault("extra_originals", {})
        if ctrl_en_eid not in extra_origs:
            raw_ce = _read_avail_state_str(hass, ctrl_en_eid)
            if raw_ce is not None:
                extra_origs[ctrl_en_eid] = (
                    "on" if raw_ce.lower() in ("on", "true", "1", "enabled") else "off"
                ) if ctrl_en_eid.startswith(("switch.", "input_boolean.")) else raw_ce
                changed = True

    if changed:
        baseline["active_control"] = True
        if not baseline.get("captured_at"):
            baseline["captured_at"] = dt_util.now().replace(microsecond=0).isoformat()
    return baseline, changed


async def async_execute_secondary_intent(
    coordinator: GridIQCoordinator,
    intent: InverterIntent | None,
    split_meta: dict[str, Any],
) -> DispatchOutcome | None:
    """Execute a Secondary Battery intent (honoring Shadow Mode & baseline capture) and publish live status."""
    coordinator.data["secondary_battery"] = dict(split_meta)
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    if not is_secondary_battery_enabled(cfg) or intent is None:
        return None

    shadow_info = get_shadow_mode_status(coordinator)
    if shadow_info["active"] and intent.intent != InverterIntentType.SAFE_PARK:
        coordinator.data["secondary_battery"]["shadow_mode_active"] = True
        coordinator.data["secondary_battery"]["role_status"] = f"Shadow ({split_meta.get('role_status', 'Standby')})"
        return DispatchOutcome(
            applied=False,
            reason_code="shadow_mode",
            decision_summary="Shadow Mode — zero writes to Secondary Battery.",
        )

    sec_cfg = build_secondary_adapter_config(cfg)
    adapter = get_inverter_adapter(sec_cfg.get(CONF_INVERTER_BACKEND))
    baseline, b_changed = capture_secondary_baseline(coordinator)
    if b_changed:
        await coordinator.storage.async_save()

    mods = baseline.setdefault("modified_fields", [])
    if sec_cfg.get(CONF_WORK_MODE_ENTITY) and "work_mode" not in mods:
        mods.append("work_mode")
    if sec_cfg.get(CONF_CHARGE_POWER_LIMIT_ENTITY) and intent.intent == InverterIntentType.FORCE_CHARGE and "charge_limit" not in mods:
        mods.append("charge_limit")
    if sec_cfg.get(CONF_DISCHARGE_POWER_LIMIT_ENTITY) and intent.intent in (InverterIntentType.FORCE_EXPORT, InverterIntentType.HOLD_BATTERY) and "discharge_limit" not in mods:
        mods.append("discharge_limit")
    ctrl_en_eid = str(sec_cfg.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
    if ctrl_en_eid and f"extra:{ctrl_en_eid}" not in mods:
        mods.append(f"extra:{ctrl_en_eid}")
    baseline["active_control"] = True

    outcome = await adapter.async_execute_intent(coordinator.hass, sec_cfg, intent)
    coordinator.data["secondary_battery"]["last_applied"] = bool(outcome.applied)
    coordinator.data["secondary_battery"]["last_reason"] = outcome.decision_summary
    return outcome


async def async_restore_secondary_baseline(
    coordinator: GridIQCoordinator,
    *,
    reason: str = "GridIQ Stopped — Restored Secondary Battery Settings",
    clear_baseline: bool = True,
) -> DispatchOutcome | None:
    """Restore Secondary Battery's saved pre-control baseline with 3-way user-edit check."""
    cfg = coordinator.config if isinstance(getattr(coordinator, "config", None), dict) else {}
    baseline = coordinator.storage.get_secondary_inverter_baseline()
    if not is_secondary_battery_enabled(cfg) or not baseline.get("active_control"):
        return None

    hass = coordinator.hass
    sec_cfg = build_secondary_adapter_config(cfg)
    adapter = get_inverter_adapter(sec_cfg.get(CONF_INVERTER_BACKEND))
    mods = set(baseline.get("modified_fields") or [])

    orig_wm = baseline.get("original_work_mode")
    wm_eid = adapter.get_work_mode_entity_id(sec_cfg)
    if orig_wm and wm_eid:
        orig_wm, _ = sanitize_baseline_work_mode(hass, adapter, sec_cfg, str(wm_eid), str(orig_wm))

    restore_wm = orig_wm if ("work_mode" in mods and orig_wm) else None
    restore_chg = baseline.get("original_charge_limit") if "charge_limit" in mods else None
    restore_dis = baseline.get("original_discharge_limit") if "discharge_limit" in mods else None
    restore_soc = baseline.get("original_min_soc_pct") if "min_soc" in mods else None

    if not any(x is not None for x in (restore_wm, restore_chg, restore_dis, restore_soc)):
        baseline["active_control"] = False
        if clear_baseline:
            coordinator.storage.clear_secondary_inverter_baseline()
        await coordinator.storage.async_save()
        return None

    safe_park = InverterIntent(
        intent=InverterIntentType.SAFE_PARK,
        target_power_kw=None,
        target_soc_pct=float(restore_soc) if restore_soc is not None else None,
        restore_charge_limit=restore_chg,
        restore_discharge_limit=restore_dis,
        restore_work_mode=restore_wm,
        reason=reason,
        verify_after_write=False,
    )
    outcome = await adapter.async_execute_intent(hass, sec_cfg, safe_park)

    ctrl_en_eid = str(sec_cfg.get(CONF_PLUGIN_CONTROL_ENABLE_ENTITY) or "").strip()
    extra_origs = baseline.get("extra_originals") if isinstance(baseline.get("extra_originals"), dict) else {}
    if outcome.applied and ctrl_en_eid and f"extra:{ctrl_en_eid}" in mods and ctrl_en_eid in extra_origs:
        orig_ce = extra_origs[ctrl_en_eid]
        cur_ce = _read_avail_state_str(hass, ctrl_en_eid)
        if ctrl_en_eid.startswith(("switch.", "input_boolean.")):
            want_on = str(orig_ce).lower() == "on"
            cur_on = str(cur_ce or "").lower() in ("on", "true", "1")
            if cur_ce is not None and cur_on != want_on:
                dom = ctrl_en_eid.split(".", 1)[0]
                await hass.services.async_call(dom, "turn_on" if want_on else "turn_off", {"entity_id": ctrl_en_eid}, blocking=True)

    confirmed = bool(outcome.applied)
    if confirmed and restore_wm and wm_eid:
        cur_wm = _read_avail_state_str(hass, str(wm_eid))
        status = reconcile_baseline_field(cur_wm, str(restore_wm), None, is_str=True)
        confirmed = status in ("clear_ok", "clear_user_changed")

    if confirmed:
        baseline["active_control"] = False
        if clear_baseline:
            coordinator.storage.clear_secondary_inverter_baseline()
    else:
        baseline["restore_pending"] = True
    await coordinator.storage.async_save()
    return outcome
