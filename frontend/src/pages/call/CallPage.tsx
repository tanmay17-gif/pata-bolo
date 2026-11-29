/**
 * Call page: a simulated phone call with Pata Bolo in the middle.
 * One phone that flips between the customer and the driver, the AI layer, and the map.
 * The LiveMap instance is never moved; CSS places the regions per screen size:
 *   >= 1100 px   phone | AI layer | map
 *   700-1099 px  phone | Steps or Map
 *   < 700 px     the phone fills the screen; the AI bar opens a sheet with Steps or Map
 */
import { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronUp, Sparkles, X } from 'lucide-react';
import { ConfigContext, SettingsContext } from '../../App';
import { api } from '../../api';
import { TRANSLATIONS } from '../../i18n/translations';
import AiLayer from './AiLayer';
import Announcer from './Announcer';
import CallHeader from './CallHeader';
import { DWELL_MS, tabParty } from './callReducer';
import CustomerPanel from './CustomerPanel';
import DriverCard from './DriverCard';
import LiveMap from './LiveMap';
import MapLegend from './MapLegend';
import PhoneFlip from './PhoneFlip';
import PinPopup, { type PinPopupStrings } from './PinPopup';
import Tabs from './Tabs';
import { useLayout, useReducedMotion } from './hooks';
import { buildTimeline } from './timeline';
import { callerToken, useCallSession } from './useCallSession';
import type { Party, Tab } from './types';

export const SIMULATED_NOTICE = 'Simulated call. Not connected to a phone network.';

export default function CallPage({
  onOpenSettings,
  onOpenMemory,
  onSOS,
}: {
  onOpenSettings?: () => void;
  onOpenMemory?: () => void;
  onSOS?: () => void;
} = {}) {
  const session = useCallSession();
  const { state, dispatch } = session;
  const [searchParams] = useSearchParams();
  const pitchMode = searchParams.get('pitch') === '1';
  const layout = useLayout();
  const reducedMotion = useReducedMotion();
  const config = useContext(ConfigContext);
  const { modelStates, privateSpeech } = useContext(SettingsContext);
  const [mapFocus, setMapFocus] = useState<{ lat: number; lng: number; key: number } | null>(null);

  const chrome = TRANSLATIONS.en.call;
  const ct = TRANSLATIONS[state.customerLang].call;
  const dt = TRANSLATIONS[state.driverLang].call;
  const customerTop = TRANSLATIONS[state.customerLang];

  const serverReadyFor = (lang: string) => {
    // `/api/config` reports the default Hindi engine. Prefer the registry once
    // it arrives so an unavailable Tamil/Marathi model starts browser STT
    // directly rather than issuing a predictable 503 first.
    if (modelStates) return modelStates[lang]?.stt?.state === 'ready';
    return lang === 'hi' && config.stt === 'server';
  };

  // Screen wake lock (pitch mode)
  useEffect(() => {
    if (!pitchMode) return;
    let wakeLock: WakeLockSentinel | null = null;
    navigator.wakeLock?.request('screen').then(wl => { wakeLock = wl; }).catch(() => {});
    return () => { wakeLock?.release().catch(() => {}); };
  }, [pitchMode]);

  const active: Party = tabParty(state.tab) ?? 'customer';
  const gpsNote = ct.saveDoorHint;
  const [panel, setPanel] = useState<'steps' | 'map'>('steps');
  const [sheetOpen, setSheetOpen] = useState(false);
  const [followNote, setFollowNote] = useState('');

  const show = useCallback(
    (party: Party) => dispatch({ type: 'FOCUS', tab: party === 'customer' ? 'call' : 'driver', manual: true }),
    [dispatch],
  );

  // A flip held back by the minimum dwell happens as soon as the dwell is over.
  useEffect(() => {
    const party = state.pendingTab ? tabParty(state.pendingTab) : null;
    if (!party) return;
    const wait = Math.max(0, DWELL_MS - (Date.now() - state.lastDwellAt));
    const timer = setTimeout(() => dispatch({ type: 'AUTO_FOCUS', party }), wait);
    return () => clearTimeout(timer);
  }, [state.pendingTab, state.lastDwellAt, dispatch]);

  useEffect(() => { setFollowNote(`${active === 'customer' ? chrome.customer : chrome.driver} phone`); }, [active, chrome]);

  const popupStrings: PinPopupStrings = {
    sentToDriver: ct.sentToDriver,
    confirmLocation: ct.confirmLocation,
    notRight: state.landmarkEstimates.length ? ct.moveIt : ct.notRight,
    secondPhone: ct.secondPhone,
    linkPrivacy: ct.linkPrivacy,
    copyDigipin: ct.copyDigipin,
    copied: customerTop.copied,
    confidence: customerTop.confidence,
    confHigh: ct.confHigh,
    confMedium: ct.confMedium,
    confLow: ct.confLow,
    alternativesTitle: ct.didYouMean,
    dragHint: ct.dragHint,
  };

  const openDriverLink = useCallback(async () => {
    const pin = state.pin;
    if (!pin) return;
    try {
      const res = await api.signLink(pin.digipin, state.driverLang);
      window.open(res.url, '_blank', 'noopener');
    } catch {
      window.open(`/d/${encodeURIComponent(pin.digipin)}?l=${state.driverLang}`, '_blank', 'noopener');
    }
  }, [state.pin, state.driverLang]);

  const busy = state.busy || state.demoRunning;
  const onMicError = session.announce;
  const lastCustomerText = useMemo(
    () => state.bubbles.filter(b => b.speaker === 'customer').slice(-1)[0]?.text,
    [state.bubbles],
  );

  const popup = state.pin ? (
    <PinPopup
      pin={state.pin}
      alternatives={state.alternatives}
      busy={busy}
      strings={popupStrings}
      onNotRight={session.notRight}
      onPickAlternative={session.selectAlternative}
      onDriverLink={state.pin.confirmed ? () => { void openDriverLink(); } : undefined}
    />
  ) : null;

  const timeline = buildTimeline(state, chrome);
  const now = timeline.find(line => line.status === 'active');
  const focusOnMap = (lat: number, lng: number) => {
    setPanel('map');
    setSheetOpen(true);
    setMapFocus({ lat, lng, key: Date.now() });
  };

  const fixSpot = () => {
    dispatch({ type: 'POPUP', open: false });
    dispatch({ type: 'SET_PICK_MODE', v: true });
    setPanel('map');
    setSheetOpen(true);
  };

  return (
    <div className={`call-page layout-${layout}${pitchMode ? ' pitch-mode' : ''}`} data-layout={layout}>
      <CallHeader
        t={chrome}
        notice={(
          <div className="call-notice" role="note">
            {SIMULATED_NOTICE}
            {state.demoRunning && <span className="call-badge">{chrome.scriptedDemo}</span>}
          </div>
        )}
        pitchMode={pitchMode}
        gpsQuality={session.gpsQuality}
        demoRunning={state.demoRunning}
        busy={state.busy}
        onRunDemo={() => { void session.runDemo(); }}
        onNewCall={session.reset}
        onOpenMemory={onOpenMemory}
        onSOS={onSOS}
        onOpenSettings={onOpenSettings}
      />

      {layout === 'mobile' && (
        <button type="button" className="ai-bar" onClick={() => setSheetOpen(true)} aria-expanded={sheetOpen}>
          <Sparkles size={16} strokeWidth={2} aria-hidden="true" />
          <span className="ai-bar-text">{now ? `${now.label}: ${now.text}` : chrome.layerSub}</span>
          <ChevronUp size={16} strokeWidth={2} aria-hidden="true" />
        </button>
      )}

      <main className="call-stage">
        <div className="phone-column">
          <PhoneFlip
            active={active}
            onSwipe={show}
            customer={(
              <CustomerPanel
                t={ct}
                state={state}
                onCustomerLang={session.setCustomerLang}
                onSubmit={text => { void session.submit(text, 'customer'); }}
                onPickAlternative={session.selectAlternative}
                preferServer={serverReadyFor(state.customerLang)}
                privateOnly={privateSpeech}
                onMicError={onMicError}
                reducedMotion={reducedMotion}
                gpsNote={gpsNote}
                locationOff={session.gpsQuality === 'off'}
                onFixSpot={fixSpot}
              />
            )}
            driver={(
              <DriverCard
                t={dt}
                sessionKey={state.sessionKey}
                driverLang={state.driverLang}
                onDriverLang={session.setDriverLang}
                pin={state.pin?.confirmed ? state.pin : null}
                guide={state.guide}
                driverPos={state.driverPos}
                askingCustomer={state.askingCustomer}
                busy={busy}
                lastCustomerText={lastCustomerText}
                customerLang={state.customerLang}
                onRepeat={() => { void session.submit('Phir se bolo, samajh nahin aaya', 'driver'); }}
                onArrived={() => { void session.submit('Pahunch gaya', 'driver'); }}
                onDriverSpeech={text => { void session.submit(text, 'driver'); }}
                preferServer={serverReadyFor(state.driverLang)}
                privateOnly={privateSpeech}
                onMicError={onMicError}
              />
            )}
          />
          <div className="face-switch">
            <Tabs
              label={chrome.tabsLabel}
              active={state.tab === 'driver' ? 'driver' : 'call'}
              onSelect={(tab: Tab) => show(tab === 'driver' ? 'driver' : 'customer')}
              tabs={[{ id: 'call', label: chrome.customer }, { id: 'driver', label: chrome.driver }]}
            />
            {!state.autoFollow && !pitchMode && (
              <p className="follow-off">
                <span>{chrome.autoFollowOff}</span>
                <button type="button" className="link-btn" onClick={() => dispatch({ type: 'AUTO_FOLLOW_ON' })}>{chrome.autoFollowOn}</button>
              </p>
            )}
          </div>
        </div>

        <div className={`side show-${panel}${sheetOpen ? ' open' : ''}`}>
          <div className="side-switch">
            <div className="segmented" role="group" aria-label={chrome.layerTitle}>
              <button type="button" aria-pressed={panel === 'steps'} onClick={() => setPanel('steps')}>{chrome.showSteps}</button>
              <button type="button" aria-pressed={panel === 'map'} onClick={() => setPanel('map')}>{chrome.showMap}</button>
            </div>
            <button type="button" className="icon-btn sheet-close" onClick={() => setSheetOpen(false)} aria-label={chrome.close}>
              <X size={18} strokeWidth={2} aria-hidden="true" />
            </button>
          </div>
          <div className="side-body">
            <div className="layer-region">
              <AiLayer
                state={state}
                t={chrome}
                onFocus={focusOnMap}
                onForget={() => {
                  void api.forgetMe(callerToken()).then(() => {
                    session.reset();
                    session.announce('Your saved door and reports were deleted');
                  }).catch(() => session.announce('Could not delete. Please try again.'));
                }}
              />
            </div>
            <div className="map-region">
              {state.pickMode && state.pin && <p className="map-hint">{ct.tapExactSpot}</p>}
              <LiveMap
                provisional={state.provisional}
                pin={state.pin}
                alternatives={state.alternatives}
                constraints={state.constraints}
                communityLandmarks={state.communityLandmarks}
                landmarkEstimates={state.landmarkEstimates}
                driverPos={state.driverPos}
                routeCoords={state.guide?.routeCoords}
                onDriverDrag={(lat, lng) => dispatch({ type: 'SET_DRIVER_POS', pos: { lat, lng } })}
                onPinDrag={busy ? undefined : session.movePin}
                onPickAlternative={session.selectAlternative}
                pickMode={state.pickMode && !busy}
                onMapClick={session.movePin}
                popup={popup}
                popupOpen={state.popupOpen}
                onPopupClose={() => dispatch({ type: 'POPUP', open: false })}
                onPopupOpen={() => dispatch({ type: 'POPUP', open: true })}
                docked={layout !== 'desktop'}
                reducedMotion={reducedMotion}
                resizeKey={`${layout}-${panel}-${sheetOpen}`}
                label={chrome.liveMapLabel}
                emptyText={chrome.waitingForPin}
                closeLabel={chrome.close}
                focusPoint={mapFocus}
                legend={<MapLegend t={chrome} />}
              />
            </div>
          </div>
        </div>
      </main>

      <div className="sr-only" aria-live="polite">{followNote}</div>
      <Announcer announcement={state.announcement} />
    </div>
  );
}
