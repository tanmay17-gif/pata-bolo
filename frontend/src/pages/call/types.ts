import type {
  CallAlternative, CallTimings, CallTraceStep, CallUtteranceResponse, CommunityLandmark, GPS, LandmarkEstimate,
} from '../../api';
import type { Lang } from '../../i18n/translations';

/** The two people on the simulated call. */
export type Party = 'customer' | 'driver';

/** Tabs on tablets and phones; on desktop all three are visible side by side. */
export type Tab = 'call' | 'ai' | 'driver';

export type Layout = 'desktop' | 'tablet' | 'mobile';

export type Phase = 'idle' | 'resolving' | 'placed' | 'asking' | 'error';

export type LayerNode = 'heard' | 'understood' | 'placed' | 'delivered' | 'idle';

export interface Bubble {
  id: string;
  /** assistant = what Pata Bolo said to `to` on the call. */
  speaker: Party | 'assistant';
  to?: Party;
  text: string;
  lang: Lang;
  intent?: string;
}

export interface LivePin {
  lat: number;
  lng: number;
  radius_m: number;
  digipin: string;
  /** null when the server did not send one. Never defaulted. */
  confidence: number | null;
  confirmed: boolean;
  placeName?: string | null;
  relation?: string | null;
  status?: string;
}

export interface Candidate {
  name: string;
  lat: number;
  lng: number;
  score: number;
  source?: string;
  chosen?: boolean;
  distance_m?: number | null;
}

export interface ConstraintPoint {
  lat: number;
  lng: number;
  kind: string;
  landmark?: string;
}

export interface Guidance {
  instruction: string | null;
  altInstruction?: string | null;
  routeCoords?: Array<[number, number]>;
  distance_m?: number | null;
  eta_min?: number | null;
}

export interface ReplayEvent {
  ts: number;
  speaker: Bubble['speaker'];
  text: string;
  intent?: string;
  actions?: CallUtteranceResponse['actions'];
  trace?: CallTraceStep[];
}

export type { CallAlternative, CallTimings, CallTraceStep, GPS };
export type { CommunityLandmark, LandmarkEstimate };
