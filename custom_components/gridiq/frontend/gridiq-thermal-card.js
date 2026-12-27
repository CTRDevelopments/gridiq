/**
 * GridIQ Standalone Thermal & Heat Pump Card (custom:gridiq-thermal-card)
 * Tabs: Overview | Controls & Forecast | Learning & Diagnostics
 * Includes Thermal-scoped Adapter Conflict banner and 24-hour Adapter Health Log.
 */

export function registerThermalCard(shared) {
  const { GridIQBaseElement, GRIDIQ_DEFAULTS } = shared;

  const _thUrl = new URL(import.meta.url);
  const _thBase = _thUrl.pathname.replace(/[^/]+$/, '') + 'assets/';
  const _thQs = _thUrl.search || '';
  const THERMAL_ASSET_URLS = {
    base: `${_thBase}thermal-base.webp${_thQs}`,
    dhw: `${_thBase}thermal-dhw.webp${_thQs}`,
    immersion: `${_thBase}thermal-immersion.webp${_thQs}`,
  };

  class GridIQThermalCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = 'thermal';
      this._thermalSubTab = 'overview';
      this._thermalViewMode = 'visual';
      this._thermalLayoutMode = 'auto';
      this._cardWidthMode = 'compact';
      this._calAccOpen = { physics: false, solar: false, tests: false };
      this._resizeObs = null;
      this._actualOutdoorPts = [];
      this._thermalHistLastFetchMs = 0;
      this._thermalHistFetching = false;
      this._tlBusy = false;
    }

    connectedCallback() {
      if (super.connectedCallback) super.connectedCallback();
      if (!this._resizeObs && typeof ResizeObserver !== 'undefined') {
        this._resizeObs = new ResizeObserver((entries) => {
          const w = entries && entries[0] && entries[0].contentRect ? entries[0].contentRect.width : 600;
          const nextMode = w < 880 ? 'compact' : 'wide';
          if (nextMode !== this._cardWidthMode) {
            this._cardWidthMode = nextMode;
            if (this._thermalSubTab === 'overview' && this._thermalViewMode === 'visual') this._render();
          }
        });
        this._resizeObs.observe(this);
      }
    }

    disconnectedCallback() {
      if (this._resizeObs) {
        this._resizeObs.disconnect();
        this._resizeObs = null;
      }
      if (super.disconnectedCallback) super.disconnectedCallback();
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
      this._adapterEventsSig = '';
      this._thermalHistLastFetchMs = 0;
      const savedView = this._readStoragePref('gridiq_thermal_view_mode', null, ['visual', 'classic']);
      this._thermalViewMode = config.default_view === 'classic' ? 'classic' : (savedView || 'visual');
      const savedLay = this._readStoragePref('gridiq_thermal_visual_layout', null, ['auto', 'boxed', 'onhw']);
      this._thermalLayoutMode = ['auto', 'boxed', 'onhw'].includes(config.visual_layout) ? config.visual_layout : (savedLay || 'auto');
      this._lastWatchedSig = '';
      this._shellKey = '';
      this._render(true);
    }

    _readStoragePref(key, fallback, allowed) {
      try {
        const v = window.localStorage.getItem(key);
        return v && (!allowed || allowed.includes(v)) ? v : fallback;
      } catch (_e) {
        return fallback;
      }
    }

    _writeStoragePref(key, val) {
      try {
        window.localStorage.setItem(key, String(val));
      } catch (_e) {
        /* ignore private mode */
      }
    }

    _getThermalLearnerMeta() {
      const fromAttr = this._attr('predicted_hp', 'thermal_learner', null);
      if (fromAttr && typeof fromAttr === 'object') return fromAttr;
      const fromWs = this._wsMeta && this._wsMeta.thermal_learner;
      return (fromWs && typeof fromWs === 'object') ? fromWs : {};
    }

    _isThermalOnHwMode() {
      if (this._thermalLayoutMode === 'onhw') return true;
      if (this._thermalLayoutMode === 'boxed') return false;
      return this._cardWidthMode === 'compact';
    }

    set hass(hass) {
      this._hass = hass;
      this._fetchIntegrationConfig();
      this._fetchAdapterEvents(false, 'thermal', 'active_target_temp');
      this._fetchThermalHistory();
      this._handleHassRender();
    }

    _hasValidEntity(key) {
      const st = this._st(key);
      return Boolean(st && !['unknown', 'unavailable', 'none', ''].includes(String(st.state).toLowerCase()));
    }

    _getHeatPumpMeta() {
      const fromWs = this._wsMeta && this._wsMeta.heatpump_meta;
      const fromHw = this._wsMeta && this._wsMeta.hardware_capabilities;
      const backend = String(
        this._attr('predicted_hp', 'heatpump_backend', '') ||
        this._attr('active_target_temp', 'heatpump_backend', '') ||
        (fromWs && fromWs.backend) ||
        (fromHw && fromHw.heatpump_adapter) ||
        'vaillant_ebusd'
      );
      const adapterName = String(
        this._attr('predicted_hp', 'heatpump_adapter_name', '') ||
        this._attr('active_target_temp', 'heatpump_adapter_name', '') ||
        (fromWs && fromWs.adapter_name) ||
        (fromHw && fromHw.heatpump_name) ||
        (backend === 'monitor'
          ? 'Autonomous / Monitor-Only'
          : backend === 'generic_ha'
            ? 'Generic Home Assistant'
            : 'Vaillant (eBUSd / MQTT)')
      );
      const rawCaps =
        this._attr('predicted_hp', 'heatpump_capabilities', null) ||
        this._attr('active_target_temp', 'heatpump_capabilities', null) ||
        (fromWs && fromWs.capabilities) ||
        (fromHw && fromHw.heatpump_capabilities) ||
        null;

      const isMonitor = backend === 'monitor';
      const isVaillant = backend === 'vaillant_ebusd';
      const hasDiverter = Boolean(this._st('diverter_boost_entity') || this._st('diverter_power'));
      const hasLiveCop = Boolean(this._hasValidEntity('heat_pump_power') && this._hasValidEntity('hp_thermal_power'));

      const caps = rawCaps && typeof rawCaps === 'object'
        ? {
            supports_flow_temp_control: Boolean(rawCaps.supports_flow_temp_control),
            supports_room_temp_control: Boolean(rawCaps.supports_room_temp_control),
            supports_heating_curve_write: Boolean(rawCaps.supports_heating_curve_write),
            supports_room_modulation_select: Boolean(rawCaps.supports_room_modulation_select),
            supports_dhw_boost: Boolean(rawCaps.supports_dhw_boost),
            supports_dhw_setpoint_write: Boolean(rawCaps.supports_dhw_setpoint_write),
            supports_cooling: Boolean(rawCaps.supports_cooling),
            supports_diverter_boost: Boolean(rawCaps.supports_diverter_boost),
            supports_live_cop: Boolean(rawCaps.supports_live_cop || hasLiveCop),
            is_advisory_only: Boolean(rawCaps.is_advisory_only),
          }
        : {
            supports_flow_temp_control: isVaillant,
            supports_room_temp_control: !isMonitor,
            supports_heating_curve_write: isVaillant,
            supports_room_modulation_select: isVaillant,
            supports_dhw_boost: isVaillant,
            supports_dhw_setpoint_write: isVaillant,
            supports_cooling: isVaillant,
            supports_diverter_boost: hasDiverter && !isMonitor,
            supports_live_cop: hasLiveCop,
            is_advisory_only: isMonitor,
          };

      return { backend, adapterName, caps };
    }

    _getSensorFidelity() {
      const fromAttr =
        this._attr('predicted_hp', 'sensor_fidelity', null) ||
        this._attr('active_target_temp', 'sensor_fidelity', null);
      const attrObj = fromAttr && typeof fromAttr === 'object' ? fromAttr : {};
      const extAttr = attrObj.extended && typeof attrObj.extended === 'object' ? attrObj.extended : {};

      const hasFlow = this._hasValidEntity('hp_flow_temp') || Boolean(attrObj.flow_temp);
      const hasReturn = this._hasValidEntity('hp_return_temp') || Boolean(extAttr.return_temp) || this._attr('predicted_hp', 'live_return_temp_c', null) !== null;
      const hasFlowRate = this._hasValidEntity('hp_flow_rate') || Boolean(extAttr.flow_rate) || this._attr('predicted_hp', 'live_flow_rate_l_h', null) !== null;

      const flags = {
        outdoor_temp: this._hasValidEntity('outdoor_temp') || Boolean(attrObj.outdoor_temp),
        indoor_temp: this._hasValidEntity('indoor_temp') || Boolean(attrObj.indoor_temp),
        hp_power: this._hasValidEntity('heat_pump_power') || Boolean(attrObj.hp_power),
        flow_temp: hasFlow,
        dhw_temp: this._hasValidEntity('dhw_cylinder_temp') || Boolean(attrObj.dhw_temp),
        thermal_power: this._hasValidEntity('hp_thermal_power') || Boolean(attrObj.thermal_power) || (hasFlow && hasReturn && hasFlowRate),
      };
      const extended = {
        return_temp: hasReturn,
        flow_rate: hasFlowRate,
        compressor:
          this._hasValidEntity('hp_compressor_util') ||
          this._hasValidEntity('hp_compressor_speed') ||
          Boolean(extAttr.compressor) ||
          this._attr('predicted_hp', 'live_compressor_util_pct', null) !== null ||
          this._attr('predicted_hp', 'live_compressor_speed_rps', null) !== null,
        flow_target:
          this._hasValidEntity('hp_flow_target_baseline') ||
          Boolean(extAttr.flow_target) ||
          this._attr('predicted_hp', 'controller_flow_target_c', null) !== null,
        unit_cop:
          this._hasValidEntity('hp_cop_hc') ||
          this._hasValidEntity('hp_cop_hwc') ||
          Boolean(extAttr.unit_cop) ||
          this._attr('predicted_hp', 'seasonal_cop_hc', null) !== null ||
          this._attr('predicted_hp', 'seasonal_cop_hwc', null) !== null,
        diagnostics:
          this._hasValidEntity('hp_diag_energy_integral') ||
          this._hasValidEntity('hp_diag_water_pressure') ||
          this._hasValidEntity('hp_diag_compressor_hours') ||
          this._hasValidEntity('hp_diag_compressor_starts') ||
          Boolean(extAttr.diagnostics) ||
          Object.keys(this._attr('predicted_hp', 'vaillant_diagnostics', {}) || {}).length > 0,
      };
      const activeCount = Object.values(flags).filter(Boolean).length;
      const extendedCount = Object.values(extended).filter(Boolean).length;
      const level = activeCount >= 6 ? 'Full' : activeCount >= 4 ? 'High' : activeCount >= 2 ? 'Standard' : 'Basic';
      return { ...flags, active_count: activeCount, total_count: 6, level, extended, extended_count: extendedCount, extended_total: 6 };
    }

    _readOptionalNum(entityKey, attrName) {
      if (this._hasValidEntity(entityKey)) {
        const v = this._num(entityKey, NaN);
        if (Number.isFinite(v)) return v;
      }
      const a =
        this._attr('active_target_temp', attrName, null) ??
        this._attr('predicted_hp', attrName, null);
      if (a !== null && a !== undefined && Number.isFinite(Number(a))) return Number(a);
      return null;
    }

    _getLiveHeatPumpMetrics() {
      const hasPowerSensor = this._hasValidEntity('heat_pump_power');
      const elecKw = hasPowerSensor ? Math.max(0, this._readKw('heat_pump_power')) : 0;
      const predNowKwRaw = this._attr('predicted_hp', 'current_hour_pred_kw', null);
      const predNowKw = predNowKwRaw !== null && Number.isFinite(Number(predNowKwRaw)) ? Number(predNowKwRaw) : null;

      const flowTempC = this._readOptionalNum('hp_flow_temp', 'live_flow_temp_c');
      const returnTempC = this._readOptionalNum('hp_return_temp', 'live_return_temp_c');
      const deltaTC = (flowTempC !== null && returnTempC !== null) ? (flowTempC - returnTempC) : null;
      const flowRateLh = this._readOptionalNum('hp_flow_rate', 'live_flow_rate_l_h');
      const compUtilPct = this._readOptionalNum('hp_compressor_util', 'live_compressor_util_pct');
      const compSpeedRps = this._readOptionalNum('hp_compressor_speed', 'live_compressor_speed_rps');
      const flowTargetC = this._readOptionalNum('hp_flow_target_baseline', 'controller_flow_target_c');
      const copHc = this._readOptionalNum('hp_cop_hc', 'seasonal_cop_hc');
      const copHwc = this._readOptionalNum('hp_cop_hwc', 'seasonal_cop_hwc');

      const hasThermalEntity = this._hasValidEntity('hp_thermal_power');
      const thermEid = String((this._config && this._config.entities && this._config.entities.hp_thermal_power) || '').toLowerCase();
      const isCurrentYield = thermEid.replace(/[^a-z0-9]/g, '').includes('currentyieldpower');
      const rawSensorThermKw = hasThermalEntity ? Math.max(0, this._readKw('hp_thermal_power')) : null;
      const skipZeroYield = Boolean(
        isCurrentYield && rawSensorThermKw !== null && rawSensorThermKw <= 0.001 &&
        (elecKw >= 0.15 || (compUtilPct !== null && compUtilPct > 0) || (flowRateLh !== null && flowRateLh > 100))
      );

      let thermalKw = null;
      let thermalSource = this._attr('active_target_temp', 'thermal_output_source', null) ??
        this._attr('predicted_hp', 'thermal_output_source', null);
      if (rawSensorThermKw !== null && !skipZeroYield) {
        thermalKw = rawSensorThermKw;
        thermalSource = 'sensor';
      } else if (flowRateLh !== null && flowRateLh > 0 && flowTempC !== null && returnTempC !== null && flowTempC > returnTempC) {
        thermalKw = Math.max(0, (flowRateLh * (flowTempC - returnTempC) * 1.163) / 1000.0);
        thermalSource = 'physics_flow_dt';
      } else {
        const attrThermal =
          this._attr('active_target_temp', 'live_thermal_kw', null) ??
          this._attr('predicted_hp', 'live_thermal_kw', null);
        if (attrThermal !== null && Number.isFinite(Number(attrThermal))) {
          thermalKw = Math.max(0, Number(attrThermal));
        }
      }

      const hasCompSensor = compUtilPct !== null || compSpeedRps !== null;
      const compActive = hasCompSensor
        ? ((compUtilPct !== null && compUtilPct > 0) || (compSpeedRps !== null && compSpeedRps > 0))
        : (elecKw >= 0.15);

      let liveCop = null;
      if (thermalKw !== null && elecKw >= 0.05 && thermalKw > 0.05 && compActive) {
        const ratio = thermalKw / elecKw;
        if (ratio >= 0.5 && ratio <= 10.0) liveCop = ratio;
      } else {
        const attrCop =
          this._attr('active_target_temp', 'live_cop', null) ??
          this._attr('predicted_hp', 'live_cop', null);
        if (attrCop !== null && Number.isFinite(Number(attrCop)) && compActive) {
          liveCop = Number(attrCop);
        }
      }

      const attrDiag =
        this._attr('active_target_temp', 'vaillant_diagnostics', null) ||
        this._attr('predicted_hp', 'vaillant_diagnostics', null) ||
        {};
      const diagnostics = { ...(attrDiag && typeof attrDiag === 'object' ? attrDiag : {}) };
      if (this._hasValidEntity('hp_diag_energy_integral')) {
        const v = this._num('hp_diag_energy_integral', NaN);
        if (Number.isFinite(v)) diagnostics.energy_integral_deg_min = Math.round(v * 10) / 10;
      }
      if (this._hasValidEntity('hp_diag_water_pressure')) {
        const v = this._num('hp_diag_water_pressure', NaN);
        if (Number.isFinite(v)) diagnostics.water_pressure_bar = Math.round(v * 100) / 100;
      }
      if (this._hasValidEntity('hp_diag_compressor_hours')) {
        const v = this._num('hp_diag_compressor_hours', NaN);
        if (Number.isFinite(v)) diagnostics.compressor_hours = Math.round(v * 10) / 10;
      }
      if (this._hasValidEntity('hp_diag_compressor_starts')) {
        const v = this._num('hp_diag_compressor_starts', NaN);
        if (Number.isFinite(v)) diagnostics.compressor_starts = Math.round(v);
      }

      const opMode = String(
        this._attr('active_target_temp', 'operating_mode', '') ||
        this._attr('predicted_hp', 'operating_mode', '') ||
        (elecKw >= 0.12 ? 'heating' : 'standby')
      );

      return {
        hasPowerSensor,
        elecKw,
        predNowKw,
        thermalKw,
        thermalSource,
        liveCop,
        flowTempC,
        returnTempC,
        deltaTC,
        flowRateLh,
        compUtilPct,
        compSpeedRps,
        flowTargetC,
        copHc,
        copHwc,
        diagnostics,
        opMode,
      };
    }

    _renderHydraulicsStrip(live) {
      const items = [];
      if (live.flowRateLh !== null) {
        items.push(`<div class="hyd-pill" data-tip="Live heating circuit circulation rate (BuildingCircuitFlow)."><span>Flow Rate</span><strong>${Math.round(live.flowRateLh)} l/h</strong></div>`);
      }
      if (live.compUtilPct !== null || live.compSpeedRps !== null) {
        const parts = [];
        if (live.compUtilPct !== null) parts.push(`${live.compUtilPct.toFixed(0)}%`);
        if (live.compSpeedRps !== null) parts.push(`${live.compSpeedRps.toFixed(0)} rps`);
        items.push(`<div class="hyd-pill" data-tip="Live compressor modulation load and speed."><span>Compressor</span><strong>${parts.join(' · ')}</strong></div>`);
      }
      if (live.flowTargetC !== null) {
        items.push(`<div class="hyd-pill" data-tip="Vaillant controller desired flow temperature (Shadow Mode baseline)."><span>Flow Target</span><strong>${live.flowTargetC.toFixed(1)}°C</strong></div>`);
      }
      if (live.copHc !== null || live.copHwc !== null) {
        const hc = live.copHc !== null ? live.copHc.toFixed(2) : '—';
        const hwc = live.copHwc !== null ? live.copHwc.toFixed(2) : '—';
        items.push(`<div class="hyd-pill" data-tip="Unit-reported seasonal COP for Space Heating (cophc) and Hot Water (cophwc)."><span>Unit COP (HC/DHW)</span><strong>${hc} / ${hwc}</strong></div>`);
      }
      const d = live.diagnostics || {};
      if (d.water_pressure_bar !== undefined && d.water_pressure_bar !== null) {
        items.push(`<div class="hyd-pill" data-tip="Heating circuit water pressure (bar)."><span>Pressure</span><strong>${Number(d.water_pressure_bar).toFixed(2)} bar</strong></div>`);
      }
      if (d.energy_integral_deg_min !== undefined && d.energy_integral_deg_min !== null) {
        items.push(`<div class="hyd-pill" data-tip="Vaillant controller Energy Integral (°min) controlling compressor start/stop hysteresis."><span>Energy Integral</span><strong>${Number(d.energy_integral_deg_min).toFixed(0)} °min</strong></div>`);
      }
      if (d.compressor_hours !== undefined || d.compressor_starts !== undefined) {
        const hTxt = d.compressor_hours !== undefined ? `${Math.round(Number(d.compressor_hours)).toLocaleString()}h` : '';
        const sTxt = d.compressor_starts !== undefined ? `${Math.round(Number(d.compressor_starts)).toLocaleString()} starts` : '';
        const joined = [hTxt, sTxt].filter(Boolean).join(' · ');
        if (joined) items.push(`<div class="hyd-pill" data-tip="Cumulative compressor runtime hours and start cycles."><span>Unit Health</span><strong>${joined}</strong></div>`);
      }
      if (!items.length) return '';
      return `
        <div class="hyd-strip">
          <span class="hyd-strip-lbl">HYDRAULICS &amp; UNIT HEALTH</span>
          <div class="hyd-pills-row">${items.join('')}</div>
        </div>
      `;
    }

    _handleHassRender() {
      if (!this._hass) return;
      if (this._isSliding || this._isEditingInput() || this._isPointerDown) {
        this._pendingHassRender = true;
        return;
      }

      let keys;
      if (this._thermalSubTab === 'overview') {
        keys = [
          'heatpump_model', 'indoor_temp', 'outdoor_temp', 'active_target_temp',
          'heat_pump_power', 'hp_thermal_power', 'hp_flow_temp', 'hp_return_temp', 'hp_flow_rate', 'hp_compressor_util', 'hp_compressor_speed', 'hp_flow_target_baseline', 'hp_cop_hc', 'hp_cop_hwc', 'hp_diag_energy_integral', 'hp_diag_water_pressure', 'hp_diag_compressor_hours', 'hp_diag_compressor_starts',
          'predicted_hp', 'hp_offpeak_usage', 'hp_peak_usage',
          'dhw_result', 'dhw_cylinder_temp', 'dhw_setpoint', 'hp_dhw_schedule',
          'mpc_master_switch', 'hp_quarantine', 'decay_cal_armed', 'cal_test_active',
        ];
      } else if (this._thermalSubTab === 'tuning') {
        keys = [
          'indoor_temp', 'outdoor_temp', 'predicted_hp', 'active_target_temp',
          'heatpump_model', 'mpc_master_switch', 'hp_quarantine', 'dhw_auto_schedule',
          'hp_room_mod', 'hp_dhw_schedule', 'diverter_boost_target',
          'target_temp_offpeak', 'target_temp_day', 'target_temp_cooling',
          'hp_heating_curve', 'hp_summer_cutoff', 'hp_max_output', 'design_htc',
          'dhw_setpoint', 'dhw_volume',
        ];
      } else {
        keys = [
          'home_htc', 'design_htc', 'home_tau', 'home_thermal_mass',
          'indoor_temp', 'outdoor_temp', 'heat_pump_power', 'hp_flow_temp',
          'dhw_cylinder_temp', 'hp_thermal_power', 'hp_return_temp', 'hp_flow_rate', 'hp_compressor_util', 'hp_compressor_speed', 'hp_flow_target_baseline', 'hp_cop_hc', 'hp_cop_hwc', 'hp_diag_energy_integral', 'hp_diag_water_pressure',
          'solar_gain_coeff', 'solar_calibrator_status', 'solar_cal_armed',
          'solar_cal_alpha', 'decay_cal_armed', 'cal_test_active',
          'tau_history', 'solar_gain_history', 'predicted_hp', 'active_target_temp',
        ];
      }

      const roomIds = this._thermalSubTab === 'overview' ? (this._config.rooms || []).map((r) => r.entity) : [];
      const minuteBucket = Math.floor(Date.now() / 60000);
      const acSig = this._getAdapterHealthSig('active_target_temp');
      const sig = `${this._thermalSubTab}||m:${minuteBucket}|ac:${acSig}||${this._computeWatchedSignature(keys, roomIds)}`;

      if (sig !== this._lastWatchedSig) {
        this._lastWatchedSig = sig;
        this._render();
      }
    }

    getCardSize() { return 6; }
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
        if (this._thermalSubTab === 'tuning' && !this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      } catch (e) {
        this._thermalHistFetching = false;
      }
    }

    _buildThermalChartsSvg(caps) {
      const hourlyData = this._attr('predicted_hp', 'hourly_data', []) || [];
      const now = new Date();
      const nowMs = now.getTime();
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0).getTime();
      const endOfDay = startOfDay + 24 * 3600 * 1000;

      const hasLiveIndoor = this._hasValidEntity('indoor_temp');
      const liveIndoor = hasLiveIndoor
        ? this._num('indoor_temp', 21.0)
        : Number(this._attr('predicted_hp', 'effective_indoor_temp_c', this._num('active_target_temp', 21.0)));
      const hasLiveOutdoor = this._hasValidEntity('outdoor_temp');
      const liveOutdoor = hasLiveOutdoor
        ? this._num('outdoor_temp', 10.0)
        : Number(this._attr('predicted_hp', 'effective_outdoor_temp_c', 10.0));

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
              ${hasLiveIndoor ? `<span class="leg"><i style="background:#00E676"></i>Live In (${liveIndoor.toFixed(1)}°)</span>` : ''}
              <span class="leg"><i style="background:#FFC107"></i>Sim In</span>
              <span class="leg"><i style="background:#E91E63"></i>Flow Target</span>
              <span class="leg" style="color:var(--giq-cyan-txt)"><i class="leg-dash"></i>Pred Out</span>
              ${hasLiveOutdoor ? `<span class="leg"><i style="background:#00E5FF"></i>Actual Out (${liveOutdoor.toFixed(1)}°)</span>` : ''}
            </div>
          </div>
          <svg viewBox="0 0 ${W} ${H1}" class="traj-svg">
            ${tempGridSvg}<line x1="${nowX}" y1="${padT}" x2="${nowX}" y2="${padT + plotH1}" stroke="rgba(255, 214, 0, 0.45)" stroke-width="1.2" stroke-dasharray="2 2" />
            ${flowLineSvg}${predOutLineSvg}${actualOutLineSvg}${simInLineSvg}
            ${hasLiveOutdoor ? `<circle cx="${nowX}" cy="${yForTemp(liveOutdoor).toFixed(1)}" r="3.6" fill="#00E5FF" stroke="#111318" stroke-width="1.5" />` : ''}
            ${hasLiveIndoor ? `<circle cx="${nowX}" cy="${yForTemp(liveIndoor).toFixed(1)}" r="4.5" fill="#00E676" stroke="#111318" stroke-width="1.6" />` : ''}${dayTicksA}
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

      return `${chartASvg}<div class="chart-card"><div class="chart-header"><span class="chart-title">Predicted Heat Pump Electrical Demand (kWh) & COP</span><div class="chart-legend"><span class="leg"><i style="background:#FF7043"></i>Heating</span>${caps.supports_cooling ? '<span class="leg"><i style="background:#29B6F6"></i>Cooling</span>' : ''}<span class="leg"><i style="background:#8BC34A"></i>${caps.supports_cooling ? 'COP / EER' : 'COP'}</span></div></div><svg viewBox="0 0 ${W} ${H2}" class="pace-svg">${loadGridSvg}${copAxisSvg}<line x1="${nowX2}" y1="${padT}" x2="${nowX2}" y2="${padT + plotH2}" stroke="rgba(255, 214, 0, 0.45)" stroke-width="1.2" stroke-dasharray="2 2" />${barsSvg.join('')}${copLineSvg}${dayTicksB}</svg></div>`;
    }

    _renderThermalViewSubbar() {
      if (this._thermalSubTab !== 'overview') return '';
      const isVis = this._thermalViewMode === 'visual';
      const layLbl = this._thermalLayoutMode === 'boxed' ? '⊞ Boxed' : (this._thermalLayoutMode === 'onhw' ? '⊞ On-HW' : '⊞ Auto');
      return `
        <div class="tvis-subbar">
          ${isVis ? `<button type="button" class="tvis-sub-btn" data-th-layout-cycle title="Cycle 3D Layout: Auto / Boxed / On-HW">${layLbl}</button>` : ''}
          <div class="seg-group tvis-sub-seg">
            <button type="button" class="seg-btn ${isVis ? 'active' : ''}" data-th-view-set="visual">Visual</button>
            <button type="button" class="seg-btn ${!isVis ? 'active' : ''}" data-th-view-set="classic">Classic</button>
          </div>
        </div>
      `;
    }

    _renderVisualOverviewTab(ctx) {
      const {
        tAlerts,
        hasLiveIndoor,
        indoorAvg,
        activeTarget,
        activeMode,
        outdoorTemp,
        hasLiveOutdoor,
        hpModel,
        copA7W35,
        predTotalKwh,
        predOffpeak,
        predPeak,
        dhwCost,
        dhwSub,
        dhwQuickBoostHtml,
        hasCylinderSensor,
        dhwCylTemp,
        dhwSet,
        dhwScheduleMode,
        live,
        isRunning,
        roomPills,
        ctrlStateLabel,
        ctrlSub,
      } = ctx;

      const hpMeta = (this._wsMeta && this._wsMeta.heatpump_meta) || {};
      const tl = this._getThermalLearnerMeta();
      const spf = (tl && tl.spf) || {};
      const spfToday = spf.today && spf.today.spf;
      const spfSeasonal = spf.seasonal && spf.seasonal.spf;
      const insul = tl && tl.insulation_rating;

      const hasDhw = dhwScheduleMode !== 'None / Separate' && (Boolean(hpMeta.dhw_configured) || hasCylinderSensor || dhwCost !== '—');
      const divKw = this._hasValidEntity('diverter_power') ? Math.max(0, this._num('diverter_power', 0)) : 0;
      const hasDiverter = Boolean(hpMeta.diverter_configured || this._hasValidEntity('diverter_power'));
      const divActive = hasDiverter && divKw > 0.05;

      const isCooling = live.opMode === 'cooling';
      const isDhwActive = live.opMode === 'dhw';
      const isOnHw = this._isThermalOnHwMode();
      const isStackedBoxed = !isOnHw && this._cardWidthMode === 'compact';
      const modeCls = isOnHw ? 'tvis-mode-onhw' : (isStackedBoxed ? 'tvis-mode-stacked' : 'tvis-mode-boxed');

      const fanDur = !isRunning ? '0s' : (live.elecKw > 2.2 ? '0.65s' : (live.elecKw > 1.0 ? '1.15s' : '1.9s'));
      const flowColor = isCooling ? '#38bdf8' : '#fb923c';
      const retColor = isCooling ? '#0284c7' : '#38bdf8';
      const ufhGlowColor = !isRunning || isDhwActive ? 'rgba(251,146,60,0)' : (isCooling ? 'rgba(56,189,248,0.20)' : 'rgba(251,146,60,0.22)');
      const cylFrac = hasCylinderSensor ? Math.max(0.05, Math.min(1.0, (dhwCylTemp - 18) / 47)) : 0.62;
      const cylFillH = (84 * cylFrac).toFixed(1);
      const cylFillY = (502 - 84 * cylFrac).toFixed(1);
      const cylColor = dhwCylTemp >= (dhwSet - 3) ? '#f97316' : (dhwCylTemp >= 38 ? '#f59e0b' : '#38bdf8');

      const hpValTxt = isRunning ? `${live.elecKw.toFixed(2)} kW` : 'Standby';
      const heatOutInline = isRunning && live.thermalKw !== null && live.thermalKw > 0.05
        ? `<span class="tvis-sub-inline" data-tip="${live.thermalSource === 'physics_flow_dt' ? 'Calculated live from Flow Rate × (Flow − Return) × 1.163.' : 'Live measured thermal output power.'}"> · ${live.thermalKw.toFixed(2)} kW out${live.thermalSource === 'physics_flow_dt' ? ' (ΔT)' : ''}</span>`
        : '';
      const copTxt = live.liveCop !== null
        ? `COP ${live.liveCop.toFixed(2)}`
        : (spfSeasonal ? `SPF ${Number(spfSeasonal).toFixed(2)}` : (copA7W35 ? `Rated ${Number(copA7W35).toFixed(1)}` : 'EN 14511'));
      const htcVal = Number(tl.htc_w_k || this._attr('predicted_hp', 'effective_htc_w_k', this._num('home_htc', 350)));
      const tauVal = Number(tl.tau_hours || (this._wsMeta && this._wsMeta.home_tau) || 94);
      const spaceSpfVal = (spf.seasonal && spf.seasonal.space_spf) || live.copHc;
      const dhwSpfVal = (spf.seasonal && spf.seasonal.dhw_spf) || live.copHwc;
      const spfSplitTxt = (spaceSpfVal || dhwSpfVal)
        ? ` · Space ${spaceSpfVal ? Number(spaceSpfVal).toFixed(1) : '—'} / DHW ${dhwSpfVal ? Number(dhwSpfVal).toFixed(1) : '—'}`
        : '';

      const boxHp = `
        <div class="tvis-box ac-amber" data-th-nav="overview">
          <div class="tvis-box-top">
            <span class="tvis-box-title">Outdoor Heat Pump</span>
            <span class="tvis-tag ${isRunning ? 'amber' : 'green'}">${this._escHtml(copTxt)}</span>
          </div>
          <div class="tvis-box-val">${hpValTxt}${heatOutInline}</div>
          <div class="tvis-box-sub">${this._escHtml(hpModel)}${spfToday ? ` · Today SPF ${Number(spfToday).toFixed(2)}` : ''}${spfSplitTxt}</div>
        </div>`;
      const boxZone = `
        <div class="tvis-box ac-cyan" data-th-nav="calibration">
          <div class="tvis-box-top">
            <span class="tvis-box-title">Home Thermal Zone</span>
            <span class="tvis-tag cyan">${this._escHtml(activeMode)}</span>
          </div>
          <div class="tvis-box-val">${hasLiveIndoor ? '' : '~'}${indoorAvg.toFixed(1)}°C <span class="tvis-sub-inline">/ ${activeTarget.toFixed(1)}°C</span></div>
          <div class="tvis-box-sub">Loss ${htcVal.toFixed(0)} W/°C · Tau ${tauVal.toFixed(0)}h${insul ? ` · Grade ${this._escHtml(insul.grade)}` : ''}</div>
        </div>`;
      const boxDhw = `
        <div class="tvis-box ac-orange">
          <div class="tvis-box-top">
            <span class="tvis-box-title">${hasDiverter ? 'Hot Water &amp; Diverter' : 'Hot Water (DHW)'}</span>
            ${dhwQuickBoostHtml || `<span class="tvis-tag amber">${hasCylinderSensor ? `${dhwCylTemp.toFixed(0)}°C` : 'DHW'}</span>`}
          </div>
          <div class="tvis-box-val">${dhwScheduleMode === 'None / Separate' ? 'Excluded' : this._escHtml(dhwCost)}</div>
          <div class="tvis-box-sub">${dhwSub}${hasDiverter ? ` · Diverter <strong>${divKw.toFixed(2)} kW</strong>` : ''}</div>
        </div>`;
      const boxFc = `
        <div class="tvis-box ac-green" data-th-nav="calibration">
          <div class="tvis-box-top">
            <span class="tvis-box-title">48h Forecast &amp; Control</span>
            <span class="tvis-tag green">${this._escHtml(ctrlStateLabel)}</span>
          </div>
          <div class="tvis-box-val">${predTotalKwh.toFixed(1)} kWh</div>
          <div class="tvis-box-sub">Off-Peak ${Number(predOffpeak).toFixed(1)} · Peak ${Number(predPeak).toFixed(1)} kWh · ${ctrlSub}</div>
        </div>`;

      return `
        ${this._renderThermalViewSubbar()}
        ${tAlerts.length ? `<div class="alerts-stack">${tAlerts.join('')}</div>` : ''}
        <div class="tvis-root ${modeCls}">
          <div class="tvis-strip">
            <div class="tvis-strip-item"><span class="tvis-dot" style="background:#fb923c"></span>Mode: <strong>${this._escHtml(activeMode)}</strong></div>
            <div class="tvis-strip-item"><span class="tvis-dot" style="background:#38bdf8"></span>Outdoor: <strong>${outdoorTemp.toFixed(1)}°C</strong>${hasLiveOutdoor ? '' : ' (Weather)'}</div>
            ${live.flowTempC !== null && live.returnTempC !== null
              ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f59e0b"></span>Flow / Ret: <strong>${live.flowTempC.toFixed(1)}° / ${live.returnTempC.toFixed(1)}°C</strong>${live.deltaTC !== null ? ` (ΔT ${live.deltaTC.toFixed(1)}°)` : ''}</div>`
              : (live.flowTempC !== null ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f59e0b"></span>Flow: <strong>${live.flowTempC.toFixed(1)}°C</strong></div>` : '')}
            ${live.flowTargetC !== null ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f97316"></span>Target: <strong>${live.flowTargetC.toFixed(1)}°C</strong></div>` : ''}
            ${isRunning && live.compUtilPct !== null ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#14b8a6"></span>Comp: <strong>${live.compUtilPct.toFixed(0)}%</strong>${live.compSpeedRps !== null ? ` (${live.compSpeedRps.toFixed(0)} rps)` : ''}</div>` : ''}
            ${spfSeasonal ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#22c55e"></span>Seasonal SPF: <strong>${Number(spfSeasonal).toFixed(2)}</strong></div>` : ''}
            <div class="tvis-strip-item"><span class="tvis-dot" style="background:#a855f7"></span>Learner: <strong>${Number(tl.confidence_pct || 0)}%</strong>${insul ? ` · Grade <strong>${this._escHtml(insul.grade)}</strong>` : ''}</div>
          </div>

          <div class="tvis-grid">
            <div class="tvis-col tvis-col-left">${boxHp}${boxZone}</div>

            <div class="tvis-stage">
              <div class="tvis-stage-inner">
                <img class="tvis-img-layer" src="${this._escHtml(THERMAL_ASSET_URLS.base)}" alt="GridIQ 3D Heat Pump" decoding="async" />
                <img class="tvis-img-layer ${hasDhw ? '' : 'off'}" data-tvis="img-dhw" src="${this._escHtml(THERMAL_ASSET_URLS.dhw)}" alt="" decoding="async" />
                <img class="tvis-img-layer ${hasDiverter ? '' : 'off'}" data-tvis="img-immersion" src="${this._escHtml(THERMAL_ASSET_URLS.immersion)}" alt="" decoding="async" />

                <svg class="tvis-svg" viewBox="0 0 1152 864" preserveAspectRatio="xMidYMid meet">
                  <defs>
                    <filter id="tvisGlowWarm" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
                    <filter id="tvisGlowCool" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
                    <filter id="tvisGlowFloor" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="8"/></filter>
                    <clipPath id="tvisFanClip"><circle cx="0" cy="0" r="52.5"/></clipPath>
                    <clipPath id="tvisPitClip"><polygon points="582,426 621,449 621,508 582,508 524,474 524,458"/></clipPath>
                    <radialGradient id="tvisBladeGrad" cx="45%" cy="35%" r="68%">
                      <stop offset="0%" stop-color="#526071" stop-opacity="0.95"/>
                      <stop offset="62%" stop-color="#2b3544" stop-opacity="0.96"/>
                      <stop offset="100%" stop-color="#141b26" stop-opacity="0.98"/>
                    </radialGradient>
                    <radialGradient id="tvisHubGrad" cx="38%" cy="35%" r="65%">
                      <stop offset="0%" stop-color="#475569"/>
                      <stop offset="100%" stop-color="#111827"/>
                    </radialGradient>
                  </defs>

                  <g clip-path="url(#tvisPitClip)">
                    <polygon points="582,429 619,450 619,500 582,506 530,468" fill="${ufhGlowColor}" filter="url(#tvisGlowFloor)"/>
                  </g>

                  <g transform="translate(318.0, 473.1) skewY(25.2) scale(0.794, 1)" clip-path="url(#tvisFanClip)">
                    <g class="tvis-fan ${isRunning ? 'spin' : ''}" style="--tvis-fan-dur:${fanDur};">
                      <path d="M 0 -7 C 13 -12, 22 -30, 14 -45 C 4 -50, -14 -46, -18 -34 C -20 -22, -10 -10, 0 -7 Z" fill="url(#tvisBladeGrad)" stroke="rgba(148,163,184,0.22)" stroke-width="0.9"/>
                      <path d="M 0 -7 C 13 -12, 22 -30, 14 -45 C 4 -50, -14 -46, -18 -34 C -20 -22, -10 -10, 0 -7 Z" transform="rotate(120)" fill="url(#tvisBladeGrad)" stroke="rgba(148,163,184,0.22)" stroke-width="0.9"/>
                      <path d="M 0 -7 C 13 -12, 22 -30, 14 -45 C 4 -50, -14 -46, -18 -34 C -20 -22, -10 -10, 0 -7 Z" transform="rotate(240)" fill="url(#tvisBladeGrad)" stroke="rgba(148,163,184,0.22)" stroke-width="0.9"/>
                      <circle cx="0" cy="0" r="11.5" fill="url(#tvisHubGrad)" stroke="rgba(148,163,184,0.38)" stroke-width="1.2"/>
                      <circle cx="0" cy="0" r="3.2" fill="${isRunning ? '#fb923c' : '#64748b'}"/>
                    </g>
                    <g class="tvis-fan-grille" fill="none" stroke="rgba(100,116,139,0.52)" stroke-width="1.05">
                      <circle cx="0" cy="0" r="13"/>
                      <circle cx="0" cy="0" r="21"/>
                      <circle cx="0" cy="0" r="29"/>
                      <circle cx="0" cy="0" r="37"/>
                      <circle cx="0" cy="0" r="45"/>
                      <circle cx="0" cy="0" r="51.5" stroke="rgba(148,163,184,0.42)" stroke-width="1.3"/>
                      <line x1="-52" y1="0" x2="52" y2="0" stroke-opacity="0.62"/>
                      <line x1="0" y1="-52" x2="0" y2="52" stroke-opacity="0.62"/>
                      <line x1="-37" y1="-37" x2="37" y2="37" stroke-opacity="0.45"/>
                      <line x1="-37" y1="37" x2="37" y2="-37" stroke-opacity="0.45"/>
                    </g>
                  </g>

                  <g style="${hasDhw ? '' : 'display:none;'}" opacity="${isDhwActive ? '1' : (isRunning ? '0.26' : '0.45')}">
                    <path d="${isDhwActive ? 'M 449.0 476.0 L 451.1 495.2 Q 452.0 504.0 455.8 512.0 L 458.7 518.2 Q 461.0 523.0 466.0 524.7 L 468.0 525.3 Q 473.0 527.0 477.8 524.8 L 484.8 521.7 Q 493.0 518.0 501.7 515.5 L 524.8 508.9 Q 528.0 508.0 531.4 508.0 L 532.6 508.0 Q 536.0 508.0 539.1 509.4 L 551.8 515.3 Q 560.0 519.0 568.0 523.0 L 618.2 548.1 Q 622.0 550.0 626.2 549.6 L 627.8 549.4 Q 632.0 549.0 635.7 547.0 L 646.9 541.2 Q 653.0 538.0 658.5 533.8 L 660.5 532.2 Q 666.0 528.0 666.0 521.1 L 666.0 404.8 Q 666.0 400.0 669.4 396.6 L 670.6 395.4 Q 674.0 392.0 678.8 392.0 L 696.0 392.0' : 'M 528.0 508.0 L 532.6 508.0 Q 536.0 508.0 539.1 509.4 L 551.8 515.3 Q 560.0 519.0 568.0 523.0 L 618.2 548.1 Q 622.0 550.0 626.2 549.6 L 627.8 549.4 Q 632.0 549.0 635.7 547.0 L 646.9 541.2 Q 653.0 538.0 658.5 533.8 L 660.5 532.2 Q 666.0 528.0 666.0 521.1 L 666.0 404.8 Q 666.0 400.0 669.4 396.6 L 670.6 395.4 Q 674.0 392.0 678.8 392.0 L 696.0 392.0'}" fill="none" stroke="#fb923c" stroke-opacity="${isDhwActive ? '0.42' : '0.32'}" stroke-width="4.4" stroke-linejoin="round" stroke-linecap="round"/>
                    <path class="tvis-flow" style="${isRunning && isDhwActive ? '' : 'display:none;'}" d="M 449.0 476.0 L 451.1 495.2 Q 452.0 504.0 455.8 512.0 L 458.7 518.2 Q 461.0 523.0 466.0 524.7 L 468.0 525.3 Q 473.0 527.0 477.8 524.8 L 484.8 521.7 Q 493.0 518.0 501.7 515.5 L 524.8 508.9 Q 528.0 508.0 531.4 508.0 L 532.6 508.0 Q 536.0 508.0 539.1 509.4 L 551.8 515.3 Q 560.0 519.0 568.0 523.0 L 618.2 548.1 Q 622.0 550.0 626.2 549.6 L 627.8 549.4 Q 632.0 549.0 635.7 547.0 L 646.9 541.2 Q 653.0 538.0 658.5 533.8 L 660.5 532.2 Q 666.0 528.0 666.0 521.1 L 666.0 404.8 Q 666.0 400.0 669.4 396.6 L 670.6 395.4 Q 674.0 392.0 678.8 392.0 L 696.0 392.0" fill="none" stroke="#fb923c" stroke-width="4.0" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowWarm)"/>
                    <path d="M 695.0 542.0 L 662.0 558.9 Q 654.0 563.0 645.7 566.6 L 632.3 572.4 Q 624.0 576.0 615.9 572.2 L 568.1 549.8 Q 560.0 546.0 552.1 541.8 L 532.0 531.0" fill="none" stroke="#38bdf8" stroke-opacity="${isDhwActive ? '0.38' : '0.24'}" stroke-width="3.8" stroke-linejoin="round" stroke-linecap="round"/>
                    <path class="tvis-flow" style="${isRunning && isDhwActive ? '' : 'display:none;'}" d="M 695.0 542.0 L 662.0 558.9 Q 654.0 563.0 645.7 566.6 L 632.3 572.4 Q 624.0 576.0 615.9 572.2 L 568.1 549.8 Q 560.0 546.0 552.1 541.8 L 532.0 531.0" fill="none" stroke="#38bdf8" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowCool)"/>
                    <circle cx="696" cy="392" r="3.6" fill="#fb923c" stroke="rgba(15,23,42,0.9)" stroke-width="1"/>
                    <circle cx="695" cy="542" r="3.4" fill="#38bdf8" stroke="rgba(15,23,42,0.9)" stroke-width="1"/>
                  </g>

                  <g opacity="${isDhwActive ? '0.24' : (isRunning ? '1' : '0.55')}">
                    <path d="M 449.0 476.0 L 451.1 496.0 Q 452.0 504.0 455.4 511.2 L 458.7 518.2 Q 461.0 523.0 466.0 524.7 L 468.0 525.3 Q 473.0 527.0 477.8 524.8 L 485.7 521.3 Q 493.0 518.0 500.7 515.8 L 528.0 508.0" fill="none" stroke="${flowColor}" stroke-opacity="0.34" stroke-width="5.0" stroke-linejoin="round" stroke-linecap="round"/>
                    <path d="M 528.0 508.0 L 528.0 468.5 Q 528.0 464.0 531.9 461.7 L 574.1 436.3 Q 578.0 434.0 581.8 436.4 L 587.2 439.6 Q 591.0 442.0 587.1 444.3 L 546.9 467.7 Q 543.0 470.0 547.0 472.1 L 552.0 474.9 Q 556.0 477.0 559.9 474.8 L 605.0 449.0" fill="none" stroke="${flowColor}" stroke-opacity="0.34" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                    <path d="M 605.0 449.0 L 614.0 453.9 Q 618.0 456.0 614.1 458.3 L 574.9 481.7 Q 571.0 484.0 574.9 486.3 L 579.1 488.7 Q 583.0 491.0 586.9 488.8 L 614.1 473.2 Q 618.0 471.0 618.0 475.5 L 618.0 480.5 Q 618.0 485.0 614.2 487.4 L 597.8 497.6 Q 594.0 500.0 595.2 504.3 L 596.8 509.7 Q 598.0 514.0 598.0 518.5 L 598.0 531.5" fill="none" stroke="${retColor}" stroke-opacity="0.34" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                    <path d="M 598.0 544.5 L 598.0 564.0" fill="none" stroke="${retColor}" stroke-opacity="0.34" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                    <path d="M 598.0 564.0 L 567.2 549.4 Q 560.0 546.0 552.9 542.2 L 535.0 532.6 Q 532.0 531.0 528.6 531.4 L 527.4 531.6 Q 524.0 532.0 520.9 533.4 L 499.2 543.6 Q 492.0 547.0 484.7 550.4 L 464.0 560.0" fill="none" stroke="${retColor}" stroke-opacity="0.34" stroke-width="4.8" stroke-linejoin="round" stroke-linecap="round"/>
                    <path class="tvis-flow" style="${isRunning && !isDhwActive ? '' : 'display:none;'}" d="M 449.0 476.0 L 451.1 496.0 Q 452.0 504.0 455.4 511.2 L 458.7 518.2 Q 461.0 523.0 466.0 524.7 L 468.0 525.3 Q 473.0 527.0 477.8 524.8 L 485.7 521.3 Q 493.0 518.0 500.7 515.8 L 528.0 508.0" fill="none" stroke="${flowColor}" stroke-width="4.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowWarm)"/>
                    <path class="tvis-flow" style="${isRunning && !isDhwActive ? '' : 'display:none;'}" d="M 528.0 508.0 L 528.0 468.5 Q 528.0 464.0 531.9 461.7 L 574.1 436.3 Q 578.0 434.0 581.8 436.4 L 587.2 439.6 Q 591.0 442.0 587.1 444.3 L 546.9 467.7 Q 543.0 470.0 547.0 472.1 L 552.0 474.9 Q 556.0 477.0 559.9 474.8 L 605.0 449.0" fill="none" stroke="${flowColor}" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowWarm)"/>
                    <path class="tvis-flow" style="${isRunning && !isDhwActive ? '' : 'display:none;'}" d="M 605.0 449.0 L 614.0 453.9 Q 618.0 456.0 614.1 458.3 L 574.9 481.7 Q 571.0 484.0 574.9 486.3 L 579.1 488.7 Q 583.0 491.0 586.9 488.8 L 614.1 473.2 Q 618.0 471.0 618.0 475.5 L 618.0 480.5 Q 618.0 485.0 614.2 487.4 L 597.8 497.6 Q 594.0 500.0 595.2 504.3 L 596.8 509.7 Q 598.0 514.0 598.0 518.5 L 598.0 531.5" fill="none" stroke="${retColor}" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowCool)"/>
                    <path class="tvis-flow" style="${isRunning && !isDhwActive ? '' : 'display:none;'}" d="M 598.0 544.5 L 598.0 564.0" fill="none" stroke="${retColor}" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowCool)"/>
                    <path class="tvis-flow" style="${isRunning && !isDhwActive ? '' : 'display:none;'}" d="M 598.0 564.0 L 567.2 549.4 Q 560.0 546.0 552.9 542.2 L 535.0 532.6 Q 532.0 531.0 528.6 531.4 L 527.4 531.6 Q 524.0 532.0 520.9 533.4 L 499.2 543.6 Q 492.0 547.0 484.7 550.4 L 464.0 560.0" fill="none" stroke="${retColor}" stroke-width="4.0" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowCool)"/>
                    <circle cx="528" cy="508" r="4.0" fill="${flowColor}" stroke="rgba(15,23,42,0.9)" stroke-width="1.2"/>
                    <circle cx="598" cy="564" r="4.0" fill="${retColor}" stroke="rgba(15,23,42,0.9)" stroke-width="1.2"/>
                  </g>

                  <g style="${hasDhw ? '' : 'display:none;'}">
                    <rect x="744" y="418" width="12" height="84" rx="4" fill="rgba(10,16,28,0.82)" stroke="rgba(255,255,255,0.28)" stroke-width="1.2"/>
                    <rect x="745.5" y="${cylFillY}" width="9" height="${cylFillH}" rx="3" fill="${cylColor}" fill-opacity="0.95" filter="url(#tvisGlowWarm)"/>
                    <g transform="translate(750, 586)">
                      <rect x="-34" y="-12.5" width="68" height="25" rx="12.5" fill="rgba(10,16,28,0.94)" stroke="rgba(249,115,22,0.85)" stroke-width="1.5"/>
                      <text x="0" y="5" text-anchor="middle" fill="#fed7aa" font-size="14" font-weight="800">${hasCylinderSensor ? `${dhwCylTemp.toFixed(0)}°C` : `${dhwSet.toFixed(0)}°C`}</text>
                    </g>
                  </g>

                  <g style="${hasDiverter ? '' : 'display:none;'}">
                    <path d="M 843.0 476.0 L 843.0 514.0 Q 843.0 520.0 840.9 525.6 L 837.9 533.7 Q 836.0 539.0 831.0 541.5 L 829.0 542.5 Q 824.0 545.0 818.4 545.3 L 805.0 546.0" fill="none" stroke="#fbbf24" stroke-opacity="${divActive ? '0.40' : '0.26'}" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
                    <path class="tvis-flow" style="${divActive ? '' : 'display:none;'}" d="M 843.0 476.0 L 843.0 514.0 Q 843.0 520.0 840.9 525.6 L 837.9 533.7 Q 836.0 539.0 831.0 541.5 L 829.0 542.5 Q 824.0 545.0 818.4 545.3 L 805.0 546.0" fill="none" stroke="#fde047" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowWarm)"/>
                    <circle cx="843" cy="476" r="3.8" fill="${divActive ? '#fde047' : '#64748b'}" stroke="rgba(15,23,42,0.9)" stroke-width="1"/>
                  </g>
                </svg>

                <div class="tvis-node c-amber" style="left:16%;top:80%;">
                  <span class="tvis-hn-lbl">HEAT PUMP</span>
                  <strong>${hpValTxt}</strong>
                  <small>${this._escHtml(copTxt)}</small>
                </div>
                <div class="tvis-node c-cyan" style="left:48%;top:15%;">
                  <span class="tvis-hn-lbl">INDOOR</span>
                  <strong>${indoorAvg.toFixed(1)}°C</strong>
                  <small>Target ${activeTarget.toFixed(1)}°C</small>
                </div>
                ${hasDhw ? `
                <div class="tvis-node c-orange" style="left:82%;top:22%;">
                  <span class="tvis-hn-lbl">${hasDiverter ? 'DHW · IMMERSION' : 'HOT WATER'}</span>
                  <strong>${hasCylinderSensor ? `${dhwCylTemp.toFixed(0)}°C` : this._escHtml(dhwCost)}</strong>
                  <small>${divActive ? `Diverter ${divKw.toFixed(1)} kW` : this._escHtml(dhwCost)}</small>
                </div>` : ''}
                <div class="tvis-node c-green" style="left:82%;top:80%;">
                  <span class="tvis-hn-lbl">48H FORECAST</span>
                  <strong>${predTotalKwh.toFixed(1)} kWh</strong>
                  <small>${spfSeasonal ? `SPF ${Number(spfSeasonal).toFixed(2)}` : `${Number(tl.confidence_pct || 0)}% learned`}</small>
                </div>
              </div>
            </div>

            <div class="tvis-col tvis-col-right">${boxDhw}${boxFc}</div>
          </div>

          <div class="tvis-stacked-boxes">
            ${boxHp}${boxZone}${boxDhw}${boxFc}
          </div>

          ${roomPills ? `<div class="room-strip">${roomPills}</div>` : ''}
          ${this._renderHydraulicsStrip(live)}
        </div>
      `;
    }

    _buildForecastAccuracyChartSvg(tl) {
      const acc = (tl && tl.accuracy) || {};
      const hist = Array.isArray(acc.history) ? acc.history : [];
      if (hist.length < 2) {
        return `<div style="font-size:12px;color:var(--giq-text-lo);padding:10px 0;">Collecting hourly Forecast-vs-Actual points (${hist.length}/2 so far) — accuracy curves appear automatically after 2 hours.</div>`;
      }
      const W = 520, H = 126, padL = 34, padR = 12, padT = 12, padB = 22;
      const vals = [];
      hist.forEach((r) => {
        if (r.pred_t_in !== null && r.pred_t_in !== undefined) vals.push(Number(r.pred_t_in));
        if (r.actual_t_in !== null && r.actual_t_in !== undefined) vals.push(Number(r.actual_t_in));
      });
      const minV = vals.length ? Math.floor(Math.min(...vals) - 0.5) : 16;
      const maxV = vals.length ? Math.ceil(Math.max(...vals) + 0.5) : 23;
      const span = Math.max(1, maxV - minV);
      const xOf = (idx) => padL + (idx / Math.max(1, hist.length - 1)) * (W - padL - padR);
      const yOf = (v) => padT + (1 - (v - minV) / span) * (H - padT - padB);
      const buildLine = (key) => {
        const pts = [];
        hist.forEach((r, idx) => {
          if (r[key] !== null && r[key] !== undefined && Number.isFinite(Number(r[key]))) {
            pts.push(`${xOf(idx).toFixed(1)},${yOf(Number(r[key])).toFixed(1)}`);
          }
        });
        return pts.join(' ');
      };
      const predPts = buildLine('pred_t_in');
      const actPts = buildLine('actual_t_in');
      return `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;margin-top:6px;">
          <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="var(--giq-bdr-1)" />
          <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="var(--giq-bdr-2)" />
          <text x="${padL - 4}" y="${padT + 4}" text-anchor="end" fill="var(--giq-text-lo)" font-size="10">${maxV}°</text>
          <text x="${padL - 4}" y="${H - padB + 3}" text-anchor="end" fill="var(--giq-text-lo)" font-size="10">${minV}°</text>
          ${predPts ? `<polyline fill="none" stroke="#0284c7" stroke-width="2" stroke-dasharray="4 3" points="${predPts}" />` : ''}
          ${actPts ? `<polyline fill="none" stroke="#16a34a" stroke-width="2.4" points="${actPts}" />` : ''}
          <text x="${padL}" y="${H - 4}" fill="var(--giq-text-lo)" font-size="10">Last ${hist.length}h · Dashed Blue: Predicted T_in · Solid Green: Actual T_in</text>
        </svg>
      `;
    }

    _renderOverviewTab() {
      const { adapterName, caps } = this._getHeatPumpMeta();
      const fidelity = this._getSensorFidelity();
      const live = this._getLiveHeatPumpMetrics();

      const activeTarget = this._num('active_target_temp', 21.0);
      const activeMode = String(this._attr('active_target_temp', 'active_mode', 'Standard Rate'));
      const decisionSummary = String(this._attr('active_target_temp', 'decision_summary', ''));

      const hasLiveIndoor = this._hasValidEntity('indoor_temp');
      const indoorAvg = hasLiveIndoor
        ? this._num('indoor_temp', activeTarget)
        : Number(this._attr('predicted_hp', 'effective_indoor_temp_c', activeTarget));

      const hasLiveOutdoor = this._hasValidEntity('outdoor_temp');
      const outdoorTemp = hasLiveOutdoor
        ? this._num('outdoor_temp', 10.0)
        : Number(this._attr('predicted_hp', 'effective_outdoor_temp_c', 10.0));

      const hpModel = String(
        this._str('heatpump_model', '') ||
        this._attr('predicted_hp', 'heatpump_model', '') ||
        (this._wsMeta && this._wsMeta.heatpump_profile && this._wsMeta.heatpump_profile.name) ||
        'Vaillant aroTHERM plus 7kW'
      );
      const copA7W35 =
        this._attr('predicted_hp', 'cop_a7_w35', null) ??
        (this._wsMeta && this._wsMeta.heatpump_profile && this._wsMeta.heatpump_profile.cop_a7_w35);

      const predTotalKwh = this._num('predicted_hp', 0);
      const predOffpeak = this._attr('predicted_hp', 'today_offpeak_kwh', this._num('hp_offpeak_usage', 0));
      const predPeak = this._attr('predicted_hp', 'today_peak_kwh', this._num('hp_peak_usage', 0));

      const dhwCost = this._str('dhw_result', '—');
      const dhwStrat = String(this._attr('dhw_result', 'winning_strategy', 'Pending'));
      const dhwTime = String(this._attr('dhw_result', 'target_start_time', ''));
      const hasCylinderSensor = this._hasValidEntity('dhw_cylinder_temp') || Boolean(this._attr('dhw_result', 'has_cylinder_sensor', false));
      const dhwCylTemp = hasCylinderSensor
        ? (this._hasValidEntity('dhw_cylinder_temp') ? this._num('dhw_cylinder_temp', 0) : Number(this._attr('dhw_result', 'cylinder_temp_c', 0)))
        : 0;
      const dhwSet = this._num('dhw_setpoint', 50.0);
      const dhwScheduleMode = String(this._str('hp_dhw_schedule', this._attr('dhw_result', 'dhw_schedule_mode', 'Auto (Optimizer)')));

      const mpcOn = this._isOn('mpc_master_switch');
      const quarantineOn = this._isOn('hp_quarantine');
      const decayArmed = this._isOn('decay_cal_armed');
      const testActive = this._st('cal_test_active') ? this._isOn('cal_test_active') : Boolean(this._wsMeta && this._wsMeta.cal_test_active);
      const canControlMpc = !caps.is_advisory_only && (caps.supports_flow_temp_control || caps.supports_room_temp_control);

      const tAlerts = [];
      if (testActive) tAlerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Thermal Calibration Test Currently Active</div><div class="alert-sub">Automated envelope identification is running and will complete automatically at its scheduled deadline.</div></div></div>`);
      else if (decayArmed) tAlerts.push(`<div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Decay Test Armed for Sunset</div><div class="alert-sub">Heat pump will automatically pause at sunset to measure house Time Constant (Tau).</div></div></div>`);
      if (canControlMpc && this._st('mpc_master_switch') && !mpcOn) {
        const mpcTitle = caps.supports_flow_temp_control ? 'Smart Flow Control Disabled' : 'Smart Room Temp Control Disabled';
        tAlerts.push(`<div class="alert alert-red" data-toggle="mpc_master_switch"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">${mpcTitle}</div><div class="alert-sub">Heat pump is following its native controller. Tap here to enable GridIQ MPC.</div></div></div>`);
      }

      const roomPills = (this._config.rooms || []).map((rm) => {
        const s = this._hass && this._hass.states[rm.entity];
        if (!s || s.state === 'unknown' || s.state === 'unavailable') return '';
        const val = parseFloat(s.state);
        if (!Number.isFinite(val)) return '';
        const diff = val - activeTarget;
        return `<div class="rm-pill ${diff <= -0.7 ? 'rm-cool' : diff >= 0.7 ? 'rm-warm' : ''}"><span>${this._escHtml(rm.name)}</span><strong>${val.toFixed(1)}°</strong></div>`;
      }).filter(Boolean).join('');

      const tempDiff = indoorAvg - activeTarget;
      const isRunning = live.hasPowerSensor && live.elecKw > 0.08;
      const opLabel = live.opMode.charAt(0).toUpperCase() + live.opMode.slice(1);

      let statusPillCls = 'pill-green';
      let statusText = 'Standby';
      if (live.hasPowerSensor) {
        statusPillCls = isRunning ? 'pill-amber' : 'pill-green';
        statusText = isRunning
          ? `${this._escHtml(opLabel)} · ${live.elecKw.toFixed(2)} kW${live.liveCop !== null ? ` · COP ${live.liveCop.toFixed(1)}` : ''}`
          : 'Standby';
      } else {
        statusPillCls = 'pill-cyan';
        statusText = live.predNowKw !== null && live.predNowKw > 0.08
          ? `Est. Now · ${live.predNowKw.toFixed(2)} kW`
          : 'Est. Standby';
      }

      let livePerfLabel = 'LIVE HEAT PUMP';
      let livePerfVal = 'Standby';
      let livePerfCls = 'teal';
      const livePerfSubParts = [];

      if (live.liveCop !== null) {
        livePerfLabel = 'LIVE MEASURED COP';
        livePerfVal = `COP ${live.liveCop.toFixed(2)}`;
        livePerfCls = 'green';
        if (live.thermalKw !== null && isRunning) livePerfSubParts.push(`Heat <strong>${live.thermalKw.toFixed(2)} kW</strong>`);
        if (live.flowTempC !== null) livePerfSubParts.push(`Flow <strong>${live.flowTempC.toFixed(1)}°C</strong>`);
      } else if (live.hasPowerSensor) {
        livePerfVal = isRunning ? `${live.elecKw.toFixed(2)} kW` : 'Standby';
        livePerfCls = isRunning ? 'amber' : 'teal';
        if (live.flowTempC !== null) livePerfSubParts.push(`Flow <strong>${live.flowTempC.toFixed(1)}°C</strong>`);
        if (copA7W35) livePerfSubParts.push(`Rated COP <strong>${Number(copA7W35).toFixed(1)}</strong>`);
      } else {
        livePerfLabel = 'ESTIMATED LOAD NOW';
        livePerfVal = live.predNowKw !== null ? `${live.predNowKw.toFixed(2)} kW` : '—';
        livePerfCls = 'cyan';
        if (copA7W35) livePerfSubParts.push(`Rated COP <strong>${Number(copA7W35).toFixed(1)}</strong>`);
        livePerfSubParts.push('Add HP power meter for live');
      }

      const shortAdapter = adapterName
        .replace(' (No Control — Forecast & Battery Reserve)', '')
        .replace(' (eBUSd / MQTT)', ' eBUSd')
        .replace(' Home Assistant Heat Pump', ' HA');

      const ctrlStateLabel = caps.is_advisory_only
        ? 'Autonomous'
        : (canControlMpc ? (mpcOn ? (caps.supports_flow_temp_control ? 'MPC Flow' : 'MPC Room') : 'Native Auto') : 'Read-Only');
      const ctrlStateCls = caps.is_advisory_only ? 'cyan' : (mpcOn ? 'purple' : 'green');
      const ctrlSub = caps.is_advisory_only
        ? `HP Reserve: <strong>${quarantineOn ? 'Protected' : 'Off'}</strong> · ${this._escHtml(fidelity.level)} (${Number(fidelity.active_count)}/${Number(fidelity.total_count)} sensors)`
        : `HP Reserve: <strong>${quarantineOn ? 'Protected' : 'Off'}</strong> · ${this._escHtml(shortAdapter)}`;

      const dhwQuickBoostHtml = caps.supports_dhw_boost && dhwScheduleMode !== 'None / Separate'
        ? `<button type="button" class="act-btn dhw-quick-btn" data-btn-key="btn_boost_dhw" data-svc="gridiq.boost_dhw" data-label="Boost" data-tip="Trigger an immediate DHW cylinder charge to ${dhwSet.toFixed(0)}°C."><span class="act-lbl">Boost</span></button>`
        : '';

      const cleanDhwStrat = this._escHtml(
        dhwStrat
          .replace(' (Off-Peak Tariff)', '')
          .replace(' (Night Tariff)', '')
          .replace(' (Day / Battery)', '')
      );
      const dhwSub = dhwScheduleMode === 'None / Separate'
        ? 'Separate water heater · Excluded from HP forecast'
        : `${cleanDhwStrat}${dhwTime ? ` @ ${this._escHtml(dhwTime.slice(0, 5))}` : ''}${hasCylinderSensor && dhwCylTemp > 0 ? ` · <strong>${dhwCylTemp.toFixed(0)}°C</strong>` : ''}`;

      if (this._thermalViewMode === 'visual') {
        return this._renderVisualOverviewTab({
          tAlerts, hasLiveIndoor, indoorAvg, activeTarget, activeMode, outdoorTemp, hasLiveOutdoor,
          hpModel, copA7W35, predTotalKwh, predOffpeak, predPeak, dhwCost, dhwSub, dhwQuickBoostHtml,
          hasCylinderSensor, dhwCylTemp, dhwSet, dhwScheduleMode, live, isRunning, roomPills,
          ctrlStateLabel, ctrlSub,
        });
      }

      const heroPillHtml = hasLiveIndoor
        ? `<span class="var-pill ${Math.abs(tempDiff) <= 0.4 ? 'var-ahead' : 'var-neutral'}">${tempDiff > 0 ? '+' : ''}${tempDiff.toFixed(1)}°C vs Target</span>`
        : `<span class="var-pill var-neutral" data-tip="Map an Indoor Temperature sensor in GridIQ Options to replace modelled indoor temperature with live telemetry.">Modelled Indoor</span>`;

      return `
        ${this._renderThermalViewSubbar()}
        ${tAlerts.length ? `<div class="alerts-stack">${tAlerts.join('')}</div>` : ''}
        <div class="overview-cockpit">
          <div class="hero-card">
            <div class="hero-top">
              <div>
                <div class="hero-eyebrow">${hasLiveIndoor ? 'INDOOR THERMAL MASS (T_IN)' : 'INDOOR THERMAL MASS (MODELLED)'}</div>
                <div class="hero-soc">${hasLiveIndoor ? '' : '~'}${indoorAvg.toFixed(1)}°C <span class="hero-kwh">/ Target ${activeTarget.toFixed(1)}°C</span></div>
              </div>
              <div class="hero-pills">
                ${heroPillHtml}
                <div class="status-pill ${statusPillCls}"><span class="pill-pulse"></span>${statusText}</div>
              </div>
            </div>
            <div class="hero-footer" style="margin-top:12px;">
              <span>Mode: <strong>${this._escHtml(activeMode)}</strong></span>
              <span>Outdoor: <strong>${outdoorTemp.toFixed(1)}°C</strong>${hasLiveOutdoor ? '' : ' (Weather)'}</span>
              ${live.flowTempC !== null && live.returnTempC !== null ? `<span>Flow / Ret: <strong>${live.flowTempC.toFixed(1)}° / ${live.returnTempC.toFixed(1)}°C</strong></span>` : (live.flowTempC !== null ? `<span>Flow: <strong>${live.flowTempC.toFixed(1)}°C</strong></span>` : '')}
              <span>Unit: <strong>${this._escHtml(hpModel)}</strong></span>
            </div>
          </div>
          <div class="stats-grid">
            <div class="stat-tile" data-tip="Predicted electrical energy required by the heat pump today across off-peak and peak windows."><div class="stat-label">TODAY HP FORECAST</div><div class="stat-val amber">${predTotalKwh.toFixed(1)} kWh</div><div class="stat-sub">Off-Peak <strong>${Number(predOffpeak).toFixed(1)}</strong> · Peak <strong>${Number(predPeak).toFixed(1)} kWh</strong></div></div>
            <div class="stat-tile" data-tip="Daily domestic hot water cost and timing (autonomous schedule or GridIQ optimizer)."><div class="dhw-head-row"><span class="stat-label">HOT WATER (DHW)</span>${dhwQuickBoostHtml}</div><div class="stat-val blue">${dhwScheduleMode === 'None / Separate' ? 'Excluded' : this._escHtml(dhwCost)}</div><div class="stat-sub">${dhwSub}</div></div>
            <div class="stat-tile" data-tip="${live.liveCop !== null ? 'Live measured COP calculated from thermal heat output ÷ electrical power.' : 'Live heat pump power and efficiency telemetry. Adding Flow Temp or Thermal Output sensors in Options improves COP accuracy.'}"><div class="stat-label">${livePerfLabel}</div><div class="stat-val ${livePerfCls}">${livePerfVal}</div><div class="stat-sub">${livePerfSubParts.join(' · ')}</div></div>
            <div class="stat-tile"${decisionSummary ? ` data-tip="${this._escHtml(decisionSummary)}"` : ''}><div class="stat-label">CONTROL & RESERVE</div><div class="stat-val ${ctrlStateCls}">${ctrlStateLabel}</div><div class="stat-sub">${ctrlSub}</div></div>
          </div>
          ${roomPills ? `<div class="room-strip">${roomPills}</div>` : ''}
          ${this._renderHydraulicsStrip(live)}
        </div>
      `;
    }
	_renderTuningTab() {
      const { adapterName, caps } = this._getHeatPumpMeta();
      const mpcOn = this._isOn('mpc_master_switch'), quarantineOn = this._isOn('hp_quarantine');
      const dhwAutoOn = this._isOn('dhw_auto_schedule');

      const hpModel = this._str('heatpump_model', 'Vaillant aroTHERM plus 7kW');
      const modelOpts = (this._st('heatpump_model')?.attributes?.options) || [
        'Vaillant aroTHERM plus 5kW',
        'Vaillant aroTHERM plus 7kW',
        'Vaillant aroTHERM plus 10kW',
        'Vaillant aroTHERM plus 12kW',
        'Mitsubishi Ecodan 8.5kW (R32)',
        'Mitsubishi Ecodan 11.2kW (R32)',
        'Daikin Altherma 3 8kW (R32)',
        'Samsung EHS Mono HT 8kW (R32)',
        'Grant Aerona³ 10kW (R32)',
        'Generic / Custom ASHP',
      ];

      const wsProfile = (this._wsMeta && this._wsMeta.heatpump_profile) || {};
      const isCustomProfile =
        hpModel.toLowerCase().includes('generic') ||
        hpModel.toLowerCase().includes('custom') ||
        Boolean(this._attr('predicted_hp', 'profile_is_custom', wsProfile.is_custom));

      const ratedKw = Number(
        this._attr('predicted_hp', 'rated_output_kw', wsProfile.max_output_kw ?? this._num('hp_max_output', 7.0))
      );
      const minElecW = Number(this._attr('predicted_hp', 'min_elec_w', wsProfile.min_elec_w ?? 350));
      const refrigerant = String(this._attr('predicted_hp', 'refrigerant', wsProfile.refrigerant || 'R290'));
      const copA7W35 = Number(this._attr('predicted_hp', 'cop_a7_w35', wsProfile.cop_a7_w35 ?? 4.8));
      const copSource = String(this._attr('predicted_hp', 'cop_data_source', wsProfile.data_source || 'Manufacturer EN 14511 Datasheet'));
      const copAnchors = String(this._attr('predicted_hp', 'cop_en14511_anchors', wsProfile.en14511_anchors || ''));
      const copSpecTip = copAnchors ? `Source: ${copSource} — Anchors: ${copAnchors}. Switch to Generic / Custom ASHP to override capacity manually.` : `Source: ${copSource}. Switch to Generic / Custom ASHP to override capacity manually.`;

      const roomMod = this._str('hp_room_mod', 'Active'), modOpts = (this._st('hp_room_mod')?.attributes?.options) || ['Active', 'Expanded', 'Inactive'];
      const dhwSched = this._str('hp_dhw_schedule', 'Auto (Optimizer)');
      const dhwSchedOpts = (this._st('hp_dhw_schedule')?.attributes?.options) || [
        'Auto (Optimizer)',
        'Off-Peak (Night)',
        'Morning (06:00)',
        'Midday (13:00)',
        'Evening (17:00)',
        'None / Separate',
      ];
      const diverterTarget = this._str('diverter_boost_target', 'Heater 1'), diverterOpts = (this._st('diverter_boost_target')?.attributes?.options) || ['Heater 1', 'Heater 2'];

      const tOffpeak = this._num('target_temp_offpeak', 21.5), tDay = this._num('target_temp_day', 21.0), tCool = this._num('target_temp_cooling', 23.0);
      const curve = this._num('hp_heating_curve', 0.4), cutoff = this._num('hp_summer_cutoff', 17.0), maxOut = this._num('hp_max_output', 7.0);
      const designHtc = this._num('design_htc', 350);
      const dhwSet = this._num('dhw_setpoint', 50.0), dhwVol = this._num('dhw_volume', 300);

      const canControlMpc = !caps.is_advisory_only && (caps.supports_flow_temp_control || caps.supports_room_temp_control);
      const canControlDhw = !caps.is_advisory_only && (caps.supports_dhw_boost || caps.supports_dhw_setpoint_write || caps.supports_diverter_boost);
      const showHeatingCurve = caps.supports_heating_curve_write || caps.is_advisory_only;
      const showDhwSizing = dhwSched !== 'None / Separate';

      const tuningActions = [
        { btnKey: 'btn_predict_hp', svc: 'gridiq.predict_heatpump_load', label: 'Predict HP', color: '#FF7043', tip: 'Re-runs the 24-hour thermal envelope & weather forecast heat pump demand model.', svg: '<svg viewBox="0 0 24 24"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>' },
        { btnKey: 'btn_optimize_dhw', svc: 'gridiq.optimize_dhw', label: 'Optimize DHW', color: '#29B6F6', tip: 'Recalculates daily hot water demand and cost for the active DHW schedule.', svg: '<svg viewBox="0 0 24 24"><path d="M12 2c-5.33 4.55-8 8.48-8 11.8 0 4.98 3.8 8.2 8 8.2s8-3.22 8-8.2c0-3.32-2.67-7.25-8-11.8z"/></svg>' },
      ];
      if (caps.supports_dhw_boost && showDhwSizing) {
        tuningActions.push({
          btnKey: 'btn_boost_dhw',
          svc: 'gridiq.boost_dhw',
          label: 'Boost DHW',
          color: '#FF5252',
          tip: 'Forces the heat pump to heat the DHW cylinder to target setpoint immediately.',
          svg: '<svg viewBox="0 0 24 24"><path d="M13.5 5.5c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zM9.8 8.9L7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.1-2 .6-3C14.8 12 16.8 13 19 13v-2c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1L6 8.3V13h2V9.6l1.8-.7"/></svg>',
        });
      }

      const shortAdapter = adapterName
        .replace(' (No Control — Forecast & Battery Reserve)', '')
        .replace(' (myVAILLANT / MELCloud / Daikin / NIBE / Samsung / Panasonic)', '');
      const capacityCardHtml = isCustomProfile
        ? `<div class="ctrl-box no-mb"><div class="slider-top"><span class="ctrl-label">HP Thermal Capacity</span><span class="slider-val amber" data-fmt="kw">${maxOut.toFixed(1)} kW</span></div><input type="range" min="3" max="16" step="0.5" value="${maxOut}" data-slider="hp_max_output" /></div>`
        : `<div class="stat-tile" data-tip="${this._escHtml(copSpecTip)}"><div class="stat-label">EN 14511 PROFILE SPECS</div><div class="stat-val amber" style="font-size:18px;">${ratedKw.toFixed(1)} kW · COP ${copA7W35.toFixed(2)}</div><div class="stat-sub">Min Mod: <strong>${minElecW.toFixed(0)} W</strong> · ${this._escHtml(refrigerant)} · ${this._escHtml(shortAdapter)}</div><div class="stat-sub" style="margin-top:2px;font-size:10px;opacity:0.75;">Source: ${this._escHtml(copSource)}</div></div>`;

      return `
        <div class="thermal-charts-stack">
          ${this._buildThermalChartsSvg(caps)}
        </div>

        <div class="sec-head">Thermal & DHW Switches</div>
        <div class="ctrl-grid-3">
          ${canControlMpc ? `<div class="toggle-card ${mpcOn ? 'on-purple' : ''}" data-toggle="mpc_master_switch"><div><div class="ctrl-title">${caps.supports_flow_temp_control ? 'MPC AI Flow Control' : 'MPC Room Temp Control'}</div><div class="ctrl-sub">${mpcOn ? (caps.supports_flow_temp_control ? 'Active (Modulating Flow)' : 'Active (Target Setpoint)') : 'Disabled (Native Auto)'}</div></div><div class="switch ${mpcOn ? 'checked' : ''}"></div></div>` : ''}
          <div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine"><div><div class="ctrl-title">HP Battery Reserve</div><div class="ctrl-sub">${quarantineOn ? 'Active (Runway Protected)' : 'Disabled'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>
          ${canControlDhw ? `<div class="toggle-card ${dhwAutoOn ? 'on-green' : ''}" data-toggle="dhw_auto_schedule"><div><div class="ctrl-title">DHW Auto-Schedule</div><div class="ctrl-sub">${dhwAutoOn ? 'Enabled' : 'Disabled'}</div></div><div class="switch ${dhwAutoOn ? 'checked' : ''}"></div></div>` : ''}
        </div>

        <div class="sec-head">Heat Pump COP Performance Profile (Forecasting Physics)</div>
        <div class="ctrl-grid-3">
          <div class="ctrl-box no-mb" data-tip="Select your heat pump model's EN 14511 COP curve for daily electricity demand forecasting (works with any Control Integration, including Autonomous / Monitor-Only).">
            <label class="ctrl-label">COP Performance Profile</label>
            <select class="ctrl-select" data-select="heatpump_model">${modelOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === hpModel ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select>
          </div>
          ${capacityCardHtml}
        </div>

        <div class="sec-head">${caps.is_advisory_only ? 'Autonomous Controller Model Inputs' : 'Target Temperatures & Weather Compensation'}</div>
        <div class="sliders-grid-3">
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">${caps.is_advisory_only ? 'Off-Peak Target (Model)' : 'Off-Peak Boost Temp'}</span><span class="slider-val amber" data-fmt="temp">${tOffpeak.toFixed(1)}°C</span></div><input type="range" min="18" max="24" step="0.5" value="${tOffpeak}" data-slider="target_temp_offpeak" /></div>
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">${caps.is_advisory_only ? 'Standard Day Temp (Model)' : 'Standard Day Temp'}</span><span class="slider-val green" data-fmt="temp">${tDay.toFixed(1)}°C</span></div><input type="range" min="17" max="23" step="0.5" value="${tDay}" data-slider="target_temp_day" /></div>
          ${caps.supports_cooling ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Cooling Target Temp</span><span class="slider-val cyan" data-fmt="temp">${tCool.toFixed(1)}°C</span></div><input type="range" min="20" max="27" step="0.5" value="${tCool}" data-slider="target_temp_cooling" /></div>` : ''}
          ${showHeatingCurve ? `<div class="ctrl-box" data-tip="${caps.is_advisory_only ? 'Match the weather-compensation heating curve set on your heat pump controller so GridIQ predicts flow temperature and COP accurately.' : 'Weather-compensation slope controlling flow temperature versus outdoor temperature.'}"><div class="slider-top"><span class="ctrl-label">${caps.is_advisory_only ? 'Heating Curve (Model)' : 'Heating Curve'}</span><span class="slider-val purple" data-fmt="eff2">${curve.toFixed(2)}</span></div><input type="range" min="0.1" max="1.2" step="0.05" value="${curve}" data-slider="hp_heating_curve" /></div>` : ''}
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Summer Cutoff (OT)</span><span class="slider-val amber" data-fmt="temp">${cutoff.toFixed(1)}°C</span></div><input type="range" min="12" max="22" step="0.5" value="${cutoff}" data-slider="hp_summer_cutoff" /></div>
          ${caps.supports_room_modulation_select ? `<div class="ctrl-box"><label class="ctrl-label">Room Temp Modulation</label><select class="ctrl-select" data-select="hp_room_mod">${modOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === roomMod ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
        </div>

        <div class="sec-head">Hot Water (DHW) Settings</div>
        <div class="sliders-grid-3">
          ${this._st('hp_dhw_schedule') ? `<div class="ctrl-box" data-tip="Choose Auto (Optimizer) for cheapest-cost scheduling, match your autonomous heat pump's internal DHW timer slot, or select None / Separate if hot water is heated independently."><label class="ctrl-label">DHW Schedule Mode</label><select class="ctrl-select" data-select="hp_dhw_schedule">${dhwSchedOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === dhwSched ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
          ${showDhwSizing ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">DHW Target Setpoint</span><span class="slider-val red" data-fmt="temp">${dhwSet.toFixed(0)}°C</span></div><input type="range" min="40" max="60" step="1" value="${dhwSet}" data-slider="dhw_setpoint" /></div>` : ''}
          ${showDhwSizing ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Cylinder Volume</span><span class="slider-val blue" data-fmt="liters">${dhwVol.toFixed(0)} L</span></div><input type="range" min="150" max="500" step="10" value="${dhwVol}" data-slider="dhw_volume" /></div>` : ''}
          ${showDhwSizing && caps.supports_diverter_boost ? `<div class="ctrl-box"><label class="ctrl-label">Solar Diverter Element</label><select class="ctrl-select" data-select="diverter_boost_target">${diverterOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === diverterTarget ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
        </div>

        <div class="sec-head">Thermal Actions</div>
        <div class="actions-row-5">
          ${tuningActions.map((a) => `<button class="act-btn" data-btn-key="${this._escHtml(a.btnKey)}" data-svc="${this._escHtml(a.svc)}" data-label="${this._escHtml(a.label)}" data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`).join('')}
        </div>

        ${this._renderAdapterLogDrawer('thermal')}
      `;
    }

    _renderCalibrationTab() {
      const { adapterName, caps } = this._getHeatPumpMeta();
      const fidelity = this._getSensorFidelity();
      const live = this._getLiveHeatPumpMetrics();
      const tl = this._getThermalLearnerMeta();
      const samples = (tl && tl.samples) || {};
      const spf = (tl && tl.spf) || {};
      const insul = tl && tl.insulation_rating;
      const acc = (tl && tl.accuracy) || {};

      // Use active learned HTC consistently with Overview, alongside static Design Baseline
      const designHtc = this._num('design_htc', 350);
      const htc = Number(tl.htc_w_k || this._attr('predicted_hp', 'effective_htc_w_k', this._num('home_htc', designHtc)));
      const tau = Number(tl.tau_hours || (this._st('home_tau') ? this._num('home_tau', 94) : Number((this._wsMeta && this._wsMeta.home_tau) || 94)));
      const thermalMass = (tau * htc) / 1000.0;
      const kEmit = Number(tl.k_emit_w_k || 800);
      const deadtime = Number(tl.emitter_deadtime_min || 30);
      const solarGain = Number(this._st('solar_gain_coeff') ? this._num('solar_gain_coeff', tl.solar_gain_gamma || 330) : (tl.solar_gain_gamma || 330));
      const calStatus = this._str('solar_calibrator_status', 'Idle');
      const solarCalArmed = this._isOn('solar_cal_armed');
      const calAlpha = this._num('solar_cal_alpha', 0.5);

      const fmtMae = (bucket, field, unit) => {
        const v = bucket && bucket[field];
        return v !== null && v !== undefined && Number.isFinite(Number(v)) ? `${Number(v).toFixed(2)}${unit}` : '—';
      };
      const acc1h = fmtMae(acc.last_1h, 'temp_mae_c', '°');
      const acc4h = fmtMae(acc.last_4h, 'temp_mae_c', '°');
      const acc8h = fmtMae(acc.last_8h, 'temp_mae_c', '°');
      const acc24h = fmtMae(acc.last_24h, 'temp_mae_c', '°');
      const kwh24h = fmtMae(acc.last_24h, 'kwh_mae', ' kWh');

      const tauRuns = (this._attr('tau_history', 'runs', null) || (this._wsMeta && this._wsMeta.tau_runs) || []).slice(-6).reverse();
      const solarRuns = (this._attr('solar_gain_history', 'runs', null) || (this._wsMeta && this._wsMeta.solar_gain_runs) || []).slice(-6).reverse();

      const canDecay = !caps.is_advisory_only && (caps.supports_room_temp_control || caps.supports_flow_temp_control);
      const canStep = !caps.is_advisory_only && caps.supports_room_temp_control;
      const canEmitter = !caps.is_advisory_only && caps.supports_flow_temp_control;

      const shortAdapter = adapterName
        .replace(' (No Control — Forecast & Battery Reserve)', '')
        .replace(' Home Assistant Heat Pump', ' HA');

      const paramCards = [
        {
          label: 'HEAT LOSS (HTC)',
          val: `${htc.toFixed(0)} W/°C`,
          sub: `Design baseline ${designHtc.toFixed(0)} W/°C`,
          cur: Number(samples.htc || 0),
          target: 15,
          cls: 'purple',
          tip: 'Steady-state building heat loss per °C indoor-outdoor difference (updates when ΔT ≥ 5°C).',
        },
        {
          label: 'THERMAL MASS (TAU)',
          val: `${tau.toFixed(0)} h`,
          sub: `Stored ${thermalMass.toFixed(1)} kWh/°C`,
          cur: Number(samples.tau || 0),
          target: 8,
          cls: 'blue',
          tip: 'Building cooling time constant learned passively during quiet unheated coasting periods.',
        },
        {
          label: 'EMITTER OUTPUT',
          val: `${kEmit.toFixed(0)} W/°C`,
          sub: 'UFH / radiator gain',
          cur: Number(samples.k_emit || 0),
          target: 10,
          cls: 'amber',
          tip: 'Effective heat transfer rate from water flow temperature into the indoor space.',
        },
        {
          label: 'EMITTER LAG',
          val: `${deadtime.toFixed(0)} min`,
          sub: 'Cold-start deadtime',
          cur: Number(samples.deadtime || 0),
          target: 5,
          cls: 'teal',
          tip: 'Delay between heat pump startup and measurable indoor temperature rise.',
        },
        {
          label: 'SOLAR GAIN (GAMMA)',
          val: `${solarGain.toFixed(0)} W/kW`,
          sub: `Calibrator: ${calStatus}`,
          cur: Number(samples.gamma || 0),
          target: 6,
          cls: 'green',
          tip: 'Passive solar warmth entering windows per kW of PV generation.',
        },
      ];

      const paramCardsHtml = paramCards.map((p) => {
        const pct = Math.max(0, Math.min(100, Math.round((p.cur / Math.max(1, p.target)) * 100)));
        return `
          <div class="tcal-param-card" data-tip="${this._escHtml(p.tip)}">
            <div class="tcal-param-top">
              <span class="stat-label">${p.label}</span>
              <span class="tcal-param-cnt">${p.cur}/${p.target}</span>
            </div>
            <div class="tcal-param-val ${p.cls}">${p.val}</div>
            <div class="tcal-param-sub">${this._escHtml(p.sub)}</div>
            <div class="tcal-pbar"><div class="tcal-pbar-fill ${p.cls}" style="width:${pct}%"></div></div>
          </div>
        `;
      }).join('');

      const spfToday = spf.today && spf.today.spf ? Number(spf.today.spf).toFixed(2) : '—';
      const spf7d = spf.last_7d && spf.last_7d.spf ? Number(spf.last_7d.spf).toFixed(2) : '—';
      const spfSeas = spf.seasonal && spf.seasonal.spf ? Number(spf.seasonal.spf).toFixed(2) : '—';
      const spfSpace = spf.seasonal && spf.seasonal.space_spf ? Number(spf.seasonal.space_spf).toFixed(2) : (live.copHc !== null ? live.copHc.toFixed(2) : '—');
      const spfDhw = spf.seasonal && spf.seasonal.dhw_spf ? Number(spf.seasonal.dhw_spf).toFixed(2) : (live.copHwc !== null ? live.copHwc.toFixed(2) : '—');
      const unitCopTxt = (live.copHc !== null || live.copHwc !== null)
        ? ` · Unit HC ${live.copHc !== null ? live.copHc.toFixed(2) : '—'} / DHW ${live.copHwc !== null ? live.copHwc.toFixed(2) : '—'}`
        : '';

      const learnerDashboardHtml = `
        <div class="tcal-hero-card">
          <div class="tcal-hero-head">
            <div>
              <div class="stat-label" style="margin-bottom:3px;">PASSIVE BACKGROUND THERMAL LEARNER &amp; ROLLING SPF</div>
              <div class="tcal-hero-status">
                ${this._escHtml(tl.status || 'Learning active (works automatically with your heat pump controller)')}
                ${tl.disturbance_reason ? `<span class="tcal-dist-pill">Last gate: ${this._escHtml(tl.disturbance_reason)}</span>` : ''}
              </div>
            </div>
            <span class="status-pill ${tl.enabled === false ? 'pill-amber' : 'pill-green'}">${Number(tl.confidence_pct || 0)}% Confidence · ${Number(tl.total_samples || 0)} samples</span>
          </div>

          <div class="tcal-param-grid">${paramCardsHtml}</div>

          <div class="tcal-spf-strip">
            <div class="tcal-spf-tile">
              <span class="stat-label">TODAY / 7D / SEASONAL SPF</span>
              <div class="tcal-spf-val green">${spfToday} <span class="tvis-sub-inline">/ ${spf7d} / ${spfSeas}</span></div>
            </div>
            <div class="tcal-spf-tile">
              <span class="stat-label">SPACE vs DHW SPF</span>
              <div class="tcal-spf-val cyan">${spfSpace} <span class="tvis-sub-inline">/ ${spfDhw}</span></div>
              ${unitCopTxt ? `<div class="tcal-param-sub">${unitCopTxt.slice(3)}</div>` : ''}
            </div>
            <div class="tcal-spf-tile">
              <span class="stat-label">FORECAST ERROR (MAE)</span>
              <div class="tcal-spf-val teal">1h: ${acc1h} · 4h: ${acc4h} · 8h: ${acc8h}</div>
              <div class="tcal-param-sub">24h Temp ${acc24h} · Energy ${kwh24h}</div>
            </div>
            ${insul ? `
            <div class="tcal-spf-tile">
              <span class="stat-label">INSULATION GRADE</span>
              <div class="tcal-spf-val purple">Grade ${this._escHtml(insul.grade)}</div>
              <div class="tcal-param-sub">${Number(insul.w_per_m2_k || 0).toFixed(2)} W/m²·°C</div>
            </div>` : ''}
          </div>

          ${this._buildForecastAccuracyChartSvg(tl)}

          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
            <button type="button" class="pill-btn" data-tl-toggle="${tl.enabled === false ? 'on' : 'off'}" ${this._tlBusy ? 'disabled' : ''}>${tl.enabled === false ? 'Resume Passive Learning' : 'Pause Passive Learning'}</button>
            <button type="button" class="pill-btn" data-tl-bootstrap ${this._tlBusy ? 'disabled' : ''}>Scan 14d History</button>
            <button type="button" class="pill-btn" data-tl-reset ${this._tlBusy ? 'disabled' : ''}>Reset Learned Model</button>
          </div>
        </div>
      `;

      const coreSensorBadges = [
        { key: 'outdoor_temp', label: 'Outdoor Temp', tip: 'Anchors live heat-loss calculation to local outdoor temperature.' },
        { key: 'indoor_temp', label: 'Indoor Temp', tip: 'Seeds thermal mass simulation and unlocks passive Solar Gain calibration.' },
        { key: 'hp_power', label: 'HP Power Meter', tip: 'Displays live draw and enables Actual vs. Predicted HP pace tracking.' },
        { key: 'flow_temp', label: 'Flow Temp', tip: 'Anchors current-hour EN 14511 COP calculation to measured flow temperature.' },
        { key: 'dhw_temp', label: 'Cylinder Temp', tip: 'Uses exact live tank delta for DHW kWh sizing.' },
        { key: 'thermal_power', label: 'Thermal Output', tip: 'Enables live measured COP (sensor or Zero-ML Flow × ΔT physics).' },
      ];
      const extFlags = fidelity.extended || {};
      const extSensorBadges = [
        { key: 'return_temp', label: 'Return Temp', tip: 'Enables live ΔT and Zero-ML thermal output calculation.' },
        { key: 'flow_rate', label: 'Flow Rate (l/h)', tip: 'Building circuit water flow used for Zero-ML thermal output fallback.' },
        { key: 'compressor', label: 'Compressor Load', tip: 'Gates live COP when compressor is running (> 0%).' },
        { key: 'flow_target', label: 'Controller Target', tip: 'Records the OEM controller flow target as Shadow Mode baseline.' },
        { key: 'unit_cop', label: 'Unit COP (HC/DHW)', tip: 'Seasonal space and hot water COP reported by the heat pump.' },
        { key: 'diagnostics', label: 'Unit Diagnostics', tip: 'Water pressure, energy integral, compressor hours and starts.' },
      ];

      const calActions = [
        {
          btnKey: 'btn_start_decay_test',
          svc: 'gridiq.predict_heatpump_load',
          label: 'Decay Test',
          color: '#42A5F5',
          enabled: canDecay,
          tip: canDecay
            ? 'Arms an overnight passive cooling test at sunset to measure building Time Constant (Tau).'
            : `Unavailable in ${shortAdapter} mode — requires controllable heat pump access to pause heating overnight.`,
          svg: '<svg viewBox="0 0 24 24"><path d="M22 11h-4.17l3.24-3.24-1.41-1.42L15 11h-2V9l4.66-4.66-1.42-1.41L13 6.17V2h-2v4.17L7.76 2.93 6.34 4.34 11 9v2H9L4.34 6.34 2.93 7.76 6.17 11H2v2h4.17l-3.24 3.24 1.41 1.42L9 13h2v2l-4.66 4.66 1.42 1.41L11 17.83V22h2v-4.17l3.24 3.24 1.41-1.42L13 15v-2h2l4.66 4.66 1.41-1.42L17.83 13H22z"/></svg>',
        },
        {
          btnKey: 'btn_run_step_test',
          svc: 'gridiq.predict_heatpump_load',
          label: 'Step Test',
          color: '#CE93D8',
          enabled: canStep,
          tip: canStep
            ? 'Forces a 2-hour heating boost to measure house thermal mass step response, then restores original settings.'
            : `Unavailable in ${shortAdapter} mode — requires a controllable room climate entity.`,
          svg: '<svg viewBox="0 0 24 24"><path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/></svg>',
        },
        {
          btnKey: 'btn_run_emitter_test',
          svc: 'gridiq.predict_heatpump_load',
          label: 'Emitter Test',
          color: '#00E676',
          enabled: canEmitter,
          tip: canEmitter
            ? 'Holds 35°C flow temperature for 2 hours to calibrate radiator/UFH emitter output, then restores original settings.'
            : `Unavailable in ${shortAdapter} mode — requires direct flow temperature setpoint control.`,
          svg: '<svg viewBox="0 0 24 24"><path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-8 14H9V7h2v10zm4 0h-2V7h2v10z"/></svg>',
        },
      ];

      const wrapCalAcc = (key, title, summary, bodyHtml, tone = '') => {
        const isOpen = Boolean(this._calAccOpen && this._calAccOpen[key]);
        return `
          <div class="tcal-acc ${isOpen ? 'open' : ''}">
            <button type="button" class="tcal-acc-head" data-cal-acc="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
              <div class="tcal-acc-left">
                <span class="tcal-acc-title">${title}</span>
                <span class="tcal-acc-sum ${tone}">${summary}</span>
              </div>
              <span class="tcal-acc-chev">${isOpen ? '▴' : '▾'}</span>
            </button>
            ${isOpen ? `<div class="tcal-acc-body">${bodyHtml}</div>` : ''}
          </div>
        `;
      };

      const physicsBody = `
        <div class="tcal-subhead">Core Thermal Sensors (${Number(fidelity.active_count)}/${Number(fidelity.total_count)} · ${this._escHtml(shortAdapter)})</div>
        <div class="fidelity-strip" style="margin-bottom:12px;">
          ${coreSensorBadges.map((b) => {
            const on = Boolean(fidelity[b.key]);
            return `<span class="fid-pill ${on ? 'fid-on' : 'fid-off'}" data-tip="${this._escHtml(b.tip)}">${on ? '●' : '○'} ${this._escHtml(b.label)}</span>`;
          }).join('')}
        </div>
        <div class="tcal-subhead">Extended Heat Pump Telemetry (${Number(fidelity.extended_count || 0)}/${Number(fidelity.extended_total || 6)} · eBUSd / MQTT)</div>
        <div class="fidelity-strip" style="margin-bottom:14px;">
          ${extSensorBadges.map((b) => {
            const on = Boolean(extFlags[b.key]);
            return `<span class="fid-pill ${on ? 'fid-on' : 'fid-off'}" data-tip="${this._escHtml(b.tip)}">${on ? '●' : '○'} ${this._escHtml(b.label)}</span>`;
          }).join('')}
        </div>
        ${this._st('design_htc') ? `
          <div class="ctrl-box no-mb" data-tip="Starting design heat loss baseline (Watts lost per °C indoor-outdoor delta). Passive Learning refines the active HTC from this anchor.">
            <div class="slider-top"><span class="ctrl-label">Design Heat Loss Baseline (HTC)</span><span class="slider-val purple" data-fmt="raw">${designHtc.toFixed(0)} W/°C</span></div>
            <input type="range" min="100" max="800" step="10" value="${designHtc}" data-slider="design_htc" />
          </div>` : ''}
      `;

      const solarBody = `
        <div class="sliders-grid-3" style="margin-bottom:12px;">
          <div class="toggle-card ${solarCalArmed ? 'on-green' : ''}" data-toggle="solar_cal_armed" data-tip="Passively calibrates solar warmth on sunny days using indoor temperature rise — works even in Monitor-Only mode.">
            <div>
              <div class="ctrl-title">Solar Gain Calibrator</div>
              <div class="ctrl-sub">${solarCalArmed ? 'Armed (Hourly · Passive)' : `Disarmed · ${this._escHtml(calStatus)}`}</div>
            </div>
            <div class="switch ${solarCalArmed ? 'checked' : ''}"></div>
          </div>
          <div class="ctrl-box no-mb">
            <div class="slider-top"><span class="ctrl-label">Solar Lag Filter (Alpha)</span><span class="slider-val teal" data-fmt="eff2">${calAlpha.toFixed(2)}</span></div>
            <input type="range" min="0.05" max="1.0" step="0.05" value="${calAlpha}" data-slider="solar_cal_alpha" />
          </div>
        </div>
        ${
          solarRuns.length
            ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Solar Date</th><th>PV</th><th>Gain</th><th>Gamma</th></tr></thead><tbody>${solarRuns.map((r) => `<tr><td class="mono">${this._escHtml(r.date || '')} ${this._escHtml(r.time || '')}</td><td>${this._escHtml(r.actual_pv_kw ?? '—')}kW</td><td>${this._escHtml(r.calculated_solar_gain_w ?? '—')}W</td><td><strong>${this._escHtml(r.measured_gamma ?? '—')}</strong></td></tr>`).join('')}</tbody></table></div>`
            : `<div class="empty-row">No solar gain calibration runs recorded yet. Arm the Solar Gain Calibrator above on a sunny day to measure passive solar warmth.</div>`
        }
      `;

      const shadowBanner = caps.is_advisory_only
        ? `<div class="tcal-shadow-note">Active override tests are disabled in <strong>Autonomous / Monitor-Only (Shadow Mode)</strong> so GridIQ never writes to your heat pump. Passive Learning above automatically learns HTC, Tau, and Emitter output from normal running.</div>`
        : '';

      const testsBody = `
        ${shadowBanner}
        <div class="actions-row-5" style="margin-bottom:12px;">
          ${calActions.map((a) => (
            a.enabled
              ? `<button class="act-btn" data-btn-key="${this._escHtml(a.btnKey)}" data-svc="${this._escHtml(a.svc)}" data-label="${this._escHtml(a.label)}" data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`
              : `<button class="act-btn act-btn-disabled" disabled data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`
          )).join('')}
        </div>
        ${
          tauRuns.length
            ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Decay Date</th><th>Dur</th><th>In ΔT</th><th>Out</th><th>Tau</th></tr></thead><tbody>${tauRuns.map((r) => `<tr><td class="mono">${this._escHtml(r.date || '—')}</td><td>${this._escHtml(r.duration_hrs ?? '—')}h</td><td>${this._escHtml(r.start_in ?? '—')}→${this._escHtml(r.end_in ?? '—')}°</td><td>${this._escHtml(r.avg_out ?? '—')}°</td><td><strong>${this._escHtml(r.tau ?? '—')}h</strong></td></tr>`).join('')}</tbody></table></div>`
            : `<div class="empty-row">No active decay commissioning runs recorded yet. Passive learning updates Tau automatically during quiet overnight periods.</div>`
        }
      `;

      return `
        <div class="tcal-stack">
          ${learnerDashboardHtml}
          ${wrapCalAcc('physics', 'Sensor Coverage &amp; Baseline Physics', `${Number(fidelity.active_count)}/${Number(fidelity.total_count)} core · ${Number(fidelity.extended_count || 0)}/${Number(fidelity.extended_total || 6)} extended · Design ${designHtc.toFixed(0)} W/°C`, physicsBody, fidelity.active_count >= 5 ? 'ok' : '')}
          ${wrapCalAcc('solar', 'Solar Gain Calibration &amp; History', `${solarGain.toFixed(0)} W/kW · ${solarCalArmed ? 'Armed' : 'Idle'} · ${solarRuns.length} runs`, solarBody, solarCalArmed ? 'ok' : '')}
          ${wrapCalAcc('tests', 'Active Commissioning Tests &amp; Decay History', `${caps.is_advisory_only ? 'Shadow Mode · ' : ''}${tauRuns.length} decay runs`, testsBody)}
        </div>
      `;
    }

    _thermalStyles() {
      return `
        .tvis-root { display:flex; flex-direction:column; gap:10px; }
        .tvis-strip { display:flex; flex-wrap:wrap; gap:10px 16px; padding:8px 12px; border-radius:12px; background:var(--giq-surf-1); border:1px solid var(--giq-surf-2); font-size:12px; color:var(--giq-text-mid); }
        .tvis-strip-item { display:inline-flex; align-items:center; gap:6px; }
        .tvis-dot { width:7px; height:7px; border-radius:50%; display:inline-block; }
        .tvis-subbar { display:flex; justify-content:flex-end; align-items:center; gap:8px; margin-bottom:10px; flex-wrap:wrap; }
        .tvis-sub-btn { padding:5px 11px; border-radius:9px; border:1px solid var(--giq-bdr-1); background:var(--giq-surf-2); color:var(--giq-text-mid); font-size:11.5px; font-weight:700; cursor:pointer; }
        .tvis-sub-btn:hover { background:var(--giq-surf-3); color:var(--giq-ink); }
        .tvis-sub-seg { margin:0; }
        .tvis-grid { display:grid; grid-template-columns:minmax(210px, 24%) minmax(0, 1fr) minmax(210px, 24%); gap:12px; align-items:center; }
        .tvis-mode-stacked .tvis-grid { grid-template-columns:1fr; }
        .tvis-mode-stacked .tvis-col { display:none; }
        .tvis-stacked-boxes { display:none; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:10px; }
        .tvis-mode-stacked .tvis-stacked-boxes { display:grid; }
        @container gridiq-thermal-card (max-width: 440px) { .tvis-stacked-boxes { grid-template-columns:1fr; } }
        .tvis-stage .tvis-node, .tvis-stage .tvis-node strong { color:#f8fafc; }
        .tvis-stage .tvis-node .tvis-hn-lbl, .tvis-stage .tvis-node small { color:rgba(241,245,249,0.72); }
        .tcal-stack { display:flex; flex-direction:column; gap:10px; }
        .tcal-acc { border-radius:14px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); overflow:hidden; }
        .tcal-acc-head { width:100%; display:flex; align-items:center; justify-content:space-between; gap:10px; padding:11px 14px; border:none; background:transparent; color:var(--giq-ink); cursor:pointer; text-align:left; font-family:inherit; }
        .tcal-acc-head:hover { background:var(--giq-surf-2); }
        .tcal-acc-left { display:flex; align-items:center; gap:8px; flex-wrap:wrap; min-width:0; }
        .tcal-acc-title { font-size:12px; font-weight:800; letter-spacing:0.03em; color:var(--giq-ink); }
        .tcal-acc-sum { font-size:11px; font-weight:700; padding:2px 8px; border-radius:999px; background:var(--giq-surf-2); color:var(--giq-text-mid); }
        .tcal-acc-sum.ok { background:rgba(34,197,94,0.18); color:var(--giq-green-txt); }
        .tcal-acc-sum.warn { background:rgba(245,158,11,0.18); color:var(--giq-amber-txt); }
        .tcal-acc-chev { font-size:13px; color:var(--giq-text-lo); flex-shrink:0; }
        .tcal-acc-body { padding:0 14px 14px; border-top:1px solid var(--giq-bdr-1); padding-top:12px; }
        .hyd-strip { display:flex; flex-direction:column; gap:6px; padding:10px 12px; border-radius:14px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); }
        .hyd-strip-lbl { font-size:10px; font-weight:800; letter-spacing:0.06em; color:var(--giq-text-lo); }
        .hyd-pills-row { display:flex; flex-wrap:wrap; gap:6px 8px; }
        .hyd-pill { display:inline-flex; align-items:center; gap:6px; padding:4px 9px; border-radius:999px; background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); font-size:11px; color:var(--giq-text-mid); }
        .hyd-pill strong { color:var(--giq-ink); font-weight:700; }
        .tcal-hero-card { padding:14px 15px; border-radius:14px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); }
        .tcal-hero-head { display:flex; justify-content:space-between; align-items:flex-start; gap:10px; flex-wrap:wrap; margin-bottom:12px; }
        .tcal-hero-status { font-size:12px; color:var(--giq-text-mid); display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
        .tcal-dist-pill { font-size:10.5px; font-weight:700; padding:2px 8px; border-radius:999px; background:rgba(245,158,11,0.16); color:var(--giq-amber-txt); }
        .tcal-param-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:8px; margin-bottom:10px; }
        .tcal-param-card { padding:10px 11px; border-radius:12px; background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); }
        .tcal-param-top { display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:3px; }
        .tcal-param-cnt { font-size:10px; font-weight:700; color:var(--giq-text-lo); font-variant-numeric:tabular-nums; }
        .tcal-param-val { font-size:18px; font-weight:800; line-height:1.2; color:var(--giq-ink); }
        .tcal-param-val.purple { color:var(--giq-purple-txt); }
        .tcal-param-val.blue { color:var(--giq-cyan-txt); }
        .tcal-param-val.amber { color:var(--giq-amber-txt); }
        .tcal-param-val.teal { color:var(--giq-teal-txt); }
        .tcal-param-val.green { color:var(--giq-green-txt); }
        .tcal-param-sub { font-size:10.5px; color:var(--giq-text-mid); margin-top:2px; }
        .tcal-pbar { height:4px; border-radius:999px; background:var(--giq-bdr-1); overflow:hidden; margin-top:7px; }
        .tcal-pbar-fill { height:100%; border-radius:999px; transition:width .3s ease; }
        .tcal-pbar-fill.purple { background:#a855f7; }
        .tcal-pbar-fill.blue { background:#38bdf8; }
        .tcal-pbar-fill.amber { background:#f59e0b; }
        .tcal-pbar-fill.teal { background:#14b8a6; }
        .tcal-pbar-fill.green { background:#22c55e; }
        .tcal-spf-strip { display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:8px; margin-bottom:10px; }
        .tcal-spf-tile { padding:9px 11px; border-radius:11px; background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); }
        .tcal-spf-val { font-size:15px; font-weight:800; color:var(--giq-ink); margin-top:2px; }
        .tcal-spf-val.green { color:var(--giq-green-txt); }
        .tcal-spf-val.cyan { color:var(--giq-cyan-txt); }
        .tcal-spf-val.teal { color:var(--giq-teal-txt); font-size:13.5px; }
        .tcal-spf-val.purple { color:var(--giq-purple-txt); }
        .tcal-subhead { font-size:11px; font-weight:800; letter-spacing:0.04em; text-transform:uppercase; color:var(--giq-text-mid); margin-bottom:7px; }
        .tcal-shadow-note { padding:9px 12px; border-radius:10px; background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); font-size:11.5px; color:var(--giq-text-mid); margin-bottom:10px; line-height:1.4; }
        .tvis-mode-onhw .tvis-grid { grid-template-columns:1fr; }
        .tvis-mode-onhw .tvis-col { display:none; }
        .tvis-col { display:flex; flex-direction:column; gap:10px; }
        .tvis-box { padding:11px 13px; border-radius:14px; background:var(--giq-surf-1); border:1px solid var(--giq-surf-2); cursor:pointer; transition:border-color .15s ease; }
        .tvis-box:hover { border-color:var(--giq-bdr-2); }
        .tvis-box.ac-amber { border-left:3px solid #f59e0b; }
        .tvis-box.ac-cyan { border-left:3px solid #38bdf8; }
        .tvis-box.ac-orange { border-left:3px solid #f97316; }
        .tvis-box.ac-green { border-left:3px solid #22c55e; }
        .tvis-box-top { display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:5px; }
        .tvis-box-title { font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:var(--giq-text-mid); }
        .tvis-tag { font-size:10px; font-weight:700; padding:2px 7px; border-radius:999px; background:var(--giq-surf-2); color:var(--giq-ink); }
        .tvis-tag.amber { background:rgba(245,158,11,0.18); color:var(--giq-amber-txt); }
        .tvis-tag.cyan { background:rgba(56,189,248,0.18); color:var(--giq-cyan-txt); }
        .tvis-tag.green { background:rgba(34,197,94,0.18); color:var(--giq-green-txt); }
        .tvis-box-val { font-size:20px; font-weight:800; color:var(--giq-ink); line-height:1.15; }
        .tvis-sub-inline { font-size:13px; font-weight:600; color:var(--giq-text-lo); }
        .tvis-box-sub { font-size:11px; color:var(--giq-text-mid); margin-top:4px; line-height:1.35; }
        .tvis-stage { position:relative; border-radius:16px; overflow:hidden; background:#12151B; border:1px solid var(--giq-surf-2); }
        .tvis-stage-inner { position:relative; width:100%; aspect-ratio:4 / 3; }
        .tvis-img-layer { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; transition:opacity .25s ease; pointer-events:none; }
        .tvis-img-layer.off { opacity:0; }
        .tvis-svg { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }
        .tvis-flow { stroke-dasharray:10 12; animation:tvisDash 1.4s linear infinite; }
        @keyframes tvisDash { to { stroke-dashoffset:-44; } }
        .tvis-fan.spin { transform-origin:0px 0px; animation:tvisSpin var(--tvis-fan-dur, 1.2s) linear infinite; }
        @keyframes tvisSpin { to { transform:rotate(360deg); } }
        .tvis-node { display:none; position:absolute; transform:translate(-50%, -50%); padding:7px 10px; border-radius:12px; background:rgba(12,17,28,0.88); border:1px solid var(--giq-surf-3); backdrop-filter:blur(6px); text-align:center; min-width:94px; }
        .tvis-mode-onhw .tvis-node { display:flex; flex-direction:column; gap:1px; }
        .tvis-node.c-amber { border-color:rgba(245,158,11,0.55); }
        .tvis-node.c-cyan { border-color:rgba(56,189,248,0.55); }
        .tvis-node.c-orange { border-color:rgba(249,115,22,0.55); }
        .tvis-node.c-green { border-color:rgba(34,197,94,0.55); }
        .tvis-hn-lbl { font-size:9px; font-weight:800; letter-spacing:0.05em; color:var(--giq-text-mid); }
        .tvis-node strong { font-size:14px; font-weight:800; color:var(--giq-ink); }
        .tvis-node small { font-size:10px; color:var(--giq-text-mid); }
        .pill-btn { padding:6px 12px; border-radius:999px; border:1px solid var(--giq-surf-3); background:var(--giq-surf-2); color:var(--giq-ink); font-size:11px; font-weight:700; cursor:pointer; }
        .pill-btn:hover { background:var(--giq-surf-3); }
        .pill-btn:disabled { opacity:0.5; cursor:wait; }

        :host {
          display: block;
          width: 100%;
          max-width: 100%;
          box-sizing: border-box;
          overflow: hidden;
        }
        .card {
          width: 100%;
          max-width: 100%;
          box-sizing: border-box;
          overflow-x: hidden;
          container-type: inline-size;
          container-name: gridiq-thermal-card;
        }
        .header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          flex-wrap: nowrap;
        }
        .brand {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
          white-space: nowrap;
        }
        .tabs {
          display: flex;
          align-items: center;
          gap: 2px;
          flex-wrap: nowrap;
          min-width: 0;
          overflow-x: auto;
          scrollbar-width: none;
        }
        .tabs::-webkit-scrollbar {
          display: none;
        }
        .tab-btn {
          padding: 5px 10px;
          font-size: 12px;
          white-space: nowrap;
          flex-shrink: 0;
        }
        .card-body,
        .overview-cockpit,
        .thermal-charts-stack,
        .hero-card,
        .stats-grid,
        .stat-tile,
        .chart-card,
        .ctrl-grid-3,
        .sliders-grid-3,
        .toggle-card,
        .ctrl-box,
        .alert,
        .alert-body {
          min-width: 0;
          max-width: 100%;
          box-sizing: border-box;
        }
        .overview-cockpit {
          display: flex;
          flex-direction: column;
          gap: 12px;
        }
        .thermal-charts-stack {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 12px;
          margin-bottom: 14px;
        }
        .stats-grid {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .dhw-head-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 6px;
        }
        .dhw-quick-btn {
          flex-direction: row !important;
          padding: 2px 8px !important;
          min-height: 0 !important;
          gap: 4px !important;
          border-radius: 999px !important;
          font-size: 10.5px !important;
          font-weight: 700 !important;
          background: rgba(255, 82, 82, 0.16) !important;
          border: 1px solid rgba(255, 82, 82, 0.45) !important;
          color: var(--giq-red-txt) !important;
          line-height: 1.4 !important;
          flex-shrink: 0;
        }
        .dhw-quick-btn:hover {
          background: rgba(255, 82, 82, 0.28) !important;
        }
        .fidelity-strip {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
        }
        .fid-pill {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          padding: 4px 9px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 600;
          letter-spacing: 0.01em;
        }
        .fid-on {
          background: rgba(0, 230, 118, 0.12);
          border: 1px solid rgba(0, 230, 118, 0.35);
          color: var(--giq-green-txt);
        }
        .fid-off {
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-3);
          color: var(--giq-text-lo);
        }
        .act-btn-disabled {
          opacity: 0.38;
          cursor: not-allowed;
        }
        .act-btn-disabled:hover {
          transform: none !important;
          background: var(--giq-surf-1) !important;
        }
        .hero-top,
        .hero-pills,
        .hero-footer,
        .chart-header,
        .chart-legend,
        .room-strip {
          flex-wrap: wrap;
        }
        .alert-title,
        .alert-sub,
        .stat-sub {
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .traj-svg,
        .pace-svg {
          display: block;
          width: 100%;
          max-width: 100%;
          height: auto;
        }
        .table-wrap {
          max-width: 100%;
          overflow-x: auto;
          -webkit-overflow-scrolling: touch;
        }
        @container gridiq-thermal-card (max-width: 780px) {
          .thermal-charts-stack {
            grid-template-columns: minmax(0, 1fr);
          }
          .ctrl-grid-3,
          .sliders-grid-3 {
            grid-template-columns: repeat(2, minmax(0, 1fr));
          }
        }
        @container gridiq-thermal-card (max-width: 520px) {
          .card {
            padding: 12px;
          }
          .brand span {
            font-size: 15px;
          }
          .tab-btn {
            padding: 5px 8px;
            font-size: 11.5px;
          }
          .hero-soc {
            font-size: 26px;
          }
          .stat-val {
            font-size: 19px;
          }
          .stats-grid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 8px;
          }
          .ctrl-grid-3,
          .sliders-grid-3 {
            grid-template-columns: minmax(0, 1fr);
          }
          .stat-tile {
            padding: 10px;
          }
        }
        @container gridiq-thermal-card (max-width: 360px) {
          .stats-grid {
            grid-template-columns: minmax(0, 1fr);
          }
        }
      `;
    }

    _ensureShell(forceShell = false) {
      const title = this._config.title || 'GridIQ Thermal';
      if (forceShell || this._shellKey !== title || !this.shadowRoot.querySelector('.card-body')) {
        this._shellKey = title;
        this.shadowRoot.innerHTML = `
          <style>${this._sharedStyles()}${this._thermalStyles()}</style>
          <div class="card">
            <div class="header">
              <div class="brand"><div class="brand-badge brand-badge-thermal">IQ</div><span>${this._escHtml(title)}</span></div>
              <div class="tabs">
                <button class="tab-btn" data-thermal-sub="overview">Overview</button>
                <button class="tab-btn" data-thermal-sub="tuning">Controls &amp; Forecast</button>
                <button class="tab-btn" data-thermal-sub="calibration">Learning &amp; Diagnostics</button>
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
            if (this._thermalSubTab === 'tuning') {
              this._fetchAdapterEvents(false, 'thermal', 'active_target_temp');
            }
            this._render();
          });
        });
        const vBtn = this.shadowRoot.querySelector('[data-th-view-toggle]');
        if (vBtn) {
          vBtn.addEventListener('click', () => {
            this._thermalViewMode = this._thermalViewMode === 'visual' ? 'classic' : 'visual';
            this._writeStoragePref('gridiq_thermal_view_mode', this._thermalViewMode);
            this._render();
          });
        }
        const lBtn = this.shadowRoot.querySelector('[data-th-layout-cycle]');
        if (lBtn) {
          lBtn.addEventListener('click', () => {
            const seq = ['auto', 'boxed', 'onhw'];
            this._thermalLayoutMode = seq[(seq.indexOf(this._thermalLayoutMode) + 1) % seq.length];
            this._writeStoragePref('gridiq_thermal_visual_layout', this._thermalLayoutMode);
            this._render();
          });
        }
      }

      this.shadowRoot.querySelectorAll('[data-thermal-sub]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.thermalSub === this._thermalSubTab);
      });
      const vBtn = this.shadowRoot.querySelector('[data-th-view-toggle]');
      if (vBtn) {
        vBtn.style.display = this._thermalSubTab === 'overview' ? '' : 'none';
        vBtn.textContent = this._thermalViewMode === 'visual' ? 'Classic' : '3D Visual';
      }
      const lBtn = this.shadowRoot.querySelector('[data-th-layout-cycle]');
      if (lBtn) {
        lBtn.style.display = (this._thermalSubTab === 'overview' && this._thermalViewMode === 'visual') ? '' : 'none';
        lBtn.textContent = this._thermalLayoutMode === 'boxed' ? '⊞ Boxed' : (this._thermalLayoutMode === 'onhw' ? '⊞ On-HW' : '⊞ Auto');
      }
    }

    _render(forceShell = false) {
      if (!this.shadowRoot) return;
      this._ensureShell(forceShell);

      const bodyEl = this.shadowRoot.querySelector('.card-body');
      if (!bodyEl) return;

      let html = '';
      if (this._thermalSubTab === 'overview') html = this._renderOverviewTab();
      else if (this._thermalSubTab === 'tuning') html = this._renderTuningTab();
      else html = this._renderCalibrationTab();

      bodyEl.innerHTML = `${this._renderAdapterWarningBanner('thermal')}${html}`;
      this._bindCommonEvents(bodyEl);
      bodyEl.querySelectorAll('[data-th-view-set]').forEach((btn) => btn.addEventListener('click', () => {
        const nextV = btn.dataset.thViewSet;
        if (!nextV || nextV === this._thermalViewMode) return;
        this._thermalViewMode = nextV;
        this._writeStoragePref('gridiq_thermal_view_mode', this._thermalViewMode);
        this._render();
      }));
      bodyEl.querySelectorAll('[data-th-layout-cycle]').forEach((btn) => btn.addEventListener('click', () => {
        const seq = ['auto', 'boxed', 'onhw'];
        this._thermalLayoutMode = seq[(seq.indexOf(this._thermalLayoutMode) + 1) % seq.length];
        this._writeStoragePref('gridiq_thermal_visual_layout', this._thermalLayoutMode);
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-acc]').forEach((btn) => btn.addEventListener('click', () => {
        const k = btn.dataset.calAcc;
        if (!k) return;
        this._calAccOpen = { ...(this._calAccOpen || {}), [k]: !(this._calAccOpen && this._calAccOpen[k]) };
        this._render();
      }));
      bodyEl.querySelectorAll('[data-th-nav]').forEach((el) => el.addEventListener('click', () => {
        const tgt = el.dataset.thNav;
        if (tgt && tgt !== this._thermalSubTab) {
          this._thermalSubTab = tgt;
          this._render();
        }
      }));
      bodyEl.querySelectorAll('[data-tl-toggle]').forEach((btn) => btn.addEventListener('click', async () => {
        if (!this._hass || this._tlBusy) return;
        this._tlBusy = true; this._render();
        try {
          const res = await this._hass.callWS({ type: 'gridiq/set_thermal_learning', enabled: btn.dataset.tlToggle === 'on' });
          if (res && res.thermal_learner && this._wsMeta) this._wsMeta.thermal_learner = res.thermal_learner;
        } finally { this._tlBusy = false; this._render(); }
      }));
      bodyEl.querySelectorAll('[data-tl-bootstrap]').forEach((btn) => btn.addEventListener('click', async () => {
        if (!this._hass || this._tlBusy) return;
        this._tlBusy = true; this._render();
        try {
          const res = await this._hass.callWS({ type: 'gridiq/bootstrap_thermal_learner', days: 14 });
          if (res && res.thermal_learner && this._wsMeta) this._wsMeta.thermal_learner = res.thermal_learner;
        } finally { this._tlBusy = false; this._render(); }
      }));
      bodyEl.querySelectorAll('[data-tl-reset]').forEach((btn) => btn.addEventListener('click', async () => {
        if (!this._hass || this._tlBusy) return;
        this._tlBusy = true; this._render();
        try {
          const res = await this._hass.callWS({ type: 'gridiq/reset_thermal_learner' });
          if (res && res.thermal_learner && this._wsMeta) this._wsMeta.thermal_learner = res.thermal_learner;
        } finally { this._tlBusy = false; this._render(); }
      }));
    }
  }

  if (!customElements.get('gridiq-thermal-card')) {
    customElements.define('gridiq-thermal-card', GridIQThermalCard);
  }
}
