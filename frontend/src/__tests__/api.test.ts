import { describe, it, expect, vi, afterEach } from 'vitest';
import { apiFetch, ApiError, api } from '../api';

function hangingFetch() {
  return vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
  }));
}

describe('apiFetch request hygiene', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('aborts after the default 10 s timeout with a timed-out ApiError', async () => {
    vi.useFakeTimers();
    const f = hangingFetch();
    vi.stubGlobal('fetch', f);
    const p = apiFetch('/api/health');
    const assertion = expect(p).rejects.toMatchObject({ name: 'ApiError', timedOut: true, status: -1 });
    await vi.advanceTimersByTimeAsync(9_999);
    expect((f.mock.calls[0][1] as RequestInit).signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(2);
    await assertion;
  });

  it('honours a custom timeout', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', hangingFetch());
    const p = apiFetch('/api/health', undefined, { timeoutMs: 500 });
    const assertion = expect(p).rejects.toBeInstanceOf(ApiError);
    await vi.advanceTimersByTimeAsync(501);
    await assertion;
  });

  it('cancels with the caller signal (reset) as an AbortError, not a timeout', async () => {
    vi.stubGlobal('fetch', hangingFetch());
    const ctrl = new AbortController();
    const p = apiFetch('/api/health', undefined, { signal: ctrl.signal });
    ctrl.abort();
    await expect(p).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('exposes the HTTP status (404 triggers call recreation)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('gone', { status: 404 })));
    await expect(api.getCall('abc')).rejects.toMatchObject({ status: 404 });
  });

  it('sends area_hint in the utterance body', async () => {
    const f = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: 1 }), { status: 200 }));
    vi.stubGlobal('fetch', f);
    await api.callUtterance('c1', { speaker: 'customer', text: 'x', lang: 'hi', area_hint: 'Dadar' });
    expect(JSON.parse((f.mock.calls[0][1] as RequestInit).body as string).area_hint).toBe('Dadar');
    expect(api.callEventsUrl('c 1')).toMatch(/\/api\/call\/c%201\/events$/);
  });
});
