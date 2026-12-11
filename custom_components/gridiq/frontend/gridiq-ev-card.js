/**
 * GridIQ EV Charging Controller Card (custom:gridiq-ev-card)
 * Multi-vehicle EV dashboard: live charger telemetry, continuous vehicle detection,
 * geofence away veto, plug-in wake/refresh triggers, supplier smart-slot tracker &
 * dispatch timeline, battery-buffered solar excess, configurable Boost Now rate,
 * 3-phase overload guard, and optional touchscreen Display Lock.
 */

const EV_WATCHED_KEYS = [
  'ev_status_sensor',
  'ev_detected_vehicle',
  'ev_session_cost',
  'ev_iog_smart_hours',
  'ev_power',
  'ev_power_l1',
  'ev_power_l2',
  'ev_power_l3',
  'ev_charger_status',
  'ev_session_energy',
  'ev_charge_switch',
  'ev_current_limit',
  'ev_charger_mode',
  'ev_display_control_sensor',
  'ev_automation_enable',
  'ev_display_control',
  'ev_allow_iog_solar',
  'ev_mode',
  'ev_vehicle_override',
  'ev_boost_amps',
  'ev_solar_buffer_soc',
  'ev_phase_limit_kw',
  'ev1_target_soc',
  'ev2_target_soc',
  'free_energy_cap',
  'battery_soc',
  'pv_power',
  'home_power',
  'phase_l1',
  'phase_l2',
  'phase_l3',
  'intelligent_dispatching',
  'active_import_rate',
  'active_export_rate',
  'offpeak_buy_price',
  'solcast_today',
];

const EV_MODE_TILES = [
  {
    value: 'Auto',
    label: 'Auto',
    tone: 'vm-green',
    tip: 'Fully automated: identifies car, coordinates supplier smart slots, holds peak & charges on profitable solar or off-peak.',
    svg: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 14.93V15h-2v1.93A8 8 0 0 1 4.07 11H6V9H4.07A8 8 0 0 1 11 4.07V6h2V4.07A8 8 0 0 1 19.93 11H18v2h1.93A8 8 0 0 1 13 16.93zM12 8a4 4 0 1 0 4 4 4 4 0 0 0-4-4z"/></svg>',
  },
  {
    value: 'Solar Excess',
    label: 'Solar',
    tone: 'vm-amber',
    tip: 'Charge strictly from excess solar above the house battery buffer, ignoring export profitability.',
    svg: '<svg viewBox="0 0 24 24"><path d="M12 7a5 5 0 1 0 5 5 5 5 0 0 0-5-5zm0-5h-1v3h2V2zm0 17h-1v3h2v-3zM4.22 5.64l-1.41 1.41 2.12 2.12 1.41-1.41zm13.44 13.44l-1.41 1.41 2.12 2.12 1.41-1.41zM2 13h3v-2H2zm17 0h3v-2h-3zM4.93 17.66l-2.12 2.12 1.41 1.41 2.12-2.12zM19.07 6.34l2.12-2.12-1.41-1.41-2.12 2.12z"/></svg>',
  },
  {
    value: 'Boost Now',
    label: 'Boost',
    tone: 'vm-blue',
    tip: 'Charge immediately at your chosen Boost Current slider (house battery covers AC-Out first without forced peak grid import).',
    svg: '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>',
  },
  {
    value: 'Hold / Stop',
    label: 'Hold',
    tone: 'vm-red',
    tip: 'Pause charging immediately and prevent automatic starts until switched back.',
    svg: '<svg viewBox="0 0 24 24"><path d="M6 5h4v14H6zm8 0h4v14h-4z"/></svg>',
  },
];

const WEEKDAY_MAP = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];

function escHtml(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function parseHhmmToMins(str) {
  if (!str) return null;
  const parts = String(str).split(':');
  if (parts.length < 2) return null;
  const h = parseInt(parts[0], 10);
  const m = parseInt(parts[1], 10);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return ((h % 24) * 60) + (m % 60);
}

function fmtHhmm(isoStr) {
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

export function registerEvCard(shared) {
  const { GRIDIQ_DEFAULTS, GridIQBaseElement } = shared;

  class GridIQEvCard extends GridIQBaseElement {
    constructor() {
      super();
      this._activeTab = 'live';
    }

    static getStubConfig() {
      return {
        type: 'custom:gridiq-ev-card',
        title: 'GridIQ EV',
      };
    }

    getCardSize() {
      return 6;
    }

    setConfig(config) {
      this._userYamlEntities = (config && config.entities) ? { ...config.entities } : {};
      this._config = {
        ...GRIDIQ_DEFAULTS,
        title: (config && config.title) || 'GridIQ EV',
        entry_id: config && config.entry_id ? config.entry_id : undefined,
        entities: {
          ...GRIDIQ_DEFAULTS.entities,
          ...this._userYamlEntities,
        },
        rooms: [],
      };
      this._wsLoaded = false;
      this._wsLoading = false;
      this._lastWatchedSig = '';
      if (this._hass) {
        this._fetchIntegrationConfig();
        this._render(true);
      }
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._wsLoaded && !this._wsLoading) {
        this._fetchIntegrationConfig();
      }
      if (this._isSliding || this._isPointerDown || this._isEditingInput()) {
        this._pendingHassRender = true;
        return;
      }
      const sig = this._computeWatchedSignature(EV_WATCHED_KEYS);
      if (sig === this._lastWatchedSig && this._shellKey) return;
      this._lastWatchedSig = sig;
      this._render();
    }

    _evAttrs() {
      const st = this._st('ev_status_sensor');
      return (st && st.attributes) ? st.attributes : {};
    }

    _chargerCaps(attrs) {
      if (attrs && attrs.charger_capabilities && typeof attrs.charger_capabilities === 'object') {
        return attrs.charger_capabilities;
      }
      const backend = (attrs && attrs.ev_backend) || 'victron_gx';
      return {
        supports_current_modulation: backend !== 'advisory',
        supports_display_lock: backend === 'victron_gx',
        min_amps: 6,
        max_amps: 32,
      };
    }

    _supportsDisplayLock(attrs) {
      const caps = this._chargerCaps(attrs);
      if (caps.supports_display_lock !== undefined) {
        return Boolean(caps.supports_display_lock);
      }
      return Boolean(this._resolveEntityId('ev_display_control'));
    }

    _getEvPhases(attrs) {
      if (attrs.ev_phases === 1 || attrs.ev_phases === 3) return attrs.ev_phases;
      const metaPhase = this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.phase_mode;
      return metaPhase === 'single_phase' ? 1 : 3;
    }

    _getWiringLabel(attrs) {
      const pos = attrs.wiring_position || (this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.wiring_position) || 'ac_out';
      return pos === 'ac_in' ? 'AC-In (Grid Side)' : 'AC-Out (Essential)';
    }

    _isDisplayControlEnabled(attrs) {
      if (this._resolveEntityId('ev_display_control')) {
        return this._isOn('ev_display_control');
      }
      if (attrs.display_control_enabled !== undefined && attrs.display_control_enabled !== null) {
        return Boolean(attrs.display_control_enabled);
      }
      return true;
    }

    _renderAlerts(attrs, evAutoOn) {
      const alerts = [];
      const supportsDispLock = this._supportsDisplayLock(attrs);

      if (!evAutoOn) {
        alerts.push(`
          <div class="alert alert-red" data-toggle="ev_automation_enable"
               data-tip="Click to re-enable GridIQ EV automation">
            <span class="alert-dot"></span>
            <div>
              <div class="alert-title">EV Automation Paused — Manual Charger Control Active</div>
              <div class="alert-sub">All GridIQ charger writes halted${supportsDispLock ? ' &amp; Display Control unlocked (Reg 5050)' : ''}. House battery unaffected · Click to resume.</div>
            </div>
          </div>
        `);
      }

      if (attrs.refresh_in_progress) {
        alerts.push(`
          <div class="alert alert-cyan">
            <span class="alert-dot"></span>
            <div>
              <div class="alert-title">Refreshing Vehicle Telemetry…</div>
              <div class="alert-sub">Waking home vehicle(s) and polling fresh plug-in &amp; SoC state from vehicle integrations.</div>
            </div>
          </div>
        `);
      }

      if (attrs.throttled_by_phase_guard) {
        alerts.push(`
          <div class="alert alert-amber" data-tab-jump="fleet">
            <span class="alert-dot"></span>
            <div>
              <div class="alert-title">3-Phase Overload Guard Active</div>
              <div class="alert-sub">Peak phase at ${Number(attrs.max_phase_load_kw || 0).toFixed(1)} kW (limit ${Number(attrs.phase_limit_kw || 11).toFixed(1)} kW) — EV charge current dynamically throttled.</div>
            </div>
          </div>
        `);
      }

      if (attrs.iog_cap_reached && attrs.detected_vehicle_control === 'octopus_iog') {
        const capHrs = Number(attrs.iog_cap_hours || 6);
        alerts.push(`
          <div class="alert alert-amber">
            <span class="alert-dot"></span>
            <div>
              <div class="alert-title">Supplier Smart-Slot Allowance Reached (${capHrs.toFixed(0)}h)</div>
              <div class="alert-sub">${Number(attrs.iog_used_hours || 0).toFixed(1)} / ${capHrs.toFixed(0)} h used in current midday-to-midday window — holding outside off-peak to avoid peak billing.</div>
            </div>
          </div>
        `);
      }

      if (attrs.free_energy_cap_reached) {
        alerts.push(`
          <div class="alert alert-cyan">
            <span class="alert-dot"></span>
            <div>
              <div class="alert-title">Shared Free Energy Cap Reached</div>
              <div class="alert-sub">${Number(attrs.free_energy_session_grid_kwh || 0).toFixed(1)} / ${Number(attrs.free_energy_cap_kwh || 0).toFixed(1)} kWh drawn across house &amp; EV — both chargers stopped.</div>
            </div>
          </div>
        `);
      }

      return alerts.length ? `<div class="alerts-stack">${alerts.join('')}</div>` : '';
    }

    _renderTimelineSvg(attrs) {
      const now = new Date();
      const todayKey = WEEKDAY_MAP[now.getDay()];
      const dayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
      const dayEnd = new Date(dayStart.getTime() + 86400000);
      const nowMin = (now.getHours() * 60) + now.getMinutes();

      const W = 600;
      const H = 96;
      const padL = 16;
      const padR = 16;
      const plotW = W - padL - padR;
      const xOfMin = (m) => padL + (Math.max(0, Math.min(1440, m)) / 1440) * plotW;

      // 1. Off-Peak Windows (blue)
      const opRects = [];
      const windows = (this._wsMeta && Array.isArray(this._wsMeta.offpeak_windows))
        ? this._wsMeta.offpeak_windows
        : [{ start: '23:30', end: '05:30', days: WEEKDAY_MAP }];

      windows.forEach((win) => {
        const days = Array.isArray(win.days) ? win.days : WEEKDAY_MAP;
        if (!days.includes(todayKey)) return;
        const s = parseHhmmToMins(win.start);
        const e = parseHhmmToMins(win.end);
        if (s === null || e === null) return;
        const segs = s < e ? [[s, e]] : [[0, e], [s, 1440]];
        segs.forEach(([a, b]) => {
          const x = xOfMin(a);
          const w = Math.max(2, xOfMin(b) - x);
          opRects.push(`<rect x="${x.toFixed(1)}" y="16" width="${w.toFixed(1)}" height="48" rx="4" fill="rgba(66,165,245,0.22)" stroke="rgba(66,165,245,0.45)" stroke-width="1"/>`);
        });
      });

      // 2. Solar Forecast Strip (amber) from Solcast Today if mapped
      const solarRects = [];
      const solSt = this._st('solcast_today');
      const detailed = (solSt && solSt.attributes && (solSt.attributes.detailedHourly || solSt.attributes.detailedForecast)) || [];
      if (Array.isArray(detailed) && detailed.length) {
        const maxPv = Math.max(4, ...detailed.map((r) => Number(r.pv_estimate || 0)));
        detailed.forEach((row) => {
          const p = Number(row.pv_estimate || 0);
          if (p < 0.8) return;
          const d = new Date(row.period_start);
          if (Number.isNaN(d.getTime()) || d < dayStart || d >= dayEnd) return;
          const startMin = (d.getHours() * 60) + d.getMinutes();
          const durMin = detailed.length > 30 ? 30 : 60;
          const x = xOfMin(startMin);
          const w = Math.max(2, xOfMin(startMin + durMin) - x - 1);
          const barH = Math.max(4, Math.min(26, (p / maxPv) * 26));
          const y = 64 - barH;
          solarRects.push(`<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${barH.toFixed(1)}" rx="2" fill="rgba(255,179,0,0.42)"/>`);
        });
      }

      // 3. Supplier Completed (teal) & Planned Dispatches (emerald)
      const dispRects = [];
      const addDispatchBar = (list, fill, stroke) => {
        if (!Array.isArray(list)) return;
        list.forEach((item) => {
          const sDt = new Date(item.start);
          const eDt = new Date(item.end);
          if (Number.isNaN(sDt.getTime()) || Number.isNaN(eDt.getTime())) return;
          const clampedS = Math.max(dayStart.getTime(), sDt.getTime());
          const clampedE = Math.min(dayEnd.getTime(), eDt.getTime());
          if (clampedE <= clampedS) return;
          const sMin = (clampedS - dayStart.getTime()) / 60000;
          const eMin = (clampedE - dayStart.getTime()) / 60000;
          const x = xOfMin(sMin);
          const w = Math.max(4, xOfMin(eMin) - x);
          dispRects.push(`<rect x="${x.toFixed(1)}" y="21" width="${w.toFixed(1)}" height="18" rx="4" fill="${fill}" stroke="${stroke}" stroke-width="1"/>`);
        });
      };
      addDispatchBar(attrs.completed_dispatches, 'rgba(38,166,154,0.45)', 'rgba(128,203,196,0.85)');
      addDispatchBar(attrs.planned_dispatches, 'rgba(0,230,118,0.42)', 'rgba(105,240,174,0.9)');

      // 4. Hour ticks & Now marker
      const ticks = [0, 4, 8, 12, 16, 20, 24].map((h) => {
        const x = xOfMin(h * 60);
        const anchor = h === 0 ? 'start' : (h === 24 ? 'end' : 'middle');
        return `
          <line x1="${x.toFixed(1)}" y1="64" x2="${x.toFixed(1)}" y2="69" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
          <text x="${x.toFixed(1)}" y="83" text-anchor="${anchor}" fill="rgba(255,255,255,0.55)" font-size="10" font-weight="600">${String(h).padStart(2, '0')}:00</text>
        `;
      }).join('');

      const nowX = xOfMin(nowMin);
      const nowMarker = `
        <line x1="${nowX.toFixed(1)}" y1="12" x2="${nowX.toFixed(1)}" y2="67" stroke="#FFD600" stroke-width="1.8" stroke-dasharray="3,2"/>
        <circle cx="${nowX.toFixed(1)}" cy="12" r="3" fill="#FFD600"/>
      `;

      // Upcoming supplier smart slot chips
      const upcoming = (Array.isArray(attrs.planned_dispatches) ? attrs.planned_dispatches : []).slice(0, 6);
      const slotChips = upcoming.length
        ? `<div class="ev-slot-chips">${upcoming.map((s) => {
            const label = `${fmtHhmm(s.start)}–${fmtHhmm(s.end)}`;
            const src = String(s.source || 'SMART').toUpperCase();
            return `<span class="ev-slot-chip"><span class="ev-slot-dot"></span>${escHtml(label)} <small>${escHtml(src)}</small></span>`;
          }).join('')}</div>`
        : `<div class="ev-slot-empty">${attrs.smart_slot_passive_mode ? 'Passive wallbox mode active — GridIQ monitors charger power while your supplier app schedules smart slots.' : 'No upcoming supplier smart charging slots published.'}</div>`;

      return `
        <div class="chart-card">
          <div class="chart-header">
            <div class="chart-title-wrap">
              <span class="chart-title">24-Hour EV &amp; Tariff Schedule</span>
              ${attrs.iog_active ? `<span class="var-pill var-ahead">${attrs.smart_slot_passive_mode ? 'Passive Slot Live' : 'Smart Slot Live'}</span>` : ''}
              ${attrs.iog_smart_charge_paused_by_gridiq ? '<span class="var-pill var-amber">Smart Chg Paused · Solar</span>' : ''}
            </div>
            <div class="chart-legend">
              <span class="leg"><i style="background:#00E676"></i>Smart Planned</span>
              <span class="leg"><i style="background:#42A5F5"></i>Off-Peak</span>
              <span class="leg"><i style="background:#FFB300"></i>Solar PV</span>
            </div>
          </div>
          <svg class="traj-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
            <rect x="${padL}" y="16" width="${plotW}" height="48" rx="6" fill="rgba(255,255,255,0.03)" stroke="rgba(255,255,255,0.08)"/>
            ${opRects.join('')}
            ${solarRects.join('')}
            ${dispRects.join('')}
            ${ticks}
            ${nowMarker}
          </svg>
          ${slotChips}
        </div>
      `;
    }

    _renderPhaseHeadroom(attrs) {
      const limitKw = Math.max(3, Number(attrs.phase_limit_kw || this._num('ev_phase_limit_kw', 11)));
      const evPhases = this._getEvPhases(attrs);
      const evMap = attrs.ev_phase_powers_kw || {};
      const isThree = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.three_phase) || evPhases === 3;
      const wiringPos = attrs.wiring_position || 'ac_out';

      const rows = isThree
        ? [
            { p: 'L1', house: Math.abs(this._readKw('phase_l1')), ev: Number(evMap.L1 || 0) },
            { p: 'L2', house: Math.abs(this._readKw('phase_l2')), ev: Number(evMap.L2 || 0) },
            { p: 'L3', house: Math.abs(this._readKw('phase_l3')), ev: Number(evMap.L3 || 0) },
          ]
        : [
            { p: 'L1', house: Math.abs(this._readKw('home_power')), ev: Number(evMap.L1 || attrs.ev_power_kw || 0) },
          ];

      const barsHtml = rows.map((r) => {
        const total = wiringPos === 'ac_out' ? Math.max(r.house, r.ev) : (r.house + r.ev);
        const nonEv = Math.max(0, total - r.ev);
        const nonEvPct = Math.min(100, (nonEv / limitKw) * 100);
        const evPct = Math.min(100 - nonEvPct, (r.ev / limitKw) * 100);
        const hot = total >= (limitKw * 0.9);
        return `
          <div class="phase-row">
            <span class="phase-lbl">${r.p}</span>
            <div class="phase-track">
              <div class="phase-seg-house" style="width:${nonEvPct.toFixed(1)}%"></div>
              <div class="phase-seg-ev" style="width:${evPct.toFixed(1)}%"></div>
            </div>
            <span class="phase-val mono ${hot ? 'amber' : ''}">${total.toFixed(1)} / ${limitKw.toFixed(0)} kW</span>
          </div>
        `;
      }).join('');

      return `
        <div class="chart-card">
          <div class="chart-header">
            <span class="chart-title">${isThree ? '3-Phase' : 'Supply'} Load &amp; EV Headroom</span>
            <div class="chart-legend">
              <span class="leg"><i style="background:#42A5F5"></i>House</span>
              <span class="leg"><i style="background:#00E676"></i>EV</span>
            </div>
          </div>
          <div class="phase-list">${barsHtml}</div>
        </div>
      `;
    }

    _renderLiveTab(attrs, evAutoOn) {
      const chargerCaps = this._chargerCaps(attrs);
      const supportsDispLock = this._supportsDisplayLock(attrs);
      const minAmps = Number(chargerCaps.min_amps || 6);
      const maxAmps = Number(chargerCaps.max_amps || 32);

      const evPowerKw = attrs.ev_power_kw != null ? Number(attrs.ev_power_kw) : Math.max(0, this._readKw('ev_power'));
      const evPhases = this._getEvPhases(attrs);
      const wiringLbl = this._getWiringLabel(attrs);
      const statusStr = this._str('ev_status_sensor', attrs.charger_raw_status || 'Disconnected');
      const connected = Boolean(attrs.charger_connected);
      const charging = Boolean(attrs.charger_charging) || evPowerKw >= 0.35;

      const vehName = attrs.detected_vehicle_name || this._str('ev_detected_vehicle', 'Disconnected');
      const vehCtrl = attrs.detected_vehicle_control;
      const vehInferred = Boolean(attrs.detected_vehicle_inferred);
      const vehSoc = attrs.vehicle_soc_pct != null ? Number(attrs.vehicle_soc_pct) : null;
      const targetSoc = Number(attrs.vehicle_target_soc_pct || 80);
      const targetAmps = Number(attrs.target_amps || 0);
      const actualLimitA = attrs.actual_current_limit_a != null ? Number(attrs.actual_current_limit_a) : null;

      const dispEnabled = this._isDisplayControlEnabled(attrs);

      const evMode = this._str('ev_mode', attrs.ev_mode || 'Auto');
      const boostAmps = Math.max(minAmps, Math.min(maxAmps, Math.round(this._num('ev_boost_amps', 16))));
      const boostKw = ((boostAmps * 230 * evPhases) / 1000).toFixed(1);

      const sessionKwh = Number(attrs.session_kwh || 0);
      const sessionSolarPct = Math.round(Number(attrs.session_solar_pct || 0));
      const sessionGridPct = sessionKwh > 0.05 ? Math.max(0, 100 - sessionSolarPct) : 0;
      const sessionCost = Number(attrs.session_cost_gbp != null ? attrs.session_cost_gbp : this._num('ev_session_cost', 0));

      const iogUsed = Number(attrs.iog_used_hours != null ? attrs.iog_used_hours : this._num('ev_iog_smart_hours', 0));
      const iogCap = Number(attrs.iog_cap_hours != null ? attrs.iog_cap_hours : 6);
      const hasSmartCap = iogCap > 0;
      const expP = Number(attrs.current_export_rate_p || 0);
      const offP = Number(attrs.offpeak_buy_rate_p || 0);
      const solarProf = Boolean(attrs.solar_profitable);

      const statusPillCls = !evAutoOn
        ? 'pill-red'
        : (charging ? 'pill-green' : (connected ? 'pill-amber' : 'pill-cyan'));

      const ownerBadge = connected
        ? (vehCtrl === 'octopus_iog'
            ? `<span class="var-pill var-ahead"${vehInferred ? ' data-tip="Inferred as the only EV at home"' : ''}>Supplier Smart${vehInferred ? ' · Inferred' : ''}</span>`
            : (attrs.detection_pending
                ? '<span class="var-pill var-amber">Identifying…</span>'
                : `<span class="var-pill var-cyan"${vehInferred ? ' data-tip="Inferred as the only EV at home"' : ''}>GridIQ Smart${vehInferred ? ' · Inferred' : ''}</span>`))
        : '<span class="var-pill var-neutral">Unplugged</span>';

      const barPct = vehSoc !== null
        ? Math.max(0, Math.min(100, vehSoc))
        : (charging ? Math.min(100, (evPowerKw / (evPhases === 3 ? 22 : 7.4)) * 100) : 0);

      const vehOverrideSt = this._st('ev_vehicle_override');
      const vehOptions = (vehOverrideSt && Array.isArray(vehOverrideSt.attributes && vehOverrideSt.attributes.options))
        ? vehOverrideSt.attributes.options
        : ['Auto-Detect', 'Guest'];
      const curOverride = this._str('ev_vehicle_override', 'Auto-Detect');

      const modeTilesHtml = EV_MODE_TILES.map((t) => {
        const isActive = evMode === t.value;
        return `
          <button class="vm-tile ${isActive ? `vm-active ${t.tone}` : ''}"
                  data-ev-mode="${escHtml(t.value)}"
                  data-tip="${escHtml(t.tip)}">
            <span class="vm-icon">${t.svg}</span>
            <span class="vm-label">${t.label}</span>
            ${isActive ? '<span class="vm-badge">ACTIVE</span>' : ''}
          </button>
        `;
      }).join('');

      const boostSliderHtml = evMode === 'Boost Now' ? `
        <div class="ev-boost-row">
          <div class="slider-top">
            <span class="ctrl-label">Boost Charge Rate <span style="opacity:0.65;font-weight:400">(Battery-First · No Forced Peak Grid Hold)</span></span>
            <span class="slider-val blue" data-fmt="${evPhases === 3 ? 'amps3p' : 'amps1p'}">${boostAmps} A · ${boostKw} kW</span>
          </div>
          <input type="range" min="${minAmps}" max="${maxAmps}" step="1" value="${boostAmps}" data-slider="ev_boost_amps">
        </div>
      ` : '';

      const dispLockBtnHtml = supportsDispLock
        ? `<button class="disp-lock-pill ${dispEnabled ? 'disp-unlocked' : 'disp-locked'}"
                  data-toggle="ev_display_control"
                  data-tip="Modbus Reg 5050: Click to ${dispEnabled ? 'lock' : 'unlock'} EVCS touchscreen">
            ${dispEnabled ? '🔓 Screen Unlocked' : '🔒 Screen Locked'}
          </button>`
        : '';

      const smartSlotValHtml = hasSmartCap
        ? `${iogUsed.toFixed(1)} / ${iogCap.toFixed(0)} h`
        : `${iogUsed.toFixed(1)} h`;
      const smartSlotValCls = hasSmartCap && iogUsed >= iogCap ? 'red' : 'purple';

      return `
        <div class="live-layout">
          <div class="live-left">
            <div class="hero-card ${charging ? 'ev-hero-charging' : ''}">
              <div class="hero-top">
                <div>
                  <div class="hero-eyebrow">EV CHARGER · ${escHtml(wiringLbl.toUpperCase())} · ${evPhases}P</div>
                  <div class="ev-veh-title">
                    <span>${escHtml(vehName)}</span>
                    ${ownerBadge}
                  </div>
                  <div class="hero-soc ${charging ? 'green' : ''}">
                    ${vehSoc !== null
                      ? `${vehSoc.toFixed(0)}% <span class="hero-kwh">${charging ? `· ${evPowerKw.toFixed(2)} kW` : `· Target ${targetSoc.toFixed(0)}%`}</span>`
                      : `${evPowerKw.toFixed(2)} <span class="hero-kwh">kW</span>`}
                  </div>
                </div>
                <div class="hero-pills">
                  <span class="status-pill ${statusPillCls}">
                    <span class="pill-pulse"></span>
                    ${escHtml(statusStr)}
                  </span>
                  ${dispLockBtnHtml}
                </div>
              </div>

              <div class="bar-track">
                <div class="bar-fill" style="width:${barPct.toFixed(1)}%"></div>
                ${vehSoc !== null ? `<div class="bar-marker" style="left:${Math.max(2, Math.min(98, targetSoc))}%" title="Target SoC ${targetSoc.toFixed(0)}%"></div>` : ''}
              </div>

              <div class="hero-footer">
                <span>
                  ${vehSoc !== null
                    ? `<span class="tick-legend"><i class="tick-swatch" style="background:#FFB300"></i>Target ${targetSoc.toFixed(0)}%</span>`
                    : `Charger: <strong>${escHtml(attrs.charger_raw_status || (connected ? 'Connected' : 'Disconnected'))}</strong>`}
                </span>
                <span>
                  Limit: <strong>${actualLimitA !== null ? `${actualLimitA.toFixed(0)}A` : (targetAmps > 0 ? `${targetAmps}A` : '—')}</strong>
                  ${attrs.throttled_by_phase_guard ? ' <span class="amber">(Throttled)</span>' : ''}
                </span>
              </div>
            </div>

            <div class="stats-grid">
              <div class="stat-tile">
                <div class="stat-label">CHARGE POWER</div>
                <div class="stat-val ${charging ? 'green' : ''}">${evPowerKw.toFixed(2)} kW</div>
                <div class="stat-sub">${charging ? `${targetAmps || Math.round((evPowerKw * 1000) / (230 * evPhases))}A · ${evPhases}-Phase` : 'Idle · Ready'}</div>
              </div>
              <div class="stat-tile">
                <div class="stat-label">SESSION ENERGY</div>
                <div class="stat-val cyan">${sessionKwh.toFixed(1)} kWh</div>
                <div class="stat-sub">Solar ${sessionSolarPct}% · Grid ${sessionGridPct}%</div>
              </div>
              <div class="stat-tile">
                <div class="stat-label">SESSION COST</div>
                <div class="stat-val amber">£${sessionCost.toFixed(2)}</div>
                <div class="stat-sub">Import ${(this._num('active_import_rate', 0) * 100).toFixed(1)}p/kWh</div>
              </div>
              <div class="stat-tile">
                <div class="stat-label">SMART SLOT WINDOW</div>
                <div class="stat-val ${smartSlotValCls}">${smartSlotValHtml}</div>
                <div class="stat-sub">${!hasSmartCap ? 'Unlimited cap · ' : ''}${solarProf ? `Solar Beats Export (${expP.toFixed(1)}p ≤ ${offP.toFixed(1)}p)` : `Export Beats Solar (${expP.toFixed(1)}p > ${offP.toFixed(1)}p)`}</div>
              </div>
            </div>

            <div class="brain-card" data-tab-jump="fleet">
              <div class="brain-icon">⚡</div>
              <div class="brain-text">
                <div class="brain-title">${escHtml(statusStr)}</div>
                <div class="brain-sub">${escHtml(attrs.reason || 'Awaiting next EV evaluation tick.')}</div>
              </div>
              <div class="brain-arrow">›</div>
            </div>
          </div>

          <div class="live-right">
            <div class="vm-card">
              <div class="vm-header">
                <div>
                  <div class="vm-title">EV Charge Mode &amp; Override</div>
                  <div class="vm-sub">Active mode: <strong>${escHtml(evMode)}</strong> · ${evAutoOn ? 'GridIQ managing charger' : 'Manual charger control'}</div>
                </div>
                <div class="ev-veh-override-wrap">
                  <select class="ctrl-select ev-mini-select" data-select="ev_vehicle_override" aria-label="Vehicle Override">
                    ${vehOptions.map((o) => `<option value="${escHtml(o)}" ${o === curOverride ? 'selected' : ''}>${escHtml(o)}</option>`).join('')}
                  </select>
                </div>
              </div>
              <div class="vm-grid">${modeTilesHtml}</div>
              ${boostSliderHtml}
            </div>

            ${this._renderTimelineSvg(attrs)}
            ${this._renderPhaseHeadroom(attrs)}
          </div>
        </div>
      `;
    }

    _renderFleetTab(attrs, evAutoOn) {
      const chargerCaps = this._chargerCaps(attrs);
      const supportsDispLock = this._supportsDisplayLock(attrs);
      const minAmps = Number(chargerCaps.min_amps || 6);
      const maxAmps = Number(chargerCaps.max_amps || 32);

      const evPhases = this._getEvPhases(attrs);
      const dispEnabled = this._isDisplayControlEnabled(attrs);
      const allowIogSolar = this._isOn('ev_allow_iog_solar');

      const boostAmps = Math.max(minAmps, Math.min(maxAmps, Math.round(this._num('ev_boost_amps', 16))));
      const boostKw = ((boostAmps * 230 * evPhases) / 1000).toFixed(1);
      const solarBuf = Math.round(this._num('ev_solar_buffer_soc', 90));
      const phaseLim = Number(this._num('ev_phase_limit_kw', 11));
      const freeCap = Number(this._num('free_energy_cap', 0));

      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const hasAnyRefresh = vehicles.some((v) => v.has_refresh);
      const fleetCardsHtml = vehicles.length
        ? `<div class="ev-fleet-grid">${vehicles.map((v) => {
            const isSupplierSmart = v.control === 'octopus_iog';
            const targetKey = v.id === 'ev2' ? 'ev2_target_soc' : 'ev1_target_soc';
            const targetSoc = Math.round(this._num(targetKey, Number(v.target_soc_pct || 80)));
            const soc = v.soc_pct != null ? Number(v.soc_pct) : null;
            const isActive = attrs.detected_vehicle_id === v.id;
            const rawPlugHint = v.raw_plug_state ? ` (raw: "${escHtml(v.raw_plug_state)}")` : '';
            const plugBadge = v.stale_away_veto
              ? '<span class="var-pill var-amber" data-tip="Stale Plugged In state ignored because Location Tracker reports Away">Stale Plug Vetoed</span>'
              : `<span class="var-pill ${v.plugged_in === true ? 'var-ahead' : 'var-neutral'}">${v.plugged_in === true ? 'Plugged In' : (v.plugged_in === false ? 'Unplugged' : `Plug Unknown${rawPlugHint}`)}</span>`;
            return `
              <div class="ev-veh-card ${isActive ? 'ev-veh-card-active' : ''}">
                <div class="ev-veh-card-head">
                  <div>
                    <div class="ctrl-title">${escHtml(v.name)}</div>
                    <div class="ctrl-sub">Max ${v.max_amps || 32}A (${(((v.max_amps || 32) * 230 * evPhases) / 1000).toFixed(1)} kW)</div>
                  </div>
                  <span class="var-pill ${isSupplierSmart ? 'var-ahead' : 'var-cyan'}">${isSupplierSmart ? 'Supplier Smart' : 'GridIQ Smart'}</span>
                </div>
                <div class="ev-veh-pills">
                  ${plugBadge}
                  ${v.home !== null && v.home !== undefined ? `<span class="var-pill ${v.home ? 'var-cyan' : 'var-amber'}">${v.home ? 'Home' : 'Away'}</span>` : ''}
                  ${soc !== null ? `<span class="var-pill var-neutral">${soc.toFixed(0)}% SoC</span>` : ''}
                </div>
                ${soc !== null ? `
                  <div class="bar-track" style="margin:10px 0 8px 0">
                    <div class="bar-fill" style="width:${Math.max(0, Math.min(100, soc)).toFixed(1)}%"></div>
                    <div class="bar-marker" style="left:${Math.max(2, Math.min(98, targetSoc))}%"></div>
                  </div>
                ` : ''}
                <div class="ctrl-box no-mb" style="margin-top:8px">
                  <div class="slider-top">
                    <span class="ctrl-label">Target SoC</span>
                    <span class="slider-val amber" data-fmt="pct">${targetSoc}%</span>
                  </div>
                  <input type="range" min="20" max="100" step="5" value="${targetSoc}" data-slider="${targetKey}">
                </div>
              </div>
            `;
          }).join('')}</div>`
        : `<div class="ctrl-box" style="opacity:0.75;font-size:12px">No vehicles mapped yet. Open <strong>Settings → Devices &amp; services → GridIQ → Configure → EV Charging &amp; Vehicles</strong> to map your cars.</div>`;

      const lastRefreshStr = attrs.last_vehicle_refresh
        ? ` · Last EV Poll: ${escHtml(String(attrs.last_vehicle_refresh).slice(11, 19))}`
        : '';

      const dispToggleCardHtml = supportsDispLock
        ? `
          <div class="toggle-card ${dispEnabled ? 'on-amber' : 'on-green'}" role="switch" aria-checked="${dispEnabled}" data-toggle="ev_display_control">
            <div>
              <div class="ctrl-title">EVCS Display Control (Reg 5050)</div>
              <div class="ctrl-sub">${dispEnabled ? 'Unlocked — touchscreen active' : 'Locked — prevents unauthorized charging'}</div>
            </div>
            <div class="switch ${dispEnabled ? 'checked' : ''}"></div>
          </div>
        `
        : '';

      return `
        <div class="sec-head">Master EV Controls &amp; Security</div>
        <div class="ctrl-grid-3">
          <div class="toggle-card ${evAutoOn ? 'on-green' : 'on-red'}" role="switch" aria
