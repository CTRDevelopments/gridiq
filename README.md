# GridIQ Energy Controller

![Tests](https://img.shields.io/badge/pytest-85%20passing-brightgreen)
![Version](https://img.shields.io/badge/version-v0.8.0--beta.16-blue)
![Branch](https://img.shields.io/badge/branch-dev%20(pre--release)-orange)

**GridIQ Energy Controller** is a manufacturer-agnostic Home Assistant energy management system combining Dynamic Programming (DP) battery optimisation, real heat-pump thermal modelling, smart EV charging, Octopus/Axle grid flexibility, and full-year ROI forecasting—all running locally inside Home Assistant with zero external cloud dependencies for live control.

---

## Key Features in `v0.8.0`

### 1. Dynamic Programming (DP) Battery Optimizer & Longevity Controls
* **48-Hour Rolling Optimization (`96 × 30-min` slots):** Plans overnight charging, daytime solar self-consumption, and peak export arbitrage across **Today + Tomorrow**.
* **Off-Peak Charge Modes:** Choose between **`Gentle (Spread)`** (finishes smoothly 5 minutes before window end), **`Just-In-Time (Late Start)`**, or **`Full Rate (Immediate)`**.
* **Battery Longevity:** Enforces a **100%-only 1-hour balancing hold**, configurable **High-SoC Dwell Penalty** (`p/kWh/h`), **Battery Wear Cost** (`p/kWh`), and seasonal **7×6 SoC × Temperature** BMS cold-taper rate learning.

### 2. Solar Damping & 3D Sky Obstruction Map (`beta.15`)
* **Unified 3-Tab `Solar Damping & Sky Map` Card:** Opens directly onto the drag-to-orbit **`3D Sky Map`** (`Sun Azimuth 60° E → 300° W × Elevation 0° → 65° → Transmittance 0–100%`) powered by Home Assistant's built-in `sun.sun` coordinates and backed by a persistent 84-cell `solar_sky_grid`.
* **Shading Profile (2D):** Default **`Daylight`** zoom (`+ 24h` toggle), severity-coloured `%` bars, ghosted shading-loss caps, translucent Solcast kW curve overlay, and a dashed **`Now`** marker.
* **Recent Changes (2D):** Diverging percentage-point delta bars anchored flush to `0%` with clean rounded `%` ticks.

### 3. Smart Household Load Learning & 3D Load Surface (`beta.14`)
* **35-Day Weekday / Weekend Split:** Applies a 14-day exponential recency half-life with symmetric outlier rejection, separating away-from-home days and one-off spikes automatically.
* **Automatic Public Holiday Detection:** Reads Home Assistant's built-in **Workday** integration (`binary_sensor.*workday*`) so bank holidays automatically follow the **Weekend** curve.
* **Residual HDD/CDD Thermal Scaling & Live Drift:** Fits constrained piecewise slopes (`< 15.5 °C` heating / `> 22.0 °C` cooling) strictly on residual household load (EV, heat pump, and diverter already subtracted), plus bounded intraday drift decaying smoothly over 8 hours.

### 4. Grid Flexibility & VPP (`beta.11`)
* **Automatic Octopus Octoplus Handling:** Auto-discovers BottlecapDave `v19.x` `octoplus_power_up` / `octoplus_power_down` entities, rolling 48-slot baseline tracking, and enforces the shared **`16.0 kWh/h`** cap on **Weekend Happy Hours** while keeping **Power Up** and **Axle VPP** sessions uncapped.

### 5. Stateless 48h What-If Sandbox & Risk-vs-Reward KPI Auto-Optimizer (`beta.15`)
* **Mode 1 — `What-If Sandbox` (`SANDBOX — READ-ONLY`):** Runs completely in memory with zero writes to live controls, storage, or hardware. Test presets (`Double Battery`, `No Export`, `Cold Snap`, `Cloudy Day`, `65p Spike Replay`, `EV +40 kWh`), full-catalog tariff swaps, and hardware/DNO overrides alongside a **No-Battery Counterfactual** and dual-overlay **48h Trajectory** chart.
* **Mode 2 — `Auto-Optimize KPI`:** 2-stage coordinate descent search exploring **Max Grid Charge SoC (`80%–100%`)**, **End-of-Day Min SoC (`10%–30%`)**, **Solar Estimate**, **Off-Peak Mode**, **Peak Top-Up**, and **Profit Margin**—with **open-loop P10 cloud stress replay** and a **`Strategy Risk-Profit Appetite`** slider (`0% Protective` → `100% Profit-First`). Battery chemistry and hardware parameters (`high_soc_dwell_penalty`, `battery_wear_cost`, efficiencies, DNO limits) stay strictly frozen.
* **Explicit Two-Step Confirmation:** Every promoted setting is itemised as **`Setting: Old → New`**.

### 6. 12-Month Annual What-If & ROI Simulator (`beta.16`)
* **Cached 12-Month Weather & Kraken Agile Rates:** Pulls trailing 12-month hourly weather from **Open-Meteo** (`archive-api.open-meteo.com`, cached 30 days) and matching regional **Octopus Agile** half-hourly rates (`api.oegb-kraken.energy`, cached 30 days) with offline fallbacks.
* **4 Counterfactuals (Fast `48` Sample Days or Full `365` Days):** Compares **No PV / No Battery**, **PV Only**, **PV + Battery (Dumb Timer)**, and **PV + Battery + GridIQ**—including calibrated **Heat Pump + DHW**, **Weekday/Weekend + HDD/CDD load**, **EV smart charging**, **3D Sky Map attenuation**, and **seasonal battery cold-taper**.
* **Multi-Year Payback, Value Streams & 3D Annual Terrain:** Includes a 15-year degradation-adjusted cashflow projection, **Reality Band** (forecast-surprise haircut), **Value-Stream Breakdown**, drag-to-orbit **`3D Terrain` (`Month × Hour`)**, and pinned **Saved Run Comparison** (up to 5 runs).
* **Optional 1-Click Sweeps:** **`4-Season Playbook`** (Winter/Spring/Summer/Autumn open-loop anchor optimization) and **`Tariff Tournament & Sizing`** (regional UK tariff ranking + `0.5×–2.0×` battery sizing + G98/G99 export sweep).

### 7. Safety & Crash-Proof Persistence
* All dashboard numbers, switches, and selects are backed into `.storage/gridiq_data` (`persisted_controls`) to survive startup crashes, with **two-step inline confirmation** on Live mode and Hardware overrides.

---

## Dashboard Gallery

| View | Preview |
|---|---|
| **Live Overview** | `docs/images/dashboard-overview.png` |
| **Solar — 3D Sky Obstruction Map** | `docs/images/solar-3d-sky-map.png` |
| **Solar — Shading Profile & Recent Changes** | `docs/images/solar-damping.png` |
| **Controls — Accordions** | `docs/images/controls-accordions.png` |
| **Controls — Household Load Learning (3D)** | `docs/images/load-learning-3d.png` |
| **Controls — Household Load Learning (2D)** | `docs/images/load-learning-2d.png` |
| **Rates — What-If Sandbox & Auto-Optimize KPI** | `docs/images/whatif-unified-results.png` |
| **Rates — 12-Month ROI & 3D Annual Terrain** | `docs/images/annual-roi-3d-terrain.png` |
| **Rates — 4-Season Playbook & Tariff Tournament** | `docs/images/annual-playbook-tournament.png` |
| **Grid Flexibility & Octoplus** | `docs/images/flexibility-panel.png` |
