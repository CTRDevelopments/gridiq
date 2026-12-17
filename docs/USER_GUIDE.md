# GridIQ Energy Controller — Complete User Guide (`v0.8.0-beta.16`)

---

## 1. Quick Start & Installation

1. **Choose Your Branch:**
   * **`dev` branch:** Pre-releases (`v0.8.0-beta.x`) containing the latest features, 3D visualisations, What-If Sandbox, KPI Auto-Optimizer, and 12-Month ROI Simulator.
   * **`main` branch:** Frozen stable release (`v0.7.4`).
2. **Install via HACS:** Add the repository as a custom integration, download **GridIQ Energy Controller**, and restart Home Assistant.
3. **Refresh Frontend Cache After Every Update:**
   * **Desktop Browser:** Hard refresh (`Ctrl+Shift+R` on Windows/Linux, `Cmd+Shift+R` on macOS).
   * **HA Companion App:** **Settings → Companion App → Debugging → Reset frontend cache**, then pull down to refresh.

![GridIQ Live Overview](images/dashboard-overview.png)

---

## 2. Configuration Hub & Hardware Setup Tips

Open **Settings → Devices & Services → GridIQ Energy Controller → Configure** to step through the setup menu:

| Configuration Hub | Inverter / GX Setup | Off-Peak Periods |
|---|---|---|
| ![Config Hub](images/config-hub-menu.png) | ![Inverter Setup](images/setup-inverter-gx.png) | ![Off-Peak Periods](images/config-offpeak-periods.png) |

### 2.1 Inverter, Battery & DNO Limits
* Map your battery **SoC (%)**, **Charge/Discharge Power (W)**, **Grid Power (W)**, **House Load (W)**, **Solar PV (W)**, and **Battery Temperature (°C)**.
* Set your physical **Battery Capacity (kWh)**, **Max Charge Rate (kW)**, and regulatory **DNO Max Export Rate (kW)**.

### 2.2 EV Charger Setup Tips (Victron EVCS & 22 kW 3-Phase)
* Map **`number.<charger>_charge_current_setpoint`** rather than static `max_charging_current` so GridIQ can dynamically modulate current safely.
* Set **EV Charger autostart → Disabled** in Victron/charger settings to prevent unwanted full-power plug-in surges (such as 22 kW onboard chargers pulling immediately on plug-in).
* Use the single **Free Energy Import Cap** slider on the Energy card (**Controls → Hardware & Limits**) to share your grid cap cleanly between the battery and EV.

| EV Live Card | EV Fleet & Controls |
|---|---|
| ![EV Live](images/ev-card-live.png) | ![EV Fleet](images/ev-card-fleet.png) |

### 2.3 Heat Pump & Thermal Twin (Optional)
* Enable the Heat Pump adapter to let GridIQ calibrate building heat loss (`HTC`), thermal mass (`Tau`), solar gain (`Gamma`), `EN 14511` COP curves, and DHW schedules.
* Enable **HP Battery Quarantine** if you want to prevent heavy heat-pump defrost/heating cycles from draining battery energy earmarked for peak export arbitrage.

![Thermal Card](images/thermal-card.png)

---

## 3. Dashboard Tour

### 3.1 Live Tab & Agenda Tab
* **Live Tab:** Shows real-time power flow, current dispatch mode, **System Control Mode** (with two-step inline confirmation: `Tap a mode to confirm`), and the **`🧠` Brain Summary** explaining GridIQ's current action in plain English.
* **Agenda Tab:** Displays the rolling 48-hour schedule across **Today + Tomorrow**, including cross-day DP foresight, planned exports, overnight charge targets, and active **Grid Flexibility** events.

| Agenda Schedule | Cross-Day DP Foresight |
|---|---|
| ![Agenda](images/agenda-schedule.png) | ![DP Foresight](images/dp-cross-day-foresight.png) |

### 3.2 Controls Tab (Collapsible Accordions)
All settings are grouped into clean collapsible accordions with live summary pills:
* **`Hardware & Limits`** — Battery capacity, charge/export limits, and **Free Energy Import Cap**.
* **`Battery Health & Learning`** — **Off-Peak Charge Mode** (`Gentle (Spread)` / `Just-In-Time` / `Full Rate`), **Weekly 100% Balance Hold** (1-hour hold at 100% only), and **7×6 SoC × Temperature** BMS rate learning.
* **`Household Load Learning`** — 35-day Weekday/Weekend split, residual HDD/CDD thermal scaling, live drift, and interactive 3D/2D plots (Section 6).
* **`Battery Economics`** — **Battery Wear Cost (`p/kWh`)**, **High-SoC Dwell Penalty (`p/kWh/h`)**, and **Minimum Profit Margin (`%`)**.
* **`Grid Flexibility`** — Octoplus/Axle auto-discovery, Auto-Join, and baseline status (Section 5).
* **`Tariff Rate Source` & `System Actions`** — Live/comparison tariff pairing and safe system controls.

| Controls Accordions | Expanded Controls |
|---|---|
| ![Controls Accordions](images/controls-accordions.png) | ![Controls Tab](images/controls-tab.png) |

| 3D Battery Rate Surface | Battery Learning Heatmap |
|---|---|
| ![Battery Learning 3D](images/battery-learning-3d.png) | ![Battery Learning Heatmap](images/battery-learning-heatmap.png) |

---

## 4. Solar Tab — 3D Sky Obstruction Map & Solar Damping

The **Solar** tab combines solar damping into a single 3-tab **`Solar Damping & Sky Map`** card:

1. **`3D Sky Map` (Default View):** Drag-to-orbit **`Sun Azimuth (60° E → 180° S → 300° W)` × `Sun Elevation (0° → 65°)` → `Transmittance (0–100%)`** mesh powered by Home Assistant's built-in `sun.sun` coordinates (zero extra config) and backed by a persistent 84-cell `solar_sky_grid` in `.storage/gridiq_data`.
   * Dips reveal real skyline obstructions (trees, chimneys, roofs) that your panels clear as the sun climbs higher in spring and summer.
   * **Solid white borders** mark measured sky cells; **dashed borders** mark projected bands. A **gold arc** traces today's sun path with a glowing **live sun pin**.
2. **`Shading Profile` (2D):** Opens in an automatic **`Daylight`** zoom (`first solar hour − 1h` to `last solar hour + 1h`) with a **`Daylight` / `24h`** toggle. Bars are colour-coded by transmittance severity (**emerald/cyan** `≥ 95%`, **amber** `60–94%`, **coral** `< 60%`) with ghosted red shading-loss caps to `100%`, today's translucent **Solcast kW curve**, dimmed night ghost rails, and a dashed **`Now`** marker.
3. **`Recent Changes` (2D):** Diverging percentage-point delta bars anchored flush to an explicit **`0%`** baseline with rounded `%` Y-ticks and mini value labels (`+6.1%`, `-0.4%`).

| 3D Sky Obstruction Map | Shading Profile (2D) |
|---|---|
| ![Solar 3D Sky Map](images/solar-damping.png) | ![Solar Shading Profile](images/solar-shading-profile.png) |

---

## 5. Grid Flexibility & VPP (Octopus Octoplus & Axle Energy)

* **BottlecapDave `v19.x` Setup:** `octoplus_power_up` and `octoplus_power_down` entities ship **disabled by default** in BottlecapDave. Enable them in **Settings → Devices & Services → Octopus Energy** before GridIQ auto-discovers them.
* **Rolling 48-Slot Baseline:** Tracks your Octopus weekday/weekend baseline automatically alongside your Octopoints balance.
* **Automatic Session Cap Distinction:**
  * **Octopus Weekend Happy Hours (`WEEKEND_HAPPY_HOUR`):** Automatically enforce the shared **`16.0 kWh/h`** import cap (scaling cleanly across multi-hour windows).
  * **Power Up (`TURN_UP`) & Axle VPP Sessions:** Automatically uncapped.
* **Auto-Join vs. Manual:** Use one-tap **Join** on active/upcoming event cards, or enable **Auto-Join** in **Controls → Grid Flexibility**.

![Grid Flexibility Panel](images/flexibility-panel.png)

---

## 6. Smart Household Load Learning & 3D Load Surface

Located inside **Controls → Household Load Learning** with a live summary pill (`Wk / We kWh · Thermal Slope · Live Drift`):

* **35-Day Weekday / Weekend Split:** Stores 35 rolling days of residual household load with a 14-day exponential recency half-life and symmetric outlier rejection (automatically discarding both away-from-home days and freak one-off spikes).
* **Automatic Public Holiday Detection:** Add Home Assistant's built-in **Workday** integration (`days_offset: 0` for today and `days_offset: 1` for tomorrow). Bank holidays and non-working weekdays automatically use the **Weekend** curve.
* **Residual HDD/CDD Thermal Scaling:** Fits constrained piecewise Heating (`< 15.5 °C`) and Cooling (`> 22.0 °C`) slopes strictly on residual household load (EV, heat pump, and solar diverter already subtracted). Auto-gates to **`Flat (HP Sep.)`** when temperature spread or correlation is weak so heat-pump homes never double-count space heating.
* **3 Crash-Proof Persistent Controls:**
  * **Smart Load Forecaster** (`ON`/`OFF`, default `ON` — switch `OFF` to compare against legacy flat rolling average).
  * **Load Forecast Scaling** (`80%–130%`, step `5%`).
  * **Live Load Drift Cap** (`0%–40%`, step `5%`, `0%` = Off — decays linearly back to `1.00×` over 8 hours without distorting tomorrow's forecast).

| 3D Load Surface (`Hour × Temp`) | 2D Curves View |
|---|---|
| ![Load Learning 3D](images/load-learning-3d.png) | ![Load Learning 2D](images/load-learning-2d.png) |

---

## 7. Rates Tab — What-If Sandbox & Auto-Optimize KPI

![Rates Curve](images/rates-curve.png)

The **Rates** tab keeps the pairing picker, 4 KPI tiles, and Rate Curve at the top, followed by two collapsible accordions:
1. **`What-If Scenario Sandbox & Strategy Optimizer`**
2. **`Half-Hourly Rate Schedule`** *(with the `Export`, `Peak Top-Up`, and `Charge` icon legend neatly inside the accordion body)*

### 7.1 Mode 1 — `What-If Sandbox` (`SANDBOX — READ-ONLY`)
* Runs **100% stateless in memory** inside Home Assistant's executor thread—zero writes to live controls, storage, or hardware, even while live dispatch stays on `Auto`.
* **One-Tap Presets:** `Reset to Live`, `Double Battery`, `No Export (0 kW)`, `Cold Snap (−5°C)`, `Cloudy Day (50% PV)`, `65p Spike Replay`, and `EV +40 kWh`.
* **3 Parameter Sub-Tabs:** **`Strategy (Safe)`**, **`Hardware & DNO`** *(hypothetical only)*, and **`Tariff & Weather`** *(full-catalog tariff swaps, solar scaling, outdoor temp shift, extra overnight EV kWh, Free Energy / Power Up injections, and `65p` spike replay)*.
* **Explicit Two-Step `Apply Strategy to Live`:** Enforced by a strict server-side allowlist (`SAFE_STRATEGY_META`) that physically rejects hardware/DNO keys. Inline confirmation itemises every safe change as **`Setting: Old → New`** plus a chip naming any skipped hypothetical overrides.

### 7.2 Mode 2 — `Auto-Optimize KPI`
* Evaluates **Today + Tomorrow (48 hours)** using a **2-stage coordinate descent search** across:
  * **Max Grid Charge SoC:** `80%`, `85%`, `90%`, `95%`, `100%`
  * **End-of-Day Min SoC:** `10%`, `15%`, `20%`, `25%`, `30%` *(hard minimum `10%`)*
  * **Solar Forecast Estimate:** `P10`, `Auto (Risk-Blended)`, `P50`, `P90`
  * **Off-Peak Charge Mode:** `Gentle (Spread)`, `Just-In-Time (Late Start)`, `Full Rate (Immediate)`
  * **Peak Arbitrage Top-Up:** `OFF`, `ON`
  * **Minimum Profit Margin:** `0%`, `5%`, `10%`, `20%`
* **Chemistry & Hardware Strictly Frozen:** `high_soc_dwell_penalty`, `battery_wear_cost`, inverter/DC efficiencies, battery capacity, and DNO limits are **never** altered by Mode 2.
* **Open-Loop P10 Cloud Stress Replay:** Freezes each candidate's committed 96-slot schedule and replays it open-loop (zero hindsight re-charging) against **`P10` solar + `+15%` household load**, penalising under-charging when afternoon clouds hit.
* **Controls:** **`Strategy Risk-Profit Appetite`** slider (`0% Protective` · `50% Balanced` · `100% Profit-First`) and **`Daily Auto-Optimize (16:15)`** switch (default **`OFF`**; `£0.08` anti-churn hysteresis).

### 7.3 Unified Results Layout (Both Modes)
Both Mode 1 and Mode 2 share a **`🧠` Brain Summary**, identical 4-tile KPI grid with plain-English hover tooltips (**`48H NET (EXPECTED)`**, **`CLOUDY-DAY RISK (P10)`**, **`VS NO-BATTERY (48H)`**, **`LONGEVITY (48H)`**), **`Setting: Old → New`** change chips, and the **48-Hour SoC & Export Trajectory Overlay SVG**.

| Mode 1 — What-If Sandbox | Mode 2 — Auto-Optimize KPI |
|---|---|
| ![What-If Sandbox](images/whatif-sandbox.png) | ![Auto-Optimize KPI](images/whatif-auto-optimize.png) |

---

## 8. Rates Tab — 12-Month Annual What-If & ROI Simulator

Select the **`12-Month ROI`** pill inside **Rates → What-If Scenario Sandbox & Strategy Optimizer**.

### 8.1 Data Sources, Caching & Speed
* **Historical Weather:** Trailing 12 months of hourly `temperature_2m`, `shortwave_radiation`, and `global_tilted_irradiance` from **Open-Meteo** (`archive-api.open-meteo.com/v1/archive`, cached in `.storage/gridiq_data` for **30 days** with a deterministic latitude-aware seasonal fallback when offline).
* **Historical Dynamic Tariffs:** Trailing 12 months of regional **Octopus Agile** half-hourly rates from **`api.oegb-kraken.energy`** (cached for **30 days**, falling back to your current tariff shape if unavailable).
* **Simulation Speed:** **`Fast (48 sample days)`** (4 stratified days per month weighted to `365.0` calendar days, ~3–5 s) or **`Full Year (365 days)`**. A live pulsing **`% complete`** pill tracks progress across all annual tasks.

### 8.2 The 4 Counterfactuals
1. **No PV / No Battery** (pure grid import + standing charges)
2. **PV Only** (direct self-consumption + spill export)
3. **PV + Battery (Dumb Timer)** (fixed off-peak timer, zero export arbitrage)
4. **PV + Battery + GridIQ** (full DP optimisation with calibrated **Heat Pump + DHW**, **Weekday/Weekend + HDD/CDD load**, **EV smart charging**, **3D Sky Map** attenuation, and **seasonal battery cold-taper**)

### 8.3 Multi-Year Payback & Battery Fade Assumptions
To keep payback projections honest rather than assuming zero battery ageing over 15 years, the multi-year cashflow model calculates annual capacity fade from your simulated **cycles/year** and **hours dwelling above `90%` SoC**, alongside your configured **Electricity Price Inflation (`%/yr`)**:

| Battery Chemistry | Calendar Fade | Cycle Fade | Calibration Example (`260 cycles/yr`) |
|---|---|---|---|
| **LFP** *(default)* | **`0.8% / yr`** (`0.008`) | **`0.0035% / cycle`** (`0.000035`) | **`1.75% / yr` total fade** → **`82.5%` Year-10 SoH**; **`5.8 yrs` payback** on a sample `£12,000` system saving `£2,000/yr` at `3%/yr` inflation. |
| **NMC** | **`1.4% / yr`** (`0.014`) | **`0.009% / cycle`** (`0.00009`) | Higher fade rate → **`65.0%` SoH floor**; **`6.0 yrs` payback** on the same `£12,000` / `£2,000/yr` / `3%` inflation example. |

> **Calibration Note:** Earlier prototype LFP constants (`0.009` calendar + `0.000075`/cycle) yielded `71.0%` Year-10 SoH at `260 cycles/yr`—more aggressive than modern residential LFP packs. In `v0.8.0-beta.16`, LFP constants were recalibrated to **`0.008` calendar + `0.000035`/cycle** so simulated Year-10 health lands realistically inside the **`75–95%` SoH** band.

### 8.4 Visuals, Saved Runs & 1-Click Sweeps
* **Reality Band (Forecast-Error Haircut):** Defaults to **`8%`** to show an ideal perfect-foresight figure alongside a conservative real-world range.
* **3-View Annual Visual Card:** Toggle between **`2D Monthly`** (Bills £ / Energy kWh bars), drag-to-orbit **`3D Terrain`** (`Month × Hour` for `£/h`, `Surplus`, `SoC%`), and **`Payback & Streams`** (15-year cashflow SVG + Value-Stream breakdown).
* **Saved Run Comparison:** Pin up to **5 runs** to compare hardware upgrades or tariff switches side-by-side.
* **`4-Season Playbook`:** Runs Mode 2's open-loop P10 optimizer on Winter, Spring, Summer, and Autumn anchor days; apply the current season's winning knobs with explicit `Setting: Old → New` confirmation.
* **`Tariff Tournament & Sizing`:** Ranks major regional UK tariff pairings, sweeps **`0.5× / 1.0× / 1.5× / 2.0×`** battery capacity, and quantifies **`3.68 kW` (G98) vs. current vs. `15 / 30 kW`** DNO export value.

| 12-Month ROI (2D Monthly) | 12-Month ROI (3D Terrain) |
|---|---|
| ![Annual ROI 2D](images/annual-roi-2d.png) | ![Annual ROI 3D](images/annual-roi-3d.png) |

| Payback & 4-Season Playbook | Tariff Tournament & Sizing |
|---|---|
| ![Payback & 4-Season Playbook](images/annual-payback-playbook-seasonal.png) | ![Tariff Tournament & Sizing](images/annual-payback-playbook-tariff-tournament.png) |

---

## 9. Safety Invariants & Crash-Proof Persistence

* **Two-Step Inline Confirmation:** Switching to `Live` mode, pushing hardware overrides, or applying What-If / Optimizer recommendations always requires explicit inline confirmation.
* **Crash-Proof `persisted_controls`:** Every dashboard slider, switch, and select is saved into `.storage/gridiq_data` so settings survive startup crashes and reloads.
* **Adapter Conflict Detection:** Displays a clear warning banner if an external automation overrides GridIQ's inverter setpoint.

![Adapter Conflict Banner](images/adapter-conflict-banner.png)

---

## 10. Troubleshooting

| Issue | Resolution |
|---|---|
| **`Custom element doesn't exist`** | Hard-refresh your browser (`Ctrl+Shift+R` / `Cmd+Shift+R`) and reset the Home Assistant Companion App frontend cache (**Settings → Companion App → Debugging → Reset frontend cache**). |
| **Octoplus events not showing** | Ensure `octoplus_power_up` and `octoplus_power_down` are enabled in the BottlecapDave Octopus Energy integration (they ship disabled by default). |
| **Household Load Learning shows `Flat (HP Sep.)`** | Normal behaviour when recent outdoor temperature spread or correlation is weak—GridIQ intentionally avoids double-counting space heating on heat-pump homes. |
| **3D Sky Map shows dashed quads** | Expected until the sun traverses those azimuth/elevation cells across seasons; solid white borders appear automatically as real observations accumulate. |
| **EV surges on plug-in** | Map `charge_current_setpoint` instead of static `max_charging_current` and set **EV Charger autostart → Disabled**. |
| **Progress pill shows no plan count** | Reload the GridIQ integration (or restart Home Assistant) so the per-command WebSocket endpoints register cleanly. |
