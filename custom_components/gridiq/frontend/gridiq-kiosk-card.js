/**
 * GridIQ Wall-Tablet Kiosk Card Suite (v0.8.0-beta.60)
 * Unified multi-module Kiosk wallboard (`custom:gridiq-kiosk-card`) plus 7 pre-configured
 * Add-Card picker presets covering every single and combined Energy / Heat Pump / EV layout.
 */

const VALID_KIOSK_MODULES = ['energy', 'thermal', 'ev'];

const MODULE_CARD_MAP = {
  energy: { tag: 'gridiq-card', label: 'Energy' },
  thermal: { tag: 'gridiq-thermal-card', label: 'Heat Pump' },
  ev: { tag: 'gridiq-ev-card', label: 'EV Charging' },
};

export const KIOSK_CARD_PRESETS = [
  {
    type: 'gridiq-kiosk-card',
    name: 'GridIQ Kiosk Wallboard (Custom Modules)',
    description: 'Clean wall-tablet kiosk display for any combination of Energy, Heat Pump, and EV.',
    modules: ['energy', 'thermal', 'ev'],
  },
  {
    type: 'gridiq-kiosk-energy-card',
    name: 'GridIQ Kiosk — Energy',
    description: 'Wall-tablet kiosk view for whole-home battery, solar, and grid flow.',
    modules: ['energy'],
  },
  {
    type: 'gridiq-kiosk-thermal-card',
    name: 'GridIQ Kiosk — Heat Pump',
    description: 'Wall-tablet kiosk view for live 3D heat pump, flow/return hydraulics, and hot water.',
    modules: ['thermal'],
  },
  {
    type: 'gridiq-kiosk-ev-card',
    name: 'GridIQ Kiosk — EV',
    description: 'Wall-tablet kiosk view for live 3D EV charging bay, vehicle model, and session progress.',
    modules: ['ev'],
  },
  {
    type: 'gridiq-kiosk-energy-ev-card',
    name: 'GridIQ Kiosk — Energy + EV',
    description: 'Combined wall-tablet kiosk pairing whole-home Energy flow with the 3D EV charging bay.',
    modules: ['energy', 'ev'],
  },
  {
    type: 'gridiq-kiosk-energy-thermal-card',
    name: 'GridIQ Kiosk — Energy + Heat Pump',
    description: 'Combined wall-tablet kiosk pairing whole-home Energy flow with the 3D Heat Pump view.',
    modules: ['energy', 'thermal'],
  },
  {
    type: 'gridiq-kiosk-thermal-ev-card',
    name: 'GridIQ Kiosk — Heat Pump + EV',
    description: 'Combined wall-tablet kiosk pairing the 3D Heat Pump and 3D EV charging bay.',
    modules: ['thermal', 'ev'],
  },
  {
    type: 'gridiq-kiosk-all-card',
    name: 'GridIQ Kiosk — Energy + Heat Pump + EV',
    description: 'Full 3-panel wall-tablet kiosk combining Energy, Heat Pump, and EV in one unified board.',
    modules: ['energy', 'thermal', 'ev'],
  },
];

function _normalizeModules(raw, fallback) {
  const src = Array.isArray(raw) && raw.length ? raw : fallback;
  const out = [];
  src.forEach((m) => {
    const k = String(m || '').trim().toLowerCase();
    const mapped = k === 'heatpump' || k === 'heat_pump' || k === 'hp' ? 'thermal' : k;
    if (VALID_KIOSK_MODULES.includes(mapped) && !out.includes(mapped)) {
      out.push(mapped);
    }
  });
  return out.length ? out : ['energy'];
}

export function registerKioskCards(_shared) {
  class GridIQKioskBase extends HTMLElement {
    constructor(defaultModules = ['energy', 'thermal', 'ev']) {
      super();
      this.attachShadow({ mode: 'open' });
      this._defaultModules = defaultModules;
      this._config = { modules: defaultModules };
      this._hass = null;
      this._children = [];
      this._builtKey = '';
    }

    setConfig(config) {
      const cfg = config || {};
      const modules = _normalizeModules(cfg.modules, this._defaultModules);
      this._config = {
        ...cfg,
        modules,
        visual_layout: cfg.visual_layout || 'boxed',
        columns: cfg.columns ? Number(cfg.columns) : null,
      };
      this._buildBoard(true);
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._children.length) {
        this._buildBoard(false);
      }
      this._children.forEach((el) => {
        try {
          el.hass = hass;
        } catch (_e) {
          // Child element may still be upgrading
        }
      });
    }

    getCardSize() {
      return this._config.modules && this._config.modules.length > 1 ? 8 : 6;
    }

    _buildBoard(force) {
      const mods = (this._config && this._config.modules) || this._defaultModules;
      const isMulti = mods.length > 1;
      const cols = this._config.columns || mods.length;
      const key = `${mods.join(',')}|${cols}|${this._config.visual_layout || 'boxed'}|${this._config.entry_id || ''}`;
      if (!force && this._builtKey === key && this._children.length) return;
      this._builtKey = key;

      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; width: 100%; box-sizing: border-box; }
          .giq-kiosk-board {
            --giq-multi-strip-h: 46px;
            display: grid;
            grid-template-columns: repeat(${Math.max(1, Math.min(3, cols))}, minmax(0, 1fr));
            gap: 12px;
            align-items: stretch;
            width: 100%;
            box-sizing: border-box;
          }
          @media (max-width: 960px) {
            .giq-kiosk-board.cols-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          }
          @media (max-width: 680px) {
            .giq-kiosk-board.cols-2, .giq-kiosk-board.cols-3 { grid-template-columns: minmax(0, 1fr); }
          }
          .giq-kiosk-slot {
            min-width: 0;
            width: 100%;
            display: flex;
            flex-direction: column;
          }
          .giq-kiosk-slot > * {
            flex: 1 1 auto;
            width: 100%;
          }
        </style>
        <div class="giq-kiosk-board cols-${Math.max(1, Math.min(3, cols))}"></div>
      `;

      const board = this.shadowRoot.querySelector('.giq-kiosk-board');
      this._children = [];
      mods.forEach((modKey) => {
        const meta = MODULE_CARD_MAP[modKey];
        if (!meta) return;
        const slot = document.createElement('div');
        slot.className = 'giq-kiosk-slot';
        const el = document.createElement(meta.tag);
        const childCfg = {
          type: `custom:${meta.tag}`,
          kiosk_mode: true,
          kiosk_multi: isMulti,
          kiosk_siblings: [...mods],
          visual_layout: this._config.visual_layout || 'boxed',
          default_live_view: 'visual',
        };
        if (modKey === 'energy') {
          childCfg.fit_viewport = isMulti
            ? false
            : (this._config.fit_viewport !== undefined ? this._config.fit_viewport : true);
        }
        if (this._config.entry_id) childCfg.entry_id = this._config.entry_id;
        if (this._config.entities) childCfg.entities = this._config.entities;
        if (typeof el.setConfig === 'function') {
          el.setConfig(childCfg);
        } else {
          customElements.whenDefined(meta.tag).then(() => {
            if (typeof el.setConfig === 'function') el.setConfig(childCfg);
            if (this._hass) el.hass = this._hass;
          });
        }
        if (this._hass) {
          try { el.hass = this._hass; } catch (_e) {}
        }
        slot.appendChild(el);
        board.appendChild(slot);
        this._children.push(el);
      });
    }
  }

  KIOSK_CARD_PRESETS.forEach((preset) => {
    if (customElements.get(preset.type)) return;
    class PresetKioskCard extends GridIQKioskBase {
      constructor() {
        super(preset.modules);
      }
      static getStubConfig() {
        return preset.type === 'gridiq-kiosk-card'
          ? { type: `custom:${preset.type}`, modules: [...preset.modules], visual_layout: 'boxed' }
          : { type: `custom:${preset.type}`, visual_layout: 'boxed' };
      }
    }
    customElements.define(preset.type, PresetKioskCard);
  });

  // Full interactive multi-column board (headers, tabs, subbars, alerts & full data cards visible)
  if (!customElements.get('gridiq-all-card')) {
    class GridIQAllBoardCard extends HTMLElement {
      constructor() {
        super();
        this.attachShadow({ mode: 'open' });
        this._defaultModules = ['energy', 'thermal', 'ev'];
        this._config = { modules: ['energy', 'thermal', 'ev'], visual_layout: 'boxed' };
        this._hass = null;
        this._children = [];
        this._builtKey = '';
      }

      setConfig(config) {
        const cfg = config || {};
        const modules = _normalizeModules(cfg.modules, this._defaultModules);
        this._config = {
          ...cfg,
          modules,
          visual_layout: ['auto', 'boxed', 'onhw'].includes(cfg.visual_layout) ? cfg.visual_layout : 'boxed',
          columns: cfg.columns ? Number(cfg.columns) : null,
        };
        this._buildBoard(true);
      }

      set hass(hass) {
        this._hass = hass;
        if (!this._children.length) {
          this._buildBoard(false);
        }
        this._children.forEach((el) => {
          try { el.hass = hass; } catch (_e) {}
        });
      }

      getCardSize() {
        return 12;
      }

      getGridOptions() {
        return { columns: 12, min_columns: 6 };
      }

      static getStubConfig() {
        return { type: 'custom:gridiq-all-card', modules: ['energy', 'thermal', 'ev'], visual_layout: 'boxed' };
      }

      _buildBoard(force) {
        const mods = (this._config && this._config.modules) || this._defaultModules;
        const isMulti = mods.length > 1;
        const cols = Math.max(1, Math.min(3, this._config.columns || mods.length));
        const lay = this._config.visual_layout || 'boxed';
        const key = `${mods.join(',')}|${cols}|${lay}|${this._config.entry_id || ''}`;
        if (!force && this._builtKey === key && this._children.length) return;
        this._builtKey = key;

        this.shadowRoot.innerHTML = `
          <style>
            :host { display: block; width: 100%; box-sizing: border-box; }
            .giq-all-board {
              --giq-multi-stage-h: min(280px, 30dvh);
              --giq-multi-strip-h: 46px;
              display: grid;
              grid-template-columns: repeat(${cols}, minmax(0, 1fr));
              gap: 12px;
              align-items: start;
              width: 100%;
              box-sizing: border-box;
            }
            @media (max-width: 1180px) {
              .giq-all-board.cols-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            }
            @media (max-width: 760px) {
              .giq-all-board.cols-2, .giq-all-board.cols-3 { grid-template-columns: minmax(0, 1fr); }
            }
            .giq-all-slot {
              min-width: 0;
              width: 100%;
              display: flex;
              flex-direction: column;
            }
            .giq-all-slot > * {
              width: 100%;
              margin-bottom: 0;
            }
          </style>
          <div class="giq-all-board cols-${cols}"></div>
        `;

        const board = this.shadowRoot.querySelector('.giq-all-board');
        this._children = [];
        mods.forEach((modKey) => {
          const meta = MODULE_CARD_MAP[modKey];
          if (!meta) return;
          const slot = document.createElement('div');
          slot.className = 'giq-all-slot';
          const el = document.createElement(meta.tag);
          const childCfg = {
            type: `custom:${meta.tag}`,
            title: modKey === 'energy' ? 'GridIQ' : (modKey === 'thermal' ? 'GridIQ Thermal' : 'GridIQ EV'),
            kiosk_mode: false,
            kiosk_multi: isMulti,
            kiosk_siblings: [],
            visual_layout: lay,
            force_visual_layout: true,
            default_live_view: 'visual',
          };
          if (modKey === 'energy') {
            childCfg.fit_viewport = false;
          }
          if (this._config.entry_id) childCfg.entry_id = this._config.entry_id;
          if (this._config.entities) childCfg.entities = this._config.entities;
          if (typeof el.setConfig === 'function') {
            el.setConfig(childCfg);
          } else {
            customElements.whenDefined(meta.tag).then(() => {
              if (typeof el.setConfig === 'function') el.setConfig(childCfg);
              if (this._hass) el.hass = this._hass;
            });
          }
          if (this._hass) {
            try { el.hass = this._hass; } catch (_e) {}
          }
          slot.appendChild(el);
          board.appendChild(slot);
          this._children.push(el);
        });
      }
    }
    customElements.define('gridiq-all-card', GridIQAllBoardCard);
  }
}
