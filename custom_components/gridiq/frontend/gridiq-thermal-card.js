/**
 * GridIQ Standalone Thermal & Heat Pump Card (custom:gridiq-thermal-card)
 * Tabs: Overview | Tuning | Calibration
 * Includes Thermal-scoped Adapter Conflict banner and 24-hour Adapter Health Log.
 */

export function registerThermalCard(shared) {
  const { GridIQBaseElement, GRIDIQ_DEFAULTS } = shared;

  class GridIQThermalCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = 'thermal';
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
      this._adapterEventsSig = '';
      this._thermalHistLastFetchMs = 0;
      this._lastWatchedSig = '';
      this._shellKey = '';
      this._render(true);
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

      const flags = {
        outdoor_temp: this._hasValidEntity('outdoor_temp') || Boolean(attrObj.outdoor_temp),
        indoor_temp: this._hasValidEntity('indoor_temp') || Boolean(attrObj.indoor_temp),
        hp_power: this._hasValidEntity('heat_pump_power') || Boolean(attrObj.hp_power),
        flow_temp: this._hasValidEntity('hp_flow_temp') || Boolean(attrObj.flow_temp),
        dhw_temp: this._hasValidEntity('dhw_cylinder_temp') || Boolean(attrObj.dhw_temp),
        thermal_power: this._hasValidEntity('hp_thermal_power') || Boolean(attrObj.thermal_power),
      };
      const activeCount = Object.values(flags).filter(Boolean).length;
      const level = activeCount >= 6 ? 'Full' : activeCount >= 4 ? 'High' : activeCount >= 2 ? 'Standard' : 'Basic';
      return { ...flags, active_count: activeCount, total_count: 6, level };
    }

    _getLiveHeatPumpMetrics() {
      const hasPowerSensor = this._hasValidEntity('heat_pump_power');
      const elecKw = hasPowerSensor ? Math.max(0, this._readKw('heat_pump_power')) : 0;
      const predNowKwRaw = this._attr('predicted_hp', 'current_hour_pred_kw', null);
      const predNowKw = predNowKwRaw !== null && Number.isFinite(Number(predNowKwRaw)) ? Number(predNowKwRaw) : null;

      const hasThermalEntity = this._hasValidEntity('hp_thermal_power');
      const attrThermal = this._attr('predicted_hp', 'live_thermal_kw', null);
      const thermalKw = hasThermalEntity
        ? Math.max(0, this._readKw('hp_thermal_power'))
        : (attrThermal !== null && Number.isFinite(Number(attrThermal)) ? Number(attrThermal) : null);

      let liveCop = null;
      if (thermalKw !== null && elecKw >= 0.15 && thermalKw > 0.05) {
        const ratio = thermalKw / elecKw;
        if (ratio >= 0.5 && ratio <= 10.0) liveCop = ratio;
      } else {
        const attrCop =
          this._attr('active_target_temp', 'live_cop', null) ??
          this._attr('predicted_hp', 'live_cop', null);
        if (attrCop !== null && Number.isFinite(Number(attrCop)) && elecKw >= 0.15) {
          liveCop = Number(attrCop);
        }
      }

      const hasFlowEntity = this._hasValidEntity('hp_flow_temp');
      const attrFlow =
        this._attr('active_target_temp', 'live_flow_temp_c', null) ??
        this._attr('predicted_hp', 'live_flow_temp_c', null);
      const flowTempC = hasFlowEntity
        ? this._num('hp_flow_temp', NaN)
        : (attrFlow !== null && Number.isFinite(Number(attrFlow)) ? Number(attrFlow) : null);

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
        liveCop,
        flowTempC: Number.isFinite(flowTempC) ? flowTempC : null,
        opMode,
      };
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
          'heat_pump_power', 'hp_thermal_power', 'hp_flow_temp',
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
          'dhw_cylinder_temp', 'hp_thermal_power',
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
              <span class="leg" style="color:#42A5F5"><i class="leg-dash"></i>Pred Out</span>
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
        const mpcTitle = caps.supports_flow_temp_control ? 'MPC AI Flow Control Disabled' : 'MPC Room Temp Control Disabled';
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
        .replace(' (No Control — Forecast & Battery Quarantine)', '')
        .replace(' (eBUSd / MQTT)', ' eBUSd')
        .replace(' Home Assistant Heat Pump', ' HA');

      const ctrlStateLabel = caps.is_advisory_only
        ? 'Autonomous'
        : (canControlMpc ? (mpcOn ? (caps.supports_flow_temp_control ? 'MPC Flow' : 'MPC Room') : 'Native Auto') : 'Read-Only');
      const ctrlStateCls = caps.is_advisory_only ? 'cyan' : (mpcOn ? 'purple' : 'green');
      const ctrlSub = caps.is_advisory_only
        ? `Quarantine: <strong>${quarantineOn ? 'Protected' : 'Off'}</strong> · ${this._escHtml(fidelity.level)} (${Number(fidelity.active_count)}/${Number(fidelity.total_count)} sensors)`
        : `Quarantine: <strong>${quarantineOn ? 'Protected' : 'Off'}</strong> · ${this._escHtml(shortAdapter)}`;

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

      const heroPillHtml = hasLiveIndoor
        ? `<span class="var-pill ${Math.abs(tempDiff) <= 0.4 ? 'var-ahead' : 'var-neutral'}">${tempDiff > 0 ? '+' : ''}${tempDiff.toFixed(1)}°C vs Target</span>`
        : `<span class="var-pill var-neutral" data-tip="Map an Indoor Temperature sensor in GridIQ Options to replace modelled indoor temperature with live telemetry.">Modelled Indoor</span>`;

      return `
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
              ${live.flowTempC !== null ? `<span>Flow: <strong>${live.flowTempC.toFixed(1)}°C</strong></span>` : ''}
              <span>Unit: <strong>${this._escHtml(hpModel)}</strong></span>
            </div>
          </div>
          <div class="stats-grid">
            <div class="stat-tile" data-tip="Predicted electrical energy required by the heat pump today across off-peak and peak windows."><div class="stat-label">TODAY HP FORECAST</div><div class="stat-val amber">${predTotalKwh.toFixed(1)} kWh</div><div class="stat-sub">Off-Peak <strong>${Number(predOffpeak).toFixed(1)}</strong> · Peak <strong>${Number(predPeak).toFixed(1)} kWh</strong></div></div>
            <div class="stat-tile" data-tip="Daily domestic hot water cost and timing (autonomous schedule or GridIQ optimizer)."><div class="dhw-head-row"><span class="stat-label">HOT WATER (DHW)</span>${dhwQuickBoostHtml}</div><div class="stat-val blue">${dhwScheduleMode === 'None / Separate' ? 'Excluded' : this._escHtml(dhwCost)}</div><div class="stat-sub">${dhwSub}</div></div>
            <div class="stat-tile" data-tip="${live.liveCop !== null ? 'Live measured COP calculated from thermal heat output ÷ electrical power.' : 'Live heat pump power and efficiency telemetry. Adding Flow Temp or Thermal Output sensors in Options improves COP accuracy.'}"><div class="stat-label">${livePerfLabel}</div><div class="stat-val ${livePerfCls}">${livePerfVal}</div><div class="stat-sub">${livePerfSubParts.join(' · ')}</div></div>
            <div class="stat-tile"${decisionSummary ? ` data-tip="${this._escHtml(decisionSummary)}"` : ''}><div class="stat-label">CONTROL & QUARANTINE</div><div class="stat-val ${ctrlStateCls}">${ctrlStateLabel}</div><div class="stat-sub">${ctrlSub}</div></div>
          </div>
          ${roomPills ? `<div class="room-strip">${roomPills}</div>` : ''}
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
        .replace(' (No Control — Forecast & Battery Quarantine)', '')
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
          <div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine"><div><div class="ctrl-title">Battery HP Quarantine</div><div class="ctrl-sub">${quarantineOn ? 'Active (Runway Protected)' : 'Disabled'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>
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
          ${caps.is_advisory_only && this._st('design_htc') ? `<div class="ctrl-box" data-tip="Primary daily heat-loss tuning dial (Watts lost per °C indoor-outdoor difference). Compare Actual vs Predicted HP in Daily Energy Pace to dial this in."><div class="slider-top"><span class="ctrl-label">Design Heat Loss (HTC)</span><span class="slider-val purple" data-fmt="raw">${designHtc.toFixed(0)} W/K</span></div><input type="range" min="100" max="800" step="10" value="${designHtc}" data-slider="design_htc" /></div>` : ''}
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
      const htc = Number(this._attr('predicted_hp', 'effective_htc_w_k', this._num('home_htc', 352)));
      const designHtc = this._num('design_htc', 350);
      const tau = this._st('home_tau') ? this._num('home_tau', 94) : Number((this._wsMeta && this._wsMeta.home_tau) || 94);
      const thermalMass = this._st('home_thermal_mass') ? this._num('home_thermal_mass', (tau * htc) / 1000) : (tau * htc) / 1000;
      const solarGain = this._num('solar_gain_coeff', 330);
      const calStatus = this._str('solar_calibrator_status', 'Idle');
      const solarCalArmed = this._isOn('solar_cal_armed');
      const calAlpha = this._num('solar_cal_alpha', 0.5);

      const tauRuns = (this._attr('tau_history', 'runs', null) || (this._wsMeta && this._wsMeta.tau_runs) || []).slice(-6).reverse();
      const solarRuns = (this._attr('solar_gain_history', 'runs', null) || (this._wsMeta && this._wsMeta.solar_gain_runs) || []).slice(-6).reverse();

      const canDecay = !caps.is_advisory_only && (caps.supports_room_temp_control || caps.supports_flow_temp_control);
      const canStep = !caps.is_advisory_only && caps.supports_room_temp_control;
      const canEmitter = !caps.is_advisory_only && caps.supports_flow_temp_control;

      const shortAdapter = adapterName
        .replace(' (No Control — Forecast & Battery Quarantine)', '')
        .replace(' Home Assistant Heat Pump', ' HA');

      const sensorBadges = [
        { key: 'outdoor_temp', label: 'Outdoor Temp', tip: 'Anchors live heat-loss calculation to local outdoor temperature.' },
        { key: 'indoor_temp', label: 'Indoor Temp', tip: 'Seeds thermal mass simulation and unlocks passive Solar Gain calibration.' },
        { key: 'hp_power', label: 'HP Power Meter', tip: 'Displays live draw and enables Actual vs. Predicted HP pace tracking.' },
        { key: 'flow_temp', label: 'Flow Temp', tip: 'Anchors current-hour EN 14511 COP calculation to measured flow temperature.' },
        { key: 'dhw_temp', label: 'Cylinder Temp', tip: 'Uses exact live tank delta for DHW kWh sizing.' },
        { key: 'thermal_power', label: 'Thermal Output', tip: 'Enables live measured COP (Thermal kW ÷ Electrical kW).' },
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
          svg: '<svg viewBox="0 0 24 24"><path d="M22 11h-4.17l3.24-3.24-1.41-1.42L15 11h-2V9l4.66-4.66-1.42-1.41L13 6.17V2h-2v4.17L7.76 2.93 6.34 4.34 11 9v2H9L4.34 6.34 2.93 7.76 6.17 11H2v2h4.17l-3.24 3.24 1.41 1.42L9 13h2v2l-4.66 4.66 1.42 1.41L11 17.83V22h2v-4.17l3.24 3.24 1.42-1.41L13 15v-2h2l4.66 4.66 1.41-1.42L17.83 13H22z"/></svg>',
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

      return `
        <div class="stats-grid" style="margin-bottom:12px;">
          <div class="stat-tile" data-tip="Active Heat Transfer Coefficient (Watts lost per °C indoor-outdoor delta)."><div class="stat-label">ENVELOPE LOSS (HTC)</div><div class="stat-val purple">${htc.toFixed(0)} W/K</div><div class="stat-sub">Design Baseline: <strong>${designHtc.toFixed(0)} W/K</strong></div></div>
          <div class="stat-tile" data-tip="Thermal Time Constant (Tau) and stored heat capacity of the building fabric."><div class="stat-label">THERMAL MASS & TAU</div><div class="stat-val blue">${tau.toFixed(0)} h</div><div class="stat-sub">Fabric Mass: <strong>${thermalMass.toFixed(1)} kWh/K</strong></div></div>
          <div class="stat-tile" data-tip="Calibrated passive solar heat gain coefficient (Watts entering the house per kW of PV generation)."><div class="stat-label">PASSIVE SOLAR GAIN</div><div class="stat-val green">${solarGain.toFixed(0)} W/kW</div><div class="stat-sub">Calibrator: <strong>${this._escHtml(calStatus)}</strong></div></div>
          <div class="stat-tile" data-tip="Every additional live sensor mapped in GridIQ Options replaces a model assumption and improves daily prediction accuracy."><div class="stat-label">PREDICTION FIDELITY</div><div class="stat-val cyan">${this._escHtml(fidelity.level)} (${Number(fidelity.active_count)}/${Number(fidelity.total_count)})</div><div class="stat-sub">${this._escHtml(shortAdapter)}</div></div>
        </div>

        <div class="fidelity-strip" style="margin-bottom:14px;">
          ${sensorBadges.map((b) => {
            const on = Boolean(fidelity[b.key]);
            return `<span class="fid-pill ${on ? 'fid-on' : 'fid-off'}" data-tip="${this._escHtml(b.tip)}">${on ? '●' : '○'} ${this._escHtml(b.label)}</span>`;
          }).join('')}
        </div>

        <div class="sec-head">Building Physics & Solar Gain Calibrator</div>
        <div class="sliders-grid-3">
          ${this._st('design_htc') ? `<div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Design Heat Loss (HTC)</span><span class="slider-val purple" data-fmt="raw">${designHtc.toFixed(0)} W/K</span></div><input type="range" min="100" max="800" step="10" value="${designHtc}" data-slider="design_htc" /></div>` : ''}
          <div class="toggle-card ${solarCalArmed ? 'on-green' : ''}" data-toggle="solar_cal_armed" data-tip="Passively calibrates solar heat gain (Gamma) on sunny days using indoor temperature rise — works even in Autonomous / Monitor-Only mode."><div><div class="ctrl-title">Solar Gain Calibrator</div><div class="ctrl-sub">${solarCalArmed ? 'Armed (Hourly · Passive)' : 'Disarmed'}</div></div><div class="switch ${solarCalArmed ? 'checked' : ''}"></div></div>
          <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Solar Lag Filter (Alpha)</span><span class="slider-val teal" data-fmt="eff2">${calAlpha.toFixed(2)}</span></div><input type="range" min="0.05" max="1.0" step="0.05" value="${calAlpha}" data-slider="solar_cal_alpha" /></div>
        </div>

        <div class="sec-head">Active Commissioning Tests</div>
        <div class="actions-row-5">
          ${calActions.map((a) => (
            a.enabled
              ? `<button class="act-btn" data-btn-key="${this._escHtml(a.btnKey)}" data-svc="${this._escHtml(a.svc)}" data-label="${this._escHtml(a.label)}" data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`
              : `<button class="act-btn act-btn-disabled" disabled data-tip="${this._escHtml(a.tip)}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${this._escHtml(a.label)}</span></button>`
          )).join('')}
        </div>

        <div class="sec-head">Recent Calibration Runs</div>
        ${
          tauRuns.length || solarRuns.length
            ? `<div class="ctrl-grid-3">
                 ${tauRuns.length ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Decay Date</th><th>Dur</th><th>In ΔT</th><th>Out</th><th>Tau</th></tr></thead><tbody>${tauRuns.map((r) => `<tr><td class="mono">${this._escHtml(r.date || '—')}</td><td>${this._escHtml(r.duration_hrs ?? '—')}h</td><td>${this._escHtml(r.start_in ?? '—')}→${this._escHtml(r.end_in ?? '—')}°</td><td>${this._escHtml(r.avg_out ?? '—')}°</td><td><strong>${this._escHtml(r.tau ?? '—')}h</strong></td></tr>`).join('')}</tbody></table></div>` : ''}
                 ${solarRuns.length ? `<div class="table-wrap"><table class="agenda-table"><thead><tr><th>Solar Date</th><th>PV</th><th>Gain</th><th>Gamma</th></tr></thead><tbody>${solarRuns.map((r) => `<tr><td class="mono">${this._escHtml(r.date || '')} ${this._escHtml(r.time || '')}</td><td>${this._escHtml(r.actual_pv_kw ?? '—')}kW</td><td>${this._escHtml(r.calculated_solar_gain_w ?? '—')}W</td><td><strong>${this._escHtml(r.measured_gamma ?? '—')}</strong></td></tr>`).join('')}</tbody></table></div>` : ''}
               </div>`
            : `<div class="chart-card"><div class="empty-row">No calibration runs recorded yet. Arm the Solar Gain Calibrator (works passively with an indoor temp sensor) or run an overnight Decay Test to identify building physics automatically.</div></div>`
        }
      `;
    }

    _thermalStyles() {
      return `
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
          color: #FF8A80 !important;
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
          color: #69F0AE;
        }
        .fid-off {
          background: rgba(255, 255, 255, 0.04);
          border: 1px solid rgba(255, 255, 255, 0.10);
          color: rgba(255, 255, 255, 0.46);
        }
        .act-btn-disabled {
          opacity: 0.38;
          cursor: not-allowed;
        }
        .act-btn-disabled:hover {
          transform: none !important;
          background: rgba(255, 255, 255, 0.04) !important;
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
                <button class="tab-btn" data-thermal-sub="tuning">Tuning</button>
                <button class="tab-btn" data-thermal-sub="calibration">Calibration</button>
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

      let html = '';
      if (this._thermalSubTab === 'overview') html = this._renderOverviewTab();
      else if (this._thermalSubTab === 'tuning') html = this._renderTuningTab();
      else html = this._renderCalibrationTab();

      bodyEl.innerHTML = `${this._renderAdapterWarningBanner('thermal')}${html}`;
      this._bindCommonEvents(bodyEl);
    }
  }

  if (!customElements.get('gridiq-thermal-card')) {
    customElements.define('gridiq-thermal-card', GridIQThermalCard);
  }
}
