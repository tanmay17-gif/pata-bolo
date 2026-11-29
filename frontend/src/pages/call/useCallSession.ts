/**
 * Call session: reducer + API + live updates (SSE with polling fallback) + demo runner.
 *
 * Request hygiene: one utterance in flight at a time (duplicates are ignored), every
 * request has a timeout (api.ts) and is cancelled by reset/unmount through the session
 * AbortController. The call is created at mount (with GPS when a fix arrives quickly)
 * and recreated when the server forgets it (404).
 */
import { useCallback, useEffect, useReducer, useRef, type Dispatch } from 'react';
import {
  api, ApiError, isAbortError,
  type CallAction, type CallAlternative, type CallEventKind, type CallScript, type CallStateBody,
  type CallUtteranceRequest, type CallUtteranceResponse, type GPS, type GuideResponse,
} from '../../api';
import type { Lang } from '../../i18n/translations';
import { cancelTTS, speak, whenSpeechIdle } from '../../voice/tts';
import { callReducer, createInitialState, type Action, type CallState } from './callReducer';
import { deriveTimings, distanceM, etaMinutes, formatDigipin, confidencePercent } from './format';
import { useGps, type GpsQuality } from './hooks';
import { openCallEvents, pollCallState, type CallEventsHandle } from './realtime';
import type { Candidate, ConstraintPoint, LandmarkEstimate, LivePin, Party } from './types';

export interface SubmitOptions {
  selectedPin?: GPS;
  selectedName?: string;
  selectedSource?: 'drag' | 'option';
  areaHint?: string;
}

const LANG_SET = new Set<Lang>(['hi', 'en', 'mr', 'ta']);
const asLang = (l: unknown, fallback: Lang): Lang => (LANG_SET.has(l as Lang) ? (l as Lang) : fallback);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const GPS_WAIT_AT_START_MS = 1500;
const DEMO_SCENE_GAP_MS = 1500;

// Resolver and DIGIPIN coordinates are India-only. Ignore an outside fix so
// it cannot turn call startup or an utterance into a backend 400 response.
function indiaFix(fix: GPS | null): GPS | null {
  if (!fix) return null;
  return fix.lat >= 2.5 && fix.lat <= 38.5 && fix.lng >= 63.5 && fix.lng <= 99.5 ? fix : null;
}
export const MAP_SELECTION_ACC_M = 15;
export const NAMED_PLACE_ACC_M = 25;
const CALLER_KEY = 'pataBoloCaller';

/** Unguessable per-device id so the server can remember this customer's door. Stays on this device. */
export function callerToken(): string {
  try {
    let token = localStorage.getItem(CALLER_KEY);
    if (!token) {
      token = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
      localStorage.setItem(CALLER_KEY, token);
    }
    return token;
  } catch {
    return '';
  }
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise(resolve => {
    const t = setTimeout(resolve, ms);
    signal.addEventListener('abort', () => { clearTimeout(t); resolve(); }, { once: true });
  });
}

/** Ranked candidates as alternatives when the server sends no `alternatives` list. */
export function candidatesToAlternatives(
  candidates: Candidate[] | undefined,
  reference: { lat: number; lng: number } | null,
  exclude?: string | null,
): CallAlternative[] {
  return (candidates ?? [])
    .filter(c => !c.chosen && c.name && c.name !== exclude)
    .slice(0, 3)
    .map(c => ({
      name: c.name,
      lat: c.lat,
      lng: c.lng,
      score: c.score,
      distance_m: num(c.distance_m) ?? (reference ? Math.round(distanceM(reference, c)) : null),
    }));
}

export function pinAnnouncement(pin: LivePin): string {
  const where = pin.placeName || formatDigipin(pin.digipin);
  const rel = pin.relation ? `, ${pin.relation}` : '';
  const conf = pin.confidence == null ? 'Confidence not available' : `Confidence ${confidencePercent(pin.confidence)} percent`;
  return `Pin updated: ${where}${rel}. ${conf}`;
}

export interface CallSession {
  state: CallState;
  gpsQuality: GpsQuality;
  submit: (text: string, speaker?: Party, opts?: SubmitOptions) => Promise<boolean>;
  runDemo: () => Promise<void>;
  reset: () => void;
  setCustomerLang: (l: Lang) => void;
  setDriverLang: (l: Lang) => void;
  selectAlternative: (alt: CallAlternative) => void;
  movePin: (lat: number, lng: number) => void;
  notRight: () => void;
  announce: (text: string) => void;
  dispatch: Dispatch<Action>;
}

export function useCallSession(): CallSession {
  const [state, dispatch] = useReducer(callReducer, undefined, () => createInitialState());
  const stateRef = useRef(state);
  stateRef.current = state;

  const { ref: gpsRef, quality: gpsQuality, waitForFix } = useGps();

  const callIdRef = useRef<string | null>(null);
  const callPromiseRef = useRef<Promise<string> | null>(null);
  const inFlightRef = useRef<AbortController | null>(null);
  const sessionRef = useRef<AbortController>(new AbortController());
  const sseRef = useRef<CallEventsHandle | null>(null);

  const announce = useCallback((text: string) => dispatch({ type: 'ANNOUNCE', text }), []);

  const speakingRef = useRef(0);
  const chosenLangRef = useRef<{ customer: Lang; driver: Lang }>({ customer: 'hi', driver: 'en' });
  const speakTo = useCallback((text: string, lang: Lang) => {
    if (!text) return;
    speakingRef.current += 1;
    dispatch({ type: 'SET_SPEAKING', v: true });
    // The mic stays hidden until the last queued line has been spoken.
    void speak(text, lang, () => {
      speakingRef.current -= 1;
      if (speakingRef.current === 0) dispatch({ type: 'SET_SPEAKING', v: false });
    });
  }, []);

  // ── Call lifecycle ───────────────────────────────────────────────────────

  const createCall = useCallback((customerLang: Lang, driverLang: Lang, waitGps: boolean): Promise<string> => {
    const session = sessionRef.current;
    dispatch({ type: 'CALL_CREATING' });
    const p = (async () => {
      const fix = waitGps ? await waitForFix(GPS_WAIT_AT_START_MS) : gpsRef.current;
      if (session.signal.aborted) throw new DOMException('aborted', 'AbortError');
      const res = await api.createCall(customerLang, driverLang, indiaFix(fix), { signal: session.signal }, callerToken());
      if (session.signal.aborted) throw new DOMException('aborted', 'AbortError');
      callIdRef.current = res.call_id;
      dispatch({ type: 'CALL_READY', id: res.call_id });
      return res.call_id;
    })();
    callPromiseRef.current = p;
    p.catch(() => {
      if (callPromiseRef.current === p) callPromiseRef.current = null;
      if (!session.signal.aborted) dispatch({ type: 'CALL_ERROR' });
    });
    return p;
  }, [gpsRef, waitForFix]);

  const ensureCall = useCallback((): Promise<string> => {
    if (callIdRef.current) return Promise.resolve(callIdRef.current);
    if (callPromiseRef.current) return callPromiseRef.current;
    const s = stateRef.current;
    return createCall(s.customerLang, s.driverLang, false);
  }, [createCall]);

  const newSession = useCallback(() => {
    sessionRef.current.abort();
    sessionRef.current = new AbortController();
    inFlightRef.current?.abort();
    inFlightRef.current = null;
    callIdRef.current = null;
    callPromiseRef.current = null;
    cancelTTS();
  }, []);

  useEffect(() => {
    sessionRef.current = new AbortController();
    const s = stateRef.current;
    void createCall(s.customerLang, s.driverLang, true).catch(() => {});
    return () => {
      sessionRef.current.abort();
      inFlightRef.current?.abort();
      inFlightRef.current = null;
      callIdRef.current = null;
      callPromiseRef.current = null;
    };
  }, [createCall]);

  // ── Live updates ─────────────────────────────────────────────────────────

  const applyGuidance = useCallback((guide: GuideResponse | null | undefined) => {
    if (!guide) return;
    const step = guide.steps?.[0];
    const dist = num(guide.distance_m);
    dispatch({
      type: 'SET_GUIDE',
      guide: {
        ...(step?.text ? { instruction: step.text, altInstruction: step.alt_text ?? null } : {}),
        ...(guide.route_coords && guide.route_coords.length > 1 ? { routeCoords: guide.route_coords } : {}),
        ...(dist != null ? { distance_m: dist, eta_min: etaMinutes(dist) } : {}),
      },
    });
  }, []);

  const ensureDriverPos = useCallback((pin: { lat: number; lng: number }) => {
    if (stateRef.current.driverPos) return;
    // Simulated driver ~350 m away so the draggable marker and route are visible.
    dispatch({ type: 'SET_DRIVER_POS', pos: { lat: pin.lat - 0.0025, lng: pin.lng - 0.0022 } });
  }, []);

  const handleStream = useCallback((kind: CallEventKind, body: CallStateBody) => {
    if (kind !== 'pin' && kind !== 'guide') return;
    if (body.pin && body.digipin && body.pin_confirmed) {
      const pin: LivePin = {
        lat: body.pin.lat,
        lng: body.pin.lng,
        radius_m: body.pin.radius_m,
        digipin: body.digipin,
        confidence: num(body.confidence),
        confirmed: true,
        placeName: body.pin.place_name ?? null,
        relation: body.pin.relation_phrase ?? null,
      };
      const prev = stateRef.current.pin;
      dispatch({ type: 'MERGE_PIN', pin });
      if (!prev || prev.digipin !== pin.digipin) {
        ensureDriverPos(pin);
        announce(pinAnnouncement(pin));
      }
    }
    if (body.last_guidance) {
      applyGuidance(body.last_guidance);
      if (kind === 'guide') dispatch({ type: 'AUTO_FOCUS', party: 'driver' });
    }
  }, [announce, applyGuidance, ensureDriverPos]);

  useEffect(() => {
    const id = state.callId;
    if (!id) return;
    const handle = openCallEvents(api.callEventsUrl(id), {
      onState: handleStream,
      onFail: () => { if (sseRef.current === handle) sseRef.current = null; },
    });
    sseRef.current = handle;
    return () => {
      handle?.close();
      if (sseRef.current === handle) sseRef.current = null;
    };
  }, [state.callId, handleStream]);

  const pollForGuidance = useCallback((callId: string) => {
    const signal = sessionRef.current.signal;
    void pollCallState(
      () => api.getCall(callId, { signal, timeoutMs: 3000 }),
      s => Boolean(s.last_guidance && (s.last_guidance.steps?.length || s.last_guidance.route_coords?.length)),
      { intervalMs: 1000, maxMs: 8000, signal },
    ).then(s => { if (s && !signal.aborted) handleStream('guide', s); });
  }, [handleStream]);

  // ── Response handling ────────────────────────────────────────────────────

  const applyResponse = useCallback((res: CallUtteranceResponse, speaker: Party, roundTripMs?: number) => {
    const s = stateRef.current;
    const actions: CallAction[] = res.actions ?? [];
    const notify = actions.find(a => a.kind === 'notify' && a.to === 'driver');
    const driverGuideAct = actions.find(a => a.to === 'driver' && a.payload?.guide);
    const candidates = (res.candidates ?? []) as Candidate[];
    const chosenName = candidates.find(c => c.chosen)?.name ?? null;
    let placed = false;
    let asked = false;

    dispatch({ type: 'RESOLVED', trace: res.trace ?? [], timings: deriveTimings(res.timings_ms, res.trace, roundTripMs) });
    if (speaker === 'customer') {
      dispatch({ type: 'SET_ASKING_SIDE', v: Boolean(res.voice_guide) });
      if (res.landmark_removed) dispatch({ type: 'SET_LANDMARK_ESTIMATES', items: [] });
      if (res.landmark_estimate) {
        dispatch({ type: 'SET_LANDMARK_ESTIMATES', items: [res.landmark_estimate as LandmarkEstimate] });
      }
      const callId = callIdRef.current;
      if (callId) {
        void api.callLandmarks(callId, { signal: sessionRef.current.signal })
          .then(body => dispatch({ type: 'SET_COMMUNITY_LANDMARKS', items: body.landmarks }))
          .catch(() => {});
      }
    }
    const learning = res.trace?.find(r => r.step === 'learning')?.data as { reason?: string } | undefined;
    const tooFar = learning?.reason === 'driver_not_at_pin';
    if (res.learned?.length || tooFar) {
      dispatch({
        type: 'LEARNED',
        items: res.learned ?? [],
        note: tooFar ? 'Move the driver marker to the door, then tap arrived, so the map can learn it.' : '',
      });
    }
    dispatch({ type: 'SET_LAYER', status: 'heard', text: `Intent: ${res.intent}`, trace: res.trace ?? [] });
    dispatch({
      type: 'ADD_REPLAY',
      event: { ts: Date.now(), speaker, text: s.bubbles.filter(b => b.speaker === speaker).slice(-1)[0]?.text ?? '', intent: res.intent, actions, trace: res.trace },
    });

    const buildPin = (
      p: { lat: number; lng: number; radius_m: number },
      digipin: string,
      confidence: unknown,
      confirmed: boolean,
      extra: Record<string, any> = {},
    ): LivePin => ({
      lat: p.lat,
      lng: p.lng,
      radius_m: p.radius_m,
      digipin,
      confidence: num(confidence) ?? num(res.confidence),
      confirmed,
      placeName: notify?.payload?.place_name ?? extra.place_name ?? chosenName,
      relation: notify?.payload?.relation_phrase ?? extra.relation_phrase ?? null,
      status: res.status,
    });

    const setPin = (pin: LivePin, cands?: Candidate[], cons?: ConstraintPoint[]) => {
      dispatch({ type: 'SET_PIN', pin, candidates: cands ?? candidates, constraints: cons ?? (res.constraints as ConstraintPoint[] | undefined) ?? [] });
      placed = true;
      if (pin.confirmed) ensureDriverPos(pin);
    };

    const addAssistant = (text: string, to: Party, lang: Lang) => {
      if (!text) return;
      dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, speaker: 'assistant', to, text, lang } });
    };

    for (const action of actions) {
      const p = action.payload || {};
      if (action.kind === 'show' && p.digipin) {
        const resultPin = p.pin ?? res.pin;
        if (!resultPin) continue;
        const confirmed = Boolean(notify) || p.confirmed === true || Boolean(driverGuideAct);
        const pin = buildPin(resultPin, p.digipin, p.confidence, confirmed, p);
        setPin(pin, p.candidates, p.constraints);
        dispatch({ type: 'SET_LAYER', status: 'delivered', text: `Pin placed: ${formatDigipin(p.digipin)}`, trace: res.trace });
        if (!notify) {
          dispatch({ type: 'AUTO_FOCUS', party: driverGuideAct ? 'driver' : 'customer' });
          announce(pinAnnouncement(pin));
        }
        if (action.text) addAssistant(action.text, 'customer', asLang(action.lang, s.customerLang));
      } else if (action.kind === 'notify' && action.to === 'driver') {
        if (typeof p.lat !== 'number' || typeof p.lng !== 'number' ||
            typeof p.radius_m !== 'number' || typeof p.digipin !== 'string' || !p.digipin) continue;
        const pin = buildPin({ lat: p.lat, lng: p.lng, radius_m: p.radius_m }, p.digipin, p.confidence, true, p);
        setPin(pin, p.candidates, p.constraints);
        const straight = num(p.distance_m);
        dispatch({
          type: 'SET_GUIDE',
          guide: {
            instruction: p.body || action.text || null,
            ...(straight != null ? { distance_m: straight, eta_min: etaMinutes(straight) } : {}),
          },
        });
        applyGuidance(p.guide);
        dispatch({ type: 'AUTO_FOCUS', party: 'driver' });
        dispatch({ type: 'SET_LAYER', status: 'delivered', text: p.body || action.text, trace: res.trace });
        announce(pinAnnouncement(pin));
        try { navigator.vibrate?.([80, 40, 80]); } catch { /* unsupported */ }
        if (action.text) {
          addAssistant(action.text, 'driver', s.driverLang);
          speakTo(action.text, s.driverLang);
        }
      } else if (action.kind === 'ask' && action.to === 'customer') {
        asked = true;
        dispatch({ type: 'AUTO_FOCUS', party: 'customer' });
        if (p.map_fallback) {
          dispatch({ type: 'SET_PIN', pin: null });
          dispatch({ type: 'SET_PICK_MODE', v: true });
        }
        if (p.pin && typeof p.pin.lat === 'number' && typeof p.pin.lng === 'number' &&
            typeof p.pin.radius_m === 'number' && typeof p.digipin === 'string') {
          setPin(buildPin(p.pin, p.digipin, p.confidence, false, p), p.candidates, p.constraints);
        }
        if (action.text) {
          addAssistant(action.text, 'customer', s.customerLang);
          speakTo(action.text, s.customerLang);
        }
      } else if (action.kind === 'speak' && action.to === 'customer') {
        dispatch({ type: 'AUTO_FOCUS', party: 'customer' });
        const lang = asLang(action.lang, s.customerLang);
        addAssistant(action.text, 'customer', lang);
        speakTo(action.text, lang);
      } else if (action.kind === 'speak' && action.to === 'driver') {
        if (p.asking_customer) {
          dispatch({ type: 'SET_ASKING_CUSTOMER', v: true });
          addAssistant(action.text, 'driver', s.driverLang);
        } else {
          if (p.guide) applyGuidance(p.guide);
          const dist = num(p.distance_m);
          dispatch({
            type: 'SET_GUIDE',
            guide: {
              ...(p.guide ? {} : { instruction: action.text || null }),
              ...(dist != null ? { distance_m: dist, eta_min: num(p.eta_min) ?? etaMinutes(dist) } : {}),
            },
          });
          dispatch({ type: 'AUTO_FOCUS', party: 'driver' });
          dispatch({ type: 'SET_LAYER', status: 'delivered', text: action.text, trace: res.trace });
          addAssistant(action.text, 'driver', s.driverLang);
          speakTo(action.text, s.driverLang);
        }
      } else if (action.kind === 'noop') {
        if (p.stub && action.text) {
          addAssistant(action.text, 'customer', s.customerLang);
          dispatch({ type: 'SET_LAYER', status: 'idle', text: action.text, trace: res.trace });
        } else {
          dispatch({ type: 'SET_LAYER', status: 'idle', text: 'Small talk heard — no action needed.', trace: res.trace });
        }
      }
    }

    if (speaker === 'customer') {
      const lowOrAmbiguous = res.status === 'ambiguous' || res.status === 'low_confidence' || res.status === 'slow_source';
      let alternatives = res.alternatives ?? [];
      if (alternatives.length === 0 && lowOrAmbiguous) {
        const askPayload = actions.find(a => a.kind === 'ask')?.payload;
        const options = (askPayload?.question?.options ?? []) as Array<{ label: string; lat: number; lng: number }>;
        const ref = gpsRef.current ?? s.provisional;
        alternatives = options.length
          ? options.slice(0, 3).map(o => ({ name: o.label, lat: o.lat, lng: o.lng, distance_m: ref ? Math.round(distanceM(ref, o)) : null }))
          : candidatesToAlternatives(askPayload?.candidates ?? candidates, ref, chosenName);
      }
      dispatch({ type: 'SET_ALTERNATIVES', alternatives });
      if (res.status === 'slow_source') {
        asked = true;
        dispatch({ type: 'SET_PICK_MODE', v: true });
        dispatch({ type: 'SET_LAYER', status: 'idle', text: 'A map source was slow. Choose a nearby place or tap the map.', trace: res.trace });
      }
    }

    if (!placed) {
      dispatch({ type: 'SET_PHASE', phase: asked ? 'asking' : s.pin ? 'placed' : 'idle' });
      if (asked && speaker === 'customer') announce('Pin not placed yet. Choose a nearby place or tap the map.');
    }

    if (res.guide_pending && !sseRef.current?.isConnected()) {
      const id = callIdRef.current;
      if (id) pollForGuidance(id);
    }
  }, [announce, applyGuidance, ensureDriverPos, gpsRef, pollForGuidance, speakTo]);

  // ── Utterances ───────────────────────────────────────────────────────────

  const postUtterance = useCallback(async (body: CallUtteranceRequest, signal: AbortSignal) => {
    const id = await ensureCall();
    try {
      return await api.callUtterance(id, body, { signal });
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        // Call expired on the server: start a fresh one and retry once.
        callIdRef.current = null;
        callPromiseRef.current = null;
        const s = stateRef.current;
        const fresh = await createCall(s.customerLang, s.driverLang, false);
        return api.callUtterance(fresh, body, { signal });
      }
      throw err;
    }
  }, [createCall, ensureCall]);

  const submit = useCallback(async (text: string, speaker: Party = 'customer', opts: SubmitOptions = {}): Promise<boolean> => {
    const t = text.trim();
    if (!t || inFlightRef.current) return false;
    const ctrl = new AbortController();
    inFlightRef.current = ctrl;
    const session = sessionRef.current;
    const onSessionAbort = () => ctrl.abort();
    session.signal.addEventListener('abort', onSessionAbort, { once: true });

    const s = stateRef.current;
    const lang = speaker === 'customer' ? s.customerLang : s.driverLang;
    dispatch({ type: 'SET_BUSY', v: true });
    dispatch({ type: 'ADD_BUBBLE', b: { id: `${Date.now()}-${speaker}`, speaker, text: t, lang } });
    dispatch({ type: 'SET_LAYER', status: 'heard', text: `Heard: "${t.length > 40 ? t.slice(0, 40) + '…' : t}"` });
    dispatch({ type: 'AUTO_FOCUS', party: speaker });
    if (speaker === 'customer') {
      dispatch({ type: 'RESOLVING', provisional: opts.selectedPin ?? gpsRef.current, now: Date.now() });
      announce('Finding the location');
    }

    const started = performance.now();
    try {
      const body: CallUtteranceRequest = {
        speaker,
        text: t,
        lang,
        gps: indiaFix(gpsRef.current),
        ...(gpsRef.current?.heading_deg != null ? { heading_deg: gpsRef.current.heading_deg } : {}),
        selected_pin: opts.selectedPin ?? null,
        selected_name: opts.selectedName ?? null,
        ...(opts.selectedSource ? { selected_source: opts.selectedSource } : {}),
        driver_pos: s.driverPos ? { lat: s.driverPos.lat, lng: s.driverPos.lng, acc: 15 } : null,
        ...(opts.areaHint ? { area_hint: opts.areaHint.slice(0, 80) } : {}),
      };
      dispatch({ type: 'SET_LAYER', status: 'understood', text: 'Understanding intent…' });
      const res = await postUtterance(body, ctrl.signal);
      if (ctrl.signal.aborted) return false;
      dispatch({ type: 'SET_LAYER', status: 'placed', text: 'Placing pin…' });
      applyResponse(res, speaker, performance.now() - started);
      return true;
    } catch (err) {
      if (ctrl.signal.aborted || (isAbortError(err) && !(err instanceof ApiError))) return false;
      const msg = err instanceof ApiError && err.timedOut
        ? 'The server took too long. Please try again.'
        : 'Could not reach server. Please try again.';
      dispatch({ type: 'RESOLVE_FAILED', text: msg });
      announce(msg);
      return false;
    } finally {
      session.signal.removeEventListener('abort', onSessionAbort);
      if (inFlightRef.current === ctrl) {
        inFlightRef.current = null;
        dispatch({ type: 'SET_BUSY', v: false });
      }
    }
  }, [announce, applyResponse, gpsRef, postUtterance]);

  const selectAlternative = useCallback((alt: CallAlternative) => {
    void submit('Use nearby place ' + alt.name, 'customer', {
      selectedSource: 'option',
      selectedPin: { lat: alt.lat, lng: alt.lng, acc: NAMED_PLACE_ACC_M },
      selectedName: alt.name,
    });
  }, [submit]);

  const movePin = useCallback((lat: number, lng: number) => {
    void submit('Use this map point', 'customer', {
      selectedSource: 'drag',
      selectedPin: { lat, lng, acc: MAP_SELECTION_ACC_M },
      selectedName: 'Map selection',
    });
  }, [submit]);

  const notRight = useCallback(() => {
    if (inFlightRef.current) return;
    dispatch({ type: 'SET_PIN', pin: null });
    dispatch({ type: 'SET_PICK_MODE', v: true });
    void submit('Nahi, yeh sahi nahi hai', 'customer');
  }, [submit]);

  // ── Reset / languages ────────────────────────────────────────────────────

  const reset = useCallback(() => {
    newSession();
    dispatch({ type: 'RESET' });
    // The demo switches languages for its script; a new call goes back to the chosen ones.
    const { customer, driver } = chosenLangRef.current;
    dispatch({ type: 'SET_CUSTOMER_LANG', lang: customer });
    dispatch({ type: 'SET_DRIVER_LANG', lang: driver });
    void createCall(customer, driver, false).catch(() => {});
  }, [createCall, newSession]);

  const restartIfFresh = useCallback((customerLang: Lang, driverLang: Lang) => {
    const s = stateRef.current;
    // The server keeps languages per call; restart only before the conversation begins.
    if (s.bubbles.length > 0 || s.demoRunning || inFlightRef.current) return;
    newSession();
    dispatch({ type: 'RESET' });
    void createCall(customerLang, driverLang, false).catch(() => {});
  }, [createCall, newSession]);

  const setCustomerLang = useCallback((l: Lang) => {
    chosenLangRef.current.customer = l;
    dispatch({ type: 'SET_CUSTOMER_LANG', lang: l });
    restartIfFresh(l, stateRef.current.driverLang);
  }, [restartIfFresh]);

  const setDriverLang = useCallback((l: Lang) => {
    chosenLangRef.current.driver = l;
    dispatch({ type: 'SET_DRIVER_LANG', lang: l });
    restartIfFresh(stateRef.current.customerLang, l);
  }, [restartIfFresh]);

  // ── Demo runner ──────────────────────────────────────────────────────────

  const runDemo = useCallback(async () => {
    if (stateRef.current.demoRunning || inFlightRef.current) return;
    newSession();
    dispatch({ type: 'RESET' });
    const session = sessionRef.current;
    const signal = session.signal;
    dispatch({ type: 'SET_DEMO', v: true });
    dispatch({ type: 'SET_LAYER', status: 'heard', text: 'Loading scripted demo…' });

    let script: CallScript | null = null;
    try { script = await api.callScript({ signal }); } catch { script = null; }
    if (signal.aborted) return;
    if (!script || !script.scenes?.length) {
      dispatch({ type: 'SET_DEMO', v: false });
      dispatch({ type: 'SET_LAYER', status: 'idle', text: 'Demo script unavailable.' });
      return;
    }

    const customerLang = asLang(script.customer_lang, 'hi');
    const driverLang = asLang(script.driver_lang, 'ta');
    dispatch({ type: 'SET_CUSTOMER_LANG', lang: customerLang });
    dispatch({ type: 'SET_DRIVER_LANG', lang: driverLang });
    if (script.driver_pos) dispatch({ type: 'SET_DRIVER_POS', pos: { lat: script.driver_pos.lat, lng: script.driver_pos.lng } });

    let callId: string | null = null;
    try {
      const res = await api.createCall(customerLang, driverLang, script.gps, { signal });
      callId = res.call_id;
      callIdRef.current = callId;
      dispatch({ type: 'CALL_READY', id: callId });
    } catch {
      callId = null;
    }

    for (const scene of script.scenes) {
      await sleep(DEMO_SCENE_GAP_MS, signal);
      await whenSpeechIdle(); // the next person waits until Pata Bolo has finished
      if (signal.aborted) return;
      const speaker = scene.speaker as Party;
      const speechLang = asLang(scene.lang, speaker === 'customer' ? customerLang : driverLang);
      const ctrl = new AbortController();
      inFlightRef.current = ctrl;
      dispatch({ type: 'SET_BUSY', v: true });
      dispatch({ type: 'ADD_BUBBLE', b: { id: `demo-${scene.id}`, speaker, text: scene.text, lang: speechLang } });
      dispatch({ type: 'AUTO_FOCUS', party: speaker });
      dispatch({ type: 'SET_LAYER', status: 'understood', text: `Scene: ${scene.id}` });
      if (speaker === 'customer') dispatch({ type: 'RESOLVING', provisional: script.gps ?? null, now: Date.now() });

      const started = performance.now();
      let res: CallUtteranceResponse = scene.fallback;
      if (callId) {
        try {
          res = await api.callUtterance(callId, {
            speaker,
            text: scene.text,
            lang: speechLang,
            gps: script.gps,
            driver_pos: script.driver_pos,
            use_fixture: true,
          }, { signal });
        } catch {
          res = scene.fallback;
        }
      }
      if (inFlightRef.current === ctrl) inFlightRef.current = null;
      dispatch({ type: 'SET_BUSY', v: false });
      if (signal.aborted) return;
      if (res) applyResponse(res, speaker, performance.now() - started);
    }

    dispatch({ type: 'SET_DEMO', v: false });
    dispatch({ type: 'SET_LAYER', status: 'delivered', text: 'Demo complete.' });
  }, [applyResponse, newSession]);

  // ── Replay timer ─────────────────────────────────────────────────────────

  useEffect(() => {
    if (!state.replaying || state.replayEvents.length === 0) return;
    if (state.replayIdx >= state.replayEvents.length - 1) {
      dispatch({ type: 'SET_REPLAYING', v: false });
      return;
    }
    const delay = state.replaySpeed === 2 ? 750 : 1500;
    const t = setTimeout(() => dispatch({ type: 'REPLAY_SEEK', idx: state.replayIdx + 1 }), delay);
    return () => clearTimeout(t);
  }, [state.replaying, state.replayIdx, state.replaySpeed, state.replayEvents.length]);

  return {
    state, gpsQuality, submit, runDemo, reset, setCustomerLang, setDriverLang,
    selectAlternative, movePin, notRight, announce, dispatch,
  };
}
