"""Native daily electricity billing with exact meter deltas and trapezoidal power fallback."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..adapters.tariffs.base_tariff import ResolvedTariffRates
from ..adapters.tariffs.catalog import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    TARIFF_PAIRING_MAP,
    get_pairing,
)
from ..adapters.tariffs.kraken_fetcher import resolve_pairing_rates
from ..const import (
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_EV_POWER,
    CONF_EV_WIRING_POSITION,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_PV_POWER,
    CONF_SMART_SLOT_SENSOR,
    CONF_OFFPEAK_SCHEDULE,
    CONF_TARIFF_REGION,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_TARIFF_REGION,
    EV_WIRING_AC_IN,
    EV_WIRING_AC_OUT,
)
from .helpers import (
    is_smart_slot_verified_for_billing,
    is_supplier_smart_slot_sensor_on,
    extract_free_energy_sessions,
    extract_rates_lookup,
    get_offpeak_windows,
    is_dt_in_offpeak,
    read_standing_charge_p,
)
from .inverter_adapter import read_inverter_telemetry

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_MAX_SINGLE_METER_STEP_KWH = 15.0
_MAX_RESET_FIRST_STEP_KWH = 1.0
_MAX_TRAPEZOID_GAP_HRS = 0.5


def empty_slot_actuals(slots_per_day: int = 48) -> list[dict[str, Any]]:
    """Return a clean daily actuals ledger (48 half-hour slots for UK; 96 quarter-hour slots for 15m EU)."""
    n = 96 if int(slots_per_day) == 96 else 48
    return [
        {
            "import_kwh": 0.0,
            "export_kwh": 0.0,
            "import_gbp": 0.0,
            "export_gbp": 0.0,
            "load_kwh": 0.0,
            "pv_kwh": 0.0,
            "start_soc": None,
            "end_soc": None,
            "import_mode": None,
            "import_rate_p": None,
            "has_data": False,
        }
        for _ in range(n)
    ]


def _resolve_billing_slot_minutes(
    coordinator: GridIQCoordinator, now_naive: datetime.datetime
) -> int:
    """Return active billing slot width in minutes (15 for 15-min EU spot feeds, 30 for UK)."""
    from ..adapters.tariffs.eu_spot_adapter import detect_active_slot_minutes

    return detect_active_slot_minutes(coordinator, base_date=now_naive.date())


def _mode_priority(mode: str | None) -> int:
    """Rank tariff window modes so special discounted windows are preserved within a slot."""
    if not mode:
        return 0
    if mode == "Free Energy":
        return 4
    if "Intelligent" in mode:
        return 3
    if "Off-Peak" in mode:
        return 2
    return 1


def _to_gbp_rate(raw_value: float, pence_threshold: float = 1.0) -> float:
    """Normalize a tariff rate to GBP/kWh (handles either GBP or pence inputs)."""
    return (raw_value / 100.0) if abs(raw_value) >= pence_threshold else raw_value


def _resolve_active_pairing_id(coordinator: GridIQCoordinator) -> str:
    """Resolve active pairing ID from config or legacy tariff_strategy select."""
    cfg_pid = str(coordinator.config.get(CONF_ACTIVE_TARIFF_PAIRING) or "").strip()
    if cfg_pid in TARIFF_PAIRING_MAP:
        return cfg_pid

    strat = str(coordinator.controls.get("tariff_strategy", ""))
    if strat in TARIFF_PAIRING_MAP:
        return strat
    by_label = next(
        (pid for pid, p in TARIFF_PAIRING_MAP.items() if p.label == strat),
        None,
    )
    if by_label:
        return by_label
    if "Pure Agile" in strat or "Agile Import" in strat:
        return "octopus_agile__agile_out"
    if "Agile" in strat:
        return "octopus_iog__agile_out"
    if "Outgoing" in strat:
        return "octopus_iog__outgoing_fixed"
    return DEFAULT_ACTIVE_TARIFF_PAIRING


def _get_cached_today_rates(
    coordinator: GridIQCoordinator, now_naive: datetime.datetime
) -> ResolvedTariffRates:
    """Return today's resolved active-account rates with 5-min/override-aware memoization."""
    date_str = now_naive.strftime("%Y-%m-%d")
    slot_min = _resolve_billing_slot_minutes(coordinator, now_naive)
    slots_per_hr = 60 // slot_min
    slot_bucket = (now_naive.hour * slots_per_hr) + (now_naive.minute // slot_min)
    pairing_id = _resolve_active_pairing_id(coordinator)
    region = str(coordinator.config.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
    enable_fc = bool(
        coordinator.config.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST)
    )
    controls = coordinator.controls
    manual_ovr = bool(controls.get("manual_rate_override", False))
    manual_sig = (
        (
            round(float(controls.get("peak_buy_price", 0.3426)), 4),
            round(float(controls.get("offpeak_buy_price", 0.066)), 4),
            round(float(controls.get("flat_export_price", 0.12)), 4),
            round(float(controls.get("standing_charge", 0.5075)), 4),
        )
        if manual_ovr
        else None
    )
    cache_sig = (date_str, slot_min, slot_bucket, pairing_id, region, enable_fc, manual_ovr, manual_sig)

    cached = getattr(coordinator, "_billing_rates_cache", None)
    if (
        isinstance(cached, tuple)
        and len(cached) == 2
        and cached[0] == cache_sig
        and isinstance(cached[1], ResolvedTariffRates)
    ):
        return cached[1]

    start_sim_dt = now_naive.replace(hour=0, minute=0, second=0, microsecond=0)
    resolved = resolve_pairing_rates(
        coordinator,
        pairing_id,
        start_sim_dt,
        region=region,
        enable_agile_forecast=enable_fc,
        is_active_pairing=True,
        num_slots=(1440 // slot_min) * 2,
        slot_minutes=slot_min,
    )
    coordinator._billing_rates_cache = (cache_sig, resolved)
    return resolved


def _seed_full_day_rate_arrays(
    coordinator: GridIQCoordinator,
    now_naive: datetime.datetime,
    fallback_import_p: float,
    fallback_export_p: float,
) -> tuple[list[float], list[float]]:
    """Build complete 48-slot import/export rate arrays for today (avoids flat Peak/Off-Peak poisoning)."""
    pairing_id = _resolve_active_pairing_id(coordinator)
    pairing = get_pairing(pairing_id)
    if (not pairing.is_custom) or pairing.is_international or bool(getattr(coordinator, "is_international", False)):
        try:
            rates = _get_cached_today_rates(coordinator, now_naive)
            spd = rates.slots_per_day
            if len(rates.import_p) >= spd and len(rates.export_p) >= spd:
                if spd == 96:
                    return (
                        [round(0.5 * (float(rates.import_p[2 * i]) + float(rates.import_p[2 * i + 1])), 2) for i in range(48)],
                        [round(0.5 * (float(rates.export_p[2 * i]) + float(rates.export_p[2 * i + 1])), 2) for i in range(48)],
                    )
                return (
                    [round(float(rates.import_p[i]), 2) for i in range(48)],
                    [round(float(rates.export_p[i]), 2) for i in range(48)],
                )
        except Exception:  # noqa: BLE001
            pass

    controls = coordinator.controls
    peak_p = round(_to_gbp_rate(float(controls.get("peak_buy_price", 0.24)), 1.0) * 100.0, 2)
    offpeak_p = round(_to_gbp_rate(float(controls.get("offpeak_buy_price", 0.066)), 1.0) * 100.0, 2)
    flat_exp_p = round(_to_gbp_rate(float(controls.get("flat_export_price", 0.12)), 1.0) * 100.0, 2)
    windows = get_offpeak_windows(coordinator)
    imp_lookup = extract_rates_lookup(coordinator, CONF_IMPORT_RATE_SENSOR)
    exp_lookup = extract_rates_lookup(coordinator, CONF_EXPORT_RATE_SENSOR)
    day_start = now_naive.replace(hour=0, minute=0, second=0, microsecond=0)

    imp_out: list[float] = []
    exp_out: list[float] = []
    for i in range(48):
        slot_dt = day_start + datetime.timedelta(minutes=30 * i)
        if slot_dt in imp_lookup:
            imp_out.append(round(float(imp_lookup[slot_dt]), 2))
        elif windows:
            imp_out.append(offpeak_p if is_dt_in_offpeak(slot_dt, windows) else peak_p)
        else:
            imp_out.append(round(fallback_import_p, 2))

        if slot_dt in exp_lookup:
            exp_out.append(round(float(exp_lookup[slot_dt]), 2))
        else:
            exp_out.append(flat_exp_p if flat_exp_p >= 0.0 else round(fallback_export_p, 2))
    return imp_out, exp_out


def _resolve_active_rates(
    coordinator: GridIQCoordinator, now_naive: datetime.datetime
) -> tuple[float, str, float, str, float, str]:
    """Return (import_gbp, import_mode, export_gbp, export_mode, standing_gbp, pairing_label)."""
    if getattr(coordinator, "is_offgrid_mode", False):
        return (
            0.0,
            "Off-Grid (No Utility Grid)",
            0.0,
            "No Export",
            0.0,
            "Off-Grid (Solar + Generator)",
        )
    controls = coordinator.controls
    pairing_id = _resolve_active_pairing_id(coordinator)
    pairing = get_pairing(pairing_id)
    today_date = now_naive.date()
    slot_idx = min(47, max(0, (now_naive.hour * 2) + (now_naive.minute // 30)))

    is_in_free_window = False
    for st_dt, et_dt in extract_free_energy_sessions(coordinator):
        if st_dt.date() == today_date and st_dt <= now_naive < et_dt:
            is_in_free_window = True
            break

    raw_intelligent_slot = bool(
        is_supplier_smart_slot_sensor_on(coordinator, now_naive)
        or coordinator.data.get("smart_slot_active", False)
    )
    is_intelligent_slot = bool(
        raw_intelligent_slot and is_smart_slot_verified_for_billing(coordinator, now_naive)
    )

    # Path 1: Multi-supplier catalog pairing (with BottlecapDave / Manual Override support)
    if not pairing.is_custom:
        rates = _get_cached_today_rates(coordinator, now_naive)
        export_rate_gbp = rates.export_p[slot_idx] / 100.0
        export_mode = (
            "Agile Export"
            if rates.export_is_dynamic
            else pairing.short_label.split("+")[-1].strip()
        )
        standing_gbp = (
            rates.standing_charge_p / 100.0
            if rates.standing_charge_p > 0.0
            else _to_gbp_rate(float(controls.get("standing_charge", 0.5075)), 5.0)
        )

        is_op_slot = bool(rates.offpeak_mask[slot_idx])
        if is_in_free_window:
            import_rate_gbp = 0.0
            import_mode = "Free Energy"
        elif (
            rates.supports_smart_slots
            and is_intelligent_slot
            and (not is_op_slot)
        ):
            cheap_p = min(rates.import_p[:48]) if rates.import_p else 7.0
            import_rate_gbp = cheap_p / 100.0
            import_mode = "Intelligent Smart Slot"
        elif is_op_slot:
            import_rate_gbp = rates.import_p[slot_idx] / 100.0
            import_mode = (
                "Agile Import" if rates.import_is_dynamic else "Scheduled Off-Peak"
            )
        else:
            import_rate_gbp = rates.import_p[slot_idx] / 100.0
            import_mode = "Agile Import" if rates.import_is_dynamic else "Peak"

        return (
            round(import_rate_gbp, 4),
            import_mode,
            round(export_rate_gbp, 4),
            export_mode,
            round(standing_gbp, 4),
            pairing.label,
        )

    # Path 2: Custom / Manual / EU Spot / HA Sensor-Fed pairing
    active_strategy = str(controls.get("tariff_strategy", ""))
    slot_min = _resolve_billing_slot_minutes(coordinator, now_naive)
    slot_dt_floor = now_naive.replace(
        minute=(now_naive.minute // slot_min) * slot_min, second=0, microsecond=0
    )
    ha_sc_p = read_standing_charge_p(coordinator)
    if ha_sc_p is not None:
        standing_gbp = ha_sc_p / 100.0
    else:
        standing_raw = float(controls.get("standing_charge", 0.5075))
        standing_gbp = _to_gbp_rate(standing_raw, pence_threshold=5.0)

    flat_export_raw = float(controls.get("flat_export_price", 0.12))
    flat_export_gbp = _to_gbp_rate(flat_export_raw, pence_threshold=1.0)
    is_eu = bool(getattr(coordinator, "is_international", False)) or pairing.is_international
    if is_eu:
        from ..adapters.tariffs.eu_spot_adapter import extract_eu_spot_lookup

        imp_lookup, _, _ = extract_eu_spot_lookup(
            coordinator, CONF_IMPORT_RATE_SENSOR, direction="import", base_date=today_date, slot_minutes=slot_min
        )
        exp_lookup, _, _ = extract_eu_spot_lookup(
            coordinator, CONF_EXPORT_RATE_SENSOR, direction="export", base_date=today_date, slot_minutes=slot_min
        )
        if not exp_lookup and imp_lookup and not coordinator.get_entity_id(CONF_EXPORT_RATE_SENSOR):
            from ..const import CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE
            if float(coordinator.config.get(CONF_EU_EXPORT_SURCHARGE, DEFAULT_EU_EXPORT_SURCHARGE) or 0.0) != 0.0:
                exp_lookup, _, _ = extract_eu_spot_lookup(
                    coordinator, CONF_IMPORT_RATE_SENSOR, direction="export", base_date=today_date, slot_minutes=slot_min
                )
    else:
        exp_lookup = extract_rates_lookup(coordinator, CONF_EXPORT_RATE_SENSOR)
        imp_lookup = extract_rates_lookup(coordinator, CONF_IMPORT_RATE_SENSOR)

    if slot_dt_floor in exp_lookup:
        export_rate_gbp = float(exp_lookup[slot_dt_floor]) / 100.0
        export_mode = "Spot Export" if is_eu else "Sensor Export"
    else:
        export_rate_gbp = flat_export_gbp
        export_mode = "Flat Export"

    peak_gbp = _to_gbp_rate(float(controls.get("peak_buy_price", 0.24)), pence_threshold=1.0)
    offpeak_gbp = _to_gbp_rate(float(controls.get("offpeak_buy_price", 0.066)), pence_threshold=1.0)

    is_native_offpeak = is_dt_in_offpeak(now_naive, get_offpeak_windows(coordinator))
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_scheduled_offpeak = is_native_offpeak or coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        is_scheduled_offpeak = is_native_offpeak

    if is_in_free_window:
        import_rate_gbp = 0.0
        import_mode = "Free Energy"
    elif slot_dt_floor in imp_lookup and (
        is_eu or "Agile Import" in active_strategy or "Pure Agile" in active_strategy or not is_scheduled_offpeak
    ):
        import_rate_gbp = float(imp_lookup[slot_dt_floor]) / 100.0
        import_mode = "Spot Import" if is_eu else "Sensor Import"
    elif is_scheduled_offpeak:
        import_rate_gbp = offpeak_gbp
        import_mode = "Scheduled Off-Peak"
    elif is_intelligent_slot:
        import_rate_gbp = offpeak_gbp
        import_mode = "Intelligent Smart Slot"
    else:
        import_rate_gbp = peak_gbp
        import_mode = "Peak"

    return (
        round(import_rate_gbp, 4),
        import_mode,
        round(export_rate_gbp, 4),
        export_mode,
        round(standing_gbp, 4),
        pairing.label,
    )


def _trapezoid_split_kwh(p0_kw: float, p1_kw: float, dt_hrs: float) -> tuple[float, float]:
    """Return (import_kwh, export_kwh) over dt_hrs using trapezoidal integration (+ import, - export)."""
    if dt_hrs <= 0.0:
        return 0.0, 0.0

    if p0_kw >= 0.0 and p1_kw >= 0.0:
        return ((p0_kw + p1_kw) * 0.5) * dt_hrs, 0.0

    if p0_kw <= 0.0 and p1_kw <= 0.0:
        return 0.0, (abs(p0_kw + p1_kw) * 0.5) * dt_hrs

    denom = abs(p0_kw) + abs(p1_kw)
    if denom <= 1e-9:
        return 0.0, 0.0

    t0_hrs = dt_hrs * (abs(p0_kw) / denom)
    t1_hrs = dt_hrs - t0_hrs
    area0 = 0.5 * abs(p0_kw) * t0_hrs
    area1 = 0.5 * abs(p1_kw) * t1_hrs

    if p0_kw > 0.0:
        return area0, area1
    return area1, area0


def _consume_meter_delta(billing: dict, wm_key: str, curr_kwh: float | None) -> float:
    """Compute positive kWh delta from a daily energy meter, safe across midnight resets."""
    if curr_kwh is None or curr_kwh < 0.0:
        return 0.0

    prev_raw = billing.get(wm_key)
    if prev_raw is None:
        billing[wm_key] = round(curr_kwh, 5)
        return 0.0

    prev_kwh = float(prev_raw)
    billing[wm_key] = round(curr_kwh, 5)

    if curr_kwh > prev_kwh:
        delta = curr_kwh - prev_kwh
        return delta if delta < _MAX_SINGLE_METER_STEP_KWH else 0.0

    if curr_kwh < prev_kwh:
        return curr_kwh if 0.0 < curr_kwh <= _MAX_RESET_FIRST_STEP_KWH else 0.0

    return 0.0


def _ensure_today_bucket(
    coordinator: GridIQCoordinator, billing: dict, date_str: str, standing_gbp: float
) -> None:
    """Initialize or roll over the daily billing bucket while retaining meter watermarks."""
    if billing.get("date") == date_str:
        billing["standing_charge_gbp"] = round(standing_gbp, 4)
        if (
            not isinstance(billing.get("slot_actuals"), list)
            or len(billing["slot_actuals"]) != 48
        ):
            billing["slot_actuals"] = empty_slot_actuals()
        return

    if billing.get("date"):
        prev_date_str = str(billing.get("date"))
        prev_slots = billing.get("slot_actuals")
        if isinstance(prev_slots, list) and len(prev_slots) == 48:
            coordinator.storage.archive_flex_baseline_day(prev_date_str, prev_slots)
        prev_import_cost = float(billing.get("import_cost_gbp", 0.0))
        prev_standing = float(billing.get("standing_charge_gbp", standing_gbp))
        prev_spend = round(prev_import_cost + prev_standing, 4)
        prev_rebate = round(float(billing.get("rebate_gbp", 0.0)), 4)
        billing["yesterday"] = {
            "date": billing.get("date"),
            "spend_gbp": round(prev_spend, 2),
            "rebate_gbp": round(prev_rebate, 2),
            "net_cost_gbp": round(prev_spend - prev_rebate, 2),
            "import_kwh": round(float(billing.get("import_kwh", 0.0)), 3),
            "export_kwh": round(float(billing.get("export_kwh", 0.0)), 3),
        }
        prev_ledger_snapshot = {
            "date": prev_date_str,
            "spend_gbp": prev_spend,
            "rebate_gbp": prev_rebate,
            "standing_charge_gbp": prev_standing,
            "import_kwh": float(billing.get("import_kwh", 0.0)),
            "export_kwh": float(billing.get("export_kwh", 0.0)),
            "start_soc_pct": billing.get("start_soc_pct"),
            "start_soc_slot": billing.get("start_soc_slot"),
            "end_soc_pct": billing.get("end_soc_pct"),
            "live_ticks": int(billing.get("live_ticks", 0)),
            "shadow_ticks": int(billing.get("shadow_ticks", 0)),
            "override_ticks": int(billing.get("override_ticks", 0)),
            "active_pairing_id": billing.get("active_pairing_id"),
            "active_pairing_label": billing.get("active_pairing_label"),
            "forecast_load_kwh": billing.get("forecast_load_kwh"),
            "forecast_pv_kwh": billing.get("forecast_pv_kwh"),
            "slot_import_rates_p": list(billing.get("slot_import_rates_p") or []),
            "slot_export_rates_p": list(billing.get("slot_export_rates_p") or []),
            "slot_actuals": list(prev_slots) if isinstance(prev_slots, list) else [],
            "compare_tariff_rates": dict(billing.get("compare_tariff_rates") or {}),
        }
        try:
            from .savings_ledger import record_completed_day_ledger
            record_completed_day_ledger(coordinator, prev_ledger_snapshot)
        except Exception as err:  # pragma: no cover - defensive
            _LOGGER.warning("GridIQ daily savings ledger rollover failed: %s", err)

    billing["date"] = date_str
    billing["standing_charge_gbp"] = round(standing_gbp, 4)
    billing["import_cost_gbp"] = 0.0
    billing["rebate_gbp"] = 0.0
    billing["import_kwh"] = 0.0
    billing["export_kwh"] = 0.0
    billing["peak_import_kwh"] = 0.0
    billing["offpeak_import_kwh"] = 0.0
    billing["free_import_kwh"] = 0.0
    billing["slot_actuals"] = empty_slot_actuals()
    curr_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    billing["start_soc_pct"] = round(curr_soc, 1) if curr_soc is not None else None
    billing["start_soc_slot"] = None
    billing["end_soc_pct"] = billing["start_soc_pct"]
    billing["live_ticks"] = 0
    billing["shadow_ticks"] = 0
    billing["override_ticks"] = 0
    billing["forecast_load_kwh"] = None
    billing["forecast_pv_kwh"] = None
    billing["slot_import_rates_p"] = []
    billing["slot_export_rates_p"] = []
    billing["compare_tariff_rates"] = {}


def update_billing_in_memory(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
    settle_previous_rates: bool = False,
) -> None:
    """Update live rates and accumulate import/export kWh & GBP in RAM (no disk I/O)."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None)

    date_str = now.strftime("%Y-%m-%d")

    (
        new_import_rate,
        new_import_mode,
        new_export_rate,
        new_export_mode,
        standing_gbp,
        pairing_label,
    ) = _resolve_active_rates(coordinator, now)

    if settle_previous_rates and getattr(coordinator, "_last_billing_import_rate", None) is not None:
        eff_import_rate = float(coordinator._last_billing_import_rate)
        eff_import_mode = str(getattr(coordinator, "_last_billing_import_mode", new_import_mode))
        eff_export_rate = float(
            getattr(coordinator, "_last_billing_export_rate", new_export_rate)
        )
    else:
        eff_import_rate = new_import_rate
        eff_import_mode = new_import_mode
        eff_export_rate = new_export_rate

    coordinator._last_billing_import_rate = new_import_rate
    coordinator._last_billing_import_mode = new_import_mode
    coordinator._last_billing_export_rate = new_export_rate

    billing: dict = coordinator.storage.data.setdefault("daily_billing", {})
    _ensure_today_bucket(coordinator, billing, date_str, standing_gbp)

    has_import_meter = bool(coordinator.get_entity_id(CONF_GRID_IMPORT_DAILY))
    has_export_meter = bool(coordinator.get_entity_id(CONF_GRID_EXPORT_DAILY))

    delta_import_kwh = 0.0
    delta_export_kwh = 0.0

    if has_import_meter:
        curr_imp = coordinator.get_energy_kwh(CONF_GRID_IMPORT_DAILY)
        delta_import_kwh = _consume_meter_delta(billing, "last_import_meter_kwh", curr_imp)

    if has_export_meter:
        curr_exp = coordinator.get_energy_kwh(CONF_GRID_EXPORT_DAILY)
        delta_export_kwh = _consume_meter_delta(billing, "last_export_meter_kwh", curr_exp)

    if not has_import_meter or not has_export_meter:
        curr_grid_kw = coordinator.get_power_kw(CONF_GRID_POWER, 0.0)
        last_ts = getattr(coordinator, "_last_billing_power_ts", None)
        last_kw = getattr(coordinator, "_last_billing_power_kw", None)

        if last_ts is not None and last_kw is not None:
            dt_hrs = (now - last_ts).total_seconds() / 3600.0
            if 0.0 < dt_hrs <= _MAX_TRAPEZOID_GAP_HRS:
                trap_imp_kwh, trap_exp_kwh = _trapezoid_split_kwh(
                    float(last_kw), curr_grid_kw, dt_hrs
                )
                if not has_import_meter:
                    delta_import_kwh = trap_imp_kwh
                if not has_export_meter:
                    delta_export_kwh = trap_exp_kwh

        coordinator._last_billing_power_ts = now
        coordinator._last_billing_power_kw = curr_grid_kw

    now_slot_idx = min(47, max(0, (now.hour * 2) + (now.minute // 30)))
    if settle_previous_rates and (now.minute % 30 == 0) and now.second < 30:
        prev_dt = now - datetime.timedelta(seconds=max(1, now.second + 1))
        if prev_dt.strftime("%Y-%m-%d") == date_str:
            slot_idx = min(47, max(0, (prev_dt.hour * 2) + (prev_dt.minute // 30)))
        else:
            slot_idx = 0
    else:
        slot_idx = now_slot_idx

    slot_actuals: list[dict[str, Any]] = billing["slot_actuals"]
    slot_rec = slot_actuals[slot_idx]
    slot_rec["has_data"] = True

    if _mode_priority(eff_import_mode) >= _mode_priority(slot_rec.get("import_mode")):
        slot_rec["import_mode"] = eff_import_mode
        if float(slot_rec.get("import_kwh", 0.0)) <= 0.0:
            slot_rec["import_rate_p"] = round(eff_import_rate * 100.0, 2)

    curr_soc = coordinator.get_float(CONF_BATTERY_SOC, -1.0)
    if 0.0 <= curr_soc <= 100.0:
        if curr_soc >= 99.5:
            coordinator.storage.data["last_full_soc_ts"] = now.isoformat()
        soc_rounded = round(curr_soc, 1)
        if slot_rec.get("start_soc") is None:
            slot_rec["start_soc"] = soc_rounded
        slot_rec["end_soc"] = soc_rounded
        if now_slot_idx != slot_idx:
            next_rec = slot_actuals[now_slot_idx]
            next_rec["has_data"] = True
            if next_rec.get("start_soc") is None:
                next_rec["start_soc"] = soc_rounded
            next_rec["end_soc"] = soc_rounded
            if _mode_priority(new_import_mode) >= _mode_priority(next_rec.get("import_mode")):
                next_rec["import_mode"] = new_import_mode
                if float(next_rec.get("import_kwh", 0.0)) <= 0.0:
                    next_rec["import_rate_p"] = round(new_import_rate * 100.0, 2)

    if delta_import_kwh > 0.0:
        imp_cost_delta = delta_import_kwh * eff_import_rate
        billing["import_kwh"] = round(float(billing.get("import_kwh", 0.0)) + delta_import_kwh, 5)
        billing["import_cost_gbp"] = round(
            float(billing.get("import_cost_gbp", 0.0)) + imp_cost_delta, 6
        )
        new_slot_imp_kwh = round(float(slot_rec.get("import_kwh", 0.0)) + delta_import_kwh, 5)
        new_slot_imp_gbp = round(float(slot_rec.get("import_gbp", 0.0)) + imp_cost_delta, 6)
        slot_rec["import_kwh"] = new_slot_imp_kwh
        slot_rec["import_gbp"] = new_slot_imp_gbp
        if new_slot_imp_kwh > 0.0:
            slot_rec["import_rate_p"] = round((new_slot_imp_gbp / new_slot_imp_kwh) * 100.0, 2)
        if _mode_priority(eff_import_mode) >= _mode_priority(slot_rec.get("import_mode")):
            slot_rec["import_mode"] = eff_import_mode

        if eff_import_mode == "Free Energy":
            billing["free_import_kwh"] = round(
                float(billing.get("free_import_kwh", 0.0)) + delta_import_kwh, 5
            )
        elif "Off-Peak" in eff_import_mode or "Intelligent" in eff_import_mode:
            billing["offpeak_import_kwh"] = round(
                float(billing.get("offpeak_import_kwh", 0.0)) + delta_import_kwh, 5
            )
        else:
            billing["peak_import_kwh"] = round(
                float(billing.get("peak_import_kwh", 0.0)) + delta_import_kwh, 5
            )

    if delta_export_kwh > 0.0:
        exp_rebate_delta = delta_export_kwh * eff_export_rate
        billing["export_kwh"] = round(float(billing.get("export_kwh", 0.0)) + delta_export_kwh, 5)
        billing["rebate_gbp"] = round(
            float(billing.get("rebate_gbp", 0.0)) + exp_rebate_delta, 6
        )
        slot_rec["export_kwh"] = round(float(slot_rec.get("export_kwh", 0.0)) + delta_export_kwh, 5)
        slot_rec["export_gbp"] = round(float(slot_rec.get("export_gbp", 0.0)) + exp_rebate_delta, 6)

    # Integrate true total AC appliance demand (House + Heat Pump + EV + Diverter) & PV per slot.
    # Avoids mixing discrete grid energy meters with live DC battery watts so neither inverter
    # AC<->DC conversion heat losses nor export-meter step jitter inflate ledger load_kwh.
    inv_tel = read_inverter_telemetry(coordinator)
    from .secondary_battery import read_secondary_battery_telemetry

    sec_tel = read_secondary_battery_telemetry(coordinator)
    curr_pv_kw = max(0.0, inv_tel.pv_power_kw) + (sec_tel.pv_power_kw if sec_tel.enabled else 0.0)
    curr_batt_kw = inv_tel.battery_power_kw + (sec_tel.battery_power_kw if (sec_tel.enabled and sec_tel.online) else 0.0)
    curr_home_kw = max(0.0, inv_tel.home_power_kw)
    coordinator.data["total_home_power_kw"] = round(inv_tel.home_power_kw, 3)
    coordinator.data["total_grid_power_kw"] = round(inv_tel.grid_power_kw, 3)
    _ha_batt_kw = round(-inv_tel.battery_power_kw, 3)
    coordinator.data["battery_power_ha_kw"] = 0.0 if _ha_batt_kw == 0.0 else _ha_batt_kw
    coordinator.data["solar_pv_power_kw"] = round(curr_pv_kw, 3)

    if not inv_tel.home_power_derived:
        # Real AC load meter exists (e.g. 3-phase L1+L2+L3 or dedicated load CT)
        curr_load_kw = curr_home_kw
        ev_wiring = str(coordinator.config.get(CONF_EV_WIRING_POSITION) or EV_WIRING_AC_OUT)
        if ev_wiring == EV_WIRING_AC_IN and coordinator.get_entity_id(CONF_EV_POWER):
            curr_load_kw += max(0.0, coordinator.get_power_kw(CONF_EV_POWER, 0.0))
    else:
        # No AC load meter: compute on a single instantaneous power clock & adjust battery DC
        # power for inverter efficiency so AC<->DC conversion losses stay out of household load.
        from .battery_learner import get_effective_split_efficiencies

        _, inv_eff, _ = get_effective_split_efficiencies(coordinator)
        eff = max(0.70, min(1.0, float(inv_eff)))
        if curr_batt_kw > 0.0:
            batt_ac_kw = curr_batt_kw / eff
        elif curr_batt_kw < 0.0:
            batt_ac_kw = curr_batt_kw * eff
        else:
            batt_ac_kw = 0.0
        curr_load_kw = max(0.0, inv_tel.grid_power_kw + curr_pv_kw - batt_ac_kw)

    last_flow_ts = getattr(coordinator, "_last_billing_flow_ts", None)
    if last_flow_ts is not None:
        flow_dt_hrs = (now - last_flow_ts).total_seconds() / 3600.0
        if 0.0 < flow_dt_hrs <= _MAX_TRAPEZOID_GAP_HRS:
            prev_pv_kw = float(getattr(coordinator, "_last_billing_pv_kw", curr_pv_kw))
            prev_load_kw = float(getattr(coordinator, "_last_billing_load_kw", curr_load_kw))
            d_pv_kwh = max(0.0, 0.5 * (prev_pv_kw + curr_pv_kw) * flow_dt_hrs)
            d_load_kwh = max(0.0, 0.5 * (prev_load_kw + curr_load_kw) * flow_dt_hrs)
            slot_rec["pv_kwh"] = round(float(slot_rec.get("pv_kwh", 0.0)) + d_pv_kwh, 5)
            slot_rec["load_kwh"] = round(float(slot_rec.get("load_kwh", 0.0)) + d_load_kwh, 5)
    coordinator._last_billing_flow_ts = now
    coordinator._last_billing_pv_kw = curr_pv_kw
    coordinator._last_billing_batt_kw = curr_batt_kw
    coordinator._last_billing_home_kw = curr_home_kw
    coordinator._last_billing_load_kw = curr_load_kw

    coordinator.storage.record_flex_baseline_slot(
        date_str,
        slot_idx,
        float(slot_rec.get("import_kwh", 0.0)),
        float(slot_rec.get("export_kwh", 0.0)),
    )

    # Track daily SoC endpoints, operating mode, actual slot rates & comparison tariffs for midnight ledger
    live_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    if live_soc is not None:
        if billing.get("start_soc_pct") is None:
            billing["start_soc_pct"] = round(live_soc, 1)
            billing["start_soc_slot"] = now_slot_idx
        elif billing.get("start_soc_slot") is None:
            billing["start_soc_slot"] = now_slot_idx
        billing["end_soc_pct"] = round(live_soc, 1)
    billing["active_pairing_id"] = _resolve_active_pairing_id(coordinator)
    billing["active_pairing_label"] = pairing_label
    from .load_forecaster import get_shadow_mode_status
    if get_shadow_mode_status(coordinator, now=now)["active"]:
        billing["shadow_ticks"] = int(billing.get("shadow_ticks", 0)) + 1
    elif (
        str(coordinator.controls.get("ess_mode", "Auto")) != "Auto"
        or not bool(coordinator.controls.get("dispatcher_enable", True))
        or bool((coordinator.storage.get_plan_override() or {}).get("preset"))
    ):
        billing["override_ticks"] = int(billing.get("override_ticks", 0)) + 1
    else:
        billing["live_ticks"] = int(billing.get("live_ticks", 0)) + 1
    imp_arr = billing.get("slot_import_rates_p")
    exp_arr = billing.get("slot_export_rates_p")
    if (
        not isinstance(imp_arr, list)
        or len(imp_arr) != 48
        or not isinstance(exp_arr, list)
        or len(exp_arr) != 48
    ):
        seeded_imp, seeded_exp = _seed_full_day_rate_arrays(
            coordinator,
            now,
            round(new_import_rate * 100.0, 2),
            round(new_export_rate * 100.0, 2),
        )
        if not isinstance(imp_arr, list) or len(imp_arr) != 48:
            imp_arr = seeded_imp
            billing["slot_import_rates_p"] = imp_arr
        if not isinstance(exp_arr, list) or len(exp_arr) != 48:
            exp_arr = seeded_exp
            billing["slot_export_rates_p"] = exp_arr
    # Preserve effective weighted import rate actually paid in this slot (e.g. 7p smart slot!)
    if slot_rec.get("import_rate_p") is not None and float(slot_rec.get("import_kwh", 0.0)) > 0.0:
        imp_arr[slot_idx] = round(float(slot_rec["import_rate_p"]), 2)
    else:
        imp_arr[slot_idx] = round(eff_import_rate * 100.0, 2)
    exp_arr[slot_idx] = round(eff_export_rate * 100.0, 2)
    t_plans = coordinator.data.get("tariff_plans")
    if isinstance(t_plans, dict):
        cmp_map = billing.setdefault("compare_tariff_rates", {})
        for pid, pdata in t_plans.items():
            if not isinstance(pdata, dict):
                continue
            p_imp = pdata.get("import_p") or pdata.get("today_import_p")
            p_exp = pdata.get("export_p") or pdata.get("today_export_p")
            if isinstance(p_imp, list) and len(p_imp) >= 48 and isinstance(p_exp, list) and len(p_exp) >= 48:
                cmp_map[str(pid)] = {
                    "label": str(pdata.get("label") or pid),
                    "import_p": [float(x) for x in p_imp[:48]],
                    "export_p": [float(x) for x in p_exp[:48]],
                    "standing_p": float(pdata.get("standing_charge_p", standing_gbp * 100.0)),
                }
    if billing.get("forecast_pv_kwh") is None:
        sim_attrs = coordinator.data.get("simulator_attrs") or {}
        if sim_attrs.get("today_solar_kwh") is not None:
            billing["forecast_pv_kwh"] = round(float(sim_attrs["today_solar_kwh"]), 2)
        if sim_attrs.get("today_load_kwh") is not None:
            billing["forecast_load_kwh"] = round(float(sim_attrs["today_load_kwh"]), 2)

    total_spend_gbp = float(billing.get("import_cost_gbp", 0.0)) + standing_gbp
    total_rebate_gbp = float(billing.get("rebate_gbp", 0.0))
    net_cost_gbp = total_spend_gbp - total_rebate_gbp
    yesterday = billing.get("yesterday", {})

    import_source = "meter_delta" if has_import_meter else "trapezoidal_power"
    export_source = "meter_delta" if has_export_meter else "trapezoidal_power"

    coordinator.data["active_import_rate_gbp"] = new_import_rate
    coordinator.data["active_import_rate_attrs"] = {
        "rate_p_kwh": round(new_import_rate * 100.0, 2),
        "tariff_mode": new_import_mode,
        "active_pairing_label": pairing_label,
        "last_updated": now.isoformat(),
    }

    coordinator.data["active_export_rate_gbp"] = new_export_rate
    coordinator.data["active_export_rate_attrs"] = {
        "rate_p_kwh": round(new_export_rate * 100.0, 2),
        "export_mode": new_export_mode,
        "active_pairing_label": pairing_label,
        "last_updated": now.isoformat(),
    }

    coordinator.data["daily_electricity_spend_gbp"] = round(total_spend_gbp, 2)
    coordinator.data["daily_electricity_spend_attrs"] = {
        "import_source": import_source,
        "active_pairing_label": pairing_label,
        "import_cost_gbp": round(float(billing.get("import_cost_gbp", 0.0)), 4),
        "standing_charge_gbp": round(standing_gbp, 4),
        "import_kwh": round(float(billing.get("import_kwh", 0.0)), 3),
        "peak_import_kwh": round(float(billing.get("peak_import_kwh", 0.0)), 3),
        "offpeak_import_kwh": round(float(billing.get("offpeak_import_kwh", 0.0)), 3),
        "free_import_kwh": round(float(billing.get("free_import_kwh", 0.0)), 3),
        "yesterday_spend_gbp": yesterday.get("spend_gbp"),
        "last_updated": now.isoformat(),
    }

    coordinator.data["daily_electricity_rebate_gbp"] = round(total_rebate_gbp, 2)
    coordinator.data["daily_electricity_rebate_attrs"] = {
        "export_source": export_source,
        "active_pairing_label": pairing_label,
        "export_kwh": round(float(billing.get("export_kwh", 0.0)), 3),
        "active_export_rate_gbp": new_export_rate,
        "yesterday_rebate_gbp": yesterday.get("rebate_gbp"),
        "last_updated": now.isoformat(),
    }

    coordinator.data["daily_net_electricity_cost_gbp"] = round(net_cost_gbp, 2)
    coordinator.data["daily_net_electricity_cost_attrs"] = {
        "active_pairing_label": pairing_label,
        "daily_spend_gbp": round(total_spend_gbp, 2),
        "daily_rebate_gbp": round(total_rebate_gbp, 2),
        "import_source": import_source,
        "export_source": export_source,
        "yesterday_net_cost_gbp": yesterday.get("net_cost_gbp"),
        "last_updated": now.isoformat(),
    }


async def async_update_daily_billing(
    coordinator: GridIQCoordinator, settle_previous_rates: bool = False
) -> None:
    """Update daily billing totals and persist to Home Assistant storage."""
    update_billing_in_memory(coordinator, settle_previous_rates=settle_previous_rates)
    await coordinator.storage.async_save()
