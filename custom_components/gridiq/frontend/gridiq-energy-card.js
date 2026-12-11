/**
 * GridIQ Main Energy Controller Card (custom:gridiq-card)
 * Tabs: Live | Agenda | Rates | [Solar] | Controls
 */

export function registerEnergyCard(shared) {
  const {
    GridIQBaseElement,
    GRIDIQ_DEFAULTS,
    HOUR_NAMES,
    SOLCAST_POLL_LABELS,
    RATE_BADGE_SVGS,
    WINDOW_BADGE_SVGS,
  } = shared;

  const EXTRA_LOAD_PALETTE = ['#AB47BC', '#26C6DA', '#EC407A', '#FFEE58', '#8D6E63'];

  class GridIQCard extends GridIQBaseElement {
    constructor() {
      super();
      this._activeTab = 'live';
      this._agendaHorizon = 'Today';
      this._agendaTrack = 't3';
      this._agendaSelectedIdx = '';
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

    _getInverterCapabilities() {
      const fromDisp = this._attr('dispatcher_sensor', 'inverter_capabilities', null);
      if (fromDisp && typeof fromDisp === 'object') return fromDisp;
      const fromWs = this._wsMeta && this._wsMeta.hardware_capabilities && this._wsMeta.hardware_capabilities.inverter_capabilities;
      if (fromWs && typeof fromWs === 'object') return fromWs;
      const backend = this._getInverterBackend();
      const isVictron = backend === 'victron_gx' || backend === 'victron_modbus';
      return {
        supports_island_mode: isVictron,
        supports_min_soc_write: true,
        supports_direct_export_kw: true,
        supports_direct_charge_kw: true,
      };
    }

    _getInverterBackend() {
      return String(
        this._attr('dispatcher_sensor', 'inverter_backend', '') ||
        (this._wsMeta && this._wsMeta.inverter_backend) ||
        'victron_gx'
      );
    }

    _getEffectiveBatteryCapacityKwh() {
      const nominal = this._num('battery_capacity', 77);
      if (this._isOn('apply_learned_battery')) {
        const learnedSt = this._st('learned_battery_capacity');
        const learned = learnedSt ? parseFloat(learnedSt.state) : NaN;
        if (Number.isFinite(learned) && learned >= 5) {
          return learned;
        }
      }
      return nominal;
    }

    _getExtraLoadDefs() {
      const merged = [];
      const seen = new Set();
      const sources = [
        ...(Array.isArray(this._wsMeta && this._wsMeta.extra_loads) ? this._wsMeta.extra_loads : []),
        ...(Array.isArray(this._config && this._config.extra_loads) ? this._config.extra_loads : []),
      ];

      sources.forEach((item, idx) => {
        if (!item || !item.entity) return;
        const entity = String(item.entity).trim();
        if (!entity || seen.has(entity)) return;
        seen.add(entity);
        merged.push({
          id: `extra_${idx}`,
          label: String(item.name || item.label || entity.split('.').pop().replace(/_/g, ' ')),
          entity,
          color: String(item.color || EXTRA_LOAD_PALETTE[idx % EXTRA_LOAD_PALETTE.length]),
        });
      });

      return merged;
    }

    _readRawEntityKw(entityId) {
      if (!this._hass || !entityId) return 0;
      const st = this._hass.states[entityId];
      if (!st || st.state === 'unknown' || st.state === 'unavailable') return 0;
      const raw = parseFloat(st.state);
      if (!Number.isFinite(raw)) return 0;
      const unit = String((st.attributes && st.attributes.unit_of_measurement) || '').trim().toLowerCase();
      if (unit === 'kw') return raw;
      if (unit === 'w') return raw / 1000;
      return Math.abs(raw) > 50 ? raw / 1000 : raw;
    }

    _getSolcastRemainingEntityIds() {
      const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
      const prefix = baseEid.endsWith('_today') ? baseEid.slice(0, -6) : 'sensor.solcast_pv_forecast_forecast';
      return [...new Set([`${prefix}_remaining_today`, baseEid.replace('_forecast_today', '_forecast_remaining_today')])];
    }

    _getTabWatchedConfig(tab) {
      if (tab === 'live') {
        const isThreePhase = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.three_phase) : true;
        const maxPhaseKw = isThreePhase
          ? Math.max(Math.abs(this._readKw('phase_l1')), Math.abs(this._readKw('phase_l2')), Math.abs(this._readKw('phase_l3')))
          : Math.abs(this._readKw('home_power'));
        const highPhaseFlag = maxPhaseKw > 5.5 ? '1' : '0';
        const minuteBucket = Math.floor(Date.now() / 60000);
        const extraLoadIds = this._getExtraLoadDefs().map((d) => d.entity);
        const solcastRemIds = this._isSolcastEnabled() ? this._getSolcastRemainingEntityIds() : [];
        return {
          structuralKeys: [
            'dispatcher_enable', 'free_energy_calendar', 'intelligent_dispatching', 'free_energy_cap',
            'grid_switch_position', 'simulator_sensor', 'daily_usage_hourly', 'solcast_today',
            'predicted_hp', 'tariff_strategy', 'dispatcher_sensor', 'overnight_target',
            'battery_capacity', 'apply_learned_battery', 'learned_battery_capacity',
            'ev_status_sensor',
          ],
          fastKeys: [
            'battery_soc', 'battery_power', 'pv_power', 'pv_daily', 'home_power',
            'heat_pump_power', 'ev_power', 'eddi_power', 'grid_power', 'grid_export_daily',
            'net_cost_today', 'actual_spend_today', 'actual_rebate_today',
            'active_export_rate', 'active_import_rate', 'standing_charge',
            'phase_l1', 'phase_l2', 'phase_l3',
          ],
          rawIds: [],
          fastRawIds: [...extraLoadIds, ...solcastRemIds],
          extra: `hp:${highPhaseFlag}|m:${minuteBucket}|cal:${this._calEvents.length}`,
        };
      }

      if (tab === 'agenda') {
        return {
          structuralKeys: ['simulator_sensor', 'grid_switch_position', 'modbus_register', 'tariff_strategy', 'dispatcher_sensor'],
          fastKeys: [],
          rawIds: [],
          fastRawIds: [],
          extra: `${this._agendaHorizon}|${this._agendaTrack}|${this._agendaSelectedIdx}`,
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
          fastRawIds: [],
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
          fastRawIds: [],
          extra: '',
        };
      }

      return {
        structuralKeys: [
          'dispatcher_enable', 'off_grid_idle_enable', 'peak_arbitrage_topup', 'gentle_offpeak_charging',
          'apply_learned_battery', 'learned_battery_capacity', 'learned_battery_rte',
          'hp_quarantine', 'tariff_strategy', 'victron_mode', 'grid_switch_position', 'ess_min_soc',
          'battery_capacity', 'min_target_soc', 'max_charge_rate', 'free_energy_cap',
          'idle_export_buffer', 'solar_derate', 'peak_buy_price', 'offpeak_buy_price',
          'flat_export_price', 'standing_charge', 'arbitrage_margin', 'battery_wear_cost',
          'round_trip_efficiency', 'confidence_bias', 'opt_weight_export', 'opt_weight_soc',
          'simulator_sensor', 'dispatcher_sensor',
        ],
        fastKeys: [],
        rawIds: [],
        fastRawIds: [],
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
          this._lastLiveFastSig = this._computeWatchedSignature(cfg.fastKeys, cfg.fastRawIds || []);
        }
        this._render();
        return;
      }

      if (this._activeTab === 'live') {
        const fastSig = this._computeWatchedSignature(cfg.fastKeys, cfg.fastRawIds || []);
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
      const wear = this._num('battery_wear_cost', 0.02);
      const wearP = wear < 1.0 ? wear * 100 : wear;
      return (peakP / rte) * (1 + margin / 100) + wearP;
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

    _formatDemandPartKw(kw) {
      return kw < 0.005 ? '0.0 kW' : `${kw.toFixed(2)} kW`;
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
      const capKwh = this._getEffectiveBatteryCapacityKwh();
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

    // -------------------------------------------------------------------------
    // LIVE TAB: TABULAR SOLAR & TOTAL DEMAND BREAKDOWN + SHIMMER
    // -------------------------------------------------------------------------
    _demandTileStyles() {
      return `
        .demand-bar {
          display: flex;
          width: 100%;
          height: 5px;
          border-radius: 999px;
          overflow: hidden;
          background: rgba(255, 255, 255, 0.08);
          margin: 7px 0 7px;
          gap: 1.5px;
        }
        .demand-seg {
          height: 100%;
          min-width: 0;
          border-radius: 999px;
          transition: width 0.35s ease;
        }
        .demand-legend {
          display: flex;
          flex-direction: column;
          gap: 3px;
          font-size: 11px;
          line-height: 1.35;
          color: rgba(255, 255, 255, 0.68);
          min-width: 0;
        }
        .demand-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          width: 100%;
          min-width: 0;
        }
        .demand-name {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          min-width: 0;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .demand-val {
          color: rgba(255, 255, 255, 0.92);
          font-weight: 600;
          font-variant-numeric: tabular-nums;
          white-space: nowrap;
          flex-shrink: 0;
        }
        .demand-val.pos {
          color: #00E676;
        }
        .demand-val.neg {
          color: #FF5252;
        }
        .demand-dot {
          width: 6px;
          height: 6px;
          border-radius: 50%;
          flex-shrink: 0;
        }
      `;
    }

    _getSolarRemainingTodayKwh(pvDaily, forecastToday) {
      if (this._hass) {
        const remIds = this._getSolcastRemainingEntityIds();
        for (let i = 0; i < remIds.length; i++) {
          const st = this._hass.states[remIds[i]];
          if (st && st.state !== 'unknown' && st.state !== 'unavailable') {
            const val = parseFloat(st.state);
            if (Number.isFinite(val)) return Math.max(0, val);
          }
        }
      }

      const now = new Date();
      const nowMs = now.getTime();
      const detailed = this._attr('solcast_today', 'detailedForecast', null);
      if (Array.isArray(detailed) && detailed.length) {
        let sumAll = 0;
        let sumFuture = 0;
        detailed.forEach((slot) => {
          if (!slot || !slot.period_start) return;
          const v = Number(slot.pv_estimate);
          if (!Number.isFinite(v) || v < 0) return;
          sumAll += v;
          const stMs = new Date(slot.period_start).getTime();
          if (Number.isFinite(stMs) && stMs + 1800000 > nowMs) {
            const frac = stMs < nowMs ? Math.max(0, Math.min(1, (stMs + 1800000 - nowMs) / 1800000)) : 1;
            sumFuture += v * frac;
          }
        });
        if (sumAll > 0) {
          const isHalfHourKwh =
            forecastToday > 0.2 &&
            Math.abs(sumAll - forecastToday) < Math.abs(sumAll / 2 - forecastToday);
          return Math.max(0, isHalfHourKwh ? sumFuture : sumFuture * 0.5);
        }
      }

      return Math.max(0, forecastToday - pvDaily);
    }

    _getExpectedSolarToNowKwh(forecastToday, remainingToday) {
      const now = new Date();
      const curHr = now.getHours();
      const hrFrac = now.getMinutes() / 60;

      const solcastHourly = this._attr('solcast_today', 'detailedHourly', null);
      if (Array.isArray(solcastHourly) && solcastHourly.length > 0) {
        let sumToNow = 0;
        let anyNumeric = false;
        for (let h = 0; h <= curHr; h++) {
          const item = solcastHourly[h];
          if (item && item.pv_estimate !== undefined) {
            const v = Number(item.pv_estimate);
            if (Number.isFinite(v)) {
              anyNumeric = true;
              sumToNow += Math.max(0, v) * (h === curHr ? hrFrac : 1);
            }
          }
        }
        if (anyNumeric) return sumToNow;
      }

      if (remainingToday !== null && Number.isFinite(remainingToday)) {
        return Math.max(0, forecastToday - remainingToday);
      }

      return forecastToday;
    }

    _getSolarBreakdown() {
      const pvDaily = Math.max(0, this._num('pv_daily', 0));
      const solcastEnabled = this._isSolcastEnabled() && Boolean(this._st('solcast_today'));
      const forecastToday = solcastEnabled ? Math.max(0, this._num('solcast_today', 0)) : null;
      const remainingToday = solcastEnabled ? this._getSolarRemainingTodayKwh(pvDaily, forecastToday) : null;
      const expectedToNow = solcastEnabled ? this._getExpectedSolarToNowKwh(forecastToday, remainingToday) : null;
      const varianceKwh = expectedToNow !== null ? pvDaily - expectedToNow : null;
      const hasTomorrow = solcastEnabled && Boolean(this._st('solcast_tomorrow'));
      const forecastTomorrow = hasTomorrow ? Math.max(0, this._num('solcast_tomorrow', 0)) : null;
      const peakHourKwh = Math.max(0, ...(this._solarHourlyArr || [0]));

      return {
        pvDaily,
        solcastEnabled,
        forecastToday,
        remainingToday,
        expectedToNow,
        varianceKwh,
        forecastTomorrow,
        peakHourKwh,
      };
    }

    _buildSolarTipSuffix(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) return '';
      const parts = [`Remaining: ${solar.remainingToday.toFixed(1)} kWh`];
      if (solar.forecastTomorrow !== null) parts.push(`Tomorrow: ${solar.forecastTomorrow.toFixed(1)} kWh`);
      return parts.join(' · ');
    }

    _renderSolarBarHtml(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) {
        return `<div class="demand-seg" style="width:100%;background:${solar.pvDaily > 0.01 ? '#FFC107' : 'rgba(255,193,7,0.18)'};" title="Generated Today: ${solar.pvDaily.toFixed(1)} kWh"></div>`;
      }

      if (solar.forecastToday <= 0.05 && solar.pvDaily <= 0.05) {
        return '<div class="demand-seg" style="width:100%;background:rgba(255,193,7,0.18);"></div>';
      }

      if (solar.pvDaily > solar.forecastToday) {
        const surplusKwh = solar.pvDaily - solar.forecastToday;
        const basePct = solar.forecastToday > 0.01 ? Math.max(5, (solar.forecastToday / solar.pvDaily) * 100) : 0;
        const surplusPct = Math.max(4, 100 - basePct);
        return `
          ${basePct > 0 ? `<div class="demand-seg" style="width:${basePct.toFixed(1)}%;background:#FFC107;" title="Forecast Met: ${solar.forecastToday.toFixed(1)} kWh"></div>` : ''}
          <div class="demand-seg" style="width:${surplusPct.toFixed(1)}%;background:#00E676;" title="Above Forecast: +${surplusKwh.toFixed(1)} kWh"></div>
        `;
      }

      const genPct = solar.pvDaily > 0.01 ? Math.max(3, (solar.pvDaily / solar.forecastToday) * 100) : 0;
      const remPct = Math.max(0, 100 - genPct);
      return `
        ${genPct > 0 ? `<div class="demand-seg" style="width:${genPct.toFixed(1)}%;background:#FFC107;" title="Generated Today: ${solar.pvDaily.toFixed(1)} kWh"></div>` : ''}
        ${remPct > 0 ? `<div class="demand-seg" style="width:${remPct.toFixed(1)}%;background:rgba(255,193,7,0.24);" title="Remaining Forecast: ${solar.remainingToday.toFixed(1)} kWh"></div>` : ''}
      `;
    }

    _renderSolarLegendHtml(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) {
        return `
          <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:#FFC107"></i>Generated</span><span class="demand-val">${solar.pvDaily.toFixed(1)} kWh</span></div>
          <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:rgba(255,193,7,0.45)"></i>Peak Hour</span><span class="demand-val">${solar.peakHourKwh.toFixed(1)} kWh</span></div>
        `;
      }

      const delta = solar.varianceKwh !== null ? solar.varianceKwh : 0;
      let statusLabel = 'On Forecast';
      let statusDot = '#FFE082';
      let statusCls = '';
      let statusVal = '0.0 kWh';

      if (delta > 0.05) {
        statusLabel = 'Above Forecast';
        statusDot = '#00E676';
        statusCls = ' pos';
        statusVal = `+${delta.toFixed(1)} kWh`;
      } else if (delta < -0.05) {
        statusLabel = 'Below Forecast';
        statusDot = '#FF5252';
        statusCls = ' neg';
        statusVal = `${delta.toFixed(1)} kWh`;
      }

      return `
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:#FFC107"></i>Generated</span><span class="demand-val">${solar.pvDaily.toFixed(1)} kWh</span></div>
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:rgba(255,193,7,0.45)"></i>Forecast</span><span class="demand-val">${solar.forecastToday.toFixed(1)} kWh</span></div>
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:${statusDot}"></i>${statusLabel}</span><span class="demand-val${statusCls}">${statusVal}</span></div>
      `;
    }

    _getDemandBreakdown() {
      const totalKw = Math.max(0, this._readKw('home_power'));
      const subLoads = [];

      const hpSt = this._st('heat_pump_power');
      if (hpSt && hpSt.state !== 'unavailable') {
        subLoads.push({
          id: 'heatpump',
          label: 'Heatpump',
          kw: Math.max(0, this._readKw('heat_pump_power')),
          color: '#FF7043',
          alwaysShow: true,
        });
      }

      const evSt = this._st('ev_power');
      if (evSt && evSt.state !== 'unavailable') {
        subLoads.push({
          id: 'ev',
          label: 'EV',
          kw: Math.max(0, this._readKw('ev_power')),
          color: '#00E676',
          alwaysShow: true,
        });
      }

      const eddiSt = this._st('eddi_power');
      if (eddiSt && eddiSt.state !== 'unavailable') {
        const eddiKw = Math.max(0, this._readKw('eddi_power'));
        subLoads.push({
          id: 'diverter',
          label: 'Diverter',
          kw: eddiKw,
          color: '#FFB300',
          alwaysShow: false,
        });
      }

      this._getExtraLoadDefs().forEach((def) => {
        const st = this._hass && this._hass.states[def.entity];
        if (!st || st.state === 'unavailable') return;
        const kw = Math.max(0, this._readRawEntityKw(def.entity));
        subLoads.push({
          id: def.id,
          label: def.label,
          kw,
          color: def.color,
          alwaysShow: Boolean(def.always_show),
        });
      });

      const subTotalKw = subLoads.reduce((acc, item) => acc + item.kw, 0);
      const householdKw = Math.max(0, totalKw - subTotalKw);

      const segments = [
        {
          id: 'household',
          label: 'Household Demand',
          kw: householdKw,
          color: '#42A5F5',
          alwaysShow: true,
        },
        ...subLoads,
      ];

      const visibleLegend = segments.filter((seg, idx) => {
        if (idx === 0) return true;
        if (seg.kw >= 0.05) return true;
        return Boolean(seg.alwaysShow);
      });

      const barTotal = Math.max(0.001, householdKw + subTotalKw);
      return { totalKw, householdKw, subLoads, segments, visibleLegend, barTotal };
    }

    _renderDemandBarHtml(breakdown) {
      if (breakdown.totalKw < 0.01 && breakdown.barTotal <= 0.01) {
        return '<div class="demand-seg" style="width:100%;background:rgba(66,165,245,0.22);"></div>';
      }
      return breakdown.segments
        .filter((seg) => seg.kw >= 0.01)
        .map((seg) => {
          const pct = Math.max(3, (seg.kw / breakdown.barTotal) * 100);
          return `<div class="demand-seg" style="width:${pct.toFixed(1)}%;background:${seg.color};" title="${seg.label}: ${seg.kw.toFixed(2)} kW"></div>`;
        })
        .join('');
    }

    _renderDemandLegendHtml(breakdown) {
      return breakdown.visibleLegend
        .map(
          (seg) =>
            `<div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:${seg.color}"></i>${seg.label}</span><span class="demand-val">${this._formatDemandPartKw(seg.kw)}</span></div>`
        )
        .join('');
    }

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

    _getPredictedHouseholdDemandKw() {
      const now = new Date();
      const curHr = now.getHours();

      const storedProfile = this._attr('daily_usage_hourly', 'rolling_profile', null);
      if (Array.isArray(storedProfile) && storedProfile.length === 24) {
        const v = Number(storedProfile[curHr]);
        if (Number.isFinite(v)) return Math.max(0, v);
      }

      const fallback = this._rawNum(`input_number.${HOUR_NAMES[curHr]}_soc`, NaN);
      return Number.isFinite(fallback) ? Math.max(0, fallback) : null;
    }

    _buildPerformanceShimmer(slotKey, actualKw, expectedKw, higherIsBetter, label, suffixNote = '') {
      if (expectedKw === null || !Number.isFinite(expectedKw)) {
        return { active: false, vars: null, rate: 1, delaySec: 0, tip: suffixNote || '' };
      }

      if (higherIsBetter && actualKw < 0.03 && expectedKw < 0.03) {
        return {
          active: false,
          vars: null,
          rate: 1,
          delaySec: 0,
          tip: `${label}: 0.00 kW vs 0.00 kW 30m Solcast${suffixNote ? ` · ${suffixNote}` : ' (night / zero forecast)'}`,
        };
      }

      const denom = Math.max(higherIsBetter ? 0.05 : 0.15, expectedKw);
      const diffRatio = (actualKw - expectedKw) / denom;
      const perfRatio = higherIsBetter ? diffRatio : -diffRatio;
      const clamped = Math.max(-1, Math.min(1, perfRatio / 0.5));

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
        tip: `${label}: ${actualKw.toFixed(2)} kW vs ${expectedKw.toFixed(2)} kW predicted (${pctStr})${suffixNote ? ` · ${suffixNote}` : ''}`,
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

      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const variance = this._getBatteryVariance();
      const soc = variance.actualSoc;
      const capKwh = this._getEffectiveBatteryCapacityKwh();
      const storedKwh = (soc / 100) * capKwh;
      const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
      const usableKwh = Math.max(0, ((soc - floorPct) / 100) * capKwh);

      const gridPos = Math.round(this._num('grid_switch_position', 3));
      const isOffGrid = supportsIsland && gridPos === 2;
      const pvKw = Math.max(0, this._readKw('pv_power'));
      const battKw = this._readKw('battery_power');
      const gridKw = this._readKw('grid_power');
      const gridFlow = this._formatGridFlow(gridKw);
      const exportDaily = this._st('grid_export_daily') ? this._num('grid_export_daily', 0) : Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0;
      const netCost = this._
