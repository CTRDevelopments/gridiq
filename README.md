# GridIQ Energy Controller

[![GitHub Release](https://img.shields.io/github/v/release/CTRDevelopments/gridiq?style=flat-square)](https://github.com/CTRDevelopments/gridiq/releases)
[![HACS Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml)
[![Hassfest Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml)

**GridIQ** is a self-contained Home Assistant custom integration that coordinates battery storage, solar PV forecasting, dynamic electricity tariffs, and heat pump thermal mass through a unified dispatcher and bundled Lovelace dashboard.

> **New to GridIQ?** Read the full **[GridIQ User Guide](docs/USER_GUIDE.md)** for first-time setup, off-peak period configuration, dashboard walkthroughs, and Day-1 model seeding.

![GridIQ Dashboard Overview](docs/images/dashboard-overview.png)

---

## Key Features

- **48-Hour 3-Track Tariff Simulator:** Runs dynamic programming across Hybrid (Off-Peak + Agile Export), Pure Agile, and Flat-Export strategies, anchored to actual midnight battery SoC and live daytime drift.
- **Self-Contained Multi-Period Off-Peak Scheduling:** Configure unlimited off-peak tariff windows with day-of-week rules and overnight wrap-around directly inside the integration setup—no external Home Assistant schedules or helpers required.
- **Gentle Off-Peak Charging & Cell-Balancing Hold:** Spreads bulk overnight charging smoothly to reach target SoC 1 hour before the off-peak window ends, holding target SoC for the final hour to allow cell balancing (and Sunday 100% BMS recalibration).
- **Battery Wear Cost Guardrail:** Factors configurable per-kWh degradation cost (`p/kWh`) into the optimizer so GridIQ never cycles the battery for marginal spreads.
- **Interactive Agenda with Plain-English "Why" Explanations:** Tap or hover any half-hour slot in the **Agenda** tab to inspect the exact pricing, wear, or runway reasoning behind every charge, hold, or export decision.
- **Real-Time Inverter & Battery Dispatch:** Controls grid export registers, 5%-stepped ESS minimum SoC, optional Off-Grid Idle islanding with 90-second pre-connect lookahead, and 1-phase / 3-phase overload protection.
- **Adaptive Solar Damping & Flat-Export Spreading:** Learns a 24-hour shading attenuation curve against Solcast forecasts automatically and optimizes export kernels to smooth midday solar peaks.
- **24-Hour Base Load Profiler & Native Billing Ledger:** Builds a rolling household demand profile (excluding EV, heat pump, and diverter spikes) and tracks live spend, export rebates, and net electricity cost.
- **Optional Heat Pump & Thermal Mass Module:** Models building HTC, cooling time constant ($\tau$), and passive solar gain ($\gamma$), with 15-minute MPC flow control, DHW scheduling, and automated overnight Decay, Step, and Emitter calibration tests.
- **Bundled Modular Lovelace Cards:** Automatically serves `custom:gridiq-card` and `custom:gridiq-thermal-card` with zero manual frontend resource configuration.

---

## Screenshots

| Live Trajectory & Energy Pace | Smart Agenda & "Why" Explanations |
| :---: | :---: |
| ![Live Dashboard](docs/images/dashboard-overview.png) | ![Agenda Schedule](docs/images/agenda-schedule.png) |

| Agile Rates & Spike Trigger | Gentle Charging & Wear Controls |
| :---: | :---: |
| ![Agile Rates](docs/images/rates-curve.png) | ![Controls Tab](docs/images/controls-tab.png) |

| Adaptive Solar Damping | Heat Pump & Thermal Envelope |
| :---: | :---: |
| ![Solar Damping](docs/images/solar-damping.png) | ![Thermal Card](docs/images/thermal-card.png) |

---

## Installation

### Option 1: One-Click Custom Repository (HACS / Home Assistant Marketplace)

1. Click the button below to add `CTRDevelopments/gridiq` as a custom repository:

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store / Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)]([https://my.home-assistant.io/redirect/hacs_repository/?owner=CTRDevelopments&repository=gridiq&category=integration](https://my.home-assistant.io/redirect/hacs_repository/?owner=CTRDevelopments&repository=gridiq&category=integration))

2. Download **GridIQ Energy Controller** and **restart Home Assistant**.
3. Click the button below (or go to **Settings → Devices & services → Add Integration → GridIQ**) to run the setup flow:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=gridiq)

### Option 2: Manual Custom Repository

1. Open **HACS** (or **Settings → Marketplace** on Home Assistant 2026.11+).
2. Open the menu (⋮) → **Custom repositories**.
3. Enter `[https://github.com/CTRDevelopments/gridiq](https://github.com/CTRDevelopments/gridiq)` with category **Integration**, then click **Add**.
4. Install **GridIQ Energy Controller**, restart Home Assistant, and add the integration under **Settings → Devices & services**.

---

## Adding the Dashboard Cards

GridIQ automatically registers its frontend bundle on startup. Add the cards to any dashboard using manual YAML:

### Main Energy & Tariff Card
```yaml
type: custom:gridiq-card
```

### Thermal & Heat Pump Card *(if Heat Pump module is enabled)*
```yaml
type: custom:gridiq-thermal-card
```

---

## Quick Start & Day-1 Model Seeding

GridIQ works out of the box with safe defaults and self-calibrates over 7–14 days. If you already know your household base load, roof shading, or thermal constants, you can seed them immediately via **Developer Tools → Actions** (`gridiq.seed_models`):

```yaml
action: gridiq.seed_models
data:
  thermal_tau_hours: 85
  solar_gain_coeff: 478.4
  design_htc: 350
  recalculate_now: true
```

See the **[User Guide — Model Seeding & Calibration](docs/USER_GUIDE.md#2-how-gridiq-learns-and-how-to-seed-day-1-values)** for full 24-hour `solar_damping_factors` and `hourly_load_profile` examples, off-peak period setup, calibration tests, and dashboard explanations.

---

## Documentation & Support

- **[User Guide](docs/USER_GUIDE.md)** — Setup checklist, off-peak periods, gentle charging & wear cost, adaptive model seeding, and live dashboard reference.
- **[Issue Tracker](https://github.com/CTRDevelopments/gridiq/issues)** — Bug reports and feature requests.
