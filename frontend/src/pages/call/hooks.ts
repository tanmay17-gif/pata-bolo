import { useEffect, useRef, useState, type MutableRefObject } from 'react';
import type { GPS } from '../../api';
import type { Layout } from './types';

function getMql(query: string): MediaQueryList | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return null;
  try {
    return window.matchMedia(query);
  } catch {
    return null;
  }
}

function subscribe(mql: MediaQueryList, fn: () => void): () => void {
  if (typeof mql.addEventListener === 'function') {
    mql.addEventListener('change', fn);
    return () => mql.removeEventListener('change', fn);
  }
  // Safari < 14
  const legacy = mql as MediaQueryList & { addListener?: (f: () => void) => void; removeListener?: (f: () => void) => void };
  legacy.addListener?.(fn);
  return () => legacy.removeListener?.(fn);
}

export function useMediaQuery(query: string, fallback = false): boolean {
  const [matches, setMatches] = useState(() => getMql(query)?.matches ?? fallback);
  useEffect(() => {
    const mql = getMql(query);
    if (!mql) return;
    const update = () => setMatches(Boolean(mql.matches));
    update();
    return subscribe(mql, update);
  }, [query]);
  return matches;
}

/** Live prefers-reduced-motion (updates when the OS setting changes). */
export function useReducedMotion(): boolean {
  return useMediaQuery('(prefers-reduced-motion: reduce)', false);
}

/** desktop > 1024 px, tablet 481–1024 px, mobile <= 480 px. Desktop when matchMedia is missing. */
export function useLayout(): Layout {
  const hasMql = getMql('(min-width: 1025px)') !== null;
  const desktop = useMediaQuery('(min-width: 1025px)', true);
  const tablet = useMediaQuery('(min-width: 481px)', true);
  if (!hasMql) return 'desktop';
  return desktop ? 'desktop' : tablet ? 'tablet' : 'mobile';
}

export type GpsQuality = 'precise' | 'approximate' | 'off';

export const MAX_GPS_ACC_M = 1000;
export const PRECISE_GPS_ACC_M = 100;

export function classifyFix(acc: number | null | undefined): GpsQuality {
  if (typeof acc !== 'number' || !Number.isFinite(acc) || acc > MAX_GPS_ACC_M) return 'off';
  return acc <= PRECISE_GPS_ACC_M ? 'precise' : 'approximate';
}

export interface GpsHandle {
  /** Latest usable fix (accuracy <= 1000 m) or null. Read in callbacks; never a dependency. */
  ref: MutableRefObject<GPS | null>;
  quality: GpsQuality;
  /** Resolves with the first usable fix, or null after `timeoutMs`. */
  waitForFix: (timeoutMs: number) => Promise<GPS | null>;
}

export function useGps(): GpsHandle {
  const ref = useRef<GPS | null>(null);
  const [quality, setQuality] = useState<GpsQuality>('off');
  const waitersRef = useRef<Array<(g: GPS | null) => void>>([]);

  useEffect(() => {
    if (typeof navigator === 'undefined' || !('geolocation' in navigator) || !navigator.geolocation) return;
    const onFix = (pos: GeolocationPosition) => {
      const acc = pos.coords.accuracy;
      const q = classifyFix(acc);
      ref.current = q === 'off' ? null : { lat: pos.coords.latitude, lng: pos.coords.longitude, acc };
      setQuality(prev => (prev === q ? prev : q));
      if (ref.current) {
        const waiters = waitersRef.current;
        waitersRef.current = [];
        waiters.forEach(w => w(ref.current));
      }
    };
    const onErr = () => {
      // Denied or unavailable: nobody should keep waiting for a first fix.
      const waiters = waitersRef.current;
      waitersRef.current = [];
      waiters.forEach(w => w(ref.current));
    };
    const geo = navigator.geolocation;
    geo.getCurrentPosition(onFix, onErr, {
      enableHighAccuracy: true, maximumAge: 0, timeout: 8000,
    });
    const wid = geo.watchPosition(onFix, onErr, {
      enableHighAccuracy: true, maximumAge: 5000,
    });
    return () => geo.clearWatch(wid);
  }, []);

  const waitForFix = useRef((timeoutMs: number) => new Promise<GPS | null>(resolve => {
    if (ref.current) { resolve(ref.current); return; }
    if (typeof navigator === 'undefined' || !navigator.geolocation) { resolve(null); return; }
    let done = false;
    const finish = (g: GPS | null) => { if (!done) { done = true; resolve(g); } };
    waitersRef.current.push(finish);
    setTimeout(() => finish(ref.current), timeoutMs);
  })).current;

  return { ref, quality, waitForFix };
}
