"""Central DataUpdateCoordinator and orchestration hub for GridIQ."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .adapters.registry import (
    get_active_capabilities,
    resolve_charger_adapter,
    resolve_inverter_adapter,
)
from .adapters.tariffs import (
    DEFAULT_ACTIVE_TARIFF_PAIRING,
    DEFAULT_COMPARE_TARIFF_PAIRINGS,
    TARIFF_PAIRING_MAP,
    get_pairing,
)
from .adapters.tariffs.kraken_fetcher import async_refresh_tariff_cache
from .const import (
    CONF_GRID_OUTAGE_SENSOR,
    CONF_ENABLE_SOLAR_PV,
    CONF_ENABLE_INVERTER_BATTERY,
    DEFAULT_COUPLED_MAX_BOOST_C,
    DEFAULT_COUPLED_MAX_COAST_C,
    DEFAULT_COUPLED_MIN_SAVING_GBP,
    DEFAULT_COUPLED_ADAPTIVE_SEARCH,
    DEFAULT_COUPLED_THERMAL_EXECUTE,
    DEFAULT_DHW_SMART_SLOT_BOOST,
    DEFAULT_DIVERTER_CHEAP_BOOST_MODE,
    DEFAULT_THERMAL_PREHEAT_ENABLED,
    OFFGRID_SCENE_HOME,
    OFFGRID_SCENE_CAMPERVAN,
    OFFGRID_SCENE_BOAT,
    MARKET_REGION_OFFGRID,
    DEFAULT_OFFGRID_VISUAL_SCENE,
    DEFAULT_GEN_RATED_KW,
    CONF_OFFGRID_VISUAL_SCENE,
    CONF_GEN_RATED_KW,
    MARKET_REGION_EU,
    DEFAULT_MARKET_REGION,
    CONF_MARKET_REGION,
    CONF_ACTIVE_TARIFF_PAIRING,
    CONF_EXPORT_RATE_SENSOR,
    CONF_IMPORT_RATE_SENSOR,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_COMPARE_TARIFF_PAIRINGS,
    CONF_DIVERTER_POWER,
    CONF_ENABLE_AGILE_FORECAST,
    CONF_ENABLE_EV,
    CONF_ENABLE_HEAT_PUMP,
    CONF_ENABLE_OFF_GRID_IDLE,
    CONF_EV1_PLUGGED_ENTITY,
    CONF_EV1_SOC_ENTITY,
    CONF_EV1_TRACKER_ENTITY,
    CONF_EV2_PLUGGED_ENTITY,
    CONF_EV2_SOC_ENTITY,
    CONF_EV2_TRACKER_ENTITY,
    CONF_EV_CHARGE_SWITCH_ENTITY,
    CONF_EV_DISPLAY_CONTROL_SENSOR,
    CONF_EV_POWER,
    CONF_EV_STATUS_ENTITY,
    CONF_AXLE_EVENT_ENTITY,
    CONF_ENABLE_AXLE_VPP,
    CONF_ENABLE_FLEX_NOTIFICATIONS,
    CONF_ENABLE_HEALTH_ALERTS,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_OCTOPLUS_POINTS_ENTITY,
    CONF_POWER_DOWN_CALENDAR,
    DEFAULT_ENABLE_FLEX_NOTIFICATIONS,
    DEFAULT_ENABLE_HEALTH_ALERTS,
    DEFAULT_HEALTH_ALERTS_ENABLED,
    DEFAULT_FLEX_AUTO_JOIN_OCTOPLUS,
    DEFAULT_FLEX_EVENT_NOTIFICATIONS,
    DEFAULT_FLEX_EXPORT_BONUS_P,
    CONF_GRID_EXPORT_DAILY,
    CONF_GRID_EXPORT_POWER,
    CONF_GRID_IMPORT_DAILY,
    CONF_GRID_IMPORT_POWER,
    CONF_GRID_POWER,
    CONF_GRID_POWER_L1,
    CONF_GRID_POWER_L2,
    CONF_GRID_POWER_L3,
    CONF_DHW_CYLINDER_TEMP,
    CONF_HEAT_PUMP_POWER,
    CONF_HEATPUMP_MODEL,
    CONF_HP_CONTROL_MODE,
    HP_CONTROL_MODE_ACTIVE,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_HOME_POWER,
    CONF_HP_FLOW_TEMP,
    CONF_HP_THERMAL_POWER,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_SMART_SLOT_SENSOR,
    CONF_OFFPEAK_SCHEDULE,
    CONF_PHASE_L1,
    CONF_PHASE_L2,
    CONF_PHASE_L3,
    CONF_PHASE_MODE,
    CONF_PV_DAILY,
    CONF_PV_POWER,
    CONF_SOLCAST_POLL_INTERVAL,
    CONF_SOLCAST_TODAY,
    CONF_STANDING_CHARGE_SENSOR,
    CONF_TARIFF_REGION,
    DEFAULT_ARBITRAGE_MARGIN_PCT,
    CONTROL_SCOPE_CHARGE_ONLY,
    CONTROL_SCOPE_OPTIONS,
    DEFAULT_BATTERY_PREHEAT_ENABLED,
    DEFAULT_BATTERY_PREHEAT_LEAD_MIN,
    DEFAULT_BATTERY_PREHEAT_TARGET_C,
    DEFAULT_BATTERY_SIZE_KWH,
    DEFAULT_CONTROL_SCOPE,
    DEFAULT_BATTERY_WEAR_COST_GBP,
    DEFAULT_DAMPING_DELTA_SCALE,
    DEFAULT_DAMPING_HISTORY_DAYS,
    DEFAULT_DESIGN_HTC,
    DEFAULT_DHW_SETPOINT,
    DEFAULT_DHW_VOLUME_L,
    DEFAULT_ENABLE_AGILE_FORECAST,
    DEFAULT_EV_BOOST_AMPS,
    DEFAULT_EV_SOLAR_BUFFER_SOC,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_FLAT_EXPORT_GBP,
    DEFAULT_HEATING_CURVE,
    DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
    DEFAULT_HEATPUMP_MODEL,
    CONF_INVERTER_OFFGRID_LIMIT_KW,
    CONF_INVERTER_PASSTHROUGH_AMPS,
    CONF_MAIN_FUSE_AMPS,
    CONF_PHASE_ASSIST_ALERTS,
    CONF_PHASE_ASSIST_MARGIN_PCT,
    DEFAULT_IDLE_EXPORT_BUFFER_W,
    DEFAULT_INVERTER_OFFGRID_LIMIT_KW,
    DEFAULT_INVERTER_PASSTHROUGH_AMPS,
    DEFAULT_MAIN_FUSE_AMPS,
    DEFAULT_PHASE_ASSIST_ALERTS,
    DEFAULT_PHASE_ASSIST_MARGIN_PCT,
    DEFAULT_LOAD_DRIFT_CAP_PCT,
    DEFAULT_LOAD_FORECAST_SCALING_PCT,
    DEFAULT_INVERTER_EFF,
    DEFAULT_MANUAL_RATE_OVERRIDE,
    DEFAULT_MAX_CHARGE_RATE_KW,
    DEFAULT_MAX_EXPORT_RATE_KW,
    DEFAULT_MAX_GRID_CHARGE_SOC,
    DEFAULT_MIN_TARGET_SOC,
    DEFAULT_OFFPEAK_BUY_GBP,
    DEFAULT_OFFPEAK_CHARGE_MODE,
    CONF_START_IN_SHADOW_MODE,
    DEFAULT_SHADOW_MODE,
    DEFAULT_PEAK_BUY_GBP,
    DEFAULT_ROUND_TRIP_EFF,
    DEFAULT_DAILY_AUTO_OPTIMIZE_STRATEGY,
    DEFAULT_SMART_LOAD_FORECASTER,
    DEFAULT_STRATEGY_APPETITE_PCT,
    DEFAULT_SOLAR_FORECAST_ESTIMATE,
    DEFAULT_STANDING_CHARGE_GBP,
    DEFAULT_SUMMER_CUTOFF,
    DEFAULT_TARGET_TEMP_COOLING,
    DEFAULT_TARGET_TEMP_DAY,
    DEFAULT_TARGET_TEMP_OFFPEAK,
    DEFAULT_TARIFF_REGION,
    DEFAULT_WEEKLY_BALANCE_ENABLED,
    DOMAIN,
    INVERTER_BACKEND_SIGENERGY,
    INVERTER_BACKEND_SUNSYNK,
    INVERTER_BACKEND_SOLAREDGE,
    INVERTER_BACKEND_LUXPOWER,
    INVERTER_BACKEND_GIVENERGY,
    INVERTER_BACKEND_DEYE,
    CONF_SUNSYNK_MAX_SELL_POWER_ENTITY,
    EV_MODES,
    PHASE_THREE,
    ROOM_MOD_MODES,
    SOLCAST_POLL_2H_DAYLIGHT,
    SOLCAST_POLL_30M,
    SOLCAST_POLL_4H_DAYLIGHT,
    SOLCAST_POLL_DISABLED,
    SOLCAST_POLL_HOURLY_30,
    SOLCAST_POLL_HOURLY_DAYLIGHT,
    VERSION,
)
from .engines.conflict_monitor import AdapterConflictMonitor
from .engines.heatpump_profiles import get_heatpump_profile
from .engines.helpers import get_offpeak_windows, normalize_hhmm
from .engines.inverter_adapter import (
    get_inverter_backend,
    read_charger_telemetry,
    read_inverter_telemetry,
)
from .currency import CurrencySpec, resolve_currency_spec
from .storage import GridIQStorage

_LOGGER = logging.getLogger(__name__)

_PHASE_OVERLOAD_TRIGGER_KW = 7.0
_PHASE_OVERLOAD_CLEAR_KW = 5.5
_PHASE_DISPATCH_THROTTLE_S = 30.0
_BILLING_POWER_PUSH_THROTTLE_S = 60.0
_DRIFT_REPLAN_COOLDOWN_S = 900.0
_RATE_ARRIVAL_DEBOUNCE_S = 10.0


def _extract_tomorrow_rates_signature(
    state_obj: State | None,
) -> tuple[str, int, float] | None:
    """Fingerprint tomorrow's Agile/account slots so routine rollovers do not trigger replans."""
    if state_obj is None:
        return None
    attrs = state_obj.attributes or {}
    raw = attrs.get("rates") or attrs.get("all_rates") or attrs.get("results") or attrs.get("data")
    if not isinstance(raw, list) or not raw:
        return None

    tomorrow_date = (dt_util.now() + datetime.timedelta(days=1)).date()
    count = 0
    val_sum = 0.0

    for item in raw:
        if not isinstance(item, dict):
            continue
        start_str = item.get("start") or item.get("valid_from") or item.get("from")
        raw_val = item.get("value_inc_vat")
        if raw_val is None:
            raw_val = item.get("value")
        if raw_val is None:
            raw_val = item.get("rate")
        if not start_str or raw_val is None:
            continue
        dt_obj = dt_util.parse_datetime(str(start_str))
        if dt_obj is None:
            continue
        local_dt = dt_util.as_local(dt_obj) if dt_obj.tzinfo else dt_obj
        if local_dt.date() == tomorrow_date:
            try:
                val_sum += float(raw_val)
                count += 1
            except (ValueError, TypeError):
                continue

    if count < 12:
        return None
    return (tomorrow_date.isoformat(), count, round(val_sum, 4))


class GridIQCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates telemetry, forecasting engines, and inverter/heat-pump/EV dispatch."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        storage: GridIQStorage,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=None,
        )
        self.entry = entry
        self.storage = storage
        self._unsubs: list[Callable[[], None]] = []
        self._post_connect_unsub: Callable[[], None] | None = None
        self._rate_arrival_unsub: Callable[[], None] | None = None
        self._cal_deadline_unsub: Callable[[], None] | None = None
        self._dispatch_lock = asyncio.Lock()
        self._billing_lock = asyncio.Lock()
        self._sim_lock = asyncio.Lock()
        self._tariff_lock = asyncio.Lock()
        self._ev_lock = asyncio.Lock()
        self._billing_rates_cache: Any = None
        self._overload_guard_active: bool = False
        self._islanded_ev_reconnect_requested: bool = False
        self._last_phase_dispatch_ts: datetime.datetime | None = None
        self._last_sigen_export_refresh_ts: datetime.datetime | None = None
        self._last_sigen_export_load_kw: float | None = None
        self._last_drift_replan_ts: datetime.datetime | None = None
        self._soc_cold_start_sync_pending: bool = False
        self._seen_tomorrow_rate_sigs: dict[str, tuple[str, int, float]] = {}

        # Sync PhaseAssist settings saved in Config/Options Flow into persisted dashboard controls
        # whenever Options Flow holds a new value (prevents HA RestoreEntity from clobbering Options Flow).
        self._sync_config_backed_controls()

        # Restore persisted Stop / Safe Park state so restarts never overwrite manual overrides
        persisted_dispatch = self.storage.get_dispatch_state()
        self._kill_switch_parked: bool = bool(
            persisted_dispatch.get("kill_switch_parked", False)
        )
        self._manual_override_note: str = str(
            persisted_dispatch.get("manual_override_note", "") or ""
        )
        init_dispatcher_enable = (
            bool(persisted_dispatch.get("dispatcher_enable", True))
            if persisted_dispatch.get("persisted")
            else True
        )
        init_ess_mode = (
            str(persisted_dispatch.get("ess_mode") or "Auto")
            if persisted_dispatch.get("persisted")
            else "Auto"
        )
        if not init_dispatcher_enable:
            init_ess_mode = "Stop"

        persisted_cal = self.storage.get_calibration_test()
        init_cal_active = bool(persisted_cal.get("active", False))

        # EV engine runtime timers/flags
        self._ev_last_tick_ts: datetime.datetime | None = None
        self._ev_connected_since_ts: datetime.datetime | None = None
        self._ev_last_current_write_ts: datetime.datetime | None = None
        self._ev_solar_low_since_ts: datetime.datetime | None = None
        self._ev_overload_paused_ts: datetime.datetime | None = None
        self._ev_smart_tariff_paused_for_solar: bool = False
        self._ev_last_power_active: bool = False
        self._ev_last_power_kw: float = 0.0
        self._ev_last_power_dispatch_ts: datetime.datetime | None = None
        self._controls_migration_dirty: bool = False
        self._commissioning_active: bool = False
        self._commissioning_grace_until: float = 0.0
        self._commissioning_session: dict[str, Any] | None = None

        # Shared Free Energy session grid-import baseline (covers house battery + EV together)
        self._free_session_key: str | None = None
        self._free_session_start_import_kwh: float = 0.0

        stored_htc = float(self.storage.data.get("home_htc", DEFAULT_DESIGN_HTC))
        stored_design_htc = float(self.storage.data.get("design_htc", stored_htc))
        stored_tau = float(self.storage.data.get("home_tau", 94.0))
        stored_gamma = float(
            self.storage.data.get(
                "solar_gain_gamma",
                self.storage.data.get("solar_gain_coeff", 330.0),
            )
        )

        merged_cfg = {**self.entry.data, **self.entry.options}
        init_hp_model = str(merged_cfg.get(CONF_HEATPUMP_MODEL, DEFAULT_HEATPUMP_MODEL))
        hp_profile = get_heatpump_profile(init_hp_model)
        init_pairing = get_pairing(
            str(merged_cfg.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
        )

        # Restore persisted daily grid import/export & PV energy counters if from today
        today_str = dt_util.now().strftime("%Y-%m-%d")
        if self.storage.data.get("grid_energy_date") == today_str:
            init_grid_imp_kwh = float(self.storage.data.get("today_grid_import_kwh", 0.0))
            init_grid_exp_kwh = float(self.storage.data.get("today_grid_export_kwh", 0.0))
        else:
            self.storage.data["grid_energy_date"] = today_str
            self.storage.data["today_grid_import_kwh"] = 0.0
            self.storage.data["today_grid_export_kwh"] = 0.0
            init_grid_imp_kwh = 0.0
            init_grid_exp_kwh = 0.0

        pv_tracker = self.storage.data.get("today_pv_tracker")
        if isinstance(pv_tracker, dict) and pv_tracker.get("date") == today_str:
            init_pv_today_kwh = float(pv_tracker.get("accumulated_kwh") or 0.0)
        else:
            init_pv_today_kwh = 0.0

        if self.storage.data.get("battery_energy_date") == today_str:
            init_batt_chg_kwh = float(self.storage.data.get("today_battery_charge_kwh", 0.0))
            init_batt_dis_kwh = float(self.storage.data.get("today_battery_discharge_kwh", 0.0))
        else:
            self.storage.data["battery_energy_date"] = today_str
            self.storage.data["today_battery_charge_kwh"] = 0.0
            self.storage.data["today_battery_discharge_kwh"] = 0.0
            init_batt_chg_kwh = 0.0
            init_batt_dis_kwh = 0.0

        if self.storage.data.get("home_energy_date") == today_str:
            init_gross_home_kwh = float(self.storage.data.get("today_gross_home_kwh", 0.0))
        else:
            self.storage.data["home_energy_date"] = today_str
            self.storage.data["today_gross_home_kwh"] = 0.0
            init_gross_home_kwh = 0.0

        # Live values of native switch, number, and select controls
        self.controls: dict[str, Any] = {
            "dispatcher_enable": init_dispatcher_enable,
            "shadow_mode": bool(
                self.storage.get_persisted_control("shadow_mode")
                if self.storage.has_persisted_control("shadow_mode")
                else bool(merged_cfg.get(CONF_START_IN_SHADOW_MODE, DEFAULT_SHADOW_MODE))
            ),
            "ess_mode": init_ess_mode,
            "control_scope": (
                str(self.storage.get_persisted_control("control_scope"))
                if self.storage.has_persisted_control("control_scope")
                and str(self.storage.get_persisted_control("control_scope")) in CONTROL_SCOPE_OPTIONS
                else DEFAULT_CONTROL_SCOPE
            ),
            "off_grid_idle_enable": bool(
                resolve_inverter_adapter(merged_cfg).capabilities.supports_island_mode
                and merged_cfg.get(CONF_ENABLE_OFF_GRID_IDLE, False)
            ),
            "peak_arbitrage_topup": False,
            "gentle_offpeak_charging": True,
            "offpeak_charge_mode": DEFAULT_OFFPEAK_CHARGE_MODE,
            "weekly_balance_enabled": DEFAULT_WEEKLY_BALANCE_ENABLED,
            "manual_rate_override": DEFAULT_MANUAL_RATE_OVERRIDE,
            "apply_learned_battery": False,
            "battery_preheat_enable": DEFAULT_BATTERY_PREHEAT_ENABLED,
            "battery_preheat_target_temp": DEFAULT_BATTERY_PREHEAT_TARGET_C,
            "battery_preheat_lead_min": DEFAULT_BATTERY_PREHEAT_LEAD_MIN,
            "smart_load_forecaster": DEFAULT_SMART_LOAD_FORECASTER,
            "load_forecast_scaling": DEFAULT_LOAD_FORECAST_SCALING_PCT,
            "load_drift_cap": DEFAULT_LOAD_DRIFT_CAP_PCT,
            "daily_auto_optimize_strategy": DEFAULT_DAILY_AUTO_OPTIMIZE_STRATEGY,
            "strategy_appetite_pct": DEFAULT_STRATEGY_APPETITE_PCT,
            "flex_auto_join_octoplus": DEFAULT_FLEX_AUTO_JOIN_OCTOPLUS,
            "flex_event_notifications": bool(
                self.storage.get_persisted_control("flex_event_notifications")
                if self.storage.has_persisted_control("flex_event_notifications")
                else DEFAULT_FLEX_EVENT_NOTIFICATIONS
            ),
            "health_alerts_enabled": bool(
                self.storage.get_persisted_control("health_alerts_enabled")
                if self.storage.has_persisted_control("health_alerts_enabled")
                else DEFAULT_HEALTH_ALERTS_ENABLED
            ),
            "flex_export_bonus_p": DEFAULT_FLEX_EXPORT_BONUS_P,
            "hp_quarantine": True,
            "mpc_master_switch": bool(
                self.storage.get_persisted_control("mpc_master_switch")
                if self.storage.has_persisted_control("mpc_master_switch")
                else (
                    str({**entry.data, **entry.options}.get(CONF_HP_CONTROL_MODE, "")).strip().lower()
                    == HP_CONTROL_MODE_ACTIVE
                )
            ),
            "thermal_preheat_enabled": DEFAULT_THERMAL_PREHEAT_ENABLED,
            "coupled_thermal_execute": bool(
                self.storage.get_persisted_control("coupled_thermal_execute")
                if self.storage.has_persisted_control("coupled_thermal_execute")
                else DEFAULT_COUPLED_THERMAL_EXECUTE
            ),
            "coupled_adaptive_search": bool(
                self.storage.get_persisted_control("coupled_adaptive_search")
                if self.storage.has_persisted_control("coupled_adaptive_search")
                else DEFAULT_COUPLED_ADAPTIVE_SEARCH
            ),
            "dhw_smart_slot_boost": bool(
                self.storage.get_persisted_control("dhw_smart_slot_boost")
                if self.storage.has_persisted_control("dhw_smart_slot_boost")
                else DEFAULT_DHW_SMART_SLOT_BOOST
            ),
            "diverter_cheap_boost_mode": str(
                self.storage.get_persisted_control("diverter_cheap_boost_mode")
                if self.storage.has_persisted_control("diverter_cheap_boost_mode")
                else DEFAULT_DIVERTER_CHEAP_BOOST_MODE
            ),
            "coupled_max_boost_c": float(
                self.storage.get_persisted_control("coupled_max_boost_c")
                if self.storage.has_persisted_control("coupled_max_boost_c")
                else DEFAULT_COUPLED_MAX_BOOST_C
            ),
            "coupled_max_coast_c": float(
                self.storage.get_persisted_control("coupled_max_coast_c")
                if self.storage.has_persisted_control("coupled_max_coast_c")
                else DEFAULT_COUPLED_MAX_COAST_C
            ),
            "coupled_min_saving_gbp": float(
                self.storage.get_persisted_control("coupled_min_saving_gbp")
                if self.storage.has_persisted_control("coupled_min_saving_gbp")
                else DEFAULT_COUPLED_MIN_SAVING_GBP
            ),
            "dhw_auto_schedule": True,
            "solar_cal_armed": True,
            "decay_cal_armed": False,
            "cal_test_active": init_cal_active,
            "damping_write_enable": False,
            # EV Controls
            "ev_automation_enable": True,
            "ev_display_control": True,
            "ev_allow_smart_tariff_solar": True,
            "ev_pause_supplier_for_export": False,
            "ev_mode": EV_MODES[0],
            "ev_vehicle_override": "Auto-Detect",
            "ev_boost_amps": float(DEFAULT_EV_BOOST_AMPS),
            "ev_solar_buffer_soc": DEFAULT_EV_SOLAR_BUFFER_SOC,
            "ev1_target_soc": DEFAULT_EV_TARGET_SOC,
            "ev2_target_soc": DEFAULT_EV_TARGET_SOC,
            # Core Selects & Numbers
            "tariff_strategy": init_pairing.label,
            "active_tariff_pairing_override": None,
            "solar_forecast_estimate": "Auto (Risk-Blended)" if (str({**entry.data, **entry.options}.get(CONF_MARKET_REGION) or "").strip().lower() == MARKET_REGION_OFFGRID) else DEFAULT_SOLAR_FORECAST_ESTIMATE,
            "inverter_grid_mode": "3 - On",
            "battery_min_soc": "10%",
            "heatpump_model": hp_profile.name,
            "hp_room_mod": ROOM_MOD_MODES[0],
            "hp_dhw_schedule": "Auto (Optimizer)",
            "diverter_boost_target": "Heater 1",
            "battery_capacity": DEFAULT_BATTERY_SIZE_KWH,
            "min_target_soc": DEFAULT_MIN_TARGET_SOC,
            "max_grid_charge_soc": DEFAULT_MAX_GRID_CHARGE_SOC,
            "max_charge_rate": DEFAULT_MAX_CHARGE_RATE_KW,
            "max_export_rate": DEFAULT_MAX_EXPORT_RATE_KW,
            "free_energy_cap": 0.0,
            "idle_export_buffer": DEFAULT_IDLE_EXPORT_BUFFER_W,
            "main_fuse_amps": float(self.config.get(CONF_MAIN_FUSE_AMPS, DEFAULT_MAIN_FUSE_AMPS) or 0.0),
            "phase_assist_margin_pct": float(self.config.get(CONF_PHASE_ASSIST_MARGIN_PCT, DEFAULT_PHASE_ASSIST_MARGIN_PCT) or DEFAULT_PHASE_ASSIST_MARGIN_PCT),
            "inverter_passthrough_amps": float(self.config.get(CONF_INVERTER_PASSTHROUGH_AMPS, DEFAULT_INVERTER_PASSTHROUGH_AMPS) or 0.0),
            "inverter_offgrid_limit_kw": float(self.config.get(CONF_INVERTER_OFFGRID_LIMIT_KW, DEFAULT_INVERTER_OFFGRID_LIMIT_KW) or DEFAULT_INVERTER_OFFGRID_LIMIT_KW),
            "phase_assist_alerts": bool(self.config.get(CONF_PHASE_ASSIST_ALERTS, DEFAULT_PHASE_ASSIST_ALERTS)),
            "peak_buy_price": DEFAULT_PEAK_BUY_GBP,
            "offpeak_buy_price": DEFAULT_OFFPEAK_BUY_GBP,
            "flat_export_price": DEFAULT_FLAT_EXPORT_GBP,
            "standing_charge": DEFAULT_STANDING_CHARGE_GBP,
            "arbitrage_margin": DEFAULT_ARBITRAGE_MARGIN_PCT,
            "battery_wear_cost": DEFAULT_BATTERY_WEAR_COST_GBP,
            "high_soc_dwell_penalty": DEFAULT_HIGH_SOC_DWELL_PENALTY_P,
            "inverter_efficiency": DEFAULT_INVERTER_EFF,
            "round_trip_efficiency": DEFAULT_ROUND_TRIP_EFF,
            "damping_history": float(DEFAULT_DAMPING_HISTORY_DAYS),
            "damping_delta_scale": DEFAULT_DAMPING_DELTA_SCALE,
            "target_temp_offpeak": DEFAULT_TARGET_TEMP_OFFPEAK,
            "target_temp_day": DEFAULT_TARGET_TEMP_DAY,
            "target_temp_cooling": DEFAULT_TARGET_TEMP_COOLING,
            "target_flow_cooling": 15.0,
            "hp_heating_curve": DEFAULT_HEATING_CURVE,
            "hp_summer_cutoff": DEFAULT_SUMMER_CUTOFF,
            "hp_max_output": hp_profile.max_output_kw,
            "hp_min_elec": hp_profile.min_elec_w,
            "hp_standby_power": hp_profile.standby_w,
            "solar_cal_alpha": 0.50,
            "dhw_setpoint": DEFAULT_DHW_SETPOINT,
            "dhw_volume": DEFAULT_DHW_VOLUME_L,
            "design_htc": stored_design_htc,
            "design_heat_loss": 8.0,
        }

        # State tracking for hourly usage & built-in grid/PV energy & billing integration
        self._last_usage_hour: int = -1
        self._usage_hour_accum_kwh: float = 0.0
        self._last_usage_sample_ts: datetime.datetime | None = None
        self._last_grid_energy_ts: datetime.datetime | None = None
        self._last_grid_energy_kw: float | None = None
        self._last_batt_energy_ts: datetime.datetime | None = None
        self._last_batt_energy_kw: float | None = None
        self._last_home_energy_ts: datetime.datetime | None = None
        self._last_home_energy_kw: float | None = None
        self._last_pv_energy_ts: datetime.datetime | None = None
        self._last_pv_energy_kw: float | None = None
        self._last_billing_power_ts: datetime.datetime | None = None
        self._last_billing_power_kw: float | None = None
        self._last_billing_push_ts: datetime.datetime | None = None
        self._last_billing_import_rate: float | None = None
        self._last_billing_import_mode: str = "Peak"
        self._last_billing_export_rate: float | None = None

        stored_damping_factors = (
            self.storage.data.get("solar_damping_factors")
            if self.storage.data.get("solar_damping_factors") is not None
            else self.storage.data.get("damping_factors")
        )
        stored_damping_deltas = (
            self.storage.data.get("solar_damping_deltas")
            if self.storage.data.get("solar_damping_deltas") is not None
            else self.storage.data.get("damping_deltas")
        )

        batt_learn = self.storage.data.get("battery_learning", {})
        init_learned_cap = (
            round(float(batt_learn["learned_capacity_kwh"]), 2)
            if isinstance(batt_learn, dict) and batt_learn.get("learned_capacity_kwh") is not None
            else None
        )
        init_learned_rte = (
            round(float(batt_learn["learned_rte"]) * 100.0, 1)
            if isinstance(batt_learn, dict) and batt_learn.get("learned_rte") is not None
            else None
        )

        # Calculated outputs exposed to sensor.py & WebSocket endpoints
        self.data: dict[str, Any] = {
            "hardware_capabilities": get_active_capabilities(hass, self.config),
            "adapter_health": {
                "active_count": 0,
                "ev_active_count": 0,
                "thermal_active_count": 0,
                "total_24h_count": 0,
                "watched_count": 0,
                "active_warnings": [],
                "latest_event_ts": 0,
            },
            "tariff_comparisons": {},
            "active_tariff_rates": None,
            "target_export_kw": 0.0,
            "target_export_attrs": {"debug_status": "Initializing"},
            "inverter_dispatch_command": "0",
            "inverter_dispatch_attrs": {},
            "grid_switch_debug": (
                "Off-Grid (Solar + Battery)"
                if str(self.config.get(CONF_MARKET_REGION, DEFAULT_MARKET_REGION)).strip().lower() == MARKET_REGION_OFFGRID
                else "On-Grid (Connected)"
            ),
            "phase_assist_status": "Standby (Off)",
            "phase_assist_attrs": {},
            "smart_loads_status": "Not Configured",
            "smart_loads_attrs": {},
            "latest_decision_event": (self.storage.prune_decision_timeline()[:1] or [None])[0],
            "grid_switch_debug_attrs": {},
            "grid_outage_active": False,
            "grid_outage": {},
            "overnight_target_soc": 95.0,
            "overnight_target_attrs": {},
            "is_arbitrage_profitable": False,
            "simulator_state": "Pending",
            "simulator_attrs": {},
            "soc_forecast_pct": 50.0,
            "soc_forecast_attrs": {},
            "adaptivedamping_status": "Ready" if self.solcast_enabled else "Disabled",
            "adaptivedamping_attrs": {
                "factors": list(stored_damping_factors) if stored_damping_factors else [1.0] * 24,
                "deltas": list(stored_damping_deltas) if stored_damping_deltas else [0.0] * 24,
                "today_pv_kwh": round(init_pv_today_kwh, 3),
            },
            "daily_usage_today_kwh": 0.0,
            "daily_usage_attrs": {
                "hourly_values": list(self.storage.data.get("today_hourly_usage", [0.0] * 24)),
                "rolling_profile": list(self.storage.data.get("hourly_load_profile", [1.0] * 24)),
            },
            "total_home_power_kw": 0.0,
            "total_grid_power_kw": 0.0,
            "battery_power_ha_kw": 0.0,
            "solar_pv_power_kw": 0.0,
            "daily_grid_import_kwh": round(init_grid_imp_kwh, 3),
            "daily_grid_export_kwh": round(init_grid_exp_kwh, 3),
            "daily_pv_today_kwh": round(init_pv_today_kwh, 3),
            "daily_battery_charge_kwh": round(init_batt_chg_kwh, 3),
            "daily_battery_discharge_kwh": round(init_batt_dis_kwh, 3),
            "daily_home_consumption_kwh": round(init_gross_home_kwh, 3),
            "yesterday_score_pct": None,
            "yesterday_score_attrs": {},
            "verified_30d_savings_gbp": 0.0,
            "verified_30d_savings_attrs": {},
            "savings_ledger": None,
            "commissioning": None,
            "learned_battery_capacity_kwh": init_learned_cap,
            "learned_battery_capacity_attrs": {
                "samples_count": int(batt_learn.get("capacity_samples_count", 0))
                if isinstance(batt_learn, dict)
                else 0,
                "nominal_capacity_kwh": DEFAULT_BATTERY_SIZE_KWH,
                "applied_to_planner": False,
                "recent_runs": list(batt_learn.get("capacity_runs", []))[-10:]
                if isinstance(batt_learn, dict)
                else [],
            },
            "learned_battery_rte_pct": init_learned_rte,
            "learned_battery_rte_attrs": {
                "samples_count": int(batt_learn.get("rte_samples_count", 0))
                if isinstance(batt_learn, dict)
                else 0,
                "nominal_rte_pct": round((DEFAULT_INVERTER_EFF ** 2) * DEFAULT_ROUND_TRIP_EFF * 100.0, 1),
                "nominal_dc_rte_pct": round(DEFAULT_ROUND_TRIP_EFF * 100.0, 1),
                "nominal_inverter_eff_pct": round(DEFAULT_INVERTER_EFF * 100.0, 1),
                "applied_to_planner": False,
                "recent_runs": list(batt_learn.get("rte_runs", []))[-10:]
                if isinstance(batt_learn, dict)
                else [],
            },
            "active_import_rate_gbp": (
                0.0
                if str(self.config.get(CONF_MARKET_REGION, DEFAULT_MARKET_REGION)).strip().lower() == MARKET_REGION_OFFGRID
                else DEFAULT_PEAK_BUY_GBP
            ),
            "active_import_rate_attrs": {
                "tariff_mode": (
                    "Off-Grid (No Utility Grid)"
                    if str(self.config.get(CONF_MARKET_REGION, DEFAULT_MARKET_REGION)).strip().lower() == MARKET_REGION_OFFGRID
                    else "Initializing"
                ),
            },
            "active_export_rate_gbp": DEFAULT_FLAT_EXPORT_GBP,
            "active_export_rate_attrs": {"export_mode": "Initializing"},
            "daily_electricity_spend_gbp": round(DEFAULT_STANDING_CHARGE_GBP, 2),
            "daily_electricity_spend_attrs": {},
            "daily_electricity_rebate_gbp": 0.0,
            "daily_electricity_rebate_attrs": {},
            "daily_net_electricity_cost_gbp": round(DEFAULT_STANDING_CHARGE_GBP, 2),
            "daily_net_electricity_cost_attrs": {},
            "active_target_temp": DEFAULT_TARGET_TEMP_DAY,
            "active_target_attrs": {"active_mode": "Standard Rate"},
            "predicted_hp_kwh": 0.0,
            "predicted_hp_attrs": {"hourly_data": [], "heatpump_model": hp_profile.name},
            "predicted_hp_offpeak_kwh": 0.0,
            "predicted_hp_peak_kwh": 0.0,
            "home_htc": stored_htc,
            "home_thermal_mass": round((stored_tau * stored_htc) / 1000.0, 2),
            "solar_gain_coeff": stored_gamma,
            "solar_calibrator_status": "Idle",
            "solar_calibrator_attrs": {},
            "dhw_result": "£0.00",
            "dhw_result_attrs": {},
            "ev_status": "Disconnected",
            "ev_status_attrs": {},
            "ev_detected_vehicle": "Disconnected",
            "ev_session_cost_gbp": 0.0,
            "ev_smart_slot_hours": 0.0,
            "active_plan_override": None,
            "shadow_mode": None,
        }
        try:
            from .engines.savings_ledger import publish_ledger_sensor_state
            publish_ledger_sensor_state(self)
        except Exception:
            pass

        # Warn-only adapter conflict & one-way write-verification monitor
        self.conflict_monitor = AdapterConflictMonitor(self)

    def _sync_config_backed_controls(self) -> None:
        """Propagate Options Flow edits for PhaseAssist numbers into persisted_controls cleanly."""
        raw_cfg = {**self.entry.data, **self.entry.options}
        keys = (
            ("main_fuse_amps", CONF_MAIN_FUSE_AMPS),
            ("phase_assist_margin_pct", CONF_PHASE_ASSIST_MARGIN_PCT),
            ("inverter_passthrough_amps", CONF_INVERTER_PASSTHROUGH_AMPS),
            ("inverter_offgrid_limit_kw", CONF_INVERTER_OFFGRID_LIMIT_KW),
        )
        for ctrl_key, conf_key in keys:
            if conf_key not in raw_cfg or raw_cfg[conf_key] is None:
                continue
            try:
                cfg_val = float(raw_cfg[conf_key])
            except (TypeError, ValueError):
                continue
            last_synced = self.storage.get_synced_config_control(ctrl_key)
            if last_synced is None or abs(float(last_synced) - cfg_val) > 1e-6:
                self.storage.set_persisted_control(ctrl_key, cfg_val)
                self.storage.set_synced_config_control(ctrl_key, cfg_val)
                self._controls_migration_dirty = True

    @property
    def config(self) -> dict[str, Any]:
        """Return merged data and options from the config entry plus live tariff pairing override."""
        merged = {**self.entry.data, **self.entry.options}
        controls = getattr(self, "controls", None)
        if isinstance(controls, dict):
            override_pid = controls.get("active_tariff_pairing_override")
            if override_pid and str(override_pid) in TARIFF_PAIRING_MAP:
                merged[CONF_ACTIVE_TARIFF_PAIRING] = str(override_pid)
        return merged

    @property
    def device_info(self) -> DeviceInfo:
        """Return unified DeviceInfo for all GridIQ entities."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.entry_id)},
            name="GridIQ Energy Controller",
            manufacturer="CTRDevelopments",
            model="GridIQ Hub",
            sw_version=VERSION,
        )

    @property
    def inverter_backend(self) -> str:
        """Return active inverter control backend."""
        return get_inverter_backend(self)

    @property
    def supports_island_mode(self) -> bool:
        """Return True if the active inverter adapter supports off-grid islanding."""
        return bool(resolve_inverter_adapter(self.config).capabilities.supports_island_mode)

    @property
    def supports_battery_preheat(self) -> bool:
        """Return True if the active inverter adapter has a native writable battery heating entity."""
        return bool(
            resolve_inverter_adapter(self.config)
            .effective_capabilities(self.config)
            .supports_battery_preheat
        )

    @property
    def supports_display_lock(self) -> bool:
        """Return True if the active EV charger adapter supports touchscreen display lock."""
        return bool(resolve_charger_adapter(self.config).capabilities.supports_display_lock)

    @property
    def is_three_phase(self) -> bool:
        """Return True if configured for three-phase supply."""
        return self.config.get(CONF_PHASE_MODE) == PHASE_THREE

    @property
    def inverter_battery_enabled(self) -> bool:
        """Return True when Home Battery / Inverter control & planning is enabled (default True)."""
        return bool(self.config.get(CONF_ENABLE_INVERTER_BATTERY, True))

    @property
    def solar_pv_enabled(self) -> bool:
        """Return True when Solar PV monitoring/forecasting is enabled (default True)."""
        return bool(self.config.get(CONF_ENABLE_SOLAR_PV, True))

    @property
    def heat_pump_enabled(self) -> bool:
        """Return True if heat pump & thermal modeling module is enabled."""
        return bool(self.config.get(CONF_ENABLE_HEAT_PUMP, False))

    @property
    def tariff_configured(self) -> bool:
        """Return True when an electricity tariff is configured (or inverter/off-grid mode is active)."""
        from .engines.thermal_coopt import is_tariff_configured

        return is_tariff_configured(self)

    @property
    def ev_enabled(self) -> bool:
        """Return True if EV charging & smart tariff coordination module is enabled."""
        return bool(self.config.get(CONF_ENABLE_EV, False))

    @property
    def dual_ev_enabled(self) -> bool:
        """Return True when EV module and a second EV wallbox (Bay 2) are both enabled."""
        if not self.ev_enabled:
            return False
        from .engines.dual_ev import is_dual_ev_enabled

        return is_dual_ev_enabled(self.config)

    @property
    def smart_loads_enabled(self) -> bool:
        """Return True if at least one PhaseAssist Tier 1.5 smart load switch is configured."""
        from .engines.smart_loads import get_configured_smart_loads

        return len(get_configured_smart_loads(self.config)) > 0

    @property
    def is_charge_only_mode(self) -> bool:
        """Return True when Control Scope is set to Charge-Only (No Forced Export)."""
        return str(self.controls.get("control_scope", DEFAULT_CONTROL_SCOPE)) == CONTROL_SCOPE_CHARGE_ONLY

    @property
    def commissioning_active(self) -> bool:
        """Return True while a 2-minute hardware commissioning test is actively controlling hardware."""
        return bool(self._commissioning_active)

    @property
    def market_region(self) -> str:
        """Return active market region ('uk', 'eu', or 'offgrid')."""
        raw = str(self.config.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
        if raw == MARKET_REGION_OFFGRID:
            return MARKET_REGION_OFFGRID
        return MARKET_REGION_EU if raw == MARKET_REGION_EU else DEFAULT_MARKET_REGION

    @property
    def is_offgrid_mode(self) -> bool:
        """Return True when Off-Grid Solar + Generator Mode is active."""
        return self.market_region == MARKET_REGION_OFFGRID

    @property
    def offgrid_visual_scene(self) -> str:
        """Return visual scene for Live card ('home', 'boat', or 'campervan'; grid-tied always 'home')."""
        if not self.is_offgrid_mode:
            return OFFGRID_SCENE_HOME
        raw = str(self.config.get(CONF_OFFGRID_VISUAL_SCENE) or DEFAULT_OFFGRID_VISUAL_SCENE).strip().lower()
        return raw if raw in (OFFGRID_SCENE_HOME, OFFGRID_SCENE_BOAT, OFFGRID_SCENE_CAMPERVAN) else OFFGRID_SCENE_HOME

    @property
    def gen_rated_kw(self) -> float:
        """Return configured generator rated output (kW) in Off-Grid mode."""
        try:
            return max(0.5, min(100.0, float(self.config.get(CONF_GEN_RATED_KW, DEFAULT_GEN_RATED_KW) or DEFAULT_GEN_RATED_KW)))
        except (TypeError, ValueError):
            return DEFAULT_GEN_RATED_KW

    @property
    def is_international(self) -> bool:
        """Return True for European / International installs."""
        if self.is_offgrid_mode:
            return False
        pid = str(self.config.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
        return self.market_region == MARKET_REGION_EU or get_pairing(pid).is_international

    @property
    def currency(self) -> CurrencySpec:
        """Return active CurrencySpec (auto-detected from HA currency or config override)."""
        return resolve_currency_spec(self.hass, self.config)

    @property
    def currency_code(self) -> str:
        return self.currency.code

    @property
    def is_octopus_tariff(self) -> bool:
        """Return True if the active tariff pairing is supplied by Octopus Energy (UK only)."""
        if self.market_region in (MARKET_REGION_EU, MARKET_REGION_OFFGRID):
            return False
        pid = str(self.config.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
        return get_pairing(pid).supplier == "Octopus Energy"

    @property
    def is_edf_tariff(self) -> bool:
        """Return True if the active tariff pairing is supplied by EDF Energy."""
        pid = str(self.config.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
        return get_pairing(pid).supplier == "EDF Energy"

    @property
    def axle_vpp_enabled(self) -> bool:
        """Return True if Axle Energy VPP integration is enabled in config."""
        return bool(self.config.get(CONF_ENABLE_AXLE_VPP, False))

    @property
    def flexibility_enabled(self) -> bool:
        """Return True if Octopus flexibility, EDF Power Perks / Free calendar, or Axle VPP is enabled."""
        if self.is_offgrid_mode:
            return False
        return (
            self.is_octopus_tariff
            or self.axle_vpp_enabled
            or bool(self.get_entity_id(CONF_FREE_ENERGY_CALENDAR))
        )

    @property
    def flex_notifications_configured(self) -> bool:
        """Return True only when Grid Flexibility Event Notifications are explicitly enabled in config."""
        return bool(
            self.config.get(
                CONF_ENABLE_FLEX_NOTIFICATIONS,
                DEFAULT_ENABLE_FLEX_NOTIFICATIONS,
            )
        )

    @property
    def health_alerts_configured(self) -> bool:
        """Return True only when Proactive Health & Anomaly Push Alerts are enabled in config."""
        return bool(
            self.config.get(
                CONF_ENABLE_HEALTH_ALERTS,
                DEFAULT_ENABLE_HEALTH_ALERTS,
            )
        )

    @property
    def solar_adapter(self) -> Any:
        """Return the active solar forecast adapter (Solcast, Open-Meteo, Forecast.Solar, or Generic)."""
        from .adapters.solar import resolve_solar_adapter

        return resolve_solar_adapter(self.config)

    @property
    def solar_forecast_capabilities(self) -> Any:
        """Return capabilities for the active solar forecast provider."""
        return self.solar_adapter.effective_capabilities(self.config)

    @property
    def solar_forecast_enabled(self) -> bool:
        """Return True when any supported solar forecast provider is configured."""
        return bool(self.solar_adapter.is_configured(self.config))

    @property
    def solcast_enabled(self) -> bool:
        """Backwards-compatible alias: True when any solar forecast provider is configured."""
        return self.solar_forecast_enabled

    @property
    def solcast_poll_interval(self) -> str:
        """Return configured Solcast forecast polling schedule."""
        return str(self.config.get(CONF_SOLCAST_POLL_INTERVAL, SOLCAST_POLL_DISABLED))

    def get_free_energy_session_import_kwh(
        self, session_start_dt: datetime.datetime
    ) -> float:
        """Return total grid import kWh (house + EV combined) drawn during active Free Energy session."""
        self._integrate_grid_energy_sample()
        curr_imp = float(self.get_energy_kwh(CONF_GRID_IMPORT_DAILY) or 0.0)
        key = session_start_dt.isoformat()
        if self._free_session_key != key:
            self._free_session_key = key
            self._free_session_start_import_kwh = curr_imp
        if curr_imp < self._free_session_start_import_kwh:
            self._free_session_start_import_kwh = 0.0
        return round(max(0.0, curr_imp - self._free_session_start_import_kwh), 3)

    # -------------------------------------------------------------------------
    # SAFE ENTITY TELEMETRY READERS
    # -------------------------------------------------------------------------
    def get_entity_id(self, conf_key: str) -> str | None:
        """Return mapped entity_id for a config key."""
        val = self.config.get(conf_key)
        return str(val) if val else None

    def get_float_or_none(self, conf_key: str) -> float | None:
        """Safely parse a mapped entity's state as float, returning None if unavailable/invalid."""
        eid = self.get_entity_id(conf_key)
        if not eid:
            return None
        state_obj = self.hass.states.get(eid)
        if state_obj is None or state_obj.state in ("unknown", "unavailable", "", None):
            return None
        try:
            clean = str(state_obj.state).replace("£", "").replace("$", "").replace("€", "").strip()
            return float(clean)
        except (ValueError, TypeError):
            return None

    def get_float(self, conf_key: str, default: float = 0.0) -> float:
        """Safely parse a mapped entity's state as float."""
        val = self.get_float_or_none(conf_key)
        return default if val is None else val

    def _read_single_power_kw(self, conf_key: str, default: float = 0.0) -> float:
        """Read a single mapped power sensor and normalize to kW."""
        eid = self.get_entity_id(conf_key)
        if not eid:
            return default
        state_obj = self.hass.states.get(eid)
        if state_obj is None or state_obj.state in ("unknown", "unavailable", None):
            return default
        try:
            raw = float(str(state_obj.state).strip())
        except (ValueError, TypeError):
            return default
        unit = str(state_obj.attributes.get("unit_of_measurement", "")).strip().lower()
        if unit == "kw":
            return raw
        if unit == "w":
            return raw / 1000.0
        return raw / 1000.0 if abs(raw) > 50.0 else raw

    def get_power_kw(self, conf_key: str, default: float = 0.0) -> float:
        """Read a mapped power sensor in kW via active hardware adapters where applicable."""
        if conf_key in (
            CONF_HOME_POWER,
            CONF_GRID_POWER,
            CONF_BATTERY_POWER,
            CONF_PV_POWER,
        ):
            inv_tel = read_inverter_telemetry(self)
            self.data["total_home_power_kw"] = round(inv_tel.home_power_kw, 3)
            self.data["total_grid_power_kw"] = round(inv_tel.grid_power_kw, 3)
            ha_batt_kw = round(-inv_tel.battery_power_kw, 3)
            self.data["battery_power_ha_kw"] = 0.0 if ha_batt_kw == 0.0 else ha_batt_kw
            self.data["solar_pv_power_kw"] = round(max(0.0, inv_tel.pv_power_kw), 3)
            if conf_key == CONF_HOME_POWER:
                return inv_tel.home_power_kw
            if conf_key == CONF_GRID_POWER:
                return inv_tel.grid_power_kw
            if conf_key == CONF_BATTERY_POWER:
                return inv_tel.battery_power_kw
            if conf_key == CONF_PV_POWER:
                return inv_tel.pv_power_kw

        if conf_key == CONF_EV_POWER:
            return read_charger_telemetry(self).power_kw

        return self._read_single_power_kw(conf_key, default)

    def get_energy_kwh(self, conf_key: str) -> float | None:
        """Read an energy meter in kWh, falling back to GridIQ's native daily integrators."""
        if conf_key == CONF_PV_DAILY:
            return round(self._integrate_pv_energy_sample(), 4)

        eid = self.get_entity_id(conf_key)
        if not eid:
            if conf_key == CONF_GRID_IMPORT_DAILY:
                return round(float(self.data.get("daily_grid_import_kwh", 0.0)), 4)
            if conf_key == CONF_GRID_EXPORT_DAILY:
                return round(float(self.data.get("daily_grid_export_kwh", 0.0)), 4)
            return None

        state_obj = self.hass.states.get(eid)
        if state_obj is None or state_obj.state in ("unknown", "unavailable", None):
            return None
        try:
            raw = float(str(state_obj.state).strip())
        except (ValueError, TypeError):
            return None
        unit = str(state_obj.attributes.get("unit_of_measurement", "")).strip().lower()
        if unit == "wh":
            return raw / 1000.0
        if unit == "mwh":
            return raw * 1000.0
        return raw

    def _integrate_pv_energy_sample(self) -> float:
        """Maintain restart-proof daily solar PV yield in kWh."""
        now = dt_util.now().replace(tzinfo=None)
        date_str = now.strftime("%Y-%m-%d")

        raw_pv: float | None = None
        eid = self.get_entity_id(CONF_PV_DAILY)
        if eid:
            st = self.hass.states.get(eid)
            if st is not None and st.state not in ("unknown", "unavailable", None):
                try:
                    val = float(str(st.state).strip())
                    unit = str(st.attributes.get("unit_of_measurement", "")).strip().lower()
                    if unit == "wh":
                        val /= 1000.0
                    elif unit == "mwh":
                        val *= 1000.0
                    raw_pv = max(0.0, val)
                except (ValueError, TypeError):
                    raw_pv = None

        curr_pv_kw = max(0.0, self.get_power_kw(CONF_PV_POWER, 0.0))
        fallback_delta = 0.0
        if self._last_pv_energy_ts is not None and self._last_pv_energy_kw is not None:
            elapsed_hrs = max(
                0.0, min(0.5, (now - self._last_pv_energy_ts).total_seconds() / 3600.0)
            )
            fallback_delta = 0.5 * (self._last_pv_energy_kw + curr_pv_kw) * elapsed_hrs
        self._last_pv_energy_ts = now
        self._last_pv_energy_kw = curr_pv_kw

        tracker = self.storage.data.get("today_pv_tracker")
        if (
            raw_pv is not None
            and raw_pv <= 0.05
            and isinstance(tracker, dict)
            and tracker.get("date") == date_str
            and float(tracker.get("last_raw_kwh") or 0.0) > 0.2
        ):
            raw_pv = None

        pv_today = self.storage.update_today_pv_kwh(
            date_str,
            hour=now.hour,
            raw_pv_kwh=raw_pv,
            fallback_delta_kwh=fallback_delta,
        )
        self.data["daily_pv_today_kwh"] = pv_today
        damp_attrs = dict(self.data.get("adaptivedamping_attrs", {}))
        damp_attrs["today_pv_kwh"] = pv_today
        self.data["adaptivedamping_attrs"] = damp_attrs
        return pv_today

    def _integrate_grid_energy_sample(self) -> None:
        """Integrate net grid power (+import / -export) into native daily kWh counters."""
        now = dt_util.now().replace(tzinfo=None)
        today_str = now.strftime("%Y-%m-%d")

        if self.storage.data.get("grid_energy_date") != today_str:
            self.storage.data["grid_energy_date"] = today_str
            self.storage.data["today_grid_import_kwh"] = 0.0
            self.storage.data["today_grid_export_kwh"] = 0.0
            self._last_grid_energy_ts = now
            self._last_grid_energy_kw = self.get_power_kw(CONF_GRID_POWER, 0.0)
            self.data["daily_grid_import_kwh"] = 0.0
            self.data["daily_grid_export_kwh"] = 0.0
            return

        curr_kw = self.get_power_kw(CONF_GRID_POWER, 0.0)
        if self._last_grid_energy_ts is None or self._last_grid_energy_kw is None:
            self._last_grid_energy_ts = now
            self._last_grid_energy_kw = curr_kw
            return

        elapsed_hrs = max(
            0.0, min(0.5, (now - self._last_grid_energy_ts).total_seconds() / 3600.0)
        )
        avg_kw = 0.5 * (self._last_grid_energy_kw + curr_kw)
        self._last_grid_energy_ts = now
        self._last_grid_energy_kw = curr_kw

        imp_kwh = float(self.storage.data.get("today_grid_import_kwh", 0.0))
        exp_kwh = float(self.storage.data.get("today_grid_export_kwh", 0.0))
        if avg_kw > 0.0:
            imp_kwh += avg_kw * elapsed_hrs
        elif avg_kw < 0.0:
            exp_kwh += abs(avg_kw) * elapsed_hrs

        self.storage.data["today_grid_import_kwh"] = round(imp_kwh, 5)
        self.storage.data["today_grid_export_kwh"] = round(exp_kwh, 5)
        self.data["daily_grid_import_kwh"] = round(imp_kwh, 3)
        self.data["daily_grid_export_kwh"] = round(exp_kwh, 3)

    def _integrate_battery_energy_sample(self, now: datetime.datetime | None = None) -> None:
        """Integrate battery power (+charging / -discharging) into daily charge & discharge kWh."""
        if now is None:
            now = dt_util.now().replace(tzinfo=None)
        today_str = now.strftime("%Y-%m-%d")
        curr_kw = self.get_power_kw(CONF_BATTERY_POWER, 0.0)

        if self.storage.data.get("battery_energy_date") != today_str:
            self.storage.data["battery_energy_date"] = today_str
            self.storage.data["today_battery_charge_kwh"] = 0.0
            self.storage.data["today_battery_discharge_kwh"] = 0.0
            self._last_batt_energy_ts = now
            self._last_batt_energy_kw = curr_kw
            self.data["daily_battery_charge_kwh"] = 0.0
            self.data["daily_battery_discharge_kwh"] = 0.0
            return

        if self._last_batt_energy_ts is None or self._last_batt_energy_kw is None:
            self._last_batt_energy_ts = now
            self._last_batt_energy_kw = curr_kw
            return

        elapsed_hrs = max(
            0.0, min(0.5, (now - self._last_batt_energy_ts).total_seconds() / 3600.0)
        )
        p0 = float(self._last_batt_energy_kw)
        p1 = float(curr_kw)
        self._last_batt_energy_ts = now
        self._last_batt_energy_kw = p1

        chg_delta = 0.0
        dis_delta = 0.0
        if elapsed_hrs > 0.0:
            if p0 >= 0.0 and p1 >= 0.0:
                chg_delta = 0.5 * (p0 + p1) * elapsed_hrs
            elif p0 <= 0.0 and p1 <= 0.0:
                dis_delta = 0.5 * (abs(p0) + abs(p1)) * elapsed_hrs
            else:
                t_zero = abs(p0) / (abs(p0) + abs(p1))
                if p0 > 0.0:
                    chg_delta = 0.5 * p0 * (elapsed_hrs * t_zero)
                    dis_delta = 0.5 * abs(p1) * (elapsed_hrs * (1.0 - t_zero))
                else:
                    dis_delta = 0.5 * abs(p0) * (elapsed_hrs * t_zero)
                    chg_delta = 0.5 * p1 * (elapsed_hrs * (1.0 - t_zero))

        chg_kwh = float(self.storage.data.get("today_battery_charge_kwh", 0.0)) + chg_delta
        dis_kwh = float(self.storage.data.get("today_battery_discharge_kwh", 0.0)) + dis_delta
        self.storage.data["today_battery_charge_kwh"] = round(chg_kwh, 5)
        self.storage.data["today_battery_discharge_kwh"] = round(dis_kwh, 5)
        self.data["daily_battery_charge_kwh"] = round(chg_kwh, 3)
        self.data["daily_battery_discharge_kwh"] = round(dis_kwh, 3)

    def _integrate_gross_home_energy_sample(self, now: datetime.datetime | None = None) -> None:
        """Integrate whole-home gross demand power into HA Energy Dashboard daily kWh."""
        if now is None:
            now = dt_util.now().replace(tzinfo=None)
        today_str = now.strftime("%Y-%m-%d")
        curr_kw = max(0.0, self.get_power_kw(CONF_HOME_POWER, 0.0))

        if self.storage.data.get("home_energy_date") != today_str:
            self.storage.data["home_energy_date"] = today_str
            self.storage.data["today_gross_home_kwh"] = 0.0
            self._last_home_energy_ts = now
            self._last_home_energy_kw = curr_kw
            self.data["daily_home_consumption_kwh"] = 0.0
            return

        if self._last_home_energy_ts is None or self._last_home_energy_kw is None:
            self._last_home_energy_ts = now
            self._last_home_energy_kw = curr_kw
            return

        elapsed_hrs = max(
            0.0, min(0.5, (now - self._last_home_energy_ts).total_seconds() / 3600.0)
        )
        avg_kw = 0.5 * (float(self._last_home_energy_kw) + curr_kw)
        self._last_home_energy_ts = now
        self._last_home_energy_kw = curr_kw

        home_kwh = float(self.storage.data.get("today_gross_home_kwh", 0.0)) + (avg_kw * elapsed_hrs)
        self.storage.data["today_gross_home_kwh"] = round(home_kwh, 5)
        self.data["daily_home_consumption_kwh"] = round(home_kwh, 3)

    def get_str(self, conf_key: str, default: str = "") -> str:
        """Safely read a mapped entity's state string."""
        eid = self.get_entity_id(conf_key)
        if not eid:
            return default
        state_obj = self.hass.states.get(eid)
        if state_obj is None or state_obj.state in ("unknown", "unavailable", None):
            return default
        return str(state_obj.state)

    def is_on(self, conf_key: str) -> bool:
        """Return True if mapped entity state is 'on'."""
        return self.get_str(conf_key, "off").lower() == "on"

    def get_attr(self, conf_key: str, attr_name: str, default: Any = None) -> Any:
        """Safely read an attribute from a mapped entity."""
        eid = self.get_entity_id(conf_key)
        if not eid:
            return default
        state_obj = self.hass.states.get(eid)
        if state_obj is None:
            return default
        return state_obj.attributes.get(attr_name, default)

    def get_max_phase_kw(self) -> tuple[float, dict[str, float]]:
        """Return peak single-phase load (kW) for both 1-phase and 3-phase homes."""
        inv_tel = read_inverter_telemetry(self)
        if self.is_three_phase:
            if inv_tel.load_phases_kw:
                phases = {
                    ph: round(abs(float(val)), 2)
                    for ph, val in inv_tel.load_phases_kw.items()
                }
                return max(phases.values(), default=0.0), phases
            l1 = abs(self.get_power_kw(CONF_PHASE_L1, 0.0))
            l2 = abs(self.get_power_kw(CONF_PHASE_L2, 0.0))
            l3 = abs(self.get_power_kw(CONF_PHASE_L3, 0.0))
            return max(l1, l2, l3), {"L1": round(l1, 2), "L2": round(l2, 2), "L3": round(l3, 2)}

        total_kw = max(
            abs(inv_tel.home_power_kw),
            abs(inv_tel.grid_power_kw),
        )
        return total_kw, {"L1": round(total_kw, 2)}

    def schedule_post_connect_dispatch(self, delay_sec: float = 45.0) -> None:
        """Schedule a one-shot follow-up dispatch after Off-Grid -> On-Grid sync."""
        if self._post_connect_unsub is not None:
            self._post_connect_unsub()
            self._post_connect_unsub = None

        @callback
        def _fire_followup(_now: datetime.datetime) -> None:
            self._post_connect_unsub = None
            if self.controls.get("dispatcher_enable", True):
                self.hass.async_create_task(self.async_run_dispatcher())

        self._post_connect_unsub = async_call_later(self.hass, delay_sec, _fire_followup)

    def schedule_calibration_deadline(self, delay_sec: float) -> None:
        """Arm a one-shot timer to finish/restore an active thermal calibration test."""
        if self._cal_deadline_unsub is not None:
            self._cal_deadline_unsub()
            self._cal_deadline_unsub = None

        safe_delay = max(1.0, float(delay_sec))

        @callback
        def _fire_deadline(_now: datetime.datetime) -> None:
            self._cal_deadline_unsub = None
            if self.heat_pump_enabled:
                self.hass.async_create_task(self.async_finish_calibration_test())

        self._cal_deadline_unsub = async_call_later(self.hass, safe_delay, _fire_deadline)

    def cancel_calibration_deadline(self) -> None:
        """Cancel any armed calibration completion timer."""
        if self._cal_deadline_unsub is not None:
            self._cal_deadline_unsub()
            self._cal_deadline_unsub = None

    def request_drift_replan(
        self, soc_drift: float, live_soc: float, planned_soc: float
    ) -> bool:
        """Trigger a SoC-drift replan if the 15-minute cooldown has elapsed."""
        now_utc = dt_util.utcnow()
        if self._sim_lock.locked():
            _LOGGER.debug(
                "GridIQ SoC drift %.1f%% noted while simulation is already running",
                soc_drift,
            )
            return False

        if self._last_drift_replan_ts is not None:
            elapsed = (now_utc - self._last_drift_replan_ts).total_seconds()
            if elapsed < _DRIFT_REPLAN_COOLDOWN_S:
                return False

        self._last_drift_replan_ts = now_utc
        _LOGGER.warning(
            "GridIQ SoC drift %.1f%% (live %.1f%% vs plan %.1f%%); triggering re-simulation (15m cooldown armed)",
            soc_drift,
            live_soc,
            planned_soc,
        )
        self.hass.async_create_task(self._async_drift_replan_cycle())
        return True

    def _schedule_rate_arrival_replan(self, source_eid: str, tomorrow_date_str: str) -> None:
        """Debounce tomorrow Agile/account rate arrival so import+export updates coalesce."""
        if self._rate_arrival_unsub is not None:
            self._rate_arrival_unsub()
            self._rate_arrival_unsub = None

        @callback
        def _fire_rate_replan(_now: datetime.datetime) -> None:
            self._rate_arrival_unsub = None
            self.hass.async_create_task(
                self._async_rate_arrival_cycle(source_eid, tomorrow_date_str)
            )

        self._rate_arrival_unsub = async_call_later(
            self.hass, _RATE_ARRIVAL_DEBOUNCE_S, _fire_rate_replan
        )

    # -------------------------------------------------------------------------
    # ADAPTIVE MODEL SEEDING (SOLAR DAMPING, USAGE PROFILE, TAU, SOLAR GAIN, HTC)
    # -------------------------------------------------------------------------
    @staticmethod
    def _parse_hourly_seed(
        raw: Any,
        existing: list[float],
        min_val: float,
        max_val: float,
    ) -> list[float]:
        """Parse a 24-hour list, CSV string, or hour-keyed dict into 24 clamped floats."""
        base = [float(v) for v in existing[:24]]
        if len(base) < 24:
            base.extend([min_val] * (24 - len(base)))

        if isinstance(raw, str):
            parts = [p.strip() for p in raw.strip("[] ").split(",") if p.strip()]
            try:
                raw = [float(p) for p in parts]
            except ValueError as err:
                raise ValueError(f"Could not parse hourly values from string: {err}") from err

        if isinstance(raw, (list, tuple)):
            if len(raw) != 24:
                raise ValueError(
                    f"Expected 24 hourly values (00:00-23:00), received {len(raw)}."
                )
            try:
                return [round(max(min_val, min(max_val, float(v))), 3) for v in raw]
            except (ValueError, TypeError) as err:
                raise ValueError(f"Invalid numeric entry in hourly list: {err}") from err

        if isinstance(raw, dict):
            updated = list(base)
            for k, v in raw.items():
                try:
                    hr = int(str(k).split(":")[0].strip())
                    val = float(v)
                except (ValueError, TypeError) as err:
                    raise ValueError(f"Invalid hour/value pair '{k}: {v}': {err}") from err
                if not 0 <= hr < 24:
                    raise ValueError(f"Hour key '{k}' is out of range (must be 0-23).")
                updated[hr] = round(max(min_val, min(max_val, val)), 3)
            return updated

        raise ValueError(
            "Hourly seed must be a 24-item list, comma-separated string, or {hour: value} mapping."
        )

    async def async_seed_models(
        self,
        *,
        solar_damping_factors: Any = None,
        hourly_load_profile: Any = None,
        seed_days: int = 7,
        thermal_tau_hours: float | None = None,
        solar_gain_coeff: float | None = None,
        design_htc: float | None = None,
        recalculate_now: bool = True,
    ) -> dict[str, Any]:
        """Seed starting values for GridIQ's adaptive models and optionally recalculate."""
        seeded: dict[str, Any] = {}
        store = self.storage.data
        now = dt_util.now().replace(tzinfo=None)

        if solar_damping_factors is not None:
            current_damp = (
                store.get("solar_damping_factors")
                if store.get("solar_damping_factors") is not None
                else store.get("damping_factors", [1.0] * 24)
            )
            new_damp = self._parse_hourly_seed(
                solar_damping_factors, list(current_damp), 0.0, 1.0
            )
            zero_deltas = [0.0] * 24
            store["solar_damping_factors"] = list(new_damp)
            store["damping_factors"] = list(new_damp)
            store["solar_damping_deltas"] = list(zero_deltas)
            store["damping_deltas"] = list(zero_deltas)

            damp_attrs = dict(self.data.get("adaptivedamping_attrs", {}))
            damp_attrs["factors"] = list(new_damp)
            damp_attrs["deltas"] = list(zero_deltas)
            damp_attrs["last_updated"] = now.isoformat()
            self.data["adaptivedamping_status"] = "Seeded"
            self.data["adaptivedamping_attrs"] = damp_attrs
            seeded["solar_damping_factors"] = new_damp

        if hourly_load_profile is not None:
            current_load = store.get("hourly_load_profile", [1.0] * 24)
            new_load = self._parse_hourly_seed(
                hourly_load_profile, list(current_load), 0.0, 25.0
            )
            clamped_days = max(1, min(30, int(seed_days)))
            hist_days = max(
                clamped_days,
                int(self.controls.get("damping_history", DEFAULT_DAMPING_HISTORY_DAYS)),
            )

            saved_today_usage = list(store.get("today_hourly_usage", [0.0] * 24))
            had_today_date = "today_date" in store
            saved_today_date = store.get("today_date")

            today_date = now.date()
            for days_ago in range(clamped_days, 0, -1):
                past_str = (today_date - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%d")
                for hr, kwh in enumerate(new_load):
                    self.storage.update_hourly_usage(past_str, hr, kwh, hist_days)

            store["today_hourly_usage"] = saved_today_usage
            if had_today_date:
                store["today_date"] = saved_today_date
            store["hourly_load_profile"] = list(new_load)

            daily_attrs = dict(self.data.get("daily_usage_attrs", {}))
            daily_attrs["hourly_values"] = list(saved_today_usage)
            daily_attrs["rolling_profile"] = list(new_load)
            self.data["daily_usage_attrs"] = daily_attrs
            seeded["hourly_load_profile"] = new_load

        if thermal_tau_hours is not None:
            tau_val = round(max(5.0, min(250.0, float(thermal_tau_hours))), 1)
            store["home_tau"] = tau_val
            cur_htc = float(
                self.data.get("home_htc", store.get("home_htc", DEFAULT_DESIGN_HTC))
            )
            self.data["home_thermal_mass"] = round((tau_val * cur_htc) / 1000.0, 2)
            seeded["thermal_tau_hours"] = tau_val

        if solar_gain_coeff is not None:
            gamma_val = round(max(0.0, min(2000.0, float(solar_gain_coeff))), 1)
            store["solar_gain_gamma"] = gamma_val
            store["solar_gain_coeff"] = gamma_val
            self.data["solar_gain_coeff"] = gamma_val
            self.data["solar_calibrator_status"] = "Seeded"
            seeded["solar_gain_coeff"] = gamma_val

        if design_htc is not None:
            htc_val = round(max(20.0, min(1500.0, float(design_htc))), 1)
            store["design_htc"] = htc_val
            store["home_htc"] = htc_val
            self.controls["design_htc"] = htc_val
            self.data["home_htc"] = htc_val
            cur_tau = float(store.get("home_tau", 94.0))
            self.data["home_thermal_mass"] = round((cur_tau * htc_val) / 1000.0, 2)
            seeded["design_htc"] = htc_val

        if not seeded:
            return seeded

        await self.storage.async_save()
        _LOGGER.info("GridIQ seeded adaptive models: %s", ", ".join(sorted(seeded.keys())))

        if recalculate_now:
            if self.heat_pump_enabled and any(
                k in seeded for k in ("thermal_tau_hours", "solar_gain_coeff", "design_htc")
            ):
                await self.async_predict_heatpump_load()
            await self.async_calculate_overnight_target()
            await self.async_run_tariff_simulation()
            await self.async_run_dispatcher()

        self.async_set_updated_data(self.data)
        return seeded

    # -------------------------------------------------------------------------
    # HARDWARE RESTORE ON UNLOAD / REMOVAL
    # -------------------------------------------------------------------------
    async def async_restore_hardware_on_unload(
        self, *, is_removal: bool = False
    ) -> None:
        """Restore saved inverter and heat pump baselines on unload or integration removal."""
        # Never overwrite a user's manual Stop / storm-prep override during reload or removal,
        # unless a previous Stop restore is still pending confirmation.
        if (
            not self._kill_switch_parked
            or self.storage.get_inverter_baseline().get("restore_pending")
        ):
            try:
                from .engines.dispatcher import async_restore_inverter_baseline

                await async_restore_inverter_baseline(
                    self,
                    reason="GridIQ Removed" if is_removal else "GridIQ Unloaded",
                    clear_baseline=True,
                    only_modified=True,
                    schedule_retry=False,
                )
            except ImportError:
                _LOGGER.debug("Inverter restore hook not yet installed")
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed to restore inverter baseline: %s", err)

        if self.smart_loads_enabled:
            try:
                from .engines.smart_loads import async_handback_smart_loads

                await async_handback_smart_loads(
                    self, reason="GridIQ Removed" if is_removal else "GridIQ Unloaded"
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed smart loads handback on unload: %s", err)
        try:
            from .engines.deferrable_loads import async_handback_deferrable_appliances

            await async_handback_deferrable_appliances(
                self, reason="GridIQ Removed" if is_removal else "GridIQ Unloaded"
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Failed deferrable appliances handback on unload: %s", err)

        if self.heat_pump_enabled:
            if self.storage.get_calibration_test().get("active"):
                await self.async_cancel_calibration_test(
                    reason="removed" if is_removal else "unloaded",
                    schedule_retry=False,
                )
            if (
                self.storage.get_heatpump_baseline().get("mpc_has_written")
                or self.storage.get_heatpump_baseline().get("handback_pending")
            ):
                await self.async_handback_mpc(schedule_retry=False)

        await self.storage.async_save()

    # -------------------------------------------------------------------------
    # LISTENERS & SCHEDULED LOOPS
    # -------------------------------------------------------------------------
    def async_setup_listeners(self) -> None:
        """Register state triggers and clock-aligned cron intervals."""
        self.async_unload_listeners()
        self.data["hardware_capabilities"] = get_active_capabilities(self.hass, self.config)

        batt_soc_eid = self.get_entity_id(CONF_BATTERY_SOC)
        if batt_soc_eid:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [batt_soc_eid], self._handle_battery_soc_ready
                )
            )

        tariff_eids = [
            eid
            for eid in (
                self.get_entity_id(CONF_SMART_SLOT_SENSOR),
                self.get_entity_id(CONF_OFFPEAK_SCHEDULE),
                self.get_entity_id(CONF_FREE_ENERGY_CALENDAR),
                self.get_entity_id(CONF_POWER_DOWN_CALENDAR),
                self.get_entity_id(CONF_AXLE_EVENT_ENTITY),
                self.get_entity_id(CONF_OCTOPLUS_POINTS_ENTITY),
                self.get_entity_id(CONF_STANDING_CHARGE_SENSOR),
            )
            if eid
        ]
        if self.is_octopus_tariff:
            for st in self.hass.states.async_all("event"):
                low_eid = st.entity_id.lower()
                if "octopus_energy" in low_eid and any(
                    tok in low_eid
                    for tok in ("octoplus_power_down", "octoplus_power_up", "saving_sessions", "free_electricity_session")
                ):
                    if st.entity_id not in tariff_eids:
                        tariff_eids.append(st.entity_id)
        if tariff_eids:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, tariff_eids, self._handle_tariff_state_trigger
                )
            )

        phase_eids = (
            [
                self.get_entity_id(CONF_PHASE_L1),
                self.get_entity_id(CONF_PHASE_L2),
                self.get_entity_id(CONF_PHASE_L3),
                self.get_entity_id(CONF_GRID_POWER_L1),
                self.get_entity_id(CONF_GRID_POWER_L2),
                self.get_entity_id(CONF_GRID_POWER_L3),
            ]
            if self.is_three_phase
            else [self.get_entity_id(CONF_HOME_POWER), self.get_entity_id(CONF_GRID_POWER)]
        )
        valid_phase_eids = list(dict.fromkeys(eid for eid in phase_eids if eid))
        if valid_phase_eids:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, valid_phase_eids, self._handle_phase_state_trigger
                )
            )

        if self.is_three_phase:
            grid_power_eids = [
                eid
                for eid in (
                    self.get_entity_id(CONF_GRID_POWER_L1),
                    self.get_entity_id(CONF_GRID_POWER_L2),
                    self.get_entity_id(CONF_GRID_POWER_L3),
                )
                if eid
            ]
            if not grid_power_eids and self.get_entity_id(CONF_GRID_POWER):
                grid_power_eids = [str(self.get_entity_id(CONF_GRID_POWER))]
        else:
            grid_power_eids = [
                eid
                for eid in (
                    self.get_entity_id(CONF_GRID_POWER),
                    self.get_entity_id(CONF_GRID_IMPORT_POWER),
                    self.get_entity_id(CONF_GRID_EXPORT_POWER),
                )
                if eid
            ]

        if grid_power_eids:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, grid_power_eids, self._handle_billing_power_trigger
                )
            )

        outage_eid = self.get_entity_id(CONF_GRID_OUTAGE_SENSOR)
        if outage_eid:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [outage_eid], self._handle_grid_outage_trigger
                )
            )

        # Watch account rate sensors AND companion BottlecapDave next_day_rates event entities
        agile_rate_eids: list[str] = []
        for conf_k in (CONF_EXPORT_RATE_SENSOR, CONF_IMPORT_RATE_SENSOR):
            eid = self.get_entity_id(conf_k)
            if not eid:
                continue
            if eid not in agile_rate_eids:
                agile_rate_eids.append(eid)
            if "_current_day_rates" in eid:
                next_eid = eid.replace("_current_day_rates", "_next_day_rates")
                if self.hass.states.get(next_eid) is not None and next_eid not in agile_rate_eids:
                    agile_rate_eids.append(next_eid)

        self._seen_tomorrow_rate_sigs.clear()
        for eid in agile_rate_eids:
            sig = _extract_tomorrow_rates_signature(self.hass.states.get(eid))
            if sig is not None:
                self._seen_tomorrow_rate_sigs[eid] = sig
        if agile_rate_eids:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, agile_rate_eids, self._handle_agile_rates_trigger
                )
            )

        if self.solar_forecast_enabled and self.solar_forecast_capabilities.supports_manual_poll:
            poll_mode = self.solcast_poll_interval
            if poll_mode == SOLCAST_POLL_30M:
                self._unsubs.append(
                    async_track_time_change(
                        self.hass, self._handle_solcast_poll, minute=[0, 30], second=0
                    )
                )
            elif poll_mode in (SOLCAST_POLL_HOURLY_30, SOLCAST_POLL_HOURLY_DAYLIGHT):
                self._unsubs.append(
                    async_track_time_change(
                        self.hass, self._handle_solcast_poll, minute=30, second=0
                    )
                )
            elif poll_mode == SOLCAST_POLL_2H_DAYLIGHT:
                self._unsubs.append(
                    async_track_time_change(
                        self.hass,
                        self._handle_solcast_poll,
                        hour=list(range(0, 24, 2)),
                        minute=30,
                        second=0,
                    )
                )
            elif poll_mode == SOLCAST_POLL_4H_DAYLIGHT:
                self._unsubs.append(
                    async_track_time_change(
                        self.hass,
                        self._handle_solcast_poll,
                        hour=list(range(0, 24, 4)),
                        minute=30,
                        second=0,
                    )
                )

        ev_pwr_eid = self.get_entity_id(CONF_EV_POWER)
        if ev_pwr_eid:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [ev_pwr_eid], self._handle_ev_power_trigger
                )
            )

        if self.ev_enabled:
            ev_watch_eids = [
                eid
                for eid in (
                    self.get_entity_id(CONF_EV_STATUS_ENTITY),
                    self.get_entity_id(CONF_EV_CHARGE_SWITCH_ENTITY),
                    self.get_entity_id(CONF_EV_DISPLAY_CONTROL_SENSOR),
                    self.get_entity_id(CONF_EV1_PLUGGED_ENTITY),
                    self.get_entity_id(CONF_EV2_PLUGGED_ENTITY),
                    self.get_entity_id(CONF_EV1_SOC_ENTITY),
                    self.get_entity_id(CONF_EV2_SOC_ENTITY),
                    self.get_entity_id(CONF_EV1_TRACKER_ENTITY),
                    self.get_entity_id(CONF_EV2_TRACKER_ENTITY),
                    self.config.get("ev_charger2_status_entity"),
                    self.config.get("ev_charger2_charge_switch_entity"),
                    self.config.get("ev_charger2_power"),
                )
                if eid
            ]
            if ev_watch_eids:
                self._unsubs.append(
                    async_track_state_change_event(
                        self.hass, ev_watch_eids, self._handle_ev_state_trigger
                    )
                )
            self._unsubs.append(
                async_track_time_interval(
                    self.hass, self._handle_ev_tick, datetime.timedelta(seconds=30)
                )
            )

        # Instant state listener for deferrable appliance Remote-Start Ready sensors (e.g. Miele Mobile start)
        def_ready_eids = [
            eid
            for eid in (
                self.get_entity_id("def_app1_ready_entity"),
                self.get_entity_id("def_app2_ready_entity"),
                self.get_entity_id("def_app3_ready_entity"),
                self.get_entity_id("def_app4_ready_entity"),
            )
            if eid
        ]
        if def_ready_eids:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, def_ready_eids, self._handle_deferrable_ready_trigger
                )
            )

        # 10-minute Grid Flexibility poll (Axle VPP short-notice & Octoplus auto-join retry)
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._handle_flexibility_tick, datetime.timedelta(minutes=10)
            )
        )

        # Clock-aligned 5-minute usage integration, PV snapshot, billing & dispatch loop
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._handle_five_min_tick,
                minute=list(range(0, 60, 5)),
                second=5,
            )
        )

        # 1-minute pre-connect lookahead (:29:00 and :59:00)
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._handle_preconnect_tick,
                minute=[29, 59],
                second=0,
            )
        )

        # Daily 00:01 Billing Rollover, Kraken Tariff Refresh, Simulation & Solar Damping
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_midnight_jobs, hour=0, minute=1, second=0
            )
        )

        # Daily 16:08 Kraken Next-Day Dynamic Rate Fetch (right after 16:00 Agile publication)
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_kraken_publish_jobs, hour=16, minute=8, second=0
            )
        )

        # Daily 16:15 Strategy Auto-Optimizer (runs only when user enables Daily Auto-Optimize)
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_daily_strategy_optimizer, hour=16, minute=15, second=0
            )
        )

        # Daily 16:30 fallback retry if Octopus published next-day Agile rates late
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_kraken_retry_jobs, hour=16, minute=30, second=0
            )
        )

        # Dynamic Pre-Off-Peak (-15 min) & Post-Off-Peak (+6 min) triggers
        offpeak_windows = get_offpeak_windows(self)
        pre_times: set[tuple[int, int]] = set()
        post_times: set[tuple[int, int]] = set()
        for win in offpeak_windows:
            sh, sm = map(int, normalize_hhmm(win.get("start")).split(":"))
            eh, em = map(int, normalize_hhmm(win.get("end")).split(":"))
            pre_mins = (sh * 60 + sm - 15) % 1440
            post_mins = (eh * 60 + em + 6) % 1440
            pre_times.add((pre_mins // 60, pre_mins % 60))
            post_times.add((post_mins // 60, post_mins % 60))

        if not pre_times:
            pre_times.add((23, 15))
        if not post_times:
            post_times.add((5, 36))

        for post_h, post_m in sorted(post_times):
            self._unsubs.append(
                async_track_time_change(
                    self.hass,
                    self._handle_morning_jobs,
                    hour=post_h,
                    minute=post_m,
                    second=0,
                )
            )

        for pre_h, pre_m in sorted(pre_times):
            self._unsubs.append(
                async_track_time_change(
                    self.hass,
                    self._handle_pre_offpeak_jobs,
                    hour=pre_h,
                    minute=pre_m,
                    second=0,
                )
            )

        # Daily 11:36 Midday Replan
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_midday_jobs, hour=11, minute=36, second=0
            )
        )

        # Daily 18:00 Overnight Target & DHW Optimization
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._handle_evening_jobs, hour=18, minute=0, second=0
            )
        )

        if self.heat_pump_enabled:
            self._unsubs.append(
                async_track_time_interval(
                    self.hass, self._handle_mpc_tick, datetime.timedelta(minutes=15)
                )
            )
            self._unsubs.append(
                async_track_time_change(
                    self.hass, self._handle_hourly_thermal, minute=5, second=0
                )
            )
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, ["sun.sun"], self._handle_sun_trigger
                )
            )
            thermal_sensor_eids = [
                eid
                for eid in (
                    self.get_entity_id(CONF_INDOOR_TEMP),
                    self.get_entity_id(CONF_OUTDOOR_TEMP),
                    self.get_entity_id(CONF_HP_FLOW_TEMP),
                    self.get_entity_id(CONF_DHW_CYLINDER_TEMP),
                    self.get_entity_id(CONF_HP_THERMAL_POWER),
                )
                if eid
            ]
            if thermal_sensor_eids:
                self._unsubs.append(
                    async_track_state_change_event(
                        self.hass,
                        thermal_sensor_eids,
                        self._handle_thermal_sensor_ready,
                    )
                )

        # Arm warn-only adapter conflict & one-way write verification listeners
        self.conflict_monitor.async_setup()

    def async_unload_listeners(self) -> None:
        """Clean up all active event and timer subscriptions."""
        self.conflict_monitor.async_unload()
        while self._unsubs:
            unsub = self._unsubs.pop()
            unsub()
        if self._post_connect_unsub is not None:
            self._post_connect_unsub()
            self._post_connect_unsub = None
        if self._rate_arrival_unsub is not None:
            self._rate_arrival_unsub()
            self._rate_arrival_unsub = None
        self.cancel_calibration_deadline()
        inv_retry = getattr(self, "_inv_restore_retry_unsub", None)
        if callable(inv_retry):
            inv_retry()
        self._inv_restore_retry_unsub = None
        mpc_retry = getattr(self, "_mpc_handback_retry_unsub", None)
        if callable(mpc_retry):
            mpc_retry()
        self._mpc_handback_retry_unsub = None

    async def async_reapply_adapter(self, adapter: str | None = None) -> None:
        """Immediately re-run dispatch for the specified adapter (or all enabled adapters)."""
        target = (adapter or "").strip().lower()
        if target in ("", "inverter"):
            await self.async_run_dispatcher()
        if target in ("", "ev") and self.ev_enabled:
            await self.async_run_ev_controller()
        if target in ("", "thermal") and self.heat_pump_enabled:
            if self.controls.get("mpc_master_switch", False):
                await self.async_run_mpc_loop()
            await self.async_optimize_dhw()
        self.conflict_monitor._publish_summary()

    @callback
    def _handle_tariff_state_trigger(self, event: Event) -> None:
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        if old_state is not None and old_state.state == new_state.state:
            return
        self._billing_rates_cache = None
        self.hass.async_create_task(self._async_tariff_change_cycle())

    @callback
    def _handle_agile_rates_trigger(self, event: Event) -> None:
        entity_id = str(event.data.get("entity_id", ""))
        old_state: State | None = event.data.get("old_state")
        new_state: State | None = event.data.get("new_state")
        if not entity_id or new_state is None:
            return

        # Layer 4 guard: if live import rate steps >= 1p/kWh (e.g. 7p smart slot -> 26p peak),
        # immediately trigger tariff change cycle so battery charging stops with zero overrun.
        if entity_id == self.get_entity_id(CONF_IMPORT_RATE_SENSOR) and old_state is not None:
            try:
                old_r = float(old_state.state)
                new_r = float(new_state.state)
            except (ValueError, TypeError):
                old_r = new_r = 0.0
            if abs(new_r - old_r) >= 0.01:
                self._billing_rates_cache = None
                self.hass.async_create_task(self._async_tariff_change_cycle())

        sig = _extract_tomorrow_rates_signature(new_state)
        if sig is None:
            return

        prev_sig = self._seen_tomorrow_rate_sigs.get(entity_id)
        if prev_sig == sig:
            return

        self._seen_tomorrow_rate_sigs[entity_id] = sig
        self._schedule_rate_arrival_replan(entity_id, sig[0])

    @callback
    def _handle_grid_outage_trigger(self, event: Event) -> None:
        """React immediately to utility grid outage / restoration state changes."""
        self.hass.async_create_task(self._async_process_grid_outage_change())

    async def _async_process_grid_outage_change(self) -> None:
        """Evaluate outage state with brief debounce and trigger backup protection on transitions."""
        from .engines.grid_outage import OUTAGE_DEBOUNCE_SEC, evaluate_grid_outage

        active_now, transitioned, dirty = evaluate_grid_outage(self)
        if not transitioned and not active_now and getattr(self, "_grid_outage_runtime", {}).get("pending_start_ts") is not None:
            @callback
            def _confirm_outage(_now: datetime.datetime) -> None:
                self.hass.async_create_task(self._async_confirm_pending_grid_outage())

            async_call_later(self.hass, OUTAGE_DEBOUNCE_SEC + 0.2, _confirm_outage)
            return

        if dirty:
            await self.storage.async_save()
        if transitioned:
            self.async_set_updated_data(dict(self.data))
            if self.inverter_battery_enabled and self.controls.get("dispatcher_enable", True):
                await self.async_run_dispatcher()
            if self.ev_enabled:
                await self.async_run_ev_controller()

    async def _async_confirm_pending_grid_outage(self) -> None:
        from .engines.grid_outage import evaluate_grid_outage

        _active, transitioned, dirty = evaluate_grid_outage(self)
        if dirty:
            await self.storage.async_save()
        if transitioned:
            self.async_set_updated_data(dict(self.data))
            if self.inverter_battery_enabled and self.controls.get("dispatcher_enable", True):
                await self.async_run_dispatcher()
            if self.ev_enabled:
                await self.async_run_ev_controller()

    @callback
    def _handle_billing_power_trigger(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state in ("unknown", "unavailable"):
            return
        self._integrate_grid_energy_sample()
        try:
            from .engines.billing import update_billing_in_memory

            update_billing_in_memory(self)
        except ImportError:
            return

        now_utc = dt_util.utcnow()
        if (
            self._last_billing_push_ts is None
            or (now_utc - self._last_billing_push_ts).total_seconds()
            >= _BILLING_POWER_PUSH_THROTTLE_S
        ):
            self._last_billing_push_ts = now_utc
            self.async_set_updated_data(self.data)

    @callback
    def _handle_ev_power_trigger(self, event: Event) -> None:
        """React when EV starts/stops (>0.5 kW) or steps by >=1.5 kW so Grid Setpoint stays synced."""
        from .engines.ev_engine import is_ev_handshake_active

        if is_ev_handshake_active(self):
            return
        ev_kw = max(0.0, self.get_power_kw(CONF_EV_POWER, 0.0))
        is_active = ev_kw >= 0.5
        now_utc = dt_util.utcnow()
        toggled = is_active != self._ev_last_power_active
        stepped = (
            is_active
            and abs(ev_kw - self._ev_last_power_kw) >= 1.5
            and (
                self._ev_last_power_dispatch_ts is None
                or (now_utc - self._ev_last_power_dispatch_ts).total_seconds() >= 15.0
            )
        )
        if toggled or stepped:
            self._ev_last_power_active = is_active
            self._ev_last_power_kw = ev_kw
            self._ev_last_power_dispatch_ts = now_utc
            if toggled and is_active and self.ev_enabled:
                self.hass.async_create_task(self.async_run_ev_controller())
            if self.controls.get("dispatcher_enable", True):
                self.hass.async_create_task(self.async_run_dispatcher())

    @callback
    def _handle_ev_state_trigger(self, event: Event) -> None:
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        if old_state is not None and old_state.state == new_state.state:
            return
        self.hass.async_create_task(self.async_run_ev_controller())

    @callback
    def _handle_deferrable_ready_trigger(self, event: Event) -> None:
        """Immediately replan & notify when a Miele/Home Connect Remote-Start Ready sensor flips ON."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        old_v = str(old_state.state).strip().lower() if old_state is not None else ""
        new_v = str(new_state.state).strip().lower()
        if old_v == new_v:
            return
        self.hass.async_create_task(self._async_handle_deferrable_ready_change(new_v))

    async def _async_handle_deferrable_ready_change(self, new_state_low: str) -> None:
        try:
            await self.async_run_tariff_simulation()
            if new_state_low in (
                "on",
                "true",
                "ready",
                "enabled",
                "programmed",
                "programmed_waiting_to_start",
                "waiting_to_start",
                "delayed",
                "delayed_start",
            ):
                from .engines.deferrable_loads import async_execute_deferrable_appliances
                from .engines.load_forecaster import get_shadow_mode_status

                await async_execute_deferrable_appliances(
                    self,
                    shadow_active=bool(get_shadow_mode_status(self).get("active", False)),
                )
            self.async_set_updated_data(self.data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GridIQ deferrable ready-sensor replan skipped: %s", err)

    @callback
    def _handle_ev_tick(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_run_ev_controller())

    @callback
    def _handle_solcast_poll(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_poll_solcast_forecasts())

    @callback
    def _handle_phase_state_trigger(self, event: Event) -> None:
        from .engines.phase_assist import get_phase_assist_settings

        self.get_power_kw(CONF_HOME_POWER, 0.0)
        inv_tel = read_inverter_telemetry(self)
        max_load_kw, _ = self.get_max_phase_kw()
        if self.is_three_phase and inv_tel.grid_phases_kw:
            max_grid_kw = max((max(0.0, float(v)) for v in inv_tel.grid_phases_kw.values()), default=0.0)
        else:
            max_grid_kw = max(0.0, float(inv_tel.grid_power_kw))
        pa_cfg = get_phase_assist_settings(self)
        now = dt_util.utcnow()

        is_islanded = bool(self.supports_island_mode and not inv_tel.grid_connected)
        over_offgrid = bool(is_islanded and max_load_kw >= float(pa_cfg["offgrid_limit_kw"]))
        fuse_lim = pa_cfg["fuse_soft_phase_kw"]
        pt_lim = pa_cfg["passthrough_soft_phase_kw"]
        over_fuse = bool(fuse_lim is not None and max_grid_kw >= float(fuse_lim))
        over_pt = bool(pt_lim is not None and max_load_kw >= float(pt_lim))

        if over_offgrid or over_fuse or over_pt:
            throttle_s = 10.0 if (over_offgrid or over_fuse) else _PHASE_DISPATCH_THROTTLE_S
            should_fire = (
                not self._overload_guard_active
                or self._last_phase_dispatch_ts is None
                or (now - self._last_phase_dispatch_ts).total_seconds() >= throttle_s
            )
            if should_fire:
                self._overload_guard_active = True
                self._last_phase_dispatch_ts = now
                self.hass.async_create_task(self.async_run_dispatcher())
                if self.ev_enabled:
                    self.hass.async_create_task(self.async_run_ev_controller())
        elif self._overload_guard_active:
            clear_offgrid = (not is_islanded) or (max_load_kw < float(pa_cfg["offgrid_limit_kw"]) * 0.85)
            clear_fuse = (fuse_lim is None) or (max_grid_kw < float(fuse_lim) * 0.90)
            clear_pt = (pt_lim is None) or (max_load_kw < float(pt_lim) * 0.90)
            if clear_offgrid and clear_fuse and clear_pt:
                self._overload_guard_active = False
                self._last_phase_dispatch_ts = now
                self.hass.async_create_task(self.async_run_dispatcher())
                if self.ev_enabled:
                    self.hass.async_create_task(self.async_run_ev_controller())
            return

        _RAM_SAFE_EXPORT_FALLBACK_BACKENDS = (
            INVERTER_BACKEND_SIGENERGY,
            INVERTER_BACKEND_GIVENERGY,
            INVERTER_BACKEND_LUXPOWER,
            INVERTER_BACKEND_SOLAREDGE,
            INVERTER_BACKEND_SUNSYNK,
            INVERTER_BACKEND_DEYE,
        )
        if (
            self.inverter_backend in _RAM_SAFE_EXPORT_FALLBACK_BACKENDS
            and self.controls.get("dispatcher_enable", True)
            and not getattr(self, "commissioning_active", False)
        ):
            exp_eid = str(self.config.get(CONF_EXPORT_LIMIT_ENTITY) or "").strip()
            has_ct_export_lim = bool(
                (
                    self.inverter_backend == INVERTER_BACKEND_SIGENERGY
                    and exp_eid
                    and exp_eid.split(".", 1)[0] in ("number", "input_number")
                )
                or (
                    self.inverter_backend in (INVERTER_BACKEND_SUNSYNK, INVERTER_BACKEND_DEYE)
                    and bool(str(self.config.get(CONF_SUNSYNK_MAX_SELL_POWER_ENTITY) or "").strip())
                )
            )
            disp_attrs = self.data.get("inverter_dispatch_attrs") or {}
            is_live_force_export = (
                disp_attrs.get("intent") == "force_export"
                and not bool(disp_attrs.get("shadow_mode_active", False))
            )
            if is_live_force_export and not has_ct_export_lim:
                net_house_kw = max(0.0, float(inv_tel.home_power_kw) - max(0.0, float(inv_tel.pv_power_kw)))
                prev_load = self._last_sigen_export_load_kw
                elapsed_s = (
                    (now - self._last_sigen_export_refresh_ts).total_seconds()
                    if self._last_sigen_export_refresh_ts is not None
                    else 999.0
                )
                urgent_up = (
                    float(inv_tel.grid_power_kw) > 0.25
                    or (prev_load is not None and (net_house_kw - prev_load) >= 0.50)
                )
                calm_down = prev_load is not None and (prev_load - net_house_kw) >= 0.50
                if (urgent_up and elapsed_s >= 12.0) or (calm_down and elapsed_s >= 30.0):
                    self._last_sigen_export_load_kw = net_house_kw
                    self._last_sigen_export_refresh_ts = now
                    self.hass.async_create_task(self.async_run_dispatcher())
                elif prev_load is None:
                    self._last_sigen_export_load_kw = net_house_kw
            else:
                self._last_sigen_export_load_kw = None

    @callback
    def _handle_flexibility_tick(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_refresh_flexibility(trigger_replan=True))

    async def async_refresh_flexibility(self, trigger_replan: bool = True) -> dict[str, Any]:
        """Poll Axle VPP API, run optional Octoplus auto-join, and replan on short-notice changes."""
        from .engines.flexibility import (
            async_auto_join_octoplus_events,
            async_dispatch_flexibility_notifications,
            async_poll_axle_vpp,
            get_flexibility_payload,
            persist_happy_hour_hints_from_payload,
        )

        prev_events = list((self.data.get("flexibility") or {}).get("events") or [])
        prev_ids = [(e.get("event_id"), e.get("joined"), e.get("dispatch_mode")) for e in prev_events]

        axle_changed = await async_poll_axle_vpp(self)
        joined_cnt = await async_auto_join_octoplus_events(self)
        payload = get_flexibility_payload(self)
        if persist_happy_hour_hints_from_payload(self, payload) and hasattr(self.storage, "async_save"):
            await self.storage.async_save()
        self.data["flexibility"] = payload
        await async_dispatch_flexibility_notifications(self)

        new_ids = [(e.get("event_id"), e.get("joined"), e.get("dispatch_mode")) for e in payload.get("events") or []]
        changed = axle_changed or joined_cnt > 0 or (prev_ids != new_ids)
        if trigger_replan and changed:
            _LOGGER.info(
                "GridIQ Grid Flexibility update detected (axle_changed=%s, auto_joined=%d); replanning",
                axle_changed,
                joined_cnt,
            )
            await self.async_calculate_overnight_target()
            await self.async_run_tariff_simulation()
            await self.async_run_dispatcher()
            self.async_set_updated_data(self.data)
        return payload

    @callback
    def _handle_five_min_tick(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_five_min_cycle())

    @callback
    def _handle_preconnect_tick(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_preconnect_if_needed())

    @callback
    def _handle_midnight_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_midnight_cycle())

    @callback
    def _handle_kraken_publish_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_kraken_publish_cycle())

    @callback
    def _handle_daily_strategy_optimizer(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_daily_strategy_optimizer_cycle())

    async def _async_daily_strategy_optimizer_cycle(self) -> None:
        if not self.controls.get("daily_auto_optimize_strategy", False):
            return
        if not self.controls.get("dispatcher_enable", True):
            return
        from .engines.what_if import async_optimize_daily_strategy
        try:
            res = await async_optimize_daily_strategy(self, apply_changes=True)
            _LOGGER.info(
                "GridIQ Daily Strategy Auto-Optimizer (%s): %s (%d changes applied)",
                res.get("appetite_label"),
                res.get("recommended_profile"),
                len(res.get("changes") or []),
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ Daily Strategy Auto-Optimizer skipped: %s", err)

    @callback
    def _handle_kraken_retry_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_kraken_retry_cycle())

    @callback
    def _handle_morning_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_morning_cycle())

    @callback
    def _handle_midday_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_midday_cycle())

    @callback
    def _handle_evening_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_evening_cycle())

    @callback
    def _handle_pre_offpeak_jobs(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self._async_pre_offpeak_cycle())

    @callback
    def _handle_mpc_tick(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_run_mpc_loop())

    @callback
    def _handle_hourly_thermal(self, now: datetime.datetime) -> None:
        self.hass.async_create_task(self.async_predict_heatpump_load())

    @callback
    def _handle_battery_soc_ready(self, event: Event) -> None:
        """Trigger a one-shot simulation & dispatch sync when battery_soc recovers after boot."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        raw_new = str(new_state.state).strip().lower()
        if raw_new in ("", "unknown", "unavailable", "none"):
            return
        try:
            soc_val = float(raw_new)
        except (ValueError, TypeError):
            return
        if not (0.0 <= soc_val <= 100.0):
            return

        was_unavailable = old_state is None or str(old_state.state).strip().lower() in (
            "",
            "unknown",
            "unavailable",
            "none",
        )
        sim_attrs = self.data.get("simulator_attrs") or {}
        used_cold_fallback = bool(sim_attrs.get("battery_soc_cold_start_fallback", False))
        disp_attrs = self.data.get("target_export_attrs") or {}
        disp_waiting = disp_attrs.get("decision_reason_code") == "battery_soc_unavailable"

        if (was_unavailable or used_cold_fallback or disp_waiting) and not self._soc_cold_start_sync_pending:
            self._soc_cold_start_sync_pending = True
            _LOGGER.info(
                "GridIQ Battery SoC came online (%.1f%%); running one-shot cold-start sync",
                soc_val,
            )
            self.hass.async_create_task(self._async_battery_soc_cold_start_sync())

    async def _async_battery_soc_cold_start_sync(self) -> None:
        """Refresh overnight target, 48h DP simulation, and dispatch once real SoC arrives."""
        try:
            await self.async_calculate_overnight_target()
            await self.async_run_tariff_simulation()
            await self.async_run_dispatcher()
            self.async_set_updated_data(self.data)
        finally:
            self._soc_cold_start_sync_pending = False

    @callback
    def _handle_thermal_sensor_ready(self, event: Event) -> None:
        """Refresh thermal forecast once when a mapped sensor recovers from unknown/unavailable."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None or str(new_state.state).strip().lower() in (
            "",
            "unknown",
            "unavailable",
            "none",
        ):
            return
        was_unavailable = old_state is None or str(old_state.state).strip().lower() in (
            "",
            "unknown",
            "unavailable",
            "none",
        )
        pred_attrs = self.data.get("predicted_hp_attrs") or {}
        missing_in_pred = bool(
            (self.get_entity_id(CONF_INDOOR_TEMP) and pred_attrs.get("indoor_temp_modelled"))
            or (
                self.get_entity_id(CONF_OUTDOOR_TEMP)
                and pred_attrs.get("outdoor_temp_modelled")
            )
        )
        if was_unavailable or missing_in_pred:
            self.hass.async_create_task(self.async_predict_heatpump_load())

    @callback
    def _handle_sun_trigger(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        cal = self.storage.get_calibration_test()
        if new_state.state == "below_horizon" and self.controls.get("decay_cal_armed"):
            self.hass.async_create_task(self.async_start_decay_test(immediate=True))
        elif (
            new_state.state == "above_horizon"
            and cal.get("active")
            and cal.get("test_type") == "decay"
        ):
            self.hass.async_create_task(self.async_finish_decay_test())

    async def _async_tariff_change_cycle(self) -> None:
        await self.async_refresh_flexibility(trigger_replan=True)
        await self.async_update_billing(settle_previous_rates=True)
        # Layer 1 fix: refresh EV controller FIRST so smart_slot_active is fresh before inverter dispatch
        if self.ev_enabled:
            from .engines.ev_engine import async_run_ev_controller

            await async_run_ev_controller(self, trigger_dispatcher_on_slot_change=False)
        await self.async_run_dispatcher()

    async def _async_drift_replan_cycle(self) -> None:
        if self.data.get("simulator_attrs", {}).get("test_override_active", False):
            return
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()

    async def _async_rate_arrival_cycle(
        self, source_eid: str, tomorrow_date_str: str
    ) -> None:
        if self.data.get("simulator_attrs", {}).get("test_override_active", False):
            return
        _LOGGER.info(
            "GridIQ account/Agile rates arrived for %s (%s); refreshing overnight target and 48h plan",
            tomorrow_date_str,
            source_eid,
        )
        self._billing_rates_cache = None
        await self.async_refresh_tariffs(force=True)
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()
        self.async_set_updated_data(self.data)

    async def _async_kraken_publish_cycle(self) -> None:
        """Daily 16:08 Kraken refresh right after next-day UK dynamic rates publish."""
        if self.data.get("simulator_attrs", {}).get("test_override_active", False):
            return
        _LOGGER.info("GridIQ 16:08 Tariff Refresh: fetching confirmed next-day Kraken rates")
        await self.async_refresh_tariffs(force=True)
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()
        self.async_set_updated_data(self.data)

    async def _async_kraken_retry_cycle(self) -> None:
        """Retry Kraken fetch at 16:30 only if any dynamic tariff still lacks tomorrow's rates."""
        if self.data.get("simulator_attrs", {}).get("test_override_active", False):
            return
        comps = self.data.get("tariff_comparisons") or {}
        missing_tomorrow = False
        for comp in comps.values():
            if not isinstance(comp, dict):
                continue
            if comp.get("import_is_dynamic") and not any(
                (comp.get("confirmed_import_mask") or [])[48:96]
            ):
                missing_tomorrow = True
                break
            if comp.get("export_is_dynamic") and not any(
                (comp.get("confirmed_export_mask") or [])[48:96]
            ):
                missing_tomorrow = True
                break
        if not missing_tomorrow:
            return
        _LOGGER.info("GridIQ 16:30 Retry: next-day dynamic rates still pending; re-fetching Kraken")
        await self.async_refresh_tariffs(force=True)
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()
        self.async_set_updated_data(self.data)

    async def _async_five_min_cycle(self) -> None:
        if self.solar_forecast_enabled and self.solar_forecast_capabilities.fetch_mode == "service_action":
            if not self.data.get("solar_forecast_cache"):
                await self.async_refresh_solar_forecasts()
        await self.async_record_hourly_usage()
        await self.async_update_billing()
        await self.async_run_dispatcher()
        if self.ev_enabled:
            await self.async_run_ev_controller()
        if self.flexibility_enabled:
            from .engines.flexibility import async_dispatch_flexibility_notifications
            await async_dispatch_flexibility_notifications(self)
        if self.health_alerts_configured:
            from .engines.health_alerts import async_evaluate_health_alerts
            await async_evaluate_health_alerts(self)
        self.async_set_updated_data(self.data)

    async def _async_midnight_cycle(self) -> None:
        self._integrate_pv_energy_sample()
        self._integrate_battery_energy_sample()
        self._integrate_gross_home_energy_sample()
        self.conflict_monitor._publish_summary()
        await self.async_refresh_tariffs(force=True)
        await self.async_update_billing()
        if self.solar_forecast_enabled:
            await self.async_refresh_solar_forecasts(force=True)
            await self.async_update_solar_damping()
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        self.async_set_updated_data(self.data)

    async def _async_morning_cycle(self) -> None:
        await self.async_run_tariff_simulation()
        self.async_set_updated_data(self.data)

    async def _async_midday_cycle(self) -> None:
        if self.data.get("simulator_attrs", {}).get("test_override_active", False):
            return
        _LOGGER.info("GridIQ Midday Replan (11:36): refreshing forecasts and afternoon schedule")
        await self.async_refresh_tariffs(force=False)
        if self.heat_pump_enabled:
            await self.async_predict_heatpump_load()
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()
        self.async_set_updated_data(self.data)

    async def _async_evening_cycle(self) -> None:
        if self.heat_pump_enabled:
            await self.async_optimize_dhw()
            await self.async_predict_heatpump_load()
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        self.async_set_updated_data(self.data)

    async def _async_pre_offpeak_cycle(self) -> None:
        if self.heat_pump_enabled:
            await self.async_predict_heatpump_load()
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        self.async_set_updated_data(self.data)

    async def _async_update_data(self) -> dict[str, Any]:
        """Initial startup refresh entry point."""
        await self.async_refresh_tariffs(force=False)
        await self.async_refresh_flexibility(trigger_replan=False)
        await self.async_record_hourly_usage()
        await self.async_update_billing()
        if self.heat_pump_enabled:
            await self.async_recover_calibration_test()
            await self.async_optimize_dhw()
            await self.async_predict_heatpump_load()
        await self.async_calculate_overnight_target()
        await self.async_run_tariff_simulation()
        await self.async_run_dispatcher()
        if self.ev_enabled:
            await self.async_run_ev_controller()
        return self.data

    # -------------------------------------------------------------------------
    # BUILT-IN HOUSEHOLD LOAD, PV & BATTERY LEARNER PROFILER
    # -------------------------------------------------------------------------
    async def async_record_hourly_usage(self) -> None:
        """Integrate net household load, grid/PV energy, PV snapshot, and battery stats."""
        now = dt_util.now().replace(tzinfo=None)
        self._integrate_grid_energy_sample()
        self._integrate_pv_energy_sample()
        self._integrate_battery_energy_sample(now)
        self._integrate_gross_home_energy_sample(now)

        curr_soc = self.get_float_or_none(CONF_BATTERY_SOC)
        if curr_soc is not None and curr_soc >= 99.5:
            self.storage.data["last_full_soc_ts"] = now.isoformat()

        try:
            from .engines.battery_learner import update_battery_learning

            update_battery_learning(self, now)
            try:
                from .engines.deferrable_loads import (
                    async_execute_deferrable_appliances,
                    update_deferrable_appliance_learner,
                )
                from .engines.load_forecaster import get_shadow_mode_status

                if update_deferrable_appliance_learner(self, now):
                    await self.storage.async_save()
                await async_execute_deferrable_appliances(
                    self,
                    now=now,
                    shadow_active=bool(get_shadow_mode_status(self, now=now).get("active", False)),
                )
            except Exception as _def_rt_err:  # noqa: BLE001
                _LOGGER.debug("GridIQ deferrable appliance runtime skipped: %s", _def_rt_err)
        except ImportError:
            _LOGGER.debug("GridIQ battery learner module not yet installed")

        if self.solcast_enabled:
            try:
                from .engines.solar_damping import record_hourly_pv_snapshot

                record_hourly_pv_snapshot(self, now)
            except ImportError:
                _LOGGER.debug("GridIQ solar damping engine module not yet installed")

        gross_home_kw = max(0.0, self.get_power_kw(CONF_HOME_POWER, 0.0))
        ev_kw = max(0.0, self.get_power_kw(CONF_EV_POWER, 0.0))
        hp_kw = (
            max(0.0, self.get_power_kw(CONF_HEAT_PUMP_POWER, 0.0))
            if self.heat_pump_enabled
            else 0.0
        )
        # Deduplicated union of Solar Diverter power + PhaseAssist Smart Load power entities
        # so mapping Eddi's CT in both Thermal and PhaseAssist never double-subtracts from load learning!
        sub_load_eids: list[str] = []
        div_eid = self.get_entity_id(CONF_DIVERTER_POWER)
        if div_eid:
            sub_load_eids.append(div_eid)
        from .engines.smart_loads import get_configured_smart_loads

        for _sl in get_configured_smart_loads(self.config):
            if _sl.power_entity and _sl.power_entity not in sub_load_eids:
                sub_load_eids.append(_sl.power_entity)

        dedup_sub_kw = 0.0
        for _eid in sub_load_eids:
            st_sub = self.hass.states.get(_eid)
            if st_sub is None or str(st_sub.state).strip().lower() in ("unknown", "unavailable", "none", ""):
                continue
            try:
                _val = abs(float(st_sub.state))
                _unit = str((st_sub.attributes or {}).get("unit_of_measurement") or "").strip().lower()
                if _unit == "w":
                    _val /= 1000.0
                elif _unit != "kw" and _val > 50.0:
                    _val /= 1000.0
                dedup_sub_kw += _val
            except (TypeError, ValueError):
                continue
        home_kw = max(0.0, gross_home_kw - ev_kw - hp_kw - dedup_sub_kw)

        if self._last_usage_sample_ts is None:
            self._last_usage_sample_ts = now
            self._last_usage_hour = now.hour
            today_arr = self.storage.data.get("today_hourly_usage", [0.0] * 24)
            self._usage_hour_accum_kwh = float(today_arr[now.hour]) if len(today_arr) == 24 else 0.0
            self.data["daily_usage_today_kwh"] = round(sum(today_arr), 3)
            await self.storage.async_save()
            return

        if now.hour != self._last_usage_hour:
            self._usage_hour_accum_kwh = 0.0
            self._last_usage_hour = now.hour

        elapsed_hrs = max(0.0, min(0.5, (now - self._last_usage_sample_ts).total_seconds() / 3600.0))
        self._last_usage_sample_ts = now
        self._usage_hour_accum_kwh += home_kw * elapsed_hrs

        date_str = now.strftime("%Y-%m-%d")
        from .engines.load_forecaster import (
            get_live_outdoor_temp_c,
            get_load_learning_payload,
            resolve_day_type,
        )
        live_out_temp = get_live_outdoor_temp_c(self)
        today_day_type, today_is_holiday, _ = resolve_day_type(self.hass, now.date(), today_date=now.date())
        stored_day_type = "holiday" if (today_is_holiday and now.date().weekday() < 5) else today_day_type
        self.storage.update_hourly_usage(
            date_str,
            now.hour,
            self._usage_hour_accum_kwh,
            outdoor_temp_c=live_out_temp,
            day_type=stored_day_type,
        )
        from .engines.plan_overrides import get_active_plan_override

        _ov_rec = get_active_plan_override(self, now=now)
        if _ov_rec and str(_ov_rec.get("preset") or "") in ("guests", "away"):
            self.storage.record_override_usage_hours(date_str, str(_ov_rec["preset"]), elapsed_hrs)
        await self.storage.async_save()

        today_vals = self.storage.data.get("today_hourly_usage", [0.0] * 24)
        load_snap = get_load_learning_payload(self, now=now)
        self.data["load_learning"] = load_snap
        self.data["daily_usage_today_kwh"] = round(sum(today_vals), 3)
        self.data["daily_usage_attrs"] = {
            "hourly_values": list(today_vals),
            "rolling_profile": list(self.storage.data.get("hourly_load_profile", [1.0] * 24)),
            "active_profile": list(load_snap["today_forecast"]),
            "weekday_profile": list(load_snap["weekday_profile"]),
            "weekend_profile": list(load_snap["weekend_profile"]),
            "active_day_type": load_snap["active_day_type"],
            "is_holiday": load_snap["is_holiday"],
            "drift_factor": load_snap["drift"]["factor"],
            "heat_slope_avg": load_snap["thermal"]["heat_slope_avg"],
            "last_updated": now.isoformat(),
        }

    # -------------------------------------------------------------------------
    # ENGINE HOOKS (DELEGATE TO engines/*.py & adapters/tariffs/)
    # -------------------------------------------------------------------------
    async def async_refresh_tariffs(self, force: bool = False) -> None:
        """Fetch live regional Kraken tariffs & optional Agile Days 2–3 forecast into cache."""
        async with self._tariff_lock:
            cfg = self.config
            if self.is_offgrid_mode:
                self._billing_rates_cache = None
                return
            if self.market_region == MARKET_REGION_EU:
                self._billing_rates_cache = None
                try:
                    from .engines.savings_ledger import publish_ledger_sensor_state

                    publish_ledger_sensor_state(self)
                except Exception as ledger_err:  # noqa: BLE001
                    _LOGGER.debug("GridIQ EU ledger sensor refresh skipped: %s", ledger_err)
                return
            region = str(cfg.get(CONF_TARIFF_REGION) or DEFAULT_TARIFF_REGION)
            enable_fc = bool(
                cfg.get(CONF_ENABLE_AGILE_FORECAST, DEFAULT_ENABLE_AGILE_FORECAST)
            )
            active_pid = get_pairing(
                str(cfg.get(CONF_ACTIVE_TARIFF_PAIRING) or DEFAULT_ACTIVE_TARIFF_PAIRING)
            ).pairing_id
            raw_compare = cfg.get(CONF_COMPARE_TARIFF_PAIRINGS)
            compare_pids = (
                [str(p) for p in raw_compare if str(p) in TARIFF_PAIRING_MAP]
                if isinstance(raw_compare, (list, tuple)) and raw_compare
                else list(DEFAULT_COMPARE_TARIFF_PAIRINGS)
            )
            pairing_ids: list[str] = [active_pid]
            for pid in compare_pids:
                if pid not in pairing_ids:
                    pairing_ids.append(pid)

            try:
                await async_refresh_tariff_cache(
                    self.hass,
                    self.storage,
                    region,
                    pairing_ids[:8],
                    include_agile_forecast=enable_fc,
                    force=force,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("GridIQ Kraken tariff refresh encountered error: %s", err)
            finally:
                self._billing_rates_cache = None
                try:
                    from .engines.savings_ledger import publish_ledger_sensor_state

                    publish_ledger_sensor_state(self)
                except Exception as ledger_err:  # noqa: BLE001
                    _LOGGER.debug(
                        "GridIQ ledger sensor refresh after Kraken sync skipped: %s",
                        ledger_err,
                    )

    async def async_run_ev_controller(self) -> None:
        """Execute EV smart charging, vehicle detection, and 3-phase overload controller."""
        if not self.ev_enabled:
            return
        async with self._ev_lock:
            try:
                from .engines.ev_engine import async_run_ev_controller as ev_run

                await ev_run(self)
            except ImportError:
                _LOGGER.debug("GridIQ EV engine module not yet installed")
            self.async_set_updated_data(self.data)

    async def async_refresh_ev_vehicles(
        self, *, only_home: bool = False, reason: str = "manual"
    ) -> None:
        """Trigger vehicle wake & force-refresh buttons asynchronously in the background."""
        if not self.ev_enabled:
            return
        try:
            from .engines.ev_engine import async_refresh_ev_vehicles as ev_refresh

            self.hass.async_create_task(
                ev_refresh(self, only_home=only_home, reason=reason)
            )
        except ImportError:
            _LOGGER.debug("GridIQ EV engine module not yet installed")

    async def async_refresh_solar_forecasts(self, force: bool = False) -> bool:
        """Refresh async service-backed solar forecast cache (e.g. HA 2026.9+ forecast_solar.get_forecast)."""
        if not self.solar_forecast_enabled:
            return False
        adapter = self.solar_adapter
        if adapter.effective_capabilities(self.config).fetch_mode != "service_action":
            return False
        try:
            return await adapter.async_refresh_cache(self, force=force)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ solar forecast cache refresh failed (%s): %s", adapter.adapter_id, err)
            return False

    async def async_poll_solcast_forecasts(self, force: bool = False) -> None:
        """Poll fresh forecasts from the Solcast integration when scheduled."""
        if not self.solar_forecast_enabled:
            return
        if not self.solar_forecast_capabilities.supports_manual_poll:
            await self.async_refresh_solar_forecasts(force=force)
            return

        poll_mode = self.solcast_poll_interval
        if not force and poll_mode == SOLCAST_POLL_DISABLED:
            return

        if not force and poll_mode.endswith("_daylight"):
            sun_state = self.hass.states.get("sun.sun")
            if sun_state is not None and sun_state.state != "above_horizon":
                return

        if not self.hass.services.has_service("solcast_solar", "update_forecasts"):
            _LOGGER.debug("solcast_solar.update_forecasts service not available; skipping poll")
            return

        from .repairs import ISSUE_SOLCAST_POLL_FAILED, clear_repair_issue, raise_repair_issue

        try:
            await self.hass.services.async_call(
                "solcast_solar", "update_forecasts", {}, blocking=True
            )
            clear_repair_issue(self.hass, ISSUE_SOLCAST_POLL_FAILED)
            _LOGGER.debug("GridIQ polled solcast_solar.update_forecasts (%s)", poll_mode)
        except Exception as err:
            raise_repair_issue(
                self.hass,
                ISSUE_SOLCAST_POLL_FAILED,
                translation_key=ISSUE_SOLCAST_POLL_FAILED,
                severity="warning",
                translation_placeholders={"error": str(err)[:180]},
            )
            _LOGGER.warning("Failed to poll Solcast forecasts: %s", err)

    async def async_update_billing(self, settle_previous_rates: bool = False) -> None:
        """Update live import/export rates and integrate daily spend, rebate, and net cost."""
        async with self._billing_lock:
            self._integrate_grid_energy_sample()
            self._integrate_battery_energy_sample()
            self._integrate_gross_home_energy_sample()
            try:
                from .engines.pv_strings import get_pv_strings_snapshot, integrate_pv_strings_sample

                from .engines.string_doctor import update_pv_string_doctor_sample

                integrate_pv_strings_sample(self)
                update_pv_string_doctor_sample(self)
                self.data["pv_strings"] = get_pv_strings_snapshot(self)
            except Exception:  # noqa: BLE001
                pass
            try:
                from .engines.billing import async_update_daily_billing

                await async_update_daily_billing(
                    self, settle_previous_rates=settle_previous_rates
                )
            except ImportError:
                _LOGGER.debug("GridIQ billing engine module not yet installed")
            self._last_billing_push_ts = dt_util.utcnow()
            self.async_set_updated_data(self.data)

    async def async_run_dispatcher(self) -> None:
        """Execute real-time battery export & inverter control engine."""
        async with self._dispatch_lock:
            try:
                from .engines.dispatcher import async_execute_dispatch

                await async_execute_dispatch(self)
            except ImportError:
                _LOGGER.debug("GridIQ dispatcher engine module not yet installed")
            self.async_set_updated_data(self.data)

    async def async_preconnect_if_needed(self) -> None:
        """Pre-connect On-Grid 90s before a scheduled charge/export half-hour slot."""
        async with self._dispatch_lock:
            try:
                from .engines.dispatcher import async_preconnect_grid

                await async_preconnect_grid(self)
            except ImportError:
                _LOGGER.debug("GridIQ dispatcher engine module not yet installed")
            self.async_set_updated_data(self.data)

    async def async_calculate_overnight_target(self) -> None:
        """Execute overnight target SoC calculation engine."""
        try:
            from .engines.overnight_planner import async_calculate_target

            await async_calculate_target(self)
        except ImportError:
            _LOGGER.debug("GridIQ overnight planner engine module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_run_tariff_simulation(
        self,
        override_export_rates: dict[str, float] | list[float] | None = None,
        test_spike_preset: bool = False,
    ) -> None:
        """Execute 48-hour unified multi-tariff dynamic programming simulator."""
        async with self._sim_lock:
            try:
                from .engines.simulator import async_run_simulation

                await async_run_simulation(
                    self,
                    override_export_rates=override_export_rates,
                    test_spike_preset=test_spike_preset,
                )
            except ImportError:
                _LOGGER.debug("GridIQ tariff simulator engine module not yet installed")
            self.async_set_updated_data(self.data)

    async def async_update_solar_damping(self) -> None:
        """Recalculate hourly Solcast damping multipliers."""
        if not self.solcast_enabled:
            return
        try:
            from .engines.solar_damping import async_recalculate_damping

            await async_recalculate_damping(self)
        except ImportError:
            _LOGGER.debug("GridIQ solar damping engine module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_predict_heatpump_load(self) -> None:
        """Execute 24-hour thermal envelope & weather heat pump prediction."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_predict_hp

            await async_predict_hp(self)
        except ImportError:
            _LOGGER.debug("GridIQ thermal engine module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_run_mpc_loop(self) -> None:
        """Execute 15-minute heat pump MPC flow/room controller."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_run_mpc

            await async_run_mpc(self)
        except ImportError:
            _LOGGER.debug("GridIQ MPC controller module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_handback_mpc(self, *, schedule_retry: bool = True) -> None:
        """One-shot handback to the heat pump's saved settings when MPC is switched off."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_handback_mpc as hp_handback

            await hp_handback(self, schedule_retry=schedule_retry)
        except ImportError:
            _LOGGER.debug("GridIQ MPC handback helper not yet installed")
        self.async_set_updated_data(self.data)

    async def async_optimize_dhw(self) -> None:
        """Execute daily DHW cost & schedule optimizer."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.dhw_engine import async_run_dhw_optimizer

            await async_run_dhw_optimizer(self)
        except ImportError:
            _LOGGER.debug("GridIQ DHW optimizer module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_evaluate_cheap_dhw_and_immersion(self) -> None:
        """Evaluate & trigger/cancel smart-slot or free-energy DHW & immersion boosts."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.dhw_engine import async_evaluate_cheap_slot_dhw_and_immersion

            await async_evaluate_cheap_slot_dhw_and_immersion(self)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GridIQ cheap-slot DHW/immersion check skipped: %s", err)
        self.async_set_updated_data(self.data)

    async def async_trigger_dhw_boost(self) -> None:
        """Trigger immediate DHW cylinder heating boost."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.dhw_engine import async_boost_dhw

            await async_boost_dhw(self)
        except ImportError:
            _LOGGER.debug("GridIQ DHW boost module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_start_decay_test(self, immediate: bool = False) -> None:
        """Arm or start overnight thermal decay calibration test."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_begin_decay_test

            await async_begin_decay_test(self, immediate=immediate)
        except ImportError:
            _LOGGER.debug("GridIQ thermal calibration module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_finish_decay_test(self) -> None:
        """Complete overnight thermal decay test and update rolling Tau."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_complete_decay_test

            await async_complete_decay_test(self)
        except ImportError:
            _LOGGER.debug("GridIQ thermal calibration module not yet installed")
        self.async_set_updated_data(self.data)

    async def async_finish_calibration_test(self) -> None:
        """Complete any active thermal calibration test when its deadline arrives."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_complete_active_calibration_test

            await async_complete_active_calibration_test(self)
        except ImportError:
            await self.async_finish_decay_test()
        self.async_set_updated_data(self.data)

    async def async_cancel_calibration_test(
        self, reason: str = "cancelled", *, schedule_retry: bool = True
    ) -> None:
        """Abort an active thermal calibration test and restore original HVAC state."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_cancel_calibration_test as cancel_cal

            await cancel_cal(self, reason=reason, schedule_retry=schedule_retry)
        except ImportError:
            self.cancel_calibration_deadline()
            self.storage.clear_calibration_test()
            self.controls["cal_test_active"] = False
            await self.storage.async_save()
        self.async_set_updated_data(self.data)

    async def async_recover_calibration_test(self) -> None:
        """Recover or finish a persisted thermal calibration test after an HA restart."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_recover_calibration_test as recover_cal

            await recover_cal(self)
        except ImportError:
            _LOGGER.debug("GridIQ calibration recovery helper not yet installed")

    async def async_run_step_test(self) -> None:
        """Start thermal mass step-response calibration test."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_step_response_test

            await async_step_response_test(self)
        except ImportError:
            pass
        self.async_set_updated_data(self.data)

    async def async_run_emitter_test(self) -> None:
        """Start radiator/UFH emitter output calibration test."""
        if not self.heat_pump_enabled:
            return
        try:
            from .engines.thermal_engine import async_emitter_test

            await async_emitter_test(self)
        except ImportError:
            pass
        self.async_set_updated_data(self.data)
