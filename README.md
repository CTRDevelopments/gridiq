# GridIQ Energy Controller

[![GitHub Release](https://img.shields.io/github/v/release/CTRDevelopments/gridiq?style=flat-square)](https://github.com/CTRDevelopments/gridiq/releases)
[![HACS Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml)
[![Hassfest Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml)

**GridIQ** is a self-contained Home Assistant custom integration that coordinates battery storage, solar PV forecasting, dynamic electricity tariffs, and heat pump thermal mass through a unified dispatcher and bundled Lovelace dashboard.

> **New to GridIQ?** Read the full **[GridIQ User Guide](docs/USER_GUIDE.md)** for first-time setup, dashboard walkthroughs, and Day-1 model seeding.

<!-- Replace the path below with a screenshot committed to docs/images/ -->
![GridIQ Dashboard Overview](docs/images/dashboard-overview.png)

---

## Key Features

* **48-Hour 3-Track Tariff Simulator:** Runs dynamic programming across Agile, Intelligent Go, and flat-export strategies, anchored to actual midnight battery SoC and live daytime drift.
* **Real-Time Inverter & Battery Dispatch:** Controls grid export registers, ESS minimum SoC, optional Off-Grid Idle switching with 60-second pre-connect lookahead, and 1-phase / 3-phase overload protection.
* **Adaptive Solar Damping:** Learns a 24-hour shading attenuation curve against Solcast forecasts automatically, with optional Solcast API polling and write-back.
* **Flat-Export Solar Spreading:** Optimizes export kernels to smooth midday solar peaks and maximize export revenue.
* **24-Hour Base Load Profiler:** Builds a rolling household demand profile while quarantining EV charger, heat pump, and solar diverter spikes.
* **Native Daily Billing Ledger:** Tracks live import/export tariff rates, daily spend, export rebates, and net electricity cost from smart meters or live grid power.
* **Optional Heat Pump & Thermal Mass Module:** Models building HTC, cooling time constant ($\tau$), and passive solar gain ($\gamma$), with 15-minute MPC flow control, DHW scheduling, and automated overnight Decay, Step, and Emitter calibration tests.
* **Bundled Lovelace Cards:** Automatically serves `custom:gridiq-card` and `custom:gridiq-thermal-card` with zero manual frontend resource configuration.

---

## Installation

### Option 1: One-Click Custom Repository (HACS / Home Assistant Marketplace)

1. Click the button below to add `CTRDevelopments/gridiq` as a custom repository:

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store / Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=CTRDevelopments&repository=gridiq&category=integration)

2. Download **GridIQ Energy Controller** and **restart Home Assistant**.
3. Click the button below (or go to **Settings → Devices & services → Add Integration → GridIQ**) to run the setup flow:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=gridiq)

### Option 2: Manual Custom Repository

1. Open **HACS** (or **Settings → Marketplace** on Home Assistant 2026.11+).
2. Open the menu (⋮) → **Custom repositories**.
3. Enter `https://github.com/CTRDevelopments/gridiq` with category **Integration**, then click **Add**.
4. Install **GridIQ Energy Controller**, restart Home Assistant, and add the integration under **Settings → Devices & services**.

---

## Adding the Dashboard Cards

GridIQ automatically registers its frontend bundle on startup. Add the cards to any dashboard using manual YAML:

### Main Energy & Tariff Card
```yaml
type: custom:gridiq-card

![GridIQ Card Example](./docs/GridIQ.png)
