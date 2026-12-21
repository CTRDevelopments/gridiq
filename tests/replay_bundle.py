"""Unshipped developer tool for deterministic local replay of GridIQ Diagnostics / Debug Bundles.

Lives strictly in tests/ (never packaged or installed into user Home Assistant configs).
Usage:
    python -m tests.replay_bundle path/to/gridiq-diagnostics-v0.8.0-beta.39.json
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from typing import Any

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

from custom_components.gridiq.coordinator import GridIQCoordinator  # noqa: E402
from custom_components.gridiq.diagnostics import run_health_checks  # noqa: E402
from custom_components.gridiq.storage import GridIQStorage  # noqa: E402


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


def load_bundle(path_or_dict: str | Path | dict[str, Any]) -> dict[str, Any]:
    """Load a GridIQ diagnostics JSON bundle from a file path or in-memory dict."""
    if isinstance(path_or_dict, dict):
        data = path_or_dict
    else:
        raw = Path(path_or_dict).read_text(encoding="utf-8")
        data = json.loads(raw)
    if not isinstance(data, dict) or "schema_version" not in data:
        raise ValueError("Invalid GridIQ diagnostics bundle: missing 'schema_version'")
    return data


def hydrate_coordinator_from_bundle(
    bundle: dict[str, Any],
    *,
    shadow_bypass: bool = True,
) -> tuple[FakeHass, GridIQCoordinator]:
    """Create an isolated FakeHass + GridIQCoordinator hydrated from a redacted diagnostics bundle."""
    hass = FakeHass()

    # Seed every recorded entity state back into FakeHass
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

    # Restore persisted controls & scalar snapshot fields
    controls = bundle.get("controls") or {}
    if isinstance(controls, dict):
        coordinator.controls.update(controls)

    snap = bundle.get("coordinator_snapshot") or {}
    if isinstance(snap, dict):
        for k in (
            "active_import_rate",
            "active_export_rate",
            "overnight_target_soc",
            "target_export_kw",
            "grid_switch_debug",
        ):
            if snap.get(k) is not None:
                coordinator.data[k] = snap[k]

    return hass, coordinator


async def async_replay_dispatch(
    path_or_dict: str | Path | dict[str, Any],
    *,
    shadow_bypass: bool = True,
) -> ReplayReport:
    """Hydrate a diagnostics bundle and execute a single isolated dispatcher replay pass."""
    bundle = load_bundle(path_or_dict)
    hass, coordinator = hydrate_coordinator_from_bundle(bundle, shadow_bypass=shadow_bypass)

    await coordinator.async_run_dispatcher()

    snap = bundle.get("coordinator_snapshot") or {}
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
    )


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("Usage: python -m tests.replay_bundle <path-to-gridiq-diagnostics.json>")
        return 2
    report = asyncio.run(async_replay_dispatch(args[0]))
    print(f"GridIQ Deterministic Replay (bundle v{report.bundle_version})")
    print(f"  Recorded : {report.recorded_debug_status} — {report.recorded_decision_summary}")
    print(f"  Replayed : {report.replayed_debug_status} — {report.replayed_decision_summary} [{report.replayed_reason_code}]")
    print(f"  Health   : {report.health_checks.get('overall')} ({report.health_checks.get('passed')} ok, {report.health_checks.get('warnings')} warn, {report.health_checks.get('errors')} err)")
    print(f"  Writes   : {len(report.service_calls)} HA service call(s)")
    for idx, call in enumerate(report.service_calls, 1):
        print(f"    {idx}. {call['domain']}.{call['service']} -> {call['data']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
