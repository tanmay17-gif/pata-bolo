import { useEffect, useState } from 'react';
import type { CallTimings } from '../../api';
import { fmtMs } from './format';

export interface ResolveProgressStrings {
  findingLocation: string;
  stageIntent: string;
  stageResolve: string;
  stageTotal: string;
}

/**
 * While waiting: an indeterminate spinner and the real elapsed time. After the response:
 * the server's stage timings (intent, resolve, total). No invented percentages.
 */
export default function ResolveProgress({
  startedAt, timings, s,
}: {
  startedAt: number | null;
  timings: CallTimings | null;
  s: ResolveProgressStrings;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (startedAt == null) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(t);
  }, [startedAt]);

  if (startedAt != null) {
    return (
      <div className="resolve-progress waiting">
        <span className="resolve-spinner" aria-hidden="true" />
        <span>{s.findingLocation}</span>
        <span className="resolve-elapsed">{((now - startedAt) / 1000).toFixed(1)} s</span>
      </div>
    );
  }
  if (!timings) return null;
  return (
    <dl className="resolve-progress done">
      <div><dt>{s.stageIntent}</dt><dd>{fmtMs(timings.intent)}</dd></div>
      <div><dt>{s.stageResolve}</dt><dd>{fmtMs(timings.resolve)}</dd></div>
      <div><dt>{s.stageTotal}</dt><dd>{fmtMs(timings.total)}</dd></div>
    </dl>
  );
}
