# GridIQ Energy Controller — User Guide (`v0.8.0-beta.16`)

---

## 1. Quick Start & Safe Defaults

* **Target Branch:** Pre-releases (`v0.8.0-beta.x`) live on the `dev` branch; `main` remains frozen on `v0.7.4`.
* **After Updating via HACS:** Restart Home Assistant (or reload GridIQ), then hard-refresh your browser (`Ctrl+Shift+R` / `Cmd+Shift+R`) and reset the Home Assistant Companion App frontend cache (**Settings → Companion App → Debugging → Reset frontend cache**).
* **Crash-Proof Persistence:** All dashboard sliders, switches, and selects are mirrored into `.storage/gridiq_data` (`persisted_controls`) so settings survive startup errors or restarts.
* **EV Charger Tip (Victron EVCS):** Map `charge_current_setpoint` rather than static `max_charging_current` and set **EV Charger autostart → Disabled** to prevent unwanted full-power plug-in surges.

---

## 2. Solar Tab — 3D Sky Map & Solar Damping

The **Solar** tab presents a single 3-tab **`Solar Damping & Sky Map`** card:

1. **`3D Sky Map` (Default View):** Drag-to-orbit **`Sun Azimuth (60° E → 180° S → 300° W)` × `Sun Elevation (0° → 65°)` → `Transmittance (0–100%)`** mesh powered by Home Assistant's built-in `sun.sun` coordinates (zero extra setup).
   * Dips reveal real skyline obstructions (trees, chimneys, neighbouring roofs) that your array clears as the sun climbs higher in spring and summer.
   * **Solid white borders** mark measured sky cells; **dashed borders** mark projected bands. A **gold arc** traces today's sun path with a glowing live sun pin.
2. **`Shading Profile` (2D):** Opens in an automatic **`Daylight`** zoom (`first solar hour − 1h` to `last solar hour + 1h`) with a **`Daylight` / `24h`** toggle. Colour-coded bars (**emerald/cyan** `≥ 95%`, **amber** `60–94%`, **coral** `< 60%`) show ghosted shading-loss caps to `100%`, today's translucent Solcast kW curve, and a dashed **`Now`** marker.
3. **`Recent Changes` (2D):** Diverging percentage-point delta bars anchored flush to `0%` with rounded `%` Y-ticks.

---

## 3. Controls Tab — Smart Household Load Learning

Located inside **Controls → Household Load Learning**:

* **35-Day Weekday / Weekend Split:** Uses a 14-day exponential recency half-life with symmetric outlier rejection.
* **Bank Holiday Detection:** Install Home Assistant's built-in **Workday** integration (`days_offset: 0` / `1`) so public holidays automatically route to the **Weekend** curve.
* **Residual HDD/CDD Thermal Scaling:** Scales residual household load below `15.5 °C` (heating) or above `22.0 °C` (cooling). Automatically gates to `Flat (HP Sep.)` when temperature spread or correlation is weak so heat-pump homes never double-count heating.
* **Controls:** `Smart Load Forecaster` (`ON`/`OFF`), `Load Forecast Scaling` (`80%–130%`), and `Live Load Drift Cap` (`0%–40%`, decays linearly to `1.00×` over 8 hours).

---

## 4. Grid Flexibility & VPP (Octoplus & Axle Energy)

* **BottlecapDave `v19.x` Setup:** `octoplus_power_up` and `octoplus_power_down` entities ship disabled by default in BottlecapDave—enable them in Home Assistant before auto-discovery.
* **Automatic Cap Handling:**
  * **Octopus Weekend Happy Hours (`WEEKEND_HAPPY_HOUR`):** Automatically enforce the shared **`16.0 kWh/h`** import cap.
  * **Power Up (`TURN_UP`) & Axle VPP:** Automatically uncapped.

---

## 5. Rates Tab — What-If Sandbox & Auto-Optimize KPI (`beta.15`)

The **Rates** tab groups advanced analysis into two collapsible accordions: **`What-If Scenario Sandbox & Strategy Optimizer`** and **`Half-Hourly Rate Schedule`** (with the `Export`, `Peak Top-Up`, `Charge` legend inside the accordion body).

### Mode 1 — `What-If Sandbox` (`SANDBOX — READ-ONLY`)
Runs 100% stateless in memory with zero writes to live hardware or storage—even while live dispatch remains on **`Auto`**.
* **One-Tap Presets:** `Reset to Live`, `Double Battery`, `No Export (0 kW)`, `Cold Snap (−5°C)`, `Cloudy Day (50% PV)`, `65p Spike Replay`, and `EV +40 kWh`.
* **Apply Strategy to Live:** Strictly limited by the server-side `SAFE_STRATEGY_META` allowlist. Physical hardware and DNO overrides are always blocked. Two-step confirmation lists every changed setting as **`Setting: Old → New`**.

### Mode 2 — `Auto-Optimize KPI`
* Evaluates **Today + Tomorrow (48 hours)** using a 2-stage coordinate descent search across **Max Grid Charge SoC (`80%–100%`)**, **End-of-Day Min SoC (`10%–30%`)**, **Solar Estimate**, **Off-Peak Mode**, **Peak Top-Up**, and **Minimum Profit Margin**.
* **Chemistry & Hardware Frozen:** `high_soc_dwell_penalty`, `battery_wear_cost`, inverter/DC efficiencies, battery capacity, and DNO limits are **never** altered by Mode 2.
* **Open-Loop P10 Cloud Stress Replay:** Freezes each candidate's committed 96-slot schedule and replays it open-loop against **`P10` solar + `+15%` household load** with zero hindsight re-charging.
* **Unified Results:** Both Mode 1 and Mode 2 share the **`🧠` Brain Summary**, 4 KPI tiles (**48H NET**, **CLOUDY-DAY RISK (P10)**, **VS NO-BATTERY**, **LONGEVITY**), hover tooltips, and the **48h SoC & Export Trajectory** overlay SVG.

---

## 6. Rates Tab — 12-Month Annual What-If & ROI Simulator (`beta.16`)

Select the **`12-Month ROI`** pill inside the **Rates → What-If Scenario Sandbox & Strategy Optimizer** accordion.

### Data Sources & Caching
* **Weather:** Trailing 12 months of hourly `temperature_2m`, `shortwave_radiation`, and `global_tilted_irradiance` from **Open-Meteo** (`archive-api.open-meteo.com/v1/archive`), cached in `.storage/gridiq_data` for **30 days** (with a deterministic latitude-aware seasonal fallback when offline).
* **Dynamic Tariffs:** Trailing 12 months of regional **Octopus Agile** half-hourly rates from **`api.oegb-kraken.energy`**, cached for **30 days** (falling back to your current tariff shape if unavailable).
* **Simulation Speed:** Choose **`Fast (48 sample days)`** (4 stratified days per month weighted to `365.0` calendar days) or **`Full Year (365 days)`**. A live pulsing **`% complete`** pill tracks progress across all 3 annual tasks.

### 4 Counterfactuals & Physics
Every run compares:
1. **No PV / No Battery** (pure grid import + standing charges)
2. **PV Only** (direct self-consumption + spill export)
3. **PV + Battery (Dumb Timer)** (fixed off-peak timer, zero export arbitrage)
4. **PV + Battery + GridIQ** (full DP optimisation with calibrated **Heat Pump + DHW**, **Weekday/Weekend + HDD/CDD load**, **EV smart charging**, **3D Sky Map** attenuation, and **seasonal battery cold-taper**)

### Multi-Year Payback & Battery Fade Assumptions (Important)
To avoid overly optimistic "straight-line" payback numbers, the **15-year cashflow projection** models annual battery capacity fade from your simulated **cycles/year** and **hours dwelling above `90%` SoC**, alongside your configured **Electricity Price Inflation (`%/yr`)**:

| Battery Chemistry | Calendar Fade | Cycle Fade | Calibration Example (`260 cycles/yr`) |
|---|---|---|---|
| **LFP** *(default)* | **`0.8% / yr`** (`0.008`) | **`0.0035% / cycle`** (`0.000035`) | **`1.75% / yr` total fade** → **`82.5%` Year-10 SoH**; **`5.8 yrs` payback** on a sample `£12,000` system saving `£2,000/yr` at `3%/yr` inflation. |
| **NMC** | **`1.4% / yr`** (`0.014`) | **`0.009% / cycle`** (`0.00009`) | Higher fade rate → **`65.0%` SoH floor**; **`6.0 yrs` payback** on the same `£12,000` / `£2,000/yr` / `3%` inflation example. |

*Note on calibration:* Early LFP prototype constants (`0.009` calendar + `0.000075`/cycle) were found to be overly aggressive—producing `71.0%` Year-10 SoH at `260 cycles/yr`—and were recalibrated in `v0.8.0-beta.16` to **`0.008` cal + `0.000035`/cycle** so simulated LFP longevity aligns realistically with modern residential pack warranties (`75–95%` Year-10 SoH band).

### Additional `12-Month ROI` Tools
* **Reality Band (Forecast-Error Haircut):** Defaults to **`8%`** to show both an ideal perfect-foresight figure and a conservative real-world range.
* **3-View Annual Visual Card:** Toggle between **`2D Monthly`** (Bills £ / Energy kWh bars), drag-to-orbit **`3D Terrain`** (`Month × Hour` for `£/h`, `Surplus`, `SoC%`), and **`Payback & Streams`** (15-year cashflow SVG + Value-Stream breakdown).
* **Saved Run Comparison:** Pin up to **5 runs** to compare hardware upgrades or tariff switches side-by-side.
* **`4-Season Playbook`:** Runs Mode 2's open-loop P10 optimizer on Winter, Spring, Summer, and Autumn anchor days, letting you apply the current season's winning knobs via explicit `Setting: Old → New` confirmation.
* **`Tariff Tournament & Sizing`:** Ranks major regional UK tariff pairings, sweeps **`0.5× / 1.0× / 1.5× / 2.0×`** battery capacity, and quantifies **`3.68 kW` (G98) vs. current vs. `15 / 30 kW`** DNO export value.
