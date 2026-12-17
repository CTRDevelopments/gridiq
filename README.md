# GridIQ Energy Controller

![Tests](https://img.shields.io/badge/pytest-85%20passing-brightgreen)
![Version](https://img.shields.io/badge/version-v0.8.0--beta.16-blue)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.1%2B-41BDF5)
![HACS](https://img.shields.io/badge/HACS-Custom-orange)

**GridIQ Energy Controller** is a manufacturer-agnostic Home Assistant energy management system combining **Dynamic Programming (DP) battery optimisation**, **calibrated heat-pump thermal modelling**, **smart EV charging**, **Octopus/Axle grid flexibility**, **3D data visualisations**, and a **12-Month Annual What-If & ROI Simulator**—all running locally inside Home Assistant with zero cloud dependencies for live control.

![GridIQ Live Overview](docs/images/dashboard-overview.png)

---

## Core Capabilities

### 1. Dynamic Programming (DP) Battery Optimizer & Longevity Care
* **48-Hour Rolling Horizon (`96 × 30-min` slots):** Simultaneously plans overnight off-peak charging, daytime solar self-consumption, and peak export arbitrage across **Today + Tomorrow**.
* **Cross-Day Foresight:** Accounts for tomorrow's tariff rates, Solcast solar forecast, outdoor temperatures, and Weekday/Weekend household demand so Friday night plans for Saturday and Sunday night plans for Monday.
* **Off-Peak Charge Modes:**
  * **`Gentle (Spread)`** — smoothly distributes charging across the off-peak window, finishing 5 minutes before the window closes.
  * **`Just-In-Time (Late Start)`** — delays charging to minimise hours spent dwelling at high SoC.
  * **`Full Rate (Immediate)`** — charges at full allowable rate immediately when off-peak starts.
* **Battery Longevity & Balancing:** Enforces a **100%-only 1-hour balancing hold**, configurable **High-SoC Dwell Penalty** (`p/kWh/h`), **Battery Wear Cost** (`p/kWh`), and **7×6 SoC × Temperature** BMS cold-taper rate learning.

![Cross-Day DP Foresight](docs/images/dp-cross-day-foresight.png)

### 2. Solar Damping & 3D Sky Obstruction Map
* **Unified 3-Tab `Solar Damping & Sky Map` Card:**
  * **`3D Sky Map` (Default View):** Drag-to-orbit **`Sun Azimuth (60° E → 300° W)` × `Sun Elevation (0° → 65°)` → `Transmittance (0–100%)`** mesh powered by Home Assistant's built-in `sun.sun` coordinates and backed by a persistent 84-cell `solar_sky_grid`. Plots **today's golden solar arc**, a glowing **live sun pin**, solid white borders on measured cells, and dashed borders on projected bands.
  * **`Shading Profile` (2D):** Defaults to an automatic **`Daylight`** zoom (`+ 24h` toggle) with severity-coloured `%` bars, ghosted shading-loss caps to `100%`, translucent **Solcast kW curve** overlay, and a dashed **`Now`** marker.
  * **`Recent Changes` (2D):** Diverging percentage-point delta bars anchored flush to an explicit `0%` baseline with clean rounded `%` ticks.
* **`Auto (Risk-Blended)` Solcast Selection:** Dynamically blends Solcast `P10`, `P50`, and `P90` bands based on forecast spread.

| 3D Sky Obstruction Map | Shading Profile (2D) |
|---|---|
| ![Solar 3D Sky Map](docs/images/solar-damping.png) | ![Solar Shading Profile](docs/images/solar-shading-profile.png) |

### 3. Smart Household Load Learning & 3D Load Surface
* **35-Day Weekday / Weekend Split:** Maintains rolling residual household load history with a 14-day exponential recency half-life and symmetric outlier rejection (automatically discarding away-from-home days and freak one-off spikes).
* **Automatic Public Holiday Detection:** Reads Home Assistant's built-in **Workday** integration (`binary_sensor.*workday*`) so bank holidays automatically follow the **Weekend** load curve.
* **Residual HDD/CDD Thermal Scaling:** Fits constrained piecewise slopes (`< 15.5 °C` heating / `> 22.0 °C` cooling) strictly on residual household load (EV, heat pump, and solar diverter already subtracted). Auto-gates to `Flat (HP Sep.)` when temperature spread or correlation is weak so heat-pump homes never double-count space heating.
* **Bounded Live Intraday Drift:** Adjusts today's remaining forecast based on completed hours (after ≥ 3 hours), bounded by the user's drift cap (`0–40%`, default `25%`) and decaying linearly back to `1.00×` over 8 hours.

| 3D Load Surface | 2D Load Curves |
|---|---|
| ![Household Load Learning 3D](docs/images/load-learning-3d.png) | ![Household Load Learning 2D](docs/images/load-learning-2d.png) |

### 4. Grid Flexibility & VPP (Octopus Octoplus & Axle Energy)
* **Automatic Octoplus Discovery:** Supports BottlecapDave `v19.x` `octoplus_power_up` and `octoplus_power_down` entities with rolling 48-slot Octopus baseline tracking, Octopoints display, and one-tap **Join** or **Auto-Join**.
* **Automatic Session Cap Distinction:**
  * **Octopus Weekend Happy Hours (`WEEKEND_HAPPY_HOUR`):** Automatically enforce the shared **`16.0 kWh/h`** import cap.
  * **Power Up (`TURN_UP`) & Axle VPP Sessions:** Automatically uncapped.

![Grid Flexibility & Octoplus](docs/images/flexibility-panel.png)

### 5. Heat Pump Thermal Intelligence & Smart EV Fleet
* **Calibrated Thermal Twin:** Models building heat loss (`HTC`), thermal mass (`Tau`), solar gain (`Gamma`), `EN 14511` COP curves, and DHW schedules—with **HP Battery Quarantine** to prevent heat-pump spikes from draining your arbitrage reserve.
* **Manufacturer-Agnostic EV Control:** Supports 1-phase and **22 kW 3-phase** chargers with **Gentle Charge**, departure-aware scheduling, and shared **Free Energy Import Cap** protection.

| Thermal Card | EV Live Card | EV Fleet & Controls |
|---|---|---|
| ![Thermal Card](docs/images/thermal-card.png) | ![EV Live](docs/images/ev-card-live.png) | ![EV Fleet](docs/images/ev-card-fleet.png) |

### 6. Rates Tab — What-If Sandbox, KPI Auto-Optimizer & 12-Month ROI
Located inside collapsible accordions on the **Rates** tab:
* **Mode 1 — `What-If Sandbox` (`SANDBOX — READ-ONLY`):** 100% stateless in-memory 48h simulation with zero side effects on live dispatch. Includes one-tap presets (`Double Battery`, `No Export`, `Cold Snap`, `Cloudy Day`, `65p Spike Replay`, `EV +40 kWh`), full GridIQ parameter coverage across 3 sub-tabs (**Strategy (Safe)**, **Hardware & DNO**, **Tariff & Weather**), **No-Battery counterfactual**, dual-overlay **48h Trajectory SVG**, and explicit **`Setting: Old → New`** two-step promotion for safe strategy knobs only.
* **Mode 2 — `Auto-Optimize KPI`:** 2-stage coordinate descent search exploring **Max Grid Charge SoC (`80–100%`)**, **End-of-Day Min SoC (`10–30%`)**, **Solar Estimate**, **Off-Peak Mode**, **Peak Top-Up**, and **Minimum Profit Margin** with **open-loop P10 cloud stress replay** and a **`Strategy Risk-Profit Appetite`** slider (`0% Protective` → `100% Profit-First`). Battery chemistry and hardware parameters (`high_soc_dwell_penalty`, `battery_wear_cost`, efficiencies, DNO limits) stay strictly frozen. Optional **`Daily Auto-Optimize (16:15)`** switch (default **OFF**).
* **Mode 3 — `12-Month ROI`:** Trailing 12-month simulation using cached **Open-Meteo** hourly weather and regional **Octopus Agile** half-hourly rates (`Fast 48 sample days` or `Full Year 365 days`). Evaluates 4 counterfactuals (*No PV/No Battery*, *PV Only*, *Dumb Timer*, *GridIQ*), **15-year degradation-adjusted payback** (LFP/NMC fade + electricity inflation `%`), **Reality Band** forecast-error haircut, **Value-Stream Breakdown**, drag-to-orbit **`3D Terrain` (`Month × Hour`)**, **Saved Run Comparison** (up to 5 runs), **`4-Season Playbook`**, and **`Tariff Tournament & Sizing`**.

| Mode 1 — What-If Sandbox | Mode 2 — Auto-Optimize KPI |
|---|---|
| ![What-If Sandbox](docs/images/whatif-sandbox.png) | ![Auto-Optimize KPI](docs/images/whatif-auto-optimize.png) |

| 12-Month ROI (2D Monthly) | 12-Month ROI (3D Terrain) |
|---|---|
| ![Annual ROI 2D](docs/images/annual-roi-2d.png) | ![Annual ROI 3D](docs/images/annual-roi-3d.png) |

| Payback & 4-Season Playbook | Tariff Tournament & Sizing |
|---|---|
| ![Payback & 4-Season Playbook](docs/images/annual-payback-playbook-seasonal.png) | ![Tariff Tournament & Sizing](docs/images/annual-payback-playbook-tariff-tournament.png) |

### 7. Safety & Crash-Proof Persistence
* **Two-Step Inline Confirmation:** Switching to `Live` mode, pushing hardware overrides, or applying What-If / Optimizer recommendations always requires explicit inline confirmation.
* **Crash-Proof `.storage/gridiq_data` Persistence:** Every dashboard slider, switch, and select is mirrored into `persisted_controls` so settings survive startup crashes and restarts.
* **Adapter Conflict Banner:** Automatically warns if another inverter automation writes conflicting commands.

![Adapter Conflict Banner](docs/images/adapter-conflict-banner.png)

---

## Dashboard Gallery

| Agenda & 48h Schedule | Rates Curve |
|---|---|
| ![Agenda Schedule](docs/images/agenda-schedule.png) | ![Rates Curve](docs/images/rates-curve.png) |

| Controls Accordions | Controls Tab (Expanded) |
|---|---|
| ![Controls Accordions](docs/images/controls-accordions.png) | ![Controls Tab](docs/images/controls-tab.png) |

| Battery Learning (3D Rate Surface) | Battery Learning (Heatmap) |
|---|---|
| ![Battery Learning 3D](docs/images/battery-learning-3d.png) | ![Battery Learning Heatmap](docs/images/battery-learning-heatmap.png) |

---

## Installation & Initial Setup

1. **HACS:** Add this repository as a custom integration in HACS (**Integrations → ⋮ → Custom repositories → Integration**).
2. **Download & Restart:** Install **GridIQ Energy Controller** (select **`dev`** branch for `v0.8.0-beta.x` pre-releases, or `main` for stable `v0.7.4`) and restart Home Assistant.
3. **Add Integration:** Go to **Settings → Devices & Services → Add Integration → GridIQ Energy Controller**.
4. **Configure Hub:** Use the step-by-step configuration hub to map your inverter, battery, tariffs, solar forecast, EV charger, and optional heat pump.
5. **Clear Frontend Cache:** Hard-refresh your browser (`Ctrl+Shift+R` / `Cmd+Shift+R`) and reset the Home Assistant Companion App frontend cache after every update.

| Configuration Hub Menu | Inverter & GX Setup | Off-Peak Periods |
|---|---|---|
| ![Config Hub Menu](docs/images/config-hub-menu.png) | ![Inverter Setup](docs/images/setup-inverter-gx.png) | ![Off-Peak Periods](docs/images/config-offpeak-periods.png) |

---

## Supported Hardware & Integrations

* **Inverters / Batteries (Manufacturer-Agnostic):** Victron GX (Modbus/MQTT), GivEnergy, Solis, FoxESS, Sunsynk, and generic Home Assistant entity adapters.
* **EV Chargers:** Victron EVCS (`charge_current_setpoint`), Zappi, Ohme, Wallbox, Easee, and generic amp-setpoint chargers.
* **Solar Forecasts:** Solcast (`P10` / `P50` / `P90` / `Auto Risk-Blended`).
* **Tariffs & Flexibility:** Octopus Energy (BottlecapDave `v19.x` including Octoplus Power Up / Power Down), Axle Energy VPP, E.ON Next Drive, and custom fixed/ToU pairings.
* **Optional Holiday Detection:** Home Assistant's built-in **Workday** integration.

---

## Full Documentation

* **[User Guide](docs/USER_GUIDE.md)** — Complete setup walkthrough, dashboard reference, What-If & 12-Month ROI methodology, multi-year LFP/NMC battery fade assumptions, safety invariants, and troubleshooting.
