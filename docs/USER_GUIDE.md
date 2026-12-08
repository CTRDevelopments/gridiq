# GridIQ User Guide

GridIQ coordinates battery storage, solar generation, dynamic tariffs (Octopus Agile / Intelligent Go / Economy 7 / Cosy), and heat pump thermal mass in a single self-contained Home Assistant integration — with **zero manual Home Assistant helpers required**.

---

## 1. First-Time Setup Checklist & Reconfiguration

1. **Install GridIQ** via **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**, then **restart Home Assistant**.
2. Go to **Settings → Devices & services → Add Integration → GridIQ**.
3. **Choose your Inverter Platform & Supply Topology (Step 1):**
   - **Victron GX Integration (Zero-Touch Auto-Detect — Recommended):** If Home Assistant's built-in **Victron GX** integration is installed, GridIQ pre-selects it automatically and discovers your battery, solar, grid, per-phase load, and writable ESS control entities (`Grid Setpoint`, `ESS Minimum SoC Limit`, and `VE.Bus Inverter Mode`). Leave **Review or override auto-detected Victron GX entities** **OFF** to skip manual sensor mapping altogether, or turn it **ON** to inspect or swap individual entities.
   - **Victron GX / Cerbo (Direct Modbus TCP):** Select your telemetry sensors plus your Modbus hub name and slave IDs (default GX `100`, VE.Bus `227`).
   - **Other / Generic Inverter (Advisory / Manual):** Runs the 48-hour optimizer, native billing, and dashboard without sending inverter writes.
   - **Single-Phase vs. Three-Phase Supply:** Choose **Three-Phase Supply (L1 / L2 / L3)** if you have per-phase grid and load sensors — GridIQ automatically sums `L1 + L2 + L3` into native **Total Grid Power** and **Total Home Demand Power** sensors and enforces `7.0 kW` per-phase overload protection.

   > **Victron ESS Requirement:** Set your GX ESS Mode to **Optimized (without BatteryLife)**. If *Optimized (with BatteryLife)* is active, Venus OS ignores external writes to ESS Minimum SoC and follows its internal Active SoC Limit instead.

![Inverter, Battery & Grid Setup](images/setup-inverter-gx.png)

4. **Map Optional Forecasts, Tariffs & Load Exclusions:**
   - Add Solcast today/tomorrow forecast sensors (and optional polling schedule), Agile Import/Export rate sensors, Intelligent Dispatching / Free Energy calendar triggers, and EV charger or solar diverter (Eddi) power sensors so heavy discretionary loads are subtracted from your learned household baseline.
5. **Configure your Off-Peak Tariff Periods:**
   - GridIQ includes a built-in **Off-Peak Tariff Periods** manager directly inside the setup flow (defaulting to `23:30–05:30` every day) so you do not need external Home Assistant `schedule` or `input_datetime` helpers.
   - Add as many daily, weekday, or weekend windows as your tariff includes (overnight wrap-around such as `23:30–05:30` is handled automatically), then click **Submit**.

![Off-Peak Tariff Periods Configuration](images/config-offpeak-periods.png)

6. **Reconfiguring Later (Configuration Hub):**
   - Open **Settings → Devices & services → GridIQ → Configure** to jump directly to any of the four sections: **Inverter, Battery & Grid**, **Tariffs, Forecasts & Load Exclusions**, **Off-Peak Tariff Periods**, or **Heat Pump & Thermal Modeling**.
   - On **Inverter, Battery & Grid**, toggle **Auto-populate all inverter, battery & grid entities from Victron GX on submit** ON and click **Submit** at any time to re-scan and fill your Victron GX entities in place.
   - After clicking **Submit** on any section, choose **Return to Configuration Menu** to edit another page in the same session, or **Save & close** to apply all staged changes.

![GridIQ Configuration Hub Menu](images/config-hub-menu.png)

7. **Auto-Created Native Sensors & Home Assistant Energy Dashboard:**
   - GridIQ automatically creates **Total Home Demand Power**, **Total Grid Power**, **Daily Grid Import Energy**, and **Daily Grid Export Energy** under the **GridIQ Energy Controller** device. The two daily energy counters persist across restarts, reset at midnight, and can be added directly to Home Assistant's **Energy Dashboard**.
8. **Add the Lovelace cards** to a dashboard:
   - `type: custom:gridiq-card` (Live, Agenda, Rates, Solar, Controls)
   - `type: custom:gridiq-thermal-card` (Thermal Overview, Tuning & Calibration — optional if Heat Pump is enabled)
9. Confirm **Source: Native** appears in green at the bottom of the **Agenda** tab.
10. Leave **GridIQ Dispatcher** paused for the first 24 hours if you want to observe the simulated plan in **Agenda** before allowing live inverter control.

---

## 2. How GridIQ Learns (and How to Seed Day-1 Values)

GridIQ uses five adaptive models. Every model works out of the box with safe defaults and self-calibrates automatically, or you can seed starting estimates on Day 1 for faster accuracy.

### A. Solar Damping (`AdaptiveDamping`)

Solcast forecasts do not account for local trees, chimneys, or horizon shading. GridIQ builds a 24-hour attenuation curve (`0.000`–`1.000`) comparing actual hourly PV against Solcast predictions.

- **Cold-start default:** `1.000` (no attenuation) for every hour.
- **Automatic learning:** Runs nightly at `00:01` once completed PV days are recorded.
- **Recommended starting settings (Solar tab):**
  - **Damping History:** `10 days` (shorter = adapts faster to seasonal sun angle; longer = smoother against cloudy weeks).
  - **Damping Delta Scale:** `0.33` (controls how aggressively each day's error shifts the hourly factor).
  - **Solcast API Write:** Leave **OFF** initially so damping runs locally inside GridIQ. Turn **ON** once the 24-hour curve looks stable if you want GridIQ to push those factors back to the Solcast integration.
- **Manual bootstrap:** After at least 1–2 clear days of generation, click **Tune Solcast** on the **Solar** tab to generate your first shaded-hour curve immediately.

![Adaptive Solar Damping](images/solar-damping.png)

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
- **Where it lives:** Stored as a 24-element array (`00:00` through `23:00`) in GridIQ storage (`hourly_load_profile`). Once seeded—or after 3–5 days of normal running—your **Daily Energy Pace** chart and **Home Demand** perimeter shimmer will track your household accurately.

---

### C. Passive Battery Capacity & Round-Trip Efficiency Learner

GridIQ passively measures your real-world usable battery capacity (`sensor.gridiq_energy_controller_learned_battery_capacity`) and Round-Trip Efficiency (`sensor.gridiq_energy_controller_learned_battery_rte`) during everyday cycling:

- **Usable Capacity (`kWh`):** Logged after any continuous single-direction charge or discharge swing of at least `25%` SoC (`|P_DC| ≥ 0.4 kW`) that falls within `±15%` of your nominal battery capacity.
- **Round-Trip Efficiency (`RTE %`):** Arms when charging starts (`P_DC ≥ 0.5 kW`), requires at least a `+25%` SoC rise, and completes once the battery discharges back within `±1.0%` of its starting SoC within `36 hours`.
- **Restart behavior:** Completed learned values and sample histories persist permanently in storage; in-progress tracking cycles reset on a Home Assistant restart and resume automatically on the next qualifying charge cycle.
- **Applying learned values:** Once you have several clean samples, turn on **Apply Learned Battery Parameters** on the **Controls** tab to feed learned capacity and RTE directly into the overnight target planner and 48-hour simulator.

---

### D. Thermal Envelope: Heat Pump Profiles, HTC & Time Constant ($\tau$ / Tau)

If you enable the Heat Pump module, select your heat pump model in **Configure → Heat Pump & Thermal Modeling** (or anytime on the **GridIQ Thermal** card) to apply calibrated 48-point EN 14511 COP/EER lookup matrices (`-7°C` to `17°C` ambient × `25°C` to `60°C` flow) and minimum compressor modulation limits:

- **Supported Built-In Profiles:** Vaillant aroTHERM plus (`5 / 7 / 10 / 12 kW`), Mitsubishi Ecodan R32 (`8.5 / 11.2 kW`), Daikin Altherma 3 R32 (`8 kW`), Samsung EHS Mono HT Quiet (`8 kW`), Grant Aerona³ R32 (`10 kW`), and **Generic / Custom ASHP**.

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
- **Measure your real $\tau$:** On a cool evening (outdoor temp below `10°C`), open **GridIQ Thermal → Tuning & Calibration** and click **Decay Test**. GridIQ arms an automated passive cooling window at sunset, pauses heating overnight, measures the true exponential cooling curve, and updates `home_tau` at sunrise.
- **Optional Emitter & Mass Calibration:** Use **Emitter Test** (holds `35°C` flow to measure radiator/UFH output) and **Step Test** (short heating pulse to validate thermal mass response) during steady weather.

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
- **Automatic calibration:** Turn on **Solar Gain Calibrator** in **GridIQ Thermal → Tuning & Calibration** and set **Solar Lag Filter (Alpha)** to `0.35–0.50` (lower = smoother, slower drift; higher = faster learning on bright days). GridIQ logs each qualifying sunny hour under **Recent Calibration Runs** and refines `solar_gain_coefficient` automatically.

---

### F. Seeding Values Directly (`gridiq.seed_models`)

You do not need to wait 1–2 weeks for GridIQ to self-calibrate or edit `.storage` files manually. Open **Developer Tools → Actions**, choose **GridIQ: Seed Adaptive Models** (`gridiq.seed_models`), and supply only the values you want to seed — any omitted fields are left untouched.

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

You can tune how GridIQ treats your battery on the **Controls** tab:

![GridIQ Controls Tab](images/controls-tab.png)

- **Gentle Off-Peak Charging (`Spread + 1h Balance Hold`):**
  - When **ON** (default), GridIQ calculates a steady bulk charge rate across your off-peak window (covering both battery deficit and overnight household load) so the pack reaches its target SoC (`95%` Mon–Sat, `100%` on **Sundays** for BMS calibration) **1 hour before** the off-peak window closes.
  - During the final hour (marked with a `HOLD` badge in **Agenda**), GridIQ holds target SoC with light float/absorption current so cells can balance cleanly before peak rates resume.
  - Short secondary off-peak windows (`< 3 hours`), **Intelligent Go Smart Slots**, and **Free Electricity** sessions automatically charge at full `Max Charge Rate` to capture every available kWh.
- **Apply Learned Battery Parameters:**
  - Switches the overnight target calculator and 48-hour optimizer from your manual nominal sliders to GridIQ's passively learned usable capacity (kWh) and Round-Trip Efficiency (%).
- **Battery Wear Cost (`£/kWh`):**
  - Adds a configurable degradation cost (default `2.00p/kWh` / `£0.0200/kWh`) to battery discharge decisions inside the 48-hour optimizer without distorting your cash billing ledger.
  - Estimate your pack's exact figure using:
    $$\text{Wear Cost (£/kWh)} = \frac{\text{Pack Replacement Cost (£)}}{\text{Usable Capacity (kWh)} \times \text{Rated Cycle Life} \times \text{Depth of Discharge}}$$
  - Set to `0.00p` for pure cash-flow optimization, or raise to `3.00p–5.00p` to skip marginal export slots and preserve cycle life.
- **Peak Arbitrage Top-Up:**
  - When **ON**, allows just-in-time daytime charging at peak import rates ahead of extreme Agile export spikes that exceed `Peak Buy ÷ RTE × (1 + Profit Margin) + Wear Cost`.

---

## 4. Reading the Dashboard & Agenda

### Live Tab

![GridIQ Live Dashboard](images/dashboard-overview.png)

- **Battery Bar Ticks:** The **amber tick** marks the Dynamic Reserve Floor (energy reserved to carry the home to the next cheap/free window); the **purple tick** marks the simulated plan SoC right now.
- **Solar & Home Demand Perimeter Shimmer:** Smoothly shifts from **Red** (under-producing solar or over-consuming power) through **Amber** (on target) to **Green** (outperforming forecast). Hover either tile to see the exact `Actual kW vs. Predicted kW (% variance)` comparison.
- **Manual Overrides & Storm Prep:** Toggle **GridIQ Dispatcher** OFF on the **Controls** tab to lock a manual Victron Inverter mode or **ESS Minimum SoC** floor (e.g., `80%` ahead of a storm) without GridIQ overwriting it.

### Agenda & Rates Tabs

| Agenda & "Why" Explanations | Agile Rates & Spike Trigger |
| :---: | :---: |
| ![GridIQ Agenda](images/agenda-schedule.png) | ![GridIQ Rates](images/rates-curve.png) |

- **Metered Actuals (`ACT`) vs. Forecast:** Past half-hour slots stitch your real metered import/export and SoC (`ACT` badge) seamlessly into the live forecast from the last simulation run.
- **Cell-Balancing Hold (`HOLD`):** Highlights the final 1-hour balancing window at the end of main overnight charge blocks.
- **Tap or Hover for "Why" (`💡`):** Hover over any row on desktop—or tap any row on mobile/tablet—to expand a plain-English explanation showing the exact break-even math, gentle charge target, or runway floor protection behind that slot.

---

## 5. Victron GX Troubleshooting Tips

- **VE.Bus Inverter Mode entity:** Confirm **Victron GX VE.Bus Inverter Mode Entity** points to your MultiPlus/Quattro mode `select` entity (options: `on`, `off`, `charger_only`, `inverter_only`), not a charger or ESS mode selector.
- **Stale entity mappings after switching from Modbus to Victron GX:** Open **Configure → Inverter, Battery & Grid**, toggle **Auto-populate all inverter, battery & grid entities from Victron GX on submit** ON, click **Submit** to refresh every field in place, verify the selections, then click **Submit → Save & close**.
- **Dashboard card not updating after an upgrade:** Hard-refresh your browser (`Ctrl + Shift + R` / `Cmd + Shift + R`) or reset the Companion App frontend cache (**Settings → Companion App → Debugging → Reset frontend cache**).
