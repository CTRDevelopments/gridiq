# GridIQ User Guide

GridIQ coordinates battery storage, solar generation, dynamic tariffs (Octopus Agile / Intelligent Go), and heat pump thermal mass in a single self-contained Home Assistant integration.

## 1. First-Time Setup Checklist

1. **Install via HACS** and restart Home Assistant.
2. Go to **Settings → Devices & services → Add Integration → GridIQ**.
3. Map your core telemetry sensors (battery SoC, battery power, PV power, daily PV, grid power, home load, and inverter registers).
4. **Add the Lovelace cards** to a dashboard:
   - `type: custom:gridiq-card` (Live, Agenda, Rates, Solar, Controls)
   - `type: custom:gridiq-thermal-card` (Thermal Overview, Tuning & Calibration — optional if Heat Pump is enabled)
5. Confirm **Source: Native** appears in green at the bottom of the **Agenda** tab.
6. Leave **GridIQ Dispatcher** paused for the first 24 hours if you want to observe the simulated plan in **Agenda** before allowing live Modbus control.

---

## 2. How GridIQ Learns (and How to Seed Day-1 Values)

GridIQ uses four adaptive models. Every model works out of the box with safe defaults and self-calibrates over 7–14 days, or you can seed starting estimates on Day 1 for faster accuracy.

### A. Solar Damping (`AdaptiveDamping`)

Solcast forecasts do not account for local trees, chimneys, or horizon shading. GridIQ builds a 24-hour attenuation curve (`0.000`–`1.000`) comparing actual hourly PV against Solcast predictions.

* **Cold-start default:** `1.000` (no attenuation) for every hour.
* **Automatic learning:** Runs nightly at `00:01` once completed PV days are recorded.
* **Recommended starting settings (Solar tab):**
  * **Damping History:** `10 days` (shorter = adapts faster to seasonal sun angle; longer = smoother against cloudy weeks).
  * **Damping Delta Scale:** `0.33` (controls how aggressively each day's error shifts the hourly factor).
  * **Solcast API Write:** Leave **OFF** initially so damping runs locally inside GridIQ. Turn **ON** once the 24-hour curve looks stable if you want GridIQ to push those factors back to the Solcast integration.
* **Manual bootstrap:** After at least 1–2 clear days of generation, click **Tune Solcast** on the **Solar** tab to generate your first shaded-hour curve immediately.

---

### B. Hourly Energy Usage Profile (`hourly_load_profile`)

GridIQ uses a 24-hour rolling base-load profile (kWh per hour, excluding EV and heat pump spikes when quarantined) to calculate dynamic battery runway floors and overnight charge targets.

* **Cold-start default:** `1.0 kWh/hr` across all 24 hours (`24 kWh/day`).
* **Automatic learning:** Updates automatically as `daily_energy_hourly_usage` records each completed hour.
* **How to estimate a Day-1 seed:** Pull a typical non-EV day from your smart meter app or Home Assistant Energy Dashboard and group into four blocks:
  * **Overnight (`00:00–06:00`):** Typical UK base load `0.25–0.50 kWh/hr`
  * **Morning (`06:00–09:00`):** `0.80–1.50 kWh/hr`
  * **Daytime (`09:00–16:00`):** `0.50–1.00 kWh/hr`
  * **Evening Peak (`16:00–22:00`):** `1.20–2.50 kWh/hr`
* **Where it lives:** Stored as a 24-element array (`00:00` through `23:00`) in GridIQ storage (`hourly_load_profile`). Once seeded—or after 3–5 days of normal running—your **Daily Energy Pace** chart and **Home Demand** perimeter shimmer will track your household accurately.

---

### C. Thermal Envelope: HTC & Time Constant ($\tau$ / Tau)

If you enable the Heat Pump module, GridIQ models indoor temperature drift using two building physics constants:

1. **Design HTC (`W/K`):** Your home's heat loss rate per degree of indoor–outdoor temperature difference.
   * **How to seed:** Take your heat-loss calculation (e.g., Heat Geek / MCS survey) and divide **Design Heat Loss (W)** by **Design $\Delta T$** (usually `21°C - (-3°C) = 24 K`).
   * *Example:* A `7,200 W` design heat loss at `-3°C` gives `7200 / 24 = 300 W/K`.
2. **Time Constant $\tau$ (`hours`):** How slowly your home cools when heating turns off (thermal mass divided by heat loss).
   * **Day-1 seed guide:**
     | Home Construction | Typical Seed $\tau$ |
     | :--- | :--- |
     | Older / timber frame / low thermal mass | `25–45 h` |
     | Standard cavity wall with radiators | `50–80 h` |
     | Well-insulated masonry / screed UFH | `80–120 h` |
   * **Measure your real $\tau$:** On a cool evening (outdoor temp below `10°C`), open **GridIQ Thermal → Tuning & Calibration** and click **Decay Test**. GridIQ arms an automated passive cooling window at sunset, pauses heating overnight, measures the true exponential cooling curve, and updates `home_tau` at sunrise.
   * **Optional Emitter & Mass Calibration:** Use **Emitter Test** (holds `35°C` flow to measure radiator/UFH output) and **Step Test** (short heating pulse to validate thermal mass response) during steady weather.

---

### D. Passive Solar Gain Coefficient ($\gamma$, W/kW)

Passive solar gain estimates how many Watts of free space heating enter your windows for every `1 kW` of PV generation on your roof—preventing the heat pump from overheating the house on sunny mornings.

* **Day-1 seed guide:**
  | Glazing & Orientation | Typical Seed (`W/kW`) |
  | :--- | :--- |
  | Mostly north/east glazing or heavy shading | `150–250 W/kW` |
  | Average mixed-aspect UK home | `250–350 W/kW` |
  | Large south/west glazing or conservatory | `400–600 W/kW` |
* **Automatic calibration:** Turn on **Solar Gain Calibrator** in **GridIQ Thermal → Tuning & Calibration** and set **Solar Lag Filter (Alpha)** to `0.35–0.50` (lower = smoother, slower drift; higher = faster learning on bright days). GridIQ logs each qualifying sunny hour under **Recent Calibration Runs** and refines `solar_gain_coefficient` automatically.

---

### E. Seeding Values Directly (`gridiq.seed_models`)

You do not need to wait 1–2 weeks for GridIQ to self-calibrate or edit `.storage` files manually. Open **Developer Tools → Actions**, choose **GridIQ: Seed Adaptive Models** (`gridiq.seed_models`), and supply only the values you want to seed — any omitted fields are left untouched.

#### Example 1: Seed a Single Parameter (e.g., Passive Solar Gain)

```yaml
action: gridiq.seed_models
data:
  solar_gain_coeff: 478.4
  recalculate_now: true

---

## 3. Reading the Live Dashboard

* **Battery Bar Ticks:** The **amber tick** marks the Dynamic Reserve Floor (energy reserved to reach the next cheap/free window); the **purple tick** marks the simulated plan SoC right now.
* **Solar & Home Demand Perimeter Shimmer:** Smoothly shifts from **Red** (under-producing solar or over-consuming power) through **Amber** (on target) to **Green** (outperforming forecast). Hover either tile to see the exact `Actual kW vs. Predicted kW (% variance)` comparison.
* **Manual Overrides & Storm Prep:** Toggle **GridIQ Dispatcher** OFF on the **Controls** tab to lock a manual Victron Inverter mode or **ESS Minimum SoC** floor (e.g., `80%` ahead of a storm) without GridIQ overwriting it.
