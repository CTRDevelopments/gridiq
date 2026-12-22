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

### Quick Smoke-Test (No Home Assistant Download Needed)

Verify your local toolchain immediately with the built-in `--sample` flag from the **repository root**:

```bash
python -m tests.replay_bundle --sample
```

### Step A — Obtain a Real Debug Bundle

Both download methods work directly with `tests/replay_bundle.py`:

* **In-Card:** Open **GridIQ Energy Card → Controls → System Actions & Adapter Health → Download Debug Bundle**.
* **Native Home Assistant:** Open **Settings → Devices & Services → GridIQ → ⋮ → Download diagnostics** *(Home Assistant's top-level `"data"` envelope is automatically unwrapped by `replay_bundle.py`)*.

All API keys, tokens, UK postcodes, notification targets, and account/serial fields are automatically replaced with `**REDACTED**` before export.

### Step B — Replay the Bundle Locally

Run from the **repository root**:

```bash
python -m tests.replay_bundle path/to/gridiq-diagnostics-0.8.0-beta.39.json
```

Example output:

```text
GridIQ Deterministic Replay (bundle v0.8.0-beta.39 · path/to/gridiq-diagnostics-0.8.0-beta.39.json)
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
5. **Lock out regressions permanently:** Add a focused test in `tests/test_hardware_safety.py` calling `await async_replay_dispatch(bundle_dict)` (from `replay_bundle`), run `python -m pytest -v`, and delete the downloaded `.json` file before committing.
---

## 3. Running in GitHub Codespaces (Browser-Only — No Local Python Needed)

If you normally work on GitHub.com in your browser and don't run a local terminal:

1. Open your `gridiq` repository on GitHub.com and switch the branch dropdown (top-left) to **`dev`**.
2. Click the green **`Code`** button → **`Codespaces`** tab → **`Create codespace on dev`**.
3. Wait for the browser VS Code workspace to load. The bottom **`TERMINAL`** pane opens directly in the **repository root** (`/workspaces/gridiq $`). *(If hidden, click `≡` → **Terminal → New Terminal**.)*
4. Run the smoke-test or replay a bundle:
   ```bash
   python -m tests.replay_bundle --sample
   ```
   To run the pytest suite in Codespaces:
   ```bash
   pip install pytest pytest-asyncio
   python -m pytest tests/test_hardware_safety.py -k "beta39" -v
   ```
5. **To replay a real bundle:** Drag and drop your downloaded `gridiq-diagnostics-*.json` file into the left Explorer sidebar, run `python -m tests.replay_bundle <filename>.json`, and **Delete Permanently** the `.json` file afterward so user data is never committed.
6. **Clean up when done:** Close the tab, return to GitHub.com → **`Code` → `Codespaces`** → click **`...`** next to your codespace → **Delete** so it doesn't count against your monthly free storage quota.
