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
  use_fixture?: boolean;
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
  landmark?: string;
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
  tts: string;
  llm: boolean;
  llm_provider?: string;
  overpass: string;
  demo: boolean;
  lite: boolean;
}

export interface GuideStep {
  text: string;
  alt_text?: string | null;
  lat: number;
  lng: number;
  landmark: string | null;
  alt_landmark?: string | null;
  distance_m: number;
}

export interface GuideResponse {
  steps: GuideStep[];
  distance_m: number;
  route_coords?: Array<[number, number]>;
}

export interface CallTraceStep {
  step: string;
  ms: number;
  detail: string;
  data?: Record<string, any>;
}

export interface CallAction {
  to: 'driver' | 'customer';
  kind: 'speak' | 'show' | 'ask' | 'noop' | 'notify';
  text: string;
  lang: string;
  payload: Record<string, any> & {
    title?: string;
    body?: string;
    distance_m?: number | null;
    lat?: number;
    lng?: number;
    radius_m?: number;
    digipin?: string;
    confidence?: number;
    link?: string;
    guide?: any;
  };
}

export interface CallUtteranceResponse {
  call_id: string;
  intent: string;
  entities: Record<string, any>;
  status: string;
  pin?: { lat: number; lng: number; radius_m: number } | null;
  digipin?: string | null;
  confidence?: number;
  candidates?: Candidate[];
  constraints?: Constraint[];
  using_demo_data?: boolean;
  actions: CallAction[];
  trace: CallTraceStep[];
}

export interface CallScriptScene {
  id: string;
  speaker: 'customer' | 'driver';
  lang: string;
  text: string;
  fallback: CallUtteranceResponse;
}

export interface CallScript {
  customer_lang: string;
  driver_lang: string;
  gps: GPS;
  driver_pos: GPS;
  scenes: CallScriptScene[];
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

  encode: (lat: number, lng: number) =>
    apiFetch<{ digipin: string; lat: number; lng: number }>(`/api/encode?lat=${lat}&lng=${lng}`),

  guide: (from: string, to: string, lang: string, phrase?: string) =>
    apiFetch<GuideResponse>(
      `/api/guide?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&lang=${lang}${phrase ? `&phrase=${encodeURIComponent(phrase)}` : ''}`
    ),

  arrived: (data: { digipin: string; lat: number; lng: number; aliases?: Array<{ text: string; lang: string }> }) =>
    apiFetch<{ ok: boolean; saved: number }>('/api/arrived', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  memory: () => apiFetch<{ aliases: unknown[]; count: number }>('/api/memory'),

  models: () => apiFetch<Record<string, Record<string, { state: string; baked: boolean }>>>('/api/models'),

  signLink: (digipin: string, lang: string, phrase?: string) =>
    apiFetch<{ url: string; path: string }>(
      `/api/sign-link?digipin=${encodeURIComponent(digipin)}&l=${encodeURIComponent(lang)}${phrase ? `&t=${encodeURIComponent(phrase)}` : ''}`
    ),

  verifyLink: (digipin: string, lang: string, exp?: string | null, sig?: string | null) => {
    const q = new URLSearchParams({ digipin, l: lang });
    if (exp) q.set('exp', exp);
    if (sig) q.set('sig', sig);
    return apiFetch<{ valid: boolean; signed: boolean; reason?: string }>(`/api/verify-link?${q.toString()}`);
  },

  /** STT: upload WAV, get transcript. Returns null if server STT unavailable (use browser fallback). */
  stt: async (wavBlob: Blob, lang: string): Promise<{ text: string; ms: number; engine: string } | null> => {
    const form = new FormData();
    form.append('audio', wavBlob, 'audio.wav');
    form.append('lang', lang);
    const resp = await fetch(BASE + '/api/stt', { method: 'POST', body: form });
    if (resp.status === 503 || resp.status === 501 || resp.status === 429) return null;
    if (!resp.ok) return null;
    return resp.json();
  },

  /** TTS: returns audio/wav Blob + ms header or null if server TTS unavailable. */
  tts: async (text: string, lang: string): Promise<{ blob: Blob; ms: number } | null> => {
    const resp = await fetch(BASE + '/api/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, lang }),
    });
    if (resp.status === 501 || resp.status === 503 || resp.status === 429) return null;
    if (!resp.ok) return null;
    const msHeader = resp.headers.get('X-TTS-Ms');
    const blob = await resp.blob();
    return { blob, ms: msHeader ? Number(msHeader) : 0 };
  },

  createCall: (customer_lang: string, driver_lang: string, gps?: GPS | null) =>
    apiFetch<{ call_id: string; customer_lang: string; driver_lang: string }>('/api/call', {
      method: 'POST',
      body: JSON.stringify({ customer_lang, driver_lang, gps }),
    }),

  callUtterance: (
    callId: string,
    body: {
      speaker: 'customer' | 'driver';
      text: string;
      lang: string;
      gps?: GPS | null;
      driver_pos?: GPS | null;
      selected_pin?: GPS | null;
      selected_name?: string | null;
      use_fixture?: boolean;
    }
  ) =>
    apiFetch<CallUtteranceResponse>(`/api/call/${encodeURIComponent(callId)}/utterance`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  prefetch: (gps: GPS) =>
    apiFetch<{ status: string; count: number; radius_m?: number }>('/api/prefetch', {
      method: 'POST',
      body: JSON.stringify(gps),
    }),

  callScript: () => apiFetch<CallScript>('/api/call-script'),
};
