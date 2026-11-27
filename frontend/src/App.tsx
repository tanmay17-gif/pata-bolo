import React, { useState, useEffect, useCallback } from 'react';
import { BrowserRouter, Routes, Route, useNavigate, useLocation } from 'react-router-dom';
import { Mic, Car, MapPin, Settings, AlertTriangle } from 'lucide-react';

import CustomerPage from './pages/Customer';
import DriverPage from './pages/Driver';
import MemoryPage from './pages/Memory';
import EmergencyPage from './pages/Emergency';

import { TRANSLATIONS, LANG_NAMES, type Lang } from './i18n/translations';
import { api, type ConfigResponse } from './api';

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

// ── Settings sheet ────────────────────────────────────────────────────────
interface SettingsSheetProps {
  open: boolean;
  onClose: () => void;
  config: ConfigResponse;
}

function SettingsSheet({ open, onClose, config }: SettingsSheetProps) {
  const [helpMap, setHelpMap] = useState(false);
  const [demoData, setDemoData] = useState(false);
  const [privateSTT, setPrivateSTT] = useState(false);

  if (!open) return null;

  const sttStatus = config.stt === 'server' ? 'ok' : 'warn';
  const ttsStatus = config.tts === 'browser' ? 'warn' : 'ok';
  const mapStatus = config.demo ? 'warn' : 'ok';

  return (
    <>
      <div
        className="sheet-overlay"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        className="settings-sheet"
        role="dialog"
        aria-modal="true"
        aria-label="Settings"
      >
        <div className="sheet-handle" />
        <h2 className="sheet-title">Settings</h2>

        {/* Toggles */}
        <div>
          <div className="toggle-row">
            <div>
              <div className="toggle-label">Help improve the map</div>
              <div className="toggle-desc">Share confirmed pins to improve OSM data (anonymous)</div>
            </div>
            <label className="toggle" aria-label="Help improve the map">
              <input
                type="checkbox"
                checked={helpMap}
                onChange={e => setHelpMap(e.target.checked)}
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
                checked={demoData}
                onChange={e => setDemoData(e.target.checked)}
              />
              <div className="toggle-track" />
            </label>
          </div>

          <div className="toggle-row">
            <div>
              <div className="toggle-label">Private speech</div>
              <div className="toggle-desc">Use only the on-device engine — never the browser's speech service</div>
            </div>
            <label className="toggle" aria-label="Private speech">
              <input
                type="checkbox"
                checked={privateSTT}
                onChange={e => setPrivateSTT(e.target.checked)}
              />
              <div className="toggle-track" />
            </label>
          </div>
        </div>

        {/* System status */}
        <div className="status-list">
          <h3 className="text-sm font-semibold text-muted mt-4 mb-2">System status</h3>
          <div className="status-item">
            <div className={`status-dot ${sttStatus}`} />
            <span className="status-label">Speech recognition</span>
            <span className="status-value">
              {config.stt === 'server' ? 'On-device IndicConformer' : 'Browser speech API'}
            </span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${ttsStatus}`} />
            <span className="status-label">Voice output</span>
            <span className="status-value">
              {config.tts === 'sherpa-mms' ? 'On-device MMS' : config.tts === 'http' ? 'HTTP' : 'Browser TTS'}
            </span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${config.llm ? 'ok' : 'warn'}`} />
            <span className="status-label">Address parser</span>
            <span className="status-value">
              {config.llm ? `LLM (${config.llm_provider})` : 'Rule-based (offline)'}
            </span>
          </div>
          <div className="status-item">
            <div className={`status-dot ${mapStatus}`} />
            <span className="status-label">Map data</span>
            <span className="status-value">
              {config.demo ? 'Offline demo (Mumbai)' : 'OpenStreetMap live'}
            </span>
          </div>
        </div>

        <p className="text-xs text-muted mt-4" style={{ lineHeight: 1.6 }}>
          No audio or location data is stored on our servers.
          Audio is processed locally or on this device only.{' '}
          <a href="/privacy">Privacy policy</a>
        </p>

        <button
          className="btn btn-secondary w-full mt-4"
          onClick={onClose}
        >
          Close
        </button>
      </div>
    </>
  );
}

// ── Bottom nav ────────────────────────────────────────────────────────────
function BottomNav() {
  const navigate = useNavigate();
  const location = useLocation();
  const path = location.pathname;

  const items = [
    { icon: <Mic />, label: 'Speak', path: '/' },
    { icon: <Car />, label: 'Driver', path: '/driver' },
    { icon: <MapPin />, label: 'Memory', path: '/memory' },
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
        {/* Language segmented control */}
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

        {/* Settings icon */}
        <button
          className="btn-icon"
          onClick={onSettings}
          aria-label="Open settings"
        >
          <Settings aria-hidden="true" />
        </button>

        {/* SOS — header only */}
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
}: {
  lang: Lang;
  setLang: (l: Lang) => void;
  config: ConfigResponse;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const [settingsOpen, setSettingsOpen] = useState(false);

  const hideHeaderOnPaths = ['/emergency'];
  const showHeader = !hideHeaderOnPaths.some(p => location.pathname.startsWith(p));
  const hideNavOnPaths = ['/emergency', '/d/'];
  const showNav = !hideNavOnPaths.some(p => location.pathname.startsWith(p));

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

      <div className="page-content">
        <Routes>
          <Route path="/" element={<CustomerPage />} />
          <Route path="/driver" element={<DriverPage />} />
          <Route path="/d/:digipin" element={<DriverPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/emergency" element={<EmergencyPage />} />
        </Routes>
      </div>

      {showNav && <BottomNav />}

      <SettingsSheet
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        config={config}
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

  useEffect(() => {
    api.config().then(setConfig).catch(() => {});
  }, []);

  const t = TRANSLATIONS[lang];

  return (
    <LangContext.Provider value={{ lang, setLang, t }}>
      <ConfigContext.Provider value={config}>
        <BrowserRouter>
          <AppShell lang={lang} setLang={setLang} config={config} />
        </BrowserRouter>
      </ConfigContext.Provider>
    </LangContext.Provider>
  );
}
