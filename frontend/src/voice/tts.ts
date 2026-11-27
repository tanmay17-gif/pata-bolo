// TTS – Web Speech Synthesis wrapper

import { type Lang } from '../i18n/translations';

const LANG_CODES: Record<Lang, string> = {
  hi: 'hi-IN',
  en: 'en-IN',
  mr: 'mr-IN',
  ta: 'ta-IN',
};

function pickVoice(lang: Lang): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis.getVoices();
  const code = LANG_CODES[lang];
  // Exact match first
  let voice = voices.find(v => v.lang === code) || null;
  // Prefix match
  if (!voice) voice = voices.find(v => v.lang.startsWith(code.split('-')[0])) || null;
  return voice;
}

export function isTTSSupported(): boolean {
  return 'speechSynthesis' in window;
}

export function speak(text: string, lang: Lang, onEnd?: () => void): void {
  if (!isTTSSupported()) {
    onEnd?.();
    return;
  }
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = LANG_CODES[lang];
  const voice = pickVoice(lang);
  if (voice) utter.voice = voice;
  utter.rate = 0.9;
  utter.pitch = 1.0;
  utter.onend = () => onEnd?.();
  utter.onerror = () => onEnd?.();
  window.speechSynthesis.speak(utter);
}

export function cancelTTS(): void {
  if (isTTSSupported()) window.speechSynthesis.cancel();
}

export function hasVoice(lang: Lang): boolean {
  return pickVoice(lang) !== null;
}
