// TTS – tries server /api/tts first, falls back to browser speechSynthesis

import { type Lang } from '../i18n/translations';
import { api } from '../api';

const LANG_CODES: Record<Lang, string> = {
  hi: 'hi-IN',
  en: 'en-IN',
  mr: 'mr-IN',
  ta: 'ta-IN',
};

function pickVoice(lang: Lang): SpeechSynthesisVoice | null {
  if (!isTTSSupported()) return null;
  const voices = window.speechSynthesis.getVoices();
  const code = LANG_CODES[lang];
  let voice = voices.find(v => v.lang.toLowerCase() === code.toLowerCase()) || null;
  if (!voice) {
    const prefix = code.split('-')[0].toLowerCase();
    voice = voices.find(v => v.lang.toLowerCase().startsWith(prefix)) || null;
  }
  return voice;
}

export function isTTSSupported(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window;
}

/** Stops whatever is audible right now. Set by the engine that is playing. */
let stopCurrent: (() => void) | null = null;

function browserSpeak(text: string, lang: Lang, rate: number): Promise<void> {
  return new Promise(resolve => {
    if (!isTTSSupported()) { resolve(); return; }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = LANG_CODES[lang];
    const voice = pickVoice(lang);
    if (voice) utter.voice = voice;
    utter.rate = rate;
    utter.pitch = 1.0;
    utter.onend = () => resolve();
    utter.onerror = () => resolve();
    stopCurrent = () => { window.speechSynthesis.cancel(); resolve(); };
    window.speechSynthesis.speak(utter);
  });
}

let lastTtsLatencyMs: number | null = null;
let serverTtsAvailable: Partial<Record<Lang, boolean>> | null = null;

/**
 * Keep the speech path honest: when the model registry says a language has no
 * server voice, go straight to the browser instead of creating a noisy 501.
 */
export function setServerTtsAvailability(models: Record<string, Record<string, { state?: string }>>): void {
  serverTtsAvailable = {};
  (Object.keys(LANG_CODES) as Lang[]).forEach((lang) => {
    serverTtsAvailable![lang] = models[lang]?.tts?.state === 'ready';
  });
}
export function getLastTtsLatencyMs(): number | null {
  return lastTtsLatencyMs;
}

/** Plays the server voice. False means "use the browser voice instead". */
async function serverSpeak(text: string, lang: Lang, cancelled: () => boolean): Promise<boolean> {
  if (serverTtsAvailable && !serverTtsAvailable[lang]) return false;
  try {
    const res = await api.tts(text, lang);
    if (cancelled()) return true;
    if (!res || res.blob.size < 10) return false;
    lastTtsLatencyMs = res.ms;
    const url = URL.createObjectURL(res.blob);
    const audio = new Audio(url);
    try {
      const ended = new Promise<void>(resolve => {
        audio.onended = () => resolve();
        audio.onerror = () => resolve();
        stopCurrent = () => { audio.pause(); resolve(); };
      });
      await audio.play();
      await ended;
    } finally {
      URL.revokeObjectURL(url);
    }
    return true;
  } catch {
    return false;
  }
}

/*
 * One voice at a time. The customer and driver lines share one speaker, so every
 * utterance waits its turn instead of talking over the previous one.
 */
interface Job { text: string; lang: Lang; rate: number; done: () => void }
const queue: Job[] = [];
let playing: Job | null = null;
let generation = 0;
let idleWaiters: Array<() => void> = [];

/** A voice that never reports "end" must not block the queue. */
const maxSpeechMs = (text: string) => Math.max(8000, text.length * 150);

async function play(job: Job, mine: number): Promise<void> {
  const cancelled = () => mine !== generation;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const watchdog = new Promise<void>(resolve => {
    timer = setTimeout(() => { stopCurrent?.(); resolve(); }, maxSpeechMs(job.text));
  });
  const voice = (async () => {
    // Server voice first; the browser voice if the server cannot serve it.
    const served = await serverSpeak(job.text, job.lang, cancelled);
    if (!served && !cancelled()) await browserSpeak(job.text, job.lang, job.rate);
  })();
  await Promise.race([voice, watchdog]);
  clearTimeout(timer);
}

async function pump(): Promise<void> {
  if (playing) return;
  const job = queue.shift();
  if (!job) {
    idleWaiters.splice(0).forEach(resolve => resolve());
    return;
  }
  playing = job;
  const mine = generation;
  await play(job, mine).catch(() => {});
  if (mine !== generation) return; // cancelTTS already finished this job
  playing = null;
  stopCurrent = null;
  job.done();
  void pump();
}

/** Queue `text` to be spoken. `onEnd` runs when it has been spoken or cancelled. */
export function speak(text: string, lang: Lang, onEnd?: () => void, rate = 0.9): Promise<void> {
  return new Promise(resolve => {
    queue.push({ text, lang, rate, done: () => { onEnd?.(); resolve(); } });
    void pump();
  });
}

/** Resolves once nothing is being spoken or waiting. */
export function whenSpeechIdle(): Promise<void> {
  if (!playing && queue.length === 0) return Promise.resolve();
  return new Promise(resolve => { idleWaiters.push(resolve); });
}

/** Stop the current voice and drop everything waiting. */
export function cancelTTS(): void {
  generation += 1;
  const dropped = [...(playing ? [playing] : []), ...queue.splice(0)];
  playing = null;
  stopCurrent?.();
  stopCurrent = null;
  if (isTTSSupported()) window.speechSynthesis.cancel();
  dropped.forEach(job => job.done());
  idleWaiters.splice(0).forEach(resolve => resolve());
}

export function hasVoice(lang: Lang): boolean {
  if (!isTTSSupported()) return false;
  const voices = window.speechSynthesis.getVoices();
  if (voices.length === 0) return true; // async loading
  return pickVoice(lang) !== null;
}
