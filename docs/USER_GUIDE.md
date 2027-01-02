# GridIQ User Guide

> **New to GridIQ?** Start with the 10-minute **[Quick-Start Guide (For Beginners)](QUICK_START.md)**, and check the **[Hardware Setup, Capabilities & Quirks Guide](HARDWARE_GUIDE.md)** for brand-specific inverter app settings and the exact 2-Minute Commissioning test matrix.

Welcome to the **GridIQ Energy Controller** User Guide. This guide covers installation via the **Home Assistant Marketplace**, hardware & tariff mapping, **Timed Plan Overrides & Quick Presets**, the **48h What-If Sandbox**, **Daily Strategy Auto-Optimizer**, **12-Month Annual ROI Simulator** (including multi-year battery & solar degradation assumptions), **3D Sky Obstruction Mapping**, Grid Flexibility (Octopus Octoplus & Axle VPP), Smart Household Load Learning, Battery & Heat Pump physics models, EV coordination, Lovelace dashboards, services, and troubleshooting.

---

> **Docs Navigation:** [Overview](../README.md) · [Quick-Start Guide](QUICK_START.md) · **Full User Guide (this page)** · [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md)

## Contents

- [1. Prerequisites & Installation](#1-prerequisites--installation)
  - [Installing via Home Assistant Marketplace (`2026.11+`)](#installing-via-home-assistant-marketplace-202611)
- [2. Configuration Wizard & Options Flow](#2-configuration-wizard--options-flow)
  - [2.1 Inverter, Battery & Grid](#21-inverter-battery--grid)
  - [2.2 Tariffs, Forecasts & Grid Flexibility (or Off-Grid Solar + Generator)](#22-tariffs-forecasts--grid-flexibility-or-off-grid-solar--generator)
  - [2.3 Heat Pump & Thermal Modeling (Optional)](#23-heat-pump--thermal-modeling-optional)
  - [2.4 EV Charging & Vehicles (Optional)](#24-ev-charging--vehicles-optional)
- [3. Adding the Lovelace Dashboard Cards](#3-adding-the-lovelace-dashboard-cards)
- [4. Understanding the Energy Controller (`custom:gridiq-card`)](#4-understanding-the-energy-controller-customgridiq-card)
  - [4.1 Live Tab (`Visual` Default & `Classic` Switcher)](#41-live-tab-visual-default--classic-switcher)
  - [4.2 Agenda Tab](#42-agenda-tab)
  - [4.3 Rates Tab — Rate Curve & Collapsible Accordions](#43-rates-tab--rate-curve--collapsible-accordions)
  - [4.4 Solar Tab — 3-Tab Solar Damping & Option B 3D Sky Obstruction Map](#44-solar-tab--3-tab-solar-damping--option-b-3d-sky-obstruction-map)
  - [4.5 Controls Tab — Collapsible Accordions, Off-Peak Modes & Economics](#45-controls-tab--collapsible-accordions-off-peak-modes--economics)
- [5. What-If Sandbox, Daily Auto-Optimizer & 12-Month Annual ROI](#5-what-if-sandbox-daily-auto-optimizer--12-month-annual-roi)
  - [5.1 Mode 1 — 48h What-If Scenario Sandbox (`SANDBOX — READ-ONLY`)](#51-mode-1--48h-what-if-scenario-sandbox-sandbox--read-only)
  - [5.2 Mode 2 — Open-Loop Stress-Tested Daily Strategy Auto-Optimizer](#52-mode-2--open-loop-stress-tested-daily-strategy-auto-optimizer)
  - [5.3 Mode 3 — 12-Month Annual What-If & ROI Simulator](#53-mode-3--12-month-annual-what-if--roi-simulator)
  - [5.4 Multi-Year Battery & Solar Panel Fade, Reality Band & Payback Assumptions](#54-multi-year-battery--solar-panel-fade-reality-band--payback-assumptions)
- [6. Grid Flexibility, VPP & Smart Event Alerts (Octoplus, EDF Power Perks & Axle Energy)](#6-grid-flexibility-vpp--smart-event-alerts-octoplus-edf-power-perks--axle-energy)
- [7. Smart Household Load Learning & 3D Load Surface](#7-smart-household-load-learning--3d-load-surface)
- [8. Battery Health, 7×6 Rate Curves & Pack Thermal Learner](#8-battery-health-76-rate-curves--pack-thermal-learner)
  - [8.1 Rate Surface (3D Mesh & 2D Heatmap)](#81-rate-surface-3d-mesh--2d-heatmap)
  - [8.2 Thermal Model, Capacity & RTE Tabs](#82-thermal-model-capacity--rte-tabs)
- [9. Thermal & Heat Pump Card (`custom:gridiq-thermal-card`)](#9-thermal--heat-pump-card-customgridiq-thermal-card)
- [10. EV Charging Card (`custom:gridiq-ev-card`)](#10-ev-charging-card-customgridiq-ev-card)
- [10b. Guided 2-Minute Hardware Commissioning Test & Charge-Only Mode](#10b-guided-2-minute-hardware-commissioning-test--charge-only-mode)
- [10c. Off-Grid Solar + Generator Mode (Homes, Boats & Campervans)](#10c-off-grid-solar--generator-mode-homes-boats--campervans)
  - [Enabling Off-Grid Mode & Choosing Your 3D Scene](#enabling-off-grid-mode--choosing-your-3d-scene)
  - [Generator Control Methods (No ESS Required)](#generator-control-methods-no-ess-required)
  - [Weekday & Weekend Favourable Hours vs. Quiet Hours](#weekday--weekend-favourable-hours-vs-quiet-hours)
  - [Automated Bulk Cutoff, Short-Cycle Advisory & Engine Guardrails](#automated-bulk-cutoff-short-cycle-advisory--engine-guardrails)
- [11. Safety Rules, Saved Settings & Baseline Protection](#11-safety-rules-saved-settings--baseline-protection)
- [12. Actions / Services](#12-actions--services)
  - [Standard Services](#standard-services)
  - [Admin-Only Seeding Services](#admin-only-seeding-services)
  - [12a. Proactive Health & Anomaly Push Alerts (`engines/health_alerts.py`)](#12a-proactive-health--anomaly-push-alerts-engineshealth_alertspy)
  - [12b. Read-Only Home Assistant Assist & MCP AI Assistant Integration (`llm_api.py`)](#12b-read-only-home-assistant-assist--mcp-ai-assistant-integration-llm_apipy)
- [13. Troubleshooting](#13-troubleshooting)
- [13b. Connecting GridIQ to Home Assistant's Built-In Energy Dashboard](#13b-connecting-gridiq-to-home-assistants-built-in-energy-dashboard)
- [14. Community, Support & Hardware Requests](#14-community-support--hardware-requests)
- [15. Coupled Thermal + Battery Strategy Advisor](#15-coupled-thermal--battery-strategy-advisor)

---

## 1. Prerequisites & Installation

- **Minimum Home Assistant Version:** `2024.12.0` (`2026.11+` includes the built-in **Home Assistant Marketplace** under **Settings → Marketplace**).
- **Recommended Companion Integrations:**
  - Your inverter/battery integration (e.g. **Victron GX / Victron MQTT**, **Victron Modbus**, **SolaX Modbus**, **GoodWe Inverter** built-in or experimental EMS, or any Home Assistant entity-based inverter).
  - **Solcast Solar** (optional, strongly recommended for P10/P50/P90 forecasts, **Auto (Risk-Blended)** mode, adaptive hourly solar damping, and the Option B **3D Sky Obstruction Map**).
  - **Weather entity** with hourly forecasts (used for heat pump demand forecasting, outdoor-coupled battery temperature projection, and residual household thermal load scaling).
  - **Octopus Energy (BottlecapDave `v19.x`)** or **EDF Energy UK (`edfenergy_uk`, `stevekirtley/HomeAssistant-EDFEnergy`)** (optional — auto-discovers exact account import/export rates with `next_day_rates` merging, electricity standing charge, smart-charging dispatch slots & pause switch, plus Octopus Power Up/Down or EDF Power Perks free-electricity calendars; GridIQ also fetches public regional Kraken rates automatically).
  - **Home Assistant Workday integration** (optional — automatically maps UK Bank Holidays and non-working weekdays onto your Weekend household load curve with zero GridIQ configuration).

### Installing via Home Assistant Marketplace (`2026.11+`)
1. Open **Settings → Marketplace** in Home Assistant.
2. Select **Add from link** in the upper-right corner (approve the GitHub device sign-in if prompted—required only for custom repositories).
3. Enter `https://github.com/CTRDevelopments/gridiq`, select **Integration** if asked for **Type**, and select **Add**.
4. Open **GridIQ Energy Controller** and select **Install**. Home Assistant launches the setup wizard directly without needing a restart for initial installation. *(On Home Assistant `2024.12–2026.10`, install as a custom Integration repository via the legacy community store, restart Home Assistant, and add **GridIQ Energy Controller** under **Settings → Devices & Services → Add Integration**.)*

> **Upgrading from an earlier version:** GridIQ automatically migrates legacy entity `unique_id`s in place and migrates existing dashboard control values into `.storage/gridiq_data` on startup so they survive restarts without creating duplicate entities. After updating via **Settings → Updates** (or **Settings → Marketplace**) and restarting Home Assistant, perform a hard browser refresh (`Ctrl+Shift+R` / `Cmd+Shift+R`) and reset the Home Assistant Companion App frontend cache (**Settings → Companion App → Debugging → Reset frontend cache**) so the updated Lovelace cards load cleanly.

[↑ Back to contents](#contents)

---

## 2. Configuration Wizard & Options Flow

Every section can be revisited at any time via **Settings → Devices & Services → GridIQ Energy Controller → Configure**.

![GridIQ Options Hub Menu](images/config-hub-menu.png)

### 2.1 Inverter, Battery & Grid
1. **Inverter / Battery System:** Choose **Victron GX**, **SolaX**, **Solis**, **Growatt**, **Sofar**, **GoodWe**, **Sigenergy SigenStor**, **SolarEdge Local Modbus**, **LuxPower Local Modbus**, **Sunsynk**, **Deye**, **Victron Modbus TCP**, or **Generic Home Assistant Inverter**.
2. **Auto-Populate Entities:** Enable the auto-populate toggle when changing hardware or after upgrading to discover matching sensors and control entities automatically.
3. **Core Sensors:**
   - **Battery State of Charge (%)** & **Battery Charge/Discharge Power (W/kW)** (with polarity invert toggle if your inverter reports positive discharge).
   - **Solar PV Power** & **Daily Solar PV Energy**.
   - **Grid Power** (single signed sensor, split Import/Export sensors, or 3-phase L1/L2/L3) and **Home Load Power** (derived automatically from energy balance if left blank).
4. **Optional Battery Physics & BMS Streams (Auto-Gated):**
   - **Battery / Min Cell Temperature Sensor (Optional):** Always map your **minimum cell temperature** (e.g. Victron `Minimum cell temperature`) rather than maximum cell temperature, because LFP/NMC BMSs enforce cold-charge cutoffs based on the coldest cell. Exact `0.0` readings from unpopulated probes are ignored and default safely to `20.0 °C`.
   - **Battery DC Voltage Sensor (Optional):** Live DC bus / battery voltage (`V`), required when your BMS limits are reported in Amps (`A`).
   - **BMS Charge / Discharge Current or Power Limit Sensors (Optional):** Read-only BMS limits (e.g. Victron DVCC `Charge current limit (CCL)` / `Discharge current limit (DCL)` in Amps, or SolaX `bms_charge_max_current` / `bms_discharge_max_current`). When mapped, GridIQ converts `A × V_dc` into kW (or reads W/kW directly) and populates your 7×6 rate curves even while idle.
   - *Capability auto-gating:* If your inverter does not expose temperature or BMS limit sensors, leave them blank—GridIQ automatically disables pack thermal learning and falls back to passive DC power learning with zero errors.
5. **Inverter Control Entities:**
   - **Victron GX:** Grid Setpoint (`number`, supporting up to `±65 kW` on 3-phase GX MQTT while honoring the entity's live `min`/`max`), ESS Minimum SoC (`number`), VE.Bus Mode (`select`), and optional Grid Switch Position.
   - **Victron Modbus TCP:** Hub name, GX Slave ID (`100`), VE.Bus Slave ID (`227`), and optional **Register 2901 Minimum SoC feedback sensor** (supports both raw `0.1%` scale such as `200 = 20%` and `%` scale).
   - **SolaX Modbus:** Choose **Auto-Detect** (prefers RAM-only Mode 1 Remote Control for zero EEPROM wear → Sofar HYD Passive Mode → Work Mode + Min SoC).
   - **GoodWe Inverter (ET / EH / ES / EM / BT / BH):** Auto-detects and works with both the **built-in Home Assistant GoodWe integration** (Operation Mode `general` / `backup` / `eco_charge` / `eco_discharge` + `eco_mode_power` % scaling + `eco_mode_soc` written prior to charging) and the **experimental `mletenay/home-assistant-goodwe-inverter` EMS integration** (the same integration used under the hood by Predbat GoodWe EMS setups—exposing `select.*_ems_mode` + `number.*_ems_power_limit` in direct Watts, preferred automatically with zero custom HA scripts needed). When EMS Mode is active, GridIQ automatically keeps `inverter_operation_mode` in `general` to prevent clashes, picks daylight-safe (`charge_pv` / `buy_power`) vs. night (`charge_battery`) charging modes, prefers PV-safe `discharge_pv` / `sell_power` for export, and automatically converts GoodWe's inverted **`Depth of Discharge (on-grid)`** (`DoD = 100 - Min SoC`) across baseline capture, dispatch, manual overrides, and `Stop`/unload restores.
   - **Generic Home Assistant Inverter:** Map any combination of Work Mode `select`, Minimum SoC `number`, Charge/Discharge Power Limit `number`s, Force Charge/Discharge `switch`es, and custom mode option keywords.

![Inverter & BMS Configuration](images/setup-inverter-gx.png)

- **LuxPower Local Modbus (`ant0nkr/luxpower-ha-integration`, `LuxPython_DEV` / `LuxPower-Advanced`, or local `eg4_web_monitor` — zero cloud):**
  - Connects locally over your LAN (port `8000` WiFi dongle or RS485 Modbus bridge) as a single auto-detected **LuxPower — Local Modbus TCP (Auto-Detected, No Cloud)** option.
  - Supports both signed and split unsigned Grid Import/Export and Battery Charge/Discharge sensors with zero template YAML, prioritizes CAN-bus **BMS Min Cell Temperature** (avoiding the constant `2 °C` dummy probe reading on unwired inverters), and automatically scales charge/discharge limits across `kW`, `W`, `%`, and `A`.
  - Automatically opens Slot 1 (`00:00–23:59`, only writing when not already open) before enabling `AC Charge` or `Forced Discharge`, restores your original Slot 1 schedule on Stop/Safe-Park, and uses PV-safe Hold (`switches OFF + discharge limit = 0`) so rooftop solar keeps charging your battery. Works cleanly in `ant0nkr` Read-Only Mode during your 7-day Shadow Mode trial.
- **SolarEdge Local Modbus (`WillCodeForCats/solaredge-modbus-multi` or `binsentsu/home-assistant-solaredge-modbus`, zero cloud):**
  - Enable Modbus TCP (port `1502`) on your SolarEdge inverter locally via SetApp / Wi-Fi commissioning and reserve a static IP; do **not** use the rate-limited SolarEdge Cloud integration.
  - GridIQ auto-discovers battery SoC/power, meter power (setting `Invert Grid Power Sign = ON` for SolarEdge's `+export / -import` meter), and storage control selects/limits — automatically compensating DC-coupled `i1_dc_power` (`PV = max(0, i1_dc_power + b1_dc_power)`) and deriving whole-home consumption with zero template YAML.
  - Uses fail-safe `storage_command_mode` + 1-hour `storage_command_timeout` keepalive (keeping `storage_default_mode = Maximize Self Consumption` so the inverter automatically recovers if HA ever goes offline) and PV-safe `Charge from Solar Power Only` during Holds.
- **Sigenergy SigenStor (`TypQxQ/Sigenergy-Local-Modbus`, domain `sigen`):**
  - Install **Sigenergy ESS** from Home Assistant Marketplace/HACS, enable Modbus TCP in the mySigen app (or via your installer), and reserve a static IP for the inverter.
  - Leave `sigen` in **Read-Only Mode** during GridIQ's 7-day Shadow Mode trial. When ready to go live, disable Read-Only Mode in `sigen` options, enable the Remote EMS switch/select/limit entities in Home Assistant, and tick **Rediscover Inverter Entities** in GridIQ.
  - GridIQ handles the Remote EMS startup sequence & brief `unavailable` pause automatically, selects daylight PV-First vs. night Grid/ESS-First modes, ignores Sigenergy's `0xFFFFFFFF` (`4,294,967.295 kW`) placeholder 'not set' value, and freezes battery discharge via `ess_max_discharging_limit = 0 kW` (never setting `discharge_cut_off = 100%`, which triggers forced peak grid-charging on SigenStor firmware).

### 2.2 Tariffs, Forecasts & Grid Flexibility (or Off-Grid Solar + Generator)
- **Supply Mode:** Choose **United Kingdom**, **Europe / International**, or **Off-Grid (Solar + Generator)** at the top of the screen. Selecting **Off-Grid (Solar + Generator)** hides utility tariff, DNO, postcode, and export fields and opens the Off-Grid generator and 3D scene setup instead (see **Section 10c** below).
- **UK Grid-Tied:** Enter your **UK Postcode** or select your **DNO Region** (`A–P`), pick your **Active Tariff Pairing**, and select any **Comparison Pairings** to evaluate side-by-side in the 48h DP simulator.
- Optionally map **Account Import / Export Rate sensors**, **Standing Charge**, **Intelligent Dispatching**, and **Free Energy / Octoplus Power Up Calendar** entities for exact account pricing.
- **Octopus Octoplus Auto-Discovery (Octopus Tariffs Only):**
  - GridIQ automatically discovers BottlecapDave `v19.x` `calendar.*octoplus_power_up`, `calendar.*octoplus_power_down`, their companion `event.*_events` entities, and `sensor.*octoplus_points`.
  - **Important BottlecapDave note:** In BottlecapDave `v19.x`, Octoplus calendar and event entities are often **disabled by default** in Home Assistant. Enable them under **Settings → Devices & Services → Octopus Energy → Entities** before running GridIQ auto-populate.
  - On non-Octopus tariffs (EDF, E.ON, Custom, etc.), Octopus-specific fields and dashboard panels are automatically hidden so your UI stays clean and not tied to one brand.
- **Axle Energy VPP (Optional):** Toggle **Enable Axle Energy VPP** ON only if you participate in Axle VPP; provide your Axle API key or HA event entity and select **Self-Dispatch** (GridIQ drives the inverter directly) or **Events Only** (GridIQ yields inverter control to Axle during active windows and suppresses conflict alarms).
- Choose **Solcast Today / Tomorrow** sensors and an optional polling schedule (`Disabled`, `30m`, `Hourly :30`, or daylight-only schedules).
- If using a **Custom Tariff**, configure your recurring windows under **Off-Peak Tariff Periods**.

![Off-Peak Tariff Periods](images/config-offpeak-periods.png)

### 2.3 Heat Pump & Thermal Modeling (Optional)
- **Control Backend:**
  - **Vaillant (eBUSd / MQTT):** Direct eBUSd control with optional current-value feedback entities (`Operating Mode`, `Room Setpoint`, `Flow Setpoint`, `Heating Curve`) so GridIQ never guesses pre-existing settings.
  - **Generic Home Assistant Heat Pump:** Works with `myVAILLANT`, `MelCloud`, `Daikin`, `Nibe`, and standard HA `climate` / `water_heater` entities.
  - **Autonomous / Monitor-Only:** Zero hardware writes—runs the 24h heat demand forecast, DHW model, and **HP Battery Reserve** while your heat pump stays on its native controller.
- **Heat Pump Model & COP Curve:** Pick your unit to load calibrated EN 14511 COP/EER specs (or select **Generic / Custom ASHP** to tune thermal capacity manually).
- **One Unified Auto-Detect Switch:** Tick **Auto-detect heat pump & solar diverter entities on submit** to fill in matching heat pump sensors and myenergi Eddi entities automatically. In **Autonomous / Monitor-Only** mode, writable heat pump controls are never filled in.
- **Extended Heat Pump Sensors & Live Hot Water Detection:** Map your core sensors plus optional Return Temp, Flow Rate (`l/h` or `l/min`), Compressor Speed/Load, Unit COPs, Water Pressure, Runtime Hours/Starts, and **Heat Pump Operating State** (e.g. Vaillant eBUSd `Status01 pumpstate`) so GridIQ shows live **Hot Water** (`hwc` / `water`), **Heating**, **Cooling**, and **Defrost** cycles accurately.
- **Solar Diverter (Eddi) Export Guard:** Map your Eddi **Power Sensor**, **Control / Operating Mode Entity** (`select.myenergi_eddi_*_operating_mode`), and optional **Text Status Sensor** (`sensor.myenergi_eddi_*_status`). Enabling **Diverter Export Guard** in the Thermal card's **Controls → Hot Water & Solar Diverter** accordion switches the Eddi to `Stopped` during paid export so 1.0 COP immersion never undercuts your higher-COP heat pump, while leaving manual wall-unit boosts untouched.

### 2.4 EV Charging & Vehicles (Optional)
- **EV Charger Backend:** **Victron EVCS**, **Generic Home Assistant EV Charger**, or **Advisory / Monitor-Only**.
- **Victron EVCS Setup Tips (Important):**
  - **Current Limit Entity:** Ensure **EV Charger Current Limit Entity** is mapped to your EVCS's live setpoint entity (e.g. `number.<name>_charge_current_setpoint` / `set_current`), **not** the static hardware ceiling (`max_charging_current`). GridIQ auto-discovery excludes `max_charging_current` automatically.
  - **Disable Hardware AutoStart:** In **VictronConnect** or the **Victron EVCS web interface → Charging settings**, set **EV Charger autostart** to **Disabled**. This prevents the wallbox from briefly pulling full current (e.g. `22 kW`) on plug-in before Home Assistant can pause it outside off-peak or smart slots.
- **Expandable Multi-Vehicle Fleet (2, 3, 4+ Vehicles + Guest) & EV-Only Mode:** Configure EV1 and EV2, and tick **Add another EV after saving (EV3, EV4, …)** to add as many extra vehicles as your household owns—each gets its own Target SoC slider, auto-detection, override option, and 3D EV card model match. You can also run GridIQ in **EV-Only** mode by unticking Battery/Inverter, Solar PV, and Heat Pump on Page 1. Supported makes: Select **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, **MINI / BMW (CarData — BavarianData / BimmerData)**, **Audi (Audi Connect — Auto-Detected)**, **Škoda (Official Škoda / MySkoda — Auto-Detected)**, or **Generic EV (Any Home Assistant Vehicle)**, choose **Supplier Smart-Managed** vs. **GridIQ Smart-Managed**, and map Plugged-In, Battery SoC, Location Tracker (geofence away-veto), per-vehicle Max Amps, and optional Wake/Refresh buttons.
- **MINI / BMW CarData Notes:** BMW Group replaced the legacy ConnectedDrive polling API with **BMW CarData** (a live MQTT sensor stream + 50-request/day REST fallback). GridIQ auto-discovers vehicle entities from Marketplace CarData integrations (**BavarianData** `bavariandata`, **BimmerData Streamline** `cardata` / `bmw_cardata`, plus legacy `bmw_connected_drive`) while automatically ignoring account-only hub devices (`stream_connection_status`, `api_quota`). Because CarData is read-only, GridIQ disables vehicle wake commands (`supports_wake=False`), drives charging purely through your wallbox, and defaults the profile to `32 A` so `7.4 kW` single-phase MINIs are not throttled while `11 kW` 3-phase vehicles self-limit naturally.

---

- **Ohme EV Charger (`ohme` — Official Core HA Integration):** Auto-detected support for **Ohme Home Pro, Home, Go, and ePod**. Auto-discovers `sensor.*_power`, `sensor.*_status`, and `select.*_charge_mode`, starting/pausing GridIQ-managed sessions via `Max charge` / `Paused` while preserving `Smart charge` when a vehicle is set to **Supplier Smart-Managed** mode (e.g. Intelligent Octopus Go).

## 3. Adding the Lovelace Dashboard Cards

### One-Click GridIQ Dashboard & Community Sections
On **Home Assistant `2026.5+`**, open **Settings → Dashboards → Add dashboard → Community dashboards** and select **GridIQ Energy** (pre-filled with the **`gridiq:logo`** sidebar icon (plus matching **`EN` / `HP` / `EV`** monogram badges across the top tabs and card headers, alongside custom **`All-in-One`**, **`Wall Tablet`**, and **`At a Glance`** badge icons), a **Dashboard Theme** dropdown for any installed Home Assistant theme such as **Google Dark Theme**, and a **Tabs & Order** editor with checkboxes plus **↑ / ↓** arrows to toggle and reorder **Overview**, **Heat Pump**, **EV Charging**, **All-in-One Board (3-Column Full View)**, **Wall Tablet (Kiosk)**, and **At a Glance** tabs — whichever enabled tab sits first becomes the landing page). GridIQ adapts the generated tabs automatically to your enabled hardware modules.

On **Home Assistant `2026.11+`**, you can also add compact **GridIQ** blocks inside any **Sections** view under **Create section → Automatic section → Community sections**: **GridIQ Energy Summary**, **GridIQ Heat Pump & Advisor**, and **GridIQ EV & Smart Slots** (each with live previews and a simple heading/toggle editor, using only built-in Home Assistant tiles).

### Standalone Custom Cards
GridIQ also keeps all eleven auto-registered custom cards in **+ Add Card**—no manual Lovelace resource entry is required. Add a Manual card to any dashboard:

```yaml
type: custom:gridiq-card
title: GridIQ Energy
# Optional view & wall-tablet overrides (header toggles persist per device in localStorage):
# default_live_view: visual   # visual (default) | classic
# visual_layout: auto         # auto (default) | boxed | onhw
# fit_viewport: auto          # auto (default) | true | false (fills viewport height on Panel views)
# kiosk_mode: false           # true hides header/tabs, maximizes 3D house & locks out accidental taps
```

```yaml
type: custom:gridiq-ev-card
title: GridIQ EV
```

```yaml
type: custom:gridiq-thermal-card
title: GridIQ Thermal
```

### Wall-Tablet Kiosk Cards (Single & Combined)
All three cards support `kiosk_mode: true`, and Home Assistant's **+ Add Card** picker includes **8 ready-to-use Kiosk cards** with headers, tabs, and controls hidden for clean wall displays:
- **Single-panel Kiosk:** `custom:gridiq-kiosk-energy-card`, `custom:gridiq-kiosk-thermal-card`, `custom:gridiq-kiosk-ev-card`
- **Combined 2-panel Kiosk:** `custom:gridiq-kiosk-energy-ev-card`, `custom:gridiq-kiosk-energy-thermal-card`, `custom:gridiq-kiosk-thermal-ev-card`
- **Simple Mobile Energy Card:** `custom:gridiq-compact-card` (Energy-only compact phone view with 2-tap **Backup mode**, **Away mode**, **Pause control**, and **Safe mode** pills, **System / Adapter Health** default Tile #4 selectable in the visual editor, `6.7p/kWh` rate formatting, and circular SoC ring)
- **Full 3-panel Kiosk:** `custom:gridiq-kiosk-all-card` (headerless Energy + Heat Pump + EV side by side)
- **Interactive 3-panel Board:** `custom:gridiq-all-card` (full interactive Energy, Heat Pump, and EV cards side by side with all headers, tabs, room temps, hydraulics, controls, and schedules visible)
- **Custom Multi-Module Kiosk:** `custom:gridiq-kiosk-card` with `modules: [energy, thermal, ev]`, `visual_layout: boxed | onhw`, and optional `columns: 1–3`

When multiple panels sit side by side in a combined Kiosk card, GridIQ automatically aligns all 3D stages in a matching 4:3 stacked layout and hides duplicate Heat Pump and EV summary boxes on the Energy panel so every metric appears once.

![GridIQ Multi-Panel Wall-Tablet Kiosk Display](images/kiosk-wallboard.png)

[↑ Back to contents](#contents)

---

## 4. Understanding the Energy Controller (`custom:gridiq-card`)

### 4.1 Live Tab (`Visual` Default & `Classic` Switcher)
The **Live** tab opens to the **Visual (3D Isometric Home View)** by default, with a one-tap **`Visual | Classic`** switcher and a **`⊞ Auto / Boxed / On-HW`** layout toggle in the header (persisted per device in `localStorage`, or configured via `default_live_view` and `visual_layout` in YAML):

- **Visual Mode (Default — 4 Bundled 3D WebP Layers):**
  - Renders your home from 4 lightweight bundled WebP assets (`home-base.webp`, `home-solar.webp`, `home-ev.webp`, `home-hp.webp`, served from `/gridiq/assets/` with synchronized cache-busting) so disabled **Solar PV**, **EV + 3D Wallbox**, and **Heat Pump** hardware disappear cleanly with no black cutouts or cropped borders.
  - **Live Animations & Readings:** Animated flow conduits scale speed and direction with live kW; the **3D wall battery** shows live SoC plus a white **48h DP Plan Target** tick; the **EV Wallbox LED** reflects charging, PhaseAssist throttling, or waiting/interlock state; the **Heat Pump fan** spins at power-scaled RPM (pausing cleanly when idle); **Off-Grid Idle Mode** opens a purple grid breaker (`ISLANDED · 0 W`); and **PhaseAssist** highlights the inverter with a pulsing amber shield ring.
  - **Zero-Scroll Wide & Wall-Tablet Layouts (`fit_viewport` & `kiosk_mode`):** In **`Boxed`** mode on wide cards (`≥ 860 px`), proportional side columns (`clamp(228px, 21%, 320px)`) tuck **Smart Loads** (left) and **Heat Pump** (right) beside a zoomed, tightly framed 3D house (transforming the 4 WebP layers and SVG conduits together with zero drift). **`fit_viewport: auto`** measures remaining viewport height on Panel/top-of-page views so the whole dashboard fits in a single glance without scrolling. On wall tablets (e.g., **Fully Kiosk Browser**), setting **`kiosk_mode: true`** hides the card header/tabs, enforces viewport-fit, and disables tap-through navigation so passers-by cannot accidentally open Controls or trigger overrides. On tablets and unfolded foldables (`640–859 px`), **`Auto`** stays in **Boxed** mode (2-column grid beneath the house, stage capped to `min(360px, 42dvh)` so boxes clear bottom taskbars). On narrow phones (`< 640 px`), **`Auto`** switches to compact **On-Hardware** perimeter pills (with **Smart Loads** in the top-left corner), or merges all active boxes into a unified zero-gap 2-column grid if **Boxed** is chosen.
  - **Forecast Pace, Active Events & Tap-Through:** Shows inline Solar vs. Solcast-to-now deltas, `Load Pace` multiplier vs. your learned baseline, the white **Plan Target** marker, auto-hiding **Shadow Mode / Timed Override / Grid Flexibility (Octoplus & Axle)** banners (including the shrinkable **Opt-In Available** banner for manual Power Up / Happy Hour selection — see **Section 6**), the one-line **Latest Decision** peek bar (suppressing idle startup `EV: Disconnected` entries), and direct tap-through navigation to **Solar**, **Agenda**, **Rates**, and **Controls**.
- **Classic Mode (Original Cockpit):** Preserves the existing hero battery SoC gauge, dynamic reserve floor & simulated plan markers, performance shimmer tiles, net ledger KPI, and two-step inline **System Control Mode** buttons (**Auto**, **Charge**, **Export**, **Stop**).

![GridIQ 3D Isometric Home View — Boxed Desktop](images/visual-home-boxed.png)

![GridIQ 3D Isometric Home View — On-Hardware Compact](images/visual-home-onhw.png)

![GridIQ Classic Live Overview](images/dashboard-overview.png)

#### Shadow Mode (Read-Only Learning & Paper-Trading)
GridIQ includes a selectable **Shadow Mode** (`switch.gridiq_shadow_mode`, also available in **Controls → Master Control**) that runs the entire 48h DP optimizer, Agenda, Smart Load Forecaster, Solcast Damping, and Battery Learner with **zero inverter writes**—showing an indigo **Shadow Mode** banner on the **Live** and **Agenda** tabs with a live preview of what GridIQ *would* command:
- **Automatic 7-Day Onboarding Guard:** On brand-new installations with fewer than **7 completed days** of historical home usage (one full Mon–Sun week covering both Weekday and Weekend profiles), GridIQ automatically enforces Shadow Mode while it learns your home. Once Day 7 completes (or if you seed 7+ days via `gridiq.seed_models` / `gridiq.seed_load_profile`), GridIQ enables live control automatically.
- **Go Live Early (2-Step Confirm):** Experienced users or migrators who want immediate hardware control before Day 7 can tap **Go Live Early** directly on the Live Shadow Mode banner and confirm.
- **Safe Handback on Manual Shadow Mode:** Turning Shadow Mode ON manually from live control performs a single restore of your saved inverter baseline before halting further writes.

![GridIQ Shadow Mode Banner](images/shadow-mode.png)

#### Timed Plan Overrides & Quick Presets (Live & Agenda Tabs)
Available on both the **3D Visual** and **Classic** Live views (hidden automatically when `kiosk_mode: true`, with export presets hidden automatically in Off-Grid mode), a collapsible **`Quick Plan Overrides (Timed)`** drawer lets you apply timed presets in two taps. Every preset is stored in `.storage/gridiq_data` (`active_plan_override`) so it survives Home Assistant restarts, displays a live amber/cyan countdown banner with a one-tap **`Cancel Override`** button on both the **Live** and **Agenda** tabs, and automatically reverts to normal **`Auto`** optimization on expiry—without modifying any of your saved sliders or switches:

| Preset | Temporary Behaviour | Default Duration (Editable) |
|---|---|---|
| **⛈️ Storm / Backup Prep** | Forces grid charge up to Target SoC (`100%` default), holds an elevated Backup Reserve Floor (`80%` default), and pauses voluntary battery export (`0 kW`). | `12h` (`2h`, `6h`, `12h`, `Midnight`, `24h`) |
| **🏠 Guests / High-Load Day** | Multiplies residual household load forecast by **`1.25×` (+25%)** across the 48h DP solver, overnight planner, and dynamic reserve floor. | `Midnight (23:59)` (`2h`, `6h`, `12h`, `Midnight`, `24h`) |
| **✈️ Holiday / Away Mode** | Drops household load forecast to **`50%`**, shifts heat-pump targets by **`-4 °C`** (hard **`14 °C`** frost-protection floor), pauses DHW boosts, and keeps full export arbitrage active. | `3 Days` (`24h`, `3d`, `7d`, `14d`) |
| **🛡️ Hold Battery (No Export)** | Temporarily blocks voluntary battery export (`0 kW`) while keeping solar self-consumption and normal off-peak charging intact. | `6h` (`2h`, `6h`, `12h`, `Midnight`, `24h`) |
| **⚡ Timed Boost** | One-off timed grid **Charge to Target SoC** (export paused) or timed **Export down to Reserve Floor** (respecting EV export freeze & phase overload guards). | `2h` (`2h`, `6h`, `12h`, `Midnight`, `24h`) |

![GridIQ Timed Plan Overrides & Quick Presets](images/plan-overrides.png)

### 4.2 Agenda Tab
Switches between **Today**, **Tomorrow**, and **48h** views:
- **SoC & Export Trajectory Chart:** Plots planned vs. actual battery SoC and export power, with an auto-scaling right-hand kW axis matched to your configured **Max Battery Export Rate**.
- **Daily Energy Pace:** Compares cumulative actual vs. forecast household load (tracked against today's active Weekday/Weekend smart forecast), solar PV, and heat pump usage through the day.
- **Half-Hourly Action Table:** Click any row to inspect the exact tariff price, DP action (`📥` Charge, `📤` Export, `─` Hold), target SoC limit, and decision reason.
- **Grid Flexibility Event Panel:** Displays active, **joined** (`✓ Your Joined Sessions`), **available opt-in** (`Available to Opt In`), and opted-out/skipped sessions across a dynamic **`48h` / `7d`** horizon with one-tap **Join**, **5-minute cut-off `Opt Out`** / **`Restore`** buttons, baseline-adjusted £ profitability estimates, and distinct **`0.0p Happy Hour`** (cap shown once) vs. **`0.0p Power Up (Uncapped)`** labels.
- **In-App "Explain This Plan" Drawer (`Agenda` tab):** Ask plain-English questions about your 48-hour schedule directly inside the Energy card. Works out of the box on low-RAM hosts (like Home Assistant Blue or Raspberry Pi) using seven instant **Built-In Quick-Explain** buttons (including a read-only **Review my setup** configuration audit) with multi-turn follow-up chat (current action, why export stopped, next charge target, EV status, today's savings, and hardware warnings) with zero external setup. If you already connected **Google Gemini**, **OpenAI / ChatGPT**, **Anthropic Claude**, or a LAN **Ollama** / **`llama.cpp`** agent in Home Assistant, GridIQ automatically selects it for open-ended questions (with an optional browser microphone button and read-aloud toggle, plus whole-home voice through Home Assistant Assist).
- **Decision Timeline (24h — "Why Did GridIQ Do That?"):** Collapsible plain-English log of changes (up to 250 events over 24 hours) with category filter pills (**All**, **Inverter**, **EV**, **PhaseAssist**, **Thermal**, **Loads**), **Refresh**, and **Clear**. Suppresses idle startup `EV: Disconnected` noise and duplicate restart entries, while automatically flagging external EV stops (such as supplier smart-slot completion or vehicle charge limits) when power drops while the wallbox switch stays ON.

![GridIQ 24h Decision Timeline](images/decision-timeline.png)

![48h Cross-Day DP Foresight](images/dp-cross-day-foresight.png)

![GridIQ Agenda Schedule](images/agenda-schedule.png)

![Grid Flexibility & Octoplus Panel](images/flexibility-panel.png)

### 4.3 Rates Tab — Rate Curve & Collapsible Accordions
The **Rates** tab displays your active tariff pairing selector, DNO region badge, **Export / Import** and **Today / Tomorrow / 48h** toggles, 4 summary KPI tiles, and the **Rate Curve**, followed by two clean collapsible accordions:
1. **`What-If Scenario Sandbox & Strategy Optimizer`:** Houses the **48h What-If Sandbox**, **Auto-Optimize KPI**, and **12-Month ROI** suite (detailed in **Section 5**).
2. **`Half-Hourly Rate Schedule`:** Collapses the 48–96 half-hourly rate pills alongside the inline **Export**, **Peak Top-Up**, **Charge**, and **Source** legend under a live header summary pill (`48 slots · Best 23.05p @ 17:30`).

![GridIQ Rates Comparison](images/rates-curve.png)

#### Verified Savings & Daily Score Ledger (Rates Tab)
Inside the **Rates** tab, expand **Verified Savings & Daily Score Ledger** to track GridIQ's verified real-world performance (`sensor.gridiq_yesterday_optimization_score` and `sensor.gridiq_verified_30d_savings`):
- **Honest SoC-Normalized Counterfactuals:** At `00:01` each night, GridIQ replays yesterday's exact conserved device consumption (House + Heat Pump + EV — never buying energy for export) across like-for-like baselines: **Regional Standard Variable Flat Tariff** (live **Flexible Octopus** Direct Debit via Kraken with Ofgem price-cap fallback, **No Solar / No Battery** — 100% immune to Heat Pump/Cosy/IOG time-of-day load-shifting skew), **Basic Off-Peak Timer** (same solar, battery & active tariff with basic overnight charging and zero export arbitrage, isolating GridIQ's true DP brain gain), **Solar Self-Use**, and the **Perfect-Hindsight Oracle DP** — normalizing start-vs-end SoC across every scenario. The **Live tab Verified Savings tile** and `sensor.gridiq_verified_30d_savings` both show your rolling **30-Day GridIQ Gain vs Basic Off-Peak Timer (`VS TIMER · 30D`)** so the front page always matches the Rates tab (with Total Savings vs Standard Tariff preserved in the tile hover tooltip and sensor attributes, and any pre-upgrade legacy rows marked with `*`).
- **Dual Score & Regret Metric:** Shows both **Opportunity Capture % + Grade** (`A+`–`D`) and the exact **£ left on the table vs. Oracle** (with an automatic *"Why?"* tag highlighting *Spot On*, *Solar Forecast Miss*, *Unexpected Load Spike*, or *Manual / Timed Override*).
- **Shadow Mode Potential:** Days completed in read-only **Shadow Mode** are tracked separately without distorting your Live averages, displaying estimated **Shadow Potential (+£X.XX)** so new users see real savings before enabling live control.
- **30-Day Verified Tariff Switch Watchdog:** Scores your real metered half-hourly import/export slots across your configured comparison tariffs and only flags a switch opportunity once **14+ live days** show **≥ £10/month** savings.

![Verified Savings & Daily Score Ledger](images/savings-ledger.png)

### 4.4 Solar Tab — 3-Tab Solar Damping & Option B 3D Sky Obstruction Map
- **Sky-Map-Driven Damping (Per-Cell Rolling History):** Each Azimuth × Elevation cell on the 3D Sky Obstruction Map stores up to `N` distinct visited days (controlled by your **Damping History (Days)** slider, default `10`), and GridIQ pulls today's 24 hourly damping factors straight from the matching 3D sky cells for both local forecast damping and Solcast API pushes.
The **Solar** tab displays your hourly Solcast forecast, the **Solar Forecast Estimate** selector (**`Auto (Risk-Blended)`**, **`P10`**, **`P50`**, **`P90`**), and a unified 3-tab **Solar Damping & Sky Map** card:
1. **`3D Sky Map` (Default Tab — Option B Azimuth × Elevation):**
   - Drag-to-orbit **`Sun Azimuth (60° E → 180° S → 300° W)` × `Sun Elevation (0° → 65°)` → `% of Forecast Reaching Panels`** 3D mesh powered by Home Assistant's built-in `sun.sun` coordinates (with analytical solar-geometry fallback) and backed by a persistent 84-cell (`7 × 12`) `solar_sky_grid`.
   - Seeds day-1 horizon obstructions from your existing 24-hour damping factors (clearing smoothly at higher spring/summer sun elevations), overlays **today's golden solar arc** with a glowing **live sun pin**, and transitions quads from dashed projected borders to solid white borders as real sun angles accumulate across seasons.
   - Automatically feeds your learned horizon shading into the **12-Month Annual ROI Simulator**.
2. **`Shading Profile` (2D):**
   - Defaults to a smart **`Daylight`** zoom window (`first solar hour − 1h` to `last solar hour + 1h`) with a **`Daylight` / `24h`** toggle.
   - Colour-codes sunlit hours by how much forecast sunlight gets through (**emerald/cyan** `≥ 95%`, **amber/gold** `60–94%`, **coral/red** `< 60%`), renders ghosted red shading-loss caps up to `100%`, overlays today's translucent **Solcast kW curve**, dims night hours, and marks the current hour with a dashed **`Now`** pin.
3. **`Recent Changes` (2D):**
   - Diverging percentage-point adjustment bars anchored flush to an explicit **`0%`** baseline with rounded `%` ticks and compact `+6.1%` / `-0.4%` labels from the latest tuning cycle.

- **Nighttime History Fill & `Advanced Damping Tuning` Accordion:** On startup and damping recalculations, GridIQ automatically fills in the 84-cell 3D sky grid from saved PV/Solcast history even when live `sun.sun` is below the horizon (avoiding `0/84 sky cells` without double-counting). Low-frequency damping sliders (**Damping History (Days)** and **Damping Step Speed**) sit tucked inside a collapsed **`Advanced Damping Tuning`** accordion directly beneath **Tune Solcast**.

![GridIQ 3D Sky Obstruction Map](images/solar-damping.png)

![GridIQ 2D Solar Shading Profile](images/solar-shading-profile.png)

#### String Doctor (Per-String Solar Learning & 3D Sky Map Switcher)
Alongside the whole-array **Solar Shading & 3D Sky Map** accordion on the **Learning** tab, **String Doctor (Per-String Solar)** learns an independent **48-cell sky-position profile** (`sun.sun` azimuth × elevation, `12°–68°`) and a **12-bin sibling-string ratio** (`60° E → 180° S → 300° W`) for each configured MPPT string (up to 8 strings). Switch between **`All Strings`** and any individual string pill inside the String Doctor accordion to orbit that string's own 3D sky profile and inspect its sibling ratio strip. Fault alerts pause automatically during low sun (`< 12°`), frost or snow risk (`< 1 °C`), negative prices, export curtailment, or inverter offline states, and send independent recovery updates through **Proactive Health Alerts**.

### 4.5 Controls Tab — Collapsible Accordions, Off-Peak Modes & Economics

The **Controls** tab places **`Inverter Grid & Reserve Override`** directly at the top for immediate manual safety access, followed by collapsible accordions — **`Dispatch & Strategy Controls`**, `Hardware & Limits` (including **PhaseAssist** and optional **Smart Loads** status), `Battery Health & Learning`, `Household Load Learning`, `Battery Economics`, `Grid Flexibility`, `Tariff Rate Source & Overrides`, and `System Actions & Adapter Health` — each displaying a live status pill while collapsed. The **Solar Forecast Estimate** dropdown lives exclusively on the **Solar** tab to avoid duplication.

![GridIQ Collapsible Controls & Master Control](images/controls-accordions.png)

![GridIQ Controls Tab](images/controls-tab.png)

| Control | Location & Range / Default | What It Controls |
|---|---|---|
| **Off-Peak Charge Mode** | **Master Control** (`Gentle (Spread)`, `Just-In-Time (Late Start)`, `Full Rate (Immediate)`) | Mutually-exclusive off-peak strategy. **Gentle (Spread)** ramps smoothly across the window to hit target **5 minutes before off-peak ends** (including alongside active 22 kW EVs). **Just-In-Time (Late Start)** holds current SoC On-Grid and starts charging at the latest safe moment to finish 5 minutes before window end. **Full Rate** charges immediately. A 1-hour hold is reserved only for **100% balance targets**. Free Energy / Power Up sessions and smart slots always charge immediately to `100%`. |
| **Solar Forecast Estimate** | **Master Control** (`Auto (Risk-Blended)`, `P10`, `P50`, `P90`) | Selects the Solcast confidence band feeding the 48h DP simulator, overnight planner, and dynamic reserve floor. |
| **Weekly 100% Balance** | **Master Control** (default `ON`) | Targets a Sunday off-peak `100%` cell-balance charge with a 1-hour absorption hold; automatically skipped if solar PV already reached `≥ 99.5%` within the past 6 days. |
| **Off-Grid Idle Mode** | **Master Control** (only shown if inverter supports islanding) | Islands off-grid (`0 W` import) during idle periods when battery is healthy and phase load is below `7 kW`, automatically reconnecting 90 seconds before any scheduled charge/export slot. |
| **Battery Size & End-of-Day Min SoC** | **Hardware & Limits** (`10–150 kWh` / `1–50%`, default `20%`) | Nominal pack capacity and hard reserve floor GridIQ protects at end of day and during exports. |
| **Max Grid Charge SoC** | **Hardware & Limits** (`80–100%`, default `95%`) | Normal grid-charge ceiling. Free sessions, negative/plunge prices (`≤ 0p`), and Weekly 100% Balance allow `100%` automatically. |
| **Max Charge / Export Rate** | **Hardware & Limits** (`1–30 kW` / `0–30 kW`, `0.1 kW` export step) | Asymmetric AC charge and DNO export limits (`0.0 kW` disables voluntary battery export). |
| **Free Energy Import Cap** | **Hardware & Limits** (`0–50 kWh`, `0.5 kWh` step) | Single shared grid import cap (house + EV combined) per hour for **Octopus Weekend Happy Hours** (e.g. `16.0 kWh/h`, scaling `2h → 32 kWh`) and generic free-energy calendars. **Automatically uncapped** during **Octopus Power Up** and **Axle VPP Import** sessions. Set to `0` for uncapped. |
| **Battery Wear Cost** | **Battery Economics** (`0–25 p/kWh`, default `2.0 p`) | Cycle degradation cost factored into arbitrage break-even hurdles. |
| **Full-Charge Penalty** | **Battery Economics** (`0.00–1.00 p/kWh/h`, default `Off`) | Virtual hourly penalty for holding energy above `min(90%, Max Grid Charge SoC)`. Trims time spent near full charge on flat spreads and delays discretionary charging; bypassed on Weekly 100% Balance and Power Up windows. Guide: `0.00` Off · `0.05–0.10p` LFP · `0.20–0.50p` NMC. |
| **Inverter AC↔DC & Battery DC Eff.** | **Battery Economics** (`0.80–1.00` / `0.50–1.00`, defaults `0.96` / `0.92`) | Split efficiencies so DC-coupled solar avoids double AC conversion losses while AC grid arbitrage models two-way inverter losses (~84.8% AC-to-AC default). |
| **Minimum Profit Margin** | **Battery Economics** (`0–50%`, default `10%`) | Extra spread hurdle required above break-even before cycling the battery for export arbitrage. |

[↑ Back to contents](#contents)

---

## 5. What-If Sandbox, Daily Auto-Optimizer & 12-Month Annual ROI

Inside **Rates → What-If Scenario Sandbox & Strategy Optimizer**, switch between three read-only planning modes without ever interrupting live dispatch:

### 5.1 Mode 1 — 48h What-If Scenario Sandbox (`SANDBOX — READ-ONLY`)
Runs completely in memory inside Home Assistant's executor thread with zero writes to live controls, storage, or hardware:
- **One-Tap Presets:** `Reset to Live`, `Double Battery`, `No Export (0 kW)`, `Cold Snap (−5°C)`, `Cloudy Day (50% PV)`, `65p Spike Replay`, and `EV +40 kWh`.
- **Three Parameter Sub-Tabs:**
  - **`Strategy (Safe)`:** Off-Peak Charge Mode, Solar Forecast Estimate, End-of-Day Min SoC, Max Grid Charge SoC, Full-Charge Penalty, Battery Wear Cost, Min Profit Margin, Load Forecast Scaling, Live Load Drift Cap, Daytime Peak Top-Up, Weekly 100% Balance, Smart Load Forecaster, and HP Battery Reserve.
  - **`Hardware & DNO` *(Hypothetical Only)*:** Battery Size, Max Charge Rate, Max Export Rate (DNO), Inverter AC↔DC Eff., Battery DC Eff., and Apply Learned Curves.
  - **`Tariff & Weather` *(Stress Only)*:** Full-catalog Tariff Pairing selector, Hypothetical Free Session (`None` / `1h Happy Hour 16 kWh Cap` / `2h Power Up Uncapped`), Solar Yield Scale (`0–200%`), Outdoor Temp Shift (`−10 °C` to `+10 °C`), Overnight EV Charge (`0–80 kWh`), and `65p` Agile Export Spike toggle.
- **Unified Output & Safe Apply:** Shows a plain-English **🧠 Brain** verdict (including Today + Tomorrow dates and whether tomorrow's rates are confirmed), 4 KPI tiles (**48h Net (Expected)**, **Cloudy-Day Risk (P10)**, **vs. No-Battery (48h)**, **Longevity (48h)** with hover tooltips), change chips, and a dual-overlay **48h SoC & Export Trajectory** chart. Clicking **Apply Strategy to Live** opens an inline confirmation explicitly listing every safe **`Setting: Old → New`** change alongside any **`Skipped hypothetical:`** overrides; a server-side allowlist (`SAFE_STRATEGY_META`) blocks physical hardware and DNO keys.

![GridIQ 48h What-If Sandbox](images/whatif-sandbox.png)

### 5.2 Mode 2 — Open-Loop Stress-Tested Daily Strategy Auto-Optimizer
Evaluates Today + Tomorrow together (48 hours) to find the optimal safe daily strategy for your chosen risk/profit balance:
- **2-Stage Coordinate-Descent Search:** Sweeps a 10-seed anchor portfolio followed by independent per-knob refinement across 6 safe tactical levers—**Max Grid Charge SoC** (`80–100%`), **End-of-Day Min SoC** (`10–30%`, always `≥ 10%`), **Solar Forecast Estimate** (`P10` / `Auto` / `P50` / `P90`), **Off-Peak Charge Mode** (`Gentle` / `Just-In-Time` / `Full`), **Daytime Peak Top-Up** (`ON`/`OFF`), and **Minimum Profit Margin** (`0–20%`)—while displaying a live **`% complete`** progress pill (`3% → 98% → 100%`).
- **Chemistry & Hardware Kept Untouched:** Your physical/DNO limits and battery-chemistry degradation settings (`high_soc_dwell_penalty`, `battery_wear_cost`, inverter/DC efficiencies) are never modified by the optimizer.
- **True Open-Loop P10 Cloud Stress Replay:** Freezes each candidate's committed 96-slot schedule and replays it open-loop (no hindsight re-charging) against both **Expected (`P50` solar + Smart Load)** and **Cloudy Stress (`P10` clouds + `+15%` load)** realities with terminal-SoC normalization.
- **Controls & Automation:** Adjust **`Strategy Risk-Profit Appetite`** (`0% Protective` · `50% Balanced` · `100% Profit-First`) and optionally enable **`Daily Auto-Optimize (16:15)`** (default `OFF` — runs automatically at `16:15` after next-day dynamic rates publish, with a `£0.08` buffer to avoid switching back and forth on tiny changes, and automatic skip if the dispatcher is paused). Uses the exact same unified **🧠 Brain** verdict, 4 KPI tiles, explicit **`Setting: Old → New`** confirmation, and **48h SoC & Export Trajectory** overlay as Mode 1.

![GridIQ Auto-Optimize KPI](images/whatif-auto-optimize.png)

### 5.3 Mode 3 — 12-Month Annual What-If & ROI Simulator
Inherits your current **What-If Sandbox** hardware, tariff, and strategy overrides and projects a full trailing 12-month year with live **`% complete`** progress updates:
- **Cached Historical Data (30-Day TTL):** Fetches hourly outdoor temperature, horizontal irradiance, and tilted irradiance from the free **Open-Meteo Archive** (`archive-api.open-meteo.com`, trailing ~5 days behind real time; falls back to a built-in latitude-based offline climate average). For dynamic Agile pairings, fetches and caches paginated regional half-hourly rates from Octopus's Kraken API (`api.oegb-kraken.energy`), falling back cleanly to your current tariff shape if unavailable.
- **Calibration & Physics Included:** Auto-calibrates effective PV kWp from stored Solcast/PV history, attenuates every hour through your **Option B 3D Sky Obstruction Map**, includes your calibrated **Heat Pump (HTC / $\gamma$ / EN 14511 COP) + daily DHW**, **Weekday/Weekend + HDD/CDD thermal residual load**, **Weekly EV Charge** (`0–250 kWh/wk`), and **seasonal battery cold-taper**.
- **Sampling Speed:** Defaults to **Fast (`48` stratified sample days · ~4s)**—selecting Sunny, Typical, Cold, and Weekend days per month weighted to exact calendar length (`365.0` days)—or switch to **Full Year (`365` days · ~25s)** for an exact day-by-day replay.
- **Four Energy-Conserving Counterfactuals:**
  1. **No PV / No Battery** *(unmanaged EV priced at peak-average import rate + standing charges)*.
  2. **PV Only** *(direct solar self-consumption + spill export, zero battery)*.
  3. **PV + Battery (Standard Timer)** *(2-day periodic steady-state off-peak timer charging with zero export arbitrage or solar-void avoidance, so leftover SoC carries over cleanly between days without phantom refill overbilling)*.
  4. **PV + Battery + GridIQ** *(full DP optimizer starting at `floor_kwh` with Day-1 $\Delta\text{SoC}$ terminal-value normalization)*.
- **True Solar Self-Consumption (`SC%`) & Self-Sufficiency (`SS%`):** Tracks direct solar served to load plus solar stored into battery headroom per slot, decoupling grid-to-grid arbitrage exports from solar self-consumption so `SC%` and `SS%` stay accurate even on heavy Agile Outgoing days.
- **Interactive Visualizations & Saved Runs:**
  - **`2D Monthly`:** Switch across **Bills (£)**, **Energy (kWh)**, **£/h**, **Surplus (kW)**, and **SoC%** monthly bar views.
  - **`3D Terrain`:** Drag-to-orbit **`Month (Jan → Dec)` × `Hour (00:00 → 23:00)`** mesh for **£/h**, **Surplus**, and **SoC%**.
  - **`Payback & Streams`:** Annual savings split into **Solar Self-Consumption**, **Off-Peak & HP/DHW Shift**, **EV Smart Charging**, and **Peak Export Arbitrage**, plus the 15-year cumulative cashflow curve (starting at Year 0 `-System Cost`, up to `£60,000`, coral below `£0`, emerald above `£0`, golden break-even pin, and translucent vertical **Annual Saving `£/yr` bars** plotted against a right-hand axis so yearly returns vs. degradation are immediately visible).
  - **Saved Run Comparison:** Pin up to **5 labeled annual runs** in persistent storage to compare hardware or tariff upgrades side-by-side.
- **Optional 1-Click Annual Sweeps:**
  - **`4-Season Playbook`:** Runs open-loop P10 optimization on Winter, Spring, Summer, and Autumn anchor days to generate a seasonal rulebook, quarterly uplift estimate, and two-step **`Apply <Current Season> Strategy to Live`** confirmation.
  - **`Tariff Tournament & Sizing`:** Ranks up to 6 regional UK tariff pairings against your exact home profile, sweeps **Battery Sizing Sweet-Spots** (`0.5×`, `1.0×`, `1.5×`, `2.0×` with marginal `£/kWh/yr` return), and evaluates **DNO Export Limits** (`3.68 kW` G98 vs. your current limit vs. `15 kW` / `30 kW` G99).

![GridIQ 12-Month Annual ROI — 2D Monthly](images/annual-roi-2d.png)

![GridIQ 12-Month Annual ROI — 3D Terrain](images/annual-roi-3d.png)

![GridIQ Payback & 4-Season Strategy Playbook](images/annual-payback-playbook-seasonal.png)

![GridIQ UK Tariff Tournament & Hardware Sizing](images/annual-payback-playbook-tariff-tournament.png)

### 5.4 Multi-Year Battery & Solar Panel Fade, Reality Band & Payback Assumptions
Because 15-year financial projections are sensitive to underlying assumptions, GridIQ models both battery and solar PV degradation transparently—weighted by your **actual simulated value-stream split** rather than assuming zero fade:

| Parameter / Formula | LFP Profile *(default when `Full-Charge Penalty < 0.18 p/kWh/h`)* | NMC Profile *(selected when `Full-Charge Penalty ≥ 0.18 p/kWh/h`)* | Notes |
|---|---|---|---|
| **Base Calendar Fade (`cal_fade`)** | `0.80% / yr` (`0.008`) | `1.40% / yr` (`0.014`) | Annual baseline SEI / calendar ageing. |
| **Cycle Fade (`cyc_fade`)** | `0.0035% / cycle` (`0.000035`) | `0.0090% / cycle` (`0.00009`) | Multiplied by simulated annual Equivalent Full Cycles (`cycles_yr`). |
| **High-SoC Dwell Multiplier** | `1 + min(0.5, (dwell_hrs / 8760) × 0.4)` | `1 + min(0.5, (dwell_hrs / 8760) × 1.2)` | Reflects accelerated calendar ageing from sitting above `90%` SoC. |
| **Combined Battery Fade (`annual_fade`)** | `min(4.5%, cal_fade × dwell_mult + cycles_yr × cyc_fade)` | `min(4.5%, cal_fade × dwell_mult + cycles_yr × cyc_fade)` | Capped at `4.5%/yr`; battery State of Health (`SoH`) floored at `65.0%`. |
| **Solar Panel Fade (`solar_fade_pct`)** | User slider (`0.0%–1.5%/yr`, default `0.5%/yr`) | User slider (`0.0%–1.5%/yr`, default `0.5%/yr`) | Applied to the simulated solar self-consumption share (`pv_soh` floored at `70.0%`; `92.5%` at Year 15 under `0.5%/yr`). |
| **Value-Stream Degradation Weighting** | `ev_share + solar_share × pv_soh(y) + batt_share × batt_soh(y)` | `ev_share + solar_share × pv_soh(y) + batt_share × batt_soh(y)` | Battery shift & arbitrage scale with `batt_soh`, solar self-consumption scales with `pv_soh`, and EV off-peak tariff savings stay non-degrading. |
| **Electricity Price Inflation** | User slider (`0%–10%/yr`, default `3.0%/yr`) | User slider (`0%–10%/yr`, default `3.0%/yr`) | Compounds savings annually by `(1 + inflation)^(y - 1)`. Setting to `0.0%` shows returns in real (today's-money) pounds. |
| **Reality Band (Forecast Haircut)** | User slider (`0%–20%`, default `8%`) | User slider (`0%–20%`, default `8%`) | Applies a conservative forecast-surprise haircut (`2 × haircut%` off GridIQ's bonus vs. Standard Timer) because annual replays have perfect hindsight of weather and Agile prices. |

> **Calibration Reference & Important Exclusions:**
> - **Worked Example (`£12,000` system, `£2,000/yr` Year-1 savings, `260 cycles/yr`, `1,200 hrs/yr` above 90% SoC, `3.0%/yr` inflation, `0.5%/yr` solar fade across a 25% solar / 65% battery / 10% EV split):** Under LFP constants (`0.008` calendar + `0.000035`/cycle), battery fade is **`1.75%/yr`**, yielding **`82.5%` Year-10 Battery SoH**, **`92.5%` Year-15 PV output**, and **`5.8 years` payback** (`£21,410` 15-year nominal net, vs. `£21,784` with `0.0%` solar fade). Under NMC constants (`0.014` calendar + `0.00009`/cycle), higher wear produces **`3.97%/yr` fade**, hitting the **`65.0%` SoH floor** by Year 10 with **`6.0 years` payback**. *(Early pre-release constants of `0.009` + `0.000075`/cycle overstated LFP wear at `71.0%` Year-10 SoH and were recalibrated to match published LFP field longevity.)*
> - **Nominal (Undiscounted) Cashflow:** The 15-year cumulative net figure is **nominal (undiscounted)** and does **not** include capital discount rates, financing interest, or mid-life inverter replacement costs (typically Year 10–15). Treat it as a structured comparison tool rather than formal financial advice.

[↑ Back to contents](#contents)

---

## 6. Grid Flexibility, VPP & Smart Event Alerts (Octoplus, EDF Power Perks & Axle Energy)

Under **Controls → Grid Flexibility** (and the **Agenda** event strip):

- **Automatic Happy Hour vs. Power Up Handling:**
  - **Octopus Weekend Happy Hour** (`WEEKEND_HAPPY_HOUR`, calendar title hints, or Sat/Sun joined sessions with `code: null`): Credits all import up to `16 kWh/h` with no baseline deduction. GridIQ paces your battery + EV combined import to stay cleanly under your **Free Energy Import Cap** (scaling automatically for consecutive multi-hour bookings).
  - **Octopus Power Up (`TURN_UP`):** Credits extra import above your baseline with Octopoints. GridIQ automatically bypasses the `16 kWh` Happy Hour cap and charges battery + EV uncapped to `100%`.
- **Octopus Rolling Baseline Ledger:** GridIQ records your actual 48 half-hour metered grid import/export slots on non-event days (tracking the last **10 weekdays** and **4 weekend days**) so every upcoming Power Down and Power Up event shows realistic baseline-adjusted net shift kWh, estimated £ reward, and **Happy Hour token eligibility** (`≥ 0.1 kWh` net shift on weekday Power Downs).
- **Auto-Join Power Down & Manual Power Up / Happy Hour Opt-In:** Toggle **Auto-Join Octoplus Power Down** ON to enroll automatically in eligible paid **Power Down** sessions (skipping 0-point events). **Power Up** and **Weekend Happy Hour** sessions always require **manual opt-in** so credits/tokens are never spent automatically — whenever new opt-in options open (up to 7 days ahead), GridIQ displays a front-page **Opt-In Available** banner (with a **`Hide` / `Show`** shrink toggle that remembers your preference per slot set and automatically re-expands when new slots arrive) that opens **Agenda → Grid Flexibility** (or an **in-place modal overlay** in `kiosk_mode: true` so wall tablets never need hidden navigation tabs). Joined sessions stay visible up to 7 days ahead with a green **`✓ Joined`** badge, grouped above available slots, persisted across restarts, and expose **`Opt Out`** until **5 minutes before start** (calling a remote cancel service when exposed by `octopus_energy`, or opting out locally inside GridIQ immediately while reminding you to tap *"I've changed my mind"* in the Octopus app to refund tokens).

![Octopus Manual Opt-In Banner — Live Tab Token Protection](images/octopus-opt-in-banner.png)

*The shrinkable Live tab **Opt-In Available** banner (shown above) keeps banked Happy Hour tokens safe from auto-enrollment and opens **Agenda → Grid Flexibility** — or an in-place modal overlay when `kiosk_mode: true` is active.*

![Grid Flexibility & Octoplus Panel — Joined & Opt-In Groups](images/flexibility-panel.png)

- **EDF Energy Power Perks (`edfenergy_uk`):** Free electricity sessions published via `stevekirtley/HomeAssistant-EDFEnergy` appear automatically inside the Agenda tab's **Grid Flexibility (EDF Power Perks)** panel and trigger uncapped `0.0p` charging in the 48h DP optimizer and dispatcher.
- **Opt-In Selective Mobile & HA Event Reminders:** Disabled by default so GridIQ never spams phones or tablets uninvited. To turn them on, open **Configure → Tariffs & Forecasts**, toggle **Enable Grid Flexibility Event Notifications** ON, submit, and pick only the exact Companion App phone(s)/tablet(s), HA `2026.5+` Notify entities/groups, or built-in HA Notifications Panel you want alerted (plus your preferred lead time). You can also mute/unmute quickly anytime with `switch.gridiq_flex_event_notifications` or turn the toggle back OFF in Configure:
  1. **Early Heads-Up:** Sent once when a new Power Up, EDF Power Perks, Power Down, or Axle VPP session is discovered (held until `07:00` during `22:30–07:00` quiet hours unless starting within 2 hours) so you can plan laundry/dishwasher runs.
  2. **Pre-Event Reminder (`T − 30 min` default):** Replaces the earlier heads-up notification using the same mobile `tag` (no lock-screen clutter) with tailored appliance advice (run heavy loads for Power Up / Power Perks; hold off ovens/dryers during Power Down / VPP export). Use **Test Alert** inside the Agenda tab's Grid Flexibility drawer to verify delivery immediately.
- **Axle Energy VPP:** When enabled in Configure, polls Axle every 10 minutes (plus optional HA event fallback). In **Events Only** mode, GridIQ yields inverter control during active Axle windows and mutes conflict alarms.

[↑ Back to contents](#contents)

---

## 7. Smart Household Load Learning & 3D Load Surface

Under **Controls → Household Load Learning**, GridIQ models your **residual household base load**—after automatically subtracting EV charging, heat pump demand, and solar immersion diverter power—so every planning engine (`simulator`, `overnight_planner`, `dispatcher`, and `annual_simulator`) forecasts accurately across weekdays, weekends, holidays, and weather swings without double-counting:

![GridIQ 3D Household Load Surface](images/load-learning-3d.png)

- **35-Day Weekday / Weekend Split:** Maintains 35 rolling days of hourly residual load, outdoor temperature, and day type with a **14-day exponential recency half-life** and **symmetric outlier rejection** (trimming both away-from-home days and single-day dinner-party spikes).
- **Automatic Bank Holiday Detection:** If you install Home Assistant's built-in **Workday** integration (with a `days_offset: 0` sensor for today and optionally `days_offset: 1` for tomorrow), GridIQ automatically maps non-working weekdays onto your **Weekend** profile with no extra configuration.
- **Residual HDD/CDD Thermal Scaling:** Fits constrained piecewise Heating (`< 15.5 °C`) and Cooling (`> 22.0 °C`) slopes per time-of-day band (**Overnight**, **Daytime**, **Evening**). Automatically gates to `Flat` when temperature span or correlation is weak—so heat-pump homes never double-count space heating while homes with secondary electric heating or AC automatically adapt.
- **Bounded Live Intraday Drift:** Once `≥ 3` hours of today have completed, compares actual vs. expected load and applies a bounded multiplier (clamped to `±Live Load Drift Cap`) that linearly decays back to `1.00×` over 8 hours without distorting tomorrow's forecast.
- **Interactive 3D Load Surface & 2D Curves:**
  - **3D Surface (`Hour 00–23` × `Outdoor Temp <0° → ≥20°C` → `Load kW`):** Drag the mesh to orbit, switch between **Weekday** and **Weekend** surfaces, or click **Reset**. Solid white borders denote observed `(temp, hour)` quads; dashed borders denote estimated cells filled in from nearby measurements; the glowing amber pin marks your current hour, outdoor temperature, and predicted kW.
  - **2D Curves:** Overlays **Weekday** (cyan), **Weekend** (violet), **Today's Active Forecast** (amber dashed), and **Today's Actuals** (green hourly bars).
- **Controls Inside the Accordion:**
  - **Smart Load Forecaster** (Switch, default `ON` — switch OFF for preview / read-only mode using the legacy flat rolling average).
  - **Load Forecast Scaling** (`80%–130%`, step `5%`, default `100%` — apply a manual buffer or away-mode reduction without altering learned history).
  - **Live Load Drift Cap** (`0%–40%`, step `5%`, default `25%` — set to `0%` to disable intraday drift).

![GridIQ 2D Household Load Curves](images/load-learning-2d.png)

[↑ Back to contents](#contents)

---

## 8. Battery Health, 7×6 Rate Curves & Pack Thermal Learner

Under **Controls → Battery Health & Learning**, GridIQ displays summary tiles for **Learned Usable Capacity**, **Learned Round-Trip Efficiency**, and the **Apply Learned Battery Stats** toggle (off = preview / read-only; on = feeds learned capacity, split efficiencies, and 7×6 curves into the planner and 48h DP solver), followed by the **Battery Learning Logbook & 3D Rate Curves** drawer:

![GridIQ 3D Battery Rate Surface](images/battery-learning-3d.png)

### 8.1 Rate Surface (3D Mesh & 2D Heatmap)
- **7 SoC × 6 Temp Grid:** Captures both high-SoC absorption taper (`85–90%`, `90–95%`, `95–100%`) and cold-temperature BMS throttling (`<0 °C` LFP charge cutoff through `≥20 °C`).
- **Interactive Controls:** Switch between **Charge Curve** and **Discharge Curve**, toggle **3D Surface** (drag to orbit, click **Reset**) vs. **2D Heatmap** (exact kW values and sample counts per cell).
- **Bias-Free Learning:** Throttled gentle off-peak charging never drags down your learned charge ceiling. If BMS CCL/DCL limits are mapped, GridIQ records true BMS limits continuously (even while idle, including `0 A` freeze cutoffs).

![GridIQ 2D Rate Heatmap & Thermal Model](images/battery-learning-heatmap.png)

### 8.2 Thermal Model, Capacity & RTE Tabs
- **Thermal Model:** Passively fits enclosure coupling ($c_0, c_{\text{out}}$), cooling time constant ($\tau_{\text{batt}}$), and Joule self-heating ($k_{\text{heat}}$, active after `≥ 3` confirmed runs at `0.85×` conservative scaling) for conditional **2-pass winter DP refinement**.
- **Capacity & RTE Logbooks:** Record contiguous `≥ 25%` SoC capacity runs (rejecting `±15%` outliers) and closed-loop `≥ 25%` RTE cycles decomposed into **AC RTE %**, **Battery DC RTE %**, and **Inverter Leg Efficiency %**.

[↑ Back to contents](#contents)

---

## 9. Thermal & Heat Pump Card (`custom:gridiq-thermal-card`)

- **3D Visual Heat Pump View (`Visual | Classic` + `Auto / Boxed / On-HW`) & Native Light/Dark Themes:** Displays a dark matte-slate 3D outdoor monobloc heat pump (spinning fan recessed inside the grille), separated underfloor-heating and hot-water flow pipes, an optional **Hot Water Cylinder** overlay (`thermal-dhw.webp`) with a live vertical temperature bar, and an optional **Solar Diverter / Immersion** overlay (`thermal-immersion.webp`). Automatically stacks the 3D scene above a 2×2 detail grid on standard Home Assistant columns, organizes **Calibration** into 4 collapsible accordions, and adapts natively to both **Light** and **Dark** Home Assistant themes across all GridIQ cards.
- **48-Hour Horizon, Passive Background Thermal Learner & Rolling SPF:** Extends heat pump demand forecasting to **48 hours** (feeding Day 2 straight into the 48h battery optimizer) and passively learns your house heat loss (`HTC`), thermal mass (`tau`), solar gain (`gamma`), emitter output (`k_emit`), and emitter lag (`deadtime`) in the background — even while your heat pump stays on its OEM controller. Includes a **5.0 °C indoor–outdoor temperature gap gate**, **energy-balance validation** (rejecting impossible COP reads and defrost reversals), automatic **Open Window / DHW / Defrost / Wood Burner** pauses, **Today / 7-Day / 30-Day / Seasonal SPF** tracking (Space vs. DHW split), optional **A–G Insulation Rating** (from heated floor area), **Tariff Pre-Heat & Peak Coast**, a **Forecast-vs-Actual Accuracy Chart**, **14-day HA History Scan**, and one-tap **Pause / Reset** controls.

- **Live Tab:** Opens to the 3D isometric heat pump and hot water cylinder view (`Visual | Classic` + `Auto / Boxed / On-HW`) with live spinning fan, underfloor heating glow, and automatic **Hot Water** (`hwc` / `water`) cylinder pipe animation. Shows live flow/return temperatures, flow rate, compressor load/speed, room temperatures, and unit health pills.
- **Prediction Tab:** Interactive **24h / 48h** forecast charts comparing predicted indoor/outdoor temperatures, electricity demand, and heat output, plus quick **Predict HP** and **Optimize DHW** refresh buttons.
- **Settings Tab:** Top-level **Heat Pump Control Mode** card (**Shadow / Autonomous (Read-Only)** vs. **GridIQ Control** with inline confirmation and automatic baseline restore), plus collapsible accordions for **Space Heating & Weather Curve** (with **Auto-Sync Settings from Heat Pump** reading live eBUS curve, summer cutoff, and room targets read-only), **Hot Water (DHW) & Solar Diverter** (showing the simulated DHW time, **Learned Pattern** split by Weekdays vs. Weekends, read-only eBUS target temperature, and **Diverter Export Guard**), and **Heat Pump Profile & Battery Reserve**.
- **Learning Tab:** Plain-English Passive Learner progress bar and a 2×4 grid clearly tagged **Learned** (Heat Loss, Thermal Mass, Emitter Output, Emitter Lag, Solar Gain — plus a **DHW Tank Factor** pill that automatically accounts for hot water cylinder stratification) vs. **Measured** (Today/7d/Seasonal SPF, Space vs. DHW SPF, and Forecast Accuracy). When live heat output sensors are mapped, a collapsible **Real-World Space COP Map (3D / 2D)** shows your measured efficiency against the manufacturer curve across outdoor and flow temperatures.

![GridIQ Thermal Card](images/thermal-card.png)

On the **Learning** tab, GridIQ also includes a passive **Hot Water Tank Standing Loss & Insulation** learner that observes quiet overnight cylinder cooling (`00:00–06:00`, at least 45 minutes after a hot water reheat, skipping tap/shower drops steeper than `1.0 °C` per 30 minutes) to estimate your cylinder's real heat-loss rate (`W/°C` and `kWh/24h`), **ErP Band (`A+`–`E`)**, and daily standing cost.

![GridIQ Thermal Card — Learning Tab](images/thermal-learning.png)

[↑ Back to contents](#contents)

---

## 10. EV Charging Card (`custom:gridiq-ev-card`)

- **4-Tab Layout (`Live | Fleet | Learning | Settings`):** Aligns with the Energy and Thermal cards—**Live** shows the 3D bay(s), bay summary cards, and 24-hour schedule; **Fleet** manages vehicle profiles, Ready-By targets, and Guest plans; **Learning** hosts the interactive 3D/2D `5×5` charging efficiency map and calibration controls; and **Settings** holds per-charger Mode & Override grids, Dual-Wallbox Priority, automation toggles, limits, commissioning, and adapter logs.
- **Single & Twin-Bay 3D Isometric EV Scenes (`Visual | Classic` + `Auto / Boxed / On-HW`):** Supports both single-charger installs and **Dual EV Wallboxes** (with a custom outdoor twin-bay driveway scene, calibrated per-model cutouts for **Porsche Taycan**, **Tesla Model 3**, **MINI Cooper Electric**, and **Standard EV**, live LED rings, and animated port-matched charging cables). Configure vehicles under **Configure → EVs** and chargers under **Configure → Wallboxes**.

### 3D EV Artwork — Exact Vehicle Name Keywords

GridIQ automatically selects the matching 3D car cutout (on both **`custom:gridiq-ev-card`** and the **Simple Energy Card** EV row) from either your **Vehicle Integration Adapter** or the **Vehicle Name** you enter under **Configure → EVs**. Matching is **case-insensitive** — include any keyword below in your vehicle's name to display that model:

| Car Artwork Displayed | Exact Text to Include in Vehicle Name *(case-insensitive)* | Auto-Matched Vehicle Adapter | Charge Port |
| :--- | :--- | :--- | :--- |
| **Porsche Taycan** (`ev-car-taycan.webp`) | `taycan` or `porsche` *(e.g. "Porsche Taycan", "Taycan 4S")* | `Porsche` (`porsche`) | Front-Right |
| **Tesla Model Y** (`ev-car-modely.webp`) | `model y` or `modely` *(e.g. "Tesla Model Y", "Model Y LR")* | *(matched via name before Tesla Model 3)* | Rear-Left |
| **Tesla Model 3** (`ev-car-model3.webp`) | `model 3`, `model3`, or `tesla` *(e.g. "Tesla Model 3", "Model 3 LR")* | `Tesla` (`tesla`) | Rear-Left |
| **MINI Cooper Electric** (`ev-car-mini.webp`) | `mini` or `cooper` *(e.g. "MINI Cooper SE", "Mini Electric")* | `MINI / BMW` (`mini_bmw`, when name does **not** contain `bmw`) | Rear-Right |
| **Volkswagen ID.4** (`ev-car-id4.webp`) | `id.4`, `id4`, `id 4`, `id.3`, `id3`, `id.5`, or `volkswagen` | `Volkswagen` (`vw_id`) | Rear-Right |
| **Kia EV6** (`ev-car-ev6.webp`) | `ev6`, `ev 6`, or `kia` *(e.g. "Kia EV6 GT-Line")* | `Kia / Hyundai / Genesis` (`kia_hyundai`) | Rear-Right |
| **Hyundai IONIQ 5** (`ev-car-ioniq5.webp`) | `ioniq 5`, `ioniq5`, `ionic 5`, `ionic5`, or `hyundai` | *(matched via name on `kia_hyundai`)* | Rear-Right |
| **MG4 EV** (`ev-car-mg4.webp`) | `mg4` or `mg 4` *(e.g. "MG4 Trophy")* | `MG / SAIC` (`mg_saic`) | Rear-Left |
| **Polestar 2** (`ev-car-polestar2.webp`) | `polestar` *(e.g. "Polestar 2 Long Range")* | `Polestar` (`polestar`) | Rear-Left |
| **Volvo EX30** (`ev-car-ex30.webp`) | `ex30`, `ex 30`, or `volvo` *(e.g. "Volvo EX30 Ultra")* | `Volvo` (`volvo`) | Rear-Left |
| **Renault 5 E-Tech** (`ev-car-renault5.webp`) | `renault 5`, `renault5`, `r5`, or `renault` | `Renault` (`renault`) | Rear-Left |
| **Standard EV** (`ev-car-default.webp`) | Automatic default for all other names — or include `guest` / `unknown` | `Audi`, `Škoda`, `Generic EV`, `mini_bmw` with `bmw` | Rear-Left |

> **Tip:** As new vehicle artwork models are added in upcoming releases, they will be listed in this same table so you always know the exact keyword to use. Naming a vehicle `"Guest EV"` always uses the clean neutral Standard EV silhouette.
- **Dual EV Coordination & `Separate Supply` Support:** Supports **`AC-Out / Inverter Output`**, **`AC-In / Grid Side`**, **`Grid Direct`**, and **`Separate Supply`** (independent meter and fuse—no cross-bay throttling or behind-the-meter solar sharing). On shared-supply twin installs, **PhaseAssist** balances amps per phase across both bays and **`1P → 3P` solar cascading** starts low-sun surplus on a 1-phase charger (`~1.38 kW`) before cascading overflow to 3-phase according to **`Dual EV Priority Mode`** (`Deadline First`, `Wallbox 01 First`, `Wallbox 02 First`, or `Balanced Split`).

- **Modes:** **Auto** (follows supplier smart slots, Free Energy / Power Up sessions, or off-peak windows), **Solar Excess** (modulates current from solar surplus once house battery exceeds your buffer SoC), **Boost Now**, and **Hold / Stop**.
- **Safety & Coordination Guards:**
  - Automatically freezes house battery grid export while an EV is actively charging (`≥ 0.5 kW`), while still allowing **Gentle Off-Peak Charging** on the home battery alongside active 3-phase EVs (ratcheting `ESS Min SoC` safely below live SoC and re-syncing within 15 seconds on `≥ 1.5 kW` EV power steps).
  - Enforces the shared **Free Energy Import Cap** (managed from the single slider in **GridIQ → Controls → Hardware & Limits**) during capped Weekend Happy Hours and displays a live **`Shared Free Energy Cap Reached`** banner when paused, while staying uncapped during Octopus Power Up sessions.
  - Immediately invokes the EV controller whenever the charger switch flips ON or EV power rises above `0.5 kW`, cutting off unauthorized hardware auto-starts outside approved windows.
  - Coordinates EV current dynamically through **PhaseAssist** (Tier 2), throttling or pausing charging if any electrical phase approaches your Main Fuse or optional Inline Pass-Through soft ceiling. The legacy `ev_phase_limit_kw` slider/entity was retired in `v0.8.0-beta.36` so **PhaseAssist** is the single per-phase overload controller. On **`custom:gridiq-ev-card`**, the **Settings** tab tucks **Charging Limits & Settings** (with a compact PhaseAssist ceiling status pill), **Actions & Commissioning Scorecard** (auto-expanding during live tests), and **Adapter Health & 24h Log** into clean collapsible accordions while keeping the live **PhaseAssist EV Throttling Active** alert banner on the Live tab.

![GridIQ EV Card Live](images/ev-card-live.png)

![GridIQ EV Fleet & Geofence](images/ev-card-fleet.png)

[↑ Back to contents](#contents)

---

## 10b. Guided 2-Minute Hardware Commissioning Test & Charge-Only Mode

- **Hardware Compatibility & Expected Tests:** See **[Hardware Setup, Capabilities & Quirks Guide](HARDWARE_GUIDE.md)** for the full per-brand capability & Commissioning test matrix (e.g. why Off-Grid Islanding only appears on Victron or Current Modulation is omitted on Ohme).
- **Separate `Test Inverter`, `Test EV Charger` & `Test Heat Pump` Runners:** Available right on the **Shadow Mode banner**, under **Settings → Master Control**, on **`custom:gridiq-ev-card`**, and on **`custom:gridiq-thermal-card` → Settings** (`Heat Pump & Diverter Commissioning Test` verifies telemetry, eBUSd circuit/setpoint write & immediate restore without short-cycling the compressor, `1× DHW` start & cancel, and optional Eddi/immersion start & cancel). Each runner builds its checklist dynamically from your adapter's capabilities (e.g. omitting Off-Grid Islanding on GoodWe/Sigenergy and omitting Current Modulation on Ohme).
- **Fail-Fast Safety & Measured Plain-English Evidence:** Every step records before/after live watt deltas (auto-clamped `1.5 kW` pulse, up to `25s` settle with early instant-pass) and immediately restores your pre-test baseline on any failure or after a 45-second backend watchdog. Failed steps halt immediately with a plain-English diagnosis (*e.g. inverted battery sign or Read-Only mode*) and offer **`Stop & Fix`**, **`Retry Step`**, or **`Override & Continue`**.
- **Persistent Ticked Scorecard & Drift Awareness:** Completed scorecards persist in `.storage/gridiq_data` and automatically show **`Hardware Changed — Re-Test Recommended`** if you later change adapters or remap control entities.
- **Charge-Only Mode (`select.gridiq_control_scope`):** Switch between **`Full Control (Charge & Export)`** and **`Charge-Only (No Forced Export)`** anytime (or use the one-tap **Go Live in Charge-Only Mode** bridge on the scorecard). Charge-Only zeroes forced export inside the 48h DP optimizer, scales down overnight charging to household/heat-pump demand only, and enforces a hard safety rule that downgrades any `FORCE_EXPORT` command to `SELF_USE`.

![GridIQ 2-Minute Hardware Commissioning Scorecard](images/commissioning-scorecard.png)

![GridIQ EV Charger Commissioning Scorecard](images/commissioning-ev-scorecard.png)

[↑ Back to contents](#contents)

---

## 10c. Off-Grid Solar + Generator Mode (Homes, Boats & Campervans)

GridIQ includes a dedicated **Off-Grid (Solar + Generator)** mode for remote homes and cabins, narrowboats, and campervans where there is no utility grid and no export. Instead of waiting for a fixed low-battery percentage and burning fuel right before sunrise, GridIQ uses your 48-hour solar forecast, learned daily usage, and battery charge-taper curve to decide *when* a generator run is needed and *how much* charge to put in.

### Enabling Off-Grid Mode & Choosing Your 3D Scene
1. Open **Settings → Devices & Services → GridIQ → Configure → Tariffs, Region & Forecasts**.
2. Set the top **Market / Supply Mode** dropdown to **Off-Grid (Solar + Generator)** and submit to reload the form.
3. All utility tariff, postcode, DNO, and export settings hide automatically, export is locked to `0 kW`, the **Rates** tab hides on the dashboard, and Solcast defaults to **Auto (Risk-Blended)** so overcast risk is factored in before quiet hours.
4. Pick your **Off-Grid Live View Scene** — each renders animated energy flows, a live battery gauge, and optional rooftop/external heat pump layers when enabled:
   - **Off-Grid Home / Cabin:** Your 3D house with a standby generator pad beside the inverter (`home-gen.webp`).
   - **Narrowboat / Marine:** 3D narrowboat with rooftop solar, cutaway battery & inverter, optional dark matte-slate rooftop heat pump, and stern generator (`boat-base.webp` + `boat-hp.webp`).
   - **Campervan / Motorhome:** 3D campervan with roof solar rack, side cutaway battery & inverter, optional rooftop heat pump, and rear generator (`campervan-base.webp` + `campervan-hp.webp`).

![GridIQ Off-Grid Home 3D Live View](images/visual-offgrid-home.png)

![GridIQ Off-Grid Narrowboat 3D Live View](images/visual-offgrid-boat.png)

![GridIQ Off-Grid Campervan 3D Live View](images/visual-offgrid-campervan.png)

### Generator Control Methods (No ESS Required)
Off-grid setups do not run grid-tied ESS, so GridIQ completely skips ESS grid setpoint and reserve registers (`Reg 2700` / `Reg 2901`) and controls the generator directly:
- **Victron GX / MQTT Manual Start Switch (Recommended):** Auto-detects the Cerbo GX **Generator Manual Start** switch. Your Cerbo GX keeps handling warm-up, cool-down, and its own hardware Low-SoC emergency auto-start as an independent backup.
- **Victron Direct Modbus TCP:** Writes `1` (Start) or `0` (Stop) directly to holding **Register `3500`** (Unit ID `100`).
- **Generic Home Assistant Switch:** Controls any `switch.*` or `input_boolean.*` entity (such as a Deye/Sunsynk `GEN` port, Shelly relay, or ESPHome dry contact) plus an optional **Generator AC Power** sensor (falling back to AC-In power if mapped).
- **Monitor Only:** Runs the full 48-hour forecast and generator schedule in read-only mode with zero switching.

### Weekday & Weekend Favourable Hours vs. Quiet Hours
- Set separate **Weekday Favourable Hours** (default `08:00–20:00`) and **Weekend Favourable Hours** (default `09:00–20:00`).
- Everything outside those windows is treated as **Quiet Hours**. If evening load looks tight, the 48-hour planner proactively schedules a top-up in the late afternoon *before* quiet hours start, charging only what is needed to last until tomorrow's solar ramps up.
- **Quiet-Hours Emergency Low-SoC Override:** Defaults to **`0%` (Off)** so a Victron Cerbo GX's built-in hardware Low-SoC rule owns true night-time emergencies. On generic-relay setups without a hardware GX failsafe, you can set a floor such as `12–15%`.

### Automated Bulk Cutoff, Short-Cycle Advisory & Engine Guardrails
- **Automated Bulk Cutoff (`Auto` Default):** Combines GridIQ's learned 7×6 `(SoC × Temperature)` charge-taper curve with tomorrow's solar forecast to shut the generator down before slow top-end absorption wastes fuel (and leaves battery headroom when strong sun is forecast tomorrow). You can also switch to a **Manual Bulk Cutoff SoC** ceiling (`50–100%`).
- **Start-Ownership Safety:** GridIQ only turns off runs *it* started. If you or the Cerbo GX started the generator manually, GridIQ displays **Running (Manual / External)** and never cuts the run short.
- **Minimum Run Time & Cooldown:** Defaults to `45 min` minimum run and `30 min` off cooldown to prevent engine short-cycling.
- **Short-Cycle Warning for Smaller Banks:** Common on campervans and smaller boat banks — if your battery fills from reserve to bulk cutoff faster than your minimum run time on your generator, GridIQ stops cleanly at bulk cutoff instead of idling the generator lightly loaded and displays an amber **Generator Short-Cycle Advisory** on the **Live** and **Controls** tabs.
- **3-Minute Failed-Start Watchdog:** When a Generator Power (or AC-In) sensor is mapped and output stays below `0.3 kW` for **3 minutes** after a start command, GridIQ switches Start OFF, logs the fault in the **24h Decision Timeline**, fires a critical **Health Alert** (if enabled), and pauses automatic retries for **60 minutes** so an out-of-fuel or tripped generator never drains its starter battery.
- **Generator Overload Protection:** Uses your **Generator Rated Output (`kW`)** with **PhaseAssist** while the generator is running to shed configured **Smart Loads** and reduce EV charging amps if heavy appliances turn on.
- **Fuel & Runtime Ledger, Service Reminders, Summer Exercise & Co-Heating (Phase B):** Tracks Today, 30-Day, and Lifetime generator hours, starts, and load-scaled fuel litres/cost, triggers an amber **Controls** banner and **Health Alert** when your oil/service interval is reached (with a one-tap **Mark Service Done** reset), runs optional **Summer Exercise Runs** strictly inside Favourable Hours if the engine has sat idle, and optionally **co-heats** your mapped hot-water diverter or Smart Load immersion while the generator is warm and under 75% load.

![GridIQ Off-Grid Generator Controls & Guardrails](images/offgrid-controls.png)

[↑ Back to contents](#contents)

---

## 11. Safety Rules, Saved Settings & Baseline Protection

GridIQ is engineered so it never leaves your hardware or settings in an unexpected state:

1. **Read-Before-Write Minimum SoC:** GridIQ will not write Minimum SoC to any inverter until your pre-existing reserve has been read and saved. Your original reserve is never silently lowered below its pre-GridIQ value unless you explicitly adjust **End-of-Day Min SoC**.
2. **Two-Step Inline Confirmation:** Switching **System Control Mode** (`Auto` / `Charge` / `Export` / `Stop`), applying direct **Hardware Overrides** (`Inverter Grid Mode`, `Battery Min SoC`), or promoting What-If / Playbook strategies requires a second confirmation tap to prevent accidental changes.
3. **Server-Side What-If Allowlist:** Promoting settings from What-If Sandbox, Auto-Optimize KPI, or 4-Season Playbook passes through `SAFE_STRATEGY_META`, physically blocking hardware capacity, charge/export rate, DNO, and tariff-swap overrides from ever reaching live controls.
4. **Settings Saved Across Restarts:** All dashboard switches, sliders, and dropdowns save directly to `.storage/gridiq_data` (`persisted_controls`) on every change and restore from there first—protecting your configuration even if an integration setup error temporarily marks entities `unavailable`.
5. **Stop, Reload & Removal Protection:** GridIQ records each field's `last_written` value alongside its saved original. When restoring on **Stop**, reload, or removal, GridIQ waits up to 20 seconds (polling every second) for MQTT / polled Modbus readback confirmation, and before every retry (or after reload/re-enable/removal) compares the live value against both `original` and `last_written`: matching `original` clears, matching `last_written` rewrites `original`, `unavailable`/`unknown` stays pending, and any other value leaves your manual change untouched (such as an 80% storm-prep reserve or VE.Bus Off) and clears that field. Changing **Battery Minimum Reserve SoC** manually cancels the pending restore for `min_soc`, and manual grid-mode overrides cancel pending retry timers.
6. **Unavailable Sensor Guards & Startup Refresh:** If `battery_soc` is `unknown` or `unavailable`, the dispatcher pauses with zero inverter writes and triggers a one-time refresh as soon as a valid SoC comes online.
7. **Verified Heat Pump Restores:** Both Vaillant eBUSd and Generic HA heat pump adapters wait briefly for readback confirmation after restoring from MPC or calibration tests using tighter tolerances (`0.15°C` temp, `0.02` curve) and the same `original` / `last_written` 3-way check, without scheduling leftover retry timers during unload or removal.
8. **Adapter Health & 24h Conflict Monitor:** Every card includes a collapsible **Adapter Health** log flagging unexpected external writes or unverified hardware commands with one-click **Re-Apply** and **Dismiss**.

![Adapter Conflict Banner & 24h Log](images/adapter-conflict-banner.png)

- **Tier 2 Health Check, One-Click Debug Bundle & Share to GitHub (`diagnostics.py`):** Open **Controls → System Actions & Adapter Health** to run a read-only **Health Check** (verifying core sensor availability, live power-balance polarity sanity, dispatch readiness, adapter conflicts, tariff rates, HA 16 KB recorder attribute size check, and commissioning status), click **Download Debug Bundle** (also exposed natively in Home Assistant under **Settings → Devices & Services → GridIQ → ⋮ → Download diagnostics**), or click **Share to GitHub** to copy your redacted collapsible bundle and open a pre-filled post in the **GitHub Diagnostics** category. All API tokens, postcodes, and notification targets are automatically redacted before export, and GridIQ's automated GitHub triage bot replies within ~30 seconds with a full Health Check & offline replay summary.
- **Off-Grid Solar + Generator Mode (`engines/offgrid_generator.py`):** Select **`Off-Grid (Solar + Generator)`** under **Configure → Tariffs, Region & Forecasts** to hide utility tariff and export settings, choose your Live View 3D scene (**Off-Grid Home**, **Narrowboat**, or **Campervan**), set Weekday & Weekend Favourable Hours, and let GridIQ schedule bulk generator runs via Victron GX Manual Start, Victron Modbus Register `3500`, or any Home Assistant `switch.*` (bypassing grid-tied ESS registers). Automated bulk cutoff uses your learned battery charge-taper curve plus tomorrow's solar forecast, short-cycle risk surfaces a front-page warning when a small battery fills faster than your minimum run time, and a 3-minute start-fault watchdog locks out retries for 60 minutes if output stays below `0.3 kW`.
- **Solar Forecast Providers (`adapters/solar/`):** Select under **Configure → Tariffs, Region & Forecasts**. **Solcast** is strongly recommended for P10/P50/P90 confidence bands and two-way shading sync. **Open-Meteo Solar Forecast** (free, multi-plane, 15-min capable), **Forecast.Solar** (HA 2026.9+ `forecast_solar.get_forecast`), and **Generic / Custom** entities are also supported; GridIQ automatically hides unsupported UI controls (`Push Shading Factors to Solcast`, manual polling, P10/P90 selector), continues local 24h shading damping internally, and raises the Clear-Day PV Drop push-alert threshold to ≥`55%` (min `2.0 kWh` expected) when P10 bands are unavailable.
- **Monthly Capacity-Tariff Peak Shaving (Phase 3 — `engines/capacity_tariff.py`):** Opt-in (`OFF` by default, under **Configure → Tariffs, Region & Forecasts** for `Europe / International`) rolling 15-min / 60-min whole-home grid import peak tracker supporting Flanders `Capaciteitstarief` (Top-1, `2.5 kW` floor), Sweden `Effektavgift` (Top-3 distinct days + optional `0.5` night weight `22:00–06:00`), and Norway `Effektledd` tiers — feeding both a 48h DP peak-breach penalty (stretching overnight charging smoothly) and real-time PhaseAssist Tiers 1, 1.5, 2, and 3 peak shaving.
- **Native 15-Minute European 48h DP, Dispatcher, Billing & Agenda/Rates UI (Phase 2):** Automatically detects native 15-minute spot feeds (`96` slots/day → `192` slots over 48 hours, post-Oct-2025 EU SDAC MTU) on Nord Pool, EPEX Spot, ENTSO-e, and Tibber, running the 48h DP solver with finer battery-level steps (`state_step ≤ 0.25 kWh`), 15-minute pre-connect/dispatch windows, quarter-hourly spot billing, and native `:00 / :15 / :30 / :45` Rates & Agenda views — while keeping UK 30-minute (`96`-slot) installs untouched. **Solar Diverter / Eddi Power** has also been moved from Tariffs into **Heat Pump & Thermal Modeling** counting a shared CT clamp only once alongside PhaseAssist Smart Loads.
- **European / International Spot Markets & Multi-Currency Foundation (`currency.py`, `eu_spot_adapter.py`):** Choose **Europe / International** under **Configure → Tariffs, Region & Forecasts** to hide UK-only DNO/Postcode/Octopus fields, skip UK Kraken API calls, auto-detect Home Assistant's system currency (`EUR`, `SEK`, `NOK`, `DKK`, `PLN`, `CHF`, `AUD`, `USD`, or `GBP`), and auto-discover **Nord Pool**, **EPEX Spot**, **ENTSO-e**, or **Tibber** price feeds (15-min, 30-min, or 60-min schedules) with an optional wholesale retail overlay (VAT %, fixed import surcharge, export feed-in fee e.g. Dutch `terugleverkosten`, and 24-hour DSO transport fee schedule).
- **Negative-Export Protection, Taper-Aware Soak-Up & Opt-In Zero-Export PV Curtailment:** GridIQ's **Chronological Battery-Bounded Dynamic Reserve Floor** respects solar arrival timing and physical pack capacity, `overnight_planner.py` leaves midday solar headroom on negative-export days, **Smart Loads** use your learned 7×6 battery charge-taper surface + live BMS limits to soak up excess solar early, and opt-in **Zero-Export PV Curtailment** (under **Configure → Inverter, Battery & Grid**, `OFF` by default, threshold `0.0 p/kWh`) throttles excess PV at the inverter only when switching on or off while logging every `INVERTER` / `LOADS` change in the **24h Decision Timeline**.
- **DC-Coupled Solar Clipping Protection (Opt-In):** If your solar panels connect directly to your hybrid inverter's DC MPPTs and peak midday PV exceeds your AC inverter or DNO G98/G99 export limit (`Max Export Rate`), select **DC-Coupled Hybrid (Export-Capped)** under **Settings → Devices & Services → GridIQ → Configure → Inverter, Battery & Grid → Solar PV Coupling Topology**. GridIQ's 48h DP optimizer will then cap paid solar export at your physical export ceiling (valuing curtailed overflow at `0p/kWh`) and automatically leave morning battery headroom whenever rescuing clipped DC solar beats overnight grid arbitrage.

[↑ Back to contents](#contents)

---

## 11b. Update Schedule & Forward-Scheduled Deferrable Appliances

### How Often GridIQ Updates
GridIQ separates **48-hour planning resolution** (exact 30-minute UK or 15-minute EU billing slots) from **live control responsiveness**:

| Loop / Trigger | Frequency | What It Does |
| :--- | :--- | :--- |
| **Safety & Event Listeners** | Sub-second | Utility grid outage protection, `PhaseAssist` main-fuse overload protection, EV plug/power state changes, Miele/Home Connect `Remote-Start Ready` triggers, and tariff/SoC drift replans |
| **EV Solar & Amp Modulation** | Every 30 seconds | Smoothly adjusts wallbox amps to track live solar surplus and phase headroom |
| **Live Dispatcher & Billing** | Every 5 minutes (`:00:05`, `:05:05`, …) | Re-evaluates Gentle off-peak charge rates, hold/export targets, Smart Loads, metered billing, and passive battery/appliance learning |
| **Flexibility / Axle VPP Poll** | Every 10 minutes | Checks Axle Energy VPP short-notice events and Octoplus auto-join retries |
| **Heat Pump Thermal MPC** | Every 15 minutes | Updates local heat pump flow/curve/SG Ready targets |
| **48-Hour DP Planner** | Scheduled + event-driven | Re-solves at `00:01`, post-off-peak, `11:36`, `16:08`/`16:30` (Agile publication), `18:00`, pre-off-peak, and immediately whenever rates arrive, SoC drifts, or an appliance is queued |

### Forward-Scheduled Deferrable Appliances (15-Min Profiles)
Configure up to **4 appliances** under **Configure → Smart Loads → Forward-Scheduled Appliances (1–4)** using a 1-click slot menu:
* **15-Minute Profiles & Passive Shelly Learning:** Pick from **11 built-in 15-minute presets** (dishwasher, washing machine, tumble dryer, dehumidifier, pool pump, hot tub, or custom), map an optional **Shelly / smart plug power sensor** to passively learn your machine's true 15-minute curve, or edit any 15-minute bar directly under **Energy → Learning → Scheduled Appliance Profiles (15-Min)**.
* **Per-Machine Windows & Event Alignment:** Set per-machine `Earliest Start` → `Latest Finish` hours (enter **`00:00` → `00:00`** for **Anytime (24h)**). GridIQ aligns heavy heating spikes into cheap off-peak blocks, **IOG Smart Charge slots**, and **Free Electricity / Power Up** hours while steering clear of **Axle VPP / Saving Session** export payouts.
* **1-Tap Queueing & Hands-Free Triggers:** Queue/cancel on-demand appliances right from the **Agenda** tab's **Scheduled Appliances** strip, or map a Miele/Home Connect **`Remote-Start Ready`** sensor (such as Miele `Mobile start`) for instant hands-free scheduling and auto-start.

---

### Native Home Assistant Repairs, Agile Forecast Fallback, Per-Programme 15m Curves & Hardware Expiring Timers
* **Native Home Assistant Repairs (`Settings → System → Repairs`):** GridIQ automatically raises actionable Repair notices for rejected Axle VPP tokens (`HTTP 401/403`), sustained offline inverter sensors, Solcast forecast refresh errors, and pending inverter baseline restores — and clears each notice automatically the moment normal operation returns.
* **Dual-Source Pre-16:00 Agile Forecasting:** When **Enable Agile Price Forecast** is ticked under **Configure → Tariffs, Region & Forecasts**, GridIQ fetches free Day-2 predictions for both **Octopus Agile Import** and **Outgoing Agile Export** from `agileforecast.co.uk` with automatic fallback to `agilepredict.com`, switching to confirmed Octopus Kraken rates as soon as they publish at `16:00`.
* **Agenda Programme Picker & Per-Programme 15-Min Curves (Zero Scripts):** Map any standard `select.*` or `input_select.*` programme entity (such as **Miele Mobile Control** `Program`, **Home Connect** `Selected Program`, or **SmartThings**) under an appliance slot to pick your cycle straight from the **Agenda** card. GridIQ automatically swaps to that programme's 15-minute power curve (matching smart defaults, custom edits, or passive Shelly learned cycles per programme) and writes the chosen programme right before pressing Start. Mapping a machine's **`Status`** sensor also detects `Programmed` / `Waiting to start` / `Delayed` states hands-free.
* **Opt-In Hardware Expiring Hold Timer (`45 / 60 / 90 min`):** Under **Configure → Inverter, Battery & Grid**, enable **Hardware Expiring Hold Timer** on supported inverters (SolarEdge, SolaX, GivEnergy, LuxPower/EG4, FoxESS charge periods) so active forced charge/export windows expire back to Self-Use automatically if Home Assistant loses power mid-slot.

## 12. Actions / Services

### Standard Services
| Service | Description |
|---|---|
| `gridiq.dispatch_now` | Immediately run the real-time battery & inverter dispatcher. |
| `gridiq.calculate_overnight_target` | Recalculate the upcoming off-peak target SoC and tapered charge hours. |
| `gridiq.run_tariff_simulation` | Re-run the 48-hour multi-tariff DP simulation (supports optional test export rate overrides when dispatcher is paused). |
| `gridiq.refresh_tariffs` | Force-fetch regional Kraken rates and optional Agile forecasts, then re-simulate. |
| `gridiq.tune_solcast` | Recalculate adaptive hourly Solcast solar damping multipliers and update the Option B 3D sky grid. |
| `gridiq.predict_heatpump_load` | Refresh the 24-hour heat pump demand & COP forecast. |
| `gridiq.optimize_dhw` / `gridiq.boost_dhw` | Recalculate daily DHW schedule or trigger an immediate DHW cylinder boost. |
| `gridiq.run_ev_controller` / `gridiq.refresh_ev_vehicles` | Run EV charging control or trigger vehicle wake/poll buttons. |
| `gridiq.set_plan_override` | Activate an auto-expiring Timed Plan Override (`storm_prep`, `guests_high_load`, `holiday_away`, `hold_no_export`, or `timed_boost`) with optional duration, target/reserve SoC, load scale, or note. |
| `gridiq.clear_plan_override` | Cancel any active Timed Plan Override and immediately resume normal `Auto` planning and dispatch. |

### Admin-Only Seeding Services
Restricted to Home Assistant administrators with input validation:
- `gridiq.seed_models` — Seed starting solar damping factors, 24-hour household load profile, thermal Tau, solar gain coefficient, or design HTC.
- `gridiq.seed_load_profile` — Seed a 24-hour baseline household load profile.
- `gridiq.seed_calibration_history` — Import historical Decay (Tau) or Solar Gain calibration runs.

---

### 12a. Proactive Health & Anomaly Push Alerts (`engines/health_alerts.py`)
Extending GridIQ's Tier 2 Health Checks, **Proactive Health & Anomaly Push Alerts** run locally on every 5-minute cycle to catch silent hardware or forecast faults without cloud subscriptions:
1. **Separate Opt-In Target Picker (`OFF` by default):** Open **Settings → Devices & Services → GridIQ → Configure → Proactive Health & Anomaly Push Alerts**, turn it ON, submit, and pick only the phone(s), HA Notify entities, or HA Notifications Panel that should receive fault alerts *(completely separate from household Grid Flexibility Free Electricity reminders)*. Use `switch.gridiq_health_alerts` to mute/unmute quickly, or click **Test Health Alert** inside **Controls → System Actions → Health Check & Debug Bundle**.
2. **4 Delayed Checks with Noise & UK Weather Guards:**
   * **Inverter / Core Sensors Offline (`> 30 min` default):** Waits 30 minutes continuously unavailable before alerting, ignoring brief HA restarts or Modbus reconnects.
   * **Overnight Charge Missed Target (`> 15%` default):** Evaluated after off-peak ends (10–150 min window so `05:30` IOG misses held during quiet hours deliver cleanly at `07:00`); automatically suppressed in Shadow Mode, Stop/Manual mode, Timed Plan Overrides, EV-only priority, or when inverter sensors are already offline.
   * **Clear-Day PV Output Drop (`> 35%` default):** Checks ≥ 2 completed peak daylight hours against damped Solcast (requiring ≥ `1.5 kWh` expected yield and clear-sky confidence `p10/p50 ≥ 0.70`), and automatically suppresses during solar clipping, negative-price pauses, or PV-Safe Hold.
   * **External Automation Conflicts:** Escalates persistent tug-of-war or unresolved conflicts from `conflict_monitor.py`.
3. **Grouped Issue Alerts & Quiet Hours:** Fires **once per active issue** (grouping simultaneous problems into one push), respects **`22:30–07:00` quiet hours** (with an opt-in bypass for critical inverter-offline faults), and sends a single calm **Resolved** update using the same Companion App `tag`.

### 12b. Read-Only Home Assistant Assist & MCP AI Assistant Integration (`llm_api.py`)
GridIQ can expose **five read-only explanation tools** to Home Assistant's built-in LLM API — working with local Assist agents (e.g., Ollama), Gemini/Claude/OpenAI conversation agents, and Home Assistant's built-in **Model Context Protocol (`mcp_server`)** integration with **no API keys inside GridIQ** and **no hardware write capability**.

1. **Enable the Opt-In Toggle (OFF by default):** Open **Settings → Devices & Services → GridIQ → Configure → AI Assistant / Assist & MCP (Read-Only)**, turn on **Enable Read-Only AI Tools**, submit, and choose **Save all changes & close**.
2. **Grant Access in Home Assistant:**
   * **For Assist / Voice:** Open **Settings → Voice assistants**, edit your LLM-backed conversation agent, and tick **`GridIQ (Read-Only)`** *(no need to grant admin-wide `Home Assistant` control)*.
   * **For Claude, ChatGPT, or Desktop MCP Clients:** Open **Settings → System → AI**, enable **Model Context Protocol**, and select **`GridIQ (Read-Only)`** *(cloud-hosted AI apps require remote HTTPS access to your Home Assistant instance via Home Assistant Cloud / Nabu Casa or a reverse proxy)*.
3. **Available Read-Only Tools** (limited field allowlist — postcodes, API tokens, config dicts, and raw storage are excluded):
   * `gridiq_get_system_status` — live battery SoC, PV, grid, home load, rates, mode, EV/heat pump status, and active override summary.
   * `gridiq_explain_decisions` — 24h **Decision Timeline** filtered by optional `around_time` (e.g. `"16:30"`), `window_minutes`, and `category` (*"Why did GridIQ export at 16:30?"*).
   * `gridiq_get_plan` — compressed contiguous charge/export blocks for `today`, `tomorrow`, or `48h`, plus break-even export rate, carryover kWh, and top 3 tariff comparisons.
   * `gridiq_get_savings_summary` — rolling 30-day **GridIQ Gain vs Basic Timer** & **vs Standard Tariff**, yesterday's Oracle score/grade, and **Tariff Watchdog** switching status.
   * `gridiq_get_health_check` — Tier 2 Health Check traffic lights plus active 24h adapter conflict summary.
4. **Companion Automation Services (`SupportsResponse.ONLY`):** The same five read-only queries are also available as native Home Assistant response services (`gridiq.get_system_status`, `gridiq.get_decision_timeline`, `gridiq.get_plan`, `gridiq.get_savings_summary`, `gridiq.get_health_check`) for morning briefings, dashboards, and older Home Assistant releases.

## 13. Troubleshooting

- **EV briefly pulls full power when plugged in outside off-peak (Victron EVCS):** Disable **EV Charger autostart** in **VictronConnect** or the **Victron EVCS web UI → Charging settings**. GridIQ also immediately cuts off unexpected power starts, and keeping hardware `AutoStart` disabled eliminates even a 1–2 second surge.
- **EV card shows `Limit: 32A` while the car charges at lower amps (Victron EVCS):** Open **Configure → EV Charging** and verify **EV Charger Current Limit Entity** points to the live setpoint entity (`number.*_charge_current_setpoint` / `set_current`) rather than the static `max_charging_current` entity.
- **Octopus Power Up / Power Down events don't appear:** Ensure BottlecapDave Octopus Energy `v19.x` `calendar.*octoplus_power_up`, `calendar.*octoplus_power_down`, and `event.*_events` entities are enabled in Home Assistant (they ship disabled by default), then re-run **Configure → Tariffs & Forecasts** with auto-populate enabled.
- **Household Load Learning says `Flat (HP Sep.)` or `Learning…`:** Residual thermal scaling requires `≥ 18` logged temperature hours spanning `≥ 3.5 °C` and a meaningful correlation (`r ≥ 0.25`). If your heat pump is metered separately, a `Flat (HP Sep.)` reading is healthy—it confirms zero double-counting.
- **3D Sky Map, 3D Load Surface, or 3D Rate Surface shows dashed borders:** Dashed cells indicate seeded curves filled in from nearby measurements; solid white borders appear automatically as real observations accumulate in each `(Azimuth, Elevation)`, `(Temp, Hour)`, or `(Temp, SoC)` cell.
- **12-Month ROI shows `seasonal fallback` instead of `Open-Meteo archive`:** Indicates Open-Meteo was temporarily unreachable from your Home Assistant host during the fetch. Tap **↻ Refresh Archive** inside the **12-Month ROI** tab once connectivity returns to populate and cache 30 days of live local archive weather.
- **MINI / BMW CarData vehicle shows no wake button or does not auto-discover:** BMW CarData is read-only, so GridIQ hides the wake button automatically and controls charging through your wallbox. Ensure you have installed **BavarianData** (`bavariandata`) or **BimmerData Streamline** (`cardata`) from Marketplace, that the vehicle device (not just the CarData account status hub) has created its battery/charging sensors, and then re-run **Configure → EV Charging** with rediscovery enabled.
- **Running the automated test suite locally:**
  ```bash
  pytest tests/test_hardware_safety.py
  ```

[↑ Back to contents](#contents)

---

## 13b. Connecting GridIQ to Home Assistant's Built-In Energy Dashboard

GridIQ exposes `kWh` sensors that survive restarts and work across brands (`state_class: total_increasing`) and normalized `kW` sensors for every section of **Settings → Dashboards → Energy** — eliminating the need for manual YAML `platform: integration` Riemann sum helpers or polarity-inverting templates:

| HA Energy Dashboard Section | Field | GridIQ Entity | Sign / Tracking Setting |
|---|---|---|---|
| **Electricity Grid** | Energy imported from grid | `Daily Grid Import Energy` (`sensor.gridiq_daily_grid_import`) | — |
| **Electricity Grid** | Energy exported to grid | `Daily Grid Export Energy` (`sensor.gridiq_daily_grid_export`) | — |
| **Electricity Grid** | Type of power measurement | `Total Grid Power` (`sensor.gridiq_total_grid_power`) | **Standard** (`+` import / `-` export) |
| **Electricity Grid** | Cost tracking | `Active Import Rate` (`sensor.gridiq_active_import_rate`) | **Use an entity with current price** (`£/kWh`) |
| **Electricity Grid** | Export compensation | `Active Export Rate` (`sensor.gridiq_active_export_rate`) | **Use an entity with current price** (`£/kWh`) |
| **Solar Panels** | Solar production energy | `Daily Solar PV Energy` (`sensor.gridiq_daily_solar_pv`) | — |
| **Solar Panels** | Solar power (optional) | `Solar PV Power` (`sensor.gridiq_solar_pv_power`) | Standard (`≥ 0 kW`) |
| **Home Battery Storage** | Energy going into battery | `Daily Battery Charge Energy` (`sensor.gridiq_daily_battery_charge`) | — |
| **Home Battery Storage** | Energy coming out of battery | `Daily Battery Discharge Energy` (`sensor.gridiq_daily_battery_discharge`) | — |
| **Home Battery Storage** | Type of power measurement | `Battery Power` (`sensor.gridiq_battery_power`) | **Standard** (`+` discharging / `-` charging — auto-normalized for all inverter brands!) |
| **Home Consumption** *(optional)* | Whole-home meter | `Daily Home Consumption Energy` (`sensor.gridiq_daily_home_consumption`) + `Total Home Demand Power` | Standard |

> **History Tip:** If your Energy Dashboard already points to older `daily_*` Utility Meter helpers, repointing each helper's `source` rather than replacing the entity ID inside **Settings → Dashboards → Energy** preserves all historical bars without losing data.

![Home Assistant Energy Dashboard Setup](images/ha-energy-dashboard-config.png)

[↑ Back to contents](#contents)

---

## 14. Community, Support & Hardware Requests

- **Questions & Setup Help:** Post in [GitHub Discussions — Q&A](https://github.com/CTRDevelopments/gridiq/discussions/categories/q-a).
- **New Inverter / EV / Charger / Heat Pump Support:** Submit your model and Home Assistant entity list via [GitHub Discussions — Hardware Support](https://github.com/CTRDevelopments/gridiq/discussions/categories/hardware-support).
- **Feature Ideas:** Discuss and upvote ideas in [GitHub Discussions — Ideas](https://github.com/CTRDevelopments/gridiq/discussions/categories/ideas).
- **Bug Reports:** Open a structured report on [GitHub Issues](https://github.com/CTRDevelopments/gridiq/issues/new/choose).

[↑ Back to contents](#contents)


---

## 15. Coupled Thermal + Battery Strategy Advisor

On **GridIQ Thermal → Prediction**, GridIQ compares four 48-hour space-heating strategies against your active electricity tariff, rooftop solar forecast, and optional home battery:

* **Current Schedule:** Your existing sliders (or your heat pump's own schedule in read-only mode).
* **Flat Steady:** Holds your standard day target continuously so your battery and milder afternoon outdoor temperatures handle the load.
* **Gentle Tariff Shift:** Gently warms up during cheaper windows and coasts down modestly during peak hours, staying strictly inside your comfort limits.
* **Deep / Solar Shift:** Shifts more heat into cheap dips or sunny, mild hours (clearly marked if it goes beyond your comfort limit).

### Default Read-Only Mode & Optional Tariff Setup
* **Read-Only by Default:** Strategy comparisons run in advisory mode by default even when active heat pump control is turned on. Flip **Auto-Execute Coupled Strategy** inside **Settings → Coupled Strategy Advisor** only after you are happy with your model confidence and 24-hour forecast accuracy.
* **Smart Heat Pump Calibration Advisor (Thermal Live Banner):** When your thermal model needs initial calibration or a refresh (Solar Gain `< 3` runs or `> 90` days old for seasonal sun angles; Decay / Step / Emitter `< 3` runs or `> 180` days old with elevated forecast error) **and** today's weather/tariff window is safe, GridIQ displays a single plain-English suggestion banner on the **Thermal Live** tab showing the predicted **indoor temperature swing** and **estimated net £ cost** before you approve. Comfort and cost guardrails automatically hide any test that would drop the home below `17.5 °C`, cool it by more than `2.5 °C`, overheat it by more than `+2.5 °C`, or cost more than `£1.00`, and every banner offers **`Not today`** (24-hour snooze) and **`Skip 90d`** (seasonal mute).

  ![GridIQ Smart Heat Pump Calibration Advisor](images/thermal-calibration-advisor.png)

* **True 48-Hour Dynamic Thermal DP (`Adaptive Search (Sim)`):** Turn on **Adaptive Search (Sim)** inside **Settings → Coupled Strategy Advisor** to add a 5th **`Adaptive Optimal`** row powered by a 48-hour Dynamic Programming thermal mass solver (zero hard-coded coast or pre-heat clock brackets — dynamically delays overnight pre-heating toward the end of cheap windows, sizes coasting to actual peak/export/COP spreads using your home's `HTC` and `tau`, and optimizes joint DHW timing within your exact `Standard Day Temp − Max Peak Coast` to `Standard Day Temp + Max Pre-Heat Boost` comfort band, scored apples-to-apples with `P50` Battery DP and `P10` Cold+Cloudy stress testing). Click any strategy row on **Prediction** to overlay its shaded **Pre-Heat / Coast** windows, target-temperature line, and **DHW** marker directly onto the 48-hour chart. It strictly simulates until you also enable **Auto-Execute ON**.
* **Decoupled Smart / Free-Energy DHW & Tank Immersion Boost:** Inside **Settings → Hot Water (DHW) & Solar Diverter**, optionally enable **Smart / Free-Energy DHW Boost** — it works standalone even while continuous space heating stays in **Shadow Mode** (as long as your integration is set to a writable backend like **Vaillant Direct Local (eBUSd / MQTT)** and main Energy Shadow Mode is off), triggering Vaillant eBUSd `HwcSFMode = load` during verified Free Energy, Negative-Rate, or Smart-Charge slots with `≥ 15 min` remaining, leaving warm tanks untouched, and cancelling cleanly via `HwcSFMode = auto` when the window ends and **Immersion Boost on Cheap/Free Slots** (`Off` | `Free & Negative Only` | `Free + Paid Smart Slots`, using exact remaining minutes and `time: 0` cancel on myenergi Eddi or switch ON/OFF ownership). Planned **HP Pre-Heat**, **HP Coast**, **DHW Boost**, and **Immersion** tags also appear on **GridIQ Energy → Agenda**.
* **Heat-Pump-Only Setups Without a Tariff:** You can skip tariff setup during initial configuration. Standard 48-hour kWh forecasting, weather compensation, and thermal learning keep running normally; the strategy comparison table stays dimmed behind a **Configure Tariff** prompt until you add your electricity tariff in GridIQ settings.

![GridIQ Coupled Thermal Strategy Advisor & 48-Hour Comparison](images/coupled-thermal-advisor.png)

![GridIQ Coupled Strategy Advisor Controls](images/coupled-thermal-controls.png)

[↑ Back to contents](#contents)
