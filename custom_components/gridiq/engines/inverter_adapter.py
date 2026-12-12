"""Hardware adapter bridge & supplier-agnostic discovery helpers for GridIQ engines."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from ..adapters.base import (
    BaseChargerAdapter,
    BaseInverterAdapter,
    ChargerIntent,
    ChargerIntentType,
    ChargerTelemetry,
    DispatchOutcome,
    InverterIntent,
    InverterIntentType,
    InverterTelemetry,
    has_any_platform,
)
from ..adapters.discovery import (
    collect_platform_candidates,
    has_token,
    match_best_entity,
)
from ..adapters.inverters.base_ha_entity import BaseHAEntityInverterAdapter
from ..adapters.registry import (
    discover_all_vehicles,
    get_charger_adapter,
    get_inverter_adapter,
    get_vehicle_adapter,
    resolve_charger_adapter,
    resolve_inverter_adapter,
)
from ..adapters.vehicles.base_vehicle import (
    CONF_VEHICLE_ADAPTER,
    CONF_VEHICLE_CONTROL,
    CONF_VEHICLE_MAX_AMPS,
    CONF_VEHICLE_NAME,
    CONF_VEHICLE_PLUGGED_ENTITY,
    CONF_VEHICLE_REFRESH_ENTITY,
    CONF_VEHICLE_SOC_ENTITY,
    CONF_VEHICLE_TRACKER_ENTITY,
    CONF_VEHICLE_WAKE_ENTITY,
)
from ..const import (
    CONF_AGILE_EXPORT_RATES,
    CONF_AGILE_IMPORT_RATES,
    CONF_CHARGE_POWER_LIMIT_ENTITY,
    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
    CONF_EV1_ADAPTER,
    CONF_EV1_CONTROL,
    CONF_EV1_MAX_AMPS,
    CONF_EV1_NAME,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_REFRESH_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV1_WAKE_ENTITY,
    CONF_EV2_ADAPTER,
    CONF_EV2_CONTROL,
    CONF_EV2_MAX_AMPS,
    CONF_EV2_NAME,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_REFRESH_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV2_WAKE_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_CURRENT_LIMIT_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_MODE_ENTITY,
    CONF_FORCE_CHARGE_SWITCH_ENTITY,
    CONF_FORCE_DISCHARGE_SWITCH_ENTITY,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_SWITCH_POSITION,
    CONF_GX_GRID_SETPOINT_ENTITY,
    CONF_GX_MIN_SOC_ENTITY,
    CONF_GX_VEBUS_MODE_ENTITY,
    CONF_INTELLIGENT_DISPATCHING,
    CONF_INTELLIGENT_SMART_CHARGE_SWITCH,
    CONF_MIN_SOC_ENTITY,
    EV_BACKEND_VICTRON_GX,
    INVERTER_BACKEND_VICTRON_GX,
)

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

_VICTRON_PLATFORMS: tuple[str, ...] = ("victron_gx", "victron_mqtt")
_OCTOPUS_PLATFORMS: tuple[str, ...] = ("octopus_energy",)
_EV_EXCLUDE: tuple[str, ...] = (
    "ev",
    "evcs",
    "evcharger",
    "ev_charger",
    "charge_station",
    "charging_station",
)


def _record_expected_write(
    coordinator: GridIQCoordinator,
    conf_key: str,
    expected: Any,
    *,
    adapter: str | None = None,
) -> None:
    """Inform the conflict monitor of an outgoing GridIQ adapter write."""
    monitor = getattr(coordinator, "conflict_monitor", None)
    if monitor is None:
        return
    eid = coordinator.config.get(conf_key)
    if not eid:
        return
    monitor.record_expected_write(
        entity_id=str(eid),
        expected=expected,
        adapter=adapter,
    )


# ---------------------------------------------------------------------------
# Integration Presence Checks
# ---------------------------------------------------------------------------


def has_victron_gx_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active victron_gx (or victron_mqtt) entry."""
    return get_inverter_adapter(INVERTER_BACKEND_VICTRON_GX).is_available(hass)


def has_octopus_energy_integration(hass: HomeAssistant) -> bool:
    """Return True if Home Assistant has an active octopus_energy integration."""
    return has_any_platform(hass, _OCTOPUS_PLATFORMS)


def has_victron_evcs(hass: HomeAssistant) -> bool:
    """Return True if a Victron EV Charging Station is present in Victron GX entities."""
    return get_charger_adapter(EV_BACKEND_VICTRON_GX).is_available(hass)


# ---------------------------------------------------------------------------
# Adapter-Scoped & Tariff Entity Discovery
# ---------------------------------------------------------------------------


def discover_inverter_entities(
    hass: HomeAssistant, adapter_id: str | None
) -> dict[str, Any]:
    """Run scoped discovery for the selected Inverter / Battery System adapter."""
    adapter = get_inverter_adapter(adapter_id)
    discovered = dict(adapter.discover(hass))

    if adapter.adapter_id == INVERTER_BACKEND_VICTRON_GX:
        candidates = collect_platform_candidates(hass, _VICTRON_PLATFORMS)
        if candidates:
            grid_imp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_import", "energy_from_grid", "grid_forward", "from_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "export", "to_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_imp_eid:
                discovered[CONF_GRID_IMPORT_DAILY] = grid_imp_eid

            grid_exp_eid = match_best_entity(
                candidates,
                domain="sensor",
                include_any=("grid_export", "energy_to_grid", "grid_reverse", "to_grid"),
                prefer=("today", "daily", "grid", "system"),
                exclude=("power", "setpoint", "import", "from_grid", *_EV_EXCLUDE),
                device_classes=("energy",),
                require_energy=True,
            )
            if grid_exp_eid:
                discovered[CONF_GRID_EXPORT_DAILY] = grid_exp_eid

    return discovered


def discover_victron_gx_entities(hass: HomeAssistant) -> dict[str, str]:
    """Backwards-compatible wrapper for Victron GX scoped discovery."""
    return {
        k: str(v)
        for k, v in discover_inverter_entities(hass, INVERTER_BACKEND_VICTRON_GX).items()
        if v is not None
    }


def discover_charger_entities(
    hass: HomeAssistant, adapter_id: str | None
) -> dict[str, Any]:
    """Run scoped discovery for the selected EV Charger adapter."""
    return dict(get_charger_adapter(adapter_id).discover(hass))


def discover_victron_evcs_entities(hass: HomeAssistant) -> dict[str, Any]:
    """Backwards-compatible wrapper for Victron EVCS scoped discovery."""
    return discover_charger_entities(hass, EV_BACKEND_VICTRON_GX)


def discover_vehicle_entities_for_adapter(
    hass: HomeAssistant, adapter_id: str | None
) -> list[dict[str, Any]]:
    """Run scoped discovery for a specific EV Vehicle Make adapter."""
    return list(get_vehicle_adapter(adapter_id).discover(hass))


def discover_iog_smart_charge_switch(hass: HomeAssistant) -> str | None:
    """Return supplier smart-charge pause switch if exposed (e.g. Octopus Energy)."""
    candidates = collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    if not candidates:
        return None
    return match_best_entity(
        candidates,
        domain="switch",
        include_any=("intelligent_smart_charge", "smart_charge"),
        prefer=("intelligent", "octopus"),
        exclude=("bump",),
    )


def discover_octopus_energy_entities(hass: HomeAssistant) -> dict[str, str]:
    """Scan Home Assistant for optional dynamic rate, smart-slot & Power Up calendar entities."""
    candidates = collect_platform_candidates(hass, _OCTOPUS_PLATFORMS)
    discovered: dict[str, str] = {}

    if candidates:
        import_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and not any(
                has_token(c["blob"], bad)
                for bad in ("export", "gas", "standing", "previous", "next")
            )
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if import_rate_candidates:
            def _rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "electricity"):
                    score += 5
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            import_rate_candidates.sort(key=_rate_score, reverse=True)
            discovered[CONF_AGILE_IMPORT_RATES] = import_rate_candidates[0]["entity_id"]

        export_rate_candidates = [
            c
            for c in candidates
            if c["domain"] in ("sensor", "event")
            and has_token(c["blob"], "export")
            and not any(
                has_token(c["blob"], bad)
                for bad in ("gas", "standing", "previous", "next")
            )
            and (
                "rates" in c["attributes"]
                or "all_rates" in c["attributes"]
                or any(
                    has_token(c["blob"], tok)
                    for tok in ("current_rate", "current_day_rates", "agile")
                )
            )
        ]
        if export_rate_candidates:
            def _exp_rate_score(item: dict[str, Any]) -> int:
                score = 10
                if "rates" in item["attributes"] or "all_rates" in item["attributes"]:
                    score += 20
                if item["domain"] == "sensor":
                    score += 6
                if has_token(item["blob"], "current_rate"):
                    score += 8
                if has_token(item["blob"], "agile"):
                    score += 5
                if item["has_live_state"]:
                    score += 3
                return score

            export_rate_candidates.sort(key=_exp_rate_score, reverse=True)
            discovered[CONF_AGILE_EXPORT_RATES] = export_rate_candidates[0]["entity_id"]

        iog_dispatch = match_best_entity(
            candidates,
            domain="binary_sensor",
            include_any=("intelligent_dispatching", "dispatching"),
            prefer=("intelligent", "octopus"),
            exclude=("off_peak",),
        )
        if iog_dispatch:
            discovered[CONF_INTELLIGENT_DISPATCHING] = iog_dispatch

    cal_candidates: list[tuple[int, str]] = []
    for st in hass.states.async_all("calendar"):
        blob = f"{st.entity_id} {st.name or ''}".lower()
        if any(
            bad in blob
            for bad in ("power_down", "power down", "saving_session", "saving session")
        ):
            continue

        score = 0
        if "octoplus_power_up" in blob or "power_up" in blob or "power up" in blob:
            score += 40
        if any(
            tok in blob
            for tok in (
                "free_electricity",
                "free electricity",
                "free_energy",
                "free energy",
                "happy_hour",
                "happy hour",
            )
        ):
            score += 25

        if score == 0:
            continue

        if "octopus_energy" in st.entity_id.lower():
            score += 10
        if st.state not in ("unknown", "unavailable"):
            score += 5
        cal_candidates.append((score, st.entity_id))

    if cal_candidates:
        cal_candidates.sort(key=lambda item: item[0], reverse=True)
        discovered[CONF_FREE_ENERGY_CALENDAR] = cal_candidates[0][1]

    return discovered


def discover_ev_vehicles(hass: HomeAssistant) -> dict[str, Any]:
    """Discover registered EV vehicles across all vehicle adapters into ev1/ev2 config slots."""
    profiles = discover_all_vehicles(hass)
    discovered: dict[str, Any] = {}

    smart_sw = discover_iog_smart_charge_switch(hass)
    if smart_sw:
        discovered[CONF_INTELLIGENT_SMART_CHARGE_SWITCH] = smart_sw

    slots = (
        (
            CONF_EV1_ADAPTER,
            CONF_EV1_NAME,
            CONF_EV1_CONTROL,
            CONF_EV1_PLUGGED_ENTITY,
            CONF_EV1_SOC_ENTITY,
            CONF_EV1_TRACKER_ENTITY,
            CONF_EV1_WAKE_ENTITY,
            CONF_EV1_REFRESH_ENTITY,
            CONF_EV1_MAX_AMPS,
        ),
        (
            CONF_EV2_ADAPTER,
            CONF_EV2_NAME,
            CONF_EV2_CONTROL,
            CONF_EV2_PLUGGED_ENTITY,
            CONF_EV2_SOC_ENTITY,
            CONF_EV2_TRACKER_ENTITY,
            CONF_EV2_WAKE_ENTITY,
            CONF_EV2_REFRESH_ENTITY,
            CONF_EV2_MAX_AMPS,
        ),
    )

    for idx, prof in enumerate(profiles[:2]):
        (
            k_adapter,
            k_name,
            k_ctrl,
            k_plug,
            k_soc,
            k_trk,
            k_wake,
            k_ref,
            k_amps,
        ) = slots[idx]
        if prof.get(CONF_VEHICLE_ADAPTER):
            discovered[k_adapter] = prof[CONF_VEHICLE_ADAPTER]
        if prof.get(CONF_VEHICLE_NAME):
            discovered[k_name] = prof[CONF_VEHICLE_NAME]
        if prof.get(CONF_VEHICLE_CONTROL):
            discovered[k_ctrl] = prof[CONF_VEHICLE_CONTROL]
        if prof.get(CONF_VEHICLE_MAX_AMPS):
            discovered[k_amps] = prof[CONF_VEHICLE_MAX_AMPS]
        if prof.get(CONF_VEHICLE_PLUGGED_ENTITY):
            discovered[k_plug] = prof[CONF_VEHICLE_PLUGGED_ENTITY]
        if prof.get(CONF_VEHICLE_SOC_ENTITY):
            discovered[k_soc] = prof[CONF_VEHICLE_SOC_ENTITY]
        if prof.get(CONF_VEHICLE_TRACKER_ENTITY):
            discovered[k_trk] = prof[CONF_VEHICLE_TRACKER_ENTITY]
        if prof.get(CONF_VEHICLE_WAKE_ENTITY):
            discovered[k_wake] = prof[CONF_VEHICLE_WAKE_ENTITY]
        if prof.get(CONF_VEHICLE_REFRESH_ENTITY):
            discovered[k_ref] = prof[CONF_VEHICLE_REFRESH_ENTITY]

    return discovered


# ---------------------------------------------------------------------------
# Active Adapter Resolution, Telemetry & Intent Dispatch
# ---------------------------------------------------------------------------


def get_active_inverter_adapter(coordinator: GridIQCoordinator) -> BaseInverterAdapter:
    """Return the active inverter adapter instance for this coordinator."""
    return resolve_inverter_adapter(coordinator.config)


def get_active_charger_adapter(coordinator: GridIQCoordinator) -> BaseChargerAdapter:
    """Return the active EV charger adapter instance for this coordinator."""
    return resolve_charger_adapter(coordinator.config)


def get_inverter_backend(coordinator: GridIQCoordinator) -> str:
    """Return active inverter adapter_id ('victron_gx', 'victron_modbus', or 'generic_manual')."""
    return get_active_inverter_adapter(coordinator).adapter_id


def read_inverter_telemetry(coordinator: GridIQCoordinator) -> InverterTelemetry:
    """Read normalized live electrical telemetry from the active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


def read_charger_telemetry(coordinator: GridIQCoordinator) -> ChargerTelemetry:
    """Read normalized live EV charger telemetry from the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    return adapter.read_telemetry(coordinator.hass, coordinator.config)


async def async_execute_inverter_intent(
    coordinator: GridIQCoordinator, intent: InverterIntent
) -> DispatchOutcome:
    """Execute an abstract InverterIntent via the active inverter adapter and record expectation."""
    adapter = get_active_inverter_adapter(coordinator)
    outcome = await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )

    if outcome.applied and outcome.reason_code != "advisory_only":
        min_soc_val = next(
            (
                v
                for v in (
                    getattr(intent, "min_soc_pct", None),
                    getattr(intent, "min_soc", None),
                    getattr(intent, "reserve_soc_pct", None),
                    getattr(intent, "target_soc_pct", None),
                )
                if v is not None
            ),
            None,
        )
        if min_soc_val is not None:
            _record_expected_write(
                coordinator, CONF_GX_MIN_SOC_ENTITY, float(min_soc_val), adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_MIN_SOC_ENTITY, float(min_soc_val), adapter="inverter"
            )

        intent_key = str(
            getattr(intent.intent, "value", getattr(intent.intent, "name", intent.intent))
        ).strip().lower()
        target_kw = getattr(intent, "target_power_kw", None)

        if intent_key in ("island_off_grid", "off_grid", "inverter_only", "island"):
            _record_expected_write(
                coordinator, CONF_GX_VEBUS_MODE_ENTITY, "inverter_only", adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_GRID_SWITCH_POSITION, "inverter_only", adapter="inverter"
            )
        elif intent_key in ("connect_on_grid", "on_grid", "grid_connect"):
            _record_expected_write(
                coordinator, CONF_GX_VEBUS_MODE_ENTITY, "on", adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_GRID_SWITCH_POSITION, "on", adapter="inverter"
            )
        elif intent_key in ("force_export", "export", "force_discharge", "discharge"):
            exp_w = -int(round(float(target_kw or 0.0) * 1000.0))
            _record_expected_write(
                coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(exp_w), adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, True, adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
            )
            if target_kw is not None:
                _record_expected_write(
                    coordinator,
                    CONF_DISCHARGE_POWER_LIMIT_ENTITY,
                    float(target_kw) * 1000.0,
                    adapter="inverter",
                )
        elif intent_key in ("force_charge", "charge"):
            chg_w = int(round(float(target_kw or 0.0) * 1000.0))
            _record_expected_write(
                coordinator, CONF_GX_GRID_SETPOINT_ENTITY, float(chg_w), adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, True, adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
            )
            if target_kw is not None:
                _record_expected_write(
                    coordinator,
                    CONF_CHARGE_POWER_LIMIT_ENTITY,
                    float(target_kw) * 1000.0,
                    adapter="inverter",
                )
        elif intent_key in ("self_use", "hold", "idle", "normal"):
            _record_expected_write(
                coordinator, CONF_FORCE_CHARGE_SWITCH_ENTITY, False, adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_FORCE_DISCHARGE_SWITCH_ENTITY, False, adapter="inverter"
            )

    return outcome


async def async_execute_charger_intent(
    coordinator: GridIQCoordinator, intent: ChargerIntent
) -> DispatchOutcome:
    """Execute an abstract ChargerIntent via the active EV charger adapter and record expectation."""
    adapter = get_active_charger_adapter(coordinator)
    outcome = await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )

    if outcome.applied and outcome.reason_code != "advisory_only":
        intent_key = str(
            getattr(intent.intent, "value", getattr(intent.intent, "name", intent.intent))
        ).strip().lower()
        target_amps = next(
            (
                v
                for v in (
                    getattr(intent, "amps", None),
                    getattr(intent, "target_amps", None),
                    getattr(intent, "current_amps", None),
                )
                if v is not None
            ),
            None,
        )
        target_mode = getattr(intent, "mode", None) or getattr(intent, "charger_mode", None)
        display_enabled = getattr(intent, "display_enabled", None)

        if intent_key in ("start_charge", "start", "charge"):
            _record_expected_write(
                coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, True, adapter="ev"
            )
            if target_amps is not None:
                _record_expected_write(
                    coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
                )
        elif intent_key in ("stop_charge", "stop", "pause"):
            _record_expected_write(
                coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, False, adapter="ev"
            )
        elif intent_key in ("set_current", "set_amps", "set_current_limit") and target_amps is not None:
            _record_expected_write(
                coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(target_amps), adapter="ev"
            )
        elif intent_key in ("set_mode", "mode") and target_mode:
            _record_expected_write(
                coordinator, CONF_EV_MODE_ENTITY, str(target_mode), adapter="ev"
            )
        elif intent_key in ("set_display_lock", "display_lock") and display_enabled is not None:
            _record_expected_write(
                coordinator,
                CONF_EV_DISPLAY_CONTROL_SENSOR,
                bool(display_enabled),
                adapter="ev",
            )

    return outcome


async def async_execute_charger_intent(
    coordinator: GridIQCoordinator, intent: ChargerIntent
) -> DispatchOutcome:
    """Execute an abstract ChargerIntent via the active EV charger adapter and record expectation."""
    adapter = get_active_charger_adapter(coordinator)
    outcome = await adapter.async_execute_intent(
        coordinator.hass, coordinator.config, intent
    )

    if outcome.applied and outcome.reason_code != "advisory_only":
        if intent.intent == ChargerIntentType.START_CHARGE:
            _record_expected_write(
                coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, True, adapter="ev"
            )
            if getattr(intent, "amps", None) is not None:
                _record_expected_write(
                    coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(intent.amps), adapter="ev"
                )
        elif intent.intent == ChargerIntentType.STOP_CHARGE:
            _record_expected_write(
                coordinator, CONF_EV_CHARGE_SWITCH_ENTITY, False, adapter="ev"
            )
        elif intent.intent == ChargerIntentType.SET_CURRENT and getattr(intent, "amps", None) is not None:
            _record_expected_write(
                coordinator, CONF_EV_CURRENT_LIMIT_ENTITY, float(intent.amps), adapter="ev"
            )
        elif intent.intent == ChargerIntentType.SET_MODE and getattr(intent, "mode", None):
            _record_expected_write(
                coordinator, CONF_EV_MODE_ENTITY, str(intent.mode), adapter="ev"
            )
        elif intent.intent == ChargerIntentType.SET_DISPLAY_LOCK and intent.display_enabled is not None:
            _record_expected_write(
                coordinator,
                CONF_EV_DISPLAY_CONTROL_SENSOR,
                bool(intent.display_enabled),
                adapter="ev",
            )

    return outcome


# ---------------------------------------------------------------------------
# Backwards-Compatible Low-Level Hardware Wrappers
# ---------------------------------------------------------------------------


def read_vebus_mode(coordinator: GridIQCoordinator) -> int | None:
    """Read live VE.Bus inverter switch position (1..4) when supported by active adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_mode"):
        return adapter.read_vebus_mode(coordinator.hass, coordinator.config)
    raw_pos = coordinator.get_str(CONF_GRID_SWITCH_POSITION, "")
    try:
        return int(float(raw_pos)) if raw_pos else None
    except ValueError:
        return None


def read_vebus_raw_state(coordinator: GridIQCoordinator) -> str:
    """Return raw diagnostic string for the inverter operating / VE.Bus mode."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "read_vebus_raw_state"):
        return str(adapter.read_vebus_raw_state(coordinator.hass, coordinator.config))
    return read_inverter_telemetry(coordinator).raw_mode


def read_evcs_display_control(coordinator: GridIQCoordinator) -> bool | None:
    """Read EV charger Display Lock state when supported by the active charger adapter."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return None
    if hasattr(adapter, "read_display_control"):
        return adapter.read_display_control(coordinator.hass, coordinator.config)
    return adapter.read_telemetry(coordinator.hass, coordinator.config).display_lock_enabled


async def write_evcs_display_control(
    coordinator: GridIQCoordinator, enabled: bool
) -> bool:
    """Write EV charger Display Lock state via ChargerIntent."""
    adapter = get_active_charger_adapter(coordinator)
    if not adapter.capabilities.supports_display_lock:
        return False
    outcome = await async_execute_charger_intent(
        coordinator,
        ChargerIntent(
            intent=ChargerIntentType.SET_DISPLAY_LOCK,
            display_enabled=bool(enabled),
        ),
    )
    return outcome.applied


async def write_ess_grid_setpoint(
    coordinator: GridIQCoordinator, target_export_kw: float
) -> bool:
    """Write ESS Grid Setpoint (+export_kw -> negative grid W) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_grid_setpoint"):
        signed_grid_w = float(-int(round(target_export_kw * 1000.0)))
        ok = await adapter.async_write_grid_setpoint(
            coordinator.hass, coordinator.config, signed_grid_w
        )
        if ok:
            _record_expected_write(
                coordinator, CONF_GX_GRID_SETPOINT_ENTITY, signed_grid_w, adapter="inverter"
            )
        return ok

    if target_export_kw > 0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_EXPORT,
            target_power_kw=float(target_export_kw),
        )
    elif target_export_kw < -0.05:
        intent = InverterIntent(
            intent=InverterIntentType.FORCE_CHARGE,
            target_power_kw=abs(float(target_export_kw)),
        )
    else:
        intent = InverterIntent(intent=InverterIntentType.SELF_USE)

    outcome = await async_execute_inverter_intent(coordinator, intent)
    return True if outcome.reason_code == "advisory_only" else outcome.applied


async def write_ess_min_soc(
    coordinator: GridIQCoordinator, snapped_soc_pct: int
) -> bool:
    """Write ESS Minimum SoC (%) via active inverter adapter."""
    adapter = get_active_inverter_adapter(coordinator)
    if hasattr(adapter, "async_write_min_soc"):
        ok = await adapter.async_write_min_soc(
            coordinator.hass, coordinator.config, float(snapped_soc_pct)
        )
        if ok:
            _record_expected_write(
                coordinator, CONF_GX_MIN_SOC_ENTITY, float(snapped_soc_pct), adapter="inverter"
            )
        return ok

    min_soc_eid = coordinator.config.get(CONF_MIN_SOC_ENTITY)
    if not min_soc_eid or not isinstance(adapter, BaseHAEntityInverterAdapter):
        return True
    ok, _ = await adapter._async_set_number(
        coordinator.hass,
        str(min_soc_eid),
        float(snapped_soc_pct),
        tolerance=0.5,
    )
    if ok:
        _record_expected_write(
            coordinator, CONF_MIN_SOC_ENTITY, float(snapped_soc_pct), adapter="inverter"
        )
    return ok


async def write_vebus_mode(
    coordinator: GridIQCoordinator, desired_mode: int
) -> bool:
    """Switch VE.Bus inverter mode (1=Charger, 2=Inverter, 3=On, 4=Off) when supported."""
    adapter = get_active_inverter_adapter(coordinator)
    if not adapter.capabilities.supports_island_mode:
        return True
    if hasattr(adapter, "async_write_vebus_mode"):
        ok = await adapter.async_write_vebus_mode(
            coordinator.hass, coordinator.config, int(desired_mode)
        )
        if ok:
            _record_expected_write(
                coordinator, CONF_GX_VEBUS_MODE_ENTITY, int(desired_mode), adapter="inverter"
            )
            _record_expected_write(
                coordinator, CONF_GRID_SWITCH_POSITION, int(desired_mode), adapter="inverter"
            )
        return ok
    return True
