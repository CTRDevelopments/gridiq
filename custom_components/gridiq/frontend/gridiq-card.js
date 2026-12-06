/**
 * GridIQ Energy & Thermal Controller Suite (v2.2.14 / Integration v0.3.4)
 * Auto-discovers entities from the GridIQ Home Assistant integration via WebSocket
 * (`gridiq/get_config`) with full domain-aware service routing and standalone fallback.
 *
 * Registers two self-contained Lovelace Web Components:
 *   1. custom:gridiq-card          (Electrical orchestration: Live, Agenda, Rates, Solar & Controls)
 *   2. custom:gridiq-thermal-card  (Standalone Thermal Envelope, Heat Pump & DHW sister card)
 */

const GRIDIQ_DEFAULTS = {
  title: 'GridIQ',
  entities: {
    // Core Battery, Solar & Grid Telemetry
    battery_soc: 'sensor.home_battery_percentage',
    battery_power: 'sensor.battery_power_victron',
    battery_capacity: 'input_number.house_battery_size',
    pv_power: 'sensor.pv_power_victron',
    pv_daily: 'sensor.daily_pv_power_victron',
    grid_power: 'sensor.grid_power_victron',
    grid_import_daily: '',
    grid_export_daily: 'sensor.daily_energy_to_grid',
    grid_switch_position: 'sensor.grid_switch_position',
    home_power: 'sensor.home_power_consumption_kw',
    daily_usage_hourly: 'sensor.daily_energy_hourly_usage',
    solcast_today: 'sensor.solcast_pv_forecast_forecast_today',
    solcast_tomorrow: 'sensor.solcast_pv_forecast_forecast_tomorrow',
    solar_damping_status: 'sensor.adaptivedamping',
    agile_import_rates: '',
    agile_export_rates: '',
    phase_l1: 'sensor.home_power_consumption_l1',
    phase_l2: 'sensor.home_power_consumption_l2',
    phase_l3: 'sensor.home_power_consumption_l3',
    heat_pump_power: 'sensor.shelly_pro_em50_02_heat_pump_power',
    ev_power: 'sensor.ev_charge_station_total_power',
    eddi_power: 'sensor.myenergi_eddi_21450158_internal_load_ct1',
    actual_spend_today: 'sensor.electricity_spend',
    actual_rebate_today: 'sensor.electricity_rebate',
    net_cost_today: 'sensor.total_electricity_cost',
    active_import_rate: '',
    active_export_rate: 'sensor.active_export_rate',

    // Dispatch & Tariff Engines
    dispatcher_sensor: 'sensor.target_victron_export_kw',
    overnight_target: 'sensor.overnight_target_soc',
    simulator_sensor: 'sensor.tariff_comparison_simulator',
    modbus_register: 'sensor.victron_modbus_export_register',
    free_energy_calendar: 'calendar.free_energy',
    intelligent_dispatching: 'binary_sensor.octopus_energy_00000000_0002_4000_8020_0000000658a3_intelligent_dispatching',
    octopus_off_peak: 'binary_sensor.octopus_energy_electricity_23e1020135_1170001731707_off_peak',

    // Master & Inverter Controls
    dispatcher_enable: 'input_boolean.input_boolean_enable_victron_dispatcher',
    off_grid_idle_enable: 'input_boolean.off_grid_during_idle',
    peak_arbitrage_topup: '',
    hp_quarantine: 'input_boolean.enable_heat_pump_quarantine',
    tariff_strategy: 'input_select.active_tariff_strategy',
    victron_mode: 'input_select.victron_mode',
    ess_min_soc: 'input_select.victron_ess_min_soc',

    // Hardware & Tariff Limits
    free_energy_cap: 'input_number.free_energy_import_cap_kwh',
    min_target_soc: 'input_number.end_of_day_target_soc',
    max_charge_rate: 'input_number.battery_charging_rate_kw',
    idle_export_buffer: 'input_number.agile_idle_export_buffer',
    solar_derate: 'input_number.solar_forecast_derate_pct',
    peak_buy_price: 'input_number.electricity_peak_cost',
    offpeak_buy_price: 'input_number.electricity_off_peak_cost',
    flat_export_price: 'input_number.electricity_export_rebate',
    standing_charge: 'input_number.standing_charge',
    arbitrage_margin: 'input_number.input_number_arbitrage_margin_pct',
    round_trip_efficiency: 'input_number.battery_round_trip_efficiency',
    confidence_bias: 'input_number.input_number_charge_confidence_bias',
    opt_weight_export: 'input_number.optimizer_weight_peak_export',
    opt_weight_soc: 'input_number.optimizer_weight_min_soc',
    damping_write_enable: 'input_boolean.adaptivedamping_write_enable',
    damping_history: 'input_number.adaptivedamping_history',
    damping_delta_scale: 'input_number.adaptivedamping_delta_scale',

    // Thermal & Heat Pump Telemetry (Used by both cards)
    indoor_temp: 'sensor.average_indoor_temperature',
    outdoor_temp: 'sensor.outdoor_temperature_temperature',
    active_target_temp: 'sensor.active_target_temperature',
    predicted_hp: 'sensor.predicted_heatpump_load',
    hp_offpeak_usage: 'sensor.predicted_hp_off_peak_usage',
    hp_peak_usage: 'sensor.predicted_hp_on_peak_usage',
    home_htc: 'sensor.home_htc',
    design_htc: 'input_number.design_htc_heat_geek',
    design_heat_loss: 'input_number.design_heat_loss_heat_geek',
    home_tau: 'input_number.home_time_constant_tau',
    home_thermal_mass: 'sensor.home_thermal_mass',
    solar_gain_coeff: 'sensor.solar_gain_coefficient',
    solar_calibrator_status: 'sensor.solar_calibrator_status',
    tau_history: 'sensor.home_tau_history',
    solar_gain_history: 'sensor.home_solar_gain_history',
    dhw_result: 'sensor.dhw_optimization_result',
    dhw_cylinder_temp: 'sensor.dhw_cylinder_temperature',

    // Thermal & Heat Pump Controls (Used by gridiq-thermal-card)
    mpc_master_switch: 'input_boolean.mpc_master_switch',
    dhw_auto_schedule: 'input_boolean.dhw_auto_schedule_enable',
    eddi_watchdog: 'input_boolean.eddi_watchdog_active',
    solar_cal_armed: 'input_boolean.solar_calibration_armed',
    decay_cal_armed: 'input_boolean.thermal_decay_calibration_armed',
    cal_test_active: 'input_boolean.calibration_test_active',
    target_temp_offpeak: 'input_number.target_temp_offpeak',
    target_temp_day: 'input_number.target_temp_day',
    target_temp_cooling: 'input_number.target_cooling_temperature',
    target_flow_cooling: 'input_number.target_cooling_flowtemp',
    hp_room_mod: 'input_select.heatpump_room_temp_mod',
    hp_heating_curve: 'input_number.heatpump_heating_curve',
    hp_summer_cutoff: 'input_number.heating_summer_cutoff',
    hp_max_output: 'input_number.heatpump_power_output',
    hp_min_elec: 'input_number.heatpump_min_elec_power',
    hp_standby_power: 'input_number.heatpump_standby_power',
    solar_cal_alpha: 'input_number.solar_calibrator_alpha',
    dhw_setpoint: 'input_number.domestic_hot_water_setpoint',
    dhw_volume: 'input_number.domestic_hot_water_volume',
    eddi_boost_target: 'input_select.eddi_boost_target',
  },
  rooms: [
    { name: 'Lounge', entity: 'sensor.lounge_temperature_temperature' },
    { name: 'Dining', entity: 'sensor.dining_room_temperature_temperature' },
    { name: 'Snug', entity: 'sensor.snug_temperature_temperature' },
    { name: 'Utility', entity: 'sensor.utility_room_temperature_temperature' },
    { name: 'Hallway', entity: 'sensor.hallway_temperature_temperature' },
    { name: 'Landing', entity: 'sensor.landing_temperature_temperature' },
    { name: 'Kitchen', entity: 'sensor.kitchen_temperature_temperature' },
  ],
};

const HOUR_NAMES = [
  '12am', '1am', '2am', '3am', '4am', '5am', '6am', '7am', '8am', '9am', '10am', '11am',
  '12pm', '1pm', '2pm', '3pm', '4pm', '5pm', '6pm', '7pm', '8pm', '9pm', '10pm', '11pm',
];

const SOLCAST_POLL_LABELS = {
  disabled: 'Disabled (Solcast Auto)',
  '30m': 'Every 30 min',
  '60m_at_30': 'Hourly at :30',
  '60m_daylight': 'Hourly :30 (Daylight)',
  '120m_daylight': 'Every 2h (Daylight)',
  '240m_daylight': 'Every 4h (Daylight)',
};

const RATE_BADGE_SVGS = {
  export: '<svg viewBox="0 0 24 24"><path d="M5 12l1.41 1.41L11 8.83V20h2V8.83l4.59 4.58L19 12l-7-7-7 7z"/></svg>',
  peak: '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>',
  charge: '<svg viewBox="0 0 24 24"><path d="M19 12l-1.41-1.41L13 15.17V4h-2v11.17l-4.59-4.58L5 12l7 7 7-7z"/></svg>',
};

const WINDOW_BADGE_SVGS = {
  offpeak: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.39 5.39 0 0 1-4.4 2.26 5.4 5.4 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/></svg>',
  intelligent: '<svg viewBox="0 0 24 24"><path d="M11 21h-1l1-7H7.5c-.58 0-.57-.32-.38-.66l.1-.16L12.5 3h1l-1 7h3.51c.49 0 .56.33.47.51l-.07.15L11 21zm7.5-15.5L17 4l-1.5 1.5L14 7l1.5 1.5L17 10l1.5-1.5L20 7l-1.5-1.5z"/></svg>',
  free: '<svg viewBox="0 0 24 24"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8L12 2z"/></svg>',
  peak_topup: '<svg viewBox="0 0 24 24"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
  peak: '<svg viewBox="0 0 24 24"><path d="M5 12l1.41 1.41L11 8.83V20h2V8.83l4.59 4.58L19 12l-7-7-7 7z"/></svg>',
};

// =============================================================================
// SHARED BASE CLASS (AUTO-DISCOVERY, PER-TAB FILTERING & PERSISTENT SHELL)
// =============================================================================
class GridIQBaseElement extends HTMLElement {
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

  _computeWatchedSignature(keys = [], rawEntityIds = []) {
    if (!this._hass) return '';
    const states = this._hass.states;
    const parts = [];
    for (let i = 0; i < keys.length; i++) {
      const eid = this._config.entities[keys[i]];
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
        if (typeof this._fetchHourlySolar === 'function') this._fetchHourlySolar(true);
        if (typeof this._fetchTodayHistory === 'function') this._fetchTodayHistory(true);
        if (typeof this._fetchCalendarEvents === 'function') this._fetchCalendarEvents(true);
        if (typeof this._fetchThermalHistory === 'function') this._fetchThermalHistory(true);

        this._render(true);
        return;
      }
      this._wsError = 'empty_response';
    } catch (err) {
      const code = err && err.code ? String(err.code) : '';
      const msg = err && err.message ? String(err.message) : '';
      this._wsError = [code, msg].filter(Boolean).join(': ') || String(err || 'ws_error');
      console.warn('[GridIQ] gridiq/get_config failed; falling back to legacy defaults:', err);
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

  _st(key) {
    if (!this._hass) return null;
    const eid = this._config.entities[key];
    return eid ? this._hass.states[eid] || null : null;
  }

  _num(key, fallback = 0) {
    const s = this._st(key);
    if (!s || s.state === 'unknown' || s.state === 'unavailable') return fallback;
    const v = parseFloat(String(s.state).replace(/[£$€°C]/g, ''));
    return Number.isFinite(v) ? v : fallback;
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
    const eid = this._config.entities[key];
    if (!eid) return;
    this._callService('homeassistant', 'toggle', { entity_id: eid });
  }

  _setNumber(key, value) {
    const eid = this._config.entities[key];
    if (!eid) return;
    const domain = eid.split('.')[0];
    const targetDomain = domain === 'number' ? 'number' : 'input_number';
    this._callService(targetDomain, 'set_value', { entity_id: eid, value: Number(value) });
  }

  _setSelect(key, option) {
    const eid = this._config.entities[key];
    if (!eid) return;
    const domain = eid.split('.')[0];
    const targetDomain = domain === 'select' ? 'select' : 'input_select';
    this._callService(targetDomain, 'select_option', { entity_id: eid, option });
  }

  _triggerAction(btnKey, fallbackSvc) {
    const btnEid = btnKey ? this._config.entities[btnKey] : null;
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
    root.querySelectorAll('[data-toggle]').forEach((el) => {
      el.addEventListener('click', () => this._toggleEntity(el.dataset.toggle));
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
          else if (fmt === 'kw') label.textContent = `${v.toFixed(1)} kW`;
          else if (fmt === 'w') label.textContent = `${v.toFixed(0)} W`;
          else if (fmt === 'temp') label.textContent = `${v.toFixed(1)}°C`;
          else if (fmt === 'liters') label.textContent = `${v.toFixed(0)} L`;
          else if (fmt === 'eff') label.textContent = `${(v * 100).toFixed(0)}% (${v.toFixed(2)})`;
          else if (fmt === 'eff2') label.textContent = v.toFixed(2);
          else if (fmt === 'dec') label.textContent = v.toFixed(1);
          else if (fmt === 'days') label.textContent = `${v.toFixed(0)} d`;
          else if (fmt === 'raw') label.textContent = v.toFixed(0);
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
        height: auto;
        margin-bottom: 16px;
        container-type: inline-size;
        font-family: var(--paper-font-body1_-_font-family, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
        color: var(--primary-text-color, #f1f3f5);
      }
      * { box-sizing: border-box; }
      .card {
        background: var(--ha-card-background, var(--card-background-color, #16181d));
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 18px;
        padding: 18px 20px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
        width: 100%;
        height: auto;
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
      }
      .brand-badge {
        width: 30px;
        height: 30px;
        border-radius: 8px;
        background: linear-gradient(135deg, #7B1FA2, #29B6F6);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 14px;
        font-weight: 800;
        color: #fff;
      }
      .brand-badge-thermal {
        background: linear-gradient(135deg, #FF7043, #FFB300);
      }
      .tabs {
        display: flex;
        background: rgba(255, 255, 255, 0.05);
        padding: 3px;
        border-radius: 10px;
        gap: 2px;
        flex-wrap: wrap;
      }
      .tab-btn {
        background: transparent;
        border: none;
        color: rgba(255, 255, 255, 0.65);
        padding: 7px 14px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s ease;
      }
      .tab-btn.active {
        background: rgba(255, 255, 255, 0.14);
        color: #fff;
      }

      /* Tooltips */
      [data-tip] { position: relative; }
      [data-tip]:hover::after {
        content: attr(data-tip);
        position: absolute;
        bottom: calc(100% + 8px);
        left: 50%;
        transform: translateX(-50%);
        background: #1f232d;
        color: #f8f9fa;
        border: 1px solid rgba(255, 255, 255, 0.18);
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
      .var-ahead { background: rgba(0, 230, 118, 0.16); color: #69F0AE; border: 1px solid rgba(0, 230, 118, 0.45); }
      .var-behind { background: rgba(255, 82, 82, 0.16); color: #FF8A80; border: 1px solid rgba(255, 82, 82, 0.45); }
      .var-hp { background: rgba(255, 112, 67, 0.16); color: #FFAB91; border: 1px solid rgba(255, 112, 67, 0.45); }
      .var-amber { background: rgba(255, 179, 0, 0.16); color: #FFE082; border: 1px solid rgba(255, 179, 0, 0.45); }
      .var-cyan { background: rgba(0, 229, 255, 0.14); color: #84FFFF; border: 1px solid rgba(0, 229, 255, 0.42); }
      .var-neutral { background: rgba(255, 255, 255, 0.08); color: rgba(255, 255, 255, 0.78); border: 1px solid rgba(255, 255, 255, 0.14); }

      /* Responsive Wide Layout */
      .live-layout { display: grid; grid-template-columns: 1fr; gap: 14px; }
      .live-right { display: flex; flex-direction: column; gap: 12px; }
      @container (min-width: 740px) {
        .live-layout { grid-template-columns: 1fr 1.18fr; align-items: stretch; }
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
        border: 1px solid rgba(255,255,255,0.12);
        cursor: pointer;
      }
      .alert-dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
      .alert-title { font-size: 13px; font-weight: 600; }
      .alert-sub { font-size: 11.5px; opacity: 0.78; margin-top: 2px; }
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
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 14px;
        padding: 16px;
        margin-bottom: 12px;
        transition: border-color 0.3s, box-shadow 0.3s;
      }
      .hero-offgrid { border-color: rgba(171, 71, 188, 0.65); box-shadow: 0 0 20px rgba(171, 71, 188, 0.18); }
      .hero-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap; }
      .hero-pills { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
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
      .pill-purple { background: rgba(171, 71, 188, 0.2); color: #E1BEE7; border: 1px solid rgba(171, 71, 188, 0.5); }
      .pill-green { background: rgba(0, 200, 83, 0.15); color: #A5D6A7; border: 1px solid rgba(0, 200, 83, 0.35); }
      .pill-amber { background: rgba(255, 152, 0, 0.18); color: #FFE082; border: 1px solid rgba(255, 179, 0, 0.45); }
      .pill-cyan { background: rgba(0, 229, 255, 0.14); color: #84FFFF; border: 1px solid rgba(0, 229, 255, 0.4); }
      .pill-pulse { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
      .bar-track {
        position: relative;
        height: 11px;
        background: rgba(255, 255, 255, 0.08);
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
        gap: 8px;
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
          var(--shim-base, rgba(255,255,255,0.1)) 0deg,
          var(--shim-base, rgba(255,255,255,0.1)) 235deg,
          var(--shim-glow, rgba(255,255,255,0.5)) 305deg,
          var(--shim-bright, #fff) 340deg,
          var(--shim-base, rgba(255,255,255,0.1)) 360deg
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
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 13px;
        padding: 9px 13px;
        margin-bottom: 12px;
        cursor: pointer;
        transition: background 0.2s, border-color 0.2s;
      }
      .cal-strip:hover {
        background: rgba(255, 255, 255, 0.06);
        border-color: rgba(41, 182, 246, 0.45);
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
      .cal-day { font-size: 17px; font-weight: 800; color: #90CAF9; margin: 1px 0; font-variant-numeric: tabular-nums; }
      .cal-strip-live .cal-day { color: #84FFFF; }
      .cal-mon { font-size: 8.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; opacity: 0.72; }
      .cal-div { width: 2px; height: 34px; border-radius: 2px; background: rgba(66, 165, 245, 0.55); flex-shrink: 0; }
      .cal-strip-live .cal-div { background: #00E5FF; }
      .cal-body { flex: 1; min-width: 0; }
      .cal-title-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
      .cal-title { font-size: 12.5px; font-weight: 600; }
      .cal-sub { font-size: 11px; opacity: 0.7; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .cal-live-dot { width: 7px; height: 7px; border-radius: 50%; background: #00E5FF; box-shadow: 0 0 8px #00E5FF; flex-shrink: 0; }
      .cal-right { display: flex; align-items: center; gap: 4px; opacity: 0.58; flex-shrink: 0; }
      .cal-icon svg { width: 15px; height: 15px; fill: currentColor; display: block; }

      /* 2x2 & 4-Up Stat Tiles */
      .stats-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 12px; }
      .stats-grid-4 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; margin-bottom: 12px; }
      @container (min-width: 640px) {
        .stats-grid-4 { grid-template-columns: repeat(4, 1fr); }
      }
      .stat-tile {
        position: relative;
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.07);
        border-radius: 13px;
        padding: 12px 14px;
      }
      .tile-purple { border-color: rgba(171, 71, 188, 0.5); background: rgba(171, 71, 188, 0.07); }
      .stat-label { font-size: 10px; font-weight: 700; letter-spacing: 0.7px; opacity: 0.55; }
      .stat-val { font-size: 19px; font-weight: 700; margin: 4px 0 3px 0; }
      .stat-sub { font-size: 11.5px; opacity: 0.72; line-height: 1.3; }

      /* Room Zone Strip */
      .room-strip { display: flex; flex-wrap: wrap; gap: 6px; }
      .rm-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: rgba(255, 255, 255, 0.035);
        border: 1px solid rgba(255, 255, 255, 0.08);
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
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 13px;
        padding: 12px 14px;
        cursor: pointer;
        transition: background 0.2s;
      }
      .brain-card:hover { background: rgba(255, 255, 255, 0.07); }
      .brain-icon { font-size: 20px; }
      .brain-text { flex: 1; }
      .brain-title { font-size: 13.5px; font-weight: 600; }
      .brain-sub { font-size: 11.5px; opacity: 0.68; margin-top: 2px; }
      .brain-arrow { font-size: 20px; opacity: 0.5; }

      /* Proportional SVG Charts */
      .chart-card {
        background: rgba(255, 255, 255, 0.025);
        border: 1px solid rgba(255, 255, 255, 0.07);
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
      .chart-title-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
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
        grid-template-columns: 44px 1fr;
        align-items: center;
        background: rgba(255, 255, 255, 0.025);
        border: 1px solid rgba(255, 255, 255, 0.06);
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
        color: rgba(255, 255, 255, 0.78);
        font-variant-numeric: tabular-nums;
      }
      .rate-row.rate-now .rate-time { color: #FFE082; font-weight: 700; }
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
        color: #E8FFF1;
      }
      .rate-high { background: rgba(46, 174, 96, 0.28); border: 1px solid rgba(76, 175, 80, 0.5); color: #A5F3C1; }
      .rate-mid { background: rgba(38, 166, 154, 0.18); border: 1px solid rgba(38, 166, 154, 0.4); color: #80CBC4; }
      .rate-low { background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.1); color: rgba(255, 255, 255, 0.78); }
      .rate-plunge {
        background: linear-gradient(90deg, rgba(0, 229, 255, 0.3), rgba(41, 182, 246, 0.22));
        border: 1px solid rgba(0, 229, 255, 0.65);
        color: #E0F7FA;
      }
      .rate-warn { background: rgba(255, 167, 38, 0.2); border: 1px solid rgba(255, 167, 38, 0.45); color: #FFE082; }
      .rate-danger { background: rgba(239, 83, 80, 0.22); border: 1px solid rgba(239, 83, 80, 0.5); color: #FFCDD2; }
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
      .rate-act-exp { background: rgba(224, 64, 251, 0.24); border: 1px solid rgba(234, 128, 252, 0.65); color: #F3B3FF; }
      .rate-act-chg { background: rgba(41, 182, 246, 0.24); border: 1px solid rgba(129, 212, 250, 0.65); color: #B3E5FC; }
      .rate-act-peak { background: rgba(255, 179, 0, 0.28); border: 1px solid rgba(255, 224, 130, 0.75); color: #FFE082; }
      .rates-legend-inline { display: inline-flex; align-items: center; gap: 12px; flex-wrap: wrap; }
      .rate-leg-item { display: inline-flex; align-items: center; gap: 5px; font-weight: 600; }

      /* Agenda & Tables */
      .ledger-strip { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }
      .ledger-box {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.07);
        border-radius: 12px;
        padding: 11px 14px;
        cursor: pointer;
      }
      .ledger-win { border-color: rgba(0, 230, 118, 0.55); background: rgba(0, 230, 118, 0.06); }
      .ledger-name { font-size: 11.5px; opacity: 0.72; }
      .ledger-val { font-size: 18px; font-weight: 700; margin: 3px 0; }
      .ledger-tag { font-size: 10.5px; font-weight: 600; opacity: 0.65; }
      .filter-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
      .seg-group { display: flex; background: rgba(255,255,255,0.05); padding: 3px; border-radius: 9px; flex-wrap: wrap; }
      .seg-btn {
        background: transparent;
        border: none;
        color: rgba(255,255,255,0.65);
        padding: 5px 12px;
        border-radius: 7px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
      }
      .seg-btn.active { background: rgba(255,255,255,0.14); color: #fff; }
      .table-wrap { width: 100%; overflow-x: hidden; border: 1px solid rgba(255,255,255,0.07); border-radius: 12px; }
      .agenda-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
      .agenda-table th {
        text-align: left;
        padding: 7px 4px;
        background: rgba(255,255,255,0.04);
        font-size: 9.5px;
        text-transform: uppercase;
        letter-spacing: 0.3px;
        opacity: 0.68;
      }
      .agenda-table td { padding: 6px 4px; border-top: 1px solid rgba(255,255,255,0.05); }
      .agenda-table th:first-child, .agenda-table td:first-child { padding-left: 8px; }
      .agenda-table th:last-child, .agenda-table td:last-child { padding-right: 8px; text-align: right; }
      .agenda-table tr.row-actual td {
        background: rgba(0, 229, 255, 0.025);
        opacity: 0.85;
      }
      .agenda-table tr.row-actual td:first-child {
        border-left: 2px solid rgba(0, 229, 255, 0.65);
        padding-left: 6px;
      }
      .agenda-table tr.row-divider-banner td {
        padding: 4px 8px;
        background: rgba(255, 214, 0, 0.07);
        border-top: 1px solid rgba(255, 214, 0, 0.45);
        border-bottom: 1px solid rgba(255, 214, 0, 0.22);
        color: #FFE082;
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
        color: #84FFFF;
        border: 1px solid rgba(0, 229, 255, 0.38);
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
      .badge-cyan { background: rgba(0, 229, 255, 0.18); color: #84FFFF; border: 1px solid rgba(0, 229, 255, 0.35); }
      .badge-emerald { background: rgba(0, 230, 118, 0.16); color: #69F0AE; border: 1px solid rgba(0, 230, 118, 0.35); }
      .badge-blue { background: rgba(33, 150, 243, 0.2); color: #90CAF9; }
      .badge-amber { background: rgba(255, 179, 0, 0.22); color: #FFE082; border: 1px solid rgba(255, 179, 0, 0.35); }
      .badge-purple { background: rgba(224, 64, 251, 0.18); color: #EA80FC; }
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
        background: rgba(255,255,255,0.03);
        border: 1px solid rgba(255,255,255,0.08);
        cursor: pointer;
      }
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
        background: rgba(255,255,255,0.16);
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
        background: rgba(255,255,255,0.03);
        border: 1px solid rgba(255,255,255,0.07);
        border-radius: 12px;
        padding: 10px 12px;
      }
      .no-mb { margin-bottom: 0 !important; }
      .ctrl-label { display: block; font-size: 11.5px; font-weight: 600; opacity: 0.82; margin-bottom: 5px; }
      .ctrl-select, .num-inp {
        width: 100%;
        background: #1e2128;
        color: #fff;
        border: 1px solid rgba(255,255,255,0.15);
        border-radius: 8px;
        padding: 6px 9px;
        font-size: 12.5px;
      }

      .stepper { display: grid; grid-template-columns: 32px 1fr 32px; gap: 6px; align-items: center; }
      .step-btn {
        height: 32px;
        border-radius: 8px;
        border: 1px solid rgba(255,255,255,0.14);
        background: rgba(255,255,255,0.06);
        color: #fff;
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
        background: #1e2128;
        color: #fff;
        border: 1px solid rgba(255,255,255,0.15);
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
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 13px;
        padding: 12px 14px;
      }
      .vm-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 10px; flex-wrap: wrap; }
      .vm-title { font-size: 13px; font-weight: 600; }
      .vm-sub { font-size: 11.5px; opacity: 0.7; margin-top: 2px; }
      .vm-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
      .vm-tile {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 5px;
        padding: 11px 6px;
        border-radius: 11px;
        background: rgba(255, 255, 255, 0.035);
        border: 1px solid rgba(255, 255, 255, 0.08);
        color: rgba(255, 255, 255, 0.55);
        cursor: pointer;
        transition: all 0.2s ease;
      }
      .vm-tile:hover { background: rgba(255, 255, 255, 0.07); color: rgba(255, 255, 255, 0.9); }
      .vm-icon svg { width: 22px; height: 22px; fill: currentColor; display: block; }
      .vm-label { font-size: 12px; font-weight: 600; }
      .vm-badge { font-size: 9px; font-weight: 800; letter-spacing: 0.6px; padding: 1px 6px; border-radius: 999px; background: rgba(255, 255, 255, 0.14); }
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
        border-top: 1px solid rgba(255, 255, 255, 0.08);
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
      .vm-soc-pill-auto { background: rgba(0, 200, 83, 0.14); color: #A5D6A7; border: 1px solid rgba(0, 200, 83, 0.35); }
      .vm-soc-pill-manual { background: rgba(255, 179, 0, 0.18); color: #FFE082; border: 1px solid rgba(255, 179, 0, 0.55); }
      .vm-soc-ctrl { min-width: 115px; }

      .slider-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
      .slider-top .ctrl-label { margin-bottom: 0; }
      .slider-val { font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; }
      input[type="range"] { width: 100%; accent-color: #29B6F6; cursor: pointer; }
      .actions-row-5 { display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); gap: 8px; }
      .act-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 7px;
        background: rgba(255,255,255,0.06);
        border: 1px solid rgba(255,255,255,0.12);
        color: #fff;
        padding: 10px 12px;
        border-radius: 10px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s;
      }
      .act-btn:hover { background: rgba(255,255,255,0.14); border-color: rgba(255,255,255,0.24); }
      .act-icon svg { width: 15px; height: 15px; fill: currentColor; display: block; flex-shrink: 0; }
      .act-btn.sent { background: rgba(0, 200, 83, 0.2); border-color: rgba(0, 230, 118, 0.6); color: #69F0AE; }

      /* Colors */
      .amber { color: #FFC107; }
      .blue { color: #42A5F5; }
      .cyan { color: #29B6F6; }
      .purple { color: #CE93D8; }
      .red { color: #FF5252; }
      .green { color: #00E676; }
      .teal { color: #26A69A; }
    `;
  }
}// =============================================================================
// 1. MAIN CARD: custom:gridiq-card (LIVE | AGENDA | RATES | [SOLAR] | CONTROLS)
// =============================================================================
class GridIQCard extends GridIQBaseElement {
  constructor() {
    super();
    this._activeTab = 'live';
    this._agendaHorizon = 'Today';
    this._agendaTrack = 't3';
    this._ratesMode = 'export';
    this._ratesHorizon = 'Today';
    this._ratesFilter = 'all';

    this._solarHourlyArr = new Array(24).fill(0);
    this._solarLastFetchMs = 0;
    this._solarFetchedHour = -1;
    this._solarFetching = false;

    this._calEvents = [];
    this._calLastFetchMs = 0;
    this._calFetching = false;

    this._hpHourlyArr = new Array(24).fill(0);
    this._actualSocPts = [];
    this._actualExportPts = [];
    this._histLastFetchMs = 0;
    this._histFetching = false;
    this._histReqId = 0;

    this._lastLiveFastSig = '';
    this._shimmerState = {
      solar: { angle: 0, lastTs: performance.now(), rate: 1 },
      demand: { angle: 0, lastTs: performance.now(), rate: 1 },
    };
  }

  static getStubConfig() {
    return { title: 'GridIQ' };
  }

  setConfig(config) {
    this._userYamlEntities = config.entities || {};
    this._userYamlRooms = Array.isArray(config.rooms) ? config.rooms : null;
    this._config = {
      ...GRIDIQ_DEFAULTS,
      ...config,
      entities: { ...GRIDIQ_DEFAULTS.entities, ...this._userYamlEntities },
    };
    this._wsLoaded = false;
    this._wsRetries = 0;
    this._wsError = null;
    this._lastWatchedSig = '';
    this._lastLiveFastSig = '';
    this._shellKey = '';
    this._render(true);
  }

  set hass(hass) {
    this._hass = hass;
    this._fetchIntegrationConfig();
    this._fetchHourlySolar();
    this._fetchTodayHistory();
    this._fetchCalendarEvents();
    this._handleHassRender();
  }

  _getTabWatchedConfig(tab) {
    if (tab === 'live') {
      const isThreePhase = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.three_phase) : true;
      const maxPhaseKw = isThreePhase
        ? Math.max(Math.abs(this._readKw('phase_l1')), Math.abs(this._readKw('phase_l2')), Math.abs(this._readKw('phase_l3')))
        : Math.abs(this._readKw('home_power'));
      const highPhaseFlag = maxPhaseKw > 5.5 ? '1' : '0';
      const minuteBucket = Math.floor(Date.now() / 60000);
      return {
        structuralKeys: [
          'dispatcher_enable', 'free_energy_calendar', 'intelligent_dispatching', 'free_energy_cap',
          'grid_switch_position', 'simulator_sensor', 'daily_usage_hourly', 'solcast_today',
          'predicted_hp', 'tariff_strategy', 'dispatcher_sensor', 'overnight_target', 'battery_capacity',
        ],
        fastKeys: [
          'battery_soc', 'battery_power', 'pv_power', 'pv_daily', 'home_power',
          'heat_pump_power', 'ev_power', 'eddi_power', 'grid_power', 'grid_export_daily',
          'net_cost_today', 'actual_spend_today', 'actual_rebate_today',
          'active_export_rate', 'active_import_rate', 'standing_charge',
          'phase_l1', 'phase_l2', 'phase_l3',
        ],
        rawIds: [],
        extra: `hp:${highPhaseFlag}|m:${minuteBucket}|cal:${this._calEvents.length}`,
      };
    }

    if (tab === 'agenda') {
      return {
        structuralKeys: ['simulator_sensor', 'grid_switch_position', 'modbus_register', 'tariff_strategy'],
        fastKeys: [],
        rawIds: [],
        extra: `${this._agendaHorizon}|${this._agendaTrack}`,
      };
    }

    if (tab === 'rates') {
      const slotBucket = Math.floor(Date.now() / 1800000);
      return {
        structuralKeys: [
          'simulator_sensor', 'agile_export_rates', 'agile_import_rates',
          'tariff_strategy', 'peak_buy_price', 'round_trip_efficiency', 'arbitrage_margin',
        ],
        fastKeys: [],
        rawIds: [],
        extra: `${this._ratesMode}|${this._ratesHorizon}|${this._ratesFilter}|s:${slotBucket}`,
      };
    }

    if (tab === 'solar') {
      const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
      const prefix = baseEid.endsWith('_today') ? baseEid.slice(0, -6) : 'sensor.solcast_pv_forecast_forecast';
      return {
        structuralKeys: [
          'solcast_today', 'solcast_tomorrow', 'solar_damping_status',
          'damping_write_enable', 'damping_history', 'damping_delta_scale', 'pv_daily',
        ],
        fastKeys: [],
        rawIds: [
          `${prefix}_remaining_today`,
          `${prefix}_day_3`, `${prefix}_day_4`, `${prefix}_day_5`, `${prefix}_day_6`, `${prefix}_day_7`,
        ],
        extra: '',
      };
    }

    return {
      structuralKeys: [
        'dispatcher_enable', 'off_grid_idle_enable', 'peak_arbitrage_topup', 'hp_quarantine',
        'tariff_strategy', 'victron_mode', 'grid_switch_position', 'ess_min_soc',
        'battery_capacity', 'min_target_soc', 'max_charge_rate', 'free_energy_cap',
        'idle_export_buffer', 'solar_derate', 'peak_buy_price', 'offpeak_buy_price',
        'flat_export_price', 'standing_charge', 'arbitrage_margin', 'round_trip_efficiency',
        'confidence_bias', 'opt_weight_export', 'opt_weight_soc', 'simulator_sensor',
      ],
      fastKeys: [],
      rawIds: [],
      extra: '',
    };
  }

  _handleHassRender() {
    if (!this._hass) return;
    if (this._isSliding || this._isEditingInput() || this._isPointerDown) {
      this._pendingHassRender = true;
      return;
    }

    const cfg = this._getTabWatchedConfig(this._activeTab);
    const structSig = `${this._activeTab}||${cfg.extra}||${this._computeWatchedSignature(cfg.structuralKeys, cfg.rawIds)}`;

    if (structSig !== this._lastWatchedSig) {
      this._lastWatchedSig = structSig;
      if (this._activeTab === 'live') {
        this._lastLiveFastSig = this._computeWatchedSignature(cfg.fastKeys);
      }
      this._render();
      return;
    }

    if (this._activeTab === 'live') {
      const fastSig = this._computeWatchedSignature(cfg.fastKeys);
      if (fastSig !== this._lastLiveFastSig) {
        this._lastLiveFastSig = fastSig;
        this._updateLiveInPlace();
      }
    }
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _isSolcastEnabled() {
    if (this._wsMeta && this._wsMeta.features && this._wsMeta.features.solcast !== undefined) {
      return Boolean(this._wsMeta.features.solcast);
    }
    return Boolean(this._st('solcast_today') || this._st('solar_damping_status'));
  }

  _parseHourlySeries(raw, fallbackVal = 0) {
    const out = new Array(24).fill(fallbackVal);
    if (Array.isArray(raw)) {
      for (let i = 0; i < Math.min(24, raw.length); i++) {
        const v = Number(raw[i]);
        if (Number.isFinite(v)) out[i] = v;
      }
      return out;
    }
    if (raw && typeof raw === 'object') {
      Object.entries(raw).forEach(([k, val]) => {
        const hr = parseInt(k, 10);
        const v = Number(val);
        if (hr >= 0 && hr < 24 && Number.isFinite(v)) out[hr] = v;
      });
    }
    return out;
  }

  _getDampingTelemetry() {
    const rawFactors =
      this._attr('solar_damping_status', 'factors', null) ||
      this._attr('solar_damping_status', 'data', null) ||
      (this._wsMeta && this._wsMeta.damping_factors) ||
      null;

    const rawDeltas =
      this._attr('solar_damping_status', 'deltas', null) ||
      this._attr('solar_damping_status', 'changes', null) ||
      this._attr('solar_damping_status', 'factor_deltas', null) ||
      this._attr('solar_damping_status', 'damping_changes', null) ||
      (this._wsMeta && this._wsMeta.damping_deltas) ||
      null;

    const factors = this._parseHourlySeries(rawFactors, 1.0).map((v) => Math.max(0, Math.min(1, v)));
    const deltas = this._parseHourlySeries(rawDeltas, 0.0);
    return { factors, deltas };
  }

  _getPeakChargeTriggerP() {
    const fromSim = Number(this._attr('simulator_sensor', 'peak_charge_trigger_p', NaN));
    if (Number.isFinite(fromSim) && fromSim > 0) return fromSim;
    const peakBuy = this._num('peak_buy_price', 0.3426);
    const peakP = peakBuy < 2.0 ? peakBuy * 100 : peakBuy;
    const rte = Math.max(0.5, this._num('round_trip_efficiency', 0.9));
    const margin = Math.max(0, this._num('arbitrage_margin', 10));
    return (peakP / rte) * (1 + margin / 100);
  }

  async _fetchCalendarEvents(force = false) {
    if (!this._hass || this._wsLoading) return;
    if (!force && this._calFetching) return;
    const calEid = this._config.entities.free_energy_calendar;
    if (!calEid || !this._hass.states[calEid]) return;

    const nowMs = Date.now();
    if (!force && this._calLastFetchMs && nowMs - this._calLastFetchMs < 300000) return;

    this._calFetching = true;
    const now = new Date();
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
    const endHorizon = new Date(startOfDay.getTime() + 7 * 24 * 3600 * 1000);

    try {
      const res = await this._hass.callWS({
        type: 'call_service',
        domain: 'calendar',
        service: 'get_events',
        service_data: {
          entity_id: calEid,
          start_date_time: startOfDay.toISOString(),
          end_date_time: endHorizon.toISOString(),
        },
        return_response: true,
      });
      const respMap = (res && res.response) || res || {};
      const calObj = respMap[calEid];
      this._calEvents = calObj && Array.isArray(calObj.events) ? calObj.events : [];
      this._calLastFetchMs = Date.now();
      this._calFetching = false;
      if (this._activeTab === 'live' && !this._isSliding && !this._isPointerDown) {
        this._lastWatchedSig = '';
        this._handleHassRender();
      }
    } catch (e) {
      this._calLastFetchMs = Date.now();
      this._calFetching = false;
    }
  }

  _readRawOctopusRatesForDate(entityKey, targetDate) {
    const st = this._st(entityKey);
    const raw =
      (st && st.attributes && (st.attributes.rates || st.attributes.all_rates || st.attributes.data)) ||
      null;
    if (!Array.isArray(raw) || !raw.length) return {};

    const unit = String((st && st.attributes && st.attributes.unit_of_measurement) || '').toLowerCase();
    const vals = raw
      .map((item) => Number(item && (item.value_inc_vat ?? item.value ?? item.rate)))
      .filter((v) => Number.isFinite(v));
    const maxAbs = vals.length ? Math.max(...vals.map((v) => Math.abs(v))) : 0;
    const isPounds = unit.includes('gbp') || unit.includes('£') || (!unit.includes('p/') && maxAbs <= 2.5);

    const out = {};
    const ty = targetDate.getFullYear();
    const tm = targetDate.getMonth();
    const td = targetDate.getDate();

    raw.forEach((item) => {
      if (!item) return;
      const startStr = item.start || item.valid_from || item.from;
      const rawVal = item.value_inc_vat ?? item.value ?? item.rate;
      if (!startStr || rawVal === undefined || rawVal === null) return;
      const d = new Date(startStr);
      if (Number.isNaN(d.getTime())) return;
      if (d.getFullYear() !== ty || d.getMonth() !== tm || d.getDate() !== td) return;
      const slotIdx = d.getHours() * 2 + (d.getMinutes() >= 30 ? 1 : 0);
      const numVal = Number(rawVal);
      if (slotIdx >= 0 && slotIdx < 48 && Number.isFinite(numVal)) {
        out[slotIdx] = isPounds ? numVal * 100 : numVal;
      }
    });
    return out;
  }

  _getRatesSeries(mode, horizon) {
    const now = new Date();
    const isTomorrow = horizon === 'Tomorrow';
    const targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() + (isTomorrow ? 1 : 0), 0, 0, 0, 0);

    const testReplay = Boolean(this._attr('simulator_sensor', 'test_override_active', false));
    const strategy = this._str('tariff_strategy', '');
    const isPureAgile = strategy.includes('Pure Agile') || strategy.includes('Agile Import');
    const actionTrack = isPureAgile ? 't2' : 't3';

    const suffix = isTomorrow ? '_tomorrow' : '';
    const t2Plan = this._attr('simulator_sensor', `t2_plan${suffix}`, []) || [];
    const t3Plan = this._attr('simulator_sensor', `t3_plan${suffix}`, []) || [];
    const actionPlan = actionTrack === 't2' ? t2Plan : t3Plan;

    const rawEntityKey = mode === 'export' ? 'agile_export_rates' : 'agile_import_rates';
    const rawMap = testReplay ? {} : this._readRawOctopusRatesForDate(rawEntityKey, targetDate);
    const hasRaw = Object.keys(rawMap).length > 0;

    const hasSimTomorrow =
      mode === 'export'
        ? Boolean(this._attr('simulator_sensor', 'has_tomorrow_export_rates', false))
        : Boolean(this._attr('simulator_sensor', 'has_tomorrow_import_rates', false));
    const isPublished = !isTomorrow || hasRaw || hasSimTomorrow || testReplay;

    const slots = [];
    for (let idx = 0; idx < 48; idx++) {
      const hr = Math.floor(idx / 2);
      const min = (idx % 2) * 30;
      const timeLabel = `${String(hr).padStart(2, '0')}:${String(min).padStart(2, '0')}`;

      let rateP = null;
      if (rawMap[idx] !== undefined) {
        rateP = rawMap[idx];
      } else if (mode === 'export') {
        const row = t3Plan[idx] || t2Plan[idx];
        if (row && Number.isFinite(Number(row.export_p))) rateP = Number(row.export_p);
      } else {
        const row = t2Plan[idx] || t3Plan[idx];
        if (row && Number.isFinite(Number(row.import_p))) rateP = Number(row.import_p);
      }

      const actRow = actionPlan[idx] || null;
      slots.push({
        idx,
        time: timeLabel,
        rateP,
        state: actRow ? actRow.state : '─',
        kw: actRow ? Number(actRow.kw || 0) : 0,
        peakCharge: Boolean(actRow && actRow.peak_charge),
      });
    }

    return { slots, isPublished, testReplay };
  }

  async _fetchTodayHistory(force = false) {
    if (!this._hass || this._wsLoading) return;
    if (!force && this._histFetching) return;

    const socEid = this._config.entities.battery_soc;
    const gridEid = this._config.entities.grid_power;
    const expEid = this._config.entities.dispatcher_sensor;
    const hpEid = this._config.entities.heat_pump_power;
    const exportHistEid = gridEid || expEid;
    const eids = [...new Set([socEid, exportHistEid, hpEid].filter(Boolean))];
    if (!eids.length) return;

    const now = new Date();
    const nowMs = now.getTime();
    if (!force && this._histLastFetchMs && nowMs - this._histLastFetchMs < 60000) return;

    this._histFetching = true;
    const reqId = ++this._histReqId;
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);

    try {
      const res = await this._hass.callWS({
        type: 'history/history_during_period',
        start_time: startOfDay.toISOString(),
        end_time: now.toISOString(),
        entity_ids: eids,
        minimal_response: true,
        no_attributes: true,
      });

      if (reqId !== this._histReqId) return;

      const startMs = startOfDay.getTime();
      if (socEid && res && Array.isArray(res[socEid])) {
        const pts = [];
        res[socEid].forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          const val = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) {
            pts.push([Math.max(startMs, rawTs), val]);
          }
        });
        this._actualSocPts = pts;
      }

      if (gridEid && res && Array.isArray(res[gridEid])) {
        const gState = this._hass.states[gridEid];
        const gUnit = String((gState && gState.attributes && gState.attributes.unit_of_measurement) || '').trim().toLowerCase();
        const toGridKw = (v) => (gUnit === 'kw' ? v : gUnit === 'w' ? v / 1000 : Math.abs(v) > 50 ? v / 1000 : v);
        const rawPts = [];
        res[gridEid].forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          const raw = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(raw) && rawTs <= nowMs) {
            const expKw = Math.max(0, -toGridKw(raw));
            rawPts.push([Math.max(startMs, rawTs), expKw < 0.05 ? 0 : expKw]);
          }
        });
        const pts = [];
        for (let i = 0; i < rawPts.length; i++) {
          const pt = rawPts[i];
          if (i === 0 || i === rawPts.length - 1) {
            pts.push(pt);
          } else {
            const prev = pts[pts.length - 1];
            if ((pt[0] - prev[0]) >= 60000 || Math.abs(pt[1] - prev[1]) >= 0.25) {
              pts.push(pt);
            }
          }
        }
        this._actualExportPts = pts;
      } else if (expEid && res && Array.isArray(res[expEid])) {
        const pts = [];
        res[expEid].forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          const val = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) {
            pts.push([Math.max(startMs, rawTs), Math.max(0, val)]);
          }
        });
        this._actualExportPts = pts;
      }

      if (hpEid && res && Array.isArray(res[hpEid])) {
        const hpState = this._hass.states[hpEid];
        const unit = String((hpState && hpState.attributes && hpState.attributes.unit_of_measurement) || '').trim().toLowerCase();
        const toKw = (v) => (unit === 'kw' ? v : unit === 'w' ? v / 1000 : Math.abs(v) > 50 ? v / 1000 : v);
        const hpPts = [];
        res[hpEid].forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          const raw = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(raw) && rawTs <= nowMs) {
            hpPts.push([Math.max(startMs, rawTs), Math.max(0, toKw(raw))]);
          }
        });
        const hpArr = new Array(24).fill(0);
        for (let i = 0; i < hpPts.length; i++) {
          let cur = Math.max(startMs, hpPts[i][0]);
          const segEndAll = Math.min(nowMs, i + 1 < hpPts.length ? hpPts[i + 1][0] : nowMs);
          const kw = hpPts[i][1];
          if (kw <= 0 || cur >= segEndAll) continue;
          while (cur < segEndAll) {
            const d = new Date(cur);
            const hr = d.getHours();
            const nextHr = new Date(d.getFullYear(), d.getMonth(), d.getDate(), hr + 1, 0, 0, 0).getTime();
            const chunkEnd = Math.min(segEndAll, nextHr);
            if (chunkEnd <= cur) break;
            hpArr[hr] += kw * ((chunkEnd - cur) / 3600000);
            cur = chunkEnd;
          }
        }
        this._hpHourlyArr = hpArr;
      }

      this._histLastFetchMs = Date.now();
      this._histFetching = false;
      if (this._activeTab === 'live' && !this._isSliding && !this._isPointerDown) {
        this._lastWatchedSig = '';
        this._handleHassRender();
      }
    } catch (e) {
      if (reqId === this._histReqId) this._histFetching = false;
    }
  }

  async _fetchHourlySolar(force = false) {
    if (!this._hass || this._wsLoading) return;
    if (!force && this._solarFetching) return;
    const pvDailyEid = this._config.entities.pv_daily;
    if (!pvDailyEid) return;

    const now = new Date();
    const nowMs = now.getTime();
    if (!force && this._solarLastFetchMs && nowMs - this._solarLastFetchMs < 300000 && this._solarFetchedHour === now.getHours()) return;

    this._solarFetching = true;
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
    const endOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59);

    try {
      const stats = await this._hass.callWS({
        type: 'recorder/statistics_during_period',
        start_time: startOfDay.toISOString(),
        end_time: endOfDay.toISOString(),
        statistic_ids: [pvDailyEid],
        period: 'hour',
        types: ['change', 'state'],
      });

      const arr = new Array(24).fill(0);
      const list = (stats && stats[pvDailyEid]) || [];
      let latestStatState = 0;
      let latestStatHour = -1;

      list.forEach((entry) => {
        const dt = new Date(entry.start);
        if (dt.getDate() === now.getDate()) {
          const hr = dt.getHours();
          const chg = Number(entry.change);
          if (Number.isFinite(chg) && chg >= 0) arr[hr] = chg;
          if (entry.state !== undefined && entry.state !== null && hr >= latestStatHour) {
            latestStatHour = hr;
            latestStatState = Number(entry.state) || 0;
          }
        }
      });

      const curHr = now.getHours();
      const liveDaily = this._num('pv_daily', 0);
      if (latestStatHour < curHr && liveDaily >= latestStatState) {
        arr[curHr] = Math.max(0, liveDaily - latestStatState);
      }

      this._solarHourlyArr = arr;
      this._solarLastFetchMs = Date.now();
      this._solarFetchedHour = curHr;
      this._solarFetching = false;
      if (this._activeTab === 'live' && !this._isSliding && !this._isPointerDown) {
        this._lastWatchedSig = '';
        this._handleHassRender();
      }
    } catch (e) {
      this._solarFetching = false;
    }
  }

  _formatPower(val, unitHint = 'W') {
    const abs = Math.abs(val);
    if (unitHint === 'kW' || abs < 50) return `${val.toFixed(2)} kW`;
    if (abs >= 1000) return `${(val / 1000).toFixed(2)} kW`;
    return `${Math.round(val)} W`;
  }

  _formatCompactKw(kw) {
    const abs = Math.abs(kw);
    if (abs < 0.025) return '0 W';
    if (abs < 1.0) return `${Math.round(abs * 1000)} W`;
    return `${abs.toFixed(2)} kW`;
  }

  _formatGridFlow(gridKw) {
    const absW = Math.abs(gridKw * 1000);
    if (absW < 25) return { text: '0 W', colorClass: 'teal' };
    const mag = absW >= 1000 ? `${Math.abs(gridKw).toFixed(2)} kW` : `${Math.round(absW)} W`;
    if (gridKw < 0) return { text: `${mag} Out`, colorClass: 'green' };
    return { text: `${mag} In`, colorClass: 'red' };
  }

  _formatSignedGBP(v) {
    return v < 0 ? `-£${Math.abs(v).toFixed(2)}` : `£${v.toFixed(2)}`;
  }

  _getStandingChargeGbp() {
    const st = this._st('standing_charge');
    if (st && st.state !== 'unknown' && st.state !== 'unavailable') {
      const raw = parseFloat(String(st.state).replace(/[£$€]/g, ''));
      if (Number.isFinite(raw) && raw >= 0) return raw >= 5.0 ? raw / 100 : raw;
    }
    const fromAttr = Number(this._attr('actual_spend_today', 'standing_charge_gbp', NaN));
    return Number.isFinite(fromAttr) && fromAttr >= 0 ? fromAttr : 0;
  }

  _getBatteryVariance() {
    const strategy = this._str('tariff_strategy', '');
    const isPureAgile = strategy.includes('Pure Agile') || strategy.includes('Agile Import');
    const socKey = isPureAgile ? 't2_soc' : 't3_soc';
    const socPts = this._attr('simulator_sensor', socKey, []) || [];

    const actualSoc = Math.min(100, Math.max(0, this._num('battery_soc', 50)));
    const capKwh = this._num('battery_capacity', 77);
    const nowMs = Date.now();

    let planSocNow = null;
    for (let i = 0; i < socPts.length; i++) {
      const pt = socPts[i];
      if (!Array.isArray(pt)) continue;
      const st = pt[0];
      const et = i + 1 < socPts.length ? socPts[i + 1][0] : st + 1800000;
      if (nowMs >= st && nowMs < et) {
        const s0 = Number(pt[1]);
        const s1 = i + 1 < socPts.length ? Number(socPts[i + 1][1]) : s0;
        const frac = Math.max(0, Math.min(1, (nowMs - st) / (et - st)));
        planSocNow = s0 + frac * (s1 - s0);
        break;
      }
    }

    if (planSocNow === null) {
      const fallbackPlan = this._attr('dispatcher_sensor', 'planned_soc', null);
      if (fallbackPlan !== null) planSocNow = Number(fallbackPlan);
    }

    if (planSocNow === null || !Number.isFinite(planSocNow)) {
      return { actualSoc, planSocNow: null, deltaPct: 0, deltaKwh: 0, status: 'neutral' };
    }

    const deltaPct = actualSoc - planSocNow;
    const deltaKwh = (deltaPct / 100) * capKwh;
    const status = deltaPct >= 0.5 ? 'ahead' : deltaPct <= -0.5 ? 'behind' : 'neutral';
    return { actualSoc, planSocNow, deltaPct, deltaKwh, status };
  }

  // ---------------------------------------------------------------------------
  // LIVE TAB: GRADUATED 360° SHIMMER & IN-PLACE FLICKER-FREE TILE UPDATER
  // ---------------------------------------------------------------------------
  _advanceShimmerAngle(slotKey, newRate) {
    const now = performance.now();
    const st = this._shimmerState[slotKey];
    if (!st) return 0;
    const elapsedSec = Math.max(0, (now - st.lastTs) / 1000);
    st.angle = (st.angle + elapsedSec * 90 * st.rate) % 360;
    st.lastTs = now;
    if (Number.isFinite(newRate) && newRate > 0) st.rate = newRate;
    return st.angle;
  }

  _syncSpinnerRate(spinnerEl, rate) {
    if (!spinnerEl || typeof spinnerEl.getAnimations !== 'function') return;
    const anims = spinnerEl.getAnimations();
    for (let i = 0; i < anims.length; i++) {
      try {
        anims[i].playbackRate = rate;
      } catch (e) {
        // Ignore unsupported browser states
      }
    }
  }

  _getPredictedSolarSlotKw() {
    const now = new Date();
    const nowMs = now.getTime();
    const detailed = this._attr('solcast_today', 'detailedForecast', null);

    if (Array.isArray(detailed) && detailed.length) {
      const todayTotal = this._num('solcast_today', 0);
      let sumEst = 0;
      let matchedVal = null;

      detailed.forEach((slot) => {
        if (!slot || !slot.period_start) return;
        const v = Number(slot.pv_estimate);
        if (Number.isFinite(v)) sumEst += v;
        const stMs = new Date(slot.period_start).getTime();
        if (Number.isFinite(stMs) && nowMs >= stMs && nowMs < stMs + 1800000 && Number.isFinite(v)) {
          matchedVal = Math.max(0, v);
        }
      });

      if (matchedVal !== null) {
        const isHalfHourKwh = todayTotal > 0.2 && sumEst > 0 && Math.abs(sumEst - todayTotal) < Math.abs(sumEst / 2 - todayTotal);
        return isHalfHourKwh ? matchedVal * 2.0 : matchedVal;
      }
    }

    const hourly = this._attr('solcast_today', 'detailedHourly', null);
    if (Array.isArray(hourly) && hourly[now.getHours()] && hourly[now.getHours()].pv_estimate !== undefined) {
      const v = Number(hourly[now.getHours()].pv_estimate);
      if (Number.isFinite(v)) return Math.max(0, v);
    }

    return null;
  }

  _getPredictedHomeDemandKw() {
    const now = new Date();
    const curHr = now.getHours();
    const todayY = now.getFullYear(), todayM = now.getMonth(), todayD = now.getDate();

    const storedProfile = this._attr('daily_usage_hourly', 'rolling_profile', null);
    let baseKw = null;
    if (Array.isArray(storedProfile) && storedProfile.length === 24) {
      const v = Number(storedProfile[curHr]);
      if (Number.isFinite(v)) baseKw = Math.max(0, v);
    } else {
      const fallback = this._rawNum(`input_number.${HOUR_NAMES[curHr]}_soc`, NaN);
      if (Number.isFinite(fallback)) baseKw = Math.max(0, fallback);
    }

    let hpKwPred = 0;
    const hpRows = this._attr('predicted_hp', 'hourly_data', []) || [];
    for (let i = 0; i < hpRows.length; i++) {
      const row = hpRows[i];
      if (!row || !row.datetime) continue;
      const dt = new Date(row.datetime);
      if (dt.getFullYear() === todayY && dt.getMonth() === todayM && dt.getDate() === todayD && dt.getHours() === curHr) {
        const val = Number(row.elec_demand_kwh);
        if (Number.isFinite(val)) hpKwPred = Math.max(0, val);
        break;
      }
    }

    if (baseKw === null) return hpKwPred > 0 ? hpKwPred : null;
    return baseKw + hpKwPred;
  }

  _buildPerformanceShimmer(slotKey, actualKw, expectedKw, higherIsBetter, label) {
    if (expectedKw === null || !Number.isFinite(expectedKw)) {
      return { active: false, vars: null, rate: 1, delaySec: 0, tip: '' };
    }

    if (higherIsBetter && actualKw < 0.03 && expectedKw < 0.03) {
      return {
        active: false,
        vars: null,
        rate: 1,
        delaySec: 0,
        tip: `${label}: 0.00 kW vs 0.00 kW 30m Solcast (night / zero forecast)`,
      };
    }

    const denom = Math.max(higherIsBetter ? 0.05 : 0.15, expectedKw);
    const diffRatio = (actualKw - expectedKw) / denom;
    const perfRatio = higherIsBetter ? diffRatio : -diffRatio;
    const clamped = Math.max(-1, Math.min(1, perfRatio / 0.5));

    // Continuous hue graduation: -1 (Red 0°) -> 0 (Amber 44°) -> +1 (Emerald Green 142°)
    const hue = Math.round(clamped < 0 ? 44 * (1 + clamped) : 44 + 98 * clamped);
    const dur = 5.0 - Math.abs(clamped) * 2.4;
    const rate = 4.0 / dur;
    const angle = this._advanceShimmerAngle(slotKey, rate);
    const delaySec = -((angle / 360) * 4.0);
    const pctNum = Math.round(diffRatio * 100);
    const pctStr = `${pctNum > 0 ? '+' : ''}${pctNum}%`;

    return {
      active: true,
      vars: {
        base: `hsla(${hue},88%,55%,0.22)`,
        glow: `hsla(${hue},95%,58%,0.82)`,
        bright: `hsla(${hue},100%,74%,1)`,
        tint: `hsla(${hue},90%,55%,0.08)`,
      },
      rate,
      delaySec,
      tip: `${label}: ${actualKw.toFixed(2)} kW vs ${expectedKw.toFixed(2)} kW predicted (${pctStr})`,
    };
  }

  _applyShimmerInPlace(tileEl, spinnerEl, shim) {
    if (!tileEl) return;
    tileEl.classList.toggle('has-shimmer', shim.active);
    if (shim.tip) tileEl.setAttribute('data-tip', shim.tip);
    else tileEl.removeAttribute('data-tip');

    if (shim.active && shim.vars) {
      tileEl.style.setProperty('--shim-base', shim.vars.base);
      tileEl.style.setProperty('--shim-glow', shim.vars.glow);
      tileEl.style.setProperty('--shim-bright', shim.vars.bright);
      tileEl.style.setProperty('--shim-tint', shim.vars.tint);
      this._syncSpinnerRate(spinnerEl, shim.rate);
    }
  }

  _updateLiveInPlace() {
    const body = this.shadowRoot && this.shadowRoot.querySelector('.card-body');
    if (!body) return;
    const q = (key) => body.querySelector(`[data-live="${key}"]`);
    if (!q('solar-tile')) return;

    const variance = this._getBatteryVariance();
    const soc = variance.actualSoc;
    const capKwh = this._num('battery_capacity', 77);
    const storedKwh = (soc / 100) * capKwh;
    const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
    const usableKwh = Math.max(0, ((soc - floorPct) / 100) * capKwh);

    const gridPos = Math.round(this._num('grid_switch_position', 3));
    const isOffGrid = gridPos === 2;
    const pvKw = Math.max(0, this._readKw('pv_power'));
    const pvDaily = this._num('pv_daily', 0);
    const battKw = this._readKw('battery_power');
    const homeKw = this._readKw('home_power');
    const hpKw = Math.max(0, this._readKw('heat_pump_power'));
    const evKw = Math.max(0, this._readKw('ev_power'));
    const eddiKw = Math.max(0, this._readKw('eddi_power'));
    const gridKw = this._readKw('grid_power');
    const gridFlow = this._formatGridFlow(gridKw);
    const exportDaily = this._st('grid_export_daily') ? this._num('grid_export_daily', 0) : Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0;
    const netCost = this._num('net_cost_today', 0);

    const rawRate = this._st('active_export_rate') ? this._num('active_export_rate', 0) : Number(this._attr('dispatcher_sensor', 'current_agile_export_rate_p', 0)) || 0;
    const exportRateP = Math.abs(rawRate) > 0 && Math.abs(rawRate) < 1 ? rawRate * 100 : rawRate;

    const activeStrat = this._str('tariff_strategy', '');
    let predEndNet = Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0));
    if (activeStrat.includes('Pure Agile') || activeStrat.includes('Agile Import')) predEndNet = Number(this._attr('simulator_sensor', 'agile_import_output_net_pounds', 0));
    else if (!activeStrat.includes('Agile')) predEndNet = Number(this._attr('simulator_sensor', 'igo_outgoing_octopus_net_pounds', 0));
    predEndNet += this._getStandingChargeGbp();

    // Hero Battery
    const battFlowLabel = battKw > 0.03
      ? `<span class="cyan"> · Charging ${this._formatCompactKw(battKw)}</span>`
      : (battKw < -0.03 ? `<span class="green"> · Discharging ${this._formatCompactKw(battKw)}</span>` : '');
    const eyebrowEl = q('batt-eyebrow');
    if (eyebrowEl) eyebrowEl.innerHTML = `HOME BATTERY${battFlowLabel}`;

    const socEl = q('batt-soc');
    if (socEl) socEl.innerHTML = `${soc.toFixed(1)}% <span class="hero-kwh">/ ${storedKwh.toFixed(1)} kWh</span>`;

    const fillEl = q('batt-bar-fill');
    if (fillEl) fillEl.style.width = `${Math.min(100, Math.max(0, soc))}%`;

    const floorMarkerEl = q('batt-floor-marker');
    if (floorMarkerEl) floorMarkerEl.style.left = `${Math.min(98, Math.max(2, floorPct))}%`;

    const floorFooterEl = q('batt-floor-footer');
    if (floorFooterEl) floorFooterEl.innerHTML = `<i class="tick-swatch" style="background:#FFB300"></i>Floor: <strong>${floorPct.toFixed(1)}%</strong> (${usableKwh.toFixed(1)} kWh usable)`;

    const varWrapEl = q('batt-var-wrap');
    const planMarkerEl = q('batt-plan-marker');
    const planFooterEl = q('batt-plan-footer');
    if (variance.planSocNow !== null) {
      const sign = variance.deltaPct > 0 ? '+' : '';
      const cls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
      const lbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';
      if (varWrapEl) {
        varWrapEl.style.display = '';
        varWrapEl.className = `var-pill ${cls}`;
        varWrapEl.setAttribute('data-tip', `Live battery SoC vs. simulated plan (${variance.planSocNow.toFixed(1)}%).`);
        varWrapEl.textContent = `${lbl} ${sign}${variance.deltaPct.toFixed(1)}%`;
      }
      if (planMarkerEl) {
        planMarkerEl.style.display = '';
        planMarkerEl.style.left = `${Math.min(98, Math.max(2, variance.planSocNow))}%`;
      }
      if (planFooterEl) {
        planFooterEl.style.display = '';
        planFooterEl.innerHTML = `<i class="tick-swatch" style="background:#E040FB"></i>Plan: <strong>${variance.planSocNow.toFixed(1)}%</strong>`;
      }
    } else {
      if (varWrapEl) varWrapEl.style.display = 'none';
      if (planMarkerEl) planMarkerEl.style.display = 'none';
      if (planFooterEl) planFooterEl.style.display = 'none';
    }

    // Solar Tile + Shimmer
    const solarShimmer = this._buildPerformanceShimmer('solar', pvKw, this._getPredictedSolarSlotKw(), true, 'Solar');
    this._applyShimmerInPlace(q('solar-tile'), q('solar-spinner'), solarShimmer);
    const solarValEl = q('solar-val');
    if (solarValEl) solarValEl.textContent = this._formatPower(pvKw, 'kW');
    const solarSubEl = q('solar-sub');
    if (solarSubEl) solarSubEl.textContent = `${pvDaily.toFixed(1)} kWh generated today`;

    // Home Demand Tile + Shimmer
    const demandSubParts = [];
    if (this._st('heat_pump_power') && this._st('heat_pump_power').state !== 'unavailable') demandSubParts.push(`Heatpump <strong>${hpKw.toFixed(1)} kW</strong>`);
    if (this._st('ev_power') && this._st('ev_power').state !== 'unavailable') demandSubParts.push(`EV <strong>${evKw.toFixed(1)} kW</strong>`);
    if (eddiKw > 0.05) demandSubParts.push(`Eddi <strong>${eddiKw.toFixed(1)} kW</strong>`);
    const demandShimmer = this._buildPerformanceShimmer('demand', homeKw, this._getPredictedHomeDemandKw(), false, 'Home Demand');
    this._applyShimmerInPlace(q('demand-tile'), q('demand-spinner'), demandShimmer);
    const demandValEl = q('demand-val');
    if (demandValEl) demandValEl.textContent = `${homeKw.toFixed(2)} kW`;
    const demandSubEl = q('demand-sub');
    if (demandSubEl) demandSubEl.innerHTML = demandSubParts.length ? demandSubParts.join(' · ') : 'Base household load';

    // Grid Tile
    const gridValEl = q('grid-val');
    if (gridValEl) {
      gridValEl.className = `stat-val ${isOffGrid ? 'purple' : gridFlow.colorClass}`;
      gridValEl.textContent = isOffGrid ? '0 W' : gridFlow.text;
    }
    const gridSubEl = q('grid-sub');
    if (gridSubEl) gridSubEl.textContent = `${exportDaily.toFixed(1)} kWh exported today`;

    // Net Ledger Tile
    const ledgerTileEl = q('ledger-tile');
    if (ledgerTileEl) {
      const ledgerTipParts = [];
      if (this._st('actual_spend_today')) ledgerTipParts.push(`Spend: £${this._num('actual_spend_today', 0).toFixed(2)}`);
      if (this._st('actual_rebate_today')) ledgerTipParts.push(`Rebate: £${this._num('actual_rebate_today', 0).toFixed(2)}`);
      if (this._st('active_import_rate')) {
        const impRaw = this._num('active_import_rate', 0);
        ledgerTipParts.push(`Import: ${(Math.abs(impRaw) > 0 && Math.abs(impRaw) < 1 ? impRaw * 100 : impRaw).toFixed(1)}p/kWh`);
      }
      if (ledgerTipParts.length) ledgerTileEl.setAttribute('data-tip', ledgerTipParts.join(' · '));
      else ledgerTileEl.removeAttribute('data-tip');
    }
    const ledgerValEl = q('ledger-val');
    if (ledgerValEl) {
      ledgerValEl.className = `stat-val ${netCost <= 0 ? 'green' : 'teal'}`;
      ledgerValEl.textContent = this._formatSignedGBP(netCost);
    }
    const ledgerSubEl = q('ledger-sub');
    if (ledgerSubEl) {
      ledgerSubEl.innerHTML = `Est. End: <strong class="${predEndNet <= 0 ? 'green' : 'amber'}">${this._formatSignedGBP(predEndNet)}</strong> · ${exportRateP.toFixed(1)}p/kWh`;
    }
  }

  _renderFreeEnergyStrip() {
    const calState = this._st('free_energy_calendar');
    if (!calState) return '';

    const now = new Date();
    const nowMs = now.getTime();
    const todayY = now.getFullYear(), todayM = now.getMonth(), todayD = now.getDate();
    const dow = now.toLocaleDateString('en-GB', { weekday: 'short' });
    const mon = now.toLocaleDateString('en-GB', { month: 'short' }).toUpperCase();
    const fmtHM = (d) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;

    const parsed = [];
    (this._calEvents || []).forEach((ev) => {
      if (!ev || !ev.start || !ev.end) return;
      const st = new Date(ev.start);
      const et = new Date(ev.end);
      if (!Number.isNaN(st.getTime()) && !Number.isNaN(et.getTime()) && et.getTime() > nowMs) {
        parsed.push({ st, et, title: String(ev.summary || 'Free Energy Session') });
      }
    });

    if (!parsed.length && calState.attributes && calState.attributes.start_time && calState.attributes.end_time) {
      const st = new Date(String(calState.attributes.start_time).replace(' ', 'T'));
      const et = new Date(String(calState.attributes.end_time).replace(' ', 'T'));
      if (!Number.isNaN(st.getTime()) && !Number.isNaN(et.getTime()) && et.getTime() > nowMs) {
        parsed.push({ st, et, title: String(calState.attributes.message || 'Free Energy Session') });
      }
    }

    parsed.sort((a, b) => a.st.getTime() - b.st.getTime());
    const isToday = (d) => d.getFullYear() === todayY && d.getMonth() === todayM && d.getDate() === todayD;

    const liveEv = parsed.find((e) => e.st.getTime() <= nowMs && nowMs < e.et.getTime()) || null;
    const todayEvs = parsed.filter((e) => isToday(e.st));
    const nextFuture = parsed.find((e) => !isToday(e.st)) || null;
    const isCalOn = calState.state === 'on';

    let stripCls = '';
    let titleHtml = 'No Free Energy events today';
    let subText = nextFuture
      ? `Next booked: ${nextFuture.st.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })} ${fmtHM(nextFuture.st)}–${fmtHM(nextFuture.et)} · Click to open Calendar`
      : 'Click to open Calendar and book Free Electricity sessions';

    if (liveEv || isCalOn) {
      stripCls = 'cal-strip-live';
      const win = liveEv ? `${fmtHM(liveEv.st)}–${fmtHM(liveEv.et)}` : 'Active now';
      titleHtml = `<span class="cal-live-dot"></span><span class="cyan">LIVE · ${liveEv ? liveEv.title : 'Free Energy Session'}</span>`;
      subText = `${win} · Force charging active · Click to view Calendar`;
    } else if (todayEvs.length > 0) {
      stripCls = 'cal-strip-today';
      const first = todayEvs[0];
      const extra = todayEvs.length > 1 ? ` (+${todayEvs.length - 1} more)` : '';
      titleHtml = `<span class="blue">Today · ${first.title}</span><span class="var-pill var-cyan">${fmtHM(first.st)}–${fmtHM(first.et)}${extra}</span>`;
      subText = 'GridIQ will pre-connect and charge automatically · Click to open Calendar';
    }

    return `
      <div class="cal-strip ${stripCls}" data-open-path="/calendar" data-tip="Opens Home Assistant Calendar to view or schedule Free Electricity sessions.">
        <div class="cal-date-box">
          <span class="cal-dow">${dow}</span>
          <span class="cal-day">${todayD}</span>
          <span class="cal-mon">${mon}</span>
        </div>
        <div class="cal-div"></div>
        <div class="cal-body">
          <div class="cal-title-row"><span class="cal-title">${titleHtml}</span></div>
          <div class="cal-sub">${subText}</div>
        </div>
        <div class="cal-right">
          <span class="cal-icon"><svg viewBox="0 0 24 24"><path d="M19 4h-1V2h-2v2H8V2H6v2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 16H5V10h14v10zm0-12H5V6h14v2z"/></svg></span>
          <span style="font-size:18px;line-height:1;">›</span>
        </div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // SOLAR TAB: 7-DAY SOLCAST OUTLOOK
  // ---------------------------------------------------------------------------
  _getSolcastWeekOutlook() {
    if (!this._hass) return null;
    const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
    const prefix = baseEid.endsWith('_today')
      ? baseEid.slice(0, -6)
      : 'sensor.solcast_pv_forecast_forecast';

    const readState = (eid) => {
      if (!eid) return null;
      const st = this._hass.states[eid];
      if (!st || st.state === 'unknown' || st.state === 'unavailable') return null;
      const val = parseFloat(st.state);
      if (!Number.isFinite(val)) return null;
      return { val: Math.max(0, val), attrs: st.attributes || {} };
    };

    const remObj =
      readState(`${prefix}_remaining_today`) ||
      readState(baseEid.replace('_forecast_today', '_forecast_remaining_today'));

    const dayConfigs = [
      { offset: 0, eid: baseEid },
      { offset: 1, eid: this._config.entities.solcast_tomorrow || `${prefix}_tomorrow` },
      { offset: 2, eid: `${prefix}_day_3` },
      { offset: 3, eid: `${prefix}_day_4` },
      { offset: 4, eid: `${prefix}_day_5` },
      { offset: 5, eid: `${prefix}_day_6` },
      { offset: 6, eid: `${prefix}_day_7` },
    ];

    const now = new Date();
    const days = [];
    dayConfigs.forEach((cfg) => {
      const info = readState(cfg.eid);
      if (!info) return;
      const dt = new Date(now.getFullYear(), now.getMonth(), now.getDate() + cfg.offset);
      const label = cfg.offset === 0 ? 'Today' : dt.toLocaleDateString('en-GB', { weekday: 'short' });
      const dateShort = dt.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
      const p10 = Number(info.attrs.estimate10);
      const p90 = Number(info.attrs.estimate90);
      days.push({
        offset: cfg.offset,
        label,
        dateShort,
        kwh: info.val,
        p10: Number.isFinite(p10) ? p10 : null,
        p90: Number.isFinite(p90) ? p90 : null,
      });
    });

    if (days.length < 2) return null;
    const totalWeekKwh = days.reduce((acc, d) => acc + d.kwh, 0);
    return {
      days,
      totalWeekKwh,
      remainingTodayKwh: remObj ? remObj.val : null,
    };
  }

  _buildSolcastOutlookSvg() {
    const outlook = this._getSolcastWeekOutlook();
    if (!outlook) return '';

    const { days, totalWeekKwh, remainingTodayKwh } = outlook;
    const pvDaily = Math.max(0, this._num('pv_daily', 0));
    const maxDayKwh = Math.max(2.0, ...days.map((d) => d.kwh), days[0] && days[0].offset === 0 ? pvDaily : 0);
    const scaleMax = Math.ceil(maxDayKwh * 1.15);

    let peakIdx = 0;
    days.forEach((d, i) => {
      if (d.kwh > days[peakIdx].kwh) peakIdx = i;
    });

    const W = 560, H = 152, padL = 34, padR = 14, padT = 22, padB = 28;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const slotW = plotW / days.length;
    const barW = Math.min(44, slotW * 0.56);
    const yFor = (v) => padT + (1 - Math.max(0, Math.min(scaleMax, v)) / scaleMax) * plotH;

    const gridSvg = [0, scaleMax * 0.5, scaleMax].map((lvl) => {
      const y = yFor(lvl).toFixed(1);
      return `
        <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="${lvl === 0 ? '' : '3 3'}" />
        <text x="${padL - 6}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="end">${lvl.toFixed(0)}</text>
      `;
    }).join('');

    const barsSvg = days.map((d, i) => {
      const cx = padL + (i + 0.5) * slotW;
      const bx = cx - barW / 2;
      const baseY = padT + plotH;
      const isToday = d.offset === 0;
      const isPeak = i === peakIdx && d.kwh > 0.5;
      const topVal = isToday ? Math.max(d.kwh, pvDaily) : d.kwh;
      const topY = yFor(topVal);
      const totalH = Math.max(3, baseY - topY);

      const rangeTip = d.p10 !== null && d.p90 !== null
        ? ` (P10–P90: ${d.p10.toFixed(1)}–${d.p90.toFixed(1)} kWh)`
        : '';
      const tipText = isToday
        ? `Today (${d.dateShort}) — Forecast: ${d.kwh.toFixed(1)} kWh · Generated: ${pvDaily.toFixed(1)} kWh${remainingTodayKwh !== null ? ` · Remaining: ${remainingTodayKwh.toFixed(1)} kWh` : ''}${rangeTip}`
        : `${d.label} ${d.dateShort} — Forecast: ${d.kwh.toFixed(1)} kWh${rangeTip}`;

      let barBody = '';
      if (isToday) {
        const genVal = Math.min(topVal, pvDaily);
        const genY = yFor(genVal);
        const genH = Math.max(0, baseY - genY);
        barBody = `
          <rect x="${bx.toFixed(1)}" y="${topY.toFixed(1)}" width="${barW.toFixed(1)}" height="${totalH.toFixed(1)}" rx="5" fill="rgba(255, 193, 7, 0.24)" stroke="rgba(255, 193, 7, 0.65)" stroke-width="1"><title>${tipText}</title></rect>
          ${genH > 1.5 ? `<rect x="${bx.toFixed(1)}" y="${genY.toFixed(1)}" width="${barW.toFixed(1)}" height="${genH.toFixed(1)}" rx="5" fill="url(#gridiqSolTodayGrad)"><title>${tipText}</title></rect>` : ''}
        `;
      } else {
        const fill = isPeak ? 'url(#gridiqSolPeakGrad)' : 'url(#gridiqSolWeekGrad)';
        const strokeAttr = isPeak ? ' stroke="#FFE082" stroke-width="1.1"' : '';
        barBody = `<rect x="${bx.toFixed(1)}" y="${topY.toFixed(1)}" width="${barW.toFixed(1)}" height="${totalH.toFixed(1)}" rx="5" fill="${fill}"${strokeAttr}><title>${tipText}</title></rect>`;
      }

      return `
        <g>
          ${barBody}
          <text x="${cx.toFixed(1)}" y="${(topY - 5).toFixed(1)}" fill="${isPeak ? '#FFE082' : isToday ? '#FFC107' : 'rgba(255,255,255,0.85)'}" font-size="10.5" font-weight="700" text-anchor="middle">${d.kwh.toFixed(1)}</text>
          <text x="${cx.toFixed(1)}" y="${H - 13}" fill="${isToday ? '#FFC107' : 'rgba(255,255,255,0.82)'}" font-size="10" font-weight="${isToday || isPeak ? '700' : '600'}" text-anchor="middle">${d.label}</text>
          <text x="${cx.toFixed(1)}" y="${H - 3}" fill="rgba(255,255,255,0.42)" font-size="8.5" text-anchor="middle">${d.dateShort}</text>
        </g>
      `;
    }).join('');

    return `
      <div class="chart-card" style="margin-bottom:14px;">
        <div class="chart-header">
          <div class="chart-title-wrap">
            <span class="chart-title">7-Day Solcast Generation Outlook (kWh)</span>
            <span class="var-pill var-amber">7-Day: ${totalWeekKwh.toFixed(1)} kWh</span>
            ${remainingTodayKwh !== null ? `<span class="var-pill var-cyan">Remaining Today: ${remainingTodayKwh.toFixed(1)} kWh</span>` : ''}
          </div>
          <div class="chart-legend">
            <span class="leg"><i style="background:#FFC107"></i>Generated Today</span>
            <span class="leg"><i style="background:rgba(255,193,7,0.3);border:1px solid rgba(255,193,7,0.7)"></i>Remaining Today</span>
            <span class="leg"><i style="background:#FFD54F"></i>Peak Day</span>
          </div>
        </div>
        <svg viewBox="0 0 ${W} ${H}" class="pace-svg">
          <defs>
            <linearGradient id="gridiqSolTodayGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#FFD54F" />
              <stop offset="100%" stop-color="#FF8F00" />
            </linearGradient>
            <linearGradient id="gridiqSolPeakGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#FFE082" />
              <stop offset="100%" stop-color="#FFB300" />
            </linearGradient>
            <linearGradient id="gridiqSolWeekGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#FFB300" stop-opacity="0.88" />
              <stop offset="100%" stop-color="#E65100" stop-opacity="0.45" />
            </linearGradient>
          </defs>
          ${gridSvg}
          ${barsSvg}
        </svg>
      </div>
    `;
  }

  _buildTrajectorySvg(variance) {
    const strategy = this._str('tariff_strategy', '');
    const isPureAgile = strategy.includes('Pure Agile') || strategy.includes('Agile Import');
    const socPts = this._attr('simulator_sensor', isPureAgile ? 't2_soc' : 't3_soc', []) || [];
    const powPts = this._attr('simulator_sensor', isPureAgile ? 't2_power' : 't3_power', []) || [];
    const floorPct = Math.min(100, Math.max(0, Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20))));
    const actualSoc = variance.actualSoc;
    const hasGridPower = Boolean(this._config.entities.grid_power && this._st('grid_power'));
    const liveExportKw = hasGridPower
      ? Math.max(0, -this._readKw('grid_power'))
      : Math.max(0, this._num('dispatcher_sensor', 0));

    const now = new Date();
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0).getTime();
    const endOfDay = startOfDay + 24 * 3600 * 1000;
    const nowMs = now.getTime();

    const todaySoc = socPts.filter((p) => Array.isArray(p) && p[0] >= startOfDay && p[0] <= endOfDay);
    const todayPow = powPts.filter((p) => Array.isArray(p) && p[0] >= startOfDay && p[0] <= endOfDay);

    const W = 500, H = 200, padL = 36, padR = 38, padT = 14, padB = 24;
    const plotW = W - padL - padR, plotH = H - padT - padB, maxKwScale = 12;

    const xForTs = (ts) => padL + Math.max(0, Math.min(1, (ts - startOfDay) / (endOfDay - startOfDay))) * plotW;
    const yForSoc = (pct) => padT + (1 - Math.max(0, Math.min(100, pct)) / 100) * plotH;
    const yForKw = (kw) => padT + (1 - Math.max(0, Math.min(maxKwScale, kw)) / maxKwScale) * plotH;

    const gridSvg = [0, 25, 50, 75, 100].map((lvl) => {
      const y = yForSoc(lvl).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 6}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="10" text-anchor="end">${lvl}%</text>`;
    }).join('');

    const kwAxisSvg = [0, 3, 6, 9, 12].map((kw) => {
      const y = yForKw(kw).toFixed(1);
      return `<text x="${W - padR + 6}" y="${Number(y) + 3.5}" fill="rgba(41, 182, 246, 0.78)" font-size="10" text-anchor="start">${kw}kW</text>`;
    }).join('');

    const hourTicks = [0, 4, 8, 12, 16, 20, 24].map((hr) => {
      const x = xForTs(startOfDay + hr * 3600 * 1000).toFixed(1);
      const label = hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`;
      return `<text x="${x}" y="${H - 6}" fill="rgba(255,255,255,0.48)" font-size="10" text-anchor="middle">${label}</text>`;
    }).join('');

    let planExpLineSvg = '';
    if (todayPow.length > 0) {
      const stepCoords = [];
      for (let i = 0; i < todayPow.length; i++) {
        const st = todayPow[i][0];
        const et = i + 1 < todayPow.length ? todayPow[i + 1][0] : Math.min(endOfDay, st + 1800000);
        const expKw = todayPow[i][1] > 0 ? Math.min(maxKwScale, todayPow[i][1]) : 0;
        const y = yForKw(expKw).toFixed(1);
        stepCoords.push(`${xForTs(st).toFixed(1)},${y}`, `${xForTs(et).toFixed(1)},${y}`);
      }
      planExpLineSvg = `<polyline points="${stepCoords.join(' ')}" fill="none" stroke="#29B6F6" stroke-width="1.8" stroke-dasharray="4 3" opacity="0.88" />`;
    }

    let actualExpLineSvg = '';
    const expSeries = [...this._actualExportPts, [nowMs, liveExportKw]];
    if (expSeries.length > 0) {
      const stepCoords = [];
      for (let i = 0; i < expSeries.length; i++) {
        const t0 = expSeries[i][0];
        const t1 = i + 1 < expSeries.length ? expSeries[i + 1][0] : nowMs;
        const y = yForKw(Math.min(maxKwScale, Math.max(0, expSeries[i][1]))).toFixed(1);
        stepCoords.push(`${xForTs(t0).toFixed(1)},${y}`, `${xForTs(t1).toFixed(1)},${y}`);
      }
      actualExpLineSvg = `<polyline points="${stepCoords.join(' ')}" fill="none" stroke="#FF7043" stroke-width="2.2" stroke-linejoin="round" />`;
    }

    let planSocLineSvg = '', planSocAreaSvg = '';
    if (todaySoc.length > 1) {
      const coords = todaySoc.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
      const baseY = (padT + plotH).toFixed(1);
      planSocAreaSvg = `<polygon points="${xForTs(todaySoc[0][0]).toFixed(1)},${baseY} ${coords.join(' ')} ${xForTs(todaySoc[todaySoc.length - 1][0]).toFixed(1)},${baseY}" fill="url(#gridiqSocGrad)" />`;
      planSocLineSvg = `<polyline points="${coords.join(' ')}" fill="none" stroke="#B388FF" stroke-width="2" stroke-dasharray="4 2" stroke-linejoin="round" />`;
    }

    let actualSocLineSvg = '';
    const socSeries = [...this._actualSocPts, [nowMs, actualSoc]];
    if (socSeries.length > 1) {
      const coords = socSeries.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
      actualSocLineSvg = `<polyline points="${coords.join(' ')}" fill="none" stroke="#00E676" stroke-width="2.5" stroke-linejoin="round" />`;
    }

    const floorY = yForSoc(floorPct);
    const floorSvg = `<line x1="${padL}" y1="${floorY.toFixed(1)}" x2="${W - padR}" y2="${floorY.toFixed(1)}" stroke="rgba(255, 179, 0, 0.55)" stroke-width="1.2" stroke-dasharray="4 4" /><text x="${padL + 5}" y="${(floorY - 4).toFixed(1)}" fill="#FFB300" font-size="9.5" font-weight="600" text-anchor="start">Dyn Floor (${floorPct.toFixed(0)}%)</text>`;

    const nowX = xForTs(nowMs), nowY = yForSoc(actualSoc), nowExpY = yForKw(liveExportKw);
    const dotColor = variance.status === 'behind' ? '#FF5252' : '#00E676';

    let deltaLineSvg = '';
    if (variance.planSocNow !== null && Math.abs(variance.deltaPct) >= 0.3) {
      const planY = yForSoc(variance.planSocNow);
      deltaLineSvg = `<line x1="${nowX.toFixed(1)}" y1="${planY.toFixed(1)}" x2="${nowX.toFixed(1)}" y2="${nowY.toFixed(1)}" stroke="${dotColor}" stroke-width="3.2" stroke-linecap="round" /><circle cx="${nowX.toFixed(1)}" cy="${planY.toFixed(1)}" r="2.8" fill="#B388FF" />`;
    }

    const nowSvg = `
      <line x1="${nowX.toFixed(1)}" y1="${padT}" x2="${nowX.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255, 214, 0, 0.5)" stroke-width="1.2" stroke-dasharray="2 2" />
      ${deltaLineSvg}
      ${liveExportKw > 0.05 ? `<circle cx="${nowX.toFixed(1)}" cy="${nowExpY.toFixed(1)}" r="3.6" fill="#FF7043" stroke="#111318" stroke-width="1.5" />` : ''}
      <circle cx="${nowX.toFixed(1)}" cy="${nowY.toFixed(1)}" r="4.6" fill="${dotColor}" stroke="#111318" stroke-width="1.8" />
    `;

    let badgeHtml = '';
    if (variance.planSocNow !== null) {
      const sign = variance.deltaPct > 0 ? '+' : '';
      const cls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
      const lbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';
      badgeHtml = `<span class="var-pill ${cls}">${lbl}: ${sign}${variance.deltaPct.toFixed(1)}% (${sign}${variance.deltaKwh.toFixed(1)} kWh)</span>`;
    }

    return `
      <div class="chart-card">
        <div class="chart-header">
          <div class="chart-title-wrap"><span class="chart-title">24-Hour Battery & Export Trajectory</span>${badgeHtml}</div>
          <div class="chart-legend">
            <span class="leg"><i style="background:#00E676"></i>Actual SoC</span>
            <span class="leg"><i style="background:#B388FF"></i>Plan SoC</span>
            <span class="leg"><i style="background:#FF7043"></i>Actual Exp</span>
            <span class="leg"><i style="background:#29B6F6"></i>Plan Exp</span>
          </div>
        </div>
        <svg viewBox="0 0 ${W} ${H}" class="traj-svg">
          <defs><linearGradient id="gridiqSocGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#B388FF" stop-opacity="0.18" /><stop offset="100%" stop-color="#B388FF" stop-opacity="0.0" /></linearGradient></defs>
          ${gridSvg}${kwAxisSvg}${planSocAreaSvg}${floorSvg}${planExpLineSvg}${actualExpLineSvg}${planSocLineSvg}${actualSocLineSvg}${nowSvg}${hourTicks}
        </svg>
      </div>
    `;
  }

  _buildEnergyPaceSvg() {
    const now = new Date();
    const curHr = now.getHours(), hrFrac = now.getMinutes() / 60;
    const todayY = now.getFullYear(), todayM = now.getMonth(), todayD = now.getDate();

    let rawUsage = this._attr('daily_usage_hourly', 'hourly_values', []);
    if (typeof rawUsage === 'string') rawUsage = rawUsage.split(',').map((v) => parseFloat(v));
    const actUsageArr = Array.isArray(rawUsage) ? rawUsage.map((v) => (Number.isFinite(Number(v)) ? Number(v) : 0)) : [];

    const actSolarArr = this._solarHourlyArr || new Array(24).fill(0);
    const actHpArr = this._hpHourlyArr || new Array(24).fill(0);

    const storedProfile = this._attr('daily_usage_hourly', 'rolling_profile', null);
    const predUsageArr = Array.isArray(storedProfile) && storedProfile.length === 24
      ? storedProfile.map((v) => (Number.isFinite(Number(v)) ? Number(v) : 0))
      : HOUR_NAMES.map((h) => this._rawNum(`input_number.${h}_soc`, 0));

    const solcastHourly = this._attr('solcast_today', 'detailedHourly', []) || [];
    const predSolarArr = Array.from({ length: 24 }, (_, h) =>
      solcastHourly[h] && solcastHourly[h].pv_estimate !== undefined ? Number(solcastHourly[h].pv_estimate) : 0
    );

    const hpHourlyData = this._attr('predicted_hp', 'hourly_data', []) || [];
    const predHpArr = new Array(24).fill(null);
    hpHourlyData.forEach((row) => {
      if (!row || !row.datetime) return;
      const dt = new Date(row.datetime);
      if (dt.getFullYear() === todayY && dt.getMonth() === todayM && dt.getDate() === todayD) {
        const val = Number(row.elec_demand_kwh);
        if (Number.isFinite(val)) predHpArr[dt.getHours()] = Math.max(0, val);
      }
    });

    const hasHpFeature = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.heat_pump) : true;
    const hasHpData = hasHpFeature && (Boolean(this._st('heat_pump_power')) || predHpArr.some((v) => v !== null) || actHpArr.some((v) => v > 0.005));

    let actUsageToNow = 0, predUsageToNow = 0, predSolarToNow = 0, actHpToNow = 0;
    for (let h = 0; h <= curHr; h++) {
      const f = h === curHr ? hrFrac : 1;
      actUsageToNow += actUsageArr[h] || 0;
      predUsageToNow += (predUsageArr[h] || 0) * f;
      predSolarToNow += (predSolarArr[h] || 0) * f;
      actHpToNow += actHpArr[h] || 0;
    }

    const actSolarToNow = this._num('pv_daily', 0);
    const usageDelta = actUsageToNow - predUsageToNow;
    const solarDelta = actSolarToNow - predSolarToNow;
    const predHpAttrTotal = this._num('predicted_hp', 0);
    const predHpSumToday = predHpArr.reduce((acc, v) => acc + (v !== null ? v : 0), 0);
    const predHpTotal = predHpAttrTotal > 0 ? predHpAttrTotal : predHpSumToday;

    const startHr = 5, endHr = 23, numHrs = endHr - startHr + 1;
    let maxVal = 1.5;
    for (let h = startHr; h <= endHr; h++) {
      maxVal = Math.max(maxVal, actUsageArr[h] || 0, actSolarArr[h] || 0, predUsageArr[h] || 0, predSolarArr[h] || 0, hasHpData ? (actHpArr[h] || 0) : 0, hasHpData && predHpArr[h] !== null ? predHpArr[h] : 0);
    }
    maxVal = Math.ceil(maxVal * 10) / 10;

    const W = 500, H = 160, padL = 34, padR = 14, padT = 12, padB = 22;
    const plotW = W - padL - padR, plotH = H - padT - padB, slotW = plotW / numHrs;
    const yForVal = (v) => padT + (1 - Math.max(0, Math.min(maxVal, v)) / maxVal) * plotH;

    const gridSvg = [0, maxVal * 0.5, maxVal].map((lvl) => {
      const y = yForVal(lvl).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="end">${lvl.toFixed(1)}</text>`;
    }).join('');

    const barsSvg = [], predUsageCoords = [], predSolarCoords = [], predHpSegments = [], xLabels = [];
    let curHpSeg = [];

    for (let i = 0; i < numHrs; i++) {
      const h = startHr + i;
      const cx = padL + (i + 0.5) * slotW;
      const singleBarW = hasHpData ? Math.max(3.5, slotW * 0.25) : Math.max(4, slotW * 0.34);
      const barGap = 1.2;
      const loadX = hasHpData ? cx - singleBarW * 1.5 - barGap : cx - singleBarW - 1;
      const solarX = hasHpData ? cx - singleBarW * 0.5 : cx + 1;
      const hpX = cx + singleBarW * 0.5 + barGap;

      const actU = actUsageArr[h] || 0, actS = actSolarArr[h] || 0, actH = actHpArr[h] || 0;
      const predU = predUsageArr[h] || 0, predS = predSolarArr[h] || 0;
      const prog = h < curHr ? 1.0 : Math.max(0.15, hrFrac);

      if (h <= curHr && actU > 0.01) {
        const y = yForVal(actU), bh = padT + plotH - y;
        barsSvg.push(`<rect x="${loadX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.8" fill="${actU > predU * prog * 1.05 ? 'rgba(255, 82, 82, 0.68)' : 'rgba(0, 230, 118, 0.50)'}" />`);
      }
      if (h <= curHr && actS > 0.005) {
        const y = yForVal(actS), bh = padT + plotH - y;
        const under = actS < predS * prog * 0.90;
        barsSvg.push(`<rect x="${solarX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.8" fill="${under ? 'rgba(121, 134, 203, 0.78)' : 'rgba(255, 213, 79, 0.85)'}" />`);
        if (bh >= 3) barsSvg.push(`<line x1="${solarX.toFixed(1)}" y1="${y.toFixed(1)}" x2="${(solarX + singleBarW).toFixed(1)}" y2="${y.toFixed(1)}" stroke="${under ? '#9FA8DA' : '#00E676'}" stroke-width="2" />`);
      }
      if (hasHpData && h <= curHr && actH > 0.005) {
        const y = yForVal(actH), bh = padT + plotH - y;
        barsSvg.push(`<rect x="${hpX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.8" fill="rgba(255, 112, 67, 0.85)" />`);
      }

      predUsageCoords.push(`${cx.toFixed(1)},${yForVal(predU).toFixed(1)}`);
      predSolarCoords.push(`${cx.toFixed(1)},${yForVal(predS).toFixed(1)}`);

      if (hasHpData) {
        if (predHpArr[h] !== null) curHpSeg.push(`${cx.toFixed(1)},${yForVal(predHpArr[h]).toFixed(1)}`);
        else if (curHpSeg.length) { predHpSegments.push(curHpSeg); curHpSeg = []; }
      }
      if (h % 3 === 2 || h === 23) {
        xLabels.push(`<text x="${cx.toFixed(1)}" y="${H - 5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="middle">${String(h).padStart(2, '0')}:00</text>`);
      }
    }
    if (curHpSeg.length) predHpSegments.push(curHpSeg);

    const predHpLinesSvg = predHpSegments.map((seg) => {
      if (seg.length === 1) {
        const [px, py] = seg[0].split(',');
        return `<circle cx="${px}" cy="${py}" r="2.2" fill="#FF7043" />`;
      }
      return `<polyline points="${seg.join(' ')}" fill="none" stroke="#FF7043" stroke-width="2" stroke-linejoin="round" />`;
    }).join('');

    return `
      <div class="chart-card">
        <div class="chart-header">
          <span class="chart-title">Daily Energy Pace (Actual vs Predicted to Now)</span>
          <div class="pace-pills">
            <span class="var-pill ${usageDelta <= 0.15 ? 'var-ahead' : 'var-behind'}">Load: ${actUsageToNow.toFixed(1)}/${predUsageToNow.toFixed(1)} kWh (${usageDelta > 0 ? '+' : ''}${usageDelta.toFixed(1)})</span>
            <span class="var-pill ${solarDelta >= -0.15 ? 'var-ahead' : 'var-behind'}">PV: ${actSolarToNow.toFixed(1)}/${predSolarToNow.toFixed(1)} kWh (${solarDelta > 0 ? '+' : ''}${solarDelta.toFixed(1)})</span>
            ${hasHpData ? `<span class="var-pill var-hp" data-tip="Actual heat pump electricity used so far today vs. predicted full-day heat pump demand.">HP: ${actHpToNow.toFixed(1)}/${predHpTotal.toFixed(1)} kWh</span>` : ''}
          </div>
        </div>
        <svg viewBox="0 0 ${W} ${H}" class="pace-svg">
          ${gridSvg}${barsSvg.join('')}
          <polyline points="${predSolarCoords.join(' ')}" fill="none" stroke="#FFC107" stroke-width="1.8" stroke-dasharray="3 3" />
          <polyline points="${predUsageCoords.join(' ')}" fill="none" stroke="#42A5F5" stroke-width="2" />
          ${predHpLinesSvg}${xLabels.join('')}
        </svg>
        <div class="chart-legend" style="margin-top:5px;">
          <span class="leg"><i style="background:rgba(0,230,118,0.65)"></i>Load (Under)</span>
          <span class="leg"><i style="background:rgba(255,82,82,0.75)"></i>Load (Over)</span>
          <span class="leg"><i style="background:rgba(255,213,79,0.9);border-top:2px solid #00E676"></i>PV (Above)</span>
          <span class="leg"><i style="background:rgba(121,134,203,0.85);border-top:2px solid #9FA8DA"></i>PV (Below)</span>
          ${hasHpData ? '<span class="leg"><i style="background:rgba(255,112,67,0.85)"></i>Actual HP</span>' : ''}
          <span class="leg"><i style="background:#42A5F5"></i>Pred Load</span>
          <span class="leg"><i style="background:#FFC107"></i>Pred PV</span>
          ${hasHpData ? '<span class="leg"><i style="background:#FF7043"></i>Pred HP</span>' : ''}
        </div>
      </div>
    `;
  }_classifyRatePill(rateP, mode, triggerP) {
    if (rateP === null || !Number.isFinite(rateP)) return { cls: 'rate-low', bar: 'rgba(255,255,255,0.2)' };
    if (mode === 'export') {
      if (rateP <= 0) return { cls: 'rate-danger', bar: '#EF5350' };
      if (rateP >= triggerP) return { cls: 'rate-spike', bar: '#00E676' };
      if (rateP >= 25) return { cls: 'rate-high', bar: '#4CAF50' };
      if (rateP >= 12) return { cls: 'rate-mid', bar: '#26A69A' };
      return { cls: 'rate-low', bar: 'rgba(255,255,255,0.32)' };
    }
    if (rateP <= 0) return { cls: 'rate-plunge', bar: '#00E5FF' };
    if (rateP < 12) return { cls: 'rate-high', bar: '#00E676' };
    if (rateP < 25) return { cls: 'rate-warn', bar: '#FFA726' };
    return { cls: 'rate-danger', bar: '#EF5350' };
  }

  _buildRatesBarChartSvg(slots, mode, triggerP, currentSlotIdx, isToday) {
    const validVals = slots.map((s) => s.rateP).filter((v) => v !== null && Number.isFinite(v));
    if (!validVals.length) return '';

    const rawMin = Math.min(0, ...validVals);
    const rawMax = Math.max(10, ...validVals, mode === 'export' ? triggerP : 0);
    const yMin = rawMin < 0 ? Math.floor(rawMin / 5) * 5 : 0;
    const yMax = Math.ceil((rawMax * 1.08) / 5) * 5;

    const W = 500, H = 140, padL = 36, padR = 12, padT = 12, padB = 22;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const slotW = plotW / 48, barW = Math.max(3.5, slotW * 0.72);
    const yFor = (v) => padT + (1 - (v - yMin) / Math.max(1, yMax - yMin)) * plotH;
    const zeroY = yFor(0);

    const gridSvg = [yMin, yMin + (yMax - yMin) * 0.5, yMax].map((val) => {
      const y = yFor(val).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="${val === 0 ? '' : '3 3'}" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="end">${val.toFixed(0)}p</text>`;
    }).join('');

    const barsSvg = slots.map((s) => {
      if (s.rateP === null) return '';
      const cx = padL + (s.idx + 0.5) * slotW;
      const yVal = yFor(s.rateP);
      const rectY = s.rateP >= 0 ? yVal : zeroY;
      const rectH = Math.max(2, Math.abs(zeroY - yVal));
      const { bar } = this._classifyRatePill(s.rateP, mode, triggerP);
      const isPast = isToday && s.idx < currentSlotIdx;
      const isNow = isToday && s.idx === currentSlotIdx;
      return `<rect x="${(cx - barW / 2).toFixed(1)}" y="${rectY.toFixed(1)}" width="${barW.toFixed(1)}" height="${rectH.toFixed(1)}" rx="2" fill="${bar}" opacity="${isPast ? '0.38' : '0.92'}"${isNow ? ' stroke="#FFE082" stroke-width="1.4"' : ''}><title>${s.time} — ${s.rateP.toFixed(2)}p/kWh</title></rect>`;
    }).join('');

    let threshSvg = '';
    if (mode === 'export' && triggerP > yMin && triggerP <= yMax) {
      const ty = yFor(triggerP).toFixed(1);
      threshSvg = `<line x1="${padL}" y1="${ty}" x2="${W - padR}" y2="${ty}" stroke="#FFB300" stroke-width="1.2" stroke-dasharray="4 3" opacity="0.85" /><text x="${W - padR - 3}" y="${(Number(ty) - 3.5).toFixed(1)}" fill="#FFE082" font-size="9" font-weight="700" text-anchor="end">Peak Top-Up ≥ ${triggerP.toFixed(1)}p</text>`;
    }

    const xTicks = [0, 8, 16, 24, 32, 40, 48].map((sIdx) => {
      const x = (padL + (sIdx / 48) * plotW).toFixed(1);
      const hr = Math.floor(sIdx / 2);
      return `<text x="${x}" y="${H - 5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="middle">${hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`}</text>`;
    }).join('');

    return `
      <div class="chart-card">
        <div class="chart-header">
          <span class="chart-title">Agile ${mode === 'export' ? 'Export' : 'Import'} Curve (${this._ratesHorizon})</span>
          <div class="chart-legend">
            ${
              mode === 'export'
                ? `<span class="leg"><i style="background:#00E676"></i>Spike (≥${triggerP.toFixed(0)}p)</span><span class="leg"><i style="background:#4CAF50"></i>25p+</span><span class="leg"><i style="background:#26A69A"></i>12–25p</span>`
                : `<span class="leg"><i style="background:#00E5FF"></i>Plunge (≤0p)</span><span class="leg"><i style="background:#00E676"></i>Cheap (&lt;12p)</span><span class="leg"><i style="background:#FFA726"></i>Mid</span><span class="leg"><i style="background:#EF5350"></i>Peak (25p+)</span>`
            }
          </div>
        </div>
        <svg viewBox="0 0 ${W} ${H}" class="pace-svg">${gridSvg}${barsSvg}${threshSvg}${xTicks}</svg>
      </div>
    `;
  }

  _renderRatesTab() {
    const mode = this._ratesMode;
    const horizon = this._ratesHorizon;
    const isToday = horizon === 'Today';
    const now = new Date();
    const currentSlotIdx = now.getHours() * 2 + (now.getMinutes() >= 30 ? 1 : 0);

    const { slots, isPublished, testReplay } = this._getRatesSeries(mode, horizon);
    const triggerP = this._getPeakChargeTriggerP();
    const validSlots = slots.filter((s) => s.rateP !== null && Number.isFinite(s.rateP));

    const currentSlot = isToday && slots[currentSlotIdx] ? slots[currentSlotIdx] : validSlots[0] || null;
    const avgRate = validSlots.length ? validSlots.reduce((acc, s) => acc + s.rateP, 0) / validSlots.length : 0;

    let bestSlot = null;
    validSlots.forEach((s) => {
      if (!bestSlot || (mode === 'export' ? s.rateP > bestSlot.rateP : s.rateP < bestSlot.rateP)) bestSlot = s;
    });

    const spikeCount = validSlots.filter((s) => s.rateP >= triggerP).length;
    const plungeCount = validSlots.filter((s) => s.rateP <= 0).length;
    const visibleSlots = isToday && this._ratesFilter === 'upcoming' ? slots.filter((s) => s.idx >= currentSlotIdx) : slots;

    const renderPillRow = (s) => {
      const isNow = isToday && s.idx === currentSlotIdx;
      const isPast = isToday && s.idx < currentSlotIdx;
      const { cls } = this._classifyRatePill(s.rateP, mode, triggerP);
      const rateTxt = s.rateP !== null ? `${s.rateP.toFixed(2)}p` : '—';

      let actBadge = '';
      if (s.state === '📤' && mode === 'export') {
        actBadge = `<span class="rate-act-tag rate-act-exp" title="Scheduled ${s.kw.toFixed(1)}kW Export">${RATE_BADGE_SVGS.export}</span>`;
      } else if (s.state === '📥') {
        if (s.peakCharge) {
          actBadge = `<span class="rate-act-tag rate-act-peak" title="Scheduled Peak Arbitrage Top-Up (${s.kw.toFixed(1)}kW)">${RATE_BADGE_SVGS.peak}</span>`;
        } else if (mode === 'import') {
          actBadge = `<span class="rate-act-tag rate-act-chg" title="Scheduled Charge">${RATE_BADGE_SVGS.charge}</span>`;
        }
      }

      return `
        <div class="rate-row ${isNow ? 'rate-now' : ''} ${isPast ? 'rate-past' : ''}">
          <span class="rate-time">${s.time}</span>
          <div class="rate-pill ${cls}"><span>${rateTxt}</span>${actBadge}</div>
        </div>
      `;
    };

    const fourthTile =
      mode === 'export'
        ? `<div class="stat-tile" data-tip="Export rate required for daytime peak grid charging to beat peak import price ÷ RTE × profit margin."><div class="stat-label">PEAK TOP-UP TRIGGER</div><div class="stat-val ${spikeCount > 0 ? 'green' : 'amber'}">${triggerP.toFixed(2)}p</div><div class="stat-sub">${spikeCount > 0 ? `<strong>${spikeCount}</strong> slots clear trigger` : 'No spike slots today'}</div></div>`
        : `<div class="stat-tile" data-tip="Half-hour slots with zero or negative (plunge) Agile import pricing."><div class="stat-label">PLUNGE / FREE SLOTS</div><div class="stat-val ${plungeCount > 0 ? 'cyan' : 'teal'}">${plungeCount}</div><div class="stat-sub">${plungeCount > 0 ? 'Negative / 0p import active' : 'No ≤0p slots listed'}</div></div>`;

    return `
      ${testReplay ? `<div class="alerts-stack"><div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Test Replay Rates Active (Offline Simulation)</div><div class="alert-sub">Showing replayed spike rates from simulator. Run Tariff Sim normally to restore live Octopus rates.</div></div></div></div>` : ''}
      ${!isPublished ? `<div class="alerts-stack"><div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Tomorrow's Agile Rates Not Yet Published</div><div class="alert-sub">Octopus typically publishes next-day Agile rates around 16:00. Displaying simulator fallback until published.</div></div></div></div>` : ''}

      <div class="filter-bar">
        <div class="seg-group">
          <button class="seg-btn ${mode === 'export' ? 'active' : ''}" data-rates-mode="export">Export</button>
          <button class="seg-btn ${mode === 'import' ? 'active' : ''}" data-rates-mode="import">Import</button>
        </div>
        <div class="seg-group">
          <button class="seg-btn ${horizon === 'Today' ? 'active' : ''}" data-rates-horizon="Today">Today</button>
          <button class="seg-btn ${horizon === 'Tomorrow' ? 'active' : ''}" data-rates-horizon="Tomorrow">Tomorrow</button>
        </div>
        ${isToday ? `<div class="seg-group"><button class="seg-btn ${this._ratesFilter === 'all' ? 'active' : ''}" data-rates-filter="all">All 48</button><button class="seg-btn ${this._ratesFilter === 'upcoming' ? 'active' : ''}" data-rates-filter="upcoming">Upcoming</button></div>` : ''}
      </div>

      <div class="stats-grid-4">
        <div class="stat-tile"><div class="stat-label">${isToday ? 'CURRENT SLOT' : 'OPENING SLOT'}</div><div class="stat-val ${mode === 'export' ? 'green' : 'cyan'}">${currentSlot && currentSlot.rateP !== null ? `${currentSlot.rateP.toFixed(2)}p` : '—'}</div><div class="stat-sub">${currentSlot ? `@ ${currentSlot.time}` : 'Awaiting rates'}</div></div>
        <div class="stat-tile"><div class="stat-label">${mode === 'export' ? 'PEAK EXPORT' : 'LOWEST IMPORT'}</div><div class="stat-val ${mode === 'export' ? 'purple' : 'green'}">${bestSlot ? `${bestSlot.rateP.toFixed(2)}p` : '—'}</div><div class="stat-sub">${bestSlot ? `Best at <strong>${bestSlot.time}</strong>` : '—'}</div></div>
        <div class="stat-tile"><div class="stat-label">DAY AVERAGE</div><div class="stat-val blue">${validSlots.length ? `${avgRate.toFixed(2)}p` : '—'}</div><div class="stat-sub">Across ${validSlots.length} half-hour slots</div></div>
        ${fourthTile}
      </div>

      ${this._buildRatesBarChartSvg(slots, mode, triggerP, currentSlotIdx, isToday)}

      <div class="rates-cols">${visibleSlots.map(renderPillRow).join('')}</div>

      <div class="diag-strip">
        <span class="rates-legend-inline">
          <span class="rate-leg-item"><span class="rate-act-tag rate-act-exp">${RATE_BADGE_SVGS.export}</span>Export</span>
          <span class="rate-leg-item"><span class="rate-act-tag rate-act-peak">${RATE_BADGE_SVGS.peak}</span>Peak Top-Up</span>
          <span class="rate-leg-item"><span class="rate-act-tag rate-act-chg">${RATE_BADGE_SVGS.charge}</span>Charge</span>
        </span>
        <span>Data: <strong>${testReplay ? 'Test Replay' : isPublished ? 'Live Octopus / Simulator' : 'Simulator Fallback'}</strong></span>
      </div>
    `;
  }

  _buildDampingFactorsSvg(factors) {
    const W = 500, H = 195, padL = 44, padR = 12, padT = 14, padB = 26;
    const plotW = W - padL - padR, plotH = H - padT - padB, slotW = plotW / 24, barW = slotW * 0.70;
    const yForVal = (v) => padT + (1 - Math.max(0, Math.min(1, v))) * plotH;

    const gridSvg = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((lvl) => {
      const y = yForVal(lvl).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${lvl === 0 ? 'rgba(255,255,255,0.22)' : 'rgba(255,255,255,0.12)'}" stroke-width="1" ${lvl === 0 ? '' : 'stroke-dasharray="3 3"'} /><text x="${padL - 7}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="end">${lvl.toFixed(3)}</text>`;
    }).join('');

    const barsSvg = [], xLabels = [];
    for (let h = 0; h < 24; h++) {
      const val = Number.isFinite(factors[h]) ? factors[h] : 1.0;
      const cx = padL + (h + 0.5) * slotW, y = yForVal(val), bh = Math.max(0, padT + plotH - y);
      if (bh > 0.5) barsSvg.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3.5" fill="url(#gridiqDampGrad)"><title>${String(h).padStart(2, '0')}:00 — Factor: ${val.toFixed(3)}</title></rect>`);
      if (h % 3 === 0) xLabels.push(`<line x1="${cx.toFixed(1)}" y1="${padT + plotH}" x2="${cx.toFixed(1)}" y2="${padT + plotH + 4}" stroke="rgba(255,255,255,0.28)" stroke-width="1" /><text x="${cx.toFixed(1)}" y="${H - 6}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">${String(h).padStart(2, '0')}:00</text>`);
    }

    const dampedHrs = factors.filter((v) => v < 0.995).length;
    return `
      <div class="chart-card">
        <div class="chart-header"><span class="chart-title">Damping Factors</span><span class="var-pill var-neutral">${dampedHrs > 0 ? `${dampedHrs} shaded hrs active` : 'All 1.000 (Baseline)'}</span></div>
        <svg viewBox="0 0 ${W} ${H}" class="pace-svg">
          <defs><linearGradient id="gridiqDampGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#00E5FF" stop-opacity="1" /><stop offset="100%" stop-color="#005C97" stop-opacity="0.8" /></linearGradient></defs>
          ${gridSvg}${barsSvg.join('')}${xLabels.join('')}
        </svg>
      </div>
    `;
  }

  _buildDampingChangesSvg(deltas) {
    const W = 500, H = 190, padL = 48, padR = 12, padT = 14, padB = 26;
    const plotW = W - padL - padR, plotH = H - padT - padB, slotW = plotW / 24, barW = slotW * 0.66;

    const rawMin = Math.min(0, ...deltas), rawMax = Math.max(0, ...deltas);
    const hasChanges = Math.max(Math.abs(rawMin), Math.abs(rawMax)) >= 0.0005;
    let minY = rawMin, maxY = rawMax;
    if (!hasChanges) { minY = -0.01; maxY = 0.05; }
    else {
      const span = Math.max(0.005, maxY - minY);
      maxY = maxY > 0 ? maxY + span * 0.08 : span * 0.15;
      minY = minY < 0 ? minY - span * 0.08 : -span * 0.12;
    }

    const yForVal = (v) => padT + (1 - (v - minY) / Math.max(1e-6, maxY - minY)) * plotH;
    const zeroY = yForVal(0);

    const gridSvg = Array.from({ length: 6 }, (_, i) => {
      const val = minY + ((maxY - minY) * i) / 5;
      const y = yForVal(val).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.11)" stroke-width="1" stroke-dasharray="3 3" /><text x="${padL - 7}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="end">${val.toFixed(3)}</text>`;
    }).join('');

    const barsSvg = [], xLabels = [];
    for (let h = 0; h < 24; h++) {
      const val = Number.isFinite(deltas[h]) ? deltas[h] : 0;
      const cx = padL + (h + 0.5) * slotW;
      if (Math.abs(val) >= 0.0005) {
        const yVal = yForVal(val), isPos = val > 0;
        const rectY = isPos ? Math.min(yVal, zeroY - 2) : zeroY;
        const rectH = Math.max(2, Math.abs(zeroY - yVal));
        barsSvg.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${rectY.toFixed(1)}" width="${barW.toFixed(1)}" height="${rectH.toFixed(1)}" rx="3" fill="${isPos ? '#4CAF50' : '#EF5350'}"><title>${String(h).padStart(2, '0')}:00 — Change: ${isPos ? '+' : ''}${val.toFixed(3)}</title></rect>`);
      }
      if (h % 3 === 0) xLabels.push(`<line x1="${cx.toFixed(1)}" y1="${padT + plotH}" x2="${cx.toFixed(1)}" y2="${padT + plotH + 4}" stroke="rgba(255,255,255,0.28)" stroke-width="1" /><text x="${cx.toFixed(1)}" y="${H - 6}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">${String(h).padStart(2, '0')}:00</text>`);
    }

    const posCnt = deltas.filter((v) => v >= 0.0005).length;
    const negCnt = deltas.filter((v) => v <= -0.0005).length;
    return `
      <div class="chart-card">
        <div class="chart-header">
          <span class="chart-title">Damping Changes</span>
          <div class="chart-legend"><span class="leg"><i style="background:#4CAF50"></i>Increase</span><span class="leg"><i style="background:#EF5350"></i>Decrease</span><span class="var-pill var-neutral">${hasChanges ? `+${posCnt} / -${negCnt} hrs adjusted` : 'No recent adjustments'}</span></div>
        </div>
        <svg viewBox="0 0 ${W} ${H}" class="pace-svg">${gridSvg}<line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="rgba(255,255,255,0.32)" stroke-width="1" stroke-dasharray="3 3" />${barsSvg.join('')}${xLabels.join('')}</svg>
      </div>
    `;
  }

  _renderSolarTab() {
    const { factors, deltas } = this._getDampingTelemetry();
    const dampingStatus = this._str('solar_damping_status', 'Ready');
    const completedDays = this._attr('solar_damping_status', 'completed_days', null);
    const lastUpdated = this._attr('solar_damping_status', 'last_updated', null);
    const dampingWriteOn = this._isOn('damping_write_enable');
    const dampHist = this._num('damping_history', 10);
    const dampScale = this._num('damping_delta_scale', 0.33);
    const pollKey = (this._wsMeta && this._wsMeta.solcast_poll_interval) || 'disabled';
    const pollLabel = SOLCAST_POLL_LABELS[pollKey] || pollKey;
    const pvDaily = this._num('pv_daily', 0);
    const solcastToday = this._num('solcast_today', 0);
    const minFactor = Math.min(...factors);
    const minFactorHr = factors.indexOf(minFactor);

    return `
      ${this._buildSolcastOutlookSvg()}
      <div class="live-layout">
        <div class="live-left">
          <div class="hero-card">
            <div class="hero-top">
              <div><div class="hero-eyebrow">SOLCAST ADAPTIVE DAMPING</div><div class="hero-soc" style="font-size:24px;">${dampingStatus}</div></div>
              <div class="hero-pills"><div class="status-pill ${dampingWriteOn ? 'pill-cyan' : 'pill-amber'}"><span class="pill-pulse"></span>${dampingWriteOn ? 'API Write ON' : 'Local Only'}</div></div>
            </div>
            <div class="hero-footer" style="margin-top:12px;"><span>Forecast Poll: <strong>${pollLabel}</strong></span>${completedDays !== null ? `<span>History: <strong>${completedDays}d</strong></span>` : ''}</div>
          </div>

          <div class="stats-grid">
            <div class="stat-tile"><div class="stat-label">TODAY SOLAR VS FORECAST</div><div class="stat-val amber">${pvDaily.toFixed(1)} kWh</div><div class="stat-sub">Solcast Today: <strong>${solcastToday.toFixed(1)} kWh</strong></div></div>
            <div class="stat-tile"><div class="stat-label">PEAK SHADING FACTOR</div><div class="stat-val cyan">${minFactor.toFixed(3)}</div><div class="stat-sub">${minFactor < 0.995 ? `Lowest at ${String(minFactorHr).padStart(2, '0')}:00` : 'No hourly attenuation'}</div></div>
          </div>

          <div class="sec-head">Solcast Damping Controls</div>
          <div class="solar-controls-stack">
            <div class="toggle-card ${dampingWriteOn ? 'on-green' : ''}" data-toggle="damping_write_enable" data-tip="When enabled, GridIQ pushes the 24 hourly factors back into solcast_solar.set_dampening at 00:01.">
              <div><div class="ctrl-title">Solcast API Write</div><div class="ctrl-sub">${dampingWriteOn ? 'Pushing hourly weights to Solcast' : 'Read-only (local damping inside GridIQ)'}</div></div>
              <div class="switch ${dampingWriteOn ? 'checked' : ''}"></div>
            </div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Damping History (Days)</span><span class="slider-val blue" data-fmt="days">${dampHist.toFixed(0)} d</span></div><input type="range" min="1" max="30" step="1" value="${dampHist}" data-slider="damping_history" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Damping Delta Scale</span><span class="slider-val teal" data-fmt="eff2">${dampScale.toFixed(2)}</span></div><input type="range" min="0" max="1" step="0.01" value="${dampScale}" data-slider="damping_delta_scale" /></div>
            <button class="act-btn" data-btn-key="btn_tune_solcast" data-svc="pyscript.adaptivedamping_update" data-label="Tune Solcast" data-tip="Recalculates 24-hour Solcast damping factors from completed PV history immediately.">
              <span class="act-icon" style="color:#FFC107"><svg viewBox="0 0 24 24"><path d="M12 7a5 5 0 1 0 5 5 5 5 0 0 0-5-5zm0-5h-1v3h2V2zm0 17h-1v3h2v-3zM2 11v2h3v-2zm17 0v2h3v-2zM4.22 5.64l1.42-1.42 2.12 2.12-1.42 1.42zm12.02 12.02l1.42-1.42 2.12 2.12-1.42 1.42zM18.36 4.22l1.42 1.42-2.12 2.12-1.42-1.42zM6.34 16.24l1.42 1.42-2.12 2.12-1.42-1.42z"/></svg></span>
              <span class="act-lbl">Tune Solcast</span>
            </button>
          </div>
          ${lastUpdated ? `<div class="diag-strip"><span>Last Tuned: <strong>${String(lastUpdated)}</strong></span></div>` : ''}
        </div>
        <div class="live-right">${this._buildDampingFactorsSvg(factors)}${this._buildDampingChangesSvg(deltas)}</div>
      </div>
    `;
  }

  _formatShimmerStyleAttr(shim) {
    if (!shim || !shim.active || !shim.vars) return '';
    return ` style="--shim-base:${shim.vars.base};--shim-glow:${shim.vars.glow};--shim-bright:${shim.vars.bright};--shim-tint:${shim.vars.tint};"`;
  }

  _renderLiveTab() {
    const variance = this._getBatteryVariance();
    const soc = variance.actualSoc;
    const capKwh = this._num('battery_capacity', 77);
    const storedKwh = (soc / 100) * capKwh;
    const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
    const usableKwh = Math.max(0, ((soc - floorPct) / 100) * capKwh);

    const gridPos = Math.round(this._num('grid_switch_position', 3));
    const isOffGrid = gridPos === 2;
    const dispatcherLive = this._isOn('dispatcher_enable');
    const freeActive = this._isOn('free_energy_calendar');
    const intDispatchActive = this._isOn('intelligent_dispatching');
    const freeCap = this._num('free_energy_cap', 0);

    const isThreePhase = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.three_phase) : true;
    const l1Kw = Math.abs(this._readKw('phase_l1'));
    const l2Kw = Math.abs(this._readKw('phase_l2'));
    const l3Kw = Math.abs(this._readKw('phase_l3'));
    const homeKw = this._readKw('home_power');
    const maxPhaseKw = isThreePhase ? Math.max(l1Kw, l2Kw, l3Kw) : Math.abs(homeKw);
    const highPhase = maxPhaseKw > 5.5;

    const alerts = [];
    if (this._st('dispatcher_enable') && !dispatcherLive) {
      alerts.push(`<div class="alert alert-red" data-action="toggle-dispatcher"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">GridIQ Dispatcher Paused — Manual Override Active</div><div class="alert-sub">Automated export and off-grid switching are suspended. Click to resume.</div></div></div>`);
    }
    if (freeActive) {
      alerts.push(`<div class="alert alert-cyan"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Free Energy Session Active</div><div class="alert-sub">${freeCap > 0 ? `Capped import active (${freeCap.toFixed(1)} kWh ceiling)` : 'Uncapped full-speed charging'}</div></div></div>`);
    }
    if (intDispatchActive) {
      alerts.push(`<div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Intelligent Octopus Slot Active</div><div class="alert-sub">On-Grid smart charge window running (100% target)</div></div></div>`);
    }
    if (highPhase) {
      const phaseDetail = isThreePhase ? `L1: ${l1Kw.toFixed(1)}kW · L2: ${l2Kw.toFixed(1)}kW · L3: ${l3Kw.toFixed(1)}kW (7.0 kW On-Grid guard)` : `Total demand ${homeKw.toFixed(1)}kW approaching 7.0 kW On-Grid guard`;
      alerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">High Phase Load (${maxPhaseKw.toFixed(1)} kW)</div><div class="alert-sub">${phaseDetail}</div></div></div>`);
    }

    const pvKw = Math.max(0, this._readKw('pv_power'));
    const pvDaily = this._num('pv_daily', 0);
    const battKw = this._readKw('battery_power');
    const hpKw = Math.max(0, this._readKw('heat_pump_power'));
    const evKw = Math.max(0, this._readKw('ev_power'));
    const eddiKw = Math.max(0, this._readKw('eddi_power'));
    const gridKw = this._readKw('grid_power');
    const gridFlow = this._formatGridFlow(gridKw);
    const exportDaily = this._st('grid_export_daily') ? this._num('grid_export_daily', 0) : Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0;
    const netCost = this._num('net_cost_today', 0);

    const rawRate = this._st('active_export_rate') ? this._num('active_export_rate', 0) : Number(this._attr('dispatcher_sensor', 'current_agile_export_rate_p', 0)) || 0;
    const exportRateP = Math.abs(rawRate) > 0 && Math.abs(rawRate) < 1 ? rawRate * 100 : rawRate;

    const ledgerTipParts = [];
    if (this._st('actual_spend_today')) ledgerTipParts.push(`Spend: £${this._num('actual_spend_today', 0).toFixed(2)}`);
    if (this._st('actual_rebate_today')) ledgerTipParts.push(`Rebate: £${this._num('actual_rebate_today', 0).toFixed(2)}`);
    if (this._st('active_import_rate')) {
      const impRaw = this._num('active_import_rate', 0);
      ledgerTipParts.push(`Import: ${(Math.abs(impRaw) > 0 && Math.abs(impRaw) < 1 ? impRaw * 100 : impRaw).toFixed(1)}p/kWh`);
    }
    const ledgerTipAttr = ledgerTipParts.length ? ` data-tip="${ledgerTipParts.join(' · ')}"` : '';

    const activeStrat = this._str('tariff_strategy', '');
    let predEndNet = Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0));
    if (activeStrat.includes('Pure Agile') || activeStrat.includes('Agile Import')) predEndNet = Number(this._attr('simulator_sensor', 'agile_import_output_net_pounds', 0));
    else if (!activeStrat.includes('Agile')) predEndNet = Number(this._attr('simulator_sensor', 'igo_outgoing_octopus_net_pounds', 0));
    predEndNet += this._getStandingChargeGbp();

    const debugStatus = this._attr('dispatcher_sensor', 'debug_status', 'Standing By');
    const runwayHrs = this._attr('dispatcher_sensor', 'runway_hours_remaining', null);
    const runwayTarget = this._attr('dispatcher_sensor', 'runway_horizon_target', '');
    const tonightSoc = this._num('overnight_target', 0);

    const hasPlan = variance.planSocNow !== null;
    const varSign = variance.deltaPct > 0 ? '+' : '';
    const varCls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
    const varLbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';

    const demandSubParts = [];
    if (this._st('heat_pump_power') && this._st('heat_pump_power').state !== 'unavailable') demandSubParts.push(`Heatpump <strong>${hpKw.toFixed(1)} kW</strong>`);
    if (this._st('ev_power') && this._st('ev_power').state !== 'unavailable') demandSubParts.push(`EV <strong>${evKw.toFixed(1)} kW</strong>`);
    if (eddiKw > 0.05) demandSubParts.push(`Eddi <strong>${eddiKw.toFixed(1)} kW</strong>`);

    const battFlowLabel = battKw > 0.03
      ? `<span class="cyan"> · Charging ${this._formatCompactKw(battKw)}</span>`
      : (battKw < -0.03 ? `<span class="green"> · Discharging ${this._formatCompactKw(battKw)}</span>` : '');

    const solarShimmer = this._buildPerformanceShimmer('solar', pvKw, this._getPredictedSolarSlotKw(), true, 'Solar');
    const demandShimmer = this._buildPerformanceShimmer('demand', homeKw, this._getPredictedHomeDemandKw(), false, 'Home Demand');
    this._pendingShimmerRates = { solar: solarShimmer.rate, demand: demandShimmer.rate };

    return `
      ${alerts.length ? `<div class="alerts-stack">${alerts.join('')}</div>` : ''}
      <div class="live-layout">
        <div class="live-left">
          <div class="hero-card ${isOffGrid ? 'hero-offgrid' : ''}">
            <div class="hero-top">
              <div>
                <div class="hero-eyebrow" data-live="batt-eyebrow">HOME BATTERY${battFlowLabel}</div>
                <div class="hero-soc" data-live="batt-soc">${soc.toFixed(1)}% <span class="hero-kwh">/ ${storedKwh.toFixed(1)} kWh</span></div>
              </div>
              <div class="hero-pills">
                <span class="var-pill ${varCls}" data-live="batt-var-wrap" style="${hasPlan ? '' : 'display:none;'}"${hasPlan ? ` data-tip="Live battery SoC vs. simulated plan (${variance.planSocNow.toFixed(1)}%)."` : ''}>${hasPlan ? `${varLbl} ${varSign}${variance.deltaPct.toFixed(1)}%` : ''}</span>
                <div class="status-pill ${isOffGrid ? 'pill-purple' : 'pill-green'}"><span class="pill-pulse"></span>${isOffGrid ? 'Islanded • 0W' : 'On-Grid'}</div>
              </div>
            </div>
            <div class="bar-track" data-tip="Amber tick = Dynamic Reserve Floor (${floorPct.toFixed(1)}%). Purple tick = Simulated Plan SoC.">
              <div class="bar-fill" data-live="batt-bar-fill" style="width:${Math.min(100, Math.max(0, soc))}%"></div>
              <div class="bar-marker" data-live="batt-floor-marker" style="left:${Math.min(98, Math.max(2, floorPct))}%"></div>
              <div class="bar-plan-marker" data-live="batt-plan-marker" style="${hasPlan ? `left:${Math.min(98, Math.max(2, variance.planSocNow))}%` : 'display:none;'}"></div>
            </div>
            <div class="hero-footer">
              <span class="tick-legend" data-live="batt-floor-footer"><i class="tick-swatch" style="background:#FFB300"></i>Floor: <strong>${floorPct.toFixed(1)}%</strong> (${usableKwh.toFixed(1)} kWh usable)</span>
              <span class="tick-legend" data-live="batt-plan-footer" style="${hasPlan ? '' : 'display:none;'}" data-tip="Purple vertical tick on the battery bar marks the simulated plan SoC right now."><i class="tick-swatch" style="background:#E040FB"></i>Plan: <strong>${hasPlan ? variance.planSocNow.toFixed(1) : '0.0'}%</strong></span>
              <span>Tonight: <strong>${tonightSoc.toFixed(0)}%</strong></span>
            </div>
          </div>

          <div class="stats-grid">
            <div class="stat-tile${solarShimmer.active ? ' has-shimmer' : ''}" data-live="solar-tile"${this._formatShimmerStyleAttr(solarShimmer)}${solarShimmer.tip ? ` data-tip="${solarShimmer.tip}"` : ''}>
              <div class="shimmer-ring"><div class="shimmer-spinner" data-live="solar-spinner" style="--shim-delay:${solarShimmer.delaySec.toFixed(3)}s;"></div></div>
              <div class="stat-label">SOLAR</div>
              <div class="stat-val amber" data-live="solar-val">${this._formatPower(pvKw, 'kW')}</div>
              <div class="stat-sub" data-live="solar-sub">${pvDaily.toFixed(1)} kWh generated today</div>
            </div>
            <div class="stat-tile${demandShimmer.active ? ' has-shimmer' : ''}" data-live="demand-tile"${this._formatShimmerStyleAttr(demandShimmer)}${demandShimmer.tip ? ` data-tip="${demandShimmer.tip}"` : ''}>
              <div class="shimmer-ring"><div class="shimmer-spinner" data-live="demand-spinner" style="--shim-delay:${demandShimmer.delaySec.toFixed(3)}s;"></div></div>
              <div class="stat-label">HOME DEMAND</div>
              <div class="stat-val blue" data-live="demand-val">${homeKw.toFixed(2)} kW</div>
              <div class="stat-sub" data-live="demand-sub">${demandSubParts.length ? demandSubParts.join(' · ') : 'Base household load'}</div>
            </div>
            <div class="stat-tile ${isOffGrid ? 'tile-purple' : ''}">
              <div class="stat-label">${isOffGrid ? 'GRID (ISOLATED)' : 'GRID'}</div>
              <div class="stat-val ${isOffGrid ? 'purple' : gridFlow.colorClass}" data-live="grid-val">${isOffGrid ? '0 W' : gridFlow.text}</div>
              <div class="stat-sub" data-live="grid-sub">${exportDaily.toFixed(1)} kWh exported today</div>
            </div>
            <div class="stat-tile" data-live="ledger-tile"${ledgerTipAttr}>
              <div class="stat-label">NET LEDGER TODAY</div>
              <div class="stat-val ${netCost <= 0 ? 'green' : 'teal'}" data-live="ledger-val">${this._formatSignedGBP(netCost)}</div>
              <div class="stat-sub" data-live="ledger-sub">Est. End: <strong class="${predEndNet <= 0 ? 'green' : 'amber'}">${this._formatSignedGBP(predEndNet)}</strong> · ${exportRateP.toFixed(1)}p/kWh</div>
            </div>
          </div>

          ${this._renderFreeEnergyStrip()}

          <div class="brain-card" data-nav="agenda">
            <div class="brain-icon">🧠</div>
            <div class="brain-text"><div class="brain-title">${debugStatus}</div><div class="brain-sub">${runwayHrs !== null ? `Runway: ${runwayHrs}h to ${runwayTarget} · ` : ''}Click to inspect full 48h schedule</div></div>
            <div class="brain-arrow">›</div>
          </div>
        </div>
        <div class="live-right">${this._buildTrajectorySvg(variance)}${this._buildEnergyPaceSvg()}</div>
      </div>
    `;
  }

  _renderAgendaTab() {
    const t1Net = Number(this._attr('simulator_sensor', 'igo_outgoing_octopus_net_pounds', 0));
    const t2Net = Number(this._attr('simulator_sensor', 'agile_import_output_net_pounds', 0));
    const t3Net = Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0));
    const testReplay = Boolean(this._attr('simulator_sensor', 'test_override_active', false));
    const activeTrack = String(this._attr('simulator_sensor', 'active_track', 't3'));
    const actualSlotsUsed = Number(this._attr('simulator_sensor', 'active_track_actual_slots_used', 0)) || 0;

    const isTomorrow = this._agendaHorizon === 'Tomorrow';
    const isViewingActiveToday = !isTomorrow && !testReplay && this._agendaTrack === activeTrack;
    const plan = this._attr('simulator_sensor', `${this._agendaTrack}_plan${isTomorrow ? '_tomorrow' : ''}`, []) || [];
    const activeRows = plan.filter((r) => r && (r.state === '📥' || r.state === '📤'));

    const minNet = Math.min(t1Net, t2Net, t3Net);
    const gridPos = Math.round(this._num('grid_switch_position', 3));
    const modbusReg = this._str('modbus_register', '—');
    const lastCalc = this._attr('simulator_sensor', 'last_recalculated', '—');
    const sourceDiag = this._nativeMode ? '<span class="green">Native</span>' : `<span class="red">Legacy Fallback${this._wsError ? ` (${this._wsError})` : ''}</span>`;

    const winBadgeMeta = {
      free: { label: 'Free', cls: 'badge-cyan', icon: WINDOW_BADGE_SVGS.free },
      intelligent: { label: 'Smart Slot', cls: 'badge-emerald', icon: WINDOW_BADGE_SVGS.intelligent },
      offpeak: { label: 'Off-Peak', cls: 'badge-blue', icon: WINDOW_BADGE_SVGS.offpeak },
      peak_topup: { label: 'Peak Top-Up', cls: 'badge-amber', icon: WINDOW_BADGE_SVGS.peak_topup },
      peak: { label: 'Peak', cls: 'badge-purple', icon: WINDOW_BADGE_SVGS.peak },
    };

    let dividerInserted = false;
    const bodyRowsHtml = activeRows.length
      ? activeRows.map((r) => {
          const isActual = Boolean(r.actual);
          let prefixDivider = '';
          if (isViewingActiveToday && !dividerInserted && !isActual && actualSlotsUsed > 0) {
            dividerInserted = true;
            prefixDivider = `<tr class="row-divider-banner"><td colspan="8">▲ Metered Actuals · Live Forecast from ${lastCalc} ▼</td></tr>`;
          }

          const isCharge = r.state === '📥';
          const winType = r.window_type || (
            Number(r.import_p) === 0
              ? 'free'
              : (Boolean(r.peak_charge) && isCharge ? 'peak_topup' : (isCharge ? 'offpeak' : 'peak'))
          );
          const meta = winBadgeMeta[winType] || winBadgeMeta.peak;

          let actLabel = '';
          let actCls = 'purple';
          if (isCharge) {
            if (winType === 'peak_topup') {
              actLabel = `${Number(r.kw || 10).toFixed(1)}kW${r.limit ? `→${r.limit}%` : ''}`;
              actCls = 'amber';
            } else if (winType === 'free') {
              actLabel = Number(r.kw) > 0 && isActual ? `${Number(r.kw).toFixed(1)}kW` : 'Free Chg';
              actCls = 'cyan';
            } else if (winType === 'intelligent') {
              actLabel = Number(r.kw) > 0 ? `${Number(r.kw).toFixed(1)}kW` : 'Smart Chg';
              actCls = 'green';
            } else {
              actLabel = 'Charge';
              actCls = 'green';
            }
          } else {
            actLabel = `${Number(r.kw || 10).toFixed(1)}kW`;
            actCls = 'purple';
          }

          const costVal = Number(r.cost || 0);
          const timeStr = String(r.time || '').replace(/^[A-Za-z]{3}\s+/, '');
          const actTitle = isActual
            ? ` title="Metered Actual (${meta.label}) — Import: ${Number(r.actual_import_kwh || 0).toFixed(2)} kWh · Export: ${Number(r.actual_export_kwh || 0).toFixed(2)} kWh"`
            : '';

          return `${prefixDivider}<tr${isActual ? ' class="row-actual"' : ''}${actTitle}><td class="mono">${timeStr}${isActual ? '<span class="act-tag">ACT</span>' : ''}</td><td><span class="badge ${meta.cls}">${meta.icon}<span>${meta.label}</span></span></td><td>${Number(r.import_p).toFixed(1)}p</td><td><strong>${Number(r.export_p).toFixed(1)}p</strong></td><td class="${actCls}"><strong>${actLabel}</strong></td><td>${r.soc}%</td><td class="${costVal < 0 ? 'green' : 'red'}">${this._formatSignedGBP(costVal)}</td><td><strong>${this._formatSignedGBP(Number(r.total || 0))}</strong></td></tr>`;
        }).join('')
      : `<tr><td colspan="8" class="empty-row">No active charge or export slots scheduled for ${this._agendaHorizon}.</td></tr>`;

    return `
      ${testReplay ? `<div class="alerts-stack"><div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Offline Test Replay Mode Active</div><div class="alert-sub">Agenda reflects replayed spike rates (live Victron peak charging is blocked). Run Tariff Sim normally to restore live rates.</div></div></div></div>` : ''}

      <div class="ledger-strip">
        <div class="ledger-box ${t1Net === minNet ? 'ledger-win' : ''}" data-track="t1"><div class="ledger-name">Go + Outgoing</div><div class="ledger-val">${this._formatSignedGBP(t1Net)}</div><div class="ledger-tag">${t1Net === minNet ? 'Optimal' : 'Baseline'}</div></div>
        <div class="ledger-box ${t2Net === minNet ? 'ledger-win' : ''}" data-track="t2"><div class="ledger-name">Pure Agile JIT</div><div class="ledger-val">${this._formatSignedGBP(t2Net)}</div><div class="ledger-tag">${t2Net === minNet ? 'Optimal' : 'Market'}</div></div>
        <div class="ledger-box ${t3Net === minNet ? 'ledger-win' : ''}" data-track="t3"><div class="ledger-name">Hybrid King</div><div class="ledger-val">${this._formatSignedGBP(t3Net)}</div><div class="ledger-tag">${t3Net === minNet ? 'Optimal' : 'Hybrid'}</div></div>
      </div>

      <div class="filter-bar">
        <div class="seg-group">
          <button class="seg-btn ${this._agendaHorizon === 'Today' ? 'active' : ''}" data-horizon="Today">Today</button>
          <button class="seg-btn ${this._agendaHorizon === 'Tomorrow' ? 'active' : ''}" data-horizon="Tomorrow">Tomorrow</button>
        </div>
        <div class="seg-group">
          <button class="seg-btn ${this._agendaTrack === 't3' ? 'active' : ''}" data-track="t3">Hybrid</button>
          <button class="seg-btn ${this._agendaTrack === 't2' ? 'active' : ''}" data-track="t2">Agile</button>
          <button class="seg-btn ${this._agendaTrack === 't1' ? 'active' : ''}" data-track="t1">Baseline</button>
        </div>
      </div>

      <div class="table-wrap">
        <table class="agenda-table">
          <thead><tr><th>Time</th><th>Window</th><th>Imp</th><th>Exp</th><th>Action</th><th>SoC</th><th>Slot</th><th>Total</th></tr></thead>
          <tbody>${bodyRowsHtml}</tbody>
        </table>
      </div>

      <div class="diag-strip">
        <span>VE.Bus Reg 33: <strong>${gridPos} (${gridPos === 2 ? 'Off-Grid' : 'On-Grid'})</strong></span>
        <span>Setpoint Reg 2700: <strong>${modbusReg}</strong></span>
        <span>Sim Run: <strong>${lastCalc}</strong></span>
        ${isViewingActiveToday && actualSlotsUsed > 0 ? `<span>Metered: <strong class="cyan">${actualSlotsUsed} slots</strong></span>` : ''}
        <span>Source: <strong>${sourceDiag}</strong></span>
      </div>
    `;
  }

  _renderPenceStepper({ key, label, valueGbp, colorClass, unit, maxP, stepBtn }) {
    const penceVal = (valueGbp * 100).toFixed(2);
    return `
      <div class="ctrl-box">
        <div class="slider-top">
          <span class="ctrl-label">${label}</span>
          <span class="slider-val ${colorClass}" data-gbp-unit="${unit}">£${valueGbp.toFixed(4)}${unit}</span>
        </div>
        <div class="stepper">
          <button type="button" class="step-btn" data-step-target="${key}" data-step="-${stepBtn}" aria-label="Decrease ${label}">−</button>
          <div class="step-inp-wrap">
            <input type="number" class="step-inp" min="0" max="${maxP}" step="0.01" value="${penceVal}" data-pence-num="${key}" />
            <span class="step-unit">p</span>
          </div>
          <button type="button" class="step-btn" data-step-target="${key}" data-step="${stepBtn}" aria-label="Increase ${label}">+</button>
        </div>
      </div>
    `;
  }

  _renderControlsTab() {
    const dispatcherOn = this._isOn('dispatcher_enable');
    const offGridOn = this._isOn('off_grid_idle_enable');
    const peakTopupState = this._st('peak_arbitrage_topup');
    const hasPeakTopup = Boolean(peakTopupState && peakTopupState.state !== 'unavailable');
    const peakTopupOn = this._isOn('peak_arbitrage_topup');
    const peakTriggerP = this._getPeakChargeTriggerP();

    const hpState = this._st('hp_quarantine');
    const hasHpQuarantine = Boolean(hpState && hpState.state !== 'unavailable');
    const quarantineOn = this._isOn('hp_quarantine');

    const strategyState = this._st('tariff_strategy');
    const currentStrat = strategyState ? strategyState.state : '';
    const options = (strategyState && strategyState.attributes && strategyState.attributes.options) || [
      'Go + Agile Export (Hybrid)',
      'Intelligent Go + Outgoing Octopus',
      'Pure Agile (Import + Export)',
    ];

    const victronMode = this._str('victron_mode', '3 - On');
    const gridPos = Math.round(this._num('grid_switch_position', 3));
    const vebusLabels = { 1: '1 - Charger Only', 2: '2 - Inverter Only', 3: '3 - On', 4: '4 - Off' };
    const liveVebusText = vebusLabels[gridPos] || `${gridPos}`;

    const essMinSocState = this._st('ess_min_soc');
    const essMinSoc = essMinSocState && essMinSocState.state !== 'unknown' && essMinSocState.state !== 'unavailable' ? String(essMinSocState.state) : '10%';
    const essMinSocOptions = (essMinSocState && essMinSocState.attributes && essMinSocState.attributes.options) || Array.from({ length: 19 }, (_, i) => `${10 + i * 5}%`);

    const victronModes = [
      { opt: '1 - Charger Only', label: 'Charger', cls: 'vm-blue', svg: '<svg viewBox="0 0 24 24"><path d="M16 7h-1V5h-2v2h-2V5H9v2H8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2zm-3 11v-4h-2l3-6v4h2l-3 6z"/></svg>' },
      { opt: '2 - Inverter Only', label: 'Inverter', cls: 'vm-amber', svg: '<svg viewBox="0 0 24 24"><path d="M7 2v11h3v9l7-12h-4l4-8z"/></svg>' },
      { opt: '3 - On', label: 'On', cls: 'vm-green', svg: '<svg viewBox="0 0 24 24"><path d="M16 7V3h-2v4h-4V3H8v4H6v7.5L9.5 18v3h5v-3l3.5-3.5V7h-2z"/></svg>' },
      { opt: '4 - Off', label: 'Off', cls: 'vm-red', svg: '<svg viewBox="0 0 24 24"><path d="M16 7V3h-2v4h-2.18l4 4H16v3.18l1.61 1.61L18 14.5V7h-2zM4.27 3L3 4.27l3 3V14.5L9.5 18v3h5v-3l1.73-1.73L19.73 20 21 18.73 4.27 3z"/></svg>' },
    ];

    const systemActions = [
      { btnKey: 'btn_dispatch_now', svc: 'pyscript.calculate_realtime_export', label: 'Dispatch Now', color: '#29B6F6', tip: 'Evaluates battery SoC, tariffs, and phase loads, writing updated Modbus commands.', svg: '<svg viewBox="0 0 24 24"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>' },
      { btnKey: 'btn_calc_target', svc: 'pyscript.calculate_overnight_target', label: 'Calc Target', color: '#FF7043', tip: "Recalculates tonight's overnight off-peak charge target (%).", svg: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm0 18a8 8 0 1 1 8-8 8 8 0 0 1-8 8zm0-13a5 5 0 1 0 5 5 5 5 0 0 0-5-5zm0 8a3 3 0 1 1 3-3 3 3 0 0 1-3 3z"/></svg>' },
      { btnKey: 'btn_find_kernel', svc: 'pyscript.find_best_kernel', label: 'Find Kernel', color: '#CE93D8', tip: 'Runs the flat-export solar spreading optimizer.', svg: '<svg viewBox="0 0 24 24"><path d="M3 17h2c2.5 0 3.5-8 7-8s4.5 8 7 8h2v2h-2c-3.8 0-4.8-8-7-8s-3.2 8-7 8H3v-2z"/></svg>' },
      { btnKey: 'btn_run_tariff_sim', svc: 'pyscript.run_comprehensive_tariff_simulation', label: 'Run Tariff Sim', color: '#00E676', tip: 'Re-runs the 48-hour dynamic programming simulation across all 3 tariff tracks.', svg: '<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>' },
    ];

    const battCap = this._num('battery_capacity', 77);
    const minSoc = this._num('min_target_soc', 20);
    const chargeRate = this._num('max_charge_rate', 20);
    const freeCap = this._num('free_energy_cap', 16);
    const idleBuf = this._num('idle_export_buffer', 100);
    const solarDerate = this._num('solar_derate', 80);

    const peakBuy = this._num('peak_buy_price', 0.3426);
    const offpeakBuy = this._num('offpeak_buy_price', 0.066);
    const flatExp = this._num('flat_export_price', 0.12);
    const standing = this._num('standing_charge', 0.5075);
    const arbMargin = this._num('arbitrage_margin', 10);
    const rte = this._num('round_trip_efficiency', 0.9);

    const confBias = this._num('confidence_bias', 50);
    const optExp = this._num('opt_weight_export', 4.0);
    const optSoc = this._num('opt_weight_soc', 1.0);

    return `
      <div class="sec-head">Master Control</div>
      <div class="ctrl-grid-3">
        <div class="toggle-card ${dispatcherOn ? 'on-green' : 'on-red'}" data-toggle="dispatcher_enable">
          <div><div class="ctrl-title">GridIQ Dispatcher</div><div class="ctrl-sub">${dispatcherOn ? 'Live & Automating' : 'Killed (Manual Mode)'}</div></div>
          <div class="switch ${dispatcherOn ? 'checked' : ''}"></div>
        </div>
        <div class="toggle-card ${offGridOn ? 'on-purple' : ''}" data-toggle="off_grid_idle_enable">
          <div><div class="ctrl-title">Off-Grid Idle Mode</div><div class="ctrl-sub">${offGridOn ? 'Armed (0W Grid Import)' : 'Disabled (On-Grid Buffer)'}</div></div>
          <div class="switch ${offGridOn ? 'checked' : ''}"></div>
        </div>
        ${hasPeakTopup ? `<div class="toggle-card ${peakTopupOn ? 'on-amber' : ''}" data-toggle="peak_arbitrage_topup" data-tip="Allows just-in-time daytime charging at peak import rates before Agile export spikes exceeding ${peakTriggerP.toFixed(1)}p/kWh."><div><div class="ctrl-title">Peak Arbitrage Top-Up</div><div class="ctrl-sub">${peakTopupOn ? `Armed (≥ ${peakTriggerP.toFixed(1)}p spike)` : `Off-Peak Only (≥ ${peakTriggerP.toFixed(1)}p)`}</div></div><div class="switch ${peakTopupOn ? 'checked' : ''}"></div></div>` : ''}
        ${hasHpQuarantine ? `<div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine" data-tip="Reserves predicted heat pump kWh in the battery runway floor so peak grid imports are avoided."><div><div class="ctrl-title">HP Battery Quarantine</div><div class="ctrl-sub">${quarantineOn ? 'Reserving HP Runway' : 'Disabled'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>` : ''}
        <div class="ctrl-box no-mb">
          <label class="ctrl-label">Active Tariff Strategy</label>
          <select class="ctrl-select" data-select="tariff_strategy">${options.map((opt) => `<option value="${opt}" ${opt === currentStrat ? 'selected' : ''}>${opt}</option>`).join('')}</select>
        </div>
      </div>

      <div class="vm-card">
        <div class="vm-header"><div><div class="vm-title">Victron Inverter & ESS Hardware Override</div><div class="vm-sub">Inverter Mode: <strong>${victronMode}</strong> · Live VE.Bus: <strong>${liveVebusText}</strong> · ESS Min SoC: <strong>${essMinSoc}</strong></div></div></div>
        <div class="vm-grid">
          ${victronModes.map((m) => {
            const isActive = victronMode === m.opt;
            return `<button class="vm-tile ${isActive ? `vm-active ${m.cls}` : ''}" data-victron-mode="${m.opt}"><div class="vm-icon">${m.svg}</div><div class="vm-label">${m.label}</div>${isActive ? '<div class="vm-badge">ACTIVE</div>' : ''}</button>`;
          }).join('')}
        </div>
        <div class="vm-soc-row ${!dispatcherOn ? 'vm-soc-manual' : ''}" data-tip="Writes Victron GX Register 2901 in strict 5% increments (unless grid fails). Pause GridIQ Dispatcher to hold a manual storm-prep reserve.">
          <div class="vm-soc-info">
            <div class="vm-soc-title"><span>Victron ESS Minimum SoC (Reg 2901)</span><span class="vm-soc-pill ${!dispatcherOn ? 'vm-soc-pill-manual' : 'vm-soc-pill-auto'}">${!dispatcherOn ? 'Manual Hold' : 'Auto-Managed'}</span></div>
            <div class="vm-soc-sub">${!dispatcherOn ? 'Dispatcher paused — chosen 5% hardware floor is held until resumed (e.g. storm prep).' : 'Managed automatically every 5 min. Pause Dispatcher to lock a manual 5% floor.'}</div>
          </div>
          <div class="vm-soc-ctrl"><select class="ctrl-select" data-select="ess_min_soc" aria-label="Victron ESS Minimum SoC">${essMinSocOptions.map((opt) => `<option value="${opt}" ${opt === essMinSoc ? 'selected' : ''}>${opt}</option>`).join('')}</select></div>
        </div>
      </div>

      <div class="sec-head">Hardware & Limits</div>
      <div class="sliders-grid-3">
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Battery Size</span><span class="slider-val green" data-fmt="kwh">${battCap.toFixed(0)} kWh</span></div><input type="range" min="10" max="150" step="1" value="${battCap}" data-slider="battery_capacity" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">End-of-Day Min SoC</span><span class="slider-val red" data-fmt="pct">${minSoc.toFixed(0)}%</span></div><input type="range" min="10" max="50" step="1" value="${minSoc}" data-slider="min_target_soc" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Max Charge Rate</span><span class="slider-val amber" data-fmt="kw">${chargeRate.toFixed(1)} kW</span></div><input type="range" min="2" max="25" step="0.5" value="${chargeRate}" data-slider="max_charge_rate" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Free Energy Import Cap</span><span class="slider-val cyan" data-fmt="cap">${freeCap > 0 ? `${freeCap.toFixed(1)} kWh` : 'Uncapped'}</span></div><input type="range" min="0" max="50" step="0.5" value="${freeCap}" data-slider="free_energy_cap" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Idle Export Buffer</span><span class="slider-val blue" data-fmt="w">${idleBuf.toFixed(0)} W</span></div><input type="range" min="0" max="500" step="10" value="${idleBuf}" data-slider="idle_export_buffer" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Solar Forecast Derate</span><span class="slider-val amber" data-fmt="pct">${solarDerate.toFixed(0)}%</span></div><input type="range" min="50" max="100" step="5" value="${solarDerate}" data-slider="solar_derate" /></div>
      </div>

      <div class="sec-head">Tariffs & Market</div>
      <div class="sliders-grid-3">
        ${this._renderPenceStepper({ key: 'peak_buy_price', label: 'Peak Buy Price', valueGbp: peakBuy, colorClass: 'red', unit: '/kWh', maxP: 150, stepBtn: 0.1 })}
        ${this._renderPenceStepper({ key: 'offpeak_buy_price', label: 'Off-Peak Buy Price', valueGbp: offpeakBuy, colorClass: 'blue', unit: '/kWh', maxP: 50, stepBtn: 0.1 })}
        ${this._renderPenceStepper({ key: 'flat_export_price', label: 'Flat Export Rebate', valueGbp: flatExp, colorClass: 'amber', unit: '/kWh', maxP: 100, stepBtn: 0.5 })}
        ${this._renderPenceStepper({ key: 'standing_charge', label: 'Standing Charge', valueGbp: standing, colorClass: '', unit: '/d', maxP: 200, stepBtn: 0.5 })}
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Minimum Profit Margin</span><span class="slider-val purple" data-fmt="pct">${arbMargin.toFixed(0)}%</span></div><input type="range" min="0" max="50" step="1" value="${arbMargin}" data-slider="arbitrage_margin" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Round-Trip Efficiency</span><span class="slider-val green" data-fmt="eff">${(rte * 100).toFixed(0)}% (${rte.toFixed(2)})</span></div><input type="range" min="0.5" max="1.0" step="0.01" value="${rte}" data-slider="round_trip_efficiency" /></div>
      </div>

      <div class="sec-head">Planner Tuning & Spread Optimizer</div>
      <div class="sliders-grid-3">
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Charge Confidence Bias</span><span class="slider-val teal" data-fmt="raw">${confBias.toFixed(0)}</span></div><input type="range" min="0" max="100" step="5" value="${confBias}" data-slider="confidence_bias" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Optimizer Export Penalty</span><span class="slider-val red" data-fmt="dec">${optExp.toFixed(1)}</span></div><input type="range" min="0" max="20" step="0.5" value="${optExp}" data-slider="opt_weight_export" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Optimizer Min SoC Priority</span><span class="slider-val green" data-fmt="dec">${optSoc.toFixed(1)}</span></div><input type="range" min="0" max="20" step="0.5" value="${optSoc}" data-slider="opt_weight_soc" /></div>
      </div>

      <div class="sec-head">System Actions</div>
      <div class="actions-row-5">
        ${systemActions.map((a) => `<button class="act-btn" data-btn-key="${a.btnKey}" data-svc="${a.svc}" data-label="${a.label}" data-tip="${a.tip}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${a.label}</span></button>`).join('')}
      </div>
    `;
  }

  _ensureShell(forceShell = false) {
    const title = this._config.title || 'GridIQ';
    const solcastEnabled = this._isSolcastEnabled();
    if (!solcastEnabled && this._activeTab === 'solar') this._activeTab = 'live';

    const nextKey = `${title}|${solcastEnabled ? 1 : 0}`;
    if (forceShell || this._shellKey !== nextKey || !this.shadowRoot.querySelector('.card-body')) {
      this._shellKey = nextKey;
      this.shadowRoot.innerHTML = `
        <style>${this._sharedStyles()}</style>
        <div class="card">
          <div class="header">
            <div class="brand"><div class="brand-badge">IQ</div><span>${title}</span></div>
            <div class="tabs">
              <button class="tab-btn" data-tab="live">Live</button>
              <button class="tab-btn" data-tab="agenda">Agenda</button>
              <button class="tab-btn" data-tab="rates">Rates</button>
              ${solcastEnabled ? '<button class="tab-btn" data-tab="solar">Solar</button>' : ''}
              <button class="tab-btn" data-tab="controls">Controls</button>
            </div>
          </div>
          <div class="card-body"></div>
        </div>
      `;
      this._bindShellPointerGuard();
      this.shadowRoot.querySelectorAll('[data-tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          if (this._activeTab === btn.dataset.tab) return;
          this._activeTab = btn.dataset.tab;
          this._lastWatchedSig = '';
          this._lastLiveFastSig = '';
          this._render();
        });
      });
    }

    this.shadowRoot.querySelectorAll('[data-tab]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.tab === this._activeTab);
    });
  }

  _render(forceShell = false) {
    if (!this.shadowRoot) return;
    this._ensureShell(forceShell);

    const bodyEl = this.shadowRoot.querySelector('.card-body');
    if (!bodyEl) return;

    let bodyHtml = '';
    if (this._activeTab === 'live') bodyHtml = this._renderLiveTab();
    else if (this._activeTab === 'agenda') bodyHtml = this._renderAgendaTab();
    else if (this._activeTab === 'rates') bodyHtml = this._renderRatesTab();
    else if (this._activeTab === 'solar') bodyHtml = this._renderSolarTab();
    else bodyHtml = this._renderControlsTab();

    bodyEl.innerHTML = bodyHtml;

    if (this._activeTab === 'live' && this._pendingShimmerRates) {
      this._syncSpinnerRate(bodyEl.querySelector('[data-live="solar-spinner"]'), this._pendingShimmerRates.solar);
      this._syncSpinnerRate(bodyEl.querySelector('[data-live="demand-spinner"]'), this._pendingShimmerRates.demand);
    }

    this._bindBodyEvents(bodyEl);
  }

  _bindBodyEvents(bodyEl) {
    bodyEl.querySelectorAll('[data-nav]').forEach((el) => el.addEventListener('click', () => {
      this._activeTab = el.dataset.nav;
      this._lastWatchedSig = '';
      this._lastLiveFastSig = '';
      this._render();
    }));
    bodyEl.querySelectorAll('[data-action="toggle-dispatcher"]').forEach((el) => el.addEventListener('click', () => this._toggleEntity('dispatcher_enable')));
    bodyEl.querySelectorAll('[data-horizon]').forEach((btn) => btn.addEventListener('click', () => { this._agendaHorizon = btn.dataset.horizon; this._lastWatchedSig = ''; this._render(); }));
    bodyEl.querySelectorAll('[data-track]').forEach((btn) => btn.addEventListener('click', () => { this._agendaTrack = btn.dataset.track; this._lastWatchedSig = ''; this._render(); }));
    bodyEl.querySelectorAll('[data-rates-mode]').forEach((btn) => btn.addEventListener('click', () => { this._ratesMode = btn.dataset.ratesMode; this._lastWatchedSig = ''; this._render(); }));
    bodyEl.querySelectorAll('[data-rates-horizon]').forEach((btn) => btn.addEventListener('click', () => { this._ratesHorizon = btn.dataset.ratesHorizon; this._lastWatchedSig = ''; this._render(); }));
    bodyEl.querySelectorAll('[data-rates-filter]').forEach((btn) => btn.addEventListener('click', () => { this._ratesFilter = btn.dataset.ratesFilter; this._lastWatchedSig = ''; this._render(); }));
    bodyEl.querySelectorAll('[data-victron-mode]').forEach((btn) => btn.addEventListener('click', () => this._setSelect('victron_mode', btn.dataset.victronMode)));
    this._bindCommonEvents(bodyEl);
  }
}

// =============================================================================
// 2. STANDALONE SISTER CARD: custom:gridiq-thermal-card
// =============================================================================
class GridIQThermalCard extends GridIQBaseElement {
  constructor() {
    super();
    this._thermalSubTab = 'overview';
    this._actualOutdoorPts = [];
    this._thermalHistLastFetchMs = 0;
    this._thermalHistFetching = false;
  }

  static getStubConfig() {
    return { title: 'GridIQ Thermal' };
  }

  setConfig(config) {
    this._userYamlEntities = config.entities || {};
    this._userYamlRooms = Array.isArray(config.rooms) ? config.rooms : null;
    this._config = {
      ...GRIDIQ_DEFAULTS,
      title: 'GridIQ Thermal',
      ...config,
      entities: { ...GRIDIQ_DEFAULTS.entities, ...this._userYamlEntities },
      rooms: this._userYamlRooms !== null ? this._userYamlRooms : [...GRIDIQ_DEFAULTS.rooms],
    };
    this._wsLoaded = false;
    this._wsRetries = 0;
    this._wsError = null;
    this._thermalHistLastFetchMs = 0;
    this._lastWatchedSig = '';
    this._shellKey = '';
    this._render(true);
  }

  set hass(hass) {
    this._hass = hass;
    this._fetchIntegrationConfig();
    this._fetchThermalHistory();
    this._handleHassRender();
  }

  _handleHassRender() {
    if (!this._hass) return;
    if (this._isSliding || this._isEditingInput() || this._isPointerDown) {
      this._pendingHassRender = true;
      return;
    }

    const keys = this._thermalSubTab === 'overview'
      ? [
          'indoor_temp', 'outdoor_temp', 'active_target_temp', 'heat_pump_power',
          'home_htc', 'design_htc', 'home_tau', 'solar_gain_coeff', 'solar_calibrator_status',
          'predicted_hp', 'hp_offpeak_usage', 'hp_peak_usage', 'dhw_result', 'dhw_cylinder_temp',
          'mpc_master_switch', 'decay_cal_armed', 'cal_test_active',
        ]
      : [
          'mpc_master_switch', 'hp_quarantine', 'dhw_auto_schedule', 'solar_cal_armed',
          'hp_room_mod', 'eddi_boost_target', 'target_temp_offpeak', 'target_temp_day',
          'target_temp_cooling', 'hp_heating_curve', 'hp_summer_cutoff', 'hp_max_output',
          'dhw_setpoint', 'dhw_volume', 'solar_cal_alpha', 'tau_history', 'solar_gain_history',
        ];
    const roomIds = this._thermalSubTab === 'overview' ? (this._config.rooms || []).map((r) => r.entity) : [];
    const minuteBucket = this._thermalSubTab === 'overview' ? Math.floor(Date.now() / 60000) : 0;
    const sig = `${this._thermalSubTab}||m:${minuteBucket}||${this._computeWatchedSignature(keys, roomIds)}`;

    if (sig !== this._lastWatchedSig) {
      this._lastWatchedSig = sig;
      this._render();
    }
  }

  getCardSize() { return 7; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  async _fetchThermalHistory(force = false) {
    if (!this._hass || this._wsLoading) return;
    if (!force && this._thermalHistFetching) return;
    const outEid = this._config.entities.outdoor_temp;
    if (!outEid) return;

    const now = new Date();
    const nowMs = now.getTime();
    if (!force && this._thermalHistLastFetchMs && nowMs - this._thermalHistLastFetchMs < 60000) return;

    this._thermalHistFetching = true;
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0);
    const startMs = startOfDay.getTime();

    try {
      const res = await this._hass.callWS({
        type: 'history/history_during_period',
        start_time: startOfDay.toISOString(),
        end_time: now.toISOString(),
        entity_ids: [outEid],
        minimal_response: true,
        no_attributes: true,
      });

      if (res && Array.isArray(res[outEid])) {
        const pts = [];
        res[outEid].forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          const val = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) pts.push([Math.max(startMs, rawTs), val]);
        });
        this._actualOutdoorPts = pts;
      }

      this._thermalHistLastFetchMs = Date.now();
      this._thermalHistFetching = false;
      if (this._thermalSubTab === 'overview' && !this._isSliding && !this._isPointerDown) {
        this._lastWatchedSig = '';
        this._handleHassRender();
      }
    } catch (e) {
      this._thermalHistFetching = false;
    }
  }

  _buildThermalChartsSvg() {
    const hourlyData = this._attr('predicted_hp', 'hourly_data', []) || [];
    const now = new Date();
    const nowMs = now.getTime();
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0).getTime();
    const endOfDay = startOfDay + 24 * 3600 * 1000;

    const liveIndoor = this._num('indoor_temp', 21.0);
    const hasLiveOutdoor = Boolean(this._st('outdoor_temp') && this._st('outdoor_temp').state !== 'unknown' && this._st('outdoor_temp').state !== 'unavailable');
    const liveOutdoor = this._num('outdoor_temp', 10.0);

    const rowsByHour = new Array(24).fill(null);
    hourlyData.forEach((r) => {
      if (!r || !r.datetime) return;
      const ts = new Date(r.datetime).getTime();
      if (!Number.isFinite(ts) || ts < startOfDay || ts >= endOfDay) return;
      rowsByHour[new Date(ts).getHours()] = { ...r, ts };
    });

    const todayRows = rowsByHour.filter(Boolean);
    const actualOutSeries = [...this._actualOutdoorPts];
    if (hasLiveOutdoor) actualOutSeries.push([nowMs, liveOutdoor]);
    if (!todayRows.length && !actualOutSeries.length) return `<div class="chart-card"><div class="empty-row">Awaiting heat pump forecast data...</div></div>`;

    let minTemp = Math.min(0, liveIndoor, hasLiveOutdoor ? liveOutdoor : 0);
    let maxTemp = Math.max(40, liveIndoor + 2);
    todayRows.forEach((r) => {
      if (Number.isFinite(Number(r.temp_out))) minTemp = Math.min(minTemp, Number(r.temp_out));
      if (Number.isFinite(Number(r.simulated_t_in))) { minTemp = Math.min(minTemp, Number(r.simulated_t_in)); maxTemp = Math.max(maxTemp, Number(r.simulated_t_in)); }
      if (Number.isFinite(Number(r.target_flow))) maxTemp = Math.max(maxTemp, Number(r.target_flow));
    });
    actualOutSeries.forEach((pt) => { minTemp = Math.min(minTemp, pt[1]); maxTemp = Math.max(maxTemp, pt[1]); });
    minTemp = Math.floor(minTemp / 5) * 5;
    maxTemp = Math.ceil(maxTemp / 5) * 5;

    const W = 500, H1 = 190, padL = 34, padR = 16, padT = 14, padB = 24;
    const plotW = W - padL - padR, plotH1 = H1 - padT - padB;
    const xForTs = (ts) => padL + Math.max(0, Math.min(1, (ts - startOfDay) / (endOfDay - startOfDay))) * plotW;
    const yForTemp = (t) => padT + (1 - (t - minTemp) / Math.max(1, maxTemp - minTemp)) * plotH1;

    const tempGridSvg = [0, 1, 2, 3].map((i) => {
      const t = minTemp + ((maxTemp - minTemp) * i) / 3, y = yForTemp(t).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="end">${t.toFixed(0)}°</text>`;
    }).join('');

    const dayTicksA = [0, 4, 8, 12, 16, 20, 24].map((hr) => {
      const x = xForTs(startOfDay + hr * 3600 * 1000).toFixed(1);
      return `<text x="${x}" y="${H1 - 6}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="middle">${hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`}</text>`;
    }).join('');

    const buildContiguousPolylines = (extractor, stroke, width, dash = '', opacity = '1') => {
      const segs = []; let cur = [];
      for (let h = 0; h < 24; h++) {
        const r = rowsByHour[h], val = r ? extractor(r) : null;
        if (val !== null && Number.isFinite(val)) cur.push(`${xForTs(r.ts).toFixed(1)},${yForTemp(val).toFixed(1)}`);
        else if (cur.length) { segs.push(cur); cur = []; }
      }
      if (cur.length) segs.push(cur);
      return segs.map((seg) => {
        if (seg.length === 1) { const [cx, cy] = seg[0].split(','); return `<circle cx="${cx}" cy="${cy}" r="2.2" fill="${stroke}" opacity="${opacity}" />`; }
        return `<polyline points="${seg.join(' ')}" fill="none" stroke="${stroke}" stroke-width="${width}"${dash ? ` stroke-dasharray="${dash}"` : ''} opacity="${opacity}" stroke-linejoin="round" />`;
      }).join('');
    };

    const flowLineSvg = buildContiguousPolylines((r) => Number(r.target_flow), '#E91E63', '1.6', '3 2', '0.85');
    const predOutLineSvg = buildContiguousPolylines((r) => Number(r.temp_out), '#42A5F5', '1.8', '4 3', '0.92');
    const simInLineSvg = buildContiguousPolylines((r) => Number(r.simulated_t_in), '#FFC107', '2.4');
    const actualOutLineSvg = actualOutSeries.length > 1 ? `<polyline points="${actualOutSeries.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForTemp(pt[1]).toFixed(1)}`).join(' ')}" fill="none" stroke="#00E5FF" stroke-width="2.2" stroke-linejoin="round" />` : '';

    const nowX = xForTs(nowMs).toFixed(1);
    const chartASvg = `
      <div class="chart-card">
        <div class="chart-header">
          <span class="chart-title">Daily Thermal Stability & Flow Curve</span>
          <div class="chart-legend">
            <span class="leg"><i style="background:#00E676"></i>Live In (${liveIndoor.toFixed(1)}°)</span>
            <span class="leg"><i style="background:#FFC107"></i>Sim In</span>
            <span class="leg"><i style="background:#E91E63"></i>Flow Target</span>
            <span class="leg" style="color:#42A5F5"><i class="leg-dash"></i>Pred Out</span>
            <span class="leg"><i style="background:#00E5FF"></i>Actual Out${hasLiveOutdoor ? ` (${liveOutdoor.toFixed(1)}°)` : ''}</span>
          </div>
        </div>
        <svg viewBox="0 0 ${W} ${H1}" class="traj-svg">
          ${tempGridSvg}<line x1="${nowX}" y1="${padT}" x2="${nowX}" y2="${padT + plotH1}" stroke="rgba(255, 214, 0, 0.45)" stroke-width="1.2" stroke-dasharray="2 2" />
          ${flowLineSvg}${predOutLineSvg}${actualOutLineSvg}${simInLineSvg}
          ${hasLiveOutdoor ? `<circle cx="${nowX}" cy="${yForTemp(liveOutdoor).toFixed(1)}" r="3.6" fill="#00E5FF" stroke="#111318" stroke-width="1.5" />` : ''}
          <circle cx="${nowX}" cy="${yForTemp(liveIndoor).toFixed(1)}" r="4.5" fill="#00E676" stroke="#111318" stroke-width="1.6" />${dayTicksA}
        </svg>
      </div>
    `;

    const H2 = 165, padR2 = 34, plotW2 = W - padL - padR2, plotH2 = H2 - padT - padB, slotW = plotW2 / 24;
    let maxKwh = 1.0;
    todayRows.forEach((r) => { maxKwh = Math.max(maxKwh, Number(r.elec_demand_kwh || 0)); });
    maxKwh = Math.ceil(maxKwh * 10) / 10;

    const yForKwh = (v) => padT + (1 - Math.max(0, Math.min(maxKwh, v)) / maxKwh) * plotH2;
    const yForCop = (c) => padT + (1 - Math.max(0, Math.min(8.0, c)) / 8.0) * plotH2;

    const loadGridSvg = [0, maxKwh / 2, maxKwh].map((v) => {
      const y = yForKwh(v).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR2}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="end">${v.toFixed(1)}</text>`;
    }).join('');
    const copAxisSvg = [0, 4, 8].map((c) => `<text x="${W - padR2 + 5}" y="${(yForCop(c) + 3.5).toFixed(1)}" fill="rgba(139, 195, 74, 0.8)" font-size="9.5" text-anchor="start">${c}x</text>`).join('');

    const barsSvg = [], copSegs = []; let curCopSeg = [];
    for (let h = 0; h < 24; h++) {
      const r = rowsByHour[h], cx = padL + (h + 0.5) * slotW, bw = Math.max(5, slotW * 0.62);
      if (r) {
        const kwh = Number(r.elec_demand_kwh || 0), eff = Number(r.efficiency || 0), mode = String(r.operating_mode || 'standby');
        if (kwh > 0.005) {
          const y = yForKwh(kwh), bh = padT + plotH2 - y;
          const fill = mode === 'heating' ? 'rgba(255, 112, 67, 0.72)' : mode === 'cooling' ? 'rgba(41, 182, 246, 0.72)' : 'rgba(255, 255, 255, 0.18)';
          barsSvg.push(`<rect x="${(cx - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2.5" fill="${fill}"><title>${String(h).padStart(2, '0')}:00 — ${kwh.toFixed(2)} kWh${eff > 0.5 ? ` (COP ${eff.toFixed(1)})` : ''}</title></rect>`);
        }
        if (eff > 0.5) curCopSeg.push(`${cx.toFixed(1)},${yForCop(eff).toFixed(1)}`);
        else if (curCopSeg.length) { copSegs.push(curCopSeg); curCopSeg = []; }
      } else if (curCopSeg.length) { copSegs.push(curCopSeg); curCopSeg = []; }
    }
    if (curCopSeg.length) copSegs.push(curCopSeg);

    const copLineSvg = copSegs.map((seg) => {
      if (seg.length === 1) { const [px, py] = seg[0].split(','); return `<circle cx="${px}" cy="${py}" r="2.2" fill="#8BC34A" />`; }
      return `<polyline points="${seg.join(' ')}" fill="none" stroke="#8BC34A" stroke-width="2" stroke-linejoin="round" />`;
    }).join('');

    const dayTicksB = [0, 4, 8, 12, 16, 20, 24].map((hr) => `<text x="${(padL + (hr / 24) * plotW2).toFixed(1)}" y="${H2 - 6}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="middle">${hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`}</text>`).join('');
    const nowX2 = (padL + Math.max(0, Math.min(1, (nowMs - startOfDay) / (endOfDay - startOfDay))) * plotW2).toFixed(1);

    return `${chartASvg}<div class="chart-card"><div class="chart-header"><span class="chart-title">Predicted Heat Pump Electrical Demand (kWh) & COP</span><div class="chart-legend"><span class="leg"><i style="background:#FF7043"></i>Heating</span><span class="leg"><i style="background:#29B6F6"></i>Cooling</span><span class="leg"><i style="background:#8BC34A"></i>COP / EER</span></div></div><svg viewBox="0 0 ${W} ${H2}" class="pace-svg">${loadGridSvg}${copAxisSvg}<line x1="${nowX2}" y1="${padT}" x2="${nowX2}" y2="${padT + plotH2}" stroke="rgba(255, 214, 0, 0.45)" stroke-width="1.2" stroke-dasharray="2 2" />${barsSvg.join('')}${copLineSvg}${dayTicksB}</svg></div>`;
  }

  _renderOverviewTab() {
    const indoorAvg = this._num('indoor_temp', 21.0), outdoorTemp = this._num('outdoor_temp', 10.0);
    const activeTarget = this._num('active_target_temp', 21.0), activeMode = this._attr('active_target_temp', 'active_mode', 'Standard Rate');
    const hpKw = this._readKw('heat_pump_power');
    const htc = this._num('home_htc', 352), designHtc = this._num('design_htc', 350);
    const tau = this._st('home_tau') ? this._num('home_tau', 94) : Number((this._wsMeta && this._wsMeta.home_tau) || 94);
    const solarGain = this._num('solar_gain_coeff', 330), calStatus = this._str('solar_calibrator_status', 'Idle');

    const predTotalKwh = this._num('predicted_hp', 0);
    const predOffpeak = this._attr('predicted_hp', 'today_offpeak_kwh', this._num('hp_offpeak_usage', 0));
    const predPeak = this._attr('predicted_hp', 'today_peak_kwh', this._num('hp_peak_usage', 0));

    const dhwCost = this._str('dhw_result', '—'), dhwStrat = this._attr('dhw_result', 'winning_strategy', 'Pending');
    const dhwTime = this._attr('dhw_result', 'target_start_time', ''), dhwCylTemp = this._num('dhw_cylinder_temp', 0);

    const mpcOn = this._isOn('mpc_master_switch'), decayArmed = this._isOn('decay_cal_armed');
    const testActive = this._st('cal_test_active') ? this._isOn('cal_test_active') : Boolean(this._wsMeta && this._wsMeta.cal_test_active);

    const tAlerts = [];
    if (testActive) tAlerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Thermal Calibration Test Currently Active</div><div class="alert-sub">Automated envelope identification is running and will complete at sunrise.</div></div></div>`);
    else if (decayArmed) tAlerts.push(`<div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Decay Test Armed for Sunset</div><div class="alert-sub">Heat pump will automatically pause at sunset to measure house Time Constant (Tau).</div></div></div>`);
    if (this._st('mpc_master_switch') && !mpcOn) tAlerts.push(`<div class="alert alert-red" data-toggle="mpc_master_switch"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">MPC AI Flow Control Disabled</div><div class="alert-sub">Heat pump weather compensation override is in auto mode. Click to enable MPC.</div></div></div>`);

    const roomPills = (this._config.rooms || []).map((rm) => {
      const s = this._hass && this._hass.states[rm.entity];
      if (!s || s.state === 'unknown' || s.state === 'unavailable') return '';
      const val = parseFloat(s.state);
      if (!Number.isFinite(val)) return '';
      const diff = val - activeTarget;
      return `<div class="rm-pill ${diff <= -0.7 ? 'rm-cool' : diff >= 0.7 ? 'rm-warm' : ''}"><span>${rm.name}</span><strong>${val.toFixed(1)}°</strong></div>`;
    }).filter(Boolean).join('');

    const tempDiff = indoorAvg - activeTarget;
    return `
      ${tAlerts.length ? `<div class="alerts-stack">${tAlerts.join('')}</div>` : ''}
      <div class="live-layout">
        <div class="live-left">
          <div class="hero-card">
            <div class="hero-top">
              <div><div class="hero-eyebrow">INDOOR THERMAL MASS (T_IN)</div><div class="hero-soc">${indoorAvg.toFixed(1)}°C <span class="hero-kwh">/ Target ${activeTarget.toFixed(1)}°C</span></div></div>
              <div class="hero-pills">
                <span class="var-pill ${Math.abs(tempDiff) <= 0.4 ? 'var-ahead' : 'var-neutral'}">${tempDiff > 0 ? '+' : ''}${tempDiff.toFixed(1)}°C vs Target</span>
                <div class="status-pill ${hpKw > 0.08 ? 'pill-amber' : 'pill-green'}"><span class="pill-pulse"></span>${hpKw > 0.08 ? `Running · ${hpKw.toFixed(2)} kW` : 'Standby'}</div>
              </div>
            </div>
            <div class="hero-footer" style="margin-top:12px;"><span>Mode: <strong>${activeMode}</strong></span><span>Outdoor: <strong>${outdoorTemp.toFixed(1)}°C</strong></span></div>
          </div>
          <div class="stats-grid">
            <div class="stat-tile" data-tip="Predicted electrical energy required by the heat pump today across off-peak and peak windows."><div class="stat-label">TODAY HP FORECAST</div><div class="stat-val amber">${predTotalKwh.toFixed(1)} kWh</div><div class="stat-sub">Off-Peak <strong>${Number(predOffpeak).toFixed(1)}</strong> · Peak <strong>${Number(predPeak).toFixed(1)} kWh</strong></div></div>
            <div class="stat-tile" data-tip="Cheapest daily domestic hot water heating slot chosen by GridIQ DHW Optimizer."><div class="stat-label">DHW OPTIMIZER</div><div class="stat-val blue">${dhwCost}</div><div class="stat-sub">${dhwStrat.replace(' (Night Tariff)', '').replace(' (Day / Battery)', '')}${dhwTime ? ` @ ${dhwTime.slice(0, 5)}` : ''}${dhwCylTemp > 0 ? ` (${dhwCylTemp.toFixed(0)}°C)` : ''}</div></div>
            <div class="stat-tile" data-tip="Measured Heat Transfer Coefficient (W/K) and building Time Constant (Tau)."><div class="stat-label">ENVELOPE LOSS & TAU</div><div class="stat-val purple">${htc.toFixed(0)} W/K</div><div class="stat-sub">Design: ${designHtc.toFixed(0)} W/K · Tau: <strong>${tau.toFixed(0)}h</strong></div></div>
            <div class="stat-tile" data-tip="Calibrated passive solar heat gain coefficient (Watts per kW of PV generation)."><div class="stat-label">PASSIVE SOLAR GAIN</div><div class="stat-val green">${solarGain.toFixed(0)} W/kW</div><div class="stat-sub">Calibrator: <strong>${calStatus}</strong></div></div>
          </div>
          ${roomPills ? `<div class="room-strip">${roomPills}</div>` : ''}
        </div>
        <div class="live-right">${this._buildThermalChartsSvg()}</div>
      </div>
    `;
  }

  _renderTuningTab() {
    const mpcOn = this._isOn('mpc_master_switch'), quarantineOn = this._isOn('hp_quarantine');
    const dhwAutoOn = this._isOn('dhw_auto_schedule'), solarCalArmed = this._isOn('solar_cal_armed');
    const roomMod = this._str('hp_room_mod', 'Active'), modOpts = (this._st('hp_room_mod')?.attributes?.options) || ['Active', 'Expanded', 'Inactive'];
    const eddiTarget = this._str('eddi_boost_target', 'Heater 1'), eddiOpts = (this._st('eddi_boost_target')?.attributes?.options) || ['Heater 1', 'Heater 2'];

    const tOffpeak = this._num('target_temp_offpeak', 21.5), tDay = this._num('target_temp_day', 21.0), tCool = this._num('target_temp_cooling', 23.0);
    const curve = this._num('hp_heating_curve', 0.4), cutoff = this._num('hp_summer_cutoff', 17.0), maxOut = this._num('hp_max_output', 7.0);
    const dhwSet = this._num('dhw_setpoint', 50.0), dhwVol = this._num('dhw_volume', 300), calAlpha = this._num('solar_cal_alpha', 0.5);

    const tauRuns = (this._attr('tau_history', 'runs', null) || (this._wsMeta && this._wsMeta.tau_runs) || []).slice(-4).reverse();
    const solarRuns = (this._attr('solar_gain_history', 'runs', null) || (this._wsMeta && this._wsMeta.solar_gain_runs) || []).slice(-4).reverse();

    const thermalActions = [
      { btnKey: 'btn_predict_hp', svc: 'pyscript.predict_heatpump_load', label: 'Predict HP', color: '#FF7043', tip: 'Re-runs the 24-hour thermal envelope & weather forecast heat pump demand model.', svg: '<svg viewBox="0 0 24 24"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>' },
      { btnKey: 'btn_optimize_dhw', svc: 'pyscript.run_dhw_cost_simulation', label: 'Optimize DHW', color: '#29B6F6', tip: 'Calculates the cheapest time and source (Heat Pump vs Eddi) to heat the hot water cylinder.', svg: '<svg viewBox="0 0 24 24"><path d="M12 2c-5.33 4.55-8 8.48-8 11.8 0 4.98 3.8 8.2 8 8.2s8-3.22 8-8.2c0-3.32-2.67-7.25-8-11.8z"/></svg>' },
      { btnKey: 'btn_boost_dhw', svc: 'pyscript.trigger_hot_water_boost', label: 'Boost DHW', color: '#FF5252', tip: 'Forces the heat pump to divert immediately to heat the DHW cylinder to setpoint.', svg: '<svg viewBox="0 0 24 24"><path d="M13.5 5.5c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zM9.8 8.9L7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.1-2 .6-3C14.8 12 16.8 13 19 13v-2c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1L6 8.3V13h2V9.6l1.8-.7"/></svg>' },
      { btnKey: 'btn_start_decay_test', svc: 'pyscript.start_decay_test', label: 'Decay Test', color: '#42A5F5', tip: 'Arms an overnight passive cooling test at sunset to measure building Time Constant (Tau).', svg: '<svg viewBox="0 0 24 24"><path d="M22 11h-4.17l3.24-3.24-1.41-1.42L15 11h-2V9l4.66-4.66-1.42-1.41L13 6.17V2h-2v4.17L7.76 2.93 6.34 4.34 11 9v2H9L4.34 6.34 2.93 7.76 6.17 11H2v2h4.17l-3.24 3.24 1.41 1.42L9 13h2v2l-4.66 4.66 1.42 1.41L11 17.83V22h2v-4.17l3.24 3.24 1.42-1.41L13 15v-2h2l4.66 4.66 1.41-1.42L17.83 13H22z"/></svg>' },
      { btnKey: 'btn_run_step_test', svc: 'pyscript.run_step_response_test', label: 'Step Test', color: '#CE93D8', tip: 'Forces heating boost to measure house thermal mass response.', svg: '<svg viewBox="0 0 24 24"><path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/></svg>' },
      { btnKey: 'btn_run_emitter_test', svc: 'pyscript.run_emitter_calibration_test', label: 'Emitter Test', color: '#00E676', tip: 'Holds 35°C flow temperature to calibrate radiator/UFH emitter output (k_emit).', svg: '<svg viewBox="0 0 24 24"><path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-8 14H9V7h2v10zm4 0h-2V7h2v10z"/></svg>' },
    ];

    return `
      <div class="sec-head">Thermal & DHW Master Switches</div>
      <div class="ctrl-grid-3">
        <div class="toggle-card ${mpcOn ? 'on-purple' : ''}" data-toggle="mpc_master_switch"><div><div class="ctrl-title">MPC AI Flow Control</div><div class="ctrl-sub">${mpcOn ? 'Active (Modulating Flow)' : 'Disabled (Auto)'}</div></div><div class="switch ${mpcOn ? 'checked' : ''}"></div></div>
        <div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine"><div><div class="ctrl-title">Battery HP Quarantine</div><div class="ctrl-sub">${quarantineOn ? 'Active (Runway Protected)' : 'Disabled'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>
        <div class="toggle-card ${dhwAutoOn ? 'on-green' : ''}" data-toggle="dhw_auto_schedule"><div><div class="ctrl-title">DHW Auto-Schedule</div><div class="ctrl-sub">${dhwAutoOn ? 'Enabled' : 'Disabled'}</div></div><div class="switch ${dhwAutoOn ? 'checked' : ''}"></div></div>
      </div>

      <div class="sec-head">Target Temperatures & Weather Compensation</div>
      <div class="sliders-grid-3">
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Off-Peak Boost Temp</span><span class="slider-val amber" data-fmt="temp">${tOffpeak.toFixed(1)}°C</span></div><input type="range" min="18" max="24" step="0.5" value="${tOffpeak}" data-slider="target_temp_offpeak" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Standard Day Temp</span><span class="slider-val green" data-fmt="temp">${tDay.toFixed(1)}°C</span></div><input type="range" min="17" max="23" step="0.5" value="${tDay}" data-slider="target_temp_day" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Cooling Target Temp</span><span class="slider-val cyan" data-fmt="temp">${tCool.toFixed(1)}°C</span></div><input type="range" min="20" max="27" step="0.5" value="${tCool}" data-slider="target_temp_cooling" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Heating Curve</span><span class="slider-val purple" data-fmt="eff2">${curve.toFixed(2)}</span></div><input type="range" min="0.1" max="1.2" step="0.05" value="${curve}" data-slider="hp_heating_curve" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Summer Cutoff (OT)</span><span class="slider-val amber" data-fmt="temp">${cutoff.toFixed(1)}°C</span></div><input type="range" min="12" max="22" step="0.5" value="${cutoff}" data-slider="hp_summer_cutoff" /></div>
        <div class="ctrl-box"><label class="ctrl-label">Room Temp Modulation</label><select class="ctrl-select" data-select="hp_room_mod">${modOpts.map((o) => `<option value="${o}" ${o === roomMod ? 'selected' : ''}>${o}</option>`).join('')}</select></div>
      </div>

      <div class="sec-head">DHW Cylinder & Solar Gain Calibration</div>
      <div class="sliders-grid-3">
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">DHW Target Setpoint</span><span class="slider-val red" data-fmt="temp">${dhwSet.toFixed(0)}°C</span></div><input type="range" min="40" max="60" step="1" value="${dhwSet}" data-slider="dhw_setpoint" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Cylinder Volume</span><span class="slider-val blue" data-fmt="liters">${dhwVol.toFixed(0)} L</span></div><input type="range" min="150" max="500" step="10" value="${dhwVol}" data-slider="dhw_volume" /></div>
        <div class="ctrl-box"><label class="ctrl-label">Eddi Boost Element</label><select class="ctrl-select" data-select="eddi_boost_target">${eddiOpts.map((o) => `<option value="${o}" ${o === eddiTarget ? 'selected' : ''}>${o}</option>`).join('')}</select></div>
        <div class="toggle-card ${solarCalArmed ? 'on-green' : ''}" data-toggle="solar_cal_armed"><div><div class="ctrl-title">Solar Gain Calibrator</div><div class="ctrl-sub">${solarCalArmed ? 'Armed (Hourly)' : 'Disarmed'}</div></div><div class="switch ${solarCalArmed ? 'checked' : ''}"></div></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Solar Lag Filter (Alpha)</span><span class="slider-val teal" data-fmt="eff2">${calAlpha.toFixed(2)}</span></div><input type="range" min="0.05" max="1.0" step="0.05" value="${calAlpha}" data-slider="solar_cal_alpha" /></div>
        <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">HP Thermal Capacity</span><span class="slider-val amber" data-fmt="kw">${maxOut.toFixed(1)} kW</span></div><input type="range" min="3" max="16" step="0.5" value="${maxOut}" data-slider="hp_max_output" /></div>
      </div>

      <div class="sec-head">Thermal & Calibration Actions</div>
      <div class="actions-row-5">
        ${thermalActions.map((a) => `<button class="act-btn" data-btn-key="${a.btnKey}" data-svc="${a.svc}" data-label="${a.label}" data-tip="${a.tip}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${a.label}</span></button>`).join('')}
      </div>

      ${
        tauRuns.length || solarRuns.length
          ? `<div class="sec-head">Recent Calibration Runs</div>
             <div class="ctrl-grid-3">
               ${tauRuns.length ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Decay Date</th><th>Dur</th><th>In ΔT</th><th>Out</th><th>Tau</th></tr></thead><tbody>${tauRuns.map((r) => `<tr><td class="mono">${r.date || '—'}</td><td>${r.duration_hrs}h</td><td>${r.start_in}→${r.end_in}°</td><td>${r.avg_out}°</td><td><strong>${r.tau}h</strong></td></tr>`).join('')}</tbody></table></div>` : ''}
               ${solarRuns.length ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Solar Date</th><th>PV</th><th>Gain</th><th>Gamma</th></tr></thead><tbody>${solarRuns.map((r) => `<tr><td class="mono">${r.date || ''} ${r.time || ''}</td><td>${r.actual_pv_kw}kW</td><td>${r.calculated_solar_gain_w}W</td><td><strong>${r.measured_gamma}</strong></td></tr>`).join('')}</tbody></table></div>` : ''}
             </div>`
          : ''
      }
    `;
  }

  _ensureShell(forceShell = false) {
    const title = this._config.title || 'GridIQ Thermal';
    if (forceShell || this._shellKey !== title || !this.shadowRoot.querySelector('.card-body')) {
      this._shellKey = title;
      this.shadowRoot.innerHTML = `
        <style>${this._sharedStyles()}</style>
        <div class="card">
          <div class="header">
            <div class="brand"><div class="brand-badge brand-badge-thermal">IQ</div><span>${title}</span></div>
            <div class="tabs">
              <button class="tab-btn" data-thermal-sub="overview">Overview</button>
              <button class="tab-btn" data-thermal-sub="tuning">Tuning & Calibration</button>
            </div>
          </div>
          <div class="card-body"></div>
        </div>
      `;
      this._bindShellPointerGuard();
      this.shadowRoot.querySelectorAll('[data-thermal-sub]').forEach((btn) => {
        btn.addEventListener('click', () => {
          if (this._thermalSubTab === btn.dataset.thermalSub) return;
          this._thermalSubTab = btn.dataset.thermalSub;
          this._lastWatchedSig = '';
          this._render();
        });
      });
    }

    this.shadowRoot.querySelectorAll('[data-thermal-sub]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.thermalSub === this._thermalSubTab);
    });
  }

  _render(forceShell = false) {
    if (!this.shadowRoot) return;
    this._ensureShell(forceShell);

    const bodyEl = this.shadowRoot.querySelector('.card-body');
    if (!bodyEl) return;

    bodyEl.innerHTML = this._thermalSubTab === 'overview' ? this._renderOverviewTab() : this._renderTuningTab();
    this._bindCommonEvents(bodyEl);
  }
}

if (!customElements.get('gridiq-card')) customElements.define('gridiq-card', GridIQCard);
if (!customElements.get('gridiq-thermal-card')) customElements.define('gridiq-thermal-card', GridIQThermalCard);

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === 'gridiq-card')) {
  window.customCards.push(
    { type: 'gridiq-card', name: 'GridIQ Energy Controller', description: 'Whole-home battery, solar, grid, and dynamic tariff controller.', preview: true },
    { type: 'gridiq-thermal-card', name: 'GridIQ Thermal & Heat Pump', description: 'Standalone thermal envelope, heat pump MPC, and DHW optimization card.', preview: true }
  );
}

// =============================================================================
// 3. CUSTOM SIDEBAR & DASHBOARD ICONS (gridiq:logo, gridiq:bolt, gridiq:thermal)
// =============================================================================
const GRIDIQ_CUSTOM_ICONS = {
  logo:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 5.4 7 V 17 H 7.5 V 7 Z ' +
    'M 12.5 7 A 3 3 0 0 0 9.5 10 V 14 A 3 3 0 0 0 12.5 17 H 15.5 A 3 3 0 0 0 16.1 16.94 ' +
    'L 17.6 18.44 L 18.9 17.14 L 17.9 15.8 A 3 3 0 0 0 18.5 14 V 10 A 3 3 0 0 0 15.5 7 H 12.5 Z ' +
    'M 13 9 H 15 A 1.5 1.5 0 0 1 16.5 10.5 V 13.5 A 1.5 1.5 0 0 1 15 15 H 13 A 1.5 1.5 0 0 1 11.5 13.5 V 10.5 A 1.5 1.5 0 0 1 13 9 Z',
  bolt:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 13.2 5.2 L 7.8 12.8 H 11.8 L 10.6 18.8 L 16.2 11.2 H 12.2 Z',
  thermal:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 12 5.5 C 9.5 8.5 7.5 11.5 7.5 14 A 4.5 4.5 0 0 0 12 18.5 A 4.5 4.5 0 0 0 16.5 14 C 16.5 11.5 14.5 8.5 12 5.5 Z',
};

window.customIcons = window.customIcons || {};
window.customIcons.gridiq = {
  getIcon: async (name) => {
    const path = GRIDIQ_CUSTOM_ICONS[name];
    return path ? { path, viewBox: '0 0 24 24' } : null;
  },
  getIconList: async () => [
    { name: 'logo', keywords: ['gridiq', 'iq', 'energy', 'controller'] },
    { name: 'bolt', keywords: ['gridiq', 'power', 'battery', 'grid'] },
    { name: 'thermal', keywords: ['gridiq', 'heat', 'heatpump', 'thermal'] },
  ],
};
