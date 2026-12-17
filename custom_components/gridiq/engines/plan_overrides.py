"""Timed Plan Overrides & Quick Presets (auto-expiring, restart-safe, non-destructive)."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    PLAN_OVERRIDE_GUESTS_HIGH_LOAD,
    PLAN_OVERRIDE_HOLD_NO_EXPORT,
    PLAN_OVERRIDE_HOLIDAY_AWAY,
    PLAN_OVERRIDE_MIN_FROST_TEMP_C,
    PLAN_OVERRIDE_STORM_PREP,
    PLAN_OVERRIDE_TIMED_BOOST,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

# Metadata & defaults for all 5 Timed Plan Override presets
PLAN_OVERRIDE_PRESETS: dict[str, dict[str, Any]] = {
    PLAN_OVERRIDE_STORM_PREP: {
        "preset": PLAN_OVERRIDE_STORM_PREP,
        "label": "Storm / Backup Prep",
        "short_label": "Storm Prep",
        "icon": "⛈️",
        "description": "Charge from grid to 100%, hold elevated backup reserve (default 80%), and pause voluntary exports until the timer expires.",
        "default_duration_hours": 12.0,
        "min_duration_hours": 1.0,
        "max_duration_hours": 72.0,
        "default_reserve_soc_pct": 80.0,
        "default_target_soc_pct": 100.0,
        "default_block_export": True,
        "default_load_scale_mult": 1.0,
        "default_hp_temp_offset_c": 0.0,
        "default_pause_dhw": False,
    },
    PLAN_OVERRIDE_GUESTS_HIGH_LOAD: {
        "preset": PLAN_OVERRIDE_GUESTS_HIGH_LOAD,
        "label": "Guests / High-Load Day",
        "short_label": "High-Load Day",
        "icon": "🏠",
        "description": "Adds a temporary +25% household load buffer so the 48h DP plan, overnight target, and reserve floor protect against extra demand.",
        "default_duration_hours": None,  # Until midnight (23:59) by default
        "min_duration_hours": 1.0,
        "max_duration_hours": 48.0,
        "default_reserve_soc_pct": None,
        "default_target_soc_pct": None,
        "default_block_export": False,
        "default_load_scale_mult": 1.25,
        "default_hp_temp_offset_c": 0.0,
        "default_pause_dhw": False,
    },
    PLAN_OVERRIDE_HOLIDAY_AWAY: {
        "preset": PLAN_OVERRIDE_HOLIDAY_AWAY,
        "label": "Holiday / Away Mode",
        "short_label": "Holiday Away",
        "icon": "✈️",
        "description": "Drops household load forecast to 50%, relaxes heating targets by -4°C (14°C frost floor), pauses DHW boosts, and maximises export arbitrage.",
        "default_duration_hours": 72.0,
        "min_duration_hours": 6.0,
        "max_duration_hours": 720.0,  # Up to 30 days
        "default_reserve_soc_pct": None,
        "default_target_soc_pct": None,
        "default_block_export": False,
        "default_load_scale_mult": 0.50,
        "default_hp_temp_offset_c": -4.0,
        "default_pause_dhw": True,
    },
    PLAN_OVERRIDE_HOLD_NO_EXPORT: {
        "preset": PLAN_OVERRIDE_HOLD_NO_EXPORT,
        "label": "Hold Battery (No Export)",
        "short_label": "Hold Battery",
        "icon": "🛡️",
        "description": "Temporarily pauses voluntary battery export (0 kW) while keeping solar self-consumption and normal off-peak charging intact.",
        "default_duration_hours": 6.0,
        "min_duration_hours": 1.0,
        "max_duration_hours": 48.0,
        "default_reserve_soc_pct": None,
        "default_target_soc_pct": None,
        "default_block_export": True,
        "default_load_scale_mult": 1.0,
        "default_hp_temp_offset_c": 0.0,
        "default_pause_dhw": False,
    },
    PLAN_OVERRIDE_TIMED_BOOST: {
        "preset": PLAN_OVERRIDE_TIMED_BOOST,
        "label": "Timed Boost",
        "short_label": "Timed Boost",
        "icon": "⚡",
        "description": "One-off timed grid charge up to Target SoC (or timed export down to Reserve Floor), automatically returning to Auto when done.",
        "default_duration_hours": 2.0,
        "min_duration_hours": 0.5,
        "max_duration_hours": 24.0,
        "default_reserve_soc_pct": None,
        "default_target_soc_pct": 100.0,
        "default_block_export": False,
        "default_load_scale_mult": 1.0,
        "default_hp_temp_offset_c": 0.0,
        "default_pause_dhw": False,
    },
}


def _now_naive(now: datetime.datetime | None = None) -> datetime.datetime:
    if now is None:
        return dt_util.now().replace(tzinfo=None, microsecond=0)
    return now.replace(tzinfo=None, microsecond=0)


def _parse_iso_naive(ts_str: str | None) -> datetime.datetime | None:
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts_str)
        return dt.replace(tzinfo=None, microsecond=0)
    except ValueError:
        return None


def _format_remaining(rem_sec: float) -> str:
    mins = max(1, int(round(rem_sec / 60.0)))
    if mins < 60:
        return f"{mins}m left"
    hrs, rem_m = divmod(mins, 60)
    if hrs >= 48:
        days, rem_h = divmod(hrs, 24)
        return f"{days}d {rem_h}h left" if rem_h else f"{days}d left"
    return f"{hrs}h {rem_m}m left" if rem_m else f"{hrs}h left"


def get_active_plan_override(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any] | None:
    """Return active timed plan override with live remaining-time metadata, or None if inactive/expired."""
    raw = coordinator.storage.get_plan_override()
    if not raw or not raw.get("preset"):
        return None
    preset = str(raw.get("preset"))
    if preset not in PLAN_OVERRIDE_PRESETS:
        return None

    now_dt = _now_naive(now)
    exp_dt = _parse_iso_naive(raw.get("expires_at"))
    if exp_dt is None or now_dt >= exp_dt:
        return None

    rem_sec = (exp_dt - now_dt).total_seconds()
    same_day = exp_dt.date() == now_dt.date()
    ends_lbl = exp_dt.strftime("%H:%M") if same_day else exp_dt.strftime("%a %d %b %H:%M")
    return {
        **raw,
        "active": True,
        "remaining_minutes": max(1, int(round(rem_sec / 60.0))),
        "remaining_label": _format_remaining(rem_sec),
        "ends_label": ends_lbl,
    }


def check_and_prune_expired_override(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> bool:
    """Clear expired timed override from storage in-memory. Returns True if an active override just expired."""
    raw = coordinator.storage.get_plan_override()
    if not raw or not raw.get("preset"):
        return False
    now_dt = _now_naive(now)
    exp_dt = _parse_iso_naive(raw.get("expires_at"))
    if exp_dt is None or now_dt >= exp_dt:
        _LOGGER.info(
            "GridIQ timed plan override '%s' expired — returning automatically to Auto",
            raw.get("label") or raw.get("preset"),
        )
        coordinator.storage.clear_plan_override()
        coordinator.data["active_plan_override"] = None
        return True
    return False


def get_plan_override_payload(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Return active override + preset catalog for UI hydration."""
    active = get_active_plan_override(coordinator, now=now)
    return {
        "active": active,
        "presets": list(PLAN_OVERRIDE_PRESETS.values()),
    }


def build_plan_override_record(
    preset: str,
    *,
    duration_hours: float | None = None,
    until_midnight: bool = False,
    target_soc_pct: float | None = None,
    reserve_soc_pct: float | None = None,
    load_scale_pct: float | None = None,
    action: str | None = None,
    note: str = "",
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Validate and construct a persisted timed plan override record."""
    p_key = str(preset or "").strip().lower()
    if p_key not in PLAN_OVERRIDE_PRESETS:
        raise ValueError(
            f"Unknown plan override preset '{preset}'. Valid presets: {', '.join(PLAN_OVERRIDE_PRESETS)}"
        )

    meta = PLAN_OVERRIDE_PRESETS[p_key]
    now_dt = _now_naive(now)

    if until_midnight or (duration_hours is None and meta["default_duration_hours"] is None):
        exp_dt = now_dt.replace(hour=23, minute=59, second=0, microsecond=0)
        if exp_dt <= now_dt + datetime.timedelta(minutes=5):
            exp_dt += datetime.timedelta(days=1)
        eff_hrs = round((exp_dt - now_dt).total_seconds() / 3600.0, 2)
    else:
        raw_hrs = float(duration_hours if duration_hours is not None else meta["default_duration_hours"])
        eff_hrs = max(float(meta["min_duration_hours"]), min(float(meta["max_duration_hours"]), raw_hrs))
        exp_dt = now_dt + datetime.timedelta(minutes=int(round(eff_hrs * 60.0)))

    act = str(action or "charge").strip().lower()
    if act not in ("charge", "export"):
        act = "charge"

    block_export = bool(meta["default_block_export"])
    load_scale_mult = float(meta["default_load_scale_mult"])
    if load_scale_pct is not None:
        load_scale_mult = max(0.30, min(2.00, float(load_scale_pct) / 100.0))

    hp_offset_c = float(meta["default_hp_temp_offset_c"])
    pause_dhw = bool(meta["default_pause_dhw"])

    eff_reserve_soc: float | None = meta["default_reserve_soc_pct"]
    eff_target_soc: float | None = meta["default_target_soc_pct"]
    force_action: str | None = None

    if p_key == PLAN_OVERRIDE_STORM_PREP:
        eff_reserve_soc = max(
            30.0,
            min(100.0, float(reserve_soc_pct if reserve_soc_pct is not None else 80.0)),
        )
        eff_target_soc = max(
            eff_reserve_soc,
            min(100.0, float(target_soc_pct if target_soc_pct is not None else 100.0)),
        )
        force_action = "charge"
        block_export = True
        summary = f"Charging to {eff_target_soc:.0f}% · holding {eff_reserve_soc:.0f}% reserve · export paused"
    elif p_key == PLAN_OVERRIDE_GUESTS_HIGH_LOAD:
        pct_lbl = int(round(load_scale_mult * 100.0))
        summary = f"Temporary {pct_lbl}% household load forecast buffer"
    elif p_key == PLAN_OVERRIDE_HOLIDAY_AWAY:
        pct_lbl = int(round(load_scale_mult * 100.0))
        summary = f"{pct_lbl}% away load · HP {hp_offset_c:+.0f}°C (≥{PLAN_OVERRIDE_MIN_FROST_TEMP_C:.0f}°C frost guard) · DHW paused"
    elif p_key == PLAN_OVERRIDE_HOLD_NO_EXPORT:
        block_export = True
        if reserve_soc_pct is not None:
            eff_reserve_soc = max(10.0, min(95.0, float(reserve_soc_pct)))
            summary = f"Voluntary export paused (0 kW) · holding ≥{eff_reserve_soc:.0f}% reserve"
        else:
            summary = "Voluntary battery export paused (0 kW) · solar self-use active"
    else:  # PLAN_OVERRIDE_TIMED_BOOST
        force_action = act
        if act == "export":
            eff_reserve_soc = max(
                10.0,
                min(90.0, float(reserve_soc_pct if reserve_soc_pct is not None else (target_soc_pct if target_soc_pct is not None else 20.0))),
            )
            eff_target_soc = None
            block_export = False
            summary = f"Timed export down to {eff_reserve_soc:.0f}% reserve floor"
        else:
            eff_target_soc = max(
                20.0,
                min(100.0, float(target_soc_pct if target_soc_pct is not None else 100.0)),
            )
            eff_reserve_soc = None
            block_export = True
            summary = f"Timed grid charge up to {eff_target_soc:.0f}% SoC"

    clean_note = str(note or "").strip()[:120]
    if clean_note:
        summary = f"{summary} ({clean_note})"

    return {
        "preset": p_key,
        "label": meta["label"],
        "short_label": meta["short_label"],
        "icon": meta["icon"],
        "summary": summary,
        "started_at": now_dt.isoformat(),
        "expires_at": exp_dt.isoformat(),
        "duration_hours": eff_hrs,
        "action": force_action,
        "target_soc_pct": eff_target_soc,
        "min_soc_floor_pct": eff_reserve_soc,
        "block_export": block_export,
        "load_scale_mult": round(load_scale_mult, 3),
        "hp_temp_offset_c": round(hp_offset_c, 1),
        "pause_dhw": pause_dhw,
        "note": clean_note,
    }


async def async_set_plan_override(
    coordinator: GridIQCoordinator,
    preset: str,
    *,
    duration_hours: float | None = None,
    until_midnight: bool = False,
    target_soc_pct: float | None = None,
    reserve_soc_pct: float | None = None,
    load_scale_pct: float | None = None,
    action: str | None = None,
    note: str = "",
    replan_now: bool = True,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Activate and persist a timed plan override, then trigger immediate replan & dispatch."""
    rec = build_plan_override_record(
        preset,
        duration_hours=duration_hours,
        until_midnight=until_midnight,
        target_soc_pct=target_soc_pct,
        reserve_soc_pct=reserve_soc_pct,
        load_scale_pct=load_scale_pct,
        action=action,
        note=note,
        now=now,
    )
    coordinator.storage.set_plan_override(rec)
    await coordinator.storage.async_save()
    active = get_active_plan_override(coordinator, now=now)
    coordinator.data["active_plan_override"] = active
    _LOGGER.info(
        "GridIQ activated timed plan override '%s' until %s: %s",
        rec["label"],
        rec["expires_at"],
        rec["summary"],
    )
    if replan_now:
        await _async_replan_after_override_change(coordinator)
    return active or rec


async def async_clear_plan_override(
    coordinator: GridIQCoordinator,
    *,
    replan_now: bool = True,
) -> None:
    """Cancel any active timed plan override and return cleanly to Auto."""
    prev = coordinator.storage.get_plan_override()
    coordinator.storage.clear_plan_override()
    await coordinator.storage.async_save()
    coordinator.data["active_plan_override"] = None
    if prev:
        _LOGGER.info("GridIQ cleared timed plan override '%s'", prev.get("label") or prev.get("preset"))
    if replan_now:
        await _async_replan_after_override_change(coordinator)


async def _async_replan_after_override_change(coordinator: GridIQCoordinator) -> None:
    """Re-run affected planning & dispatch loops after activating, clearing, or expiring an override."""
    try:
        await coordinator.async_calculate_overnight_target()
        await coordinator.async_run_tariff_simulation()
        if coordinator.heat_pump_enabled:
            await coordinator.async_predict_heatpump_load()
            if coordinator.controls.get("mpc_master_switch", False):
                await coordinator.async_run_mpc_loop()
            await coordinator.async_optimize_dhw()
        await coordinator.async_run_dispatcher()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Post-override replan notice: %s", err)
