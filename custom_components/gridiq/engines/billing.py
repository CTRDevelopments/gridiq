"""Native daily electricity billing, rate resolution, and cost accumulator."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from .. import const
from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_GRID_POWER,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_OFFPEAK_SCHEDULE,
)
from .helpers import extract_free_energy_sessions, extract_rates_lookup

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)


def _to_gbp_rate(raw_value: float, pence_threshold: float = 1.0) -> float:
    """Normalize a tariff rate to GBP/kWh (handles either GBP or pence inputs)."""
    return (raw_value / 100.0) if abs(raw_value) >= pence_threshold else raw_value


def _resolve_active_rates(
    coordinator: GridIQCoordinator, now_naive
) -> tuple[float, str, float, str]:
    """Return (import_rate_gbp, import_mode, export_rate_gbp, export_mode)."""
    controls = coordinator.controls
    active_strategy = str(controls.get("tariff_strategy", "Go + Agile Export (Hybrid)"))
    slot_dt_floor = now_naive.replace(minute=(now_naive.minute // 30) * 30, second=0, microsecond=0)
    today_date = now_naive.date()

    # --- 1. Active Export Rate (mirrors legacy sensor.active_export_rate) ---
    flat_export_raw = float(controls.get("flat_export_price", 0.12))
    flat_export_gbp = _to_gbp_rate(flat_export_raw, pence_threshold=1.0)
    use_agile_export = (
        "Agile Output" in active_strategy
        or "Agile Export" in active_strategy
        or "Pure Agile" in active_strategy
    )

    if use_agile_export:
        exp_lookup = extract_rates_lookup(coordinator, CONF_AGILE_EXPORT_RATES)
        if slot_dt_floor in exp_lookup:
            export_rate_gbp = float(exp_lookup[slot_dt_floor]) / 100.0
            export_mode = "Agile Export"
        else:
            export_rate_gbp = flat_export_gbp
            export_mode = "Flat Export (Agile Feed Fallback)"
    else:
        export_rate_gbp = flat_export_gbp
        export_mode = "Flat Export"

    # --- 2. Active Import Rate ---
    peak_gbp = _to_gbp_rate(float(controls.get("peak_buy_price", 0.24)), pence_threshold=1.0)
    offpeak_gbp = _to_gbp_rate(float(controls.get("offpeak_buy_price", 0.066)), pence_threshold=1.0)

    # Check active Free Energy session first
    is_in_free_window = False
    for st_dt, et_dt in extract_free_energy_sessions(coordinator):
        if st_dt.date() == today_date and st_dt <= now_naive < et_dt:
            is_in_free_window = True
            break

    # Check scheduled off-peak (mapped schedule entity or 23:30-05:30 fallback)
    if coordinator.get_entity_id(CONF_OFFPEAK_SCHEDULE):
        is_scheduled_offpeak = coordinator.is_on(CONF_OFFPEAK_SCHEDULE)
    else:
        h, m = now_naive.hour, now_naive.minute
        is_scheduled_offpeak = (h == 23 and m >= 30) or (0 <= h < 5) or (h == 5 and m < 30)

    is_intelligent_slot = coordinator.is_on(CONF_INTELLIGENT_DISPATCHING)
    is_pure_agile = "Pure Agile" in active_strategy or "Agile Import" in active_strategy

    if is_in_free_window:
        import_rate_gbp = 0.0
        import_mode = "Free Energy"
    elif is_pure_agile:
        agile_import_key = getattr(const, "CONF_AGILE_IMPORT_RATES", None)
        imp_lookup = (
            extract_rates_lookup(coordinator, agile_import_key) if agile_import_key else {}
        )
        if slot_dt_floor in imp_lookup:
            import_rate_gbp = float(imp_lookup[slot_dt_floor]) / 100.0
            import_mode = "Agile Import"
        elif is_scheduled_offpeak or is_intelligent_slot:
            import_rate_gbp = offpeak_gbp
            import_mode = "Off-Peak (Agile Fallback)"
        else:
            import_rate_gbp = peak_gbp
            import_mode = "Peak (Agile Fallback)"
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
    )


async def async_update_daily_billing(coordinator: GridIQCoordinator) -> None:
    """Integrate live grid import/export power against active rates into daily GBP totals."""
    now = dt_util.now().replace(tzinfo=None)
    date_str = now.strftime("%Y-%m-%d")
    controls = coordinator.controls

    standing_raw = float(controls.get("standing_charge", 0.60))
    standing_gbp = _to_gbp_rate(standing_raw, pence_threshold=5.0)

    import_rate_gbp, import_mode, export_rate_gbp, export_mode = _resolve_active_rates(
        coordinator, now
    )

    billing: dict = coordinator.storage.data.setdefault("daily_billing", {})

    # Initialize or roll over cleanly at midnight
    if billing.get("date") != date_str:
        if billing.get("date"):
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

        billing["date"] = date_str
        billing["standing_charge_gbp"] = round(standing_gbp, 4)
        billing["import_cost_gbp"] = 0.0
        billing["rebate_gbp"] = 0.0
        billing["import_kwh"] = 0.0
        billing["export_kwh"] = 0.0
        billing["peak_import_kwh"] = 0.0
        billing["offpeak_import_kwh"] = 0.0
        billing["free_import_kwh"] = 0.0
        coordinator._last_billing_ts = now

    billing["standing_charge_gbp"] = round(standing_gbp, 4)

    # Integrate energy delta since previous sample (+kW = grid import, -kW = grid export)
    last_ts = getattr(coordinator, "_last_billing_ts", None)
    if last_ts is None:
        coordinator._last_billing_ts = now
    else:
        elapsed_hrs = max(0.0, min(0.5, (now - last_ts).total_seconds() / 3600.0))
        coordinator._last_billing_ts = now

        if elapsed_hrs > 0.0:
            grid_kw = coordinator.get_power_kw(CONF_GRID_POWER, 0.0)
            if grid_kw > 0.0:
                delta_kwh = grid_kw * elapsed_hrs
                billing["import_kwh"] = round(float(billing.get("import_kwh", 0.0)) + delta_kwh, 5)
                billing["import_cost_gbp"] = round(
                    float(billing.get("import_cost_gbp", 0.0)) + (delta_kwh * import_rate_gbp), 6
                )
                if import_mode == "Free Energy":
                    billing["free_import_kwh"] = round(
                        float(billing.get("free_import_kwh", 0.0)) + delta_kwh, 5
                    )
                elif "Off-Peak" in import_mode or "Intelligent" in import_mode:
                    billing["offpeak_import_kwh"] = round(
                        float(billing.get("offpeak_import_kwh", 0.0)) + delta_kwh, 5
                    )
                else:
                    billing["peak_import_kwh"] = round(
                        float(billing.get("peak_import_kwh", 0.0)) + delta_kwh, 5
                    )
            elif grid_kw < 0.0:
                delta_kwh = abs(grid_kw) * elapsed_hrs
                billing["export_kwh"] = round(float(billing.get("export_kwh", 0.0)) + delta_kwh, 5)
                billing["rebate_gbp"] = round(
                    float(billing.get("rebate_gbp", 0.0)) + (delta_kwh * export_rate_gbp), 6
                )

    await coordinator.storage.async_save()

    total_spend_gbp = float(billing.get("import_cost_gbp", 0.0)) + standing_gbp
    total_rebate_gbp = float(billing.get("rebate_gbp", 0.0))
    net_cost_gbp = total_spend_gbp - total_rebate_gbp
    yesterday = billing.get("yesterday", {})

    coordinator.data["active_import_rate_gbp"] = import_rate_gbp
    coordinator.data["active_import_rate_attrs"] = {
        "rate_p_kwh": round(import_rate_gbp * 100.0, 2),
        "tariff_mode": import_mode,
        "last_updated": now.isoformat(),
    }

    coordinator.data["active_export_rate_gbp"] = export_rate_gbp
    coordinator.data["active_export_rate_attrs"] = {
        "rate_p_kwh": round(export_rate_gbp * 100.0, 2),
        "export_mode": export_mode,
        "last_updated": now.isoformat(),
    }

    coordinator.data["daily_electricity_spend_gbp"] = round(total_spend_gbp, 2)
    coordinator.data["daily_electricity_spend_attrs"] = {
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
        "export_kwh": round(float(billing.get("export_kwh", 0.0)), 3),
        "active_export_rate_gbp": export_rate_gbp,
        "yesterday_rebate_gbp": yesterday.get("rebate_gbp"),
        "last_updated": now.isoformat(),
    }

    coordinator.data["daily_net_electricity_cost_gbp"] = round(net_cost_gbp, 2)
    coordinator.data["daily_net_electricity_cost_attrs"] = {
        "daily_spend_gbp": round(total_spend_gbp, 2),
        "daily_rebate_gbp": round(total_rebate_gbp, 2),
        "yesterday_net_cost_gbp": yesterday.get("net_cost_gbp"),
        "last_updated": now.isoformat(),
    }
