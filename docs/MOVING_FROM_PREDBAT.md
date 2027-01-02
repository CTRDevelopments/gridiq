# Moving from Predbat to GridIQ

> **Last updated for:** GridIQ `v0.9.0-beta.7`  
> **Living guide:** This document is maintained alongside every GridIQ release so Predbat users always have an accurate, honest, and up-to-date comparison and migration walkthrough.

Predbat is a pioneering, widely used home battery optimizer for Home Assistant, and it continues to evolve quickly (with its standalone Home Assistant Add-on, redesigned web UI, LoadML forecasting, and direct cloud inverter APIs). If you are curious about trying **GridIQ**—whether to move to a zero-YAML native Home Assistant integration, let the optimizer learn your home's physics automatically, or coordinate your battery together with a **heat pump, EV wallbox, main-fuse PhaseAssist, smart loads, and grid outage protection**—you can test GridIQ **side-by-side in read-only Shadow Mode** without stopping Predbat or changing a single inverter setting.

---

## 1. Where GridIQ Goes Further (In Plain English)

Both tools aim to cut your electricity bill, but they are built on very different design philosophies. Here is where we believe GridIQ offers a meaningfully better day-to-day experience:

* **Zero YAML & Native Home Assistant Setup:** Predbat runs as a separate Home Assistant Add-on (or external container) configured by editing `apps.yaml` templates via a file editor. GridIQ runs natively inside Home Assistant as a standard integration configured through a visual **Setup Wizard & Options Menu**—no extra add-on container, no `apps.yaml` syntax edits, and no `template: True` lockout.
* **Complete Native Dashboard Suite Out of the Box:** GridIQ bundles its own native Lovelace cards (**3D Isometric Home**, **Kiosk Wallboard**, **Thermal**, **EV**, and **Compact** status cards) plus native Home Assistant Dashboard Strategies with zero third-party card dependencies. Everything lives directly on your Home Assistant dashboard rather than splitting between a separate web UI and community custom cards.
* **Closed-Loop Stochastic Risk Planning (`P50 / P10 / P90`):** Rather than scoring a fixed charge/export schedule against three static futures (which can occasionally export too early because the solver assumes it wouldn't stop if clouds arrive), GridIQ solves a **closed-loop Stochastic Bellman Dynamic Programming policy**. It evaluates Expected (`P50`), Cloudy/Heavy-Load (`P10`), and Sunny (`P90`) branches at every step knowing it will adapt mid-day if weather changes—and applies `P90` upside strictly to daytime solar so it never over-exports overnight. You also see a live **P10–P90 SoC Confidence Fan** directly on the 48-hour chart.
* **Self-Learning Physics Instead of Manual Scaling Knobs:** Instead of hand-tuning load scaling, charge scaling, or shading weights, GridIQ passively learns:
  * Your home's **empirical day-to-day load swing** (auto-derived P10 load buffer between `+5%` and `+25%`, weekday/weekend + heating/cooling degree-day slopes, and live intraday drift).
  * Your battery's real **6×7 Temperature × SoC** charge/discharge taper matrix, usable kWh capacity, and closed-loop round-trip efficiency.
  * A **3D Sky Obstruction Map** (solar altitude × azimuth) for seasonal chimney/tree shading.
  * Your EV's **2-parameter efficiency model** (`K_pack` + `P_awake`) and **5×5 Outdoor Temp × Vehicle SoC** charging surface.
* **True Whole-Home Hardware Control & Protection:** Beyond battery arbitrage and load forecasting, GridIQ actively coordinates your whole electrical panel in one place:
  * **Direct Heat Pump Control & Thermal Modeling:** Weather-curve tuning, DHW scheduling, solar diverter coordination, home thermal mass (`HTC` / `Tau`), and a real-world **3D Space COP Map**.
  * **4-Tier Main Fuse PhaseAssist:** Universal soft peak-shaving across battery charge rate, sheddable Smart Loads, EV wallbox amps, and battery discharge assist to protect your main cut-out fuse or EU capacity tariff ceiling.
  * **Sub-Second Grid Outage Protection & 90-Day Backup Ledger:** Auto-discovers your gateway/inverter grid status or grid-side voltage sensor, immediately holds clean `SELF_USE`, pauses EV charging during a blackout, flashes a Live alert banner, and logs exact duration, backed-up kWh, and SoC drop for 90 days.
  * **Per-String Solar (MPPT) Comparison & String Doctor Fault Warnings:** Auto-discovers up to 8 MPPT strings (Victron MPPT RS, Sigenergy, SolaX, FoxESS, GoodWe, etc.) to contrast East/South/West performance in `Total (kW)`, `Per Panel (W/p)`, or `% Rated`, learns each string's own sky-position profile (with a per-string 3D Sky Map switcher inside the String Doctor accordion) and sibling ratios, and sends independent per-string fault & recovery alerts—even on partly cloudy days.
  * **Off-Grid Solar + Generator Mode:** Purpose-built generator scheduling, quiet-hours guardrails, bulk SoC cutoff, and maintenance tracking for off-grid homes, narrowboats, and campervans.
![GridIQ Energy Learning Tab — Battery, Load & 3D Sky Map](images/energy-learning-tab.png)

![Per-String Solar (MPPT) Comparison](images/solar-pv-strings.png)

![EV 3D Efficiency Learning Surface](images/ev-learning-3d.png)

![Grid Outages 90-Day Backup Record & Adapter Health Log](images/grid-outage-log.png)

* **Built-In Hardware Safety Guardrails:** Starts in read-only **Shadow Mode**, includes a guided **2-Minute Hardware Commissioning Scorecard** to verify every inverter command before going live, watches continuously for external apps fighting your inverter (**Adapter Health & 90-Day Log**), requires two-step confirmation on risky overrides, and auto-expires **Timed Plan Overrides** (`Storm Prep`, `Guests`, `Holiday`, `Hold`, `Timed Boost`) so nothing gets left stuck on.

---

## 2. Zero-Risk Parallel Trial (Keep Predbat Running)

GridIQ is safe to install and run while Predbat stays in full control of your inverter:

1. **Install GridIQ** via HACS (Home Assistant 2026.10 or older) or the built-in Home Assistant Marketplace (2026.11+) and restart Home Assistant.
2. **Run the Setup Wizard** (**Settings → Devices & services → Add integration → GridIQ**):
   - Auto-discovery reuses the exact same Home Assistant inverter, Solcast/solar forecast, and Octopus/EDF/E.ON/dynamic tariff entities you already have installed—nothing needs to be re-paired or duplicated.
3. **Leave Shadow Mode ON (Read-Only Default):**
   - While Shadow Mode is enabled, GridIQ reads live telemetry, runs its 48-hour Stochastic DP optimizer every 5 minutes, learns your home's load and battery physics, and logs paper-traded **Shadow Savings**—**without sending any write commands to your inverter, heat pump, or EV charger**.
4. **Compare Side-by-Side for 3–7 Days:**
   - Open **GridIQ Energy → Agenda** to inspect the 48-hour SoC trajectory, **P10–P90 Confidence Band**, **Import & Export Rates Curve**, and **Verified Savings & Daily Score Ledger**.
   - Open **GridIQ Energy → Learning** to watch your **Battery Health**, **Household Load Learning**, and **3D Sky Obstruction Map** populate passively.
   - Check **GridIQ Energy → Settings → System Actions & Adapter Health** to confirm all entities read cleanly with zero errors.

---

## 3. Predbat → GridIQ Concept & Setting Map

| Predbat Concept / `apps.yaml` Setting | GridIQ Equivalent | Key Difference |
| :--- | :--- | :--- |
| **Predbat Add-on + `apps.yaml`** | Native HA Integration (**Config Flow** + **Options Hub**) | Runs natively inside Home Assistant—no separate add-on container or `apps.yaml` editing. |
| **`set_read_only`** | **Shadow Mode (Read-Only)** | Built-in read-only trial mode with automatic 7-day learning countdown and paper-traded Shadow Savings. |
| **`pv_metric10_weight` + `pv_metric90_weight`** | **Solar Forecast Estimate → `Auto (Risk-Blended)` / `Auto (Risk-Cautious)`** | Closed-loop 3-branch Stochastic Bellman DP (`75/20/5` Balanced or `55/40/5` Cautious) with solar-only `P90` upside and a live **P10–P90 SoC Confidence Fan**. |
| **`load_scaling10` / `load_scaling90`** | **Auto-Derived P10 Load Buffer** (`+5%` to `+25%`) | Automatically learned from your home's empirical 85th-percentile daily load variance (defaults to `+10%` until 7 completed days exist)—zero manual tuning. |
| **Historical load / LoadML** | **Household Load Learning** (Weekday/Weekend + HDD/CDD + Live Intraday Drift) | Separates heat pump, EV, and diverter loads automatically to avoid double-counting, with an interactive 3D/2D surface under **Learning**. |
| **`charge_scaling10` / `battery_scaling`** | **6×7 Battery Temp × SoC Rate Matrix + Usable Capacity & RTE Learner** | Passively learns real BMS charge/discharge taper across temperature and SoC, plus usable kWh and closed-loop efficiency. |
| **`metric_battery_cycle` / `metric_battery_value_scaling`** | **Battery Wear Cost (p/kWh)** + **Full-Charge Dwell Penalty (>90% SoC)** | Explicit wear cost plus optional LFP/NMC high-SoC dwell penalty that shifts charging just-in-time automatically. |
| **`best_soc_keep` / `reserve`** | **End-of-Day Min SoC** + **Dynamic Reserve Floor** | Dynamically protects evening peak runway throughout the day so the pack is never over-exported too early. |
| **`charge_low_power` / gentle charging** | **Off-Peak Charge Mode (`Gentle` / `Just-In-Time` / `Full Rate`)** | Spreads overnight charging gently or starts just-in-time while preserving Weekly 100% LFP Cell Balance windows. |
| **`calculate_export_on_import` / `inverter_limit`** | **Max Charge Rate**, **Max Export Rate**, & **DC-Coupled Solar Clipping** | Models DNO G98/G99 export caps, DC-coupled clipping headroom, and negative-export PV curtailment directly inside the DP. |
| **Manual hourly PV shading / scaling** | **3D Sky Obstruction Map** (Altitude × Azimuth) + **24h Local Damping** | Learns seasonal obstructions by real sun position, with optional write-back to Solcast. |
| **`car_charging_energy` / `car_charging_planned`** | **Joint 48h EV Planner** (EV Card → Fleet / Learning / Settings) | Curated local EV database, 2-parameter efficiency learner (`K_pack` + `P_awake`), 5×5 Temp × SoC surface, Daily or single-date Ready-By targets, and `Strict` vs. `Must Reach Target` price caps. |
| **`binary_sensor.predbat_car_charging_slot`** | **`binary_sensor.<entry>_ev_planned_charge_slot_active`** | Drop-in binary sensor for external EV wallbox automations (plus native wallbox control for Victron EVCS, Anker SOLIX V1, Tesla Wall Connector, Sync Energy, Ohme, Zappi, Wallbox, Easee, and OCPP). |
| **Electric heating load forecast (`Predheat`)** | **Coupled Heat Pump & Thermal Card** | Goes beyond forecasting load to actively optimize weather curves, DHW timing, solar diverters, and 3D Space COP learning. |
| **Flexible appliance window scheduling** | **PhaseAssist Smart Loads** (Sheddable & Surplus Dump) | Sheds overload switches before throttling EV charging and opportunistically dumps free/negative/clipped surplus below stored-energy replacement cost. |
| **Octopus Saving Sessions / Free Electricity** | **Grid Flexibility & VPP** (Octopus Octoplus, EDF Power Perks, Axle VPP) | Rolling baseline tracking, token-safe manual opt-in banners for Power Up / Happy Hour, and automated Power Down export scheduling. |
| **Manual pause / boost overrides** | **Timed Plan Overrides** (`Storm Prep`, `Guests`, `Holiday`, `Hold`, `Timed Boost`) | Auto-expiring presets that restore your normal schedule automatically. |
| **External app fighting inverter settings** | **Adapter Health Monitor & 90-Day Log** (`24h | 90d` toggle) | Detects external writes/tug-of-war in real time, identifies the source, and offers one-click Re-apply. |
| *(Not built-in)* | **Sub-Second Grid Outage Protection & 90-Day Backup Ledger** | Auto-discovers gateway/inverter grid status or grid-side voltage, holds clean `SELF_USE`, pauses EV charging during blackouts, flashes a Live banner, and keeps a 90-day record. |
| *(Not built-in)* | **Per-String Solar (MPPT) Comparison & String Doctor** | Contrasts up to 8 MPPT strings by `Total (kW)`, `Per Panel (W/p)`, or `% Rated`, learns per-string sky profiles & sibling ratios, and flags single-string drops even on cloudy days. |

---

## 4. Migrating Custom Automations & Dashboards

If you built custom Home Assistant automations or dashboard panels around Predbat entities:

* **EV Smart Charging Trigger:** Swap `binary_sensor.predbat_car_charging_slot` for GridIQ's `binary_sensor.<your_gridiq>_ev_planned_charge_slot_active` (or let GridIQ control your wallbox natively).
* **Zero Custom Cards Required:** GridIQ bundles its own native Home Assistant Lovelace cards (`GridIQ Energy`, `GridIQ Thermal`, `GridIQ EV`, `GridIQ Kiosk`, and `GridIQ Compact`) plus native Dashboard Strategies—you can remove ApexCharts / custom-button-card YAML boilerplate if you want, or keep reading GridIQ's sensor attributes in your own custom panels.
* **Custom Panels / Assist / MCP:** GridIQ exposes live status, 48h plan, stochastic risk metrics (`min_soc_p10_pct`, `p10_load_buffer_pct`), per-string PV metrics, and 90-day grid outage history cleanly via both sensor attributes and Home Assistant Assist / MCP tools.

---

## 5. Full Honest Capability Comparison (GridIQ vs. Predbat vs. EMHASS vs. evcc)

Every home energy tool makes real engineering trade-offs. Here is an honest side-by-side matrix of what **GridIQ** does today — including areas where **Predbat**, **EMHASS**, or **evcc** currently have capabilities GridIQ has not yet built:

| Capability | GridIQ (`v0.9.0`) | Predbat (`v10`) | EMHASS (`v0.21`) | evcc (`0.30x+`) |
| :--- | :--- | :--- | :--- | :--- |
| **100% Zero-YAML Native HA Integration & UI** | ✅ Full UI Config/Options Flow + auto-built cards | ❌ Uses `apps.yaml` + separate AppDaemon/add-on | ❌ Separate add-on + user-built HA automations | ❌ Separate standalone daemon |
| **Full Optimizer Free (No Sponsor Paywall)** | ✅ 100% free & open-source | ✅ Free core *(optional paid Cloud)* | ✅ 100% free & open-source | ❌ Sponsor token required for optimizer & some gear |
| **Live Per-Phase Main Fuse Protection (`PhaseAssist`)** | ✅ Live 1P/3P battery + load + EV throttling (1–5 s) | ❌ Plan-only whole-site cap *(no live per-phase)* | ❌ Plan-only power bounds | ⚠️ Circuit current cap *(EV focused)* |
| **Mixed-Brand `1 + 1` Dual Battery (Zero Circulation)** | ✅ Native UI, shared bus sign-lock & idle sleep | ⚠️ Manual multi-inverter YAML | ❌ Single composite battery only | ❌ Known multi-battery conflict edge cases |
| **Whole-Home & Plug-In Local Battery Coverage** | ✅ 25 local adapters *(incl. Victron, Sigenergy, Huawei, Fronius, Enphase, Powerwall, Anker, Marstek, Zendure, Hoymiles, Sessy, EcoFlow)* | ✅ Very broad *(incl. direct cloud APIs)* | ⚠️ User maps HA automations manually | ✅ Very broad Modbus/LAN template catalog |
| **Direct Cloud-Only Inverter APIs (No Local HA Integration)** | ❌ Local-first via HA integrations only | ✅ Direct cloud *(GivEnergy/SolaX/Sigenergy/AlphaESS)* | ❌ Via HA entities only | ⚠️ Local-first with some cloud templates |
| **48h Exact DP Battery & Tariff Optimization** | ✅ Backwards-induction DP (30m UK / 15m EU) | ✅ 5-min heuristic search kernel | ✅ LP / MILP (CVXPY / HiGHS) | ⚠️ Experimental cloud / self-hosted optimizer |
| **Shadow Mode (Read-Only Paper Trading) & Verified Ledger** | ✅ Zero-write learning + daily hindsight scorecard | ✅ Read-only mode + plan history | ⚠️ Manual dry-run only | ❌ No paper-trading ledger |
| **Off-Grid Solar + Generator Scheduling** | ✅ Built-in + Home / Boat / Campervan 3D scenes | ❌ Grid-tied focus | ❌ Grid-tied focus | ❌ Grid-tied focus |
| **Dual Simultaneous EV Wallboxes & Fleet Profiles** | ✅ 2 wallboxes, `Separate Supply`, `1P → 3P` cascade, unlimited EVs | ✅ Multi-car / multi-charger planning | ⚠️ Modeled as deferrable loads | ✅ Native multi-loadpoint leader |
| **EV Charger & Vehicle Brand Breadth** | ⚠️ 13 charger adapters *(incl. Easee, Zaptec, Wallbox, go-e)*, 6 vehicle brands *(expanding)* | ⚠️ Medium *(Octopus/Ohme/Zappi/Wallbox/etc.)* | ⚠️ Via user HA automations | ✅ Huge native catalog *(100+ chargers & EVs)* |
| **Coupled 48h Thermal Heat Pump Physics & Learning** | ✅ 20 EN 14511 profiles, learned Tau/HTC + coupled DP | ⚠️ Load forecast + PredHeat | ⚠️ Basic thermal battery model | ⚠️ SG Ready / EEBus / staged heating rods |
| **Direct Local Heat Pump Write Control (Non-Vaillant)** | ⚠️ Deep local writes for **Vaillant eBUSd** + Generic HA *(Samsung/Panasonic/SG Ready planned)* | ⚠️ Via HA entities / PredHeat | ⚠️ Via user HA automations | ✅ SG Ready + EEBus + staged relays |
| **Forward-Scheduled Flexible Appliances (Dishwasher / Dryer)** | ❌ *Planned* *(Smart Loads is currently reactive shed & dump only)* | ✅ Flexible load time-window scheduling | ✅ Full deferrable load MILP scheduling | ⚠️ Smart switch sockets |
| **Built-In Natural-Language Plan Explainer (HA Assist)** | ✅ Zero-LLM chips + local/cloud HA Conversation Agent | ✅ Native Chat page + MCP server | ❌ Not built-in | ❌ Not built-in |
| **PV Clipping Loss Plot & Battery CO₂ / Autarky Provenance** | ❌ *Planned* *(solar damping + clipping dump exist; chart/CO₂ provenance pending)* | ✅ Plots PV forecast after clipping | ⚠️ Self-discharge & CO₂ cost optional | ✅ True solar share / Autarky + CO₂ intensity |
| **Hardware-Level Expiring Hold Timers (HA-Crash Failsafe)** | ⚠️ Safe Stop/Unload restore + 3-way readback *(expiring timers on supported inverters planned)* | ✅ 15-min auto-expiring holds on Sigenergy Cloud | ❌ Not applicable | ⚠️ Device-dependent |

### Key Trade-Offs at a Glance

* **Time-Step Resolution:** Predbat simulates at 5-minute steps with a C++ heuristic search kernel; GridIQ solves an exact backwards-induction Dynamic Programming (DP) policy at **30-minute** (UK) or **15-minute** (EU) tariff settlement resolution (lightweight enough to run smoothly on a Raspberry Pi), paired with a real-time dispatcher and sub-second listeners for grid outages, phase overloads, and rate arrivals.
* **Local-First Hardware Coverage:** GridIQ covers **25 inverter & battery adapters** through local Home Assistant integrations (Modbus/GX/LAN/MQTT) — including Victron GX/Modbus, Sigenergy, Huawei SUN2000/LUNA2000, Fronius GEN24, Enphase IQ Battery, Tesla Powerwall, SolaX, Solis, Growatt, Sofar, GoodWe, GivEnergy, FoxESS, Sunsynk, Deye, LuxPower/EG4, SolarEdge, Anker SOLIX, Marstek Venus, Zendure SolarFlow, Hoymiles MS-A2, Sessy, EcoFlow, and Generic HA. Check the [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md) for per-brand setup details.
* **Dual Simultaneous EV Wallboxes (Built-In as of `v0.8.0-beta.89`):** Like Predbat, GridIQ supports **two simultaneous EV wallboxes** (including multi-device Victron EVCS auto-discovery, split `Separate Supply (Independent Meter & Fuse) / Grid Direct / AC-In / AC-Out` wiring, per-phase PhaseAssist load-splitting, `1P → 3P` solar cascading, and a 3D Twin-Bay visual scene) alongside unlimited vehicle profiles.
* **Roadmap Priorities:** Forward-scheduled deferrable appliances (dishwasher/washer/dryer time windows inside the 48h plan), expanded EV charger/vehicle adapters (Easee, Zaptec, Wallbox, go-e, VW/Kia/Hyundai/MG/Volvo), non-Vaillant local heat pump writers (Samsung EHS, Panasonic HeishaMon, SG Ready), and PV clipping / solar-provenance charts.

---

## 6. Safe 5-Step Cutover Checklist

When you are happy with GridIQ's Shadow Mode plans and ready to hand over live control:

1. **Put Predbat in Read-Only Mode (or Stop the Predbat Add-on):**
   - Turn on Predbat's `switch.predbat_set_read_only` (or stop the Predbat Add-on). Never run two active inverter optimizers at the same time—GridIQ's **Adapter Health** monitor will immediately flag a tug-of-war if Predbat is still writing registers.
2. **Run GridIQ's 2-Minute Hardware Commissioning Check:**
   - Open **GridIQ Energy → Settings → Hardware Commissioning & Scorecard** and run the guided verification steps to confirm your inverter responds cleanly to `Self-Use`, `Charge`, `Hold`, and `Export` commands (or select **Charge-Only Mode** if you never want forced battery export).
3. **Check Per-Brand Prerequisites:**
   - Confirm any manufacturer cloud schedules (such as Sigenergy/GivEnergy/FoxESS app timers or Victron Scheduled Charging) are disabled so GridIQ has clean control.
4. **Disable Shadow Mode (Go Live):**
   - Click **Go Live** on the Shadow Mode banner (or toggle **Shadow Mode** off in **Settings**).
5. **Verify Your First Overnight Cycle:**
   - Confirm your battery charges to the planned overnight target and inspect **Agenda → Verified Savings & Daily Score Ledger** the next morning to check your hindsight score against the theoretical perfect-foresight oracle.
