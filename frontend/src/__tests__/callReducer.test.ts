/**
 * Tab + auto-follow state machine (replaces the flip-card tests).
 * The reducer is pure; `now` is passed explicitly so no timers are needed.
 */
import { describe, it, expect } from 'vitest';
import { callReducer, createInitialState, DWELL_MS, PARTY_TAB, tabParty, type CallState } from '../pages/call/callReducer';

const base = (over: Partial<CallState> = {}) => createInitialState(over);

describe('tab / auto-follow state machine', () => {
  it('starts on the Call tab with auto-follow on', () => {
    const s = base();
    expect(s.tab).toBe('call');
    expect(s.autoFollow).toBe(true);
    expect(tabParty(s.tab)).toBe('customer');
  });

  it('manual tab choice disables auto-follow', () => {
    const s = callReducer(base(), { type: 'FOCUS', tab: 'driver', manual: true, now: 1000 });
    expect(s.tab).toBe('driver');
    expect(s.autoFollow).toBe(false);
  });

  it('programmatic follow does not disable auto-follow', () => {
    const s = callReducer(base(), { type: 'AUTO_FOCUS', party: 'driver', now: DWELL_MS + 100 });
    expect(s.tab).toBe('driver');
    expect(s.autoFollow).toBe(true);
  });

  it('respects the 1.2 s dwell: blocked when too soon', () => {
    const s0 = base({ lastDwellAt: 10_000 });
    const s = callReducer(s0, { type: 'AUTO_FOCUS', party: 'driver', now: 10_500 });
    expect(s.tab).toBe('call');
    expect(s.pendingTab).toBe('driver'); // remembered, so the flip is not lost
    const back = callReducer(s, { type: 'AUTO_FOCUS', party: 'customer', now: 10_600 });
    expect(back.pendingTab).toBeNull();
  });

  it('respects the 1.2 s dwell: allowed after the dwell', () => {
    const s0 = base({ lastDwellAt: 10_000 });
    const s = callReducer(s0, { type: 'AUTO_FOCUS', party: 'driver', now: 10_000 + DWELL_MS + 50 });
    expect(s.tab).toBe('driver');
    expect(s.lastDwellAt).toBe(10_000 + DWELL_MS + 50);
  });

  it('is blocked while auto-follow is off', () => {
    const s = callReducer(base({ autoFollow: false }), { type: 'AUTO_FOCUS', party: 'driver', now: 99_999 });
    expect(s.tab).toBe('call');
  });

  it('is a no-op when already on the party tab (dwell clock unchanged)', () => {
    const s0 = base({ tab: 'driver', lastDwellAt: 5 });
    const s = callReducer(s0, { type: 'AUTO_FOCUS', party: 'driver', now: 99_999 });
    expect(s).toBe(s0);
  });

  it('"Turn back on" re-enables auto-follow', () => {
    let s = callReducer(base(), { type: 'FOCUS', tab: 'driver', manual: true, now: 1 });
    expect(s.autoFollow).toBe(false);
    s = callReducer(s, { type: 'AUTO_FOLLOW_ON' });
    expect(s.autoFollow).toBe(true);
  });

  it('follows away from the Trace tab and maps parties to tabs', () => {
    expect(PARTY_TAB).toEqual({ customer: 'call', driver: 'driver' });
    expect(tabParty('ai')).toBeNull();
    const s = callReducer(base({ tab: 'ai' }), { type: 'AUTO_FOCUS', party: 'customer', now: DWELL_MS * 2 });
    expect(s.tab).toBe('call');
  });
});

describe('pin state', () => {
  const pin = { lat: 19, lng: 72, radius_m: 20, digipin: '4FK5958828', confidence: null, confirmed: true };

  it('a confirmed pin replaces the provisional marker and opens the popup', () => {
    let s = callReducer(base(), { type: 'RESOLVING', provisional: { lat: 19.1, lng: 72.1, acc: 30 }, now: 1 });
    expect(s.phase).toBe('resolving');
    expect(s.provisional).not.toBeNull();
    s = callReducer(s, { type: 'SET_PIN', pin });
    expect(s.provisional).toBeNull();
    expect(s.popupOpen).toBe(true);
    expect(s.phase).toBe('placed');
  });

  it('stream merge fills gaps without overwriting known fields', () => {
    let s = callReducer(base(), { type: 'SET_PIN', pin: { ...pin, placeName: 'Hari Sweets' } });
    s = callReducer(s, { type: 'MERGE_PIN', pin: { ...pin, confidence: 0.86, placeName: 'Other', relation: 'opposite' } });
    expect(s.pin?.placeName).toBe('Hari Sweets');
    expect(s.pin?.confidence).toBe(0.86);
    expect(s.pin?.relation).toBe('opposite');
  });

  it('reset keeps languages and bumps the session key', () => {
    let s = callReducer(base(), { type: 'SET_DRIVER_LANG', lang: 'mr' });
    s = callReducer(s, { type: 'SET_PIN', pin });
    s = callReducer(s, { type: 'RESET' });
    expect(s.pin).toBeNull();
    expect(s.driverLang).toBe('mr');
    expect(s.sessionKey).toBe(1);
  });
});
