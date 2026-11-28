import { Fragment, useState } from 'react';
import { ChevronUp, X } from 'lucide-react';
import type { CallTimings, CallTraceStep } from '../../api';
import type { Candidate, LayerNode } from './types';
import { fmtMs } from './format';

const NODES: Array<{ key: LayerNode; label: string }> = [
  { key: 'heard', label: 'Heard' },
  { key: 'understood', label: 'Understood' },
  { key: 'placed', label: 'Placed' },
  { key: 'delivered', label: 'Delivered' },
];
const NODE_ORDER: Record<LayerNode, number> = { heard: 0, understood: 1, placed: 2, delivered: 3, idle: -1 };

export function traceFlags(trace: CallTraceStep[]) {
  const fixtureNotice = trace.some(row => row.data?.fixture_notice === true);
  const slowSource = trace.some(row =>
    row.step === 'deadline' ||
    row.data?.timeout === true ||
    Boolean(row.data?.error) ||
    (typeof row.data?.http_status === 'number' && row.data.http_status >= 400),
  );
  return { fixtureNotice, slowSource };
}

/** Pipeline status: Heard -> Understood -> Placed -> Delivered, with a traveling dot. */
export function LayerStrip({
  status, text, trace, demoRunning, expanded, onToggle, controls = 'trace-sheet', compact = false,
}: {
  status: LayerNode;
  text: string;
  trace: CallTraceStep[];
  demoRunning: boolean;
  expanded: boolean;
  onToggle: () => void;
  controls?: string;
  compact?: boolean;
}) {
  const activeIdx = NODE_ORDER[status] ?? -1;
  const processing = status !== 'idle' && status !== 'delivered';
  const { fixtureNotice, slowSource } = traceFlags(trace);

  return (
    <button
      type="button"
      className={`layer-strip${compact ? ' compact' : ''}`}
      onClick={onToggle}
      aria-expanded={expanded}
      aria-controls={controls}
      aria-label={compact ? `Trace: ${text || 'idle'}` : undefined}
    >
      <span className="layer-nodes" aria-hidden={compact ? true : undefined}>
        {NODES.map((n, i) => {
          const done = activeIdx > i;
          const active = activeIdx === i;
          return (
            <Fragment key={n.key}>
              <span className={`layer-node${done ? ' done' : active ? ' active' : ''}`}>
                <span className="layer-node-dot" />
                {!compact && <span className="layer-node-label">{n.label}{done && <span className="sr-only"> (done)</span>}</span>}
              </span>
              {i < NODES.length - 1 && (
                <span className={`layer-connector${processing && active ? ' traveling' : done ? ' done' : ''}`}>
                  <span className="layer-connector-line" />
                  {processing && active && <span className="layer-traveling-dot" />}
                </span>
              )}
            </Fragment>
          );
        })}
      </span>
      {!compact && (
        <span className="layer-meta">
          {demoRunning && <span className="call-badge">Scripted demo</span>}
          {fixtureNotice && <span className="trace-warning">Using demo data</span>}
          {slowSource && <span className="trace-warning">Slow source</span>}
          <span className="layer-text">{text || 'Tap the mic or run the demo.'}</span>
          <ChevronUp size={16} strokeWidth={1.75} aria-hidden="true" className={`layer-chevron${expanded ? ' open' : ''}`} />
        </span>
      )}
      {compact && <span className="layer-compact-label">Trace</span>}
    </button>
  );
}

export function TraceSheet({
  id = 'trace-sheet', trace, timings, candidates, tab, onTab, onClose, overlay = false,
}: {
  id?: string;
  trace: CallTraceStep[];
  timings: CallTimings | null;
  candidates: Candidate[];
  tab: 'trace' | 'connect';
  onTab: (t: 'trace' | 'connect') => void;
  onClose?: () => void;
  overlay?: boolean;
}) {
  const { fixtureNotice, slowSource } = traceFlags(trace);
  const body = (
    <div id={id} className={`trace-sheet${overlay ? ' overlay' : ''}`} role={overlay ? 'dialog' : 'region'} aria-modal={overlay ? 'true' : undefined} aria-label="Layer details">
      <div className="trace-sheet-head">
        <div className="trace-sheet-tabs" role="tablist" aria-label="Layer details">
          {(['trace', 'connect'] as const).map(k => (
            <button
              key={k}
              type="button"
              role="tab"
              id={`${id}-tab-${k}`}
              aria-controls={`${id}-panel-${k}`}
              aria-selected={tab === k}
              tabIndex={tab === k ? 0 : -1}
              className={`trace-tab${tab === k ? ' active' : ''}`}
              onClick={() => onTab(k)}
              onKeyDown={e => {
                if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                  e.preventDefault();
                  const next = k === 'trace' ? 'connect' : 'trace';
                  onTab(next);
                  (document.getElementById(`${id}-tab-${next}`) as HTMLButtonElement | null)?.focus();
                }
              }}
            >
              {k === 'trace' ? 'Trace' : 'How it connects'}
            </button>
          ))}
        </div>
        {onClose && (
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close trace">
            <X size={18} strokeWidth={1.75} aria-hidden="true" />
          </button>
        )}
      </div>

      {tab === 'trace' ? (
        <div className="trace-body" role="tabpanel" id={`${id}-panel-trace`} aria-labelledby={`${id}-tab-trace`}>
          {timings && (
            <p className="trace-timings">
              Intent {fmtMs(timings.intent)} · Resolve {fmtMs(timings.resolve)} · Total {fmtMs(timings.total)}
            </p>
          )}
          {trace.length === 0 ? (
            <p className="trace-empty">No trace yet. Send an utterance first.</p>
          ) : (
            <div className="trace-table-wrap">
              <table className="trace-table">
                <thead><tr><th scope="col">Step</th><th scope="col">ms</th><th scope="col">Detail</th></tr></thead>
                <tbody>
                  {trace.map((row, i) => (
                    <tr key={i}>
                      <td>{row.step}</td>
                      <td className="trace-ms">{Number.isFinite(row.ms) ? row.ms.toFixed(1) : '—'}</td>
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
            </div>
          )}
          {fixtureNotice && <p className="trace-note">Using demo data for this location result.</p>}
          {slowSource && <p className="trace-note">A map source was slow or unavailable. The trace shows its status and any fallback used.</p>}
          {candidates.length > 0 && (
            <details className="trace-why">
              <summary>Why this pin</summary>
              <ul>
                {candidates.slice(0, 10).map((c, i) => (
                  <li key={i}>{c.chosen ? 'Chosen: ' : ''}{c.name} ({Math.round(c.score * 100)}%)</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ) : (
        <div className="trace-body" role="tabpanel" id={`${id}-panel-connect`} aria-labelledby={`${id}-tab-connect`}>
          <ConnectDiagram />
        </div>
      )}
    </div>
  );
  if (!overlay) return body;
  return (
    <>
      <div className="trace-sheet-scrim" onClick={onClose} aria-hidden="true" />
      {body}
    </>
  );
}

export function ConnectDiagram() {
  const [view, setView] = useState<'today' | 'next'>('today');
  return (
    <div className="connect-diagram">
      <div className="connect-tabs">
        <button type="button" aria-pressed={view === 'today'} className={`connect-tab${view === 'today' ? ' active' : ''}`} onClick={() => setView('today')}>
          Today (this prototype)
        </button>
        <button type="button" aria-pressed={view === 'next'} className={`connect-tab${view === 'next' ? ' active' : ''}`} onClick={() => setView('next')}>
          Next (live calls)
        </button>
      </div>
      {view === 'today' ? (
        <svg className="connect-svg" viewBox="0 0 320 80" role="img" aria-label="Architecture diagram: today">
          <rect x="2" y="20" width="80" height="40" rx="8" fill="var(--surface)" stroke="var(--border)" strokeWidth="1.5" />
          <text x="42" y="43" textAnchor="middle" className="svg-label">Customer panel</text>
          <rect x="120" y="20" width="80" height="40" rx="8" fill="var(--accent)" opacity="0.15" stroke="var(--accent)" strokeWidth="1.5" />
          <text x="160" y="43" textAnchor="middle" className="svg-label svg-accent">Pata Bolo layer</text>
          <rect x="238" y="20" width="80" height="40" rx="8" fill="var(--ink)" stroke="var(--border)" strokeWidth="1.5" />
          <text x="278" y="43" textAnchor="middle" className="svg-label svg-light">Driver map</text>
          <line x1="82" y1="40" x2="120" y2="40" stroke="var(--border)" strokeWidth="1.5" />
          <line x1="200" y1="40" x2="238" y2="40" stroke="var(--border)" strokeWidth="1.5" />
        </svg>
      ) : (
        <>
          <svg className="connect-svg" viewBox="0 0 320 100" role="img" aria-label="Architecture diagram: next (planned)">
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
