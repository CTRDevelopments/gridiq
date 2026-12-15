# GridIQ Energy Controller for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![Tests](https://img.shields.io/badge/pytest-38%20passing-2ECC71.svg)](tests/test_hardware_safety.py)

**GridIQ** is a hardware-agnostic Home Assistant energy management integration and Lovelace dashboard suite. It combines a **48-hour Dynamic Programming (DP) battery optimizer**, **multi-supplier UK tariff comparison**, **physics-based battery & thermal modeling**, **smart EV charging coordination**, and **heat pump Model Predictive Control (MPC)**—built around strict hardware safety invariants and non-destructive baseline restoration.

![GridIQ Live Overview](docs/images/energy-card-live.png)

---

## Key Features

### 48-Hour Multi-Tariff DP Optimizer & Real-Time Dispatcher
- **Continuous 96-slot Dynamic Programming:** Solves across Today and Tomorrow (48 hours) with live SoC snapping, real-time billing reconciliation, half-hourly tariff comparison across multiple UK suppliers (via live regional Kraken rates and optional account rate sensors), and Free Energy / Supplier Smart Slot support.
- **Asymmetric Charge & Export Limits:** Independent **Max Battery Charge Rate** (`1–30 kW`) and **Max Battery Export Rate** (`0–30 kW` in `0.1 kW` steps for exact G98/G99 DNO export caps; set to `0.0 kW` to disable voluntary battery export).
- **Split AC↔DC vs. Battery DC Efficiency:** Models **Inverter AC↔DC Efficiency** (default `96%` per leg) separately from **Battery DC Round-Trip Efficiency** (default `92%`) so DC-coupled solar PV charging avoids double AC conversion penalties while AC grid arbitrage accounts for realistic two-way inverter losses.
- **Gentle Off-Peak Charging & Weekly Cell Balance:** Spreads overnight bulk charging cleanly across your off-peak window with a 1-hour balancing hold and automatic Sunday 100% balance (automatically skipped if solar PV naturally reached ≥99.5% within the past 6 days).

### 7×6 SoC × Temperature Curves, Pack Thermal Learner & 3D Rate Surface
- **7×6 Bilinear Rate Grid:** Models charge and discharge limits across **7 SoC buckets** (`0–20%`, `20–50%`, `50–75%`, `75–85%`, `85–90%`, `90–95%`, `95–100%`) × **6 Temperature bands** (`<0 °C`, `0–5 °C`, `5–10 °C`, `10–15 °C`, `15–20 °C`, `≥20 °C`) with built-in LFP `<0 °C` charge cutoff, top-down monotonicity preservation, and smooth bilinear interpolation.
- **Outdoor-Coupled Pack Thermal & Self-Heating Learner:** Passively learns enclosure coupling ($c_0, c_{\text{out}}$), cooling time constant ($\tau_{\text{batt}}$), and Joule self-heating ($k_{\text{heat}}$) against your weather forecast, feeding a 96-slot battery temperature horizon and conditional **2-pass self-heating DP refinement** in winter.
- **Direct BMS Limits & Passive Learning:** Automatically ingests live BMS Charge/Discharge Current Limits (e.g. Victron DVCC CCL/DCL or SolaX BMS max current × live DC voltage) even while idle, or falls back cleanly to bias-free passive DC power learning when BMS limits are unavailable.
- **Interactive 3D Surface & 4-Tab Battery Learning Logbook:** Inspect your learned usable capacity, decomposed AC/DC/inverter efficiency, pack thermal model, and drag-to-orbit **3D Rate Surface / 2D Heatmap** directly inside the Energy card.

![GridIQ 3D Battery Rate Surface & Logbook](docs/images/energy-card-battery-learning-3d.png)

### Heat Pump Thermal Modeling, MPC & Calibration (`custom:gridiq-thermal-card`)
- **24-Hour Thermal Envelope & EN 14511 COP Prediction:** Forecasts hourly heat pump demand, protects battery runway via **HP Battery Quarantine**, and optimizes daily Domestic Hot Water (DHW) timing.
- **Autonomous or Controllable Modes:** Works with Vaillant eBUSd/MQTT, Generic Home Assistant heat pumps (`climate` / `water_heater`), or read-only **Autonomous / Monitor-Only** mode (zero hardware writes).
- **Passive Solar Gain & Commissioning Tests:** Passively calibrates solar heat gain ($\gamma$) from live indoor temperature and supports Decay, Step, and Emitter commissioning tests with restart-safe deadlines and verified readback restores.

### Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)
- **Up to 2 Vehicles + Guest:** Auto-discovers **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, and **Generic EV** profiles with geofence veto, wake/refresh orchestration, and per-vehicle target SoC.
- **Supplier Smart-Slot & Solar Excess Coordination:** Coordinates house battery holds during Octopus IOG / E.ON Next Drive Smart slots, dynamically modulates Solar Excess charging above your house battery buffer, and enforces per-phase overload protection.

### Hardware Safety & Manufacturer-Agnostic Architecture
- **Zero Brand Logic in Core Engines:** All hardware differences live behind dynamic `InverterCapabilities` (`effective_capabilities(config)`), automatically disabling optional features (such as pack thermal learning or BMS limit ingestion) when a hardware integration does not expose those telemetry streams.
- **Non-Destructive Baselines & Verified Restores:** Minimum SoC is never written until the pre-existing reserve is read and saved; `Stop`, reloads, and removals only restore fields GridIQ actually modified and never overwrite manual storm-prep reserves or VE.Bus Off states. Heat pump restores verify readback and automatically retry every 60 seconds until confirmed.
- **Cold-Start Recovery:** Automatically triggers a one-shot forecast and dispatch sync the moment `battery_soc` or thermal sensors come online after a Home Assistant restart.
- **Automated Safety Regression Suite:** Backed by **38 `pytest` tests** (`tests/test_hardware_safety.py`) running continuously in GitHub Actions alongside Hassfest and HACS validation.

---

## Supported Hardware

| Domain | Adapters | Notes |
|---|---|---|
| **Inverters & Batteries** | **Victron GX** (HA / MQTT), **Victron Modbus TCP**, **SolaX Modbus** (SolaX, Solis, Growatt, Sofar), **Generic Home Assistant Inverter** | Supports 1-phase & 3-phase, split import/export meters, Victron Reg 2901 readback, SolaX Mode 1 RAM / Sofar Passive / Work Mode, optional Min Cell Temp & BMS CCL/DCL, and `max_writable_reserve_soc`. |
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
| **48h Agenda & SoC Trajectory** | ![Agenda & Trajectory](docs/images/energy-card-agenda.png) |
| **Multi-Tariff Rate Comparison** | ![Rates Comparison](docs/images/energy-card-rates.png) |
| **Controls, Limits & Split Efficiency** | ![Controls & Limits](docs/images/energy-card-controls.png) |
| **Thermal Overview & Prediction Fidelity** | ![Thermal Overview](docs/images/thermal-card-overview.png) |
| **EV Charging Controller** | ![EV Card](docs/images/ev-card-overview.png) |

---

## Required Images Checklist (`docs/images/`)

Capture and commit the following screenshots into `docs/images/` before tagging the release so all links in `README.md` and `docs/USER_GUIDE.md` render cleanly:

| Filename | Card / Screen to Capture | What Should Be Visible | Recommended Width |
|---|---|---|---|
| `docs/images/energy-card-live.png` | `custom:gridiq-card` → **Live** tab | Hero SoC bar, live power flow tiles, daily spend/rebate/net cost, and active dispatcher status pill. | `1000–1200 px` |
| `docs/images/energy-card-agenda.png` | `custom:gridiq-card` → **Agenda** tab | 24h or 48h SoC & export trajectory chart (showing auto-scaled kW axis), Daily Energy Pace, and slot agenda table. | `1000–1200 px` |
| `docs/images/energy-card-rates.png` | `custom:gridiq-card` → **Rates** tab | Multi-tariff comparison summary tiles (Today / 48h net cost) and half-hourly import/export rate bars. | `1000–1200 px` |
| `docs/images/energy-card-controls.png` | `custom:gridiq-card` → **Controls** tab | **Hardware & Limits** (Max Charge Rate & Max Export Rate sliders) and **Battery Economics** (Inverter AC↔DC Eff. & Battery DC Efficiency sliders). | `1000–1200 px` |
| `docs/images/energy-card-battery-learning-3d.png` | `custom:gridiq-card` → **Controls** → **Battery Learning Logbook & 3D Rate Curves** (open) | **Rate Surface** tab in **3D Surface** mode showing the rotatable 7×6 mesh, glowing live `(SoC, Temp, kW)` marker, and BMS Limit caption. | `1000–1200 px` |
| `docs/images/energy-card-battery-learning-heatmap.png` | `custom:gridiq-card` → **Controls** → **Battery Learning Logbook** → **2D Heatmap** or **Thermal Model** tab | Exact 7×6 kW heatmap cells (with learned sample counts) or the Thermal Model enclosure/self-heating metrics & logbook entries. | `1000–1200 px` |
| `docs/images/thermal-card-overview.png` | `custom:gridiq-thermal-card` → **Overview** & **Calibration** tabs | Live indoor/outdoor temps, today HP forecast, DHW tile, and Prediction Fidelity sensor badges (`Standard` / `High` / `Full`). | `900–1100 px` |
| `docs/images/ev-card-overview.png` | `custom:gridiq-ev-card` | Connected vehicle detection, charging mode selector, Solar Excess / Smart Slot status, and per-phase load guard. | `900–1100 px` |
| `docs/images/config-flow-inverter.png` | **Settings → GridIQ → Configure → Inverter, Battery & Grid** | Optional **Battery / Min Cell Temperature**, **Battery DC Voltage**, and **BMS Charge/Discharge Limit** selectors populated via Auto-Discover. | `700–900 px` |

---

## Documentation & Support

- **[GridIQ User Guide](docs/USER_GUIDE.md)** — Complete setup, entity mapping, tuning, physics model explanations, services, and troubleshooting.
- **Issues & Feature Requests:** Open an issue on [GitHub Issues](https://github.com/CTRDevelopments/gridiq/issues).
