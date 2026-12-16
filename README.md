# GridIQ Energy Controller for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![Tests](https://img.shields.io/badge/pytest-76%20passing-2ECC71.svg)](tests/test_hardware_safety.py)

**GridIQ** is a hardware-agnostic Home Assistant energy management integration and Lovelace dashboard suite. It combines a **48-hour Dynamic Programming (DP) battery optimizer**, **multi-supplier UK tariff comparison**, **Octopus Octoplus & Axle Energy VPP flexibility automation**, **Weekday/Weekend thermal-aware household load learning**, **physics-based battery & heat pump modeling**, and **smart EV charging coordination**—built around strict hardware safety invariants, two-step confirmation for high-risk overrides, and crash-proof control persistence.

![GridIQ Live Overview](docs/images/dashboard-overview.png)

---

## Key Features

### 48-Hour Multi-Tariff DP Optimizer & Real-Time Dispatcher
- **Continuous 96-Slot Dynamic Programming:** Solves across Today and Tomorrow (48 hours) with live SoC snapping, real-time billing reconciliation, half-hourly tariff comparison across multiple UK suppliers (via live regional Kraken rates and optional account rate sensors), and Free Energy / Supplier Smart Slot support.
- **Off-Peak Charge Modes & 100%-Only Balance Hold:** Choose a mutually-exclusive overnight strategy in **Controls → Master Control**—**Gentle (Spread)** (ramps smoothly across the off-peak window to finish 5 minutes before window end, including alongside active 22 kW 3-phase EV charging), **Just-In-Time (Late Start)** (holds low SoC On-Grid and starts at the latest safe moment using learned tapered charge curves), or **Full Rate (Immediate)**. A 1-hour absorption hold is reserved strictly for **100% cell-balance nights** (and **Weekly 100% Balance** is automatically skipped if solar PV already reached ≥ 99.5% within the past 6 days).
- **High-SoC Dwell Penalty (Battery Longevity):** Optional virtual hourly cost (`0.00–1.00 p/kWh/h`, default Off) above `min(90%, Max Grid Charge SoC)` that trims top-slice dwell early on flat export spreads and pushes charging just-in-time while automatically bypassing Weekly 100% Balance and Free Energy / Power Up windows.
- **Risk-Blended Solcast Estimates & Split Efficiency:** Choose **Auto (Risk-Blended)** (spread-aware P50→P10 blend), **P10**, **P50**, or **P90** Solcast bands, alongside independent **Max Battery Charge Rate** (`1–30 kW`), **Max Battery Export Rate** (`0–30 kW` in `0.1 kW` steps for exact G98/G99 limits), and split **Inverter AC↔DC** (`96%`) vs. **Battery DC** (`92%`) efficiencies.

### Grid Flexibility & VPP Automation (Octopus Octoplus & Axle Energy)
- **BottlecapDave `v19.x` Octoplus Integration:** Automatically discovers `octoplus_power_up`, `octoplus_power_down`, companion event entities, and `octoplus_points` (automatically gated so Octopus fields and UI only appear on Octopus tariffs).
- **Automatic Happy Hour vs. Power Up Cap Distinction:** Leave **Free Energy Import Cap** set once (e.g. `16.0 kWh/h`)—GridIQ automatically enforces the shared house + EV cap during **Octopus Weekend Happy Hours** (scaling `2h → 32 kWh` on adjacent bookings) while running **uncapped at full speed to 100%** during **Octopus Power Up (`TURN_UP`)** and **Axle VPP Import** sessions.
- **Auto-Join, One-Tap Opt-In & Rolling Baseline Profitability:** Supports **Auto-Join Octoplus Events** (skipping 0-point sessions), one-tap manual opt-in on the **Agenda** tab, and a rolling 48-slot metered net import/export baseline (last 10 non-event weekdays / 4 weekend days) to display true baseline-adjusted £ profit and Happy Hour token eligibility.
- **Optional Axle Energy VPP:** Built-in 10-minute API poller + Home Assistant event entity fallback with **Self-Dispatch** and **Events Only** modes, explicitly gated behind a configuration toggle for non-Axle households.

![Grid Flexibility & Octoplus Panel](docs/images/flexibility-panel.png)

### Smart Household Load Learning & Interactive 3D Load Surface
- **35-Day Weekday / Weekend Split & Holiday Detection:** Decouples residual household base load (EV, heat pump, and solar diverter already subtracted) into 35-day recency-weighted **Weekday** and **Weekend** profiles with symmetric outlier rejection (discarding both away-from-home days and single-day spikes). Automatically detects Home Assistant's **Workday** integration (`binary_sensor.*workday*`) so public holidays map onto the Weekend curve with zero extra setup.
- **Residual HDD/CDD Thermal Scaling:** Fits constrained piecewise Heating (`< 15.5 °C`) and Cooling (`> 22.0 °C`) slopes across Overnight, Daytime, and Evening bands—automatically gating to `Flat` on heat-pump homes so space heating is never double-counted.
- **Bounded Live Intraday Drift:** Adapts the remaining hours of today after ≥ 3 completed hours (clamped to `±Live Load Drift Cap`, linearly decaying back to `1.00×` over 8 hours without distorting tomorrow), unified across the 48h DP simulator, overnight planner, and Dynamic Reserve Floor.
- **Interactive 3D Load Surface & 2D Curves:** Drag-to-orbit `Hour × Outdoor Temp → Load kW` 3D mesh (**Weekday / Weekend** toggle, solid observed vs. dashed thermal-model borders, glowing live marker) and 2D 24-hour comparison chart inside **Controls → Household Load Learning**.

![GridIQ 3D Household Load Surface](docs/images/load-learning-3d.png)

### 7×6 SoC × Temperature Curves, Pack Thermal Learner & 3D Rate Surface
- **7×6 Bilinear Rate Grid:** Models charge and discharge limits across **7 SoC buckets** × **6 Temperature bands** (`<0 °C` to `≥20 °C`) with built-in LFP `<0 °C` charge cutoff, top-down monotonicity, and smooth bilinear interpolation.
- **Outdoor-Coupled Pack Thermal & Self-Heating Learner:** Passively learns enclosure coupling ($c_0, c_{	ext{out}}$), cooling time constant ($	au_{	ext{batt}}$), and Joule self-heating ($k_{	ext{heat}}$) against your weather forecast, feeding a 96-slot battery temperature horizon and conditional **2-pass self-heating DP refinement** in winter.
- **Direct BMS Limits & Interactive 3D Rate Surface:** Ingests live BMS Charge/Discharge Current Limits (e.g. Victron DVCC CCL/DCL or SolaX BMS max current × live DC voltage) even while idle, or falls back to bias-free passive DC power learning—inspectable via the drag-to-orbit **3D Rate Surface**, **2D Heatmap**, and 4-tab **Battery Learning Logbook**.

![GridIQ 3D Battery Rate Surface & Logbook](docs/images/battery-learning-3d.png)

### Heat Pump Thermal Modeling, MPC & Calibration (`custom:gridiq-thermal-card`)
- **24-Hour Thermal Envelope & EN 14511 COP Prediction:** Forecasts hourly heat pump demand, protects battery runway via **HP Battery Quarantine**, and optimizes daily Domestic Hot Water (DHW) timing.
- **Autonomous or Controllable Modes:** Works with Vaillant eBUSd/MQTT, Generic Home Assistant heat pumps (`climate` / `water_heater`), or read-only **Autonomous / Monitor-Only** mode (zero hardware writes).
- **Passive Solar Gain & Commissioning Tests:** Passively calibrates solar heat gain ($\gamma$) from live indoor temperature and supports Decay, Step, and Emitter commissioning tests with restart-safe deadlines and verified readback restores.

### Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)
- **Up to 2 Vehicles + Guest:** Auto-discovers **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, and **Generic EV** profiles with geofence veto, wake/refresh orchestration, and per-vehicle target SoC.
- **Supplier Smart-Slot, Solar Excess & 22 kW 3-Phase Coordination:** Coordinates house battery gentle charging and holds alongside active 3-phase EVs (up to `22 kW`), dynamically modulates Solar Excess charging above your house battery buffer, enforces per-phase overload protection, and immediately cuts off unauthorized charger auto-starts outside approved windows.

### Hardware Safety, Collapsible Controls & Crash-Proof Persistence
- **Zero Brand Logic in Core Engines:** All hardware differences live behind dynamic `InverterCapabilities` (`effective_capabilities(config)`), automatically disabling optional features when a hardware integration does not expose those telemetry streams.
- **Two-Step Inline Confirmation:** High-risk **System Control Mode** changes (`Auto`, `Charge`, `Export`, `Stop`) and direct **Hardware Overrides** (`Inverter Grid Mode`, `Battery Min SoC`) require an inline confirmation tap to prevent accidental power cuts on mobile or desktop.
- **Crash-Proof Control Persistence:** Every dashboard switch, slider, and dropdown persists directly in GridIQ's `.storage/gridiq_data` (`persisted_controls`)—completely immune to Home Assistant `core.restore_state` resets after a failed setup or reload.
- **Non-Destructive Baselines & Verified Restores:** Minimum SoC is never written until the pre-existing reserve is read and saved; `Stop`, reloads, and removals only restore fields GridIQ actually modified and never overwrite manual storm-prep reserves or VE.Bus Off states.
- **Automated Safety Regression Suite:** Backed by **76 `pytest` tests** (`tests/test_hardware_safety.py`) running continuously in GitHub Actions alongside Hassfest and HACS validation.

---

## Supported Hardware

| Domain | Adapters | Notes |
|---|---|---|
| **Inverters & Batteries** | **Victron GX** (HA / MQTT), **Victron Modbus TCP**, **SolaX Modbus** (SolaX, Solis, Growatt, Sofar), **Generic Home Assistant Inverter** | Supports 1-phase & 3-phase (up to `60 kW` / `65 kW` GX MQTT grid setpoint), split import/export meters, Victron Reg 2901 readback, SolaX Mode 1 RAM / Sofar Passive / Work Mode, optional Min Cell Temp & BMS CCL/DCL, and `max_writable_reserve_soc`. |
| **EV Chargers** | **Victron EVCS**, **Generic Home Assistant EV Charger**, **Advisory / Monitor-Only** | Capability-gated current modulation (auto-discovers live `charge_current_setpoint` over static `max_charging_current`), display lock, and 3-phase overload protection. |
| **EV Vehicles** | **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, **Generic EV** | Up to 2 named vehicles plus Guest detection with geofence away-veto. |
| **Heat Pumps & DHW** | **Vaillant (eBUSd / MQTT)**, **Generic Home Assistant Heat Pump** (myVAILLANT, MelCloud, Daikin, Nibe, etc.), **Autonomous / Monitor-Only** | Built-in datasheet COP curves, optional solar immersion diverter boost, and verified readback restores. |
| **Solar, Tariffs & Flexibility** | **Solcast Solar**, UK regional **Kraken API**, **Octopus Energy (BottlecapDave `v19.x`)**, **Axle Energy VPP**, Custom ToU periods | Adaptive Solcast hourly damping, `Auto (Risk-Blended)` P50→P10 forecast, optional Agile Days 2–3 forecast, Octoplus Power Up/Down & Happy Hour auto-cap, and optional HA **Workday** holiday detection. |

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
2. Follow the guided multi-step wizard (Inverter & Battery → Tariffs, Forecasts & Flexibility → Off-Peak Periods → optional Heat Pump & EV modules).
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
| **Grid Flexibility & Octoplus Events** | ![Grid Flexibility Panel](docs/images/flexibility-panel.png) |
| **Multi-Tariff Rate Comparison** | ![Rates Curve](docs/images/rates-curve.png) |
| **Adaptive Solar Damping & Auto Risk-Blend** | ![Solar Damping](docs/images/solar-damping.png) |
| **Collapsible Controls & Off-Peak Modes** | ![Controls Accordions](docs/images/controls-accordions.png) |
| **Controls, Limits & Battery Economics** | ![Controls Tab](docs/images/controls-tab.png) |
| **3D Household Load Surface** | ![3D Household Load Surface](docs/images/load-learning-3d.png) |
| **2D Weekday / Weekend Load Curves** | ![2D Household Load Curves](docs/images/load-learning-2d.png) |
| **7×6 Rate Heatmap & Pack Thermal Model** | ![Battery Learning Heatmap](docs/images/battery-learning-heatmap.png) |
| **Thermal Overview & Calibration** | ![Thermal Card](docs/images/thermal-card.png) |
| **EV Live Charging & Fleet Control** | ![EV Card Live](docs/images/ev-card-live.png) |

---

## Documentation & Support

- **[GridIQ User Guide](docs/USER_GUIDE.md)** — Complete setup, entity mapping, tuning, physics & load models, grid flexibility, services, and troubleshooting.
- **Issues & Feature Requests:** Open an issue on [GitHub Issues](https://github.com/CTRDevelopments/gridiq/issues).
