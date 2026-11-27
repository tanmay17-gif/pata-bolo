import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Mic, MicOff, Volume2, VolumeX, ChevronDown, Share2,
  Car, AlertCircle, Copy, Check, MapPin, Loader2
} from 'lucide-react';

import { LangContext, ConfigContext } from '../App';
import { type Lang } from '../i18n/translations';
import { STTSession, isSpeechRecognitionSupported, type STTError } from '../voice/stt';
import { speak, isTTSSupported } from '../voice/tts';
import { detectIntent } from '../voice/intents';
import { startWhisperStream, getLevel, vibrate, type WhisperStream } from '../voice/whisper';
import { api, type ResolveResponse, type GPS, type Candidate } from '../api';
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

// ── Loading progress ──────────────────────────────────────────────────────
function LoadingSteps({ flow }: { flow: FlowState }) {
  const steps = [
    { key: 'PARSING',   label: 'Understanding' },
    { key: 'RESOLVING', label: 'Searching landmarks' },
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
              Computed from {result.constraints.length} landmark{result.constraints.length > 1 ? 's' : ''}.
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
  const navigate = useNavigate();

  const [flow, setFlow] = useState<FlowState>('IDLE');
  const [transcript, setTranscript] = useState('');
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
  const [demoMode, setDemoMode] = useState(false);

  const sttRef = useRef<STTSession | null>(null);
  const whisperRef = useRef<WhisperStream | null>(null);
  const levelTimer = useRef<number | null>(null);
  const resultRef = useRef<ResolveResponse | null>(null);
  resultRef.current = result;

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
    const spokenDigipin = res.digipin.replace(/-/g, ' … ');
    speakOrShow(`DIGIPIN ${spokenDigipin}. Driver ko bhejun?`);
    try {
      await api.confirm({
        pin: { lat: res.pin.lat, lng: res.pin.lng },
        digipin: res.digipin,
        aliases: res.parsed.map(p => ({ text: p.text, lang })),
      });
    } catch { /* non-fatal */ }
  }, [lang, firstSuccess, speakOrShow]);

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
    const activeGps = gpsOverride || gps || (demoMode ? { lat: 19.076, lng: 72.8777, acc: 25 } : null);

    setTimeout(() => setFlow('RESOLVING'), 300);

    try {
      const res = await api.resolve({
        transcript: trimmed, lang, gps: activeGps, whisper: whisperMode,
        use_fixture: demoMode ? true : undefined,
      });
      setResult(res);
      setFlow('READBACK');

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
  }, [lang, gps, whisperMode, demoMode, t, navigate, speakOrShow]);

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

    try {
      const ws = await startWhisperStream();
      whisperRef.current = ws;
      levelTimer.current = window.setInterval(() => setLevel(getLevel(ws.analyser)), 80);
      if (whisperMode) vibrate(50);
    } catch { /* getUserMedia denied — still allow STT */ }

    sttRef.current = new STTSession(lang, whisperMode);
    sttRef.current.start({
      onStart: () => setFlow('LISTENING'),
      onResult: res => {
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
        resolveTranscript(text);
      },
      onError: (err: STTError) => {
        stopListening();
        const msgs: Record<STTError, string> = {
          'no-speech': t.noSpeech,
          'audio-capture': t.notAllowed,
          'not-allowed': t.notAllowed,
          'network': t.networkError,
          'unsupported': 'Speech recognition not available — type below.',
          'unknown': 'Could not hear clearly. Try again or type below.',
        };
        setError(msgs[err] || msgs.unknown);
        setFlow(resultRef.current?.pin ? 'READBACK' : 'IDLE');
      },
      onEnd: () => stopListening(),
    });
  }, [lang, whisperMode, stopListening, resolveTranscript, navigate, t, handleConfirm, handleTeachSave, pickCandidatePin, speakOrShow]);

  const handleShare = useCallback(() => {
    const res = resultRef.current;
    if (!res?.pin || !res?.digipin) return;
    const { lat, lng } = res.pin;
    const dp = res.digipin;
    const phraseParam = transcript ? `&t=${encodeURIComponent(transcript)}` : '';
    const driverUrl = `${window.location.origin}/d/${encodeURIComponent(dp)}?l=${lang}${phraseParam}`;
    const text = `${dp}\nhttps://maps.google.com/?q=${lat},${lng}\nDriver link: ${driverUrl}`;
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

  const isLoading = flow === 'PARSING' || flow === 'RESOLVING';
  const showResult = result?.pin && (
    flow === 'READBACK' || flow === 'CONFIRMED' || flow === 'SHARE_OFFER' || flow === 'DONE'
  );

  // Sample phrase list (from config)
  const samplePhrases = t.samplePhrases?.slice(0, 3) || [];

  return (
    <div>
      {/* Map fills top half */}
      <div className="map-top" aria-label="Map showing your location">
        {(gps || result?.pin) ? (
          <MapView
            pin={result?.pin || { lat: gps!.lat, lng: gps!.lng, radius_m: 50 }}
            constraints={result?.constraints || []}
            candidates={result?.candidates || []}
            onMapClick={(lat, lng) => {
              const tappedGps: GPS = { lat, lng, acc: 30 };
              setGps(tappedGps);
              if (transcript.trim()) resolveTranscript(transcript, tappedGps);
            }}
          />
        ) : (
          <div
            style={{
              height: '100%',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'var(--muted)',
              fontSize: 'var(--text-sm)',
              flexDirection: 'column',
              gap: 'var(--sp-2)',
            }}
          >
            <MapPin size={28} color="var(--muted)" />
            <span>Allow location or tap map to set area</span>
          </div>
        )}
      </div>

      {/* Main content area */}
      <div style={{ padding: 'var(--sp-4)' }}>
        {/* Degraded notice */}
        {config.demo && (
          <div className="inline-notice mb-4">
            <AlertCircle aria-hidden="true" />
            Using offline demo data (Mumbai)
          </div>
        )}

        {/* Prompt line + example phrase */}
        <p className="text-sm text-muted" style={{ marginBottom: 'var(--sp-2)' }}>
          {t.tagline}
        </p>
        {samplePhrases[0] && flow === 'IDLE' && !showResult && (
          <div className="overflow-x-auto" style={{ marginBottom: 'var(--sp-4)', paddingBottom: 4 }}>
            <div className="flex gap-2">
              {samplePhrases.map(phrase => (
                <button
                  key={phrase}
                  className="sample-chip"
                  onClick={() => { setTranscript(phrase); resolveTranscript(phrase); }}
                  aria-label={`Try: ${phrase}`}
                >
                  {phrase}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Mic + controls in thumb zone */}
        <div
          className="flex items-center justify-center gap-4 mt-3"
          style={{ marginBottom: 'var(--sp-4)' }}
        >
          {/* Whisper toggle */}
          <button
            className={`whisper-toggle${whisperMode ? ' on' : ''}`}
            onClick={() => setWhisperMode(w => !w)}
            aria-pressed={whisperMode}
            aria-label={whisperMode ? 'Whisper mode on — tap to turn off' : 'Turn on whisper mode'}
          >
            {whisperMode ? <MicOff size={18} aria-hidden="true" /> : <Volume2 size={18} aria-hidden="true" />}
            {whisperMode ? 'Whisper' : 'Normal'}
          </button>

          {/* Mic button — dominant */}
          <button
            className={`mic-btn${flow === 'LISTENING' ? ' listening' : ''}`}
            onClick={() => {
              if (flow === 'LISTENING') { stopListening(); setFlow('IDLE'); }
              else startListening('address');
            }}
            aria-label={flow === 'LISTENING' ? 'Stop listening' : t.tapMicToStart}
            aria-pressed={flow === 'LISTENING'}
            style={{
              // Ring driven by real input level when listening
              boxShadow: flow === 'LISTENING' && level > 0.1
                ? `0 0 0 ${Math.round(level * 20)}px rgba(220,38,38,${level * 0.4})`
                : undefined,
            }}
          >
            {flow === 'LISTENING'
              ? <MicOff size={28} aria-hidden="true" />
              : <Mic size={28} aria-hidden="true" />
            }
          </button>

          {/* Mute TTS toggle (whisper mode) */}
          <button
            className="btn-icon"
            onClick={() => setMuteTts(m => !m)}
            aria-pressed={muteTts}
            aria-label={muteTts ? 'Unmute voice output' : 'Mute voice output'}
            title={muteTts ? 'Voice muted' : 'Voice on'}
          >
            {muteTts
              ? <VolumeX size={20} color="var(--red)" aria-hidden="true" />
              : <Volume2 size={20} aria-hidden="true" />
            }
          </button>
        </div>

        {/* Level meter (listening) */}
        {flow === 'LISTENING' && (
          <div style={{ marginBottom: 'var(--sp-3)' }}>
            <div className="level-meter">
              <div className="level-meter-fill" style={{ width: `${Math.round(level * 100)}%` }} />
            </div>
            <p className="mic-hint mt-2" aria-live="polite" aria-atomic="true">
              {t.listening}
            </p>
          </div>
        )}

        {/* First-use hint */}
        {!firstSuccess && flow === 'IDLE' && !showResult && (
          <p className="mic-hint mb-3">
            Tap the mic and describe a nearby landmark in your language
          </p>
        )}

        {/* Loading steps */}
        {isLoading && <LoadingSteps flow={flow} />}
        {isLoading && (
          <div style={{ padding: 'var(--sp-3)', borderRadius: 'var(--r-md)', background: 'var(--border)' }}>
            <div className="skeleton" style={{ width: '70%', marginBottom: 8 }} />
            <div className="skeleton" style={{ width: '50%' }} />
          </div>
        )}

        {/* Interim transcript */}
        {flow === 'LISTENING' && interimTranscript && (
          <p
            className="text-sm text-muted mt-2"
            aria-live="polite"
            style={{ fontStyle: 'italic' }}
          >
            {interimTranscript}
          </p>
        )}

        {/* Type instead */}
        {flow !== 'LISTENING' && !showResult && !isLoading && (
          <div className="mt-3">
            {!showTypeInput ? (
              <button className="btn-ghost" onClick={() => setShowTypeInput(true)}>
                Type instead
              </button>
            ) : (
              <div>
                <textarea
                  className="transcript-box"
                  value={transcript}
                  onChange={e => setTranscript(e.target.value)}
                  placeholder="Hari Sweets ke saamne hoon, neele mandir ke peeche…"
                  rows={2}
                  aria-label="Type address description"
                />
                {transcript.trim() && (
                  <button
                    className="btn btn-primary w-full mt-2"
                    onClick={() => resolveTranscript(transcript)}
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
                  {opt.label}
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

        {/* Result bottom sheet */}
        {showResult && result && (
          <div className="bottom-sheet mt-3" role="region" aria-label="Location result">

            {/* Readback */}
            <p
              className="font-bold"
              style={{ fontSize: 'var(--text-lg)', lineHeight: 'var(--lh-body)', marginBottom: 'var(--sp-3)' }}
              aria-live="polite"
            >
              {result.readback?.text}
            </p>
            {result.readback?.roman && (
              <p className="text-sm text-muted mb-3">{result.readback.roman}</p>
            )}

            {/* DIGIPIN */}
            <div className="flex items-center justify-between gap-3 mb-4">
              <span className="digipin-code" aria-label={`DIGIPIN: ${result.digipin}`}>
                {result.digipin}
              </span>
              <button
                className="btn btn-secondary"
                onClick={handleCopyDigipin}
                aria-label={copiedDigipin ? 'Copied!' : 'Copy DIGIPIN'}
                style={{ minWidth: 72 }}
              >
                {copiedDigipin
                  ? <><Check size={16} aria-hidden="true" /> Copied</>
                  : <><Copy size={16} aria-hidden="true" /> Copy</>
                }
              </button>
            </div>

            {/* Confidence */}
            <ConfidenceBar confidence={result.confidence} />

            {/* Why this pin */}
            <div className="mt-3">
              <WhyThisPin result={result} />
            </div>

            {/* Privacy note */}
            <p className="text-xs text-muted mt-3" style={{ lineHeight: 1.5 }}>
              Anyone with this link can see this location.
            </p>

            {/* Action buttons */}
            <div className="flex flex-col gap-2 mt-4">
              {flow === 'READBACK' && (
                <>
                  <button
                    className="btn btn-primary w-full"
                    onClick={() => handleConfirm()}
                    aria-label="Confirm this location"
                  >
                    <Check size={18} aria-hidden="true" />
                    {t.confirm}
                  </button>
                  <button
                    className="btn btn-secondary w-full"
                    onClick={() => {
                      if (result.candidates.length > 1) {
                        setFlow('CORRECTING');
                        speakOrShow('Kaun sa landmark galat hai?');
                      } else { setFlow('IDLE'); setResult(null); setTranscript(''); }
                    }}
                  >
                    {t.retry}
                  </button>
                </>
              )}

              {(flow === 'SHARE_OFFER' || flow === 'CONFIRMED') && (
                <>
                  <button
                    className="btn btn-primary w-full"
                    onClick={handleShare}
                    aria-label="Share location with driver"
                  >
                    <Share2 size={18} aria-hidden="true" />
                    {t.sendWhatsApp}
                  </button>
                  <button
                    className="btn btn-secondary w-full"
                    onClick={() => navigate(`/d/${encodeURIComponent(result.digipin || '')}?l=${lang}&t=${encodeURIComponent(transcript)}`)}
                  >
                    <Car size={18} aria-hidden="true" />
                    {t.driverLink}
                  </button>
                </>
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
                onClick={e => handleTeachSave((e.currentTarget.previousElementSibling as HTMLInputElement)?.value || '')}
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
