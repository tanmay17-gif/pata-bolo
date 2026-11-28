import { useState, type ReactNode } from 'react';
import { Volume2 } from 'lucide-react';
import type { CallAlternative } from '../../api';
import type { Lang, Translations } from '../../i18n/translations';
import type { CallState } from './callReducer';
import { fmtDistance } from './format';
import LangSelect from './LangSelect';
import MicControl from './MicControl';
import ResolveProgress from './ResolveProgress';
import Transcript from './Transcript';

export const EXAMPLE_PHRASE = 'Near a bank and behind a temple';
/** What "yes" sounds like, so the button takes the same path as speaking it. */
const CONFIRM_WORD: Record<Lang, string> = { hi: 'हाँ', en: 'yes', mr: 'हो', ta: 'ஆமா' };

export default function CustomerPanel({
  t, state, highlighted, onCustomerLang, onSubmit, onPickAlternative, preferServer, privateOnly,
  onMicError, reducedMotion, footer, gpsNote,
}: {
  t: Translations['call'];
  state: CallState;
  highlighted?: boolean;
  onCustomerLang: (l: Lang) => void;
  onSubmit: (text: string) => void;
  onPickAlternative: (alt: CallAlternative) => void;
  preferServer: boolean;
  privateOnly?: boolean;
  onMicError?: (msg: string) => void;
  reducedMotion?: boolean;
  footer?: ReactNode;
  gpsNote?: string;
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
    <section className={`customer-panel${highlighted ? ' highlighted' : ''}`} aria-label={t.customer}>
      <header className="customer-panel-head">
        <div className="customer-panel-who">
          <div className="customer-panel-name">{t.driverContactDefault}</div>
          <div className="customer-panel-sub">{t.aiHelping}</div>
        </div>
        <LangSelect value={state.customerLang} onChange={onCustomerLang} label={`${t.customer}: language`} />
      </header>

      <ResolveProgress
        startedAt={state.resolveStartedAt}
        timings={state.timings}
        s={{ findingLocation: t.findingLocation, stageIntent: t.stageIntent, stageResolve: t.stageResolve, stageTotal: t.stageTotal }}
      />

      <Transcript
        bubbles={state.bubbles}
        interim={interim}
        reducedMotion={reducedMotion}
        empty={(
          <div className="transcript-empty">
            <p>{t.sayWhereYouAre}</p>
            <button type="button" className="example-phrase" onClick={() => onSubmit(EXAMPLE_PHRASE)} disabled={busy}>
              &ldquo;{EXAMPLE_PHRASE}&rdquo;
            </button>
          </div>
        )}
      />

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

      {state.pin && state.phase !== 'resolving' && !state.learned.some(l => l.kind === 'home') && (
        <div className="save-door">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onSubmit(CONFIRM_WORD[state.customerLang])}>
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
      {footer}
    </section>
  );
}
