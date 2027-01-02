"""Unshipped developer tool for deterministic local & CI replay of GridIQ Diagnostics Bundles.

Lives strictly in tests/ (never packaged or installed into user Home Assistant configs).
Supports:
  - GridIQ in-card "Download Debug Bundle" JSON files
  - Home Assistant native "Download diagnostics" JSON files (auto-unwraps top-level "data")
  - GitHub Discussions & Issues via --github <url-or-number> (embedded JSON or attached .json)
  - GitHub Actions event JSON via --event-file <GITHUB_EVENT_PATH> (safe, zero shell interpolation)
  - Markdown triage report output via --markdown (for automated GitHub replies)

Usage:
    python -m tests.replay_bundle path/to/gridiq-diagnostics.json
    python -m tests.replay_bundle --sample
    python -m tests.replay_bundle --github https://github.com/CTRDevelopments/gridiq/discussions/42
    python -m tests.replay_bundle --event-file "$GITHUB_EVENT_PATH" --markdown --output /tmp/reply.md
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Ensure repo root & Home Assistant test stubs are loaded when invoked via CLI
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

import conftest  # noqa: E402, F401 - installs Home Assistant stubs on import
from conftest import FakeHass  # noqa: E402

from homeassistant.config_entries import ConfigEntry  # noqa: E402

from custom_components.gridiq.const import (  # noqa: E402
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_PV_POWER,
)
from custom_components.gridiq.coordinator import GridIQCoordinator  # noqa: E402
from custom_components.gridiq.diagnostics import (  # noqa: E402
    build_diagnostics_bundle,
    run_health_checks,
)
from custom_components.gridiq.storage import GridIQStorage  # noqa: E402

DEFAULT_GITHUB_REPO = "CTRDevelopments/gridiq"
EXIT_NO_BUNDLE = 3

_MARKER_JSON_RE = re.compile(
    r"<!--\s*gridiq-bundle\s*-->\s*```(?:json)?\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_ATTACHMENT_JSON_RE = re.compile(
    r"https://(?:github\.com/user-attachments/files/\d+/[^\s\)\"<>]+\.json"
    r"|gist\.githubusercontent\.com/[^\s\)\"<>]+\.json)",
    re.IGNORECASE,
)
_GH_URL_RE = re.compile(
    r"https?://github\.com/([^/\s]+)/([^/\s]+)/(discussions|issues)/(\d+)",
    re.IGNORECASE,
)
_GH_SHORT_RE = re.compile(r"^(discussions|issues)/(\d+)$", re.IGNORECASE)


@dataclass
class ReplayReport:
    """Structured result of replaying a user-submitted diagnostics bundle locally."""

    bundle_version: str
    recorded_debug_status: str
    recorded_decision_summary: str
    replayed_debug_status: str
    replayed_decision_summary: str
    replayed_reason_code: str
    service_calls: list[dict[str, Any]] = field(default_factory=list)
    health_checks: dict[str, Any] = field(default_factory=dict)
    unwrapped_ha_envelope: bool = False
    inverter_backend: str = "unknown"
    pv_coupling: str = "ac_coupled"
    offgrid_mode: bool = False
    secondary_battery_enabled: bool = False
    secondary_battery_backend: str = ""


def _unwrap_bundle_dict(data: Any) -> dict[str, Any]:
    """Validate and unwrap either a direct GridIQ bundle or HA's native 'data' wrapper."""
    if not isinstance(data, dict):
        raise ValueError("Invalid GridIQ diagnostics bundle: top-level JSON must be an object")

    if (
        "schema_version" not in data
        and isinstance(data.get("data"), dict)
        and "schema_version" in data["data"]
    ):
        unwrapped = dict(data["data"])
        unwrapped["_unwrapped_ha_envelope"] = True
        data = unwrapped

    if "schema_version" not in data:
        raise ValueError(
            "Invalid GridIQ diagnostics bundle: missing 'schema_version' "
            "(neither at top level nor under Home Assistant's 'data' key)"
        )
    return data


def load_bundle(path_or_dict: str | Path | dict[str, Any]) -> dict[str, Any]:
    """Load a GridIQ diagnostics JSON bundle, automatically unwrapping HA's native 'data' envelope."""
    if isinstance(path_or_dict, dict):
        data = path_or_dict
    else:
        raw = Path(path_or_dict).read_text(encoding="utf-8")
        data = json.loads(raw)
    return _unwrap_bundle_dict(data)


def _resolve_github_token(explicit_token: str | None = None) -> str | None:
    """Resolve GitHub token from explicit arg, environment, or pre-authenticated `gh` CLI."""
    if explicit_token:
        return explicit_token.strip()
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        tok = proc.stdout.strip()
        if proc.returncode == 0 and tok:
            return tok
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        pass
    return None


def _http_get_text(url: str, *, token: str | None = None, accept: str | None = None) -> str:
    headers = {"User-Agent": "GridIQ-Replay-Tool/1.0"}
    if accept:
        headers["Accept"] = accept
    if token and ("api.github.com" in url or "github.com/user-attachments" in url):
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, headers=headers, method="GET")
    with urlopen(req, timeout=20) as resp:  # noqa: S310 - strictly HTTPS GitHub endpoints
        raw = resp.read(2_500_000)  # 2.5 MB safety cap
    return raw.decode("utf-8", errors="replace")


def _http_graphql(query: str, variables: dict[str, Any], *, token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "User-Agent": "GridIQ-Replay-Tool/1.0",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urlopen(req, timeout=20) as resp:  # noqa: S310
        return json.loads(resp.read(2_500_000).decode("utf-8", errors="replace"))


def extract_bundle_from_markdown(
    text: str,
    *,
    token: str | None = None,
    allow_remote_attachment: bool = True,
) -> dict[str, Any] | None:
    """Extract a GridIQ diagnostics JSON bundle from a GitHub Discussion/Issue body.

    Search order:
      1. Explicit `<!-- gridiq-bundle -->` fenced JSON block (produced by Share to GitHub)
      2. Any fenced JSON block containing `"schema_version"`
      3. Attached GitHub `.json` file URL (`user-attachments/files/.../*.json`)
    Returns `None` when the text does not contain a GridIQ diagnostics bundle.
    """
    if not text or not isinstance(text, str):
        return None

    m = _MARKER_JSON_RE.search(text)
    if m:
        try:
            return _unwrap_bundle_dict(json.loads(m.group(1)))
        except (ValueError, json.JSONDecodeError):
            pass

    for m in _FENCED_JSON_RE.finditer(text):
        blob = m.group(1)
        if '"schema_version"' not in blob:
            continue
        try:
            return _unwrap_bundle_dict(json.loads(blob))
        except (ValueError, json.JSONDecodeError):
            continue

    if allow_remote_attachment:
        for url in _ATTACHMENT_JSON_RE.findall(text):
            try:
                raw_json = _http_get_text(url, token=token)
                return _unwrap_bundle_dict(json.loads(raw_json))
            except (HTTPError, URLError, ValueError, json.JSONDecodeError, OSError):
                continue

    return None


def fetch_github_thread(
    ref: str,
    *,
    repo: str = DEFAULT_GITHUB_REPO,
    token: str | None = None,
) -> dict[str, Any]:
    """Fetch a GitHub Discussion or Issue body + metadata from a URL or shorthand reference."""
    tok = _resolve_github_token(token)
    ref_clean = str(ref or "").strip()
    owner, name = repo.split("/", 1)
    kind: str | None = None
    number: int | None = None

    m_url = _GH_URL_RE.search(ref_clean)
    if m_url:
        owner, name, kind, num_s = m_url.group(1), m_url.group(2), m_url.group(3).lower(), m_url.group(4)
        number = int(num_s)
    else:
        m_short = _GH_SHORT_RE.match(ref_clean)
        if m_short:
            kind, number = m_short.group(1).lower(), int(m_short.group(2))
        else:
            digits = ref_clean.lstrip("#")
            if digits.isdigit():
                number = int(digits)

    if number is None:
        raise ValueError(
            f"Unsupported GitHub reference {ref!r}. Use a full Discussion/Issue URL, "
            "'discussions/42', 'issues/42', or '#42'."
        )

    def _fetch_discussion() -> dict[str, Any]:
        url = f"https://github.com/{owner}/{name}/discussions/{number}"
        if tok:
            query = """
            query($owner: String!, $name: String!, $number: Int!) {
              repository(owner: $owner, name: $name) {
                discussion(number: $number) {
                  id
                  number
                  title
                  body
                  url
                  comments(first: 25) {
                    nodes { body }
                  }
                }
              }
            }
            """
            res = _http_graphql(query, {"owner": owner, "name": name, "number": number}, token=tok)
            disc = ((res.get("data") or {}).get("repository") or {}).get("discussion")
            if isinstance(disc, dict):
                bodies = [str(disc.get("body") or "")]
                for node in ((disc.get("comments") or {}).get("nodes") or []):
                    if isinstance(node, dict) and node.get("body"):
                        bodies.append(str(node["body"]))
                return {
                    "kind": "discussion",
                    "number": number,
                    "title": str(disc.get("title") or ""),
                    "url": str(disc.get("url") or url),
                    "bodies": bodies,
                }
        html = _http_get_text(url, token=None)
        return {
            "kind": "discussion",
            "number": number,
            "title": f"Discussion #{number}",
            "url": url,
            "bodies": [html],
        }

    def _fetch_issue() -> dict[str, Any]:
        api_url = f"https://api.github.com/repos/{owner}/{name}/issues/{number}"
        issue = json.loads(_http_get_text(api_url, token=tok, accept="application/vnd.github+json"))
        bodies = [str(issue.get("body") or "")]
        try:
            c_url = f"{api_url}/comments?per_page=25"
            comments = json.loads(_http_get_text(c_url, token=tok, accept="application/vnd.github+json"))
            if isinstance(comments, list):
                for c in comments:
                    if isinstance(c, dict) and c.get("body"):
                        bodies.append(str(c["body"]))
        except (HTTPError, URLError, ValueError, OSError):
            pass
        return {
            "kind": "issue",
            "number": number,
            "title": str(issue.get("title") or f"Issue #{number}"),
            "url": str(issue.get("html_url") or f"https://github.com/{owner}/{name}/issues/{number}"),
            "bodies": bodies,
        }

    if kind == "discussions":
        return _fetch_discussion()
    if kind == "issues":
        return _fetch_issue()

    if tok:
        try:
            disc = _fetch_discussion()
            if disc.get("bodies") and disc["bodies"][0]:
                return disc
        except Exception:  # noqa: BLE001
            pass
    return _fetch_issue()


def build_sample_bundle() -> dict[str, Any]:
    """Generate an in-memory sample diagnostics bundle for quick local CLI smoke testing."""
    hass = FakeHass()
    cfg = {
        CONF_BATTERY_SOC: "sensor.sample_battery_soc",
        CONF_BATTERY_POWER: "sensor.sample_battery_power",
        CONF_GRID_POWER: "sensor.sample_grid_power",
        CONF_HOME_POWER: "sensor.sample_home_power",
        CONF_PV_POWER: "sensor.sample_pv_power",
    }
    hass.states.set("sensor.sample_battery_soc", "65", {"unit_of_measurement": "%"})
    hass.states.set("sensor.sample_pv_power", "2.4", {"unit_of_measurement": "kW"})
    hass.states.set("sensor.sample_grid_power", "-1.8", {"unit_of_measurement": "kW"})
    hass.states.set("sensor.sample_battery_power", "-1.2", {"unit_of_measurement": "kW"})
    hass.states.set("sensor.sample_home_power", "1.8", {"unit_of_measurement": "kW"})

    storage = GridIQStorage(hass)
    storage.set_shadow_mode_bypass(True)
    entry = ConfigEntry(entry_id="sample_replay_hub", data=cfg, options={})
    coordinator = GridIQCoordinator(hass, entry, storage)
    coordinator.data["active_import_rate_gbp"] = 0.245
    coordinator.data["active_export_rate_gbp"] = 0.150
    coordinator.data["dispatcher_attrs"] = {
        "debug_status": "Standing By",
        "decision_summary": "Sample daytime self-use & solar export",
        "hardware_applied": True,
    }
    return build_diagnostics_bundle(hass, coordinator, summary_only=False)


def build_sample_offgrid_bundle() -> dict[str, Any]:
    """Generate a self-contained Off-Grid Solar + Generator sample diagnostics bundle."""
    hass = FakeHass()
    hass.states.set("sensor.batt_soc", "52", {"unit_of_measurement": "%"})
    hass.states.set("sensor.batt_pwr", "-650", {"unit_of_measurement": "W"})
    hass.states.set("sensor.pv_pwr", "1200", {"unit_of_measurement": "W"})
    hass.states.set("sensor.home_pwr", "1850", {"unit_of_measurement": "W"})
    hass.states.set("switch.cerbo_gen_start", "off")
    hass.states.set("sensor.cerbo_gen_power", "0", {"unit_of_measurement": "W"})

    storage = GridIQStorage(hass)
    storage.set_shadow_mode_bypass(True)
    entry = ConfigEntry(
        entry_id="sample_offgrid",
        data={
            "inverter_backend": "victron_gx",
            "market_region": "offgrid",
            "battery_soc": "sensor.batt_soc",
            "battery_power": "sensor.batt_pwr",
            "pv_power": "sensor.pv_pwr",
            "home_power": "sensor.home_pwr",
            "gen_control_method": "victron_gx_switch",
            "gen_start_switch": "switch.cerbo_gen_start",
            "gen_power_entity": "sensor.cerbo_gen_power",
            "gen_rated_kw": 6.0,
        },
        options={},
    )
    coordinator = GridIQCoordinator(hass, entry, storage)
    coordinator.data["dispatcher_attrs"] = {
        "debug_status": "Off-Grid Standby",
        "decision_summary": "Sample off-grid solar + battery operation",
        "hardware_applied": True,
    }
    return build_diagnostics_bundle(hass, coordinator, summary_only=False)


def build_sample_dual_battery_bundle() -> dict[str, Any]:
    """Generate a self-contained 1+1 Mixed-Brand Dual-Battery sample diagnostics bundle."""
    hass = FakeHass()
    hass.states.set("sensor.batt_soc", "68", {"unit_of_measurement": "%"})
    hass.states.set("sensor.batt_pwr", "-1100", {"unit_of_measurement": "W"})
    hass.states.set("sensor.pv_pwr", "900", {"unit_of_measurement": "W"})
    hass.states.set("sensor.grid_pwr", "0", {"unit_of_measurement": "W"})
    hass.states.set("sensor.home_pwr", "2000", {"unit_of_measurement": "W"})
    hass.states.set("sensor.marstek_soc", "82", {"unit_of_measurement": "%"})
    hass.states.set("sensor.marstek_power", "0", {"unit_of_measurement": "W"})

    storage = GridIQStorage(hass)
    storage.set_shadow_mode_bypass(True)
    entry = ConfigEntry(
        entry_id="sample_dual",
        data={
            "inverter_backend": "victron_modbus",
            "battery_soc": "sensor.batt_soc",
            "battery_power": "sensor.batt_pwr",
            "pv_power": "sensor.pv_pwr",
            "grid_power": "sensor.grid_pwr",
            "home_power": "sensor.home_pwr",
            "enable_secondary_battery": True,
            "sec_inverter_backend": "marstek_venus",
            "sec_battery_soc": "sensor.marstek_soc",
            "sec_battery_power": "sensor.marstek_power",
            "sec_battery_capacity_kwh": 5.12,
        },
        options={},
    )
    coordinator = GridIQCoordinator(hass, entry, storage)
    coordinator.data["active_import_rate_gbp"] = 0.245
    coordinator.data["active_export_rate_gbp"] = 0.150
    coordinator.data["secondary_battery"] = {"enabled": True, "online": True, "role_status": "Sleeping (0 W)"}
    return build_diagnostics_bundle(hass, coordinator, summary_only=False)


def hydrate_coordinator_from_bundle(
    bundle: dict[str, Any],
    *,
    shadow_bypass: bool = True,
) -> tuple[FakeHass, GridIQCoordinator]:
    """Create an isolated FakeHass + GridIQCoordinator hydrated from a redacted diagnostics bundle."""
    hass = FakeHass()

    live_entities = bundle.get("live_entities") or {}
    if isinstance(live_entities, dict):
        for eid, info in live_entities.items():
            if not isinstance(info, dict) or not info.get("present", True):
                continue
            state = info.get("state")
            if state is None:
                continue
            attrs = info.get("attributes") if isinstance(info.get("attributes"), dict) else {}
            hass.states.set(str(eid), str(state), dict(attrs))

    config = dict(bundle.get("config") or {})
    storage = GridIQStorage(hass)
    stor_sum = bundle.get("storage_summary") or {}
    if shadow_bypass or stor_sum.get("shadow_mode_bypass"):
        storage.set_shadow_mode_bypass(True)
    if isinstance(stor_sum.get("active_plan_override"), dict):
        storage.data["active_plan_override"] = dict(stor_sum["active_plan_override"])
    if stor_sum.get("home_tau") is not None:
        storage.data["home_tau"] = float(stor_sum["home_tau"])
    if stor_sum.get("home_htc") is not None:
        storage.data["home_htc"] = float(stor_sum["home_htc"])

    entry_id = str((bundle.get("integration") or {}).get("entry_id") or "replay_hub")
    entry = ConfigEntry(entry_id=entry_id, data=config, options={})
    coordinator = GridIQCoordinator(hass, entry, storage)

    controls = bundle.get("controls") or {}
    if isinstance(controls, dict):
        coordinator.controls.update(controls)

    snap = bundle.get("coordinator_snapshot") or {}
    if isinstance(snap, dict):
        for k in (
            "active_import_rate_gbp",
            "active_export_rate_gbp",
            "overnight_target_soc",
            "target_export_kw",
            "grid_switch_debug",
            "offgrid",
            "secondary_battery",
        ):
            if snap.get(k) is not None:
                coordinator.data[k] = snap[k]
        if coordinator.data.get("active_import_rate_gbp") is None and snap.get("active_import_rate") is not None:
            coordinator.data["active_import_rate_gbp"] = snap["active_import_rate"]
        if coordinator.data.get("active_export_rate_gbp") is None and snap.get("active_export_rate") is not None:
            coordinator.data["active_export_rate_gbp"] = snap["active_export_rate"]

    return hass, coordinator


async def async_replay_dispatch(
    path_or_dict: str | Path | dict[str, Any],
    *,
    shadow_bypass: bool = True,
) -> ReplayReport:
    """Hydrate a diagnostics bundle and execute a single isolated dispatcher replay pass."""
    bundle = load_bundle(path_or_dict)
    unwrapped = bool(bundle.pop("_unwrapped_ha_envelope", False))
    hass, coordinator = hydrate_coordinator_from_bundle(bundle, shadow_bypass=shadow_bypass)

    await coordinator.async_run_dispatcher()

    snap = bundle.get("coordinator_snapshot") or {}
    caps = bundle.get("capabilities") or {}
    disp_attrs = coordinator.data.get("dispatcher_attrs") or {}
    health = run_health_checks(coordinator)

    calls = [
        {"domain": c[0], "service": c[1], "data": dict(c[2])}
        for c in getattr(hass.services, "calls", [])
    ]

    return ReplayReport(
        bundle_version=str((bundle.get("integration") or {}).get("version") or "unknown"),
        recorded_debug_status=str(snap.get("debug_status") or ""),
        recorded_decision_summary=str(snap.get("decision_summary") or ""),
        replayed_debug_status=str(disp_attrs.get("debug_status") or coordinator.data.get("debug_status") or ""),
        replayed_decision_summary=str(disp_attrs.get("decision_summary") or ""),
        replayed_reason_code=str(disp_attrs.get("decision_reason_code") or ""),
        service_calls=calls,
        health_checks=health,
        unwrapped_ha_envelope=unwrapped,
        inverter_backend=str(caps.get("inverter_backend") or "unknown"),
        pv_coupling=str(caps.get("pv_coupling") or "ac_coupled"),
        offgrid_mode=bool(caps.get("offgrid_mode", getattr(coordinator, "is_offgrid_mode", False))),
        secondary_battery_enabled=bool(caps.get("secondary_battery_enabled", False)),
        secondary_battery_backend=str(caps.get("secondary_battery_backend") or ""),
    )


def format_replay_markdown(
    report: ReplayReport,
    *,
    source_ref: str = "",
    branch: str = "",
) -> str:
    """Format a ReplayReport as a clean Markdown triage comment for GitHub Discussions/Issues."""
    hc = report.health_checks or {}
    overall = str(hc.get("overall") or "unknown").upper()
    overall_ico = "✅" if overall == "HEALTHY" else ("❌" if overall == "ERROR" else "⚠️")
    branch_txt = f" · replayed against `{branch}`" if branch else ""
    env_txt = " *(auto-unwrapped native HA diagnostics)*" if report.unwrapped_ha_envelope else ""

    lines: list[str] = [
        "### 🤖 GridIQ Automated Triage & Replay Report",
        "",
        f"- **Bundle Version:** `v{report.bundle_version}`{branch_txt}{env_txt}",
        f"- **Inverter Backend:** `{report.inverter_backend}` · **PV Coupling:** `{report.pv_coupling}`"
        + (" · **Supply:** `Off-Grid (Solar + Generator)`" if report.offgrid_mode else "")
        + (f" · **Secondary Battery (1+1):** `{report.secondary_battery_backend or 'enabled'}`" if report.secondary_battery_enabled else ""),
        f"- **Tier 2 Health Check:** {overall_ico} **`{overall}`** "
        f"({hc.get('passed', 0)} ok · {hc.get('warnings', 0)} warn · {hc.get('errors', 0)} err)",
        "",
        "#### Tier 2 Health Checks",
        "| Status | Check | Finding | Suggested Fix |",
        "|---|---|---|---|",
    ]
    for chk in hc.get("checks") or []:
        st = str(chk.get("status") or "info").lower()
        ico = "✅" if st == "ok" else ("❌" if st == "error" else ("⚠️" if st == "warn" else "ℹ️"))
        title = str(chk.get("title") or chk.get("id") or "").replace("|", "\\|")
        detail = str(chk.get("detail") or "").replace("|", "\\|")
        hint = str(chk.get("action_hint") or "—").replace("|", "\\|")
        lines.append(f"| {ico} `{st}` | **{title}** | {detail} | {hint} |")

    rec_txt = f"{report.recorded_debug_status or '—'} — {report.recorded_decision_summary or '—'}"
    rep_txt = f"{report.replayed_debug_status or '—'} — {report.replayed_decision_summary or '—'}"
    if report.replayed_reason_code:
        rep_txt += f" (`{report.replayed_reason_code}`)"

    lines.extend(
        [
            "",
            "#### Deterministic Offline Replay (`FakeHass`)",
            f"- **Recorded:** {rec_txt}",
            f"- **Replayed:** {rep_txt}",
            f"- **Simulated Service Calls ({len(report.service_calls)}):**",
        ]
    )
    if report.service_calls:
        lines.append("```text")
        for idx, call in enumerate(report.service_calls[:20], 1):
            lines.append(f"{idx}. {call['domain']}.{call['service']} -> {call['data']}")
        lines.append("```")
    else:
        lines.append("_No hardware service calls issued during this cycle._")

    if source_ref:
        lines.extend(
            [
                "",
                "#### Maintainer Quick Replay (Codespaces / Local)",
                "```bash",
                f"python -m tests.replay_bundle --github {source_ref}",
                "```",
                "_Maintainers can comment `/replay` (or `/replay dev`) on this thread after pushing a fix to re-verify automatically._",
            ]
        )
    return "\n".join(lines)


def _format_plain_text(report: ReplayReport, source_label: str) -> str:
    env_note = " [auto-unwrapped HA diagnostics envelope]" if report.unwrapped_ha_envelope else ""
    lines = [
        f"GridIQ Deterministic Replay (bundle v{report.bundle_version} · {source_label}){env_note}",
        f"  Recorded : {report.recorded_debug_status} — {report.recorded_decision_summary}",
        f"  Replayed : {report.replayed_debug_status} — {report.replayed_decision_summary} [{report.replayed_reason_code}]",
        f"  Health   : {report.health_checks.get('overall')} "
        f"({report.health_checks.get('passed')} ok, {report.health_checks.get('warnings')} warn, {report.health_checks.get('errors')} err)",
        f"  Writes   : {len(report.service_calls)} HA service call(s)",
    ]
    for idx, call in enumerate(report.service_calls, 1):
        lines.append(f"    {idx}. {call['domain']}.{call['service']} -> {call['data']}")
    return "\n".join(lines)


def _extract_bundle_from_event_file(
    event_path: str,
    *,
    token: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Read a GitHub Actions event JSON file and extract a GridIQ bundle + thread URL."""
    ev = json.loads(Path(event_path).read_text(encoding="utf-8"))
    candidates: list[str] = []
    source_url = ""

    disc = ev.get("discussion")
    if isinstance(disc, dict):
        source_url = str(disc.get("html_url") or "")
        if disc.get("body"):
            candidates.append(str(disc["body"]))
    issue = ev.get("issue")
    if isinstance(issue, dict):
        source_url = source_url or str(issue.get("html_url") or "")
        if issue.get("body"):
            candidates.append(str(issue["body"]))
    comment = ev.get("comment")
    if isinstance(comment, dict) and comment.get("body"):
        candidates.insert(0, str(comment["body"]))

    for body in candidates:
        bundle = extract_bundle_from_markdown(body, token=token)
        if bundle is not None:
            return bundle, source_url
    return None, source_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tests.replay_bundle",
        description="Deterministic offline replay & triage tool for GridIQ Diagnostics Bundles.",
    )
    parser.add_argument("bundle_path", nargs="?", help="Path to a downloaded gridiq-diagnostics-*.json file")
    parser.add_argument("--sample", action="store_true", help="Run smoke test with a built-in sample bundle")
    parser.add_argument("--sample-offgrid", action="store_true", help="Run smoke test with a built-in Off-Grid Solar + Generator sample bundle")
    parser.add_argument("--sample-dual-battery", action="store_true", help="Run smoke test with a built-in 1+1 Dual-Battery sample bundle")
    parser.add_argument("--github", metavar="URL_OR_NUM", help="Fetch & replay directly from a GitHub Discussion or Issue URL/number")
    parser.add_argument("--event-file", metavar="PATH", help="Extract & replay from a GitHub Actions GITHUB_EVENT_PATH JSON file")
    parser.add_argument("--repo", default=DEFAULT_GITHUB_REPO, help=f"GitHub owner/repo (default: {DEFAULT_GITHUB_REPO})")
    parser.add_argument("--markdown", action="store_true", help="Emit formatted Markdown triage report")
    parser.add_argument("--branch", default="", help="Branch label to display in Markdown header")
    parser.add_argument("--output", metavar="FILE", help="Write formatted output to FILE instead of stdout")

    args = parser.parse_args(argv)
    token = _resolve_github_token()

    bundle_source: dict[str, Any] | str
    source_label: str
    source_ref = ""

    if args.sample:
        bundle_source = build_sample_bundle()
        source_label = "built-in --sample bundle"
    elif args.sample_offgrid:
        bundle_source = build_sample_offgrid_bundle()
        source_label = "built-in --sample-offgrid bundle"
    elif args.sample_dual_battery:
        bundle_source = build_sample_dual_battery_bundle()
        source_label = "built-in --sample-dual-battery bundle"
    elif args.event_file:
        extracted, source_ref = _extract_bundle_from_event_file(args.event_file, token=token)
        if extracted is None:
            return EXIT_NO_BUNDLE
        bundle_source = extracted
        source_label = source_ref or args.event_file
    elif args.github:
        thread = fetch_github_thread(args.github, repo=args.repo, token=token)
        source_ref = str(thread.get("url") or args.github)
        extracted = None
        for body in thread.get("bodies") or []:
            extracted = extract_bundle_from_markdown(body, token=token)
            if extracted is not None:
                break
        if extracted is None:
            print(f"No GridIQ diagnostics bundle found in {source_ref}", file=sys.stderr)
            return EXIT_NO_BUNDLE
        bundle_source = extracted
        source_label = source_ref
    elif args.bundle_path:
        bundle_source = args.bundle_path
        source_label = args.bundle_path
    else:
        parser.print_help()
        return 2

    report = asyncio.run(async_replay_dispatch(bundle_source))
    out_text = (
        format_replay_markdown(report, source_ref=source_ref, branch=args.branch)
        if args.markdown
        else _format_plain_text(report, source_label)
    )

    if args.output:
        Path(args.output).write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
