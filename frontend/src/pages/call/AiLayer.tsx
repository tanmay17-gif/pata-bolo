/**
 * The AI between the two phones: what it heard, understood, matched, pinned and sent,
 * with real server timings, then what the map learned. Shows only data from the response.
 */
import type { ReactNode } from 'react';
import type { CallState } from './callReducer';
import { confidencePercent, fmtDistance, fmtMs } from './format';

const SOURCE_LABEL: Record<string, string> = {
  home_pin: 'Your saved door',
  community: 'Local landmark',
  memory: 'Confirmed before',
  customer_selected: 'Chosen by customer',
  fixture: 'Demo map data',
};

function sourceLabel(source?: string): string {
  return SOURCE_LABEL[source ?? ''] ?? 'OpenStreetMap';
}

interface TraceData {
  landmarks?: Array<{ text?: string; relation?: string }>;
  confidence_parts?: { identity: number; margin: number; plausibility: number; agreement: number };
}

function Step({ title, ms, done, children }: { title: string; ms?: number; done: boolean; children?: ReactNode }) {
  return (
    <li className={`ai-step${done ? ' done' : ''}`}>
      <div className="ai-step-head">
        <span>{title}</span>
        {ms != null && <span className="ai-ms">{fmtMs(ms)}</span>}
      </div>
      <div className="ai-step-body">{children ?? '—'}</div>
    </li>
  );
}

export default function AiLayer({ state, onForget }: { state: CallState; onForget?: () => void }) {
  const resolving = state.phase === 'resolving';
  const trace = resolving ? [] : state.trace;
  const data = (step: string) => trace.find(r => r.step === step)?.data as TraceData | undefined;
  const heard = state.bubbles.filter(b => b.speaker !== 'assistant').slice(-1)[0];
  const landmarks = data('landmarks')?.landmarks ?? [];
  const matches = trace.length ? state.candidates.slice(0, 4) : [];
  const parts = data('final_pin')?.confidence_parts;
  const pin = resolving ? null : state.pin;
  const sent = Boolean(pin?.confirmed);

  return (
    <section className="ai-layer" aria-label="What the AI is doing">
      <h2 className="ai-title">Pata Bolo AI</h2>
      <ol className="ai-steps">
        <Step title="Heard" done={Boolean(heard)}>
          {heard ? <q lang={heard.lang}>{heard.text}</q> : 'Waiting for someone to speak'}
        </Step>
        <Step title="Understood" ms={state.timings?.intent} done={landmarks.length > 0}>
          {landmarks.length > 0 ? (
            <span className="ai-chips">
              {landmarks.map((l, i) => (
                <span className="ai-chip" key={`${l.text}-${i}`}>{l.text} · {(l.relation ?? 'near').replace(/_/g, ' ')}</span>
              ))}
            </span>
          ) : undefined}
        </Step>
        <Step title="Matched" ms={state.timings?.resolve} done={matches.length > 0}>
          {matches.length > 0 ? (
            <ul className="ai-matches">
              {matches.map((c, i) => (
                <li className="ai-match" key={`${c.name}-${c.lat}-${i}`}>
                  <span>{c.name}</span>
                  <span className="ai-source">{sourceLabel(c.source)}</span>
                  <span className="ai-score">{Math.round(c.score * 100)}%{fmtDistance(c.distance_m) ? ` · ${fmtDistance(c.distance_m)}` : ''}</span>
                </li>
              ))}
            </ul>
          ) : trace.length > 0 ? 'No matching place found' : undefined}
        </Step>
        <Step title="Pinned" done={Boolean(pin)}>
          {pin ? (
            <>
              <div>{pin.placeName ?? pin.digipin}{pin.confidence != null && ` · ${confidencePercent(pin.confidence)}% sure`}</div>
              {parts && (
                <div className="ai-ms">
                  Name {Math.round(parts.identity * 100)}% · Rivals {Math.round(parts.margin * 100)}% · Fits your location {Math.round(parts.plausibility * 100)}%
                </div>
              )}
            </>
          ) : state.phase === 'asking' ? 'Asking the customer to choose' : undefined}
        </Step>
        <Step title="Sent to driver" ms={state.timings?.total} done={sent}>
          {sent ? 'Driver has the pin' : pin ? 'Waiting for the customer to confirm' : undefined}
        </Step>
      </ol>

      <div className="ai-learned">
        <h3 className="ai-title">What the map learned</h3>
        {state.learned.length === 0 ? (
          <p>Nothing yet. Confirming your door or the driver arriving teaches it.</p>
        ) : (
          <ul>
            {state.learned.map((l, i) => (
              <li key={`${l.name}-${i}`}>
                {l.kind === 'home'
                  ? `Your door saved, private to you (${l.confirmations}×)`
                  : `${l.name}: ${l.confirmations} report${l.confirmations === 1 ? '' : 's'}, ${l.status === 'trusted' ? 'now shared with other callers' : 'only you see it until confirmed'}`}
              </li>
            ))}
          </ul>
        )}
        {state.learnNote && <p role="status">{state.learnNote}</p>}
        {onForget && <button type="button" className="btn-quiet ai-forget" onClick={onForget}>Delete my saved data</button>}
      </div>
    </section>
  );
}
