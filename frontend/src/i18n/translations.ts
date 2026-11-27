import hi from './hi.json';
import en from './en.json';
import mr from './mr.json';
import ta from './ta.json';

export type Lang = 'hi' | 'en' | 'mr' | 'ta';
export type Translations = typeof hi;

export const TRANSLATIONS: Record<Lang, Translations> = { hi, en, mr, ta };

export const LANG_NAMES: Record<Lang, string> = {
  hi: 'हिन्दी',
  en: 'English',
  mr: 'मराठी',
  ta: 'தமிழ்',
};

export const STT_LANG: Record<Lang, string> = {
  hi: 'hi-IN',
  en: 'en-IN',
  mr: 'mr-IN',
  ta: 'ta-IN',
};
