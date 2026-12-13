# GridIQ User Guide

GridIQ coordinates battery storage, solar PV forecasting, multi-supplier dynamic tariffs, multi-vehicle EV charging, and heat pump thermal mass in a single self-contained Home Assistant integration — with **zero manual Home Assistant helpers required**.

---

## 1. First-Time Setup Checklist & Reconfiguration

1. **Install GridIQ** via **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**, then **restart Home Assistant**.
2. Go to **Settings → Devices & services → Add Integration → GridIQ**.
3. **Choose your Inverter Platform & Supply Topology (Step 1):**
   - **Victron GX Integration (Zero-Touch Auto-Detect — Recommended):** If Home Assistant's built-in **Victron GX** (`victron_gx` / `victron_mqtt`) integration is installed, GridIQ pre-selects it automatically and discovers your battery, solar, grid, consistent 3-phase load family, and writable ESS control entities (`Grid Setpoint`, `ESS Minimum SoC Limit`, and `VE.Bus Inverter Mode`). Leave **Review or override auto-detected Victron GX entities** **OFF** to skip manual mapping, or turn it **ON** to inspect or swap individual entities.
   - **Victron GX / Cerbo (Direct Modbus TCP):** Select your telemetry sensors plus your Modbus hub name and slave IDs (default GX `100`, VE.Bus `227`).
   - **Generic Home Assistant Inverter:** Works with any HA-integrated inverter (e.g., SolarEdge, GivEnergy, FoxESS, Sunsynk, Huawei, Solis) using standard `switch`, `number`, and `select` entities, including optional **split Import/Export grid sensors** and **grid/battery power polarity inversion**.
   - **Advisory / Read-Only:** Runs the 48-hour optimizer, native billing ledger, and dashboard without sending inverter writes.
   - **Single-Phase vs. Three-Phase Supply:** Choose **Three-Phase Supply (L1 / L2 / L3)** if you have per-phase grid and load sensors — GridIQ automatically sums `L1 + L2 + L3` into native **Total Grid Power** and **Total Home Demand Power** sensors and enforces per-phase overload protection.

   > **Victron ESS Requirement:** Set your GX ESS Mode to **Optimized (without BatteryLife)**. If *Optimized (with BatteryLife)* is active, Venus OS ignores external writes to ESS Minimum SoC and follows its internal Active SoC Limit instead.

![Inverter, Battery & Grid Setup](images/setup-inverter-gx.png)

4. **Configure Multi-Supplier Tariffs, Forecasts & Load Exclusions:**
   - Enter your **UK Postcode** (auto-resolves your DNO region) or pick your **UK DNO Region** manually so GridIQ fetches live regional Octopus Kraken unit rates automatically.
   - Choose your **Active Tariff Pairing** (e.g., Intelligent Octopus Go + Agile Outgoing, Agile Octopus, Cosy Octopus, EDF GoElectric, E.ON Next Drive Smart, or Custom Tariff) and select any additional pairings to compare side-by-side in the 48-hour simulator.
   - Optionally enable **Agile Forecast (`agileforecast.co.uk`)** to stitch predicted next-day Agile slots before official 16:00 publication.
   - Map optional **Home Assistant account rate sensors** (e.g., BottlecapDave Octopus Energy import/export/standing charge sensors — GridIQ always prioritizes your live account sensors over catalog rates), Solcast today/tomorrow forecast sensors, Intelligent Dispatching / Free Energy (Power Up) calendar triggers, and solar diverter (Eddi) power sensors so discretionary loads are subtracted from your learned household baseline.
   - Tune supplier smart-slot behaviour (**Daily Smart-Slot Cap Hours** where `0 = Unlimited`, **Whole-House Cheap Rate**, and **Passive Wallbox** mode).

5. **Configure Off-Peak Tariff Periods *(Custom Tariff Only)*:**
   - For all built-in UK catalog tariffs (Octopus IOG / Cosy / Agile, EDF GoElectric, E.ON Next Drive, etc.), GridIQ derives off-peak windows automatically from live Kraken or account rates and skips this step automatically.
   - If you select **Custom Tariff**, GridIQ unlocks an optional external Off-Peak Schedule sensor field on the Tariffs page and opens the built-in **Off-Peak Tariff Periods** manager (defaulting to `23:30–05:30` every day) so you can add unlimited daily, weekday, or weekend windows with automatic overnight wrap-around — no external Home Assistant helpers required.

![Off-Peak Tariff Periods Configuration](images/config-offpeak-periods.png)

6. **Configure Heat Pump & Thermal Modeling *(Optional)*:**
   - Select your Heat Pump adapter (**Vaillant (eBUSd / MQTT)**, **Generic Home Assistant Heat Pump**, or **Autonomous / Monitor-Only** for forecasting & battery quarantine without controller writes) and choose your heat pump model profile.
   - Map as many optional sensors as you have (**Outdoor Temp**, **Indoor Temp**, **HP Power Meter**, **Flow Temp**, **Cylinder Temp**, and **Thermal Output**) — GridIQ tracks your live **Prediction Fidelity** score (`Basic` → `Full`) on the Thermal card.

7. **Configure EV Charging & Vehicles *(Optional)*:**
   - Choose your EV charger adapter (**Victron EVCS (GX)**, **Generic Home Assistant EV Charger**, or **Advisory**), supply phase (`Single-Phase` / `Three-Phase`), and **Wiring Position** (`AC-Out Essential` vs. `AC-In Grid Side`).
   - Map up to **two vehicles** (selecting **Tesla**, **Porsche Connect**, or **Generic EV** for scoped auto-discovery) with optional plug-in sensor, SoC sensor, **Location Tracker** (for geofence Away veto), and **Wake / Refresh** button entities.
   - Set each vehicle's control authority (**Supplier Smart** for tariff-linked cars like Intelligent Go / E.ON Next Drive Smart vs. **GridIQ Smart** for full GridIQ scheduling).

8. **Reconfiguring Later (Configuration Hub):**
   - Open **Settings → Devices & services → GridIQ → Configure** to jump directly to any section: **Inverter, Battery & Grid**, **Tariffs, Forecasts & Load Exclusions**, **Heat Pump & Thermal Modeling**, or **EV Charging & Vehicles** (plus **Off-Peak Tariff Periods** when **Custom Tariff** is active).
   - On **Inverter, Battery & Grid**, **Tariffs**, **Heat Pump**, or **EV Charging & Vehicles**, toggle the **Auto-populate** switch ON and click **Submit** at any time to re-scan and fill detected entities in place.
   - After submitting any section, choose **Return to Configuration Menu** to edit another page in the same session, or **Save & close** to apply all staged changes.

![GridIQ Configuration Hub Menu](images/config-hub-menu.png)

9. **Auto-Created Native Sensors & Home Assistant Energy Dashboard:**
   - GridIQ automatically creates **Total Home Demand Power**, **Total Grid Power**, **Daily Grid Import Energy**, and **Daily Grid Export Energy** under the **GridIQ Energy Controller** device. The two daily energy counters persist across restarts, reset at midnight, and can be added directly to Home Assistant's **Energy Dashboard**.

10. **Add the Bundled Lovelace Cards** to any dashboard:
    - `type: custom:gridiq-card` (Live, Agenda, Rates, Solar, Controls)
    - `type: custom:gridiq-ev-card` (EV Live & Fleet Controls — optional if EV module is enabled)
    - `type: custom:gridiq-thermal-card` (Thermal Overview, Tuning & Calibration — optional if Heat Pump is enabled)

11. Leave **System Control Mode** in **Stop** (or pause **GridIQ Dispatcher**) for the first 24 hours if you want to observe the 48-hour simulated plan in **Agenda** before allowing live inverter writes.

---

## 2. How GridIQ Learns (and How to Seed Day-1 Values)

GridIQ uses five adaptive models. Every model works out of the box with safe defaults and self-calibrates automatically, or you can seed starting estimates on Day 1 for faster accuracy.

### A. Solar Damping (`AdaptiveDamping`) & 7-Day Outlook

Solcast forecasts do not account for local trees, chimneys, or horizon shading. GridIQ builds a 24-hour attenuation curve (`0.000`–`1.000`) comparing actual hourly PV against Solcast predictions, and displays a **7-Day Solcast Generation Outlook** (with Today generated vs. remaining and P10–P90 tooltips) at the top of the **Solar** tab.

- **Cold-start default:** `1.000` (no attenuation) for every hour.
- **Automatic learning:** Runs nightly at `00:01` once completed PV days are recorded.
- **Recommended starting settings (Solar tab):**
  - **Damping History:** `10 days` (shorter = adapts faster to seasonal sun angle; longer = smoother against cloudy weeks).
  - **Damping Delta Scale:** `0.33` (controls how aggressively each day's error shifts the hourly factor).
  - **Solcast API Write:** Leave **OFF** initially so damping runs locally inside GridIQ. Turn **ON** once the 24-hour curve looks stable if you want GridIQ to push those factors back to the Solcast integration.
- **Manual bootstrap:** After 1–2 clear days of generation, click **Tune Solcast** on the **Solar** tab to generate your first shaded-hour curve immediately.

![Adaptive Solar Damping & 7-Day Outlook](images/solar-damping.png)

---

### B. Hourly Energy Usage Profile (`hourly_load_profile`)

GridIQ uses a 24-hour rolling base-load profile (kWh per hour, excluding EV, heat pump, and solar diverter spikes) to calculate dynamic battery runway floors and overnight charge targets.

- **Cold-start default:** `1.0 kWh/hr` across all 24 hours (`24 kWh/day`).
- **Automatic learning:** Updates automatically as `daily_energy_hourly_usage` records each completed hour (on three-phase setups, gross demand is automatically summed from `L1 + L2 + L3`).
- **How to estimate a Day-1 seed:** Pull a typical non-EV day from your smart meter app or Home Assistant Energy Dashboard and group into four blocks:
  - **Overnight (`00:00–06:00`):** Typical UK base load `0.25–0.50 kWh/hr`
  - **Morning (`06:00–09:00`):** `0.80–1.50 kWh/hr`
  - **Daytime (`09:00–16:00`):** `0.50–1.00 kWh/hr`
  - **Evening Peak (`16:00–22:00`):** `1.20–2.50 kWh/hr`
- **Where it lives:** Stored as a 24-element array (`00:00` through `23:00`) in GridIQ storage (`hourly_load_profile`). Once seeded—or after 3–5 days of normal running—your **Daily Energy Pace** drawer and **Total Demand** perimeter shimmer will track your household accurately.

---

### C. Passive Battery Capacity & Round-Trip Efficiency Learner

GridIQ passively measures your real-world usable battery capacity (`sensor.gridiq_energy_controller_learned_battery_capacity`) and Round-Trip Efficiency (`sensor.gridiq_energy_controller_learned_battery_rte`) during everyday cycling:

- **Usable Capacity (`kWh`):** Logged after any continuous single-direction charge or discharge swing of at least `25%` SoC (`|P_DC| ≥ 0.4 kW`) that falls within `±15%` of your nominal battery capacity.
- **Round-Trip Efficiency (`RTE %`):** Arms when charging starts (`P_DC ≥ 0.5 kW`), requires at least a `+25%` SoC rise, and completes once the battery discharges back within `±1.0%` of its starting SoC within `36 hours`.
- **Restart behavior:** Completed learned values and sample histories persist permanently in storage; in-progress tracking cycles reset on a Home Assistant restart and resume automatically on the next qualifying charge cycle.
- **Applying learned values:** Once you have several clean samples, turn on **Apply Learned Battery Stats** on the **Controls** tab to feed learned capacity and RTE directly into the overnight target planner and 48-hour simulator.

---

### D. Thermal Envelope: Heat Pump Profiles, Prediction Fidelity, HTC & Time Constant ($\tau$)

If you enable the Heat Pump module, select your heat pump model in **Configure → Heat Pump & Thermal Modeling** (or anytime on the **GridIQ Thermal → Tuning** tab) to apply calibrated 48-point EN 14511 COP/EER lookup matrices (`-7°C` to `17°C` ambient × `25°C` to `60°C` flow) and minimum compressor modulation limits:

- **Supported Built-In Profiles:** Vaillant aroTHERM plus (`5 / 7 / 10 / 12 kW`), Mitsubishi Ecodan R32 (`8.5 / 11.2 kW`), Daikin Altherma 3 R32 (`8 kW`), Samsung EHS Mono HT Quiet (`8 kW`), Grant Aerona³ R32 (`10 kW`), and **Generic / Custom ASHP**.
- **Prediction Fidelity & Live COP:** The **Calibration** tab shows a 6-sensor fidelity bar (*Outdoor Temp*, *Indoor Temp*, *HP Power Meter*, *Flow Temp*, *Cylinder Temp*, *Thermal Output*). Every mapped sensor replaces a model assumption; mapping both electrical power and thermal output unlocks **Live Measured COP** on the Overview tab.
- **Autonomous / Monitor-Only Mode:** Even if your heat pump runs on its own weather-compensation controller with no HA write access, GridIQ models its 24-hour electrical demand, protects your battery via **Battery HP Quarantine**, and supports **DHW Schedule Modes** (`Auto (Optimizer)`, `Off-Peak (Night)`, `Morning`, `Midday`, `Evening`, or `None / Separate`).

GridIQ models indoor temperature drift using two building physics constants:

1. **Design HTC (`W/K`):** Your home's heat loss rate per degree of indoor–outdoor temperature difference.
   - **How to seed:** Take your heat-loss calculation (e.g., Heat Geek / MCS survey) and divide **Design Heat Loss (W)** by **Design $\Delta T$** (usually `21°C - (-3°C) = 24 K`).
   - *Example:* A `7,200 W` design heat loss at `-3°C` gives `7200 / 24 = 300 W/K`.
2. **Time Constant $\tau$ (`hours`):** How slowly your home cools when heating turns off (thermal mass divided by heat loss).
   - **Day-1 seed guide:**
     | Home Construction | Typical Seed $\tau$ |
     | :--- | :--- |
     | Older / timber frame / low thermal mass | `25–45 h` |
     | Standard cavity wall with radiators | `50–80 h` |
     | Well-insulated masonry / screed UFH | `80–120 h` |
- **Active Commissioning Tests *(controllable adapters only)*:** On a cool evening (`< 10°C` outdoors), open **GridIQ Thermal → Calibration** and click **Decay Test** to measure true $\tau$ overnight, **Step Test** to validate mass response, or **Emitter Test** to calibrate radiator/UFH output (`k_emit`).

![GridIQ Thermal Card](images/thermal-card.png)

---

### E. Passive Solar Gain Coefficient ($\gamma$, W/kW)

Passive solar gain estimates how many Watts of free space heating enter your windows for every `1 kW` of PV generation on your roof—preventing the heat pump from overheating the house on sunny mornings.

- **Day-1 seed guide:**
  | Glazing & Orientation | Typical Seed (`W/kW`) |
  | :--- | :--- |
  | Mostly north/east glazing or heavy shading | `150–250 W/kW` |
  | Average mixed-aspect UK home | `250–350 W/kW` |
  | Large south/west glazing or conservatory | `400–600 W/kW` |
- **Automatic calibration:** Turn on **Solar Gain Calibrator** in **GridIQ Thermal → Calibration** (works passively even in Autonomous / Monitor-Only mode when an indoor temp sensor is mapped) and set **Solar Lag Filter (Alpha)** to `0.35–0.50`.

---

### F. Seeding Values Directly (`gridiq.seed_models`)

Open **Developer Tools → Actions**, choose **GridIQ: Seed Adaptive Models** (`gridiq.seed_models`), and supply only the values you want to seed — any omitted fields are left untouched.

#### Example 1: Seed a Single Parameter (e.g., Passive Solar Gain)

```yaml
action: gridiq.seed_models
data:
  solar_gain_coeff: 478.4
  recalculate_now: true
```

#### Example 2: Seed Thermal Constants & 24-Hour Base Load Together

```yaml
action: gridiq.seed_models
data:
  thermal_tau_hours: 85
  design_htc: 350
  hourly_load_profile: [0.4, 0.35, 0.35, 0.35, 0.4, 0.5, 0.9, 1.2, 1.1, 0.8, 0.7, 0.7, 0.8, 0.7, 0.7, 0.9, 1.4, 1.8, 1.7, 1.4, 1.1, 0.8, 0.6, 0.45]
  seed_days: 7
  recalculate_now: true
```

---

## 3. Charging Behavior, Battery Wear & Tariff Controls

Tune how GridIQ manages your battery on the **Live** and **Controls** tabs:

![GridIQ Controls Tab](images/controls-tab.png)

- **System Control Mode (Live Tab):** Switch between **Auto** (normal GridIQ optimization), **Force Charge** (immediate grid charge to 100%), **Force Export** (immediate export to hardware min SoC), and **Stop** (parks inverter safely On-Grid at `0 W` and pauses automation).
- **Gentle Off-Peak Charging (`Spread + 1h Balance Hold`):**
  - When **ON** (default), GridIQ calculates a steady bulk charge rate across your off-peak window (covering battery deficit plus overnight house load) so the pack reaches its target SoC **1 hour before** off-peak ends.
  - During the final hour (`HOLD` badge in **Agenda**), GridIQ holds target SoC with light absorption current so cells balance cleanly before peak rates resume.
  - Short secondary off-peak windows (`< 3 hours`), **Supplier Smart Slots**, and **Free Electricity** sessions automatically charge at full `Max Charge Rate`.
- **Max Grid Charge SoC & Weekly 100% Balance:**
  - Caps routine overnight grid charging (e.g., `90%`–`95%`) to reduce high-SoC calendar aging, while still unlocking **100%** automatically for Solar PV and ≤0p plunge slots.
  - With **Weekly 100% Balance** enabled, GridIQ targets `100%` on Sunday morning for BMS cell calibration — and automatically skips the grid top-up if solar PV already charged the pack to `≥99.5%` within the past 6 days.
- **Apply Learned Battery Stats:** Switches the overnight target calculator and 48-hour optimizer from manual nominal sliders to GridIQ's passively learned usable capacity (kWh) and RTE (%).
- **Battery Wear Cost (`£/kWh`):**
  - Adds a configurable degradation cost (default `2.00p/kWh`) to battery discharge decisions inside the 48-hour optimizer without distorting your cash billing ledger:
    $$\text{Wear Cost (£/kWh)} = \frac{\text{Pack Replacement Cost (£)}}{\text{Usable Capacity (kWh)} \times \text{Rated Cycle Life} \times \text{Depth of Discharge}}$$
- **Peak Arbitrage Top-Up:** When **ON**, allows just-in-time daytime charging at peak import rates ahead of extreme Agile export spikes exceeding `Peak Buy ÷ RTE × (1 + Profit Margin) + Wear Cost`.
- **Active Tariff Rate Source & Manual Override:** By default, GridIQ reads live rates from your mapped HA account sensors or regional Kraken feeds. Enable **Manual Active Rate Override** on the **Controls** tab only if you need to override active prices manually (or select **Custom Tariff**).

---

## 4. Multi-Vehicle EV Charging Controller (`custom:gridiq-ev-card`)

The dedicated **GridIQ EV** card coordinates your wallbox with your house battery, solar generation, phase limits, and supplier smart slots across two tabs:

| EV Live & 24-Hour Smart-Slot Timeline | Fleet Profiles, Limits & 3-Phase Headroom |
| :---: | :---: |
| ![EV Live Card](images/ev-card-live.png) | ![EV Fleet Card](images/ev-card-fleet.png) |

### Live Tab
- **Continuous Vehicle Detection & Geofence Veto:** Automatically identifies which configured EV is plugged in, ignoring stale "Plugged In" states if the car's Location Tracker reports `Away`. Use the **Vehicle Override** dropdown anytime to lock a specific car or **Guest**.
- **EV Charge Modes:**
  - **Auto:** Syncs supplier smart slots for linked EVs, holds peak periods, and charges on profitable solar (when export rate ≤ off-peak buy rate) or off-peak windows.
  - **Solar Excess:** Charges strictly from surplus PV above your **Solar House Battery Buffer**, ignoring export profitability.
  - **Boost Now:** Charges immediately at your chosen **Boost Charge Rate** slider (`6–32 A`), letting the house battery cover AC-Out load without forcing peak grid hold.
  - **Hold / Stop:** Pauses charging immediately until switched back.
- **24-Hour EV & Tariff Schedule:** Visualizes today's Off-Peak windows, Solcast solar curve, and completed/upcoming Supplier Smart Slots (`SMART` chips) with a live `Now` marker.
- **Capability-Gated Display Lock:** On Victron EVCS chargers, tap the **Screen Locked / Unlocked** pill (Modbus Reg 5050) to prevent unauthorized driveway charging.

### Fleet & Controls Tab
- **Connected Fleet Profiles:** Displays each vehicle's plug-in state, Home/Away badge, live SoC bar, control badge (`Supplier Smart` vs. `GridIQ Smart`), and per-vehicle **Target SoC** slider.
- **3-Phase Load & EV Headroom:** Breaks down live `L1 / L2 / L3` house load vs. EV load against your **Per-Phase Overload Limit** (`kW`), dynamically throttling EV charge current before any phase trips.
- **Master Controls & Actions:** Toggle **EV Automation**, **EVCS Display Control**, and **Solar Excess on Smart-Tariff Car** (auto-pauses your supplier's smart-charge switch during profitable solar), or trigger **Evaluate EV Now** and **Refresh Vehicles** (wakes and polls vehicle integrations on demand).

---

## 5. Adapter Conflict & Write-Verification Monitor

GridIQ continuously watches every hardware control entity it writes to (Inverter, EV Charger, and Heat Pump) to verify that commands actually take effect and nothing else is fighting GridIQ behind the scenes.

![Adapter Conflict & Write-Verification Banner](images/adapter-conflict-banner.png)

### Warning Types & Source Attribution
- **External Change (Amber):** A watched hardware setting changed outside GridIQ's settle window. GridIQ inspects the Home Assistant context to attribute the source:
  - `HA User: <Name>` — changed manually in Home Assistant by a user.
  - `HA Automation / Script` — changed by another Home Assistant automation or script.
  - `External App / Device Hardware` — changed directly in Victron VRM, the Cerbo GX screen, an EV app, or another external controller.
- **Not Received (Amber):** A GridIQ write timed out across 2 consecutive attempts or the target entity became `unavailable`. Auto-resolves as soon as a subsequent write lands.
- **Reverted (Amber):** The hardware accepted a command briefly and then snapped back on device poll.
- **Tug-of-War (Red):** The same control was overridden externally **2 or more times within 15 minutes** — coalesced with a live counter (`×2`, `×3`, …).

### Scoped Banners, One-Tap Recovery & 24-Hour Log
- **Card Scoping:** The **EV** card only displays EV charger warnings, the **Thermal** card only displays heat pump warnings, and the main **Energy** card rolls up warnings across all active adapters.
- **Sticky Banner Actions:** Click **Inspect ▾** on any banner to view `GridIQ Expected → Live Value`, source attribution, and entity ID. Click **Re-apply GridIQ Now** to push GridIQ's desired state back immediately, or **Dismiss Warning** to clear the top banner while preserving the record.
- **24-Hour Health Log & HA Activity:** Expand **Adapter Health & 24h Log** at the bottom of **Energy → Controls**, **EV → Fleet & Controls**, or **Thermal → Tuning** to review active, dismissed, and resolved incidents from the last 24 hours (or clear the log). Every incident is also mirrored natively into Home Assistant's **Activity (Logbook)** panel under `GridIQ Adapter Monitor`.
- **Smart Suppression:** Conflict alerts are automatically suppressed while **System Control Mode** is in manual `Stop`, `Force Charge`, or `Force Export`, while **EV Automation** is OFF, or during a passive supplier smart-slot handoff.

---

## 6. Reading the Dashboard & Agenda

### Live Tab

![GridIQ Live Dashboard](images/dashboard-overview.png)

- **Battery Bar Ticks:** The **amber tick** marks the Dynamic Reserve Floor (energy reserved to reach the next cheap/free window); the **purple tick** marks the simulated plan SoC right now.
- **Solar & Total Demand Breakdown Bars + Perimeter Shimmer:** Both tiles include live stacked breakdown bars (*Generated vs. Forecast/Above Forecast* on Solar; *Household + Heatpump + EV + Diverter* on Total Demand) and an animated perimeter shimmer shifting from **Red** (under-producing solar / over-consuming household load) through **Amber** (on target) to **Green** (outperforming forecast). Hover either tile for exact `Actual vs. Predicted kW (% variance)`.
- **Free Energy / Power Up Strip:** Shows a compact banner for upcoming booked Power Up / Free Energy windows and expands into an active status banner during live sessions.
- **System Control Mode & Storm Prep:** Select **Stop** on the Live tab (or pause **GridIQ Dispatcher** on **Controls**) to lock a manual Victron Inverter mode or **ESS Minimum SoC** floor (e.g., `80%` ahead of a storm) without GridIQ overwriting it.

### Agenda & Rates Tabs

| Multi-Supplier 48h Agenda & Energy Pace | Multi-Tariff Rates & Forecast Curve |
| :---: | :---: |
| ![GridIQ Agenda](images/agenda-schedule.png) | ![GridIQ Rates](images/rates-curve.png) |

- **Clickable Multi-Supplier Portfolio Cards:** Compare your **Active** tariff against every configured comparison pairing across **Today**, **Tomorrow**, or continuous **48h**. Click any tariff card to inspect its full battery trajectory and half-hour schedule.
- **Slot Badges (`ACT` / `HOLD` / `EST`):** Past slots stitch real metered import/export and SoC (`ACT`), final off-peak balancing hours show `HOLD`, and unconfirmed future slots show `EST` (stitched from Agile Forecast or catalog fallback until published).
- **Tap or Hover for "Why" (`💡`):** Hover any row on desktop—or tap any row on mobile/tablet—to expand a plain-English explanation of the break-even math, gentle charge target, or runway floor protection behind that slot.
- **Collapsible Daily Energy Pace Strip:** Directly beneath the Agenda table, a compact 3-column strip (`LOAD`, `SOLAR`, `HEAT PUMP`) shows `Actual / Forecast kWh` and variance at a glance; tap it to expand the full 24-hour comparison chart.
- **Rates Tab:** Switch between any tariff pairing in your portfolio, toggle **Export / Import** and **Today / Tomorrow / 48h**, inspect solid (confirmed) vs. dashed (forecast) bars, and track **Peak Top-Up Trigger** slots and **Plunge (≤0p)** slots.

---

## 7. Troubleshooting Tips

- **Victron ESS Minimum SoC not applying:** Verify your GX ESS Mode is set to **Optimized (without BatteryLife)** and check **Controls → Adapter Health & 24h Log** for `Not Received` or `Reverted` entries.
- **Repeated `Tug-of-War` or `Reverted` warnings:** Open **Home Assistant → Activity (Logbook)** for the affected entity ID shown in the banner. If the entity flips back with no HA user or automation listed, check for Victron VRM **Dynamic ESS (DESS)**, a legacy **Pyscript** or **Node-RED** flow writing Modbus TCP registers, or another external app.
- **VE.Bus Inverter Mode entity:** Confirm **Victron GX VE.Bus Inverter Mode Entity** points to your MultiPlus/Quattro mode `select` entity (options: `on`, `off`, `charger_only`, `inverter_only`), not a charger or ESS mode selector.
- **Stale entity mappings after switching hardware adapters:** Open **Configure → Inverter, Battery & Grid** (or **EV Charging & Vehicles**), toggle **Auto-populate** ON, click **Submit** to refresh every field in place, verify the selections, then click **Submit → Save & close**.
- **Dashboard card not updating after an upgrade:** Hard-refresh your browser (`Ctrl + Shift + R` / `Cmd + Shift + R`) or reset the Companion App frontend cache (**Settings → Companion App → Debugging → Reset frontend cache**).
