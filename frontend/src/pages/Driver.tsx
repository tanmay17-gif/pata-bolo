import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useParams, useSearchParams, useNavigate } from 'react-router-dom';
import {
  Car, Volume2, RotateCcw, Mic, Check, MapPin, Navigation,
  AlertCircle, VolumeX, Clock, ArrowLeft
} from 'lucide-react';

import { LangContext, SettingsContext } from '../App';
import { LANG_NAMES, type Lang } from '../i18n/translations';
import { speak, cancelTTS, isTTSSupported, hasVoice } from '../voice/tts';
import { STTSession } from '../voice/stt';
import { detectIntent } from '../voice/intents';
import { api, type GuideStep } from '../api';
import MapView from '../map';

interface DriverGPS {
  lat: number;
  lng: number;
  acc: number;
}

/** On the driver's own page a new instruction replaces the old one instead of queueing. */
function sayNow(text: string, lang: Lang, onEnd?: () => void, rate?: number): void {
  cancelTTS();
  void speak(text, lang, onEnd, rate);
}

function haversineMeters(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const R = 6371000;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLng = ((lng2 - lng1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) * Math.cos((lat2 * Math.PI) / 180) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

export default function DriverPage() {
  const { digipin } = useParams<{ digipin?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { lang: ctxLang, t } = useContext(LangContext);
  const { privateSpeech } = useContext(SettingsContext);

  const initialLang = (searchParams.get('l') as Lang) || ctxLang;
  const customerPhrase = searchParams.get('t') || '';
  const expParam = searchParams.get('exp');
  const sigParam = searchParams.get('sig');

  const [driverLang, setDriverLang] = useState<Lang>(
    ['hi', 'en', 'mr', 'ta'].includes(initialLang) ? initialLang : 'hi'
  );
  const [toParam] = useState(searchParams.get('to') || '');
  const [pin, setPin] = useState<{ lat: number; lng: number } | null>(null);
  const [linkExpired, setLinkExpired] = useState(false);
  const [driverGps, setDriverGps] = useState<DriverGPS | null>(null);
  const [steps, setSteps] = useState<GuideStep[]>([]);
  const [routeCoords, setRouteCoords] = useState<Array<[number, number]>>([]);
  const [totalDist, setTotalDist] = useState<number>(0);
  const [currentStep, setCurrentStep] = useState(0);
  const [displayText, setDisplayText] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [started, setStarted] = useState(false);
  const [arrived, setArrived] = useState(false);
  const [simMode, setSimMode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ttsVoiceOk, setTtsVoiceOk] = useState(() => isTTSSupported() && hasVoice(driverLang));

  const watchRef = useRef<number | null>(null);

  useEffect(() => {
    setTtsVoiceOk(isTTSSupported() && hasVoice(driverLang));
  }, [driverLang]);

  // Verify signed link if exp/sig present, then decode DIGIPIN
  useEffect(() => {
    if (digipin) {
      const verifyPromise = (expParam || sigParam)
        ? api.verifyLink(digipin, initialLang, expParam, sigParam)
        : Promise.resolve({ valid: true, signed: false });

      verifyPromise
        .then(v => {
          if (!v.valid) {
            setLinkExpired(true);
            return;
          }
          return api.decode(digipin).then(r => setPin(r));
        })
        .catch(() => setError('Invalid DIGIPIN'));
    } else if (toParam) {
      const [lat, lng] = toParam.split(',').map(Number);
      if (!isNaN(lat) && !isNaN(lng)) setPin({ lat, lng });
    }
  }, [digipin, toParam, expParam, sigParam, initialLang]);

  useEffect(() => {
    if (simMode || !navigator.geolocation) return;
    watchRef.current = navigator.geolocation.watchPosition(
      pos => setDriverGps({ lat: pos.coords.latitude, lng: pos.coords.longitude, acc: pos.coords.accuracy }),
      () => {},
      { enableHighAccuracy: true }
    );
    return () => {
      if (watchRef.current != null) navigator.geolocation.clearWatch(watchRef.current);
    };
  }, [simMode]);

  useEffect(() => {
    if (!driverGps || !pin || !started || arrived) return;
    const distToPin = haversineMeters(driverGps.lat, driverGps.lng, pin.lat, pin.lng);
    if (distToPin < 25) {
      setArrived(true);
      const arrivedText = steps[steps.length - 1]?.text || t.arrived;
      setDisplayText(arrivedText);
      sayNow(arrivedText, driverLang);
      return;
    }

    if (steps[currentStep]) {
      const stepDist = haversineMeters(driverGps.lat, driverGps.lng, steps[currentStep].lat, steps[currentStep].lng);
      if (stepDist < 25 && currentStep < steps.length - 1) {
        setCurrentStep(s => s + 1);
      }
    }
  }, [driverGps, pin, steps, currentStep, started, arrived, t, driverLang]);

  useEffect(() => {
    if (!started || !steps[currentStep]) return;
    const text = steps[currentStep].text;
    setDisplayText(text);
    sayNow(text, driverLang);
  }, [currentStep, started, driverLang, steps]);

  const handleToggleSimulate = () => {
    const next = !simMode;
    setSimMode(next);
    if (next && pin && !driverGps) {
      setDriverGps({ lat: pin.lat - 0.003, lng: pin.lng - 0.003, acc: 10 });
    }
  };

  const handleStart = useCallback(async () => {
    if (!pin) { setError('No destination pin.'); return; }
    const startPos = driverGps || { lat: pin.lat - 0.003, lng: pin.lng - 0.003, acc: 15 };
    if (!driverGps) setDriverGps(startPos);

    setLoading(true);
    setError(null);
    try {
      const from = `${startPos.lat},${startPos.lng}`;
      const to = `${pin.lat},${pin.lng}`;
      const guide = await api.guide(from, to, driverLang, customerPhrase);
      setSteps(guide.steps);
      setTotalDist(guide.distance_m);
      setRouteCoords(guide.route_coords || []);
      setCurrentStep(0);
      setStarted(true);
      setArrived(false);
    } catch {
      const dist = Math.round(haversineMeters(startPos.lat, startPos.lng, pin.lat, pin.lng));
      setSteps([{ text: `${dist} m — straight to destination`, lat: pin.lat, lng: pin.lng, landmark: null, distance_m: dist }]);
      setTotalDist(dist);
      setRouteCoords([[startPos.lat, startPos.lng], [pin.lat, pin.lng]]);
      setCurrentStep(0);
      setStarted(true);
    }
    setLoading(false);
  }, [pin, driverGps, driverLang, customerPhrase]);

  const handleRepeat = useCallback(() => {
    const text = displayText || steps[currentStep]?.text;
    if (text) sayNow(text, driverLang, undefined, 0.8);
  }, [displayText, steps, currentStep, driverLang]);

  const handleRephrase = useCallback(() => {
    const step = steps[currentStep];
    if (!step) return;
    const alt = step.alt_text && step.alt_text !== displayText ? step.alt_text : step.text;
    setDisplayText(alt);
    sayNow(alt, driverLang, undefined, 0.78);
  }, [steps, currentStep, displayText, driverLang]);

  const handleArrived = useCallback(async () => {
    setArrived(true);
    sayNow(t.arrived, driverLang);
    if (pin && digipin) {
      const aliases = customerPhrase ? [{ text: customerPhrase, lang: driverLang }] : [];
      await api.arrived({ digipin, lat: pin.lat, lng: pin.lng, aliases }).catch(() => {});
    }
  }, [pin, digipin, customerPhrase, driverLang, t]);

  const handleSimNextStep = () => {
    if (!steps.length) return;
    const nextIdx = Math.min(currentStep + 1, steps.length - 1);
    const nextStep = steps[nextIdx];
    setDriverGps({ lat: nextStep.lat, lng: nextStep.lng, acc: 10 });
    setCurrentStep(nextIdx);
  };

  const handleVoiceCommand = useCallback(() => {
    const stt = new STTSession(driverLang, false, { privateOnly: privateSpeech });
    stt.start({
      onStart: () => {},
      onResult: (res) => {
        if (!res.final) return;
        const intent = detectIntent(res.transcript);
        if (intent === 'driverRepeat') handleRephrase();
        else if (intent === 'repeat') handleRepeat();
        else if (intent === 'distance') {
          if (pin && driverGps) {
            const d = Math.round(haversineMeters(driverGps.lat, driverGps.lng, pin.lat, pin.lng));
            sayNow(`${d} meter`, driverLang);
          }
        } else if (intent === 'pause') {
          cancelTTS();
        }
      },
      onError: () => {},
      onEnd: () => {},
    });
  }, [driverLang, privateSpeech, handleRepeat, handleRephrase, pin, driverGps]);

  const remainingDist = pin && driverGps
    ? Math.round(haversineMeters(driverGps.lat, driverGps.lng, pin.lat, pin.lng))
    : totalDist;

  if (linkExpired) {
    return (
      <div className="p-4 flex flex-col gap-4 items-center text-center mt-6">
        <Clock size={40} color="var(--amber)" strokeWidth={1.75} aria-hidden="true" />
        <h1>This driver link has expired</h1>
        <p className="text-sm text-muted">
          Driver links expire automatically after 6 hours for privacy. Ask the sender for a fresh link.
        </p>
        <button className="btn btn-primary" onClick={() => navigate('/')}>
          <ArrowLeft size={18} aria-hidden="true" />
          Go to home
        </button>
      </div>
    );
  }

  return (
    <div>
      {/* Top map */}
      {pin && (
        <div className="map-top" aria-label="Route map">
          <MapView
            variant="hero"
            pin={{ lat: pin.lat, lng: pin.lng, radius_m: 20 }}
            constraints={[]}
            candidates={[]}
            driverPos={driverGps || undefined}
            onDriverDrag={simMode ? (lat, lng) => setDriverGps({ lat, lng, acc: 10 }) : undefined}
            routeCoords={routeCoords}
          />
        </div>
      )}

      <div className="p-4 flex flex-col gap-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Car size={20} color="var(--accent)" strokeWidth={1.75} aria-hidden="true" />
            <h2>{t.driverLink}</h2>
          </div>
          {digipin && <span className="font-mono font-bold text-sm">{digipin}</span>}
        </div>

        {/* Language selector */}
        <div className="lang-seg" role="group" aria-label="Driver language">
          {(Object.keys(LANG_NAMES) as Lang[]).map(l => (
            <button
              key={l}
              className={driverLang === l ? 'active' : ''}
              style={{ flex: 1, minHeight: 40 }}
              onClick={() => setDriverLang(l)}
              aria-pressed={driverLang === l}
            >
              {LANG_NAMES[l]}
            </button>
          ))}
        </div>

        {/* Customer phrase */}
        {customerPhrase && (
          <div className="card">
            <p className="text-xs text-muted">Customer landmark description</p>
            <p className="font-semibold mt-1">{customerPhrase}</p>
          </div>
        )}

        {/* No pin fallback */}
        {!pin && !error && (
          <div className="card text-center">
            <MapPin size={24} color="var(--muted)" style={{ margin: '0 auto 8px' }} aria-hidden="true" />
            <p className="text-sm text-muted">
              Open a shared link from the Speak tab to start landmark-guided navigation.
            </p>
          </div>
        )}

        {error && (
          <div className="inline-notice" role="alert">
            <AlertCircle aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {/* Simulate driver controls */}
        {pin && (
          <div className="flex gap-2">
            <button
              className={`btn ${simMode ? 'btn-primary' : 'btn-secondary'} flex-1`}
              onClick={handleToggleSimulate}
            >
              <Navigation size={18} aria-hidden="true" />
              {simMode ? 'Simulate: ON (drag marker)' : 'Simulate driver'}
            </button>
            {simMode && started && !arrived && (
              <button className="btn btn-secondary" onClick={handleSimNextStep}>
                Next step
              </button>
            )}
          </div>
        )}

        {/* Start button */}
        {!started && pin && (
          <div>
            {!driverGps && !simMode && (
              <p className="text-xs text-muted mb-2">
                Waiting for GPS, or enable Simulate driver above.
              </p>
            )}
            <button
              className="btn btn-primary w-full"
              onClick={handleStart}
              disabled={loading}
            >
              {loading ? 'Loading route...' : 'Start landmark guidance'}
            </button>
          </div>
        )}

        {/* Active instruction (36 px display) */}
        {started && !arrived && steps[currentStep] && (
          <div className="flex flex-col gap-3">
            {!ttsVoiceOk && (
              <div className="inline-notice">
                <VolumeX aria-hidden="true" />
                <span>{t.noTTS}</span>
              </div>
            )}

            <div className="card" aria-live="polite">
              <p
                style={{
                  fontSize: 'clamp(28px, 8vw, 38px)',
                  fontWeight: 700,
                  lineHeight: 1.35,
                  textWrap: 'balance',
                }}
              >
                {displayText || steps[currentStep].text}
              </p>
              <p className="text-sm text-muted mt-3 font-mono">
                Step {currentStep + 1} / {steps.length} · ~{remainingDist} m
              </p>
            </div>

            {/* Large Phir se bolo + Repeat + Voice command */}
            <button className="btn btn-primary w-full" onClick={handleRephrase}>
              <RotateCcw size={18} aria-hidden="true" />
              Phir se bolo (other landmark)
            </button>

            <div className="flex gap-2">
              <button className="btn btn-secondary flex-1" onClick={handleRepeat}>
                <Volume2 size={18} aria-hidden="true" />
                Repeat
              </button>
              <button
                className="btn btn-secondary"
                onClick={handleVoiceCommand}
                aria-label="Voice command"
                style={{ minWidth: 56 }}
              >
                <Mic size={18} aria-hidden="true" />
              </button>
            </div>

            <button className="btn btn-secondary w-full" onClick={handleArrived}>
              <Check size={18} aria-hidden="true" />
              {t.arrived}
            </button>
          </div>
        )}

        {/* Arrived */}
        {arrived && (
          <div className="card text-center">
            <Check size={32} color="var(--green)" style={{ margin: '0 auto 8px' }} aria-hidden="true" />
            <h2 style={{ color: 'var(--green)' }}>{t.arrived}</h2>
            {customerPhrase && <p className="text-sm text-muted mt-2">{customerPhrase}</p>}
          </div>
        )}
      </div>
    </div>
  );
}
