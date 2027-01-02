/**
 * GridIQ Standalone Thermal & Heat Pump Card (custom:gridiq-thermal-card)
 * Tabs: Live | Prediction | Settings | Learning
 * Includes Thermal-scoped Adapter Conflict banner and 24h / 90d Adapter Health Log.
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
      this._kioskMode = false;
      this._kioskMulti = false;
      this._copMapView = '3d';
      this._copYaw = -36;
      this._copPitch = 28;
      this._confirmHpCtrl = '';
      this._confirmCoupled = '';
      this._coupledBusy = false;
      this._selectedCoupledId = 'auto';
      this._hpCommData = null;
      this._hpCommMsg = '';
      this._hpCommBusy = false;
      this._hpCommConfirmUnlock = false;
      this._hpCommPollTimer = null;
      this._cardWidthMode = 'compact';
      this._calAccOpen = { physics: false, solar: false, tests: false };
      this._ctrlAccOpen = { heating: true, coupled: true, dhw: true, profile: false };
      this._predHorizon = '48h'; // '24h' | '48h'
      this._resizeObs = null;
      this._actualOutdoorPts = [];
      this._actualIndoorPts = [];
      this._actualFlowPts = [];
      this._actualReturnPts = [];
      this._actualHourlyKwh = {};
      this._actualHourlyCop = {};
      this._thermalHistLastFetchMs = 0;
      this._thermalHistFetching = false;
      this._tlBusy = false;
      this._calAdvConfirm = '';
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
      if (this._hpCommPollTimer) {
        clearInterval(this._hpCommPollTimer);
        this._hpCommPollTimer = null;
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
      this._kioskMode = Boolean(config && config.kiosk_mode);
      this._kioskMulti = Boolean(config && (config.kiosk_multi || (Array.isArray(config.kiosk_siblings) && config.kiosk_siblings.length > 1)));
      if (this._kioskMulti) this._cardWidthMode = 'compact';
      if (this._kioskMode) {
        this._thermalSubTab = 'overview';
        this._thermalViewMode = 'visual';
      }
      if (config && (config.visual_layout === 'auto' || config.visual_layout === 'boxed' || config.visual_layout === 'onhw')) {
        this._thermalLayoutMode = config.visual_layout;
      }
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

    _getCalAdvMutedMap() {
      try {
        if (typeof window === 'undefined' || !window.localStorage) return {};
        const raw = window.localStorage.getItem('gridiq_cal_adv_mute');
        const parsed = raw ? JSON.parse(raw) : {};
        return (parsed && typeof parsed === 'object') ? parsed : {};
      } catch (_) { return {}; }
    }

    _setCalAdvMute(testType, days) {
      if (!testType) return;
      try {
        const cur = this._getCalAdvMutedMap();
        cur[testType] = Date.now() + (Number(days || 1) * 86400 * 1000);
        if (typeof window !== 'undefined' && window.localStorage) {
          window.localStorage.setItem('gridiq_cal_adv_mute', JSON.stringify(cur));
        }
      } catch (_) {}
    }

    _isCalAdvMuted(testType) {
      if (!testType) return false;
      const cur = this._getCalAdvMutedMap();
      const until = Number(cur[testType] || 0);
      return Number.isFinite(until) && until > Date.now();
    }

    _renderCalibrationAdvisorBanner() {
      const adv = this._attr('predicted_hp', 'calibration_advisor', null);
      if (!adv || !adv.available || !adv.test_type) return '';
      if (this._isCalAdvMuted(adv.test_type)) return '';
      const tType = String(adv.test_type);
      const isConfirming = this._calAdvConfirm === tType;
      const actLabel = this._escHtml(adv.action_label || 'Start Test');
      const isDecayModal = isConfirming && tType === 'decay';
      const isEbus = Boolean(adv.is_ebus || String(this._attr('predicted_hp', 'heatpump_backend', '')).toLowerCase() === 'vaillant_ebusd');
      const sunsetTxt = this._escHtml(adv.sunset_label || 'sunset');
      const sunriseTxt = this._escHtml(adv.sunrise_label || 'sunrise');
      const dropVal = adv.predicted_temp_delta_c != null ? `~${Math.abs(Number(adv.predicted_temp_delta_c)).toFixed(1)}°C` : '~1.5°C';
      const subHead = isEbus ? 'Vaillant Heat Pump (eBUS Integration)' : this._escHtml(adv.adapter_name || 'Heat Pump Controller');
      const modalHtml = isDecayModal ? `
        <div class="tcal-modal-backdrop" data-cal-adv-backdrop>
          <div class="tcal-modal" role="dialog" aria-modal="true" aria-labelledby="tcal-decay-modal-title">
            <div class="tcal-modal-head">
              <div class="tcal-modal-head-left">
                ${isEbus ? '<span class="tcal-ebus-badge">eBUS</span>' : '<span class="tcal-ebus-badge">HP</span>'}
                <div>
                  <div id="tcal-decay-modal-title" class="tcal-modal-title">Confirm Overnight Decay Test</div>
                  <div class="tcal-modal-sub">${subHead}</div>
                </div>
              </div>
              <button type="button" class="tcal-modal-x" data-cal-adv-cancel aria-label="Close">×</button>
            </div>
            <div class="tcal-modal-lead">
              Arming this test will automatically turn off your ${isEbus ? 'Vaillant heat pump over eBUS' : 'heat pump space heating'} from sunset (${sunsetTxt}) until sunrise (${sunriseTxt}) to measure natural thermal decay.
            </div>
            <ul class="tcal-modal-list">
              <li>Space heating paused ${isEbus ? 'over eBUS (ebusd) ' : ''}starting at sunset</li>
              <li>Logs natural heat loss (Tau calibration) overnight</li>
              <li>Heating automatically restored to normal at sunrise</li>
              <li>Hot water schedules will remain unaffected</li>
            </ul>
            <div class="tcal-modal-warn">⚠ Space heating will be paused tonight. Estimated drop: ${this._escHtml(dropVal)}.</div>
            <div class="tcal-modal-actions">
              <button type="button" class="pill-btn" data-cal-adv-cancel>Cancel</button>
              <button type="button" class="pill-btn tcal-modal-primary" data-cal-adv-run="${this._escHtml(tType)}" data-cal-adv-kind="${this._escHtml(adv.action_kind || 'button')}" data-cal-adv-key="${this._escHtml(adv.action_key || '')}">Arm &amp; Turn Off Heat Pump</button>
            </div>
          </div>
        </div>
      ` : '';
      return `
        <div class="alert alert-blue" style="align-items:flex-start;">
          <div class="alert-dot" style="margin-top:5px;"></div>
          <div class="alert-body" style="width:100%;">
            <div class="alert-title">${this._escHtml(adv.title || 'Calibration Opportunity')}</div>
            <div class="alert-sub" style="margin-top:3px;line-height:1.45;">${this._escHtml(adv.why || '')}</div>
            ${adv.what_it_does ? `<div class="alert-sub" style="margin-top:3px;opacity:0.85;"><strong>What happens:</strong> ${this._escHtml(adv.what_it_does)}</div>` : ''}
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">
              ${adv.temp_impact_label ? `<span class="pill-badge pill-cyan" style="font-size:11px;font-weight:600;padding:3px 10px;border-radius:999px;display:inline-flex;align-items:center;gap:4px;">🌡️ ${this._escHtml(adv.temp_impact_label)}</span>` : ''}
              ${adv.cost_label ? `<span class="pill-badge pill-green" style="font-size:11px;font-weight:600;padding:3px 10px;border-radius:999px;display:inline-flex;align-items:center;gap:4px;">💷 ${this._escHtml(adv.cost_label)}</span>` : ''}
              ${adv.window_label ? `<span class="pill-badge" style="font-size:11px;font-weight:600;padding:3px 10px;border-radius:999px;display:inline-flex;align-items:center;gap:4px;background:var(--giq-surf-2);border:1px solid rgba(255,255,255,0.12);color:var(--giq-text-mid);">🕒 ${this._escHtml(adv.window_label)}</span>` : ''}
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center;">
              ${isConfirming && !isDecayModal ? `
                <button type="button" class="pill-btn" style="background:rgba(16,185,129,0.2);border-color:rgba(16,185,129,0.45);color:var(--giq-green-txt);" data-cal-adv-run="${this._escHtml(tType)}" data-cal-adv-kind="${this._escHtml(adv.action_kind || 'button')}" data-cal-adv-key="${this._escHtml(adv.action_key || '')}">Confirm ${actLabel}</button>
                <button type="button" class="pill-btn" data-cal-adv-cancel>Cancel</button>
              ` : `
                <button type="button" class="pill-btn" style="background:rgba(56,189,248,0.16);border-color:rgba(56,189,248,0.4);color:var(--giq-cyan-txt);" data-cal-adv-start="${this._escHtml(tType)}" data-cal-adv-confirm="${adv.requires_confirm ? '1' : '0'}" data-cal-adv-kind="${this._escHtml(adv.action_kind || 'button')}" data-cal-adv-key="${this._escHtml(adv.action_key || '')}">${actLabel}</button>
                <button type="button" class="pill-btn" data-cal-adv-mute="${this._escHtml(tType)}" data-cal-adv-days="1">Not today</button>
                <button type="button" class="pill-btn" data-cal-adv-mute="${this._escHtml(tType)}" data-cal-adv-days="90">Skip 90d</button>
              `}
            </div>
          </div>
        </div>
        ${modalHtml}
      `;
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
      const outdoorLiveC = this._readOptionalNum('outdoor_temp', 'live_outdoor_temp_c');
      let flowRateLh = this._readOptionalNum('hp_flow_rate', 'live_flow_rate_l_h');
      if (flowRateLh !== null && this._hasValidEntity('hp_flow_rate')) {
        const frU = String((this._st('hp_flow_rate')?.attributes?.unit_of_measurement) || '').trim().toLowerCase();
        if (['l/min', 'l/m', 'lpm', 'l min-1', 'liters/min', 'litres/min'].includes(frU)) flowRateLh = flowRateLh * 60.0;
      }
      const compUtilPct = this._readOptionalNum('hp_compressor_util', 'live_compressor_util_pct');
      const compSpeedRps = this._readOptionalNum('hp_compressor_speed', 'live_compressor_speed_rps');
      const compSpeedUnit = String(
        (this._hasValidEntity('hp_compressor_speed') && this._st('hp_compressor_speed')?.attributes?.unit_of_measurement) ||
        this._attr('active_target_temp', 'live_compressor_speed_unit', '') ||
        this._attr('predicted_hp', 'live_compressor_speed_unit', '') ||
        'rps'
      ).trim() || 'rps';
      const flowTargetC = this._readOptionalNum('hp_flow_target_baseline', 'controller_flow_target_c');
      const copHc = this._readOptionalNum('hp_cop_hc', 'seasonal_cop_hc');
      const copHwc = this._readOptionalNum('hp_cop_hwc', 'seasonal_cop_hwc');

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

      const rawOpState = (() => {
        if (this._hasValidEntity('hp_operating_state')) {
          return String(this._str('hp_operating_state', '')).trim().toLowerCase();
        }
        if (this._hass && this._hass.states) {
          let bestPrio = 99;
          let bestVal = '';
          for (const eid of Object.keys(this._hass.states)) {
            if (!eid.startsWith('sensor.') || !eid.includes('ebusd')) continue;
            const stObj = this._hass.states[eid];
            const val = String((stObj && stObj.state) || '').trim().toLowerCase();
            if (!val || val === 'unknown' || val === 'unavailable' || val === 'none') continue;
            const compact = eid.replace(/[^a-z0-9]+/g, '');
            if (compact.includes('status01pumpstate') && bestPrio > 1) { bestPrio = 1; bestVal = val; }
            else if (compact.includes('setmodehcmode') && bestPrio > 2) { bestPrio = 2; bestVal = val; }
          }
          if (bestVal) return bestVal;
        }
        return '';
      })();

      const parsedLiveOp = (() => {
        if (!rawOpState) return '';
        if (rawOpState.includes('defrost') || rawOpState.includes('deic')) return 'defrost';
        if (
          rawOpState === 'hwc' || rawOpState === 'water' || rawOpState === 'dhw' ||
          rawOpState === 'hot_water' || rawOpState === 'hot water' ||
          rawOpState.includes('hwc') || rawOpState.includes('dhw') || rawOpState.includes('hot water') || rawOpState.includes('legionella')
        ) return 'dhw';
        if (rawOpState.includes('cool')) return elecKw >= 0.08 ? 'cooling' : 'standby';
        if (rawOpState === 'hc' || rawOpState.includes('heat')) return elecKw >= 0.06 ? 'heating' : 'standby';
        if (rawOpState === 'off' || rawOpState === 'standby' || rawOpState === 'idle') return elecKw < 0.12 ? 'standby' : 'heating';
        return '';
      })();

      let opMode = String(
        parsedLiveOp ||
        this._attr('active_target_temp', 'operating_mode', '') ||
        this._attr('predicted_hp', 'operating_mode', '') ||
        (elecKw >= 0.12 ? 'heating' : 'standby')
      );
      if (
        opMode !== 'cooling' && opMode !== 'defrost' &&
        flowTempC !== null && returnTempC !== null &&
        elecKw >= 0.20 && flowTempC < (returnTempC - 0.5)
      ) {
        opMode = 'defrost';
      } else if (opMode === 'cooling' && outdoorLiveC !== null && outdoorLiveC < 12.0) {
        opMode = 'defrost';
      }

      const isCoolOp = opMode === 'cooling';
      const isDefrostOp = opMode === 'defrost';
      const deltaTC = (flowTempC !== null && returnTempC !== null)
        ? (isCoolOp ? (returnTempC - flowTempC) : (flowTempC - returnTempC))
        : null;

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
      if (isDefrostOp) {
        thermalSource = 'defrost_excluded';
      } else if (rawSensorThermKw !== null && !skipZeroYield) {
        thermalKw = rawSensorThermKw;
        thermalSource = 'sensor';
      } else if (isCoolOp && flowRateLh !== null && flowRateLh > 0 && flowTempC !== null && returnTempC !== null && returnTempC > flowTempC) {
        thermalKw = Math.max(0, (flowRateLh * (returnTempC - flowTempC) * 1.163) / 1000.0);
        thermalSource = 'physics_flow_dt';
      } else if (!isCoolOp && flowRateLh !== null && flowRateLh > 0 && flowTempC !== null && returnTempC !== null && flowTempC > returnTempC) {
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
      if (!isDefrostOp) {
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
      }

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
        compSpeedUnit,
        flowTargetC,
        copHc,
        copHwc,
        diagnostics,
        opMode,
      };
    }

    _renderHydraulicsStrip(live) {
      const hpModel = String(this._str('heatpump_model', '') || '').toLowerCase();
      const integralLbl = hpModel.includes('nibe') ? 'Degree Minutes' : 'Energy Integral';
      const items = [];
      if (live.flowRateLh !== null) {
        items.push(`<div class="hyd-pill" data-tip="Live heating circuit circulation rate (normalized to l/h)."><span>Flow Rate</span><strong>${Math.round(live.flowRateLh)} l/h</strong></div>`);
      }
      if (live.compUtilPct !== null || live.compSpeedRps !== null) {
        const parts = [];
        if (live.compUtilPct !== null) parts.push(`${live.compUtilPct.toFixed(0)}%`);
        if (live.compSpeedRps !== null) parts.push(`${live.compSpeedRps.toFixed(0)} ${this._escHtml(live.compSpeedUnit || 'rps')}`);
        items.push(`<div class="hyd-pill" data-tip="Live compressor modulation load and speed."><span>Compressor</span><strong>${parts.join(' · ')}</strong></div>`);
      }
      if (live.flowTargetC !== null) {
        items.push(`<div class="hyd-pill" data-tip="Heat pump controller desired flow temperature target."><span>Flow Target</span><strong>${live.flowTargetC.toFixed(1)}°C</strong></div>`);
      }
      if (live.copHc !== null || live.copHwc !== null) {
        const hc = live.copHc !== null ? live.copHc.toFixed(2) : '—';
        const hwc = live.copHwc !== null ? live.copHwc.toFixed(2) : '—';
        items.push(`<div class="hyd-pill" data-tip="Unit-reported seasonal COP for Space Heating and Hot Water."><span>Unit COP (Space/DHW)</span><strong>${hc} / ${hwc}</strong></div>`);
      }
      const d = live.diagnostics || {};
      if (d.water_pressure_bar !== undefined && d.water_pressure_bar !== null) {
        items.push(`<div class="hyd-pill" data-tip="Heating circuit water pressure (bar)."><span>Pressure</span><strong>${Number(d.water_pressure_bar).toFixed(2)} bar</strong></div>`);
      }
      if (d.energy_integral_deg_min !== undefined && d.energy_integral_deg_min !== null) {
        items.push(`<div class="hyd-pill" data-tip="Heat pump controller hysteresis integral controlling compressor start/stop cycles."><span>${integralLbl}</span><strong>${Number(d.energy_integral_deg_min).toFixed(0)} °min</strong></div>`);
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
          'heat_pump_power', 'hp_thermal_power', 'hp_flow_temp', 'hp_return_temp', 'hp_flow_rate', 'hp_compressor_util', 'hp_compressor_speed', 'hp_flow_target_baseline', 'hp_cop_hc', 'hp_cop_hwc', 'hp_diag_energy_integral', 'hp_diag_water_pressure', 'hp_diag_compressor_hours', 'hp_diag_compressor_starts', 'hp_operating_state', 'diverter_power', 'diverter_export_guard',
          'predicted_hp', 'hp_offpeak_usage', 'hp_peak_usage',
          'dhw_result', 'dhw_cylinder_temp', 'dhw_setpoint', 'hp_dhw_schedule',
          'mpc_master_switch', 'hp_quarantine', 'decay_cal_armed', 'cal_test_active',
        ];
      } else if (this._thermalSubTab === 'prediction') {
        keys = [
          'indoor_temp', 'outdoor_temp', 'predicted_hp', 'active_target_temp',
          'heat_pump_power', 'hp_thermal_power', 'hp_flow_temp', 'hp_return_temp',
          'hp_flow_rate', 'hp_offpeak_usage', 'hp_peak_usage', 'dhw_result',
          'coupled_thermal_execute', 'coupled_adaptive_search',
        ];
      } else if (this._thermalSubTab === 'tuning') {
        keys = [
          'indoor_temp', 'outdoor_temp', 'predicted_hp', 'active_target_temp',
          'heatpump_model', 'mpc_master_switch', 'hp_quarantine', 'dhw_auto_schedule',
          'dhw_smart_slot_boost', 'diverter_cheap_boost_mode',
          'coupled_thermal_execute', 'coupled_adaptive_search',
          'coupled_max_boost_c', 'coupled_max_coast_c', 'coupled_min_saving_gbp',
          'hp_room_mod', 'hp_dhw_schedule', 'dhw_custom_start_hour', 'hp_curve_auto_sync', 'diverter_boost_target', 'diverter_export_guard', 'diverter_status_entity',
          'target_temp_offpeak', 'target_temp_day', 'target_temp_cooling', 'target_flow_cooling',
          'hp_heating_curve', 'hp_summer_cutoff', 'hp_max_output', 'design_htc',
          'dhw_setpoint', 'dhw_volume', 'dhw_result', 'dhw_cylinder_temp',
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

      const e = this._config.entities || {};
      const entMap = {
        out: e.outdoor_temp || '',
        in: e.indoor_temp || '',
        flow: e.hp_flow_temp || '',
        ret: e.hp_return_temp || '',
        elec: e.heat_pump_power || '',
        therm: e.hp_thermal_power || '',
        flowRate: e.hp_flow_rate || '',
      };
      const entityIds = [...new Set(Object.values(entMap).filter(Boolean))];
      if (!entityIds.length) return;

      const now = new Date();
      const nowMs = now.getTime();
      if (!force && this._thermalHistLastFetchMs && nowMs - this._thermalHistLastFetchMs < 60000) return;

      this._thermalHistFetching = true;
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0);
      const startMs = startOfDay.getTime();

      const parsePts = (arr, unitConvertFn = null) => {
        if (!Array.isArray(arr)) return [];
        const out = [];
        arr.forEach((item) => {
          const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
          let val = parseFloat(item.s !== undefined ? item.s : item.state);
          if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) {
            if (unitConvertFn) val = unitConvertFn(val);
            out.push([Math.max(startMs, rawTs), val]);
          }
        });
        out.sort((a, b) => a[0] - b[0]);
        return out;
      };

      const isWattEntity = (eid) => {
        const st = eid && this._hass && this._hass.states && this._hass.states[eid];
        const u = String((st && st.attributes && st.attributes.unit_of_measurement) || '').trim().toLowerCase();
        return u === 'w';
      };
      const isLpmEntity = (eid) => {
        const st = eid && this._hass && this._hass.states && this._hass.states[eid];
        const u = String((st && st.attributes && st.attributes.unit_of_measurement) || '').trim().toLowerCase();
        return ['l/min', 'l/m', 'lpm', 'l min-1', 'liters/min', 'litres/min'].includes(u);
      };

      const integrateHourlyKwh = (pts) => {
        const hrs = {};
        if (!pts.length) return hrs;
        for (let i = 0; i < pts.length; i++) {
          const t0 = pts[i][0];
          const t1 = i + 1 < pts.length ? pts[i + 1][0] : nowMs;
          const kw = Math.max(0, pts[i][1]);
          if (t1 <= t0) continue;
          let cur = t0;
          while (cur < t1) {
            const d = new Date(cur);
            const h = d.getHours();
            const nextHr = new Date(d.getFullYear(), d.getMonth(), d.getDate(), h + 1, 0, 0, 0).getTime();
            const segEnd = Math.min(t1, nextHr);
            const dtH = (segEnd - cur) / 3600000;
            if (dtH > 0) hrs[h] = (hrs[h] || 0) + kw * dtH;
            cur = segEnd;
          }
        }
        return hrs;
      };

      const avgByHour = (pts) => {
        const acc = {};
        pts.forEach(([ts, v]) => {
          const h = new Date(ts).getHours();
          if (!acc[h]) acc[h] = { s: 0, n: 0 };
          acc[h].s += v; acc[h].n += 1;
        });
        const out = {};
        Object.keys(acc).forEach((h) => { out[h] = acc[h].s / acc[h].n; });
        return out;
      };

      try {
        const res = await this._hass.callWS({
          type: 'history/history_during_period',
          start_time: startOfDay.toISOString(),
          end_time: now.toISOString(),
          entity_ids: entityIds,
          minimal_response: true,
          no_attributes: true,
        });

        if (res && typeof res === 'object') {
          if (entMap.out) this._actualOutdoorPts = parsePts(res[entMap.out]);
          if (entMap.in) this._actualIndoorPts = parsePts(res[entMap.in]);
          if (entMap.flow) this._actualFlowPts = parsePts(res[entMap.flow]);
          if (entMap.ret) this._actualReturnPts = parsePts(res[entMap.ret]);

          const elecPts = entMap.elec ? parsePts(res[entMap.elec], (v) => (isWattEntity(entMap.elec) || v > 50 ? v / 1000 : v)) : [];
          this._actualHourlyKwh = integrateHourlyKwh(elecPts);

          const thermIsZeroYield = String(entMap.therm || '').toLowerCase().replace(/[^a-z0-9]/g, '').includes('currentyieldpower');
          const thermPts = entMap.therm ? parsePts(res[entMap.therm], (v) => (isWattEntity(entMap.therm) || v > 50 ? v / 1000 : v)) : [];
          const maxTherm = thermPts.reduce((m, p) => Math.max(m, p[1]), 0);
          const hourlyThermKwh = (thermPts.length && !(thermIsZeroYield && maxTherm <= 0.01)) ? integrateHourlyKwh(thermPts) : {};

          const frPts = entMap.flowRate ? parsePts(res[entMap.flowRate], (v) => (isLpmEntity(entMap.flowRate) ? v * 60 : v)) : [];
          const flowByH = avgByHour(this._actualFlowPts);
          const retByH = avgByHour(this._actualReturnPts);
          const frByH = avgByHour(frPts);

          const copByH = {};
          Object.keys(this._actualHourlyKwh).forEach((h) => {
            const ek = Number(this._actualHourlyKwh[h] || 0);
            if (ek < 0.08) return;
            let tk = Number(hourlyThermKwh[h] || 0);
            if (tk <= 0.05 && flowByH[h] !== undefined && retByH[h] !== undefined && frByH[h] !== undefined && flowByH[h] > retByH[h]) {
              tk = (frByH[h] * (flowByH[h] - retByH[h]) * 1.163) / 1000.0;
            }
            if (tk > 0.05) {
              const r = tk / ek;
              if (r >= 0.8 && r <= 9.0) copByH[h] = r;
            }
          });
          this._actualHourlyCop = copByH;
        }

        this._thermalHistLastFetchMs = Date.now();
        this._thermalHistFetching = false;
        if ((this._thermalSubTab === 'prediction' || this._thermalSubTab === 'tuning') && !this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      } catch (e) {
        this._thermalHistFetching = false;
      }
    }

    _resolveOverlayStrategy() {
      const ct = this._getCoupledThermalMeta();
      if (!ct || !ct.available || !Array.isArray(ct.strategies) || !ct.strategies.length) return null;
      if (this._selectedCoupledId === '') return null;
      if (this._selectedCoupledId && this._selectedCoupledId !== 'auto') {
        const hit = ct.strategies.find((r) => r && r.id === this._selectedCoupledId);
        if (hit) return hit;
      }
      // Auto mode: show Adaptive Optimal when enabled, else recommended strategy if it shifts
      const adap = ct.strategies.find((r) => r && r.id === 'adaptive');
      if (adap) return adap;
      const rec = ct.strategies.find((r) => r && r.id === ct.recommended_id);
      return rec && rec.id !== 'current' ? rec : null;
    }

    _getStrategyBaseTemp() {
      const ct = this._getCoupledThermalMeta();
      if (ct && ct.t_standard != null && Number.isFinite(Number(ct.t_standard))) {
        return Number(ct.t_standard);
      }
      return this._num('target_temp_day', 21.0);
    }

    _summarizeStrategyWindows(row) {
      if (!row || !Array.isArray(row.hourly_modes) || !row.hourly_modes.length) return '';
      const baseT = this._getStrategyBaseTemp();
      const todaySlice = row.hourly_modes.slice(0, 24);
      const isBoostSlot = (hm) => {
        const m = String((hm && hm.mode) || '');
        if (m.includes('Pre-Heat') || m.includes('Boost') || m.includes('Shift')) return true;
        const tc = Number(hm && hm.target_c);
        return (m.includes('Off-Peak') || row.id === 'current') && Number.isFinite(tc) && tc > (baseT + 0.05);
      };
      const isCoastSlot = (hm) => {
        const m = String((hm && hm.mode) || '');
        if (m.includes('Coast')) return true;
        const tc = Number(hm && hm.target_c);
        return Number.isFinite(tc) && tc < (baseT - 0.05);
      };
      const collectSpans = (matcher) => {
        const spans = [];
        let stHr = null;
        let lastHr = null;
        todaySlice.forEach((hm) => {
          const dtS = String((hm && hm.datetime) || '');
          const hr = parseInt(dtS.slice(11, 13), 10);
          if (!Number.isFinite(hr)) return;
          if (matcher(hm)) {
            if (stHr === null) { stHr = hr; lastHr = hr; }
            else if (hr === (lastHr + 1) % 24) { lastHr = hr; }
            else { spans.push([stHr, (lastHr + 1) % 24]); stHr = hr; lastHr = hr; }
          } else if (stHr !== null) {
            spans.push([stHr, (lastHr + 1) % 24]);
            stHr = null; lastHr = null;
          }
        });
        if (stHr !== null) spans.push([stHr, (lastHr + 1) % 24]);
        const f2 = (h) => `${String(h).padStart(2, '0')}:00`;
        return spans.slice(0, 2).map(([a, b]) => `${f2(a)}–${f2(b)}`).join(', ');
      };
      const preSpans = collectSpans(isBoostSlot);
      const coastSpans = collectSpans(isCoastSlot);
      const parts = [];
      if (preSpans) {
        if (row.id === 'current') {
          const maxBoostT = todaySlice.reduce((mx, hm) => (isBoostSlot(hm) ? Math.max(mx, Number(hm.target_c || 0)) : mx), 0);
          parts.push(`Off-Peak ${preSpans}${maxBoostT > baseT + 0.05 ? ` (${maxBoostT.toFixed(1)}°C)` : ''}`);
        } else {
          parts.push(`Pre-Heat ${preSpans}`);
        }
      }
      if (coastSpans) parts.push(`Coast ${coastSpans}`);
      if (!parts.length && row.active_target_c != null) {
        parts.push(`Steady ${Number(row.active_target_c).toFixed(1)}°C`);
      }
      if (row.dhw_slot_hour != null && Number(row.dhw_slot_hour) >= 0) {
        parts.push(`DHW ${String(Number(row.dhw_slot_hour)).padStart(2, '0')}:00`);
      }
      return parts.join(' · ');
    }

    _buildThermalChartsSvg(caps) {
      const hourlyData = this._attr('predicted_hp', 'hourly_data', []) || [];
      const live = this._getLiveHeatPumpMetrics();
      const now = new Date();
      const nowMs = now.getTime();
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0).getTime();
      const horizonHrs = this._predHorizon === '24h' ? 24 : 48;
      const endMs = startOfDay + horizonHrs * 3600 * 1000;
      const midnightTomorrowMs = startOfDay + 24 * 3600 * 1000;

      const hasLiveIndoor = this._hasValidEntity('indoor_temp');
      const liveIndoor = hasLiveIndoor
        ? this._num('indoor_temp', 21.0)
        : Number(this._attr('predicted_hp', 'effective_indoor_temp_c', this._num('active_target_temp', 21.0)));
      const hasLiveOutdoor = this._hasValidEntity('outdoor_temp');
      const liveOutdoor = hasLiveOutdoor
        ? this._num('outdoor_temp', 10.0)
        : Number(this._attr('predicted_hp', 'effective_outdoor_temp_c', 10.0));

      const rowsBySlot = new Array(horizonHrs).fill(null);
      hourlyData.forEach((r) => {
        if (!r || !r.datetime) return;
        const ts = new Date(r.datetime).getTime();
        if (!Number.isFinite(ts) || ts < startOfDay || ts >= endMs) return;
        const slot = Math.floor((ts - startOfDay) / 3600000);
        if (slot >= 0 && slot < horizonHrs) rowsBySlot[slot] = { ...r, ts };
      });

      const validRows = rowsBySlot.filter(Boolean);
      const actualOutSeries = [...this._actualOutdoorPts];
      if (hasLiveOutdoor) actualOutSeries.push([nowMs, liveOutdoor]);
      const actualInSeries = [...this._actualIndoorPts];
      if (hasLiveIndoor) actualInSeries.push([nowMs, liveIndoor]);
      const actualFlowSeries = [...this._actualFlowPts];
      if (live.flowTempC !== null) actualFlowSeries.push([nowMs, live.flowTempC]);
      const actualRetSeries = [...this._actualReturnPts];
      if (live.returnTempC !== null) actualRetSeries.push([nowMs, live.returnTempC]);

      if (!validRows.length && !actualOutSeries.length) {
        return `<div class="chart-card"><div class="empty-row">Awaiting heat pump forecast data... Click <strong>Predict HP</strong> to run the thermal model.</div></div>`;
      }

      let minTemp = Math.min(0, liveIndoor, hasLiveOutdoor ? liveOutdoor : 0);
      let maxTemp = Math.max(40, liveIndoor + 2);
      validRows.forEach((r) => {
        if (Number.isFinite(Number(r.temp_out))) minTemp = Math.min(minTemp, Number(r.temp_out));
        if (Number.isFinite(Number(r.simulated_t_in))) { minTemp = Math.min(minTemp, Number(r.simulated_t_in)); maxTemp = Math.max(maxTemp, Number(r.simulated_t_in)); }
        if (Number.isFinite(Number(r.target_flow))) maxTemp = Math.max(maxTemp, Number(r.target_flow));
      });
      [actualOutSeries, actualInSeries, actualFlowSeries, actualRetSeries].forEach((ser) => {
        ser.forEach((pt) => {
          if (Number.isFinite(pt[1])) {
            minTemp = Math.min(minTemp, pt[1]);
            maxTemp = Math.max(maxTemp, pt[1]);
          }
        });
      });
      minTemp = Math.floor(minTemp / 5) * 5;
      maxTemp = Math.ceil(maxTemp / 5) * 5;

      const W = 520, H1 = 200, padL = 34, padR = 16, padT = 14, padB = 24;
      const plotW = W - padL - padR, plotH1 = H1 - padT - padB;
      const xForTs = (ts) => padL + Math.max(0, Math.min(1, (ts - startOfDay) / (endMs - startOfDay))) * plotW;
      const yForTemp = (t) => padT + (1 - (t - minTemp) / Math.max(1, maxTemp - minTemp)) * plotH1;

      const tempGridSvg = [0, 1, 2, 3].map((i) => {
        const t = minTemp + ((maxTemp - minTemp) * i) / 3, y = yForTemp(t).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--giq-bdr-1)" stroke-width="1" /><text x="${padL - 5}" y="${(Number(y) + 3.5).toFixed(1)}" fill="var(--giq-text-lo)" font-size="9.5" text-anchor="end">${t.toFixed(0)}°</text>`;
      }).join('');

      const tickHours = horizonHrs === 48 ? [0, 8, 16, 24, 32, 40, 48] : [0, 4, 8, 12, 16, 20, 24];
      const fmtTick = (hr) => {
        if (hr === 24 && horizonHrs === 48) return 'Tom 00:00';
        if (hr === 48) return '+48h';
        if (hr === 24) return '24:00';
        return `${String(hr % 24).padStart(2, '0')}:00`;
      };
      const dayTicksA = tickHours.map((hr) => {
        const x = xForTs(startOfDay + hr * 3600 * 1000).toFixed(1);
        return `<text x="${x}" y="${H1 - 6}" fill="var(--giq-text-lo)" font-size="9.5" text-anchor="middle">${fmtTick(hr)}</text>`;
      }).join('');

      const buildContiguousPolylines = (extractor, stroke, width, dash = '', opacity = '1') => {
        const segs = []; let cur = [];
        for (let h = 0; h < horizonHrs; h++) {
          const r = rowsBySlot[h], val = r ? extractor(r) : null;
          if (val !== null && Number.isFinite(val)) cur.push(`${xForTs(r.ts).toFixed(1)},${yForTemp(val).toFixed(1)}`);
          else if (cur.length) { segs.push(cur); cur = []; }
        }
        if (cur.length) segs.push(cur);
        return segs.map((seg) => {
          if (seg.length === 1) { const [cx, cy] = seg[0].split(','); return `<circle cx="${cx}" cy="${cy}" r="2.2" fill="${stroke}" opacity="${opacity}" />`; }
          return `<polyline points="${seg.join(' ')}" fill="none" stroke="${stroke}" stroke-width="${width}"${dash ? ` stroke-dasharray="${dash}"` : ''} stroke-linecap="round" stroke-linejoin="round" opacity="${opacity}" />`;
        }).join('');
      };

      const downsampleSeries = (ser, maxPts = 120) => {
        if (ser.length <= maxPts) return ser;
        const step = Math.ceil(ser.length / maxPts);
        const out = [];
        for (let i = 0; i < ser.length; i += step) out.push(ser[i]);
        if (out[out.length - 1] !== ser[ser.length - 1]) out.push(ser[ser.length - 1]);
        return out;
      };
      const buildActualLine = (ser, stroke, width, opacity = '0.95') => {
        const ds = downsampleSeries(ser);
        if (ds.length < 2) return '';
        return `<polyline points="${ds.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForTemp(pt[1]).toFixed(1)}`).join(' ')}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" opacity="${opacity}" />`;
      };

      const flowTargetSvg = buildContiguousPolylines((r) => Number(r.target_flow), '#E91E63', '1.5', '3 2', '0.82');
      const predOutLineSvg = buildContiguousPolylines((r) => Number(r.temp_out), '#42A5F5', '1.6', '4 3', '0.88');
      const simInLineSvg = buildContiguousPolylines((r) => Number(r.simulated_t_in), '#FFC107', '2.1', '', '0.92');
      const actualOutLineSvg = buildActualLine(actualOutSeries, '#00E5FF', '2.0', '0.92');
      const actualInLineSvg = buildActualLine(actualInSeries, '#00E676', '2.2', '0.96');
      const actualFlowLineSvg = buildActualLine(actualFlowSeries, '#fb923c', '2.0', '0.95');
      const actualRetLineSvg = buildActualLine(actualRetSeries, '#38bdf8', '1.5', '0.78');

      // Optional strategy overlay (shaded Pre-Heat/Coast bands + target temp line + DHW marker)
      const ovStrat = this._resolveOverlayStrategy();
      let stratBandsSvg = '';
      let stratTargetSvg = '';
      let stratDhwSvg = '';
      let stratLegendHtml = '';
      if (ovStrat && Array.isArray(ovStrat.hourly_modes) && ovStrat.hourly_modes.length) {
        const baseT = this._getStrategyBaseTemp();
        const hourW = plotW / horizonHrs;
        const tPts = [];
        ovStrat.hourly_modes.forEach((hm) => {
          if (!hm || !hm.datetime) return;
          const ts = new Date(hm.datetime).getTime();
          if (!Number.isFinite(ts) || ts < startOfDay || ts >= endMs) return;
          const x1 = xForTs(ts);
          const m = String(hm.mode || '');
          const tcVal = Number(hm.target_c);
          const isPre = m.includes('Pre-Heat') || m.includes('Boost') || m.includes('Shift') || ((m.includes('Off-Peak') || ovStrat.id === 'current') && Number.isFinite(tcVal) && tcVal > (baseT + 0.05));
          const isCoast = m.includes('Coast') || (Number.isFinite(tcVal) && tcVal < (baseT - 0.05));
          if (isPre) {
            stratBandsSvg += `<rect x="${x1.toFixed(1)}" y="${padT}" width="${Math.max(2, hourW).toFixed(1)}" height="${plotH1}" fill="rgba(245,158,11,0.16)" />`;
          } else if (isCoast) {
            stratBandsSvg += `<rect x="${x1.toFixed(1)}" y="${padT}" width="${Math.max(2, hourW).toFixed(1)}" height="${plotH1}" fill="rgba(56,189,248,0.16)" />`;
          }
          if (Number.isFinite(tcVal)) {
            tPts.push(`${x1.toFixed(1)},${yForTemp(tcVal).toFixed(1)}`);
          }
        });
        if (tPts.length >= 2) {
          stratTargetSvg = `<polyline points="${tPts.join(' ')}" fill="none" stroke="#c084fc" stroke-width="2.0" stroke-dasharray="5 3" stroke-linecap="round" stroke-linejoin="round" opacity="0.95" />`;
        }
        if (ovStrat.dhw_slot_hour != null && Number(ovStrat.dhw_slot_hour) >= 0) {
          const dHr = Number(ovStrat.dhw_slot_hour);
          const dhwDays = horizonHrs === 48 ? [0, 24] : [0];
          dhwDays.forEach((dayOff) => {
            const dTs = startOfDay + (dayOff + dHr) * 3600 * 1000;
            if (dTs >= startOfDay && dTs < endMs) {
              const dx = xForTs(dTs).toFixed(1);
              stratDhwSvg += `<line x1="${dx}" y1="${padT}" x2="${dx}" y2="${padT + plotH1}" stroke="rgba(168,85,247,0.72)" stroke-width="1.3" stroke-dasharray="2 2" /><text x="${(Number(dx) + 2).toFixed(1)}" y="${padT + plotH1 - 4}" fill="#c084fc" font-size="8.5" font-weight="800">DHW</text>`;
            }
          });
        }
        stratLegendHtml = `<div class="tco-ov-bar"><span><i class="tco-dot-pre"></i>Pre-Heat · <i class="tco-dot-coast"></i>Coast · <i class="tco-dot-tgt"></i>Target (${this._escHtml(ovStrat.label || ovStrat.id)})</span><button type="button" class="tco-ov-clr" data-tco-clear="1" title="Hide strategy overlay">Hide ×</button></div>`;
      }

      const nowX = xForTs(nowMs).toFixed(1);
      const midX = xForTs(midnightTomorrowMs).toFixed(1);
      const midnightDivA = horizonHrs === 48
        ? `<line x1="${midX}" y1="${padT}" x2="${midX}" y2="${padT + plotH1}" stroke="var(--giq-bdr-2)" stroke-width="1" stroke-dasharray="2 3" /><text x="${(Number(midX) + 4).toFixed(1)}" y="${padT + 10}" fill="var(--giq-text-lo)" font-size="8.5" font-weight="700">TOMORROW</text>`
        : '';

      const horizonToggleHtml = `
        <div class="seg-group" style="margin-left:auto;">
          <button type="button" class="seg-btn ${horizonHrs === 24 ? 'active' : ''}" data-pred-horizon="24h">Today (24h)</button>
          <button type="button" class="seg-btn ${horizonHrs === 48 ? 'active' : ''}" data-pred-horizon="48h">48h</button>
        </div>
      `;

      const chartASvg = `
        <div class="chart-card">
          <div class="chart-header">
            <span class="chart-title">${horizonHrs === 48 ? '48-Hour' : 'Daily'} Thermal Stability &amp; Flow Curve</span>
            ${horizonToggleHtml}
          </div>
          <div class="chart-legend" style="margin-bottom:6px;">
            ${hasLiveIndoor ? `<span class="leg"><i style="background:#00E676"></i>Actual In (${liveIndoor.toFixed(1)}°)</span>` : ''}
            <span class="leg"><i style="background:#FFC107"></i>Sim In</span>
            <span class="leg"><i style="background:#E91E63"></i>Flow Target</span>
            ${actualFlowSeries.length ? `<span class="leg"><i style="background:#fb923c"></i>Actual Flow${live.flowTempC !== null ? ` (${live.flowTempC.toFixed(1)}°)` : ''}</span>` : ''}
            ${actualRetSeries.length ? `<span class="leg"><i style="background:#38bdf8"></i>Return${live.returnTempC !== null ? ` (${live.returnTempC.toFixed(1)}°)` : ''}</span>` : ''}
            <span class="leg" style="color:var(--giq-cyan-txt)"><i class="leg-dash"></i>Pred Out</span>
            ${hasLiveOutdoor ? `<span class="leg"><i style="background:#00E5FF"></i>Actual Out (${liveOutdoor.toFixed(1)}°)</span>` : ''}
          </div>
          ${stratLegendHtml}
          <svg viewBox="0 0 ${W} ${H1}" class="traj-svg">
            ${stratBandsSvg}${tempGridSvg}${midnightDivA}${stratDhwSvg}
            <line x1="${nowX}" y1="${padT}" x2="${nowX}" y2="${padT + plotH1}" stroke="rgba(255, 214, 0, 0.55)" stroke-width="1.2" stroke-dasharray="3 3" />
            ${flowTargetSvg}${predOutLineSvg}${actualOutLineSvg}${actualRetLineSvg}${actualFlowLineSvg}${simInLineSvg}${actualInLineSvg}${stratTargetSvg}
            ${hasLiveOutdoor ? `<circle cx="${nowX}" cy="${yForTemp(liveOutdoor).toFixed(1)}" r="3.4" fill="#00E5FF" stroke="#111318" stroke-width="1.2" />` : ''}
            ${live.flowTempC !== null ? `<circle cx="${nowX}" cy="${yForTemp(live.flowTempC).toFixed(1)}" r="3.4" fill="#fb923c" stroke="#111318" stroke-width="1.2" />` : ''}
            ${hasLiveIndoor ? `<circle cx="${nowX}" cy="${yForTemp(liveIndoor).toFixed(1)}" r="4.2" fill="#00E676" stroke="#111318" stroke-width="1.4" />` : ''}
            ${dayTicksA}
          </svg>
        </div>
      `;

      const H2 = 172, padR2 = 30, plotW2 = W - padL - padR2, plotH2 = H2 - padT - padB;
      const xForTs2 = (ts) => padL + Math.max(0, Math.min(1, (ts - startOfDay) / (endMs - startOfDay))) * plotW2;
      const actKwhMap = this._actualHourlyKwh || {};
      const actCopMap = this._actualHourlyCop || {};
      const hasActKwh = Object.keys(actKwhMap).length > 0;
      const hasActCop = Object.keys(actCopMap).length > 0;

      const maxKwh = Math.max(
        1.0,
        ...validRows.map((r) => Number(r.elec_demand_kwh) || 0),
        ...Object.values(actKwhMap).map((v) => Number(v) || 0)
      );
      const yForKwh = (v) => padT + (1 - Math.max(0, v) / maxKwh) * plotH2;
      const yForCop = (c) => padT + (1 - Math.max(0, Math.min(8, c)) / 8) * plotH2;

      const loadGridSvg = [0, maxKwh / 2, maxKwh].map((v) => {
        const y = yForKwh(v).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR2}" y2="${y}" stroke="var(--giq-bdr-1)" stroke-width="1" /><text x="${padL - 5}" y="${(Number(y) + 3.5).toFixed(1)}" fill="var(--giq-text-lo)" font-size="9.5" text-anchor="end">${v.toFixed(1)}</text>`;
      }).join('');
      const copAxisSvg = [0, 4, 8].map((c) => `<text x="${W - padR2 + 5}" y="${(yForCop(c) + 3.5).toFixed(1)}" fill="var(--giq-green-txt)" font-size="9.5" text-anchor="start">${c}x</text>`).join('');

      const barsSvg = [], actBarsSvg = [], copSegs = [], actCopPts = [];
      let curCopSeg = [];
      const bw = Math.max(4.5, (plotW2 / horizonHrs) * 0.64);
      const curHrToday = now.getHours();

      for (let h = 0; h < horizonHrs; h++) {
        const r = rowsBySlot[h];
        const tsCenter = startOfDay + (h + 0.5) * 3600000;
        const cx = xForTs2(tsCenter);
        if (r) {
          const kwh = Math.max(0, Number(r.elec_demand_kwh) || 0);
          const mode = String(r.operating_mode || 'heating');
          const fill = mode === 'cooling' ? '#29B6F6' : (mode === 'standby' ? 'rgba(148,163,184,0.28)' : '#FF7043');
          if (kwh > 0) {
            const y = yForKwh(kwh), bh = Math.max(1.5, padT + plotH2 - y);
            barsSvg.push(`<rect x="${(cx - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${fill}" opacity="0.82"><title>${r.datetime}: ${kwh.toFixed(2)} kWh pred (${mode}, COP ${Number(r.efficiency || 0).toFixed(1)})</title></rect>`);
          }
          const cop = Number(r.efficiency) || 0;
          if (cop > 0.2) curCopSeg.push(`${cx.toFixed(1)},${yForCop(cop).toFixed(1)}`);
          else if (curCopSeg.length) { copSegs.push(curCopSeg); curCopSeg = []; }
        } else if (curCopSeg.length) { copSegs.push(curCopSeg); curCopSeg = []; }

        if (h <= curHrToday && actKwhMap[h] !== undefined && Number(actKwhMap[h]) > 0.01) {
          const ak = Number(actKwhMap[h]);
          const ay = yForKwh(ak), abh = Math.max(1.5, padT + plotH2 - ay);
          const abw = Math.max(3.2, bw * 0.56);
          actBarsSvg.push(`<rect x="${(cx - abw / 2).toFixed(1)}" y="${ay.toFixed(1)}" width="${abw.toFixed(1)}" height="${abh.toFixed(1)}" rx="1.5" fill="rgba(255,213,79,0.28)" stroke="#FFD54F" stroke-width="1.2"><title>Actual ${String(h).padStart(2,'0')}:00: ${ak.toFixed(2)} kWh</title></rect>`);
        }
        if (h <= curHrToday && actCopMap[h] !== undefined) {
          actCopPts.push([cx, yForCop(Number(actCopMap[h])), Number(actCopMap[h]), h]);
        }
      }
      if (curCopSeg.length) copSegs.push(curCopSeg);

      const copLineSvg = copSegs.map((seg) => (
        seg.length === 1
          ? `<circle cx="${seg[0].split(',')[0]}" cy="${seg[0].split(',')[1]}" r="2.2" fill="#8BC34A" />`
          : `<polyline points="${seg.join(' ')}" fill="none" stroke="#8BC34A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />`
      )).join('');

      const actCopSvg = actCopPts.length
        ? `${actCopPts.length > 1 ? `<polyline points="${actCopPts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')}" fill="none" stroke="#00E5FF" stroke-width="1.8" stroke-dasharray="3 2" />` : ''}${actCopPts.map((p) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.8" fill="#00E5FF" stroke="#111318" stroke-width="1"><title>Measured ${String(p[3]).padStart(2,'0')}:00 COP ${p[2].toFixed(2)}</title></circle>`).join('')}`
        : '';

      const dayTicksB = tickHours.map((hr) => {
        const x = xForTs2(startOfDay + hr * 3600 * 1000).toFixed(1);
        return `<text x="${x}" y="${H2 - 6}" fill="var(--giq-text-lo)" font-size="9.5" text-anchor="middle">${fmtTick(hr)}</text>`;
      }).join('');
      const nowX2 = xForTs2(nowMs).toFixed(1);
      const midX2 = xForTs2(midnightTomorrowMs).toFixed(1);
      const midnightDivB = horizonHrs === 48
        ? `<line x1="${midX2}" y1="${padT}" x2="${midX2}" y2="${padT + plotH2}" stroke="var(--giq-bdr-2)" stroke-width="1" stroke-dasharray="2 3" />`
        : '';

      return `${chartASvg}<div class="chart-card"><div class="chart-header"><span class="chart-title">Predicted ${horizonHrs === 48 ? '48h ' : ''}Electrical Demand (kWh) &amp; COP</span><div class="chart-legend"><span class="leg"><i style="background:#FF7043"></i>Pred Heat</span>${caps.supports_cooling ? '<span class="leg"><i style="background:#29B6F6"></i>Cooling</span>' : ''}${hasActKwh ? '<span class="leg"><i style="background:#FFD54F"></i>Actual kWh</span>' : ''}<span class="leg"><i style="background:#8BC34A"></i>Pred COP</span>${hasActCop ? '<span class="leg"><i style="background:#00E5FF"></i>Measured COP</span>' : ''}</div></div><svg viewBox="0 0 ${W} ${H2}" class="traj-svg">${loadGridSvg}${copAxisSvg}${midnightDivB}${barsSvg.join('')}${actBarsSvg.join('')}<line x1="${nowX2}" y1="${padT}" x2="${nowX2}" y2="${padT + plotH2}" stroke="rgba(255, 214, 0, 0.55)" stroke-width="1.2" stroke-dasharray="3 3" />${copLineSvg}${actCopSvg}${dayTicksB}</svg></div>`;
    }

    _renderThermalViewSubbar(statusPillHtml = '') {
      if (this._kioskMode || this._thermalSubTab !== 'overview') return '';
      const isVis = this._thermalViewMode === 'visual';
      const layLbl = this._thermalLayoutMode === 'boxed' ? '⊞ Boxed' : (this._thermalLayoutMode === 'onhw' ? '◎ On-HW' : '⊞ Auto');
      return `
        <div class="tvis-subbar">
          <div class="tvis-subbar-left">${statusPillHtml}</div>
          <div class="tvis-subbar-right">
            ${isVis ? `<button type="button" class="tvis-sub-btn" data-th-layout-cycle title="Cycle 3D Layout: Auto / Boxed / On-HW">${layLbl}</button>` : ''}
            <div class="seg-group tvis-sub-seg">
              <button type="button" class="seg-btn ${isVis ? 'active' : ''}" data-th-view-set="visual">Visual</button>
              <button type="button" class="seg-btn ${!isVis ? 'active' : ''}" data-th-view-set="classic">Classic</button>
            </div>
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
        liveStatusBadgeHtml,
        forecast48hKwh,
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
      const retColor = isCooling ? '#f5a97f' : '#38bdf8';
      const ufhGlowColor = !isRunning || isDhwActive ? 'rgba(251,146,60,0)' : (isCooling ? 'rgba(56,189,248,0.20)' : 'rgba(251,146,60,0.22)');
      const cylFrac = hasCylinderSensor ? Math.max(0.05, Math.min(1.0, (dhwCylTemp - 18) / 47)) : 0.62;
      const cylFillH = (84 * cylFrac).toFixed(1);
      const cylFillY = (502 - 84 * cylFrac).toFixed(1);
      const cylColor = dhwCylTemp >= (dhwSet - 3) ? '#f97316' : (dhwCylTemp >= 38 ? '#f59e0b' : '#38bdf8');

      const hpValTxt = isRunning ? `${live.elecKw.toFixed(2)} kW` : 'Standby';
      const effLbl = isCooling ? 'EER' : 'COP';
      const heatOutInline = isRunning && live.thermalKw !== null && live.thermalKw > 0.05
        ? `<span class="tvis-sub-inline" data-tip="${live.thermalSource === 'physics_flow_dt' ? (isCooling ? 'Calculated live from Flow Rate × (Return − Flow) × 1.163.' : 'Calculated live from Flow Rate × (Flow − Return) × 1.163.') : (isCooling ? 'Live measured cooling output power.' : 'Live measured thermal output power.')}"> · ${live.thermalKw.toFixed(2)} kW ${isCooling ? 'cool' : 'out'}${live.thermalSource === 'physics_flow_dt' ? ' (ΔT)' : ''}</span>`
        : '';
      const coolEerSeas = spf.seasonal && spf.seasonal.cooling_eer;
      const copTxt = live.liveCop !== null
        ? `Live ${effLbl} ${live.liveCop.toFixed(2)}`
        : (isCooling && coolEerSeas
          ? `Seasonal EER ${Number(coolEerSeas).toFixed(2)}`
          : (spfSeasonal ? `Seasonal SPF ${Number(spfSeasonal).toFixed(2)}` : (copA7W35 ? `Rated ${Number(copA7W35).toFixed(1)}` : 'EN 14511')));
      const htcVal = Number(tl.htc_w_k || this._attr('predicted_hp', 'effective_htc_w_k', this._num('home_htc', 350)));
      const tauVal = Number(tl.tau_hours || (this._wsMeta && this._wsMeta.home_tau) || 94);
      const todaySpaceSpf = spf.today && spf.today.space_spf;
      const todayDhwSpf = spf.today && spf.today.dhw_spf;
      const seasSpaceSpf = (spf.seasonal && spf.seasonal.space_spf) || live.copHc;
      const seasDhwSpf = (spf.seasonal && spf.seasonal.dhw_spf) || live.copHwc;
      let spfSplitTxt = '';
      if (spfToday) {
        if (todaySpaceSpf && todayDhwSpf) {
          spfSplitTxt = ` (Space ${Number(todaySpaceSpf).toFixed(1)} / DHW ${Number(todayDhwSpf).toFixed(1)})`;
        } else if (todaySpaceSpf) {
          spfSplitTxt = ` (Space ${Number(todaySpaceSpf).toFixed(1)})`;
        } else if (todayDhwSpf) {
          spfSplitTxt = ` (DHW ${Number(todayDhwSpf).toFixed(1)})`;
        }
      } else if (seasSpaceSpf || seasDhwSpf) {
        spfSplitTxt = ` · Seasonal Space ${seasSpaceSpf ? Number(seasSpaceSpf).toFixed(1) : '—'} / DHW ${seasDhwSpf ? Number(seasDhwSpf).toFixed(1) : '—'}`;
      }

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
        <div class="tvis-box ac-green" data-th-nav="prediction">
          <div class="tvis-box-top">
            <span class="tvis-box-title">Today &amp; 48h Forecast</span>
            <span class="tvis-tag green">${this._escHtml(ctrlStateLabel)}</span>
          </div>
          <div class="tvis-box-val">${predTotalKwh.toFixed(1)} kWh${forecast48hKwh !== null ? ` <span class="tvis-sub-inline">/ ${forecast48hKwh.toFixed(1)} 48h</span>` : ''}</div>
          <div class="tvis-box-sub">Off-Peak ${Number(predOffpeak).toFixed(1)} · Peak ${Number(predPeak).toFixed(1)} kWh · ${ctrlSub}</div>
        </div>`;

      return `
        ${this._renderThermalViewSubbar(liveStatusBadgeHtml)}
        ${tAlerts.length ? `<div class="alerts-stack">${tAlerts.join('')}</div>` : ''}
        <div class="tvis-root ${modeCls}">
          <div class="tvis-strip">
            <div class="tvis-strip-item"><span class="tvis-dot" style="background:${isCooling ? '#38bdf8' : (live.opMode === 'defrost' ? '#a855f7' : '#fb923c')}"></span>Mode: <strong>${this._escHtml(activeMode)}</strong></div>
            <div class="tvis-strip-item"><span class="tvis-dot" style="background:#38bdf8"></span>Outdoor: <strong>${outdoorTemp.toFixed(1)}°C</strong>${hasLiveOutdoor ? '' : ' (Weather)'}</div>
            ${live.flowTempC !== null && live.returnTempC !== null
              ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f59e0b"></span>Flow / Ret: <strong>${live.flowTempC.toFixed(1)}° / ${live.returnTempC.toFixed(1)}°C</strong>${live.deltaTC !== null ? ` (ΔT ${live.deltaTC.toFixed(1)}°)` : ''}</div>`
              : (live.flowTempC !== null ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f59e0b"></span>Flow: <strong>${live.flowTempC.toFixed(1)}°C</strong></div>` : '')}
            ${live.flowTargetC !== null && live.flowTargetC > 1.0 ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#f97316"></span>Target: <strong>${live.flowTargetC.toFixed(1)}°C</strong></div>` : ''}
            ${isRunning && live.compUtilPct !== null ? `<div class="tvis-strip-item"><span class="tvis-dot" style="background:#14b8a6"></span>Comp: <strong>${live.compUtilPct.toFixed(0)}%</strong>${live.compSpeedRps !== null ? ` (${live.compSpeedRps.toFixed(0)} ${this._escHtml(live.compSpeedUnit || 'rps')})` : ''}</div>` : ''}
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
                      <circle cx="0" cy="0" r="3.2" fill="${isRunning ? (isCooling ? '#38bdf8' : (live.opMode === 'defrost' ? '#a855f7' : '#fb923c')) : '#64748b'}"/>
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
                    <path d="${isDhwActive ? 'M 695.0 542.0 L 662.0 558.9 Q 654.0 563.0 645.7 566.6 L 632.3 572.4 Q 624.0 576.0 615.9 572.2 L 568.1 549.8 Q 560.0 546.0 552.1 541.8 L 535.0 532.6 Q 532.0 531.0 528.6 531.4 L 527.4 531.6 Q 524.0 532.0 520.9 533.4 L 499.2 543.6 Q 492.0 547.0 484.7 550.4 L 464.0 560.0' : 'M 695.0 542.0 L 662.0 558.9 Q 654.0 563.0 645.7 566.6 L 632.3 572.4 Q 624.0 576.0 615.9 572.2 L 568.1 549.8 Q 560.0 546.0 552.1 541.8 L 532.0 531.0'}" fill="none" stroke="#38bdf8" stroke-opacity="${isDhwActive ? '0.42' : '0.24'}" stroke-width="4.2" stroke-linejoin="round" stroke-linecap="round"/>
                    <path class="tvis-flow" style="${isRunning && isDhwActive ? '' : 'display:none;'}" d="M 695.0 542.0 L 662.0 558.9 Q 654.0 563.0 645.7 566.6 L 632.3 572.4 Q 624.0 576.0 615.9 572.2 L 568.1 549.8 Q 560.0 546.0 552.1 541.8 L 535.0 532.6 Q 532.0 531.0 528.6 531.4 L 527.4 531.6 Q 524.0 532.0 520.9 533.4 L 499.2 543.6 Q 492.0 547.0 484.7 550.4 L 464.0 560.0" fill="none" stroke="#38bdf8" stroke-width="3.8" stroke-linejoin="round" stroke-linecap="round" filter="url(#tvisGlowCool)"/>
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
              <div class="tvis-vignette" aria-hidden="true"></div>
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
      else {
        const calAdvHtml = this._renderCalibrationAdvisorBanner();
        if (calAdvHtml) tAlerts.push(calAdvHtml);
      }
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
      const opLabel = live.opMode === 'dhw' ? 'Hot Water' : (live.opMode.charAt(0).toUpperCase() + live.opMode.slice(1));

      let statusPillCls = 'pill-green';
      let statusText = 'Standby';
      if (live.hasPowerSensor) {
        statusPillCls = isRunning ? ((live.opMode === 'dhw' || live.opMode === 'cooling') ? 'pill-cyan' : (live.opMode === 'defrost' ? 'pill-purple' : 'pill-amber')) : 'pill-green';
        statusText = isRunning
          ? `${this._escHtml(opLabel)} · ${live.elecKw.toFixed(2)} kW${live.liveCop !== null ? ` · Live ${live.opMode === 'cooling' ? 'EER' : 'COP'} ${live.liveCop.toFixed(1)}` : ''}`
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
        const isCoolNow = live.opMode === 'cooling';
        livePerfLabel = isCoolNow ? 'LIVE MEASURED EER' : 'LIVE MEASURED COP';
        livePerfVal = `Live ${isCoolNow ? 'EER' : 'COP'} ${live.liveCop.toFixed(2)}`;
        livePerfCls = isCoolNow ? 'cyan' : 'green';
        if (live.thermalKw !== null && isRunning) livePerfSubParts.push(`${isCoolNow ? 'Cooling' : 'Heat'} <strong>${live.thermalKw.toFixed(2)} kW</strong>`);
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

      const hourlyAll = this._attr('predicted_hp', 'hourly_data', []) || [];
      const forecast48hKwh = hourlyAll.length > 24
        ? hourlyAll.slice(0, 48).reduce((s, r) => s + (Number(r && r.elec_demand_kwh) || 0), 0)
        : null;
      const liveStatusBadgeHtml = `<div class="status-pill ${statusPillCls}"><span class="pill-pulse"></span>${statusText}</div>`;

      if (this._thermalViewMode === 'visual') {
        return this._renderVisualOverviewTab({
          tAlerts, hasLiveIndoor, indoorAvg, activeTarget, activeMode, outdoorTemp, hasLiveOutdoor,
          hpModel, copA7W35, predTotalKwh, predOffpeak, predPeak, dhwCost, dhwSub, dhwQuickBoostHtml,
          hasCylinderSensor, dhwCylTemp, dhwSet, dhwScheduleMode, live, isRunning, roomPills,
          ctrlStateLabel, ctrlSub, liveStatusBadgeHtml, forecast48hKwh,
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
            <div class="stat-tile" data-tip="${live.liveCop !== null ? (live.opMode === 'cooling' ? 'Live measured EER calculated from cooling output ÷ electrical power.' : 'Live measured COP calculated from thermal heat output ÷ electrical power.') : 'Live heat pump power and efficiency telemetry. Adding Flow Temp or Thermal Output sensors in Options improves COP/EER accuracy.'}"><div class="stat-label">${livePerfLabel}</div><div class="stat-val ${livePerfCls}">${livePerfVal}</div><div class="stat-sub">${livePerfSubParts.join(' · ')}</div></div>
            <div class="stat-tile"${decisionSummary ? ` data-tip="${this._escHtml(decisionSummary)}"` : ''}><div class="stat-label">CONTROL & RESERVE</div><div class="stat-val ${ctrlStateCls}">${ctrlStateLabel}</div><div class="stat-sub">${ctrlSub}</div></div>
          </div>
          ${roomPills ? `<div class="room-strip">${roomPills}</div>` : ''}
          ${this._renderHydraulicsStrip(live)}
        </div>
      `;
    }
    _getCoupledThermalMeta() {
      const fromAttr = this._attr('predicted_hp', 'coupled_thermal', null);
      if (fromAttr && typeof fromAttr === 'object') return fromAttr;
      if (this._wsMeta && this._wsMeta.coupled_thermal && typeof this._wsMeta.coupled_thermal === 'object') {
        return this._wsMeta.coupled_thermal;
      }
      return null;
    }

    _isTariffConfigured() {
      const attrVal = this._attr('predicted_hp', 'tariff_configured', null);
      if (typeof attrVal === 'boolean') return attrVal;
      const ct = this._getCoupledThermalMeta();
      if (ct && typeof ct.tariff_configured === 'boolean') return ct.tariff_configured;
      if (this._wsMeta && typeof this._wsMeta.tariff_configured === 'boolean') return this._wsMeta.tariff_configured;
      return true;
    }

    _renderCoupledStrategyCard() {
      const ct = this._getCoupledThermalMeta();
      const tariffOk = this._isTariffConfigured();
      const showBatteryCol = Boolean(
        ct && (ct.topology === 'hp_solar_battery' || ct.topology === 'hp_battery')
      );
      const currSym = (this._getCurrency && this._getCurrency().symbol) || '£';
      const fmtMoney = (v) => `${v < 0 ? '-' : ''}${currSym}${Math.abs(Number(v) || 0).toFixed(2)}`;

      const renderTableHtml = (rows, recId, execOn, showMinSoc) => `
        <div class="tco-tbl-wrap">
          <table class="tco-tbl">
            <thead>
              <tr>
                <th>Strategy</th>
                <th>48h Home Net</th>
                <th>HP kWh</th>
                <th>COP</th>
                <th>${showMinSoc ? 'Temp / Min SoC' : 'Temp Band'}</th>
              </tr>
            </thead>
            <tbody>
              ${rows.map((r) => {
                const isRec = r.id === recId;
                const dVal = Number(r.delta_vs_current_48h_gbp || 0);
                const dCls = dVal < -0.02 ? 'green' : (dVal > 0.02 ? 'amber' : 'muted');
                const dTxt = r.id === 'current'
                  ? 'Baseline'
                  : `${dVal <= 0 ? 'Save ' : '+'}${fmtMoney(Math.abs(dVal))}`;
                const badge = isRec
                  ? `<span class="tco-badge rec">${execOn ? 'Executing' : 'Recommended'}</span>`
                  : (r.within_comfort_band
                    ? '<span class="tco-badge ok">In Band</span>'
                    : '<span class="tco-badge warn">Outside</span>');
                const isAdap = r.id === 'adaptive';
                const dhwHrTxt = (isAdap && r.dhw_slot_hour != null) ? `DHW ${String(Number(r.dhw_slot_hour)).padStart(2, '0')}:00` : '';
                const adapMeta = isAdap
                  ? [r.pattern_label, dhwHrTxt, r.risk_posture ? `${r.risk_posture}` : ''].filter(Boolean).join(' · ')
                  : '';
                const p10Reg = r.p10_regret_gbp != null ? Number(r.p10_regret_gbp) : null;
                const p10Soc = r.p10_min_soc_pct != null ? Number(r.p10_min_soc_pct) : null;
                const robLbl = String(r.robustness || '');
                const robCls = robLbl === 'Robust' ? 'ok' : (robLbl === 'Fragile' ? 'frag' : 'warn');
                const robChip = robLbl ? `<span class="tco-badge ${robCls}" title="Cold+Cloudy P10 stress test (-2°C, 55% solar, +12% load): +${fmtMoney(p10Reg || 0)} downside${p10Soc !== null ? ` · P10 Min ${p10Soc.toFixed(0)}% SoC` : ''}">${this._escHtml(robLbl)}</span>` : '';
                const p10Extra = p10Reg !== null ? ` · P10 Risk +${fmtMoney(p10Reg)}${p10Soc !== null ? ` (Min ${p10Soc.toFixed(0)}% SoC)` : ''}` : '';
                const dhwLossExtra = (isAdap && Math.abs(Number(r.dhw_standing_loss_gbp || 0)) >= 0.01) ? ` · DHW Loss ${Number(r.dhw_standing_loss_gbp) >= 0 ? '+' : ''}${fmtMoney(r.dhw_standing_loss_gbp)}` : '';
                const breakdownTip = `Energy ${fmtMoney(r.energy_48h_gbp || r.net_48h_gbp)} · Thermal bank ${Number(r.thermal_bank_adj_gbp || 0) >= 0 ? '+' : ''}${fmtMoney(r.thermal_bank_adj_gbp || 0)}${dhwLossExtra}${p10Extra}${Number(r.backup_penalty_gbp || 0) > 0 ? ` · Backup ${fmtMoney(r.backup_penalty_gbp)}` : ''}`;
                const tempTxt = `${Number(r.min_temp_c || 0).toFixed(1)}–${Number(r.max_temp_c || 0).toFixed(1)}°C`;
                const activeOv = this._resolveOverlayStrategy();
                const isPlotted = Boolean(activeOv && activeOv.id === r.id);
                const winSum = this._summarizeStrategyWindows(r);
                const plotChip = isPlotted ? '<span class="tco-badge plot">Plotted</span>' : '';
                const stressSub = p10Reg !== null ? `<div class="tco-sub tco-muted">P10 +${this._escHtml(fmtMoney(p10Reg))}</div>` : '';
                const socSub = showMinSoc && r.min_soc_pct !== null && r.min_soc_pct !== undefined
                  ? `<div class="tco-sub">Min ${Number(r.min_soc_pct).toFixed(0)}%${p10Soc !== null ? ` (P10 ${p10Soc.toFixed(0)}%)` : ''} SoC</div>`
                  : '';
                return `
                  <tr class="${isRec ? 'tco-row-rec' : ''}${isPlotted ? ' tco-row-sel' : ''}" data-tco-select="${this._escHtml(r.id)}" title="Click to plot ${this._escHtml(r.label || r.id)} Pre-Heat, Coast &amp; DHW windows on the 48h chart above">
                    <td>
                      <div class="tco-name">${this._escHtml(r.label || r.id)}</div>
                      <div class="tco-sub">${badge} ${robChip} ${plotChip}${adapMeta ? ` <span class="tco-sub-meta">${this._escHtml(adapMeta)}</span>` : ''}</div>
                      ${winSum ? `<div class="tco-win-sum">${this._escHtml(winSum)}</div>` : ''}
                    </td>
                    <td title="${this._escHtml(breakdownTip)}">
                      <div><strong>${this._escHtml(fmtMoney(r.net_48h_gbp))}</strong></div>
                      <div class="tco-sub tco-${dCls}">${this._escHtml(dTxt)}</div>
                      ${stressSub}
                    </td>
                    <td>${Number(r.hp_kwh_48h || 0).toFixed(1)}</td>
                    <td>${r.avg_cop ? Number(r.avg_cop).toFixed(2) : '—'}</td>
                    <td>
                      <div>${tempTxt}</div>
                      ${socSub}
                    </td>
                  </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      `;

      if (!tariffOk) {
        const previewRows = [
          { id: 'current', label: 'Current Schedule', net_48h_gbp: 0, delta_vs_current_48h_gbp: 0, hp_kwh_48h: 18.4, avg_cop: 4.10, min_temp_c: 20.5, max_temp_c: 21.5, within_comfort_band: true },
          { id: 'flat', label: 'Flat Steady', net_48h_gbp: 0, delta_vs_current_48h_gbp: 0, hp_kwh_48h: 17.9, avg_cop: 4.35, min_temp_c: 20.9, max_temp_c: 21.1, within_comfort_band: true },
          { id: 'gentle_shift', label: 'Gentle Tariff Shift', net_48h_gbp: 0, delta_vs_current_48h_gbp: 0, hp_kwh_48h: 18.2, avg_cop: 4.22, min_temp_c: 20.5, max_temp_c: 21.5, within_comfort_band: true },
          { id: 'deep_shift', label: 'Deep / Solar Shift', net_48h_gbp: 0, delta_vs_current_48h_gbp: 0, hp_kwh_48h: 18.9, avg_cop: 4.05, min_temp_c: 20.2, max_temp_c: 22.0, within_comfort_band: false },
        ];
        return `
          <div class="tco-card tco-locked">
            <div class="tco-head">
              <div>
                <div class="stat-label" style="margin-bottom:2px;">COUPLED THERMAL STRATEGY ADVISOR</div>
                <div class="tco-title">48-Hour Strategy Comparison</div>
              </div>
              <span class="status-pill pill-amber">Tariff Needed</span>
            </div>
            <div class="tco-blur-wrap">
              <div class="tco-blur-bg">
                ${renderTableHtml(previewRows, 'gentle_shift', false, false)}
              </div>
              <div class="tco-overlay">
                <div class="tco-overlay-box">
                  <div class="tco-overlay-title">Electricity Tariff Required</div>
                  <div class="tco-overlay-txt">Standard 48-hour kWh forecasting and thermal learning remain active. Add your electricity tariff in GridIQ settings to compare heating strategy costs and enable coupled optimization.</div>
                  <button type="button" class="pill-btn tco-cfg-btn" data-open-gridiq-cfg="1">Configure Tariff</button>
                </div>
              </div>
            </div>
          </div>
        `;
      }

      if (!ct || !ct.available || !Array.isArray(ct.strategies) || !ct.strategies.length) {
        const msg = (ct && ct.why) ? ct.why : 'Run Predict HP to evaluate competing 48-hour thermal strategies against your active tariff.';
        return `
          <div class="tco-card">
            <div class="tco-head">
              <div>
                <div class="stat-label" style="margin-bottom:2px;">COUPLED THERMAL STRATEGY ADVISOR</div>
                <div class="tco-title">48-Hour Strategy Comparison</div>
              </div>
              <span class="status-pill pill-cyan">Read-Only Advisor</span>
            </div>
            <div class="tco-why">${this._escHtml(msg)}</div>
          </div>
        `;
      }

      const topoLabels = {
        hp_solar_battery: 'Full Coupled (Battery DP)',
        hp_battery: 'Battery + Heat Pump (DP)',
        hp_solar: 'Solar + Heat Pump',
        hp_only: 'Heat Pump Only (Tariff)',
      };
      const topoBadge = topoLabels[ct.topology] || 'Tariff Model';
      const execOn = Boolean(this._isOn('coupled_thermal_execute') && ct.execute_enabled !== false);
      const ledger = ct.ledger || {};
      const d7 = ledger.days_7 || {};
      const d30 = ledger.days_30 || {};
      const modePill = execOn
        ? '<span class="status-pill pill-green">Auto-Execute ON</span>'
        : '<span class="status-pill pill-cyan">Read-Only Advisor</span>';

      return `
        <div class="tco-card">
          <div class="tco-head">
            <div>
              <div class="stat-label" style="margin-bottom:2px;">COUPLED THERMAL STRATEGY ADVISOR · ${this._escHtml(topoBadge.toUpperCase())}</div>
              <div class="tco-title">48-Hour Strategy Comparison${ct.tariff_label ? ` <span class="tco-sub-tariff">${this._escHtml(ct.tariff_label)}</span>` : ''}</div>
            </div>
            ${modePill}
          </div>
          ${ct.why ? `<div class="tco-why">${this._escHtml(ct.why)}</div>` : ''}
          ${renderTableHtml(ct.strategies, ct.recommended_id, execOn, showBatteryCol)}
          <div class="tco-ledger">
            <span><strong>7d Opportunity:</strong> ${this._escHtml(fmtMoney(d7.saving_gbp || 0))} (${Number(d7.shift_wins || 0)} shift / ${Number(d7.flat_wins || 0)} flat / ${Number(d7.current_wins || 0)} current)</span>
            <span><strong>30d Opportunity:</strong> ${this._escHtml(fmtMoney(d30.saving_gbp || 0))} across ${Number(d30.days || 0)}d logged</span>
          </div>
        </div>
      `;
    }

    _renderPredictionTab() {
      const { caps } = this._getHeatPumpMeta();
      const hourlyAll = this._attr('predicted_hp', 'hourly_data', []) || [];
      const now = new Date();
      const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0).getTime();
      const startTom = startToday + 24 * 3600000;
      const endTom = startToday + 48 * 3600000;

      const todayKwh = this._num('predicted_hp', 0);
      const offpeakKwh = this._num('hp_offpeak_usage', this._attr('predicted_hp', 'today_offpeak_kwh', 0));
      const peakKwh = this._num('hp_peak_usage', this._attr('predicted_hp', 'today_peak_kwh', 0));
      let tomKwh = 0, tomCnt = 0;
      hourlyAll.forEach((r) => {
        if (!r || !r.datetime) return;
        const ts = new Date(r.datetime).getTime();
        if (ts >= startTom && ts < endTom) {
          tomKwh += Number(r.elec_demand_kwh) || 0;
          tomCnt += 1;
        }
      });
      const total48 = todayKwh + tomKwh;
      const actTodayKwh = Object.values(this._actualHourlyKwh || {}).reduce((s, v) => s + (Number(v) || 0), 0);

      const predActions = [
        { btnKey: 'btn_predict_hp', svc: 'gridiq.predict_heatpump_load', label: 'Predict HP', color: '#FF7043', tip: 'Re-runs the 48-hour thermal envelope & weather forecast prediction.', svg: '<svg viewBox="0 0 24 24"><path d="M11 21h-1l1-7H7.5c-.58 0-.57-.32-.38-.66.19-.34.05-.08.07-.12C8.48 10.94 10.42 7.54 13 3h1l-1 7h3.5c.49 0 .56.33.47.51l-.07.15C12.96 17.55 11 21 11 21z"/></svg>' },
        { btnKey: 'btn_optimize_dhw', svc: 'gridiq.optimize_dhw', label: 'Optimize DHW', color: '#29B6F6', tip: 'Recalculates daily hot water demand and cost forecast.', svg: '<svg viewBox="0 0 24 24"><path d="M12 2c-5.33 4.55-8 8.48-8 11.8 0 4.98 3.8 8.2 8 8.2s8-3.22 8-8.2c0-3.32-2.67-7.25-8-11.8z"/></svg>' },
      ];

      return `
        <div class="stats-grid" style="margin-bottom:12px;">
          <div class="stat-tile"><div class="stat-label">TODAY FORECAST</div><div class="stat-val amber">${todayKwh.toFixed(1)} kWh</div><div class="stat-sub">Off-Peak ${Number(offpeakKwh).toFixed(1)} · Peak ${Number(peakKwh).toFixed(1)} kWh</div></div>
          <div class="stat-tile"><div class="stat-label">TOMORROW FORECAST</div><div class="stat-val cyan">${tomCnt ? `${tomKwh.toFixed(1)} kWh` : 'Pending'}</div><div class="stat-sub">${tomCnt ? `${tomCnt}h weather outlook` : 'Awaiting 48h weather slots'}</div></div>
          <div class="stat-tile"><div class="stat-label">48-HOUR TOTAL</div><div class="stat-val green">${total48.toFixed(1)} kWh</div><div class="stat-sub">${actTodayKwh > 0.05 ? `Actual today so far: <strong>${actTodayKwh.toFixed(1)} kWh</strong>` : 'Updates automatically every hour'}</div></div>
        </div>

        <div class="thermal-charts-stack">
          ${this._buildThermalChartsSvg(caps)}
        </div>

        ${this._renderCoupledStrategyCard()}

        <div class="actions-row-5" style="margin-top:12px;">
          ${predActions.map((a) => `<button class="act-btn" data-btn-key="${this._escHtml(a.btnKey)}" data-svc="${this._escHtml(a.svc)}" data-label="${this._escHtml(a.label)}" data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`).join('')}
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
        'Samsung EHS Mono HT 12kW (R32)',
        'Samsung EHS Mono HT 14kW (R32)',
        'Samsung EHS Mono R290 5kW',
        'Samsung EHS Mono R290 8kW',
        'Samsung EHS Mono R290 12kW',
        'Samsung EHS Mono R290 16kW',
        'Samsung EHS Mono R32 5kW (Gen 6)',
        'Samsung EHS Mono R32 8kW (Gen 6)',
        'Samsung EHS Mono R32 12kW (Gen 6)',
        'Samsung EHS Mono R32 16kW (Gen 6)',
        'Grant Aerona³ 10kW (R32)',
        'Generic / Custom ASHP',
      ];
      const mfrGroupMap = {};
      const wsMfrMap = this._wsMeta && this._wsMeta.thermal_meta && this._wsMeta.thermal_meta.models_by_manufacturer;
      if (wsMfrMap && typeof wsMfrMap === 'object' && Object.keys(wsMfrMap).length > 0) {
        Object.entries(wsMfrMap).forEach(([k, arr]) => {
          if (Array.isArray(arr) && arr.length) mfrGroupMap[k] = arr;
        });
      } else {
        modelOpts.forEach((m) => {
          const s = String(m || '');
          const mfr = s.startsWith('Vaillant') ? 'Vaillant'
            : (s.startsWith('Mitsubishi') ? 'Mitsubishi'
              : (s.startsWith('Daikin') ? 'Daikin'
                : (s.startsWith('Samsung') ? 'Samsung'
                  : (s.startsWith('Grant') ? 'Grant' : 'Generic'))));
          if (!mfrGroupMap[mfr]) mfrGroupMap[mfr] = [];
          mfrGroupMap[mfr].push(s);
        });
      }
      const mfrList = Object.keys(mfrGroupMap);
      const curMfrFromModel = mfrList.find((k) => (mfrGroupMap[k] || []).includes(hpModel)) || mfrList[0] || 'Vaillant';
      const activeHpMfr = (this._hpMfrSel && mfrGroupMap[this._hpMfrSel]) ? this._hpMfrSel : curMfrFromModel;
      const filteredModelOpts = (mfrGroupMap[activeHpMfr] && mfrGroupMap[activeHpMfr].length) ? mfrGroupMap[activeHpMfr] : modelOpts;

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
      const copSpecTip = copAnchors ? `Source: ${copSource} — Anchors: ${copAnchors}. Switch to Generic / Custom ASHP to override capacity manually.` : `Source: ${copSource}.`;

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

      const tOffpeak = this._num('target_temp_offpeak', 21.5), tDay = this._num('target_temp_day', 21.0), tCool = this._num('target_temp_cooling', 23.0), flowCool = this._num('target_flow_cooling', 15.0);
      const curve = this._num('hp_heating_curve', 0.4), cutoff = this._num('hp_summer_cutoff', 17.0), maxOut = this._num('hp_max_output', 7.0);
      const dhwSet = this._num('dhw_setpoint', 50.0), dhwVol = this._num('dhw_volume', 300);

      const canControlMpc = !caps.is_advisory_only && (caps.supports_flow_temp_control || caps.supports_room_temp_control);
      const canControlDhw = !caps.is_advisory_only && (caps.supports_dhw_boost || caps.supports_dhw_setpoint_write || caps.supports_diverter_boost);
      const showHeatingCurve = caps.supports_heating_curve_write || caps.is_advisory_only;
      const showDhwSizing = dhwSched !== 'None / Separate';

      const tuningActions = [];
      if (caps.supports_dhw_boost && showDhwSizing) {
        tuningActions.push({
          btnKey: 'btn_boost_dhw',
          svc: 'gridiq.boost_dhw',
          label: 'Boost DHW',
          color: '#FF5252',
          tip: 'Forces the heat pump to heat the DHW cylinder to target setpoint immediately.',
          svg: '<svg viewBox="0 0 24 24"><path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/><path d="M13 10.5l-2.5 4h2l-.5 3 2.5-4h-2z" fill="#111827"/></svg>',
        });
      }

      const shortAdapter = adapterName
        .replace(' (No Control — Forecast & Battery Reserve)', '')
        .replace(' (myVAILLANT / MELCloud / Daikin / NIBE / Samsung / Panasonic)', '');
      const capacityCardHtml = isCustomProfile
        ? `<div class="ctrl-box no-mb"><div class="slider-top"><span class="ctrl-label">HP Thermal Capacity</span><span class="slider-val amber" data-fmt="kw1">${maxOut.toFixed(1)} kW</span></div><input type="range" min="3.0" max="20.0" step="0.5" value="${maxOut}" data-slider="hp_max_output" /></div>`
        : `<div class="stat-tile" data-tip="${this._escHtml(copSpecTip)}"><div class="stat-label">EN 14511 PROFILE SPECS</div><div class="stat-val amber">${ratedKw.toFixed(1)} kW · COP ${copA7W35.toFixed(2)}</div><div class="stat-sub">Min Mod: <strong>${minElecW} W</strong> · ${this._escHtml(refrigerant)} · ${this._escHtml(shortAdapter)}</div><div class="stat-sub" style="margin-top:2px;font-size:10px;opacity:0.8;">Source: ${this._escHtml(copSource)}</div></div>`;

      const wrapCtrlAcc = (key, title, summary, bodyHtml, tone = '') => {
        const isOpen = Boolean(this._ctrlAccOpen && this._ctrlAccOpen[key]);
        return `
          <div class="tcal-acc ${isOpen ? 'open' : ''}">
            <button type="button" class="tcal-acc-head" data-ctrl-acc="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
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

      const hasCurveAutoSync = Boolean(this._resolveEntityId('hp_curve_auto_sync'));
      const curveAutoSyncOn = hasCurveAutoSync && this._isOn('hp_curve_auto_sync');
      const tlCtrl = this._getThermalLearnerMeta();
      const ebusCfg = this._attr('predicted_hp', 'ebus_controller_settings', {}) || {};
      const ebusCurve = ebusCfg.heating_curve != null ? Number(ebusCfg.heating_curve) : NaN;
      const ebusCutoff = ebusCfg.summer_cutoff_c != null ? Number(ebusCfg.summer_cutoff_c) : NaN;
      const ebusRoom = ebusCfg.room_target_c != null ? Number(ebusCfg.room_target_c) : NaN;
      const ebusOffpeak = ebusCfg.offpeak_target_c != null ? Number(ebusCfg.offpeak_target_c) : NaN;
      const ebusCooling = ebusCfg.cooling_target_c != null ? Number(ebusCfg.cooling_target_c) : NaN;
      const ebusMinFlow = ebusCfg.min_flow_temp_c != null ? Number(ebusCfg.min_flow_temp_c) : NaN;
      const isShadowNow = caps.is_advisory_only || !mpcOn;
      const effCurveVal = Number(this._attr('predicted_hp', 'effective_heating_curve', NaN));
      const curveSrc = String(this._attr('predicted_hp', 'curve_source', 'manual') || 'manual');
      const autoCurveVal = Number.isFinite(ebusCurve)
        ? ebusCurve
        : ((tlCtrl && tlCtrl.curve_auto_sync && tlCtrl.curve_auto_sync.learned_curve != null)
          ? Number(tlCtrl.curve_auto_sync.learned_curve)
          : (curveSrc !== 'manual' && Number.isFinite(effCurveVal) ? effCurveVal : NaN));
      const syncedCurveActive = curveAutoSyncOn && Number.isFinite(autoCurveVal);
      const syncedCutoffActive = curveAutoSyncOn && Number.isFinite(ebusCutoff);
      const syncedRoomActive = curveAutoSyncOn && isShadowNow && Number.isFinite(ebusRoom);
      const syncedOffpeakActive = curveAutoSyncOn && isShadowNow && Number.isFinite(ebusOffpeak);
      const syncedCoolingActive = curveAutoSyncOn && isShadowNow && Number.isFinite(ebusCooling);
      const syncedParts = [];
      if (syncedCurveActive) syncedParts.push(`Curve ${autoCurveVal.toFixed(2)}`);
      if (syncedCutoffActive) syncedParts.push(`Cutoff ${ebusCutoff.toFixed(0)}°C`);
      if (syncedRoomActive) syncedParts.push(`Day ${ebusRoom.toFixed(1)}°C`);
      if (syncedOffpeakActive) syncedParts.push(`Off-Peak ${ebusOffpeak.toFixed(1)}°C`);
      if (syncedCoolingActive) syncedParts.push(`Cool ${ebusCooling.toFixed(1)}°C`);
      const autoCurveToggleHtml = hasCurveAutoSync
        ? `<div class="toggle-card ${curveAutoSyncOn ? 'on-green' : ''}" data-toggle="hp_curve_auto_sync" data-tip="Reads live settings directly from your heat pump controller (Heating Curve, Summer Cutoff, Day/Night Room &amp; DHW targets) strictly read-only. Turn off to force your manual sliders below."><div><div class="ctrl-title">Auto-Sync Settings from Heat Pump</div><div class="ctrl-sub">${curveAutoSyncOn ? (syncedParts.length ? `Read-only live: ${syncedParts.join(' · ')}` : 'Waiting for controller telemetry') : 'Off — using manual sliders'}</div></div><div class="switch ${curveAutoSyncOn ? 'checked' : ''}"></div></div>`
        : '';

      const confirmBannerHtml = this._confirmHpCtrl === 'on'
        ? `<div class="tcal-plain-box" style="margin-top:10px;border-left-color:#22c55e;">
            <div style="margin-bottom:8px;"><strong>Switch to GridIQ Control?</strong> GridIQ will actively write heating &amp; hot water setpoints to your heat pump (saving your current controller baseline first so you can revert safely at any time).</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="pill-btn" style="background:rgba(34,197,94,0.18);border-color:rgba(34,197,94,0.5);color:var(--giq-green-txt);" data-hp-ctrl-confirm="on">Confirm GridIQ Control</button>
              <button type="button" class="pill-btn" data-hp-ctrl-confirm="cancel">Cancel</button>
            </div>
          </div>`
        : (this._confirmHpCtrl === 'off'
          ? `<div class="tcal-plain-box" style="margin-top:10px;border-left-color:#38bdf8;">
              <div style="margin-bottom:8px;"><strong>Return to Shadow / Autonomous Mode?</strong> GridIQ will stop writing to your heat pump and restore your saved controller baseline.</div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                <button type="button" class="pill-btn" style="background:rgba(56,189,248,0.18);border-color:rgba(56,189,248,0.5);color:var(--giq-cyan-txt);" data-hp-ctrl-confirm="off">Confirm Shadow Mode</button>
                <button type="button" class="pill-btn" data-hp-ctrl-confirm="cancel">Cancel</button>
              </div>
            </div>`
          : '');

      const hpCtrlModeCardHtml = canControlMpc
        ? `<div class="tcal-hero-card" style="margin-bottom:10px;padding:12px 14px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
              <div style="flex:1 1 260px;min-width:0;">
                <div class="stat-label" style="margin-bottom:2px;">HEAT PUMP CONTROL MODE</div>
                <div style="font-size:13.5px;font-weight:800;color:${mpcOn ? 'var(--giq-green-txt)' : 'var(--giq-ink)'};">${mpcOn ? 'GridIQ Control (Active)' : 'Shadow / Autonomous (Read-Only)'}</div>
                <div style="font-size:11.5px;color:var(--giq-text-mid);margin-top:3px;line-height:1.4;white-space:normal;overflow-wrap:anywhere;">${mpcOn ? 'GridIQ is actively managing heat pump setpoints &amp; pre-heating. Switching back to Shadow Mode restores your saved controller baseline.' : 'Your heat pump runs on its native controller. GridIQ forecasts load, learns physics &amp; protects battery runway with zero hardware writes.'}</div>
              </div>
              <button type="button" class="toggle-card ${mpcOn ? 'on-green' : 'on-purple'}" style="padding:8px 12px;min-width:176px;flex:0 0 auto;" data-hp-ctrl-btn="${mpcOn ? 'off' : 'on'}">
                <div>
                  <div class="ctrl-title" style="font-size:12px;">${mpcOn ? 'GridIQ Control' : 'Shadow Mode'}</div>
                  <div class="ctrl-sub">${mpcOn ? 'Active Writes' : 'Read-Only Safe'}</div>
                </div>
                <div class="switch ${mpcOn ? 'checked' : ''}"></div>
              </button>
            </div>
            ${confirmBannerHtml}
          </div>`
        : `<div class="tcal-hero-card" style="margin-bottom:10px;padding:12px 14px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
              <div style="flex:1 1 260px;min-width:0;">
                <div class="stat-label" style="margin-bottom:2px;">HEAT PUMP CONTROL MODE</div>
                <div style="font-size:13.5px;font-weight:800;color:var(--giq-ink);">Shadow / Autonomous (Read-Only)</div>
                <div style="font-size:11.5px;color:var(--giq-text-mid);margin-top:3px;line-height:1.4;white-space:normal;overflow-wrap:anywhere;">Connection is set to <strong>Autonomous / Monitor-Only</strong> (zero hardware writes). Forecasting load, learning physics &amp; protecting battery reserve. To unlock the live <strong>Shadow ↔ GridIQ Control</strong> toggle here, choose <strong>Vaillant Direct Local</strong> or <strong>Home Assistant Entities</strong> in Integration Configure.</div>
              </div>
              <span class="status-pill pill-cyan" style="flex:0 0 auto;">Read-Only Safe</span>
            </div>
          </div>`;

      const heatingBody = `
        ${hasCurveAutoSync ? `<div class="ctrl-grid-3" style="margin-bottom:10px;">${autoCurveToggleHtml}</div>` : ''}
        <div class="sliders-grid-3">
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">${isShadowNow ? 'Off-Peak Target (Model)' : 'Off-Peak Pre-Heat Target'}${syncedOffpeakActive ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(eBUS: ${ebusOffpeak.toFixed(1)}°C)</small>` : ''}</span><span class="slider-val amber" data-fmt="deg1">${(syncedOffpeakActive ? ebusOffpeak : tOffpeak).toFixed(1)}°C</span></div><input type="range" min="16.0" max="24.0" step="0.5" value="${tOffpeak}" data-slider="target_temp_offpeak" /></div>
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">${isShadowNow ? 'Standard Day Temp (Model)' : 'Standard Day Target'}${syncedRoomActive ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(eBUS: ${ebusRoom.toFixed(1)}°C)</small>` : ''}</span><span class="slider-val blue" data-fmt="deg1">${(syncedRoomActive ? ebusRoom : tDay).toFixed(1)}°C</span></div><input type="range" min="16.0" max="23.0" step="0.5" value="${tDay}" data-slider="target_temp_day" /></div>
          ${caps.supports_cooling ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">${isShadowNow ? 'Cooling Room Target (Model)' : 'Cooling Room Target'}${syncedCoolingActive ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(eBUS: ${ebusCooling.toFixed(1)}°C)</small>` : ''}</span><span class="slider-val cyan" data-fmt="deg1">${(syncedCoolingActive ? ebusCooling : tCool).toFixed(1)}°C</span></div><input type="range" min="18.0" max="27.0" step="0.5" value="${tCool}" data-slider="target_temp_cooling" /></div><div class="ctrl-box" data-tip="${Number.isFinite(ebusMinFlow) ? `Flow water temperature used to model cooling EER. Vaillant circuit min flow is currently ${ebusMinFlow.toFixed(1)}°C (Hc1MinFlowTempDesired); keep above indoor dew point on UFH.` : 'Flow water temperature used to model cooling EER. Keep above indoor dew point on underfloor heating.'}"><div class="slider-top"><span class="ctrl-label">${isShadowNow ? 'Cooling Flow Temp (Model)' : 'Cooling Flow Temp'}</span><span class="slider-val cyan" data-fmt="deg1">${flowCool.toFixed(1)}°C</span></div><input type="range" min="12.0" max="22.0" step="0.5" value="${flowCool}" data-slider="target_flow_cooling" /></div>` : ''}
          ${showHeatingCurve ? `<div class="ctrl-box" data-tip="${isShadowNow ? 'Match the weather-compensation heating curve set on your heat pump controller so GridIQ models flow temperatures and COP accurately.' : 'Weather-compensation curve slope written to your heat pump controller.'}"><div class="slider-top"><span class="ctrl-label">${isShadowNow ? 'Heating Curve (Model)' : 'Heating Curve'}${syncedCurveActive ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(${Number.isFinite(ebusCurve) ? 'eBUS' : 'Auto'}: ${autoCurveVal.toFixed(2)})</small>` : ''}</span><span class="slider-val purple" data-fmt="eff2">${(syncedCurveActive ? autoCurveVal : curve).toFixed(2)}</span></div><input type="range" min="0.10" max="1.20" step="0.05" value="${curve}" data-slider="hp_heating_curve" /></div>` : ''}
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Summer Cutoff (OT)${syncedCutoffActive ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(eBUS: ${ebusCutoff.toFixed(1)}°C)</small>` : ''}</span><span class="slider-val amber" data-fmt="deg1">${(syncedCutoffActive ? ebusCutoff : cutoff).toFixed(1)}°C</span></div><input type="range" min="12.0" max="22.0" step="0.5" value="${cutoff}" data-slider="hp_summer_cutoff" /></div>
          ${caps.supports_room_modulation_select ? `<div class="ctrl-box"><label class="ctrl-label">Room Temp Modulation</label><select class="ctrl-select" data-select="hp_room_mod">${modOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === roomMod ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
        </div>
      `;

      const dhwSimTime = String(this._attr('dhw_result', 'target_start_time', '') || '').slice(0, 5);
      const dhwSimSrc = String(this._attr('dhw_result', 'dhw_time_source', '') || '');
      const dhwEffCop = this._attr('dhw_result', 'effective_dhw_cop', null);
      const dhwStratF = this._attr('dhw_result', 'dhw_strat_factor', null);
      const dhwStratN = Number(this._attr('dhw_result', 'dhw_strat_samples', 0) || 0);
      const dhwPat = this._attr('dhw_result', 'dhw_learned_pattern', {}) || {};
      const ctrlDhwSet = this._attr('dhw_result', 'controller_dhw_setpoint_c', null);
      const hasCtrlDhwSet = curveAutoSyncOn && isShadowNow && ctrlDhwSet !== null && Number.isFinite(Number(ctrlDhwSet));
      const effDhwSet = hasCtrlDhwSet ? Number(ctrlDhwSet) : dhwSet;
      const dhwCustomHr = this._num('dhw_custom_start_hour', 4.5);
      const dhwCustomHh = Math.floor(dhwCustomHr);
      const dhwCustomMm = Math.round((dhwCustomHr - dhwCustomHh) * 60);
      const dhwCustomFmt = `${String(dhwCustomHh).padStart(2, '0')}:${String(dhwCustomMm === 60 ? 0 : dhwCustomMm).padStart(2, '0')}`;

      const patParts = [];
      if (dhwPat.weekday_time && Number(dhwPat.weekday_samples || 0) > 0) patParts.push(`Weekdays <strong>${this._escHtml(dhwPat.weekday_time)}</strong> (${Number(dhwPat.weekday_samples)} run${Number(dhwPat.weekday_samples) === 1 ? '' : 's'})`);
      if (dhwPat.weekend_time && Number(dhwPat.weekend_samples || 0) > 0) patParts.push(`Weekends <strong>${this._escHtml(dhwPat.weekend_time)}</strong> (${Number(dhwPat.weekend_samples)} run${Number(dhwPat.weekend_samples) === 1 ? '' : 's'})`);
      const learnedPatLineHtml = (dhwSched === 'Learned (Controller Pattern)' || patParts.length > 0)
        ? `<div style="margin-top:4px;font-size:11.5px;color:var(--giq-text-mid);">Learned Pattern: ${patParts.length ? patParts.join(' · ') : 'Waiting for first completed hot water cycle (tracks Weekdays &amp; Weekends separately)'}</div>`
        : '';

      const dhwSimBannerHtml = (showDhwSizing && dhwSimTime)
        ? `<div class="tcal-plain-box" style="margin-bottom:10px;"><div><strong>Simulating DHW @ ${this._escHtml(dhwSimTime)}</strong>${dhwSimSrc ? ` (${this._escHtml(dhwSimSrc)})` : ''}${dhwEffCop !== null ? ` · Est. COP <strong>${Number(dhwEffCop).toFixed(2)}</strong>` : ''}${dhwStratN > 0 && dhwStratF !== null ? ` · Tank Factor <strong>${Number(dhwStratF).toFixed(2)}×</strong> (${dhwStratN} runs)` : ''}</div>${learnedPatLineHtml}</div>`
        : '';
      const hasDivGuard = Boolean(this._resolveEntityId('diverter_export_guard'));
      const divGuardOn = hasDivGuard && this._isOn('diverter_export_guard');
      const divGuardReason = String(this._attr('dhw_result', 'diverter_export_guard_reason', '') || '');
      const dhwSmartOn = this._isOn('dhw_smart_slot_boost');
      const dhwSmartSt = String(this._attr('dhw_result', 'smart_dhw_boost_status', dhwSmartOn ? 'Standby (≥15m slots)' : 'Off — manual / controller only') || '');
      const immCheapMode = this._str('diverter_cheap_boost_mode', 'Off');
      const immCheapOpts = (this._st('diverter_cheap_boost_mode')?.attributes?.options) || ['Off', 'Free & Negative Only', 'Free + Paid Smart Slots'];
      const immCheapSt = String(this._attr('dhw_result', 'smart_immersion_boost_status', '') || '');
      const dhwBody = `
        ${dhwSimBannerHtml}
        ${(canControlDhw || hasDivGuard) ? `<div class="ctrl-grid-3" style="margin-bottom:10px;">
          ${canControlDhw ? `<div class="toggle-card ${dhwAutoOn ? 'on-green' : ''}" data-toggle="dhw_auto_schedule"><div><div class="ctrl-title">DHW Auto-Schedule</div><div class="ctrl-sub">${dhwAutoOn ? 'Auto-Boosting' : 'Advisory Only'}</div></div><div class="switch ${dhwAutoOn ? 'checked' : ''}"></div></div>` : ''}
          ${canControlDhw ? `<div class="toggle-card ${dhwSmartOn ? 'on-green' : ''}" data-toggle="dhw_smart_slot_boost" data-tip="Works standalone even while space heating stays in Shadow Mode! Triggers a native 1x hot water boost (Vaillant eBUSd HwcSFMode=load) during verified Free Energy, Negative-Rate, or Smart-Charge slots with ≥15 min remaining, and cancels cleanly (HwcSFMode=auto) when the slot ends. Leaves warm tanks untouched."><div><div class="ctrl-title">Smart / Free-Energy DHW Boost</div><div class="ctrl-sub">${this._escHtml(dhwSmartSt)}</div></div><div class="switch ${dhwSmartOn ? 'checked' : ''}"></div></div>` : ''}
          ${hasDivGuard ? `<div class="toggle-card ${divGuardOn ? 'on-green' : ''}" data-toggle="diverter_export_guard" data-tip="Automatically switches your solar diverter (e.g. Eddi) to Stopped during paid export so 1.0 COP immersion does not undercut your higher-COP heat pump. Preserves manual wall-unit boosts when status sensor is mapped."><div><div class="ctrl-title">Diverter Export Guard</div><div class="ctrl-sub">${divGuardOn ? (divGuardReason ? this._escHtml(divGuardReason) : 'Stopping uncommanded immersion during export') : 'Off — diverter manages surplus locally'}</div></div><div class="switch ${divGuardOn ? 'checked' : ''}"></div></div>` : ''}
        </div>` : ''}
        <div class="sliders-grid-3">
          ${this._st('hp_dhw_schedule') ? `<div class="ctrl-box" data-tip="Choose Auto (Optimizer) for cheapest-cost scheduling, Learned (Controller Pattern) to track your weekday &amp; weekend hot water times automatically, Custom Time, or None / Separate."><label class="ctrl-label">DHW Schedule Mode</label><select class="ctrl-select" data-select="hp_dhw_schedule">${dhwSchedOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === dhwSched ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
          ${showDhwSizing ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">DHW Target Setpoint${hasCtrlDhwSet ? ` <small style="color:var(--giq-green-txt);font-weight:700;">(eBUS: ${Number(ctrlDhwSet).toFixed(0)}°C)</small>` : ''}</span><span class="slider-val red" data-fmt="deg0">${effDhwSet.toFixed(0)}°C</span></div><input type="range" min="40" max="65" step="1" value="${dhwSet}" data-slider="dhw_setpoint" /></div>` : ''}
          ${(dhwSched === 'Custom Time' && this._resolveEntityId('dhw_custom_start_hour')) ? `<div class="ctrl-box" data-tip="Pick the exact time of day GridIQ simulates your hot water cycle."><div class="slider-top"><span class="ctrl-label">Simulated DHW Start Time</span><span class="slider-val blue" data-fmt="hhmm">${dhwCustomFmt}</span></div><input type="range" min="0" max="23.5" step="0.5" value="${dhwCustomHr}" data-slider="dhw_custom_start_hour" /></div>` : ''}
          ${showDhwSizing ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Cylinder Volume</span><span class="slider-val blue" data-fmt="vol">${dhwVol.toFixed(0)} L</span></div><input type="range" min="150" max="500" step="10" value="${dhwVol}" data-slider="dhw_volume" /></div>` : ''}
          ${showDhwSizing && caps.supports_diverter_boost ? `<div class="ctrl-box"><label class="ctrl-label">Solar Diverter Element</label><select class="ctrl-select" data-select="diverter_boost_target">${diverterOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === diverterTarget ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
          ${showDhwSizing && caps.supports_diverter_boost ? `<div class="ctrl-box" data-tip="Optionally turn on your tank immersion heater (Eddi exact-minute boost or switch) during Free/Negative or Smart Charge windows (≥15 min remaining) and cancel automatically when the slot ends.${immCheapSt ? ` Status: ${immCheapSt}` : ''}"><label class="ctrl-label">Immersion Boost on Cheap/Free Slots</label><select class="ctrl-select" data-select="diverter_cheap_boost_mode">${immCheapOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === immCheapMode ? 'selected' : ''}>${this._escHtml(o)}</option>`).join('')}</select></div>` : ''}
        </div>
      `;

      const profileBody = `
        <div class="ctrl-grid-3" style="margin-bottom:10px;">
          <div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine" data-tip="Reserves battery charge for predicted peak-tariff heat pump demand."><div><div class="ctrl-title">HP Battery Reserve</div><div class="ctrl-sub">${quarantineOn ? 'Protected' : 'Off'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>
          <div class="ctrl-box no-mb" data-tip="Pick your heat pump manufacturer first, then select your exact EN 14511 model curve for daily electricity demand forecasting.">
            <label class="ctrl-label">COP Performance Profile (Brand &amp; Model)</label>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <select class="ctrl-select" style="flex:0 1 120px;min-width:105px;" data-hp-manufacturer aria-label="Heat Pump Manufacturer">${mfrList.map((m) => `<option value="${this._escHtml(m)}" ${m === activeHpMfr ? 'selected' : ''}>${this._escHtml(m)}</option>`).join('')}</select>
              <select class="ctrl-select" style="flex:1 1 160px;min-width:140px;" data-select="heatpump_model" aria-label="Heat Pump Model">${filteredModelOpts.map((o) => `<option value="${this._escHtml(o)}" ${o === hpModel ? 'selected' : ''}>${this._escHtml(o.replace(new RegExp('^' + activeHpMfr + '\\s+', 'i'), ''))}</option>`).join('')}</select>
            </div>
          </div>
          ${capacityCardHtml}
        </div>
      `;

      const shortModel = hpModel.replace(/^Vaillant\s+/i, '');
      const sumDay = syncedRoomActive ? ebusRoom : tDay;
      const sumOffpeak = syncedOffpeakActive ? ebusOffpeak : tOffpeak;
      const sumCurve = syncedCurveActive ? autoCurveVal : curve;
      const heatSum = `${sumDay.toFixed(1)}° / ${sumOffpeak.toFixed(1)}°C${showHeatingCurve ? ` · Curve ${sumCurve.toFixed(2)}` : ''}`;
      const dhwTimePill = dhwSched === 'Learned (Controller Pattern)'
        ? (patParts.length > 0 && dhwSimTime ? `Time: ${dhwSimTime}` : 'Time: Learning')
        : (dhwSimTime ? `Time: ${dhwSimTime}` : dhwSched.split(' ')[0]);
      const dhwSum = showDhwSizing ? `${dhwTimePill} · ${effDhwSet.toFixed(0)}°C · ${dhwVol.toFixed(0)}L` : 'Excluded';
      const profSum = `${shortModel} · COP ${copA7W35.toFixed(2)} · ${quarantineOn ? 'Reserve On' : 'Reserve Off'}`;
      const ctMeta = this._getCoupledThermalMeta() || {};
      const tariffOk = this._isTariffConfigured();
      const ctExecOn = tariffOk && this._isOn('coupled_thermal_execute');
      const ctAdapOn = tariffOk && this._isOn('coupled_adaptive_search');
      const ctBoost = this._num('coupled_max_boost_c', Number(ctMeta.max_boost_c ?? 0.5));
      const ctCoast = this._num('coupled_max_coast_c', Number(ctMeta.max_coast_c ?? 0.5));
      const ctMinSav = this._num('coupled_min_saving_gbp', Number(ctMeta.min_saving_gbp ?? 0.15));
      const ctCurr = (this._getCurrency && this._getCurrency().symbol) || '£';
      const tlRead = ctMeta.readiness || {};
      const tlConf = Number(tlRead.confidence_pct ?? (this._getThermalLearnerMeta()?.confidence_pct || 0));
      const tlMaeC = tlRead.mae_24h_c;
      const tlMaeKwh = tlRead.kwh_mae_24h;
      const ctMaxTemp = sumDay + ctBoost;
      const ctMinTemp = sumDay - ctCoast;
      const coupledSum = !tariffOk
        ? 'Tariff Needed'
        : `${ctExecOn ? 'Auto-Execute ON' : 'Read-Only Advisor'} · ${ctMinTemp.toFixed(1)}–${ctMaxTemp.toFixed(1)}°C (+${ctBoost.toFixed(1)}/-${ctCoast.toFixed(1)}°)`;
      const ctConfirmHtml = this._confirmCoupled === 'on'
        ? `<div class="alert alert-amber" style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
            <span><strong>Enable Coupled Auto-Execute?</strong> GridIQ will automatically apply the winning strategy within <strong>+${ctBoost.toFixed(1)}°C / -${ctCoast.toFixed(1)}°C</strong> when savings reach <strong>${this._escHtml(ctCurr)}${ctMinSav.toFixed(2)}/day</strong>. Model confidence is <strong>${tlConf}%</strong>.</span>
            <div style="display:flex;gap:6px;">
              <button type="button" class="pill-btn" style="background:rgba(34,197,94,0.2);border-color:rgba(34,197,94,0.5);color:var(--giq-green-txt);" data-coupled-confirm="on">Confirm Enable</button>
              <button type="button" class="pill-btn" data-coupled-confirm="cancel">Cancel</button>
            </div>
          </div>`
        : (this._confirmCoupled === 'off'
          ? `<div class="alert alert-cyan" style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
              <span><strong>Return to Read-Only Advisor?</strong> Strategy comparisons will keep updating without overriding your heating targets.</span>
              <div style="display:flex;gap:6px;">
                <button type="button" class="pill-btn" data-coupled-confirm="off">Switch to Advisor</button>
                <button type="button" class="pill-btn" data-coupled-confirm="cancel">Cancel</button>
              </div>
            </div>`
          : '');
      const coupledBody = !tariffOk
        ? `<div class="tco-ctrl-locked">
            <div style="font-size:12px;color:var(--giq-text-mid);line-height:1.45;">Electricity tariff is not configured yet. Standard heat pump forecasting and learning remain active; add your tariff in GridIQ settings to unlock Coupled Strategy comparison and auto-execution.</div>
            <button type="button" class="pill-btn tco-cfg-btn" style="margin-top:8px;" data-open-gridiq-cfg="1">Configure Tariff</button>
          </div>`
        : `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px;">
            <div style="flex:1 1 240px;min-width:0;">
              <div style="font-size:12.5px;font-weight:700;color:var(--giq-ink);">Model Readiness: ${tlConf}% confidence${tlMaeC !== null && tlMaeC !== undefined ? ` · 24h Temp MAE ${Number(tlMaeC).toFixed(2)}°C` : ''}${tlMaeKwh !== null && tlMaeKwh !== undefined ? ` · Energy MAE ${Number(tlMaeKwh).toFixed(2)} kWh` : ''}</div>
              <div style="font-size:11.5px;color:var(--giq-text-mid);margin-top:2px;">Defaults to Read-Only Advisor even when GridIQ Control is active. Enable only once model accuracy matches your home.</div>
            </div>
            <button type="button" class="toggle-card ${ctExecOn ? 'on-green' : ''}" style="padding:8px 12px;min-width:176px;flex:0 0 auto;" ${this._coupledBusy ? 'disabled' : ''} data-coupled-btn="${ctExecOn ? 'off' : 'on'}">
              <div>
                <div class="ctrl-title" style="font-size:12px;">${ctExecOn ? 'Auto-Execute ON' : 'Read-Only Advisor'}</div>
                <div class="ctrl-sub">${ctExecOn ? 'Applying Winner' : 'Compare Only'}</div>
              </div>
              <div class="switch ${ctExecOn ? 'checked' : ''}"></div>
            </button>
          </div>
          ${ctConfirmHtml}
          <div class="ctrl-grid-3" style="margin-top:8px;">
            <div class="toggle-card ${ctAdapOn ? 'on-green' : ''}" data-toggle="coupled_adaptive_search" data-tip="Runs a true 48-hour Dynamic Thermal DP solver (no hard-coded coast hours) inside your ${ctMinTemp.toFixed(1)}–${ctMaxTemp.toFixed(1)}°C comfort band, optimizing pre-heat timing, coast windows, and DHW slots against HTC, tau, battery marginal cost, and P10 downside risk. Simulates as a 5th row unless Auto-Execute is also ON.">
              <div><div class="ctrl-title">Adaptive Search (Sim)</div><div class="ctrl-sub">${ctAdapOn ? `48h Thermal DP (${ctMinTemp.toFixed(1)}–${ctMaxTemp.toFixed(1)}°C)` : 'Off — 4 standard templates'}</div></div>
              <div class="switch ${ctAdapOn ? 'checked' : ''}"></div>
            </div>
          </div>
          <div class="sliders-grid-3" style="margin-top:10px;">
            <div class="ctrl-box" data-tip="Upper comfort ceiling above Standard Day Temp (${sumDay.toFixed(1)}°C → max ${ctMaxTemp.toFixed(1)}°C)."><div class="slider-top"><span class="ctrl-label">Max Pre-Heat Boost</span><span class="slider-val amber" data-fmt="boostc" data-base="${sumDay.toFixed(1)}">+${ctBoost.toFixed(1)}°C <small style="opacity:0.75;font-weight:600;">(max ${ctMaxTemp.toFixed(1)}°C)</small></span></div><input type="range" min="0" max="2.0" step="0.1" value="${ctBoost.toFixed(1)}" data-slider="coupled_max_boost_c"></div>
            <div class="ctrl-box" data-tip="Lower comfort floor below Standard Day Temp (${sumDay.toFixed(1)}°C → min ${ctMinTemp.toFixed(1)}°C)."><div class="slider-top"><span class="ctrl-label">Max Peak Coast</span><span class="slider-val cyan" data-fmt="coastc" data-base="${sumDay.toFixed(1)}">-${ctCoast.toFixed(1)}°C <small style="opacity:0.75;font-weight:600;">(min ${ctMinTemp.toFixed(1)}°C)</small></span></div><input type="range" min="0" max="1.5" step="0.1" value="${ctCoast.toFixed(1)}" data-slider="coupled_max_coast_c"></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Min Daily Saving</span><span class="slider-val green" data-fmt="curr_day" data-curr="${this._escHtml(ctCurr)}">${this._escHtml(ctCurr)}${ctMinSav.toFixed(2)}/d</span></div><input type="range" min="0" max="2.0" step="0.05" value="${ctMinSav.toFixed(2)}" data-slider="coupled_min_saving_gbp"></div>
          </div>
        `;

      return `
        ${hpCtrlModeCardHtml}
        <div class="tcal-stack">
          ${wrapCtrlAcc('heating', 'Space Heating &amp; Weather Curve', heatSum, heatingBody, (canControlMpc && mpcOn) || syncedCurveActive ? 'ok' : '')}
          ${wrapCtrlAcc('coupled', 'Coupled Strategy Advisor &amp; Auto-Execute', coupledSum, coupledBody, ctExecOn ? 'ok' : (!tariffOk ? 'warn' : ''))}
          ${wrapCtrlAcc('dhw', 'Hot Water (DHW) &amp; Solar Diverter', dhwSum, dhwBody, dhwAutoOn || divGuardOn ? 'ok' : '')}
          ${wrapCtrlAcc('profile', 'Heat Pump Profile &amp; Battery Reserve', profSum, profileBody, quarantineOn ? 'ok' : '')}
        </div>

        ${tuningActions.length ? `<div class="actions-row-5" style="margin-top:12px;">
          ${tuningActions.map((a) => `<button class="act-btn" data-btn-key="${this._escHtml(a.btnKey)}" data-svc="${this._escHtml(a.svc)}" data-label="${this._escHtml(a.label)}" data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`).join('')}
        </div>` : ''}
        ${(() => {
          const bSum = String(this._attr('dhw_result', 'last_boost_summary', '') || '').trim();
          if (!bSum || !tuningActions.length) return '';
          const bOk = Boolean(this._attr('dhw_result', 'last_boost_applied', false));
          const bTime = String(this._attr('dhw_result', 'last_boost_time', '') || '').trim();
          const bCls = bOk ? 'alert-green' : 'alert-amber';
          const bIcon = bOk ? '✓' : '⚠';
          return `<div class="alert ${bCls}" style="margin-top:8px;padding:8px 12px;font-size:11.5px;line-height:1.45;" data-dhw-boost-feedback><strong>${bIcon} DHW Boost${bTime ? ` (${this._escHtml(bTime)})` : ''}:</strong> ${this._escHtml(bSum)}</div>`;
        })()}

        ${this._renderHpCommissioningBox(mpcOn, caps)}

        ${this._renderAdapterLogDrawer('thermal')}
      `;
    }

    _renderHpCommissioningBox(mpcOn, caps) {
      if (!this._nativeMode) return '';
      const cm = this._hpCommData || (this._wsMeta && this._wsMeta.commissioning) || null;
      const hpCard = cm && cm.scorecards ? cm.scorecards.heat_pump : null;
      const sess = cm && cm.session && cm.session.domain === 'heat_pump' ? cm.session : null;
      const isLive = Boolean(sess && ['running', 'awaiting_confirm', 'halted_on_fail'].includes(sess.state));
      const steps = isLive ? (sess.steps || []) : (hpCard && Array.isArray(hpCard.steps) ? hpCard.steps : []);
      const badge = hpCard
        ? (hpCard.drift_detected ? `⚠ ${hpCard.drift_note}` : `${hpCard.overall === 'verified' ? '✓' : '✕'} ${hpCard.badge}`)
        : (isLive ? 'Running…' : 'Not Tested Yet');
      const unlockPrompt = this._hpCommConfirmUnlock
        ? `<div class="alert alert-amber" style="margin-top:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <span><strong>Temporary Single-Test Write Unlock?</strong> Heat Pump is in Shadow Mode. GridIQ will safely verify setpoint, 1× DHW start/cancel, and optional immersion, then restore your baseline immediately.</span>
            <div style="display:flex;gap:6px;">
              <button type="button" class="pill-btn" data-hp-comm-start="unlock">Confirm &amp; Run Test</button>
              <button type="button" class="pill-btn" data-hp-comm-start="cancel">Cancel</button>
            </div>
          </div>`
        : '';
      const actionBtns = sess && sess.state === 'awaiting_confirm'
        ? '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;"><button type="button" class="pill-btn" data-hp-comm-act="confirm_pass">Yes, Confirmed</button><button type="button" class="pill-btn" data-hp-comm-act="confirm_fail">Did Not Work</button><button type="button" class="pill-btn" data-hp-comm-act="stop_and_restore">Stop &amp; Restore</button></div>'
        : (sess && sess.state === 'halted_on_fail'
          ? '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;"><button type="button" class="pill-btn" data-hp-comm-act="stop_and_restore">Stop &amp; Fix</button><button type="button" class="pill-btn" data-hp-comm-act="retry_step">Retry</button><button type="button" class="pill-btn" data-hp-comm-act="override_continue">Override &amp; Continue</button></div>'
          : '');
      return `
        <div class="tcal-plain-box" style="margin-top:12px;display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div>
              <strong style="font-size:12.5px;">Heat Pump &amp; Diverter Commissioning Test</strong>
              <div style="font-size:11px;color:var(--giq-text-mid);">${this._escHtml(badge)}</div>
            </div>
            <button type="button" class="pill-btn" data-hp-comm-start="${(!mpcOn && !caps.is_advisory_only) ? 'ask' : 'run'}" ${this._hpCommBusy || isLive ? 'disabled' : ''}>${isLive ? 'Testing…' : 'Test Heat Pump'}</button>
          </div>
          ${unlockPrompt}
          ${this._hpCommMsg ? `<div style="font-size:11.5px;color:var(--giq-cyan-txt);">${this._escHtml(this._hpCommMsg)}</div>` : ''}
          ${steps.map((s) => {
            const st = String(s.status || 'pending');
            const stStyle = (st === 'passed' || st === 'confirmed')
              ? 'background:rgba(46,204,113,0.12);border:1px solid rgba(105,240,174,0.48);color:var(--giq-green-txt);'
              : (st === 'running'
                ? 'background:rgba(0,188,212,0.12);border:1px solid rgba(132,255,255,0.52);'
                : (st === 'failed' ? 'background:rgba(244,67,54,0.12);border:1px solid rgba(255,138,128,0.52);' : 'background:var(--giq-surf-1);border:1px solid rgba(255,255,255,0.08);'));
            return `<div style="font-size:11px;padding:6px 8px;border-radius:7px;${stStyle}"><strong>${this._escHtml(s.title)}</strong> <span style="opacity:0.85;text-transform:uppercase;">[${this._escHtml(st.replace(/_/g, ' '))}]</span>${s.evidence ? ` — ${this._escHtml(s.evidence)}` : ''}${s.confirm_prompt && st === 'awaiting_confirm' ? `<br/><span style="color:var(--giq-cyan-txt);">${this._escHtml(s.confirm_prompt)}</span>` : ''}${s.diagnosis ? `<br/><span style="color:var(--giq-amber-txt);">💡 ${this._escHtml(s.diagnosis)}</span>` : ''}</div>`;
          }).join('')}
          ${actionBtns}
          <div style="display:flex;justify-content:flex-end;"><a href="https://github.com/CTRDevelopments/gridiq/blob/main/docs/HARDWARE_GUIDE.md#4-heat-pump-control-integrations--en-14511-cop-data-sources" target="_blank" rel="noopener noreferrer" style="font-size:11px;font-weight:600;color:var(--giq-cyan-txt);text-decoration:none;">📖 Heat Pump Setup &amp; Quirks Guide ↗</a></div>
        </div>
      `;
    }

    _ensureHpCommPoll(cm) {
      const st = cm && cm.session && cm.session.domain === 'heat_pump' && cm.session.state;
      if (st === 'running') {
        if (!this._hpCommPollTimer) {
          this._hpCommPollTimer = setInterval(async () => {
            if (!this._hass || !this._nativeMode) { clearInterval(this._hpCommPollTimer); this._hpCommPollTimer = null; return; }
            try {
              const m = { type: 'gridiq/get_commissioning' };
              if (this._wsMeta && this._wsMeta.entry_id) m.entry_id = this._wsMeta.entry_id;
              const r = await this._hass.callWS(m);
              if (r && typeof r === 'object') {
                this._hpCommData = r;
                this._hpCommMsg = (r.session && r.session.message) || '';
                this._ensureHpCommPoll(r);
                this._render(true);
              }
            } catch (_e) { clearInterval(this._hpCommPollTimer); this._hpCommPollTimer = null; }
          }, 1200);
        }
      } else if (this._hpCommPollTimer) {
        clearInterval(this._hpCommPollTimer);
        this._hpCommPollTimer = null;
      }
    }

    async _startHpCommissioning(unlockConfirmed = false) {
      if (!this._hass || !this._nativeMode || this._hpCommBusy) return;
      this._hpCommBusy = true;
      this._hpCommConfirmUnlock = false;
      this._hpCommData = null;
      this._hpCommMsg = 'Starting Heat Pump & Diverter self-test…';
      this._render(true);
      try {
        const msg = { type: 'gridiq/start_commissioning', domain: 'heat_pump', shadow_unlock_confirmed: Boolean(unlockConfirmed) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.requires_shadow_unlock) {
          this._hpCommConfirmUnlock = true;
          this._hpCommMsg = res.message || '';
        } else if (res && res.commissioning) {
          this._hpCommData = res.commissioning;
          this._hpCommMsg = (res.commissioning.session && res.commissioning.session.message) || '';
          this._ensureHpCommPoll(res.commissioning);
        }
      } catch (err) {
        this._hpCommMsg = `Heat pump test failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      } finally {
        this._hpCommBusy = false;
        this._render(true);
      }
    }

    async _runHpCommissioningAction(action) {
      if (!this._hass || !this._nativeMode || this._hpCommBusy) return;
      this._hpCommBusy = true;
      this._render(true);
      try {
        const msg = { type: 'gridiq/commissioning_action', action };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.commissioning) {
          this._hpCommData = res.commissioning;
          this._hpCommMsg = (res.commissioning.session && res.commissioning.session.message) || '';
          this._ensureHpCommPoll(res.commissioning);
        }
      } finally {
        this._hpCommBusy = false;
        this._render(true);
      }
    }

    _copColor(val, minV, maxV) {
      const t = Math.max(0, Math.min(1, (val - minV) / Math.max(0.1, maxV - minV)));
      if (t < 0.5) {
        const u = t * 2;
        const r = Math.round(245 + (56 - 245) * u);
        const g = Math.round(158 + (189 - 158) * u);
        const b = Math.round(11 + (248 - 11) * u);
        return `rgb(${r},${g},${b})`;
      }
      const u = (t - 0.5) * 2;
      const r = Math.round(56 + (34 - 56) * u);
      const g = Math.round(189 + (197 - 189) * u);
      const b = Math.round(248 + (94 - 248) * u);
      return `rgb(${r},${g},${b})`;
    }

    _buildCopSurface3DSvg(copMap, innerOnly = false) {
      const oats = copMap.oat_bins || [-5, 0, 5, 10, 15];
      const flows = copMap.flow_bins || [25, 30, 35, 40, 45, 50, 55];
      const grid = copMap.effective_grid || [];
      const dsGrid = copMap.datasheet_grid || [];
      const cntGrid = copMap.measured_counts || [];
      if (!grid.length || !grid[0] || !grid[0].length) return '';

      const W = 580;
      const H = 305;
      const yaw = (this._copYaw || -36) * Math.PI / 180;
      const pitch = (this._copPitch || 28) * Math.PI / 180;
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch), sinP = Math.sin(pitch);

      let minV = 1.5, maxV = 5.5;
      grid.forEach((row) => row.forEach((v) => { if (v < minV) minV = v; if (v > maxV) maxV = v; }));
      maxV = Math.max(maxV, minV + 1.0);

      const nR = oats.length;
      const nC = flows.length;
      const project = (r, c, zVal) => {
        const nx = (c / Math.max(1, nC - 1) - 0.5) * 2.05;
        const ny = (r / Math.max(1, nR - 1) - 0.5) * 1.55;
        const nz = ((zVal - minV) / (maxV - minV) - 0.35) * 1.08;
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const y2 = y1 * cosP - nz * sinP;
        const z2 = y1 * sinP + nz * cosP;
        const sc = 146 / (3.4 + z2 * 0.45);
        return { x: W * 0.52 + x1 * sc * 3.0, y: H * 0.49 + y2 * sc * 2.45, depth: z2 };
      };

      const quads = [];
      for (let r = 0; r < nR - 1; r++) {
        for (let c = 0; c < nC - 1; c++) {
          const v00 = grid[r][c], v01 = grid[r][c + 1], v11 = grid[r + 1][c + 1], v10 = grid[r + 1][c];
          const p00 = project(r, c, v00), p01 = project(r, c + 1, v01), p11 = project(r + 1, c + 1, v11), p10 = project(r + 1, c, v10);
          const avgV = (v00 + v01 + v11 + v10) / 4;
          const cnt = ((cntGrid[r] && cntGrid[r][c]) || 0) + ((cntGrid[r + 1] && cntGrid[r + 1][c + 1]) || 0);
          const col = this._copColor(avgV, minV, maxV);
          const d = (p00.depth + p01.depth + p11.depth + p10.depth) / 4;
          const tip = `Outdoor ${oats[r]}..${oats[r + 1]}°C · Flow ${flows[c]}..${flows[c + 1]}°C · Effective COP ${avgV.toFixed(2)}${cnt > 0 ? ` (${cnt} live samples)` : ' (trimmed profile)'}`;
          quads.push({
            d,
            svg: `<polygon points="${p00.x.toFixed(1)},${p00.y.toFixed(1)} ${p01.x.toFixed(1)},${p01.y.toFixed(1)} ${p11.x.toFixed(1)},${p11.y.toFixed(1)} ${p10.x.toFixed(1)},${p10.y.toFixed(1)}" fill="${col}" fill-opacity="${cnt > 0 ? '0.88' : '0.62'}" stroke="rgba(15,23,42,0.55)" stroke-width="0.9"><title>${this._escHtml(tip)}</title></polygon>`,
          });
        }
      }
      quads.sort((a, b) => b.d - a.d);

      let dsWire = '';
      if (dsGrid.length === nR) {
        const edgePts = [];
        for (let c = 0; c < nC; c++) edgePts.push(project(nR - 1, c, dsGrid[nR - 1][c]));
        dsWire = `<polyline points="${edgePts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')}" fill="none" stroke="#f8fafc" stroke-width="1.3" stroke-dasharray="4 3" opacity="0.65"/>`;
      }

      const labels = [];
      // Color-coded Flow Temp axis (amber) & Outdoor Temp axis (cyan) with explicit titles
      for (let c = 0; c < nC; c += 2) {
        const p = project(nR - 1, c, minV - 0.18);
        labels.push(`<text x="${(p.x + 4).toFixed(1)}" y="${(p.y + 13).toFixed(1)}" fill="#fcd34d" font-size="9.5" font-weight="600" text-anchor="middle">${flows[c]}°C</text>`);
      }
      const flowMid = project(nR - 1 + 0.65, (nC - 1) * 0.55, minV - 0.22);
      labels.push(`<text x="${Math.min(W - 64, Math.max(84, flowMid.x + 12)).toFixed(1)}" y="${Math.min(H - 26, flowMid.y + 16).toFixed(1)}" fill="#fbbf24" font-size="10.5" font-weight="700" text-anchor="middle">Flow Temp (°C) →</text>`);

      for (let r = 0; r < nR; r += 2) {
        const p = project(r, 0, minV - 0.18);
        labels.push(`<text x="${(p.x - 12).toFixed(1)}" y="${(p.y + 4).toFixed(1)}" fill="#7dd3fc" font-size="9.5" font-weight="600" text-anchor="end">${oats[r]}°C</text>`);
      }
      const oatMid = project((nR - 1) * 0.52, -0.78, minV - 0.22);
      labels.push(`<text x="${Math.min(W - 84, Math.max(72, oatMid.x - 14)).toFixed(1)}" y="${Math.min(H - 26, oatMid.y + 14).toFixed(1)}" fill="#38bdf8" font-size="10.5" font-weight="700" text-anchor="middle">← Outdoor Temp (°C)</text>`);

      const inner = `
        <rect x="0" y="0" width="${W}" height="${H}" rx="10" fill="rgba(15,23,42,0.28)"/>
        ${quads.map((q) => q.svg).join('')}
        ${dsWire}
        ${labels.join('')}
        <text x="12" y="18" fill="var(--giq-text-mid)" font-size="10" font-weight="700">Drag to rotate · <tspan fill="#38bdf8">Outdoor Temp (°C)</tspan> × <tspan fill="#fbbf24">Flow Temp (°C)</tspan> → Effective COP (${minV.toFixed(1)}–${maxV.toFixed(1)})</text>
        <text x="${W - 12}" y="${H - 8}" fill="var(--giq-text-lo)" font-size="9" text-anchor="end">Dashed line = EN 14511 datasheet · Brighter cells = live measured</text>
      `;
      if (innerOnly) return inner;
      return `<svg class="tcal-cop-svg" data-cop-3d-svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;cursor:grab;user-select:none;touch-action:none;">${inner}</svg>`;
    }

    _buildCopHeatmap2D(copMap) {
      const oats = copMap.oat_bins || [-5, 0, 5, 10, 15];
      const flows = copMap.flow_bins || [25, 30, 35, 40, 45, 50, 55];
      const grid = copMap.effective_grid || [];
      const dsGrid = copMap.datasheet_grid || [];
      const cntGrid = copMap.measured_counts || [];
      let minV = 1.5, maxV = 5.5;
      grid.forEach((row) => row.forEach((v) => { if (v < minV) minV = v; if (v > maxV) maxV = v; }));
      const hdr = `<tr><th>OAT \\ Flow</th>${flows.map((f) => `<th>${f}°C</th>`).join('')}</tr>`;
      const rows = oats.map((o, r) => {
        const tds = flows.map((f, c) => {
          const val = Number((grid[r] && grid[r][c]) || 0);
          const ds = Number((dsGrid[r] && dsGrid[r][c]) || val);
          const cnt = Number((cntGrid[r] && cntGrid[r][c]) || 0);
          const bg = this._copColor(val, minV, maxV);
          const tip = `Outdoor ${o}°C, Flow ${f}°C: Effective COP ${val.toFixed(2)} (Datasheet ${ds.toFixed(2)}, ${cnt} live samples)`;
          return `<td title="${this._escHtml(tip)}" style="background:${bg};color:#0b1017;font-weight:800;opacity:${cnt > 0 ? '0.95' : '0.68'};">${val.toFixed(1)}${cnt > 0 ? '*' : ''}</td>`;
        }).join('');
        return `<tr><th>${o}°C</th>${tds}</tr>`;
      }).join('');
      return `<div class="table-wrap"><table class="tcal-cop-tbl">${hdr}${rows}</table></div><div class="cal-sub" style="margin-top:6px;">Cells marked <strong>*</strong> contain live measured space-heating samples; other bins scale smoothly using your global Real-World Space COP Trim (${Number(copMap.trim_factor || 1).toFixed(2)}×).</div>`;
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

      const spfToday = spf.today && spf.today.spf ? Number(spf.today.spf).toFixed(2) : '—';
      const spf7d = spf.days_7 && spf.days_7.spf ? Number(spf.days_7.spf).toFixed(2) : '—';
      const eerToday = spf.today && spf.today.cooling_eer ? Number(spf.today.cooling_eer).toFixed(2) : '—';
      const eer7d = spf.days_7 && spf.days_7.cooling_eer ? Number(spf.days_7.cooling_eer).toFixed(2) : '—';
      const eerSeas = spf.seasonal && spf.seasonal.cooling_eer ? Number(spf.seasonal.cooling_eer).toFixed(2) : '—';
      const ebusYieldCool = (this._attr('predicted_hp', 'ebus_controller_settings', {}) || {}).yield_cool_day_kwh;
      const coolSubTxt = ebusYieldCool != null ? `Tracked separately from heating SPF · eBUS cooling yield today: ${Number(ebusYieldCool).toFixed(1)} kWh` : 'Tracked separately from heating &amp; DHW SPF (defrost excluded)';
      const spfSeas = spf.seasonal && spf.seasonal.spf ? Number(spf.seasonal.spf).toFixed(2) : '—';
      const spfSpace = spf.seasonal && spf.seasonal.space_spf ? Number(spf.seasonal.space_spf).toFixed(2) : (live.copHc !== null ? live.copHc.toFixed(2) : '—');
      const spfDhw = spf.seasonal && spf.seasonal.dhw_spf ? Number(spf.seasonal.dhw_spf).toFixed(2) : (live.copHwc !== null ? live.copHwc.toFixed(2) : '—');
      const unitCopTxt = (live.copHc !== null || live.copHwc !== null)
        ? `Unit Reported: Space ${live.copHc !== null ? live.copHc.toFixed(2) : '—'} / DHW ${live.copHwc !== null ? live.copHwc.toFixed(2) : '—'}`
        : 'Rolling GridIQ efficiency';

      const allEightCardsHtml = [
        ...paramCards.map((p) => {
          const pct = Math.max(0, Math.min(100, Math.round((p.cur / Math.max(1, p.target)) * 100)));
          return `
            <div class="tcal-param-card" data-tip="${this._escHtml(p.tip)}">
              <div class="tcal-param-top">
                <span class="stat-label">${p.label}</span>
                <span class="tcal-param-meta"><span class="tcal-kind-pill learned">Learned</span><span class="tcal-param-cnt">${p.cur}/${p.target}</span></span>
              </div>
              <div class="tcal-param-val ${p.cls}">${p.val}</div>
              <div class="tcal-param-sub">${this._escHtml(p.sub)}</div>
              <div class="tcal-pbar"><div class="tcal-pbar-fill ${p.cls}" style="width:${pct}%"></div></div>
            </div>
          `;
        }),
        `
          <div class="tcal-param-card" data-tip="Rolling Seasonal Performance Factor (Total Heat Output ÷ Total Electricity).">
            <div class="tcal-param-top"><span class="stat-label">TODAY / 7D / SEASONAL SPF</span><span class="tcal-kind-pill measured">Measured</span></div>
            <div class="tcal-param-val green">${spfToday} <span class="tvis-sub-inline">/ ${spf7d} / ${spfSeas}</span></div>
            <div class="tcal-param-sub">Measured thermal efficiency</div>
          </div>
        `,
        `
          <div class="tcal-param-card" data-tip="Efficiency split between Space Heating and Domestic Hot Water cycles.">
            <div class="tcal-param-top"><span class="stat-label">SPACE vs DHW SPF</span><span class="tcal-kind-pill measured">Measured</span></div>
            <div class="tcal-param-val blue">${spfSpace} <span class="tvis-sub-inline">/ ${spfDhw}</span></div>
            <div class="tcal-param-sub">${this._escHtml(unitCopTxt)}</div>
          </div>
        `,
        `
          <div class="tcal-param-card" data-tip="Rolling Mean Absolute Error comparing GridIQ's predicted indoor temperature & energy against actual readings.">
            <div class="tcal-param-top"><span class="stat-label">FORECAST ERROR (MAE)</span><span class="tcal-kind-pill measured">Measured</span></div>
            <div class="tcal-param-val teal" style="font-size:14.5px;">1h: ${acc1h} · 4h: ${acc4h} · 8h: ${acc8h}</div>
            <div class="tcal-param-sub">24h Temp ${acc24h} · Energy ${kwh24h}</div>
          </div>
        `,
        (tl.dhw_learning && tl.dhw_learning.standing_loss_kwh_24h != null) ? (() => {
          const dl = tl.dhw_learning;
          const isLrn = Boolean(dl.standing_loss_learned);
          const lossKwh = Number(dl.standing_loss_kwh_24h || 0);
          const coolHr = Number(dl.standing_loss_cool_c_hr || 0);
          const nights = Number(dl.standing_loss_nights || 0);
          const band = String(dl.standing_loss_erp_band || 'C');
          const erpLbl = String(dl.standing_loss_erp_label || 'ErP Band C');
          const costD = Number(dl.standing_loss_cost_day_gbp || 0);
          return `
            <div class="tcal-param-card" style="grid-column:1 / -1;" data-tip="Passively learned overnight hot water cylinder cooling rate (00:00–06:00 quiet windows, >=45m after DHW reheat, rejecting tap/shower draw-offs). Normalized to standard 60°C vs 20°C ErP standing loss.">
              <div class="tcal-param-top"><span class="stat-label">HOT WATER TANK STANDING LOSS &amp; INSULATION</span><span class="tcal-kind-pill ${isLrn ? 'learned' : ''}">${isLrn ? `Learned · ${nights}n` : 'Prior (Awaiting Quiet Night)'}</span></div>
              <div class="tcal-param-val ${band === 'A+' || band === 'A' || band === 'B' ? 'green' : (band === 'C' ? 'amber' : 'red')}">${lossKwh.toFixed(2)} kWh/24h <span class="tvis-sub-inline">· -${coolHr.toFixed(2)}°C/hr · ${this._escHtml(erpLbl)}</span></div>
              <div class="tcal-param-sub">Heat-loss coeff: <strong>${Number(dl.standing_loss_u_w_k || 0).toFixed(2)} W/°C</strong> · Est. standing cost: <strong>£${costD.toFixed(2)}/day</strong>${isLrn ? ` (${Number(dl.standing_loss_samples || 0)} quiet segments)` : ' · Sampling 00:00–06:00 automatically'}</div>
            </div>
          `;
        })() : '',
        caps.supports_cooling ? `
          <div class="tcal-param-card" style="grid-column:1 / -1;" data-tip="Rolling Cooling Energy Efficiency Ratio (Cooling Output ÷ Electricity). Stored separately from heating SPF and defrost-protected.">
            <div class="tcal-param-top"><span class="stat-label">COOLING EER (TODAY / 7D / SEASONAL)</span><span class="tcal-kind-pill measured">Measured</span></div>
            <div class="tcal-param-val blue">${eerToday} <span class="tvis-sub-inline">/ ${eer7d} / ${eerSeas}</span></div>
            <div class="tcal-param-sub">${coolSubTxt}</div>
          </div>
        ` : '',
      ].join('');

      // Plain-English explanation of what Passive Learning is doing, waiting for, or ignoring right now
      const waitParts = [];
      if (Number(samples.tau || 0) < 3) waitParts.push('a quiet unheated coasting period (usually overnight) to refine Thermal Mass (Tau)');
      if (Number(samples.deadtime || 0) < 2) waitParts.push('a cold-start heating ramp to measure Emitter Lag');
      if (Number(samples.gamma || 0) < 2) waitParts.push('sunny daytime intervals to refine Solar Gain (Gamma)');
      const statusRaw = String(tl.status || 'Learning active');
      const plainSummary = tl.enabled === false
        ? 'Passive background learning is currently paused. GridIQ is holding its last learned thermal model until you resume.'
        : (
          `<strong>Status:</strong> ${this._escHtml(statusRaw)}. ` +
          (tl.disturbance_reason
            ? `<strong>Ignored / Gate:</strong> ${this._escHtml(tl.disturbance_reason)} — GridIQ automatically skips noisy intervals (such as cooking, open windows, or ΔT &lt; 5°C) so bad readings never skew your model. `
            : `No indoor disturbances detected — steady heating intervals (ΔT ≥ 5°C) are updating your building heat loss automatically. `) +
          (waitParts.length ? `<strong>Waiting for:</strong> ${waitParts.join('; ')}.` : 'All five building parameters have live samples and continue refining smoothly.')
        );

      const learnerDashboardHtml = `
        <div class="tcal-hero-card">
          <div class="tcal-hero-head">
            <div>
              <div class="stat-label" style="margin-bottom:3px;">PASSIVE BACKGROUND THERMAL LEARNER &amp; ROLLING SPF</div>
              <div class="tcal-hero-status">
                ${this._escHtml(statusRaw)}
                ${tl.disturbance_reason ? `<span class="tcal-dist-pill">Gate: ${this._escHtml(tl.disturbance_reason)}</span>` : ''}
              </div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              ${insul ? `<span class="status-pill pill-cyan">Grade ${this._escHtml(insul.grade)} · ${Number(insul.w_per_m2_k || 0).toFixed(2)} W/m²·K</span>` : ''}
              ${(tl.dhw_learning && Number(tl.dhw_learning.strat_samples || 0) > 0) ? `<span class="status-pill pill-amber" data-tip="Learned effective heated cylinder fraction from completed hot water cycles (${Number(tl.dhw_learning.strat_samples)} runs) — corrects tank stratification automatically.">DHW Tank Factor ${Number(tl.dhw_learning.strat_factor || 1).toFixed(2)}×</span>` : ''}
              ${(tl.dhw_learning && Number(tl.dhw_learning.learned_start_samples || 0) > 0) ? (() => {
                const fmtH = (h) => { const hh = Math.floor(h); const mm = Math.round((h - hh) * 60); return `${String(hh).padStart(2, '0')}:${String(mm === 60 ? 0 : mm).padStart(2, '0')}`; };
                const pBits = [];
                if (tl.dhw_learning.weekday_start_hour != null) pBits.push(`Wkday ${fmtH(Number(tl.dhw_learning.weekday_start_hour))}`);
                if (tl.dhw_learning.weekend_start_hour != null) pBits.push(`Wkend ${fmtH(Number(tl.dhw_learning.weekend_start_hour))}`);
                if (!pBits.length && tl.dhw_learning.learned_start_hour != null) pBits.push(fmtH(Number(tl.dhw_learning.learned_start_hour)));
                return `<span class="status-pill pill-cyan" data-tip="Learned hot water start pattern observed from ${Number(tl.dhw_learning.learned_start_samples)} completed DHW cycles (tracked separately for weekdays and weekends).">DHW Pattern · ${pBits.join(' / ')}</span>`;
              })() : ''}
              <span class="status-pill ${tl.enabled === false ? 'pill-amber' : 'pill-green'}">${Number(tl.confidence_pct || 0)}% Confidence · ${Number(tl.total_samples || 0)} samples</span>
            </div>
          </div>

          <div class="tcal-plain-box">${plainSummary}</div>

          <div class="tcal-grid-2x4">${allEightCardsHtml}</div>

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
        <div class="tcal-subhead">Extended Heat Pump Telemetry (${Number(fidelity.extended_count || 0)}/${Number(fidelity.extended_total || 6)} · Optional)</div>
        <div class="fidelity-strip" style="margin-bottom:14px;">
          ${extSensorBadges.map((b) => {
            const on = Boolean(extFlags[b.key]);
            return `<span class="fid-pill ${on ? 'fid-on' : 'fid-off'}" data-tip="${this._escHtml(b.tip)}">${on ? '●' : '○'} ${this._escHtml(b.label)}</span>`;
          }).join('')}
        </div>
        ${this._st('design_htc') ? `
          <div class="ctrl-box no-mb" data-tip="Starting design heat loss baseline (Watts lost per °C indoor-outdoor delta). Passive Learning refines the active HTC from this anchor.">
            <div class="slider-top"><span class="ctrl-label">Design Heat Loss Baseline (HTC)</span><span class="slider-val purple" data-fmt="htc">${designHtc.toFixed(0)} W/°C</span></div>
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

      const calPausedNow = Boolean(this._isOn('cal_test_active'));
      const pauseTestHtml = !caps.is_advisory_only && canDecay ? `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:9px 11px;border-radius:10px;background:var(--giq-surf-2);border:1px solid var(--giq-bdr-1);margin-bottom:10px;">
          <div style="font-size:11.5px;line-height:1.35;color:var(--giq-text-mid);">
            <strong style="color:var(--giq-ink);">Space Heating Off/On Control Test</strong><br/>
            Test pausing &amp; restoring space heating via ${this._escHtml(shortAdapter)} (DHW schedules untouched).
            ${this._spacePauseMsg ? `<div style="margin-top:3px;color:var(--giq-cyan-txt);">${this._escHtml(this._spacePauseMsg)}</div>` : ''}
          </div>
          <div style="display:inline-flex;gap:6px;flex-shrink:0;">
            ${calPausedNow
              ? `<button type="button" class="pill-btn" style="background:rgba(34,197,94,0.18);border-color:rgba(34,197,94,0.45);color:var(--giq-green-txt);" data-hp-space-pause="0">Resume Heating</button>`
              : `<button type="button" class="pill-btn" style="background:rgba(245,158,11,0.16);border-color:rgba(245,158,11,0.45);color:var(--giq-amber-txt);" data-hp-space-pause="1">Pause Space Heating</button>`}
          </div>
        </div>
      ` : '';
      const testsBody = `
        ${shadowBanner}
        ${pauseTestHtml}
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
          ${(tl.cop_map && tl.cop_map.available) ? wrapCalAcc(
            'copmap',
            'Real-World Space COP Map (3D / 2D)',
            `Trim ${Number(tl.cop_map.trim_factor || 1).toFixed(2)}× (${Number(tl.cop_map.trim_pct || 0) >= 0 ? '+' : ''}${Number(tl.cop_map.trim_pct || 0).toFixed(1)}% · ${Number(tl.cop_map.samples || 0)} samples)`,
            `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <div class="cal-sub" style="margin:0;">Compares your real-world space heating efficiency against your heat pump's EN 14511 datasheet across outdoor and flow temperatures.</div>
              <div class="seg-group tvis-sub-seg">
                <button type="button" class="seg-btn ${this._copMapView === '3d' ? 'active' : ''}" data-cop-view="3d">3D Surface</button>
                <button type="button" class="seg-btn ${this._copMapView === '2d' ? 'active' : ''}" data-cop-view="2d">2D Heatmap</button>
              </div>
            </div>
            ${this._copMapView === '3d' ? this._buildCopSurface3DSvg(tl.cop_map) : this._buildCopHeatmap2D(tl.cop_map)}`,
            Number(tl.cop_map.samples || 0) >= 3 ? 'ok' : ''
          ) : ''}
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
        .tvis-subbar { display:flex; justify-content:space-between; align-items:center; gap:7px; margin:0 0 10px; min-height:30px; flex-wrap:nowrap; }
        .tcal-cop-tbl { width:100%; border-collapse:separate; border-spacing:3px; font-size:11px; text-align:center; }
        .tcal-cop-tbl th { padding:5px 6px; color:var(--giq-text-mid); font-weight:700; font-size:10.5px; }
        .tcal-cop-tbl td { padding:6px 5px; border-radius:6px; font-variant-numeric:tabular-nums; }
        .tvis-subbar-left { display:inline-flex; align-items:center; gap:7px; flex-wrap:nowrap; min-width:0; flex:1 1 auto; overflow:hidden; }
        .tvis-subbar-right { display:inline-flex; align-items:center; gap:7px; flex-wrap:nowrap; flex-shrink:0; margin-left:auto; }
        .tvis-subbar .status-pill { padding:4px 10px; border-radius:999px; font-size:11px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; min-width:0; }
        .tvis-sub-btn { padding:5px 11px; border-radius:999px; border:1px solid var(--giq-bdr-1); background:var(--giq-surf-2); color:var(--giq-text-hi); font-size:11.5px; font-weight:700; cursor:pointer; font-family:inherit; white-space:nowrap; }
        .tvis-sub-btn:hover { background:var(--giq-surf-3); color:var(--giq-ink); }
        .tvis-sub-seg { margin:0; border-radius:999px; }
        .tvis-sub-seg .seg-btn { border-radius:999px; }
        .tcal-param-meta { display:inline-flex; align-items:center; gap:5px; }
        .tcal-kind-pill { font-size:9px; font-weight:800; letter-spacing:0.04em; text-transform:uppercase; padding:1px 6px; border-radius:999px; }
        .tcal-kind-pill.learned { background:rgba(168,85,247,0.16); color:var(--giq-purple-txt); border:1px solid rgba(168,85,247,0.32); }
        .tcal-modal-backdrop { position:fixed; inset:0; z-index:999; background:rgba(5,10,18,0.72); backdrop-filter:blur(4px); display:flex; align-items:center; justify-content:center; padding:16px; }
        .tcal-modal { width:100%; max-width:440px; border-radius:16px; background:#141b26; border:1px solid rgba(148,163,184,0.22); box-shadow:0 20px 50px rgba(0,0,0,0.6); padding:18px; color:#e5e7eb; }
        .tcal-modal-head { display:flex; align-items:flex-start; justify-content:space-between; gap:10px; margin-bottom:12px; }
        .tcal-modal-head-left { display:flex; align-items:center; gap:10px; }
        .tcal-ebus-badge { font-size:11px; font-weight:800; padding:4px 8px; border-radius:8px; background:rgba(56,189,248,0.14); border:1px solid rgba(56,189,248,0.42); color:#38bdf8; letter-spacing:0.03em; }
        .tcal-modal-title { font-size:15.5px; font-weight:800; color:#f8fafc; line-height:1.2; }
        .tcal-modal-sub { font-size:11.5px; color:#94a3b8; margin-top:2px; }
        .tcal-modal-x { appearance:none; border:none; background:transparent; color:#94a3b8; font-size:20px; line-height:1; cursor:pointer; padding:2px 6px; border-radius:6px; }
        .tcal-modal-x:hover { background:rgba(255,255,255,0.08); color:#f8fafc; }
        .tcal-modal-lead { font-size:12.5px; color:#cbd5e1; line-height:1.45; margin-bottom:12px; }
        .tcal-modal-list { margin:0 0 12px; padding:10px 12px 10px 26px; border-radius:10px; background:rgba(15,23,42,0.75); border:1px solid rgba(148,163,184,0.15); font-size:12px; color:#e2e8f0; line-height:1.65; }
        .tcal-modal-warn { font-size:11.5px; color:#fbbf24; margin-bottom:14px; font-weight:600; }
        .tcal-modal-actions { display:flex; justify-content:flex-end; gap:8px; }
        .tcal-modal-primary { background:#2563eb !important; border-color:#3b82f6 !important; color:#ffffff !important; font-weight:750 !important; }
        .tcal-kind-pill.measured { background:rgba(56,189,248,0.14); color:var(--giq-cyan-txt); border:1px solid rgba(56,189,248,0.28); }
        .card.tvis-kiosk { padding:10px; height:100%; box-sizing:border-box; }
        .card.tvis-kiosk .header, .card.tvis-kiosk .tvis-subbar, .card.tvis-kiosk .alerts-stack, .card.tvis-kiosk .hyd-strip { display:none !important; }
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
        .tcal-grid-2x4 { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:9px; margin-bottom:12px; }
        @container gridiq-thermal-card (max-width: 360px) { .tcal-grid-2x4 { grid-template-columns:1fr; } }
        .tcal-plain-box { padding:10px 12px; border-radius:11px; background:var(--giq-surf-2); border-left:3px solid #22c55e; font-size:12px; line-height:1.45; color:var(--giq-text-mid); margin-bottom:12px; }
        .tcal-plain-box strong { color:var(--giq-ink); }
        .tcal-param-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; margin-bottom:10px; }
        .tco-card { margin-top:12px; padding:12px 14px; border-radius:14px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); }
        .tco-head { display:flex; justify-content:space-between; align-items:flex-start; gap:10px; flex-wrap:wrap; margin-bottom:8px; }
        .tco-title { font-size:14px; font-weight:800; color:var(--giq-ink); }
        .tco-sub-tariff { font-size:11.5px; font-weight:600; color:var(--giq-text-mid); margin-left:6px; }
        .tco-why { font-size:12px; color:var(--giq-text-hi); background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); border-radius:10px; padding:8px 10px; margin-bottom:10px; line-height:1.45; }
        .tco-tbl-wrap { width:100%; }
        .tco-tbl { width:100%; border-collapse:collapse; font-size:11.5px; font-variant-numeric:tabular-nums; table-layout:auto; }
        .tco-tbl th { text-align:left; padding:5px 6px; color:var(--giq-text-mid); font-weight:700; font-size:10px; border-bottom:1px solid var(--giq-bdr-1); white-space:nowrap; }
        .tco-tbl td { padding:6px 6px; border-bottom:1px solid rgba(148,163,184,0.12); color:var(--giq-text-hi); vertical-align:middle; }
        .tco-name { font-weight:700; color:var(--giq-ink); line-height:1.25; }
        .tco-sub { font-size:10px; margin-top:2px; color:var(--giq-text-mid); line-height:1.2; white-space:nowrap; }
        .tco-tbl tbody tr[data-tco-select] { cursor:pointer; transition:background 0.14s ease; }
        .tco-tbl tbody tr[data-tco-select]:hover td { background:rgba(148,163,184,0.08); }
        .tco-row-rec td { background:rgba(34,197,94,0.08); }
        .tco-row-sel td { background:rgba(192,132,252,0.12) !important; }
        .tco-badge.plot { background:rgba(192,132,252,0.18); color:#d8b4fe; border:1px solid rgba(192,132,252,0.45); }
        .tco-win-sum { font-size:10px; color:var(--giq-text-mid); margin-top:2px; line-height:1.25; white-space:normal; }
        .tco-ov-bar { display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; font-size:10.5px; color:var(--giq-text-hi); background:rgba(192,132,252,0.10); border:1px solid rgba(192,132,252,0.32); border-radius:8px; padding:4px 8px; margin-bottom:6px; }
        .tco-dot-pre { display:inline-block; width:8px; height:8px; border-radius:2px; background:rgba(245,158,11,0.75); margin-right:3px; vertical-align:middle; }
        .tco-dot-coast { display:inline-block; width:8px; height:8px; border-radius:2px; background:rgba(56,189,248,0.75); margin-right:3px; vertical-align:middle; }
        .tco-dot-tgt { display:inline-block; width:10px; height:2px; background:#c084fc; margin-right:3px; vertical-align:middle; }
        .tco-ov-clr { background:transparent; border:1px solid rgba(192,132,252,0.4); color:#d8b4fe; border-radius:999px; padding:1px 7px; font-size:10px; font-weight:700; cursor:pointer; }
        .tco-green { color:var(--giq-green-txt) !important; font-weight:700; }
        .tco-amber { color:var(--giq-amber-txt) !important; font-weight:700; }
        .tco-muted { color:var(--giq-text-mid) !important; }
        .tco-badge { display:inline-block; padding:2px 7px; border-radius:999px; font-size:10px; font-weight:700; }
        .tco-badge.rec { background:rgba(34,197,94,0.18); color:var(--giq-green-txt); border:1px solid rgba(34,197,94,0.38); }
        .tco-badge.ok { background:rgba(56,189,248,0.14); color:var(--giq-cyan-txt); border:1px solid rgba(56,189,248,0.30); }
        .tco-badge.warn { background:rgba(245,158,11,0.16); color:var(--giq-amber-txt); border:1px solid rgba(245,158,11,0.34); }
        .tco-badge.frag { background:rgba(244,67,54,0.16); color:var(--giq-red-txt); border:1px solid rgba(244,67,54,0.38); }
        .tco-ledger { display:flex; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-top:9px; font-size:11.5px; color:var(--giq-text-mid); }
        .tco-blur-wrap { position:relative; border-radius:12px; overflow:hidden; min-height:165px; }
        .tco-blur-bg { filter:blur(3px); opacity:0.32; pointer-events:none; user-select:none; }
        .tco-overlay { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; padding:12px; background:rgba(15,23,42,0.55); }
        .tco-overlay-box { max-width:390px; text-align:center; padding:14px 16px; border-radius:12px; background:var(--giq-surf-2); border:1px solid var(--giq-bdr-1); box-shadow:0 8px 24px rgba(0,0,0,0.35); }
        .tco-overlay-title { font-size:13.5px; font-weight:800; color:var(--giq-ink); margin-bottom:5px; }
        .tco-overlay-txt { font-size:11.5px; color:var(--giq-text-mid); line-height:1.45; margin-bottom:10px; }
        .tco-cfg-btn { background:rgba(56,189,248,0.18); border-color:rgba(56,189,248,0.48); color:var(--giq-cyan-txt); font-weight:700; cursor:pointer; }
        .tco-ctrl-locked { padding:10px 12px; border-radius:10px; background:var(--giq-surf-2); border:1px dashed var(--giq-bdr-1); }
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
        .tvis-stage { position:relative; display:flex; align-items:center; justify-content:center; border-radius:16px; overflow:hidden; background:#0c0f16; border:1px solid var(--giq-surf-2); }
        .tvis-stage-inner { position:relative; width:min(100%, calc(min(460px, 50dvh) * 1.3333)); max-width:100%; aspect-ratio:4 / 3; flex-shrink:0; transform-origin:50% 50%; transition:transform 0.24s ease; }
        .tvis-mode-boxed .tvis-stage-inner, .tvis-mode-stacked .tvis-stage-inner { transform:scale(1.24) translate(0%, -4.5%); }
        .tvis-mode-stacked .tvis-stage-inner { width:min(100%, calc(min(300px, 34dvh) * 1.3333)); }
        .tvis-mode-onhw .tvis-stage-inner { width:min(100%, calc(min(400px, 46dvh) * 1.3333)); transform:none; }
        .tvis-vignette { position:absolute; inset:0; pointer-events:none; z-index:3; background:radial-gradient(ellipse at center, transparent 60%, #0c0f16 100%); }
        .tvis-mode-onhw .tvis-vignette { display:none; }
        .card.tvis-multi .tvis-strip { min-height:var(--giq-multi-strip-h, 46px); align-items:center; align-content:center; padding:5px 10px; font-size:11px; gap:3px 10px; }
        .card.tvis-multi:not(.tvis-kiosk) .tvis-stage { height:var(--giq-multi-stage-h, min(280px, 30dvh)); max-height:var(--giq-multi-stage-h, min(280px, 30dvh)); }
        .card.tvis-multi:not(.tvis-kiosk) .tvis-stage-inner { height:100%; max-height:100%; width:auto; max-width:100%; aspect-ratio:4 / 3; }
        .card.tvis-kiosk.tvis-multi .tvis-stage { aspect-ratio:4 / 3; width:100%; height:auto; max-height:none; }
        .card.tvis-kiosk.tvis-multi .tvis-stage-inner { width:100%; max-width:100%; }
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
          min-height: 34px;
          margin-bottom: 8px;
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
        @container gridiq-thermal-card (max-width: 420px) {
          .header { flex-wrap: wrap; row-gap: 8px; }
          .tabs { width: 100%; justify-content: space-between; }
          .tabs .tab-btn { flex: 1 1 auto; text-align: center; padding: 6px 8px; font-size: 12px; }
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
      const wantKey = `${title}|${this._kioskMode ? 1 : 0}|${this._kioskMulti ? 1 : 0}`;
      if (forceShell || this._shellKey !== wantKey || !this.shadowRoot.querySelector('.card-body')) {
        this._shellKey = wantKey;
        this.shadowRoot.innerHTML = `
          <style>${this._sharedStyles()}${this._thermalStyles()}</style>
          <div class="card${this._kioskMode ? ' tvis-kiosk' : ''}${this._kioskMulti ? ' tvis-multi' : ''}">
            <div class="header">
              <div class="brand"><div class="brand-badge brand-badge-thermal">HP</div><span>${this._escHtml(title)}</span></div>
              <div class="tabs">
                <button class="tab-btn" data-thermal-sub="overview">Live</button>
                <button class="tab-btn" data-thermal-sub="prediction">Prediction</button>
                <button class="tab-btn" data-thermal-sub="calibration">Learning</button>
                <button class="tab-btn" data-thermal-sub="tuning">Settings</button>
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
            if (this._thermalSubTab === 'prediction') {
              this._fetchThermalHistory(false);
            } else if (this._thermalSubTab === 'tuning') {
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
      else if (this._thermalSubTab === 'prediction') html = this._renderPredictionTab();
      else if (this._thermalSubTab === 'tuning') html = this._renderTuningTab();
      else html = this._renderCalibrationTab();

      bodyEl.innerHTML = `${this._renderAdapterWarningBanner('thermal')}${html}`;
      bodyEl.querySelectorAll('[data-hp-manufacturer]').forEach((sel) => sel.addEventListener('change', (e) => {
        const chosenMfr = String(e.target.value || '');
        this._hpMfrSel = chosenMfr;
        const wsMfrMap = this._wsMeta && this._wsMeta.thermal_meta && this._wsMeta.thermal_meta.models_by_manufacturer;
        let candModels = (wsMfrMap && Array.isArray(wsMfrMap[chosenMfr])) ? wsMfrMap[chosenMfr] : [];
        if (!candModels.length) {
          const allOpts = this._st('heatpump_model')?.attributes?.options || [];
          candModels = allOpts.filter((o) => String(o).toLowerCase().startsWith(chosenMfr.toLowerCase()));
        }
        if (candModels.length) {
          const curM = this._str('heatpump_model', '');
          if (!candModels.includes(curM)) {
            this._setSelect('heatpump_model', candModels[0]);
          }
        }
        this._lastWatchedSig = '';
        this._render();
      }));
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
      bodyEl.querySelectorAll('[data-cop-view]').forEach((btn) => btn.addEventListener('click', () => {
        const v = btn.dataset.copView;
        if (!v || v === this._copMapView) return;
        this._copMapView = v;
        this._render();
      }));
      const copSvg = bodyEl.querySelector('[data-cop-3d-svg]');
      if (copSvg) {
        let dragging = false, sx = 0, sy = 0, startYaw = this._copYaw, startPitch = this._copPitch;
        copSvg.addEventListener('pointerdown', (e) => {
          dragging = true; sx = e.clientX; sy = e.clientY;
          startYaw = this._copYaw; startPitch = this._copPitch;
          try { copSvg.setPointerCapture(e.pointerId); } catch (_) {}
          copSvg.style.cursor = 'grabbing';
        });
        copSvg.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          this._copYaw = Math.max(-75, Math.min(75, startYaw + (e.clientX - sx) * 0.45));
          this._copPitch = Math.max(10, Math.min(62, startPitch + (e.clientY - sy) * 0.35));
          const tlCur = this._getThermalLearnerMeta();
          if (tlCur && tlCur.cop_map && tlCur.cop_map.available) {
            copSvg.innerHTML = this._buildCopSurface3DSvg(tlCur.cop_map, true);
          }
        });
        const endDrag = () => { dragging = false; copSvg.style.cursor = 'grab'; };
        copSvg.addEventListener('pointerup', endDrag);
        copSvg.addEventListener('pointercancel', endDrag);
      }
      bodyEl.querySelectorAll('[data-open-gridiq-cfg]').forEach((btn) => btn.addEventListener('click', () => {
        window.history.pushState(null, '', '/config/integrations/integration/gridiq');
        window.dispatchEvent(new Event('location-changed', { bubbles: true, composed: true }));
      }));
      bodyEl.querySelectorAll('[data-coupled-btn]').forEach((btn) => btn.addEventListener('click', () => {
        const dir = btn.dataset.coupledBtn;
        if (dir === 'on' || dir === 'off') {
          this._confirmCoupled = (this._confirmCoupled === dir) ? '' : dir;
          this._render();
        }
      }));
      bodyEl.querySelectorAll('[data-coupled-confirm]').forEach((btn) => btn.addEventListener('click', async () => {
        const ans = btn.dataset.coupledConfirm;
        this._confirmCoupled = '';
        if (ans !== 'on' && ans !== 'off') { this._render(); return; }
        if (!this._hass) { this._render(); return; }
        this._coupledBusy = true; this._render();
        try {
          const want = ans === 'on';
          if (this._resolveEntityId && this._resolveEntityId('coupled_thermal_execute')) {
            this._toggleEntity('coupled_thermal_execute');
          } else {
            const res = await this._hass.callWS({ type: 'gridiq/set_coupled_thermal_execute', enabled: want });
            if (res && res.coupled_thermal && this._wsMeta) this._wsMeta.coupled_thermal = res.coupled_thermal;
          }
        } catch (_) {
          try {
            const res = await this._hass.callWS({ type: 'gridiq/set_coupled_thermal_execute', enabled: ans === 'on' });
            if (res && res.coupled_thermal && this._wsMeta) this._wsMeta.coupled_thermal = res.coupled_thermal;
          } catch (__) {}
        } finally {
          this._coupledBusy = false;
          this._render();
        }
      }));
      bodyEl.querySelectorAll('[data-hp-comm-start]').forEach((btn) => btn.addEventListener('click', () => {
        const mode = btn.dataset.hpCommStart;
        if (mode === 'ask') { this._hpCommConfirmUnlock = true; this._render(); }
        else if (mode === 'cancel') { this._hpCommConfirmUnlock = false; this._render(); }
        else if (mode === 'unlock') { this._startHpCommissioning(true); }
        else { this._startHpCommissioning(true); }
      }));
      bodyEl.querySelectorAll('[data-hp-comm-act]').forEach((btn) => btn.addEventListener('click', () => {
        const act = btn.dataset.hpCommAct;
        if (act) this._runHpCommissioningAction(act);
      }));
      bodyEl.querySelectorAll('[data-hp-ctrl-btn]').forEach((btn) => btn.addEventListener('click', () => {
        const dir = btn.dataset.hpCtrlBtn;
        if (dir === 'on' || dir === 'off') {
          this._confirmHpCtrl = (this._confirmHpCtrl === dir) ? '' : dir;
          this._render();
        }
      }));
      bodyEl.querySelectorAll('[data-hp-ctrl-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const ans = btn.dataset.hpCtrlConfirm;
        this._confirmHpCtrl = '';
        if (ans === 'on' || ans === 'off') this._toggleEntity('mpc_master_switch');
        else this._render();
      }));
      bodyEl.querySelectorAll('[data-ctrl-acc]').forEach((btn) => btn.addEventListener('click', () => {
        const k = btn.dataset.ctrlAcc;
        if (!k) return;
        this._ctrlAccOpen = { ...(this._ctrlAccOpen || {}), [k]: !(this._ctrlAccOpen && this._ctrlAccOpen[k]) };
        this._render();
      }));
      bodyEl.querySelectorAll('[data-tco-select]').forEach((tr) => tr.addEventListener('click', () => {
        const sid = tr.dataset.tcoSelect;
        if (!sid) return;
        const cur = this._resolveOverlayStrategy();
        this._selectedCoupledId = (cur && cur.id === sid) ? '' : sid;
        this._render();
      }));
      bodyEl.querySelectorAll('[data-tco-clear]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._selectedCoupledId = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-adv-start]').forEach((btn) => btn.addEventListener('click', () => {
        const tType = btn.dataset.calAdvStart || '';
        const needConf = btn.dataset.calAdvConfirm === '1';
        const kind = btn.dataset.calAdvKind || 'button';
        const key = btn.dataset.calAdvKey || '';
        if (needConf) {
          this._calAdvConfirm = tType;
          this._render();
          return;
        }
        this._calAdvConfirm = '';
        if (kind === 'toggle' && key) this._toggleEntity(key);
        else if (key) this._triggerAction(key, 'gridiq.predict_heatpump_load');
        this._setCalAdvMute(tType, 1);
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-adv-run]').forEach((btn) => btn.addEventListener('click', () => {
        const tType = btn.dataset.calAdvRun || '';
        const kind = btn.dataset.calAdvKind || 'button';
        const key = btn.dataset.calAdvKey || '';
        this._calAdvConfirm = '';
        if (kind === 'toggle' && key) this._toggleEntity(key);
        else if (key) this._triggerAction(key, 'gridiq.predict_heatpump_load');
        this._setCalAdvMute(tType, 1);
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-adv-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._calAdvConfirm = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-adv-backdrop]').forEach((bd) => bd.addEventListener('click', (e) => {
        if (e.target === bd) {
          this._calAdvConfirm = '';
          this._render();
        }
      }));
      bodyEl.querySelectorAll('[data-hp-space-pause]').forEach((btn) => btn.addEventListener('click', async () => {
        const wantPause = btn.dataset.hpSpacePause === '1';
        this._spacePauseMsg = wantPause ? 'Pausing space heating…' : 'Resuming space heating…';
        this._render();
        try {
          const entryId = this._wsMeta && this._wsMeta.entry_id;
          const payload = { type: 'gridiq/set_space_heating_pause', pause: wantPause };
          if (entryId) payload.entry_id = entryId;
          const res = await this._hass.callWS(payload);
          this._spacePauseMsg = (res && res.message) || (wantPause ? 'Space heating paused.' : 'Space heating resumed.');
        } catch (err) {
          this._spacePauseMsg = `Action failed: ${err && err.message ? err.message : 'check GridIQ connection'}`;
        }
        this._render();
      }));
      bodyEl.querySelectorAll('[data-cal-adv-mute]').forEach((btn) => btn.addEventListener('click', () => {
        const tType = btn.dataset.calAdvMute || '';
        const days = Number(btn.dataset.calAdvDays || 1);
        this._calAdvConfirm = '';
        this._setCalAdvMute(tType, days);
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pred-horizon]').forEach((btn) => btn.addEventListener('click', () => {
        const h = btn.dataset.predHorizon;
        if (!h || h === this._predHorizon) return;
        this._predHorizon = h;
        this._render();
      }));
      bodyEl.querySelectorAll('[data-th-nav]').forEach((el) => el.addEventListener('click', () => {
        const tgt = el.dataset.thNav;
        if (tgt && tgt !== this._thermalSubTab) {
          this._thermalSubTab = tgt;
          if (tgt === 'prediction') this._fetchThermalHistory(false);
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
