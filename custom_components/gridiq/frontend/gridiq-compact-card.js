/**
 * GridIQ Simple Energy Card (`custom:gridiq-compact-card`)
 * Self-contained single card with optional Overview | Flow | Tariff tabs,
 * balanced 2x2 safety control pills (auto-hidden in Monitor-Only mode),
 * colourful 2x3 numeric KPI grid, centered circular SoC ring + EV Charger card,
 * always-visible System Health strip below Battery & EV, and real isometric house artwork.
 */

const VALID_TILE4 = ['home', 'solar', 'online'];
const VALID_MONITOR_MODES = ['auto', 'monitor_only', 'controls'];

function _fmtWattsOrKw(kw, decimals = 2) {
  const num = Number(kw || 0);
  if (!Number.isFinite(num)) return '0 W';
  const absKw = Math.abs(num);
  if (absKw >= 1.0) return `${absKw.toFixed(decimals)} kW`;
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

  const _selfModuleUrl = (() => {
    try { return new URL(import.meta.url); } catch (_) { return null; }
  })();
  const _assetsBase = _selfModuleUrl ? new URL('./assets/', _selfModuleUrl).href : '/gridiq/assets/';
  const _assetsQs = _selfModuleUrl ? _selfModuleUrl.search : '';
  const COMPACT_ASSET_URLS = {
    base: `${_assetsBase}home-base.webp${_assetsQs}`,
    solar: `${_assetsBase}home-solar.webp${_assetsQs}`,
    ev: `${_assetsBase}home-ev.webp${_assetsQs}`,
    hp: `${_assetsBase}home-hp.webp${_assetsQs}`,
    homeGen: `${_assetsBase}home-gen.webp${_assetsQs}`,
    boatBase: `${_assetsBase}boat-base.webp${_assetsQs}`,
    boatHp: `${_assetsBase}boat-hp.webp${_assetsQs}`,
    campervanBase: `${_assetsBase}campervan-base.webp${_assetsQs}`,
    campervanHp: `${_assetsBase}campervan-hp.webp${_assetsQs}`,
    evCarDefault: `${_assetsBase}ev-car-default.webp${_assetsQs}`,
    evCarTaycan: `${_assetsBase}ev-car-taycan.webp${_assetsQs}`,
    evCarModel3: `${_assetsBase}ev-car-model3.webp${_assetsQs}`,
    evCarModely: `${_assetsBase}ev-car-modely.webp${_assetsQs}`,
    evCarMini: `${_assetsBase}ev-car-mini.webp${_assetsQs}`,
    evCarId4: `${_assetsBase}ev-car-id4.webp${_assetsQs}`,
    evCarEv6: `${_assetsBase}ev-car-ev6.webp${_assetsQs}`,
    evCarMg4: `${_assetsBase}ev-car-mg4.webp${_assetsQs}`,
    evCarPolestar2: `${_assetsBase}ev-car-polestar2.webp${_assetsQs}`,
    evCarEx30: `${_assetsBase}ev-car-ex30.webp${_assetsQs}`,
    evCarRenault5: `${_assetsBase}ev-car-renault5.webp${_assetsQs}`,
    evCarIoniq5: `${_assetsBase}ev-car-ioniq5.webp${_assetsQs}`,
  };

  function _resolveCompactEvCarAsset(vehName) {
    const probe = String(vehName || '').trim().toLowerCase();
    if (!probe || probe.includes('guest') || probe.includes('unknown')) return COMPACT_ASSET_URLS.evCarDefault;
    if (probe.includes('taycan') || probe.includes('porsche')) return COMPACT_ASSET_URLS.evCarTaycan;
    if (probe.includes('model y') || probe.includes('modely')) return COMPACT_ASSET_URLS.evCarModely;
    if (probe.includes('model 3') || probe.includes('model3') || probe.includes('tesla')) return COMPACT_ASSET_URLS.evCarModel3;
    if ((probe.includes('mini') || probe.includes('cooper')) && !probe.includes('bmw')) return COMPACT_ASSET_URLS.evCarMini;
    if (probe.includes('id.4') || probe.includes('id4') || probe.includes('id 4') || probe.includes('id.3') || probe.includes('id3') || probe.includes('id.5') || probe.includes('volkswagen')) return COMPACT_ASSET_URLS.evCarId4;
    if (probe.includes('ioniq 5') || probe.includes('ioniq5') || probe.includes('ionic 5') || probe.includes('ionic5') || probe.includes('hyundai')) return COMPACT_ASSET_URLS.evCarIoniq5;
    if (probe.includes('ev6') || probe.includes('ev 6') || probe.includes('kia')) return COMPACT_ASSET_URLS.evCarEv6;
    if (probe.includes('mg4') || probe.includes('mg 4') || probe.includes('saic')) return COMPACT_ASSET_URLS.evCarMg4;
    if (probe.includes('polestar')) return COMPACT_ASSET_URLS.evCarPolestar2;
    if (probe.includes('ex30') || probe.includes('ex 30') || probe.includes('volvo')) return COMPACT_ASSET_URLS.evCarEx30;
    if (probe.includes('renault 5') || probe.includes('renault5') || probe.includes('r5') || probe.includes('renault')) return COMPACT_ASSET_URLS.evCarRenault5;
    return COMPACT_ASSET_URLS.evCarDefault;
  }

  function _socRingColor(soc) {
    if (soc === null || !Number.isFinite(Number(soc))) return '#64748b';
    const v = Number(soc);
    if (v >= 60) return '#22c55e';
    if (v >= 40) return '#84cc16';
    if (v >= 20) return '#f59e0b';
    return '#ef4444';
  }

  class GridIQCompactCardEditor extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: 'open' });
      this._config = {
        type: 'custom:gridiq-compact-card',
        title: 'Home Battery',
        tile_4: 'home',
        monitor_mode: 'auto',
        show_flow_tab: true,
        show_tariff_tab: true,
        show_ev_card: true,
        hide_export: false,
      };
      this._hass = null;
    }

    set hass(hass) {
      this._hass = hass;
    }

    setConfig(config) {
      const cfg = config || {};
      const normTile4 = VALID_TILE4.includes(cfg.tile_4) ? cfg.tile_4 : 'home';
      const normMon = VALID_MONITOR_MODES.includes(cfg.monitor_mode)
        ? cfg.monitor_mode
        : (cfg.monitor_only ? 'monitor_only' : 'auto');
      this._config = {
        type: 'custom:gridiq-compact-card',
        title: 'Home Battery',
        show_flow_tab: true,
        show_tariff_tab: true,
        show_ev_card: true,
        hide_export: false,
        ...cfg,
        tile_4: normTile4,
        monitor_mode: normMon,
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
      const tile4 = VALID_TILE4.includes(this._config.tile_4) ? this._config.tile_4 : 'home';
      const monMode = VALID_MONITOR_MODES.includes(this._config.monitor_mode) ? this._config.monitor_mode : 'auto';
      const showFlow = this._config.show_flow_tab !== false;
      const showTariff = this._config.show_tariff_tab !== false;
      const showEv = this._config.show_ev_card !== false;
      const hideExp = Boolean(this._config.hide_export);

      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; font-family: var(--paper-font-body1_-_font-family, inherit); color: var(--primary-text-color, #e5e7eb); }
          .gc-ed { display: flex; flex-direction: column; gap: 11px; padding: 6px 0; }
          .gc-fld { display: flex; flex-direction: column; gap: 4px; }
          .gc-lbl { font-size: 12px; font-weight: 600; color: var(--secondary-text-color, #9ca3af); }
          .gc-inp, .gc-sel {
            box-sizing: border-box; width: 100%; padding: 8px 10px; border-radius: 8px;
            border: 1px solid var(--divider-color, rgba(148,163,184,0.35));
            background: var(--card-background-color, rgba(17,24,39,0.65));
            color: var(--primary-text-color, #f3f4f6); font-size: 13.5px; font-family: inherit;
          }
          .gc-chk {
            display: flex; align-items: center; justify-content: space-between; gap: 10px;
            padding: 7px 10px; border-radius: 8px; border: 1px solid var(--divider-color, rgba(148,163,184,0.22));
            font-size: 12.5px; cursor: pointer;
          }
          .gc-chk input { width: 16px; height: 16px; accent-color: #22c55e; cursor: pointer; }
          .gc-note { font-size: 11.5px; color: var(--secondary-text-color, #9ca3af); line-height: 1.4; }
        </style>
        <div class="gc-ed">
          <div class="gc-fld">
            <label class="gc-lbl" for="gc-title">Battery Card Title</label>
            <input id="gc-title" class="gc-inp" type="text" value="${this._esc(title)}" data-k="title" />
          </div>
          <div class="gc-fld">
            <label class="gc-lbl" for="gc-mon">Control Pills &amp; Mode</label>
            <select id="gc-mon" class="gc-sel" data-k="monitor_mode">
              <option value="auto"${monMode === 'auto' ? ' selected' : ''}>Auto (Hide pills when inverter is Read-Only)</option>
              <option value="monitor_only"${monMode === 'monitor_only' ? ' selected' : ''}>Monitor Only (Always hide control pills)</option>
              <option value="controls"${monMode === 'controls' ? ' selected' : ''}>Show 2×2 Control Pills (Backup / Away / Pause / Safe)</option>
            </select>
          </div>
          <div class="gc-fld">
            <label class="gc-lbl" for="gc-tile4">Tile 4 Metric (Numeric KPI)</label>
            <select id="gc-tile4" class="gc-sel" data-k="tile_4">
              <option value="home"${tile4 === 'home' ? ' selected' : ''}>Home Load (Default · W / kW)</option>
              <option value="solar"${tile4 === 'solar' ? ' selected' : ''}>Solar PV Power (W / kW)</option>
              <option value="online"${tile4 === 'online' ? ' selected' : ''}>Batteries Online (1 / 1)</option>
            </select>
          </div>
          <label class="gc-chk"><span>Show Flow Tab (Visual House Diagram)</span><input type="checkbox" data-chk="show_flow_tab"${showFlow ? ' checked' : ''} /></label>
          <label class="gc-chk"><span>Show Tariff &amp; Costs Tab (Native Tariff)</span><input type="checkbox" data-chk="show_tariff_tab"${showTariff ? ' checked' : ''} /></label>
          <label class="gc-chk"><span>Show EV Charger Card (when EV enabled)</span><input type="checkbox" data-chk="show_ev_card"${showEv ? ' checked' : ''} /></label>
          <label class="gc-chk"><span>Hide Export Rate &amp; Export Totals</span><input type="checkbox" data-chk="hide_export"${hideExp ? ' checked' : ''} /></label>
          <div class="gc-note">System Health is always shown cleanly below the Battery &amp; EV section. All top control pills use a 2-tap confirmation to prevent accidental changes.</div>
        </div>
      `;
      const ti = this.shadowRoot.querySelector('[data-k="title"]');
      if (ti) ti.addEventListener('change', (e) => this._update('title', String(e.target.value || '').trim() || 'Home Battery'));
      const mm = this.shadowRoot.querySelector('[data-k="monitor_mode"]');
      if (mm) mm.addEventListener('change', (e) => this._update('monitor_mode', String(e.target.value || 'auto')));
      const t4 = this.shadowRoot.querySelector('[data-k="tile_4"]');
      if (t4) t4.addEventListener('change', (e) => this._update('tile_4', String(e.target.value || 'home')));
      this.shadowRoot.querySelectorAll('[data-chk]').forEach((inp) => {
        inp.addEventListener('change', (e) => this._update(inp.dataset.chk, Boolean(e.target.checked)));
      });
    }
  }

  class GridIQCompactCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = null;
      this._activeTab = 'overview';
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
      return {
        type: 'custom:gridiq-compact-card',
        title: 'Home Battery',
        tile_4: 'home',
        monitor_mode: 'auto',
        show_flow_tab: true,
        show_tariff_tab: true,
        show_ev_card: true,
        hide_export: false,
      };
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
      const normTile4 = VALID_TILE4.includes(cfg.tile_4) ? cfg.tile_4 : 'home';
      const normMon = VALID_MONITOR_MODES.includes(cfg.monitor_mode)
        ? cfg.monitor_mode
        : (cfg.monitor_only ? 'monitor_only' : 'auto');
      this._config = {
        ...GRIDIQ_DEFAULTS,
        ...cfg,
        title: cfg.title || 'Home Battery',
        tile_4: normTile4,
        monitor_mode: normMon,
        show_flow_tab: cfg.show_flow_tab !== false,
        show_tariff_tab: cfg.show_tariff_tab !== false,
        show_ev_card: cfg.show_ev_card !== false,
        hide_export: Boolean(cfg.hide_export),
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
      const watch = this._getWatchConfig();
      const sig = this._computeWatchedSignature(
        [...watch.structuralKeys, ...watch.fastKeys],
        watch.rawIds,
        watch.extra
      );
      if (sig === this._lastWatchedSig) return;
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
          'dispatcher_sensor', 'simulator_sensor', 'battery_capacity', 'learned_battery_capacity',
          'apply_learned_battery', 'max_charge_rate', 'max_export_rate', 'max_grid_charge_soc',
          'ev_status_sensor', 'ev_power', 'ev_detected_vehicle', 'ev_session_cost', 'ev2_mode',
        ],
        fastKeys: [
          'battery_soc', 'battery_power', 'battery_charge_power', 'battery_discharge_power',
          'battery_temperature', 'grid_power', 'pv_power', 'pv_daily', 'home_power',
          'heat_pump_power', 'active_import_rate', 'active_export_rate',
          'net_cost_today', 'daily_electricity_spend', 'verified_30d_savings',
        ],
        rawIds: [],
        extra: `tab:${this._activeTab}|pp:${this._pendingPill || ''}|pb:${this._pillBusy ? 1 : 0}|pm:${this._pillMsg}|ov:${this._ovActiveCache ? this._ovActiveCache.preset : ''}|sh:${this._shadowCache ? this._shadowCache.active : ''}|t4:${this._config.tile_4}|mm:${this._config.monitor_mode}|he:${this._config.hide_export ? 1 : 0}`,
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

    _isMonitorOnlyMode() {
      const mm = this._config.monitor_mode || 'auto';
      if (mm === 'monitor_only') return true;
      if (mm === 'controls') return false;
      const rc = String(this._attr('dispatcher_sensor', 'decision_reason_code', '') || '');
      if (rc === 'read_only_no_control_entities' || rc === 'advisory_only') return true;
      const invCaps = (this._wsMeta && this._wsMeta.inverter_capabilities) || {};
      const hasAnyWrite = Boolean(
        invCaps.supports_direct_export_kw
        || invCaps.supports_direct_charge_kw
        || invCaps.supports_hold_mode
        || invCaps.supports_min_soc_write
      );
      if (this._wsMeta && this._wsMeta.inverter_capabilities && !hasAnyWrite) return true;
      return false;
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

    _computeHealthMeta() {
      const socLive = _isStateLive(this._st('battery_soc'));
      const battLive = (
        _isStateLive(this._st('battery_power'))
        || _isStateLive(this._st('battery_charge_power'))
        || _isStateLive(this._st('battery_discharge_power'))
      );
      const coreOnline = socLive && (battLive || (!this._resolveEntityId('battery_power') && !this._resolveEntityId('battery_charge_power') && !this._resolveEntityId('battery_discharge_power')));
      const sc = this._getScopedAdapterData(null);
      const activeWarnCount = sc.active.length || Number(this._attr('dispatcher_sensor', 'adapter_active_warnings', 0) || 0);
      const watchedCount = sc.watchedCount || Number((this._wsMeta && this._wsMeta.adapter_health && this._wsMeta.adapter_health.watched_count) || 0);

      if (!coreOnline) {
        return {
          status: 'Offline',
          sub: 'Core battery telemetry unavailable',
          cls: 'gc-err',
          badgeCls: 'ico-red',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L2 20h20L12 3zm1 14h-2v-2h2v2zm0-4h-2V9h2v4z" fill="currentColor"/></svg>`,
        };
      }
      if (activeWarnCount > 0) {
        return {
          status: `${activeWarnCount} Warning${activeWarnCount === 1 ? '' : 's'}`,
          sub: `${watchedCount} watched · tap gear to inspect`,
          cls: 'gc-amber',
          badgeCls: 'ico-amber',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L2 20h20L12 3zm1 14h-2v-2h2v2zm0-4h-2V9h2v4z" fill="currentColor"/></svg>`,
        };
      }
      return {
        status: 'Healthy',
        sub: watchedCount > 0 ? `0 conflicts · ${watchedCount} watched` : 'Live · reading normally',
        cls: 'gc-ok',
        badgeCls: 'ico-green',
        icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2L4 5.5v6c0 5.2 3.4 9.8 8 11 4.6-1.2 8-5.8 8-11v-6L12 2zm-1.2 14l-3.5-3.5 1.4-1.4 2.1 2.1 4.7-4.7 1.4 1.4-6.1 6.1z" fill="currentColor"/></svg>`,
      };
    }

    _computeTile4Numeric(tile4Key, pvKw, homeKw) {
      const socLive = _isStateLive(this._st('battery_soc'));
      const gridLive = _isStateLive(this._st('grid_power'));
      const sb = this._wsMeta && this._wsMeta.secondary_battery;
      const totalBatts = sb && sb.enabled ? 2 : 1;
      const onlineBatts = (socLive ? 1 : 0) + (sb && sb.enabled && sb.online ? 1 : 0);

      if (tile4Key === 'online') {
        const isUp = onlineBatts > 0 && (gridLive || !this._resolveEntityId('grid_power'));
        return {
          label: 'Batteries Online',
          value: `${onlineBatts} / ${totalBatts}`,
          sub: isUp ? 'Reading live telemetry' : 'Waiting for telemetry',
          valCls: isUp ? 'gc-ok' : 'gc-err',
          badgeCls: isUp ? 'ico-green' : 'ico-red',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3" width="16" height="5" rx="1.2" fill="currentColor"/><rect x="4" y="9.5" width="16" height="5" rx="1.2" fill="currentColor"/><rect x="4" y="16" width="16" height="5" rx="1.2" fill="currentColor"/></svg>`,
        };
      }
      if (tile4Key === 'solar') {
        const pv = Math.max(0, pvKw);
        return {
          label: 'Solar PV',
          value: _fmtWattsOrKw(pv),
          sub: pv > 0.03 ? 'Generating' : 'Idle',
          valCls: pv > 0.03 ? 'gc-amber' : '',
          badgeCls: 'ico-amber',
          icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5" fill="currentColor"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`,
        };
      }
      const hm = Math.max(0, homeKw);
      return {
        label: 'Home Load',
        value: _fmtWattsOrKw(hm),
        sub: hm >= 0.01 ? 'Live house power' : 'Standby',
        valCls: '',
        badgeCls: 'ico-purple',
        icon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3L3 11h2.5v9h13v-9H21L12 3z" fill="currentColor"/></svg>`,
      };
    }

    _readNativeTariffSummary(impP, expP) {
      const simAttrs = (this._st('simulator_sensor') && this._st('simulator_sensor').attributes) || {};
      const activePlan = Array.isArray(simAttrs.active_plan) ? simAttrs.active_plan : [];
      const pairingLabel = String(simAttrs.active_pairing_label || (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.active_pairing_label) || 'Active Tariff');
      const standingP = Number(simAttrs.standing_charge_p ?? (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.standing_charge_p) ?? NaN);

      const slots = activePlan.slice(0, 48).map((r, idx) => ({
        time: String(r.time || '').split(' ').pop() || `${String(Math.floor(idx / 2)).padStart(2, '0')}:${idx % 2 ? '30' : '00'}`,
        impP: Number(r.import_p ?? impP ?? 0),
        expP: Number(r.export_p ?? expP ?? 0),
      }));
      let minP = null;
      let maxP = null;
      slots.forEach((s) => {
        if (Number.isFinite(s.impP)) {
          if (minP === null || s.impP < minP) minP = s.impP;
          if (maxP === null || s.impP > maxP) maxP = s.impP;
        }
      });
      const cheapThreshold = (minP !== null && maxP !== null && maxP > minP + 2)
        ? (minP + (maxP - minP) * 0.25)
        : (minP !== null ? minP + 0.5 : 12.0);
      const cheapSlots = slots.filter((s) => s.impP <= cheapThreshold);
      const peakSlots = slots.filter((s) => s.impP > cheapThreshold);
      const cheapRange = cheapSlots.length
        ? `${cheapSlots[0].time}–${cheapSlots[cheapSlots.length - 1].time}`
        : '—';
      const peakRange = peakSlots.length
        ? `${peakSlots[0].time}–${peakSlots[peakSlots.length - 1].time}`
        : '—';
      return {
        pairingLabel,
        standingP: Number.isFinite(standingP) ? standingP : null,
        slots,
        minP,
        maxP,
        cheapThreshold,
        cheapHrs: Math.round((cheapSlots.length * 0.5) * 10) / 10,
        peakHrs: Math.round((peakSlots.length * 0.5) * 10) / 10,
        cheapRange,
        peakRange,
      };
    }

    _compactStyles() {
      return `
        .gc-wrap { display: flex; flex-direction: column; gap: 11px; }
        .gc-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
        .gc-brand { display: inline-flex; align-items: center; gap: 8px; font-size: 15px; font-weight: 800; color: var(--giq-ink); }
        .gc-brand-badge {
          width: 24px; height: 24px; border-radius: 7px;
          background: linear-gradient(135deg, #38bdf8, #2563eb);
          color: #fff; font-size: 11px; font-weight: 900;
          display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
        }
        .gc-tabs {
          display: inline-flex; gap: 2px; padding: 3px; border-radius: 999px;
          background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1);
        }
        .gc-tab {
          appearance: none; border: none; background: transparent; color: var(--giq-text-mid);
          font-family: inherit; font-size: 11.5px; font-weight: 700; padding: 4px 11px;
          border-radius: 999px; cursor: pointer; transition: background 0.15s ease, color 0.15s ease;
        }
        .gc-tab.active { background: var(--giq-surf-3, #283142); color: var(--giq-ink); }
        .gc-pills { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
        @media (min-width: 560px) {
          .gc-pills { grid-template-columns: repeat(4, minmax(0, 1fr)); }
        }
        .gc-pill {
          appearance: none;
          border: 1px solid var(--giq-bdr-1);
          background: var(--giq-surf-2);
          color: var(--giq-ink);
          border-radius: 10px;
          padding: 8px 10px;
          font-size: 12px;
          font-weight: 650;
          font-family: inherit;
          cursor: pointer;
          text-align: center;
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
        .gc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
        .gc-tile {
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-bdr-1);
          border-radius: 14px;
          padding: 12px 10px;
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          text-align: center; gap: 3px; min-width: 0;
        }
        .gc-ico-badge {
          width: 30px; height: 30px; border-radius: 9px; margin-bottom: 3px;
          display: inline-flex; align-items: center; justify-content: center;
        }
        .gc-ico-badge svg { width: 17px; height: 17px; }
        .ico-amber { background: rgba(245, 158, 11, 0.16); color: #fbbf24; }
        .ico-green { background: rgba(34, 197, 94, 0.16); color: #4ade80; }
        .ico-cyan { background: rgba(56, 189, 248, 0.16); color: #38bdf8; }
        .ico-purple { background: rgba(168, 85, 247, 0.18); color: #c084fc; }
        .ico-emerald { background: rgba(16, 185, 129, 0.16); color: #34d399; }
        .ico-blue { background: rgba(59, 130, 246, 0.18); color: #60a5fa; }
        .ico-red { background: rgba(239, 68, 68, 0.18); color: #f87171; }
        .gc-k-lbl { font-size: 9.5px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; color: var(--giq-slate-txt); }
        .gc-k-val { font-size: 19.5px; font-weight: 800; color: var(--giq-ink); line-height: 1.15; font-variant-numeric: tabular-nums; }
        .gc-k-sub { font-size: 10.8px; color: var(--giq-text-mid); line-height: 1.25; }
        .gc-ok { color: var(--giq-green-txt); }
        .gc-cyan { color: var(--giq-cyan-txt); }
        .gc-amber { color: var(--giq-amber-txt); }
        .gc-err { color: var(--giq-red-txt); }
        .gc-muted { color: var(--giq-slate-txt); }
        .gc-sec-hdr { font-size: 14px; font-weight: 750; color: var(--giq-ink); margin: 2px 0 -4px; }
        .gc-batt-card {
          position: relative;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-bdr-1);
          border-radius: 16px;
          padding: 15px 14px 13px;
          display: flex; flex-direction: column; gap: 11px;
        }
        .gc-batt-top { display: flex; align-items: center; gap: 15px; min-width: 0; width: 100%; }
        .gc-batt-info { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; text-align: left; }
        .gc-batt-name-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .gc-ring-wrap {
          position: relative; width: 82px; height: 82px; flex-shrink: 0;
          display: flex; align-items: center; justify-content: center;
        }
        .gc-ring-wrap svg { width: 82px; height: 82px; display: block; transform: rotate(-90deg); }
        .gc-ring-txt {
          position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
          font-size: 17px; font-weight: 800; color: var(--giq-ink); line-height: 1; font-variant-numeric: tabular-nums;
        }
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
        .gc-chips { display: flex; flex-wrap: wrap; justify-content: flex-start; gap: 5px; margin-top: 3px; }
        .gc-ev-row { display: flex; align-items: center; gap: 11px; min-width: 0; }
        .gc-ev-thumb {
          width: 52px; height: 34px; border-radius: 9px; flex-shrink: 0;
          background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1);
          display: inline-flex; align-items: center; justify-content: center; overflow: hidden;
        }
        .gc-ev-thumb img { width: 100%; height: 100%; object-fit: contain; padding: 2px; display: block; }
        .gc-ev-thumb svg { width: 20px; height: 20px; color: var(--giq-text-mid); }
        .gc-ev-body { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
        .gc-chip {
          font-size: 10.5px; font-weight: 650; padding: 3px 8px; border-radius: 999px;
          background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1); color: var(--giq-text-hi);
          display: inline-flex; align-items: center; gap: 5px;
        }
        .gc-chip.warn { background: rgba(245, 158, 11, 0.18); border-color: rgba(245, 158, 11, 0.45); color: var(--giq-amber-txt); }
        .gc-chip.ok { background: rgba(34, 197, 94, 0.16); border-color: rgba(34, 197, 94, 0.45); color: var(--giq-green-txt); }
        .gc-bar-track { width: 100%; height: 5px; border-radius: 999px; background: var(--giq-surf-2); overflow: hidden; }
        .gc-bar-fill { height: 100%; border-radius: 999px; transition: width 0.35s ease; }
        .gc-ev-card {
          background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); border-radius: 14px;
          padding: 12px 14px; display: flex; flex-direction: column; gap: 6px;
        }
        .gc-ev-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .gc-ev-val { font-size: 17px; font-weight: 800; color: var(--giq-cyan-txt); font-variant-numeric: tabular-nums; }
        .gc-health-strip {
          background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); border-radius: 13px;
          padding: 10px 12px; display: flex; align-items: center; justify-content: space-between; gap: 10px;
        }
        .gc-health-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
        .gc-health-txt { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
        .gc-health-title { font-size: 12.5px; font-weight: 750; color: var(--giq-ink); }
        .gc-health-sub { font-size: 11px; color: var(--giq-text-mid); }
        .gc-flow-stage {
          position: relative; width: 100%;
          display: flex; align-items: center; justify-content: center;
          border-radius: 15px; background: #0d121a; border: 1px solid var(--giq-bdr-1); overflow: hidden;
        }
        .gc-flow-canvas {
          position: relative; width: 100%; aspect-ratio: 4 / 3;
        }
        .gc-flow-img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; pointer-events: none; }
        .gc-flow-svg { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
        @keyframes gcFlowFwd { from { stroke-dashoffset: 36; } to { stroke-dashoffset: 0; } }
        @keyframes gcFlowRev { from { stroke-dashoffset: 0; } to { stroke-dashoffset: 36; } }
        @keyframes gcLedPulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
        @keyframes gcHpSpin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes gcHpAir {
          0% { stroke-dashoffset: 18; opacity: 0; }
          25% { opacity: 0.72; }
          80% { opacity: 0.45; }
          100% { stroke-dashoffset: 0; opacity: 0; }
        }
        .gc-flow-dash {
          stroke-dasharray: 8 28;
          stroke-linecap: round;
          animation: gcFlowFwd var(--gc-dur, 1.8s) linear infinite;
        }
        .gc-flow-dash.rev { animation-name: gcFlowRev; }
        .gc-led-pulse { animation: gcLedPulse 1.4s ease-in-out infinite; }
        .gc-hp-rotor { transform-origin: 0px 0px; animation: gcHpSpin var(--gc-fan-dur, 0.7s) linear infinite; }
        .gc-hp-rotor.paused { animation-play-state: paused; }
        .gc-hp-wisp { stroke-dasharray: 6 14; stroke-linecap: round; animation: gcHpAir var(--gc-air-dur, 1.6s) linear infinite; }
        .gc-fnode {
          position: absolute; background: rgba(13, 18, 26, 0.88);
          border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 10px;
          padding: 5px 8px; text-align: center; min-width: 84px; backdrop-filter: blur(4px);
          z-index: 2;
        }
        .gc-fnode.amber { border-color: rgba(245, 158, 11, 0.65); }
        .gc-fnode.green { border-color: rgba(34, 197, 94, 0.65); }
        .gc-fnode.blue { border-color: rgba(56, 189, 248, 0.65); }
        .gc-fnode.purple { border-color: rgba(168, 85, 247, 0.65); }
        .gc-fnode.orange { border-color: rgba(251, 146, 60, 0.65); }
        .gc-fn-lbl { font-size: 8.5px; font-weight: 800; letter-spacing: 0.05em; color: #94a3b8; text-transform: uppercase; }
        .gc-fn-val { font-size: 13.5px; font-weight: 800; color: #f8fafc; line-height: 1.2; font-variant-numeric: tabular-nums; }
        .gc-fn-sub { font-size: 9px; color: #94a3b8; }
        .gc-tariff-card {
          background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); border-radius: 14px; padding: 12px 14px;
        }
        .gc-ttbl { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12px; }
        .gc-ttbl th { text-align: left; font-size: 10px; text-transform: uppercase; color: var(--giq-slate-txt); padding: 4px 0; border-bottom: 1px solid var(--giq-bdr-1); }
        .gc-ttbl td { padding: 7px 0; border-bottom: 1px solid rgba(255,255,255,0.05); color: var(--giq-ink); }
        .gc-ttbl tr:last-child td { border-bottom: none; }
        .gc-bars { display: flex; align-items: flex-end; gap: 2px; height: 64px; margin-top: 10px; padding: 4px 2px 0; background: rgba(255,255,255,0.025); border-radius: 8px; }
        .gc-bar { flex: 1; border-radius: 2px 2px 0 0; min-height: 4px; }
      `;
    }

    _renderFlowTabHtml(ctx) {
      const ogMeta = (this._wsMeta && this._wsMeta.offgrid) || {};
      const ogOn = Boolean(ogMeta.enabled);
      const ogGen = ogMeta.gen || {};
      const ogGenRunning = Boolean(ogOn && ogGen.running);
      const scene = ogOn ? String(ogMeta.scene || 'home').toLowerCase() : 'home';
      const hasSolar = Boolean(this._wsMeta && this._wsMeta.features ? this._wsMeta.features.solar_pv : (ctx.pvKw > 0.01));
      const hasEv = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.ev);
      const hasHp = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.heat_pump);
      const baseSrc = scene === 'boat' ? COMPACT_ASSET_URLS.boatBase : (scene === 'campervan' ? COMPACT_ASSET_URLS.campervanBase : COMPACT_ASSET_URLS.base);
      const layers = [`<img class="gc-flow-img" src="${baseSrc}" alt="Home Energy" />`];
      if (scene === 'home') {
        if (hasSolar) layers.push(`<img class="gc-flow-img" src="${COMPACT_ASSET_URLS.solar}" alt="" />`);
        if (hasEv) layers.push(`<img class="gc-flow-img" src="${COMPACT_ASSET_URLS.ev}" alt="" />`);
        if (hasHp) layers.push(`<img class="gc-flow-img" src="${COMPACT_ASSET_URLS.hp}" alt="" />`);
        if (ogOn) layers.push(`<img class="gc-flow-img" src="${COMPACT_ASSET_URLS.homeGen}" alt="" />`);
      } else if (hasHp) {
        layers.push(`<img class="gc-flow-img" src="${scene === 'boat' ? COMPACT_ASSET_URLS.boatHp : COMPACT_ASSET_URLS.campervanHp}" alt="" />`);
      }

      const pvDaily = Math.max(0, this._num('pv_daily', 0));
      const gridCostTxt = ctx.netToday !== null ? this._formatSignedMoney(ctx.netToday, 2, false) : '—';
      const isExporting = !ctx.isIslanded && ctx.gridKw < -0.03;
      const isImporting = !ctx.isIslanded && ctx.gridKw > 0.03;
      const gridColor = isExporting ? '#22c55e' : '#38bdf8';
      const gridFilter = isExporting ? 'url(#gcGlowGreen)' : 'url(#gcGlowCyan)';
      const gridNodeCls = ogOn ? (ogGenRunning ? 'amber' : 'purple') : (ctx.isIslanded ? 'purple' : (isExporting ? 'green' : 'blue'));
      const gridValCol = ogOn ? (ogGenRunning ? '#fbbf24' : '#c084fc') : (ctx.isIslanded ? '#c084fc' : gridColor);
      const gridRateSub = ogOn
        ? (ogGenRunning ? 'Generator running' : 'Generator standby')
        : (ctx.isIslanded
          ? 'Islanded'
          : (isExporting
            ? (ctx.hideExport ? 'Exporting' : `Export${ctx.expP !== null ? ` · ${this._formatRateMinor(ctx.expP, 1)}` : ''}`)
            : `Import${ctx.impP !== null ? ` · ${this._formatRateMinor(ctx.impP, 1)}` : ''}`));

      const hasSoc = ctx.soc !== null;
      const battF = hasSoc ? Math.max(0.06, Math.min(1, ctx.soc / 100)) : 0.06;
      const byL = (573 - (573 - 529) * battF).toFixed(1);
      const byR = (565 - (565 - 521) * battF).toFixed(1);
      const battShowFlow = Math.abs(ctx.battKw) >= 0.03;
      const battRev = ctx.battKw > 0.03; // charge: Inverter(712) -> Battery(680)
      const solFlowDur = ctx.pvKw > 4 ? '1.1s' : '2.0s';
      const evFlowDur = ctx.evKw > 7 ? '1.0s' : '1.6s';
      const hpRunning = hasHp && ctx.hpKw > 0.08;
      const hpFlowDur = ctx.hpKw > 2.2 ? '1.1s' : '1.8s';
      const fanDur = ctx.hpKw >= 2.5 ? '0.45s' : (ctx.hpKw >= 1.2 ? '0.68s' : '0.95s');
      const airDur = ctx.hpKw >= 2.5 ? '1.0s' : '1.6s';
      const wbLed = ctx.evCharging ? '#38bdf8' : (ctx.evPlugged ? '#22c55e' : '#64748b');

      const svgScene = scene === 'boat' ? `
        <g style="${hasSolar ? '' : 'display:none;'}">
          <path d="M 552 380 L 596 358 L 664 392 L 678 392" fill="none" stroke="#f59e0b" stroke-opacity="0.28" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${solFlowDur};${ctx.pvKw > 0.05 ? '' : 'display:none;'}" d="M 552 380 L 596 358 L 664 392 L 678 392" fill="none" stroke="#fbbf24" stroke-width="4.2" stroke-linejoin="round" filter="url(#gcGlowAmber)"/>
          <circle cx="552" cy="380" r="4" fill="#fbbf24" opacity="0.92"/>
        </g>
        <g style="${hasHp ? '' : 'display:none;'}">
          <path d="M 692 372 L 692 350 L 666 337" fill="none" stroke="#fb923c" stroke-opacity="0.32" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${hpFlowDur};${hpRunning ? '' : 'display:none;'}" d="M 692 372 L 692 350 L 666 337" fill="none" stroke="#fb923c" stroke-width="4.0" stroke-linejoin="round" filter="url(#gcGlowOrange)"/>
          <circle cx="666" cy="337" r="4" fill="#fb923c" opacity="0.95"/>
        </g>
        <g>
          <path d="M 652 460 L 682 445 L 682 426" fill="none" stroke="#22c55e" stroke-opacity="0.30" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 652 460 L 682 445 L 682 426" fill="none" stroke="#4ade80" stroke-width="4.2" stroke-linejoin="round" filter="url(#gcGlowGreen)"/>
          <polygon points="622,490 656,473 656,450 622,467" fill="rgba(15,23,42,0.58)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
          <polygon points="623,489 ${(623 + 32 * battF).toFixed(1)},${(489 - 16 * battF).toFixed(1)} ${(623 + 32 * battF).toFixed(1)},${(468 - 16 * battF).toFixed(1)} 623,468" fill="#22c55e" fill-opacity="0.90" filter="url(#gcGlowGreen)"/>
          <g transform="translate(640, 522)">
            <rect x="-30" y="-12" width="60" height="24" rx="12" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.5"/>
            <text x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="15" font-weight="800">${hasSoc ? `${Math.round(ctx.soc)}%` : '—'}</text>
          </g>
        </g>
        <g>
          <path d="M 800 370 L 826 383 L 700 446 L 700 426" fill="none" stroke="#a855f7" stroke-opacity="0.42" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="${ogGenRunning ? '' : 'display:none;'}" d="M 800 370 L 826 383 L 700 446 L 700 426" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gcGlowPurple)"/>
          <circle cx="800" cy="370" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
        </g>
      ` : (scene === 'campervan' ? `
        <g style="${hasSolar ? '' : 'display:none;'}">
          <path d="M 590 272 L 590 422 L 626 440" fill="none" stroke="#f59e0b" stroke-opacity="0.28" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${solFlowDur};${ctx.pvKw > 0.05 ? '' : 'display:none;'}" d="M 590 272 L 590 422 L 626 440" fill="none" stroke="#fbbf24" stroke-width="4.2" stroke-linejoin="round" filter="url(#gcGlowAmber)"/>
          <circle cx="590" cy="272" r="4" fill="#fbbf24" opacity="0.92"/>
        </g>
        <g style="${hasHp ? '' : 'display:none;'}">
          <path d="M 652 405 L 652 336 L 716 304" fill="none" stroke="#fb923c" stroke-opacity="0.32" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${hpFlowDur};${hpRunning ? '' : 'display:none;'}" d="M 652 405 L 652 336 L 716 304" fill="none" stroke="#fb923c" stroke-width="4.0" stroke-linejoin="round" filter="url(#gcGlowOrange)"/>
          <circle cx="716" cy="304" r="4" fill="#fb923c" opacity="0.95"/>
        </g>
        <g>
          <path d="M 648 486 L 648 518" fill="none" stroke="#22c55e" stroke-opacity="0.30" stroke-width="3.4" stroke-linecap="round"/>
          <path class="gc-flow-dash ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 648 486 L 648 518" fill="none" stroke="#4ade80" stroke-width="4.2" filter="url(#gcGlowGreen)"/>
          <polygon points="615,548 672,576 672,542 615,514" fill="rgba(15,23,42,0.52)" stroke="rgba(255,255,255,0.20)" stroke-width="1"/>
          <polygon points="616,547 ${(616 + 55 * battF).toFixed(1)},${(547 + 27 * battF).toFixed(1)} ${(616 + 55 * battF).toFixed(1)},${(515 + 27 * battF).toFixed(1)} 616,515" fill="#22c55e" fill-opacity="0.88" filter="url(#gcGlowGreen)"/>
          <g transform="translate(644, 608)">
            <rect x="-30" y="-12" width="60" height="24" rx="12" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.5"/>
            <text x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="15" font-weight="800">${hasSoc ? `${Math.round(ctx.soc)}%` : '—'}</text>
          </g>
        </g>
        <g>
          <path d="M 798 534 L 698 584 L 698 500 L 662 482" fill="none" stroke="#a855f7" stroke-opacity="0.42" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="${ogGenRunning ? '' : 'display:none;'}" d="M 798 534 L 698 584 L 698 500 L 662 482" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gcGlowPurple)"/>
          <circle cx="798" cy="534" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
        </g>
      ` : `
        <!-- Hairline leader pins linking floating badges to hardware -->
        <g data-gc-flow-pins stroke="rgba(148,163,184,0.38)" stroke-width="1.6" stroke-dasharray="4 4">
          <line style="${hasSolar ? '' : 'display:none;'}" x1="576" y1="138" x2="545" y2="338" />
          <line x1="940" y1="248" x2="672" y2="514" />
          <line style="${hasHp ? '' : 'display:none;'}" x1="965" y1="470" x2="844" y2="520" />
          <line style="${hasEv ? '' : 'display:none;'}" x1="175" y1="730" x2="366" y2="578" />
          <line x1="576" y1="730" x2="582" y2="565" />
          <line x1="960" y1="730" x2="878" y2="652" />
        </g>

        <!-- 1. Solar Conduit -->
        <g data-gc-flow-solar style="${hasSolar ? '' : 'display:none;'}">
          <path d="M 570 434 L 620 460 L 620 518 L 724 466 L 724 513" fill="none" stroke="#f59e0b" stroke-opacity="0.24" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${solFlowDur};${ctx.pvKw > 0.05 ? '' : 'display:none;'}" d="M 570 434 L 620 460 L 620 518 L 724 466 L 724 513" fill="none" stroke="#fbbf24" stroke-width="4.2" stroke-linejoin="round" filter="url(#gcGlowAmber)"/>
          <circle cx="570" cy="434" r="4" fill="#fbbf24" opacity="0.9"/>
        </g>

        <!-- 2. Battery Bridge + Isometric SoC Fill + Badge -->
        <g data-gc-flow-batt>
          <path d="M 680 546 L 712 530" fill="none" stroke="#22c55e" stroke-opacity="0.30" stroke-width="3.4" stroke-linecap="round"/>
          <path class="gc-flow-dash ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 680 546 L 712 530" fill="none" stroke="#4ade80" stroke-width="4.4" filter="url(#gcGlowGreen)"/>
          <polygon points="655,574 673,565 673,520 655,529" fill="rgba(15,23,42,0.52)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
          <polygon points="656,573 672,565 672,${byR} 656,${byL}" fill="#22c55e" fill-opacity="0.88" filter="url(#gcGlowGreen)"/>
          <g transform="translate(664, 606)">
            <rect x="-30" y="-12" width="60" height="24" rx="12" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.5"/>
            <text x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="15" font-weight="800">${hasSoc ? `${Math.round(ctx.soc)}%` : '—'}</text>
          </g>
        </g>

        <!-- 3. EV Conduit + 3D Wallbox + Tethered Cable -->
        <g data-gc-flow-ev style="${hasEv ? '' : 'display:none;'}">
          <path d="M 718 558 L 718 577 L 620 627 L 502 566 L 484 557 L 484 540" fill="none" stroke="#38bdf8" stroke-opacity="0.24" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${evFlowDur};${ctx.evKw > 0.05 ? '' : 'display:none;'}" d="M 718 558 L 718 577 L 620 627 L 502 566 L 484 557 L 484 540" fill="none" stroke="#38bdf8" stroke-width="4.2" stroke-linejoin="round" filter="url(#gcGlowCyan)"/>
          <path d="M 480 539 C 480 554, 468 564, 456 561" fill="none" stroke="#1e293b" stroke-width="4.2" stroke-linecap="round"/>
          <path style="${ctx.evKw > 0.05 ? '' : 'display:none;'}" d="M 480 539 C 480 554, 468 564, 456 561" fill="none" stroke="#38bdf8" stroke-opacity="0.88" stroke-width="2.2" stroke-linecap="round" filter="url(#gcGlowCyan)"/>
          <g>
            <polygon points="474,507 478,505 478,537 474,539" fill="#5e697a"/>
            <polygon points="474,507 478,505 493,513 489,515" fill="#d8e1ec"/>
            <polygon points="474,507 489,515 489,543 474,535" fill="#a8b4c4" stroke="rgba(255,255,255,0.28)" stroke-width="0.7"/>
            <polygon points="476.5,511 486.5,516.2 486.5,536.5 476.5,531.3" fill="#1b2434"/>
            <line class="gc-led-pulse" x1="478.2" y1="517.5" x2="484.8" y2="520.9" stroke="${wbLed}" stroke-width="2.4" stroke-linecap="round" filter="url(#gcGlowCyan)"/>
            <circle cx="481.5" cy="528.5" r="2.2" fill="#0f172a" stroke="#64748b" stroke-width="0.9"/>
          </g>
        </g>

        <!-- 4. Heat Pump Conduit + Spinning Fan + Airflow Wisps -->
        <g data-gc-flow-hp style="${hasHp ? '' : 'display:none;'}">
          <path d="M 736 534 L 789 508 L 804 518" fill="none" stroke="#fb923c" stroke-opacity="0.26" stroke-width="3.0" stroke-linejoin="round" stroke-linecap="round"/>
          <path class="gc-flow-dash" style="--gc-dur:${hpFlowDur};${hpRunning ? '' : 'display:none;'}" d="M 736 534 L 789 508 L 804 518" fill="none" stroke="#fb923c" stroke-width="3.8" stroke-linejoin="round" filter="url(#gcGlowOrange)"/>
          <circle cx="804" cy="518" r="4" fill="#fb923c" opacity="0.9"/>
          <g transform="matrix(0.88, -0.44, 0, 0.96, 822.8, 529.6)">
            <circle cx="0" cy="0" r="13.2" fill="#131a24" stroke="#2d3848" stroke-width="1.2"/>
            <circle cx="0" cy="0" r="11.8" fill="#0d131c"/>
            <g class="gc-hp-rotor ${hpRunning ? '' : 'paused'}" style="--gc-fan-dur:${fanDur};">
              <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45"/>
              <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45" transform="rotate(120)"/>
              <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45" transform="rotate(240)"/>
              <circle cx="0" cy="0" r="3.1" fill="#334155" stroke="#94a3b8" stroke-width="0.7"/>
            </g>
            <circle cx="0" cy="0" r="10.4" fill="none" stroke="rgba(148,163,184,0.35)" stroke-width="0.65"/>
          </g>
          <g style="${hpRunning ? '' : 'display:none;'}" fill="none" stroke="#93c5fd" stroke-width="1.35">
            <path class="gc-hp-wisp" d="M 831 524 Q 842 528 852 533" style="--gc-air-dur:${airDur};animation-delay:0s;"/>
            <path class="gc-hp-wisp" d="M 826 534 Q 838 540 849 546" style="--gc-air-dur:${airDur};animation-delay:0.45s;"/>
          </g>
        </g>

        <!-- 5. Grid Feed (Bidirectional Export/Import) or Off-Grid Generator / Islanded Relay -->
        ${ogOn ? `
          <g data-gc-flow-grid>
            <path d="M 718 659 L 672 636 L 758 593 L 728 578 L 728 556" fill="none" stroke="#a855f7" stroke-opacity="0.44" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
            <path class="gc-flow-dash" style="${ogGenRunning ? '' : 'display:none;'}" d="M 718 659 L 672 636 L 758 593 L 728 578 L 728 556" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gcGlowPurple)"/>
            <circle cx="718" cy="659" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
          </g>
        ` : (ctx.isIslanded ? `
          <g data-gc-flow-grid>
            <path d="M 728 556 L 728 574 L 782 601" fill="none" stroke="#a855f7" stroke-width="3.2" stroke-linecap="round" filter="url(#gcGlowPurple)"/>
            <path d="M 822 622 L 874 648" fill="none" stroke="#64748b" stroke-width="2.6" stroke-dasharray="5 5" stroke-linecap="round"/>
            <line x1="782" y1="601" x2="814" y2="594" stroke="#c084fc" stroke-width="3.6" stroke-linecap="round" filter="url(#gcGlowPurple)"/>
            <circle cx="782" cy="601" r="4.5" fill="#c084fc"/>
            <circle cx="822" cy="622" r="4.5" fill="#475569" stroke="#a855f7" stroke-width="1.5"/>
          </g>
        ` : `
          <g data-gc-flow-grid>
            <path d="M 728 556 L 728 574 L 874 648" fill="none" stroke="${gridColor}" stroke-opacity="0.28" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
            <path class="gc-flow-dash ${isExporting ? '' : 'rev'}" style="${isExporting || isImporting ? '' : 'display:none;'}" d="M 728 556 L 728 574 L 874 648" fill="none" stroke="${gridColor}" stroke-width="4.4" stroke-linejoin="round" filter="${gridFilter}"/>
            <circle cx="878" cy="650" r="6" fill="rgba(15,23,42,0.9)" stroke="${gridColor}" stroke-width="2"/>
          </g>
        `)}
      `);

      return `
        <div class="gc-health-strip" style="padding:8px 12px;font-size:11.5px;">
          <span><span class="gc-dot" style="display:inline-block;background:#fbbf24;margin-right:5px;"></span>Solar <strong>${pvDaily.toFixed(1)} kWh</strong></span>
          <span><span class="gc-dot" style="display:inline-block;background:#38bdf8;margin-right:5px;"></span>Home <strong>${this._escHtml(_fmtWattsOrKw(ctx.homeKw))}</strong></span>
          <span><span class="gc-dot" style="display:inline-block;background:#4ade80;margin-right:5px;"></span>Today <strong>${this._escHtml(gridCostTxt)}</strong></span>
        </div>
        <div class="gc-flow-stage">
          <div class="gc-flow-canvas">
            ${layers.join('')}
            <svg class="gc-flow-svg" viewBox="0 0 1152 864" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
              <defs>
                <filter id="gcGlowAmber" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                </filter>
                <filter id="gcGlowCyan" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                </filter>
                <filter id="gcGlowGreen" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                </filter>
                <filter id="gcGlowOrange" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                </filter>
                <filter id="gcGlowPurple" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                </filter>
              </defs>
              ${svgScene}
            </svg>
            ${hasSolar ? `
              <div class="gc-fnode amber" style="top:3%;left:50%;transform:translateX(-50%);">
                <div class="gc-fn-lbl">Solar PV</div>
                <div class="gc-fn-val">${this._escHtml(_fmtWattsOrKw(ctx.pvKw))}</div>
                <div class="gc-fn-sub">${pvDaily.toFixed(1)} kWh today</div>
              </div>
            ` : ''}
            <div class="gc-fnode green" style="top:${hasHp ? '16%' : '22%'};right:8px;">
              <div class="gc-fn-lbl">Battery</div>
              <div class="gc-fn-val" style="color:#4ade80;">${hasSoc ? `${Math.round(ctx.soc)}%` : '—'} · ${this._escHtml(_fmtWattsOrKw(ctx.battKw))}</div>
              <div class="gc-fn-sub">${this._escHtml(ctx.battStateTxt)}${ctx.storedKwh !== null ? ` · ${ctx.storedKwh.toFixed(1)} kWh` : ''}</div>
            </div>
            ${hasHp ? `
              <div class="gc-fnode orange" style="top:46%;right:8px;">
                <div class="gc-fn-lbl">Heat Pump</div>
                <div class="gc-fn-val" style="color:#fb923c;">${this._escHtml(_fmtWattsOrKw(ctx.hpKw))}</div>
                <div class="gc-fn-sub">${hpRunning ? 'Running' : 'Standby'}</div>
              </div>
            ` : ''}
            ${hasEv ? `
              <div class="gc-fnode purple" style="bottom:8px;left:8px;">
                <div class="gc-fn-lbl">EV Charger</div>
                <div class="gc-fn-val">${this._escHtml(_fmtWattsOrKw(ctx.evKw))}</div>
                <div class="gc-fn-sub">${this._escHtml(ctx.evStatusShort)}</div>
              </div>
            ` : ''}
            <div class="gc-fnode" style="bottom:8px;left:50%;transform:translateX(-50%);border-color:rgba(226,232,240,0.42);">
              <div class="gc-fn-lbl">Home Load</div>
              <div class="gc-fn-val">${this._escHtml(_fmtWattsOrKw(ctx.homeKw))}</div>
              <div class="gc-fn-sub">Live power</div>
            </div>
            <div class="gc-fnode ${gridNodeCls}" style="bottom:8px;right:8px;">
              <div class="gc-fn-lbl">${ogOn ? 'Generator' : 'Grid'}</div>
              <div class="gc-fn-val" style="color:${gridValCol};">${this._escHtml(ogOn ? _fmtWattsOrKw(Number(ogGen.power_kw || 0)) : (ctx.isIslanded ? '0 W' : _fmtWattsOrKw(ctx.gridKw)))}</div>
              <div class="gc-fn-sub">${this._escHtml(gridRateSub)}</div>
            </div>
          </div>
        </div>
      `;
    }

    _renderTariffTabHtml(ctx) {
      const tf = this._readNativeTariffSummary(ctx.impP, ctx.expP);
      const nowHr = new Date().getHours();
      const hourlyBars = [];
      for (let h = 0; h < 24; h += 1) {
        const idx = h * 2;
        const rate = tf.slots[idx] ? tf.slots[idx].impP : (ctx.impP ?? 25);
        const maxR = Math.max(10, tf.maxP || 40);
        const hPct = Math.max(14, Math.min(100, Math.round((Math.max(0, rate) / maxR) * 100)));
        const isCheap = rate <= tf.cheapThreshold;
        const isNow = h === nowHr;
        const bg = isNow ? '#fbbf24' : (isCheap ? '#22c55e' : '#38bdf8');
        hourlyBars.push(`<div class="gc-bar" style="height:${hPct}%;background:${bg};${isNow ? 'outline:1px solid #fff;' : ''}" title="${String(h).padStart(2, '0')}:00 · ${this._formatRateMinor(rate, 1)}"></div>`);
      }

      const spendToday = _isStateLive(this._st('daily_electricity_spend'))
        ? this._num('daily_electricity_spend', null)
        : ctx.netToday;

      return `
        <div class="gc-grid">
          <div class="gc-tile">
            <div class="gc-ico-badge ico-amber">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="2" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Cost Today</div>
            <div class="gc-k-val gc-amber">${spendToday !== null ? this._escHtml(this._formatSignedMoney(spendToday, 2, false)) : '—'}</div>
            <div class="gc-k-sub">${ctx.netToday !== null ? `Net ${this._escHtml(this._formatSignedMoney(ctx.netToday, 2, false))}` : 'Native tariff billing'}</div>
          </div>
          <div class="gc-tile">
            <div class="gc-ico-badge ico-blue">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 11.6L12.4 3H4v8.4l8.6 8.6L21 11.6zM7.5 9a1.5 1.5 0 110-3 1.5 1.5 0 010 3z" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Unit Rate Now</div>
            <div class="gc-k-val">${ctx.impP !== null ? this._escHtml(this._formatRateMinor(ctx.impP, 1, true)) : '—'}</div>
            <div class="gc-k-sub">${tf.standingP !== null ? `Standing ${this._escHtml(this._formatRateMinor(tf.standingP, 1))}/day` : 'From your tariff'}</div>
          </div>
        </div>
        <div class="gc-tariff-card">
          <div class="gc-ev-top">
            <span class="gc-batt-name">${this._escHtml(tf.pairingLabel)}</span>
            <span class="gc-chip ok">Native Tariff</span>
          </div>
          <table class="gc-ttbl">
            <tr><th>Rate</th><th>Window</th><th>Price</th><th>Hrs</th></tr>
            <tr>
              <td><strong class="gc-ok">Cheap</strong></td>
              <td>${this._escHtml(tf.cheapRange)}</td>
              <td><strong>${tf.minP !== null ? this._escHtml(this._formatRateMinor(tf.minP, 1, true)) : '—'}</strong></td>
              <td>${tf.cheapHrs > 0 ? `${tf.cheapHrs}h` : '—'}</td>
            </tr>
            <tr>
              <td><strong class="gc-amber">Peak</strong></td>
              <td>${this._escHtml(tf.peakRange)}</td>
              <td><strong>${tf.maxP !== null ? this._escHtml(this._formatRateMinor(tf.maxP, 1, true)) : '—'}</strong></td>
              <td>${tf.peakHrs > 0 ? `${tf.peakHrs}h` : '—'}</td>
            </tr>
            ${!ctx.hideExport && ctx.expP !== null ? `
              <tr>
                <td><strong class="gc-cyan">Export</strong></td>
                <td>Active rate</td>
                <td><strong>${this._escHtml(this._formatRateMinor(ctx.expP, 1, true))}</strong></td>
                <td>—</td>
              </tr>
            ` : ''}
            ${tf.standingP !== null ? `
              <tr>
                <td class="gc-muted">Standing</td>
                <td class="gc-muted">Daily fixed</td>
                <td>${this._escHtml(this._formatRateMinor(tf.standingP, 1))}/day</td>
                <td>—</td>
              </tr>
            ` : ''}
          </table>
          <div class="gc-bars">${hourlyBars.join('')}</div>
          <div style="font-size:10px;color:var(--giq-text-mid);margin-top:5px;">00:00 → 24:00 Import Curve · Amber = current hour · Green = off-peak</div>
        </div>
      `;
    }

    _render() {
      if (!this._config || !this._hass) return;
      const soc = _isStateLive(this._st('battery_soc')) ? Math.max(0, Math.min(100, this._num('battery_soc', 0))) : null;
      const battKw = this._readBatteryPowerKw();
      const gridKw = this._readKw('grid_power');
      const pvKw = Math.max(0, this._readKw('pv_power'));
      const homeKw = Math.max(0, this._readKw('home_power'));
      const hpKw = Math.max(0, this._readKw('heat_pump_power'));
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
      const monitorOnly = this._isMonitorOnlyMode();
      const hideExport = Boolean(this._config.hide_export);
      const activeOv = this._getActiveOverride();
      const isBackup = Boolean(activeOv && activeOv.preset === 'storm_prep');
      const isAway = Boolean(activeOv && activeOv.preset === 'holiday_away');

      const battStateTxt = battKw > 0.03 ? 'Charging' : (battKw < -0.03 ? 'Discharging' : 'Idle');
      const battValCls = battKw > 0.03 ? 'gc-cyan' : (battKw < -0.03 ? 'gc-amber' : '');
      const gridPos = this._num('grid_switch_position', 3);
      const isIslanded = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.supports_island_mode && gridPos === 2);
      const gridSub = isIslanded ? 'Islanded' : (gridKw > 0.03 ? 'Importing' : (gridKw < -0.03 ? 'Exporting' : 'Balanced'));
      const gridCls = isIslanded ? 'gc-muted' : (gridKw > 0.03 ? 'gc-err' : 'gc-ok');

      const tile4 = this._computeTile4Numeric(this._config.tile_4, pvKw, homeKw);
      const health = this._computeHealthMeta();

      const hasEv = Boolean(this._config.show_ev_card !== false && this._wsMeta && this._wsMeta.features && this._wsMeta.features.ev);
      const evSt = hasEv ? this._st('ev_status_sensor') : null;
      const evAttrs = (evSt && evSt.attributes) || {};
      const evKw = hasEv
        ? Math.max(0, evAttrs.ev_power_kw != null ? Number(evAttrs.ev_power_kw) : this._readKw('ev_power'))
        : 0;
      const evName = (this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.charger1_name) || 'EV Charger';
      const evStatusRaw = hasEv ? String((evSt && evSt.state) || evAttrs.charger_raw_status || '').trim() : '';
      const evCharging = hasEv && (Boolean(evAttrs.charger_charging) || evKw >= 0.1);
      const hasConnAttr = Object.prototype.hasOwnProperty.call(evAttrs, 'charger_connected');
      const evPlugged = hasEv && (
        evCharging
        || (hasConnAttr
          ? Boolean(evAttrs.charger_connected)
          : (Boolean(evStatusRaw)
            && !/(disconnect|disconnected|unplug|unplugged|empty|idle|offline|none|unknown|unavailable)/i.test(evStatusRaw)
            && /(charging|plugged|connected|waiting)/i.test(evStatusRaw)))
      );
      const evVehNameRaw = String(evAttrs.detected_vehicle_name || '').trim();
      const evVehName = (evPlugged && evVehNameRaw && !/^(disconnected|unplugged|none|unknown|empty)$/i.test(evVehNameRaw)) ? evVehNameRaw : '';
      const evSocPct = (evPlugged && evAttrs.vehicle_soc_pct != null && Number.isFinite(Number(evAttrs.vehicle_soc_pct)))
        ? Math.round(Number(evAttrs.vehicle_soc_pct))
        : null;
      const evStatusShort = evCharging ? 'Charging' : (evPlugged ? 'Plugged In' : 'Unplugged');
      const evSessionKwh = Number(evAttrs.session_kwh || 0);
      const evSubText = evCharging
        ? [evSocPct !== null ? `${evSocPct}%` : '', evSessionKwh > 0.05 ? `${evSessionKwh.toFixed(1)} kWh` : 'Charging active'].filter(Boolean).join(' · ')
        : (evPlugged
          ? [evSocPct !== null ? `${evSocPct}%` : '', evSessionKwh > 0.05 ? `Session ${evSessionKwh.toFixed(1)} kWh` : 'Ready for next cheap window'].filter(Boolean).join(' · ')
          : 'No vehicle plugged in');

      // Automatic Dual EV Wallbox (Bay 2) support
      const evMeta = (this._wsMeta && this._wsMeta.ev_meta) || {};
      const hasDualEv = Boolean(hasEv && (evAttrs.dual_ev_enabled || evMeta.dual_ev_enabled));
      const bay2Raw = (evAttrs.bay2 && typeof evAttrs.bay2 === 'object') ? evAttrs.bay2 : {};
      const ev2Name = String(bay2Raw.name || evMeta.charger2_name || 'Wallbox 02');
      const ev2Kw = hasDualEv ? Math.max(0, Number(bay2Raw.power_kw || 0)) : 0;
      const ev2Charging = hasDualEv && (Boolean(bay2Raw.charging) || ev2Kw >= 0.1);
      const ev2Plugged = hasDualEv && (ev2Charging || Boolean(bay2Raw.connected));
      const ev2VehRaw = String(bay2Raw.vehicle_name || '').trim();
      const ev2VehName = (ev2Plugged && ev2VehRaw && !/^(disconnected|unplugged|none|unknown|empty)$/i.test(ev2VehRaw)) ? ev2VehRaw : '';
      const ev2SocPct = (ev2Plugged && bay2Raw.vehicle_soc_pct != null && Number.isFinite(Number(bay2Raw.vehicle_soc_pct)))
        ? Math.round(Number(bay2Raw.vehicle_soc_pct))
        : null;
      const ev2StatusShort = ev2Charging ? 'Charging' : (ev2Plugged ? 'Plugged In' : 'Unplugged');
      const ev2SessionKwh = Number(bay2Raw.session_kwh || 0);
      const ev2SubText = ev2Charging
        ? [ev2SocPct !== null ? `${ev2SocPct}%` : '', ev2SessionKwh > 0.05 ? `${ev2SessionKwh.toFixed(1)} kWh` : 'Charging active'].filter(Boolean).join(' · ')
        : (ev2Plugged
          ? [ev2SocPct !== null ? `${ev2SocPct}%` : '', ev2SessionKwh > 0.05 ? `Session ${ev2SessionKwh.toFixed(1)} kWh` : 'Ready for next cheap window'].filter(Boolean).join(' · ')
          : 'No vehicle plugged in');
      const totalEvKwFlow = hasDualEv
        ? Math.max(0, evAttrs.total_ev_power_kw != null ? Number(evAttrs.total_ev_power_kw) : (evKw + ev2Kw))
        : evKw;
      const flowEvCharging = evCharging || ev2Charging;
      const flowEvPlugged = evPlugged || ev2Plugged;
      const flowEvStatusShort = flowEvCharging ? 'Charging' : (flowEvPlugged ? 'Plugged In' : 'Unplugged');

      const showFlowTab = this._config.show_flow_tab !== false;
      const showTariffTab = this._config.show_tariff_tab !== false;
      const availTabs = ['overview'];
      if (showFlowTab) availTabs.push('flow');
      if (showTariffTab) availTabs.push('tariff');
      if (!availTabs.includes(this._activeTab)) this._activeTab = 'overview';

      const ringPct = soc !== null ? soc : 0;
      const radius = 33;
      const circ = 2 * Math.PI * radius;
      const offset = circ * (1 - ringPct / 100);
      const ringColor = _socRingColor(soc);

      const confirmLabels = {
        backup: isBackup ? 'Cancel Backup mode and return to normal plan?' : 'Enable Backup mode (charge to 100%, hold 80% reserve)?',
        away: isAway ? 'Cancel Away mode and return to normal plan?' : 'Enable Away mode (low load & frost-safe defaults)?',
        pause: isPaused ? 'Resume automated GridIQ control?' : 'Pause GridIQ control and restore saved settings?',
        safe: shState.active ? 'Turn off Shadow Mode and enable live control?' : 'Turn on Shadow Mode (read-only observation)?',
      };

      const ctrlChip = monitorOnly
        ? "Device's own control"
        : (isPaused ? 'Paused' : (shState.active ? 'Read-only learning' : (isBackup ? 'Backup mode' : (isAway ? 'Away mode' : 'GridIQ Auto'))));

      const limitsTxt = `Battery limits ${Math.round(minFloorPct)}–${Math.round(maxGridSoc)}%`;
      const maxTxt = (maxChgKw > 0 || maxExpKw > 0)
        ? ` · max ${maxChgKw > 0 ? `${maxChgKw.toFixed(1)} kW in` : '—'}${!hideExport && maxExpKw > 0 ? ` / ${maxExpKw.toFixed(1)} kW out` : ''}`
        : '';

      const sb = this._wsMeta && this._wsMeta.secondary_battery;
      const secBattHtml = sb && sb.enabled
        ? `<div class="gc-ev-card" style="padding:9px 12px;">
            <div class="gc-ev-top">
              <span class="gc-batt-name"><span class="gc-dot" style="background:${sb.online ? '#38bdf8' : '#f87171'}"></span>${this._escHtml(sb.name || 'Secondary Battery')}</span>
              <span class="gc-chip">${this._escHtml(sb.role_status || (sb.online ? 'Ready' : 'Offline'))}</span>
            </div>
            <div class="gc-batt-meta">${sb.soc_pct != null ? `${Math.round(Number(sb.soc_pct))}%` : '—'} · ${Number(sb.capacity_kwh || 0).toFixed(1)} kWh · ${this._escHtml(_fmtWattsOrKw(Number(sb.battery_power_kw || 0)))}</div>
          </div>`
        : '';

      const ctx = {
        soc, battKw, gridKw, pvKw, homeKw, hpKw, capKwh, storedKwh, impP, expP,
        netToday, saved30, battStateTxt, isIslanded, hideExport,
        evKw: totalEvKwFlow, evPlugged: flowEvPlugged, evCharging: flowEvCharging, evStatusShort: flowEvStatusShort,
      };

      const wallboxFallbackSvg = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4H7a2 2 0 00-2 2v14h11V6a2 2 0 00-2-2zm-2 9h-2v3l-2.5-4h2V9l2.5 4zm7-5.5a1.5 1.5 0 00-1.5 1.5v5a1 1 0 01-2 0V11h-1v3a2 2 0 004 0V9.5h.5a1 1 0 001-1V7a1 1 0 00-1-1h-1v1.5z" fill="currentColor"/></svg>';
      const renderEvBayCard = (bayName, vehName, plugged, charging, kw, statusTxt, subTxt, testAttr) => {
        const carImg = plugged ? `<img src="${_resolveCompactEvCarAsset(vehName)}" alt="${this._escHtml(vehName || 'Connected EV')}" />` : wallboxFallbackSvg;
        const titleTxt = vehName ? `${bayName} · ${vehName}` : bayName;
        return `
          <div class="gc-ev-card" ${testAttr}>
            <div class="gc-ev-row">
              <div class="gc-ev-thumb">${carImg}</div>
              <div class="gc-ev-body">
                <div class="gc-ev-top">
                  <span class="gc-batt-name">${this._escHtml(titleTxt)}</span>
                  <span class="gc-chip ${charging || plugged ? 'ok' : ''}">${this._escHtml(statusTxt)}</span>
                </div>
                <div class="gc-ev-top">
                  <span class="gc-ev-val">${this._escHtml(_fmtWattsOrKw(kw))}</span>
                  <span class="gc-batt-meta">${this._escHtml(subTxt)}</span>
                </div>
              </div>
            </div>
          </div>
        `;
      };

      const overviewHtml = `
        ${!monitorOnly ? `
          <div class="gc-pills">
            <button type="button" class="gc-pill${isBackup ? ' is-active' : ''}${this._pendingPill === 'backup' ? ' is-confirm' : ''}" data-gc-pill="backup">⚡ Backup</button>
            <button type="button" class="gc-pill${isAway ? ' is-active' : ''}${this._pendingPill === 'away' ? ' is-confirm' : ''}" data-gc-pill="away">✈ Away</button>
            <button type="button" class="gc-pill${isPaused ? ' is-warn' : ''}${this._pendingPill === 'pause' ? ' is-confirm' : ''}" data-gc-pill="pause">${isPaused ? '▶ Resume' : '⏸ Pause'}</button>
            <button type="button" class="gc-pill${shState.active ? ' is-warn' : ''}${this._pendingPill === 'safe' ? ' is-confirm' : ''}" data-gc-pill="safe">👁 Safe</button>
          </div>
        ` : ''}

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
            <div class="gc-ico-badge ico-amber">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Battery Flow</div>
            <div class="gc-k-val ${battValCls}">${this._escHtml(_fmtWattsOrKw(battKw))}</div>
            <div class="gc-k-sub">${this._escHtml(battStateTxt)}</div>
          </div>

          <div class="gc-tile">
            <div class="gc-ico-badge ico-green">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="4" width="10" height="17" rx="2" fill="currentColor"/><rect x="9.5" y="2" width="5" height="2.2" rx="0.8" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Stored Energy</div>
            <div class="gc-k-val">${storedKwh !== null ? `${storedKwh.toFixed(1)} kWh` : (soc !== null ? `${soc.toFixed(0)}%` : '—')}</div>
            <div class="gc-k-sub">${soc !== null && capKwh > 0 ? `${soc.toFixed(0)}% of ${capKwh.toFixed(1)} kWh` : (soc !== null ? 'Capacity not set' : 'SoC unavailable')}</div>
          </div>

          <div class="gc-tile">
            <div class="gc-ico-badge ${tile4.badgeCls}">${tile4.icon}</div>
            <div class="gc-k-lbl">${this._escHtml(tile4.label)}</div>
            <div class="gc-k-val ${tile4.valCls}">${this._escHtml(tile4.value)}</div>
            <div class="gc-k-sub">${this._escHtml(tile4.sub)}</div>
          </div>

          <div class="gc-tile">
            <div class="gc-ico-badge ico-cyan">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2L9 22h2l.6-4h.8l.6 4h2L12 2zm-5 7h10l-1 2H8L7 9zm-1 4h12l-1 2H7l-1-2z" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Grid</div>
            <div class="gc-k-val ${gridCls}">${this._escHtml(isIslanded ? '0 W' : _fmtWattsOrKw(gridKw))}</div>
            <div class="gc-k-sub">${this._escHtml(gridSub)}</div>
          </div>

          <div class="gc-tile">
            <div class="gc-ico-badge ico-emerald">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 100 18 9 9 0 000-18zm.8 5v1.1c1.3.2 2.2 1 2.3 2.2h-1.6c-.1-.5-.5-.9-1.2-.9-.7 0-1.2.3-1.2.8 0 .5.4.8 1.5 1.1 1.6.4 2.6 1 2.6 2.5 0 1.2-.9 2.1-2.4 2.3V18h-1.5v-1.1c-1.4-.2-2.4-1.1-2.5-2.4h1.6c.1.6.6 1.1 1.5 1.1.8 0 1.3-.3 1.3-.9 0-.5-.4-.8-1.5-1.1-1.5-.4-2.6-1-2.6-2.4 0-1.2.9-2 2.2-2.2V8h1.5z" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">${monitorOnly && netToday !== null ? 'Cost Today' : '30d Saved'}</div>
            <div class="gc-k-val ${monitorOnly && netToday !== null ? 'gc-cyan' : (saved30 >= 0 ? 'gc-ok' : 'gc-err')}">${monitorOnly && netToday !== null ? this._escHtml(this._formatSignedMoney(netToday, 2, false)) : this._escHtml(this._formatSignedMoney(saved30, 2, false))}</div>
            <div class="gc-k-sub">${monitorOnly ? (saved30 > 0 ? `30d saved ${this._escHtml(this._formatSignedMoney(saved30, 2, false))}` : 'From your tariff') : (netToday !== null ? `Net today ${this._escHtml(this._formatSignedMoney(netToday, 2, false))}` : 'vs basic timer')}</div>
          </div>

          <div class="gc-tile">
            <div class="gc-ico-badge ico-blue">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 11.6L12.4 3H4v8.4l8.6 8.6L21 11.6zM7.5 9a1.5 1.5 0 110-3 1.5 1.5 0 010 3z" fill="currentColor"/></svg>
            </div>
            <div class="gc-k-lbl">Price Now</div>
            <div class="gc-k-val">${impP !== null ? this._escHtml(this._formatRateMinor(impP, 1, true)) : '—'}</div>
            <div class="gc-k-sub">${!hideExport && expP !== null ? `Export ${this._escHtml(this._formatRateMinor(expP, 1, true))}` : 'From your tariff'}</div>
          </div>
        </div>

        <div class="gc-sec-hdr">${hasEv ? (hasDualEv ? 'Battery &amp; EV Chargers' : 'Battery &amp; EV Charger') : 'Battery'}</div>
        <div class="gc-batt-card">
          <div class="gc-batt-top">
            <div class="gc-ring-wrap">
              <svg viewBox="0 0 82 82" aria-hidden="true">
                <circle cx="41" cy="41" r="${radius}" fill="none" stroke="var(--giq-surf-2)" stroke-width="7"></circle>
                <circle cx="41" cy="41" r="${radius}" fill="none" stroke="${ringColor}" stroke-width="7" stroke-linecap="round"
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
              <div class="gc-batt-state">${this._escHtml(battStateTxt)}${Math.abs(battKw) >= 0.01 ? ` · ${this._escHtml(_fmtWattsOrKw(battKw))}` : ''}</div>
              <div class="gc-batt-meta">${storedKwh !== null ? `${storedKwh.toFixed(1)} kWh of ${capKwh.toFixed(1)} kWh` : 'Usable capacity not configured'}${this._escHtml(maxTxt)}</div>
              <div class="gc-chips">
                <span class="gc-chip">${this._escHtml(ctrlChip)}</span>
                ${!monitorOnly ? `<span class="gc-chip"><span class="gc-dot" style="background:${isPaused ? '#f59e0b' : '#38bdf8'}"></span>Mode: ${this._escHtml(essMode)}</span>` : ''}
                <span class="gc-chip">${this._escHtml(limitsTxt)}</span>
                ${Number.isFinite(packTemp) ? `<span class="gc-chip">${packTemp.toFixed(0)}°C</span>` : ''}
                ${monitorOnly ? `<span class="gc-chip warn">Monitor only</span>` : (shState.active ? `<span class="gc-chip warn">Shadow Mode</span>` : '')}
              </div>
            </div>
          </div>
          <div class="gc-bar-track"><div class="gc-bar-fill" style="width:${ringPct.toFixed(1)}%;background:${ringColor}"></div></div>
        </div>

        ${secBattHtml}

        ${hasEv ? renderEvBayCard(evName, evVehName, evPlugged, evCharging, evKw, evStatusShort, evSubText, 'data-gc-ev-bay="1"') : ''}
        ${hasDualEv ? renderEvBayCard(ev2Name, ev2VehName, ev2Plugged, ev2Charging, ev2Kw, ev2StatusShort, ev2SubText, 'data-gc-ev-bay="2"') : ''}

        <div class="gc-health-strip" data-gc-health-strip>
          <div class="gc-health-left">
            <div class="gc-ico-badge ${health.badgeCls}" style="margin:0;flex-shrink:0;">${health.icon}</div>
            <div class="gc-health-txt">
              <div class="gc-health-title">System Health · <span class="${health.cls}">${this._escHtml(health.status)}</span></div>
              <div class="gc-health-sub">${this._escHtml(health.sub)}</div>
            </div>
          </div>
          <button type="button" class="gc-gear" data-gc-gear="1" title="Open GridIQ settings" aria-label="Open GridIQ settings">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19.4 13a7.9 7.9 0 000-2l2.1-1.6-2-3.5-2.5 1a8 8 0 00-1.7-1L15 3.2h-4l-.4 2.7a8 8 0 00-1.7 1l-2.5-1-2 3.5L6.5 11a7.9 7.9 0 000 2l-2.1 1.6 2 3.5 2.5-1a8 8 0 001.7 1l.4 2.7h4l.4-2.7a8 8 0 001.7-1l2.5 1 2-3.5L19.4 13zM12 15.5a3.5 3.5 0 110-7 3.5 3.5 0 010 7z" fill="currentColor"/></svg>
          </button>
        </div>
      `;

      const bodyHtml = this._activeTab === 'flow'
        ? this._renderFlowTabHtml(ctx)
        : (this._activeTab === 'tariff' ? this._renderTariffTabHtml(ctx) : overviewHtml);

      this.shadowRoot.innerHTML = `
        <style>${this._sharedStyles()}${this._compactStyles()}</style>
        <div class="card">
          <div class="gc-wrap">
            <div class="gc-head">
              <div class="gc-brand"><span class="gc-brand-badge">IQ</span><span>GridIQ</span>${monitorOnly && availTabs.length === 1 ? '<span class="gc-chip warn" style="margin-left:4px;">Monitor Only</span>' : ''}</div>
              ${availTabs.length > 1 ? `
                <div class="gc-tabs">
                  <button type="button" class="gc-tab${this._activeTab === 'overview' ? ' active' : ''}" data-gc-tab="overview">Overview</button>
                  ${showFlowTab ? `<button type="button" class="gc-tab${this._activeTab === 'flow' ? ' active' : ''}" data-gc-tab="flow">Flow</button>` : ''}
                  ${showTariffTab ? `<button type="button" class="gc-tab${this._activeTab === 'tariff' ? ' active' : ''}" data-gc-tab="tariff">Tariff</button>` : ''}
                </div>
              ` : ''}
            </div>
            ${bodyHtml}
          </div>
        </div>
      `;

      this.shadowRoot.querySelectorAll('[data-gc-tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._activeTab = btn.dataset.gcTab || 'overview';
          this._lastWatchedSig = '';
          this._render();
        });
      });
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
      this.shadowRoot.querySelectorAll('[data-gc-gear]').forEach((gear) => {
        gear.addEventListener('click', () => {
          window.history.pushState(null, '', '/config/integrations/integration/gridiq');
          window.dispatchEvent(new Event('location-changed'));
        });
      });
    }
  }

  if (!customElements.get('gridiq-compact-card-editor')) {
    customElements.define('gridiq-compact-card-editor', GridIQCompactCardEditor);
  }
  if (!customElements.get('gridiq-compact-card')) {
    customElements.define('gridiq-compact-card', GridIQCompactCard);
  }
}
