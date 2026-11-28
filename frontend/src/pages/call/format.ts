import type { CallTimings, CallTraceStep } from '../../api';
import type { Lang } from '../../i18n/translations';

export const LANGS: Lang[] = ['hi', 'en', 'mr', 'ta'];
export const LANG_LABELS: Record<Lang, string> = { hi: 'हिन्दी', en: 'English', mr: 'मराठी', ta: 'தமிழ்' };

/** DIGIPIN as 3-3-4 groups ("4P3-JK7-9M2Q"); anything not 10 characters is returned as-is. */
export function formatDigipin(dp: string): string {
  const clean = dp.replace(/[-\s]/g, '');
  if (clean.length === 10) return `${clean.slice(0, 3)}-${clean.slice(3, 6)}-${clean.slice(6)}`;
  return dp;
}

export type ConfidenceLevel = 'high' | 'medium' | 'low';

export function confidenceLevel(c: number): ConfidenceLevel {
  return c >= 0.8 ? 'high' : c >= 0.6 ? 'medium' : 'low';
}

export function confidencePercent(c: number): number {
  return Math.round(Math.max(0, Math.min(1, c)) * 100);
}

export function fmtTimer(sec: number): string {
  const m = String(Math.floor(sec / 60)).padStart(2, '0');
  const s = String(sec % 60).padStart(2, '0');
  return `${m}:${s}`;
}

export function fmtDistance(m: number | null | undefined): string | null {
  if (typeof m !== 'number' || !Number.isFinite(m)) return null;
  return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`;
}

/** Minutes at ~15 km/h city speed (same rule as the backend's ASK_DISTANCE reply). */
export function etaMinutes(distanceM: number | null | undefined): number | null {
  if (typeof distanceM !== 'number' || !Number.isFinite(distanceM)) return null;
  return Math.max(1, Math.round(distanceM / 250));
}

/**
 * Prefer server `timings_ms`; otherwise read the matching trace rows. `roundTripMs` is the
 * client-measured request time, used as the total when the server does not send one.
 */
export function deriveTimings(
  timings: CallTimings | undefined | null,
  trace: CallTraceStep[] | undefined,
  roundTripMs?: number,
): CallTimings | null {
  const intent = timings?.intent ?? trace?.find(r => r.step === 'intent')?.ms;
  const resolve = timings?.resolve ?? trace?.find(r => r.step === 'resolver_total')?.ms;
  const total = timings?.total ?? roundTripMs;
  if (intent == null && resolve == null && total == null) return null;
  return { intent, resolve, total };
}

export function fmtMs(ms: number | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms)} ms`;
}

/** Rough metres between two points (for alternative chips when the server sends no distance). */
export function distanceM(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const R = 6371000;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
