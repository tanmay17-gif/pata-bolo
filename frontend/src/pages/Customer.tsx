import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';

import { LangContext, ConfigContext } from '../App';
import { LANG_NAMES, type Lang } from '../i18n/translations';
import { STTSession, isSpeechRecognitionSupported, type STTError } from '../voice/stt';
import { speak, isTTSSupported, hasVoice } from '../voice/tts';
import { detectIntent } from '../voice/intents';
import { startWhisperStream, getLevel, vibrate, type WhisperStream } from '../voice/whisper';
import { api, type ResolveResponse, type GPS, type ConfigResponse } from '../api';
import MapView from '../map';

type FlowState =
  | 'IDLE'
  | 'LISTENING'
  | 'PARSING'
  | 'RESOLVING'
  | 'READBACK'
  | 'CONFIRMED'
  | 'CORRECTING'
  | 'DISAMBIGUATING'
  | 'SHARE_OFFER'
  | 'TEACH'
  | 'DONE';

function LangSwitcher() {
  const { lang, setLang } = useContext(LangContext);
  return (
    <div className="flex gap-8" style={{ flexWrap: 'wrap' }}>
      {(Object.entries(LANG_NAMES) as [Lang, string][]).map(([l, name]) => (
        <button
          key={l}
          className={`sample-chip${lang === l ? ' btn-primary' : ''}`}
          style={lang === l ? { background: 'var(--brand)', color: '#fff', borderColor: 'var(--brand)' } : {}}
          onClick={() => setLang(l)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function StatusChips({ config, sttOk, ttsOk }: {
  config: ConfigResponse;
  sttOk: boolean;
  ttsOk: boolean;
}) {
  return (
    <div className="flex gap-8" style={{ flexWrap: 'wrap' }}>
      <span className={`chip ${sttOk ? 'ok' : 'warn'}`}>
        🎤 Speech: {sttOk ? 'browser ✓' : 'not available'}
      </span>
      <span className={`chip ${config.llm ? 'ok' : ''}`}>
        🤖 AI parser: {config.llm ? `${config.llm_provider} ✓` : 'offline (add GEMINI_API_KEY to enhance)'}
      </span>
      <span className={`chip ${config.demo ? 'demo' : config.overpass === 'live' ? 'ok' : 'warn'}`}>
        🗺 Map data: {config.demo ? 'demo fixture' : config.overpass}
      </span>
      {!ttsOk && <span className="chip warn">🔇 TTS: not available</span>}
    </div>
  );
}

function ConfidenceChip({ confidence }: { confidence: number }) {
  const cls = confidence >= 0.8 ? 'confidence-green' : confidence >= 0.6 ? 'confidence-amber' : 'confidence-red';
  const label = confidence >= 0.8 ? 'High' : confidence >= 0.6 ? 'Medium' : 'Low';
  return <span className={`chip ${cls}`}>🎯 {label} ({Math.round(confidence * 100)}%)</span>;
}

function LevelMeter({ level }: { level: number }) {
  return (
    <div className="level-meter">
      <div className="level-bar" style={{ width: `${Math.round(level * 100)}%` }} />
    </div>
  );
}

export default function CustomerPage() {
  const { lang, t } = useContext(LangContext);
  const config = useContext(ConfigContext);
  const navigate = useNavigate();

  const [flow, setFlow] = useState<FlowState>('IDLE');
  const [transcript, setTranscript] = useState('');
  const [interimTranscript, setInterimTranscript] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResolveResponse | null>(null);
  const [gps, setGps] = useState<GPS | null>(null);
  const [whisperMode, setWhisperMode] = useState(false);
  const [level, setLevel] = useState(0);
  const [ttsOk] = useState(() => isTTSSupported());
  const [sttOk] = useState(() => isSpeechRecognitionSupported());
  const [teachName, setTeachName] = useState('');
  const [copiedDigipin, setCopiedDigipin] = useState(false);

  const sttRef = useRef<STTSession | null>(null);
  const whisperRef = useRef<WhisperStream | null>(null);
  const levelTimer = useRef<number | null>(null);

  // GPS watcher
  useEffect(() => {
    if (!navigator.geolocation) return;
    const id = navigator.geolocation.watchPosition(
      pos => setGps({ lat: pos.coords.latitude, lng: pos.coords.longitude, acc: pos.coords.accuracy }),
      () => {},
      { enableHighAccuracy: true }
    );
    return () => navigator.geolocation.clearWatch(id);
  }, []);

  const stopListening = useCallback(() => {
    sttRef.current?.stop();
    if (whisperRef.current) {
      whisperRef.current.stop();
      whisperRef.current = null;
    }
    if (levelTimer.current) clearInterval(levelTimer.current);
    setLevel(0);
  }, []);

  const resolveTranscript = useCallback(async (text: string) => {
    if (!text.trim()) {
      setError(t.noSpeech);
      setFlow('IDLE');
      return;
    }
    setFlow('RESOLVING');
    setError(null);
    try {
      const res = await api.resolve({
        transcript: text,
        lang,
        gps,
        whisper: whisperMode,
      });
      setResult(res);

      if (res.status === 'teach') {
        setFlow('TEACH');
        speak(t.teachMode, lang);
        return;
      }

      setFlow('READBACK');
      if (res.readback?.text) {
        speak(res.readback.text, lang, () => {
          // Auto-listen for yes/no after readback
          if (res.status === 'ok' || res.status === 'low_confidence') {
            setTimeout(() => startListening('confirm'), 500);
          }
        });
      }
    } catch (e) {
      setError('Could not resolve. Try again.');
      setFlow('IDLE');
    }
  }, [lang, gps, whisperMode, t]);

  const startListening = useCallback(async (mode: 'address' | 'confirm' | 'teach' = 'address') => {
    setError(null);
    setFlow('LISTENING');
    setInterimTranscript('');

    if (whisperMode) {
      try {
        const ws = await startWhisperStream();
        whisperRef.current = ws;
        levelTimer.current = window.setInterval(() => {
          setLevel(getLevel(ws.analyser));
        }, 100);
        vibrate(50);
      } catch {
        setError('Microphone not available');
        setFlow('IDLE');
        return;
      }
    }

    sttRef.current = new STTSession(lang, whisperMode);
    sttRef.current.start({
      onStart: () => setFlow('LISTENING'),
      onResult: (res) => {
        setInterimTranscript(res.transcript);
        if (res.final) {
          stopListening();
          const text = res.transcript.trim();

          if (mode === 'confirm') {
            const intent = detectIntent(text);
            if (intent === 'yes') {
              handleConfirm();
              return;
            } else if (intent === 'no') {
              setFlow('CORRECTING');
              speak('Kaunsa landmark galat hai?', lang);
              return;
            } else if (intent === 'emergency') {
              navigate('/emergency');
              return;
            }
          }

          if (mode === 'teach') {
            handleTeachSave(text);
            return;
          }

          setTranscript(text);
          setFlow('PARSING');
          resolveTranscript(text);
        }
      },
      onError: (err: STTError) => {
        stopListening();
        const msgs: Record<STTError, string> = {
          'no-speech': t.noSpeech,
          'audio-capture': t.notAllowed,
          'not-allowed': t.notAllowed,
          'network': t.networkError,
          'unsupported': 'Speech recognition not supported.',
          'unknown': 'Unknown error.',
        };
        setError(msgs[err] || msgs['unknown']);
        setFlow('IDLE');
      },
      onEnd: () => stopListening(),
    });
  }, [lang, whisperMode, stopListening, resolveTranscript, navigate, t]);

  const handleConfirm = useCallback(async () => {
    if (!result?.pin || !result?.digipin) return;
    setFlow('SHARE_OFFER');
    speak('DIGIPIN hai ' + result.digipin.replace(/-/g, ' ... ') + ' ... WhatsApp par bhejun?', lang);
    try {
      await api.confirm({
        pin: { lat: result.pin.lat, lng: result.pin.lng },
        digipin: result.digipin,
        aliases: result.parsed.map(p => ({ text: p.text, lang })),
      });
    } catch (e) {}
  }, [result, lang]);

  const handleTeachSave = useCallback(async (name: string) => {
    if (!result?.pin || !result?.digipin) return;
    try {
      await api.confirm({
        pin: { lat: result.pin.lat, lng: result.pin.lng },
        digipin: result.digipin,
        aliases: [{ text: name, lang }],
      });
      setFlow('SHARE_OFFER');
      speak('Shukriya! Jagah save ho gayi.', lang);
    } catch (e) {}
  }, [result, lang]);

  const handleShare = useCallback(() => {
    if (!result?.pin || !result?.digipin) return;
    const { lat, lng } = result.pin;
    const dp = result.digipin;
    const driverUrl = `${window.location.origin}/d/${encodeURIComponent(dp)}?l=${lang}`;
    const text = `📍 ${dp}\nhttps://maps.google.com/?q=${lat},${lng}\n🚗 Driver: ${driverUrl}`;
    const waUrl = `https://wa.me/?text=${encodeURIComponent(text)}`;
    window.open(waUrl, '_blank');
  }, [result, lang]);

  const handleCopyDigipin = useCallback(() => {
    if (!result?.digipin) return;
    navigator.clipboard.writeText(result.digipin).then(() => {
      setCopiedDigipin(true);
      setTimeout(() => setCopiedDigipin(false), 2000);
    });
  }, [result]);

  const handleSamplePhrase = (phrase: string) => {
    setTranscript(phrase);
    setFlow('PARSING');
    resolveTranscript(phrase);
  };

  const handleTypeSubmit = () => {
    if (transcript.trim()) {
      setFlow('PARSING');
      resolveTranscript(transcript);
    }
  };

  return (
    <div className="container page">
      {/* Header */}
      <div className="flex justify-between items-center" style={{ paddingTop: 16 }}>
        <div>
          <h1 style={{ color: 'var(--brand)' }}>{t.appName}</h1>
          <p className="text-sm text-muted">{t.tagline}</p>
        </div>
        <button
          className="btn btn-danger"
          style={{ padding: '8px 16px', fontSize: 13 }}
          onClick={() => navigate('/emergency')}
        >
          🆘 {t.emergency}
        </button>
      </div>

      {/* Status chips */}
      <div className="mt-16">
        <StatusChips config={config} sttOk={sttOk} ttsOk={ttsOk} />
      </div>

      {/* Language switcher */}
      <div className="mt-16">
        <p className="text-sm text-muted" style={{ marginBottom: 8 }}>{t.langLabel}:</p>
        <LangSwitcher />
      </div>

      {/* Whisper toggle */}
      <div className="mt-16 flex items-center gap-8">
        <button
          className={`btn btn-secondary${whisperMode ? ' btn-primary' : ''}`}
          style={{ padding: '8px 16px', fontSize: 13, ...(whisperMode ? { background: 'var(--brand)', color: '#fff' } : {}) }}
          onClick={() => setWhisperMode(w => !w)}
        >
          🤫 {t.whisperMode}
        </button>
        {whisperMode && <span className="text-sm text-muted">{t.holdCloser}</span>}
      </div>

      {/* Mic button */}
      <div className="flex flex-col items-center gap-16 mt-16">
        <button
          className={`mic-btn${flow === 'LISTENING' ? ' listening' : ''}`}
          onClick={() => {
            if (flow === 'LISTENING') {
              stopListening();
              setFlow('IDLE');
            } else if (flow === 'IDLE' || flow === 'CORRECTING') {
              startListening('address');
            }
          }}
          aria-label={flow === 'LISTENING' ? t.listening : t.tapMicToStart}
        >
          {flow === 'LISTENING' ? '⏹' : '🎤'}
        </button>

        {flow === 'LISTENING' && <p className="text-sm" style={{ color: 'var(--red)' }}>{t.listening}</p>}
        {flow === 'RESOLVING' && (
          <div className="flex items-center gap-8">
            <div className="spinner" />
            <p className="text-sm text-muted">{t.processing}</p>
          </div>
        )}
        {whisperMode && flow === 'LISTENING' && (
          <div style={{ width: '200px' }}>
            <LevelMeter level={level} />
          </div>
        )}
      </div>

      {/* Transcript (editable) */}
      <div className="mt-16">
        <p className="text-sm text-muted" style={{ marginBottom: 8 }}>{t.orType}:</p>
        <textarea
          className="transcript-box"
          value={flow === 'LISTENING' ? interimTranscript : transcript}
          onChange={e => setTranscript(e.target.value)}
          placeholder="Hari Sweets ke saamne hoon..."
          rows={3}
        />
        <button
          className="btn btn-primary mt-8"
          style={{ width: '100%' }}
          onClick={handleTypeSubmit}
          disabled={!transcript.trim()}
        >
          🔍 {t.processing.replace('...', '')}
        </button>
      </div>

      {/* Sample phrases */}
      <div className="mt-16">
        <div className="flex gap-8" style={{ flexWrap: 'nowrap', overflowX: 'auto', paddingBottom: 8 }}>
          {t.samplePhrases.map(phrase => (
            <button key={phrase} className="sample-chip" onClick={() => handleSamplePhrase(phrase)}>
              {phrase}
            </button>
          ))}
        </div>
      </div>

      {/* Error */}
      {error && (
        <div className="card mt-16" style={{ borderColor: 'var(--red)', background: '#FEF2F2' }}>
          <p style={{ color: 'var(--red)' }}>⚠️ {error}</p>
        </div>
      )}

      {/* Result */}
      {result && result.pin && (flow === 'READBACK' || flow === 'CONFIRMED' || flow === 'SHARE_OFFER' || flow === 'DONE') && (
        <div className="mt-16 flex flex-col gap-12">
          {/* Map */}
          <MapView
            pin={result.pin}
            constraints={result.constraints}
            candidates={result.candidates}
          />

          {/* Readback */}
          <div className="card">
            <h3>📢 {result.readback?.text}</h3>
            <div className="flex gap-8 mt-8" style={{ flexWrap: 'wrap' }}>
              <ConfidenceChip confidence={result.confidence} />
              {result.overpass_source === 'fixture' && (
                <span className="chip demo">📦 Demo data</span>
              )}
            </div>
          </div>

          {/* DIGIPIN */}
          <div className="card">
            <p className="text-sm text-muted">{t.digipin}</p>
            <div className="flex items-center gap-12 mt-8">
              <span className="digipin-code">{result.digipin}</span>
              <button className="btn btn-secondary" style={{ padding: '8px 14px', fontSize: 13 }} onClick={handleCopyDigipin}>
                {copiedDigipin ? t.copied : t.copy}
              </button>
            </div>
          </div>

          {/* Confirm / Retry */}
          {flow === 'READBACK' && (
            <div className="flex gap-12">
              <button className="btn btn-primary" style={{ flex: 1 }} onClick={handleConfirm}>
                ✅ {t.confirm}
              </button>
              <button className="btn btn-secondary" style={{ flex: 1 }} onClick={() => { setFlow('IDLE'); setResult(null); setTranscript(''); }}>
                🔄 {t.retry}
              </button>
            </div>
          )}

          {/* Share */}
          {(flow === 'SHARE_OFFER' || flow === 'CONFIRMED') && (
            <div className="flex gap-12">
              <button className="btn btn-primary" style={{ flex: 1 }} onClick={handleShare}>
                📤 {t.sendWhatsApp}
              </button>
              <button className="btn btn-secondary" style={{ flex: 1 }} onClick={() => navigate(`/driver?to=${result.pin?.lat},${result.pin?.lng}&l=${lang}`)}>
                🚗 {t.driverLink}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Teach mode */}
      {flow === 'TEACH' && result?.pin && (
        <div className="card mt-16">
          <p className="text-sm text-muted">{t.teachMode}</p>
          <input
            className="transcript-box mt-8"
            placeholder={t.teachQuestion}
            value={teachName}
            onChange={e => setTeachName(e.target.value)}
            style={{ height: 44 }}
          />
          <div className="flex gap-12 mt-8">
            <button className="btn btn-primary" style={{ flex: 1 }} onClick={() => handleTeachSave(teachName)}>
              💾 Save
            </button>
            <button className="btn btn-secondary" style={{ flex: 1 }} onClick={() => { startListening('teach'); }}>
              🎤 Speak
            </button>
          </div>
          {result.digipin && (
            <div className="mt-8">
              <p className="text-sm text-muted">{t.digipin}</p>
              <span className="digipin-code">{result.digipin}</span>
            </div>
          )}
        </div>
      )}

      {/* Footer */}
      <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
    </div>
  );
}
