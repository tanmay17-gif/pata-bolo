import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';

import { LangContext } from '../App';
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
  const { lang: ctxLang, t } = useContext(LangContext);

  const initialLang = (searchParams.get('l') as Lang) || ctxLang;
  const customerPhrase = searchParams.get('t') || '';
  const [driverLang, setDriverLang] = useState<Lang>(
    ['hi', 'en', 'mr', 'ta'].includes(initialLang) ? initialLang : 'hi'
  );
  const [toParam] = useState(searchParams.get('to') || '');
  const [pin, setPin] = useState<{ lat: number; lng: number } | null>(null);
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

  // Decode DIGIPIN or read `to` param
  useEffect(() => {
    if (digipin) {
      api.decode(digipin).then(r => setPin(r)).catch(() => setError('Invalid DIGIPIN'));
    } else if (toParam) {
      const [lat, lng] = toParam.split(',').map(Number);
      if (!isNaN(lat) && !isNaN(lng)) setPin({ lat, lng });
    }
  }, [digipin, toParam]);

  // Live GPS watcher (disabled while simulating driver)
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

  // Advance step when within 25 m of maneuver or arrived within 25 m of destination
  useEffect(() => {
    if (!driverGps || !pin || !started || arrived) return;
    const distToPin = haversineMeters(driverGps.lat, driverGps.lng, pin.lat, pin.lng);
    if (distToPin < 25) {
      setArrived(true);
      const arrivedText = steps[steps.length - 1]?.text || t.arrived;
      setDisplayText(arrivedText);
      speak(arrivedText, driverLang);
      return;
    }

    if (steps[currentStep]) {
      const stepDist = haversineMeters(driverGps.lat, driverGps.lng, steps[currentStep].lat, steps[currentStep].lng);
      if (stepDist < 25 && currentStep < steps.length - 1) {
        setCurrentStep(s => s + 1);
      }
    }
  }, [driverGps, pin, steps, currentStep, started, arrived, t, driverLang]);

  // Speak current step on change
  useEffect(() => {
    if (!started || !steps[currentStep]) return;
    const text = steps[currentStep].text;
    setDisplayText(text);
    speak(text, driverLang);
  }, [currentStep, started, driverLang, steps]);

  const handleToggleSimulate = () => {
    const next = !simMode;
    setSimMode(next);
    if (next && pin && !driverGps) {
      // Place simulated driver ~400m south-west of destination
      setDriverGps({ lat: pin.lat - 0.003, lng: pin.lng - 0.003, acc: 10 });
    }
  };

  const handleStart = useCallback(async () => {
    if (!pin) {
      setError('No destination pin.');
      return;
    }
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
      setSteps([{ text: `${dist}m — straight to destination`, lat: pin.lat, lng: pin.lng, landmark: null, distance_m: dist }]);
      setTotalDist(dist);
      setRouteCoords([[startPos.lat, startPos.lng], [pin.lat, pin.lng]]);
      setCurrentStep(0);
      setStarted(true);
    }
    setLoading(false);
  }, [pin, driverGps, driverLang]);

  const handleRepeat = useCallback(() => {
    const text = displayText || steps[currentStep]?.text;
    if (text) speak(text, driverLang, undefined, 0.8);
  }, [displayText, steps, currentStep, driverLang]);

  const handleRephrase = useCallback(() => {
    const step = steps[currentStep];
    if (!step) return;
    const alt = step.alt_text && step.alt_text !== displayText ? step.alt_text : step.text;
    setDisplayText(alt);
    speak(alt, driverLang, undefined, 0.78);
  }, [steps, currentStep, displayText, driverLang]);

  const handleArrived = useCallback(async () => {
    setArrived(true);
    speak(t.arrived, driverLang);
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
    const stt = new STTSession(driverLang, false);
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
            speak(`${d} meter`, driverLang);
          }
        } else if (intent === 'pause') {
          cancelTTS();
        }
      },
      onError: () => {},
      onEnd: () => {},
    });
  }, [driverLang, handleRepeat, handleRephrase, pin, driverGps]);

  const remainingDist = pin && driverGps ? Math.round(haversineMeters(driverGps.lat, driverGps.lng, pin.lat, pin.lng)) : totalDist;

  return (
    <div className="container page">
      <h1 style={{ color: 'var(--brand)', paddingTop: 16 }}>🚗 {t.driverLink}</h1>

      {/* Language picker */}
      <div className="flex gap-8 mt-16" style={{ flexWrap: 'wrap' }}>
        {(Object.entries(LANG_NAMES) as [Lang, string][]).map(([l, name]) => (
          <button
            key={l}
            className="sample-chip"
            style={driverLang === l ? { background: 'var(--brand)', color: '#fff', borderColor: 'var(--brand)' } : {}}
            onClick={() => setDriverLang(l)}
          >
            {name}
          </button>
        ))}
      </div>

      {/* Simulate driver button */}
      <div className="mt-16 flex gap-8 items-center" style={{ flexWrap: 'wrap' }}>
        <button
          className={`btn ${simMode ? 'btn-primary' : 'btn-secondary'}`}
          style={{ padding: '10px 16px', fontSize: 13, minHeight: 44 }}
          onClick={handleToggleSimulate}
        >
          🎮 {simMode ? 'Simulate driver: ON (drag 🚗)' : 'Simulate driver'}
        </button>
        {simMode && started && !arrived && (
          <button className="btn btn-secondary" style={{ padding: '10px 14px', fontSize: 13, minHeight: 44 }} onClick={handleSimNextStep}>
            ⏭ Next maneuver
          </button>
        )}
      </div>

      {/* Destination */}
      {pin && (
        <div className="card mt-16">
          <div className="flex justify-between items-center">
            <div>
              <p className="text-sm text-muted">Destination</p>
              <p><strong>{pin.lat.toFixed(5)}, {pin.lng.toFixed(5)}</strong></p>
            </div>
            {digipin && <p className="digipin-code" style={{ fontSize: 18 }}>{digipin}</p>}
          </div>
          {customerPhrase && (
            <p className="text-sm mt-8" style={{ fontWeight: 600 }}>📌 "{customerPhrase}"</p>
          )}
        </div>
      )}

      {/* Map with draggable driver marker & route */}
      {pin && (
        <div className="mt-16">
          <MapView
            pin={{ lat: pin.lat, lng: pin.lng, radius_m: 20 }}
            constraints={[]}
            candidates={[]}
            driverPos={driverGps || undefined}
            onDriverDrag={simMode ? (lat, lng) => setDriverGps({ lat, lng, acc: 10 }) : undefined}
            routeCoords={routeCoords}
          />
        </div>
      )}

      {error && (
        <div className="card mt-16" style={{ borderColor: 'var(--red)', background: '#FEF2F2' }}>
          <p style={{ color: 'var(--red)' }}>⚠️ {error}</p>
        </div>
      )}

      {!started && pin && (
        <div className="mt-16">
          {!driverGps && !simMode && (
            <p className="text-sm text-muted">Waiting for GPS (or tap "Simulate driver" above)...</p>
          )}
          <button
            className="btn btn-primary w-full btn-big mt-16"
            onClick={handleStart}
            disabled={loading}
          >
            {loading ? '...' : 'कहाँ हैं? / Where to go?'}
          </button>
        </div>
      )}

      {started && !arrived && steps[currentStep] && (
        <div className="mt-16 flex flex-col gap-12">
          {!ttsVoiceOk && <p className="text-sm" style={{ color: '#854D0E' }}>🔇 {t.noTTS}</p>}
          <div className="card" style={{ background: '#F0FDF4', borderColor: '#86EFAC' }}>
            <p style={{ fontSize: 22, fontWeight: 700 }}>{displayText || steps[currentStep].text}</p>
            <p className="text-sm text-muted mt-8">
              Step {currentStep + 1} of {steps.length} · ~{remainingDist}m left
            </p>
          </div>
          <div className="flex gap-8">
            <button className="btn btn-secondary" style={{ flex: 1, minHeight: 48 }} onClick={handleRepeat}>🔊 Repeat</button>
            <button className="btn btn-secondary" style={{ flex: 1, minHeight: 48 }} onClick={handleRephrase}>🔄 Phir se bolo</button>
            <button className="btn btn-secondary" style={{ minWidth: 52, minHeight: 48 }} onClick={handleVoiceCommand} aria-label="Voice command">🎤</button>
          </div>
          <button className="btn btn-primary w-full" style={{ minHeight: 52 }} onClick={handleArrived}>
            ✅ {t.arrived}
          </button>
        </div>
      )}

      {arrived && (
        <div className="card mt-16 text-center" style={{ background: '#F0FDF4' }}>
          <p style={{ fontSize: 32 }}>🎉</p>
          <h2 style={{ color: 'var(--green)' }}>{t.arrived}</h2>
          {customerPhrase && <p className="text-sm mt-8">{customerPhrase}</p>}
        </div>
      )}

      <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
    </div>
  );
}
