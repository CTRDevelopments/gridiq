# GridIQ Energy Controller for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![Tests](https://img.shields.io/badge/pytest-37%20passing-2ECC71.svg)](tests/test_hardware_safety.py)

**GridIQ** is a hardware-agnostic Home Assistant energy management integration and Lovelace dashboard suite. It combines a **48-hour Dynamic Programming (DP) battery optimizer**, **multi-supplier UK tariff comparison**, **physics-based battery & thermal modeling**, **smart EV charging coordination**, and **heat pump Model Predictive Control (MPC)**—built around strict hardware safety invariants and non-destructive baseline restoration.

![GridIQ Live Overview](docs/images/dashboard-overview.png)

---

## Key Features

### 48-Hour Multi-Tariff DP Optimizer & Real-Time Dispatcher
- **Continuous 96-slot Dynamic Programming:** Solves across Today and Tomorrow (48 hours) with live SoC snapping, real-time billing reconciliation, half-hourly tariff comparison across multiple UK suppliers (via live regional Kraken rates and optional account rate sensors), and Free Energy / Supplier Smart Slot support.
- **Configurable Charge Rate & Efficiency:** Adjust **Max Battery Charge Rate** and **Round-Trip Efficiency** directly in **Controls**, alongside **End-of-Day Min SoC**, **Max Grid Charge SoC**, **Battery Wear Cost**, and **Minimum Profit Margin**.
- **Gentle Off-Peak Charging & Weekly Cell Balance:** Spreads overnight bulk charging cleanly across your off-peak window with a 1-hour balancing hold and automatic Sunday 100% balance (automatically skipped if solar PV naturally reached ≥99.5% within the past 6 days).

### Passive Battery Health & Learning
- **Learned Usable Capacity:** Tracks contiguous charge/discharge segments (`≥25%` SoC span) to estimate real usable pack capacity (kWh) while rejecting outlier jumps.
- **Learned Round-Trip Efficiency:** Measures closed-loop charge/discharge cycles returning close to starting SoC to refine effective AC round-trip efficiency over time.
- **Opt-In Shadow / Apply Toggle:** **Apply Learned Battery Stats** defaults to read-only observation; switch it on when ready to feed learned capacity and efficiency back into the planner and 48h DP solver.

### Heat Pump Thermal Modeling, MPC & Calibration (`custom:gridiq-thermal-card`)
- **24-Hour Thermal Envelope & EN 14511 COP Prediction:** Forecasts hourly heat pump demand, protects battery runway via **HP Battery Quarantine**, and optimizes daily Domestic Hot Water (DHW) timing.
- **Autonomous or Controllable Modes:** Works with Vaillant eBUSd/MQTT, Generic Home Assistant heat pumps (`climate` / `water_heater`), or read-only **Autonomous / Monitor-Only** mode (zero hardware writes).
- **Passive Solar Gain & Commissioning Tests:** Passively calibrates solar heat gain ($\gamma$) from live indoor temperature and supports Decay, Step, and Emitter commissioning tests with restart-safe deadlines and verified readback restores.

### Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)
- **Up to 2 Vehicles + Guest:** Auto-discovers **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, and **Generic EV** profiles with geofence veto, wake/refresh orchestration, and per-vehicle target SoC.
- **Supplier Smart-Slot & Solar Excess Coordination:** Coordinates house battery holds during Octopus IOG / E.ON Next Drive Smart slots, dynamically modulates Solar Excess charging above your house battery buffer, and enforces per-phase overload protection.

### Hardware Safety & Manufacturer-Agnostic Architecture
- **Zero Brand Logic in Core Engines:** All hardware differences live behind `InverterCapabilities`, adapting controls automatically to what each integration exposes.
- **Non-Destructive Baselines & Verified Restores:** Minimum SoC is never written until the pre-existing reserve is read and saved. GridIQ tracks each field's `last_written` value alongside its saved original, waits briefly for MQTT / polled Modbus readback confirmation, and leaves manual changes untouched on retries, reloads, or removals (including **Battery Minimum Reserve SoC** manual overrides). Heat pump restores use the same 3-way check and retry every 60 seconds only while still active.
- **Cold-Start Recovery:** Automatically triggers a one-shot forecast and dispatch sync the moment `battery_soc` or thermal sensors come online after a Home Assistant restart.
- **Automated Safety Regression Suite:** Backed by **37 `pytest` tests** (`tests/test_hardware_safety.py`) running continuously in GitHub Actions alongside Hassfest and HACS validation.

---

## Supported Hardware

| Domain | Adapters | Notes |
|---|---|---|
| **Inverters & Batteries** | **Victron GX** (HA / MQTT), **Victron Modbus TCP**, **SolaX Modbus** (SolaX, Solis, Growatt, Sofar), **Generic Home Assistant Inverter** | Supports 1-phase & 3-phase, split import/export meters, Victron Reg 2901 readback, and SolaX Mode 1 RAM / Sofar Passive / Work Mode. |
| **EV Chargers** | **Victron EVCS**, **Generic Home Assistant EV Charger**, **Advisory / Monitor-Only** | Capability-gated current modulation, display lock, and 3-phase overload protection. |
| **EV Vehicles** | **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, **Generic EV** | Up to 2 named vehicles plus Guest detection with geofence away-veto. |
| **Heat Pumps & DHW** | **Vaillant (eBUSd / MQTT)**, **Generic Home Assistant Heat Pump** (myVAILLANT, MelCloud, Daikin, Nibe, etc.), **Autonomous / Monitor-Only** | Built-in datasheet COP curves, optional solar immersion diverter boost, and verified readback restores. |
| **Solar & Tariffs** | **Solcast Solar**, UK regional **Kraken API** + optional account rate sensors (e.g. BottlecapDave Octopus Energy), Custom ToU periods | Built-in adaptive Solcast hourly damping and optional Agile Days 2–3 forecast. |

---

## Installation

### Requirements
- **Home Assistant `2024.12.0` or newer**
- **HACS** installed (recommended) or manual `custom_components` installation

### Install via HACS
1. Open **HACS → Integrations** in Home Assistant.
2. Click the top-right menu (**⋮**) → **Custom repositories**.
3. Add `https://github.com/CTRDevelopments/gridiq` with category **Integration** and click **Add**.
4. Search for **GridIQ Energy Controller**, click **Download**, and restart Home Assistant.

### Manual Installation
1. Download the release archive and copy `custom_components/gridiq` into `<config>/custom_components/gridiq`.
2. Restart Home Assistant.

### Initial Setup
1. Go to **Settings → Devices & Services → Add Integration** and search for **GridIQ Energy Controller**.
2. Follow the guided multi-step wizard (Inverter & Battery → Tariffs & Forecasts → Off-Peak Periods → optional Heat Pump & EV modules).
3. Add the auto-registered Lovelace cards to any dashboard:
   - `type: custom:gridiq-card` — Main Energy Controller (**Live**, **Agenda**, **Rates**, **Solar**, **Controls**)
   - `type: custom:gridiq-ev-card` — EV Charging Controller
   - `type: custom:gridiq-thermal-card` — Heat Pump & Thermal Controller

For step-by-step setup, tuning, and troubleshooting, see the full **[User Guide](docs/USER_GUIDE.md)**.

---

## Dashboard Gallery

| View | Preview |
|---|---|
| **48h Cross-Day DP Foresight** | ![48h DP Foresight](docs/images/dp-cross-day-foresight.png) |
| **Agenda & Half-Hourly Schedule** | ![Agenda Schedule](docs/images/agenda-schedule.png) |
| **Multi-Tariff Rate Comparison** | ![Rates Curve](docs/images/rates-curve.png) |
| **Adaptive Solar Damping** | ![Solar Damping](docs/images/solar-damping.png) |
| **Controls, Limits & Efficiency** | ![Controls Tab](docs/images/controls-tab.png) |
| **Thermal Overview & Calibration** | ![Thermal Card](docs/images/thermal-card.png) |
| **EV Live Charging & Fleet Control** | ![EV Card Live](docs/images/ev-card-live.png) |

---

## Documentation & Support

- **[GridIQ User Guide](docs/USER_GUIDE.md)** — Complete setup, entity mapping, tuning, physics model explanations, services, and troubleshooting.
- **Issues & Feature Requests:** Open an issue on [GitHub Issues](https://github.com/CTRDevelopments/gridiq/issues).
