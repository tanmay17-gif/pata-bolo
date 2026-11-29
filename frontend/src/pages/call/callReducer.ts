/**
 * Call page state machine. Pure: no timers, no I/O, so it is unit-tested directly.
 *
 * Auto-follow: when something happens for one party (driver receives a pin, customer is
 * asked a question) the view follows that party: on phones/tablets the active tab
 * switches, on desktop the party's zone is highlighted. A manual tab choice turns
 * auto-follow off until "Turn back on". A 1.2 s dwell stops rapid back-and-forth.
 */
import type { CommunityLandmark, LandmarkEstimate, LearnedItem } from '../../api';
import type { Lang } from '../../i18n/translations';
import type {
  Bubble, CallAlternative, CallTimings, CallTraceStep, Candidate, ConstraintPoint, GPS,
  Guidance, LayerNode, LivePin, Party, Phase, ReplayEvent, Tab,
} from './types';

export const DWELL_MS = 1200;

export const PARTY_TAB: Record<Party, Tab> = { customer: 'call', driver: 'driver' };

/** Which party the current tab belongs to (desktop highlight). The AI layer belongs to none. */
export function tabParty(tab: Tab): Party | null {
  return tab === 'call' ? 'customer' : tab === 'driver' ? 'driver' : null;
}

export interface Announcement { id: number; text: string }

export interface CallState {
  callId: string | null;
  callStatus: 'creating' | 'ready' | 'error';
  tab: Tab;
  autoFollow: boolean;
  /** A flip waiting for the dwell to pass. */
  pendingTab: Tab | null;
  lastDwellAt: number;
  phase: Phase;
  busy: boolean;
  isSpeaking: boolean;
  bubbles: Bubble[];
  provisional: GPS | null;
  pin: LivePin | null;
  popupOpen: boolean;
  alternatives: CallAlternative[];
  candidates: Candidate[];
  constraints: ConstraintPoint[];
  /** Customer may tap the map to place the pin (low confidence / no match). */
  pickMode: boolean;
  askingCustomer: boolean;
  guide: Guidance | null;
  driverPos: { lat: number; lng: number } | null;
  layerStatus: LayerNode;
  layerText: string;
  trace: CallTraceStep[];
  timings: CallTimings | null;
  resolveStartedAt: number | null;
  demoRunning: boolean;
  replaying: boolean;
  replayEvents: ReplayEvent[];
  replayIdx: number;
  replaySpeed: 1 | 2;
  driverLang: Lang;
  customerLang: Lang;
  sheetOpen: boolean;
  sheetTab: 'trace' | 'connect';
  announcement: Announcement | null;
  /** What the AI learned on this call, newest last. */
  learned: LearnedItem[];
  /** The AI is waiting to hear which side the new landmark is on. */
  askingSide: boolean;
  landmarkEstimates: LandmarkEstimate[];
  communityLandmarks: CommunityLandmark[];
  learnNote: string;
  sessionKey: number;
}

export type Action =
  | { type: 'FOCUS'; tab: Tab; manual?: boolean; now?: number }
  | { type: 'AUTO_FOCUS'; party: Party; now?: number }
  | { type: 'AUTO_FOLLOW_ON' }
  | { type: 'CALL_CREATING' }
  | { type: 'CALL_READY'; id: string }
  | { type: 'CALL_ERROR' }
  | { type: 'SET_BUSY'; v: boolean }
  | { type: 'SET_SPEAKING'; v: boolean }
  | { type: 'ADD_BUBBLE'; b: Bubble }
  | { type: 'RESOLVING'; provisional: GPS | null; now: number }
  | { type: 'RESOLVED'; trace: CallTraceStep[]; timings: CallTimings | null }
  | { type: 'RESOLVE_FAILED'; text: string }
  | { type: 'SET_PIN'; pin: LivePin | null; candidates?: Candidate[]; constraints?: ConstraintPoint[] }
  | { type: 'MERGE_PIN'; pin: LivePin }
  | { type: 'SET_ALTERNATIVES'; alternatives: CallAlternative[] }
  | { type: 'SET_PICK_MODE'; v: boolean }
  | { type: 'SET_ASKING_CUSTOMER'; v: boolean }
  | { type: 'SET_GUIDE'; guide: Partial<Guidance> }
  | { type: 'SET_PHASE'; phase: Phase }
  | { type: 'POPUP'; open: boolean }
  | { type: 'SET_ASKING_SIDE'; v: boolean }
  | { type: 'SET_LANDMARK_ESTIMATES'; items: LandmarkEstimate[] }
  | { type: 'SET_COMMUNITY_LANDMARKS'; items: CommunityLandmark[] }
  | { type: 'SET_LAYER'; status: LayerNode; text: string; trace?: CallTraceStep[] }
  | { type: 'SET_DEMO'; v: boolean }
  | { type: 'ADD_REPLAY'; event: ReplayEvent }
  | { type: 'REPLAY_SEEK'; idx: number }
  | { type: 'REPLAY_SPEED'; v: 1 | 2 }
  | { type: 'SET_REPLAYING'; v: boolean }
  | { type: 'SET_DRIVER_LANG'; lang: Lang }
  | { type: 'SET_CUSTOMER_LANG'; lang: Lang }
  | { type: 'SET_DRIVER_POS'; pos: { lat: number; lng: number } | null }
  | { type: 'SHEET_OPEN'; v: boolean }
  | { type: 'SHEET_TAB'; v: 'trace' | 'connect' }
  | { type: 'ANNOUNCE'; text: string }
  | { type: 'LEARNED'; items: LearnedItem[]; note: string }
  | { type: 'RESET' };

export function createInitialState(overrides: Partial<CallState> = {}): CallState {
  return {
    callId: null,
    callStatus: 'creating',
    tab: 'call',
    autoFollow: true,
    pendingTab: null,
    lastDwellAt: 0,
    phase: 'idle',
    busy: false,
    isSpeaking: false,
    bubbles: [],
    provisional: null,
    pin: null,
    popupOpen: false,
    alternatives: [],
    candidates: [],
    constraints: [],
    pickMode: false,
    askingCustomer: false,
    guide: null,
    driverPos: null,
    layerStatus: 'idle',
    layerText: '',
    trace: [],
    timings: null,
    resolveStartedAt: null,
    demoRunning: false,
    replaying: false,
    replayEvents: [],
    replayIdx: 0,
    replaySpeed: 1,
    driverLang: 'en',
    customerLang: 'hi',
    sheetOpen: false,
    sheetTab: 'trace',
    announcement: null,
    learned: [],
    askingSide: false,
    landmarkEstimates: [],
    communityLandmarks: [],
    learnNote: '',
    sessionKey: 0,
    ...overrides,
  };
}

export function callReducer(s: CallState, a: Action): CallState {
  switch (a.type) {
    case 'FOCUS':
      return {
        ...s,
        tab: a.tab,
        autoFollow: a.manual ? false : s.autoFollow,
        pendingTab: null,
        lastDwellAt: a.now ?? Date.now(),
      };
    case 'AUTO_FOCUS': {
      const now = a.now ?? Date.now();
      const tab = PARTY_TAB[a.party];
      if (!s.autoFollow) return s;
      if (s.tab === tab) return s.pendingTab ? { ...s, pendingTab: null } : s;
      if (now - s.lastDwellAt < DWELL_MS) return { ...s, pendingTab: tab };
      return { ...s, tab, pendingTab: null, lastDwellAt: now };
    }
    case 'LEARNED':
      return { ...s, learned: [...s.learned, ...a.items].slice(-10), learnNote: a.note };
    case 'SET_ASKING_SIDE':
      return { ...s, askingSide: a.v };
    case 'SET_LANDMARK_ESTIMATES':
      return { ...s, landmarkEstimates: a.items.slice(-10) };
    case 'SET_COMMUNITY_LANDMARKS':
      return { ...s, communityLandmarks: a.items.slice(-100) };
    case 'AUTO_FOLLOW_ON':
      return { ...s, autoFollow: true };
    case 'CALL_CREATING':
      return { ...s, callStatus: 'creating' };
    case 'CALL_READY':
      return { ...s, callId: a.id, callStatus: 'ready' };
    case 'CALL_ERROR':
      return { ...s, callStatus: 'error' };
    case 'SET_BUSY':
      return { ...s, busy: a.v };
    case 'SET_SPEAKING':
      return { ...s, isSpeaking: a.v };
    case 'ADD_BUBBLE':
      return { ...s, bubbles: [...s.bubbles, a.b] };
    case 'RESOLVING':
      return {
        ...s,
        phase: 'resolving',
        provisional: a.provisional,
        resolveStartedAt: a.now,
        timings: null,
        pickMode: false,
      };
    case 'RESOLVED':
      return { ...s, resolveStartedAt: null, trace: a.trace, timings: a.timings };
    case 'RESOLVE_FAILED':
      return {
        ...s,
        phase: 'error',
        resolveStartedAt: null,
        provisional: null,
        layerStatus: 'idle',
        layerText: a.text,
      };
    case 'SET_PIN':
      return {
        ...s,
        pin: a.pin,
        provisional: a.pin ? null : s.provisional,
        popupOpen: a.pin ? true : false,
        candidates: a.candidates ?? (a.pin ? s.candidates : []),
        constraints: a.constraints ?? (a.pin ? s.constraints : []),
        phase: a.pin ? (a.pin.confirmed ? 'placed' : 'asking') : s.phase,
        pickMode: a.pin?.confirmed ? false : s.pickMode,
        askingCustomer: a.pin?.confirmed ? false : s.askingCustomer,
      };
    case 'MERGE_PIN': {
      // From the event stream: fill gaps in the same pin, or adopt a newer confirmed pin.
      if (s.pin && s.pin.digipin === a.pin.digipin) {
        return {
          ...s,
          pin: {
            ...s.pin,
            confirmed: s.pin.confirmed || a.pin.confirmed,
            confidence: s.pin.confidence ?? a.pin.confidence,
            placeName: s.pin.placeName ?? a.pin.placeName,
            relation: s.pin.relation ?? a.pin.relation,
          },
        };
      }
      if (!a.pin.confirmed) return s;
      return {
        ...s, pin: a.pin, provisional: null, popupOpen: true, phase: 'placed',
        pickMode: false, askingCustomer: false,
      };
    }
    case 'SET_ALTERNATIVES':
      return { ...s, alternatives: a.alternatives.slice(0, 3) };
    case 'SET_PICK_MODE':
      return { ...s, pickMode: a.v };
    case 'SET_ASKING_CUSTOMER':
      return { ...s, askingCustomer: a.v };
    case 'SET_GUIDE':
      return { ...s, guide: { instruction: null, ...(s.guide ?? {}), ...a.guide } };
    case 'SET_PHASE':
      return { ...s, phase: a.phase };
    case 'POPUP':
      return { ...s, popupOpen: a.open };
    case 'SET_LAYER':
      return { ...s, layerStatus: a.status, layerText: a.text, trace: a.trace ?? s.trace };
    case 'SET_DEMO':
      return { ...s, demoRunning: a.v };
    case 'ADD_REPLAY':
      return { ...s, replayEvents: [...s.replayEvents, a.event], replaying: false, replayIdx: 0 };
    case 'REPLAY_SEEK':
      return { ...s, replayIdx: a.idx };
    case 'REPLAY_SPEED':
      return { ...s, replaySpeed: a.v };
    case 'SET_REPLAYING':
      return { ...s, replaying: a.v };
    case 'SET_DRIVER_LANG':
      return { ...s, driverLang: a.lang };
    case 'SET_CUSTOMER_LANG':
      return { ...s, customerLang: a.lang };
    case 'SET_DRIVER_POS':
      return { ...s, driverPos: a.pos };
    case 'SHEET_OPEN':
      return { ...s, sheetOpen: a.v };
    case 'SHEET_TAB':
      return { ...s, sheetTab: a.v };
    case 'ANNOUNCE':
      return { ...s, announcement: { id: (s.announcement?.id ?? 0) + 1, text: a.text } };
    case 'RESET':
      return createInitialState({
        customerLang: s.customerLang,
        driverLang: s.driverLang,
        sessionKey: s.sessionKey + 1,
      });
    default:
      return s;
  }
}
