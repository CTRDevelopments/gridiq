# GridIQ Hardware Setup, Capabilities & Quirks Guide

GridIQ adapts automatically to the hardware you have — hiding controls your inverter or EV charger doesn't support and tailoring the **2-Minute Hardware Commissioning Self-Test** to match your exact setup.

This guide explains **what to expect for each brand**, any **required settings in your inverter/charger app**, and **why certain test steps appear or are skipped**.

> **Safety First — Starting in Read-Only / Shadow Mode:**
> Every new GridIQ install begins in **7-Day Read-Only Shadow Mode** automatically (zero hardware writes). If your inverter integration also has its own **Read-Only Mode** (such as **Sigenergy ESS** or **LuxPower Modbus**), leave it ON while testing in Shadow Mode — then turn it OFF and click **Rediscover Inverter Entities** in GridIQ when you're ready to run the 2-Minute Hardware Test and go live.

---

> **Docs Navigation:** [Overview](../README.md) · [Quick-Start Guide](QUICK_START.md) · [Full User Guide](USER_GUIDE.md) · **Hardware Setup & Quirks Guide (this page)**

## Contents

- [1. Master Capability & 2-Minute Commissioning Test Matrix](#1-master-capability--2-minute-commissioning-test-matrix)
  - [Inverters & Battery Systems](#inverters--battery-systems)
  - [EV Chargers](#ev-chargers)
- [2. Inverter Setup Prerequisites & Hardware Quirks](#2-inverter-setup-prerequisites--hardware-quirks)
  - [2.1 Victron GX (`victron_gx` / `victron_mqtt`) & Direct Modbus TCP](#21-victron-gx-victron_gx--victron_mqtt--direct-modbus-tcp)
  - [2.2 SolaX, Solis, Growatt & Sofar (Separate Auto-Detected Entries — Local Modbus)](#22-solax-solis-growatt--sofar-separate-auto-detected-entries--local-modbus)
  - [2.3 GoodWe (`goodwe` — Built-In HA & Experimental EMS)](#23-goodwe-goodwe--built-in-ha--experimental-ems)
  - [2.4 Sigenergy SigenStor (`sigen` — Local Modbus TCP)](#24-sigenergy-sigenstor-sigen--local-modbus-tcp)
  - [2.5 SolarEdge (`solaredge_modbus_multi` & `solaredge_modbus` — Local Only, No Cloud)](#25-solaredge-solaredge_modbus_multi--solaredge_modbus--local-only-no-cloud)
  - [2.6 LuxPower (`luxpower` / `luxpower_modbus` / `eg4_web_monitor` — Local Only, No Cloud)](#26-luxpower-luxpower--luxpower_modbus--eg4_web_monitor--local-only-no-cloud)
  - [2.7 Sunsynk & Deye (Separate Auto-Detected Entries — Local Modbus / MQTT, No Cloud)](#27-sunsynk--deye-separate-auto-detected-entries--local-modbus--mqtt-no-cloud)
  - [2.8 GivEnergy (`GivTCP` v2/v3 MQTT & `givenergy_local` — Local Only, No Cloud)](#28-givenergy-givtcp-v2v3-mqtt--givenergy_local--local-only-no-cloud)
  - [2.9 FoxESS (`foxess_modbus` — Local RS485 & Direct LAN TCP, No Cloud)](#29-foxess-foxess_modbus--local-rs485--direct-lan-tcp-no-cloud)
  - [2.10 Generic Home Assistant Inverter](#210-generic-home-assistant-inverter)
- [3. EV Charger & Vehicle Quirks](#3-ev-charger--vehicle-quirks)
  - [3.1 Ohme EV Chargers (`ohme` — Official Core HA Integration)](#31-ohme-ev-chargers-ohme--official-core-ha-integration)
  - [3.2 Victron EV Charging Station (`victron_gx` / `victron_mqtt`)](#32-victron-ev-charging-station-victron_gx--victron_mqtt)
  - [3.3 Universal OCPP EV Chargers (`ocpp` — `lbbrhzn/ocpp`, Local Only)](#33-universal-ocpp-ev-chargers-ocpp--lbbrhznocpp-local-only)
  - [3.4 myenergi Zappi EV Charger & Eddi Solar Diverter (`myenergi` — `CJNE/ha-myenergi`, Cloud API)](#34-myenergi-zappi-ev-charger--eddi-solar-diverter-myenergi--cjneha-myenergi-cloud-api)
  - [3.5 Hypervolt EV Charger (`hypervolt_charger` — `gndean/home-assistant-hypervolt-charger`, Cloud WebSocket)](#35-hypervolt-ev-charger-hypervolt_charger--gndeanhome-assistant-hypervolt-charger-cloud-websocket)
  - [3.6 Auto-Detected EV Vehicles](#36-auto-detected-ev-vehicles)
- [4. Heat Pump Control Integrations & EN 14511 COP Data Sources](#4-heat-pump-control-integrations--en-14511-cop-data-sources)
- [4b. Off-Grid Solar + Generator Mode (Victron GX, Modbus Reg 3500 & Generic Relays)](#4b-off-grid-solar--generator-mode-victron-gx-modbus-reg-3500--generic-relays)
- [5. Whole-Home Main Fuse "PhaseAssist" (Single-Phase & 3-Phase)](#5-whole-home-main-fuse-phaseassist-single-phase--3-phase)
  - [5.0b Opt-In Monthly Capacity-Tariff Peak Shaving (Belgium / Sweden / Norway)](#50b-opt-in-monthly-capacity-tariff-peak-shaving-belgium--sweden--norway)
  - [5.1 Opt-In Zero-Export PV Curtailment & Negative Export Handling](#51-opt-in-zero-export-pv-curtailment--negative-export-handling)
- [6. Going Live Checklist (From Read-Only / Shadow Mode)](#6-going-live-checklist-from-read-only--shadow-mode)
- [7. Anker SOLIX Battery / Inverter & EV Chargers (Anker SOLIX V1 & Tesla Wall Connector)](#7-anker-solix-battery--inverter--ev-chargers-anker-solix-v1--tesla-wall-connector)

---

## 1. Master Capability & 2-Minute Commissioning Test Matrix

If a step below is marked **Omitted**, GridIQ intentionally leaves it out of your 2-Minute Hardware Test because your hardware does not support that mode.

### Inverters & Battery Systems

| Inverter Adapter | Local / No Cloud | Sensors & Polarity | Min SoC Write | Force Charge (`~1.5 kW`) | PV-Safe Hold / Standby | Force Export (`~1.5 kW`)* | Off-Grid Islanding (Opt-In) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Victron GX (HA / MQTT)** | ✅ Local | ✅ Auto | ✅ (5% steps) | ✅ (+house load) | ✅ | ✅ (Grid Setpoint) | ✅ *(if Off-Grid Idle enabled)* |
| **Victron Modbus TCP** | ✅ Local | ✅ Auto | ✅ (5% steps) | ✅ (+house load) | ✅ | ✅ (Grid Setpoint) | ✅ *(opt-in + user confirm if no switch sensor)* |
| **SolaX (`solax_modbus`)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (RAM Mode 1) | ✅ | ✅ (RAM Mode 1) | ❌ Omitted |
| **Solis (`solis_modbus` / `solax_modbus`)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (Work Mode) | ✅ | ✅ (Work Mode) | ❌ Omitted |
| **Growatt (Local Modbus)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (Work Mode) | ✅ | ✅ (Work Mode) | ❌ Omitted |
| **Sofar (Local Modbus)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (Passive Mode) | ✅ | ✅ (Passive Mode) | ❌ Omitted |
| **GoodWe (Built-In & EMS)** | ✅ Local | ✅ Auto | ✅ (DoD auto-inverted) | ✅ (EMS W / Eco %) | ✅ | ✅ (EMS W / Eco %) | ❌ Omitted |
| **Sigenergy SigenStor (`sigen`)** | ✅ Local | ✅ Auto | ✅ (`≤ 95%` safe clamp) | ✅ (PV/Grid-First) | ✅ (`0 kW` dis. limit) | ✅ (PV/ESS-First) | ❌ Omitted |
| **SolarEdge Local Modbus** | ✅ Local | ✅ Auto *(DC-PV comp.)* | ✅ (`backup_reserved`) | ✅ (3600s keepalive) | ✅ *(PV-Only Hold)* | ✅ (Max Export) | ❌ Omitted |
| **GivEnergy (`GivTCP` v2/v3 & `givenergy_local`)** | ✅ Local | ✅ Auto *(inverted GivTCP / split)* | ✅ *(4–98% clamp)* | ✅ *(Slot 1 `select`/`time`)* | ✅ *(`Eco (Paused)` / `PauseDischarge` + `0 W`)* | ✅ (`Timed Export`) | ❌ Omitted |
| **FoxESS (`foxess_modbus`)** | ✅ Local *(RS485 / LAN)* | ✅ Auto *(inverted `invbatpower` / split / 3P)* | ✅ *(10–98% clamp)* | ✅ *(`Force Charge` + opt. Charge Period)* | ✅ *(`Back-up` + `0` dis. limit)* | ✅ *(`Force Discharge` / `Feed-in First`)* | ❌ Omitted |
| **LuxPower Local Modbus** | ✅ Local | ✅ Auto *(split/signed)* | ✅ (On-Grid EOD) | ✅ *(Slot 1 auto-open)* | ✅ (`0` dis. limit) | ✅ *(Slot 1 auto-open)* | ❌ Omitted |
| **Sunsynk (Local Modbus / MQTT)** | ✅ Local | ✅ Auto | ✅ (`Prog1 SoC`) | ✅ (`Use Timer` + `Prog1`) | ✅ (`0A` dis. / PV-Safe) | ✅ (`Solar Sell` + `Max Sell`) | ❌ Omitted |
| **Deye (Local Modbus / MQTT)** | ✅ Local | ✅ Auto | ✅ (`Prog1 SoC`) | ✅ (`Use Timer` + `Prog1`) | ✅ (`0A` dis. / PV-Safe) | ✅ (`Solar Sell` + `Max Sell`) | ❌ Omitted |
| **Huawei SUN2000 / LUNA2000 (`wlcrs/huawei_solar`)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (Grid Charge + Limit) | ✅ (`0 W` dis. limit) | ✅ (Fully Fed + Limit) | ❌ Omitted |
| **Fronius GEN24 / Symo (`fronius` Core + Modbus/SunSpec)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (Modbus / SunSpec) | ✅ (`0 W` dis. limit) | ✅ (Modbus / SunSpec) | ❌ Omitted |
| **Enphase IQ Gateway / IQ Battery (`enphase_envoy` Core)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (`charge_from_grid`) | ✅ (`backup` mode) | ✅ (`savings` mode) | ❌ Omitted |
| **Tesla Powerwall 2 / 3 (`teslemetry` / `tesla_fleet` / Core)** | ✅ Local Telemetry · Fleet Write | ✅ Auto | ✅ (`backup_reserve`) | ✅ (`allow_charging_from_grid`) | ✅ (`backup` / `100%`) | ✅ (`autonomous` + `battery_ok`) | ❌ Omitted |
| **Marstek Venus (`marstek_venus_modbus` / `marstek_modbus_suite`)** | ✅ Local | ✅ Auto | ✅ (`≥ 12%` floor) | ✅ (RS485 + dual limit/setpoint) | ✅ (`0 W` sleep) | ✅ (RS485 + dual limit/setpoint) | ❌ Omitted |
| **Zendure SolarFlow (`zendure_ha` / `zenSDK` Local)** | ✅ Local | ✅ Auto | ✅ (1% steps) | ✅ (`ac_mode` + `input_limit`) | ✅ (`0 W` + HEMS guard) | ✅ (`ac_mode` + `output_limit`) | ❌ Omitted |
| **Hoymiles MS-A2 (`MQTT` Protocol V0.3)** | ✅ Local | ✅ Auto | ❌ Omitted | ✅ (`mqtt_ctrl` + `±0.1W` keepalive) | ✅ (`0 W` sleep) | ✅ (`mqtt_ctrl` + `±0.1W` keepalive) | ❌ Omitted |
| **Sessy (`ha-sessy` Local Open API)** | ✅ Local | ✅ Auto | ❌ Omitted | ✅ (`api` + `-W` setpoint) | ✅ (`idle` / `0 W`) | ✅ (`api` + `+W` setpoint) | ❌ Omitted |
| **EcoFlow (`ecoflow_energy` Local Modbus / `ecoflow_cloud` / `ecoflow_local` / `ef_ble`)** | ✅ Local (PowerOcean / Local) · Cloud | ✅ Auto | ✅ (1% steps) | ✅ (Mode + Setpoint / AC Charge) | ✅ (`Hold` / `0 W`) | ✅ (Mode + Setpoint / Custom Load) | ❌ Omitted |
| **Generic Home Assistant Inverter** | Depends on HA | ✅ Auto | Optional | Optional | Optional | Optional | ❌ Omitted |

*\*Force Export runs automatically in **Full Control (Charge & Export)** mode; it is skipped only if **Charge-Only Mode** is active, Max Export Rate `< 0.5 kW`, or Battery SoC `≤ 25%`. **Force Charge** is skipped if Battery SoC is already `≥ 92%`.*

### EV Chargers

| EV Charger Adapter | Plug & Sensor Check | Start Charge Pulse | Current Modulation (`+2A`) | Stop / Pause Charge |
|---|:---:|:---:|:---:|:---:|
| **Victron EV Charging Station** | ✅ Auto | ✅ Auto (`6A`) | ✅ Auto (`+2A` step) | ✅ Auto |
| **Ohme (Home Pro / Home / Go / ePod)** | ✅ Auto *(Core `ohme`)* | ✅ (`Max charge` + confirm fallback) | ❌ Omitted *(fixed-rate wallbox)* | ✅ (`Paused` + confirm fallback) |
| **Universal OCPP (`1.6J` / `2.0.1` / `2.1`)** | ✅ Auto *(`lbbrhzn/ocpp`)* | ✅ Auto *(`charge_control`)* | ✅ Auto *(`maximum_current`, 30s guard)* | ✅ Auto *(`charge_control`)* |
| **Easee (`easee_hass`)** | ✅ Auto | ✅ `action_command` / `dyn_limit` | ✅ `6–32 A` *(Flash-safe RAM limit)* | ✅ `pause` / `0 A` |
| **Zaptec (`zaptec`)** | ✅ Auto | ✅ Switch / Current | ✅ `6–32 A` *(1P/3P)* | ✅ Switch / `0 A` |
| **Wallbox (`wallbox`)** | ✅ Auto | ✅ `pause_resume` | ✅ `6–32 A` *(1P/3P)* | ✅ `pause_resume` |
| **go-e Charger (`goecharger_api2` / MQTT)** | ✅ Auto | ✅ `allow_charging` / `frc` | ✅ `6–32 A` *(10 s local · 1P/3P)* | ✅ `allow_charging` / `frc` |
| **Generic HA EV Charger** | ✅ Auto | ✅ Switch / Mode | Optional *(if amp slider mapped)* | ✅ Switch / Mode |

### Local Heat Pump Control Adapters (6 Adapters) & Staged Immersion Relays
* **Vaillant Direct Local (`vaillant_ebusd`):** eBUSd over MQTT with sensoCOMFORT (`z1OpMode`) & VRC 700 (`Hc1ManualOPMode`) space-heating control and DHW boost.
* **Panasonic HeishaMon / Aquarea Local (`panasonic_heishamon`):** Auto-discovers `heishamon` / MQTT entities, automatically scales `SetZ1HeatRequestTemperature` between weather-curve shift (`-5..+5 °C`) and direct flow target (`20–55 °C`), supports `SetForceDHW`, and always sends `retain=false` MQTT commands.
* **Samsung EHS Local (`samsung_ehs`):** Works with `ha-samsungehs`, `HeatSync`, `esphome-samsung-nasa`, and Intesis Modbus bridges with decoupled space-heating (`climate.*` / flow `number.*`) and DHW (`water_heater.*`) control.
* **Universal 2-Relay SG Ready (`sg_ready`):** BWP SG Ready v1.1 compliant (`State 2 ↔ State 3` Boost-only default, opt-in `State 1` Block & classic v1.0 `State 4`, optional NC inversion, mandatory 10-min compressor dwell, instant Normal `(0, 0)` handback).
* **Binary-Weighted Staged Immersion Relays:** Configure 1–3 relays on Smart Load 1 (e.g., `1 kW + 2 kW` → `0 / 1 / 2 / 3 kW` or `1 + 2 + 4 kW` → `0..7 kW`) with a 2-minute minimum step hold to prevent rapid relay switching on passing clouds and single-step PhaseAssist shedding.

### EV Vehicle Telemetry Adapters (12 Brands + Generic EV)
GridIQ auto-discovers live SoC, plug/charging state, location tracker, and optional refresh/wake controls for **Tesla**, **Porsche**, **MINI / BMW**, **Audi**, **Škoda**, **Kia / Hyundai / Genesis (`kia_uvo`)**, **Volkswagen ID (`volkswagen_we_connect_id`)**, **Renault (`renault`)**, **Volvo (`volvo` / `volvo2mqtt`)**, **Polestar (`polestar` / `polestar_api`)**, **MG / SAIC (`saic_mqtt` / MQTT Gateway)**, and **Generic EV**.
| **Monitor / Advisory Only** | ✅ Read-Only | ❌ No Writes | ❌ No Writes | ❌ No Writes |

[↑ Back to contents](#contents)

---

## 2. Inverter Setup Prerequisites & Hardware Quirks

### 2.1 Victron GX (`victron_gx` / `victron_mqtt`) & Direct Modbus TCP
* **Required Setup:** Enable **MQTT** or **Modbus TCP** in your Cerbo GX / Venus OS settings (**Settings → Services**), and ensure ESS mode is **Optimized (with or without BatteryLife)**.
* **Grid Setpoint Includes House Load:** Victron's ESS Grid Setpoint controls *total grid flow*, not battery flow alone. During the 2-Minute Force Charge test, GridIQ automatically adds live house load to the `1.5 kW` pulse and intentionally leaves `ESS Minimum SoC` untouched so Victron's full-power **Active SoC Recharge** never triggers unexpectedly.
* **5% Minimum SoC Snapping:** Victron ESS snaps `Minimum SoC` in `5%` increments (`10%, 15%, 20%...`); GridIQ handles this natively.
* **Off-Grid Islanding Safety Rails (Victron Only):** Only included in commissioning if **Off-Grid Idle Mode** is enabled. GridIQ pauses to ask your permission before opening the AC-in relay, blocks the test if live house load `> 3.0 kW` or `SoC < 25%`, and falls back to a **Yes, Confirmed / Did Not Work** prompt if no switch-position feedback sensor is mapped (common on Direct Modbus TCP).

---

### 2.2 SolaX, Solis, Growatt & Sofar (Separate Auto-Detected Entries — Local Modbus)
* **Individual Setup Entries:** Each brand appears under its own name (**SolaX**, **Solis**, **Growatt**, **Sofar**) with brand-specific configuration fields so Growatt/Solis users never see SolaX Mode 1 or Sofar Passive clutter. **Solis** auto-discovers across both standalone [`Pho3niX90/solis_modbus`](https://github.com/Pho3niX90/solis_modbus) and `wills106/homeassistant-solax-modbus`.
* **Recommended Integration:** [`wills106/homeassistant-solax-modbus`](https://github.com/wills106/homeassistant-solax-modbus) (local Modbus TCP / RS485).
* **Zero EEPROM Wear:** GridIQ automatically prefers **Mode 1 Remote Control (RAM)** on SolaX/Solis/Growatt or **Passive Mode** on Sofar — only falling back to Work Mode selects if neither is exposed.
* **Sign Polarity:** Some Gen3/Gen4 firmware builds report grid power inverted (`+` export). If the Sensors & Polarity check flags an energy balance mismatch, flip **Invert Grid Power Sign** under **Configure → Inverter, Battery & Grid**.
* **Native Battery Preheating (Heated T-BAT / T30 Packs Only):** If your SolaX inverter exposes `battery_heating` (plus optional `battery_heating_start_time_1` / `end_time_1`), GridIQ auto-discovers it and enables an opt-in **Battery Preheating** toggle (`OFF` by default) with configurable Target Temp (`5–20 °C`, default `12 °C`) and Lead Time (`15–120 min`, default `60 min`) under **Controls → Battery Health & Learning**. When cold ahead of a scheduled `≥ 2 kW` charge, export, or off-peak window, GridIQ opens Period 1 and enables the pack heater — automatically stopping at target temp, on a hard 2-hour max-runtime safety cutoff, or on Stop / Shadow Mode while restoring your original Period 1 schedule. Unheated packs and other inverter brands stay completely clutter-free.

---

### 2.3 GoodWe (`goodwe` — Built-In HA & Experimental EMS)
* **Supported Integrations:** Auto-detects and works with both the **built-in Home Assistant GoodWe integration** (Operation / Eco Mode) and **`mletenay/home-assistant-goodwe-inverter`** (Experimental EMS Mode, direct Watts).
* **Inverted Depth of Discharge (DoD) Handled Automatically:** GoodWe exposes `Depth of Discharge (on-grid)` (`DoD = 100 − Min SoC`). GridIQ converts DoD ↔ Min SoC transparently on read, write, and restore (so a `20%` GridIQ reserve writes `80%` DoD).
* **Operation Mode Clash Guard:** When Experimental EMS Mode is active, GridIQ keeps `inverter_operation_mode = general` automatically so EMS and Eco modes never fight each other.
* **Daylight PV Safety & Flash Protection:** Uses `charge_pv` / `buy_power` during daylight (`PV ≥ 0.3 kW`) and `discharge_pv` / `sell_power` for export so rooftop PV is never curtailed, with a `100 W` write deadband to protect GoodWe flash memory.

---

### 2.4 Sigenergy SigenStor (`sigen` — Local Modbus TCP)
* **Recommended Integration:** **[Sigenergy ESS (`TypQxQ/Sigenergy-Local-Modbus`)](https://github.com/TypQxQ/Sigenergy-Local-Modbus)** (available directly in **Settings → Marketplace** on HA `2026.11+` or HACS on HA `2026.10`).
* **Required Inverter Settings:**
  1. Reserve a static IP address for your SigenStor in your router.
  2. In the **Sigenergy / mySigen app**, open **Settings → System Settings → Modbus TCP Server Settings** and tick **Enable** (default port `502`, plant ID `247`).
* **Read-Only Mode → Going Live:** `sigen` starts in **Read-Only Mode** by default (perfect for GridIQ's 7-day Shadow Mode trial!). When ready to test or go live:
  1. Open **Settings → Devices & Services → Sigenergy ESS → Configure → Device settings** and disable **Read-Only Mode**.
  2. Enable the Remote EMS control entities (`switch.sigen_plant_remote_ems_*`, `select.sigen_plant_remote_ems_control_mode`, and charge/discharge limit numbers) in Home Assistant if disabled.
  3. Open **GridIQ → Configure → Inverter, Battery & Grid**, tick **Rediscover Inverter Entities**, and save.
* **Built-In SigenStor Firmware Guards:**
  * **Remote EMS Startup Sequence:** Turns Remote EMS ON first and waits through the brief `unavailable` pause on `remote_ems_control_mode` before writing modes.
  * **No `100%` Discharge Cutoff Forced-Import Bug:** On SigenStor firmware, setting `discharge_cut_off_state_of_charge = 100%` triggers full-rate forced grid charging. For `HOLD_BATTERY`, GridIQ switches to `Maximum Self Consumption` and sets `ess_max_discharging_limit = 0 kW` instead (never writing `> 95%` discharge cutoff) and automatically restores rated discharge power on `SELF_USE`.
  * **Daylight PV-First vs. Night Grid/ESS-First:** Picks `Command Charging/Discharging (PV First)` during daylight and `Grid First` / `ESS First` at night.
  * **CT-Regulated Pure Grid Export (`grid_export_limitation`) & House-Load Export Compensation:** When `number.sigen_plant_grid_export_limitation` is enabled in the Sigenergy integration and mapped to **Export Limit / Zero-Export Entity** (`CONF_EXPORT_LIMIT_ENTITY`), `FORCE_EXPORT` holds `ess_max_discharging_limit` at full rating and writes the exact net grid export target (clamped to your saved DNO/G99 baseline and **Max Export Rate (DNO / G99)**) to `grid_export_limitation` — letting SigenStor's own CT loop absorb ovens and sudden load spikes in milliseconds with zero peak import. On exit (`SELF_USE`, `HOLD_BATTERY`, `FORCE_CHARGE`, `SAFE_PARK`, Stop/Unload), GridIQ restores your saved finite DNO baseline — or safely falls back to **Max Export Rate (DNO / G99)** when the pre-control baseline read `4,294,967.295` (unset) — while leaving active negative-price PV curtailment (`0 kW`) untouched. If `grid_export_limitation` is not mapped, GridIQ falls back to house-load-compensated `ess_max_discharging_limit` (`(target + home - PV) / 0.95`) plus a ~12 s rate-limited mid-slot refresh whenever live grid import exceeds `0.25 kW` or net house load jumps `≥ 0.5 kW`.
  * **Dual Inverter AC Output vs. DNO Export Planning & Full-Rate Fallback:** Set **Inverter AC Rating** alongside **Max Export Rate (DNO / G99)** under **Hardware & Limits** so the 48-hour DP planner accurately models `house load + voluntary export <= Inverter AC Rating × phases` (e.g. a 10 kW single-phase SigenStor with 2 kW evening load plans ~8 kW max net export instead of over-promising 9.9 kW). Ignores Sigenergy's `4,294,967.295 kW` unset placeholder cleanly and honors `max_charge_rate_kw` / `max_export_rate_kw` on full-rate commands.
  * **Grid Outage Auto-Detection:** GridIQ automatically detects `sensor.sigen_plant_grid_connection_status` (`sigen` platform) and recognizes `"On Grid"`, `"Off Grid"`, `"Off Grid (Auto)"`, and `"Off Grid (Manual)"` states for Grid Outage Protection and the 90-day backup log.

---

### 2.5 SolarEdge (`solaredge_modbus_multi` & `solaredge_modbus` — Local Only, No Cloud)
* **Recommended Integration:** **[SolarEdge Modbus Multi (`WillCodeForCats/solaredge-modbus-multi`)](https://github.com/WillCodeForCats/solaredge-modbus-multi)** (preferred) or **`binsentsu/home-assistant-solaredge-modbus`**.
  * *Why no Cloud?* GridIQ deliberately excludes the official SolarEdge Cloud integration (`solaredge`) because it is slow, rate-limited, and cannot safely drive active battery dispatch.
* **Required Inverter & Integration Settings:**
  1. Enable **Modbus TCP** locally on your SolarEdge inverter (port `1502`, or `502` on older LCD units) via SetApp and reserve a static IP.
  2. **Important (`solaredge_modbus_multi`):** Storage controls are **disabled by default**. Open **SolarEdge Modbus Multi → Configure** and enable **Power Control Options** (Storage Control), then click **Rediscover Inverter Entities** in GridIQ.
  3. **Disable SolarEdge ONE / Utility Grid Services:** If your inverter is enrolled in SolarEdge ONE optimization or a utility VPP program, SolarEdge's cloud will periodically revert `Storage Control Mode` from `Remote Control` back to `Maximize Self Consumption`. GridIQ's **Conflict Monitor** will alert you immediately if this occurs.
* **Built-In SolarEdge Quirks Handled Automatically:**
  * **Zero-YAML Sensors:** Automatically compensates DC-coupled `i1_dc_power` (`PV = max(0, i1_dc_power + b1_dc_power)`), sets **Invert Grid Power Sign = ON** for SolarEdge's `+export / -import` meter (`m1_ac_power`), and derives whole-home consumption automatically.
  * **1-Hour Fail-Safe Timeout Keepalive:** Keeps `storage_default_mode = Maximize Self Consumption` and refreshes `storage_command_mode` + `storage_command_timeout = 3600s` on every 5-minute dispatch tick — so if Home Assistant ever goes offline, the inverter safely returns to self-consumption on its own after 1 hour.
  * **PV-Safe Hold:** Uses **`Charge from Solar Power Only`** / **`Charge from PV first`** (never `Off`) so rooftop solar continues charging the battery while discharge is frozen.
  * **House-Load Export Compensation & Fast Mid-Slot Refresh:** Because SolarEdge's Open Protocol discharge limit caps total battery output (house load comes out before grid export), GridIQ adds live net house load (`home - PV`) plus conversion headroom on `FORCE_EXPORT` and triggers a ~12 s rate-limited mid-slot refresh if sudden kitchen/oven loads push grid import above `0.25 kW`. Full-rate commands honor your **Max Charge Rate** / **Max Export Rate (DNO / G99)** sliders instead of a fixed `5 kW` fallback.

---

### 2.6 LuxPower (`luxpower` / `luxpower_modbus` / `eg4_web_monitor` — Local Only, No Cloud)
* **Recommended Integration:** **[LuxPower Inverter (Modbus) (`ant0nkr/luxpower-ha-integration`)](https://github.com/ant0nkr/luxpower-ha-integration)** (available in **Settings → Marketplace** on HA `2026.11+` and default HACS). Also auto-discovers **`LuxPython_DEV` / `LuxPower-Advanced`**, **`luxpower_sna`**, and local **`eg4_web_monitor`** under one single **LuxPower — Local Modbus TCP (Auto-Detected, No Cloud)** setup option.
* **Required Setup:** Reserve a static IP for your LuxPower WiFi data-logging dongle (TCP port `8000`) on the same LAN as Home Assistant.
* **Read-Only Mode → Going Live (`ant0nkr` Important Note):**
  * When `Read-Only Mode = true`, `ant0nkr` creates control registers as read-only `sensor.*` entities.
  * When you turn `Read-Only Mode = false`, Home Assistant replaces them with writable `switch.*`, `number.*`, and `time.*` entities. After disabling Read-Only Mode, open **GridIQ → Configure → Inverter, Battery & Grid**, tick **Rediscover Inverter Entities**, and save so GridIQ binds the new writable controls.
* **Built-In LuxPower Quirks Handled Automatically:**
  * **Automatic Slot 1 (`00:00–23:59`) Management:** LuxPower's `AC Charge` and `Forced Discharge` switches only fire while the inverter clock is inside an active time slot. GridIQ snapshots your original Slot 1 `time.*` entities, opens Slot 1 to `00:00–23:59` only when not already open (zero unnecessary EEPROM writes), and restores your original Slot 1 schedule cleanly on Stop / Safe-Park. *(If you leave the `time.*` fields blank, set Slot 1 to `00:00–23:59` once in the LuxPower app.)*
  * **BMS Min Cell Temp Priority:** Avoids the constant `2 °C` dummy reading on unwired external temp probes by always preferring CAN-bus **BMS Min Cell Temperature** (register `104`).
  * **Split & Signed Sensors + Automatic Unit Scaling:** Works with both single signed sensors and split unsigned Grid Import/Export & Battery Charge/Discharge sensors with zero template YAML, and auto-scales `kW` targets to native `kW`, `W`, `%`, or DC `A` limits.
  * **PV-Safe Hold:** Turns `AC Charge` and `Forced Discharge` OFF and sets discharge power/current limit to `0` (restoring rated max when returning to `SELF_USE`) so solar keeps charging the battery.
  * **House-Load Export Compensation & Fast Mid-Slot Refresh:** Adds live net house load (`home - PV`) plus conversion headroom to `Forced Discharge Power` during `FORCE_EXPORT` and triggers a ~12 s rate-limited mid-slot refresh if sudden house loads start pulling peak power from the grid.

---

### 2.7 Sunsynk & Deye (Separate Auto-Detected Entries — Local Modbus / MQTT, No Cloud)
* **Supported Local Integrations:** Auto-discovers entities cleanly across **[`davidrapan/ha-solarman`](https://github.com/davidrapan/ha-solarman)** / `StephanJoubert/home_assistant_solarman` (local LAN port `8899` Solarman V5 stick logger), **[`kellerza/sunsynk`](https://github.com/kellerza/sunsynk)** Multi HA Add-On (RS485 → MQTT), **Solar Assistant** (local MQTT), and **`slipx06` ESPHome RS485** — with zero cloud dependency.
* **Shared-Bus Safety:** Device-level filtering ensures Sunsynk / Deye discovery on shared `mqtt`, `esphome`, or `solarman` buses never conflicts with Victron MQTT or other inverter brands.
* **Built-In Sunsynk / Deye Quirks Handled Automatically:**
  * **24-Hour Time-of-Use Slot 1 (`Prog1` `00:00–23:55`):** Snapshots your original `use_timer`, `prog1_time`, `prog2_time`, `solar_sell`, and `max_sell_power` settings once, writes only when changed (protecting inverter EEPROM), and restores your original ToU schedule cleanly on Stop / Safe-Park.
  * **Recommended Best Practice — CT-Regulated Export via `Max Sell Power`:** Enable and map **`Max Sell Power`** (`CONF_SUNSYNK_MAX_SELL_POWER_ENTITY`) in **GridIQ → Configure → Inverter, Battery & Grid** so GridIQ regulates pure net grid export directly on the inverter's own CT clamp while keeping `Battery Max Discharge Current` unthrottled for ovens and sudden house loads (restoring your original `Max Sell Power` automatically on exit). If `Max Sell Power` is left unmapped, GridIQ falls back to house-load-compensated discharge limits plus a ~12 s rate-limited mid-slot refresh.
  * **DC Amps ↔ kW Scaling:** Automatically converts GridIQ `kW` charge/discharge targets to DC Amps (`A`) using live `battery_voltage` (falling back to `51.2 V`) and `Max Sell Power` to Watts (`W`) with flash-saving write deadbands (`2 A` / `50 W`).
  * **PV-Safe Hold:** Turns `Prog1 Grid Charge` OFF and zeroes `Battery Max Discharge Current` (or raises `Prog1 Target SoC`), letting rooftop PV keep charging the battery while discharge stays frozen.
  * **Battery Power Polarity Check:** Because `kellerza/sunsynk` and Solarman profiles sometimes report `battery_power` as `+discharging / -charging` while Solar Assistant uses `+charging`, run the **2-Minute Hardware Commissioning Self-Test** (Step 1: Sensors & Polarity Check) — it automatically tells you if **Invert Battery Power Sign** should be toggled.

---

### 2.8 GivEnergy (`GivTCP` v2/v3 MQTT & `givenergy_local` — Local Only, No Cloud)
* **Unified Auto-Detected Entry:** Covers **GivTCP v2/v3** (MQTT auto-discovery add-on), **`cdpuk/givenergy-local`**, and **`dewet22/givenergy-hass`** (`givenergy_local`) across Gen 1–3 Hybrids, AC 3.0, and All-in-One / Gateway systems with zero cloud API or paid portal dependency.
* **Automatic Sign Polarity Alignment:** GivTCP publishes `Grid_Power` as `+export / -import` and `Battery_Power` as `+discharge / -charge`. GridIQ automatically enables **Invert Grid Power Polarity** and **Invert Battery Power Polarity** during discovery when GivTCP signed sensors are mapped (and also supports unsigned `Import_Power` / `Export_Power` sensors).
* **Firmware-Safe Reserve Clamp (`4–98%`):** GridIQ clamps `Battery Power Reserve` / `Battery SOC Reserve` writes to `[4%, 98%]` so Gen 2/3 & All-in-One firmware never rejects a `100%` reserve write.
* **Slot 1 Auto-Open (`select.*` & `time.*`):** Supports both GivTCP `select.` timeslots and `givenergy_local` `time.` entities — opening Slot 1 to `00:00–23:59` only when needed (EEPROM-friendly) and restoring your original Slot 1 schedule cleanly on **Stop / Safe Park**. Disable unused Charge/Discharge Slot 2+ in the GivEnergy app/GivTCP so external schedules never fight GridIQ.
* **PV-Safe Battery Hold:** Turns both Charge and Discharge schedules OFF, selects `Eco (Paused)` / `PauseDischarge` when exposed, and zeroes `Battery Discharge Rate` to `0 W` so solar PV continues charging the battery freely while battery discharge is paused.
* **House-Load Export Compensation & Fast Mid-Slot Refresh:** Because GivEnergy exposes battery discharge rate rather than a net grid export clamp, GridIQ adds live net house load (`home - PV`) plus conversion headroom on `FORCE_EXPORT` and triggers a ~12 s rate-limited mid-slot refresh whenever sudden house loads push grid import above `0.25 kW`.
* **All-in-One & Multi-Inverter Tip:** Set **GivEnergy Rated Inverter Power** to `6.0 kW` (or your combined Gateway rating) if your integration exposes charge/discharge limits in `%`, and verify live watt direction with the **2-Minute Hardware Test** before leaving Shadow Mode.

### 2.9 FoxESS (`foxess_modbus` — Local RS485 & Direct LAN TCP, No Cloud)
* **Unified Auto-Detected Entry:** Covers **FoxESS H1** (incl. AC1, AIO-H1, G2), **P1**, **H3** (incl. AC3, AIO-H3), **H3 PRO**, **H3 Smart**, **KH7–KH10.5**, and **EVO** models via **`nathanmarlor/foxess_modbus`** (HACS RS485/ESP32 bridge or built-in Direct LAN Modbus TCP on port `502`, slave ID `247`) with zero cloud dependency.
* **Disable FoxESS Mode Scheduler First:** Turn off / delete schedules inside the FoxESS Cloud app's **Mode Scheduler** so the inverter does not fight GridIQ's local Modbus `work_mode` writes.
* **Automatic Sign Polarity Alignment:** `foxess_modbus` exposes `invbatpower` as `+discharging / -charging` and signed `grid_ct` / `meter_power` sensors as `+export / -import`. GridIQ automatically enables **Invert Battery Power Polarity** (and **Invert Grid Power Polarity** when signed CT sensors are mapped), while preferring unsigned split `grid_consumption` / `feed_in` sensors and 3-phase `R/S/T` families when available.
* **High-Voltage Amp Scaling:** FoxESS EP/ECS/EQ battery stacks run at high voltage (`~100–400 V`, not `51.2 V`). GridIQ prefers `force_charge_power` / `force_discharge_power` (W/kW) over amp sliders, and uses live `invbatvolt` (falling back to `200 V` nominal) whenever converting kW to `max_charge_current` / `max_discharge_current`.
* **Recommended Best Practice — CT-Regulated Export via `Export Power Limit` (`foxess_modbus` v1.15+):** On supported models (e.g. H3-Smart / KH), enable and map **`Export Power Limit`** (`CONF_EXPORT_LIMIT_ENTITY`) in **GridIQ → Configure → Inverter, Battery & Grid** (or click **Auto-detect**). GridIQ writes the exact net grid export target only at slot boundaries (protecting FoxESS EEPROM/flash) while keeping discharge unthrottled so the inverter's own CT clamp absorbs house load spikes in milliseconds, then restores your saved DNO export limit on exit. If `Export Power Limit` is not available on your model, GridIQ adds live net house load to `force_discharge_power` on the standard 5-minute tick (FoxESS is intentionally excluded from rapid 12 s mid-slot writes to protect flash memory).
* **PV-Safe Battery Hold (`Back-up` Mode):** Selects `Back-up` (and zeroes discharge limit when writable) so solar PV continues charging the battery freely while battery discharge stops.
* **Firmware & Charge Period Notes:** `min_soc_on_grid` is clamped to **`10–98%`** and `max_soc` to **`10–100%`**. Legacy Charge Periods (`foxess_modbus.update_charge_period`) cannot straddle midnight and are **optional** — leave **FoxESS Charge Period Inverter ID** blank on **H3 Pro**, **PQ1**, or remote-control-only firmware (note that on KH/H3-Smart firmware, selecting `Force Charge` uses `Back-up` + remote control registers `44000–44002` internally). Verify live watt direction with the **2-Minute Hardware Test** before leaving Shadow Mode.

### 2.10 Generic Home Assistant Inverter
* Works immediately in **Shadow Mode** or **Advisory** mode with any inverter brand already in Home Assistant (GivEnergy, FoxESS, Sunsynk, Huawei, Fronius, etc.) using your 5 core sensors (or split Grid Import/Export sensors).
* Optional writable controls (`work_mode` select, `min_soc` number, charge/discharge limit numbers, force charge/discharge switches) let GridIQ control almost any inverter while you wait for a dedicated auto-detected adapter.

[↑ Back to contents](#contents)

---

## 3. EV Charger & Vehicle Quirks

### 3.1 Ohme EV Chargers (`ohme` — Official Core HA Integration)
* **Setup:** Add the built-in **Ohme** integration under **Settings → Devices & Services → Add Integration → Ohme** (no HACS repo needed).
* **No Current Modulation:** Ohme does not expose live amp stepping to Home Assistant, so **Current Modulation (`+2A`)** is intentionally omitted from **Test EV Charger**.
* **`Unavailable` Charge Mode When Unplugged:** Core Ohme marks `select.*_charge_mode` as `unavailable` whenever no car is plugged in — this is normal. Plug a car in before running **Test EV Charger**.
* **Supplier Smart-Managed Compatibility (e.g. Intelligent Octopus Go):** GridIQ uses `Max charge` / `Paused` for GridIQ-managed vehicles and leaves Ohme on **`Smart charge`** whenever a vehicle is set to **Supplier Smart-Managed** mode. Because Ohme is cloud-polled, **Test EV Charger** offers a **Yes, Confirmed / Did Not Work** prompt if the power sensor takes longer than 20 seconds to refresh.

### 3.2 Victron EV Charging Station (`victron_gx` / `victron_mqtt`)
* **Disable Hardware AutoStart:** In VictronConnect or the EVCS web portal (**Charging settings**), set **EV Charger autostart** to **Disabled** so the wallbox waits for GridIQ's start command instead of immediately charging on plug-in.
* **Touchscreen Lock (Modbus Reg 5050):** Optionally map your Modbus Hub + EVCS Slave ID to lock or unlock the physical touchscreen directly from `custom:gridiq-ev-card`.
* **Venus OS `v3.86+` Note:** Newer Venus OS releases default the **Modbus-TCP server** to read-only on fresh installs (existing systems keep their previous setting). The built-in Home Assistant **Victron GX** integration uses **MQTT** rather than Modbus TCP; only enable Modbus-TCP write access if your setup specifically requires it (such as direct Modbus Reg 5050 control).
* **Dual Wallboxes & Split-Wiring Support (`Configure → Wallboxes`):** GridIQ groups multiple Victron EVCS units on one Cerbo GX by Home Assistant `device_id` (ordering a 3-phase unit into **Wallbox 01** and a 1-phase unit into **Wallbox 02**). Each bay has its own **Electrical Wiring Position** (**`AC-Out / Inverter Output`**, **`AC-In / Grid Side`**, **`Grid Direct`**, or **`Separate Supply`** for an independent meter and main fuse with no shared fuse throttling or behind-the-meter solar sharing). Mixed-brand twin setups can be paired manually under **Configure → Wallboxes**.

### 3.3 Universal OCPP EV Chargers (`ocpp` — `lbbrhzn/ocpp`, Local Only)
* **Setup:** Install **Open Charge Point Protocol (OCPP)** from **Settings → Marketplace** (or HACS: `lbbrhzn/ocpp`), configure the Central System (default `ws://<HA-IP>:9000/`), and point your wallbox's OCPP backend URL to Home Assistant. Note: most wallboxes accept only **one** OCPP server at a time, so switching to local HA OCPP disconnects the vendor's cloud management portal.
* **Supported Brands:** Any OCPP `1.6J`, `2.0.1`, or `2.1` charger exposing `status_connector`, `charge_control`, and `maximum_current` / `session_current_limit` (e.g., Wallbox, Easee, Zaptec, SyncEV, Alfen, ABB Terra, EVEC, CTEK, EN+ Caro / Cord, Project EV, Rolec, and OCPP-enabled Zappi units).
* **Safe Control Priorities:** GridIQ ignores the station-level `availability` switch and `reset` button, prefers persistent `number.*_maximum_current` over transaction-only `session_current_limit` (deferring current writes cleanly if a session hasn't started yet), and enforces a **30-second cooldown** between amp updates to prevent crashing sensitive charger firmware.
* **Reconnect Tip:** If a wallbox stays `unavailable` after a Home Assistant restart, check that its OCPP URL matches your HA IP/port (some chargers require a trailing `/` or static IP) and run **Test EV Charger** after plugging in.

### 3.4 myenergi Zappi EV Charger & Eddi Solar Diverter (`myenergi` — `CJNE/ha-myenergi`, Cloud API)
* **Setup:** Install **myenergi** via HACS (`CJNE/ha-myenergi`) and authenticate with your hub serial number and API key generated from your myenergi account portal.
* **Octopus Intelligent Go Warning:** `CJNE/ha-myenergi` is officially **unsupported when Octopus directly manages your myenergi devices** (and switching a Zappi to OCPP in the myenergi portal can disable API-key access). If Octopus controls your Zappi, keep GridIQ in monitor-only / Supplier Smart-Managed mode so GridIQ never fights Octopus schedules.
* **Zappi Mode Control (`Fast` / `Stopped`):** Zappi does not expose a live amp slider (`supports_current_modulation = False`), so GridIQ starts scheduled sessions in **`Fast`** mode and pauses them in **`Stopped`** (cancelling any active boost cleanly) with a 30-second cloud write cooldown. Eddi-only myenergi hubs will never falsely auto-select Zappi.
* **Eddi Solar Diverter (DHW Boost + PhaseAssist Tier 1.5):**
  * **DHW / Thermal:** Map `select.*_eddi_*_operating_mode` as **Solar Diverter Boost Entity** — GridIQ invokes `myenergi.myenergi_eddi_boost` (default **`Heater 1`**, `60 min`, clamped `1–240 min`) automatically rather than trying to find a `"Boost"` select option.
  * **PhaseAssist Tier 1.5 Shedding:** Map the same `select.*_eddi_*_operating_mode` into **Configure → PhaseAssist Smart Loads (Shed & Dump)**. On a main-fuse or pass-through overload, PhaseAssist cancels any active Eddi boost (`time: 0`) and switches Eddi to **`Stopped`** *before* throttling your EV, blocking DHW Eddi boosts until the overload clears and restoring **`Normal`** safely afterward.

### 3.5 Hypervolt EV Charger (`hypervolt_charger` — `gndean/home-assistant-hypervolt-charger`, Cloud WebSocket)
* **Setup:** Install **Hypervolt Charger** via HACS (`gndean/home-assistant-hypervolt-charger`) and sign in with your Hypervolt **email and password** *(Apple / Google SSO logins are not supported by the upstream integration)*.
* **Modern Start/Stop Control (No Deprecated Switch):** Uses **`select.*_activation_mode`** (`Plug and Charge` to allow charging / `Schedule` to hold off while keeping the vehicle awake) paired with **`select.*_charge_mode`** (`Boost`, `Eco`, `Super Eco`) and live amp modulation via **`number.*_max_current`** (`6–32 A`, 30 s cooldown). Note that upstream pushes most state changes immediately via WebSocket, while Activation Mode refreshes on a 5-minute poll.
* **Intelligent Octopus Go Lockout Safety:** If Hypervolt reports Activation Mode as **`Octopus`**, GridIQ automatically skips activation/current writes so it never fights Octopus-owned sessions.

### 3.6 Auto-Detected EV Vehicles
* **Tesla (`tesla_custom` / Fleet / Tessie), Porsche (`porscheconnect`), MINI / BMW (`bmw_connected_drive` / CarData), Audi (`audiconnect`), Škoda (Official Core `skoda` & `myskoda`):** Auto-discovered for SoC, plug status, home geofence, and optional wake/refresh buttons. Note that some vehicles sleep overnight and only refresh SoC after plug-in or a wake pulse.
* **Automatic 8-Second Plug-In Handshake (Supplier Smart-Managed EVs):** When a Supplier Smart-Managed vehicle (such as a Tesla linked to Intelligent Octopus Go) plugs into a GridIQ-controlled charger outside cheap hours while the charger is held OFF, GridIQ automatically performs a single **8-second low-power wake-up pulse** (`6A`), then immediately stops charging and restores the charger's full current limit (`veh_max_amps`) while remaining stopped. This closes the AC contactor briefly so the car registers "connected & ready" with your energy supplier's cloud (without waking your home battery), and is skipped on Ohme (which manages its own `Smart charge` plug-in detection).

[↑ Back to contents](#contents)

---

## 4. Heat Pump Control Integrations & EN 14511 COP Data Sources

GridIQ separates **how it connects to your heat pump** from **which COP physics curve it uses to forecast daily electricity demand**:

* **Heat Pump Control Integration (How GridIQ Connects):**
  * **Vaillant Direct Local (`eBUSd / MQTT`):** Direct local eBUS read/write for flow temperature, heating curve, room modulation, and DHW boost with confirmed feedback.
  * **Home Assistant Entities (`myVAILLANT` / `MELCloud` / `Daikin` / `NIBE` / `Samsung` / `Panasonic` / `Grant`):** Auto-discovers standard HA `climate.*`, `water_heater.*`, and `number.*` entities across 9 major heat pump integrations.
  * **Autonomous / Monitor-Only:** Makes **zero writes** to your heat pump and uses the selected COP Performance Profile solely to forecast daily heat pump kWh and protect battery runway.
* **Heat Pump COP Performance Profile (Forecasting Physics):** Works with **any** Control Integration above. All branded profiles are anchored directly to manufacturer-published **EN 14511 / BS EN 14511** lab test points; outer mild-air (`12 °C`, `17 °C`) and ultra-low flow (`25 °C`, `30 °C`) cells are smoothly estimated from nearby test points across the 2D grid.

| Selectable COP Profile | Model Code | Refrigerant | Audited EN 14511 Anchor Points (`COP` / `EER`) | Primary Datasheet Source |
|---|---|:---:|---|---|
| **Vaillant aroTHERM plus 5 kW** | `VWL 55/6` | R290 | `A7/W35 4.80` · `A2/W35 3.90` · `A-7/W35 2.60` · `A7/W55 2.80` · `A-7/W55 2.00` · `EER A35/W18 4.25` | Vaillant UK aroTHERM plus Technical Data (EN 14511) |
| **Vaillant aroTHERM plus 7 kW** | `VWL 75/6` | R290 | `A7/W35 4.80` · `A2/W35 4.10` · `A-7/W35 2.80` · `A7/W55 2.90` · `A-7/W55 2.00` · `EER A35/W18 4.25` | Vaillant UK aroTHERM plus Technical Data (EN 14511) |
| **Vaillant aroTHERM plus 10 kW** | `VWL 105/6` | R290 | `A7/W35 5.30` · `A2/W35 4.60` · `A-7/W35 2.70` · `A7/W55 3.10` · `A-7/W55 2.00` · `EER A35/W18 4.60` | Vaillant UK aroTHERM plus Technical Data (EN 14511) |
| **Vaillant aroTHERM plus 12 kW** | `VWL 125/6` | R290 | `A7/W35 5.40` · `A2/W35 4.60` · `A-7/W35 2.70` · `A7/W55 3.10` · `A-7/W55 1.90` · `EER A35/W18 4.60` | Vaillant UK aroTHERM plus Technical Data (EN 14511) |
| **Mitsubishi Ecodan 8.5 kW** | `PUZ-WM85VAA` | R32 | `A7/W35 4.80` · `A-7/W35 2.60` · `SCOP W35 4.84` / `W55 3.48` | Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511) |
| **Mitsubishi Ecodan 11.2 kW** | `PUZ-WM112VAA` | R32 | `A7/W35 4.70` · `A-7/W35 3.00` · `SCOP W35 4.78` / `W55 3.34` | Mitsubishi Electric UK Ecodan R32 Monobloc Datasheet (BS EN 14511) |
| **Daikin Altherma 3 8 kW** | `ERGA08EAV3A` | R32 | `A7/W35 4.60` · `SCOP W35 4.61` · `EER A35/W7 3.14` | Daikin Europe Altherma 3 R Technical Data (EN 14511) |
| **Samsung EHS Mono HT 8 kW** | `AE080BXYDEG/EU` | R32 | `A7/W35 5.00` · `A7/W55 3.20` (flash-injection scroll) | Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511) |
| **Samsung EHS Mono HT 12 kW** | `AE120BXYDEG/EU` | R32 | `A7/W35 5.11` · `A7/W55 3.40` · `SCOP W35 4.75` (flash-injection) | Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS) |
| **Samsung EHS Mono HT 14 kW** | `AE140BXYDEG/EU` | R32 | `A7/W35 5.05` · `A7/W55 3.35` · `SCOP W35 4.68` · `EER A35/W18 4.46` | Samsung Climate Solutions EHS Mono HT Quiet Technical Data Book (EN 14511 / MCS) |
| **Samsung EHS Mono R290 5 / 8 / 12 / 16 kW** | `AE050CXYBEK/EU` · `AE080CXYBEK/EU` · `AE120CXYBEK/EU` · `AE160CXYBEK/EU` | R290 | `A7/W35 5.05 / 4.91 / 4.80 / 4.50` · `A7/W55 3.10 / 3.00 / 3.00 / 2.85` (75 °C max flow) | Samsung Climate Solutions EHS Mono R290 Technical Data Book (EN 14511) |
| **Samsung EHS Mono R32 Gen 6 5 / 8 / 12 / 16 kW** | `AE050RXYDEG/EU` · `AE080RXYDEG/EU` · `AE120RXYDEG/EU` · `AE160RXYDEG/EU` | R32 | `A7/W35 4.85 / 4.52 / 4.53 / 4.42` · `A7/W55 2.83 / 2.81 / 3.03 / 2.90` | Samsung Climate Solutions EHS Mono Gen 6 Technical Data Book (EN 14511) |
| **Grant Aerona³ 10 kW** | `HPID10R32` | R32 | `A7/W35 5.28` (`11.1/2.10 kW`) · `A7/W55 3.12` (`10.5/3.37 kW`) | Grant UK Aerona³ R32 Technical Datasheet (BS EN 14511) |
| **Generic / Custom ASHP** | `Custom` | R32/R290 | `A7/W35 4.80` · `A-7/W35 2.60` (manual kW capacity slider enabled) | Modeled Mid-Range R32/R290 ASHP Baseline |

[↑ Back to contents](#contents)

---

### 4.1 Unified Heat Pump & Solar Diverter Auto-Detection (and Eddi Export Guard)
* **Vaillant eBUSd Native 1× DHW Boost & Cancel (`HwcSFMode`):** GridIQ auto-detects your eBUSd controller circuit (`basv`, `720`, `700`, `ctlv2`, `ctlv3`, defaulting to `720`) and triggers hot water cycles via `{prefix}/{circuit}/HwcSFMode/set = load`, cancelling cleanly at the end of short Free Energy or Smart-Charge windows (`≥ 15 min`) with `HwcSFMode/set = auto` without altering `HwcOpMode` or `HwcTempDesired`. On myenergi Eddi, **Immersion Boost on Cheap/Free Slots** passes the exact remaining window minutes and cancels early via `myenergi.myenergi_eddi_boost` (`time: 0`). Use **Test Heat Pump** on **`GridIQ Thermal → Settings`** to run the guided non-short-cycling commissioning scorecard verifying telemetry, setpoint write/restore, `HwcSFMode` start/cancel, and optional diverter boost/cancel before going live.
* **One Auto-Detect Switch for All Modes:** Under **Configure → Heat Pump & Thermal**, ticking **Auto-detect heat pump & solar diverter entities on submit** scans Vaillant eBUSd MQTT sensors, standard Home Assistant heat pump integrations, and myenergi Eddi entities. In **Autonomous / Monitor-Only** mode, writable heat pump controls are never populated so your heat pump stays strictly read-only.
* **Extended Sensors & Live Hot Water Detection:** GridIQ accepts return temperature, flow rate (automatically converting `l/min` to `l/h`), compressor load/speed (`rps`, `Hz`, or `rpm`), unit-reported seasonal COPs, water pressure, runtime hours/starts, and **Heat Pump Operating State** (such as Vaillant eBUSd `Status01 pumpstate` reporting `hwc` or `water` for Hot Water cycles).
* **myenergi Eddi 3-Entity Setup & Export Guard:**
  1. **Power Sensor** (`sensor.myenergi_eddi_*_power_ct_internal_load`) — measures live immersion watts for load separation.
  2. **Control / Operating Mode Entity** (`select.myenergi_eddi_*_operating_mode`) — required to unlock the **Solar Diverter Export Guard** switch (`switch.*_solar_diverter_export_guard`). When enabled, GridIQ switches the Eddi to `Stopped` during paid export so 1.0 COP immersion heating does not undercut your higher-COP heat pump.
  3. **Text Status Sensor** (`sensor.myenergi_eddi_*_status`, optional) — distinguishes automatic solar `Diverting` from an intentional manual `Boosting` session on the Eddi wall unit or app, leaving your manual boosts untouched.

* **Automatic Hot Water Schedule & Health Checks (Zero Pi Changes Required):** When your Vaillant eBUSd MQTT integration is active, GridIQ can automatically request today's and tomorrow's read-only `HwcTimer` schedule via MQTT `/get` (never writing `/set`) or learn your controller's actual daily hot water hour passively. If you have Proactive Health Alerts enabled and map water pressure, compressor starts, or flow rate/return temperature sensors, GridIQ also monitors for low/dropping water pressure (`< 0.8 bar` or `≥ 0.4 bar` drop), compressor short-cycling (`≥ 4 starts/hr` over 3 hours), and restricted flow (`< 400 l/h` or `ΔT > 10°C`).

## 4b. Off-Grid Solar + Generator Mode (Victron GX, Modbus Reg 3500 & Generic Relays)

When **Off-Grid (Solar + Generator)** is selected under **Configure → Tariffs, Region & Forecasts**, GridIQ bypasses grid-tied ESS registers (`Reg 2700` / `Reg 2901`) and controls the generator directly:

* **Victron GX / MQTT (`victron_gx_switch`):** Auto-detects the Cerbo GX **Generator Manual Start** switch so the GX continues handling warm-up, cool-down, and its own hardware Low-SoC emergency auto-start independently.
* **Victron Direct Modbus TCP (`victron_modbus`):** Writes `1` (Start) / `0` (Stop) to holding **Register `3500`** (`com.victronenergy.generator` `/ManualStart`, Unit ID `100`).
* **Generic Switch (`generic_switch`):** Toggles any Home Assistant `switch.*` or `input_boolean.*` (e.g. Deye/Sunsynk `GEN` port, Shelly, or ESPHome dry contact).
* **Safety Guardrails:** GridIQ only turns off runs it started (never interrupting manual or Cerbo GX runs), enforces a **3-minute failed-start watchdog** (`< 0.3 kW` → stop + 60-minute lockout + push alert), applies **PhaseAssist** against your generator's rated kW while running, and shows a front-page **Short-Cycle Advisory** whenever pack bulk fill time is shorter than your minimum run time.

[↑ Back to contents](#contents)

---

## 5. Whole-Home Main Fuse "PhaseAssist" (Single-Phase & 3-Phase)

> **Software Coordination Only — Not Certified Electrical Protection:** GridIQ PhaseAssist is a soft peak-shaving layer (1–5 s polling interval) that coordinates battery charging, EV amps, and discharge assist. It **never** replaces certified hardware protection (DNO cut-out fuses, consumer-unit RCBOs, certified EV charger CT clamp curtailment, or inverter hardware AC input limits).

GridIQ separates three physically distinct electrical limits in one engine that works across brands (`engines/phase_assist.py`):

1. **House Main Fuse Rating (Per Phase — Universal):** Set your DNO fuse rating (`60 A`, `80 A`, `100 A`, or custom `5–200 A`; `0 = Off`) and Soft Shave Margin (default `90%`). Watches grid-meter import (`CONF_GRID_POWER` on 1P; `max(L1, L2, L3)` on 3P) and backs out grid-funded battery charging (excluding DC solar) so battery charging never oscillates against itself:
   * **Tier 1 — Smooth Battery Charge Throttling:** Caps AC battery charging to tightest-phase headroom scaled by the inverter's phase count (`N_inv = 1` or `3`), with a universal `< 0.4 kW` pause floor (never emitting `FORCE_CHARGE(0.0 kW)` to inverters that treat `0` as unthrottled) and a 45-second Flash/EEPROM-safe ramp-up cooldown.
   * **Tier 1.5 — Smart Sheddable & Opportunistic Dump Loads (`Configure → PhaseAssist Smart Loads`):** Optionally maps 1–3 switches (immersion heater, hot tub, workshop heater, dehumidifier) with per-phase targeting (`L1`/`L2`/`L3`/`All`). Immediately sheds loads on overloaded phases *before* EV throttling (restoring only GridIQ-shed loads after a 60 s cooldown and a `<90%` reset buffer). In dump mode, uses live/learned inverter & battery AC round-trip efficiency + wear cost ($P_{\text{stored}} = P_{\text{offpeak}} / (\eta_{\text{inv}}^2 \cdot \eta_{\text{batt,DC}}) + W_{\text{wear}}$) to divert only plunge prices, Free Energy, genuinely clipped solar above your DNO cap, or full-battery surplus when export falls below your stored replacement cost — with a 5-minute minimum run time to prevent rapid on/off switching and no manual pence sliders.
   * **Tier 2 — Coordinated EV Throttling:** Feeds exact remaining per-phase fuse and pass-through headroom into `ev_engine.py` to modulate EV amps smoothly in sync with the battery (replacing the legacy `ev_phase_limit_kw` slider retired in `v0.8.0-beta.36` so PhaseAssist is the single per-phase overload controller).
   * **Tier 3 — Active Battery Peak Shaving:** If non-battery load still exceeds the soft ceiling with SoC above hardware reserve, releases `HOLD_BATTERY` / `FORCE_CHARGE` cleanly to **`SELF_USE`** (never forcing negative export on 3-phase systems) with an 8% reset buffer.
   * **Tier 4 — Sustained Overload Safety Alerts:** If overload persists for **30+ seconds** after controllable loads are throttled, sends an urgent mobile/panel notification (bypassing quiet hours, 15-minute cooldown, auto-updating with a *"Resolved"* notice once clear).
2. **Optional Inline Pass-Through Limit (`0 A = Off` by default):** Leave off for standard grid-parallel CT-clamp hybrids (SolaX, Solis, Growatt, GoodWe, SolarEdge, LuxPower). Only configure if whole-home loads pass inline through an inverter transfer relay smaller than your street fuse (e.g. `35 A` Sunsynk 5 kW or `50 A` MultiPlus-II 5kVA).
3. **Dedicated Off-Grid Inverter Limit & Safe Islanded EV Interlock (`supports_island_mode` only):** Replaces the legacy hardcoded `7.0 kW` on-grid pause so high-capacity supplies (e.g. `3×100 A` running a 22 kW EV + 20 kW battery charge) run unthrottled On-Grid. While islanded Off-Grid, unexpected EV charging is paused immediately while GridIQ commands On-Grid reconnect — while preserving the **8-second `6 A` supplier-smart EV wake-up pulse** (allowing it off-grid if headroom exists, or deferring it cleanly until On-Grid sync completes if house load is high).

---

### 5.0b Opt-In Monthly Capacity-Tariff Peak Shaving (Belgium / Sweden / Norway)
For European grids with power-demand charges (**Flanders `Capaciteitstarief`** 15-min peak / `2.5 kW` floor, **Sweden `Effektavgift`** 60-min top-3 distinct days + optional `50%` night weight `22:00–06:00`, **Norway `Effektledd`** 60-min top-3 tiers), enable **Monthly Capacity-Tariff Peak Shaving** under **Configure → Tariffs, Region & Forecasts** (`Europe / International` market):
* **Rolling Interval Peak Tracker (`engines/capacity_tariff.py`):** Tracks average positive whole-home grid import (solar export never counts) across each 15-min or 60-min billing window, persists distinct-day monthly peaks in `storage.py`, and computes a real-time remaining power budget so brief 2–3 minute kettle spikes don't trigger panic shedding.
* **48h DP Peak-Breach Penalty (`engines/simulator.py`):** Automatically stretches overnight grid charging over more hours at lower kW instead of slamming the battery at full rate and inflating your monthly peak.
* **Real-Time PhaseAssist Guard (`engines/phase_assist.py` & `smart_loads.py`):** Enforces the whole-home capacity peak budget across **Tier 1** (battery charge throttle), **Tier 1.5** (shed Eddi/Smart Loads), **Tier 2** (EV amp clamp), and **Tier 3** (Self-Use active battery peak shaving).

### 5.1 Opt-In Zero-Export PV Curtailment & Negative Export Handling
When export prices drop below your configured **PV Curtailment Threshold** (default **`0.0 p/kWh`**, negative export only), GridIQ runs a 3-stage protection cascade and logs every transition in the **24h Decision Timeline**:
1. **Overnight Solar Headroom & Chronological Dynamic Reserve Floor:** `overnight_planner.py` leaves midday battery headroom (`max(strat_a, strat_b)`) while `dispatcher.py`'s chronological backward runway walk protects pre-solar morning demand without over-crediting spilled afternoon solar.
2. **Taper-Aware Smart Loads Soak-Up (`smart_loads.py`):** Uses live BMS Charge Current Limit (`bms_max_charge_kw`) + GridIQ's learned 7×6 `(SoC × Temp)` charge-taper curve to switch dump loads (e.g. Eddi / immersion / hot tub) ON as soon as solar surplus exceeds real-time battery absorption, live grid spill occurs, or forecast overflow exceeds empty pack capacity — holding steady using the solar forecast while curtailment is active to avoid rapid switching.
3. **Transition-Only Zero-Export PV Curtailment (Opt-In, `OFF` by default):**
   * **Victron Modbus TCP:** Writes ESS Reg `2706 = 0` (0 W feed-in limit), `2707 = 0` (block excess DC-coupled PV), and `2708 = 1` (block excess AC-coupled PV, inverted polarity) on entry, restoring `2706 = -1 (65535)`, `2707 = 1`, `2708 = 0` on exit or `SAFE_PARK`.
   * **Sunsynk / Deye:** Toggles `solar_sell` OFF on entry and restores your saved baseline on exit.
   * **Victron GX, GoodWe, SolarEdge, FoxESS, Sigenergy, GivEnergy, LuxPower, SolaX & Generic HA:** Uses optional **`Export Limit / Zero-Export Entity`** (`number` → `0`, `switch`, or `select`), restoring your saved baseline automatically. Writes happen **only when switching on or off** (at most twice per negative-export block) to protect EEPROM on SolaX/Solis inverters.

[↑ Back to contents](#contents)

---

## 6. Going Live Checklist (From Read-Only / Shadow Mode)

1. **Check Live Readings & Polarity First:** Verify live Solar, Grid, Battery, and Home watts on the **Live** tab match your inverter app.
2. **Disable Integration Read-Only Mode (Sigenergy / LuxPower) or Enable Power Control (SolarEdge):** Then run **GridIQ → Configure → Inverter, Battery & Grid → Rediscover Inverter Entities**.
3. **Run the 2-Minute Hardware Test:** Open **Controls → Hardware Commissioning & Scorecard** (or the **Shadow Mode banner**) and click **Test Inverter (2 min)** — watch each step highlight green live with measured watt deltas.
4. **Choose Your Control Scope:** Enable **Go Live (Charge-Only)** if you are awaiting an export MPAN or prefer no forced battery exports, or **Go Live (Full)** for full arbitrage optimization.

---

Don't see your inverter, charger, or car listed? Share your Home Assistant entity list from **Developer Tools → States** in **[GitHub Discussions — Hardware Support](https://github.com/CTRDevelopments/gridiq/discussions/categories/hardware-support)** to request an auto-detected adapter!

[↑ Back to contents](#contents)


---

## 7. Anker SOLIX Battery / Inverter & EV Chargers (Anker SOLIX V1 & Tesla Wall Connector)

### Anker SOLIX Home Batteries & Hybrid Inverters
GridIQ auto-detects both the official local Modbus TCP integration (`anker_solix_official` — Solarbank 4, Max AC, Max, XE, and Power Dock) and the community `ha-anker-solix` / SOLIX X1 integrations (`anker_solix`, `anker_solix_x1`).
* **Local Modbus TCP (Recommended):** Enable **Modbus TCP** under **Three-Party Control Settings** in the Anker app and install **Anker SOLIX Official** in Home Assistant. GridIQ automatically discovers SOC, PV, grid, load, operating mode, power direction, power setpoint, and reserve SOC.
* **Community Cloud / MQTT (`ha-anker-solix`):** Works cleanly for Solarbank 1/2/2 AC/3, Power Dock, and SOLIX X1, both in Shadow Mode and active control.

### Anker SOLIX V1 Smart EV Charger
Auto-detected from either the local Modbus TCP integration (`anker_solix_v1`) or `ha-anker-solix` (A5191 EV Charger MQTT), supporting start/stop control and live 6–32 A solar surplus modulation while ignoring Solarbank battery entities on the same account.

### Tesla Wall Connector (Gen 3 / Universal)
Home Assistant's built-in `tesla_wall_connector` integration polls the wallbox locally over LAN for live plug-in state, contactor state, current, voltage, and session energy (calculating live kW automatically from current × voltage when no power sensor is present). Because Tesla's local Wall Connector API is read-only, GridIQ automatically suggests your Tesla vehicle's charge switch and charging amps entities (`tesla_fleet`, `teslemetry`, or `tessie`) when installed, or runs cleanly in read-only monitoring mode for non-Tesla EVs.
