/**
 * GridIQ EV Charging Controller Card (v1-adapters / Supplier-Agnostic)
 * Exported as registerEvCard(shared) for custom_components/gridiq/frontend/gridiq-card.js
 */

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmtNum(val, decimals = 1, fallback = '—') {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return fallback;
  }
  return Number(val).toFixed(decimals);
}

function fmtSlotTime(isoStr) {
  if (!isoStr) return '';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

function humanizeBackend(backendId) {
  const map = {
    victron_gx: 'Victron EVCS',
    generic_ha: 'Generic HA Charger',
    advisory: 'Monitor Only',
  };
  return map[backendId] || backendId || 'EV Charger';
}

function humanizeVehicleControl(ctrl) {
  if (ctrl === 'octopus_iog') return 'Supplier Smart';
  if (ctrl === 'gridiq_smart') return 'GridIQ Smart';
  return ctrl || 'Smart';
}

export function registerEvCard(shared = {}) {
  if (customElements.get('gridiq-ev-card')) {
    return;
  }

  class GridIQEvCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: 'open' });
      this._config = {};
      this._hass = null;
      this._dragging = false;
      this._lastSig = '';
    }

    static getStubConfig() {
      return {
        title: 'GridIQ EV Charging',
      };
    }

    setConfig(config) {
      this._config = { ...(config || {}) };
      this._lastSig = '';
      if (this._hass) {
        this._render();
      }
    }

    getCardSize() {
      return 6;
    }

    set hass(hass) {
      this._hass = hass;
      if (this._dragging) {
        return;
      }
      const sig = this._computeRenderSignature();
      if (sig !== this._lastSig) {
        this._lastSig = sig;
        this._render();
      }
    }

    _findEntity(domain, explicitKey, patterns) {
      const states = this._hass?.states;
      if (!states) return null;

      const explicit = this._config?.entities?.[explicitKey] || this._config?.[explicitKey];
      if (explicit && states[explicit]) {
        return explicit;
      }

      const prefix = `${domain}.`;
      const keys = Object.keys(states).filter((k) => k.startsWith(prefix));
      for (const re of patterns) {
        const match = keys.find((k) => re.test(k));
        if (match) return match;
      }
      return null;
    }

    _findEvStatusEntity() {
      const states = this._hass?.states;
      if (!states) return null;

      const explicit = this._config?.entity || this._config?.entities?.ev_status;
      if (explicit && states[explicit]) {
        return explicit;
      }

      // 1. Prefer sensor carrying GridIQ EV attributes
      for (const [eid, st] of Object.entries(states)) {
        if (!eid.startsWith('sensor.')) continue;
        const attrs = st?.attributes || {};
        if ('charger_connected' in attrs && 'ev_backend' in attrs) {
          return eid;
        }
      }

      // 2. Fallback to naming convention
      return this._findEntity('sensor', 'ev_status', [
        /^sensor\.gridiq.*_ev_status$/,
        /^sensor\.gridiq.*_ev_charging_status$/,
      ]);
    }

    _resolveEntities() {
      return {
        status: this._findEvStatusEntity(),
        automation: this._findEntity('switch', 'ev_automation', [
          /^switch\.gridiq.*_ev_automation_enable$/,
          /^switch\.gridiq.*_ev_automation$/,
        ]),
        displayLock: this._findEntity('switch', 'ev_display_control', [
          /^switch\.gridiq.*_evcs_display_control$/,
          /^switch\.gridiq.*_ev_display_control$/,
        ]),
        allowSolar: this._findEntity('switch', 'ev_allow_solar', [
          /^switch\.gridiq.*_ev_allow_solar/,
          /^switch\.gridiq.*_ev_allow_iog_solar/,
        ]),
        mode: this._findEntity('select', 'ev_mode', [
          /^select\.gridiq.*_ev_mode$/,
          /^select\.gridiq.*_ev_charge_mode$/,
        ]),
        override: this._findEntity('select', 'ev_vehicle_override', [
          /^select\.gridiq.*_ev_vehicle_override$/,
          /^select\.gridiq.*_vehicle_override$/,
        ]),
        boostAmps: this._findEntity('number', 'ev_boost_amps', [
          /^number\.gridiq.*_ev_boost_amps$/,
          /^number\.gridiq.*_boost_amps$/,
        ]),
        solarBuffer: this._findEntity('number', 'ev_solar_buffer_soc', [
          /^number\.gridiq.*_ev_solar_buffer/,
          /^number\.gridiq.*_solar_buffer/,
        ]),
        phaseLimit: this._findEntity('number', 'ev_phase_limit_kw', [
          /^number\.gridiq.*_ev_phase_limit/,
        ]),
        ev1Target: this._findEntity('number', 'ev1_target_soc', [
          /^number\.gridiq.*_ev1_target_soc$/,
          /^number\.gridiq.*_vehicle_1_target/,
        ]),
        ev2Target: this._findEntity('number', 'ev2_target_soc', [
          /^number\.gridiq.*_ev2_target_soc$/,
          /^number\.gridiq.*_vehicle_2_target/,
        ]),
        refreshBtn: this._findEntity('button', 'ev_refresh', [
          /^button\.gridiq.*_refresh_ev/,
          /^button\.gridiq.*_ev_refresh/,
          /^button\.gridiq.*_refresh_vehicles/,
        ]),
      };
    }

    _computeRenderSignature() {
      const ents = this._resolveEntities();
      const parts = [];
      for (const [k, eid] of Object.entries(ents)) {
        if (!eid) continue;
        const st = this._hass?.states?.[eid];
        if (!st) continue;
        parts.push(`${k}:${st.state}:${st.last_updated}`);
      }
      return parts.join('|');
    }

    _callService(domain, service, data) {
      if (!this._hass) return;
      this._hass.callService(domain, service, data);
    }

    _getStateObj(eid) {
      return eid ? this._hass?.states?.[eid] || null : null;
    }

    _statusTone(statusText, attrs) {
      const low = String(statusText || '').toLowerCase();
      if (attrs.ev_automation_enabled === false || low.includes('paused')) return 'warn';
      if (low.includes('fault') || low.includes('cap reached') || attrs.throttled_by_phase_guard) {
        return 'danger';
      }
      if (attrs.charger_charging || low.includes('charging') || low.includes('active')) {
        return 'good';
      }
      if (attrs.charger_connected || attrs.smart_slot_passive_mode) {
        return 'info';
      }
      return 'neutral';
    }

    _render() {
      if (!this.shadowRoot || !this._hass) return;

      const ents = this._resolveEntities();
      const statusSt = this._getStateObj(ents.status);
      const attrs = statusSt?.attributes || {};
      const statusText = statusSt?.state || 'Unavailable';

      const autoSt = this._getStateObj(ents.automation);
      const dispSt = this._getStateObj(ents.displayLock);
      const solarSwSt = this._getStateObj(ents.allowSolar);
      const modeSt = this._getStateObj(ents.mode);
      const overrideSt = this._getStateObj(ents.override);
      const boostSt = this._getStateObj(ents.boostAmps);
      const bufSt = this._getStateObj(ents.solarBuffer);
      const phaseLimSt = this._getStateObj(ents.phaseLimit);
      const ev1TargetSt = this._getStateObj(ents.ev1Target);
      const ev2TargetSt = this._getStateObj(ents.ev2Target);

      const caps = attrs.charger_capabilities || {};
      const supportsDisplayLock = Boolean(caps.supports_display_lock && dispSt);
      const supportsCurrentMod = caps.supports_current_modulation !== false;
      const isAdvisory = attrs.ev_backend === 'advisory';

      const autoOn = autoSt ? autoSt.state === 'on' : attrs.ev_automation_enabled !== false;
      const dispEnabled = dispSt
        ? dispSt.state === 'on'
        : attrs.display_control_enabled !== false;
      const allowSolarOn = solarSwSt ? solarSwSt.state === 'on' : true;

      const powerKw = Number(attrs.ev_power_kw ?? 0);
      const targetAmps = Number(attrs.target_amps ?? 0);
      const actualAmps = attrs.actual_current_limit_a;
      const sessionKwh = Number(attrs.session_kwh ?? 0);
      const sessionSolarPct = Number(attrs.session_solar_pct ?? 0);
      const sessionCost = Number(attrs.session_cost_gbp ?? 0);

      const maxPhaseKw = Number(attrs.max_phase_load_kw ?? 0);
      const phaseLimitKw = Number(attrs.phase_limit_kw ?? 11.0);
      const phasePct = Math.min(100, Math.max(0, (maxPhaseKw / Math.max(1, phaseLimitKw)) * 100));

      const smartSlotActive = Boolean(attrs.smart_slot_active ?? attrs.iog_active);
      const passiveMode = Boolean(attrs.smart_slot_passive_mode);
      const wholeHouseSlot = attrs.smart_slot_whole_house !== false;
      const usedHours = Number(attrs.iog_used_hours ?? 0);
      const capHours = Number(attrs.iog_cap_hours ?? 0);
      const hasCap = capHours > 0;
      const capPct = hasCap ? Math.min(100, (usedHours / capHours) * 100) : 0;

      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const anyRefreshable = Boolean(ents.refreshBtn && vehicles.some((v) => v.has_refresh));
      const planned = Array.isArray(attrs.planned_dispatches) ? attrs.planned_dispatches : [];

      const tone = this._statusTone(statusText, attrs);
      const title = this._config.title || 'GridIQ EV Charging';
      const backendLabel = humanizeBackend(attrs.ev_backend);
      const wiringLabel = attrs.wiring_position === 'ac_in' ? 'AC-In' : 'AC-Out';
      const phasesLabel = attrs.ev_phases === 1 ? '1-Phase' : '3-Phase';

      const detectedName = attrs.detected_vehicle_name || 'Disconnected';
      const detectedInferred = Boolean(attrs.detected_vehicle_inferred);
      const detectedRawPlug = attrs.detected_vehicle_raw_plug_state;

      const modeOptions = modeSt?.attributes?.options || ['Auto', 'Solar Excess', 'Boost Now', 'Hold / Stop'];
      const currentMode = modeSt?.state || attrs.ev_mode || 'Auto';
      const overrideOptions = overrideSt?.attributes?.options || [
        'Auto-Detect',
        ...vehicles.map((v) => v.name),
        'Guest',
      ];
      const currentOverride = overrideSt?.state || 'Auto-Detect';

      const phasePowers = attrs.ev_phase_powers_kw || {};
      const phaseOrder = Object.keys(phasePowers);

      const extraBaseCss = typeof shared?.baseStyles === 'string' ? shared.baseStyles : '';

      this.shadowRoot.innerHTML = `
        <style>
          ${extraBaseCss}
          :host {
            display: block;
          }
          ha-card {
            padding: 16px;
            border-radius: var(--ha-card-border-radius, 14px);
            background: var(--ha-card-background, var(--card-background-color, #1c1f26));
            color: var(--primary-text-color, #e6edf3);
            box-sizing: border-box;
          }
          .header {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 12px;
            margin-bottom: 12px;
          }
          .title-wrap {
            min-width: 0;
          }
          .title {
            font-size: 1.08rem;
            font-weight: 700;
            letter-spacing: -0.01em;
            line-height: 1.25;
          }
          .sub {
            margin-top: 3px;
            font-size: 0.78rem;
            color: var(--secondary-text-color, #9aa4b2);
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            align-items: center;
          }
          .chip {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            padding: 2px 8px;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 600;
            background: rgba(128, 128, 128, 0.16);
            color: var(--primary-text-color);
          }
          .pill {
            padding: 4px 10px;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 700;
            white-space: nowrap;
            border: 1px solid transparent;
          }
          .pill.good {
            background: rgba(46, 160, 67, 0.18);
            color: #3fb950;
            border-color: rgba(63, 185, 80, 0.35);
          }
          .pill.info {
            background: rgba(56, 139, 253, 0.18);
            color: #58a6ff;
            border-color: rgba(88, 166, 255, 0.35);
          }
          .pill.warn {
            background: rgba(210, 153, 34, 0.18);
            color: #d29922;
            border-color: rgba(210, 153, 34, 0.35);
          }
          .pill.danger {
            background: rgba(248, 81, 73, 0.18);
            color: #f85149;
            border-color: rgba(248, 81, 73, 0.35);
          }
          .pill.neutral {
            background: rgba(128, 128, 128, 0.16);
            color: var(--secondary-text-color);
          }
          .reason-box {
            padding: 10px 12px;
            border-radius: 10px;
            background: rgba(128, 128, 128, 0.1);
            border-left: 3px solid var(--primary-color, #58a6ff);
            font-size: 0.82rem;
            line-height: 1.4;
            margin-bottom: 14px;
          }
          .reason-box.warn { border-left-color: #d29922; }
          .reason-box.good { border-left-color: #3fb950; }
          .reason-box.danger { border-left-color: #f85149; }
          .metrics {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 8px;
            margin-bottom: 14px;
          }
          @media (max-width: 560px) {
            .metrics {
              grid-template-columns: repeat(2, minmax(0, 1fr));
            }
          }
          .metric {
            padding: 10px;
            border-radius: 10px;
            background: rgba(128, 128, 128, 0.08);
          }
          .metric-label {
            font-size: 0.7rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: var(--secondary-text-color);
          }
          .metric-val {
            margin-top: 3px;
            font-size: 1.02rem;
            font-weight: 700;
          }
          .metric-sub {
            margin-top: 2px;
            font-size: 0.72rem;
            color: var(--secondary-text-color);
          }
          .section {
            margin-top: 12px;
            padding-top: 12px;
            border-top: 1px solid var(--divider-color, rgba(128, 128, 128, 0.2));
          }
          .section-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 8px;
            font-size: 0.8rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: var(--secondary-text-color);
          }
          .bar-track {
            height: 8px;
            border-radius: 999px;
            background: rgba(128, 128, 128, 0.2);
            overflow: hidden;
          }
          .bar-fill {
            height: 100%;
            border-radius: 999px;
            background: var(--primary-color, #58a6ff);
            transition: width 0.25s ease;
          }
          .bar-fill.warn { background: #d29922; }
          .bar-fill.danger { background: #f85149; }
          .bar-fill.good { background: #3fb950; }
          .phase-row {
            display: flex;
            gap: 8px;
            margin-top: 6px;
            font-size: 0.75rem;
            color: var(--secondary-text-color);
            flex-wrap: wrap;
          }
          .vehicles-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
            gap: 10px;
          }
          .veh-card {
            padding: 10px 12px;
            border-radius: 10px;
            background: rgba(128, 128, 128, 0.08);
            border: 1px solid transparent;
          }
          .veh-card.active {
            border-color: rgba(88, 166, 255, 0.55);
            background: rgba(56, 139, 253, 0.1);
          }
          .veh-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
            margin-bottom: 6px;
          }
          .veh-name {
            font-weight: 700;
            font-size: 0.9rem;
          }
          .veh-badges {
            display: flex;
            flex-wrap: wrap;
            gap: 5px;
            margin-bottom: 8px;
          }
          .controls-row {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 10px;
          }
          .btn {
            cursor: pointer;
            border: 1px solid var(--divider-color, rgba(128, 128, 128, 0.3));
            background: rgba(128, 128, 128, 0.1);
            color: var(--primary-text-color);
            padding: 7px 11px;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 600;
          }
          .btn.on {
            background: rgba(46, 160, 67, 0.2);
            border-color: rgba(63, 185, 80, 0.5);
            color: #3fb950;
          }
          .btn.off-danger {
            background: rgba(248, 81, 73, 0.18);
            border-color: rgba(248, 81, 73, 0.45);
            color: #f85149;
          }
          .btn.active-mode {
            background: var(--primary-color, #58a6ff);
            border-color: var(--primary-color, #58a6ff);
            color: #ffffff;
          }
          .select-row {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
            gap: 10px;
            margin-bottom: 10px;
          }
          .field label {
            display: block;
            font-size: 0.73rem;
            color: var(--secondary-text-color);
            margin-bottom: 4px;
          }
          select {
            width: 100%;
            padding: 7px 9px;
            border-radius: 8px;
            border: 1px solid var(--divider-color, rgba(128, 128, 128, 0.35));
            background: var(--card-background-color, #1c1f26);
            color: var(--primary-text-color);
            font-size: 0.82rem;
          }
          .sliders {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
            gap: 10px;
          }
          .slider-box {
            padding: 8px 10px;
            border-radius: 8px;
            background: rgba(128, 128, 128, 0.07);
          }
          .slider-top {
            display: flex;
            justify-content: space-between;
            font-size: 0.75rem;
            margin-bottom: 4px;
          }
          input[type="range"] {
            width: 100%;
            accent-color: var(--primary-color, #58a6ff);
          }
          .slots-list {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 6px;
          }
          .slot-pill {
            font-size: 0.74rem;
            padding: 3px 8px;
            border-radius: 6px;
            background: rgba(56, 139, 253, 0.14);
            color: #58a6ff;
            font-weight: 600;
          }
          .empty {
            font-size: 0.82rem;
            color: var(--secondary-text-color);
          }
        </style>

        <ha-card>
          <div class="header">
            <div class="title-wrap">
              <div class="title">${escapeHtml(title)}</div>
              <div class="sub">
                <span class="chip">${escapeHtml(backendLabel)}</span>
                <span class="chip">${escapeHtml(wiringLabel)} · ${escapeHtml(phasesLabel)}</span>
                ${
                  passiveMode
                    ? `<span class="chip">Passive Wallbox${wholeHouseSlot ? ' · Whole-Home' : ' · EV-Only'}</span>`
                    : smartSlotActive
                      ? `<span class="chip">Smart Slot Active</span>`
                      : ''
                }
                ${
                  supportsDisplayLock
                    ? `<span class="chip">${dispEnabled ? 'Display Unlocked' : 'Display Locked'}</span>`
                    : ''
                }
              </div>
            </div>
            <div class="pill ${tone}">${escapeHtml(statusText)}</div>
          </div>

          <div class="reason-box ${tone}">
            ${escapeHtml(attrs.reason || 'Waiting for EV controller telemetry.')}
          </div>

          <div class="metrics">
            <div class="metric">
              <div class="metric-label">Live Power</div>
              <div class="metric-val">${fmtNum(powerKw, 2)} kW</div>
              <div class="metric-sub">
                ${
                  targetAmps > 0
                    ? `Target ${targetAmps}A${actualAmps != null ? ` · Set ${fmtNum(actualAmps, 0)}A` : ''}`
                    : escapeHtml(attrs.charger_raw_status || 'Idle')
                }
              </div>
            </div>
            <div class="metric">
              <div class="metric-label">Active Vehicle</div>
              <div class="metric-val">${escapeHtml(detectedName)}</div>
              <div class="metric-sub">
                ${
                  attrs.vehicle_soc_pct != null
                    ? `${fmtNum(attrs.vehicle_soc_pct, 0)}% / ${fmtNum(attrs.vehicle_target_soc_pct, 0)}%`
                    : detectedInferred
                      ? 'Inferred (sole home EV)'
                      : escapeHtml(detectedRawPlug || 'Standby')
                }
              </div>
            </div>
            <div class="metric">
              <div class="metric-label">Session Energy</div>
              <div class="metric-val">${fmtNum(sessionKwh, 2)} kWh</div>
              <div class="metric-sub">${fmtNum(sessionSolarPct, 0)}% solar · £${fmtNum(sessionCost, 2)}</div>
            </div>
            <div class="metric">
              <div class="metric-label">Tariff Economics</div>
              <div class="metric-val">${attrs.solar_profitable ? 'Solar Favoured' : 'Export Favoured'}</div>
              <div class="metric-sub">
                Exp ${fmtNum(attrs.current_export_rate_p, 1)}p vs Off-Pk ${fmtNum(attrs.offpeak_buy_rate_p, 1)}p
              </div>
            </div>
          </div>

          <!-- 3-Phase Load Headroom -->
          <div class="section">
            <div class="section-head">
              <span>Phase Headroom Guard</span>
              <span>${fmtNum(maxPhaseKw, 2)} / ${fmtNum(phaseLimitKw, 1)} kW</span>
            </div>
            <div class="bar-track">
              <div
                class="bar-fill ${phasePct >= 95 ? 'danger' : phasePct >= 80 ? 'warn' : 'good'}"
                style="width: ${phasePct}%"
              ></div>
            </div>
            ${
              phaseOrder.length
                ? `<div class="phase-row">${phaseOrder
                    .map((ph) => `<span>EV ${escapeHtml(ph)}: <b>${fmtNum(phasePowers[ph], 2)} kW</b></span>`)
                    .join('')}</div>`
                : ''
            }
          </div>

          ${
            hasCap || planned.length > 0
              ? `
            <div class="section">
              <div class="section-head">
                <span>Supplier Smart Slots</span>
                <span>${hasCap ? `${fmtNum(usedHours, 1)} / ${fmtNum(capHours, 1)} h used` : 'Unlimited cap'}</span>
              </div>
              ${
                hasCap
                  ? `<div class="bar-track">
                      <div class="bar-fill ${attrs.iog_cap_reached ? 'danger' : ''}" style="width: ${capPct}%"></div>
                    </div>`
                  : ''
              }
              ${
                planned.length > 0
                  ? `<div class="slots-list">
                      ${planned
                        .slice(0, 6)
                        .map(
                          (slot) =>
                            `<span class="slot-pill">${escapeHtml(fmtSlotTime(slot.start))}–${escapeHtml(fmtSlotTime(slot.end))}</span>`
                        )
                        .join('')}
                    </div>`
                  : ''
              }
            </div>
          `
              : ''
          }

          <!-- Configured Vehicles -->
          ${
            vehicles.length > 0
              ? `
            <div class="section">
              <div class="section-head">
                <span>Vehicles</span>
                ${
                  anyRefreshable
                    ? `<button class="btn" data-action="refresh">${
                        attrs.refresh_in_progress ? 'Refreshing…' : 'Refresh Vehicles'
                      }</button>`
                    : ''
                }
              </div>
              <div class="vehicles-grid">
                ${vehicles
                  .map((v, idx) => {
                    const isActive = attrs.detected_vehicle_id === v.id;
                    const targetEnt = idx === 0 ? ents.ev1Target : ents.ev2Target;
                    const targetSt = idx === 0 ? ev1TargetSt : ev2TargetSt;
                    const targetVal = targetSt ? Number(targetSt.state) : Number(v.target_soc_pct ?? 80);
                    const plugLabel =
                      v.plugged_in === true
                        ? 'Plugged In'
                        : v.plugged_in === false
                          ? 'Unplugged'
                          : v.raw_plug_state
                            ? `State: ${v.raw_plug_state}`
                            : 'Plug Unknown';
                    const homeLabel =
                      v.home === true ? 'Home' : v.home === false ? 'Away' : 'Location Unknown';

                    return `
                      <div class="veh-card ${isActive ? 'active' : ''}">
                        <div class="veh-top">
                          <div class="veh-name">${escapeHtml(v.name)}</div>
                          <div class="chip">${v.soc_pct != null ? `${fmtNum(v.soc_pct, 0)}%` : 'SoC —'}</div>
                        </div>
                        <div class="veh-badges">
                          <span class="chip">${escapeHtml(humanizeVehicleControl(v.control))}</span>
                          <span class="chip">${escapeHtml(plugLabel)}</span>
                          <span class="chip">${escapeHtml(homeLabel)}</span>
                          ${v.stale_away_veto ? `<span class="chip">Geofence Veto</span>` : ''}
                        </div>
                        ${
                          targetEnt && targetSt
                            ? `
                          <div class="slider-top">
                            <span>Target SoC</span>
                            <b data-val-for="${escapeHtml(targetEnt)}">${fmtNum(targetVal, 0)}%</b>
                          </div>
                          <input
                            type="range"
                            min="${targetSt.attributes?.min ?? 40}"
                            max="${targetSt.attributes?.max ?? 100}"
                            step="${targetSt.attributes?.step ?? 5}"
                            value="${targetVal}"
                            data-number-entity="${escapeHtml(targetEnt)}"
                            data-unit="%"
                          />
                        `
                            : ''
                        }
                      </div>
                    `;
                  })
                  .join('')}
              </div>
            </div>
          `
              : ''
          }

          <!-- Interactive Controls -->
          ${
            !isAdvisory
              ? `
            <div class="section">
              <div class="section-head"><span>Controls</span></div>
              <div class="controls-row">
                ${
                  ents.automation
                    ? `<button class="btn ${autoOn ? 'on' : 'off-danger'}" data-toggle="${escapeHtml(ents.automation)}">
                        EV Automation: ${autoOn ? 'ON' : 'PAUSED'}
                      </button>`
                    : ''
                }
                ${
                  supportsDisplayLock
                    ? `<button class="btn ${dispEnabled ? 'on' : ''}" data-toggle="${escapeHtml(ents.displayLock)}">
                        Charger Display: ${dispEnabled ? 'Unlocked' : 'Locked'}
                      </button>`
                    : ''
                }
                ${
                  ents.allowSolar
                    ? `<button class="btn ${allowSolarOn ? 'on' : ''}" data-toggle="${escapeHtml(ents.allowSolar)}">
                        Solar on Smart-Tariff EV: ${allowSolarOn ? 'ON' : 'OFF'}
                      </button>`
                    : ''
                }
              </div>

              ${
                ents.mode
                  ? `<div class="controls-row">
                      ${modeOptions
                        .map(
                          (opt) => `
                            <button
                              class="btn ${opt === currentMode ? 'active-mode' : ''}"
                              data-select-entity="${escapeHtml(ents.mode)}"
                              data-select-option="${escapeHtml(opt)}"
                            >${escapeHtml(opt)}</button>
                          `
                        )
                        .join('')}
                    </div>`
                  : ''
              }

              ${
                ents.override
                  ? `<div class="select-row">
                      <div class="field">
                        <label>Vehicle Override</label>
                        <select data-select-dropdown="${escapeHtml(ents.override)}">
                          ${overrideOptions
                            .map(
                              (opt) =>
                                `<option value="${escapeHtml(opt)}" ${opt === currentOverride ? 'selected' : ''}>${escapeHtml(opt)}</option>`
                            )
                            .join('')}
                        </select>
                      </div>
                    </div>`
                  : ''
              }

              <div class="sliders">
                ${
                  supportsCurrentMod && ents.boostAmps && boostSt
                    ? `
                      <div class="slider-box">
                        <div class="slider-top">
                          <span>Boost Current</span>
                          <b data-val-for="${escapeHtml(ents.boostAmps)}">${fmtNum(boostSt.state, 0)} A</b>
                        </div>
                        <input
                          type="range"
                          min="${boostSt.attributes?.min ?? 6}"
                          max="${boostSt.attributes?.max ?? 32}"
                          step="${boostSt.attributes?.step ?? 1}"
                          value="${Number(boostSt.state || 16)}"
                          data-number-entity="${escapeHtml(ents.boostAmps)}"
                          data-unit=" A"
                        />
                      </div>
                    `
                    : ''
                }
                ${
                  ents.solarBuffer && bufSt
                    ? `
                      <div class="slider-box">
                        <div class="slider-top">
                          <span>House Battery Solar Buffer</span>
                          <b data-val-for="${escapeHtml(ents.solarBuffer)}">${fmtNum(bufSt.state, 0)}%</b>
                        </div>
                        <input
                          type="range"
                          min="${bufSt.attributes?.min ?? 50}"
                          max="${bufSt.attributes?.max ?? 100}"
                          step="${bufSt.attributes?.step ?? 5}"
                          value="${Number(bufSt.state || 90)}"
                          data-number-entity="${escapeHtml(ents.solarBuffer)}"
                          data-unit="%"
                        />
                      </div>
                    `
                    : ''
                }
                ${
                  ents.phaseLimit && phaseLimSt
                    ? `
                      <div class="slider-box">
                        <div class="slider-top">
                          <span>Per-Phase Load Limit</span>
                          <b data-val-for="${escapeHtml(ents.phaseLimit)}">${fmtNum(phaseLimSt.state, 1)} kW</b>
                        </div>
                        <input
                          type="range"
                          min="${phaseLimSt.attributes?.min ?? 3}"
                          max="${phaseLimSt.attributes?.max ?? 22}"
                          step="${phaseLimSt.attributes?.step ?? 0.5}"
                          value="${Number(phaseLimSt.state || 11)}"
                          data-number-entity="${escapeHtml(ents.phaseLimit)}"
                          data-unit=" kW"
                        />
                      </div>
                    `
                    : ''
                }
              </div>
            </div>
          `
              : ''
          }
        </ha-card>
      `;

      this._bindEvents(ents);
    }

    _bindEvents(ents) {
      const root = this.shadowRoot;
      if (!root) return;

      root.querySelectorAll('[data-toggle]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const eid = btn.getAttribute('data-toggle');
          if (!eid) return;
          this._callService('switch', 'toggle', { entity_id: eid });
        });
      });

      root.querySelectorAll('[data-select-entity]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const eid = btn.getAttribute('data-select-entity');
          const opt = btn.getAttribute('data-select-option');
          if (!eid || !opt) return;
          this._callService('select', 'select_option', { entity_id: eid, option: opt });
        });
      });

      root.querySelectorAll('[data-select-dropdown]').forEach((sel) => {
        sel.addEventListener('change', (ev) => {
          const eid = sel.getAttribute('data-select-dropdown');
          const opt = ev.target?.value;
          if (!eid || !opt) return;
          this._callService('select', 'select_option', { entity_id: eid, option: opt });
        });
      });

      root.querySelectorAll('[data-action="refresh"]').forEach((btn) => {
        btn.addEventListener('click', () => {
          if (!ents.refreshBtn) return;
          this._callService('button', 'press', { entity_id: ents.refreshBtn });
        });
      });

      root.querySelectorAll('input[data-number-entity]').forEach((slider) => {
        const eid = slider.getAttribute('data-number-entity');
        const unit = slider.getAttribute('data-unit') || '';
        const labelEl = root.querySelector(`[data-val-for="${CSS.escape(eid)}"]`);

        slider.addEventListener('input', () => {
          this._dragging = true;
          if (labelEl) {
            labelEl.textContent = `${slider.value}${unit}`;
          }
        });

        slider.addEventListener('change', () => {
          this._dragging = false;
          if (!eid) return;
          this._callService('number', 'set_value', {
            entity_id: eid,
            value: Number(slider.value),
          });
        });
      });
    }
  }

  customElements.define('gridiq-ev-card', GridIQEvCard);
}
