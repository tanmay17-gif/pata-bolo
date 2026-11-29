import { Car, MapPin, Navigation, User } from 'lucide-react';
import type { Lang, Translations } from '../../i18n/translations';
import type { Guidance, LivePin } from './types';
import { distanceM, etaMinutes, fmtDistance, LANG_LABELS } from './format';
import CallTimer from './CallTimer';
import LangSelect from './LangSelect';
import MicControl from './MicControl';

export default function DriverCard({
  t, driverLang, onDriverLang, pin, guide, driverPos, askingCustomer, busy, sessionKey,
  lastCustomerText, customerLang, onRepeat, onArrived, onDriverSpeech, preferServer, privateOnly, onMicError,
}: {
  t: Translations['call'];
  driverLang: Lang;
  onDriverLang: (l: Lang) => void;
  pin: LivePin | null;
  guide: Guidance | null;
  driverPos: { lat: number; lng: number } | null;
  askingCustomer: boolean;
  busy: boolean;
  sessionKey: number;
  lastCustomerText?: string;
  customerLang: Lang;
  onRepeat: () => void;
  onArrived: () => void;
  onDriverSpeech: (text: string) => void;
  preferServer: boolean;
  privateOnly?: boolean;
  onMicError?: (msg: string) => void;
}) {
  const straight = pin && driverPos ? Math.round(distanceM(driverPos, pin)) : null;
  const dist = guide?.distance_m ?? straight;
  const eta = guide?.eta_min ?? etaMinutes(dist);
  const instruction = guide?.instruction
    || (pin?.confirmed ? null : askingCustomer ? t.askingCustomer : null);

  return (
    <section className="driver-card" aria-label={t.driver}>
      <header className="face-head">
        <span className="avatar" aria-hidden="true"><User size={22} strokeWidth={1.75} /></span>
        <div className="face-who">
          <div className="face-name">{t.customerContact}</div>
          <div className="face-status"><span className="live-dot" aria-hidden="true" />{t.onCall} · <CallTimer key={sessionKey} /></div>
        </div>
        <LangSelect value={driverLang} onChange={onDriverLang} label={`${t.driver}: language`} dark />
      </header>

      <div className="driver-card-instruction-wrap">
        <div className="driver-card-label">{t.nextInstruction}</div>
        {instruction ? (
          <p className="driver-card-instruction" lang={driverLang}>{instruction}</p>
        ) : (
          <p className="driver-card-placeholder">
            <MapPin size={18} strokeWidth={1.75} aria-hidden="true" />
            {pin ? (pin.placeName || t.mapSheetTitle) : t.waitingForPin}
          </p>
        )}
      </div>

      <dl className="driver-card-stats">
        <div>
          <dt>{t.eta}</dt>
          <dd>{eta != null ? `${eta} min` : '—'}</dd>
        </div>
        <div>
          <dt><Navigation size={14} strokeWidth={1.75} aria-hidden="true" /> Distance</dt>
          <dd>{fmtDistance(dist) ?? '—'}</dd>
        </div>
      </dl>

      <div className="driver-card-actions">
        <button type="button" className="driver-btn" onClick={onRepeat} disabled={busy}>{t.phirSeBolo}</button>
        <button type="button" className="driver-btn driver-btn-arrived" onClick={onArrived} disabled={busy}>{t.pahunchGaya}</button>
      </div>

      <MicControl
        lang={driverLang}
        preferServer={preferServer}
        privateOnly={privateOnly}
        disabled={busy}
        onFinal={onDriverSpeech}
        onError={onMicError}
        s={{ tapToSpeak: t.askDriverMic, stopListening: t.stopListening, listeningNow: t.listeningNow }}
        variant="driver"
        label={t.driver}
      />

      {driverPos && (
        <p className="driver-card-note">
          <Car size={14} strokeWidth={1.75} aria-hidden="true" /> {t.simulatedDriver}
        </p>
      )}
      {lastCustomerText && (
        <p className="driver-card-translation">
          <span className="driver-card-label">{t.customer} ({LANG_LABELS[customerLang]})</span>
          <span lang={customerLang}>{lastCustomerText}</span>
        </p>
      )}
    </section>
  );
}
