import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';

import { LangContext, ConfigContext } from '../App';
import { LANG_NAMES, type Lang } from '../i18n/translations';
import { STTSession, isSpeechRecognitionSupported, type STTError } from '../voice/stt';
import { speak, isTTSSupported, hasVoice } from '../voice/tts';
import { detectIntent } from '../voice/intents';
import { startWhisperStream, getLevel, vibrate, type WhisperStream } from '../voice/whisper';
import { api, type ResolveResponse, type GPS, type ConfigResponse, type Candidate } from '../api';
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
          className="sample-chip"
          style={lang === l ? { background: 'var(--brand)', color: '#fff', borderColor: 'var(--brand)' } : {}}
          onClick={() => setLang(l)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function StatusChips({ config, sttOk, ttsVoiceOk, overpassSource }: {
  config: ConfigResponse;
  sttOk: boolean;
  ttsVoiceOk: boolean;
  overpassSource?: string;
}) {
  const mapSource = overpassSource || (config.demo ? 'demo fixture' : config.overpass);
  return (
    <div className="flex gap-8" style={{ flexWrap: 'wrap' }}>
      <span className={`chip ${sttOk ? 'ok' : 'warn'}`}>
        🎤 Speech: {sttOk ? 'browser ✓' : 'typed fallback'}
      </span>
      <span className={`chip ${config.llm ? 'ok' : ''}`}>
        🤖 AI parser: {config.llm ? `${config.llm_provider} ✓` : 'offline (add GEMINI_API_KEY to enhance)'}
      </span>
      <span className={`chip ${mapSource === 'fixture' || config.demo ? 'demo' : mapSource === 'live' ? 'ok' : 'warn'}`}>
        🗺 Map data: {mapSource}
      </span>
      {!ttsVoiceOk && <span className="chip warn">🔇 Voice missing — reading text shown</span>}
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
    <div className="level-meter" aria-label="Microphone volume level">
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
  const [manualTap, setManualTap] = useState(false);
  const [whisperMode, setWhisperMode] = useState(false);
  const [muteTtsInWhisper, setMuteTtsInWhisper] = useState(false);
  const [suggestWhisper, setSuggestWhisper] = useState(false);
  const [level, setLevel] = useState(0);
  const [ttsVoiceOk, setTtsVoiceOk] = useState(() => isTTSSupported() && hasVoice(lang));
  const [sttOk] = useState(() => isSpeechRecognitionSupported());
  const [teachName, setTeachName] = useState('');
  const [copiedDigipin, setCopiedDigipin] = useState(false);
  const [helpImproveMap, setHelpImproveMap] = useState(true);
  const [demoMode, setDemoMode] = useState(false);
  const [showOnboarding, setShowOnboarding] = useState(() => !localStorage.getItem('pb_onboarded'));

  const sttRef = useRef<STTSession | null>(null);
  const whisperRef = useRef<WhisperStream | null>(null);
  const levelTimer = useRef<number | null>(null);
  const lowLevelSamples = useRef(0);
  const resultRef = useRef<ResolveResponse | null>(null);
  resultRef.current = result;

  // Watch TTS voice availability
  useEffect(() => {
    const check = () => setTtsVoiceOk(isTTSSupported() && hasVoice(lang));
    check();
    if (isTTSSupported()) {
      window.speechSynthesis.addEventListener?.('voiceschanged', check);
      return () => window.speechSynthesis.removeEventListener?.('voiceschanged', check);
    }
  }, [lang]);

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
    if (levelTimer.current) {
      clearInterval(levelTimer.current);
      levelTimer.current = null;
    }
    setLevel(0);
  }, []);

  const speakOrShow = useCallback((text: string, onEnd?: () => void) => {
    if (whisperMode) vibrate([60, 40, 60]);
    if (whisperMode && muteTtsInWhisper) {
      onEnd?.();
      return;
    }
    speak(text, lang, onEnd);
  }, [whisperMode, muteTtsInWhisper, lang]);

  const handleConfirm = useCallback(async (overrideResult?: ResolveResponse) => {
    const res = overrideResult || resultRef.current;
    if (!res?.pin || !res?.digipin) return;
    setFlow('SHARE_OFFER');
    vibrate(100);
    const spokenDigipin = res.digipin.replace(/-/g, ' ... ');
    speakOrShow(`DIGIPIN ${spokenDigipin}. WhatsApp par bhejun?`, () => {
      // Auto-listen for "driver ko bhejo" / "haan"
    });
    if (helpImproveMap) {
      try {
        await api.confirm({
          pin: { lat: res.pin.lat, lng: res.pin.lng },
          digipin: res.digipin,
          aliases: res.parsed.map(p => ({ text: p.text, lang })),
        });
      } catch {
        // Non-fatal
      }
    }
  }, [lang, helpImproveMap, speakOrShow]);

  const handleTeachSave = useCallback(async (name: string) => {
    const res = resultRef.current;
    if (!res?.pin || !res?.digipin || !name.trim()) return;
    try {
      await api.confirm({
        pin: { lat: res.pin.lat, lng: res.pin.lng },
        digipin: res.digipin,
        aliases: [{ text: name.trim(), lang }],
      });
      setFlow('SHARE_OFFER');
      speakOrShow('धन्यवाद! जगह सहेज ली गई।');
    } catch {
      setError('Could not save place.');
    }
  }, [lang, speakOrShow]);

  const resolveTranscript = useCallback(async (text: string, gpsOverride?: GPS) => {
    const trimmed = text.trim();
    if (!trimmed) {
      setError(t.noSpeech);
      setFlow('IDLE');
      return;
    }
    if (detectIntent(trimmed) === 'emergency') {
      navigate(`/emergency?t=${encodeURIComponent(trimmed)}`);
      return;
    }

    setFlow('RESOLVING');
    setError(null);
    const activeGps = gpsOverride || gps || (demoMode ? { lat: 19.0760, lng: 72.8777, acc: 25 } : null);
    try {
      const res = await api.resolve({
        transcript: trimmed,
        lang,
        gps: activeGps,
        whisper: whisperMode,
        use_fixture: demoMode ? true : undefined,
      });
      setResult(res);

      if (res.status === 'teach') {
        setFlow('TEACH');
        speakOrShow(t.teachMode);
        return;
      }

      if (res.status === 'ambiguous' && res.question) {
        setFlow('DISAMBIGUATING');
        speakOrShow(res.question.text, () => {
          setTimeout(() => startListening('disambiguate'), 400);
        });
        return;
      }

      if (res.status === 'no_match') {
        setFlow('IDLE');
        setError(res.readback?.text || t.noPinFound);
        speakOrShow(res.readback?.text || t.noPinFound);
        return;
      }

      setFlow('READBACK');
      if (res.readback?.text) {
        speakOrShow(res.readback.text, () => {
          setTimeout(() => startListening('confirm'), 450);
        });
      }
    } catch {
      setError('Could not resolve. Try again.');
      setFlow('IDLE');
    }
  }, [lang, gps, whisperMode, t, navigate, speakOrShow]);

  const pickCandidatePin = useCallback(async (cand: Candidate) => {
    try {
      const enc = await api.encode(cand.lat, cand.lng);
      const updated: ResolveResponse = {
        status: 'ok',
        pin: { lat: cand.lat, lng: cand.lng, radius_m: 20 },
        digipin: enc.digipin,
        confidence: cand.score,
        parsed: resultRef.current?.parsed || [{ text: cand.name, relation: 'near', hints: {}, extras: {} }],
        candidates: [cand],
        constraints: [{ lat: cand.lat, lng: cand.lng, kind: 'near', landmark: cand.name }],
        readback: { text: cand.name, lang },
      };
      setResult(updated);
      setFlow('READBACK');
      speakOrShow(cand.name, () => setTimeout(() => startListening('confirm'), 400));
    } catch {
      setError('Could not select candidate.');
    }
  }, [lang, speakOrShow]);

  const startListening = useCallback(async (mode: 'address' | 'confirm' | 'teach' | 'disambiguate' = 'address') => {
    setError(null);
    setFlow('LISTENING');
    setInterimTranscript('');
    lowLevelSamples.current = 0;

    // Start mic level meter (always in whisper mode, or when supported)
    try {
      const ws = await startWhisperStream();
      whisperRef.current = ws;
      levelTimer.current = window.setInterval(() => {
        const lv = getLevel(ws.analyser);
        setLevel(lv);
        if (!whisperMode && lv < 0.04) {
          lowLevelSamples.current += 1;
          if (lowLevelSamples.current > 20) setSuggestWhisper(true);
        } else if (lv >= 0.08) {
          lowLevelSamples.current = 0;
        }
      }, 100);
      if (whisperMode) vibrate(50);
    } catch {
      // If getUserMedia fails, still allow STT to try
    }

    sttRef.current = new STTSession(lang, whisperMode);
    sttRef.current.start({
      onStart: () => setFlow('LISTENING'),
      onResult: (res) => {
        setInterimTranscript(res.transcript);
        if (res.final) {
          stopListening();
          const text = res.transcript.trim();
          const intent = detectIntent(text);

          if (intent === 'emergency') {
            navigate(`/emergency?t=${encodeURIComponent(text)}`);
            return;
          }

          if (mode === 'confirm') {
            if (intent === 'yes') {
              handleConfirm();
              return;
            }
            if (intent === 'no') {
              setFlow('CORRECTING');
              speakOrShow('कौन सा लैंडमार्क गलत है?');
              return;
            }
            if (intent === 'driverShare') {
              handleShare();
              return;
            }
            if (intent === 'repeat' && resultRef.current?.readback?.text) {
              speakOrShow(resultRef.current.readback.text);
              setFlow('READBACK');
              return;
            }
          }

          if (mode === 'disambiguate' && resultRef.current?.question) {
            const opts = resultRef.current.question.options;
            if (intent === 1 && opts[0]) {
              pickCandidatePin({ name: opts[0].label, lat: opts[0].lat, lng: opts[0].lng, score: 0.85, source: 'user_pick' });
              return;
            }
            if (intent === 2 && opts[1]) {
              pickCandidatePin({ name: opts[1].label, lat: opts[1].lat, lng: opts[1].lng, score: 0.85, source: 'user_pick' });
              return;
            }
          }

          if (flow === 'CORRECTING' && resultRef.current?.candidates?.length) {
            if (typeof intent === 'number' && resultRef.current.candidates[intent - 1]) {
              pickCandidatePin(resultRef.current.candidates[intent - 1]);
              return;
            }
          }

          if (mode === 'teach') {
            setTeachName(text);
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
          'unsupported': 'Speech recognition not supported in this browser — use the text box below.',
          'unknown': 'Could not hear clearly. Please try again or type below.',
        };
        setError(msgs[err] || msgs.unknown);
        setFlow(resultRef.current?.pin ? 'READBACK' : 'IDLE');
      },
      onEnd: () => stopListening(),
    });
  }, [lang, whisperMode, stopListening, resolveTranscript, navigate, t, handleConfirm, handleTeachSave, pickCandidatePin, speakOrShow, flow]);

  const handleShare = useCallback(() => {
    const res = resultRef.current;
    if (!res?.pin || !res?.digipin) return;
    const { lat, lng } = res.pin;
    const dp = res.digipin;
    const phraseParam = transcript ? `&t=${encodeURIComponent(transcript)}` : '';
    const driverUrl = `${window.location.origin}/d/${encodeURIComponent(dp)}?l=${lang}${phraseParam}`;
    const text = `📍 ${dp}\nhttps://maps.google.com/?q=${lat},${lng}\n🚗 Driver: ${driverUrl}`;
    if (navigator.share) {
      navigator.share({ title: 'Pata Bolo Location', text }).catch(() => {
        window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank');
      });
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank');
    }
  }, [lang, transcript]);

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

  const handleMapTap = (lat: number, lng: number) => {
    const tappedGps: GPS = { lat, lng, acc: 30 };
    setGps(tappedGps);
    setManualTap(false);
    if (transcript.trim()) {
      resolveTranscript(transcript, tappedGps);
    }
  };

  const dismissOnboarding = () => {
    localStorage.setItem('pb_onboarded', '1');
    setShowOnboarding(false);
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
          style={{ padding: '10px 16px', fontSize: 13, minHeight: 44 }}
          onClick={() => navigate(`/emergency${result?.digipin ? `?dp=${encodeURIComponent(result.digipin)}&t=${encodeURIComponent(transcript)}` : ''}`)}
        >
          🆘 {t.emergency}
        </button>
      </div>

      {/* Onboarding (3 sentences) */}
      {showOnboarding && (
        <div className="card mt-16" style={{ background: '#FFF7ED', borderColor: '#FDBA74' }}>
          <p className="text-sm">
            <strong>1.</strong> Tap the mic and describe nearby landmarks in your language.{' '}
            <strong>2.</strong> Confirm the pin &amp; DIGIPIN read back to you.{' '}
            <strong>3.</strong> Share the link so your driver hears landmark directions in their language.
          </p>
          <button className="btn btn-secondary mt-8" style={{ padding: '6px 12px', fontSize: 12 }} onClick={dismissOnboarding}>
            Got it
          </button>
        </div>
      )}

      {/* Status chips */}
      <div className="mt-16">
        <StatusChips
          config={config}
          sttOk={sttOk}
          ttsVoiceOk={ttsVoiceOk}
          overpassSource={result?.overpass_source}
        />
      </div>

      {/* Language switcher */}
      <div className="mt-16">
        <p className="text-sm text-muted" style={{ marginBottom: 8 }}>{t.langLabel}:</p>
        <LangSwitcher />
      </div>

      {/* Whisper toggle & Memory consent */}
      <div className="mt-16 flex items-center gap-8" style={{ flexWrap: 'wrap' }}>
        <button
          className={`btn btn-secondary${whisperMode ? ' btn-primary' : ''}`}
          style={{ padding: '10px 16px', fontSize: 13, minHeight: 44, ...(whisperMode ? { background: 'var(--brand)', color: '#fff', borderColor: 'var(--brand)' } : {}) }}
          onClick={() => { setWhisperMode(w => !w); setSuggestWhisper(false); }}
        >
          🤫 {t.whisperMode} {whisperMode ? 'ON' : ''}
        </button>
        {whisperMode && (
          <label className="flex items-center gap-8 text-sm" style={{ cursor: 'pointer' }}>
            <input type="checkbox" checked={muteTtsInWhisper} onChange={e => setMuteTtsInWhisper(e.target.checked)} />
            🔇 Silent (vibrate + text only)
          </label>
        )}
        <label className="flex items-center gap-8 text-sm text-muted" style={{ cursor: 'pointer' }}>
          <input type="checkbox" checked={helpImproveMap} onChange={e => setHelpImproveMap(e.target.checked)} />
          Help improve the map
        </label>
        <label className="flex items-center gap-8 text-sm text-muted" style={{ cursor: 'pointer' }}>
          <input type="checkbox" checked={demoMode} onChange={e => setDemoMode(e.target.checked)} />
          📦 Demo fixture mode
        </label>
      </div>

      {whisperMode && (
        <p className="text-sm text-muted mt-8">
          📢 {t.holdCloser} · Note: browser speech recognition is weaker on whispers; you can edit the text below.
        </p>
      )}
      {suggestWhisper && !whisperMode && (
        <div className="card mt-8" style={{ background: '#FEF9C3', padding: '10px 14px' }}>
          <p className="text-sm">
            Low mic volume detected.{' '}
            <button style={{ color: 'var(--brand)', fontWeight: 700, textDecoration: 'underline' }} onClick={() => { setWhisperMode(true); setSuggestWhisper(false); }}>
              Turn on Whisper mode?
            </button>
          </p>
        </div>
      )}

      {/* Mic button */}
      <div className="flex flex-col items-center gap-12 mt-16">
        <button
          className={`mic-btn${flow === 'LISTENING' ? ' listening' : ''}`}
          onClick={() => {
            if (flow === 'LISTENING') {
              stopListening();
              setFlow('IDLE');
            } else {
              startListening(flow === 'CORRECTING' ? 'address' : 'address');
            }
          }}
          aria-label={flow === 'LISTENING' ? t.listening : t.tapMicToStart}
        >
          {flow === 'LISTENING' ? '⏹' : '🎤'}
        </button>

        {flow === 'LISTENING' && (
          <div style={{ width: '220px' }} className="flex flex-col items-center gap-8">
            <p className="text-sm" style={{ color: 'var(--red)', fontWeight: 600 }}>{t.listening}</p>
            <LevelMeter level={level} />
          </div>
        )}
        {flow === 'RESOLVING' && (
          <div className="flex items-center gap-8">
            <div className="spinner" />
            <p className="text-sm text-muted">{t.processing}</p>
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
          placeholder="Hari Sweets ke saamne hoon, neele mandir ke peeche..."
          rows={3}
        />
        <div className="flex gap-8 mt-8">
          <button
            className="btn btn-primary"
            style={{ flex: 1, minHeight: 48 }}
            onClick={handleTypeSubmit}
            disabled={!transcript.trim()}
          >
            🔍 Locate Pin
          </button>
          {!gps && (
            <button
              className="btn btn-secondary"
              style={{ minHeight: 48 }}
              onClick={() => setManualTap(m => !m)}
            >
              🗺 Tap Map
            </button>
          )}
        </div>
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

      {/* Tap-on-map fallback when no GPS */}
      {manualTap && (
        <div className="mt-16">
          <p className="text-sm text-muted" style={{ marginBottom: 6 }}>No GPS fix — tap the map near your neighbourhood:</p>
          <MapView
            pin={{ lat: gps?.lat || 19.0760, lng: gps?.lng || 72.8777, radius_m: 100 }}
            constraints={[]}
            candidates={[]}
            onMapClick={handleMapTap}
          />
        </div>
      )}

      {/* Error */}
      {error && (
        <div className="card mt-16" style={{ borderColor: 'var(--red)', background: '#FEF2F2' }}>
          <p style={{ color: 'var(--red)' }}>⚠️ {error}</p>
          {!gps && (
            <button className="btn btn-secondary mt-8" onClick={() => setManualTap(true)}>
              🗺 Tap area on map
            </button>
          )}
        </div>
      )}

      {/* Disambiguation question */}
      {flow === 'DISAMBIGUATING' && result?.question && (
        <div className="card mt-16" style={{ borderColor: 'var(--amber)', background: '#FFFBEB' }}>
          <h3>🤔 {result.question.text}</h3>
          <div className="flex flex-col gap-8 mt-8">
            {result.question.options.map((opt, idx) => (
              <button
                key={idx}
                className="btn btn-secondary w-full"
                style={{ justifyContent: 'flex-start', minHeight: 48 }}
                onClick={() => pickCandidatePin({ name: opt.label, lat: opt.lat, lng: opt.lng, score: 0.85, source: 'disambiguated' })}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Correction mode ("nahi" -> top 3 candidates) */}
      {flow === 'CORRECTING' && result?.candidates && (
        <div className="card mt-16" style={{ borderColor: 'var(--amber)', background: '#FFFBEB' }}>
          <h3>Kaunsi jagah sahi hai? (Speak "ek/do/teen" or tap)</h3>
          <div className="flex flex-col gap-8 mt-8">
            {result.candidates.slice(0, 3).map((cand, idx) => (
              <button
                key={idx}
                className="btn btn-secondary w-full"
                style={{ justifyContent: 'flex-start', minHeight: 48 }}
                onClick={() => pickCandidatePin(cand)}
              >
                {idx + 1}. {cand.name} ({Math.round(cand.score * 100)}%)
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Result */}
      {result && result.pin && (flow === 'READBACK' || flow === 'CONFIRMED' || flow === 'SHARE_OFFER' || flow === 'DONE') && (
        <div className="mt-16 flex flex-col gap-12">
          <MapView
            pin={result.pin}
            constraints={result.constraints}
            candidates={result.candidates}
            onMapClick={handleMapTap}
          />

          {/* Readback (large text + dual Devanagari/Roman for hi) */}
          <div className="card">
            {!ttsVoiceOk && <p className="text-sm" style={{ color: '#854D0E', marginBottom: 4 }}>🔇 {t.noTTS}</p>}
            <p style={{ fontSize: 20, fontWeight: 700 }}>📢 {result.readback?.text}</p>
            {result.readback?.roman && (
              <p className="text-sm text-muted" style={{ marginTop: 4 }}>{result.readback.roman}</p>
            )}
            <div className="flex gap-8 mt-8" style={{ flexWrap: 'wrap' }}>
              <ConfidenceChip confidence={result.confidence} />
              {result.overpass_source === 'fixture' && (
                <span className="chip demo">📦 Offline demo data</span>
              )}
            </div>
          </div>

          {/* DIGIPIN */}
          <div className="card">
            <p className="text-sm text-muted">{t.digipin}</p>
            <div className="flex items-center gap-12 mt-8" style={{ flexWrap: 'wrap' }}>
              <span className="digipin-code">{result.digipin}</span>
              <button className="btn btn-secondary" style={{ padding: '10px 16px', fontSize: 13, minHeight: 44 }} onClick={handleCopyDigipin}>
                {copiedDigipin ? t.copied : t.copy}
              </button>
            </div>
          </div>

          {/* Confirm / Wrong */}
          {flow === 'READBACK' && (
            <div className="flex gap-12">
              <button className="btn btn-primary" style={{ flex: 1, minHeight: 52 }} onClick={() => handleConfirm()}>
                ✅ {t.confirm}
              </button>
              <button
                className="btn btn-secondary"
                style={{ flex: 1, minHeight: 52 }}
                onClick={() => {
                  if (result.candidates.length > 1) {
                    setFlow('CORRECTING');
                    speakOrShow('कौन सा लैंडमार्क गलत है?');
                  } else {
                    setFlow('IDLE');
                    setResult(null);
                    setTranscript('');
                  }
                }}
              >
                ❌ {t.retry}
              </button>
            </div>
          )}

          {/* Share */}
          {(flow === 'SHARE_OFFER' || flow === 'CONFIRMED') && (
            <div className="flex gap-12">
              <button className="btn btn-primary" style={{ flex: 1, minHeight: 52 }} onClick={handleShare}>
                📤 {t.sendWhatsApp}
              </button>
              <button
                className="btn btn-secondary"
                style={{ flex: 1, minHeight: 52 }}
                onClick={() => navigate(`/d/${encodeURIComponent(result.digipin || '')}?l=${lang}&t=${encodeURIComponent(transcript)}`)}
              >
                🚗 {t.driverLink}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Teach mode */}
      {flow === 'TEACH' && result?.pin && (
        <div className="card mt-16">
          <p style={{ fontWeight: 600 }}>{t.teachMode}</p>
          <input
            className="transcript-box mt-8"
            placeholder={t.teachQuestion}
            value={teachName}
            onChange={e => setTeachName(e.target.value)}
            style={{ height: 48 }}
          />
          <div className="flex gap-12 mt-8">
            <button className="btn btn-primary" style={{ flex: 1, minHeight: 48 }} onClick={() => handleTeachSave(teachName)}>
              💾 Save
            </button>
            <button className="btn btn-secondary" style={{ flex: 1, minHeight: 48 }} onClick={() => startListening('teach')}>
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
