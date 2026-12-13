# GridIQ Energy Controller

[![GitHub Release](https://img.shields.io/github/v/release/CTRDevelopments/gridiq?style=flat-square)](https://github.com/CTRDevelopments/gridiq/releases)
[![HACS Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/validate.yaml)
[![Hassfest Validation](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/CTRDevelopments/gridiq/actions/workflows/hassfest.yaml)

**GridIQ** is a self-contained Home Assistant custom integration that coordinates battery storage, solar PV forecasting, multi-supplier dynamic electricity tariffs, EV charging, and heat pump thermal mass through a unified dispatcher and three bundled Lovelace dashboard cards — with **zero manual Home Assistant helpers required**.

> **New to GridIQ?** Read the full **[GridIQ User Guide](docs/USER_GUIDE.md)** for first-time setup, hardware adapter discovery, multi-supplier tariff setup, EV fleet configuration, adapter conflict monitoring, and Day-1 model seeding.

![GridIQ Dashboard Overview](docs/images/dashboard-overview.png)

---

## Key Features

- **Modular Hardware Adapters & Zero-Touch Discovery:** Native adapters for **Victron GX** (`victron_gx` / `victron_mqtt`), **Victron Modbus TCP**, and **Generic Home Assistant Inverters** (supporting split grid sensors, polarity inversion, and custom work-mode entities), plus an **Advisory / Read-Only** mode.
- **Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`):** Manages **Victron EVCS** (with capability-gated Reg 5050 Display Lock) and **Generic Home Assistant EV Chargers** across up to two vehicles (Tesla, Porsche Connect, or Generic EV) plus Guest override. Includes continuous vehicle detection, geofence Away veto, plug-in wake/refresh triggers, battery-buffered Solar Excess, configurable Boost Now current, 3-phase overload headroom throttling, AC-In / AC-Out wiring awareness, and supplier-agnostic smart-slot coordination.
- **Multi-Supplier 48-Hour Tariff Optimizer:** Runs unified 48-hour Dynamic Programming across your active tariff and comparison portfolio (Octopus Intelligent Go, Agile Octopus, Cosy Octopus, Outgoing Fixed/Agile, EDF GoElectric, E.ON Next Drive Smart, and Custom Tariffs) using your UK postcode / DNO region, live Kraken unit rates, optional `agileforecast.co.uk` unconfirmed slot stitching, and active Home Assistant account sensor priority.
- **Automatic Tariff Windows & Custom Off-Peak Manager:** Built-in UK catalog tariffs resolve their off-peak periods automatically from live Kraken or account rates with zero scheduling setup. Selecting **Custom Tariff** unlocks a built-in multi-period **Off-Peak Tariff Periods** manager (with day-of-week rules and overnight wrap-around) plus optional external schedule sensor support.
- **Adapter Conflict & Write-Verification Monitor:** Continuously verifies that GridIQ commands land on your inverter, EV charger, and heat pump. Immediately detects external changes (attributing `HA User`, `HA Automation`, or `External App / Device Hardware`), dropped writes (`Not Received`), device reverts, and repeated `Tug-of-War` fights — surfacing scoped sticky banners with one-tap **Re-apply GridIQ Now**, a 24-hour log drawer, and automatic mirroring into Home Assistant's **Activity / Logbook**.
- **Automatic Three-Phase & Daily Grid Energy Sensors:** On three-phase supplies, GridIQ natively sums `L1 + L2 + L3` into **Total Home Demand Power** and **Total Grid Power** sensors and integrates **Daily Grid Import** and **Daily Grid Export** energy (compatible with Home Assistant's Energy Dashboard).
- **Gentle Off-Peak Charging, Max Grid Cap & Weekly Cell Balancing:** Spreads bulk overnight charging smoothly to reach target SoC 1 hour before off-peak ends (`HOLD` absorption window), enforces a configurable **Max Grid Charge SoC** (automatically unlocking 100% for Solar PV and ≤0p plunge slots), and schedules optional Sunday 100% BMS balancing (auto-skipped if solar already reached ≥99.5% within 6 days).
- **Passive Battery Capacity & RTE Learner:** Continuously learns real-world usable battery capacity (kWh) and Round-Trip Efficiency (%) during normal cycling, with an optional toggle to feed learned values into the 48-hour optimizer.
- **Battery Wear Cost Guardrail:** Factors configurable per-kWh degradation cost (`p/kWh`) into discharge decisions so GridIQ never cycles the battery for marginal spreads.
- **Interactive 48-Hour Agenda, Daily Energy Pace & "Why" Explanations:** Compare real-name tariff cards side-by-side across **Today / Tomorrow / 48h**, inspect the compact 3-column **Daily Energy Pace** strip (`Load | Solar | Heat Pump`), and tap any slot for plain-English pricing, wear, or runway reasoning.
- **7-Day Solcast Outlook & Adaptive Solar Damping:** Displays a 7-day generation outlook (including Today generated vs. remaining and P10–P90 bands) alongside a self-learning 24-hour shading attenuation curve.
- **Real-Time Inverter & Battery Dispatch:** Controls System Control Mode (**Auto**, **Charge**, **Export**, **Stop**), ESS grid setpoints, 5%-stepped ESS minimum SoC, optional Off-Grid Idle islanding with 90-second pre-connect lookahead, shared Free Energy / Power Up session caps, and 1-phase / 3-phase overload protection.
- **Optional Heat Pump & Thermal Mass Module (`custom:gridiq-thermal-card`):** Supports **Vaillant (eBUSd / MQTT)**, **Generic Home Assistant Heat Pumps**, and **Autonomous / Monitor-Only** forecasting & battery quarantine. Includes 48-point EN 14511 COP/EER matrices (Vaillant aroTHERM plus, Mitsubishi Ecodan, Daikin Altherma 3, Samsung EHS Mono HT, Grant Aerona³, and Generic/Custom), a 6-sensor **Prediction Fidelity** meter, **Live Measured COP**, flexible **DHW Schedule Modes**, building HTC / $\tau$ / passive solar gain ($\gamma$) calibration, and 15-minute MPC control.
- **Bundled Modular Lovelace Cards:** Automatically serves `custom:gridiq-card`, `custom:gridiq-ev-card`, and `custom:gridiq-thermal-card` with zero manual frontend resource configuration.

---

## How GridIQ Plans: 48-Hour Dynamic Programming

Most home battery controllers rely on **rule-based triggers** (charge below X p, export above Y p) or **greedy heuristics** (rank individual slots in isolation and fill them one by one). Those approaches work on simple flat tariffs, but break down on dynamic half-hourly pricing, variable solar forecasts, and multi-day weather swings—often exporting too early before a bigger spike, over-charging overnight ahead of a sunny morning, or cycling the battery for marginal spreads that do not cover conversion losses and cell wear.

GridIQ instead solves battery scheduling as a **global 48-hour Dynamic Programming (DP) optimization problem**:

- **Backwards Optimal Path Search (96 Half-Hour Slots):** Across every 30-minute slot for Today and Tomorrow, GridIQ evaluates every feasible battery state-of-charge (SoC) transition—Charge, Hold, Self-Use, and Export—and works backwards from the 48-hour horizon to select the **mathematically lowest net-cost trajectory**.
- **True Cross-Day Foresight:** Rather than treating midnight as a hard reset, the solver prices energy carried from Day 1 into Day 2. If tomorrow looks cloudy or expensive, GridIQ automatically holds extra charge tonight; if tomorrow has strong solar or cheap plunge rates, it sells surplus energy at tonight's peak instead.
- **Physics & Economics Built Into Every Decision:** Every candidate transition natively incorporates live round-trip efficiency (RTE), configurable **Battery Wear Cost (`p/kWh`)**, inverter power limits, dynamic runway floors, and heat pump / household demand—preventing pointless micro-cycling automatically.
- **Zero Fragile Thresholds to Babysit:** You never have to hand-tune price cutoffs when tariffs or seasons change, and you can compare multiple UK tariff pairings side-by-side under the exact same DP math.
- **Full Transparency:** Every scheduled slot in the **Agenda** tab exposes a plain-English **"Why"** explanation showing the exact break-even math, wear threshold, or runway protection behind the optimizer's choice.

<p align="center">
  <img src="docs/images/dp-cross-day-foresight.png" alt="GridIQ 48-Hour Dynamic Programming Cross-Day Carryover Across Tariffs" width="480" />
  <br />
  <em>Live 48-hour DP comparison across six UK tariffs: GridIQ automatically holds +9.7 kWh (EDF GoElectric), +14.7 kWh (Cosy Octopus), and +35.3 kWh (Agile Octopus) into tomorrow where Day-2 rates justify carryover, while exporting into the 16:00 peak on Intelligent Octopus Go (-£0.43 net today).</em>
</p>
## Supported Hardware Backends

### Inverters & Battery Storage

| Backend | Control Method | Setup Experience |
| :--- | :--- | :--- |
| **Victron GX Integration (Recommended)** | Native HA `number` & `select` entities (`victron_gx` / `victron_mqtt`) | **Zero-touch auto-detect** — binds telemetry, 3-phase families, and ESS controls |
| **Victron GX / Cerbo (Modbus TCP)** | Direct holding register writes (`2700` Grid Setpoint, `2901` Min SoC, `33` VE.Bus Switch) | Select telemetry sensors + Modbus hub & slave IDs (`100` / `227`) |
| **Generic Home Assistant Inverter** | Native HA `switch`, `number`, and `select` entities (e.g., SolarEdge, GivEnergy, FoxESS, Sunsynk, Huawei, Solis) | Supports split import/export grid sensors, polarity inversion, and custom mode entities |
| **Advisory / Read-Only** | None (Read-Only) | Runs the 48-hour optimizer, billing ledger, and dashboard without inverter writes |

> **Victron ESS Requirement:** Set your GX ESS Mode to **Optimized (without BatteryLife)**. If *Optimized (with BatteryLife)* is active, Venus OS ignores external writes to ESS Minimum SoC and follows its internal Active SoC Limit instead.

### EV Chargers & Heat Pumps

| Domain | Supported Adapters | Highlights |
| :--- | :--- | :--- |
| **EV Chargers** | **Victron EVCS (GX)**, **Generic HA EV Charger**, **Advisory** | Current modulation, 3-phase overload guard, supplier smart-slot coordination, capability-gated Display Lock (Reg 5050), Tesla / Porsche Connect / Generic EV profiles |
| **Heat Pumps** | **Vaillant (eBUSd / MQTT)**, **Generic HA Heat Pump**, **Autonomous / Monitor-Only** | 48-point EN 14511 COP curves, Battery HP Quarantine, Live Measured COP, 6-sensor Prediction Fidelity meter, MPC flow/room control, DHW scheduling |

---

## Screenshots

| Live Cockpit & Demand Breakdown | Multi-Supplier 48h Agenda & Energy Pace |
| :---: | :---: |
| ![Live Dashboard](docs/images/dashboard-overview.png) | ![Agenda Schedule](docs/images/agenda-schedule.png) |

| Multi-Tariff Rates & Forecast Curve | Controls, Learned Battery & 24h Health Log |
| :---: | :---: |
| ![Tariff Rates](docs/images/rates-curve.png) | ![Controls Tab](docs/images/controls-tab.png) |

| EV Charging Live & Smart-Slot Timeline | EV Fleet Profiles & 3-Phase Headroom |
| :---: | :---: |
| ![EV Live Card](docs/images/ev-card-live.png) | ![EV Fleet Card](docs/images/ev-card-fleet.png) |

| 7-Day Solcast Outlook & Solar Damping | Heat Pump Overview, COP & Thermal Envelope |
| :---: | :---: |
| ![Solar Damping](docs/images/solar-damping.png) | ![Thermal Card](docs/images/thermal-card.png) |

| Adapter Conflict & Write-Verification Banner | Unified Configuration Hub |
| :---: | :---: |
| ![Adapter Conflict Monitor](docs/images/adapter-conflict-banner.png) | ![Configuration Hub](docs/images/config-hub-menu.png) |

---

## Installation

### Option 1: One-Click Custom Repository (Home Assistant Marketplace / HACS)

1. Click the button below to add `CTRDevelopments/gridiq` as a custom repository:

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store / Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=CTRDevelopments&repository=gridiq&category=integration)

2. Download **GridIQ Energy Controller** and **restart Home Assistant**.
3. Click the button below (or go to **Settings → Devices & services → Add Integration → GridIQ**) to run the setup flow:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=gridiq)

### Option 2: Manual Custom Repository

1. Open **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**.
2. Open the menu (⋮) → **Custom repositories**.
3. Enter `https://github.com/CTRDevelopments/gridiq` with category **Integration**, then click **Add**.
4. Install **GridIQ Energy Controller**, restart Home Assistant, and add the integration under **Settings → Devices & services**.

> **Reconfiguring Later:** Open **Settings → Devices & services → GridIQ → Configure** to access the configuration hub (*Inverter, Battery & Grid*, *Tariffs, Forecasts & Load Exclusions*, *Heat Pump & Thermal Modeling*, and *EV Charging & Vehicles*, plus *Off-Peak Tariff Periods* when **Custom Tariff** is selected).

---

## Adding the Dashboard Cards

GridIQ automatically registers its frontend bundle on startup. Add any combination of the three cards to your dashboard using manual YAML:

### Main Energy & Tariff Card
```yaml
type: custom:gridiq-card
```

### EV Charging Controller Card *(if EV module is enabled)*
```yaml
type: custom:gridiq-ev-card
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

See the **[User Guide — Model Seeding & Calibration](docs/USER_GUIDE.md#2-how-gridiq-learns-and-how-to-seed-day-1-values)** for full 24-hour `solar_damping_factors` and `hourly_load_profile` examples, EV fleet setup, adapter conflict monitoring, and dashboard walkthroughs.

---

## Documentation & Support

- **[User Guide](docs/USER_GUIDE.md)** — Setup checklist, hardware adapter discovery, multi-supplier tariffs, EV charging & smart slots, adapter conflict monitoring, Day-1 model seeding, and troubleshooting.
- **[Issue Tracker](https://github.com/CTRDevelopments/gridiq/issues)** — Bug reports and feature requests.
