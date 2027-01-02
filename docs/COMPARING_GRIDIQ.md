# Comparing GridIQ: Predbat, EMHASS & evcc

> **Docs Navigation:** [Overview](../README.md) · [Quick-Start Guide](QUICK_START.md) · **Comparing GridIQ (this page)** · [Migrating to GridIQ](MIGRATING_TO_GRIDIQ.md) · [Full User Guide](USER_GUIDE.md) · [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md)

Every home energy optimization tool makes real engineering trade-offs. Below is an honest side-by-side matrix of what **GridIQ (`v0.9.0-beta.13`)** does today — including areas where **Predbat**, **EMHASS**, or **evcc** currently have capabilities GridIQ has not yet built.

---

## Full Honest Capability Comparison

| Capability | GridIQ (`v0.9.0`) | Predbat (`v10`) | EMHASS (`v0.21`) | evcc (`0.30x+`) |
| :--- | :--- | :--- | :--- | :--- |
| **100% Zero-YAML Native HA Integration & UI** | ✅ Full UI Config/Options Flow + auto-built cards | ❌ Uses `apps.yaml` + separate AppDaemon/add-on | ❌ Separate add-on + user-built HA automations | ❌ Separate standalone daemon |
| **Full Optimizer Free (No Sponsor Paywall)** | ✅ 100% free & open-source | ✅ Free core *(optional paid Cloud)* | ✅ 100% free & open-source | ❌ Sponsor token required for optimizer & some gear |
| **Live Per-Phase Main Fuse Protection (`PhaseAssist`)** | ✅ Live 1P/3P battery + load + EV throttling (1–5 s) | ❌ Plan-only whole-site cap *(no live per-phase)* | ❌ Plan-only power bounds | ⚠️ Circuit current cap *(EV focused)* |
| **Mixed-Brand `1 + 1` Dual Battery (Zero Circulation)** | ✅ Native UI, shared bus sign-lock & idle sleep | ⚠️ Manual multi-inverter YAML | ❌ Single composite battery only | ❌ Known multi-battery conflict edge cases |
| **Whole-Home & Plug-In Local Battery Coverage** | ✅ 25 local adapters *(incl. Victron, Sigenergy, Huawei, Fronius, Enphase, Powerwall, Anker, Marstek, Zendure, Hoymiles, Sessy, EcoFlow)* | ✅ Very broad *(incl. direct cloud APIs)* | ⚠️ User maps HA automations manually | ✅ Very broad Modbus/LAN template catalog |
| **Direct Cloud-Only Inverter APIs (No Local HA Integration)** | ❌ Local-first via HA integrations only | ✅ Direct cloud *(GivEnergy/SolaX/Sigenergy/AlphaESS)* | ❌ Via HA entities only | ⚠️ Local-first with some cloud templates |
| **48h Exact DP Battery & Tariff Optimization** | ✅ Backwards-induction DP (30m UK / 15m EU) | ✅ 5-min heuristic search kernel | ✅ LP / MILP (CVXPY / HiGHS) | ⚠️ Experimental cloud / self-hosted optimizer |
| **Shadow Mode (Read-Only Paper Trading) & Verified Ledger** | ✅ Zero-write learning + daily hindsight scorecard | ✅ Read-only mode + plan history | ⚠️ Manual dry-run only | ❌ No paper-trading ledger |
| **Off-Grid Solar + Generator Scheduling** | ✅ Built-in + Home / Boat / Campervan 3D scenes | ❌ Grid-tied focus | ❌ Grid-tied focus | ❌ Grid-tied focus |
| **Dual Simultaneous EV Wallboxes & Fleet Profiles** | ✅ 2 wallboxes, `Separate Supply`, `1P → 3P` cascade, unlimited EVs | ✅ Multi-car / multi-charger planning | ⚠️ Modeled as deferrable loads | ✅ Native multi-loadpoint leader |
| **EV Charger & Vehicle Brand Breadth** | ✅ 13 charger adapters *(incl. Easee, Zaptec, Wallbox, go-e)* & 12 vehicle brands *(incl. Kia/Hyundai, VW ID, Renault, Volvo, Polestar, MG)* | ⚠️ Medium *(Octopus/Ohme/Zappi/Wallbox/etc.)* | ⚠️ Via user HA automations | ✅ Huge native catalog *(100+ chargers & EVs)* |
| **Coupled 48h Thermal Heat Pump Physics & Learning** | ✅ 20 EN 14511 profiles, learned Tau/HTC + coupled DP | ⚠️ Load forecast + PredHeat | ⚠️ Basic thermal battery model | ⚠️ SG Ready / EEBus / staged heating rods |
| **Direct Local Heat Pump Write Control & Staged Immersion** | ✅ **Vaillant eBUSd**, **Panasonic HeishaMon**, **Samsung EHS (NASA/Modbus)**, **Universal 2-Relay SG Ready (BWP v1.1)** + **Binary-Weighted 3-Relay Staged Immersion** | ⚠️ Via HA entities / PredHeat | ⚠️ Via user HA automations | ✅ SG Ready + EEBus + staged relays |
| **Forward-Scheduled Flexible Appliances (Dishwasher / Dryer)** | ✅ Up to 4 appliances, 15-min presets + passive Shelly cycle learning, per-machine windows, 4 control/notify modes & interactive curve editor | ✅ Flexible load time-window scheduling | ✅ Full deferrable load MILP scheduling | ⚠️ Smart switch sockets |
| **Built-In Natural-Language Plan Explainer (HA Assist)** | ✅ Zero-LLM chips + local/cloud HA Conversation Agent | ✅ Native Chat page + MCP server | ❌ Not built-in | ❌ Not built-in |
| **PV Clipping Loss Plot & Battery CO₂ / Autarky Provenance** | ❌ *Planned* *(solar damping + clipping dump exist; chart/CO₂ provenance pending)* | ✅ Plots PV forecast after clipping | ⚠️ Self-discharge & CO₂ cost optional | ✅ True solar share / Autarky + CO₂ intensity |
| **Hardware-Level Expiring Hold Timers (HA-Crash Failsafe)** | ✅ Opt-in bounded 45–90 min hardware expiry (SolarEdge, SolaX, GivEnergy, LuxPower/EG4, FoxESS) + verified Stop/Unload restore & native HA Repairs | ✅ 15-min auto-expiring holds on Sigenergy Cloud | ❌ Not applicable | ⚠️ Device-dependent |

---

## Key Engineering Trade-Offs at a Glance

* **Time-Step Resolution & Update Schedule:** Predbat simulates at 5-minute steps with a C++ heuristic search kernel; GridIQ solves an exact backwards-induction Dynamic Programming (DP) policy at **30-minute** (UK) or **15-minute** (EU) billing settlement resolution (lightweight enough to run smoothly on a Raspberry Pi). Live execution runs much faster than the planning slots: a **clock-aligned 5-minute dispatch tick** (`:00:05`, `:05:05`, …) adjusts inverter charge/export rates, Smart Loads, billing, and battery/appliance learning; a **30-second EV loop** modulates wallbox amps; a **10-minute Flexibility/Axle poll** catches short-notice VPP events; a **15-minute MPC loop** tunes heat pumps; and **sub-second event listeners** handle grid outages, `PhaseAssist` main-fuse overloads, EV plug events, Miele/Home Connect ready triggers, and rate arrivals.
* **Local-First Hardware Coverage:** GridIQ covers **25 inverter & battery adapters** through local Home Assistant integrations (Modbus/GX/LAN/MQTT), **13 EV wallbox adapters**, **12 EV vehicle brand adapters**, and **20 audited heat pump profiles**. See the [Hardware Setup & Quirks Guide](HARDWARE_GUIDE.md) for per-brand setup details.
* **Zero-YAML & Hardware Safety:** Every setup step, dual-battery pairing, dual-wallbox layout, and safety commissioning check lives inside native Home Assistant UI flows — backed by Shadow Mode paper-trading, 3-way user-edit reconciliation, and clean Stop/Unload baseline restore.
* **Active Roadmap Priorities:** PV clipping / solar-provenance charts, universal Storm Watch outage reserves, and calendar-driven EV trip targets.

Ready to trial GridIQ safely alongside your existing setup? Continue to the **[Migrating to GridIQ Guide](MIGRATING_TO_GRIDIQ.md)**.
