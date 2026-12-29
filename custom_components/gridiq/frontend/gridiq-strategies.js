/**
 * GridIQ Custom Dashboard & Community Section Strategies
 *
 * Registers in `window.customStrategies` alongside (never replacing) `window.customCards`:
 *   - Dashboard Strategy (`strategyType: "dashboard"`, HA 2026.5+ Community dashboards):
 *       type: "gridiq"  -> <ll-strategy-dashboard-gridiq>
 *       Default title: "GridIQ Energy", default icon: "gridiq:logo"
 *       Lightweight checkbox visual editor: <gridiq-dashboard-strategy-editor>
 *   - Community Section Strategies (`strategyType: "section"`, HA 2026.11+ Community sections):
 *       type: "gridiq-energy-quick"  -> <ll-strategy-section-gridiq-energy-quick>
 *       type: "gridiq-thermal-quick" -> <ll-strategy-section-gridiq-thermal-quick>
 *       type: "gridiq-ev-quick"      -> <ll-strategy-section-gridiq-ev-quick>
 *       Shared compact visual editor: <gridiq-section-strategy-editor>
 *
 * Zero third-party card dependencies: generated sections use only built-in Home Assistant
 * `heading`, `tile`, and `markdown` cards, while dashboard views reuse GridIQ's existing cards.
 */

const DOCS_URL = 'https://github.com/CTRDevelopments/gridiq/blob/main/docs/USER_GUIDE.md';
const CONFIG_CACHE_TTL_MS = 5000;

let _cachedConfigPromise = null;
let _cachedConfigTs = 0;

function _escHtml(val) {
  return String(val == null ? '' : val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function _fireConfigChanged(el, nextConfig) {
  el.dispatchEvent(
    new CustomEvent('config-changed', {
      detail: { config: nextConfig },
      bubbles: true,
      composed: true,
    })
  );
}

async function _fetchGridIQMeta(hass) {
  if (!hass || typeof hass.callWS !== 'function') return null;
  const now = Date.now();
  if (_cachedConfigPromise && (now - _cachedConfigTs) < CONFIG_CACHE_TTL_MS) {
    return _cachedConfigPromise;
  }
  _cachedConfigTs = now;
  _cachedConfigPromise = hass
    .callWS({ type: 'gridiq/get_config' })
    .then((res) => (res && typeof res === 'object' ? res : null))
    .catch(() => null);
  return _cachedConfigPromise;
}

const FALLBACK_SUFFIX_MAP = {
  battery_soc: ['sensor.', ['_battery_soc', '_home_battery_soc']],
  battery_power: ['sensor.', ['_battery_power']],
  solar_power: ['sensor.', ['_solar_pv_power', '_pv_power']],
  grid_power: ['sensor.', ['_total_grid_power', '_grid_power']],
  home_power: ['sensor.', ['_total_home_power', '_home_power']],
  net_cost_today: ['sensor.', ['_daily_net_electricity_cost']],
  shadow_mode: ['switch.', ['_shadow_mode', '_shadow_mode_read_only_learning']],
  control_scope: ['select.', ['_control_scope', '_inverter_control_scope']],
  dispatcher_enable: ['switch.', ['_dispatcher_enable', '_dispatcher']],
  predicted_hp: ['sensor.', ['_predicted_heat_pump_load', '_predicted_heatpump_load']],
  home_htc: ['sensor.', ['_house_heat_loss_rate', '_home_htc']],
  active_target_temp: ['sensor.', ['_active_target_temperature', '_active_target_temp']],
  mpc_master_switch: ['switch.', ['_mpc_ai_flow_control', '_mpc_master_switch']],
  coupled_thermal_execute: ['switch.', ['_coupled_thermal_auto_execute']],
  coupled_max_boost_c: ['number.', ['_coupled_max_pre_heat_boost']],
  coupled_max_coast_c: ['number.', ['_coupled_max_peak_coast']],
  coupled_min_saving_gbp: ['number.', ['_coupled_min_daily_saving']],
  ev_status_sensor: ['sensor.', ['_ev_charging_status']],
  ev_mode: ['select.', ['_ev_charge_mode']],
  ev_smart_slot_hours: ['sensor.', ['_ev_smart_slot_hours_used', '_ev_smart_slot_hours_today', '_ev_iog_smart_hours_used']],
  ev1_target_soc: ['number.', ['_ev_vehicle_1_target_soc']],
  ev2_target_soc: ['number.', ['_ev_vehicle_2_target_soc']],
  ev_boost_amps: ['number.', ['_ev_boost_charge_current']],
  ev_automation_enable: ['switch.', ['_ev_automation_enable']],
};

function _resolveEntity(key, meta, hass) {
  if (meta && meta.entities && meta.entities[key]) {
    const eid = String(meta.entities[key]);
    if (!hass || !hass.states || hass.states[eid]) return eid;
  }
  const spec = FALLBACK_SUFFIX_MAP[key];
  if (!spec || !hass || !hass.states) return '';
  const [prefix, suffixes] = spec;
  const allIds = Object.keys(hass.states);
  for (const sfx of suffixes) {
    const match = allIds.find((id) => id.startsWith(prefix) && id.includes('gridiq') && id.endsWith(sfx));
    if (match) return match;
  }
  for (const sfx of suffixes) {
    const match = allIds.find((id) => id.startsWith(prefix) && id.endsWith(sfx));
    if (match) return match;
  }
  return '';
}

function _inferFeatures(meta, hass) {
  const f = (meta && meta.features) || null;
  if (f) {
    return {
      inverter_battery: Boolean(f.inverter_battery),
      solar_pv: Boolean(f.solar_pv),
      heat_pump: Boolean(f.heat_pump),
      ev: Boolean(f.ev),
      offgrid_mode: Boolean(f.offgrid_mode),
    };
  }
  const hasHp = Boolean(_resolveEntity('predicted_hp', meta, hass) || _resolveEntity('home_htc', meta, hass));
  const hasEv = Boolean(_resolveEntity('ev_status_sensor', meta, hass) || _resolveEntity('ev_mode', meta, hass));
  const hasInv = Boolean(_resolveEntity('grid_power', meta, hass) || _resolveEntity('shadow_mode', meta, hass));
  const hasPv = Boolean(_resolveEntity('solar_power', meta, hass));
  return {
    inverter_battery: hasInv || (!hasHp && !hasEv),
    solar_pv: hasPv,
    heat_pump: hasHp,
    ev: hasEv,
    offgrid_mode: false,
  };
}

function _pickKioskCardType(features) {
  const hasInv = features.inverter_battery;
  const hasHp = features.heat_pump;
  const hasEv = features.ev;
  if (hasInv && hasHp && hasEv) return 'custom:gridiq-kiosk-all-card';
  if (hasInv && hasHp) return 'custom:gridiq-kiosk-energy-thermal-card';
  if (hasInv && hasEv) return 'custom:gridiq-kiosk-energy-ev-card';
  if (hasHp && hasEv) return 'custom:gridiq-kiosk-thermal-ev-card';
  if (hasHp) return 'custom:gridiq-kiosk-thermal-card';
  if (hasEv) return 'custom:gridiq-kiosk-ev-card';
  return 'custom:gridiq-kiosk-energy-card';
}

function _tileCard(entity, name, extra = {}) {
  return {
    type: 'tile',
    entity,
    ...(name ? { name } : {}),
    ...extra,
  };
}

const DEFAULT_VIEW_ORDER = ['overview', 'simple', 'thermal', 'ev', 'all', 'kiosk', 'glance'];

const VIEW_META = {
  overview: {
    label: 'Overview Tab',
    sub: 'Always included — picks your main GridIQ card automatically',
    toggleKey: null,
  },
  simple: {
    label: 'Simple Energy Tab',
    sub: 'Mobile-friendly Energy & Battery card with 2-tap safety pills and System Health',
    toggleKey: 'include_simple',
  },
  thermal: {
    label: 'Heat Pump Tab',
    sub: 'Shown automatically when Heat Pump is enabled',
    toggleKey: 'include_thermal',
  },
  ev: {
    label: 'EV Charging Tab',
    sub: 'Shown automatically when EV Charging is enabled',
    toggleKey: 'include_ev',
  },
  all: {
    label: 'All-in-One Board Tab (3-Column Full View)',
    sub: 'Interactive Energy, Heat Pump & EV cards side by side with all data visible',
    toggleKey: 'include_all_board',
  },
  kiosk: {
    label: 'Wall Tablet (Kiosk) Tab',
    sub: 'Header-free combined view for wall displays',
    toggleKey: 'include_kiosk',
  },
  glance: {
    label: 'At a Glance Tab',
    sub: 'Phone-friendly Sections view using Community blocks',
    toggleKey: 'include_glance',
  },
};

function _normalizeViewOrder(rawOrder) {
  const out = [];
  if (Array.isArray(rawOrder)) {
    rawOrder.forEach((entry) => {
      const id = String(entry || '').trim().toLowerCase();
      if (DEFAULT_VIEW_ORDER.includes(id) && !out.includes(id)) {
        out.push(id);
      }
    });
  }
  DEFAULT_VIEW_ORDER.forEach((id) => {
    if (!out.includes(id)) out.push(id);
  });
  return out;
}

function _isDefaultOrder(order) {
  return order.length === DEFAULT_VIEW_ORDER.length && order.every((id, idx) => id === DEFAULT_VIEW_ORDER[idx]);
}

function _editorBaseStyles() {
  return `
    :host { display: block; font-family: var(--paper-font-body1_-_font-family, inherit); color: var(--primary-text-color, #e5e7eb); }
    .gq-ed { display: flex; flex-direction: column; gap: 12px; padding: 6px 0; }
    .gq-field { display: flex; flex-direction: column; gap: 4px; }
    .gq-lbl { font-size: 12px; font-weight: 600; color: var(--secondary-text-color, #9ca3af); }
    .gq-inp, .gq-sel {
      box-sizing: border-box;
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid var(--divider-color, rgba(148,163,184,0.35));
      background: var(--card-background-color, rgba(17,24,39,0.65));
      color: var(--primary-text-color, #f3f4f6);
      font-size: 14px;
      font-family: inherit;
    }
    .gq-checks { display: flex; flex-direction: column; gap: 8px; padding-top: 2px; }
    .gq-check {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 8px 10px;
      border-radius: 10px;
      border: 1px solid var(--divider-color, rgba(148,163,184,0.22));
      background: var(--secondary-background-color, rgba(148,163,184,0.06));
      cursor: pointer;
      font-size: 13.5px;
      user-select: none;
    }
    .gq-check input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--primary-color, #03a9f4); cursor: pointer; flex-shrink: 0; }
    .gq-check-sub { display: block; font-size: 11.5px; color: var(--secondary-text-color, #9ca3af); margin-top: 1px; }
    .gq-lbl-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .gq-reset-btn {
      background: none;
      border: none;
      padding: 0 2px;
      color: var(--primary-color, #38bdf8);
      font-size: 11.5px;
      font-weight: 600;
      font-family: inherit;
      cursor: pointer;
    }
    .gq-reset-btn:hover { text-decoration: underline; }
    .gq-tab-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 9px;
      border-radius: 10px;
      border: 1px solid var(--divider-color, rgba(148,163,184,0.22));
      background: var(--secondary-background-color, rgba(148,163,184,0.06));
    }
    .gq-tab-row.is-off { opacity: 0.6; }
    .gq-tab-lbl {
      display: flex;
      align-items: center;
      gap: 10px;
      flex: 1 1 auto;
      min-width: 0;
      cursor: pointer;
      font-size: 13.5px;
      user-select: none;
    }
    .gq-tab-lbl input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--primary-color, #03a9f4); cursor: pointer; flex-shrink: 0; }
    .gq-tab-lbl input[type="checkbox"]:disabled { cursor: default; }
    .gq-tab-txt { min-width: 0; flex: 1 1 auto; }
    .gq-badge-first {
      display: inline-block;
      margin-left: 6px;
      padding: 1px 6px;
      border-radius: 999px;
      font-size: 10px;
      font-weight: 700;
      background: rgba(3, 169, 244, 0.16);
      color: var(--primary-color, #38bdf8);
      vertical-align: middle;
    }
    .gq-order-btns { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; }
    .gq-ord-btn {
      width: 30px;
      height: 30px;
      border-radius: 7px;
      border: 1px solid var(--divider-color, rgba(148,163,184,0.32));
      background: var(--card-background-color, rgba(17,24,39,0.55));
      color: var(--primary-text-color, #f3f4f6);
      font-size: 14px;
      font-weight: 700;
      line-height: 1;
      font-family: inherit;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 0;
    }
    .gq-ord-btn:hover:not(:disabled) { border-color: var(--primary-color, #03a9f4); color: var(--primary-color, #03a9f4); }
    .gq-ord-btn:disabled { opacity: 0.28; cursor: default; }
    .gq-note { font-size: 11.5px; color: var(--secondary-text-color, #9ca3af); line-height: 1.4; }
  `;
}

// =====================================================================
// Lightweight Visual Checkbox Editor for Dashboard Strategy
// =====================================================================
class GridIQDashboardStrategyEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = { type: 'custom:gridiq' };
    this._hass = null;
  }

  set hass(hass) {
    const prevThemesKey = this._themesKey || '';
    this._hass = hass;
    const nextThemesKey = hass && hass.themes && hass.themes.themes
      ? Object.keys(hass.themes.themes).sort().join('|')
      : '';
    if (nextThemesKey !== prevThemesKey) {
      this._themesKey = nextThemesKey;
      if (this.shadowRoot && this.shadowRoot.querySelector('.gq-ed')) {
        this._render();
      }
    }
  }

  setConfig(config) {
    this._config = { ...(config || { type: 'custom:gridiq' }) };
    this._render();
  }

  _updateField(key, value) {
    const next = { ...this._config, type: this._config.type || 'custom:gridiq', [key]: value };
    this._config = next;
    _fireConfigChanged(this, next);
  }

  _moveTab(tabId, delta) {
    const order = _normalizeViewOrder(this._config && this._config.view_order);
    const idx = order.indexOf(tabId);
    const targetIdx = idx + delta;
    if (idx < 0 || targetIdx < 0 || targetIdx >= order.length) return;
    const nextOrder = [...order];
    const tmp = nextOrder[idx];
    nextOrder[idx] = nextOrder[targetIdx];
    nextOrder[targetIdx] = tmp;
    this._updateField('view_order', nextOrder);
    this._render();
  }

  _render() {
    const cfg = this._config || {};
    const title = cfg.title !== undefined ? String(cfg.title) : 'GridIQ Energy';
    const layout = ['auto', 'boxed', 'onhw'].includes(cfg.visual_layout) ? cfg.visual_layout : 'auto';
    const curTheme = cfg.theme !== undefined && cfg.theme !== null ? String(cfg.theme) : '';
    const installedThemes = (this._hass && this._hass.themes && this._hass.themes.themes)
      ? Object.keys(this._hass.themes.themes).sort((a, b) => a.localeCompare(b))
      : [];
    const themeOptions = ['', 'default', ...installedThemes];
    if (curTheme && !themeOptions.includes(curTheme)) themeOptions.push(curTheme);

    const viewOrder = _normalizeViewOrder(cfg.view_order);
    const isDefaultOrd = _isDefaultOrder(viewOrder);
    const firstEnabledId = viewOrder.find((id) => {
      const meta = VIEW_META[id];
      return meta && (!meta.toggleKey || cfg[meta.toggleKey] !== false);
    }) || 'overview';

    const tabRowsHtml = viewOrder.map((id, idx) => {
      const meta = VIEW_META[id];
      if (!meta) return '';
      const isEnabled = !meta.toggleKey || cfg[meta.toggleKey] !== false;
      const isFirst = id === firstEnabledId;
      const chkAttr = meta.toggleKey
        ? `data-chk="${_escHtml(meta.toggleKey)}"${isEnabled ? ' checked' : ''}`
        : 'checked disabled';
      return `
        <div class="gq-tab-row${isEnabled ? '' : ' is-off'}">
          <label class="gq-tab-lbl">
            <input type="checkbox" ${chkAttr} />
            <span class="gq-tab-txt">
              <strong>${_escHtml(meta.label)}</strong>${isFirst ? '<span class="gq-badge-first">Landing</span>' : ''}
              <span class="gq-check-sub">${_escHtml(meta.sub)}</span>
            </span>
          </label>
          <div class="gq-order-btns">
            <button type="button" class="gq-ord-btn" data-move-up="${_escHtml(id)}" aria-label="Move ${_escHtml(meta.label)} up" title="Move up"${idx === 0 ? ' disabled' : ''}>&#8593;</button>
            <button type="button" class="gq-ord-btn" data-move-down="${_escHtml(id)}" aria-label="Move ${_escHtml(meta.label)} down" title="Move down"${idx === viewOrder.length - 1 ? ' disabled' : ''}>&#8595;</button>
          </div>
        </div>
      `;
    }).join('');

    this.shadowRoot.innerHTML = `
      <style>${_editorBaseStyles()}</style>
      <div class="gq-ed">
        <div class="gq-field">
          <label class="gq-lbl" for="gq-dash-title">Dashboard Title</label>
          <input id="gq-dash-title" class="gq-inp" type="text" value="${_escHtml(title)}" data-k="title" />
        </div>
        <div class="gq-field">
          <label class="gq-lbl" for="gq-dash-theme">Dashboard Theme</label>
          <select id="gq-dash-theme" class="gq-sel" data-k="theme">
            ${themeOptions.map((t) => {
              const lbl = t === '' ? 'Use Home Assistant default' : (t === 'default' ? 'Home Assistant Default' : t);
              return `<option value="${_escHtml(t)}"${curTheme === t ? ' selected' : ''}>${_escHtml(lbl)}</option>`;
            }).join('')}
          </select>
        </div>
        <div class="gq-field">
          <label class="gq-lbl" for="gq-dash-layout">Default 3D Layout</label>
          <select id="gq-dash-layout" class="gq-sel" data-k="visual_layout">
            <option value="auto"${layout === 'auto' ? ' selected' : ''}>Auto (Boxed on Desktop/Foldable, On-HW on Phones)</option>
            <option value="boxed"${layout === 'boxed' ? ' selected' : ''}>Boxed (Cards Beside / Below House)</option>
            <option value="onhw"${layout === 'onhw' ? ' selected' : ''}>On-Hardware (Compact Overlay Pills)</option>
          </select>
        </div>
        <div class="gq-field">
          <div class="gq-lbl-row">
            <span class="gq-lbl">Tabs &amp; Order</span>
            ${isDefaultOrd ? '' : '<button type="button" class="gq-reset-btn" data-reset-order="1">Reset default order</button>'}
          </div>
          <div class="gq-checks">${tabRowsHtml}</div>
        </div>
        <div class="gq-note">Use <strong>&#8593; / &#8595;</strong> to reorder tabs — whichever enabled tab sits first becomes the landing page (for example, move <strong>All-in-One</strong> to the top). Tabs for disabled modules stay hidden automatically, and all existing cards remain available in <strong>+ Add Card</strong>.</div>
      </div>
    `;

    const tInp = this.shadowRoot.querySelector('[data-k="title"]');
    if (tInp) {
      tInp.addEventListener('change', (e) => this._updateField('title', String(e.target.value || '').trim() || 'GridIQ Energy'));
    }
    const thSel = this.shadowRoot.querySelector('[data-k="theme"]');
    if (thSel) {
      thSel.addEventListener('change', (e) => this._updateField('theme', String(e.target.value || '')));
    }
    const lSel = this.shadowRoot.querySelector('[data-k="visual_layout"]');
    if (lSel) {
      lSel.addEventListener('change', (e) => this._updateField('visual_layout', String(e.target.value || 'auto')));
    }
    this.shadowRoot.querySelectorAll('[data-chk]').forEach((el) => {
      el.addEventListener('change', (e) => {
        this._updateField(el.dataset.chk, Boolean(e.target.checked));
        this._render();
      });
    });
    this.shadowRoot.querySelectorAll('[data-move-up]').forEach((btn) => {
      btn.addEventListener('click', () => this._moveTab(btn.dataset.moveUp, -1));
    });
    this.shadowRoot.querySelectorAll('[data-move-down]').forEach((btn) => {
      btn.addEventListener('click', () => this._moveTab(btn.dataset.moveDown, 1));
    });
    const resetBtn = this.shadowRoot.querySelector('[data-reset-order]');
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        this._updateField('view_order', [...DEFAULT_VIEW_ORDER]);
        this._render();
      });
    }
  }
}

// =====================================================================
// Lightweight Visual Checkbox Editor for Section Strategies
// =====================================================================
class GridIQSectionStrategyEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
    this._hass = null;
  }

  set hass(hass) {
    this._hass = hass;
  }

  setConfig(config) {
    this._config = { ...(config || {}) };
    this._render();
  }

  _updateField(key, value) {
    const next = { ...this._config, [key]: value };
    this._config = next;
    _fireConfigChanged(this, next);
  }

  _render() {
    const cfg = this._config || {};
    const stratType = String(cfg.type || '');
    const isThermal = stratType.includes('thermal');
    const title = cfg.title !== undefined ? String(cfg.title) : '';
    const incControls = cfg.include_controls !== false;
    const incAdvisor = cfg.include_advisor !== false;

    this.shadowRoot.innerHTML = `
      <style>${_editorBaseStyles()}</style>
      <div class="gq-ed">
        <div class="gq-field">
          <label class="gq-lbl" for="gq-sec-title">Section Heading</label>
          <input id="gq-sec-title" class="gq-inp" type="text" value="${_escHtml(title)}" placeholder="Default heading" data-k="title" />
        </div>
        <div class="gq-checks">
          <label class="gq-check">
            <input type="checkbox" data-chk="include_controls"${incControls ? ' checked' : ''} />
            <span><strong>Include Quick Controls</strong><span class="gq-check-sub">Show switches, mode dropdowns, or target sliders in this section</span></span>
          </label>
          ${isThermal ? `
          <label class="gq-check">
            <input type="checkbox" data-chk="include_advisor"${incAdvisor ? ' checked' : ''} />
            <span><strong>Show Strategy Advisor Summary</strong><span class="gq-check-sub">Compact card showing the winning 48h heating strategy when a tariff is configured</span></span>
          </label>` : ''}
        </div>
      </div>
    `;

    const tInp = this.shadowRoot.querySelector('[data-k="title"]');
    if (tInp) {
      tInp.addEventListener('change', (e) => this._updateField('title', String(e.target.value || '').trim()));
    }
    this.shadowRoot.querySelectorAll('[data-chk]').forEach((el) => {
      el.addEventListener('change', (e) => this._updateField(el.dataset.chk, Boolean(e.target.checked)));
    });
  }
}

// =====================================================================
// Dashboard Strategy: `custom:gridiq` (HA 2026.5+ Community dashboards)
// =====================================================================
class GridIQDashboardStrategy extends HTMLElement {
  static getCreateSuggestions(_hass) {
    return {
      title: 'GridIQ Energy',
      icon: 'gridiq:logo',
    };
  }

  static getConfigElement() {
    return document.createElement('gridiq-dashboard-strategy-editor');
  }

  static async generate(config, hass) {
    const cfg = config || {};
    const title = String(cfg.title || 'GridIQ Energy');
    const theme = cfg.theme !== undefined && cfg.theme !== null ? String(cfg.theme).trim() : '';
    const visualLayout = ['auto', 'boxed', 'onhw'].includes(cfg.visual_layout) ? cfg.visual_layout : 'auto';
    const meta = await _fetchGridIQMeta(hass);
    const features = _inferFeatures(meta, hass);

    const incSimple = cfg.include_simple !== false;
    const incAllBoard = cfg.include_all_board !== false;
    const incThermal = cfg.include_thermal !== false;
    const incEv = cfg.include_ev !== false;
    const incKiosk = cfg.include_kiosk !== false;
    const incGlance = cfg.include_glance !== false;
    const viewOrder = _normalizeViewOrder(cfg.view_order);

    const viewsById = {};
    let primaryKind = 'energy';
    if (!features.inverter_battery && features.heat_pump) {
      primaryKind = 'thermal';
    } else if (!features.inverter_battery && !features.heat_pump && features.ev) {
      primaryKind = 'ev';
    }

    if (primaryKind === 'energy') {
      viewsById.overview = {
        title: 'Overview',
        path: 'overview',
        icon: 'gridiq:energy',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-card',
            title: features.offgrid_mode ? 'GridIQ Off-Grid' : 'GridIQ Energy',
            visual_layout: visualLayout,
          },
        ],
      };
    } else if (primaryKind === 'thermal') {
      viewsById.overview = {
        title: 'Overview',
        path: 'overview',
        icon: 'gridiq:thermal',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-thermal-card',
            title: 'GridIQ Thermal',
            visual_layout: visualLayout,
          },
        ],
      };
    } else {
      viewsById.overview = {
        title: 'Overview',
        path: 'overview',
        icon: 'gridiq:ev',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-ev-card',
            title: 'GridIQ EV',
            visual_layout: visualLayout,
          },
        ],
      };
    }

    if (incSimple && features.inverter_battery) {
      viewsById.simple = {
        title: 'Simple',
        path: 'simple',
        icon: 'gridiq:simple',
        cards: [
          {
            type: 'custom:gridiq-compact-card',
            title: 'Home Battery',
            tile_4: 'health',
          },
        ],
      };
    }

    if (incThermal && features.heat_pump && primaryKind !== 'thermal') {
      viewsById.thermal = {
        title: 'Heat Pump',
        path: 'thermal',
        icon: 'gridiq:thermal',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-thermal-card',
            title: 'GridIQ Thermal',
            visual_layout: visualLayout,
          },
        ],
      };
    }

    if (incEv && features.ev && primaryKind !== 'ev') {
      viewsById.ev = {
        title: 'EV Charging',
        path: 'ev',
        icon: 'gridiq:ev',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-ev-card',
            title: 'GridIQ EV',
            visual_layout: visualLayout,
          },
        ],
      };
    }

    const activeModules = [];
    if (features.inverter_battery) activeModules.push('energy');
    if (features.heat_pump) activeModules.push('thermal');
    if (features.ev) activeModules.push('ev');

    if (incAllBoard && activeModules.length >= 2) {
      viewsById.all = {
        title: 'All-in-One',
        path: 'all',
        icon: 'gridiq:all',
        panel: true,
        cards: [
          {
            type: 'custom:gridiq-all-card',
            modules: activeModules,
            visual_layout: visualLayout === 'auto' ? 'boxed' : visualLayout,
          },
        ],
      };
    }

    if (incKiosk) {
      viewsById.kiosk = {
        title: 'Wall Tablet',
        path: 'kiosk',
        icon: 'gridiq:kiosk',
        panel: true,
        cards: [
          {
            type: _pickKioskCardType(features),
            visual_layout: visualLayout === 'auto' ? 'boxed' : visualLayout,
          },
        ],
      };
    }

    if (incGlance) {
      const sections = [];
      if (features.inverter_battery) {
        sections.push({
          strategy: {
            type: 'custom:gridiq-energy-quick',
            title: 'Energy Summary',
            include_controls: true,
          },
        });
      }
      if (features.heat_pump) {
        sections.push({
          strategy: {
            type: 'custom:gridiq-thermal-quick',
            title: 'Heat Pump & Advisor',
            include_controls: true,
            include_advisor: true,
          },
        });
      }
      if (features.ev) {
        sections.push({
          strategy: {
            type: 'custom:gridiq-ev-quick',
            title: 'EV Charging',
            include_controls: true,
          },
        });
      }
      if (sections.length) {
        viewsById.glance = {
          title: 'At a Glance',
          path: 'glance',
          icon: 'gridiq:glance',
          type: 'sections',
          max_columns: Math.min(3, sections.length),
          sections,
        };
      }
    }

    const views = [];
    viewOrder.forEach((id) => {
      if (viewsById[id]) views.push(viewsById[id]);
    });

    if (theme) {
      views.forEach((v) => { v.theme = theme; });
    }

    return {
      title,
      views,
    };
  }
}

// =====================================================================
// Section Strategy 1: `custom:gridiq-energy-quick`
// =====================================================================
class GridIQEnergySectionStrategy extends HTMLElement {
  static getStubConfig(_hass) {
    return {
      type: 'custom:gridiq-energy-quick',
      title: 'GridIQ Energy',
      include_controls: true,
    };
  }

  static getConfigElement() {
    return document.createElement('gridiq-section-strategy-editor');
  }

  static async generate(config, hass) {
    const cfg = config || {};
    const title = String(cfg.title || 'GridIQ Energy');
    const incControls = cfg.include_controls !== false;
    const meta = await _fetchGridIQMeta(hass);
    const features = _inferFeatures(meta, hass);
    const cards = [{ type: 'heading', heading: title, icon: 'gridiq:energy' }];

    const addIf = (key, name, extra = {}) => {
      const eid = _resolveEntity(key, meta, hass);
      if (eid) cards.push(_tileCard(eid, name, extra));
    };

    addIf('battery_soc', 'Battery SoC');
    addIf('battery_power', 'Battery Power');
    if (features.solar_pv) addIf('solar_power', 'Solar PV');
    if (!features.offgrid_mode) {
      addIf('grid_power', 'Grid Power');
      addIf('net_cost_today', 'Net Cost Today');
    } else {
      addIf('home_power', 'Home Load');
    }

    if (incControls) {
      addIf('shadow_mode', 'Shadow Mode', { features: [{ type: 'toggle' }] });
      if (!features.offgrid_mode) {
        addIf('control_scope', 'Control Scope');
      } else {
        addIf('dispatcher_enable', 'Dispatcher', { features: [{ type: 'toggle' }] });
      }
    }

    if (cards.length === 1) {
      cards.push({
        type: 'markdown',
        content: 'GridIQ Energy entities were not detected yet. Check **Settings → Devices & Services → GridIQ**.',
      });
    }
    return { type: 'grid', cards };
  }
}

// =====================================================================
// Section Strategy 2: `custom:gridiq-thermal-quick`
// =====================================================================
class GridIQThermalSectionStrategy extends HTMLElement {
  static getStubConfig(_hass) {
    return {
      type: 'custom:gridiq-thermal-quick',
      title: 'GridIQ Heat Pump',
      include_controls: true,
      include_advisor: true,
    };
  }

  static getConfigElement() {
    return document.createElement('gridiq-section-strategy-editor');
  }

  static async generate(config, hass) {
    const cfg = config || {};
    const title = String(cfg.title || 'GridIQ Heat Pump');
    const incControls = cfg.include_controls !== false;
    const incAdvisor = cfg.include_advisor !== false;
    const meta = await _fetchGridIQMeta(hass);
    const cards = [{ type: 'heading', heading: title, icon: 'gridiq:thermal' }];

    const addIf = (key, name, extra = {}) => {
      const eid = _resolveEntity(key, meta, hass);
      if (eid) cards.push(_tileCard(eid, name, extra));
    };

    const predHpEid = _resolveEntity('predicted_hp', meta, hass);
    addIf('predicted_hp', 'Predicted HP Today');
    addIf('active_target_temp', 'Active Target');
    addIf('home_htc', 'Heat Loss (HTC)');

    if (incControls) {
      addIf('mpc_master_switch', 'GridIQ HP Control', { features: [{ type: 'toggle' }] });
      addIf('coupled_thermal_execute', 'Coupled Auto-Execute', { features: [{ type: 'toggle' }] });
    }

    if (incAdvisor && predHpEid) {
      const safeEid = predHpEid.replace(/'/g, '');
      cards.push({
        type: 'markdown',
        title: 'Strategy Advisor',
        grid_options: { columns: 'full' },
        content:
          `{% set ct = state_attr('${safeEid}', 'coupled_thermal') %}` +
          `{% if ct is mapping and ct.get('tariff_configured') == false %}` +
          `Electricity tariff not configured yet — standard kWh forecasting and learning remain active.` +
          `{% elif ct is mapping and ct.get('available') %}` +
          `**{{ ct.get('recommended_label', 'Current Schedule') }}** — {{ ct.get('why', '') }}` +
          `{% else %}` +
          `Run **Predict HP** in GridIQ Thermal to populate 48-hour strategy comparisons.` +
          `{% endif %}`,
      });
    }

    if (cards.length === 1) {
      cards.push({
        type: 'markdown',
        content: 'Enable the Heat Pump module in **Settings → Devices & Services → GridIQ** to populate this section.',
      });
    }
    return { type: 'grid', cards };
  }
}

// =====================================================================
// Section Strategy 3: `custom:gridiq-ev-quick`
// =====================================================================
class GridIQEvSectionStrategy extends HTMLElement {
  static getStubConfig(_hass) {
    return {
      type: 'custom:gridiq-ev-quick',
      title: 'GridIQ EV Charging',
      include_controls: true,
    };
  }

  static getConfigElement() {
    return document.createElement('gridiq-section-strategy-editor');
  }

  static async generate(config, hass) {
    const cfg = config || {};
    const title = String(cfg.title || 'GridIQ EV Charging');
    const incControls = cfg.include_controls !== false;
    const meta = await _fetchGridIQMeta(hass);
    const cards = [{ type: 'heading', heading: title, icon: 'gridiq:ev' }];

    const addIf = (key, name, extra = {}) => {
      const eid = _resolveEntity(key, meta, hass);
      if (eid) cards.push(_tileCard(eid, name, extra));
    };

    addIf('ev_status_sensor', 'Charger Status');
    addIf('ev_smart_slot_hours', 'Smart-Slot Hours');
    if (incControls) {
      addIf('ev_automation_enable', 'EV Automation', { features: [{ type: 'toggle' }] });
      addIf('ev_mode', 'Charge Mode');
      addIf('ev1_target_soc', 'EV1 Target SoC');
      addIf('ev2_target_soc', 'EV2 Target SoC');
      addIf('ev_boost_amps', 'Boost Current');
    }

    if (cards.length === 1) {
      cards.push({
        type: 'markdown',
        content: 'Enable the EV Charging module in **Settings → Devices & Services → GridIQ** to populate this section.',
      });
    }
    return { type: 'grid', cards };
  }
}

const STRATEGY_DEFS = [
  {
    type: 'gridiq',
    strategyType: 'dashboard',
    name: 'GridIQ Energy',
    description: 'Ready-made multi-tab dashboard tailored to your enabled battery, solar, heat pump, EV, and wall-tablet kiosk modules.',
    documentationURL: DOCS_URL,
  },
  {
    type: 'gridiq-energy-quick',
    strategyType: 'section',
    name: 'GridIQ Energy Summary',
    description: 'Battery SoC, solar/grid power, net cost today, and quick Shadow Mode controls.',
    documentationURL: DOCS_URL,
  },
  {
    type: 'gridiq-thermal-quick',
    strategyType: 'section',
    name: 'GridIQ Heat Pump & Advisor',
    description: 'Predicted HP load, heat loss rate, active target, and live 48h Strategy Advisor readout.',
    documentationURL: DOCS_URL,
  },
  {
    type: 'gridiq-ev-quick',
    strategyType: 'section',
    name: 'GridIQ EV & Smart Slots',
    description: 'EV charger status, smart-slot hours, charge mode, and vehicle target SoC controls.',
    documentationURL: DOCS_URL,
  },
];

export function registerGridIQStrategies() {
  if (!customElements.get('gridiq-dashboard-strategy-editor')) {
    customElements.define('gridiq-dashboard-strategy-editor', GridIQDashboardStrategyEditor);
  }
  if (!customElements.get('gridiq-section-strategy-editor')) {
    customElements.define('gridiq-section-strategy-editor', GridIQSectionStrategyEditor);
  }
  if (!customElements.get('ll-strategy-dashboard-gridiq')) {
    customElements.define('ll-strategy-dashboard-gridiq', GridIQDashboardStrategy);
  }
  if (!customElements.get('ll-strategy-section-gridiq-energy-quick')) {
    customElements.define('ll-strategy-section-gridiq-energy-quick', GridIQEnergySectionStrategy);
  }
  if (!customElements.get('ll-strategy-section-gridiq-thermal-quick')) {
    customElements.define('ll-strategy-section-gridiq-thermal-quick', GridIQThermalSectionStrategy);
  }
  if (!customElements.get('ll-strategy-section-gridiq-ev-quick')) {
    customElements.define('ll-strategy-section-gridiq-ev-quick', GridIQEvSectionStrategy);
  }

  window.customStrategies = window.customStrategies || [];
  STRATEGY_DEFS.forEach((def) => {
    if (!window.customStrategies.some((s) => s && s.type === def.type && s.strategyType === def.strategyType)) {
      window.customStrategies.push(def);
    }
  });
}
