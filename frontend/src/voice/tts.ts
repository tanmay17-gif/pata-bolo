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

function browserSpeak(text: string, lang: Lang, onEnd?: () => void, rate = 0.9): void {
  if (!isTTSSupported()) { onEnd?.(); return; }
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = LANG_CODES[lang];
  const voice = pickVoice(lang);
  if (voice) utter.voice = voice;
  utter.rate = rate;
  utter.pitch = 1.0;
  let done = false;
  const finish = () => { if (!done) { done = true; onEnd?.(); } };
  utter.onend = finish;
  utter.onerror = finish;
  window.speechSynthesis.speak(utter);
}

let lastTtsLatencyMs: number | null = null;
export function getLastTtsLatencyMs(): number | null {
  return lastTtsLatencyMs;
}

async function serverSpeak(text: string, lang: Lang, onEnd?: () => void): Promise<boolean> {
  try {
    const res = await api.tts(text, lang);
    if (!res || res.blob.size < 10) return false;
    lastTtsLatencyMs = res.ms;
    const url = URL.createObjectURL(res.blob);
    const audio = new Audio(url);
    audio.onended = () => { URL.revokeObjectURL(url); onEnd?.(); };
    audio.onerror = () => { URL.revokeObjectURL(url); onEnd?.(); };
    await audio.play();
    return true;
  } catch {
    return false;
  }
}

export async function speak(text: string, lang: Lang, onEnd?: () => void, rate = 0.9): Promise<void> {
  // Try server TTS first (non-blocking); fall back to browser
  const serverOk = await serverSpeak(text, lang, onEnd);
  if (!serverOk) {
    browserSpeak(text, lang, onEnd, rate);
  }
}

export function cancelTTS(): void {
  if (isTTSSupported()) window.speechSynthesis.cancel();
}

export function hasVoice(lang: Lang): boolean {
  if (!isTTSSupported()) return false;
  const voices = window.speechSynthesis.getVoices();
  if (voices.length === 0) return true; // async loading
  return pickVoice(lang) !== null;
}
