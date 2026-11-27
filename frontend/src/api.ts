// API client for Pata Bolo backend

export interface GPS {
  lat: number;
  lng: number;
  acc: number;
}

export interface ResolveRequest {
  transcript: string;
  lang: string;
  gps?: GPS | null;
  whisper?: boolean;
  area_hint?: string;
}

export interface Candidate {
  name: string;
  lat: number;
  lng: number;
  score: number;
  source: string;
}

export interface Constraint {
  lat: number;
  lng: number;
  kind: string;
}

export interface ResolveResponse {
  status: 'ok' | 'ambiguous' | 'no_match' | 'low_confidence' | 'teach';
  pin: { lat: number; lng: number; radius_m: number } | null;
  digipin: string | null;
  confidence: number;
  parsed: Array<{ text: string; relation: string; category?: string; hints: Record<string, string>; extras: Record<string, unknown> }>;
  candidates: Candidate[];
  constraints: Constraint[];
  readback: { text: string; lang: string; roman?: string | null };
  question?: { text: string; options: Array<{ label: string; lat: number; lng: number }> };
  overpass_source?: string;
}

export interface ConfigResponse {
  stt: string;
  llm: boolean;
  llm_provider?: string;
  overpass: string;
  demo: boolean;
}

const BASE = import.meta.env.DEV ? 'http://localhost:8000' : '';

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) throw new Error(`API error ${resp.status}: ${await resp.text()}`);
  return resp.json();
}

export const api = {
  health: () => apiFetch<{ ok: boolean }>('/api/health'),

  config: () => apiFetch<ConfigResponse>('/api/config'),

  resolve: (req: ResolveRequest) =>
    apiFetch<ResolveResponse>('/api/resolve', {
      method: 'POST',
      body: JSON.stringify(req),
    }),

  confirm: (data: { pin: { lat: number; lng: number }; digipin: string; aliases: Array<{ text: string; lang: string }> }) =>
    apiFetch<{ ok: boolean; saved: number }>('/api/confirm', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  decode: (digipin: string) =>
    apiFetch<{ lat: number; lng: number }>(`/api/decode?digipin=${encodeURIComponent(digipin)}`),

  guide: (from: string, to: string, lang: string) =>
    apiFetch<{ steps: Array<{ text: string; lat: number; lng: number; landmark: string | null; distance_m: number }>; distance_m: number }>(
      `/api/guide?from_=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&lang=${lang}`
    ),

  arrived: (data: { digipin: string; lat: number; lng: number; aliases?: Array<{ text: string; lang: string }> }) =>
    apiFetch<{ ok: boolean; saved: number }>('/api/arrived', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  memory: () => apiFetch<{ aliases: unknown[]; count: number }>('/api/memory'),
};
