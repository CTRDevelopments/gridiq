/**
 * GridIQ Simple Energy Card (`custom:gridiq-compact-card`)
 * Clean, mobile-first Energy & Battery summary card with 2-tap safety pills,
 * 2x3 glanceable KPI grid (default Tile #4: System / Adapter Health),
 * minor-unit tariff display (e.g. 6.7p/kWh), and circular SoC ring card.
 */

const VALID_TILE4 = ['health', 'online', 'solar', 'home'];

function _fmtWattsOrKw(kw) {
  const num = Number(kw || 0);
  const absKw = Math.abs(num);
  if (absKw >= 1.0) return `${absKw.toFixed(2)} kW`;
  return `${Math.round(absKw * 1000)} W`;
}

function _isStateLive(st) {
  if (!st) return false;
  const v = String(st.state || '').trim().toLowerCase();
  return v !== '' && v !== 'unknown' && v !== 'unavailable';
}

function _fireCfgChanged(el, nextCfg) {
  el.dispatchEvent(
    new CustomEvent('config-changed', {
      detail: { config: nextCfg },
      bubbles: true,
      composed: true,
    })
  );
}

export function registerCompactCard(shared) {
  const { GRIDIQ_DEFAULTS, GridIQBaseElement } = shared;

  class GridIQCompactCardEditor extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: 'open' });
      this._config = { type: 'custom:gridiq-compact-card', title: 'Home Battery', tile_4: 'health' };
      this._hass = null;
    }

    set hass(hass) {
      this._hass = hass;
    }

    setConfig(config) {
      this._config = {
        type: 'custom:gridiq-compact-card',
        title: 'Home Battery',
        tile_4: 'health',
        ...(config || {}),
      };
      this._render();
    }

    _update(key, val) {
      const next = { ...this._config, [key]: val };
      this._config = next;
      _fireCfgChanged(this, next);
    }

    _esc(val) {
      return String(val == null ? '' : val)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    }

    _render() {
      const title = this._config.title !== undefined ? String(this._config.title) : 'Home Battery';
      const tile4 = VALID_TILE4.includes(this._config.tile_4) ? this._config.tile_4 : 'health';
      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; font-family: var(--paper-font-body1_-_font-family, inherit); color: var(--primary-text-color, #e5e7eb); }
          .gc-ed { display: flex; flex-direction: column; gap: 12px; padding: 6px 0; }
          .gc-fld { display: flex; flex-direction: column; gap: 4px; }
          .gc-lbl { font-size: 12px; font-weight: 600; color: var(--secondary-text-color, #9ca3af); }
          .gc-inp, .gc-sel {
            box-sizing: border-box; width: 100%; padding: 8px 10px; border-radius: 8px;
            border: 1px solid var(--divider-color, rgba(148,163,184,0.35));
            background: var(--card-background-color, rgba(17,24,39,0.65));
            color: var(--primary-text-color, #f3f4f6); font-size: 14px; font-family: inherit;
          }
          .gc-note { font-size: 11.5px; color: var(--secondary-text-color, #9ca3af); line-height: 1.4; }
        </style>
        <div class="gc-ed">
          <div class="gc-fld">
            <label class="gc-lbl" for="gc-title">Battery Card Title</label>
            <input id="gc-title" class="gc-inp" type="text" value="${this._esc(title)}" data-k="title" />
          </div>
          <div class="gc-fld">
            <label class="gc-lbl" for="gc-tile4">Tile 4 Metric</label>
            <select id="gc-tile4" class="gc-sel" data-k="tile_4">
              <option value="health"${tile4 === 'health' ? ' selected' : ''}>System / Adapter Health (Default)</option>
              <option value="online"${tile4 === 'online' ? ' selected' : ''}>Inverter Online (1 / 1)</option>
              <option value="solar"${tile4 === 'solar' ? ' selected' : ''}>Solar PV Power</option>
              <option value="home"${tile4 === 'home' ? ' selected' : ''}>Home Load</option>
            </select>
          </div>
          <div class="gc-note">All top mode pills (Backup mode, Away mode, Pause control, Safe mode) use a 2-tap inline confirmation to prevent accidental changes.</div>
        </div>
      `;
      const ti = this.shadowRoot.querySelector('[data-k="title"]');
      if (ti) ti.addEventListener('change', (e) => this._update('title', String(e.target.value || '').trim() || 'Home Battery'));
      const t4 = this.shadowRoot.querySelector('[data-k="tile_4"]');
      if (t4) t4.addEventListener('change', (e) => this._update('tile_4', String(e.target.value || 'health')));
    }
  }

  class GridIQCompactCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = null;
      this._pendingPill = null;
      this._pendingPillTimer = null;
      this._pillBusy = false;
      this._pillMsg = '';
      this._ovActiveCache = null;
      this._shadowCache = null;
    }

    static getConfigElement() {
      return document.createElement('gridiq-compact-card-editor');
    }

    static getStubConfig() {
      return { type: 'custom:gridiq-compact-card', title: 'Home Battery', tile_4: 'health' };
    }

    getCardSize() {
      return 6;
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
    }

    setConfig(config) {
      const cfg = config || {};
      this._userYamlEntities = cfg.entities || {};
      this._config = {
        ...GRIDIQ_DEFAULTS,
        ...cfg,
        title: cfg.title || 'Home Battery',
        tile_4: VALID_TILE4.includes(cfg.tile_4) ? cfg.tile_4 : 'health',
        entities: { ...GRIDIQ_DEFAULTS.entities, ...this._userYamlEntities },
      };
      this._wsLoaded = false;
      this._wsRetries = 0;
      this._lastWatchedSig = '';
      if (this._hass) this._render(true);
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._wsLoaded && !this._wsLoading) {
        this._fetchIntegrationConfig();
      }
      this._fetchAdapterEvents(false, null, 'dispatcher_sensor');
      if (this._isSliding || this._isPointerDown || this._isEditingInput()) {
        this._pendingHassRender = true;
        return;
      }
      const wc = this._getWatchConfig();
      const acSig = this._getAdapterHealthSig('dispatcher_sensor');
      const watchKeys = [...(wc.structuralKeys || []), ...(wc.fastKeys || [])];
      const sig = `${wc.extra || ''}|ac:${acSig}|${this._computeWatchedSignature(watchKeys, wc.rawIds || [])}`;
      if (sig === this._lastWatchedSig && this.shadowRoot && this.shadowRoot.querySelector('.gc-wrap')) {
        return;
      }
      this._lastWatchedSig = sig;
      this._render();
    }

    disconnectedCallback() {
      if (this._pendingPillTimer) {
        clearTimeout(this._pendingPillTimer);
        this._pendingPillTimer = null;
      }
      if (super.disconnectedCallback) super.disconnectedCallback();
    }

    _getWatchConfig() {
      return {
        structuralKeys: [
          'dispatcher_enable', 'shadow_mode', 'ess_mode', 'control_scope',
          'dispatcher_sensor', 'battery_capacity', 'learned_battery_capacity',
          'apply_learned_battery', 'max_charge_rate', 'max_export_rate', 'max_grid_charge_soc',
        ],
        fastKeys: [
          'battery_soc', 'battery_power', 'battery_charge_power', 'battery_discharge_power',
          'battery_temperature', 'grid_power', 'pv_power', 'home_power',
          'active_import_rate', 'active_export_rate', 'net_cost_today', 'verified_30d_savings',
        ],
        rawIds: [],
        extra: `pp:${this._pendingPill || ''}|pb:${this._pillBusy ? 1 : 0}|pm:${this._pillMsg}|ov:${this._ovActiveCache ? this._ovActiveCache.preset : ''}|sh:${this._shadowCache ? this._shadowCache.active : ''}|t4:${this._config.tile_4}`,
      };
    }

    _getShadowState() {
      const wsSh = (this._wsMeta && this._wsMeta.shadow_mode) || null;
      const base = this._shadowCache || wsSh || {};
      const dispActive = this._attr('dispatcher_sensor', 'shadow_mode_active', null);
      const swOn = this._st('shadow_mode') ? this._isOn('shadow_mode') : Boolean(base.manual);
      const forced = dispActive !== null
        ? Boolean(this._attr('dispatcher_sensor', 'shadow_mode_forced', base.forced || false))
        : Boolean(base.forced);
      return {
        active: dispActive !== null ? Boolean(dispActive) : Boolean(base.active || swOn || forced),
        manual: swOn,
        forced,
      };
    }

    _getActiveOverride() {
      if (this._ovActiveCache !== null) return this._ovActiveCache;
      const wsOv = this._wsMeta && this._wsMeta.plan_override;
      return (wsOv && wsOv.active) || null;
    }

    _armConfirm(pillKey) {
      if (this._pendingPillTimer) clearTimeout(this._pendingPillTimer);
      this._pendingPill = pillKey;
      this._pillMsg = '';
      this._pendingPillTimer = setTimeout(() => {
        this._pendingPill = null;
        this._pendingPillTimer = null;
        this._lastWatchedSig = '';
        this._render();
      }, 6000);
      this._lastWatchedSig = '';
      this._render();
    }

    _cancelConfirm() {
      if (this._pendingPillTimer) {
        clearTimeout(this._pendingPillTimer);
        this._pendingPillTimer = null;
      }
      this._pendingPill = null;
      this._lastWatchedSig = '';
      this._render();
    }

    async _executePill(pillKey) {
      if (this._pendingPill !== pillKey) {
        this._armConfirm(pillKey);
        return;
      }
      this._cancelConfirm();
      if (!this._hass || this._pillBusy) return;
      this._pillBusy = true;
      this._pillMsg = '';
      this._lastWatchedSig = '';
      this._render();

      const entryId = this._wsMeta && this._wsMeta.entry_id;
      const activeOv = this._getActiveOverride();
      const dispOn = this._st('dispatcher_enable') ? this._isOn('dispatcher_enable') : true;
      const essMode = this._str('ess_mode', 'Auto');
      const isPaused = !dispOn || essMode === 'Stop';
      const shState = this._getShadowState();

      try {
        if (pillKey === 'backup') {
          if (activeOv && activeOv.preset === 'storm_prep') {
            const msg = { type: 'gridiq/clear_plan_override' };
            if (entryId) msg.entry_id = entryId;
            await this._hass.callWS(msg);
            this._ovActiveCache = null;
            if (this._wsMeta && this._wsMeta.plan_override) this._wsMeta.plan_override.active = null;
          } else {
            const msg = { type: 'gridiq/set_plan_override', preset: 'storm_prep', duration_hours: 6, target_soc_pct: 100, reserve_soc_pct: 80 };
            if (entryId) msg.entry_id = entryId;
            const res = await this._hass.callWS(msg);
            this._ovActiveCache = (res && res.active) || { preset: 'storm_prep' };
          }
        } else if (pillKey === 'away') {
          if (activeOv && activeOv.preset === 'holiday_away') {
            const msg = { type: 'gridiq/clear_plan_override' };
            if (entryId) msg.entry_id = entryId;
            await this._hass.callWS(msg);
            this._ovActiveCache = null;
            if (this._wsMeta && this._wsMeta.plan_override) this._wsMeta.plan_override.active = null;
          } else {
            const msg = { type: 'gridiq/set_plan_override', preset: 'holiday_away', duration_hours: 24 };
            if (entryId) msg.entry_id = entryId;
            const res = await this._hass.callWS(msg);
            this._ovActiveCache = (res && res.active) || { preset: 'holiday_away' };
          }
        } else if (pillKey === 'pause') {
          const dispEid = this._resolveEntityId('dispatcher_enable');
          if (isPaused) {
            if (dispEid) this._callService('switch', 'turn_on', { entity_id: dispEid });
            if (this._st('ess_mode')) this._setSelect('ess_mode', 'Auto');
          } else {
            if (this._st('ess_mode')) this._setSelect('ess_mode', 'Stop');
            if (dispEid) this._callService('switch', 'turn_off', { entity_id: dispEid });
          }
        } else if (pillKey === 'safe') {
          const msg = { type: 'gridiq/set_shadow_mode', enabled: !shState.active };
          if (entryId) msg.entry_id = entryId;
          const res = await this._hass.callWS(msg);
          if (res && res.shadow_mode) {
            this._shadowCache = res.shadow_mode;
            if (this._wsMeta) this._wsMeta.shadow_mode = res.shadow_mode;
          }
        }
      } catch (err) {
        this._pillMsg = `Could not apply: ${err && err.message ? err.message : 'check GridIQ connection'}`;
      } finally {
        this._pillBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _getCapacityKwh() {
      const applyLearned = this._isOn('apply_learned_battery');
      const learned = this._num('learned_battery_capacity', 0);
      if (applyLearned && learned > 1) return learned;
      const nom = this._num('battery_capacity', 0);
      return nom > 0 ? nom : 0;
    }

    _computeTile4(tile4Key, pvKw, homeKw) {
      const socLive = _isStateLive(this._st('battery_soc'));
      const battLive = (
        _isStateLive(this._st('battery_power'))
        || _isStateLive(this._st('battery_charge_power'))
        || _isStateLive(this._st('battery_discharge_power'))
      );
      const gridLive = _isStateLive(this._st('grid_power'));
      const coreOnline = socLive && (battLive || (!this._resolveEntityId('battery_power') && !this._resolveEntityId('battery_charge_power') && !this._resolveEntityId('battery_discharge_power')));
      const sc = this._getScopedAdapterData(null);
      const activeWarnCount = sc.active.length || Number(this._attr('dispatcher_sensor', 'adapter_active_warnings', 0) || 0);
      const watchedCount = sc.watchedCount || Number((this._wsMeta && this._wsMeta.adapter_health && this._wsMeta.adapter_health.watched_count) || 0);

      if (tile4Key === 'online') {
        const isUp = coreOnline && (gridLive || !this._resolveEntityId('grid_power'));
        return {
          label: 'Inverter Online',
          value: isUp ? '1 / 1' : '0 / 1',
          sub: isUp ? 'Reading live from inverter' : 'Waiting for telemetry',
          cls: isUp ? 'gc-ok' : 'gc-err',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3" width="16" height="5" rx="1.2" fill="currentColor"/><rect x="4" y="9.5" width="16" height="5" rx="1.2" fill="currentColor"/><rect x="4" y="16" width="16" height="5" rx="1.2" fill="currentColor"/></svg>`,
        };
      }
      if (tile4Key === 'solar') {
        const pv = Math.max(0, pvKw);
        return {
          label: 'Solar PV',
          value: _fmtWattsOrKw(pv),
          sub: pv > 0.03 ? 'Generating' : 'Idle',
          cls: pv > 0.03 ? 'gc-amber' : 'gc-muted',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5" fill="currentColor"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`,
        };
      }
      if (tile4Key === 'home') {
        const hm = Math.max(0, homeKw);
        return {
          label: 'Home Load',
          value: _fmtWattsOrKw(hm),
          sub: hm > 0.03 ? 'Current house demand' : 'Standby',
          cls: 'gc-cyan',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L3 11h2.5v9h13v-9H21L12 3z" fill="currentColor"/></svg>`,
        };
      }
      if (!coreOnline) {
        return {
          label: 'System Health',
          value: 'Offline',
          sub: 'Core sensor unavailable',
          cls: 'gc-err',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L2 20h20L12 3zm1 14h-2v-2h2v2zm0-4h-2V9h2v4z" fill="currentColor"/></svg>`,
        };
      }
      if (activeWarnCount > 0) {
        return {
          label: 'System Health',
          value: `${activeWarnCount} Warning${activeWarnCount === 1 ? '' : 's'}`,
          sub: `${watchedCount} watched · tap gear to inspect`,
          cls: 'gc-amber',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L2 20h20L12 3zm1 14h-2v-2h2v2zm0-4h-2V9h2v4z" fill="currentColor"/></svg>`,
        };
      }
      return {
        label: 'System Health',
        value: 'Healthy',
        sub: watchedCount > 0 ? `0 conflicts · ${watchedCount} watched` : 'Live · reading normally',
        cls: 'gc-ok',
        icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2L4 5.5v6c0 5.2 3.4 9.8 8 11 4.6-1.2 8-5.8 8-11v-6L12 2zm-1.2 14l-3.5-3.5 1.4-1.4 2.1 2.1 4.7-4.7 1.4 1.4-6.1 6.1z" fill="currentColor"/></svg>`,
      };
    }

    _compactStyles() {
      return `
        .gc-wrap { display: flex; flex-direction: column; gap: 12px; }
        .gc-pills { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
        .gc-pill {
          appearance: none;
          border: 1px solid var(--giq-bdr-1);
          background: var(--giq-surf-2);
          color: var(--giq-ink);
          border-radius: 999px;
          padding: 7px 13px;
          font-size: 12px;
          font-weight: 650;
          font-family: inherit;
          cursor: pointer;
          transition: border-color 0.15s ease, background 0.15s ease;
        }
        .gc-pill:hover { background: var(--giq-surf-3); border-color: var(--giq-bdr-2); }
        .gc-pill.is-active { background: rgba(56, 189, 248, 0.18); border-color: rgba(56, 189, 248, 0.55); color: var(--giq-cyan-txt); }
        .gc-pill.is-warn { background: rgba(245, 158, 11, 0.18); border-color: rgba(245, 158, 11, 0.55); color: var(--giq-amber-txt); }
        .gc-pill.is-confirm { background: rgba(239, 68, 68, 0.2); border-color: rgba(239, 68, 68, 0.65); color: var(--giq-red-txt); }
        .gc-confirm-bar {
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
          padding: 8px 11px; border-radius: 10px;
          background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.38);
          font-size: 12px; color: var(--giq-ink);
        }
        .gc-confirm-actions { display: inline-flex; gap: 6px; flex-shrink: 0; }
        .gc-btn-sm {
          padding: 5px 10px; border-radius: 7px; font-size: 11.5px; font-weight: 700;
          cursor: pointer; border: 1px solid var(--giq-bdr-2); background: var(--giq-surf-2); color: var(--giq-ink); font-family: inherit;
        }
        .gc-btn-sm.yes { background: rgba(34, 197, 94, 0.22); border-color: rgba(34, 197, 94, 0.55); color: var(--giq-green-txt); }
        .gc-msg { font-size: 11.5px; color: var(--giq-amber-txt); }
        .gc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
        .gc-tile {
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-bdr-1);
          border-radius: 14px;
          padding: 14px 12px;
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          text-align: center; gap: 4px; min-width: 0;
        }
        .gc-ico { width: 22px; height: 22px; margin-bottom: 2px; display: inline-flex; align-items: center; justify-content: center; }
        .gc-ico svg { width: 20px; height: 20px; }
        .gc-k-lbl { font-size: 10px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; color: var(--giq-slate-txt); }
        .gc-k-val { font-size: 20px; font-weight: 800; color: var(--giq-ink); line-height: 1.15; font-variant-numeric: tabular-nums; }
        .gc-k-sub { font-size: 11px; color: var(--giq-text-mid); line-height: 1.25; }
        .gc-ok { color: var(--giq-green-txt); }
        .gc-cyan { color: var(--giq-cyan-txt); }
        .gc-amber { color: var(--giq-amber-txt); }
        .gc-err { color: var(--giq-red-txt); }
        .gc-muted { color: var(--giq-slate-txt); }
        .gc-sec-hdr { font-size: 15px; font-weight: 750; color: var(--giq-ink); margin: 2px 0 -4px; }
        .gc-batt-card {
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-bdr-1);
          border-radius: 16px;
          padding: 14px;
          display: flex; flex-direction: column; gap: 10px;
        }
        .gc-batt-top { display: flex; align-items: center; gap: 14px; min-width: 0; }
        .gc-ring-wrap { position: relative; width: 78px; height: 78px; flex-shrink: 0; }
        .gc-ring-wrap svg { width: 78px; height: 78px; transform: rotate(-90deg); }
        .gc-ring-txt {
          position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
          font-size: 16px; font-weight: 800; color: var(--giq-ink); font-variant-numeric: tabular-nums;
        }
        .gc-batt-info { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
        .gc-batt-name-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .gc-batt-name { font-size: 14px; font-weight: 750; color: var(--giq-ink); display: inline-flex; align-items: center; gap: 6px; }
        .gc-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
        .gc-gear {
          width: 28px; height: 28px; border-radius: 8px; border: 1px solid var(--giq-bdr-1);
          background: var(--giq-surf-2); color: var(--giq-text-mid); cursor: pointer;
          display: inline-flex; align-items: center; justify-content: center; padding: 0; flex-shrink: 0;
        }
        .gc-gear:hover { background: var(--giq-surf-3); color: var(--giq-ink); }
        .gc-gear svg { width: 15px; height: 15px; }
        .gc-batt-state { font-size: 18px; font-weight: 800; color: var(--giq-ink); line-height: 1.15; }
        .gc-batt-meta { font-size: 11.5px; color: var(--giq-text-mid); line-height: 1.3; }
        .gc-chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 3px; }
        .gc-chip {
          font-size: 10.5px; font-weight: 650; padding: 3px 8px; border-radius: 999px;
          background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1); color: var(--giq-text-hi);
          display: inline-flex; align-items: center; gap: 5px;
        }
        .gc-chip.warn { background: rgba(245, 158, 11, 0.18); border-color: rgba(245, 158, 11, 0.45); color: var(--giq-amber-txt); }
        .gc-bar-track { height: 5px; border-radius: 999px; background: var(--giq-surf-2); overflow: hidden; }
        .gc-bar-fill { height: 100%; border-radius: 999px; transition: width 0.35s ease; }
      `;
    }

    _render() {
      if (!this._config || !this._hass) return;
      const soc = _isStateLive(this._st('battery_soc')) ? Math.max(0, Math.min(100, this._num('battery_soc', 0))) : null;
      const battKw = this._readBatteryPowerKw();
      const gridKw = this._readKw('grid_power');
      const pvKw = Math.max(0, this._readKw('pv_power'));
      const homeKw = Math.max(0, this._readKw('home_power'));
      const capKwh = this._getCapacityKwh();
      const storedKwh = soc !== null && capKwh > 0 ? (soc / 100) * capKwh : null;

      const maxChgKw = this._num('max_charge_rate', 0);
      const maxExpKw = this._num('max_export_rate', 0);
      const minFloorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', this._num('min_target_soc', 20)));
      const maxGridSoc = this._num('max_grid_charge_soc', 95);
      const packTemp = _isStateLive(this._st('battery_temperature')) ? this._num('battery_temperature', NaN) : NaN;

      const impRaw = this._st('active_import_rate') ? this._num('active_import_rate', NaN) : NaN;
      const impP = Number.isFinite(impRaw) ? (Math.abs(impRaw) > 0 && Math.abs(impRaw) < 1 ? impRaw * 100 : impRaw) : null;
      const expRaw = this._st('active_export_rate') ? this._num('active_export_rate', NaN) : NaN;
      const expP = Number.isFinite(expRaw) ? (Math.abs(expRaw) > 0 && Math.abs(expRaw) < 1 ? expRaw * 100 : expRaw) : null;

      const ledger = (this._wsMeta && this._wsMeta.savings_ledger) || {};
      const timer30 = this._attr('verified_30d_savings', 'gridiq_gain_vs_basic_timer_30d_gbp', null);
      const saved30 = timer30 !== null ? Number(timer30) : (this._st('verified_30d_savings') ? this._num('verified_30d_savings', 0) : Number(ledger.gridiq_gain_vs_basic_timer_30d_gbp ?? 0));
      const netToday = _isStateLive(this._st('net_cost_today')) ? this._num('net_cost_today', null) : null;

      const dispOn = this._st('dispatcher_enable') ? this._isOn('dispatcher_enable') : true;
      const essMode = this._str('ess_mode', 'Auto');
      const isPaused = !dispOn || essMode === 'Stop';
      const shState = this._getShadowState();
      const activeOv = this._getActiveOverride();
      const isBackup = Boolean(activeOv && activeOv.preset === 'storm_prep');
      const isAway = Boolean(activeOv && activeOv.preset === 'holiday_away');

      const battStateTxt = battKw > 0.03 ? 'Charging' : (battKw < -0.03 ? 'Discharging' : 'Idle');
      const battStateCls = battKw > 0.03 ? 'gc-cyan' : (battKw < -0.03 ? 'gc-ok' : 'gc-muted');
      const gridPos = this._num('grid_switch_position', 3);
      const isIslanded = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.supports_island_mode && gridPos === 2);
      const gridSub = isIslanded ? 'Islanded' : (gridKw > 0.03 ? 'Importing' : (gridKw < -0.03 ? 'Exporting' : 'Balanced'));
      const gridCls = isIslanded ? 'gc-muted' : (gridKw > 0.03 ? 'gc-err' : (gridKw < -0.03 ? 'gc-ok' : 'gc-muted'));

      const tile4 = this._computeTile4(this._config.tile_4, pvKw, homeKw);

      const ringPct = soc !== null ? soc : 0;
      const radius = 32;
      const circ = 2 * Math.PI * radius;
      const offset = circ * (1 - ringPct / 100);
      const ringColor = soc === null ? '#64748b' : (soc <= Math.max(15, minFloorPct) ? '#f59e0b' : '#22c55e');

      const confirmLabels = {
        backup: isBackup ? 'Cancel Backup mode and return to normal plan?' : 'Enable Backup mode (charge to 100%, hold 80% reserve)?',
        away: isAway ? 'Cancel Away mode and return to normal plan?' : 'Enable Away mode (low load & frost-safe defaults)?',
        pause: isPaused ? 'Resume automated GridIQ control?' : 'Pause GridIQ control and restore saved settings?',
        safe: shState.active ? 'Turn off Shadow Mode and enable live control?' : 'Turn on Shadow Mode (read-only observation)?',
      };

      const ctrlChip = isPaused
        ? 'Paused'
        : (shState.active ? 'Read-only learning' : (isBackup ? 'Backup mode' : (isAway ? 'Away mode' : 'GridIQ Auto')));

      const limitsTxt = `Battery limits ${Math.round(minFloorPct)}–${Math.round(maxGridSoc)}%`;
      const maxTxt = (maxChgKw > 0 || maxExpKw > 0)
        ? ` · max ${maxChgKw > 0 ? `${maxChgKw.toFixed(1)} kW in` : '—'} / ${maxExpKw > 0 ? `${maxExpKw.toFixed(1)} kW out` : '—'}`
        : '';

      this.shadowRoot.innerHTML = `
        <style>${this._sharedStyles()}${this._compactStyles()}</style>
        <div class="card">
          <div class="gc-wrap">
            <div class="gc-pills">
              <button type="button" class="gc-pill${isBackup ? ' is-active' : ''}${this._pendingPill === 'backup' ? ' is-confirm' : ''}" data-gc-pill="backup">Backup mode</button>
              <button type="button" class="gc-pill${isAway ? ' is-active' : ''}${this._pendingPill === 'away' ? ' is-confirm' : ''}" data-gc-pill="away">Away mode</button>
              <button type="button" class="gc-pill${isPaused ? ' is-warn' : ''}${this._pendingPill === 'pause' ? ' is-confirm' : ''}" data-gc-pill="pause">${isPaused ? 'Resume control' : 'Pause control'}</button>
              <button type="button" class="gc-pill${shState.active ? ' is-warn' : ''}${this._pendingPill === 'safe' ? ' is-confirm' : ''}" data-gc-pill="safe">Safe mode</button>
            </div>

            ${this._pendingPill ? `
              <div class="gc-confirm-bar">
                <span>${this._escHtml(confirmLabels[this._pendingPill] || 'Confirm action?')}</span>
                <span class="gc-confirm-actions">
                  <button type="button" class="gc-btn-sm yes" data-gc-confirm="${this._escHtml(this._pendingPill)}">Confirm</button>
                  <button type="button" class="gc-btn-sm" data-gc-cancel="1">Cancel</button>
                </span>
              </div>
            ` : ''}
            ${this._pillMsg ? `<div class="gc-msg">${this._escHtml(this._pillMsg)}</div>` : ''}

            <div class="gc-grid">
              <div class="gc-tile">
                <div class="gc-ico ${battStateCls}">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z" fill="currentColor"/></svg>
                </div>
                <div class="gc-k-lbl">Battery Flow</div>
                <div class="gc-k-val">${this._escHtml(_fmtWattsOrKw(battKw))}</div>
                <div class="gc-k-sub">${this._escHtml(battStateTxt)}</div>
              </div>

              <div class="gc-tile">
                <div class="gc-ico gc-ok">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="4" width="10" height="17" rx="2" fill="currentColor"/><rect x="9.5" y="2" width="5" height="2.2" rx="0.8" fill="currentColor"/></svg>
                </div>
                <div class="gc-k-lbl">Stored Energy</div>
                <div class="gc-k-val">${storedKwh !== null ? `${storedKwh.toFixed(1)} kWh` : (soc !== null ? `${soc.toFixed(0)}%` : '—')}</div>
                <div class="gc-k-sub">${soc !== null && capKwh > 0 ? `${soc.toFixed(0)}% of ${capKwh.toFixed(1)} kWh` : (soc !== null ? 'Capacity not set' : 'SoC unavailable')}</div>
              </div>

              <div class="gc-tile">
                <div class="gc-ico ${gridCls}">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2L9 22h2l.6-4h.8l.6 4h2L12 2zm-5 7h10l-1 2H8L7 9zm-1 4h12l-1 2H7l-1-2z" fill="currentColor"/></svg>
                </div>
                <div class="gc-k-lbl">Grid</div>
                <div class="gc-k-val ${gridCls}">${this._escHtml(isIslanded ? '0 W' : _fmtWattsOrKw(gridKw))}</div>
                <div class="gc-k-sub">${this._escHtml(gridSub)}</div>
              </div>

              <div class="gc-tile">
                <div class="gc-ico ${tile4.cls}">${tile4.icon}</div>
                <div class="gc-k-lbl">${this._escHtml(tile4.label)}</div>
                <div class="gc-k-val">${this._escHtml(tile4.value)}</div>
                <div class="gc-k-sub">${this._escHtml(tile4.sub)}</div>
              </div>

              <div class="gc-tile">
                <div class="gc-ico gc-ok">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 100 18 9 9 0 000-18zm.8 5v1.1c1.3.2 2.2 1 2.3 2.2h-1.6c-.1-.5-.5-.9-1.2-.9-.7 0-1.2.3-1.2.8 0 .5.4.8 1.5 1.1 1.6.4 2.6 1 2.6 2.5 0 1.2-.9 2.1-2.4 2.3V18h-1.5v-1.1c-1.4-.2-2.4-1.1-2.5-2.4h1.6c.1.6.6 1.1 1.5 1.1.8 0 1.3-.3 1.3-.9 0-.5-.4-.8-1.5-1.1-1.5-.4-2.6-1-2.6-2.4 0-1.2.9-2 2.2-2.2V8h1.5z" fill="currentColor"/></svg>
                </div>
                <div class="gc-k-lbl">30d Saved</div>
                <div class="gc-k-val ${saved30 >= 0 ? 'gc-ok' : 'gc-err'}">${this._escHtml(this._formatSignedMoney(saved30, 2, false))}</div>
                <div class="gc-k-sub">${netToday !== null ? `Net today ${this._escHtml(this._formatSignedMoney(netToday, 2, false))}` : 'vs basic timer'}</div>
              </div>

              <div class="gc-tile">
                <div class="gc-ico gc-cyan">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 11.6L12.4 3H4v8.4l8.6 8.6L21 11.6zM7.5 9a1.5 1.5 0 110-3 1.5 1.5 0 010 3z" fill="currentColor"/></svg>
                </div>
                <div class="gc-k-lbl">Price Now</div>
                <div class="gc-k-val">${impP !== null ? this._escHtml(this._formatRateMinor(impP, 1, true)) : '—'}</div>
                <div class="gc-k-sub">${expP !== null ? `Export ${this._escHtml(this._formatRateMinor(expP, 1, true))}` : 'From your tariff'}</div>
              </div>
            </div>

            <div class="gc-sec-hdr">Batteries</div>
            <div class="gc-batt-card">
              <div class="gc-batt-top">
                <div class="gc-ring-wrap">
                  <svg viewBox="0 0 78 78" aria-hidden="true">
                    <circle cx="39" cy="39" r="${radius}" fill="none" stroke="var(--giq-surf-2)" stroke-width="7"></circle>
                    <circle cx="39" cy="39" r="${radius}" fill="none" stroke="${ringColor}" stroke-width="7" stroke-linecap="round"
                      stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"></circle>
                  </svg>
                  <div class="gc-ring-txt">${soc !== null ? `${Math.round(soc)}%` : '—'}</div>
                </div>
                <div class="gc-batt-info">
                  <div class="gc-batt-name-row">
                    <span class="gc-batt-name"><span class="gc-dot" style="background:${ringColor}"></span>${this._escHtml(this._config.title || 'Home Battery')}</span>
                    <button type="button" class="gc-gear" data-gc-gear="1" title="Open GridIQ settings" aria-label="Open GridIQ settings">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19.4 13a7.9 7.9 0 000-2l2.1-1.6-2-3.5-2.5 1a8 8 0 00-1.7-1L15 3.2h-4l-.4 2.7a8 8 0 00-1.7 1l-2.5-1-2 3.5L6.5 11a7.9 7.9 0 000 2l-2.1 1.6 2 3.5 2.5-1a8 8 0 001.7 1l.4 2.7h4l.4-2.7a8 8 0 001.7-1l2.5 1 2-3.5L19.4 13zM12 15.5a3.5 3.5 0 110-7 3.5 3.5 0 010 7z" fill="currentColor"/></svg>
                    </button>
                  </div>
                  <div class="gc-batt-state">${this._escHtml(battStateTxt)}${Math.abs(battKw) >= 0.03 ? ` · ${this._escHtml(_fmtWattsOrKw(battKw))}` : ''}</div>
                  <div class="gc-batt-meta">${storedKwh !== null ? `${storedKwh.toFixed(1)} kWh of ${capKwh.toFixed(1)} kWh` : 'Usable capacity not configured'}${this._escHtml(maxTxt)}</div>
                  <div class="gc-chips">
                    <span class="gc-chip">${this._escHtml(ctrlChip)}</span>
                    <span class="gc-chip"><span class="gc-dot" style="background:${isPaused ? '#f59e0b' : '#38bdf8'}"></span>Mode: ${this._escHtml(essMode)}</span>
                    <span class="gc-chip">${this._escHtml(limitsTxt)}</span>
                    ${Number.isFinite(packTemp) ? `<span class="gc-chip">${packTemp.toFixed(0)}°C</span>` : ''}
                    ${shState.active ? `<span class="gc-chip warn">Shadow Mode</span>` : ''}
                  </div>
                </div>
              </div>
              <div class="gc-bar-track"><div class="gc-bar-fill" style="width:${ringPct.toFixed(1)}%;background:${ringColor}"></div></div>
            </div>
          </div>
        </div>
      `;

      this.shadowRoot.querySelectorAll('[data-gc-pill]').forEach((btn) => {
        btn.addEventListener('click', () => this._executePill(btn.dataset.gcPill));
      });
      const cYes = this.shadowRoot.querySelector('[data-gc-confirm]');
      if (cYes) {
        cYes.addEventListener('click', () => this._executePill(cYes.dataset.gcConfirm));
      }
      const cNo = this.shadowRoot.querySelector('[data-gc-cancel]');
      if (cNo) {
        cNo.addEventListener('click', () => this._cancelConfirm());
      }
      const gear = this.shadowRoot.querySelector('[data-gc-gear]');
      if (gear) {
        gear.addEventListener('click', () => this._navigatePath('/config/integrations/integration/gridiq'));
      }
    }
  }

  if (!customElements.get('gridiq-compact-card-editor')) {
    customElements.define('gridiq-compact-card-editor', GridIQCompactCardEditor);
  }
  if (!customElements.get('gridiq-compact-card')) {
    customElements.define('gridiq-compact-card', GridIQCompactCard);
  }
}
