"""Heat pump model profiles, EN 14511 COP/EER matrices, and modulation specs."""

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


# Vaillant aroTHERM plus 5kW (VWL 55/6, R290)
_VAILLANT_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.24, 30.0: 2.92, 35.0: 2.60, 40.0: 2.31, 45.0: 2.24, 50.0: 2.20, 55.0: 2.00, 60.0: 1.77},
    -2.0: {25.0: 3.96, 30.0: 3.58, 35.0: 3.21, 40.0: 2.86, 45.0: 2.63, 50.0: 2.43, 55.0: 2.18, 60.0: 1.91},
    2.0: {25.0: 4.81, 30.0: 4.33, 35.0: 3.90, 40.0: 3.44, 45.0: 3.05, 50.0: 2.68, 55.0: 2.34, 60.0: 2.07},
    7.0: {25.0: 5.91, 30.0: 5.31, 35.0: 4.80, 40.0: 4.21, 45.0: 3.70, 50.0: 3.18, 55.0: 2.80, 60.0: 2.43},
    12.0: {25.0: 7.26, 30.0: 6.55, 35.0: 5.89, 40.0: 5.11, 45.0: 4.46, 50.0: 3.86, 55.0: 3.38, 60.0: 2.96},
    17.0: {25.0: 8.30, 30.0: 7.49, 35.0: 6.73, 40.0: 5.86, 45.0: 5.13, 50.0: 4.45, 55.0: 3.93, 60.0: 3.45},
}

# Vaillant aroTHERM plus 7kW (VWL 75/6, R290 — calibrated baseline)
_VAILLANT_7KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.40, 30.0: 3.10, 35.0: 2.90, 40.0: 2.50, 45.0: 2.20, 50.0: 1.90, 55.0: 1.70, 60.0: 1.50},
    -2.0: {25.0: 4.10, 30.0: 3.70, 35.0: 3.40, 40.0: 3.00, 45.0: 2.60, 50.0: 2.20, 55.0: 1.90, 60.0: 1.70},
    2.0: {25.0: 5.00, 30.0: 4.50, 35.0: 4.10, 40.0: 3.50, 45.0: 3.00, 50.0: 2.60, 55.0: 2.30, 60.0: 2.00},
    7.0: {25.0: 6.00, 30.0: 5.30, 35.0: 4.80, 40.0: 4.10, 45.0: 3.50, 50.0: 3.00, 55.0: 2.60, 60.0: 2.30},
    12.0: {25.0: 7.50, 30.0: 6.80, 35.0: 6.20, 40.0: 5.10, 45.0: 4.30, 50.0: 3.70, 55.0: 3.20, 60.0: 2.80},
    17.0: {25.0: 8.50, 30.0: 7.80, 35.0: 7.00, 40.0: 5.90, 45.0: 5.10, 50.0: 4.40, 55.0: 3.80, 60.0: 3.30},
}

# Vaillant aroTHERM plus 10kW (VWL 105/6, R290)
_VAILLANT_10KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.43, 30.0: 3.05, 35.0: 2.70, 40.0: 2.41, 45.0: 2.31, 50.0: 2.21, 55.0: 2.00, 60.0: 1.77},
    -2.0: {25.0: 4.41, 30.0: 4.02, 35.0: 3.62, 40.0: 3.19, 45.0: 2.85, 50.0: 2.53, 55.0: 2.24, 60.0: 1.96},
    2.0: {25.0: 5.50, 30.0: 5.05, 35.0: 4.60, 40.0: 4.01, 45.0: 3.43, 50.0: 2.95, 55.0: 2.56, 60.0: 2.25},
    7.0: {25.0: 6.63, 30.0: 5.91, 35.0: 5.30, 40.0: 4.68, 45.0: 4.12, 50.0: 3.52, 55.0: 3.10, 60.0: 2.69},
    12.0: {25.0: 8.09, 30.0: 7.28, 35.0: 6.53, 40.0: 5.67, 45.0: 4.95, 50.0: 4.27, 55.0: 3.73, 60.0: 3.27},
    17.0: {25.0: 9.24, 30.0: 8.33, 35.0: 7.47, 40.0: 6.50, 45.0: 5.69, 50.0: 4.93, 55.0: 4.34, 60.0: 3.81},
}

# Vaillant aroTHERM plus 12kW (VWL 125/6, R290)
_VAILLANT_12KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.42, 30.0: 3.05, 35.0: 2.70, 40.0: 2.40, 45.0: 2.26, 50.0: 2.10, 55.0: 1.90, 60.0: 1.69},
    -2.0: {25.0: 4.41, 30.0: 4.02, 35.0: 3.62, 40.0: 3.18, 45.0: 2.81, 50.0: 2.46, 55.0: 2.15, 60.0: 1.89},
    2.0: {25.0: 5.52, 30.0: 5.06, 35.0: 4.60, 40.0: 4.01, 45.0: 3.43, 50.0: 2.93, 55.0: 2.55, 60.0: 2.23},
    7.0: {25.0: 6.70, 30.0: 6.00, 35.0: 5.40, 40.0: 4.75, 45.0: 4.14, 50.0: 3.52, 55.0: 3.10, 60.0: 2.69},
    12.0: {25.0: 8.18, 30.0: 7.39, 35.0: 6.63, 40.0: 5.74, 45.0: 4.98, 50.0: 4.28, 55.0: 3.74, 60.0: 3.27},
    17.0: {25.0: 9.32, 30.0: 8.41, 35.0: 7.54, 40.0: 6.56, 45.0: 5.72, 50.0: 4.94, 55.0: 4.34, 60.0: 3.81},
}

# Mitsubishi Ecodan 8.5kW (PUZ-WM85VAA, R32)
_MITSUBISHI_8_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.35, 30.0: 3.08, 35.0: 2.75, 40.0: 2.42, 45.0: 2.20, 50.0: 2.04, 55.0: 1.85, 60.0: 1.64},
    -2.0: {25.0: 3.91, 30.0: 3.51, 35.0: 3.14, 40.0: 2.80, 45.0: 2.56, 50.0: 2.32, 55.0: 2.06, 60.0: 1.81},
    2.0: {25.0: 4.64, 30.0: 4.10, 35.0: 3.65, 40.0: 3.26, 45.0: 2.96, 50.0: 2.66, 55.0: 2.34, 60.0: 2.06},
    7.0: {25.0: 5.81, 30.0: 5.28, 35.0: 4.80, 40.0: 4.19, 45.0: 3.68, 50.0: 3.23, 55.0: 2.85, 60.0: 2.47},
    12.0: {25.0: 7.18, 30.0: 6.50, 35.0: 5.85, 40.0: 5.08, 45.0: 4.45, 50.0: 3.89, 55.0: 3.42, 60.0: 2.99},
    17.0: {25.0: 8.21, 30.0: 7.42, 35.0: 6.67, 40.0: 5.82, 45.0: 5.11, 50.0: 4.45, 55.0: 3.94, 60.0: 3.47},
}

# Mitsubishi Ecodan 11.2kW (PUZ-WM112VAA, R32)
_MITSUBISHI_11_2KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.29, 30.0: 3.02, 35.0: 2.70, 40.0: 2.38, 45.0: 2.15, 50.0: 1.99, 55.0: 1.80, 60.0: 1.60},
    -2.0: {25.0: 3.85, 30.0: 3.46, 35.0: 3.09, 40.0: 2.76, 45.0: 2.51, 50.0: 2.26, 55.0: 2.01, 60.0: 1.76},
    2.0: {25.0: 4.57, 30.0: 4.04, 35.0: 3.60, 40.0: 3.21, 45.0: 2.91, 50.0: 2.61, 55.0: 2.30, 60.0: 2.02},
    7.0: {25.0: 5.70, 30.0: 5.17, 35.0: 4.70, 40.0: 4.10, 45.0: 3.61, 50.0: 3.17, 55.0: 2.80, 60.0: 2.43},
    12.0: {25.0: 7.04, 30.0: 6.37, 35.0: 5.74, 40.0: 4.98, 45.0: 4.37, 50.0: 3.82, 55.0: 3.36, 60.0: 2.94},
    17.0: {25.0: 8.05, 30.0: 7.28, 35.0: 6.54, 40.0: 5.71, 45.0: 5.02, 50.0: 4.37, 55.0: 3.86, 60.0: 3.40},
}

# Daikin Altherma 3 8kW (ERGA08EAV3A, R32)
_DAIKIN_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.34, 30.0: 3.11, 35.0: 2.79, 40.0: 2.44, 45.0: 2.17, 50.0: 1.99, 55.0: 1.80, 60.0: 1.60},
    -2.0: {25.0: 3.74, 30.0: 3.35, 35.0: 2.98, 40.0: 2.68, 45.0: 2.46, 50.0: 2.24, 55.0: 1.99, 60.0: 1.75},
    2.0: {25.0: 4.33, 30.0: 3.77, 35.0: 3.34, 40.0: 3.00, 45.0: 2.78, 50.0: 2.52, 55.0: 2.23, 60.0: 1.96},
    7.0: {25.0: 5.44, 30.0: 4.94, 35.0: 4.50, 40.0: 3.92, 45.0: 3.46, 50.0: 3.06, 55.0: 2.70, 60.0: 2.34},
    12.0: {25.0: 6.73, 30.0: 6.09, 35.0: 5.49, 40.0: 4.77, 45.0: 4.19, 50.0: 3.68, 55.0: 3.24, 60.0: 2.84},
    17.0: {25.0: 7.71, 30.0: 6.97, 35.0: 6.27, 40.0: 5.48, 45.0: 4.82, 50.0: 4.21, 55.0: 3.73, 60.0: 3.28},
}

# Samsung EHS Mono HT Quiet 8kW (AE080BXYDEG/EU, R32 Flash-Injection)
_SAMSUNG_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.89, 30.0: 3.63, 35.0: 3.25, 40.0: 2.85, 45.0: 2.56, 50.0: 2.37, 55.0: 2.15, 60.0: 1.91},
    -2.0: {25.0: 4.37, 30.0: 3.92, 35.0: 3.49, 40.0: 3.14, 45.0: 2.89, 50.0: 2.65, 55.0: 2.37, 60.0: 2.08},
    2.0: {25.0: 5.03, 30.0: 4.43, 35.0: 3.95, 40.0: 3.52, 45.0: 3.24, 50.0: 2.97, 55.0: 2.63, 60.0: 2.32},
    7.0: {25.0: 6.17, 30.0: 5.53, 35.0: 5.00, 40.0: 4.39, 45.0: 4.00, 50.0: 3.61, 55.0: 3.20, 60.0: 2.77},
    12.0: {25.0: 7.62, 30.0: 6.86, 35.0: 6.16, 40.0: 5.40, 45.0: 4.84, 50.0: 4.32, 55.0: 3.82, 60.0: 3.35},
    17.0: {25.0: 8.80, 30.0: 7.94, 35.0: 7.15, 40.0: 6.28, 45.0: 5.57, 50.0: 4.90, 55.0: 4.36, 60.0: 3.85},
}

# Grant Aerona³ 10kW (HPID10R32, R32)
_GRANT_10KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.49, 30.0: 3.19, 35.0: 2.85, 40.0: 2.51, 45.0: 2.28, 50.0: 2.10, 55.0: 1.90, 60.0: 1.69},
    -2.0: {25.0: 4.16, 30.0: 3.74, 35.0: 3.34, 40.0: 2.98, 45.0: 2.69, 50.0: 2.41, 55.0: 2.13, 60.0: 1.87},
    2.0: {25.0: 5.01, 30.0: 4.43, 35.0: 3.95, 40.0: 3.52, 45.0: 3.16, 50.0: 2.78, 55.0: 2.43, 60.0: 2.14},
    7.0: {25.0: 6.32, 30.0: 5.76, 35.0: 5.25, 40.0: 4.56, 45.0: 3.92, 50.0: 3.35, 55.0: 2.95, 60.0: 2.56},
    12.0: {25.0: 7.79, 30.0: 7.07, 35.0: 6.37, 40.0: 5.50, 45.0: 4.74, 50.0: 4.07, 55.0: 3.55, 60.0: 3.11},
    17.0: {25.0: 8.85, 30.0: 8.00, 35.0: 7.18, 40.0: 6.24, 45.0: 5.44, 50.0: 4.70, 55.0: 4.13, 60.0: 3.63},
}

_DEFAULT_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 3.5, 15.0: 4.8, 18.0: 5.2},
    25.0: {7.0: 3.1, 15.0: 4.3, 18.0: 4.7},
    30.0: {7.0: 2.8, 15.0: 3.8, 18.0: 4.2},
    35.0: {7.0: 2.4, 15.0: 3.2, 18.0: 3.6},
}

_VAILLANT_HIGH_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 3.8, 15.0: 5.2, 18.0: 5.7},
    25.0: {7.0: 3.4, 15.0: 4.7, 18.0: 5.1},
    30.0: {7.0: 3.0, 15.0: 4.2, 18.0: 4.6},
    35.0: {7.0: 2.6, 15.0: 3.5, 18.0: 4.0},
}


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
        cop_table=_VAILLANT_5KW_COP,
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
        cop_table=_VAILLANT_10KW_COP,
        eer_table=_VAILLANT_HIGH_EER,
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
        cop_table=_VAILLANT_12KW_COP,
        eer_table=_VAILLANT_HIGH_EER,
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
        cop_table=_MITSUBISHI_8_5KW_COP,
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
        cop_table=_MITSUBISHI_11_2KW_COP,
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
        cop_table=_DAIKIN_8KW_COP,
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
        cop_table=_SAMSUNG_8KW_COP,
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
        cop_table=_GRANT_10KW_COP,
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
        cop_table=_MITSUBISHI_8_5KW_COP,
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
