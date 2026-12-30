# Moving from Predbat to GridIQ

> **Last updated for:** GridIQ `v0.8.0-beta.87`  
> **Living guide:** This document is maintained alongside every GridIQ release so Predbat users always have an accurate, up-to-date feature and migration reference.

Predbat is a great open-source optimizer and pioneered home battery arbitrage in Home Assistant. If you are curious about trying **GridIQ**—whether to drop the AppDaemon container, move away from `apps.yaml` tuning, or coordinate your battery together with a **heat pump, EV wallbox, main-fuse PhaseAssist, smart loads, and grid outage protection**—you can test GridIQ **side-by-side in read-only Shadow Mode** without stopping Predbat or changing a single inverter setting.

---

## 1. Zero-Risk Parallel Trial (Keep Predbat Running)

GridIQ is safe to install and run while Predbat remains in full control of your inverter:

1. **Install GridIQ via HACS** and restart Home Assistant.
2. **Run the Setup Wizard** (**Settings → Devices & services → Add integration → GridIQ**):
   - Auto-discovery reuses the exact same Home Assistant inverter, Solcast/solar forecast, and Octopus/EDF/E.ON/dynamic tariff entities you already have installed for Predbat—nothing needs to be re-paired or duplicated.
3. **Leave Shadow Mode ON (Read-Only Default):**
   - While Shadow Mode is enabled, GridIQ reads live telemetry, runs its 48-hour Stochastic Dynamic Programming (DP) optimizer every 5 minutes, learns your home's load and battery physics, and logs paper-traded **Shadow Savings**—**without sending any write commands to your inverter, heat pump, or EV charger**.
4. **Compare Side-by-Side for 3–7 Days:**
   - Open **GridIQ Energy → Agenda** to inspect the 48-hour SoC trajectory, **P10–P90 Confidence Band**, and **Verified Savings & Daily Score Ledger**.
   - Open **GridIQ Energy → Learning** to watch your **Battery Health**, **Household Load Learning**, and **3D Sky Obstruction Map** populate passively.
   - Check **GridIQ Energy → Settings → System Actions & Adapter Health** to confirm all entities read cleanly with zero errors.

---

## 2. Predbat → GridIQ Concept & Setting Map

GridIQ replaces most manual `apps.yaml` tuning knobs with closed-loop physics and passive auto-learning, while keeping plain-English controls where user preference matters.

| Predbat Concept / `apps.yaml` Setting | GridIQ Equivalent | Key Difference |
| :--- | :--- | :--- |
| **AppDaemon + `apps.yaml`** | Native HA Integration (**Config Flow** + **Options Hub**) | Runs natively inside Home Assistant—no AppDaemon add-on or YAML restarts required. |
| **`set_read_only`** | **Shadow Mode (Read-Only)** | Built-in read-only trial mode with automatic 7-day learning countdown and paper-traded Shadow Savings. |
| **`pv_metric10_weight` + `pv_metric90_weight`** | **Solar Forecast Estimate → `Auto (Risk-Blended)` / `Auto (Risk-Cautious)`** | Runs a **closed-loop 3-branch Stochastic Bellman DP** (`75/20/5` Balanced or `55/40/5` Cautious) that knows GridIQ will adapt mid-day if clouds arrive, and applies `P90` upside to daytime solar only (preventing night-time over-export traps). Renders a live **P10–P90 SoC Confidence Fan**. |
| **`load_scaling10` / `load_scaling90`** | **Auto-Derived P10 Load Buffer** (`+5%` to `+25%`) | Automatically learned from your home's empirical 85th-percentile daily load variance (defaults to `+10%` until 7 completed days exist)—no manual scaling knob needed. |
| **`charge_scaling10` / `battery_scaling`** | **6×7 Battery Temp × SoC Rate Matrix + Usable Capacity & RTE Learner** | Passively learns real BMS charge/discharge taper curves across temperature and SoC, plus usable kWh and closed-loop round-trip efficiency. |
| **`metric_battery_cycle` / `metric_battery_value_scaling`** | **Battery Wear Cost (p/kWh)** + **Full-Charge Dwell Penalty (>90% SoC)** | Explicit wear cost plus optional LFP/NMC high-SoC dwell penalty that pushes charging just-in-time automatically. |
| **`best_soc_keep` / `reserve`** | **End-of-Day Min SoC** + **Dynamic Reserve Floor** | Automatically computes a live runway floor throughout the day so you never over-export ahead of an expensive peak window. |
| **`charge_low_power` / gentle charging** | **Off-Peak Charge Mode (`Gentle` / `Just-In-Time` / `Full Rate`)** | Spreads overnight charging gently or starts just-in-time while protecting Weekly 100% LFP Cell Balance windows. |
| **`calculate_export_on_import` / `inverter_limit`** | **Max Charge Rate**, **Max Export Rate**, & **DC-Coupled Solar Clipping** | Models DNO G98/G99 export caps, DC-coupled clipping headroom, and negative-export PV curtailment directly inside the DP. |
| **Manual hourly PV scaling / shading** | **3D Sky Obstruction Map** (Altitude × Azimuth) + **24h Local Damping** | Learns chimney/tree shading by true solar position across seasons, with optional write-back to Solcast. |
| **`car_charging_energy` / `car_charging_planned`** | **Joint 48h EV Planner** (EV Card → Fleet & Controls) | Curated local EV database, 2-parameter efficiency learner (`K_pack` + `P_awake`), 5×5 Temp × SoC surface, Daily/one-shot Ready-By targets, and `Strict` vs. `Must Reach Target` price caps. |
| **`binary_sensor.predbat_car_charging_slot`** | **`binary_sensor.<entry>_ev_planned_charge_slot_active`** | Drop-in binary sensor for external EV wallbox automations (plus native wallbox control for Victron EVCS, Anker SOLIX V1, Tesla Wall Connector, Sync Energy, Ohme, Zappi, Wallbox, Easee, and OCPP). |
| **Octopus Saving Sessions / Free Electricity** | **Grid Flexibility & VPP** (Octopus Octoplus, EDF Power Perks, Axle VPP) | Automatic rolling baseline tracking, token-safe manual opt-in banners for Power Up / Happy Hour, and automated Power Down export scheduling. |
| **Manual pause / boost overrides** | **Timed Plan Overrides** (`Storm Prep`, `Guests`, `Holiday`, `Hold`, `Timed Boost`) | Auto-expiring presets that automatically restore your normal schedule—impossible to leave stuck on. |
| **External app fighting inverter settings** | **Adapter Health Monitor & 90-Day Log** (`24h | 90d` toggle) | Detects external writes/tug-of-war in real time, identifies the source, and offers one-click Re-apply. |
| *(Not built-in)* | **Heat Pump & Thermal Optimization** | Coupled weather-curve, DHW scheduling, 3D Space COP learning, and home thermal mass (`HTC` / `Tau`) modeling. |
| *(Not built-in)* | **PhaseAssist Main Fuse Protection & Smart Loads** | 4-tier soft load shaving across battery, Smart Loads, and EV amps to stay under your main fuse / capacity tariff ceiling. |
| *(Not built-in)* | **Sub-Second Grid Outage Protection & 90-Day Backup Ledger** | Auto-discovers your gateway/inverter grid status or grid-side voltage sensor, holds clean `SELF_USE`, pauses EV charging during blackouts, flashes a Live alert banner, and logs every outage for 90 days. |
| *(Not built-in)* | **Per-String Solar (MPPT) Comparison** | Auto-discovers up to 8 MPPT strings (Victron MPPT RS, Sigenergy, SolaX, FoxESS, GoodWe, etc.) with `Total (kW)`, `Per Panel (W/p)`, and `% Rated` views. |

---

## 3. Migrating Custom Automations & Dashboards

If you built custom Home Assistant automations or dashboard panels around Predbat entities:

* **EV Smart Charging Trigger:** Swap `binary_sensor.predbat_car_charging_slot` for GridIQ's `binary_sensor.<your_gridiq>_ev_planned_charge_slot_active` (or let GridIQ control your wallbox natively).
* **Zero Custom Cards Required:** GridIQ bundles its own native Home Assistant Lovelace cards (`GridIQ Energy`, `GridIQ Thermal`, `GridIQ EV`, `GridIQ Kiosk`, and `GridIQ Compact`) plus native Dashboard Strategies—you can remove ApexCharts / custom-button-card YAML boilerplate if you want, or keep using GridIQ's sensor attributes in your own custom panels.
* **Custom Panels / Assist / MCP:** GridIQ exposes structured live status, 48h plan, risk-optimization metrics (`min_soc_p10_pct`, `p10_load_buffer_pct`), per-string PV metrics, and 90-day grid outage history cleanly via both sensor attributes and Home Assistant Assist / MCP tools.

---

## 4. Honest Differences & Current Roadmap

We want you to know exactly where Predbat and GridIQ make different engineering trade-offs:

* **Time-Step Resolution:** Predbat simulates at 5-minute steps with a C++ heuristic search kernel; GridIQ solves an exact backwards-induction Dynamic Programming (DP) policy at **30-minute** (UK) or **15-minute** (EU) tariff settlement resolution, paired with a real-time dispatcher and sub-second listeners for grid outages, phase overloads, and rate arrivals.
* **Dual Simultaneous EV Wallboxes:** Predbat supports two independent wallboxes natively; GridIQ currently supports **unlimited vehicle profiles sharing one wallbox** (with automatic plug-in vehicle identification), and **dual simultaneous wallboxes** is on the active roadmap.
* **Inverter Brand Coverage:** GridIQ auto-discovers and controls **16 inverter backends** (Victron GX / Modbus, Sigenergy SigenStor, SolaX, Solis, Growatt, Sofar, GoodWe, GivEnergy, FoxESS, Sunsynk, Deye, Luxpower/EG4, SolarEdge, Anker SOLIX, and Generic HA). Check the [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md) before cutting over to verify any inverter-specific app settings (for example, Remote EMS toggles or Modbus write permissions).

---

## 5. Safe 5-Step Cutover Checklist

When you are happy with GridIQ's Shadow Mode plans and ready to hand over live control:

1. **Put Predbat in Read-Only Mode (or Stop AppDaemon):**
   - Set Predbat's `switch.predbat_set_read_only` to `ON` (or pause/stop the AppDaemon add-on). Never run two active inverter optimizers at the same time—GridIQ's **Adapter Health** monitor will immediately flag a tug-of-war if Predbat is still writing registers.
2. **Run GridIQ's 2-Minute Hardware Commissioning Check:**
   - Open **GridIQ Energy → Settings → Hardware Commissioning & Scorecard** and run the guided verification steps to confirm your inverter responds cleanly to `Self-Use`, `Charge`, `Hold`, and `Export` commands (or choose **Charge-Only Mode** if you never want forced battery export).
3. **Check Per-Brand Prerequisites:**
   - Confirm any manufacturer cloud schedules (such as Sigenergy/GivEnergy/FoxESS app timers or Victron Scheduled Charging) are disabled so GridIQ has clean control.
4. **Disable Shadow Mode (Go Live):**
   - Click **Go Live** on the Shadow Mode banner (or toggle **Shadow Mode** off in **Settings**).
5. **Verify Your First Overnight Cycle:**
   - Confirm your battery charges to the planned overnight target and inspect **Agenda → Verified Savings & Daily Score Ledger** the next morning to check your hindsight score against the theoretical perfect-foresight oracle.
