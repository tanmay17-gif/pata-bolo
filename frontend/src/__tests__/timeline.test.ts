import { describe, it, expect } from 'vitest';
import { createInitialState } from '../pages/call/callReducer';
import { buildTimeline } from '../pages/call/timeline';
import { TRANSLATIONS } from '../i18n/translations';

const t = TRANSLATIONS.en.call;
const line = (lines: ReturnType<typeof buildTimeline>, key: string) => lines.find(l => l.key === key);

describe('AI layer timeline', () => {
  it('is empty before anyone speaks and invents nothing', () => {
    const lines = buildTimeline(createInitialState(), t);
    expect(lines.every(l => l.status === 'idle' && !l.text)).toBe(true);
    expect(line(lines, 'asked')).toBeUndefined();
  });

  it('shows the question the AI asked after the last sentence heard', () => {
    const state = createInitialState({
      phase: 'asking',
      bubbles: [
        { id: '1', speaker: 'customer', text: 'Zorvex Bank ke saamne', lang: 'hi' },
        { id: '2', speaker: 'assistant', to: 'customer', text: 'Kitne kadam?', lang: 'hi' },
      ],
      trace: [{ step: 'landmarks', ms: 1, detail: '', data: { landmarks: [{ text: 'zorvex bank', relation: 'front_or_opposite' }] } }],
    });
    const lines = buildTimeline(state, t);
    expect(line(lines, 'understood')?.text).toBe('zorvex bank · opposite');
    expect(line(lines, 'found')?.text).toBe(t.notOnMap);
    expect(line(lines, 'asked')).toMatchObject({ status: 'active', text: 'Kitne kadam?' });
    expect(lines.filter(l => l.status === 'active')).toHaveLength(1);
  });

  it('marks the newest finished step as active once the pin is sent', () => {
    const state = createInitialState({
      pin: { lat: 19, lng: 72, radius_m: 10, digipin: '4FK5958828', confidence: 0.8, confirmed: true, placeName: 'Zorvex Bank', relation: 'your live location' },
      guide: { instruction: 'Go north' },
    });
    const lines = buildTimeline(state, t);
    expect(line(lines, 'pinned')?.source?.label).toBe(t.sourceLive);
    expect(line(lines, 'sent')).toMatchObject({ status: 'active', text: 'Go north' });
    expect(line(lines, 'asked')).toBeUndefined();
  });
});
