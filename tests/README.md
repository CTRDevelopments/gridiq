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

`tests/replay_bundle.py` hydrates an isolated `FakeHass` + `GridIQCoordinator` from a redacted **GridIQ Debug Bundle** (`.json` or GitHub Discussion/Issue), runs a single offline dispatcher cycle with **zero real hardware writes**, and prints the resulting decision, Tier 2 Health Check summary, and exact Home Assistant service calls.

### Quick Smoke-Test (No Home Assistant Download Needed)

```bash
python -m tests.replay_bundle --sample
```

### Option A — Replay Directly from a GitHub Discussion or Issue (Fastest!)

Whenever a user clicks **Share to GitHub** in GridIQ (or attaches a `.json` bundle to a Discussion or Bug Report), replay it straight from GitHub with one command — no manual download needed:

```bash
python -m tests.replay_bundle --github https://github.com/CTRDevelopments/gridiq/discussions/42
```

Also accepts shorthand (`--github discussions/42`, `--github issues/15`, or `--github #42`). Add `--markdown` to print a formatted Markdown triage report.

*(Inside GitHub Codespaces, `gh` is pre-authenticated automatically; locally, export `GITHUB_TOKEN` or run `gh auth login` to read Discussions via GraphQL.)*

### Option B — Replay a Local Downloaded `.json` File

Both download methods work directly with `tests/replay_bundle.py`:

* **In-Card:** **GridIQ Energy Card → Controls → System Actions & Adapter Health → Download Debug Bundle**
* **Native Home Assistant:** **Settings → Devices & Services → GridIQ → ⋮ → Download diagnostics** *(HA's top-level `"data"` envelope is automatically unwrapped)*

```bash
python -m tests.replay_bundle path/to/gridiq-diagnostics-0.8.0-beta.39.json
```

---

## 3. Automated GitHub Actions Triage Bot (`.github/workflows/replay-diagnostics.yml`)

GridIQ includes a zero-server GitHub Actions workflow that automatically triages and replays user-submitted bundles:

* **Immediate Auto-Triage:** When a user posts a new Discussion (e.g. in **Diagnostics**) or Issue containing a `<!-- gridiq-bundle -->` JSON block or attached `.json` file, GitHub Actions runs `replay_bundle.py --markdown` offline and replies with a Tier 2 Health Check table, Recorded vs. Replayed decision, simulated HA Writes, and a 1-line Codespaces command.
* **Maintainer Re-Run Commands (`/replay` & `/replay dev`):**
  * After pushing a fix to `dev`, comment **`/replay dev`** on the Discussion or Issue — the bot checks out `dev`, re-runs the user's frozen bundle against your fix, and posts the updated result right on the thread.
  * Comment **`/replay`** (with no branch) to re-run against the default branch (`main`).
  * Only repository owners, members, and collaborators can trigger `/replay` commands.
* **Important One-Time Setup Note:** GitHub Actions only listens to `discussion`, `discussion_comment`, `issues`, and `issue_comment` events from workflows committed on your **default branch (`main`)**. If `tests/replay_bundle.py` is not on `main` yet, the workflow automatically falls back to checking out `dev` so auto-triage works immediately during beta testing.

---

## 4. Running in GitHub Codespaces (Browser-Only — No Local Python Needed)

If you work on GitHub.com in your browser and don't run a local terminal:

1. Open your `gridiq` repository on GitHub.com and switch the branch dropdown (top-left) to **`dev`**.
2. Click the green **`Code`** button → **`Codespaces`** tab → **`Create codespace on dev`**.
3. Wait for the browser VS Code workspace to load. The bottom **`TERMINAL`** pane opens directly in the **repository root** (`/workspaces/gridiq $`). *(If hidden, click `≡` → **Terminal → New Terminal**.)*
4. Replay any Diagnostics Discussion directly (or run the `--sample` smoke test):
   ```bash
   python -m tests.replay_bundle --github https://github.com/CTRDevelopments/gridiq/discussions/42
   python -m tests.replay_bundle --sample
   ```
5. To run the pytest suite in Codespaces:
   ```bash
   pip install pytest pytest-asyncio
   python -m pytest tests/test_hardware_safety.py -k "beta39" -v
   ```
6. **Clean up when done:** Close the tab, return to GitHub.com → **`Code` → `Codespaces`** → click **`...`** next to your codespace → **Delete** so it doesn't count against your monthly free storage quota.
