# GridIQ Energy Controller for Home Assistant

[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://www.home-assistant.io/integrations/marketplace/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![Tests](https://img.shields.io/badge/pytest-558%20passing-2ECC71.svg)](tests/test_hardware_safety.py)
[![Discussions](https://img.shields.io/badge/Community-GitHub%20Discussions-8A63D2.svg)](https://github.com/CTRDevelopments/gridiq/discussions)
[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-EA4AAA.svg?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/CTRDevelopments)
[![Ko-fi](https://img.shields.io/badge/Support-Ko--fi-FF5E5B.svg?logo=ko-fi&logoColor=white)](https://ko-fi.com/gridiq)

> **Your whole home energy system, planned as one — solar, battery, heat pump, EV, and dynamic tariffs, running locally in Home Assistant.**

**GridIQ** is a Home Assistant energy management integration and dashboard suite that works across most major brands. It combines a **48-hour Dynamic Programming (DP) battery optimizer**, **multi-supplier UK tariff comparison**, a **stateless 48h What-If Sandbox, Risk-vs-Reward Daily Strategy Auto-Optimizer, and 12-Month Annual ROI Simulator**, **auto-expiring Timed Plan Overrides**, **Octopus Octoplus & Axle Energy VPP flexibility automation**, **Weekday/Weekend thermal-aware household load learning**, **3D Solar Sky Obstruction mapping**, **real-world battery & heat pump models**, and **smart EV charging coordination**—built with safety checks, two-step confirmation for risky overrides, and settings saved safely across Home Assistant restarts.

![GridIQ 3D Isometric Home View — Boxed Desktop](docs/images/visual-home-boxed.png)

---

> **Docs Navigation:** **Overview (this page)** · [Quick-Start Guide](docs/QUICK_START.md) · [Comparing GridIQ](docs/COMPARING_GRIDIQ.md) · [Migrating to GridIQ](docs/MIGRATING_TO_GRIDIQ.md) · [Full User Guide](docs/USER_GUIDE.md) · [Hardware Setup & Quirks Guide](docs/HARDWARE_GUIDE.md)

## Contents

- [Key Features](#key-features)
  - [3D Isometric Home View (`Visual | Classic` Live Tab)](#3d-isometric-home-view-visual--classic-live-tab)
  - [Off-Grid Solar + Generator Mode (Homes, Narrowboats & Campervans)](#off-grid-solar--generator-mode-homes-narrowboats--campervans)
  - [24h Decision Timeline & PhaseAssist Smart Loads](#24h-decision-timeline--phaseassist-smart-loads)
  - [48-Hour Multi-Tariff DP Optimizer & Real-Time Dispatcher](#48-hour-multi-tariff-dp-optimizer--real-time-dispatcher)
  - [What-If Sandbox, Daily Strategy Auto-Optimizer & 12-Month Annual ROI](#what-if-sandbox-daily-strategy-auto-optimizer--12-month-annual-roi)
  - [Timed Plan Overrides & Quick Presets](#timed-plan-overrides--quick-presets)
  - [3-Tab Solar Damping & Option B 3D Sky Obstruction Map](#3-tab-solar-damping--option-b-3d-sky-obstruction-map)
  - [Grid Flexibility, VPP Automation & Smart Event Alerts (Octopus Octoplus, EDF Power Perks & Axle Energy)](#grid-flexibility-vpp-automation--smart-event-alerts-octopus-octoplus-edf-power-perks--axle-energy)
  - [Smart Household Load Learning & Interactive 3D Load Surface](#smart-household-load-learning--interactive-3d-load-surface)
  - [7×6 SoC × Temperature Curves, Pack Thermal Learner & 3D Rate Surface](#76-soc--temperature-curves-pack-thermal-learner--3d-rate-surface)
  - [Heat Pump Thermal Modeling, 3D Visual Card, Passive Learner & Rolling SPF (`custom:gridiq-thermal-card`)](#heat-pump-thermal-modeling-3d-visual-card-passive-learner--rolling-spf-customgridiq-thermal-card)
  - [Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)](#multi-vehicle-ev-charging-controller-customgridiq-ev-card)
  - [Verified Daily Savings Ledger, Hindsight Oracle Score & Native HA Energy Dashboard Sensors](#verified-daily-savings-ledger-hindsight-oracle-score--native-ha-energy-dashboard-sensors)
  - [Hardware Safety, Collapsible Controls & Restart-Safe Settings](#hardware-safety-collapsible-controls--restart-safe-settings)
- [Supported Hardware](#supported-hardware)
- [Installation](#installation)
  - [Requirements](#requirements)
  - [Install via Home Assistant Marketplace (Recommended — Home Assistant `2026.11+`)](#install-via-home-assistant-marketplace-recommended--home-assistant-202611)
  - [Manual Installation](#manual-installation)
  - [Initial Setup](#initial-setup)
- [Dashboard Gallery](#dashboard-gallery)
- [Supporting GridIQ](#supporting-gridiq)
- [Documentation, Community & Hardware Requests](#documentation-community--hardware-requests)

---

## Key Features

### 3D Isometric Home View (`Visual | Classic` Live Tab)
- **Default 3D Landing View (`Visual`):** Opens directly to a dark matte-slate 3D isometric house view built from **4 lightweight bundled WebP layers** (`home-base.webp`, `home-solar.webp`, `home-ev.webp`, `home-hp.webp` — ~`34 KB` combined, served via `StaticPathConfig` under `/gridiq/assets/`). Hardware layers physically appear or disappear to match your setup (**Solar PV**, **EV + 3D Wallbox Charger**, and **Heat Pump**) with no black cutouts or cropped edges.
- **Live Animated Energy Flows & Hardware State:** Animated conduits scale speed and direction with live kW. The **3D wall-mounted battery** displays its live SoC bar and white **48h DP Plan Target** tick, the **EV Wallbox LED** shifts color for charging/PhaseAssist/interlock states, the **Heat Pump fan** spins at power-scaled RPM (pausing cleanly when idle), **Off-Grid Idle Mode** opens a purple grid breaker (`ISLANDED · 0 W`), and **PhaseAssist** wraps the inverter in an amber shield ring.
- **Responsive `Auto / Boxed / On-HW`, Dynamic Viewport Auto-Fit & Wall-Tablet `kiosk_mode`:** Defaults to **`Auto`** (3-column proportional **Boxed** view with synchronized house zoom/crop and **Heat Pump** + **Smart Loads** tucked into the side columns on wide desktop/Panel views `≥ 860 px`, 2-column **Boxed** view on tablets and unfolded foldables `640–859 px` with viewport-capped stage height, and compact **On-Hardware** perimeter pills on narrow phones `< 640 px`). **`fit_viewport: auto`** dynamically scales the 3D stage to fill available screen height with zero scrolling on Panel views, while optional **`kiosk_mode: true`** (great for **Fully Kiosk Browser** wall tablets) hides the card header/tabs, maximizes the 3D house, and locks out accidental Controls taps. Switch between **`Visual`** (default) and **`Classic`** (original cockpit) or lock **`Boxed` / `On-HW`** anytime.
- **Wall-Tablet Kiosk Card Suite (All 7 Combinations + Custom Wallboard):** Add standalone or side-by-side kiosk displays straight from Home Assistant's **+ Add Card** picker — **Energy**, **Heat Pump**, **EV**, **Energy + EV**, **Energy + Heat Pump**, **Heat Pump + EV**, **Energy + Heat Pump + EV** (`custom:gridiq-kiosk-all-card`), or a custom `custom:gridiq-kiosk-card` wallboard. Multi-panel kiosk boards automatically align all 3D stages in a matching 4:3 stacked layout and hide duplicate Heat Pump / EV summary boxes on the Energy panel.

![GridIQ Multi-Panel Wall-Tablet Kiosk Display](docs/images/kiosk-wallboard.png)

![GridIQ 3D Isometric Home View — Boxed Desktop](docs/images/visual-home-boxed.png)

![GridIQ 3D Isometric Home View — On-Hardware Compact](docs/images/visual-home-onhw.png)

### Off-Grid Solar + Generator Mode (Homes, Narrowboats & Campervans)
- **Zero-Export Off-Grid Planning (`engines/offgrid_generator.py`):** Select **Off-Grid (Solar + Generator)** under **Configure → Tariffs, Region & Forecasts** to hide utility tariff and export settings and switch the Live tab to **Off-Grid Home** (standby generator), **Narrowboat**, or **Campervan** 3D views (with optional rooftop heat pump layers).
- **Cerbo GX Friendly, Engine-Safe & Phase B Tracking:** Bypasses grid-tied ESS registers (`2700`/`2901`) and controls generators via Victron GX Manual Start, Victron Modbus Register `3500` (Unit ID `100`), any Home Assistant `switch.*`, or Monitor Only — with separate Weekday/Weekend Favourable Hours, automated charge-taper + solar-headroom bulk cutoff, small-pack short-cycle warnings, start-ownership protection, a 3-minute failed-start watchdog (60-min lockout), PhaseAssist overload protection, **Today / 30-Day / Lifetime runtime & load-scaled fuel tracking**, **service/oil-change reminders**, **Favourable-Hours summer exercise runs**, and **optional hot-water/immersion co-heating**. Full walkthrough in **[User Guide — Section 10c](docs/USER_GUIDE.md#10c-off-grid-solar--generator-mode-homes-boats--campervans)**.

### 24h Decision Timeline & PhaseAssist Smart Loads
- **"Why Did GridIQ Do That?" (`decision_timeline.py`):** Rolling 24-hour log (up to 250 changes, with plain-English reasons) across **Inverter**, **EV**, **PhaseAssist**, **Thermal**, and **Smart Loads**, suppressing idle startup `EV: Disconnected` noise and restart duplicates while detecting external EV stops (such as supplier smart-slot completion or vehicle charge limits). Accessible from the one-line **Latest Decision** peek on **Live** and the filterable drawer on **Agenda**.
- **Unified PhaseAssist & Opt-In Smart Loads (`smart_loads.py`):** Retired the legacy `ev_phase_limit_kw` slider so **PhaseAssist** is the single per-phase overload controller. Optionally map 1–3 switches (immersion heater, hot tub, workshop heater) for per-phase shedding *before* EV throttling and automatic surplus dumping with no extra sliders to tune ($P_{\text{stored}} = P_{\text{offpeak}} / (\eta_{\text{inv}}^2 \cdot \eta_{\text{batt,DC}}) + W_{\text{wear}}$), backed by a 5-minute minimum run time to prevent rapid on/off switching and manual-switch ownership protection.

![GridIQ 24h Decision Timeline](docs/images/decision-timeline.png)

### 48-Hour Multi-Tariff DP Optimizer & Real-Time Dispatcher
- **Continuous 96-Slot Dynamic Programming:** Solves across Today and Tomorrow (48 hours) with live SoC snapping, real-time billing reconciliation, half-hourly tariff comparison across multiple UK suppliers (via live regional Kraken rates and optional account rate sensors), and Free Energy / Supplier Smart Slot support.
- **Off-Peak Charge Modes & 100%-Only Balance Hold:** Choose a mutually-exclusive overnight strategy in **Settings → Dispatch & Strategy Controls**—**Gentle (Spread)** (ramps smoothly across the off-peak window to finish 5 minutes before window end, including alongside active 22 kW 3-phase EV charging), **Just-In-Time (Late Start)** (holds low SoC On-Grid and starts at the latest safe moment using learned tapered charge curves), or **Full Rate (Immediate)**. A 1-hour absorption hold is reserved only for **100% cell-balance nights** (and **Weekly 100% Balance** is automatically skipped if solar PV already reached ≥ 99.5% within the past 6 days).
- **Full-Charge Penalty (Battery Longevity):** Optional virtual hourly cost (`0.00–1.00 p/kWh/h`, default Off) above `min(90%, Max Grid Charge SoC)` that trims time spent near full charge on flat export spreads and pushes charging just-in-time while automatically bypassing Weekly 100% Balance and Free Energy / Power Up windows.
- **Closed-Loop Stochastic Risk Optimization (`P50 / P10 / P90`) & Split Efficiency:** Choose **Auto (Risk-Blended)** (`75% Expected / 20% Cloudy + High-Load / 5% Sunny`), **Auto (Risk-Cautious)** (`55% / 40% / 5%`), or fixed **P10 / P50 / P90** solar bands. GridIQ evaluates all three risk branches directly inside its backwards-induction DP (applying `P90` upside to daytime solar only to prevent night-time over-export) and renders a live **P10–P90 SoC Confidence Band** on the 48-hour trajectory chart alongside independent **Max Battery Charge Rate** (`1–30 kW`), **Max Battery Export Rate** (`0–30 kW` in `0.1 kW` steps for exact G98/G99 limits), and split **Inverter AC↔DC** (`96%`) vs. **Battery DC** (`92%`) efficiencies.

### What-If Sandbox, Daily Strategy Auto-Optimizer & 12-Month Annual ROI
All three planning modes live inside a clean collapsible accordion on the **Agenda** tab (**What-If Scenario Sandbox & Strategy Optimizer**, alongside the collapsible **Import & Export Rates Curve**, **Verified Savings Ledger**, and **Half-Hourly Rate Schedule**) with live `% complete` progress tracking and zero side effects on running automation:
- **Mode 1 — Stateless 48h What-If Sandbox (`SANDBOX — READ-ONLY`):** Test any GridIQ strategy, hardware/DNO limit, tariff swap, or weather/EV/65p-spike stress scenario in memory—even while live dispatch stays on `Auto`. Includes 7 one-tap presets, a unified **🧠 Brain Summary**, 4 KPI tiles (**48h Net**, **Cloudy-Day Risk P10**, **vs. No-Battery**, **Longevity**), and a dual-overlay **48h SoC & Export Trajectory** plot. Safe software-only strategy tweaks can be promoted via two-step inline confirmation listing every **`Setting: Old → New`** change while physically blocking hardware and DNO keys server-side.
- **Mode 2 — Open-Loop Stress-Tested Daily Strategy Auto-Optimizer:** Runs a 2-stage coordinate-descent search across safe daily tactical levers (`80–100%` charge cap, `10–30%` reserve floor, off-peak mode, solar band, profit margin, and peak top-up) while keeping hardware limits and battery-chemistry degradation inputs (`high_soc_dwell_penalty`, `battery_wear_cost`, efficiencies) locked untouched. Every candidate's committed plan is replayed open-loop (no hindsight re-charging) against **Expected (`P50`)** and **Cloudy Stress (`P10` + `+15%` load)** realities, weighted by your **`Strategy Risk-Profit Appetite`** slider (`0% Protective` → `100% Profit-First`) with an optional **`Daily Auto-Optimize (16:15)`** switch (default `OFF`).
- **Mode 3 — 12-Month Annual What-If, ROI, 4-Season Playbook & Tariff Tournament:** Uses 30-day cached **Open-Meteo** historical hourly weather and matched regional **Kraken Agile** half-hourly history (with automatic offline fallbacks), calibrated **Heat Pump + DHW**, **Smart Load**, **Option B 3D Sky Map** shading, and **EV charging** to compare four full-year counterfactuals (**No System**, **PV Only**, **Standard Timer** in periodic steady state, and **GridIQ**). Includes **Fast (`48` stratified days)** or **Full Year (`365` days)** accuracy, **2D Monthly** (`Bills` | `Energy` | `£/h` | `Surplus` | `SoC%`), drag-to-orbit **3D Annual Terrain** (`Month × Hour`), **15-year battery + solar panel fade (`0.5%/yr` default) payback curve with annual saving (`£/yr`) bars & value-stream breakdown**, **Reality Band** forecast-error haircut, **4-Season Strategy Playbook**, **UK Tariff Tournament + Battery Sizing Sweet-Spot + DNO G98/G99 Export Sweep**, and up to **5 pinned run snapshots**.

![GridIQ 12-Month Annual ROI — 2D Monthly Comparison](docs/images/annual-roi-2d.png)

### Timed Plan Overrides & Quick Presets
- Available directly on both the **3D Visual** and **Classic** Live views (hidden automatically in `kiosk_mode`, with grid-export presets hidden automatically in Off-Grid mode).
- **One-Tap Auto-Expiring Presets (Live & Agenda Tabs):** Temporarily adapt GridIQ's 48h plan without touching your saved control defaults—persisted in `.storage/gridiq_data` across restarts and automatically reverting to `Auto` when the timer expires:
  - **Storm / Backup Prep:** Charges to `100%` (adjustable), holds an elevated backup reserve (`80%` default), and pauses voluntary export.
  - **Guests / High-Load Day:** Applies a temporary `+25%` household load buffer (default until midnight `23:59`) across the 48h DP solver, overnight planner, and dynamic reserve floor.
  - **Holiday / Away Mode:** Drops household load forecast to `50%`, relaxes heat-pump targets by `-4 °C` (protected by a hard `14 °C` frost floor), pauses DHW boosts, and leaves full export arbitrage active (`24h`–`14d`).
  - **Hold Battery (No Export):** Temporarily sets voluntary battery export to `0 kW` while keeping solar self-consumption and normal off-peak charging intact.
  - **Timed Boost:** One-off timed grid charge (to Target SoC) or timed export (down to Reserve Floor) for `2h–24h`.
- **Automation Ready:** Trigger or cancel any preset from Home Assistant automations (e.g. Met Office weather warnings or calendar away helpers) via **`gridiq.set_plan_override`** and **`gridiq.clear_plan_override`**.

![GridIQ Timed Plan Overrides & Quick Presets](docs/images/plan-overrides.png)

### Per-String Solar (MPPT) Comparison, Solar Damping & 3D Sky Obstruction Map
- **Dynamic Per-String Solar (MPPT) Comparison & String Doctor Fault Warnings (Solar & Learning Tabs):** Auto-discovers up to **8** enabled MPPT power and daily yield sensors across Victron MPPT RS, Sigenergy, SolaX, FoxESS, GoodWe, GivEnergy, Sunsynk/Deye, Luxpower, and SolarEdge, disambiguating duplicate names cleanly and showing live chips in **Boxed View** plus true-scale comparison bars (**`Total (kW)`** live PV share, **`Per Panel (W/p)`**, and **`% Rated`** with `25/50/75%` ticks). **String Doctor** (with its own **per-string 3D Sky Map switcher** inside the String Doctor accordion, keeping the whole-array 3D Sky Map separate) passively learns each string's own **48-cell sky-position profile** (`sun.sun` azimuth × elevation) and **sibling-string ratios** to catch a tripped DC isolator, blown fuse, failed optimizer, or new tree shade even on partly cloudy days—with automatic frost, low-sun, negative-rate, and clipping guards plus grouped **Proactive Health Alerts** and automatic recovery updates.
- **3D Sky Map (Learning Tab → Solar Shading & 3D Sky Map):** Tracks Home Assistant's built-in `sun.sun` `azimuth` and `elevation` coordinates into a persistent 84-cell (`7 × 12`) `solar_sky_grid` (`Sun Azimuth 60° E → 300° W` × `Sun Elevation 0° → 65°` → `% of Forecast Reaching Panels`), seeding day-1 horizon obstructions from your hourly damping factors and overlaying **today's golden solar arc** with a glowing **live sun pin**.
- **Shading Profile & Recent Changes:** Switch between the **Daylight / 24h** severity-coloured 2D shading profile (with ghosted loss caps, Solcast irradiance overlay, and `Now` marker) and diverging `%` tuning adjustments anchored flush to `0%`.

![Per-String Solar (MPPT) Comparison](docs/images/solar-pv-strings.png)

![GridIQ 3D Sky Obstruction Map](docs/images/solar-damping.png)

### Grid Flexibility, VPP Automation & Smart Event Alerts (Octopus Octoplus, EDF Power Perks & Axle Energy)
- **BottlecapDave `v19.x` Octoplus Integration:** Automatically discovers `octoplus_power_up`, `octoplus_power_down`, companion event entities, and `octoplus_points` (automatically gated so Octopus fields and UI only appear on Octopus tariffs).
- **Automatic Happy Hour vs. Power Up Cap Distinction:** Leave **Free Energy Import Cap** set once (e.g. `16.0 kWh/h`)—GridIQ automatically enforces the shared house + EV cap during **Octopus Weekend Happy Hours** (scaling `2h → 32 kWh` on adjacent bookings) while running **uncapped at full speed to 100%** during **Octopus Power Up (`TURN_UP`)** and **Axle VPP Import** sessions.
- **Auto-Join, One-Tap Opt-In & Rolling Baseline Profitability:** Supports **Auto-Join Octoplus Power Down** (skipping 0-point sessions) while keeping **Power Up & Weekend Happy Hour** as **manual opt-in only** (with a shrinkable front-page banner routing to **Agenda → Grid Flexibility** — or an in-place modal in `kiosk_mode: true` — plus persistent **`✓ Joined`** tracking up to 7 days ahead and **5-minute cut-off `Opt Out`** / `Restore` support so tokens are never spent automatically), one-tap manual opt-in on the **Agenda** tab, and a rolling 48-slot metered net import/export baseline (last 10 non-event weekdays / 4 weekend days) to display true baseline-adjusted £ profit and Happy Hour token eligibility.
- **EDF Energy Power Perks:** Automatically detects free electricity sessions from `stevekirtley/HomeAssistant-EDFEnergy` (`edfenergy_uk`), surfaces them in the Agenda tab's **Grid Flexibility** panel, and schedules uncapped `0.0p` charging alongside optional Axle Energy VPP.
- **Opt-In Selective Event Reminder Alerts (Companion App + Zero-App HA Fallback):** Disabled by default until enabled under **Configure → Tariffs & Forecasts**, where you pick only the specific Companion App phones/tablets (`notify.mobile_app_*`, with lock-screen `tag` replacement & tap-to-open), HA `2026.5+` Notify entities/groups, or built-in HA Notifications Panel you want alerted (plus configurable lead time, `22:30–07:00` quiet hours, a quick-mute `switch.gridiq_flex_event_notifications`, and a **Test Alert** button) — reminding you to shift laundry/dishwashers for free electricity or pause heavy appliances during paid export events.
- **Optional Axle Energy VPP:** Built-in 10-minute API poller + Home Assistant event entity fallback with **Self-Dispatch** and **Events Only** modes, explicitly gated behind a configuration toggle for non-Axle households.

![Octopus Manual Opt-In Banner — Live Tab Token Protection](docs/images/octopus-opt-in-banner.png)

*Live tab manual opt-in banner (above) — shrinks to a single line with **Hide** / **Show**, auto-re-expands when new slots appear, and opens an in-place modal in `kiosk_mode: true` so wall tablets work with hidden navigation tabs.*

![Grid Flexibility & Octoplus Panel](docs/images/flexibility-panel.png)

### Smart Household Load Learning & Interactive 3D Load Surface
- **35-Day Weekday / Weekend Split & Holiday Detection:** Decouples residual household base load (EV, heat pump, and solar diverter already subtracted) into 35-day recency-weighted **Weekday** and **Weekend** profiles with symmetric outlier rejection (discarding both away-from-home days and single-day spikes). Automatically detects Home Assistant's **Workday** integration (`binary_sensor.*workday*`) so public holidays map onto the Weekend curve with zero extra setup.
- **Residual HDD/CDD Thermal Scaling:** Fits constrained piecewise Heating (`< 15.5 °C`) and Cooling (`> 22.0 °C`) slopes across Overnight, Daytime, and Evening bands—automatically gating to `Flat` on heat-pump homes so space heating is never double-counted.
- **Bounded Live Intraday Drift:** Adapts the remaining hours of today after ≥ 3 completed hours (clamped to `±Live Load Drift Cap`, linearly decaying back to `1.00×` over 8 hours without distorting tomorrow), unified across the 48h DP simulator, overnight planner, and Dynamic Reserve Floor.
- **Interactive 3D Load Surface & 2D Curves:** Drag-to-orbit `Hour × Outdoor Temp → Load kW` 3D mesh (**Weekday / Weekend** toggle, solid observed vs. dashed thermal-model borders, glowing live marker) and 2D 24-hour comparison chart inside **Learning → Household Load Learning** (paired with an **Auto-Derived P10 Load Buffer** learned between `+5%` and `+25%` from your empirical 85th-percentile daily usage).

![GridIQ 3D Household Load Surface](docs/images/load-learning-3d.png)

### 7×6 SoC × Temperature Curves, Pack Thermal Learner & 3D Rate Surface
- **7×6 Charge & Discharge Rate Grid:** Models charge and discharge limits across **7 SoC buckets** × **6 Temperature bands** (`<0 °C` to `≥20 °C`) with built-in LFP `<0 °C` charge cutoff, keeping taper curves sloping smoothly downward between measured cells.
- **Outdoor-Coupled Pack Thermal & Self-Heating Learner:** Passively learns enclosure coupling ($c_0, c_{\text{out}}$), cooling time constant ($\tau_{\text{batt}}$), and Joule self-heating ($k_{\text{heat}}$) against your weather forecast, feeding a 96-slot battery temperature horizon and conditional **2-pass self-heating DP refinement** in winter.
- **Direct BMS Limits & Interactive 3D Rate Surface:** Ingests live BMS Charge/Discharge Current Limits (e.g. Victron DVCC CCL/DCL or SolaX BMS max current × live DC voltage) even while idle, or falls back to bias-free passive DC power learning—inspectable via the drag-to-orbit **3D Rate Surface**, **2D Heatmap**, and 4-tab **Battery Learning Logbook**.

![GridIQ Energy Learning Tab — Battery, Load & 3D Sky Map](docs/images/energy-learning-tab.png)

![GridIQ 3D Battery Rate Surface & Logbook](docs/images/battery-learning-3d.png)

### Heat Pump Thermal Modeling, 3D Visual Card, Passive Learner & Rolling SPF (`custom:gridiq-thermal-card`)
- **24-Hour Thermal Envelope & EN 14511 COP Prediction:** Forecasts hourly heat pump demand, protects battery runway via **HP Battery Reserve**, and optimizes daily Domestic Hot Water (DHW) timing.
- **Autonomous or Controllable Modes:** Works with Vaillant eBUSd/MQTT, Generic Home Assistant heat pumps (`climate` / `water_heater`), or read-only **Autonomous / Monitor-Only** mode (zero hardware writes).
- **Passive Solar Gain & Commissioning Tests:** Passively calibrates solar heat gain ($\gamma$) from live indoor temperature and supports Decay, Step, and Emitter commissioning tests with restart-safe deadlines and confirmed inverter restores.

- **Overnight Hot Water Tank Standing-Loss Learner:** Passively measures your cylinder's quiet overnight cooling (`00:00–06:00`, `≥45 min` post-reheat cooldown, automatic tap/shower draw-off rejection) to learn real heat-loss coefficient (`W/°C`), standardized `kWh/24h`, **ErP Band (`A+`–`E`)**, and daily standing cost.
- **4-Tab 3D Thermal Card, Live Hot Water Detection & Eddi Export Guard:** Organized into **Live**, **Prediction** (24h/48h), **Settings**, and **Learning** (with clear **Learned** vs. **Measured** tags and color-coded **Outdoor Temp** vs. **Flow Temp** 3D Space COP axes). Automatically detects live **Hot Water** (`hwc` / `water`) cycles, uses a single auto-detect switch for both Monitor-Only and controlled setups, and adds the opt-in **Solar Diverter (Eddi) Export Guard** to keep paid solar export out of a 1.0 COP immersion heater while preserving manual wall-unit boosts.

### Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)
- **3D Isometric EV Card, Swappable Models & Expandable Fleet (2, 3, 4+ Vehicles + Guest):** Opens to a matching matte gunmetal 3D EV bay (`Visual | Classic` + `Auto / Boxed / On-HW`) that shows an **Empty Bay** when unplugged and automatically swaps between **Porsche Taycan**, **Tesla Model 3** (with rear-left port cable routing), **MINI Cooper Electric** (rear-right port routing), and a standard **Guest EV** with live animated solar/grid cable flows. Tick **Add another EV after saving** in setup/options to add 3, 4, or more cars, or run GridIQ in **EV-Only** mode without solar, battery, or heat pump. Auto-discovers **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, **MINI / BMW (CarData — BavarianData / BimmerData Streamline)**, **Audi (Audi Connect)**, **Škoda (Official Škoda / MySkoda)**, and **Generic EV** profiles with geofence away-veto, capability-aware wake/refresh (automatically disabled for read-only CarData streams), and per-vehicle target SoC & amp limits.
- **Joint 48h EV Planner, Curated EV Database & Interactive 3D Efficiency Learner:** Schedules charging across the cheapest 48-hour tariff slots (with **Daily** or **Specific Date** Ready-By targets, `+kWh` No-SoC goals, **Strict** vs. **Must Reach Target** price caps, and `binary_sensor.*_ev_planned_charge_slot_active` for external automations). Passively learns each car's **2-parameter efficiency model** (`K_pack` + `P_awake`) and a drag-to-orbit **5×5 Outdoor Temp × Vehicle SoC** charging surface, plus an optional **Off-Peak Armed High→Mid→Low Calibration Sweep**.
- **Dual Simultaneous EV Wallboxes & Option C 3D Twin-Bay Visual (`engines/dual_ev.py`):** Supports two independent EV chargers simultaneously (configured cleanly under separate **`EVs`** and **`Wallboxes`** menus, including multi-device **Victron EVCS** auto-discovery on a single Cerbo GX and split wiring including **Separate Supply (Independent Meter & Fuse)**, **Grid Direct**, **AC-In**, and **AC-Out Inverter Output**), with asymmetric per-phase **PhaseAssist** load-splitting, **`1P → 3P` Smart Solar Cascading** (`1.38–4.14 kW` low-sun 1-phase capture cascading up to 3-phase), a 4-tab **`Live | Fleet | Learning | Settings`** EV card, and a custom 3D double-driveway scene.
- **Supplier Smart-Slot, Solar Excess & 22 kW 3-Phase Coordination:** Coordinates house battery gentle charging and holds alongside active 3-phase EVs (up to `22 kW`), dynamically modulates Solar Excess charging above your house battery buffer, enforces per-phase overload protection, and immediately cuts off unauthorized charger auto-starts outside approved windows.

![EV 3D Efficiency Learning Surface & Multi-Power Calibration](docs/images/ev-learning-3d.png)

### Verified Daily Savings Ledger, Hindsight Oracle Score & Native HA Energy Dashboard Sensors
- **Automated Midnight Hindsight Post-Mortem (`00:01`):** Every completed day is automatically scored against three SoC-normalized counterfactuals over your real metered load, solar, and half-hourly prices: **No Battery**, **Naive Self-Use Battery**, and a **Perfect-Hindsight 48-Slot Oracle DP**.
- **Dual Score + £ Regret + Root-Cause Tag:** Displays both your **Opportunity Capture Score & Grade** (`A+`–`D`) and the exact **£ gap to the Perfect Oracle** (e.g. `91% (A) · £0.35 from Oracle`), paired with an automatic *"Why?"* tag (*Spot On*, *Solar Forecast Miss*, *Unexpected Load Spike*, *Manual / Timed Override*, or *Shadow Mode*).
- **Shadow Mode Potential & 30-Day Tariff Switch Watchdog:** Read-only **Shadow Mode** days log *"Shadow Potential: +£X.XX"* so new users can see what going live would save them, while the rolling **30-Day Verified Tariff Watchdog** ranks real metered bills across your comparison tariffs and only alerts after `≥ 14` verified live days with `≥ £10/month` savings.
- **Zero-YAML Home Assistant Energy Dashboard Support:** Exposes `total_increasing` `kWh` sensors that survive Home Assistant restarts (`Daily Grid Import/Export`, `Daily Solar PV`, `Daily Battery Charge/Discharge`, `Daily Home Consumption`), normalized live power sensors (including `Battery Power` in Home Assistant's **Standard** `+discharging / -charging` sign convention), and live `£/kWh` import/export rates — no manual Riemann sum templates required.

![Verified Daily Savings & Hindsight Score Ledger](docs/images/savings-ledger.png)

### Hardware Safety, Grid Outage Protection & Restart-Safe Settings
- **Zero Brand Logic in Core Engines:** All hardware differences live behind dynamic `InverterCapabilities` (`effective_capabilities(config)`), automatically disabling optional features when a hardware integration does not provide those sensors.
- **Two-Step Inline Confirmation:** High-risk **System Control Mode** changes (`Auto`, `Charge`, `Export`, `Stop`), direct **Hardware Overrides** (`Inverter Grid Mode`, `Battery Min SoC`), and What-If / Playbook strategy promotions require an explicit inline confirmation tap.
- **Settings Saved Across Restarts:** Every dashboard switch, slider, and dropdown is saved directly in GridIQ's `.storage/gridiq_data` (`persisted_controls`) so Home Assistant `core.restore_state` resets after a failed setup or reload won't wipe them.
- **Non-Destructive Baselines & Verified Restores:** Minimum SoC is never written until the pre-existing reserve is read and saved; `Stop`, reloads, and removals only restore fields GridIQ actually modified and never overwrite manual storm-prep reserves or VE.Bus Off states.
- **Guided 2-Minute Hardware Commissioning Self-Test & Persistent Scorecard:** Separate capability-aware **Test Inverter** and **Test EV Charger** runners verify live sensor power balance, Min SoC writes, `~1.5 kW` Force Charge & Export pulses, Hold/Standby, optional Off-Grid Islanding (opt-in with dual confirmation from the inverter or user), and EV Start/Modulate/Stop — halting immediately with baseline auto-restore, a 45-second backend safety watchdog, plain-English measured wattage evidence, and automatic hardware-drift detection.
- **Charge-Only Mode (Graduated Control Scope):** Choose **`Charge-Only (No Forced Export)`** (`select.gridiq_control_scope`) alongside **`Full Control (Charge & Export)`** — wired cleanly through the 48h DP optimizer, Overnight Target Planner, and real-time Dispatcher (so users awaiting an export MPAN or avoiding export cycling never over-charge overnight or push forced battery exports while keeping passive solar overflow active).
- **Shadow Mode (Selectable & Auto-Enforced 7-Day Learning Guard):** Automatically keeps brand-new installs in read-only **Shadow Mode** (zero inverter writes, full 48h DP planning, Agenda & live *"would command"* previews) until **7 completed days** of weekday/weekend home usage history are learned (with an optional 2-step **Go Live Early** override for experienced users or seeded profiles), and can be toggled on/off anytime from **Settings → Dispatch & Strategy Controls** or `switch.gridiq_shadow_mode`.
- **Proactive Health & Anomaly Push Alerts (`engines/health_alerts.py`):** Opt-in local anomaly alerts with their own separate device target list (independent of household Free Electricity reminders), `switch.gridiq_health_alerts` quick-mute, `22:30–07:00` quiet hours, grouped notifications (only alerting once per issue) plus a single Resolved update, and **Test Health Alert** — catching inverter/sensor offline (`> 30 min`), missed overnight targets (`> 15%`), clear-day PV string drops (`> 35%` vs damped Solcast with P10/P50 clear-sky & clipping guards), and persistent external automation conflicts.
- **Opt-In Read-Only Assist & MCP AI Integration (`llm_api.py`):** Enable **AI Assistant / Assist & MCP (Read-Only)** in Options Flow to register **`GridIQ (Read-Only)`** inside Home Assistant's LLM API (`ToolResult` + `ToolAnnotations`, HA `2026.10+`) — letting Assist or Claude/ChatGPT (via HA's built-in `mcp_server`) answer *"Why did GridIQ export at 16:30?"*, read compressed 48h plans, check verified Basic Timer savings, and run Health Checks with zero API keys inside GridIQ and no hardware write exposure. Companion `SupportsResponse.ONLY` services included for automations.
- **Built-In Tier 2 Health Checks, Share-to-GitHub Auto-Triage & Offline Replay (`diagnostics.py`):** Run read-only self-checks directly from **Settings → System Actions & Adapter Health**, click **Download Debug Bundle** (or HA's native **Download diagnostics**), or click **Share to GitHub** to post a redacted bundle to **GitHub Diagnostics** where an automated GitHub Action runs `tests/replay_bundle.py` offline and replies with an instant triage report (and supports maintainer `/replay dev` re-verification).
- **Off-Grid Solar + Generator Mode (Phase A — `engines/offgrid_generator.py`):** Opt-in zero-export mode under **Configure → Tariffs, Region & Forecasts** for off-grid homes/cabins, narrowboats, and campervans — with 3D isometric **`Home + Generator`**, **`Boat`**, and **`Campervan`** Live View scenes, separate Weekday/Weekend Favourable Hours & Quiet Hours, automated charge-taper + solar-headroom bulk cutoff, small-pack short-cycle advisory, Victron GX Manual Start / Modbus Reg `3500` (Unit ID `100`) / generic `switch.*` control (bypassing grid-tied ESS registers), start-ownership safety, a 3-minute failed-start watchdog with 60-minute lockout, and PhaseAssist overload protection against your generator's rated kW.
- **Pluggable Solar Forecast Adapters (`adapters/solar/`):** **Solcast** remains strongly recommended for P10/P50/P90 confidence bands, satellite cloud tracking, and 2-way `set_dampening` sync. Optional adapters also support **Open-Meteo Solar Forecast** (free, multi-plane, up to 15-min), **Home Assistant Core Forecast.Solar** (via `forecast_solar.get_forecast` on HA 2026.9+), and **Generic / Custom** forecast entities — with capability-driven Solar tab UI (hiding `Push Shading Factors to Solcast`, poll interval, and P10/P90 selectors automatically when unsupported), internal 24h local shading damping, and a stricter ≥55% Clear-Day PV Drop alert threshold when uncertainty bands are absent.
- **Monthly Capacity-Tariff Peak Shaving (Phase 3 — `engines/capacity_tariff.py`):** Opt-in rolling 15-min / 60-min peak tracker for Belgium (`Capaciteitstarief`), Sweden (`Effektavgift` top-3 distinct days + `50%` night weight), and Norway (`Effektledd`), integrating a 48h DP peak-breach penalty to stretch overnight charging alongside real-time PhaseAssist Tiers 1–3 whole-home peak shaving.
- **Native 15-Minute European 48h DP, Dispatcher, Billing & Charts (Phase 2):** Flexible `slot_minutes` (`15` for 15-min EU SDAC Nord Pool / EPEX Spot / ENTSO-e / Tibber feeds → `192`-slot 48h DP, quarter-hourly dispatch & billing, `:00/:15/:30/:45` Rates & Agenda UI; `30` unchanged for UK installs), plus consolidated Thermal Solar Diverter power setup that counts a shared PhaseAssist CT clamp only once in load learning.
- **European / International Spot Market & Multi-Currency Foundation (`currency.py`, `eu_spot_adapter.py`):** Market Region gating (`United Kingdom` default vs `Europe / International`) hides UK-only DNO/Kraken/Octoplus fields outside the UK, adapts monetary sensors & dashboards to Home Assistant's currency (`GBP`, `EUR`, `SEK`, `NOK`, `DKK`, `PLN`, `CHF`, `AUD`, `USD`), and auto-discovers **Nord Pool**, **EPEX Spot**, **ENTSO-e**, and **Tibber** (15-min / 30-min / 60-min) spot sensors with optional VAT, surcharge, export feed-in fee, and 24-hour DSO transport fee overlays.
- **Chronological Dynamic Floor, Taper-Aware Negative-Export Soak-Up & Opt-In Zero-Export PV Curtailment:** Chronological hour-by-hour Dynamic Reserve Floor (working backwards from the next charge slot) respects solar timing and pack capacity; overnight planner reserves midday headroom on negative-export days; Smart Loads use GridIQ's learned 7×6 charge-taper curve + BMS CCL to pre-soak excess solar; and opt-in transition-only **Zero-Export PV Curtailment** (Victron Regs `2706–2708`, Sunsynk/Deye `solar_sell`, and universal `export_limit_entity` across all brands) throttles leftover PV surplus with full **24h Decision Timeline** logging.
- **Opt-In DC-Coupled Solar Clipping Protection:** Hybrid inverters with oversized DC solar arrays on a G98/G99 AC export limit can opt into **DC-Coupled Hybrid** topology in **Configure → Inverter, Battery & Grid** so the 48h DP optimizer automatically reserves morning battery headroom whenever rescuing `0p` clipped midday DC solar beats overnight arbitrage.
- **Sub-Second Utility Grid Outage Protection & 90-Day Backup Ledger (`engines/grid_outage.py`):** Auto-discovers your gateway/inverter grid status, `Grid Lost` alarm, or grid-side AC-In voltage sensor across all 16 inverter backends (preferring upstream grid voltage when Victron Off-Grid Idle is enabled). Catches short village power cuts (`15–35s`), immediately holds clean `SELF_USE`, pauses EV charging to protect the backup battery, flashes a dismissible Live alert banner linking to the logs, and records a **90-day Grid Outage Backup Record** alongside the **`24h | 90d`** Adapter Health Log toggle.
- **Automated Safety Regression Suite:** Backed by **558 `pytest` tests** (`tests/test_hardware_safety.py`) running continuously in GitHub Actions alongside Hassfest and Marketplace repository validation.

![GridIQ Shadow Mode Read-Only Banner](docs/images/shadow-mode.png)

![GridIQ 2-Minute Hardware Commissioning Scorecard](docs/images/commissioning-scorecard.png)

![Grid Outages 90-Day Backup Record & Adapter Health Log](docs/images/grid-outage-log.png)

[↑ Back to contents](#contents)

---

## Supported Hardware

| Domain | Adapters | Notes |
|---|---|---|
| **Inverters & Batteries** | **GivEnergy** (`GivTCP` v2/v3 & `givenergy_local`), **FoxESS** (`foxess_modbus`), **Victron GX** (HA / MQTT), **Victron Modbus TCP**, **SolaX**, **Solis** (`solis_modbus` & `solax_modbus`), **Growatt**, **Sofar**, **GoodWe Inverter** (ET / EH / ES / EM / BT / BH — Built-In & Experimental EMS), **Sigenergy SigenStor** (`TypQxQ/Sigenergy-Local-Modbus`), **SolarEdge Local Modbus** (`solaredge_modbus_multi` & `solaredge_modbus` — zero cloud), **LuxPower Local Modbus** (`ant0nkr/luxpower-ha-integration`, `LuxPython_DEV`, `LuxPower-Advanced`, `eg4_web_monitor` local — zero cloud), **Sunsynk** & **Deye** (`solarman` local LAN, `kellerza/sunsynk` RS485 MQTT, Solar Assistant, ESPHome — zero cloud), **Anker SOLIX** (`anker_solix_official` Local Modbus TCP & `ha-anker-solix` / SOLIX X1), **Generic Home Assistant Inverter** | Supports 1-phase & 3-phase (up to `60 kW` / `65 kW` GX MQTT grid setpoint), split import/export meters, Victron Reg 2901 feedback, SolaX Mode 1 RAM / Sofar Passive / Work Mode, GoodWe Experimental EMS Mode (direct W, daylight/night PV-safe selection, zero custom YAML) & Built-In Operation/Eco Mode (auto `DoD = 100 - Min SoC` & sign conventions), optional Min Cell Temp & BMS CCL/DCL, and `max_writable_reserve_soc`. |
| **EV Chargers** | **Victron EVCS**, **Ohme (Home Pro / Home / Go / ePod — Core HA)**, **myenergi Zappi & Eddi** (`CJNE/ha-myenergi`), **Hypervolt** (`hypervolt_charger`), **Anker SOLIX V1** (`anker_solix_v1` Local Modbus TCP & `ha-anker-solix` A5191), **Tesla Wall Connector** (`tesla_wall_connector` local telemetry + optional Tesla vehicle control), **Universal OCPP (`1.6J` / `2.0.1` / `2.1` via `lbbrhzn/ocpp`)**, **Generic Home Assistant EV Charger**, **Advisory / Monitor-Only** | Capability-gated current modulation (auto-discovers live `charge_current_setpoint` over static `max_charging_current`), display lock, and 3-phase overload protection. |
| **EV Vehicles** | **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, **MINI / BMW (CarData — BavarianData / BimmerData)**, **Audi (Audi Connect)**, **Škoda (Official Škoda / MySkoda)**, **Generic EV** | Up to 2 named vehicles plus Guest detection with geofence away-veto, read-only CarData sensor handling, and per-vehicle max amps. |
| **Heat Pumps & DHW** | **Vaillant (eBUSd / MQTT)**, **Generic Home Assistant Heat Pump** (myVAILLANT, MelCloud, Daikin, Nibe, etc.), **Autonomous / Monitor-Only** | Built-in datasheet COP curves, **Live COP** & **Today SPF (Space / DHW)** tracking, read-only **Coupled Thermal + Battery Strategy Advisor**, optional solar immersion diverter boost, and confirmed restores. |
| **Solar, Tariffs & Flexibility** | **Solcast Solar**, UK regional **Kraken API**, **Octopus Energy (BottlecapDave `v19.x`)**, **EDF Energy UK ([stevekirtley/HomeAssistant-EDFEnergy](https://github.com/stevekirtley/HomeAssistant-EDFEnergy))**, **Axle Energy VPP**, **Open-Meteo Archive**, Custom ToU periods | Adaptive Solcast hourly damping + Option B 3D Sky Obstruction Map, `Auto (Risk-Blended)` P50→P10 forecast, optional Agile Days 2–3 forecast, 12-Month historical weather/Agile ROI simulator, Octoplus Power Up/Down & Happy Hour auto-cap, and optional HA **Workday** holiday detection. |

See the **[Hardware Setup, Capabilities & Quirks Guide](docs/HARDWARE_GUIDE.md)** for per-brand inverter app settings, firmware quirks, and the exact 2-Minute Commissioning test matrix.

[↑ Back to contents](#contents)

---

## Installation

### Requirements
- **Home Assistant `2024.12.0` or newer** (`2026.11+` includes the built-in **Home Assistant Marketplace** under **Settings → Marketplace**)

### Install via Home Assistant Marketplace (Recommended — Home Assistant `2026.11+`)
1. Open **Settings → Marketplace** in Home Assistant.
2. In the upper-right corner, select **Add from link** *(if prompted, approve the GitHub device sign-in—required only for custom repositories)*.
3. Enter `https://github.com/CTRDevelopments/gridiq` under **GitHub link**, select **Integration** if asked for **Type**, and select **Add**.
4. Open **GridIQ Energy Controller** from the list and select **Install** to launch straight into the setup wizard *(subsequent updates via **Settings → Updates** still prompt for a Home Assistant restart)*.

> **Home Assistant `2024.12–2026.10`:** Add `https://github.com/CTRDevelopments/gridiq` as an **Integration** custom repository in the legacy community store, download **GridIQ Energy Controller**, and restart Home Assistant.

### Manual Installation
1. Download the release archive and copy `custom_components/gridiq` into `<config>/custom_components/gridiq`.
2. Restart Home Assistant.

### Initial Setup
1. If not launched automatically after Marketplace install, go to **Settings → Devices & Services → Add Integration** and search for **GridIQ Energy Controller**.
2. Follow the guided multi-step wizard (Inverter & Battery → Tariffs, Forecasts & Flexibility → Off-Peak Periods → optional Heat Pump & EV modules).
3. Add the ready-made **GridIQ Energy** dashboard automatically (**Settings → Dashboards → Add dashboard → Community dashboards → GridIQ Energy** on Home Assistant `2026.5+` — pre-filled with the `gridiq:logo` sidebar icon, matching `EN` / `HP` / `EV` tab & header badges, a **Dashboard Theme** selector such as **Google Dark Theme**, and a checkbox + `↑ / ↓` tab-order editor for optional tabs including the interactive 3-column **All-in-One** board — letting you place any tab first as the landing page), drop **Community sections** (`GridIQ Energy Summary`, `GridIQ Heat Pump & Advisor`, `GridIQ EV & Smart Slots`) into any **Sections** dashboard on Home Assistant `2026.11+`, or add individual cards to your own dashboard:
   - `type: custom:gridiq-card` — Main Energy Controller (**Live**, **Agenda**, **Rates**, **Solar**, **Controls**)
   - `type: custom:gridiq-compact-card` — Simple mobile-first Energy & Battery card (2-tap safety pills, **System / Adapter Health**, minor-unit tariff, SoC ring)
   - `type: custom:gridiq-ev-card` — EV Charging Controller
   - `type: custom:gridiq-thermal-card` — Heat Pump & Thermal Controller

New to GridIQ? Start with the 10-minute **[Quick-Start Guide for Beginners](docs/QUICK_START.md)** — or dive into the full **[User Guide](docs/USER_GUIDE.md)** for advanced tuning, multi-year battery degradation assumptions, and troubleshooting.

[↑ Back to contents](#contents)

---

## Dashboard Gallery

| View | Preview |
|---|---|
| **3D Isometric Home View (Boxed Desktop)** | ![3D Home View Boxed](docs/images/visual-home-boxed.png) |
| **3D Isometric Home View (On-Hardware Compact)** | ![3D Home View On-Hardware](docs/images/visual-home-onhw.png) |
| **Off-Grid Home + Standby Generator (3D Live View)** | ![Off-Grid Home 3D View](docs/images/visual-offgrid-home.png) |
| **Off-Grid Narrowboat + Rooftop Heat Pump (3D Live View)** | ![Off-Grid Narrowboat 3D View](docs/images/visual-offgrid-boat.png) |
| **Off-Grid Campervan + Rooftop Heat Pump (3D Live View)** | ![Off-Grid Campervan 3D View](docs/images/visual-offgrid-campervan.png) |
| **Off-Grid Generator Controls & Guardrails** | ![Off-Grid Generator Controls](docs/images/offgrid-controls.png) |
| **Classic Live Overview** | ![Classic Live Overview](docs/images/dashboard-overview.png) |
| **24h Decision Timeline** | ![24h Decision Timeline](docs/images/decision-timeline.png) |
| **Shadow Mode (Read-Only Learning)** | ![Shadow Mode](docs/images/shadow-mode.png) |
| **2-Minute Hardware Commissioning Scorecard** | ![Hardware Commissioning Scorecard](docs/images/commissioning-scorecard.png) |
| **Timed Plan Overrides & Quick Presets** | ![Timed Plan Overrides](docs/images/plan-overrides.png) |
| **48h Cross-Day DP Foresight** | ![48h DP Foresight](docs/images/dp-cross-day-foresight.png) |
| **Agenda & Half-Hourly Schedule** | ![Agenda Schedule](docs/images/agenda-schedule.png) |
| **Octopus Manual Opt-In Banner (Live Tab)** | ![Octopus Manual Opt-In Banner](docs/images/octopus-opt-in-banner.png) |
| **Grid Flexibility & Octoplus Events** | ![Grid Flexibility Panel](docs/images/flexibility-panel.png) |
| **Multi-Tariff Rate Curve & Accordions** | ![Rates Curve](docs/images/rates-curve.png) |
| **Verified Savings & Daily Score Ledger** | ![Verified Savings & Daily Score Ledger](docs/images/savings-ledger.png) |
| **Home Assistant Energy Dashboard Setup** | ![Home Assistant Energy Dashboard Setup](docs/images/ha-energy-dashboard-config.png) |
| **What-If Scenario Sandbox (48h)** | ![What-If Sandbox](docs/images/whatif-sandbox.png) |
| **Auto-Optimize KPI (Open-Loop P10 Stress)** | ![Auto-Optimize KPI](docs/images/whatif-auto-optimize.png) |
| **12-Month Annual ROI (2D Monthly)** | ![12-Month ROI 2D](docs/images/annual-roi-2d.png) |
| **12-Month Annual ROI (3D Terrain)** | ![12-Month ROI 3D](docs/images/annual-roi-3d.png) |
| **Payback Curve & 4-Season Playbook** | ![Payback & 4-Season Playbook](docs/images/annual-payback-playbook-seasonal.png) |
| **UK Tariff Tournament & Hardware Sizing** | ![Tariff Tournament & Sizing](docs/images/annual-payback-playbook-tariff-tournament.png) |
| **Per-String Solar (MPPT) Comparison (Solar Tab)** | ![Per-String Solar Comparison](docs/images/solar-pv-strings.png) |
| **Energy Learning Tab (Battery, Load & 3D Sky Map)** | ![Energy Learning Tab](docs/images/energy-learning-tab.png) |
| **3D Sky Obstruction Map (Learning Tab)** | ![Solar 3D Sky Map](docs/images/solar-damping.png) |
| **2D Solar Shading Profile (Daylight Zoom)** | ![Solar Shading Profile](docs/images/solar-shading-profile.png) |
| **Settings Accordions & Off-Peak Modes** | ![Settings Accordions](docs/images/controls-accordions.png) |
| **Settings, Limits & Battery Economics** | ![Settings Tab](docs/images/controls-tab.png) |
| **Grid Outages (90-Day Backup Record) & Adapter Log** | ![Grid Outage 90-Day Log](docs/images/grid-outage-log.png) |
| **3D Household Load Surface** | ![3D Household Load Surface](docs/images/load-learning-3d.png) |
| **2D Weekday / Weekend Load Curves** | ![2D Household Load Curves](docs/images/load-learning-2d.png) |
| **7×6 Rate Heatmap & Pack Thermal Model** | ![Battery Learning Heatmap](docs/images/battery-learning-heatmap.png) |
| **Thermal Live & Calibration** | ![Thermal Card](docs/images/thermal-card.png) |
| **Thermal 48h Forecast & Strategy Advisor** | ![Coupled Thermal Strategy Advisor](docs/images/coupled-thermal-advisor.png) |
| **Thermal Learning & SPF Breakdown** | ![Thermal Learning Tab](docs/images/thermal-learning.png) |
| **Coupled Strategy Advisor Controls** | ![Coupled Strategy Advisor Controls](docs/images/coupled-thermal-controls.png) |
| **EV Live Charging & Fleet Control** | ![EV Card Live](docs/images/ev-card-live.png) |
| **EV 3D Efficiency Surface & Multi-Power Calibration** | ![EV 3D Learning Surface](docs/images/ev-learning-3d.png) |

[↑ Back to contents](#contents)

---

## Supporting GridIQ

GridIQ is **100% free and open source** with no paywalls, locked features, or subscriptions — every optimizer, tariff comparison, and hardware adapter is available to everyone.

If GridIQ is saving you money on your electricity bills and you'd like to help cover development time, API/AI costs, and test hardware:

- **Ko-fi (One-off tip — 0% platform fee, no GitHub account needed):** [ko-fi.com/gridiq](https://ko-fi.com/gridiq)
- **GitHub Sponsors (One-off or monthly — 0% fee):** [github.com/sponsors/CTRDevelopments](https://github.com/sponsors/CTRDevelopments)
- **Switching to Octopus Energy? (Free £50 credit each):** If GridIQ's tariff comparison points you toward Octopus Energy (e.g. Intelligent Octopus Go or Agile Outgoing), using our [Octopus Energy referral link](https://share.octopus.energy/sage-panda-520) splits **£100 bill credit (£50 each)** on domestic switches (or **£150 / £75 each** for business accounts) at no extra cost to you. *(Disclosure: GridIQ is an independent open-source project and is not affiliated with or endorsed by Octopus Energy.)*

---

## Documentation, Community & Hardware Requests

- **[Quick-Start Guide (For Beginners)](docs/QUICK_START.md)** — Plain-English 10-minute walkthrough from install to 7-day read-only Shadow Mode.
- **[Comparing GridIQ: Predbat, EMHASS & evcc](docs/COMPARING_GRIDIQ.md)** — Full honest 17-point capability matrix comparing GridIQ, Predbat, EMHASS, and evcc.
- **[Migrating to GridIQ](docs/MIGRATING_TO_GRIDIQ.md)** — Side-by-side Shadow Mode trial guide for Predbat, EMHASS, and evcc users, `apps.yaml` → GridIQ setting map, entity migration, and 5-step cutover checklist.
- **[Hardware Setup, Capabilities & Quirks Guide](docs/HARDWARE_GUIDE.md)** — Per-brand prerequisites, inverter app settings, firmware quirks, and exact 2-Minute Commissioning test matrix.
- **[GridIQ User Guide](docs/USER_GUIDE.md)** — Complete setup, entity mapping, Shadow Mode, What-If & 12-Month ROI modeling assumptions, tuning, physics & load models, grid flexibility, services, and troubleshooting.
- **[Q&A & Setup Help](https://github.com/CTRDevelopments/gridiq/discussions/categories/q-a)** — Ask installation, tariff, or tuning questions in GitHub Discussions.
- **[Request New Inverter / EV / Charger / Heat Pump Support](https://github.com/CTRDevelopments/gridiq/discussions/categories/hardware-support)** — Share your hardware model and Home Assistant entity list to request a new auto-detected adapter.
- **[Feature Ideas & Roadmap](https://github.com/CTRDevelopments/gridiq/discussions/categories/ideas)** — Suggest and upvote upcoming GridIQ features.
- **[Bug Reports](https://github.com/CTRDevelopments/gridiq/issues/new/choose)** — Report bugs, unexpected commands, or UI errors using the structured bug report form.

[↑ Back to contents](#contents)
