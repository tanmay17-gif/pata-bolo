/**
 * Call page: a simulated phone call between a customer and a driver, mediated by Pata Bolo.
 * "Simulated call. Not connected to a phone network." is visible on every layout.
 *
 * Layouts (one Leaflet map that never moves between containers):
 *   > 1024 px   customer phone | AI layer | driver phone (live map + driver card)
 *   481-1024 px live map | tabbed panel (Call, AI, Driver)
 *   <= 480 px   live map on top | tabbed panel (Call, AI, Driver)
 */
import { useCallback, useContext, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ConfigContext, SettingsContext } from '../../App';
import { api } from '../../api';
import { TRANSLATIONS } from '../../i18n/translations';
import AiLayer from './AiLayer';
import Announcer from './Announcer';
import CallHeader from './CallHeader';
import { tabParty } from './callReducer';
import CustomerPanel from './CustomerPanel';
import DriverCard from './DriverCard';
import { LayerStrip, TraceSheet } from './LayerStrip';
import LiveMap from './LiveMap';
import PinPopup, { type PinPopupStrings } from './PinPopup';
import ReplayBar from './ReplayBar';
import Tabs, { type TabDef } from './Tabs';
import { useLayout, useReducedMotion } from './hooks';
import { callerToken, useCallSession } from './useCallSession';
import type { Tab } from './types';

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

  const chrome = TRANSLATIONS.en.call;
  const ct = TRANSLATIONS[state.customerLang].call;
  const dt = TRANSLATIONS[state.driverLang].call;
  const customerTop = TRANSLATIONS[state.customerLang];

  const serverReadyFor = (lang: string) =>
    modelStates?.[lang]?.stt?.state === 'ready' || config.stt === 'server';

  // Screen wake lock (pitch mode)
  useEffect(() => {
    if (!pitchMode) return;
    let wakeLock: WakeLockSentinel | null = null;
    navigator.wakeLock?.request('screen').then(wl => { wakeLock = wl; }).catch(() => {});
    return () => { wakeLock?.release().catch(() => {}); };
  }, [pitchMode]);

  const tab: Tab = state.tab;
  const gpsNote = session.gpsQuality === 'precise'
    ? 'Your live location is precise. It stays private to you.'
    : 'Location is not precise yet: step outside or drag the pin onto your door.';
  const highlightParty = layout === 'desktop' ? tabParty(state.tab) : null;

  const selectTab = useCallback((t: Tab) => dispatch({ type: 'FOCUS', tab: t, manual: true }), [dispatch]);

  const tabs: TabDef[] = useMemo(() => [
    { id: 'call', label: chrome.tabCall },
    { id: 'ai', label: chrome.tabAi },
    { id: 'driver', label: chrome.tabDriver },
  ], [chrome]);

  const popupStrings: PinPopupStrings = {
    sentToDriver: ct.sentToDriver,
    confirmLocation: ct.confirmLocation,
    notRight: ct.notRight,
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

  const replay = (
    <ReplayBar
      events={state.replayEvents}
      idx={state.replayIdx}
      speed={state.replaySpeed}
      replaying={state.replaying}
      onToggle={() => dispatch({ type: 'SET_REPLAYING', v: !state.replaying })}
      onSeek={idx => dispatch({ type: 'REPLAY_SEEK', idx })}
      onSpeed={() => dispatch({ type: 'REPLAY_SPEED', v: state.replaySpeed === 1 ? 2 : 1 })}
    />
  );

  const customerPanel = (
    <CustomerPanel
      t={ct}
      state={state}
      highlighted={highlightParty === 'customer'}
      onCustomerLang={session.setCustomerLang}
      onSubmit={text => { void session.submit(text, 'customer'); }}
      onPickAlternative={session.selectAlternative}
      preferServer={serverReadyFor(state.customerLang)}
      privateOnly={privateSpeech}
      onMicError={onMicError}
      reducedMotion={reducedMotion}
      footer={replay}
      gpsNote={gpsNote}
    />
  );

  const aiLayer = (
    <AiLayer
      state={state}
      onForget={() => {
        void api.forgetMe(callerToken()).then(() => {
          session.reset();
          session.announce('Your saved door and reports were deleted');
        }).catch(() => session.announce('Could not delete. Please try again.'));
      }}
    />
  );

  const driverCard = (
    <DriverCard
      t={dt}
      driverLang={state.driverLang}
      onDriverLang={session.setDriverLang}
      pin={state.pin?.confirmed ? state.pin : null}
      guide={state.guide}
      driverPos={state.driverPos}
      askingCustomer={state.askingCustomer}
      busy={busy}
      highlighted={highlightParty === 'driver'}
      lastCustomerText={lastCustomerText}
      customerLang={state.customerLang}
      onRepeat={() => { void session.submit('Phir se bolo, samajh nahin aaya', 'driver'); }}
      onArrived={() => { void session.submit('Pahunch gaya', 'driver'); }}
      onDriverSpeech={text => { void session.submit(text, 'driver'); }}
      preferServer={serverReadyFor(state.driverLang)}
      privateOnly={privateSpeech}
      onMicError={onMicError}
    />
  );

  const toggleSheet = () => dispatch({ type: 'SHEET_OPEN', v: !state.sheetOpen });
  const traceSheet = (overlay: boolean, onClose?: () => void) => (
    <TraceSheet
      trace={state.trace}
      timings={state.timings}
      candidates={state.candidates}
      tab={state.sheetTab}
      onTab={v => dispatch({ type: 'SHEET_TAB', v })}
      overlay={overlay}
      onClose={onClose}
    />
  );
  const layerStrip = (compact: boolean) => (
    <LayerStrip
      status={state.layerStatus}
      text={state.layerText}
      trace={state.trace}
      demoRunning={state.demoRunning}
      expanded={state.sheetOpen}
      onToggle={toggleSheet}
      compact={compact}
    />
  );

  return (
    <div className={`call-page layout-${layout}${pitchMode ? ' pitch-mode' : ''}`} data-layout={layout}>
      <div className="call-notice" role="note">
        {SIMULATED_NOTICE}
        {state.demoRunning && <span className="call-badge">{chrome.scriptedDemo}</span>}
      </div>

      <CallHeader
        t={chrome}
        pitchMode={pitchMode}
        sessionKey={state.sessionKey}
        gpsQuality={session.gpsQuality}
        autoFollow={state.autoFollow}
        onAutoFollowOn={() => dispatch({ type: 'AUTO_FOLLOW_ON' })}
        demoRunning={state.demoRunning}
        busy={state.busy}
        onRunDemo={() => { void session.runDemo(); }}
        onNewCall={session.reset}
        onOpenMemory={onOpenMemory}
        onSOS={onSOS}
        onOpenSettings={onOpenSettings}
        />

      <main className="call-map-zone" key="map">
        <LiveMap
          provisional={state.provisional}
          pin={state.pin}
          alternatives={state.alternatives}
          constraints={state.constraints}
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
          docked={layout === 'mobile'}
          reducedMotion={reducedMotion}
          resizeKey={`${layout}-${tab}`}
          label={chrome.liveMapLabel}
          emptyText={chrome.waitingForPin}
          closeLabel={chrome.close}
        />
      </main>

      {layout === 'desktop' ? (
        <div className="call-panel-zone">{customerPanel}</div>
      ) : (
        <div className="call-panel-zone tabbed">
          <Tabs tabs={tabs} active={tab} onSelect={selectTab} label={chrome.tabsLabel} />
          <div
            className="call-tabpanel"
            role="tabpanel"
            id={`call-panel-${tab}`}
            aria-labelledby={`call-tab-${tab}`}
          >
            {tab === 'call' && customerPanel}
            {tab === 'driver' && driverCard}
            {tab === 'ai' && (
              <div className="trace-tab-body">
                {aiLayer}
                {layerStrip(false)}
                {state.sheetOpen && traceSheet(false)}
              </div>
            )}
          </div>
        </div>
      )}

      {layout === 'desktop' && (
        <>
          <aside className="call-ai-zone" aria-label="AI layer">
            {aiLayer}
            {layerStrip(false)}
            {state.sheetOpen && traceSheet(false)}
          </aside>
          <aside className="call-side-zone" aria-label={chrome.driver}>
            {driverCard}
          </aside>
        </>
      )}

      <Announcer announcement={state.announcement} />
    </div>
  );
}
