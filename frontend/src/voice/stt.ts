// STT – Web Speech API wrapper

import { STT_LANG, type Lang } from '../i18n/translations';

export type STTError = 'no-speech' | 'audio-capture' | 'not-allowed' | 'network' | 'unsupported' | 'unknown';

export interface STTResult {
  transcript: string;
  confidence: number;
  final: boolean;
}

export interface STTCallbacks {
  onResult: (result: STTResult) => void;
  onError: (err: STTError, msg: string) => void;
  onStart: () => void;
  onEnd: () => void;
}

export function isSpeechRecognitionSupported(): boolean {
  return 'SpeechRecognition' in window || 'webkitSpeechRecognition' in window;
}

export class STTSession {
  private recognition: SpeechRecognition | null = null;
  private active = false;

  constructor(private lang: Lang, private whisper: boolean) {}

  start(callbacks: STTCallbacks): void {
    if (!isSpeechRecognitionSupported()) {
      callbacks.onError('unsupported', 'Speech recognition not supported in this browser.');
      return;
    }

    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    this.recognition = new SR();
    const r = this.recognition!;
    r.lang = STT_LANG[this.lang];
    r.continuous = false;
    r.interimResults = true;
    r.maxAlternatives = 1;

    r.onstart = () => {
      this.active = true;
      callbacks.onStart();
    };

    r.onresult = (event: SpeechRecognitionEvent) => {
      const result = event.results[event.resultIndex];
      callbacks.onResult({
        transcript: result[0].transcript,
        confidence: result[0].confidence,
        final: result.isFinal,
      });
    };

    r.onerror = (event: SpeechRecognitionErrorEvent) => {
      const knownErrors: STTError[] = ['no-speech', 'audio-capture', 'not-allowed', 'network'];
      const err = knownErrors.includes(event.error as STTError)
        ? (event.error as STTError)
        : 'unknown';
      callbacks.onError(err, event.error);
      this.active = false;
    };

    r.onend = () => {
      this.active = false;
      callbacks.onEnd();
    };

    r.start();
  }

  stop(): void {
    if (this.recognition && this.active) {
      this.recognition.stop();
      this.active = false;
    }
  }

  isActive(): boolean {
    return this.active;
  }
}
