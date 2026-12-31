# GridIQ Quick-Start Guide (Setup for Beginners)

Welcome to **GridIQ**! This plain-English 10-minute guide takes you from zero to a working dashboard — **without risking a single setting on your inverter or EV charger**.

> **Safety First — 7-Day Read-Only Shadow Mode:**
> Every brand-new GridIQ install starts in **Read-Only Shadow Mode** automatically for the first **7 days**. During Shadow Mode, GridIQ sends **zero write commands** to your inverter, battery, heat pump, or charger — it only *reads* your sensors, learns how your home uses electricity, and shows you what it *would* have done and how much it *would* have saved you.

---

> **Docs Navigation:** [Overview](../README.md) · **Quick-Start Guide (this page)** · [Full User Guide](USER_GUIDE.md) · [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md)

## Contents

- [Before You Start (2-Minute Checklist)](#before-you-start-2-minute-checklist)
- [Step 1: Install GridIQ in Home Assistant](#step-1-install-gridiq-in-home-assistant)
  - [On Home Assistant `2026.11` or Newer (Built-In Marketplace — Easiest)](#on-home-assistant-202611-or-newer-built-in-marketplace--easiest)
  - [On Home Assistant `2024.12 – 2026.10` (HACS)](#on-home-assistant-202412--202610-hacs)
- [Step 2: Run the 5-Minute Setup Wizard](#step-2-run-the-5-minute-setup-wizard)
  - [Page 1 — Choose Your Hardware (Battery, Solar, Heat Pump & EV)](#page-1--choose-your-hardware-battery-solar-heat-pump--ev)
  - [Page 2 — Inverter, Battery & Grid Entities](#page-2--inverter-battery--grid-entities)
  - [Page 3 — Tariffs, Region & Forecasts (or Off-Grid Solar + Generator)](#page-3--tariffs-region--forecasts-or-off-grid-solar--generator)
  - [Page 4 (Optional) — EV / Heat Pump](#page-4-optional--ev--heat-pump)
- [Step 3: Add the GridIQ Dashboard Card (2 Lines — No Entity IDs!)](#step-3-add-the-gridiq-dashboard-card-2-lines--no-entity-ids)
- [Step 4: What to Do During Your First 7 Days (Shadow Mode)](#step-4-what-to-do-during-your-first-7-days-shadow-mode)
- [Step 5 (Optional): Plug GridIQ Into Home Assistant's Built-In Energy Dashboard](#step-5-optional-plug-gridiq-into-home-assistants-built-in-energy-dashboard)
- [Need Help or Want Native Support for Your Inverter / Charger?](#need-help-or-want-native-support-for-your-inverter--charger)

---

## Before You Start (2-Minute Checklist)

Make sure you already have these working in Home Assistant:

1. **Home Assistant `2024.12` or newer** (`2026.11+` includes the built-in **Home Assistant Marketplace**).
2. **Your Inverter / Battery already in Home Assistant:**
   * **Victron GX / Cerbo** (`victron_gx` / `victron_mqtt`) — *Auto-Detected*
   * **SolaX**, **Solis** (`solis_modbus` / `solax_modbus`), **Growatt**, or **Sofar** (separate entries in setup) — *Auto-Detected*
   * **GoodWe** (Built-In HA GoodWe or `mletenay` GoodWe EMS) — *Auto-Detected*
   * **Sigenergy SigenStor** (`Sigenergy ESS` / `TypQxQ/Sigenergy-Local-Modbus`, domain `sigen`) — *Auto-Detected* *(start with Read-Only Mode ON during your 7-day Shadow Mode trial!)*
   * **SolarEdge** (`solaredge_modbus_multi` or `solaredge_modbus` over local Modbus TCP — *no cloud*) — *Auto-Detected*
   * **LuxPower** (`ant0nkr/luxpower-ha-integration`, `LuxPython_DEV`, or local `eg4_web_monitor` over local Modbus TCP — *no cloud*) — *Auto-Detected*
   * **Sunsynk** or **Deye** (`solarman` LAN, `kellerza/sunsynk` MQTT, Solar Assistant, or ESPHome — *no cloud*) — *Auto-Detected*
   * **Other brands (GivEnergy, FoxESS, Huawei, etc.):** Choose **Generic Home Assistant Inverter** — you can test full 48h planning, tariff comparison, and Shadow Potential immediately!
3. **Optional (Recommended):**
   * **Solcast Solar** (`solcast_solar`) — free hobbyist account gives GridIQ your hourly rooftop solar forecast.
   * **Octopus Energy (`BottlecapDave`)** or **EDF Energy UK (`stevekirtley/HomeAssistant-EDFEnergy`)** — optional; GridIQ already fetches UK regional tariff rates automatically from your postcode with **no API key needed**, and auto-discovers your account sensors if either integration is installed.
   * **EV & Charger (Optional):** Auto-detected charger support for **Victron EVCS** and **Ohme (Home Pro / Home / Go / ePod via Core HA Ohme)**, plus auto-detected vehicle support for **Tesla**, **Porsche**, **MINI / BMW (CarData)**, **Audi (Audi Connect)**, **Škoda (Official HA Škoda / MySkoda)**, or any **Generic EV**.

[↑ Back to contents](#contents)

---

## Step 1: Install GridIQ in Home Assistant

### On Home Assistant `2026.11` or Newer (Built-In Marketplace — Easiest)
1. Open **Settings → Marketplace**.
2. Click **Add from link** in the top-right corner *(approve the GitHub sign-in prompt if asked)*.
3. Paste:
   ```text
   https://github.com/CTRDevelopments/gridiq
   ```
   Choose **Integration** if asked for Type, then click **Add**.
4. Open **GridIQ Energy Controller** and click **Install**.

*(Want to test the latest pre-release beta? Tick **Show beta versions** / enable pre-releases on the GridIQ repository entry before clicking Install.)*

### On Home Assistant `2024.12 – 2026.10` (HACS)
1. Open **HACS → Integrations → ⋮ (top right) → Custom repositories**.
2. Add `https://github.com/CTRDevelopments/gridiq` as Category **Integration**, download **GridIQ Energy Controller**, and **Restart Home Assistant**.

[↑ Back to contents](#contents)

---

## Step 2: Run the 5-Minute Setup Wizard

Go to **Settings → Devices & Services → + Add Integration → GridIQ Energy Controller**.

### Page 1 — Choose Your Hardware (Battery, Solar, Heat Pump & EV)
* **Inverter / Battery Adapter:** Pick your inverter from the dropdown (if yours supports auto-detection, GridIQ will pre-fill your entities on the next screen!). If your brand isn't listed yet, pick **Generic Home Assistant Inverter (Manual / Advisory)**.
* Tick only the hardware you own (**Home Battery / Inverter**, **Solar PV**, **Heat Pump**, **EV Charger**). For **Heat-Pump-Only** or **EV-Only** setups with no home battery, untick **Home Battery / Inverter** and GridIQ will skip inverter setup automatically.

### Page 2 — Inverter, Battery & Grid Entities
* If you picked an auto-detected adapter, check the pre-filled boxes and click **Submit**.
* If you picked **Generic Home Assistant Inverter**, map these 5 core read-only sensors:
  1. **Battery State of Charge (%)**
  2. **Battery Power** *(note: if your dashboard shows charging/discharging backwards later, tick **Invert Battery Power Sign** here)*
  3. **Live Solar PV Power**
  4. **Grid Power** *(tick **Invert Grid Power Sign** if your inverter reports export as positive instead of import)*
  5. **Home Load / Consumption Power**
* Set **Electrical Supply Topology** to **Single-Phase** (most UK homes) or **Three-Phase**.

### Page 3 — Tariffs, Region & Forecasts (or Off-Grid Solar + Generator)
* **UK Grid-Tied Installs:** Enter your **UK Postcode** (e.g. `DE65 6BP`) to resolve regional electricity prices automatically, then pick your **Active Tariff Pairing** and 2–3 **Comparison Tariffs**.
  * *Thinking of switching to Octopus Energy?* Using our optional [Octopus Energy referral link](https://share.octopus.energy/sage-panda-520) splits **£100 bill credit (£50 each)** on domestic switches (or **£150 / £75 each** for business accounts) and helps support GridIQ at no cost to you. *(GridIQ is an independent open-source project, not affiliated with Octopus Energy.)*
* **Europe / International Spot Installs:** Switch the top dropdown to **Europe / International**, pick your Nord Pool, EPEX Spot, ENTSO-e, or Tibber sensor, and enter any optional VAT or supplier fees.
* **Off-Grid (Solar + Generator) Installs:** Switch the top dropdown to **Off-Grid (Solar + Generator)** — GridIQ hides all utility tariff and export settings automatically, lets you pick your 3D Live View scene (**Off-Grid Home**, **Narrowboat**, or **Campervan**), auto-detects a Victron GX **Generator Manual Start** switch (or lets you pick Modbus Register `3500` / any HA `switch.*`), and lets you set your **Generator Rated Output (`kW`)** and **Weekday / Weekend Favourable Hours**. See **[User Guide — Section 10c](USER_GUIDE.md#10c-off-grid-solar--generator-mode-homes-boats--campervans)** for full details.
* **Solar Forecast (Recommended for Grid & Off-Grid):** Pick your **Solcast** (recommended), **Open-Meteo**, or **Forecast.Solar** sensors if installed.
* **Event Reminder Alerts (Optional, Grid-Tied):** Leave **Enable Grid Flexibility Event Notifications** OFF if you don't want alerts. To get mobile reminders before Octopus Power Up/Down, EDF Power Perks, or Axle VPP events, toggle it **ON**, submit, and tick only the specific phone(s), tablet(s), or Home Assistant Notifications Panel you want alerted.

### Page 4 (Optional) — EV / Heat Pump
* **Heat Pump & Solar Diverter:** Pick your heat pump connection mode (**Autonomous / Monitor-Only** for read-only forecasting and battery reserve, **Vaillant eBUSd**, or **Generic Home Assistant Heat Pump**), tick **Auto-detect heat pump & solar diverter entities on submit**, and confirm the pre-filled sensors (plus optional myenergi Eddi Power CT, Operating Mode, and Status sensors).
* **EVs & Wallboxes (EV-Only Supported):** During initial setup, map your charger and vehicles (EV1 & EV2). Have 3 or more cars? Tick **Add another EV after saving (EV3, EV4, …)** to add as many vehicles as you need. Afterward, GridIQ separates them cleanly into two Configure menus: **`EVs`** (vehicle profiles, Ready-By caps, and extra cars EV3+) and **`Wallboxes`** (Wallbox 01 plus an optional **Second EV Wallbox** for twin-bay installs, including independent **`Separate Supply`** meters and fuses). If you unticked Battery, Solar, and Heat Pump on Page 1, GridIQ skips solar forecast setup automatically.

[↑ Back to contents](#contents)

---

## Step 3: Add the GridIQ Dashboard Card (2 Lines — No Entity IDs!)

1. Open any Home Assistant dashboard → click the **Pencil (Edit)** icon → **+ Add Card**.
2. Scroll to the bottom and click **Manual** (YAML).
3. Replace the box with just these two lines and click **Save**:

```yaml
type: custom:gridiq-card
```

*(The Energy card opens straight to the **3D Isometric Home View (`Visual`)** by default and automatically switches between **Boxed** desktop and compact **On-Hardware** mobile layouts. You can toggle **`Visual | Classic`** or **`⊞ Auto / Boxed / On-HW`** right from the header — remembered per device — or pin optional YAML defaults:)*

```yaml
type: custom:gridiq-card
default_live_view: visual   # visual (default) | classic
visual_layout: auto         # auto (default) | boxed | onhw
fit_viewport: auto          # auto (default) | true | false (zero-scroll Panel fit)
kiosk_mode: false           # true for wall tablets (hides header/tabs & locks taps)
```

### Wall-Tablet Kiosk Cards (No YAML Needed)
In **+ Add Card**, search for **`GridIQ Kiosk`** to drop in a clean wall-tablet display (headers, tabs, and controls hidden automatically) for any single module or combination:
* Single panels: **GridIQ Kiosk — Energy**, **Heat Pump**, or **EV**
* Combined panels: **Energy + EV**, **Energy + Heat Pump**, **Heat Pump + EV**, or **Energy + Heat Pump + EV** (`custom:gridiq-kiosk-all-card`)
* Every preset accepts `visual_layout: boxed` (default, matching stacked 4:3 cards) or `visual_layout: onhw` (compact floating badges).

*(If you enabled EV or Heat Pump, you can also add `type: custom:gridiq-ev-card` and `type: custom:gridiq-thermal-card` the exact same way — all three cards auto-discover your GridIQ hub automatically!)*

*(Tip: If the card doesn't appear right away, hard-refresh your browser with `Ctrl+Shift+R` / `Cmd+Shift+R`, or clear the frontend cache in the HA Companion App under **Settings → Companion App → Debugging → Reset frontend cache**.)*

[↑ Back to contents](#contents)

---

## Step 4: What to Do During Your First 7 Days (Shadow Mode)

You should now see a purple **Shadow Mode Active** banner on your Live tab confirming **zero hardware writes** (including zero generator start/stop commands if you chose Off-Grid mode). Here is how to get the most out of your trial week:

1. **Check the Live Tab (2 minutes):** The default **Visual** 3D Home View shows only the hardware you enabled (Solar, EV + 3D Wallbox, Heat Pump, and optional Smart Loads). Tap any box or perimeter node to jump straight to its tab (**Solar**, **Agenda**, **Rates**, or **Controls**), tap the one-line **Latest Decision** bar to open the **24h Decision Timeline**, or tap **Classic** for the original gauge cockpit. If Grid or Battery arrows flow the wrong way, flip **Invert Sign** under **Settings → Devices & Services → GridIQ → Configure → Inverter, Battery & Grid**.
   - *(Optional)* To shed or dump surplus into immersion heaters, hot tubs, or workshop heaters, map 1–3 switches under **Configure → PhaseAssist Smart Loads (Shed & Dump)** — GridIQ only creates smart-load entities and UI tiles when switches are configured.
2. **Set Your Battery Size & Rates (Controls Tab):** Open **Controls → Hardware & Limits** and enter your usable battery capacity (`kWh`), max charge/export rate (`kW`), and minimum reserve floor (`%`).
3. **Watch the Agenda Tab:** Explore GridIQ's 48-hour plan — click any row to see *why* GridIQ chose to charge, hold, or export in that half-hour slot.
4. **Check Your Shadow Potential (Rates Tab):** After your first midnight rollover (`00:01`), open **Rates → Verified Savings & Daily Score Ledger** to see **Shadow Potential (+£X.XX)** — a realistic estimate of what GridIQ would have saved you if it had been live!
5. **Run the 2-Minute Hardware Test & Go Live When Ready:** Before going live, tap **Run 2-Min Hardware Test** on the Shadow Mode banner (or open the **Hardware Commissioning & Scorecard** accordion under **Controls**) to confirm your sensors, charge pulse, hold, and export all tick green with measured live watts and automatic baseline restore. When ready, enable **Go Live (Charge-Only)** (no forced battery exports — great while awaiting an export MPAN) or **Go Live (Full)**!

![GridIQ 2-Minute Hardware Commissioning Scorecard](images/commissioning-scorecard.png)

[↑ Back to contents](#contents)

---

## Step 5 (Optional): Plug GridIQ Into Home Assistant's Built-In Energy Dashboard

GridIQ exposes ready-made `kWh` and live `kW` sensors for **Electricity Grid**, **Solar Panels**, **Home Battery Storage**, and **Home Consumption** (including automatic battery polarity normalization and live `£/kWh` import/export rates) — no manual Riemann sum YAML needed.

See the exact field-by-field mapping table in **[User Guide — Section 13b](USER_GUIDE.md#13b-connecting-gridiq-to-home-assistants-built-in-energy-dashboard)**.

[↑ Back to contents](#contents)

---

## Supporting GridIQ (Optional — Always Free, Zero Paywalls)

GridIQ stays 100% free and open source. If it helps cut your bills and you'd like to chip in toward development and test hardware, you can support the project on **[Ko-fi](https://ko-fi.com/gridiq)** or **[GitHub Sponsors](https://github.com/sponsors/CTRDevelopments)**.

## Need Help or Want Native Support for Your Inverter / Charger?

* 💬 **Setup Questions & Tariff Help:** [GitHub Discussions — Q&A](https://github.com/CTRDevelopments/gridiq/discussions/categories/q-a)
* 🔌 **Request Auto-Detection for Another Inverter, EV, or Charger:** [GitHub Discussions — Hardware Support](https://github.com/CTRDevelopments/gridiq/discussions/categories/hardware-support) *(just paste your HA entity names from Developer Tools → States!)*
* 🔧 **Inverter & Charger Quirks / Commissioning Test Matrix:** [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md)
* 📖 **Full Technical Manual:** [GridIQ User Guide](USER_GUIDE.md)
* 🐛 **Report a Bug or Share Diagnostics:** Click **Share to GitHub** in **Controls → System Actions & Adapter Health** to post a redacted bundle straight to **[GitHub Diagnostics](https://github.com/CTRDevelopments/gridiq/discussions/categories/diagnostics)** for instant automated triage, or file a **[GitHub Issue](https://github.com/CTRDevelopments/gridiq/issues/new/choose)** with a downloaded **Debug Bundle**.

[↑ Back to contents](#contents)
