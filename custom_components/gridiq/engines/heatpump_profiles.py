"""Heat pump model profiles, COP/EER performance matrices, and modulation specs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

OAT_KEYS: list[float] = [-7.0, -2.0, 2.0, 7.0, 12.0, 17.0]
FLOW_KEYS: list[float] = [25.0, 30.0, 35.0, 40.0, 45.0, 50.0, 55.0, 60.0]
EER_OAT_KEYS: list[float] = [20.0, 25.0, 30.0, 35.0]
EER_FLOW_KEYS: list[float] = [7.0, 15.0, 18.0]


def bilinear_interp(
    table: dict[float, dict[float, float]],
    x_keys: list[float],
    y_keys: list[float],
    x: float,
    y: float,
) -> float:
    """2D bilinear interpolation clamped to table bounds."""
    x = max(x_keys[0], min(x, x_keys[-1]))
    y = max(y_keys[0], min(y, y_keys[-1]))

    x1 = next((k for k in reversed(x_keys) if k <= x), x_keys[0])
    x2 = next((k for k in x_keys if k >= x), x_keys[-1])
    y1 = next((k for k in reversed(y_keys) if k <= y), y_keys[0])
    y2 = next((k for k in y_keys if k >= y), y_keys[-1])

    def lerp(v: float, v1: float, v2: float, out1: float, out2: float) -> float:
        return out1 if v1 == v2 else out1 + (v - v1) * (out2 - out1) / (v2 - v1)

    q1 = lerp(y, y1, y2, table[x1][y1], table[x1][y2])
    q2 = lerp(y, y1, y2, table[x2][y1], table[x2][y2])
    return lerp(x, x1, x2, q1, q2)


# Exact calibrated Vaillant aroTHERM plus 7kW (R290) heating COP & cooling EER tables
_VAILLANT_7KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.4, 30.0: 3.1, 35.0: 2.9, 40.0: 2.5, 45.0: 2.2, 50.0: 1.9, 55.0: 1.7, 60.0: 1.5},
    -2.0: {25.0: 4.1, 30.0: 3.7, 35.0: 3.4, 40.0: 3.0, 45.0: 2.6, 50.0: 2.2, 55.0: 1.9, 60.0: 1.7},
    2.0: {25.0: 5.0, 30.0: 4.5, 35.0: 4.1, 40.0: 3.5, 45.0: 3.0, 50.0: 2.6, 55.0: 2.3, 60.0: 2.0},
    7.0: {25.0: 6.0, 30.0: 5.3, 35.0: 4.8, 40.0: 4.1, 45.0: 3.5, 50.0: 3.0, 55.0: 2.6, 60.0: 2.3},
    12.0: {25.0: 7.5, 30.0: 6.8, 35.0: 6.2, 40.0: 5.1, 45.0: 4.3, 50.0: 3.7, 55.0: 3.2, 60.0: 2.8},
    17.0: {25.0: 8.5, 30.0: 7.8, 35.0: 7.0, 40.0: 5.9, 45.0: 5.1, 50.0: 4.4, 55.0: 3.8, 60.0: 3.3},
}

_DEFAULT_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 3.5, 15.0: 4.8, 18.0: 5.2},
    25.0: {7.0: 3.1, 15.0: 4.3, 18.0: 4.7},
    30.0: {7.0: 2.8, 15.0: 3.8, 18.0: 4.2},
    35.0: {7.0: 2.4, 15.0: 3.2, 18.0: 3.6},
}


def _scale_cop_table(
    base_table: dict[float, dict[float, float]],
    factor_low_flow: float,
    factor_high_flow: float,
) -> dict[float, dict[float, float]]:
    """Scale a base COP table smoothly across 25°C..60°C flow temperatures."""
    scaled: dict[float, dict[float, float]] = {}
    for oat, row in base_table.items():
        scaled[oat] = {}
        for flow, val in row.items():
            t = (flow - 25.0) / 35.0
            factor = factor_low_flow * (1.0 - t) + factor_high_flow * t
            scaled[oat][flow] = round(val * factor, 2)
    return scaled


@dataclass(frozen=True)
class HeatPumpProfile:
    """Performance specification and COP/EER tables for an air-to-water heat pump."""

    name: str
    manufacturer: str
    refrigerant: str
    max_output_kw: float
    min_elec_w: float
    standby_w: float
    supports_cooling: bool
    is_custom: bool
    cop_table: dict[float, dict[float, float]]
    eer_table: dict[float, dict[float, float]]


HEATPUMP_PROFILES: dict[str, HeatPumpProfile] = {
    "Vaillant aroTHERM plus 5kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 5kW",
        manufacturer="Vaillant",
        refrigerant="R290",
        max_output_kw=5.0,
        min_elec_w=280.0,
        standby_w=25.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 1.03, 1.02),
        eer_table=_DEFAULT_EER,
    ),
    "Vaillant aroTHERM plus 7kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 7kW",
        manufacturer="Vaillant",
        refrigerant="R290",
        max_output_kw=7.0,
        min_elec_w=350.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_VAILLANT_7KW_COP,
        eer_table=_DEFAULT_EER,
    ),
    "Vaillant aroTHERM plus 10kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 10kW",
        manufacturer="Vaillant",
        refrigerant="R290",
        max_output_kw=10.0,
        min_elec_w=480.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 1.04, 1.03),
        eer_table=_DEFAULT_EER,
    ),
    "Vaillant aroTHERM plus 12kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 12kW",
        manufacturer="Vaillant",
        refrigerant="R290",
        max_output_kw=12.0,
        min_elec_w=550.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 1.01, 1.00),
        eer_table=_DEFAULT_EER,
    ),
    "Mitsubishi Ecodan 8.5kW (R32)": HeatPumpProfile(
        name="Mitsubishi Ecodan 8.5kW (R32)",
        manufacturer="Mitsubishi",
        refrigerant="R32",
        max_output_kw=8.5,
        min_elec_w=450.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.96, 0.90),
        eer_table=_DEFAULT_EER,
    ),
    "Mitsubishi Ecodan 11.2kW (R32)": HeatPumpProfile(
        name="Mitsubishi Ecodan 11.2kW (R32)",
        manufacturer="Mitsubishi",
        refrigerant="R32",
        max_output_kw=11.2,
        min_elec_w=550.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.95, 0.89),
        eer_table=_DEFAULT_EER,
    ),
    "Daikin Altherma 3 8kW (R32)": HeatPumpProfile(
        name="Daikin Altherma 3 8kW (R32)",
        manufacturer="Daikin",
        refrigerant="R32",
        max_output_kw=8.0,
        min_elec_w=420.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.98, 0.92),
        eer_table=_DEFAULT_EER,
    ),
    "Samsung EHS Mono HT 8kW (R32)": HeatPumpProfile(
        name="Samsung EHS Mono HT 8kW (R32)",
        manufacturer="Samsung",
        refrigerant="R32",
        max_output_kw=8.0,
        min_elec_w=450.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.97, 0.93),
        eer_table=_DEFAULT_EER,
    ),
    "Grant Aerona³ 10kW (R32)": HeatPumpProfile(
        name="Grant Aerona³ 10kW (R32)",
        manufacturer="Grant",
        refrigerant="R32",
        max_output_kw=10.0,
        min_elec_w=500.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.99, 0.92),
        eer_table=_DEFAULT_EER,
    ),
    "Generic / Custom ASHP": HeatPumpProfile(
        name="Generic / Custom ASHP",
        manufacturer="Generic",
        refrigerant="R32/R290",
        max_output_kw=7.0,
        min_elec_w=350.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=True,
        cop_table=_scale_cop_table(_VAILLANT_7KW_COP, 0.95, 0.90),
        eer_table=_DEFAULT_EER,
    ),
}

HEATPUMP_MODEL_OPTIONS: list[str] = list(HEATPUMP_PROFILES.keys())
DEFAULT_MODEL_NAME: str = "Vaillant aroTHERM plus 7kW"


def get_heatpump_profile(model_name: str | None) -> HeatPumpProfile:
    """Return the HeatPumpProfile matching model_name (falling back to Vaillant 7kW)."""
    if model_name and model_name in HEATPUMP_PROFILES:
        return HEATPUMP_PROFILES[model_name]
    return HEATPUMP_PROFILES[DEFAULT_MODEL_NAME]


def get_profile_cop(profile: HeatPumpProfile, oat: float, flow: float) -> float:
    """Interpolate heating COP for the selected heat pump profile."""
    return bilinear_interp(profile.cop_table, OAT_KEYS, FLOW_KEYS, oat, flow)


def get_profile_eer(profile: HeatPumpProfile, oat: float, flow: float) -> float:
    """Interpolate cooling EER for the selected heat pump profile."""
    return bilinear_interp(profile.eer_table, EER_OAT_KEYS, EER_FLOW_KEYS, oat, flow)


def get_profile_summary(model_name: str | None) -> dict[str, Any]:
    """Return serializable metadata for websocket/card display."""
    p = get_heatpump_profile(model_name)
    return {
        "name": p.name,
        "manufacturer": p.manufacturer,
        "refrigerant": p.refrigerant,
        "max_output_kw": p.max_output_kw,
        "min_elec_w": p.min_elec_w,
        "standby_w": p.standby_w,
        "cop_a7_w35": round(get_profile_cop(p, 7.0, 35.0), 2),
        "cop_a2_w45": round(get_profile_cop(p, 2.0, 45.0), 2),
        "is_custom": p.is_custom,
    }
