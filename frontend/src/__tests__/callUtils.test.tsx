import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import Tabs from '../pages/call/Tabs';
import { classifyFix, isBetterFix, useReducedMotion } from '../pages/call/hooks';
import { confidenceLevel, deriveTimings, formatDigipin } from '../pages/call/format';
import { requiredSilenceMs } from '../voice/whisper';
import type { Tab } from '../pages/call/types';

function TabsHarness() {
  const [tab, setTab] = useState<Tab>('call');
  return (
    <Tabs
      label="Call views"
      active={tab}
      onSelect={setTab}
      tabs={[{ id: 'call', label: 'Call' }, { id: 'driver', label: 'Driver' }, { id: 'ai', label: 'AI' }]}
    />
  );
}

describe('Tabs (roving tabindex)', () => {
  it('only the selected tab is focusable; arrows, Home and End move selection', () => {
    render(<TabsHarness />);
    const [call, driver, trace] = screen.getAllByRole('tab');
    expect(call.getAttribute('tabindex')).toBe('0');
    expect(driver.getAttribute('tabindex')).toBe('-1');
    fireEvent.keyDown(call, { key: 'ArrowRight' });
    expect(driver.getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(driver);
    fireEvent.keyDown(driver, { key: 'End' });
    expect(trace.getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(trace, { key: 'ArrowRight' });
    expect(call.getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(call, { key: 'ArrowLeft' });
    expect(trace.getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tablist').getAttribute('aria-label')).toBe('Call views');
  });
});

describe('useReducedMotion', () => {
  it('follows OS changes through the media query listener', () => {
    let listener: (() => void) | null = null;
    const mql = { matches: false, addEventListener: (_: string, fn: () => void) => { listener = fn; }, removeEventListener: vi.fn() };
    vi.stubGlobal('matchMedia', vi.fn(() => mql));
    const { result } = renderHook(() => useReducedMotion());
    expect(result.current).toBe(false);
    act(() => { mql.matches = true; listener?.(); });
    expect(result.current).toBe(true);
    vi.unstubAllGlobals();
  });
});

describe('call helpers', () => {
  it('classifies GPS fixes and ignores > 1000 m', () => {
    expect(classifyFix(20)).toBe('precise');
    expect(classifyFix(400)).toBe('approximate');
    expect(classifyFix(1500)).toBe('off');
    expect(classifyFix(undefined)).toBe('off');
  });

  it('keeps the sharper phone fix unless it is old or the person really moved', () => {
    const good = { lat: 19.076, lng: 72.8777, acc: 20 };
    const vague = { lat: 19.0765, lng: 72.8777, acc: 150 };
    expect(isBetterFix(good, vague, 1000)).toBe(false);
    expect(isBetterFix(vague, good, 1000)).toBe(true);
    expect(isBetterFix(good, vague, 60_000)).toBe(true);
    expect(isBetterFix(good, { ...vague, lat: 19.09 }, 1000)).toBe(true);
  });

  it('formats DIGIPIN 3-3-4 and confidence levels', () => {
    expect(formatDigipin('4P3JK79M2Q')).toBe('4P3-JK7-9M2Q');
    expect(formatDigipin('4P3-JK7-9M2Q')).toBe('4P3-JK7-9M2Q');
    expect(confidenceLevel(0.86)).toBe('high');
    expect(confidenceLevel(0.7)).toBe('medium');
    expect(confidenceLevel(0.2)).toBe('low');
  });

  it('prefers server timings, else trace rows and the measured round trip', () => {
    expect(deriveTimings({ intent: 1, resolve: 2, total: 3 }, [], 99)).toEqual({ intent: 1, resolve: 2, total: 3 });
    expect(deriveTimings(undefined, [{ step: 'intent', ms: 0.8, detail: '' }, { step: 'resolver_total', ms: 412, detail: '' }], 530))
      .toEqual({ intent: 0.8, resolve: 412, total: 530 });
    expect(deriveTimings(undefined, [], undefined)).toBeNull();
  });

  it('silence end-point: 700 ms, but 1200 ms while speech is under 800 ms', () => {
    expect(requiredSilenceMs(300)).toBe(1200);
    expect(requiredSilenceMs(799)).toBe(1200);
    expect(requiredSilenceMs(800)).toBe(700);
    expect(requiredSilenceMs(5000)).toBe(700);
    expect(requiredSilenceMs(5000, 1500)).toBe(1500);
  });
});
