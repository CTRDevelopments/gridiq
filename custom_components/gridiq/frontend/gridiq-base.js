/**
 * GridIQ Shared Frontend Base Module
 * Exports entity defaults, icon constants, shared CSS, adapter conflict banner/24h log,
 * and GridIQBaseElement.
 */

export const GRIDIQ_DEFAULTS = {
  title: 'GridIQ',
  entities: {
    // Core Battery, Solar & Grid Telemetry
    battery_soc: '',
    battery_power: '',
    battery_charge_power: '',
    battery_discharge_power: '',
    battery_temperature: '',
    battery_capacity: '',
    learned_battery_capacity: '',
    learned_battery_rte: '',
    pv_power: '',
    pv_daily: '',
    grid_power: '',
    grid_import_daily: '',
    grid_export_daily: '',
    grid_switch_position: '',
    grid_switch_debug: '',
    home_power: '',
    daily_usage_hourly: '',
    solcast_today: '',
    solcast_tomorrow: '',
    solar_damping_status: '',
    import_rate_sensor: '',
    export_rate_sensor: '',
    standing_charge_sensor: '',
    phase_l1: '',
    phase_l2: '',
    phase_l3: '',
    heat_pump_power: '',
    hp_thermal_power: '',
    hp_flow_temp: '',
    hp_return_temp: '',
    hp_flow_rate: '',
    hp_compressor_util: '',
    hp_compressor_speed: '',
    hp_flow_target_baseline: '',
    hp_cop_hc: '',
    hp_cop_hwc: '',
    hp_diag_energy_integral: '',
    hp_diag_water_pressure: '',
    hp_diag_compressor_hours: '',
    hp_diag_compressor_starts: '',
    ev_power: '',
    diverter_power: '',
    actual_spend_today: '',
    actual_rebate_today: '',
    net_cost_today: '',
    yesterday_score: '',
    verified_30d_savings: '',
    active_import_rate: '',
    active_export_rate: '',

    // Dispatch & Tariff Engines
    dispatcher_sensor: '',
    overnight_target: '',
    simulator_sensor: '',
    dispatch_command: '',
    phase_assist_status: '',
    smart_loads_status: '',
    free_energy_calendar: '',
    smart_slot_sensor: '',
    smart_charge_switch: '',
    octopus_off_peak: '',

    // Master & Inverter Controls
    dispatcher_enable: '',
    ess_mode: '',
    control_scope: '',
    off_grid_idle_enable: '',
    peak_arbitrage_topup: '',
    gentle_offpeak_charging: '',
    weekly_balance_enabled: '',
    manual_rate_override: '',
    apply_learned_battery: '',
    smart_load_forecaster: '',
    load_forecast_scaling: '',
    load_drift_cap: '',
    daily_auto_optimize_strategy: '',
    strategy_appetite_pct: '',
    hp_quarantine: '',
    tariff_strategy: '',
    offpeak_charge_mode: '',
    solar_forecast_estimate: '',
    inverter_grid_mode: '',
    battery_min_soc: '',

    // Hardware & Tariff Limits
    power_down_calendar: '',
    octoplus_points_entity: '',
    axle_event_entity: '',
    flex_auto_join_octoplus: '',
    flex_event_notifications: '',
    flex_export_bonus_p: '',
    free_energy_cap: '',
    min_target_soc: '',
    max_grid_charge_soc: '',
    max_charge_rate: '',
    max_export_rate: '',
    idle_export_buffer: '',
    peak_buy_price: '',
    offpeak_buy_price: '',
    flat_export_price: '',
    standing_charge: '',
    arbitrage_margin: '',
    battery_wear_cost: '',
    high_soc_dwell_penalty: '',
    round_trip_efficiency: '',
    damping_write_enable: '',
    damping_history: '',
    damping_delta_scale: '',

    // EV Charging Telemetry & Controls (Used by gridiq-ev-card)
    ev_charger_status: '',
    ev_session_energy: '',
    ev_power_l1: '',
    ev_power_l2: '',
    ev_power_l3: '',
    ev_charge_switch: '',
    ev_current_limit: '',
    ev_charger_mode: '',
    ev_display_control_sensor: '',
    ev_status_sensor: '',
    ev2_mode: '',
    ev2_vehicle_override: '',
    ev_dual_priority: '',
    ev2_boost_amps: '',
    ev2_planned_slot_sensor: '',
    ev_detected_vehicle: '',
    ev_session_cost: '',
    ev_smart_slot_hours: '',
    ev_planned_slot_sensor: '',
    ev_automation_enable: '',
    ev_display_control: '',
    ev_allow_smart_tariff_solar: '',
    ev_pause_supplier_for_export: '',
    ev_mode: '',
    ev_vehicle_override: '',
    ev_boost_amps: '',
    ev_solar_buffer_soc: '',
    ev1_target_soc: '',
    ev2_target_soc: '',
    ev3_target_soc: '',
    ev4_target_soc: '',
    ev5_target_soc: '',
    ev6_target_soc: '',

    // Thermal & Heat Pump Telemetry (Used by both cards)
    indoor_temp: '',
    outdoor_temp: '',
    active_target_temp: '',
    predicted_hp: '',
    hp_offpeak_usage: '',
    hp_peak_usage: '',
    home_htc: '',
    design_htc: '',
    design_heat_loss: '',
    home_tau: '',
    home_thermal_mass: '',
    solar_gain_coeff: '',
    solar_calibrator_status: '',
    tau_history: '',
    solar_gain_history: '',
    dhw_result: '',
    dhw_cylinder_temp: '',

    // Thermal & Heat Pump Controls (Used by gridiq-thermal-card)
    heatpump_model: '',
    mpc_master_switch: '',
    dhw_auto_schedule: '',
    solar_cal_armed: '',
    decay_cal_armed: '',
    cal_test_active: '',
    target_temp_offpeak: '',
    target_temp_day: '',
    target_temp_cooling: '',
    target_flow_cooling: '',
    hp_room_mod: '',
    hp_heating_curve: '',
    hp_summer_cutoff: '',
    hp_max_output: '',
    hp_min_elec: '',
    hp_standby_power: '',
    solar_cal_alpha: '',
    dhw_setpoint: '',
    dhw_volume: '',
    diverter_boost_target: '',
    diverter_export_guard: '',
    diverter_status_entity: '',
    hp_operating_state: '',
    dhw_schedule_entity: '',
    dhw_custom_start_hour: '',
    hp_curve_auto_sync: '',
    coupled_thermal_execute: '',
    coupled_adaptive_search: '',
    coupled_max_boost_c: '',
    coupled_max_coast_c: '',
    coupled_min_saving_gbp: '',
    dhw_smart_slot_boost: '',
    diverter_cheap_boost_mode: '',
  },
  rooms: [],
};

const ENTITY_FALLBACK_SUFFIXES = {
  offpeak_charge_mode: ['select.', ['_offpeak_charge_mode', '_off_peak_charge_mode']],
  solar_forecast_estimate: ['select.', ['_solar_forecast_estimate']],
  ev_automation_enable: ['switch.', ['_ev_automation_enable']],
  ev_display_control: ['switch.', ['_evcs_display_control']],
  ev_allow_smart_tariff_solar: ['switch.', ['_ev_allow_solar_on_smart_tariff_car', '_ev_allow_solar_on_iog_car']],
  ev_mode: ['select.', ['_ev_charge_mode']],
  ev_vehicle_override: ['select.', ['_ev_vehicle_selection']],
  ev_boost_amps: ['number.', ['_ev_boost_charge_current']],
  ev_solar_buffer_soc: ['number.', ['_ev_solar_house_battery_buffer']],
  ev1_target_soc: ['number.', ['_ev_vehicle_1_target_soc']],
  ev2_target_soc: ['number.', ['_ev_vehicle_2_target_soc']],
  ev3_target_soc: ['number.', ['_ev_vehicle_3_target_soc']],
  ev4_target_soc: ['number.', ['_ev_vehicle_4_target_soc']],
  ev5_target_soc: ['number.', ['_ev_vehicle_5_target_soc']],
  ev6_target_soc: ['number.', ['_ev_vehicle_6_target_soc']],
  ev_status_sensor: ['sensor.', ['_ev_charging_status']],
  ev_detected_vehicle: ['sensor.', ['_ev_detected_vehicle']],
  ev_session_cost: ['sensor.', ['_ev_session_cost']],
  ev_smart_slot_hours: ['sensor.', ['_ev_smart_slot_hours_used', '_ev_iog_smart_hours_used']],
  ev_planned_slot_sensor: ['binary_sensor.', ['_ev_planned_charge_slot_active']],
  ev_pause_supplier_for_export: ['switch.', ['_ev_pause_supplier_charge_for_high_export']],
  dispatch_command: ['sensor.', ['_inverter_dispatch_command']],
  phase_assist_status: ['sensor.', ['_phase_assist_status']],
  smart_loads_status: ['sensor.', ['_smart_loads_status']],
  inverter_grid_mode: ['select.', ['_inverter_grid_mode']],
  battery_min_soc: ['select.', ['_battery_minimum_reserve_soc']],
  diverter_boost_target: ['select.', ['_solar_diverter_boost_target']],
  diverter_export_guard: ['switch.', ['_solar_diverter_export_guard']],
  dhw_custom_start_hour: ['number.', ['_dhw_custom_start_time']],
  hp_curve_auto_sync: ['switch.', ['_auto_sync_settings_from_heat_pump', '_auto_sync_heating_curve_from_heat_pump']],
  coupled_thermal_execute: ['switch.', ['_coupled_thermal_auto_execute']],
  coupled_adaptive_search: ['switch.', ['_adaptive_heating_dhw_search_sim', '_coupled_adaptive_search']],
  coupled_max_boost_c: ['number.', ['_coupled_max_pre_heat_boost']],
  coupled_max_coast_c: ['number.', ['_coupled_max_peak_coast']],
  coupled_min_saving_gbp: ['number.', ['_coupled_min_daily_saving']],
  dhw_smart_slot_boost: ['switch.', ['_smart_free_energy_dhw_boost', '_dhw_smart_slot_boost']],
  diverter_cheap_boost_mode: ['select.', ['_immersion_boost_on_cheap_free_slots', '_diverter_cheap_boost_mode']],
  max_export_rate: ['number.', ['_max_battery_export_rate']],
  high_soc_dwell_penalty: ['number.', ['_high_soc_dwell_penalty']],
  smart_load_forecaster: ['switch.', ['_smart_load_forecaster']],
  load_forecast_scaling: ['number.', ['_load_forecast_scaling']],
  load_drift_cap: ['number.', ['_load_drift_cap', '_live_load_drift_cap']],
  daily_auto_optimize_strategy: ['switch.', ['_daily_auto_optimize_strategy']],
  strategy_appetite_pct: ['number.', ['_strategy_appetite_pct', '_strategy_risk_profit_appetite']],
};

export const HOUR_NAMES = [
  '12am', '1am', '2am', '3am', '4am', '5am', '6am', '7am', '8am', '9am', '10am', '11am',
  '12pm', '1pm', '2pm', '3pm', '4pm', '5pm', '6pm', '7pm', '8pm', '9pm', '10pm', '11pm',
];

export const SOLCAST_POLL_LABELS = {
  disabled: 'Disabled (Solcast Auto)',
  '30m': 'Every 30 min',
  '60m_at_30': 'Hourly at :30',
  '60m_daylight': 'Hourly :30 (Daylight)',
  '120m_daylight': 'Every 2h (Daylight)',
  '240m_daylight': 'Every 4h (Daylight)',
};

export const RATE_BADGE_SVGS = {
  export: '<svg viewBox="0 0 24 24"><path d="M5 12l1.41 1.41L11 8.83V20h2V8.83l4.59 4.58L19 12l-7-7-7 7z"/></svg>',
  peak: '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>',
  charge: '<svg viewBox="0 0 24 24"><path d="M19 12l-1.41-1.41L13 15.17V4h-2v11.17l-4.59-4.58L5 12l7 7 7-7z"/></svg>',
};

export const WINDOW_BADGE_SVGS = {
  offpeak: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.39 5.39 0 0 1-4.4 2.26 5.4 5.4 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>',
  intelligent: '<svg viewBox="0 0 24 24"><path d="M11 21h-1l1-7H7.5c-.58 0-.57-.32-.38-.66l.1-.16L12.5 3h1l-1 7h3.51c.49 0 .56.33.47.51l-.07.15L11 21zm7.5-15.5L17 4l-1.5 1.5L14 7l1.5 1.5L17 10l1.5-1.5L20 7l-1.5-1.5z"/></svg>',
  free: '<svg viewBox="0 0 24 24"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8L12 2z"/></svg>',
  power_up: '<svg viewBox="0 0 24 24"><path d="M19 12l-1.41-1.41L13 15.17V4h-2v11.17l-4.59-4.58L5 12l7 7 7-7z"/></svg>',
  power_down: '<svg viewBox="0 0 24 24"><path d="M5 12l1.41 1.41L11 8.83V20h2V8.83l4.59 4.58L19 12l-7-7-7 7z"/></svg>',
  vpp_yield: '<svg viewBox="0 0 24 24"><path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z"/></svg>',
  peak_topup: '<svg viewBox="0 0 24 24"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
  peak: '<svg viewBox="0 0 24 24"><path d="M5 12l1.41 1.41L11 8.83V20h2V8.83l4.59 4.58L19 12l-7-7-7 7z"/></svg>',
};

const ADAPTER_LABELS = {
  inverter: 'Inverter',
  ev: 'EV Charger',
  thermal: 'Heat Pump',
};

const CONFLICT_KIND_META = {
  external_change: { label: 'External Change', cls: 'ac-kind-warn' },
  tug_of_war: { label: 'Tug-of-War', cls: 'ac-kind-crit' },
  not_received: { label: 'Not Received', cls: 'ac-kind-warn' },
  reverted: { label: 'Reverted', cls: 'ac-kind-warn' },
};

// =============================================================================
// SHARED BASE CLASS (AUTO-DISCOVERY, ADAPTER CONFLICT MONITOR & PERSISTENT SHELL)
// =============================================================================
export class GridIQBaseElement extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {
      ...GRIDIQ_DEFAULTS,
      entities: { ...GRIDIQ_DEFAULTS.entities },
      rooms: [...GRIDIQ_DEFAULTS.rooms],
    };
    this._userYamlEntities = {};
    this._userYamlRooms = null;
    this._hass = null;
    this._isSliding = false;
    this._isPointerDown = false;
    this._pendingHassRender = false;
    this._lastWatchedSig = '';
    this._shellKey = '';
    this._wsLoaded = false;
    this._wsLoading = false;
    this._nativeMode = false;
    this._wsMeta = {};
    this._wsError = null;
    this._wsRetries = 0;

    // Shared Adapter Conflict & 24h Log state
    this._adapterEventsData = null;
    this._batteryLearningData = null;
    this._adapterEventsSig = '';
    this._adapterEventsFetching = false;
    this._adapterEventsLastFetchMs = 0;
    this._adapterBannerExpanded = false;
    this._adapterLogOpen = false;
    this._adapterScope = null; // null = all (Energy card), 'ev', or 'thermal'

    this._onPointerRelease = () => {
      if (!this._isPointerDown) return;
      this._isPointerDown = false;
      if (this._pendingHassRender) {
        this._pendingHassRender = false;
        this._handleHassRender();
      }
    };
  }

  connectedCallback() {
    window.addEventListener('pointerup', this._onPointerRelease, true);
    window.addEventListener('pointercancel', this._onPointerRelease, true);
  }

  disconnectedCallback() {
    window.removeEventListener('pointerup', this._onPointerRelease, true);
    window.removeEventListener('pointercancel', this._onPointerRelease, true);
  }

  _bindShellPointerGuard() {
    if (this._shellPointerBound) return;
    this._shellPointerBound = true;
    this.shadowRoot.addEventListener('pointerdown', () => {
      this._isPointerDown = true;
    });
  }

  _getCurrency() {
    const raw = (this._wsMeta && this._wsMeta.currency) || null;
    if (raw && typeof raw === 'object' && raw.symbol) {
      return {
        code: String(raw.code || 'GBP'),
        symbol: String(raw.symbol || '£'),
        minor_unit: String(raw.minor_unit || 'p'),
        minor_per_major: Number(raw.minor_per_major || 100),
        symbol_after: Boolean(raw.symbol_after),
      };
    }
    return { code: 'GBP', symbol: '£', minor_unit: 'p', minor_per_major: 100, symbol_after: false };
  }

  _curSym() {
    return this._getCurrency().symbol;
  }

  _curMinor() {
    return this._getCurrency().minor_unit;
  }

  _formatMoney(v, decimals = 2) {
    const c = this._getCurrency();
    const num = Number(v || 0);
    const sign = num < 0 ? '-' : '';
    const mag = Math.abs(num).toFixed(decimals);
    return c.symbol_after ? `${sign}${mag} ${c.symbol}` : `${sign}${c.symbol}${mag}`;
  }

  _formatSignedMoney(v, decimals = 2, showPlus = false) {
    const c = this._getCurrency();
    const num = Number(v || 0);
    const sign = num < 0 ? '-' : (showPlus && num >= 0 ? '+' : '');
    const mag = Math.abs(num).toFixed(decimals);
    return c.symbol_after ? `${sign}${mag} ${c.symbol}` : `${sign}${c.symbol}${mag}`;
  }

  _formatRateMinor(v, decimals = 1, perKwh = false) {
    const c = this._getCurrency();
    const num = Number(v || 0);
    const sep = c.minor_unit.length > 1 ? ' ' : '';
    return `${num.toFixed(decimals)}${sep}${c.minor_unit}${perKwh ? '/kWh' : ''}`;
  }

  _escHtml(raw) {
    return String(raw == null ? '' : raw)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  _resolveEntityId(key) {
    const LEGACY_ALIASES = {
      diverter_power: 'eddi_power',
      import_rate_sensor: 'agile_import_rates',
      export_rate_sensor: 'agile_export_rates',
      smart_slot_sensor: 'intelligent_dispatching',
      smart_charge_switch: 'intelligent_smart_charge_switch',
    };
    const configured = this._config.entities[key] || (LEGACY_ALIASES[key] ? this._config.entities[LEGACY_ALIASES[key]] : '');
    if (configured) return configured;

    const spec = ENTITY_FALLBACK_SUFFIXES[key];
    if (!spec || !this._hass || !this._hass.states) return '';

    const [prefix, rawSuffixes] = spec;
    const suffixes = Array.isArray(rawSuffixes) ? rawSuffixes : [rawSuffixes];
    const allIds = Object.keys(this._hass.states);

    for (let i = 0; i < suffixes.length; i++) {
      const suffix = suffixes[i];
      const match =
        allIds.find((id) => id.startsWith(prefix) && id.includes('gridiq') && id.endsWith(suffix)) ||
        allIds.find((id) => id.startsWith(prefix) && id.endsWith(suffix));
      if (match) {
        this._config.entities[key] = match;
        return match;
      }
    }
    return '';
  }

  _computeWatchedSignature(keys = [], rawEntityIds = []) {
    if (!this._hass) return '';
    const states = this._hass.states;
    const parts = [];
    for (let i = 0; i < keys.length; i++) {
      const eid = this._resolveEntityId(keys[i]);
      if (!eid) continue;
      const st = states[eid];
      parts.push(st ? `${eid}=${st.state}@${st.last_updated}` : `${eid}=_`);
    }
    for (let i = 0; i < rawEntityIds.length; i++) {
      const eid = rawEntityIds[i];
      if (!eid) continue;
      const st = states[eid];
      parts.push(st ? `${eid}=${st.state}@${st.last_updated}` : `${eid}=_`);
    }
    return parts.join('|');
  }

  _isEditingInput() {
    const activeEl = this.shadowRoot && this.shadowRoot.activeElement;
    return Boolean(activeEl && ['INPUT', 'SELECT'].includes(activeEl.tagName));
  }

  _handleHassRender() {
    if (typeof this._render === 'function') this._render();
  }

  async _fetchIntegrationConfig() {
    if (!this._hass || this._wsLoaded || this._wsLoading) return;
    this._wsLoading = true;

    try {
      const payload = { type: 'gridiq/get_config' };
      if (this._config.entry_id) payload.entry_id = this._config.entry_id;

      const res = await this._hass.callWS(payload);
      if (res && res.entities) {
        this._nativeMode = true;
        this._wsError = null;
        this._wsMeta = res;
        if (res.adapter_health && typeof res.adapter_health === 'object') {
          this._adapterEventsData = res.adapter_health;
          this._adapterEventsLastFetchMs = Date.now();
        }
        if (res.battery_learning && typeof res.battery_learning === 'object') {
          this._batteryLearningData = res.battery_learning;
        }
        this._config = {
          ...this._config,
          entities: {
            ...res.entities,
            ...this._userYamlEntities,
          },
          rooms: this._userYamlRooms !== null ? this._userYamlRooms : (res.rooms || []),
        };
        this._wsLoaded = true;
        this._wsLoading = false;
        this._lastWatchedSig = '';

        if (typeof this._histLastFetchMs !== 'undefined') this._histLastFetchMs = 0;
        if (typeof this._solarLastFetchMs !== 'undefined') this._solarLastFetchMs = 0;
        if (typeof this._calLastFetchMs !== 'undefined') this._calLastFetchMs = 0;
        if (typeof this._thermalHistLastFetchMs !== 'undefined') this._thermalHistLastFetchMs = 0;
        if (typeof this._evHistLastFetchMs !== 'undefined') this._evHistLastFetchMs = 0;
        if (typeof this._fetchHourlySolar === 'function') this._fetchHourlySolar(true);
        if (typeof this._fetchTodayHistory === 'function') this._fetchTodayHistory(true);
        if (typeof this._fetchCalendarEvents === 'function') this._fetchCalendarEvents(true);
        if (typeof this._fetchThermalHistory === 'function') this._fetchThermalHistory(true);
        if (typeof this._fetchEvHistory === 'function') this._fetchEvHistory(true);

        this._render(true);
        return;
      }
      this._wsError = 'empty_response';
    } catch (err) {
      const code = err && err.code ? String(err.code) : '';
      const msg = err && err.message ? String(err.message) : '';
      this._wsError = [code, msg].filter(Boolean).join(': ') || String(err || 'ws_error');
      console.warn('[GridIQ] gridiq/get_config failed; falling back to YAML/empty defaults:', err);
    }

    this._wsLoading = false;
    if (this._wsRetries < 3) {
      this._wsRetries += 1;
      setTimeout(() => {
        if (!this._nativeMode && this._hass) this._fetchIntegrationConfig();
      }, 2500);
    } else {
      this._wsLoaded = true;
    }
    this._lastWatchedSig = '';
    this._render(true);
  }

  // ---------------------------------------------------------------------------
  // SHARED ADAPTER CONFLICT MONITOR & 24-HOUR LOG (ENERGY / EV / THERMAL)
  // ---------------------------------------------------------------------------
  _getAdapterHealthSig(watchSensorKey = 'dispatcher_sensor') {
    const ts = this._attr(watchSensorKey, 'adapter_health_ts', 0) || 0;
    const act = this._attr(watchSensorKey, 'adapter_active_warnings', 0) || 0;
    const tot = this._attr(watchSensorKey, 'adapter_log_count_24h', 0) || 0;
    const localCount = this._adapterEventsData ? (this._adapterEventsData.active_count || 0) : 0;
    return `${ts}:${act}:${tot}:${localCount}:${this._adapterBannerExpanded ? 1 : 0}:${this._adapterLogOpen ? 1 : 0}`;
  }

  async _fetchAdapterEvents(force = false, scope = null, watchSensorKey = 'dispatcher_sensor') {
    if (!this._hass || this._wsLoading || !this._nativeMode) return;
    if (!force && this._adapterEventsFetching) return;

    const effScope = scope !== undefined ? scope : this._adapterScope;
    const revSig = `${this._attr(watchSensorKey, 'adapter_health_ts', 0)}|${this._attr(watchSensorKey, 'adapter_active_warnings', 0)}|${this._attr(watchSensorKey, 'adapter_log_count_24h', 0)}`;
    const nowMs = Date.now();
    if (
      !force &&
      this._adapterEventsData &&
      this._adapterEventsSig === revSig &&
      nowMs - this._adapterEventsLastFetchMs < 60000
    ) {
      return;
    }

    this._adapterEventsFetching = true;
    try {
      const msg = { type: 'gridiq/get_adapter_events' };
      if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
      if (effScope) msg.adapter = effScope;
      const res = await this._hass.callWS(msg);
      if (res && typeof res === 'object') {
        this._adapterEventsData = res;
        this._adapterEventsSig = revSig;
        this._adapterEventsLastFetchMs = Date.now();
        if (!this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      }
    } catch (e) {
      this._adapterEventsLastFetchMs = Date.now();
    } finally {
      this._adapterEventsFetching = false;
    }
  }

  _getScopedAdapterData(scope = null) {
    const raw = this._adapterEventsData || (this._wsMeta && this._wsMeta.adapter_health) || null;
    if (!raw || typeof raw !== 'object') {
      return { active: [], events24h: [], events90d: [], watchedCount: 0, gridOutages: null };
    }
    const filterFn = (ev) => Boolean(ev && (!scope || ev.adapter === scope));
    const events24h = (Array.isArray(raw.events_24h) ? raw.events_24h : []).filter(filterFn);
    const events90d = (Array.isArray(raw.events_90d) ? raw.events_90d : events24h).filter(filterFn);
    const activeFromList = events24h.filter((ev) => ev.status === 'active');
    const active = activeFromList.length
      ? activeFromList
      : (Array.isArray(raw.active_warnings) ? raw.active_warnings : []).filter(filterFn);
    return {
      active,
      events24h,
      events90d,
      watchedCount: Number(raw.watched_count || 0),
      gridOutages: (raw.grid_outages && typeof raw.grid_outages === 'object') ? raw.grid_outages : null,
    };
  }

  _renderAdapterWarningBanner(scope = null) {
    const { active } = this._getScopedAdapterData(scope);
    if (!active.length) return '';

    const hasCritical = active.some((ev) => ev.severity === 'critical' || ev.kind === 'tug_of_war');
    const expanded = Boolean(this._adapterBannerExpanded);

    let headline = '';
    let subline = '';
    if (active.length === 1) {
      const ev = active[0];
      const adapterName = ADAPTER_LABELS[ev.adapter] || ev.adapter || 'Adapter';
      const kindMeta = CONFLICT_KIND_META[ev.kind] || { label: 'Setting Conflict' };
      const cntTxt = Number(ev.count || 1) > 1 ? ` (×${ev.count})` : '';
      headline = `${this._escHtml(adapterName)} · ${this._escHtml(kindMeta.label)}${cntTxt}: ${this._escHtml(ev.entity_label)}`;
      subline = `${this._escHtml(ev.expected)} → ${this._escHtml(ev.actual)} · ${this._escHtml(ev.source)}`;
    } else {
      const names = [...new Set(active.map((ev) => ADAPTER_LABELS[ev.adapter] || ev.adapter))];
      headline = `${active.length} Adapter Warning${active.length === 1 ? '' : 's'} Active`;
      subline = `Affected: ${this._escHtml(names.join(', '))} · Click to inspect or dismiss`;
    }

    const detailsHtml = expanded
      ? `
        <div class="ac-details">
          ${active.map((ev) => {
            const adapterName = ADAPTER_LABELS[ev.adapter] || ev.adapter || 'Adapter';
            const kindMeta = CONFLICT_KIND_META[ev.kind] || { label: 'Conflict', cls: 'ac-kind-warn' };
            const cnt = Number(ev.count || 1);
            const timeStr = cnt > 1 && ev.first_seen && ev.last_seen && ev.first_seen !== ev.last_seen
              ? `${this._escHtml(ev.first_seen)}–${this._escHtml(ev.last_seen)} · ×${cnt}`
              : `${this._escHtml(ev.last_seen || ev.first_seen || '')}${cnt > 1 ? ` · ×${cnt}` : ''}`;
            return `
              <div class="ac-item">
                <div class="ac-item-top">
                  <div class="ac-item-tags">
                    <span class="ac-tag-adapter">${this._escHtml(adapterName)}</span>
                    <span class="ac-tag-kind ${kindMeta.cls}">${this._escHtml(kindMeta.label)}</span>
                    <span class="ac-item-label">${this._escHtml(ev.entity_label)}</span>
                  </div>
                  <span class="ac-item-time">${timeStr}</span>
                </div>
                <div class="ac-item-meta">
                  <span>GridIQ: <strong>${this._escHtml(ev.expected)}</strong> → Live: <strong>${this._escHtml(ev.actual)}</strong></span>
                  <span>Source: <strong>${this._escHtml(ev.source)}</strong></span>
                </div>
                <div class="ac-item-entity">${this._escHtml(ev.entity_id)}</div>
                <div class="ac-item-actions">
                  <button type="button" class="ac-btn ac-btn-primary" data-ac-reapply="${this._escHtml(ev.adapter || '')}">Re-apply GridIQ Now</button>
                  <button type="button" class="ac-btn" data-ac-dismiss="${this._escHtml(ev.id || '')}" data-ac-scope="${this._escHtml(scope || '')}">Dismiss Warning</button>
                </div>
              </div>
            `;
          }).join('')}
          ${active.length > 1 ? `
            <div class="ac-footer-actions">
              <button type="button" class="ac-btn ac-btn-primary" data-ac-reapply="${this._escHtml(scope || '')}">Re-apply All</button>
              <button type="button" class="ac-btn" data-ac-dismiss-all="${this._escHtml(scope || '')}">Dismiss All Warnings</button>
            </div>
          ` : ''}
        </div>
      `
      : '';

    return `
      <div class="ac-banner ${hasCritical ? 'ac-crit' : 'ac-warn'} ${expanded ? 'open' : ''}">
        <button type="button" class="ac-head" data-ac-toggle-banner aria-expanded="${expanded ? 'true' : 'false'}">
          <div class="ac-dot"></div>
          <div class="ac-head-text">
            <div class="ac-title">${headline}</div>
            <div class="ac-sub">${subline}</div>
          </div>
          <span class="ac-chev-pill">${expanded ? 'Hide ▴' : 'Inspect ▾'}</span>
        </button>
        ${detailsHtml}
      </div>
    `;
  }

  _renderAdapterLogDrawer(scope = null) {
    if (!this._nativeMode) return '';
    const { active, events24h, events90d, watchedCount, gridOutages } = this._getScopedAdapterData(scope);
    const isOpen = Boolean(this._adapterLogOpen);
    const logWindow = this._adapterLogWindow === '90d' ? '90d' : '24h';
    const shownEvents = logWindow === '90d' ? events90d : events24h;
    const outages90d = (gridOutages && Array.isArray(gridOutages.outages_90d)) ? gridOutages.outages_90d : [];
    const outageActive = Boolean(gridOutages && gridOutages.active);
    const showOutages = !scope && Boolean((gridOutages && gridOutages.sensor_configured) || outages90d.length > 0 || outageActive);

    let statusPillHtml = '';
    if (outageActive) {
      statusPillHtml = '<span class="var-pill var-behind">Grid Outage Active</span>';
    } else if (active.length > 0) {
      statusPillHtml = `<span class="var-pill var-behind">${active.length} Active</span>`;
    } else if (shownEvents.length > 0) {
      statusPillHtml = `<span class="var-pill var-amber">${shownEvents.length} in ${logWindow}</span>`;
    } else if (showOutages && outages90d.length > 0) {
      statusPillHtml = `<span class="var-pill var-cyan">${outages90d.length} Outage${outages90d.length === 1 ? '' : 's'} (90d)</span>`;
    } else {
      statusPillHtml = '<span class="var-pill var-ahead">Healthy · 0 events</span>';
    }

    const outageSectionHtml = showOutages
      ? (() => {
          const lastO = gridOutages && gridOutages.last_outage;
          const actO = gridOutages && gridOutages.active_outage;
          const sumTxt = outageActive && actO
            ? `LIVE OUTAGE · ${this._escHtml(actO.duration_label || '0s')} elapsed · ${Number(actO.backed_up_kwh || 0).toFixed(2)} kWh backed up`
            : (lastO
                ? `Last loss: ${this._escHtml(lastO.start_label || '')} (${this._escHtml(lastO.duration_label || '')}) · ${outages90d.length} in 90d (${this._escHtml(gridOutages.total_duration_90d_label || '0s')} · ${Number(gridOutages.total_backed_up_kwh_90d || 0).toFixed(2)} kWh protected)`
                : 'No utility power outages recorded in the last 90 days.');
          const rowsHtml = outages90d.length
            ? `<div class="ac-log-list" style="margin-top:6px;">${outages90d.slice(0, 25).map((o) => {
                const socTxt = (o.start_soc_pct != null && o.end_soc_pct != null)
                  ? `SoC ${Number(o.start_soc_pct).toFixed(0)}% → ${Number(o.end_soc_pct).toFixed(0)}%`
                  : '';
                return `
                  <div class="ac-log-row">
                    <div class="ac-log-row-top">
                      <div class="ac-item-tags">
                        <span class="ac-tag-adapter">Grid Outage</span>
                        <span class="ac-tag-kind ac-kind-warn">${this._escHtml(o.duration_label || `${o.duration_sec || 0}s`)}</span>
                        <span class="ac-item-label">${this._escHtml(o.start_label || '')}</span>
                      </div>
                      <span class="ac-item-time">${Number(o.backed_up_kwh || 0).toFixed(2)} kWh backed up</span>
                    </div>
                    <div class="ac-item-meta">
                      <span>Peak ${Number(o.peak_home_kw || 0).toFixed(1)} kW${socTxt ? ` · ${socTxt}` : ''}</span>
                      <span>${this._escHtml(o.trigger_state || '')}</span>
                    </div>
                  </div>
                `;
              }).join('')}</div>`
            : '';
          return `
            <div style="margin-bottom:10px;padding-bottom:10px;border-bottom:1px solid rgba(255,255,255,0.08);">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
                <span style="font-size:11.5px;font-weight:700;color:#e2e8f0;">Grid Outages (90-Day Backup Record)</span>
                ${outages90d.length ? '<button type="button" class="ac-btn" data-outage-clear>Clear Outages</button>' : ''}
              </div>
              <div style="font-size:11px;color:rgba(255,255,255,0.68);">${sumTxt}</div>
              ${rowsHtml}
            </div>
          `;
        })()
      : '';

    const bodyHtml = isOpen
      ? `
        <div class="ac-log-body">
          ${outageSectionHtml}
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
            <span style="font-size:11.5px;font-weight:700;color:#e2e8f0;">Adapter Control Log</span>
            <div style="display:flex;gap:4px;">
              <button type="button" class="ac-btn ${logWindow === '24h' ? 'ac-btn-primary' : ''}" data-ac-window="24h">24h (${events24h.length})</button>
              <button type="button" class="ac-btn ${logWindow === '90d' ? 'ac-btn-primary' : ''}" data-ac-window="90d">90d (${events90d.length})</button>
            </div>
          </div>
          ${shownEvents.length ? `
            <div class="ac-log-list">
              ${shownEvents.map((ev) => {
                const adapterName = ADAPTER_LABELS[ev.adapter] || ev.adapter || 'Adapter';
                const kindMeta = CONFLICT_KIND_META[ev.kind] || { label: 'Conflict', cls: 'ac-kind-warn' };
                const cnt = Number(ev.count || 1);
                const statusTxt = ev.status === 'active'
                  ? 'Active'
                  : (ev.status === 'resolved' ? `Resolved${ev.resolved_at ? ` ${ev.resolved_at}` : ''}` : 'Dismissed');
                const statusCls = ev.status === 'active'
                  ? 'ac-st-active'
                  : (ev.status === 'resolved' ? 'ac-st-resolved' : 'ac-st-dismissed');
                const timeStr = cnt > 1 && ev.first_seen && ev.last_seen && ev.first_seen !== ev.last_seen
                  ? `${this._escHtml(ev.first_seen)}–${this._escHtml(ev.last_seen)} · ×${cnt}`
                  : `${this._escHtml(ev.last_seen || ev.first_seen || '')}${cnt > 1 ? ` · ×${cnt}` : ''}`;
                return `
                  <div class="ac-log-row">
                    <div class="ac-log-row-top">
                      <div class="ac-item-tags">
                        <span class="ac-tag-adapter">${this._escHtml(adapterName)}</span>
                        <span class="ac-tag-kind ${kindMeta.cls}">${this._escHtml(kindMeta.label)}</span>
                        <span class="ac-item-label">${this._escHtml(ev.entity_label)}</span>
                      </div>
                      <div class="ac-item-tags">
                        <span class="ac-status-pill ${statusCls}">${this._escHtml(statusTxt)}</span>
                        <span class="ac-item-time">${timeStr}</span>
                      </div>
                    </div>
                    <div class="ac-item-meta">
                      <span>${this._escHtml(ev.expected)} → <strong>${this._escHtml(ev.actual)}</strong></span>
                      <span>${this._escHtml(ev.source)}</span>
                    </div>
                  </div>
                `;
              }).join('')}
            </div>
          ` : `<div class="ac-log-empty">All ${watchedCount} monitored adapter control${watchedCount === 1 ? '' : 's'} matched GridIQ over the last ${logWindow === '90d' ? '90 days' : '24 hours'}.</div>`}
          <div class="ac-log-footer">
            <span class="ac-log-count">Monitoring <strong>${watchedCount}</strong> control entit${watchedCount === 1 ? 'y' : 'ies'} (warn-only)</span>
            <div class="ac-log-btns">
              <button type="button" class="ac-btn" data-ac-refresh="${this._escHtml(scope || '')}">Refresh</button>
              ${events90d.length ? '<button type="button" class="ac-btn" data-ac-clear-log>Clear Log</button>' : ''}
            </div>
          </div>
        </div>
      `
      : '';

    return `
      <div class="ac-log-drawer ${isOpen ? 'open' : ''}">
        <button type="button" class="ac-log-toggle" data-ac-toggle-log aria-expanded="${isOpen ? 'true' : 'false'}">
          <div class="ac-log-left">
            <span class="ac-log-title">Adapter Health &amp; Log (${logWindow})</span>
            ${statusPillHtml}
          </div>
          <span class="ac-log-chev">${isOpen ? '▴' : '▾'}</span>
        </button>
        ${bodyHtml}
      </div>
    `;
  }

  async _handleGridOutageAction(action, outageId = '') {
    if (!this._hass) return;
    const msg = { type: 'gridiq/grid_outage_action', action };
    if (outageId) msg.outage_id = outageId;
    if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
    try {
      const res = await this._hass.callWS(msg);
      if (res && res.grid_outages) {
        if (this._adapterEventsData) this._adapterEventsData.grid_outages = res.grid_outages;
        if (this._wsMeta && this._wsMeta.adapter_health) this._wsMeta.adapter_health.grid_outages = res.grid_outages;
      }
      this._lastWatchedSig = '';
      this._render(true);
    } catch (_err) {
      // Ignore transient WS errors
    }
  }

  async _handleAdapterAction(action, param = '', scope = '') {
    if (!this._hass) return;
    const entryId = this._wsMeta && this._wsMeta.entry_id ? this._wsMeta.entry_id : undefined;
    try {
      let res = null;
      if (action === 'dismiss') {
        const msg = { type: 'gridiq/dismiss_adapter_events' };
        if (entryId) msg.entry_id = entryId;
        if (param) msg.event_id = param;
        if (scope) msg.adapter = scope;
        res = await this._hass.callWS(msg);
      } else if (action === 'dismiss_all') {
        const msg = { type: 'gridiq/dismiss_adapter_events' };
        if (entryId) msg.entry_id = entryId;
        if (param) msg.adapter = param;
        res = await this._hass.callWS(msg);
        this._adapterBannerExpanded = false;
      } else if (action === 'reapply') {
        const msg = { type: 'gridiq/reapply_adapter' };
        if (entryId) msg.entry_id = entryId;
        if (param) msg.adapter = param;
        res = await this._hass.callWS(msg);
      } else if (action === 'clear_log') {
        const msg = { type: 'gridiq/clear_adapter_events' };
        if (entryId) msg.entry_id = entryId;
        res = await this._hass.callWS(msg);
        this._adapterBannerExpanded = false;
      } else if (action === 'refresh') {
        await this._fetchAdapterEvents(true, param || this._adapterScope);
        return;
      }
      if (res && typeof res === 'object') {
        this._adapterEventsData = res;
        this._adapterEventsLastFetchMs = Date.now();
        this._lastWatchedSig = '';
        this._render();
      }
    } catch (err) {
      console.warn('[GridIQ] Adapter monitor action failed:', action, err);
    }
  }

  _st(key) {
    if (!this._hass) return null;
    const eid = this._resolveEntityId(key);
    return eid ? this._hass.states[eid] || null : null;
  }

  _num(key, fallback = 0) {
    const s = this._st(key);
    if (!s || s.state === 'unknown' || s.state === 'unavailable') return fallback;
    const rawStr = String(s.state).trim();
    const v = parseFloat(rawStr.replace(/[£$€°C]/g, ''));
    if (Number.isFinite(v)) return v;

    if (key === 'grid_switch_position') {
      const norm = rawStr.toLowerCase();
      if (norm.includes('inverter') || norm.includes('off_grid') || norm.includes('off-grid')) return 2;
      if (norm.includes('charger')) return 1;
      if (norm === 'on' || norm.includes('on_grid') || norm.includes('on-grid')) return 3;
      if (norm === 'off') return 4;
    }
    return fallback;
  }

  _rawNum(entityId, fallback = 0) {
    if (!this._hass) return fallback;
    const s = this._hass.states[entityId];
    if (!s || s.state === 'unknown' || s.state === 'unavailable') return fallback;
    const v = parseFloat(String(s.state).replace(/[£$€°C]/g, ''));
    return Number.isFinite(v) ? v : fallback;
  }

  _readKw(key) {
    const s = this._st(key);
    if (!s || s.state === 'unknown' || s.state === 'unavailable') return 0;
    const raw = parseFloat(String(s.state).replace(/[£$€]/g, ''));
    if (!Number.isFinite(raw)) return 0;
    const unit = String((s.attributes && s.attributes.unit_of_measurement) || '').trim().toLowerCase();
    if (unit === 'kw') return raw;
    if (unit === 'w') return raw / 1000;
    return Math.abs(raw) > 50 ? raw / 1000 : raw;
  }

  _fmtWattsOrKw(kw, decimals = 2) {
    const num = Number(kw || 0);
    if (!Number.isFinite(num)) return '0 W';
    const absKw = Math.abs(num);
    if (absKw >= 1.0) return `${absKw.toFixed(decimals)} kW`;
    return `${Math.round(absKw * 1000)} W`;
  }

  _fmtSignedWattsOrKw(kw, decimals = 2) {
    const num = Number(kw || 0);
    if (!Number.isFinite(num) || Math.abs(num) < 0.0005) return '0 W';
    const sign = num > 0 ? '+' : '-';
    return `${sign}${this._fmtWattsOrKw(num, decimals)}`;
  }

  _readBatteryPowerKw() {
    // Returns GridIQ internal sign convention: >0 charging, <0 discharging.
    const bt = (this._wsMeta && this._wsMeta.battery_telemetry) || {};
    const invertBatt = Boolean(bt.invert_battery_power);
    const hasSingleCfg = Boolean(
      bt.has_single_battery_power
      || (this._config && this._config.entities && this._config.entities.battery_power)
    );
    const chgEid = this._resolveEntityId('battery_charge_power');
    const disEid = this._resolveEntityId('battery_discharge_power');
    if (!bt.has_single_battery_power && (chgEid || disEid)) {
      const chgKw = chgEid ? Math.abs(this._readKw('battery_charge_power')) : 0;
      const disKw = disEid ? Math.abs(this._readKw('battery_discharge_power')) : 0;
      const netKw = invertBatt ? (disKw - chgKw) : (chgKw - disKw);
      return Math.round(netKw * 1000) / 1000;
    }
    if (hasSingleCfg) {
      const rawKw = this._readKw('battery_power');
      const signed = invertBatt ? -rawKw : rawKw;
      return signed === 0 ? 0 : Math.round(signed * 1000) / 1000;
    }
    if (this._hass && this._hass.states) {
      const allIds = Object.keys(this._hass.states);
      const nativeId = allIds.find((id) => id.startsWith('sensor.') && id.includes('gridiq') && id.endsWith('_battery_power'));
      if (nativeId) {
        const s = this._hass.states[nativeId];
        if (s && s.state !== 'unknown' && s.state !== 'unavailable') {
          const val = parseFloat(String(s.state));
          if (Number.isFinite(val)) {
            const unit = String((s.attributes && s.attributes.unit_of_measurement) || '').trim().toLowerCase();
            const kw = unit === 'w' ? val / 1000 : (unit === 'kw' ? val : (Math.abs(val) > 50 ? val / 1000 : val));
            return -kw === 0 ? 0 : Math.round(-kw * 1000) / 1000;
          }
        }
      }
    }
    return 0;
  }

  _str(key, fallback = '') {
    const s = this._st(key);
    if (!s || s.state === 'unknown' || s.state === 'unavailable') return fallback;
    return String(s.state);
  }

  _isOn(key) {
    return this._str(key, 'off').toLowerCase() === 'on';
  }

  _attr(key, attrName, fallback = null) {
    const s = this._st(key);
    if (!s || !s.attributes) return fallback;
    return s.attributes[attrName] !== undefined ? s.attributes[attrName] : fallback;
  }

  _callService(domain, service, data = {}) {
    if (!this._hass) return;
    this._hass.callService(domain, service, data);
  }

  _navigatePath(path) {
    window.history.pushState(null, '', path);
    window.dispatchEvent(new Event('location-changed'));
  }

  _toggleEntity(key) {
    const eid = this._resolveEntityId(key);
    if (!eid || !this._hass) {
      console.warn(`[GridIQ] Unable to resolve entity for toggle key "${key}"`);
      return;
    }
    const domain = eid.split('.')[0];
    const targetDomain = domain === 'switch' ? 'switch' : (domain === 'input_boolean' ? 'input_boolean' : 'homeassistant');
    const st = this._hass.states[eid];
    const isCurrentlyOn = st && String(st.state).toLowerCase() === 'on';
    const service = targetDomain === 'homeassistant' ? 'toggle' : (isCurrentlyOn ? 'turn_off' : 'turn_on');
    this._lastWatchedSig = '';
    this._callService(targetDomain, service, { entity_id: eid });
  }

  _setNumber(key, value) {
    const eid = this._resolveEntityId(key);
    if (!eid) return;
    const domain = eid.split('.')[0];
    const targetDomain = domain === 'number' ? 'number' : 'input_number';
    this._callService(targetDomain, 'set_value', { entity_id: eid, value: Number(value) });
  }

  _setSelect(key, option) {
    const eid = this._resolveEntityId(key);
    if (!eid) return;
    const domain = eid.split('.')[0];
    const targetDomain = domain === 'select' ? 'select' : 'input_select';
    this._lastWatchedSig = '';
    this._callService(targetDomain, 'select_option', { entity_id: eid, option });
  }

  _triggerAction(btnKey, fallbackSvc) {
    const btnEid = btnKey ? this._resolveEntityId(btnKey) : null;
    if (btnEid && btnEid.startsWith('button.')) {
      this._callService('button', 'press', { entity_id: btnEid });
      return;
    }
    if (fallbackSvc && fallbackSvc.includes('.')) {
      const [domain, service] = fallbackSvc.split('.');
      this._callService(domain, service, {});
    }
  }

  _bindCommonEvents(scopeEl) {
    const root = scopeEl || this.shadowRoot;

    // Shared Adapter Conflict Banner & 24h Log handlers
    root.querySelectorAll('[data-ac-toggle-banner]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this._adapterBannerExpanded = !this._adapterBannerExpanded;
        this._lastWatchedSig = '';
        this._render();
      });
    });
    root.querySelectorAll('[data-ac-toggle-log]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this._adapterLogOpen = !this._adapterLogOpen;
        if (this._adapterLogOpen) this._fetchAdapterEvents(true, this._adapterScope);
        this._lastWatchedSig = '';
        this._render();
      });
    });
    root.querySelectorAll('[data-ac-dismiss]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleAdapterAction('dismiss', btn.dataset.acDismiss, btn.dataset.acScope || '');
      });
    });
    root.querySelectorAll('[data-ac-dismiss-all]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleAdapterAction('dismiss_all', btn.dataset.acDismissAll || '');
      });
    });
    root.querySelectorAll('[data-ac-reapply]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const orig = btn.textContent;
        btn.textContent = 'Sending…';
        btn.disabled = true;
        this._handleAdapterAction('reapply', btn.dataset.acReapply || '').finally(() => {
          if (btn.isConnected) {
            btn.textContent = orig;
            btn.disabled = false;
          }
        });
      });
    });
    root.querySelectorAll('[data-ac-clear-log]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleAdapterAction('clear_log');
      });
    });
    root.querySelectorAll('[data-ac-window]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._adapterLogWindow = btn.dataset.acWindow === '90d' ? '90d' : '24h';
        this._lastWatchedSig = '';
        this._render();
      });
    });
    root.querySelectorAll('[data-outage-clear]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleGridOutageAction('clear_outages');
      });
    });
    root.querySelectorAll('[data-ac-refresh]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleAdapterAction('refresh', btn.dataset.acRefresh || '');
      });
    });

    root.querySelectorAll('[data-toggle]').forEach((el) => {
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        this._toggleEntity(el.dataset.toggle);
      });
    });

    root.querySelectorAll('[data-select]').forEach((sel) => {
      sel.addEventListener('change', (e) => this._setSelect(sel.dataset.select, e.target.value));
    });

    root.querySelectorAll('[data-num]').forEach((inp) => {
      inp.addEventListener('change', (e) => this._setNumber(inp.dataset.num, e.target.value));
    });

    const syncPenceHeader = (inp) => {
      const box = inp.closest('.ctrl-box');
      const lbl = box && box.querySelector('.slider-val');
      const p = parseFloat(inp.value);
      if (lbl && Number.isFinite(p)) {
        const unit = lbl.dataset.gbpUnit || '';
        lbl.textContent = `£${(p / 100).toFixed(4)}${unit}`;
      }
    };

    root.querySelectorAll('[data-pence-num]').forEach((inp) => {
      inp.addEventListener('input', () => syncPenceHeader(inp));
      inp.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') inp.blur();
      });
      inp.addEventListener('change', () => {
        const minV = Number(inp.min || 0);
        const maxV = Number(inp.max || 200);
        const raw = parseFloat(inp.value);
        const clamped = Number.isFinite(raw) ? Math.max(minV, Math.min(maxV, raw)) : minV;
        inp.value = clamped.toFixed(2);
        syncPenceHeader(inp);
        this._setNumber(inp.dataset.penceNum, Number((clamped / 100).toFixed(4)));
      });
    });

    root.querySelectorAll('[data-step-target]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.stepTarget;
        const delta = parseFloat(btn.dataset.step || '0.1');
        const inp = root.querySelector(`[data-pence-num="${key}"]`);
        if (!inp) return;
        const minV = Number(inp.min || 0);
        const maxV = Number(inp.max || 200);
        const cur = parseFloat(inp.value) || 0;
        const next = Math.max(minV, Math.min(maxV, Math.round((cur + delta) * 100) / 100));
        inp.value = next.toFixed(2);
        syncPenceHeader(inp);
        this._setNumber(key, Number((next / 100).toFixed(4)));
      });
    });

    root.querySelectorAll('[data-slider]').forEach((inp) => {
      inp.addEventListener('input', (e) => {
        this._isSliding = true;
        const label = inp.parentElement.querySelector('.slider-val');
        const v = Number(e.target.value);
        if (label) {
          const fmt = label.dataset.fmt;
          if (fmt === 'cap') label.textContent = v > 0 ? `${v.toFixed(1)} kWh` : 'Uncapped';
          else if (fmt === 'kwh') label.textContent = `${v.toFixed(0)} kWh`;
          else if (fmt === 'kw' || fmt === 'kw1') label.textContent = `${v.toFixed(1)} kW`;
          else if (fmt === 'invac3') label.textContent = `${v.toFixed(1)} kW/ph · ${(v * 3).toFixed(1)} kW`;
          else if (fmt === 'w') label.textContent = `${v.toFixed(0)} W`;
          else if (fmt === 'p') label.textContent = `${v.toFixed(0)}p/kWh`;
          else if (fmt === 'dwell') label.textContent = v > 0 ? `${v.toFixed(2)}p/kWh/h` : 'Off';
          else if (fmt === 'driftcap') label.textContent = v > 0 ? `±${v.toFixed(0)}%` : 'Off';
          else if (fmt === 'appetite') label.textContent = `${v.toFixed(0)}% · ${v <= 30 ? 'Protective' : (v >= 70 ? 'Profit-First' : 'Balanced')}`;
          else if (fmt === 'amps') label.textContent = `${v.toFixed(0)} A`;
          else if (fmt === 'amps3p') label.textContent = `${v.toFixed(0)} A · ${((v * 230 * 3) / 1000).toFixed(1)} kW`;
          else if (fmt === 'amps1p') label.textContent = `${v.toFixed(0)} A · ${((v * 230) / 1000).toFixed(1)} kW`;
          else if (fmt === 'temp' || fmt === 'deg1') label.textContent = `${v.toFixed(1)}°C`;
          else if (fmt === 'deg0') label.textContent = `${v.toFixed(0)}°C`;
          else if (fmt === 'boostc') {
            const base = parseFloat(label.dataset.base);
            if (Number.isFinite(base)) {
              label.innerHTML = `+${v.toFixed(1)}°C <small style="opacity:0.75;font-weight:600;">(max ${(base + v).toFixed(1)}°C)</small>`;
            } else {
              label.textContent = `+${v.toFixed(1)}°C`;
            }
          }
          else if (fmt === 'coastc') {
            const base = parseFloat(label.dataset.base);
            if (Number.isFinite(base)) {
              label.innerHTML = `-${v.toFixed(1)}°C <small style="opacity:0.75;font-weight:600;">(min ${(base - v).toFixed(1)}°C)</small>`;
            } else {
              label.textContent = `-${v.toFixed(1)}°C`;
            }
          }
          else if (fmt === 'curr_day') {
            const sym = label.dataset.curr || '£';
            label.textContent = `${sym}${v.toFixed(2)}/d`;
          }
          else if (fmt === 'htc') label.textContent = `${v.toFixed(0)} W/°C`;
          else if (fmt === 'liters' || fmt === 'vol') label.textContent = `${v.toFixed(0)} L`;
          else if (fmt === 'hhmm') {
            const hh = Math.floor(v);
            const mm = Math.round((v - hh) * 60);
            label.textContent = `${String(hh).padStart(2, '0')}:${String(mm === 60 ? 0 : mm).padStart(2, '0')}`;
          }
          else if (fmt === 'eff') label.textContent = `${(v * 100).toFixed(0)}% (${v.toFixed(2)})`;
          else if (fmt === 'eff2') label.textContent = v.toFixed(2);
          else if (fmt === 'dec') label.textContent = v.toFixed(1);
          else if (fmt === 'days') label.textContent = `${v.toFixed(0)} d`;
          else if (fmt === 'mins') label.textContent = `${v.toFixed(0)} min`;
          else if (fmt === 'fuseamps') label.textContent = v > 0 ? `${v.toFixed(0)} A · ${(v * 0.23).toFixed(1)} kW/ph` : 'Off';
          else if (fmt === 'raw') label.textContent = v.toFixed(0);
          else if (fmt === 'pct') label.textContent = `${v.toFixed(0)}%`;
          else label.textContent = `${v.toFixed(0)}%`;
        }
      });
      inp.addEventListener('change', (e) => {
        this._isSliding = false;
        this._setNumber(inp.dataset.slider, e.target.value);
      });
    });

    root.querySelectorAll('[data-svc]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this._triggerAction(btn.dataset.btnKey, btn.dataset.svc);
        const lbl = btn.querySelector('.act-lbl');
        const orig = btn.dataset.label || (lbl ? lbl.textContent : '');
        if (lbl) lbl.textContent = 'Sent ✓';
        btn.classList.add('sent');
        setTimeout(() => {
          if (lbl && lbl.isConnected) lbl.textContent = orig;
          if (btn.isConnected) btn.classList.remove('sent');
        }, 1800);
      });
    });

    root.querySelectorAll('[data-open-path]').forEach((el) => {
      el.addEventListener('click', () => this._navigatePath(el.dataset.openPath));
    });
  }

  _sharedStyles() {
    return `
      :host {
        display: block;
        width: 100%;
        max-width: 100%;
        height: auto;
        margin-bottom: 16px;
        container-type: inline-size;
        font-family: var(--paper-font-body1_-_font-family, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
        --giq-ink: var(--primary-text-color, #f1f3f5);
        --giq-muted: var(--secondary-text-color, #9aa0a6);
        --giq-card-bg: var(--ha-card-background, var(--card-background-color, #16181d));
        --giq-surf-1: color-mix(in srgb, var(--primary-text-color, #ffffff) 4%, transparent);
        --giq-surf-2: color-mix(in srgb, var(--primary-text-color, #ffffff) 7.5%, transparent);
        --giq-surf-3: color-mix(in srgb, var(--primary-text-color, #ffffff) 14%, transparent);
        --giq-bdr-1: color-mix(in srgb, var(--primary-text-color, #ffffff) 11%, transparent);
        --giq-bdr-2: color-mix(in srgb, var(--primary-text-color, #ffffff) 20%, transparent);
        --giq-text-hi: color-mix(in srgb, var(--primary-text-color, #ffffff) 94%, transparent);
        --giq-text-mid: color-mix(in srgb, var(--primary-text-color, #ffffff) 74%, transparent);
        --giq-text-lo: color-mix(in srgb, var(--primary-text-color, #ffffff) 56%, transparent);
        --giq-input-bg: color-mix(in srgb, var(--primary-text-color, #ffffff) 5%, var(--giq-card-bg));
        --giq-popover-bg: var(--card-background-color, var(--ha-card-background, #1f232d));
        --giq-amber-txt: color-mix(in srgb, #d97706 72%, var(--primary-text-color, #ffe082));
        --giq-green-txt: color-mix(in srgb, #16a34a 72%, var(--primary-text-color, #69f0ae));
        --giq-red-txt: color-mix(in srgb, #dc2626 76%, var(--primary-text-color, #ff8a80));
        --giq-cyan-txt: color-mix(in srgb, #0284c7 74%, var(--primary-text-color, #7dd3fc));
        --giq-teal-txt: color-mix(in srgb, #0d9488 74%, var(--primary-text-color, #84ffff));
        --giq-orange-txt: color-mix(in srgb, #ea580c 74%, var(--primary-text-color, #ffab91));
        --giq-purple-txt: color-mix(in srgb, #7c3aed 72%, var(--primary-text-color, #e1bee7));
        --giq-slate-txt: color-mix(in srgb, #64748b 50%, var(--primary-text-color, #cbd5e1));
        color: var(--giq-ink);
      }
      *, *::before, *::after { box-sizing: border-box; }
      .card {
        background: var(--ha-card-background, var(--card-background-color, #16181d));
        border: 1px solid var(--giq-surf-2);
        border-radius: 18px;
        padding: 18px 20px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
        width: 100%;
        max-width: 100%;
        height: auto;
        overflow-x: hidden;
      }
      .card-body,
      .live-layout,
      .live-left,
      .live-right,
      .hero-card,
      .stats-grid,
      .stats-grid-4,
      .stat-tile,
      .cal-strip,
      .brain-card,
      .chart-card,
      .vm-card,
      .toggle-card,
      .ctrl-box,
      .ledger-strip,
      .ledger-box,
      .ac-banner,
      .ac-log-drawer {
        min-width: 0;
        max-width: 100%;
      }
      .header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        margin-bottom: 16px;
        flex-wrap: wrap;
      }
      .brand {
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 19px;
        font-weight: 700;
        letter-spacing: -0.3px;
        min-width: 0;
      }
      .brand-badge {
        color: #fff !important;
        width: 30px;
        height: 30px;
        border-radius: 8px;
        background: linear-gradient(135deg, #7B1FA2, #29B6F6);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 13px;
        font-weight: 800;
        letter-spacing: -0.3px;
        flex-shrink: 0;
      }
      .brand-badge-thermal {
        background: linear-gradient(135deg, #FF7043, #FFB300);
      }
      .brand-badge-ev {
        background: linear-gradient(135deg, #00C853, #00E5FF);
      }
      .tabs {
        display: flex;
        background: var(--giq-surf-2);
        padding: 3px;
        border-radius: 10px;
        gap: 2px;
        flex-wrap: wrap;
        max-width: 100%;
      }
      .tab-btn {
        background: transparent;
        border: none;
        color: var(--giq-text-mid);
        padding: 7px 14px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s ease;
      }
      .tab-btn.active {
        background: var(--giq-surf-3);
        color: var(--giq-ink);
      }

      /* Tooltips */
      [data-tip] { position: relative; }
      [data-tip]:hover::after {
        content: attr(data-tip);
        position: absolute;
        bottom: calc(100% + 8px);
        left: 50%;
        transform: translateX(-50%);
        background: var(--giq-popover-bg);
        color: var(--giq-ink);
        border: 1px solid var(--giq-bdr-2);
        border-radius: 8px;
        padding: 7px 10px;
        font-size: 11.5px;
        font-weight: 400;
        line-height: 1.35;
        width: max-content;
        max-width: 240px;
        white-space: normal;
        text-align: left;
        z-index: 99;
        pointer-events: none;
        box-shadow: 0 8px 20px rgba(0, 0, 0, 0.55);
      }

      /* Shared Adapter Conflict Warning Banner & 24h Log Drawer */
      .ac-banner {
        border-radius: 13px;
        margin-bottom: 12px;
        overflow: hidden;
        border: 1px solid rgba(255, 167, 38, 0.55);
        background: rgba(230, 81, 0, 0.14);
      }
      .ac-banner.ac-crit {
        border-color: rgba(244, 67, 54, 0.72);
        background: rgba(211, 47, 47, 0.16);
      }
      .ac-head {
        width: 100%;
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 13px;
        background: transparent;
        border: none;
        color: inherit;
        font: inherit;
        text-align: left;
        cursor: pointer;
      }
      .ac-head:hover { background: var(--giq-surf-1); }
      .ac-dot {
        width: 9px;
        height: 9px;
        border-radius: 50%;
        background: #FFA726;
        box-shadow: 0 0 8px rgba(255, 167, 38, 0.85);
        flex-shrink: 0;
      }
      .ac-banner.ac-crit .ac-dot {
        background: #FF5252;
        box-shadow: 0 0 9px rgba(255, 82, 82, 0.9);
      }
      .ac-head-text { flex: 1; min-width: 0; }
      .ac-title {
        font-size: 12.5px;
        font-weight: 700;
        line-height: 1.3;
        color: var(--giq-ink);
        overflow-wrap: anywhere;
      }
      .ac-sub {
        font-size: 11px;
        color: var(--giq-text-mid);
        margin-top: 2px;
        line-height: 1.35;
        overflow-wrap: anywhere;
      }
      .ac-chev-pill {
        font-size: 10.5px;
        font-weight: 700;
        padding: 4px 8px;
        border-radius: 999px;
        background: var(--giq-surf-3);
        color: var(--giq-ink);
        white-space: nowrap;
        flex-shrink: 0;
      }
      .ac-details {
        border-top: 1px solid var(--giq-surf-3);
        padding: 10px 13px 12px;
        display: flex;
        flex-direction: column;
        gap: 9px;
        background: var(--giq-surf-1);
      }
      .ac-item {
        padding: 9px 11px;
        border-radius: 10px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        display: flex;
        flex-direction: column;
        gap: 5px;
      }
      .ac-item-top,
      .ac-log-row-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
      }
      .ac-item-tags {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: wrap;
        min-width: 0;
      }
      .ac-tag-adapter {
        font-size: 9.5px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        padding: 2px 6px;
        border-radius: 5px;
        background: rgba(41, 182, 246, 0.18);
        color: var(--giq-cyan-txt);
        border: 1px solid rgba(41, 182, 246, 0.35);
      }
      .ac-tag-kind {
        font-size: 9.5px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.03em;
        padding: 2px 6px;
        border-radius: 5px;
      }
      .ac-kind-warn {
        background: rgba(255, 179, 0, 0.2);
        color: var(--giq-amber-txt);
        border: 1px solid rgba(255, 179, 0, 0.42);
      }
      .ac-kind-crit {
        background: rgba(255, 82, 82, 0.22);
        color: var(--giq-red-txt);
        border: 1px solid rgba(255, 82, 82, 0.5);
      }
      .ac-item-label {
        font-size: 12px;
        font-weight: 700;
        color: var(--giq-text-hi);
      }
      .ac-item-time {
        font-size: 10.5px;
        font-variant-numeric: tabular-nums;
        color: var(--giq-text-lo);
        white-space: nowrap;
      }
      .ac-item-meta {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px 12px;
        flex-wrap: wrap;
        font-size: 11.5px;
        color: var(--giq-text-mid);
      }
      .ac-item-entity {
        font-size: 10.5px;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        color: var(--giq-text-lo);
        overflow-wrap: anywhere;
      }
      .ac-item-actions,
      .ac-footer-actions,
      .ac-log-btns {
        display: flex;
        align-items: center;
        gap: 7px;
        flex-wrap: wrap;
        margin-top: 3px;
      }
      .ac-footer-actions {
        padding-top: 4px;
        border-top: 1px solid var(--giq-surf-2);
      }
      .ac-btn {
        background: var(--giq-surf-2);
        border: 1px solid var(--giq-surf-3);
        color: var(--giq-ink);
        padding: 6px 10px;
        border-radius: 8px;
        font-size: 11px;
        font-weight: 600;
        cursor: pointer;
        transition: background 0.15s, border-color 0.15s;
      }
      .ac-btn:hover { background: var(--giq-surf-3); border-color: var(--giq-text-lo); }
      .ac-btn:disabled { opacity: 0.55; cursor: default; }
      .ac-btn-primary {
        background: rgba(41, 182, 246, 0.22);
        border-color: rgba(41, 182, 246, 0.55);
        color: var(--giq-cyan-txt);
      }
      .ac-btn-primary:hover { background: rgba(41, 182, 246, 0.34); border-color: #29B6F6; }

      .ac-log-drawer {
        margin-top: 14px;
        border-radius: 13px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        overflow: hidden;
      }
      .ac-log-toggle {
        width: 100%;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 10px 13px;
        background: transparent;
        border: none;
        color: inherit;
        font: inherit;
        cursor: pointer;
        text-align: left;
      }
      .ac-log-toggle:hover { background: var(--giq-surf-1); }
      .ac-log-left {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
        min-width: 0;
      }
      .ac-log-title {
        font-size: 12.5px;
        font-weight: 700;
        color: var(--giq-text-hi);
      }
      .ac-log-chev {
        font-size: 13px;
        color: var(--giq-text-lo);
        flex-shrink: 0;
      }
      .ac-log-body {
        border-top: 1px solid var(--giq-surf-2);
        padding: 10px 13px 12px;
      }
      .ac-log-list {
        display: flex;
        flex-direction: column;
        gap: 7px;
        max-height: 290px;
        overflow-y: auto;
      }
      .ac-log-row {
        padding: 8px 10px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        display: flex;
        flex-direction: column;
        gap: 4px;
      }
      .ac-status-pill {
        font-size: 9.5px;
        font-weight: 700;
        padding: 1.5px 6px;
        border-radius: 999px;
      }
      .ac-st-active { background: rgba(255, 82, 82, 0.2); color: #FF8A80; }
      .ac-st-resolved { background: rgba(0, 230, 118, 0.16); color: var(--giq-green-txt); }
      .ac-st-dismissed { background: var(--giq-surf-3); color: var(--giq-text-mid); }
      .ac-log-empty {
        font-size: 11.5px;
        color: var(--giq-text-mid);
        padding: 4px 2px 8px;
      }
      .ac-log-footer {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-top: 9px;
        padding-top: 8px;
        border-top: 1px solid var(--giq-surf-2);
      }
      .ac-log-count { font-size: 11px; color: var(--giq-text-lo); }

      /* Pills & Variance */
      .var-pill {
        display: inline-flex;
        align-items: center;
        padding: 3px 9px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 700;
        white-space: nowrap;
      }
      .var-ahead { background: rgba(0, 230, 118, 0.16); color: var(--giq-green-txt); border: 1px solid rgba(0, 230, 118, 0.45); }
      .var-behind { background: rgba(255, 82, 82, 0.16); color: var(--giq-red-txt); border: 1px solid rgba(255, 82, 82, 0.45); }
      .var-hp { background: rgba(255, 112, 67, 0.16); color: var(--giq-orange-txt); border: 1px solid rgba(255, 112, 67, 0.45); }
      .var-amber { background: rgba(255, 179, 0, 0.16); color: var(--giq-amber-txt); border: 1px solid rgba(255, 179, 0, 0.45); }
      .var-cyan { background: rgba(0, 229, 255, 0.14); color: var(--giq-teal-txt); border: 1px solid rgba(0, 229, 255, 0.42); }
      .var-neutral { background: var(--giq-surf-2); color: var(--giq-text-mid); border: 1px solid var(--giq-surf-3); }

      /* Responsive Wide Layout */
      .live-layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
      .live-right { display: flex; flex-direction: column; gap: 12px; }
      @container (min-width: 740px) {
        .live-layout { grid-template-columns: minmax(0, 1fr) minmax(0, 1.18fr); align-items: stretch; }
      }
      .solar-controls-stack { display: flex; flex-direction: column; gap: 10px; }

      /* Alerts */
      .alerts-stack { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
      .alert {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 14px;
        border-radius: 12px;
        border: 1px solid var(--giq-surf-3);
        cursor: pointer;
        min-width: 0;
      }
      .alert-body { min-width: 0; }
      .alert-dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
      .alert-title { font-size: 13px; font-weight: 600; }
      .alert-sub { font-size: 11.5px; opacity: 0.78; margin-top: 2px; word-break: break-word; }
      .alert-red { background: rgba(211, 47, 47, 0.16); border-color: rgba(244, 67, 54, 0.6); }
      .alert-red .alert-dot { background: #FF5252; box-shadow: 0 0 8px #FF5252; }
      .alert-cyan { background: rgba(2, 136, 209, 0.16); border-color: rgba(41, 182, 246, 0.6); }
      .alert-cyan .alert-dot { background: #29B6F6; }
      .alert-blue { background: rgba(25, 118, 210, 0.16); border-color: rgba(66, 165, 245, 0.6); }
      .alert-blue .alert-dot { background: #42A5F5; }
      .alert-amber { background: rgba(230, 81, 0, 0.16); border-color: rgba(255, 152, 0, 0.6); }
      .alert-amber .alert-dot { background: #FFA726; }

      /* Hero Cards */
      .hero-card {
        position: relative;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 14px;
        padding: 16px;
        margin-bottom: 12px;
        transition: border-color 0.3s, box-shadow 0.3s;
      }
      .hero-offgrid { border-color: rgba(171, 71, 188, 0.65); box-shadow: 0 0 20px rgba(171, 71, 188, 0.18); }
      .hero-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap; }
      .hero-pills { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; max-width: 100%; }
      .hero-eyebrow { font-size: 10.5px; font-weight: 700; letter-spacing: 0.8px; opacity: 0.55; }
      .hero-soc { font-size: 32px; font-weight: 700; letter-spacing: -0.6px; margin-top: 2px; }
      .hero-kwh { font-size: 14px; font-weight: 400; opacity: 0.6; }
      .status-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 600;
        white-space: nowrap;
      }
      .pill-purple { background: rgba(171, 71, 188, 0.2); color: var(--giq-purple-txt); border: 1px solid rgba(171, 71, 188, 0.5); }
      .pill-green { background: rgba(0, 200, 83, 0.15); color: var(--giq-green-txt); border: 1px solid rgba(0, 200, 83, 0.35); }
      .pill-amber { background: rgba(255, 152, 0, 0.18); color: var(--giq-amber-txt); border: 1px solid rgba(255, 179, 0, 0.45); }
      .pill-cyan { background: rgba(0, 229, 255, 0.14); color: var(--giq-teal-txt); border: 1px solid rgba(0, 229, 255, 0.4); }
      .pill-red { background: rgba(255, 82, 82, 0.16); color: var(--giq-red-txt); border: 1px solid rgba(255, 82, 82, 0.45); }
      .pill-pulse { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
      .bar-track {
        position: relative;
        height: 11px;
        background: var(--giq-surf-2);
        border-radius: 999px;
        margin: 14px 0 12px 0;
      }
      .bar-fill {
        height: 100%;
        border-radius: 999px;
        background: linear-gradient(90deg, #00C853, #69F0AE);
        transition: width 0.5s ease;
      }
      .bar-marker {
        position: absolute;
        top: -4px;
        width: 2.5px;
        height: 19px;
        background: #FFB300;
        box-shadow: 0 0 6px rgba(255, 179, 0, 0.9);
      }
      .bar-plan-marker {
        position: absolute;
        top: -4px;
        width: 2.5px;
        height: 19px;
        background: #E040FB;
        box-shadow: 0 0 6px rgba(224, 64, 251, 0.9);
      }
      .hero-footer {
        display: flex;
        justify-content: space-between;
        font-size: 11.5px;
        opacity: 0.82;
        flex-wrap: wrap;
        gap: 6px 10px;
      }
      .tick-legend { display: inline-flex; align-items: center; gap: 5px; }
      .tick-swatch { display: inline-block; width: 3px; height: 11px; border-radius: 2px; }

      /* Full-Perimeter Performance Shimmer (Solar & Home Demand Tiles Only) */
      .stat-tile.has-shimmer {
        border-color: transparent;
        box-shadow: inset 0 0 14px var(--shim-tint, transparent);
      }
      .shimmer-ring {
        position: absolute;
        inset: 0;
        border-radius: inherit;
        padding: 2px;
        overflow: hidden;
        pointer-events: none;
        opacity: 0;
        transition: opacity 0.35s ease;
        -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
        -webkit-mask-composite: xor;
        mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
        mask-composite: exclude;
      }
      .stat-tile.has-shimmer .shimmer-ring {
        opacity: 1;
      }
      .shimmer-spinner {
        position: absolute;
        top: 50%;
        left: 50%;
        width: 260%;
        aspect-ratio: 1 / 1;
        background: conic-gradient(
          from 0deg,
          var(--shim-base, var(--giq-surf-3)) 0deg,
          var(--shim-base, var(--giq-surf-3)) 235deg,
          var(--shim-glow, var(--giq-text-lo)) 305deg,
          var(--shim-bright, #fff) 340deg,
          var(--shim-base, var(--giq-surf-3)) 360deg
        );
        transform: translate(-50%, -50%) rotate(0deg);
        animation: gridiqBorderSpin 4s linear infinite;
        animation-delay: var(--shim-delay, 0s);
        will-change: transform;
      }
      @keyframes gridiqBorderSpin {
        from { transform: translate(-50%, -50%) rotate(0deg); }
        to { transform: translate(-50%, -50%) rotate(360deg); }
      }
      @media (prefers-reduced-motion: reduce) {
        .shimmer-spinner {
          animation: none;
          background: var(--shim-glow);
        }
      }

      /* Free Energy Calendar Strip (Live Tab) */
      .cal-strip {
        display: flex;
        align-items: center;
        gap: 11px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 13px;
        padding: 9px 13px;
        margin-bottom: 12px;
        transition: background 0.2s, border-color 0.2s;
      }
      .cal-strip-live {
        background: rgba(0, 229, 255, 0.09);
        border-color: rgba(0, 229, 255, 0.55);
        box-shadow: 0 0 14px rgba(0, 229, 255, 0.14);
      }
      .cal-strip-today {
        background: rgba(41, 182, 246, 0.08);
        border-color: rgba(41, 182, 246, 0.45);
      }
      .cal-date-box {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        min-width: 44px;
        padding: 4px 6px;
        border-radius: 9px;
        background: rgba(66, 165, 245, 0.14);
        border: 1px solid rgba(66, 165, 245, 0.35);
        line-height: 1.08;
        flex-shrink: 0;
      }
      .cal-strip-live .cal-date-box {
        background: rgba(0, 229, 255, 0.18);
        border-color: rgba(0, 229, 255, 0.55);
      }
      .cal-dow { font-size: 9px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; opacity: 0.78; }
      .cal-day { font-size: 17px; font-weight: 800; color: var(--giq-cyan-txt); margin: 1px 0; font-variant-numeric: tabular-nums; }
      .cal-strip-live .cal-day { color: var(--giq-teal-txt); }
      .cal-mon { font-size: 8.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; opacity: 0.72; }
      .cal-div { width: 2px; height: 34px; border-radius: 2px; background: rgba(66, 165, 245, 0.55); flex-shrink: 0; }
      .cal-strip-live .cal-div { background: #00E5FF; }
      .cal-body { flex: 1; min-width: 0; overflow: hidden; }
      .cal-title-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
      .cal-title { font-size: 12.5px; font-weight: 600; }
      .cal-sub { font-size: 11px; opacity: 0.7; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .cal-live-dot { width: 7px; height: 7px; border-radius: 50%; background: #00E5FF; box-shadow: 0 0 8px #00E5FF; flex-shrink: 0; }
      .cal-right { display: flex; align-items: center; gap: 4px; opacity: 0.58; flex-shrink: 0; }
      .cal-icon svg { width: 15px; height: 15px; fill: currentColor; display: block; }

      /* 2x2 & 4-Up Stat Tiles */
      .stats-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
      .stats-grid-4 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; margin-bottom: 12px; }
      @container (min-width: 640px) {
        .stats-grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      }
      .stat-tile {
        position: relative;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 13px;
        padding: 12px 14px;
      }
      .tile-purple { border-color: rgba(171, 71, 188, 0.5); background: rgba(171, 71, 188, 0.07); }
      .stat-label { font-size: 10px; font-weight: 700; letter-spacing: 0.7px; opacity: 0.55; }
      .stat-val { font-size: 19px; font-weight: 700; margin: 4px 0 3px 0; }
      .stat-sub { font-size: 11.5px; opacity: 0.72; line-height: 1.3; word-break: break-word; }

      /* Room Zone Strip */
      .room-strip { display: flex; flex-wrap: wrap; gap: 6px; }
      .rm-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 9px;
        padding: 5px 9px;
        font-size: 11.5px;
      }
      .rm-pill span { opacity: 0.72; }
      .rm-cool { border-color: rgba(41, 182, 246, 0.45); background: rgba(41, 182, 246, 0.08); }
      .rm-warm { border-color: rgba(255, 112, 67, 0.45); background: rgba(255, 112, 67, 0.08); }

      /* Brain Strip */
      .brain-card {
        display: flex;
        align-items: center;
        gap: 12px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 13px;
        padding: 12px 14px;
        cursor: pointer;
        transition: background 0.2s;
      }
      .brain-card:hover { background: var(--giq-surf-2); }
      .brain-icon { font-size: 20px; flex-shrink: 0; }
      .brain-text { flex: 1; min-width: 0; }
      .brain-title { font-size: 13.5px; font-weight: 600; word-break: break-word; }
      .brain-sub { font-size: 11.5px; opacity: 0.68; margin-top: 2px; word-break: break-word; }
      .brain-arrow { font-size: 20px; opacity: 0.5; flex-shrink: 0; }

      /* Proportional SVG Charts */
      .chart-card {
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 14px;
        padding: 13px 15px 9px 15px;
      }
      .chart-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 8px;
      }
      .chart-title-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
      .pace-pills { display: flex; gap: 6px; flex-wrap: wrap; }
      .chart-title { font-size: 12.5px; font-weight: 600; opacity: 0.9; }
      .chart-legend { display: flex; gap: 9px; font-size: 10px; opacity: 0.78; flex-wrap: wrap; }
      .leg { display: inline-flex; align-items: center; gap: 4px; }
      .leg i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; }
      .leg i.leg-dash {
        width: 11px;
        height: 0;
        border-radius: 0;
        background: transparent !important;
        border-top: 2px dashed currentColor;
      }
      .traj-svg, .pace-svg { width: 100%; height: auto; display: block; }

      /* Agile Rates Tab (Responsive Multi-Column Chronological Flow) */
      .rates-cols {
        column-count: 1;
        column-gap: 10px;
        margin-top: 12px;
        padding: 2px;
      }
      @container (min-width: 380px) { .rates-cols { column-count: 2; } }
      @container (min-width: 540px) { .rates-cols { column-count: 3; } }
      .rate-row {
        display: grid;
        grid-template-columns: 44px minmax(0, 1fr);
        align-items: center;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 10px;
        padding: 3px 4px 3px 7px;
        margin-bottom: 5px;
        break-inside: avoid;
        -webkit-column-break-inside: avoid;
        page-break-inside: avoid;
        transition: border-color 0.2s, opacity 0.2s;
      }
      .rate-row.rate-past { opacity: 0.46; }
      .rate-row.rate-now {
        border-color: rgba(255, 214, 0, 0.85);
        background: rgba(255, 214, 0, 0.08);
        box-shadow: 0 0 10px rgba(255, 214, 0, 0.18);
        opacity: 1;
      }
      .rate-time {
        font-size: 11px;
        font-weight: 600;
        color: var(--giq-text-mid);
        font-variant-numeric: tabular-nums;
      }
      .rate-row.rate-now .rate-time { color: var(--giq-amber-txt); font-weight: 700; }
      .rate-pill {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 5px;
        padding: 5px 7px;
        border-radius: 8px;
        font-size: 11.5px;
        font-weight: 700;
        font-variant-numeric: tabular-nums;
        letter-spacing: -0.1px;
      }
      .rate-spike {
        background: linear-gradient(90deg, rgba(0, 230, 118, 0.34), rgba(0, 200, 83, 0.22));
        border: 1px solid rgba(105, 240, 174, 0.65);
        color: var(--giq-green-txt);
      }
      .rate-high { background: rgba(46, 174, 96, 0.28); border: 1px solid rgba(76, 175, 80, 0.5); color: var(--giq-green-txt); }
      .rate-mid { background: rgba(38, 166, 154, 0.18); border: 1px solid rgba(38, 166, 154, 0.4); color: var(--giq-teal-txt); }
      .rate-low { background: var(--giq-surf-2); border: 1px solid var(--giq-surf-3); color: var(--giq-text-mid); }
      .rate-plunge {
        background: linear-gradient(90deg, rgba(0, 229, 255, 0.3), rgba(41, 182, 246, 0.22));
        border: 1px solid rgba(0, 229, 255, 0.65);
        color: var(--giq-teal-txt);
      }
      .rate-warn { background: rgba(255, 167, 38, 0.2); border: 1px solid rgba(255, 167, 38, 0.45); color: var(--giq-amber-txt); }
      .rate-danger { background: rgba(239, 83, 80, 0.22); border: 1px solid rgba(239, 83, 80, 0.5); color: var(--giq-red-txt); }
      .rate-act-tag {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 17px;
        height: 17px;
        border-radius: 5px;
        flex-shrink: 0;
      }
      .rate-act-tag svg { width: 12px; height: 12px; fill: currentColor; display: block; }
      .rate-act-exp { background: rgba(224, 64, 251, 0.24); border: 1px solid rgba(234, 128, 252, 0.65); color: var(--giq-purple-txt); }
      .rate-act-chg { background: rgba(41, 182, 246, 0.24); border: 1px solid rgba(129, 212, 250, 0.65); color: var(--giq-cyan-txt); }
      .rate-act-peak { background: rgba(255, 179, 0, 0.28); border: 1px solid rgba(255, 224, 130, 0.75); color: var(--giq-amber-txt); }
      .rates-legend-inline { display: inline-flex; align-items: center; gap: 12px; flex-wrap: wrap; }
      .rate-leg-item { display: inline-flex; align-items: center; gap: 5px; font-weight: 600; }

      /* Agenda & Tables */
      .ledger-strip { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
      .ledger-box {
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 12px;
        padding: 11px 14px;
        cursor: pointer;
      }
      .ledger-win { border-color: rgba(0, 230, 118, 0.55); background: rgba(0, 230, 118, 0.06); }
      .ledger-name { font-size: 11.5px; opacity: 0.72; }
      .ledger-val { font-size: 18px; font-weight: 700; margin: 3px 0; }
      .ledger-tag { font-size: 10.5px; font-weight: 600; opacity: 0.65; }
      .filter-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
      .seg-group { display: flex; background: var(--giq-surf-2); padding: 3px; border-radius: 9px; flex-wrap: wrap; }
      .seg-btn {
        background: transparent;
        border: none;
        color: var(--giq-text-mid);
        padding: 5px 12px;
        border-radius: 7px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
      }
      .seg-btn.active { background: var(--giq-surf-3); color: var(--giq-ink); }
      .table-wrap { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid var(--giq-surf-2); border-radius: 12px; }
      .agenda-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
      .agenda-table th {
        text-align: left;
        padding: 7px 4px;
        background: var(--giq-surf-1);
        font-size: 9.5px;
        text-transform: uppercase;
        letter-spacing: 0.3px;
        opacity: 0.68;
      }
      .agenda-table td { padding: 6px 4px; border-top: 1px solid var(--giq-surf-2); }
      .agenda-table th:first-child, .agenda-table td:first-child { padding-left: 8px; }
      .agenda-table th:last-child, .agenda-table td:last-child { padding-right: 8px; text-align: right; }
      .agenda-table tr[data-agenda-row] { cursor: pointer; transition: background 0.15s ease; }
      .agenda-table tr[data-agenda-row]:hover td { background: var(--giq-surf-1); }
      .agenda-table tr.row-actual td {
        background: rgba(0, 229, 255, 0.025);
        opacity: 0.85;
      }
      .agenda-table tr.row-actual td:first-child {
        border-left: 2px solid rgba(0, 229, 255, 0.65);
        padding-left: 6px;
      }
      .agenda-table tr.row-selected td {
        background: rgba(41, 182, 246, 0.12);
        opacity: 1;
      }
      .agenda-table tr.row-why-banner td {
        white-space: normal;
        text-align: left;
        padding: 7px 10px;
        background: rgba(41, 182, 246, 0.08);
        border-top: none;
        border-left: 2px solid #29B6F6;
        color: var(--giq-text-hi);
        font-size: 11px;
        line-height: 1.4;
      }
      .agenda-table tr.row-divider-banner td {
        padding: 4px 8px;
        background: rgba(255, 214, 0, 0.07);
        border-top: 1px solid rgba(255, 214, 0, 0.45);
        border-bottom: 1px solid rgba(255, 214, 0, 0.22);
        color: var(--giq-amber-txt);
        font-size: 9px;
        font-weight: 700;
        letter-spacing: 0.45px;
        text-transform: uppercase;
        text-align: center;
      }
      .act-tag {
        display: inline-block;
        margin-left: 4px;
        padding: 1px 3.5px;
        border-radius: 4px;
        font-size: 8px;
        font-weight: 700;
        letter-spacing: 0.3px;
        text-transform: uppercase;
        vertical-align: middle;
        background: rgba(0, 229, 255, 0.14);
        color: var(--giq-teal-txt);
        border: 1px solid rgba(0, 229, 255, 0.38);
      }
      .hold-tag {
        display: inline-block;
        margin-left: 4px;
        padding: 1px 4px;
        border-radius: 4px;
        font-size: 8px;
        font-weight: 700;
        letter-spacing: 0.3px;
        text-transform: uppercase;
        vertical-align: middle;
        background: rgba(38, 166, 154, 0.22);
        color: var(--giq-teal-txt);
        border: 1px solid rgba(38, 166, 154, 0.48);
      }
      .mono { font-variant-numeric: tabular-nums; }
      .empty-row { text-align: center; padding: 18px; opacity: 0.6; }
      .badge {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        padding: 2px 5px;
        border-radius: 5px;
        font-size: 9.5px;
        font-weight: 600;
        line-height: 1.2;
        vertical-align: middle;
      }
      .badge svg {
        width: 10px;
        height: 10px;
        fill: currentColor;
        flex-shrink: 0;
        display: block;
      }
      .badge-cyan { background: rgba(0, 229, 255, 0.18); color: var(--giq-teal-txt); border: 1px solid rgba(0, 229, 255, 0.35); }
      .badge-emerald { background: rgba(0, 230, 118, 0.16); color: var(--giq-green-txt); border: 1px solid rgba(0, 230, 118, 0.35); }
      .badge-blue { background: rgba(33, 150, 243, 0.2); color: var(--giq-cyan-txt); }
      .badge-amber { background: rgba(255, 179, 0, 0.22); color: var(--giq-amber-txt); border: 1px solid rgba(255, 179, 0, 0.35); }
      .badge-purple { background: rgba(224, 64, 251, 0.18); color: var(--giq-purple-txt); }
      .badge-gold { background: rgba(255, 193, 7, 0.22); color: var(--giq-amber-txt); border: 1px solid rgba(255, 193, 7, 0.42); }
      .badge-teal { background: rgba(38, 198, 218, 0.18); color: var(--giq-teal-txt); border: 1px solid rgba(38, 198, 218, 0.38); }
      .diag-strip {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 12px;
        font-size: 11.5px;
        opacity: 0.78;
        padding: 0 4px;
      }

      /* Controls, Steppers & Sliders */
      .sec-head {
        font-size: 10.5px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.8px;
        opacity: 0.55;
        margin: 14px 0 7px 2px;
      }
      .sec-head:first-child { margin-top: 0; }
      .ctrl-grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 9px; margin-bottom: 10px; }
      .sliders-grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 9px; }
      .toggle-card {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 10px 13px;
        border-radius: 12px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        color: var(--giq-ink);
        font-family: inherit;
        text-align: left;
        cursor: pointer;
        user-select: none;
      }
      .toggle-card:disabled { opacity: 0.6; cursor: wait; }
      .toggle-card.on-green { border-color: rgba(76, 175, 80, 0.5); }
      .toggle-card.on-red { border-color: rgba(244, 67, 54, 0.6); }
      .toggle-card.on-purple { border-color: rgba(171, 71, 188, 0.6); }
      .toggle-card.on-amber { border-color: rgba(255, 179, 0, 0.6); }
      .ctrl-title { font-size: 13px; font-weight: 600; }
      .ctrl-sub { font-size: 11px; opacity: 0.68; margin-top: 2px; }
      .switch {
        width: 38px;
        height: 22px;
        border-radius: 999px;
        background: var(--giq-surf-3);
        position: relative;
        transition: background 0.2s;
        flex-shrink: 0;
      }
      .switch::after {
        content: '';
        position: absolute;
        top: 3px;
        left: 3px;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        background: #fff;
        transition: transform 0.2s;
      }
      .switch.checked { background: #00C853; }
      .switch.checked::after { transform: translateX(16px); }
      .ctrl-box {
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 12px;
        padding: 10px 12px;
      }
      .no-mb { margin-bottom: 0 !important; }
      .ctrl-label { display: block; font-size: 11.5px; font-weight: 600; opacity: 0.82; margin-bottom: 5px; }
      .ctrl-select, .num-inp {
        width: 100%;
        background: var(--giq-input-bg);
        color: var(--giq-ink);
        border: 1px solid var(--giq-surf-3);
        border-radius: 8px;
        padding: 6px 9px;
        font-size: 12.5px;
      }
      .ctrl-select option, .ctrl-select optgroup {
        background-color: var(--giq-popover-bg);
        color: var(--giq-ink);
      }

      .stepper { display: grid; grid-template-columns: 32px minmax(0, 1fr) 32px; gap: 6px; align-items: center; }
      .step-btn {
        height: 32px;
        border-radius: 8px;
        border: 1px solid var(--giq-surf-3);
        background: var(--giq-surf-2);
        color: var(--giq-ink);
        font-size: 16px;
        font-weight: 700;
        line-height: 1;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        transition: background 0.15s, border-color 0.15s;
      }
      .step-btn:hover { background: rgba(41, 182, 246, 0.22); border-color: rgba(41, 182, 246, 0.6); }
      .step-btn:active { transform: scale(0.95); }
      .step-inp-wrap { position: relative; display: flex; align-items: center; }
      .step-inp {
        width: 100%;
        height: 32px;
        background: var(--giq-input-bg);
        color: var(--giq-ink);
        border: 1px solid var(--giq-surf-3);
        border-radius: 8px;
        padding: 4px 24px 4px 10px;
        font-size: 13px;
        font-weight: 700;
        text-align: center;
        font-variant-numeric: tabular-nums;
        -moz-appearance: textfield;
      }
      .step-inp::-webkit-outer-spin-button,
      .step-inp::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
      .step-inp:focus { outline: none; border-color: #29B6F6; }
      .step-unit { position: absolute; right: 9px; font-size: 11px; font-weight: 600; opacity: 0.6; pointer-events: none; }

      /* Victron Mode & ESS Min SoC Selector */
      .vm-card {
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 13px;
        padding: 12px 14px;
      }
      .vm-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 10px; flex-wrap: wrap; }
      .vm-title { font-size: 13px; font-weight: 600; }
      .vm-sub { font-size: 11.5px; opacity: 0.7; margin-top: 2px; }
      .vm-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
      .vm-tile {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 5px;
        padding: 11px 6px;
        border-radius: 11px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        color: var(--giq-text-lo);
        cursor: pointer;
        transition: all 0.2s ease;
      }
      .vm-tile:hover { background: var(--giq-surf-2); color: var(--giq-text-hi); }
      .vm-icon svg { width: 22px; height: 22px; fill: currentColor; display: block; }
      .vm-label { font-size: 12px; font-weight: 600; }
      .vm-badge { font-size: 9px; font-weight: 800; letter-spacing: 0.6px; padding: 1px 6px; border-radius: 999px; background: var(--giq-surf-3); }
      .vm-active.vm-blue { color: #42A5F5; background: rgba(33, 150, 243, 0.14); border-color: rgba(66, 165, 245, 0.75); box-shadow: 0 0 12px rgba(33, 150, 243, 0.25); }
      .vm-active.vm-amber { color: #FFB300; background: rgba(255, 179, 0, 0.14); border-color: rgba(255, 179, 0, 0.75); box-shadow: 0 0 12px rgba(255, 179, 0, 0.25); }
      .vm-active.vm-green { color: #00E676; background: rgba(0, 230, 118, 0.14); border-color: rgba(0, 230, 118, 0.75); box-shadow: 0 0 12px rgba(0, 230, 118, 0.25); }
      .vm-active.vm-red { color: #FF5252; background: rgba(255, 82, 82, 0.14); border-color: rgba(255, 82, 82, 0.75); box-shadow: 0 0 12px rgba(255, 82, 82, 0.25); }
      .vm-soc-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        flex-wrap: wrap;
        margin-top: 12px;
        padding-top: 12px;
        border-top: 1px solid var(--giq-surf-2);
      }
      .vm-soc-row.vm-soc-manual {
        padding: 10px 12px;
        border-top: none;
        border-radius: 10px;
        background: rgba(255, 179, 0, 0.08);
        border: 1px solid rgba(255, 179, 0, 0.42);
      }
      .vm-soc-info { flex: 1; min-width: 190px; }
      .vm-soc-title { display: flex; align-items: center; gap: 7px; font-size: 12.5px; font-weight: 600; flex-wrap: wrap; }
      .vm-soc-sub { font-size: 11px; opacity: 0.72; margin-top: 2px; }
      .vm-soc-pill { font-size: 9.5px; font-weight: 700; letter-spacing: 0.4px; padding: 2px 7px; border-radius: 999px; }
      .vm-soc-pill-auto { background: rgba(0, 200, 83, 0.14); color: var(--giq-green-txt); border: 1px solid rgba(0, 200, 83, 0.35); }
      .vm-soc-pill-manual { background: rgba(255, 179, 0, 0.18); color: var(--giq-amber-txt); border: 1px solid rgba(255, 179, 0, 0.55); }
      .vm-soc-ctrl { min-width: 115px; }

      .slider-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 8px; }
      .slider-top .ctrl-label { margin-bottom: 0; }
      .slider-val { font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
      input[type="range"] { width: 100%; accent-color: #29B6F6; cursor: pointer; }
      .actions-row-5 { display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); gap: 8px; }
      .act-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 7px;
        background: var(--giq-surf-2);
        border: 1px solid var(--giq-surf-3);
        color: var(--giq-ink);
        padding: 10px 12px;
        border-radius: 10px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s;
      }
      .act-btn:hover { background: var(--giq-surf-3); border-color: var(--giq-bdr-2); }
      .act-icon svg { width: 15px; height: 15px; fill: currentColor; display: block; flex-shrink: 0; }
      .act-btn.sent { background: rgba(0, 200, 83, 0.2); border-color: rgba(0, 230, 118, 0.6); color: var(--giq-green-txt); }

      /* Mobile / Narrow Viewport Safeguards */
      @container (max-width: 480px) {
        .agenda-table { font-size: 9.5px; }
        .agenda-table th { font-size: 8px; padding: 5px 2px; letter-spacing: 0.1px; }
        .agenda-table td { padding: 5px 2px; }
        .agenda-table th:first-child, .agenda-table td:first-child { padding-left: 5px; }
        .agenda-table th:last-child, .agenda-table td:last-child { padding-right: 5px; }
        .agenda-table td.mono .act-tag,
        .agenda-table td.mono .hold-tag,
        .agenda-table td.mono .est-tag {
          display: block;
          width: fit-content;
          margin: 2px 0 0;
          font-size: 7px;
          padding: 1px 3px;
          line-height: 1.1;
        }
        .agenda-table .badge { font-size: 8.5px; padding: 1.5px 4px; gap: 2px; }
        .agenda-table .badge svg { display: none; }
      }
      @container (max-width: 440px) {
        .card { padding: 12px 10px; border-radius: 14px; }
        .gvis-header-right { width: 100%; justify-content: flex-start; }
        .tabs { width: 100%; justify-content: space-between; flex-wrap: nowrap; gap: 2px; }
        .tab-btn { flex: 1 1 auto; min-width: 0; padding: 6px 5px; font-size: 11px; text-align: center; white-space: nowrap; }
        .hero-soc { font-size: 26px; }
        .stats-grid { grid-template-columns: minmax(0, 1fr); }
        .ledger-strip { grid-template-columns: minmax(0, 1fr); }
        .vm-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        .cal-sub { white-space: normal; word-break: break-word; }
      }
      @container (max-width: 390px) {
        .tab-btn { padding: 6px 3px; font-size: 10.5px; }
        .agenda-table { font-size: 9px; }
        .agenda-table th { font-size: 7.5px; padding: 4px 1.5px; }
        .agenda-table td { padding: 4px 1.5px; }
        .agenda-table .badge { font-size: 8px; padding: 1px 3px; }
      }

      /* Colors */
      .amber { color: #FFC107; }
      .blue { color: var(--giq-cyan-txt); }
      .cyan { color: #29B6F6; }
      .purple { color: var(--giq-purple-txt); }
      .red { color: var(--giq-red-txt); }
      .green { color: var(--giq-green-txt); }
      .teal { color: #26A69A; }
    `;
  }
}
