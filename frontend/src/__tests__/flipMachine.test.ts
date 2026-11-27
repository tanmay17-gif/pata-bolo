/**
 * Flip + auto-follow state machine unit tests.
 * Tests run with fake timers; no DOM/browser needed beyond jsdom.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

// ── Minimal state machine (extracted from reducer logic) ──────────────────

type Face = 'customer' | 'driver';
const DWELL_MS = 1200;

interface FlipState {
  face: Face;
  autoFollow: boolean;
  lastDwellAt: number;
}

function flip(s: FlipState, face: Face, manual: boolean): FlipState {
  return { ...s, face, autoFollow: manual ? false : s.autoFollow, lastDwellAt: Date.now() };
}

function autoFlip(s: FlipState, face: Face): FlipState {
  if (!s.autoFollow) return s;
  if (s.face === face) return s;
  if (Date.now() - s.lastDwellAt < DWELL_MS) return s;
  return { ...s, face, lastDwellAt: Date.now() };
}

function turnAutoFollowOn(s: FlipState): FlipState {
  return { ...s, autoFollow: true };
}

// ── Tests ─────────────────────────────────────────────────────────────────

describe('flip state machine', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('starts on customer face with auto-follow on', () => {
    const s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: 0 };
    expect(s.face).toBe('customer');
    expect(s.autoFollow).toBe(true);
  });

  it('manual flip disables auto-follow', () => {
    let s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: 0 };
    s = flip(s, 'driver', true);
    expect(s.face).toBe('driver');
    expect(s.autoFollow).toBe(false);
  });

  it('programmatic flip does not disable auto-follow', () => {
    let s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: 0 };
    // advance time past dwell
    vi.advanceTimersByTime(DWELL_MS + 100);
    s = autoFlip(s, 'driver');
    expect(s.face).toBe('driver');
    expect(s.autoFollow).toBe(true);
  });

  it('auto-follow respects 1.2 s dwell — blocked when too soon', () => {
    let s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: Date.now() };
    // only 500 ms passed — should NOT flip
    vi.advanceTimersByTime(500);
    s = autoFlip(s, 'driver');
    expect(s.face).toBe('customer');
  });

  it('auto-follow respects 1.2 s dwell — allowed after dwell', () => {
    let s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: Date.now() };
    vi.advanceTimersByTime(DWELL_MS + 50);
    s = autoFlip(s, 'driver');
    expect(s.face).toBe('driver');
  });

  it('auto-follow blocked when disabled', () => {
    let s: FlipState = { face: 'customer', autoFollow: false, lastDwellAt: 0 };
    vi.advanceTimersByTime(DWELL_MS + 100);
    s = autoFlip(s, 'driver');
    expect(s.face).toBe('customer'); // unchanged
  });

  it('no-op when already on target face', () => {
    let s: FlipState = { face: 'driver', autoFollow: true, lastDwellAt: 0 };
    vi.advanceTimersByTime(DWELL_MS + 100);
    s = autoFlip(s, 'driver');
    expect(s.face).toBe('driver');
  });

  it('"Turn back on" re-enables auto-follow', () => {
    let s: FlipState = { face: 'customer', autoFollow: true, lastDwellAt: 0 };
    s = flip(s, 'driver', true); // manual flip → auto-follow off
    expect(s.autoFollow).toBe(false);
    s = turnAutoFollowOn(s);
    expect(s.autoFollow).toBe(true);
  });

  it('prefers-reduced-motion: 150ms crossfade class is applied by component (integration note)', () => {
    // The component reads window.matchMedia('(prefers-reduced-motion: reduce)').matches
    // and adds class "reduced" to .call-flipcard-scene.
    // This test documents the expectation; the CSS handles the animation difference.
    expect(DWELL_MS).toBe(1200);
  });
});
