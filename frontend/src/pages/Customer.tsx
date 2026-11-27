import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Mic, MicOff, Volume2, VolumeX, ChevronDown, Share2,
  Car, AlertCircle, Copy, Check, MapPin
} from 'lucide-react';

import { LangContext, ConfigContext, SettingsContext } from '../App';
import { STTSession, type STTError } from '../voice/stt';
import { speak } from '../voice/tts';
import { detectIntent } from '../voice/intents';
import { startWhisperStream, getLevel, vibrate, type WhisperStream } from '../voice/whisper';
import { api, type ResolveResponse, type GPS, type Candidate } from '../api';
import MapView, { type MapPoint } from '../map';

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

// Default anchor (Mumbai fixture) when GPS has not locked yet so map is visible on load
const DEFAULT_CENTER: GPS = { lat: 19.0760, lng: 72.8777, acc: 100 };
const FAINT_NEARBY_LANDMARKS: MapPoint[] = [
  { lat: 19.0764, lng: 72.8775, label: 'Hari Sweets' },
  { lat: 19.0767, lng: 72.8781, label: 'Neela Mandir' },
  { lat: 19.0757, lng: 72.8784, label: 'Axis Bank ATM' },
  { lat: 19.0754, lng: 72.8771, label: 'Sai Hospital' },
];

// ── Loading progress (3 steps + skeleton) ────────────────────────────────
function LoadingSteps({ flow }: { flow: FlowState }) {
  const steps = [
    { key: 'PARSING',   label: 'Understanding' },
    { key: 'RESOLVING', label: 'Searching landmarks nearby' },
    { key: 'READBACK',  label: 'Placing pin' },
  ];
  const activeIdx = steps.findIndex(s => s.key === flow);

  return (
    <div className="progress-steps" role="status" aria-live="polite">
      {steps.map((step, idx) => {
        const done   = activeIdx > idx;
        const active = activeIdx === idx;
        return (
          <React.Fragment key={step.key}>
            <div className={`progress-step${done ? ' done' : active ? ' active' : ''}`}>
              <div className="progress-step-dot" />
              <span>{step.label}</span>
            </div>
            {idx < steps.length - 1 && <div className="progress-divider" />}
          </React.Fragment>
        );
      })}
    </div>
  );
}

// ── Confidence bar ────────────────────────────────────────────────────────
function ConfidenceBar({ confidence }: { confidence: number }) {
  const cls = confidence >= 0.8 ? 'conf-high' : confidence >= 0.6 ? 'conf-medium' : 'conf-low';
  const label = confidence >= 0.8 ? 'High confidence' : confidence >= 0.6 ? 'Medium confidence' : 'Low confidence';
  return (
    <div className={cls} aria-label={`${label}: ${Math.round(confidence * 100)}%`}>
      <div className="conf-bar">
        <div className="conf-bar-fill" style={{ width: `${Math.round(confidence * 100)}%` }} />
      </div>
      <span className="text-xs text-muted mt-1" style={{ display: 'block' }}>
        {label} ({Math.round(confidence * 100)}%)
      </span>
    </div>
  );
}

// ── Collapsible "Why this pin" ────────────────────────────────────────────
function WhyThisPin({ result }: { result: ResolveResponse }) {
  const [open, setOpen] = useState(false);

  return (
    <div>
      <button
        className={`collapsible-btn${open ? ' open' : ''}`}
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
      >
        <ChevronDown aria-hidden="true" />
        Why this pin?
      </button>
      {open && (
        <div className="collapsible-body">
          {result.parsed.map((p, i) => (
            <div key={i}>
              <strong>{p.text}</strong> — {p.relation.replace(/_/g, ' ')}
              {p.category && ` (${p.category})`}
            </div>
          ))}
          {result.constraints.length > 0 && (
            <div className="mt-2">
              Estimated from {result.constraints.length} landmark{result.constraints.length > 1 ? 's' : ''} (+/-{result.pin?.radius_m || 20} m).
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────
export default function CustomerPage() {
  const { lang, t } = useContext(LangContext);
  const config = useContext(ConfigContext);
  const {
    helpImproveMap,
    demoData,
    privateSpeech,
    setLastSttMs,
    modelStates,
  } = useContext(SettingsContext);
  const navigate = useNavigate();

  const [flow, setFlow] = useState<FlowState>('IDLE');
  const [transcript, setTranscript] = useState('');
  const [textEdited, setTextEdited] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResolveResponse | null>(null);
  const [gps, setGps] = useState<GPS | null>(null);
  const [whisperMode, setWhisperMode] = useState(false);
  const [muteTts, setMuteTts] = useState(false);
  const [level, setLevel] = useState(0);
  const [copiedDigipin, setCopiedDigipin] = useState(false);
  const [showTypeInput, setShowTypeInput] = useState(false);
  const [firstSuccess, setFirstSuccess] = useState(
    () => !!localStorage.getItem('pb_first_success')
  );

  const sttRef = useRef<STTSession | null>(null);
  const whisperRef = useRef<WhisperStream | null>(null);
  const levelTimer = useRef<number | null>(null);
  const resultRef = useRef<ResolveResponse | null>(null);
  resultRef.current = result;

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
    if (whisperRef.current) { whisperRef.current.stop(); whisperRef.current = null; }
    if (levelTimer.current) { clearInterval(levelTimer.current); levelTimer.current = null; }
    setLevel(0);
  }, []);

  const speakOrShow = useCallback(async (text: string, onEnd?: () => void) => {
    if (whisperMode) vibrate([60, 40, 60]);
    if (whisperMode && muteTts) { onEnd?.(); return; }
    await speak(text, lang, onEnd);
  }, [whisperMode, muteTts, lang]);

  const handleConfirm = useCallback(async (overrideResult?: ResolveResponse) => {
    const res = overrideResult || resultRef.current;
    if (!res?.pin || !res?.digipin) return;
    setFlow('SHARE_OFFER');
    vibrate(100);
    if (!firstSuccess) {
      localStorage.setItem('pb_first_success', '1');
      setFirstSuccess(true);
    }
    const spokenDigipin = res.digipin.replace(/-/g, ' ... ');
    speakOrShow(`DIGIPIN ${spokenDigipin}. Driver ko bhejun?`);
    if (helpImproveMap) {
      try {
        await api.confirm({
          pin: { lat: res.pin.lat, lng: res.pin.lng },
          digipin: res.digipin,
          aliases: res.parsed.map(p => ({ text: p.text, lang })),
        });
      } catch { /* non-fatal */ }
    }
  }, [lang, helpImproveMap, firstSuccess, speakOrShow]);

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
      speakOrShow('Jagah save ho gayi.');
    } catch {
      setError('Could not save place. Try again.');
    }
  }, [lang, speakOrShow]);

  const resolveTranscript = useCallback(async (text: string, gpsOverride?: GPS) => {
    const trimmed = text.trim();
    if (!trimmed) { setError(t.noSpeech); setFlow('IDLE'); return; }
    if (detectIntent(trimmed) === 'emergency') {
      navigate(`/emergency?t=${encodeURIComponent(trimmed)}`); return;
    }

    setFlow('PARSING');
    setError(null);
    const activeGps = gpsOverride || gps || (demoData ? { lat: 19.076, lng: 72.8777, acc: 25 } : null);

    setTimeout(() => setFlow('RESOLVING'), 250);

    try {
      const res = await api.resolve({
        transcript: trimmed,
        lang,
        gps: activeGps,
        whisper: whisperMode,
        use_fixture: demoData ? true : undefined,
      });
      setResult(res);
      setFlow('READBACK');

      if (!firstSuccess && res.pin) {
        localStorage.setItem('pb_first_success', '1');
        setFirstSuccess(true);
      }

      if (res.status === 'teach') { setFlow('TEACH'); speakOrShow(t.teachMode); return; }
      if (res.status === 'ambiguous' && res.question) {
        setFlow('DISAMBIGUATING');
        speakOrShow(res.question.text, () => setTimeout(() => startListening('disambiguate'), 400));
        return;
      }
      if (res.status === 'no_match') {
        setFlow('IDLE');
        setError(res.readback?.text || t.noPinFound);
        speakOrShow(res.readback?.text || t.noPinFound);
        return;
      }

      if (res.readback?.text) {
        speakOrShow(res.readback.text, () => setTimeout(() => startListening('confirm'), 450));
      }
    } catch {
      setError('Could not find pin. Try again.');
      setFlow('IDLE');
    }
  }, [lang, gps, whisperMode, demoData, firstSuccess, t, navigate, speakOrShow]);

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

  const getDriverUrl = useCallback(async (dp: string): Promise<string> => {
    try {
      const signed = await api.signLink(dp, lang, transcript);
      return `${window.location.origin}${signed.path}`;
    } catch {
      const phraseParam = transcript ? `&t=${encodeURIComponent(transcript)}` : '';
      return `${window.location.origin}/d/${encodeURIComponent(dp)}?l=${lang}${phraseParam}`;
    }
  }, [lang, transcript]);

  const handleShare = useCallback(async () => {
    const res = resultRef.current;
    if (!res?.pin || !res?.digipin) return;
    const { lat, lng } = res.pin;
    const dp = res.digipin;
    const driverUrl = await getDriverUrl(dp);
    const text = `${dp}\nhttps://maps.google.com/?q=${lat},${lng}\nDriver: ${driverUrl}`;
    if (navigator.share) {
      navigator.share({ title: 'Pata Bolo Location', text }).catch(() => {
        window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank');
      });
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank');
    }
  }, [getDriverUrl]);

  const handleOpenDriverLink = useCallback(async () => {
    const dp = resultRef.current?.digipin;
    if (!dp) return;
    try {
      const signed = await api.signLink(dp, lang, transcript);
      navigate(signed.path);
    } catch {
      navigate(`/d/${encodeURIComponent(dp)}?l=${lang}&t=${encodeURIComponent(transcript)}`);
    }
  }, [lang, transcript, navigate]);

  const startListening = useCallback(async (mode: 'address' | 'confirm' | 'teach' | 'disambiguate' = 'address') => {
    setError(null);
    setFlow('LISTENING');
    setInterimTranscript('');

    const serverReady = modelStates?.[lang]?.stt?.state === 'ready' || config.stt === 'server';

    // When using browser STT, start whisperStream separately for the live level ring
    if (!serverReady && !privateSpeech) {
      try {
        const ws = await startWhisperStream();
        whisperRef.current = ws;
        levelTimer.current = window.setInterval(() => setLevel(getLevel(ws.analyser)), 80);
        if (whisperMode) vibrate(50);
      } catch { /* getUserMedia denied */ }
    } else if (whisperMode) {
      vibrate(50);
    }

    sttRef.current = new STTSession(lang, whisperMode, {
      preferServer: serverReady,
      privateOnly: privateSpeech,
    });

    sttRef.current.start({
      onStart: () => setFlow('LISTENING'),
      onLevel: lv => setLevel(lv),
      onResult: res => {
        if (typeof res.ms === 'number') setLastSttMs(res.ms);
        setInterimTranscript(res.transcript);
        if (!res.final) return;
        stopListening();
        const text = res.transcript.trim();
        const intent = detectIntent(text);

        if (intent === 'emergency') { navigate(`/emergency?t=${encodeURIComponent(text)}`); return; }

        if (mode === 'confirm') {
          if (intent === 'yes')         { handleConfirm(); return; }
          if (intent === 'no')          { setFlow('CORRECTING'); speakOrShow('Kaun sa landmark galat hai?'); return; }
          if (intent === 'driverShare') { handleShare(); return; }
          if (intent === 'repeat' && resultRef.current?.readback?.text) {
            speakOrShow(resultRef.current.readback.text); setFlow('READBACK'); return;
          }
        }
        if (mode === 'disambiguate' && resultRef.current?.question) {
          const opts = resultRef.current.question.options;
          if (intent === 1 && opts[0]) { pickCandidatePin({ name: opts[0].label, lat: opts[0].lat, lng: opts[0].lng, score: 0.85, source: 'user_pick' }); return; }
          if (intent === 2 && opts[1]) { pickCandidatePin({ name: opts[1].label, lat: opts[1].lat, lng: opts[1].lng, score: 0.85, source: 'user_pick' }); return; }
        }
        if (mode === 'teach') { handleTeachSave(text); return; }

        setTranscript(text);
        setTextEdited(false);
        resolveTranscript(text);
      },
      onError: (err: STTError, msg: string) => {
        stopListening();
        const msgs: Record<STTError, string> = {
          'no-speech': t.noSpeech,
          'audio-capture': t.notAllowed,
          'not-allowed': t.notAllowed,
          'network': t.networkError,
          'unsupported': msg || 'Speech recognition not available — type below.',
          'unknown': 'Could not hear clearly. Try again or type below.',
        };
        setError(msgs[err] || msgs.unknown);
        setFlow(resultRef.current?.pin ? 'READBACK' : 'IDLE');
      },
      onEnd: () => stopListening(),
    });
  }, [lang, whisperMode, privateSpeech, config.stt, modelStates, setLastSttMs, stopListening, resolveTranscript, navigate, t, handleConfirm, handleShare, handleTeachSave, pickCandidatePin, speakOrShow]);

  const handleCopyDigipin = useCallback(() => {
    if (!result?.digipin) return;
    navigator.clipboard.writeText(result.digipin).then(() => {
      setCopiedDigipin(true);
      setTimeout(() => setCopiedDigipin(false), 2000);
    });
  }, [result]);

  const isLoading = flow === 'PARSING' || flow === 'RESOLVING';
  const showResult = Boolean(
    result?.pin && (flow === 'READBACK' || flow === 'CONFIRMED' || flow === 'SHARE_OFFER' || flow === 'DONE')
  );

  // Degraded state check (inline notice shown ONLY when degraded)
  const sttModelState = modelStates?.[lang]?.stt?.state;
  const degradedReason = demoData
    ? 'Using offline demo data (Mumbai)'
    : sttModelState === 'downloading'
    ? 'Speech model downloading — using browser speech meanwhile'
    : privateSpeech && sttModelState !== 'ready'
    ? 'On-device speech model unavailable for this language — type instead'
    : null;

  const mapCenterPin = result?.pin
    ? result.pin
    : gps
    ? { lat: gps.lat, lng: gps.lng, radius_m: Math.min(80, Math.round(gps.acc)) }
    : { lat: DEFAULT_CENTER.lat, lng: DEFAULT_CENTER.lng, radius_m: 0 };

  const examplePhrase = t.samplePhrases?.[0] || 'Hari Sweets ke saamne';

  return (
    <div>
      {/* Live map fills top half immediately on load */}
      <div className="map-top" aria-label="Live neighbourhood map">
        <MapView
          variant="hero"
          pin={mapCenterPin}
          constraints={result?.constraints || []}
          candidates={result?.candidates || []}
          faintLandmarks={result?.pin ? undefined : FAINT_NEARBY_LANDMARKS}
          onMapClick={(lat, lng) => {
            const tappedGps: GPS = { lat, lng, acc: 30 };
            setGps(tappedGps);
            if (transcript.trim()) resolveTranscript(transcript, tappedGps);
          }}
        />
      </div>

      {/* Main thumb-zone controls */}
      <div className="p-4">
        {degradedReason && (
          <div className="inline-notice mb-4" role="status">
            <AlertCircle aria-hidden="true" />
            <span>{degradedReason}</span>
          </div>
        )}

        {/* Specific prompt line + single tappable example phrase */}
        {!showResult && (
          <div className="mb-4">
            <p className="text-sm text-muted">{t.tagline}</p>
            {flow === 'IDLE' && (
              <button
                className="sample-chip mt-2"
                onClick={() => {
                  setTranscript(examplePhrase);
                  setTextEdited(false);
                  resolveTranscript(examplePhrase);
                }}
              >
                {examplePhrase}
              </button>
            )}
          </div>
        )}

        {/* Mic dominant in thumb zone + whisper toggle beside it */}
        <div className="flex items-center justify-center gap-4 mt-2 mb-4">
          <button
            className={`whisper-toggle${whisperMode ? ' on' : ''}`}
            onClick={() => setWhisperMode(w => !w)}
            aria-pressed={whisperMode}
            aria-label={whisperMode ? 'Whisper mode on' : 'Turn on whisper mode'}
          >
            {whisperMode ? <MicOff size={18} aria-hidden="true" /> : <Volume2 size={18} aria-hidden="true" />}
            <span>{t.whisperMode}</span>
          </button>

          <button
            className={`mic-btn${flow === 'LISTENING' ? ' listening' : ''}`}
            onClick={() => {
              if (flow === 'LISTENING') { stopListening(); setFlow('IDLE'); }
              else startListening('address');
            }}
            aria-label={flow === 'LISTENING' ? 'Stop listening' : t.tapMicToStart}
            aria-pressed={flow === 'LISTENING'}
            style={{
              boxShadow: flow === 'LISTENING' && level > 0.05
                ? `0 0 0 ${Math.round(4 + level * 18)}px rgba(220,38,38,${0.18 + level * 0.35})`
                : undefined,
            }}
          >
            {flow === 'LISTENING'
              ? <MicOff size={28} aria-hidden="true" />
              : <Mic size={28} aria-hidden="true" />
            }
          </button>

          <button
            className="btn-icon"
            onClick={() => setMuteTts(m => !m)}
            aria-pressed={muteTts}
            aria-label={muteTts ? 'Unmute voice output' : 'Mute voice output'}
          >
            {muteTts
              ? <VolumeX size={20} color="var(--red)" aria-hidden="true" />
              : <Volume2 size={20} aria-hidden="true" />
            }
          </button>
        </div>

        {/* Real input level meter when listening */}
        {flow === 'LISTENING' && (
          <div className="mb-4">
            <div className="level-meter">
              <div className="level-meter-fill" style={{ width: `${Math.round(level * 100)}%` }} />
            </div>
            <p className="mic-hint mt-2" aria-live="polite" aria-atomic="true">
              {interimTranscript || t.listening}
            </p>
          </div>
        )}

        {/* Single hint line under mic until first success */}
        {!firstSuccess && flow === 'IDLE' && !showResult && (
          <p className="mic-hint mb-4">
            Tap the mic and name a nearby shop, temple, or chowk
          </p>
        )}

        {/* 3-step loading progress + skeleton */}
        {isLoading && (
          <div>
            <LoadingSteps flow={flow} />
            <div className="card">
              <div className="skeleton" style={{ width: '70%', marginBottom: 8 }} />
              <div className="skeleton" style={{ width: '45%' }} />
            </div>
          </div>
        )}

        {/* Typing behind "Type instead" text button; "Find my pin" shown ONLY if edited */}
        {flow !== 'LISTENING' && !showResult && !isLoading && (
          <div className="mt-2">
            {!showTypeInput ? (
              <button className="btn-ghost" onClick={() => setShowTypeInput(true)}>
                Type instead
              </button>
            ) : (
              <div>
                <textarea
                  className="transcript-box"
                  value={transcript}
                  onChange={e => {
                    setTranscript(e.target.value);
                    setTextEdited(true);
                  }}
                  placeholder={examplePhrase}
                  rows={2}
                  aria-label="Type address description"
                />
                {textEdited && transcript.trim() && (
                  <button
                    className="btn btn-primary w-full mt-2"
                    onClick={() => {
                      setTextEdited(false);
                      resolveTranscript(transcript);
                    }}
                  >
                    <MapPin size={16} aria-hidden="true" />
                    Find my pin
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {/* Error */}
        {error && (
          <div
            className="card mt-3"
            style={{ borderColor: 'var(--red)', background: 'var(--red-bg)' }}
            role="alert"
          >
            <div className="flex items-center gap-2">
              <AlertCircle size={16} color="var(--red)" aria-hidden="true" />
              <p className="text-sm" style={{ color: 'var(--red)' }}>{error}</p>
            </div>
          </div>
        )}

        {/* Disambiguation */}
        {flow === 'DISAMBIGUATING' && result?.question && (
          <div className="card mt-3">
            <p className="font-semibold mb-3">{result.question.text}</p>
            <div className="candidate-list">
              {result.question.options.map((opt, idx) => (
                <button
                  key={idx}
                  className="candidate-btn"
                  onClick={() => pickCandidatePin({ name: opt.label, lat: opt.lat, lng: opt.lng, score: 0.85, source: 'disambiguated' })}
                >
                  <MapPin size={16} aria-hidden="true" />
                  <span>{opt.label}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Correction */}
        {flow === 'CORRECTING' && result?.candidates && (
          <div className="card mt-3">
            <p className="font-semibold mb-3">Which place is correct?</p>
            <div className="candidate-list">
              {result.candidates.slice(0, 3).map((cand, idx) => (
                <button
                  key={idx}
                  className="candidate-btn"
                  onClick={() => pickCandidatePin(cand)}
                >
                  <MapPin size={16} aria-hidden="true" />
                  <span style={{ flex: 1 }}>{cand.name}</span>
                  <span className="text-xs text-muted">{Math.round(cand.score * 100)}%</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Result: ONE bottom sheet, no nested cards */}
        {showResult && result && (
          <div className="bottom-sheet mt-3" role="region" aria-label="Location result">
            <p
              className="font-bold mb-3"
              style={{ fontSize: 'var(--text-lg)', lineHeight: 'var(--lh-body)' }}
              aria-live="polite"
            >
              {result.readback?.text}
            </p>
            {result.readback?.roman && (
              <p className="text-sm text-muted mb-3">{result.readback.roman}</p>
            )}

            <div className="flex items-center justify-between gap-3 mb-4">
              <span className="digipin-code" aria-label={`DIGIPIN: ${result.digipin}`}>
                {result.digipin}
              </span>
              <button
                className="btn btn-secondary"
                onClick={handleCopyDigipin}
                aria-label={copiedDigipin ? 'Copied' : 'Copy DIGIPIN'}
                style={{ minWidth: 80 }}
              >
                {copiedDigipin
                  ? <><Check size={16} aria-hidden="true" /> Copied</>
                  : <><Copy size={16} aria-hidden="true" /> Copy</>
                }
              </button>
            </div>

            <ConfidenceBar confidence={result.confidence} />

            <div className="mt-3">
              <WhyThisPin result={result} />
            </div>

            <p className="text-xs text-muted mt-3" style={{ lineHeight: 1.5 }}>
              Anyone with this link can see this location.
            </p>

            <div className="flex flex-col gap-2 mt-4">
              <button
                className="btn btn-primary w-full"
                onClick={handleShare}
                aria-label="Share with driver"
              >
                <Share2 size={18} aria-hidden="true" />
                Share with driver
              </button>

              {flow === 'READBACK' ? (
                <button
                  className="btn btn-secondary w-full"
                  onClick={() => {
                    if (result.candidates.length > 1) {
                      setFlow('CORRECTING');
                      speakOrShow('Kaun sa landmark galat hai?');
                    } else {
                      setFlow('IDLE');
                      setResult(null);
                      setTranscript('');
                    }
                  }}
                >
                  Not right?
                </button>
              ) : (
                <button className="btn btn-secondary w-full" onClick={handleOpenDriverLink}>
                  <Car size={18} aria-hidden="true" />
                  {t.driverLink}
                </button>
              )}
            </div>
          </div>
        )}

        {/* Teach mode */}
        {flow === 'TEACH' && result?.pin && (
          <div className="card mt-3">
            <p className="font-semibold mb-3">{t.teachMode}</p>
            <input
              className="transcript-box"
              placeholder={t.teachQuestion}
              style={{ height: 48 }}
              onKeyDown={e => e.key === 'Enter' && handleTeachSave((e.target as HTMLInputElement).value)}
              aria-label="Place name"
            />
            <div className="flex gap-2 mt-3">
              <button
                className="btn btn-primary"
                style={{ flex: 1 }}
                onClick={e => {
                  const input = e.currentTarget.parentElement?.previousElementSibling as HTMLInputElement | null;
                  handleTeachSave(input?.value || '');
                }}
              >
                Save
              </button>
              <button
                className="btn btn-secondary"
                style={{ flex: 1 }}
                onClick={() => startListening('teach')}
              >
                <Mic size={16} aria-hidden="true" />
                Speak
              </button>
            </div>
          </div>
        )}

        <p className="text-xs text-muted text-center mt-5" style={{ paddingBottom: 'var(--sp-4)' }}>
          {t.footer}
        </p>
      </div>
    </div>
  );
}
