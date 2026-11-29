import { useCallback, useEffect, useRef, useState } from 'react';
import { Mic, Square } from 'lucide-react';
import type { Lang } from '../../i18n/translations';
import { STTSession, type STTCallbacks } from '../../voice/stt';
import { cancelTTS } from '../../voice/tts';

export interface MicStrings {
  tapToSpeak: string;
  stopListening: string;
  listeningNow: string;
}

/**
 * Tap to start, tap again (or pause speaking) to finish. Uses the on-device server STT
 * when it is ready, otherwise browser recognition (interim text via onInterim).
 */
export default function MicControl({
  lang, preferServer, privateOnly = false, disabled, onFinal, onInterim, onError,
  s, variant = 'customer', label,
}: {
  lang: Lang;
  preferServer: boolean;
  privateOnly?: boolean;
  disabled?: boolean;
  onFinal: (text: string) => void;
  onInterim?: (text: string) => void;
  onError?: (msg: string) => void;
  s: MicStrings;
  variant?: 'customer' | 'driver';
  label?: string;
}) {
  const [active, setActive] = useState(false);
  const sessionRef = useRef<STTSession | null>(null);
  const callbacksRef = useRef<STTCallbacks | null>(null);
  const ringRef = useRef<HTMLSpanElement>(null);
  const cb = useRef({ onFinal, onInterim, onError });
  cb.current = { onFinal, onInterim, onError };

  const end = useCallback(() => {
    sessionRef.current = null;
    callbacksRef.current = null;
    setActive(false);
    cb.current.onInterim?.('');
    ringRef.current?.style.setProperty('--level', '0');
  }, []);

  useEffect(() => () => { sessionRef.current?.stop(); }, []);

  // Stop when the language or engine changes mid-capture.
  useEffect(() => () => { sessionRef.current?.stop(); end(); }, [lang, preferServer, end]);

  const start = useCallback(async () => {
    cancelTTS(); // speaking over the AI stops it, and the mic never hears it
    const session = new STTSession(lang, false, { preferServer, privateOnly });
    sessionRef.current = session;
    setActive(true);
    const callbacks: STTCallbacks = {
      onStart: () => {},
      onEnd: () => { if (sessionRef.current === session) end(); },
      onError: (_err, msg) => {
        if (sessionRef.current === session) end();
        cb.current.onError?.(msg);
      },
      onLevel: lv => { ringRef.current?.style.setProperty('--level', lv.toFixed(2)); },
      onResult: res => {
        if (res.final) {
          const text = res.transcript.trim();
          if (sessionRef.current === session) end();
          if (text) cb.current.onFinal(text);
        } else {
          cb.current.onInterim?.(res.transcript);
        }
      },
    };
    callbacksRef.current = callbacks;
    await session.start(callbacks);
  }, [lang, preferServer, privateOnly, end]);

  const toggle = useCallback(() => {
    const session = sessionRef.current;
    if (session) {
      const callbacks = callbacksRef.current;
      if (callbacks) void session.finish(callbacks);
      else session.stop();
      setActive(false);
      return;
    }
    if (!disabled) void start();
  }, [disabled, start]);

  const text = active ? s.stopListening : s.tapToSpeak;
  return (
    <div className={`mic-control mic-${variant}`}>
      <button
        type="button"
        className={`mic-btn${active ? ' active' : ''}`}
        onClick={toggle}
        disabled={disabled && !active}
        aria-pressed={active}
        aria-label={label ? `${label}: ${text}` : text}
      >
        <span className="mic-ring" ref={ringRef} aria-hidden="true" />
        {active ? <Square size={22} strokeWidth={1.75} aria-hidden="true" /> : <Mic size={variant === 'driver' ? 20 : 28} strokeWidth={1.75} aria-hidden="true" />}
      </button>
      <span className="mic-hint" aria-hidden="true">{active ? s.listeningNow : text}</span>
    </div>
  );
}
