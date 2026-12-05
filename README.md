# GridIQ Energy Controller for Home Assistant

**GridIQ** is a whole-home energy orchestration integration and custom Lovelace card suite for Home Assistant. It optimizes battery charging, dynamic export arbitrage, off-grid islanding, solar forecast damping, and optional heat pump thermal modeling.

## Features

* **Multi-Track Tariff Strategy Simulator:** Evaluates Intelligent Go + Flat Export, Pure Agile JIT, and Hybrid (Off-Peak Import + Agile Export) across a rolling 48-hour horizon.
* **Real-Time ESS Dispatcher:** Controls Victron ESS Grid Setpoint (`Reg 2700`) and Minimum SoC (`Reg 2901`) over Modbus TCP with dynamic runway reserve protection.
* **Single-Phase & Three-Phase Support:** Monitors total load on single-phase homes or individual `L1 / L2 / L3` phase currents on three-phase properties with automatic `7.0 kW` overload protection and optional Off-Grid Islanding (`VE.Bus Reg 33`).
* **Self-Learning Load & Solar Profiling:** Automatically logs hourly household consumption and calibrates hourly Solcast PV damping factors inside Home Assistant's persistent storage—no external CSV files or manual helpers required.
* **Optional Heat Pump & Thermal Envelope Modeling:** Uses any Home Assistant `weather.*` forecast (such as Open-Meteo) and indoor/outdoor temperature sensors to predict 24-hour heat pump demand, reserve battery runway (`HP Battery Quarantine`), and optimize Domestic Hot Water (DHW) heating.
* **Bundled Custom Cards:** Automatically registers **`custom:gridiq-card`** (Live | Agenda | Controls) and its standalone sister card **`custom:gridiq-thermal-card`** (Overview | Tuning & Calibration).

## Installation via HACS

1. Open **HACS → Integrations → ⋮ → Custom repositories**.
2. Add `https://github.com/CTRDevelopments/gridiq` with category **Integration**.
3. Click **Download** on **GridIQ Energy Controller** and restart Home Assistant.
4. Go to **Settings → Devices & Services → + Add Integration**, search for **GridIQ**, and map your sensors through the setup wizard.

## Dashboard Cards

Add either card to any Lovelace dashboard via **+ Add Card**:

```yaml
type: custom:gridiq-card
title: GridIQ

<img width="382" height="875" alt="image" src="https://github.com/user-attachments/assets/67a51b1e-9a22-4e1a-9c33-56f1f88974da" />

```

For households with a heat pump, add the standalone thermal sister card:

```yaml
type: custom:gridiq-thermal-card
title: GridIQ Thermal
```
