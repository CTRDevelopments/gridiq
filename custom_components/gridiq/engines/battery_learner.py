"""Passive battery capacity, RTE, 7x6 SoC x Temp rate-curve, and pack thermal learner."""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_OUTDOOR_TEMP,
    CONF_PV_POWER,
    CONF_WEATHER_ENTITY,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_BATTERY_TEMP_C,
    DEFAULT_INVERTER_EFF,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_ROUND_TRIP_EFF,
)
from .inverter_adapter import get_active_inverter_adapter, read_inverter_telemetry

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_MIN_SWING_PCT = 25.0
_MAX_SAMPLE_GAP_HRS = 0.25
_MAX_RESTART_GAP_HRS = 0.50
_MAX_RESTART_SOC_JUMP_PCT = 4.0
_ACTIVE_POWER_THRESHOLD_KW = 0.4
_CAPACITY_OUTLIER_BAND = 0.15
_MIN_VALID_RTE = 0.65
_MAX_VALID_RTE = 0.98
_MIN_VALID_DC_RTE = 0.75
_MAX_VALID_DC_RTE = 0.995
_MIN_VALID_INV_EFF = 0.85
_MAX_VALID_INV_EFF = 0.995
_EWMA_ALPHA = 0.15
_CURVE_EWMA_ALPHA = 0.25
_CURVE_MIN_SAMPLES = 3
_MAX_LOOP_HOURS = 36.0

# Thermal enclosure & self-heating learning parameters
_IDLE_POWER_MAX_KW = 0.30
_IDLE_EQ_MIN_HOURS = 3.0
_IDLE_COOL_MIN_HOURS = 2.0
_IDLE_COOL_MIN_DROP_C = 0.8
_IDLE_COOL_MIN_DELTA_EQ_C = 2.0
_ACTIVE_HEAT_MIN_KW = 1.5
_ACTIVE_HEAT_MIN_HOURS = 0.75
_THERMAL_MIN_IDLE_SAMPLES = 24
_THERMAL_MIN_OUTDOOR_SPAN_C = 4.0
_THERMAL_HEAT_MIN_SAMPLES = 3
_THERMAL_HEAT_SAFETY_MULT = 0.85
_THERMAL_HEAT_MAX_CREDIT_C = 10.0
_THERMAL_TAU_MIN_HRS = 2.0
_THERMAL_TAU_MAX_HRS = 24.0
_THERMAL_K_HEAT_MAX = 0.25
_THERMAL_EWMA_ALPHA = 0.20

# 7 SoC buckets: (key, lo_inclusive, hi_exclusive, midpoint_pct)
SOC_BUCKETS: tuple[tuple[str, float, float, float], ...] = (
    ("0-20", 0.0, 20.0, 10.0),
    ("20-50", 20.0, 50.0, 35.0),
    ("50-75", 50.0, 75.0, 62.5),
    ("75-85", 75.0, 85.0, 80.0),
    ("85-90", 85.0, 90.0, 87.5),
    ("90-95", 90.0, 95.0, 92.5),
    ("95-100", 95.0, 100.01, 97.5),
)

# 6 Temperature bands (°C): (key, label, lo_inclusive, hi_exclusive, midpoint_c)
TEMP_BANDS: tuple[tuple[str, str, float, float, float], ...] = (
    ("lt0", "<0°C", -999.0, 0.0, -2.5),
    ("0_5", "0–5°C", 0.0, 5.0, 2.5),
    ("5_10", "5–10°C", 5.0, 10.0, 7.5),
    ("10_15", "10–15°C", 10.0, 15.0, 12.5),
    ("15_20", "15–20°C", 15.0, 20.0, 17.5),
    ("ge20", "≥20°C", 20.0, 999.0, 22.5),
)

_SOC_MIDS: tuple[float, ...] = tuple(b[3] for b in SOC_BUCKETS)
_TEMP_MIDS: tuple[float, ...] = tuple(b[4] for b in TEMP_BANDS)

# Safe default LFP/NMC BMS taper multipliers across 7 SoC buckets
_DEFAULT_CHARGE_SOC_MULT: tuple[float, ...] = (1.00, 1.00, 1.00, 0.95, 0.82, 0.52, 0.22)
_DEFAULT_DISCHARGE_SOC_MULT: tuple[float, ...] = (0.85, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00)

# Safe default BMS temperature throttling multipliers across 6 Temp bands
_DEFAULT_CHARGE_TEMP_MULT: dict[str, float] = {
    "lt0": 0.00,   # LFP freeze charge cutoff
    "0_5": 0.28,
    "5_10": 0.62,
    "10_15": 0.85,
    "15_20": 0.96,
    "ge20": 1.00,
}
_DEFAULT_DISCHARGE_TEMP_MULT: dict[str, float] = {
    "lt0": 0.55,
    "0_5": 0.78,
    "5_10": 0.90,
    "10_15": 0.96,
    "15_20": 0.99,
    "ge20": 1.00,
}

# Modes where GridIQ commands unthrottled full-rate charge or export
_UNTHROTTLED_CHARGE_MODES: frozenset[str] = frozenset(
    {
        "Manual Force Charge",
        "Force Charge",
        "Scheduled Charge",
        "Dynamic Smart Charge",
        "Scheduled DP Charge",
        "Peak Arbitrage Charge",
    }
)
_UNTHROTTLED_EXPORT_MODES: frozenset[str] = frozenset(
    {
        "Manual Force Export",
    }
)


def _default_thermal_model() -> dict[str, Any]:
    """Return conservative initial pack thermal model (zero assumed self-heating)."""
    return {
        "c0": None,
        "c_out": None,
        "tau_batt_hrs": 8.0,
        "k_heat": 0.0,
        "idle_samples": [],
        "tau_samples_count": 0,
        "heat_samples_count": 0,
        "thermal_runs": [],
    }


def get_soc_bucket_index(soc_pct: float) -> int:
    """Return 0..6 SoC bucket index for a battery state-of-charge percentage."""
    clamped = max(0.0, min(100.0, float(soc_pct)))
    for idx, (_, lo, hi, _) in enumerate(SOC_BUCKETS):
        if lo <= clamped < hi:
            return idx
    return len(SOC_BUCKETS) - 1


def get_soc_bucket_key(soc_pct: float) -> str:
    """Return canonical SoC bucket label (e.g. '85-90', '95-100')."""
    return SOC_BUCKETS[get_soc_bucket_index(soc_pct)][0]


def get_temp_band_index(temp_c: float | None) -> int:
    """Return 0..5 temperature band index."""
    eff_t = DEFAULT_BATTERY_TEMP_C if temp_c is None else float(temp_c)
    for idx, (_, _, lo, hi, _) in enumerate(TEMP_BANDS):
        if lo <= eff_t < hi:
            return idx
    return len(TEMP_BANDS) - 1


def get_temp_band_key(temp_c: float | None) -> str:
    """Return canonical temperature band key ('lt0', '0_5', ..., 'ge20')."""
    return TEMP_BANDS[get_temp_band_index(temp_c)][0]


def get_battery_temp_c(coordinator: GridIQCoordinator) -> tuple[float, bool]:
    """Return (effective_battery_temp_c, is_measured), defaulting to 20.0 °C when unmapped."""
    tel = read_inverter_telemetry(coordinator)
    if tel.battery_temp_c is not None:
        return float(tel.battery_temp_c), True
    return float(DEFAULT_BATTERY_TEMP_C), False


def _read_live_outdoor_temp_c(coordinator: GridIQCoordinator) -> float | None:
    """Read live outdoor temperature (°C) from outdoor sensor or weather entity."""
    out_val = coordinator.get_float_or_none(CONF_OUTDOOR_TEMP)
    if out_val is not None and -40.0 <= out_val <= 60.0:
        return round(float(out_val), 1)
    w_eid = coordinator.get_entity_id(CONF_WEATHER_ENTITY)
    if w_eid:
        st = coordinator.hass.states.get(w_eid)
        if st is not None:
            raw_t = st.attributes.get("temperature")
            if raw_t is not None:
                try:
                    t_f = float(raw_t)
                    if -40.0 <= t_f <= 60.0:
                        return round(t_f, 1)
                except (ValueError, TypeError):
                    pass
    return None


def _resolve_cell_rate_kw(
    *,
    direction: str,
    soc_idx: int,
    temp_idx: int,
    nominal_max_kw: float,
    learned_curves: dict[str, Any] | None,
    apply_learned: bool,
) -> tuple[float, bool, int]:
    """Compute (effective_kw, is_learned_override, sample_count) for one (temp, soc) cell."""
    if nominal_max_kw <= 0.0:
        return 0.0, False, 0

    temp_key = TEMP_BANDS[temp_idx][0]
    soc_key = SOC_BUCKETS[soc_idx][0]

    soc_mults = (
        _DEFAULT_CHARGE_SOC_MULT
        if direction == "charge"
        else _DEFAULT_DISCHARGE_SOC_MULT
    )
    temp_mults = (
        _DEFAULT_CHARGE_TEMP_MULT
        if direction == "charge"
        else _DEFAULT_DISCHARGE_TEMP_MULT
    )
    t_mult = temp_mults.get(temp_key, 1.0)
    default_kw = nominal_max_kw * soc_mults[soc_idx] * t_mult
    if t_mult <= 0.0:
        default_kw = 0.0
    else:
        min_floor = min(nominal_max_kw, 0.25)
        default_kw = max(min_floor, min(nominal_max_kw, default_kw))

    samples = 0
    unth_samples = 0
    peak_kw = None
    unth_kw = None
    if isinstance(learned_curves, dict):
        dir_map = learned_curves.get(direction)
        if isinstance(dir_map, dict):
            band_map = dir_map.get(temp_key)
            if isinstance(band_map, dict):
                cell = band_map.get(soc_key)
                if isinstance(cell, dict):
                    samples = int(cell.get("samples", 0))
                    unth_samples = int(cell.get("unthrottled_samples", 0))
                    peak_kw = cell.get("peak_kw")
                    unth_kw = cell.get("unthrottled_kw")

    if not apply_learned:
        return round(default_kw, 2), (unth_samples >= _CURVE_MIN_SAMPLES), max(samples, unth_samples)

    # 1. Prefer unthrottled EWMA once >= 3 full-rate observations exist (captures true BMS cap)
    if unth_samples >= _CURVE_MIN_SAMPLES and unth_kw is not None:
        eff = max(0.0, min(nominal_max_kw, float(unth_kw)))
        return round(eff, 2), True, unth_samples

    # 2. Otherwise, if sustained observed peak exceeded the conservative default, lift to peak
    if samples >= _CURVE_MIN_SAMPLES and peak_kw is not None:
        obs_peak = min(nominal_max_kw, float(peak_kw))
        if obs_peak > default_kw:
            return round(obs_peak, 2), True, samples

    return round(default_kw, 2), False, samples


def _enforce_grid_monotonicity(grid: list[list[float]], direction: str) -> list[list[float]]:
    """Enforce physical monotonicity across Temp (6 rows) x SoC (7 cols)."""
    n_t = len(grid)
    n_s = len(grid[0]) if n_t else 0
    out = [list(row) for row in grid]

    # Colder temperature never exceeds a warmer temperature's safe rate (top-down preserves learned warm caps)
    for t in range(n_t - 2, -1, -1):
        for s in range(n_s):
            if out[t][s] > out[t + 1][s]:
                out[t][s] = out[t + 1][s]

    if direction == "charge":
        # Higher SoC (from 50% upward) never increases charge acceptance
        for t in range(n_t):
            for s in range(2, n_s):
                if out[t][s] > out[t][s - 1]:
                    out[t][s] = out[t][s - 1]
    else:
        # Higher SoC never lowers discharge capability
        for t in range(n_t):
            for s in range(1, n_s):
                if out[t][s] < out[t][s - 1]:
                    out[t][s] = out[t][s - 1]

    return [[round(v, 2) for v in row] for row in out]


def build_effective_rate_grid(
    coordinator: GridIQCoordinator,
) -> tuple[
    list[list[float]],
    list[list[float]],
    list[list[bool]],
    list[list[bool]],
    list[list[int]],
    list[list[int]],
]:
    """Return 6x7 (chg_grid, dis_grid, chg_learned, dis_learned, chg_samples, dis_samples)."""
    controls = coordinator.controls
    max_chg_kw = max(0.0, float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW)))
    max_exp_kw = max(0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)))
    apply_learned = bool(controls.get("apply_learned_battery", False))

    state = coordinator.storage.data.get("battery_learning", {})
    curves = state.get("rate_curves") if isinstance(state, dict) else None

    n_t = len(TEMP_BANDS)
    n_s = len(SOC_BUCKETS)

    chg_grid: list[list[float]] = []
    dis_grid: list[list[float]] = []
    chg_learned: list[list[bool]] = []
    dis_learned: list[list[bool]] = []
    chg_samples: list[list[int]] = []
    dis_samples: list[list[int]] = []

    for t_idx in range(n_t):
        c_row, d_row = [], []
        cl_row, dl_row = [], []
        cs_row, ds_row = [], []
        for s_idx in range(n_s):
            ckw, cl, cs = _resolve_cell_rate_kw(
                direction="charge",
                soc_idx=s_idx,
                temp_idx=t_idx,
                nominal_max_kw=max_chg_kw,
                learned_curves=curves,
                apply_learned=apply_learned,
            )
            dkw, dl, ds = _resolve_cell_rate_kw(
                direction="discharge",
                soc_idx=s_idx,
                temp_idx=t_idx,
                nominal_max_kw=max_exp_kw,
                learned_curves=curves,
                apply_learned=apply_learned,
            )
            c_row.append(ckw)
            d_row.append(dkw)
            cl_row.append(cl)
            dl_row.append(dl)
            cs_row.append(cs)
            ds_row.append(ds)
        chg_grid.append(c_row)
        dis_grid.append(d_row)
        chg_learned.append(cl_row)
        dis_learned.append(dl_row)
        chg_samples.append(cs_row)
        dis_samples.append(ds_row)

    chg_grid = _enforce_grid_monotonicity(chg_grid, "charge")
    dis_grid = _enforce_grid_monotonicity(dis_grid, "discharge")
    return chg_grid, dis_grid, chg_learned, dis_learned, chg_samples, dis_samples


def _interp_1d_indices(val: float, mids: tuple[float, ...]) -> tuple[int, int, float]:
    """Return (idx_lo, idx_hi, weight_hi) for piecewise-linear interpolation."""
    if val <= mids[0]:
        return 0, 0, 0.0
    if val >= mids[-1]:
        last = len(mids) - 1
        return last, last, 0.0
    for i in range(len(mids) - 1):
        if mids[i] <= val <= mids[i + 1]:
            span = mids[i + 1] - mids[i]
            w = (val - mids[i]) / span if span > 1e-6 else 0.0
            return i, i + 1, w
    last = len(mids) - 1
    return last, last, 0.0


def interpolate_grid_kw(
    grid_6x7: list[list[float]] | None,
    soc_pct: float,
    temp_c: float,
    fallback_kw: float,
) -> float:
    """Smooth bilinear interpolation on a 6 (Temp) x 7 (SoC) kW grid."""
    if (
        not grid_6x7
        or len(grid_6x7) != len(TEMP_BANDS)
        or len(grid_6x7[0]) != len(SOC_BUCKETS)
    ):
        return max(0.0, float(fallback_kw))

    t0, t1, wt = _interp_1d_indices(float(temp_c), _TEMP_MIDS)
    s0, s1, ws = _interp_1d_indices(max(0.0, min(100.0, float(soc_pct))), _SOC_MIDS)

    v00 = float(grid_6x7[t0][s0])
    v01 = float(grid_6x7[t0][s1])
    v10 = float(grid_6x7[t1][s0])
    v11 = float(grid_6x7[t1][s1])

    v0 = v00 + (v01 - v00) * ws
    v1 = v10 + (v11 - v10) * ws
    val = v0 + (v1 - v0) * wt
    return round(max(0.0, val), 2)


def build_effective_rate_curves(
    coordinator: GridIQCoordinator, temp_c: float | None = None
) -> tuple[list[float], list[float]]:
    """Build 7-bucket (charge_curve_kw, discharge_curve_kw) slice at temp_c."""
    if temp_c is None:
        temp_c, _ = get_battery_temp_c(coordinator)
    chg_grid, dis_grid, _, _, _, _ = build_effective_rate_grid(coordinator)
    max_chg = max(0.0, float(coordinator.controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW)))
    max_exp = max(0.0, float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)))

    chg_slice = [
        interpolate_grid_kw(chg_grid, mid, temp_c, max_chg) for mid in _SOC_MIDS
    ]
    dis_slice = [
        interpolate_grid_kw(dis_grid, mid, temp_c, max_exp) for mid in _SOC_MIDS
    ]
    return chg_slice, dis_slice


def get_effective_charge_kw(
    coordinator: GridIQCoordinator, soc_pct: float, temp_c: float | None = None
) -> float:
    """Return bilinear-interpolated max charge power (kW) at (soc_pct, temp_c)."""
    if temp_c is None:
        temp_c, _ = get_battery_temp_c(coordinator)
    chg_grid, _, _, _, _, _ = build_effective_rate_grid(coordinator)
    fallback = max(
        0.0, float(coordinator.controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW))
    )
    return interpolate_grid_kw(chg_grid, soc_pct, temp_c, fallback)


def get_effective_discharge_kw(
    coordinator: GridIQCoordinator, soc_pct: float, temp_c: float | None = None
) -> float:
    """Return bilinear-interpolated max discharge/export power (kW) at (soc_pct, temp_c)."""
    if temp_c is None:
        temp_c, _ = get_battery_temp_c(coordinator)
    _, dis_grid, _, _, _, _ = build_effective_rate_grid(coordinator)
    fallback = max(
        0.0, float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    )
    return interpolate_grid_kw(dis_grid, soc_pct, temp_c, fallback)


def estimate_tapered_charge_hours(
    start_soc_pct: float,
    target_soc_pct: float,
    battery_capacity_kwh: float,
    efficiency: float,
    charge_grid_or_slice: list[list[float]] | list[float] | None,
    *,
    temp_c: float = DEFAULT_BATTERY_TEMP_C,
    fallback_max_kw: float = DEFAULT_MAX_CHARGE_RATE_KW,
) -> float:
    """Estimate minimum hours to charge from start_soc_pct to target_soc_pct under BMS taper."""
    start_s = max(0.0, min(100.0, float(start_soc_pct)))
    end_s = max(0.0, min(100.0, float(target_soc_pct)))
    if end_s <= start_s or battery_capacity_kwh <= 0.0:
        return 0.0

    eff = max(0.5, min(1.0, float(efficiency)))
    is_grid = bool(
        charge_grid_or_slice
        and isinstance(charge_grid_or_slice[0], list)
    )
    total_hrs = 0.0

    # Integrate in 2.5% SoC micro-steps for smooth bilinear accuracy
    step_pct = 2.5
    cur = start_s
    while cur < end_s - 1e-6:
        nxt = min(end_s, cur + step_pct)
        mid = 0.5 * (cur + nxt)
        dc_kwh = ((nxt - cur) / 100.0) * battery_capacity_kwh
        ac_kwh = dc_kwh / eff

        if is_grid:
            rate_kw = interpolate_grid_kw(
                charge_grid_or_slice, mid, temp_c, fallback_max_kw  # type: ignore[arg-type]
            )
        elif charge_grid_or_slice and len(charge_grid_or_slice) == len(SOC_BUCKETS):
            rate_kw = float(charge_grid_or_slice[get_soc_bucket_index(mid)])  # type: ignore[arg-type]
        else:
            rate_kw = float(fallback_max_kw)

        if rate_kw <= 0.05:
            return 99.0
        total_hrs += ac_kwh / rate_kw
        cur = nxt

    return round(total_hrs, 3)


def project_battery_temp_horizon(
    start_temp_c: float,
    outdoor_temp_horizon: list[float] | None,
    thermal_model: dict[str, Any] | None,
    *,
    power_kw_horizon: list[float] | None = None,
    slot_hours: float = 0.5,
    num_slots: int = 96,
    is_measured: bool = True,
) -> list[float]:
    """Project 96 half-hour battery pack temperatures using learned enclosure & self-heating physics."""
    if not is_measured or not outdoor_temp_horizon or len(outdoor_temp_horizon) < num_slots:
        return [round(float(start_temp_c), 2)] * num_slots

    tm = thermal_model if isinstance(thermal_model, dict) else {}
    c0 = tm.get("c0")
    c_out = tm.get("c_out")
    tau_hrs = max(_THERMAL_TAU_MIN_HRS, min(_THERMAL_TAU_MAX_HRS, float(tm.get("tau_batt_hrs") or 8.0)))

    # Only activate learned self-heating once >= 3 sustained active runs confirm it
    heat_samples = int(tm.get("heat_samples_count", 0))
    raw_k_heat = float(tm.get("k_heat") or 0.0)
    eff_k_heat = (
        max(0.0, min(_THERMAL_K_HEAT_MAX, raw_k_heat)) * _THERMAL_HEAT_SAFETY_MULT
        if (heat_samples >= _THERMAL_HEAT_MIN_SAMPLES and raw_k_heat > 0.0)
        else 0.0
    )

    # Before enclosure regression converges, infer mild conservative coupling from live offset
    if c_out is None or c0 is None:
        out0 = float(outdoor_temp_horizon[0])
        if start_temp_c >= 17.5 and out0 < 12.0:
            eff_c_out = 0.05
        else:
            eff_c_out = 0.45
        eff_c0 = float(start_temp_c) - (eff_c_out * out0)
    else:
        eff_c_out = max(0.0, min(1.0, float(c_out)))
        eff_c0 = float(c0)

    decay = math.exp(-slot_hours / tau_hrs)
    amb_temp = float(start_temp_c)
    cur_temp = float(start_temp_c)
    horizon: list[float] = []

    for t in range(num_slots):
        horizon.append(round(cur_temp, 2))
        t_out = float(outdoor_temp_horizon[t])
        t_eq = eff_c0 + (eff_c_out * t_out)

        amb_next = t_eq + (amb_temp - t_eq) * decay

        next_t = t_eq + (cur_temp - t_eq) * decay
        if power_kw_horizon and t < len(power_kw_horizon) and eff_k_heat > 0.0:
            p_kw = abs(float(power_kw_horizon[t]))
            if p_kw >= 0.5:
                next_t += eff_k_heat * (p_kw * p_kw) * slot_hours

        next_t = min(next_t, amb_next + _THERMAL_HEAT_MAX_CREDIT_C)
        cur_temp = max(-25.0, min(60.0, next_t))
        amb_temp = max(-25.0, min(60.0, amb_next))

    return horizon


def _fit_enclosure_regression(
    samples: list[dict[str, float]],
) -> tuple[float, float] | None:
    """Bounded OLS regression T_batt = c0 + c_out * T_out with c_out in [0.0, 1.0]."""
    if len(samples) < _THERMAL_MIN_IDLE_SAMPLES:
        return None
    xs = [float(s["t_out"]) for s in samples]
    ys = [float(s["t_batt"]) for s in samples]
    if (max(xs) - min(xs)) < _THERMAL_MIN_OUTDOOR_SPAN_C:
        return None

    n = float(len(xs))
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1.0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    c_out = max(0.0, min(1.0, sxy / sxx))
    c0 = my - (c_out * mx)
    return round(c0, 2), round(c_out, 3)


def _classify_enclosure(tm: dict[str, Any], batt_temp_c: float, is_measured: bool) -> str:
    """Return human-readable enclosure coupling label for UI display."""
    if not is_measured:
        return "Unmeasured (20 °C Default)"
    c_out = tm.get("c_out")
    if c_out is None:
        n_idle = len(tm.get("idle_samples") or [])
        return f"Learning ({n_idle}/{_THERMAL_MIN_IDLE_SAMPLES} idle pts)"
    c_val = float(c_out)
    if c_val < 0.20:
        return "Indoor / Heated Room"
    if c_val < 0.55:
        return "Semi-Sheltered / Garage"
    return "Outdoor / Unheated"


def get_effective_split_efficiencies(
    coordinator: GridIQCoordinator,
) -> tuple[float, float, float]:
    """Return (battery_capacity_kwh, inverter_eff, battery_dc_rte) honoring opt-in learned stats."""
    controls = coordinator.controls
    nominal_cap = float(controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    nominal_inv = max(
        0.75, min(1.0, float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF)))
    )
    nominal_dc_rte = max(
        0.50, min(1.0, float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF)))
    )

    if not bool(controls.get("apply_learned_battery", False)):
        return nominal_cap, nominal_inv, nominal_dc_rte

    state = coordinator.storage.data.get("battery_learning", {})
    if not isinstance(state, dict):
        return nominal_cap, nominal_inv, nominal_dc_rte

    learned_cap = state.get("learned_capacity_kwh")
    learned_dc_rte = state.get("learned_dc_rte")
    learned_inv = state.get("learned_inverter_eff")
    learned_ac_rte = state.get("learned_rte")

    eff_cap = (
        float(learned_cap)
        if learned_cap is not None and float(learned_cap) > 1.0
        else nominal_cap
    )
    eff_dc_rte = (
        max(0.50, min(1.0, float(learned_dc_rte)))
        if learned_dc_rte is not None
        and _MIN_VALID_DC_RTE <= float(learned_dc_rte) <= _MAX_VALID_DC_RTE
        else nominal_dc_rte
    )
    if (
        learned_inv is not None
        and _MIN_VALID_INV_EFF <= float(learned_inv) <= _MAX_VALID_INV_EFF
    ):
        eff_inv = max(0.75, min(1.0, float(learned_inv)))
    elif (
        learned_ac_rte is not None
        and _MIN_VALID_RTE <= float(learned_ac_rte) <= _MAX_VALID_RTE
    ):
        eff_inv = max(
            0.75, min(1.0, math.sqrt(float(learned_ac_rte) / max(0.50, eff_dc_rte)))
        )
    else:
        eff_inv = nominal_inv

    return eff_cap, round(eff_inv, 4), round(eff_dc_rte, 4)


def get_effective_battery_params(coordinator: GridIQCoordinator) -> tuple[float, float]:
    """Return (battery_capacity_kwh, combined_ac_round_trip_efficiency)."""
    eff_cap, eff_inv, eff_dc_rte = get_effective_split_efficiencies(coordinator)
    ac_rte = round(max(0.5, min(1.0, (eff_inv * eff_inv) * eff_dc_rte)), 4)
    return eff_cap, ac_rte


def _ensure_learning_bucket(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return mutable battery_learning dict from storage with all required keys."""
    bucket = coordinator.storage.data.setdefault("battery_learning", {})
    bucket.setdefault("learned_capacity_kwh", None)
    bucket.setdefault("learned_rte", None)
    bucket.setdefault("learned_dc_rte", None)
    bucket.setdefault("learned_inverter_eff", None)
    bucket.setdefault("capacity_samples_count", 0)
    bucket.setdefault("rte_samples_count", 0)
    bucket.setdefault("capacity_runs", [])
    bucket.setdefault("rte_runs", [])
    bucket.setdefault("active_rte_loop", None)
    curves = bucket.setdefault("rate_curves", {})
    if not isinstance(curves, dict):
        curves = {}
        bucket["rate_curves"] = curves
    curves.setdefault("charge", {})
    curves.setdefault("discharge", {})

    tm = bucket.setdefault("thermal_model", _default_thermal_model())
    if not isinstance(tm, dict):
        tm = _default_thermal_model()
        bucket["thermal_model"] = tm
    for k, v in _default_thermal_model().items():
        tm.setdefault(k, list(v) if isinstance(v, list) else v)
    return bucket


def _record_rate_curve_sample(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    *,
    direction: str,
    soc_pct: float,
    temp_c: float,
    observed_kw: float,
    is_unthrottled: bool,
    allow_zero: bool = False,
) -> bool:
    """Record a sustained charge or discharge kW observation into (temp_band, soc_bucket)."""
    if observed_kw < 0.0 or (not allow_zero and observed_kw < 0.5):
        return False

    controls = coordinator.controls
    nominal_max = (
        float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW))
        if direction == "charge"
        else float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    )
    if nominal_max <= 0.0:
        return False
    if observed_kw > nominal_max * 1.25:
        return False

    clamped_obs = min(nominal_max, round(observed_kw, 2))
    temp_band = get_temp_band_key(temp_c)
    soc_key = get_soc_bucket_key(soc_pct)

    curves = bucket.setdefault("rate_curves", {"charge": {}, "discharge": {}})
    dir_map = curves.setdefault(direction, {})
    band_map = dir_map.setdefault(temp_band, {})
    cell = band_map.get(soc_key)
    if not isinstance(cell, dict):
        cell = {
            "peak_kw": clamped_obs,
            "samples": 0,
            "unthrottled_kw": None,
            "unthrottled_samples": 0,
        }
        band_map[soc_key] = cell

    samples = int(cell.get("samples", 0))
    prev_peak = float(cell.get("peak_kw", clamped_obs))
    if samples == 0:
        new_peak = clamped_obs
    elif clamped_obs > prev_peak:
        new_peak = ((1.0 - _CURVE_EWMA_ALPHA) * prev_peak) + (_CURVE_EWMA_ALPHA * clamped_obs)
    else:
        new_peak = prev_peak

    cell["peak_kw"] = round(min(nominal_max, new_peak), 2)
    cell["samples"] = samples + 1

    if is_unthrottled:
        u_samples = int(cell.get("unthrottled_samples", 0))
        prev_u = cell.get("unthrottled_kw")
        if u_samples == 0 or prev_u is None:
            new_u = clamped_obs
        else:
            new_u = ((1.0 - _CURVE_EWMA_ALPHA) * float(prev_u)) + (_CURVE_EWMA_ALPHA * clamped_obs)
        cell["unthrottled_kw"] = round(min(nominal_max, new_u), 2)
        cell["unthrottled_samples"] = u_samples + 1

    return True


def _update_pack_thermal_learning(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    *,
    now: datetime.datetime,
    dt_hrs: float,
    avg_dc_kw: float,
    batt_temp_c: float,
    temp_measured: bool,
) -> bool:
    """Passively learn enclosure coupling (c0, c_out), cooling tau, and Joule self-heating (k_heat)."""
    if not temp_measured:
        return False

    outdoor_c = _read_live_outdoor_temp_c(coordinator)
    tm = bucket.setdefault("thermal_model", _default_thermal_model())
    dirty = False

    def _current_t_eq(t_out_val: float | None) -> float:
        if t_out_val is not None and tm.get("c0") is not None and tm.get("c_out") is not None:
            return float(tm["c0"]) + (float(tm["c_out"]) * t_out_val)
        return t_out_val if t_out_val is not None else batt_temp_c

    def _finalize_active_heat_run(end_temp: float) -> None:
        nonlocal dirty
        dur_hrs = float(getattr(coordinator, "_batt_therm_act_hrs", 0.0))
        kw2_hrs = float(getattr(coordinator, "_batt_therm_act_kw2_hrs", 0.0))
        start_t = getattr(coordinator, "_batt_therm_act_start_temp", None)
        amb_drift = float(getattr(coordinator, "_batt_therm_act_amb_drift", 0.0))
        if (
            start_t is None
            or dur_hrs < _ACTIVE_HEAT_MIN_HOURS
            or kw2_hrs < 1.5
        ):
            return
        delta_t = end_temp - float(start_t)
        net_heat_c = max(0.0, delta_t - amb_drift)
        k_sample = net_heat_c / kw2_hrs
        if not (0.0 <= k_sample <= _THERMAL_K_HEAT_MAX):
            return

        prev_n = int(tm.get("heat_samples_count", 0))
        prev_k = float(tm.get("k_heat") or 0.0)
        smoothed_k = (
            k_sample
            if prev_n == 0
            else ((1.0 - _THERMAL_EWMA_ALPHA) * prev_k) + (_THERMAL_EWMA_ALPHA * k_sample)
        )
        tm["k_heat"] = round(smoothed_k, 5)
        tm["heat_samples_count"] = prev_n + 1

        runs: list[dict[str, Any]] = tm.setdefault("thermal_runs", [])
        runs.append(
            {
                "date": now.strftime("%Y-%m-%d %H:%M"),
                "kind": "self_heating",
                "duration_hrs": round(dur_hrs, 2),
                "start_temp_c": round(float(start_t), 1),
                "end_temp_c": round(end_temp, 1),
                "kw2_hrs": round(kw2_hrs, 1),
                "k_heat": round(k_sample, 5),
                "smoothed_k_heat": round(smoothed_k, 5),
            }
        )
        if len(runs) > 15:
            del runs[:-15]
        dirty = True

    def _finalize_idle_cool_run(end_temp: float) -> None:
        nonlocal dirty
        idle_hrs = float(getattr(coordinator, "_batt_therm_idle_hrs", 0.0))
        start_t = getattr(coordinator, "_batt_therm_idle_start_temp", None)
        if start_t is None or idle_hrs < _IDLE_COOL_MIN_HOURS or outdoor_c is None:
            return
        t_eq = _current_t_eq(outdoor_c)
        drop = float(start_t) - end_temp
        if drop >= _IDLE_COOL_MIN_DROP_C and (float(start_t) - t_eq) >= _IDLE_COOL_MIN_DELTA_EQ_C:
            num = end_temp - t_eq
            den = float(start_t) - t_eq
            if 0.05 < (num / den) < 0.95:
                raw_tau = -idle_hrs / math.log(num / den)
                if _THERMAL_TAU_MIN_HRS <= raw_tau <= _THERMAL_TAU_MAX_HRS:
                    prev_n = int(tm.get("tau_samples_count", 0))
                    prev_tau = float(tm.get("tau_batt_hrs") or 8.0)
                    smoothed_tau = (
                        raw_tau
                        if prev_n == 0
                        else ((1.0 - _EWMA_ALPHA) * prev_tau) + (_EWMA_ALPHA * raw_tau)
                    )
                    tm["tau_batt_hrs"] = round(smoothed_tau, 2)
                    tm["tau_samples_count"] = prev_n + 1
                    runs: list[dict[str, Any]] = tm.setdefault("thermal_runs", [])
                    runs.append(
                        {
                            "date": now.strftime("%Y-%m-%d %H:%M"),
                            "kind": "cooling_tau",
                            "duration_hrs": round(idle_hrs, 2),
                            "start_temp_c": round(float(start_t), 1),
                            "end_temp_c": round(end_temp, 1),
                            "outdoor_c": round(outdoor_c, 1),
                            "tau_hrs": round(raw_tau, 1),
                            "smoothed_tau_hrs": round(smoothed_tau, 1),
                        }
                    )
                    if len(runs) > 15:
                        del runs[:-15]
                    dirty = True

    abs_kw = abs(avg_dc_kw)

    # Regime A: Idle pack -> enclosure coupling (c0, c_out) & cooling tau
    if abs_kw < _IDLE_POWER_MAX_KW:
        if getattr(coordinator, "_batt_therm_act_active", False):
            _finalize_active_heat_run(batt_temp_c)
            coordinator._batt_therm_act_active = False

        if not getattr(coordinator, "_batt_therm_idle_active", False):
            coordinator._batt_therm_idle_active = True
            coordinator._batt_therm_idle_hrs = 0.0
            coordinator._batt_therm_idle_start_temp = batt_temp_c
            coordinator._batt_therm_last_eq_sample_hrs = 0.0

        idle_hrs = float(getattr(coordinator, "_batt_therm_idle_hrs", 0.0)) + dt_hrs
        coordinator._batt_therm_idle_hrs = idle_hrs

        last_eq_hrs = float(getattr(coordinator, "_batt_therm_last_eq_sample_hrs", 0.0))
        if outdoor_c is not None and idle_hrs >= _IDLE_EQ_MIN_HOURS and (idle_hrs - last_eq_hrs) >= 1.0:
            coordinator._batt_therm_last_eq_sample_hrs = idle_hrs
            idle_samples: list[dict[str, float]] = tm.setdefault("idle_samples", [])
            idle_samples.append({"t_out": round(outdoor_c, 1), "t_batt": round(batt_temp_c, 1)})
            if len(idle_samples) > 64:
                del idle_samples[:-64]
            fitted = _fit_enclosure_regression(idle_samples)
            if fitted is not None:
                tm["c0"], tm["c_out"] = fitted
            dirty = True

    # Regime B: Sustained high-power active run -> Joule self-heating k_heat
    elif abs_kw >= _ACTIVE_HEAT_MIN_KW:
        if getattr(coordinator, "_batt_therm_idle_active", False):
            _finalize_idle_cool_run(batt_temp_c)
            coordinator._batt_therm_idle_active = False

        if not getattr(coordinator, "_batt_therm_act_active", False):
            coordinator._batt_therm_act_active = True
            coordinator._batt_therm_act_hrs = 0.0
            coordinator._batt_therm_act_kw2_hrs = 0.0
            coordinator._batt_therm_act_amb_drift = 0.0
            coordinator._batt_therm_act_start_temp = batt_temp_c

        coordinator._batt_therm_act_hrs = (
            float(getattr(coordinator, "_batt_therm_act_hrs", 0.0)) + dt_hrs
        )
        coordinator._batt_therm_act_kw2_hrs = (
            float(getattr(coordinator, "_batt_therm_act_kw2_hrs", 0.0))
            + (abs_kw * abs_kw * dt_hrs)
        )
        tau_now = max(_THERMAL_TAU_MIN_HRS, float(tm.get("tau_batt_hrs") or 8.0))
        t_eq = _current_t_eq(outdoor_c)
        coordinator._batt_therm_act_amb_drift = (
            float(getattr(coordinator, "_batt_therm_act_amb_drift", 0.0))
            + ((t_eq - batt_temp_c) / tau_now) * dt_hrs
        )
    else:
        if getattr(coordinator, "_batt_therm_idle_active", False):
            _finalize_idle_cool_run(batt_temp_c)
            coordinator._batt_therm_idle_active = False
        if getattr(coordinator, "_batt_therm_act_active", False):
            _finalize_active_heat_run(batt_temp_c)
            coordinator._batt_therm_act_active = False

    return dirty


def get_battery_learning_payload(coordinator: GridIQCoordinator) -> dict[str, Any]:
    """Return full structured payload for WebSocket & Battery Learning Logbook / 3D Surface UI."""
    bucket = _ensure_learning_bucket(coordinator)
    controls = coordinator.controls

    nominal_cap = float(controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    nominal_inv = float(controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))
    nominal_dc_rte = float(controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))
    nominal_rte = (nominal_inv * nominal_inv) * nominal_dc_rte
    max_chg_kw = max(0.0, float(controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW)))
    max_exp_kw = max(0.0, float(controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW)))
    applied = bool(controls.get("apply_learned_battery", False))

    inv_tel = read_inverter_telemetry(coordinator)
    inv_caps = get_active_inverter_adapter(coordinator).effective_capabilities(
        coordinator.config
    )
    batt_temp_c = (
        float(inv_tel.battery_temp_c)
        if inv_tel.battery_temp_c is not None
        else float(DEFAULT_BATTERY_TEMP_C)
    )
    temp_measured = inv_tel.battery_temp_c is not None
    live_soc = coordinator.get_float_or_none(CONF_BATTERY_SOC)
    eff_soc = max(0.0, min(100.0, live_soc)) if live_soc is not None else 50.0

    chg_grid, dis_grid, chg_learned, dis_learned, chg_samples, dis_samples = (
        build_effective_rate_grid(coordinator)
    )
    learned_chg_cells = sum(1 for row in chg_learned for v in row if v)
    learned_dis_cells = sum(1 for row in dis_learned for v in row if v)
    total_cells = len(TEMP_BANDS) * len(SOC_BUCKETS)

    tm = bucket.get("thermal_model", _default_thermal_model())
    learned_cap = bucket.get("learned_capacity_kwh")
    learned_rte = bucket.get("learned_rte")
    learned_dc_rte = bucket.get("learned_dc_rte")
    learned_inv_eff = bucket.get("learned_inverter_eff")

    return {
        "applied_to_planner": applied,
        "capabilities": {
            "supports_battery_temp": inv_caps.supports_battery_temp,
            "supports_bms_power_limits": inv_caps.supports_bms_power_limits,
            "max_writable_reserve_soc": inv_caps.max_writable_reserve_soc,
        },
        "capacity": {
            "learned_kwh": round(float(learned_cap), 2) if learned_cap is not None else None,
            "nominal_kwh": round(nominal_cap, 1),
            "samples_count": int(bucket.get("capacity_samples_count", 0)),
            "active_segment_direction": getattr(coordinator, "_batt_seg_dir", None) or "idle",
            "active_segment_start_soc": getattr(coordinator, "_batt_seg_start_soc", None),
            "runs": list(bucket.get("capacity_runs", []))[-10:],
        },
        "rte": {
            "learned_pct": round(float(learned_rte) * 100.0, 1) if learned_rte is not None else None,
            "learned_dc_rte_pct": round(float(learned_dc_rte) * 100.0, 1) if learned_dc_rte is not None else None,
            "learned_inverter_eff_pct": round(float(learned_inv_eff) * 100.0, 1) if learned_inv_eff is not None else None,
            "nominal_pct": round(nominal_rte * 100.0, 1),
            "nominal_dc_rte_pct": round(nominal_dc_rte * 100.0, 1),
            "nominal_inverter_eff_pct": round(nominal_inv * 100.0, 1),
            "samples_count": int(bucket.get("rte_samples_count", 0)),
            "closed_loop_tracking": bool(getattr(coordinator, "_batt_loop_active", False)),
            "loop_start_soc": getattr(coordinator, "_batt_loop_start_soc", None),
            "loop_peak_soc": getattr(coordinator, "_batt_loop_peak_soc", None),
            "runs": list(bucket.get("rte_runs", []))[-10:],
        },
        "thermal": {
            "battery_temp_c": round(batt_temp_c, 1),
            "battery_temp_measured": temp_measured,
            "outdoor_temp_c": _read_live_outdoor_temp_c(coordinator),
            "enclosure_label": _classify_enclosure(tm, batt_temp_c, temp_measured),
            "c0": tm.get("c0"),
            "c_out": tm.get("c_out"),
            "tau_batt_hrs": round(float(tm.get("tau_batt_hrs") or 8.0), 1),
            "k_heat": round(float(tm.get("k_heat") or 0.0), 5),
            "self_heating_active": int(tm.get("heat_samples_count", 0)) >= _THERMAL_HEAT_MIN_SAMPLES
            and float(tm.get("k_heat") or 0.0) > 0.0,
            "idle_samples_count": len(tm.get("idle_samples") or []),
            "tau_samples_count": int(tm.get("tau_samples_count", 0)),
            "heat_samples_count": int(tm.get("heat_samples_count", 0)),
            "runs": list(tm.get("thermal_runs", []))[-15:],
        },
        "curves": {
            "soc_labels": [b[0] for b in SOC_BUCKETS],
            "soc_mids": list(_SOC_MIDS),
            "temp_labels": [b[1] for b in TEMP_BANDS],
            "temp_mids": list(_TEMP_MIDS),
            "charge_grid": chg_grid,
            "discharge_grid": dis_grid,
            "charge_learned": chg_learned,
            "discharge_learned": dis_learned,
            "charge_samples": chg_samples,
            "discharge_samples": dis_samples,
            "learned_charge_cells": learned_chg_cells,
            "learned_discharge_cells": learned_dis_cells,
            "total_cells": total_cells,
            "max_charge_rate_kw": round(max_chg_kw, 1),
            "max_export_rate_kw": round(max_exp_kw, 1),
            "live_soc_pct": round(eff_soc, 1),
            "live_temp_c": round(batt_temp_c, 1),
            "live_eff_charge_kw": interpolate_grid_kw(chg_grid, eff_soc, batt_temp_c, max_chg_kw),
            "live_eff_export_kw": interpolate_grid_kw(dis_grid, eff_soc, batt_temp_c, max_exp_kw),
            "bms_max_charge_kw": (
                round(min(max_chg_kw, float(inv_tel.bms_max_charge_kw)), 2)
                if inv_caps.supports_bms_power_limits and inv_tel.bms_max_charge_kw is not None
                else None
            ),
            "bms_max_discharge_kw": (
                round(min(max_exp_kw, float(inv_tel.bms_max_discharge_kw)), 2)
                if inv_caps.supports_bms_power_limits and inv_tel.bms_max_discharge_kw is not None
                else None
            ),
        },
    }


def _publish_learning_telemetry(
    coordinator: GridIQCoordinator, bucket: dict[str, Any], now: datetime.datetime
) -> None:
    """Mirror learned capacity, RTE, thermal model & active curves onto coordinator.data."""
    learned_cap = bucket.get("learned_capacity_kwh")
    learned_rte = bucket.get("learned_rte")
    learned_dc_rte = bucket.get("learned_dc_rte")
    learned_inv_eff = bucket.get("learned_inverter_eff")
    cap_count = int(bucket.get("capacity_samples_count", 0))
    rte_count = int(bucket.get("rte_samples_count", 0))

    nominal_cap = float(coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    nominal_inv = float(coordinator.controls.get("inverter_efficiency", DEFAULT_INVERTER_EFF))
    nominal_dc_rte = float(coordinator.controls.get("round_trip_efficiency", DEFAULT_ROUND_TRIP_EFF))
    nominal_rte = (nominal_inv * nominal_inv) * nominal_dc_rte
    applied = bool(coordinator.controls.get("apply_learned_battery", False))

    batt_temp_c, temp_measured = get_battery_temp_c(coordinator)
    charge_curve, discharge_curve = build_effective_rate_curves(coordinator, temp_c=batt_temp_c)
    tm = bucket.get("thermal_model", _default_thermal_model())

    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    seg_start_soc = getattr(coordinator, "_batt_seg_start_soc", None)
    loop_active = bool(getattr(coordinator, "_batt_loop_active", False))
    loop_start_soc = getattr(coordinator, "_batt_loop_start_soc", None)
    loop_peak_soc = getattr(coordinator, "_batt_loop_peak_soc", None)

    coordinator.data["learned_battery_capacity_kwh"] = (
        round(float(learned_cap), 2) if learned_cap is not None else None
    )
    coordinator.data["learned_battery_capacity_attrs"] = {
        "samples_count": cap_count,
        "nominal_capacity_kwh": round(nominal_cap, 1),
        "applied_to_planner": applied and learned_cap is not None,
        "active_segment_direction": seg_dir or "idle",
        "active_segment_start_soc": seg_start_soc,
        "battery_temp_c": round(batt_temp_c, 1),
        "battery_temp_measured": temp_measured,
        "temp_band": get_temp_band_key(batt_temp_c),
        "enclosure_label": _classify_enclosure(tm, batt_temp_c, temp_measured),
        "k_heat": round(float(tm.get("k_heat") or 0.0), 5),
        "tau_batt_hrs": round(float(tm.get("tau_batt_hrs") or 8.0), 1),
        "active_charge_curve_kw": {
            SOC_BUCKETS[i][0]: charge_curve[i] for i in range(len(SOC_BUCKETS))
        },
        "active_discharge_curve_kw": {
            SOC_BUCKETS[i][0]: discharge_curve[i] for i in range(len(SOC_BUCKETS))
        },
        "recent_runs": list(bucket.get("capacity_runs", []))[-10:],
        "last_updated": now.isoformat(),
    }

    coordinator.data["learned_battery_rte_pct"] = (
        round(float(learned_rte) * 100.0, 1) if learned_rte is not None else None
    )
    coordinator.data["learned_battery_rte_attrs"] = {
        "learned_rte_ratio": round(float(learned_rte), 4) if learned_rte is not None else None,
        "learned_dc_rte_pct": round(float(learned_dc_rte) * 100.0, 1) if learned_dc_rte is not None else None,
        "learned_inverter_eff_pct": round(float(learned_inv_eff) * 100.0, 1) if learned_inv_eff is not None else None,
        "samples_count": rte_count,
        "nominal_rte_pct": round(nominal_rte * 100.0, 1),
        "nominal_dc_rte_pct": round(nominal_dc_rte * 100.0, 1),
        "nominal_inverter_eff_pct": round(nominal_inv * 100.0, 1),
        "applied_to_planner": applied and learned_rte is not None,
        "closed_loop_tracking": loop_active,
        "loop_start_soc": loop_start_soc,
        "loop_peak_soc": loop_peak_soc,
        "recent_runs": list(bucket.get("rte_runs", []))[-10:],
        "last_updated": now.isoformat(),
    }


def _finalize_capacity_segment(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    end_soc: float,
    now: datetime.datetime,
) -> bool:
    """Evaluate a completed contiguous charge or discharge segment for usable capacity."""
    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    start_soc = getattr(coordinator, "_batt_seg_start_soc", None)
    dc_kwh = float(getattr(coordinator, "_batt_seg_dc_kwh", 0.0))

    if seg_dir is None or start_soc is None:
        return False

    delta_soc = abs(end_soc - float(start_soc))
    if delta_soc < _MIN_SWING_PCT or dc_kwh <= 1.0:
        return False

    est_cap_kwh = dc_kwh / (delta_soc / 100.0)
    nominal_cap = float(coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH))
    min_cap = nominal_cap * (1.0 - _CAPACITY_OUTLIER_BAND)
    max_cap = nominal_cap * (1.0 + _CAPACITY_OUTLIER_BAND)

    if not (min_cap <= est_cap_kwh <= max_cap):
        _LOGGER.debug(
            "GridIQ battery learner rejected capacity outlier %.2f kWh (nominal=%.1f kWh, ΔSoC=%.1f%%)",
            est_cap_kwh,
            nominal_cap,
            delta_soc,
        )
        return False

    prev_learned = bucket.get("learned_capacity_kwh")
    if prev_learned is None:
        smoothed = est_cap_kwh
    else:
        smoothed = ((1.0 - _EWMA_ALPHA) * float(prev_learned)) + (_EWMA_ALPHA * est_cap_kwh)

    bucket["learned_capacity_kwh"] = round(smoothed, 2)
    bucket["capacity_samples_count"] = int(bucket.get("capacity_samples_count", 0)) + 1

    runs: list[dict[str, Any]] = bucket.setdefault("capacity_runs", [])
    runs.append(
        {
            "date": now.strftime("%Y-%m-%d %H:%M"),
            "direction": "Charge" if seg_dir == "chg" else "Discharge",
            "start_soc": round(float(start_soc), 1),
            "end_soc": round(end_soc, 1),
            "delta_soc": round(delta_soc, 1),
            "dc_kwh": round(dc_kwh, 2),
            "measured_cap_kwh": round(est_cap_kwh, 2),
            "smoothed_cap_kwh": round(smoothed, 2),
        }
    )
    if len(runs) > 10:
        del runs[:-10]

    _LOGGER.info(
        "GridIQ learned battery capacity sample: %.2f kWh (ΔSoC %.1f%%, smoothed=%.2f kWh)",
        est_cap_kwh,
        delta_soc,
        smoothed,
    )
    return True


def _hydrate_persisted_rte_loop(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    now: datetime.datetime,
    curr_soc: float,
) -> bool:
    """Restore an in-progress RTE closed loop from persistent storage after an HA restart."""
    if getattr(coordinator, "_batt_loop_active", False):
        return True
    saved = bucket.get("active_rte_loop")
    if not isinstance(saved, dict) or not saved.get("active"):
        return False
    try:
        last_ts_raw = saved.get("last_ts")
        last_soc = float(saved.get("last_soc"))
        last_ts = datetime.datetime.fromisoformat(str(last_ts_raw))
        gap_hrs = (now - last_ts).total_seconds() / 3600.0
        if gap_hrs < 0.0 or gap_hrs > _MAX_RESTART_GAP_HRS or abs(curr_soc - last_soc) > _MAX_RESTART_SOC_JUMP_PCT:
            bucket["active_rte_loop"] = None
            return False
        coordinator._batt_loop_active = True
        coordinator._batt_loop_start_soc = float(saved["start_soc"])
        coordinator._batt_loop_peak_soc = max(float(saved["peak_soc"]), curr_soc)
        coordinator._batt_loop_ac_in_kwh = float(saved.get("ac_in_kwh", 0.0))
        coordinator._batt_loop_ac_out_kwh = float(saved.get("ac_out_kwh", 0.0))
        coordinator._batt_loop_dc_in_kwh = float(saved.get("dc_in_kwh", 0.0))
        coordinator._batt_loop_dc_out_kwh = float(saved.get("dc_out_kwh", 0.0))
        coordinator._batt_loop_hours = float(saved.get("loop_hours", 0.0))
        return True
    except (ValueError, TypeError, KeyError):
        bucket["active_rte_loop"] = None
        return False


def _save_active_rte_loop(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    now: datetime.datetime,
    curr_soc: float,
) -> None:
    """Mirror live in-progress RTE loop accumulators into persistent storage."""
    if not getattr(coordinator, "_batt_loop_active", False):
        bucket["active_rte_loop"] = None
        return
    bucket["active_rte_loop"] = {
        "active": True,
        "start_soc": round(float(getattr(coordinator, "_batt_loop_start_soc", curr_soc)), 2),
        "peak_soc": round(float(getattr(coordinator, "_batt_loop_peak_soc", curr_soc)), 2),
        "ac_in_kwh": round(float(getattr(coordinator, "_batt_loop_ac_in_kwh", 0.0)), 4),
        "ac_out_kwh": round(float(getattr(coordinator, "_batt_loop_ac_out_kwh", 0.0)), 4),
        "dc_in_kwh": round(float(getattr(coordinator, "_batt_loop_dc_in_kwh", 0.0)), 4),
        "dc_out_kwh": round(float(getattr(coordinator, "_batt_loop_dc_out_kwh", 0.0)), 4),
        "loop_hours": round(float(getattr(coordinator, "_batt_loop_hours", 0.0)), 3),
        "last_ts": now.isoformat(timespec="seconds"),
        "last_soc": round(float(curr_soc), 2),
    }


def _finalize_rte_loop(
    coordinator: GridIQCoordinator,
    bucket: dict[str, Any],
    *,
    now: datetime.datetime,
    start_soc: float,
    peak_soc: float,
    end_soc: float,
    ac_in: float,
    ac_out: float,
    dc_in: float,
    dc_out: float,
) -> bool:
    """Record a completed closed-loop RTE sample (decomposing AC RTE, Battery DC RTE & Inverter Eff.)."""
    cap_ref = float(
        bucket.get("learned_capacity_kwh")
        or coordinator.controls.get("battery_capacity", DEFAULT_BATTERY_SIZE_KWH)
    )
    residual_dc_kwh = ((end_soc - start_soc) / 100.0) * cap_ref
    adj_ac_out = ac_out + (residual_dc_kwh * 0.95)
    adj_dc_out = dc_out + residual_dc_kwh
    if ac_in <= 2.0 or adj_ac_out <= 1.0:
        return False
    est_rte = adj_ac_out / ac_in
    if not (_MIN_VALID_RTE <= est_rte <= _MAX_VALID_RTE):
        return False

    prev_rte = bucket.get("learned_rte")
    smoothed_rte = (
        est_rte
        if prev_rte is None
        else ((1.0 - _EWMA_ALPHA) * float(prev_rte)) + (_EWMA_ALPHA * est_rte)
    )
    bucket["learned_rte"] = round(smoothed_rte, 4)
    bucket["rte_samples_count"] = int(bucket.get("rte_samples_count", 0)) + 1

    est_dc_rte: float | None = None
    est_inv_eff: float | None = None
    if dc_in > 1.5 and adj_dc_out > 0.8:
        cand_dc = adj_dc_out / dc_in
        if _MIN_VALID_DC_RTE <= cand_dc <= _MAX_VALID_DC_RTE:
            est_dc_rte = cand_dc
            prev_dc = bucket.get("learned_dc_rte")
            sm_dc = (
                est_dc_rte
                if prev_dc is None
                else ((1.0 - _EWMA_ALPHA) * float(prev_dc)) + (_EWMA_ALPHA * est_dc_rte)
            )
            bucket["learned_dc_rte"] = round(sm_dc, 4)
            cand_inv = math.sqrt(est_rte / est_dc_rte)
            if _MIN_VALID_INV_EFF <= cand_inv <= _MAX_VALID_INV_EFF:
                est_inv_eff = cand_inv
                prev_inv = bucket.get("learned_inverter_eff")
                sm_inv = (
                    est_inv_eff
                    if prev_inv is None
                    else ((1.0 - _EWMA_ALPHA) * float(prev_inv)) + (_EWMA_ALPHA * est_inv_eff)
                )
                bucket["learned_inverter_eff"] = round(sm_inv, 4)

    rte_runs: list[dict[str, Any]] = bucket.setdefault("rte_runs", [])
    rte_runs.append(
        {
            "date": now.strftime("%Y-%m-%d %H:%M"),
            "start_soc": round(start_soc, 1),
            "peak_soc": round(peak_soc, 1),
            "end_soc": round(end_soc, 1),
            "ac_in_kwh": round(ac_in, 2),
            "ac_out_kwh": round(adj_ac_out, 2),
            "measured_rte_pct": round(est_rte * 100.0, 1),
            "smoothed_rte_pct": round(smoothed_rte * 100.0, 1),
            "measured_dc_rte_pct": round(est_dc_rte * 100.0, 1) if est_dc_rte is not None else None,
            "measured_inv_eff_pct": round(est_inv_eff * 100.0, 1) if est_inv_eff is not None else None,
        }
    )
    if len(rte_runs) > 10:
        del rte_runs[:-10]

    _LOGGER.info(
        "GridIQ learned battery RTE sample: %.1f%% (DC=%s%%, Inv=%s%%, swing %.1f%% -> %.1f%% -> %.1f%%, smoothed=%.1f%%)",
        est_rte * 100.0,
        f"{est_dc_rte * 100.0:.1f}" if est_dc_rte is not None else "n/a",
        f"{est_inv_eff * 100.0:.1f}" if est_inv_eff is not None else "n/a",
        start_soc,
        peak_soc,
        end_soc,
        smoothed_rte * 100.0,
    )
    return True


def update_battery_learning(
    coordinator: GridIQCoordinator, now: datetime.datetime | None = None
) -> bool:
    """Integrate battery DC/AC power & temperature to update capacity, RTE, curves & thermal model."""
    if now is None:
        now = dt_util.now().replace(tzinfo=None)

    bucket = _ensure_learning_bucket(coordinator)

    curr_soc = coordinator.get_float(CONF_BATTERY_SOC, -1.0)
    if not (0.0 <= curr_soc <= 100.0):
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    batt_dc_kw = coordinator.get_power_kw(CONF_BATTERY_POWER, 0.0)
    grid_kw = coordinator.get_power_kw(CONF_GRID_POWER, 0.0)
    pv_kw = max(0.0, coordinator.get_power_kw(CONF_PV_POWER, 0.0))
    home_kw = max(0.0, coordinator.get_power_kw(CONF_HOME_POWER, 0.0))
    ac_batt_kw = grid_kw + pv_kw - home_kw

    prev_ts: datetime.datetime | None = getattr(coordinator, "_batt_learn_prev_ts", None)
    prev_soc: float | None = getattr(coordinator, "_batt_learn_prev_soc", None)
    prev_dc_kw: float = float(getattr(coordinator, "_batt_learn_prev_dc_kw", batt_dc_kw))
    prev_ac_kw: float = float(getattr(coordinator, "_batt_learn_prev_ac_kw", ac_batt_kw))

    coordinator._batt_learn_prev_ts = now
    coordinator._batt_learn_prev_soc = curr_soc
    coordinator._batt_learn_prev_dc_kw = batt_dc_kw
    coordinator._batt_learn_prev_ac_kw = ac_batt_kw

    if prev_ts is None or prev_soc is None:
        if _hydrate_persisted_rte_loop(coordinator, bucket, now, curr_soc):
            _save_active_rte_loop(coordinator, bucket, now, curr_soc)
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    dt_hrs = (now - prev_ts).total_seconds() / 3600.0
    if dt_hrs <= 0.0 or dt_hrs > _MAX_SAMPLE_GAP_HRS:
        coordinator._batt_seg_dir = None
        coordinator._batt_therm_idle_active = False
        coordinator._batt_therm_act_active = False
        if not (
            0.0 < dt_hrs <= _MAX_RESTART_GAP_HRS
            and abs(curr_soc - prev_soc) <= _MAX_RESTART_SOC_JUMP_PCT
            and getattr(coordinator, "_batt_loop_active", False)
        ):
            coordinator._batt_loop_active = False
            bucket["active_rte_loop"] = None
        else:
            _save_active_rte_loop(coordinator, bucket, now, curr_soc)
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    if abs(curr_soc - prev_soc) > 12.0:
        coordinator._batt_seg_dir = None
        coordinator._batt_loop_active = False
        bucket["active_rte_loop"] = None
        _publish_learning_telemetry(coordinator, bucket, now)
        return False

    avg_dc_kw = 0.5 * (prev_dc_kw + batt_dc_kw)
    avg_ac_kw = 0.5 * (prev_ac_kw + ac_batt_kw)
    dirty = False

    # -------------------------------------------------------------------------
    # 0. CAPABILITY-GATED 7x6 RATE CURVE + PACK THERMAL LEARNER
    # -------------------------------------------------------------------------
    inv_tel = read_inverter_telemetry(coordinator)
    inv_caps = get_active_inverter_adapter(coordinator).effective_capabilities(
        coordinator.config
    )
    batt_temp_c = (
        float(inv_tel.battery_temp_c)
        if inv_tel.battery_temp_c is not None
        else float(DEFAULT_BATTERY_TEMP_C)
    )
    temp_measured = inv_caps.supports_battery_temp and (inv_tel.battery_temp_c is not None)
    mid_soc = 0.5 * (prev_soc + curr_soc)
    max_chg_cfg = max(
        0.0, float(coordinator.controls.get("max_charge_rate", DEFAULT_MAX_CHARGE_RATE_KW))
    )
    max_exp_cfg = max(
        0.0, float(coordinator.controls.get("max_export_rate", DEFAULT_MAX_EXPORT_RATE_KW))
    )

    # 0A. Direct BMS limit telemetry (CCL/DCL -> kW) works even while idle or gentle-charging
    if inv_caps.supports_bms_power_limits:
        if inv_tel.bms_max_charge_kw is not None and max_chg_cfg > 0.0:
            bms_chg = min(max_chg_cfg, max(0.0, float(inv_tel.bms_max_charge_kw)))
            if _record_rate_curve_sample(
                coordinator,
                bucket,
                direction="charge",
                soc_pct=curr_soc,
                temp_c=batt_temp_c,
                observed_kw=bms_chg,
                is_unthrottled=True,
                allow_zero=True,
            ):
                dirty = True
        if inv_tel.bms_max_discharge_kw is not None and max_exp_cfg > 0.0:
            bms_dis = min(max_exp_cfg, max(0.0, float(inv_tel.bms_max_discharge_kw)))
            if _record_rate_curve_sample(
                coordinator,
                bucket,
                direction="discharge",
                soc_pct=curr_soc,
                temp_c=batt_temp_c,
                observed_kw=bms_dis,
                is_unthrottled=True,
                allow_zero=True,
            ):
                dirty = True

    # 0B. Passive observed DC power curve learning (universal fallback when no BMS limits)
    target_attrs = coordinator.data.get("target_export_attrs") or {}
    export_mode = str(target_attrs.get("export_mode") or "")
    has_throttled_import = target_attrs.get("target_import_kw") is not None

    if avg_dc_kw >= 0.5 and inv_tel.bms_max_charge_kw is None:
        is_unthrottled_chg = (
            export_mode in _UNTHROTTLED_CHARGE_MODES and not has_throttled_import
        )
        if _record_rate_curve_sample(
            coordinator,
            bucket,
            direction="charge",
            soc_pct=mid_soc,
            temp_c=batt_temp_c,
            observed_kw=avg_dc_kw,
            is_unthrottled=is_unthrottled_chg,
        ):
            dirty = True
    elif avg_dc_kw <= -0.5 and inv_tel.bms_max_discharge_kw is None:
        cur_target_exp = float(coordinator.data.get("target_export_kw", 0.0))
        is_unthrottled_dis = (
            export_mode in _UNTHROTTLED_EXPORT_MODES
            or (max_exp_cfg > 0.5 and cur_target_exp >= max_exp_cfg * 0.95)
        )
        if _record_rate_curve_sample(
            coordinator,
            bucket,
            direction="discharge",
            soc_pct=mid_soc,
            temp_c=batt_temp_c,
            observed_kw=abs(avg_dc_kw),
            is_unthrottled=is_unthrottled_dis,
        ):
            dirty = True

    if inv_caps.supports_battery_temp and _update_pack_thermal_learning(
        coordinator,
        bucket,
        now=now,
        dt_hrs=dt_hrs,
        avg_dc_kw=avg_dc_kw,
        batt_temp_c=batt_temp_c,
        temp_measured=temp_measured,
    ):
        dirty = True

    # -------------------------------------------------------------------------
    # 1. CONTIGUOUS SINGLE-DIRECTION SEGMENT -> USABLE CAPACITY (kWh)
    # -------------------------------------------------------------------------
    seg_dir = getattr(coordinator, "_batt_seg_dir", None)
    if abs(avg_dc_kw) >= _ACTIVE_POWER_THRESHOLD_KW:
        cur_dir = "chg" if avg_dc_kw > 0.0 else "dis"
        if seg_dir is None:
            coordinator._batt_seg_dir = cur_dir
            coordinator._batt_seg_start_soc = prev_soc
            coordinator._batt_seg_dc_kwh = 0.0
        elif seg_dir != cur_dir:
            if _finalize_capacity_segment(coordinator, bucket, prev_soc, now):
                dirty = True
            coordinator._batt_seg_dir = cur_dir
            coordinator._batt_seg_start_soc = prev_soc
            coordinator._batt_seg_dc_kwh = 0.0

        coordinator._batt_seg_dc_kwh = float(getattr(coordinator, "_batt_seg_dc_kwh", 0.0)) + (
            abs(avg_dc_kw) * dt_hrs
        )
    elif seg_dir is not None:
        if _finalize_capacity_segment(coordinator, bucket, curr_soc, now):
            dirty = True
        coordinator._batt_seg_dir = None
        coordinator._batt_seg_start_soc = None
        coordinator._batt_seg_dc_kwh = 0.0

    # -------------------------------------------------------------------------
    # 2. CLOSED-LOOP SoC CYCLE -> END-TO-END ROUND-TRIP EFFICIENCY (RTE %)
    # -------------------------------------------------------------------------
    loop_active = bool(getattr(coordinator, "_batt_loop_active", False))
    if not loop_active:
        loop_active = _hydrate_persisted_rte_loop(coordinator, bucket, now, prev_soc)

    def _start_new_rte_loop(s_soc: float, p_soc: float) -> None:
        coordinator._batt_loop_active = True
        coordinator._batt_loop_start_soc = s_soc
        coordinator._batt_loop_peak_soc = max(s_soc, p_soc)
        coordinator._batt_loop_ac_in_kwh = 0.0
        coordinator._batt_loop_ac_out_kwh = 0.0
        coordinator._batt_loop_dc_in_kwh = 0.0
        coordinator._batt_loop_dc_out_kwh = 0.0
        coordinator._batt_loop_hours = 0.0

    if not loop_active:
        if avg_dc_kw >= 0.5:
            _start_new_rte_loop(prev_soc, curr_soc)
            loop_active = True

    if loop_active:
        loop_hours = float(getattr(coordinator, "_batt_loop_hours", 0.0))
        ac_in = float(getattr(coordinator, "_batt_loop_ac_in_kwh", 0.0))
        ac_out = float(getattr(coordinator, "_batt_loop_ac_out_kwh", 0.0))
        dc_in = float(getattr(coordinator, "_batt_loop_dc_in_kwh", 0.0))
        dc_out = float(getattr(coordinator, "_batt_loop_dc_out_kwh", 0.0))
        start_soc = float(getattr(coordinator, "_batt_loop_start_soc", curr_soc))
        peak_soc = float(getattr(coordinator, "_batt_loop_peak_soc", curr_soc))
        prev_swing_pct = peak_soc - start_soc

        is_turnaround_close = (
            (avg_dc_kw >= 0.5 or batt_dc_kw >= 0.5)
            and prev_swing_pct >= _MIN_SWING_PCT
            and (peak_soc - prev_soc) >= (0.80 * prev_swing_pct)
            and (start_soc - 5.0) <= prev_soc <= (start_soc + 5.0)
        )
        if is_turnaround_close:
            if _finalize_rte_loop(
                coordinator,
                bucket,
                now=now,
                start_soc=start_soc,
                peak_soc=peak_soc,
                end_soc=prev_soc,
                ac_in=ac_in,
                ac_out=ac_out,
                dc_in=dc_in,
                dc_out=dc_out,
            ):
                dirty = True
            _start_new_rte_loop(prev_soc, curr_soc)
            loop_hours = 0.0
            ac_in = ac_out = dc_in = dc_out = 0.0
            start_soc = prev_soc
            peak_soc = max(prev_soc, curr_soc)

        loop_hours += dt_hrs
        peak_soc = max(peak_soc, curr_soc)
        if avg_ac_kw > 0.0:
            ac_in += avg_ac_kw * dt_hrs
        elif avg_ac_kw < 0.0:
            ac_out += abs(avg_ac_kw) * dt_hrs

        if avg_dc_kw > 0.0:
            dc_in += avg_dc_kw * dt_hrs
        elif avg_dc_kw < 0.0:
            dc_out += abs(avg_dc_kw) * dt_hrs

        coordinator._batt_loop_hours = loop_hours
        coordinator._batt_loop_ac_in_kwh = ac_in
        coordinator._batt_loop_ac_out_kwh = ac_out
        coordinator._batt_loop_dc_in_kwh = dc_in
        coordinator._batt_loop_dc_out_kwh = dc_out
        coordinator._batt_loop_peak_soc = peak_soc

        swing_pct = peak_soc - start_soc
        if (
            swing_pct >= _MIN_SWING_PCT
            and (start_soc - 5.0) <= curr_soc <= (start_soc + 1.0)
            and avg_dc_kw <= 0.0
        ):
            if _finalize_rte_loop(
                coordinator,
                bucket,
                now=now,
                start_soc=start_soc,
                peak_soc=peak_soc,
                end_soc=curr_soc,
                ac_in=ac_in,
                ac_out=ac_out,
                dc_in=dc_in,
                dc_out=dc_out,
            ):
                dirty = True
            coordinator._batt_loop_active = False
            bucket["active_rte_loop"] = None
        elif loop_hours > _MAX_LOOP_HOURS or curr_soc < (start_soc - 6.0):
            coordinator._batt_loop_active = False
            bucket["active_rte_loop"] = None
        else:
            _save_active_rte_loop(coordinator, bucket, now, curr_soc)

    _publish_learning_telemetry(coordinator, bucket, now)
    return dirty
