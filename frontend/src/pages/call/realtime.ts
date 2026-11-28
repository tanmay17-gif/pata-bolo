/**
 * Live call updates: SSE subscription to GET /api/call/{id}/events, with a polling
 * fallback (GET /api/call/{id}) for browsers or servers without the stream.
 */
import type { CallEventKind, CallStateBody } from '../../api';

export interface CallEventsHandle {
  close: () => void;
  /** True once the stream has opened and until it fails. */
  isConnected: () => boolean;
}

export interface CallEventsHandlers {
  onState: (kind: CallEventKind, state: CallStateBody) => void;
  /** Stream gave up (closed by the browser after an error, e.g. 404). */
  onFail?: () => void;
}

type EventSourceCtor = new (url: string) => EventSource;

/** Returns null when EventSource is unsupported; callers then rely on POST responses + polling. */
export function openCallEvents(
  url: string,
  handlers: CallEventsHandlers,
  ES: EventSourceCtor | undefined = typeof EventSource === 'undefined' ? undefined : EventSource,
): CallEventsHandle | null {
  if (!ES) return null;
  let es: EventSource;
  try {
    es = new ES(url);
  } catch {
    return null;
  }
  let connected = false;
  let closed = false;
  es.onopen = () => { connected = true; };
  es.addEventListener('state', (ev: Event) => {
    const data = (ev as MessageEvent).data;
    if (typeof data !== 'string') return;
    try {
      const parsed = JSON.parse(data) as { kind?: CallEventKind; state?: CallStateBody };
      if (parsed && parsed.kind && parsed.state) handlers.onState(parsed.kind, parsed.state);
    } catch {
      /* malformed event: ignore */
    }
  });
  es.onerror = () => {
    connected = false;
    // readyState 2 = CLOSED: the browser will not reconnect (bad status / content type).
    if (es.readyState === 2 && !closed) {
      closed = true;
      handlers.onFail?.();
    }
  };
  return {
    close: () => { closed = true; connected = false; es.close(); },
    isConnected: () => connected,
  };
}

export interface PollOptions {
  intervalMs?: number;
  maxMs?: number;
  signal?: AbortSignal;
}

/**
 * Poll `fetchState` every `intervalMs` until `done(state)` or `maxMs` elapses.
 * Resolves with the matching state, or null on timeout/abort. Fetch errors are retried.
 */
export function pollCallState(
  fetchState: () => Promise<CallStateBody>,
  done: (s: CallStateBody) => boolean,
  { intervalMs = 1000, maxMs = 8000, signal }: PollOptions = {},
): Promise<CallStateBody | null> {
  return new Promise(resolve => {
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout> | null = null;
    let finished = false;
    const finish = (v: CallStateBody | null) => {
      if (finished) return;
      finished = true;
      if (timer) clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      resolve(v);
    };
    const onAbort = () => finish(null);
    if (signal?.aborted) { finish(null); return; }
    signal?.addEventListener('abort', onAbort, { once: true });

    const tick = async () => {
      if (finished) return;
      try {
        const s = await fetchState();
        if (finished) return;
        if (done(s)) { finish(s); return; }
      } catch {
        /* retry */
      }
      if (finished) return;
      if (Date.now() - started + intervalMs > maxMs) { finish(null); return; }
      timer = setTimeout(tick, intervalMs);
    };
    timer = setTimeout(tick, intervalMs);
  });
}
