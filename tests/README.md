# GridIQ Developer Test & Deterministic Replay Guide

> **Note:** Everything inside `tests/` stays strictly in GitHub for local development and CI. Neither HACS nor the Home Assistant Marketplace installs this directory onto user systems.

---

## 1. Running the Full Safety Regression Suite

From the **repository root** (the directory containing `custom_components/` and `tests/`):

```bash
pip install pytest pytest-asyncio
python -m pytest -v
```

Run a targeted test by keyword:

```bash
python -m pytest tests/test_hardware_safety.py -k "diagnostics" -v
```

No live Home Assistant instance or external libraries (such as Pillow) are required — `tests/conftest.py` installs lightweight in-memory Home Assistant stubs automatically.

---

## 2. Deterministic Offline Replay (`tests/replay_bundle.py`)

`tests/replay_bundle.py` hydrates an isolated `FakeHass` + `GridIQCoordinator` from a redacted **GridIQ Debug Bundle** (`.json`), runs a single offline dispatcher cycle with **zero real hardware writes**, and prints the resulting decision, Tier 2 Health Check summary, and exact Home Assistant service calls.

It does **not** ship with dummy data — you pass it a real bundle downloaded from Home Assistant (or attached to a GitHub Issue).

### Step A — Obtain a Debug Bundle

* **In-Card (Recommended for CLI Replay):** Open **GridIQ Energy Card → Controls → System Actions & Adapter Health → Download Debug Bundle**.
* **Native Home Assistant:** Open **Settings → Devices & Services → GridIQ → ⋮ → Download diagnostics** *(note: HA wraps the payload inside a top-level `"data"` object; extract the `"data"` object if passing a native HA download to `replay_bundle.py`)*.

All API keys, tokens, UK postcodes, notification targets, and account/serial fields are automatically replaced with `**REDACTED**` before export.

### Step B — Replay the Bundle Locally

Run from the **repository root**:

```bash
python -m tests.replay_bundle path/to/gridiq-diagnostics-0.8.0-beta.39.json
```

Example output:

```text
GridIQ Deterministic Replay (bundle v0.8.0-beta.39)
  Recorded : Exporting 10.0 kW — Peak export window active
  Replayed : Exporting 10.0 kW — Peak export window active [dp_peak_export]
  Health   : healthy (6 ok, 0 warn, 0 err)
  Writes   : 2 HA service call(s)
    1. modbus.write_register -> {'hub': 'victron', 'address': 33, 'value': 3, 'slave': 227}
    2. modbus.write_register -> {'hub': 'victron', 'address': 2700, 'value': 62976, 'slave': 100}
```

### Step C — How to Debug an Issue with Replay

1. **Check `Health` first:** Many reports are immediately explained by an unavailable SoC sensor, inverted grid/battery polarity, read-only inverter mode, or active adapter conflict.
2. **Compare `Recorded` vs. `Replayed`:** Confirm the replay reproduces the reported decision or inverter write in `Writes`.
3. **Inspect the JSON directly:** Check `decision_timeline_24h` (what changed leading up to the incident), `live_entities` (raw states & units), `controls` (active switches/sliders), and `plan_summary` (the 48h DP schedule).
4. **Fix and re-run:** Edit the relevant engine or adapter under `custom_components/gridiq/` and re-run `python -m tests.replay_bundle <file.json>` until `Replayed` and `Writes` are correct.
5. **Convert to a permanent regression test:** Add a focused test in `tests/test_hardware_safety.py` calling `await async_replay_dispatch(bundle_dict)` (from `replay_bundle`), run `python -m pytest -v`, and delete the downloaded `.json` file before committing.

---

## 3. Quick Local Smoke-Test (No HA Download Needed)

To verify the CLI works locally before capturing a real bundle from Home Assistant, generate a temporary sample JSON and replay it from the repository root:

```bash
python -c "import json, tests.conftest as cf; from homeassistant.config_entries import ConfigEntry; from custom_components.gridiq.coordinator import GridIQCoordinator; from custom_components.gridiq.storage import GridIQStorage; from custom_components.gridiq.diagnostics import build_diagnostics_bundle; from custom_components.gridiq.const import CONF_BATTERY_SOC; h=cf.FakeHass(); h.states.set('sensor.soc','65',{'unit_of_measurement':'%'}); s=GridIQStorage(h); s.set_shadow_mode_bypass(True); c=GridIQCoordinator(h, ConfigEntry(entry_id='sample', data={CONF_BATTERY_SOC:'sensor.soc'}, options={}), s); open('sample_bundle.json','w').write(json.dumps(build_diagnostics_bundle(h,c), indent=2))"
python -m tests.replay_bundle sample_bundle.json
rm sample_bundle.json
```

*(On Windows PowerShell, replace `rm sample_bundle.json` with `Remove-Item sample_bundle.json`.)*
