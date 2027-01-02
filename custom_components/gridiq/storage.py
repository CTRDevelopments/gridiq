"""Persistent storage manager for GridIQ profiles, damping, calibration, baselines, and logs."""

from __future__ import annotations

import datetime
import time
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_DESIGN_HTC,
    DEFAULT_HOME_TAU,
    DEFAULT_SOLAR_GAIN_GAMMA,
    LOAD_HISTORY_MAX_DAYS,
    STORAGE_KEY,
    STORAGE_VERSION,
)

_ADAPTER_LOG_MAX_AGE_SEC = 90.0 * 86400.0
_GRID_OUTAGE_MAX_AGE_SEC = 90.0 * 86400.0
_GRID_OUTAGE_MAX_ITEMS = 200
_ADAPTER_LOG_MAX_ITEMS = 200
_TUG_OF_WAR_WINDOW_SEC = 900.0
_FLEX_BASELINE_MAX_DAYS = 35
OCTOPUS_BASELINE_WEEKDAYS = 10
OCTOPUS_BASELINE_WEEKEND_DAYS = 4


def _default_inverter_baseline() -> dict[str, Any]:
    """Return empty persisted inverter hardware baseline snapshot."""
    return {
        "original_min_soc_pct": None,
        "original_charge_limit": None,
        "original_discharge_limit": None,
        "original_work_mode": None,
        "original_export_limit": None,
        "pv_curtailment_active": False,
        "modified_fields": [],
        "last_written": {},
        "extra_originals": {},
        "extra_last_written": {},
        "user_min_soc_explicit": False,
        "active_control": False,
        "restore_pending": False,
        "captured_at": None,
    }


def _default_heatpump_baseline() -> dict[str, Any]:
    """Return empty persisted heat pump MPC hardware baseline snapshot."""
    return {
        "original_hvac_mode": None,
        "original_target_temp": None,
        "original_flow_setpoint": None,
        "original_heating_curve": None,
        "modified_fields": [],
        "last_written": {},
        "mpc_has_written": False,
        "handback_pending": False,
        "captured_at": None,
    }


def _default_dispatch_state() -> dict[str, Any]:
    """Return default persisted dispatcher operating mode and parked state."""
    return {
        "persisted": False,
        "dispatcher_enable": True,
        "ess_mode": "Auto",
        "kill_switch_parked": False,
        "manual_override_note": "",
    }


def _default_calibration_test() -> dict[str, Any]:
    """Return default persisted thermal calibration test state."""
    return {
        "active": False,
        "restore_pending": False,
        "test_type": None,
        "started_at": None,
        "ends_at": None,
        "start_indoor_temp": None,
        "start_outdoor_temp": None,
        "original_hvac_mode": None,
        "original_target_temp": None,
        "original_flow_setpoint": None,
        "original_heating_curve": None,
        "modified_fields": [],
        "last_written": {},
    }


def _default_data() -> dict[str, Any]:
    """Return initial default structure for GridIQ persistent storage."""
    return {
        # 24-hour rolling average household base load (kWh per hour 00..23)
        "hourly_load_profile": [1.0] * 24,
        # Date-keyed daily cumulative/hourly load records {"YYYY-MM-DD": [24 floats]}
        "daily_usage_history": {},
        # Date-keyed hourly outdoor temperature records {"YYYY-MM-DD": [24 float|None]}
        "daily_usage_temps": {},
        # Date-keyed day-type tags {"YYYY-MM-DD": "weekday" | "weekend"}
        "daily_usage_day_types": {},
        "excluded_usage_days": {},
        "override_usage_hours": {},
        # Today's incremental hourly household usage [24 floats]
        "today_hourly_usage": [0.0] * 24,
        # 24-hour solar forecast damping multipliers (0.0 .. 1.0)
        "solar_damping_factors": [1.0] * 24,
        # Sun Azimuth x Elevation sky obstruction grid {"el:az": {"sum_actual", "sum_forecast", "samples", "trans"}}
        "solar_sky_grid": {},
        # Latest Daily Strategy Auto-Optimizer KPI scorecard & recommendation
        "last_strategy_recommendation": {},
        # 30-day cached Open-Meteo 12m weather + regional Kraken Agile history
        "annual_sim_cache": {},
        # Latest 12-month simulation, 4-season playbook, tariff tournament & up to 5 pinned runs
        "last_annual_simulation": {},
        "last_seasonal_playbook": {},
        "last_annual_tournament": {},
        "annual_saved_runs": [],
        # Auto-expiring Timed Plan Override & Quick Preset (v0.8.0-beta.17)
        "active_plan_override": {},
        # Shadow Mode onboarding bypass flag (allows experienced users to go live before 7d history)
        "shadow_mode_bypass_min_days": False,
        # Date-keyed daily PV generation records {"YYYY-MM-DD": [24 floats]}
        "pv_daily_history": {},
        # Single-day restart-proof PV yield accumulator (auto-reset at midnight)
        "today_pv_tracker": {
            "date": "",
            "accumulated_kwh": 0.0,
            "last_raw_kwh": None,
        },
        # Single-day thermal hourly timeline cache (max 24 rows, auto-wiped at midnight)
        "today_thermal_cache": {
            "date": "",
            "rows": [],
        },
        # Thermal envelope calibration history & learned constants
        "home_htc": DEFAULT_DESIGN_HTC,
        "home_tau": DEFAULT_HOME_TAU,
        "solar_gain_gamma": DEFAULT_SOLAR_GAIN_GAMMA,
        "tau_runs": [],
        "solar_gain_runs": [],
        "last_step_test_date": None,
        "last_emitter_test_date": None,
        "daily_billing": {},
        # Last-known EV vehicle telemetry cache (preserves SoC display while car is asleep after HA restart)
        "ev_vehicle_cache": {},
        "ev_plan_configs": {},
        "ev_learning": {},
        "ev_calibration": {"state": "idle"},
        # Verified Daily Savings & End-of-Day Hindsight Score Ledger (rolling 365 days)
        "savings_ledger": [],
        "deferrable_appliances": {"profiles": {}, "queue": {}, "active_learn": {}},
        # Native HA Energy Dashboard daily battery & whole-home kWh integrators
        "battery_energy_date": "",
        "today_battery_charge_kwh": 0.0,
        "today_battery_discharge_kwh": 0.0,
        "home_energy_date": "",
        "today_gross_home_kwh": 0.0,
        # Rolling 35-day 48-slot metered grid import/export history for Octopus baselines
        "flex_baseline_history": {},
        # Deduplication registry for Grid Flexibility event reminder notifications (7-day rolling)
        "flex_notified_events": {},
        "flex_joined_codes": [],
        "flex_joined_spans": {},
        "flex_opted_out_codes": [],
        "flex_opted_out_spans": {},
        "flex_happy_hour_codes": [],
        "flex_happy_hour_spans": {},
        # Proactive Health & Anomaly Push Alerts episode/debounce state
        "health_alerts_state": {
            "offline_since_iso": None,
            "active_episodes": {},
            "last_overnight_checked_date": "",
            "last_pv_checked_slot": "",
        },
        # Monthly Capacity-Tariff rolling interval & daily peaks tracker (Phase 3)
        "capacity_tariff_state": {
            "month_key": "",
            "interval_key": "",
            "interval_import_kwh": 0.0,
            "last_sample_iso": None,
            "last_import_kw": 0.0,
            "daily_peaks_kw": {},
        },
        # Off-Grid Solar + Generator runtime, fuel, service, exercise & watchdog state (Phase A + B)
        "offgrid_gen_state": {
            "gridiq_started": False,
            "started_at_iso": None,
            "stopped_at_iso": None,
            "fault_active": False,
            "fault_reason": "",
            "fault_lockout_until_iso": None,
            "today_date": "",
            "today_runtime_min": 0.0,
            "today_starts": 0,
            "today_fuel_l": 0.0,
            "today_fuel_cost": 0.0,
            "today_kwh": 0.0,
            "lifetime_runtime_hours": 0.0,
            "lifetime_starts": 0,
            "lifetime_fuel_l": 0.0,
            "lifetime_fuel_cost": 0.0,
            "hours_since_service": 0.0,
            "last_service_iso": None,
            "last_run_iso": None,
            "exercise_active": False,
            "exercise_started_iso": None,
            "coheat_active": False,
            "daily_history": {},
            "last_sample_iso": None,
        },
        # Thermal 2.0: Passive online learner, rolling SPF ledger & 48h forecast-vs-actual accuracy
        "thermal_learning": {
            "enabled": True,
            "k_emit_w_k": 800.0,
            "emitter_deadtime_min": 30.0,
            "htc_samples": 0,
            "tau_samples": 0,
            "gamma_samples": 0,
            "k_emit_samples": 0,
            "deadtime_samples": 0,
            "last_status": "Waiting for first thermal samples",
            "disturbance_reason": "",
            "disturbance_until_iso": None,
            "idle_start_iso": None,
            "idle_start_t_in": None,
            "idle_out_temps": [],
            "cold_start_iso": None,
            "cold_start_t_in": None,
            "cold_start_trough_t_in": None,
            "last_t_in": None,
            "last_flow_temp": None,
            "last_elec_kw": None,
            "last_sample_iso": None,
            "bootstrapped_at_iso": None,
            "spf_daily": {},
            "calibration_history": [],
        },
        # Cached async solar forecast data (e.g. HA Core forecast_solar.get_forecast)
        "solar_forecast_cache": {},
        # Persisted 2-Minute Hardware Commissioning Scorecards (inverter & ev_charger)
        "commissioning_scorecard": {},
        # Passive battery usable capacity & round-trip efficiency learner state
        "battery_learning": {
            "learned_capacity_kwh": None,
            "learned_rte": None,
            "capacity_samples_count": 0,
            "rte_samples_count": 0,
            "capacity_runs": [],
            "rte_runs": [],
            "active_rte_loop": None,
            "rate_curves": {"charge": {}, "discharge": {}},
            "thermal_model": {
                "c0": None,
                "c_out": None,
                "tau_batt_hrs": 8.0,
                "k_heat": 0.0,
                "idle_samples": [],
                "tau_samples_count": 0,
                "heat_samples_count": 0,
                "thermal_runs": [],
            },
        },
        # Persisted Stop / Safe Park state so restarts never overwrite manual overrides
        "dispatch_state": _default_dispatch_state(),
        # Persisted dashboard control values (numbers, switches, selects) immune to HA restore resets
        "persisted_controls": {},
        # Snapshot of config-backed control values last synced from Options Flow so edits propagate cleanly
        "synced_config_controls": {},
        # Persisted original hardware settings captured before GridIQ's first write
        "hardware_baselines": {
            "inverter": _default_inverter_baseline(),
            "secondary_inverter": _default_inverter_baseline(),
            "heatpump": _default_heatpump_baseline(),
        },
        # Persisted thermal calibration test state & original HVAC snapshot
        "calibration_test": _default_calibration_test(),
        # Rolling 24-hour adapter conflict & write-verification event log
        "adapter_events": [],
        "grid_outages": [],
        "pv_strings_daily": {},
        "pv_string_doctor": {},
        "cheap_dhw_boost_state": {
            "dhw_owned": False,
            "dhw_ends_at": None,
            "dhw_source": "",
            "dhw_started_at": None,
            "diverter_owned": False,
            "diverter_ends_at": None,
            "diverter_source": "",
            "diverter_started_at": None,
        },
        "grid_outage_banner_dismissed_id": "",
        # Rolling 24-hour causal Decision Timeline ("Why Did GridIQ Do That?")
        "decision_timeline": [],
    }


class GridIQStorage:
    """Manages persistent GridIQ data inside Home Assistant .storage."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: dict[str, Any] = _default_data()

    async def async_load(self) -> dict[str, Any]:
        """Load persisted data from disk, merging any missing default keys."""
        stored = await self._store.async_load()
        defaults = _default_data()
        if isinstance(stored, dict):
            defaults.update(stored)

        # Ensure nested dictionaries retain all required keys after upgrades
        ds = _default_dispatch_state()
        if isinstance(defaults.get("dispatch_state"), dict):
            ds.update(defaults["dispatch_state"])
        defaults["dispatch_state"] = ds
        if not isinstance(defaults.get("persisted_controls"), dict):
            defaults["persisted_controls"] = {}
        if not isinstance(defaults.get("daily_usage_temps"), dict):
            defaults["daily_usage_temps"] = {}
        if not isinstance(defaults.get("daily_usage_day_types"), dict):
            defaults["daily_usage_day_types"] = {}
        if not isinstance(defaults.get("solar_sky_grid"), dict):
            defaults["solar_sky_grid"] = {}
        if not isinstance(defaults.get("last_strategy_recommendation"), dict):
            defaults["last_strategy_recommendation"] = {}
        if not isinstance(defaults.get("annual_sim_cache"), dict):
            defaults["annual_sim_cache"] = {}
        if not isinstance(defaults.get("last_annual_simulation"), dict):
            defaults["last_annual_simulation"] = {}
        if not isinstance(defaults.get("last_seasonal_playbook"), dict):
            defaults["last_seasonal_playbook"] = {}
        if not isinstance(defaults.get("last_annual_tournament"), dict):
            defaults["last_annual_tournament"] = {}
        if not isinstance(defaults.get("annual_saved_runs"), list):
            defaults["annual_saved_runs"] = []
        if not isinstance(defaults.get("active_plan_override"), dict):
            defaults["active_plan_override"] = {}
        defaults["shadow_mode_bypass_min_days"] = bool(defaults.get("shadow_mode_bypass_min_days", False))
        if not isinstance(defaults.get("savings_ledger"), list):
            defaults["savings_ledger"] = []
        if not isinstance(defaults.get("flex_notified_events"), dict):
            defaults["flex_notified_events"] = {}
        if not isinstance(defaults.get("flex_joined_codes"), list):
            defaults["flex_joined_codes"] = []
        if not isinstance(defaults.get("flex_joined_spans"), dict):
            defaults["flex_joined_spans"] = {}
        if not isinstance(defaults.get("flex_opted_out_codes"), list):
            defaults["flex_opted_out_codes"] = []
        if not isinstance(defaults.get("flex_opted_out_spans"), dict):
            defaults["flex_opted_out_spans"] = {}
        if not isinstance(defaults.get("flex_happy_hour_codes"), list):
            defaults["flex_happy_hour_codes"] = []
        if not isinstance(defaults.get("flex_happy_hour_spans"), dict):
            defaults["flex_happy_hour_spans"] = {}
        if not isinstance(defaults.get("health_alerts_state"), dict):
            defaults["health_alerts_state"] = {
                "offline_since_iso": None,
                "active_episodes": {},
                "last_overnight_checked_date": "",
                "last_pv_checked_slot": "",
            }
        if not isinstance(defaults.get("capacity_tariff_state"), dict):
            defaults["capacity_tariff_state"] = {
                "month_key": "",
                "interval_key": "",
                "interval_import_kwh": 0.0,
                "last_sample_iso": None,
                "last_import_kw": 0.0,
                "daily_peaks_kw": {},
            }
        if not isinstance(defaults.get("offgrid_gen_state"), dict):
            defaults["offgrid_gen_state"] = {
                "gridiq_started": False,
                "started_at_iso": None,
                "stopped_at_iso": None,
                "fault_active": False,
                "fault_reason": "",
                "fault_lockout_until_iso": None,
                "today_date": "",
                "today_runtime_min": 0.0,
                "today_starts": 0,
                "today_fuel_l": 0.0,
                "today_fuel_cost": 0.0,
                "today_kwh": 0.0,
                "lifetime_runtime_hours": 0.0,
                "lifetime_starts": 0,
                "lifetime_fuel_l": 0.0,
                "lifetime_fuel_cost": 0.0,
                "hours_since_service": 0.0,
                "last_service_iso": None,
                "last_run_iso": None,
                "exercise_active": False,
                "exercise_started_iso": None,
                "coheat_active": False,
                "daily_history": {},
                "last_sample_iso": None,
            }
        if not isinstance(defaults.get("thermal_learning"), dict):
            defaults["thermal_learning"] = {
                "enabled": True,
                "k_emit_w_k": 800.0,
                "emitter_deadtime_min": 30.0,
                "htc_samples": 0,
                "tau_samples": 0,
                "gamma_samples": 0,
                "k_emit_samples": 0,
                "deadtime_samples": 0,
                "last_status": "Waiting for first thermal samples",
                "disturbance_reason": "",
                "disturbance_until_iso": None,
                "idle_start_iso": None,
                "idle_start_t_in": None,
                "idle_out_temps": [],
                "cold_start_iso": None,
                "cold_start_t_in": None,
                "cold_start_trough_t_in": None,
                "last_t_in": None,
                "last_flow_temp": None,
                "last_elec_kw": None,
                "last_sample_iso": None,
                "bootstrapped_at_iso": None,
                "spf_daily": {},
                "calibration_history": [],
            }
        if not isinstance(defaults.get("solar_forecast_cache"), dict):
            defaults["solar_forecast_cache"] = {}
        if not isinstance(defaults.get("commissioning_scorecard"), dict):
            defaults["commissioning_scorecard"] = {}

        hb_raw = defaults.get("hardware_baselines")
        inv_base = _default_inverter_baseline()
        hp_base = _default_heatpump_baseline()
        if isinstance(hb_raw, dict):
            if isinstance(hb_raw.get("inverter"), dict):
                inv_base.update(hb_raw["inverter"])
            if isinstance(hb_raw.get("heatpump"), dict):
                hp_base.update(hb_raw["heatpump"])
        defaults["hardware_baselines"] = {
            "inverter": inv_base,
            "heatpump": hp_base,
        }

        cal_state = _default_calibration_test()
        if isinstance(defaults.get("calibration_test"), dict):
            cal_state.update(defaults["calibration_test"])
        defaults["calibration_test"] = cal_state

        self.data = defaults
        self.prune_adapter_events()
        self.prune_grid_outages()
        return self.data

    async def async_save(self) -> None:
        """Persist current data to disk."""
        await self._store.async_save(self.data)

    # -------------------------------------------------------------------------
    # PERSISTED DISPATCH STATE, HARDWARE BASELINES & CALIBRATION SNAPSHOTS
    # -------------------------------------------------------------------------
    def get_plan_override(self) -> dict[str, Any]:
        """Return raw persisted timed plan override dict (empty if none active)."""
        raw = self.data.get("active_plan_override")
        return dict(raw) if isinstance(raw, dict) else {}

    def set_plan_override(self, override: dict[str, Any]) -> None:
        """Store an active timed plan override in memory (call async_save to persist)."""
        self.data["active_plan_override"] = dict(override) if isinstance(override, dict) else {}

    def clear_plan_override(self) -> None:
        """Clear any active timed plan override in memory."""
        self.data["active_plan_override"] = {}

    def get_shadow_mode_bypass(self) -> bool:
        """Return True if the user explicitly opted to go live before 7 days of usage history."""
        return bool(self.data.get("shadow_mode_bypass_min_days", False))

    def set_shadow_mode_bypass(self, bypass: bool) -> None:
        """Persist whether the minimum-history Shadow Mode guard is bypassed."""
        self.data["shadow_mode_bypass_min_days"] = bool(bypass)

    def get_persisted_controls(self) -> dict[str, Any]:
        """Return dictionary of persisted dashboard control values."""
        raw = self.data.get("persisted_controls")
        if not isinstance(raw, dict):
            raw = {}
            self.data["persisted_controls"] = raw
        return raw

    def has_persisted_control(self, key: str) -> bool:
        """Return True if a control key has been explicitly persisted."""
        return key in self.get_persisted_controls()

    def get_persisted_control(self, key: str, default: Any = None) -> Any:
        """Return a single persisted control value, or default if absent."""
        return self.get_persisted_controls().get(key, default)

    def set_persisted_control(self, key: str, value: Any) -> None:
        """Store a single control value in memory (call async_save to flush)."""
        self.get_persisted_controls()[key] = value

    def get_synced_config_controls(self) -> dict[str, Any]:
        """Return last Options Flow values synced into persisted dashboard controls."""
        raw = self.data.get("synced_config_controls")
        if not isinstance(raw, dict):
            raw = {}
            self.data["synced_config_controls"] = raw
        return raw

    def get_synced_config_control(self, key: str, default: Any = None) -> Any:
        return self.get_synced_config_controls().get(key, default)

    def set_synced_config_control(self, key: str, value: Any) -> None:
        self.get_synced_config_controls()[key] = value

    def get_dispatch_state(self) -> dict[str, Any]:
        """Return persisted dispatcher operating mode and kill-switch park state."""
        raw = self.data.get("dispatch_state")
        if not isinstance(raw, dict):
            raw = _default_dispatch_state()
            self.data["dispatch_state"] = raw
        return raw

    def update_dispatch_state(
        self,
        *,
        dispatcher_enable: bool | None = None,
        ess_mode: str | None = None,
        kill_switch_parked: bool | None = None,
        manual_override_note: str | None = None,
    ) -> dict[str, Any]:
        """Update persisted dispatcher operating mode and park flag in memory."""
        state = self.get_dispatch_state()
        state["persisted"] = True
        if dispatcher_enable is not None:
            state["dispatcher_enable"] = bool(dispatcher_enable)
        if ess_mode is not None:
            state["ess_mode"] = str(ess_mode)
        if kill_switch_parked is not None:
            state["kill_switch_parked"] = bool(kill_switch_parked)
        if manual_override_note is not None:
            state["manual_override_note"] = str(manual_override_note)
        return state

    def get_secondary_inverter_baseline(self) -> dict[str, Any]:
        """Return persisted pre-control baseline for the optional Secondary Battery / Inverter."""
        hb = self.data.setdefault("hardware_baselines", {})
        cur = hb.get("secondary_inverter")
        if not isinstance(cur, dict):
            cur = _default_inverter_baseline()
            hb["secondary_inverter"] = cur
        for k, v in _default_inverter_baseline().items():
            cur.setdefault(k, dict(v) if isinstance(v, dict) else (list(v) if isinstance(v, list) else v))
        return cur

    def clear_secondary_inverter_baseline(self) -> None:
        """Reset Secondary Battery baseline after confirmed restore."""
        hb = self.data.setdefault("hardware_baselines", {})
        hb["secondary_inverter"] = _default_inverter_baseline()

    def get_inverter_baseline(self) -> dict[str, Any]:
        """Return persisted original inverter reserve and power-limit snapshot."""
        hb = self.data.setdefault("hardware_baselines", {})
        inv = hb.get("inverter")
        if not isinstance(inv, dict):
            inv = _default_inverter_baseline()
            hb["inverter"] = inv
        return inv

    def clear_inverter_baseline(self) -> None:
        """Clear persisted inverter hardware baseline after removal/restore (preserving explicit user Min SoC intent)."""
        hb = self.data.setdefault("hardware_baselines", {})
        prev = hb.get("inverter")
        keep_explicit = bool(prev.get("user_min_soc_explicit", False)) if isinstance(prev, dict) else False
        fresh = _default_inverter_baseline()
        fresh["user_min_soc_explicit"] = keep_explicit
        hb["inverter"] = fresh

    def mark_inverter_field_modified(self, field_name: str) -> None:
        """Record that GridIQ modified a specific inverter setting during active control."""
        inv = self.get_inverter_baseline()
        mods = inv.get("modified_fields")
        if not isinstance(mods, list):
            mods = []
            inv["modified_fields"] = mods
        if field_name not in mods:
            mods.append(field_name)

    def get_modified_inverter_fields(self) -> set[str]:
        """Return the set of inverter hardware fields modified since last baseline capture."""
        inv = self.get_inverter_baseline()
        mods = inv.get("modified_fields")
        return {str(m) for m in mods} if isinstance(mods, list) else set()

    def record_inverter_last_written(self, field_name: str, value: Any) -> None:
        """Persist the last value GridIQ actively wrote for an inverter field."""
        if value is None:
            return
        inv = self.get_inverter_baseline()
        lw = inv.get("last_written")
        if not isinstance(lw, dict):
            lw = {}
            inv["last_written"] = lw
        lw[field_name] = value

    def get_inverter_last_written(self, field_name: str) -> Any:
        """Return the last value GridIQ actively wrote for an inverter field, if known."""
        inv = self.get_inverter_baseline()
        lw = inv.get("last_written")
        return lw.get(field_name) if isinstance(lw, dict) else None

    def save_inverter_extra_original(self, entity_id: str, value: Any) -> bool:
        """Persist pre-control original value for a brand-specific auxiliary entity once."""
        eid = str(entity_id or "").strip()
        if not eid or value is None:
            return False
        inv = self.get_inverter_baseline()
        ex = inv.get("extra_originals")
        if not isinstance(ex, dict):
            ex = {}
            inv["extra_originals"] = ex
        if eid in ex:
            return False
        ex[eid] = value
        return True

    def record_inverter_extra_last_written(self, entity_id: str, value: Any) -> None:
        """Mark an auxiliary entity modified and persist GridIQ's last written value before writing."""
        eid = str(entity_id or "").strip()
        if not eid or value is None:
            return
        inv = self.get_inverter_baseline()
        elw = inv.get("extra_last_written")
        if not isinstance(elw, dict):
            elw = {}
            inv["extra_last_written"] = elw
        elw[eid] = value
        self.mark_inverter_field_modified(f"extra:{eid}")

    def get_inverter_extra_original(self, entity_id: str) -> Any:
        inv = self.get_inverter_baseline()
        ex = inv.get("extra_originals")
        return ex.get(str(entity_id)) if isinstance(ex, dict) else None

    def get_inverter_extra_last_written(self, entity_id: str) -> Any:
        inv = self.get_inverter_baseline()
        elw = inv.get("extra_last_written")
        return elw.get(str(entity_id)) if isinstance(elw, dict) else None

    def clear_inverter_field(self, field_name: str) -> None:
        """Clear saved baseline, modified flag, and last_written value for one inverter field."""
        inv = self.get_inverter_baseline()
        if field_name.startswith("extra:"):
            eid = field_name[6:]
            ex = inv.get("extra_originals")
            if isinstance(ex, dict):
                ex.pop(eid, None)
            elw = inv.get("extra_last_written")
            if isinstance(elw, dict):
                elw.pop(eid, None)
        orig_map = {
            "min_soc": "original_min_soc_pct",
            "charge_limit": "original_charge_limit",
            "discharge_limit": "original_discharge_limit",
            "work_mode": "original_work_mode",
            "export_limit": "original_export_limit",
        }
        orig_key = orig_map.get(field_name)
        if orig_key:
            inv[orig_key] = None
        if field_name == "export_limit":
            inv["pv_curtailment_active"] = False
        mods = inv.get("modified_fields")
        if isinstance(mods, list) and field_name in mods:
            inv["modified_fields"] = [m for m in mods if m != field_name]
        lw = inv.get("last_written")
        if isinstance(lw, dict):
            lw.pop(field_name, None)

    def get_heatpump_baseline(self) -> dict[str, Any]:
        """Return persisted original heat pump MPC snapshot."""
        hb = self.data.setdefault("hardware_baselines", {})
        hp = hb.get("heatpump")
        if not isinstance(hp, dict):
            hp = _default_heatpump_baseline()
            hb["heatpump"] = hp
        return hp

    def clear_heatpump_baseline(self) -> None:
        """Clear persisted heat pump baseline after handback/removal."""
        hb = self.data.setdefault("hardware_baselines", {})
        hb["heatpump"] = _default_heatpump_baseline()

    def record_coupled_thermal_day(
        self, date_str: str, entry: dict[str, Any], *, max_days: int = 30
    ) -> None:
        """Persist daily coupled thermal strategy comparison snapshot (rolling 30 days)."""
        hist = self.data.setdefault("coupled_thermal_history", {})
        if not isinstance(hist, dict):
            hist = {}
            self.data["coupled_thermal_history"] = hist
        hist[str(date_str)] = dict(entry)
        if len(hist) > max(7, int(max_days)):
            for old_k in sorted(hist.keys())[:-int(max_days)]:
                hist.pop(old_k, None)

    def get_coupled_thermal_ledger(self) -> dict[str, Any]:
        """Return 7-day and 30-day summary of potential savings from coupled strategy comparisons."""
        hist = self.data.get("coupled_thermal_history")
        if not isinstance(hist, dict) or not hist:
            return {
                "days_logged": 0,
                "days_7": {"days": 0, "saving_gbp": 0.0, "shift_wins": 0, "flat_wins": 0, "current_wins": 0},
                "days_30": {"days": 0, "saving_gbp": 0.0, "shift_wins": 0, "flat_wins": 0, "current_wins": 0},
                "recent": [],
            }
        sorted_dates = sorted(hist.keys())
        last_30 = sorted_dates[-30:]
        last_7 = sorted_dates[-7:]

        def _agg(dates: list[str]) -> dict[str, Any]:
            saving = 0.0
            shift_w = 0
            flat_w = 0
            cur_w = 0
            for d in dates:
                row = hist.get(d)
                if not isinstance(row, dict):
                    continue
                saving += max(0.0, float(row.get("daily_saving_gbp") or 0.0))
                rec = str(row.get("recommended_id") or "current")
                if rec in ("gentle_shift", "deep_shift", "adaptive"):
                    shift_w += 1
                elif rec == "flat":
                    flat_w += 1
                else:
                    cur_w += 1
            return {
                "days": len(dates),
                "saving_gbp": round(saving, 2),
                "shift_wins": shift_w,
                "flat_wins": flat_w,
                "current_wins": cur_w,
            }

        recent = []
        for d in reversed(last_7):
            row = hist.get(d)
            if isinstance(row, dict):
                recent.append({"date": d, **row})

        return {
            "days_logged": len(last_30),
            "days_7": _agg(last_7),
            "days_30": _agg(last_30),
            "recent": recent,
        }

    def mark_heatpump_field_modified(self, field_name: str) -> None:
        """Record that GridIQ MPC modified a specific heat pump setting before writing it."""
        hp = self.get_heatpump_baseline()
        mods = hp.get("modified_fields")
        if not isinstance(mods, list):
            mods = []
            hp["modified_fields"] = mods
        if field_name not in mods:
            mods.append(field_name)

    def get_modified_heatpump_fields(self) -> set[str]:
        """Return the set of heat pump settings modified by MPC since baseline capture."""
        hp = self.get_heatpump_baseline()
        mods = hp.get("modified_fields")
        return {str(m) for m in mods} if isinstance(mods, list) else set()

    def record_heatpump_last_written(self, field_name: str, value: Any) -> None:
        """Persist the last value GridIQ actively wrote for a heat pump field."""
        if value is None:
            return
        hp = self.get_heatpump_baseline()
        lw = hp.get("last_written")
        if not isinstance(lw, dict):
            lw = {}
            hp["last_written"] = lw
        lw[field_name] = value

    def get_heatpump_last_written(self, field_name: str) -> Any:
        """Return the last value GridIQ actively wrote for a heat pump field, if known."""
        hp = self.get_heatpump_baseline()
        lw = hp.get("last_written")
        return lw.get(field_name) if isinstance(lw, dict) else None

    def clear_heatpump_field(self, field_name: str) -> None:
        """Clear saved baseline, modified flag, and last_written value for one heat pump field."""
        hp = self.get_heatpump_baseline()
        orig_map = {
            "hvac_mode": "original_hvac_mode",
            "target_temp": "original_target_temp",
            "flow_setpoint": "original_flow_setpoint",
            "heating_curve": "original_heating_curve",
        }
        orig_key = orig_map.get(field_name)
        if orig_key:
            hp[orig_key] = None
        mods = hp.get("modified_fields")
        if isinstance(mods, list) and field_name in mods:
            hp["modified_fields"] = [m for m in mods if m != field_name]
        lw = hp.get("last_written")
        if isinstance(lw, dict):
            lw.pop(field_name, None)

    def get_vehicle_cache(self, vehicle_id: str) -> dict[str, Any] | None:
        """Return cached last-known SoC entry for a vehicle ID, if persisted."""
        cache = self.data.get("ev_vehicle_cache")
        if not isinstance(cache, dict):
            return None
        row = cache.get(str(vehicle_id))
        return dict(row) if isinstance(row, dict) else None

    def update_vehicle_soc_cache(
        self, vehicle_id: str, soc_pct: float, updated_at: str
    ) -> bool:
        """Persist last-known live EV SoC (% + timestamp); returns True if changed meaningfully."""
        vid = str(vehicle_id or "").strip()
        if not vid:
            return False
        cache = self.data.setdefault("ev_vehicle_cache", {})
        if not isinstance(cache, dict):
            cache = {}
            self.data["ev_vehicle_cache"] = cache
        soc_r = round(max(0.0, min(100.0, float(soc_pct))), 1)
        prev = cache.get(vid) if isinstance(cache.get(vid), dict) else None
        changed = (
            prev is None
            or prev.get("soc_pct") != soc_r
            or str(prev.get("updated_at") or "")[:16] != str(updated_at)[:16]
        )
        cache[vid] = {"soc_pct": soc_r, "updated_at": str(updated_at)}
        return changed

    def get_ev_plan_config(self, vehicle_id: str) -> dict[str, Any]:
        """Return persisted 48h EV charge plan preferences for a vehicle ID or 'guest'."""
        cfgs = self.data.get("ev_plan_configs")
        if not isinstance(cfgs, dict):
            return {}
        row = cfgs.get(str(vehicle_id).lower())
        return dict(row) if isinstance(row, dict) else {}

    def set_ev_plan_config(self, vehicle_id: str, cfg: dict[str, Any]) -> None:
        """Persist 48h EV charge plan preferences for a vehicle ID or 'guest'."""
        vid = str(vehicle_id or "").strip().lower()
        if not vid:
            return
        cfgs = self.data.setdefault("ev_plan_configs", {})
        if not isinstance(cfgs, dict):
            cfgs = {}
            self.data["ev_plan_configs"] = cfgs
        cfgs[vid] = dict(cfg)

    def get_ev_learning(self, vehicle_id: str) -> dict[str, Any]:
        """Return persisted 2-parameter + 5x5 EV learning record for a vehicle ID."""
        learn = self.data.get("ev_learning")
        if not isinstance(learn, dict):
            return {}
        row = learn.get(str(vehicle_id).lower())
        return dict(row) if isinstance(row, dict) else {}

    def set_ev_learning(self, vehicle_id: str, rec: dict[str, Any]) -> None:
        """Persist per-vehicle 2-parameter + 5x5 EV learning record."""
        vid = str(vehicle_id or "").strip().lower()
        if not vid:
            return
        learn = self.data.setdefault("ev_learning", {})
        if not isinstance(learn, dict):
            learn = {}
            self.data["ev_learning"] = learn
        learn[vid] = dict(rec)

    def reset_ev_learning(self, vehicle_id: str) -> None:
        """Clear persisted EV learning data for a vehicle ID (reverts to EV database prior)."""
        vid = str(vehicle_id or "").strip().lower()
        learn = self.data.get("ev_learning")
        if isinstance(learn, dict):
            learn.pop(vid, None)

    def get_ev_calibration(self) -> dict[str, Any]:
        """Return active/armed EV multi-power calibration state dict."""
        cal = self.data.get("ev_calibration")
        return dict(cal) if isinstance(cal, dict) else {"state": "idle"}

    def set_ev_calibration(self, state: dict[str, Any]) -> None:
        """Persist EV multi-power calibration state dict."""
        self.data["ev_calibration"] = dict(state)

    def get_calibration_test(self) -> dict[str, Any]:
        """Return persisted active calibration test metadata and original HVAC state."""
        raw = self.data.get("calibration_test")
        if not isinstance(raw, dict):
            raw = _default_calibration_test()
            self.data["calibration_test"] = raw
        return raw

    def clear_calibration_test(self) -> None:
        """Reset persisted calibration test state after completion or cancellation."""
        self.data["calibration_test"] = _default_calibration_test()

    # -------------------------------------------------------------------------
    # ROLLING 24-HOUR CAUSAL DECISION TIMELINE ("WHY DID GRIDIQ DO THAT?")
    # -------------------------------------------------------------------------
    def prune_decision_timeline(
        self,
        now_ts: float | None = None,
        max_age_sec: float = 86400.0,
        max_items: int = 250,
    ) -> list[dict[str, Any]]:
        """Drop decision timeline entries older than 24 hours and keep newest 250."""
        cutoff = (time.time() if now_ts is None else float(now_ts)) - max_age_sec
        raw = self.data.get("decision_timeline")
        if not isinstance(raw, list):
            self.data["decision_timeline"] = []
            return self.data["decision_timeline"]
        kept = [
            item
            for item in raw
            if isinstance(item, dict) and float(item.get("ts", 0.0)) >= cutoff
        ]
        kept.sort(key=lambda r: float(r.get("ts", 0.0)), reverse=True)
        if len(kept) > max_items:
            kept = kept[:max_items]
        self.data["decision_timeline"] = kept
        return kept

    def append_decision_event(
        self,
        event: dict[str, Any],
        *,
        now_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        """Append one causal decision event and prune to the 24h / 250-entry window."""
        items = self.prune_decision_timeline(now_ts=now_ts)
        items.insert(0, event)
        if len(items) > 250:
            del items[250:]
        self.data["decision_timeline"] = items
        return items

    def clear_decision_timeline(self) -> int:
        """Clear all persisted 24h causal decision timeline entries."""
        raw = self.data.get("decision_timeline")
        count = len(raw) if isinstance(raw, list) else 0
        self.data["decision_timeline"] = []
        return count

    # -------------------------------------------------------------------------
    # ROLLING 24-HOUR ADAPTER CONFLICT & WRITE-VERIFICATION LOG
    # -------------------------------------------------------------------------
    def prune_adapter_events(
        self,
        now_ts: float | None = None,
        max_age_sec: float = _ADAPTER_LOG_MAX_AGE_SEC,
    ) -> list[dict[str, Any]]:
        """Drop adapter events older than 24 hours and keep newest 100 entries."""
        cutoff = (time.time() if now_ts is None else float(now_ts)) - max_age_sec
        raw = self.data.get("adapter_events")
        if not isinstance(raw, list):
            self.data["adapter_events"] = []
            return self.data["adapter_events"]

        kept = [
            item
            for item in raw
            if isinstance(item, dict)
            and float(item.get("last_seen_ts", item.get("first_seen_ts", 0.0))) >= cutoff
        ]
        kept.sort(key=lambda r: float(r.get("last_seen_ts", 0.0)), reverse=True)
        if len(kept) > _ADAPTER_LOG_MAX_ITEMS:
            kept = kept[:_ADAPTER_LOG_MAX_ITEMS]
        self.data["adapter_events"] = kept
        return kept

    def record_adapter_event(
        self,
        *,
        adapter: str,
        entity_id: str,
        entity_label: str,
        kind: str,
        expected: str,
        actual: str,
        source: str,
        summary: str,
        now_ts: float | None = None,
        now_iso: str = "",
        coalesce_window_sec: float = _TUG_OF_WAR_WINDOW_SEC,
    ) -> dict[str, Any]:
        """Insert or coalesce an adapter conflict / write-failure event into the 24h log."""
        ts = time.time() if now_ts is None else float(now_ts)
        events = self.prune_adapter_events(now_ts=ts)

        # Count recent incidents on the same entity to detect tug-of-war loops
        recent_hits = sum(
            int(ev.get("count", 1))
            for ev in events
            if ev.get("entity_id") == entity_id
            and (ts - float(ev.get("last_seen_ts", 0.0))) <= coalesce_window_sec
        )

        # Coalesce into an active entry for the same entity & category within 15 minutes
        for ev in events:
            if (
                ev.get("status") == "active"
                and ev.get("adapter") == adapter
                and ev.get("entity_id") == entity_id
                and (ts - float(ev.get("last_seen_ts", 0.0))) <= coalesce_window_sec
                and (
                    ev.get("kind") == kind
                    or (
                        ev.get("kind") in ("external_change", "reverted", "tug_of_war")
                        and kind in ("external_change", "reverted", "tug_of_war")
                    )
                )
            ):
                new_count = int(ev.get("count", 1)) + 1
                ev["count"] = new_count
                ev["last_seen_ts"] = round(ts, 3)
                if now_iso:
                    ev["last_seen"] = now_iso
                ev["expected"] = expected
                ev["actual"] = actual
                ev["source"] = source
                ev["summary"] = summary
                if (
                    ev.get("kind") in ("external_change", "reverted", "tug_of_war")
                    and (new_count >= 2 or (recent_hits + 1) >= 2)
                ):
                    ev["kind"] = "tug_of_war"
                    ev["severity"] = "critical"
                elif kind == "not_received" and new_count >= 3:
                    ev["severity"] = "critical"
                events.sort(key=lambda r: float(r.get("last_seen_ts", 0.0)), reverse=True)
                return ev

        eff_kind = kind
        if kind in ("external_change", "reverted") and recent_hits >= 1:
            eff_kind = "tug_of_war"

        severity = "critical" if eff_kind == "tug_of_war" else "warning"
        record: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "adapter": adapter,
            "entity_id": entity_id,
            "entity_label": entity_label,
            "kind": eff_kind,
            "severity": severity,
            "status": "active",
            "expected": expected,
            "actual": actual,
            "source": source,
            "summary": summary,
            "count": 1,
            "first_seen": now_iso,
            "last_seen": now_iso,
            "first_seen_ts": round(ts, 3),
            "last_seen_ts": round(ts, 3),
            "resolved_at": None,
        }
        events.insert(0, record)
        if len(events) > _ADAPTER_LOG_MAX_ITEMS:
            del events[_ADAPTER_LOG_MAX_ITEMS:]
        self.data["adapter_events"] = events
        return record

    def dismiss_adapter_events(
        self,
        *,
        event_id: str | None = None,
        adapter: str | None = None,
    ) -> int:
        """Dismiss active banner warning(s) while retaining them in the 24h log."""
        events = self.prune_adapter_events()
        changed = 0
        for ev in events:
            if ev.get("status") != "active":
                continue
            if event_id and ev.get("id") != event_id:
                continue
            if adapter and ev.get("adapter") != adapter:
                continue
            ev["status"] = "dismissed"
            changed += 1
        return changed

    def resolve_adapter_write_warnings(
        self, entity_id: str, now_iso: str = ""
    ) -> int:
        """Auto-resolve active 'not_received' warnings once a subsequent write succeeds."""
        events = self.prune_adapter_events()
        changed = 0
        for ev in events:
            if (
                ev.get("status") == "active"
                and ev.get("entity_id") == entity_id
                and ev.get("kind") == "not_received"
            ):
                ev["status"] = "resolved"
                ev["resolved_at"] = now_iso
                changed += 1
        return changed

    def prune_grid_outages(
        self,
        now_ts: float | None = None,
        max_age_sec: float = _GRID_OUTAGE_MAX_AGE_SEC,
    ) -> list[dict[str, Any]]:
        """Keep rolling 90-day Grid Outage Ledger (newest 200 events)."""
        cutoff = (time.time() if now_ts is None else float(now_ts)) - max_age_sec
        raw = self.data.get("grid_outages")
        if not isinstance(raw, list):
            self.data["grid_outages"] = []
            return self.data["grid_outages"]
        kept = [
            item
            for item in raw
            if isinstance(item, dict)
            and float(item.get("end_ts", item.get("start_ts", 0.0))) >= cutoff
        ]
        kept.sort(key=lambda r: float(r.get("start_ts", 0.0)), reverse=True)
        if len(kept) > _GRID_OUTAGE_MAX_ITEMS:
            kept = kept[:_GRID_OUTAGE_MAX_ITEMS]
        self.data["grid_outages"] = kept
        return kept

    def record_grid_outage(
        self,
        *,
        start_ts: float,
        end_ts: float,
        start_label: str,
        end_label: str,
        duration_sec: int,
        duration_label: str,
        backed_up_kwh: float,
        peak_home_kw: float,
        start_soc_pct: float | None,
        end_soc_pct: float | None,
        trigger_state: str,
        sensor_entity_id: str,
    ) -> dict[str, Any]:
        """Append a completed utility grid outage to the 90-day ledger."""
        outages = self.prune_grid_outages(now_ts=end_ts)
        rec = {
            "id": f"outage_{int(start_ts)}",
            "start_ts": round(float(start_ts), 1),
            "end_ts": round(float(end_ts), 1),
            "start_label": str(start_label),
            "end_label": str(end_label),
            "duration_sec": max(1, int(duration_sec)),
            "duration_label": str(duration_label),
            "backed_up_kwh": round(max(0.0, float(backed_up_kwh)), 3),
            "peak_home_kw": round(max(0.0, float(peak_home_kw)), 2),
            "start_soc_pct": round(float(start_soc_pct), 1) if start_soc_pct is not None else None,
            "end_soc_pct": round(float(end_soc_pct), 1) if end_soc_pct is not None else None,
            "trigger_state": str(trigger_state),
            "sensor_entity_id": str(sensor_entity_id),
        }
        outages.insert(0, rec)
        self.data["grid_outages"] = outages[:_GRID_OUTAGE_MAX_ITEMS]
        self.data["grid_outage_banner_dismissed_id"] = ""
        return rec

    def dismiss_grid_outage_banner(
        self, outage_id: str | None = None, *, now_ts: float | None = None
    ) -> None:
        """Mark the latest recovered grid outage banner as dismissed on the Live card."""
        if outage_id:
            target_id = str(outage_id)
        else:
            outages = self.prune_grid_outages(now_ts=now_ts)
            target_id = str((outages[0].get("id") if outages else "") or "")
        self.data["grid_outage_banner_dismissed_id"] = target_id

    def clear_grid_outages(self) -> int:
        """Clear all recorded grid outage events from the 90-day ledger."""
        raw = self.data.get("grid_outages")
        cnt = len(raw) if isinstance(raw, list) else 0
        self.data["grid_outages"] = []
        self.data["grid_outage_banner_dismissed_id"] = ""
        return cnt

    def clear_adapter_events(self) -> int:
        """Clear all entries from the 24-hour adapter event log."""
        raw = self.data.get("adapter_events")
        count = len(raw) if isinstance(raw, list) else 0
        self.data["adapter_events"] = []
        return count

    # -------------------------------------------------------------------------
    # THERMAL, PV, USAGE & CALIBRATION HELPERS
    # -------------------------------------------------------------------------
    def get_today_thermal_rows(self, date_str: str) -> list[dict[str, Any]]:
        """Return cached thermal hourly rows for today (wiping stale prior-day entries)."""
        cache = self.data.get("today_thermal_cache")
        if isinstance(cache, dict) and cache.get("date") == date_str:
            rows = cache.get("rows")
            if isinstance(rows, list):
                return [dict(r) for r in rows if isinstance(r, dict)]
        self.data["today_thermal_cache"] = {"date": date_str, "rows": []}
        return []

    def save_today_thermal_rows(
        self, date_str: str, rows: list[dict[str, Any]]
    ) -> None:
        """Persist today's thermal hourly rows only (capped at 24 hourly slots)."""
        today_only = [
            dict(r)
            for r in rows
            if isinstance(r, dict) and str(r.get("datetime", "")).startswith(date_str)
        ]
        self.data["today_thermal_cache"] = {
            "date": date_str,
            "rows": today_only[:24],
        }

    def update_today_pv_kwh(
        self,
        date_str: str,
        *,
        hour: int = 12,
        raw_pv_kwh: float | None = None,
        fallback_delta_kwh: float = 0.0,
    ) -> float:
        """Track cumulative daily PV yield across mid-day HA restarts and sensor resets."""
        tracker = self.data.get("today_pv_tracker")
        if not isinstance(tracker, dict) or tracker.get("date") != date_str:
            if raw_pv_kwh is not None and raw_pv_kwh >= 0.0:
                raw_val = float(raw_pv_kwh)
                if hour < 4 and raw_val > 0.5:
                    tracker = {
                        "date": date_str,
                        "accumulated_kwh": 0.0,
                        "last_raw_kwh": round(raw_val, 4),
                    }
                else:
                    tracker = {
                        "date": date_str,
                        "accumulated_kwh": round(raw_val, 4),
                        "last_raw_kwh": round(raw_val, 4),
                    }
            else:
                init_val = max(0.0, float(fallback_delta_kwh))
                tracker = {
                    "date": date_str,
                    "accumulated_kwh": round(init_val, 4),
                    "last_raw_kwh": None,
                }
            self.data["today_pv_tracker"] = tracker
            return round(float(tracker["accumulated_kwh"]), 3)

        acc = float(tracker.get("accumulated_kwh") or 0.0)
        last_raw = tracker.get("last_raw_kwh")

        if raw_pv_kwh is not None and raw_pv_kwh >= 0.0:
            raw_val = float(raw_pv_kwh)
            if last_raw is None:
                acc = max(acc, raw_val)
            elif raw_val >= float(last_raw) - 0.001:
                delta = max(0.0, raw_val - float(last_raw))
                acc = max(acc + delta, raw_val)
            else:
                acc += raw_val
            tracker["accumulated_kwh"] = round(acc, 4)
            tracker["last_raw_kwh"] = round(raw_val, 4)
        elif fallback_delta_kwh > 0.0:
            acc += float(fallback_delta_kwh)
            tracker["accumulated_kwh"] = round(acc, 4)

        self.data["today_pv_tracker"] = tracker
        return round(acc, 3)

    def update_hourly_usage(
        self,
        date_str: str,
        hour: int,
        kwh: float,
        history_days: int = LOAD_HISTORY_MAX_DAYS,
        *,
        outdoor_temp_c: float | None = None,
        day_type: str | None = None,
    ) -> None:
        """Record an hourly household usage sample, outdoor temp, and day type."""
        if not (0 <= hour < 24) or kwh < 0:
            return

        history: dict[str, list[float]] = self.data.setdefault("daily_usage_history", {})
        temps_hist: dict[str, list[float | None]] = self.data.setdefault("daily_usage_temps", {})
        types_hist: dict[str, str] = self.data.setdefault("daily_usage_day_types", {})

        day_arr = history.setdefault(date_str, [0.0] * 24)
        day_arr[hour] = round(kwh, 3)
        self.data["today_hourly_usage"] = list(day_arr)

        if outdoor_temp_c is not None and -40.0 <= float(outdoor_temp_c) <= 60.0:
            t_arr = temps_hist.get(date_str)
            if not isinstance(t_arr, list) or len(t_arr) != 24:
                t_arr = [None] * 24
                temps_hist[date_str] = t_arr
            t_arr[hour] = round(float(outdoor_temp_c), 1)

        if day_type in ("weekday", "weekend", "holiday"):
            types_hist[date_str] = day_type

        excl_map: dict[str, str] = self.data.setdefault("excluded_usage_days", {})
        ov_hrs_map: dict[str, dict[str, float]] = self.data.setdefault("override_usage_hours", {})
        keep_days = max(LOAD_HISTORY_MAX_DAYS, int(history_days or LOAD_HISTORY_MAX_DAYS))
        sorted_dates = sorted(history.keys())
        while len(sorted_dates) > keep_days:
            oldest = sorted_dates.pop(0)
            history.pop(oldest, None)
            temps_hist.pop(oldest, None)
            types_hist.pop(oldest, None)
            excl_map.pop(oldest, None)
            ov_hrs_map.pop(oldest, None)

        profile = [0.0] * 24
        counts = [0] * 24
        for _, vals in history.items():
            for h in range(24):
                if vals[h] > 0:
                    profile[h] += vals[h]
                    counts[h] += 1

        current_profile = self.data.get("hourly_load_profile", [1.0] * 24)
        self.data["hourly_load_profile"] = [
            round(profile[h] / counts[h], 3) if counts[h] > 0 else current_profile[h]
            for h in range(24)
        ]

    def set_usage_day_exclusion(self, date_str: str, mode: str | None) -> dict[str, str]:
        """Mark a usage history day manually excluded ('manual'), force-included ('include'), or auto (None)."""
        d_key = str(date_str or "").strip()
        excl = self.data.setdefault("excluded_usage_days", {})
        if not isinstance(excl, dict):
            excl = {}
            self.data["excluded_usage_days"] = excl
        if not d_key:
            return excl
        if mode in ("manual", "include"):
            excl[d_key] = mode
        else:
            excl.pop(d_key, None)
        return excl

    def record_override_usage_hours(self, date_str: str, preset: str, hours: float) -> float:
        """Accumulate hours spent in a load-distorting Plan Override (guests/away) for a calendar day."""
        d_key = str(date_str or "").strip()
        p_key = str(preset or "").strip().lower()
        if not d_key or p_key not in ("guests", "away") or hours <= 0.0:
            return 0.0
        ov_map = self.data.setdefault("override_usage_hours", {})
        if not isinstance(ov_map, dict):
            ov_map = {}
            self.data["override_usage_hours"] = ov_map
        row = ov_map.get(d_key)
        if not isinstance(row, dict):
            row = {}
            ov_map[d_key] = row
        row[p_key] = round(float(row.get(p_key, 0.0)) + float(hours), 3)
        return row[p_key]

    def append_tau_run(self, run: dict[str, Any], rolling_avg_tau: float) -> None:
        """Append a thermal decay calibration run and update rolling Tau."""
        runs: list[dict[str, Any]] = self.data.setdefault("tau_runs", [])
        runs.append(run)
        if len(runs) > 30:
            runs.pop(0)
        self.data["home_tau"] = round(rolling_avg_tau, 1)

    def append_solar_gain_run(self, run: dict[str, Any], rolling_avg_gamma: float) -> None:
        """Append a passive solar gain calibration run and update Gamma."""
        runs: list[dict[str, Any]] = self.data.setdefault("solar_gain_runs", [])
        runs.append(run)
        if len(runs) > 30:
            runs.pop(0)
        self.data["solar_gain_gamma"] = round(rolling_avg_gamma, 1)

    def record_calibration_test_date(self, test_type: str, date_str: str) -> None:
        """Record YYYY-MM-DD completion date for Step or Emitter active calibration tests."""
        if test_type == "step":
            self.data["last_step_test_date"] = str(date_str)[:10]
        elif test_type == "emitter":
            self.data["last_emitter_test_date"] = str(date_str)[:10]

    # -------------------------------------------------------------------------
    # ROLLING 48-SLOT NET GRID BASELINE LEDGER (OCTOPUS POWER UP / POWER DOWN)
    # -------------------------------------------------------------------------
    def _ensure_flex_baseline_day(self, date_str: str) -> dict[str, Any]:
        """Return or initialize a 48-slot metered grid record for YYYY-MM-DD."""
        hist: dict[str, dict[str, Any]] = self.data.setdefault("flex_baseline_history", {})
        rec = hist.get(date_str)
        if (
            not isinstance(rec, dict)
            or not isinstance(rec.get("import_kwh"), list)
            or len(rec["import_kwh"]) != 48
            or not isinstance(rec.get("export_kwh"), list)
            or len(rec["export_kwh"]) != 48
            or not isinstance(rec.get("has_data"), list)
            or len(rec["has_data"]) != 48
        ):
            try:
                is_wd = datetime.date.fromisoformat(date_str).weekday() < 5
            except ValueError:
                is_wd = True
            rec = {
                "weekday": is_wd,
                "event_day": False,
                "import_kwh": [0.0] * 48,
                "export_kwh": [0.0] * 48,
                "has_data": [False] * 48,
            }
            hist[date_str] = rec
        self._prune_flex_baseline_history()
        return rec

    def _prune_flex_baseline_history(self) -> None:
        hist = self.data.get("flex_baseline_history")
        if not isinstance(hist, dict):
            return
        dates = sorted(hist.keys())
        while len(dates) > _FLEX_BASELINE_MAX_DAYS:
            oldest = dates.pop(0)
            hist.pop(oldest, None)

    def record_flex_baseline_slot(
        self,
        date_str: str,
        slot_idx: int,
        import_kwh: float,
        export_kwh: float,
        *,
        is_event_day: bool = False,
    ) -> None:
        """Record a metered half-hour slot's grid import & export kWh."""
        if not date_str or not (0 <= slot_idx < 48):
            return
        rec = self._ensure_flex_baseline_day(date_str)
        rec["import_kwh"][slot_idx] = round(max(0.0, float(import_kwh)), 4)
        rec["export_kwh"][slot_idx] = round(max(0.0, float(export_kwh)), 4)
        rec["has_data"][slot_idx] = True
        if is_event_day:
            rec["event_day"] = True

    def archive_flex_baseline_day(
        self,
        date_str: str,
        slot_actuals: list[dict[str, Any]],
        *,
        is_event_day: bool = False,
    ) -> None:
        """Archive a completed day's 48-slot billing actuals into the rolling baseline ledger."""
        if not date_str or not isinstance(slot_actuals, list) or len(slot_actuals) != 48:
            return
        if not any(isinstance(s, dict) and s.get("has_data") for s in slot_actuals):
            return
        rec = self._ensure_flex_baseline_day(date_str)
        if is_event_day:
            rec["event_day"] = True
        for idx, slot in enumerate(slot_actuals):
            if not isinstance(slot, dict) or not slot.get("has_data"):
                continue
            rec["import_kwh"][idx] = round(max(0.0, float(slot.get("import_kwh", 0.0))), 4)
            rec["export_kwh"][idx] = round(max(0.0, float(slot.get("export_kwh", 0.0))), 4)
            rec["has_data"][idx] = True

    def mark_flex_event_day(self, date_str: str) -> None:
        """Mark a date as a flexibility event day so Octopus excludes it from future baselines."""
        if not date_str:
            return
        rec = self._ensure_flex_baseline_day(date_str)
        rec["event_day"] = True

    def get_flex_baseline_coverage(self, ref_date: datetime.date | None = None) -> dict[str, Any]:
        """Return rolling baseline readiness (non-event weekdays/weekends + 16:00-19:00 avg net)."""
        hist = self.data.get("flex_baseline_history")
        if not isinstance(hist, dict):
            hist = {}
        ref_str = ref_date.isoformat() if ref_date is not None else None
        weekdays_ok = 0
        weekends_ok = 0
        event_days = 0
        for d_str in sorted(hist.keys(), reverse=True):
            if ref_str is not None and d_str >= ref_str:
                continue
            rec = hist.get(d_str)
            if not isinstance(rec, dict):
                continue
            has_any = any(bool(x) for x in (rec.get("has_data") or []))
            if rec.get("event_day"):
                event_days += 1
                continue
            if not has_any:
                continue
            if rec.get("weekday", True):
                weekdays_ok += 1
            else:
                weekends_ok += 1

        # Evening peak (16:00-19:00 = slots 32..37) weekday net average for quick diagnostics
        peak_slots = list(range(32, 38))
        target_wd = ref_date if (ref_date is not None and ref_date.weekday() < 5) else datetime.date(2026, 12, 15)
        if ref_date is not None:
            # Find next weekday >= ref_date so prior days include up to ref_date - 1
            d_probe = ref_date
            while d_probe.weekday() >= 5:
                d_probe += datetime.timedelta(days=1)
            target_wd = d_probe
        peak_stats = self.compute_octopus_baseline(target_wd, peak_slots)

        return {
            "weekdays_recorded": min(OCTOPUS_BASELINE_WEEKDAYS, weekdays_ok),
            "weekdays_target": OCTOPUS_BASELINE_WEEKDAYS,
            "weekends_recorded": min(OCTOPUS_BASELINE_WEEKEND_DAYS, weekends_ok),
            "weekends_target": OCTOPUS_BASELINE_WEEKEND_DAYS,
            "event_days_excluded": event_days,
            "peak_evening_avg_net_kwh": peak_stats["baseline_net_kwh"] if peak_stats["has_baseline"] else None,
            "peak_evening_avg_export_kwh": peak_stats["baseline_export_kwh"] if peak_stats["has_baseline"] else None,
            "peak_evening_avg_import_kwh": peak_stats["baseline_import_kwh"] if peak_stats["has_baseline"] else None,
        }

    def compute_octopus_baseline(
        self,
        target_date: datetime.date,
        slot_indices: list[int],
    ) -> dict[str, Any]:
        """Compute Octopus Energy half-hourly net baseline (last 10 non-event weekdays or 4 weekend days).

        Net grid kWh = import_kwh - export_kwh (negative means normally exporting to grid).
        """
        is_weekday = target_date.weekday() < 5
        target_days = OCTOPUS_BASELINE_WEEKDAYS if is_weekday else OCTOPUS_BASELINE_WEEKEND_DAYS
        target_str = target_date.isoformat()
        clean_slots = sorted({s for s in slot_indices if 0 <= s < 48})

        hist = self.data.get("flex_baseline_history")
        if not isinstance(hist, dict) or not clean_slots:
            return {
                "day_type": "weekday" if is_weekday else "weekend",
                "target_days": target_days,
                "days_sampled": 0,
                "has_baseline": False,
                "baseline_import_kwh": 0.0,
                "baseline_export_kwh": 0.0,
                "baseline_net_kwh": 0.0,
                "per_slot_net_kwh": {s: 0.0 for s in clean_slots},
            }

        qualifying: list[dict[str, Any]] = []
        for d_str in sorted(hist.keys(), reverse=True):
            if d_str >= target_str:
                continue
            rec = hist.get(d_str)
            if not isinstance(rec, dict):
                continue
            if rec.get("event_day"):
                continue
            if bool(rec.get("weekday", True)) != is_weekday:
                continue
            has_arr = rec.get("has_data") or []
            if len(has_arr) != 48:
                continue
            if any(bool(has_arr[s]) for s in clean_slots):
                qualifying.append(rec)
                if len(qualifying) >= target_days:
                    break

        if not qualifying:
            return {
                "day_type": "weekday" if is_weekday else "weekend",
                "target_days": target_days,
                "days_sampled": 0,
                "has_baseline": False,
                "baseline_import_kwh": 0.0,
                "baseline_export_kwh": 0.0,
                "baseline_net_kwh": 0.0,
                "per_slot_net_kwh": {s: 0.0 for s in clean_slots},
            }

        total_imp = 0.0
        total_exp = 0.0
        per_slot_net: dict[int, float] = {}
        for s in clean_slots:
            imp_vals: list[float] = []
            exp_vals: list[float] = []
            for rec in qualifying:
                if rec["has_data"][s]:
                    imp_vals.append(float(rec["import_kwh"][s]))
                    exp_vals.append(float(rec["export_kwh"][s]))
            avg_imp = (sum(imp_vals) / len(imp_vals)) if imp_vals else 0.0
            avg_exp = (sum(exp_vals) / len(exp_vals)) if exp_vals else 0.0
            total_imp += avg_imp
            total_exp += avg_exp
            per_slot_net[s] = round(avg_imp - avg_exp, 4)

        return {
            "day_type": "weekday" if is_weekday else "weekend",
            "target_days": target_days,
            "days_sampled": len(qualifying),
            "has_baseline": True,
            "baseline_import_kwh": round(total_imp, 3),
            "baseline_export_kwh": round(total_exp, 3),
            "baseline_net_kwh": round(total_imp - total_exp, 3),
            "per_slot_net_kwh": per_slot_net,
        }

    # -------------------------------------------------------------------------
    # VERIFIED DAILY SAVINGS & HINDSIGHT SCORE LEDGER (ROLLING 365 DAYS)
    # -------------------------------------------------------------------------
    def get_savings_ledger(self) -> list[dict[str, Any]]:
        """Return persisted daily savings & hindsight score records sorted ascending by date."""
        raw = self.data.get("savings_ledger")
        if not isinstance(raw, list):
            raw = []
            self.data["savings_ledger"] = raw
        return raw

    def upsert_savings_ledger_entry(
        self, entry: dict[str, Any], *, max_days: int = 365
    ) -> list[dict[str, Any]]:
        """Insert or update a completed day's hindsight ledger entry, deduplicated by date."""
        date_str = str(entry.get("date") or "").strip()
        if not date_str:
            return self.get_savings_ledger()
        ledger = [
            rec
            for rec in self.get_savings_ledger()
            if isinstance(rec, dict) and str(rec.get("date") or "") != date_str
        ]
        ledger.append(dict(entry))
        ledger.sort(key=lambda r: str(r.get("date") or ""))
        if len(ledger) > max_days:
            ledger = ledger[-max_days:]
        self.data["savings_ledger"] = ledger
        return ledger

    def delete_savings_ledger_entry(self, date_str: str) -> bool:
        """Remove a single day (e.g. a partial upgrade/test day) from savings_ledger."""
        target = str(date_str or "").strip()
        if not target:
            return False
        before = self.get_savings_ledger()
        after = [
            rec
            for rec in before
            if isinstance(rec, dict) and str(rec.get("date") or "") != target
        ]
        if len(after) == len(before):
            return False
        self.data["savings_ledger"] = after
        return True

    # -------------------------------------------------------------------------
    # GRID FLEXIBILITY EVENT NOTIFICATION DEDUPLICATION (ROLLING 7 DAYS)
    # -------------------------------------------------------------------------
    def get_flex_notified_events(self) -> dict[str, dict[str, Any]]:
        """Return deduplicated notification state keyed by event_id."""
        raw = self.data.get("flex_notified_events")
        if not isinstance(raw, dict):
            raw = {}
            self.data["flex_notified_events"] = raw
        return raw

    def mark_flex_event_notified(
        self,
        event_id: str,
        stage: str,
        *,
        now_dt: datetime.datetime | None = None,
    ) -> None:
        """Record that a notification stage ('announced' or 'reminder') was sent for event_id."""
        now_dt = now_dt or dt_util.now().replace(tzinfo=None)
        reg = self.get_flex_notified_events()
        rec = reg.get(event_id)
        if not isinstance(rec, dict):
            rec = {"stages": [], "updated_at": now_dt.isoformat()}
        stages = list(rec.get("stages") or [])
        if stage not in stages:
            stages.append(stage)
        rec["stages"] = stages
        rec["updated_at"] = now_dt.isoformat()
        reg[event_id] = rec

        # Prune entries older than 7 days so storage stays tiny
        cutoff = now_dt - datetime.timedelta(days=7)
        stale_keys = []
        for k, v in reg.items():
            if not isinstance(v, dict):
                stale_keys.append(k)
                continue
            ts_raw = str(v.get("updated_at") or "")
            try:
                ts_dt = datetime.datetime.fromisoformat(ts_raw)
                if ts_dt.tzinfo is not None:
                    ts_dt = ts_dt.replace(tzinfo=None)
                if ts_dt < cutoff:
                    stale_keys.append(k)
            except ValueError:
                stale_keys.append(k)
        for k in stale_keys:
            reg.pop(k, None)

    # -------------------------------------------------------------------------
    # HARDWARE COMMISSIONING SCORECARDS (INVERTER & EV CHARGER)
    # -------------------------------------------------------------------------
    def get_flex_manual_state(self) -> dict[str, Any]:
        """Return persisted Grid Flexibility joined & locally opted-out codes/spans."""
        j_codes = self.data.get("flex_joined_codes")
        j_spans = self.data.get("flex_joined_spans")
        o_codes = self.data.get("flex_opted_out_codes")
        o_spans = self.data.get("flex_opted_out_spans")
        hh_codes = self.data.get("flex_happy_hour_codes")
        hh_spans = self.data.get("flex_happy_hour_spans")
        return {
            "joined_codes": {str(c) for c in j_codes if c} if isinstance(j_codes, list) else set(),
            "joined_spans": dict(j_spans) if isinstance(j_spans, dict) else {},
            "opted_out_codes": {str(c) for c in o_codes if c} if isinstance(o_codes, list) else set(),
            "opted_out_spans": dict(o_spans) if isinstance(o_spans, dict) else {},
            "happy_hour_codes": {str(c) for c in hh_codes if c} if isinstance(hh_codes, list) else set(),
            "happy_hour_spans": dict(hh_spans) if isinstance(hh_spans, dict) else {},
        }

    def save_flex_manual_state(
        self,
        *,
        joined_codes: set[str],
        joined_spans: dict[str, str],
        opted_out_codes: set[str],
        opted_out_spans: dict[str, str],
        happy_hour_codes: set[str] | None = None,
        happy_hour_spans: dict[str, str] | None = None,
        now_dt: datetime.datetime | None = None,
    ) -> None:
        """Persist joined & opted-out flexibility sessions, pruning entries >2 days past end."""
        now_ref = now_dt or dt_util.now().replace(tzinfo=None)
        cutoff = now_ref - datetime.timedelta(days=2)

        def _prune_spans(raw: dict[str, str]) -> dict[str, str]:
            kept: dict[str, str] = {}
            for k, end_iso in raw.items():
                try:
                    dt_end = datetime.datetime.fromisoformat(str(end_iso))
                    if dt_end.tzinfo is not None:
                        dt_end = dt_end.replace(tzinfo=None)
                    if dt_end >= cutoff:
                        kept[str(k)] = dt_end.isoformat()
                except (ValueError, TypeError):
                    continue
            return kept

        self.data["flex_joined_codes"] = sorted({str(c) for c in joined_codes if str(c).strip()})[-100:]
        self.data["flex_joined_spans"] = _prune_spans(joined_spans)
        self.data["flex_opted_out_codes"] = sorted({str(c) for c in opted_out_codes if str(c).strip()})[-100:]
        self.data["flex_opted_out_spans"] = _prune_spans(opted_out_spans)
        if happy_hour_codes is not None:
            self.data["flex_happy_hour_codes"] = sorted(
                {str(c) for c in happy_hour_codes if str(c).strip()}
            )[-100:]
        if happy_hour_spans is not None:
            self.data["flex_happy_hour_spans"] = _prune_spans(happy_hour_spans)


    def get_health_alerts_state(self) -> dict[str, Any]:
        """Return persisted Proactive Health Alerts debounce & episode state."""
        raw = self.data.get("health_alerts_state")
        if not isinstance(raw, dict):
            raw = {}
            self.data["health_alerts_state"] = raw
        if not isinstance(raw.get("active_episodes"), dict):
            raw["active_episodes"] = {}
        raw.setdefault("offline_since_iso", None)
        raw.setdefault("last_overnight_checked_date", "")
        raw.setdefault("last_pv_checked_slot", "")
        return raw

    def get_capacity_tariff_state(self) -> dict[str, Any]:
        """Return persisted Monthly Capacity-Tariff rolling interval & peaks state."""
        raw = self.data.get("capacity_tariff_state")
        if not isinstance(raw, dict):
            raw = {}
            self.data["capacity_tariff_state"] = raw
        if not isinstance(raw.get("daily_peaks_kw"), dict):
            raw["daily_peaks_kw"] = {}
        raw.setdefault("month_key", "")
        raw.setdefault("interval_key", "")
        raw.setdefault("interval_import_kwh", 0.0)
        raw.setdefault("last_sample_iso", None)
        raw.setdefault("last_import_kw", 0.0)
        return raw

    def get_commissioning_scorecards(self) -> dict[str, dict[str, Any]]:
        """Return persisted inverter & EV charger commissioning scorecards."""
        raw = self.data.get("commissioning_scorecard")
        if not isinstance(raw, dict):
            raw = {}
            self.data["commissioning_scorecard"] = raw
        return raw

    def save_commissioning_scorecard(
        self, domain: str, scorecard: dict[str, Any]
    ) -> dict[str, Any]:
        """Store a commissioning scorecard for 'inverter' or 'ev_charger' in memory."""
        cards = self.get_commissioning_scorecards()
        cards[str(domain)] = dict(scorecard)
        return cards[str(domain)]
