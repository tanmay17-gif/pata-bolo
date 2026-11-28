// STT – server IndicConformer (/api/stt) -> browser SpeechRecognition -> typed fallback

import { STT_LANG, type Lang } from '../i18n/translations';
import { api } from '../api';
import { startAudioRecorder, type AudioRecorderHandle } from './whisper';

export type STTError =
  | 'no-speech'
  | 'audio-capture'
  | 'not-allowed'
  | 'network'
  | 'unsupported'
  | 'unknown';

export interface STTResult {
  transcript: string;
  confidence: number;
  final: boolean;
  ms?: number;
  engine?: string;
}

export interface STTCallbacks {
  onResult: (result: STTResult) => void;
  onError: (err: STTError, msg: string) => void;
  onStart: () => void;
  onEnd: () => void;
  onLevel?: (level: number) => void;
}

export interface STTOptions {
  preferServer?: boolean;
  privateOnly?: boolean;
}

export function isSpeechRecognitionSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    ('SpeechRecognition' in window || 'webkitSpeechRecognition' in window)
  );
}

export class STTSession {
  private recognition: SpeechRecognition | null = null;
  private recorder: AudioRecorderHandle | null = null;
  private active = false;
  private mode: 'server' | 'browser' = 'browser';

  constructor(
    private lang: Lang,
    private whisper: boolean,
    private options: STTOptions = {},
  ) {}

  async start(callbacks: STTCallbacks): Promise<void> {
    const { preferServer = false, privateOnly = false } = this.options;

    if (preferServer || privateOnly) {
      this.mode = 'server';
      try {
        this.active = true;
        callbacks.onStart();
        this.recorder = await startAudioRecorder({
          whisper: this.whisper,
          onLevel: callbacks.onLevel,
          onSilenceEnd: async (wavBlob: Blob) => {
            await this.submitToServer(wavBlob, callbacks, privateOnly);
          },
        });
        return;
      } catch (err: any) {
        this.active = false;
        if (err?.name === 'NotAllowedError') {
          callbacks.onError('not-allowed', 'Microphone permission denied.');
          return;
        }
        if (privateOnly) {
          callbacks.onError('audio-capture', 'Could not capture microphone audio.');
          return;
        }
        // Otherwise fall through to browser SpeechRecognition
      }
    }

    this.startBrowserSTT(callbacks);
  }

  private async submitToServer(
    wavBlob: Blob,
    callbacks: STTCallbacks,
    privateOnly: boolean,
  ): Promise<void> {
    this.active = false;
    if (!wavBlob || wavBlob.size < 100) {
      callbacks.onError('no-speech', 'No speech detected.');
      callbacks.onEnd();
      return;
    }

    try {
      const serverRes = await api.stt(wavBlob, this.lang);
      if (serverRes && serverRes.text) {
        callbacks.onResult({
          transcript: serverRes.text,
          confidence: 0.9,
          final: true,
          ms: serverRes.ms,
          engine: serverRes.engine,
        });
        callbacks.onEnd();
        return;
      }
      if (serverRes && !serverRes.text) {
        callbacks.onError('no-speech', 'No speech recognized.');
        callbacks.onEnd();
        return;
      }
    } catch {
      // Fall through to fallback handling
    }

    if (privateOnly) {
      callbacks.onError(
        'unsupported',
        'On-device speech engine unavailable right now — please type instead.',
      );
      callbacks.onEnd();
      return;
    }

    // Server unavailable (503) — fall back to browser SpeechRecognition for next tap or inform user
    if (isSpeechRecognitionSupported()) {
      this.startBrowserSTT(callbacks);
    } else {
      callbacks.onError('unsupported', 'Speech recognition not available — type below.');
      callbacks.onEnd();
    }
  }

  private startBrowserSTT(callbacks: STTCallbacks): void {
    this.mode = 'browser';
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
        engine: 'browser',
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
    if (this.mode === 'server' && this.recorder) {
      this.recorder.abort();
      this.recorder = null;
      this.active = false;
      return;
    }
    if (this.recognition && this.active) {
      this.recognition.stop();
      this.active = false;
    }
  }

  /**
   * End the utterance now and transcribe what was captured (tap-to-stop).
   * Unlike stop(), the server recorder's audio is submitted instead of discarded.
   */
  async finish(callbacks: STTCallbacks): Promise<void> {
    if (this.mode === 'server' && this.recorder) {
      const rec = this.recorder;
      this.recorder = null;
      const blob = await rec.stop();
      if (blob.size > 0) await this.submitToServer(blob, callbacks, Boolean(this.options.privateOnly));
      return;
    }
    if (this.recognition && this.active) {
      this.recognition.stop();
    }
  }

  isActive(): boolean {
    return this.active;
  }
}
