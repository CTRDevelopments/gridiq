/**
 * GridIQ EV Charging Controller Card (custom:gridiq-ev-card)
 * Multi-vehicle EV dashboard: live charger telemetry, continuous vehicle detection,
 * geofence away veto, plug-in wake/refresh triggers, supplier smart-slot tracker &
 * dispatch timeline, battery-buffered solar excess, configurable Boost Now rate,
 * 3-phase overload guard, capability-gated Display Lock, and EV Adapter Health monitor.
 */

const EV_WATCHED_KEYS = [
  'ev_status_sensor',
  'ev_detected_vehicle',
  'ev_session_cost',
  'ev_smart_slot_hours',
  'ev_planned_slot_sensor',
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
  'ev_allow_smart_tariff_solar',
  'ev_pause_supplier_for_export',
  'ev_mode',
  'ev_vehicle_override',
  'ev_boost_amps',
  'ev2_mode',
  'ev2_vehicle_override',
  'ev_dual_priority',
  'ev2_boost_amps',
  'ev2_planned_slot_sensor',
  'ev_solar_buffer_soc',
  'phase_assist_status',
  'main_fuse_amps',
  'phase_assist_margin_pct',
  'inverter_passthrough_amps',
  'ev1_target_soc',
  'ev2_target_soc',
  'ev3_target_soc',
  'ev4_target_soc',
  'ev5_target_soc',
  'ev6_target_soc',
  'battery_soc',
  'pv_power',
  'home_power',
  'phase_l1',
  'phase_l2',
  'phase_l3',
  'smart_slot_sensor',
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
    tip: 'Fully automated: identifies car, syncs supplier smart slots for linked EV, holds peak & charges on profitable solar or off-peak.',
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
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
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

  const _evUrl = (() => {
    try { return new URL(import.meta.url); } catch (_) { return null; }
  })();
  const _evBase = _evUrl ? (_evUrl.pathname.replace(/[^/]+$/, '') + 'assets/') : '/gridiq/assets/';
  const _evQs = _evUrl ? (_evUrl.search || '') : '';

  const EV_ASSET_URLS = {
    base: `${_evBase}ev-base.webp${_evQs}`,
    default: `${_evBase}ev-car-default.webp${_evQs}`,
    taycan: `${_evBase}ev-car-taycan.webp${_evQs}`,
    model3: `${_evBase}ev-car-model3.webp${_evQs}`,
    modely: `${_evBase}ev-car-modely.webp${_evQs}`,
    mini: `${_evBase}ev-car-mini.webp${_evQs}`,
    id4: `${_evBase}ev-car-id4.webp${_evQs}`,
    ev6: `${_evBase}ev-car-ev6.webp${_evQs}`,
    mg4: `${_evBase}ev-car-mg4.webp${_evQs}`,
    polestar2: `${_evBase}ev-car-polestar2.webp${_evQs}`,
    ex30: `${_evBase}ev-car-ex30.webp${_evQs}`,
    renault5: `${_evBase}ev-car-renault5.webp${_evQs}`,
    ioniq5: `${_evBase}ev-car-ioniq5.webp${_evQs}`,
    twinBase: `${_evBase}ev-base-twin.webp${_evQs}`,
    twinDefault: `${_evBase}ev-car-twin-default.webp${_evQs}`,
    twinTaycan: `${_evBase}ev-car-twin-taycan.webp${_evQs}`,
    twinModel3: `${_evBase}ev-car-twin-model3.webp${_evQs}`,
    twinModely: `${_evBase}ev-car-twin-modely.webp${_evQs}`,
    twinMini: `${_evBase}ev-car-twin-mini.webp${_evQs}`,
    twinId4: `${_evBase}ev-car-twin-id4.webp${_evQs}`,
    twinEv6: `${_evBase}ev-car-twin-ev6.webp${_evQs}`,
    twinMg4: `${_evBase}ev-car-twin-mg4.webp${_evQs}`,
    twinPolestar2: `${_evBase}ev-car-twin-polestar2.webp${_evQs}`,
    twinEx30: `${_evBase}ev-car-twin-ex30.webp${_evQs}`,
    twinRenault5: `${_evBase}ev-car-twin-renault5.webp${_evQs}`,
    twinIoniq5: `${_evBase}ev-car-twin-ioniq5.webp${_evQs}`,
  };

  // Per-model 960x720 isometric port & cable geometry (wallbox socket at 674, 348)
  const EV_CAR_PROFILES = {
    default: {
      key: 'default',
      label: 'Standard EV',
      asset: EV_ASSET_URLS.default,
      backPath: '',
      frontPath: 'M 674 348 C 658 398, 634 436, 598 434 C 570 432, 548 392, 526 368',
      portX: 526,
      portY: 368,
    },
    taycan: {
      key: 'taycan',
      label: 'Porsche Taycan',
      asset: EV_ASSET_URLS.taycan,
      backPath: '',
      frontPath: 'M 674 348 C 658 398, 634 436, 600 434 C 572 432, 552 394, 528 372',
      portX: 528,
      portY: 372,
    },
    model3: {
      key: 'model3',
      label: 'Tesla Model 3',
      asset: EV_ASSET_URLS.model3,
      // Routes cleanly from wallbox down & behind the car along the wall, emerging at the rear-left taillight port
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 208 418',
      frontPath: 'M 210 418 C 176 428, 152 404, 164 376 C 172 358, 184 354, 195 353',
      portX: 195,
      portY: 353,
    },
    mini: {
      key: 'mini',
      label: 'MINI Cooper Electric',
      asset: EV_ASSET_URLS.mini,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 412 346, 208 412',
      frontPath: 'M 208 412 C 176 416, 174 384, 200 370 C 218 361, 236 363, 249 367',
      portX: 249,
      portY: 367,
    },
    modely: {
      key: 'modely',
      label: 'Tesla Model Y',
      asset: EV_ASSET_URLS.modely,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 208 418',
      frontPath: 'M 210 418 C 176 428, 154 404, 166 376 C 174 358, 186 355, 198 356',
      portX: 198,
      portY: 356,
    },
    id4: {
      key: 'id4',
      label: 'Volkswagen ID.4',
      asset: EV_ASSET_URLS.id4,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 412 346, 210 412',
      frontPath: 'M 210 412 C 178 416, 176 386, 202 372 C 220 362, 238 364, 250 368',
      portX: 250,
      portY: 368,
    },
    ev6: {
      key: 'ev6',
      label: 'Kia EV6',
      asset: EV_ASSET_URLS.ev6,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 412 346, 208 412',
      frontPath: 'M 208 412 C 176 416, 174 384, 198 370 C 216 360, 234 362, 246 366',
      portX: 246,
      portY: 366,
    },
    mg4: {
      key: 'mg4',
      label: 'MG4 EV',
      asset: EV_ASSET_URLS.mg4,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 212 418',
      frontPath: 'M 212 418 C 178 428, 158 404, 170 378 C 178 360, 190 358, 202 358',
      portX: 202,
      portY: 358,
    },
    polestar2: {
      key: 'polestar2',
      label: 'Polestar 2',
      asset: EV_ASSET_URLS.polestar2,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 208 418',
      frontPath: 'M 210 418 C 176 428, 154 404, 166 378 C 174 362, 186 359, 198 360',
      portX: 198,
      portY: 360,
    },
    ex30: {
      key: 'ex30',
      label: 'Volvo EX30',
      asset: EV_ASSET_URLS.ex30,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 214 418',
      frontPath: 'M 214 418 C 180 426, 162 402, 174 374 C 182 356, 194 352, 206 354',
      portX: 206,
      portY: 354,
    },
    renault5: {
      key: 'renault5',
      label: 'Renault 5 E-Tech',
      asset: EV_ASSET_URLS.renault5,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 418 352, 218 418',
      frontPath: 'M 218 418 C 184 426, 166 402, 178 376 C 186 360, 198 356, 210 358',
      portX: 210,
      portY: 358,
    },
    ioniq5: {
      key: 'ioniq5',
      label: 'Hyundai IONIQ 5',
      asset: EV_ASSET_URLS.ioniq5,
      backPath: 'M 674 348 C 658 402, 644 436, 614 438 C 576 440, 412 346, 210 412',
      frontPath: 'M 210 412 C 178 416, 176 386, 200 372 C 218 362, 236 364, 248 368',
      portX: 248,
      portY: 368,
    },
  };

  class GridIQEvCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = 'ev';
      this._activeTab = 'live';
      this._evAcc = { limits: false, actions: false, learning: false };
      this._evLearnYaw = -0.68;
      this._evLearnPitch = 0.56;
      this._evLearnVehId = null;
      this._evLearnView3d = true;
      this._evViewMode = 'visual';
      this._evLayoutMode = 'auto';
      this._kioskMode = false;
      this._kioskMulti = false;
      this._cardWidthMode = 'compact';
      this._resizeObs = null;
    }

    _readStoragePref(key, fallback = null) {
      try {
        const v = window.localStorage.getItem(key);
        return v !== null && v !== '' ? v : fallback;
      } catch (_) {
        return fallback;
      }
    }

    _writeStoragePref(key, val) {
      try {
        window.localStorage.setItem(key, String(val));
      } catch (_) {}
    }

    connectedCallback() {
      if (super.connectedCallback) super.connectedCallback();
      const savedView = this._readStoragePref ? this._readStoragePref('gridiq_ev_view_mode', 'visual') : 'visual';
      if (savedView === 'visual' || savedView === 'classic') this._evViewMode = savedView;
      const savedLay = this._readStoragePref ? this._readStoragePref('gridiq_ev_visual_layout', 'auto') : 'auto';
      if (savedLay === 'auto' || savedLay === 'boxed' || savedLay === 'onhw') this._evLayoutMode = savedLay;
      if (!this._resizeObs && typeof ResizeObserver !== 'undefined') {
        this._resizeObs = new ResizeObserver((entries) => {
          const w = entries && entries[0] && entries[0].contentRect ? entries[0].contentRect.width : 600;
          const nextMode = (this._kioskMulti || w < 860) ? 'compact' : 'wide';
          if (nextMode !== this._cardWidthMode) {
            this._cardWidthMode = nextMode;
            if (this._activeTab === 'live' && this._evViewMode === 'visual') this._render();
          }
        });
        this._resizeObs.observe(this);
      }
    }

    disconnectedCallback() {
      if (this._resizeObs) {
        this._resizeObs.disconnect();
        this._resizeObs = null;
      }
      if (super.disconnectedCallback) super.disconnectedCallback();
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

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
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
      this._adapterEventsSig = '';
      this._kioskMode = Boolean(config && config.kiosk_mode);
      this._kioskMulti = Boolean(config && (config.kiosk_multi || (Array.isArray(config.kiosk_siblings) && config.kiosk_siblings.length > 1)));
      if (this._kioskMulti) this._cardWidthMode = 'compact';
      if (this._kioskMode) {
        this._activeTab = 'live';
        this._evViewMode = 'visual';
      }
      if (config && (config.visual_layout === 'auto' || config.visual_layout === 'boxed' || config.visual_layout === 'onhw')) {
        this._evLayoutMode = config.visual_layout;
      }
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
      this._fetchAdapterEvents(false, 'ev', 'ev_status_sensor');
      if (this._isSliding || this._isPointerDown || this._isEditingInput()) {
        this._pendingHassRender = true;
        return;
      }
      const acSig = this._getAdapterHealthSig('ev_status_sensor');
      const accSig = `${this._evAcc.limits ? 1 : 0}${this._evAcc.actions ? 1 : 0}`;
      const sig = `${this._activeTab}|v:${this._evViewMode}|l:${this._evLayoutMode}|w:${this._cardWidthMode}|acc:${accSig}|ac:${acSig}|${this._computeWatchedSignature(EV_WATCHED_KEYS)}`;
      if (sig === this._lastWatchedSig && this._shellKey) return;
      this._lastWatchedSig = sig;
      this._render();
    }

    _evAttrs() {
      const st = this._st('ev_status_sensor');
      return (st && st.attributes) ? st.attributes : {};
    }

    _getChargerCapabilities(attrs) {
      if (attrs && attrs.charger_capabilities && typeof attrs.charger_capabilities === 'object') {
        return attrs.charger_capabilities;
      }
      const wsDisp = this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.supports_display_lock;
      const backend = attrs.ev_backend || (this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.charger_backend) || 'victron_gx';
      return {
        supports_current_modulation: backend !== 'advisory',
        supports_display_lock: wsDisp !== undefined ? Boolean(wsDisp) : backend === 'victron_gx',
      };
    }

    _supportsDisplayLock(attrs) {
      const caps = this._getChargerCapabilities(attrs);
      return Boolean(caps.supports_display_lock);
    }

    _getEvPhases(attrs) {
      if (attrs.ev_phases === 1 || attrs.ev_phases === 3) return attrs.ev_phases;
      const metaPhase = this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.phase_mode;
      return metaPhase === 'single_phase' ? 1 : 3;
    }

    _getWiringLabel(attrs) {
      const pos = attrs.wiring_position || (this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.wiring_position) || 'ac_out';
      if (pos === 'separate_supply') return 'Separate Supply';
      if (pos === 'grid_direct') return 'Grid Direct';
      return pos === 'ac_in' ? 'AC-In (Grid Side)' : 'AC-Out (Essential)';
    }

    _isDualEvEnabled(attrs) {
      if (attrs && attrs.dual_ev_enabled) return true;
      return Boolean(this._wsMeta && this._wsMeta.ev_meta && this._wsMeta.ev_meta.dual_ev_enabled);
    }

    _resolveTwinCarAsset(vehName, vehAdapter, bayNum = 1) {
      const blob = `${String(vehName || '')} ${String(vehAdapter || '')}`.toLowerCase();
      let key = 'default', label = 'Standard EV', asset = EV_ASSET_URLS.twinDefault;
      if (blob.includes('guest') || blob.includes('unknown')) {
        key = 'default'; label = 'Standard EV'; asset = EV_ASSET_URLS.twinDefault;
      } else if (blob.includes('taycan') || blob.includes('porsche')) {
        key = 'taycan'; label = 'Porsche Taycan'; asset = EV_ASSET_URLS.twinTaycan;
      } else if (blob.includes('model y') || blob.includes('modely')) {
        key = 'modely'; label = 'Tesla Model Y'; asset = EV_ASSET_URLS.twinModely;
      } else if (blob.includes('model 3') || blob.includes('model3') || blob.includes('tesla')) {
        key = 'model3'; label = 'Tesla Model 3'; asset = EV_ASSET_URLS.twinModel3;
      } else if ((blob.includes('mini') || blob.includes('cooper')) && !blob.includes('bmw')) {
        key = 'mini'; label = 'MINI Cooper Electric'; asset = EV_ASSET_URLS.twinMini;
      } else if (blob.includes('id.4') || blob.includes('id4') || blob.includes('id 4') || blob.includes('id.3') || blob.includes('id3') || blob.includes('id.5') || blob.includes('volkswagen') || blob.includes('vw_id')) {
        key = 'id4'; label = 'Volkswagen ID.4'; asset = EV_ASSET_URLS.twinId4;
      } else if (blob.includes('ioniq 5') || blob.includes('ioniq5') || blob.includes('ionic 5') || blob.includes('ionic5') || blob.includes('hyundai')) {
        key = 'ioniq5'; label = 'Hyundai IONIQ 5'; asset = EV_ASSET_URLS.twinIoniq5;
      } else if (blob.includes('ev6') || blob.includes('ev 6') || blob.includes('kia') || blob.includes('kia_hyundai')) {
        key = 'ev6'; label = 'Kia EV6'; asset = EV_ASSET_URLS.twinEv6;
      } else if (blob.includes('mg4') || blob.includes('mg 4') || blob.includes('mg_saic') || blob.includes('saic')) {
        key = 'mg4'; label = 'MG4 EV'; asset = EV_ASSET_URLS.twinMg4;
      } else if (blob.includes('polestar')) {
        key = 'polestar2'; label = 'Polestar 2'; asset = EV_ASSET_URLS.twinPolestar2;
      } else if (blob.includes('ex30') || blob.includes('ex 30') || blob.includes('volvo')) {
        key = 'ex30'; label = 'Volvo EX30'; asset = EV_ASSET_URLS.twinEx30;
      } else if (blob.includes('renault 5') || blob.includes('renault5') || blob.includes('r5') || blob.includes('renault')) {
        key = 'renault5'; label = 'Renault 5 E-Tech'; asset = EV_ASSET_URLS.twinRenault5;
      }
      // Calibrated 960x720 parking-bay geometric centers & 4-wheel ground-footprint centers
      const bay = bayNum === 2
        ? { cx: 593.5, cy: 411.2, scale: 0.96, sockX: 481, sockY: 285 }
        : { cx: 418.2, cy: 469.1, scale: 1.00, sockX: 308, sockY: 336 };
      const specs = {
        taycan:    { w1: 33.0, asp: 311 / 520, mx: 0.490, my: 0.658, px: 0.505, py: 0.560, nr: [49, 180], nf: [279, 282], portStyle: 'taycan' },
        model3:    { w1: 31.5, asp: 328 / 520, mx: 0.490, my: 0.674, px: 0.088, py: 0.340, nr: [59, 193], nf: [289, 295], portStyle: 'rear_left' },
        modely:    { w1: 32.0, asp: 340 / 520, mx: 0.490, my: 0.680, px: 0.088, py: 0.350, nr: [60, 200], nf: [288, 304], portStyle: 'rear_left' },
        mini:      { w1: 26.8, asp: 363 / 520, mx: 0.482, my: 0.704, px: 0.145, py: 0.435, nr: [49, 226], nf: [283, 330], portStyle: 'mini' },
        id4:       { w1: 31.8, asp: 349 / 520, mx: 0.490, my: 0.685, px: 0.140, py: 0.420, nr: [55, 212], nf: [286, 316], portStyle: 'mini' },
        ev6:       { w1: 32.5, asp: 350 / 520, mx: 0.490, my: 0.685, px: 0.135, py: 0.415, nr: [56, 212], nf: [288, 316], portStyle: 'mini' },
        mg4:       { w1: 30.2, asp: 352 / 520, mx: 0.488, my: 0.690, px: 0.090, py: 0.360, nr: [58, 214], nf: [285, 318], portStyle: 'rear_left' },
        polestar2: { w1: 32.0, asp: 315 / 520, mx: 0.490, my: 0.668, px: 0.088, py: 0.345, nr: [58, 186], nf: [288, 286], portStyle: 'rear_left' },
        ex30:      { w1: 29.2, asp: 393 / 520, mx: 0.485, my: 0.710, px: 0.092, py: 0.370, nr: [54, 240], nf: [284, 354], portStyle: 'rear_left' },
        renault5:  { w1: 28.0, asp: 361 / 520, mx: 0.484, my: 0.700, px: 0.095, py: 0.365, nr: [52, 222], nf: [282, 326], portStyle: 'rear_left' },
        ioniq5:    { w1: 31.8, asp: 331 / 520, mx: 0.490, my: 0.680, px: 0.138, py: 0.410, nr: [56, 200], nf: [286, 300], portStyle: 'mini' },
        default:   { w1: 31.5, asp: 335 / 520, mx: 0.490, my: 0.692, px: 0.090, py: 0.350, nr: [61, 207], nf: [288, 302], portStyle: 'rear_left' },
      };
      const sp = specs[key];
      const sc = bay.scale;
      const wPct = sp.w1 * sc;
      const tw = 960 * (wPct / 100);
      const th = tw * sp.asp;
      const x0 = bay.cx - sp.mx * tw;
      const y0 = bay.cy - sp.my * th;
      const s = tw / 520;
      const nrX = x0 + sp.nr[0] * s;
      const nrY = y0 + sp.nr[1] * s;
      const nfX = x0 + sp.nf[0] * s;
      const nfY = y0 + sp.nf[1] * s;
      const portX = Math.round(x0 + sp.px * tw);
      const portY = Math.round(y0 + sp.py * th);
      const sx = bay.sockX;
      const sy = bay.sockY;
      const lerpPt = (a, b, t) => [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])];
      const splitCubic = (p0, p1, p2, p3, t) => {
        const p01 = lerpPt(p0, p1);
        const p12 = lerpPt(p1, p2);
        const p23 = lerpPt(p2, p3);
        const p012 = lerpPt(p01, p12);
        const p123 = lerpPt(p12, p23);
        const p0123 = lerpPt(p012, p123);
        return [[p0, p01, p012, p0123], [p0123, p123, p23, p3]];
      };
      const fmtSvg = (segs) => {
        if (!segs.length) return '';
        const f = (v) => v.toFixed(1);
        const out = [`M ${f(segs[0][0][0])} ${f(segs[0][0][1])}`];
        for (const [, c1, c2, p3] of segs) {
          out.push(`C ${f(c1[0])} ${f(c1[1])}, ${f(c2[0])} ${f(c2[1])}, ${f(p3[0])} ${f(p3[1])}`);
        }
        return out.join(' ');
      };
      let backPath = '';
      let frontPath = '';
      let shadowPath = '';
      if (sp.portStyle === 'taycan') {
        // 3 C1-continuous elastic arcs (exact De Casteljau split at t=0.56 behind rear haunch — 0 deg kink!)
        const slopeFl = (nfY - nrY) / Math.max(1, nfX - nrX);
        const angFl = Math.atan(slopeFl);
        const ux = Math.cos(angFl);
        const uy = Math.sin(angFl);
        const p0 = [sx, sy];
        const p1 = [nrX + 2 * sc, nrY + 14 * sc];
        const seg1 = [p0, [sx - 12 * sc, sy + 58 * sc], [p1[0] - 62 * sc * ux, p1[1] - 62 * sc * uy], p1];
        const p2 = [portX - 48 * sc, nrY + 14 * sc + (portX - 48 * sc - nrX) * slopeFl];
        const dFl = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
        const seg2 = [p1, [p1[0] + dFl * 0.33 * ux, p1[1] + dFl * 0.33 * uy], [p2[0] - dFl * 0.33 * ux, p2[1] - dFl * 0.33 * uy], p2];
        const p3 = [portX, portY];
        const seg3 = [p2, [p2[0] + 46 * sc * ux, p2[1] + 46 * sc * uy], [portX + 12 * sc, portY + 34 * sc], p3];
        const [bs1, fs1] = splitCubic(seg1[0], seg1[1], seg1[2], seg1[3], 0.56);
        backPath = fmtSvg([bs1]);
        frontPath = fmtSvg([fs1, seg2, seg3]);
        shadowPath = fmtSvg([fs1, seg2]);
      } else if (sp.portStyle === 'mini') {
        // Deep hanging U-loop with true circular bottom arc (R ≈ 22-24 px, 0 deg kink, exact splitCubic at t=0.42)
        const xL = nrX - 34 * sc;
        const yBot = nrY + 14 * sc;
        const rU = (portX - xL) / 2;
        const yTurn = yBot - rU;
        const pIn = [xL, yTurn];
        const pBot = [xL + rU, yBot];
        const pOut = [portX, yTurn];
        const kappa = 0.5522847 * rU;
        const d1 = Math.max(18, pIn[1] - sy);
        const seg1 = [[sx, sy], [sx - 4 * sc, sy + d1 * 0.42], [pIn[0], pIn[1] - d1 * 0.42], pIn];
        const seg2 = [pIn, [pIn[0], pIn[1] + kappa], [pBot[0] - kappa, pBot[1]], pBot];
        const seg3 = [pBot, [pBot[0] + kappa, pBot[1]], [pOut[0], pOut[1] + kappa], pOut];
        const d4 = Math.max(10, pOut[1] - portY);
        const seg4 = [pOut, [pOut[0], pOut[1] - d4 * 0.33], [portX, portY + d4 * 0.33], [portX, portY]];
        const [bs1, fs1] = splitCubic(seg1[0], seg1[1], seg1[2], seg1[3], 0.42);
        backPath = fmtSvg([bs1]);
        frontPath = fmtSvg([fs1, seg2, seg3, seg4]);
        shadowPath = fmtSvg([seg2, seg3]);
      } else {
        // Model 3 & Standard EV (rear-left taillight port): deep hanging U-loop down behind rear bumper
        // with a true circular bottom arc (R ≈ 20-21 px, 0 deg kink, clear of grass, splitCubic at t=0.48)
        const xL = x0 - 15 * sc;
        const yBot = nrY + 8 * sc;
        const rU = (portX - xL) / 2;
        const yTurn = yBot - rU;
        const pIn = [xL, yTurn];
        const pBot = [xL + rU, yBot];
        const pOut = [portX, yTurn];
        const kappa = 0.5522847 * rU;
        const d1 = Math.max(18, pIn[1] - sy);
        const seg1 = [[sx, sy], [sx - 6 * sc, sy + d1 * 0.42], [pIn[0], pIn[1] - d1 * 0.42], pIn];
        const seg2 = [pIn, [pIn[0], pIn[1] + kappa], [pBot[0] - kappa, pBot[1]], pBot];
        const seg3 = [pBot, [pBot[0] + kappa, pBot[1]], [pOut[0], pOut[1] + kappa], pOut];
        const d4 = Math.max(10, pOut[1] - portY);
        const seg4 = [pOut, [pOut[0], pOut[1] - d4 * 0.33], [portX, portY + d4 * 0.33], [portX, portY]];
        const [bs1, fs1] = splitCubic(seg1[0], seg1[1], seg1[2], seg1[3], 0.48);
        backPath = fmtSvg([bs1]);
        frontPath = fmtSvg([fs1, seg2, seg3, seg4]);
        shadowPath = fmtSvg([seg2, seg3]);
      }
      return {
        key, label, asset,
        style: `left:${((x0 / 960) * 100).toFixed(2)}%;top:${((y0 / 720) * 100).toFixed(2)}%;width:${wPct.toFixed(2)}%;`,
        portX, portY, sx, sy, backPath, frontPath, shadowPath,
      };
    }

    _renderTwinVisualLiveTab(ctx) {
      const { attrs, evPowerKw, evPhases, wiringLbl, statusStr, connected, charging, vehName, vehSoc, targetSoc, targetAmps, actualLimitA, evMode, sessionKwh, sessionSolarPct, sessionCost, fourthTileLabel, fourthTileVal, fourthTileCls, statusPillHtml, displayLockBtnHtml, timelineHtml } = ctx;
      const evMeta = (this._wsMeta && this._wsMeta.ev_meta) || {};
      const bay2 = (attrs && attrs.bay2 && typeof attrs.bay2 === 'object') ? attrs.bay2 : {
        name: evMeta.charger2_name || 'Wallbox 02',
        wiring_label: evMeta.charger2_wiring_position === 'separate_supply' ? 'Separate Supply' : (evMeta.charger2_wiring_position === 'grid_direct' ? 'Grid Direct' : (evMeta.charger2_wiring_position === 'ac_in' ? 'AC-In (Grid Side)' : 'AC-Out (Inverter)')),
        phases: evMeta.charger2_phase_mode === 'three_phase' ? 3 : 1,
        phase_label: evMeta.charger2_phase_mode === 'three_phase' ? '3P' : `1P ${evMeta.charger2_phase_line || 'L1'}`,
        connected: false,
        charging: false,
        power_kw: 0,
        target_amps: 0,
        actual_limit_a: null,
        mode: this._str('ev2_mode', 'Auto'),
        status: 'Disconnected',
        reason: 'Wallbox 02 ready.',
        vehicle_name: 'Empty Bay',
        vehicle_soc_pct: null,
        target_soc_pct: 80,
        session_kwh: 0,
        session_cost_gbp: 0,
        session_solar_pct: 0,
        solar_cascade_state: 'Idle',
        phase_assist_split: {},
      };
      const bay1Name = attrs.charger1_name || evMeta.charger1_name || 'Wallbox 01';
      const bay2Name = bay2.name || evMeta.charger2_name || 'Wallbox 02';
      const b1Car = connected ? this._resolveTwinCarAsset(vehName, attrs.detected_vehicle_adapter, 1) : null;
      const b2Car = bay2.connected ? this._resolveTwinCarAsset(bay2.vehicle_name, '', 2) : null;

      const b1Col = !connected ? '#38bdf8' : (charging ? (sessionSolarPct >= 50 ? '#22c55e' : '#38bdf8') : '#f59e0b');
      const b2Col = !bay2.connected ? '#22c55e' : (bay2.charging ? (Number(bay2.session_solar_pct || 0) >= 50 ? '#22c55e' : '#10b981') : '#f59e0b');
      const b1Dur = !charging ? '0s' : (evPowerKw >= 10 ? '0.75s' : '1.25s');
      const b2Dur = !bay2.charging ? '0s' : (Number(bay2.power_kw || 0) >= 5 ? '0.85s' : '1.35s');
      const amp1 = actualLimitA !== null ? `${Number(actualLimitA).toFixed(0)}A` : (targetAmps > 0 ? `${targetAmps}A` : '—');
      const amp2 = bay2.actual_limit_a != null ? `${Number(bay2.actual_limit_a).toFixed(0)}A` : (Number(bay2.target_amps || 0) > 0 ? `${bay2.target_amps}A` : '—');
      const totKw = Number(attrs.total_ev_power_kw != null ? attrs.total_ev_power_kw : (evPowerKw + Number(bay2.power_kw || 0)));
      const prioMode = this._str('ev_dual_priority', bay2.priority_mode || 'Deadline First');
      const cascState = String(bay2.solar_cascade_state || 'Idle');
      const paSplit = (bay2.phase_assist_split && typeof bay2.phase_assist_split === 'object') ? bay2.phase_assist_split : {};

      const renderBayBackSvg = (car, col, isChg, dur, cls, filterId) => (car && car.backPath) ? `
        <svg class="evis-svg ${cls}" viewBox="0 0 960 720" aria-hidden="true">
          <defs>
            <filter id="${filterId}"><feGaussianBlur stdDeviation="2.4" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          <path d="${car.backPath}" fill="none" stroke="#0b1220" stroke-width="6" stroke-linecap="round" />
          <path d="${car.backPath}" fill="none" stroke="${col}" stroke-width="2.4" stroke-linecap="round" opacity="${isChg ? '0.52' : '0.30'}" filter="url(#${filterId})" />
          ${isChg ? `<path class="evis-cable-flow" style="--evis-flow-dur:${dur};" d="${car.backPath}" fill="none" stroke="${col}" stroke-width="2.4" stroke-dasharray="9 12" stroke-linecap="round" />` : ''}
          <circle cx="${car.sx}" cy="${car.sy}" r="4.2" fill="#1e293b" stroke="${col}" stroke-width="1.8" filter="url(#${filterId})" />
        </svg>
      ` : '';

      const renderBayFrontSvg = (car, col, isChg, dur, cls, filterId) => car ? `
        <svg class="evis-svg ${cls}" viewBox="0 0 960 720" aria-hidden="true">
          <defs>
            <filter id="${filterId}"><feGaussianBlur stdDeviation="2.6" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          ${car.shadowPath ? `<path d="${car.shadowPath}" transform="translate(0, 3)" fill="none" stroke="rgba(0,0,0,0.52)" stroke-width="9" stroke-linecap="round" stroke-linejoin="round" />` : ''}
          <path d="${car.frontPath}" fill="none" stroke="#0b1220" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" />
          <path d="${car.frontPath}" fill="none" stroke="${col}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" opacity="${isChg ? '0.62' : '0.34'}" filter="url(#${filterId})" />
          ${isChg ? `<path class="evis-cable-flow" style="--evis-flow-dur:${dur};" d="${car.frontPath}" fill="none" stroke="${col}" stroke-width="2.6" stroke-dasharray="9 12" stroke-linecap="round" stroke-linejoin="round" />` : ''}
          <circle cx="${car.portX}" cy="${car.portY}" r="4.8" fill="${col}" stroke="#fff" stroke-width="1.4" filter="url(#${filterId})" />
        </svg>
      ` : '';

      const twinBackSvg = renderBayBackSvg(b2Car, b2Col, bay2.charging, b2Dur, 'evis-twin-b2-back', 'evisTwinGlowB2B');
      const b2FrontSvg = renderBayFrontSvg(b2Car, b2Col, bay2.charging, b2Dur, 'evis-twin-b2-front', 'evisTwinGlowB2F');
      const b1BackSvg = renderBayBackSvg(b1Car, b1Col, charging, b1Dur, 'evis-twin-b1-back', 'evisTwinGlowB1B');
      const b1FrontSvg = renderBayFrontSvg(b1Car, b1Col, charging, b1Dur, 'evis-twin-b1-front', 'evisTwinGlowB1F');

      const twinSvg = `
        <svg class="evis-svg evis-twin-leds" viewBox="0 0 960 720" aria-hidden="true">
          <defs>
            <filter id="evisTwinGlow"><feGaussianBlur stdDeviation="2.8" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          <ellipse class="evis-wb-led ${charging ? 'pulse' : ''}" cx="301" cy="325" rx="6.5" ry="8.0" transform="rotate(-12 301 325)" fill="none" stroke="${b1Col}" stroke-width="2.2" filter="url(#evisTwinGlow)" opacity="${connected ? '0.92' : '0.45'}" />
          <ellipse class="evis-wb-led ${bay2.charging ? 'pulse' : ''}" cx="474" cy="273" rx="6.5" ry="8.0" transform="rotate(-12 474 273)" fill="none" stroke="${b2Col}" stroke-width="2.2" filter="url(#evisTwinGlow)" opacity="${bay2.connected ? '0.92' : '0.45'}" />
        </svg>
      `;

      const bay1Card = `
        <div class="evis-box ac-cyan" data-tab-jump="settings">
          <div class="evis-box-top">
            <span class="evis-box-title">${escHtml(bay1Name)} · ${escHtml(connected ? vehName : 'Empty Bay')}</span>
            <span class="evis-tag ${charging ? 'cyan' : (connected ? 'amber' : '')}">${escHtml(evMode)}</span>
          </div>
          <div class="evis-box-val">${evPowerKw.toFixed(2)} kW ${vehSoc !== null ? `<span class="evis-sub-inline">· ${vehSoc.toFixed(0)}% / ${targetSoc.toFixed(0)}%</span>` : ''}</div>
          <div class="evis-box-sub">${amp1} · ${evPhases}P · ${escHtml(wiringLbl)} · ${sessionKwh.toFixed(1)} kWh (£${sessionCost.toFixed(2)})</div>
        </div>`;

      const bay2Card = `
        <div class="evis-box ac-green" data-tab-jump="settings">
          <div class="evis-box-top">
            <span class="evis-box-title">${escHtml(bay2Name)} · ${escHtml(bay2.connected ? bay2.vehicle_name : 'Empty Bay')}</span>
            <span class="evis-tag ${bay2.charging ? 'green' : (bay2.connected ? 'amber' : '')}">${escHtml(bay2.mode || 'Auto')}</span>
          </div>
          <div class="evis-box-val">${Number(bay2.power_kw || 0).toFixed(2)} kW ${bay2.vehicle_soc_pct != null ? `<span class="evis-sub-inline">· ${Number(bay2.vehicle_soc_pct).toFixed(0)}% / ${Number(bay2.target_soc_pct || 80).toFixed(0)}%</span>` : ''}</div>
          <div class="evis-box-sub">${amp2} · ${escHtml(bay2.phase_label || '1P L1')} · ${escHtml(bay2.wiring_label || 'AC-Out')} · ${Number(bay2.session_kwh || 0).toFixed(1)} kWh (£${Number(bay2.session_cost_gbp || 0).toFixed(2)})</div>
        </div>`;

      const coordCard = `
        <div class="evis-box ac-purple" data-tab-jump="settings">
          <div class="evis-box-top">
            <span class="evis-box-title">Dual-Bay Coordination · ${escHtml(fourthTileLabel)}</span>
            <span class="evis-tag purple">${escHtml(prioMode)}</span>
          </div>
          <div class="evis-box-val ${fourthTileCls}">${totKw.toFixed(2)} kW Total <span class="evis-sub-inline">· ${escHtml(fourthTileVal)}</span></div>
          <div class="evis-box-sub">${(paSplit.independent_supplies || attrs.wiring_position === 'separate_supply' || bay2.wiring === 'separate_supply') ? '<strong>Independent Supplies</strong> · Separate Fuses (No Cross-Throttle or Solar Share)' : `Solar Cascade: <strong>${escHtml(cascState)}</strong>${paSplit.throttled ? ` · <strong class="amber">PhaseAssist Split (${escHtml(paSplit.limiting_phase || 'L1')})</strong>` : ' · PhaseAssist Headroom OK'}`}</div>
        </div>`;

      return `
        ${this._renderEvViewSubbar(statusPillHtml, displayLockBtnHtml)}
        <div class="evis-root evis-twin-root">
          <div class="evis-strip">
            <div class="evis-strip-item"><span class="evis-dot" style="background:${b1Col}"></span>${escHtml(bay1Name)}: <strong>${evPowerKw.toFixed(1)} kW</strong> (${evPhases}P)</div>
            <div class="evis-strip-item"><span class="evis-dot" style="background:${b2Col}"></span>${escHtml(bay2Name)}: <strong>${Number(bay2.power_kw || 0).toFixed(1)} kW</strong> (${escHtml(bay2.phase_label || '1P')})</div>
            <div class="evis-strip-item"><span class="evis-dot" style="background:#a855f7"></span>Priority: <strong>${escHtml(prioMode)}</strong></div>
          </div>

          <div class="evis-stage evis-twin-stage">
            <div class="evis-stage-inner">
              <img class="evis-img-layer evis-twin-base" src="${escHtml(EV_ASSET_URLS.twinBase)}" alt="GridIQ Twin-Bay 3D EV Driveway" decoding="async" />
              ${twinBackSvg}
              ${b2Car ? `<img class="evis-twin-car evis-twin-car-b2" style="${b2Car.style}" src="${escHtml(b2Car.asset)}" alt="${escHtml(b2Car.label)}" decoding="async" />` : ''}
              ${b2FrontSvg}
              ${b1BackSvg}
              ${b1Car ? `<img class="evis-twin-car evis-twin-car-b1" style="${b1Car.style}" src="${escHtml(b1Car.asset)}" alt="${escHtml(b1Car.label)}" decoding="async" />` : ''}
              ${b1FrontSvg}
              ${twinSvg}
            </div>
            <div class="evis-vignette" aria-hidden="true"></div>
          </div>

          <div class="evis-twin-cards">${bay1Card}${bay2Card}</div>
          ${coordCard}

          <div class="brain-card" data-tab-jump="settings">
            <div class="brain-icon">⚡</div>
            <div class="brain-text">
              <div class="brain-title">${escHtml(statusStr)}${bay2.connected ? ` · ${escHtml(bay2Name)}: ${escHtml(bay2.status)}` : ''}</div>
              <div class="brain-sub">${escHtml(attrs.reason || 'Awaiting next EV evaluation tick.')}</div>
            </div>
            <div class="brain-arrow">›</div>
          </div>

          ${this._kioskMode ? '' : timelineHtml}
        </div>
      `;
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
      const supportsDisp = this._supportsDisplayLock(attrs);
      const capHours = Number(attrs.smart_slot_cap_hours ?? attrs.iog_cap_hours ?? 6);

      if (!evAutoOn) {
        alerts.push(`
          <div class="alert alert-red" data-toggle="ev_automation_enable"
               data-tip="Click to re-enable GridIQ EV automation">
            <span class="alert-dot"></span>
            <div class="alert-body">
              <div class="alert-title">EV Automation Paused — Manual Charger Control Active</div>
              <div class="alert-sub">All GridIQ charger writes halted${supportsDisp ? ' &amp; Display Control unlocked (Reg 5050)' : ''}. House battery unaffected · Click to resume.</div>
            </div>
          </div>
        `);
      }

      if (attrs.refresh_in_progress) {
        alerts.push(`
          <div class="alert alert-cyan">
            <span class="alert-dot"></span>
            <div class="alert-body">
              <div class="alert-title">Refreshing Vehicle Data…</div>
              <div class="alert-sub">Waking home vehicle(s) and polling fresh plug-in &amp; SoC state from vehicle integrations.</div>
            </div>
          </div>
        `);
      }

      if (attrs.throttled_by_phase_guard) {
        const paLimTxt = attrs.phase_limit_kw ? `${Number(attrs.phase_limit_kw).toFixed(1)} kW/ph` : 'PhaseAssist ceiling';
        alerts.push(`
          <div class="alert alert-amber" data-tab-jump="fleet">
            <span class="alert-dot"></span>
            <div class="alert-body">
              <div class="alert-title">PhaseAssist EV Throttling Active</div>
              <div class="alert-sub">Peak phase at ${Number(attrs.max_phase_load_kw || 0).toFixed(1)} kW (PhaseAssist soft limit ${paLimTxt}) — EV charge current dynamically coordinated.</div>
            </div>
          </div>
        `);
      }

      if (capHours > 0 && (attrs.smart_slot_cap_reached ?? attrs.iog_cap_reached) && (attrs.detected_vehicle_control === 'supplier_smart' || attrs.detected_vehicle_control === 'octopus_iog')) {
        alerts.push(`
          <div class="alert alert-amber">
            <span class="alert-dot"></span>
            <div class="alert-body">
              <div class="alert-title">Supplier Smart-Slot Daily Allowance Reached</div>
              <div class="alert-sub">${Number(attrs.smart_slot_used_hours ?? attrs.iog_used_hours ?? 0).toFixed(1)} / ${capHours.toFixed(0)} h used in current midday-to-midday window — holding outside off-peak to avoid peak billing.</div>
            </div>
          </div>
        `);
      }

      if (attrs.free_energy_cap_reached) {
        alerts.push(`
          <div class="alert alert-cyan">
            <span class="alert-dot"></span>
            <div class="alert-body">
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
      const evPlan = attrs.ev_plan && typeof attrs.ev_plan === 'object' ? attrs.ev_plan : null;
      const evPlanSlots = evPlan && Array.isArray(evPlan.planned_slots) ? evPlan.planned_slots : [];
      addDispatchBar(evPlanSlots, 'rgba(38,198,218,0.46)', 'rgba(128,222,234,0.95)');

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

      const smartSlotLive = Boolean(attrs.smart_slot_active ?? attrs.iog_active);
      const passiveMode = Boolean(attrs.smart_slot_passive_mode);
      const upcoming = (Array.isArray(attrs.planned_dispatches) ? attrs.planned_dispatches : []).slice(0, 6);
      const slotChips = upcoming.length
        ? `<div class="ev-slot-chips">${upcoming.map((s) => {
            const label = `${fmtHhmm(s.start)}–${fmtHhmm(s.end)}`;
            const src = String(s.source || 'SMART').toUpperCase();
            return `<span class="ev-slot-chip"><span class="ev-slot-dot"></span>${escHtml(label)} <small>${escHtml(src)}</small></span>`;
          }).join('')}</div>`
        : `<div class="ev-slot-empty">${
            passiveMode
              ? 'Passive wallbox mode active — wallbox stays armed so your supplier app can start smart slots directly.'
              : 'No upcoming supplier smart-charging slots published.'
          }</div>`;

      return `
        <div class="chart-card">
          <div class="chart-header">
            <div class="chart-title-wrap">
              <span class="chart-title">24-Hour EV &amp; Tariff Schedule</span>
              ${smartSlotLive ? '<span class="var-pill var-ahead">Smart Slot Live</span>' : ''}
              ${passiveMode && !smartSlotLive ? '<span class="var-pill var-cyan">Passive Wallbox</span>' : ''}
              ${(attrs.smart_slot_paused_by_gridiq ?? attrs.iog_smart_charge_paused_by_gridiq) ? '<span class="var-pill var-amber">Supplier Paused · Solar</span>' : ''}
            </div>
            <div class="chart-legend">
              <span class="leg"><i style="background:#26C6DA"></i>48h Plan</span>
              <span class="leg"><i style="background:#00E676"></i>Smart Slots</span>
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
          ${evPlan && evPlan.summary ? `
            <div class="ev-plan-strip ${Number(evPlan.shortfall_kwh || 0) > 0.5 ? 'warn' : (evPlan.active_now ? 'live' : '')}">
              <span class="ev-plan-badge">${evPlan.active_now ? '48H PLAN LIVE' : (evPlan.plugged_in ? '48H EV PLAN' : 'NEXT CHEAPEST')}</span>
              <span>${escHtml(evPlan.summary)}</span>
            </div>
          ` : ''}
          ${slotChips}
        </div>
      `;
    }

    _getPhaseAssistSummary(attrs) {
      const paFuseA = this._num('main_fuse_amps', 0);
      const paMargin = this._num('phase_assist_margin_pct', 90);
      const paPassA = this._num('inverter_passthrough_amps', 0);
      const wiringPos = attrs.wiring_position || 'ac_out';
      const liveLimits = [];
      if (paFuseA > 0) liveLimits.push((paFuseA * 0.23) * (paMargin / 100));
      if (paPassA > 0 && wiringPos === 'ac_out') liveLimits.push((paPassA * 0.23) * (paMargin / 100));
      const paLimitKw = Number(attrs.phase_limit_kw) > 0
        ? Number(attrs.phase_limit_kw)
        : (liveLimits.length ? Math.min(...liveLimits) : 0);
      const paArmed = paLimitKw > 0;
      const throttled = Boolean(attrs.throttled_by_phase_guard);
      const shortPill = paArmed
        ? `${throttled ? 'PA Throttling' : 'PA'} ${paLimitKw.toFixed(1)} kW/ph`
        : 'PA Off';
      const detail = paArmed
        ? `PhaseAssist soft ceiling: ${paLimitKw.toFixed(1)} kW/ph (managed in Energy Card → Controls → Hardware & Limits).`
        : 'PhaseAssist Off — configure Main Fuse in Energy Card → Controls → Hardware & Limits to enable per-phase coordination.';
      return { paArmed, paLimitKw, throttled, shortPill, detail };
    }

    _isEvOnHwMode() {
      return this._evLayoutMode === 'onhw' || (this._evLayoutMode === 'auto' && !this._kioskMulti && this._cardWidthMode !== 'wide');
    }

    _resolveEvCarProfile(attrs, connected) {
      if (!connected) return null;
      const vehName = String(attrs.detected_vehicle_name || this._str('ev_detected_vehicle', '') || '').toLowerCase();
      const overrideVal = String(this._str('ev_vehicle_override', '') || '').toLowerCase();
      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const detectedId = attrs.detected_vehicle_id;
      const matchedVeh = vehicles.find((v) => v && (
        (detectedId && v.id === detectedId) ||
        (vehName && String(v.name || '').toLowerCase() === vehName)
      )) || null;
      const adapterId = String((matchedVeh && matchedVeh.adapter_id) || '').toLowerCase();

      const probe = `${vehName} ${overrideVal !== 'auto-detect' ? overrideVal : ''}`.trim();
      if (probe.includes('guest') || probe.includes('unknown')) {
        return EV_CAR_PROFILES.default;
      }
      if (probe.includes('taycan') || probe.includes('porsche') || adapterId === 'porsche') {
        return EV_CAR_PROFILES.taycan;
      }
      if (probe.includes('model y') || probe.includes('modely')) {
        return EV_CAR_PROFILES.modely;
      }
      if (probe.includes('model 3') || probe.includes('model3') || probe.includes('tesla') || adapterId === 'tesla') {
        return EV_CAR_PROFILES.model3;
      }
      if (probe.includes('mini') || probe.includes('cooper') || (adapterId === 'mini_bmw' && !probe.includes('bmw'))) {
        return EV_CAR_PROFILES.mini;
      }
      if (probe.includes('id.4') || probe.includes('id4') || probe.includes('id 4') || probe.includes('id.3') || probe.includes('id3') || probe.includes('id.5') || probe.includes('volkswagen') || adapterId === 'vw_id') {
        return EV_CAR_PROFILES.id4;
      }
      if (probe.includes('ioniq 5') || probe.includes('ioniq5') || probe.includes('ionic 5') || probe.includes('ionic5') || probe.includes('hyundai')) {
        return EV_CAR_PROFILES.ioniq5;
      }
      if (probe.includes('ev6') || probe.includes('ev 6') || probe.includes('kia') || adapterId === 'kia_hyundai') {
        return EV_CAR_PROFILES.ev6;
      }
      if (probe.includes('mg4') || probe.includes('mg 4') || adapterId === 'mg_saic') {
        return EV_CAR_PROFILES.mg4;
      }
      if (probe.includes('polestar') || adapterId === 'polestar') {
        return EV_CAR_PROFILES.polestar2;
      }
      if (probe.includes('ex30') || probe.includes('ex 30') || probe.includes('volvo') || adapterId === 'volvo') {
        return EV_CAR_PROFILES.ex30;
      }
      if (probe.includes('renault 5') || probe.includes('renault5') || probe.includes('r5') || probe.includes('renault') || adapterId === 'renault') {
        return EV_CAR_PROFILES.renault5;
      }
      return EV_CAR_PROFILES.default;
    }

    _renderEvViewSubbar(statusPillHtml, displayLockBtnHtml = '') {
      if (this._kioskMode || this._activeTab !== 'live') return '';
      const isVis = this._evViewMode === 'visual';
      const layLbl = this._evLayoutMode === 'boxed' ? '⊞ Boxed' : (this._evLayoutMode === 'onhw' ? '◎ On-HW' : '⊞ Auto');
      return `
        <div class="evis-subbar">
          <div class="evis-subbar-left">${statusPillHtml}${displayLockBtnHtml}</div>
          <div class="evis-subbar-right">
            ${isVis ? `<button type="button" class="evis-sub-btn" data-ev-layout-cycle title="Cycle 3D Layout: Auto / Boxed / On-Hardware">${layLbl}</button>` : ''}
            <div class="seg-group evis-sub-seg">
              <button type="button" class="seg-btn ${isVis ? 'active' : ''}" data-ev-view-set="visual">Visual</button>
              <button type="button" class="seg-btn ${!isVis ? 'active' : ''}" data-ev-view-set="classic">Classic</button>
            </div>
          </div>
        </div>
      `;
    }

    _renderVisualLiveTab(ctx) {
      const {
        attrs, evAutoOn, isAdvisory, evPowerKw, evPhases, wiringLbl, statusStr,
        connected, charging, vehName, ownerBadge, inferredBadge, vehSoc, vehSocIsCached, targetSoc,
        targetAmps, actualLimitA, evMode, sessionKwh, sessionSolarPct, sessionGridPct,
        sessionCost, fourthTileLabel, fourthTileVal, fourthTileCls, solarProf, expP, offP,
        statusPillHtml, displayLockBtnHtml, modeCardHtml, timelineHtml,
      } = ctx;

      const hasSolar = !(this._wsMeta && this._wsMeta.features && this._wsMeta.features.solar_pv === false);
      const carProfile = this._resolveEvCarProfile(attrs, connected);
      const isSolarCharge = charging && (sessionSolarPct >= 50 || evMode === 'Solar Only');
      const isOnHw = this._isEvOnHwMode();
      const isStackedBoxed = !isOnHw && this._cardWidthMode === 'compact';
      const modeCls = isOnHw ? 'evis-mode-onhw' : (isStackedBoxed ? 'evis-mode-stacked' : 'evis-mode-boxed');

      const cableColor = !connected
        ? '#38bdf8'
        : (charging ? (isSolarCharge ? '#22c55e' : '#38bdf8') : '#f59e0b');
      const flowDur = !charging ? '0s' : (evPowerKw >= 10 ? '0.75s' : (evPowerKw >= 4 ? '1.15s' : '1.75s'));
      const ledColor = !evAutoOn ? '#ef4444' : (charging ? cableColor : (connected ? '#f59e0b' : '#38bdf8'));

      const behindCableSvg = (connected && carProfile && carProfile.backPath) ? `
        <svg class="evis-svg evis-svg-back" viewBox="0 0 960 720" aria-hidden="true">
          <path d="${carProfile.backPath}" fill="none" stroke="#0b1220" stroke-width="6.5" stroke-linecap="round" />
          <path d="${carProfile.backPath}" fill="none" stroke="${cableColor}" stroke-width="2.4" stroke-linecap="round" opacity="${charging ? '0.45' : '0.28'}" />
          ${charging ? `<path class="evis-cable-flow" style="--evis-flow-dur:${flowDur};" d="${carProfile.backPath}" fill="none" stroke="${cableColor}" stroke-width="2.8" stroke-dasharray="10 14" stroke-linecap="round" />` : ''}
        </svg>
      ` : '';

      const frontCableSvg = `
        <svg class="evis-svg evis-svg-front" viewBox="0 0 960 720" aria-hidden="true">
          <defs>
            <filter id="evisGlow"><feGaussianBlur stdDeviation="3.2" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          <ellipse class="evis-wb-led ${charging ? 'pulse' : ''}" cx="678" cy="309" rx="7.5" ry="11" transform="rotate(-14 678 309)" fill="none" stroke="${ledColor}" stroke-width="2.2" filter="url(#evisGlow)" opacity="${connected ? '0.92' : '0.45'}" />
          ${connected && carProfile ? `
            <path d="${carProfile.frontPath}" fill="none" stroke="#0b1220" stroke-width="6.5" stroke-linecap="round" />
            <path d="${carProfile.frontPath}" fill="none" stroke="${cableColor}" stroke-width="2.8" stroke-linecap="round" opacity="${charging ? '0.50' : '0.30'}" filter="url(#evisGlow)" />
            ${charging ? `<path class="evis-cable-flow" style="--evis-flow-dur:${flowDur};" d="${carProfile.frontPath}" fill="none" stroke="${cableColor}" stroke-width="2.8" stroke-dasharray="10 14" stroke-linecap="round" />` : ''}
            <circle cx="674" cy="348" r="4.8" fill="#1e293b" stroke="${cableColor}" stroke-width="2" filter="url(#evisGlow)" />
            <circle cx="${carProfile.portX}" cy="${carProfile.portY}" r="5.2" fill="${cableColor}" stroke="#ffffff" stroke-width="1.5" filter="url(#evisGlow)" opacity="${charging ? '0.95' : '0.78'}" />
          ` : ''}
        </svg>
      `;

      const socDisplay = vehSoc !== null
        ? `${vehSocIsCached ? '~' : ''}${vehSoc.toFixed(0)}% <span class="evis-sub-inline">${vehSocIsCached ? '(asleep) · ' : ''}/ ${targetSoc.toFixed(0)}%</span>`
        : (connected ? (charging ? `${evPowerKw.toFixed(2)} kW` : 'Connected') : 'Empty Bay');
      const ampStr = actualLimitA !== null ? `${actualLimitA.toFixed(0)}A` : (targetAmps > 0 ? `${targetAmps}A` : '—');
      const modelSub = carProfile ? carProfile.label : 'Unplugged · Ready';

      const boxVehicle = `
        <div class="evis-box ac-cyan" data-tab-jump="fleet">
          <div class="evis-box-top">
            <span class="evis-box-title">${escHtml(connected ? vehName : 'No Vehicle Connected')}</span>
            ${ownerBadge}
          </div>
          <div class="evis-box-val">${socDisplay}</div>
          <div class="evis-box-sub">${escHtml(modelSub)}${inferredBadge ? ' · Inferred' : ''}${vehSoc !== null ? ` · Target ${targetSoc.toFixed(0)}%` : ''}</div>
        </div>`;
      const boxCharger = `
        <div class="evis-box ac-green">
          <div class="evis-box-top">
            <span class="evis-box-title">Wallbox Charger</span>
            <span class="evis-tag ${charging ? (isSolarCharge ? 'green' : 'cyan') : (connected ? 'amber' : '')}">${charging ? (isSolarCharge ? 'Solar' : 'Charging') : (connected ? 'Waiting' : 'Ready')}</span>
          </div>
          <div class="evis-box-val">${evPowerKw.toFixed(2)} kW</div>
          <div class="evis-box-sub">Limit <strong>${ampStr}</strong> · ${evPhases}P · ${escHtml(wiringLbl)}${attrs.throttled_by_phase_guard ? ' · <strong class="amber">Throttled</strong>' : ''}</div>
        </div>`;
      const boxSession = `
        <div class="evis-box ac-amber">
          <div class="evis-box-top">
            <span class="evis-box-title">Session Energy &amp; Cost</span>
            <span class="evis-tag amber">£${sessionCost.toFixed(2)}</span>
          </div>
          <div class="evis-box-val">${sessionKwh.toFixed(1)} kWh</div>
          <div class="evis-box-sub">${hasSolar ? `Solar ${sessionSolarPct}% · Grid ${sessionGridPct}% · ` : 'Grid Charged · '}${(this._num('active_import_rate', 0) * 100).toFixed(1)}p/kWh</div>
        </div>`;
      const boxSchedule = `
        <div class="evis-box ac-purple" data-tab-jump="settings">
          <div class="evis-box-top">
            <span class="evis-box-title">${escHtml(fourthTileLabel)}</span>
            <span class="evis-tag purple">${escHtml(evMode)}</span>
          </div>
          <div class="evis-box-val ${fourthTileCls}">${escHtml(fourthTileVal)}</div>
          <div class="evis-box-sub">${hasSolar ? (solarProf ? `Solar Beats Export (${expP.toFixed(1)}p ≤ ${offP.toFixed(1)}p)` : `Export Beats Solar (${expP.toFixed(1)}p > ${offP.toFixed(1)}p)`) : `Off-Peak Tariff ${offP.toFixed(1)}p/kWh`}</div>
        </div>`;

      return `
        ${this._renderEvViewSubbar(statusPillHtml, displayLockBtnHtml)}
        <div class="evis-root ${modeCls}">
          <div class="evis-strip">
            <div class="evis-strip-item"><span class="evis-dot" style="background:${ledColor}"></span>Vehicle: <strong>${escHtml(connected ? vehName : 'Disconnected')}</strong></div>
            ${vehSoc !== null ? `<div class="evis-strip-item"><span class="evis-dot" style="background:#38bdf8"></span>SoC: <strong>${vehSoc.toFixed(0)}% / ${targetSoc.toFixed(0)}%</strong></div>` : ''}
            <div class="evis-strip-item"><span class="evis-dot" style="background:${charging ? '#22c55e' : '#f59e0b'}"></span>Power: <strong>${evPowerKw.toFixed(2)} kW</strong> (${ampStr} · ${evPhases}P)</div>
            <div class="evis-strip-item"><span class="evis-dot" style="background:#a855f7"></span>Mode: <strong>${escHtml(evMode)}</strong></div>
          </div>

          <div class="evis-grid">
            <div class="evis-col evis-col-left">${boxVehicle}${boxCharger}</div>

            <div class="evis-stage">
              <div class="evis-stage-inner">
                <img class="evis-img-layer" src="${escHtml(EV_ASSET_URLS.base)}" alt="GridIQ 3D EV Charging Bay" decoding="async" />
                ${behindCableSvg}
                ${carProfile ? `<img class="evis-img-layer evis-car-layer" data-ev-model="${escHtml(carProfile.key)}" src="${escHtml(carProfile.asset)}" alt="${escHtml(carProfile.label)}" decoding="async" />` : ''}
                ${frontCableSvg}
                <div class="evis-onhw-hud">
                  <div class="evis-node evis-node-car" data-tab-jump="fleet">
                    <span class="evis-hn-lbl">${escHtml(connected ? vehName : 'Bay Empty')}</span>
                    <strong>${vehSoc !== null ? `${vehSoc.toFixed(0)}%` : (connected ? 'Plugged In' : 'Ready')}</strong>
                    <small>${escHtml(carProfile ? carProfile.label : 'Unplugged')}</small>
                  </div>
                  <div class="evis-node evis-node-wb">
                    <span class="evis-hn-lbl">Wallbox · ${evPhases}P</span>
                    <strong>${evPowerKw.toFixed(2)} kW</strong>
                    <small>${ampStr} · ${escHtml(evMode)}</small>
                  </div>
                </div>
              </div>
              <div class="evis-vignette" aria-hidden="true"></div>
            </div>

            <div class="evis-col evis-col-right">${boxSession}${boxSchedule}</div>
          </div>

          ${isStackedBoxed ? `<div class="evis-stacked-boxes">${boxVehicle}${boxCharger}${boxSession}${boxSchedule}</div>` : ''}

          <div class="brain-card" data-tab-jump="fleet">
            <div class="brain-icon">⚡</div>
            <div class="brain-text">
              <div class="brain-title">${escHtml(statusStr)}</div>
              <div class="brain-sub">${escHtml(attrs.reason || 'Awaiting next EV evaluation tick.')}</div>
            </div>
            <div class="brain-arrow">›</div>
          </div>

          ${this._kioskMode ? '' : timelineHtml}
        </div>
      `;
    }

    _renderLiveTab(attrs, evAutoOn) {
      const caps = this._getChargerCapabilities(attrs);
      const supportsDisp = Boolean(caps.supports_display_lock);
      const supportsCurrentMod = caps.supports_current_modulation !== false;
      const isAdvisory = attrs.ev_backend === 'advisory';

      const evPowerKw = attrs.ev_power_kw != null ? Number(attrs.ev_power_kw) : Math.max(0, this._readKw('ev_power'));
      const evPhases = this._getEvPhases(attrs);
      const wiringLbl = this._getWiringLabel(attrs);
      const statusStr = this._str('ev_status_sensor', attrs.charger_raw_status || 'Disconnected');
      const connected = Boolean(attrs.charger_connected);
      const charging = Boolean(attrs.charger_charging) || evPowerKw >= 0.35;

      const vehName = attrs.detected_vehicle_name || this._str('ev_detected_vehicle', 'Disconnected');
      const vehCtrl = attrs.detected_vehicle_control;
      const vehSocLive = attrs.vehicle_soc_pct != null ? Number(attrs.vehicle_soc_pct) : null;
      const vehSocCached = attrs.vehicle_cached_soc_pct != null ? Number(attrs.vehicle_cached_soc_pct) : null;
      const vehSocIsCached = vehSocLive === null && vehSocCached !== null;
      const vehSoc = vehSocLive !== null ? vehSocLive : vehSocCached;
      const targetSoc = Number(attrs.vehicle_target_soc_pct || 80);
      const targetAmps = Number(attrs.target_amps || 0);
      const actualLimitA = attrs.actual_current_limit_a != null ? Number(attrs.actual_current_limit_a) : null;

      const dispEnabled = this._isDisplayControlEnabled(attrs);

      const evMode = this._str('ev_mode', attrs.ev_mode || 'Auto');
      const boostAmps = Math.round(this._num('ev_boost_amps', 16));
      const boostKw = ((boostAmps * 230 * evPhases) / 1000).toFixed(1);

      const sessionKwh = Number(attrs.session_kwh || 0);
      const sessionSolarPct = Math.round(Number(attrs.session_solar_pct || 0));
      const sessionGridPct = sessionKwh > 0.05 ? Math.max(0, 100 - sessionSolarPct) : 0;
      const sessionCost = Number(attrs.session_cost_gbp != null ? attrs.session_cost_gbp : this._num('ev_session_cost', 0));

      const smartSlotUsed = Number(attrs.smart_slot_used_hours != null ? attrs.smart_slot_used_hours : (attrs.iog_used_hours != null ? attrs.iog_used_hours : this._num('ev_smart_slot_hours', 0)));
      const smartSlotCap = Number(attrs.smart_slot_cap_hours !== undefined ? attrs.smart_slot_cap_hours : (attrs.iog_cap_hours !== undefined ? attrs.iog_cap_hours : 6));
      const passiveMode = Boolean(attrs.smart_slot_passive_mode);
      const smartSlotActive = Boolean(attrs.smart_slot_active ?? attrs.iog_active);
      const expP = Number(attrs.current_export_rate_p || 0);
      const offP = Number(attrs.offpeak_buy_rate_p || 0);
      const solarProf = Boolean(attrs.solar_profitable);

      const statusPillCls = !evAutoOn
        ? 'pill-red'
        : (charging ? 'pill-green' : (connected ? 'pill-amber' : 'pill-cyan'));

      const ownerBadge = connected
        ? ((vehCtrl === 'supplier_smart' || vehCtrl === 'octopus_iog')
            ? `<span class="var-pill var-ahead">${passiveMode ? 'Supplier App' : 'Supplier Smart'}</span>`
            : (attrs.detection_pending
                ? '<span class="var-pill var-amber">Identifying…</span>'
                : '<span class="var-pill var-cyan">GridIQ Smart</span>'))
        : '<span class="var-pill var-neutral">Unplugged</span>';

      const inferredBadge = connected && attrs.detected_vehicle_inferred
        ? '<span class="var-pill var-neutral" data-tip="Identified as sole configured EV at home while plug sensor reported unknown.">Inferred</span>'
        : '';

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
            <span class="vm-label">${escHtml(t.label)}</span>
            ${isActive ? '<span class="vm-badge">ACTIVE</span>' : ''}
          </button>
        `;
      }).join('');

      const boostSliderHtml = (evMode === 'Boost Now' && supportsCurrentMod && !isAdvisory) ? `
        <div class="ev-boost-row">
          <div class="slider-top">
            <span class="ctrl-label">Boost Charge Rate <span style="opacity:0.65;font-weight:400">(Battery-First · No Forced Peak Grid Hold)</span></span>
            <span class="slider-val blue" data-fmt="${evPhases === 3 ? 'amps3p' : 'amps1p'}">${boostAmps} A · ${boostKw} kW</span>
          </div>
          <input type="range" min="6" max="32" step="1" value="${boostAmps}" data-slider="ev_boost_amps">
        </div>
      ` : '';

      const displayLockBtnHtml = supportsDisp ? `
        <button class="disp-lock-pill ${dispEnabled ? 'disp-unlocked' : 'disp-locked'}"
                data-toggle="ev_display_control"
                data-tip="Modbus Reg 5050: Click to ${dispEnabled ? 'lock' : 'unlock'} Victron EVCS touchscreen">
          ${dispEnabled ? '🔓 Unlocked' : '🔒 Locked'}
        </button>
      ` : '';

      const fourthTileLabel = smartSlotCap > 0
        ? `SMART SLOT (${smartSlotCap.toFixed(0)}H CAP)`
        : 'SUPPLIER SMART';
      const fourthTileVal = smartSlotCap > 0
        ? `${smartSlotUsed.toFixed(1)} / ${smartSlotCap.toFixed(0)} h`
        : (smartSlotActive ? 'Slot Active' : (passiveMode ? 'Armed (App)' : 'Unlimited'));
      const fourthTileCls = smartSlotCap > 0
        ? (smartSlotUsed >= smartSlotCap ? 'red' : 'purple')
        : (smartSlotActive ? 'green' : 'purple');

      const statusPillHtml = `<span class="status-pill ${statusPillCls}"><span class="pill-pulse"></span>${escHtml(statusStr)}</span>`;
      const modeCardHtml = !isAdvisory ? `
        <div class="vm-card">
          <div class="vm-header">
            <div>
              <div class="vm-title">EV Charge Mode &amp; Override</div>
              <div class="vm-sub">Active mode: <strong>${escHtml(evMode)}</strong> · ${evAutoOn ? 'GridIQ managing charger' : 'Manual control'}</div>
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
      ` : '';
      const timelineHtml = this._renderTimelineSvg(attrs);

      if (this._evViewMode === 'visual') {
        const visCtx = {
          attrs, evAutoOn, isAdvisory, evPowerKw, evPhases, wiringLbl, statusStr,
          connected, charging, vehName, ownerBadge, inferredBadge, vehSoc, vehSocIsCached, targetSoc,
          targetAmps, actualLimitA, evMode, sessionKwh, sessionSolarPct, sessionGridPct,
          sessionCost, fourthTileLabel, fourthTileVal, fourthTileCls, solarProf, expP, offP,
          statusPillHtml, displayLockBtnHtml, modeCardHtml, timelineHtml,
        };
        return this._isDualEvEnabled(attrs)
          ? this._renderTwinVisualLiveTab(visCtx)
          : this._renderVisualLiveTab(visCtx);
      }

      return `
        ${this._renderEvViewSubbar(statusPillHtml, displayLockBtnHtml)}
        <div class="live-layout">
          <div class="live-left">
            <div class="hero-card ${charging ? 'ev-hero-charging' : ''}">
              <div class="hero-top">
                <div>
                  <div class="hero-eyebrow">EV CHARGER · ${escHtml(wiringLbl.toUpperCase())} · ${evPhases}P</div>
                  <div class="ev-veh-title">
                    <span>${escHtml(vehName)}</span>
                    ${ownerBadge}
                    ${inferredBadge}
                  </div>
                  <div class="hero-soc ${charging ? 'green' : ''}">
                    ${vehSoc !== null
                      ? `${vehSocIsCached ? '~' : ''}${vehSoc.toFixed(0)}% <span class="hero-kwh">${vehSocIsCached ? '(asleep) ' : ''}${charging ? `· ${evPowerKw.toFixed(2)} kW` : `· Target ${targetSoc.toFixed(0)}%`}</span>`
                      : `${evPowerKw.toFixed(2)} <span class="hero-kwh">kW</span>`}
                  </div>
                </div>
                <div class="hero-pills">
                  <span class="status-pill ${statusPillCls}">
                    <span class="pill-pulse"></span>
                    ${escHtml(statusStr)}
                  </span>
                  ${displayLockBtnHtml}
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
                <div class="stat-label">${fourthTileLabel}</div>
                <div class="stat-val ${fourthTileCls}">${fourthTileVal}</div>
                <div class="stat-sub">${solarProf ? `Solar Beats Export (${expP.toFixed(1)}p ≤ ${offP.toFixed(1)}p)` : `Export Beats Solar (${expP.toFixed(1)}p > ${offP.toFixed(1)}p)`}</div>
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
            ${this._renderTimelineSvg(attrs)}
          </div>
        </div>
      `;
    }

    _buildReadyByDayChips(curMode, curDate) {
      const now = new Date();
      const fmtIso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      const d1 = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      const d2 = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 2);
      return [
        { mode: 'daily', date: '', label: 'Daily', active: curMode === 'daily' },
        { mode: 'date', date: fmtIso(d0), label: 'Today', active: curMode === 'date' && curDate === fmtIso(d0) },
        { mode: 'date', date: fmtIso(d1), label: d1.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric' }), active: curMode === 'date' && curDate === fmtIso(d1) },
        { mode: 'date', date: fmtIso(d2), label: d2.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric' }), active: curMode === 'date' && curDate === fmtIso(d2) },
        { mode: 'flexible', date: '', label: 'Flexible', active: curMode === 'flexible' },
      ];
    }

    _buildHalfHourTimeOptions(curTime) {
      const opts = [];
      for (let h = 0; h < 24; h += 1) {
        for (const m of [0, 30]) {
          const val = `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
          opts.push(`<option value="${val}" ${val === curTime ? 'selected' : ''}>${val}</option>`);
        }
      }
      return opts.join('');
    }

    _renderEvPlanControlsHtml(vid, pCfg, isNoSocOrGuest) {
      const mode = String((pCfg && pCfg.ready_by_mode) || (vid === 'guest' ? 'flexible' : 'daily'));
      const time = String((pCfg && pCfg.ready_by_time) || '07:00');
      const dateStr = String((pCfg && pCfg.ready_by_date) || '');
      const addKwh = Number((pCfg && pCfg.add_kwh) != null ? pCfg.add_kwh : (vid === 'guest' ? 20 : 25));
      const maxP = pCfg && pCfg.max_price_p != null ? Number(pCfg.max_price_p) : null;
      const strict = pCfg && pCfg.strict_max_price !== undefined ? Boolean(pCfg.strict_max_price) : true;
      const chips = this._buildReadyByDayChips(mode, dateStr);
      const resolvedLbl = mode === 'flexible'
        ? 'Flexible — cheap / off-peak slots only (never buys peak)'
        : (mode === 'date' && dateStr
            ? `One-shot deadline: ${dateStr} ${time} (auto-resets to Daily after)`
            : `Daily next ${time} target`);

      return `
        <div class="ev-plan-box" data-ev-plan-vid="${escHtml(vid)}">
          ${isNoSocOrGuest ? `
            <div class="ctrl-box no-mb" style="margin-bottom:8px;">
              <div class="slider-top">
                <span class="ctrl-label">${vid === 'guest' ? 'Guest Charge Goal' : 'Add Energy Goal (No SoC Sensor)'}</span>
                <span class="slider-val cyan">${addKwh > 0 ? `+${addKwh.toFixed(0)} kWh` : 'Cheap Slots (No Cap)'}</span>
              </div>
              <input type="range" min="0" max="100" step="5" value="${Math.round(addKwh)}" data-ev-plan-add-kwh="${escHtml(vid)}">
            </div>
          ` : ''}
          <div class="ev-plan-row">
            <span class="ctrl-label">Ready By</span>
            <div class="ev-day-chips">
              ${chips.map((c) => `<button type="button" class="ev-day-chip ${c.active ? 'active' : ''}" data-ev-plan-day="${escHtml(vid)}" data-mode="${c.mode}" data-date="${escHtml(c.date)}">${escHtml(c.label)}</button>`).join('')}
            </div>
          </div>
          ${mode !== 'flexible' ? `
            <div class="ev-plan-row" style="margin-top:6px;">
              <span class="ctrl-label">Departure Time</span>
              <select class="ctrl-select ev-mini-select" data-ev-plan-time="${escHtml(vid)}">${this._buildHalfHourTimeOptions(time)}</select>
            </div>
          ` : ''}
          <div class="ev-plan-row" style="margin-top:6px;">
            <span class="ctrl-label">Max Price Cap</span>
            <div style="display:flex;align-items:center;gap:6px;">
              <select class="ctrl-select ev-mini-select" data-ev-plan-maxp="${escHtml(vid)}">
                <option value="auto" ${maxP === null ? 'selected' : ''}>Auto (Off-Peak)</option>
                ${[0, 5, 7, 10, 12, 15, 20, 25, 30].map((v) => `<option value="${v}" ${maxP !== null && Math.abs(maxP - v) < 0.3 ? 'selected' : ''}>≤ ${v}p/kWh</option>`).join('')}
              </select>
              <button type="button" class="ev-day-chip ${strict ? 'active' : 'warn'}" data-ev-plan-strict="${escHtml(vid)}" data-strict="${strict ? '1' : '0'}" title="Toggle Strict Max Price (warn if short) vs Must Reach Target by Ready By">${strict ? 'Strict Price' : 'Must Reach Target'}</button>
            </div>
          </div>
          <div class="ev-plan-confirm">${escHtml(resolvedLbl)}</div>
        </div>
      `;
    }

    _getSelectedLearnVehicle(attrs) {
      const vehicles = Array.isArray(attrs && attrs.vehicles) ? attrs.vehicles : [];
      if (!vehicles.length) return null;
      if (this._evLearnVehId) {
        const picked = vehicles.find((v) => String(v.id) === String(this._evLearnVehId));
        if (picked) return picked;
      }
      if (attrs && attrs.detected_vehicle_id) {
        const active = vehicles.find((v) => String(v.id) === String(attrs.detected_vehicle_id));
        if (active) return active;
      }
      return vehicles[0];
    }

    _renderEv5x5SurfaceSvg(learn, view3d, innerOnly = false) {
      if (!learn || !Array.isArray(learn.grid_5x5)) return '';
      const grid = learn.grid_5x5;
      const counts = Array.isArray(learn.counts_5x5) ? learn.counts_5x5 : [];
      const tLabels = Array.isArray(learn.temp_labels) ? learn.temp_labels : ['<0°C', '0–5°C', '5–12°C', '12–22°C', '>22°C'];
      const sLabels = Array.isArray(learn.soc_labels) ? learn.soc_labels : ['0–20%', '20–70%', '70–85%', '85–95%', '95–100%'];
      const colorFor = (v) => {
        const pct = Math.max(0.35, Math.min(1.0, Number(v || 0.8)));
        if (pct >= 0.94) return '#00E676';
        if (pct >= 0.84) return '#26C6DA';
        if (pct >= 0.72) return '#FFB300';
        return '#FF7043';
      };

      if (!view3d) {
        const cellW = 70; const cellH = 30; const padL = 62; const padT = 24;
        const W = padL + (5 * cellW) + 12; const H = padT + (5 * cellH) + 16;
        const cells = [];
        for (let r = 0; r < 5; r += 1) {
          cells.push(`<text x="${padL - 6}" y="${padT + r * cellH + 19}" text-anchor="end" fill="rgba(255,255,255,0.72)" font-size="10" font-weight="600">${escHtml(tLabels[r])}</text>`);
          for (let c = 0; c < 5; c += 1) {
            const v = Number((grid[r] && grid[r][c]) || 0.8);
            const cnt = Number((counts[r] && counts[r][c]) || 0);
            const x = padL + c * cellW; const y = padT + r * cellH;
            cells.push(`
              <rect x="${x + 2}" y="${y + 2}" width="${cellW - 4}" height="${cellH - 4}" rx="5" fill="${colorFor(v)}" fill-opacity="${cnt > 0 ? '0.48' : '0.18'}" stroke="${colorFor(v)}" stroke-width="${cnt > 0 ? '1.3' : '0.7'}" stroke-dasharray="${cnt > 0 ? '' : '3,2'}">
                <title>Temp ${escHtml(tLabels[r])} · SoC ${escHtml(sLabels[c])}: ${Math.round(v * 100)}% acceptance (${cnt > 0 ? `${cnt} measured` : 'physics prior'})</title>
              </rect>
              <text x="${x + cellW / 2}" y="${y + 18}" text-anchor="middle" fill="#fff" font-size="10.5" font-weight="700" pointer-events="none">${Math.round(v * 100)}%${cnt > 0 ? '●' : ''}</text>
            `);
          }
        }
        const headers = sLabels.map((lbl, c) => `<text x="${padL + c * cellW + cellW / 2}" y="15" text-anchor="middle" fill="rgba(255,255,255,0.68)" font-size="9.5" font-weight="600">${escHtml(lbl)}</text>`).join('');
        return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-height:220px;display:block;">${headers}${cells.join('')}</svg>`;
      }

      // Interactive Drag-to-Orbit 3D Acceptance Surface (matching Energy Card 3D Sky Map)
      const W = 480; const H = 255; const cx = W * 0.50; const cy = H * 0.58; const scale = 138;
      const yaw = Number.isFinite(this._evLearnYaw) ? this._evLearnYaw : -0.68;
      const pitch = Number.isFinite(this._evLearnPitch) ? this._evLearnPitch : 0.56;
      const cosY = Math.cos(yaw); const sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch); const sinP = Math.sin(pitch);

      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.30;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return { px: cx + x1 * scale, py: cy - z2 * scale, depth: y2 };
      };

      const zNorm = (v) => Math.max(0.05, Math.min(1.0, (Number(v || 0.8) - 0.30) / 0.72)) * 0.68;

      const floorCorners = [
        project(-0.5, -0.5, 0),
        project(0.5, -0.5, 0),
        project(0.5, 0.5, 0),
        project(-0.5, 0.5, 0),
      ];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
      const zTop = project(-0.5, -0.5, 0.68);
      const zBot = floorCorners[0];
      const socLblPt = project(0.0, -0.68, 0);
      const tempLblPt = project(-0.70, 0.0, 0);
      const topLblPt = project(-0.56, -0.56, 0.74);

      const quads = [];
      for (let r = 0; r < 4; r += 1) {
        for (let c = 0; c < 4; c += 1) {
          const z00 = Number((grid[r] && grid[r][c]) || 0.8);
          const z01 = Number((grid[r] && grid[r][c + 1]) || 0.8);
          const z11 = Number((grid[r + 1] && grid[r + 1][c + 1]) || 0.8);
          const z10 = Number((grid[r + 1] && grid[r + 1][c]) || 0.8);
          const pts = [
            project(c / 4 - 0.5, r / 4 - 0.5, zNorm(z00)),
            project((c + 1) / 4 - 0.5, r / 4 - 0.5, zNorm(z01)),
            project((c + 1) / 4 - 0.5, (r + 1) / 4 - 0.5, zNorm(z11)),
            project(c / 4 - 0.5, (r + 1) / 4 - 0.5, zNorm(z10)),
          ];
          const avgDepth = (pts[0].depth + pts[1].depth + pts[2].depth + pts[3].depth) * 0.25;
          const avgV = (z00 + z01 + z11 + z10) * 0.25;
          const cntSum =
            Number((counts[r] && counts[r][c]) || 0)
            + Number((counts[r] && counts[r][c + 1]) || 0)
            + Number((counts[r + 1] && counts[r + 1][c + 1]) || 0)
            + Number((counts[r + 1] && counts[r + 1][c]) || 0);
          quads.push({
            pts,
            avgDepth,
            avgV,
            isObs: cntSum > 0,
            tip: `Temp ${tLabels[r]} · SoC ${sLabels[c]}: ${Math.round(avgV * 100)}% acceptance (${cntSum > 0 ? 'Measured' : 'Physics prior'})`,
          });
        }
      }
      quads.sort((a, b) => b.avgDepth - a.avgDepth);

      const quadsSvg = quads.map((q) => {
        const poly = q.pts.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
        const fill = colorFor(q.avgV);
        const stroke = q.isObs ? 'rgba(255,255,255,0.85)' : 'rgba(255,255,255,0.34)';
        const dash = q.isObs ? '' : ' stroke-dasharray="2.5 2"';
        return `<polygon points="${poly}" fill="${fill}" fill-opacity="${q.isObs ? '0.88' : '0.52'}" stroke="${stroke}" stroke-width="${q.isObs ? '1.15' : '0.78'}"${dash}><title>${escHtml(q.tip)}</title></polygon>`;
      }).join('');

      const svgInner = `
        <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
        <line x1="${zBot.px.toFixed(1)}" y1="${zBot.py.toFixed(1)}" x2="${zTop.px.toFixed(1)}" y2="${zTop.py.toFixed(1)}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="2 2" />
        ${quadsSvg}
        <text x="${topLblPt.px.toFixed(1)}" y="${topLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">100% Rate</text>
        <text x="${socLblPt.px.toFixed(1)}" y="${socLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">SoC (${escHtml(sLabels[0])} → ${escHtml(sLabels[4])})</text>
        <text x="${tempLblPt.px.toFixed(1)}" y="${tempLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">Temp (${escHtml(tLabels[0])} → ${escHtml(tLabels[4])})</text>
      `;
      if (innerOnly) return svgInner;

      return `
        <div class="ev-surf-wrap" data-ev-surf-drag>
          <svg viewBox="0 0 ${W} ${H}" class="ev-surf-svg" aria-label="3D EV Acceptance Surface">
            ${svgInner}
          </svg>
          <div class="ev-surf-caption">
            <span>Drag to orbit · ${Number(learn.measured_cells || 0)}/${Number(learn.total_cells || 25)} cells measured (Solid = Measured · Dashed = Prior)</span>
            <span>${escHtml(learn.vehicle_name || 'EV')}</span>
          </div>
        </div>
      `;
    }

    async _sendEvPlanUpdate(vehicleId, patch) {
      if (!this._hass) return;
      const msg = { type: 'gridiq/set_ev_charge_plan', vehicle_id: vehicleId, ...patch };
      if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
      try {
        await this._hass.callWS(msg);
        this._lastWatchedSig = '';
        this._render(true);
      } catch (_err) {
        // Ignore transient WS errors cleanly
      }
    }

    async _sendEvCalibrationAction(action, vehicleId) {
      if (!this._hass) return;
      const msg = { type: 'gridiq/ev_calibration', action, vehicle_id: vehicleId || 'ev1' };
      if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
      try {
        await this._hass.callWS(msg);
        this._lastWatchedSig = '';
        this._render(true);
      } catch (_err) {
        // Ignore transient WS errors cleanly
      }
    }

    _renderFleetTab(attrs, evAutoOn) {
      const caps = this._getChargerCapabilities(attrs);
      const supportsDisp = Boolean(caps.supports_display_lock);
      const supportsCurrentMod = caps.supports_current_modulation !== false;

      const evPhases = this._getEvPhases(attrs);
      const dispEnabled = this._isDisplayControlEnabled(attrs);
      const allowSmartSolar = this._isOn('ev_allow_smart_tariff_solar');
      const pauseForExport = this._isOn('ev_pause_supplier_for_export');
      const hasSmartSwitch = Boolean(this._resolveEntityId('smart_charge_switch') || this._resolveEntityId('ev_pause_supplier_for_export'));

      const boostAmps = Math.round(this._num('ev_boost_amps', 16));
      const boostKw = ((boostAmps * 230 * evPhases) / 1000).toFixed(1);
      const solarBuf = Math.round(this._num('ev_solar_buffer_soc', 90));

      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const hasAnyRefresh = vehicles.some((v) => v.has_refresh);
      const fleetCardsHtml = vehicles.length
        ? `<div class="ev-fleet-grid">${vehicles.map((v) => {
            const isSupplier = v.control === 'supplier_smart' || v.control === 'octopus_iog';
            const targetKey = (v.id && /^ev\d+$/i.test(String(v.id))) ? `${String(v.id).toLowerCase()}_target_soc` : 'ev1_target_soc';
            const targetSoc = Math.round(this._num(targetKey, Number(v.target_soc_pct || 80)));
            const liveSoc = v.soc_pct != null ? Number(v.soc_pct) : null;
            const cachedSoc = v.cached_soc_pct != null ? Number(v.cached_soc_pct) : null;
            const isCachedSoc = liveSoc === null && cachedSoc !== null;
            const soc = liveSoc !== null ? liveSoc : cachedSoc;
            const socTimeTxt = v.soc_updated_at ? String(v.soc_updated_at).slice(11, 16) : '';
            const socPillHtml = liveSoc !== null
              ? `<span class="var-pill var-neutral">${liveSoc.toFixed(0)}% SoC</span>`
              : (isCachedSoc
                  ? `<span class="var-pill var-neutral" style="opacity:0.78;border-style:dashed;" data-tip="Vehicle sensor is currently sleeping/unavailable; showing last known SoC recorded at ${escHtml(socTimeTxt || 'earlier')}. Live reading resumes when car wakes.">${cachedSoc.toFixed(0)}% SoC (asleep${socTimeTxt ? ` · ${escHtml(socTimeTxt)}` : ''})</span>`
                  : (v.has_soc_entity
                      ? `<span class="var-pill var-neutral" style="opacity:0.68;" data-tip="Configured SoC sensor is currently ${escHtml(v.raw_soc_state || 'unknown')} (vehicle likely asleep after HA restart).">SoC Asleep</span>`
                      : ''));
            const isActive = attrs.detected_vehicle_id === v.id;
            const plugLabel = v.plugged_in === true
              ? 'Plugged In'
              : (v.plugged_in === false
                  ? 'Unplugged'
                  : (v.raw_plug_state ? `State: ${v.raw_plug_state}` : 'Plug Unknown'));
            const plugBadge = v.stale_away_veto
              ? '<span class="var-pill var-amber" data-tip="Stale Plugged In state ignored because Location Tracker reports Away">Stale Plug Vetoed</span>'
              : `<span class="var-pill ${v.plugged_in === true ? 'var-ahead' : 'var-neutral'}">${escHtml(plugLabel)}</span>`;
            return `
              <div class="ev-veh-card ${isActive ? 'ev-veh-card-active' : ''}">
                <div class="ev-veh-card-head">
                  <div>
                    <div class="ctrl-title">${escHtml(v.name)}</div>
                    <div class="ctrl-sub">Max ${Number(v.max_amps || 32)}A (${(((Number(v.max_amps) || 32) * 230 * evPhases) / 1000).toFixed(1)} kW)${v.usable_kwh ? ` · ${Number(v.usable_kwh).toFixed(1)} kWh` : ''}</div>
                  </div>
                  <span class="var-pill ${isSupplier ? 'var-ahead' : 'var-cyan'}">${isSupplier ? 'Supplier Smart' : 'GridIQ Smart'}</span>
                </div>
                <div class="ev-veh-pills">
                  ${plugBadge}
                  ${v.home !== null && v.home !== undefined ? `<span class="var-pill ${v.home ? 'var-cyan' : 'var-amber'}">${v.home ? 'Home' : 'Away'}</span>` : ''}
                  ${socPillHtml}
                </div>
                ${soc !== null ? `
                  <div class="bar-track" style="margin:10px 0 8px 0">
                    <div class="bar-fill" style="width:${Math.max(0, Math.min(100, soc)).toFixed(1)}%;${isCachedSoc ? 'opacity:0.48;' : ''}"></div>
                    <div class="bar-marker" style="left:${Math.max(2, Math.min(98, targetSoc))}%"></div>
                  </div>
                ` : ''}
                ${v.has_soc_entity !== false ? `
                  <div class="ctrl-box no-mb" style="margin-top:8px">
                    <div class="slider-top">
                      <span class="ctrl-label">Target SoC</span>
                      <span class="slider-val amber" data-fmt="pct">${targetSoc}%</span>
                    </div>
                    <input type="range" min="20" max="100" step="5" value="${targetSoc}" data-slider="${targetKey}">
                  </div>
                ` : ''}
                ${isSupplier
                  ? '<div class="ev-plan-confirm" style="margin-top:8px;">Schedule managed by supplier app (synced to 48h battery plan).</div>'
                  : this._renderEvPlanControlsHtml(v.id, v.plan_config || {}, v.has_soc_entity === false)}
              </div>
            `;
          }).join('')}</div>`
        : `<div class="ctrl-box" style="opacity:0.75;font-size:12px">No vehicles mapped yet. Open <strong>Settings → Devices &amp; services → GridIQ → Configure → EV Charging &amp; Vehicles</strong> to map your cars.</div>`;

      const lastRefreshStr = attrs.last_vehicle_refresh
        ? ` · Last EV Poll: ${escHtml(String(attrs.last_vehicle_refresh).slice(11, 19))}`
        : '';

      const refreshTip = hasAnyRefresh
        ? 'Wake (if configured) and force fresh vehicle telemetry update from configured vehicle integrations'
        : 'Map Wake or Refresh buttons in GridIQ Configure → EV Charging & Vehicles to enable';

      return `
        <div class="sec-head">Connected Fleet Profiles</div>
        ${fleetCardsHtml}
        ${attrs.detected_vehicle_id === 'guest' ? `
          <div class="ev-veh-card" style="margin-top:10px;">
            <div class="ev-veh-card-head">
              <div>
                <div class="ctrl-title">Guest Vehicle Charge Plan</div>
                <div class="ctrl-sub">No battery size or SoC needed — schedules cheapest slots for your kWh goal</div>
              </div>
              <span class="var-pill var-amber">Guest</span>
            </div>
            ${this._renderEvPlanControlsHtml('guest', attrs.guest_plan_config || {}, true)}
          </div>
        ` : ''}
      `;
    }

    _renderLearningTab(attrs) {
      const caps = this._getChargerCapabilities(attrs);
      const supportsCurrentMod = caps.supports_current_modulation !== false;
      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const learnVeh = this._getSelectedLearnVehicle(attrs);
      const learn = learnVeh && learnVeh.learning ? learnVeh.learning : null;
      const cal = (attrs.ev_calibration && typeof attrs.ev_calibration === 'object') ? attrs.ev_calibration : { state: 'idle' };
      const calRunning = ['armed', 'warmup', 'step_high', 'step_mid', 'step_low'].includes(String(cal.state || 'idle'));
      const view3d = this._evLearnView3d !== false;
      if (!learn) {
        return `<div class="ev-setup-empty">Map at least one EV vehicle profile in <strong>Configure → EV Charging &amp; Vehicles</strong> to unlock passive 5×5 Temp × SoC efficiency learning and multi-power calibration.</div>`;
      }
      const learnSummary = `${Number(learn.usable_kwh).toFixed(1)} kWh · Eff ${Number(learn.ref_eff_pct).toFixed(0)}% · Awake ${Number(learn.p_awake_kw).toFixed(2)} kW (${learn.sessions_learned} sess)`;
      const vehTabsHtml = vehicles.length > 1
        ? `<div class="ev-day-chips" style="margin-bottom:8px;">${vehicles.map((vv) => `<button type="button" class="ev-day-chip ${String(vv.id) === String(learnVeh.id) ? 'active' : ''}" data-ev-learn-veh="${escHtml(vv.id)}">${escHtml(vv.name)}${vv.usable_kwh ? ` (${Number(vv.usable_kwh).toFixed(0)} kWh)` : ''}</button>`).join('')}</div>`
        : '';
      return `
        <div class="vm-card">
          <div class="vm-header" style="margin-bottom:8px;">
            <div>
              <div class="vm-title">EV Learning &amp; Multi-Power Calibration (${escHtml(learnVeh.name)})</div>
              <div class="vm-sub">${escHtml(learnSummary)}</div>
            </div>
            <span class="var-pill ${learn.calibrated ? 'var-green' : 'var-neutral'}">${learn.calibrated ? 'Calibrated' : `${learn.measured_cells}/${learn.total_cells} cells`}</span>
          </div>
          ${vehTabsHtml}
          <div class="ev-plan-row" style="margin-bottom:8px;">
            <span class="ctrl-sub">5×5 Temp × SoC Acceptance (${learn.measured_cells}/${learn.total_cells} measured · dashed = prior)</span>
            <div style="display:flex;gap:4px;">
              <button type="button" class="ev-day-chip ${view3d ? 'active' : ''}" data-ev-learn-view="3d">3D Surface</button>
              <button type="button" class="ev-day-chip ${!view3d ? 'active' : ''}" data-ev-learn-view="2d">2D Grid</button>
              ${view3d ? '<button type="button" class="ev-day-chip" data-ev-surf-reset title="Reset 3D camera angle">↺</button>' : ''}
            </div>
          </div>
          ${this._renderEv5x5SurfaceSvg(learn, view3d)}
          <div class="ev-eff-pills">
            ${(learn.eff_curve || []).map((pt) => `<span class="var-pill var-neutral">${pt.amps}A (${pt.kw} kW): <strong>${pt.eff_pct}%</strong></span>`).join('')}
            <span class="var-pill var-cyan">K_pack ${Number(learn.k_pack_kwh).toFixed(1)} kWh</span>
            <span class="var-pill var-cyan">Awake ${Number(learn.p_awake_kw).toFixed(2)} kW</span>
          </div>
          ${cal.message ? `<div class="ev-plan-confirm" style="margin-top:8px;">${escHtml(cal.message)}</div>` : ''}
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;">
            ${!calRunning && supportsCurrentMod && learnVeh.has_soc_entity !== false ? `
              <button type="button" class="ev-day-chip active" data-ev-cal-act="arm" data-vid="${escHtml(learnVeh.id)}">Arm Off-Peak Calibration (High→Mid→Low)</button>
              <button type="button" class="ev-day-chip" data-ev-cal-act="run_now" data-vid="${escHtml(learnVeh.id)}">Run Calibration Now</button>
            ` : ''}
            ${calRunning ? `<button type="button" class="ev-day-chip" style="border-color:rgba(239,68,68,0.5);color:#fca5a5;" data-ev-cal-act="cancel">Cancel Calibration</button>` : ''}
            ${learn.sessions_learned > 0 ? `<button type="button" class="ev-day-chip" data-ev-cal-act="reset" data-vid="${escHtml(learnVeh.id)}">Reset Learned</button>` : ''}
          </div>
        </div>
      `;
    }

    _renderSettingsTab(attrs, evAutoOn) {
      const caps = this._getChargerCapabilities(attrs);
      const supportsDisp = Boolean(caps.supports_display_lock);
      const supportsCurrentMod = caps.supports_current_modulation !== false;
      const isAdvisory = attrs.ev_backend === 'advisory';
      const evPhases = this._getEvPhases(attrs);
      const dispEnabled = this._isDisplayControlEnabled(attrs);
      const allowSmartSolar = this._isOn('ev_allow_smart_tariff_solar');
      const pauseForExport = this._isOn('ev_pause_supplier_for_export');
      const hasSmartSwitch = Boolean(this._resolveEntityId('smart_charge_switch') || this._resolveEntityId('ev_pause_supplier_for_export'));
      const evMode = this._str('ev_mode', attrs.ev_mode || 'Auto');
      const boostAmps = Math.round(this._num('ev_boost_amps', 16));
      const boostKw = ((boostAmps * 230 * evPhases) / 1000).toFixed(1);
      const solarBuf = Math.round(this._num('ev_solar_buffer_soc', 90));
      const vehOverrideSt = this._st('ev_vehicle_override');
      const vehOptions = (vehOverrideSt && vehOverrideSt.attributes && Array.isArray(vehOverrideSt.attributes.options) && vehOverrideSt.attributes.options.length)
        ? vehOverrideSt.attributes.options
        : ['Auto-Detect', ...(Array.isArray(attrs.vehicles) ? attrs.vehicles.map((v) => v.name) : []), 'Guest'];
      const curOverride = this._str('ev_vehicle_override', 'Auto-Detect');
      const evMeta = (this._wsMeta && this._wsMeta.ev_meta) || {};
      const dualEv = this._isDualEvEnabled(attrs);
      const bay1Name = attrs.charger1_name || evMeta.charger1_name || 'Wallbox 01';
      const bay2Name = (attrs.bay2 && attrs.bay2.name) || evMeta.charger2_name || 'Wallbox 02';

      const buildModeGrid = (selectKey, activeVal) => EV_MODE_TILES.map((m) => {
        const isActive = activeVal === m.opt;
        return `
          <button type="button" class="vm-tile ${isActive ? `vm-active ${m.cls}` : ''}" data-select-btn="${selectKey}" data-opt="${escHtml(m.opt)}" data-tip="${escHtml(m.tip)}">
            <div class="vm-icon">${m.svg}</div>
            <div class="vm-label">${escHtml(m.label)}</div>
            ${isActive ? '<div class="vm-badge">ACTIVE</div>' : ''}
          </button>`;
      }).join('');

      const bay1OverrideHtml = !isAdvisory ? `
        <div class="vm-card" style="margin-bottom:10px;">
          <div class="vm-header">
            <div>
              <div class="vm-title">${dualEv ? `${escHtml(bay1Name)} — ` : ''}EV Charge Mode &amp; Override</div>
              <div class="vm-sub">Active mode: <strong>${escHtml(evMode)}</strong> · ${evPhases}P · ${escHtml(this._getWiringLabel(attrs))}</div>
            </div>
            <div class="ev-veh-override-wrap">
              <select class="ctrl-select ev-mini-select" data-select="ev_vehicle_override" aria-label="Wallbox 01 Vehicle Override">
                ${vehOptions.map((o) => `<option value="${escHtml(o)}" ${o === curOverride ? 'selected' : ''}>${escHtml(o)}</option>`).join('')}
              </select>
            </div>
          </div>
          <div class="vm-grid">${buildModeGrid('ev_mode', evMode)}</div>
          ${evMode === 'Boost Now' && supportsCurrentMod ? `
            <div class="ctrl-box no-mb" style="margin-top:10px;">
              <div class="slider-top"><span class="ctrl-label">Boost Charge Current</span><span class="slider-val blue" data-fmt="${evPhases === 3 ? 'amps3p' : 'amps1p'}">${boostAmps} A · ${boostKw} kW</span></div>
              <input type="range" min="6" max="32" step="1" value="${boostAmps}" data-slider="ev_boost_amps">
            </div>
          ` : ''}
        </div>
      ` : '';

      let bay2OverrideHtml = '';
      if (dualEv) {
        const bay2 = (attrs && attrs.bay2) || {};
        const ev2Mode = this._str('ev2_mode', bay2.mode || 'Auto');
        const ev2Ovr = this._str('ev2_vehicle_override', 'Auto-Detect');
        const b2Ph = Number(bay2.phases || (evMeta.charger2_phase_mode === 'three_phase' ? 3 : 1));
        const boost2A = Math.round(this._num('ev2_boost_amps', 16));
        const boost2Kw = ((boost2A * 230 * b2Ph) / 1000).toFixed(1);
        const prioCur = this._str('ev_dual_priority', bay2.priority_mode || 'Deadline First');
        const prioOpts = ['Deadline First', 'Wallbox 01 First', 'Wallbox 02 First', 'Balanced Split'];
        bay2OverrideHtml = `
          <div class="vm-card" style="margin-bottom:10px;border-left:3px solid #22c55e;">
            <div class="vm-header">
              <div>
                <div class="vm-title">${escHtml(bay2Name)} — Charge Mode &amp; Override</div>
                <div class="vm-sub">Active mode: <strong>${escHtml(ev2Mode)}</strong> · ${escHtml(bay2.phase_label || `${b2Ph}P`)} · ${escHtml(bay2.wiring_label || 'AC-Out')}</div>
              </div>
              <div class="ev-veh-override-wrap">
                <select class="ctrl-select ev-mini-select" data-select="ev2_vehicle_override" aria-label="Wallbox 02 Vehicle Override">
                  ${vehOptions.map((o) => `<option value="${escHtml(o)}" ${o === ev2Ovr ? 'selected' : ''}>${escHtml(o)}</option>`).join('')}
                </select>
              </div>
            </div>
            <div class="vm-grid">${buildModeGrid('ev2_mode', ev2Mode)}</div>
            ${ev2Mode === 'Boost Now' ? `
              <div class="ctrl-box no-mb" style="margin-top:10px;">
                <div class="slider-top"><span class="ctrl-label">${escHtml(bay2Name)} Boost Current</span><span class="slider-val blue" data-fmt="${b2Ph === 3 ? 'amps3p' : 'amps1p'}">${boost2A} A · ${boost2Kw} kW</span></div>
                <input type="range" min="6" max="32" step="1" value="${boost2A}" data-slider="ev2_boost_amps">
              </div>
            ` : ''}
            <div class="ctrl-box no-mb" style="margin-top:10px;">
              <label class="ctrl-label">Dual-Wallbox Priority &amp; PhaseAssist Split</label>
              <select class="ctrl-select" data-select="ev_dual_priority">
                ${prioOpts.map((o) => `<option value="${escHtml(o)}" ${o === prioCur ? 'selected' : ''}>${escHtml(o)}</option>`).join('')}
              </select>
            </div>
          </div>
        `;
      }

      const vehicles = Array.isArray(attrs.vehicles) ? attrs.vehicles : [];
      const hasAnyRefresh = vehicles.some((v) => v.has_refresh);
      const lastRefreshStr = attrs.last_vehicle_refresh ? ` · Last wake ${String(attrs.last_vehicle_refresh).slice(11, 19)}` : '';
      const pa = this._getPhaseAssistSummary(attrs);
      const limitsOpen = Boolean(this._evAcc && this._evAcc.limits);
      const limitsSummary = [
        supportsCurrentMod ? `Boost ${boostAmps}A` : null,
        `Buffer ${solarBuf}%`,
        pa.shortPill,
      ].filter(Boolean).join(' · ');
      const limitsCls = pa.throttled ? 'warn' : (pa.paArmed ? 'ok' : '');
      const cm = this._evCommData || (this._wsMeta && this._wsMeta.commissioning) || null;
      const evCard = cm && cm.scorecards ? cm.scorecards.ev_charger : null;
      const sess = cm && cm.session && cm.session.domain === 'ev_charger' ? cm.session : null;
      const isCommLive = Boolean(sess && ['running', 'awaiting_confirm', 'halted_on_fail'].includes(sess.state));
      const actionsOpen = Boolean((this._evAcc && this._evAcc.actions) || isCommLive || this._evCommBusy);
      const actionsSummary = isCommLive || this._evCommBusy
        ? 'Test Running…'
        : (evCard ? (evCard.drift_detected ? `⚠ ${evCard.drift_note}` : `${evCard.overall === 'verified' ? '✓' : '✕'} ${evCard.badge}`) : 'Ready · Untested');
      const actionsCls = (evCard && evCard.drift_detected) || (evCard && evCard.overall !== 'verified' && !isCommLive) ? 'warn' : (evCard && evCard.overall === 'verified' ? 'ok' : '');

      return `
        ${bay1OverrideHtml}
        ${bay2OverrideHtml}

        <div class="sec-head">Master EV Controls &amp; Security</div>
        <div class="ctrl-grid-3" style="margin-bottom:12px;">
          <div class="toggle-card ${evAutoOn ? 'on-green' : 'on-red'}" role="switch" aria-checked="${evAutoOn}" data-toggle="ev_automation_enable">
            <div>
              <div class="ctrl-title">EV Automation</div>
              <div class="ctrl-sub">${evAutoOn ? 'GridIQ actively managing charger' : 'OFF — Manual charger app/display control'}</div>
            </div>
            <div class="switch ${evAutoOn ? 'checked' : ''}"></div>
          </div>

          ${supportsDisp ? `
            <div class="toggle-card ${dispEnabled ? 'on-amber' : 'on-green'}" role="switch" aria-checked="${dispEnabled}" data-toggle="ev_display_control">
              <div>
                <div class="ctrl-title">EVCS Display Control (Reg 5050)</div>
                <div class="ctrl-sub">${dispEnabled ? 'Unlocked — touchscreen active' : 'Locked — prevents unauthorized charging'}</div>
              </div>
              <div class="switch ${dispEnabled ? 'checked' : ''}"></div>
            </div>
          ` : ''}

          <div class="toggle-card ${allowSmartSolar ? 'on-green' : ''}" role="switch" aria-checked="${allowSmartSolar}" data-toggle="ev_allow_smart_tariff_solar">
            <div>
              <div class="ctrl-title">Solar Excess on Smart-Tariff Car</div>
              <div class="ctrl-sub">Auto-pauses supplier smart charge switch during profitable solar</div>
            </div>
            <div class="switch ${allowSmartSolar ? 'checked' : ''}"></div>
          </div>

          ${hasSmartSwitch ? `
            <div class="toggle-card ${pauseForExport ? 'on-amber' : ''}" role="switch" aria-checked="${pauseForExport}" data-toggle="ev_pause_supplier_for_export" data-tip="Optional (off by default): pauses your Octopus / EDF Smart Charge switch during sunny daytime surplus when exporting direct solar beats overnight off-peak by your Minimum Profit Margin. Works in Monitor-Only mode too — test your charger once manually first to confirm it pauses instead of peak-charging.">
              <div>
                <div class="ctrl-title">Pause Supplier Charge for High Export <small style="opacity:0.75;font-weight:600;">(Optional)</small></div>
                <div class="ctrl-sub">Opt-in: pauses Octopus / EDF Smart Charge during surplus solar when export beats off-peak by your profit margin (test charger manually first)</div>
              </div>
              <div class="switch ${pauseForExport ? 'checked' : ''}"></div>
            </div>
          ` : ''}
        </div>

        <div class="ev-acc ${limitsOpen ? 'open' : ''}">
          <button type="button" class="ev-acc-head" data-ev-acc="limits" aria-expanded="${limitsOpen ? 'true' : 'false'}">
            <div class="ev-acc-left">
              <span class="ev-acc-title">Charging Limits &amp; Settings</span>
              <span class="ev-acc-summary ${limitsCls}">${escHtml(limitsSummary)}</span>
            </div>
            <span class="ev-acc-chev">${limitsOpen ? '▴' : '▾'}</span>
          </button>
          ${limitsOpen ? `
            <div class="ev-acc-body">
              <div class="sliders-grid-3">
                ${supportsCurrentMod ? `
                  <div class="ctrl-box">
                    <div class="slider-top">
                      <span class="ctrl-label">Boost Charge Current</span>
                      <span class="slider-val blue" data-fmt="${evPhases === 3 ? 'amps3p' : 'amps1p'}">${boostAmps} A · ${boostKw} kW</span>
                    </div>
                    <input type="range" min="6" max="32" step="1" value="${boostAmps}" data-slider="ev_boost_amps">
                  </div>
                ` : ''}
                <div class="ctrl-box">
                  <div class="slider-top">
                    <span class="ctrl-label">Solar House Battery Buffer</span>
                    <span class="slider-val amber" data-fmt="pct">${solarBuf}%</span>
                  </div>
                  <input type="range" min="50" max="100" step="5" value="${solarBuf}" data-slider="ev_solar_buffer_soc">
                </div>
              </div>
              <div style="margin-top:8px;font-size:11px;color:var(--giq-text-mid);line-height:1.4;">${escHtml(pa.detail)}</div>
            </div>
          ` : ''}
        </div>

        <div class="ev-acc ${actionsOpen ? 'open' : ''}">
          <button type="button" class="ev-acc-head" data-ev-acc="actions" aria-expanded="${actionsOpen ? 'true' : 'false'}">
            <div class="ev-acc-left">
              <span class="ev-acc-title">Actions &amp; Commissioning Scorecard</span>
              <span class="ev-acc-summary ${actionsCls}">${escHtml(actionsSummary)}</span>
            </div>
            <span class="ev-acc-chev">${actionsOpen ? '▴' : '▾'}</span>
          </button>
          ${actionsOpen ? `
            <div class="ev-acc-body">
              <div class="actions-grid" style="margin-bottom:${(evCard || isCommLive || this._evCommMsg) ? '10px' : '0'};">
                ${hasAnyRefresh ? `
                  <button class="act-btn" data-btn-key="btn_refresh_ev_vehicles" data-svc="gridiq.refresh_ev_vehicles" data-label="Wake &amp; Refresh EVs">
                    <span class="act-icon"><svg viewBox="0 0 24 24"><path d="M17.65 6.35A7.958 7.958 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg></span>
                    <span class="act-lbl">Wake &amp; Refresh EVs</span>
                  </button>
                ` : ''}
                <button class="act-btn" data-btn-key="btn_evaluate_ev" data-svc="gridiq.evaluate_ev_charging" data-label="Evaluate EV Now">
                  <span class="act-icon"><svg viewBox="0 0 24 24"><path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg></span>
                  <span class="act-lbl">Evaluate EV Now</span>
                </button>
                <button class="act-btn" data-ev-comm-start ${this._evCommBusy ? 'disabled' : ''}>
                  <span class="act-icon"><svg viewBox="0 0 24 24"><path d="M12 6v3l4-4-4-4v3c-4.42 0-8 3.58-8 8 0 1.57.46 3.03 1.24 4.26L6.7 14.8c-.45-.83-.7-1.79-.7-2.8 0-3.31 2.69-6 6-6zm6.76 1.74L17.3 9.2c.44.84.7 1.79.7 2.8 0 3.31-2.69 6-6 6v-3l-4 4 4 4v-3c4.42 0 8-3.58 8-8 0-1.57-.46-3.03-1.24-4.26z"/></svg></span>
                  <span class="act-lbl">${this._evCommBusy ? 'Testing…' : 'Test EV Charger'}</span>
                </button>
              </div>
              ${this._renderEvCommissioningBox()}
              ${!evCard && !isCommLive && !this._evCommMsg ? '<div style="display:flex;justify-content:flex-end;margin-top:8px;"><a href="https://github.com/CTRDevelopments/gridiq/blob/main/docs/HARDWARE_GUIDE.md#3-ev-charger--vehicle-quirks" target="_blank" rel="noopener noreferrer" style="font-size:11px;font-weight:600;color:var(--giq-teal-txt);text-decoration:none;">📖 Charger Setup &amp; Quirks Guide ↗</a></div>' : ''}
            </div>
          ` : ''}
        </div>

        ${this._renderAdapterLogDrawer('ev')}

        <div class="diag-strip">
          <span>Backend: <strong>${escHtml(attrs.ev_backend || 'victron_gx')}</strong> · Wiring: <strong>${escHtml(this._getWiringLabel(attrs))}</strong> · Supply: <strong>${evPhases}-Phase</strong>${dualEv ? ` · Bay 2: <strong>${escHtml(bay2Name)}</strong>` : ''}</span>
          <span>Updated: ${attrs.last_updated ? escHtml(String(attrs.last_updated).slice(11, 19)) : '—'}${lastRefreshStr}</span>
        </div>
      `;
    }

    _evStyles() {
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
          container-name: gridiq-ev-card;
        }
        .header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          flex-wrap: nowrap;
          min-height: 34px;
          margin-bottom: 8px;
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
        #ev-body,
        .live-layout,
        .live-left,
        .live-right,
        .hero-card,
        .stats-grid,
        .stat-tile,
        .brain-card,
        .brain-text,
        .vm-card,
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
        .live-layout {
          grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
        }
        .stats-grid {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .hero-top,
        .hero-pills,
        .hero-footer,
        .chart-header,
        .chart-title-wrap,
        .chart-legend,
        .diag-strip {
          flex-wrap: wrap;
        }
        .brain-title,
        .brain-sub,
        .alert-title,
        .alert-sub,
        .stat-sub {
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .traj-svg {
          display: block;
          width: 100%;
          max-width: 100%;
          height: auto;
        }
        @container gridiq-ev-card (max-width: 780px) {
          .live-layout {
            grid-template-columns: minmax(0, 1fr);
          }
          .ctrl-grid-3,
          .sliders-grid-3 {
            grid-template-columns: repeat(2, minmax(0, 1fr));
          }
        }
        @container gridiq-ev-card (max-width: 520px) {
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
        @container gridiq-ev-card (max-width: 360px) {
          .stats-grid {
            grid-template-columns: minmax(0, 1fr);
          }
        }
        .ev-hero-charging {
          border-color: rgba(0, 230, 118, 0.55);
          box-shadow: 0 0 22px rgba(0, 230, 118, 0.14);
        }
        .ev-veh-title {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          font-size: 16px;
          font-weight: 700;
          margin-top: 4px;
        }
        .disp-lock-pill {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          padding: 4px 10px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 700;
          cursor: pointer;
          border: 1px solid var(--giq-surf-3);
          transition: all 0.2s ease;
        }
        .disp-locked {
          background: rgba(0, 200, 83, 0.16);
          color: var(--giq-green-txt);
          border-color: rgba(0, 200, 83, 0.45);
        }
        .disp-unlocked {
          background: rgba(255, 179, 0, 0.16);
          color: var(--giq-amber-txt);
          border-color: rgba(255, 179, 0, 0.5);
        }
        .ev-veh-override-wrap { min-width: 130px; max-width: 100%; }
        .ev-mini-select { padding: 5px 8px; font-size: 12px; }
        .ev-boost-row {
          margin-top: 12px;
          padding: 10px 12px;
          border-radius: 10px;
          background: rgba(33, 150, 243, 0.09);
          border: 1px solid rgba(66, 165, 245, 0.42);
        }
        .ev-slot-chips {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
          margin-top: 6px;
        }
        .ev-slot-chip {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          padding: 3px 8px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 600;
          background: rgba(0, 230, 118, 0.12);
          border: 1px solid rgba(0, 230, 118, 0.35);
          color: var(--giq-green-txt);
          font-variant-numeric: tabular-nums;
        }
        .ev-slot-chip small { opacity: 0.72; font-size: 9.5px; }
        .ev-slot-dot {
          width: 6px;
          height: 6px;
          border-radius: 50%;
          background: #00E676;
        }
        .ev-slot-empty {
          font-size: 11px;
          opacity: 0.6;
          margin-top: 5px;
        }
        .phase-list {
          display: flex;
          flex-direction: column;
          gap: 7px;
          padding-bottom: 4px;
        }
        .phase-row {
          display: grid;
          grid-template-columns: 24px minmax(0, 1fr) 78px;
          align-items: center;
          gap: 8px;
          font-size: 11.5px;
        }
        .phase-lbl { font-weight: 700; opacity: 0.7; }
        .phase-track {
          display: flex;
          height: 8px;
          border-radius: 999px;
          overflow: hidden;
          background: var(--giq-surf-2);
        }
        .phase-seg-house { background: #42A5F5; transition: width 0.4s ease; }
        .phase-seg-ev { background: #00E676; transition: width 0.4s ease; }
        .phase-val { text-align: right; font-weight: 600; opacity: 0.85; }
        .ev-fleet-grid {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
          gap: 10px;
          margin-bottom: 10px;
        }
        .ev-plan-strip { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-top:8px; padding:7px 10px; border-radius:9px; background:rgba(38,198,218,0.10); border:1px solid rgba(38,198,218,0.28); font-size:11.5px; color:#e2e8f0; }
        .ev-plan-strip.live { background:rgba(0,230,118,0.12); border-color:rgba(0,230,118,0.35); }
        .ev-plan-strip.warn { background:rgba(255,179,0,0.12); border-color:rgba(255,179,0,0.38); }
        .ev-plan-badge { font-size:9.5px; font-weight:800; letter-spacing:0.5px; padding:2px 6px; border-radius:5px; background:rgba(38,198,218,0.22); color:#80deea; }
        .ev-plan-box { margin-top:10px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.08); }
        .ev-plan-row { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }
        .ev-day-chips { display:flex; align-items:center; gap:4px; flex-wrap:wrap; }
        .ev-day-chip { background:rgba(255,255,255,0.06); color:#cbd5e1; border:1px solid rgba(255,255,255,0.14); border-radius:7px; padding:4px 8px; font-size:11px; font-weight:600; cursor:pointer; }
        .ev-day-chip.active { background:rgba(38,198,218,0.22); color:#80deea; border-color:rgba(38,198,218,0.55); }
        .ev-day-chip.warn { background:rgba(255,179,0,0.18); color:#ffd54f; border-color:rgba(255,179,0,0.50); }
        .ev-plan-confirm { font-size:11px; color:rgba(255,255,255,0.62); margin-top:5px; }
        .ev-eff-pills { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
        .ev-surf-wrap { position:relative; border-radius:10px; background:rgba(255,255,255,0.025); border:1px solid rgba(255,255,255,0.08); padding:6px 8px 8px 8px; cursor:grab; touch-action:none; user-select:none; }
        .ev-surf-wrap:active { cursor:grabbing; }
        .ev-surf-svg { width:100%; max-height:260px; display:block; overflow:visible; }
        .ev-surf-caption { display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-top:4px; font-size:10.5px; color:rgba(255,255,255,0.58); }
        .ev-veh-card {
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          border-radius: 13px;
          padding: 12px 14px;
          min-width: 0;
        }
        .ev-veh-card-active {
          border-color: rgba(0, 230, 118, 0.5);
          background: rgba(0, 230, 118, 0.04);
        }
        .ev-veh-card-head {
          display: flex;
          justify-content: space-between;
          align-items: flex-start;
          gap: 8px;
          margin-bottom: 8px;
          flex-wrap: wrap;
        }
        .ev-veh-pills {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
        }
        .ev-acc {
          margin-top: 10px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          border-radius: 13px;
          overflow: hidden;
        }
        .ev-acc-head {
          width: 100%;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding: 11px 13px;
          background: transparent;
          border: none;
          color: inherit;
          cursor: pointer;
          text-align: left;
          font-family: inherit;
        }
        .ev-acc-head:hover { background: var(--giq-surf-1); }
        .ev-acc-left {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 8px;
          min-width: 0;
        }
        .ev-acc-title {
          font-size: 12px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.65px;
          color: var(--giq-text-hi);
        }
        .ev-acc-summary {
          font-size: 11px;
          font-weight: 600;
          padding: 2px 8px;
          border-radius: 999px;
          background: var(--giq-surf-2);
          border: 1px solid var(--giq-surf-3);
          color: var(--giq-text-mid);
          line-height: 1.35;
        }
        .ev-acc-summary.warn {
          background: rgba(255, 179, 0, 0.16);
          border-color: rgba(255, 179, 0, 0.42);
          color: var(--giq-amber-txt);
        }
        .ev-acc-summary.ok {
          background: rgba(0, 230, 118, 0.12);
          border-color: rgba(0, 230, 118, 0.32);
          color: var(--giq-green-txt);
        }
        .ev-acc-chev {
          font-size: 12px;
          color: var(--giq-text-lo);
          flex-shrink: 0;
        }
        .ev-acc-body {
          padding: 11px 12px 12px;
          border-top: 1px solid var(--giq-surf-2);
        }
        .ev-setup-empty {
          padding: 20px;
          border-radius: 12px;
          background: var(--giq-surf-1);
          border: 1px dashed var(--giq-surf-3);
          font-size: 13px;
          line-height: 1.5;
          opacity: 0.85;
        }
        /* 3D Isometric EV Visual View (v0.8.0-beta.58) */
        .evis-subbar { display:flex; justify-content:space-between; align-items:center; gap:7px; margin:0 0 10px; min-height:30px; flex-wrap:nowrap; }
        .evis-subbar-left { display:inline-flex; align-items:center; gap:6px; flex-wrap:nowrap; min-width:0; flex:1 1 auto; overflow:hidden; }
        .evis-subbar-right { display:inline-flex; align-items:center; gap:7px; flex-wrap:nowrap; flex-shrink:0; margin-left:auto; }
        .evis-subbar .status-pill { padding:4px 10px; border-radius:999px; font-size:11px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; min-width:0; flex:0 1 auto; }
        .evis-subbar .disp-lock-pill { padding:4px 9px; border-radius:999px; font-size:11px; font-weight:700; white-space:nowrap; flex-shrink:0; }
        .evis-sub-btn { padding:5px 11px; border-radius:999px; border:1px solid var(--giq-bdr-1); background:var(--giq-surf-2); color:var(--giq-text-hi); font-size:11.5px; font-weight:700; cursor:pointer; font-family:inherit; white-space:nowrap; }
        .evis-sub-btn:hover { background:var(--giq-surf-3); }
        .evis-sub-seg { border-radius:999px; }
        .evis-sub-seg .seg-btn { border-radius:999px; }
        .card.evis-kiosk { padding:10px; height:100%; box-sizing:border-box; }
        .card.evis-kiosk .header, .card.evis-kiosk .evis-subbar, .card.evis-kiosk .brain-card, .card.evis-kiosk .alerts-stack, .card.evis-kiosk .alert { display:none !important; }
        .evis-root { display:flex; flex-direction:column; gap:10px; }
        .evis-strip { display:flex; flex-wrap:wrap; gap:8px 16px; padding:8px 12px; border-radius:12px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); font-size:12px; color:var(--giq-text-mid); }
        .evis-strip strong { color:var(--giq-ink); }
        .evis-strip-item { display:inline-flex; align-items:center; gap:6px; }
        .evis-dot { width:7px; height:7px; border-radius:50%; display:inline-block; flex-shrink:0; }
        .evis-grid { display:grid; grid-template-columns:230px minmax(0,1fr) 230px; gap:10px; align-items:center; }
        .evis-mode-onhw .evis-grid, .evis-mode-stacked .evis-grid { grid-template-columns:minmax(0,1fr); }
        .evis-mode-onhw .evis-col, .evis-mode-stacked .evis-col { display:none; }
        .evis-col { display:flex; flex-direction:column; gap:10px; justify-content:space-between; }
        .evis-stage { position:relative; display:flex; align-items:center; justify-content:center; border-radius:16px; overflow:hidden; background:#060a0f; border:1px solid var(--giq-bdr-1); }
        .evis-stage-inner { position:relative; width:min(100%, calc(min(430px, 46dvh) * 1.3333)); max-width:100%; aspect-ratio:4 / 3; flex-shrink:0; transform-origin:50% 50%; transition:transform 0.24s ease; }
        .evis-mode-boxed .evis-stage-inner, .evis-mode-stacked .evis-stage-inner { transform:scale(1.04) translate(0%, -0.5%); }
        .evis-mode-stacked .evis-stage-inner { width:min(100%, calc(min(270px, 29dvh) * 1.3333)); }
        .evis-mode-onhw .evis-stage-inner { width:min(100%, calc(min(380px, 44dvh) * 1.3333)); transform:none; }
        .evis-vignette { position:absolute; inset:0; pointer-events:none; z-index:5; background:radial-gradient(ellipse at center, transparent 62%, #060a0f 100%); }
        .evis-mode-onhw .evis-vignette { display:none; }
        .card.evis-multi .evis-strip { min-height:var(--giq-multi-strip-h, 46px); align-items:center; align-content:center; padding:5px 10px; font-size:11px; gap:3px 10px; }
        .card.evis-multi:not(.evis-kiosk) .evis-stage { height:var(--giq-multi-stage-h, min(280px, 30dvh)); max-height:var(--giq-multi-stage-h, min(280px, 30dvh)); }
        .card.evis-multi:not(.evis-kiosk) .evis-stage-inner { height:100%; max-height:100%; width:auto; max-width:100%; aspect-ratio:4 / 3; }
        .card.evis-kiosk.evis-multi .evis-stage { aspect-ratio:4 / 3; width:100%; height:auto; max-height:none; }
        .card.evis-kiosk.evis-multi .evis-stage-inner { width:100%; max-width:100%; }
        .evis-img-layer, .evis-svg { position:absolute; inset:0; width:100%; height:100%; display:block; pointer-events:none; }
        .evis-img-layer { object-fit:contain; }
        .evis-svg-back { z-index:2; }
        .evis-car-layer { z-index:3; transition:opacity 0.25s ease; }
        .evis-svg-front { z-index:4; }
        .evis-cable-flow { animation:evisDash var(--evis-flow-dur, 1.2s) linear infinite; }
        @keyframes evisDash { from { stroke-dashoffset: 0; } to { stroke-dashoffset: -48; } }
        .evis-wb-led.pulse { animation:evisLedPulse 1.8s ease-in-out infinite; }
        @keyframes evisLedPulse { 0%, 100% { opacity: 0.96; } 50% { opacity: 0.42; } }
        .evis-onhw-hud { position:absolute; inset:0; z-index:5; pointer-events:none; display:none; }
        .evis-mode-onhw .evis-onhw-hud { display:block; }
        .evis-node { position:absolute; padding:7px 11px; border-radius:11px; background:rgba(12, 18, 28, 0.82); border:1px solid rgba(148, 163, 184, 0.28); backdrop-filter:blur(6px); pointer-events:auto; cursor:pointer; display:flex; flex-direction:column; gap:1px; color:#f8fafc; min-width:118px; }
        .evis-node strong { font-size:15px; font-weight:800; color:#f8fafc; line-height:1.15; }
        .evis-node .evis-hn-lbl { font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:rgba(241, 245, 249, 0.72); }
        .evis-node small { font-size:10.5px; color:rgba(241, 245, 249, 0.76); }
        .evis-node-car { left:3.2%; bottom:4.5%; }
        .evis-node-wb { right:3.2%; top:5.5%; cursor:default; }
        .evis-box { padding:11px 13px; border-radius:13px; background:var(--giq-surf-1); border:1px solid var(--giq-bdr-1); border-left:3px solid var(--giq-bdr-2); display:flex; flex-direction:column; gap:4px; }
        .evis-twin-stage .evis-stage-inner { width:min(100%, calc(min(460px, 50dvh) * 1.3333)); transform:scale(1.06); }
        .evis-twin-car { position:absolute; pointer-events:none; object-fit:contain; transition:opacity .25s ease; }
        .evis-twin-base { z-index:0; }
        .evis-twin-b2-back { z-index:1; }
        .evis-twin-car-b2 { z-index:2; }
        .evis-twin-b2-front { z-index:3; }
        .evis-twin-b1-back { z-index:4; }
        .evis-twin-car-b1 { z-index:5; }
        .evis-twin-b1-front { z-index:6; }
        .evis-twin-leds { z-index:7; }
        .evis-twin-cards { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:10px; }
        @container gridiq-ev-card (max-width: 560px) { .evis-twin-cards { grid-template-columns:1fr; } }
        .evis-box[data-tab-jump] { cursor:pointer; }
        .evis-box[data-tab-jump]:hover { background:var(--giq-surf-2); }
        .evis-box.ac-cyan { border-left-color:#38bdf8; }
        .evis-box.ac-green { border-left-color:#22c55e; }
        .evis-box.ac-amber { border-left-color:#f59e0b; }
        .evis-box.ac-purple { border-left-color:#a855f7; }
        .evis-box-top { display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap; }
        .evis-box-title { font-size:10.5px; font-weight:800; letter-spacing:0.04em; text-transform:uppercase; color:var(--giq-text-mid); }
        .evis-box-val { font-size:20px; font-weight:800; color:var(--giq-ink); line-height:1.15; }
        .evis-sub-inline { font-size:13px; font-weight:600; color:var(--giq-text-mid); }
        .evis-box-sub { font-size:11px; color:var(--giq-text-mid); line-height:1.35; }
        .evis-tag { font-size:10px; font-weight:700; padding:2px 8px; border-radius:999px; background:var(--giq-surf-2); color:var(--giq-text-hi); }
        .evis-tag.green { background:rgba(34,197,94,0.18); color:var(--giq-green-txt); }
        .evis-tag.cyan { background:rgba(56,189,248,0.18); color:var(--giq-cyan-txt); }
        .evis-tag.amber { background:rgba(245,158,11,0.18); color:var(--giq-amber-txt); }
        .evis-tag.purple { background:rgba(168,85,247,0.18); color:var(--giq-purple-txt); }
        .evis-root.evis-mode-stacked { gap:7px; }
        .evis-mode-stacked .evis-box { padding:8px 10px; gap:2px; }
        .evis-mode-stacked .evis-box-val { font-size:17px; }
        .evis-mode-stacked .brain-card { padding:8px 11px; }
        .evis-stacked-boxes { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:8px; }
        @container gridiq-ev-card (max-width: 440px) { .evis-stacked-boxes { grid-template-columns:1fr; } }
        .evis-controls-row { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:10px; align-items:start; }
        @container gridiq-ev-card (max-width: 760px) { .evis-controls-row { grid-template-columns:1fr; } }
      `;
    }

    _ensureShell() {
      const wantKey = `${this._config.title || 'GridIQ EV'}|${this._kioskMode ? 1 : 0}|${this._kioskMulti ? 1 : 0}`;
      if (this._shellKey === wantKey && this.shadowRoot.getElementById('ev-body')) {
        this.shadowRoot.querySelectorAll('.tab-btn[data-tab]').forEach((btn) => {
          btn.classList.toggle('active', btn.dataset.tab === this._activeTab);
        });
        return;
      }
      this._shellKey = wantKey;
      this.shadowRoot.innerHTML = `
        <style>${this._sharedStyles()}${this._evStyles()}</style>
        <div class="card${this._kioskMode ? ' evis-kiosk' : ''}${this._kioskMulti ? ' evis-multi' : ''}">
          <div class="header">
            <div class="brand">
              <div class="brand-badge brand-badge-ev">EV</div>
              <span>${escHtml(this._config.title || 'GridIQ EV')}</span>
            </div>
            <div class="tabs">
              <button class="tab-btn ${this._activeTab === 'live' ? 'active' : ''}" data-tab="live">Live</button>
              <button class="tab-btn ${this._activeTab === 'fleet' ? 'active' : ''}" data-tab="fleet">Fleet</button>
              <button class="tab-btn ${this._activeTab === 'learning' ? 'active' : ''}" data-tab="learning">Learning</button>
              <button class="tab-btn ${this._activeTab === 'settings' ? 'active' : ''}" data-tab="settings">Settings</button>
            </div>
          </div>
          <div id="ev-body"></div>
        </div>
      `;

      this._bindShellPointerGuard();
      this.shadowRoot.querySelectorAll('.tab-btn[data-tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._activeTab = btn.dataset.tab;
          this._lastWatchedSig = '';
          if (this._activeTab === 'settings') {
            this._fetchAdapterEvents(false, 'ev', 'ev_status_sensor');
          }
          this._render(true);
        });
      });
    }


    _renderEvCommissioningBox() {
      const cm = this._evCommData || (this._wsMeta && this._wsMeta.commissioning) || null;
      const evCard = cm && cm.scorecards ? cm.scorecards.ev_charger : null;
      const sess = cm && cm.session && cm.session.domain === 'ev_charger' ? cm.session : null;
      const isLive = Boolean(sess && ['running', 'awaiting_confirm', 'halted_on_fail'].includes(sess.state));
      if (!evCard && !isLive && !this._evCommMsg) return '';
      const steps = isLive ? (sess.steps || []) : (evCard && Array.isArray(evCard.steps) ? evCard.steps : []);
      const badge = evCard
        ? (evCard.drift_detected ? `⚠ ${evCard.drift_note}` : `${evCard.overall === 'verified' ? '✓' : '✕'} ${evCard.badge}`)
        : 'EV Commissioning Test';
      const actionBtns = sess && sess.state === 'awaiting_confirm'
        ? '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;"><button type="button" class="ac-btn" data-ev-comm-act="confirm_pass">Yes, Confirmed</button><button type="button" class="ac-btn" data-ev-comm-act="confirm_fail">Did Not Work</button><button type="button" class="ac-btn" data-ev-comm-act="stop_and_restore">Stop</button></div>'
        : (sess && sess.state === 'halted_on_fail'
          ? '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;"><button type="button" class="ac-btn" data-ev-comm-act="stop_and_restore">Stop &amp; Fix</button><button type="button" class="ac-btn" data-ev-comm-act="retry_step">Retry</button><button type="button" class="ac-btn" data-ev-comm-act="override_continue">Override &amp; Continue</button></div>'
          : '');
      return `
        <div class="diag-strip" style="flex-direction:column;align-items:stretch;gap:6px;margin-top:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;"><strong>EV Charger Commissioning Scorecard</strong><span>${escHtml(badge)}</span></div>
          ${this._evCommMsg ? `<div style="color:var(--giq-teal-txt);">${escHtml(this._evCommMsg)}</div>` : ''}
          ${steps.map((s) => {
            const st = String(s.status || 'pending');
            const stStyle = (st === 'passed' || st === 'confirmed')
              ? 'background:rgba(46,204,113,0.12);border:1px solid rgba(105,240,174,0.48);color:var(--giq-green-txt);'
              : (st === 'running'
                ? 'background:rgba(0,188,212,0.12);border:1px solid rgba(132,255,255,0.52);'
                : (st === 'failed' ? 'background:rgba(244,67,54,0.12);border:1px solid rgba(255,138,128,0.52);' : 'background:var(--giq-surf-1);border:1px solid rgba(255,255,255,0.08);'));
            return `<div style="font-size:11px;padding:6px 8px;border-radius:7px;${stStyle}"><strong>${escHtml(s.title)}</strong> <span style="opacity:0.85;text-transform:uppercase;">[${escHtml(st.replace(/_/g, ' '))}]</span>${s.evidence ? ` — ${escHtml(s.evidence)}` : ''}${s.confirm_prompt && st === 'awaiting_confirm' ? `<br/><span style="color:var(--giq-teal-txt);">${escHtml(s.confirm_prompt)}</span>` : ''}${s.diagnosis ? `<br/><span style="color:var(--giq-amber-txt);">💡 ${escHtml(s.diagnosis)}</span>` : ''}</div>`;
          }).join('')}
          ${actionBtns}
          <div style="display:flex;justify-content:flex-end;"><a href="https://github.com/CTRDevelopments/gridiq/blob/main/docs/HARDWARE_GUIDE.md#3-ev-charger--vehicle-quirks" target="_blank" rel="noopener noreferrer" style="font-size:11px;font-weight:600;color:var(--giq-teal-txt);text-decoration:none;">📖 Charger Setup &amp; Quirks Guide ↗</a></div>
        </div>
      `;
    }

    _ensureEvCommPoll(cm) {
      const st = cm && cm.session && cm.session.domain === 'ev_charger' && cm.session.state;
      if (st === 'running') {
        if (!this._evCommPollTimer) {
          this._evCommPollTimer = setInterval(async () => {
            if (!this._hass || !this._nativeMode) { clearInterval(this._evCommPollTimer); this._evCommPollTimer = null; return; }
            try {
              const m = { type: 'gridiq/get_commissioning' };
              if (this._wsMeta && this._wsMeta.entry_id) m.entry_id = this._wsMeta.entry_id;
              const r = await this._hass.callWS(m);
              if (r && typeof r === 'object') {
                this._evCommData = r;
                this._evCommMsg = (r.session && r.session.message) || '';
                this._ensureEvCommPoll(r);
                this._render(true);
              }
            } catch (_e) { clearInterval(this._evCommPollTimer); this._evCommPollTimer = null; }
          }, 1200);
        }
      } else if (this._evCommPollTimer) {
        clearInterval(this._evCommPollTimer);
        this._evCommPollTimer = null;
      }
    }

    async _startEvCommissioning() {
      if (!this._hass || !this._nativeMode || this._evCommBusy) return;
      if (this._evAcc) this._evAcc.actions = true;
      this._evCommBusy = true;
      this._evCommData = null;
      this._evCommMsg = 'Starting EV charger self-test…';
      this._render(true);
      try {
        const msg = { type: 'gridiq/start_commissioning', domain: 'ev_charger', shadow_unlock_confirmed: true };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.commissioning) {
          this._evCommData = res.commissioning;
          this._evCommMsg = (res.commissioning.session && res.commissioning.session.message) || '';
          this._ensureEvCommPoll(res.commissioning);
        }
      } catch (err) {
        this._evCommMsg = `EV test failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      } finally {
        this._evCommBusy = false;
        this._render(true);
      }
    }

    async _runEvCommissioningAction(action) {
      if (!this._hass || !this._nativeMode || this._evCommBusy) return;
      this._evCommBusy = true;
      this._render(true);
      try {
        const msg = { type: 'gridiq/commissioning_action', action };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.commissioning) {
          this._evCommData = res.commissioning;
          this._evCommMsg = (res.commissioning.session && res.commissioning.session.message) || '';
          this._ensureEvCommPoll(res.commissioning);
        }
      } finally {
        this._evCommBusy = false;
        this._render(true);
      }
    }

    _bindEvEvents(bodyEl) {
      this._bindCommonEvents(bodyEl);

      bodyEl.querySelectorAll('[data-ev-view-set]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const nextV = btn.dataset.evViewSet;
          if (!nextV || nextV === this._evViewMode) return;
          this._evViewMode = nextV;
          if (this._writeStoragePref) this._writeStoragePref('gridiq_ev_view_mode', this._evViewMode);
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-ev-layout-cycle]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const seq = ['auto', 'boxed', 'onhw'];
          this._evLayoutMode = seq[(seq.indexOf(this._evLayoutMode) + 1) % seq.length];
          if (this._writeStoragePref) this._writeStoragePref('gridiq_ev_visual_layout', this._evLayoutMode);
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-ev-acc]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const key = btn.dataset.evAcc;
          if (!key || !this._evAcc) return;
          this._evAcc[key] = !this._evAcc[key];
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-ev-comm-test]').forEach((btn) => {
        btn.addEventListener('click', () => { this._startEvCommissioning(); });
      });
      bodyEl.querySelectorAll('[data-ev-comm-act]').forEach((btn) => {
        btn.addEventListener('click', () => { this._runEvCommissioningAction(btn.dataset.evCommAct); });
      });
      bodyEl.querySelectorAll('[data-ev-mode]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._setSelect('ev_mode', btn.dataset.evMode);
        });
      });
      bodyEl.querySelectorAll('[data-ev-plan-day]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._sendEvPlanUpdate(btn.dataset.evPlanDay, {
            ready_by_mode: btn.dataset.mode,
            ready_by_date: btn.dataset.date || null,
          });
        });
      });
      bodyEl.querySelectorAll('[data-ev-plan-time]').forEach((sel) => {
        sel.addEventListener('change', () => {
          this._sendEvPlanUpdate(sel.dataset.evPlanTime, { ready_by_time: sel.value });
        });
      });
      bodyEl.querySelectorAll('[data-ev-plan-maxp]').forEach((sel) => {
        sel.addEventListener('change', () => {
          this._sendEvPlanUpdate(sel.dataset.evPlanMaxp, {
            max_price_p: sel.value === 'auto' ? null : Number(sel.value),
          });
        });
      });
      bodyEl.querySelectorAll('[data-ev-plan-strict]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._sendEvPlanUpdate(btn.dataset.evPlanStrict, {
            strict_max_price: btn.dataset.strict !== '1',
          });
        });
      });
      bodyEl.querySelectorAll('[data-ev-plan-add-kwh]').forEach((inp) => {
        inp.addEventListener('change', () => {
          this._sendEvPlanUpdate(inp.dataset.evPlanAddKwh, { add_kwh: Number(inp.value) });
        });
      });
      bodyEl.querySelectorAll('[data-ev-learn-veh]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._evLearnVehId = btn.dataset.evLearnVeh || null;
          this._lastWatchedSig = '';
          this._render(true);
        });
      });
      bodyEl.querySelectorAll('[data-ev-learn-view]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._evLearnView3d = btn.dataset.evLearnView === '3d';
          this._lastWatchedSig = '';
          this._render(true);
        });
      });
      bodyEl.querySelectorAll('[data-ev-surf-reset]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._evLearnYaw = -0.68;
          this._evLearnPitch = 0.56;
          this._lastWatchedSig = '';
          this._render(true);
        });
      });
      bodyEl.querySelectorAll('[data-ev-surf-drag]').forEach((el) => {
        let dragging = false; let lastX = 0; let lastY = 0; let rafPending = false;
        const redrawEvSurf = () => {
          rafPending = false;
          const svgEl = el.querySelector('.ev-surf-svg');
          if (!svgEl) return;
          const stNow = this._st('ev_status_sensor');
          const attrsNow = (stNow && stNow.attributes) || {};
          const vehNow = this._getSelectedLearnVehicle(attrsNow);
          if (!vehNow || !vehNow.learning) return;
          svgEl.innerHTML = this._renderEv5x5SurfaceSvg(vehNow.learning, true, true);
        };
        el.addEventListener('pointerdown', (e) => {
          dragging = true; this._isPointerDown = true; lastX = e.clientX; lastY = e.clientY;
          e.preventDefault();
          if (el.setPointerCapture) { try { el.setPointerCapture(e.pointerId); } catch (_) {} }
        });
        el.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          const dx = e.clientX - lastX; const dy = e.clientY - lastY;
          lastX = e.clientX; lastY = e.clientY;
          this._evLearnYaw = (Number.isFinite(this._evLearnYaw) ? this._evLearnYaw : -0.68) + dx * 0.012;
          this._evLearnPitch = Math.max(0.15, Math.min(1.25, (Number.isFinite(this._evLearnPitch) ? this._evLearnPitch : 0.56) + dy * 0.01));
          if (!rafPending) { rafPending = true; requestAnimationFrame(redrawEvSurf); }
        });
        const stopDrag = (e) => {
          if (!dragging) return;
          dragging = false; this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) { try { el.releasePointerCapture(e.pointerId); } catch (_) {} }
        };
        el.addEventListener('pointerup', stopDrag);
        el.addEventListener('pointercancel', stopDrag);
      });
      bodyEl.querySelectorAll('[data-ev-cal-act]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this._sendEvCalibrationAction(btn.dataset.evCalAct, btn.dataset.vid);
        });
      });

      bodyEl.querySelectorAll('[data-tab-jump]').forEach((el) => {
        el.addEventListener('click', () => {
          this._activeTab = el.dataset.tabJump;
          this._lastWatchedSig = '';
          if (this._activeTab === 'settings') {
            this._fetchAdapterEvents(false, 'ev', 'ev_status_sensor');
          }
          this._render(true);
        });
      });
    }

    _render() {
      if (!this._hass) return;
      this._ensureShell();
      const bodyEl = this.shadowRoot.getElementById('ev-body');
      if (!bodyEl) return;

      const evDisabledInMeta = this._wsLoaded
        && this._wsMeta
        && this._wsMeta.features
        && this._wsMeta.features.ev === false
        && !this._resolveEntityId('ev_status_sensor');

      if (evDisabledInMeta) {
        bodyEl.innerHTML = `
          <div class="ev-setup-empty">
            <strong>EV Charging Module Not Enabled Yet</strong><br/>
            Go to <strong>Settings → Devices &amp; services → GridIQ Energy Controller → Configure → EV Charging &amp; Vehicles</strong>,
            enable EV Charging, and toggle <em>Auto-populate EV charger &amp; detected vehicle entities</em>.
          </div>
        `;
        return;
      }

      const attrs = this._evAttrs();
      const evAutoOn = this._resolveEntityId('ev_automation_enable')
        ? this._isOn('ev_automation_enable')
        : (attrs.ev_automation_enabled !== false);

      const bannerHtml = this._renderAdapterWarningBanner('ev');
      const alertsHtml = this._renderAlerts(attrs, evAutoOn);
      let tabHtml = '';
      if (this._activeTab === 'fleet') tabHtml = this._renderFleetTab(attrs, evAutoOn);
      else if (this._activeTab === 'learning') tabHtml = this._renderLearningTab(attrs);
      else if (this._activeTab === 'settings') tabHtml = this._renderSettingsTab(attrs, evAutoOn);
      else tabHtml = this._renderLiveTab(attrs, evAutoOn);

      bodyEl.innerHTML = `${bannerHtml}${alertsHtml}${tabHtml}`;
      this._bindEvEvents(bodyEl);
    }
  }

  if (!customElements.get('gridiq-ev-card')) {
    customElements.define('gridiq-ev-card', GridIQEvCard);
  }
}
