"""Forward-scheduled deferrable appliances engine (15-minute native profiles & passive Shelly cycle learning)."""

from __future__ import annotations

import asyncio
import datetime
import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_DEF_APP1_CONTROL_ENTITY,
    CONF_DEF_APP1_DURATION_HRS,
    CONF_DEF_APP1_EARLIEST_START,
    CONF_DEF_APP1_LATEST_FINISH,
    CONF_DEF_APP1_MODE,
    CONF_DEF_APP1_NAME,
    CONF_DEF_APP1_NOTIFY_ON_QUEUE,
    CONF_DEF_APP1_NOTIFY_ON_SHIFT,
    CONF_DEF_APP1_NOTIFY_ON_START,
    CONF_DEF_APP1_PHASE,
    CONF_DEF_APP1_POWER_ENTITY,
    CONF_DEF_APP1_POWER_KW,
    CONF_DEF_APP1_PRESET,
    CONF_DEF_APP1_PROGRAMME_ENTITY,
    CONF_DEF_APP1_READY_ENTITY,
    CONF_DEF_APP1_RECURRING,
    CONF_DEF_APP2_CONTROL_ENTITY,
    CONF_DEF_APP2_DURATION_HRS,
    CONF_DEF_APP2_EARLIEST_START,
    CONF_DEF_APP2_LATEST_FINISH,
    CONF_DEF_APP2_MODE,
    CONF_DEF_APP2_NAME,
    CONF_DEF_APP2_NOTIFY_ON_QUEUE,
    CONF_DEF_APP2_NOTIFY_ON_SHIFT,
    CONF_DEF_APP2_NOTIFY_ON_START,
    CONF_DEF_APP2_PHASE,
    CONF_DEF_APP2_POWER_ENTITY,
    CONF_DEF_APP2_POWER_KW,
    CONF_DEF_APP2_PRESET,
    CONF_DEF_APP2_PROGRAMME_ENTITY,
    CONF_DEF_APP2_READY_ENTITY,
    CONF_DEF_APP2_RECURRING,
    CONF_DEF_APP3_CONTROL_ENTITY,
    CONF_DEF_APP3_DURATION_HRS,
    CONF_DEF_APP3_EARLIEST_START,
    CONF_DEF_APP3_LATEST_FINISH,
    CONF_DEF_APP3_MODE,
    CONF_DEF_APP3_NAME,
    CONF_DEF_APP3_NOTIFY_ON_QUEUE,
    CONF_DEF_APP3_NOTIFY_ON_SHIFT,
    CONF_DEF_APP3_NOTIFY_ON_START,
    CONF_DEF_APP3_PHASE,
    CONF_DEF_APP3_POWER_ENTITY,
    CONF_DEF_APP3_POWER_KW,
    CONF_DEF_APP3_PRESET,
    CONF_DEF_APP3_PROGRAMME_ENTITY,
    CONF_DEF_APP3_READY_ENTITY,
    CONF_DEF_APP3_RECURRING,
    CONF_DEF_APP4_CONTROL_ENTITY,
    CONF_DEF_APP4_DURATION_HRS,
    CONF_DEF_APP4_EARLIEST_START,
    CONF_DEF_APP4_LATEST_FINISH,
    CONF_DEF_APP4_MODE,
    CONF_DEF_APP4_NAME,
    CONF_DEF_APP4_NOTIFY_ON_QUEUE,
    CONF_DEF_APP4_NOTIFY_ON_SHIFT,
    CONF_DEF_APP4_NOTIFY_ON_START,
    CONF_DEF_APP4_PHASE,
    CONF_DEF_APP4_POWER_ENTITY,
    CONF_DEF_APP4_POWER_KW,
    CONF_DEF_APP4_PRESET,
    CONF_DEF_APP4_PROGRAMME_ENTITY,
    CONF_DEF_APP4_READY_ENTITY,
    CONF_DEF_APP4_RECURRING,
    DEF_MODE_BUTTON_SCRIPT,
    DEF_MODE_INTERRUPTIBLE,
    DEF_MODE_NOTIFY_ONLY,
    DEF_MODE_SWITCH,
    DEF_NOTIFY_SHIFT_COOLDOWN_S,
    DEF_NOTIFY_SHIFT_THRESHOLD_MIN,
    DEF_PROFILE_MODE_AUTO,
    DEF_PROFILE_MODE_CUSTOM,
    DEF_PROFILE_MODE_PRESET,
    SMART_LOAD_PHASE_ALL,
)
from .decision_timeline import record_decision_event
from .notifications import async_deliver_notification

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

# Standard UK/EU Deferrable Appliance Preset Library — 15-minute kWh chunks!
DEFERRABLE_PRESETS: dict[str, dict[str, Any]] = {
    "dishwasher_eco": {
        "label": "Dishwasher — Eco (3h · ~1.0 kWh)",
        "steps_15m": [0.03, 0.38, 0.06, 0.03, 0.03, 0.03, 0.03, 0.03, 0.05, 0.28, 0.03, 0.02],
        "default_earliest": "22:00",
        "default_latest": "07:00",
    },
    "dishwasher_standard": {
        "label": "Dishwasher — Standard (2h · ~1.3 kWh)",
        "steps_15m": [0.05, 0.48, 0.14, 0.04, 0.05, 0.44, 0.07, 0.03],
        "default_earliest": "22:00",
        "default_latest": "07:00",
    },
    "dishwasher_quick": {
        "label": "Dishwasher — Quick (1h · ~0.9 kWh)",
        "steps_15m": [0.38, 0.12, 0.34, 0.06],
        "default_earliest": "07:00",
        "default_latest": "22:00",
    },
    "washer_30_40": {
        "label": "Washing Machine — 30/40°C (2h · ~0.85 kWh)",
        "steps_15m": [0.06, 0.42, 0.10, 0.05, 0.05, 0.05, 0.06, 0.06],
        "default_earliest": "07:00",
        "default_latest": "22:00",
    },
    "washer_60": {
        "label": "Washing Machine — 60°C Hot Wash (2.5h · ~1.55 kWh)",
        "steps_15m": [0.08, 0.50, 0.48, 0.12, 0.06, 0.06, 0.06, 0.06, 0.07, 0.06],
        "default_earliest": "07:00",
        "default_latest": "22:00",
    },
    "dryer_heatpump": {
        "label": "Tumble Dryer — Heat Pump (2.5h · ~1.5 kWh)",
        "steps_15m": [0.10, 0.17, 0.18, 0.18, 0.18, 0.18, 0.17, 0.16, 0.12, 0.06],
        "default_earliest": "07:00",
        "default_latest": "22:00",
    },
    "dryer_condenser": {
        "label": "Tumble Dryer — Condenser / Vented (2h · ~3.0 kWh)",
        "steps_15m": [0.46, 0.46, 0.42, 0.42, 0.38, 0.36, 0.30, 0.20],
        "default_earliest": "07:00",
        "default_latest": "22:00",
    },
    "dehumidifier": {
        "label": "Dehumidifier (3h · ~1.05 kWh · Interruptible)",
        "steps_15m": [0.09, 0.09, 0.09, 0.09, 0.09, 0.09, 0.09, 0.09, 0.09, 0.08, 0.08, 0.08],
        "default_earliest": "00:00",
        "default_latest": "23:59",
    },
    "pool_pump": {
        "label": "Pool / Pond Pump (4h · ~3.2 kWh · Interruptible)",
        "steps_15m": [0.20] * 16,
        "default_earliest": "07:00",
        "default_latest": "20:00",
    },
    "hot_tub": {
        "label": "Hot Tub Heater (2h · ~4.0 kWh)",
        "steps_15m": [0.50] * 8,
        "default_earliest": "00:00",
        "default_latest": "23:59",
    },
    "custom": {
        "label": "Custom Flat Appliance (Power × Duration)",
        "steps_15m": [0.45] * 8,
        "default_earliest": "00:00",
        "default_latest": "23:59",
    },
}

_CYCLE_START_W = 80.0
_CYCLE_IDLE_W = 15.0
_CYCLE_END_IDLE_S = 600.0
_LEARN_EWMA_ALPHA = 0.35

_SLOT_KEY_SPECS = (
    (
        "app1", 1, CONF_DEF_APP1_NAME, CONF_DEF_APP1_PRESET, CONF_DEF_APP1_MODE,
        CONF_DEF_APP1_CONTROL_ENTITY, CONF_DEF_APP1_READY_ENTITY, CONF_DEF_APP1_PROGRAMME_ENTITY, CONF_DEF_APP1_POWER_ENTITY,
        CONF_DEF_APP1_POWER_KW, CONF_DEF_APP1_DURATION_HRS, CONF_DEF_APP1_EARLIEST_START,
        CONF_DEF_APP1_LATEST_FINISH, CONF_DEF_APP1_PHASE, CONF_DEF_APP1_RECURRING,
        CONF_DEF_APP1_NOTIFY_ON_QUEUE, CONF_DEF_APP1_NOTIFY_ON_START, CONF_DEF_APP1_NOTIFY_ON_SHIFT,
    ),
    (
        "app2", 2, CONF_DEF_APP2_NAME, CONF_DEF_APP2_PRESET, CONF_DEF_APP2_MODE,
        CONF_DEF_APP2_CONTROL_ENTITY, CONF_DEF_APP2_READY_ENTITY, CONF_DEF_APP2_PROGRAMME_ENTITY, CONF_DEF_APP2_POWER_ENTITY,
        CONF_DEF_APP2_POWER_KW, CONF_DEF_APP2_DURATION_HRS, CONF_DEF_APP2_EARLIEST_START,
        CONF_DEF_APP2_LATEST_FINISH, CONF_DEF_APP2_PHASE, CONF_DEF_APP2_RECURRING,
        CONF_DEF_APP2_NOTIFY_ON_QUEUE, CONF_DEF_APP2_NOTIFY_ON_START, CONF_DEF_APP2_NOTIFY_ON_SHIFT,
    ),
    (
        "app3", 3, CONF_DEF_APP3_NAME, CONF_DEF_APP3_PRESET, CONF_DEF_APP3_MODE,
        CONF_DEF_APP3_CONTROL_ENTITY, CONF_DEF_APP3_READY_ENTITY, CONF_DEF_APP3_PROGRAMME_ENTITY, CONF_DEF_APP3_POWER_ENTITY,
        CONF_DEF_APP3_POWER_KW, CONF_DEF_APP3_DURATION_HRS, CONF_DEF_APP3_EARLIEST_START,
        CONF_DEF_APP3_LATEST_FINISH, CONF_DEF_APP3_PHASE, CONF_DEF_APP3_RECURRING,
        CONF_DEF_APP3_NOTIFY_ON_QUEUE, CONF_DEF_APP3_NOTIFY_ON_START, CONF_DEF_APP3_NOTIFY_ON_SHIFT,
    ),
    (
        "app4", 4, CONF_DEF_APP4_NAME, CONF_DEF_APP4_PRESET, CONF_DEF_APP4_MODE,
        CONF_DEF_APP4_CONTROL_ENTITY, CONF_DEF_APP4_READY_ENTITY, CONF_DEF_APP4_PROGRAMME_ENTITY, CONF_DEF_APP4_POWER_ENTITY,
        CONF_DEF_APP4_POWER_KW, CONF_DEF_APP4_DURATION_HRS, CONF_DEF_APP4_EARLIEST_START,
        CONF_DEF_APP4_LATEST_FINISH, CONF_DEF_APP4_PHASE, CONF_DEF_APP4_RECURRING,
        CONF_DEF_APP4_NOTIFY_ON_QUEUE, CONF_DEF_APP4_NOTIFY_ON_START, CONF_DEF_APP4_NOTIFY_ON_SHIFT,
    ),
)


@dataclass
class DeferrableApplianceConfig:
    """Normalized configuration for one forward-scheduled deferrable appliance (1–4)."""

    slot_id: str
    slot_num: int
    name: str
    preset: str
    mode: str
    control_entity: str | None
    ready_entity: str | None
    programme_entity: str | None
    power_entity: str | None
    custom_power_kw: float
    custom_duration_hrs: float
    earliest_start: str
    latest_finish: str
    phase: str
    recurring: bool
    notify_on_queue: bool
    notify_on_start: bool
    notify_on_shift: bool


def get_deferrable_preset_options() -> list[dict[str, str]]:
    """Return SelectSelector options for the built-in 15-minute appliance library."""
    return [{"value": k, "label": str(v["label"])} for k, v in DEFERRABLE_PRESETS.items()]


def get_configured_deferrable_appliances(config: dict[str, Any]) -> list[DeferrableApplianceConfig]:
    """Extract 0–4 configured forward-scheduled deferrable appliances from ConfigEntry."""
    out: list[DeferrableApplianceConfig] = []
    for (
        sid, num, k_name, k_pre, k_mode, k_ctrl, k_rdy, k_prog, k_pwr_e,
        k_kw, k_dur, k_es, k_lf, k_ph, k_rec, k_nq, k_ns, k_nsh,
    ) in _SLOT_KEY_SPECS:
        raw_name = str(config.get(k_name) or "").strip()
        raw_ctrl = str(config.get(k_ctrl) or "").strip() or None
        raw_pwr_e = str(config.get(k_pwr_e) or "").strip() or None
        raw_pre = str(config.get(k_pre) or "").strip()
        if not (raw_name or raw_ctrl or raw_pwr_e or raw_pre):
            continue
        preset = raw_pre if raw_pre in DEFERRABLE_PRESETS else "dishwasher_eco"
        pre_def = DEFERRABLE_PRESETS[preset]
        name = raw_name or f"Appliance {num}"
        mode = str(config.get(k_mode) or DEF_MODE_NOTIFY_ONLY).strip().lower()
        if mode not in (DEF_MODE_NOTIFY_ONLY, DEF_MODE_SWITCH, DEF_MODE_BUTTON_SCRIPT, DEF_MODE_INTERRUPTIBLE):
            mode = DEF_MODE_NOTIFY_ONLY
        try:
            p_kw = max(0.1, min(15.0, float(config.get(k_kw) or 1.8)))
        except (TypeError, ValueError):
            p_kw = 1.8
        try:
            dur_h = max(0.25, min(12.0, float(config.get(k_dur) or 2.0)))
        except (TypeError, ValueError):
            dur_h = 2.0
        es = _normalize_hhmm(str(config.get(k_es) or pre_def["default_earliest"]))
        lf = _normalize_hhmm(str(config.get(k_lf) or pre_def["default_latest"]))
        ph = str(config.get(k_ph) or SMART_LOAD_PHASE_ALL).strip()
        if ph not in ("L1", "L2", "L3", SMART_LOAD_PHASE_ALL):
            ph = SMART_LOAD_PHASE_ALL
        out.append(
            DeferrableApplianceConfig(
                slot_id=sid,
                slot_num=num,
                name=name,
                preset=preset,
                mode=mode,
                control_entity=raw_ctrl,
                ready_entity=str(config.get(k_rdy) or "").strip() or None,
                programme_entity=str(config.get(k_prog) or "").strip() or None,
                power_entity=raw_pwr_e,
                custom_power_kw=round(p_kw, 2),
                custom_duration_hrs=round(dur_h, 2),
                earliest_start=es,
                latest_finish=lf,
                phase=ph,
                recurring=bool(config.get(k_rec, False)),
                notify_on_queue=bool(config.get(k_nq, True)),
                notify_on_start=bool(config.get(k_ns, True)),
                notify_on_shift=bool(config.get(k_nsh, True)),
            )
        )
    return out


def _normalize_hhmm(raw: str) -> str:
    txt = str(raw or "").strip()
    parts = txt.split(":")
    if len(parts) >= 2:
        try:
            hh = max(0, min(23, int(parts[0])))
            mm = max(0, min(59, int(parts[1])))
            return f"{hh:02d}:{mm:02d}"
        except ValueError:
            pass
    return "00:00"


def _hhmm_to_min(hhmm: str) -> int:
    norm = _normalize_hhmm(hhmm)
    h, m = norm.split(":")
    return int(h) * 60 + int(m)


def _ensure_def_storage(coordinator: GridIQCoordinator) -> dict[str, Any]:
    root = coordinator.storage.data.setdefault("deferrable_appliances", {})
    root.setdefault("profiles", {})
    root.setdefault("queue", {})
    root.setdefault("active_learn", {})
    return root


def _normalize_programme_key(programme: str | None) -> str:
    txt = str(programme or "").strip().lower()
    if txt in ("", "unknown", "unavailable", "none", "default"):
        return ""
    return " ".join(txt.split())


def _preset_steps_15m(
    app: DeferrableApplianceConfig, programme: str | None = None
) -> list[float]:
    """Return 15-min kWh preset curve, adapting smartly when a specific programme name is active."""
    prog_low = _normalize_programme_key(programme)
    if prog_low and app.preset in DEFERRABLE_PRESETS:
        if app.preset.startswith("washer_"):
            if any(k in prog_low for k in ("express", "quick", "rapid", "short", "15", "20", "super")):
                return [0.24, 0.08]  # 30m quick wash (~0.32 kWh)
            if any(k in prog_low for k in ("eco", "40-60", "40–60")):
                return [0.04, 0.24, 0.08, 0.04, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03, 0.04, 0.04]  # 3h Eco (~0.66 kWh)
            if any(k in prog_low for k in ("60", "90", "95", "boil", "hygiene", "allergo", "intensive", "sanit", "drum clean")):
                return [round(float(v), 4) for v in DEFERRABLE_PRESETS["washer_60"]["steps_15m"]]
            if any(k in prog_low for k in ("delicate", "wool", "silk", "cold", "hand", "sport", "shirt", "dark", "denim", "jeans", "rinse", "spin", "drain")):
                if any(k in prog_low for k in ("spin", "drain", "rinse")):
                    return [0.06]  # 15m spin/rinse only (~0.06 kWh)
                return [0.04, 0.16, 0.06, 0.05]  # 1h gentle/low-temp (~0.31 kWh)
        elif app.preset.startswith("dishwasher_"):
            if any(k in prog_low for k in ("quick", "express", "short", "rapid", "fast", "45")):
                return [round(float(v), 4) for v in DEFERRABLE_PRESETS["dishwasher_quick"]["steps_15m"]]
            if "eco" in prog_low:
                return [round(float(v), 4) for v in DEFERRABLE_PRESETS["dishwasher_eco"]["steps_15m"]]
            if any(k in prog_low for k in ("intensive", "70", "75", "65", "pots", "hygiene", "normal", "auto")):
                return [round(float(v), 4) for v in DEFERRABLE_PRESETS["dishwasher_standard"]["steps_15m"]]
        elif app.preset.startswith("dryer_"):
            if any(k in prog_low for k in ("express", "quick", "short", "warm air", "refresh")):
                return [0.16, 0.18, 0.12]  # 45m quick dry (~0.46 kWh)
            if any(k in prog_low for k in ("delicate", "gentle", "wool", "silk", "eco")):
                return [round(float(v), 4) for v in DEFERRABLE_PRESETS["dryer_heatpump"]["steps_15m"]]

    if app.preset == "custom" or app.preset not in DEFERRABLE_PRESETS:
        n_steps = max(1, min(48, int(round(app.custom_duration_hrs * 4.0))))
        per_step = round(app.custom_power_kw * 0.25, 4)
        return [per_step] * n_steps
    return [round(float(v), 4) for v in DEFERRABLE_PRESETS[app.preset]["steps_15m"]]


def resolve_appliance_profile_15m(
    coordinator: GridIQCoordinator,
    app: DeferrableApplianceConfig,
    *,
    programme: str | None = None,
) -> dict[str, Any]:
    """Return active 15-min kWh curve (per-programme when mapped), preset, learned curve, mode & metadata."""
    store = _ensure_def_storage(coordinator)
    p_root = store["profiles"].get(app.slot_id)
    if not isinstance(p_root, dict):
        p_root = {}

    prog_key = _normalize_programme_key(programme)
    by_prog = p_root.get("by_programme") if isinstance(p_root.get("by_programme"), dict) else {}
    p_prog = by_prog.get(prog_key) if (prog_key and isinstance(by_prog.get(prog_key), dict)) else {}

    preset_steps = _preset_steps_15m(app, programme=programme)

    # Per-programme learned/custom curves take priority when a programme is active;
    # fall back to slot-level learned/custom only when no programme is active (so switching
    # from Cottons -> Express 20 never drags Cottons' curve onto Express 20!).
    if prog_key:
        learned_steps = [round(max(0.0, float(v)), 4) for v in (p_prog.get("learned_steps_15m") or [])]
        custom_steps = [round(max(0.0, float(v)), 4) for v in (p_prog.get("custom_steps_15m") or [])]
        learned_cycles = int(p_prog.get("learned_cycles") or 0)
        prof_mode = str(p_prog.get("profile_mode") or p_root.get("profile_mode") or DEF_PROFILE_MODE_AUTO).strip().lower()
    else:
        learned_steps = [round(max(0.0, float(v)), 4) for v in (p_root.get("learned_steps_15m") or [])]
        custom_steps = [round(max(0.0, float(v)), 4) for v in (p_root.get("custom_steps_15m") or [])]
        learned_cycles = int(p_root.get("learned_cycles") or 0)
        prof_mode = str(p_root.get("profile_mode") or DEF_PROFILE_MODE_AUTO).strip().lower()

    if prof_mode not in (DEF_PROFILE_MODE_AUTO, DEF_PROFILE_MODE_PRESET, DEF_PROFILE_MODE_CUSTOM):
        prof_mode = DEF_PROFILE_MODE_AUTO

    if prof_mode == DEF_PROFILE_MODE_CUSTOM and custom_steps:
        active_steps = custom_steps
        active_source = "custom"
    elif prof_mode == DEF_PROFILE_MODE_AUTO and learned_steps and learned_cycles >= 1:
        active_steps = learned_steps
        active_source = "learned"
    else:
        active_steps = preset_steps
        active_source = "preset"

    total_kwh = round(sum(active_steps), 3)
    peak_kw = round(max(active_steps) * 4.0, 2) if active_steps else 0.0
    return {
        "slot_id": app.slot_id,
        "programme": str(programme or "").strip() or None,
        "profile_mode": prof_mode,
        "active_source": active_source,
        "active_steps_15m": active_steps,
        "preset_steps_15m": preset_steps,
        "learned_steps_15m": learned_steps,
        "custom_steps_15m": custom_steps,
        "learned_cycles": learned_cycles,
        "duration_min": len(active_steps) * 15,
        "total_kwh": total_kwh,
        "peak_kw": peak_kw,
    }


def _read_power_w(coordinator: GridIQCoordinator, entity_id: str | None) -> float | None:
    if not entity_id:
        return None
    st = coordinator.hass.states.get(str(entity_id))
    if st is None:
        return None
    raw = str(st.state).strip().lower()
    if raw in ("", "unknown", "unavailable", "none"):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    unit = str((st.attributes or {}).get("unit_of_measurement") or "W").strip().lower()
    if unit == "kw":
        val *= 1000.0
    return max(0.0, val)


def _read_programme_select(
    coordinator: GridIQCoordinator, entity_id: str | None
) -> tuple[str | None, list[str]]:
    """Read current option and available options list from any HA select/input_select programme entity."""
    if not entity_id:
        return None, []
    st = coordinator.hass.states.get(str(entity_id))
    if st is None:
        return None, []
    attrs = st.attributes or {}
    raw_opts = attrs.get("options")
    cur = str(st.state).strip()
    if cur.lower() in ("", "unknown", "unavailable", "none"):
        cur_val = None
    else:
        cur_val = cur
    opts: list[str] = []
    seen_opts: set[str] = set()
    if isinstance(raw_opts, (list, tuple)):
        for o in raw_opts:
            if o is None:
                continue
            s = str(o).strip()
            if not s or s in seen_opts:
                continue
            if s.lower() == "program 0 (0)" and s != cur_val:
                continue
            seen_opts.add(s)
            opts.append(s)
    return cur_val, opts


def _is_ready_sensor_on(coordinator: GridIQCoordinator, entity_id: str | None) -> bool | None:
    if not entity_id:
        return None
    st = coordinator.hass.states.get(str(entity_id))
    if st is None:
        return None
    low = str(st.state).strip().lower()
    if low in (
        "on",
        "true",
        "ready",
        "enabled",
        "programmed",
        "programmed_waiting_to_start",
        "waiting_to_start",
        "delayed",
        "delayed_start",
    ):
        return True
    if low in (
        "off",
        "false",
        "not_ready",
        "disabled",
        "idle",
        "standby",
        "finished",
        "end_programmed",
        "running",
        "in_use",
        "in use",
        "not_connected",
    ):
        return False
    return None


def update_deferrable_appliance_learner(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> bool:
    """Passively observe mapped Shelly/smart-plug power sensors and learn 15-min cycle curves."""
    apps = get_configured_deferrable_appliances(coordinator.config)
    if not apps:
        return False
    now_dt = (now or dt_util.now()).replace(tzinfo=None, microsecond=0)
    now_ts = now_dt.timestamp()
    store = _ensure_def_storage(coordinator)
    active_map: dict[str, Any] = store["active_learn"]
    profiles: dict[str, Any] = store["profiles"]
    dirty = False

    for app in apps:
        if not app.power_entity:
            continue
        pwr_w = _read_power_w(coordinator, app.power_entity)
        if pwr_w is None:
            continue

        run = active_map.get(app.slot_id)
        if not isinstance(run, dict):
            if pwr_w >= _CYCLE_START_W:
                live_p, _ = _read_programme_select(coordinator, app.programme_entity)
                q_slot = store["queue"].get(app.slot_id)
                q_prog = str(q_slot.get("selected_programme") or "").strip() if isinstance(q_slot, dict) else ""
                active_map[app.slot_id] = {
                    "started_ts": now_ts,
                    "last_ts": now_ts,
                    "last_w": pwr_w,
                    "idle_since_ts": None,
                    "bins_kwh": {},
                    "programme": live_p or q_prog or "",
                }
            continue

        dt_s = max(0.0, now_ts - float(run.get("last_ts", now_ts)))
        if dt_s > 3600.0:
            active_map.pop(app.slot_id, None)
            continue

        if dt_s > 0.0:
            avg_kw = 0.5 * (float(run.get("last_w", pwr_w)) + pwr_w) / 1000.0
            d_kwh = max(0.0, avg_kw * (dt_s / 3600.0))
            elapsed_min = max(0.0, (now_ts - float(run["started_ts"])) / 60.0)
            b_idx = min(47, int(elapsed_min // 15))
            bins: dict[str, float] = run.setdefault("bins_kwh", {})
            bins[str(b_idx)] = round(float(bins.get(str(b_idx), 0.0)) + d_kwh, 5)

        run["last_ts"] = now_ts
        run["last_w"] = pwr_w

        if pwr_w <= _CYCLE_IDLE_W:
            if run.get("idle_since_ts") is None:
                run["idle_since_ts"] = now_ts
            elif (now_ts - float(run["idle_since_ts"])) >= _CYCLE_END_IDLE_S:
                bins = run.get("bins_kwh") or {}
                if bins:
                    max_b = max(int(k) for k in bins.keys())
                    raw_curve = [round(float(bins.get(str(i), 0.0)), 4) for i in range(max_b + 1)]
                    while len(raw_curve) > 1 and raw_curve[-1] < 0.005:
                        raw_curve.pop()
                    tot_kwh = sum(raw_curve)
                    if tot_kwh >= 0.10 and 1 <= len(raw_curve) <= 48:
                        def _blend_into(target_rec: dict[str, Any]) -> None:
                            prev = [float(v) for v in (target_rec.get("learned_steps_15m") or [])]
                            prev_n = int(target_rec.get("learned_cycles") or 0)
                            if prev and prev_n >= 1:
                                target_len = max(len(prev), len(raw_curve))
                                blended: list[float] = []
                                for i in range(target_len):
                                    old_v = prev[i] if i < len(prev) else 0.0
                                    new_v = raw_curve[i] if i < len(raw_curve) else 0.0
                                    blended.append(round((1.0 - _LEARN_EWMA_ALPHA) * old_v + _LEARN_EWMA_ALPHA * new_v, 4))
                                while len(blended) > 1 and blended[-1] < 0.005:
                                    blended.pop()
                                target_rec["learned_steps_15m"] = blended
                            else:
                                target_rec["learned_steps_15m"] = list(raw_curve)
                            target_rec["learned_cycles"] = prev_n + 1
                            target_rec["last_learned_iso"] = now_dt.isoformat()

                        p_rec = profiles.setdefault(app.slot_id, {})
                        _blend_into(p_rec)
                        run_prog_key = _normalize_programme_key(run.get("programme"))
                        if run_prog_key:
                            prog_map = p_rec.setdefault("by_programme", {})
                            prog_rec = prog_map.setdefault(run_prog_key, {})
                            _blend_into(prog_rec)
                        dirty = True
                active_map.pop(app.slot_id, None)
        else:
            run["idle_since_ts"] = None

    return dirty


def _is_15m_step_in_window(slot_dt: datetime.datetime, earliest_min: int, latest_min: int) -> bool:
    if earliest_min == latest_min or (earliest_min == 0 and latest_min >= 1435):
        return True
    cur_m = slot_dt.hour * 60 + slot_dt.minute
    if earliest_min < latest_min:
        return earliest_min <= cur_m < latest_min
    return cur_m >= earliest_min or cur_m < latest_min


def _expand_rates_to_192(vals: list[float], *, src_slot_min: int, fallback: float) -> list[float]:
    out: list[float] = []
    if src_slot_min == 15 and len(vals) >= 192:
        return [float(vals[i]) for i in range(192)]
    if src_slot_min == 30 and len(vals) >= 96:
        for i in range(96):
            v = float(vals[i])
            out.append(v)
            out.append(v)
        return out
    if vals:
        factor = max(1, 192 // max(1, len(vals)))
        for v in vals:
            out.extend([float(v)] * factor)
    while len(out) < 192:
        out.append(float(fallback))
    return out[:192]


def _expand_bools_to_192(vals: list[bool] | None, *, src_slot_min: int) -> list[bool]:
    """Expand 96×30m or 192×15m boolean event masks to 192×15-minute slots."""
    if not vals:
        return [False] * 192
    if src_slot_min == 15 and len(vals) >= 192:
        return [bool(vals[i]) for i in range(192)]
    out: list[bool] = []
    if src_slot_min == 30 and len(vals) >= 96:
        for i in range(96):
            b = bool(vals[i])
            out.append(b)
            out.append(b)
        return out
    factor = max(1, 192 // max(1, len(vals)))
    for v in vals:
        out.extend([bool(v)] * factor)
    while len(out) < 192:
        out.append(False)
    return out[:192]


def _expand_labels_to_192(vals: list[str] | None, *, src_slot_min: int) -> list[str]:
    """Expand 96×30m or 192×15m event label arrays to 192×15-minute slots."""
    if not vals:
        return [""] * 192
    if src_slot_min == 15 and len(vals) >= 192:
        return [str(vals[i] or "") for i in range(192)]
    out: list[str] = []
    if src_slot_min == 30 and len(vals) >= 96:
        for i in range(96):
            s = str(vals[i] or "")
            out.append(s)
            out.append(s)
        return out
    factor = max(1, 192 // max(1, len(vals)))
    for v in vals:
        out.extend([str(v or "")] * factor)
    while len(out) < 192:
        out.append("")
    return out[:192]


def _expand_energy_to_192(vals: list[float], *, src_slot_min: int) -> list[float]:
    if src_slot_min == 15 and len(vals) >= 192:
        return [max(0.0, float(vals[i])) for i in range(192)]
    out: list[float] = []
    for v in vals[:96]:
        half = max(0.0, float(v)) * 0.5
        out.append(half)
        out.append(half)
    while len(out) < 192:
        out.append(0.0)
    return out[:192]


def schedule_deferrable_appliances(
    coordinator: GridIQCoordinator,
    *,
    start_sim_dt: datetime.datetime,
    now: datetime.datetime,
    import_p_slots: list[float],
    export_p_slots: list[float],
    solar_kwh_slots: list[float],
    base_load_kwh_slots: list[float],
    slot_minutes: int = 30,
    fuse_soft_phase_kw: float | None = None,
    free_session_slots: list[bool] | None = None,
    intelligent_slots: list[bool] | None = None,
    flex_export_bonus_p_slots: list[float] | None = None,
    supports_smart_slots: bool = False,
    flex_event_labels: list[str] | None = None,
    is_three_phase: bool = False,
) -> dict[str, Any]:
    """Find optimal 15-minute start slots for all active/queued deferrable appliances across 48h.

    Overlays Free Electricity / Power Up / Axle Import (`0.0p`), Octopus Intelligent Go / Supplier Smart Slots
    (`min_imp_p`), and Saving Sessions / Power Down / Axle VPP Export opportunity costs (`export_p + bonus_p`)
    so even partial overlap aligns heavy heating spikes into cheap/free slots and avoids export events.
    """
    apps = get_configured_deferrable_appliances(coordinator.config)
    num_out_slots = 192 if int(slot_minutes) == 15 else 96
    load_add_out = [0.0] * num_out_slots
    if not apps:
        payload = {"configured_count": 0, "queued_count": 0, "appliances": [], "load_add_slots": load_add_out}
        coordinator.data["deferrable_appliances"] = payload
        return payload

    now_naive = now.replace(tzinfo=None, microsecond=0)
    start_naive = start_sim_dt.replace(tzinfo=None, microsecond=0)
    raw_imp_192 = _expand_rates_to_192(import_p_slots, src_slot_min=slot_minutes, fallback=25.0)
    raw_exp_192 = _expand_rates_to_192(export_p_slots, src_slot_min=slot_minutes, fallback=12.0)
    free_192 = _expand_bools_to_192(free_session_slots, src_slot_min=slot_minutes)
    intel_192 = _expand_bools_to_192(intelligent_slots, src_slot_min=slot_minutes)
    bonus_192 = (
        _expand_rates_to_192(flex_export_bonus_p_slots, src_slot_min=slot_minutes, fallback=0.0)
        if flex_export_bonus_p_slots
        else [0.0] * 192
    )
    ev_lbl_192 = _expand_labels_to_192(flex_event_labels, src_slot_min=slot_minutes)
    min_base_imp_p = min(raw_imp_192[:96]) if raw_imp_192 else 7.0

    # Event-adjusted effective import & export marginal rates matching simulator.py DP physics
    imp_192: list[float] = []
    exp_192: list[float] = []
    for q in range(192):
        b_p = max(0.0, float(bonus_192[q]))
        eff_e = raw_exp_192[q] + b_p
        if free_192[q]:
            eff_i = 0.0
        elif supports_smart_slots and intel_192[q]:
            eff_i = min(raw_imp_192[q], min_base_imp_p)
        else:
            eff_i = raw_imp_192[q]
        if b_p > 0.0:
            # During Saving Sessions / Power Down / Axle VPP Export, running a load steals rewarded export
            eff_i = max(eff_i, eff_e)
        imp_192.append(eff_i)
        exp_192.append(eff_e)

    sol_192 = _expand_energy_to_192(solar_kwh_slots, src_slot_min=slot_minutes)
    base_192 = _expand_energy_to_192(base_load_kwh_slots, src_slot_min=slot_minutes)

    cur_q = int(max(0, min(191, (now_naive - start_naive).total_seconds() // 900)))
    store = _ensure_def_storage(coordinator)
    queue_map: dict[str, Any] = store["queue"]
    active_learn = store.get("active_learn") or {}

    scheduled_add_192 = [0.0] * 192
    phase_extra_kw_192: dict[str, list[float]] = {
        "L1": [0.0] * 192,
        "L2": [0.0] * 192,
        "L3": [0.0] * 192,
        "all": [0.0] * 192,
    }
    rows: list[dict[str, Any]] = []
    queued_count = 0

    for app in apps:
        q_rec = queue_map.get(app.slot_id)
        if not isinstance(q_rec, dict):
            q_rec = {}
        live_prog, prog_opts = _read_programme_select(coordinator, app.programme_entity)
        selected_prog = str(q_rec.get("selected_programme") or "").strip() or live_prog
        prof = resolve_appliance_profile_15m(coordinator, app, programme=selected_prog)
        steps = prof["active_steps_15m"]
        n_steps = len(steps)
        is_manual_queued = bool(q_rec.get("queued", False))
        ready_state = _is_ready_sensor_on(coordinator, app.ready_entity)
        live_w = _read_power_w(coordinator, app.power_entity)
        is_running_now = bool(
            (live_w is not None and live_w >= _CYCLE_START_W)
            or (app.slot_id in active_learn)
            or bool(q_rec.get("running", False))
        )
        should_schedule = (not is_running_now) and (
            is_manual_queued or app.recurring or (ready_state is True)
        )

        e_min = _hhmm_to_min(app.earliest_start)
        l_min = _hhmm_to_min(app.latest_finish)

        def _marginal_step_cash_p(q_idx: int, step_kwh: float) -> float:
            """True marginal electricity cost in pence (NEVER includes virtual fuse-stagger penalty)."""
            rem_solar = max(0.0, sol_192[q_idx] - (base_192[q_idx] + scheduled_add_192[q_idx]))
            from_solar = min(step_kwh, rem_solar)
            from_grid = max(0.0, step_kwh - from_solar)
            solar_cost = from_solar * min(imp_192[q_idx], exp_192[q_idx])
            grid_cost = from_grid * imp_192[q_idx]
            return solar_cost + grid_cost

        def _marginal_step_score_p(q_idx: int, step_kwh: float) -> float:
            """Optimizer ranking score (true cash cost + virtual PhaseAssist stagger penalty)."""
            cash_p = _marginal_step_cash_p(q_idx, step_kwh)
            fuse_pen = 0.0
            if fuse_soft_phase_kw is not None and fuse_soft_phase_kw > 0.5:
                ph_div = 3.0 if is_three_phase else 1.0
                step_kw = (step_kwh * 4.0) / (3.0 if (is_three_phase and app.phase == SMART_LOAD_PHASE_ALL) else 1.0)
                ph_base_kw = ((base_192[q_idx] * 4.0) / ph_div) + phase_extra_kw_192.get(app.phase, [0.0] * 192)[q_idx]
                if (ph_base_kw + step_kw) > fuse_soft_phase_kw * 0.90:
                    fuse_pen = 25.0 * step_kwh
            return cash_p + fuse_pen

        run_now_cost_p = sum(
            _marginal_step_cash_p(min(191, cur_q + j), steps[j]) for j in range(n_steps)
        )

        horizon_end = min(192, cur_q + 96)
        chosen_indices: list[int] = []
        best_cost_p = run_now_cost_p

        if app.mode == DEF_MODE_INTERRUPTIBLE:
            elig: list[tuple[float, int]] = []
            avg_step_kwh = prof["total_kwh"] / max(1, n_steps)
            for q_idx in range(cur_q, horizon_end):
                slot_dt = start_naive + datetime.timedelta(minutes=15 * q_idx)
                if _is_15m_step_in_window(slot_dt, e_min, l_min):
                    elig.append((_marginal_step_score_p(q_idx, avg_step_kwh), q_idx))
            elig.sort(key=lambda item: (item[0], item[1]))
            picked = sorted(q_idx for _, q_idx in elig[:n_steps])
            if len(picked) == n_steps:
                chosen_indices = picked
                best_cost_p = sum(_marginal_step_cash_p(q_idx, avg_step_kwh) for q_idx in picked)
        else:
            best_start_q: int | None = None
            best_val = 1e18
            for cand_q in range(cur_q, max(cur_q, horizon_end - n_steps + 1)):
                ok_win = True
                for j in range(n_steps):
                    s_dt = start_naive + datetime.timedelta(minutes=15 * (cand_q + j))
                    if not _is_15m_step_in_window(s_dt, e_min, l_min):
                        ok_win = False
                        break
                if not ok_win:
                    continue
                c_p = sum(_marginal_step_score_p(cand_q + j, steps[j]) for j in range(n_steps))
                if c_p < best_val - 0.05:
                    best_val = c_p
                    best_start_q = cand_q
            if best_start_q is not None:
                chosen_indices = [best_start_q + j for j in range(n_steps)]
                best_cost_p = sum(
                    _marginal_step_cash_p(best_start_q + j, steps[j]) for j in range(n_steps)
                )

        best_start_dt = (
            start_naive + datetime.timedelta(minutes=15 * chosen_indices[0])
            if chosen_indices
            else None
        )
        best_end_dt = (
            start_naive + datetime.timedelta(minutes=15 * (chosen_indices[-1] + 1))
            if chosen_indices
            else None
        )
        delay_hrs = (
            round(max(0.0, (best_start_dt - now_naive).total_seconds() / 3600.0), 1)
            if best_start_dt is not None
            else 0.0
        )
        savings_p = round(max(0.0, run_now_cost_p - best_cost_p), 1)

        # Classify why this slot won (Free Energy / IOG Smart Slot / Solar Surplus) & % of cycle kWh captured
        tot_cycle_kwh = max(0.001, float(prof["total_kwh"]))
        free_kwh = 0.0
        intel_kwh = 0.0
        solar_kwh = 0.0
        matched_lbl = ""
        for j, q_idx in enumerate(chosen_indices):
            step_e = steps[j] if j < len(steps) else (prof["total_kwh"] / max(1, n_steps))
            if free_192[q_idx]:
                free_kwh += step_e
                if not matched_lbl and ev_lbl_192[q_idx]:
                    matched_lbl = ev_lbl_192[q_idx]
            elif supports_smart_slots and intel_192[q_idx]:
                intel_kwh += step_e
            rem_s = max(0.0, sol_192[q_idx] - (base_192[q_idx] + scheduled_add_192[q_idx]))
            solar_kwh += min(step_e, rem_s)

        event_tag = ""
        event_kwh_pct = 0
        if free_kwh >= 0.05:
            event_kwh_pct = min(100, int(round((free_kwh / tot_cycle_kwh) * 100.0)))
            event_tag = f"{matched_lbl or 'Free Energy'} ({event_kwh_pct}% of load)"
        elif intel_kwh >= 0.05:
            event_kwh_pct = min(100, int(round((intel_kwh / tot_cycle_kwh) * 100.0)))
            event_tag = f"Smart Charge Slot ({event_kwh_pct}% of load)"
        elif solar_kwh >= tot_cycle_kwh * 0.40:
            event_kwh_pct = min(100, int(round((solar_kwh / tot_cycle_kwh) * 100.0)))
            event_tag = f"Solar Surplus ({event_kwh_pct}% of load)"

        if should_schedule and chosen_indices:
            queued_count += 1
            for j, q_idx in enumerate(chosen_indices):
                step_e = steps[j] if j < len(steps) else (prof["total_kwh"] / max(1, n_steps))
                scheduled_add_192[q_idx] += step_e
                phase_extra_kw_192[app.phase][q_idx] += step_e * 4.0
                out_idx = q_idx if int(slot_minutes) == 15 else (q_idx // 2)
                if 0 <= out_idx < num_out_slots:
                    load_add_out[out_idx] = round(load_add_out[out_idx] + step_e, 4)

        status_txt = (
            "Running"
            if is_running_now
            else (
                f"Scheduled · {best_start_dt.strftime('%H:%M')}"
                if (should_schedule and best_start_dt is not None)
                else (
                    f"Best: {best_start_dt.strftime('%H:%M')}"
                    if best_start_dt is not None
                    else "Idle"
                )
            )
        )

        rows.append(
            {
                "slot_id": app.slot_id,
                "name": app.name,
                "preset": app.preset,
                "preset_label": DEFERRABLE_PRESETS.get(app.preset, {}).get("label", app.preset),
                "mode": app.mode,
                "control_entity": app.control_entity,
                "ready_entity": app.ready_entity,
                "ready_state": ready_state,
                "programme_entity": app.programme_entity,
                "programme_options": prog_opts,
                "selected_programme": selected_prog,
                "power_entity": app.power_entity,
                "live_power_w": round(live_w, 0) if live_w is not None else None,
                "phase": app.phase,
                "earliest_start": app.earliest_start,
                "latest_finish": app.latest_finish,
                "window_label": (
                    "Anytime (24h)"
                    if (e_min == l_min or (e_min == 0 and l_min >= 1435))
                    else f"{app.earliest_start}–{app.latest_finish}"
                ),
                "recurring": app.recurring,
                "queued": is_manual_queued,
                "scheduled": bool(should_schedule and chosen_indices),
                "running": is_running_now,
                "status": status_txt,
                "best_start_iso": best_start_dt.isoformat() if best_start_dt else None,
                "best_end_iso": best_end_dt.isoformat() if best_end_dt else None,
                "best_start_label": best_start_dt.strftime("%H:%M") if best_start_dt else "—",
                "best_end_label": best_end_dt.strftime("%H:%M") if best_end_dt else "—",
                "delay_hrs": delay_hrs,
                "est_cost_p": round(best_cost_p, 1),
                "run_now_cost_p": round(run_now_cost_p, 1),
                "savings_p": savings_p,
                "event_tag": event_tag,
                "event_kwh_pct": event_kwh_pct,
                "scheduled_slots_15m": chosen_indices if should_schedule else [],
                "profile": prof,
            }
        )

    payload = {
        "configured_count": len(apps),
        "queued_count": queued_count,
        "appliances": rows,
        "load_add_slots": load_add_out,
    }
    coordinator.data["deferrable_appliances"] = payload
    return payload


async def _async_notify_appliance(
    coordinator: GridIQCoordinator, title: str, message: str, *, tag: str
) -> None:
    try:
        await async_deliver_notification(
            coordinator,
            title=title,
            message=message,
            notification_id=f"gridiq_def_{tag}",
            category="smart_loads",
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ deferrable appliance notification skipped (%s): %s", tag, err)


async def async_execute_deferrable_appliances(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
    shadow_active: bool = False,
) -> list[str]:
    """Trigger due appliances, send queue/shift/start notifications, and stop finished switches safely."""
    payload = coordinator.data.get("deferrable_appliances")
    if not isinstance(payload, dict) or not payload.get("appliances"):
        return []
    now_dt = (now or dt_util.now()).replace(tzinfo=None, microsecond=0)
    now_m = time.monotonic()
    apps_by_id = {a.slot_id: a for a in get_configured_deferrable_appliances(coordinator.config)}
    store = _ensure_def_storage(coordinator)
    queue_map: dict[str, Any] = store["queue"]
    actions: list[str] = []
    dirty = False

    for row in payload["appliances"]:
        sid = row["slot_id"]
        app = apps_by_id.get(sid)
        if app is None:
            continue
        q_rec = queue_map.setdefault(sid, {})
        best_s_iso = row.get("best_start_iso")
        best_e_iso = row.get("best_end_iso")
        best_s = datetime.datetime.fromisoformat(best_s_iso) if best_s_iso else None
        best_e = datetime.datetime.fromisoformat(best_e_iso) if best_e_iso else None

        # 1. Auto-resend notification if scheduled start shifted by >= 30 minutes
        if row.get("scheduled") and best_s is not None and app.notify_on_shift:
            prev_iso = q_rec.get("last_notified_start_iso")
            last_notif_m = float(q_rec.get("last_shift_notify_mono") or -1e9)
            if prev_iso and prev_iso != best_s_iso:
                try:
                    prev_dt = datetime.datetime.fromisoformat(str(prev_iso))
                    shift_min = abs((best_s - prev_dt).total_seconds()) / 60.0
                except ValueError:
                    shift_min = 0.0
                if shift_min >= DEF_NOTIFY_SHIFT_THRESHOLD_MIN and (now_m - last_notif_m) >= DEF_NOTIFY_SHIFT_COOLDOWN_S:
                    sav = float(row.get("savings_p") or 0.0)
                    ev_note = f"{row['event_tag']} · " if row.get("event_tag") else ""
                    msg = (
                        f"{app.name} best start moved from {prev_dt.strftime('%H:%M')} → {best_s.strftime('%H:%M')} "
                        f"({ev_note}est. {row['est_cost_p']:.0f}p · saves ~{sav:.0f}p vs. running now)."
                    )
                    await _async_notify_appliance(
                        coordinator,
                        f"GridIQ: {app.name} Start Updated ({best_s.strftime('%H:%M')})",
                        msg,
                        tag=f"{sid}_shift",
                    )
                    q_rec["last_notified_start_iso"] = best_s_iso
                    q_rec["last_shift_notify_mono"] = now_m
                    actions.append(f"notify_shift:{sid}->{best_s.strftime('%H:%M')}")
                    dirty = True

        # 2. Safe end-of-cycle switch OFF (only for switches GridIQ turned ON, NEVER mid-cycle if Shelly > 15W!)
        if q_rec.get("gridiq_started_switch") and app.control_entity and app.control_entity.startswith(("switch.", "input_boolean.")):
            end_iso = q_rec.get("started_end_iso")
            end_dt = datetime.datetime.fromisoformat(end_iso) if end_iso else None
            live_w = _read_power_w(coordinator, app.power_entity)
            past_end = end_dt is not None and now_dt >= end_dt
            still_drawing = live_w is not None and live_w > _CYCLE_IDLE_W
            if past_end and not still_drawing and not shadow_active:
                dom = app.control_entity.split(".", 1)[0]
                await coordinator.hass.services.async_call(
                    dom, "turn_off", {"entity_id": app.control_entity}, blocking=True
                )
                q_rec["gridiq_started_switch"] = False
                q_rec["running"] = False
                q_rec["queued"] = False
                actions.append(f"switch_off:{sid}")
                dirty = True
                continue

        # 3. Start-time trigger or reminder when optimal slot arrives
        if row.get("scheduled") and best_s is not None and now_dt >= best_s and not q_rec.get("running"):
            if q_rec.get("triggered_start_iso") == best_s_iso:
                continue
            if app.mode == DEF_MODE_NOTIFY_ONLY:
                if app.notify_on_start:
                    await _async_notify_appliance(
                        coordinator,
                        f"GridIQ: Start {app.name} Now",
                        f"Optimal cheap slot started ({best_s.strftime('%H:%M')}–{row['best_end_label']} · est. {row['est_cost_p']:.0f}p).",
                        tag=f"{sid}_start",
                    )
                    actions.append(f"notify_start:{sid}")
                q_rec["triggered_start_iso"] = best_s_iso
                q_rec["queued"] = False
                dirty = True
            elif not shadow_active and app.control_entity:
                if app.mode in (DEF_MODE_SWITCH, DEF_MODE_INTERRUPTIBLE) and app.control_entity.startswith(("switch.", "input_boolean.")):
                    dom = app.control_entity.split(".", 1)[0]
                    await coordinator.hass.services.async_call(
                        dom, "turn_on", {"entity_id": app.control_entity}, blocking=True
                    )
                    q_rec["gridiq_started_switch"] = True
                    q_rec["started_end_iso"] = best_e.isoformat() if best_e else None
                    q_rec["running"] = True
                    q_rec["triggered_start_iso"] = best_s_iso
                    actions.append(f"switch_on:{sid}")
                    record_decision_event(
                        coordinator,
                        category="loads",
                        title=f"Scheduled Appliance ON: {app.name}",
                        detail=f"Started {app.name} at optimal slot ({best_s.strftime('%H:%M')} · est. {row['est_cost_p']:.0f}p).",
                        severity="ok",
                        dedupe_key=f"def_{sid}",
                    )
                    dirty = True
                elif app.mode == DEF_MODE_BUTTON_SCRIPT:
                    ready_ok = _is_ready_sensor_on(coordinator, app.ready_entity)
                    if ready_ok is False:
                        continue
                    # Brand-neutral programme selection: if a select/input_select entity is mapped & option chosen,
                    # write it right before pressing Start (works with Miele Mobile Control, Miele@LAN, Home Connect, LG ThinQ, SmartThings)
                    desired_prog = str(q_rec.get("selected_programme") or "").strip()
                    if app.programme_entity and desired_prog and app.programme_entity.startswith(("select.", "input_select.")):
                        cur_prog, avail_progs = _read_programme_select(coordinator, app.programme_entity)
                        if (not avail_progs or desired_prog in avail_progs) and cur_prog != desired_prog:
                            p_dom = app.programme_entity.split(".", 1)[0]
                            await coordinator.hass.services.async_call(
                                p_dom,
                                "select_option",
                                {"entity_id": app.programme_entity, "option": desired_prog},
                                blocking=True,
                            )
                            actions.append(f"select_prog:{sid}={desired_prog}")
                            await asyncio.sleep(0.2)
                    dom = app.control_entity.split(".", 1)[0]
                    if dom == "button":
                        await coordinator.hass.services.async_call("button", "press", {"entity_id": app.control_entity}, blocking=True)
                    elif dom == "script":
                        await coordinator.hass.services.async_call("script", "turn_on", {"entity_id": app.control_entity}, blocking=True)
                    q_rec["triggered_start_iso"] = best_s_iso
                    q_rec["queued"] = False
                    actions.append(f"trigger:{sid}")
                    dirty = True
                if app.notify_on_start:
                    await _async_notify_appliance(
                        coordinator,
                        f"GridIQ: Started {app.name}",
                        f"Automatically started {app.name} in optimal slot ({best_s.strftime('%H:%M')} · est. {row['est_cost_p']:.0f}p).",
                        tag=f"{sid}_start",
                    )

    if dirty:
        await coordinator.storage.async_save()
    return actions


async def async_queue_deferrable_appliance(
    coordinator: GridIQCoordinator, slot_id: str
) -> dict[str, Any]:
    """Queue an appliance for its next optimal run, refresh plan, and send immediate delay-start alert."""
    apps = {a.slot_id: a for a in get_configured_deferrable_appliances(coordinator.config)}
    app = apps.get(slot_id)
    if app is None:
        return {"ok": False, "error": f"Unknown appliance slot '{slot_id}'."}
    store = _ensure_def_storage(coordinator)
    q_rec = store["queue"].setdefault(slot_id, {})
    q_rec["queued"] = True
    q_rec["running"] = False
    q_rec["triggered_start_iso"] = None
    await coordinator.storage.async_save()
    await coordinator.async_run_tariff_simulation()

    payload = coordinator.data.get("deferrable_appliances") or {}
    row = next((r for r in payload.get("appliances", []) if r["slot_id"] == slot_id), None)
    if row and row.get("best_start_iso") and app.notify_on_queue:
        delay_txt = (
            f"set {row['delay_hrs']:.1f}h delay"
            if float(row.get("delay_hrs") or 0.0) >= 0.25
            else "start now"
        )
        ev_note = f"{row['event_tag']} · " if row.get("event_tag") else ""
        msg = (
            f"Best start for {app.name}: {row['best_start_label']} ({delay_txt} · {ev_note}"
            f"est. {row['est_cost_p']:.0f}p, saves ~{row['savings_p']:.0f}p vs. running now)."
        )
        await _async_notify_appliance(
            coordinator,
            f"GridIQ: {app.name} Best Start {row['best_start_label']}",
            msg,
            tag=f"{slot_id}_queue",
        )
        q_rec["last_notified_start_iso"] = row["best_start_iso"]
        await coordinator.storage.async_save()
    return {"ok": True, "appliance": row, "payload": payload}


async def async_cancel_deferrable_appliance(
    coordinator: GridIQCoordinator, slot_id: str
) -> dict[str, Any]:
    """Cancel a queued deferrable appliance and refresh the 48h plan."""
    store = _ensure_def_storage(coordinator)
    q_rec = store["queue"].setdefault(slot_id, {})
    q_rec["queued"] = False
    q_rec["last_notified_start_iso"] = None
    await coordinator.storage.async_save()
    await coordinator.async_run_tariff_simulation()
    return {"ok": True, "payload": coordinator.data.get("deferrable_appliances") or {}}


async def async_save_deferrable_profile(
    coordinator: GridIQCoordinator,
    slot_id: str,
    *,
    profile_mode: str | None = None,
    custom_steps_15m: list[float] | None = None,
    reset_learned: bool = False,
    programme: str | None = None,
) -> dict[str, Any]:
    """Save user-edited 15-minute bar curve or mode (`auto`/`preset`/`custom`), or reset learned cycles (per-programme when active)."""
    store = _ensure_def_storage(coordinator)
    p_root = store["profiles"].setdefault(slot_id, {})
    prog_key = _normalize_programme_key(programme)
    if not prog_key:
        q_slot = store["queue"].get(slot_id)
        if isinstance(q_slot, dict):
            prog_key = _normalize_programme_key(q_slot.get("selected_programme"))
    p_rec = (
        p_root.setdefault("by_programme", {}).setdefault(prog_key, {})
        if prog_key
        else p_root
    )
    if reset_learned:
        p_rec["learned_steps_15m"] = []
        p_rec["learned_cycles"] = 0
        p_rec.pop("last_learned_iso", None)
    if profile_mode in (DEF_PROFILE_MODE_AUTO, DEF_PROFILE_MODE_PRESET, DEF_PROFILE_MODE_CUSTOM):
        p_rec["profile_mode"] = profile_mode
    if custom_steps_15m is not None:
        clean = [round(max(0.0, min(4.0, float(v))), 4) for v in custom_steps_15m[:48]]
        if clean:
            p_rec["custom_steps_15m"] = clean
            if profile_mode is None:
                p_rec["profile_mode"] = DEF_PROFILE_MODE_CUSTOM
    await coordinator.storage.async_save()
    await coordinator.async_run_tariff_simulation()
    return {"ok": True, "payload": coordinator.data.get("deferrable_appliances") or {}}


async def async_set_deferrable_programme(
    coordinator: GridIQCoordinator, slot_id: str, option: str
) -> dict[str, Any]:
    """Store chosen programme for an appliance slot, write it to the select entity, and swap the 15-min curve."""
    apps = {a.slot_id: a for a in get_configured_deferrable_appliances(coordinator.config)}
    app = apps.get(slot_id)
    if app is None:
        return {"ok": False, "error": f"Unknown appliance slot '{slot_id}'."}
    chosen = str(option or "").strip()
    store = _ensure_def_storage(coordinator)
    q_rec = store["queue"].setdefault(slot_id, {})
    q_rec["selected_programme"] = chosen
    applied_now = False
    if (
        chosen
        and app.programme_entity
        and app.programme_entity.startswith(("select.", "input_select."))
    ):
        cur_prog, avail_progs = _read_programme_select(coordinator, app.programme_entity)
        if (not avail_progs or chosen in avail_progs) and cur_prog != chosen:
            try:
                p_dom = app.programme_entity.split(".", 1)[0]
                await coordinator.hass.services.async_call(
                    p_dom,
                    "select_option",
                    {"entity_id": app.programme_entity, "option": chosen},
                    blocking=True,
                )
                applied_now = True
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GridIQ deferrable programme write deferred (%s): %s", slot_id, err)
    await coordinator.storage.async_save()
    await coordinator.async_run_tariff_simulation()
    return {
        "ok": True,
        "applied_now": applied_now,
        "selected_programme": chosen,
        "payload": coordinator.data.get("deferrable_appliances") or {},
    }


async def async_handback_deferrable_appliances(
    coordinator: GridIQCoordinator, *, reason: str = "GridIQ unloaded"
) -> int:
    """Turn off any deferrable appliance switches that GridIQ turned ON during unload/stop."""
    apps = {a.slot_id: a for a in get_configured_deferrable_appliances(coordinator.config)}
    store = _ensure_def_storage(coordinator)
    queue_map: dict[str, Any] = store["queue"]
    changed = 0
    for sid, q_rec in list(queue_map.items()):
        if not isinstance(q_rec, dict) or not q_rec.get("gridiq_started_switch"):
            continue
        app = apps.get(sid)
        q_rec["gridiq_started_switch"] = False
        q_rec["running"] = False
        if app and app.control_entity and app.control_entity.startswith(("switch.", "input_boolean.")):
            dom = app.control_entity.split(".", 1)[0]
            await coordinator.hass.services.async_call(
                dom, "turn_off", {"entity_id": app.control_entity}, blocking=True
            )
            changed += 1
    if changed:
        await coordinator.storage.async_save()
    return changed
