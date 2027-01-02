/**
 * GridIQ Main Energy Controller Card (custom:gridiq-card)
 * Tabs: Live | Agenda | Rates | [Solar] | Controls
 * Multi-supplier 48h Plan tariff comparisons, Today/Tomorrow/48h horizon,
 * active-account rate priority, Option A Daily Energy Pace, and Adapter Health monitor.
 */

export function registerEnergyCard(shared) {
  const _selfModuleUrl = (() => {
    try { return new URL(import.meta.url); } catch (_) { return null; }
  })();
  const _assetsBase = _selfModuleUrl ? new URL('./assets/', _selfModuleUrl).href : '/gridiq/assets/';
  const _assetsQs = _selfModuleUrl ? _selfModuleUrl.search : '';
  const VISUAL_ASSET_URLS = {
    base: `${_assetsBase}home-base.webp${_assetsQs}`,
    solar: `${_assetsBase}home-solar.webp${_assetsQs}`,
    ev: `${_assetsBase}home-ev.webp${_assetsQs}`,
    hp: `${_assetsBase}home-hp.webp${_assetsQs}`,
    homeGen: `${_assetsBase}home-gen.webp${_assetsQs}`,
    boatBase: `${_assetsBase}boat-base.webp${_assetsQs}`,
    boatHp: `${_assetsBase}boat-hp.webp${_assetsQs}`,
    campervanBase: `${_assetsBase}campervan-base.webp${_assetsQs}`,
    campervanHp: `${_assetsBase}campervan-hp.webp${_assetsQs}`,
  };
  const {
    GridIQBaseElement,
    GRIDIQ_DEFAULTS,
    HOUR_NAMES,
    SOLCAST_POLL_LABELS,
    RATE_BADGE_SVGS,
    WINDOW_BADGE_SVGS,
  } = shared;

  const EXTRA_LOAD_PALETTE = ['#AB47BC', '#26C6DA', '#EC407A', '#FFEE58', '#8D6E63'];

  const OFFPEAK_CHARGE_MODE_OPTIONS = [
    'Gentle (Spread)',
    'Just-In-Time (Late Start)',
    'Full Rate (Immediate)',
  ];

  const SOLAR_ESTIMATE_OPTIONS = [
    'Auto (Risk-Blended)',
    'Auto (Risk-Cautious)',
    'P10 (Conservative)',
    'P50 (Expected)',
    'P90 (Optimistic)',
  ];

  const ESS_MODE_TILES = [
    {
      value: 'Auto',
      label: 'Auto',
      cls: 'vm-green',
      tip: 'Normal GridIQ automation following your active tariff pairing, dynamic reserve floor, and off-grid idle settings.',
      svg: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 14.93V15h-2v1.93A8 8 0 0 1 4.07 11H6V9H4.07A8 8 0 0 1 11 4.07V6h2V4.07A8 8 0 0 1 19.93 11H18v2h1.93A8 8 0 0 1 13 16.93zM12 8a4 4 0 1 0 4 4 4 4 0 0 0-4-4z"/></svg>',
    },
    {
      value: 'Force Charge',
      label: 'Charge',
      cls: 'vm-blue',
      tip: 'Immediate manual override: connects On-Grid and charges battery from the grid to 100% until switched back to Auto.',
      svg: '<svg viewBox="0 0 24 24"><path d="M16 7h-1V5h-2v2h-2V5H9v2H8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2zm-3 11v-4h-2l3-6v4h2l-3 6z"/></svg>',
    },
    {
      value: 'Force Export',
      label: 'Export',
      cls: 'vm-purple',
      tip: 'Immediate manual override: connects On-Grid and exports battery power to the grid down to hardware minimum SoC.',
      svg: '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>',
    },
    {
      value: 'Stop',
      label: 'Stop',
      cls: 'vm-red',
      tip: 'Stop GridIQ Control: safely parks inverter On-Grid (0 W export, default minimum SoC) and halts automated dispatching.',
      svg: '<svg viewBox="0 0 24 24"><path d="M6 6h12v12H6z"/></svg>',
    },
  ];

  class GridIQCard extends GridIQBaseElement {
    constructor() {
      super();
      this._adapterScope = null; // Energy card rolls up Inverter, EV & Thermal warnings
      this._activeTab = 'live';
      this._liveView = this._readStoragePref('gridiq_live_view_mode', 'visual', ['visual', 'classic']); // 'visual' (default) | 'classic'
      this._visualLayout = this._readStoragePref('gridiq_visual_layout', 'auto', ['auto', 'boxed', 'onhw']); // 'auto' | 'boxed' | 'onhw'
      this._kioskMode = false;
      this._kioskMulti = false;
      this._kioskSiblings = [];
      this._fitViewport = 'auto'; // 'auto' | true | false
      this._cardWidthMode = 'wide'; // 'wide' | 'col' | 'mob'
      this._cardWidthPx = 0;
      this._cardResizeObserver = null;
      this._lastStageFitH = 0;
      this._lastCanvasDims = '';
      this._vpRaf = null;
      this._onWinResize = () => this._scheduleVisualViewportFit();
      this._agendaHorizon = 'Today'; // 'Today' | 'Tomorrow' | '48h'
      this._selectedPairingId = '';
      this._agendaSelectedIdx = '';
      this._ratesMode = 'export';
      this._ratesHorizon = 'Today'; // 'Today' | 'Tomorrow' | '48h'
      this._ratesFilter = 'all';
      this._paceDrawerOpen = false;
      this._flexDrawerOpen = null;
      this._flexData = null;
      this._flexFetching = false;
      this._flexLastFetchMs = 0;
      this._flexJoinMsg = '';
      this._flexModalOpen = false;
      this._flexPendingLeaveId = '';
      this._flexBannerShrunkSig = '';
      try {
        this._flexBannerShrunkSig = String(window.localStorage.getItem('gridiq_flex_banner_shrunk_sig') || '');
      } catch (_) {}
      this._pendingGridMode = null;
      this._pendingEssMode = null;
      this._ctrlSections = {
        dispatch: false,
        commissioning: false,
        hardware: false,
        learning: false,
        load: false,
        economics: false,
        flexibility: false,
        tariffs: false,
        system: false,
        solar_sky: true,
      };
      this._battLearnOpen = false;
      this._battLearnTab = 'surface'; // 'surface' | 'thermal' | 'capacity' | 'rte'
      this._curveDir = 'charge'; // 'charge' | 'discharge'
      this._curveView = '3d'; // '3d' | '2d'
      this._surfYaw = -0.62;
      this._surfPitch = 0.52;
      this._battLearnFetching = false;
      this._loadLearningData = null;
      this._loadLearnFetching = false;
      this._loadDayView = 'auto'; // 'auto' | 'weekday' | 'weekend'
      this._loadPlotView = '3d'; // '3d' | '2d'
      this._loadSurfYaw = -0.62;
      this._loadSurfPitch = 0.50;

      // Solar 3-Tab Damping & Option B 3D Sky Obstruction Map state
      this._solarDampTab = 'sky3d';
      this._solarAdvOpen = false; // 'sky3d' | 'profile' | 'changes'
      this._solarDampZoom = 'daylight'; // 'daylight' | '24h'
      this._solarDampData = null;
      this._solarDampFetching = false;
      this._skySurfYaw = -0.62;
      this._skySurfPitch = 0.50;
      this._pvsDocSelected = 'summary';
      this._pvsSkyYaw = -0.62;
      this._pvsSkyPitch = 0.50;

      // Rates Accordions, 48h What-If Simulator & Daily Strategy Auto-Optimizer state
      this._ratesSections = { curve: false, ledger: false, whatif: false, schedule: false };
      this._solarSections = { strings: true, outlook: true, controls: false };
      this._ledgerData = null;
      this._ledgerFetching = false;
      this._ledgerView = 'chart'; // 'chart' | 'log'
      this._ledgerPeriod = '30d'; // '7d' | '30d' | '1y' | 'all'
      this._ledgerHowOpen = false;
      this._ledgerDetailsOpen = false;
      this._supportDismissed = this._readStoragePref('gridiq_support_dismissed', '0', ['0', '1']) === '1';
      this._wiMode = 'sandbox'; // 'sandbox' | 'optimize'
      this._wiParamTab = 'strategy'; // 'strategy' | 'hardware' | 'stress'
      this._wiOverrides = null;
      this._wiResult = null;
      this._wiRunning = false;
      this._wiConfirmApply = false;
      this._wiApplyStatus = '';
      this._optResult = null;
      this._optRunning = false;
      this._optProgress = { pct: 0, done: 0, total: 0, stage: '' };
      this._optPollTimer = null;
      this._optConfirmApply = false;
      this._optApplyStatus = '';

      // 12-Month Annual What-If & ROI Simulator state (v0.8.0-beta.16)
      this._annOpts = null;
      this._annResult = null;
      this._annPlaybook = null;
      this._annTournament = null;
      this._annSavedRuns = null;
      this._annRunning = false;
      this._annActiveTask = ''; // 'annual' | 'playbook' | 'tournament'
      this._annProgress = { pct: 0, done: 0, total: 1, stage: '', task: '' };
      this._annPollTimer = null;
      this._annView = '2d'; // '2d' | '3d' | 'payback'
      this._ann2dMode = 'bills'; // 'bills' | 'energy'
      this._ann3dMetric = 'cost'; // 'cost' | 'surplus' | 'soc'
      this._annYaw = -0.62;
      this._annPitch = 0.50;
      this._annSaveLabel = '';
      this._annStatus = '';
      this._annPbConfirm = false;

      // Timed Plan Overrides & Quick Presets state (v0.8.0-beta.17)
      this._ovDrawerOpen = false;
      this._ovPreset = 'storm_prep';
      this._ovDuration = '12'; // hours string or 'midnight'
      this._ovBoostAction = 'charge';
      this._ovTargetSoc = 100;
      this._ovReserveSoc = 80;
      this._ovBusy = false;
      this._ovActiveCache = null;
      this._ovStatusMsg = '';

      // Shadow Mode (Read-Only Learning & Paper-Trading) UI state (v0.8.0-beta.19)
      this._shadowBusy = false;
      this._shadowConfirmLive = false;
      this._shadowCache = null;
      this._commData = null;
      this._commBusy = false;
      this._commDrawerOpen = false;
      this._commShadowUnlockAsk = false;
      this._commStatusMsg = '';
      this._commPollTimer = null;

      // Diagnostics Health Check & One-Click Debug Bundle state (v0.8.0-beta.39)
      this._diagData = null;
      this._diagBusy = false;
      this._diagMsg = '';
      this._diagShareMarkdown = '';
      this._lastBoxScale = '';

      this._tariffPlansData = null;
      this._tariffPlansSig = '';
      this._tariffPlansFetching = false;
      this._tariffPlansLastFetchMs = 0;

      this._solarHourlyArr = new Array(24).fill(0);
      this._pvStringMetric = this._readPvStringMetricPref();
      this._solarLastFetchMs = 0;
      this._solarFetchedHour = -1;
      this._solarFetching = false;

      this._calEvents = [];
      this._calLastFetchMs = 0;
      this._calFetching = false;

      this._hpHourlyArr = new Array(24).fill(0);
      this._actualSocPts = [];
      this._actualExportPts = [];
      this._histLastFetchMs = 0;
      this._histFetching = false;
      this._histReqId = 0;

      this._lastLiveFastSig = '';
      this._shimmerState = {
        solar: { angle: 0, lastTs: performance.now(), rate: 1 },
        demand: { angle: 0, lastTs: performance.now(), rate: 1 },
      };
    }

    static getStubConfig() {
      return { title: 'GridIQ' };
    }

    setConfig(config) {
      this._userYamlEntities = config.entities || {};
      this._userYamlRooms = Array.isArray(config.rooms) ? config.rooms : null;
      this._config = {
        ...GRIDIQ_DEFAULTS,
        ...config,
        entities: { ...GRIDIQ_DEFAULTS.entities, ...this._userYamlEntities },
      };
      this._wsLoaded = false;
      this._wsRetries = 0;
      this._wsError = null;
      this._tariffPlansSig = '';
      this._lastWatchedSig = '';
      this._lastLiveFastSig = '';
      this._kioskMode = Boolean(config.kiosk_mode);
      this._kioskSiblings = Array.isArray(config.kiosk_siblings) ? config.kiosk_siblings : [];
      this._kioskMulti = Boolean(config.kiosk_multi || this._kioskSiblings.length > 1);
      if (this._kioskMode) {
        this._activeTab = 'live';
      }
      if (this._kioskMulti) {
        this._cardWidthMode = 'col';
      }
      if (config.fit_viewport === true || config.fit_viewport === false || config.fit_viewport === 'auto') {
        this._fitViewport = config.fit_viewport;
      } else {
        this._fitViewport = this._kioskMode ? true : 'auto';
      }

      const savedLive = this._readStoragePref('gridiq_live_view_mode', null, ['visual', 'classic']);
      const yamlLive = (config.default_live_view === 'classic' || config.default_live_view === 'visual')
        ? config.default_live_view
        : null;
      this._liveView = this._kioskMode
        ? (yamlLive || 'visual')
        : (savedLive || yamlLive || 'visual');

      const savedLayout = this._readStoragePref('gridiq_visual_layout', null, ['auto', 'boxed', 'onhw']);
      const yamlLayout = (config.visual_layout === 'auto' || config.visual_layout === 'boxed' || config.visual_layout === 'onhw')
        ? config.visual_layout
        : null;
      this._visualLayout = (this._kioskMode || config.force_visual_layout)
        ? (yamlLayout || 'auto')
        : (savedLayout || yamlLayout || 'auto');

      this._lastStageFitH = 0;
      this._lastCanvasDims = '';
      this._shellKey = '';
      this._render(true);
    }

    connectedCallback() {
      super.connectedCallback();
      if (typeof window !== 'undefined') {
        window.addEventListener('resize', this._onWinResize, { passive: true });
      }
    }

    disconnectedCallback() {
      if (typeof window !== 'undefined') {
        window.removeEventListener('resize', this._onWinResize);
      }
      if (this._vpRaf && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(this._vpRaf);
        this._vpRaf = null;
      }
      if (this._cardResizeObserver) {
        try { this._cardResizeObserver.disconnect(); } catch (_) {}
        this._cardResizeObserver = null;
      }
      this._stopCommPoll();
      super.disconnectedCallback();
    }

    _readStoragePref(key, fallback, allowed) {
      try {
        if (typeof window === 'undefined' || !window.localStorage) return fallback;
        const val = window.localStorage.getItem(key);
        if (val && (!allowed || allowed.includes(val))) return val;
      } catch (_) {}
      return fallback;
    }

    _writeStoragePref(key, val) {
      try {
        if (typeof window !== 'undefined' && window.localStorage) {
          window.localStorage.setItem(key, String(val));
        }
      } catch (_) {}
    }

    set hass(hass) {
      this._hass = hass;
      this._fetchIntegrationConfig();
      this._fetchAdapterEvents(false, null, 'dispatcher_sensor');
      this._fetchTariffPlans();
      this._fetchHourlySolar();
      this._fetchTodayHistory();
      this._fetchCalendarEvents();
      this._fetchFlexibility();
      this._handleHassRender();
    }

    async _fetchTariffPlans(force = false) {
      if (!this._hass || this._wsLoading) return;
      if (!force && this._tariffPlansFetching) return;

      const lastCalc = String(this._attr('simulator_sensor', 'last_recalculated', ''));
      const activePid = String(this._attr('simulator_sensor', 'active_pairing_id', ''));
      const simState = this._str('simulator_sensor', '');
      const nextSig = `${simState}|${lastCalc}|${activePid}`;

      const nowMs = Date.now();
      if (
        !force &&
        this._tariffPlansData &&
        this._tariffPlansSig === nextSig &&
        nowMs - this._tariffPlansLastFetchMs < 120000
      ) {
        return;
      }

      this._tariffPlansFetching = true;
      try {
        const msg = { type: 'gridiq/get_tariff_plans' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._tariffPlansData = res;
          this._tariffPlansSig = nextSig;
          this._tariffPlansLastFetchMs = Date.now();
          const comps = res.comparisons || {};
          if (!this._selectedPairingId || !comps[this._selectedPairingId]) {
            this._selectedPairingId = res.active_pairing_id || Object.keys(comps)[0] || '';
          }
          if ((this._activeTab === 'agenda' || this._activeTab === 'rates' || this._activeTab === 'live') && !this._isSliding && !this._isPointerDown) {
            this._lastWatchedSig = '';
            this._handleHassRender();
          }
        }
      } catch (e) {
        this._tariffPlansLastFetchMs = Date.now();
      } finally {
        this._tariffPlansFetching = false;
      }
    }

    _getActivePairingId() {
      return String(
        this._attr('simulator_sensor', 'active_pairing_id', '') ||
        (this._tariffPlansData && this._tariffPlansData.active_pairing_id) ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.active_pairing_id) ||
        'octopus_iog__agile_out'
      );
    }

    _getComparisonSummaries() {
      const fromPlans = this._tariffPlansData && Array.isArray(this._tariffPlansData.comparison_summaries)
        ? this._tariffPlansData.comparison_summaries
        : null;
      const fromAttr = this._attr('simulator_sensor', 'comparison_summaries', null);
      return (fromPlans && fromPlans.length) ? fromPlans : (Array.isArray(fromAttr) ? fromAttr : []);
    }

    _getSelectedPairingId() {
      const comps = (this._tariffPlansData && this._tariffPlansData.comparisons) || {};
      const summaries = this._getComparisonSummaries();
      const activeId = this._getActivePairingId();

      if (this._selectedPairingId) {
        if (comps[this._selectedPairingId] || summaries.some((s) => s.pairing_id === this._selectedPairingId)) {
          return this._selectedPairingId;
        }
      }
      if (comps[activeId] || summaries.some((s) => s.pairing_id === activeId)) {
        return activeId;
      }
      if (summaries.length) return summaries[0].pairing_id;
      const keys = Object.keys(comps);
      return keys.length ? keys[0] : activeId;
    }

    _getSelectedPairingPlan(pairingId = null) {
      const pid = pairingId || this._getSelectedPairingId();
      const comps = (this._tariffPlansData && this._tariffPlansData.comparisons) || {};
      if (pid && comps[pid]) return comps[pid];

      const activeId = this._getActivePairingId();
      const activeLabel = String(
        this._attr('simulator_sensor', 'active_pairing_label', '') ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.active_pairing_label) ||
        this._str('tariff_strategy', 'Active Tariff')
      );
      return {
        pairing_id: activeId,
        label: activeLabel,
        short_label: activeLabel,
        supplier: '',
        is_active: true,
        today_net_gbp: Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0)),
        tomorrow_net_gbp: 0,
        total_48h_net_gbp: Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0)),
        standing_charge_gbp: this._getStandingChargeGbp(),
        carryover_kwh: 0,
        carryover_note: '',
        import_source: 'fallback',
        export_source: 'fallback',
        import_is_dynamic: false,
        export_is_dynamic: true,
        forecast_slots_count: 0,
        peak_charge_trigger_p: this._getPeakChargeTriggerP(),
        soc: this._attr('simulator_sensor', 'active_soc', null) || this._attr('simulator_sensor', 't3_soc', []) || [],
        soc_p10: this._attr('simulator_sensor', 'active_soc_p10', []) || [],
        soc_p90: this._attr('simulator_sensor', 'active_soc_p90', []) || [],
        export_sched: this._attr('simulator_sensor', 'active_export_sched', null) || this._attr('simulator_sensor', 't3_export_sched', []) || [],
        charge_sched: this._attr('simulator_sensor', 'active_charge_sched', null) || this._attr('simulator_sensor', 't3_charge_sched', []) || [],
        plan: this._attr('simulator_sensor', 'active_plan', null) || this._attr('simulator_sensor', 't3_plan', []) || [],
        plan_tomorrow: this._attr('simulator_sensor', 'active_plan_tomorrow', null) || this._attr('simulator_sensor', 't3_plan_tomorrow', []) || [],
        import_p: [],
        export_p: [],
        confirmed_import_mask: [],
        confirmed_export_mask: [],
      };
    }

    _getActiveEstimatedTodayNetGbp() {
      const activeId = this._getActivePairingId();
      const summaries = this._getComparisonSummaries();
      const match = summaries.find((s) => s && s.pairing_id === activeId);
      if (match && Number.isFinite(Number(match.today_net_gbp))) {
        return Number(match.today_net_gbp);
      }
      const comps = (this._tariffPlansData && this._tariffPlansData.comparisons) || {};
      if (comps[activeId] && Number.isFinite(Number(comps[activeId].today_net_gbp))) {
        return Number(comps[activeId].today_net_gbp);
      }
      return Number(this._attr('simulator_sensor', 'igo_agile_output_hybrid_net_pounds', 0));
    }

    _getInverterCapabilities() {
      const fromDisp = this._attr('dispatcher_sensor', 'inverter_capabilities', null);
      if (fromDisp && typeof fromDisp === 'object') return fromDisp;
      const fromWs =
        this._wsMeta &&
        this._wsMeta.hardware_capabilities &&
        this._wsMeta.hardware_capabilities.inverter_capabilities;
      if (fromWs && typeof fromWs === 'object') return fromWs;
      const backend = this._getInverterBackend();
      const isVictron = backend === 'victron_gx' || backend === 'victron_modbus';
      return {
        supports_island_mode: isVictron,
        supports_min_soc_write: true,
        supports_direct_export_kw: true,
        supports_direct_charge_kw: true,
      };
    }

    _getInverterBackend() {
      return String(
        this._attr('dispatcher_sensor', 'inverter_backend', '') ||
        (this._wsMeta && this._wsMeta.inverter_backend) ||
        'victron_gx'
      );
    }

    _getActiveEssMode() {
      const modeSt = this._st('ess_mode');
      if (modeSt && modeSt.state && !['unknown', 'unavailable'].includes(String(modeSt.state))) {
        return String(modeSt.state);
      }
      const fromAttr = this._attr('dispatcher_sensor', 'ess_mode', '');
      if (fromAttr) return String(fromAttr);
      const dispSt = this._st('dispatcher_enable');
      if (dispSt && String(dispSt.state).toLowerCase() === 'off') return 'Stop';
      return 'Auto';
    }

    _getGridModeInt() {
      const raw = this._str('grid_switch_position', '').trim().toLowerCase();
      if (raw) {
        if (raw.includes('inverter') || raw.includes('off_grid') || raw.includes('off-grid')) return 2;
        if (raw.includes('charger')) return 1;
        if (raw === 'off') return 4;
        if (raw === 'on' || raw.includes('on_grid') || raw.includes('on-grid')) return 3;
        const parsed = parseFloat(raw);
        if (Number.isFinite(parsed)) return Math.round(parsed);
      }
      const dispMode = String(this._attr('dispatcher_sensor', 'grid_connection_mode', '')).toLowerCase();
      if (dispMode.includes('off-grid') || dispMode.includes('inverter')) return 2;
      return 3;
    }

    _getEffectiveBatteryCapacityKwh() {
      const nominal = this._num('battery_capacity', 77);
      if (this._isOn('apply_learned_battery')) {
        const learnedSt = this._st('learned_battery_capacity');
        const learned = learnedSt ? parseFloat(learnedSt.state) : NaN;
        if (Number.isFinite(learned) && learned >= 5) {
          return learned;
        }
      }
      return nominal;
    }

    _getPvDailyKwh() {
      const raw = Math.max(0, this._num('pv_daily', 0));
      const persisted = Number(this._attr('solar_damping_status', 'today_pv_kwh', NaN));
      return Number.isFinite(persisted) ? Math.max(raw, persisted) : raw;
    }

    _getExtraLoadDefs() {
      const merged = [];
      const seen = new Set();
      const sources = [
        ...(Array.isArray(this._wsMeta && this._wsMeta.extra_loads) ? this._wsMeta.extra_loads : []),
        ...(Array.isArray(this._config && this._config.extra_loads) ? this._config.extra_loads : []),
      ];

      sources.forEach((item, idx) => {
        if (!item || !item.entity) return;
        const entity = String(item.entity).trim();
        if (!entity || seen.has(entity)) return;
        seen.add(entity);
        merged.push({
          id: `extra_${idx}`,
          label: String(item.name || item.label || entity.split('.').pop().replace(/_/g, ' ')),
          entity,
          color: String(item.color || EXTRA_LOAD_PALETTE[idx % EXTRA_LOAD_PALETTE.length]),
        });
      });

      return merged;
    }

    _readRawEntityKw(entityId) {
      if (!this._hass || !entityId) return 0;
      const st = this._hass.states[entityId];
      if (!st || st.state === 'unknown' || st.state === 'unavailable') return 0;
      const raw = parseFloat(st.state);
      if (!Number.isFinite(raw)) return 0;
      const unit = String((st.attributes && st.attributes.unit_of_measurement) || '').trim().toLowerCase();
      if (unit === 'kw') return raw;
      if (unit === 'w') return raw / 1000;
      return Math.abs(raw) > 50 ? raw / 1000 : raw;
    }

    _getSolcastRemainingEntityIds() {
      const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
      const prefix = baseEid.endsWith('_today') ? baseEid.slice(0, -6) : 'sensor.solcast_pv_forecast_forecast';
      return [...new Set([`${prefix}_remaining_today`, baseEid.replace('_forecast_today', '_forecast_remaining_today')])];
    }

    _getOffpeakChargeModeMeta() {
      const st = this._st('offpeak_charge_mode');
      const fallback = this._isOn('gentle_offpeak_charging') ? 'Gentle (Spread)' : 'Full Rate (Immediate)';
      const current = st && st.state && !['unknown', 'unavailable'].includes(String(st.state))
        ? String(st.state)
        : fallback;
      const options = (st && st.attributes && Array.isArray(st.attributes.options) && st.attributes.options.length)
        ? st.attributes.options
        : OFFPEAK_CHARGE_MODE_OPTIONS;
      return { exists: Boolean(st && st.state !== 'unavailable'), current, options };
    }

    _getSolarEstimateSelectMeta() {
      const st = this._st('solar_forecast_estimate');
      const current = st && st.state && !['unknown', 'unavailable'].includes(String(st.state))
        ? String(st.state)
        : 'P50 (Expected)';
      const options = (st && st.attributes && Array.isArray(st.attributes.options) && st.attributes.options.length)
        ? st.attributes.options
        : SOLAR_ESTIMATE_OPTIONS;
      return { exists: Boolean(st), current, options };
    }

    _getTabWatchedConfig(tab) {
      const acSig = this._getAdapterHealthSig('dispatcher_sensor');

      if (tab === 'live') {
        const isThreePhase = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.three_phase) : true;
        const maxPhaseKw = isThreePhase
          ? Math.max(Math.abs(this._readKw('phase_l1')), Math.abs(this._readKw('phase_l2')), Math.abs(this._readKw('phase_l3')))
          : Math.abs(this._readKw('home_power'));
        const highPhaseFlag = maxPhaseKw > 5.5 ? '1' : '0';
        const minuteBucket = Math.floor(Date.now() / 60000);
        const extraLoadIds = this._getExtraLoadDefs().map((d) => d.entity);
        const solcastRemIds = this._isSolcastEnabled() ? this._getSolcastRemainingEntityIds() : [];
        const pvStrIds = this._getPvStringWatchedIds();
        return {
          structuralKeys: [
            'dispatcher_enable', 'shadow_mode', 'ess_mode', 'control_scope', 'free_energy_calendar', 'power_down_calendar', 'octoplus_points_entity', 'axle_event_entity', 'smart_slot_sensor', 'free_energy_cap',
            'grid_switch_position', 'simulator_sensor', 'daily_usage_hourly', 'solcast_today',
            'predicted_hp', 'tariff_strategy', 'solar_forecast_estimate', 'dispatcher_sensor', 'overnight_target',
            'battery_capacity', 'apply_learned_battery', 'learned_battery_capacity',
            'ev_status_sensor',
          ],
          fastKeys: [
            'battery_soc', 'battery_power', 'battery_charge_power', 'battery_discharge_power', 'pv_power', 'pv_daily', 'solar_damping_status',
            'home_power', 'heat_pump_power', 'ev_power', 'diverter_power', 'grid_power',
            'grid_import_daily', 'grid_export_daily',
            'net_cost_today', 'actual_spend_today', 'actual_rebate_today', 'verified_30d_savings',
            'active_export_rate', 'active_import_rate', 'standing_charge',
            'phase_l1', 'phase_l2', 'phase_l3',
            'phase_assist_status', 'smart_loads_status',
            'dhw_cylinder_temp', 'indoor_temp', 'active_target_temp',
          ],
          rawIds: [],
          fastRawIds: [...extraLoadIds, ...solcastRemIds, ...pvStrIds],
          extra: `pvsm:${this._pvStringMetric}|lv:${this._liveView}|vl:${this._visualLayout}|hp:${highPhaseFlag}|pe:${this._pendingEssMode || ''}|m:${minuteBucket}|cal:${this._calEvents.length}|fx:${this._flexLastFetchMs}:${this._flexModalOpen ? 1 : 0}:${this._flexPendingLeaveId}:${this._flexBannerShrunkSig}:${this._flexJoinMsg}|tp:${this._tariffPlansLastFetchMs}|ac:${acSig}|ov:${this._ovDrawerOpen ? 1 : 0}:${this._ovPreset}:${this._ovDuration}:${this._ovBoostAction}:${this._ovTargetSoc}:${this._ovReserveSoc}:${this._ovBusy ? 1 : 0}:${this._ovActiveCache ? this._ovActiveCache.expires_at : ''}|sh:${this._shadowBusy ? 1 : 0}:${this._shadowConfirmLive ? 1 : 0}:${this._shadowCache ? `${this._shadowCache.active}:${this._shadowCache.forced}` : ''}|cm:${this._commBusy ? 1 : 0}:${this._commDrawerOpen ? 1 : 0}:${this._commShadowUnlockAsk ? 1 : 0}:${(this._commData && this._commData.session) ? `${this._commData.session.state}:${(this._commData.session.steps || []).map((s) => s.status).join(',')}` : ''}:${this._commStatusMsg}`,
        };
      }

      if (tab === 'agenda') {
        const minuteBucket = Math.floor(Date.now() / 60000);
        return {
          structuralKeys: [
            'simulator_sensor', 'grid_switch_position', 'dispatch_command',
            'tariff_strategy', 'solar_forecast_estimate', 'dispatcher_sensor', 'battery_soc', 'grid_power',
            'battery_capacity', 'max_export_rate', 'apply_learned_battery', 'learned_battery_capacity',
            'daily_usage_hourly', 'solcast_today', 'predicted_hp', 'pv_daily',
            'solar_damping_status', 'heat_pump_power', 'power_down_calendar', 'octoplus_points_entity', 'axle_event_entity', 'flex_auto_join_octoplus',
          ],
          fastKeys: [],
          rawIds: [],
          fastRawIds: [],
          extra: `${this._agendaHorizon}|${this._selectedPairingId}|${this._agendaSelectedIdx}|rm:${this._ratesMode}:${this._ratesHorizon}:${this._ratesFilter}|rs:${this._ratesSections.curve ? 1 : 0}${this._ratesSections.ledger ? 1 : 0}${this._ratesSections.whatif ? 1 : 0}${this._ratesSections.schedule ? 1 : 0}|lg:${this._ledgerView}:${this._ledgerPeriod}:${this._ledgerData ? this._ledgerData.total_days_logged : 0}|wi:${this._wiMode}:${this._wiParamTab}:${this._wiRunning ? 1 : 0}:${this._wiConfirmApply ? 1 : 0}:${this._optRunning ? 1 : 0}:${this._optConfirmApply ? 1 : 0}|an:${this._annRunning ? 1 : 0}:${this._annActiveTask}:${this._annView}:${this._ann2dMode}:${this._ann3dMetric}:${this._annPbConfirm ? 1 : 0}:${this._annYaw.toFixed(2)}:${this._annPitch.toFixed(2)}|pa:${this._paceDrawerOpen ? 1 : 0}|fx:${this._flexDrawerOpen}:${this._flexLastFetchMs}:${this._flexPendingLeaveId}:${this._flexJoinMsg}|tp:${this._tariffPlansLastFetchMs}|m:${minuteBucket}|ac:${acSig}|ov:${this._ovActiveCache ? this._ovActiveCache.expires_at : ''}|sh:${this._shadowBusy ? 1 : 0}:${this._shadowConfirmLive ? 1 : 0}:${this._shadowCache ? `${this._shadowCache.active}:${this._shadowCache.forced}` : ''}|cm:${this._commBusy ? 1 : 0}:${this._commDrawerOpen ? 1 : 0}:${this._commShadowUnlockAsk ? 1 : 0}:${(this._commData && this._commData.session) ? `${this._commData.session.state}:${(this._commData.session.steps || []).map((s) => s.status).join(',')}` : ''}:${this._commStatusMsg}`,
        };
      }

      if (tab === 'rates') {
        const slotBucket = Math.floor(Date.now() / 1800000);
        return {
          structuralKeys: [
            'simulator_sensor', 'dispatcher_sensor', 'yesterday_score', 'verified_30d_savings', 'export_rate_sensor', 'import_rate_sensor',
            'tariff_strategy', 'peak_buy_price', 'inverter_efficiency', 'round_trip_efficiency', 'arbitrage_margin',
            'daily_auto_optimize_strategy', 'strategy_appetite_pct',
          ],
          fastKeys: [],
          rawIds: [],
          fastRawIds: [],
          extra: `${this._ratesMode}|${this._ratesHorizon}|${this._ratesFilter}|${this._selectedPairingId}|tp:${this._tariffPlansLastFetchMs}|s:${slotBucket}|ac:${acSig}|rs:${this._ratesSections.ledger ? 1 : 0}${this._ratesSections.whatif ? 1 : 0}${this._ratesSections.schedule ? 1 : 0}|lg:${this._ledgerView}:${this._ledgerData ? this._ledgerData.total_days_logged : 0}|wi:${this._wiMode}:${this._wiParamTab}:${this._wiRunning ? 1 : 0}:${this._wiConfirmApply ? 1 : 0}:${this._optRunning ? 1 : 0}:${this._optConfirmApply ? 1 : 0}|an:${this._annRunning ? 1 : 0}:${this._annActiveTask}:${this._annView}:${this._ann2dMode}:${this._ann3dMetric}:${this._annPbConfirm ? 1 : 0}:${this._annYaw.toFixed(2)}:${this._annPitch.toFixed(2)}`,
        };
      }

      if (tab === 'solar') {
        const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
        const prefix = baseEid.endsWith('_today') ? baseEid.slice(0, -6) : 'sensor.solcast_pv_forecast_forecast';
        return {
          structuralKeys: [
            'dispatcher_sensor', 'solcast_today', 'solcast_tomorrow', 'solar_damping_status',
            'solar_forecast_estimate', 'damping_write_enable', 'damping_history', 'damping_delta_scale', 'pv_daily',
          ],
          fastKeys: [],
          rawIds: [
            `${prefix}_remaining_today`,
            `${prefix}_day_3`, `${prefix}_day_4`, `${prefix}_day_5`, `${prefix}_day_6`, `${prefix}_day_7`,
            ...this._getPvStringWatchedIds(),
          ],
          fastRawIds: [],
          extra: `ac:${acSig}|pvsm:${this._pvStringMetric}|ss:${this._solarSections.strings ? 1 : 0}${this._solarSections.outlook ? 1 : 0}${this._solarSections.controls ? 1 : 0}:${this._solarAdvOpen ? 1 : 0}`,
        };
      }

      if (tab === 'learning') {
        const csL = this._ctrlSections || {};
        return {
          structuralKeys: [
            'dispatcher_sensor', 'battery_capacity', 'round_trip_efficiency',
            'apply_learned_battery', 'learned_battery_capacity', 'learned_battery_rte',
            'battery_preheat_enable', 'battery_preheat_target_temp', 'battery_preheat_lead_min',
            'smart_load_forecaster', 'load_forecast_scaling', 'load_drift_cap', 'daily_usage_hourly',
            'solar_damping_status', 'damping_write_enable',
          ],
          fastKeys: [],
          rawIds: [],
          fastRawIds: [],
          extra: `ac:${acSig}|lrn:${csL.learning ? 1 : 0}${csL.load ? 1 : 0}${csL.solar_sky ? 1 : 0}|bl:${this._battLearnTab}:${this._curveDir}:${this._curveView}:${this._surfYaw.toFixed(2)}:${this._surfPitch.toFixed(2)}|ll:${this._loadDayView}:${this._loadPlotView}:${this._loadSurfYaw.toFixed(2)}:${this._loadSurfPitch.toFixed(2)}|sd:${this._solarDampTab}:${this._solarDampZoom}:${this._skySurfYaw.toFixed(2)}:${this._skySurfPitch.toFixed(2)}`,
        };
      }

      return {
        structuralKeys: [
          'dispatcher_enable', 'shadow_mode', 'ess_mode', 'control_scope', 'off_grid_idle_enable', 'peak_arbitrage_topup', 'offpeak_charge_mode', 'gentle_offpeak_charging',
          'weekly_balance_enabled', 'manual_rate_override', 'max_grid_charge_soc',
          'apply_learned_battery', 'learned_battery_capacity', 'learned_battery_rte',
          'battery_preheat_enable', 'battery_preheat_target_temp', 'battery_preheat_lead_min',
          'phase_assist_status', 'smart_loads_status', 'main_fuse_amps', 'phase_assist_margin_pct', 'inverter_passthrough_amps', 'inverter_offgrid_limit_kw', 'phase_assist_alerts',
          'smart_load_forecaster', 'load_forecast_scaling', 'load_drift_cap', 'daily_usage_hourly',
          'hp_quarantine', 'tariff_strategy', 'solar_forecast_estimate', 'inverter_grid_mode', 'grid_switch_position', 'battery_min_soc',
          'battery_capacity', 'battery_temperature', 'min_target_soc', 'max_charge_rate', 'max_export_rate', 'free_energy_cap',
          'idle_export_buffer', 'peak_buy_price', 'offpeak_buy_price',
          'flat_export_price', 'standing_charge', 'standing_charge_sensor',
          'import_rate_sensor', 'export_rate_sensor', 'arbitrage_margin', 'battery_wear_cost', 'high_soc_dwell_penalty',
          'inverter_efficiency', 'round_trip_efficiency', 'flex_auto_join_octoplus', 'flex_export_bonus_p', 'octoplus_points_entity', 'simulator_sensor', 'dispatcher_sensor',
        ],
        fastKeys: [],
        rawIds: [],
        fastRawIds: [],
        extra: `ac:${acSig}|pg:${this._pendingGridMode || ''}|cs:${Object.values(this._ctrlSections).map((v) => (v ? 1 : 0)).join('')}|fx:${this._flexLastFetchMs}|bl:${this._battLearnOpen ? 1 : 0}:${this._battLearnTab}:${this._curveDir}:${this._curveView}:${this._surfYaw.toFixed(2)}:${this._surfPitch.toFixed(2)}|ll:${this._loadDayView}:${this._loadPlotView}:${this._loadSurfYaw.toFixed(2)}:${this._loadSurfPitch.toFixed(2)}|sh:${this._shadowBusy ? 1 : 0}:${this._shadowCache ? `${this._shadowCache.active}:${this._shadowCache.forced}` : ''}|cm:${this._commBusy ? 1 : 0}:${this._commDrawerOpen ? 1 : 0}:${this._commShadowUnlockAsk ? 1 : 0}:${(this._commData && this._commData.session) ? `${this._commData.session.state}:${(this._commData.session.steps || []).map((s) => s.status).join(',')}` : ''}:${this._commStatusMsg}|dg:${this._diagBusy ? 1 : 0}:${this._diagData ? `${this._diagData.overall}:${this._diagData.warnings}:${this._diagData.errors}` : ''}:${this._diagMsg}:${this._diagShareMarkdown ? 1 : 0}|`,
      };
    }

    _handleHassRender() {
      if (!this._hass) return;
      if (this._isSliding || this._isEditingInput() || this._isPointerDown) {
        this._pendingHassRender = true;
        return;
      }

      const cfg = this._getTabWatchedConfig(this._activeTab);
      const structSig = `${this._activeTab}||${cfg.extra}||${this._computeWatchedSignature(cfg.structuralKeys, cfg.rawIds)}`;

      if (structSig !== this._lastWatchedSig) {
        this._lastWatchedSig = structSig;
        if (this._activeTab === 'live') {
          this._lastLiveFastSig = this._computeWatchedSignature(cfg.fastKeys, cfg.fastRawIds || []);
        }
        this._render();
        return;
      }

      if (this._activeTab === 'live') {
        const fastSig = this._computeWatchedSignature(cfg.fastKeys, cfg.fastRawIds || []);
        if (fastSig !== this._lastLiveFastSig) {
          this._lastLiveFastSig = fastSig;
          this._updateLiveInPlace();
        }
      }
    }

    getCardSize() {
      return 7;
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
    }

    _getSolarForecastMeta() {
      const sf = (this._wsMeta && this._wsMeta.solar_forecast) || null;
      const feat = (this._wsMeta && this._wsMeta.features) || {};
      const backend = String((sf && sf.backend) || 'solcast').toLowerCase();
      const shortLabel = String((sf && sf.short_label) || (backend === 'solcast' ? 'Solcast' : (backend === 'open_meteo' ? 'Open-Meteo' : (backend === 'forecast_solar' ? 'Forecast.Solar' : 'Solar Forecast'))));
      const caps = (sf && sf.capabilities) || {};
      const isSolcast = backend === 'solcast';
      return {
        backend,
        shortLabel,
        displayName: String((sf && sf.display_name) || shortLabel),
        caveat: String((sf && sf.caveat) || ''),
        enabled: sf && sf.enabled !== undefined
          ? Boolean(sf.enabled)
          : Boolean(feat.solar_forecast !== undefined ? feat.solar_forecast : (feat.solcast !== undefined ? feat.solcast : (this._st('solcast_today') || this._st('solar_damping_status')))),
        isSolcast,
        supportsBands: caps.supports_confidence_bands !== undefined
          ? Boolean(caps.supports_confidence_bands)
          : Boolean(feat.solar_confidence_bands !== undefined ? feat.solar_confidence_bands : isSolcast),
        supportsDampWrite: caps.supports_external_dampening_write !== undefined
          ? Boolean(caps.supports_external_dampening_write)
          : Boolean(feat.solar_dampening_write !== undefined ? feat.solar_dampening_write : isSolcast),
        supportsManualPoll: caps.supports_manual_poll !== undefined
          ? Boolean(caps.supports_manual_poll)
          : Boolean(feat.solar_manual_poll !== undefined ? feat.solar_manual_poll : isSolcast),
        todayKwh: sf && sf.today_kwh !== undefined ? Number(sf.today_kwh) : null,
        tomorrowKwh: sf && sf.tomorrow_kwh !== undefined && sf.tomorrow_kwh !== null ? Number(sf.tomorrow_kwh) : null,
        remainingTodayKwh: sf && sf.remaining_today_kwh !== undefined ? Number(sf.remaining_today_kwh) : null,
        expectedToNowKwh: sf && sf.expected_to_now_kwh !== undefined ? Number(sf.expected_to_now_kwh) : null,
        hourlyRawKwh: sf && Array.isArray(sf.hourly_raw_kwh) ? sf.hourly_raw_kwh : null,
        outlookDays: sf && Array.isArray(sf.outlook_days) ? sf.outlook_days : [],
      };
    }

    _isSolcastEnabled() {
      return this._getSolarForecastMeta().enabled;
    }

    _getOffGridMeta() {
      const feat = (this._wsMeta && this._wsMeta.features) || {};
      const gen = (this._wsMeta && this._wsMeta.offgrid_generator) || null;
      const enabled = Boolean(feat.offgrid_mode || (gen && gen.enabled));
      const rawScene = String((gen && gen.visual_scene) || feat.offgrid_scene || 'home').toLowerCase();
      const scene = enabled && ['home', 'boat', 'campervan'].includes(rawScene) ? rawScene : 'home';
      return { enabled, scene, gen: gen || {} };
    }

    _parseHourlySeries(raw, fallbackVal = 0) {
      const out = new Array(24).fill(fallbackVal);
      if (Array.isArray(raw)) {
        for (let i = 0; i < Math.min(24, raw.length); i++) {
          const v = Number(raw[i]);
          if (Number.isFinite(v)) out[i] = v;
        }
        return out;
      }
      if (raw && typeof raw === 'object') {
        Object.entries(raw).forEach(([k, val]) => {
          const hr = parseInt(k, 10);
          const v = Number(val);
          if (hr >= 0 && hr < 24 && Number.isFinite(v)) out[hr] = v;
        });
      }
      return out;
    }

    _getDampingTelemetry() {
      const rawFactors =
        this._attr('solar_damping_status', 'factors', null) ||
        this._attr('solar_damping_status', 'data', null) ||
        (this._wsMeta && this._wsMeta.damping_factors) ||
        null;

      const rawDeltas =
        this._attr('solar_damping_status', 'deltas', null) ||
        this._attr('solar_damping_status', 'changes', null) ||
        this._attr('solar_damping_status', 'factor_deltas', null) ||
        this._attr('solar_damping_status', 'damping_changes', null) ||
        (this._wsMeta && this._wsMeta.damping_deltas) ||
        null;

      const factors = this._parseHourlySeries(rawFactors, 1.0).map((v) => Math.max(0, Math.min(1, v)));
      const deltas = this._parseHourlySeries(rawDeltas, 0.0);
      return { factors, deltas };
    }

    _getPeakChargeTriggerP(planObj = null) {
      if (planObj && Number.isFinite(Number(planObj.peak_charge_trigger_p)) && Number(planObj.peak_charge_trigger_p) > 0) {
        return Number(planObj.peak_charge_trigger_p);
      }
      const fromSim = Number(this._attr('simulator_sensor', 'peak_charge_trigger_p', NaN));
      if (Number.isFinite(fromSim) && fromSim > 0) return fromSim;
      const peakBuy = this._num('peak_buy_price', 0.3426);
      const peakP = peakBuy < 2.0 ? peakBuy * 100 : peakBuy;
      const invEff = Math.max(0.75, this._num('inverter_efficiency', 0.96));
      const dcRte = Math.max(0.5, this._num('round_trip_efficiency', 0.92));
      const rte = invEff * invEff * dcRte;
      const margin = Math.max(0, this._num('arbitrage_margin', 10));
      const wear = this._num('battery_wear_cost', 0.02);
      const wearP = wear < 1.0 ? wear * 100 : wear;
      return (peakP / rte) * (1 + margin / 100) + wearP;
    }

    async _fetchCalendarEvents(force = false) {
      if (!this._hass || this._wsLoading) return;
      if (!force && this._calFetching) return;
      const calEid = this._config.entities.free_energy_calendar;
      if (!calEid || !this._hass.states[calEid]) return;

      const nowMs = Date.now();
      if (!force && this._calLastFetchMs && nowMs - this._calLastFetchMs < 300000) return;

      this._calFetching = true;
      const now = new Date();
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
      const endHorizon = new Date(startOfDay.getTime() + 7 * 24 * 3600 * 1000);

      try {
        const res = await this._hass.callWS({
          type: 'call_service',
          domain: 'calendar',
          service: 'get_events',
          service_data: {
            entity_id: calEid,
            start_date_time: startOfDay.toISOString(),
            end_date_time: endHorizon.toISOString(),
          },
          return_response: true,
        });
        const respMap = (res && res.response) || res || {};
        const calObj = respMap[calEid];
        this._calEvents = calObj && Array.isArray(calObj.events) ? calObj.events : [];
        this._calLastFetchMs = Date.now();
        this._calFetching = false;
        if (this._activeTab === 'live' && !this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      } catch (e) {
        this._calLastFetchMs = Date.now();
        this._calFetching = false;
      }
    }

    async _fetchTodayHistory(force = false) {
      if (!this._hass || this._wsLoading) return;
      if (!force && this._histFetching) return;

      const socEid = this._config.entities.battery_soc;
      const gridEid = this._config.entities.grid_power;
      const expEid = this._config.entities.dispatcher_sensor;
      const hpEid = this._config.entities.heat_pump_power;
      const exportHistEid = gridEid || expEid;
      const eids = [...new Set([socEid, exportHistEid, hpEid].filter(Boolean))];
      if (!eids.length) return;

      const now = new Date();
      const nowMs = now.getTime();
      if (!force && this._histLastFetchMs && nowMs - this._histLastFetchMs < 60000) return;

      this._histFetching = true;
      const reqId = ++this._histReqId;
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);

      try {
        const res = await this._hass.callWS({
          type: 'history/history_during_period',
          start_time: startOfDay.toISOString(),
          end_time: now.toISOString(),
          entity_ids: eids,
          minimal_response: true,
          no_attributes: true,
        });

        if (reqId !== this._histReqId) return;

        const startMs = startOfDay.getTime();
        if (socEid && res && Array.isArray(res[socEid])) {
          const pts = [];
          res[socEid].forEach((item) => {
            const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
            const val = parseFloat(item.s !== undefined ? item.s : item.state);
            if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) {
              pts.push([Math.max(startMs, rawTs), val]);
            }
          });
          this._actualSocPts = pts;
        }

        if (gridEid && res && Array.isArray(res[gridEid])) {
          const gState = this._hass.states[gridEid];
          const gUnit = String((gState && gState.attributes && gState.attributes.unit_of_measurement) || '').trim().toLowerCase();
          const toGridKw = (v) => (gUnit === 'kw' ? v : gUnit === 'w' ? v / 1000 : Math.abs(v) > 50 ? v / 1000 : v);
          const rawPts = [];
          res[gridEid].forEach((item) => {
            const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
            const raw = parseFloat(item.s !== undefined ? item.s : item.state);
            if (Number.isFinite(rawTs) && Number.isFinite(raw) && rawTs <= nowMs) {
              const expKw = Math.max(0, -toGridKw(raw));
              rawPts.push([Math.max(startMs, rawTs), expKw < 0.05 ? 0 : expKw]);
            }
          });
          const pts = [];
          for (let i = 0; i < rawPts.length; i++) {
            const pt = rawPts[i];
            if (i === 0 || i === rawPts.length - 1) {
              pts.push(pt);
            } else {
              const prev = pts[pts.length - 1];
              if ((pt[0] - prev[0]) >= 60000 || Math.abs(pt[1] - prev[1]) >= 0.25) {
                pts.push(pt);
              }
            }
          }
          this._actualExportPts = pts;
        } else if (expEid && res && Array.isArray(res[expEid])) {
          const pts = [];
          res[expEid].forEach((item) => {
            const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
            const val = parseFloat(item.s !== undefined ? item.s : item.state);
            if (Number.isFinite(rawTs) && Number.isFinite(val) && rawTs <= nowMs) {
              pts.push([Math.max(startMs, rawTs), Math.max(0, val)]);
            }
          });
          this._actualExportPts = pts;
        }

        if (hpEid && res && Array.isArray(res[hpEid])) {
          const hpState = this._hass.states[hpEid];
          const unit = String((hpState && hpState.attributes && hpState.attributes.unit_of_measurement) || '').trim().toLowerCase();
          const toKw = (v) => (unit === 'kw' ? v : unit === 'w' ? v / 1000 : Math.abs(v) > 50 ? v / 1000 : v);
          const hpPts = [];
          res[hpEid].forEach((item) => {
            const rawTs = item.lu ? item.lu * 1000 : new Date(item.last_updated || item.last_changed).getTime();
            const raw = parseFloat(item.s !== undefined ? item.s : item.state);
            if (Number.isFinite(rawTs) && Number.isFinite(raw) && rawTs <= nowMs) {
              hpPts.push([Math.max(startMs, rawTs), Math.max(0, toKw(raw))]);
            }
          });
          const hpArr = new Array(24).fill(0);
          for (let i = 0; i < hpPts.length; i++) {
            let cur = Math.max(startMs, hpPts[i][0]);
            const segEndAll = Math.min(nowMs, i + 1 < hpPts.length ? hpPts[i + 1][0] : nowMs);
            const kw = hpPts[i][1];
            if (kw <= 0 || cur >= segEndAll) continue;
            while (cur < segEndAll) {
              const d = new Date(cur);
              const hr = d.getHours();
              const nextHr = new Date(d.getFullYear(), d.getMonth(), d.getDate(), hr + 1, 0, 0, 0).getTime();
              const chunkEnd = Math.min(segEndAll, nextHr);
              if (chunkEnd <= cur) break;
              hpArr[hr] += kw * ((chunkEnd - cur) / 3600000);
              cur = chunkEnd;
            }
          }
          this._hpHourlyArr = hpArr;
        }

        this._histLastFetchMs = Date.now();
        this._histFetching = false;
        if ((this._activeTab === 'live' || this._activeTab === 'agenda') && !this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      } catch (e) {
        if (reqId === this._histReqId) this._histFetching = false;
      }
    }

    async _fetchHourlySolar(force = false) {
      if (!this._hass || this._wsLoading) return;
      if (!force && this._solarFetching) return;
      const pvDailyEid = this._config.entities.pv_daily;
      if (!pvDailyEid) return;

      const now = new Date();
      const nowMs = now.getTime();
      if (!force && this._solarLastFetchMs && nowMs - this._solarLastFetchMs < 300000 && this._solarFetchedHour === now.getHours()) return;

      this._solarFetching = true;
      const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
      const endOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59);

      try {
        const stats = await this._hass.callWS({
          type: 'recorder/statistics_during_period',
          start_time: startOfDay.toISOString(),
          end_time: endOfDay.toISOString(),
          statistic_ids: [pvDailyEid],
          period: 'hour',
          types: ['change', 'state'],
        });

        const arr = new Array(24).fill(0);
        const list = (stats && stats[pvDailyEid]) || [];
        let latestStatState = 0;
        let latestStatHour = -1;

        list.forEach((entry) => {
          const dt = new Date(entry.start);
          if (dt.getDate() === now.getDate()) {
            const hr = dt.getHours();
            const chg = Number(entry.change);
            if (Number.isFinite(chg) && chg >= 0) arr[hr] = chg;
            if (entry.state !== undefined && entry.state !== null && hr >= latestStatHour) {
              latestStatHour = hr;
              latestStatState = Number(entry.state) || 0;
            }
          }
        });

        const curHr = now.getHours();
        const liveDaily = this._getPvDailyKwh();
        if (latestStatHour < curHr && liveDaily >= latestStatState) {
          arr[curHr] = Math.max(0, liveDaily - latestStatState);
        }

        this._solarHourlyArr = arr;
        this._solarLastFetchMs = Date.now();
        this._solarFetchedHour = curHr;
        this._solarFetching = false;
        if ((this._activeTab === 'live' || this._activeTab === 'agenda') && !this._isSliding && !this._isPointerDown) {
          this._lastWatchedSig = '';
          this._handleHassRender();
        }
      } catch (e) {
        this._solarFetching = false;
      }
    }

    _formatPower(val, unitHint = 'W') {
      const num = Number(val || 0);
      if (!Number.isFinite(num)) return '0 W';
      if (unitHint === 'kW') return this._fmtWattsOrKw(num, 2);
      const abs = Math.abs(num);
      if (abs >= 1000) return `${(abs / 1000).toFixed(2)} kW`;
      return `${Math.round(abs)} W`;
    }

    _formatCompactKw(kw) {
      const abs = Math.abs(kw);
      if (abs < 0.025) return '0 W';
      if (abs < 1.0) return `${Math.round(abs * 1000)} W`;
      return `${abs.toFixed(2)} kW`;
    }

    _formatDemandPartKw(kw) {
      return this._fmtWattsOrKw(kw, 2);
    }

    _formatGridFlow(gridKw) {
      const absW = Math.abs(gridKw * 1000);
      if (absW < 25) return { text: '0 W', colorClass: 'teal' };
      const mag = absW >= 1000 ? `${Math.abs(gridKw).toFixed(2)} kW` : `${Math.round(absW)} W`;
      if (gridKw < 0) return { text: `${mag} Out`, colorClass: 'green' };
      return { text: `${mag} In`, colorClass: 'red' };
    }

    _formatSignedGBP(v) {
      return this._formatSignedMoney(v, 2, false);
    }

    _getStandingChargeGbp() {
      const st = this._st('standing_charge');
      if (st && st.state !== 'unknown' && st.state !== 'unavailable') {
        const raw = parseFloat(String(st.state).replace(/[£$€]/g, ''));
        if (Number.isFinite(raw) && raw >= 0) return raw >= 5.0 ? raw / 100 : raw;
      }
      const fromAttr = Number(this._attr('actual_spend_today', 'standing_charge_gbp', NaN));
      return Number.isFinite(fromAttr) && fromAttr >= 0 ? fromAttr : 0;
    }

    _getBatteryVariance() {
      const socPts =
        this._attr('simulator_sensor', 'active_soc', null) ||
        this._attr('simulator_sensor', 't3_soc', []) ||
        [];

      const rawSoc = this._num('battery_soc', NaN);
      const hasValidSoc = Number.isFinite(rawSoc) && rawSoc >= 0 && rawSoc <= 100;
      const actualSoc = hasValidSoc ? Math.min(100, Math.max(0, rawSoc)) : null;
      const capKwh = this._getEffectiveBatteryCapacityKwh();
      const nowMs = Date.now();

      let planSocNow = null;
      for (let i = 0; i < socPts.length; i++) {
        const pt = socPts[i];
        if (!Array.isArray(pt)) continue;
        const st = pt[0];
        const et = i + 1 < socPts.length ? socPts[i + 1][0] : st + 1800000;
        if (nowMs >= st && nowMs < et) {
          const s0 = Number(pt[1]);
          const s1 = i + 1 < socPts.length ? Number(socPts[i + 1][1]) : s0;
          const frac = Math.max(0, Math.min(1, (nowMs - st) / (et - st)));
          planSocNow = s0 + frac * (s1 - s0);
          break;
        }
      }

      if (planSocNow === null) {
        const fallbackPlan = this._attr('dispatcher_sensor', 'planned_soc', null);
        if (fallbackPlan !== null) planSocNow = Number(fallbackPlan);
      }

      if (planSocNow === null || !Number.isFinite(planSocNow)) {
        return { actualSoc, planSocNow: null, deltaPct: 0, deltaKwh: 0, status: 'neutral' };
      }

      if (actualSoc === null) {
        return { actualSoc: null, planSocNow, deltaPct: 0, deltaKwh: 0, status: 'neutral' };
      }

      const deltaPct = actualSoc - planSocNow;
      const deltaKwh = (deltaPct / 100) * capKwh;
      const status = deltaPct >= 0.5 ? 'ahead' : deltaPct <= -0.5 ? 'behind' : 'neutral';
      return { actualSoc, planSocNow, deltaPct, deltaKwh, status };
    }

    _demandTileStyles() {
      return `

      /* What-If Simulator & Strategy Optimizer Styles */
      .wi-badge {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 3px 9px;
        border-radius: 999px;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 0.4px;
        background: rgba(0, 188, 212, 0.14);
        color: var(--giq-teal-txt);
        border: 1px solid rgba(77, 208, 225, 0.34);
      }
      .wi-badge-hyp {
        background: rgba(179, 136, 255, 0.14);
        color: var(--giq-purple-txt);
        border-color: rgba(179, 136, 255, 0.35);
      }
      .wi-presets {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: 8px 0 10px;
      }
      .wi-preset-btn {
        background: var(--giq-surf-2);
        color: var(--giq-text-hi);
        border: 1px solid var(--giq-surf-3);
        border-radius: 999px;
        padding: 4px 10px;
        font-size: 11px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.15s ease;
      }
      .wi-preset-btn:hover {
        background: rgba(0, 229, 255, 0.14);
        border-color: rgba(0, 229, 255, 0.4);
        color: var(--giq-ink);
      }
      .wi-action-row {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px;
        margin-top: 10px;
      }
      .wi-run-btn {
        background: linear-gradient(135deg, #00acc1, #00838f);
        color: var(--giq-ink);
        border: none;
        border-radius: 9px;
        padding: 8px 14px;
        font-size: 12px;
        font-weight: 700;
        cursor: pointer;
      }
      .wi-run-btn:disabled { opacity: 0.55; cursor: wait; }
      .wi-apply-btn {
        background: rgba(76, 175, 80, 0.18);
        color: var(--giq-green-txt);
        border: 1px solid rgba(105, 240, 174, 0.42);
        border-radius: 9px;
        padding: 7px 13px;
        font-size: 12px;
        font-weight: 700;
        cursor: pointer;
      }
      .wi-apply-btn:disabled { opacity: 0.4; cursor: not-allowed; }
      .wi-confirm-box {
        margin-top: 10px;
        padding: 10px 12px;
        border-radius: 10px;
        background: rgba(255, 193, 7, 0.11);
        border: 1px solid rgba(255, 193, 7, 0.42);
        font-size: 11.5px;
        line-height: 1.45;
      }
      .wi-confirm-actions {
        display: flex;
        gap: 8px;
        margin-top: 8px;
        flex-wrap: wrap;
      }
      .wi-confirm-yes {
        background: #2e7d32;
        color: var(--giq-ink);
        border: none;
        border-radius: 7px;
        padding: 6px 12px;
        font-size: 11.5px;
        font-weight: 700;
        cursor: pointer;
      }
      .wi-confirm-no {
        background: var(--giq-surf-2);
        color: var(--giq-ink);
        border: 1px solid var(--giq-surf-3);
        border-radius: 7px;
        padding: 6px 12px;
        font-size: 11.5px;
        font-weight: 600;
        cursor: pointer;
      }
      .wi-diff-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 5px;
        margin-top: 6px;
      }
      .wi-diff-chip {
        padding: 3px 8px;
        border-radius: 6px;
        font-size: 11px;
        font-weight: 600;
        background: rgba(76, 175, 80, 0.16);
        color: var(--giq-green-txt);
        border: 1px solid rgba(129, 199, 132, 0.32);
      }

      .wi-prog-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 5px 11px;
        border-radius: 999px;
        font-size: 11.5px;
        font-weight: 700;
        background: rgba(0, 229, 255, 0.13);
        color: var(--giq-teal-txt);
        border: 1px solid rgba(77, 208, 225, 0.36);
      }
      .wi-prog-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #00e5ff;
        box-shadow: 0 0 8px #00e5ff;
        animation: pulse 1.1s infinite ease-in-out;
      }
      .sky-intro {
        margin: 0 0 8px;
        padding: 8px 10px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
      }
      .sky-intro-title {
        font-size: 12px;
        font-weight: 700;
        color: var(--giq-ink);
        margin-bottom: 2px;
      }
      .sky-intro-sub {
        font-size: 11px;
        line-height: 1.4;
        color: var(--giq-text-mid);
      }
      .wi-brain-card {
        margin-top: 10px;
        cursor: default;
      }

      /* 12-Month Annual ROI, Playbook & Tournament Styles */
      .ann-subpanel {
        margin-top: 12px;
        padding: 10px 12px;
        border-radius: 11px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
      }
      .ann-subhead {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-bottom: 8px;
      }
      .ann-subtitle {
        font-size: 12px;
        font-weight: 700;
        letter-spacing: 0.3px;
        color: var(--giq-ink);
      }
      .ann-tbl-wrap {
        width: 100%;
        overflow-x: auto;
      }
      .ann-tbl {
        width: 100%;
        border-collapse: collapse;
        font-size: 11px;
      }
      .ann-tbl th {
        text-align: left;
        padding: 5px 7px;
        font-size: 9.5px;
        text-transform: uppercase;
        letter-spacing: 0.4px;
        color: var(--giq-text-lo);
        border-bottom: 1px solid var(--giq-surf-3);
        white-space: nowrap;
      }
      .ann-tbl td {
        padding: 6px 7px;
        border-bottom: 1px solid var(--giq-surf-2);
        white-space: nowrap;
      }
      .ann-tbl tr.ann-row-hi {
        background: rgba(0, 229, 255, 0.08);
      }
      .ann-del-btn {
        background: transparent;
        border: 1px solid rgba(239, 83, 80, 0.35);
        color: var(--giq-red-txt);
        border-radius: 5px;
        padding: 2px 6px;
        font-size: 10px;
        cursor: pointer;
      }
      .ann-season-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
        gap: 8px;
      }
      .ann-season-card {
        padding: 9px 10px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
      }
      .ann-season-card.cur {
        border-color: rgba(77, 208, 225, 0.52);
        background: rgba(0, 188, 212, 0.08);
      }
      .ann-vs-row {
        display: flex;
        align-items: center;
        gap: 8px;
        margin: 5px 0;
        font-size: 11px;
      }
      .ann-vs-lbl { width: 155px; flex-shrink: 0; color: var(--giq-text-mid); }
      .ann-vs-track {
        flex: 1;
        height: 9px;
        border-radius: 999px;
        background: var(--giq-surf-2);
        overflow: hidden;
      }
      .ann-vs-fill { height: 100%; border-radius: 999px; }
      .ann-vs-val { width: 68px; text-align: right; font-weight: 700; flex-shrink: 0; }
      .ann-save-inp {
        background: var(--giq-input-bg);
        border: 1px solid var(--giq-surf-3);
        border-radius: 7px;
        color: var(--giq-ink);
        padding: 5px 8px;
        font-size: 11px;
        width: 170px;
      }




      /* Verified Daily Savings & Hindsight Score Ledger (v0.8.0-beta.23) */
      .lg-grade-badge {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 28px;
        padding: 2px 7px;
        border-radius: 99px;
        font-size: 11px;
        font-weight: 800;
        margin-left: 5px;
      }
      .lg-grade-a { background: rgba(105, 240, 174, 0.18); color: #69f0ae; border: 1px solid rgba(105, 240, 174, 0.45); }
      .lg-grade-b { background: rgba(77, 208, 225, 0.18); color: var(--giq-teal-txt); border: 1px solid rgba(77, 208, 225, 0.45); }
      .lg-grade-c { background: rgba(255, 213, 79, 0.18); color: var(--giq-amber-txt); border: 1px solid rgba(255, 213, 79, 0.45); }
      .lg-grade-d { background: rgba(255, 138, 128, 0.18); color: var(--giq-red-txt); border: 1px solid rgba(255, 138, 128, 0.45); }
      .lg-grade-sh { background: rgba(179, 136, 255, 0.20); color: var(--giq-purple-txt); border: 1px solid rgba(179, 136, 255, 0.50); }
      .lg-table-wrap { overflow-x: auto; margin-top: 8px; }
      .lg-table { width: 100%; border-collapse: collapse; font-size: 11px; }
      .lg-table th {
        text-align: left;
        padding: 6px 7px;
        color: var(--giq-text-lo);
        border-bottom: 1px solid var(--giq-surf-3);
        font-weight: 600;
        white-space: nowrap;
      }
      .lg-table td {
        padding: 6px 7px;
        border-bottom: 1px solid var(--giq-surf-2);
        color: var(--giq-text-hi);
        white-space: nowrap;
      }
      .lg-watchdog-banner {
        margin-top: 10px;
        padding: 9px 11px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-3);
        font-size: 11.5px;
        color: var(--giq-text-hi);
      }
      .lg-watchdog-banner.switch-alert {
        background: rgba(105, 240, 174, 0.10);
        border-color: rgba(105, 240, 174, 0.45);
      }
      .lg-hero-box {
        padding: 14px 16px;
        border-radius: 14px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-bdr-1);
        margin-bottom: 10px;
      }
      .lg-hero-lbl { font-size: 12px; font-weight: 700; color: var(--giq-text-mid); margin-bottom: 4px; }
      .lg-hero-val { font-size: 30px; font-weight: 850; line-height: 1.1; color: var(--giq-green-txt); letter-spacing: -0.02em; }
      .lg-hero-val.neg { color: var(--giq-red-txt); }
      .lg-hero-sub { font-size: 12px; color: var(--giq-text-mid); margin-top: 5px; }
      .lg-hero-meta { font-size: 11px; color: var(--giq-text-lo); margin-top: 3px; }
      .lg-grid-2x3 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; margin-bottom: 12px; }
      @container (max-width: 380px) { .lg-grid-2x3 { grid-template-columns: 1fr; } }
      .lg-card {
        padding: 11px 13px;
        border-radius: 12px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-bdr-1);
      }
      .lg-card-lbl { font-size: 11px; font-weight: 700; color: var(--giq-text-mid); margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.03em; }
      .lg-card-val { font-size: 20px; font-weight: 800; color: var(--giq-ink); line-height: 1.15; }
      .lg-card-val.green { color: var(--giq-green-txt); }
      .lg-card-val.cyan { color: var(--giq-cyan-txt); }
      .lg-card-val.red { color: var(--giq-red-txt); }
      .lg-card-sub { font-size: 11px; color: var(--giq-text-lo); margin-top: 4px; }
      .lg-bars-box { padding: 12px 14px; border-radius: 12px; background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); margin-bottom: 12px; }
      .lg-sec-title { font-size: 12.5px; font-weight: 800; color: var(--giq-ink); margin-bottom: 9px; }
      .lg-bar-row { margin-bottom: 9px; }
      .lg-bar-row:last-of-type { margin-bottom: 4px; }
      .lg-bar-top { display: flex; justify-content: space-between; align-items: baseline; font-size: 12px; color: var(--giq-text-mid); margin-bottom: 4px; }
      .lg-bar-top strong { color: var(--giq-ink); font-weight: 800; }
      .lg-bar-track { height: 7px; border-radius: 999px; background: var(--giq-surf-2); overflow: hidden; }
      .lg-bar-fill { height: 100%; border-radius: 999px; transition: width 0.3s ease; }
      .lg-bar-fill.svt { background: #14b8a6; }
      .lg-bar-fill.timer { background: #38bdf8; }
      .lg-bar-fill.actual { background: #22c55e; }
      .lg-bar-note { font-size: 10.5px; color: var(--giq-text-lo); margin-top: 6px; }
      .lg-period-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
      @container (max-width: 420px) { .lg-period-grid { grid-template-columns: 1fr; } }
      .lg-period-tile { padding: 10px 12px; border-radius: 11px; background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); }
      .lg-period-lbl { font-size: 11px; font-weight: 700; color: var(--giq-text-lo); }
      .lg-period-val { font-size: 16px; font-weight: 800; color: var(--giq-ink); margin-top: 3px; }
      .lg-period-val.muted { font-size: 12.5px; font-weight: 600; color: var(--giq-text-lo); }
      .lg-cum-wrap { padding: 12px 14px; border-radius: 12px; background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); margin-bottom: 10px; }
      .lg-cum-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
      .lg-disclose-btn {
        width: 100%;
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 9px 12px;
        border-radius: 10px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-bdr-1);
        color: var(--giq-ink);
        font-size: 12px;
        font-weight: 700;
        cursor: pointer;
        font-family: inherit;
        margin-top: 8px;
        text-align: left;
      }
      .lg-disclose-btn:hover { background: var(--giq-surf-2); }
      .lg-disclose-body {
        padding: 10px 12px;
        border-radius: 0 0 10px 10px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-bdr-1);
        border-top: none;
        font-size: 11.5px;
        color: var(--giq-text-mid);
        line-height: 1.5;
      }
      .giq-support-strip {
        margin-top: 10px;
        padding: 8px 11px;
        border-radius: 9px;
        background: rgba(16,185,129,0.06);
        border: 1px solid rgba(16,185,129,0.22);
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        font-size: 11.5px;
        color: var(--giq-text-mid);
        line-height: 1.4;
      }
      .giq-support-strip a, .giq-ctrl-footer a {
        color: var(--giq-cyan-txt);
        text-decoration: none;
        font-weight: 600;
      }
      .giq-support-strip a:hover, .giq-ctrl-footer a:hover { text-decoration: underline; }
      .giq-support-dismiss {
        background: transparent;
        border: none;
        color: var(--giq-text-lo);
        cursor: pointer;
        font-size: 15px;
        line-height: 1;
        padding: 2px 5px;
        border-radius: 6px;
        flex: 0 0 auto;
      }
      .giq-support-dismiss:hover { background: var(--giq-surf-2); color: var(--giq-ink); }
      .giq-ctrl-footer {
        margin-top: 12px;
        padding: 8px 4px 2px;
        border-top: 1px solid var(--giq-bdr-1);
        font-size: 11px;
        color: var(--giq-text-lo);
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 6px 12px;
      }


      /* 2-Minute Hardware Commissioning Scorecard & Charge-Only Mode (v0.8.0-beta.26) */
      .ctrl-grid-3 > .toggle-card, .ctrl-grid-3 > .ctrl-box { height: 100%; box-sizing: border-box; }
      .cm-panel {
        margin-top: 10px;
        padding: 12px 14px;
        border-radius: 12px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-3);
      }
      .cm-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
      .cm-title { font-size: 13px; font-weight: 700; color: var(--giq-text-hi); }
      .cm-pills { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
      .cm-badge {
        display: inline-flex; align-items: center; gap: 5px;
        padding: 3px 9px; border-radius: 99px; font-size: 11px; font-weight: 700;
        background: var(--giq-surf-2); color: var(--giq-text-hi);
        border: 1px solid var(--giq-surf-3);
      }
      .cm-badge.ok { background: rgba(105, 240, 174, 0.16); color: #69f0ae; border-color: rgba(105, 240, 174, 0.45); }
      .cm-badge.warn { background: rgba(255, 213, 79, 0.16); color: var(--giq-amber-txt); border-color: rgba(255, 213, 79, 0.45); }
      .cm-badge.fail { background: rgba(255, 138, 128, 0.16); color: var(--giq-red-txt); border-color: rgba(255, 138, 128, 0.45); }
      .cm-step-list { margin-top: 10px; display: flex; flex-direction: column; gap: 6px; }
      .cm-step {
        padding: 8px 10px; border-radius: 8px; font-size: 11.5px;
        background: var(--giq-surf-1); border: 1px solid var(--giq-surf-2);
        transition: background 0.25s ease, border-color 0.25s ease;
      }
      .cm-step.st-passed, .cm-step.st-confirmed {
        background: rgba(46, 204, 113, 0.12);
        border-color: rgba(105, 240, 174, 0.48);
      }
      .cm-step.st-passed .cm-step-status, .cm-step.st-confirmed .cm-step-status { color: var(--giq-green-txt); opacity: 1; font-weight: 700; }
      .cm-step.st-running {
        background: rgba(0, 188, 212, 0.11);
        border-color: rgba(132, 255, 255, 0.55);
      }
      .cm-step.st-running .cm-step-status { color: var(--giq-teal-txt); opacity: 1; font-weight: 700; }
      .cm-step.st-failed, .cm-step.st-failed_overridden {
        background: rgba(244, 67, 54, 0.12);
        border-color: rgba(255, 138, 128, 0.52);
      }
      .cm-step.st-failed .cm-step-status, .cm-step.st-failed_overridden .cm-step-status { color: var(--giq-red-txt); opacity: 1; font-weight: 700; }
      .cm-step.st-awaiting_confirm, .cm-step.st-awaiting_opt_in {
        background: rgba(255, 193, 7, 0.10);
        border-color: rgba(255, 213, 79, 0.50);
      }
      .cm-step.st-skipped { opacity: 0.72; }
      .cm-step-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-weight: 600; }
      .cm-step-ev { margin-top: 4px; color: var(--giq-text-mid); line-height: 1.38; }
      .cm-step-diag { margin-top: 4px; color: var(--giq-amber-txt); font-size: 11px; }
      .cm-actions { margin-top: 8px; display: flex; gap: 8px; flex-wrap: wrap; }
      .cm-btn {
        padding: 6px 12px; border-radius: 8px; font-size: 11.5px; font-weight: 700; cursor: pointer;
        border: 1px solid rgba(77, 208, 225, 0.45); background: rgba(77, 208, 225, 0.15); color: var(--giq-teal-txt);
      }
      .cm-btn.green { border-color: rgba(105, 240, 174, 0.5); background: rgba(105, 240, 174, 0.16); color: #69f0ae; }
      .cm-btn.warn { border-color: rgba(255, 213, 79, 0.5); background: rgba(255, 213, 79, 0.16); color: var(--giq-amber-txt); }
      .cm-btn.red { border-color: rgba(255, 138, 128, 0.5); background: rgba(255, 138, 128, 0.16); color: var(--giq-red-txt); }
      .cm-guide-link {
        display: inline-flex; align-items: center; gap: 4px; margin-top: 8px;
        font-size: 11px; font-weight: 600; color: var(--giq-teal-txt); text-decoration: none; opacity: 0.9;
      }
      .cm-guide-link:hover { text-decoration: underline; opacity: 1; }

      /* Shadow Mode (Read-Only Learning & Paper-Trading) Banner */
      .sh-banner {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        gap: 10px;
        padding: 12px 14px;
        margin-bottom: 10px;
        border-radius: 12px;
        background: linear-gradient(135deg, rgba(124, 77, 255, 0.20), rgba(0, 188, 212, 0.12));
        border: 1px solid rgba(179, 136, 255, 0.50);
      }
      .sh-banner-left { display: flex; align-items: flex-start; gap: 10px; width: 100%; min-width: 0; }
      .sh-banner-left > div { flex: 1; min-width: 0; }
      .sh-banner-ico { font-size: 19px; flex-shrink: 0; margin-top: 1px; }
      .sh-banner-title { font-size: 13px; font-weight: 700; color: var(--giq-purple-txt); line-height: 1.3; }
      .sh-banner-sub { font-size: 11.5px; color: var(--giq-text-mid); margin-top: 3px; line-height: 1.42; word-break: normal; }
      .sh-prog-track {
        height: 5px;
        width: 100%;
        max-width: 280px;
        border-radius: 99px;
        background: var(--giq-surf-3);
        margin-top: 7px;
        overflow: hidden;
      }
      .sh-prog-fill {
        height: 100%;
        border-radius: 99px;
        background: linear-gradient(90deg, #b388ff, #4dd0e1);
      }
      .sh-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; width: 100%; }
      .sh-live-btn {
        background: rgba(105, 240, 174, 0.16);
        border: 1px solid rgba(105, 240, 174, 0.50);
        color: var(--giq-green-txt);
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 11px;
        font-weight: 700;
        cursor: pointer;
      }
      .sh-warn-btn {
        background: rgba(255, 193, 7, 0.16);
        border: 1px solid rgba(255, 193, 7, 0.50);
        color: var(--giq-amber-txt);
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 11px;
        font-weight: 700;
        cursor: pointer;
      }

      /* Timed Plan Overrides & Quick Presets (v0.8.0-beta.17) */
      .ov-banner {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        padding: 10px 12px;
        margin-bottom: 10px;
        border-radius: 11px;
        background: linear-gradient(135deg, rgba(255, 179, 0, 0.16), rgba(0, 188, 212, 0.12));
        border: 1px solid rgba(255, 193, 7, 0.45);
      }
      .ov-banner-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
      .ov-banner-ico { font-size: 19px; flex-shrink: 0; }
      .ov-banner-title { font-size: 12.5px; font-weight: 700; color: var(--giq-amber-txt); }
      .ov-banner-sub { font-size: 11px; color: var(--giq-text-mid); margin-top: 2px; line-height: 1.35; }
      .ov-cancel-btn {
        background: rgba(239, 83, 80, 0.16);
        border: 1px solid rgba(239, 83, 80, 0.45);
        color: var(--giq-orange-txt);
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 11px;
        font-weight: 700;
        cursor: pointer;
        flex-shrink: 0;
      }
      .ov-preset-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(128px, 1fr));
        gap: 7px;
        margin-bottom: 10px;
      }
      .ov-preset-btn {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 2px;
        padding: 8px 9px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-3);
        color: #e8eaed;
        cursor: pointer;
        text-align: left;
      }
      .ov-preset-btn.active {
        background: rgba(0, 229, 255, 0.12);
        border-color: rgba(77, 208, 225, 0.55);
      }
      .ov-preset-name { font-size: 11.5px; font-weight: 700; }
      .ov-preset-hint { font-size: 10px; color: var(--giq-text-lo); }
      .ov-dur-row {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: wrap;
        margin: 6px 0 8px;
      }

      .wi-brain-card:hover {
        transform: none;
        border-color: var(--giq-surf-3);
      }

      .wi-diff-skip {
        background: rgba(179, 136, 255, 0.12);
        color: var(--giq-purple-txt);
        border-color: rgba(179, 136, 255, 0.30);
      }

      /* 3D Battery Rate Surface & Logbook Styles */
      .bl-toolbar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-bottom: 8px;
      }
      .surf-wrap {
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        border-radius: 11px;
        padding: 8px 10px;
        cursor: grab;
        user-select: none;
        touch-action: none;
      }
      .surf-wrap:active { cursor: grabbing; }
      .surf-svg {
        width: 100%;
        max-height: 255px;
        display: block;
      }
      .surf-caption {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        font-size: 10.5px;
        color: var(--giq-text-mid);
        margin-top: 4px;
      }
      .hm-table {
        width: 100%;
        border-collapse: collapse;
        font-size: 11px;
        text-align: center;
      }
      .hm-table th {
        padding: 5px 4px;
        font-size: 9.5px;
        color: var(--giq-text-mid);
        background: var(--giq-surf-1);
      }
      .hm-row-lbl {
        text-align: left !important;
        padding: 5px 7px;
        font-weight: 700;
        font-size: 10.5px;
        white-space: nowrap;
        background: var(--giq-surf-1);
      }
      .hm-cell {
        padding: 6px 4px;
        border: 1px solid rgba(17, 19, 24, 0.65);
        color: var(--giq-ink);
        font-variant-numeric: tabular-nums;
      }
      .hm-cell small {
        display: block;
        font-size: 8.5px;
        opacity: 0.85;
      }
      .hm-cell.hm-learned {
        box-shadow: inset 0 0 0 1.5px var(--giq-text-mid);
      }
      .bl-meta-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
        gap: 7px;
        margin-bottom: 9px;
      }
      .bl-meta-item {
        padding: 7px 9px;
        border-radius: 9px;
        background: var(--giq-surf-1);
        border: 1px solid var(--giq-surf-2);
        display: flex;
        flex-direction: column;
        gap: 2px;
      }
      .bl-meta-item span {
        font-size: 10px;
        color: var(--giq-text-lo);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .bl-meta-item strong {
        font-size: 12px;
        color: var(--giq-text-hi);
      }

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
          container-name: gridiq-card;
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
          padding: 5px 9px;
          font-size: 12px;
          white-space: nowrap;
          flex-shrink: 0;
        }
        .card-body,
        .live-layout,
        .live-left,
        .live-right,
        .live-cockpit,
        .hero-card,
        .stats-grid,
        .stats-grid-4,
        .ctrl-grid-3,
        .sliders-grid-3,
        .stat-tile,
        .cal-strip,
        .cal-body,
        .brain-card,
        .brain-text,
        .pace-drawer,
        .pace-grid,
        .pace-cell,
        .chart-card,
        .vm-card,
        .toggle-card,
        .ctrl-box,
        .alert,
        .alert-body {
          min-width: 0;
          max-width: 100%;
          box-sizing: border-box;
        }
        .live-cockpit {
          display: flex;
          flex-direction: column;
          gap: 12px;
        }
        .live-layout {
          grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
        }
        .stats-grid {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .tariff-compare-grid {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(158px, 1fr));
          gap: 8px;
          margin-bottom: 12px;
        }
        .tariff-card {
          position: relative;
          display: flex;
          flex-direction: column;
          gap: 4px;
          padding: 10px 11px;
          border-radius: 13px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-3);
          cursor: pointer;
          transition: border-color 0.18s ease, background 0.18s ease, transform 0.12s ease;
          text-align: left;
          color: inherit;
          font: inherit;
          min-width: 0;
        }
        .tariff-card:hover {
          background: var(--giq-surf-2);
          border-color: var(--giq-bdr-2);
        }
        .tariff-card.tc-best {
          background: rgba(0, 230, 118, 0.075);
          border-color: rgba(0, 230, 118, 0.42);
        }
        .tariff-card.tc-selected {
          box-shadow: 0 0 0 1.5px rgba(66, 165, 245, 0.85), 0 4px 16px rgba(0, 0, 0, 0.28);
          border-color: rgba(66, 165, 245, 0.9);
        }
        .tariff-card.tc-best.tc-selected {
          box-shadow: 0 0 0 1.5px rgba(0, 230, 118, 0.9), 0 4px 16px rgba(0, 230, 118, 0.18);
          border-color: #00E676;
        }
        .tc-top {
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 6px;
        }
        .tc-name {
          font-size: 12px;
          font-weight: 600;
          line-height: 1.25;
          color: var(--giq-text-hi);
          overflow-wrap: anywhere;
        }
        .tc-badges {
          display: flex;
          flex-wrap: wrap;
          gap: 4px;
          flex-shrink: 0;
        }
        .tc-pill {
          font-size: 9.5px;
          font-weight: 700;
          letter-spacing: 0.03em;
          padding: 2px 6px;
          border-radius: 999px;
          text-transform: uppercase;
          white-space: nowrap;
        }
        .tc-pill-active {
          background: rgba(41, 182, 246, 0.2);
          color: var(--giq-cyan-txt);
          border: 1px solid rgba(41, 182, 246, 0.45);
        }
        .tc-pill-best {
          background: rgba(0, 230, 118, 0.2);
          color: var(--giq-green-txt);
          border: 1px solid rgba(0, 230, 118, 0.45);
        }
        .tc-val {
          font-size: 21px;
          font-weight: 800;
          font-variant-numeric: tabular-nums;
          line-height: 1.15;
          color: #FFFFFF;
        }
        .tc-val.green {
          color: var(--giq-green-txt);
        }
        .tc-meta {
          font-size: 10.5px;
          line-height: 1.3;
          color: var(--giq-text-lo);
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .tc-meta strong {
          color: var(--giq-text-hi);
          font-weight: 600;
        }
        .tc-carry {
          font-size: 10px;
          color: var(--giq-teal-txt);
          font-weight: 600;
          margin-top: 1px;
        }
        .est-tag {
          display: inline-block;
          margin-left: 4px;
          padding: 1px 4px;
          border-radius: 4px;
          font-size: 9px;
          font-weight: 700;
          background: rgba(255, 193, 7, 0.16);
          color: var(--giq-amber-txt);
          border: 1px solid rgba(255, 193, 7, 0.35);
          vertical-align: middle;
        }
        .rates-pairing-bar {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          margin-bottom: 10px;
        }
        .rates-pairing-select {
          flex: 1;
          min-width: 190px;
          padding: 6px 10px;
          border-radius: 9px;
          background: var(--giq-surf-2);
          border: 1px solid var(--giq-surf-3);
          color: #FFFFFF;
          font-size: 12px;
          font-weight: 600;
        }
        .rates-pairing-select option {
          background: var(--giq-popover-bg);
          color: var(--giq-ink);
        }
        .rate-row.rate-forecast .rate-pill {
          opacity: 0.78;
          border-style: dashed;
        }
        .hero-top,
        .hero-pills,
        .hero-footer,
        .filter-bar,
        .chart-header,
        .chart-title-wrap,
        .chart-legend {
          flex-wrap: wrap;
        }
        .cal-title,
        .cal-sub,
        .brain-title,
        .brain-sub,
        .alert-title,
        .alert-sub,
        .stat-sub {
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .brain-title {
          font-size: 13.5px;
          line-height: 1.3;
        }
        .brain-sub {
          margin-top: 3px;
          line-height: 1.4;
        }
        .vm-tile.vm-active.vm-purple {
          background: rgba(171, 71, 188, 0.16);
          border-color: rgba(206, 147, 216, 0.65);
          box-shadow: 0 0 18px rgba(171, 71, 188, 0.22);
          color: var(--giq-purple-txt);
        }
        .vm-tile.vm-active.vm-purple .vm-icon svg {
          fill: #CE93D8;
        }
        .vm-tile.vm-active.vm-purple .vm-badge {
          background: rgba(171, 71, 188, 0.26);
          color: #F3E5F5;
        }
        .vm-tile.vm-pending {
          border: 1.5px dashed rgba(255, 193, 7, 0.85);
          background: rgba(255, 193, 7, 0.11);
          color: var(--giq-amber-txt);
        }
        .vm-tile.vm-pending.vm-red {
          border-color: rgba(255, 82, 82, 0.9);
          background: rgba(255, 82, 82, 0.14);
          color: var(--giq-red-txt);
        }
        .vm-tile.vm-pending .vm-badge {
          background: rgba(255, 193, 7, 0.25);
          color: var(--giq-amber-txt);
        }
        .vm-tile.vm-pending.vm-red .vm-badge {
          background: rgba(255, 82, 82, 0.28);
          color: var(--giq-red-txt);
        }
        .vm-confirm {
          margin-top: 10px;
          padding: 10px 12px;
          border-radius: 10px;
          border: 1px solid rgba(255, 193, 7, 0.48);
          background: rgba(255, 193, 7, 0.09);
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
        }
        .vm-confirm.vm-confirm-danger {
          border-color: rgba(255, 82, 82, 0.65);
          background: rgba(255, 82, 82, 0.14);
        }
        .vm-confirm-msg {
          flex: 1 1 220px;
          font-size: 11.5px;
          line-height: 1.4;
          color: var(--giq-text-hi);
        }
        .vm-confirm-danger .vm-confirm-msg strong {
          color: var(--giq-red-txt);
        }
        .vm-confirm-btns {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
        }
        .vm-confirm-cancel {
          padding: 6px 12px;
          border-radius: 8px;
          border: 1px solid var(--giq-bdr-2);
          background: var(--giq-surf-2);
          color: var(--giq-text-hi);
          font-size: 11.5px;
          font-weight: 600;
          cursor: pointer;
        }
        .vm-confirm-cancel:hover {
          background: var(--giq-surf-3);
        }
        .vm-confirm-go {
          padding: 6px 13px;
          border-radius: 8px;
          border: 1px solid rgba(255, 193, 7, 0.6);
          background: rgba(255, 193, 7, 0.22);
          color: var(--giq-amber-txt);
          font-size: 11.5px;
          font-weight: 700;
          cursor: pointer;
        }
        .vm-confirm-go:hover {
          background: rgba(255, 193, 7, 0.32);
        }
        .vm-confirm-go.danger {
          border-color: rgba(255, 82, 82, 0.8);
          background: rgba(255, 82, 82, 0.28);
          color: var(--giq-red-txt);
        }
        .vm-confirm-go.danger:hover {
          background: rgba(255, 82, 82, 0.42);
        }
        .cal-strip-compact {
          padding: 9px 12px;
          gap: 10px;
        }
        .cal-compact-date {
          font-size: 11px;
          font-weight: 700;
          letter-spacing: 0.03em;
          padding: 3px 7px;
          border-radius: 6px;
          background: var(--giq-surf-2);
          color: var(--giq-text-mid);
          white-space: nowrap;
          flex-shrink: 0;
        }
        .cal-compact-text {
          flex: 1;
          min-width: 0;
          font-size: 12px;
          color: var(--giq-text-mid);
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }

        /* Option A: Daily Energy Pace 3-Column Mini Strip Drawer */
        .pace-drawer {
          margin-top: 12px;
          border-radius: 14px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          overflow: hidden;
        }
        .pace-drawer-toggle {
          width: 100%;
          display: flex;
          flex-direction: column;
          align-items: stretch;
          gap: 9px;
          padding: 11px 13px;
          background: transparent;
          border: none;
          color: inherit;
          font: inherit;
          cursor: pointer;
          text-align: left;
        }
        .pace-drawer-toggle:hover {
          background: var(--giq-surf-1);
        }
        .pace-drawer-head {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          width: 100%;
        }
        .pace-drawer-title {
          font-size: 12.5px;
          font-weight: 700;
          color: var(--giq-text-hi);
          white-space: nowrap;
        }
        .pace-drawer-meta {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          font-size: 11px;
          color: var(--giq-text-lo);
          white-space: nowrap;
        }
        .pace-drawer-chev {
          font-size: 12px;
          color: var(--giq-text-mid);
          transition: transform 0.2s ease;
          display: inline-block;
        }
        .pace-drawer.open .pace-drawer-chev {
          transform: rotate(180deg);
        }
        .pace-grid {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 8px;
          width: 100%;
        }
        .pace-grid.pace-grid-2 {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .pace-cell {
          display: flex;
          flex-direction: column;
          gap: 3px;
          padding: 8px 10px;
          border-radius: 10px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          border-left-width: 3px;
        }
        .pace-cell-good {
          border-left-color: #00E676;
          background: rgba(0, 230, 118, 0.055);
        }
        .pace-cell-bad {
          border-left-color: #FF5252;
          background: rgba(255, 82, 82, 0.06);
        }
        .pace-cell-neutral {
          border-left-color: rgba(255, 193, 7, 0.72);
          background: rgba(255, 193, 7, 0.05);
        }
        .pace-cell-top {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 4px;
        }
        .pace-cell-lbl {
          font-size: 9.5px;
          font-weight: 700;
          letter-spacing: 0.55px;
          text-transform: uppercase;
          color: var(--giq-text-lo);
          white-space: nowrap;
        }
        .pace-cell-delta {
          font-size: 10.5px;
          font-weight: 700;
          font-variant-numeric: tabular-nums;
          white-space: nowrap;
        }
        .pace-cell-val {
          font-size: 14.5px;
          font-weight: 800;
          font-variant-numeric: tabular-nums;
          color: #FFFFFF;
          line-height: 1.2;
          white-space: nowrap;
        }
        .pace-cell-val .pace-of {
          font-size: 11.5px;
          font-weight: 500;
          color: var(--giq-text-lo);
        }
        .pace-drawer-body {
          padding: 0 12px 12px;
          border-top: 1px solid var(--giq-surf-2);
        }
        .pace-drawer-body .chart-card {
          background: transparent;
          border: none;
          padding: 10px 0 0;
          margin: 0;
        }
        /* Grid Flexibility & VPP Strip + Uniform Collapsible Controls */
        .flex-drawer {
          margin-bottom: 12px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-3);
          border-radius: 14px;
          overflow: hidden;
        }
        .flex-drawer.has-active {
          border-color: rgba(255, 193, 7, 0.42);
          background: linear-gradient(135deg, rgba(255, 193, 7, 0.07), rgba(0, 229, 255, 0.04));
        }
        .flex-head-chips {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 6px;
          margin-top: 6px;
        }
        .flex-chip {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          padding: 3px 8px;
          border-radius: 999px;
          font-size: 10.5px;
          font-weight: 600;
          background: var(--giq-surf-2);
          border: 1px solid var(--giq-surf-3);
          color: var(--giq-text-mid);
        }
        .flex-chip-on {
          background: rgba(0, 230, 118, 0.12);
          border-color: rgba(0, 230, 118, 0.34);
          color: var(--giq-green-txt);
        }
        .flex-chip-gold {
          background: rgba(255, 193, 7, 0.14);
          border-color: rgba(255, 193, 7, 0.38);
          color: var(--giq-amber-txt);
        }
        .flex-chip-cyan {
          background: rgba(0, 229, 255, 0.12);
          border-color: rgba(0, 229, 255, 0.34);
          color: var(--giq-teal-txt);
        }
        .flex-chip-warn {
          background: rgba(255, 82, 82, 0.14);
          border-color: rgba(255, 82, 82, 0.38);
          color: var(--giq-red-txt);
        }
        .flex-ev-list {
          display: flex;
          flex-direction: column;
          gap: 7px;
          margin-top: 8px;
        }
        .flex-ev-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 8px;
          padding: 9px 11px;
          border-radius: 10px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
        }
        .flex-ev-row.ev-active {
          border-color: rgba(255, 193, 7, 0.5);
          background: rgba(255, 193, 7, 0.08);
        }
        .flex-ev-row.ev-overlap {
          opacity: 0.72;
          border-style: dashed;
        }
        .flex-ev-main {
          display: flex;
          flex-direction: column;
          gap: 2px;
          min-width: 0;
        }
        .flex-ev-title {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 6px;
          font-size: 12.5px;
          font-weight: 700;
          color: #FFFFFF;
        }
        .flex-ev-sub {
          font-size: 11px;
          color: var(--giq-text-lo);
        }
        .flex-ev-note {
          font-size: 10.5px;
          color: var(--giq-amber-txt);
          margin-top: 2px;
        }
        .flex-ev-right {
          display: flex;
          align-items: center;
          gap: 6px;
          flex-shrink: 0;
        }
        .flex-join-btn {
          padding: 5px 11px;
          border-radius: 8px;
          border: 1px solid rgba(0, 230, 118, 0.45);
          background: rgba(0, 230, 118, 0.16);
          color: var(--giq-green-txt);
          font-size: 11px;
          font-weight: 700;
          cursor: pointer;
        }
        .flex-join-btn:hover {
          background: rgba(0, 230, 118, 0.26);
        }
        .cal-strip.cal-strip-flex {
          flex-direction: column;
          align-items: stretch;
          gap: 5px;
          padding: 9px 12px;
        }
        .cal-strip.cal-strip-flex.cal-strip-shrunk {
          padding: 6px 12px;
          gap: 0;
        }
        .cal-strip-head {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 8px;
          width: 100%;
        }
        .cal-strip-title {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 6px;
          min-width: 0;
          max-width: 100%;
          flex: 1 1 auto;
          overflow: hidden;
        }
        .cal-strip-flex .var-pill,
        .cal-strip-flex .badge {
          max-width: 100%;
          box-sizing: border-box;
          white-space: normal;
          overflow-wrap: break-word;
          line-height: 1.25;
        }
        .cal-strip-actions {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 6px;
          flex-shrink: 0;
          max-width: 100%;
        }
        .cal-strip-actions .flex-join-btn,
        .cal-strip-actions .flex-ghost-btn {
          white-space: nowrap;
        }
        .cal-strip-detail {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 6px;
          width: 100%;
          min-width: 0;
        }
        .cal-strip-sub {
          font-size: 11px;
          line-height: 1.32;
          color: var(--giq-text-mid);
          width: 100%;
          min-width: 0;
        }
        .cal-strip-detail .cal-strip-sub {
          width: auto;
          flex: 1 1 200px;
        }
        .flex-ev-row.ev-joined {
          border-color: rgba(0, 230, 118, 0.45);
          background: rgba(0, 230, 118, 0.08);
        }
        .flex-ev-row.ev-opted-out {
          border-color: rgba(255, 193, 7, 0.4);
          border-style: dashed;
          background: rgba(255, 193, 7, 0.05);
          opacity: 0.88;
        }
        .flex-ev-main {
          flex: 1 1 220px;
        }
        .flex-section-lbl {
          font-size: 10px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          color: var(--giq-text-lo);
          margin: 6px 0 2px;
        }
        .flex-section-lbl.lbl-joined {
          color: var(--giq-green-txt);
        }
        .flex-leave-btn {
          padding: 4px 10px;
          border-radius: 8px;
          border: 1px solid rgba(255, 152, 0, 0.45);
          background: rgba(255, 152, 0, 0.12);
          color: #FFCC80;
          font-size: 11px;
          font-weight: 700;
          cursor: pointer;
        }
        .flex-leave-btn:hover {
          background: rgba(255, 152, 0, 0.24);
        }
        .flex-leave-btn.confirm {
          border-color: rgba(239, 83, 80, 0.55);
          background: rgba(239, 83, 80, 0.22);
          color: var(--giq-red-txt);
        }
        .flex-restore-btn {
          padding: 4px 10px;
          border-radius: 8px;
          border: 1px solid rgba(79, 195, 247, 0.45);
          background: rgba(79, 195, 247, 0.14);
          color: var(--giq-cyan-txt);
          font-size: 11px;
          font-weight: 700;
          cursor: pointer;
        }
        .flex-restore-btn:hover {
          background: rgba(79, 195, 247, 0.24);
        }
        .flex-ghost-btn {
          padding: 4px 9px;
          border-radius: 8px;
          border: 1px solid var(--giq-bdr-2);
          background: var(--giq-surf-2);
          color: var(--giq-text-mid);
          font-size: 11px;
          font-weight: 600;
          cursor: pointer;
        }
        .flex-ghost-btn:hover {
          background: var(--giq-surf-3);
          color: #FFFFFF;
        }
        .flex-leave-confirm-bar {
          width: 100%;
          margin-top: 6px;
          padding-top: 6px;
          border-top: 1px solid var(--giq-surf-2);
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 8px;
          font-size: 11px;
          color: var(--giq-amber-txt);
        }
        .flex-modal-backdrop {
          position: fixed;
          inset: 0;
          z-index: 9999;
          background: rgba(7, 10, 16, 0.78);
          backdrop-filter: blur(4px);
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 16px;
          box-sizing: border-box;
        }
        .flex-modal {
          width: min(620px, 100%);
          max-height: 85vh;
          display: flex;
          flex-direction: column;
          background: var(--giq-popover-bg);
          border: 1px solid rgba(79, 195, 247, 0.35);
          border-radius: 16px;
          box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65);
          overflow: hidden;
        }
        .flex-modal-head {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding: 12px 16px;
          border-bottom: 1px solid var(--giq-surf-3);
          background: var(--giq-surf-1);
        }
        .flex-modal-body {
          padding: 12px 16px 14px;
          overflow-y: auto;
        }
        .flex-modal-close {
          padding: 4px 10px;
          border-radius: 8px;
          border: 1px solid var(--giq-bdr-2);
          background: var(--giq-surf-2);
          color: #FFFFFF;
          font-size: 12px;
          font-weight: 700;
          cursor: pointer;
        }
        .flex-modal-close:hover {
          background: var(--giq-surf-3);
        }
        .ctrl-acc {
          margin-top: 10px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          border-radius: 13px;
          overflow: hidden;
        }
        .ctrl-acc-head {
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
        .ctrl-acc-head:hover {
          background: var(--giq-surf-1);
        }
        .ctrl-acc-left {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 8px;
          min-width: 0;
        }
        .ctrl-acc-title {
          font-size: 12px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.65px;
          color: var(--giq-text-hi);
        }
        .ctrl-acc-summary {
          font-size: 11px;
          font-weight: 600;
          padding: 2px 8px;
          border-radius: 999px;
          background: var(--giq-surf-2);
          border: 1px solid var(--giq-surf-3);
          color: var(--giq-text-mid);
          white-space: normal;
          line-height: 1.35;
          text-align: left;
        }
        .ctrl-acc-summary.warn {
          background: rgba(255, 82, 82, 0.16);
          border-color: rgba(255, 82, 82, 0.4);
          color: var(--giq-red-txt);
        }
        .ctrl-acc-summary.ok {
          background: rgba(0, 230, 118, 0.12);
          border-color: rgba(0, 230, 118, 0.32);
          color: var(--giq-green-txt);
        }
        .ctrl-acc-chev {
          font-size: 12px;
          color: var(--giq-text-lo);
          flex-shrink: 0;
        }
        .ctrl-acc-body {
          padding: 11px 12px 12px;
          border-top: 1px solid var(--giq-surf-2);
        }
        .agenda-freshness {
          margin-left: auto;
          font-size: 11px;
          color: var(--giq-text-lo);
          white-space: nowrap;
        }
        .agenda-freshness strong {
          color: var(--giq-text-mid);
          font-weight: 600;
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
        @container gridiq-card (max-width: 780px) {
          .live-layout {
            grid-template-columns: minmax(0, 1fr);
          }
          .ctrl-grid-3,
          .sliders-grid-3 {
            grid-template-columns: repeat(2, minmax(0, 1fr));
          }
        }
        @container gridiq-card (max-width: 520px) {
          .card {
            padding: 12px;
          }
          .brand span {
            font-size: 15px;
          }
          .tab-btn {
            padding: 5px 7px;
            font-size: 11.5px;
          }
          .hero-soc {
            font-size: 26px;
          }
          .stat-val {
            font-size: 19px;
          }
          .stats-grid,
          .stats-grid-4 {
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 8px;
          }
          .tariff-compare-grid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 7px;
          }
          .ctrl-grid-3,
          .sliders-grid-3 {
            grid-template-columns: minmax(0, 1fr);
          }
          .stat-tile {
            padding: 10px;
          }
          .pace-cell {
            padding: 7px 8px;
          }
          .pace-cell-val {
            font-size: 13px;
          }
        }
        @container gridiq-card (max-width: 360px) {
          .stats-grid,
          .stats-grid-4,
          .tariff-compare-grid,
          .pace-grid,
          .pace-grid.pace-grid-2 {
            grid-template-columns: minmax(0, 1fr);
          }
        }
        .demand-bar {
          display: flex;
          width: 100%;
          height: 5px;
          border-radius: 999px;
          overflow: hidden;
          background: var(--giq-surf-2);
          margin: 7px 0 7px;
          gap: 1.5px;
        }
        .demand-seg {
          height: 100%;
          min-width: 0;
          border-radius: 999px;
          transition: width 0.35s ease;
        }
        .demand-legend {
          display: flex;
          flex-direction: column;
          gap: 3px;
          font-size: 11px;
          line-height: 1.35;
          color: var(--giq-text-mid);
        }
        .demand-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          width: 100%;
          min-width: 0;
        }
        .demand-name {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          min-width: 0;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .demand-val {
          color: var(--giq-text-hi);
          font-weight: 600;
          font-variant-numeric: tabular-nums;
          white-space: nowrap;
          flex-shrink: 0;
        }
        .demand-val.pos {
          color: var(--giq-green-txt);
        }
        .demand-val.neg {
          color: var(--giq-red-txt);
        }
        .demand-dot {
          width: 6px;
          height: 6px;
          border-radius: 50%;
          flex-shrink: 0;
        }
      `;
    }

    _visualHomeStyles() {
      return `
        /* 3D Isometric Visual Home View (v0.8.0-beta.37) */
        .card > .header {
          align-items: flex-start;
          margin-bottom: 10px;
        }
        .card > .header > .brand {
          min-height: 34px;
        }
        .gvis-header-right {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          justify-content: flex-end;
          min-width: 0;
          max-width: 100%;
        }
        .gvis-live-ctrls {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          flex-wrap: nowrap;
          min-height: 30px;
          margin: 0 0 10px;
        }
        .gvis-live-ctrls-right {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          margin-left: auto;
          flex-shrink: 0;
        }
        .gvis-live-pill {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 4px 10px;
          border-radius: 999px;
          background: var(--giq-surf-2);
          border: 1px solid var(--giq-bdr-1);
          font-size: 11px;
          font-weight: 700;
          color: var(--giq-ink);
          white-space: nowrap;
          min-width: 0;
          max-width: 100%;
          overflow: hidden;
        }
        .gvis-live-pill-txt {
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .gvis-live-pill-dot {
          width: 7px;
          height: 7px;
          border-radius: 50%;
          background: #22c55e;
          flex-shrink: 0;
        }
        .gvis-view-switch {
          display: inline-flex;
          gap: 2px;
          background: var(--giq-surf-2);
          padding: 2px;
          border-radius: 999px;
          border: 1px solid var(--giq-bdr-1);
        }
        .gvis-vs-btn {
          font-size: 11px;
          font-weight: 600;
          padding: 4px 10px;
          border-radius: 999px;
          border: none;
          background: transparent;
          color: var(--giq-text-lo);
          cursor: pointer;
          font-family: inherit;
          transition: all 0.15s ease;
        }
        .gvis-vs-btn:hover { color: var(--giq-ink); }
        .gvis-vs-btn.active {
          background: var(--giq-surf-3);
          color: var(--giq-ink);
          box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
        }
        .gvis-layout-btn {
          font-size: 10.5px;
          font-weight: 650;
          padding: 4px 9px;
          border-radius: 999px;
          border: 1px solid var(--giq-bdr-1);
          background: var(--giq-surf-2);
          color: var(--giq-text-mid);
          cursor: pointer;
          font-family: inherit;
          white-space: nowrap;
          transition: all 0.15s ease;
        }
        .gvis-layout-btn:hover { background: rgba(51, 65, 85, 0.85); color: var(--giq-ink); }

        .gvis-root {
          display: flex;
          flex-direction: column;
          gap: 10px;
          min-width: 0;
          padding-bottom: env(safe-area-inset-bottom, 0px);
        }
        .gvis-compact-hero {
          display: none;
          align-items: flex-start;
          justify-content: space-between;
          gap: 10px;
          padding: 9px 12px;
          background: rgba(20, 26, 36, 0.86);
          border: 1px solid rgba(148, 163, 184, 0.15);
          border-radius: 13px;
          cursor: pointer;
        }
        .gvis-ch-left { min-width: 0; flex: 1; }
        .gvis-ch-top {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 6px;
          margin-bottom: 3px;
        }
        .gvis-ch-headline {
          font-size: 13px;
          font-weight: 680;
          color: var(--giq-ink);
          line-height: 1.3;
          white-space: normal;
          overflow-wrap: break-word;
          display: -webkit-box;
          -webkit-line-clamp: 3;
          -webkit-box-orient: vertical;
          overflow: hidden;
        }
        .gvis-ch-sub {
          font-size: 11px;
          color: var(--giq-slate-txt);
          line-height: 1.3;
          margin-top: 2px;
          white-space: normal;
          overflow-wrap: break-word;
          display: -webkit-box;
          -webkit-line-clamp: 2;
          -webkit-box-orient: vertical;
          overflow: hidden;
        }
        .gvis-ch-savings {
          text-align: right;
          flex-shrink: 0;
          padding-left: 11px;
          border-left: 1px solid rgba(148, 163, 184, 0.15);
        }
        .gvis-ch-sav-val { font-size: 16px; font-weight: 750; color: var(--giq-green-txt); line-height: 1.1; }
        .gvis-ch-sav-lbl { font-size: 9.5px; color: var(--giq-slate-txt); text-transform: uppercase; letter-spacing: 0.05em; }

        .gvis-pace-chip {
          display: inline-flex;
          align-items: center;
          gap: 3px;
          font-size: 10px;
          font-weight: 700;
          padding: 1.5px 6px;
          border-radius: 999px;
          white-space: nowrap;
        }
        .gvis-pace-chip.ahead { background: rgba(34, 197, 94, 0.16); color: var(--giq-green-txt); border: 1px solid rgba(34, 197, 94, 0.34); }
        .gvis-pace-chip.ontrack { background: rgba(56, 189, 248, 0.14); color: var(--giq-cyan-txt); border: 1px solid rgba(56, 189, 248, 0.32); }
        .gvis-pace-chip.behind { background: rgba(245, 158, 11, 0.18); color: var(--giq-amber-txt); border: 1px solid rgba(245, 158, 11, 0.4); }

        .gvis-str-strip { display:flex; flex-wrap:wrap; gap:4px; margin-top:7px; padding-top:6px; border-top:1px solid rgba(255,255,255,0.07); }
        .gvis-str-chip { display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:6px; background:rgba(245,158,11,0.10); border:1px solid rgba(245,158,11,0.24); font-size:10px; line-height:1.25; color:#e2e8f0; white-space:nowrap; }
        .gvis-str-chip strong { color:#fde68a; font-weight:700; }
.gvis-str-chip.fault { border-color:rgba(239,68,68,0.65); background:rgba(239,68,68,0.16); }
.gvis-str-chip.fault strong { color:#fca5a5; }
.gvis-str-chip.warn { border-color:rgba(245,158,11,0.65); background:rgba(245,158,11,0.16); }
        .pvs-card { background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.09); border-radius:14px; padding:12px 14px; margin-bottom:12px; }
        .pvs-head { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:10px; }
        .pvs-title { font-size:13px; font-weight:700; color:#f8fafc; display:flex; align-items:center; gap:8px; }
        .pvs-pills { display:flex; align-items:center; gap:4px; flex-wrap:wrap; }
        .pvs-pill { background:rgba(255,255,255,0.06); color:#cbd5e1; border:1px solid rgba(255,255,255,0.14); border-radius:7px; padding:3px 8px; font-size:10.5px; font-weight:600; cursor:pointer; }
        .pvs-pill.active { background:rgba(245,158,11,0.22); color:#fde68a; border-color:rgba(245,158,11,0.55); }
        .pvs-rows { display:flex; flex-direction:column; gap:8px; }
        .pvs-row-top { display:flex; align-items:baseline; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:3px; }
        .pvs-name { font-size:12px; font-weight:700; color:#f1f5f9; }
        .pvs-meta { font-size:10.5px; color:rgba(255,255,255,0.58); }
        .pvs-val { font-size:12px; font-weight:700; color:#fcd34d; }
        .pvs-bar-bg { position:relative; height:8px; border-radius:999px; background:rgba(255,255,255,0.07); overflow:hidden; }
        .pvs-bar-tick { position:absolute; top:0; bottom:0; width:1px; background:rgba(255,255,255,0.18); pointer-events:none; }
        .pvs-scale-note { font-size:10px; color:rgba(255,255,255,0.52); margin-bottom:6px; }
        .pvs-bar-fill { height:100%; border-radius:999px; background:linear-gradient(90deg, #f59e0b, #fbbf24); transition:width 0.3s ease; }
.pvs-bar-fill.fault { background:linear-gradient(90deg, #dc2626, #f87171); }
.pvs-bar-fill.warn { background:linear-gradient(90deg, #d97706, #fbbf24); }
.pvs-doc-pill { display:inline-flex; align-items:center; gap:3px; padding:1px 6px; border-radius:999px; font-size:9.5px; font-weight:700; margin-left:6px; vertical-align:middle; background:rgba(148,163,184,0.16); color:#cbd5e1; border:1px solid rgba(148,163,184,0.28); }
.pvs-doc-pill.healthy { background:rgba(34,197,94,0.16); color:#86efac; border-color:rgba(34,197,94,0.40); }
.pvs-doc-pill.learning { background:rgba(56,189,248,0.14); color:#7dd3fc; border-color:rgba(56,189,248,0.35); }
.pvs-doc-pill.warning { background:rgba(245,158,11,0.18); color:#fde68a; border-color:rgba(245,158,11,0.45); }
.pvs-doc-pill.fault { background:rgba(239,68,68,0.22); color:#fca5a5; border-color:rgba(239,68,68,0.55); }
.pvs-az-strip { display:grid; grid-template-columns:repeat(12, minmax(0, 1fr)); gap:2px; align-items:end; height:22px; margin-top:6px; padding:2px 3px; border-radius:6px; background:rgba(255,255,255,0.04); }
.pvs-az-bar { border-radius:2px 2px 0 0; background:#38bdf8; min-height:2px; opacity:0.85; }
.pvs-az-bar.empty { background:rgba(148,163,184,0.22); opacity:0.4; height:2px !important; }
        .gvis-daily-strip {
          display: flex;
          justify-content: center;
          flex-wrap: wrap;
          gap: 6px 14px;
          padding: 6px 10px;
          background: rgba(15, 23, 42, 0.48);
          border: 1px solid rgba(148, 163, 184, 0.11);
          border-radius: 10px;
          font-size: 11.5px;
        }
        .gvis-ds-item { display: flex; align-items: center; gap: 5px; color: var(--giq-slate-txt); }
        .gvis-ds-item strong { color: var(--giq-ink); font-weight: 650; }
        .gvis-ds-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
        .gvis-ds-delta { font-size: 10.5px; font-weight: 700; }
        .gvis-ds-delta.good { color: var(--giq-green-txt); }
        .gvis-ds-delta.warn { color: #fbbf24; }

        /* Wall-tablet Kiosk Mode (kiosk_mode: true) */
        .card.gvis-kiosk {
          padding: 10px 12px;
          border-radius: 14px;
        }
        .card.gvis-kiosk .header,
        .card.gvis-kiosk .gvis-live-ctrls {
          display: none !important;
        }
        .card.gvis-kiosk.gvis-kiosk-multi {
          padding: 10px;
          height: 100%;
          box-sizing: border-box;
        }
        .card.gvis-kiosk.gvis-kiosk-multi .alert,
        .card.gvis-kiosk.gvis-kiosk-multi .alerts-stack,
        .card.gvis-kiosk.gvis-kiosk-multi .ov-banner,
        .card.gvis-kiosk.gvis-kiosk-multi .flex-banner,
        .card.gvis-kiosk.gvis-kiosk-multi .tl-peek {
          display: none !important;
        }
        .card.gvis-kiosk.gvis-kiosk-multi .gvis-stage {
          aspect-ratio: 4 / 3;
          max-height: none;
        }
        .card.gvis-kiosk .gvis-box,
        .card.gvis-kiosk .gvis-node,
        .card.gvis-kiosk .gvis-compact-hero,
        .card.gvis-kiosk .tl-peek,
        .card.gvis-kiosk .alert {
          cursor: default !important;
        }
        .card.gvis-kiosk .gvis-box:hover {
          border-color: rgba(148, 163, 184, 0.15);
        }
        .card.gvis-kiosk .gvis-node:hover {
          transform: translate(-50%, -50%);
        }

        .gvis-bento {
          display: grid;
          grid-template-columns: clamp(228px, 21%, 320px) minmax(0, 1fr) clamp(228px, 21%, 320px);
          gap: 12px;
          align-items: center;
        }
        .gvis-side-col {
          display: flex;
          flex-direction: column;
          justify-content: center;
          gap: 8px;
          min-width: 0;
        }

        .gvis-box {
          background: rgba(20, 26, 36, 0.88);
          border: 1px solid rgba(148, 163, 184, 0.15);
          border-radius: 13px;
          padding: 9px 11px;
          transition: border-color 0.2s ease, transform 0.15s ease;
          cursor: pointer;
          min-width: 0;
        }
        .gvis-box:hover { border-color: rgba(148, 163, 184, 0.34); }
        .gvis-box.ac-solar { border-left: 3px solid #f59e0b; }
        .gvis-box.ac-battery { border-left: 3px solid #22c55e; }
        .gvis-box.ac-cyan { border-left: 3px solid #38bdf8; }
        .gvis-box.ac-island { border-left: 3px solid #a855f7; }
        .gvis-box.ac-hp { border-left: 3px solid #fb923c; }
        .gvis-box.ac-amber { border-left: 3px solid #f59e0b; }
        .gvis-box.gvis-hidden { display: none !important; }

        .gvis-box-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 3px; }
        .gvis-box-title { font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--giq-slate-txt); }
        .gvis-tag {
          font-size: 9.5px;
          font-weight: 700;
          padding: 2px 6px;
          border-radius: 999px;
          background: rgba(56, 189, 248, 0.14);
          color: var(--giq-cyan-txt);
          white-space: nowrap;
          max-width: 100%;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .gvis-tag.green { background: rgba(34, 197, 94, 0.16); color: var(--giq-green-txt); }
        .gvis-tag.amber { background: rgba(245, 158, 11, 0.18); color: var(--giq-amber-txt); }
        .gvis-tag.purple { background: rgba(168, 85, 247, 0.22); color: #d8b4fe; }
        .gvis-tag.orange { background: rgba(251, 146, 60, 0.18); color: var(--giq-orange-txt); }
        .gvis-tag.red { background: rgba(239, 68, 68, 0.2); color: #fca5a5; }
        .gvis-box-home-row {
          display: flex;
          align-items: baseline;
          justify-content: space-between;
          gap: 8px;
          margin-top: 5px;
          padding-top: 5px;
          border-top: 1px solid rgba(148, 163, 184, 0.14);
          font-size: 11px;
          color: rgba(226, 232, 240, 0.92);
          flex-wrap: wrap;
        }
        .gvis-box-home-val {
          font-weight: 700;
          color: var(--giq-ink);
          white-space: nowrap;
        }
        .gvis-box-home-pace {
          font-size: 10.5px;
          color: rgba(148, 163, 184, 0.92);
          white-space: nowrap;
        }
        .gvis-box-val-row { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
        .gvis-box-val { font-size: 17.5px; font-weight: 750; letter-spacing: -0.02em; line-height: 1.15; color: var(--giq-ink); font-variant-numeric: tabular-nums; }
        .gvis-box-val.sm { font-size: 13px; font-weight: 650; line-height: 1.3; }
        .gvis-box-sub { font-size: 11px; color: var(--giq-slate-txt); margin-top: 3px; line-height: 1.32; }

        .gvis-soc-wrap {
          position: relative;
          margin-top: 7px;
          height: 7px;
          border-radius: 999px;
          background: rgba(148, 163, 184, 0.16);
          overflow: visible;
        }
        .gvis-soc-fill {
          height: 100%;
          border-radius: 999px;
          background: linear-gradient(90deg, #16a34a, #4ade80);
          transition: width 0.35s ease;
        }
        .gvis-soc-plan-tick {
          position: absolute;
          top: -3px;
          width: 2.5px;
          height: 13px;
          border-radius: 2px;
          background: #f8fafc;
          box-shadow: 0 0 6px var(--giq-text-mid);
          transform: translateX(-50%);
          transition: left 0.35s ease;
        }
        .gvis-soc-floor-tick {
          position: absolute;
          top: -2px;
          width: 2px;
          height: 11px;
          border-radius: 2px;
          background: #ffb300;
          transform: translateX(-50%);
          opacity: 0.85;
        }
        .gvis-soc-row {
          display: flex;
          justify-content: space-between;
          gap: 6px;
          font-size: 10px;
          color: var(--giq-slate-txt);
          margin-top: 4px;
        }

        .gvis-stage {
          position: relative;
          width: 100%;
          display: flex;
          align-items: center;
          justify-content: center;
          aspect-ratio: 16 / 10;
          max-height: 540px;
          border-radius: 16px;
          overflow: hidden;
          background: #0f121c;
          box-shadow: inset 0 0 36px rgba(0, 0, 0, 0.45);
        }
        .gvis-root.gvis-fit-vp .gvis-stage {
          height: var(--gvis-stage-h, 460px);
          max-height: var(--gvis-stage-h, 460px);
          aspect-ratio: auto;
        }
        /* Synchronized 4:3 inner canvas: zooms 4 WebP layers + SVG conduits together with zero drift */
        .gvis-canvas {
          position: relative;
          width: 100%;
          aspect-ratio: 4 / 3;
          max-width: 100%;
          max-height: 100%;
          flex-shrink: 0;
          transform-origin: 50% 50%;
          transition: transform 0.24s ease;
        }
        .gvis-root.gvis-mode-boxed .gvis-canvas {
          transform: scale(var(--gvis-box-scale, 1.62)) translate(-0.04%, -2.20%);
        }
        .gvis-root.gvis-mode-onhw .gvis-canvas {
          transform: none;
        }
        .gvis-root.gvis-w-mob [data-gvis="svg-batt-pct"] {
          font-size: 18.5px;
        }
        .gvis-root.gvis-w-mob [data-gvis="island-pill-txt"] {
          font-size: 16px;
        }
        .gvis-root.gvis-w-mob [data-gvis="grid-lbl"] {
          font-size: 17px;
        }
        .gvis-img-layer {
          position: absolute;
          inset: 0;
          width: 100%;
          height: 100%;
          object-fit: contain;
          display: block;
          user-select: none;
          pointer-events: none;
          transition: opacity 0.28s ease;
        }
        .gvis-img-layer.off { opacity: 0; }
        .gvis-vignette {
          position: absolute;
          inset: 0;
          pointer-events: none;
          background: radial-gradient(ellipse at center, transparent 58%, #0f121c 100%);
        }
        .gvis-svg {
          position: absolute;
          inset: 0;
          width: 100%;
          height: 100%;
          pointer-events: none;
        }

        .gvis-nodes {
          position: absolute;
          inset: 0;
          pointer-events: none;
          display: none;
        }
        .gvis-node {
          position: absolute;
          box-sizing: border-box;
          transform: translate(-50%, -50%);
          background: rgba(15, 21, 31, 0.87);
          border: 1.2px solid rgba(148, 163, 184, 0.24);
          border-radius: 12px;
          padding: 6px 10px;
          backdrop-filter: blur(10px);
          box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
          display: flex;
          flex-direction: column;
          align-items: center;
          text-align: center;
          min-width: 104px;
          max-width: 205px;
          pointer-events: auto;
          cursor: pointer;
          transition: transform 0.15s ease, border-color 0.2s ease;
        }
        .gvis-node:hover { transform: translate(-50%, -50%) scale(1.03); }
        .gvis-node.gvis-hidden { display: none !important; }
        .gvis-node.c-solar { border-color: rgba(245, 158, 11, 0.55); }
        .gvis-node.c-battery { border-color: rgba(34, 197, 94, 0.55); }
        .gvis-node.c-cyan { border-color: rgba(56, 189, 248, 0.55); }
        .gvis-node.c-hp { border-color: rgba(251, 146, 60, 0.55); }
        .gvis-node.c-load { border-color: rgba(34, 197, 94, 0.45); }
        .gvis-node.c-warn { border-color: rgba(245, 158, 11, 0.7); }
        .gvis-node.c-island { border-color: rgba(168, 85, 247, 0.7); background: rgba(32, 16, 52, 0.88); }
        .gvis-node.c-home { border-color: rgba(148, 163, 184, 0.38); }
        .gvis-hn-lbl {
          font-size: 9px;
          font-weight: 750;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          color: var(--giq-slate-txt);
          display: flex;
          align-items: center;
          gap: 4px;
          white-space: nowrap;
        }
        .gvis-hn-dot { width: 5.5px; height: 5.5px; border-radius: 50%; display: inline-block; }
        .gvis-hn-val { font-size: 13.5px; font-weight: 800; color: var(--giq-ink); line-height: 1.15; margin-top: 2px; white-space: nowrap; max-width: 100%; font-variant-numeric: tabular-nums; }
        .gvis-hn-sub { font-size: 10px; color: var(--giq-text-mid); line-height: 1.2; margin-top: 1.5px; white-space: normal; overflow-wrap: break-word; text-align: center; max-width: 100%; }
        .gvis-hn-detail {
          font-size: 9.5px;
          color: var(--giq-slate-txt);
          line-height: 1.25;
          margin-top: 3px;
          padding-top: 3px;
          border-top: 1px solid rgba(148, 163, 184, 0.14);
          max-width: 185px;
        }

        /* Mode switching: Boxed vs On-Hardware */
        .gvis-root.gvis-mode-onhw .gvis-bento { grid-template-columns: 1fr; }
        .gvis-root.gvis-mode-onhw .gvis-side-col { display: none !important; }
        .gvis-root.gvis-mode-onhw .gvis-compact-hero { display: flex; }
        .gvis-root.gvis-mode-onhw .gvis-nodes { display: block; }
        .gvis-root.gvis-mode-onhw:not(.gvis-fit-vp) .gvis-stage {
          aspect-ratio: 4 / 3.1;
          max-height: min(440px, 48dvh);
        }

        /* Responsive node sizing for HA Col & Mobile */
        .gvis-root.gvis-w-col .gvis-node {
          padding: 4.5px 7.5px;
          min-width: 74px;
          max-width: 152px;
        }
        .gvis-root.gvis-w-col .gvis-hn-val { font-size: 12px; }
        .gvis-root.gvis-w-col .gvis-hn-sub { font-size: 9px; }
        .gvis-root.gvis-w-col .gvis-hn-detail,
        .gvis-root.gvis-w-mob .gvis-hn-detail { display: none !important; }

        .gvis-root.gvis-w-mob .gvis-node {
          padding: 3.5px 6px;
          border-radius: 9px;
          min-width: 62px;
          max-width: 118px;
        }
        .gvis-root.gvis-w-mob .gvis-hn-lbl { font-size: 7.5px; }
        .gvis-root.gvis-w-mob .gvis-hn-val { font-size: 10.5px; }
        .gvis-root.gvis-w-mob .gvis-hn-sub { font-size: 8px; }

        /* Zero-gap HA Column Boxed layout: display:contents merges left & right into ONE 2-col grid */
        .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-bento {
          grid-template-columns: repeat(2, minmax(0, 1fr));
          align-items: stretch;
          gap: 9px;
        }
        .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-stage {
          grid-column: 1 / -1;
          order: -1;
          max-height: min(360px, 42dvh);
        }
        .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-side-col { display: contents; }
        .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-box.gvis-span-full { grid-column: 1 / -1; }

        /* Mobile Boxed fallback: 10:7 stage matches tight yellow-box house bounds cleanly */
        .gvis-root.gvis-w-mob.gvis-mode-boxed .gvis-bento { grid-template-columns: 1fr; }
        .gvis-root.gvis-w-mob.gvis-mode-boxed .gvis-stage {
          order: -1;
          aspect-ratio: 10 / 7;
          max-height: 290px;
        }
        .gvis-root.gvis-w-mob.gvis-mode-boxed .gvis-side-col { display: contents; }

        /* Synchronized multi-panel boards (All-in-One + Wall Tablet) */
        .card.gvis-kiosk-multi .gvis-daily-strip {
          min-height: var(--giq-multi-strip-h, 46px);
          align-items: center;
          align-content: center;
          padding: 5px 10px;
          font-size: 11px;
          gap: 3px 10px;
        }
        .card.gvis-kiosk-multi:not(.gvis-kiosk) .gvis-root.gvis-w-col.gvis-mode-boxed .gvis-stage {
          height: var(--giq-multi-stage-h, min(280px, 30dvh));
          max-height: var(--giq-multi-stage-h, min(280px, 30dvh));
          aspect-ratio: auto;
        }
        .card.gvis-kiosk.gvis-kiosk-multi .gvis-root .gvis-stage {
          aspect-ratio: 4 / 3;
          height: auto;
          max-height: none;
        }

        /* Diagnostics Health Check & Debug Bundle panel (Controls → System Actions) */
        .diag-panel {
          margin-top: 10px;
          padding: 10px 12px;
          border-radius: 11px;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-3);
        }
        .diag-head {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          flex-wrap: wrap;
        }
        .diag-title {
          font-size: 12px;
          font-weight: 700;
          color: var(--giq-text-hi);
          letter-spacing: 0.2px;
        }
        .diag-sub {
          font-size: 11px;
          color: var(--giq-text-lo);
          margin-top: 2px;
        }
        .diag-btns {
          display: flex;
          gap: 6px;
          flex-wrap: wrap;
        }
        .diag-checks {
          display: flex;
          flex-direction: column;
          gap: 6px;
          margin-top: 9px;
        }
        .diag-row {
          padding: 7px 9px;
          border-radius: 8px;
          font-size: 11.5px;
          line-height: 1.38;
          background: var(--giq-surf-1);
          border: 1px solid var(--giq-surf-2);
          border-left: 3px solid rgba(148, 163, 184, 0.45);
        }
        .diag-row.st-ok { border-left-color: #22c55e; background: rgba(34, 197, 94, 0.07); }
        .diag-row.st-warn { border-left-color: #f59e0b; background: rgba(245, 158, 11, 0.09); }
        .diag-row.st-error { border-left-color: #ef4444; background: rgba(239, 68, 68, 0.11); }
        .diag-row.st-info { border-left-color: #38bdf8; background: rgba(56, 189, 248, 0.07); }
        .diag-row-top {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          font-weight: 650;
          color: var(--giq-ink);
        }
        .diag-hint {
          margin-top: 3px;
          font-size: 11px;
          color: #fde68a;
        }

        @keyframes gvisFlowFwd { from { stroke-dashoffset: 36; } to { stroke-dashoffset: 0; } }
        @keyframes gvisFlowRev { from { stroke-dashoffset: 0; } to { stroke-dashoffset: 36; } }
        @keyframes gvisPulseRing { 0%, 100% { opacity: 0.45; stroke-width: 2.5; } 50% { opacity: 1; stroke-width: 5; } }
        @keyframes gvisLedPulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
        @keyframes gvisHpFanSpin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes gvisHpAir {
          0% { stroke-dashoffset: 18; opacity: 0; }
          25% { opacity: 0.72; }
          80% { opacity: 0.45; }
          100% { stroke-dashoffset: 0; opacity: 0; }
        }
        .gvis-flow {
          stroke-dasharray: 8 28;
          stroke-linecap: round;
          animation: gvisFlowFwd var(--gvis-dur, 1.8s) linear infinite;
        }
        .gvis-flow.rev { animation-name: gvisFlowRev; }
        .gvis-pa-ring { animation: gvisPulseRing 1.5s ease-in-out infinite; }
        .gvis-led-pulse { animation: gvisLedPulse 1.4s ease-in-out infinite; }
        .gvis-hp-rotor {
          transform-origin: 0px 0px;
          animation: gvisHpFanSpin var(--gvis-fan-dur, 0.7s) linear infinite;
        }
        .gvis-hp-rotor.paused { animation-play-state: paused; }
        .gvis-hp-wisp {
          stroke-dasharray: 6 14;
          stroke-linecap: round;
          animation: gvisHpAir var(--gvis-air-dur, 1.4s) ease-out infinite;
        }
      
        .gvis-stage .gvis-node, .gvis-stage .gvis-node * { color: #f8fafc; }
        .gvis-stage .gvis-node .gvis-hn-lbl, .gvis-stage .gvis-node .gvis-hn-sub { color: rgba(241, 245, 249, 0.72); }
        .gvis-box { background: var(--giq-surf-1); border-color: var(--giq-bdr-1); color: var(--giq-ink); }
        .gvis-box-val { color: var(--giq-ink); }
        .gvis-box-title { color: var(--giq-text-mid); }
        .gvis-box-sub { color: var(--giq-text-mid); }
        .gvis-strip, .gvis-daily-strip { background: var(--giq-surf-1); border-color: var(--giq-bdr-1); color: var(--giq-text-mid); }
        .gvis-compact-hero { background: var(--giq-surf-1); border-color: var(--giq-bdr-1); color: var(--giq-ink); }
        .gvis-strip strong { color: var(--giq-ink); }
        .gvis-mode-btn { background: var(--giq-surf-2); border-color: var(--giq-bdr-1); color: var(--giq-text-mid); }
        .gvis-mode-btn.active { background: var(--giq-surf-3); color: var(--giq-ink); border-color: var(--giq-bdr-2); }
        .ov-banner-sub { color: var(--giq-text-mid); }
        /* Forward-Scheduled Deferrable Appliances (Native GridIQ Styling — Learning Editor & Agenda Strip) */
        .def-card { padding: 12px 14px; border-radius: 12px; background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1); margin-bottom: 10px; font-family: inherit; }
        .def-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
        .def-title-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
        .def-title { font-size: 13px; font-weight: 700; color: var(--giq-ink); letter-spacing: 0.01em; white-space: nowrap; }
        .def-badge { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 600; background: var(--giq-surf-3); color: var(--giq-text-mid); border: 1px solid var(--giq-bdr-1); white-space: nowrap; }
        .def-badge.learned { background: rgba(34, 197, 94, 0.14); color: var(--giq-green-txt); border-color: rgba(34, 197, 94, 0.34); }
        .def-badge.custom { background: rgba(245, 158, 11, 0.14); color: var(--giq-amber-txt); border-color: rgba(245, 158, 11, 0.34); }
        .def-badge.event { background: rgba(34, 197, 94, 0.14); color: var(--giq-green-txt); border-color: rgba(34, 197, 94, 0.32); }
        .def-badge.running { background: rgba(56, 189, 248, 0.16); color: var(--giq-cyan-txt); border-color: rgba(56, 189, 248, 0.38); }
        .def-actions { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
        .def-select { font-family: inherit; font-size: 11px; font-weight: 600; padding: 4px 20px 4px 9px; border-radius: 999px; background-color: var(--giq-popover-bg); color: var(--giq-ink); border: 1px solid var(--giq-bdr-2); cursor: pointer; outline: none; width: auto; min-width: 0; }
        .def-select:hover, .def-select:focus { border-color: rgba(56, 189, 248, 0.55); }
        .def-select option, .def-select optgroup, .ctrl-select option, .ctrl-select optgroup { background-color: var(--giq-popover-bg); color: var(--giq-ink); }
        .def-btn, .pill-btn { font-family: inherit; font-size: 11px; font-weight: 600; line-height: 1.2; padding: 5px 10px; border-radius: 999px; background: var(--giq-surf-1); color: var(--giq-ink); border: 1px solid var(--giq-bdr-2); cursor: pointer; transition: background 0.15s ease, border-color 0.15s ease, transform 0.1s ease; white-space: nowrap; }
        .def-btn:hover, .pill-btn:hover { background: var(--giq-surf-3); border-color: var(--giq-ink); }
        .def-btn:active { transform: scale(0.98); }
        .def-btn.primary { background: rgba(56, 189, 248, 0.16); border-color: rgba(56, 189, 248, 0.45); color: var(--giq-cyan-txt); }
        .def-btn.primary:hover { background: rgba(56, 189, 248, 0.26); border-color: rgba(56, 189, 248, 0.72); }
        .def-btn.cancel { background: rgba(245, 158, 11, 0.14); border-color: rgba(245, 158, 11, 0.42); color: var(--giq-amber-txt); }
        .def-btn.cancel:hover { background: rgba(245, 158, 11, 0.24); }
        .def-meta { font-size: 11px; color: var(--giq-text-mid); margin-bottom: 8px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
        .def-meta strong { color: var(--giq-ink); font-weight: 600; }
        .def-bar-grid { display: flex; gap: 5px; overflow-x: auto; padding-bottom: 2px; }
        .def-bar-col { flex: 1; min-width: 34px; display: flex; flex-direction: column; align-items: center; gap: 4px; }
        .def-bar-track { position: relative; width: 100%; height: 58px; display: flex; align-items: flex-end; justify-content: center; background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); border-radius: 7px; overflow: hidden; }
        .def-bar-preset { position: absolute; bottom: 0; left: 2px; right: 2px; border: 1px dashed rgba(148, 163, 184, 0.45); border-bottom: none; border-radius: 4px 4px 0 0; pointer-events: none; }
        .def-bar-fill { width: 72%; opacity: 0.88; border-radius: 4px 4px 0 0; transition: height 0.2s ease; }
        .def-bar-inp { font-family: inherit; width: 100%; max-width: 48px; font-size: 10.5px; font-weight: 600; padding: 3px 2px; text-align: center; background: var(--giq-surf-1); color: var(--giq-ink); border: 1px solid var(--giq-bdr-1); border-radius: 6px; outline: none; box-sizing: border-box; -moz-appearance: textfield; }
        .def-bar-inp:focus { border-color: rgba(56, 189, 248, 0.6); }
        .def-bar-lbl { font-size: 9.5px; color: var(--giq-text-mid); font-weight: 500; }
        .def-agenda-strip { margin: 12px 0; padding: 11px 14px; border-radius: 12px; background: var(--giq-surf-1); border: 1px solid var(--giq-bdr-1); font-family: inherit; }
        .def-agenda-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
        .def-agenda-title { font-size: 11.5px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; color: var(--giq-text-mid); }
        .def-agenda-list { display: flex; flex-direction: column; gap: 6px; }
        .def-agenda-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; padding: 7px 10px; border-radius: 9px; background: var(--giq-surf-2); border: 1px solid var(--giq-bdr-1); }
        .def-agenda-info { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--giq-text-mid); }
        .def-agenda-info strong { color: var(--giq-ink); }
`;
    }

    _getSolarRemainingTodayKwh(pvDaily, forecastToday) {
      if (this._hass) {
        const remIds = this._getSolcastRemainingEntityIds();
        for (let i = 0; i < remIds.length; i++) {
          const st = this._hass.states[remIds[i]];
          if (st && st.state !== 'unknown' && st.state !== 'unavailable') {
            const val = parseFloat(st.state);
            if (Number.isFinite(val)) return Math.max(0, val);
          }
        }
      }

      const now = new Date();
      const nowMs = now.getTime();
      const detailed = this._attr('solcast_today', 'detailedForecast', null);
      if (Array.isArray(detailed) && detailed.length) {
        let sumAll = 0;
        let sumFuture = 0;
        detailed.forEach((slot) => {
          if (!slot || !slot.period_start) return;
          const v = Number(slot.pv_estimate);
          if (!Number.isFinite(v) || v < 0) return;
          sumAll += v;
          const stMs = new Date(slot.period_start).getTime();
          if (Number.isFinite(stMs) && stMs + 1800000 > nowMs) {
            const frac = stMs < nowMs ? Math.max(0, Math.min(1, (stMs + 1800000 - nowMs) / 1800000)) : 1;
            sumFuture += v * frac;
          }
        });
        if (sumAll > 0) {
          const isHalfHourKwh =
            forecastToday > 0.2 &&
            Math.abs(sumAll - forecastToday) < Math.abs(sumAll / 2 - forecastToday);
          return Math.max(0, isHalfHourKwh ? sumFuture : sumFuture * 0.5);
        }
      }

      return Math.max(0, forecastToday - pvDaily);
    }

    _getExpectedSolarToNowKwh(forecastToday, remainingToday) {
      const now = new Date();
      const curHr = now.getHours();
      const hrFrac = now.getMinutes() / 60;

      const solcastHourly = this._attr('solcast_today', 'detailedHourly', null);
      if (Array.isArray(solcastHourly) && solcastHourly.length > 0) {
        let sumToNow = 0;
        let anyNumeric = false;
        for (let h = 0; h <= curHr; h++) {
          const item = solcastHourly[h];
          if (item && item.pv_estimate !== undefined) {
            const v = Number(item.pv_estimate);
            if (Number.isFinite(v)) {
              anyNumeric = true;
              sumToNow += Math.max(0, v) * (h === curHr ? hrFrac : 1);
            }
          }
        }
        if (anyNumeric) return sumToNow;
      }

      if (remainingToday !== null && Number.isFinite(remainingToday)) {
        return Math.max(0, forecastToday - remainingToday);
      }

      return forecastToday;
    }

    _getSolarBreakdown() {
      const pvDaily = this._getPvDailyKwh();
      const sfMeta = this._getSolarForecastMeta();
      const hasSolcastSt = Boolean(this._st('solcast_today'));
      const useAdapter = !sfMeta.isSolcast && sfMeta.enabled && sfMeta.todayKwh !== null;
      const solcastEnabled = (sfMeta.isSolcast && sfMeta.enabled && hasSolcastSt) || useAdapter;
      const forecastToday = useAdapter
        ? Math.max(0, sfMeta.todayKwh)
        : (solcastEnabled ? Math.max(0, this._num('solcast_today', 0)) : null);
      const remainingToday = useAdapter
        ? Math.max(0, sfMeta.remainingTodayKwh !== null ? sfMeta.remainingTodayKwh : Math.max(0, forecastToday - pvDaily))
        : (solcastEnabled ? this._getSolarRemainingTodayKwh(pvDaily, forecastToday) : null);
      const expectedToNow = useAdapter
        ? Math.max(0, sfMeta.expectedToNowKwh !== null ? sfMeta.expectedToNowKwh : Math.max(0, forecastToday - remainingToday))
        : (solcastEnabled ? this._getExpectedSolarToNowKwh(forecastToday, remainingToday) : null);
      const varianceKwh = expectedToNow !== null ? pvDaily - expectedToNow : null;
      const forecastTomorrow = useAdapter
        ? sfMeta.tomorrowKwh
        : ((solcastEnabled && Boolean(this._st('solcast_tomorrow'))) ? Math.max(0, this._num('solcast_tomorrow', 0)) : null);
      const peakHourKwh = Math.max(0, ...(this._solarHourlyArr || [0]));

      return {
        pvDaily,
        solcastEnabled,
        forecastToday,
        remainingToday,
        expectedToNow,
        varianceKwh,
        forecastTomorrow,
        peakHourKwh,
        providerLabel: sfMeta.shortLabel,
      };
    }

    _buildSolarTipSuffix(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) return '';
      const parts = [`Remaining: ${solar.remainingToday.toFixed(1)} kWh`];
      if (solar.forecastTomorrow !== null) parts.push(`Tomorrow: ${solar.forecastTomorrow.toFixed(1)} kWh`);
      return parts.join(' · ');
    }

    _renderSolarBarHtml(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) {
        return `<div class="demand-seg" style="width:100%;background:${solar.pvDaily > 0.01 ? '#FFC107' : 'rgba(255,193,7,0.18)'};" title="Generated Today: ${solar.pvDaily.toFixed(1)} kWh"></div>`;
      }

      if (solar.forecastToday <= 0.05 && solar.pvDaily <= 0.05) {
        return '<div class="demand-seg" style="width:100%;background:rgba(255,193,7,0.18);"></div>';
      }

      if (solar.pvDaily > solar.forecastToday) {
        const surplusKwh = solar.pvDaily - solar.forecastToday;
        const basePct = solar.forecastToday > 0.01 ? Math.max(5, (solar.forecastToday / solar.pvDaily) * 100) : 0;
        const surplusPct = Math.max(4, 100 - basePct);
        return `
          ${basePct > 0 ? `<div class="demand-seg" style="width:${basePct.toFixed(1)}%;background:#FFC107;" title="Forecast Met: ${solar.forecastToday.toFixed(1)} kWh"></div>` : ''}
          <div class="demand-seg" style="width:${surplusPct.toFixed(1)}%;background:#00E676;" title="Above Forecast: +${surplusKwh.toFixed(1)} kWh"></div>
        `;
      }

      const genPct = solar.pvDaily > 0.01 ? Math.max(3, (solar.pvDaily / solar.forecastToday) * 100) : 0;
      const remPct = Math.max(0, 100 - genPct);
      return `
        ${genPct > 0 ? `<div class="demand-seg" style="width:${genPct.toFixed(1)}%;background:#FFC107;" title="Generated Today: ${solar.pvDaily.toFixed(1)} kWh"></div>` : ''}
        ${remPct > 0 ? `<div class="demand-seg" style="width:${remPct.toFixed(1)}%;background:rgba(255,193,7,0.24);" title="Remaining Forecast: ${solar.remainingToday.toFixed(1)} kWh"></div>` : ''}
      `;
    }

    _renderSolarLegendHtml(solar) {
      if (!solar.solcastEnabled || solar.forecastToday === null) {
        return `
          <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:#FFC107"></i>Generated</span><span class="demand-val">${solar.pvDaily.toFixed(1)} kWh</span></div>
          <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:rgba(255,193,7,0.45)"></i>Peak Hour</span><span class="demand-val">${solar.peakHourKwh.toFixed(1)} kWh</span></div>
        `;
      }

      const delta = solar.varianceKwh !== null ? solar.varianceKwh : 0;
      let statusLabel = 'On Forecast';
      let statusDot = '#FFE082';
      let statusCls = '';
      let statusVal = '0.0 kWh';

      if (delta > 0.05) {
        statusLabel = 'Above Forecast';
        statusDot = '#00E676';
        statusCls = ' pos';
        statusVal = `+${delta.toFixed(1)} kWh`;
      } else if (delta < -0.05) {
        statusLabel = 'Below Forecast';
        statusDot = '#FF5252';
        statusCls = ' neg';
        statusVal = `${delta.toFixed(1)} kWh`;
      }

      return `
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:#FFC107"></i>Generated</span><span class="demand-val">${solar.pvDaily.toFixed(1)} kWh</span></div>
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:rgba(255,193,7,0.45)"></i>Forecast</span><span class="demand-val">${solar.forecastToday.toFixed(1)} kWh</span></div>
        <div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:${statusDot}"></i>${statusLabel}</span><span class="demand-val${statusCls}">${statusVal}</span></div>
      `;
    }

    _getDemandBreakdown() {
      const totalKw = Math.max(0, this._readKw('home_power'));
      const subLoads = [];

      const hpSt = this._st('heat_pump_power');
      if (hpSt && hpSt.state !== 'unavailable') {
        subLoads.push({
          id: 'heatpump',
          label: 'Heatpump',
          kw: Math.max(0, this._readKw('heat_pump_power')),
          color: '#FF7043',
          alwaysShow: true,
        });
      }

      const evSt = this._st('ev_power');
      if (evSt && evSt.state !== 'unavailable') {
        subLoads.push({
          id: 'ev',
          label: 'EV',
          kw: Math.max(0, this._readKw('ev_power')),
          color: '#00E676',
          alwaysShow: true,
        });
      }

      const eddiSt = this._st('diverter_power');
      if (eddiSt && eddiSt.state !== 'unavailable') {
        const eddiKw = Math.max(0, this._readKw('diverter_power'));
        subLoads.push({
          id: 'diverter',
          label: 'Diverter',
          kw: eddiKw,
          color: '#FFB300',
          alwaysShow: false,
        });
      }

      this._getExtraLoadDefs().forEach((def) => {
        const st = this._hass && this._hass.states[def.entity];
        if (!st || st.state === 'unavailable') return;
        const kw = Math.max(0, this._readRawEntityKw(def.entity));
        subLoads.push({
          id: def.id,
          label: def.label,
          kw,
          color: def.color,
          alwaysShow: Boolean(def.always_show),
        });
      });

      const subTotalKw = subLoads.reduce((acc, item) => acc + item.kw, 0);
      const householdKw = Math.max(0, totalKw - subTotalKw);

      const segments = [
        {
          id: 'household',
          label: 'Household Demand',
          kw: householdKw,
          color: '#42A5F5',
          alwaysShow: true,
        },
        ...subLoads,
      ];

      const visibleLegend = segments.filter((seg, idx) => {
        if (idx === 0) return true;
        if (seg.kw >= 0.05) return true;
        return Boolean(seg.alwaysShow);
      });

      const barTotal = Math.max(0.001, householdKw + subTotalKw);
      return { totalKw, householdKw, subLoads, segments, visibleLegend, barTotal };
    }

    _renderDemandBarHtml(breakdown) {
      if (breakdown.totalKw < 0.01 && breakdown.barTotal <= 0.01) {
        return '<div class="demand-seg" style="width:100%;background:rgba(66,165,245,0.22);"></div>';
      }
      return breakdown.segments
        .filter((seg) => seg.kw >= 0.01)
        .map((seg) => {
          const pct = Math.max(3, (seg.kw / breakdown.barTotal) * 100);
          return `<div class="demand-seg" style="width:${pct.toFixed(1)}%;background:${seg.color};" title="${this._escHtml(seg.label)}: ${seg.kw.toFixed(2)} kW"></div>`;
        })
        .join('');
    }

    _renderDemandLegendHtml(breakdown) {
      return breakdown.visibleLegend
        .map(
          (seg) =>
            `<div class="demand-row"><span class="demand-name"><i class="demand-dot" style="background:${seg.color}"></i>${this._escHtml(seg.label)}</span><span class="demand-val">${this._formatDemandPartKw(seg.kw)}</span></div>`
        )
        .join('');
    }

    _advanceShimmerAngle(slotKey, newRate) {
      const now = performance.now();
      const st = this._shimmerState[slotKey];
      if (!st) return 0;
      const elapsedSec = Math.max(0, (now - st.lastTs) / 1000);
      st.angle = (st.angle + elapsedSec * 90 * st.rate) % 360;
      st.lastTs = now;
      if (Number.isFinite(newRate) && newRate > 0) st.rate = newRate;
      return st.angle;
    }

    _syncSpinnerRate(spinnerEl, rate) {
      if (!spinnerEl || typeof spinnerEl.getAnimations !== 'function') return;
      const anims = spinnerEl.getAnimations();
      for (let i = 0; i < anims.length; i++) {
        try {
          anims[i].playbackRate = rate;
        } catch (e) {
          // Ignore unsupported browser states
        }
      }
    }

    _getPredictedSolarSlotKw() {
      const now = new Date();
      const nowMs = now.getTime();
      const detailed = this._attr('solcast_today', 'detailedForecast', null);

      if (Array.isArray(detailed) && detailed.length) {
        const todayTotal = this._num('solcast_today', 0);
        let sumEst = 0;
        let matchedVal = null;

        detailed.forEach((slot) => {
          if (!slot || !slot.period_start) return;
          const v = Number(slot.pv_estimate);
          if (Number.isFinite(v)) sumEst += v;
          const stMs = new Date(slot.period_start).getTime();
          if (Number.isFinite(stMs) && nowMs >= stMs && nowMs < stMs + 1800000 && Number.isFinite(v)) {
            matchedVal = Math.max(0, v);
          }
        });

        if (matchedVal !== null) {
          const isHalfHourKwh = todayTotal > 0.2 && sumEst > 0 && Math.abs(sumEst - todayTotal) < Math.abs(sumEst / 2 - todayTotal);
          return isHalfHourKwh ? matchedVal * 2.0 : matchedVal;
        }
      }

      const hourly = this._attr('solcast_today', 'detailedHourly', null);
      if (Array.isArray(hourly) && hourly[now.getHours()] && hourly[now.getHours()].pv_estimate !== undefined) {
        const v = Number(hourly[now.getHours()].pv_estimate);
        if (Number.isFinite(v)) return Math.max(0, v);
      }

      return null;
    }

    _getPredictedHouseholdDemandKw() {
      const now = new Date();
      const curHr = now.getHours();

      const activeProfile = this._attr('daily_usage_hourly', 'active_profile', null);
      const storedProfile = (Array.isArray(activeProfile) && activeProfile.length === 24)
        ? activeProfile
        : this._attr('daily_usage_hourly', 'rolling_profile', null);
      if (Array.isArray(storedProfile) && storedProfile.length === 24) {
        const v = Number(storedProfile[curHr]);
        if (Number.isFinite(v)) return Math.max(0, v);
      }

      const fallback = this._rawNum(`input_number.${HOUR_NAMES[curHr]}_soc`, NaN);
      return Number.isFinite(fallback) ? Math.max(0, fallback) : null;
    }

    _buildPerformanceShimmer(slotKey, actualKw, expectedKw, higherIsBetter, label, suffixNote = '') {
      if (expectedKw === null || !Number.isFinite(expectedKw)) {
        return { active: false, vars: null, rate: 1, delaySec: 0, tip: suffixNote || '' };
      }

      if (higherIsBetter && actualKw < 0.03 && expectedKw < 0.03) {
        return {
          active: false,
          vars: null,
          rate: 1,
          delaySec: 0,
          tip: `${label}: 0.00 kW vs 0.00 kW 30m Solcast${suffixNote ? ` · ${suffixNote}` : ' (night / zero forecast)'}`,
        };
      }

      const denom = Math.max(higherIsBetter ? 0.05 : 0.15, expectedKw);
      const diffRatio = (actualKw - expectedKw) / denom;
      const perfRatio = higherIsBetter ? diffRatio : -diffRatio;
      const clamped = Math.max(-1, Math.min(1, perfRatio / 0.5));

      const hue = Math.round(clamped < 0 ? 44 * (1 + clamped) : 44 + 98 * clamped);
      const dur = 5.0 - Math.abs(clamped) * 2.4;
      const rate = 4.0 / dur;
      const angle = this._advanceShimmerAngle(slotKey, rate);
      const delaySec = -((angle / 360) * 4.0);
      const pctNum = Math.round(diffRatio * 100);
      const pctStr = `${pctNum > 0 ? '+' : ''}${pctNum}%`;

      return {
        active: true,
        vars: {
          base: `hsla(${hue},88%,55%,0.22)`,
          glow: `hsla(${hue},95%,58%,0.82)`,
          bright: `hsla(${hue},100%,74%,1)`,
          tint: `hsla(${hue},90%,55%,0.08)`,
        },
        rate,
        delaySec,
        tip: `${label}: ${actualKw.toFixed(2)} kW vs ${expectedKw.toFixed(2)} kW predicted (${pctStr})${suffixNote ? ` · ${suffixNote}` : ''}`,
      };
    }

    _applyShimmerInPlace(tileEl, spinnerEl, shim) {
      if (!tileEl) return;
      tileEl.classList.toggle('has-shimmer', shim.active);
      if (shim.tip) tileEl.setAttribute('data-tip', shim.tip);
      else tileEl.removeAttribute('data-tip');

      if (shim.active && shim.vars) {
        tileEl.style.setProperty('--shim-base', shim.vars.base);
        tileEl.style.setProperty('--shim-glow', shim.vars.glow);
        tileEl.style.setProperty('--shim-bright', shim.vars.bright);
        tileEl.style.setProperty('--shim-tint', shim.vars.tint);
        this._syncSpinnerRate(spinnerEl, shim.rate);
      }
    }

    _buildBrainSummary(debugStatus, decisionSummary, runwayHrs, runwayTarget) {
      const headline = decisionSummary || debugStatus || 'Standing By';
      const meta = [];
      if (debugStatus && decisionSummary && decisionSummary !== debugStatus) {
        meta.push(debugStatus);
      }
      if (runwayHrs !== null && runwayTarget) {
        meta.push(`Runway: ${runwayHrs}h to ${runwayTarget}`);
      }
      meta.push('Tap for 48h schedule');
      return { headline, subline: meta.join(' · ') };
    }

    _renderEssModeCard(activeMode, activeStrat) {
      if (this._getInverterBackend() === 'advisory') return '';
      const modeDesc =
        activeMode === 'Auto'
          ? `GridIQ automating · ${this._escHtml(activeStrat || 'Active Tariff Pairing')}`
          : activeMode === 'Force Charge'
            ? 'Manual override · force charging from grid to 100%'
            : activeMode === 'Force Export'
              ? 'Manual override · exporting to hardware min SoC'
              : 'GridIQ control stopped · inverter parked On-Grid (0 W)';

      const pendingEss = this._pendingEssMode && this._pendingEssMode !== activeMode ? this._pendingEssMode : null;
      const pendingEssMeta = pendingEss ? ESS_MODE_TILES.find((m) => m.value === pendingEss) : null;
      const essConfirmCopy = {
        Stop: '<strong>Stop GridIQ Control?</strong> Halts automated dispatching immediately and parks the inverter On-Grid at 0 W export (restoring baseline reserve).',
        'Force Export': 'Switch to <strong>Force Export</strong>? Immediately connects On-Grid and discharges battery to the grid down to hardware minimum SoC until switched back to Auto.',
        'Force Charge': 'Switch to <strong>Force Charge</strong>? Immediately connects On-Grid and charges battery from the grid to 100% regardless of current import rate until switched back to Auto.',
        Auto: 'Resume <strong>Auto</strong> mode? Re-enables automated GridIQ dispatching following your active 48h tariff schedule.',
      };
      const essConfirmHtml = pendingEssMeta
        ? `
          <div class="vm-confirm ${pendingEss === 'Stop' ? 'vm-confirm-danger' : ''}" role="alertdialog" aria-label="Confirm system control mode change">
            <div class="vm-confirm-msg">${essConfirmCopy[pendingEss] || `Confirm switching System Control Mode to <strong>${this._escHtml(pendingEss)}</strong>?`}</div>
            <div class="vm-confirm-btns">
              <button type="button" class="vm-confirm-cancel" data-ess-mode-cancel>Cancel</button>
              <button type="button" class="vm-confirm-go ${pendingEss === 'Stop' ? 'danger' : ''}" data-ess-mode-confirm>Confirm: ${this._escHtml(pendingEssMeta.label)}</button>
            </div>
          </div>
        `
        : '';

      return `
        <div class="vm-card">
          <div class="vm-header">
            <div>
              <div class="vm-title">System Control Mode</div>
              <div class="vm-sub">Active mode: <strong>${this._escHtml(activeMode)}</strong> · ${this._escHtml(modeDesc)} · Tap a mode to confirm</div>
            </div>
          </div>
          <div class="vm-grid">
            ${ESS_MODE_TILES.map((m) => {
              const isActive = activeMode === m.value;
              const isPending = pendingEss === m.value;
              const tileCls = isActive ? `vm-active ${m.cls}` : (isPending ? `vm-pending ${m.cls}` : '');
              const badgeHtml = isActive ? '<div class="vm-badge">ACTIVE</div>' : (isPending ? '<div class="vm-badge">CONFIRM?</div>' : '');
              return `<button type="button" class="vm-tile ${tileCls}" data-ess-mode="${this._escHtml(m.value)}" data-tip="${this._escHtml(m.tip)}"><div class="vm-icon">${m.svg}</div><div class="vm-label">${this._escHtml(m.label)}</div>${badgeHtml}</button>`;
            }).join('')}
          </div>
          ${essConfirmHtml}
        </div>
      `;
    }

    _getEnergyPaceSummary() {
      const now = new Date();
      const curHr = now.getHours(), hrFrac = now.getMinutes() / 60;
      const todayY = now.getFullYear(), todayM = now.getMonth(), todayD = now.getDate();

      let rawUsage = this._attr('daily_usage_hourly', 'hourly_values', []);
      if (typeof rawUsage === 'string') rawUsage = rawUsage.split(',').map((v) => parseFloat(v));
      const actUsageArr = Array.isArray(rawUsage) ? rawUsage.map((v) => (Number.isFinite(Number(v)) ? Number(v) : 0)) : [];

      const actSolarArr = this._solarHourlyArr || new Array(24).fill(0);
      const actHpArr = this._hpHourlyArr || new Array(24).fill(0);

      const activeProfile = this._attr('daily_usage_hourly', 'active_profile', null);
      const storedProfile = (Array.isArray(activeProfile) && activeProfile.length === 24)
        ? activeProfile
        : this._attr('daily_usage_hourly', 'rolling_profile', null);
      const predUsageArr = Array.isArray(storedProfile) && storedProfile.length === 24
        ? storedProfile.map((v) => (Number.isFinite(Number(v)) ? Number(v) : 0))
        : HOUR_NAMES.map((h) => this._rawNum(`input_number.${h}_soc`, 0));

      const solcastHourly = this._attr('solcast_today', 'detailedHourly', []) || [];
      const solarEstMode = this._getSolarEstimateSelectMeta().current || 'P50 (Expected)';
      const solarModeLow = String(solarEstMode).toLowerCase();
      const isAutoBlend = solarModeLow.includes('auto') || solarModeLow.includes('blend') || solarModeLow.includes('risk');
      const solarEstKey = solarEstMode.startsWith('P10')
        ? 'pv_estimate10'
        : solarEstMode.startsWith('P90')
          ? 'pv_estimate90'
          : 'pv_estimate';
      const predSolarArr = new Array(24).fill(0);
      if (Array.isArray(solcastHourly)) {
        solcastHourly.forEach((slot, idx) => {
          if (!slot || typeof slot !== 'object') return;
          let v;
          if (isAutoBlend) {
            const p50 = Number(slot.pv_estimate);
            if (!Number.isFinite(p50) || p50 < 0) return;
            const rawP10 = slot.pv_estimate10 !== undefined ? Number(slot.pv_estimate10) : NaN;
            if (p50 <= 0.01 || !Number.isFinite(rawP10)) {
              v = p50;
            } else {
              const p10 = Math.max(0, Math.min(p50, rawP10));
              const relSpread = (p50 - p10) / p50;
              if (relSpread <= 0.15) {
                v = p50;
              } else {
                const wP10 = Math.min(1, (relSpread - 0.15) / 0.60) * 0.75;
                v = (1 - wP10) * p50 + wP10 * p10;
              }
            }
          } else {
            const rawVal = slot[solarEstKey] !== undefined ? slot[solarEstKey] : slot.pv_estimate;
            v = Number(rawVal);
          }
          if (!Number.isFinite(v) || v < 0) return;
          let hr = idx;
          if (slot.period_start) {
            const dt = new Date(slot.period_start);
            if (Number.isFinite(dt.getTime())) {
              if (dt.getFullYear() !== todayY || dt.getMonth() !== todayM || dt.getDate() !== todayD) return;
              hr = dt.getHours();
            }
          }
          if (hr >= 0 && hr < 24) predSolarArr[hr] = v;
        });
      }

      const hpHourlyData = this._attr('predicted_hp', 'hourly_data', []) || [];
      const predHpArr = new Array(24).fill(null);
      hpHourlyData.forEach((row) => {
        if (!row || !row.datetime) return;
        const dt = new Date(row.datetime);
        if (dt.getFullYear() === todayY && dt.getMonth() === todayM && dt.getDate() === todayD) {
          const val = Number(row.elec_demand_kwh);
          if (Number.isFinite(val)) predHpArr[dt.getHours()] = Math.max(0, val);
        }
      });

      const hasHpFeature = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.heat_pump) : true;
      const hasHpData = hasHpFeature && (Boolean(this._st('heat_pump_power')) || predHpArr.some((v) => v !== null) || actHpArr.some((v) => v > 0.005));

      let actUsageToNow = 0, predUsageToNow = 0, predSolarToNow = 0, actHpToNow = 0, predHpToNow = 0;
      let hasPredHpHourly = false;
      for (let h = 0; h <= curHr; h++) {
        const f = h === curHr ? hrFrac : 1;
        actUsageToNow += actUsageArr[h] || 0;
        predUsageToNow += (predUsageArr[h] || 0) * f;
        predSolarToNow += (predSolarArr[h] || 0) * f;
        actHpToNow += actHpArr[h] || 0;
        if (predHpArr[h] !== null) {
          hasPredHpHourly = true;
          predHpToNow += predHpArr[h] * f;
        }
      }

      const actSolarToNow = this._getPvDailyKwh();
      const usageDelta = actUsageToNow - predUsageToNow;
      const solarDelta = actSolarToNow - predSolarToNow;
      const predHpAttrTotal = this._num('predicted_hp', 0);
      const predHpSumToday = predHpArr.reduce((acc, v) => acc + (v !== null ? v : 0), 0);
      const predHpTotal = predHpAttrTotal > 0 ? predHpAttrTotal : predHpSumToday;
      const hpTarget = hasPredHpHourly ? predHpToNow : predHpTotal;
      const hpDelta = hasPredHpHourly ? actHpToNow - predHpToNow : null;

      return {
        curHr,
        hrFrac,
        actUsageArr,
        actSolarArr,
        actHpArr,
        predUsageArr,
        predSolarArr,
        predHpArr,
        hasHpData,
        actUsageToNow,
        predUsageToNow,
        usageDelta,
        actSolarToNow,
        predSolarToNow,
        solarDelta,
        actHpToNow,
        predHpToNow,
        predHpTotal,
        hpTarget,
        hpDelta,
        hasPredHpHourly,
      };
    }

    _updateLiveInPlace() {
      if (this._liveView === 'visual') {
        this._updateVisualLiveInPlace();
        return;
      }
      const body = this.shadowRoot && this.shadowRoot.querySelector('.card-body');
      if (!body) return;
      const q = (key) => body.querySelector(`[data-live="${key}"]`);
      if (!q('solar-tile')) return;

      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const variance = this._getBatteryVariance();
      const soc = variance.actualSoc;
      const hasSoc = soc !== null;
      const capKwh = this._getEffectiveBatteryCapacityKwh();
      const storedKwh = hasSoc ? (soc / 100) * capKwh : null;
      const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
      const usableKwh = hasSoc ? Math.max(0, ((soc - floorPct) / 100) * capKwh) : null;

      const gridPos = this._getGridModeInt();
      const isOffGrid = supportsIsland && gridPos === 2;
      const pvKw = Math.max(0, this._readKw('pv_power'));
      const battKw = this._readBatteryPowerKw();
      const gridKw = this._readKw('grid_power');
      const gridFlow = this._formatGridFlow(gridKw);
      const exportDaily = this._st('grid_export_daily') ? this._num('grid_export_daily', 0) : Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0;
      const netCost = this._num('net_cost_today', 0);

      const rawRate = this._st('active_export_rate') ? this._num('active_export_rate', 0) : Number(this._attr('dispatcher_sensor', 'current_agile_export_rate_p', 0)) || 0;
      const exportRateP = Math.abs(rawRate) > 0 && Math.abs(rawRate) < 1 ? rawRate * 100 : rawRate;
      const predEndNet = this._getActiveEstimatedTodayNetGbp();

      const battFlowLabel = battKw > 0.03
        ? `<span class="cyan"> · Charging ${this._formatCompactKw(battKw)}</span>`
        : (battKw < -0.03 ? `<span class="green"> · Discharging ${this._formatCompactKw(battKw)}</span>` : '');
      const eyebrowEl = q('batt-eyebrow');
      if (eyebrowEl) eyebrowEl.innerHTML = `HOME BATTERY${battFlowLabel}`;

      const socEl = q('batt-soc');
      if (socEl) {
        socEl.innerHTML = hasSoc
          ? `${soc.toFixed(1)}% <span class="hero-kwh">/ ${storedKwh.toFixed(1)} kWh</span>`
          : `—% <span class="hero-kwh">/ — kWh</span>`;
      }

      const fillEl = q('batt-bar-fill');
      if (fillEl) fillEl.style.width = `${hasSoc ? Math.min(100, Math.max(0, soc)) : 0}%`;

      const floorMarkerEl = q('batt-floor-marker');
      if (floorMarkerEl) floorMarkerEl.style.left = `${Math.min(98, Math.max(2, floorPct))}%`;

      const floorFooterEl = q('batt-floor-footer');
      if (floorFooterEl) {
        floorFooterEl.innerHTML = `<i class="tick-swatch" style="background:#FFB300"></i>Floor: <strong>${floorPct.toFixed(1)}%</strong> (${hasSoc ? usableKwh.toFixed(1) : '—'} kWh usable)`;
      }

      const varWrapEl = q('batt-var-wrap');
      const planMarkerEl = q('batt-plan-marker');
      const planFooterEl = q('batt-plan-footer');
      const hasPlan = variance.planSocNow !== null;
      const hasVariance = hasSoc && hasPlan;
      if (varWrapEl) {
        if (hasVariance) {
          const sign = variance.deltaPct > 0 ? '+' : '';
          const cls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
          const lbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';
          varWrapEl.style.display = '';
          varWrapEl.className = `var-pill ${cls}`;
          varWrapEl.setAttribute('data-tip', `Live battery SoC vs. simulated plan (${variance.planSocNow.toFixed(1)}%).`);
          varWrapEl.textContent = `${lbl} ${sign}${variance.deltaPct.toFixed(1)}%`;
        } else {
          varWrapEl.style.display = 'none';
        }
      }
      if (planMarkerEl) {
        planMarkerEl.style.display = hasPlan ? '' : 'none';
        if (hasPlan) planMarkerEl.style.left = `${Math.min(98, Math.max(2, variance.planSocNow))}%`;
      }
      if (planFooterEl) {
        planFooterEl.style.display = hasPlan ? '' : 'none';
        if (hasPlan) planFooterEl.innerHTML = `<i class="tick-swatch" style="background:#E040FB"></i>Plan: <strong>${variance.planSocNow.toFixed(1)}%</strong>`;
      }

      const solar = this._getSolarBreakdown();
      const solarShimmer = this._buildPerformanceShimmer(
        'solar',
        pvKw,
        this._getPredictedSolarSlotKw(),
        true,
        'Solar',
        this._buildSolarTipSuffix(solar)
      );
      this._applyShimmerInPlace(q('solar-tile'), q('solar-spinner'), solarShimmer);
      const solarValEl = q('solar-val');
      if (solarValEl) solarValEl.textContent = this._formatPower(pvKw, 'kW');
      const solarBarEl = q('solar-bar');
      if (solarBarEl) solarBarEl.innerHTML = this._renderSolarBarHtml(solar);
      const solarSubEl = q('solar-sub');
      if (solarSubEl) solarSubEl.innerHTML = this._renderSolarLegendHtml(solar);

      const demand = this._getDemandBreakdown();
      const demandShimmer = this._buildPerformanceShimmer(
        'demand',
        demand.householdKw,
        this._getPredictedHouseholdDemandKw(),
        false,
        'Household Demand',
        `Total Demand: ${demand.totalKw.toFixed(2)} kW`
      );
      this._applyShimmerInPlace(q('demand-tile'), q('demand-spinner'), demandShimmer);
      const demandValEl = q('demand-val');
      if (demandValEl) demandValEl.textContent = this._fmtWattsOrKw(demand.totalKw, 2);
      const demandBarEl = q('demand-bar');
      if (demandBarEl) demandBarEl.innerHTML = this._renderDemandBarHtml(demand);
      const demandSubEl = q('demand-sub');
      if (demandSubEl) demandSubEl.innerHTML = this._renderDemandLegendHtml(demand);

      const gridValEl = q('grid-val');
      if (gridValEl) {
        gridValEl.className = `stat-val ${isOffGrid ? 'purple' : gridFlow.colorClass}`;
        gridValEl.textContent = isOffGrid ? '0 W' : gridFlow.text;
      }
      const gridSubEl = q('grid-sub');
      if (gridSubEl) gridSubEl.textContent = `${exportDaily.toFixed(1)} kWh exported today`;

      const ledgerTileEl = q('ledger-tile');
      if (ledgerTileEl) {
        const ledgerTipParts = [];
        if (this._st('actual_spend_today')) ledgerTipParts.push(`Spend: £${this._num('actual_spend_today', 0).toFixed(2)}`);
        if (this._st('actual_rebate_today')) ledgerTipParts.push(`Rebate: £${this._num('actual_rebate_today', 0).toFixed(2)}`);
        if (this._st('active_import_rate')) {
          const impRaw = this._num('active_import_rate', 0);
          ledgerTipParts.push(`Import: ${(Math.abs(impRaw) > 0 && Math.abs(impRaw) < 1 ? impRaw * 100 : impRaw).toFixed(1)}p/kWh`);
        }
        if (ledgerTipParts.length) ledgerTileEl.setAttribute('data-tip', ledgerTipParts.join(' · '));
        else ledgerTileEl.removeAttribute('data-tip');
      }
      const ledgerValEl = q('ledger-val');
      if (ledgerValEl) {
        ledgerValEl.className = `stat-val ${netCost <= 0 ? 'green' : 'teal'}`;
        ledgerValEl.textContent = this._formatSignedGBP(netCost);
      }
      const ledgerSubEl = q('ledger-sub');
      if (ledgerSubEl) {
        ledgerSubEl.innerHTML = `Est. End: <strong class="${predEndNet <= 0 ? 'green' : 'amber'}">${this._formatSignedGBP(predEndNet)}</strong> · ${exportRateP.toFixed(1)}p/kWh`;
      }

      const debugStatus = this._attr('dispatcher_sensor', 'debug_status', 'Standing By');
      const decisionSummary = String(this._attr('dispatcher_sensor', 'decision_summary', ''));
      const runwayHrs = this._attr('dispatcher_sensor', 'runway_hours_remaining', null);
      const runwayTarget = this._attr('dispatcher_sensor', 'runway_horizon_target', '');
      const brain = this._buildBrainSummary(debugStatus, decisionSummary, runwayHrs, runwayTarget);
      const brainTitleEl = q('brain-title');
      if (brainTitleEl) brainTitleEl.textContent = brain.headline;
      const brainSubEl = q('brain-sub');
      if (brainSubEl) brainSubEl.textContent = brain.subline;
    }

    _getFlexibilitySnapshot() {
      if (this._flexData && typeof this._flexData === 'object') return this._flexData;
      if (this._wsMeta && this._wsMeta.flexibility && typeof this._wsMeta.flexibility === 'object') {
        return this._wsMeta.flexibility;
      }
      const simEvs = this._attr('simulator_sensor', 'flexibility_events', []);
      return {
        configured: Array.isArray(simEvs) && simEvs.length > 0,
        auto_join_octoplus: this._isOn('flex_auto_join_octoplus'),
        default_export_bonus_p: this._num('flex_export_bonus_p', 100),
        providers: {
          octopus_power_up: Boolean(this._config.entities.free_energy_calendar),
          octopus_power_down: Boolean(this._config.entities.power_down_calendar),
          axle_enabled: Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.axle_vpp),
          axle_mode: String((this._wsMeta && this._wsMeta.features && this._wsMeta.features.axle_mode) || 'self_dispatch'),
          axle_status: 'idle',
          axle_error: '',
        },
        octoplus_points: null,
        yielding_to_vpp: false,
        events: Array.isArray(simEvs) ? simEvs : [],
        active_count: Number(this._attr('simulator_sensor', 'flexibility_active_count', 0)) || 0,
        upcoming_count: Array.isArray(simEvs) ? simEvs.length : 0,
      };
    }

    async _fetchFlexibility(force = false) {
      if (!this._hass || !this._nativeMode || this._flexFetching) return;
      const nowMs = Date.now();
      if (!force && this._flexLastFetchMs && nowMs - this._flexLastFetchMs < 120000) return;
      this._flexFetching = true;
      try {
        const msg = { type: 'gridiq/get_flexibility', refresh: Boolean(force) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._flexData = res;
          this._flexLastFetchMs = Date.now();
          if (!this._isSliding && !this._isPointerDown) {
            this._lastWatchedSig = '';
            this._render();
          }
        }
      } catch (_) {
      } finally {
        this._flexFetching = false;
      }
    }

    async _handleHealthTestAlert() {
      if (!this._hass || !this._nativeMode) return;
      this._diagBusy = true;
      this._diagMsg = 'Sending test health alert…';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/test_health_alert' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        this._diagMsg = (res && res.message) || (res && res.ok ? 'Test health alert sent!' : 'Test health alert failed.');
      } catch (err) {
        this._diagMsg = `Test health alert failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      } finally {
        this._diagBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _handleFlexTestNotify() {
      if (!this._hass || !this._nativeMode) return;
      this._flexJoinMsg = 'Sending test alert…';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/test_flex_notification' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        this._flexJoinMsg = (res && res.message) || 'Test alert sent!';
      } catch (err) {
        this._flexJoinMsg = `Test alert failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      }
      this._lastWatchedSig = '';
      this._render();
    }

    async _joinFlexibilityEvent(eventId, isRestore = false) {
      if (!this._hass || !eventId) return;
      this._flexPendingLeaveId = '';
      this._flexJoinMsg = isRestore ? 'Restoring session…' : 'Joining event…';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/join_flexibility_event', event_id: eventId };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.payload) this._flexData = res.payload;
        this._flexLastFetchMs = Date.now();
        this._flexJoinMsg = (res && res.message) || (res && res.ok ? (isRestore ? 'Restored!' : 'Joined!') : 'Join failed');
      } catch (err) {
        this._flexJoinMsg = `Join failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      }
      this._lastWatchedSig = '';
      this._render();
    }

    async _leaveFlexibilityEvent(eventId) {
      if (!this._hass || !eventId) return;
      this._flexPendingLeaveId = '';
      this._flexJoinMsg = 'Opting out of session…';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/leave_flexibility_event', event_id: eventId };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.payload) this._flexData = res.payload;
        this._flexLastFetchMs = Date.now();
        this._flexJoinMsg = (res && res.message) || (res && res.ok ? 'Opted out!' : 'Opt-out failed');
      } catch (err) {
        this._flexJoinMsg = `Opt-out failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      }
      this._lastWatchedSig = '';
      this._render();
    }

    _setFlexBannerShrunk(sig) {
      this._flexBannerShrunkSig = String(sig || '');
      try {
        if (this._flexBannerShrunkSig) {
          window.localStorage.setItem('gridiq_flex_banner_shrunk_sig', this._flexBannerShrunkSig);
        } else {
          window.localStorage.removeItem('gridiq_flex_banner_shrunk_sig');
        }
      } catch (_) {}
      this._lastWatchedSig = '';
      this._lastLiveFastSig = '';
      this._render();
    }

    _renderLiveFlexibilityBanner() {
      const flex = this._getFlexibilitySnapshot();
      const events = Array.isArray(flex.events) ? flex.events : [];
      if (!events.length) return this._renderFreeEnergyStrip();
      const nowMs = Date.now();

      const optInPowerUps = events.filter(
        (e) => e && !e.suppressed_by_overlap && !e.opted_out_locally && e.direction === 'power_up' && e.can_join && !e.joined && Number(e.end_ms) > nowMs
      );
      const joinedUpcoming = events.filter(
        (e) => e && !e.suppressed_by_overlap && e.joined && Number(e.end_ms) > nowMs
      );
      const activeOrJoined24h = joinedUpcoming.filter(
        (e) => Number(e.start_ms) <= nowMs + 24 * 3600000
      );
      const unjoinedDown24h = events.filter(
        (e) => e && !e.suppressed_by_overlap && !e.opted_out_locally && e.direction === 'power_down' && !e.joined && Number(e.end_ms) > nowMs && Number(e.start_ms) <= nowMs + 24 * 3600000
      );

      let primaryHtml = '';
      const primaryEv = activeOrJoined24h[0] || unjoinedDown24h[0] || null;
      if (primaryEv) {
        const isActive = primaryEv.status === 'active';
        const isDown = primaryEv.direction === 'power_down';
        const isYield = primaryEv.provider === 'axle' && primaryEv.dispatch_mode === 'events_only';
        const icon = isYield ? WINDOW_BADGE_SVGS.vpp_yield : (isDown ? WINDOW_BADGE_SVGS.power_down : WINDOW_BADGE_SVGS.power_up);
        const cls = isActive ? 'cal-strip-live' : 'cal-strip-today';
        const badgeCls = isYield ? 'badge-teal' : (isDown ? 'badge-gold' : 'badge-cyan');
        const rewardTxt = isDown && Number(primaryEv.reward_p_per_kwh) > 0
          ? ` · +${Number(primaryEv.reward_p_per_kwh).toFixed(0)}p/kWh${primaryEv.octopoints_per_kwh ? ` (${Number(primaryEv.octopoints_per_kwh).toFixed(0)} pts)` : ''}`
          : (isDown ? '' : ' · 0.0p import');
        const statusTxt = isYield
          ? (isActive ? `Yielding inverter writes to Axle until ${this._escHtml(flex.yield_until || primaryEv.end_hm)}` : 'Pre-charging ahead of Axle Events-Only window')
          : (primaryEv.joined ? (isDown ? 'Pre-charge & export armed in 48h Plan' : 'Auto-charging armed in 48h Plan') : 'Tap Join to enroll');
        primaryHtml = `
          <div class="cal-strip cal-strip-flex ${cls}" style="cursor:default;">
            <div class="cal-strip-head">
              <div class="cal-strip-title">
                ${isActive ? '<span class="cal-live-dot"></span>' : ''}
                <span class="badge ${badgeCls}">${icon}<span>${this._escHtml(primaryEv.label || 'Grid Flexibility')}</span></span>
              </div>
              <div class="cal-strip-actions">
                ${primaryEv.can_join ? `<button type="button" class="flex-join-btn" data-flex-join="${this._escHtml(primaryEv.event_id)}">Join</button>` : ''}
                <button type="button" class="flex-ghost-btn" data-open-flex-panel>${this._kioskMode ? 'Manage' : 'Flexibility →'}</button>
              </div>
            </div>
            <div class="cal-strip-detail">
              <span class="var-pill var-cyan">${this._escHtml(primaryEv.day_label)} ${this._escHtml(primaryEv.start_hm)}–${this._escHtml(primaryEv.end_hm)}${this._escHtml(rewardTxt)}</span>
              <span class="cal-strip-sub">${this._escHtml(statusTxt)}</span>
            </div>
          </div>
        `;
      } else if (joinedUpcoming.length && !optInPowerUps.length) {
        const j0 = joinedUpcoming[0];
        const jExtra = joinedUpcoming.length > 1 ? ` · +${joinedUpcoming.length - 1} more` : '';
        primaryHtml = `
          <div class="cal-strip cal-strip-flex cal-strip-shrunk cal-strip-today" style="border-color:rgba(0,230,118,0.45);background:rgba(0,230,118,0.07);gap:4px;">
            <div class="cal-strip-head">
              <div class="cal-strip-title">
                <span class="var-pill var-ahead">✓ ${joinedUpcoming.length} Joined</span>
              </div>
              <div class="cal-strip-actions">
                <button type="button" class="flex-ghost-btn" data-open-flex-panel>Manage / Opt Out</button>
              </div>
            </div>
            <div class="cal-strip-detail">
              <span class="var-pill var-cyan">${this._escHtml(j0.label || 'Session')} · ${this._escHtml(j0.day_label)} ${this._escHtml(j0.start_hm)}–${this._escHtml(j0.end_hm)}${this._escHtml(jExtra)}</span>
            </div>
          </div>
        `;
      }

      let optInHtml = '';
      if (optInPowerUps.length) {
        const first = optInPowerUps[0];
        const count = optInPowerUps.length;
        const optInSig = optInPowerUps.map((e) => String(e.event_id || '')).sort().join('|');
        const isShrunk = Boolean(this._flexBannerShrunkSig && this._flexBannerShrunkSig === optInSig);
        const badgeTxt = count > 1 ? `${count} Opt-In Options` : 'Opt-In Available';
        const extraTxt = count > 1 ? ` · +${count - 1} more` : '';
        const joinedPill = joinedUpcoming.length
          ? `<span class="var-pill var-ahead">✓ ${joinedUpcoming.length} Joined</span>`
          : '';
        const ctaTxt = this._kioskMode ? 'Choose Sessions' : 'Choose in Flexibility →';

        const optInTip = `${first.label || 'Free Session'} · ${first.day_label} ${first.start_hm}–${first.end_hm}${extraTxt}`;
        if (isShrunk) {
          const shrunkCtaTxt = this._kioskMode ? 'Choose' : 'Choose →';
          optInHtml = `
            <div class="cal-strip cal-strip-flex cal-strip-shrunk cal-strip-today" style="${primaryHtml ? 'margin-top:6px;' : ''}" title="${this._escHtml(optInTip)}">
              <div class="cal-strip-head">
                <div class="cal-strip-title">
                  <span class="badge badge-cyan">${WINDOW_BADGE_SVGS.power_up}<span>${this._escHtml(badgeTxt)}</span></span>
                  ${joinedPill}
                </div>
                <div class="cal-strip-actions">
                  <button type="button" class="flex-join-btn" data-open-flex-panel>${shrunkCtaTxt}</button>
                  <button type="button" class="flex-ghost-btn" data-flex-expand title="Expand banner">Show</button>
                </div>
              </div>
            </div>
          `;
        } else {
          optInHtml = `
            <div class="cal-strip cal-strip-flex cal-strip-today" style="${primaryHtml ? 'margin-top:6px;' : ''}">
              <div class="cal-strip-head">
                <div class="cal-strip-title">
                  <span class="badge badge-cyan">${WINDOW_BADGE_SVGS.power_up}<span>${this._escHtml(badgeTxt)}</span></span>
                  ${joinedPill}
                </div>
                <div class="cal-strip-actions">
                  <button type="button" class="flex-join-btn" data-open-flex-panel>${ctaTxt}</button>
                  <button type="button" class="flex-ghost-btn" data-flex-shrink="${this._escHtml(optInSig)}" title="Shrink to a single line until new sessions appear">Hide</button>
                </div>
              </div>
              <div class="cal-strip-detail">
                <span class="var-pill var-cyan">${this._escHtml(optInTip)}</span>
                <span class="cal-strip-sub">Manual opt-in — tokens aren&#39;t spent automatically.</span>
              </div>
            </div>
          `;
        }
      }

      if (!primaryHtml && !optInHtml) return this._renderFreeEnergyStrip();
      return `${primaryHtml}${optInHtml}`;
    }

    _buildFlexibilityChips(flex) {
      const prov = flex.providers || {};
      const pts = flex.octoplus_points;
      const isOctopus = flex.is_octopus_tariff !== false;
      const hasEdfPerks = Boolean(prov.edf_power_perks);
      const hasFreeCal = Boolean(prov.free_energy_calendar);
      const axleEnabled = Boolean(prov.axle_enabled);
      const autoJoinOn = Boolean(isOctopus && flex.auto_join_octoplus);
      const alertsConfigured = Boolean(flex.notifications_configured);
      const alertsOn = Boolean(flex.notifications_enabled);
      const joinedCnt = Number(flex.joined_count || 0);
      const optedOutCnt = Number(flex.opted_out_count || 0);

      const chips = [];
      if (joinedCnt > 0) {
        chips.push(`<span class="flex-chip flex-chip-on">✓ ${joinedCnt} Joined</span>`);
      }
      if (optedOutCnt > 0) {
        chips.push(`<span class="flex-chip flex-chip-warn">${optedOutCnt} Opted Out (GridIQ)</span>`);
      }
      if (isOctopus && prov.octopus_power_up) chips.push('<span class="flex-chip flex-chip-cyan">Octopus Power Up · Manual Opt-In</span>');
      if (isOctopus && prov.octopus_power_down) {
        chips.push(`<span class="flex-chip ${autoJoinOn ? 'flex-chip-on' : 'flex-chip-gold'}">Octopus Power Down${autoJoinOn ? ' · Auto-Join' : ''}</span>`);
      }
      if (hasEdfPerks) chips.push('<span class="flex-chip flex-chip-cyan">EDF Power Perks</span>');
      if (hasFreeCal) chips.push('<span class="flex-chip flex-chip-cyan">Free Energy Calendar</span>');
      if (axleEnabled) {
        const modeLbl = prov.axle_mode === 'events_only' ? 'Events Only' : 'Self-Dispatch';
        const errCls = prov.axle_status === 'auth_error' || prov.axle_status === 'http_error' || prov.axle_status === 'error' ? 'flex-chip-warn' : 'flex-chip-on';
        chips.push(`<span class="flex-chip ${errCls}">Axle VPP · ${modeLbl}</span>`);
      }
      if (alertsConfigured) {
        const tgtCnt = Number(flex.notify_targets_count || 0);
        chips.push(`<span class="flex-chip ${alertsOn ? 'flex-chip-on' : ''}">${alertsOn ? `🔔 Alerts (${Number(flex.notify_lead_min || 30)}m · ${tgtCnt})` : (tgtCnt === 0 ? '🔕 Alerts (No Device Selected)' : '🔕 Alerts Muted')}</span>`);
      }
      if (isOctopus && pts && pts.points != null) {
        chips.push(`<span class="flex-chip flex-chip-gold">Octopoints: <strong>${Number(pts.points).toLocaleString()} pts</strong> (£${Number(pts.gbp || 0).toFixed(2)})</span>`);
      }
      const baseInfo = isOctopus ? (flex.baseline || null) : null;
      if (baseInfo && (prov.octopus_power_up || prov.octopus_power_down)) {
        const wdRec = Number(baseInfo.weekdays_recorded || 0);
        const wdTgt = Number(baseInfo.weekdays_target || 10);
        const weRec = Number(baseInfo.weekends_recorded || 0);
        const weTgt = Number(baseInfo.weekends_target || 4);
        const ready = wdRec >= 3;
        chips.push(`<span class="flex-chip ${ready ? 'flex-chip-on' : ''}">Baseline: <strong>${wdRec}/${wdTgt}</strong> wk · <strong>${weRec}/${weTgt}</strong> wkend</span>`);
      }
      return chips;
    }

    _buildFlexibilityMetaSummary(flex) {
      const events = Array.isArray(flex.events) ? flex.events : [];
      const hasActive = Number(flex.active_count || 0) > 0;
      const joinedCnt = Number(flex.joined_count ?? events.filter((e) => e && e.joined && !e.suppressed_by_overlap).length);
      const optInCnt = Number(flex.opt_in_available_count ?? events.filter((e) => e && e.direction === 'power_up' && e.can_join && !e.joined && !e.opted_out_locally).length);
      const horizon = flex.horizon_label || (flex.has_events_beyond_48h ? '7d' : '48h');
      if (hasActive) return `${flex.active_count} Live Event${flex.active_count === 1 ? '' : 's'}`;
      if (!events.length) return 'No events in 48h';
      if (joinedCnt > 0 && optInCnt > 0) return `${joinedCnt} Joined · ${optInCnt} Opt-In (${horizon})`;
      if (joinedCnt > 0) return `${joinedCnt} Joined (${horizon})`;
      return `${events.length} Upcoming (${horizon})`;
    }

    _renderFlexibilityEventRow(ev) {
      const isDown = ev.direction === 'power_down';
      const isYield = ev.provider === 'axle' && ev.dispatch_mode === 'events_only';
      const icon = isYield ? WINDOW_BADGE_SVGS.vpp_yield : (isDown ? WINDOW_BADGE_SVGS.power_down : WINDOW_BADGE_SVGS.power_up);
      const badgeCls = isYield ? 'badge-teal' : (isDown ? 'badge-gold' : 'badge-cyan');
      const rewardPart = isDown && Number(ev.reward_p_per_kwh) > 0
        ? `+${Number(ev.reward_p_per_kwh).toFixed(0)}p/kWh${ev.octopoints_per_kwh ? ` (${Number(ev.octopoints_per_kwh).toFixed(0)} pts/kWh)` : ''}`
        : (isDown
          ? 'Export shift'
          : (ev.session_subtype === 'happy_hour'
            ? '0.0p Happy Hour'
            : (ev.session_subtype === 'edf_power_perks'
              ? '0.0p EDF Power Perks (Free)'
              : '0.0p Power Up (Uncapped)')));

      const isOptedOut = Boolean(ev.opted_out_locally);
      const isJoined = Boolean(ev.joined && !isOptedOut && !ev.suppressed_by_overlap);
      const askingLeave = Boolean(isJoined && this._flexPendingLeaveId === ev.event_id);

      let rightHtml = '';
      if (ev.suppressed_by_overlap) {
        rightHtml = '<span class="var-pill var-behind">Overlap Skipped</span>';
      } else if (isOptedOut) {
        rightHtml = `<span class="var-pill var-amber">Opted Out</span>${ev.can_join ? `<button type="button" class="flex-restore-btn" data-flex-restore="${this._escHtml(ev.event_id)}">Restore</button>` : ''}`;
      } else if (ev.status === 'active') {
        rightHtml = `<span class="var-pill var-ahead">${isYield ? 'Yielding' : 'Live'}</span>`;
      } else if (isJoined) {
        if (ev.can_leave) {
          rightHtml = `<span class="var-pill var-ahead">✓ Joined</span><button type="button" class="flex-leave-btn" data-flex-leave-ask="${this._escHtml(ev.event_id)}" title="Opt out before ${this._escHtml(ev.leave_cutoff_hm || '5m prior')}">Opt Out</button>`;
        } else {
          rightHtml = `<span class="var-pill var-ahead">✓ Joined</span><span class="var-pill var-neutral" title="Within 5 minutes of start">Past cut-off</span>`;
        }
      } else if (ev.can_join) {
        rightHtml = `<button type="button" class="flex-join-btn" data-flex-join="${this._escHtml(ev.event_id)}">Join</button>`;
      } else {
        rightHtml = '<span class="var-pill var-neutral">Available</span>';
      }

      const rowCls = [
        'flex-ev-row',
        ev.status === 'active' ? 'ev-active' : '',
        isJoined ? 'ev-joined' : '',
        isOptedOut ? 'ev-opted-out' : '',
        ev.suppressed_by_overlap ? 'ev-overlap' : '',
      ].filter(Boolean).join(' ');

      const optOutNote = isOptedOut && ev.provider === 'octopus'
        ? '<div class="flex-ev-note">Excluded from GridIQ plan. Cancel in the Octopus app (&quot;I&#39;ve changed my mind&quot;, ≥5m before start) to release your tokens.</div>'
        : '';

      const confirmBar = askingLeave
        ? `<div class="flex-leave-confirm-bar">
            <span>${ev.provider_cancel_supported
              ? `Cancel with Octopus before ${this._escHtml(ev.leave_cutoff_hm || '5m prior')}?`
              : `Opt out in GridIQ? (Also cancel in the Octopus app &quot;I&#39;ve changed my mind&quot; before ${this._escHtml(ev.leave_cutoff_hm || '5m prior')} to refund tokens.)`}</span>
            <span class="cal-strip-actions">
              <button type="button" class="flex-leave-btn confirm" data-flex-leave-confirm="${this._escHtml(ev.event_id)}">Confirm Opt-Out</button>
              <button type="button" class="flex-ghost-btn" data-flex-leave-cancel>Keep</button>
            </span>
          </div>`
        : '';

      return `
        <div class="${rowCls}">
          <div class="flex-ev-main">
            <div class="flex-ev-title">
              <span class="badge ${badgeCls}">${icon}<span>${this._escHtml(ev.label)}</span></span>
              <span>${this._escHtml(ev.day_label)} ${this._escHtml(ev.start_hm)}–${this._escHtml(ev.end_hm)}</span>
              ${ev.short_notice ? '<span class="var-pill var-amber">Short Notice</span>' : ''}
            </div>
            <div class="flex-ev-sub">${this._escHtml(rewardPart)}${ev.profitability_summary ? ` · ${this._escHtml(ev.profitability_summary)}` : ''}${isYield ? ' · GridIQ pre-charges &amp; pauses writes during event' : ''}</div>
            ${ev.overlap_note ? `<div class="flex-ev-note">${this._escHtml(ev.overlap_note)}</div>` : ''}
            ${optOutNote}
          </div>
          <div class="flex-ev-right">${rightHtml}</div>
          ${confirmBar}
        </div>
      `;
    }

    _renderFlexibilityPanelBody(flex) {
      const prov = flex.providers || {};
      const events = Array.isArray(flex.events) ? flex.events : [];
      const isOctopus = flex.is_octopus_tariff !== false;
      const hasEdfPerks = Boolean(prov.edf_power_perks);
      const axleEnabled = Boolean(prov.axle_enabled);
      const alertsConfigured = Boolean(flex.notifications_configured);

      const joinedEvs = events.filter((e) => e && e.joined && !e.opted_out_locally && !e.suppressed_by_overlap);
      const availEvs = events.filter((e) => e && !e.joined && !e.opted_out_locally && !e.suppressed_by_overlap);
      const otherEvs = events.filter((e) => e && (e.opted_out_locally || e.suppressed_by_overlap));
      const multiGroup = (joinedEvs.length > 0 ? 1 : 0) + (availEvs.length > 0 ? 1 : 0) + (otherEvs.length > 0 ? 1 : 0) > 1;

      let eventsHtml = '';
      if (!events.length) {
        eventsHtml = `<div class="ac-log-empty" style="margin-top:8px;">${hasEdfPerks && axleEnabled ? 'No EDF Power Perks or Axle VPP sessions scheduled in the next 48 hours.' : (hasEdfPerks ? 'No EDF Power Perks sessions scheduled in the next 48 hours.' : (isOctopus && axleEnabled ? 'No Power Up, Power Down, or Axle VPP sessions scheduled in the next 48 hours.' : (axleEnabled ? 'No Axle VPP events scheduled in the next 48 hours.' : 'No Power Up or Power Down sessions scheduled in the next 48 hours.')))}</div>`;
      } else {
        const parts = [];
        if (joinedEvs.length) {
          if (multiGroup) parts.push(`<div class="flex-section-lbl lbl-joined">✓ Your Joined Sessions (${joinedEvs.length})</div>`);
          parts.push(joinedEvs.map((ev) => this._renderFlexibilityEventRow(ev)).join(''));
        }
        if (availEvs.length) {
          if (multiGroup) parts.push(`<div class="flex-section-lbl">Available to Opt In (${availEvs.length})</div>`);
          parts.push(availEvs.map((ev) => this._renderFlexibilityEventRow(ev)).join(''));
        }
        if (otherEvs.length) {
          if (multiGroup) parts.push(`<div class="flex-section-lbl">Opted Out / Skipped (${otherEvs.length})</div>`);
          parts.push(otherEvs.map((ev) => this._renderFlexibilityEventRow(ev)).join(''));
        }
        eventsHtml = `<div class="flex-ev-list">${parts.join('')}</div>`;
      }

      const errBanner = axleEnabled && prov.axle_error
        ? `<div class="flex-ev-note" style="margin-top:8px;">${this._escHtml(prov.axle_error)}</div>`
        : '';
      const joinBanner = this._flexJoinMsg
        ? `<div class="flex-ev-sub" style="margin-top:6px;color:var(--giq-teal-txt);">${this._escHtml(this._flexJoinMsg)}</div>`
        : '';
      const footerNote = hasEdfPerks && axleEnabled
        ? 'EDF Power Perks free sessions &amp; Axle VPP · Reminders via Companion App / HA'
        : (hasEdfPerks ? 'EDF Power Perks free sessions auto-priced at 0.0p · Reminders via Companion App / HA' : (isOctopus && axleEnabled
          ? 'Octopus sessions score net change vs 10-weekday baseline · Axle polls every 10m'
          : (axleEnabled ? 'Axle Energy VPP polls every 10 minutes (including short-notice events)' : 'Octopus sessions score net change vs 10-weekday (4-weekend) baseline')));

      return `${errBanner}${eventsHtml}${joinBanner}<div class="ac-log-footer" style="margin-top:8px;"><span class="ac-log-count">${this._escHtml(footerNote)}</span><div class="ac-log-btns">${alertsConfigured ? '<button type="button" class="ac-btn" data-flex-test-notify>Test Alert</button>' : ''}<button type="button" class="ac-btn" data-flex-refresh>Refresh</button></div></div>`;
    }

    _renderFlexibilityDrawer() {
      const flex = this._getFlexibilitySnapshot();
      const prov = flex.providers || {};
      const events = Array.isArray(flex.events) ? flex.events : [];
      if (!flex.configured && !events.length) return '';

      const isOctopus = flex.is_octopus_tariff !== false;
      const hasEdfPerks = Boolean(prov.edf_power_perks);
      const hasFreeCal = Boolean(prov.free_energy_calendar);
      const axleEnabled = Boolean(prov.axle_enabled);
      const isOpen = this._flexDrawerOpen !== null ? Boolean(this._flexDrawerOpen) : events.length > 0;
      const hasActive = Number(flex.active_count || 0) > 0;
      const chips = this._buildFlexibilityChips(flex);
      const metaSummary = this._buildFlexibilityMetaSummary(flex);
      const drawerTitle = (isOctopus || hasEdfPerks || hasFreeCal) && axleEnabled
        ? 'Grid Flexibility &amp; VPP'
        : (hasEdfPerks ? 'Grid Flexibility (EDF Power Perks)' : (axleEnabled ? 'Axle Energy VPP' : (isOctopus ? 'Grid Flexibility (Octoplus)' : 'Grid Flexibility')));

      return `
        <div class="flex-drawer ${isOpen ? 'open' : ''} ${hasActive ? 'has-active' : ''}">
          <button type="button" class="pace-drawer-toggle" data-action="toggle-flex-drawer" aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="pace-drawer-head">
              <span class="pace-drawer-title">${drawerTitle}</span>
              <span class="pace-drawer-meta"><span>${this._escHtml(metaSummary)}</span><span class="pace-drawer-chev">${isOpen ? '▴' : '▾'}</span></span>
            </div>
            <div class="flex-head-chips">${chips.join('')}</div>
          </button>
          ${isOpen ? `<div class="pace-drawer-body">${this._renderFlexibilityPanelBody(flex)}</div>` : ''}
        </div>
      `;
    }

    _renderFlexibilityModal() {
      if (!this._flexModalOpen) return '';
      const flex = this._getFlexibilitySnapshot();
      const chips = this._buildFlexibilityChips(flex);
      const metaSummary = this._buildFlexibilityMetaSummary(flex);
      return `
        <div class="flex-modal-backdrop" data-flex-modal-backdrop>
          <div class="flex-modal" role="dialog" aria-label="Grid Flexibility Sessions">
            <div class="flex-modal-head">
              <div style="min-width:0;">
                <div class="pace-drawer-title">Grid Flexibility &amp; Sessions</div>
                <div style="font-size:11px;color:var(--giq-text-mid);margin-top:2px;">${this._escHtml(metaSummary)}</div>
              </div>
              <button type="button" class="flex-modal-close" data-flex-modal-close>✕ Close</button>
            </div>
            <div class="flex-modal-body">
              <div class="flex-head-chips" style="margin-bottom:8px;">${chips.join('')}</div>
              ${this._renderFlexibilityPanelBody(flex)}
            </div>
          </div>
        </div>
      `;
    }

    _renderFreeEnergyStrip() {
      const calState = this._st('free_energy_calendar');
      if (!calState) return '';

      const now = new Date();
      const nowMs = now.getTime();
      const todayY = now.getFullYear(), todayM = now.getMonth(), todayD = now.getDate();
      const dow = now.toLocaleDateString('en-GB', { weekday: 'short' });
      const mon = now.toLocaleDateString('en-GB', { month: 'short' }).toUpperCase();
      const fmtHM = (d) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;

      const parsed = [];
      const seenKeys = new Set();
      const addEvent = (rawSt, rawEt, title) => {
        if (!rawSt || !rawEt) return;
        const st = new Date(String(rawSt).includes('T') ? rawSt : String(rawSt).replace(' ', 'T'));
        const et = new Date(String(rawEt).includes('T') ? rawEt : String(rawEt).replace(' ', 'T'));
        if (Number.isNaN(st.getTime()) || Number.isNaN(et.getTime()) || et.getTime() <= nowMs) return;
        const key = `${st.getTime()}_${et.getTime()}`;
        if (seenKeys.has(key)) return;
        seenKeys.add(key);
        parsed.push({ st, et, title: String(title || 'Free Energy Session') });
      };

      (this._calEvents || []).forEach((ev) => {
        if (ev) addEvent(ev.start, ev.end, ev.summary || 'Free Energy Session');
      });

      const calEid = String((this._config && this._config.entities && this._config.entities.free_energy_calendar) || '');
      if (this._hass && calEid.startsWith('calendar.')) {
        const base = calEid.slice('calendar.'.length);
        const compEids = [`event.${base}_events`];
        if (base.includes('octoplus_free_electricity_session')) {
          compEids.push(`event.${base.replace('octoplus_free_electricity_session', 'octoplus_power_up')}_events`);
        }
        compEids.forEach((eid) => {
          const evState = this._hass.states[eid];
          const list = evState && evState.attributes && (evState.attributes.events || evState.attributes.sessions);
          if (Array.isArray(list)) {
            list.forEach((item) => {
              if (item) addEvent(item.start || item.start_time, item.end || item.end_time, 'Power Up / Free Energy');
            });
          }
        });
      }

      if (calState.attributes && calState.attributes.start_time && calState.attributes.end_time) {
        addEvent(calState.attributes.start_time, calState.attributes.end_time, calState.attributes.message || 'Free Energy Session');
      }

      parsed.sort((a, b) => a.st.getTime() - b.st.getTime());
      const isToday = (d) => d.getFullYear() === todayY && d.getMonth() === todayM && d.getDate() === todayD;

      const liveEv = parsed.find((e) => e.st.getTime() <= nowMs && nowMs < e.et.getTime()) || null;
      const todayEvs = parsed.filter((e) => isToday(e.st));
      const nextFuture = parsed.find((e) => !isToday(e.st)) || null;
      const isCalOn = calState.state === 'on';

      if (!liveEv && !isCalOn && todayEvs.length === 0 && !nextFuture) {
        return '';
      }

      const freeCap = this._num('free_energy_cap', 0);
      const capLabel = freeCap > 0 ? `${freeCap.toFixed(1)} kWh cap` : 'uncapped';

      if (!liveEv && !isCalOn && todayEvs.length === 0 && nextFuture) {
        const dayStr = nextFuture.st.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
        const sameDayCount = parsed.filter((e) => e.st.toDateString() === nextFuture.st.toDateString()).length;
        const extraStr = sameDayCount > 1 ? ` (+${sameDayCount - 1} more)` : '';
        return `
          <div class="cal-strip cal-strip-compact" style="cursor:default;">
            <span class="cal-compact-date">${dayStr.toUpperCase()}</span>
            <span class="cal-compact-text">Next Free Energy: <strong>${fmtHM(nextFuture.st)}–${fmtHM(nextFuture.et)}</strong>${this._escHtml(extraStr)} · ${this._escHtml(capLabel)}</span>
          </div>
        `;
      }

      let stripCls = '';
      let titleHtml = '';
      let subText = '';

      if (liveEv || isCalOn) {
        stripCls = 'cal-strip-live';
        const win = liveEv ? `${fmtHM(liveEv.st)}–${fmtHM(liveEv.et)}` : 'Active now';
        titleHtml = `<span class="cal-live-dot"></span><span class="cyan">LIVE · ${liveEv ? this._escHtml(liveEv.title) : 'Free Energy Session'}</span>`;
        subText = `${this._escHtml(win)} · Auto-charging active (${this._escHtml(capLabel)})`;
      } else {
        stripCls = 'cal-strip-today';
        const windowsStr = todayEvs.map((e) => `${fmtHM(e.st)}–${fmtHM(e.et)}`).join(' & ');
        titleHtml = `<span class="blue">Today · Free Energy</span><span class="var-pill var-cyan">${this._escHtml(windowsStr)}</span>`;
        subText = `GridIQ will pre-connect and charge automatically (${this._escHtml(capLabel)})`;
      }

      return `
        <div class="cal-strip ${stripCls}" style="cursor:default;">
          <div class="cal-date-box">
            <span class="cal-dow">${dow}</span>
            <span class="cal-day">${todayD}</span>
            <span class="cal-mon">${mon}</span>
          </div>
          <div class="cal-div"></div>
          <div class="cal-body">
            <div class="cal-title-row"><span class="cal-title">${titleHtml}</span></div>
            <div class="cal-sub">${subText}</div>
          </div>
        </div>
      `;
    }

    // -------------------------------------------------------------------------
    // SOLAR TAB: 7-DAY SOLCAST OUTLOOK
    // -------------------------------------------------------------------------
    _getSolcastWeekOutlook() {
      if (!this._hass) return null;
      const sfMeta = this._getSolarForecastMeta();
      if (!sfMeta.isSolcast) {
        if (!Array.isArray(sfMeta.outlookDays) || sfMeta.outlookDays.length < 2) return null;
        const days = sfMeta.outlookDays.map((d) => ({
          offset: Number(d.offset || 0),
          label: String(d.label || ''),
          dateShort: String(d.date_short || ''),
          kwh: Math.max(0, Number(d.kwh || 0)),
          p10: d.p10 != null ? Number(d.p10) : null,
          p90: d.p90 != null ? Number(d.p90) : null,
        }));
        const totalWeekKwh = days.reduce((acc, d) => acc + d.kwh, 0);
        return {
          days,
          totalWeekKwh,
          remainingTodayKwh: sfMeta.remainingTodayKwh,
          providerLabel: sfMeta.shortLabel,
        };
      }
      const baseEid = this._config.entities.solcast_today || 'sensor.solcast_pv_forecast_forecast_today';
      const prefix = baseEid.endsWith('_today')
        ? baseEid.slice(0, -6)
        : 'sensor.solcast_pv_forecast_forecast';

      const readState = (eid) => {
        if (!eid) return null;
        const st = this._hass.states[eid];
        if (!st || st.state === 'unknown' || st.state === 'unavailable') return null;
        const val = parseFloat(st.state);
        if (!Number.isFinite(val)) return null;
        return { val: Math.max(0, val), attrs: st.attributes || {} };
      };

      const remObj =
        readState(`${prefix}_remaining_today`) ||
        readState(baseEid.replace('_forecast_today', '_forecast_remaining_today'));

      const dayConfigs = [
        { offset: 0, eid: baseEid },
        { offset: 1, eid: this._config.entities.solcast_tomorrow || `${prefix}_tomorrow` },
        { offset: 2, eid: `${prefix}_day_3` },
        { offset: 3, eid: `${prefix}_day_4` },
        { offset: 4, eid: `${prefix}_day_5` },
        { offset: 5, eid: `${prefix}_day_6` },
        { offset: 6, eid: `${prefix}_day_7` },
      ];

      const now = new Date();
      const days = [];
      dayConfigs.forEach((cfg) => {
        const info = readState(cfg.eid);
        if (!info) return;
        const dt = new Date(now.getFullYear(), now.getMonth(), now.getDate() + cfg.offset);
        const label = cfg.offset === 0 ? 'Today' : dt.toLocaleDateString('en-GB', { weekday: 'short' });
        const dateShort = dt.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
        const p10 = Number(info.attrs.estimate10);
        const p90 = Number(info.attrs.estimate90);
        days.push({
          offset: cfg.offset,
          label,
          dateShort,
          kwh: info.val,
          p10: Number.isFinite(p10) ? p10 : null,
          p90: Number.isFinite(p90) ? p90 : null,
        });
      });

      if (days.length < 2) return null;
      const totalWeekKwh = days.reduce((acc, d) => acc + d.kwh, 0);
      return {
        days,
        totalWeekKwh,
        remainingTodayKwh: remObj ? remObj.val : null,
      };
    }

    _buildSolcastOutlookSvg() {
      const outlook = this._getSolcastWeekOutlook();
      if (!outlook) return '';

      const { days, totalWeekKwh, remainingTodayKwh } = outlook;
      const pvDaily = this._getPvDailyKwh();
      const maxDayKwh = Math.max(2.0, ...days.map((d) => d.kwh), days[0] && days[0].offset === 0 ? pvDaily : 0);
      const scaleMax = Math.ceil(maxDayKwh * 1.15);

      let peakIdx = 0;
      days.forEach((d, i) => {
        if (d.kwh > days[peakIdx].kwh) peakIdx = i;
      });

      const W = 560, H = 152, padL = 34, padR = 14, padT = 22, padB = 28;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const slotW = plotW / days.length;
      const barW = Math.min(44, slotW * 0.56);
      const yFor = (v) => padT + (1 - Math.max(0, Math.min(scaleMax, v)) / scaleMax) * plotH;

      const gridSvg = [0, scaleMax * 0.5, scaleMax].map((lvl) => {
        const y = yFor(lvl).toFixed(1);
        return `
          <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="${lvl === 0 ? '' : '3 3'}" />
          <text x="${padL - 6}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="end">${lvl.toFixed(0)}</text>
        `;
      }).join('');

      const barsSvg = days.map((d, i) => {
        const cx = padL + (i + 0.5) * slotW;
        const bx = cx - barW / 2;
        const baseY = padT + plotH;
        const isToday = d.offset === 0;
        const isPeak = i === peakIdx && d.kwh > 0.5;
        const topVal = isToday ? Math.max(d.kwh, pvDaily) : d.kwh;
        const topY = yFor(topVal);
        const totalH = Math.max(3, baseY - topY);

        const rangeTip = d.p10 !== null && d.p90 !== null
          ? ` (P10–P90: ${d.p10.toFixed(1)}–${d.p90.toFixed(1)} kWh)`
          : '';
        const tipText = isToday
          ? `Today (${this._escHtml(d.dateShort)}) — Forecast: ${d.kwh.toFixed(1)} kWh · Generated: ${pvDaily.toFixed(1)} kWh${remainingTodayKwh !== null ? ` · Remaining: ${remainingTodayKwh.toFixed(1)} kWh` : ''}${this._escHtml(rangeTip)}`
          : `${this._escHtml(d.label)} ${this._escHtml(d.dateShort)} — Forecast: ${d.kwh.toFixed(1)} kWh${this._escHtml(rangeTip)}`;

        let barBody = '';
        if (isToday) {
          const genVal = Math.min(topVal, pvDaily);
          const genY = yFor(genVal);
          const genH = Math.max(0, baseY - genY);
          barBody = `
            <rect x="${bx.toFixed(1)}" y="${topY.toFixed(1)}" width="${barW.toFixed(1)}" height="${totalH.toFixed(1)}" rx="5" fill="rgba(255, 193, 7, 0.24)" stroke="rgba(255, 193, 7, 0.65)" stroke-width="1"><title>${tipText}</title></rect>
            ${genH > 1.5 ? `<rect x="${bx.toFixed(1)}" y="${genY.toFixed(1)}" width="${barW.toFixed(1)}" height="${genH.toFixed(1)}" rx="5" fill="url(#gridiqSolTodayGrad)"><title>${tipText}</title></rect>` : ''}
          `;
        } else {
          const fill = isPeak ? 'url(#gridiqSolPeakGrad)' : 'url(#gridiqSolWeekGrad)';
          const strokeAttr = isPeak ? ' stroke="#FFE082" stroke-width="1.1"' : '';
          barBody = `<rect x="${bx.toFixed(1)}" y="${topY.toFixed(1)}" width="${barW.toFixed(1)}" height="${totalH.toFixed(1)}" rx="5" fill="${fill}"${strokeAttr}><title>${tipText}</title></rect>`;
        }

        return `
          <g>
            ${barBody}
            <text x="${cx.toFixed(1)}" y="${(topY - 5).toFixed(1)}" fill="${isPeak ? '#FFE082' : isToday ? '#FFC107' : 'rgba(255,255,255,0.85)'}" font-size="10.5" font-weight="700" text-anchor="middle">${d.kwh.toFixed(1)}</text>
            <text x="${cx.toFixed(1)}" y="${H - 13}" fill="${isToday ? '#FFC107' : 'rgba(255,255,255,0.82)'}" font-size="10" font-weight="${isToday || isPeak ? '700' : '600'}" text-anchor="middle">${this._escHtml(d.label)}</text>
            <text x="${cx.toFixed(1)}" y="${H - 3}" fill="rgba(255,255,255,0.42)" font-size="8.5" text-anchor="middle">${this._escHtml(d.dateShort)}</text>
          </g>
        `;
      }).join('');

      return `
        <div class="chart-card" style="margin-bottom:14px;">
          <div class="chart-header">
            <div class="chart-title-wrap">
              <span class="chart-title">${this._escHtml(outlook.days.length >= 5 ? '7-Day' : `${outlook.days.length}-Day`)} ${this._escHtml(outlook.providerLabel || this._getSolarForecastMeta().shortLabel)} Generation Outlook (kWh)</span>
              <span class="var-pill var-amber">7-Day: ${totalWeekKwh.toFixed(1)} kWh</span>
              ${remainingTodayKwh !== null ? `<span class="var-pill var-cyan">Remaining Today: ${remainingTodayKwh.toFixed(1)} kWh</span>` : ''}
            </div>
            <div class="chart-legend">
              <span class="leg"><i style="background:#FFC107"></i>Generated Today</span>
              <span class="leg"><i style="background:rgba(255,193,7,0.3);border:1px solid rgba(255,193,7,0.7)"></i>Remaining Today</span>
              <span class="leg"><i style="background:#FFD54F"></i>Peak Day</span>
            </div>
          </div>
          <svg viewBox="0 0 ${W} ${H}" class="pace-svg">
            <defs>
              <linearGradient id="gridiqSolTodayGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#FFD54F" />
                <stop offset="100%" stop-color="#FF8F00" />
              </linearGradient>
              <linearGradient id="gridiqSolPeakGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#FFE082" />
                <stop offset="100%" stop-color="#FFB300" />
              </linearGradient>
              <linearGradient id="gridiqSolWeekGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#FFB300" stop-opacity="0.88" />
                <stop offset="100%" stop-color="#E65100" stop-opacity="0.45" />
              </linearGradient>
            </defs>
            ${gridSvg}
            ${barsSvg}
          </svg>
        </div>
      `;
    }

    // -------------------------------------------------------------------------
    // AGENDA TRAJECTORY CHART (SUPPORTS TODAY / TOMORROW / CONTINUOUS 48H)
    // -------------------------------------------------------------------------
    _buildTrajectorySvg(variance, horizon = 'Today', planObj = null) {
      const selectedPlan = planObj || this._getSelectedPairingPlan();
      const activeId = this._getActivePairingId();
      const isViewingActive = selectedPlan && selectedPlan.pairing_id === activeId;

      const isTomorrow = horizon === 'Tomorrow';
      const is48h = horizon === '48h';
      const showActuals = !isTomorrow;

      const now = new Date();
      const midnightToday = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0).getTime();
      const midnightTomorrow = midnightToday + 24 * 3600 * 1000;
      const startWindow = isTomorrow ? midnightTomorrow : midnightToday;
      const endWindow = is48h ? (midnightToday + 48 * 3600 * 1000) : (startWindow + 24 * 3600 * 1000);
      const nowMs = now.getTime();

      const socPts = Array.isArray(selectedPlan.soc) ? selectedPlan.soc : [];
      const expSchedPts = Array.isArray(selectedPlan.export_sched) ? selectedPlan.export_sched : [];
      const allRows = [
        ...(Array.isArray(selectedPlan.plan) ? selectedPlan.plan : []),
        ...(Array.isArray(selectedPlan.plan_tomorrow) ? selectedPlan.plan_tomorrow : []),
      ];

      const trajSlotMin = this._getPlanSlotMinutes(selectedPlan);
      const trajSlotMs = trajSlotMin * 60000;
      let powPts = [];
      if (expSchedPts.length) {
        powPts = expSchedPts.map((p) => [p[0], p[1] < 0 ? Math.abs(Number(p[1])) : 0]);
      } else if (allRows.length) {
        powPts = allRows.map((row, idx) => {
          const ts = row && row.start_ms !== undefined ? Number(row.start_ms) : midnightToday + idx * trajSlotMs;
          const expKw = row && row.state === '📤' ? Math.max(0, Number(row.kw || 0)) : 0;
          return [ts, expKw];
        });
      }

      const floorPct = Math.min(100, Math.max(0, Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20))));
      const actualSoc = variance.actualSoc;
      const hasGridPower = Boolean(this._config.entities.grid_power && this._st('grid_power'));
      const liveExportKw = hasGridPower
        ? Math.max(0, -this._readKw('grid_power'))
        : Math.max(0, this._num('dispatcher_sensor', 0));

      const winSoc = socPts.filter((p) => Array.isArray(p) && p[0] >= startWindow && p[0] <= endWindow);
      const winPow = powPts.filter((p) => Array.isArray(p) && p[0] >= startWindow && p[0] <= endWindow);

      const maxPlanExp = winPow.reduce((m, p) => Math.max(m, Number(p[1]) || 0), 0);
      const maxActExp = showActuals
        ? this._actualExportPts.reduce((m, p) => Math.max(m, Number(p[1]) || 0), liveExportKw)
        : 0;
      const cfgMaxExp = this._st('max_export_rate') ? this._num('max_export_rate', 10) : 10;
      const rawKwPeak = Math.max(4, cfgMaxExp, maxPlanExp, maxActExp);
      const maxKwScale = Math.max(4, Math.ceil(rawKwPeak / 4) * 4);

      const W = 500, H = 190, padL = 36, padR = 38, padT = 14, padB = 24;
      const plotW = W - padL - padR, plotH = H - padT - padB;

      const xForTs = (ts) => padL + Math.max(0, Math.min(1, (ts - startWindow) / (endWindow - startWindow))) * plotW;
      const yForSoc = (pct) => padT + (1 - Math.max(0, Math.min(100, pct)) / 100) * plotH;
      const yForKw = (kw) => padT + (1 - Math.max(0, Math.min(maxKwScale, kw)) / maxKwScale) * plotH;

      const gridSvg = [0, 25, 50, 75, 100].map((lvl) => {
        const y = yForSoc(lvl).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 6}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="10" text-anchor="end">${lvl}%</text>`;
      }).join('');

      const kwStep = maxKwScale / 4;
      const kwAxisSvg = [0, kwStep, kwStep * 2, kwStep * 3, maxKwScale].map((kw) => {
        const y = yForKw(kw).toFixed(1);
        return `<text x="${W - padR + 6}" y="${Number(y) + 3.5}" fill="rgba(41, 182, 246, 0.78)" font-size="10" text-anchor="start">${kw}kW</text>`;
      }).join('');

      const hourTicks = is48h
        ? [0, 12, 24, 36, 48].map((hr) => {
            const x = xForTs(startWindow + hr * 3600 * 1000).toFixed(1);
            const label = hr === 0 ? 'Today 00h' : hr === 12 ? '12:00' : hr === 24 ? 'Midnight' : hr === 36 ? 'Tom 12h' : '48h';
            return `<text x="${x}" y="${H - 6}" fill="${hr === 24 ? '#80DEEA' : 'rgba(255,255,255,0.48)'}" font-size="9.5" text-anchor="middle">${label}</text>`;
          }).join('')
        : [0, 4, 8, 12, 16, 20, 24].map((hr) => {
            const x = xForTs(startWindow + hr * 3600 * 1000).toFixed(1);
            const label = hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`;
            return `<text x="${x}" y="${H - 6}" fill="rgba(255,255,255,0.48)" font-size="10" text-anchor="middle">${label}</text>`;
          }).join('');

      const midnightDividerSvg = is48h
        ? `<line x1="${xForTs(midnightTomorrow).toFixed(1)}" y1="${padT}" x2="${xForTs(midnightTomorrow).toFixed(1)}" y2="${padT + plotH}" stroke="rgba(128, 222, 234, 0.38)" stroke-width="1.2" stroke-dasharray="3 3" />`
        : '';

      let planExpLineSvg = '';
      if (winPow.length > 0) {
        const stepCoords = [];
        for (let i = 0; i < winPow.length; i++) {
          const st = winPow[i][0];
          const et = i + 1 < winPow.length ? winPow[i + 1][0] : Math.min(endWindow, st + trajSlotMs);
          const expKw = winPow[i][1] > 0 ? Math.min(maxKwScale, winPow[i][1]) : 0;
          const y = yForKw(expKw).toFixed(1);
          stepCoords.push(`${xForTs(st).toFixed(1)},${y}`, `${xForTs(et).toFixed(1)},${y}`);
        }
        planExpLineSvg = `<polyline points="${stepCoords.join(' ')}" fill="none" stroke="#29B6F6" stroke-width="1.8" stroke-dasharray="4 3" opacity="0.88" />`;
      }

      let actualExpLineSvg = '';
      if (showActuals) {
        const expSeries = [...this._actualExportPts, [nowMs, liveExportKw]];
        if (expSeries.length > 0) {
          const stepCoords = [];
          for (let i = 0; i < expSeries.length; i++) {
            const t0 = expSeries[i][0];
            const t1 = i + 1 < expSeries.length ? expSeries[i + 1][0] : nowMs;
            const y = yForKw(Math.min(maxKwScale, Math.max(0, expSeries[i][1]))).toFixed(1);
            stepCoords.push(`${xForTs(t0).toFixed(1)},${y}`, `${xForTs(t1).toFixed(1)},${y}`);
          }
          actualExpLineSvg = `<polyline points="${stepCoords.join(' ')}" fill="none" stroke="#FF7043" stroke-width="2.2" stroke-linejoin="round" />`;
        }
      }

      const rawP10 = isViewingActive ? (Array.isArray(selectedPlan.soc_p10) && selectedPlan.soc_p10.length ? selectedPlan.soc_p10 : (this._attr('simulator_sensor', 'active_soc_p10', []) || [])) : [];
      const rawP90 = isViewingActive ? (Array.isArray(selectedPlan.soc_p90) && selectedPlan.soc_p90.length ? selectedPlan.soc_p90 : (this._attr('simulator_sensor', 'active_soc_p90', []) || [])) : [];
      const winP10 = rawP10.filter((p) => Array.isArray(p) && p[0] >= startWindow && p[0] <= endWindow);
      const winP90 = rawP90.filter((p) => Array.isArray(p) && p[0] >= startWindow && p[0] <= endWindow);
      let riskBandSvg = '';
      let hasRiskBand = false;
      if (winP10.length > 1 && winP90.length > 1) {
        const nBand = Math.min(winP10.length, winP90.length);
        const hasSpread = winP10.slice(0, nBand).some((p, i) => Math.abs(Number(winP90[i][1]) - Number(p[1])) >= 0.8);
        if (hasSpread) {
          hasRiskBand = true;
          const upperPts = winP90.slice(0, nBand).map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
          const lowerPts = winP10.slice(0, nBand).reverse().map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
          const p10LinePts = winP10.slice(0, nBand).map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
          const minP10Attr = this._attr('simulator_sensor', 'min_soc_p10_pct', null);
          const loadBufAttr = this._attr('simulator_sensor', 'p10_load_buffer_pct', null);
          const bandTip = `P10–P90 Confidence Band${minP10Attr !== null ? ` · Cloudy/Heavy-Load P10 Min: ${Number(minP10Attr).toFixed(0)}%` : ''}${loadBufAttr !== null ? ` · Auto P10 Load +${Number(loadBufAttr).toFixed(0)}%` : ''}`;
          riskBandSvg = `<polygon points="${upperPts.join(' ')} ${lowerPts.join(' ')}" fill="rgba(179, 136, 255, 0.14)" stroke="none"><title>${this._escHtml(bandTip)}</title></polygon><polyline points="${p10LinePts.join(' ')}" fill="none" stroke="rgba(255, 179, 0, 0.48)" stroke-width="1.2" stroke-dasharray="2 3" />`;
        }
      }

      let planSocLineSvg = '', planSocAreaSvg = '';
      if (winSoc.length > 1) {
        const coords = winSoc.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
        const baseY = (padT + plotH).toFixed(1);
        planSocAreaSvg = `<polygon points="${xForTs(winSoc[0][0]).toFixed(1)},${baseY} ${coords.join(' ')} ${xForTs(winSoc[winSoc.length - 1][0]).toFixed(1)},${baseY}" fill="url(#gridiqSocGrad)" />`;
        planSocLineSvg = `<polyline points="${coords.join(' ')}" fill="none" stroke="#B388FF" stroke-width="2" stroke-dasharray="4 2" stroke-linejoin="round" />`;
      }

      let actualSocLineSvg = '';
      if (showActuals) {
        const socSeries = actualSoc !== null ? [...this._actualSocPts, [nowMs, actualSoc]] : [...this._actualSocPts];
        if (socSeries.length > 1) {
          const coords = socSeries.map((pt) => `${xForTs(pt[0]).toFixed(1)},${yForSoc(pt[1]).toFixed(1)}`);
          actualSocLineSvg = `<polyline points="${coords.join(' ')}" fill="none" stroke="#00E676" stroke-width="2.5" stroke-linejoin="round" />`;
        }
      }

      const floorY = yForSoc(floorPct);
      const floorSvg = showActuals
        ? `<line x1="${padL}" y1="${floorY.toFixed(1)}" x2="${W - padR}" y2="${floorY.toFixed(1)}" stroke="rgba(255, 179, 0, 0.55)" stroke-width="1.2" stroke-dasharray="4 4" /><text x="${padL + 5}" y="${(floorY - 4).toFixed(1)}" fill="#FFB300" font-size="9.5" font-weight="600" text-anchor="start">Dyn Floor (${floorPct.toFixed(0)}%)</text>`
        : '';

      let nowSvg = '';
      if (showActuals) {
        const nowX = xForTs(nowMs), nowExpY = yForKw(liveExportKw);
        const dotColor = variance.status === 'behind' ? '#FF5252' : '#00E676';

        let deltaLineSvg = '';
        let liveSocDotSvg = '';
        if (actualSoc !== null) {
          const nowY = yForSoc(actualSoc);
          if (isViewingActive && variance.planSocNow !== null && Math.abs(variance.deltaPct) >= 0.3) {
            const planY = yForSoc(variance.planSocNow);
            deltaLineSvg = `<line x1="${nowX.toFixed(1)}" y1="${planY.toFixed(1)}" x2="${nowX.toFixed(1)}" y2="${nowY.toFixed(1)}" stroke="${dotColor}" stroke-width="3.2" stroke-linecap="round" /><circle cx="${nowX.toFixed(1)}" cy="${planY.toFixed(1)}" r="2.8" fill="#B388FF" />`;
          }
          liveSocDotSvg = `<circle cx="${nowX.toFixed(1)}" cy="${nowY.toFixed(1)}" r="4.6" fill="${dotColor}" stroke="#111318" stroke-width="1.8" />`;
        }

        nowSvg = `
          <line x1="${nowX.toFixed(1)}" y1="${padT}" x2="${nowX.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255, 214, 0, 0.5)" stroke-width="1.2" stroke-dasharray="2 2" />
          ${deltaLineSvg}
          ${liveExportKw > 0.05 ? `<circle cx="${nowX.toFixed(1)}" cy="${nowExpY.toFixed(1)}" r="3.6" fill="#FF7043" stroke="#111318" stroke-width="1.5" />` : ''}
          ${liveSocDotSvg}
        `;
      }

      let badgeHtml = '';
      if (showActuals && isViewingActive && actualSoc !== null && variance.planSocNow !== null) {
        const sign = variance.deltaPct > 0 ? '+' : '';
        const cls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
        const lbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';
        badgeHtml = `<span class="var-pill ${cls}">${lbl}: ${sign}${variance.deltaPct.toFixed(1)}% (${sign}${variance.deltaKwh.toFixed(1)} kWh)</span>`;
      } else if (selectedPlan && selectedPlan.carryover_note) {
        badgeHtml = `<span class="var-pill var-cyan">${this._escHtml(selectedPlan.carryover_note)}</span>`;
      }

      const riskModeAttr = String(this._attr('simulator_sensor', 'risk_optimization_mode', '') || '');
      const minP10BadgeVal = this._attr('simulator_sensor', 'min_soc_p10_pct', null);
      const loadBufBadgeVal = this._attr('simulator_sensor', 'p10_load_buffer_pct', null);
      if (isViewingActive && riskModeAttr.startsWith('stochastic') && minP10BadgeVal !== null) {
        const bufTxt = loadBufBadgeVal !== null ? ` · Load +${Number(loadBufBadgeVal).toFixed(0)}%` : '';
        badgeHtml += `<span class="var-pill var-cyan" title="${this._escHtml(String(this._attr('simulator_sensor', 'risk_summary', '') || 'Closed-loop stochastic P10/P50/P90 risk optimization'))}">P10 Min ${Number(minP10BadgeVal).toFixed(0)}%${bufTxt}</span>`;
      }

      const riskLegHtml = hasRiskBand
        ? '<span class="leg"><i style="background:rgba(179,136,255,0.45);border:1px dashed rgba(255,179,0,0.75)"></i>P10–P90 Band</span>'
        : '';
      const legendHtml = showActuals
        ? `
          <span class="leg"><i style="background:#00E676"></i>Actual SoC</span>
          <span class="leg"><i style="background:#B388FF"></i>Plan SoC</span>
          ${riskLegHtml}
          <span class="leg"><i style="background:#FF7043"></i>Actual Exp</span>
          <span class="leg"><i style="background:#29B6F6"></i>Plan Exp</span>
        `
        : `
          <span class="leg"><i style="background:#B388FF"></i>Plan SoC</span>
          ${riskLegHtml}
          <span class="leg"><i style="background:#29B6F6"></i>Plan Exp</span>
        `;

      const flexSnap = this._getFlexibilitySnapshot();
      const flexEvs = Array.isArray(flexSnap.events) ? flexSnap.events : [];
      const flexBandsSvg = flexEvs
        .filter((ev) => ev && ev.joined && !ev.suppressed_by_overlap && Number(ev.end_ms) > startWindow && Number(ev.start_ms) < endWindow)
        .map((ev) => {
          const x0 = xForTs(Math.max(startWindow, Number(ev.start_ms)));
          const x1 = xForTs(Math.min(endWindow, Number(ev.end_ms)));
          const bw = Math.max(4, x1 - x0);
          const isAxle = ev.provider === 'axle';
          const isYield = isAxle && ev.dispatch_mode === 'events_only';
          const isDown = ev.direction === 'power_down';
          const isHappy = ev.session_subtype === 'happy_hour';
          const fill = isYield ? 'rgba(38, 198, 218, 0.14)' : (isDown ? 'rgba(255, 193, 7, 0.14)' : 'rgba(0, 229, 255, 0.13)');
          const stroke = isYield ? 'rgba(77, 208, 225, 0.55)' : (isDown ? 'rgba(255, 213, 79, 0.55)' : 'rgba(132, 255, 255, 0.55)');
          const tag = isYield
            ? 'Axle VPP'
            : (isAxle
              ? (isDown ? 'Axle Export' : 'Axle Import')
              : (isDown ? 'Power Down' : (isHappy ? 'Happy Hour' : (ev.provider === 'calendar' ? 'Free Energy' : 'Power Up'))));
          const tx = Math.min(W - padR - 22, Math.max(padL + 22, x0 + bw * 0.5));
          return `<rect x="${x0.toFixed(1)}" y="${padT}" width="${bw.toFixed(1)}" height="${plotH}" fill="${fill}" stroke="${stroke}" stroke-width="0.9" stroke-dasharray="2 2" /><text x="${tx.toFixed(1)}" y="${padT + 9}" fill="${stroke}" font-size="8.5" font-weight="700" text-anchor="middle">${tag}</text>`;
        })
        .join('');

      const chartTitle = `${is48h ? '48-Hour' : '24-Hour'} Trajectory · ${this._escHtml(selectedPlan.short_label || selectedPlan.label)} (${this._escHtml(horizon)})`;

      return `
        <div class="chart-card" style="margin-bottom:12px;">
          <div class="chart-header">
            <div class="chart-title-wrap"><span class="chart-title">${chartTitle}</span>${badgeHtml}</div>
            <div class="chart-legend">${legendHtml}</div>
          </div>
          <svg viewBox="0 0 ${W} ${H}" class="traj-svg">
            <defs><linearGradient id="gridiqSocGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#B388FF" stop-opacity="0.18" /><stop offset="100%" stop-color="#B388FF" stop-opacity="0.0" /></linearGradient></defs>
            ${flexBandsSvg}${gridSvg}${kwAxisSvg}${midnightDividerSvg}${planSocAreaSvg}${riskBandSvg}${floorSvg}${planExpLineSvg}${actualExpLineSvg}${planSocLineSvg}${actualSocLineSvg}${nowSvg}${hourTicks}
          </svg>
        </div>
      `;
    }

    _buildEnergyPaceChartInnerHtml(pace) {
      const {
        curHr,
        hrFrac,
        actUsageArr,
        actSolarArr,
        actHpArr,
        predUsageArr,
        predSolarArr,
        predHpArr,
        hasHpData,
      } = pace;

      const startHr = 0, endHr = 23, numHrs = 24;
      let maxVal = 1.5;
      for (let h = startHr; h <= endHr; h++) {
        maxVal = Math.max(
          maxVal,
          actUsageArr[h] || 0,
          actSolarArr[h] || 0,
          predUsageArr[h] || 0,
          predSolarArr[h] || 0,
          hasHpData ? (actHpArr[h] || 0) : 0,
          hasHpData && predHpArr[h] !== null ? predHpArr[h] : 0
        );
      }
      maxVal = Math.ceil(maxVal * 10) / 10;

      const W = 500, H = 160, padL = 36, padR = 18, padT = 12, padB = 22;
      const plotW = W - padL - padR, plotH = H - padT - padB, slotW = plotW / numHrs;
      const yForVal = (v) => padT + (1 - Math.max(0, Math.min(maxVal, v)) / maxVal) * plotH;

      const gridSvg = [0, maxVal * 0.5, maxVal].map((lvl) => {
        const y = yForVal(lvl).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-width="1" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="end">${lvl.toFixed(1)}</text>`;
      }).join('');

      const barsSvg = [], predUsageCoords = [], predSolarCoords = [], predHpSegments = [];
      let curHpSeg = [];

      for (let i = 0; i < numHrs; i++) {
        const h = startHr + i;
        const cx = padL + (i + 0.5) * slotW;
        const singleBarW = hasHpData ? Math.max(3.0, slotW * 0.25) : Math.max(4.0, slotW * 0.34);
        const barGap = 1.0;
        const loadX = hasHpData ? cx - singleBarW * 1.5 - barGap : cx - singleBarW - 0.8;
        const solarX = hasHpData ? cx - singleBarW * 0.5 : cx + 0.8;
        const hpX = cx + singleBarW * 0.5 + barGap;

        const actU = actUsageArr[h] || 0, actS = actSolarArr[h] || 0, actH = actHpArr[h] || 0;
        const predU = predUsageArr[h] || 0, predS = predSolarArr[h] || 0;
        const prog = h < curHr ? 1.0 : Math.max(0.15, hrFrac);

        if (h <= curHr && actU > 0.01) {
          const y = yForVal(actU), bh = padT + plotH - y;
          barsSvg.push(`<rect x="${loadX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${actU > predU * prog * 1.05 ? 'rgba(255, 82, 82, 0.68)' : 'rgba(0, 230, 118, 0.50)'}" />`);
        }
        if (h <= curHr && actS > 0.005) {
          const y = yForVal(actS), bh = padT + plotH - y;
          const under = actS < predS * prog * 0.90;
          barsSvg.push(`<rect x="${solarX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${under ? 'rgba(121, 134, 203, 0.78)' : 'rgba(255, 213, 79, 0.85)'}" />`);
          if (bh >= 3) barsSvg.push(`<line x1="${solarX.toFixed(1)}" y1="${y.toFixed(1)}" x2="${(solarX + singleBarW).toFixed(1)}" y2="${y.toFixed(1)}" stroke="${under ? '#9FA8DA' : '#00E676'}" stroke-width="2" />`);
        }
        if (hasHpData && h <= curHr && actH > 0.005) {
          const y = yForVal(actH), bh = padT + plotH - y;
          barsSvg.push(`<rect x="${hpX.toFixed(1)}" y="${y.toFixed(1)}" width="${singleBarW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="rgba(255, 112, 67, 0.85)" />`);
        }

        predUsageCoords.push(`${cx.toFixed(1)},${yForVal(predU).toFixed(1)}`);
        predSolarCoords.push(`${cx.toFixed(1)},${yForVal(predS).toFixed(1)}`);

        if (hasHpData) {
          if (predHpArr[h] !== null) curHpSeg.push(`${cx.toFixed(1)},${yForVal(predHpArr[h]).toFixed(1)}`);
          else if (curHpSeg.length) { predHpSegments.push(curHpSeg); curHpSeg = []; }
        }
      }
      if (curHpSeg.length) predHpSegments.push(curHpSeg);

      const xLabels = [0, 4, 8, 12, 16, 20, 24].map((hr) => {
        const x = (padL + (hr / 24) * plotW).toFixed(1);
        const label = hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`;
        return `<text x="${x}" y="${H - 5}" fill="rgba(255,255,255,0.48)" font-size="9.5" text-anchor="middle">${label}</text>`;
      });

      const nowX = (padL + ((curHr + hrFrac) / 24) * plotW).toFixed(1);
      const nowLineSvg = `<line x1="${nowX}" y1="${padT}" x2="${nowX}" y2="${padT + plotH}" stroke="rgba(255, 214, 0, 0.42)" stroke-width="1.2" stroke-dasharray="2 2" />`;

      const predHpLinesSvg = predHpSegments.map((seg) => {
        if (seg.length === 1) {
          const [px, py] = seg[0].split(',');
          return `<circle cx="${px}" cy="${py}" r="2.2" fill="#FF7043" />`;
        }
        return `<polyline points="${seg.join(' ')}" fill="none" stroke="#FF7043" stroke-width="2" stroke-linejoin="round" />`;
      }).join('');

      return `
        <div class="chart-card">
          <svg viewBox="0 0 ${W} ${H}" class="pace-svg">
            ${gridSvg}${barsSvg.join('')}
            <polyline points="${predSolarCoords.join(' ')}" fill="none" stroke="#FFC107" stroke-width="1.8" stroke-dasharray="3 3" />
            <polyline points="${predUsageCoords.join(' ')}" fill="none" stroke="#42A5F5" stroke-width="2" />
            ${predHpLinesSvg}${nowLineSvg}${xLabels.join('')}
          </svg>
          <div class="chart-legend" style="margin-top:5px;">
            <span class="leg"><i style="background:rgba(0,230,118,0.65)"></i>Load (Under)</span>
            <span class="leg"><i style="background:rgba(255,82,82,0.75)"></i>Load (Over)</span>
            <span class="leg"><i style="background:rgba(255,213,79,0.9);border-top:2px solid #00E676"></i>PV (Above)</span>
            <span class="leg"><i style="background:rgba(121,134,203,0.85);border-top:2px solid #9FA8DA"></i>PV (Below)</span>
            ${hasHpData ? '<span class="leg"><i style="background:rgba(255,112,67,0.85)"></i>Actual HP</span>' : ''}
            <span class="leg"><i style="background:#42A5F5"></i>Pred Load</span>
            <span class="leg"><i style="background:#FFC107"></i>Pred PV</span>
            ${hasHpData ? '<span class="leg"><i style="background:#FF7043"></i>Pred HP</span>' : ''}
          </div>
        </div>
      `;
    }

    _renderEnergyPaceDrawer() {
      const pace = this._getEnergyPaceSummary();
      const isOpen = Boolean(this._paceDrawerOpen);
      const loadGood = pace.usageDelta <= 0.15;
      const pvGood = pace.solarDelta >= -0.15;
      const fmtDelta = (v) => `${v > 0 ? '+' : ''}${v.toFixed(1)}`;

      let hpCellHtml = '';
      if (pace.hasHpData) {
        const hasHpDelta = pace.hpDelta !== null;
        const hpGood = hasHpDelta && pace.hpDelta <= 0.25;
        const hpCellCls = hasHpDelta ? (hpGood ? 'pace-cell-good' : 'pace-cell-bad') : 'pace-cell-neutral';
        const hpDeltaTxt = hasHpDelta ? fmtDelta(pace.hpDelta) : `Day ${pace.predHpTotal.toFixed(0)}`;
        const hpDeltaCls = hasHpDelta ? (hpGood ? 'green' : 'red') : 'amber';
        hpCellHtml = `
          <div class="pace-cell ${hpCellCls}">
            <div class="pace-cell-top">
              <span class="pace-cell-lbl">Heat Pump</span>
              <span class="pace-cell-delta ${hpDeltaCls}">${hpDeltaTxt}</span>
            </div>
            <div class="pace-cell-val">${pace.actHpToNow.toFixed(1)} <span class="pace-of">/ ${pace.hpTarget.toFixed(1)}</span></div>
          </div>
        `;
      }

      return `
        <div class="pace-drawer ${isOpen ? 'open' : ''}">
          <button type="button" class="pace-drawer-toggle" data-action="toggle-pace-drawer" aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="pace-drawer-head">
              <span class="pace-drawer-title">Daily Energy Pace</span>
              <span class="pace-drawer-meta"><span>Actual / Forecast · kWh</span><span class="pace-drawer-chev">▾</span></span>
            </div>
            <div class="pace-grid ${pace.hasHpData ? '' : 'pace-grid-2'}">
              <div class="pace-cell ${loadGood ? 'pace-cell-good' : 'pace-cell-bad'}">
                <div class="pace-cell-top">
                  <span class="pace-cell-lbl">Load</span>
                  <span class="pace-cell-delta ${loadGood ? 'green' : 'red'}">${fmtDelta(pace.usageDelta)}</span>
                </div>
                <div class="pace-cell-val">${pace.actUsageToNow.toFixed(1)} <span class="pace-of">/ ${pace.predUsageToNow.toFixed(1)}</span></div>
              </div>
              <div class="pace-cell ${pvGood ? 'pace-cell-good' : 'pace-cell-bad'}">
                <div class="pace-cell-top">
                  <span class="pace-cell-lbl">Solar</span>
                  <span class="pace-cell-delta ${pvGood ? 'green' : 'red'}">${fmtDelta(pace.solarDelta)}</span>
                </div>
                <div class="pace-cell-val">${pace.actSolarToNow.toFixed(1)} <span class="pace-of">/ ${pace.predSolarToNow.toFixed(1)}</span></div>
              </div>
              ${hpCellHtml}
            </div>
          </button>
          ${isOpen ? `<div class="pace-drawer-body">${this._buildEnergyPaceChartInnerHtml(pace)}</div>` : ''}
        </div>
      `;
    }

    // -------------------------------------------------------------------------
    // RATES TAB (MULTI-SUPPLIER, CONFIRMED VS FORECAST, 24H / 48H)
    // -------------------------------------------------------------------------
    _classifyRatePill(rateP, mode, triggerP) {
      if (rateP === null || !Number.isFinite(rateP)) return { cls: 'rate-low', bar: 'rgba(255,255,255,0.2)' };
      if (mode === 'export') {
        if (rateP <= 0) return { cls: 'rate-danger', bar: '#EF5350' };
        if (rateP >= triggerP) return { cls: 'rate-spike', bar: '#00E676' };
        if (rateP >= 25) return { cls: 'rate-high', bar: '#4CAF50' };
        if (rateP >= 12) return { cls: 'rate-mid', bar: '#26A69A' };
        return { cls: 'rate-low', bar: 'rgba(255,255,255,0.32)' };
      }
      if (rateP <= 0) return { cls: 'rate-plunge', bar: '#00E5FF' };
      if (rateP < 12) return { cls: 'rate-high', bar: '#00E676' };
      if (rateP < 25) return { cls: 'rate-warn', bar: '#FFA726' };
      return { cls: 'rate-danger', bar: '#EF5350' };
    }

    _getPlanSlotMinutes(planObj) {
      if (planObj && Number(planObj.slot_minutes) === 15) return 15;
      if (planObj && Array.isArray(planObj.import_p) && planObj.import_p.length >= 144) return 15;
      if (planObj && Array.isArray(planObj.plan) && planObj.plan.length >= 72) return 15;
      if (this._tariffPlansData && Number(this._tariffPlansData.slot_minutes) === 15) return 15;
      if (Number(this._attr('simulator_sensor', 'slot_minutes', 30)) === 15) return 15;
      return 30;
    }

    _getRatesSeriesForPairing(planObj, mode, horizon) {
      const slotMinutes = this._getPlanSlotMinutes(planObj);
      const slotsPerDay = Math.round(1440 / slotMinutes);
      const slotsPerHr = Math.round(60 / slotMinutes);
      const isTomorrow = horizon === 'Tomorrow';
      const is48h = horizon === '48h';
      const startIdx = isTomorrow ? slotsPerDay : 0;
      const endIdx = is48h ? (slotsPerDay * 2) : (startIdx + slotsPerDay);

      const allRows = [
        ...(Array.isArray(planObj.plan) ? planObj.plan : []),
        ...(Array.isArray(planObj.plan_tomorrow) ? planObj.plan_tomorrow : []),
      ];
      const rateArr = mode === 'export'
        ? (Array.isArray(planObj.export_p) ? planObj.export_p : [])
        : (Array.isArray(planObj.import_p) ? planObj.import_p : []);
      const confArr = mode === 'export'
        ? (Array.isArray(planObj.confirmed_export_mask) ? planObj.confirmed_export_mask : [])
        : (Array.isArray(planObj.confirmed_import_mask) ? planObj.confirmed_import_mask : []);

      const slots = [];
      let confirmedCount = 0;
      let forecastCount = 0;

      for (let rawIdx = startIdx; rawIdx < endIdx; rawIdx++) {
        const localIdx = rawIdx - startIdx;
        const dayIdx = rawIdx >= slotsPerDay ? 1 : 0;
        const slotOfDay = rawIdx % slotsPerDay;
        const hr = Math.floor(slotOfDay / slotsPerHr);
        const min = (slotOfDay % slotsPerHr) * slotMinutes;
        const hhmm = `${String(hr).padStart(2, '0')}:${String(min).padStart(2, '0')}`;
        const timeLabel = is48h ? `${dayIdx === 0 ? 'Tod' : 'Tom'} ${hhmm}` : hhmm;

        const actRow = allRows[rawIdx] || null;
        let rateP = null;
        if (rawIdx < rateArr.length && Number.isFinite(Number(rateArr[rawIdx]))) {
          rateP = Number(rateArr[rawIdx]);
        } else if (actRow) {
          const fallback = mode === 'export' ? Number(actRow.export_p) : Number(actRow.import_p);
          if (Number.isFinite(fallback)) rateP = fallback;
        }

        let confirmed = true;
        if (rawIdx < confArr.length) {
          confirmed = Boolean(confArr[rawIdx]);
        } else if (actRow) {
          confirmed = mode === 'export'
            ? (actRow.confirmed_exp !== undefined ? Boolean(actRow.confirmed_exp) : true)
            : (actRow.confirmed_imp !== undefined ? Boolean(actRow.confirmed_imp) : true);
        }

        if (confirmed) confirmedCount++;
        else forecastCount++;

        slots.push({
          idx: localIdx,
          rawIdx,
          time: timeLabel,
          shortTime: hhmm,
          rateP,
          confirmed,
          state: actRow ? actRow.state : '─',
          kw: actRow ? Number(actRow.kw || 0) : 0,
          peakCharge: Boolean(actRow && actRow.peak_charge),
        });
      }

      return { slots, confirmedCount, forecastCount, slotMinutes, slotsPerDay };
    }

    _buildRatesBarChartSvg(slots, mode, triggerP, currentSlotIdx, horizon) {
      const validVals = slots.map((s) => s.rateP).filter((v) => v !== null && Number.isFinite(v));
      if (!validVals.length) return '';

      const n = slots.length;
      const is48h = horizon === '48h';
      const isToday = horizon === 'Today';
      const rawMin = Math.min(0, ...validVals);
      const rawMax = Math.max(10, ...validVals, mode === 'export' ? triggerP : 0);
      const yMin = rawMin < 0 ? Math.floor(rawMin / 5) * 5 : 0;
      const yMax = Math.ceil((rawMax * 1.08) / 5) * 5;

      const W = 500, H = 144, padL = 36, padR = 12, padT = 14, padB = 22;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const slotW = plotW / n, barW = Math.max(n >= 144 ? 1.4 : (is48h ? 2.2 : 3.5), slotW * 0.72);
      const yFor = (v) => padT + (1 - (v - yMin) / Math.max(1, yMax - yMin)) * plotH;
      const zeroY = yFor(0);

      const gridSvg = [yMin, yMin + (yMax - yMin) * 0.5, yMax].map((val) => {
        const y = yFor(val).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="${val === 0 ? '' : '3 3'}" /><text x="${padL - 5}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="end">${this._formatRateMinor(val, 0)}</text>`;
      }).join('');

      let firstUnconfirmedIdx = -1;
      const barsSvg = slots.map((s) => {
        if (!s.confirmed && firstUnconfirmedIdx === -1) firstUnconfirmedIdx = s.idx;
        if (s.rateP === null) return '';
        const cx = padL + (s.idx + 0.5) * slotW;
        const yVal = yFor(s.rateP);
        const rectY = s.rateP >= 0 ? yVal : zeroY;
        const rectH = Math.max(2, Math.abs(zeroY - yVal));
        const { bar } = this._classifyRatePill(s.rateP, mode, triggerP);
        const isPast = (isToday || is48h) && s.rawIdx < currentSlotIdx;
        const isNow = (isToday || is48h) && s.rawIdx === currentSlotIdx;
        const opacity = isPast ? '0.35' : (s.confirmed ? '0.92' : '0.46');
        const dashAttr = !s.confirmed && !isPast ? ' stroke="rgba(255,255,255,0.35)" stroke-width="0.6" stroke-dasharray="2 1"' : '';
        return `<rect x="${(cx - barW / 2).toFixed(1)}" y="${rectY.toFixed(1)}" width="${barW.toFixed(1)}" height="${rectH.toFixed(1)}" rx="1.4" fill="${bar}" opacity="${opacity}"${isNow ? ' stroke="#FFE082" stroke-width="1.4"' : dashAttr}><title>${s.time} — ${this._formatRateMinor(s.rateP, 2, true)}${s.confirmed ? ' (Confirmed)' : ' (Forecast / Fallback)'}</title></rect>`;
      }).join('');

      const showThresh = mode === 'export' && triggerP > yMin && triggerP <= yMax;
      const tyNum = showThresh ? yFor(triggerP) : 999;

      let boundarySvg = '';
      if (firstUnconfirmedIdx > 0 && firstUnconfirmedIdx < n) {
        const bxNum = padL + firstUnconfirmedIdx * slotW;
        const bx = bxNum.toFixed(1);
        const nearRight = bxNum > (W - padR - 72);
        const lblX = nearRight ? (bxNum - 4).toFixed(1) : (bxNum + 3).toFixed(1);
        const lblAnchor = nearRight ? 'end' : 'start';
        const lblY = (showThresh && Math.abs(tyNum - (padT + 9)) < 14) ? (tyNum + 11).toFixed(1) : (padT + 9).toFixed(1);
        boundarySvg = `<line x1="${bx}" y1="${padT}" x2="${bx}" y2="${padT + plotH}" stroke="rgba(255, 224, 130, 0.65)" stroke-width="1.1" stroke-dasharray="3 2" /><text x="${lblX}" y="${lblY}" fill="#FFE082" font-size="8.5" font-weight="600" text-anchor="${lblAnchor}">Forecast →</text>`;
      }

      const midSvg = is48h
        ? `<line x1="${(padL + 0.5 * plotW).toFixed(1)}" y1="${padT}" x2="${(padL + 0.5 * plotW).toFixed(1)}" y2="${padT + plotH}" stroke="rgba(128, 222, 234, 0.35)" stroke-width="1" stroke-dasharray="3 3" />`
        : '';

      let threshSvg = '';
      if (showThresh) {
        const ty = tyNum.toFixed(1);
        threshSvg = `<line x1="${padL}" y1="${ty}" x2="${W - padR}" y2="${ty}" stroke="#FFB300" stroke-width="1.2" stroke-dasharray="4 3" opacity="0.85" /><text x="${W - padR - 3}" y="${(tyNum - 3.5).toFixed(1)}" fill="#FFE082" font-size="9" font-weight="700" text-anchor="end">Peak Top-Up ≥ ${this._formatRateMinor(triggerP, 1)}</text>`;
      }

      const xTicks = is48h
        ? [0, 12, 24, 36, 48].map((hr) => {
            const x = (padL + (hr / 48) * plotW).toFixed(1);
            const lbl = hr === 0 ? '00:00' : hr === 12 ? '12:00' : hr === 24 ? 'Midnight' : hr === 36 ? 'Tom 12h' : '48h';
            return `<text x="${x}" y="${H - 5}" fill="${hr === 24 ? '#80DEEA' : 'rgba(255,255,255,0.52)'}" font-size="9.5" text-anchor="middle">${lbl}</text>`;
          }).join('')
        : [0, 4, 8, 12, 16, 20, 24].map((hr) => {
            const x = (padL + (hr / 24) * plotW).toFixed(1);
            return `<text x="${x}" y="${H - 5}" fill="rgba(255,255,255,0.52)" font-size="9.5" text-anchor="middle">${hr === 24 ? '24:00' : `${String(hr).padStart(2, '0')}:00`}</text>`;
          }).join('');

      return `
        <div class="chart-card">
          <div class="chart-header">
            <span class="chart-title">${mode === 'export' ? 'Export' : 'Import'} Curve (${horizon})</span>
            <div class="chart-legend">
              ${
                mode === 'export'
                  ? `<span class="leg"><i style="background:#00E676"></i>Spike (≥${triggerP.toFixed(0)}p)</span><span class="leg"><i style="background:#4CAF50"></i>25p+</span><span class="leg"><i style="background:#26A69A"></i>12–25p</span>`
                  : `<span class="leg"><i style="background:#00E5FF"></i>Plunge (≤0p)</span><span class="leg"><i style="background:#00E676"></i>Cheap (&lt;12p)</span><span class="leg"><i style="background:#FFA726"></i>Mid</span><span class="leg"><i style="background:#EF5350"></i>Peak (25p+)</span>`
              }
            </div>
          </div>
          <svg viewBox="0 0 ${W} ${H}" class="pace-svg">${gridSvg}${midSvg}${barsSvg}${boundarySvg}${threshSvg}${xTicks}</svg>
        </div>
      `;
    }

    _formatRateSourceLabel(src) {
      if (src === 'ha_sensor') {
        const impEid = String((this._config && this._config.entities && this._config.entities.import_rate_sensor || this._config.entities.agile_import_rates) || '').toLowerCase();
        const expEid = String((this._config && this._config.entities && this._config.entities.export_rate_sensor || this._config.entities.agile_export_rates) || '').toLowerCase();
        if (impEid.includes('octopus') || expEid.includes('octopus')) return 'Octopus Account (Live)';
        if (impEid.includes('edfenergy') || impEid.includes('edf_energy') || expEid.includes('edfenergy') || expEid.includes('edf_energy')) return 'EDF Energy Account (Live)';
        return 'Live Account Tariff';
      }
      if (src === 'kraken_live') return 'Regional Tariff API (Live)';
      if (src === 'agile_forecast') return 'Regional API + Agile Forecast';
      if (String(src || '').startsWith('eu_spot_')) return `Live EU Spot (${String(src).replace('eu_spot_', '').toUpperCase()})`;
      if (src === 'manual') return 'Manual Price Override';
      return 'Tariff Catalog Estimate';
    }

    _getWhatIfDefaults() {
      const wsDef = (this._wsMeta && this._wsMeta.what_if_defaults) || {};
      const baseVals = wsDef.values || {
        offpeak_charge_mode: this._str('offpeak_charge_mode', 'Gentle (Spread)'),
        solar_forecast_estimate: this._str('solar_forecast_estimate', 'P50 (Expected)'),
        min_target_soc: this._num('min_target_soc', 20),
        max_grid_charge_soc: this._num('max_grid_charge_soc', 95),
        high_soc_dwell_penalty: this._num('high_soc_dwell_penalty', 0),
        battery_wear_cost: this._num('battery_wear_cost', 0.02),
        arbitrage_margin: this._num('arbitrage_margin', 10),
        peak_arbitrage_topup: this._isOn('peak_arbitrage_topup'),
        weekly_balance_enabled: this._isOn('weekly_balance_enabled'),
        smart_load_forecaster: this._isOn('smart_load_forecaster'),
        load_forecast_scaling: this._num('load_forecast_scaling', 100),
        load_drift_cap: this._num('load_drift_cap', 25),
        hp_quarantine: this._isOn('hp_quarantine'),
        battery_capacity: this._num('battery_capacity', 77),
        max_charge_rate: this._num('max_charge_rate', 20),
        max_export_rate: this._num('max_export_rate', 10),
        inverter_efficiency: this._num('inverter_efficiency', 0.96),
        round_trip_efficiency: this._num('round_trip_efficiency', 0.92),
        apply_learned_battery: this._isOn('apply_learned_battery'),
        tariff_pairing_id: this._selectedPairingId || '',
        flat_import_override_p: null,
        flat_export_override_p: null,
        spike_replay_65p: false,
        solar_scale_pct: 100,
        outdoor_temp_shift_c: 0,
        extra_ev_kwh: 0,
        free_window_preset: 'none',
      };
      return {
        values: { ...baseVals },
        pairings: Array.isArray(wsDef.pairings) ? wsDef.pairings : [],
        last_recommendation: wsDef.last_recommendation || null,
      };
    }

    _ensureWhatIfOverrides() {
      if (!this._wiOverrides) {
        this._wiOverrides = { ...this._getWhatIfDefaults().values };
      }
      return this._wiOverrides;
    }

    async _runWhatIfSandbox() {
      if (!this._hass || !this._nativeMode || this._wiRunning) return;
      this._wiRunning = true;
      this._wiConfirmApply = false;
      this._wiApplyStatus = '';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/run_what_if', overrides: this._ensureWhatIfOverrides() };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') this._wiResult = res;
      } catch (e) {
        this._wiApplyStatus = `Simulation error: ${e && e.message ? e.message : 'unavailable'}`;
      } finally {
        this._wiRunning = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _fmtGbp(val) {
      const n = Number(val || 0);
      if (!Number.isFinite(n)) return '£0.00';
      return n < -0.004 ? `-£${Math.abs(n).toFixed(2)}` : `£${Math.abs(n).toFixed(2)}`;
    }

    _fmtVsLiveDiff(newVal, liveVal) {
      const d = Number(newVal || 0) - Number(liveVal || 0);
      if (Math.abs(d) < 0.005) return 'Same as Live';
      return d < 0 ? `Saves £${Math.abs(d).toFixed(2)}` : `+£${d.toFixed(2)} more`;
    }

    _updateOptProgressDom() {
      const el = this.shadowRoot && this.shadowRoot.querySelector('[data-opt-progress-txt]');
      if (!el) return;
      const p = this._optProgress || {};
      const pct = Math.max(0, Math.min(100, Number(p.pct || 0)));
      const detail = p.done > 0 ? ` · ${p.done} plans` : (p.stage ? ` · ${p.stage}` : '');
      el.textContent = `${pct}% complete${detail}`;
    }

    async _runStrategyOptimizer() {
      if (!this._hass || !this._nativeMode || this._optRunning) return;
      this._optRunning = true;
      this._optProgress = { pct: 5, done: 0, total: 40, stage: 'Starting…' };
      this._optConfirmApply = false;
      this._optApplyStatus = '';
      this._lastWatchedSig = '';
      this._render();

      const pollProgress = async () => {
        if (!this._optRunning || !this._hass) return;
        try {
          const pMsg = { type: 'gridiq/get_optimize_progress' };
          if (this._wsMeta && this._wsMeta.entry_id) pMsg.entry_id = this._wsMeta.entry_id;
          const pRes = await this._hass.callWS(pMsg);
          if (pRes && typeof pRes === 'object' && this._optRunning) {
            const nextPct = Number(pRes.pct || 0);
            const curPct = Number((this._optProgress && this._optProgress.pct) || 0);
            this._optProgress = {
              pct: pRes.running ? Math.max(curPct, Math.min(99, nextPct)) : Math.max(curPct, Math.min(99, nextPct || curPct)),
              done: Number(pRes.done || 0),
              total: Number(pRes.total || 44),
              stage: String(pRes.stage || ''),
            };
            this._updateOptProgressDom();
          }
        } catch (_) {
          // Gentle asymptotic fallback only if WS progress endpoint is temporarily unreachable
          const curPct = Number((this._optProgress && this._optProgress.pct) || 5);
          const step = curPct < 75 ? 4 : (curPct < 90 ? 2 : 1);
          this._optProgress.pct = Math.min(97, curPct + step);
          this._updateOptProgressDom();
        }
      };

      if (this._optPollTimer) clearInterval(this._optPollTimer);
      this._optPollTimer = setInterval(pollProgress, 250);

      try {
        const appetite = this._num('strategy_appetite_pct', 50);
        const msg = { type: 'gridiq/optimize_strategy', appetite_pct: appetite, apply_changes: false };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') this._optResult = res;
      } catch (e) {
        this._optApplyStatus = `Optimizer error: ${e && e.message ? e.message : 'unavailable'}`;
      } finally {
        if (this._optPollTimer) {
          clearInterval(this._optPollTimer);
          this._optPollTimer = null;
        }
        this._optRunning = false;
        this._optProgress = { pct: 100, done: 0, total: 0, stage: 'Complete' };
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _applySafeStrategy(strategyDict, source = 'whatif') {
      if (!this._hass || !this._nativeMode) return;
      try {
        const msg = { type: 'gridiq/apply_what_if_strategy', strategy: strategyDict };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        const applied = (res && Array.isArray(res.applied)) ? res.applied : [];
        const txt = applied.length
          ? `Applied: ${applied.map((a) => a.summary).join(', ')}`
          : 'No safe strategy differences to apply.';
        if (source === 'opt') {
          this._optConfirmApply = false;
          this._optApplyStatus = txt;
        } else {
          this._wiConfirmApply = false;
          this._wiApplyStatus = txt;
        }
        await this._fetchConfigMeta();
        this._wiOverrides = null;
      } catch (e) {
        const errTxt = `Apply failed: ${e && e.message ? e.message : 'error'}`;
        if (source === 'opt') this._optApplyStatus = errTxt;
        else this._wiApplyStatus = errTxt;
      }
      this._lastWatchedSig = '';
      this._render();
    }

    _buildWhatIfOverlaySvg(res, curveLabel = 'What-If') {
      const liveSoc = (res && res.live && res.live.soc_96) || [];
      const wiSoc = (res && res.what_if && res.what_if.soc_96) || [];
      const wiExp = (res && res.what_if && res.what_if.export_kw_96) || [];
      const nowSlot = Number(res.clock_slot ?? 0);
      if (!liveSoc.length || !wiSoc.length) return '';

      const W = 520, H = 175, padL = 34, padR = 12, padT = 14, padB = 24;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const n = Math.min(96, liveSoc.length, wiSoc.length);
      const xFor = (i) => padL + (i / Math.max(1, n - 1)) * plotW;
      const ySoc = (p) => padT + (1 - Math.max(0, Math.min(100, Number(p))) / 100) * plotH;
      const maxExp = Math.max(5, ...wiExp);

      const gridSvg = [0, 25, 50, 75, 100].map((p) => {
        const y = ySoc(p).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(255,255,255,0.08)" stroke-width="1" /><text x="${padL - 5}" y="${Number(y) + 3}" fill="rgba(255,255,255,0.5)" font-size="8.5" text-anchor="end">${p}%</text>`;
      }).join('');

      const expBars = wiExp.slice(0, n).map((kw, i) => {
        if (kw <= 0.2) return '';
        const bh = Math.max(2, (kw / maxExp) * (plotH * 0.42));
        const bw = Math.max(2, plotW / n - 0.8);
        return `<rect x="${(xFor(i) - bw / 2).toFixed(1)}" y="${(padT + plotH - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" fill="rgba(179, 136, 255, 0.35)" />`;
      }).join('');

      const toPath = (arr) => arr.slice(0, n).map((v, i) => `${i === 0 ? 'M' : 'L'}${xFor(i).toFixed(1)},${ySoc(v).toFixed(1)}`).join(' ');
      const midX = xFor(48);
      const nowX = xFor(Math.min(n - 1, nowSlot));
      const xTicks = [
        [0, '00h'], [12, '06h'], [24, '12h'], [36, '18h'],
        [48, 'Tmrw'], [60, '06h'], [72, '12h'], [84, '18h'], [95, '24h'],
      ].map(([idx, lbl]) => `<text x="${xFor(idx).toFixed(1)}" y="${H - 6}" fill="rgba(255,255,255,0.55)" font-size="8.5" text-anchor="middle">${lbl}</text>`).join('');

      return `
        <div class="surf-wrap" style="cursor:default;margin-top:10px;">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="48h What-If SoC Trajectory Overlay">
            ${gridSvg}
            ${expBars}
            <line x1="${midX.toFixed(1)}" y1="${padT}" x2="${midX.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="3 3" />
            <line x1="${nowX.toFixed(1)}" y1="${padT}" x2="${nowX.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255,213,79,0.55)" stroke-width="1.1" stroke-dasharray="2 2" />
            <path d="${toPath(liveSoc)}" fill="none" stroke="rgba(77, 208, 225, 0.72)" stroke-width="1.8" stroke-dasharray="4 3" />
            <path d="${toPath(wiSoc)}" fill="none" stroke="#69f0ae" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
            ${xTicks}
          </svg>
          <div class="surf-caption">
            <span><span style="color:var(--giq-teal-txt)">╌</span> Live Baseline SoC · <span style="color:var(--giq-green-txt)">━</span> ${this._escHtml(curveLabel)} SoC · <span style="color:var(--giq-purple-txt)">▮</span> ${this._escHtml(curveLabel)} Export</span>
            <span>Tariff: <strong>${this._escHtml(res.tariff_label || '')}</strong></span>
          </div>
        </div>
      `;
    }


    _renderUnifiedScenarioResults({
      modeLabel,
      profileBadge = '',
      brainHead,
      brainSub,
      horizonTxt,
      live48h,
      cand48h,
      candToday,
      liveToday,
      liveRisk,
      candRisk,
      candFloorHrs,
      candPeakImpKwh,
      noBatt,
      liveCycles,
      candCycles,
      liveDwellHrs,
      candDwellHrs,
      candPeakSoc,
      changes = [],
      skippedHyp = [],
      emptyChangesMsg = '',
      overlayData = null,
    }) {
      const d48 = Number(cand48h) - Number(live48h);
      const dRisk = Number(candRisk) - Number(liveRisk);
      const riskDiffTxt = Math.abs(dRisk) < 0.01
        ? 'same risk'
        : (dRisk < 0 ? `£${Math.abs(dRisk).toFixed(2)} lower` : `+£${dRisk.toFixed(2)} risk`);
      const hasNoBatt = Boolean(noBatt && noBatt.total_48h_net_gbp != null);
      const savNb = hasNoBatt ? Number(noBatt.savings_vs_no_battery_48h_gbp || 0) : 0;

      return `
        <div class="brain-card wi-brain-card">
          <div class="brain-icon">🧠</div>
          <div class="brain-text">
            <div class="brain-title">${this._escHtml(brainHead)}</div>
            <div class="brain-sub">${this._escHtml(brainSub)}</div>
          </div>
        </div>
        <div class="stats-grid-4" style="margin-top:10px;">
          <div class="stat-tile" data-tip="Projected net electricity cost across ${this._escHtml(horizonTxt)} (including standing charges) under expected solar (P50) and smart household load. A negative amount (e.g. -£0.56) means net export profit; Today's share is shown alongside Live savings.">
            <div class="stat-label">48H NET (EXPECTED)</div>
            <div class="stat-val ${d48 <= 0 ? 'green' : 'amber'}">${this._fmtGbp(cand48h)}${cand48h < -0.004 ? ' <span style="font-size:11px;font-weight:600;opacity:0.85;">profit</span>' : ''}</div>
            <div class="stat-sub">Live ${this._fmtGbp(live48h)} · <strong>${this._fmtVsLiveDiff(cand48h, live48h)}</strong>${candToday != null ? ` · Today ${this._fmtGbp(candToday)}` : ''}</div>
          </div>
          <div class="stat-tile" data-tip="How much extra your 48h bill would jump if the weather turns cloudy (Solcast P10) and your home uses 15% more power than expected—tested using the exact overnight charge this plan commits to, with no hindsight re-charging.">
            <div class="stat-label">CLOUDY-DAY RISK (P10)</div>
            <div class="stat-val ${dRisk <= 0 ? 'green' : 'amber'}">${this._fmtGbp(candRisk)}</div>
            <div class="stat-sub">Live ${this._fmtGbp(liveRisk)} (${riskDiffTxt}) · Floor ${Number(candFloorHrs || 0).toFixed(1)}h${Number(candPeakImpKwh || 0) > 0 ? ` · ${Number(candPeakImpKwh).toFixed(1)} kWh pk` : ''}</div>
          </div>
          <div class="stat-tile" data-tip="Total 48-hour savings compared to having solar only with zero battery storage under the same tariff and weather across ${this._escHtml(horizonTxt)}.">
            <div class="stat-label">VS NO-BATTERY (48H)</div>
            <div class="stat-val cyan">${hasNoBatt ? (savNb >= 0 ? `Save £${savNb.toFixed(2)}` : `+£${Math.abs(savNb).toFixed(2)}`) : '—'}</div>
            <div class="stat-sub">${hasNoBatt ? `No-Batt bill: <strong>${this._fmtGbp(noBatt.total_48h_net_gbp)}</strong>` : 'Run fresh check to compute'}</div>
          </div>
          <div class="stat-tile" data-tip="Estimated battery wear over ${this._escHtml(horizonTxt)}: Equivalent Full Cycles (1.0 cyc = 200% total SoC swing) and total hours spent sitting above 90% SoC.">
            <div class="stat-label">LONGEVITY (48H)</div>
            <div class="stat-val purple">${Number(candCycles || 0).toFixed(2)} cyc</div>
            <div class="stat-sub">Time &gt;90%: <strong>${Number(candDwellHrs || 0).toFixed(1)}h</strong> (Live ${Number(liveDwellHrs || 0).toFixed(1)}h)${candPeakSoc ? ` · Peak ${Number(candPeakSoc).toFixed(0)}%` : ''}</div>
          </div>
        </div>
        ${(profileBadge || changes.length || skippedHyp.length || emptyChangesMsg) ? `
          <div class="wi-diff-chips" style="margin-top:8px;">
            ${profileBadge ? `<span class="wi-badge">${this._escHtml(profileBadge)}</span>` : ''}
            ${changes.map((c) => `<span class="wi-diff-chip">${this._escHtml(c.summary)}</span>`).join('')}
            ${skippedHyp.length ? `<span class="wi-diff-chip wi-diff-skip">Hypothetical only: ${this._escHtml(skippedHyp.join(', '))}</span>` : ''}
            ${!changes.length && !skippedHyp.length && emptyChangesMsg ? `<span class="var-pill var-ahead">${this._escHtml(emptyChangesMsg)}</span>` : ''}
          </div>
        ` : ''}
        ${overlayData ? this._buildWhatIfOverlaySvg(overlayData, modeLabel) : ''}
      `;
    }


    _getAnnualState() {
      const wsAnn = (this._wsMeta && this._wsMeta.annual_state) || {};
      const hasLast = (o) => Boolean(o && typeof o === 'object' && Object.keys(o).length > 0);
      return {
        sim: this._annResult || (hasLast(wsAnn.last_simulation) ? wsAnn.last_simulation : null),
        playbook: this._annPlaybook || (hasLast(wsAnn.last_playbook) ? wsAnn.last_playbook : null),
        tournament: this._annTournament || (hasLast(wsAnn.last_tournament) ? wsAnn.last_tournament : null),
        savedRuns: Array.isArray(this._annSavedRuns)
          ? this._annSavedRuns
          : (Array.isArray(wsAnn.saved_runs) ? wsAnn.saved_runs : []),
        defaults: wsAnn.defaults || {
          sample_mode: 'fast',
          weekly_ev_kwh: 60,
          include_heat_pump: Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.heat_pump),
          system_cost_gbp: 0,
          inflation_pct: 3,
          solar_fade_pct: 0.5,
          reality_haircut_pct: 8,
        },
        cacheSummary: wsAnn.cache_summary || {},
      };
    }

    _ensureAnnualOpts() {
      if (!this._annOpts) {
        const d = this._getAnnualState().defaults;
        this._annOpts = {
          sample_mode: d.sample_mode || 'fast',
          weekly_ev_kwh: Number(d.weekly_ev_kwh ?? 60),
          include_heat_pump: Boolean(d.include_heat_pump),
          system_cost_gbp: Number(d.system_cost_gbp ?? 0),
          inflation_pct: Number(d.inflation_pct ?? 3),
          solar_fade_pct: Number(d.solar_fade_pct ?? 0.5),
          reality_haircut_pct: Number(d.reality_haircut_pct ?? 8),
        };
      }
      return this._annOpts;
    }

    _updateAnnProgressDom() {
      const el = this.shadowRoot && this.shadowRoot.querySelector('[data-ann-progress-txt]');
      if (!el) return;
      const p = this._annProgress || {};
      const pct = Math.max(0, Math.min(100, Number(p.pct || 0)));
      const detail = p.stage ? ` · ${p.stage}` : '';
      el.textContent = `${pct}% complete${detail}`;
    }

    async _runAnnualTask(task, wsType, payload = {}) {
      if (!this._hass || !this._nativeMode || this._annRunning) return;
      this._annRunning = true;
      this._annActiveTask = task;
      this._annStatus = '';
      this._annPbConfirm = false;
      this._annProgress = { pct: 3, done: 0, total: 1, stage: 'Starting…', task };
      this._lastWatchedSig = '';
      this._render();

      const poll = async () => {
        if (!this._annRunning || !this._hass) return;
        try {
          const pMsg = { type: 'gridiq/get_annual_progress' };
          if (this._wsMeta && this._wsMeta.entry_id) pMsg.entry_id = this._wsMeta.entry_id;
          const pRes = await this._hass.callWS(pMsg);
          if (pRes && typeof pRes === 'object' && this._annRunning) {
            const curPct = Number((this._annProgress && this._annProgress.pct) || 0);
            const nextPct = Number(pRes.pct || 0);
            this._annProgress = {
              pct: Math.max(curPct, Math.min(99, nextPct)),
              done: Number(pRes.done || 0),
              total: Number(pRes.total || 1),
              stage: String(pRes.stage || ''),
              task: String(pRes.task || task),
            };
            this._updateAnnProgressDom();
          }
        } catch (_) {
          const curPct = Number((this._annProgress && this._annProgress.pct) || 4);
          const step = curPct < 75 ? 4 : (curPct < 92 ? 2 : 1);
          this._annProgress.pct = Math.min(97, curPct + step);
          this._updateAnnProgressDom();
        }
      };

      if (this._annPollTimer) clearInterval(this._annPollTimer);
      this._annPollTimer = setInterval(poll, 250);

      try {
        const msg = { type: wsType, ...payload };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          if (task === 'annual') this._annResult = res;
          else if (task === 'playbook') this._annPlaybook = res;
          else if (task === 'tournament') this._annTournament = res;
        }
      } catch (e) {
        this._annStatus = `Annual simulator error: ${e && e.message ? e.message : 'unavailable'}`;
      } finally {
        if (this._annPollTimer) {
          clearInterval(this._annPollTimer);
          this._annPollTimer = null;
        }
        this._annRunning = false;
        this._annActiveTask = '';
        this._annProgress = { pct: 100, done: 1, total: 1, stage: 'Complete', task };
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _saveAnnualRun() {
      if (!this._hass || !this._nativeMode) return;
      try {
        const msg = { type: 'gridiq/save_annual_run', label: this._annSaveLabel || '' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && Array.isArray(res.saved_runs)) this._annSavedRuns = res.saved_runs;
        this._annSaveLabel = '';
        this._annStatus = 'Saved annual run snapshot for comparison.';
      } catch (e) {
        this._annStatus = `Save failed: ${e && e.message ? e.message : 'error'}`;
      }
      this._lastWatchedSig = '';
      this._render();
    }

    async _deleteAnnualRun(runId) {
      if (!this._hass || !this._nativeMode || !runId) return;
      try {
        const msg = { type: 'gridiq/delete_annual_run', run_id: runId };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && Array.isArray(res.saved_runs)) this._annSavedRuns = res.saved_runs;
      } catch (_) {}
      this._lastWatchedSig = '';
      this._render();
    }

    _buildAnnual2DBarsSvg(sim) {
      const rows = Array.isArray(sim && sim.monthly) ? sim.monthly : [];
      if (!rows.length) return '<div class="ac-log-empty">Run the 12-Month Simulator to plot monthly totals.</div>';
      const mode2d = this._ann2dMode || 'bills';
      const isEnergy = mode2d === 'energy';
      const isSingleMetric = mode2d === 'cost' || mode2d === 'surplus' || mode2d === 'soc';

      const W = 520, H = 220, padL = 48, padR = 12, padT = 16, padB = 26;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const slotW = plotW / rows.length;

      // Support single-metric 2D hourly-mean slices (matches 3D Terrain metric pills!)
      let singleVals = null;
      let singleColor = '#69f0ae';
      let singleLabel = '';
      let singleUnit = '';
      if (isSingleMetric) {
        const t3d = (sim && sim.terrain_3d) || {};
        const mat = mode2d === 'surplus' ? t3d.surplus_grid : (mode2d === 'soc' ? t3d.soc_grid : t3d.cost_grid);
        singleVals = rows.map((_, mi) => {
          const arr = Array.isArray(mat) && Array.isArray(mat[mi]) ? mat[mi] : [];
          return arr.length ? arr.reduce((a, b) => a + Number(b || 0), 0) / arr.length : 0;
        });
        if (mode2d === 'surplus') { singleColor = '#ffd54f'; singleLabel = 'Avg Hourly Surplus'; singleUnit = 'kW'; }
        else if (mode2d === 'soc') { singleColor = '#4dd0e1'; singleLabel = 'Avg Battery SoC'; singleUnit = '%'; }
        else { singleColor = '#ff7043'; singleLabel = 'Avg Net Cost'; singleUnit = '£/h'; }
      }

      let minV = 0, maxV = 10;
      if (isSingleMetric) {
        if (mode2d === 'soc') { minV = 0; maxV = 100; }
        else {
          minV = Math.min(0, ...singleVals) * 1.15;
          maxV = Math.max(mode2d === 'cost' ? 0.05 : 0.2, ...singleVals) * 1.15;
        }
      } else if (isEnergy) {
        maxV = Math.max(100, ...rows.map((r) => Math.max(Number(r.solar_kwh || 0), Number(r.import_kwh || 0), Number(r.export_kwh || 0), Number(r.hp_kwh || 0)))) * 1.12;
      } else {
        const allB = rows.flatMap((r) => [Number(r.no_sys_gbp || 0), Number(r.pv_only_gbp || 0), Number(r.basic_gbp || 0), Number(r.gridiq_gbp || 0)]);
        minV = Math.min(0, ...allB) * 1.12;
        maxV = Math.max(20, ...allB) * 1.12;
      }
      const span = Math.max(1e-4, maxV - minV);
      const yFor = (v) => padT + (1 - (v - minV) / span) * plotH;
      const zeroY = yFor(0);

      const gridSvg = Array.from({ length: 5 }, (_, i) => {
        const val = minV + (span * i) / 4;
        const y = yFor(val);
        let lbl = '';
        if (mode2d === 'soc') lbl = `${Math.round(val)}%`;
        else if (mode2d === 'surplus') lbl = `${val.toFixed(1)}kW`;
        else if (mode2d === 'cost') lbl = val < -0.004 ? `-£${Math.abs(val).toFixed(2)}` : `£${val.toFixed(2)}`;
        else if (isEnergy) lbl = `${Math.round(val)}`;
        else lbl = val < -0.5 ? `-£${Math.abs(val).toFixed(0)}` : `£${val.toFixed(0)}`;
        const isZero = Math.abs(val) < (mode2d === 'cost' ? 0.005 : 0.5);
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${isZero ? 'rgba(255,255,255,0.34)' : 'rgba(255,255,255,0.09)'}" stroke-width="1" stroke-dasharray="${isZero ? '' : '3 3'}" /><text x="${padL - 5}" y="${(y + 3).toFixed(1)}" fill="rgba(255,255,255,0.58)" font-size="8.5" text-anchor="end">${lbl}</text>`;
      }).join('');

      let barsSvg = '';
      let capLeft = '';
      let capRight = '';
      if (isSingleMetric) {
        const bw = Math.max(12, slotW * 0.62);
        barsSvg = rows.map((r, mi) => {
          const val = Number(singleVals[mi] || 0);
          const cx = padL + (mi + 0.5) * slotW;
          const yVal = yFor(val);
          const topY = val >= 0 ? yVal : zeroY;
          const bh = Math.max(2, Math.abs(zeroY - yVal));
          const col = mode2d === 'cost' ? (val < 0 ? '#69f0ae' : '#ff7043') : (mode2d === 'surplus' ? (val < 0 ? '#7986cb' : '#ffd54f') : singleColor);
          const valTxt = mode2d === 'cost' ? this._fmtGbp(val) : `${val.toFixed(mode2d === 'soc' ? 0 : 2)}${singleUnit}`;
          return `<rect x="${(cx - bw / 2).toFixed(1)}" y="${topY.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2.5" fill="${col}"><title>${this._escHtml(`${r.label} ${singleLabel}: ${valTxt}`)}</title></rect><text x="${cx.toFixed(1)}" y="${H - 7}" fill="rgba(255,255,255,0.62)" font-size="8.8" text-anchor="middle">${this._escHtml(r.label)}</text>`;
        }).join('');
        capLeft = `<span style="color:${singleColor}">■</span> ${singleLabel} (${singleUnit})`;
        capRight = mode2d === 'cost' ? 'Below £0 = net export profit' : (mode2d === 'surplus' ? 'Above 0 = PV surplus · Below 0 = net demand' : 'Monthly mean battery SoC');
      } else {
        const series = isEnergy
          ? [
              { k: 'solar_kwh', col: '#ffd54f', lbl: 'Solar kWh' },
              { k: 'import_kwh', col: '#ff7043', lbl: 'Import kWh' },
              { k: 'export_kwh', col: '#b388ff', lbl: 'Export kWh' },
              { k: 'hp_kwh', col: '#4dd0e1', lbl: 'HP kWh' },
            ]
          : [
              { k: 'no_sys_gbp', col: 'rgba(239, 83, 80, 0.72)', lbl: 'No System' },
              { k: 'pv_only_gbp', col: 'rgba(255, 213, 79, 0.76)', lbl: 'PV Only' },
              { k: 'basic_gbp', col: 'rgba(77, 208, 225, 0.76)', lbl: 'Basic Timer' },
              { k: 'gridiq_gbp', col: '#69f0ae', lbl: 'GridIQ' },
            ];
        const bw = Math.max(3, (slotW * 0.78) / series.length);
        barsSvg = rows.map((r, mi) => {
          const xBase = padL + mi * slotW + slotW * 0.11;
          const rects = series.map((s, si) => {
            const val = Number(r[s.k] || 0);
            const x = xBase + si * bw;
            const yVal = yFor(val);
            const topY = val >= 0 ? yVal : zeroY;
            const bh = Math.max(1.5, Math.abs(zeroY - yVal));
            const tip = isEnergy ? `${r.label} ${s.lbl}: ${Math.round(val)} kWh` : `${r.label} ${s.lbl}: ${this._fmtGbp(val)}`;
            return `<rect x="${x.toFixed(1)}" y="${topY.toFixed(1)}" width="${Math.max(2, bw - 1).toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${s.col}"><title>${this._escHtml(tip)}</title></rect>`;
          }).join('');
          const lbl = `<text x="${(padL + (mi + 0.5) * slotW).toFixed(1)}" y="${H - 7}" fill="rgba(255,255,255,0.62)" font-size="8.8" text-anchor="middle">${this._escHtml(r.label)}</text>`;
          return rects + lbl;
        }).join('');
        capLeft = series.map((s) => `<span style="color:${s.col}">■</span> ${s.lbl}`).join(' · ');
        capRight = isEnergy ? 'Monthly totals (kWh)' : 'Monthly net bill incl. standing charge (below £0 = profit)';
      }

      return `
        <div class="surf-wrap" style="cursor:default;">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="12-Month Comparison Chart">
            ${gridSvg}${barsSvg}
          </svg>
          <div class="surf-caption" style="flex-wrap:wrap;gap:8px;">
            <span>${capLeft}</span>
            <span>${capRight}</span>
          </div>
        </div>
      `;
    }

    _annualTerrainColor(norm, metric) {
      const r = Math.max(0, Math.min(1, norm));
      if (metric === 'cost') {
        if (r < 0.5) {
          const t = r / 0.5;
          return `hsl(${Math.round(152 + t * 42)}, ${Math.round(72 - t * 18)}%, ${Math.round(44 - t * 12)}%)`;
        }
        const t = (r - 0.5) / 0.5;
        return `hsl(${Math.round(42 - t * 36)}, ${Math.round(80 + t * 6)}%, ${Math.round(48 - t * 4)}%)`;
      }
      if (metric === 'surplus') {
        if (r < 0.5) {
          const t = r / 0.5;
          return `hsl(${Math.round(235 - t * 50)}, ${Math.round(52 + t * 16)}%, ${Math.round(28 + t * 14)}%)`;
        }
        const t = (r - 0.5) / 0.5;
        return `hsl(${Math.round(180 - t * 136)}, ${Math.round(78 + t * 12)}%, ${Math.round(44 + t * 10)}%)`;
      }
      return `hsl(${Math.round(215 - r * 72)}, ${Math.round(58 + r * 28)}%, ${Math.round(26 + r * 26)}%)`;
    }

    _buildAnnualTerrain3DSvg(sim, innerOnly = false) {
      const t3d = (sim && sim.terrain_3d) || {};
      const metric = this._ann3dMetric || 'cost';
      const rawGrid = metric === 'surplus' ? t3d.surplus_grid : (metric === 'soc' ? t3d.soc_grid : t3d.cost_grid);
      const months = t3d.months || ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      if (!Array.isArray(rawGrid) || rawGrid.length < 12) {
        return '<div class="ac-log-empty">Run the 12-Month Simulator to build the 3D Annual Terrain.</div>';
      }
      const grid = rawGrid.map((row) => {
        const out = [];
        for (let b = 0; b < 12; b++) out.push(0.5 * (Number(row[b * 2] || 0) + Number(row[b * 2 + 1] || 0)));
        return out;
      });
      const flat = grid.flat();
      const minV = metric === 'soc' ? 0 : Math.min(...flat);
      const maxV = metric === 'soc' ? 100 : Math.max(minV + 0.1, ...flat);
      const span = Math.max(1e-4, maxV - minV);

      const W = 480, H = 250, cx = W * 0.50, cy = H * 0.57, scale = 138;
      const yaw = this._annYaw, pitch = this._annPitch;
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch), sinP = Math.sin(pitch);

      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.28;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return { px: cx + x1 * scale, py: cy - z2 * scale, depth: y2 };
      };

      const floorCorners = [project(-0.5, -0.5, 0), project(0.5, -0.5, 0), project(0.5, 0.5, 0), project(-0.5, 0.5, 0)];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
      const hrLbl = project(0.0, -0.65, 0);
      const moLbl = project(-0.67, 0.0, 0);
      const zLbl = project(-0.56, -0.56, 0.76);
      const unitTxt = metric === 'cost' ? '£/h' : (metric === 'surplus' ? 'kW' : '% SoC');

      const quads = [];
      for (let m = 0; m < 11; m++) {
        for (let b = 0; b < 11; b++) {
          const vals = [grid[m][b], grid[m][b + 1], grid[m + 1][b + 1], grid[m + 1][b]];
          const pts = [
            [b / 11 - 0.5, m / 11 - 0.5, ((vals[0] - minV) / span) * 0.72],
            [(b + 1) / 11 - 0.5, m / 11 - 0.5, ((vals[1] - minV) / span) * 0.72],
            [(b + 1) / 11 - 0.5, (m + 1) / 11 - 0.5, ((vals[2] - minV) / span) * 0.72],
            [b / 11 - 0.5, (m + 1) / 11 - 0.5, ((vals[3] - minV) / span) * 0.72],
          ];
          const proj = pts.map(([x, y, z]) => project(x, y, z));
          const avgD = (proj[0].depth + proj[1].depth + proj[2].depth + proj[3].depth) * 0.25;
          const avgV = (vals[0] + vals[1] + vals[2] + vals[3]) * 0.25;
          quads.push({
            proj,
            avgD,
            norm: (avgV - minV) / span,
            tip: `${months[m]} · ${String(b * 2).padStart(2, '0')}–${String(b * 2 + 2).padStart(2, '0')}h: ${avgV.toFixed(metric === 'cost' ? 2 : 1)} ${unitTxt}`,
          });
        }
      }
      quads.sort((a, b) => b.avgD - a.avgD);

      const quadsSvg = quads.map((q) => {
        const poly = q.proj.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
        const fill = this._annualTerrainColor(q.norm, metric);
        return `<polygon points="${poly}" fill="${fill}" fill-opacity="0.90" stroke="rgba(255,255,255,0.28)" stroke-width="0.72"><title>${this._escHtml(q.tip)}</title></polygon>`;
      }).join('');

      const svgInner = `
        <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
        ${quadsSvg}
        <text x="${zLbl.px.toFixed(1)}" y="${zLbl.py.toFixed(1)}" fill="rgba(255,255,255,0.68)" font-size="9.5" text-anchor="middle">${this._escHtml(unitTxt)}</text>
        <text x="${hrLbl.px.toFixed(1)}" y="${hrLbl.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Hour (00:00 → 23:00)</text>
        <text x="${moLbl.px.toFixed(1)}" y="${moLbl.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Month (Jan → Dec)</text>
      `;
      if (innerOnly) return svgInner;

      return `
        <div class="surf-wrap" data-ann-surf-drag>
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg ann-surf-svg" aria-label="3D Annual Energy Terrain">
            ${svgInner}
          </svg>
          <div class="surf-caption">
            <span>Drag mesh to orbit · Month (Jan→Dec) × Hour (00→23)</span>
            <span>Metric: <strong>${metric === 'cost' ? 'Net Cost (£/h)' : (metric === 'surplus' ? 'Surplus PV (kW)' : 'Avg SoC (%)')}</strong></span>
          </div>
        </div>
      `;
    }

    _buildAnnualPaybackAndStreamsHtml(sim) {
      const vs = (sim && sim.value_streams) || {};
      const pb = (sim && sim.payback) || {};
      const streams = [
        { lbl: 'Solar Self-Consumption', val: Number(vs.solar_self_consumption_gbp || 0), col: '#ffd54f' },
        { lbl: 'Off-Peak &amp; HP/DHW Shift', val: Number(vs.offpeak_shift_gbp || 0), col: '#4dd0e1' },
        { lbl: 'EV Smart Charging', val: Number(vs.ev_smart_charging_gbp || 0), col: '#b388ff' },
        { lbl: 'Peak Export Arbitrage', val: Number(vs.peak_export_arbitrage_gbp || 0), col: '#69f0ae' },
      ];
      const maxS = Math.max(50, ...streams.map((s) => s.val));
      const series = Array.isArray(pb.series) ? pb.series : [];

      let curveSvg = '';
      if (series.length) {
        const W = 500, H = 182, padL = 52, padR = 44, padT = 18, padB = 26;
        const plotW = W - padL - padR, plotH = H - padT - padB;
        const capCost = Math.max(0, Number(pb.system_cost_gbp || 0));
        const pts = [{ year: 0, savings_gbp: 0, cumulative_gbp: -capCost, soh_pct: 100.0, pv_soh_pct: 100.0 }, ...series];
        const vals = pts.map((r) => Number(r.cumulative_gbp || 0));
        const minC = Math.min(-capCost, 0, ...vals) * 1.08;
        const maxC = Math.max(500, ...vals) * 1.08;
        const span = Math.max(10, maxC - minC);
        const xFor = (yr) => padL + (yr / Math.max(1, pts.length - 1)) * plotW;
        const yFor = (v) => padT + (1 - (v - minC) / span) * plotH;
        const zY = yFor(0);
        const fmtK = (v) => {
          const av = Math.abs(v);
          const s = av >= 1000 ? `£${(av / 1000).toFixed(av >= 10000 ? 0 : 1)}k` : `£${Math.round(av)}`;
          return v < -0.5 ? `-${s}` : s;
        };

        // Background vertical Annual Saving bars (Yr 1..15) scaled cleanly to right-hand axis
        const maxAnnSav = Math.max(100, ...series.map((r) => Math.max(0, Number(r.savings_gbp || 0))));
        const barMaxH = Math.max(24, (zY - padT) * 0.48);
        const barW = Math.max(6, (plotW / 15) * 0.56);
        const annBarsSvg = series.map((r) => {
          const sv = Math.max(0, Number(r.savings_gbp || 0));
          const bh = Math.max(2, (sv / maxAnnSav) * barMaxH);
          const cx = xFor(r.year);
          const pvTxt = r.pv_soh_pct != null ? ` · PV ${r.pv_soh_pct}%` : '';
          return `<rect x="${(cx - barW / 2).toFixed(1)}" y="${(zY - bh).toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="rgba(77, 208, 225, 0.24)" stroke="rgba(77, 208, 225, 0.42)" stroke-width="0.7"><title>Year ${r.year} Annual Saving: £${Math.round(sv).toLocaleString()}/yr · Batt SoH ${r.soh_pct}%${pvTxt}</title></rect>`;
        }).join('');
        const rightAxisSvg = `<line x1="${W - padR}" y1="${(zY - barMaxH).toFixed(1)}" x2="${W - padR}" y2="${zY.toFixed(1)}" stroke="rgba(77, 208, 225, 0.28)" stroke-width="1" /><text x="${W - padR + 4}" y="${(zY - barMaxH + 3).toFixed(1)}" fill="rgba(77, 208, 225, 0.78)" font-size="8" text-anchor="start">${fmtK(maxAnnSav)}/y</text>`;

        const segs = [];
        for (let i = 1; i < pts.length; i++) {
          const p0 = pts[i - 1], p1 = pts[i];
          const v0 = Number(p0.cumulative_gbp), v1 = Number(p1.cumulative_gbp);
          const x0 = xFor(p0.year), y0 = yFor(v0), x1 = xFor(p1.year), y1 = yFor(v1);
          if (v0 < 0 && v1 > 0) {
            const frac = (-v0) / (v1 - v0);
            const xm = x0 + frac * (x1 - x0);
            segs.push(`<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${xm.toFixed(1)}" y2="${zY.toFixed(1)}" stroke="#ef5350" stroke-width="2.2" stroke-linecap="round" />`);
            segs.push(`<line x1="${xm.toFixed(1)}" y1="${zY.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}" stroke="#69f0ae" stroke-width="2.2" stroke-linecap="round" />`);
          } else {
            segs.push(`<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}" stroke="${v1 >= 0 ? '#69f0ae' : '#ef5350'}" stroke-width="2.2" stroke-linecap="round" />`);
          }
        }
        const beYr = pb.payback_years != null ? Number(pb.payback_years) : null;
        let beSvg = '';
        if (beYr != null && beYr > 0 && beYr <= 15) {
          const bx = xFor(beYr);
          const lblY = Math.min(H - padB - 4, zY + 13);
          const anchor = beYr > 11 ? 'end' : 'start';
          const tx = beYr > 11 ? bx - 6 : bx + 6;
          beSvg = `<circle cx="${bx.toFixed(1)}" cy="${zY.toFixed(1)}" r="4.5" fill="#ffd54f" stroke="#111318" stroke-width="1.4"><title>Break-even: ${beYr.toFixed(1)} yrs</title></circle><text x="${tx.toFixed(1)}" y="${lblY.toFixed(1)}" fill="#ffe082" font-size="8.5" font-weight="700" text-anchor="${anchor}">${beYr.toFixed(1)}y break-even</text>`;
        }
        const yTicks = [minC / 1.08, 0, maxC / 1.08].filter((v, idx, arr) => idx === 1 || Math.abs(v) > 250 || arr.length < 3);
        const yTickSvg = yTicks.map((tv) => `<line x1="${padL}" y1="${yFor(tv).toFixed(1)}" x2="${W - padR}" y2="${yFor(tv).toFixed(1)}" stroke="${tv === 0 ? 'rgba(255,255,255,0.36)' : 'rgba(255,255,255,0.09)'}" stroke-width="1" stroke-dasharray="${tv === 0 ? '3 2' : '2 3'}" /><text x="${padL - 6}" y="${(yFor(tv) + 3).toFixed(1)}" fill="${tv === 0 ? '#fff' : 'rgba(255,255,255,0.58)'}" font-size="8.5" text-anchor="end">${fmtK(tv)}</text>`).join('');
        const xTicks = [0, 5, 10, 15].map((yr) => `<text x="${xFor(yr).toFixed(1)}" y="${H - 7}" fill="rgba(255,255,255,0.58)" font-size="8.5" text-anchor="middle">Yr ${yr}</text>`).join('');
        curveSvg = `
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" style="margin-top:10px;" aria-label="15-Year Cumulative Cashflow and Annual Savings">
            ${yTickSvg}
            ${annBarsSvg}
            ${rightAxisSvg}
            ${segs.join('')}
            ${pts.map((r) => `<circle cx="${xFor(r.year).toFixed(1)}" cy="${yFor(Number(r.cumulative_gbp || 0)).toFixed(1)}" r="${r.year === 0 ? '3.2' : '2.4'}" fill="${Number(r.cumulative_gbp) >= 0 ? '#69f0ae' : '#ef5350'}"><title>Year ${r.year}: ${r.year === 0 ? `Initial outlay -£${Math.round(capCost).toLocaleString()}` : `£${Math.round(Number(r.savings_gbp)).toLocaleString()}/yr saved · Cumulative ${Number(r.cumulative_gbp) < 0 ? `-£${Math.abs(Math.round(Number(r.cumulative_gbp))).toLocaleString()}` : `£${Math.round(Number(r.cumulative_gbp)).toLocaleString()}`} · Batt SoH ${r.soh_pct}%${r.pv_soh_pct != null ? ` · PV ${r.pv_soh_pct}%` : ''}`}</title></circle>`).join('')}
            ${beSvg}
            ${xTicks}
          </svg>
        `;
      }

      const net15 = Number(pb.year15_net_gbp || 0);
      const net15Str = net15 < -0.5 ? `-£${Math.abs(Math.round(net15)).toLocaleString()}` : `£${Math.round(net15).toLocaleString()}`;
      const pvFadeStr = pb.solar_fade_pct != null ? ` · PV fade ${Number(pb.solar_fade_pct).toFixed(1)}%/yr` : '';
      return `
        <div class="surf-wrap" style="cursor:default;">
          <div style="font-size:11px;font-weight:700;margin-bottom:6px;color:var(--giq-text-mid);">Annual Savings Value-Stream Breakdown</div>
          ${streams.map((s) => `
            <div class="ann-vs-row">
              <span class="ann-vs-lbl">${s.lbl}</span>
              <div class="ann-vs-track"><div class="ann-vs-fill" style="width:${Math.min(100, Math.round((s.val / maxS) * 100))}%;background:${s.col};"></div></div>
              <span class="ann-vs-val" style="color:${s.col};">£${Math.round(s.val).toLocaleString()}</span>
            </div>
          `).join('')}
          ${curveSvg}
          <div class="surf-caption" style="margin-top:6px;flex-wrap:wrap;gap:6px;">
            <span><span style="color:var(--giq-green-txt)">━</span> Cumulative Net · <span style="color:var(--giq-teal-txt)">▮</span> Annual Saving (£/yr) · <span style="color:var(--giq-amber-txt)">●</span> Break-Even</span>
            <span>Est. Year-10 Batt SoH: <strong>${Number(pb.year10_soh_pct || 90).toFixed(1)}%</strong>${pb.year15_pv_soh_pct != null ? ` · Yr-15 PV: <strong>${Number(pb.year15_pv_soh_pct).toFixed(1)}%</strong>` : ''}</span>
          </div>
          <div class="surf-caption" style="margin-top:3px;">
            <span>15-Yr Nominal Net (undiscounted): <strong>${net15Str}</strong> (Batt fade ~${Number(pb.annual_fade_pct || 1.1).toFixed(2)}%/yr${pvFadeStr} · ${Number(pb.inflation_pct || 3).toFixed(1)}% inflation · excl. inverter swap)</span>
          </div>
        </div>
      `;
    }

    _renderAnnualRoiTab(modeSwitchHtml) {
      const st = this._getAnnualState();
      const opts = this._ensureAnnualOpts();
      const sim = st.sim;
      const pb = st.playbook;
      const tour = st.tournament;
      const savedRuns = st.savedRuns;
      const hasHp = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.heat_pump);
      const isRunAnn = this._annRunning && this._annActiveTask === 'annual';
      const isRunPb = this._annRunning && this._annActiveTask === 'playbook';
      const isRunTour = this._annRunning && this._annActiveTask === 'tournament';
      const progPillHtml = this._annRunning
        ? `<span class="wi-prog-pill"><span class="wi-prog-dot"></span><span data-ann-progress-txt>${Number((this._annProgress && this._annProgress.pct) || 3)}% complete${this._annProgress && this._annProgress.stage ? ` · ${this._escHtml(this._annProgress.stage)}` : ''}</span></span>`
        : '';

      const controlsHtml = `
        <div class="sliders-grid-3" style="margin-top:8px;">
          <div class="ctrl-box no-mb" data-tip="Fast (48 sampled days) picks Sunny, Typical, Cold &amp; Weekend days per month (~3–5s). Full 365-Day simulates every day of the trailing year (~20–30s).">
            <label class="ctrl-label">Simulation Accuracy</label>
            <select class="ctrl-select" data-ann-field="sample_mode">
              <option value="fast" ${opts.sample_mode === 'fast' ? 'selected' : ''}>Fast (48 sample days · ~4s)</option>
              <option value="full" ${opts.sample_mode === 'full' ? 'selected' : ''}>Full Year (365 days · ~25s)</option>
            </select>
          </div>
          <div class="ctrl-box" data-tip="Typical weekly EV charging energy added to off-peak slots (smart) vs peak average (no-system baseline)."><div class="slider-top"><span class="ctrl-label">Weekly EV Charge</span><span class="slider-val blue">${Number(opts.weekly_ev_kwh).toFixed(0)} kWh/wk</span></div><input type="range" min="0" max="250" step="10" value="${opts.weekly_ev_kwh}" data-ann-field="weekly_ev_kwh" data-ann-type="float" /></div>
          <div class="ctrl-box" data-tip="Optional total installed system or battery upgrade cost (£) for 15-year degradation-adjusted payback calculation."><div class="slider-top"><span class="ctrl-label">System / Upgrade Cost</span><span class="slider-val amber">£${Number(opts.system_cost_gbp).toLocaleString()}</span></div><input type="range" min="0" max="60000" step="250" value="${opts.system_cost_gbp}" data-ann-field="system_cost_gbp" data-ann-type="float" /></div>
          <div class="ctrl-box" data-tip="Assumed annual electricity price inflation for the 15-year cashflow curve (default 3.0%/yr)."><div class="slider-top"><span class="ctrl-label">Elec. Price Inflation</span><span class="slider-val cyan">${Number(opts.inflation_pct).toFixed(1)}%/yr</span></div><input type="range" min="0" max="10" step="0.5" value="${opts.inflation_pct}" data-ann-field="inflation_pct" data-ann-type="float" /></div>
          <div class="ctrl-box" data-tip="Annual solar PV panel output degradation applied to the solar self-consumption share over 15 years (typical modern panels: 0.4–0.6%/yr)."><div class="slider-top"><span class="ctrl-label">Solar Panel Fade</span><span class="slider-val amber">${Number(opts.solar_fade_pct).toFixed(1)}%/yr</span></div><input type="range" min="0" max="1.5" step="0.1" value="${opts.solar_fade_pct}" data-ann-field="solar_fade_pct" data-ann-type="float" /></div>
          <div class="ctrl-box" data-tip="Forecast-surprise haircut applied to GridIQ's optimisation bonus to show a conservative 'Realistic vs Ideal' savings band."><div class="slider-top"><span class="ctrl-label">Reality Haircut</span><span class="slider-val purple">${Number(opts.reality_haircut_pct).toFixed(0)}%</span></div><input type="range" min="0" max="20" step="1" value="${opts.reality_haircut_pct}" data-ann-field="reality_haircut_pct" data-ann-type="float" /></div>
          ${hasHp ? `<div class="toggle-card ${opts.include_heat_pump ? 'on-green' : ''}" data-ann-bool="include_heat_pump" data-tip="Includes your calibrated heat pump HTC/gamma model, EN 14511 COP curve &amp; daily DHW demand across every month."><div><div class="ctrl-title">Include Heat Pump &amp; DHW</div><div class="ctrl-sub">${opts.include_heat_pump ? 'Seasonal HTC/COP modelled' : 'House load + EV only'}</div></div><div class="switch ${opts.include_heat_pump ? 'checked' : ''}"></div></div>` : ''}
        </div>
        <div class="wi-action-row">
          <button type="button" class="wi-run-btn" data-ann-run ${this._annRunning ? 'disabled' : ''}>${isRunAnn ? 'Simulating Year…' : 'Run 12-Month ROI'}</button>
          <button type="button" class="wi-apply-btn" data-ann-playbook ${this._annRunning ? 'disabled' : ''}>${isRunPb ? 'Optimising Seasons…' : '4-Season Playbook'}</button>
          <button type="button" class="wi-apply-btn" data-ann-tournament ${this._annRunning ? 'disabled' : ''}>${isRunTour ? 'Ranking Tariffs…' : 'Tariff Tournament &amp; Sizing'}</button>
          ${progPillHtml}
        </div>
        ${this._annStatus ? `<div class="diag-strip" style="margin-top:8px;"><span>${this._escHtml(this._annStatus)}</span></div>` : ''}
      `;

      let simHtml = '';
      if (sim && sim.annual) {
        const ann = sim.annual;
        const rb = sim.reality_band || {};
        const pay = sim.payback || {};
        const view = this._annView || '2d';
        const mHtml = view === '3d'
          ? this._buildAnnualTerrain3DSvg(sim)
          : (view === 'payback' ? this._buildAnnualPaybackAndStreamsHtml(sim) : this._buildAnnual2DBarsSvg(sim));

        simHtml = `
          <div class="brain-card wi-brain-card">
            <div class="brain-icon">🧠</div>
            <div class="brain-text">
              <div class="brain-title">${this._escHtml(sim.brain_headline || '')}</div>
              <div class="brain-sub">${this._escHtml(sim.brain_subline || '')}</div>
            </div>
          </div>
          <div class="stats-grid-4" style="margin-top:10px;">
            <div class="stat-tile" data-tip="Projected full-year net electricity bill with GridIQ (incl. standing charges). Negative = net annual export profit. Ideal vs Realistic band applies your Reality Haircut.">
              <div class="stat-label">ANNUAL NET (GRIDIQ)</div>
              <div class="stat-val ${Number(ann.gridiq_gbp) <= Number(ann.basic_gbp) ? 'green' : 'amber'}">${this._fmtGbp(ann.gridiq_gbp)}</div>
              <div class="stat-sub">Realistic: <strong>${this._fmtGbp(rb.realistic_bill_gbp)}</strong> · SS ${Number(ann.self_sufficiency_pct || 0).toFixed(0)}%</div>
            </div>
            <div class="stat-tile" data-tip="Total annual savings compared to No PV / No Battery on the same tariff, heat pump, and EV load.">
              <div class="stat-label">SAVINGS VS NO SYSTEM</div>
              <div class="stat-val cyan">£${Math.round(Number(ann.savings_vs_no_sys_gbp || 0)).toLocaleString()}/yr</div>
              <div class="stat-sub">No-Sys: £${Math.round(Number(ann.no_sys_gbp || 0)).toLocaleString()} · Band £${Math.round(Number(rb.realistic_savings_gbp || 0)).toLocaleString()}–£${Math.round(Number(rb.ideal_savings_gbp || 0)).toLocaleString()}</div>
            </div>
            <div class="stat-tile" data-tip="Extra annual savings earned by GridIQ's DP optimiser over a standard off-peak timer battery (zero arbitrage / zero solar void).">
              <div class="stat-label">GRIDIQ VS STANDARD TIMER</div>
              <div class="stat-val green">+£${Math.round(Number(ann.gridiq_bonus_vs_basic_gbp || 0)).toLocaleString()}/yr</div>
              <div class="stat-sub">Basic timer bill: <strong>£${Math.round(Number(ann.basic_gbp || 0)).toLocaleString()}</strong> · SC ${Number(ann.solar_self_consumption_pct || 0).toFixed(0)}%</div>
            </div>
            <div class="stat-tile" data-tip="15-year degradation-adjusted payback (when System Cost &gt; £0) and estimated annual Equivalent Full Cycles.">
              <div class="stat-label">PAYBACK &amp; CYCLES</div>
              <div class="stat-val purple">${pay.payback_years != null ? `${Number(pay.payback_years).toFixed(1)} yrs` : `${Number(ann.cycles_yr || 0).toFixed(0)} cyc/yr`}</div>
              <div class="stat-sub">${Number(ann.cycles_yr || 0).toFixed(0)} cyc/yr · Yr-10 SoH <strong>${Number(pay.year10_soh_pct || 90).toFixed(0)}%</strong></div>
            </div>
          </div>

          <div class="ann-subpanel">
            <div class="bl-toolbar">
              <div class="seg-group">
                <button type="button" class="seg-btn ${view === '2d' ? 'active' : ''}" data-ann-view="2d">2D Monthly</button>
                <button type="button" class="seg-btn ${view === '3d' ? 'active' : ''}" data-ann-view="3d">3D Terrain</button>
                <button type="button" class="seg-btn ${view === 'payback' ? 'active' : ''}" data-ann-view="payback">Payback &amp; Streams</button>
              </div>
              <div class="seg-group">
                ${view === '2d' ? `
                  <button type="button" class="seg-btn ${(this._ann2dMode || 'bills') === 'bills' ? 'active' : ''}" data-ann-2d="bills">Bills</button>
                  <button type="button" class="seg-btn ${this._ann2dMode === 'energy' ? 'active' : ''}" data-ann-2d="energy">Energy</button>
                  <button type="button" class="seg-btn ${this._ann2dMode === 'cost' ? 'active' : ''}" data-ann-2d="cost">£/h</button>
                  <button type="button" class="seg-btn ${this._ann2dMode === 'surplus' ? 'active' : ''}" data-ann-2d="surplus">Surplus</button>
                  <button type="button" class="seg-btn ${this._ann2dMode === 'soc' ? 'active' : ''}" data-ann-2d="soc">SoC%</button>
                ` : (view === '3d' ? `
                  <button type="button" class="seg-btn ${(this._ann3dMetric || 'cost') === 'cost' ? 'active' : ''}" data-ann-3d="cost">£/h</button>
                  <button type="button" class="seg-btn ${this._ann3dMetric === 'surplus' ? 'active' : ''}" data-ann-3d="surplus">Surplus</button>
                  <button type="button" class="seg-btn ${this._ann3dMetric === 'soc' ? 'active' : ''}" data-ann-3d="soc">SoC%</button>
                  <button type="button" class="seg-btn" data-ann-reset>Reset</button>
                ` : '')}
              </div>
            </div>
            ${mHtml}
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px;">
              <input type="text" class="ann-save-inp" placeholder="Label (e.g. 115 kWh + Flux)" value="${this._escHtml(this._annSaveLabel || '')}" data-ann-save-label />
              <button type="button" class="wi-preset-btn" data-ann-save-btn>Pin Snapshot to Compare</button>
              <button type="button" class="wi-preset-btn" data-ann-refresh-cache ${this._annRunning ? 'disabled' : ''}>↻ Refresh Archive</button>
            </div>
          </div>
        `;
      } else {
        simHtml = `<div class="ac-log-empty" style="margin-top:10px;">Inherits your current <strong>What-If Simulator</strong> hardware, tariff &amp; strategy settings. Tap <strong>Run 12-Month ROI</strong> (~4s) to project full-year bills, 4 counterfactuals, heat pump demand, 3D annual terrain &amp; 15-year payback.</div>`;
      }

      const savedHtml = savedRuns.length ? `
        <div class="ann-subpanel">
          <div class="ann-subhead"><span class="ann-subtitle">Saved Run Comparison (${savedRuns.length}/5)</span></div>
          <div class="ann-tbl-wrap">
            <table class="ann-tbl">
              <thead><tr><th>Snapshot</th><th>Pack / Exp</th><th>Annual Net</th><th>Saved vs No-Sys</th><th>GridIQ Bonus</th><th>Cycles</th><th></th></tr></thead>
              <tbody>
                ${savedRuns.map((r) => `
                  <tr>
                    <td><strong>${this._escHtml(r.label)}</strong></td>
                    <td>${Number(r.battery_cap_kwh || 0).toFixed(0)} kWh / ${Number(r.max_export_kw || 0).toFixed(1)} kW</td>
                    <td><strong>${this._fmtGbp(r.gridiq_gbp)}</strong></td>
                    <td style="color:var(--giq-teal-txt);">£${Math.round(Number(r.savings_vs_no_sys_gbp || 0)).toLocaleString()}</td>
                    <td style="color:var(--giq-green-txt);">+£${Math.round(Number(r.gridiq_bonus_vs_basic_gbp || 0)).toLocaleString()}</td>
                    <td>${Number(r.cycles_yr || 0).toFixed(0)}/yr</td>
                    <td><button type="button" class="ann-del-btn" data-ann-del="${this._escHtml(r.id)}">✕</button></td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>
      ` : '';

      const pbHtml = pb && Array.isArray(pb.seasons) && pb.seasons.length ? `
        <div class="ann-subpanel">
          <div class="ann-subhead">
            <span class="ann-subtitle">4-Season Strategy Guide (Open-Loop P10 Tested)</span>
            <span class="var-pill var-ahead">Est. ${Number(pb.estimated_annual_uplift_gbp || 0) >= 0 ? '+' : ''}£${Math.round(Number(pb.estimated_annual_uplift_gbp || 0))}/yr vs Static Live</span>
          </div>
          <div class="ann-season-grid">
            ${pb.seasons.map((s) => `
              <div class="ann-season-card ${s.is_current_season ? 'cur' : ''}">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong style="font-size:12px;">${this._escHtml(s.season)}${s.is_current_season ? ' · Now' : ''}</strong>
                  <span style="font-size:10px;color:${Number(s.season_uplift_gbp || 0) >= 0 ? '#4dd0e1' : '#ffab91'};">${Number(s.season_uplift_gbp || 0) >= 0 ? `+£${Math.round(Number(s.season_uplift_gbp || 0))}` : `-£${Math.abs(Math.round(Number(s.season_uplift_gbp || 0)))}`}/qtr</span>
                </div>
                <div style="font-size:10.5px;color:var(--giq-text-mid);margin:2px 0 5px;">${this._escHtml(s.desc)} · ${this._escHtml(s.anchor_date)}</div>
                <div style="font-size:11.5px;font-weight:700;color:var(--giq-green-txt);">${this._escHtml(s.profile)}</div>
                <div style="font-size:10px;color:var(--giq-text-mid);margin-top:3px;">Risk £${Number(s.regret_gbp || 0).toFixed(2)} · &gt;90% ${Number(s.dwell_hrs || 0).toFixed(1)}h</div>
              </div>
            `).join('')}
          </div>
          ${Array.isArray(pb.current_season_changes) && pb.current_season_changes.length ? `
            <div class="wi-action-row">
              <button type="button" class="wi-apply-btn" data-ann-pb-apply-start>Apply ${this._escHtml(pb.current_season)} Strategy to Live</button>
            </div>
            ${this._annPbConfirm ? `
              <div class="wi-confirm-box">
                <strong>Confirm apply ${this._escHtml(pb.current_season)} playbook settings to live:</strong>
                <div class="wi-diff-chips">${pb.current_season_changes.map((c) => `<span class="wi-diff-chip">${this._escHtml(c.summary)}</span>`).join('')}</div>
                <div class="wi-confirm-actions">
                  <button type="button" class="wi-confirm-yes" data-ann-pb-apply-confirm>Confirm &amp; Apply</button>
                  <button type="button" class="wi-confirm-no" data-ann-pb-apply-cancel>Cancel</button>
                </div>
              </div>
            ` : ''}
          ` : '<div style="font-size:11px;color:var(--giq-green-txt);margin-top:6px;">Your live settings already match the current season playbook.</div>'}
        </div>
      ` : '';

      const tourHtml = tour && Array.isArray(tour.tariffs) && tour.tariffs.length ? `
        <div class="ann-subpanel">
          <div class="ann-subhead"><span class="ann-subtitle">UK Tariff Comparison (Your Home Profile)</span></div>
          <div class="ann-tbl-wrap">
            <table class="ann-tbl">
              <thead><tr><th>Rank</th><th>Tariff Pairing</th><th>Est. Annual Net</th><th>vs Active</th><th>Cycles</th></tr></thead>
              <tbody>
                ${tour.tariffs.map((t, i) => `
                  <tr class="${t.is_active ? 'ann-row-hi' : ''}">
                    <td>#${i + 1}</td>
                    <td><strong>${this._escHtml(t.label)}</strong>${t.is_active ? ' <span class="wi-badge">Active</span>' : ''}</td>
                    <td><strong>${this._fmtGbp(t.annual_bill_gbp)}</strong></td>
                    <td style="color:${Number(t.delta_vs_active_gbp) <= 0 ? '#69f0ae' : '#ffab91'};">${t.is_active ? 'Baseline' : `${Number(t.delta_vs_active_gbp) <= 0 ? '' : '+'}£${Math.round(Number(t.delta_vs_active_gbp))}`}</td>
                    <td>${Number(t.cycles_yr || 0).toFixed(0)}/yr</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
          <div class="ann-subhead" style="margin-top:12px;"><span class="ann-subtitle">Battery Sizing Sweet-Spot &amp; DNO Export (G98 vs G99)</span></div>
          <div class="stats-grid" style="gap:10px;">
            <div class="ann-tbl-wrap">
              <table class="ann-tbl">
                <thead><tr><th>Battery</th><th>Annual Net</th><th>Marginal £/kWh/yr</th></tr></thead>
                <tbody>
                  ${(tour.sizing || []).map((s) => `
                    <tr class="${s.is_current ? 'ann-row-hi' : ''}">
                      <td><strong>${Number(s.capacity_kwh).toFixed(0)} kWh</strong> (${s.mult}×)</td>
                      <td>${this._fmtGbp(s.annual_bill_gbp)}</td>
                      <td>${s.marginal_gbp_per_kwh_yr ? `£${Number(s.marginal_gbp_per_kwh_yr).toFixed(2)}` : '—'}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
            <div class="ann-tbl-wrap">
              <table class="ann-tbl">
                <thead><tr><th>Export Limit</th><th>Annual Net</th><th>Value vs G98</th></tr></thead>
                <tbody>
                  ${(tour.dno_export || []).map((e) => `
                    <tr class="${e.is_current ? 'ann-row-hi' : ''}">
                      <td><strong>${this._escHtml(e.label)}</strong></td>
                      <td>${this._fmtGbp(e.annual_bill_gbp)}</td>
                      <td style="color:${Number(e.value_vs_g98_gbp || 0) >= 0 ? '#69f0ae' : '#ffab91'};">${e.value_vs_g98_gbp != null ? `£${Math.round(Number(e.value_vs_g98_gbp))}/yr` : '—'}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ` : '';

      return `${modeSwitchHtml}${controlsHtml}${simHtml}${savedHtml}${pbHtml}${tourHtml}`;
    }

    _renderWhatIfSandboxBody() {
      const defPack = this._getWhatIfDefaults();
      const ov = this._ensureWhatIfOverrides();
      const mode = this._wiMode || 'sandbox';
      const ptab = this._wiParamTab || 'strategy';
      const hasHp = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.heat_pump);

      const modeSwitchHtml = `
        <div class="bl-toolbar">
          <div class="seg-group">
            <button type="button" class="seg-btn ${mode === 'sandbox' ? 'active' : ''}" data-wi-mode="sandbox">What-If Simulator</button>
            <button type="button" class="seg-btn ${mode === 'optimize' ? 'active' : ''}" data-wi-mode="optimize">Auto-Optimize Strategy</button>
            <button type="button" class="seg-btn ${mode === 'annual' ? 'active' : ''}" data-wi-mode="annual">12-Month ROI</button>
          </div>
          <span class="wi-badge">SANDBOX — READ-ONLY</span>
        </div>
      `;

      if (mode === 'annual') {
        return this._renderAnnualRoiTab(modeSwitchHtml);
      }

      if (mode === 'optimize') {
        const autoOptSt = this._st('daily_auto_optimize_strategy');
        const hasAutoOpt = Boolean(autoOptSt && autoOptSt.state !== 'unavailable');
        const autoOptOn = hasAutoOpt ? this._isOn('daily_auto_optimize_strategy') : false;
        const appPct = this._num('strategy_appetite_pct', 50);
        const appLbl = appPct <= 30 ? 'Protective' : (appPct >= 70 ? 'Profit-First' : 'Balanced');
        const rec = this._optResult || defPack.last_recommendation || null;
        const hasRec = Boolean(rec && rec.recommended && rec.baseline);
        const changes = hasRec && Array.isArray(rec.changes) ? rec.changes : [];

        return `
          ${modeSwitchHtml}
          <div class="ctrl-grid-3" style="margin-top:8px;">
            <div class="ctrl-box" data-tip="Balances Downside P10 Weather Risk &amp; Battery Longevity (0% Protective) against Expected 48h Profit (100% Profit-First).">
              <div class="slider-top"><span class="ctrl-label">Strategy Risk-Profit Appetite</span><span class="slider-val cyan" data-fmt="appetite">${appPct.toFixed(0)}% · ${appLbl}</span></div>
              <input type="range" min="0" max="100" step="5" value="${appPct}" data-slider="strategy_appetite_pct" />
            </div>
            ${hasAutoOpt ? `
              <div class="toggle-card ${autoOptOn ? 'on-green' : ''}" data-toggle="daily_auto_optimize_strategy" data-tip="When enabled, GridIQ automatically runs this KPI optimizer at 16:15 daily (after next-day rates publish) and applies safe tactical strategy settings.">
                <div><div class="ctrl-title">Daily Auto-Optimize (16:15)</div><div class="ctrl-sub">${autoOptOn ? 'Auto-tuning safe tactical knobs daily' : 'Manual review (suggest &amp; confirm)'}</div></div>
                <div class="switch ${autoOptOn ? 'checked' : ''}"></div>
              </div>
            ` : ''}
          </div>
          <div class="wi-action-row">
            <button type="button" class="wi-run-btn" data-opt-run ${this._optRunning ? 'disabled' : ''}>${this._optRunning ? 'Optimising…' : 'Suggest Optimal Strategy'}</button>
            ${this._optRunning ? `<span class="wi-prog-pill"><span class="wi-prog-dot"></span><span data-opt-progress-txt>${Number((this._optProgress && this._optProgress.pct) || 5)}% complete</span></span>` : ''}
            ${!this._optRunning && hasRec && changes.length ? `<button type="button" class="wi-apply-btn" data-opt-apply-start>Apply Recommended Strategy</button>` : ''}
          </div>
          ${this._optConfirmApply && hasRec && changes.length ? `
            <div class="wi-confirm-box">
              <strong>Confirm apply recommended strategy (${this._escHtml(rec.recommended_profile)}):</strong>
              <div class="wi-diff-chips">${changes.map((c) => `<span class="wi-diff-chip">${this._escHtml(c.summary)}</span>`).join('')}</div>
              <div class="wi-confirm-actions">
                <button type="button" class="wi-confirm-yes" data-opt-apply-confirm>Confirm &amp; Apply to Live</button>
                <button type="button" class="wi-confirm-no" data-opt-apply-cancel>Cancel</button>
              </div>
            </div>
          ` : ''}
          ${this._optApplyStatus ? `<div class="diag-strip" style="margin-top:8px;"><span>${this._escHtml(this._optApplyStatus)}</span></div>` : ''}
          ${hasRec ? (() => {
            const b = rec.baseline;
            const r = rec.recommended;
            const bExp = Number(b.expected_48h_gbp || 0);
            const rExp = Number(r.expected_48h_gbp || 0);
            const horizonTxt = rec.horizon_label || 'Today + Tomorrow (48h)';
            const fallbackHead = changes.length
              ? `Recommended ${rec.recommended_profile}: ${this._fmtVsLiveDiff(rExp, bExp)} over 48h.`
              : `Your current live settings are already optimal for 48h.`;
            const fallbackSub = `Covers ${horizonTxt} · ${rec.candidates_evaluated ? `${Number(rec.candidates_evaluated)} plans tested · ` : ''}${rec.appetite_label} (${Number(rec.appetite_pct).toFixed(0)}%)`;
            const hasCurves = Array.isArray(b.soc_96) && b.soc_96.length > 0 && Array.isArray(r.soc_96) && r.soc_96.length > 0;
            return this._renderUnifiedScenarioResults({
              modeLabel: 'Optimal',
              profileBadge: `${rec.recommended_profile} · ${rec.candidates_evaluated ? `${Number(rec.candidates_evaluated)} plans · ` : ''}${rec.appetite_label} (${Number(rec.appetite_pct).toFixed(0)}%)`,
              brainHead: rec.brain_headline || fallbackHead,
              brainSub: rec.brain_subline || fallbackSub,
              horizonTxt,
              live48h: bExp,
              cand48h: rExp,
              candToday: r.today_net_gbp != null ? Number(r.today_net_gbp) : null,
              liveToday: b.today_net_gbp != null ? Number(b.today_net_gbp) : null,
              liveRisk: Number(b.stress_regret_gbp || 0),
              candRisk: Number(r.stress_regret_gbp || 0),
              candFloorHrs: Number(r.floor_exposure_hrs || 0),
              candPeakImpKwh: Number(r.stress_peak_import_kwh || 0),
              noBatt: rec.no_battery || null,
              liveCycles: Number(b.cycles_48h || 0),
              candCycles: Number(r.cycles_48h || 0),
              liveDwellHrs: Number(b.dwell_hrs || 0),
              candDwellHrs: Number(r.dwell_hrs || 0),
              candPeakSoc: r.peak_soc_pct != null ? Number(r.peak_soc_pct) : null,
              changes,
              skippedHyp: [],
              emptyChangesMsg: 'Current live settings are already optimal for this appetite',
              overlayData: hasCurves ? {
                live: { soc_96: b.soc_96 },
                what_if: { soc_96: r.soc_96, export_kw_96: r.export_kw_96 || [] },
                clock_slot: rec.clock_slot ?? 0,
                tariff_label: rec.tariff_label || '',
              } : null,
            });
          })() : '<div class="ac-log-empty" style="margin-top:10px;">Tap <strong>Suggest Optimal Strategy</strong> to test safe combinations across <strong>Today + Tomorrow (48h)</strong> against both expected solar and cloudy-day stress. Your hardware limits and battery chemistry settings stay fixed.</div>'}
        `;
      }

      // Sandbox Mode: Presets + 3 Parameter Sub-Tabs
      let paramsHtml = '';
      if (ptab === 'strategy') {
        paramsHtml = `
          <div class="sliders-grid-3">
            <div class="ctrl-box no-mb"><label class="ctrl-label">Off-Peak Charge Mode</label><select class="ctrl-select" data-wi-field="offpeak_charge_mode">
              ${['Gentle (Spread)', 'Just-In-Time (Late Start)', 'Full Rate (Immediate)'].map((o) => `<option value="${o}" ${ov.offpeak_charge_mode === o ? 'selected' : ''}>${o}</option>`).join('')}
            </select></div>
            ${this._getSolarForecastMeta().supportsBands
              ? `<div class="ctrl-box no-mb"><label class="ctrl-label">Solar Forecast Estimate</label><select class="ctrl-select" data-wi-field="solar_forecast_estimate">
                  ${['Auto (Risk-Blended)', 'Auto (Risk-Cautious)', 'P10 (Conservative)', 'P50 (Expected)', 'P90 (Optimistic)'].map((o) => `<option value="${o}" ${ov.solar_forecast_estimate === o ? 'selected' : ''}>${o}</option>`).join('')}
                </select></div>`
              : `<div class="ctrl-box no-mb"><label class="ctrl-label">Solar Forecast Estimate</label><div class="ctrl-sub" style="padding:6px 0;">Single expected curve (${this._escHtml(this._getSolarForecastMeta().shortLabel)} — no P10/P90 bands)</div></div>`}
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">End-of-Day Min SoC</span><span class="slider-val red">${Number(ov.min_target_soc).toFixed(0)}%</span></div><input type="range" min="1" max="50" step="1" value="${ov.min_target_soc}" data-wi-field="min_target_soc" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Max Grid Charge SoC</span><span class="slider-val cyan">${Number(ov.max_grid_charge_soc).toFixed(0)}%</span></div><input type="range" min="80" max="100" step="1" value="${ov.max_grid_charge_soc}" data-wi-field="max_grid_charge_soc" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Full-Charge Penalty</span><span class="slider-val amber">${Number(ov.high_soc_dwell_penalty) > 0 ? `${Number(ov.high_soc_dwell_penalty).toFixed(2)}p` : 'Off'}</span></div><input type="range" min="0" max="1" step="0.05" value="${ov.high_soc_dwell_penalty}" data-wi-field="high_soc_dwell_penalty" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Battery Wear Cost</span><span class="slider-val amber">${(Number(ov.battery_wear_cost) * 100).toFixed(1)}p/kWh</span></div><input type="range" min="0" max="0.25" step="0.005" value="${ov.battery_wear_cost}" data-wi-field="battery_wear_cost" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Min Profit Margin</span><span class="slider-val purple">${Number(ov.arbitrage_margin).toFixed(0)}%</span></div><input type="range" min="0" max="50" step="1" value="${ov.arbitrage_margin}" data-wi-field="arbitrage_margin" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Load Forecast Scaling</span><span class="slider-val cyan">${Number(ov.load_forecast_scaling).toFixed(0)}%</span></div><input type="range" min="80" max="130" step="5" value="${ov.load_forecast_scaling}" data-wi-field="load_forecast_scaling" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Live Load Drift Cap</span><span class="slider-val amber">${Number(ov.load_drift_cap) > 0 ? `±${Number(ov.load_drift_cap).toFixed(0)}%` : 'Off'}</span></div><input type="range" min="0" max="40" step="5" value="${ov.load_drift_cap}" data-wi-field="load_drift_cap" data-wi-type="float" /></div>
          </div>
          <div class="ctrl-grid-3" style="margin-top:8px;">
            <div class="toggle-card ${ov.peak_arbitrage_topup ? 'on-amber' : ''}" data-wi-bool="peak_arbitrage_topup"><div><div class="ctrl-title">Daytime Peak Top-Up</div><div class="ctrl-sub">${ov.peak_arbitrage_topup ? 'ON' : 'OFF'}</div></div><div class="switch ${ov.peak_arbitrage_topup ? 'checked' : ''}"></div></div>
            <div class="toggle-card ${ov.weekly_balance_enabled ? 'on-green' : ''}" data-wi-bool="weekly_balance_enabled"><div><div class="ctrl-title">Weekly 100% Balance</div><div class="ctrl-sub">${ov.weekly_balance_enabled ? 'ON' : 'OFF'}</div></div><div class="switch ${ov.weekly_balance_enabled ? 'checked' : ''}"></div></div>
            <div class="toggle-card ${ov.smart_load_forecaster ? 'on-green' : ''}" data-wi-bool="smart_load_forecaster"><div><div class="ctrl-title">Smart Load Forecaster</div><div class="ctrl-sub">${ov.smart_load_forecaster ? 'Weekday/We + Thermal' : 'Legacy Flat'}</div></div><div class="switch ${ov.smart_load_forecaster ? 'checked' : ''}"></div></div>
            ${hasHp ? `<div class="toggle-card ${ov.hp_quarantine ? 'on-green' : ''}" data-wi-bool="hp_quarantine"><div><div class="ctrl-title">HP Battery Reserve</div><div class="ctrl-sub">${ov.hp_quarantine ? 'ON' : 'OFF'}</div></div><div class="switch ${ov.hp_quarantine ? 'checked' : ''}"></div></div>` : ''}
          </div>
        `;
      } else if (ptab === 'hardware') {
        paramsHtml = `
          <div style="margin-bottom:8px;"><span class="wi-badge wi-badge-hyp">HYPOTHETICAL HARDWARE / DNO — NEVER APPLIED TO LIVE</span></div>
          <div class="sliders-grid-3">
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Battery Size</span><span class="slider-val green">${Number(ov.battery_capacity).toFixed(0)} kWh</span></div><input type="range" min="10" max="150" step="1" value="${ov.battery_capacity}" data-wi-field="battery_capacity" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Max Charge Rate</span><span class="slider-val amber">${Number(ov.max_charge_rate).toFixed(1)} kW</span></div><input type="range" min="1" max="30" step="0.5" value="${ov.max_charge_rate}" data-wi-field="max_charge_rate" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Max Export Rate (DNO)</span><span class="slider-val purple">${Number(ov.max_export_rate).toFixed(1)} kW</span></div><input type="range" min="0" max="30" step="0.1" value="${ov.max_export_rate}" data-wi-field="max_export_rate" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Inverter AC↔DC Eff.</span><span class="slider-val cyan">${Math.round(Number(ov.inverter_efficiency) * 100)}%</span></div><input type="range" min="0.80" max="1.0" step="0.01" value="${ov.inverter_efficiency}" data-wi-field="inverter_efficiency" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Battery DC Eff.</span><span class="slider-val green">${Math.round(Number(ov.round_trip_efficiency) * 100)}%</span></div><input type="range" min="0.50" max="1.0" step="0.01" value="${ov.round_trip_efficiency}" data-wi-field="round_trip_efficiency" data-wi-type="float" /></div>
            <div class="toggle-card ${ov.apply_learned_battery ? 'on-green' : ''}" data-wi-bool="apply_learned_battery"><div><div class="ctrl-title">Apply Learned Curves</div><div class="ctrl-sub">${ov.apply_learned_battery ? '7×6 Learned BMS' : 'Nominal Flat'}</div></div><div class="switch ${ov.apply_learned_battery ? 'checked' : ''}"></div></div>
          </div>
        `;
      } else {
        paramsHtml = `
          <div style="margin-bottom:8px;"><span class="wi-badge wi-badge-hyp">EXTERNAL TARIFF, WEATHER &amp; EVENT STRESS TESTS — SANDBOX ONLY</span></div>
          <div class="sliders-grid-3">
            ${defPack.pairings.length ? `<div class="ctrl-box no-mb"><label class="ctrl-label">Tariff Pairing</label><select class="ctrl-select" data-wi-field="tariff_pairing_id">
              ${defPack.pairings.map((p) => `<option value="${this._escHtml(p.id)}" ${ov.tariff_pairing_id === p.id ? 'selected' : ''}>${this._escHtml(p.label)}</option>`).join('')}
            </select></div>` : ''}
            <div class="ctrl-box no-mb"><label class="ctrl-label">Hypothetical Free Session</label><select class="ctrl-select" data-wi-field="free_window_preset">
              <option value="none" ${ov.free_window_preset === 'none' ? 'selected' : ''}>None (Live Events Only)</option>
              <option value="happy_hour_1h" ${ov.free_window_preset === 'happy_hour_1h' ? 'selected' : ''}>1h Happy Hour (16 kWh Cap)</option>
              <option value="power_up_2h" ${ov.free_window_preset === 'power_up_2h' ? 'selected' : ''}>2h Power Up (Uncapped)</option>
            </select></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Solar Yield Scale</span><span class="slider-val amber">${Number(ov.solar_scale_pct).toFixed(0)}%</span></div><input type="range" min="0" max="200" step="10" value="${ov.solar_scale_pct}" data-wi-field="solar_scale_pct" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Outdoor Temp Shift</span><span class="slider-val cyan">${Number(ov.outdoor_temp_shift_c) >= 0 ? '+' : ''}${Number(ov.outdoor_temp_shift_c).toFixed(0)}°C</span></div><input type="range" min="-10" max="10" step="1" value="${ov.outdoor_temp_shift_c}" data-wi-field="outdoor_temp_shift_c" data-wi-type="float" /></div>
            <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Add Overnight EV Charge</span><span class="slider-val blue">+${Number(ov.extra_ev_kwh).toFixed(0)} kWh</span></div><input type="range" min="0" max="80" step="5" value="${ov.extra_ev_kwh}" data-wi-field="extra_ev_kwh" data-wi-type="float" /></div>
            <div class="toggle-card ${ov.spike_replay_65p ? 'on-amber' : ''}" data-wi-bool="spike_replay_65p"><div><div class="ctrl-title">65p Agile Export Spike</div><div class="ctrl-sub">${ov.spike_replay_65p ? 'Evening Spike Injected' : 'Off'}</div></div><div class="switch ${ov.spike_replay_65p ? 'checked' : ''}"></div></div>
          </div>
        `;
      }

      const res = this._wiResult;
      const safeChanges = (res && Array.isArray(res.safe_changes)) ? res.safe_changes : [];
      const skippedHyp = (res && Array.isArray(res.skipped_hypothetical)) ? res.skipped_hypothetical : [];

      return `
        ${modeSwitchHtml}
        <div class="wi-presets">
          <button type="button" class="wi-preset-btn" data-wi-preset="reset">Reset to Live</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="double_batt">Double Battery</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="no_export">No Export (0 kW)</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="cold_snap">Cold Snap (−5°C)</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="cloudy">Cloudy Day (50% PV)</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="spike65">65p Spike Replay</button>
          <button type="button" class="wi-preset-btn" data-wi-preset="ev40">EV +40 kWh</button>
        </div>
        <div class="bl-toolbar">
          <div class="seg-group">
            <button type="button" class="seg-btn ${ptab === 'strategy' ? 'active' : ''}" data-wi-ptab="strategy">Strategy (Safe)</button>
            <button type="button" class="seg-btn ${ptab === 'hardware' ? 'active' : ''}" data-wi-ptab="hardware">Hardware &amp; DNO</button>
            <button type="button" class="seg-btn ${ptab === 'stress' ? 'active' : ''}" data-wi-ptab="stress">Tariff &amp; Weather</button>
          </div>
        </div>
        ${paramsHtml}
        <div class="wi-action-row">
          <button type="button" class="wi-run-btn" data-wi-run ${this._wiRunning ? 'disabled' : ''}>${this._wiRunning ? 'Simulating 48h Plan…' : 'Run 48h What-If'}</button>
          <button type="button" class="wi-apply-btn" data-wi-apply-start ${!res || !safeChanges.length ? 'disabled' : ''}>Apply Strategy to Live${safeChanges.length ? ` (${safeChanges.length})` : ''}</button>
        </div>
        ${this._wiConfirmApply && res && safeChanges.length ? `
          <div class="wi-confirm-box">
            <strong>Confirm apply to live controls:</strong>
            <div class="wi-diff-chips">
              ${safeChanges.map((c) => `<span class="wi-diff-chip">${this._escHtml(c.summary)}</span>`).join('')}
              ${skippedHyp.length ? `<span class="wi-diff-chip wi-diff-skip">Skipped hypothetical: ${this._escHtml(skippedHyp.join(', '))}</span>` : ''}
            </div>
            <div class="wi-confirm-actions">
              <button type="button" class="wi-confirm-yes" data-wi-apply-confirm>Confirm &amp; Apply</button>
              <button type="button" class="wi-confirm-no" data-wi-apply-cancel>Cancel</button>
            </div>
          </div>
        ` : ''}
        ${this._wiApplyStatus ? `<div class="diag-strip" style="margin-top:8px;"><span>${this._escHtml(this._wiApplyStatus)}</span></div>` : ''}
        ${res ? (() => {
          const horizonTxt = res.horizon_label || 'Today + Tomorrow (48h)';
          const fallbackHead = `What-If Scenario: ${this._fmtVsLiveDiff(res.what_if.total_48h_net_gbp, res.live.total_48h_net_gbp)} over 48h.`;
          const fallbackSub = `Covers ${horizonTxt} · Tariff: ${res.tariff_label || ''}`;
          return this._renderUnifiedScenarioResults({
            modeLabel: 'What-If',
            profileBadge: '',
            brainHead: res.brain_headline || fallbackHead,
            brainSub: res.brain_subline || fallbackSub,
            horizonTxt,
            live48h: Number(res.live.total_48h_net_gbp || 0),
            cand48h: Number(res.what_if.total_48h_net_gbp || 0),
            candToday: Number(res.what_if.today_net_gbp || 0),
            liveToday: Number(res.live.today_net_gbp || 0),
            liveRisk: Number(res.live.stress_regret_gbp || 0),
            candRisk: Number(res.what_if.stress_regret_gbp || 0),
            candFloorHrs: Number(res.what_if.stress_floor_exposure_hrs ?? res.what_if.floor_exposure_hrs ?? 0),
            candPeakImpKwh: Number(res.what_if.stress_peak_import_kwh ?? 0),
            noBatt: res.no_battery || null,
            liveCycles: Number(res.live.estimated_cycles_48h || 0),
            candCycles: Number(res.what_if.estimated_cycles_48h || 0),
            liveDwellHrs: Number(res.live.high_soc_dwell_hrs || 0),
            candDwellHrs: Number(res.what_if.high_soc_dwell_hrs || 0),
            candPeakSoc: Number(res.what_if.peak_soc_pct || 0),
            changes: safeChanges,
            skippedHyp,
            emptyChangesMsg: 'Matches current live settings (tweak any control or preset above)',
            overlayData: res,
          });
        })() : ''}
      `;
    }

    _renderRatesTab(embedded = false) {
      const hideExport = Boolean(this._config && this._config.hide_export);
      const hideComparison = Boolean(this._config && this._config.hide_comparison);
      const mode = hideExport ? 'import' : this._ratesMode;
      const horizon = this._ratesHorizon;
      const isToday = horizon === 'Today';
      const now = new Date();
      const summaries = this._getComparisonSummaries();
      const selectedPlan = this._getSelectedPairingPlan();
      const slotMinutes = this._getPlanSlotMinutes(selectedPlan);
      const slotsPerHr = Math.round(60 / slotMinutes);
      const currentSlotIdx = now.getHours() * slotsPerHr + Math.floor(now.getMinutes() / slotMinutes);
      const testReplay = Boolean(this._attr('simulator_sensor', 'test_override_active', false));
      const regionCode =
        (this._tariffPlansData && this._tariffPlansData.region) ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.region) ||
        this._attr('simulator_sensor', 'tariff_region', 'C');
      const regionName =
        (this._tariffPlansData && this._tariffPlansData.region_name) ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.region_name) ||
        regionCode;

      const { slots, confirmedCount, forecastCount, slotsPerDay } = this._getRatesSeriesForPairing(selectedPlan, mode, horizon);
      const triggerP = this._getPeakChargeTriggerP(selectedPlan);
      const validSlots = slots.filter((s) => s.rateP !== null && Number.isFinite(s.rateP));

      const currentSlot = (isToday || horizon === '48h')
        ? (slots.find((s) => s.rawIdx === currentSlotIdx) || validSlots[0] || null)
        : (validSlots[0] || null);
      const avgRate = validSlots.length ? validSlots.reduce((acc, s) => acc + s.rateP, 0) / validSlots.length : 0;

      let bestSlot = null;
      validSlots.forEach((s) => {
        if (!bestSlot || (mode === 'export' ? s.rateP > bestSlot.rateP : s.rateP < bestSlot.rateP)) bestSlot = s;
      });

      const spikeCount = validSlots.filter((s) => s.rateP >= triggerP).length;
      const plungeCount = validSlots.filter((s) => s.rateP <= 0).length;
      const visibleSlots = isToday && this._ratesFilter === 'upcoming'
        ? slots.filter((s) => s.rawIdx >= currentSlotIdx)
        : slots;

      const srcLabel = mode === 'export' ? (selectedPlan.export_source || 'fallback') : (selectedPlan.import_source || 'fallback');
      const srcReadable = this._formatRateSourceLabel(srcLabel);

      const renderPillRow = (s) => {
        const isNow = (isToday || horizon === '48h') && s.rawIdx === currentSlotIdx;
        const isPast = (isToday || horizon === '48h') && s.rawIdx < currentSlotIdx;
        const { cls } = this._classifyRatePill(s.rateP, mode, triggerP);
        const rateTxt = s.rateP !== null ? this._formatRateMinor(s.rateP, 2) : '—';

        let actBadge = '';
        if (s.state === '📤' && mode === 'export') {
          actBadge = `<span class="rate-act-tag rate-act-exp" title="Scheduled ${s.kw.toFixed(1)}kW Export">${RATE_BADGE_SVGS.export}</span>`;
        } else if (s.state === '📥') {
          if (s.peakCharge) {
            actBadge = `<span class="rate-act-tag rate-act-peak" title="Scheduled Daytime Peak Top-Up (${s.kw.toFixed(1)}kW)">${RATE_BADGE_SVGS.peak}</span>`;
          } else if (mode === 'import') {
            actBadge = `<span class="rate-act-tag rate-act-chg" title="Scheduled Charge">${RATE_BADGE_SVGS.charge}</span>`;
          }
        }

        return `
          <div class="rate-row ${isNow ? 'rate-now' : ''} ${isPast ? 'rate-past' : ''} ${!s.confirmed ? 'rate-forecast' : ''}" title="${s.confirmed ? 'Confirmed rate' : 'Forecast / unconfirmed slot'}">
            <span class="rate-time">${this._escHtml(s.time)}</span>
            <div class="rate-pill ${cls}"><span>${rateTxt}</span>${actBadge}</div>
          </div>
        `;
      };

      const fourthTile =
        mode === 'export'
          ? `<div class="stat-tile" data-tip="Export rate required for daytime peak grid charging to beat peak import price ÷ RTE × profit margin + wear cost."><div class="stat-label">PEAK TOP-UP TRIGGER</div><div class="stat-val ${spikeCount > 0 ? 'green' : 'amber'}">${triggerP.toFixed(2)}p</div><div class="stat-sub">${spikeCount > 0 ? `<strong>${spikeCount}</strong> slots clear trigger` : 'No spike slots in view'}</div></div>`
          : `<div class="stat-tile" data-tip="Half-hour slots with zero or negative (plunge) import pricing — unlocks 100% battery charge cap."><div class="stat-label">PLUNGE / FREE SLOTS</div><div class="stat-val ${plungeCount > 0 ? 'cyan' : 'teal'}">${plungeCount}</div><div class="stat-sub">${plungeCount > 0 ? '100% cap unlocked in plunge' : 'No ≤0p slots listed'}</div></div>`;

      const pairingSelectorHtml = summaries.length > 1
        ? `
          <div class="rates-pairing-bar">
            <select class="rates-pairing-select" data-rates-pairing aria-label="Tariff pairing for rates view">
              ${summaries.map((s) => `<option value="${this._escHtml(s.pairing_id)}" ${s.pairing_id === selectedPlan.pairing_id ? 'selected' : ''}>${this._escHtml(s.label)}${s.is_active ? ' (Active)' : ''}</option>`).join('')}
            </select>
            <span class="var-pill var-neutral">Region ${this._escHtml(regionCode)} · ${this._escHtml(regionName)}</span>
          </div>
        `
        : `<div class="rates-pairing-bar"><span class="var-pill var-neutral">${this._escHtml(selectedPlan.label)}</span><span class="var-pill var-neutral">Region ${this._escHtml(regionCode)} · ${this._escHtml(regionName)}</span></div>`;

      const curveInnerHtml = `
        ${testReplay ? `<div class="alerts-stack"><div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Test Replay Rates Active (Offline Simulation)</div><div class="alert-sub">Showing replayed spike rates from simulator. Run Tariff Sim normally to restore live rates.</div></div></div></div>` : ''}
        ${forecastCount > 0 && !testReplay ? `<div class="alerts-stack"><div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">${confirmedCount} Confirmed · ${forecastCount} Forecast / Unconfirmed Slots</div><div class="alert-sub">${selectedPlan.forecast_slots_count > 0 ? 'Unconfirmed Agile slots are stitched from agileforecast.co.uk (dashed bars).' : 'Next-day dynamic rates publish around 16:00 UK time; dashed bars show fallback estimates.'}</div></div></div></div>` : ''}

        ${hideComparison ? '' : pairingSelectorHtml}

        <div class="filter-bar">
          ${hideExport ? '' : `<div class="seg-group">
            <button class="seg-btn ${mode === 'export' ? 'active' : ''}" data-rates-mode="export">Export</button>
            <button class="seg-btn ${mode === 'import' ? 'active' : ''}" data-rates-mode="import">Import</button>
          </div>`}
          <div class="seg-group">
            <button class="seg-btn ${horizon === 'Today' ? 'active' : ''}" data-rates-horizon="Today">Today</button>
            <button class="seg-btn ${horizon === 'Tomorrow' ? 'active' : ''}" data-rates-horizon="Tomorrow">Tomorrow</button>
            <button class="seg-btn ${horizon === '48h' ? 'active' : ''}" data-rates-horizon="48h">48h</button>
          </div>
          ${isToday ? `<div class="seg-group"><button class="seg-btn ${this._ratesFilter === 'all' ? 'active' : ''}" data-rates-filter="all">All ${slotsPerDay}</button><button class="seg-btn ${this._ratesFilter === 'upcoming' ? 'active' : ''}" data-rates-filter="upcoming">Upcoming</button></div>` : ''}
        </div>

        <div class="stats-grid-4">
          <div class="stat-tile"><div class="stat-label">${isToday || horizon === '48h' ? 'CURRENT SLOT' : 'OPENING SLOT'}</div><div class="stat-val ${mode === 'export' ? 'green' : 'cyan'}">${currentSlot && currentSlot.rateP !== null ? this._formatRateMinor(currentSlot.rateP, 2) : '—'}</div><div class="stat-sub">${currentSlot ? `@ ${this._escHtml(currentSlot.shortTime)}${slotMinutes === 15 ? ' · 15m' : ''}` : 'Awaiting rates'}</div></div>
          <div class="stat-tile"><div class="stat-label">${mode === 'export' ? 'PEAK EXPORT' : 'LOWEST IMPORT'}</div><div class="stat-val ${mode === 'export' ? 'purple' : 'green'}">${bestSlot ? this._formatRateMinor(bestSlot.rateP, 2) : '—'}</div><div class="stat-sub">${bestSlot ? `Best at <strong>${this._escHtml(bestSlot.time)}</strong>` : '—'}</div></div>
          <div class="stat-tile"><div class="stat-label">${horizon === '48h' ? '48H AVERAGE' : 'DAY AVERAGE'}</div><div class="stat-val blue">${validSlots.length ? this._formatRateMinor(avgRate, 2) : '—'}</div><div class="stat-sub">Across ${validSlots.length} ${slotMinutes === 15 ? '15-min' : 'half-hour'} slots</div></div>
          ${fourthTile}
        </div>

        ${this._buildRatesBarChartSvg(slots, mode, triggerP, currentSlotIdx, horizon)}
      `;
      const rs = this._ratesSections || {};
      const wrapRateAcc = (key, title, summary, isOpen, bodyHtml, pillCls = '') => `
        <div class="ctrl-acc ${isOpen ? 'open' : ''}" style="margin-top:10px;">
          <button type="button" class="ctrl-acc-head" data-rate-sec="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">${title}</span>
              <span class="ctrl-acc-summary ${pillCls}">${this._escHtml(summary)}</span>
            </div>
            <span class="ctrl-acc-chev">${isOpen ? '▴' : '▾'}</span>
          </button>
          ${isOpen ? `<div class="ctrl-acc-body">${bodyHtml}</div>` : ''}
        </div>
      `;
      const _annSnap = this._getAnnualState().sim;
      const wiPill = this._wiResult
        ? `48h: ${this._fmtVsLiveDiff(this._wiResult.what_if.total_48h_net_gbp, this._wiResult.live.total_48h_net_gbp)}`
        : (this._optResult ? `Suggested: ${this._optResult.recommended_profile}` : (_annSnap && _annSnap.annual ? `Annual: ${this._fmtGbp(_annSnap.annual.gridiq_gbp)}/yr` : '48h Sandbox, KPI & 12m ROI'));
      const wiCls = this._wiResult && Number(this._wiResult.delta.total_48h_gbp) < -0.05 ? 'ok' : '';
      const _lg = this._getSavingsLedgerState();
      const _lgY = _lg.yesterday;
      const lgPill = _lgY
        ? (_lgY.operating_mode === 'shadow'
          ? `Shadow Potential: +£${Number(_lgY.shadow_potential_gbp || 0).toFixed(2)} (${_lg.total_days_logged}d)`
          : `Yesterday: ${Number(_lgY.score_pct || 0).toFixed(0)}% (${_lgY.grade || ''}) · £${Number(_lgY.regret_gbp || 0).toFixed(2)} from Best Possible`)
        : 'Awaiting 1st Midnight Rollover';
      const lgCls = _lgY && _lgY.operating_mode !== 'shadow' && Number(_lgY.score_pct || 0) >= 85 ? 'ok' : '';
      const schedSummary = `${visibleSlots.length} slots · ${bestSlot ? `Best ${bestSlot.rateP.toFixed(2)}p @ ${bestSlot.time}` : 'Awaiting rates'}`;
      const curvePill = `${mode === 'export' ? 'Export' : 'Import'} ${currentSlot && currentSlot.rateP !== null ? this._formatRateMinor(currentSlot.rateP, 1) : '—'} · Best ${bestSlot ? this._formatRateMinor(bestSlot.rateP, 1) : '—'}`;
      const accsHtml = [
        embedded ? wrapRateAcc('curve', 'Import &amp; Export Rates Curve', curvePill, Boolean(rs.curve), curveInnerHtml, '') : '',
        wrapRateAcc('ledger', 'Verified Savings &amp; Daily Score Ledger', lgPill, Boolean(rs.ledger), this._renderSavingsLedgerBody(), lgCls),
        hideComparison ? '' : wrapRateAcc('whatif', 'What-If Scenario Sandbox &amp; Strategy Optimizer', wiPill, Boolean(rs.whatif), this._renderWhatIfSandboxBody(), wiCls),
        wrapRateAcc('schedule', 'Half-Hourly Rate Schedule', schedSummary, Boolean(rs.schedule), `
              <div class="diag-strip" style="margin-top:0;margin-bottom:10px;padding-top:0;border-top:none;">
                <span class="rates-legend-inline">
                  <span class="rate-leg-item"><span class="rate-act-tag rate-act-exp">${RATE_BADGE_SVGS.export}</span>Export</span>
                  <span class="rate-leg-item"><span class="rate-act-tag rate-act-peak">${RATE_BADGE_SVGS.peak}</span>Peak Top-Up</span>
                  <span class="rate-leg-item"><span class="rate-act-tag rate-act-chg">${RATE_BADGE_SVGS.charge}</span>Charge</span>
                </span>
                <span>Source: <strong>${testReplay ? 'Test Replay' : srcReadable}</strong></span>
              </div>
              <div class="rates-cols">${visibleSlots.map(renderPillRow).join('')}</div>
            `),
      ].join('');
      return embedded ? accsHtml : `${curveInnerHtml}${accsHtml}`;
    }

    async _fetchSolarDamping(force = false) {
      if (!this._hass || !this._nativeMode || this._solarDampFetching) return;
      if (!force && this._solarDampData) return;
      this._solarDampFetching = true;
      try {
        const msg = { type: 'gridiq/get_solar_damping' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._solarDampData = res;
          if (!this._isSliding && !this._isPointerDown) {
            this._lastWatchedSig = '';
            this._render();
          }
        }
      } catch (e) {
        // Fallback gracefully to sensor attributes
      } finally {
        this._solarDampFetching = false;
      }
    }

    _getSolarDampingSnapshot() {
      if (this._solarDampData && typeof this._solarDampData === 'object') {
        return this._solarDampData;
      }
      if (this._wsMeta && this._wsMeta.solar_damping && typeof this._wsMeta.solar_damping === 'object') {
        return this._wsMeta.solar_damping;
      }
      const { factors, deltas } = this._getDampingTelemetry();
      const solRaw = new Array(24).fill(0);
      const solcastHourly = this._attr('solcast_today', 'detailedHourly', []) || [];
      if (Array.isArray(solcastHourly)) {
        solcastHourly.forEach((slot, idx) => {
          if (slot && idx < 24) solRaw[idx] = Number(slot.pv_estimate || 0);
        });
      }
      const activeHrs = [];
      for (let h = 0; h < 24; h++) {
        if (solRaw[h] > 0.03 || factors[h] < 0.995 || Math.abs(deltas[h]) >= 0.0005) activeHrs.push(h);
      }
      const dlStart = activeHrs.length ? Math.max(0, Math.min(...activeHrs) - 1) : 6;
      const dlEnd = activeHrs.length ? Math.min(23, Math.max(...activeHrs) + 1) : 20;
      const grid = Array.from({ length: 7 }, () => new Array(12).fill(1.0));
      return {
        factors,
        deltas,
        solcast_raw: solRaw,
        solcast_damped: solRaw.map((v, i) => Number((v * (factors[i] ?? 1)).toFixed(2))),
        daylight_start: dlStart,
        daylight_end: dlEnd,
        sky_map: {
          az_labels: ['60–80°', '80–100°', '100–120°', '120–140°', '140–160°', '160–180°', '180–200°', '200–220°', '220–240°', '240–260°', '260–280°', '280–300°'],
          az_mids: [70, 90, 110, 130, 150, 170, 190, 210, 230, 250, 270, 290],
          el_labels: ['0–8°', '8–16°', '16–25°', '25–35°', '35–45°', '45–55°', '55–65°'],
          el_mids: [4, 12, 20.5, 30, 40, 50, 60],
          grid,
          observed: Array.from({ length: 7 }, () => new Array(12).fill(false)),
          samples: Array.from({ length: 7 }, () => new Array(12).fill(0)),
          observed_cells: 0,
          total_cells: 84,
          today_arc: [],
          live_sun: { az: 180, el: 15, trans: 1.0, above_horizon: false, hour: new Date().getHours(), from_ha: false },
        },
      };
    }

    _shadingBarColor(factor) {
      if (factor >= 0.95) return { top: '#26e0c7', bot: '#00796b', txt: '#64ffda' };
      if (factor >= 0.60) return { top: '#ffd54f', bot: '#e65100', txt: '#ffe082' };
      return { top: '#ff7043', bot: '#b71c1c', txt: '#ffab91' };
    }

    _skyColorForTrans(trans) {
      const r = Math.max(0, Math.min(1, trans));
      if (r < 0.55) {
        // Deep shading: coral/crimson -> warm amber
        const t = r / 0.55;
        const h = Math.round(6 + t * 34);
        const s = Math.round(74 + t * 14);
        const l = Math.round(36 + t * 14);
        return `hsl(${h}, ${s}%, ${l}%)`;
      }
      // Moderate to clear sky: amber -> bright cyan/emerald
      const t = (r - 0.55) / 0.45;
      const h = Math.round(40 + t * 138);
      const s = Math.round(84 - t * 6);
      const l = Math.round(48 - t * 2);
      return `hsl(${h}, ${s}%, ${l}%)`;
    }

    _buildDampingProfile2DSvg(snap) {
      const factors = snap.factors || new Array(24).fill(1);
      const solRaw = snap.solcast_raw || new Array(24).fill(0);
      const zoomDay = this._solarDampZoom !== '24h';
      const hStart = zoomDay ? Math.max(0, Number(snap.daylight_start ?? 6)) : 0;
      const hEnd = zoomDay ? Math.min(23, Number(snap.daylight_end ?? 20)) : 23;
      const spanHrs = Math.max(4, hEnd - hStart + 1);
      const curHr = new Date().getHours();

      const W = 500, H = 225, padL = 40, padR = 14, padT = 18, padB = 28;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const slotW = plotW / spanHrs;
      const barW = Math.min(26, slotW * 0.66);
      const yForPct = (p) => padT + (1 - Math.max(0, Math.min(1, p))) * plotH;
      const maxSol = Math.max(0.5, ...solRaw);

      const gridSvg = [0, 0.25, 0.5, 0.75, 1.0].map((lvl) => {
        const y = yForPct(lvl).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${lvl === 0 ? 'rgba(255,255,255,0.22)' : 'rgba(255,255,255,0.10)'}" stroke-width="1" ${lvl === 0 ? '' : 'stroke-dasharray="3 3"'} /><text x="${padL - 6}" y="${Number(y) + 3.5}" fill="rgba(255,255,255,0.62)" font-size="9" text-anchor="end">${Math.round(lvl * 100)}%</text>`;
      }).join('');

      // Translucent Solcast raw irradiance area behind bars
      const solPts = [];
      for (let i = 0; i < spanHrs; i++) {
        const h = hStart + i;
        const cx = padL + (i + 0.5) * slotW;
        const sy = padT + plotH - (Math.max(0, Number(solRaw[h] || 0)) / maxSol) * (plotH * 0.92);
        solPts.push(`${cx.toFixed(1)},${sy.toFixed(1)}`);
      }
      const solAreaPath = solPts.length > 1
        ? `M${(padL + 0.5 * slotW).toFixed(1)},${(padT + plotH).toFixed(1)} L${solPts.join(' L')} L${(padL + (spanHrs - 0.5) * slotW).toFixed(1)},${(padT + plotH).toFixed(1)} Z`
        : '';
      const solLinePath = solPts.length > 1 ? `M${solPts.join(' L')}` : '';

      const barsSvg = [];
      const xLabels = [];
      const stepLbl = spanHrs <= 12 ? 1 : (spanHrs <= 18 ? 2 : 3);

      for (let i = 0; i < spanHrs; i++) {
        const h = hStart + i;
        const val = Number.isFinite(factors[h]) ? factors[h] : 1.0;
        const isSunlit = Number(solRaw[h] || 0) > 0.03 || val < 0.995;
        const cx = padL + (i + 0.5) * slotW;
        const y = yForPct(val);
        const bh = Math.max(0, padT + plotH - y);

        if (!isSunlit) {
          // Subtle night ghost rail
          barsSvg.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${padT.toFixed(1)}" width="${barW.toFixed(1)}" height="${plotH.toFixed(1)}" rx="3" fill="rgba(255,255,255,0.045)"><title>${String(h).padStart(2, '0')}:00 — Night (100% baseline)</title></rect>`);
        } else {
          // Ghosted shading loss cap from bar top to 100%
          if (val < 0.995) {
            const lossH = Math.max(0, y - padT);
            barsSvg.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${padT.toFixed(1)}" width="${barW.toFixed(1)}" height="${lossH.toFixed(1)}" rx="3" fill="rgba(239, 83, 80, 0.12)" stroke="rgba(239, 83, 80, 0.28)" stroke-width="0.7" stroke-dasharray="2 2" />`);
          }
          const col = this._shadingBarColor(val);
          const gid = `sdBar${h}`;
          barsSvg.push(`<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${col.top}" /><stop offset="100%" stop-color="${col.bot}" stop-opacity="0.82" /></linearGradient></defs>`);
          barsSvg.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3.5" fill="url(#${gid})"><title>${String(h).padStart(2, '0')}:00 — Transmittance: ${Math.round(val * 100)}% (${val.toFixed(3)}) · ${this._escHtml(this._getSolarForecastMeta().shortLabel)}: ${Number(solRaw[h] || 0).toFixed(2)} kW</title></rect>`);
          if (val < 0.995) {
            barsSvg.push(`<text x="${cx.toFixed(1)}" y="${Math.max(padT + 9, y - 4).toFixed(1)}" fill="${col.txt}" font-size="8.5" font-weight="700" text-anchor="middle">${Math.round(val * 100)}%</text>`);
          }
        }
        if (i % stepLbl === 0 || i === spanHrs - 1) {
          xLabels.push(`<text x="${cx.toFixed(1)}" y="${H - 7}" fill="rgba(255,255,255,0.62)" font-size="9" text-anchor="middle">${String(h).padStart(2, '0')}h</text>`);
        }
      }

      let nowPinSvg = '';
      if (curHr >= hStart && curHr <= hEnd) {
        const nx = padL + (curHr - hStart + 0.5) * slotW;
        nowPinSvg = `<line x1="${nx.toFixed(1)}" y1="${padT}" x2="${nx.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255,213,79,0.55)" stroke-width="1.2" stroke-dasharray="3 2" /><text x="${nx.toFixed(1)}" y="${padT - 5}" fill="#ffd54f" font-size="8.5" font-weight="700" text-anchor="middle">Now</text>`;
      }

      return `
        <div class="surf-wrap" style="cursor:default;">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="Solar Shading Profile">
            ${gridSvg}
            ${solAreaPath ? `<path d="${solAreaPath}" fill="rgba(255, 193, 7, 0.11)" /><path d="${solLinePath}" fill="none" stroke="rgba(255, 193, 7, 0.48)" stroke-width="1.4" stroke-dasharray="3.5 2.5" />` : ''}
            ${barsSvg.join('')}
            ${nowPinSvg}
            ${xLabels.join('')}
          </svg>
          <div class="surf-caption">
            <span><span style="color:#26e0c7">■</span> Clear (≥95%) · <span style="color:var(--giq-amber-txt)">■</span> Partial (60–94%) · <span style="color:#ff7043">■</span> Shaded (&lt;60%)</span>
            <span><span style="color:rgba(255,193,7,0.85)">╌</span> Today ${this._escHtml(this._getSolarForecastMeta().shortLabel)} Curve</span>
          </div>
        </div>
      `;
    }

    _buildPerStringSky3DSvg(strRow, innerOnly = false) {
      const doc = (strRow && strRow.doctor) || {};
      const sky = (doc && doc.sky_map) || {};
      const grid = sky.grid || [];
      const rawGrid = sky.raw_grid || [];
      const obsGrid = sky.observed || [];
      const azLabels = sky.az_labels || [];
      const elLabels = sky.el_labels || [];
      const unitLbl = String(sky.unit || 'W/p');
      const peakVal = Number(sky.peak_val || 0);

      if (!Array.isArray(grid) || !grid.length || !Array.isArray(grid[0])) {
        return '<div class="ac-log-empty">Per-string 3D sky profile waiting for daytime readings (≥12° sun elevation).</div>';
      }

      const nE = grid.length;
      const nA = grid[0].length;
      const W = 480, H = 232, cx = W * 0.50, cy = H * 0.58, scale = 138;
      const yaw = Number.isFinite(this._pvsSkyYaw) ? this._pvsSkyYaw : -0.62;
      const pitch = Number.isFinite(this._pvsSkyPitch) ? this._pvsSkyPitch : 0.50;
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch), sinP = Math.sin(pitch);

      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.28;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return { px: cx + x1 * scale, py: cy - z2 * scale, depth: y2 };
      };

      const floorCorners = [
        project(-0.5, -0.5, 0),
        project(0.5, -0.5, 0),
        project(0.5, 0.5, 0),
        project(-0.5, 0.5, 0),
      ];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
      const zTop = project(-0.5, -0.5, 0.70);
      const zBot = floorCorners[0];
      const azLblPt = project(0.0, -0.65, 0);
      const elLblPt = project(-0.67, 0.0, 0);
      const trLblPt = project(-0.56, -0.56, 0.75);

      const cellVal = (e, a) => {
        const v = grid[e] && grid[e][a];
        return v == null ? null : Math.max(0, Math.min(1, Number(v)));
      };

      const quads = [];
      for (let e = 0; e < nE - 1; e++) {
        for (let a = 0; a < nA - 1; a++) {
          const vals = [cellVal(e, a), cellVal(e, a + 1), cellVal(e + 1, a + 1), cellVal(e + 1, a)];
          const validVals = vals.filter((v) => v !== null);
          const avgT = validVals.length ? (validVals.reduce((s, x) => s + x, 0) / validVals.length) : 0.0;
          const zVals = vals.map((v) => (v === null ? 0.03 : Math.max(0.03, v * 0.70)));
          const pts = [
            [a / (nA - 1) - 0.5, e / (nE - 1) - 0.5, zVals[0]],
            [(a + 1) / (nA - 1) - 0.5, e / (nE - 1) - 0.5, zVals[1]],
            [(a + 1) / (nA - 1) - 0.5, (e + 1) / (nE - 1) - 0.5, zVals[2]],
            [a / (nA - 1) - 0.5, (e + 1) / (nE - 1) - 0.5, zVals[3]],
          ];
          const proj = pts.map(([x, y, z]) => project(x, y, z));
          const avgDepth = (proj[0].depth + proj[1].depth + proj[2].depth + proj[3].depth) * 0.25;
          const isObs = Boolean(
            (obsGrid[e] && obsGrid[e][a]) ||
            (obsGrid[e] && obsGrid[e][a + 1]) ||
            (obsGrid[e + 1] && obsGrid[e + 1][a + 1]) ||
            (obsGrid[e + 1] && obsGrid[e + 1][a])
          );
          const rawC = rawGrid[e] && rawGrid[e][a];
          const titleVal = rawC != null ? `${rawC} ${unitLbl} (${Math.round(avgT * 100)}%)` : 'Awaiting clear sun';
          quads.push({
            proj, avgDepth, avgT, isObs,
            label: `${strRow.name} · Az ${azLabels[a] || ''} · El ${elLabels[e] || ''}: ${titleVal}`,
          });
        }
      }
      quads.sort((a, b) => b.avgDepth - a.avgDepth);

      const quadsSvg = quads.map((q) => {
        const poly = q.proj.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
        const fill = q.isObs ? this._skyColorForTrans(q.avgT) : 'rgba(148,163,184,0.16)';
        const stroke = q.isObs ? 'rgba(255,255,255,0.80)' : 'rgba(255,255,255,0.18)';
        const dash = q.isObs ? '' : ' stroke-dasharray="2.5 2"';
        return `<polygon points="${poly}" fill="${fill}" fill-opacity="${q.isObs ? '0.92' : '0.45'}" stroke="${stroke}" stroke-width="${q.isObs ? '1.1' : '0.65'}"${dash}><title>${this._escHtml(q.label)}</title></polygon>`;
      }).join('');

      const peakLbl = peakVal > 0 ? `Peak ${peakVal} ${unitLbl}` : '100% Ref';
      const svgInner = `
            <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
            <line x1="${zBot.px.toFixed(1)}" y1="${zBot.py.toFixed(1)}" x2="${zTop.px.toFixed(1)}" y2="${zTop.py.toFixed(1)}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="2 2" />
            ${quadsSvg}
            <text x="${trLblPt.px.toFixed(1)}" y="${trLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">${this._escHtml(peakLbl)}</text>
            <text x="${azLblPt.px.toFixed(1)}" y="${azLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Sun Azimuth (60° E → 180° S → 300° W)</text>
            <text x="${elLblPt.px.toFixed(1)}" y="${elLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Elevation (12° → 68°)</text>
      `;
      if (innerOnly) return svgInner;

      const obsCells = Number(sky.observed_cells || 0);
      const totCells = Number(sky.total_cells || 48);
      return `
        <div class="surf-wrap" data-pvs-sky-drag="${this._escHtml(strRow.powerEntity || strRow.id)}">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg pvs-sky-svg" aria-label="Per-String 3D Sky Profile">
            ${svgInner}
          </svg>
          <div class="surf-caption">
            <span>Drag to orbit · ${obsCells}/${totCells} sky cells observed (${this._escHtml(strRow.name)})</span>
            <span>${obsCells > 0 ? `Observed Peak: <strong>${Number(sky.observed_peak || 0)} ${this._escHtml(unitLbl)}</strong>` : 'Collecting clear sun (≥12° elevation)'}</span>
          </div>
        </div>
      `;
    }

    _buildSolarSky3DSvg(snap, innerOnly = false) {
      const sky = (snap && snap.sky_map) || {};
      const grid = sky.grid || [];
      const obsGrid = sky.observed || [];
      const azLabels = sky.az_labels || [];
      const elLabels = sky.el_labels || [];
      const azMids = sky.az_mids || [70, 90, 110, 130, 150, 170, 190, 210, 230, 250, 270, 290];
      const elMids = sky.el_mids || [4, 12, 20.5, 30, 40, 50, 60];

      if (!Array.isArray(grid) || !grid.length || !Array.isArray(grid[0])) {
        return '<div class="ac-log-empty">3D Sky Obstruction Map waiting for readings.</div>';
      }

      const nE = grid.length;
      const nA = grid[0].length;
      const W = 480, H = 250, cx = W * 0.50, cy = H * 0.56, scale = 142;
      const yaw = this._skySurfYaw, pitch = this._skySurfPitch;
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch), sinP = Math.sin(pitch);

      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.30;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return { px: cx + x1 * scale, py: cy - z2 * scale, depth: y2 };
      };

      const floorCorners = [
        project(-0.5, -0.5, 0),
        project(0.5, -0.5, 0),
        project(0.5, 0.5, 0),
        project(-0.5, 0.5, 0),
      ];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
      const zTop = project(-0.5, -0.5, 0.72);
      const zBot = floorCorners[0];
      const azLblPt = project(0.0, -0.65, 0);
      const elLblPt = project(-0.67, 0.0, 0);
      const trLblPt = project(-0.57, -0.56, 0.76);

      const quads = [];
      for (let e = 0; e < nE - 1; e++) {
        for (let a = 0; a < nA - 1; a++) {
          const v00 = Number(grid[e][a] ?? 1);
          const v01 = Number(grid[e][a + 1] ?? 1);
          const v11 = Number(grid[e + 1][a + 1] ?? 1);
          const v10 = Number(grid[e + 1][a] ?? 1);
          const pts = [
            [a / (nA - 1) - 0.5, e / (nE - 1) - 0.5, Math.max(0, Math.min(1, v00)) * 0.72],
            [(a + 1) / (nA - 1) - 0.5, e / (nE - 1) - 0.5, Math.max(0, Math.min(1, v01)) * 0.72],
            [(a + 1) / (nA - 1) - 0.5, (e + 1) / (nE - 1) - 0.5, Math.max(0, Math.min(1, v11)) * 0.72],
            [a / (nA - 1) - 0.5, (e + 1) / (nE - 1) - 0.5, Math.max(0, Math.min(1, v10)) * 0.72],
          ];
          const proj = pts.map(([x, y, z]) => project(x, y, z));
          const avgDepth = (proj[0].depth + proj[1].depth + proj[2].depth + proj[3].depth) * 0.25;
          const avgT = (v00 + v01 + v11 + v10) * 0.25;
          const isObs = Boolean(
            (obsGrid && obsGrid[e] && obsGrid[e][a]) ||
              (obsGrid && obsGrid[e + 1] && obsGrid[e + 1][a + 1])
          );
          quads.push({
            proj,
            avgDepth,
            avgT,
            isObs,
            label: `Az ${azLabels[a] || ''} · El ${elLabels[e] || ''}: ${Math.round(avgT * 100)}% forecast reaching panels`,
          });
        }
      }
      quads.sort((a, b) => b.avgDepth - a.avgDepth);

      const quadsSvg = quads.map((q) => {
        const poly = q.proj.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
        const fill = this._skyColorForTrans(q.avgT);
        const stroke = q.isObs ? 'rgba(255,255,255,0.82)' : 'rgba(255,255,255,0.22)';
        const dash = q.isObs ? '' : ' stroke-dasharray="2.5 2"';
        return `<polygon points="${poly}" fill="${fill}" fill-opacity="${q.isObs ? '0.94' : '0.74'}" stroke="${stroke}" stroke-width="${q.isObs ? '1.15' : '0.72'}"${dash}><title>${this._escHtml(q.label)}${q.isObs ? ' (Observed)' : ' (Seeded / Extrapolated)'}</title></polygon>`;
      }).join('');

      const normCoord = (val, mids) => {
        if (val <= mids[0]) return -0.5;
        if (val >= mids[mids.length - 1]) return 0.5;
        for (let i = 0; i < mids.length - 1; i++) {
          if (val >= mids[i] && val <= mids[i + 1]) {
            const frac = (val - mids[i]) / Math.max(0.01, mids[i + 1] - mids[i]);
            return (i + frac) / (mids.length - 1) - 0.5;
          }
        }
        return 0;
      };

      // Today's golden sun arc riding across the 3D surface
      const arc = Array.isArray(sky.today_arc) ? sky.today_arc : [];
      const arcPts = arc
        .filter((p) => p.az >= 60 && p.az <= 300 && p.el >= 0)
        .map((p) => project(normCoord(p.az, azMids), normCoord(p.el, elMids), Math.max(0, Math.min(1, Number(p.trans ?? 1))) * 0.72 + 0.02));
      const arcPathSvg = arcPts.length > 1
        ? `<path d="${arcPts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ')}" fill="none" stroke="#FFD54F" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" opacity="0.92" />`
        : '';

      const sun = sky.live_sun || { az: 180, el: 15, trans: 1.0, above_horizon: false };
      let livePinSvg = '';
      if (sun.above_horizon && sun.az >= 60 && sun.az <= 300) {
        const sx = normCoord(sun.az, azMids);
        const sy = normCoord(sun.el, elMids);
        const sz = Math.max(0, Math.min(1, Number(sun.trans ?? 1))) * 0.72;
        const sp = project(sx, sy, sz);
        const sb = project(sx, sy, 0);
        livePinSvg = `
          <line x1="${sb.px.toFixed(1)}" y1="${sb.py.toFixed(1)}" x2="${sp.px.toFixed(1)}" y2="${sp.py.toFixed(1)}" stroke="#FFE082" stroke-width="1.4" stroke-dasharray="2 2" />
          <circle cx="${sp.px.toFixed(1)}" cy="${sp.py.toFixed(1)}" r="5.4" fill="#FFD54F" stroke="#111318" stroke-width="1.6">
            <title>Live Sun: Az ${Number(sun.az).toFixed(0)}° · El ${Number(sun.el).toFixed(1)}° → ${Math.round(Number(sun.trans ?? 1) * 100)}%</title>
          </circle>
        `;
      }

      const svgInner = `
            <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
            <line x1="${zBot.px.toFixed(1)}" y1="${zBot.py.toFixed(1)}" x2="${zTop.px.toFixed(1)}" y2="${zTop.py.toFixed(1)}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="2 2" />
            ${quadsSvg}
            ${arcPathSvg}
            ${livePinSvg}
            <text x="${trLblPt.px.toFixed(1)}" y="${trLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">100% Clear</text>
            <text x="${azLblPt.px.toFixed(1)}" y="${azLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Sun Azimuth (60° E → 180° S → 300° W)</text>
            <text x="${elLblPt.px.toFixed(1)}" y="${elLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Elevation (0° → 65°)</text>
      `;
      if (innerOnly) return svgInner;

      const obsCells = Number(sky.observed_cells || 0);
      const totCells = Number(sky.total_cells || 84);
      const sunTxt = sun.above_horizon
        ? `Sun: <strong>${Number(sun.az).toFixed(0)}°</strong> Az · <strong>${Number(sun.el).toFixed(1)}°</strong> El (${Math.round(Number(sun.trans ?? 1) * 100)}%)`
        : `Sun below horizon (${Number(sun.el).toFixed(1)}°) · Gold line = Today's Arc`;

      return `
        <div class="sky-intro">
          <div class="sky-intro-title">3D Horizon &amp; Shading Map (Sun Azimuth × Elevation)</div>
          <div class="sky-intro-sub">Shows how much of ${this._escHtml(this._getSolarForecastMeta().shortLabel)}'s forecast reaches your panels at each sun compass angle and height. Dips mark real obstructions (trees, roofs, chimneys) that your array clears as the sun climbs higher in spring and summer.</div>
        </div>
        <div class="surf-wrap" data-sky-surf-drag>
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg sky-surf-svg" aria-label="3D Sky Obstruction Map">
            ${svgInner}
          </svg>
          <div class="surf-caption">
            <span>Drag to orbit · ${obsCells}/${totCells} sky cells observed (Solid = Measured · Dashed = Projected)</span>
            <span>${sunTxt}</span>
          </div>
        </div>
      `;
    }

    _buildDampingChanges2DSvg(snap) {
      const deltas = snap.deltas || new Array(24).fill(0);
      const zoomDay = this._solarDampZoom !== '24h';
      const hStart = zoomDay ? Math.max(0, Number(snap.daylight_start ?? 6)) : 0;
      const hEnd = zoomDay ? Math.min(23, Number(snap.daylight_end ?? 20)) : 23;
      const spanHrs = Math.max(4, hEnd - hStart + 1);

      const W = 500, H = 225, padL = 42, padR = 14, padT = 18, padB = 28;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const slotW = plotW / spanHrs;
      const barW = Math.min(24, slotW * 0.62);

      // Compute clean rounded percentage-point axis bounds that ALWAYS include 0%
      const visPct = [];
      for (let h = hStart; h <= hEnd; h++) visPct.push((Number(deltas[h]) || 0) * 100);
      const rawMaxP = Math.max(0, ...visPct);
      const rawMinP = Math.min(0, ...visPct);
      const maxAbs = Math.max(2, rawMaxP, Math.abs(rawMinP));
      const stepP = maxAbs <= 4 ? 1 : (maxAbs <= 10 ? 2 : (maxAbs <= 25 ? 5 : 10));
      const maxY = Math.max(stepP, Math.ceil((rawMaxP + stepP * 0.25) / stepP) * stepP);
      const minY = Math.min(-stepP, Math.floor((rawMinP - stepP * 0.25) / stepP) * stepP);

      const yForPct = (p) => padT + (1 - (p - minY) / Math.max(1e-6, maxY - minY)) * plotH;
      const zeroY = yForPct(0);

      const ticks = [];
      for (let t = minY; t <= maxY + 0.001; t += stepP) ticks.push(Math.round(t));
      const gridSvg = ticks.map((val) => {
        const y = yForPct(val).toFixed(1);
        const isZero = val === 0;
        const lbl = val > 0 ? `+${val}%` : `${val}%`;
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${isZero ? 'rgba(255,255,255,0.42)' : 'rgba(255,255,255,0.10)'}" stroke-width="${isZero ? '1.3' : '1'}" ${isZero ? '' : 'stroke-dasharray="3 3"'} /><text x="${padL - 6}" y="${Number(y) + 3.5}" fill="${isZero ? '#fff' : 'rgba(255,255,255,0.62)'}" font-size="9" font-weight="${isZero ? '700' : '400'}" text-anchor="end">${lbl}</text>`;
      }).join('');

      const barsSvg = [];
      const xLabels = [];
      const stepLbl = spanHrs <= 12 ? 1 : (spanHrs <= 18 ? 2 : 3);
      for (let i = 0; i < spanHrs; i++) {
        const h = hStart + i;
        const pct = (Number(deltas[h]) || 0) * 100;
        const cx = padL + (i + 0.5) * slotW;
        if (Math.abs(pct) >= 0.05) {
          const yVal = yForPct(pct);
          const isPos = pct > 0;
          const x0 = cx - barW / 2;
          const x1 = cx + barW / 2;
          const hBar = Math.max(3, Math.abs(zeroY - yVal));
          const r = Math.min(4, hBar * 0.45, barW * 0.4);
          // Flat on 0% baseline, rounded ONLY on outer tip
          let dPath;
          if (isPos) {
            const topY = zeroY - hBar;
            dPath = `M${x0.toFixed(1)},${zeroY.toFixed(1)} L${x0.toFixed(1)},${(topY + r).toFixed(1)} Q${x0.toFixed(1)},${topY.toFixed(1)} ${(x0 + r).toFixed(1)},${topY.toFixed(1)} L${(x1 - r).toFixed(1)},${topY.toFixed(1)} Q${x1.toFixed(1)},${topY.toFixed(1)} ${x1.toFixed(1)},${(topY + r).toFixed(1)} L${x1.toFixed(1)},${zeroY.toFixed(1)} Z`;
            barsSvg.push(`<path d="${dPath}" fill="#4CAF50"><title>${String(h).padStart(2, '0')}:00 — Change: +${pct.toFixed(1)}% (+${(pct / 100).toFixed(3)})</title></path>`);
            barsSvg.push(`<text x="${cx.toFixed(1)}" y="${Math.max(padT + 9, topY - 4).toFixed(1)}" fill="#81c784" font-size="8.5" font-weight="700" text-anchor="middle">+${pct.toFixed(1)}%</text>`);
          } else {
            const botY = zeroY + hBar;
            dPath = `M${x0.toFixed(1)},${zeroY.toFixed(1)} L${x0.toFixed(1)},${(botY - r).toFixed(1)} Q${x0.toFixed(1)},${botY.toFixed(1)} ${(x0 + r).toFixed(1)},${botY.toFixed(1)} L${(x1 - r).toFixed(1)},${botY.toFixed(1)} Q${x1.toFixed(1)},${botY.toFixed(1)} ${x1.toFixed(1)},${(botY - r).toFixed(1)} L${x1.toFixed(1)},${zeroY.toFixed(1)} Z`;
            barsSvg.push(`<path d="${dPath}" fill="#EF5350"><title>${String(h).padStart(2, '0')}:00 — Change: ${pct.toFixed(1)}% (${(pct / 100).toFixed(3)})</title></path>`);
            barsSvg.push(`<text x="${cx.toFixed(1)}" y="${Math.min(padT + plotH - 2, botY + 10).toFixed(1)}" fill="#ef9a9a" font-size="8.5" font-weight="700" text-anchor="middle">${pct.toFixed(1)}%</text>`);
          }
        }
        if (i % stepLbl === 0 || i === spanHrs - 1) {
          xLabels.push(`<text x="${cx.toFixed(1)}" y="${H - 7}" fill="rgba(255,255,255,0.62)" font-size="9" text-anchor="middle">${String(h).padStart(2, '0')}h</text>`);
        }
      }

      const posCnt = deltas.filter((v) => v >= 0.0005).length;
      const negCnt = deltas.filter((v) => v <= -0.0005).length;
      return `
        <div class="surf-wrap" style="cursor:default;">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="Recent Solar Damping Adjustments">
            ${gridSvg}
            ${barsSvg.join('')}
            ${xLabels.join('')}
          </svg>
          <div class="surf-caption">
            <span><span style="color:#4CAF50">■</span> Clearer (+${posCnt}h) · <span style="color:#EF5350">■</span> More Shaded (-${negCnt}h)</span>
            <span>Percentage-point adjustments from latest tuning cycle</span>
          </div>
        </div>
      `;
    }

    _renderSolarDampingCard() {
      const snap = this._getSolarDampingSnapshot();
      const tab = this._solarDampTab || 'sky3d';
      const zoomDay = this._solarDampZoom !== '24h';
      const factors = snap.factors || [];
      const dampedHrs = factors.filter((v) => v < 0.995).length;
      const obsCells = Number((snap.sky_map && snap.sky_map.observed_cells) || 0);

      let plotHtml = '';
      if (tab === 'sky3d') plotHtml = this._buildSolarSky3DSvg(snap);
      else if (tab === 'changes') plotHtml = this._buildDampingChanges2DSvg(snap);
      else plotHtml = this._buildDampingProfile2DSvg(snap);

      return `
        <div class="chart-card">
          <div class="chart-header" style="flex-wrap:wrap;gap:8px;">
            <span class="chart-title">Solar Damping &amp; Sky Map</span>
            <span class="var-pill var-neutral">${tab === 'sky3d' ? `${obsCells}/84 sky cells` : (dampedHrs > 0 ? `${dampedHrs} shaded hrs active` : 'All 100% (Clear)')}</span>
          </div>
          <div class="bl-toolbar">
            <div class="seg-group">
              <button type="button" class="seg-btn ${tab === 'sky3d' ? 'active' : ''}" data-sd-tab="sky3d">3D Sky Map</button>
              <button type="button" class="seg-btn ${tab === 'profile' ? 'active' : ''}" data-sd-tab="profile">Shading Profile</button>
              <button type="button" class="seg-btn ${tab === 'changes' ? 'active' : ''}" data-sd-tab="changes">Recent Changes</button>
            </div>
            <div class="seg-group">
              ${tab !== 'sky3d' ? `
                <button type="button" class="seg-btn ${zoomDay ? 'active' : ''}" data-sd-zoom="daylight">Daylight</button>
                <button type="button" class="seg-btn ${!zoomDay ? 'active' : ''}" data-sd-zoom="24h">24h</button>
              ` : `
                <button type="button" class="seg-btn" data-sky-surf-reset>Reset</button>
                <button type="button" class="seg-btn" data-sd-refresh title="Refresh sky map">↻</button>
              `}
            </div>
          </div>
          ${plotHtml}
        </div>
      `;
    }

    _readPvStringMetricPref() {
      try {
        const v = window.localStorage.getItem('gridiq_pv_str_metric');
        if (v === 'kw' || v === 'w_per_panel' || v === 'pct_rated') return v;
      } catch (_e) {}
      return 'kw';
    }

    _setPvStringMetricPref(mode) {
      const clean = (mode === 'w_per_panel' || mode === 'pct_rated') ? mode : 'kw';
      this._pvStringMetric = clean;
      try { window.localStorage.setItem('gridiq_pv_str_metric', clean); } catch (_e) {}
    }

    _getPvStringWatchedIds() {
      const cfgs = (this._wsMeta && Array.isArray(this._wsMeta.pv_string_configs)) ? this._wsMeta.pv_string_configs : [];
      const ids = [];
      for (const s of cfgs) {
        if (s && s.power_entity) ids.push(s.power_entity);
        if (s && s.daily_entity) ids.push(s.daily_entity);
      }
      return ids;
    }

    _getPvStringsLive() {
      const cfgs = (this._wsMeta && Array.isArray(this._wsMeta.pv_string_configs)) ? this._wsMeta.pv_string_configs : [];
      const wsSnap = (this._solarDampData && this._solarDampData.pv_strings)
        || (this._wsMeta && this._wsMeta.pv_strings)
        || null;
      const wsMap = {};
      if (wsSnap && Array.isArray(wsSnap.strings)) {
        for (const r of wsSnap.strings) {
          if (r && r.power_entity) wsMap[r.power_entity] = r;
        }
      }
      if (!cfgs.length) {
        return { count: 0, totalKw: 0, totalDailyKwh: 0, hasPanels: false, hasRatedWp: false, strings: [] };
      }

      const readKw = (eid) => {
        const st = this._hass && this._hass.states && this._hass.states[eid];
        if (!st || st.state === 'unknown' || st.state === 'unavailable') return 0;
        const v = Number(st.state);
        if (!Number.isFinite(v) || v < 0) return 0;
        const u = String((st.attributes && st.attributes.unit_of_measurement) || 'W').trim().toLowerCase();
        const kw = u === 'kw' ? v : (v / 1000);
        return kw > 60 ? 0 : kw;
      };
      const readKwh = (eid) => {
        if (!eid) return null;
        const st = this._hass && this._hass.states && this._hass.states[eid];
        if (!st || st.state === 'unknown' || st.state === 'unavailable') return null;
        const v = Number(st.state);
        if (!Number.isFinite(v) || v < 0) return null;
        const u = String((st.attributes && st.attributes.unit_of_measurement) || 'kWh').trim().toLowerCase();
        if (u === 'wh') return v / 1000;
        if (u === 'mwh') return v * 1000;
        return v;
      };

      const rows = [];
      let totalKw = 0;
      let totalDaily = 0;
      for (const s of cfgs) {
        if (!s || !s.power_entity) continue;
        const kw = readKw(s.power_entity);
        const w = kw * 1000;
        const dailyFromSt = readKwh(s.daily_entity);
        const fb = wsMap[s.power_entity];
        const dailyKwh = dailyFromSt !== null ? dailyFromSt : Number((fb && fb.daily_kwh) || 0);
        const panels = Math.max(0, Number(s.panels || 0));
        const panelWp = Math.max(0, Number(s.panel_wp || 0));
        const ratedKw = (panels > 0 && panelWp > 0) ? (panels * panelWp) / 1000 : 0;
        const wPerPanel = panels > 0 ? (w / panels) : null;
        const pctRated = (panels > 0 && panelWp > 0) ? Math.min(130, (w / (panels * panelWp)) * 100) : null;
        totalKw += kw;
        totalDaily += dailyKwh;
        rows.push({
          id: s.id || s.power_entity,
          powerEntity: s.power_entity,
          name: String(s.name || 'String'),
          panels,
          panelWp,
          ratedKw,
          kw,
          w,
          dailyKwh,
          wPerPanel,
          pctRated,
          doctor: (fb && fb.doctor) || null,
        });
      }
      for (const r of rows) {
        r.sharePct = totalKw > 0.01 ? (r.kw / totalKw) * 100 : 0;
      }
      return {
        count: rows.length,
        totalKw,
        totalDailyKwh: totalDaily,
        hasPanels: rows.some((r) => r.panels > 0),
        hasRatedWp: rows.some((r) => r.panels > 0 && r.panelWp > 0),
        doctorSummary: (wsSnap && wsSnap.string_doctor) || null,
        strings: rows,
      };
    }

    _resolvePvStringDisplayMode(info) {
      let m = this._pvStringMetric || 'kw';
      if (m === 'pct_rated' && !info.hasRatedWp) m = info.hasPanels ? 'w_per_panel' : 'kw';
      if (m === 'w_per_panel' && !info.hasPanels) m = 'kw';
      return m;
    }

    _formatPvStringPrimaryVal(r, mode) {
      if (mode === 'w_per_panel' && r.wPerPanel !== null) return `${Math.round(r.wPerPanel)} W/p`;
      if (mode === 'pct_rated' && r.pctRated !== null) return `${r.pctRated.toFixed(0)}%`;
      return r.kw >= 1 ? `${r.kw.toFixed(2)} kW` : `${Math.round(r.w)} W`;
    }

    _renderBoxedPvStringsChipsHtml() {
      const info = this._getPvStringsLive();
      if (!info.count) return '';
      const mode = this._resolvePvStringDisplayMode(info);
      return info.strings.map((r) => {
        const valTxt = this._formatPvStringPrimaryVal(r, mode);
        const pInfo = r.panels > 0 ? ` · ${r.panels}p${r.panelWp > 0 ? `×${r.panelWp}W` : ''}` : '';
        const wppTip = r.wPerPanel !== null ? ` · ${Math.round(r.wPerPanel)} W/panel` : '';
        const pctTip = r.pctRated !== null ? ` · ${r.pctRated.toFixed(0)}% rated` : '';
        const doc = r.doctor || null;
        const dCls = doc && doc.status === 'fault' ? ' fault' : (doc && doc.status === 'warning' ? ' warn' : '');
        const dPre = doc && doc.status === 'fault' ? '⚠ ' : '';
        const dTip = doc && doc.detail ? ` · ${doc.detail}` : '';
        const tip = `${r.name}${pInfo}: ${r.kw.toFixed(2)} kW${wppTip}${pctTip} · Today ${r.dailyKwh.toFixed(2)} kWh${dTip}`;
        return `<span class="gvis-str-chip${dCls}" title="${this._escHtml(tip)}"><span>${dPre}${this._escHtml(r.name)}</span><strong>${this._escHtml(valTxt)}</strong></span>`;
      }).join('');
    }

    _renderSolarStringsComparisonBody() {
      const info = this._getPvStringsLive();
      if (!info.count) return '';
      const mode = this._resolvePvStringDisplayMode(info);
      const maxPanelWp = Math.max(0, ...info.strings.map((r) => Number(r.panelWp || 0))) || 400;
      const showTicks = mode === 'pct_rated' || mode === 'w_per_panel';
      const ticksHtml = showTicks
        ? '<span class="pvs-bar-tick" style="left:25%"></span><span class="pvs-bar-tick" style="left:50%"></span><span class="pvs-bar-tick" style="left:75%"></span>'
        : '';
      const scaleNote = mode === 'pct_rated'
        ? 'Bar scale: 0% → 100% of each string’s rated peak (ticks at 25 / 50 / 75%)'
        : (mode === 'w_per_panel'
            ? `Bar scale: 0 → ${maxPanelWp} W per panel (ticks at 25 / 50 / 75%)`
            : 'Bar scale: % share of live total PV across strings');

      const pillsHtml = (info.hasPanels || info.hasRatedWp)
        ? `
          <div class="pvs-pills" style="margin-bottom:8px;">
            <button type="button" class="pvs-pill ${mode === 'kw' ? 'active' : ''}" data-pv-str-metric="kw">Total (kW)</button>
            ${info.hasPanels ? `<button type="button" class="pvs-pill ${mode === 'w_per_panel' ? 'active' : ''}" data-pv-str-metric="w_per_panel">Per Panel (W/p)</button>` : ''}
            ${info.hasRatedWp ? `<button type="button" class="pvs-pill ${mode === 'pct_rated' ? 'active' : ''}" data-pv-str-metric="pct_rated">% Rated</button>` : ''}
          </div>`
        : '';

      const rowsHtml = info.strings.map((r) => {
        let rawPct = 0;
        if (mode === 'pct_rated' && r.pctRated !== null) {
          rawPct = r.pctRated;
        } else if (mode === 'w_per_panel' && r.wPerPanel !== null) {
          rawPct = (r.wPerPanel / Math.max(50, maxPanelWp)) * 100;
        } else {
          rawPct = r.sharePct;
        }
        const barPct = Math.max(r.kw > 0.005 ? 2 : 0, Math.min(100, rawPct));
        const panelBadge = r.panels > 0
          ? (r.panelWp > 0 ? `${r.panels}×${r.panelWp}W (${r.ratedKw.toFixed(2)} kWp)` : `${r.panels} panels`)
          : 'No panel count';
        const pri = this._formatPvStringPrimaryVal(r, mode);
        const altParts = [];
        if (mode !== 'kw') altParts.push(`${r.kw.toFixed(2)} kW`);
        if (mode !== 'w_per_panel' && r.wPerPanel !== null) altParts.push(`${Math.round(r.wPerPanel)} W/p`);
        if (mode !== 'pct_rated' && r.pctRated !== null) altParts.push(`${r.pctRated.toFixed(0)}%`);
        altParts.push(`${r.sharePct.toFixed(0)}% share`);
        altParts.push(`Today ${r.dailyKwh.toFixed(2)} kWh`);
        const doc = r.doctor || null;
        const docCls = doc ? String(doc.status || 'learning') : '';
        const docPill = doc ? `<span class="pvs-doc-pill ${this._escHtml(docCls)}" title="${this._escHtml(doc.detail || '')}">${this._escHtml(doc.badge || '')}</span>` : '';
        const fillCls = doc && doc.status === 'fault' ? ' fault' : (doc && doc.status === 'warning' ? ' warn' : '');
        return `
          <div>
            <div class="pvs-row-top">
              <div><span class="pvs-name">${this._escHtml(r.name)}</span>${docPill} <span class="pvs-meta">· ${this._escHtml(panelBadge)}</span></div>
              <div><span class="pvs-val">${this._escHtml(pri)}</span> <span class="pvs-meta">· ${this._escHtml(altParts.join(' · '))}</span></div>
            </div>
            <div class="pvs-bar-bg">${ticksHtml}<div class="pvs-bar-fill${fillCls}" style="width:${barPct.toFixed(1)}%"></div></div>
          </div>
        `;
      }).join('');

      return `
        ${pillsHtml}
        <div class="pvs-scale-note">${this._escHtml(scaleNote)}</div>
        <div class="pvs-rows">${rowsHtml}</div>
      `;
    }

    _renderSolarTab() {
      const { factors, deltas } = this._getDampingTelemetry();
      const sfMeta = this._getSolarForecastMeta();
      const provLbl = sfMeta.shortLabel;
      const dampingStatus = this._str('solar_damping_status', 'Ready');
      const completedDays = this._attr('solar_damping_status', 'completed_days', null);
      const lastUpdated = this._attr('solar_damping_status', 'last_updated', null);
      const dampingWriteOn = sfMeta.supportsDampWrite && this._isOn('damping_write_enable');
      const dampHist = this._num('damping_history', 10);
      const dampScale = this._num('damping_delta_scale', 0.33);
      const solarEst = this._getSolarEstimateSelectMeta();
      const pollKey = (this._wsMeta && this._wsMeta.solcast_poll_interval) || 'disabled';
      const pollLabel = SOLCAST_POLL_LABELS[pollKey] || pollKey;
      const pvDaily = this._getPvDailyKwh();
      const forecastToday = sfMeta.isSolcast
        ? this._num('solcast_today', 0)
        : Number(sfMeta.todayKwh || 0);
      const minFactor = Math.min(...factors);
      const minFactorHr = factors.indexOf(minFactor);
      const tuneBtnLabel = sfMeta.isSolcast ? 'Tune Solcast' : 'Tune Solar Damping';

      const pillHtml = sfMeta.supportsDampWrite
        ? `<div class="status-pill ${dampingWriteOn ? 'pill-cyan' : 'pill-amber'}"><span class="pill-pulse"></span>${dampingWriteOn ? 'Solcast Sync ON' : 'Local Only'}</div>`
        : `<div class="status-pill pill-cyan"><span class="pill-pulse"></span>Local Damping</div>`;

      const footerLeft = sfMeta.supportsManualPoll
        ? `<span>Forecast Poll: <strong>${this._escHtml(pollLabel)}</strong></span>`
        : `<span>Provider: <strong>${this._escHtml(provLbl)} (Auto)</strong></span>`;

      const estimateControlHtml = sfMeta.supportsBands
        ? `
              <div class="ctrl-box no-mb" data-tip="Selects which ${this._escHtml(provLbl)} confidence band (Auto spread-aware P50→P10 blend, P10 conservative, P50 expected, or P90 optimistic) feeds the 48h Plan simulator, overnight target, and dynamic runway floor.">
                <label class="ctrl-label">Solar Forecast Estimate</label>
                <select class="ctrl-select" data-select="solar_forecast_estimate">${solarEst.options.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === solarEst.current ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select>
              </div>`
        : `
              <div class="ctrl-box no-mb" style="opacity:0.92;">
                <div class="ctrl-title" style="font-size:12px;">Single Expected Forecast (P50)</div>
                <div class="ctrl-sub" style="margin-top:3px;line-height:1.4;">${this._escHtml(provLbl)} does not provide P10/P90 uncertainty bands. Local 24h shading damping stays active, and Clear-Day PV Drop alerts use a stricter ≥55% threshold.</div>
              </div>`;

      const apiWriteToggleHtml = sfMeta.supportsDampWrite
        ? `
              <div class="toggle-card ${dampingWriteOn ? 'on-green' : ''}" data-toggle="damping_write_enable" data-tip="When enabled, GridIQ pushes the 24 hourly factors back into solcast_solar.set_dampening at 00:01.">
                <div><div class="ctrl-title">Push Shading Factors to Solcast</div><div class="ctrl-sub">${dampingWriteOn ? 'Pushing hourly weights to Solcast' : 'Read-only (local damping inside GridIQ)'}</div></div>
                <div class="switch ${dampingWriteOn ? 'checked' : ''}"></div>
              </div>`
        : '';

      const ss = this._solarSections || { strings: true, outlook: true, controls: false };
      const wrapSolAcc = (key, title, summary, isOpen, bodyHtml, pillCls = '') => `
        <div class="ctrl-acc ${isOpen ? 'open' : ''}" style="margin-bottom:10px;">
          <button type="button" class="ctrl-acc-head" data-sol-sec="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">${title}</span>
              <span class="ctrl-acc-summary ${pillCls}">${this._escHtml(summary)}</span>
            </div>
            <span class="ctrl-acc-chev">${isOpen ? '▴' : '▾'}</span>
          </button>
          ${isOpen ? `<div class="ctrl-acc-body">${bodyHtml}</div>` : ''}
        </div>
      `;
      const pvInfo = this._getPvStringsLive();
      const dsSol = pvInfo.doctorSummary || {};
      const strFaultN = Number(dsSol.fault_count || 0);
      const strSumPrefix = strFaultN > 0 ? `⚠ ${strFaultN} Fault${strFaultN > 1 ? 's' : ''} · ` : '';
      const strPillCls = strFaultN > 0 ? 'warn' : (pvInfo.totalKw > 0.05 ? 'ok' : '');
      const stringsAccHtml = pvInfo.count
        ? wrapSolAcc(
            'strings',
            'PV String Comparison',
            `${strSumPrefix}${pvInfo.totalKw.toFixed(2)} kW · ${pvInfo.totalDailyKwh.toFixed(1)} kWh today`,
            Boolean(ss.strings),
            this._renderSolarStringsComparisonBody(),
            strPillCls
          )
        : '';
      const hasSolarFc = this._isSolcastEnabled();
      const outlookAccHtml = hasSolarFc
        ? wrapSolAcc(
            'outlook',
            `${this._escHtml(provLbl)} 7-Day Solar Outlook`,
            `Today ${pvDaily.toFixed(1)} / ${forecastToday.toFixed(1)} kWh`,
            Boolean(ss.outlook),
            this._buildSolcastOutlookSvg(),
            ''
          )
        : '';
      const controlsBody = `
        <div class="solar-controls-stack">
          ${estimateControlHtml}
          ${apiWriteToggleHtml}
          <button class="act-btn" data-btn-key="btn_tune_solcast" data-svc="gridiq.tune_solcast" data-label="${this._escHtml(tuneBtnLabel)}" data-tip="Recalculates 24-hour local shading damping factors and backfills 3D Sky Map cells from completed PV history immediately.">
            <span class="act-icon" style="color:#FFC107"><svg viewBox="0 0 24 24"><path d="M12 7a5 5 0 1 0 5 5 5 5 0 0 0-5-5zm0-5h-1v3h2V2zm0 17h-1v3h2v-3zM2 11v2h3v-2zm17 0v2h3v-2zM4.22 5.64l1.42-1.42 2.12 2.12-1.42 1.42zm12.02 12.02l1.42-1.42 2.12 2.12-1.42 1.42zM18.36 4.22l1.42 1.42-2.12 2.12-1.42-1.42zM6.34 16.24l1.42 1.42-2.12 2.12-1.42-1.42z"/></svg></span>
            <span class="act-lbl">${this._escHtml(tuneBtnLabel)}</span>
          </button>
          <div class="ctrl-acc ${this._solarAdvOpen ? 'open' : ''}" style="margin-top:2px;">
            <button type="button" class="ctrl-acc-head" data-sd-adv-toggle aria-expanded="${this._solarAdvOpen ? 'true' : 'false'}">
              <div class="ctrl-acc-left">
                <span class="ctrl-acc-title">Advanced Damping Tuning</span>
                <span class="ctrl-acc-summary">${dampHist.toFixed(0)}d · ${dampScale.toFixed(2)} scale</span>
              </div>
              <span class="ctrl-acc-chev">${this._solarAdvOpen ? '▴' : '▾'}</span>
            </button>
            ${this._solarAdvOpen ? `
              <div class="ctrl-acc-body">
                <div class="solar-controls-stack">
                  <div class="ctrl-box" data-tip="Rolling window of completed days used to calculate the 24 hourly shading damping factors (default 10d)."><div class="slider-top"><span class="ctrl-label">Damping History (Days)</span><span class="slider-val blue" data-fmt="days">${dampHist.toFixed(0)} d</span></div><input type="range" min="1" max="30" step="1" value="${dampHist}" data-slider="damping_history" /></div>
                  <div class="ctrl-box no-mb" data-tip="Learning rate / smoothing step applied to hourly shading damping factors each night (default 0.33)."><div class="slider-top"><span class="ctrl-label">Damping Step Speed</span><span class="slider-val teal" data-fmt="eff2">${dampScale.toFixed(2)}</span></div><input type="range" min="0" max="1" step="0.01" value="${dampScale}" data-slider="damping_delta_scale" /></div>
                </div>
              </div>
            ` : ''}
          </div>
          ${lastUpdated ? `<div class="diag-strip"><span>Last Tuned: <strong>${this._escHtml(lastUpdated)}</strong> · 3D Sky Map &amp; Shading live under <strong>Learning</strong></span></div>` : ''}
        </div>
      `;
      const controlsAccHtml = hasSolarFc
        ? wrapSolAcc(
            'controls',
            `${this._escHtml(provLbl)} Forecast &amp; Damping Controls`,
            `${solarEst.current || 'Auto'} · ${dampingStatus}`,
            Boolean(ss.controls),
            controlsBody,
            ''
          )
        : '';

      return `
        ${hasSolarFc ? `
          <div class="stats-grid" style="margin-bottom:10px;">
            <div class="stat-tile"><div class="stat-label">TODAY SOLAR VS FORECAST</div><div class="stat-val amber">${pvDaily.toFixed(1)} kWh</div><div class="stat-sub">${this._escHtml(provLbl)} Today: <strong>${forecastToday.toFixed(1)} kWh</strong></div></div>
            <div class="stat-tile"><div class="stat-label">PEAK SHADING FACTOR</div><div class="stat-val cyan">${minFactor.toFixed(3)}</div><div class="stat-sub">${minFactor < 0.995 ? `Lowest at ${String(minFactorHr).padStart(2, '0')}:00` : 'No hourly attenuation'} · <span style="cursor:pointer;text-decoration:underline;" data-nav="learning">3D Sky Map →</span></div></div>
          </div>
        ` : ''}
        ${stringsAccHtml}
        ${outlookAccHtml}
        ${controlsAccHtml}
      `;
    }

    _formatShimmerStyleAttr(shim) {
      if (!shim || !shim.active || !shim.vars) return '';
      return ` style="--shim-base:${shim.vars.base};--shim-glow:${shim.vars.glow};--shim-bright:${shim.vars.bright};--shim-tint:${shim.vars.tint};"`;
    }




    _getSavingsLedgerState() {
      if (this._ledgerData && typeof this._ledgerData === 'object') return this._ledgerData;
      if (this._wsMeta && this._wsMeta.savings_ledger && typeof this._wsMeta.savings_ledger === 'object') {
        return this._wsMeta.savings_ledger;
      }
      return {
        total_days_logged: 0,
        live_days_30d: 0,
        shadow_days_30d: 0,
        avg_score_30d: null,
        avg_grade_30d: null,
        avg_regret_30d_gbp: 0,
        total_savings_vs_standard_tariff_30d_gbp: 0,
        gridiq_gain_vs_basic_timer_30d_gbp: 0,
        total_savings_vs_standard_tariff_all_gbp: 0,
        standard_tariff_benchmark: null,
        total_savings_vs_no_battery_30d_gbp: 0,
        gridiq_gain_vs_self_use_30d_gbp: 0,
        shadow_potential_30d_gbp: 0,
        yesterday: null,
        tariff_watchdog: {},
        days: [],
      };
    }

    async _fetchSavingsLedger(force = false) {
      if (!this._hass || !this._nativeMode || this._ledgerFetching) return;
      if (!force && this._ledgerData) return;
      this._ledgerFetching = true;
      try {
        const msg = { type: 'gridiq/get_savings_ledger' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._ledgerData = res;
          if (this._wsMeta) this._wsMeta.savings_ledger = res;
          this._lastWatchedSig = '';
          this._render();
        }
      } catch (e) {
        console.warn('[GridIQ] get_savings_ledger failed:', e);
      } finally {
        this._ledgerFetching = false;
      }
    }

    _gradeClass(grade, mode) {
      if (mode === 'shadow') return 'lg-grade-sh';
      if (grade === 'A+' || grade === 'A') return 'lg-grade-a';
      if (grade === 'B') return 'lg-grade-b';
      if (grade === 'C') return 'lg-grade-c';
      return 'lg-grade-d';
    }

    _buildLedgerScoreChartSvg(days) {
      if (!Array.isArray(days) || !days.length) return '';
      const W = 540;
      const H = 138;
      const padL = 34;
      const padR = 10;
      const padT = 14;
      const padB = 26;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const n = days.length;
      const slotW = plotW / Math.max(1, n);
      const barW = Math.max(5, Math.min(18, slotW * 0.72));

      const gridLines = [0, 50, 85, 100].map((pct) => {
        const y = padT + plotH * (1 - pct / 100);
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${pct === 85 ? 'rgba(105,240,174,0.28)' : 'rgba(255,255,255,0.08)'}" stroke-dasharray="${pct === 85 ? '3,3' : '0'}"/><text x="${padL - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end" font-size="9" fill="rgba(255,255,255,0.52)">${pct}%</text>`;
      }).join('');

      const bars = days.map((d, idx) => {
        const isSh = d.operating_mode === 'shadow';
        const val = isSh ? 100 : Math.max(4, Math.min(100, Number(d.score_pct || 0)));
        const h = (val / 100) * plotH;
        const x = padL + idx * slotW + (slotW - barW) / 2;
        const y = padT + plotH - h;
        const fill = isSh
          ? 'rgba(179,136,255,0.65)'
          : (val >= 85 ? '#69f0ae' : (val >= 72 ? '#4dd0e1' : (val >= 55 ? '#ffd54f' : '#ff8a80')));
        const lblDate = String(d.date || '').slice(5);
        const showTick = n <= 10 || idx === 0 || idx === n - 1 || idx % Math.ceil(n / 7) === 0;
        const tip = isSh
          ? `${d.date} · Shadow Mode · Potential +£${Number(d.shadow_potential_gbp || 0).toFixed(2)}`
          : `${d.date} · ${Number(d.score_pct || 0).toFixed(0)}% (${d.grade}) · £${Number(d.regret_gbp || 0).toFixed(2)} from Best Possible · ${d.reason_label || ''}`;
        return `<g><rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="2.5" fill="${fill}"><title>${this._escHtml(tip)}</title></rect>${showTick ? `<text x="${(x + barW / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="8.5" fill="rgba(255,255,255,0.55)">${this._escHtml(lblDate)}</text>` : ''}</g>`;
      }).join('');

      return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;margin-top:8px;">${gridLines}${bars}</svg>`;
    }

    _fmtSignedGbp(v) {
      const n = Number(v || 0);
      if (!Number.isFinite(n) || Math.abs(n) < 0.005) return '+£0.00';
      return n < 0 ? `-£${Math.abs(n).toFixed(2)}` : `+£${n.toFixed(2)}`;
    }

    async _deleteLedgerEntry(dateStr) {
      if (!this._hass || !this._nativeMode || !dateStr) return;
      try {
        const msg = { type: 'gridiq/delete_ledger_entry', date: String(dateStr) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._ledgerData = res;
          if (this._wsMeta) this._wsMeta.savings_ledger = res;
          this._lastWatchedSig = '';
          this._render();
        }
      } catch (_e) {}
    }

    _buildLedgerCumulativeChartSvg(days, period) {
      const liveDays = (Array.isArray(days) ? days : []).filter((d) => d && d.operating_mode !== 'shadow' && d.operating_mode !== 'partial');
      const sliceMap = { '7d': 7, '30d': 30, '1y': 365, all: liveDays.length || 9999 };
      const limit = sliceMap[period] || 30;
      const subset = liveDays.slice(-limit);
      if (subset.length < 2) {
        return `<div class="empty-row" style="padding:14px 6px;">Collect at least 2 completed live days to plot cumulative GridIQ savings.</div>`;
      }
      let running = 0;
      const pts = subset.map((d) => {
        const delta = Number(d.gridiq_gain_vs_basic_timer_gbp ?? d.gridiq_gain_vs_self_use_gbp ?? 0);
        running += delta;
        return { date: String(d.date || ''), val: running, delta };
      });
      const vals = pts.map((p) => p.val);
      const minV = Math.min(0, ...vals);
      const maxV = Math.max(1, ...vals);
      const padSpan = Math.max(1, (maxV - minV) * 0.12);
      const yMin = Math.floor((minV < 0 ? minV - padSpan : 0) * 2) / 2;
      const yMax = Math.ceil((maxV + padSpan) * 2) / 2;
      const span = Math.max(0.5, yMax - yMin);

      const W = 520, H = 156, padL = 44, padR = 14, padT = 14, padB = 24;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const xOf = (i) => padL + (i / Math.max(1, pts.length - 1)) * plotW;
      const yOf = (v) => padT + (1 - (v - yMin) / span) * plotH;
      const yZero = yOf(0);

      const polyCoords = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.val).toFixed(1)}`).join(' ');
      const areaCoords = `${xOf(0).toFixed(1)},${yZero.toFixed(1)} ${polyCoords} ${xOf(pts.length - 1).toFixed(1)},${yZero.toFixed(1)}`;
      const yTicks = [yMin, yMin + span / 2, yMax].map((v) => {
        const y = yOf(v).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--giq-bdr-1)" stroke-dasharray="3 3" /><text x="${padL - 6}" y="${(Number(y) + 3.5).toFixed(1)}" text-anchor="end" fill="var(--giq-text-lo)" font-size="10">${this._fmtGbp(v)}</text>`;
      }).join('');

      const fmtShortDate = (iso) => {
        if (!iso || iso.length < 10) return iso;
        const mNames = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
        const mIdx = Math.max(0, Math.min(11, parseInt(iso.slice(5, 7), 10) - 1));
        return `${parseInt(iso.slice(8, 10), 10)} ${mNames[mIdx]}`;
      };
      const midIdx = Math.floor((pts.length - 1) / 2);
      const lastPt = pts[pts.length - 1];
      const deltaTotal = lastPt.val;

      return `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
          <defs>
            <linearGradient id="lgCumFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#14b8a6" stop-opacity="0.28" />
              <stop offset="100%" stop-color="#14b8a6" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          ${yTicks}
          <line x1="${padL}" y1="${yZero.toFixed(1)}" x2="${W - padR}" y2="${yZero.toFixed(1)}" stroke="var(--giq-bdr-2)" stroke-width="1" />
          <polygon points="${areaCoords}" fill="url(#lgCumFill)" />
          <polyline points="${polyCoords}" fill="none" stroke="#14b8a6" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
          <circle cx="${xOf(pts.length - 1).toFixed(1)}" cy="${yOf(lastPt.val).toFixed(1)}" r="3.6" fill="#2dd4bf" stroke="#0f172a" stroke-width="1.2" />
          <text x="${padL}" y="${H - 5}" fill="var(--giq-text-lo)" font-size="10" text-anchor="start">${this._escHtml(fmtShortDate(pts[0].date))}</text>
          <text x="${xOf(midIdx).toFixed(1)}" y="${H - 5}" fill="var(--giq-text-lo)" font-size="10" text-anchor="middle">${this._escHtml(fmtShortDate(pts[midIdx].date))}</text>
          <text x="${W - padR}" y="${H - 5}" fill="var(--giq-text-lo)" font-size="10" text-anchor="end">${this._escHtml(fmtShortDate(lastPt.date))}</text>
        </svg>
        <div class="lg-bar-note">Recorded change: <strong>${this._fmtSignedGbp(deltaTotal)}</strong> · ${this._escHtml(fmtShortDate(pts[0].date))} – ${this._escHtml(fmtShortDate(lastPt.date))} · ${subset.length} live day${subset.length === 1 ? '' : 's'}</div>
      `;
    }

    _renderSavingsLedgerBody() {
      const lg = this._getSavingsLedgerState();
      const days = Array.isArray(lg.days) ? lg.days : [];
      const yday = lg.yesterday;
      const wd = lg.tariff_watchdog || {};

      if (!days.length) {
        return `
          <div class="diag-strip" style="margin-top:0;border-top:none;padding-top:0;">
            <span>GridIQ automatically scores every completed day at <strong>00:01</strong> against three fair comparison benchmarks: <strong>Standard Variable Tariff (No Solar/No Battery)</strong>, <strong>Basic Off-Peak Timer</strong>, and the <strong>Best Possible Score</strong>.</span>
          </div>
          <div style="margin-top:8px;">
            <button type="button" class="wi-apply-btn" data-ledger-refresh>↻ Refresh Ledger</button>
          </div>
        `;
      }

      const liveAll = days.filter((r) => r && r.operating_mode !== 'shadow' && r.operating_mode !== 'partial');
      const liveDaysCount = Number(lg.live_days_all ?? liveAll.length);
      const firstDate = lg.first_date || (days[0] && days[0].date) || '';
      const lastDate = lg.last_date || (days[days.length - 1] && days[days.length - 1].date) || '';

      const stdBench = lg.standard_tariff_benchmark || {};
      const benchShort = stdBench.unit_rate_p != null
        ? `${stdBench.label || 'SVT'} ${Number(stdBench.unit_rate_p).toFixed(1)}p`
        : 'Regional SVT';

      const timerAllVal = Number(lg.gridiq_gain_vs_basic_timer_all_gbp ?? lg.gridiq_gain_vs_self_use_all_gbp ?? 0);
      const timer30Val = Number(lg.gridiq_gain_vs_basic_timer_30d_gbp ?? lg.gridiq_gain_vs_self_use_30d_gbp ?? 0);
      const timer7Val = Number(
        lg.gridiq_gain_vs_basic_timer_7d_gbp ??
        liveAll.slice(-7).reduce((s, r) => s + Number(r.gridiq_gain_vs_basic_timer_gbp ?? r.gridiq_gain_vs_self_use_gbp ?? 0), 0)
      );
      const timer365Val = Number(
        lg.gridiq_gain_vs_basic_timer_365d_gbp ??
        liveAll.slice(-365).reduce((s, r) => s + Number(r.gridiq_gain_vs_basic_timer_gbp ?? r.gridiq_gain_vs_self_use_gbp ?? 0), 0)
      );
      const std30Val = Number(lg.total_savings_vs_standard_tariff_30d_gbp ?? lg.total_savings_vs_no_battery_30d_gbp ?? 0);
      const stdAllVal = Number(lg.total_savings_vs_standard_tariff_all_gbp ?? lg.total_savings_vs_no_battery_all_gbp ?? 0);
      const actualAllCost = Number(
        lg.total_actual_cost_all_gbp ??
        liveAll.reduce((s, r) => s + Number(r.actual_net_gbp || 0), 0)
      );
      const avgDailySaving = liveDaysCount > 0 ? (timerAllVal / liveDaysCount) : 0;

      const yIsSh = yday && yday.operating_mode === 'shadow';
      const yIsPartial = yday && yday.operating_mode === 'partial';
      const yGainCash = yday
        ? (yIsSh ? Number(yday.shadow_potential_gbp || 0) : Number(yday.gridiq_gain_vs_basic_timer_gbp ?? yday.gridiq_gain_vs_self_use_gbp ?? 0))
        : 0;
      const ySocAdj = yday ? Number(yday.soc_adj_gbp || 0) : 0;
      const yGainAdj = yGainCash + (yIsSh ? 0 : ySocAdj);
      const yActualCost = yday ? Number(yday.actual_net_gbp || 0) : 0;
      const yActualAdj = yday ? Number(yday.actual_adj_net_gbp ?? yActualCost) : 0;
      const ySvtCost = yday ? Number(yday.standard_tariff_net_gbp ?? (yActualCost + Number(yday.savings_vs_standard_tariff_gbp ?? yday.savings_vs_no_battery_gbp ?? 0))) : 0;
      const yTimerCost = yday ? Number(yday.basic_timer_net_gbp ?? (yActualCost + Number(yday.gridiq_gain_vs_basic_timer_gbp ?? yday.gridiq_gain_vs_self_use_gbp ?? 0))) : 0;

      const maxBarVal = Math.max(0.01, Math.abs(ySvtCost), Math.abs(yTimerCost), Math.abs(yActualCost));
      const barPct = (v) => `${Math.max(4, Math.min(100, (Math.abs(v) / maxBarVal) * 100)).toFixed(1)}%`;

      const yScoreBadge = yday
        ? (yIsPartial
          ? `<span class="lg-grade-badge lg-grade-sh">Partial</span>`
          : (yIsSh
            ? `<span class="lg-grade-badge lg-grade-sh">Shadow</span>`
            : `<span class="lg-grade-badge ${this._gradeClass(yday.grade, yday.operating_mode)}">${Number(yday.score_pct || 0).toFixed(0)}% ${this._escHtml(yday.grade || '')}</span>`))
        : '';

      const avg30Txt = lg.avg_score_30d != null
        ? `${Number(lg.avg_score_30d).toFixed(0)}% (${lg.avg_grade_30d || ''}) · ${this._fmtGbp(lg.avg_regret_30d_gbp || 0)}/d gap`
        : `${lg.shadow_days_30d || 0} Shadow day${lg.shadow_days_30d === 1 ? '' : 's'}`;

      const period = this._ledgerPeriod || '30d';
      const view = this._ledgerView || 'chart';
      const legacyTimerDays = Number(lg.basic_timer_legacy_days_30d ?? days.filter((r) => r.operating_mode !== 'shadow' && r.operating_mode !== 'partial' && r.basic_timer_legacy_fallback).length);
      const anyLegacyTimerVisible = days.some((r) => r.operating_mode !== 'partial' && r.basic_timer_legacy_fallback);

      const rankings = Array.isArray(wd.rankings) ? wd.rankings : [];
      const wdHtml = rankings.length > 1
        ? `
          <div class="lg-watchdog-banner ${wd.consider_switching ? 'switch-alert' : ''}">
            <strong>${wd.consider_switching ? '💡 30-Day Tariff Switch Opportunity:' : '🔍 30-Day Verified Tariff Watchdog:'}</strong>
            ${wd.consider_switching
              ? `<strong>${this._escHtml(wd.best_pairing_label)}</strong> beat your active tariff by <strong>~${this._fmtGbp(wd.switch_monthly_savings_gbp || 0)}/mo</strong> over ${lg.live_days_30d} verified live days.`
              : `Comparing real metered usage across ${rankings.length} tariffs (${lg.live_days_30d}/${wd.min_days_required || 14} live days needed for switch alerts).`}
            <div style="margin-top:5px;display:flex;gap:10px;flex-wrap:wrap;font-size:11px;opacity:0.9;">
              ${rankings.slice(0, 4).map((r, i) => `<span>${i === 0 ? '🏆 ' : ''}${this._escHtml(r.label)}: <strong>${this._fmtGbp(r.net_gbp)}</strong></span>`).join('')}
            </div>
          </div>
        `
        : '';

      const rowsHtml = [...days].reverse().slice(0, 30).map((d) => {
        const isSh = d.operating_mode === 'shadow';
        const isPartial = d.operating_mode === 'partial';
        const scoreCell = isPartial
          ? '<span class="lg-grade-badge lg-grade-sh">Partial</span>'
          : (isSh
            ? `<span class="lg-grade-badge lg-grade-sh">Shadow</span> +${this._fmtGbp(d.shadow_potential_gbp || 0)}`
            : `<strong>${Number(d.score_pct || 0).toFixed(0)}%</strong><span class="lg-grade-badge ${this._gradeClass(d.grade, d.operating_mode)}">${this._escHtml(d.grade || '')}</span>`);
        const socAdj = Number(d.soc_adj_gbp || 0);
        const actTip = Math.abs(socAdj) >= 0.05
          ? `Raw cash: ${this._fmtGbp(d.actual_net_gbp)} | SoC-adjusted: ${this._fmtGbp(d.actual_adj_net_gbp)} (${d.start_soc_pct ?? '?'}% → ${d.end_soc_pct ?? '?'}%)`
          : `Cash net bill: ${this._fmtGbp(d.actual_net_gbp)}`;
        const stdSavVal = Number(d.savings_vs_standard_tariff_gbp ?? d.savings_vs_no_battery_gbp ?? 0);
        const timerGainVal = Number(d.gridiq_gain_vs_basic_timer_gbp ?? d.gridiq_gain_vs_self_use_gbp ?? 0);
        const stdRateTxt = d.standard_tariff_rate_p != null ? `${Number(d.standard_tariff_rate_p).toFixed(1)}p` : 'SVT';
        const stdTip = d.standard_tariff_net_gbp != null
          ? `vs ${d.standard_tariff_label || 'Standard Variable'} (${stdRateTxt}, No Solar/No Battery): ${this._fmtGbp(d.standard_tariff_net_gbp)}`
          : 'vs Standard Variable Flat Tariff (No Solar/No Battery)';
        const isLegacyTimer = Boolean(!isPartial && d.basic_timer_legacy_fallback);
        const timerTip = d.basic_timer_legacy_fallback
          ? 'Pre-upgrade day (vs Solar Self-Use fallback; new rollovers compare vs Basic Off-Peak Timer)'
          : `vs Basic Off-Peak Timer (${d.basic_timer_net_gbp != null ? this._fmtGbp(d.basic_timer_net_gbp) : '—'}) · vs Solar Self-Use: ${this._fmtSignedGbp(d.gridiq_gain_vs_self_use_gbp || 0)}`;
        const timerCellTxt = isPartial
          ? '—'
          : `${this._fmtSignedGbp(timerGainVal)}${isLegacyTimer ? '<span style="color:var(--giq-amber-txt);font-weight:700;margin-left:1px;">*</span>' : ''}`;
        const actDisplayVal = (!isPartial && d.actual_adj_net_gbp != null) ? Number(d.actual_adj_net_gbp) : Number(d.actual_net_gbp || 0);
        const cashSubHtml = (!isPartial && Math.abs(socAdj) >= 0.05)
          ? `<div style="font-size:9.5px;color:var(--giq-text-lo);line-height:1.15;">cash ${this._fmtGbp(d.actual_net_gbp)}</div>`
          : '';
        const oracleTip = `Best Possible daily cost adjusted for battery charge level (apples-to-apples with Actual ${this._fmtGbp(actDisplayVal)})`;
        return `
          <tr>
            <td>${this._escHtml(d.date)}</td>
            <td title="${this._escHtml(actTip)}"><div>${this._fmtGbp(actDisplayVal)}</div>${cashSubHtml}</td>
            <td title="${this._escHtml(stdTip)}" style="color:${isPartial ? 'var(--giq-text-lo)' : (stdSavVal >= 0 ? 'var(--giq-cyan-txt)' : 'var(--giq-red-txt)')};font-weight:600;">${isPartial ? '—' : this._fmtSignedGbp(stdSavVal)}</td>
            <td title="${this._escHtml(timerTip)}" style="color:${isPartial ? 'var(--giq-text-lo)' : (timerGainVal >= 0 ? 'var(--giq-green-txt)' : 'var(--giq-red-txt)')};font-weight:600;">${timerCellTxt}</td>
            <td title="${this._escHtml(oracleTip)}">${isPartial ? '—' : this._fmtGbp(d.oracle_net_gbp)}</td>
            <td>${scoreCell}</td>
            <td>${this._escHtml(d.reason_label || '')}</td>
            <td style="text-align:right;"><button type="button" class="seg-btn" style="padding:2px 6px;font-size:10px;opacity:0.75;" data-ledger-del="${this._escHtml(d.date)}" title="Remove this day from ledger">✕</button></td>
          </tr>
        `;
      }).join('');

      const heroHeadlineVal = liveDaysCount > 0 ? timerAllVal : Number(lg.shadow_potential_30d_gbp || 0);
      const heroSubTxt = liveDaysCount > 0
        ? 'Extra savings vs basic battery scheduling (Basic Off-Peak Timer)'
        : 'Estimated Shadow Mode potential (ready when you Go Live)';

      return `
        <div class="lg-hero-box">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
            <div>
              <div class="lg-hero-lbl">Total GridIQ savings</div>
              <div class="lg-hero-val ${heroHeadlineVal < 0 ? 'neg' : ''}">${this._fmtSignedGbp(heroHeadlineVal)}</div>
              <div class="lg-hero-sub">${heroSubTxt}</div>
              <div class="lg-hero-meta">Tracking began ${this._escHtml(firstDate || '—')} · ${days.length} day${days.length === 1 ? '' : 's'} tracked (${liveDaysCount} live) · Updated ${this._escHtml(lastDate || '—')}</div>
            </div>
            <button type="button" class="seg-btn" data-ledger-refresh>↻ Refresh</button>
          </div>
        </div>

        <div class="lg-grid-2x3">
          <div class="lg-card" data-tip="Yesterday's extra savings delivered by GridIQ over a basic off-peak battery timer.">
            <div class="lg-card-lbl">Yesterday · ${yIsSh ? 'Shadow' : 'Real'}</div>
            <div class="lg-card-val ${yGainCash < 0 ? 'red' : 'green'}">${yIsPartial ? 'Partial' : this._fmtSignedGbp(yGainCash)}</div>
            <div class="lg-card-sub">${yIsSh ? 'Estimated vs read-only' : 'Matches total GridIQ savings'}</div>
          </div>
          <div class="lg-card" data-tip="Yesterday's GridIQ gain including end-of-day battery state-of-charge value adjustment.">
            <div class="lg-card-lbl">Yesterday · Adjusted</div>
            <div class="lg-card-val ${yGainAdj < 0 ? 'red' : ''}">${yIsPartial ? 'Partial' : this._fmtSignedGbp(yGainAdj)}</div>
            <div class="lg-card-sub">Includes battery SoC value</div>
          </div>
          <div class="lg-card" data-tip="Verified total system savings (Solar + Battery + Smart Tariff + GridIQ) vs a timing-invariant Standard Variable Flat Tariff.">
            <div class="lg-card-lbl">30D TOTAL (VS STANDARD TARIFF)</div>
            <div class="lg-card-val ${std30Val < 0 ? 'red' : 'cyan'}">${this._fmtSignedGbp(std30Val)}</div>
            <div class="lg-card-sub">All-time: <strong>${this._fmtSignedGbp(stdAllVal)}</strong> · vs ${this._escHtml(benchShort)}</div>
          </div>
          <div class="lg-card" data-tip="Cumulative net metered energy cost recorded by GridIQ across all completed live days.">
            <div class="lg-card-lbl">Actual total energy cost</div>
            <div class="lg-card-val">${this._fmtGbp(actualAllCost)}</div>
            <div class="lg-card-sub">GridIQ recorded net cost (${liveDaysCount}d)</div>
          </div>
          <div class="lg-card" data-tip="Verified 30-day extra savings added by GridIQ over a Basic Off-Peak Timer on your tariff.">
            <div class="lg-card-lbl">30D GRIDIQ GAIN (VS BASIC TIMER)</div>
            <div class="lg-card-val ${timer30Val < 0 ? 'red' : 'green'}">${this._fmtSignedGbp(timer30Val)}</div>
            <div class="lg-card-sub">Avg ${this._fmtSignedGbp(avgDailySaving)}/day · ${avg30Txt}${legacyTimerDays > 0 ? ` · <span style="color:var(--giq-amber-txt);" title="Pre-upgrade day(s) recorded before Basic Timer replay was added (compared vs Solar Self-Use fallback)">${legacyTimerDays}d legacy*</span>` : ''}</div>
          </div>
          <div class="lg-card" data-tip="Yesterday's net system energy bill (SoC-adjusted vs cash) and daily opportunity score.">
            <div class="lg-card-lbl">Yesterday system · Adjusted</div>
            <div class="lg-card-val">${yIsPartial ? 'Partial' : this._fmtGbp(yActualAdj)}${yScoreBadge}</div>
            <div class="lg-card-sub">Real cash: ${this._fmtGbp(yActualCost)}${yday && yday.date ? ` · ${this._escHtml(yday.date)}` : ''}</div>
          </div>
        </div>

        ${yday && !yIsPartial ? `
        <div class="lg-bars-box">
          <div class="lg-sec-title">Yesterday's energy costs (${this._escHtml(yday.date || '')})</div>
          <div class="lg-bar-row">
            <div class="lg-bar-top"><span>Without PV / battery (${this._escHtml(benchShort)})</span><strong>${this._fmtGbp(ySvtCost)}</strong></div>
            <div class="lg-bar-track"><div class="lg-bar-fill svt" style="width:${barPct(ySvtCost)};"></div></div>
          </div>
          <div class="lg-bar-row">
            <div class="lg-bar-top"><span>Without GridIQ (Basic Off-Peak Timer)</span><strong>${this._fmtGbp(yTimerCost)}</strong></div>
            <div class="lg-bar-track"><div class="lg-bar-fill timer" style="width:${barPct(yTimerCost)};"></div></div>
          </div>
          <div class="lg-bar-row">
            <div class="lg-bar-top"><span>Actual cost (with GridIQ)</span><strong>${this._fmtGbp(yActualCost)}</strong></div>
            <div class="lg-bar-track"><div class="lg-bar-fill actual" style="width:${barPct(yActualCost)};"></div></div>
          </div>
          <div class="lg-bar-note">Comparison costs are calculated using your actual metered home usage and solar generation from yesterday. Bar lengths show how the three totals compare.</div>
        </div>` : ''}

        <div class="lg-sec-title">GridIQ savings by period</div>
        <div class="lg-period-grid">
          <div class="lg-period-tile">
            <div class="lg-period-lbl">7 days</div>
            <div class="lg-period-val ${liveDaysCount >= 1 ? '' : 'muted'}">${liveDaysCount >= 1 ? this._fmtSignedGbp(timer7Val) : 'Insufficient history'}</div>
          </div>
          <div class="lg-period-tile">
            <div class="lg-period-lbl">30 days</div>
            <div class="lg-period-val ${liveDaysCount >= 7 ? '' : 'muted'}">${liveDaysCount >= 7 ? this._fmtSignedGbp(timer30Val) : 'Insufficient history'}</div>
          </div>
          <div class="lg-period-tile">
            <div class="lg-period-lbl">1 year</div>
            <div class="lg-period-val ${liveDaysCount >= 60 ? '' : 'muted'}">${liveDaysCount >= 60 ? this._fmtSignedGbp(timer365Val) : 'Insufficient history'}</div>
          </div>
        </div>

        <div class="lg-cum-wrap">
          <div class="lg-cum-head">
            <span class="lg-sec-title" style="margin:0;">Cumulative GridIQ Savings</span>
            <div class="seg-group">
              <button type="button" class="seg-btn ${period === '7d' ? 'active' : ''}" data-ledger-period="7d">7D</button>
              <button type="button" class="seg-btn ${period === '30d' ? 'active' : ''}" data-ledger-period="30d">30D</button>
              <button type="button" class="seg-btn ${period === '1y' ? 'active' : ''}" data-ledger-period="1y">1Y</button>
              <button type="button" class="seg-btn ${period === 'all' ? 'active' : ''}" data-ledger-period="all">Lifetime</button>
            </div>
          </div>
          ${this._buildLedgerCumulativeChartSvg(days, period)}
        </div>

        <button type="button" class="lg-disclose-btn" data-ledger-how-toggle>
          <span>${this._ledgerHowOpen ? '▾' : '▸'} How savings are calculated</span>
          <span style="font-size:10.5px;color:var(--giq-text-lo);font-weight:600;">3 Benchmarks · SoC-Normalized</span>
        </button>
        ${this._ledgerHowOpen ? `
          <div class="lg-disclose-body">
            Every completed day at <strong>00:01</strong>, GridIQ replays your real metered household load, solar generation, and tariff rates through three everyday comparison scenarios (all adjusted for start-of-day vs. end-of-day battery charge so stored energy is never double-counted):
            <ul style="margin:6px 0 0 16px;padding:0;">
              <li><strong>Without PV / Battery (Standard Tariff):</strong> What your home would have paid on a flat regional Standard Variable Tariff with no solar or battery.</li>
              <li><strong>Without GridIQ (Basic Off-Peak Timer):</strong> What your solar &amp; battery would have paid using a simple overnight off-peak charge timer on your active tariff.</li>
              <li><strong>Best Possible Score:</strong> The theoretical best possible bill if tomorrow's sunshine and home usage were known in advance.</li>
            </ul>
          </div>` : ''}

        <button type="button" class="lg-disclose-btn" data-ledger-details-toggle>
          <span>${this._ledgerDetailsOpen ? '▾' : '▸'} Daily Breakdown, Score Chart &amp; Tariff Watchdog</span>
          <span style="font-size:10.5px;color:var(--giq-text-lo);font-weight:600;">${days.length} logged days${wd.consider_switching ? ' · Switch Alert' : ''}</span>
        </button>
        ${this._ledgerDetailsOpen ? `
          <div class="lg-disclose-body">
            <div class="bl-toolbar" style="margin-top:0;">
              <div class="seg-group">
                <button type="button" class="seg-btn ${view === 'chart' ? 'active' : ''}" data-ledger-view="chart">30-Day Score Chart</button>
                <button type="button" class="seg-btn ${view === 'log' ? 'active' : ''}" data-ledger-view="log">Day-by-Day Log (${days.length})</button>
              </div>
              <button type="button" class="seg-btn" data-ledger-refresh>↻ Refresh</button>
            </div>
            ${view === 'chart'
              ? this._buildLedgerScoreChartSvg(days)
              : `<div class="lg-table-wrap"><table class="lg-table"><thead><tr><th>Date</th><th>Actual</th><th>vs Standard</th><th>vs Timer</th><th>Best Possible</th><th>Score</th><th>Note</th><th></th></tr></thead><tbody>${rowsHtml}</tbody></table>${anyLegacyTimerVisible ? '<div style="font-size:10.5px;color:var(--giq-text-lo);margin-top:6px;">* Pre-upgrade day compared against Solar Self-Use fallback; new rollovers compare against Basic Off-Peak Timer.</div>' : ''}</div>`}
            ${wdHtml}
          </div>` : ''}
        ${(!this._supportDismissed && liveDaysCount >= 14 && (timer30Val >= 5.0 || std30Val >= 15.0)) ? `
          <div class="giq-support-strip">
            <span>GridIQ helped save <strong>${this._escHtml(this._fmtGbp(timer30Val >= 5.0 ? timer30Val : std30Val))}</strong> over the last 30 days — always free &amp; open source. <a href="https://ko-fi.com/gridiq" target="_blank" rel="noopener noreferrer">Support on Ko-fi</a> · <a href="https://github.com/sponsors/CTRDevelopments" target="_blank" rel="noopener noreferrer">GitHub Sponsors</a></span>
            <button type="button" class="giq-support-dismiss" data-support-dismiss title="Dismiss permanently" aria-label="Dismiss support note">×</button>
          </div>` : ''}
      `;
    }

    _getShadowModeState() {
      const wsSh = (this._wsMeta && this._wsMeta.shadow_mode) || null;
      const base = this._shadowCache || wsSh || {};
      const dispActive = this._attr('dispatcher_sensor', 'shadow_mode_active', null);
      const swOn = this._st('shadow_mode') ? this._isOn('shadow_mode') : Boolean(base.manual);
      const forced = dispActive !== null
        ? Boolean(this._attr('dispatcher_sensor', 'shadow_mode_forced', base.forced || false))
        : Boolean(base.forced);
      const daysLogged = Number(this._attr('dispatcher_sensor', 'shadow_mode_days_logged', base.days_logged ?? 0));
      const minDays = Number(this._attr('dispatcher_sensor', 'shadow_mode_min_days', base.min_days ?? 7));
      const active = dispActive !== null ? Boolean(dispActive) : Boolean(base.active || swOn || forced);
      const reason = String(this._attr('dispatcher_sensor', 'shadow_mode_reason', base.reason || ''));
      return {
        active,
        manual: swOn,
        forced,
        days_logged: daysLogged,
        min_days: minDays,
        days_remaining: Math.max(0, minDays - daysLogged),
        reason,
      };
    }

    async _setShadowMode(enabled, bypassMinDays = null) {
      if (!this._hass || !this._nativeMode || this._shadowBusy) return;
      this._shadowBusy = true;
      this._shadowConfirmLive = false;
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/set_shadow_mode', enabled: Boolean(enabled) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        if (bypassMinDays !== null) msg.bypass_min_days = Boolean(bypassMinDays);
        const res = await this._hass.callWS(msg);
        if (res && res.shadow_mode) {
          this._shadowCache = res.shadow_mode;
          if (this._wsMeta) this._wsMeta.shadow_mode = res.shadow_mode;
        }
      } catch (e) {
        console.warn('[GridIQ] set_shadow_mode failed:', e);
      } finally {
        this._shadowBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }


    _getCommissioningState() {
      if (this._commData && typeof this._commData === 'object') return this._commData;
      if (this._wsMeta && this._wsMeta.commissioning && typeof this._wsMeta.commissioning === 'object') {
        return this._wsMeta.commissioning;
      }
      return { active: false, control_scope: 'Full Control (Charge & Export)', charge_only_mode: false, session: null, scorecards: { inverter: null, ev_charger: null } };
    }

    _stopCommPoll() {
      if (this._commPollTimer) {
        clearInterval(this._commPollTimer);
        this._commPollTimer = null;
      }
    }

    _ensureCommPoll(cmState) {
      const st = cmState && cmState.session && cmState.session.state;
      if (st === 'running') {
        if (!this._commPollTimer) {
          this._commPollTimer = setInterval(() => { this._pollCommissioning(); }, 1200);
        }
      } else {
        this._stopCommPoll();
      }
    }

    async _pollCommissioning() {
      if (!this._hass || !this._nativeMode) { this._stopCommPoll(); return; }
      try {
        const msg = { type: 'gridiq/get_commissioning' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._commData = res;
          if (this._wsMeta) this._wsMeta.commissioning = res;
          this._commStatusMsg = (res.session && res.session.message) || '';
          this._ensureCommPoll(res);
          this._lastWatchedSig = '';
          this._render();
        }
      } catch (_e) {
        this._stopCommPoll();
      }
    }

    async _startCommissioning(domain = 'inverter', shadowUnlockConfirmed = false) {
      if (!this._hass || !this._nativeMode || this._commBusy) return;
      this._commBusy = true;
      this._commDrawerOpen = true;
      if (this._ctrlSections) this._ctrlSections.commissioning = true;
      const prevCm = this._getCommissioningState();
      const plannedTitles = (prevCm.planned_steps && prevCm.planned_steps[domain]) || [];
      if (plannedTitles.length) {
        this._commData = {
          ...prevCm,
          active: true,
          session: {
            domain,
            state: 'running',
            current_index: 0,
            passed_count: 0,
            total_steps: plannedTitles.length,
            steps: plannedTitles.map((t, idx) => ({ id: `init_${idx}`, title: t, status: 'pending', evidence: '', diagnosis: '', confirm_prompt: '' })),
            message: `Starting 2-min ${domain === 'ev_charger' ? 'EV Charger' : 'Inverter'} self-test…`,
          },
        };
      }
      this._commStatusMsg = `Starting 2-min ${domain === 'ev_charger' ? 'EV Charger' : 'Inverter'} self-test…`;
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/start_commissioning', domain, shadow_unlock_confirmed: Boolean(shadowUnlockConfirmed) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.requires_shadow_unlock) {
          this._commShadowUnlockAsk = true;
          this._commData = res.commissioning || prevCm;
          this._commStatusMsg = res.message || 'Confirm temporary single-test write unlock in Shadow Mode.';
          this._stopCommPoll();
        } else if (res && res.commissioning) {
          this._commData = res.commissioning;
          if (this._wsMeta) this._wsMeta.commissioning = res.commissioning;
          this._commShadowUnlockAsk = false;
          this._commStatusMsg = (res.commissioning.session && res.commissioning.session.message) || '';
          this._ensureCommPoll(res.commissioning);
        }
      } catch (err) {
        this._commStatusMsg = `Hardware test error: ${err && err.message ? err.message : 'Service unavailable'}`;
        this._stopCommPoll();
      } finally {
        this._commBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _runCommissioningAction(action) {
      if (!this._hass || !this._nativeMode || this._commBusy) return;
      this._commBusy = true;
      this._commStatusMsg = '';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/commissioning_action', action };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.commissioning) {
          this._commData = res.commissioning;
          if (this._wsMeta) this._wsMeta.commissioning = res.commissioning;
          this._commStatusMsg = (res.commissioning.session && res.commissioning.session.message) || (action === 'go_live_charge_only' ? 'Switched Live in Charge-Only Mode!' : '');
          this._ensureCommPoll(res.commissioning);
        }
        if (action === 'go_live_charge_only') {
          this._shadowCache = { active: false, forced: false, manual: false, days_logged: 7, min_days: 7, days_remaining: 0 };
        }
      } catch (err) {
        this._commStatusMsg = `Action failed: ${err && err.message ? err.message : 'Service unavailable'}`;
      } finally {
        this._commBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _getCommissioningSummaryMeta() {
      const cm = this._getCommissioningState();
      const invCard = (cm.scorecards && cm.scorecards.inverter) || null;
      const evCard = (cm.scorecards && cm.scorecards.ev_charger) || null;
      const sess = cm.session;
      const isLiveSess = Boolean(sess && ['running', 'awaiting_confirm', 'awaiting_opt_in', 'halted_on_fail'].includes(sess.state));
      let pillTxt = 'Not Tested Yet';
      let pillCls = '';
      if (isLiveSess) {
        const passedNow = Number(sess.passed_count || (sess.steps || []).filter((s) => s && (s.status === 'passed' || s.status === 'confirmed')).length);
        const totalNow = Number(sess.total_steps || (sess.steps || []).length || 0);
        pillTxt = sess.state === 'halted_on_fail'
          ? `Test Halted (${passedNow}/${totalNow})`
          : (sess.state === 'awaiting_confirm' || sess.state === 'awaiting_opt_in' ? `Awaiting Confirm (${passedNow}/${totalNow})` : `⏳ Testing (${passedNow}/${totalNow})…`);
        pillCls = 'warn';
      } else if (invCard) {
        if (invCard.drift_detected) {
          pillTxt = invCard.drift_note || 'Hardware Changed — Re-Test';
          pillCls = 'warn';
        } else {
          pillTxt = `${invCard.overall === 'verified' ? '✓ ' : (invCard.overall === 'failed' ? '✕ ' : '')}${invCard.badge || 'Tested'}`;
          pillCls = invCard.overall === 'verified' ? 'ok' : (invCard.overall === 'failed' ? 'warn' : '');
        }
      }
      if (evCard && !isLiveSess) {
        let evPart;
        if (evCard.drift_detected) {
          evPart = `⚠ EV ${evCard.drift_note || 'Hardware Changed'}`;
        } else {
          const evIco = evCard.overall === 'verified' ? '✓ ' : (evCard.overall === 'failed' ? '✕ ' : '');
          const evBadge = String(evCard.badge || (evCard.overall === 'verified' ? 'Charger Verified' : 'Tested'));
          evPart = `${evIco}${evBadge.startsWith('EV') ? evBadge : `EV ${evBadge}`}`;
        }
        pillTxt = invCard ? `${pillTxt} · ${evPart}` : evPart;
        if (evCard.drift_detected || evCard.overall === 'failed') {
          pillCls = 'warn';
        } else if (!invCard && evCard.overall === 'verified') {
          pillCls = 'ok';
        }
      }
      return { cm, invCard, evCard, sess, isLiveSess, pillTxt, pillCls };
    }

    _renderCommissioningBody() {
      const { invCard, evCard, sess, isLiveSess } = this._getCommissioningSummaryMeta();
      const hasEv = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.ev);
      const badgeHtml = (card, emptyLbl) => {
        if (!card) return `<span class="cm-badge">${this._escHtml(emptyLbl)}</span>`;
        if (card.drift_detected) return `<span class="cm-badge warn">⚠ ${this._escHtml(card.drift_note || 'Hardware Changed — Re-Test Recommended')}</span>`;
        const cls = card.overall === 'verified' ? 'ok' : (card.overall === 'failed' ? 'fail' : 'warn');
        const ico = card.overall === 'verified' ? '✓' : (card.overall === 'failed' ? '✕' : '•');
        return `<span class="cm-badge ${cls}">${ico} ${this._escHtml(card.badge || '')}</span>`;
      };

      const activeSteps = isLiveSess
        ? (sess.steps || [])
        : (invCard && Array.isArray(invCard.steps) ? invCard.steps : []);

      const statusIco = { passed: '✓', confirmed: '✓', failed: '✕', failed_overridden: '⚠', skipped: '—', running: '⏳', awaiting_confirm: '❓', awaiting_opt_in: '⚡', pending: '○' };
      const stepsHtml = activeSteps.length
        ? `<div class="cm-step-list">${activeSteps.map((s) => `
            <div class="cm-step st-${this._escHtml(String(s.status || 'pending'))}">
              <div class="cm-step-top">
                <span>${statusIco[s.status] || '•'} ${this._escHtml(s.title)}</span>
                <span class="cm-step-status" style="font-size:10.5px;text-transform:uppercase;">${this._escHtml(String(s.status || '').replace(/_/g, ' '))}</span>
              </div>
              ${s.evidence ? `<div class="cm-step-ev">${this._escHtml(s.evidence)}</div>` : ''}
              ${s.confirm_prompt && (s.status === 'awaiting_confirm' || s.status === 'awaiting_opt_in') ? `<div class="cm-step-ev" style="color:var(--giq-teal-txt);">${this._escHtml(s.confirm_prompt)}</div>` : ''}
              ${s.diagnosis ? `<div class="cm-step-diag">💡 ${this._escHtml(s.diagnosis)}</div>` : ''}
            </div>
          `).join('')}</div>`
        : '<div class="cm-step-ev" style="margin-top:6px;">Runs a non-destructive 2-minute check (sensor direction, Min SoC, 1.5 kW charge, hold, export &amp; optional off-grid) and automatically restores your inverter baseline.</div>';

      let interactiveBtns = '';
      if (this._commShadowUnlockAsk) {
        interactiveBtns = `
          <div class="cm-step-diag" style="margin-top:8px;">Shadow Mode is active — temporarily unlock single test writes for up to 2 minutes? GridIQ immediately restores your inverter and returns to Shadow Mode afterward.</div>
          <div class="cm-actions">
            <button type="button" class="cm-btn green" data-comm-start-inv-unlock ${this._commBusy ? 'disabled' : ''}>Confirm &amp; Run 2-Min Test</button>
            <button type="button" class="cm-btn" data-comm-cancel-unlock>Cancel</button>
          </div>
        `;
      } else if (sess && sess.state === 'awaiting_opt_in') {
        interactiveBtns = `
          <div class="cm-actions">
            <button type="button" class="cm-btn green" data-comm-act="run_opt_in" ${this._commBusy ? 'disabled' : ''}>Run Off-Grid Step</button>
            <button type="button" class="cm-btn" data-comm-act="skip_step" ${this._commBusy ? 'disabled' : ''}>Skip Step</button>
            <button type="button" class="cm-btn red" data-comm-act="stop_and_restore" ${this._commBusy ? 'disabled' : ''}>Stop &amp; Restore</button>
          </div>
        `;
      } else if (sess && sess.state === 'awaiting_confirm') {
        interactiveBtns = `
          <div class="cm-actions">
            <button type="button" class="cm-btn green" data-comm-act="confirm_pass" ${this._commBusy ? 'disabled' : ''}>Yes, Confirmed</button>
            <button type="button" class="cm-btn red" data-comm-act="confirm_fail" ${this._commBusy ? 'disabled' : ''}>Did Not Work</button>
            <button type="button" class="cm-btn" data-comm-act="skip_step" ${this._commBusy ? 'disabled' : ''}>Skip</button>
          </div>
        `;
      } else if (sess && sess.state === 'halted_on_fail') {
        interactiveBtns = `
          <div class="cm-actions">
            <button type="button" class="cm-btn red" data-comm-act="stop_and_restore" ${this._commBusy ? 'disabled' : ''}>Stop &amp; Fix</button>
            <button type="button" class="cm-btn" data-comm-act="retry_step" ${this._commBusy ? 'disabled' : ''}>Retry Step</button>
            <button type="button" class="cm-btn warn" data-comm-act="override_continue" ${this._commBusy ? 'disabled' : ''}>Override &amp; Continue</button>
          </div>
        `;
      }

      const chargeOnlyBridge = invCard && invCard.charge_only_bridge_ready && !isLiveSess
        ? `<div class="cm-actions"><button type="button" class="cm-btn green" data-comm-act="go_live_charge_only" ${this._commBusy ? 'disabled' : ''}>⚡ Go Live in Charge-Only Mode</button></div>`
        : '';

      return `
        <div class="cm-head" style="margin-bottom:8px;">
          <div class="cm-pills">
            ${isLiveSess && sess.domain === 'inverter' ? `<span class="cm-badge warn">${this._escHtml(this._getCommissioningSummaryMeta().pillTxt)}</span>` : badgeHtml(invCard, 'Inverter: Not Tested')}
            ${hasEv ? (isLiveSess && sess.domain === 'ev_charger' ? `<span class="cm-badge warn">${this._escHtml(this._getCommissioningSummaryMeta().pillTxt)}</span>` : badgeHtml(evCard, 'EV Charger: Not Tested')) : ''}
          </div>
          <div class="cm-actions" style="margin-top:0;">
            <button type="button" class="cm-btn" data-comm-start="inverter" ${this._commBusy ? 'disabled' : ''}>${this._commBusy ? 'Testing…' : 'Test Inverter (2 min)'}</button>
            ${hasEv ? `<button type="button" class="cm-btn" data-comm-start="ev_charger" ${this._commBusy ? 'disabled' : ''}>Test EV Charger</button>` : ''}
          </div>
        </div>
        ${this._commStatusMsg ? `<div class="cm-step-ev" style="margin-top:4px;color:var(--giq-teal-txt);">${this._escHtml(this._commStatusMsg)}</div>` : ''}
        ${stepsHtml}
        ${interactiveBtns}
        ${chargeOnlyBridge}
        <div style="margin-top:8px;display:flex;justify-content:flex-end;"><a class="cm-guide-link" href="https://github.com/CTRDevelopments/gridiq/blob/main/docs/HARDWARE_GUIDE.md" target="_blank" rel="noopener noreferrer">📖 Hardware Setup &amp; Quirks Guide ↗</a></div>
      `;
    }

    _renderCommissioningPanel(compact = false) {
      if (!this._nativeMode) return '';
      const { invCard, isLiveSess, pillTxt, pillCls } = this._getCommissioningSummaryMeta();
      if (compact) {
        if (!isLiveSess && !this._commShadowUnlockAsk && !invCard) return '';
        const isOpen = isLiveSess || this._commShadowUnlockAsk || Boolean(this._commDrawerOpen);
        return `
          <div class="ctrl-acc ${isOpen ? 'open' : ''}" style="margin-top:0;margin-bottom:10px;">
            <button type="button" class="ctrl-acc-head" data-comm-toggle-card aria-expanded="${isOpen ? 'true' : 'false'}">
              <div class="ctrl-acc-left">
                <span class="ctrl-acc-title">Hardware Commissioning Scorecard</span>
                <span class="ctrl-acc-summary ${pillCls}">${this._escHtml(pillTxt)}</span>
              </div>
              <span class="ctrl-acc-chev">${isOpen ? '▴' : '▾'}</span>
            </button>
            ${isOpen ? `<div class="ctrl-acc-body">${this._renderCommissioningBody()}</div>` : ''}
          </div>
        `;
      }
      return '';
    }

    _renderShadowModeBanner() {
      if (!this._nativeMode) return '';
      const sh = this._getShadowModeState();
      if (!sh.active) return '';
      const decSum = String(this._attr('dispatcher_sensor', 'decision_summary', ''));
      const pct = Math.min(100, Math.round((sh.days_logged / Math.max(1, sh.min_days)) * 100));
      const titleTxt = sh.forced
        ? `Shadow Mode Active — Learning Home Usage (${sh.days_logged}/${sh.min_days} days)`
        : 'Shadow Mode Active — Read-Only Paper Trading';
      const subTxt = sh.forced
        ? `Zero inverter writes while GridIQ learns your weekday & weekend consumption (${sh.days_remaining} day${sh.days_remaining === 1 ? '' : 's'} left until automatic unlock).`
        : 'Zero inverter writes — full 48h Plan planning, Agenda & learning models are running in read-only mode.';

      let actionsHtml = '';
      const cm = this._getCommissioningState();
      const invCard = (cm.scorecards && cm.scorecards.inverter) || null;
      const testBtnHtml = `<button type="button" class="cm-btn" data-comm-start="inverter" ${this._commBusy ? 'disabled' : ''}>${invCard && invCard.overall === 'verified' ? '✓ Re-Test Hardware' : 'Run 2-Min Hardware Test'}</button>`;
      const chargeOnlyBtnHtml = `<button type="button" class="cm-btn green" data-comm-act="go_live_charge_only" ${this._commBusy ? 'disabled' : ''}>Go Live (Charge-Only)</button>`;
      if (sh.forced) {
        actionsHtml = this._shadowConfirmLive
          ? `<button type="button" class="sh-live-btn" data-shadow-go-live-confirm ${this._shadowBusy ? 'disabled' : ''}>${this._shadowBusy ? 'Switching…' : `Confirm Full Go Live (${sh.days_logged}/${sh.min_days}d)`}</button>${chargeOnlyBtnHtml}<button type="button" class="ov-cancel-btn" data-shadow-cancel-confirm>Cancel</button>`
          : `${testBtnHtml}<button type="button" class="sh-warn-btn" data-shadow-go-live-ask ${this._shadowBusy ? 'disabled' : ''}>Go Live Early</button>`;
      } else {
        actionsHtml = `${testBtnHtml}${chargeOnlyBtnHtml}<button type="button" class="sh-live-btn" data-shadow-exit ${this._shadowBusy ? 'disabled' : ''}>${this._shadowBusy ? 'Switching…' : 'Go Live (Full)'}</button>`;
      }

      return `
        <div class="sh-banner">
          <div class="sh-banner-left">
            <span class="sh-banner-ico">👻</span>
            <div>
              <div class="sh-banner-title">${this._escHtml(titleTxt)}</div>
              <div class="sh-banner-sub">${this._escHtml(subTxt)}${decSum ? `<br/><em>${this._escHtml(decSum)}</em>` : ''}</div>
              ${sh.forced ? `<div class="sh-prog-track"><div class="sh-prog-fill" style="width:${pct}%"></div></div>` : ''}
            </div>
          </div>
          <div class="sh-actions">${actionsHtml}</div>
        </div>
        ${this._renderCommissioningPanel(true)}
      `;
    }

    _getActivePlanOverride() {
      const dispOv = this._attr('dispatcher_sensor', 'active_plan_override', null);
      const wsOv = (this._wsMeta && this._wsMeta.plan_override && this._wsMeta.plan_override.active) || null;
      const cand = this._ovActiveCache !== null ? this._ovActiveCache : (dispOv || wsOv);
      if (!cand || !cand.preset || !cand.expires_at) return null;
      const expMs = Date.parse(cand.expires_at);
      if (Number.isFinite(expMs) && Date.now() >= expMs) return null;
      return cand;
    }

    async _activatePlanOverride() {
      if (!this._hass || !this._nativeMode || this._ovBusy) return;
      this._ovBusy = true;
      this._ovStatusMsg = '';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/set_plan_override', preset: this._ovPreset };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        if (this._ovDuration === 'midnight') {
          msg.until_midnight = true;
        } else {
          msg.duration_hours = parseFloat(this._ovDuration) || 6;
        }
        if (this._ovPreset === 'storm_prep') {
          msg.target_soc_pct = Number(this._ovTargetSoc || 100);
          msg.reserve_soc_pct = Number(this._ovReserveSoc || 80);
        } else if (this._ovPreset === 'timed_boost') {
          msg.action = this._ovBoostAction || 'charge';
          if (msg.action === 'export') msg.reserve_soc_pct = Number(this._ovReserveSoc || 20);
          else msg.target_soc_pct = Number(this._ovTargetSoc || 100);
        }
        const res = await this._hass.callWS(msg);
        this._ovActiveCache = (res && res.active) || null;
        this._ovDrawerOpen = false;
        this._ovStatusMsg = '';
      } catch (e) {
        this._ovStatusMsg = `Override error: ${e && e.message ? e.message : 'failed'}`;
      } finally {
        this._ovBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _clearPlanOverride() {
      if (!this._hass || !this._nativeMode || this._ovBusy) return;
      this._ovBusy = true;
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/clear_plan_override' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        await this._hass.callWS(msg);
        if (this._wsMeta && this._wsMeta.plan_override) this._wsMeta.plan_override.active = null;
        this._ovActiveCache = null;
      } catch (e) {
        this._ovStatusMsg = `Clear error: ${e && e.message ? e.message : 'failed'}`;
      } finally {
        this._ovBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _fetchPlanExplainerInfo(force = false) {
      if (!this._hass || !this._nativeMode) return;
      if (this._peInfo && !force) return;
      try {
        const msg = { type: 'gridiq/get_plan_explainer_info' };
        if (this._wsEntryId) msg.entry_id = this._wsEntryId;
        const res = await this._hass.callWS(msg);
        if (res && Array.isArray(res.agents)) {
          this._peInfo = res;
          if (!this._peAgentId) this._peAgentId = res.default_agent_id || 'gridiq_builtin';
        }
      } catch (_e) {
        // Ignore transient WS errors
      } finally {
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _askPlanExplainer(question, topic = null) {
      if (!this._hass || !this._nativeMode || this._peBusy) return;
      const qTxt = String(question || '').trim();
      if (!qTxt && !topic) return;
      this._peBusy = true;
      this._peInput = '';
      this._lastWatchedSig = '';
      this._render();
      try {
        const prevHist = Array.isArray(this._peMessages)
          ? this._peMessages.slice(-2).map((m) => ({ q: m.question || '', a: m.answer || '' }))
          : [];
        const msg = {
          type: 'gridiq/ask_plan_explainer',
          question: qTxt,
          topic: topic || null,
          agent_id: this._peAgentId || 'auto',
          conversation_id: this._peConversationId || null,
          history: prevHist,
          last_topic: this._peLastTopic || null,
        };
        if (this._wsEntryId) msg.entry_id = this._wsEntryId;
        const res = await this._hass.callWS(msg);
        if (res && res.answer) {
          if (res.conversation_id) this._peConversationId = res.conversation_id;
          if (res.topic) this._peLastTopic = res.topic;
          const hist = Array.isArray(this._peMessages) ? [...this._peMessages] : [];
          hist.push({
            question: res.question || qTxt,
            answer: res.answer,
            agent_label: res.agent_label || 'GridIQ Instant',
            time: res.time || '',
          });
          this._peMessages = hist.slice(-10);
          if (this._peSpeakReplies && typeof window !== 'undefined' && window.speechSynthesis) {
            try {
              window.speechSynthesis.cancel();
              const clean = String(res.answer).replace(/[*_`#•]/g, ' ').replace(/\s+/g, ' ').trim();
              const utt = new SpeechSynthesisUtterance(clean);
              window.speechSynthesis.speak(utt);
            } catch (_se) {}
          }
        }
      } catch (_e) {
        const hist = Array.isArray(this._peMessages) ? [...this._peMessages] : [];
        hist.push({
          question: qTxt || 'Plan Question',
          answer: 'Could not reach the plan explainer right now. Please try again.',
          agent_label: 'System',
          time: '',
        });
        this._peMessages = hist.slice(-8);
      } finally {
        this._peBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _togglePlanExplainerMic() {
      if (typeof window === 'undefined') return;
      const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Rec) return;
      if (this._peListening && this._peRec) {
        try { this._peRec.stop(); } catch (_e) {}
        this._peListening = false;
        this._lastWatchedSig = '';
        this._render();
        return;
      }
      try {
        const rec = new Rec();
        rec.lang = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-GB';
        rec.interimResults = false;
        rec.maxAlternatives = 1;
        this._peRec = rec;
        this._peListening = true;
        this._lastWatchedSig = '';
        this._render();
        rec.onresult = (ev) => {
          const transcript = ev && ev.results && ev.results[0] && ev.results[0][0] ? String(ev.results[0][0].transcript || '').trim() : '';
          this._peListening = false;
          if (transcript) {
            this._askPlanExplainer(transcript, null);
          } else {
            this._lastWatchedSig = '';
            this._render();
          }
        };
        rec.onerror = () => {
          this._peListening = false;
          this._lastWatchedSig = '';
          this._render();
        };
        rec.onend = () => {
          this._peListening = false;
          this._lastWatchedSig = '';
          this._render();
        };
        rec.start();
      } catch (_e) {
        this._peListening = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _renderPlanExplainerDrawer() {
      if (!this._nativeMode) return '';
      const open = Boolean(this._peDrawerOpen);
      const info = this._peInfo || {
        agents: [{ agent_id: 'gridiq_builtin', name: 'GridIQ Instant (Zero-LLM · Local)', provider: 'Built-In', is_llm: false }],
        default_agent_id: 'gridiq_builtin',
        has_llm_agent: false,
        quick_topics: [
          { id: 'why_now', label: 'Why this action now?' },
          { id: 'why_export_stop', label: 'Why stop exporting?' },
          { id: 'next_charge', label: 'Next charge & target?' },
          { id: 'ev_status', label: 'Why is EV paused/charging?' },
          { id: 'savings_check', label: "Today's savings & score?" },
          { id: 'health_check', label: 'Any warnings or conflicts?' },
          { id: 'review_setup', label: 'Review my setup' },
        ],
      };
      const curAgentId = this._peAgentId || info.default_agent_id || 'gridiq_builtin';
      const curAgent = (info.agents || []).find((a) => a.agent_id === curAgentId) || info.agents[0];
      const pillSummary = info.has_llm_agent && curAgent && curAgent.is_llm
        ? `${curAgent.provider} · Ready`
        : 'Built-In Instant · Ask Anything';
      const hasMic = Boolean(typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition));
      const hasTts = Boolean(typeof window !== 'undefined' && window.speechSynthesis);
      const msgs = Array.isArray(this._peMessages) ? this._peMessages : [];
      const formatAns = (raw) => this._escHtml(String(raw || ''))
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\n/g, '<br>');

      const msgsHtml = msgs.length
        ? msgs.map((m) => `
            <div style="padding:8px 10px;border-radius:10px;background:rgba(255,255,255,0.035);border:1px solid rgba(255,255,255,0.07);margin-bottom:7px;">
              <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;margin-bottom:4px;">
                <strong style="font-size:12px;color:var(--giq-cyan-txt);">Q: ${this._escHtml(m.question || '')}</strong>
                <span style="font-size:10px;color:var(--giq-text-mid);white-space:nowrap;">${this._escHtml(m.agent_label || '')}${m.time ? ` · ${this._escHtml(m.time)}` : ''}</span>
              </div>
              <div style="font-size:12px;line-height:1.48;color:var(--giq-text-hi);">${formatAns(m.answer)}</div>
            </div>
          `).join('')
        : `<div style="padding:8px 4px;font-size:12px;color:var(--giq-text-mid);">Tap any quick question above or type/speak a question about your 48-hour plan. Works instantly offline with zero LLM setup, or automatically uses your connected HA Gemini, Claude, ChatGPT, or LAN Ollama agent.</div>`;

      return `
        <div class="ctrl-acc ${open ? 'open' : ''}" style="margin:12px 0;">
          <button type="button" class="ctrl-acc-head" data-pe-toggle aria-expanded="${open ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">Explain This Plan</span>
              <span class="ctrl-acc-summary">${this._escHtml(pillSummary)}</span>
            </div>
            <span class="ctrl-acc-chev">${open ? '▴' : '▾'}</span>
          </button>
          ${open ? `
            <div class="ctrl-acc-body">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span style="font-size:11px;color:var(--giq-text-mid);font-weight:600;">Engine:</span>
                  <select data-pe-agent style="background:var(--giq-surf-2);color:var(--giq-text-hi);border:1px solid rgba(255,255,255,0.14);border-radius:8px;padding:4px 8px;font-size:11.5px;">
                    ${(info.agents || []).map((a) => `<option value="${this._escHtml(a.agent_id)}" ${a.agent_id === curAgentId ? 'selected' : ''}>${this._escHtml(a.name)}</option>`).join('')}
                  </select>
                </div>
                <div style="display:flex;gap:6px;align-items:center;">
                  ${hasTts ? `<button type="button" class="seg-btn ${this._peSpeakReplies ? 'active' : ''}" data-pe-speak title="Read answers aloud in browser">🔊 ${this._peSpeakReplies ? 'Voice On' : 'Voice'}</button>` : ''}
                  ${msgs.length ? '<button type="button" class="seg-btn" data-pe-clear title="Start a fresh conversation">New Chat</button>' : ''}
                </div>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:9px;">
                ${(info.quick_topics || []).map((t) => `<button type="button" class="ac-btn" style="font-size:11px;padding:5px 11px;border-radius:999px;" data-pe-topic="${this._escHtml(t.id)}" ${this._peBusy ? 'disabled' : ''}>${this._escHtml(t.label)}</button>`).join('')}
              </div>
              <div style="max-height:280px;overflow-y:auto;margin-bottom:8px;">${msgsHtml}</div>
              <div style="display:flex;gap:6px;align-items:center;">
                <input type="text" data-pe-input value="${this._escHtml(this._peInput || '')}" placeholder="${this._peListening ? 'Listening… speak your question' : 'Ask why it stopped exporting, next charge, EV status…'}" style="flex:1;min-width:0;background:var(--giq-surf-2);color:var(--giq-text-hi);border:1px solid rgba(255,255,255,0.14);border-radius:10px;padding:7px 10px;font-size:12px;" ${this._peBusy ? 'disabled' : ''} />
                ${hasMic ? `<button type="button" class="ac-btn" style="padding:6px 10px;border-radius:10px;${this._peListening ? 'background:rgba(239,68,68,0.22);border-color:rgba(239,68,68,0.55);color:#FCA5A5;' : ''}" data-pe-mic title="Speak your question">${this._peListening ? '⏹' : '🎤'}</button>` : ''}
                <button type="button" class="ac-btn ac-btn-primary" style="padding:6px 14px;border-radius:10px;" data-pe-send ${this._peBusy ? 'disabled' : ''}>${this._peBusy ? 'Thinking…' : 'Ask'}</button>
              </div>
              ${!info.has_llm_agent ? `<div style="margin-top:6px;font-size:10.5px;color:var(--giq-text-mid);opacity:0.85;">Tip: Add Google Gemini, OpenAI, Anthropic Claude, or a LAN Ollama agent in <strong>HA Settings → Devices &amp; Services</strong> to unlock open-ended AI chat (and whole-home voice via HA Assist).</div>` : ''}
            </div>
          ` : ''}
        </div>
      `;
    }

    async _fetchDecisionTimeline(force = false) {
      if (!this._hass || !this._nativeMode) return;
      if (this._tlLoading && !force) return;
      this._tlLoading = true;
      try {
        const msg = { type: 'gridiq/get_decision_timeline', limit: 150 };
        if (this._wsEntryId) msg.entry_id = this._wsEntryId;
        const res = await this._hass.callWS(msg);
        if (res && Array.isArray(res.events)) {
          this._tlData = res;
          if (res.latest && this._wsMeta) this._wsMeta.latest_decision_event = res.latest;
        }
      } catch (_e) {
        // Ignore transient WS errors
      } finally {
        this._tlLoading = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _clearDecisionTimeline() {
      if (!this._hass || !this._nativeMode) return;
      try {
        const msg = { type: 'gridiq/clear_decision_timeline' };
        if (this._wsEntryId) msg.entry_id = this._wsEntryId;
        const res = await this._hass.callWS(msg);
        this._tlData = res || { events: [], total_24h: 0, counts: {}, latest: null };
        if (this._wsMeta) this._wsMeta.latest_decision_event = null;
      } catch (_e) {
        // Ignore
      } finally {
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _fetchDiagnostics(summaryOnly = true) {
      if (!this._hass || !this._nativeMode || this._diagBusy) return null;
      this._diagBusy = true;
      this._diagMsg = summaryOnly ? 'Running Tier 2 Health Check…' : 'Building redacted Debug Bundle…';
      this._lastWatchedSig = '';
      this._render();
      try {
        const msg = { type: 'gridiq/get_diagnostics', summary_only: Boolean(summaryOnly) };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          if (res.health_checks) this._diagData = res.health_checks;
          this._diagMsg = summaryOnly
            ? `Health Check complete (${res.health_checks ? res.health_checks.passed : 0} ok · ${res.health_checks ? res.health_checks.warnings : 0} warn · ${res.health_checks ? res.health_checks.errors : 0} err).`
            : 'Redacted Debug Bundle ready.';
          return res;
        }
        this._diagMsg = 'Diagnostics returned empty response.';
        return null;
      } catch (err) {
        this._diagMsg = `Diagnostics failed: ${err && err.message ? err.message : 'Service unavailable'}`;
        return null;
      } finally {
        this._diagBusy = false;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    async _downloadDiagnosticsBundle() {
      const bundle = await this._fetchDiagnostics(false);
      if (!bundle) return;
      try {
        const ver = (bundle.integration && bundle.integration.version) || 'gridiq';
        const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
        const filename = `gridiq-diagnostics-${ver}-${stamp}.json`;
        const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
        this._diagMsg = `Downloaded ${filename} (API tokens & postcode redacted — safe for GitHub Issues).`;
        this._lastWatchedSig = '';
        this._render();
      } catch (err) {
        this._diagMsg = `Download blocked by browser: ${err && err.message ? err.message : 'try HA Settings → GridIQ → Download diagnostics'}`;
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _buildGithubDiagnosticsSharePayload(bundle) {
      const ver = (bundle.integration && bundle.integration.version) || 'gridiq';
      const backend = (bundle.capabilities && bundle.capabilities.inverter_backend) || 'unknown';
      const hc = bundle.health_checks || {};
      const overall = String(hc.overall || 'unknown').toUpperCase();
      const checks = Array.isArray(hc.checks) ? hc.checks : [];

      let bundleCopy = bundle;
      let jsonStr = JSON.stringify(bundleCopy, null, 2);
      if (jsonStr.length > 52000) {
        bundleCopy = { ...bundle };
        if (bundleCopy.decision_timeline_24h && Array.isArray(bundleCopy.decision_timeline_24h.events)) {
          bundleCopy.decision_timeline_24h = {
            ...bundleCopy.decision_timeline_24h,
            events: bundleCopy.decision_timeline_24h.events.slice(0, 30),
          };
        }
        jsonStr = JSON.stringify(bundleCopy);
      }

      const mdBlock = [
        '<details>',
        '<summary>GridIQ Debug Bundle (click to expand — auto-replayable)</summary>',
        '',
        '<!-- gridiq-bundle -->',
        '```json',
        jsonStr,
        '```',
        '</details>',
      ].join('\n');

      const healthLines = checks.map((c) => {
        const ico = c.status === 'ok' ? '✅' : (c.status === 'error' ? '❌' : (c.status === 'warn' ? '⚠️' : 'ℹ️'));
        return `- ${ico} **${c.title || c.id}:** ${c.detail || ''}`;
      }).join('\n');

      const title = `[Diagnostics]: v${ver} · ${backend} · ${overall}`;
      const body = [
        '### What happened?',
        '<!-- Briefly describe what you expected vs. what GridIQ did -->',
        '',
        '',
        '### Automated System Summary',
        `- **GridIQ Version:** \`${ver}\``,
        `- **Inverter Backend:** \`${backend}\``,
        `- **Health Check Overall:** \`${overall}\` (${hc.passed || 0} ok · ${hc.warnings || 0} warn · ${hc.errors || 0} err)`,
        healthLines ? `\n${healthLines}` : '',
        '',
        '### Redacted Debug Bundle',
        '<!-- Press Paste (Ctrl+V / Cmd+V) below, or drag-and-drop your downloaded gridiq-diagnostics-*.json file -->',
        '',
      ].join('\n');

      const url = `https://github.com/CTRDevelopments/gridiq/discussions/new?category=diagnostics&title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
      return { mdBlock, url, ver };
    }

    async _copyTextFallback(text) {
      try {
        if (navigator && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch (_) {}
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand('copy');
        ta.remove();
        return Boolean(ok);
      } catch (_) {
        return false;
      }
    }

    async _shareDiagnosticsToGithub() {
      const bundle = await this._fetchDiagnostics(false);
      if (!bundle) return;
      const { mdBlock, url } = this._buildGithubDiagnosticsSharePayload(bundle);
      this._diagShareMarkdown = mdBlock;
      const copied = await this._copyTextFallback(mdBlock);
      try {
        window.open(url, '_blank', 'noopener,noreferrer');
      } catch (_) {}
      this._diagMsg = copied
        ? 'Redacted bundle copied to clipboard & opened GitHub Diagnostics — paste (Ctrl+V / Cmd+V) at the bottom of the post and click Start discussion.'
        : 'Opened GitHub Diagnostics (HTTP clipboard blocked by browser) — tap Copy Bundle Again below or use Download Debug Bundle and drag the .json into the post.';
      this._lastWatchedSig = '';
      this._render();
    }

    async _copyLastShareMarkdown() {
      if (!this._diagShareMarkdown) return;
      const ok = await this._copyTextFallback(this._diagShareMarkdown);
      this._diagMsg = ok
        ? 'Copied redacted bundle Markdown — paste (Ctrl+V / Cmd+V) into your GitHub Diagnostics post.'
        : 'Clipboard blocked on HTTP — use Download Debug Bundle and drag the .json file into your GitHub Diagnostics post.';
      this._lastWatchedSig = '';
      this._render();
    }

    _renderDiagnosticsPanel() {
      if (!this._nativeMode) return '';
      const d = this._diagData;
      const checks = d && Array.isArray(d.checks) ? d.checks : [];
      const badgeTxt = d
        ? (d.errors > 0
            ? `${d.errors} Error${d.errors === 1 ? '' : 's'} · ${d.warnings} Warn`
            : (d.warnings > 0 ? `${d.warnings} Warning${d.warnings === 1 ? '' : 's'}` : `All ${d.passed} Checks OK`))
        : 'Read-Only Self-Check & Redacted Export';
      const checksHtml = checks.length
        ? `<div class="diag-checks">${checks.map((c) => {
            const st = String(c.status || 'info');
            const ico = st === 'ok' ? '✓' : (st === 'error' ? '✕' : (st === 'warn' ? '⚠' : 'ℹ'));
            return `
              <div class="diag-row st-${this._escHtml(st)}">
                <div class="diag-row-top">
                  <span>${ico} ${this._escHtml(c.title || c.id)}</span>
                  <span style="font-size:10px;text-transform:uppercase;opacity:0.8;">${this._escHtml(st)}</span>
                </div>
                <div style="color:var(--giq-text-mid);margin-top:2px;">${this._escHtml(c.detail || '')}</div>
                ${c.action_hint ? `<div class="diag-hint">💡 ${this._escHtml(c.action_hint)}</div>` : ''}
              </div>
            `;
          }).join('')}</div>`
        : '';
      return `
        <div class="diag-panel">
          <div class="diag-head">
            <div>
              <div class="diag-title">Health Check &amp; Debug Bundle</div>
              <div class="diag-sub">${this._escHtml(this._diagMsg || badgeTxt)}</div>
            </div>
            <div class="diag-btns">
              <button type="button" class="ac-btn" data-diag-check ${this._diagBusy ? 'disabled' : ''}>${this._diagBusy ? 'Working…' : 'Run Health Check'}</button>
              <button type="button" class="ac-btn" data-diag-test-alert ${this._diagBusy ? 'disabled' : ''}>Test Health Alert</button>
              <button type="button" class="ac-btn" data-diag-download ${this._diagBusy ? 'disabled' : ''}>Download Debug Bundle</button>
              <button type="button" class="ac-btn" style="border-color:rgba(56,189,248,0.45);color:#bae6fd;" data-diag-share ${this._diagBusy ? 'disabled' : ''}>Share to GitHub</button>
            </div>
          </div>
          ${this._diagShareMarkdown ? `
            <div style="margin-top:8px;padding:7px 9px;border-radius:8px;background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.25);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:11px;color:#e0f2fe;">
              <span>GitHub Diagnostics form opened — paste your bundle &amp; click Start discussion (triage bot replies automatically).</span>
              <button type="button" class="ac-btn" data-diag-copy-md>Copy Bundle Again</button>
            </div>
          ` : ''}
          ${checksHtml}
        </div>
      `;
    }

    _renderLiveLatestDecisionPeek() {
      if (!this._nativeMode) return '';
      const latest = (this._tlData && this._tlData.latest) || (this._wsMeta && this._wsMeta.latest_decision_event) || null;
      if (!latest || !latest.title) return '';
      const catLbl = { inverter: 'INV', ev: 'EV', phase_assist: 'PA', thermal: 'HP', loads: 'LOAD' }[latest.category] || 'SYS';
      const toneCls = latest.severity === 'danger' ? 'red' : (latest.severity === 'warn' ? 'amber' : (latest.severity === 'ok' ? 'green' : 'cyan'));
      return `
        <button type="button" class="tl-peek" data-tl-jump style="width:100%;display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:8px;padding:7px 11px;border-radius:10px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);color:var(--giq-text-mid);cursor:pointer;text-align:left;font:inherit;">
          <span style="display:flex;align-items:center;gap:7px;min-width:0;overflow:hidden;">
            <span class="mono" style="font-size:10.5px;color:var(--giq-text-mid);flex-shrink:0;">${this._escHtml(latest.time || '')}</span>
            <span class="${toneCls}" style="font-size:10px;font-weight:700;padding:1px 6px;border-radius:6px;background:rgba(255,255,255,0.06);flex-shrink:0;">${catLbl}</span>
            <span style="font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"><strong>${this._escHtml(latest.title)}</strong> · ${this._escHtml(latest.detail || '')}</span>
          </span>
          <span style="font-size:11px;color:rgba(255,255,255,0.45);flex-shrink:0;">Timeline ›</span>
        </button>
      `;
    }

    _renderDecisionTimelineDrawer() {
      if (!this._nativeMode) return '';
      const open = Boolean(this._tlDrawerOpen);
      const data = this._tlData || { events: [], total_24h: 0, counts: {} };
      const allEvents = Array.isArray(data.events) ? data.events : [];
      const cat = this._tlFilter || 'all';
      const filtered = cat === 'all' ? allEvents : allEvents.filter((e) => e && e.category === cat);
      const cats = [
        { k: 'all', l: 'All' },
        { k: 'inverter', l: 'Inverter' },
        { k: 'ev', l: 'EV' },
        { k: 'phase_assist', l: 'PhaseAssist' },
        { k: 'thermal', l: 'Thermal' },
        { k: 'loads', l: 'Loads' },
      ];
      const pillSummary = data.total_24h > 0
        ? `${data.total_24h} event${data.total_24h === 1 ? '' : 's'} (24h)`
        : 'Why Did GridIQ Do That?';
      const rowsHtml = filtered.length
        ? filtered.slice(0, 60).map((e) => {
            const c = e.severity === 'danger' ? '#FF5252' : (e.severity === 'warn' ? '#FFB300' : (e.severity === 'ok' ? '#00E676' : (e.severity === 'purple' ? '#CE93D8' : '#40C4FF')));
            const tag = { inverter: 'INVERTER', ev: 'EV', phase_assist: 'PHASEASSIST', thermal: 'THERMAL', loads: 'SMART LOADS' }[e.category] || 'SYSTEM';
            return `
              <div style="display:flex;gap:10px;padding:7px 2px;border-bottom:1px solid rgba(255,255,255,0.06);align-items:flex-start;">
                <span class="mono" style="font-size:11px;color:var(--giq-text-mid);min-width:58px;flex-shrink:0;">${this._escHtml(e.time || '')}</span>
                <div style="min-width:0;flex:1;">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span style="font-size:9.5px;font-weight:700;letter-spacing:0.4px;color:${c};background:rgba(255,255,255,0.06);padding:1px 6px;border-radius:5px;">${tag}</span>
                    <strong style="font-size:12px;color:var(--giq-text-mid);">${this._escHtml(e.title || '')}</strong>
                  </div>
                  <div style="font-size:11.5px;color:var(--giq-text-mid);margin-top:2px;line-height:1.35;">${this._escHtml(e.detail || '')}</div>
                </div>
              </div>
            `;
          }).join('')
        : `<div style="padding:12px 4px;font-size:12px;color:var(--giq-text-mid);">${this._tlLoading ? 'Loading 24h decision log…' : 'No transitions recorded in this category over the last 24 hours.'}</div>`;

      return `
        <div class="ctrl-acc ${open ? 'open' : ''}" style="margin:12px 0;">
          <button type="button" class="ctrl-acc-head" data-tl-toggle aria-expanded="${open ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">Decision Timeline (24h)</span>
              <span class="ctrl-acc-summary">${this._escHtml(pillSummary)}</span>
            </div>
            <span class="ctrl-acc-chev">${open ? '▴' : '▾'}</span>
          </button>
          ${open ? `
            <div class="ctrl-acc-body">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <div class="seg-group">
                  ${cats.map((c) => `<button type="button" class="seg-btn ${cat === c.k ? 'active' : ''}" data-tl-cat="${c.k}">${c.l}</button>`).join('')}
                </div>
                <div style="display:flex;gap:6px;">
                  <button type="button" class="seg-btn" data-tl-refresh>↻ Refresh</button>
                  <button type="button" class="seg-btn" data-tl-clear>Clear</button>
                </div>
              </div>
              <div style="max-height:320px;overflow-y:auto;">${rowsHtml}</div>
            </div>
          ` : ''}
        </div>
      `;
    }

    _renderPlanOverrideBanner() {
      const ov = this._getActivePlanOverride();
      if (!ov) return '';
      const endsTxt = ov.ends_label ? `Ends ${ov.ends_label}` : '';
      const remTxt = ov.remaining_label ? ` (${ov.remaining_label})` : '';
      return `
        <div class="ov-banner">
          <div class="ov-banner-left">
            <span class="ov-banner-ico">${this._escHtml(ov.icon || '⏱️')}</span>
            <div>
              <div class="ov-banner-title">Timed Override: ${this._escHtml(ov.label || ov.preset)} · ${this._escHtml(endsTxt + remTxt)}</div>
              <div class="ov-banner-sub">${this._escHtml(ov.summary || '')} · Auto-reverts to Auto when timer finishes.</div>
            </div>
          </div>
          <button type="button" class="ov-cancel-btn" data-ov-clear ${this._ovBusy ? 'disabled' : ''}>${this._ovBusy ? 'Clearing…' : 'Cancel Override'}</button>
        </div>
      `;
    }

    _renderPlanOverrideDrawer() {
      if (!this._nativeMode) return '';
      const activeOv = this._getActivePlanOverride();
      const open = Boolean(this._ovDrawerOpen);
      const sel = this._ovPreset || 'storm_prep';
      const ogMode = this._getOffGridMeta().enabled;
      const presets = [
        { k: 'storm_prep', ico: '⛈️', name: 'Storm Prep', hint: '100% chg · 80% res', defDur: '12' },
        { k: 'guests_high_load', ico: '🏠', name: 'High-Load Day', hint: '+25% load buffer', defDur: 'midnight' },
        { k: 'holiday_away', ico: '✈️', name: 'Holiday Away', hint: ogMode ? '50% load · save fuel' : '50% load · full arb', defDur: '72' },
        ...(ogMode ? [] : [{ k: 'hold_no_export', ico: '🛡️', name: 'Hold Battery', hint: 'Pause export (0 kW)', defDur: '6' }]),
        { k: 'timed_boost', ico: '⚡', name: 'Timed Boost', hint: ogMode ? '1-off gen / chg' : '1-off chg / export', defDur: '2' },
      ];
      const durPills = sel === 'holiday_away'
        ? [
            { v: '24', l: '24h' },
            { v: '72', l: '3 Days' },
            { v: '168', l: '7 Days' },
            { v: '336', l: '14 Days' },
          ]
        : [
            { v: '2', l: '2h' },
            { v: '6', l: '6h' },
            { v: '12', l: '12h' },
            { v: 'midnight', l: 'Midnight' },
            { v: '24', l: '24h' },
          ];
      const pillSummary = activeOv
        ? `${activeOv.short_label || activeOv.label} · ${activeOv.remaining_label || ''}`
        : 'Storm · Guests · Holiday · Hold';

      return `
        <div class="ctrl-acc ${open ? 'open' : ''}" style="margin-top:10px;">
          <button type="button" class="ctrl-acc-head" data-ov-toggle aria-expanded="${open ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">Quick Plan Overrides (Timed)</span>
              <span class="ctrl-acc-summary ${activeOv ? 'warn' : ''}">${this._escHtml(pillSummary)}</span>
            </div>
            <span class="ctrl-acc-chev">${open ? '▴' : '▾'}</span>
          </button>
          ${open ? `
            <div class="ctrl-acc-body">
              <div class="ov-preset-grid">
                ${presets.map((p) => `
                  <button type="button" class="ov-preset-btn ${sel === p.k ? 'active' : ''}" data-ov-preset="${p.k}" data-ov-defdur="${p.defDur}">
                    <span class="ov-preset-name">${p.ico} ${p.name}</span>
                    <span class="ov-preset-hint">${p.hint}</span>
                  </button>
                `).join('')}
              </div>
              <div class="ov-dur-row">
                <span style="font-size:11px;color:var(--giq-text-mid);font-weight:600;">Duration:</span>
                <div class="seg-group">
                  ${durPills.map((d) => `<button type="button" class="seg-btn ${String(this._ovDuration) === d.v ? 'active' : ''}" data-ov-dur="${d.v}">${d.l}</button>`).join('')}
                </div>
              </div>
              ${sel === 'storm_prep' ? `
                <div class="sliders-grid-2" style="margin-bottom:8px;">
                  <div class="ctrl-box no-mb"><div class="slider-top"><span class="ctrl-label">Charge Target</span><span class="slider-val cyan">${Number(this._ovTargetSoc).toFixed(0)}%</span></div><input type="range" min="60" max="100" step="5" value="${this._ovTargetSoc}" data-ov-slider="target" /></div>
                  <div class="ctrl-box no-mb"><div class="slider-top"><span class="ctrl-label">Backup Reserve Floor</span><span class="slider-val amber">${Number(this._ovReserveSoc).toFixed(0)}%</span></div><input type="range" min="50" max="100" step="5" value="${this._ovReserveSoc}" data-ov-slider="reserve" /></div>
                </div>
              ` : ''}
              ${sel === 'timed_boost' ? `
                <div class="ov-dur-row">
                  <span style="font-size:11px;color:var(--giq-text-mid);font-weight:600;">Action:</span>
                  <div class="seg-group">
                    <button type="button" class="seg-btn ${this._ovBoostAction === 'charge' ? 'active' : ''}" data-ov-action="charge">Charge to ${Number(this._ovTargetSoc).toFixed(0)}%</button>
                    <button type="button" class="seg-btn ${this._ovBoostAction === 'export' ? 'active' : ''}" data-ov-action="export">Export to ${Number(this._ovReserveSoc).toFixed(0)}%</button>
                  </div>
                </div>
                <div class="ctrl-box no-mb" style="margin-bottom:8px;">
                  <div class="slider-top"><span class="ctrl-label">${this._ovBoostAction === 'export' ? 'Export Reserve Floor' : 'Charge Target SoC'}</span><span class="slider-val cyan">${Number(this._ovBoostAction === 'export' ? this._ovReserveSoc : this._ovTargetSoc).toFixed(0)}%</span></div>
                  <input type="range" min="${this._ovBoostAction === 'export' ? 10 : 30}" max="${this._ovBoostAction === 'export' ? 90 : 100}" step="5" value="${this._ovBoostAction === 'export' ? this._ovReserveSoc : this._ovTargetSoc}" data-ov-slider="${this._ovBoostAction === 'export' ? 'reserve' : 'target'}" />
                </div>
              ` : ''}
              <div class="wi-action-row" style="margin-top:6px;">
                <button type="button" class="wi-run-btn" data-ov-activate ${this._ovBusy ? 'disabled' : ''}>${this._ovBusy ? 'Activating…' : 'Activate Timed Override'}</button>
                ${activeOv ? `<button type="button" class="ov-cancel-btn" data-ov-clear ${this._ovBusy ? 'disabled' : ''}>Cancel Active</button>` : ''}
              </div>
              ${this._ovStatusMsg ? `<div class="diag-strip" style="margin-top:6px;"><span>${this._escHtml(this._ovStatusMsg)}</span></div>` : ''}
            </div>
          ` : ''}
        </div>
      `;
    }

    _kioskHideHpBox() {
      return Boolean(this._kioskMode && Array.isArray(this._kioskSiblings) && this._kioskSiblings.includes('thermal'));
    }

    _kioskHideEvBox() {
      return Boolean(this._kioskMode && Array.isArray(this._kioskSiblings) && this._kioskSiblings.includes('ev'));
    }

    _isVisualOnHwMode() {
      const autoBoxedTablet = !this._kioskMulti && this._cardWidthPx >= 640;
      return this._visualLayout === 'onhw' || (this._visualLayout === 'auto' && this._cardWidthMode !== 'wide' && !autoBoxedTablet);
    }

    _syncVisualResponsiveClasses() {
      const rootEl = this.shadowRoot && this.shadowRoot.querySelector('.gvis-root');
      const layoutBtn = this.shadowRoot && this.shadowRoot.querySelector('[data-vis-layout-cycle]');
      const layoutLabels = { auto: '⊞ Auto', boxed: '⊞ Boxed', onhw: '◎ On-HW' };
      if (layoutBtn) {
        layoutBtn.textContent = layoutLabels[this._visualLayout] || '⊞ Auto';
        layoutBtn.style.display = (this._activeTab === 'live' && this._liveView === 'visual') ? '' : 'none';
      }
      this.shadowRoot && this.shadowRoot.querySelectorAll('[data-live-view]').forEach((b) => {
        b.classList.toggle('active', b.dataset.liveView === this._liveView);
      });
      const vwWrap = this.shadowRoot && this.shadowRoot.querySelector('[data-live-view-wrap]');
      if (vwWrap) vwWrap.style.display = this._activeTab === 'live' ? '' : 'none';
      const ctrlsBar = this.shadowRoot && this.shadowRoot.querySelector('[data-live-ctrls-bar]');
      const stPill = this.shadowRoot && this.shadowRoot.querySelector('[data-live-status-pill]');
      const stTxt = this.shadowRoot && this.shadowRoot.querySelector('[data-live-status-txt]');
      if (ctrlsBar) ctrlsBar.style.display = this._activeTab === 'live' ? '' : 'none';
      if (stPill && stTxt) {
        const showPill = this._activeTab === 'live' && this._cardWidthMode !== 'wide';
        stPill.style.display = showPill ? 'inline-flex' : 'none';
        if (showPill) {
          const rawDbg = String(this._attr('dispatcher_sensor', 'debug_status', '') || '').trim();
          const rawMode = String(this._attr('dispatcher_sensor', 'mode', '') || '').trim();
          const rawState = this._str('dispatcher_sensor', '');
          const cleanModeLabel = (() => {
            if (rawDbg && !/^[-+]?\d+(?:\.\d+)?$/.test(rawDbg)) {
              const stripped = rawDbg.split('(')[0].replace(/^on[- ]grid[,:]?\s*/i, '').trim();
              const base = stripped || rawDbg.split('(')[0].trim() || 'Self-Use';
              return base.replace(/\b\w/g, (c) => c.toUpperCase());
            }
            if (rawMode && !/^[-+]?\d+(?:\.\d+)?$/.test(rawMode)) {
              return rawMode.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
            }
            if (rawState && !/^[-+]?\d+(?:\.\d+)?$/.test(rawState)) return rawState;
            return 'Self-Use';
          })();
          const socSt = this._st('battery_soc');
          const socVal = (socSt && socSt.state !== 'unknown' && socSt.state !== 'unavailable') ? `${this._num('battery_soc', 0).toFixed(0)}% SoC` : '';
          const sh = this._getShadowModeState ? this._getShadowModeState() : null;
          const lblParts = [sh && sh.active ? 'Shadow Mode' : cleanModeLabel, socVal].filter(Boolean);
          const fullPillTxt = lblParts.join(' · ');
          stTxt.textContent = fullPillTxt;
          stPill.title = fullPillTxt;
        }
      }

      if (!rootEl) return;
      const wm = this._cardWidthMode || 'wide';
      const isOnHw = this._isVisualOnHwMode();
      rootEl.classList.toggle('gvis-w-wide', wm === 'wide');
      rootEl.classList.toggle('gvis-w-col', wm === 'col');
      rootEl.classList.toggle('gvis-w-mob', wm === 'mob');
      rootEl.classList.toggle('gvis-mode-onhw', isOnHw);
      rootEl.classList.toggle('gvis-mode-boxed', !isOnHw);

      const pins = rootEl.querySelector('[data-gvis="pins"]');
      if (pins) pins.style.display = isOnHw ? '' : 'none';
      const gLbl = rootEl.querySelector('[data-gvis="grid-lbl"]');
      if (gLbl) gLbl.style.display = isOnHw ? 'none' : '';
      const iPill = rootEl.querySelector('[data-gvis="island-pill"]');
      if (iPill) iPill.style.display = isOnHw ? 'none' : '';

      // Zero-gap unified 2-column grid span balancing for HA Col Boxed mode (all 8 possible cards merged)
      const sideIds = ['box-brain', 'box-solar', 'box-ev', 'box-load', 'box-savings', 'box-battery', 'box-grid', 'box-hp'];
      const sideEls = sideIds.map((k) => rootEl.querySelector(`[data-gvis="${k}"]`)).filter(Boolean);
      sideEls.forEach((el) => el.classList.remove('gvis-span-full'));
      const visSide = sideEls.filter((el) => !el.classList.contains('gvis-hidden'));
      if (visSide.length % 2 === 1) visSide[visSide.length - 1].classList.add('gvis-span-full');

      this._scheduleVisualViewportFit();
    }

    _scheduleVisualViewportFit() {
      if (typeof requestAnimationFrame !== 'function') {
        this._syncVisualViewportFit();
        return;
      }
      if (this._vpRaf) return;
      this._vpRaf = requestAnimationFrame(() => {
        this._vpRaf = null;
        this._syncVisualViewportFit();
      });
    }

    _syncVisualViewportFit() {
      if (!this.shadowRoot || this._activeTab !== 'live' || this._liveView !== 'visual') return;
      const cardEl = this.shadowRoot.querySelector('.card');
      const rootEl = this.shadowRoot.querySelector('.gvis-root');
      const stageEl = rootEl && rootEl.querySelector('[data-gvis="stage"]');
      const canvasEl = rootEl && rootEl.querySelector('[data-gvis="canvas"]');
      if (!cardEl || !rootEl || !stageEl) return;

      const isOnHw = this._isVisualOnHwMode();
      const cardRect = cardEl.getBoundingClientRect();
      const winH = typeof window !== 'undefined' ? window.innerHeight : 0;
      const shouldFit =
        this._fitViewport === true ||
        (this._fitViewport === 'auto' &&
          this._cardWidthMode === 'wide' &&
          winH >= 520 &&
          cardRect.top < 160);

      if (shouldFit && winH > 0) {
        const cardStyle = typeof getComputedStyle === 'function' ? getComputedStyle(cardEl) : null;
        const padV = cardStyle
          ? (parseFloat(cardStyle.paddingTop) || 0) + (parseFloat(cardStyle.paddingBottom) || 0)
          : (this._kioskMode ? 20 : 36);
        const headerEl = this.shadowRoot.querySelector('.header');
        const headerH = (headerEl && !this._kioskMode) ? (headerEl.getBoundingClientRect().height + 16) : 0;
        const bodyEl = this.shadowRoot.querySelector('.card-body');
        let extraChromeH = 0;
        if (bodyEl) {
          Array.from(bodyEl.children).forEach((ch) => {
            if (ch !== rootEl) extraChromeH += ch.getBoundingClientRect().height + 8;
          });
        }
        let visSiblingsH = 0;
        let visSiblingCount = 0;
        Array.from(rootEl.children).forEach((ch) => {
          if (ch.classList.contains('gvis-bento')) return;
          const h = ch.getBoundingClientRect().height;
          if (h > 0) {
            visSiblingsH += h;
            visSiblingCount += 1;
          }
        });
        const gapsH = visSiblingCount * 10;
        const availH = Math.max(320, winH - Math.max(0, cardRect.top) - 14);
        const rawStageH = availH - padV - headerH - extraChromeH - visSiblingsH - gapsH;
        const stageW = stageEl.getBoundingClientRect().width || Math.max(300, cardRect.width - 480);
        const maxRatioH = Math.round(stageW * (isOnHw ? 0.82 : 0.72));
        const targetH = Math.max(250, Math.min(Math.floor(rawStageH), maxRatioH));

        rootEl.classList.add('gvis-fit-vp');
        if (Math.abs(targetH - this._lastStageFitH) >= 4) {
          this._lastStageFitH = targetH;
          rootEl.style.setProperty('--gvis-stage-h', `${targetH}px`);
        }
      } else {
        rootEl.classList.remove('gvis-fit-vp');
        if (this._lastStageFitH !== 0) {
          this._lastStageFitH = 0;
          rootEl.style.removeProperty('--gvis-stage-h');
        }
      }

      // Size inner 4:3 .gvis-canvas + compute tight yellow-box auto-fill scale across every width
      if (canvasEl) {
        const sRect = stageEl.getBoundingClientRect();
        if (sRect.width > 40 && sRect.height > 40) {
          const cw = Math.min(sRect.width, sRect.height * (4 / 3));
          const ch = cw * (3 / 4);
          const dimKey = `${Math.round(cw)}x${Math.round(ch)}`;
          if (dimKey !== this._lastCanvasDims) {
            this._lastCanvasDims = dimKey;
            canvasEl.style.width = `${cw.toFixed(1)}px`;
            canvasEl.style.height = `${ch.toFixed(1)}px`;
          }
          if (!isOnHw) {
            // Visible house + conduit tight bounds in 1152x864 SVG viewBox: 677 x 490
            const pxPerU = cw / 1152;
            const scaleW = (sRect.width * 0.95) / (677 * pxPerU);
            const scaleH = (sRect.height * 0.95) / (490 * pxPerU);
            const boxScale = Math.max(1.25, Math.min(1.85, Math.min(scaleW, scaleH)));
            const scaleStr = boxScale.toFixed(3);
            if (scaleStr !== this._lastBoxScale) {
              this._lastBoxScale = scaleStr;
              rootEl.style.setProperty('--gvis-box-scale', scaleStr);
            }
          }
        }
      }
    }

    _getVisualHomeTelemetry() {
      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const gridPos = this._getGridModeInt();
      const isOffGrid = supportsIsland && gridPos === 2;
      const feats = (this._wsMeta && this._wsMeta.features) || {};

      // Hardware capability gating (controls both 3D WebP layers AND cards/nodes!)
      const hasSolar = Boolean(this._st('pv_power') || this._st('pv_daily') || this._isSolcastEnabled());
      const hasEv = Boolean(feats.ev || this._st('ev_power') || this._st('ev_status_sensor'));
      const hasHp = Boolean(feats.heat_pump || this._st('heat_pump_power'));
      const slSt = this._st('smart_loads_status');
      const slAttrs = (slSt && slSt.attributes) || (this._wsMeta && this._wsMeta.smart_loads) || {};
      const slCount = Number(slAttrs.configured_count || 0);
      const hasSmartLoads = slCount > 0;

      // Live power flows (signed conventions match Classic Live tab)
      const pvKw = Math.max(0, this._readKw('pv_power'));
      const battKw = this._readBatteryPowerKw(); // >0 charging, <0 discharging
      const gridKw = this._readKw('grid_power');    // <0 export, >0 import
      const evKw = Math.max(0, this._readKw('ev_power'));
      const hpKw = Math.max(0, this._readKw('heat_pump_power'));
      const demand = this._getDemandBreakdown();

      // Battery & 48h Plan target
      const variance = this._getBatteryVariance();
      const soc = variance.actualSoc;
      const hasSoc = soc !== null;
      const capKwh = this._getEffectiveBatteryCapacityKwh();
      const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
      const hasPlan = variance.planSocNow !== null;
      const planSoc = hasPlan ? Math.min(100, Math.max(0, variance.planSocNow)) : null;
      const battDelta = hasSoc && hasPlan ? variance.deltaPct : 0;
      const battPaceCls = variance.status === 'ahead' ? 'ahead' : (variance.status === 'behind' ? 'behind' : 'ontrack');
      const battPaceTxt = (hasSoc && hasPlan)
        ? (variance.status === 'ahead'
          ? `▲ +${Math.abs(battDelta).toFixed(0)}% ahead`
          : (variance.status === 'behind' ? `▼ -${Math.abs(battDelta).toFixed(0)}% behind` : '● On track'))
        : '';
      const battPlanSub = (hasSoc && hasPlan)
        ? `${battPaceTxt} vs ${planSoc.toFixed(0)}% plan`
        : (battKw > 0.03 ? 'Charging' : (battKw < -0.03 ? 'Discharging' : 'Idle'));
      const battValTxt = hasSoc
        ? `${soc.toFixed(0)}%${Math.abs(battKw) >= 0.03 ? ` · ${battKw > 0 ? '+' : ''}${battKw.toFixed(1)} kW` : ''}`
        : '—%';
      const battTag = battKw > 0.03 ? 'CHARGING' : (battKw < -0.03 ? 'SUPPLYING' : (hasSoc && soc >= 98 ? 'FULL' : 'HOLD'));
      const battTagCls = battKw > 0.03 ? 'green' : (battKw < -0.03 ? 'purple' : '');

      // Solar & Forecast pace
      const solar = this._getSolarBreakdown();
      const pvDaily = solar.pvDaily;
      const solDamp = this._getSolarDampingSnapshot();
      const obsCells = Number((solDamp.sky_map && solDamp.sky_map.observed_cells) || 0);
      const totCells = Number((solDamp.sky_map && solDamp.sky_map.total_cells) || 84);
      const solDeltaPct = (solar.solcastEnabled && solar.expectedToNow !== null && solar.expectedToNow > 0.15)
        ? ((pvDaily - solar.expectedToNow) / solar.expectedToNow) * 100
        : null;
      const solDeltaShort = solDeltaPct !== null ? `${solDeltaPct >= 0 ? '▲ +' : '▼ '}${solDeltaPct.toFixed(0)}%` : '';
      const solDeltaCls = solDeltaPct === null ? '' : (solDeltaPct >= -5 ? 'good' : 'warn');
      const solPaceCls = solDeltaPct === null ? 'ontrack' : (solDeltaPct >= 5 ? 'ahead' : (solDeltaPct <= -10 ? 'behind' : 'ontrack'));
      const solPaceTxt = solDeltaPct !== null ? `${solDeltaPct >= 0 ? '▲ +' : '▼ '}${solDeltaPct.toFixed(0)}% vs ${solar.providerLabel || 'Forecast'}` : '';
      const activeFactors = (Array.isArray(solDamp.factors) ? solDamp.factors : []).filter((v) => Number.isFinite(v) && v > 0 && v < 1.5);
      const dampAvg = activeFactors.length ? (activeFactors.reduce((a, b) => a + b, 0) / activeFactors.length) : 1.0;
      const solDetail = solar.forecastTomorrow !== null
        ? `Tomorrow ${solar.forecastTomorrow.toFixed(1)} kWh · Sky Map ${obsCells}/${totCells} (avg ${dampAvg.toFixed(2)})`
        : `Sky Map ${obsCells}/${totCells} cells · Peak hr ${solar.peakHourKwh.toFixed(1)} kWh`;
      const solTag = pvKw > 2.5 ? 'PEAK PV' : (pvKw > 0.05 ? 'GENERATING' : 'IDLE');

      // Load Pace vs 35d baseline
      const pace = this._getEnergyPaceSummary();
      const loadRatio = (pace.predUsageToNow > 0.25 && pace.actUsageToNow >= 0) ? (pace.actUsageToNow / pace.predUsageToNow) : null;
      const loadDiffPct = loadRatio !== null ? (loadRatio - 1) * 100 : null;
      const loadPaceTxt = loadRatio !== null ? `${loadRatio.toFixed(2)}×` : '—';
      const loadDeltaTxt = loadDiffPct !== null ? `(${loadDiffPct >= 0 ? '+' : ''}${loadDiffPct.toFixed(0)}%)` : '';
      const loadDeltaCls = loadDiffPct === null ? '' : (loadDiffPct <= 8 ? 'good' : 'warn');

      // Grid & Rates
      const importDaily = this._st('grid_import_daily') ? Math.max(0, this._num('grid_import_daily', 0)) : null;
      const exportDaily = this._st('grid_export_daily') ? Math.max(0, this._num('grid_export_daily', 0)) : (Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0);
      const rawImpRate = this._num('active_import_rate', NaN);
      const impRateP = Number.isFinite(rawImpRate) ? (Math.abs(rawImpRate) > 0 && Math.abs(rawImpRate) < 1 ? rawImpRate * 100 : rawImpRate) : null;
      const rawExpRate = this._st('active_export_rate') ? this._num('active_export_rate', 0) : Number(this._attr('dispatcher_sensor', 'current_agile_export_rate_p', 0)) || 0;
      const expRateP = Math.abs(rawExpRate) > 0 && Math.abs(rawExpRate) < 1 ? rawExpRate * 100 : rawExpRate;
      const isExporting = !isOffGrid && gridKw < -0.05;
      const gridFlow = this._formatGridFlow(gridKw);

      // PhaseAssist telemetry
      const paSt = this._st('phase_assist_status');
      const paAttrs = (paSt && paSt.attributes) || (this._wsMeta && this._wsMeta.phase_assist) || {};
      const paTier = Number(paAttrs.active_tier || 0) || 0;
      const isThreePhase = Boolean(feats.three_phase !== undefined ? feats.three_phase : true);
      const maxPhaseKwRaw = isThreePhase
        ? Math.max(Math.abs(this._readKw('phase_l1')), Math.abs(this._readKw('phase_l2')), Math.abs(this._readKw('phase_l3')))
        : Math.abs(demand.totalKw);
      const maxPhaseKw = Number(paAttrs.max_grid_phase_kw) > 0 ? Number(paAttrs.max_grid_phase_kw) : maxPhaseKwRaw;
      const softPhaseKw = Number(paAttrs.fuse_soft_phase_kw) > 0 ? Number(paAttrs.fuse_soft_phase_kw) : null;
      const phaseSub = softPhaseKw
        ? `Max phase: ${maxPhaseKw.toFixed(1)} / ${softPhaseKw.toFixed(1)} kW`
        : `House load: ${demand.totalKw.toFixed(1)} kW`;

      // EV & 3D Wallbox LED
      const evSt = this._st('ev_status_sensor');
      const evAttrs = (evSt && evSt.attributes) || {};
      const evStatus = evSt && evSt.state ? String(evSt.state) : (evKw > 0.1 ? 'Charging' : 'Standby');
      const evConnected = Boolean(evAttrs.charger_connected);
      const evVehName = String(evAttrs.detected_vehicle_name || '');
      const evSoc = Number.isFinite(Number(evAttrs.vehicle_soc_pct)) ? Number(evAttrs.vehicle_soc_pct) : null;
      const evTgt = Number.isFinite(Number(evAttrs.vehicle_target_soc_pct)) ? Number(evAttrs.vehicle_target_soc_pct) : null;
      const evAmps = Number(evAttrs.target_amps || 0) || 0;
      const evThrottled = Boolean(evAttrs.throttled_by_phase_guard);
      const evInterlock = Boolean(evAttrs.islanded_ev_interlock_active);
      let wbLed = '#64748b';
      if (evInterlock || evStatus.toLowerCase().includes('waiting')) wbLed = '#a855f7';
      else if (evThrottled || paTier >= 1) wbLed = '#f59e0b';
      else if (evKw > 0.1 && impRateP !== null && impRateP <= 0) wbLed = '#22c55e';
      else if (evKw > 0.1) wbLed = '#38bdf8';
      const evTag = evKw > 0.1 ? (evThrottled ? 'PA THROTTLE' : 'CHARGING') : (evConnected ? 'PLUGGED IN' : 'STANDBY');
      const evTagCls = evThrottled ? 'amber' : (evKw > 0.1 ? '' : (evConnected ? 'purple' : ''));
      const evShortSub = evSoc !== null
        ? `${evSoc.toFixed(0)}%${evTgt ? ` → ${evTgt.toFixed(0)}%` : ''}${evAmps > 0 ? ` · ${evAmps}A` : ''}`
        : (evKw > 0.1 && evAmps > 0 ? `${evAmps}A active` : (evConnected ? 'Connected' : 'Unplugged'));
      const evLongSub = [
        evVehName && evVehName !== 'Disconnected' ? evVehName : null,
        evSoc !== null ? `${evSoc.toFixed(0)}%${evTgt ? ` → ${evTgt.toFixed(0)}%` : ''}` : null,
        evAmps > 0 ? `${evAmps}A` : evStatus,
      ].filter(Boolean).join(' · ') || 'Plug in to charge automatically';

      // Heat Pump & Fan RPM
      const dhwTemp = this._st('dhw_cylinder_temp') ? this._num('dhw_cylinder_temp', NaN) : NaN;
      const inTemp = this._st('indoor_temp') ? this._num('indoor_temp', NaN) : NaN;
      const tgtTemp = this._st('active_target_temp') ? this._num('active_target_temp', NaN) : NaN;
      const hpRunning = hasHp && hpKw > 0.15;
      const fanDurSec = hpRunning ? Math.max(0.32, Math.min(1.25, 1.55 - hpKw * 0.43)) : 0;
      const hpTag = hpRunning ? (hpKw >= 2.2 ? 'BOOSTING' : 'RUNNING') : 'IDLE';
      const hpShortSub = Number.isFinite(dhwTemp)
        ? `DHW ${dhwTemp.toFixed(0)}°C`
        : (Number.isFinite(inTemp) ? `In ${inTemp.toFixed(1)}°C` : hpTag);
      const hpLongParts = [];
      if (Number.isFinite(inTemp)) hpLongParts.push(`In ${inTemp.toFixed(1)}°C${Number.isFinite(tgtTemp) ? ` / ${tgtTemp.toFixed(1)}°C` : ''}`);
      if (Number.isFinite(dhwTemp)) hpLongParts.push(`DHW ${dhwTemp.toFixed(0)}°C`);
      const hpDetail = hpLongParts.join(' · ') || (hpRunning ? 'Active heating / DHW load' : 'Standby');

      // Smart Loads
      const slShedCount = Number(slAttrs.shed_count || 0) || 0;
      const slDumpCount = Number(slAttrs.dump_count || 0) || 0;
      const slShedKw = Number(slAttrs.shed_power_kw || 0) || 0;
      const slBreakevenP = Number(slAttrs.dump_breakeven_export_p || 0) || 0;
      const slReason = String(slAttrs.dump_mode_reason || '');
      const slStatus = String(slAttrs.status || (slCount > 0 ? `Standby (${slCount})` : 'Off'));
      const slActive = slShedCount > 0 || slDumpCount > 0;
      const slShortVal = slShedCount > 0 ? `Shed (${slShedCount})` : (slDumpCount > 0 ? `Dumping (${slDumpCount})` : 'Standby');
      const slShortSub = slShedCount > 0
        ? `-${slShedKw.toFixed(1)} kW relieved`
        : (slDumpCount > 0 ? (slReason || 'Surplus active') : `${slCount} load${slCount === 1 ? '' : 's'} ready`);
      const slDot = slShedCount > 0 ? '#f59e0b' : (slDumpCount > 0 ? '#22c55e' : '#64748b');
      const slDetail = slBreakevenP > 0 ? `Dump breakeven: ${slBreakevenP.toFixed(2)}p/kWh` : 'Per-phase shed & surplus dump';
      const slTagCls = slShedCount > 0 ? 'amber' : (slDumpCount > 0 ? 'green' : '');

      // Savings — matches Rates tab "30D GRIDIQ GAIN (VS BASIC TIMER)" to the penny
      const ledger = this._getSavingsLedgerState();
      const shadowActive = Boolean(this._getShadowModeState().active);
      const timerAttr = this._attr('verified_30d_savings', 'gridiq_gain_vs_basic_timer_30d_gbp', null);
      const saved30d = timerAttr !== null
        ? Number(timerAttr)
        : (this._st('verified_30d_savings')
          ? this._num('verified_30d_savings', 0)
          : Number(ledger.gridiq_gain_vs_basic_timer_30d_gbp ?? ledger.gridiq_gain_vs_self_use_30d_gbp ?? 0));
      const stdAttr = this._attr('verified_30d_savings', 'total_savings_vs_standard_tariff_30d_gbp', null);
      const stdSaved30d = stdAttr !== null
        ? Number(stdAttr)
        : Number(ledger.total_savings_vs_standard_tariff_30d_gbp ?? 0);
      const legacyTimer30d = Number(this._attr('verified_30d_savings', 'basic_timer_legacy_days_30d', ledger.basic_timer_legacy_days_30d ?? 0));
      const shadowPot30d = Number(ledger.shadow_potential_30d_gbp || 0);
      const showShadowPot = shadowActive && Math.abs(saved30d) < 0.01 && shadowPot30d > 0.01;
      const savMain = showShadowPot
        ? this._formatSignedMoney(shadowPot30d, 2, true)
        : this._formatSignedMoney(saved30d, 2, true);
      const savLbl = showShadowPot
        ? 'SHADOW POT.'
        : (legacyTimer30d > 0 ? 'VS TIMER* · 30D' : 'VS TIMER · 30D');
      const netToday = this._num('net_cost_today', 0);
      const predEndNet = this._getActiveEstimatedTodayNetGbp();
      const savSub = `Today: ${this._formatSignedGBP(netToday)} · Est. End: ${this._formatSignedGBP(predEndNet)}`;
      const savTip = showShadowPot
        ? `Shadow Mode 30d estimated potential: ${this._formatSignedMoney(shadowPot30d, 2, true)}`
        : `30d GridIQ Gain vs Basic Off-Peak Timer: ${savMain}${legacyTimer30d > 0 ? ` (${legacyTimer30d} pre-upgrade day* uses Self-Use)` : ''} · Total vs Standard Tariff (No Solar/No Battery): ${this._formatSignedMoney(stdSaved30d, 2, true)}`;

      // Brain summary
      const debugStatus = this._attr('dispatcher_sensor', 'debug_status', 'Standing By');
      const decisionSummary = String(this._attr('dispatcher_sensor', 'decision_summary', ''));
      const runwayHrs = this._attr('dispatcher_sensor', 'runway_hours_remaining', null);
      const runwayTarget = this._attr('dispatcher_sensor', 'runway_horizon_target', '');
      const brain = this._buildBrainSummary(debugStatus, decisionSummary, runwayHrs, runwayTarget);
      const _rawDbgStr = String(debugStatus || '').trim();
      let brainTag = 'AUTO';
      if (isOffGrid) {
        brainTag = 'ISLANDED';
      } else if (paTier >= 1) {
        brainTag = `PA TIER ${paTier}`;
      } else if (shadowActive || /^shadow\s*mode/i.test(_rawDbgStr)) {
        brainTag = 'SHADOW MODE';
      } else if (_rawDbgStr) {
        const _strippedDbg = _rawDbgStr.split('(')[0].replace(/^on[- ]grid[,:]?\s*/i, '').trim();
        const _cleanTag = (_strippedDbg || _rawDbgStr.split('(')[0].trim() || 'AUTO').toUpperCase();
        brainTag = _cleanTag.length > 18
          ? ((_cleanTag.slice(0, 18).replace(/\s+\S*$/, '').trim()) || _cleanTag.slice(0, 18))
          : _cleanTag;
      }
      const brainTagCls = isOffGrid ? 'purple' : (paTier >= 1 ? 'amber' : (impRateP !== null && impRateP <= 0 ? 'green' : ''));

      return {
        hasSolar, hasEv, hasHp, hasSmartLoads,
        isOffGrid, isExporting, paTier,
        pvKw, pvDaily, solar, solTag, solDeltaShort, solDeltaCls, solPaceCls, solPaceTxt, solDetail,
        battKw, soc, hasSoc, capKwh, floorPct, hasPlan, planSoc, battPaceCls, battPaceTxt, battPlanSub, battValTxt, battTag, battTagCls,
        gridKw, gridFlow, importDaily, exportDaily, impRateP, expRateP, maxPhaseKw, softPhaseKw, phaseSub,
        demand, loadPaceTxt, loadDeltaTxt, loadDeltaCls,
        evKw, evStatus, evConnected, evTag, evTagCls, evShortSub, evLongSub, wbLed,
        hpKw, hpRunning, fanDurSec, hpTag, hpShortSub, hpDetail,
        slCount, slStatus, slActive, slShedCount, slDumpCount, slShortVal, slShortSub, slDot, slDetail, slTagCls,
        savMain, savLbl, savSub, savTip,
        brain, brainTag, brainTagCls,
      };
    }

    _buildVisualAlertsHtml() {
      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const gridPos = this._getGridModeInt();
      const isOffGrid = supportsIsland && gridPos === 2;
      const dispSwitchSt = this._st('dispatcher_enable');
      const hasValidDispSwitch = Boolean(
        dispSwitchSt && !['unknown', 'unavailable'].includes(String(dispSwitchSt.state).toLowerCase())
      );
      const dispatcherLive = this._isOn('dispatcher_enable');
      const activeMode = this._getActiveEssMode();
      const hwApplied = this._attr('dispatcher_sensor', 'hardware_applied', true);
      const reasonCode = String(this._attr('dispatcher_sensor', 'decision_reason_code', ''));
      const decisionSummary = String(this._attr('dispatcher_sensor', 'decision_summary', ''));
      const alerts = [];
      const _acDataLive = this._getScopedAdapterData(null);
      const _outInfo = _acDataLive.gridOutages || this._attr('dispatcher_sensor', 'grid_outage', null);
      if (_outInfo && typeof _outInfo === 'object' && _outInfo.banner_visible) {
        if (_outInfo.active && _outInfo.active_outage) {
          const ao = _outInfo.active_outage;
          alerts.push(`<div class="alert alert-red" data-open-outage-log style="cursor:pointer;"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Grid Power Outage Active — Battery Backup (${this._escHtml(ao.duration_label || '0s')})</div><div class="alert-sub">${this._escHtml(ao.trigger_state || 'Utility grid lost')} · ${Number(ao.backed_up_kwh || 0).toFixed(2)} kWh backed up · Holding Self-Use &amp; EV paused · Tap to view 90-day log.</div></div></div>`);
        } else if (_outInfo.last_outage) {
          const lo = _outInfo.last_outage;
          const socTxt = (lo.start_soc_pct != null && lo.end_soc_pct != null) ? ` · SoC ${Number(lo.start_soc_pct).toFixed(0)}%→${Number(lo.end_soc_pct).toFixed(0)}%` : '';
          alerts.push(`<div class="alert alert-amber" data-open-outage-log style="cursor:pointer;"><div class="alert-dot"></div><div class="alert-body" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;width:100%;"><div><div class="alert-title">Grid Outage Protected · ${this._escHtml(lo.start_label || '')} (${this._escHtml(lo.duration_label || '')})</div><div class="alert-sub">${Number(lo.backed_up_kwh || 0).toFixed(2)} kWh backed up${socTxt} · ${Number(_outInfo.count_90d || 1)} in 90d · Tap to view 90-day log.</div></div><button type="button" class="ac-btn" data-outage-dismiss="${this._escHtml(lo.id || '')}" style="flex-shrink:0;">Dismiss</button></div></div>`);
        }
      }
      if ((hasValidDispSwitch && !dispatcherLive) || activeMode === 'Stop') {
        alerts.push(`<div class="alert alert-red" data-action="resume-auto"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">GridIQ Control Stopped — Manual Mode Active</div><div class="alert-sub">Automated export and inverter switching are paused. Tap here to resume Auto.</div></div></div>`);
      } else if (hwApplied === false && reasonCode !== 'advisory_only' && reasonCode !== 'shadow_mode' && reasonCode !== 'read_only_no_control_entities' && !(this._config && this._config.monitor_only) && decisionSummary) {
        alerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Inverter Dispatch Notice</div><div class="alert-sub">${this._escHtml(decisionSummary)}</div></div></div>`);
      }
      const ogMeta = this._getOffGridMeta();
      if (ogMeta.enabled && ogMeta.gen) {
        if (ogMeta.gen.fault_active) {
          alerts.push(`<div class="alert alert-red" data-nav="controls"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Generator Start Fault — Retries Paused</div><div class="alert-sub">${this._escHtml(ogMeta.gen.fault_reason || 'Generator failed to produce power within 3 minutes of start command.')}</div></div></div>`);
        }
        if (ogMeta.gen.short_cycle_risk && ogMeta.gen.short_cycle_warning) {
          alerts.push(`<div class="alert alert-amber" data-nav="controls"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Generator Short-Cycle Advisory</div><div class="alert-sub">${this._escHtml(ogMeta.gen.short_cycle_warning)}</div></div></div>`);
        }
        if (ogMeta.gen.service_overdue || ogMeta.gen.service_due_soon) {
          const svcTitle = ogMeta.gen.service_overdue ? 'Generator Service / Oil Change Overdue' : 'Generator Service Coming Due';
          const svcSub = `${Number(ogMeta.gen.hours_since_service || 0).toFixed(1)} h / ${Number(ogMeta.gen.service_interval_hours || 100).toFixed(0)} h interval — tap to log completed maintenance.`;
          alerts.push(`<div class="alert alert-amber" data-nav="controls"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">${svcTitle}</div><div class="alert-sub">${svcSub}</div></div></div>`);
        }
      } else if (isOffGrid) {
        alerts.push(`<div class="alert alert-purple" data-nav="controls"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Off-Grid Idle Mode Active — Islanded (0 W)</div><div class="alert-sub">Grid breaker open to prevent peak bleed; auto-reconnects ahead of scheduled slots.</div></div></div>`);
      }
      return alerts.length ? `<div class="alerts-stack">${alerts.join('')}</div>` : '';
    }

    _renderVisualLiveTab() {
      const t = this._getVisualHomeTelemetry();
      const ogMeta = this._getOffGridMeta();
      const ogOn = ogMeta.enabled;
      const ogScene = ogMeta.scene;
      const ogGen = ogMeta.gen || {};
      const ogGenRunning = Boolean(ogGen.running);
      const ogGenKw = Number(ogGen.power_kw || 0);
      const ogGenStatus = String(ogGen.status || (ogGenRunning ? `Running (${ogGenKw.toFixed(1)} kW)` : 'Standby'));
      const ogGenSub = ogGen.bulk_cutoff_reason
        ? `${ogGen.bulk_cutoff_reason}${ogGen.next_run_time ? ` · Next ${ogGen.next_run_time}` : ''}`
        : `Rated ${Number(ogGen.rated_kw || 5).toFixed(1)} kW · ${ogGen.in_favourable_hours === false ? 'Quiet Hours' : 'Favourable Hours'}`;
      const isOnHw = this._isVisualOnHwMode();
      const wmCls = `gvis-w-${this._cardWidthMode || 'wide'}`;
      const modeCls = isOnHw ? 'gvis-mode-onhw' : 'gvis-mode-boxed';
      const solarNav = this._isSolcastEnabled() ? 'solar' : 'agenda';

      const socFillW = t.hasSoc ? Math.min(100, Math.max(0, t.soc)) : 0;
      const battF = t.hasSoc ? Math.max(0.06, Math.min(1, t.soc / 100)) : 0.06;
      const byL = (573 - (573 - 529) * battF).toFixed(1);
      const byR = (565 - (565 - 521) * battF).toFixed(1);
      const planF = t.hasPlan ? Math.max(0.06, Math.min(1, t.planSoc / 100)) : 0.5;
      const pyL = (573 - (573 - 529) * planF).toFixed(1);
      const pyR = (565 - (565 - 521) * planF).toFixed(1);

      const gridColor = t.isExporting ? '#22c55e' : '#38bdf8';
      const gridFilter = t.isExporting ? 'url(#gvisGlowGreen)' : 'url(#gvisGlowCyan)';
      const gridBoxCls = ogOn ? (ogGen.fault_active ? 'ac-amber' : (ogGenRunning ? 'ac-solar' : 'ac-island')) : (t.isOffGrid ? 'ac-island' : (t.isExporting ? 'ac-battery' : 'ac-cyan'));
      const gridTagTxt = ogOn ? (ogGen.fault_active ? 'START FAULT' : (ogGenRunning ? 'RUNNING' : (ogGen.in_favourable_hours === false ? 'QUIET HOURS' : 'STANDBY'))) : (t.isOffGrid ? 'RELAY OPEN' : (t.isExporting ? `EXPORT ${this._formatRateMinor(t.expRateP, 1)}` : (t.impRateP !== null ? `IMPORT ${this._formatRateMinor(t.impRateP, 1)}` : 'GRID')));
      const gridTagCls = ogOn ? (ogGen.fault_active ? 'amber' : (ogGenRunning ? 'amber' : 'purple')) : (t.isOffGrid ? 'purple' : (t.isExporting ? 'green' : ''));
      const gridValTxt = ogOn ? (ogGenRunning ? `${ogGenKw.toFixed(1)} kW · Generating` : ogGenStatus) : (t.isOffGrid ? '0 W · Islanded' : t.gridFlow.text);
      const gridShortVal = ogOn ? (ogGenRunning ? `${ogGenKw.toFixed(1)} kW` : '0 W') : (t.isOffGrid ? '0 W' : (Math.abs(t.gridKw) >= 1 ? `${Math.abs(t.gridKw).toFixed(1)} kW` : `${Math.round(Math.abs(t.gridKw) * 1000)} W`));
      const gridShortSub = ogOn ? ogGenStatus : (t.isOffGrid ? 'Islanded' : (t.isExporting ? `Export · ${this._formatRateMinor(t.expRateP, 1)}` : (t.impRateP !== null ? `Import · ${this._formatRateMinor(t.impRateP, 1)}` : 'On-Grid')));
      const nGridCls = ogOn ? (ogGenRunning ? 'c-solar' : 'c-island') : (t.isOffGrid ? 'c-island' : (t.isExporting ? 'c-battery' : 'c-cyan'));
      const nGridDotCol = ogOn ? (ogGenRunning ? '#f59e0b' : '#a855f7') : (t.isOffGrid ? '#a855f7' : gridColor);

      const solFlowDur = t.pvKw > 4 ? '1.1s' : '2.0s';
      const evFlowDur = t.evKw > 7 ? '1.0s' : '1.6s';
      const hpFlowDur = t.hpKw > 2.2 ? '1.1s' : '1.8s';
      const fanStyle = t.hpRunning ? `--gvis-fan-dur:${t.fanDurSec.toFixed(2)}s;` : '';
      const airStyle = t.hpRunning ? `--gvis-air-dur:${(t.fanDurSec * 2.1).toFixed(2)}s;` : '';

      const battShowFlow = Math.abs(t.battKw) >= 0.03;
      const battRev = t.battKw > 0.03; // charge flows Inverter(712) -> Battery(680)

      return `
        ${this._buildVisualAlertsHtml()}
        <div class="gvis-root ${wmCls} ${modeCls}" data-gvis-root>
          <!-- Compact Brain + Savings Hero (On-Hardware Mode) -->
          <div class="gvis-compact-hero" data-nav="agenda">
            <div class="gvis-ch-left">
              <div class="gvis-ch-top">
                <span class="gvis-box-title">GridIQ Brain</span>
                <span class="gvis-tag ${t.brainTagCls}" data-gvis="ch-brain-tag">${this._escHtml(t.brainTag)}</span>
                <span class="gvis-pace-chip ${t.battPaceCls}" data-gvis="ch-pace-chip" style="${t.battPaceTxt ? '' : 'display:none;'}">${this._escHtml(t.battPaceTxt)}</span>
              </div>
              <div class="gvis-ch-headline" data-gvis="ch-brain-h">${this._escHtml(t.brain.headline)}</div>
              <div class="gvis-ch-sub" data-gvis="ch-brain-s">${this._escHtml(t.brain.subline)}</div>
            </div>
            <div class="gvis-ch-savings">
              <div class="gvis-ch-sav-val" data-gvis="ch-sav-val">${this._escHtml(t.savMain)}</div>
              <div class="gvis-ch-sav-lbl" data-gvis="ch-sav-lbl">${this._escHtml(t.savLbl)}</div>
            </div>
          </div>

          <!-- Daily Totals Strip with Forecast Pace Deltas -->
          <div class="gvis-daily-strip">
            <div class="gvis-ds-item" data-gvis="ds-solar-wrap" style="${t.hasSolar ? '' : 'display:none;'}">
              <span class="gvis-ds-dot" style="background:#f59e0b"></span>Solar: <strong data-gvis="ds-solar">${t.pvDaily.toFixed(1)} kWh</strong>
              <span class="gvis-ds-delta ${t.solDeltaCls}" data-gvis="ds-solar-delta">${this._escHtml(t.solDeltaShort)}</span>
            </div>
            ${ogOn ? `
            <div class="gvis-ds-item">
              <span class="gvis-ds-dot" style="background:#f59e0b"></span>Gen Today: <strong data-gvis="ds-gen-rt">${Number(ogGen.today_runtime_min || 0).toFixed(0)} min</strong>
            </div>
            <div class="gvis-ds-item">
              <span class="gvis-ds-dot" style="background:#a855f7"></span>Bulk Cutoff: <strong data-gvis="ds-gen-cut">${Number(ogGen.bulk_cutoff_soc || 85).toFixed(0)}%</strong>
            </div>` : `
            <div class="gvis-ds-item">
              <span class="gvis-ds-dot" style="background:#38bdf8"></span>Import: <strong data-gvis="ds-imp">${t.importDaily !== null ? `${t.importDaily.toFixed(1)} kWh` : '—'}</strong>
            </div>
            <div class="gvis-ds-item">
              <span class="gvis-ds-dot" style="background:#22c55e"></span>Export: <strong data-gvis="ds-exp">${t.exportDaily.toFixed(1)} kWh</strong>
            </div>`}
            <div class="gvis-ds-item">
              <span class="gvis-ds-dot" style="background:#a855f7"></span>Load Pace: <strong data-gvis="ds-load-pace">${this._escHtml(t.loadPaceTxt)}</strong>
              <span class="gvis-ds-delta ${t.loadDeltaCls}" data-gvis="ds-load-delta">${this._escHtml(t.loadDeltaTxt)}</span>
            </div>
          </div>

          ${this._renderShadowModeBanner()}
          ${this._renderPlanOverrideBanner()}
          ${this._renderLiveFlexibilityBanner()}

          <div class="gvis-bento">
            <!-- LEFT BOXED COLUMN (Order 1..4: Brain -> Battery -> Home & Grid + Home Load -> Solar PV) -->
            <div class="gvis-side-col">
              <div class="gvis-box ac-cyan" data-gvis="box-brain" data-nav="agenda">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">GridIQ Planner</span>
                  <span class="gvis-tag ${t.brainTagCls}" data-gvis="brain-tag">${this._escHtml(t.brainTag)}</span>
                </div>
                <div class="gvis-box-val sm" data-gvis="brain-h">${this._escHtml(t.brain.headline)}</div>
                <div class="gvis-box-sub" data-gvis="brain-s">${this._escHtml(t.brain.subline)}</div>
                <div style="margin-top:6px;"><span class="gvis-pace-chip ${t.battPaceCls}" data-gvis="box-pace-chip" style="${t.battPaceTxt ? '' : 'display:none;'}">${this._escHtml(t.battPaceTxt ? `${t.battPaceTxt} vs 48h Plan` : '')}</span></div>
              </div>

              <div class="gvis-box ac-battery" data-gvis="box-battery" data-nav="controls">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Home Battery</span>
                  <span class="gvis-tag ${t.battTagCls}" data-gvis="batt-tag">${this._escHtml(t.battTag)}</span>
                </div>
                <div class="gvis-box-val" data-gvis="batt-val">${this._escHtml(t.battValTxt)}</div>
                <div class="gvis-box-sub" data-gvis="batt-sub">${t.capKwh.toFixed(1)} kWh bank · Reserve ${t.floorPct.toFixed(0)}%</div>
                <div class="gvis-soc-wrap">
                  <div class="gvis-soc-fill" data-gvis="batt-fill" style="width:${socFillW}%"></div>
                  <div class="gvis-soc-floor-tick" data-gvis="batt-floor-tick" style="left:${Math.min(98, Math.max(2, t.floorPct))}%"></div>
                  <div class="gvis-soc-plan-tick" data-gvis="batt-plan-tick" style="${t.hasPlan ? `left:${Math.min(98, Math.max(2, t.planSoc))}%` : 'display:none;'}"></div>
                </div>
                <div class="gvis-soc-row">
                  <span data-gvis="batt-plan-lbl">${t.hasPlan ? `Plan now: ${t.planSoc.toFixed(0)}%` : `Floor: ${t.floorPct.toFixed(0)}%`}</span>
                  <span data-gvis="batt-plan-delta" style="font-weight:700;color:${t.battPaceCls === 'ahead' ? '#4ade80' : (t.battPaceCls === 'behind' ? '#fbbf24' : '#7dd3fc')}">${this._escHtml(t.battPaceTxt)}</span>
                </div>
              </div>

              <div class="gvis-box ${gridBoxCls}" data-gvis="box-grid" data-nav="${ogOn ? 'controls' : 'rates'}">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">${ogOn ? 'Off-Grid Generator' : 'Home &amp; Grid'}</span>
                  <span class="gvis-tag ${gridTagCls}" data-gvis="grid-tag">${this._escHtml(gridTagTxt)}</span>
                </div>
                <div class="gvis-box-val" data-gvis="grid-val">${this._escHtml(gridValTxt)}</div>
                <div class="gvis-box-sub" data-gvis="grid-sub">${this._escHtml(ogOn ? ogGenSub : t.phaseSub)}</div>
                <div class="gvis-box-home-row">
                  <span class="gvis-box-home-val" data-gvis="grid-home-val">Home Load: ${this._fmtWattsOrKw(t.demand.totalKw, 2)}</span>
                  <span class="gvis-box-home-pace" data-gvis="grid-home-pace">${this._escHtml(`${t.loadPaceTxt} pace ${t.loadDeltaTxt}`.trim())}</span>
                </div>
              </div>

              <div class="gvis-box ac-solar ${t.hasSolar ? '' : 'gvis-hidden'}" data-gvis="box-solar" data-nav="${solarNav}">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Solar PV</span>
                  <span class="gvis-tag amber" data-gvis="solar-tag">${this._escHtml(t.solTag)}</span>
                </div>
                <div class="gvis-box-val-row">
                  <span class="gvis-box-val" data-gvis="solar-val">${this._formatPower(t.pvKw, 'kW')}</span>
                  <span class="gvis-pace-chip ${t.solPaceCls}" data-gvis="solar-pace" style="${t.solPaceTxt ? '' : 'display:none;'}">${this._escHtml(t.solPaceTxt)}</span>
                </div>
                <div class="gvis-box-sub" data-gvis="solar-sub">${this._escHtml(t.solDetail)}</div>
                ${(() => {
                  const sChips = this._renderBoxedPvStringsChipsHtml();
                  return `<div class="gvis-str-strip" data-gvis="solar-strings" style="${sChips ? '' : 'display:none;'}">${sChips}</div>`;
                })()}
              </div>
            </div>

            <!-- CENTER 3D ISOMETRIC HOME STAGE (Inner 4:3 .gvis-canvas zooms layers + SVG together) -->
            <div class="gvis-stage" data-gvis="stage">
              <div class="gvis-canvas" data-gvis="canvas">
              ${ogScene === 'boat'
                ? `<img class="gvis-img-layer" src="${this._escHtml(VISUAL_ASSET_URLS.boatBase)}" alt="GridIQ 3D Narrowboat" decoding="async" />
              <img class="gvis-img-layer ${t.hasHp ? '' : 'off'}" data-gvis="img-hp" src="${this._escHtml(VISUAL_ASSET_URLS.boatHp)}" alt="" decoding="async" />`
                : (ogScene === 'campervan'
                  ? `<img class="gvis-img-layer" src="${this._escHtml(VISUAL_ASSET_URLS.campervanBase)}" alt="GridIQ 3D Campervan" decoding="async" />
              <img class="gvis-img-layer ${t.hasHp ? '' : 'off'}" data-gvis="img-hp" src="${this._escHtml(VISUAL_ASSET_URLS.campervanHp)}" alt="" decoding="async" />`
                  : `<img class="gvis-img-layer" src="${this._escHtml(VISUAL_ASSET_URLS.base)}" alt="GridIQ 3D Home" decoding="async" />
              <img class="gvis-img-layer ${t.hasSolar ? '' : 'off'}" data-gvis="img-solar" src="${this._escHtml(VISUAL_ASSET_URLS.solar)}" alt="" decoding="async" />
              <img class="gvis-img-layer ${t.hasEv ? '' : 'off'}" data-gvis="img-ev" src="${this._escHtml(VISUAL_ASSET_URLS.ev)}" alt="" decoding="async" />
              <img class="gvis-img-layer ${t.hasHp ? '' : 'off'}" data-gvis="img-hp" src="${this._escHtml(VISUAL_ASSET_URLS.hp)}" alt="" decoding="async" />
              <img class="gvis-img-layer ${ogOn ? '' : 'off'}" data-gvis="img-gen" src="${this._escHtml(VISUAL_ASSET_URLS.homeGen)}" alt="" decoding="async" />`)}
              <div class="gvis-vignette"></div>

              <svg class="gvis-svg" viewBox="0 0 1152 864" preserveAspectRatio="xMidYMid meet">
                <defs>
                  <filter id="gvisGlowAmber" x="-40%" y="-40%" width="180%" height="180%">
                    <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                  <filter id="gvisGlowCyan" x="-40%" y="-40%" width="180%" height="180%">
                    <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                  <filter id="gvisGlowGreen" x="-40%" y="-40%" width="180%" height="180%">
                    <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                  <filter id="gvisGlowOrange" x="-40%" y="-40%" width="180%" height="180%">
                    <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                  <filter id="gvisGlowPurple" x="-40%" y="-40%" width="180%" height="180%">
                    <feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                  <filter id="gvisSoftShadow" x="-30%" y="-30%" width="160%" height="160%">
                    <feGaussianBlur stdDeviation="3.5"/>
                  </filter>
                  <linearGradient id="gvisWbFace" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color="#c3cddb"/><stop offset="100%" stop-color="#8b96a8"/>
                  </linearGradient>
                  <linearGradient id="gvisWbSide" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stop-color="#6e798a"/><stop offset="100%" stop-color="#4e5868"/>
                  </linearGradient>
                </defs>

                ${ogScene === 'boat' ? `
                <!-- BOAT SCENE: Crisp Angled Conduits (Solar, Rooftop HP, Cutaway Battery & Stern Generator) -->
                <g data-gvis="svg-solar" style="${t.hasSolar ? '' : 'display:none;'}">
                  <path d="M 552 380 L 596 358 L 664 392 L 678 392" fill="none" stroke="#f59e0b" stroke-opacity="0.28" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-solar" class="gvis-flow" style="--gvis-dur:${solFlowDur};${t.pvKw > 0.05 ? '' : 'display:none;'}" d="M 552 380 L 596 358 L 664 392 L 678 392" fill="none" stroke="#fbbf24" stroke-width="4.2" stroke-linejoin="round" filter="url(#gvisGlowAmber)"/>
                  <circle cx="552" cy="380" r="4" fill="#fbbf24" opacity="0.92"/>
                </g>
                <g data-gvis="svg-hp" style="${t.hasHp ? '' : 'display:none;'}">
                  <path d="M 692 372 L 692 350 L 666 337" fill="none" stroke="#fb923c" stroke-opacity="0.32" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-hp" class="gvis-flow" style="--gvis-dur:${hpFlowDur};${t.hpRunning ? '' : 'display:none;'}" d="M 692 372 L 692 350 L 666 337" fill="none" stroke="#fb923c" stroke-width="4.0" stroke-linejoin="round" filter="url(#gvisGlowOrange)"/>
                  <circle cx="666" cy="337" r="4" fill="#fb923c" opacity="0.95"/>
                </g>
                <g>
                  <path d="M 652 460 L 682 445 L 682 426" fill="none" stroke="#22c55e" stroke-opacity="0.30" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-batt" class="gvis-flow ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 652 460 L 682 445 L 682 426" fill="none" stroke="#4ade80" stroke-width="4.2" stroke-linejoin="round" filter="url(#gvisGlowGreen)"/>
                  <polygon points="622,490 656,473 656,450 622,467" fill="rgba(15,23,42,0.58)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
                  <polygon data-gvis="batt-poly-boat" points="623,489 ${(623 + 32 * battF).toFixed(1)},${(489 - 16 * battF).toFixed(1)} ${(623 + 32 * battF).toFixed(1)},${(468 - 16 * battF).toFixed(1)} 623,468" fill="#22c55e" fill-opacity="0.90" filter="url(#gvisGlowGreen)"/>
                  <g transform="translate(640, 522)">
                    <rect x="-32" y="-13" width="64" height="26" rx="13" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.6"/>
                    <text data-gvis="svg-batt-pct" x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="16" font-weight="800">${t.hasSoc ? `${t.soc.toFixed(0)}%` : '—'}</text>
                  </g>
                </g>
                <g data-gvis="gen-feed">
                  <path d="M 800 370 L 826 383 L 700 446 L 700 426" fill="none" stroke="#a855f7" stroke-opacity="0.42" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-gen" class="gvis-flow" style="${ogGenRunning ? '' : 'display:none;'}" d="M 800 370 L 826 383 L 700 446 L 700 426" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gvisGlowPurple)"/>
                  <circle data-gvis="gen-dot" cx="800" cy="370" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
                </g>` : (ogScene === 'campervan' ? `
                <!-- CAMPERVAN SCENE: Crisp Angled Conduits (Solar, Rooftop HP, Cutaway Battery & Rear Generator) -->
                <g data-gvis="svg-solar" style="${t.hasSolar ? '' : 'display:none;'}">
                  <path d="M 590 272 L 590 422 L 626 440" fill="none" stroke="#f59e0b" stroke-opacity="0.28" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-solar" class="gvis-flow" style="--gvis-dur:${solFlowDur};${t.pvKw > 0.05 ? '' : 'display:none;'}" d="M 590 272 L 590 422 L 626 440" fill="none" stroke="#fbbf24" stroke-width="4.2" stroke-linejoin="round" filter="url(#gvisGlowAmber)"/>
                  <circle cx="590" cy="272" r="4" fill="#fbbf24" opacity="0.92"/>
                </g>
                <g data-gvis="svg-hp" style="${t.hasHp ? '' : 'display:none;'}">
                  <path d="M 652 405 L 652 336 L 716 304" fill="none" stroke="#fb923c" stroke-opacity="0.32" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-hp" class="gvis-flow" style="--gvis-dur:${hpFlowDur};${t.hpRunning ? '' : 'display:none;'}" d="M 652 405 L 652 336 L 716 304" fill="none" stroke="#fb923c" stroke-width="4.0" stroke-linejoin="round" filter="url(#gvisGlowOrange)"/>
                  <circle cx="716" cy="304" r="4" fill="#fb923c" opacity="0.95"/>
                </g>
                <g>
                  <path d="M 648 486 L 648 518" fill="none" stroke="#22c55e" stroke-opacity="0.30" stroke-width="3.4" stroke-linecap="round"/>
                  <path data-gvis="flow-batt" class="gvis-flow ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 648 486 L 648 518" fill="none" stroke="#4ade80" stroke-width="4.2" filter="url(#gvisGlowGreen)"/>
                  <polygon points="615,548 672,576 672,542 615,514" fill="rgba(15,23,42,0.52)" stroke="rgba(255,255,255,0.20)" stroke-width="1"/>
                  <polygon data-gvis="batt-poly-van" points="616,547 ${(616 + 55 * battF).toFixed(1)},${(547 + 27 * battF).toFixed(1)} ${(616 + 55 * battF).toFixed(1)},${(515 + 27 * battF).toFixed(1)} 616,515" fill="#22c55e" fill-opacity="0.88" filter="url(#gvisGlowGreen)"/>
                  <g transform="translate(644, 608)">
                    <rect x="-32" y="-13" width="64" height="26" rx="13" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.6"/>
                    <text data-gvis="svg-batt-pct" x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="16" font-weight="800">${t.hasSoc ? `${t.soc.toFixed(0)}%` : '—'}</text>
                  </g>
                </g>
                <g data-gvis="gen-feed">
                  <path d="M 798 534 L 698 584 L 698 500 L 662 482" fill="none" stroke="#a855f7" stroke-opacity="0.42" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-gen" class="gvis-flow" style="${ogGenRunning ? '' : 'display:none;'}" d="M 798 534 L 698 584 L 698 500 L 662 482" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gvisGlowPurple)"/>
                  <circle data-gvis="gen-dot" cx="798" cy="534" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
                </g>` : `
                <!-- Hairline leader pins (On-Hardware Mode only) -->
                <g data-gvis="pins" style="${isOnHw ? '' : 'display:none;'}" stroke="rgba(148,163,184,0.40)" stroke-width="1.4" stroke-dasharray="3 3">
                  <line data-gvis="pin-load"  style="${t.hasSmartLoads ? '' : 'display:none;'}" x1="215" y1="270" x2="555" y2="480" />
                  <line data-gvis="pin-solar" style="${t.hasSolar ? '' : 'display:none;'}" x1="530" y1="168" x2="530" y2="338" />
                  <line x1="835" y1="255" x2="672" y2="508" />
                  <line data-gvis="pin-hp"    style="${t.hasHp ? '' : 'display:none;'}" x1="935" y1="455" x2="844" y2="516" />
                  <line data-gvis="pin-ev"    style="${t.hasEv ? '' : 'display:none;'}" x1="210" y1="635" x2="352" y2="572" />
                  <line x1="560" y1="726" x2="578" y2="562" />
                </g>

                <!-- 1. Solar Conduit -->
                <g data-gvis="svg-solar" style="${t.hasSolar ? '' : 'display:none;'}">
                  <path d="M 570 434 L 620 460 L 620 518 L 724 466 L 724 513" fill="none" stroke="#f59e0b" stroke-opacity="0.22" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-solar" class="gvis-flow" style="--gvis-dur:${solFlowDur};${t.pvKw > 0.05 ? '' : 'display:none;'}" d="M 570 434 L 620 460 L 620 518 L 724 466 L 724 513" fill="none" stroke="#fbbf24" stroke-width="4" stroke-linejoin="round" filter="url(#gvisGlowAmber)"/>
                  <circle cx="570" cy="434" r="4" fill="#fbbf24" opacity="0.9"/>
                </g>

                <!-- 2. Battery Bridge + Isometric SoC Fill + 48h Plan Target Tick -->
                <g>
                  <path d="M 680 546 L 712 530" fill="none" stroke="#22c55e" stroke-opacity="0.28" stroke-width="3.4" stroke-linecap="round"/>
                  <path data-gvis="flow-batt" class="gvis-flow ${battRev ? 'rev' : ''}" style="${battShowFlow ? '' : 'display:none;'}" d="M 680 546 L 712 530" fill="none" stroke="#4ade80" stroke-width="4.2" filter="url(#gvisGlowGreen)"/>
                  <polygon points="655,574 673,565 673,520 655,529" fill="rgba(15,23,42,0.52)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
                  <polygon data-gvis="batt-poly" points="656,573 672,565 672,${byR} 656,${byL}" fill="#22c55e" fill-opacity="0.88" filter="url(#gvisGlowGreen)"/>
                  <line data-gvis="batt-plan-tick-svg" x1="654" y1="${pyL}" x2="674" y2="${pyR}" stroke="#ffffff" stroke-width="1.9" stroke-linecap="round" style="${t.hasPlan ? 'opacity:0.94;' : 'display:none;'}"/>
                  <g transform="translate(664, 606)">
                    <rect x="-32" y="-13" width="64" height="26" rx="13" fill="rgba(10,16,28,0.94)" stroke="rgba(34,197,94,0.72)" stroke-width="1.6"/>
                    <text data-gvis="svg-batt-pct" x="0" y="5" text-anchor="middle" fill="#bbf7d0" font-size="16" font-weight="800">${t.hasSoc ? `${t.soc.toFixed(0)}%` : '—'}</text>
                  </g>
                </g>

                <!-- 3. EV Conduit + 3D Wallbox Charger + Tethered Cable -->
                <g data-gvis="svg-ev" style="${t.hasEv ? '' : 'display:none;'}">
                  <path d="M 718 558 L 718 577 L 620 627 L 502 566 L 484 557 L 484 540" fill="none" stroke="#38bdf8" stroke-opacity="0.24" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-ev" class="gvis-flow" style="--gvis-dur:${evFlowDur};${t.evKw > 0.1 ? '' : 'display:none;'}" d="M 718 558 L 718 577 L 620 627 L 502 566 L 484 557 L 484 540" fill="none" stroke="#38bdf8" stroke-width="4" stroke-linejoin="round" filter="url(#gvisGlowCyan)"/>
                  <path d="M 480 539 C 480 554, 468 564, 456 561" fill="none" stroke="#1e293b" stroke-width="4.2" stroke-linecap="round"/>
                  <path data-gvis="tether-glow" style="${t.evKw > 0.1 ? '' : 'display:none;'}" d="M 480 539 C 480 554, 468 564, 456 561" fill="none" stroke="#38bdf8" stroke-opacity="0.85" stroke-width="2.2" stroke-linecap="round" filter="url(#gvisGlowCyan)"/>
                  <g id="evWallbox3d">
                    <polygon points="473,508 492,518 492,545 473,535" fill="rgba(6,10,18,0.62)" filter="url(#gvisSoftShadow)"/>
                    <polygon points="474,507 478,505 478,537 474,539" fill="url(#gvisWbSide)"/>
                    <polygon points="474,507 478,505 493,513 489,515" fill="#d8e1ec"/>
                    <polygon points="474,507 489,515 489,543 474,535" fill="url(#gvisWbFace)" stroke="rgba(255,255,255,0.28)" stroke-width="0.7"/>
                    <polygon points="476.5,511 486.5,516.2 486.5,536.5 476.5,531.3" fill="#1b2434"/>
                    <line data-gvis="wb-led" class="gvis-led-pulse" x1="478.2" y1="517.5" x2="484.8" y2="520.9" stroke="${t.wbLed}" stroke-width="2.4" stroke-linecap="round" filter="url(#gvisGlowCyan)"/>
                    <circle cx="481.5" cy="528.5" r="2.2" fill="#0f172a" stroke="#64748b" stroke-width="0.9"/>
                  </g>
                </g>

                <!-- 4. Heat Pump Conduit + Perspective-Locked Spinning Fan + Airflow Wisps -->
                <g data-gvis="svg-hp" style="${t.hasHp ? '' : 'display:none;'}">
                  <path d="M 736 534 L 789 508 L 804 518" fill="none" stroke="#fb923c" stroke-opacity="0.25" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-hp" class="gvis-flow" style="--gvis-dur:${hpFlowDur};${t.hpRunning ? '' : 'display:none;'}" d="M 736 534 L 789 508 L 804 518" fill="none" stroke="#fb923c" stroke-width="3.8" stroke-linejoin="round" filter="url(#gvisGlowOrange)"/>
                  <circle cx="804" cy="518" r="4" fill="#fb923c" opacity="0.9"/>
                  <g transform="matrix(0.88, -0.44, 0, 0.96, 822.8, 529.6)">
                    <circle cx="0" cy="0" r="13.2" fill="#131a24" stroke="#2d3848" stroke-width="1.2"/>
                    <circle cx="0" cy="0" r="11.8" fill="#0d131c"/>
                    <g id="hpFanRotor" data-gvis="hp-rotor" class="gvis-hp-rotor ${t.hpRunning ? '' : 'paused'}" style="${fanStyle}">
                      <circle data-gvis="hp-blur" cx="0" cy="0" r="9.2" fill="none" stroke="#94a3b8" stroke-width="4.2" stroke-opacity="${t.hpRunning ? (t.hpKw >= 2.2 ? '0.26' : '0.12') : '0'}"/>
                      <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45"/>
                      <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45" transform="rotate(120)"/>
                      <path d="M 0,-2.2 C 3.6,-3.2 9.4,-6.8 10.8,-3.0 C 11.7,-0.4 7.4,2.8 2.2,1.6 Z" fill="#6b7a90" stroke="#94a3b8" stroke-width="0.45" transform="rotate(240)"/>
                      <circle cx="0" cy="0" r="3.1" fill="#334155" stroke="#94a3b8" stroke-width="0.7"/>
                      <circle cx="0.6" cy="-0.6" r="1.0" fill="#cbd5e1" opacity="0.65"/>
                    </g>
                    <circle cx="0" cy="0" r="6.2" fill="none" stroke="rgba(148,163,184,0.34)" stroke-width="0.6"/>
                    <circle cx="0" cy="0" r="10.4" fill="none" stroke="rgba(148,163,184,0.38)" stroke-width="0.65"/>
                    <line x1="-12.4" y1="0" x2="12.4" y2="0" stroke="rgba(148,163,184,0.28)" stroke-width="0.6"/>
                    <line x1="0" y1="-12.4" x2="0" y2="12.4" stroke="rgba(148,163,184,0.28)" stroke-width="0.6"/>
                  </g>
                  <g data-gvis="hp-air" style="${t.hpRunning ? '' : 'display:none;'}" fill="none" stroke="#93c5fd" stroke-width="1.35">
                    <path class="gvis-hp-wisp" d="M 831 524 Q 842 528 852 533" style="animation-delay:0s;${airStyle}"/>
                    <path class="gvis-hp-wisp" d="M 826 534 Q 838 540 849 546" style="animation-delay:0.45s;${airStyle}"/>
                    <path class="gvis-hp-wisp" d="M 834 517 Q 845 521 855 525" style="animation-delay:0.9s;${airStyle}"/>
                  </g>
                </g>

                <!-- 5. Grid Feed (or Off-Grid Home Standby Generator Feed — stops cleanly at left enclosure face) -->
                ${ogOn ? `
                <g data-gvis="gen-feed">
                  <path d="M 718 659 L 672 636 L 758 593 L 728 578 L 728 556" fill="none" stroke="#a855f7" stroke-opacity="0.44" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-gen" class="gvis-flow" style="${ogGenRunning ? '' : 'display:none;'}" d="M 718 659 L 672 636 L 758 593 L 728 578 L 728 556" fill="none" stroke="#c084fc" stroke-width="4.4" stroke-linejoin="round" filter="url(#gvisGlowPurple)"/>
                  <circle data-gvis="gen-dot" cx="718" cy="659" r="4.8" fill="rgba(15,23,42,0.92)" stroke="${ogGenRunning ? '#c084fc' : '#a855f7'}" stroke-width="2"/>
                </g>` : `
                <g data-gvis="grid-normal" style="${t.isOffGrid ? 'display:none;' : ''}">
                  <path data-gvis="flow-grid-base" d="M 728 556 L 728 574 L 874 648" fill="none" stroke="${gridColor}" stroke-opacity="0.26" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"/>
                  <path data-gvis="flow-grid" class="gvis-flow ${t.isExporting ? '' : 'rev'}" style="${Math.abs(t.gridKw) >= 0.03 ? '' : 'display:none;'}" d="M 728 556 L 728 574 L 874 648" fill="none" stroke="${gridColor}" stroke-width="4.4" stroke-linejoin="round" filter="${gridFilter}"/>
                  <circle data-gvis="grid-dot" cx="878" cy="650" r="6" fill="rgba(15,23,42,0.9)" stroke="${gridColor}" stroke-width="2"/>
                  <text data-gvis="grid-lbl" style="${isOnHw ? 'display:none;' : ''}" x="876" y="678" text-anchor="middle" fill="#cbd5e1" font-size="15" font-weight="800">GRID</text>
                </g>`}
                <g data-gvis="grid-island" style="${(!ogOn && t.isOffGrid) ? '' : 'display:none;'}">
                  <path d="M 728 556 L 728 574 L 782 601" fill="none" stroke="#a855f7" stroke-width="3.2" stroke-linecap="round" filter="url(#gvisGlowPurple)"/>
                  <path d="M 822 622 L 874 648" fill="none" stroke="#64748b" stroke-width="2.6" stroke-dasharray="5 5" stroke-linecap="round"/>
                  <line x1="782" y1="601" x2="814" y2="594" stroke="#c084fc" stroke-width="3.6" stroke-linecap="round" filter="url(#gvisGlowPurple)"/>
                  <circle cx="782" cy="601" r="4.5" fill="#c084fc"/>
                  <circle cx="822" cy="622" r="4.5" fill="#475569" stroke="#a855f7" stroke-width="1.5"/>
                  <g data-gvis="island-pill" style="${isOnHw ? 'display:none;' : ''}" transform="translate(796, 650)">
                    <rect x="-68" y="-13.5" width="136" height="27" rx="13.5" fill="rgba(26, 14, 44, 0.95)" stroke="#c084fc" stroke-width="1.6"/>
                    <text data-gvis="island-pill-txt" x="0" y="5" text-anchor="middle" fill="#f3e8ff" font-size="14.5" font-weight="800">ISLANDED · 0 W</text>
                  </g>
                </g>

                <!-- 6. PhaseAssist Inverter Shield Ring -->
                <g data-gvis="pa-shield" style="${t.paTier >= 1 ? '' : 'display:none;'}">
                  <circle class="gvis-pa-ring" cx="724" cy="535" r="26" fill="rgba(245,158,11,0.12)" stroke="#f59e0b" filter="url(#gvisGlowAmber)"/>
                  <g transform="translate(724, 492)">
                    <rect x="-58" y="-12" width="116" height="24" rx="12" fill="rgba(41, 24, 6, 0.94)" stroke="#f59e0b" stroke-width="1.5"/>
                    <text data-gvis="pa-shield-txt" x="0" y="4.5" text-anchor="middle" fill="#fef08a" font-size="13" font-weight="800">PA TIER ${t.paTier} ACTIVE</text>
                  </g>
                </g>`)}
              </svg>

              <!-- On-Hardware Floating Nodes (Power Flow Card Plus style — Tier 1.5 cleanly at top-left!) -->
              <div class="gvis-nodes">
                <div class="gvis-node ${t.slShedCount > 0 ? 'c-warn' : 'c-load'} ${t.hasSmartLoads ? '' : 'gvis-hidden'}" data-gvis="node-load" data-nav="controls" style="left:16%;top:24%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" data-gvis="n-load-dot" style="background:${t.slDot}"></span>SMART LOAD</span>
                  <span class="gvis-hn-val" data-gvis="n-load-val">${this._escHtml(t.slShortVal)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-load-sub">${this._escHtml(t.slShortSub)}</span>
                  <span class="gvis-hn-detail" data-gvis="n-load-det">${this._escHtml(t.slDetail)}</span>
                </div>
                <div class="gvis-node c-solar ${t.hasSolar ? '' : 'gvis-hidden'}" data-gvis="node-solar" data-nav="${solarNav}" style="left:46%;top:14%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" style="background:#f59e0b"></span>SOLAR PV</span>
                  <span class="gvis-hn-val" data-gvis="n-solar-val">${this._formatPower(t.pvKw, 'kW')}</span>
                  <span class="gvis-hn-sub" data-gvis="n-solar-sub">${t.pvDaily.toFixed(1)} kWh${t.solDeltaShort ? ` · ${this._escHtml(t.solDeltaShort)}` : ''}</span>
                  <span class="gvis-hn-detail" data-gvis="n-solar-det">${this._escHtml(t.solDetail)}</span>
                </div>
                <div class="gvis-node c-battery" data-gvis="node-batt" data-nav="controls" style="left:76%;top:22%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" style="background:#22c55e"></span>BATTERY</span>
                  <span class="gvis-hn-val" data-gvis="n-batt-val">${this._escHtml(t.battValTxt)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-batt-sub">${this._escHtml(t.battPlanSub)}</span>
                  <span class="gvis-hn-detail" data-gvis="n-batt-det">${t.capKwh.toFixed(1)} kWh bank · Reserve ${t.floorPct.toFixed(0)}%</span>
                </div>
                <div class="gvis-node c-hp ${t.hasHp ? '' : 'gvis-hidden'}" data-gvis="node-hp" data-nav="controls" style="left:81%;top:50%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" style="background:#fb923c"></span>HEAT PUMP</span>
                  <span class="gvis-hn-val" data-gvis="n-hp-val">${this._fmtWattsOrKw(t.hpKw, 2)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-hp-sub">${this._escHtml(t.hpShortSub)}</span>
                  <span class="gvis-hn-detail" data-gvis="n-hp-det">${this._escHtml(t.hpDetail)}</span>
                </div>
                <div class="gvis-node ${nGridCls}" data-gvis="node-grid" data-nav="${ogOn ? 'controls' : 'rates'}" style="left:81%;top:81%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" data-gvis="n-grid-dot" style="background:${nGridDotCol}"></span>${ogOn ? 'GENERATOR' : 'GRID'}</span>
                  <span class="gvis-hn-val" data-gvis="n-grid-val">${this._escHtml(gridShortVal)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-grid-sub">${this._escHtml(gridShortSub)}</span>
                  <span class="gvis-hn-detail" data-gvis="n-grid-det">${this._escHtml(t.phaseSub)}</span>
                </div>
                <div class="gvis-node c-cyan ${t.hasEv ? '' : 'gvis-hidden'}" data-gvis="node-ev" data-nav="controls" style="left:20%;top:77%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" style="background:${t.wbLed}"></span>EV WALLBOX</span>
                  <span class="gvis-hn-val" data-gvis="n-ev-val">${this._fmtWattsOrKw(t.evKw, 2)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-ev-sub">${this._escHtml(t.evShortSub)}</span>
                  <span class="gvis-hn-detail" data-gvis="n-ev-det">${this._escHtml(t.evStatus)}</span>
                </div>
                <div class="gvis-node c-home" data-gvis="node-home" data-nav="agenda" style="left:48%;top:86%;">
                  <span class="gvis-hn-lbl"><span class="gvis-hn-dot" style="background:#cbd5e1"></span>HOME LOAD</span>
                  <span class="gvis-hn-val" data-gvis="n-home-val">${this._fmtWattsOrKw(t.demand.totalKw, 2)}</span>
                  <span class="gvis-hn-sub" data-gvis="n-home-sub">${this._escHtml(`${t.loadPaceTxt} pace ${t.loadDeltaTxt}`.trim())}</span>
                  <span class="gvis-hn-detail" data-gvis="n-home-det">Base house: ${this._fmtWattsOrKw(t.demand.householdKw, 2)}</span>
                </div>
              </div>
              </div>
            </div>

            <!-- RIGHT BOXED COLUMN (Order 5..8: Heat Pump -> EV Wallbox -> Smart Loads -> Verified Savings) -->
            <div class="gvis-side-col">
              <div class="gvis-box ac-hp ${(t.hasHp && !this._kioskHideHpBox()) ? '' : 'gvis-hidden'}" data-gvis="box-hp" data-nav="controls">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Heat Pump (ASHP)</span>
                  <span class="gvis-tag orange" data-gvis="hp-tag">${this._escHtml(t.hpTag)}</span>
                </div>
                <div class="gvis-box-val sm" data-gvis="hp-val">${t.hpKw.toFixed(2)} kW · ${this._escHtml(t.hpShortSub)}</div>
                <div class="gvis-box-sub" data-gvis="hp-sub">${this._escHtml(t.hpDetail)}</div>
              </div>

              <div class="gvis-box ac-cyan ${(t.hasEv && !this._kioskHideEvBox()) ? '' : 'gvis-hidden'}" data-gvis="box-ev" data-nav="controls">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">EV Wallbox</span>
                  <span class="gvis-tag ${t.evTagCls}" data-gvis="ev-tag">${this._escHtml(t.evTag)}</span>
                </div>
                <div class="gvis-box-val" data-gvis="ev-val">${this._fmtWattsOrKw(t.evKw, 2)}</div>
                <div class="gvis-box-sub" data-gvis="ev-sub">${this._escHtml(t.evLongSub)}</div>
              </div>

              <div class="gvis-box ${t.slShedCount > 0 ? 'ac-amber' : 'ac-battery'} ${t.hasSmartLoads ? '' : 'gvis-hidden'}" data-gvis="box-load" data-nav="controls">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Smart Loads</span>
                  <span class="gvis-tag ${t.slTagCls}" data-gvis="load-tag">${this._escHtml(t.slShortVal.toUpperCase())}</span>
                </div>
                <div class="gvis-box-val sm" data-gvis="load-val">${this._escHtml(t.slStatus)}</div>
                <div class="gvis-box-sub" data-gvis="load-sub">${this._escHtml(t.slDetail)}</div>
              </div>

              ${ogOn ? `
              <div class="gvis-box ac-solar" data-gvis="box-savings" data-nav="controls">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Generator Schedule</span>
                  <span class="gvis-tag ${ogGen.in_favourable_hours === false ? 'purple' : 'green'}" data-gvis="sav-lbl">${ogGen.in_favourable_hours === false ? 'QUIET' : 'FAVOURABLE'}</span>
                </div>
                <div class="gvis-box-val" data-gvis="sav-val">${this._escHtml(ogGen.next_run_time || 'Solar Covers')}</div>
                <div class="gvis-box-sub" data-gvis="sav-sub">Today: ${Number(ogGen.today_runtime_min || 0).toFixed(0)}m (${Number(ogGen.today_starts || 0)} starts) · Bulk ${Number(ogGen.bulk_cutoff_soc || 85).toFixed(0)}%</div>
              </div>` : `
              <div class="gvis-box ac-battery" data-gvis="box-savings" data-nav="savings" title="${this._escHtml(t.savTip)}">
                <div class="gvis-box-top">
                  <span class="gvis-box-title">Verified Savings</span>
                  <span class="gvis-tag green" data-gvis="sav-lbl">${this._escHtml(t.savLbl)}</span>
                </div>
                <div class="gvis-box-val" data-gvis="sav-val">${this._escHtml(t.savMain)}</div>
                <div class="gvis-box-sub" data-gvis="sav-sub">${this._escHtml(t.savSub)}</div>
              </div>`}
            </div>
          </div>

          ${this._renderLiveLatestDecisionPeek()}
          ${this._kioskMode ? '' : this._renderPlanOverrideDrawer()}
        </div>
      `;
    }

    _updateVisualLiveInPlace() {
      const rootEl = this.shadowRoot && this.shadowRoot.querySelector('[data-gvis-root]');
      if (!rootEl) return;
      const g = (k) => rootEl.querySelector(`[data-gvis="${k}"]`);
      const t = this._getVisualHomeTelemetry();
      const ogMeta = this._getOffGridMeta();
      const ogOn = ogMeta.enabled;
      const ogGen = ogMeta.gen || {};
      const ogGenRunning = Boolean(ogGen.running);
      const ogGenKw = Number(ogGen.power_kw || 0);
      const ogGenStatus = String(ogGen.status || (ogGenRunning ? `Running (${ogGenKw.toFixed(1)} kW)` : 'Standby'));
      const ogGenSub = ogGen.bulk_cutoff_reason
        ? `${ogGen.bulk_cutoff_reason}${ogGen.next_run_time ? ` · Next ${ogGen.next_run_time}` : ''}`
        : `Rated ${Number(ogGen.rated_kw || 5).toFixed(1)} kW · ${ogGen.in_favourable_hours === false ? 'Quiet Hours' : 'Favourable Hours'}`;

      const setTxt = (k, v) => { const el = g(k); if (el) el.textContent = v; };
      const setShow = (k, on) => { const el = g(k); if (el) el.style.display = on ? '' : 'none'; };

      // 3D WebP layers
      const imgSol = g('img-solar'); if (imgSol) imgSol.classList.toggle('off', !t.hasSolar);
      const imgEv = g('img-ev'); if (imgEv) imgEv.classList.toggle('off', !t.hasEv);
      const imgHp = g('img-hp'); if (imgHp) imgHp.classList.toggle('off', !t.hasHp);
      const imgGen = g('img-gen'); if (imgGen) imgGen.classList.toggle('off', !ogOn);

      // Daily strip
      setShow('ds-solar-wrap', t.hasSolar);
      setTxt('ds-solar', `${t.pvDaily.toFixed(1)} kWh`);
      const dsd = g('ds-solar-delta');
      if (dsd) { dsd.textContent = t.solDeltaShort; dsd.className = `gvis-ds-delta ${t.solDeltaCls}`; }
      if (ogOn) {
        setTxt('ds-gen-rt', `${Number(ogGen.today_runtime_min || 0).toFixed(0)} min`);
        setTxt('ds-gen-cut', `${Number(ogGen.bulk_cutoff_soc || 85).toFixed(0)}%`);
      } else {
        setTxt('ds-imp', t.importDaily !== null ? `${t.importDaily.toFixed(1)} kWh` : '—');
        setTxt('ds-exp', `${t.exportDaily.toFixed(1)} kWh`);
      }
      setTxt('ds-load-pace', t.loadPaceTxt);
      const dld = g('ds-load-delta');
      if (dld) { dld.textContent = t.loadDeltaTxt; dld.className = `gvis-ds-delta ${t.loadDeltaCls}`; }

      // Brain & Savings
      ['brain-tag', 'ch-brain-tag'].forEach((k) => {
        const el = g(k); if (el) { el.textContent = t.brainTag; el.className = `gvis-tag ${t.brainTagCls}`; }
      });
      setTxt('brain-h', t.brain.headline);
      setTxt('brain-s', t.brain.subline);
      setTxt('ch-brain-h', t.brain.headline);
      setTxt('ch-brain-s', t.brain.subline);
      const bpc = g('box-pace-chip');
      if (bpc) { bpc.style.display = t.battPaceTxt ? '' : 'none'; bpc.className = `gvis-pace-chip ${t.battPaceCls}`; bpc.textContent = t.battPaceTxt ? `${t.battPaceTxt} vs 48h Plan` : ''; }
      const cpc = g('ch-pace-chip');
      if (cpc) { cpc.style.display = t.battPaceTxt ? '' : 'none'; cpc.className = `gvis-pace-chip ${t.battPaceCls}`; cpc.textContent = t.battPaceTxt; }
      if (ogOn) {
        setTxt('sav-val', ogGen.next_run_time || 'Solar Covers');
        setTxt('sav-lbl', ogGen.in_favourable_hours === false ? 'QUIET' : 'FAVOURABLE');
        setTxt('sav-sub', `Today: ${Number(ogGen.today_runtime_min || 0).toFixed(0)}m (${Number(ogGen.today_starts || 0)} starts) · Bulk ${Number(ogGen.bulk_cutoff_soc || 85).toFixed(0)}%`);
      } else {
        setTxt('sav-val', t.savMain);
        setTxt('sav-lbl', t.savLbl);
        setTxt('sav-sub', t.savSub);
      }
      const bsEl = g('box-savings'); if (bsEl) bsEl.title = t.savTip;
      setTxt('ch-sav-val', t.savMain);
      setTxt('ch-sav-lbl', t.savLbl);

      // Battery & Plan Target tick (both Boxed bar & 3D Wall Battery!)
      setTxt('batt-val', t.battValTxt);
      const bt = g('batt-tag'); if (bt) { bt.textContent = t.battTag; bt.className = `gvis-tag ${t.battTagCls}`; }
      const bf = g('batt-fill'); if (bf) bf.style.width = `${t.hasSoc ? Math.min(100, Math.max(0, t.soc)) : 0}%`;
      const bft = g('batt-floor-tick'); if (bft) bft.style.left = `${Math.min(98, Math.max(2, t.floorPct))}%`;
      const bpt = g('batt-plan-tick'); if (bpt) { bpt.style.display = t.hasPlan ? '' : 'none'; if (t.hasPlan) bpt.style.left = `${Math.min(98, Math.max(2, t.planSoc))}%`; }
      setTxt('batt-plan-lbl', t.hasPlan ? `Plan now: ${t.planSoc.toFixed(0)}%` : `Floor: ${t.floorPct.toFixed(0)}%`);
      const bpd = g('batt-plan-delta');
      if (bpd) { bpd.textContent = t.battPaceTxt; bpd.style.color = t.battPaceCls === 'ahead' ? '#4ade80' : (t.battPaceCls === 'behind' ? '#fbbf24' : '#7dd3fc'); }
      const battF = t.hasSoc ? Math.max(0.06, Math.min(1, t.soc / 100)) : 0.06;
      const byL = (573 - (573 - 529) * battF).toFixed(1);
      const byR = (565 - (565 - 521) * battF).toFixed(1);
      const bp = g('batt-poly'); if (bp) bp.setAttribute('points', `656,573 672,565 672,${byR} 656,${byL}`);
      const bpBoat = g('batt-poly-boat');
      if (bpBoat) bpBoat.setAttribute('points', `623,489 ${(623 + 32 * battF).toFixed(1)},${(489 - 16 * battF).toFixed(1)} ${(623 + 32 * battF).toFixed(1)},${(468 - 16 * battF).toFixed(1)} 623,468`);
      const bpVan = g('batt-poly-van');
      if (bpVan) bpVan.setAttribute('points', `616,547 ${(616 + 55 * battF).toFixed(1)},${(547 + 27 * battF).toFixed(1)} ${(616 + 55 * battF).toFixed(1)},${(515 + 27 * battF).toFixed(1)} 616,515`);
      const bsTick = g('batt-plan-tick-svg');
      if (bsTick) {
        bsTick.style.display = t.hasPlan ? '' : 'none';
        if (t.hasPlan) {
          const pf = Math.max(0.06, Math.min(1, t.planSoc / 100));
          bsTick.setAttribute('y1', (573 - (573 - 529) * pf).toFixed(1));
          bsTick.setAttribute('y2', (565 - (565 - 521) * pf).toFixed(1));
        }
      }
      setTxt('svg-batt-pct', t.hasSoc ? `${t.soc.toFixed(0)}%` : '—');
      const fb = g('flow-batt');
      if (fb) { fb.style.display = Math.abs(t.battKw) >= 0.03 ? '' : 'none'; fb.classList.toggle('rev', t.battKw > 0.03); }

      // Solar
      const boxSol = g('box-solar'); if (boxSol) boxSol.classList.toggle('gvis-hidden', !t.hasSolar);
      const nodeSol = g('node-solar'); if (nodeSol) nodeSol.classList.toggle('gvis-hidden', !t.hasSolar);
      setShow('svg-solar', t.hasSolar);
      setShow('pin-solar', t.hasSolar);
      const fs = g('flow-solar'); if (fs) { fs.style.display = (t.hasSolar && t.pvKw > 0.05) ? '' : 'none'; fs.style.setProperty('--gvis-dur', t.pvKw > 4 ? '1.1s' : '2.0s'); }
      setTxt('solar-tag', t.solTag);
      setTxt('solar-val', this._formatPower(t.pvKw, 'kW'));
      setTxt('solar-sub', t.solDetail);
      const solStrEl = g('solar-strings');
      if (solStrEl) {
        const sChipsNow = this._renderBoxedPvStringsChipsHtml();
        solStrEl.style.display = sChipsNow ? '' : 'none';
        if (sChipsNow) solStrEl.innerHTML = sChipsNow;
      }
      const spc = g('solar-pace'); if (spc) { spc.style.display = t.solPaceTxt ? '' : 'none'; spc.className = `gvis-pace-chip ${t.solPaceCls}`; spc.textContent = t.solPaceTxt; }
      setTxt('n-solar-val', this._formatPower(t.pvKw, 'kW'));
      setTxt('n-solar-sub', `${t.pvDaily.toFixed(1)} kWh${t.solDeltaShort ? ` · ${t.solDeltaShort}` : ''}`);
      setTxt('n-solar-det', t.solDetail);

      // EV + Wallbox
      const boxEv = g('box-ev'); if (boxEv) boxEv.classList.toggle('gvis-hidden', !(t.hasEv && !this._kioskHideEvBox()));
      const nodeEv = g('node-ev'); if (nodeEv) nodeEv.classList.toggle('gvis-hidden', !t.hasEv);
      setShow('svg-ev', t.hasEv);
      setShow('pin-ev', t.hasEv);
      const fe = g('flow-ev'); if (fe) { fe.style.display = (t.hasEv && t.evKw > 0.1) ? '' : 'none'; fe.style.setProperty('--gvis-dur', t.evKw > 7 ? '1.0s' : '1.6s'); }
      setShow('tether-glow', t.hasEv && t.evKw > 0.1);
      const wl = g('wb-led'); if (wl) wl.setAttribute('stroke', t.wbLed);
      const et = g('ev-tag'); if (et) { et.textContent = t.evTag; et.className = `gvis-tag ${t.evTagCls}`; }
      setTxt('ev-val', this._fmtWattsOrKw(t.evKw, 2));
      setTxt('ev-sub', t.evLongSub);
      setTxt('n-ev-val', this._fmtWattsOrKw(t.evKw, 2));
      setTxt('n-ev-sub', t.evShortSub);
      setTxt('n-ev-det', t.evStatus);

      // Heat Pump + Spinning Fan RPM
      const boxHp = g('box-hp'); if (boxHp) boxHp.classList.toggle('gvis-hidden', !(t.hasHp && !this._kioskHideHpBox()));
      const nodeHp = g('node-hp'); if (nodeHp) nodeHp.classList.toggle('gvis-hidden', !t.hasHp);
      setShow('svg-hp', t.hasHp);
      setShow('pin-hp', t.hasHp);
      const fh = g('flow-hp'); if (fh) { fh.style.display = t.hpRunning ? '' : 'none'; fh.style.setProperty('--gvis-dur', t.hpKw > 2.2 ? '1.1s' : '1.8s'); }
      const rotor = g('hp-rotor');
      const blur = g('hp-blur');
      const air = g('hp-air');
      if (rotor) {
        rotor.classList.toggle('paused', !t.hpRunning);
        if (t.hpRunning) rotor.style.setProperty('--gvis-fan-dur', `${t.fanDurSec.toFixed(2)}s`);
      }
      if (blur) blur.setAttribute('stroke-opacity', t.hpRunning ? (t.hpKw >= 2.2 ? '0.26' : '0.12') : '0');
      if (air) {
        air.style.display = t.hpRunning ? '' : 'none';
        if (t.hpRunning) air.querySelectorAll('.gvis-hp-wisp').forEach((p) => p.style.setProperty('--gvis-air-dur', `${(t.fanDurSec * 2.1).toFixed(2)}s`));
      }
      setTxt('hp-tag', t.hpTag);
      setTxt('hp-val', `${this._fmtWattsOrKw(t.hpKw, 2)} · ${t.hpShortSub}`);
      setTxt('hp-sub', t.hpDetail);
      setTxt('n-hp-val', this._fmtWattsOrKw(t.hpKw, 2));
      setTxt('n-hp-sub', t.hpShortSub);
      setTxt('n-hp-det', t.hpDetail);

      // Smart Loads
      const boxLoad = g('box-load'); if (boxLoad) { boxLoad.classList.toggle('gvis-hidden', !t.hasSmartLoads); boxLoad.classList.toggle('ac-amber', t.slShedCount > 0); boxLoad.classList.toggle('ac-battery', t.slShedCount === 0); }
      const nodeLoad = g('node-load'); if (nodeLoad) { nodeLoad.classList.toggle('gvis-hidden', !t.hasSmartLoads); nodeLoad.classList.toggle('c-warn', t.slShedCount > 0); nodeLoad.classList.toggle('c-load', t.slShedCount === 0); }
      setShow('pin-load', t.hasSmartLoads);
      const lDot = g('n-load-dot'); if (lDot) lDot.style.background = t.slDot;
      setTxt('load-tag', t.slShortVal.toUpperCase());
      setTxt('load-val', t.slStatus);
      setTxt('load-sub', t.slDetail);
      setTxt('n-load-val', t.slShortVal);
      setTxt('n-load-sub', t.slShortSub);
      setTxt('n-load-det', t.slDetail);

      // Grid & Islanding (or Off-Grid Generator Live Update)
      if (ogOn) {
        setShow('grid-normal', false);
        setShow('grid-island', false);
        setShow('flow-gen', ogGenRunning);
        const genDot = g('gen-dot'); if (genDot) genDot.setAttribute('stroke', ogGenRunning ? '#c084fc' : '#a855f7');
        const boxGrid = g('box-grid'); if (boxGrid) { boxGrid.classList.remove('ac-island', 'ac-battery', 'ac-cyan', 'ac-solar', 'ac-amber'); boxGrid.classList.add(ogGen.fault_active ? 'ac-amber' : (ogGenRunning ? 'ac-solar' : 'ac-island')); }
        const gt = g('grid-tag'); if (gt) { gt.textContent = ogGen.fault_active ? 'START FAULT' : (ogGenRunning ? 'RUNNING' : (ogGen.in_favourable_hours === false ? 'QUIET HOURS' : 'STANDBY')); gt.className = `gvis-tag ${ogGen.fault_active || ogGenRunning ? 'amber' : 'purple'}`; }
        setTxt('grid-val', ogGenRunning ? `${ogGenKw.toFixed(1)} kW · Generating` : ogGenStatus);
        setTxt('grid-sub', ogGenSub);
        setTxt('grid-home-val', `Home Load: ${this._fmtWattsOrKw(t.demand.totalKw, 2)}`);
        setTxt('grid-home-pace', `${t.loadPaceTxt} pace ${t.loadDeltaTxt}`.trim());
        const ng = g('node-grid'); if (ng) { ng.classList.remove('c-island', 'c-battery', 'c-cyan', 'c-solar'); ng.classList.add(ogGenRunning ? 'c-solar' : 'c-island'); }
        const ngd = g('n-grid-dot'); if (ngd) ngd.style.background = ogGenRunning ? '#f59e0b' : '#a855f7';
        setTxt('n-grid-val', ogGenRunning ? `${ogGenKw.toFixed(1)} kW` : '0 W');
        setTxt('n-grid-sub', ogGenStatus);
        setTxt('n-grid-det', ogGenSub);
      } else {
        const gridColor = t.isExporting ? '#22c55e' : '#38bdf8';
        const gridFilter = t.isExporting ? 'url(#gvisGlowGreen)' : 'url(#gvisGlowCyan)';
        setShow('grid-normal', !t.isOffGrid);
        setShow('grid-island', t.isOffGrid);
        const fg = g('flow-grid');
        if (fg && !t.isOffGrid) {
          fg.style.display = Math.abs(t.gridKw) >= 0.03 ? '' : 'none';
          fg.setAttribute('stroke', gridColor);
          fg.setAttribute('filter', gridFilter);
          fg.classList.toggle('rev', !t.isExporting);
        }
        const fgb = g('flow-grid-base'); if (fgb) fgb.setAttribute('stroke', gridColor);
        const gd = g('grid-dot'); if (gd) gd.setAttribute('stroke', gridColor);
        const boxGrid = g('box-grid'); if (boxGrid) { boxGrid.classList.remove('ac-island', 'ac-battery', 'ac-cyan', 'ac-solar', 'ac-amber'); boxGrid.classList.add(t.isOffGrid ? 'ac-island' : (t.isExporting ? 'ac-battery' : 'ac-cyan')); }
        const gt = g('grid-tag'); if (gt) { gt.textContent = t.isOffGrid ? 'RELAY OPEN' : (t.isExporting ? `EXPORT ${this._formatRateMinor(t.expRateP, 1)}` : (t.impRateP !== null ? `IMPORT ${this._formatRateMinor(t.impRateP, 1)}` : 'GRID')); gt.className = `gvis-tag ${t.isOffGrid ? 'purple' : (t.isExporting ? 'green' : '')}`; }
        setTxt('grid-val', t.isOffGrid ? '0 W · Islanded' : t.gridFlow.text);
        setTxt('grid-sub', t.phaseSub);
        setTxt('grid-home-val', `Home Load: ${this._fmtWattsOrKw(t.demand.totalKw, 2)}`);
        setTxt('grid-home-pace', `${t.loadPaceTxt} pace ${t.loadDeltaTxt}`.trim());
        const ng = g('node-grid'); if (ng) { ng.classList.remove('c-island', 'c-battery', 'c-cyan', 'c-solar'); ng.classList.add(t.isOffGrid ? 'c-island' : (t.isExporting ? 'c-battery' : 'c-cyan')); }
        const ngd = g('n-grid-dot'); if (ngd) ngd.style.background = t.isOffGrid ? '#a855f7' : gridColor;
        setTxt('n-grid-val', t.isOffGrid ? '0 W' : (Math.abs(t.gridKw) >= 1 ? `${Math.abs(t.gridKw).toFixed(1)} kW` : `${Math.round(Math.abs(t.gridKw) * 1000)} W`));
        setTxt('n-grid-sub', t.isOffGrid ? 'Islanded' : (t.isExporting ? `Export · ${this._formatRateMinor(t.expRateP, 1)}` : (t.impRateP !== null ? `Import · ${this._formatRateMinor(t.impRateP, 1)}` : 'On-Grid')));
        setTxt('n-grid-det', t.phaseSub);
      }

      // Battery & Home nodes
      setTxt('n-batt-val', t.battValTxt);
      setTxt('n-batt-sub', t.battPlanSub);
      setTxt('n-batt-det', `${t.capKwh.toFixed(1)} kWh bank · Reserve ${t.floorPct.toFixed(0)}%`);
      setTxt('n-home-val', this._fmtWattsOrKw(t.demand.totalKw, 2));
      setTxt('n-home-sub', `${t.loadPaceTxt} pace ${t.loadDeltaTxt}`.trim());
      setTxt('n-home-det', `Base house: ${this._fmtWattsOrKw(t.demand.householdKw, 2)}`);

      // PhaseAssist Shield Ring
      setShow('pa-shield', t.paTier >= 1);
      setTxt('pa-shield-txt', `PA TIER ${t.paTier} ACTIVE`);

      this._syncVisualResponsiveClasses();
    }

    _renderSecondaryBatteryStrip() {
      const sb = this._wsMeta && this._wsMeta.secondary_battery;
      if (!sb || !sb.enabled) return '';
      const online = Boolean(sb.online);
      const socTxt = sb.soc_pct != null ? `${Number(sb.soc_pct).toFixed(0)}%` : '—';
      const pwrKw = Number(sb.battery_power_kw || 0);
      const pwrTxt = Math.abs(pwrKw) >= 0.05 ? `${pwrKw > 0 ? '+' : ''}${pwrKw.toFixed(2)} kW` : '0.0 kW';
      const pvKw = Number(sb.pv_power_kw || 0);
      const pvTxt = pvKw >= 0.05 ? ` · PV ${pvKw.toFixed(2)} kW` : '';
      const roleTxt = String(sb.role_status || (online ? 'Ready' : 'Offline'));
      const dotColor = !online ? '#FF5252' : (Math.abs(pwrKw) >= 0.1 ? '#00E676' : '#40C4FF');
      return `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:0 0 10px 0;padding:8px 12px;border-radius:11px;background:rgba(56,189,248,0.06);border:1px solid rgba(56,189,248,0.22);font-size:12px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span style="width:8px;height:8px;border-radius:999px;background:${dotColor};display:inline-block;"></span>
            <strong>${this._escHtml(sb.name || 'Secondary Battery')}</strong>
            <span style="color:var(--giq-cyan-txt);font-weight:700;">${socTxt}</span>
            <span style="color:var(--giq-text-mid);">${Number(sb.capacity_kwh || 0).toFixed(1)} kWh · ${pwrTxt}${pvTxt}</span>
          </div>
          <span style="font-size:11px;font-weight:600;color:var(--giq-text-mid);background:var(--giq-surf-2);padding:2px 9px;border-radius:999px;border:1px solid rgba(255,255,255,0.10);">${this._escHtml(roleTxt)}</span>
        </div>
      `;
    }

    _renderLiveTab() {
      const secStrip = this._renderSecondaryBatteryStrip();
      const inner = this._liveView === 'visual' ? this._renderVisualLiveTab() : this._renderClassicLiveTab();
      return secStrip ? `${secStrip}${inner}` : inner;
    }

    _renderClassicLiveTab() {
      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const variance = this._getBatteryVariance();
      const soc = variance.actualSoc;
      const hasSoc = soc !== null;
      const capKwh = this._getEffectiveBatteryCapacityKwh();
      const storedKwh = hasSoc ? (soc / 100) * capKwh : null;
      const floorPct = Number(this._attr('dispatcher_sensor', 'dynamic_reserve_floor_pct', 20));
      const usableKwh = hasSoc ? Math.max(0, ((soc - floorPct) / 100) * capKwh) : null;

      const gridPos = this._getGridModeInt();
      const isOffGrid = supportsIsland && gridPos === 2;
      const dispSwitchSt = this._st('dispatcher_enable');
      const hasValidDispSwitch = Boolean(
        dispSwitchSt && !['unknown', 'unavailable'].includes(String(dispSwitchSt.state).toLowerCase())
      );
      const dispatcherLive = this._isOn('dispatcher_enable');
      const activeMode = this._getActiveEssMode();
      const freeActive = this._isOn('free_energy_calendar');
      const evSmartSlotActive = Boolean(this._attr('ev_status_sensor', 'smart_slot_active', false));
      const smartSlotWholeHouse = Boolean(this._attr('ev_status_sensor', 'smart_slot_whole_house', true));
      const intDispatchActive = this._isOn('smart_slot_sensor') || evSmartSlotActive;
      const freeCap = this._num('free_energy_cap', 0);

      const hwApplied = this._attr('dispatcher_sensor', 'hardware_applied', true);
      const reasonCode = String(this._attr('dispatcher_sensor', 'decision_reason_code', ''));
      const decisionSummary = String(this._attr('dispatcher_sensor', 'decision_summary', ''));

      const isThreePhase = this._wsMeta && this._wsMeta.features ? Boolean(this._wsMeta.features.three_phase) : true;
      const l1Kw = Math.abs(this._readKw('phase_l1'));
      const l2Kw = Math.abs(this._readKw('phase_l2'));
      const l3Kw = Math.abs(this._readKw('phase_l3'));
      const demand = this._getDemandBreakdown();
      const maxPhaseKw = isThreePhase ? Math.max(l1Kw, l2Kw, l3Kw) : Math.abs(demand.totalKw);
      const highPhase = maxPhaseKw > 5.5;

      const alerts = [];
      const _acDataLive = this._getScopedAdapterData(null);
      const _outInfo = _acDataLive.gridOutages || this._attr('dispatcher_sensor', 'grid_outage', null);
      if (_outInfo && typeof _outInfo === 'object' && _outInfo.banner_visible) {
        if (_outInfo.active && _outInfo.active_outage) {
          const ao = _outInfo.active_outage;
          alerts.push(`<div class="alert alert-red" data-open-outage-log style="cursor:pointer;"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Grid Power Outage Active — Battery Backup (${this._escHtml(ao.duration_label || '0s')})</div><div class="alert-sub">${this._escHtml(ao.trigger_state || 'Utility grid lost')} · ${Number(ao.backed_up_kwh || 0).toFixed(2)} kWh backed up · Holding Self-Use &amp; EV paused · Tap to view 90-day log.</div></div></div>`);
        } else if (_outInfo.last_outage) {
          const lo = _outInfo.last_outage;
          const socTxt = (lo.start_soc_pct != null && lo.end_soc_pct != null) ? ` · SoC ${Number(lo.start_soc_pct).toFixed(0)}%→${Number(lo.end_soc_pct).toFixed(0)}%` : '';
          alerts.push(`<div class="alert alert-amber" data-open-outage-log style="cursor:pointer;"><div class="alert-dot"></div><div class="alert-body" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;width:100%;"><div><div class="alert-title">Grid Outage Protected · ${this._escHtml(lo.start_label || '')} (${this._escHtml(lo.duration_label || '')})</div><div class="alert-sub">${Number(lo.backed_up_kwh || 0).toFixed(2)} kWh backed up${socTxt} · ${Number(_outInfo.count_90d || 1)} in 90d · Tap to view 90-day log.</div></div><button type="button" class="ac-btn" data-outage-dismiss="${this._escHtml(lo.id || '')}" style="flex-shrink:0;">Dismiss</button></div></div>`);
        }
      }
      if ((hasValidDispSwitch && !dispatcherLive) || activeMode === 'Stop') {
        alerts.push(`<div class="alert alert-red" data-action="resume-auto"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">GridIQ Control Stopped — Manual Mode Active</div><div class="alert-sub">Automated export and inverter switching are paused. Tap here or select Auto to resume.</div></div></div>`);
      } else if (hwApplied === false && reasonCode !== 'advisory_only' && reasonCode !== 'shadow_mode' && reasonCode !== 'read_only_no_control_entities' && !(this._config && this._config.monitor_only) && decisionSummary) {
        alerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Inverter Dispatch Notice</div><div class="alert-sub">${this._escHtml(decisionSummary)}</div></div></div>`);
      }
      if (freeActive) {
        alerts.push(`<div class="alert alert-cyan"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Free Energy Session Active</div><div class="alert-sub">${freeCap > 0 ? `Capped import active (${freeCap.toFixed(1)} kWh ceiling)` : 'Uncapped full-speed charging'}</div></div></div>`);
      }
      if (intDispatchActive) {
        const slotSub = smartSlotWholeHouse
          ? 'Supplier smart charging slot active — whole-home cheap rate & battery coordination running.'
          : 'Supplier EV-only smart charging slot active.';
        alerts.push(`<div class="alert alert-blue"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Supplier Smart Charging Slot Active</div><div class="alert-sub">${slotSub}</div></div></div>`);
      }
      if (highPhase) {
        const phaseDetail = isThreePhase ? `L1: ${l1Kw.toFixed(1)}kW · L2: ${l2Kw.toFixed(1)}kW · L3: ${l3Kw.toFixed(1)}kW (7.0 kW On-Grid guard)` : `Total demand ${demand.totalKw.toFixed(1)}kW approaching 7.0 kW threshold`;
        alerts.push(`<div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">High Phase Load (${maxPhaseKw.toFixed(1)} kW)</div><div class="alert-sub">${phaseDetail}</div></div></div>`);
      }

      const pvKw = Math.max(0, this._readKw('pv_power'));
      const solar = this._getSolarBreakdown();
      const battKw = this._readBatteryPowerKw();
      const gridKw = this._readKw('grid_power');
      const gridFlow = this._formatGridFlow(gridKw);
      const exportDaily = this._st('grid_export_daily') ? this._num('grid_export_daily', 0) : Number(this._attr('actual_rebate_today', 'export_kwh', 0)) || 0;
      const netCost = this._num('net_cost_today', 0);

      const rawRate = this._st('active_export_rate') ? this._num('active_export_rate', 0) : Number(this._attr('dispatcher_sensor', 'current_agile_export_rate_p', 0)) || 0;
      const exportRateP = Math.abs(rawRate) > 0 && Math.abs(rawRate) < 1 ? rawRate * 100 : rawRate;

      const ledgerTipParts = [];
      if (this._st('actual_spend_today')) ledgerTipParts.push(`Spend: £${this._num('actual_spend_today', 0).toFixed(2)}`);
      if (this._st('actual_rebate_today')) ledgerTipParts.push(`Rebate: £${this._num('actual_rebate_today', 0).toFixed(2)}`);
      if (this._st('active_import_rate')) {
        const impRaw = this._num('active_import_rate', 0);
        ledgerTipParts.push(`Import: ${(Math.abs(impRaw) > 0 && Math.abs(impRaw) < 1 ? impRaw * 100 : impRaw).toFixed(1)}p/kWh`);
      }
      const ledgerTipAttr = ledgerTipParts.length ? ` data-tip="${this._escHtml(ledgerTipParts.join(' · '))}"` : '';

      const activePairingLabel = String(
        this._attr('simulator_sensor', 'active_pairing_label', '') ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.active_pairing_label) ||
        this._str('tariff_strategy', '')
      );
      const predEndNet = this._getActiveEstimatedTodayNetGbp();

      const debugStatus = this._attr('dispatcher_sensor', 'debug_status', 'Standing By');
      const runwayHrs = this._attr('dispatcher_sensor', 'runway_hours_remaining', null);
      const runwayTarget = this._attr('dispatcher_sensor', 'runway_horizon_target', '');
      const tonightSoc = this._num('overnight_target', 0);
      const brain = this._buildBrainSummary(debugStatus, decisionSummary, runwayHrs, runwayTarget);

      const hasPlan = variance.planSocNow !== null;
      const hasVariance = hasSoc && hasPlan;
      const varSign = variance.deltaPct > 0 ? '+' : '';
      const varCls = variance.status === 'ahead' ? 'var-ahead' : variance.status === 'behind' ? 'var-behind' : 'var-neutral';
      const varLbl = variance.status === 'ahead' ? 'Ahead' : variance.status === 'behind' ? 'Behind' : 'On Plan';

      const battFlowLabel = battKw > 0.03
        ? `<span class="cyan"> · Charging ${this._formatCompactKw(battKw)}</span>`
        : (battKw < -0.03 ? `<span class="green"> · Discharging ${this._formatCompactKw(battKw)}</span>` : '');

      const solarShimmer = this._buildPerformanceShimmer(
        'solar',
        pvKw,
        this._getPredictedSolarSlotKw(),
        true,
        'Solar',
        this._buildSolarTipSuffix(solar)
      );
      const demandShimmer = this._buildPerformanceShimmer(
        'demand',
        demand.householdKw,
        this._getPredictedHouseholdDemandKw(),
        false,
        'Household Demand',
        `Total Demand: ${demand.totalKw.toFixed(2)} kW`
      );
      this._pendingShimmerRates = { solar: solarShimmer.rate, demand: demandShimmer.rate };

      return `
        ${alerts.length ? `<div class="alerts-stack">${alerts.join('')}</div>` : ''}
        <div class="live-cockpit">
          <div class="hero-card ${isOffGrid ? 'hero-offgrid' : ''}">
            <div class="hero-top">
              <div>
                <div class="hero-eyebrow" data-live="batt-eyebrow">HOME BATTERY${battFlowLabel}</div>
                <div class="hero-soc" data-live="batt-soc">${hasSoc ? `${soc.toFixed(1)}% <span class="hero-kwh">/ ${storedKwh.toFixed(1)} kWh</span>` : `—% <span class="hero-kwh">/ — kWh</span>`}</div>
              </div>
              <div class="hero-pills">
                <span class="var-pill ${varCls}" data-live="batt-var-wrap" style="${hasVariance ? '' : 'display:none;'}"${hasVariance ? ` data-tip="Live battery SoC vs. simulated plan (${variance.planSocNow.toFixed(1)}%)."` : ''}>${hasVariance ? `${varLbl} ${varSign}${variance.deltaPct.toFixed(1)}%` : ''}</span>
                <div class="status-pill ${isOffGrid ? 'pill-purple' : 'pill-green'}"><span class="pill-pulse"></span>${isOffGrid ? 'Islanded • 0W' : 'On-Grid'}</div>
              </div>
            </div>
            <div class="bar-track" data-tip="Amber tick = Dynamic Reserve Floor (${floorPct.toFixed(1)}%). Purple tick = Simulated Plan SoC. Effective capacity: ${capKwh.toFixed(2)} kWh.">
              <div class="bar-fill" data-live="batt-bar-fill" style="width:${hasSoc ? Math.min(100, Math.max(0, soc)) : 0}%"></div>
              <div class="bar-marker" data-live="batt-floor-marker" style="left:${Math.min(98, Math.max(2, floorPct))}%"></div>
              <div class="bar-plan-marker" data-live="batt-plan-marker" style="${hasPlan ? `left:${Math.min(98, Math.max(2, variance.planSocNow))}%` : 'display:none;'}"></div>
            </div>
            <div class="hero-footer">
              <span class="tick-legend" data-live="batt-floor-footer"><i class="tick-swatch" style="background:#FFB300"></i>Floor: <strong>${floorPct.toFixed(1)}%</strong> (${hasSoc ? usableKwh.toFixed(1) : '—'} kWh usable)</span>
              <span class="tick-legend" data-live="batt-plan-footer" style="${hasPlan ? '' : 'display:none;'}" data-tip="Purple vertical tick on the battery bar marks the simulated plan SoC right now."><i class="tick-swatch" style="background:#E040FB"></i>Plan: <strong>${hasPlan ? variance.planSocNow.toFixed(1) : '0.0'}%</strong></span>
              <span>Tonight: <strong>${tonightSoc.toFixed(0)}%</strong></span>
            </div>
          </div>

          <div class="stats-grid">
            <div class="stat-tile${solarShimmer.active ? ' has-shimmer' : ''}" data-live="solar-tile"${this._formatShimmerStyleAttr(solarShimmer)}${solarShimmer.tip ? ` data-tip="${this._escHtml(solarShimmer.tip)}"` : ''}>
              <div class="shimmer-ring"><div class="shimmer-spinner" data-live="solar-spinner" style="--shim-delay:${solarShimmer.delaySec.toFixed(3)}s;"></div></div>
              <div class="stat-label">SOLAR</div>
              <div class="stat-val amber" data-live="solar-val">${this._formatPower(pvKw, 'kW')}</div>
              <div class="demand-bar" data-live="solar-bar">${this._renderSolarBarHtml(solar)}</div>
              <div class="demand-legend" data-live="solar-sub">${this._renderSolarLegendHtml(solar)}</div>
            </div>
            <div class="stat-tile${demandShimmer.active ? ' has-shimmer' : ''}" data-live="demand-tile"${this._formatShimmerStyleAttr(demandShimmer)}${demandShimmer.tip ? ` data-tip="${this._escHtml(demandShimmer.tip)}"` : ''}>
              <div class="shimmer-ring"><div class="shimmer-spinner" data-live="demand-spinner" style="--shim-delay:${demandShimmer.delaySec.toFixed(3)}s;"></div></div>
              <div class="stat-label">TOTAL DEMAND</div>
              <div class="stat-val blue" data-live="demand-val">${this._fmtWattsOrKw(demand.totalKw, 2)}</div>
              <div class="demand-bar" data-live="demand-bar">${this._renderDemandBarHtml(demand)}</div>
              <div class="demand-legend" data-live="demand-sub">${this._renderDemandLegendHtml(demand)}</div>
            </div>
            <div class="stat-tile ${isOffGrid ? 'tile-purple' : ''}">
              <div class="stat-label">${isOffGrid ? 'GRID (ISOLATED)' : 'GRID'}</div>
              <div class="stat-val ${isOffGrid ? 'purple' : gridFlow.colorClass}" data-live="grid-val">${isOffGrid ? '0 W' : gridFlow.text}</div>
              <div class="stat-sub" data-live="grid-sub">${exportDaily.toFixed(1)} kWh exported today</div>
            </div>
            <div class="stat-tile" data-live="ledger-tile"${ledgerTipAttr}>
              <div class="stat-label">NET LEDGER TODAY</div>
              <div class="stat-val ${netCost <= 0 ? 'green' : 'teal'}" data-live="ledger-val">${this._formatSignedGBP(netCost)}</div>
              <div class="stat-sub" data-live="ledger-sub">Est. End: <strong class="${predEndNet <= 0 ? 'green' : 'amber'}">${this._formatSignedGBP(predEndNet)}</strong> · ${exportRateP.toFixed(1)}p/kWh</div>
            </div>
          </div>

          ${this._renderShadowModeBanner()}
          ${this._renderPlanOverrideBanner()}
          ${this._renderLiveFlexibilityBanner()}

          <div class="brain-card" data-nav="agenda">
            <div class="brain-icon">🧠</div>
            <div class="brain-text"><div class="brain-title" data-live="brain-title">${this._escHtml(brain.headline)}</div><div class="brain-sub" data-live="brain-sub">${this._escHtml(brain.subline)}</div></div>
            <div class="brain-arrow">›</div>
          </div>

          ${this._renderLiveLatestDecisionPeek()}
          ${this._renderEssModeCard(activeMode, activePairingLabel)}
          ${this._renderPlanOverrideDrawer()}
        </div>
      `;
    }

    // -------------------------------------------------------------------------
    // AGENDA TAB: CLICKABLE MULTI-SUPPLIER REAL-NAME CARDS + TODAY/TOM/48H
    // -------------------------------------------------------------------------
    _renderAgendaTab() {
      const testReplay = Boolean(this._attr('simulator_sensor', 'test_override_active', false));
      const activeId = this._getActivePairingId();
      const selectedPlan = this._getSelectedPairingPlan();
      const selectedId = selectedPlan.pairing_id || activeId;
      const summaries = this._getComparisonSummaries();

      const horizon = this._agendaHorizon;
      const isTomorrow = horizon === 'Tomorrow';
      const is48h = horizon === '48h';
      const isViewingActive = !testReplay && selectedId === activeId;
      const actualSlotsUsed = Number(this._attr('simulator_sensor', 'active_track_actual_slots_used', 0)) || 0;
      const lastCalc = this._attr('simulator_sensor', 'last_recalculated', '—');
      const regionCode =
        (this._tariffPlansData && this._tariffPlansData.region) ||
        (this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.region) ||
        this._attr('simulator_sensor', 'tariff_region', 'C');

      const costForHorizon = (s) => {
        if (is48h) return Number(s.total_48h_net_gbp || 0);
        if (isTomorrow) return Number(s.tomorrow_net_gbp || 0);
        return Number(s.today_net_gbp || 0);
      };

      const sortedSummaries = [...summaries].sort((a, b) => {
        if (a.pairing_id === activeId) return -1;
        if (b.pairing_id === activeId) return 1;
        return costForHorizon(a) - costForHorizon(b);
      });

      const minCost = sortedSummaries.length
        ? Math.min(...sortedSummaries.map(costForHorizon))
        : 0;
      const activeSummary = sortedSummaries.find((s) => s.pairing_id === activeId) || null;
      const activeCost = activeSummary ? costForHorizon(activeSummary) : minCost;

      const cardsHtml = sortedSummaries.length
        ? sortedSummaries.map((s) => {
            const cVal = costForHorizon(s);
            const isBest = Math.abs(cVal - minCost) < 0.005;
            const isAct = s.pairing_id === activeId;
            const isSel = s.pairing_id === selectedId;
            const diffVsBest = cVal - minCost;
            const saveVsActive = activeCost - cVal;

            let metaLine = '';
            if (isBest) {
              metaLine = !isAct && saveVsActive >= 0.01
                ? `Cheapest · Save <strong>£${saveVsActive.toFixed(2)}</strong> vs active`
                : 'Cheapest in portfolio';
            } else {
              metaLine = `+£${diffVsBest.toFixed(2)} vs best`;
            }

            if (horizon === 'Today' && Number.isFinite(Number(s.total_48h_net_gbp))) {
              metaLine += ` · 48h <strong>${this._formatSignedGBP(Number(s.total_48h_net_gbp))}</strong>`;
            }

            const carryHtml = horizon === 'Today' && s.carryover_note
              ? `<div class="tc-carry">${this._escHtml(s.carryover_note)}</div>`
              : '';

            return `
              <button type="button" class="tariff-card ${isBest ? 'tc-best' : ''} ${isSel ? 'tc-selected' : ''}" data-pairing-id="${this._escHtml(s.pairing_id)}" data-tip="Click to inspect the ${this._escHtml(horizon)} battery trajectory and slot plan for ${this._escHtml(s.label)}.">
                <div class="tc-top">
                  <div class="tc-name">${this._escHtml(s.label)}</div>
                  <div class="tc-badges">
                    ${isAct ? '<span class="tc-pill tc-pill-active">Active</span>' : ''}
                    ${isBest ? '<span class="tc-pill tc-pill-best">Best</span>' : ''}
                  </div>
                </div>
                <div class="tc-val ${cVal <= 0 ? 'green' : ''}">${this._formatSignedGBP(cVal)}</div>
                <div class="tc-meta">${metaLine}</div>
                ${carryHtml}
              </button>
            `;
          }).join('')
        : `<div class="chart-card"><div class="empty-row">Calculating multi-supplier 48h tariff comparisons...</div></div>`;

      const planToday = Array.isArray(selectedPlan.plan) ? selectedPlan.plan : [];
      const planTomorrow = Array.isArray(selectedPlan.plan_tomorrow) ? selectedPlan.plan_tomorrow : [];
      const rawPlan = is48h
        ? [...planToday.map((r) => ({ ...r, _dayTag: 'Today' })), ...planTomorrow.map((r) => ({ ...r, _dayTag: 'Tomorrow' }))]
        : (isTomorrow ? planTomorrow : planToday);
      const activeRows = rawPlan.filter((r) => r && (r.state === '📥' || r.state === '📤' || r.window_type === 'vpp_yield' || r.window_type === 'power_down' || r.window_type === 'power_up'));

      const variance = this._getBatteryVariance();

      const winBadgeMeta = {
        power_up: { label: 'Power Up', cls: 'badge-cyan', icon: WINDOW_BADGE_SVGS.power_up },
        power_down: { label: 'Power Down', cls: 'badge-gold', icon: WINDOW_BADGE_SVGS.power_down },
        vpp_yield: { label: 'VPP Yield', cls: 'badge-teal', icon: WINDOW_BADGE_SVGS.vpp_yield },
        free: { label: 'Free', cls: 'badge-cyan', icon: WINDOW_BADGE_SVGS.free },
        intelligent: { label: 'Smart Slot', cls: 'badge-emerald', icon: WINDOW_BADGE_SVGS.intelligent },
        offpeak: { label: 'Off-Peak', cls: 'badge-blue', icon: WINDOW_BADGE_SVGS.offpeak },
        peak_topup: { label: 'Peak Top-Up', cls: 'badge-amber', icon: WINDOW_BADGE_SVGS.peak_topup },
        peak: { label: 'Peak', cls: 'badge-purple', icon: WINDOW_BADGE_SVGS.peak },
      };

      let dividerInserted = false;
      let tomorrowDividerInserted = false;
      const bodyRowsHtml = activeRows.length
        ? activeRows.map((r) => {
            const isActual = Boolean(r.actual);
            let prefixDivider = '';
            if (isViewingActive && !isTomorrow && !dividerInserted && !isActual && actualSlotsUsed > 0) {
              dividerInserted = true;
              prefixDivider += `<tr class="row-divider-banner"><td colspan="8">▲ Metered Actuals · Live 48h Plan Forecast from ${this._escHtml(lastCalc)} ▼</td></tr>`;
            }
            if (is48h && r._dayTag === 'Tomorrow' && !tomorrowDividerInserted) {
              tomorrowDividerInserted = true;
              prefixDivider += `<tr class="row-divider-banner"><td colspan="8">── Tomorrow (Day 2 · Cross-Day Plan) ──</td></tr>`;
            }

            const isCharge = r.state === '📥';
            const isHold = Boolean(r.offpeak_hold);
            const winType = r.window_type || (
              Number(r.import_p) <= 0
                ? 'free'
                : (Boolean(r.peak_charge) && isCharge ? 'peak_topup' : (isCharge ? 'offpeak' : 'peak'))
            );
            const meta = winBadgeMeta[winType] || winBadgeMeta.peak;
            const flexLblLow = String(r.flex_label || '').toLowerCase();
            let winBadgeLabel = meta.label;
            if (winType === 'vpp_yield') {
              winBadgeLabel = flexLblLow.includes('axle') ? 'Axle VPP' : meta.label;
            } else if (winType === 'power_down') {
              if (flexLblLow.includes('axle')) winBadgeLabel = 'Axle Export';
            } else if (winType === 'power_up' || winType === 'free') {
              if (flexLblLow.includes('axle')) winBadgeLabel = 'Axle Import';
              else if (flexLblLow.includes('happy hour')) winBadgeLabel = 'Happy Hour';
              else if (flexLblLow.includes('edf')) winBadgeLabel = 'EDF Perks';
            }

            let actLabel = '';
            let actCls = 'purple';
            if (winType === 'vpp_yield') {
              actLabel = 'VPP Hold';
              actCls = 'teal';
            } else if (isCharge) {
              if (winType === 'peak_topup') {
                actLabel = `${Number(r.kw || 10).toFixed(1)}kW${r.limit ? `→${r.limit}%` : ''}`;
                actCls = 'amber';
              } else if (winType === 'free' || winType === 'power_up') {
                actLabel = Number(r.kw) > 0 ? `${Number(r.kw).toFixed(1)}kW` : winBadgeLabel;
                actCls = 'cyan';
              } else if (winType === 'intelligent') {
                actLabel = Number(r.kw) > 0 ? `${Number(r.kw).toFixed(1)}kW` : 'Smart Chg';
                actCls = 'green';
              } else if (isHold) {
                actLabel = `${Number(r.kw || 0).toFixed(1)}kW`;
                actCls = 'teal';
              } else {
                actLabel = Number(r.kw) > 0 ? `${Number(r.kw).toFixed(1)}kW` : 'Charge';
                actCls = 'green';
              }
            } else if (winType === 'power_down') {
              actLabel = Number(r.kw) > 0 ? `${Number(r.kw).toFixed(1)}kW` : 'Hold';
              actCls = 'amber';
            } else {
              actLabel = `${Number(r.kw || 10).toFixed(1)}kW`;
              actCls = 'purple';
            }

            const costVal = Number(r.cost || 0);
            const timeStr = is48h
              ? String(r.time || '')
              : String(r.time || '').replace(/^[A-Za-z]{3}\s+/, '');
            const evAgendaTag = Number(r.ev_kw || 0) >= 0.5 ? ` · EV ${Number(r.ev_kw).toFixed(1)}kW${r.ev_vehicle ? ` (${r.ev_vehicle})` : ''}` : '';
            let thermalAgendaTag = '';
            try {
              const _ct = this._attr('predicted_hp', 'coupled_thermal', null) || (this._wsMeta && this._wsMeta.coupled_thermal) || null;
              const _dhwA = (this._st('dhw_result') && this._st('dhw_result').attributes) || {};
              const _slotHr = parseInt(String(timeStr || '').slice(0, 2), 10);
              const _parts = [];
              if (_ct && Array.isArray(_ct.recommended_hourly_modes) && Number.isFinite(_slotHr)) {
                const _mRow = _ct.recommended_hourly_modes.find((hm) => {
                  const dtS = String(hm && hm.datetime ? hm.datetime : '');
                  return parseInt(dtS.slice(11, 13), 10) === _slotHr;
                });
                const _mLbl = String((_mRow && _mRow.mode) || '');
                if (_mLbl.includes('Pre-Heat') || _mLbl.includes('Boost')) _parts.push(`HP Pre-Heat (${Number(_mRow.target_c).toFixed(1)}°C)`);
                else if (_mLbl.includes('Coast')) _parts.push(`HP Coast (${Number(_mRow.target_c).toFixed(1)}°C)`);
              }
              const _dhwT = String(_dhwA.target_start_time || '');
              const _dhwHr = _ct && _ct.recommended_dhw_hour != null ? Number(_ct.recommended_dhw_hour) : (_dhwT ? parseInt(_dhwT.slice(0, 2), 10) : NaN);
              if (Number.isFinite(_slotHr) && Number.isFinite(_dhwHr) && _slotHr === _dhwHr) _parts.push('DHW Boost');
              if (winType === 'free' || winType === 'power_up' || winType === 'intelligent') {
                if (_dhwA.smart_dhw_boost_active) _parts.push('DHW 1x Boost');
                if (_dhwA.smart_immersion_boost_active) _parts.push('Immersion');
              }
              if (_parts.length) thermalAgendaTag = ` · ${_parts.join(' · ')}`;
            } catch (_e) {}
            let applianceAgendaTag = '';
            try {
              const _defApps = (this._wsMeta && this._wsMeta.deferrable_appliances && Array.isArray(this._wsMeta.deferrable_appliances.appliances))
                ? this._wsMeta.deferrable_appliances.appliances
                : [];
              const _rowStartMs = Number(r.start_ms || 0);
              const _slotDurMs = (this._getPlanSlotMinutes(selectedPlan) === 15 ? 15 : 30) * 60000;
              if (_defApps.length && _rowStartMs > 0) {
                const _appParts = [];
                for (const _a of _defApps) {
                  if (!_a || !_a.scheduled || !_a.best_start_iso || !_a.best_end_iso) continue;
                  const _aStartMs = Date.parse(_a.best_start_iso);
                  const _aEndMs = Date.parse(_a.best_end_iso);
                  if (!Number.isFinite(_aStartMs) || !Number.isFinite(_aEndMs)) continue;
                  if (_rowStartMs < _aEndMs && (_rowStartMs + _slotDurMs) > _aStartMs) {
                    const _steps = (_a.profile && Array.isArray(_a.profile.active_steps_15m)) ? _a.profile.active_steps_15m : [];
                    let _slotKwh = 0;
                    for (let _j = 0; _j < _steps.length; _j++) {
                      const _qMs = _aStartMs + (_j * 900000);
                      if (_qMs >= _rowStartMs && _qMs < (_rowStartMs + _slotDurMs)) {
                        _slotKwh += Number(_steps[_j] || 0);
                      }
                    }
                    const _progSfx = _a.selected_programme ? ` [${_a.selected_programme}]` : '';
                    _appParts.push(_slotKwh >= 0.01 ? `${_a.name}${_progSfx} (${_slotKwh.toFixed(2)} kWh)` : `${_a.name}${_progSfx}`);
                  }
                }
                if (_appParts.length) applianceAgendaTag = ` · ${_appParts.join(' · ')}`;
              }
            } catch (_e) {}
            const reasonTxt = (r.reason ? String(r.reason) : '') + evAgendaTag + thermalAgendaTag + applianceAgendaTag;
            const rowKey = `${horizon}_${selectedId}_${r.time}`;
            const isSelected = this._agendaSelectedIdx === rowKey;
            const actTitle = reasonTxt ? ` title="${this._escHtml(reasonTxt)}"` : '';
            const detailRow = isSelected && reasonTxt
              ? `<tr class="row-why-banner"><td colspan="8">💡 ${this._escHtml(reasonTxt)}</td></tr>`
              : '';

            const isUnconfirmed = (isCharge && r.confirmed_imp === false) || (!isCharge && r.confirmed_exp === false);
            const timeTags = `${isActual ? '<span class="act-tag">ACT</span>' : ''}${isHold ? '<span class="hold-tag">HOLD</span>' : ''}${isUnconfirmed ? '<span class="est-tag">EST</span>' : ''}`;

            return `${prefixDivider}<tr class="${isActual ? 'row-actual' : ''}${isSelected ? ' row-selected' : ''}" data-agenda-row="${this._escHtml(rowKey)}"${actTitle}><td class="mono">${this._escHtml(timeStr)}${timeTags}</td><td><span class="badge ${meta.cls}">${meta.icon}<span>${this._escHtml(winBadgeLabel)}</span></span></td><td>${this._formatRateMinor(Number(r.import_p), 1)}</td><td><strong>${this._formatRateMinor(Number(r.export_p), 1)}</strong></td><td class="${actCls}"><strong>${this._escHtml(actLabel)}</strong></td><td>${Number(r.soc)}%</td><td class="${costVal < 0 ? 'green' : 'red'}">${this._formatSignedGBP(costVal)}</td><td><strong>${this._formatSignedGBP(Number(r.total || 0))}</strong></td></tr>${detailRow}`;
          }).join('')
        : `<tr><td colspan="8" class="empty-row">No active charge or export slots scheduled for ${horizon}.</td></tr>`;

      const meteredSuffix = isViewingActive && !isTomorrow && actualSlotsUsed > 0 ? ` · ${actualSlotsUsed} metered` : '';

      return `
        ${this._renderShadowModeBanner()}
        ${this._renderPlanOverrideBanner()}
        ${testReplay ? `<div class="alerts-stack"><div class="alert alert-amber"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Offline Test Replay Mode Active</div><div class="alert-sub">Agenda reflects replayed spike rates (live peak charging is blocked). Run Tariff Sim normally to restore live rates.</div></div></div></div>` : ''}

        <div class="tariff-compare-grid">${cardsHtml}</div>

        <div class="filter-bar">
          <div class="seg-group">
            <button class="seg-btn ${horizon === 'Today' ? 'active' : ''}" data-horizon="Today">Today</button>
            <button class="seg-btn ${horizon === 'Tomorrow' ? 'active' : ''}" data-horizon="Tomorrow">Tomorrow</button>
            <button class="seg-btn ${horizon === '48h' ? 'active' : ''}" data-horizon="48h">48h</button>
          </div>
          <span class="agenda-freshness">${this._getPlanSlotMinutes(selectedPlan) === 15 ? '<strong>15m EU</strong> · ' : `DNO <strong>${this._escHtml(regionCode)}</strong> · `}Updated <strong>${this._escHtml(lastCalc)}</strong>${this._escHtml(meteredSuffix)}</span>
        </div>

        ${this._buildTrajectorySvg(variance, horizon, selectedPlan)}

        <div class="table-wrap">
          <table class="agenda-table">
            <thead><tr><th>Time</th><th>Window</th><th>Imp</th><th>Exp</th><th>Action</th><th>SoC</th><th>Slot</th><th>Total</th></tr></thead>
            <tbody>${bodyRowsHtml}</tbody>
          </table>
        </div>

        ${this._renderAgendaDeferrableStrip()}

        ${this._getOffGridMeta().enabled ? '' : this._renderRatesTab(true)}
        ${this._renderPlanExplainerDrawer()}
        ${this._renderDecisionTimelineDrawer()}
        ${this._renderFlexibilityDrawer()}
        ${this._renderEnergyPaceDrawer()}
      `;
    }

    _renderAgendaDeferrableStrip() {
      const defMeta = (this._wsMeta && this._wsMeta.deferrable_appliances) || null;
      const defApps = (defMeta && Array.isArray(defMeta.appliances)) ? defMeta.appliances : [];
      if (!defApps.length) return '';
      const queuedCnt = defApps.filter((a) => a.scheduled).length;
      const rowsHtml = defApps.map((a) => {
        const winTxt = a.window_label || ((a.earliest_start === a.latest_finish || (a.earliest_start === '00:00' && a.latest_finish === '23:59')) ? 'Anytime (24h)' : `${a.earliest_start}–${a.latest_finish}`);
        const costTxt = `Est. ${Number(a.est_cost_p || 0).toFixed(0)}p${Number(a.savings_p || 0) > 0 ? ` (saves ~${Number(a.savings_p).toFixed(0)}p)` : ''}`;
        const liveProgSt = (a.programme_entity && this._hass && this._hass.states) ? this._hass.states[a.programme_entity] : null;
        const curProg = a.selected_programme || (liveProgSt && !['unknown', 'unavailable', 'none', ''].includes(String(liveProgSt.state || '').toLowerCase()) ? String(liveProgSt.state) : '');
        const rawProgOpts = (liveProgSt && liveProgSt.attributes && Array.isArray(liveProgSt.attributes.options) && liveProgSt.attributes.options.length)
          ? liveProgSt.attributes.options
          : (Array.isArray(a.programme_options) ? a.programme_options : []);
        const progOpts = Array.from(new Set(rawProgOpts.map((o) => String(o == null ? '' : o).trim()).filter((s) => s && (s.toLowerCase() !== 'program 0 (0)' || s === String(curProg)))));
        const progSelHtml = progOpts.length
          ? `<select class="def-select" title="Select appliance programme (auto-updates 15m curve)" data-def-prog-slot="${this._escHtml(a.slot_id)}">${progOpts.map((opt) => `<option value="${this._escHtml(opt)}" ${String(opt) === String(curProg) ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select>`
          : '';
        const pillHtml = a.running
          ? `<span class="def-badge running">Running</span>`
          : (a.queued
            ? `<button type="button" class="def-btn cancel" data-def-cancel="${this._escHtml(a.slot_id)}">Cancel Queue</button>`
            : (a.recurring || a.ready_state === true
              ? `<span class="def-badge learned">Auto-Scheduled</span>`
              : `<button type="button" class="def-btn primary" data-def-queue="${this._escHtml(a.slot_id)}">Queue (${this._escHtml(a.best_start_label || '—')})</button>`));
        return `<div class="def-agenda-row">
          <div class="def-agenda-info">
            <strong>${this._escHtml(a.name)}</strong>
            <span class="def-badge">${this._escHtml(a.status)}</span>
            ${a.event_tag ? `<span class="def-badge event">⚡ ${this._escHtml(a.event_tag)}</span>` : ''}
            <span>${this._escHtml(winTxt)} · ${this._escHtml(costTxt)}</span>
          </div>
          <div class="def-actions">${progSelHtml}${pillHtml}</div>
        </div>`;
      }).join('');
      return `<div class="def-agenda-strip">
        <div class="def-agenda-hd">
          <span class="def-agenda-title">Scheduled Appliances (${queuedCnt}/${defApps.length} Active)</span>
          <button type="button" class="def-btn" data-def-open-learning>Edit 15m Profiles →</button>
        </div>
        <div class="def-agenda-list">${rowsHtml}</div>
      </div>`;
    }

    _renderPenceStepper({ key, label, valueGbp, colorClass, unit, maxP, stepBtn }) {
      const penceVal = (valueGbp * 100).toFixed(2);
      return `
        <div class="ctrl-box">
          <div class="slider-top">
            <span class="ctrl-label">${label}</span>
            <span class="slider-val ${colorClass}" data-gbp-unit="${unit}">£${valueGbp.toFixed(4)}${unit}</span>
          </div>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-target="${key}" data-step="-${stepBtn}" aria-label="Decrease ${label}">−</button>
            <div class="step-inp-wrap">
              <input type="number" class="step-inp" min="0" max="${maxP}" step="0.01" value="${penceVal}" data-pence-num="${key}" />
              <span class="step-unit">p</span>
            </div>
            <button type="button" class="step-btn" data-step-target="${key}" data-step="${stepBtn}" aria-label="Increase ${label}">+</button>
          </div>
        </div>
      `;
    }



    async _fetchLoadLearning(force = false) {
      if (!this._hass || !this._nativeMode || this._loadLearnFetching) return;
      if (!force && this._loadLearningData) return;
      this._loadLearnFetching = true;
      try {
        const msg = { type: 'gridiq/get_load_learning' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._loadLearningData = res;
          if (!this._isSliding && !this._isPointerDown) {
            this._lastWatchedSig = '';
            this._render();
          }
        }
      } catch (e) {
        // Fallback gracefully to sensor attributes
      } finally {
        this._loadLearnFetching = false;
      }
    }

    _getLoadLearningSnapshot() {
      if (this._loadLearningData && typeof this._loadLearningData === 'object') {
        return this._loadLearningData;
      }
      if (this._wsMeta && this._wsMeta.load_learning && typeof this._wsMeta.load_learning === 'object') {
        return this._wsMeta.load_learning;
      }
      const duAttrs = this._st('daily_usage_hourly')?.attributes || {};
      const roll = Array.isArray(duAttrs.rolling_profile) && duAttrs.rolling_profile.length === 24
        ? duAttrs.rolling_profile.map((v) => Number(v) || 0)
        : new Array(24).fill(1.0);
      const wk = Array.isArray(duAttrs.weekday_profile) && duAttrs.weekday_profile.length === 24
        ? duAttrs.weekday_profile.map((v) => Number(v) || 0)
        : roll;
      const we = Array.isArray(duAttrs.weekend_profile) && duAttrs.weekend_profile.length === 24
        ? duAttrs.weekend_profile.map((v) => Number(v) || 0)
        : roll;
      const act = Array.isArray(duAttrs.active_profile) && duAttrs.active_profile.length === 24
        ? duAttrs.active_profile.map((v) => Number(v) || 0)
        : roll;
      const todayVals = Array.isArray(duAttrs.hourly_values) && duAttrs.hourly_values.length === 24
        ? duAttrs.hourly_values.map((v) => Number(v) || 0)
        : new Array(24).fill(0);
      const makeGrid = (arr) => {
        const row = [];
        for (let b = 0; b < 12; b++) row.push(Number(((arr[b * 2] + arr[b * 2 + 1]) * 0.5).toFixed(2)));
        return Array.from({ length: 6 }, () => [...row]);
      };
      const maxKw = Math.max(1.5, ...wk, ...we);
      const now = new Date();
      return {
        smart_enabled: this._isOn('smart_load_forecaster'),
        scaling_pct: this._num('load_forecast_scaling', 100),
        drift_cap_pct: this._num('load_drift_cap', 25),
        active_day_type: String(duAttrs.active_day_type || (now.getDay() === 0 || now.getDay() === 6 ? 'weekend' : 'weekday')),
        is_holiday: Boolean(duAttrs.is_holiday),
        tomorrow_day_type: '',
        tomorrow_is_holiday: false,
        weekday_days: 0,
        weekend_days: 0,
        weekday_daily_kwh: Number(wk.reduce((a, b) => a + b, 0).toFixed(1)),
        weekend_daily_kwh: Number(we.reduce((a, b) => a + b, 0).toFixed(1)),
        today_forecast_kwh: Number(act.reduce((a, b) => a + b, 0).toFixed(1)),
        weekday_profile: wk,
        weekend_profile: we,
        today_forecast: act,
        today_actual: todayVals,
        thermal: {
          active: Number(duAttrs.heat_slope_avg || 0) >= 0.005,
          heat_base_c: 15.5,
          cool_base_c: 22.0,
          heat_slope_avg: Number(duAttrs.heat_slope_avg || 0),
          cool_slope_avg: 0,
          temp_samples: 0,
          temp_span_c: 0,
        },
        drift: {
          active: Math.abs(Number(duAttrs.drift_factor || 1) - 1) >= 0.01,
          factor: Number(duAttrs.drift_factor || 1),
          completed_hours: 0,
        },
        surface: {
          temp_mids: [-2.5, 2.5, 7.5, 12.5, 17.5, 22.5],
          temp_labels: ['<0°C', '0–5°C', '5–10°C', '10–15°C', '15–20°C', '≥20°C'],
          hour_mids: [1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23],
          hour_labels: ['00–02', '02–04', '04–06', '06–08', '08–10', '10–12', '12–14', '14–16', '16–18', '18–20', '20–22', '22–24'],
          weekday_grid: makeGrid(wk),
          weekend_grid: makeGrid(we),
          observed_grid: Array.from({ length: 6 }, () => new Array(12).fill(false)),
          max_kw: Number((Math.ceil(maxKw * 2) / 2).toFixed(1)),
          live_temp_c: 12.5,
          live_temp_measured: false,
          live_hour: now.getHours() + now.getMinutes() / 60,
          live_predicted_kw: Number((act[now.getHours()] || 1.0).toFixed(2)),
        },
        heat_pump_separated: Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.heat_pump),
      };
    }

    _loadColorForRatio(ratio, isWeekend) {
      const r = Math.max(0, Math.min(1, ratio));
      if (isWeekend) {
        if (r < 0.65) {
          const t = r / 0.65;
          const h = Math.round(238 + t * 52);
          const s = Math.round(52 + t * 32);
          const l = Math.round(26 + t * 24);
          return `hsl(${h}, ${s}%, ${l}%)`;
        }
        const t = (r - 0.65) / 0.35;
        const h = Math.round(290 + t * 92) % 360;
        const s = Math.round(84 + t * 8);
        const l = Math.round(50 + t * 8);
        return `hsl(${h}, ${s}%, ${l}%)`;
      }
      if (r < 0.6) {
        const t = r / 0.6;
        const h = Math.round(208 - t * 32);
        const s = Math.round(52 + t * 34);
        const l = Math.round(24 + t * 24);
        return `hsl(${h}, ${s}%, ${l}%)`;
      }
      const t = (r - 0.6) / 0.4;
      const h = Math.round(176 - t * 136);
      const s = Math.round(86 + t * 6);
      const l = Math.round(48 + t * 8);
      return `hsl(${h}, ${s}%, ${l}%)`;
    }

    _resolveActiveLoadDayView(snap) {
      if (this._loadDayView === 'weekday' || this._loadDayView === 'weekend') {
        return this._loadDayView;
      }
      return snap && snap.active_day_type === 'weekend' ? 'weekend' : 'weekday';
    }

    _buildLoadSurface3DSvg(snap, innerOnly = false) {
      const surf = (snap && snap.surface) || {};
      const dayView = this._resolveActiveLoadDayView(snap);
      const isWeekend = dayView === 'weekend';
      const grid = isWeekend ? surf.weekend_grid : surf.weekday_grid;
      const obsGrid = surf.observed_grid;
      const hourLabels = surf.hour_labels || [];
      const tempLabels = surf.temp_labels || [];
      const maxKw = Math.max(1.0, Number(surf.max_kw || 2.0));

      if (!Array.isArray(grid) || !grid.length || !Array.isArray(grid[0])) {
        return '<div class="ac-log-empty">Household load surface waiting for readings.</div>';
      }

      const nT = grid.length;
      const nH = grid[0].length;
      const W = 480;
      const H = 250;
      const cx = W * 0.50;
      const cy = H * 0.57;
      const scale = 128;
      const yaw = this._loadSurfYaw;
      const pitch = this._loadSurfPitch;
      const cosY = Math.cos(yaw);
      const sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch);
      const sinP = Math.sin(pitch);

      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.28;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return {
          px: cx + x1 * scale,
          py: cy - z2 * scale,
          depth: y2,
        };
      };

      const floorCorners = [
        project(-0.5, -0.5, 0),
        project(0.5, -0.5, 0),
        project(0.5, 0.5, 0),
        project(-0.5, 0.5, 0),
      ];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
      const zTop = project(-0.5, -0.5, 0.72);
      const zBot = floorCorners[0];
      const hrLblPt = project(0.0, -0.65, 0);
      const tmpLblPt = project(-0.67, 0.0, 0);
      const kwLblPt = project(-0.57, -0.56, 0.76);

      const quads = [];
      for (let t = 0; t < nT - 1; t++) {
        for (let h = 0; h < nH - 1; h++) {
          const v00 = Number(grid[t][h] || 0);
          const v01 = Number(grid[t][h + 1] || 0);
          const v11 = Number(grid[t + 1][h + 1] || 0);
          const v10 = Number(grid[t + 1][h] || 0);
          const ptsNorm = [
            [h / (nH - 1) - 0.5, t / (nT - 1) - 0.5, Math.min(1, v00 / maxKw) * 0.72],
            [(h + 1) / (nH - 1) - 0.5, t / (nT - 1) - 0.5, Math.min(1, v01 / maxKw) * 0.72],
            [(h + 1) / (nH - 1) - 0.5, (t + 1) / (nT - 1) - 0.5, Math.min(1, v11 / maxKw) * 0.72],
            [h / (nH - 1) - 0.5, (t + 1) / (nT - 1) - 0.5, Math.min(1, v10 / maxKw) * 0.72],
          ];
          const proj = ptsNorm.map(([x, y, z]) => project(x, y, z));
          const avgDepth = (proj[0].depth + proj[1].depth + proj[2].depth + proj[3].depth) * 0.25;
          const avgKw = (v00 + v01 + v11 + v10) * 0.25;
          const isObs = Boolean(
            (obsGrid && obsGrid[t] && obsGrid[t][h]) ||
              (obsGrid && obsGrid[t + 1] && obsGrid[t + 1][h + 1])
          );
          quads.push({
            proj,
            avgDepth,
            avgKw,
            isObs,
            label: `${isWeekend ? 'Weekend' : 'Weekday'} · ${tempLabels[t] || ''} · ${hourLabels[h] || ''}: ${avgKw.toFixed(2)} kW`,
          });
        }
      }
      quads.sort((a, b) => b.avgDepth - a.avgDepth);

      const quadsSvg = quads
        .map((q) => {
          const poly = q.proj.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
          const fill = this._loadColorForRatio(q.avgKw / maxKw, isWeekend);
          const stroke = q.isObs ? 'rgba(255, 255, 255, 0.78)' : 'rgba(255, 255, 255, 0.24)';
          const dash = q.isObs ? '' : ' stroke-dasharray="2.5 2"';
          const op = q.isObs ? '0.93' : '0.76';
          return `<polygon points="${poly}" fill="${fill}" fill-opacity="${op}" stroke="${stroke}" stroke-width="${q.isObs ? '1.1' : '0.72'}"${dash}><title>${this._escHtml(q.label)}${q.isObs ? ' (Observed)' : ' (Extrapolated)'}</title></polygon>`;
        })
        .join('');

      const liveHr = Math.max(0, Math.min(23.9, Number(surf.live_hour ?? new Date().getHours())));
      const liveTemp = Number(surf.live_temp_c ?? 12.5);
      const liveKw = Number(surf.live_predicted_kw ?? 1.0);
      const tempMids = surf.temp_mids || [-2.5, 2.5, 7.5, 12.5, 17.5, 22.5];
      const normCoord = (val, mids) => {
        if (val <= mids[0]) return -0.5;
        if (val >= mids[mids.length - 1]) return 0.5;
        for (let i = 0; i < mids.length - 1; i++) {
          if (val >= mids[i] && val <= mids[i + 1]) {
            const frac = (val - mids[i]) / Math.max(0.01, mids[i + 1] - mids[i]);
            return (i + frac) / (mids.length - 1) - 0.5;
          }
        }
        return 0;
      };
      const lx = Math.max(-0.5, Math.min(0.5, (liveHr / 23.0) - 0.5));
      const ly = normCoord(liveTemp, tempMids);
      const lz = Math.max(0, Math.min(1, liveKw / maxKw)) * 0.72;
      const livePt = project(lx, ly, lz);
      const liveBase = project(lx, ly, 0);
      const hrStr = `${String(Math.floor(liveHr)).padStart(2, '0')}:00`;

      const svgInner = `
            <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
            <line x1="${zBot.px.toFixed(1)}" y1="${zBot.py.toFixed(1)}" x2="${zTop.px.toFixed(1)}" y2="${zTop.py.toFixed(1)}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="2 2" />
            ${quadsSvg}
            <line x1="${liveBase.px.toFixed(1)}" y1="${liveBase.py.toFixed(1)}" x2="${livePt.px.toFixed(1)}" y2="${livePt.py.toFixed(1)}" stroke="#FFE082" stroke-width="1.3" stroke-dasharray="2 2" />
            <circle cx="${livePt.px.toFixed(1)}" cy="${livePt.py.toFixed(1)}" r="5.2" fill="#FFD54F" stroke="#111318" stroke-width="1.6">
              <title>Now (${hrStr}) @ ${liveTemp.toFixed(1)}°C → ${liveKw.toFixed(2)} kW predicted</title>
            </circle>
            <text x="${kwLblPt.px.toFixed(1)}" y="${kwLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">${maxKw.toFixed(1)} kW</text>
            <text x="${hrLblPt.px.toFixed(1)}" y="${hrLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Hour (00:00 → 23:00)</text>
            <text x="${tmpLblPt.px.toFixed(1)}" y="${tmpLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Outdoor (&lt;0° → ≥20°C)</text>
      `;

      if (innerOnly) return svgInner;

      return `
        <div class="surf-wrap" data-load-surf-drag>
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg load-surf-svg" aria-label="3D Household Load Surface">
            ${svgInner}
          </svg>
          <div class="surf-caption">
            <span>Drag mesh to orbit · Solid = Observed · Dashed = Thermal Model</span>
            <span>Now (${hrStr}): <strong>${liveKw.toFixed(2)} kW</strong> @ <strong>${liveTemp.toFixed(1)}°C</strong></span>
          </div>
        </div>
      `;
    }

    _buildLoadCurves2DSvg(snap) {
      const wk = Array.isArray(snap.weekday_profile) && snap.weekday_profile.length === 24 ? snap.weekday_profile : new Array(24).fill(1);
      const we = Array.isArray(snap.weekend_profile) && snap.weekend_profile.length === 24 ? snap.weekend_profile : new Array(24).fill(1);
      const fc = Array.isArray(snap.today_forecast) && snap.today_forecast.length === 24 ? snap.today_forecast : wk;
      const act = Array.isArray(snap.today_actual) && snap.today_actual.length === 24 ? snap.today_actual : new Array(24).fill(0);
      const dowProfiles = (snap && typeof snap.dow_profiles === 'object' && snap.dow_profiles) ? snap.dow_profiles : {};
      const dowDaily = (snap && typeof snap.dow_daily_kwh === 'object' && snap.dow_daily_kwh) ? snap.dow_daily_kwh : {};
      const dowDays = (snap && typeof snap.dow_days === 'object' && snap.dow_days) ? snap.dow_days : {};
      const selDow = this._loadDowSel || 'all';
      const dowArr = (selDow !== 'all' && Array.isArray(dowProfiles[selDow]) && dowProfiles[selDow].length === 24) ? dowProfiles[selDow] : null;
      const dowLabelMap = { mon: 'Mon', tue: 'Tue', wed: 'Wed', thu: 'Thu', fri: 'Fri', sat: 'Sat', sun: 'Sun' };
      const curHr = new Date().getHours();

      const W = 480;
      const H = 205;
      const padL = 34;
      const padR = 12;
      const padT = 14;
      const padB = 26;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const maxVal = Math.max(1.5, ...wk, ...we, ...fc, ...act, ...(dowArr || [])) * 1.12;

      const xFor = (h) => padL + ((h + 0.5) / 24) * plotW;
      const yFor = (v) => padT + plotH - (Math.max(0, v) / maxVal) * plotH;
      const barW = Math.max(4, (plotW / 24) * 0.62);

      const gridLines = [0, 0.25, 0.5, 0.75, 1].map((frac) => {
        const val = maxVal * frac;
        const y = yFor(val);
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.08)" stroke-width="1" />
          <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" fill="rgba(255,255,255,0.48)" font-size="8.5" text-anchor="end">${val.toFixed(1)}</text>
        `;
      }).join('');

      const xTicks = [0, 4, 8, 12, 16, 20, 23].map((h) => {
        const x = xFor(h);
        return `<text x="${x.toFixed(1)}" y="${H - 8}" fill="rgba(255,255,255,0.52)" font-size="8.5" text-anchor="middle">${String(h).padStart(2, '0')}h</text>`;
      }).join('');

      const actBars = act.map((v, h) => {
        if (h > curHr || v <= 0.01) return '';
        const x = xFor(h) - barW / 2;
        const y = yFor(v);
        const bh = Math.max(1, padT + plotH - y);
        return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="rgba(76, 175, 80, 0.34)" stroke="rgba(105, 240, 174, 0.55)" stroke-width="0.7"><title>${String(h).padStart(2, '0')}:00 Actual: ${Number(v).toFixed(2)} kWh</title></rect>`;
      }).join('');

      const polyPath = (arr) => arr.map((v, h) => `${h === 0 ? 'M' : 'L'}${xFor(h).toFixed(1)},${yFor(v).toFixed(1)}`).join(' ');
      const curX = xFor(curHr);
      const curY = yFor(fc[curHr] || 0);

      return `
        <div class="surf-wrap" style="cursor:default;">
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="24-Hour Household Load Curves">
            ${gridLines}
            ${actBars}
            <path d="${polyPath(wk)}" fill="none" stroke="#4dd0e1" stroke-width="${dowArr ? '1.2' : '2'}" stroke-opacity="${dowArr ? '0.45' : '1'}" stroke-linecap="round" stroke-linejoin="round" />
            <path d="${polyPath(we)}" fill="none" stroke="#b388ff" stroke-width="${dowArr ? '1.2' : '2'}" stroke-opacity="${dowArr ? '0.45' : '1'}" stroke-linecap="round" stroke-linejoin="round" />
            ${dowArr ? `<path d="${polyPath(dowArr)}" fill="none" stroke="#ff8a65" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />` : ''}
            <path d="${polyPath(fc)}" fill="none" stroke="#ffd54f" stroke-width="2.1" stroke-dasharray="4.5 3" stroke-linecap="round" stroke-linejoin="round" />
            <line x1="${curX.toFixed(1)}" y1="${padT}" x2="${curX.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(255,213,79,0.28)" stroke-width="1" stroke-dasharray="2 2" />
            <circle cx="${curX.toFixed(1)}" cy="${curY.toFixed(1)}" r="4.2" fill="#ffd54f" stroke="#111318" stroke-width="1.4">
              <title>Now (${String(curHr).padStart(2, '0')}:00): ${Number(fc[curHr] || 0).toFixed(2)} kW active forecast</title>
            </circle>
            ${xTicks}
          </svg>
          <div class="surf-caption" style="flex-wrap:wrap;gap:8px;">
            <span>${dowArr ? `<span style="color:#ff8a65">━</span> <strong>${dowLabelMap[selDow] || selDow}</strong> (${Number(dowDaily[selDow] || 0).toFixed(1)} kWh · ${Number(dowDays[selDow] || 0)}d) · ` : ''}<span style="color:var(--giq-teal-txt)">━</span> Weekday (${Number(snap.weekday_daily_kwh || 0).toFixed(1)} kWh) · <span style="color:var(--giq-purple-txt)">━</span> Weekend (${Number(snap.weekend_daily_kwh || 0).toFixed(1)} kWh)</span>
            <span><span style="color:var(--giq-amber-txt)">╌</span> Today Forecast (${Number(snap.today_forecast_kwh || 0).toFixed(1)} kWh) · <span style="color:var(--giq-green-txt)">▮</span> Actuals</span>
          </div>
        </div>
      `;
    }

    async _toggleLoadDayExclusion(dateStr, currentlyExcluded) {
      if (!this._hass || !this._nativeMode || !dateStr) return;
      try {
        const msg = {
          type: 'gridiq/toggle_load_day_exclusion',
          date: dateStr,
          exclude: !currentlyExcluded,
        };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && res.load_learning) {
          this._loadLearningData = res.load_learning;
        }
      } catch (_e) {
        // Ignore transient WS errors
      } finally {
        this._lastWatchedSig = '';
        this._render();
      }
    }

    _renderLoadLearningVisual(snap) {
      const dayView = this._resolveActiveLoadDayView(snap);
      const view3d = this._loadPlotView !== '2d';
      const selDow = this._loadDowSel || 'all';
      const dowList = [
        { k: 'all', l: 'Wk / We' },
        { k: 'mon', l: 'Mon' },
        { k: 'tue', l: 'Tue' },
        { k: 'wed', l: 'Wed' },
        { k: 'thu', l: 'Thu' },
        { k: 'fri', l: 'Fri' },
        { k: 'sat', l: 'Sat' },
        { k: 'sun', l: 'Sun' },
      ];
      const dowDays = (snap && typeof snap.dow_days === 'object' && snap.dow_days) ? snap.dow_days : {};
      const recentDays = Array.isArray(snap.recent_days) ? snap.recent_days : [];
      const exclCnt = Number(snap.excluded_days_count || 0);

      const recentStripHtml = recentDays.length
        ? `
          <div style="margin-top:10px;padding:8px 10px;border-radius:10px;background:rgba(255,255,255,0.025);border:1px solid rgba(255,255,255,0.07);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
              <span style="font-size:11px;font-weight:700;color:var(--giq-text-hi);">Recent Days · Holiday &amp; Unusual-Day Filter</span>
              <span style="font-size:10.5px;color:var(--giq-text-mid);">${exclCnt > 0 ? `${exclCnt} excluded from baseline · ` : ''}Tap any day to exclude or re-include</span>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:5px;">
              ${recentDays.slice(0, 14).map((d) => {
                const isEx = Boolean(d.excluded);
                const badge = isEx ? ` · ${this._escHtml(d.reason_label || 'Excluded')}` : '';
                const stStyle = isEx
                  ? 'background:rgba(245,158,11,0.14);border-color:rgba(245,158,11,0.45);color:var(--giq-amber-txt);text-decoration:line-through;'
                  : '';
                return `<button type="button" class="ac-btn" style="font-size:10.5px;padding:3px 9px;border-radius:999px;${stStyle}" data-load-excl-date="${this._escHtml(d.date)}" data-load-excl-cur="${isEx ? '1' : '0'}" title="${isEx ? 'Click to re-include this day in 7-day learning' : 'Click to exclude this holiday or unusual day from learning'}">${this._escHtml(d.label || d.date)} · ${Number(d.total_kwh || 0).toFixed(1)} kWh${badge}</button>`;
              }).join('')}
            </div>
          </div>
        `
        : '';

      return `
        <div style="margin-top:10px;">
          <div class="bl-toolbar">
            <div class="seg-group">
              ${view3d ? `
                <button type="button" class="seg-btn ${dayView === 'weekday' ? 'active' : ''}" data-load-day="weekday">Weekday</button>
                <button type="button" class="seg-btn ${dayView === 'weekend' ? 'active' : ''}" data-load-day="weekend">Weekend</button>
              ` : dowList.map((d) => `<button type="button" class="seg-btn ${selDow === d.k ? 'active' : ''}" data-load-dow="${d.k}" title="${d.k === 'all' ? 'Weekday vs Weekend averages' : `${d.l} learned profile (${Number(dowDays[d.k] || 0)} clean days)`}">${d.l}</button>`).join('')}
            </div>
            <div class="seg-group">
              <button type="button" class="seg-btn ${view3d ? 'active' : ''}" data-load-view="3d">3D Surface</button>
              <button type="button" class="seg-btn ${!view3d ? 'active' : ''}" data-load-view="2d">2D Curves</button>
              ${view3d ? '<button type="button" class="seg-btn" data-load-surf-reset>Reset</button>' : ''}
              <button type="button" class="seg-btn" data-load-refresh title="Refresh load model">↻</button>
            </div>
          </div>
          ${view3d ? this._buildLoadSurface3DSvg(snap) : this._buildLoadCurves2DSvg(snap)}
          ${recentStripHtml}
        </div>
      `;
    }

    async _fetchBatteryLearning(force = false) {
      if (!this._hass || !this._nativeMode || this._battLearnFetching) return;
      if (!force && this._batteryLearningData && !this._battLearnOpen) return;
      this._battLearnFetching = true;
      try {
        const msg = { type: 'gridiq/get_battery_learning' };
        if (this._wsMeta && this._wsMeta.entry_id) msg.entry_id = this._wsMeta.entry_id;
        const res = await this._hass.callWS(msg);
        if (res && typeof res === 'object') {
          this._batteryLearningData = res;
          if (!this._isSliding && !this._isPointerDown) {
            this._lastWatchedSig = '';
            this._render();
          }
        }
      } catch (e) {
        // Fallback gracefully to sensor attributes if WS unavailable
      } finally {
        this._battLearnFetching = false;
      }
    }

    _getBatteryLearningSnapshot() {
      if (this._batteryLearningData && typeof this._batteryLearningData === 'object') {
        return this._batteryLearningData;
      }
      if (this._wsMeta && this._wsMeta.battery_learning) {
        return this._wsMeta.battery_learning;
      }
      const capAttrs = this._st('learned_battery_capacity')?.attributes || {};
      const rteAttrs = this._st('learned_battery_rte')?.attributes || {};
      const socLabels = ['0-20', '20-50', '50-75', '75-85', '85-90', '90-95', '95-100'];
      const tempLabels = ['<0°C', '0–5°C', '5–10°C', '10–15°C', '15–20°C', '≥20°C'];
      const maxChg = this._num('max_charge_rate', 10);
      const maxExp = this._num('max_export_rate', 10);
      const chgMap = capAttrs.active_charge_curve_kw || {};
      const disMap = capAttrs.active_discharge_curve_kw || {};
      const baseChgRow = socLabels.map((k) => Number(chgMap[k] ?? maxChg));
      const baseDisRow = socLabels.map((k) => Number(disMap[k] ?? maxExp));
      const tMultC = [0.0, 0.28, 0.62, 0.85, 0.96, 1.0];
      const tMultD = [0.55, 0.78, 0.90, 0.96, 0.99, 1.0];
      return {
        applied_to_planner: this._isOn('apply_learned_battery'),
        capacity: {
          learned_kwh: null,
          nominal_kwh: this._num('battery_capacity', 77),
          samples_count: Number(capAttrs.samples_count || 0),
          active_segment_direction: String(capAttrs.active_segment_direction || 'idle'),
          runs: Array.isArray(capAttrs.recent_runs) ? capAttrs.recent_runs : [],
        },
        rte: {
          learned_pct: null,
          nominal_pct: Math.round((this._num('inverter_efficiency', 0.96) ** 2) * this._num('round_trip_efficiency', 0.92) * 100),
          nominal_dc_rte_pct: Math.round(this._num('round_trip_efficiency', 0.92) * 100),
          nominal_inverter_eff_pct: Math.round(this._num('inverter_efficiency', 0.96) * 100),
          samples_count: Number(rteAttrs.samples_count || 0),
          closed_loop_tracking: Boolean(rteAttrs.closed_loop_tracking),
          runs: Array.isArray(rteAttrs.recent_runs) ? rteAttrs.recent_runs : [],
        },
        thermal: {
          battery_temp_c: Number(capAttrs.battery_temp_c ?? 20),
          battery_temp_measured: Boolean(capAttrs.battery_temp_measured),
          outdoor_temp_c: null,
          enclosure_label: String(capAttrs.enclosure_label || 'Unmeasured (20 °C Default)'),
          c0: null,
          c_out: null,
          tau_batt_hrs: Number(capAttrs.tau_batt_hrs ?? 8.0),
          k_heat: Number(capAttrs.k_heat ?? 0.0),
          self_heating_active: false,
          idle_samples_count: 0,
          tau_samples_count: 0,
          heat_samples_count: 0,
          runs: [],
        },
        curves: {
          soc_labels: socLabels,
          soc_mids: [10, 35, 62.5, 80, 87.5, 92.5, 97.5],
          temp_labels: tempLabels,
          temp_mids: [-2.5, 2.5, 7.5, 12.5, 17.5, 22.5],
          charge_grid: tMultC.map((m) => baseChgRow.map((v) => Number((v * m).toFixed(2)))),
          discharge_grid: tMultD.map((m) => baseDisRow.map((v) => Number((v * m).toFixed(2)))),
          charge_learned: tempLabels.map(() => socLabels.map(() => false)),
          discharge_learned: tempLabels.map(() => socLabels.map(() => false)),
          charge_samples: tempLabels.map(() => socLabels.map(() => 0)),
          discharge_samples: tempLabels.map(() => socLabels.map(() => 0)),
          learned_charge_cells: 0,
          learned_discharge_cells: 0,
          total_cells: 42,
          max_charge_rate_kw: maxChg,
          max_export_rate_kw: maxExp,
          live_soc_pct: this._num('battery_soc', 50),
          live_temp_c: Number(capAttrs.battery_temp_c ?? 20),
          live_eff_charge_kw: Number(capAttrs.effective_max_charge_kw ?? maxChg),
          live_eff_export_kw: Number(capAttrs.effective_max_export_kw ?? maxExp),
        },
      };
    }

    _rateColorForRatio(ratio, isCharge) {
      const r = Math.max(0, Math.min(1, ratio));
      if (isCharge) {
        // Cool slate/red at 0 -> cyan -> emerald green at 1.0
        if (r <= 0.01) return 'rgba(244, 67, 54, 0.72)';
        const h = Math.round(190 - r * 45);
        const s = Math.round(62 + r * 28);
        const l = Math.round(28 + r * 26);
        return `hsl(${h}, ${s}%, ${l}%)`;
      }
      // Discharge: muted indigo -> violet -> bright magenta-cyan
      if (r <= 0.01) return 'rgba(244, 67, 54, 0.72)';
      const h = Math.round(255 + r * 45);
      const s = Math.round(55 + r * 30);
      const l = Math.round(30 + r * 26);
      return `hsl(${h % 360}, ${s}%, ${l}%)`;
    }

    _buildBatteryRateSurfaceSvg(curves, innerOnly = false) {
      const isCharge = this._curveDir !== 'discharge';
      const grid = isCharge ? curves.charge_grid : curves.discharge_grid;
      const learnedGrid = isCharge ? curves.charge_learned : curves.discharge_learned;
      const sampleGrid = isCharge ? curves.charge_samples : curves.discharge_samples;
      const socLabels = curves.soc_labels || [];
      const tempLabels = curves.temp_labels || [];
      const maxKw = Math.max(1.0, Number(isCharge ? curves.max_charge_rate_kw : curves.max_export_rate_kw) || 10.0);

      if (!Array.isArray(grid) || !grid.length || !Array.isArray(grid[0])) {
        return '<div class="ac-log-empty">Rate curve surface waiting for readings.</div>';
      }

      const nT = grid.length;
      const nS = grid[0].length;
      const W = 480;
      const H = 250;
      const cx = W * 0.50;
      const cy = H * 0.56;
      const scale = 128;
      const yaw = this._surfYaw;
      const pitch = this._surfPitch;
      const cosY = Math.cos(yaw);
      const sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch);
      const sinP = Math.sin(pitch);

      // Map normalized (x in [-0.5,0.5] SoC, y in [-0.5,0.5] Temp, z in [0,0.72] kW) -> 2D SVG
      const project = (nx, ny, nz) => {
        const x1 = nx * cosY - ny * sinY;
        const y1 = nx * sinY + ny * cosY;
        const z1 = nz - 0.30;
        const y2 = y1 * cosP - z1 * sinP;
        const z2 = y1 * sinP + z1 * cosP;
        return {
          px: cx + x1 * scale,
          py: cy - z2 * scale,
          depth: y2,
        };
      };

      // Base floor grid + axes
      const floorCorners = [
        project(-0.5, -0.5, 0),
        project(0.5, -0.5, 0),
        project(0.5, 0.5, 0),
        project(-0.5, 0.5, 0),
      ];
      const floorPoly = floorCorners.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');

      const zTop = project(-0.5, -0.5, 0.72);
      const zBot = floorCorners[0];
      const socLblPt = project(0.0, -0.64, 0);
      const tmpLblPt = project(-0.66, 0.0, 0);
      const kwLblPt = project(-0.56, -0.56, 0.76);

      // Build quads for (t=0..nT-2, s=0..nS-2) and sort back-to-front by centroid depth
      const quads = [];
      for (let t = 0; t < nT - 1; t++) {
        for (let s = 0; s < nS - 1; s++) {
          const ptsNorm = [
            [s / (nS - 1) - 0.5, t / (nT - 1) - 0.5, (Number(grid[t][s]) / maxKw) * 0.72],
            [(s + 1) / (nS - 1) - 0.5, t / (nT - 1) - 0.5, (Number(grid[t][s + 1]) / maxKw) * 0.72],
            [(s + 1) / (nS - 1) - 0.5, (t + 1) / (nT - 1) - 0.5, (Number(grid[t + 1][s + 1]) / maxKw) * 0.72],
            [s / (nS - 1) - 0.5, (t + 1) / (nT - 1) - 0.5, (Number(grid[t + 1][s]) / maxKw) * 0.72],
          ];
          const proj = ptsNorm.map(([x, y, z]) => project(x, y, z));
          const avgDepth = (proj[0].depth + proj[1].depth + proj[2].depth + proj[3].depth) * 0.25;
          const avgKw =
            (Number(grid[t][s]) +
              Number(grid[t][s + 1]) +
              Number(grid[t + 1][s + 1]) +
              Number(grid[t + 1][s])) *
            0.25;
          const isLearned = Boolean(
            (learnedGrid && learnedGrid[t] && learnedGrid[t][s]) ||
              (learnedGrid && learnedGrid[t + 1] && learnedGrid[t + 1][s + 1])
          );
          const samples = Number((sampleGrid && sampleGrid[t] && sampleGrid[t][s]) || 0);
          quads.push({
            proj,
            avgDepth,
            avgKw,
            isLearned,
            samples,
            label: `${tempLabels[t] || ''} · ${socLabels[s] || ''}%: ${avgKw.toFixed(1)} kW`,
          });
        }
      }
      quads.sort((a, b) => b.avgDepth - a.avgDepth);

      const quadsSvg = quads
        .map((q) => {
          const poly = q.proj.map((p) => `${p.px.toFixed(1)},${p.py.toFixed(1)}`).join(' ');
          const fill = this._rateColorForRatio(q.avgKw / maxKw, isCharge);
          const stroke = q.isLearned ? 'rgba(255, 255, 255, 0.78)' : 'rgba(255, 255, 255, 0.24)';
          const dash = q.isLearned ? '' : ' stroke-dasharray="2.5 2"';
          const op = q.isLearned ? '0.94' : '0.74';
          return `<polygon points="${poly}" fill="${fill}" fill-opacity="${op}" stroke="${stroke}" stroke-width="${q.isLearned ? '1.15' : '0.75'}"${dash}><title>${this._escHtml(q.label)}${q.isLearned ? ' (Learned)' : ' (Default BMS Curve)'}</title></polygon>`;
        })
        .join('');

      // Live operating point marker on the 3D surface
      const liveSoc = Math.max(0, Math.min(100, Number(curves.live_soc_pct ?? 50)));
      const liveTemp = Number(curves.live_temp_c ?? 20);
      const liveKw = Number(isCharge ? curves.live_eff_charge_kw : curves.live_eff_export_kw) || 0;
      const socMids = curves.soc_mids || [10, 35, 62.5, 80, 87.5, 92.5, 97.5];
      const tempMids = curves.temp_mids || [-2.5, 2.5, 7.5, 12.5, 17.5, 22.5];

      const normCoord = (val, mids) => {
        if (val <= mids[0]) return -0.5;
        if (val >= mids[mids.length - 1]) return 0.5;
        for (let i = 0; i < mids.length - 1; i++) {
          if (val >= mids[i] && val <= mids[i + 1]) {
            const frac = (val - mids[i]) / Math.max(0.01, mids[i + 1] - mids[i]);
            return (i + frac) / (mids.length - 1) - 0.5;
          }
        }
        return 0;
      };
      const lx = normCoord(liveSoc, socMids);
      const ly = normCoord(liveTemp, tempMids);
      const lz = Math.max(0, Math.min(1, liveKw / maxKw)) * 0.72;
      const livePt = project(lx, ly, lz);
      const liveBase = project(lx, ly, 0);

      const svgInner = `
            <polygon points="${floorPoly}" fill="rgba(255,255,255,0.025)" stroke="rgba(255,255,255,0.16)" stroke-width="1" />
            <line x1="${zBot.px.toFixed(1)}" y1="${zBot.py.toFixed(1)}" x2="${zTop.px.toFixed(1)}" y2="${zTop.py.toFixed(1)}" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="2 2" />
            ${quadsSvg}
            <line x1="${liveBase.px.toFixed(1)}" y1="${liveBase.py.toFixed(1)}" x2="${livePt.px.toFixed(1)}" y2="${livePt.py.toFixed(1)}" stroke="#FFE082" stroke-width="1.3" stroke-dasharray="2 2" />
            <circle cx="${livePt.px.toFixed(1)}" cy="${livePt.py.toFixed(1)}" r="5.2" fill="#FFD54F" stroke="#111318" stroke-width="1.6">
              <title>Live: ${liveSoc.toFixed(0)}% SoC @ ${liveTemp.toFixed(1)}°C → ${liveKw.toFixed(1)} kW</title>
            </circle>
            <text x="${kwLblPt.px.toFixed(1)}" y="${kwLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">${maxKw.toFixed(1)} kW</text>
            <text x="${socLblPt.px.toFixed(1)}" y="${socLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">SoC (0% → 100%)</text>
            <text x="${tmpLblPt.px.toFixed(1)}" y="${tmpLblPt.py.toFixed(1)}" fill="rgba(255,255,255,0.65)" font-size="9.5" text-anchor="middle">Temp (&lt;0° → ≥20°C)</text>
      `;

      if (innerOnly) return svgInner;

      return `
        <div class="surf-wrap" data-surf-drag>
          <svg viewBox="0 0 ${W} ${H}" class="surf-svg" aria-label="3D Battery Rate Surface">
            ${svgInner}
          </svg>
          <div class="surf-caption">
            <span>Drag mesh to orbit · ${isCharge && curves.bms_max_charge_kw != null ? `BMS Limit: <strong>${Number(curves.bms_max_charge_kw).toFixed(1)} kW</strong>` : (!isCharge && curves.bms_max_discharge_kw != null ? `BMS Limit: <strong>${Number(curves.bms_max_discharge_kw).toFixed(1)} kW</strong>` : 'Solid = Learned · Dashed = Default BMS')}</span>
            <span>Live: <strong>${liveSoc.toFixed(0)}%</strong> @ <strong>${liveTemp.toFixed(1)}°C</strong> → <strong>${liveKw.toFixed(1)} kW</strong></span>
          </div>
        </div>
      `;
    }

    _buildBatteryRateHeatmapHtml(curves) {
      const isCharge = this._curveDir !== 'discharge';
      const grid = isCharge ? curves.charge_grid : curves.discharge_grid;
      const learnedGrid = isCharge ? curves.charge_learned : curves.discharge_learned;
      const sampleGrid = isCharge ? curves.charge_samples : curves.discharge_samples;
      const socLabels = curves.soc_labels || [];
      const tempLabels = curves.temp_labels || [];
      const maxKw = Math.max(1.0, Number(isCharge ? curves.max_charge_rate_kw : curves.max_export_rate_kw) || 10.0);

      if (!Array.isArray(grid) || !grid.length) {
        return '<div class="ac-log-empty">Rate curve matrix waiting for readings.</div>';
      }

      const headerCells = socLabels.map((lbl) => `<th>${this._escHtml(lbl)}%</th>`).join('');
      const rowsHtml = [...grid]
        .map((row, tIdx) => ({ row, tIdx }))
        .reverse()
        .map(({ row, tIdx }) => {
          const cells = row
            .map((val, sIdx) => {
              const kw = Number(val || 0);
              const isLearned = Boolean(learnedGrid && learnedGrid[tIdx] && learnedGrid[tIdx][sIdx]);
              const cnt = Number((sampleGrid && sampleGrid[tIdx] && sampleGrid[tIdx][sIdx]) || 0);
              const bg = this._rateColorForRatio(kw / maxKw, isCharge);
              return `<td class="hm-cell ${isLearned ? 'hm-learned' : ''}" style="background:${bg};" title="${this._escHtml(tempLabels[tIdx] || '')} @ ${this._escHtml(socLabels[sIdx] || '')}% (${cnt} samples)"><strong>${kw.toFixed(1)}</strong>${isLearned ? `<small>×${cnt}</small>` : ''}</td>`;
            })
            .join('');
          return `<tr><td class="hm-row-lbl">${this._escHtml(tempLabels[tIdx] || '')}</td>${cells}</tr>`;
        })
        .join('');

      return `
        <div class="table-wrap" style="margin-top:6px;">
          <table class="hm-table">
            <thead><tr><th>Temp \ SoC</th>${headerCells}</tr></thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      `;
    }

    _renderBatteryLearningDrawer(forceOpen = false) {
      const snap = this._getBatteryLearningSnapshot();
      const isOpen = forceOpen ? true : Boolean(this._battLearnOpen);
      const cap = snap.capacity || {};
      const rte = snap.rte || {};
      const therm = snap.thermal || {};
      const curves = snap.curves || {};
      const invCaps = snap.capabilities || {};

      const capSamples = Number(cap.samples_count || 0);
      const rteSamples = Number(rte.samples_count || 0);
      const learnedCells = Number(curves.learned_charge_cells || 0) + Number(curves.learned_discharge_cells || 0);
      const totalCells = Number(curves.total_cells || 42) * 2;

      const summaryPill =
        capSamples + rteSamples + learnedCells > 0
          ? `<span class="var-pill var-ahead">${capSamples} cap · ${rteSamples} RTE · ${learnedCells}/${totalCells} cells</span>`
          : '<span class="var-pill var-neutral">Default BMS Curves · Passive Learning Active</span>';

      let tabBodyHtml = '';
      if (isOpen) {
        const subTab = this._battLearnTab || 'surface';
        if (subTab === 'surface') {
          const isCharge = this._curveDir !== 'discharge';
          const view3d = this._curveView !== '2d';
          tabBodyHtml = `
            <div class="bl-toolbar">
              <div class="seg-group">
                <button type="button" class="seg-btn ${isCharge ? 'active' : ''}" data-curve-dir="charge">Charge Curve</button>
                <button type="button" class="seg-btn ${!isCharge ? 'active' : ''}" data-curve-dir="discharge">Discharge Curve</button>
              </div>
              <div class="seg-group">
                <button type="button" class="seg-btn ${view3d ? 'active' : ''}" data-curve-view="3d">3D Surface</button>
                <button type="button" class="seg-btn ${!view3d ? 'active' : ''}" data-curve-view="2d">2D Heatmap</button>
                ${view3d ? '<button type="button" class="seg-btn" data-surf-reset>Reset</button>' : ''}
              </div>
            </div>
            ${view3d ? this._buildBatteryRateSurfaceSvg(curves) : this._buildBatteryRateHeatmapHtml(curves)}
          `;
        } else if (subTab === 'thermal') {
          const tRuns = Array.isArray(therm.runs) ? [...therm.runs].reverse() : [];
          const cOutTxt = therm.c_out != null ? Number(therm.c_out).toFixed(2) : 'Learning…';
          const kHeatTxt = therm.self_heating_active ? `${Number(therm.k_heat || 0).toFixed(4)} °C/(kW²·h)` : '0.0000 (Pending ≥3 runs)';
          tabBodyHtml = `
            <div class="bl-meta-grid">
              <div class="bl-meta-item"><span>Pack Temperature</span><strong>${Number(therm.battery_temp_c ?? 20).toFixed(1)}°C${therm.battery_temp_measured ? '' : ' (Default)'}</strong></div>
              <div class="bl-meta-item"><span>Enclosure Coupling</span><strong>${this._escHtml(therm.enclosure_label || 'Learning…')} (c_out=${this._escHtml(cOutTxt)})</strong></div>
              <div class="bl-meta-item"><span>Cooling Time Constant</span><strong>${Number(therm.tau_batt_hrs ?? 8).toFixed(1)} h (${Number(therm.tau_samples_count || 0)} runs)</strong></div>
              <div class="bl-meta-item"><span>Joule Self-Heating</span><strong>${this._escHtml(kHeatTxt)}</strong></div>
            </div>
            ${
              tRuns.length
                ? `<div class="ac-log-list">${tRuns
                    .map((r) => {
                      const isHeat = r.kind === 'self_heating';
                      const badge = isHeat
                        ? '<span class="ac-tag-kind ac-kind-warn">Self-Heating</span>'
                        : '<span class="ac-tag-adapter">Cooling Time</span>';
                      const metric = isHeat
                        ? `k_heat: <strong>${Number(r.k_heat || 0).toFixed(4)}</strong> (EWMA ${Number(r.smoothed_k_heat || 0).toFixed(4)}) · ${Number(r.kw2_hrs || 0).toFixed(1)} kW²h`
                        : `Tau: <strong>${Number(r.tau_hrs || 0).toFixed(1)} h</strong> (EWMA ${Number(r.smoothed_tau_hrs || 0).toFixed(1)} h) · Out ${Number(r.outdoor_c ?? 0).toFixed(1)}°C`;
                      return `
                        <div class="ac-log-row">
                          <div class="ac-log-row-top">
                            <div class="ac-item-tags">${badge}<span class="ac-item-label">${Number(r.start_temp_c ?? 0).toFixed(1)}°C → ${Number(r.end_temp_c ?? 0).toFixed(1)}°C (${Number(r.duration_hrs || 0).toFixed(1)}h)</span></div>
                            <span class="ac-item-time">${this._escHtml(r.date || '')}</span>
                          </div>
                          <div class="ac-item-meta"><span>${metric}</span></div>
                        </div>
                      `;
                    })
                    .join('')}</div>`
                : `<div class="ac-log-empty">${invCaps.supports_battery_temp === false ? 'Pack thermal learning is auto-disabled because no Battery Temperature sensor is configured (defaulting safely to 20 °C).' : 'No pack thermal runs recorded yet. GridIQ learns enclosure coupling, cooling Tau, and Joule self-heating passively from normal idle and active cycles.'}</div>`
            }
          `;
        } else if (subTab === 'capacity') {
          const cRuns = Array.isArray(cap.runs) ? [...cap.runs].reverse() : [];
          tabBodyHtml = cRuns.length
            ? `<div class="ac-log-list">${cRuns
                .map(
                  (r) => `
                  <div class="ac-log-row">
                    <div class="ac-log-row-top">
                      <div class="ac-item-tags">
                        <span class="ac-tag-adapter">${this._escHtml(r.direction || 'Cycle')}</span>
                        <span class="ac-item-label">${Number(r.start_soc || 0).toFixed(0)}% → ${Number(r.end_soc || 0).toFixed(0)}% (Δ${Number(r.delta_soc || 0).toFixed(1)}%)</span>
                      </div>
                      <span class="ac-item-time">${this._escHtml(r.date || '')}</span>
                    </div>
                    <div class="ac-item-meta">
                      <span>DC Energy: <strong>${Number(r.dc_kwh || 0).toFixed(2)} kWh</strong> · Raw Est: <strong>${Number(r.measured_cap_kwh || 0).toFixed(2)} kWh</strong></span>
                      <span>Smoothed: <strong>${Number(r.smoothed_cap_kwh || 0).toFixed(2)} kWh</strong></span>
                    </div>
                  </div>
                `
                )
                .join('')}</div>`
            : '<div class="ac-log-empty">No contiguous ≥25% SoC capacity cycles recorded yet. GridIQ learns usable kWh passively during normal daily cycling.</div>';
        } else {
          const rRuns = Array.isArray(rte.runs) ? [...rte.runs].reverse() : [];
          tabBodyHtml = rRuns.length
            ? `<div class="ac-log-list">${rRuns
                .map(
                  (r) => `
                  <div class="ac-log-row">
                    <div class="ac-log-row-top">
                      <div class="ac-item-tags">
                        <span class="ac-tag-adapter">Closed Loop</span>
                        <span class="ac-item-label">${Number(r.start_soc || 0).toFixed(0)}% → ${Number(r.peak_soc || 0).toFixed(0)}% → ${Number(r.end_soc || 0).toFixed(0)}%</span>
                      </div>
                      <span class="ac-item-time">${this._escHtml(r.date || '')}</span>
                    </div>
                    <div class="ac-item-meta">
                      <span>AC In: <strong>${Number(r.ac_in_kwh || 0).toFixed(2)} kWh</strong> → AC Out: <strong>${Number(r.ac_out_kwh || 0).toFixed(2)} kWh</strong></span>
                      <span>AC RTE: <strong>${Number(r.measured_rte_pct || 0).toFixed(1)}%</strong> (Smoothed <strong>${Number(r.smoothed_rte_pct || 0).toFixed(1)}%</strong>)${r.measured_dc_rte_pct != null ? ` · DC <strong>${Number(r.measured_dc_rte_pct).toFixed(1)}%</strong> · Inv <strong>${Number(r.measured_inv_eff_pct || 0).toFixed(1)}%</strong>` : ''}</span>
                    </div>
                  </div>
                `
                )
                .join('')}</div>`
            : '<div class="ac-log-empty">No closed-loop ≥25% SoC round-trip cycles completed yet.</div>';
        }
      }

      const bodyHtml = isOpen
        ? `
          <div class="ac-log-body">
            <div class="seg-group" style="margin-bottom:10px;">
              <button type="button" class="seg-btn ${this._battLearnTab === 'surface' ? 'active' : ''}" data-bl-tab="surface">Rate Surface</button>
              <button type="button" class="seg-btn ${this._battLearnTab === 'thermal' ? 'active' : ''}" data-bl-tab="thermal">Thermal Model</button>
              <button type="button" class="seg-btn ${this._battLearnTab === 'capacity' ? 'active' : ''}" data-bl-tab="capacity">Capacity (${capSamples})</button>
              <button type="button" class="seg-btn ${this._battLearnTab === 'rte' ? 'active' : ''}" data-bl-tab="rte">RTE (${rteSamples})</button>
            </div>
            ${tabBodyHtml}
            <div class="ac-log-footer">
              <span class="ac-log-count">${snap.applied_to_planner ? 'Learned curves & stats <strong>active</strong> in 48h Plan & planner' : 'Shadow mode — toggle <strong>Apply Learned Battery Stats</strong> above to activate'}</span>
              <div class="ac-log-btns">
                <button type="button" class="ac-btn" data-bl-refresh>Refresh</button>
              </div>
            </div>
          </div>
        `
        : '';

      if (forceOpen) {
        return `<div style="margin-top:10px;">${bodyHtml}</div>`;
      }
      return `
        <div class="ac-log-drawer ${isOpen ? 'open' : ''}" style="margin-top:10px;">
          <button type="button" class="ac-log-toggle" data-bl-toggle aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="ac-log-left">
              <span class="ac-log-title">Battery Learning Logbook &amp; 3D Rate Curves</span>
              ${summaryPill}
            </div>
            <span class="ac-log-chev">${isOpen ? '▴' : '▾'}</span>
          </button>
          ${bodyHtml}
        </div>
      `;
    }

    _renderControlsTab() {
      const invCaps = this._getInverterCapabilities();
      const supportsIsland = Boolean(invCaps.supports_island_mode);
      const dispatcherOn = this._isOn('dispatcher_enable');
      const offGridState = this._st('off_grid_idle_enable');
      const hasOffGridSwitch = supportsIsland && Boolean(offGridState && offGridState.state !== 'unavailable');
      const offGridOn = this._isOn('off_grid_idle_enable');
      const peakTopupState = this._st('peak_arbitrage_topup');
      const hasPeakTopup = Boolean(peakTopupState && peakTopupState.state !== 'unavailable');
      const peakTopupOn = this._isOn('peak_arbitrage_topup');
      const peakTriggerP = this._getPeakChargeTriggerP();

      const offpeakMode = this._getOffpeakChargeModeMeta();
      const gentleState = this._st('gentle_offpeak_charging');
      const hasGentle = Boolean(gentleState && gentleState.state !== 'unavailable');
      const gentleOn = this._isOn('gentle_offpeak_charging');

      const weeklyBalState = this._st('weekly_balance_enabled');
      const hasWeeklyBal = Boolean(weeklyBalState && weeklyBalState.state !== 'unavailable');
      const weeklyBalOn = this._isOn('weekly_balance_enabled');
      const solarBalancedRecent = Boolean(this._attr('simulator_sensor', 'solar_balanced_recently', false));

      const hpState = this._st('hp_quarantine');
      const hasHpQuarantine = Boolean(hpState && hpState.state !== 'unavailable');
      const quarantineOn = this._isOn('hp_quarantine');

      const strategyState = this._st('tariff_strategy');
      const currentStrat = strategyState ? strategyState.state : '';
      const options = (strategyState && strategyState.attributes && strategyState.attributes.options) || [
        'Intelligent Octopus Go + Agile Outgoing',
        'Intelligent Octopus Go + Outgoing Fixed',
        'Agile Octopus + Agile Outgoing',
        'Cosy Octopus + Outgoing Fixed',
        'EDF GoElectric + Export 12m',
        'E.ON Next Drive Smart + Flex Export',
      ];

      const solarEst = this._getSolarEstimateSelectMeta();

      const activePairingId = this._getActivePairingId();
      const isCustomTariff =
        activePairingId === 'custom_manual' ||
        currentStrat.includes('Custom Tariff') ||
        Boolean(this._wsMeta && this._wsMeta.tariff_meta && this._wsMeta.tariff_meta.is_custom_tariff);

      const manualOvrState = this._st('manual_rate_override');
      const hasManualOvrSwitch = Boolean(manualOvrState && manualOvrState.state !== 'unavailable');
      const manualOvrOn = this._isOn('manual_rate_override');
      const showManualRateSteppers = isCustomTariff || manualOvrOn;

      const activeImpSrc = this._formatRateSourceLabel(
        String(this._attr('simulator_sensor', 'active_import_source', 'kraken_live'))
      );
      const activeExpSrc = this._formatRateSourceLabel(
        String(this._attr('simulator_sensor', 'active_export_source', 'kraken_live'))
      );
      const activeSrcSummary = activeImpSrc === activeExpSrc
        ? `Auto (${activeImpSrc})`
        : `Auto (Imp: ${activeImpSrc} · Exp: ${activeExpSrc})`;

      const gridMode = this._str('inverter_grid_mode', '3 - On');
      const gridPos = this._getGridModeInt();
      const gridModeLabels = { 1: '1 - Charger Only', 2: '2 - Inverter Only', 3: '3 - On', 4: '4 - Off' };
      const liveGridModeText = gridModeLabels[gridPos] || `${gridPos}`;

      const minSocState = this._st('battery_min_soc');
      const hasMinSoc = Boolean(minSocState && minSocState.state !== 'unavailable');
      const minSocVal = minSocState && minSocState.state !== 'unknown' && minSocState.state !== 'unavailable' ? String(minSocState.state) : '10%';
      const minSocOptions = (minSocState && minSocState.attributes && minSocState.attributes.options) || Array.from({ length: 19 }, (_, i) => `${10 + i * 5}%`);

      const gridModeTiles = [
        { opt: '1 - Charger Only', label: 'Charger', cls: 'vm-blue', tip: 'Direct grid-relay override — pauses Auto Dispatch and holds Charger Only until Auto is resumed.', svg: '<svg viewBox="0 0 24 24"><path d="M16 7h-1V5h-2v2h-2V5H9v2H8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2zm-3 11v-4h-2l3-6v4h2l-3 6z"/></svg>' },
        { opt: '2 - Inverter Only', label: 'Inverter', cls: 'vm-amber', tip: 'Direct grid-relay override — pauses Auto Dispatch and holds Off-Grid Inverter Only until Auto is resumed.', svg: '<svg viewBox="0 0 24 24"><path d="M7 2v11h3v9l7-12h-4l4-8z"/></svg>' },
        { opt: '3 - On', label: 'On', cls: 'vm-green', tip: 'Direct grid-relay override — pauses Auto Dispatch and holds On-Grid until Auto is resumed.', svg: '<svg viewBox="0 0 24 24"><path d="M16 7V3h-2v4h-4V3H8v4H6v7.5L9.5 18v3h5v-3l3.5-3.5V7h-2z"/></svg>' },
        { opt: '4 - Off', label: 'Off', cls: 'vm-red', tip: 'Direct grid-relay override — pauses Auto Dispatch and turns inverter Off until Auto is resumed.', svg: '<svg viewBox="0 0 24 24"><path d="M16 7V3h-2v4h-2.18l4 4H16v3.18l1.61 1.61L18 14.5V7h-2zM4.27 3L3 4.27l3 3V14.5L9.5 18v3h5v-3l1.73-1.73L19.73 20 21 18.73 4.27 3z"/></svg>' },
      ];

      const pendingOpt = this._pendingGridMode && this._pendingGridMode !== gridMode ? this._pendingGridMode : null;
      const pendingMeta = pendingOpt ? gridModeTiles.find((m) => m.opt === pendingOpt) : null;
      const gridModeConfirmCopy = {
        '4 - Off': '<strong>POWER LOSS WARNING:</strong> Switching inverter to <strong>4 - Off</strong> immediately shuts down the inverter and cuts AC power to loads on AC-Out.',
        '1 - Charger Only': 'Switch inverter to <strong>1 - Charger Only</strong>? Pauses Auto Dispatch and disables battery inverting (loads rely on AC grid pass-through only).',
        '2 - Inverter Only': 'Switch inverter to <strong>2 - Inverter Only</strong>? Pauses Auto Dispatch and opens the AC grid relay (Off-Grid islanding).',
        '3 - On': 'Switch inverter to <strong>3 - On</strong>? Pauses Auto Dispatch and holds normal On-Grid operation.',
      };
      const confirmBarHtml = pendingMeta
        ? `
          <div class="vm-confirm ${pendingOpt === '4 - Off' ? 'vm-confirm-danger' : ''}" role="alertdialog" aria-label="Confirm inverter mode change">
            <div class="vm-confirm-msg">${gridModeConfirmCopy[pendingOpt] || `Confirm switching inverter mode to <strong>${this._escHtml(pendingOpt)}</strong>?`}</div>
            <div class="vm-confirm-btns">
              <button type="button" class="vm-confirm-cancel" data-grid-mode-cancel>Cancel</button>
              <button type="button" class="vm-confirm-go ${pendingOpt === '4 - Off' ? 'danger' : ''}" data-grid-mode-confirm>Confirm: ${this._escHtml(pendingMeta.label)}</button>
            </div>
          </div>
        `
        : '';

      const hwOverrideHtml = supportsIsland
        ? `
        <div class="vm-card">
          <div class="vm-header"><div><div class="vm-title">Inverter Grid & Reserve Override</div><div class="vm-sub">Grid Mode: <strong>${this._escHtml(gridMode)}</strong> · Live Relay: <strong>${this._escHtml(liveGridModeText)}</strong> · Min Reserve: <strong>${this._escHtml(minSocVal)}</strong> · Tap a mode to review &amp; confirm</div></div></div>
          <div class="vm-grid">
            ${gridModeTiles.map((m) => {
              const isActive = gridMode === m.opt;
              const isPending = pendingOpt === m.opt;
              const tileCls = isActive ? `vm-active ${m.cls}` : (isPending ? `vm-pending ${m.cls}` : '');
              const badgeHtml = isActive ? '<div class="vm-badge">ACTIVE</div>' : (isPending ? '<div class="vm-badge">CONFIRM?</div>' : '');
              return `<button type="button" class="vm-tile ${tileCls}" data-grid-mode="${this._escHtml(m.opt)}" data-tip="${this._escHtml(m.tip)}"><div class="vm-icon">${m.svg}</div><div class="vm-label">${this._escHtml(m.label)}</div>${badgeHtml}</button>`;
            }).join('')}
          </div>
          ${confirmBarHtml}
          ${hasMinSoc ? `<div class="vm-soc-row ${!dispatcherOn ? 'vm-soc-manual' : ''}" data-tip="Writes hardware battery minimum reserve SoC. Select Stop on Live tab to hold a manual storm-prep reserve.">
            <div class="vm-soc-info">
              <div class="vm-soc-title"><span>Battery Minimum Reserve SoC</span><span class="vm-soc-pill ${!dispatcherOn ? 'vm-soc-pill-manual' : 'vm-soc-pill-auto'}">${!dispatcherOn ? 'Manual Hold' : 'Auto-Managed'}</span></div>
              <div class="vm-soc-sub">${!dispatcherOn ? 'Dispatcher stopped — chosen hardware reserve floor is held until Auto is resumed (e.g. storm prep).' : 'Managed automatically every 5 min. Tap Stop to lock a manual reserve floor.'}</div>
            </div>
            <div class="vm-soc-ctrl"><select class="ctrl-select" data-select="battery_min_soc" aria-label="Battery Minimum Reserve SoC">${minSocOptions.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === minSocVal ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select></div>
          </div>` : ''}
        </div>
        `
        : (hasMinSoc ? `
        <div class="vm-card">
          <div class="vm-soc-row ${!dispatcherOn ? 'vm-soc-manual' : ''}" style="margin-top:0;padding-top:0;border-top:none;">
            <div class="vm-soc-info">
              <div class="vm-soc-title"><span>Battery Minimum Reserve SoC Override</span><span class="vm-soc-pill ${!dispatcherOn ? 'vm-soc-pill-manual' : 'vm-soc-pill-auto'}">${!dispatcherOn ? 'Manual Hold' : 'Auto-Managed'}</span></div>
              <div class="vm-soc-sub">${!dispatcherOn ? 'Dispatcher stopped — chosen hardware reserve SoC is held until Auto is resumed.' : 'Managed automatically by GridIQ. Tap Stop to lock a manual reserve floor.'}</div>
            </div>
            <div class="vm-soc-ctrl"><select class="ctrl-select" data-select="battery_min_soc" aria-label="Battery Minimum Reserve SoC">${minSocOptions.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === minSocVal ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select></div>
          </div>
        </div>
        ` : '');

      const systemActions = [
        { btnKey: 'btn_dispatch_now', svc: 'gridiq.dispatch_now', label: 'Dispatch Now', color: '#29B6F6', tip: 'Evaluates battery SoC, tariffs, and phase loads, writing updated inverter commands.', svg: '<svg viewBox="0 0 24 24"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>' },
        { btnKey: 'btn_calc_target', svc: 'gridiq.calculate_overnight_target', label: 'Calc Target', color: '#FF7043', tip: "Recalculates tonight's overnight off-peak charge target (%).", svg: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm0 18a8 8 0 1 1 8-8 8 8 0 0 1-8 8zm0-13a5 5 0 1 0 5 5 5 5 0 0 0-5-5zm0 8a3 3 0 1 1 3-3 3 3 0 0 1-3 3z"/></svg>' },
        { btnKey: 'btn_run_tariff_sim', svc: 'gridiq.run_tariff_simulation', label: 'Run 48h Sim', color: '#00E676', tip: 'Re-runs the unified 48-hour Dynamic Programming simulation across all selected tariff pairings.', svg: '<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>' },
        { btnKey: '', svc: 'gridiq.refresh_tariffs', label: 'Refresh Tariffs', color: '#26C6DA', tip: 'Fetches fresh regional Kraken unit rates and optional Agile forecasts, then re-runs the 48h Plan simulation.', svg: '<svg viewBox="0 0 24 24"><path d="M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>' },
      ];

      const battCap = this._num('battery_capacity', 77);
      const minSoc = this._num('min_target_soc', 20);
      const maxGridSoc = this._num('max_grid_charge_soc', 95);
      const hasMaxGridSoc = Boolean(this._st('max_grid_charge_soc'));
      const chargeRate = this._num('max_charge_rate', 20);
      const exportRate = this._num('max_export_rate', 10);
      const hasExportRate = Boolean(this._st('max_export_rate'));
      const freeCap = this._num('free_energy_cap', 16);
      const idleBuf = this._num('idle_export_buffer', 100);

      const peakBuy = this._num('peak_buy_price', 0.3426);
      const offpeakBuy = this._num('offpeak_buy_price', 0.066);
      const flatExp = this._num('flat_export_price', 0.12);
      const standing = this._num('standing_charge', 0.5075);
      const arbMargin = this._num('arbitrage_margin', 10);
      const wearCost = this._num('battery_wear_cost', 0.02);
      const hasDwellPen = Boolean(this._st('high_soc_dwell_penalty'));
      const dwellPen = this._num('high_soc_dwell_penalty', 0.0);
      const dwellThreshPct = Math.min(90, Math.round(maxGridSoc));
      const invEff = this._num('inverter_efficiency', 0.96);
      const hasInvEff = Boolean(this._st('inverter_efficiency'));
      const rte = this._num('round_trip_efficiency', 0.92);
      const combinedAcRtePct = (invEff * invEff * rte * 100).toFixed(1);

      const learnedCapSt = this._st('learned_battery_capacity');
      const learnedCapRaw = learnedCapSt ? parseFloat(learnedCapSt.state) : NaN;
      const hasLearnedCap = Boolean(
        learnedCapSt &&
        !['unknown', 'unavailable', 'None', ''].includes(String(learnedCapSt.state)) &&
        Number.isFinite(learnedCapRaw)
      );
      const capSamples = Number(this._attr('learned_battery_capacity', 'samples_count', 0)) || 0;
      const segDir = String(this._attr('learned_battery_capacity', 'active_segment_direction', 'idle'));

      const learnedRteSt = this._st('learned_battery_rte');
      const learnedRteRaw = learnedRteSt ? parseFloat(learnedRteSt.state) : NaN;
      const hasLearnedRte = Boolean(
        learnedRteSt &&
        !['unknown', 'unavailable', 'None', ''].includes(String(learnedRteSt.state)) &&
        Number.isFinite(learnedRteRaw)
      );
      const rteSamples = Number(this._attr('learned_battery_rte', 'samples_count', 0)) || 0;
      const loopTracking = Boolean(this._attr('learned_battery_rte', 'closed_loop_tracking', false));
      const learnedDcRteAttr = this._attr('learned_battery_rte', 'learned_dc_rte_pct', null);
      const learnedInvEffAttr = this._attr('learned_battery_rte', 'learned_inverter_eff_pct', null);
      const hasLearnedDcRte = learnedDcRteAttr != null && Number.isFinite(Number(learnedDcRteAttr));
      const hasLearnedInvEff = learnedInvEffAttr != null && Number.isFinite(Number(learnedInvEffAttr));

      const applyLearnedState = this._st('apply_learned_battery');
      const hasApplyLearned = Boolean(applyLearnedState && applyLearnedState.state !== 'unavailable');
      const applyLearnedOn = this._isOn('apply_learned_battery');
      const preheatSwSt = this._st('battery_preheat_enable');
      const hasBatteryPreheat = Boolean(preheatSwSt && preheatSwSt.state !== 'unavailable');
      const preheatOn = this._isOn('battery_preheat_enable');
      const preheatTargetC = this._num('battery_preheat_target_temp', 12);
      const preheatLeadMin = this._num('battery_preheat_lead_min', 60);
      const preheatActive = Boolean(this._attr('dispatcher_sensor', 'battery_preheat_active', false));
      const preheatStatusTxt = String(this._attr('dispatcher_sensor', 'battery_preheat_status', preheatOn ? 'Armed' : 'Disabled'));
      const hasPhaseAssistCtrl = Boolean(this._st('main_fuse_amps'));
      const paFuseAmps = this._num('main_fuse_amps', 0);
      const paMarginPct = this._num('phase_assist_margin_pct', 90);
      const paPassAmps = this._num('inverter_passthrough_amps', 0);
      const hasOffGridLim = Boolean(this._st('inverter_offgrid_limit_kw') && this._st('inverter_offgrid_limit_kw').state !== 'unavailable');
      const paOffGridKw = this._num('inverter_offgrid_limit_kw', 7.0);
      const isThreePhaseHw = Boolean(this._wsMeta && this._wsMeta.features && this._wsMeta.features.three_phase);
      const hasPaAlerts = Boolean(this._st('phase_assist_alerts'));
      const paAlertsOn = this._isOn('phase_assist_alerts');
      const paStatusTxt = this._str('phase_assist_status', paFuseAmps > 0 ? 'Armed' : 'Standby (Off)');
      const paTier = Number(this._attr('phase_assist_status', 'active_tier', 0)) || 0;
      const slSt = this._st('smart_loads_status');
      const hasSmartLoads = Boolean(slSt && slSt.state !== 'unavailable' && slSt.state !== 'Not Configured');
      const slStatusTxt = slSt ? String(slSt.state) : 'Not Configured';
      const slBreakevenP = Number(this._attr('smart_loads_status', 'dump_breakeven_export_p', 0)) || 0;
      const slRows = Array.isArray(this._attr('smart_loads_status', 'loads', [])) ? this._attr('smart_loads_status', 'loads', []) : [];

      const _shState = this._getShadowModeState();
      const _csSt = this._st('control_scope');
      const _scopeShort = _csSt && String(_csSt.state || '').toLowerCase().includes('charge-only') ? 'Charge-Only' : 'Full Control';
      const _opShort = offpeakMode.exists
        ? String(offpeakMode.current || 'Gentle').split(' ')[0]
        : (hasGentle && gentleOn ? 'Gentle' : 'Full Rate');
      const _dispPillParts = [
        _shState.active ? 'Shadow Mode' : (dispatcherOn ? 'Live' : 'Stopped'),
        _scopeShort,
        _opShort,
      ];
      if (hasOffGridSwitch && offGridOn) _dispPillParts.push('Off-Grid ON');
      const dispatchSummary = _dispPillParts.join(' · ');
      const dispatchPillCls = (!dispatcherOn || _shState.active) ? 'warn' : 'ok';

      const dispatchBody = `
        <div class="ctrl-grid-3">
          <div class="toggle-card ${dispatcherOn ? 'on-green' : 'on-red'}" data-toggle="dispatcher_enable">
            <div><div class="ctrl-title">GridIQ Dispatcher</div><div class="ctrl-sub">${dispatcherOn ? 'Live & Automating' : 'Stopped (Manual Mode)'}</div></div>
            <div class="switch ${dispatcherOn ? 'checked' : ''}"></div>
          </div>
          ${(() => {
            if (!_csSt) return '';
            const opts = Array.isArray(_csSt.attributes && _csSt.attributes.options) ? _csSt.attributes.options : ['Full Control (Charge & Export)', 'Charge-Only (No Forced Export)'];
            return `<div class="ctrl-box no-mb" data-tip="Charge-Only Mode disables forced battery export across both the 48h Plan optimizer and real-time dispatcher (ideal while awaiting an export MPAN or avoiding export cycling). Passive solar overflow still exports normally."><label class="ctrl-label">Inverter Control Scope</label><select class="ctrl-select" data-select="control_scope">${opts.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === _csSt.state ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select></div>`;
          })()}
          ${(() => {
            const shSub = _shState.forced
              ? `Auto-Enforced (${_shState.days_logged}/${_shState.min_days}d history) · Tap Live Banner to Go Live Early`
              : (_shState.active ? 'Active · Zero Inverter Writes (Read-Only)' : 'Off · Live Inverter Control');
            return `<div class="toggle-card ${_shState.active ? 'on-purple' : ''}" data-shadow-toggle data-tip="Shadow Mode runs full 48h Plan optimization and learning with zero inverter writes. Automatically enforced until 7 completed days of home usage are learned (unless Go Live Early is confirmed)."><div><div class="ctrl-title">Shadow Mode (Read-Only)</div><div class="ctrl-sub">${this._escHtml(shSub)}</div></div><div class="switch ${_shState.active ? 'checked' : ''}"></div></div>`;
          })()}
          ${hasOffGridSwitch ? `<div class="toggle-card ${offGridOn ? 'on-purple' : ''}" data-toggle="off_grid_idle_enable">
            <div><div class="ctrl-title">Off-Grid Idle Mode</div><div class="ctrl-sub">${offGridOn ? 'Armed (0W Grid Import)' : 'Disabled (On-Grid Buffer)'}</div></div>
            <div class="switch ${offGridOn ? 'checked' : ''}"></div>
          </div>` : ''}
          ${hasPeakTopup ? `<div class="toggle-card ${peakTopupOn ? 'on-amber' : ''}" data-toggle="peak_arbitrage_topup" data-tip="Allows just-in-time daytime charging at peak import rates before export spikes exceeding ${peakTriggerP.toFixed(1)}p/kWh."><div><div class="ctrl-title">Daytime Peak Top-Up</div><div class="ctrl-sub">${peakTopupOn ? `Armed (≥ ${peakTriggerP.toFixed(1)}p spike)` : `Off-Peak Only (≥ ${peakTriggerP.toFixed(1)}p)`}</div></div><div class="switch ${peakTopupOn ? 'checked' : ''}"></div></div>` : ''}
          ${offpeakMode.exists ? `<div class="ctrl-box no-mb" data-tip="Choose one off-peak charging strategy: Gentle (Spread) charges slowly across the full window to finish 5 mins before off-peak ends; Just-In-Time (Late Start) holds low SoC and starts late to minimise high-SoC dwell; Full Rate charges immediately. A 1h hold is automatically applied on 100% cell-balance nights only.">
            <label class="ctrl-label">Off-Peak Charge Mode</label>
            <select class="ctrl-select" data-select="offpeak_charge_mode">${offpeakMode.options.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === offpeakMode.current ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select>
          </div>` : (hasGentle ? `<div class="toggle-card ${gentleOn ? 'on-green' : ''}" data-toggle="gentle_offpeak_charging" data-tip="Spreads bulk charging across your off-peak window to finish 5 minutes before window end (with a 1h hold on 100% balance nights only)."><div><div class="ctrl-title">Gentle Off-Peak Charging</div><div class="ctrl-sub">${gentleOn ? 'Spread to 5m Before End' : 'Full Max Charge Rate'}</div></div><div class="switch ${gentleOn ? 'checked' : ''}"></div></div>` : '')}
          ${hasWeeklyBal ? `<div class="toggle-card ${weeklyBalOn ? 'on-green' : ''}" data-toggle="weekly_balance_enabled" data-tip="Targets 100% cell balancing on Sunday morning (cheapest window). Automatically skipped if solar PV already reached ≥99.5% within the past 6 days."><div><div class="ctrl-title">Weekly 100% Balance</div><div class="ctrl-sub">${weeklyBalOn ? (solarBalancedRecent ? 'Solar Balanced (Skip Armed)' : 'Sunday 100% Balance Armed') : 'Disabled (Respect Grid Cap)'}</div></div><div class="switch ${weeklyBalOn ? 'checked' : ''}"></div></div>` : ''}
          ${hasHpQuarantine ? `<div class="toggle-card ${quarantineOn ? 'on-green' : ''}" data-toggle="hp_quarantine" data-tip="Reserves predicted heat pump kWh in the battery runway floor so peak grid imports are avoided."><div><div class="ctrl-title">HP Battery Reserve</div><div class="ctrl-sub">${quarantineOn ? 'Reserving HP Runway' : 'Disabled'}</div></div><div class="switch ${quarantineOn ? 'checked' : ''}"></div></div>` : ''}
          <div class="ctrl-box no-mb">
            <label class="ctrl-label">Active Tariff Pairing</label>
            <select class="ctrl-select" data-select="tariff_strategy">${options.map((opt) => `<option value="${this._escHtml(opt)}" ${opt === currentStrat ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select>
          </div>
        </div>
      `;

      return `
        ${hwOverrideHtml}

        ${(() => {
          const cs = this._ctrlSections || {};
          const blSnap = this._getBatteryLearningSnapshot();
          const blCurves = blSnap.curves || {};
          const blCells = Number(blCurves.learned_charge_cells || 0) + Number(blCurves.learned_discharge_cells || 0);
          const blTotalCells = Number(blCurves.total_cells || 42) * 2;

          const flexSnap = this._getFlexibilitySnapshot();
          const flexProv = flexSnap.providers || {};
          const stratHasOctopus = !currentStrat || currentStrat.toLowerCase().includes('octopus');
          const isOctopusTariff = Boolean(
            (flexSnap.is_octopus_tariff !== undefined ? flexSnap.is_octopus_tariff : stratHasOctopus)
            && stratHasOctopus
          );
          const axleEnabled = Boolean(flexProv.axle_enabled);
          const showFlexSection = isOctopusTariff || axleEnabled;
          const hasAutoJoinSw = isOctopusTariff && Boolean(this._st('flex_auto_join_octoplus') && this._st('flex_auto_join_octoplus').state !== 'unavailable');
          const autoJoinOn = isOctopusTariff && this._isOn('flex_auto_join_octoplus');
          const hasFlexBonus = showFlexSection && Boolean(this._st('flex_export_bonus_p'));
          const flexBonusP = this._num('flex_export_bonus_p', 100);

          const hwSummary = `${battCap.toFixed(0)} kWh · ${minSoc.toFixed(0)}% floor · ${chargeRate.toFixed(0)} / ${exportRate.toFixed(1)} kW`;
          const learnSummary = `${hasLearnedCap ? `${learnedCapRaw.toFixed(1)} kWh` : 'Learning'} · ${hasLearnedRte ? `${learnedRteRaw.toFixed(1)}%` : '—'} · ${blCells}/${blTotalCells} cells`;

          const loadSnap = this._getLoadLearningSnapshot();
          const smartLoadSt = this._st('smart_load_forecaster');
          const hasSmartLoad = Boolean(smartLoadSt && smartLoadSt.state !== 'unavailable');
          const smartLoadOn = hasSmartLoad ? this._isOn('smart_load_forecaster') : Boolean(loadSnap.smart_enabled);
          const loadScaleSt = this._st('load_forecast_scaling');
          const hasLoadScale = Boolean(loadScaleSt && loadScaleSt.state !== 'unavailable');
          const loadScalePct = this._num('load_forecast_scaling', Number(loadSnap.scaling_pct || 100));
          const loadDriftSt = this._st('load_drift_cap');
          const hasLoadDrift = Boolean(loadDriftSt && loadDriftSt.state !== 'unavailable');
          const loadDriftCapPct = this._num('load_drift_cap', Number(loadSnap.drift_cap_pct ?? 25));
          const lTherm = loadSnap.thermal || {};
          const lDrift = loadSnap.drift || {};
          const lHeatSlope = Number(lTherm.heat_slope_avg || 0);
          const lCoolSlope = Number(lTherm.cool_slope_avg || 0);
          const lDriftFac = Number(lDrift.factor || 1.0);
          const lDayBadge = loadSnap.is_holiday ? 'Holiday (Weekend)' : (loadSnap.active_day_type === 'weekend' ? 'Weekend' : 'Weekday');
          const lSlopePill = lTherm.active
            ? (lHeatSlope >= lCoolSlope ? `+${lHeatSlope.toFixed(2)} kW/°C` : `+${lCoolSlope.toFixed(2)} kW/°C cool`)
            : 'Flat';
          const p10BufLbl = loadSnap.p10_load_buffer_pct != null ? ` · P10 +${Number(loadSnap.p10_load_buffer_pct).toFixed(0)}%` : '';
          const loadSummary = `${smartLoadOn ? '' : 'Shadow · '}Wk ${Number(loadSnap.weekday_daily_kwh || 0).toFixed(1)} · We ${Number(loadSnap.weekend_daily_kwh || 0).toFixed(1)} kWh · ${lSlopePill} · ${lDriftFac.toFixed(2)}×${p10BufLbl}`;
          const econSummary = `${(invEff * 100).toFixed(0)}% inv · ${(rte * 100).toFixed(0)}% DC · ${(wearCost * 100).toFixed(1)}p wear${dwellPen > 0 ? ` · ${dwellPen.toFixed(2)}p dwell` : ''}`;
          const flexParts = [];
          if (autoJoinOn) flexParts.push('Auto-Join ON');
          if (axleEnabled) flexParts.push(`Axle ${flexProv.axle_mode === 'events_only' ? 'Events Only' : 'Self-Dispatch'}`);
          if (isOctopusTariff && flexSnap.octoplus_points && flexSnap.octoplus_points.points != null) flexParts.push(`${Number(flexSnap.octoplus_points.points).toLocaleString()} pts`);
          const flexSummary = flexParts.length ? flexParts.join(' · ') : `Bonus ${flexBonusP.toFixed(0)}p/kWh`;
          const flexAccTitle = isOctopusTariff && axleEnabled
            ? 'Grid Flexibility &amp; VPP'
            : (axleEnabled ? 'Axle Energy VPP' : 'Grid Flexibility (Octoplus)');
          const tariffSummary = isCustomTariff ? 'Custom Tariff' : (manualOvrOn ? 'Manual Price Override' : activeExpSrc);

          const acData = this._getScopedAdapterData(null);
          const hasAcConflict = acData.active && acData.active.length > 0;
          const sysOpen = Boolean(cs.system || hasAcConflict);
          const hasDiagWarn = Boolean(this._diagData && (this._diagData.errors > 0 || this._diagData.warnings > 0));
          const sysSummary = hasAcConflict
            ? `${acData.active.length} Conflict${acData.active.length === 1 ? '' : 's'}`
            : (hasDiagWarn
                ? `${this._diagData.errors ? `${this._diagData.errors} Err · ` : ''}${this._diagData.warnings} Warn`
                : (acData.events24h && acData.events24h.length ? `${acData.events24h.length} Event${acData.events24h.length === 1 ? '' : 's'} (24h)` : 'All Healthy'));

          const wrapAcc = (key, title, summary, isOpen, bodyHtml, pillCls = '') => `
            <div class="ctrl-acc ${isOpen ? 'open' : ''}">
              <button type="button" class="ctrl-acc-head" data-ctrl-sec="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
                <div class="ctrl-acc-left">
                  <span class="ctrl-acc-title">${title}</span>
                  <span class="ctrl-acc-summary ${pillCls}">${this._escHtml(summary)}</span>
                </div>
                <span class="ctrl-acc-chev">${isOpen ? '▴' : '▾'}</span>
              </button>
              ${isOpen ? `<div class="ctrl-acc-body">${bodyHtml}</div>` : ''}
            </div>
          `;

          const hwBody = `
            <div class="sliders-grid-3">
              <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Battery Size</span><span class="slider-val green" data-fmt="kwh">${battCap.toFixed(0)} kWh</span></div><input type="range" min="10" max="150" step="1" value="${battCap}" data-slider="battery_capacity" /></div>
              <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">End-of-Day Min SoC</span><span class="slider-val red" data-fmt="pct">${minSoc.toFixed(0)}%</span></div><input type="range" min="1" max="50" step="1" value="${minSoc}" data-slider="min_target_soc" /></div>
              ${hasMaxGridSoc ? `<div class="ctrl-box" data-tip="Maximum SoC for normal grid charging. Solar PV and plunge/negative prices (≤0p) still unlock 100% automatically."><div class="slider-top"><span class="ctrl-label">Max Grid Charge SoC</span><span class="slider-val cyan" data-fmt="pct">${maxGridSoc.toFixed(0)}%</span></div><input type="range" min="80" max="100" step="1" value="${maxGridSoc}" data-slider="max_grid_charge_soc" /></div>` : ''}
              <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Max Charge Rate</span><span class="slider-val amber" data-fmt="kw">${chargeRate.toFixed(1)} kW</span></div><input type="range" min="1" max="30" step="0.5" value="${chargeRate}" data-slider="max_charge_rate" /></div>
              ${hasExportRate ? `<div class="ctrl-box" data-tip="Maximum permitted net grid export power — your DNO G98 (3.68 kW) or G99 export ceiling. Caps both planned battery export and CT-regulated export limits (e.g. Sigenergy grid_export_limitation). Set to 0.0 kW to disable voluntary battery export."><div class="slider-top"><span class="ctrl-label">Max Export Rate (DNO / G99)</span><span class="slider-val purple" data-fmt="kw">${exportRate.toFixed(1)} kW</span></div><input type="range" min="0" max="30" step="0.1" value="${exportRate}" data-slider="max_export_rate" /></div>` : ''}
              ${hasOffGridLim ? `<div class="ctrl-box" data-tip="Continuous AC output rating per inverter phase. Caps total inverter discharge (house load + voluntary export) in the 48h planner${isThreePhaseHw ? ' across all 3 phases' : ''}, and sets your per-phase off-grid overload limit in PhaseAssist."><div class="slider-top"><span class="ctrl-label">Inverter AC Rating${isThreePhaseHw ? ' (Per Phase)' : ''}</span><span class="slider-val red" data-fmt="${isThreePhaseHw ? 'invac3' : 'kw'}">${isThreePhaseHw ? `${paOffGridKw.toFixed(1)} kW/ph · ${(paOffGridKw * 3).toFixed(1)} kW` : `${paOffGridKw.toFixed(1)} kW`}</span></div><input type="range" min="1" max="30" step="0.5" value="${paOffGridKw}" data-slider="inverter_offgrid_limit_kw" /></div>` : ''}
              <div class="ctrl-box" data-tip="Shared grid import cap (house + EV) per hour for Octopus Weekend Happy Hours (e.g. 16 kWh/h) and generic free-energy calendars. Automatically uncapped during Octopus Power Up sessions. Set to 0 for uncapped."><div class="slider-top"><span class="ctrl-label">Free Energy Import Cap</span><span class="slider-val cyan" data-fmt="cap">${freeCap > 0 ? `${freeCap.toFixed(1)} kWh` : 'Uncapped'}</span></div><input type="range" min="0" max="50" step="0.5" value="${freeCap}" data-slider="free_energy_cap" /></div>
              <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Idle Export Buffer</span><span class="slider-val blue" data-fmt="w">${idleBuf.toFixed(0)} W</span></div><input type="range" min="0" max="500" step="10" value="${idleBuf}" data-slider="idle_export_buffer" /></div>
            </div>
            ${hasPhaseAssistCtrl ? `
              <div class="sec-head" style="margin-top:12px;">Whole-Home Main Fuse PhaseAssist (Soft Load Coordination)</div>
              <div class="ctrl-grid-3" style="margin-bottom:10px;">
                <div class="stat-tile" data-tip="Brand-agnostic 4-tier peak shaving: Tier 1 throttles battery charging, Tier 2 throttles EV amps, Tier 3 releases Self-Use discharge assist, Tier 4 sends sustained-overload alerts. Software coordination only — never replaces hardware fuses or EV CT clamps.">
                  <div class="stat-label">PHASEASSIST STATUS</div>
                  <div class="stat-val ${paTier >= 3 ? 'red' : (paTier >= 1 ? 'amber' : (paFuseAmps > 0 ? 'green' : 'cyan'))}" style="font-size:15px;">${this._escHtml(paStatusTxt)}</div>
                  <div class="stat-sub">${paFuseAmps > 0 ? `Soft ceiling: <strong>${((paFuseAmps * 0.23) * (paMarginPct / 100)).toFixed(1)} kW/ph</strong> (${paFuseAmps.toFixed(0)}A × ${paMarginPct.toFixed(0)}%)` : 'Set Main Fuse Rating &gt; 0 A to arm'}</div>
                </div>
                ${hasPaAlerts ? `<div class="toggle-card ${paAlertsOn ? 'on-amber' : ''}" data-toggle="phase_assist_alerts" data-tip="Tier 4 Safety Alerts: notifies your phone / HA panel (bypassing quiet hours, 15-min cooldown) if load stays above your soft ceiling for 30+ seconds after battery &amp; EV are throttled."><div><div class="ctrl-title">Tier 4 Overload Alerts</div><div class="ctrl-sub">${paAlertsOn ? 'Armed (30s Sustained · Quiet-Hours Bypass)' : 'Disabled'}</div></div><div class="switch ${paAlertsOn ? 'checked' : ''}"></div></div>` : ''}
                ${hasSmartLoads ? `<div class="stat-tile" data-tip="PhaseAssist Smart Loads: turns off configured switches on overloaded phases before EV charging is reduced, and opportunistically dumps plunge/free/clipped solar or full-battery surplus below your auto-calculated stored-energy replacement cost (${slBreakevenP.toFixed(1)}p/kWh).">
                  <div class="stat-label">SMART LOADS</div>
                  <div class="stat-val ${slStatusTxt.startsWith('Shedding') ? 'amber' : (slStatusTxt.startsWith('Dumping') ? 'green' : 'cyan')}" style="font-size:15px;">${this._escHtml(slStatusTxt)}</div>
                  <div class="stat-sub">${slRows.map((r) => `${this._escHtml(r.name)}: <strong>${this._escHtml(r.state)}</strong>`).join(' · ') || `Dump ≤ ${slBreakevenP.toFixed(1)}p/kWh`}</div>
                </div>` : ''}
              </div>
              <div class="sliders-grid-3">
                <div class="ctrl-box" data-tip="Your incoming DNO main cut-out fuse rating per phase (e.g. 60A, 80A, or 100A). Set to 0 A to disable Main Fuse PhaseAssist."><div class="slider-top"><span class="ctrl-label">Main Fuse Rating (Per Phase)</span><span class="slider-val amber" data-fmt="fuseamps">${paFuseAmps > 0 ? `${paFuseAmps.toFixed(0)} A · ${(paFuseAmps * 0.23).toFixed(1)} kW/ph` : 'Off'}</span></div><input type="range" min="0" max="200" step="5" value="${paFuseAmps}" data-slider="main_fuse_amps" /></div>
                <div class="ctrl-box" data-tip="Soft ceiling percentage of your Main Fuse (default 90%, e.g. 20.7 kW on 100A or 12.4 kW on 60A) where PhaseAssist begins smooth Tier 1–3 shaving."><div class="slider-top"><span class="ctrl-label">PhaseAssist Soft Margin</span><span class="slider-val cyan" data-fmt="pct">${paMarginPct.toFixed(0)}%</span></div><input type="range" min="75" max="100" step="1" value="${paMarginPct}" data-slider="phase_assist_margin_pct" /></div>
                <div class="ctrl-box" data-tip="Optional inline inverter pass-through transfer-switch rating per phase (leave at 0 A for grid-parallel hybrids; set e.g. 35A or 50A only if whole-home loads pass through an internal relay smaller than your main fuse)."><div class="slider-top"><span class="ctrl-label">Inline Pass-Through Limit</span><span class="slider-val purple" data-fmt="fuseamps">${paPassAmps > 0 ? `${paPassAmps.toFixed(0)} A · ${(paPassAmps * 0.23).toFixed(1)} kW/ph` : 'Off'}</span></div><input type="range" min="0" max="200" step="5" value="${paPassAmps}" data-slider="inverter_passthrough_amps" /></div>
              </div>
            ` : ''}
          `;

          const learnBody = `
            <div class="ctrl-grid-3">
              <div class="stat-tile" data-tip="Passively learned usable capacity from contiguous ≥25% SoC charge/discharge runs (rejecting ±15% outliers).">
                <div class="stat-label">LEARNED USABLE CAPACITY</div>
                <div class="stat-val ${hasLearnedCap ? 'green' : 'cyan'}">${hasLearnedCap ? `${learnedCapRaw.toFixed(2)} kWh` : 'Learning…'}</div>
                <div class="stat-sub">${capSamples} cycle${capSamples === 1 ? '' : 's'} · Nominal <strong>${battCap.toFixed(0)} kWh</strong>${segDir !== 'idle' ? ` · ${this._escHtml(segDir)}` : ''}</div>
              </div>
              <div class="stat-tile" data-tip="End-to-end round-trip efficiency (AC-in to AC-out) learned from closed-loop ≥25% SoC cycles (persisted across restarts) and decomposed into Battery DC Efficiency and Inverter AC↔DC Efficiency.">
                <div class="stat-label">LEARNED ROUND-TRIP EFF.</div>
                <div class="stat-val ${hasLearnedRte ? 'green' : 'cyan'}">${hasLearnedRte ? `${learnedRteRaw.toFixed(1)}%` : 'Learning…'}</div>
                <div class="stat-sub">${rteSamples} loop${rteSamples === 1 ? '' : 's'} · Nominal <strong>${combinedAcRtePct}%</strong>${hasLearnedDcRte ? ` · DC <strong>${Number(learnedDcRteAttr).toFixed(1)}%</strong>` : ''}${hasLearnedInvEff ? ` · Inv <strong>${Number(learnedInvEffAttr).toFixed(1)}%</strong>` : ''}${loopTracking ? ' · Loop active' : ''}</div>
              </div>
              ${hasApplyLearned ? `<div class="toggle-card ${applyLearnedOn ? 'on-green' : ''}" data-toggle="apply_learned_battery" data-tip="When enabled, GridIQ feeds learned usable capacity, round-trip efficiency, and SoC × Temperature rate curves into the 48h simulator, overnight target planner, and gentle charging.">
                <div><div class="ctrl-title">Apply Learned Battery Stats</div><div class="ctrl-sub">${applyLearnedOn ? ((hasLearnedCap || hasLearnedRte) ? 'Active in Planner & Simulator' : 'Armed (nominal until 1st cycle)') : 'Shadow Mode (Read-Only)'}</div></div>
                <div class="switch ${applyLearnedOn ? 'checked' : ''}"></div>
              </div>` : ''}
            </div>
            ${hasBatteryPreheat ? `
              <div class="ctrl-grid-3" style="margin-top:10px;">
                <div class="toggle-card ${preheatActive ? 'on-amber' : (preheatOn ? 'on-green' : '')}" data-toggle="battery_preheat_enable" data-tip="Automatically enables your inverter's native battery pack heater ahead of scheduled heavy charge/export windows when cold, with a 2-hour max runtime safety cutoff and automatic schedule restore.">
                  <div><div class="ctrl-title">Battery Preheating</div><div class="ctrl-sub">${this._escHtml(preheatStatusTxt)}</div></div>
                  <div class="switch ${preheatOn ? 'checked' : ''}"></div>
                </div>
                <div class="ctrl-box no-mb" data-tip="Target internal battery temperature (°C) where GridIQ stops preheating so your pack avoids cold BMS derating."><div class="slider-top"><span class="ctrl-label">Preheat Target Temp</span><span class="slider-val amber" data-fmt="temp">${preheatTargetC.toFixed(1)}°C</span></div><input type="range" min="5" max="20" step="1" value="${preheatTargetC}" data-slider="battery_preheat_target_temp" /></div>
                <div class="ctrl-box no-mb" data-tip="How many minutes before a scheduled ≥2 kW Charge, Export, or Off-Peak window GridIQ starts preheating a cold battery."><div class="slider-top"><span class="ctrl-label">Preheat Lead Time</span><span class="slider-val cyan" data-fmt="mins">${preheatLeadMin.toFixed(0)} min</span></div><input type="range" min="15" max="120" step="15" value="${preheatLeadMin}" data-slider="battery_preheat_lead_min" /></div>
              </div>
            ` : ''}
            ${this._renderBatteryLearningDrawer(true)}
          `;

          const loadBody = `
            <div class="ctrl-grid-3">
              <div class="stat-tile" data-tip="35-day recency-weighted Weekday vs. Weekend residual household load (with symmetric outlier rejection and automatic HA Workday holiday detection).">
                <div class="stat-label">WEEKDAY VS. WEEKEND</div>
                <div class="stat-val cyan">${Number(loadSnap.weekday_daily_kwh || 0).toFixed(1)} / ${Number(loadSnap.weekend_daily_kwh || 0).toFixed(1)} kWh</div>
                <div class="stat-sub">${Number(loadSnap.weekday_days || 0)} wk · ${Number(loadSnap.weekend_days || 0)} we · Today: <strong>${this._escHtml(lDayBadge)}</strong>${loadSnap.tomorrow_day_type && loadSnap.tomorrow_day_type !== loadSnap.active_day_type ? ` → ${loadSnap.tomorrow_day_type === 'weekend' ? 'We' : 'Wk'}` : ''}</div>
              </div>
              <div class="stat-tile" data-tip="Piecewise Heating (&lt;15.5°C) / Cooling (&gt;22.0°C) degree-day regression on residual household load (excludes heat pump, EV, and diverter). Auto-gates to Flat when correlation or temp span is low.">
                <div class="stat-label">RESIDUAL THERMAL SLOPE</div>
                <div class="stat-val ${lTherm.active ? 'amber' : 'green'}">${lTherm.active ? (lHeatSlope >= lCoolSlope ? `+${lHeatSlope.toFixed(2)} kW/°C` : `+${lCoolSlope.toFixed(2)} kW/°C`) : (loadSnap.heat_pump_separated ? 'Flat (HP Sep.)' : (Number(lTherm.temp_samples || 0) >= 18 ? 'Flat' : 'Learning…'))}</div>
                <div class="stat-sub">${Number(lTherm.temp_samples || 0)} temp hrs (${Number(lTherm.temp_span_c || 0).toFixed(1)}°C span) · ${lTherm.active ? (lHeatSlope >= lCoolSlope ? '&lt;15.5°C HDD' : '&gt;22.0°C CDD') : 'Zero double-count'}</div>
              </div>
              <div class="stat-tile" data-tip="Bounded same-day drift multiplier from today's completed hours (requires ≥3 hrs). Linearly decays back to 1.00× over the next 8 hours without altering tomorrow.">
                <div class="stat-label">LIVE INTRADAY DRIFT</div>
                <div class="stat-val ${lDrift.active ? (lDriftFac > 1 ? 'amber' : 'cyan') : 'green'}">${lDriftFac.toFixed(2)}×</div>
                <div class="stat-sub">${lDrift.active ? `${Number(lDrift.completed_hours || 0)}h obs · decays over 8h` : (loadDriftCapPct <= 0 ? 'Drift disabled (0%)' : `${Number(lDrift.completed_hours || 0)}h obs · Neutral`)}</div>
              </div>
            </div>
            <div class="sliders-grid-3" style="margin-top:10px;">
              ${hasSmartLoad ? `<div class="toggle-card ${smartLoadOn ? 'on-green' : ''}" data-toggle="smart_load_forecaster" data-tip="Feeds the Weekday/Weekend + Thermal HDD/CDD + Live Drift model into the 48h Plan simulator, overnight planner, and dynamic reserve floor. Switch OFF for legacy flat rolling average.">
                <div><div class="ctrl-title">Smart Load Forecaster</div><div class="ctrl-sub">${smartLoadOn ? 'Active in DP &amp; Runway Floor' : 'Shadow Mode (Legacy Flat)'}</div></div>
                <div class="switch ${smartLoadOn ? 'checked' : ''}"></div>
              </div>` : ''}
              ${hasLoadScale ? `<div class="ctrl-box" data-tip="Global multiplier on household residual load forecast (e.g. 110% for extra winter buffer, or 85% while away) without altering learned history."><div class="slider-top"><span class="ctrl-label">Load Forecast Scaling</span><span class="slider-val cyan" data-fmt="pct">${loadScalePct.toFixed(0)}%</span></div><input type="range" min="80" max="130" step="5" value="${loadScalePct}" data-slider="load_forecast_scaling" /></div>` : ''}
              ${hasLoadDrift ? `<div class="ctrl-box" data-tip="Maximum ±% adjustment allowed for live same-day occupancy drift (guests, holidays, working from home). Set to 0% to disable intraday drift."><div class="slider-top"><span class="ctrl-label">Live Load Drift Cap</span><span class="slider-val amber" data-fmt="driftcap">${loadDriftCapPct > 0 ? `±${loadDriftCapPct.toFixed(0)}%` : 'Off'}</span></div><input type="range" min="0" max="40" step="5" value="${loadDriftCapPct}" data-slider="load_drift_cap" /></div>` : ''}
            </div>
            ${this._renderLoadLearningVisual(loadSnap)}
          `;

          const econBody = `
            <div class="sliders-grid-3">
              ${this._renderPenceStepper({ key: 'battery_wear_cost', label: 'Battery Wear Cost', valueGbp: wearCost, colorClass: 'amber', unit: '/kWh', maxP: 25, stepBtn: 0.1 })}
              ${hasDwellPen ? `<div class="ctrl-box" data-tip="Virtual hourly penalty (p/kWh/h) for holding energy above ${dwellThreshPct}% SoC (auto-linked to min(90%, Max Grid Charge SoC)). Pushes charging just-in-time and trims the top slice early when export spreads are flat. Bypassed during Weekly 100% Balance and Power Up windows. Guide: 0.00 Off · 0.05–0.10p LFP · 0.20–0.50p NMC."><div class="slider-top"><span class="ctrl-label">Full-Charge Penalty (&gt;${dwellThreshPct}%)</span><span class="slider-val amber" data-fmt="dwell">${dwellPen > 0 ? `${dwellPen.toFixed(2)}p/kWh/h` : 'Off'}</span></div><input type="range" min="0" max="1" step="0.05" value="${dwellPen}" data-slider="high_soc_dwell_penalty" /></div>` : ''}
              <div class="ctrl-box"><div class="slider-top"><span class="ctrl-label">Minimum Profit Margin</span><span class="slider-val purple" data-fmt="pct">${arbMargin.toFixed(0)}%</span></div><input type="range" min="0" max="50" step="1" value="${arbMargin}" data-slider="arbitrage_margin" /></div>
              ${hasInvEff ? `<div class="ctrl-box" data-tip="Nominal single-leg inverter AC↔DC conversion efficiency (~96%). Applied once on AC charge and once on AC discharge; bypassed for DC-coupled solar PV charging. Automatically learned from completed RTE loops when Apply Learned Battery Stats is ON."><div class="slider-top"><span class="ctrl-label">Inverter AC↔DC Eff.${(applyLearnedOn && hasLearnedInvEff) ? ` <small style="color:var(--giq-green-txt);font-weight:700;">Learned ${Number(learnedInvEffAttr).toFixed(1)}%</small>` : ''}</span><span class="slider-val cyan" data-fmt="eff">${(invEff * 100).toFixed(0)}% (${invEff.toFixed(2)})</span></div><input type="range" min="0.80" max="1.0" step="0.01" value="${invEff}" data-slider="inverter_efficiency" /></div>` : ''}
              <div class="ctrl-box" data-tip="Nominal battery DC electrochemical round-trip efficiency (~92% DC RTE ≈ 96% each way). Combined AC-to-AC nominal: ${combinedAcRtePct}%. Automatically learned from completed RTE loops when Apply Learned Battery Stats is ON."><div class="slider-top"><span class="ctrl-label">Battery DC Efficiency${(applyLearnedOn && hasLearnedDcRte) ? ` <small style="color:var(--giq-green-txt);font-weight:700;">Learned ${Number(learnedDcRteAttr).toFixed(1)}%</small>` : ''}</span><span class="slider-val green" data-fmt="eff">${(rte * 100).toFixed(0)}% (${rte.toFixed(2)})</span></div><input type="range" min="0.5" max="1.0" step="0.01" value="${rte}" data-slider="round_trip_efficiency" /></div>
            </div>
          `;

          const flexBody = `
            <div class="ctrl-grid-3">
              ${hasAutoJoinSw ? `<div class="toggle-card ${autoJoinOn ? 'on-green' : ''}" data-toggle="flex_auto_join_octoplus" data-tip="Automatically enrolls eligible BottlecapDave Octoplus Power Down Saving Sessions (skips 0-point sessions). Power Up and Weekend Happy Hour sessions always require manual opt-in so credits/tokens are never spent automatically.">
                <div><div class="ctrl-title">Auto-Join Octoplus Power Down</div><div class="ctrl-sub">${autoJoinOn ? 'Power Down auto · Power Up manual' : 'Manual Join for all sessions'}</div></div>
                <div class="switch ${autoJoinOn ? 'checked' : ''}"></div>
              </div>` : ''}
              ${hasFlexBonus ? `<div class="ctrl-box" data-tip="${axleEnabled ? 'Fallback export bonus (p/kWh) used for Axle VPP (default 100p = £1/kWh) or flexibility events without a published rate.' : 'Fallback export bonus (p/kWh) used for Power Down sessions if Octopoints per kWh is not published.'}"><div class="slider-top"><span class="ctrl-label">Flexibility Export Bonus</span><span class="slider-val amber" data-fmt="p">${flexBonusP.toFixed(0)}p/kWh</span></div><input type="range" min="0" max="400" step="5" value="${flexBonusP}" data-slider="flex_export_bonus_p" /></div>` : ''}
              ${axleEnabled ? `<div class="stat-tile">
                <div class="stat-label">AXLE ENERGY VPP</div>
                <div class="stat-val green">${flexProv.axle_mode === 'events_only' ? 'Events Only' : 'Self-Dispatch'}</div>
                <div class="stat-sub">${flexProv.axle_error ? this._escHtml(flexProv.axle_error) : `Status: <strong>${this._escHtml(flexProv.axle_status || 'Connected')}</strong>`}</div>
              </div>` : ''}
              ${isOctopusTariff ? (() => {
                const b = flexSnap.baseline || {};
                const wdRec = Number(b.weekdays_recorded || 0);
                const wdTgt = Number(b.weekdays_target || 10);
                const weRec = Number(b.weekends_recorded || 0);
                const weTgt = Number(b.weekends_target || 4);
                const pkNet = b.peak_evening_avg_net_kwh;
                const pkTxt = pkNet != null ? `16–19h avg net: <strong>${Number(pkNet) >= 0 ? '+' : ''}${Number(pkNet).toFixed(1)} kWh</strong>` : 'Collecting 30m import/export history…';
                return `<div class="stat-tile" data-tip="Rolling 48-slot metered net grid baseline (last 10 non-event weekdays / 4 weekend days) used to calculate true Octopus Power Up &amp; Power Down profit.">
                  <div class="stat-label">OCTOPUS ROLLING BASELINE</div>
                  <div class="stat-val ${wdRec >= 3 ? 'green' : 'cyan'}">${wdRec}/${wdTgt} wk · ${weRec}/${weTgt} we</div>
                  <div class="stat-sub">${pkTxt}</div>
                </div>`;
              })() : ''}
            </div>
          `;

          const tariffBody = `
            ${!isCustomTariff && hasManualOvrSwitch ? `
              <div class="ctrl-grid-3" style="margin-bottom:${showManualRateSteppers ? '10px' : '0'};">
                <div class="toggle-card ${manualOvrOn ? 'on-amber' : ''}" data-toggle="manual_rate_override" data-tip="Normally OFF so GridIQ uses your live account tariff sensors or regional tariff API. Switch ON only if you want to manually override active ToU/flat prices.">
                  <div><div class="ctrl-title">Manual Active Rate Override</div><div class="ctrl-sub">${manualOvrOn ? 'Manual override ON — editing active prices below' : activeSrcSummary}</div></div>
                  <div class="switch ${manualOvrOn ? 'checked' : ''}"></div>
                </div>
              </div>
            ` : ''}
            ${showManualRateSteppers ? `
              <div class="sliders-grid-3">
                ${this._renderPenceStepper({ key: 'peak_buy_price', label: 'Peak Buy Price', valueGbp: peakBuy, colorClass: 'red', unit: '/kWh', maxP: 150, stepBtn: 0.1 })}
                ${this._renderPenceStepper({ key: 'offpeak_buy_price', label: 'Off-Peak Buy Price', valueGbp: offpeakBuy, colorClass: 'blue', unit: '/kWh', maxP: 50, stepBtn: 0.1 })}
                ${this._renderPenceStepper({ key: 'flat_export_price', label: 'Flat Export Rebate', valueGbp: flatExp, colorClass: 'amber', unit: '/kWh', maxP: 100, stepBtn: 0.5 })}
                ${this._renderPenceStepper({ key: 'standing_charge', label: 'Standing Charge', valueGbp: standing, colorClass: '', unit: '/d', maxP: 200, stepBtn: 0.5 })}
              </div>
            ` : ''}
          `;

          const sysBody = `
            <div class="actions-row-5">
              ${systemActions.map((a) => `<button class="act-btn" data-btn-key="${a.btnKey}" data-svc="${a.svc}" data-label="${a.label}" data-tip="${a.tip}"><span class="act-icon" style="color:${a.color}">${a.svg}</span><span class="act-lbl">${a.label}</span></button>`).join('')}
            </div>
            ${this._renderDiagnosticsPanel()}
            ${this._renderAdapterLogDrawer(null)}
          `;

          const _ogCtrl = this._getOffGridMeta();
          const _ogG = _ogCtrl.gen || {};
          const offGridAccHtml = _ogCtrl.enabled
            ? wrapAcc(
                'offgrid_gen',
                'Off-Grid Generator Control &amp; Guardrails',
                `${_ogG.status || 'Standby'} · Bulk ${Number(_ogG.bulk_cutoff_soc || 85).toFixed(0)}%`,
                Boolean(cs.offgrid_gen || _ogG.short_cycle_risk || _ogG.fault_active || _ogG.service_overdue),
                `
                  ${_ogG.short_cycle_risk && _ogG.short_cycle_warning ? `<div class="alert alert-amber" style="margin-bottom:10px;"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Short-Cycle Advisory</div><div class="alert-sub">${this._escHtml(_ogG.short_cycle_warning)}</div></div></div>` : ''}
                  ${_ogG.fault_active ? `<div class="alert alert-red" style="margin-bottom:10px;"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">Generator Start Fault</div><div class="alert-sub">${this._escHtml(_ogG.fault_reason || 'Start watchdog triggered.')}</div></div></div>` : ''}
                  ${(_ogG.service_overdue || _ogG.service_due_soon) ? `<div class="alert alert-amber" style="margin-bottom:10px;"><div class="alert-dot"></div><div class="alert-body"><div class="alert-title">${_ogG.service_overdue ? 'Service / Oil Change Overdue' : 'Service Due Soon'}</div><div class="alert-sub">${Number(_ogG.hours_since_service || 0).toFixed(1)} h logged since last service (interval ${Number(_ogG.service_interval_hours || 100).toFixed(0)} h).</div></div></div>` : ''}
                  <div class="stats-grid" style="margin-bottom:8px;">
                    <div class="stat-tile"><div class="stat-label">GENERATOR STATUS</div><div class="stat-val ${_ogG.fault_active ? 'red' : (_ogG.running ? 'amber' : 'cyan')}">${this._escHtml(_ogG.status || 'Standby')}</div><div class="stat-sub">Rated: <strong>${Number(_ogG.rated_kw || 5).toFixed(1)} kW</strong> · Today: <strong>${Number(_ogG.today_runtime_min || 0).toFixed(0)} min</strong></div></div>
                    <div class="stat-tile"><div class="stat-label">AUTO BULK CUTOFF</div><div class="stat-val green">${Number(_ogG.bulk_cutoff_soc || 85).toFixed(0)}%</div><div class="stat-sub">${this._escHtml(_ogG.bulk_cutoff_reason || 'Taper + Solar')}</div></div>
                    <div class="stat-tile"><div class="stat-label">FAVOURABLE HOURS</div><div class="stat-val cyan" style="font-size:15px;">Wkday ${this._escHtml(_ogG.weekday_window || '08:00–20:00')}</div><div class="stat-sub">Wkend: <strong>${this._escHtml(_ogG.weekend_window || '09:00–20:00')}</strong></div></div>
                    <div class="stat-tile"><div class="stat-label">ENGINE PROTECTION</div><div class="stat-val amber" style="font-size:15px;">Min ${Number(_ogG.effective_min_runtime_min || 45)}m · Cool ${Number(_ogG.min_cooldown_min || 30)}m</div><div class="stat-sub">Quiet override: <strong>${Number(_ogG.quiet_emergency_soc || 0) > 0 ? `${Number(_ogG.quiet_emergency_soc).toFixed(0)}%` : 'Off (GX Failsafe)'}</strong></div></div>
                    <div class="stat-tile"><div class="stat-label">FUEL &amp; RUNTIME LEDGER</div><div class="stat-val cyan" style="font-size:15px;">30d: ${Number((_ogG.stats_30d && _ogG.stats_30d.runtime_hours) || 0).toFixed(1)}h · ${Number((_ogG.stats_30d && _ogG.stats_30d.fuel_l) || 0).toFixed(1)} L</div><div class="stat-sub">Today: <strong>${Number(_ogG.today_fuel_l || 0).toFixed(2)} L</strong> · Total: <strong>${Number(_ogG.lifetime_runtime_hours || 0).toFixed(1)} h</strong> (${Number(_ogG.lifetime_starts || 0)} starts)</div></div>
                    <div class="stat-tile"><div class="stat-label">SERVICE, EXERCISE &amp; CO-HEAT</div><div class="stat-val ${_ogG.service_overdue ? 'red' : (_ogG.service_due_soon ? 'amber' : 'green')}" style="font-size:15px;">${Number(_ogG.hours_since_service || 0).toFixed(1)} / ${Number(_ogG.service_interval_hours || 100).toFixed(0)} h</div><div class="stat-sub">Exercise: <strong>${Number(_ogG.exercise_interval_days || 0) > 0 ? `Every ${_ogG.exercise_interval_days}d` : 'Off'}</strong> · Co-Heat: <strong>${_ogG.coheat_active ? 'Active' : (_ogG.coheat_enabled ? 'Ready' : 'Off')}</strong></div></div>
                  </div>
                  <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;">
                    <button type="button" class="pill-btn" data-og-log-service>Mark Service Done (Reset Hours)</button>
                  </div>
                `,
                (_ogG.fault_active || _ogG.service_overdue) ? 'warn' : (_ogG.running ? 'ok' : '')
              )
            : '';
          const _cmMeta = this._getCommissioningSummaryMeta();
          const commOpen = Boolean(cs.commissioning || _cmMeta.isLiveSess || this._commShadowUnlockAsk);
          return [
            wrapAcc('dispatch', 'Dispatch &amp; Strategy Controls', dispatchSummary, Boolean(cs.dispatch), dispatchBody, dispatchPillCls),
            offGridAccHtml,
            wrapAcc('commissioning', 'Hardware Commissioning &amp; Scorecard', _cmMeta.pillTxt, commOpen, this._renderCommissioningBody(), _cmMeta.pillCls),
            wrapAcc('hardware', 'Hardware &amp; Limits', hwSummary, Boolean(cs.hardware), hwBody),
            wrapAcc('economics', 'Battery Economics', econSummary, Boolean(cs.economics), econBody),
            showFlexSection ? wrapAcc('flexibility', flexAccTitle, flexSummary, Boolean(cs.flexibility), flexBody, (autoJoinOn || axleEnabled) ? 'ok' : '') : '',
            _ogCtrl.enabled ? '' : wrapAcc('tariffs', isCustomTariff ? 'Custom Tariff Prices' : 'Tariff Rate Source &amp; Overrides', tariffSummary, Boolean(cs.tariffs), tariffBody),
            wrapAcc('system', 'System Actions &amp; Adapter Health', sysSummary, sysOpen, sysBody, (hasAcConflict || hasDiagWarn) ? 'warn' : 'ok'),
            `<div class="giq-ctrl-footer">
              <span>GridIQ is 100% free &amp; open source (no paywalls).</span>
              <span>
                <a href="https://ko-fi.com/gridiq" target="_blank" rel="noopener noreferrer">Ko-fi</a> ·
                <a href="https://github.com/sponsors/CTRDevelopments" target="_blank" rel="noopener noreferrer">GitHub Sponsors</a> ·
                <a href="https://share.octopus.energy/sage-panda-520" target="_blank" rel="noopener noreferrer" title="Independent open-source project — not affiliated with Octopus Energy. Switching via this link splits £100 bill credit (£50 each).">Octopus £50 Referral</a>
              </span>
            </div>`,
          ].join('');
        })()}
      `;
    }

    _renderLearningTab() {
      const cs = this._ctrlSections || {};
      const battCap = this._num('battery_capacity', 77);
      const invEff = this._num('inverter_efficiency', 0.96);
      const rte = this._num('round_trip_efficiency', 0.92);
      const combinedAcRtePct = (invEff * invEff * rte * 100).toFixed(1);
      const learnedCapSt = this._st('learned_battery_capacity');
      const learnedCapRaw = learnedCapSt ? parseFloat(learnedCapSt.state) : NaN;
      const hasLearnedCap = Boolean(
        learnedCapSt &&
        !['unknown', 'unavailable', 'None', ''].includes(String(learnedCapSt.state)) &&
        Number.isFinite(learnedCapRaw)
      );
      const capSamples = Number(this._attr('learned_battery_capacity', 'samples_count', 0)) || 0;
      const segDir = String(this._attr('learned_battery_capacity', 'active_segment_direction', 'idle'));
      const learnedRteSt = this._st('learned_battery_rte');
      const learnedRteRaw = learnedRteSt ? parseFloat(learnedRteSt.state) : NaN;
      const hasLearnedRte = Boolean(
        learnedRteSt &&
        !['unknown', 'unavailable', 'None', ''].includes(String(learnedRteSt.state)) &&
        Number.isFinite(learnedRteRaw)
      );
      const rteSamples = Number(this._attr('learned_battery_rte', 'samples_count', 0)) || 0;
      const loopTracking = Boolean(this._attr('learned_battery_rte', 'closed_loop_tracking', false));
      const learnedDcRteAttr = this._attr('learned_battery_rte', 'learned_dc_rte_pct', null);
      const learnedInvEffAttr = this._attr('learned_battery_rte', 'learned_inverter_eff_pct', null);
      const hasLearnedDcRte = learnedDcRteAttr != null && Number.isFinite(Number(learnedDcRteAttr));
      const hasLearnedInvEff = learnedInvEffAttr != null && Number.isFinite(Number(learnedInvEffAttr));
      const applyLearnedState = this._st('apply_learned_battery');
      const hasApplyLearned = Boolean(applyLearnedState && applyLearnedState.state !== 'unavailable');
      const applyLearnedOn = this._isOn('apply_learned_battery');
      const preheatSwSt = this._st('battery_preheat_enable');
      const hasBatteryPreheat = Boolean(preheatSwSt && preheatSwSt.state !== 'unavailable');
      const preheatOn = this._isOn('battery_preheat_enable');
      const preheatTargetC = this._num('battery_preheat_target_temp', 12);
      const preheatLeadMin = this._num('battery_preheat_lead_min', 60);
      const preheatActive = Boolean(this._attr('dispatcher_sensor', 'battery_preheat_active', false));
      const preheatStatusTxt = String(this._attr('dispatcher_sensor', 'battery_preheat_status', preheatOn ? 'Armed (Standby)' : 'Disabled'));

      const learnSummary = `${hasLearnedCap ? `${learnedCapRaw.toFixed(1)} kWh` : `${battCap.toFixed(0)} kWh nom`} · ${hasLearnedRte ? `${learnedRteRaw.toFixed(1)}% RTE` : 'Learning…'}${applyLearnedOn ? ' · Active' : ''}`;

      const loadSnap = this._getLoadLearningSnapshot();
      const hasSmartLoad = Boolean(this._st('smart_load_forecaster'));
      const smartLoadOn = hasSmartLoad ? this._isOn('smart_load_forecaster') : Boolean(loadSnap.smart_enabled);
      const hasLoadScale = Boolean(this._st('load_forecast_scaling'));
      const loadScalePct = this._num('load_forecast_scaling', Number(loadSnap.scaling_pct || 100));
      const hasLoadDrift = Boolean(this._st('load_drift_cap'));
      const loadDriftCapPct = this._num('load_drift_cap', Number(loadSnap.drift_cap_pct ?? 25));
      const lTherm = loadSnap.thermal || {};
      const lHeatSlope = Number(lTherm.heat_slope_avg || 0);
      const lCoolSlope = Number(lTherm.cool_slope_avg || 0);
      const lDrift = loadSnap.drift || {};
      const lDriftFac = Number(lDrift.factor || 1.0);
      const lDayBadge = loadSnap.is_holiday ? 'Holiday (Weekend)' : (loadSnap.active_day_type === 'weekend' ? 'Weekend' : 'Weekday');
      const lSlopePill = lTherm.active
        ? (lHeatSlope >= lCoolSlope ? `+${lHeatSlope.toFixed(2)} kW/°C` : `+${lCoolSlope.toFixed(2)} kW/°C cool`)
        : 'Flat';
      const p10BufLbl = loadSnap.p10_load_buffer_pct != null ? ` · P10 +${Number(loadSnap.p10_load_buffer_pct).toFixed(0)}%` : '';
      const loadSummary = `${smartLoadOn ? '' : 'Shadow · '}Wk ${Number(loadSnap.weekday_daily_kwh || 0).toFixed(1)} · We ${Number(loadSnap.weekend_daily_kwh || 0).toFixed(1)} kWh · ${lSlopePill} · ${lDriftFac.toFixed(2)}×${p10BufLbl}`;

      const wrapLearnAcc = (key, title, summary, isOpen, bodyHtml, pillCls = '') => `
        <div class="ctrl-acc ${isOpen ? 'open' : ''}">
          <button type="button" class="ctrl-acc-head" data-ctrl-sec="${key}" aria-expanded="${isOpen ? 'true' : 'false'}">
            <div class="ctrl-acc-left">
              <span class="ctrl-acc-title">${title}</span>
              <span class="ctrl-acc-summary ${pillCls}">${this._escHtml(summary)}</span>
            </div>
            <span class="ctrl-acc-chev">${isOpen ? '▴' : '▾'}</span>
          </button>
          ${isOpen ? `<div class="ctrl-acc-body">${bodyHtml}</div>` : ''}
        </div>
      `;

      const learnBody = `
        <div class="ctrl-grid-3">
          <div class="stat-tile" data-tip="Passively learned usable capacity from contiguous ≥25% SoC charge/discharge runs (rejecting ±15% outliers).">
            <div class="stat-label">LEARNED USABLE CAPACITY</div>
            <div class="stat-val ${hasLearnedCap ? 'green' : 'cyan'}">${hasLearnedCap ? `${learnedCapRaw.toFixed(2)} kWh` : 'Learning…'}</div>
            <div class="stat-sub">${capSamples} cycle${capSamples === 1 ? '' : 's'} · Nominal <strong>${battCap.toFixed(0)} kWh</strong>${segDir !== 'idle' ? ` · ${this._escHtml(segDir)}` : ''}</div>
          </div>
          <div class="stat-tile" data-tip="End-to-end round-trip efficiency (AC-in to AC-out) learned from closed-loop ≥25% SoC cycles (persisted across restarts) and decomposed into Battery DC Efficiency and Inverter AC↔DC Efficiency.">
            <div class="stat-label">LEARNED ROUND-TRIP EFF.</div>
            <div class="stat-val ${hasLearnedRte ? 'green' : 'cyan'}">${hasLearnedRte ? `${learnedRteRaw.toFixed(1)}%` : 'Learning…'}</div>
            <div class="stat-sub">${rteSamples} loop${rteSamples === 1 ? '' : 's'} · Nominal <strong>${combinedAcRtePct}%</strong>${hasLearnedDcRte ? ` · DC <strong>${Number(learnedDcRteAttr).toFixed(1)}%</strong>` : ''}${hasLearnedInvEff ? ` · Inv <strong>${Number(learnedInvEffAttr).toFixed(1)}%</strong>` : ''}${loopTracking ? ' · Loop active' : ''}</div>
          </div>
          ${hasApplyLearned ? `<div class="toggle-card ${applyLearnedOn ? 'on-green' : ''}" data-toggle="apply_learned_battery" data-tip="When enabled, GridIQ feeds learned usable capacity, round-trip efficiency, and SoC × Temperature rate curves into the 48h simulator, overnight target planner, and gentle charging.">
            <div><div class="ctrl-title">Apply Learned Battery Stats</div><div class="ctrl-sub">${applyLearnedOn ? ((hasLearnedCap || hasLearnedRte) ? 'Active in Planner & Simulator' : 'Armed (nominal until 1st cycle)') : 'Shadow Mode (Read-Only)'}</div></div>
            <div class="switch ${applyLearnedOn ? 'checked' : ''}"></div>
          </div>` : ''}
        </div>
        ${hasBatteryPreheat ? `
          <div class="ctrl-grid-3" style="margin-top:10px;">
            <div class="toggle-card ${preheatActive ? 'on-amber' : (preheatOn ? 'on-green' : '')}" data-toggle="battery_preheat_enable" data-tip="Automatically enables your inverter's native battery pack heater ahead of scheduled heavy charge/export windows when cold, with a 2-hour max runtime safety cutoff and automatic schedule restore.">
              <div><div class="ctrl-title">Battery Preheating</div><div class="ctrl-sub">${this._escHtml(preheatStatusTxt)}</div></div>
              <div class="switch ${preheatOn ? 'checked' : ''}"></div>
            </div>
            <div class="ctrl-box no-mb" data-tip="Target internal battery temperature (°C) where GridIQ stops preheating so your pack avoids cold BMS derating."><div class="slider-top"><span class="ctrl-label">Preheat Target Temp</span><span class="slider-val amber" data-fmt="temp">${preheatTargetC.toFixed(1)}°C</span></div><input type="range" min="5" max="20" step="1" value="${preheatTargetC}" data-slider="battery_preheat_target_temp" /></div>
            <div class="ctrl-box no-mb" data-tip="How many minutes before a scheduled ≥2 kW Charge, Export, or Off-Peak window GridIQ starts preheating a cold battery."><div class="slider-top"><span class="ctrl-label">Preheat Lead Time</span><span class="slider-val cyan" data-fmt="mins">${preheatLeadMin.toFixed(0)} min</span></div><input type="range" min="15" max="120" step="15" value="${preheatLeadMin}" data-slider="battery_preheat_lead_min" /></div>
          </div>
        ` : ''}
        ${this._renderBatteryLearningDrawer(true)}
      `;

      const loadBody = `
        <div class="ctrl-grid-3">
          <div class="stat-tile" data-tip="35-day recency-weighted Weekday vs. Weekend residual household load (with symmetric outlier rejection and automatic HA Workday holiday detection).">
            <div class="stat-label">WEEKDAY VS. WEEKEND</div>
            <div class="stat-val cyan">${Number(loadSnap.weekday_daily_kwh || 0).toFixed(1)} / ${Number(loadSnap.weekend_daily_kwh || 0).toFixed(1)} kWh</div>
            <div class="stat-sub">${Number(loadSnap.weekday_days || 0)} wk · ${Number(loadSnap.weekend_days || 0)} we · Today: <strong>${this._escHtml(lDayBadge)}</strong>${loadSnap.tomorrow_day_type && loadSnap.tomorrow_day_type !== loadSnap.active_day_type ? ` → ${loadSnap.tomorrow_day_type === 'weekend' ? 'We' : 'Wk'}` : ''}</div>
          </div>
          <div class="stat-tile" data-tip="Piecewise Heating (&lt;15.5°C) / Cooling (&gt;22.0°C) degree-day regression on residual household load (excludes heat pump, EV, and diverter). Auto-gates to Flat when correlation or temp span is low.">
            <div class="stat-label">RESIDUAL THERMAL SLOPE</div>
            <div class="stat-val ${lTherm.active ? 'amber' : 'green'}">${lTherm.active ? (lHeatSlope >= lCoolSlope ? `+${lHeatSlope.toFixed(2)} kW/°C` : `+${lCoolSlope.toFixed(2)} kW/°C`) : (loadSnap.heat_pump_separated ? 'Flat (HP Sep.)' : (Number(lTherm.temp_samples || 0) >= 18 ? 'Flat' : 'Learning…'))}</div>
            <div class="stat-sub">${Number(lTherm.temp_samples || 0)} temp hrs (${Number(lTherm.temp_span_c || 0).toFixed(1)}°C span) · ${lTherm.active ? (lHeatSlope >= lCoolSlope ? '&lt;15.5°C HDD' : '&gt;22.0°C CDD') : 'Zero double-count'}</div>
          </div>
          <div class="stat-tile" data-tip="Bounded same-day drift multiplier from today's completed hours (requires ≥3 hrs). Linearly decays back to 1.00× over the next 8 hours without altering tomorrow.">
            <div class="stat-label">LIVE INTRADAY DRIFT</div>
            <div class="stat-val ${lDrift.active ? (lDriftFac > 1 ? 'amber' : 'cyan') : 'green'}">${lDriftFac.toFixed(2)}×</div>
            <div class="stat-sub">${lDrift.active ? `${Number(lDrift.completed_hours || 0)}h obs · decays over 8h` : (loadDriftCapPct <= 0 ? 'Drift disabled (0%)' : `${Number(lDrift.completed_hours || 0)}h obs · Neutral`)}</div>
          </div>
        </div>
        <div class="sliders-grid-3" style="margin-top:10px;">
          ${hasSmartLoad ? `<div class="toggle-card ${smartLoadOn ? 'on-green' : ''}" data-toggle="smart_load_forecaster" data-tip="Feeds the Weekday/Weekend + Thermal HDD/CDD + Live Drift model into the 48h Plan simulator, overnight planner, and dynamic reserve floor. Switch OFF for legacy flat rolling average.">
            <div><div class="ctrl-title">Smart Load Forecaster</div><div class="ctrl-sub">${smartLoadOn ? 'Active in DP &amp; Runway Floor' : 'Shadow Mode (Legacy Flat)'}</div></div>
            <div class="switch ${smartLoadOn ? 'checked' : ''}"></div>
          </div>` : ''}
          ${hasLoadScale ? `<div class="ctrl-box" data-tip="Global multiplier on household residual load forecast (e.g. 110% for extra winter buffer, or 85% while away) without altering learned history."><div class="slider-top"><span class="ctrl-label">Load Forecast Scaling</span><span class="slider-val cyan" data-fmt="pct">${loadScalePct.toFixed(0)}%</span></div><input type="range" min="80" max="130" step="5" value="${loadScalePct}" data-slider="load_forecast_scaling" /></div>` : ''}
          ${hasLoadDrift ? `<div class="ctrl-box" data-tip="Maximum ±% adjustment allowed for live same-day occupancy drift (guests, holidays, working from home). Set to 0% to disable intraday drift."><div class="slider-top"><span class="ctrl-label">Live Load Drift Cap</span><span class="slider-val amber" data-fmt="driftcap">${loadDriftCapPct > 0 ? `±${loadDriftCapPct.toFixed(0)}%` : 'Off'}</span></div><input type="range" min="0" max="40" step="5" value="${loadDriftCapPct}" data-slider="load_drift_cap" /></div>` : ''}
        </div>
        ${this._renderLoadLearningVisual(loadSnap)}
      `;

      let skyAccHtml = '';
      if (this._isSolcastEnabled()) {
        const snap = this._getSolarDampingSnapshot();
        const sky = (snap && snap.sky_map) || {};
        const obsCells = Number(sky.observed_cells || 0);
        const totCells = Number(sky.total_cells || 84);
        const factors = snap.factors || new Array(24).fill(1.0);
        const avgF = factors.reduce((a, b) => a + Number(b || 1), 0) / Math.max(1, factors.length);
        const skySum = `${obsCells}/${totCells} sky cells · avg ${avgF.toFixed(2)}×`;
        skyAccHtml = wrapLearnAcc(
          'solar_sky',
          'Solar Shading &amp; 3D Sky Map',
          skySum,
          Boolean(cs.solar_sky),
          this._renderSolarDampingCard(),
          obsCells > 0 ? 'ok' : ''
        );
      }

      let stringDoctorAccHtml = '';
      const pvDocInfo = this._getPvStringsLive();
      if (pvDocInfo.count > 0) {
        const ds = pvDocInfo.doctorSummary || {};
        const nFault = Number(ds.fault_count || 0);
        const nHealthy = Number(ds.healthy_count || 0);
        const nLearn = Number(ds.learning_count || 0);
        const sdSum = nFault > 0
          ? `⚠ ${nFault} Fault${nFault > 1 ? 's' : ''} · ${pvDocInfo.count} strings`
          : (nLearn === pvDocInfo.count
              ? `Learning (${pvDocInfo.count} strings)`
              : `${nHealthy}/${pvDocInfo.count} Healthy${ds.guard_reason ? ` · ${ds.guard_reason}` : ''}`);
        const sdPill = nFault > 0 ? 'warn' : (nHealthy > 0 ? 'ok' : '');
        const guardBanner = ds.guard_reason
          ? `<div class="ctrl-sub" style="margin-bottom:8px;padding:6px 9px;border-radius:8px;background:rgba(245,158,11,0.12);border:1px solid rgba(245,158,11,0.28);">Checks paused: <strong>${this._escHtml(ds.guard_reason)}</strong> — learned baselines remain protected.</div>`
          : '';
        const cardsHtml = pvDocInfo.strings.map((r) => {
          const doc = r.doctor || { status: 'learning', badge: 'Learning (0/3d)', learned_days: 0, observed_cells: 0, total_cells: 48, az_ratio_profile: [], detail: 'Collecting baselines.' };
          const azProf = Array.isArray(doc.az_ratio_profile) ? doc.az_ratio_profile : [];
          const azMax = Math.max(1.2, ...azProf.map((v) => (v == null ? 0 : Number(v))));
          const azBars = (azProf.length ? azProf : new Array(12).fill(null)).map((v, i) => {
            if (v == null) return `<span class="pvs-az-bar empty" title="Azimuth bin ${i + 1}: awaiting data"></span>`;
            const hPct = Math.max(12, Math.min(100, (Number(v) / azMax) * 100));
            return `<span class="pvs-az-bar" style="height:${hPct.toFixed(0)}%" title="Ratio vs siblings: ${Number(v).toFixed(2)}×"></span>`;
          }).join('');
          return `
            <div style="padding:8px 10px;border-radius:10px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);margin-bottom:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                <div><strong style="font-size:12px;">${this._escHtml(r.name)}</strong><span class="pvs-doc-pill ${this._escHtml(doc.status || 'learning')}">${this._escHtml(doc.badge || '')}</span></div>
                <span class="pvs-meta">${Number(doc.learned_days || 0)}d learned · ${Number(doc.observed_cells || 0)}/${Number(doc.total_cells || 48)} sky cells</span>
              </div>
              <div class="pvs-meta" style="margin-top:4px;">${this._escHtml(doc.detail || '')}</div>
              ${pvDocInfo.count >= 2 ? `<div class="pvs-az-strip" aria-label="Azimuth sibling ratio profile">${azBars}</div><div style="display:flex;justify-content:space-between;font-size:9px;color:rgba(255,255,255,0.42);margin-top:2px;"><span>60° E</span><span>180° S (Sibling Ratio)</span><span>300° W</span></div>` : ''}
            </div>
          `;
        }).join('');
        const selId = this._pvsDocSelected || 'summary';
        const selRow = selId !== 'summary'
          ? (pvDocInfo.strings.find((sr) => String(sr.id) === String(selId) || String(sr.powerEntity) === String(selId)) || null)
          : null;
        const activeSel = selRow ? String(selRow.id) : 'summary';
        const switcherHtml = `
          <div class="pvs-pills" style="margin-bottom:8px;">
            <button type="button" class="pvs-pill ${activeSel === 'summary' ? 'active' : ''}" data-pvs-doc-sel="summary">All Strings</button>
            ${pvDocInfo.strings.map((sr) => {
              const sDoc = sr.doctor || {};
              const fltMark = sDoc.status === 'fault' ? '⚠ ' : '';
              return `<button type="button" class="pvs-pill ${activeSel === String(sr.id) ? 'active' : ''}" data-pvs-doc-sel="${this._escHtml(sr.id)}">${fltMark}${this._escHtml(sr.name)}</button>`;
            }).join('')}
            ${selRow ? '<button type="button" class="pvs-pill" data-pvs-sky-reset title="Reset 3D camera">↺</button>' : ''}
          </div>
        `;
        let sdInnerHtml = cardsHtml;
        if (selRow) {
          const sDoc = selRow.doctor || { status: 'learning', badge: 'Learning (0/3d)', learned_days: 0, observed_cells: 0, total_cells: 48, az_ratio_profile: [], detail: 'Collecting baselines.' };
          const azProf = Array.isArray(sDoc.az_ratio_profile) ? sDoc.az_ratio_profile : [];
          const azMax = Math.max(1.2, ...azProf.map((v) => (v == null ? 0 : Number(v))));
          const azBars = (azProf.length ? azProf : new Array(12).fill(null)).map((v, i) => {
            if (v == null) return `<span class="pvs-az-bar empty" title="Azimuth bin ${i + 1}: awaiting data"></span>`;
            const hPct = Math.max(12, Math.min(100, (Number(v) / azMax) * 100));
            return `<span class="pvs-az-bar" style="height:${hPct.toFixed(0)}%" title="Ratio vs siblings: ${Number(v).toFixed(2)}×"></span>`;
          }).join('');
          sdInnerHtml = `
            <div style="padding:8px 10px;border-radius:10px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);margin-bottom:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
                <div><strong style="font-size:12.5px;">${this._escHtml(selRow.name)}</strong><span class="pvs-doc-pill ${this._escHtml(sDoc.status || 'learning')}">${this._escHtml(sDoc.badge || '')}</span></div>
                <span class="pvs-meta">${Number(sDoc.learned_days || 0)}d learned · ${Number(sDoc.observed_cells || 0)}/${Number(sDoc.total_cells || 48)} sky cells</span>
              </div>
              ${this._buildPerStringSky3DSvg(selRow)}
              <div class="pvs-meta" style="margin-top:6px;">${this._escHtml(sDoc.detail || '')}</div>
              ${pvDocInfo.count >= 2 ? `<div class="pvs-az-strip" aria-label="Azimuth sibling ratio profile">${azBars}</div><div style="display:flex;justify-content:space-between;font-size:9px;color:rgba(255,255,255,0.42);margin-top:2px;"><span>60° E</span><span>180° S (Sibling Ratio)</span><span>300° W</span></div>` : ''}
            </div>
          `;
        }
        const sdBody = `
          ${guardBanner}
          ${switcherHtml}
          ${sdInnerHtml}
          <div style="display:flex;justify-content:flex-end;margin-top:4px;">
            <button type="button" class="pvs-pill" data-pvs-doc-reset>Reset String Learning</button>
          </div>
        `;
        stringDoctorAccHtml = wrapLearnAcc(
          'string_doctor',
          'String Doctor (Per-String Solar)',
          sdSum,
          Boolean(cs.string_doctor),
          sdBody,
          sdPill
        );
      }

      const defMeta = (this._wsMeta && this._wsMeta.deferrable_appliances) || null;
      const defApps = (defMeta && Array.isArray(defMeta.appliances)) ? defMeta.appliances : [];
      let defAccHtml = '';
      if (defApps.length > 0) {
        const learnedCnt = defApps.filter((a) => a.profile && Number(a.profile.learned_cycles || 0) > 0).length;
        const queuedCnt = defApps.filter((a) => a.scheduled).length;
        const defSum = `${defApps.length} configured · ${queuedCnt} scheduled · ${learnedCnt} learned (15m)`;
        const defBody = defApps.map((a) => {
          const p = a.profile || {};
          const activeSteps = Array.isArray(p.active_steps_15m) ? p.active_steps_15m : [];
          const presetSteps = Array.isArray(p.preset_steps_15m) ? p.preset_steps_15m : [];
          const maxKwh = Math.max(0.15, ...activeSteps, ...presetSteps);
          const srcLbl = p.active_source === 'learned'
            ? `Learned (${p.learned_cycles} cycle${p.learned_cycles === 1 ? '' : 's'})`
            : (p.active_source === 'custom' ? 'Custom Edited' : 'Built-In Preset');
          const winTxt = a.window_label || ((a.earliest_start === a.latest_finish || (a.earliest_start === '00:00' && a.latest_finish === '23:59')) ? 'Anytime (24h)' : `${a.earliest_start}–${a.latest_finish}`);
          const srcCls = p.active_source === 'learned' ? 'learned' : (p.active_source === 'custom' ? 'custom' : '');
          const barsHtml = activeSteps.map((val, idx) => {
            const pctH = Math.max(4, Math.min(100, Math.round((val / maxKwh) * 100)));
            const preV = presetSteps[idx] != null ? Number(presetSteps[idx]) : 0;
            const preH = Math.max(0, Math.min(100, Math.round((preV / maxKwh) * 100)));
            const kwVal = (Number(val) * 4).toFixed(2);
            const mins = idx * 15;
            const mLbl = mins % 60 === 0 ? `${mins / 60}h` : `${mins}m`;
            const fillColor = p.active_source === 'learned' ? 'var(--giq-green-txt)' : (p.active_source === 'custom' ? 'var(--giq-amber-txt)' : 'var(--giq-cyan-txt)');
            return `<div class="def-bar-col" title="${mins}m–${mins + 15}m: ${kwVal} kW (${Number(val).toFixed(2)} kWh)">
              <div class="def-bar-track">
                ${preH > 0 ? `<div class="def-bar-preset" style="height:${preH}%;"></div>` : ''}
                <div class="def-bar-fill" style="height:${pctH}%;background:${fillColor};"></div>
              </div>
              <input class="def-bar-inp" type="number" step="0.05" min="0" max="4" value="${Number(val).toFixed(2)}" data-def-bar-slot="${this._escHtml(a.slot_id)}" data-def-bar-idx="${idx}" />
              <span class="def-bar-lbl">${mLbl}</span>
            </div>`;
          }).join('');
          const liveProgL = (a.programme_entity && this._hass && this._hass.states) ? this._hass.states[a.programme_entity] : null;
          const curProgL = a.selected_programme || (liveProgL && !['unknown', 'unavailable', 'none', ''].includes(String(liveProgL.state || '').toLowerCase()) ? String(liveProgL.state) : '');
          const rawProgOptsL = (liveProgL && liveProgL.attributes && Array.isArray(liveProgL.attributes.options) && liveProgL.attributes.options.length)
            ? liveProgL.attributes.options
            : (Array.isArray(a.programme_options) ? a.programme_options : []);
          const progOptsL = Array.from(new Set(rawProgOptsL.map((o) => String(o == null ? '' : o).trim()).filter((s) => s && (s.toLowerCase() !== 'program 0 (0)' || s === String(curProgL)))));
          const progAttr = curProgL ? ` data-def-prog="${this._escHtml(curProgL)}"` : '';
          const progSelL = progOptsL.length
            ? `<select class="def-select" title="Switch programme 15-min curve" data-def-prog-slot="${this._escHtml(a.slot_id)}">${progOptsL.map((opt) => `<option value="${this._escHtml(opt)}" ${String(opt) === String(curProgL) ? 'selected' : ''}>${this._escHtml(opt)}</option>`).join('')}</select>`
            : '';
          return `<div class="def-card">
            <div class="def-head">
              <div class="def-title-row">
                <span class="def-title">${this._escHtml(a.name)}</span>
                <span class="def-badge ${srcCls}">${this._escHtml(srcLbl)}</span>
                <span class="def-badge">${Number(p.total_kwh || 0).toFixed(2)} kWh · ${(Number(p.duration_min || 0) / 60).toFixed(2)}h</span>
              </div>
              <div class="def-actions">
                ${progSelL}
                <select class="def-select" data-def-mode-slot="${this._escHtml(a.slot_id)}"${progAttr}>
                  <option value="auto" ${p.profile_mode === 'auto' ? 'selected' : ''}>Auto (Learned)</option>
                  <option value="preset" ${p.profile_mode === 'preset' ? 'selected' : ''}>Preset</option>
                  <option value="custom" ${p.profile_mode === 'custom' ? 'selected' : ''}>Custom</option>
                </select>
                ${a.running
                  ? `<span class="def-badge running">Running</span>`
                  : (a.queued
                    ? `<button type="button" class="def-btn cancel" data-def-cancel="${this._escHtml(a.slot_id)}">Cancel</button>`
                    : (a.recurring || a.ready_state === true
                      ? `<span class="def-badge learned">Auto-Scheduled</span>`
                      : `<button type="button" class="def-btn primary" data-def-queue="${this._escHtml(a.slot_id)}">Queue (${this._escHtml(a.best_start_label || '—')})</button>`))}
                <button type="button" class="def-btn" data-def-save-bars="${this._escHtml(a.slot_id)}"${progAttr}>Save</button>
                ${Number(p.learned_cycles || 0) > 0 ? `<button type="button" class="def-btn" data-def-reset="${this._escHtml(a.slot_id)}"${progAttr}>Reset</button>` : ''}
              </div>
            </div>
            <div class="def-meta">
              <span>${this._escHtml(winTxt)}</span>
              <span>·</span>
              <strong>${this._escHtml(a.status)}</strong>
              ${a.event_tag ? `<span class="def-badge event">⚡ ${this._escHtml(a.event_tag)}</span>` : ''}
              <span>· Est. ${Number(a.est_cost_p || 0).toFixed(0)}p${Number(a.savings_p || 0) > 0 ? ` (saves ~${Number(a.savings_p).toFixed(0)}p vs now)` : ''}</span>
              <span>· Dashed = preset · Edit 15m kWh below</span>
            </div>
            <div class="def-bar-grid" data-def-bars-wrap="${this._escHtml(a.slot_id)}">${barsHtml}</div>
          </div>`;
        }).join('');
        defAccHtml = wrapLearnAcc(
          'appliances',
          'Scheduled Appliance Profiles (15-Min)',
          defSum,
          Boolean(cs.appliances),
          defBody,
          queuedCnt > 0 ? 'ok' : ''
        );
      }

      return [
        wrapLearnAcc('learning', 'Battery Health &amp; Learning', learnSummary, Boolean(cs.learning), learnBody, applyLearnedOn ? 'ok' : ''),
        wrapLearnAcc('load', 'Household Load Learning', loadSummary, Boolean(cs.load), loadBody, smartLoadOn ? 'ok' : ''),
        defAccHtml,
        skyAccHtml,
        stringDoctorAccHtml,
      ].join('');
    }

    _ensureShell(forceShell = false) {
      const title = this._config.title || 'GridIQ';
      const solcastEnabled = this._isSolcastEnabled();
      const hasPvStrings = this._getPvStringsLive().count > 0;
      const showSolarTab = solcastEnabled || hasPvStrings;
      const offGridEnabled = this._getOffGridMeta().enabled;
      if (!showSolarTab && this._activeTab === 'solar') this._activeTab = 'live';
      if (this._activeTab === 'rates') this._activeTab = 'agenda';

      const nextKey = `${title}|${showSolarTab ? 1 : 0}|${offGridEnabled ? 1 : 0}|${this._kioskMode ? 1 : 0}|${this._kioskMulti ? 1 : 0}`;
      if (forceShell || this._shellKey !== nextKey || !this.shadowRoot.querySelector('.card-body')) {
        this._shellKey = nextKey;
        this.shadowRoot.innerHTML = `
          <style>${this._sharedStyles()}${this._demandTileStyles()}${this._visualHomeStyles()}</style>
          <div class="card${this._kioskMode ? ' gvis-kiosk' : ''}${this._kioskMulti ? ' gvis-kiosk-multi' : ''}">
            <div class="header">
              <div class="brand"><div class="brand-badge">EN</div><span>${this._escHtml(title)}</span></div>
              <div class="gvis-header-right">
                <div class="tabs">
                  <button class="tab-btn" data-tab="live">Live</button>
                  ${(this._config && this._config.hide_agenda) ? '' : '<button class="tab-btn" data-tab="agenda">Agenda</button>'}
                  ${showSolarTab ? '<button class="tab-btn" data-tab="solar">Solar</button>' : ''}
                  ${(this._config && this._config.monitor_only) ? '' : '<button class="tab-btn" data-tab="learning">Learning</button>'}
                  ${(this._config && (this._config.hide_controls || this._config.monitor_only)) ? '' : '<button class="tab-btn" data-tab="controls">Settings</button>'}
                </div>
              </div>
            </div>
            <div class="gvis-live-ctrls" data-live-ctrls-bar>
              <span class="gvis-live-pill" data-live-status-pill style="display:none;"><span class="gvis-live-pill-dot"></span><span class="gvis-live-pill-txt" data-live-status-txt></span></span>
              <div class="gvis-live-ctrls-right">
                <button type="button" class="gvis-layout-btn" data-vis-layout-cycle title="Switch Visual layout (Auto / Boxed / On-Hardware)">⊞ Auto</button>
                <div class="gvis-view-switch" data-live-view-wrap>
                  <button type="button" class="gvis-vs-btn" data-live-view="visual">Visual</button>
                  <button type="button" class="gvis-vs-btn" data-live-view="classic">Classic</button>
                </div>
              </div>
            </div>
            <div class="card-body"></div>
          </div>
        `;
        this._bindShellPointerGuard();
        if (this._cardResizeObserver) {
          try { this._cardResizeObserver.disconnect(); } catch (_) {}
          this._cardResizeObserver = null;
        }
        const cardEl = this.shadowRoot.querySelector('.card');
        if (cardEl && typeof ResizeObserver !== 'undefined') {
          const updateWidthMode = (w) => {
            if (!w || w <= 0) return;
            const prevAutoBoxed = this._cardWidthPx >= 640;
            this._cardWidthPx = w;
            const next = this._kioskMulti ? (w >= 430 ? 'col' : 'mob') : (w >= 860 ? 'wide' : (w >= 430 ? 'col' : 'mob'));
            const autoBoxedChanged = !this._kioskMulti && next === 'col' && (w >= 640) !== prevAutoBoxed;
            if (next !== this._cardWidthMode || autoBoxedChanged) {
              this._cardWidthMode = next;
              this._syncVisualResponsiveClasses();
            } else {
              this._scheduleVisualViewportFit();
            }
          };
          updateWidthMode(cardEl.getBoundingClientRect().width);
          this._cardResizeObserver = new ResizeObserver((entries) => {
            const rect = entries && entries[0] && entries[0].contentRect;
            if (rect) updateWidthMode(rect.width);
          });
          this._cardResizeObserver.observe(cardEl);
        }
        this.shadowRoot.querySelectorAll('[data-tab]').forEach((btn) => {
          btn.addEventListener('click', () => {
            if (this._activeTab === btn.dataset.tab) return;
            this._activeTab = btn.dataset.tab;
            this._lastWatchedSig = '';
            this._lastLiveFastSig = '';
            if (this._activeTab === 'agenda') {
              this._fetchTariffPlans();
            }
            if (this._activeTab === 'learning') {
              this._fetchBatteryLearning(false);
              this._fetchLoadLearning(false);
              if (this._isSolcastEnabled()) this._fetchSolarDamping(false);
            }
            if (this._activeTab === 'controls') {
              this._fetchAdapterEvents(false, null, 'dispatcher_sensor');
            }
            this._render();
          });
        });
        this.shadowRoot.querySelectorAll('[data-live-view]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const nextView = btn.dataset.liveView === 'classic' ? 'classic' : 'visual';
            if (this._liveView === nextView) return;
            this._liveView = nextView;
            this._writeStoragePref('gridiq_live_view_mode', nextView);
            this._lastWatchedSig = '';
            this._lastLiveFastSig = '';
            this._render();
          });
        });
        const layoutBtn = this.shadowRoot.querySelector('[data-vis-layout-cycle]');
        if (layoutBtn) {
          layoutBtn.addEventListener('click', () => {
            const order = ['auto', 'boxed', 'onhw'];
            const next = order[(order.indexOf(this._visualLayout) + 1) % order.length];
            this._visualLayout = next;
            this._writeStoragePref('gridiq_visual_layout', next);
            this._syncVisualResponsiveClasses();
          });
        }
      }

      this.shadowRoot.querySelectorAll('[data-tab]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.tab === this._activeTab);
      });
      this._syncVisualResponsiveClasses();
    }

    _render(forceShell = false) {
      if (!this.shadowRoot) return;
      this._ensureShell(forceShell);

      const bodyEl = this.shadowRoot.querySelector('.card-body');
      if (!bodyEl) return;

      let bodyHtml = '';
      if (this._activeTab === 'live') bodyHtml = this._renderLiveTab();
      else if (this._activeTab === 'agenda') bodyHtml = this._renderAgendaTab();
      else if (this._activeTab === 'solar') bodyHtml = this._renderSolarTab();
      else if (this._activeTab === 'learning') bodyHtml = this._renderLearningTab();
      else bodyHtml = this._renderControlsTab();

      bodyEl.innerHTML = `${this._renderAdapterWarningBanner(null)}${bodyHtml}${this._renderFlexibilityModal()}`;

      if (this._activeTab === 'live') {
        if (this._liveView === 'visual') {
          this._syncVisualResponsiveClasses();
        } else if (this._pendingShimmerRates) {
          this._syncSpinnerRate(bodyEl.querySelector('[data-live="solar-spinner"]'), this._pendingShimmerRates.solar);
          this._syncSpinnerRate(bodyEl.querySelector('[data-live="demand-spinner"]'), this._pendingShimmerRates.demand);
        }
      }

      this._bindBodyEvents(bodyEl);
    }

    _bindBodyEvents(bodyEl) {
      bodyEl.querySelectorAll('[data-outage-dismiss]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._handleGridOutageAction('dismiss_banner', btn.dataset.outageDismiss || '');
      }));
      bodyEl.querySelectorAll('[data-open-outage-log]').forEach((el) => el.addEventListener('click', () => {
        if (this._kioskMode) return;
        this._activeTab = 'controls';
        if (this._ctrlSections) this._ctrlSections.system = true;
        this._adapterLogOpen = true;
        this._adapterLogWindow = '90d';
        this._fetchAdapterEvents(true, null);
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-nav]').forEach((el) => el.addEventListener('click', () => {
        if (this._kioskMode) return;
        this._pendingGridMode = null;
        this._pendingEssMode = null;
        const target = el.dataset.nav;
        if (target === 'rates') {
          this._activeTab = 'agenda';
          if (this._ratesSections) this._ratesSections.curve = true;
        } else if (target === 'savings') {
          this._activeTab = 'agenda';
          if (this._ratesSections) this._ratesSections.ledger = true;
          this._fetchSavingsLedger(false);
        } else {
          this._activeTab = target;
        }
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        if (this._activeTab === 'agenda') {
          this._fetchTariffPlans();
        } else if (this._activeTab === 'learning') {
          this._fetchBatteryLearning(false);
          this._fetchLoadLearning(false);
          if (this._isSolcastEnabled()) this._fetchSolarDamping(false);
        }
        this._render();
      }));
      bodyEl.querySelectorAll('[data-action="resume-auto"]').forEach((el) => el.addEventListener('click', () => {
        if (this._kioskMode) return;
        if (this._st('ess_mode')) this._setSelect('ess_mode', 'Auto');
        const dispSt = this._st('dispatcher_enable');
        if (dispSt && String(dispSt.state).toLowerCase() === 'off') {
          this._toggleEntity('dispatcher_enable');
        }
      }));
      bodyEl.querySelectorAll('[data-ess-mode]').forEach((btn) => btn.addEventListener('click', () => {
        const mode = btn.dataset.essMode;
        const curMode = this._getActiveEssMode();
        if (!mode || mode === curMode) {
          this._pendingEssMode = null;
        } else {
          this._pendingEssMode = mode;
        }
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ess-mode-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const mode = this._pendingEssMode;
        this._pendingEssMode = null;
        if (mode) {
          if (this._st('ess_mode')) {
            this._setSelect('ess_mode', mode);
            const dispSt = this._st('dispatcher_enable');
            if (dispSt && mode === 'Auto' && String(dispSt.state).toLowerCase() === 'off') {
              this._toggleEntity('dispatcher_enable');
            }
          } else if (mode === 'Stop' && this._isOn('dispatcher_enable')) {
            this._toggleEntity('dispatcher_enable');
          } else if (mode === 'Auto' && !this._isOn('dispatcher_enable')) {
            this._toggleEntity('dispatcher_enable');
          }
        }
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ess-mode-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._pendingEssMode = null;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-action="toggle-pace-drawer"]').forEach((btn) => btn.addEventListener('click', () => {
        this._paceDrawerOpen = !this._paceDrawerOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-action="toggle-flex-drawer"]').forEach((btn) => btn.addEventListener('click', () => {
        const flex = this._getFlexibilitySnapshot();
        const curOpen = this._flexDrawerOpen !== null ? Boolean(this._flexDrawerOpen) : (Array.isArray(flex.events) && flex.events.length > 0);
        this._flexDrawerOpen = !curOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-flex-refresh]').forEach((btn) => btn.addEventListener('click', () => {
        this._fetchFlexibility(true);
      }));
      bodyEl.querySelectorAll('[data-flex-test-notify]').forEach((btn) => btn.addEventListener('click', () => {
        this._handleFlexTestNotify();
      }));
      bodyEl.querySelectorAll('[data-flex-shrink]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._setFlexBannerShrunk(btn.dataset.flexShrink || '');
      }));
      bodyEl.querySelectorAll('[data-flex-expand]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._setFlexBannerShrunk('');
      }));
      bodyEl.querySelectorAll('[data-flex-modal-close]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._flexModalOpen = false;
        this._flexPendingLeaveId = '';
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-flex-modal-backdrop]').forEach((bd) => bd.addEventListener('click', (e) => {
        if (e.target !== bd) return;
        this._flexModalOpen = false;
        this._flexPendingLeaveId = '';
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-open-flex-panel]').forEach((el) => el.addEventListener('click', (e) => {
        e.stopPropagation();
        this._fetchFlexibility(false);
        if (this._kioskMode) {
          this._flexModalOpen = true;
          this._flexPendingLeaveId = '';
          this._lastWatchedSig = '';
          this._lastLiveFastSig = '';
          this._render();
          return;
        }
        this._activeTab = 'agenda';
        this._flexDrawerOpen = true;
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._fetchTariffPlans();
        this._render();
        requestAnimationFrame(() => {
          const target = this.shadowRoot && this.shadowRoot.querySelector('.flex-drawer');
          if (target && typeof target.scrollIntoView === 'function') {
            target.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
        });
      }));
      bodyEl.querySelectorAll('[data-flex-join]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._joinFlexibilityEvent(btn.dataset.flexJoin, false);
      }));
      bodyEl.querySelectorAll('[data-flex-restore]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._joinFlexibilityEvent(btn.dataset.flexRestore, true);
      }));
      bodyEl.querySelectorAll('[data-flex-leave-ask]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._flexPendingLeaveId = btn.dataset.flexLeaveAsk || '';
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-flex-leave-cancel]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._flexPendingLeaveId = '';
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-flex-leave-confirm]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._leaveFlexibilityEvent(btn.dataset.flexLeaveConfirm);
      }));
      bodyEl.querySelectorAll('[data-ctrl-sec]').forEach((btn) => btn.addEventListener('click', () => {
        const k = btn.dataset.ctrlSec;
        this._ctrlSections[k] = !this._ctrlSections[k];
        if (k === 'learning' && this._ctrlSections[k]) this._fetchBatteryLearning(true);
        if (k === 'load' && this._ctrlSections[k]) this._fetchLoadLearning(true);
        if (k === 'solar_sky' && this._ctrlSections[k]) this._fetchSolarDamping(true);
        if (k === 'flexibility' && this._ctrlSections[k]) this._fetchFlexibility(false);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-horizon]').forEach((btn) => btn.addEventListener('click', () => {
        this._agendaHorizon = btn.dataset.horizon;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pairing-id]').forEach((btn) => btn.addEventListener('click', () => {
        this._selectedPairingId = btn.dataset.pairingId;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-rates-pairing]').forEach((sel) => sel.addEventListener('change', (e) => {
        this._selectedPairingId = e.target.value;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-agenda-row]').forEach((tr) => tr.addEventListener('click', () => {
        const k = tr.dataset.agendaRow;
        this._agendaSelectedIdx = this._agendaSelectedIdx === k ? '' : k;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-rates-mode]').forEach((btn) => btn.addEventListener('click', () => { this._ratesMode = btn.dataset.ratesMode; this._lastWatchedSig = ''; this._render(); }));
      bodyEl.querySelectorAll('[data-rates-horizon]').forEach((btn) => btn.addEventListener('click', () => { this._ratesHorizon = btn.dataset.ratesHorizon; this._lastWatchedSig = ''; this._render(); }));
      bodyEl.querySelectorAll('[data-rates-filter]').forEach((btn) => btn.addEventListener('click', () => { this._ratesFilter = btn.dataset.ratesFilter; this._lastWatchedSig = ''; this._render(); }));
      bodyEl.querySelectorAll('[data-grid-mode]').forEach((btn) => btn.addEventListener('click', () => {
        const nextMode = btn.dataset.gridMode;
        const curMode = this._str('inverter_grid_mode', '3 - On');
        if (!nextMode || nextMode === curMode) {
          this._pendingGridMode = null;
        } else {
          this._pendingGridMode = nextMode;
        }
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-grid-mode-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const target = this._pendingGridMode;
        this._pendingGridMode = null;
        if (target) this._setSelect('inverter_grid_mode', target);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-grid-mode-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._pendingGridMode = null;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-bl-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._battLearnOpen = !this._battLearnOpen;
        if (this._battLearnOpen) this._fetchBatteryLearning(true);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-bl-tab]').forEach((btn) => btn.addEventListener('click', () => {
        this._battLearnTab = btn.dataset.blTab;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-curve-dir]').forEach((btn) => btn.addEventListener('click', () => {
        this._curveDir = btn.dataset.curveDir;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-curve-view]').forEach((btn) => btn.addEventListener('click', () => {
        this._curveView = btn.dataset.curveView;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-surf-reset]').forEach((btn) => btn.addEventListener('click', () => {
        this._surfYaw = -0.62;
        this._surfPitch = 0.52;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-bl-refresh]').forEach((btn) => btn.addEventListener('click', () => {
        this._fetchBatteryLearning(true);
      }));
      bodyEl.querySelectorAll('[data-surf-drag]').forEach((el) => {
        let dragging = false;
        let lastX = 0;
        let lastY = 0;
        let rafPending = false;
        const redrawSurfaceInPlace = () => {
          rafPending = false;
          const svgEl = el.querySelector('.surf-svg');
          if (!svgEl) return;
          const snap = this._getBatteryLearningSnapshot();
          const curves = (snap && snap.curves) || {};
          svgEl.innerHTML = this._buildBatteryRateSurfaceSvg(curves, true);
        };
        el.addEventListener('pointerdown', (e) => {
          dragging = true;
          this._isPointerDown = true;
          lastX = e.clientX;
          lastY = e.clientY;
          e.preventDefault();
          if (el.setPointerCapture) {
            try { el.setPointerCapture(e.pointerId); } catch (_) {}
          }
        });
        el.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          const dx = e.clientX - lastX;
          const dy = e.clientY - lastY;
          lastX = e.clientX;
          lastY = e.clientY;
          this._surfYaw += dx * 0.012;
          this._surfPitch = Math.max(0.15, Math.min(1.25, this._surfPitch + dy * 0.01));
          if (!rafPending) {
            rafPending = true;
            requestAnimationFrame(redrawSurfaceInPlace);
          }
        });
        const stopDrag = (e) => {
          if (!dragging) return;
          dragging = false;
          this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) {
            try { el.releasePointerCapture(e.pointerId); } catch (_) {}
          }
        };
        el.addEventListener('pointerup', stopDrag);
        el.addEventListener('pointercancel', stopDrag);
      });


      bodyEl.querySelectorAll('[data-def-open-learning]').forEach((btn) => btn.addEventListener('click', () => {
        this._ctrlSections = Object.assign({}, this._ctrlSections || {}, { appliances: true });
        this._activeTab = 'learning';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-def-queue]').forEach((btn) => btn.addEventListener('click', async () => {
        const sid = btn.dataset.defQueue || '';
        if (!sid || !this._hass) return;
        try {
          const payload = { type: 'gridiq/queue_deferrable_appliance', slot_id: sid };
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-def-cancel]').forEach((btn) => btn.addEventListener('click', async () => {
        const sid = btn.dataset.defCancel || '';
        if (!sid || !this._hass) return;
        try {
          const payload = { type: 'gridiq/cancel_deferrable_appliance', slot_id: sid };
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-def-prog-slot]').forEach((sel) => sel.addEventListener('change', async () => {
        const sid = sel.dataset.defProgSlot || '';
        if (!sid || !this._hass) return;
        try {
          const payload = { type: 'gridiq/set_deferrable_programme', slot_id: sid, option: sel.value };
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-def-mode-slot]').forEach((sel) => sel.addEventListener('change', async () => {
        const sid = sel.dataset.defModeSlot || '';
        if (!sid || !this._hass) return;
        try {
          const payload = { type: 'gridiq/save_deferrable_profile', slot_id: sid, profile_mode: sel.value };
          if (sel.dataset.defProg) payload.programme = sel.dataset.defProg;
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-def-save-bars]').forEach((btn) => btn.addEventListener('click', async () => {
        const sid = btn.dataset.defSaveBars || '';
        if (!sid || !this._hass) return;
        const inputs = bodyEl.querySelectorAll(`[data-def-bar-slot="${sid}"]`);
        const vals = Array.from(inputs).map((inp) => Math.max(0, Number(inp.value) || 0));
        if (!vals.length) return;
        try {
          const payload = { type: 'gridiq/save_deferrable_profile', slot_id: sid, profile_mode: 'custom', custom_steps_15m: vals };
          if (btn.dataset.defProg) payload.programme = btn.dataset.defProg;
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-def-reset]').forEach((btn) => btn.addEventListener('click', async () => {
        const sid = btn.dataset.defReset || '';
        if (!sid || !this._hass) return;
        try {
          const payload = { type: 'gridiq/reset_deferrable_profile', slot_id: sid };
          if (btn.dataset.defProg) payload.programme = btn.dataset.defProg;
          if (this._wsMeta && this._wsMeta.entry_id) payload.entry_id = this._wsMeta.entry_id;
          const res = await this._hass.callWS(payload);
          if (res && res.payload && this._wsMeta) this._wsMeta.deferrable_appliances = res.payload;
          this._render();
        } catch (_) {}
      }));
      bodyEl.querySelectorAll('[data-load-day]').forEach((btn) => btn.addEventListener('click', () => {
        this._loadDayView = btn.dataset.loadDay;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-load-dow]').forEach((btn) => btn.addEventListener('click', () => {
        this._loadDowSel = btn.dataset.loadDow || 'all';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-load-excl-date]').forEach((btn) => btn.addEventListener('click', () => {
        const dt = btn.getAttribute('data-load-excl-date') || '';
        const isEx = btn.getAttribute('data-load-excl-cur') === '1';
        if (dt) this._toggleLoadDayExclusion(dt, isEx);
      }));
      bodyEl.querySelectorAll('[data-load-view]').forEach((btn) => btn.addEventListener('click', () => {
        this._loadPlotView = btn.dataset.loadView;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-load-surf-reset]').forEach((btn) => btn.addEventListener('click', () => {
        this._loadSurfYaw = -0.62;
        this._loadSurfPitch = 0.50;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-load-refresh]').forEach((btn) => btn.addEventListener('click', () => {
        this._fetchLoadLearning(true);
      }));
      bodyEl.querySelectorAll('[data-load-surf-drag]').forEach((el) => {
        let dragging = false;
        let lastX = 0;
        let lastY = 0;
        let rafPending = false;
        const redrawLoadSurfaceInPlace = () => {
          rafPending = false;
          const svgEl = el.querySelector('.load-surf-svg');
          if (!svgEl) return;
          const snap = this._getLoadLearningSnapshot();
          svgEl.innerHTML = this._buildLoadSurface3DSvg(snap, true);
        };
        el.addEventListener('pointerdown', (e) => {
          dragging = true;
          this._isPointerDown = true;
          lastX = e.clientX;
          lastY = e.clientY;
          e.preventDefault();
          if (el.setPointerCapture) {
            try { el.setPointerCapture(e.pointerId); } catch (_) {}
          }
        });
        el.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          const dx = e.clientX - lastX;
          const dy = e.clientY - lastY;
          lastX = e.clientX;
          lastY = e.clientY;
          this._loadSurfYaw += dx * 0.012;
          this._loadSurfPitch = Math.max(0.15, Math.min(1.25, this._loadSurfPitch + dy * 0.01));
          if (!rafPending) {
            rafPending = true;
            requestAnimationFrame(redrawLoadSurfaceInPlace);
          }
        });
        const stopDrag = (e) => {
          if (!dragging) return;
          dragging = false;
          this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) {
            try { el.releasePointerCapture(e.pointerId); } catch (_) {}
          }
        };
        el.addEventListener('pointerup', stopDrag);
        el.addEventListener('pointercancel', stopDrag);
      });


      // Solar 3-Tab Damping & 3D Sky Map events
      bodyEl.querySelectorAll('[data-sd-tab]').forEach((btn) => btn.addEventListener('click', () => {
        this._solarDampTab = btn.dataset.sdTab;
        if (this._solarDampTab === 'sky3d') this._fetchSolarDamping(false);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-sd-zoom]').forEach((btn) => btn.addEventListener('click', () => {
        this._solarDampZoom = btn.dataset.sdZoom;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-sol-sec]').forEach((btn) => btn.addEventListener('click', () => {
        const k = btn.dataset.solSec;
        if (this._solarSections && k) this._solarSections[k] = !this._solarSections[k];
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-sd-adv-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._solarAdvOpen = !this._solarAdvOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-sd-refresh]').forEach((btn) => btn.addEventListener('click', () => {
        this._fetchSolarDamping(true);
      }));
      bodyEl.querySelectorAll('[data-sky-surf-reset]').forEach((btn) => btn.addEventListener('click', () => {
        this._skySurfYaw = -0.62;
        this._skySurfPitch = 0.50;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pv-str-metric]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._setPvStringMetricPref(btn.dataset.pvStrMetric || 'kw');
        this._lastWatchedSig = '';
        this._lastLiveFastSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pvs-doc-sel]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._pvsDocSelected = btn.dataset.pvsDocSel || 'summary';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pvs-sky-reset]').forEach((btn) => btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._pvsSkyYaw = -0.62;
        this._pvsSkyPitch = 0.50;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pvs-sky-drag]').forEach((el) => {
        let dragging = false, lastX = 0, lastY = 0, rafPending = false;
        const targetKey = el.dataset.pvsSkyDrag || '';
        const redrawPvsSky = () => {
          rafPending = false;
          const svgEl = el.querySelector('.pvs-sky-svg');
          if (!svgEl) return;
          const pvNow = this._getPvStringsLive();
          const rowNow = pvNow.strings.find((sr) => String(sr.powerEntity) === targetKey || String(sr.id) === targetKey);
          if (!rowNow) return;
          svgEl.innerHTML = this._buildPerStringSky3DSvg(rowNow, true);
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
          this._pvsSkyYaw = (Number.isFinite(this._pvsSkyYaw) ? this._pvsSkyYaw : -0.62) + dx * 0.012;
          this._pvsSkyPitch = Math.max(0.15, Math.min(1.25, (Number.isFinite(this._pvsSkyPitch) ? this._pvsSkyPitch : 0.50) + dy * 0.01));
          if (!rafPending) { rafPending = true; requestAnimationFrame(redrawPvsSky); }
        });
        const stopPvsDrag = (e) => {
          if (!dragging) return;
          dragging = false; this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) { try { el.releasePointerCapture(e.pointerId); } catch (_) {} }
        };
        el.addEventListener('pointerup', stopPvsDrag);
        el.addEventListener('pointercancel', stopPvsDrag);
      });
      bodyEl.querySelectorAll('[data-pvs-doc-reset]').forEach((btn) => btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (!this._hass) return;
        try {
          const res = await this._hass.callWS({ type: 'gridiq/reset_pv_string_doctor' });
          if (res && res.pv_strings && this._wsMeta) this._wsMeta.pv_strings = res.pv_strings;
          if (res && res.pv_strings && this._solarDampData) this._solarDampData.pv_strings = res.pv_strings;
        } catch (_e) {}
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-sky-surf-drag]').forEach((el) => {
        let dragging = false, lastX = 0, lastY = 0, rafPending = false;
        const redrawSkyInPlace = () => {
          rafPending = false;
          const svgEl = el.querySelector('.sky-surf-svg');
          if (!svgEl) return;
          svgEl.innerHTML = this._buildSolarSky3DSvg(this._getSolarDampingSnapshot(), true);
        };
        el.addEventListener('pointerdown', (e) => {
          dragging = true; this._isPointerDown = true; lastX = e.clientX; lastY = e.clientY;
          e.preventDefault();
          if (el.setPointerCapture) { try { el.setPointerCapture(e.pointerId); } catch (_) {} }
        });
        el.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          const dx = e.clientX - lastX, dy = e.clientY - lastY;
          lastX = e.clientX; lastY = e.clientY;
          this._skySurfYaw += dx * 0.012;
          this._skySurfPitch = Math.max(0.15, Math.min(1.25, this._skySurfPitch + dy * 0.01));
          if (!rafPending) { rafPending = true; requestAnimationFrame(redrawSkyInPlace); }
        });
        const stopDrag = (e) => {
          if (!dragging) return;
          dragging = false; this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) { try { el.releasePointerCapture(e.pointerId); } catch (_) {} }
        };
        el.addEventListener('pointerup', stopDrag);
        el.addEventListener('pointercancel', stopDrag);
      });

      // Rates Accordions & What-If Simulator / Strategy Optimizer events
      bodyEl.querySelectorAll('[data-rate-sec]').forEach((btn) => btn.addEventListener('click', () => {
        const k = btn.dataset.rateSec;
        this._ratesSections[k] = !this._ratesSections[k];
        if (k === 'ledger' && this._ratesSections.ledger) this._fetchSavingsLedger(false);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ledger-view]').forEach((btn) => btn.addEventListener('click', () => {
        this._ledgerView = btn.dataset.ledgerView;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-support-dismiss]').forEach((btn) => btn.addEventListener('click', () => {
        this._supportDismissed = true;
        this._writeStoragePref('gridiq_support_dismissed', '1');
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ledger-period]').forEach((btn) => btn.addEventListener('click', () => {
        this._ledgerPeriod = btn.dataset.ledgerPeriod;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ledger-how-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._ledgerHowOpen = !this._ledgerHowOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ledger-details-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._ledgerDetailsOpen = !this._ledgerDetailsOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ledger-del]').forEach((btn) => btn.addEventListener('click', () => {
        this._deleteLedgerEntry(btn.dataset.ledgerDel);
      }));
      bodyEl.querySelectorAll('[data-ledger-refresh]').forEach((btn) => btn.addEventListener('click', () => {
        this._fetchSavingsLedger(true);
      }));
      bodyEl.querySelectorAll('[data-wi-mode]').forEach((btn) => btn.addEventListener('click', () => {
        this._wiMode = btn.dataset.wiMode;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-wi-ptab]').forEach((btn) => btn.addEventListener('click', () => {
        this._wiParamTab = btn.dataset.wiPtab;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-wi-field]').forEach((inp) => {
        const updateVal = () => {
          const ov = this._ensureWhatIfOverrides();
          const f = inp.dataset.wiField;
          const isFloat = inp.dataset.wiType === 'float';
          ov[f] = isFloat ? parseFloat(inp.value) : inp.value;
          this._wiConfirmApply = false;
        };
        inp.addEventListener('input', () => {
          updateVal();
          if (inp.type === 'range') {
            this._isSliding = true;
            const lbl = inp.parentElement && inp.parentElement.querySelector('.slider-val');
            if (lbl) {
              const f = inp.dataset.wiField, v = parseFloat(inp.value);
              if (f === 'battery_capacity') lbl.textContent = `${v.toFixed(0)} kWh`;
              else if (f === 'max_charge_rate' || f === 'max_export_rate') lbl.textContent = `${v.toFixed(1)} kW`;
              else if (f === 'high_soc_dwell_penalty') lbl.textContent = v > 0 ? `${v.toFixed(2)}p` : 'Off';
              else if (f === 'battery_wear_cost') lbl.textContent = `${(v * 100).toFixed(1)}p/kWh`;
              else if (f === 'inverter_efficiency' || f === 'round_trip_efficiency') lbl.textContent = `${Math.round(v * 100)}%`;
              else if (f === 'load_drift_cap') lbl.textContent = v > 0 ? `±${v.toFixed(0)}%` : 'Off';
              else if (f === 'outdoor_temp_shift_c') lbl.textContent = `${v >= 0 ? '+' : ''}${v.toFixed(0)}°C`;
              else if (f === 'extra_ev_kwh') lbl.textContent = `+${v.toFixed(0)} kWh`;
              else lbl.textContent = `${v.toFixed(0)}%`;
            }
          }
        });
        inp.addEventListener('change', () => {
          this._isSliding = false;
          updateVal();
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-wi-bool]').forEach((el) => el.addEventListener('click', () => {
        const ov = this._ensureWhatIfOverrides();
        const k = el.dataset.wiBool;
        ov[k] = !Boolean(ov[k]);
        this._wiConfirmApply = false;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-wi-preset]').forEach((btn) => btn.addEventListener('click', () => {
        const preset = btn.dataset.wiPreset;
        const base = { ...this._getWhatIfDefaults().values };
        if (preset === 'double_batt') base.battery_capacity = Math.min(150, Math.round(Number(base.battery_capacity) * 2));
        else if (preset === 'no_export') base.max_export_rate = 0;
        else if (preset === 'cold_snap') base.outdoor_temp_shift_c = -5;
        else if (preset === 'cloudy') base.solar_scale_pct = 50;
        else if (preset === 'spike65') base.spike_replay_65p = true;
        else if (preset === 'ev40') base.extra_ev_kwh = 40;
        this._wiOverrides = base;
        this._wiConfirmApply = false;
        this._runWhatIfSandbox();
      }));
      bodyEl.querySelectorAll('[data-wi-run]').forEach((btn) => btn.addEventListener('click', () => this._runWhatIfSandbox()));
      bodyEl.querySelectorAll('[data-wi-apply-start]').forEach((btn) => btn.addEventListener('click', () => {
        this._wiConfirmApply = true;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-wi-apply-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._wiConfirmApply = false;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-wi-apply-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const changes = (this._wiResult && this._wiResult.safe_changes) || [];
        const strat = {};
        changes.forEach((c) => { strat[c.key] = c.new_value; });
        this._applySafeStrategy(strat, 'whatif');
      }));
      bodyEl.querySelectorAll('[data-opt-run]').forEach((btn) => btn.addEventListener('click', () => this._runStrategyOptimizer()));
      bodyEl.querySelectorAll('[data-opt-apply-start]').forEach((btn) => btn.addEventListener('click', () => {
        this._optConfirmApply = true;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-opt-apply-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._optConfirmApply = false;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-opt-apply-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const rec = this._optResult || this._getWhatIfDefaults().last_recommendation;
        if (rec && rec.recommended_tactical) this._applySafeStrategy(rec.recommended_tactical, 'opt');
      }));


      // 12-Month Annual ROI, 3D Terrain, Playbook & Tournament events (v0.8.0-beta.16)
      bodyEl.querySelectorAll('[data-ann-field]').forEach((inp) => {
        const updateAnn = () => {
          const ao = this._ensureAnnualOpts();
          const f = inp.dataset.annField;
          ao[f] = inp.dataset.annType === 'float' ? parseFloat(inp.value) : inp.value;
        };
        inp.addEventListener('input', () => {
          updateAnn();
          if (inp.type === 'range') {
            this._isSliding = true;
            const lbl = inp.parentElement && inp.parentElement.querySelector('.slider-val');
            if (lbl) {
              const f = inp.dataset.annField, v = parseFloat(inp.value);
              if (f === 'weekly_ev_kwh') lbl.textContent = `${v.toFixed(0)} kWh/wk`;
              else if (f === 'system_cost_gbp') lbl.textContent = `£${Math.round(v).toLocaleString()}`;
              else if (f === 'inflation_pct' || f === 'solar_fade_pct') lbl.textContent = `${v.toFixed(1)}%/yr`;
              else lbl.textContent = `${v.toFixed(0)}%`;
            }
          }
        });
        inp.addEventListener('change', () => {
          this._isSliding = false;
          updateAnn();
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-ann-bool]').forEach((el) => el.addEventListener('click', () => {
        const ao = this._ensureAnnualOpts();
        const k = el.dataset.annBool;
        ao[k] = !Boolean(ao[k]);
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-run]').forEach((btn) => btn.addEventListener('click', () => {
        this._runAnnualTask('annual', 'gridiq/run_annual_simulation', {
          options: { ...this._ensureAnnualOpts(), overrides: this._ensureWhatIfOverrides() },
          force_refresh: false,
        });
      }));
      bodyEl.querySelectorAll('[data-ann-refresh-cache]').forEach((btn) => btn.addEventListener('click', () => {
        this._runAnnualTask('annual', 'gridiq/run_annual_simulation', {
          options: { ...this._ensureAnnualOpts(), overrides: this._ensureWhatIfOverrides() },
          force_refresh: true,
        });
      }));
      bodyEl.querySelectorAll('[data-ann-playbook]').forEach((btn) => btn.addEventListener('click', () => {
        const ao = this._ensureAnnualOpts();
        this._runAnnualTask('playbook', 'gridiq/run_seasonal_playbook', {
          appetite_pct: this._num('strategy_appetite_pct', 50),
          weekly_ev_kwh: Number(ao.weekly_ev_kwh || 60),
          include_heat_pump: Boolean(ao.include_heat_pump),
        });
      }));
      bodyEl.querySelectorAll('[data-ann-tournament]').forEach((btn) => btn.addEventListener('click', () => {
        const ao = this._ensureAnnualOpts();
        this._runAnnualTask('tournament', 'gridiq/run_annual_tournament', {
          options: { weekly_ev_kwh: Number(ao.weekly_ev_kwh || 60), include_heat_pump: Boolean(ao.include_heat_pump) },
        });
      }));
      bodyEl.querySelectorAll('[data-ann-view]').forEach((btn) => btn.addEventListener('click', () => {
        this._annView = btn.dataset.annView;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-2d]').forEach((btn) => btn.addEventListener('click', () => {
        this._ann2dMode = btn.getAttribute('data-ann-2d') || 'bills';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-3d]').forEach((btn) => btn.addEventListener('click', () => {
        this._ann3dMetric = btn.getAttribute('data-ann-3d') || 'cost';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-reset]').forEach((btn) => btn.addEventListener('click', () => {
        this._annYaw = -0.62;
        this._annPitch = 0.50;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-save-label]').forEach((inp) => {
        inp.addEventListener('input', () => { this._annSaveLabel = inp.value; });
      });
      bodyEl.querySelectorAll('[data-ann-save-btn]').forEach((btn) => btn.addEventListener('click', () => this._saveAnnualRun()));
      bodyEl.querySelectorAll('[data-ann-del]').forEach((btn) => btn.addEventListener('click', () => this._deleteAnnualRun(btn.dataset.annDel)));
      bodyEl.querySelectorAll('[data-ann-pb-apply-start]').forEach((btn) => btn.addEventListener('click', () => {
        this._annPbConfirm = true;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-pb-apply-cancel]').forEach((btn) => btn.addEventListener('click', () => {
        this._annPbConfirm = false;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ann-pb-apply-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        const pb = this._getAnnualState().playbook;
        if (pb && pb.current_season_tactical) {
          this._annPbConfirm = false;
          this._applySafeStrategy(pb.current_season_tactical, 'opt');
        }
      }));
      bodyEl.querySelectorAll('[data-ann-surf-drag]').forEach((el) => {
        let dragging = false, lastX = 0, lastY = 0, rafPending = false;
        const redrawAnnInPlace = () => {
          rafPending = false;
          const svgEl = el.querySelector('.ann-surf-svg');
          const sim = this._getAnnualState().sim;
          if (svgEl && sim) svgEl.innerHTML = this._buildAnnualTerrain3DSvg(sim, true);
        };
        el.addEventListener('pointerdown', (e) => {
          dragging = true; this._isPointerDown = true; lastX = e.clientX; lastY = e.clientY;
          e.preventDefault();
          if (el.setPointerCapture) { try { el.setPointerCapture(e.pointerId); } catch (_) {} }
        });
        el.addEventListener('pointermove', (e) => {
          if (!dragging) return;
          const dx = e.clientX - lastX, dy = e.clientY - lastY;
          lastX = e.clientX; lastY = e.clientY;
          this._annYaw += dx * 0.012;
          this._annPitch = Math.max(0.15, Math.min(1.25, this._annPitch + dy * 0.01));
          if (!rafPending) { rafPending = true; requestAnimationFrame(redrawAnnInPlace); }
        });
        const stopDrag = (e) => {
          if (!dragging) return;
          dragging = false; this._isPointerDown = false;
          if (el.releasePointerCapture && e && e.pointerId != null) { try { el.releasePointerCapture(e.pointerId); } catch (_) {} }
        };
        el.addEventListener('pointerup', stopDrag);
        el.addEventListener('pointercancel', stopDrag);
      });



      // Shadow Mode (Read-Only Learning) events (v0.8.0-beta.19)
      bodyEl.querySelectorAll('[data-shadow-go-live-ask]').forEach((btn) => btn.addEventListener('click', () => {
        this._shadowConfirmLive = true;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-shadow-cancel-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        this._shadowConfirmLive = false;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-shadow-go-live-confirm]').forEach((btn) => btn.addEventListener('click', () => {
        this._setShadowMode(false, true);
      }));
      bodyEl.querySelectorAll('[data-comm-start]').forEach((btn) => btn.addEventListener('click', () => {
        this._startCommissioning(btn.dataset.commStart || 'inverter', false);
      }));
      bodyEl.querySelectorAll('[data-comm-start-inv-unlock]').forEach((btn) => btn.addEventListener('click', () => {
        this._startCommissioning('inverter', true);
      }));
      bodyEl.querySelectorAll('[data-comm-cancel-unlock]').forEach((btn) => btn.addEventListener('click', () => {
        this._commShadowUnlockAsk = false;
        this._commStatusMsg = '';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-comm-act]').forEach((btn) => btn.addEventListener('click', () => {
        this._runCommissioningAction(btn.dataset.commAct);
      }));
      bodyEl.querySelectorAll('[data-comm-toggle-card]').forEach((btn) => btn.addEventListener('click', () => {
        this._commDrawerOpen = !this._commDrawerOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-shadow-exit]').forEach((btn) => btn.addEventListener('click', () => {
        this._setShadowMode(false);
      }));
      bodyEl.querySelectorAll('[data-shadow-toggle]').forEach((card) => card.addEventListener('click', () => {
        const sh = this._getShadowModeState();
        if (sh.forced && !sh.manual) {
          this._shadowConfirmLive = true;
          this._activeTab = 'live';
          this._lastWatchedSig = '';
          this._render();
          return;
        }
        this._setShadowMode(!sh.manual);
      }));

      // Timed Plan Overrides & Quick Presets events (v0.8.0-beta.17)
      bodyEl.querySelectorAll('[data-og-log-service]').forEach((btn) => btn.addEventListener('click', async () => {
        if (!this._hass) return;
        btn.disabled = true;
        try {
          await this._hass.callWS({ type: 'gridiq/log_gen_service' });
          this._wsLoaded = false;
          await this._fetchIntegrationConfig();
          this._render();
        } catch (err) {
          console.error('GridIQ log_gen_service failed:', err);
          btn.disabled = false;
        }
      }));
      bodyEl.querySelectorAll('[data-ov-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._ovDrawerOpen = !this._ovDrawerOpen;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ov-preset]').forEach((btn) => btn.addEventListener('click', () => {
        this._ovPreset = btn.getAttribute('data-ov-preset') || 'storm_prep';
        this._ovDuration = btn.getAttribute('data-ov-defdur') || '6';
        if (this._ovPreset === 'storm_prep') { this._ovTargetSoc = 100; this._ovReserveSoc = 80; }
        else if (this._ovPreset === 'timed_boost') { this._ovTargetSoc = 100; this._ovReserveSoc = 20; }
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ov-dur]').forEach((btn) => btn.addEventListener('click', () => {
        this._ovDuration = btn.getAttribute('data-ov-dur') || '6';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ov-action]').forEach((btn) => btn.addEventListener('click', () => {
        this._ovBoostAction = btn.getAttribute('data-ov-action') || 'charge';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-ov-slider]').forEach((inp) => {
        inp.addEventListener('input', () => {
          this._isSliding = true;
          const k = inp.getAttribute('data-ov-slider');
          const v = parseFloat(inp.value);
          if (k === 'target') this._ovTargetSoc = v;
          else this._ovReserveSoc = v;
          const lbl = inp.parentElement && inp.parentElement.querySelector('.slider-val');
          if (lbl) lbl.textContent = `${v.toFixed(0)}%`;
        });
        inp.addEventListener('change', () => {
          this._isSliding = false;
          this._lastWatchedSig = '';
          this._render();
        });
      });
      bodyEl.querySelectorAll('[data-ov-activate]').forEach((btn) => btn.addEventListener('click', () => this._activatePlanOverride()));
      bodyEl.querySelectorAll('[data-ov-clear]').forEach((btn) => btn.addEventListener('click', () => this._clearPlanOverride()));

      // 24h Causal Decision Timeline events (v0.8.0-beta.36)
      bodyEl.querySelectorAll('[data-tl-jump]').forEach((btn) => btn.addEventListener('click', () => {
        if (this._kioskMode) return;
        this._activeTab = 'agenda';
        this._tlDrawerOpen = true;
        this._lastWatchedSig = '';
        this._render();
        this._fetchDecisionTimeline(true);
      }));
      bodyEl.querySelectorAll('[data-pe-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._peDrawerOpen = !this._peDrawerOpen;
        this._lastWatchedSig = '';
        this._render();
        if (this._peDrawerOpen) this._fetchPlanExplainerInfo(true);
      }));
      bodyEl.querySelectorAll('[data-pe-agent]').forEach((sel) => sel.addEventListener('change', (e) => {
        this._peAgentId = e.target.value || 'gridiq_builtin';
        this._peConversationId = null;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pe-topic]').forEach((btn) => btn.addEventListener('click', () => {
        const tid = btn.getAttribute('data-pe-topic') || '';
        const lbl = btn.textContent || tid;
        if (tid) this._askPlanExplainer(lbl, tid);
      }));
      bodyEl.querySelectorAll('[data-pe-input]').forEach((inp) => {
        inp.addEventListener('input', (e) => { this._peInput = e.target.value; });
        inp.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && String(inp.value || '').trim()) {
            e.preventDefault();
            this._askPlanExplainer(inp.value, null);
          }
        });
      });
      bodyEl.querySelectorAll('[data-pe-send]').forEach((btn) => btn.addEventListener('click', () => {
        const inp = bodyEl.querySelector('[data-pe-input]');
        const q = inp ? String(inp.value || '').trim() : String(this._peInput || '').trim();
        if (q) this._askPlanExplainer(q, null);
      }));
      bodyEl.querySelectorAll('[data-pe-mic]').forEach((btn) => btn.addEventListener('click', () => this._togglePlanExplainerMic()));
      bodyEl.querySelectorAll('[data-pe-speak]').forEach((btn) => btn.addEventListener('click', () => {
        this._peSpeakReplies = !this._peSpeakReplies;
        if (!this._peSpeakReplies && typeof window !== 'undefined' && window.speechSynthesis) {
          try { window.speechSynthesis.cancel(); } catch (_e) {}
        }
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-pe-clear]').forEach((btn) => btn.addEventListener('click', () => {
        this._peMessages = [];
        this._peConversationId = null;
        this._peLastTopic = null;
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-tl-toggle]').forEach((btn) => btn.addEventListener('click', () => {
        this._tlDrawerOpen = !this._tlDrawerOpen;
        this._lastWatchedSig = '';
        this._render();
        if (this._tlDrawerOpen) this._fetchDecisionTimeline(true);
      }));
      bodyEl.querySelectorAll('[data-tl-cat]').forEach((btn) => btn.addEventListener('click', () => {
        this._tlFilter = btn.getAttribute('data-tl-cat') || 'all';
        this._lastWatchedSig = '';
        this._render();
      }));
      bodyEl.querySelectorAll('[data-tl-refresh]').forEach((btn) => btn.addEventListener('click', () => this._fetchDecisionTimeline(true)));
      bodyEl.querySelectorAll('[data-tl-clear]').forEach((btn) => btn.addEventListener('click', () => this._clearDecisionTimeline()));
      bodyEl.querySelectorAll('[data-diag-check]').forEach((btn) => btn.addEventListener('click', () => this._fetchDiagnostics(true)));
      bodyEl.querySelectorAll('[data-diag-test-alert]').forEach((btn) => btn.addEventListener('click', () => this._handleHealthTestAlert()));
      bodyEl.querySelectorAll('[data-diag-download]').forEach((btn) => btn.addEventListener('click', () => this._downloadDiagnosticsBundle()));
      bodyEl.querySelectorAll('[data-diag-share]').forEach((btn) => btn.addEventListener('click', () => this._shareDiagnosticsToGithub()));
      bodyEl.querySelectorAll('[data-diag-copy-md]').forEach((btn) => btn.addEventListener('click', () => this._copyLastShareMarkdown()));

      this._bindCommonEvents(bodyEl);
    }
  }

  if (!customElements.get('gridiq-card')) {
    customElements.define('gridiq-card', GridIQCard);
  }
}
