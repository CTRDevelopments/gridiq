/**
 * GridIQ Energy, Thermal & EV Controller Suite (v2.5.0 / Modular Loader)
 * Dynamically loads shared base utilities and individual card modules with
 * synchronized cache-busting query strings.
 */

window.customCards = window.customCards || [];
const GRIDIQ_CARD_DEFS = [
  {
    type: 'gridiq-card',
    name: 'GridIQ Energy Controller',
    description: 'Whole-home battery, solar, grid, and dynamic tariff controller.',
    preview: true,
  },
  {
    type: 'gridiq-thermal-card',
    name: 'GridIQ Thermal & Heat Pump',
    description: 'Standalone thermal envelope, heat pump MPC, and DHW optimization card.',
    preview: true,
  },
  {
    type: 'gridiq-ev-card',
    name: 'GridIQ EV Charging Controller',
    description: 'Smart multi-EV charger, supplier smart-slot tracker, solar excess & capability-aware controls.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-energy-card',
    name: 'GridIQ Kiosk — Energy',
    description: 'Wall-tablet kiosk view for whole-home battery, solar, and grid flow.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-thermal-card',
    name: 'GridIQ Kiosk — Heat Pump',
    description: 'Wall-tablet kiosk view for live 3D heat pump, hydraulics, and hot water.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-ev-card',
    name: 'GridIQ Kiosk — EV',
    description: 'Wall-tablet kiosk view for live 3D EV charging bay and swappable vehicle model.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-energy-ev-card',
    name: 'GridIQ Kiosk — Energy + EV',
    description: 'Combined wall-tablet kiosk pairing Energy flow with the 3D EV bay.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-energy-thermal-card',
    name: 'GridIQ Kiosk — Energy + Heat Pump',
    description: 'Combined wall-tablet kiosk pairing Energy flow with the 3D Heat Pump view.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-thermal-ev-card',
    name: 'GridIQ Kiosk — Heat Pump + EV',
    description: 'Combined wall-tablet kiosk pairing the 3D Heat Pump and 3D EV bay.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-all-card',
    name: 'GridIQ Kiosk — Energy + Heat Pump + EV',
    description: 'Full 3-panel wall-tablet kiosk combining Energy, Heat Pump, and EV.',
    preview: true,
  },
  {
    type: 'gridiq-compact-card',
    name: 'GridIQ Simple Energy Card',
    description: 'Compact mobile-first Energy & Battery card with 2-tap safety pills, system health, minor-unit tariff, and SoC ring.',
    preview: true,
  },
  {
    type: 'gridiq-all-card',
    name: 'GridIQ All-in-One Board (Interactive)',
    description: 'Full interactive 3-column board placing Energy, Heat Pump, and EV cards side by side with all tabs, alerts, and data visible.',
    preview: true,
  },
  {
    type: 'gridiq-kiosk-card',
    name: 'GridIQ Kiosk Wallboard (Custom Modules)',
    description: 'Configurable wall-tablet kiosk for any combination of Energy, Heat Pump, and EV.',
    preview: true,
  },
];

GRIDIQ_CARD_DEFS.forEach((def) => {
  if (!window.customCards.some((c) => c.type === def.type)) {
    window.customCards.push(def);
  }
});

const GRIDIQ_ICON_BADGE =
  'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ';

const GRIDIQ_CUSTOM_ICONS = {
  logo:
    GRIDIQ_ICON_BADGE +
    'M 5.4 7 V 17 H 7.5 V 7 Z ' +
    'M 12.5 7 A 3 3 0 0 0 9.5 10 V 14 A 3 3 0 0 0 12.5 17 H 15.5 A 3 3 0 0 0 16.1 16.94 ' +
    'L 17.6 18.44 L 18.9 17.14 L 17.9 15.8 A 3 3 0 0 0 18.5 14 V 10 A 3 3 0 0 0 15.5 7 H 12.5 Z ' +
    'M 13 9 H 15 A 1.5 1.5 0 0 1 16.5 10.5 V 13.5 A 1.5 1.5 0 0 1 15 15 H 13 A 1.5 1.5 0 0 1 11.5 13.5 V 10.5 A 1.5 1.5 0 0 1 13 9 Z',
  energy:
    GRIDIQ_ICON_BADGE +
    'M 5.3 7 V 17 H 10.9 V 15.1 H 7.2 V 12.9 H 10.2 V 11.1 H 7.2 V 8.9 H 10.9 V 7 Z ' +
    'M 12.3 7 V 17 H 14.1 V 10.8 L 16.9 17 H 18.7 V 7 H 16.9 V 13.2 L 14.1 7 Z',
  thermal:
    GRIDIQ_ICON_BADGE +
    'M 5.2 7 V 17 H 7.1 V 12.95 H 9.6 V 17 H 11.5 V 7 H 9.6 V 11.05 H 7.1 V 7 Z ' +
    'M 13 7 V 17 H 14.9 V 13.5 H 15.8 A 3.0 3.25 0 0 0 15.8 7 Z ' +
    'M 14.9 8.85 H 15.65 A 1.35 1.4 0 0 1 15.65 11.65 H 14.9 Z',
  ev:
    GRIDIQ_ICON_BADGE +
    'M 5.3 7 V 17 H 10.9 V 15.1 H 7.2 V 12.9 H 10.2 V 11.1 H 7.2 V 8.9 H 10.9 V 7 Z ' +
    'M 12.0 7 L 14.55 17 H 16.45 L 19.0 7 H 17.0 L 15.5 13.9 L 14.0 7 Z',
  all:
    GRIDIQ_ICON_BADGE +
    'M 6.1 6.2 A 0.9 0.9 0 0 0 5.2 7.1 V 16.9 A 0.9 0.9 0 0 0 6.1 17.8 H 7.9 A 0.9 0.9 0 0 0 8.8 16.9 V 7.1 A 0.9 0.9 0 0 0 7.9 6.2 Z ' +
    'M 11.1 6.2 A 0.9 0.9 0 0 0 10.2 7.1 V 16.9 A 0.9 0.9 0 0 0 11.1 17.8 H 12.9 A 0.9 0.9 0 0 0 13.8 16.9 V 7.1 A 0.9 0.9 0 0 0 12.9 6.2 Z ' +
    'M 16.1 6.2 A 0.9 0.9 0 0 0 15.2 7.1 V 16.9 A 0.9 0.9 0 0 0 16.1 17.8 H 17.9 A 0.9 0.9 0 0 0 18.8 16.9 V 7.1 A 0.9 0.9 0 0 0 17.9 6.2 Z',
  kiosk:
    GRIDIQ_ICON_BADGE +
    'M 6.2 6.8 A 1.6 1.6 0 0 0 4.6 8.4 V 15.6 A 1.6 1.6 0 0 0 6.2 17.2 H 17.8 A 1.6 1.6 0 0 0 19.4 15.6 V 8.4 A 1.6 1.6 0 0 0 17.8 6.8 Z ' +
    'M 6.7 8.2 H 17.3 A 0.7 0.7 0 0 1 18.0 8.9 V 15.1 A 0.7 0.7 0 0 1 17.3 15.8 H 6.7 A 0.7 0.7 0 0 1 6.0 15.1 V 8.9 A 0.7 0.7 0 0 1 6.7 8.2 Z ' +
    'M 7.6 9.4 A 0.4 0.4 0 0 0 7.2 9.8 V 12.8 A 0.4 0.4 0 0 0 7.6 13.2 H 10.4 A 0.4 0.4 0 0 0 10.8 12.8 V 9.8 A 0.4 0.4 0 0 0 10.4 9.4 Z ' +
    'M 12.0 9.4 A 0.4 0.4 0 0 0 11.6 9.8 V 10.8 A 0.4 0.4 0 0 0 12.0 11.2 H 16.4 A 0.4 0.4 0 0 0 16.8 10.8 V 9.8 A 0.4 0.4 0 0 0 16.4 9.4 Z ' +
    'M 12.0 11.8 A 0.4 0.4 0 0 0 11.6 12.2 V 12.8 A 0.4 0.4 0 0 0 12.0 13.2 H 16.4 A 0.4 0.4 0 0 0 16.8 12.8 V 12.2 A 0.4 0.4 0 0 0 16.4 11.8 Z ' +
    'M 10.25 14.3 A 0.45 0.45 0 0 0 9.8 14.75 V 14.75 A 0.45 0.45 0 0 0 10.25 15.2 H 13.75 A 0.45 0.45 0 0 0 14.2 14.75 V 14.75 A 0.45 0.45 0 0 0 13.75 14.3 Z',
  simple:
    GRIDIQ_ICON_BADGE +
    'M 6.4 5.4 A 1.0 1.0 0 0 0 5.4 6.4 V 8.8 A 1.0 1.0 0 0 0 6.4 9.8 H 10.2 A 1.0 1.0 0 0 0 11.2 8.8 V 6.4 A 1.0 1.0 0 0 0 10.2 5.4 Z ' +
    'M 13.8 5.4 A 1.0 1.0 0 0 0 12.8 6.4 V 8.8 A 1.0 1.0 0 0 0 13.8 9.8 H 17.6 A 1.0 1.0 0 0 0 18.6 8.8 V 6.4 A 1.0 1.0 0 0 0 17.6 5.4 Z ' +
    'M 6.4 11.2 A 1.0 1.0 0 0 0 5.4 12.2 V 14.6 A 1.0 1.0 0 0 0 6.4 15.6 H 10.2 A 1.0 1.0 0 0 0 11.2 14.6 V 12.2 A 1.0 1.0 0 0 0 10.2 11.2 Z ' +
    'M 13.8 11.2 A 1.0 1.0 0 0 0 12.8 12.2 V 14.6 A 1.0 1.0 0 0 0 13.8 15.6 H 17.6 A 1.0 1.0 0 0 0 18.6 14.6 V 12.2 A 1.0 1.0 0 0 0 17.6 11.2 Z ' +
    'M 6.2 16.9 A 0.8 0.8 0 0 0 5.4 17.7 V 18.0 A 0.8 0.8 0 0 0 6.2 18.8 H 17.8 A 0.8 0.8 0 0 0 18.6 18.0 V 17.7 A 0.8 0.8 0 0 0 17.8 16.9 Z',
  glance:
    GRIDIQ_ICON_BADGE +
    'M 6.4 6.0 A 1.0 1.0 0 0 0 5.4 7.0 V 17.0 A 1.0 1.0 0 0 0 6.4 18.0 H 10.4 A 1.0 1.0 0 0 0 11.4 17.0 V 7.0 A 1.0 1.0 0 0 0 10.4 6.0 Z ' +
    'M 13.8 6.0 A 1.0 1.0 0 0 0 12.8 7.0 V 10.3 A 1.0 1.0 0 0 0 13.8 11.3 H 17.6 A 1.0 1.0 0 0 0 18.6 10.3 V 7.0 A 1.0 1.0 0 0 0 17.6 6.0 Z ' +
    'M 13.8 12.7 A 1.0 1.0 0 0 0 12.8 13.7 V 17.0 A 1.0 1.0 0 0 0 13.8 18.0 H 17.6 A 1.0 1.0 0 0 0 18.6 17.0 V 13.7 A 1.0 1.0 0 0 0 17.6 12.7 Z',
  bolt:
    GRIDIQ_ICON_BADGE +
    'M 13.2 5.2 L 7.8 12.8 H 11.8 L 10.6 18.8 L 16.2 11.2 H 12.2 Z',
};

window.customIcons = window.customIcons || {};
window.customIcons.gridiq = {
  getIcon: async (name) => {
    const path = GRIDIQ_CUSTOM_ICONS[name];
    return path ? { path, viewBox: '0 0 24 24' } : null;
  },
  getIconList: async () => [
    { name: 'logo', keywords: ['gridiq', 'iq', 'brand', 'controller'] },
    { name: 'energy', keywords: ['gridiq', 'en', 'energy', 'battery', 'solar'] },
    { name: 'thermal', keywords: ['gridiq', 'hp', 'heat', 'heatpump', 'thermal'] },
    { name: 'ev', keywords: ['gridiq', 'ev', 'car', 'charger'] },
    { name: 'all', keywords: ['gridiq', 'all', 'columns', 'board'] },
    { name: 'kiosk', keywords: ['gridiq', 'kiosk', 'tablet', 'wall'] },
    { name: 'simple', keywords: ['gridiq', 'simple', 'compact', 'mobile', 'phone'] },
    { name: 'glance', keywords: ['gridiq', 'glance', 'sections', 'summary'] },
    { name: 'bolt', keywords: ['gridiq', 'power', 'battery', 'grid'] },
  ],
};

(async () => {
  try {
    const selfUrl = new URL(import.meta.url);
    const baseDir = new URL('./', selfUrl);
    const qs = selfUrl.search;
    const loadModule = (file) => import(new URL(`${file}${qs}`, baseDir).href);

    const shared = await loadModule('gridiq-base.js');
    const modules = [
      ['gridiq-energy-card.js', 'registerEnergyCard'],
      ['gridiq-thermal-card.js', 'registerThermalCard'],
      ['gridiq-ev-card.js', 'registerEvCard'],
      ['gridiq-kiosk-card.js', 'registerKioskCards'],
      ['gridiq-compact-card.js', 'registerCompactCard'],
      ['gridiq-strategies.js', 'registerGridIQStrategies'],
    ];
    const results = await Promise.allSettled(modules.map(([f]) => loadModule(f)));
    results.forEach((res, idx) => {
      const [file, fnName] = modules[idx];
      if (res.status === 'fulfilled' && res.value && typeof res.value[fnName] === 'function') {
        try {
          res.value[fnName](shared);
        } catch (regErr) {
          console.error(`[GridIQ] Failed to register ${file}:`, regErr);
        }
      } else {
        console.error(`[GridIQ] Failed to load ${file}:`, res.reason || 'missing register function');
      }
    });
  } catch (err) {
    console.error('[GridIQ] Failed to load modular frontend cards:', err);
  }
})();
