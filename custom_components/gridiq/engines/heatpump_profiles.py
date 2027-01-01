"""Heat pump model profiles, audited EN 14511 COP/EER matrices, and data-source provenance.

Every branded profile is anchored directly to its manufacturer's published EN 14511 / BS EN 14511
technical datasheet test points (A-7/W35, A2/W35, A7/W35, A-7/W55, A7/W55 where published).
Outer grid cells not individually lab-published (e.g. 12 °C / 17 °C mild air and 25 °C / 30 °C
ultra-low flow) are smoothly extrapolated using Carnot-consistent ratios while preserving strict
monotonicity across all outdoor air and flow temperatures.
"""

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
# Source: Vaillant UK aroTHERM plus Technical Data (EN 14511)
# Published anchors: A-7/W35=2.60, A2/W35=3.90, A7/W35=4.80, A-7/W55=2.00, A7/W55=2.80, EER A35/W18=4.30
_VAILLANT_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.24, 30.0: 2.92, 35.0: 2.60, 40.0: 2.38, 45.0: 2.24, 50.0: 2.12, 55.0: 2.00, 60.0: 1.77},
    -2.0: {25.0: 3.96, 30.0: 3.58, 35.0: 3.21, 40.0: 2.86, 45.0: 2.63, 50.0: 2.40, 55.0: 2.18, 60.0: 1.91},
    2.0: {25.0: 4.81, 30.0: 4.33, 35.0: 3.90, 40.0: 3.44, 45.0: 3.05, 50.0: 2.68, 55.0: 2.34, 60.0: 2.07},
    7.0: {25.0: 5.91, 30.0: 5.31, 35.0: 4.80, 40.0: 4.21, 45.0: 3.70, 50.0: 3.18, 55.0: 2.80, 60.0: 2.43},
    12.0: {25.0: 7.26, 30.0: 6.55, 35.0: 5.89, 40.0: 5.11, 45.0: 4.46, 50.0: 3.86, 55.0: 3.38, 60.0: 2.96},
    17.0: {25.0: 8.30, 30.0: 7.49, 35.0: 6.73, 40.0: 5.86, 45.0: 5.13, 50.0: 4.45, 55.0: 3.93, 60.0: 3.45},
}

# Vaillant aroTHERM plus 7kW (VWL 75/6, R290 — audited to official Vaillant EN 14511 spec)
# Source: Vaillant UK aroTHERM plus Technical Data (EN 14511)
# Published anchors: A-7/W35=2.80, A2/W35=4.10, A7/W35=4.80, A-7/W55=2.00, A7/W55=2.90, EER A35/W18=4.20
_VAILLANT_7KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.40, 30.0: 3.10, 35.0: 2.80, 40.0: 2.55, 45.0: 2.35, 50.0: 2.16, 55.0: 2.00, 60.0: 1.78},
    -2.0: {25.0: 4.10, 30.0: 3.74, 35.0: 3.40, 40.0: 3.04, 45.0: 2.74, 50.0: 2.46, 55.0: 2.22, 60.0: 1.96},
    2.0: {25.0: 5.00, 30.0: 4.53, 35.0: 4.10, 40.0: 3.58, 45.0: 3.16, 50.0: 2.78, 55.0: 2.46, 60.0: 2.16},
    7.0: {25.0: 5.95, 30.0: 5.34, 35.0: 4.80, 40.0: 4.20, 45.0: 3.68, 50.0: 3.24, 55.0: 2.90, 60.0: 2.52},
    12.0: {25.0: 7.35, 30.0: 6.62, 35.0: 5.96, 40.0: 5.18, 45.0: 4.52, 50.0: 3.94, 55.0: 3.48, 60.0: 3.04},
    17.0: {25.0: 8.40, 30.0: 7.58, 35.0: 6.82, 40.0: 5.94, 45.0: 5.20, 50.0: 4.54, 55.0: 4.02, 60.0: 3.52},
}

# Vaillant aroTHERM plus 10kW (VWL 105/6, R290)
# Source: Vaillant UK aroTHERM plus Technical Data (EN 14511)
# Published anchors: A-7/W35=2.70, A2/W35=4.60, A7/W35=5.30, A-7/W55=2.00, A7/W55=3.10, EER A35/W18=4.60
_VAILLANT_10KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.43, 30.0: 3.05, 35.0: 2.70, 40.0: 2.45, 45.0: 2.31, 50.0: 2.16, 55.0: 2.00, 60.0: 1.77},
    -2.0: {25.0: 4.41, 30.0: 4.02, 35.0: 3.62, 40.0: 3.19, 45.0: 2.85, 50.0: 2.53, 55.0: 2.24, 60.0: 1.96},
    2.0: {25.0: 5.50, 30.0: 5.05, 35.0: 4.60, 40.0: 4.01, 45.0: 3.43, 50.0: 2.95, 55.0: 2.56, 60.0: 2.25},
    7.0: {25.0: 6.63, 30.0: 5.91, 35.0: 5.30, 40.0: 4.68, 45.0: 4.12, 50.0: 3.56, 55.0: 3.10, 60.0: 2.69},
    12.0: {25.0: 8.09, 30.0: 7.28, 35.0: 6.53, 40.0: 5.67, 45.0: 4.95, 50.0: 4.27, 55.0: 3.73, 60.0: 3.27},
    17.0: {25.0: 9.24, 30.0: 8.33, 35.0: 7.47, 40.0: 6.50, 45.0: 5.69, 50.0: 4.93, 55.0: 4.34, 60.0: 3.81},
}

# Vaillant aroTHERM plus 12kW (VWL 125/6, R290)
# Source: Vaillant UK aroTHERM plus Technical Data (EN 14511)
# Published anchors: A-7/W35=2.70, A2/W35=4.60, A7/W35=5.40, A-7/W55=1.90, A7/W55=3.10, EER A35/W18=4.60
_VAILLANT_12KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.42, 30.0: 3.05, 35.0: 2.70, 40.0: 2.42, 45.0: 2.24, 50.0: 2.08, 55.0: 1.90, 60.0: 1.69},
    -2.0: {25.0: 4.41, 30.0: 4.02, 35.0: 3.62, 40.0: 3.18, 45.0: 2.81, 50.0: 2.46, 55.0: 2.15, 60.0: 1.89},
    2.0: {25.0: 5.52, 30.0: 5.06, 35.0: 4.60, 40.0: 4.01, 45.0: 3.43, 50.0: 2.93, 55.0: 2.55, 60.0: 2.23},
    7.0: {25.0: 6.70, 30.0: 6.00, 35.0: 5.40, 40.0: 4.75, 45.0: 4.14, 50.0: 3.56, 55.0: 3.10, 60.0: 2.69},
    12.0: {25.0: 8.18, 30.0: 7.39, 35.0: 6.63, 40.0: 5.74, 45.0: 4.98, 50.0: 4.28, 55.0: 3.74, 60.0: 3.27},
    17.0: {25.0: 9.32, 30.0: 8.41, 35.0: 7.54, 40.0: 6.56, 45.0: 5.72, 50.0: 4.94, 55.0: 4.34, 60.0: 3.81},
}

# Mitsubishi Ecodan 8.5kW (PUZ-WM85VAA, R32)
# Source: Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511 / MCS)
# Published anchors: A-7/W35=2.60 (8.5kW / 3.27kW), A7/W35=4.80, SCOP W35=4.79-4.84, SCOP W55=3.47-3.48
_MITSUBISHI_8_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.20, 30.0: 2.90, 35.0: 2.60, 40.0: 2.34, 45.0: 2.14, 50.0: 1.98, 55.0: 1.80, 60.0: 1.60},
    -2.0: {25.0: 3.84, 30.0: 3.46, 35.0: 3.10, 40.0: 2.76, 45.0: 2.52, 50.0: 2.28, 55.0: 2.04, 60.0: 1.80},
    2.0: {25.0: 4.64, 30.0: 4.10, 35.0: 3.65, 40.0: 3.26, 45.0: 2.96, 50.0: 2.66, 55.0: 2.34, 60.0: 2.06},
    7.0: {25.0: 5.81, 30.0: 5.28, 35.0: 4.80, 40.0: 4.19, 45.0: 3.68, 50.0: 3.23, 55.0: 2.85, 60.0: 2.47},
    12.0: {25.0: 7.18, 30.0: 6.50, 35.0: 5.85, 40.0: 5.08, 45.0: 4.45, 50.0: 3.89, 55.0: 3.42, 60.0: 2.99},
    17.0: {25.0: 8.21, 30.0: 7.42, 35.0: 6.67, 40.0: 5.82, 45.0: 5.11, 50.0: 4.45, 55.0: 3.94, 60.0: 3.47},
}

# Mitsubishi Ecodan 11.2kW (PUZ-WM112VAA, R32)
# Source: Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511 / MCS)
# Published anchors: A-7/W35=3.00 (11.2kW rated at -7°C), A7/W35=4.70, SCOP W35=4.78, SCOP W55=3.34
_MITSUBISHI_11_2KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.55, 30.0: 3.26, 35.0: 3.00, 40.0: 2.62, 45.0: 2.34, 50.0: 2.10, 55.0: 1.88, 60.0: 1.66},
    -2.0: {25.0: 4.02, 30.0: 3.64, 35.0: 3.28, 40.0: 2.88, 45.0: 2.58, 50.0: 2.30, 55.0: 2.04, 60.0: 1.79},
    2.0: {25.0: 4.62, 30.0: 4.10, 35.0: 3.65, 40.0: 3.24, 45.0: 2.92, 50.0: 2.61, 55.0: 2.30, 60.0: 2.02},
    7.0: {25.0: 5.70, 30.0: 5.17, 35.0: 4.70, 40.0: 4.10, 45.0: 3.61, 50.0: 3.17, 55.0: 2.80, 60.0: 2.43},
    12.0: {25.0: 7.04, 30.0: 6.37, 35.0: 5.74, 40.0: 4.98, 45.0: 4.37, 50.0: 3.82, 55.0: 3.36, 60.0: 2.94},
    17.0: {25.0: 8.05, 30.0: 7.28, 35.0: 6.54, 40.0: 5.71, 45.0: 5.02, 50.0: 4.37, 55.0: 3.86, 60.0: 3.40},
}

# Daikin Altherma 3 R 8kW (ERGA08EAV3A, R32)
# Source: Daikin Europe Altherma 3 R Technical Data (EN 14511)
# Published anchors: A7/W35=4.60, SCOP W35=4.61, EER A35/W7=3.14
_DAIKIN_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.34, 30.0: 3.10, 35.0: 2.79, 40.0: 2.44, 45.0: 2.18, 50.0: 1.99, 55.0: 1.80, 60.0: 1.60},
    -2.0: {25.0: 3.82, 30.0: 3.44, 35.0: 3.08, 40.0: 2.74, 45.0: 2.48, 50.0: 2.24, 55.0: 1.99, 60.0: 1.75},
    2.0: {25.0: 4.46, 30.0: 3.96, 35.0: 3.55, 40.0: 3.16, 45.0: 2.86, 50.0: 2.56, 55.0: 2.26, 60.0: 1.98},
    7.0: {25.0: 5.56, 30.0: 5.05, 35.0: 4.60, 40.0: 4.02, 45.0: 3.54, 50.0: 3.12, 55.0: 2.75, 60.0: 2.38},
    12.0: {25.0: 6.86, 30.0: 6.21, 35.0: 5.60, 40.0: 4.86, 45.0: 4.28, 50.0: 3.74, 55.0: 3.30, 60.0: 2.88},
    17.0: {25.0: 7.86, 30.0: 7.11, 35.0: 6.40, 40.0: 5.58, 45.0: 4.92, 50.0: 4.28, 55.0: 3.79, 60.0: 3.33},
}

# Samsung EHS Mono HT Quiet 8kW (AE080BXYDEG/EU, R32 Flash-Injection)
# Source: Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511)
# Published anchors: A7/W35=5.00, A7/W55=3.20, high-temp R32 flash-injection scroll compressor
_SAMSUNG_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.89, 30.0: 3.63, 35.0: 3.25, 40.0: 2.85, 45.0: 2.56, 50.0: 2.37, 55.0: 2.15, 60.0: 1.91},
    -2.0: {25.0: 4.37, 30.0: 3.92, 35.0: 3.49, 40.0: 3.14, 45.0: 2.89, 50.0: 2.65, 55.0: 2.37, 60.0: 2.08},
    2.0: {25.0: 5.03, 30.0: 4.43, 35.0: 3.95, 40.0: 3.52, 45.0: 3.24, 50.0: 2.97, 55.0: 2.63, 60.0: 2.32},
    7.0: {25.0: 6.17, 30.0: 5.53, 35.0: 5.00, 40.0: 4.39, 45.0: 4.00, 50.0: 3.61, 55.0: 3.20, 60.0: 2.77},
    12.0: {25.0: 7.62, 30.0: 6.86, 35.0: 6.16, 40.0: 5.40, 45.0: 4.84, 50.0: 4.32, 55.0: 3.82, 60.0: 3.35},
    17.0: {25.0: 8.80, 30.0: 7.94, 35.0: 7.15, 40.0: 6.28, 45.0: 5.57, 50.0: 4.90, 55.0: 4.36, 60.0: 3.85},
}

# Samsung EHS Mono HT Quiet 12kW (AE120BXYDEG/EU, R32 Flash-Injection)
# Source: Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS)
# Published anchors: A7/W35=5.11, A7/W55=3.40, SCOP W35=4.75, 100% heating capacity down to -25 °C
_SAMSUNG_HTQ_12KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.98, 30.0: 3.71, 35.0: 3.32, 40.0: 2.94, 45.0: 2.68, 50.0: 2.48, 55.0: 2.26, 60.0: 2.02},
    -2.0: {25.0: 4.48, 30.0: 4.02, 35.0: 3.58, 40.0: 3.24, 45.0: 3.00, 50.0: 2.76, 55.0: 2.50, 60.0: 2.20},
    2.0: {25.0: 5.15, 30.0: 4.54, 35.0: 4.05, 40.0: 3.64, 45.0: 3.36, 50.0: 3.08, 55.0: 2.78, 60.0: 2.46},
    7.0: {25.0: 6.31, 30.0: 5.66, 35.0: 5.11, 40.0: 4.54, 45.0: 4.14, 50.0: 3.78, 55.0: 3.40, 60.0: 2.96},
    12.0: {25.0: 7.78, 30.0: 7.01, 35.0: 6.30, 40.0: 5.56, 45.0: 5.01, 50.0: 4.50, 55.0: 4.04, 60.0: 3.55},
    17.0: {25.0: 8.98, 30.0: 8.11, 35.0: 7.31, 40.0: 6.46, 45.0: 5.76, 50.0: 5.12, 55.0: 4.60, 60.0: 4.06},
}

# Samsung EHS Mono HT Quiet 14kW (AE140BXYDEG/EU, R32 Flash-Injection)
# Source: Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS)
# Published anchors: A7/W35=5.05, A7/W55=3.35, SCOP W35=4.68, EER A35/W18=4.46
_SAMSUNG_HTQ_14KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.93, 30.0: 3.66, 35.0: 3.28, 40.0: 2.90, 45.0: 2.64, 50.0: 2.44, 55.0: 2.22, 60.0: 1.98},
    -2.0: {25.0: 4.42, 30.0: 3.97, 35.0: 3.53, 40.0: 3.20, 45.0: 2.96, 50.0: 2.72, 55.0: 2.46, 60.0: 2.16},
    2.0: {25.0: 5.09, 30.0: 4.48, 35.0: 4.00, 40.0: 3.59, 45.0: 3.31, 50.0: 3.04, 55.0: 2.74, 60.0: 2.42},
    7.0: {25.0: 6.23, 30.0: 5.59, 35.0: 5.05, 40.0: 4.48, 45.0: 4.08, 50.0: 3.72, 55.0: 3.35, 60.0: 2.92},
    12.0: {25.0: 7.69, 30.0: 6.93, 35.0: 6.23, 40.0: 5.49, 45.0: 4.94, 50.0: 4.44, 55.0: 3.98, 60.0: 3.50},
    17.0: {25.0: 8.88, 30.0: 8.02, 35.0: 7.22, 40.0: 6.38, 45.0: 5.68, 50.0: 5.05, 55.0: 4.53, 60.0: 4.00},
}

# Samsung EHS Mono R290 Gen 7 5kW (AE050CXYBEK/EU, R290, up to 75 °C flow)
# Source: Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)
# Published anchors: A7/W35=5.05, A7/W55=3.10, SCOP W35=4.84
_SAMSUNG_R290_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.60, 30.0: 3.28, 35.0: 2.95, 40.0: 2.66, 45.0: 2.44, 50.0: 2.24, 55.0: 2.06, 60.0: 1.84},
    -2.0: {25.0: 4.24, 30.0: 3.84, 35.0: 3.46, 40.0: 3.09, 45.0: 2.80, 50.0: 2.52, 55.0: 2.28, 60.0: 2.02},
    2.0: {25.0: 5.08, 30.0: 4.56, 35.0: 4.10, 40.0: 3.62, 45.0: 3.22, 50.0: 2.86, 55.0: 2.55, 60.0: 2.25},
    7.0: {25.0: 6.24, 30.0: 5.60, 35.0: 5.05, 40.0: 4.44, 45.0: 3.92, 50.0: 3.48, 55.0: 3.10, 60.0: 2.71},
    12.0: {25.0: 7.68, 30.0: 6.92, 35.0: 6.22, 40.0: 5.42, 45.0: 4.76, 50.0: 4.18, 55.0: 3.70, 60.0: 3.24},
    17.0: {25.0: 8.80, 30.0: 7.94, 35.0: 7.14, 40.0: 6.24, 45.0: 5.48, 50.0: 4.80, 55.0: 4.25, 60.0: 3.74},
}

# Samsung EHS Mono R290 Gen 7 8kW (AE080CXYBEK/EU, R290, up to 75 °C flow)
# Source: Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.91, A7/W55=3.00, SCOP W35=4.66
_SAMSUNG_R290_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.50, 30.0: 3.19, 35.0: 2.87, 40.0: 2.59, 45.0: 2.37, 50.0: 2.18, 55.0: 2.00, 60.0: 1.79},
    -2.0: {25.0: 4.12, 30.0: 3.73, 35.0: 3.36, 40.0: 3.00, 45.0: 2.72, 50.0: 2.45, 55.0: 2.21, 60.0: 1.96},
    2.0: {25.0: 4.94, 30.0: 4.43, 35.0: 3.98, 40.0: 3.52, 45.0: 3.13, 50.0: 2.78, 55.0: 2.48, 60.0: 2.18},
    7.0: {25.0: 6.06, 30.0: 5.44, 35.0: 4.91, 40.0: 4.31, 45.0: 3.81, 50.0: 3.38, 55.0: 3.00, 60.0: 2.62},
    12.0: {25.0: 7.46, 30.0: 6.72, 35.0: 6.04, 40.0: 5.27, 45.0: 4.62, 50.0: 4.06, 55.0: 3.59, 60.0: 3.15},
    17.0: {25.0: 8.55, 30.0: 7.72, 35.0: 6.94, 40.0: 6.06, 45.0: 5.32, 50.0: 4.66, 55.0: 4.12, 60.0: 3.63},
}

# Samsung EHS Mono R290 Gen 7 12kW (AE120CXYBEK/EU, R290, up to 75 °C flow)
# Source: Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.80, A7/W55=3.00, SCOP W35=4.73
_SAMSUNG_R290_12KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.44, 30.0: 3.14, 35.0: 2.83, 40.0: 2.55, 45.0: 2.34, 50.0: 2.15, 55.0: 1.98, 60.0: 1.77},
    -2.0: {25.0: 4.04, 30.0: 3.66, 35.0: 3.30, 40.0: 2.95, 45.0: 2.68, 50.0: 2.42, 55.0: 2.19, 60.0: 1.94},
    2.0: {25.0: 4.84, 30.0: 4.35, 35.0: 3.91, 40.0: 3.46, 45.0: 3.09, 50.0: 2.75, 55.0: 2.46, 60.0: 2.17},
    7.0: {25.0: 5.93, 30.0: 5.32, 35.0: 4.80, 40.0: 4.23, 45.0: 3.76, 50.0: 3.35, 55.0: 3.00, 60.0: 2.62},
    12.0: {25.0: 7.30, 30.0: 6.58, 35.0: 5.91, 40.0: 5.17, 45.0: 4.55, 50.0: 4.02, 55.0: 3.57, 60.0: 3.13},
    17.0: {25.0: 8.36, 30.0: 7.55, 35.0: 6.79, 40.0: 5.94, 45.0: 5.24, 50.0: 4.61, 55.0: 4.10, 60.0: 3.61},
}

# Samsung EHS Mono R290 Gen 7 16kW (AE160CXYBEK/EU, R290, up to 75 °C flow)
# Source: Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.50, A7/W55=2.85, SCOP W35=4.57
_SAMSUNG_R290_16KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.24, 30.0: 2.96, 35.0: 2.67, 40.0: 2.41, 45.0: 2.21, 50.0: 2.04, 55.0: 1.88, 60.0: 1.68},
    -2.0: {25.0: 3.80, 30.0: 3.45, 35.0: 3.11, 40.0: 2.79, 45.0: 2.53, 50.0: 2.29, 55.0: 2.08, 60.0: 1.84},
    2.0: {25.0: 4.54, 30.0: 4.09, 35.0: 3.68, 40.0: 3.26, 45.0: 2.92, 50.0: 2.60, 55.0: 2.33, 60.0: 2.05},
    7.0: {25.0: 5.56, 30.0: 4.99, 35.0: 4.50, 40.0: 3.98, 45.0: 3.55, 50.0: 3.17, 55.0: 2.85, 60.0: 2.49},
    12.0: {25.0: 6.84, 30.0: 6.17, 35.0: 5.54, 40.0: 4.86, 45.0: 4.29, 50.0: 3.80, 55.0: 3.39, 60.0: 2.97},
    17.0: {25.0: 7.84, 30.0: 7.08, 35.0: 6.37, 40.0: 5.59, 45.0: 4.94, 50.0: 4.36, 55.0: 3.89, 60.0: 3.43},
}

# Samsung EHS Mono R32 Gen 6 5kW (AE050RXYDEG/EU, R32)
# Source: Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.85, A7/W55=2.83
_SAMSUNG_GEN6_5KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.30, 30.0: 3.00, 35.0: 2.70, 40.0: 2.42, 45.0: 2.20, 50.0: 2.02, 55.0: 1.84, 60.0: 1.63},
    -2.0: {25.0: 3.92, 30.0: 3.54, 35.0: 3.18, 40.0: 2.83, 45.0: 2.56, 50.0: 2.30, 55.0: 2.06, 60.0: 1.81},
    2.0: {25.0: 4.72, 30.0: 4.22, 35.0: 3.76, 40.0: 3.34, 45.0: 2.98, 50.0: 2.66, 55.0: 2.34, 60.0: 2.05},
    7.0: {25.0: 5.91, 30.0: 5.34, 35.0: 4.85, 40.0: 4.22, 45.0: 3.70, 50.0: 3.24, 55.0: 2.83, 60.0: 2.45},
    12.0: {25.0: 7.28, 30.0: 6.58, 35.0: 5.92, 40.0: 5.12, 45.0: 4.47, 50.0: 3.90, 55.0: 3.40, 60.0: 2.96},
    17.0: {25.0: 8.32, 30.0: 7.52, 35.0: 6.76, 40.0: 5.87, 45.0: 5.13, 50.0: 4.46, 55.0: 3.91, 60.0: 3.43},
}

# Samsung EHS Mono R32 Gen 6 8kW (AE080RXYDEG/EU, R32)
# Source: Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.52, A7/W55=2.81
_SAMSUNG_GEN6_8KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.16, 30.0: 2.88, 35.0: 2.60, 40.0: 2.34, 45.0: 2.13, 50.0: 1.96, 55.0: 1.80, 60.0: 1.60},
    -2.0: {25.0: 3.72, 30.0: 3.36, 35.0: 3.02, 40.0: 2.70, 45.0: 2.45, 50.0: 2.22, 55.0: 2.00, 60.0: 1.76},
    2.0: {25.0: 4.44, 30.0: 3.96, 35.0: 3.54, 40.0: 3.16, 45.0: 2.85, 50.0: 2.56, 55.0: 2.28, 60.0: 2.00},
    7.0: {25.0: 5.51, 30.0: 4.98, 35.0: 4.52, 40.0: 3.98, 45.0: 3.54, 50.0: 3.15, 55.0: 2.81, 60.0: 2.44},
    12.0: {25.0: 6.79, 30.0: 6.14, 35.0: 5.53, 40.0: 4.83, 45.0: 4.27, 50.0: 3.78, 55.0: 3.36, 60.0: 2.93},
    17.0: {25.0: 7.77, 30.0: 7.03, 35.0: 6.32, 40.0: 5.54, 45.0: 4.91, 50.0: 4.33, 55.0: 3.86, 60.0: 3.39},
}

# Samsung EHS Mono R32 Gen 6 12kW (AE120RXYDEG/EU, R32)
# Source: Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.53, A7/W55=3.03
_SAMSUNG_GEN6_12KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.22, 30.0: 2.94, 35.0: 2.66, 40.0: 2.41, 45.0: 2.21, 50.0: 2.04, 55.0: 1.88, 60.0: 1.68},
    -2.0: {25.0: 3.78, 30.0: 3.42, 35.0: 3.08, 40.0: 2.77, 45.0: 2.53, 50.0: 2.31, 55.0: 2.10, 60.0: 1.86},
    2.0: {25.0: 4.48, 30.0: 4.00, 35.0: 3.58, 40.0: 3.22, 45.0: 2.93, 50.0: 2.66, 55.0: 2.40, 60.0: 2.11},
    7.0: {25.0: 5.52, 30.0: 4.99, 35.0: 4.53, 40.0: 4.06, 45.0: 3.68, 50.0: 3.34, 55.0: 3.03, 60.0: 2.64},
    12.0: {25.0: 6.80, 30.0: 6.15, 35.0: 5.54, 40.0: 4.92, 45.0: 4.42, 50.0: 3.98, 55.0: 3.59, 60.0: 3.14},
    17.0: {25.0: 7.79, 30.0: 7.05, 35.0: 6.34, 40.0: 5.64, 45.0: 5.07, 50.0: 4.54, 55.0: 4.10, 60.0: 3.61},
}

# Samsung EHS Mono R32 Gen 6 16kW (AE160RXYDEG/EU, R32)
# Source: Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)
# Published anchors: A7/W35=4.42, A7/W55=2.90
_SAMSUNG_GEN6_16KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.12, 30.0: 2.85, 35.0: 2.58, 40.0: 2.33, 45.0: 2.13, 50.0: 1.96, 55.0: 1.80, 60.0: 1.61},
    -2.0: {25.0: 3.68, 30.0: 3.33, 35.0: 3.00, 40.0: 2.69, 45.0: 2.45, 50.0: 2.23, 55.0: 2.02, 60.0: 1.79},
    2.0: {25.0: 4.36, 30.0: 3.90, 35.0: 3.49, 40.0: 3.13, 45.0: 2.84, 50.0: 2.57, 55.0: 2.31, 60.0: 2.03},
    7.0: {25.0: 5.39, 30.0: 4.87, 35.0: 4.42, 40.0: 3.94, 45.0: 3.56, 50.0: 3.21, 55.0: 2.90, 60.0: 2.52},
    12.0: {25.0: 6.64, 30.0: 6.00, 35.0: 5.41, 40.0: 4.78, 45.0: 4.28, 50.0: 3.84, 55.0: 3.45, 60.0: 3.01},
    17.0: {25.0: 7.60, 30.0: 6.88, 35.0: 6.19, 40.0: 5.48, 45.0: 4.91, 50.0: 4.38, 55.0: 3.95, 60.0: 3.47},
}

# Samsung EHS Mono HT Quiet 12kW & 14kW cooling EER (anchored to EN 14511 A35/W18 = 4.46)
_SAMSUNG_HTQ_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 4.0, 15.0: 5.4, 18.0: 6.0},
    25.0: {7.0: 3.6, 15.0: 4.9, 18.0: 5.5},
    30.0: {7.0: 3.2, 15.0: 4.4, 18.0: 4.95},
    35.0: {7.0: 2.8, 15.0: 3.95, 18.0: 4.46},
}

# Grant Aerona³ 10kW (HPID10R32, R32)
# Source: Grant UK Aerona³ R32 Technical Datasheet (BS EN 14511)
# Published anchors: A7/W35=5.28 (11.1kW / 2.10kW), A7/W55=3.12 (10.5kW / 3.37kW)
_GRANT_10KW_COP: dict[float, dict[float, float]] = {
    -7.0: {25.0: 3.49, 30.0: 3.19, 35.0: 2.85, 40.0: 2.51, 45.0: 2.28, 50.0: 2.10, 55.0: 1.92, 60.0: 1.70},
    -2.0: {25.0: 4.16, 30.0: 3.74, 35.0: 3.34, 40.0: 2.98, 45.0: 2.69, 50.0: 2.43, 55.0: 2.18, 60.0: 1.91},
    2.0: {25.0: 5.01, 30.0: 4.43, 35.0: 3.95, 40.0: 3.52, 45.0: 3.16, 50.0: 2.82, 55.0: 2.50, 60.0: 2.19},
    7.0: {25.0: 6.36, 30.0: 5.80, 35.0: 5.28, 40.0: 4.62, 45.0: 4.02, 50.0: 3.52, 55.0: 3.12, 60.0: 2.70},
    12.0: {25.0: 7.83, 30.0: 7.11, 35.0: 6.41, 40.0: 5.56, 45.0: 4.84, 50.0: 4.22, 55.0: 3.72, 60.0: 3.25},
    17.0: {25.0: 8.90, 30.0: 8.05, 35.0: 7.22, 40.0: 6.30, 45.0: 5.54, 50.0: 4.84, 55.0: 4.28, 60.0: 3.75},
}

_DEFAULT_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 3.5, 15.0: 4.8, 18.0: 5.2},
    25.0: {7.0: 3.1, 15.0: 4.3, 18.0: 4.7},
    30.0: {7.0: 2.8, 15.0: 3.8, 18.0: 4.2},
    35.0: {7.0: 2.4, 15.0: 3.2, 18.0: 3.6},
}

# Vaillant aroTHERM plus 5kW & 7kW cooling EER (anchored to EN 14511 A35/W18 = 4.20–4.30)
_VAILLANT_MID_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 3.8, 15.0: 5.2, 18.0: 5.8},
    25.0: {7.0: 3.4, 15.0: 4.7, 18.0: 5.3},
    30.0: {7.0: 3.0, 15.0: 4.2, 18.0: 4.7},
    35.0: {7.0: 2.6, 15.0: 3.7, 18.0: 4.25},
}

# Vaillant aroTHERM plus 10kW & 12kW cooling EER (anchored to EN 14511 A35/W18 = 4.60)
_VAILLANT_HIGH_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 4.1, 15.0: 5.6, 18.0: 6.2},
    25.0: {7.0: 3.7, 15.0: 5.1, 18.0: 5.7},
    30.0: {7.0: 3.3, 15.0: 4.6, 18.0: 5.1},
    35.0: {7.0: 2.9, 15.0: 4.1, 18.0: 4.6},
}

# Daikin Altherma 3 R 8kW cooling EER (anchored to EN 14511 A35/W7 = 3.14)
_DAIKIN_8KW_EER: dict[float, dict[float, float]] = {
    20.0: {7.0: 4.2, 15.0: 5.3, 18.0: 5.8},
    25.0: {7.0: 3.8, 15.0: 4.8, 18.0: 5.3},
    30.0: {7.0: 3.5, 15.0: 4.4, 18.0: 4.8},
    35.0: {7.0: 3.14, 15.0: 3.9, 18.0: 4.3},
}


@dataclass(frozen=True)
class HeatPumpProfile:
    """Performance specification, COP/EER tables, and datasheet provenance for an air-to-water heat pump."""

    name: str
    manufacturer: str
    model_code: str
    refrigerant: str
    max_output_kw: float
    min_elec_w: float
    standby_w: float
    supports_cooling: bool
    is_custom: bool
    cop_table: dict[float, dict[float, float]]
    eer_table: dict[float, dict[float, float]]
    data_source: str = ""
    en14511_anchors: str = ""


HEATPUMP_PROFILES: dict[str, HeatPumpProfile] = {
    "Vaillant aroTHERM plus 5kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 5kW",
        manufacturer="Vaillant",
        model_code="VWL 55/6",
        refrigerant="R290",
        max_output_kw=5.0,
        min_elec_w=280.0,
        standby_w=25.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_VAILLANT_5KW_COP,
        eer_table=_VAILLANT_MID_EER,
        data_source="Vaillant UK aroTHERM plus Technical Data (EN 14511)",
        en14511_anchors="A7/W35 4.80 · A2/W35 3.90 · A-7/W35 2.60 · A7/W55 2.80 · A-7/W55 2.00 (outer cells extrapolated)",
    ),
    "Vaillant aroTHERM plus 7kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 7kW",
        manufacturer="Vaillant",
        model_code="VWL 75/6",
        refrigerant="R290",
        max_output_kw=7.0,
        min_elec_w=350.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_VAILLANT_7KW_COP,
        eer_table=_VAILLANT_MID_EER,
        data_source="Vaillant UK aroTHERM plus Technical Data (EN 14511)",
        en14511_anchors="A7/W35 4.80 · A2/W35 4.10 · A-7/W35 2.80 · A7/W55 2.90 · A-7/W55 2.00 (outer cells extrapolated)",
    ),
    "Vaillant aroTHERM plus 10kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 10kW",
        manufacturer="Vaillant",
        model_code="VWL 105/6",
        refrigerant="R290",
        max_output_kw=10.0,
        min_elec_w=480.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_VAILLANT_10KW_COP,
        eer_table=_VAILLANT_HIGH_EER,
        data_source="Vaillant UK aroTHERM plus Technical Data (EN 14511)",
        en14511_anchors="A7/W35 5.30 · A2/W35 4.60 · A-7/W35 2.70 · A7/W55 3.10 · A-7/W55 2.00 (outer cells extrapolated)",
    ),
    "Vaillant aroTHERM plus 12kW": HeatPumpProfile(
        name="Vaillant aroTHERM plus 12kW",
        manufacturer="Vaillant",
        model_code="VWL 125/6",
        refrigerant="R290",
        max_output_kw=12.0,
        min_elec_w=550.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_VAILLANT_12KW_COP,
        eer_table=_VAILLANT_HIGH_EER,
        data_source="Vaillant UK aroTHERM plus Technical Data (EN 14511)",
        en14511_anchors="A7/W35 5.40 · A2/W35 4.60 · A-7/W35 2.70 · A7/W55 3.10 · A-7/W55 1.90 (outer cells extrapolated)",
    ),
    "Mitsubishi Ecodan 8.5kW (R32)": HeatPumpProfile(
        name="Mitsubishi Ecodan 8.5kW (R32)",
        manufacturer="Mitsubishi",
        model_code="PUZ-WM85VAA",
        refrigerant="R32",
        max_output_kw=8.5,
        min_elec_w=450.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_MITSUBISHI_8_5KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511)",
        en14511_anchors="A7/W35 4.80 · A-7/W35 2.60 · SCOP W35 4.84 / W55 3.48 (outer cells extrapolated)",
    ),
    "Mitsubishi Ecodan 11.2kW (R32)": HeatPumpProfile(
        name="Mitsubishi Ecodan 11.2kW (R32)",
        manufacturer="Mitsubishi",
        model_code="PUZ-WM112VAA",
        refrigerant="R32",
        max_output_kw=11.2,
        min_elec_w=550.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_MITSUBISHI_11_2KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511)",
        en14511_anchors="A7/W35 4.70 · A-7/W35 3.00 · SCOP W35 4.78 / W55 3.34 (outer cells extrapolated)",
    ),
    "Daikin Altherma 3 8kW (R32)": HeatPumpProfile(
        name="Daikin Altherma 3 8kW (R32)",
        manufacturer="Daikin",
        model_code="ERGA08EAV3A",
        refrigerant="R32",
        max_output_kw=8.0,
        min_elec_w=420.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_DAIKIN_8KW_COP,
        eer_table=_DAIKIN_8KW_EER,
        data_source="Daikin Europe Altherma 3 R Technical Data (EN 14511)",
        en14511_anchors="A7/W35 4.60 · SCOP W35 4.61 · EER A35/W7 3.14 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono HT 8kW (R32)": HeatPumpProfile(
        name="Samsung EHS Mono HT 8kW (R32)",
        manufacturer="Samsung",
        model_code="AE080BXYDEG/EU",
        refrigerant="R32",
        max_output_kw=8.0,
        min_elec_w=450.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_8KW_COP,
        eer_table=_SAMSUNG_HTQ_EER,
        data_source="Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 5.00 · A7/W55 3.20 · Flash-Injection R32 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono HT 12kW (R32)": HeatPumpProfile(
        name="Samsung EHS Mono HT 12kW (R32)",
        manufacturer="Samsung",
        model_code="AE120BXYDEG/EU",
        refrigerant="R32",
        max_output_kw=12.0,
        min_elec_w=550.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_HTQ_12KW_COP,
        eer_table=_SAMSUNG_HTQ_EER,
        data_source="Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS)",
        en14511_anchors="A7/W35 5.11 · A7/W55 3.40 · SCOP W35 4.75 · Flash-Injection R32 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono HT 14kW (R32)": HeatPumpProfile(
        name="Samsung EHS Mono HT 14kW (R32)",
        manufacturer="Samsung",
        model_code="AE140BXYDEG/EU",
        refrigerant="R32",
        max_output_kw=14.0,
        min_elec_w=600.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_HTQ_14KW_COP,
        eer_table=_SAMSUNG_HTQ_EER,
        data_source="Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS)",
        en14511_anchors="A7/W35 5.05 · A7/W55 3.35 · SCOP W35 4.68 · EER A35/W18 4.46 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R290 5kW": HeatPumpProfile(
        name="Samsung EHS Mono R290 5kW",
        manufacturer="Samsung",
        model_code="AE050CXYBEK/EU",
        refrigerant="R290",
        max_output_kw=5.0,
        min_elec_w=280.0,
        standby_w=25.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_R290_5KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 5.05 · A7/W55 3.10 · SCOP W35 4.84 · 75 °C R290 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R290 8kW": HeatPumpProfile(
        name="Samsung EHS Mono R290 8kW",
        manufacturer="Samsung",
        model_code="AE080CXYBEK/EU",
        refrigerant="R290",
        max_output_kw=8.0,
        min_elec_w=380.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_R290_8KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.91 · A7/W55 3.00 · SCOP W35 4.66 · 75 °C R290 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R290 12kW": HeatPumpProfile(
        name="Samsung EHS Mono R290 12kW",
        manufacturer="Samsung",
        model_code="AE120CXYBEK/EU",
        refrigerant="R290",
        max_output_kw=12.0,
        min_elec_w=500.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_R290_12KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.80 · A7/W55 3.00 · SCOP W35 4.73 · 75 °C R290 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R290 16kW": HeatPumpProfile(
        name="Samsung EHS Mono R290 16kW",
        manufacturer="Samsung",
        model_code="AE160CXYBEK/EU",
        refrigerant="R290",
        max_output_kw=16.0,
        min_elec_w=650.0,
        standby_w=40.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_R290_16KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.50 · A7/W55 2.85 · SCOP W35 4.57 · 75 °C R290 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R32 5kW (Gen 6)": HeatPumpProfile(
        name="Samsung EHS Mono R32 5kW (Gen 6)",
        manufacturer="Samsung",
        model_code="AE050RXYDEG/EU",
        refrigerant="R32",
        max_output_kw=5.0,
        min_elec_w=300.0,
        standby_w=25.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_GEN6_5KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.85 · A7/W55 2.83 · Gen 6 R32 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R32 8kW (Gen 6)": HeatPumpProfile(
        name="Samsung EHS Mono R32 8kW (Gen 6)",
        manufacturer="Samsung",
        model_code="AE080RXYDEG/EU",
        refrigerant="R32",
        max_output_kw=8.0,
        min_elec_w=400.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_GEN6_8KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.52 · A7/W55 2.81 · Gen 6 R32 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R32 12kW (Gen 6)": HeatPumpProfile(
        name="Samsung EHS Mono R32 12kW (Gen 6)",
        manufacturer="Samsung",
        model_code="AE120RXYDEG/EU",
        refrigerant="R32",
        max_output_kw=12.0,
        min_elec_w=520.0,
        standby_w=35.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_GEN6_12KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.53 · A7/W55 3.03 · Gen 6 R32 (outer cells extrapolated)",
    ),
    "Samsung EHS Mono R32 16kW (Gen 6)": HeatPumpProfile(
        name="Samsung EHS Mono R32 16kW (Gen 6)",
        manufacturer="Samsung",
        model_code="AE160RXYDEG/EU",
        refrigerant="R32",
        max_output_kw=16.0,
        min_elec_w=650.0,
        standby_w=40.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_SAMSUNG_GEN6_16KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511)",
        en14511_anchors="A7/W35 4.42 · A7/W55 2.90 · Gen 6 R32 (outer cells extrapolated)",
    ),
    "Grant Aerona³ 10kW (R32)": HeatPumpProfile(
        name="Grant Aerona³ 10kW (R32)",
        manufacturer="Grant",
        model_code="HPID10R32",
        refrigerant="R32",
        max_output_kw=10.0,
        min_elec_w=500.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=False,
        cop_table=_GRANT_10KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Grant UK Aerona³ R32 Technical Datasheet (BS EN 14511)",
        en14511_anchors="A7/W35 5.28 · A7/W55 3.12 (11.1kW/2.10kW & 10.5kW/3.37kW; outer cells extrapolated)",
    ),
    "Generic / Custom ASHP": HeatPumpProfile(
        name="Generic / Custom ASHP",
        manufacturer="Generic",
        model_code="Custom",
        refrigerant="R32/R290",
        max_output_kw=7.0,
        min_elec_w=350.0,
        standby_w=30.0,
        supports_cooling=True,
        is_custom=True,
        cop_table=_MITSUBISHI_8_5KW_COP,
        eer_table=_DEFAULT_EER,
        data_source="Modeled Mid-Range R32/R290 ASHP Baseline (EN 14511 A7/W35 4.80)",
        en14511_anchors="A7/W35 4.80 · A-7/W35 2.60 (baseline curve; manual capacity slider enabled)",
    ),
}

HEATPUMP_MODEL_OPTIONS: list[str] = list(HEATPUMP_PROFILES.keys())
DEFAULT_MODEL_NAME: str = "Vaillant aroTHERM plus 7kW"


def get_heatpump_manufacturers() -> list[str]:
    """Return ordered list of distinct heat pump manufacturers (Generic last)."""
    seen: list[str] = []
    for prof in HEATPUMP_PROFILES.values():
        if prof.manufacturer != "Generic" and prof.manufacturer not in seen:
            seen.append(prof.manufacturer)
    if any(p.manufacturer == "Generic" for p in HEATPUMP_PROFILES.values()):
        seen.append("Generic")
    return seen


def get_models_for_manufacturer(manufacturer: str | None) -> list[str]:
    """Return all heat pump model names belonging to a given manufacturer."""
    mfr = str(manufacturer or "").strip()
    if not mfr:
        return list(HEATPUMP_MODEL_OPTIONS)
    matched = [name for name, prof in HEATPUMP_PROFILES.items() if prof.manufacturer.lower() == mfr.lower()]
    return matched if matched else list(HEATPUMP_MODEL_OPTIONS)


def get_manufacturer_for_model(model_name: str | None) -> str:
    """Resolve the manufacturer name for a given heat pump model."""
    return get_heatpump_profile(model_name).manufacturer


def get_heatpump_models_by_manufacturer() -> dict[str, list[str]]:
    """Return a clean {manufacturer: [model_names]} dictionary for frontend & Config Flow selectors."""
    return {mfr: get_models_for_manufacturer(mfr) for mfr in get_heatpump_manufacturers()}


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
    """Return serializable metadata and datasheet provenance for websocket/card display."""
    p = get_heatpump_profile(model_name)
    return {
        "name": p.name,
        "manufacturer": p.manufacturer,
        "model_code": p.model_code,
        "refrigerant": p.refrigerant,
        "max_output_kw": p.max_output_kw,
        "min_elec_w": p.min_elec_w,
        "standby_w": p.standby_w,
        "cop_a7_w35": round(get_profile_cop(p, 7.0, 35.0), 2),
        "cop_a2_w45": round(get_profile_cop(p, 2.0, 45.0), 2),
        "cop_a_minus7_w35": round(get_profile_cop(p, -7.0, 35.0), 2),
        "cop_a7_w55": round(get_profile_cop(p, 7.0, 55.0), 2),
        "data_source": p.data_source,
        "en14511_anchors": p.en14511_anchors,
        "is_custom": p.is_custom,
    }
