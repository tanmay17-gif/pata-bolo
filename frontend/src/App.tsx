import React, { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, useNavigate, useLocation, Link } from 'react-router-dom';
import { Mic, MapPin, Settings, AlertTriangle, Phone } from 'lucide-react';

import CustomerPage from './pages/Customer';
import DriverPage from './pages/Driver';
import MemoryPage from './pages/Memory';
import EmergencyPage from './pages/Emergency';
import PrivacyPage from './pages/Privacy';
import CallPage from './pages/Call';

import './styles/call.css';

import { TRANSLATIONS, LANG_NAMES, type Lang } from './i18n/translations';
import { api, type ConfigResponse } from './api';
import { getLastTtsLatencyMs } from './voice/tts';

export const LangContext = React.createContext<{
  lang: Lang;
  setLang: (l: Lang) => void;
  t: typeof TRANSLATIONS['hi'];
}>({ lang: 'hi', setLang: () => {}, t: TRANSLATIONS['hi'] });

export const ConfigContext = React.createContext<ConfigResponse>({
  stt: 'browser',
  tts: 'browser',
  llm: false,
  overpass: 'live',
  demo: false,
  lite: false,
});

export type ModelStatesMap = Record<string, Record<string, { state: string; baked: boolean }>>;

export interface AppSettingsState {
  helpImproveMap: boolean;
  setHelpImproveMap: (v: boolean) => void;
  demoData: boolean;
  setDemoData: (v: boolean) => void;
  privateSpeech: boolean;
  setPrivateSpeech: (v: boolean) => void;
  lastSttMs: number | null;
  setLastSttMs: (ms: number | null) => void;
  modelStates: ModelStatesMap | null;
}

export const SettingsContext = React.createContext<AppSettingsState>({
  helpImproveMap: false,
  setHelpImproveMap: () => {},
  demoData: false,
  setDemoData: () => {},
  privateSpeech: false,
  setPrivateSpeech: () => {},
  lastSttMs: null,
  setLastSttMs: () => {},
  modelStates: null,
});

// ── Settings sheet ────────────────────────────────────────────────────────
function SettingsSheet({
  open,
  onClose,
  config,
  lang,
  settings,
}: {
  open: boolean;
  onClose: () => void;
  config: ConfigResponse;
  lang: Lang;
  settings: AppSettingsState;
}) {
  if (!open) return null;

  const sttModel = settings.modelStates?.[lang]?.stt;
  const ttsModel = settings.modelStates?.[lang]?.tts;
  const ttsMs = getLastTtsLatencyMs();

  const sttStateText =
    sttModel?.state === 'ready'
      ? `ok (on-device${sttModel.baked ? ', baked' : ''}${settings.lastSttMs !== null ? `, ${settings.lastSttMs} ms` : ''})`
      : sttModel?.state === 'downloading'
      ? 'downloading'
      : settings.privateSpeech
      ? 'degraded (model unavailable)'
      : 'degraded (browser fallback)';

  const sttDot =
    sttModel?.state === 'ready'
      ? 'ok'
      : sttModel?.state === 'downloading'
      ? 'warn'
      : 'warn';

  const ttsStateText =
    config.tts !== 'browser' && ttsModel?.state === 'ready'
      ? `ok (on-device MMS${ttsMs !== null ? `, ${ttsMs} ms` : ''})`
      : ttsModel?.state === 'downloading'
      ? 'downloading'
      : 'degraded (browser TTS)';

  const ttsDot = config.tts !== 'browser' && ttsModel?.state === 'ready' ? 'ok' : 'warn';

  return (
    <>
      <div className="sheet-overlay" onClick={onClose} aria-hidden="true" />
      <div
        className="settings-sheet"
        role="dialog"
        aria-modal="true"
        aria-label="Settings"
      >
        <div className="sheet-handle" />
        <h2 className="sheet-title">Settings</h2>

        <div>
          <div className="toggle-row">
            <div>
              <div className="toggle-label">Help improve the map</div>
              <div className="toggle-desc">
                Off by default. Saves confirmed landmarks snapped to the DIGIPIN cell.
              </div>
            </div>
            <label className="toggle" aria-label="Help improve the map">
              <input
                type="checkbox"
                checked={settings.helpImproveMap}
                onChange={e => settings.setHelpImproveMap(e.target.checked)}
              />
              <div className="toggle-track" />
            </label>
          </div>

          <div className="toggle-row">
            <div>
              <div className="toggle-label">Demo data</div>
              <div className="toggle-desc">Use offline Mumbai fixture — no internet needed</div>
            </div>
            <label className="toggle" aria-label="Demo data">
              <input
                type="checkbox"
                checked={settings.demoData}
                onChange={e => settings.setDemoData(e.target.checked)}
              />
              <div className="toggle-track" />
            </label>
          </div>

          <div className="toggle-row">
            <div>
              <div className="toggle-label">Private speech</div>
              <div className="toggle-desc">
                Use only our on-device engine, never the browser's speech service
              </div>
            </div>
            <label className="toggle" aria-label="Private speech">
              <input
                type="checkbox"
                checked={settings.privateSpeech}
                onChange={e => settings.setPrivateSpeech(e.target.checked)}
              />
              <div className="toggle-track" />
            </label>
          </div>
        </div>

        {/* System status list (plain text: ok, downloading, degraded) */}
        <div className="status-list">
          <h3 className="text-sm font-semibold text-muted mt-4 mb-2">System status</h3>
          <div className="status-item">
            <div className={`status-dot ${sttDot}`} />
            <span className="status-label">Speech engine</span>
            <span className="status-value">{sttStateText}</span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${ttsDot}`} />
            <span className="status-label">Voice engine</span>
            <span className="status-value">{ttsStateText}</span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${config.llm ? 'ok' : 'warn'}`} />
            <span className="status-label">Parser</span>
            <span className="status-value">
              {config.llm
                ? `ok (${config.llm_provider})`
                : 'ok (rules; set GEMINI_API_KEY in .env to enhance)'}
            </span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${settings.demoData ? 'warn' : 'ok'}`} />
            <span className="status-label">Map data</span>
            <span className="status-value">
              {settings.demoData ? 'degraded (offline demo fixture)' : 'ok (OpenStreetMap)'}
            </span>
          </div>
        </div>

        <p className="text-xs text-muted mt-4" style={{ lineHeight: 1.6 }}>
          Audio and coordinates are processed without logging.{' '}
          <Link to="/privacy" onClick={onClose}>
            Privacy policy
          </Link>
        </p>

        <button className="btn btn-secondary w-full mt-4" onClick={onClose}>
          Close
        </button>
      </div>
    </>
  );
}

// ── Bottom nav (3 tabs: Speak, Driver, Memory) ────────────────────────────
function BottomNav() {
  const navigate = useNavigate();
  const location = useLocation();
  const path = location.pathname;

  const items = [
    { icon: <Mic strokeWidth={1.75} />, label: 'Speak', path: '/' },
    { icon: <Phone strokeWidth={1.75} />, label: 'Call', path: '/call' },
    { icon: <MapPin strokeWidth={1.75} />, label: 'Memory', path: '/memory' },
  ];

  return (
    <nav className="bottom-nav" aria-label="Main navigation">
      {items.map(item => {
        const isActive = item.path === '/'
          ? (path === '/' || path === '')
          : path.startsWith(item.path);
        return (
          <button
            key={item.path}
            className={`nav-item${isActive ? ' active' : ''}`}
            aria-current={isActive ? 'page' : undefined}
            onClick={() => navigate(item.path)}
            aria-label={item.label}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        );
      })}
    </nav>
  );
}

// ── App header ────────────────────────────────────────────────────────────
function AppHeader({
  lang,
  setLang,
  onSettings,
  onSOS,
}: {
  lang: Lang;
  setLang: (l: Lang) => void;
  onSettings: () => void;
  onSOS: () => void;
}) {
  const langs = Object.keys(LANG_NAMES) as Lang[];

  return (
    <header className="app-header">
      <span className="wordmark" aria-label="Pata Bolo">Pata Bolo</span>

      <div className="header-actions">
        <div className="lang-seg" role="group" aria-label="Language">
          {langs.map(l => (
            <button
              key={l}
              className={lang === l ? 'active' : ''}
              onClick={() => setLang(l)}
              aria-pressed={lang === l}
              aria-label={LANG_NAMES[l]}
            >
              {l.toUpperCase()}
            </button>
          ))}
        </div>

        <button
          className="btn-icon"
          onClick={onSettings}
          aria-label="Open settings"
        >
          <Settings aria-hidden="true" />
        </button>

        <button
          className="btn-sos"
          onClick={onSOS}
          aria-label="Emergency SOS"
        >
          <AlertTriangle width={14} height={14} aria-hidden="true" />
          SOS
        </button>
      </div>
    </header>
  );
}

// ── App shell ─────────────────────────────────────────────────────────────
function AppShell({
  lang,
  setLang,
  config,
  settings,
}: {
  lang: Lang;
  setLang: (l: Lang) => void;
  config: ConfigResponse;
  settings: AppSettingsState;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Single-page Call flip UI is now the home experience ('/' and '/call')
  const isCallPage = location.pathname === '/' || location.pathname === '' || location.pathname === '/call';
  const hideHeaderOnPaths = ['/emergency', '/privacy'];
  const showHeader = !isCallPage && !hideHeaderOnPaths.some(p => location.pathname.startsWith(p));
  const hideNavOnPaths = ['/', '/call', '/emergency', '/d/', '/privacy'];
  const showNav = !hideNavOnPaths.includes(location.pathname) && !location.pathname.startsWith('/d/');

  return (
    <div className="page-shell">
      {showHeader && (
        <AppHeader
          lang={lang}
          setLang={setLang}
          onSettings={() => setSettingsOpen(true)}
          onSOS={() => navigate('/emergency')}
        />
      )}

      <div className={isCallPage ? 'page-content page-content-call' : 'page-content'}>
        <Routes>
          <Route path="/" element={<CallPage onOpenSettings={() => setSettingsOpen(true)} onOpenMemory={() => navigate('/memory')} onSOS={() => navigate('/emergency')} />} />
          <Route path="/call" element={<CallPage onOpenSettings={() => setSettingsOpen(true)} onOpenMemory={() => navigate('/memory')} onSOS={() => navigate('/emergency')} />} />
          <Route path="/speak" element={<CustomerPage />} />
          <Route path="/driver" element={<DriverPage />} />
          <Route path="/d/:digipin" element={<DriverPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/emergency" element={<EmergencyPage />} />
          <Route path="/privacy" element={<PrivacyPage />} />
        </Routes>
      </div>

      {showNav && <BottomNav />}

      <SettingsSheet
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        config={config}
        lang={lang}
        settings={settings}
      />
    </div>
  );
}

// ── Root ──────────────────────────────────────────────────────────────────
export default function App() {
  const [lang, setLang] = useState<Lang>('hi');
  const [config, setConfig] = useState<ConfigResponse>({
    stt: 'browser',
    tts: 'browser',
    llm: false,
    overpass: 'live',
    demo: false,
    lite: false,
  });

  const [helpImproveMap, setHelpImproveMap] = useState(false); // Default OFF
  const [demoData, setDemoData] = useState(false);
  const [privateSpeech, setPrivateSpeech] = useState(false);
  const [lastSttMs, setLastSttMs] = useState<number | null>(null);
  const [modelStates, setModelStates] = useState<ModelStatesMap | null>(null);

  useEffect(() => {
    api.config()
      .then(cfg => {
        setConfig(cfg);
        if (cfg.demo) setDemoData(true);
      })
      .catch(() => {});
    api.models().then(setModelStates).catch(() => {});
  }, []);

  const t = TRANSLATIONS[lang];
  const appSettings: AppSettingsState = {
    helpImproveMap,
    setHelpImproveMap,
    demoData,
    setDemoData,
    privateSpeech,
    setPrivateSpeech,
    lastSttMs,
    setLastSttMs,
    modelStates,
  };

  return (
    <LangContext.Provider value={{ lang, setLang, t }}>
      <ConfigContext.Provider value={config}>
        <SettingsContext.Provider value={appSettings}>
          <BrowserRouter>
            <AppShell lang={lang} setLang={setLang} config={config} settings={appSettings} />
          </BrowserRouter>
        </SettingsContext.Provider>
      </ConfigContext.Provider>
    </LangContext.Provider>
  );
}
