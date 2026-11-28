/**
 * Call page – simulated call layer between customer and driver.
 * "Simulated call. Not connected to a phone network." is ALWAYS visible.
 */
import React, {
  useState, useEffect, useRef, useCallback, useContext, useReducer,
} from 'react';
import { useSearchParams } from 'react-router-dom';
import { Settings, Phone, ChevronUp, Volume2, MapPin, Copy, Check, ExternalLink, AlertTriangle, X, Navigation } from 'lucide-react';
import { LangContext, ConfigContext, SettingsContext } from '../App';
import { api, type CallUtteranceResponse, type CallScript, type GPS } from '../api';
import { type Lang, TRANSLATIONS } from '../i18n/translations';
import { speak } from '../voice/tts';
import { STTSession } from '../voice/stt';import MapView from '../map';

// ── Types ──────────────────────────────────────────────────────────────────

type Face = 'customer' | 'driver';

interface Bubble {
  id: string;
  speaker: Face;
  text: string;
  lang: Lang;
  intent?: string;
}

interface PinResult {
  digipin: string;
  confidence: number;
  confirmed: boolean;
  lat: number;
  lng: number;
  radius_m: number;
  driverInstruction?: string;
  driverLang?: Lang;
  routeCoords?: Array<[number, number]>;
  driverPos?: { lat: number; lng: number };
  candidates?: Array<{
    name: string;
    lat: number;
    lng: number;
    score: number;
    source?: string;
    chosen?: boolean;
    distance_m?: number;
    score_components?: Record<string, unknown>;
  }>;
  constraints?: Array<{ lat: number; lng: number; kind: string; landmark?: string }>;
}

interface TraceStep { step: string; ms: number; detail?: string; data?: Record<string, any> }

interface ReplayEvent {
  ts: number;
  speaker: Face;
  text: string;
  intent?: string;
  actions?: CallUtteranceResponse['actions'];
  trace?: TraceStep[];
}

type LayerNode = 'heard' | 'understood' | 'placed' | 'delivered' | 'idle';

export interface DriverToastData {
  id: string;
  kind: 'asking' | 'approximate' | 'resolved';
  title: string;
  body: string;
  distance_m?: number | null;
  lat?: number;
  lng?: number;
  radius_m?: number;
  digipin?: string;
  confidence?: number;
  link?: string;
  guide?: any;
  place_name?: string;
  relation_phrase?: string;
  candidates?: PinResult['candidates'];
  constraints?: PinResult['constraints'];
}

interface CustomerFallback {
  gps: GPS | null;
  candidates: NonNullable<CallUtteranceResponse['candidates']>;
}

interface CallState {
  callId: string | null;
  face: Face;
  autoFollow: boolean;
  lastDwellAt: number;
  isSpeaking: boolean;
  bubbles: Bubble[];
  pin: PinResult | null;
  driverToast: DriverToastData | null;
  lastToast: DriverToastData | null;
  toastDismissed: boolean;
  mapSheetOpen: boolean;
  askingCustomer: boolean;
  customerFallback: CustomerFallback | null;
  resolutionStage: 'understanding' | 'searching' | 'placing' | null;
  resolutionStartedAt: number | null;
  layerStatus: LayerNode;
  layerText: string;
  trace: TraceStep[];
  timerSec: number;
  demoRunning: boolean;
  replaying: boolean;
  replayEvents: ReplayEvent[];
  replayIdx: number;
  replaySpeed: 1 | 2;
  driverLang: Lang;
  customerLang: Lang;
  driverPos: { lat: number; lng: number } | null;
  copied: boolean;
  sheetOpen: boolean;
  sheetTab: 'trace' | 'connect';
}

type Action =
  | { type: 'FLIP'; face: Face; manual?: boolean }
  | { type: 'AUTO_FLIP'; face: Face }
  | { type: 'SET_SPEAKING'; v: boolean }
  | { type: 'ADD_BUBBLE'; b: Bubble }
  | { type: 'SET_PIN'; pin: PinResult | null }
  | { type: 'SET_DRIVER_TOAST'; toast: DriverToastData }
  | { type: 'DISMISS_TOAST' }
  | { type: 'OPEN_MAP_SHEET' }
  | { type: 'CLOSE_MAP_SHEET' }
  | { type: 'SET_ASKING_CUSTOMER'; v: boolean; id?: string; text?: string }
  | { type: 'SET_CUSTOMER_FALLBACK'; fallback: CustomerFallback | null }
  | { type: 'SET_RESOLUTION_STAGE'; stage: CallState['resolutionStage'] }
  | { type: 'SET_LAYER'; status: LayerNode; text: string; trace?: TraceStep[] }
  | { type: 'TICK' }
  | { type: 'SET_CALL_ID'; id: string }
  | { type: 'SET_DEMO'; v: boolean }
  | { type: 'SET_REPLAY'; events: ReplayEvent[] }
  | { type: 'REPLAY_SEEK'; idx: number }
  | { type: 'REPLAY_SPEED'; v: 1 | 2 }
  | { type: 'SET_REPLAYING'; v: boolean }
  | { type: 'SET_DRIVER_LANG'; lang: Lang }
  | { type: 'SET_CUSTOMER_LANG'; lang: Lang }
  | { type: 'SET_DRIVER_POS'; pos: { lat: number; lng: number } | null }
  | { type: 'COPIED' }
  | { type: 'SHEET_OPEN'; v: boolean }
  | { type: 'SHEET_TAB'; v: 'trace' | 'connect' }
  | { type: 'AUTO_FOLLOW_ON' };

const DWELL_MS = 1200;

function reducer(s: CallState, a: Action): CallState {
  switch (a.type) {
    case 'FLIP':
      return { ...s, face: a.face, autoFollow: a.manual ? false : s.autoFollow, lastDwellAt: Date.now() };
    case 'AUTO_FLIP':
      if (!s.autoFollow) return s;
      if (s.face === a.face) return s;
      if (Date.now() - s.lastDwellAt < DWELL_MS) return s;
      return { ...s, face: a.face, lastDwellAt: Date.now() };
    case 'SET_SPEAKING':
      return { ...s, isSpeaking: a.v };
    case 'ADD_BUBBLE':
      return { ...s, bubbles: [...s.bubbles, a.b] };
    case 'SET_PIN':
      return { ...s, pin: a.pin };
    case 'SET_DRIVER_TOAST':
      return {
        ...s,
        driverToast: a.toast,
        lastToast: a.toast,
        toastDismissed: false,
        askingCustomer: false,
      };
    case 'DISMISS_TOAST':
      return { ...s, driverToast: null, toastDismissed: true };
    case 'OPEN_MAP_SHEET':
      if (typeof s.lastToast?.lat !== 'number' || typeof s.lastToast?.lng !== 'number') return s;
      return { ...s, mapSheetOpen: true, driverToast: null, toastDismissed: false };
    case 'CLOSE_MAP_SHEET':
      return { ...s, mapSheetOpen: false };
    case 'SET_ASKING_CUSTOMER':
      if (!a.v) return { ...s, askingCustomer: false };
      {
        const toast: DriverToastData = {
          id: a.id ?? 'asking-' + Date.now(),
          kind: 'asking',
          title: 'Asking the customer',
          body: a.text ?? 'Waiting for a nearby landmark.',
        };
        return {
          ...s,
          askingCustomer: true,
          driverToast: toast,
          lastToast: toast,
          toastDismissed: false,
        };
      }
    case 'SET_CUSTOMER_FALLBACK':
      return { ...s, customerFallback: a.fallback };
    case 'SET_RESOLUTION_STAGE':
      return {
        ...s,
        resolutionStage: a.stage,
        resolutionStartedAt: a.stage ? (s.resolutionStartedAt ?? Date.now()) : null,
      };
    case 'SET_LAYER':
      return { ...s, layerStatus: a.status, layerText: a.text, trace: a.trace ?? s.trace };
    case 'TICK':
      return { ...s, timerSec: s.timerSec + 1 };
    case 'SET_CALL_ID':
      return { ...s, callId: a.id };
    case 'SET_DEMO':
      return { ...s, demoRunning: a.v };
    case 'SET_REPLAY':
      return { ...s, replayEvents: a.events, replaying: false, replayIdx: 0 };
    case 'REPLAY_SEEK':
      return { ...s, replayIdx: a.idx };
    case 'REPLAY_SPEED':
      return { ...s, replaySpeed: a.v };
    case 'SET_REPLAYING':
      return { ...s, replaying: a.v };
    case 'SET_DRIVER_LANG':
      return { ...s, driverLang: a.lang };
    case 'SET_CUSTOMER_LANG':
      return { ...s, customerLang: a.lang };
    case 'SET_DRIVER_POS':
      return { ...s, driverPos: a.pos };
    case 'COPIED':
      return { ...s, copied: true };
    case 'SHEET_OPEN':
      return { ...s, sheetOpen: a.v };
    case 'SHEET_TAB':
      return { ...s, sheetTab: a.v };
    case 'AUTO_FOLLOW_ON':
      return { ...s, autoFollow: true };
    default:
      return s;
  }
}

const initState: CallState = {
  callId: null,
  face: 'customer',
  autoFollow: true,
  lastDwellAt: 0,
  isSpeaking: false,
  bubbles: [],
  pin: null,
  driverToast: null,
  lastToast: null,
  toastDismissed: false,
  mapSheetOpen: false,
  askingCustomer: false,
  customerFallback: null,
  resolutionStage: null,
  resolutionStartedAt: null,
  layerStatus: 'idle',
  layerText: '',
  trace: [],
  timerSec: 0,
  demoRunning: false,
  replaying: false,
  replayEvents: [],
  replayIdx: 0,
  replaySpeed: 1,
  driverLang: 'ta',
  customerLang: 'hi',
  driverPos: null,
  copied: false,
  sheetOpen: false,
  sheetTab: 'trace',
};

// ── Helpers ────────────────────────────────────────────────────────────────

function fmtTimer(sec: number): string {
  const m = String(Math.floor(sec / 60)).padStart(2, '0');
  const s = String(sec % 60).padStart(2, '0');
  return `${m}:${s}`;
}

const LANGS: Lang[] = ['hi', 'en', 'mr', 'ta'];
const LANG_LABELS: Record<Lang, string> = { hi: 'हिन्दी', en: 'English', mr: 'मराठी', ta: 'தமிழ்' };

function LangPicker({ value, onChange, label }: { value: Lang; onChange: (l: Lang) => void; label: string }) {
  return (
    <select
      className="call-lang-picker"
      value={value}
      onChange={e => onChange(e.target.value as Lang)}
      aria-label={label}
    >
      {LANGS.map(l => <option key={l} value={l}>{LANG_LABELS[l]}</option>)}
    </select>
  );
}

function ConfBar({ c }: { c: number }) {
  const cls = c >= 0.8 ? 'conf-high' : c >= 0.6 ? 'conf-medium' : 'conf-low';
  return (
    <div className={cls} style={{ marginTop: 4 }}>
      <div className="conf-bar">
        <div className="conf-bar-fill" style={{ width: `${Math.round(c * 100)}%` }} />
      </div>
    </div>
  );
}

// ── Layer strip ────────────────────────────────────────────────────────────

const NODES: Array<{ key: LayerNode; label: string }> = [
  { key: 'heard', label: 'Heard' },
  { key: 'understood', label: 'Understood' },
  { key: 'placed', label: 'Placed' },
  { key: 'delivered', label: 'Delivered' },
];
const NODE_ORDER: Record<string, number> = { heard: 0, understood: 1, placed: 2, delivered: 3, idle: -1 };

function LayerStrip({
  status, text, trace, pin,
  sheetOpen, sheetTab, dispatch,
  demoRunning,
  toastDismissed,
  hasToast,
  driverLang,
  resolutionStage,
  resolutionStartedAt,
}: {
  status: LayerNode;
  text: string;
  trace: TraceStep[];
  pin: PinResult | null;
  sheetOpen: boolean;
  sheetTab: 'trace' | 'connect';
  dispatch: React.Dispatch<Action>;
  demoRunning: boolean;
  toastDismissed?: boolean;
  hasToast?: boolean;
  driverLang?: Lang;
  resolutionStage: CallState['resolutionStage'];
  resolutionStartedAt: number | null;
}) {
  const activeIdx = NODE_ORDER[status] ?? -1;
  const processing = status !== 'idle' && status !== 'delivered';
  const callT = TRANSLATIONS[driverLang ?? 'en'].call;
  const fixtureNotice = trace.some(row => row.data?.fixture_notice === true);
  const slowSource = trace.some(row =>
    row.step === 'deadline' ||
    row.data?.timeout === true ||
    Boolean(row.data?.error) ||
    (typeof row.data?.http_status === 'number' && row.data.http_status >= 400)
  );

  return (
    <div className="layer-strip" role="complementary" aria-label="Pata Bolo layer status">
      {/* collapsed bar */}
      <button
        className="layer-strip-bar"
        onClick={() => dispatch({ type: 'SHEET_OPEN', v: !sheetOpen })}
        aria-expanded={sheetOpen}
        aria-controls="layer-sheet"
      >
        <div className="layer-nodes">
          {NODES.map((n, i) => {
            const done = activeIdx > i;
            const active = activeIdx === i;
            return (
              <React.Fragment key={n.key}>
                <div
                  className={`layer-node${done ? ' done' : active ? ' active' : ''}`}
                  aria-label={`${n.label}${done ? ' done' : active ? ' active' : ''}`}
                >
                  <div className="layer-node-dot" />
                  <span className="layer-node-label">{n.label}</span>
                </div>
                {i < NODES.length - 1 && (
                  <div className={`layer-connector${processing && active ? ' traveling' : done ? ' done' : ''}`}>
                    <div className="layer-connector-line" />
                    {processing && active && <div className="layer-traveling-dot" />}
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
        <div className="layer-strip-meta">
          {demoRunning && <span className="call-badge">Scripted demo</span>}
          {fixtureNotice && <span className="trace-warning">Using demo data</span>}
          {slowSource && <span className="trace-warning">Slow source</span>}
          <span className="layer-strip-text">
            {resolutionStage && resolutionStartedAt !== null
              ? 'Finding your location · ' + ((Date.now() - resolutionStartedAt) / 1000).toFixed(1) + ' s'
              : text || 'Tap the mic or run the demo.'}
          </span>
          <ChevronUp size={14} strokeWidth={1.75} style={{ opacity: 0.5, transform: sheetOpen ? 'rotate(180deg)' : undefined }} />
        </div>
        {toastDismissed && hasToast && (
          <span
            role="button"
            tabIndex={0}
            className="layer-toast-pill"
            onClick={(e) => { e.stopPropagation(); dispatch({ type: 'OPEN_MAP_SHEET' }); }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                e.stopPropagation();
                dispatch({ type: 'OPEN_MAP_SHEET' });
              }
            }}
          >
            <MapPin size={12} strokeWidth={1.75} />
            {callT.toastDismiss}
          </span>
        )}
      </button>

      {/* expanded sheet */}
      {sheetOpen && (
        <div id="layer-sheet" className="layer-sheet" role="dialog" aria-modal="false" aria-label="Layer details">
          <div className="layer-sheet-tabs" role="tablist">
            {(['trace', 'connect'] as const).map(tab => (
              <button
                key={tab}
                className={`layer-tab-btn${sheetTab === tab ? ' active' : ''}`}
                role="tab"
                aria-selected={sheetTab === tab}
                onClick={() => dispatch({ type: 'SHEET_TAB', v: tab })}
              >
                {tab === 'trace' ? 'Trace' : 'How it connects'}
              </button>
            ))}
          </div>

          {sheetTab === 'trace' && (
            <div className="layer-trace" role="tabpanel">
              {trace.length === 0 ? (
                <p className="text-muted text-sm" style={{ padding: '12px 0' }}>No trace yet. Send an utterance first.</p>
              ) : (
                <table className="trace-table">
                  <thead>
                    <tr><th>Step</th><th>ms</th><th>Detail</th></tr>
                  </thead>
                  <tbody>
                    {trace.map((row, i) => (
                      <tr key={i}>
                        <td>{row.step}</td>
                        <td className="trace-ms">{row.ms.toFixed(1)}</td>
                        <td>
                          {row.detail ?? '—'}
                          {row.data && (
                            <details className="trace-data">
                              <summary>Inspect</summary>
                              <pre>{JSON.stringify(row.data, null, 2)}</pre>
                            </details>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {fixtureNotice && <p className="trace-warning-sheet">Using demo data for this location result.</p>}
              {slowSource && (
                <p className="trace-warning-sheet">
                  A map source was slow or unavailable. The trace shows its status and any fallback used.
                </p>
              )}
              {pin && (
                <div className="trace-map-wrap">
                  <MapView
                    pin={{ lat: pin.lat, lng: pin.lng, radius_m: pin.radius_m }}
                    constraints={pin.constraints ?? []}
                    candidates={pin.candidates ?? []}
                    driverPos={pin.driverPos}
                    routeCoords={pin.routeCoords}
                  />
                </div>
              )}
            </div>
          )}

          {sheetTab === 'connect' && (
            <div className="layer-connect" role="tabpanel">
              <ConnectDiagram />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ConnectDiagram() {
  const [view, setView] = useState<'today' | 'next'>('today');
  return (
    <div className="connect-diagram">
      <div className="connect-tabs">
        <button className={`connect-tab${view === 'today' ? ' active' : ''}`} onClick={() => setView('today')}>
          Today (this prototype)
        </button>
        <button className={`connect-tab${view === 'next' ? ' active' : ''}`} onClick={() => setView('next')}>
          Next (live calls)
        </button>
      </div>
      {view === 'today' ? (
        <svg className="connect-svg" viewBox="0 0 320 80" aria-label="Architecture diagram: today">
          <rect x="2" y="20" width="80" height="40" rx="8" fill="var(--surface)" stroke="var(--border)" strokeWidth="1.5" />
          <text x="42" y="43" textAnchor="middle" className="svg-label">Customer face</text>
          <rect x="120" y="20" width="80" height="40" rx="8" fill="var(--accent)" opacity="0.15" stroke="var(--accent)" strokeWidth="1.5" />
          <text x="160" y="43" textAnchor="middle" className="svg-label svg-accent">Pata Bolo layer</text>
          <rect x="238" y="20" width="80" height="40" rx="8" fill="var(--ink)" stroke="var(--border)" strokeWidth="1.5" />
          <text x="278" y="43" textAnchor="middle" className="svg-label svg-light">Driver face</text>
          <line x1="82" y1="40" x2="120" y2="40" stroke="var(--border)" strokeWidth="1.5" />
          <line x1="200" y1="40" x2="238" y2="40" stroke="var(--border)" strokeWidth="1.5" />
        </svg>
      ) : (
        <>
          <svg className="connect-svg" viewBox="0 0 320 100" aria-label="Architecture diagram: next (planned)">
            <rect x="2" y="30" width="60" height="40" rx="8" fill="var(--surface)" stroke="var(--border)" strokeWidth="1.5" />
            <text x="32" y="48" textAnchor="middle" className="svg-label">Customer</text>
            <text x="32" y="62" textAnchor="middle" className="svg-label">phone</text>
            <rect x="80" y="30" width="70" height="40" rx="8" fill="var(--surface)" stroke="var(--border)" strokeWidth="1.5" />
            <text x="115" y="48" textAnchor="middle" className="svg-label">Telephony</text>
            <text x="115" y="62" textAnchor="middle" className="svg-label">provider</text>
            <rect x="168" y="30" width="70" height="40" rx="8" fill="var(--accent)" opacity="0.15" stroke="var(--accent)" strokeWidth="1.5" />
            <text x="203" y="48" textAnchor="middle" className="svg-label svg-accent">Pata Bolo</text>
            <text x="203" y="62" textAnchor="middle" className="svg-label svg-accent">layer</text>
            <rect x="256" y="30" width="62" height="40" rx="8" fill="var(--ink)" stroke="var(--border)" strokeWidth="1.5" />
            <text x="287" y="48" textAnchor="middle" className="svg-label svg-light">Driver</text>
            <text x="287" y="62" textAnchor="middle" className="svg-label svg-light">phone</text>
            <line x1="62" y1="50" x2="80" y2="50" stroke="var(--border)" strokeWidth="1.5" />
            <line x1="150" y1="50" x2="168" y2="50" stroke="var(--border)" strokeWidth="1.5" />
            <line x1="238" y1="50" x2="256" y2="50" stroke="var(--border)" strokeWidth="1.5" />
          </svg>
          <p className="connect-planned-note">Planned, not implemented. An AI assistant should be disclosed on the call. Telephony provider is an option to evaluate.</p>
        </>
      )}
    </div>
  );
}

// ── Driver toast & full-screen map sheet ───────────────────────────────────

export function DriverToast({
  toast,
  onOpen,
  onDismiss,
}: {
  toast: DriverToastData;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const touchStartX = useRef<number | null>(null);
  const canOpen = typeof toast.lat === 'number' && typeof toast.lng === 'number';

  useEffect(() => {
    const t = setTimeout(onDismiss, toast.kind === 'resolved' ? 8000 : 30000);
    return () => clearTimeout(t);
  }, [toast.id, toast.kind, onDismiss]);

  const handleTouchStart = (e: React.TouchEvent) => {
    touchStartX.current = e.touches[0].clientX;
  };
  const handleTouchEnd = (e: React.TouchEvent) => {
    if (touchStartX.current === null) return;
    const dx = e.changedTouches[0].clientX - touchStartX.current;
    touchStartX.current = null;
    if (Math.abs(dx) > 50) {
      e.stopPropagation();
      onDismiss();
    }
  };

  const content = (
    <>
      <div className="driver-toast-icon" aria-hidden="true">
        <MapPin size={16} strokeWidth={1.75} />
      </div>
      <div className="driver-toast-content">
        <div className="driver-toast-title">{toast.title}</div>
        <div className="driver-toast-body">
          {toast.body}
          {typeof toast.distance_m === 'number' ? ` (${toast.distance_m} m)` : ''}
        </div>
      </div>
      <div className="driver-toast-progress" aria-hidden="true" />
    </>
  );
  return canOpen ? (
    <button
      type="button"
      className={'driver-toast' + (toast.kind === 'approximate' ? ' approximate' : '')}
      data-toast-id={toast.id}
      role="status"
      aria-live="polite"
      onClick={onOpen}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
    >
      {content}
    </button>
  ) : (
    <div className="driver-toast driver-toast-static" data-toast-id={toast.id} role="status" aria-live="polite">
      {content}
    </div>
  );
}

function formatDigipinGrouped(dp: string): string {
  const clean = dp.replace(/-/g, '');
  if (clean.length === 10) {
    return `${clean.slice(0, 3)}-${clean.slice(3, 6)}-${clean.slice(6, 10)}`;
  }
  return dp;
}

export function MapSheet({
  toast,
  pin,
  driverPos,
  driverLang,
  onClose,
  onUtterance,
}: {
  toast: DriverToastData;
  pin: PinResult | null;
  driverPos: { lat: number; lng: number } | null;
  driverLang: Lang;
  onClose: () => void;
  onUtterance: (text: string, speaker: Face) => Promise<void>;
}) {
  const [copiedLink, setCopiedLink] = useState(false);
  const callT = TRANSLATIONS[driverLang].call;
  if (typeof toast.lat !== 'number' || typeof toast.lng !== 'number') return null;
  const mapsUrl = 'https://www.google.com/maps/search/?api=1&query=' + toast.lat + ',' + toast.lng;
  const sharePath = toast.link || (toast.digipin ? '/d/' + encodeURIComponent(toast.digipin) : '');

  const handleCopyLink = async () => {
    if (!sharePath) return;
    const fullUrl = `${window.location.origin}${sharePath}`;
    await navigator.clipboard?.writeText(fullUrl).catch(() => {});
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2000);
  };

  return (
    <div className="map-sheet" role="dialog" aria-modal="true" aria-label={callT.mapSheetTitle}>
      <div className="map-sheet-header">
        <h2 className="map-sheet-title">{toast.title || callT.mapSheetTitle}</h2>
        <button className="map-sheet-close" onClick={onClose} aria-label={callT.close}>
          <X size={20} strokeWidth={1.75} />
        </button>
      </div>

      <div className="map-sheet-map">
        <MapView
          pin={{ lat: toast.lat, lng: toast.lng, radius_m: toast.radius_m ?? 25 }}
          constraints={toast.constraints ?? pin?.constraints ?? []}
          candidates={toast.candidates ?? pin?.candidates ?? []}
          driverPos={driverPos ?? undefined}
          routeCoords={toast.guide?.route_coords ?? pin?.routeCoords}
        />
      </div>

      <div className="map-sheet-body">
        {toast.digipin ? (
          <div className="map-sheet-digipin-row">
            <div>
              <div className="call-pin-label">DIGIPIN</div>
              <div className="map-sheet-digipin">{formatDigipinGrouped(toast.digipin)}</div>
            </div>
            <div style={{ minWidth: 110 }}>
              <div className="call-pin-label">{TRANSLATIONS[driverLang].confidence}</div>
              <ConfBar c={toast.confidence ?? 0} />
            </div>
          </div>
        ) : (
          <div className="call-pin-label">Approximate GPS location · ±{Math.round(toast.radius_m ?? 25)} m</div>
        )}

        <p className="text-sm" style={{ marginTop: 8, color: 'var(--ink)' }}>{toast.body}</p>

        {(toast.candidates ?? pin?.candidates)?.length ? (
          <details className="map-sheet-why">
            <summary>{callT.whyThisPin}</summary>
            <ul style={{ marginTop: 6, paddingLeft: 16 }}>
              {(toast.candidates ?? pin?.candidates ?? []).slice(0, 10).map((c, idx) => (
                <li key={idx}>
                  {c.chosen ? 'Chosen: ' : ''}{c.name} ({Math.round(c.score * 100)}%)
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        <div className="map-sheet-actions">
          <a
            href={mapsUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-primary"
          >
            <Navigation size={15} strokeWidth={1.75} />
            {callT.openInMaps}
          </a>
          {sharePath && (
            <button type="button" className="btn btn-secondary" onClick={handleCopyLink}>
              {copiedLink ? <Check size={15} strokeWidth={1.75} /> : <Copy size={15} strokeWidth={1.75} />}
              {copiedLink ? TRANSLATIONS[driverLang].copied : callT.copyLink}
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => { onClose(); onUtterance('Phir se bolo, samajh nahin aaya', 'driver'); }}
          >
            {callT.phirSeBolo}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => { onClose(); onUtterance('Pahunch gaya', 'driver'); }}
          >
            {callT.pahunchGaya}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Bubble ─────────────────────────────────────────────────────────────────

function SpeechBubble({ b, isSelf }: { b: Bubble; isSelf: boolean }) {
  return (
    <div className={`call-bubble${isSelf ? ' self' : ' other'}`}>
      <div className="call-bubble-text">{b.text}</div>
      <div className="call-bubble-meta">
        <span className="call-bubble-lang">{LANG_LABELS[b.lang]}</span>
        {b.intent && b.intent !== 'OTHER' && <span className="call-bubble-intent">{b.intent.toLowerCase().replace(/_/g, ' ')}</span>}
      </div>
    </div>
  );
}

// ── Customer face ──────────────────────────────────────────────────────────

function CustomerFace({
  state, dispatch, onUtterance, onFlip,
}: {
  state: CallState;
  dispatch: React.Dispatch<Action>;
  onUtterance: (text: string, selectedPin?: GPS, selectedName?: string) => Promise<void>;
  onFlip: () => void;
}) {
  const [inputText, setInputText] = useState('');
  const [showType, setShowType] = useState(false);
  const [micActive, setMicActive] = useState(false);
  const sttRef = useRef<STTSession | null>(null);
  const bubbleEndRef = useRef<HTMLDivElement>(null);

  const customerBubbles = state.bubbles.filter(b => b.speaker === 'customer' || b.speaker === 'driver');

  useEffect(() => {
    bubbleEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [state.bubbles.length]);

  

  const startMic = useCallback(async () => {
    if (micActive || state.isSpeaking) return;
    dispatch({ type: 'SET_LAYER', status: 'heard', text: 'Listening…' });
    setMicActive(true);
    const session = new STTSession(state.customerLang, false);
    sttRef.current = session;
    await session.start({
      onStart: () => {},
      onEnd: () => { setMicActive(false); sttRef.current = null; },
      onError: () => { setMicActive(false); sttRef.current = null; },
      onResult: async (result) => {
        if (result.final && result.transcript.trim()) {
          setMicActive(false);
          sttRef.current = null;
          await onUtterance(result.transcript);
        }
      },
    });
  }, [micActive, state.isSpeaking, state.customerLang, dispatch, onUtterance]);

  const stopMic = useCallback(() => {
    sttRef.current?.stop();
    sttRef.current = null;
    setMicActive(false);
  }, []);

  const sendText = async () => {
    const t = inputText.trim();
    if (!t) return;
    setInputText('');
    await onUtterance(t);
  };

  const examplePhrase = 'Near a bank and behind a temple';

  return (
    <div className="call-face call-face-customer">
      {/* header */}
      <div className="call-face-header">
        <div>
          <div className="call-contact-name">Driver Ramesh</div>
          <div className="call-ai-label">Pata Bolo (AI) is helping on this call</div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <LangPicker
            value={state.customerLang}
            onChange={l => dispatch({ type: 'SET_CUSTOMER_LANG', lang: l })}
            label="Customer language"
          />
          <button className="call-flip-btn" onClick={onFlip} aria-label="Flip phone view">
            <Phone size={16} strokeWidth={1.75} />
          </button>
        </div>
      </div>

      {state.resolutionStage && state.resolutionStartedAt !== null && (
        <div className="call-resolution-progress" role="status" aria-live="polite">
          <div className="call-resolution-heading">
            Finding your location · {((Date.now() - state.resolutionStartedAt) / 1000).toFixed(1)} s
          </div>
          <div className="call-resolution-steps">
            {([
              ['understanding', 'Understanding your words'],
              ['searching', 'Checking nearby places'],
              ['placing', 'Preparing the pin'],
            ] as const).map(([key, label]) => (
              <span
                key={key}
                className={'call-resolution-step' + (state.resolutionStage === key ? ' active' : '')}
              >
                {label}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* banner when auto-follow is off and driver received a location */}
      {!state.autoFollow && state.driverToast && (
        <button
          type="button"
          className="driver-toast-banner"
          role="status"
          aria-live="polite"
          onClick={() => {
            dispatch({ type: 'FLIP', face: 'driver', manual: true });
            dispatch({ type: 'OPEN_MAP_SHEET' });
          }}
        >
          <MapPin size={16} strokeWidth={1.75} style={{ color: 'var(--accent)', flexShrink: 0 }} />
          <span>{TRANSLATIONS[state.customerLang].call.toastReceivedBanner}</span>
        </button>
      )}

      {/* bubbles */}
      <div className="call-bubbles" role="log" aria-label="Conversation">
        {customerBubbles.length === 0 && (
          <div className="call-empty">
            <p className="text-muted text-sm">Say where you are. For example:</p>
            <button
              className="call-example-phrase"
              onClick={() => onUtterance(examplePhrase)}
            >
              "{examplePhrase}"
            </button>
          </div>
        )}
        {customerBubbles.map(b => (
          <SpeechBubble key={b.id} b={b} isSelf={b.speaker === 'customer'} />
        ))}
        <div ref={bubbleEndRef} />
      </div>

      {state.customerFallback && (
        <section className="call-customer-fallback" aria-label="Choose a nearby location">
          <div className="call-customer-fallback-title">Tap the map or choose a nearby match</div>
          {(() => {
            const center = state.customerFallback?.gps ?? state.customerFallback?.candidates[0];
            return center ? (
              <div className="call-customer-fallback-map">
                <MapView
                  pin={{ lat: center.lat, lng: center.lng, radius_m: state.customerFallback?.gps?.acc ?? 25 }}
                  constraints={[]}
                  candidates={state.customerFallback?.candidates ?? []}
                  onMapClick={(lat, lng) => {
                    void onUtterance('Use this map point', { lat, lng, acc: 25 }, 'Map selection');
                  }}
                />
              </div>
            ) : (
              <p className="text-muted text-sm">A map point needs a location fix. You can still choose an option below.</p>
            );
          })()}
          {!!state.customerFallback.candidates.length && (
            <div className="call-customer-options">
              {state.customerFallback.candidates.slice(0, 5).map((candidate, index) => (
                <button
                  type="button"
                  className="call-customer-option"
                  key={candidate.name + '-' + index}
                  onClick={() => void onUtterance(
                    'Use nearby place ' + candidate.name,
                    { lat: candidate.lat, lng: candidate.lng, acc: 25 },
                    candidate.name,
                  )}
                >
                  {candidate.name}
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* pin result */}
      {state.pin && (
        <PinResultCard
          pin={state.pin}
          dispatch={dispatch}
          copied={state.copied}
          customerLang={state.customerLang}
          onCorrect={() => {
            dispatch({ type: 'SET_PIN', pin: null });
            void onUtterance('Nahi, yeh sahi nahi hai');
          }}
        />
      )}

      {/* mic / TTS indicator */}
      {state.isSpeaking ? (
        <div className="call-speaking-indicator" role="status" aria-live="polite">
          <Volume2 size={18} strokeWidth={1.75} />
          <span>Pata Bolo is speaking</span>
        </div>
      ) : (
        <div className="call-mic-area">
          <button
            className={`call-mic-btn${micActive ? ' active' : ''}`}
            onPointerDown={startMic}
            onPointerUp={stopMic}
            aria-label={micActive ? 'Stop recording' : 'Hold to speak'}
            aria-pressed={micActive}
            style={{}}
          >
            <div className="call-mic-ring" />
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              <rect x="9" y="2" width="6" height="13" rx="3" />
              <path d="M5 10a7 7 0 0 0 14 0" />
              <line x1="12" y1="17" x2="12" y2="22" />
              <line x1="8" y1="22" x2="16" y2="22" />
            </svg>
          </button>
          <span className="call-mic-hint">{micActive ? 'Listening…' : 'Hold to speak'}</span>
        </div>
      )}

      {/* type instead */}
      {!showType && (
        <button className="call-text-link" onClick={() => setShowType(true)}>Type instead</button>
      )}
      {showType && (
        <div className="call-type-row">
          <input
            className="call-type-input"
            value={inputText}
            onChange={e => setInputText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') sendText(); }}
            placeholder="Type your location…"
            aria-label="Type your location"
          />
          <button className="btn btn-primary call-send-btn" onClick={sendText} disabled={!inputText.trim()}>
            Send
          </button>
        </div>
      )}
    </div>
  );
}

function PinResultCard({
  pin, dispatch, copied, customerLang, onCorrect,
}: {
  pin: PinResult;
  dispatch: React.Dispatch<Action>;
  copied: boolean;
  customerLang: Lang;
  onCorrect: () => void;
}) {
  const handleCopy = useCallback(async () => {
    await navigator.clipboard.writeText(pin.digipin).catch(() => {});
    dispatch({ type: 'COPIED' });
    setTimeout(() => dispatch({ type: 'COPIED' }), 2000);
  }, [pin.digipin, dispatch]);

  const handleDriverLink = useCallback(async () => {
    try {
      const result = await api.signLink(pin.digipin, customerLang);
      window.open(result.url, '_blank', 'noopener');
    } catch {
      window.open(`/d/${encodeURIComponent(pin.digipin)}?l=${customerLang}`, '_blank', 'noopener');
    }
  }, [pin.digipin, customerLang]);

  return (
    <div className="call-pin-card">
      <div className="call-pin-row">
        <div>
          <div className="call-pin-label">DIGIPIN</div>
          <div className="call-pin-value">{pin.digipin}</div>
        </div>
        <button
          className="call-copy-btn"
          onClick={handleCopy}
          aria-label="Copy DIGIPIN"
        >
          {copied ? <Check size={15} strokeWidth={1.75} /> : <Copy size={15} strokeWidth={1.75} />}
        </button>
      </div>
      <ConfBar c={pin.confidence} />
      <div className="call-pin-sent">
        {pin.confirmed ? 'Sent to driver' : 'Confirm this location'}
      </div>
      <div className="call-pin-actions">
        <button className="call-text-link" onClick={onCorrect}>
          Not right?
        </button>
        {pin.confirmed && (
          <button className="call-text-link" onClick={handleDriverLink}>
            <ExternalLink size={13} strokeWidth={1.75} style={{ marginRight: 4, verticalAlign: -2 }} />
            Use a real second phone
          </button>
        )}
      </div>
      {pin.confirmed && <p className="call-pin-privacy">Anyone with this link can see this location.</p>}
    </div>
  );
}

// ── Driver face ────────────────────────────────────────────────────────────

function DriverFace({
  state, dispatch, onUtterance, onFlip,
}: {
  state: CallState;
  dispatch: React.Dispatch<Action>;
  onUtterance: (text: string, speaker: Face) => Promise<void>;
  onFlip: () => void;
}) {
  const [micActive, setMicActive] = useState(false);
  const sttRef = useRef<STTSession | null>(null);

  const driverBubbles = state.bubbles.filter(b => b.speaker === 'driver');
  const lastAction = driverBubbles[driverBubbles.length - 1];

  const startDriverMic = useCallback(async () => {
    if (micActive || state.isSpeaking) return;
    setMicActive(true);
    const session = new STTSession(state.driverLang, false);
    sttRef.current = session;
    await session.start({
      onStart: () => {},
      onEnd: () => { setMicActive(false); sttRef.current = null; },
      onError: () => { setMicActive(false); sttRef.current = null; },
      onResult: async (result) => {
        if (result.final && result.transcript.trim()) {
          setMicActive(false);
          sttRef.current = null;
          await onUtterance(result.transcript, 'driver');
        }
      },
    });
  }, [micActive, state.isSpeaking, state.driverLang, onUtterance]);

  const stopDriverMic = useCallback(() => {
    sttRef.current?.stop();
    sttRef.current = null;
    setMicActive(false);
  }, []);

  const mapPin = state.pin ? { lat: state.pin.lat, lng: state.pin.lng, radius_m: state.pin.radius_m } : null;

  return (
    <div className="call-face call-face-driver">
      {/* header */}
      <div className="call-face-header call-face-header-dark">
        <div>
          <div className="call-contact-name call-contact-name-light">Customer Asha</div>
          <div className="call-ai-label call-ai-label-muted">Pata Bolo (AI) is helping on this call</div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <LangPicker
            value={state.driverLang}
            onChange={l => dispatch({ type: 'SET_DRIVER_LANG', lang: l })}
            label="Driver language"
          />
          <button className="call-flip-btn call-flip-btn-light" onClick={onFlip} aria-label="Flip phone view">
            <Phone size={16} strokeWidth={1.75} />
          </button>
        </div>
      </div>

      {/* driver location toast (never rendered on customer face) */}
      {state.driverToast && (
        <DriverToast
          toast={state.driverToast}
          onOpen={() => dispatch({ type: 'OPEN_MAP_SHEET' })}
          onDismiss={() => dispatch({ type: 'DISMISS_TOAST' })}
        />
      )}

      {/* asking customer status when driver asked and no pin yet */}
      {state.askingCustomer && !state.driverToast && (
        <div className="call-driver-asking" role="status" aria-live="polite">
          {TRANSLATIONS[state.driverLang].call.askingCustomer}
        </div>
      )}

      {/* map */}
      <div className="call-driver-map">
        {mapPin ? (
          <MapView
            pin={mapPin}
            constraints={state.pin?.constraints ?? []}
            candidates={state.pin?.candidates ?? []}
            driverPos={state.driverPos ?? undefined}
            onDriverDrag={(lat, lng) => dispatch({ type: 'SET_DRIVER_POS', pos: { lat, lng } })}
            routeCoords={state.pin?.routeCoords}
          />
        ) : (
          <div className="call-driver-map-empty">
            <MapPin size={28} strokeWidth={1.75} style={{ color: 'var(--muted)', marginBottom: 8 }} />
            <span className="text-muted text-sm">Customer location will appear here</span>
          </div>
        )}
      </div>

      {/* instruction */}
      {lastAction && (
        <div className="call-driver-instruction" aria-live="polite">
          {lastAction.text}
        </div>
      )}

      {/* driver actions */}
      <div className="call-driver-actions">
        <button
          className="call-driver-btn"
          onClick={() => onUtterance('Phir se bolo, samajh nahin aaya', 'driver')}
        >
          Phir se bolo
        </button>
        <button
          className="call-driver-btn call-driver-btn-arrived"
          onClick={() => onUtterance('Pahunch gaya', 'driver')}
        >
          Pahunch gaya
        </button>
        <button
          className={`call-driver-btn call-driver-btn-mic${micActive ? ' active' : ''}`}
          onPointerDown={startDriverMic}
          onPointerUp={stopDriverMic}
          aria-label={micActive ? 'Stop' : 'Ask or update'}
          aria-pressed={micActive}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
            <rect x="9" y="2" width="6" height="13" rx="3" />
            <path d="M5 10a7 7 0 0 0 14 0" />
            <line x1="12" y1="17" x2="12" y2="22" />
            <line x1="8" y1="22" x2="16" y2="22" />
          </svg>
          {micActive ? 'Listening…' : 'Ask or update'}
        </button>
      </div>

      {/* translation line */}
      {driverBubbles.length > 0 && (
        <div className="call-translation-line">
          Customer ({LANG_LABELS[state.customerLang]}): {state.bubbles.filter(b => b.speaker === 'customer').slice(-1)[0]?.text ?? '…'}
        </div>
      )}
    </div>
  );
}

// ── Replay bar ────────────────────────────────────────────────────────────

function ReplayBar({
  events, idx, speed, replaying, dispatch,
}: {
  events: ReplayEvent[];
  idx: number;
  speed: 1 | 2;
  replaying: boolean;
  dispatch: React.Dispatch<Action>;
}) {
  if (events.length === 0) return null;
  return (
    <div className="call-replay-bar">
      <button
        className="call-text-link"
        onClick={() => dispatch({ type: 'SET_REPLAYING', v: !replaying })}
        aria-label={replaying ? 'Pause replay' : 'Play replay'}
      >
        {replaying ? 'Pause' : 'Replay'}
      </button>
      <input
        type="range"
        min={0}
        max={events.length - 1}
        value={idx}
        onChange={e => dispatch({ type: 'REPLAY_SEEK', idx: Number(e.target.value) })}
        className="call-replay-scrubber"
        aria-label="Call replay timeline"
        aria-valuetext={`Event ${idx + 1} of ${events.length}: ${events[idx]?.text ?? ''}`}
      />
      <button
        className="call-text-link"
        onClick={() => dispatch({ type: 'REPLAY_SPEED', v: speed === 1 ? 2 : 1 })}
        aria-label={`Playback speed ${speed}x`}
      >
        {speed}×
      </button>
    </div>
  );
}

// ── Flip card ─────────────────────────────────────────────────────────────

function FlipCard({
  face, state, dispatch, onCustomerUtterance, onDriverUtterance,
}: {
  face: Face;
  state: CallState;
  dispatch: React.Dispatch<Action>;
  onCustomerUtterance: (text: string, selectedPin?: GPS, selectedName?: string) => Promise<void>;
  onDriverUtterance: (text: string, speaker: Face) => Promise<void>;
}) {
  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const touchStartX = useRef<number | null>(null);

  const handleTouchStart = (e: React.TouchEvent) => {
    touchStartX.current = e.touches[0].clientX;
  };
  const handleTouchEnd = (e: React.TouchEvent) => {
    if (touchStartX.current === null) return;
    const dx = e.changedTouches[0].clientX - touchStartX.current;
    touchStartX.current = null;
    if (Math.abs(dx) > 50) {
      dispatch({ type: 'FLIP', face: dx < 0 ? 'driver' : 'customer', manual: true });
    }
  };

  const flipTo = (f: Face) => dispatch({ type: 'FLIP', face: f, manual: true });

  return (
    <div
      className={`call-flipcard-scene${prefersReduced ? ' reduced' : ''}`}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
    >
      <div
        className={`call-flipcard${face === 'driver' ? ' flipped' : ''}`}
        style={{ transition: prefersReduced ? 'opacity 150ms' : 'transform 450ms ease-out' }}
      >
        <div className="call-flipcard-face call-flipcard-front" aria-hidden={face !== 'customer'} {...(face !== 'customer' ? { inert: '' } : {})}>
          <CustomerFace state={state} dispatch={dispatch} onUtterance={onCustomerUtterance} onFlip={() => flipTo('driver')} />
        </div>
        <div className="call-flipcard-face call-flipcard-back" aria-hidden={face !== 'driver'} {...(face !== 'driver' ? { inert: '' } : {})}>
          <DriverFace state={state} dispatch={dispatch} onUtterance={onDriverUtterance} onFlip={() => flipTo('customer')} />
        </div>
      </div>
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────

export default function CallPage({
  onOpenSettings,
  onOpenMemory,
  onSOS,
}: {
  onOpenSettings?: () => void;
  onOpenMemory?: () => void;
  onSOS?: () => void;
} = {}) {
  const [state, dispatch] = useReducer(reducer, initState);
  const [searchParams] = useSearchParams();
  const pitchMode = searchParams.get('pitch') === '1';
  const { lang } = useContext(LangContext);
  const liveRegionRef = useRef<HTMLDivElement>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const pendingToastIdRef = useRef<string | null>(null);
  const [liveGps, setLiveGps] = useState<GPS | null>(null);

  // Keep the customer's live fix fresh; the resolver queries for each spoken landmark.
  useEffect(() => {
    if (!('geolocation' in navigator)) return;
    const onFix = (pos: GeolocationPosition) => {
      const fix: GPS = {
        lat: pos.coords.latitude,
        lng: pos.coords.longitude,
        acc: pos.coords.accuracy,
      };
      setLiveGps(fix);
    };
    navigator.geolocation.getCurrentPosition(onFix, () => {}, {
      enableHighAccuracy: true,
      timeout: 8000,
    });
    const wid = navigator.geolocation.watchPosition(onFix, () => {}, {
      enableHighAccuracy: true,
      maximumAge: 15000,
    });
    return () => navigator.geolocation.clearWatch(wid);
  }, []);

  // Timer
  useEffect(() => {
    timerRef.current = setInterval(() => dispatch({ type: 'TICK' }), 1000);
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, []);

  // Screen wake lock (pitch mode)
  useEffect(() => {
    if (!pitchMode) return;
    let wakeLock: WakeLockSentinel | null = null;
    navigator.wakeLock?.request('screen').then(wl => { wakeLock = wl; }).catch(() => {});
    return () => { wakeLock?.release().catch(() => {}); };
  }, [pitchMode]);

  // Announce flips
  useEffect(() => {
    if (liveRegionRef.current) {
      liveRegionRef.current.textContent =
        state.face === 'driver' ? 'Showing the driver\'s phone' : 'Showing the customer\'s phone';
    }
  }, [state.face]);

  // Replay
  useEffect(() => {
    if (!state.replaying || state.replayEvents.length === 0) return;
    if (state.replayIdx >= state.replayEvents.length) {
      dispatch({ type: 'SET_REPLAYING', v: false });
      return;
    }
    const delay = state.replaySpeed === 2 ? 750 : 1500;
    const t = setTimeout(() => {
      dispatch({ type: 'REPLAY_SEEK', idx: state.replayIdx + 1 });
    }, delay);
    return () => clearTimeout(t);
  }, [state.replaying, state.replayIdx, state.replaySpeed, state.replayEvents.length]);

  // ── Core utterance handler ──────────────────────────────────────────────

  const ensureCallId = useCallback(async (): Promise<string> => {
    if (state.callId) return state.callId;
    const res = await api.createCall(state.customerLang, state.driverLang, liveGps);
    dispatch({ type: 'SET_CALL_ID', id: res.call_id });
    return res.call_id;
  }, [state.callId, state.customerLang, state.driverLang, liveGps]);

  const applyResult = useCallback((res: CallUtteranceResponse, speaker: Face, text: string, speechLang: Lang) => {
    if (speaker === 'customer' && res.intent === 'LOCATE_CUSTOMER') {
      dispatch({ type: 'SET_PIN', pin: null });
    }
    if (speaker === 'customer' && res.status === 'slow_source') {
      dispatch({
        type: 'SET_CUSTOMER_FALLBACK',
        fallback: { gps: liveGps, candidates: res.candidates ?? [] },
      });
    }
    dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-${speaker}`, speaker, text, lang: speechLang, intent: res.intent } });
    dispatch({ type: 'SET_LAYER', status: 'heard', text: `Intent: ${res.intent}`, trace: res.trace });

    // Record for replay
    const evt: ReplayEvent = { ts: Date.now(), speaker, text, intent: res.intent, actions: res.actions, trace: res.trace };
    dispatch({ type: 'SET_REPLAY', events: [...state.replayEvents, evt] });

    // Apply actions
    const hasNotify = (res.actions ?? []).some(a => a.kind === 'notify' && a.to === 'driver');
    for (const action of res.actions ?? []) {
      if (action.kind === 'show' && action.payload?.digipin) {
        dispatch({ type: 'SET_CUSTOMER_FALLBACK', fallback: null });
        // pin result
        const driverAct = res.actions?.find(a => a.to === 'driver' && (a.kind === 'speak' || a.kind === 'notify'));
        const guide = driverAct?.payload?.guide;
        const resultPin = action.payload.pin ?? res.pin;
        if (!resultPin) continue;
        dispatch({
          type: 'SET_PIN',
          pin: {
            digipin: action.payload.digipin,
            confidence: action.payload.confidence ?? res.confidence ?? 0.7,
            confirmed: hasNotify || action.payload.confirmed === true,
            lat: resultPin.lat,
            lng: resultPin.lng,
            radius_m: resultPin.radius_m,
            driverInstruction: driverAct?.text,
            driverLang: state.driverLang,
            routeCoords: guide?.route_coords,
            driverPos: state.driverPos ?? undefined,
            candidates: action.payload.candidates ?? res.candidates ?? [],
            constraints: action.payload.constraints ?? res.constraints ?? [],
          },
        });
        dispatch({ type: 'SET_LAYER', status: 'delivered', text: `Pin placed: ${action.payload.digipin}`, trace: res.trace });
        if (!hasNotify) {
          dispatch({ type: 'AUTO_FLIP', face: 'customer' });
        }

        // Add driver bubble with instruction
        if (driverAct && driverAct.text) {
          dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-drv`, speaker: 'driver', text: driverAct.text, lang: state.driverLang } });
        }
      } else if (action.kind === 'notify' && action.to === 'driver') {
        const p = action.payload || {};
        if (typeof p.lat !== 'number' || typeof p.lng !== 'number' ||
            typeof p.radius_m !== 'number' || typeof p.digipin !== 'string' || !p.digipin) continue;
        dispatch({
          type: 'SET_PIN',
          pin: {
            digipin: p.digipin,
            confidence: p.confidence ?? res.confidence ?? 0.7,
            confirmed: true,
            lat: p.lat,
            lng: p.lng,
            radius_m: p.radius_m,
            driverInstruction: p.body || action.text,
            driverLang: state.driverLang,
            routeCoords: p.guide?.route_coords,
            driverPos: state.driverPos ?? undefined,
            candidates: p.candidates ?? res.candidates ?? [],
            constraints: p.constraints ?? res.constraints ?? [],
          },
        });
        // Flip to driver face first (respecting 1.2 s dwell), then show toast
        dispatch({ type: 'AUTO_FLIP', face: 'driver' });
        dispatch({
          type: 'SET_DRIVER_TOAST',
          toast: {
            id: pendingToastIdRef.current ?? 'location-' + Date.now(),
            kind: 'resolved',
            title: p.title || `${state.customerLang.toUpperCase()} location`,
            body: p.body || action.text,
            distance_m: p.distance_m ?? null,
            lat: p.lat,
            lng: p.lng,
            radius_m: p.radius_m,
            digipin: p.digipin,
            confidence: p.confidence ?? res.confidence ?? 0.7,
            link: p.link ?? `/d/${encodeURIComponent(p.digipin)}`,
            guide: p.guide,
            place_name: p.place_name,
            relation_phrase: p.relation_phrase,
            candidates: p.candidates ?? res.candidates ?? [],
            constraints: p.constraints ?? res.constraints ?? [],
          },
        });
        pendingToastIdRef.current = null;
        dispatch({ type: 'SET_LAYER', status: 'delivered', text: p.body || action.text, trace: res.trace });
        if (typeof navigator !== 'undefined' && navigator.vibrate) {
          navigator.vibrate([80, 40, 80]);
        }
        if (action.text) {
          dispatch({ type: 'SET_SPEAKING', v: true });
          speak(action.text, state.driverLang, () => dispatch({ type: 'SET_SPEAKING', v: false }));
        }
      } else if (action.kind === 'ask' && action.to === 'customer') {
        dispatch({ type: 'AUTO_FLIP', face: 'customer' });
        const p = action.payload || {};
        if (p.map_fallback) {
          dispatch({ type: 'SET_PIN', pin: null });
          dispatch({
            type: 'SET_CUSTOMER_FALLBACK',
            fallback: {
              gps: p.gps ?? liveGps,
              candidates: p.candidates ?? res.candidates ?? [],
            },
          });
        }
        if (p.pin && typeof p.pin.lat === 'number' && typeof p.pin.lng === 'number' &&
            typeof p.pin.radius_m === 'number' && typeof p.digipin === 'string') {
          dispatch({
            type: 'SET_PIN',
            pin: {
              digipin: p.digipin,
              confidence: p.confidence ?? res.confidence ?? 0.0,
              confirmed: false,
              lat: p.pin.lat,
              lng: p.pin.lng,
              radius_m: p.pin.radius_m,
              driverLang: state.driverLang,
              candidates: p.candidates ?? res.candidates ?? [],
              constraints: p.constraints ?? res.constraints ?? [],
            },
          });
        }
        if (action.text) {
          dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-ask`, speaker: 'driver', text: action.text, lang: state.customerLang } });
          dispatch({ type: 'SET_SPEAKING', v: true });
          speak(action.text, state.customerLang, () => dispatch({ type: 'SET_SPEAKING', v: false }));
        }
      } else if (action.kind === 'speak' && action.to === 'customer') {
        dispatch({ type: 'AUTO_FLIP', face: 'customer' });
        dispatch({ type: 'SET_SPEAKING', v: true });
        speak(action.text, speechLang, () => dispatch({ type: 'SET_SPEAKING', v: false }));
      } else if (action.kind === 'speak' && action.to === 'driver') {
        if (action.payload?.asking_customer) {
          const id = 'location-' + Date.now();
          pendingToastIdRef.current = id;
          dispatch({ type: 'SET_ASKING_CUSTOMER', v: true, id, text: action.text });
        } else {
          dispatch({ type: 'AUTO_FLIP', face: 'driver' });
          dispatch({ type: 'SET_LAYER', status: 'delivered', text: action.text, trace: res.trace });
          dispatch({ type: 'SET_SPEAKING', v: true });
          speak(action.text, state.driverLang, () => dispatch({ type: 'SET_SPEAKING', v: false }));
        }
      } else if (action.kind === 'noop') {
        if (action.payload?.stub && action.text) {
          dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-stub`, speaker: 'customer', text: action.text, lang: state.customerLang } });
          dispatch({ type: 'SET_LAYER', status: 'idle', text: action.text, trace: res.trace });
        } else {
          dispatch({ type: 'SET_LAYER', status: 'idle', text: 'Small talk heard — no action needed.', trace: res.trace });
        }
      }
    }
  }, [state.replayEvents, state.driverPos, state.driverLang, state.customerLang, liveGps]);

  const sendUtterance = useCallback(async (
    text: string,
    speaker: Face = 'customer',
    selectedPin?: GPS,
    selectedName?: string,
  ) => {
    const speechLang = speaker === 'customer' ? state.customerLang : state.driverLang;
    dispatch({ type: 'SET_LAYER', status: 'heard', text: `Heard: "${text.slice(0, 40)}…"` });
    dispatch({ type: 'AUTO_FLIP', face: speaker });
    const customerGps = selectedPin ?? liveGps;
    const showApproximate = speaker === 'customer' && (
      Boolean(selectedPin) || Boolean(liveGps && liveGps.acc <= 100)
    );
    if (speaker === 'customer') {
      dispatch({ type: 'SET_RESOLUTION_STAGE', stage: 'understanding' });
      dispatch({ type: 'SET_CUSTOMER_FALLBACK', fallback: null });
    }
    if (showApproximate && customerGps) {
      const id = pendingToastIdRef.current ?? 'location-' + Date.now();
      pendingToastIdRef.current = id;
      dispatch({
        type: 'SET_DRIVER_TOAST',
        toast: {
          id,
          kind: 'approximate',
          title: selectedPin
            ? 'Customer-selected location'
            : 'Approximate location (GPS, ±' + Math.round(customerGps.acc) + ' m)',
          body: 'Opening the map while nearby landmarks are checked.',
          lat: customerGps.lat,
          lng: customerGps.lng,
          radius_m: customerGps.acc,
          confidence: 0,
          candidates: [],
          constraints: [],
        },
      });
      dispatch({ type: 'FLIP', face: 'driver' });
    }

    try {
      const callId = await ensureCallId();
      if (speaker === 'customer') dispatch({ type: 'SET_RESOLUTION_STAGE', stage: 'searching' });
      dispatch({ type: 'SET_LAYER', status: 'understood', text: 'Understanding intent…' });
      const res = await api.callUtterance(callId, {
        speaker,
        text,
        lang: speechLang,
        gps: liveGps,
        selected_pin: selectedPin ?? null,
        selected_name: selectedName ?? null,
        driver_pos: state.driverPos ? { lat: state.driverPos.lat, lng: state.driverPos.lng, acc: 15 } : null,
      });
      if (speaker === 'customer') dispatch({ type: 'SET_RESOLUTION_STAGE', stage: 'placing' });
      dispatch({ type: 'SET_LAYER', status: 'placed', text: 'Placing pin…' });
      applyResult(res, speaker, text, speechLang);
    } catch {
      // fallback: show heard bubble, set layer to idle
      dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-fb`, speaker, text, lang: speechLang } });
      dispatch({ type: 'SET_LAYER', status: 'idle', text: 'Could not reach server — please try again.' });
      if (speaker === 'customer' && customerGps) {
        dispatch({ type: 'SET_CUSTOMER_FALLBACK', fallback: { gps: customerGps, candidates: [] } });
      }
    } finally {
      if (speaker === 'customer') dispatch({ type: 'SET_RESOLUTION_STAGE', stage: null });
    }
  }, [state.customerLang, state.driverLang, state.driverPos, liveGps, ensureCallId, applyResult]);

  // ── Demo runner ────────────────────────────────────────────────────────

  const runDemo = useCallback(async () => {
    if (state.demoRunning) return;
    dispatch({ type: 'SET_DEMO', v: true });
    dispatch({ type: 'SET_LAYER', status: 'heard', text: 'Loading scripted demo…' });

    let script: CallScript | null = null;
    try {
      script = await api.callScript();
    } catch {
      script = null;
    }

    // Create call
    let callId: string | null = null;
    try {
      const res = await api.createCall(script?.customer_lang ?? 'hi', script?.driver_lang ?? 'ta');
      callId = res.call_id;
      dispatch({ type: 'SET_CALL_ID', id: callId });
    } catch {
      callId = null;
    }

    if (!script) {
      dispatch({ type: 'SET_DEMO', v: false });
      dispatch({ type: 'SET_LAYER', status: 'idle', text: 'Demo script unavailable.' });
      return;
    }

    dispatch({ type: 'SET_CUSTOMER_LANG', lang: script.customer_lang as Lang });
    dispatch({ type: 'SET_DRIVER_LANG', lang: script.driver_lang as Lang });

    for (const scene of script.scenes) {
      await new Promise(r => setTimeout(r, 1500));
      const speaker = scene.speaker as Face;
      const speechLang = scene.lang as Lang;
      dispatch({ type: 'ADD_BUBBLE', b: { id: `demo-${scene.id}`, speaker, text: scene.text, lang: speechLang } });
      dispatch({ type: 'AUTO_FLIP', face: speaker });
      dispatch({ type: 'SET_LAYER', status: 'understood', text: `Scene: ${scene.id}` });

      let res: CallUtteranceResponse | null = null;
      if (callId) {
        try {
          res = await api.callUtterance(callId, {
            speaker,
            text: scene.text,
            lang: speechLang,
            gps: script.gps,
            driver_pos: script.driver_pos,
            use_fixture: true,
          });
        } catch {
          res = scene.fallback as CallUtteranceResponse;
        }
      } else {
        res = scene.fallback as CallUtteranceResponse;
      }

      if (res) applyResult(res, speaker, scene.text, speechLang);
    }

    dispatch({ type: 'SET_DEMO', v: false });
    dispatch({ type: 'SET_LAYER', status: 'delivered', text: 'Demo complete.' });
  }, [state.demoRunning, applyResult]);

  // ── Segmented control keyboard ────────────────────────────────────────

  const handleSegKey = (e: React.KeyboardEvent, f: Face) => {
    if (e.key === 'ArrowLeft') dispatch({ type: 'FLIP', face: 'customer', manual: true });
    if (e.key === 'ArrowRight') dispatch({ type: 'FLIP', face: 'driver', manual: true });
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); dispatch({ type: 'FLIP', face: f, manual: true }); }
  };

  return (
    <div className={`call-page${pitchMode ? ' pitch-mode' : ''}`}>
      {/* always-visible simulated notice */}
      <div className="call-simulated-notice" role="note">
        Simulated call. Not connected to a phone network.
        {state.demoRunning && <span className="call-badge" style={{ marginLeft: 8 }}>Scripted demo</span>}
      </div>

      {/* top bar */}
      {!pitchMode && (
        <div className="call-top-bar">
          <div className="call-timer" aria-label={`Call duration ${fmtTimer(state.timerSec)}`}>
            {fmtTimer(state.timerSec)}
          </div>
          <div className="call-segment" role="tablist" aria-label="Phone view">
            {(['customer', 'driver'] as Face[]).map(f => (
              <button
                key={f}
                className={`call-segment-btn${state.face === f ? ' active' : ''}`}
                role="tab"
                aria-selected={state.face === f}
                onClick={() => dispatch({ type: 'FLIP', face: f, manual: true })}
                onKeyDown={e => handleSegKey(e, f)}
              >
                {f === 'customer' ? 'Customer' : 'Driver'}
              </button>
            ))}
          </div>
          {!state.autoFollow && (
            <div className="call-autofollow-off">
              <span>Auto-follow off</span>
              <button className="call-text-link" onClick={() => dispatch({ type: 'AUTO_FOLLOW_ON' })}>
                Turn back on
              </button>
            </div>
          )}
          {onOpenMemory && (
            <button className="call-flip-btn" onClick={onOpenMemory} aria-label="Saved landmarks">
              <MapPin size={16} strokeWidth={1.75} />
            </button>
          )}
          {onSOS && (
            <button className="call-flip-btn" onClick={onSOS} aria-label="Emergency SOS" style={{ color: 'var(--red)' }}>
              <AlertTriangle size={16} strokeWidth={1.75} />
            </button>
          )}
          {onOpenSettings && (
            <button className="call-flip-btn" onClick={onOpenSettings} aria-label="Settings">
              <Settings size={16} strokeWidth={1.75} />
            </button>
          )}
        </div>
      )}

      {pitchMode && (
        <div className="call-pitch-actions">
          <button className="btn btn-primary" onClick={runDemo}>Start demo</button>
        </div>
      )}

      {/* aria-live region for flip announcements */}
      <div ref={liveRegionRef} aria-live="polite" aria-atomic="true" className="sr-only" />

      {/* flip card */}
      <FlipCard
        face={state.face}
        state={state}
        dispatch={dispatch}
        onCustomerUtterance={(text, selectedPin, selectedName) => sendUtterance(text, 'customer', selectedPin, selectedName)}
        onDriverUtterance={(text, speaker) => sendUtterance(text, speaker)}
      />

      {/* layer strip – always docked */}
      <LayerStrip
        status={state.layerStatus}
        text={state.layerText}
        trace={state.trace}
        pin={state.pin}
        sheetOpen={state.sheetOpen}
        sheetTab={state.sheetTab}
        dispatch={dispatch}
        demoRunning={state.demoRunning}
        toastDismissed={state.toastDismissed}
        hasToast={Boolean(state.lastToast)}
        driverLang={state.driverLang}
        resolutionStage={state.resolutionStage}
        resolutionStartedAt={state.resolutionStartedAt}
      />

      {/* full-screen map sheet */}
      {state.mapSheetOpen && state.lastToast &&
       typeof state.lastToast.lat === 'number' && typeof state.lastToast.lng === 'number' && (
        <MapSheet
          toast={state.lastToast}
          pin={state.pin}
          driverPos={state.driverPos}
          driverLang={state.driverLang}
          onClose={() => dispatch({ type: 'CLOSE_MAP_SHEET' })}
          onUtterance={sendUtterance}
        />
      )}

      {/* replay bar */}
      <ReplayBar
        events={state.replayEvents}
        idx={state.replayIdx}
        speed={state.replaySpeed}
        replaying={state.replaying}
        dispatch={dispatch}
      />

      {/* demo button (empty state only) */}
      {!pitchMode && state.bubbles.length === 0 && !state.demoRunning && (
        <div className="call-demo-btn-wrap">
          <button className="btn btn-primary" onClick={runDemo}>Run demo</button>
          <span className="text-muted text-xs" style={{ marginTop: 4 }}>3 scripted scenes, hi → ta</span>
        </div>
      )}
    </div>
  );
}
