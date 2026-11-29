import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const spoken: Array<{ text: string; finish: () => void }> = [];

beforeEach(() => {
  spoken.length = 0;
  vi.resetModules();
  vi.stubGlobal('SpeechSynthesisUtterance', class { onend?: () => void; onerror?: () => void; constructor(public text: string) {} });
  Object.defineProperty(window, 'speechSynthesis', {
    configurable: true,
    value: {
      getVoices: () => [],
      cancel: vi.fn(),
      speak: (u: any) => spoken.push({ text: u.text, finish: () => u.onend() }),
    },
  });
});
afterEach(() => { vi.unstubAllGlobals(); Reflect.deleteProperty(window, 'speechSynthesis'); });

async function load() {
  const tts = await import('../voice/tts');
  tts.setServerTtsAvailability({}); // browser voice only
  return tts;
}
const tick = () => new Promise(r => setTimeout(r, 0));

describe('speech queue', () => {
  it('speaks the driver line only after the customer line has finished', async () => {
    const { speak, whenSpeechIdle } = await load();
    const ended: string[] = [];
    void speak('customer line', 'hi', () => ended.push('customer'));
    void speak('driver line', 'ta', () => ended.push('driver'));
    let idle = false;
    void whenSpeechIdle().then(() => { idle = true; });
    await tick();
    expect(spoken.map(s => s.text)).toEqual(['customer line']);
    spoken[0].finish();
    await tick();
    expect(spoken.map(s => s.text)).toEqual(['customer line', 'driver line']);
    expect(idle).toBe(false);
    spoken[1].finish();
    await tick();
    expect(ended).toEqual(['customer', 'driver']);
    expect(idle).toBe(true);
  });

  it('cancel drops waiting lines, releases callers, and the next line still plays', async () => {
    const { speak, cancelTTS } = await load();
    const ended: string[] = [];
    void speak('one', 'hi', () => ended.push('one'));
    void speak('two', 'ta', () => ended.push('two'));
    await tick();
    cancelTTS();
    expect(ended).toEqual(['one', 'two']);
    void speak('three', 'hi');
    await tick();
    expect(spoken.map(s => s.text)).toEqual(['one', 'three']);
  });
});
