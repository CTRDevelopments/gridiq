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

const GRIDIQ_CUSTOM_ICONS = {
  logo:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 5.4 7 V 17 H 7.5 V 7 Z ' +
    'M 12.5 7 A 3 3 0 0 0 9.5 10 V 14 A 3 3 0 0 0 12.5 17 H 15.5 A 3 3 0 0 0 16.1 16.94 ' +
    'L 17.6 18.44 L 18.9 17.14 L 17.9 15.8 A 3 3 0 0 0 18.5 14 V 10 A 3 3 0 0 0 15.5 7 H 12.5 Z ' +
    'M 13 9 H 15 A 1.5 1.5 0 0 1 16.5 10.5 V 13.5 A 1.5 1.5 0 0 1 15 15 H 13 A 1.5 1.5 0 0 1 11.5 13.5 V 10.5 A 1.5 1.5 0 0 1 13 9 Z',
  bolt:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 13.2 5.2 L 7.8 12.8 H 11.8 L 10.6 18.8 L 16.2 11.2 H 12.2 Z',
  thermal:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 12 5.5 C 9.5 8.5 7.5 11.5 7.5 14 A 4.5 4.5 0 0 0 12 18.5 A 4.5 4.5 0 0 0 16.5 14 C 16.5 11.5 14.5 8.5 12 5.5 Z',
  ev:
    'M 6 2 H 18 A 4 4 0 0 1 22 6 V 18 A 4 4 0 0 1 18 22 H 6 A 4 4 0 0 1 2 18 V 6 A 4 4 0 0 1 6 2 Z ' +
    'M 8.5 7.5 H 15.5 L 17 11.5 V 16.5 H 15.5 V 15.2 H 8.5 V 16.5 H 7 V 11.5 L 8.5 7.5 Z ' +
    'M 9.3 9 L 8.4 11.3 H 15.6 L 14.7 9 H 9.3 Z ' +
    'M 9.2 12.6 A 0.9 0.9 0 1 0 9.2 14.4 A 0.9 0.9 0 1 0 9.2 12.6 Z ' +
    'M 14.8 12.6 A 0.9 0.9 0 1 0 14.8 14.4 A 0.9 0.9 0 1 0 14.8 12.6 Z',
};

window.customIcons = window.customIcons || {};
window.customIcons.gridiq = {
  getIcon: async (name) => {
    const path = GRIDIQ_CUSTOM_ICONS[name];
    return path ? { path, viewBox: '0 0 24 24' } : null;
  },
  getIconList: async () => [
    { name: 'logo', keywords: ['gridiq', 'iq', 'energy', 'controller'] },
    { name: 'bolt', keywords: ['gridiq', 'power', 'battery', 'grid'] },
    { name: 'thermal', keywords: ['gridiq', 'heat', 'heatpump', 'thermal'] },
    { name: 'ev', keywords: ['gridiq', 'ev', 'car', 'charger'] },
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
