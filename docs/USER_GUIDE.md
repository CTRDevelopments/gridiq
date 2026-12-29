# GridIQ User Guide

Welcome to the **GridIQ Energy Controller** User Guide. This guide walks through setup, hardware mapping, daily operation, battery & thermal physics modeling, Lovelace dashboards, services, and safety behavior.

---

## 1. Prerequisites & Installation

- **Minimum Home Assistant Version:** `2024.12.0`
- **Recommended Companion Integrations:**
  - Your inverter/battery integration (e.g. **Victron GX / Victron MQTT**, **Victron Modbus**, **SolaX Modbus**, or any Home Assistant entity-based inverter).
  - **Solcast Solar** (optional, strongly recommended for P10/P50/P90 forecasts and adaptive hourly solar damping).
  - **Weather entity** with hourly forecasts (used for heat pump demand forecasting and outdoor-coupled battery temperature projection).
  - Account tariff integration such as **Octopus Energy (BottlecapDave)** (optional — GridIQ also fetches public regional Kraken rates automatically).

Install via **HACS** (`CTRDevelopments/gridiq`), restart Home Assistant, and add **GridIQ Energy Controller** from **Settings → Devices & Services → Add Integration**.

> **Upgrading from an earlier version:** GridIQ automatically migrates legacy entity `unique_id`s in place on startup without creating duplicate entities. After upgrading, perform a hard browser refresh (`Ctrl+F5` / `Cmd+Shift+R`) or clear the Home Assistant Companion App frontend cache so the updated Lovelace cards load cleanly.

---

## 2. Configuration Wizard & Options Flow

Every section can be revisited at any time via **Settings → Devices & Services → GridIQ Energy Controller → Configure**.

![GridIQ Options Hub Menu](images/config-hub-menu.png)

### 2.1 Inverter, Battery & Grid
1. **Inverter / Battery System:** Choose **Victron GX**, **Victron Modbus TCP**, **SolaX Modbus**, or **Generic Home Assistant Inverter**.
2. **Auto-Populate Entities:** Enable the auto-populate toggle when changing hardware or after upgrading to discover matching sensors and control entities automatically.
3. **Core Telemetry:**
   - **Battery State of Charge (%)** & **Battery Charge/Discharge Power (W/kW)** (with polarity invert toggle if your inverter reports positive discharge).
   - **Solar PV Power** & **Daily Solar PV Energy**.
   - **Grid Power** (single signed sensor, split Import/Export sensors, or 3-phase L1/L2/L3) and **Home Load Power** (derived automatically from energy balance if left blank).
4. **Optional Battery Physics & BMS Streams (Auto-Gated):**
   - **Battery / Min Cell Temperature Sensor (Optional):** Always map your **minimum cell temperature** (e.g. Victron `Minimum cell temperature`) rather than maximum cell temperature, because LFP/NMC BMSs enforce cold-charge cutoffs based on the coldest cell. Exact `0.0` readings from unpopulated probes are ignored and default safely to `20.0 °C`.
   - **Battery DC Voltage Sensor (Optional):** Live DC bus / battery voltage (`V`), required when your BMS limits are reported in Amps (`A`).
   - **BMS Charge / Discharge Current or Power Limit Sensors (Optional):** Read-only BMS limits (e.g. Victron DVCC `Charge current limit (CCL)` / `Discharge current limit (DCL)` in Amps, or SolaX `bms_charge_max_current` / `bms_discharge_max_current`). When mapped, GridIQ converts `A × V_dc` into kW (or reads W/kW directly) and populates your 7×6 rate curves even while idle.
   - *Capability auto-gating:* If your inverter does not expose temperature or BMS limit sensors, leave them blank—GridIQ automatically disables pack thermal learning and falls back to passive DC power learning with zero errors.
5. **Inverter Control Entities:**
   - **Victron GX:** Grid Setpoint (`number`), ESS Minimum SoC (`number`), VE.Bus Mode (`select`), and optional Grid Switch Position.
   - **Victron Modbus TCP:** Hub name, GX Slave ID (`100`), VE.Bus Slave ID (`227`), and optional **Register 2901 Minimum SoC readback sensor** (supports both raw `0.1%` scale such as `200 = 20%` and `%` scale).
   - **SolaX Modbus:** Choose **Auto-Detect** (prefers RAM-only Mode 1 Remote Control for zero EEPROM wear → Sofar HYD Passive Mode → Work Mode + Min SoC).
   - **Generic Home Assistant Inverter:** Map any combination of Work Mode `select`, Minimum SoC `number`, Charge/Discharge Power Limit `number`s, Force Charge/Discharge `switch`es, and custom mode option keywords.

![Inverter & BMS Configuration](images/setup-inverter-gx.png)

### 2.2 Tariffs, Region & Forecasts
- Enter your **UK Postcode** or select your **DNO Region** (`A–P`), pick your **Active Tariff Pairing**, and select any **Comparison Pairings** to evaluate side-by-side in the 48h DP simulator.
- Optionally map **Account Import / Export Rate sensors**, **Standing Charge**, **Intelligent Dispatching**, and **Free Energy Calendar** entities for exact account/loyal pricing.
- Choose **Solcast Today / Tomorrow** sensors and an optional polling schedule (`Disabled`, `30m`, `Hourly :30`, or daylight-only schedules).
- If using a **Custom Tariff**, configure your recurring windows under **Off-Peak Tariff Periods**.

![Off-Peak Tariff Periods](images/config-offpeak-periods.png)

### 2.3 Heat Pump & Thermal Modeling (Optional)
- **Control Backend:**
  - **Vaillant (eBUSd / MQTT):** Direct eBUSd control with optional explicit readback entities (`Operating Mode`, `Room Setpoint`, `Flow Setpoint`, `Heating Curve`) so GridIQ never guesses pre-existing settings.
  - **Generic Home Assistant Heat Pump:** Works with `myVAILLANT`, `MelCloud`, `Daikin`, `Nibe`, and standard HA `climate` / `water_heater` entities.
  - **Autonomous / Monitor-Only:** Zero hardware writes—runs the 24h heat demand forecast, DHW model, and **HP Battery Quarantine** while your heat pump stays on its native controller.
- **Heat Pump Model & COP Curve:** Pick your unit to load calibrated EN 14511 COP/EER specs (or select **Generic / Custom ASHP** to tune thermal capacity manually).
- **Sensors:** Map Hourly Weather Forecast, Average Indoor Temp, Outdoor Temp, HP Electrical Power, optional Thermal Output Power (unlocks **Live Measured COP**), Flow Temp, Cylinder Temp, and Room Temperature sensors.

### 2.4 EV Charging & Vehicles (Optional)
- **EV Charger Backend:** **Victron EVCS**, **Generic Home Assistant EV Charger**, or **Advisory / Monitor-Only**.
- **Vehicles (Up to 2 + Guest):** Select **Tesla (Custom / Fleet / Teslemetry / Tessie)**, **Porsche (Porsche Connect / My Porsche)**, or **Generic EV (Any Home Assistant Vehicle)**, choose **Supplier Smart-Managed** vs. **GridIQ Smart-Managed**, and map Plugged-In, Battery SoC, Location Tracker (geofence away-veto), and optional Wake/Refresh buttons.

---

## 3. Adding the Lovelace Dashboard Cards

GridIQ automatically registers its three custom cards—no manual Lovelace resource entry is required. Add a Manual card to any dashboard:

```yaml
type: custom:gridiq-card
title: GridIQ Energy
```

```yaml
type: custom:gridiq-ev-card
title: GridIQ EV
```

```yaml
type: custom:gridiq-thermal-card
title: GridIQ Thermal
```

---

## 4. Understanding the Energy Controller (`custom:gridiq-card`)

### 4.1 Live Tab
Displays your live battery SoC bar, dynamic reserve floor, real-time PV/Grid/Home/Battery power flows, today's live import spend, export rebate, and net electricity cost, plus one-tap **ESS Mode** overrides (**Auto**, **Charge**, **Export**, **Stop**).

![GridIQ Live Overview](images/dashboard-overview.png)

### 4.2 Agenda Tab
Switches between **Today**, **Tomorrow**, and **48h** views:
- **SoC & Export Trajectory Chart:** Plots planned vs. actual battery SoC and export power.
- **Daily Energy Pace:** Compares cumulative actual vs. forecast household load, solar PV, and heat pump usage through the day.
- **Half-Hourly Action Table:** Click any row to inspect the exact tariff price, DP action (`📥` Charge, `📤` Export, `─` Hold), target SoC limit, and decision reason.

![48h Cross-Day DP Foresight](images/dp-cross-day-foresight.png)

![GridIQ Agenda Schedule](images/agenda-schedule.png)

### 4.3 Rates & Solar Tabs
- **Rates Tab:** Compares your active tariff pairing against every configured alternative pairing across Today and 48h net costs (including standing charges, carryover energy valuation, and wear cost).
- **Solar Tab:** Shows your hourly Solcast forecast alongside adaptive local shading/damping factors learned from actual PV generation.

![GridIQ Rates Comparison](images/rates-curve.png)

![GridIQ Adaptive Solar Damping](images/solar-damping.png)

### 4.4 Controls Tab — Key Limits & Economics

![GridIQ Controls Tab](images/controls-tab.png)

| Control | Range / Default | What It Controls |
|---|---|---|
| **Battery Capacity** | `10–150 kWh` | Nominal usable battery pack capacity. |
| **End-of-Day Min SoC** | `10–50%` (default `20%`) | Hard reserve floor GridIQ protects at end of day and during exports. |
| **Max Grid Charge SoC** | `80–100%` (default `95%`) | Normal grid-charge ceiling. Free sessions, negative/plunge prices (`≤0p`), and Weekly 100% Balance unlock `100%` automatically. |
| **Max Battery Charge Rate** | `1.0–30.0 kW` (`0.5 kW` step) | Maximum battery charging ceiling used by the DP solver and gentle ramp. |
| **Round-Trip Efficiency** | `0.50–1.00` (default `0.90`) | Effective AC-to-AC battery round-trip efficiency used by the planner and 48h DP solver. |
| **Battery Wear Cost** | `0–25 p/kWh` (default `2.0 p`) | Cycle degradation cost factored into arbitrage break-even hurdles. |
| **Minimum Profit Margin** | `0–50%` (default `10%`) | Extra spread hurdle required above break-even before cycling the battery for export arbitrage. |
| **Gentle Off-Peak Charging** | Switch (default ON) | Spreads bulk charging across the off-peak window to finish 1 hour early for cell balancing; automatically switches to full rate if cold temperatures or high-SoC taper make remaining time tight. |
| **Off-Grid Idle Mode** | Switch (only shown if inverter supports islanding) | Islands off-grid (`0 W` import) during idle periods when battery is healthy and phase load is below `7 kW`, automatically reconnecting 90 seconds before any scheduled charge/export slot. |

---

## 5. Battery Health & Learning

Under **Controls → Battery Health & Learning**, GridIQ displays summary tiles for **Learned Usable Capacity**, **Learned Round-Trip Efficiency**, and the **Apply Learned Battery Stats** toggle (off = observe only; on = feeds learned capacity and round-trip efficiency into the planner and 48h DP solver).

- **Capacity Learning:** Records contiguous `≥25%` SoC charge/discharge segments (filtering sudden BMS SoC jumps and outliers) to estimate real usable pack capacity (kWh).
- **Round-Trip Efficiency (RTE):** Tracks closed-loop cycles returning close to starting SoC to refine effective AC round-trip efficiency over time.

---

## 6. Thermal & Heat Pump Card (`custom:gridiq-thermal-card`)

- **Overview Tab:** Live (or modelled) indoor & outdoor temperatures, today's predicted off-peak vs. peak HP kWh, DHW optimization strategy and quick Boost button, live electrical power / **Live Measured COP**, and room temperature pills.
- **Tuning Tab:** 24h indoor/outdoor/flow temperature and kWh/COP charts, MPC master switch, HP Battery Quarantine toggle, Heat Pump datasheet selector, target temperatures, weather-compensation heating curve, and DHW scheduling.
- **Calibration Tab:** Live Envelope Loss (HTC), Thermal Mass & Tau, Passive Solar Gain ($\gamma$), **Prediction Fidelity** sensor badges (`Outdoor Temp`, `Indoor Temp`, `HP Power Meter`, `Flow Temp`, `Cylinder Temp`, `Thermal Output`), Solar Gain Calibrator controls, Active Commissioning Tests (Decay / Step / Emitter, automatically disabled in Monitor-Only mode), and calibration run history.

![GridIQ Thermal Card](images/thermal-card.png)

---

## 7. EV Charging Card (`custom:gridiq-ev-card`)

- **Modes:** **Auto** (follows supplier smart slots or off-peak windows), **Solar Excess** (modulates current from solar surplus once house battery exceeds your buffer SoC), **Boost Now**, and **Hold / Stop**.
- **Safety Guards:** Automatically freezes house battery grid export while an EV is actively charging (`≥0.5 kW`), blocks Solar Excess charging if house battery SoC is unavailable, and throttles or pauses EV charging if any single electrical phase exceeds your configured **EV Per-Phase Overload Limit**.

![GridIQ EV Card Live](images/ev-card-live.png)

![GridIQ EV Fleet & Geofence](images/ev-card-fleet.png)

---

## 8. Safety Invariants & Baseline Protection

GridIQ is engineered so it never leaves your hardware in an unexpected state:

1. **Read-Before-Write Minimum SoC:** GridIQ will not write Minimum SoC to any inverter until your pre-existing reserve has been read and saved. Your original reserve is never silently lowered below its pre-GridIQ value unless you explicitly adjust **End-of-Day Min SoC**.
2. **Stop, Reload & Removal Protection:** GridIQ records each field's `last_written` value alongside its saved original. When restoring on **Stop**, reload, or removal, GridIQ waits briefly for MQTT / polled Modbus readback confirmation, and before every retry (or after reload/re-enable/removal) compares the live value against both `original` and `last_written`: if it matches `original`, it clears; if it matches `last_written`, it rewrites `original`; if it is `unavailable`/`unknown`, it waits and retries; if it is anything else, it leaves your manual change untouched (such as an 80% storm-prep reserve or VE.Bus Off) and clears the saved field. Changing **Battery Minimum Reserve SoC** manually in GridIQ also clears and cancels the pending restore for `min_soc`.
3. **Unavailable Telemetry Guards:** If `battery_soc` is `unknown` or `unavailable`, the dispatcher skips execution with zero inverter writes. The moment a valid SoC arrives after boot, GridIQ triggers a one-shot cold-start refresh (`overnight_planner` → `simulator` → `dispatcher`).
4. **Verified Heat Pump Restores:** Both Vaillant eBUSd and Generic HA heat pump adapters wait briefly for readback confirmation after restoring from MPC or calibration tests and use the same `original` / `last_written` 3-way check so manual changes made after handback are never overwritten. Unloads do not schedule dangling retry timers.
5. **Strict BMS Reserve Ceiling:** Adapters with `max_writable_reserve_soc < 100` (e.g. `98%`) automatically clamp reserve writes to the hardware ceiling to prevent write-verification conflicts.
6. **Adapter Health & 24h Conflict Monitor:** Every card includes a collapsible **Adapter Health** log flagging unexpected external writes or unverified hardware commands with one-click **Re-Apply** and **Dismiss**.

![Adapter Conflict Banner & 24h Log](images/adapter-conflict-banner.png)

---

## 9. Actions / Services

### Standard Services
| Service | Description |
|---|---|
| `gridiq.dispatch_now` | Immediately run the real-time battery & inverter dispatcher. |
| `gridiq.calculate_overnight_target` | Recalculate the upcoming off-peak target SoC and tapered charge hours. |
| `gridiq.run_tariff_simulation` | Re-run the 48-hour multi-tariff DP simulation (supports optional test export rate overrides when dispatcher is paused). |
| `gridiq.refresh_tariffs` | Force-fetch regional Kraken rates and optional Agile forecasts, then re-simulate. |
| `gridiq.tune_solcast` | Recalculate adaptive hourly Solcast solar damping multipliers. |
| `gridiq.predict_heatpump_load` | Refresh the 24-hour heat pump demand & COP forecast. |
| `gridiq.optimize_dhw` / `gridiq.boost_dhw` | Recalculate daily DHW schedule or trigger an immediate DHW cylinder boost. |
| `gridiq.run_ev_controller` / `gridiq.refresh_ev_vehicles` | Run EV charging control or trigger vehicle wake/poll buttons. |

### Admin-Only Seeding Services
Restricted to Home Assistant administrators with strict input validation:
- `gridiq.seed_models` — Seed starting solar damping factors, 24-hour household load profile, thermal Tau, solar gain coefficient, or design HTC.
- `gridiq.seed_load_profile` — Seed a 24-hour baseline household load profile.
- `gridiq.seed_calibration_history` — Import historical Decay (Tau) or Solar Gain calibration runs.

---

## 10. Troubleshooting

- **Thermal card shows missing sensors right after restart:** GridIQ now listens for indoor, outdoor, flow, cylinder, and thermal power sensors to come online and refreshes automatically. If a card still shows cached data after an upgrade, hard-refresh your browser (`Ctrl+F5`).
- **Learned battery stats stay unchanged:** GridIQ requires contiguous `≥25%` SoC charge/discharge segments (and closed-loop cycles for RTE) before updating learned values; toggle **Apply Learned Battery Stats** on once you want learned values fed into the 48h DP solver.
- **Running the automated test suite locally:**
  ```bash
  pytest tests/test_hardware_safety.py
  ```
