import { useState } from 'react';
import { ArrowUpRight, Car, Volume2 } from 'lucide-react';
import type { CallAlternative } from '../../api';
import type { Lang, Translations } from '../../i18n/translations';
import type { CallState } from './callReducer';
import { fmtDistance } from './format';
import LangSelect from './LangSelect';
import MicControl from './MicControl';
import CallTimer from './CallTimer';
import Transcript from './Transcript';

export const EXAMPLE_PHRASE = 'Near a bank and behind a temple';
const EXAMPLES = [EXAMPLE_PHRASE, 'Hari Sweets ke saamne', 'Station ke paas, mandir ke peeche'];
/** The button says the same sentence the customer would say to save their door. */
const SAVE_DOOR_WORDS: Record<Lang, string> = {
  hi: 'इसे मेरे घर के रूप में सेव करो',
  en: 'Save this as my door',
  mr: 'हे माझे घर म्हणून जतन करा',
  ta: 'இதை என் வீடாக சேமி',
};

/** Wider than this and the phone's location is not good enough to find a door. */
const ROUGH_PIN_M = 30;

/** A tapped chip says the same word the customer would say. */
const SIDE_WORD: Record<Lang, Record<'front' | 'left' | 'right' | 'behind', string>> = {
  hi: { front: 'सामने', left: 'बाएँ', right: 'दाएँ', behind: 'पीछे' },
  en: { front: 'in front', left: 'left', right: 'right', behind: 'behind' },
  mr: { front: 'समोर', left: 'डावीकडे', right: 'उजवीकडे', behind: 'मागे' },
  ta: { front: 'முன்னால்', left: 'இடது', right: 'வலது', behind: 'பின்னால்' },
};

export default function CustomerPanel({
  t, state, onCustomerLang, onSubmit, onPickAlternative, preferServer, privateOnly,
  onMicError, reducedMotion, gpsNote, locationOff, onFixSpot,
}: {
  t: Translations['call'];
  state: CallState;
  onCustomerLang: (l: Lang) => void;
  onSubmit: (text: string) => void;
  onPickAlternative: (alt: CallAlternative) => void;
  preferServer: boolean;
  privateOnly?: boolean;
  onMicError?: (msg: string) => void;
  reducedMotion?: boolean;
  gpsNote?: string;
  /** The browser is not giving any usable location. */
  locationOff?: boolean;
  /** Open the map so the customer can point at their exact spot. */
  onFixSpot: () => void;
}) {
  const [showType, setShowType] = useState(false);
  const [input, setInput] = useState('');
  const [interim, setInterim] = useState('');
  const busy = state.busy || state.demoRunning;

  const send = () => {
    const v = input.trim();
    if (!v || busy) return;
    setInput('');
    onSubmit(v);
  };

  const showChoices = !state.pin && (state.pickMode || state.alternatives.length > 0) && state.phase !== 'resolving';

  return (
    <section className="customer-panel" aria-label={t.customer}>
      <header className="face-head">
        <span className="avatar" aria-hidden="true"><Car size={22} strokeWidth={1.75} /></span>
        <div className="face-who">
          <div className="face-name">{t.driverContactDefault}</div>
          <div className="face-status"><span className="live-dot" aria-hidden="true" />{t.onCall} · <CallTimer key={state.sessionKey} /></div>
        </div>
        <LangSelect value={state.customerLang} onChange={onCustomerLang} label={`${t.customer}: language`} />
      </header>

      <Transcript
        bubbles={state.bubbles}
        interim={interim}
        reducedMotion={reducedMotion}
        empty={(
          <div className="transcript-empty">
            <p>{t.howItWorksTitle}</p>
            <ol className="how-it-works">
              <li>{t.howItWorks1}</li>
              <li>{t.howItWorks2}</li>
              <li>{t.howItWorks3}</li>
            </ol>
            <span className="phone-tag">{t.sayWhereYouAre}</span>
            {EXAMPLES.map(phrase => (
              <button type="button" key={phrase} className="example-phrase" onClick={() => onSubmit(phrase)} disabled={busy}>
                <span>&ldquo;{phrase}&rdquo;</span>
                <ArrowUpRight size={18} strokeWidth={1.75} aria-hidden="true" />
              </button>
            ))}
          </div>
        )}
      />

      {locationOff && state.bubbles.length > 0 && !state.pin && state.phase !== 'resolving' && (
        <p className="action-card">{t.allowLocation}</p>
      )}

      {showChoices && (
        <div className="choices-card">
          <p className="choices-title">{t.tapMapHint}</p>
          {state.alternatives.length > 0 && (
            <div className="pin-alts-list">
              {state.alternatives.map((alt, i) => (
                <button type="button" key={`${alt.name}-${i}`} className="pin-alt-chip" disabled={busy} onClick={() => onPickAlternative(alt)}>
                  <span className="pin-alt-name">{alt.name}</span>
                  {fmtDistance(alt.distance_m) && <span className="pin-alt-dist">{fmtDistance(alt.distance_m)}</span>}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {state.pin && state.pin.radius_m > ROUGH_PIN_M && state.phase !== 'resolving' && (
        <div className="action-card">
          <p>{t.spotRough.replace('{m}', String(Math.round(state.pin.radius_m)))}</p>
          <button type="button" className="pill-btn" disabled={busy} onClick={onFixSpot}>{t.fixSpot}</button>
        </div>
      )}

      {state.askingSide && state.phase !== 'resolving' && (
        <div className="choices-card">
          <p className="choices-title">{t.offsetSidePick}</p>
          <div className="offset-row">
            {(['front', 'left', 'right', 'behind'] as const).map(side => (
              <button type="button" key={side} className="pin-alt-chip" disabled={busy} onClick={() => onSubmit(SIDE_WORD[state.customerLang][side])}>
                {t[({ front: 'offset_front', left: 'offset_left', right: 'offset_right', behind: 'offset_back' } as const)[side]]}
              </button>
            ))}
          </div>
        </div>
      )}

      {state.pin?.confirmed && !state.askingSide && state.phase !== 'resolving' && !state.learned.some(l => l.kind === 'home') && (
        <div className="save-door">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onSubmit(SAVE_DOOR_WORDS[state.customerLang])}>
            {t.saveDoor}
          </button>
          {gpsNote && <p className="save-door-note">{gpsNote}</p>}
        </div>
      )}

      <div className="customer-controls">
        {state.isSpeaking ? (
          <div className="speaking-indicator">
            <Volume2 size={20} strokeWidth={1.75} aria-hidden="true" />
            <span>{t.speaking}</span>
          </div>
        ) : (
          <MicControl
            lang={state.customerLang}
            preferServer={preferServer}
            privateOnly={privateOnly}
            disabled={busy}
            onFinal={text => { setInterim(''); onSubmit(text); }}
            onInterim={setInterim}
            onError={onMicError}
            s={{ tapToSpeak: t.tapToSpeak, stopListening: t.stopListening, listeningNow: t.listeningNow }}
            label={t.customer}
          />
        )}

        {!showType ? (
          <button type="button" className="btn-quiet" onClick={() => setShowType(true)}>{t.typeInstead}</button>
        ) : (
          <form className="type-row" onSubmit={e => { e.preventDefault(); send(); }}>
            <input
              className="type-input"
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder={t.typeLocation}
              aria-label={t.typeLocation}
              maxLength={500}
              lang={state.customerLang}
            />
            <button type="submit" className="btn btn-primary" disabled={!input.trim() || busy}>
              {t.sendText}
            </button>
          </form>
        )}
      </div>
    </section>
  );
}
