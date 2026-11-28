import { describe, it, expect, vi, afterEach } from 'vitest';
import { openCallEvents, pollCallState } from '../pages/call/realtime';
import type { CallStateBody } from '../api';

class FakeES {
  static last: FakeES | null = null;
  readyState = 0;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  listeners: Record<string, Array<(e: MessageEvent) => void>> = {};
  closed = false;
  constructor(public url: string) { FakeES.last = this; }
  addEventListener(name: string, fn: (e: MessageEvent) => void) { (this.listeners[name] ??= []).push(fn); }
  emit(name: string, data: string) { this.listeners[name]?.forEach(fn => fn({ data } as MessageEvent)); }
  close() { this.closed = true; this.readyState = 2; }
}

const STATE: CallStateBody = { call_id: 'c1', digipin: '4FK5958828', pin: { lat: 1, lng: 2, radius_m: 20 }, pin_confirmed: true };

describe('call event stream', () => {
  it('returns null when EventSource is unsupported (fallback path)', () => {
    expect(openCallEvents('/x', { onState: vi.fn() }, undefined)).toBeNull();
  });

  it('delivers parsed "state" events and ignores malformed ones', () => {
    const onState = vi.fn();
    const h = openCallEvents('/api/call/c1/events', { onState }, FakeES as unknown as new (u: string) => EventSource)!;
    const es = FakeES.last!;
    es.onopen?.();
    expect(h.isConnected()).toBe(true);
    es.emit('state', JSON.stringify({ kind: 'pin', state: STATE }));
    es.emit('state', '{not json');
    es.emit('state', JSON.stringify({ kind: 'guide' }));
    expect(onState).toHaveBeenCalledTimes(1);
    expect(onState).toHaveBeenCalledWith('pin', STATE);
    h.close();
    expect(es.closed).toBe(true);
    expect(h.isConnected()).toBe(false);
  });

  it('reports failure once the browser closes the stream (e.g. 404)', () => {
    const onFail = vi.fn();
    const h = openCallEvents('/x', { onState: vi.fn(), onFail }, FakeES as unknown as new (u: string) => EventSource)!;
    const es = FakeES.last!;
    es.readyState = 0; // reconnecting: not a failure yet
    es.onerror?.();
    expect(onFail).not.toHaveBeenCalled();
    es.readyState = 2;
    es.onerror?.();
    expect(onFail).toHaveBeenCalledTimes(1);
    expect(h.isConnected()).toBe(false);
  });
});

describe('guidance polling fallback', () => {
  afterEach(() => vi.useRealTimers());

  it('polls every second until guidance arrives', async () => {
    vi.useFakeTimers();
    let n = 0;
    const fetchState = vi.fn(async () => {
      n += 1;
      return n < 3 ? STATE : { ...STATE, last_guidance: { steps: [{ text: 'Turn right', lat: 1, lng: 2, landmark: null, distance_m: 10 }], distance_m: 10 } };
    });
    const p = pollCallState(fetchState, s => Boolean(s.last_guidance));
    await vi.advanceTimersByTimeAsync(3000);
    const res = await p;
    expect(fetchState).toHaveBeenCalledTimes(3);
    expect(res?.last_guidance?.steps[0].text).toBe('Turn right');
  });

  it('gives up after 8 s and stops on abort', async () => {
    vi.useFakeTimers();
    const fetchState = vi.fn(async () => STATE);
    const p = pollCallState(fetchState, () => false, { intervalMs: 1000, maxMs: 8000 });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await p).toBeNull();
    expect(fetchState.mock.calls.length).toBeLessThanOrEqual(8);

    const ctrl = new AbortController();
    const f2 = vi.fn(async () => STATE);
    const p2 = pollCallState(f2, () => false, { signal: ctrl.signal });
    ctrl.abort();
    expect(await p2).toBeNull();
    await vi.advanceTimersByTimeAsync(3000);
    expect(f2).not.toHaveBeenCalled();
  });
});
