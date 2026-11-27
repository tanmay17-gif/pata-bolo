import React, { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, useNavigate, useLocation } from 'react-router-dom';

// Pages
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
  llm: false,
  overpass: 'live',
  demo: false,
});

function Nav() {
  const navigate = useNavigate();
  const location = useLocation();
  const path = location.pathname;

  const items = [
    { icon: '🎤', label: 'बोलो', path: '/' },
    { icon: '🚗', label: 'Driver', path: '/driver' },
    { icon: '📍', label: 'Memory', path: '/memory' },
    { icon: '🆘', label: 'SOS', path: '/emergency' },
  ];

  return (
    <nav className="bottom-nav" aria-label="Main navigation">
      {items.map(item => (
        <button
          key={item.path}
          className={`nav-item${path === item.path ? ' active' : ''}`}
          aria-current={path === item.path ? 'page' : undefined}
          onClick={() => navigate(item.path)}
        >
          <span className="nav-icon" aria-hidden="true">{item.icon}</span>
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  );
}

function AppShell() {
  return (
    <>
      <Routes>
        <Route path="/" element={<CustomerPage />} />
        <Route path="/driver" element={<DriverPage />} />
        <Route path="/d/:digipin" element={<DriverPage />} />
        <Route path="/memory" element={<MemoryPage />} />
        <Route path="/emergency" element={<EmergencyPage />} />
      </Routes>
      <Nav />
    </>
  );
}

export default function App() {
  const [lang, setLang] = useState<Lang>('hi');
  const [config, setConfig] = useState<ConfigResponse>({
    stt: 'browser', llm: false, overpass: 'live', demo: false,
  });

  useEffect(() => {
    api.config().then(setConfig).catch(() => {});
  }, []);

  const t = TRANSLATIONS[lang];

  return (
    <LangContext.Provider value={{ lang, setLang, t }}>
      <ConfigContext.Provider value={config}>
        <BrowserRouter>
          <AppShell />
        </BrowserRouter>
      </ConfigContext.Provider>
    </LangContext.Provider>
  );
}
