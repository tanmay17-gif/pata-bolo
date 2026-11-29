/**
 * What the AI layer did on the current turn, one line per step. Pure: built only from
 * call state (server trace, candidates, pin, learned items); nothing is invented.
 */
import type { Translations } from '../../i18n/translations';
import type { CallState } from './callReducer';
import { confidencePercent, fmtDistance, fmtMs, LANG_LABELS } from './format';

export type StepKey = 'heard' | 'understood' | 'found' | 'asked' | 'pinned' | 'sent' | 'learned';
export type SourceKind = 'osm' | 'community' | 'saved' | 'voice' | 'customer' | 'demo';

export interface Line {
  key: StepKey;
  label: string;
  status: 'done' | 'active' | 'idle';
  text?: string;
  /** Language of `text` when it is something a person said or hears. */
  lang?: string;
  detail?: string;
  source?: { kind: SourceKind; label: string };
}

interface Landmarks { landmarks?: Array<{ text?: string; relation?: string }> }

function sourceOf(source: string | undefined, t: Translations['call']): Line['source'] {
  switch (source) {
    case 'community': return { kind: 'community', label: t.legendCommunity };
    case 'home_pin': return { kind: 'saved', label: t.yourDoorPrivate };
    case 'customer_selected': return { kind: 'customer', label: t.sourceCustomer };
    case 'fixture': return { kind: 'demo', label: t.sourceDemo };
    default: return { kind: 'osm', label: 'OpenStreetMap' };
  }
}

const relationText = (relation?: string) => (relation ?? 'near').replace('front_or_opposite', 'opposite').replace(/_/g, ' ');

export function buildTimeline(state: CallState, t: Translations['call']): Line[] {
  const resolving = state.phase === 'resolving';
  const trace = resolving ? [] : state.trace;
  const step = (name: string) => trace.find(r => r.step === name);

  let heardAt = -1;
  state.bubbles.forEach((b, i) => { if (b.speaker !== 'assistant') heardAt = i; });
  const heard = heardAt >= 0 ? state.bubbles[heardAt] : undefined;
  const question = state.bubbles.slice(heardAt + 1).filter(b => b.speaker === 'assistant' && b.to !== 'driver').slice(-1)[0];

  const landmarks = (step('landmarks')?.data as Landmarks | undefined)?.landmarks ?? [];
  const guide = step('voice_guide')?.data as { step?: string; outcome?: string } | undefined;
  const best = trace.length ? (state.candidates.find(c => c.chosen) ?? state.candidates[0]) : undefined;
  const pin = resolving ? null : state.pin;
  const sent = Boolean(pin?.confirmed);
  const learned = state.learned.slice(-3);
  const estimate = state.landmarkEstimates.slice(-1)[0];

  const lines: Line[] = [];

  const add = (key: StepKey, label: string, rest: Omit<Line, 'key' | 'label' | 'status'> & { status?: Line['status'] }) => {
    // A step with nothing to say shows no timing either.
    lines.push({ key, label, status: rest.status ?? (rest.text ? 'done' : 'idle'), ...rest, ...(rest.text ? {} : { detail: undefined }) });
  };

  add('heard', t.stepHeard, heard
    ? { text: `“${heard.text}”`, lang: heard.lang, detail: `${heard.speaker === 'driver' ? t.driver : t.customer} · ${LANG_LABELS[heard.lang]}` }
    : {});

  add('understood', t.stepUnderstood, {
    text: landmarks.length
      ? landmarks.map(l => `${l.text} · ${relationText(l.relation)}`).join(', ')
      : guide ? (guide.outcome === 'again' ? t.notUnderstood : t.answerUnderstood) : undefined,
    detail: state.timings?.intent != null && !resolving ? fmtMs(state.timings.intent) : undefined,
  });

  if (resolving) {
    add('found', t.stepFound, { status: 'active', text: t.findingLocation });
  } else if (best) {
    add('found', t.stepFound, {
      text: best.name,
      detail: [fmtDistance(best.distance_m), state.timings?.resolve != null ? fmtMs(state.timings.resolve) : null].filter(Boolean).join(' · ') || undefined,
      source: sourceOf(best.source, t),
    });
  } else if (landmarks.length) {
    add('found', t.stepFound, { text: t.notOnMap });
  } else {
    add('found', t.stepFound, {});
  }

  if (question && (!sent || state.askingSide)) add('asked', t.stepAsked, { status: 'active', text: question.text, lang: question.lang });

  add('pinned', t.stepPinned, pin
    ? {
      text: pin.placeName ?? pin.digipin,
      detail: [pin.confidence != null ? `${confidencePercent(pin.confidence)}%` : null, pin.digipin].filter(Boolean).join(' · '),
      source: pin.relation === 'your live location' ? { kind: 'customer', label: t.sourceLive } : sourceOf(best?.source, t),
    }
    : {});

  add('sent', t.stepSent, sent
    ? { text: state.guide?.instruction ?? t.sentToDriver, lang: state.guide?.instruction ? state.driverLang : undefined, detail: LANG_LABELS[state.driverLang] }
    : {});

  const notes = learned.map(item => item.kind === 'home'
    ? t.yourDoorPrivate
    : `${item.name} · ${item.status === 'trusted' ? t.sharedWithCallers : t.onlyYouUntilConfirmed}`);
  add('learned', t.stepLearned, notes.length
    ? {
      text: notes.join('\n'),
      source: estimate ? { kind: 'voice', label: `${t.estimatedFromPosition} · ±${estimate.radius_m} m` } : undefined,
    }
    : {});

  // The newest finished line is where the layer is right now.
  if (!lines.some(l => l.status === 'active')) {
    const last = [...lines].reverse().find(l => l.status === 'done');
    if (last) last.status = 'active';
  }
  return lines;
}
