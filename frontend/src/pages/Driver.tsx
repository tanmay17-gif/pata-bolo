import React, { useState, useEffect, useContext, useRef, useCallback } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';

import { LangContext } from '../App';
import { LANG_NAMES, type Lang } from '../i18n/translations';
import { speak, cancelTTS } from '../voice/tts';
import { STTSession } from '../voice/stt';
import { detectIntent } from '../voice/intents';
import { api } from '../api';
import MapView from '../map';

interface Step {
  text: string;
  lat: number;
  lng: number;
  landmark: string | null;
  distance_m: number;
}

interface DriverGPS {
  lat: number;
  lng: number;
  acc: number;
}

function SimDriver({ onMove }: { onMove: (lat: number, lng: number) => void }) {
  const [lat, setLat] = useState('19.0760');
  const [lng, setLng] = useState('72.8777');
  return (
    <div className="card" style={{ background: '#FFF7ED' }}>
      <p className="text-sm" style={{ fontWeight: 600 }}>🎮 Simulate Driver Position</p>
      <div className="flex gap-8 mt-8">
        <input
          type="number"
          step="0.0001"
          value={lat}
          onChange={e => setLat(e.target.value)}
          style={{ flex: 1, padding: '8px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13 }}
          placeholder="Lat"
        />
        <input
          type="number"
          step="0.0001"
          value={lng}
          onChange={e => setLng(e.target.value)}
          style={{ flex: 1, padding: '8px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13 }}
          placeholder="Lng"
        />
        <button
          className="btn btn-primary"
          style={{ padding: '8px 14px', fontSize: 13 }}
          onClick={() => onMove(parseFloat(lat), parseFloat(lng))}
        >
          Go
        </button>
      </div>
    </div>
  );
}

export default function DriverPage() {
  const { digipin } = useParams<{ digipin?: string }>();
  const [searchParams] = useSearchParams();
  const { lang: ctxLang, t } = useContext(LangContext);

  const [driverLang, setDriverLang] = useState<Lang>((searchParams.get('l') as Lang) || ctxLang);
  const [toParam] = useState(searchParams.get('to') || '');
  const [pin, setPin] = useState<{ lat: number; lng: number } | null>(null);
  const [driverGps, setDriverGps] = useState<DriverGPS | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [currentStep, setCurrentStep] = useState(0);
  const [loading, setLoading] = useState(false);
  const [started, setStarted] = useState(false);
  const [arrived, setArrived] = useState(false);
  const [simMode, setSimMode] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const watchRef = useRef<number | null>(null);

  // Decode DIGIPIN or use to param
  useEffect(() => {
    if (digipin) {
      api.decode(digipin).then(r => setPin(r)).catch(() => setError('Invalid DIGIPIN'));
    } else if (toParam) {
      const [lat, lng] = toParam.split(',').map(Number);
      if (!isNaN(lat) && !isNaN(lng)) setPin({ lat, lng });
    }
  }, [digipin, toParam]);

  // GPS watcher
  useEffect(() => {
    if (!started || simMode) return;
    watchRef.current = navigator.geolocation.watchPosition(
      pos => setDriverGps({ lat: pos.coords.latitude, lng: pos.coords.longitude, acc: pos.coords.accuracy }),
      () => {},
      { enableHighAccuracy: true }
    );
    return () => {
      if (watchRef.current != null) navigator.geolocation.clearWatch(watchRef.current);
    };
  }, [started, simMode]);

  // Check arrival
  useEffect(() => {
    if (!driverGps || !pin || !started) return;
    const { haversine } = { haversine: (lat1: number, lng1: number, lat2: number, lng2: number) => {
      const R = 6371000;
      const dLat = (lat2 - lat1) * Math.PI / 180;
      const dLng = (lng2 - lng1) * Math.PI / 180;
      const a = Math.sin(dLat/2)**2 + Math.cos(lat1*Math.PI/180)*Math.cos(lat2*Math.PI/180)*Math.sin(dLng/2)**2;
      return 2 * R * Math.asin(Math.sqrt(a));
    }};
    const dist = haversine(driverGps.lat, driverGps.lng, pin.lat, pin.lng);
    if (dist < 25) {
      setArrived(true);
      speak(t.arrived, driverLang);
    }

    // Advance step if within 25m of maneuver
    if (steps[currentStep]) {
      const stepDist = haversine(driverGps.lat, driverGps.lng, steps[currentStep].lat, steps[currentStep].lng);
      if (stepDist < 25 && currentStep < steps.length - 1) {
        setCurrentStep(s => s + 1);
      }
    }
  }, [driverGps, pin, steps, currentStep, started, t, driverLang]);

  // Speak current step
  useEffect(() => {
    if (!started || !steps[currentStep]) return;
    speak(steps[currentStep].text, driverLang);
  }, [currentStep, started, driverLang]);

  const handleStart = useCallback(async () => {
    if (!pin || !driverGps) {
      setError('Need GPS fix and destination');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const from = `${driverGps.lat},${driverGps.lng}`;
      const to = `${pin.lat},${pin.lng}`;
      const guide = await api.guide(from, to, driverLang);
      setSteps(guide.steps);
      setCurrentStep(0);
      setStarted(true);
    } catch {
      setError('Could not get route. Using straight-line direction.');
      // Fallback step
      if (pin && driverGps) {
        const dist = Math.round(Math.sqrt((pin.lat - driverGps.lat) ** 2 + (pin.lng - driverGps.lng) ** 2) * 111000);
        setSteps([{ text: `${dist}m — straight to destination`, lat: pin.lat, lng: pin.lng, landmark: null, distance_m: dist }]);
        setStarted(true);
      }
    }
    setLoading(false);
  }, [pin, driverGps, driverLang]);

  const handleRepeat = useCallback(() => {
    if (steps[currentStep]) speak(steps[currentStep].text, driverLang);
  }, [steps, currentStep, driverLang]);

  const handleRephrase = useCallback(() => {
    // Pick next available step
    const next = currentStep + 1 < steps.length ? currentStep + 1 : currentStep;
    if (steps[next]) speak(steps[next].text, driverLang);
  }, [steps, currentStep, driverLang]);

  const handleArrived = useCallback(async () => {
    setArrived(true);
    if (pin && digipin) {
      await api.arrived({ digipin, lat: pin.lat, lng: pin.lng });
    }
  }, [pin, digipin]);

  const handleVoiceCommand = useCallback(() => {
    const stt = new STTSession(driverLang, false);
    stt.start({
      onStart: () => {},
      onResult: (res) => {
        if (!res.final) return;
        const intent = detectIntent(res.transcript);
        if (intent === 'repeat') handleRepeat();
        else if (intent === 'driverRepeat') handleRephrase();
        else if (intent === 'distance') {
          if (pin && driverGps) {
            const d = Math.round(Math.sqrt((pin.lat - driverGps.lat) ** 2 + (pin.lng - driverGps.lng) ** 2) * 111000);
            speak(`${d} meter`, driverLang);
          }
        } else if (intent === 'pause') cancelTTS();
      },
      onError: () => {},
      onEnd: () => {},
    });
  }, [driverLang, handleRepeat, handleRephrase, pin, driverGps]);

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

      {/* Simulate driver */}
      {!started && (
        <div className="mt-16">
          <label className="flex items-center gap-8" style={{ cursor: 'pointer', marginBottom: 12 }}>
            <input type="checkbox" checked={simMode} onChange={e => setSimMode(e.target.checked)} />
            <span className="text-sm">🎮 Simulate driver (for demo)</span>
          </label>
          {simMode && (
            <SimDriver onMove={(lat, lng) => setDriverGps({ lat, lng, acc: 10 })} />
          )}
        </div>
      )}

      {/* Destination */}
      {pin && (
        <div className="card mt-16">
          <p className="text-sm text-muted">Destination</p>
          <p><strong>{pin.lat.toFixed(5)}, {pin.lng.toFixed(5)}</strong></p>
          {digipin && <p className="digipin-code" style={{ fontSize: 20 }}>{digipin}</p>}
        </div>
      )}

      {/* Map */}
      {pin && (
        <div className="mt-16">
          <MapView
            pin={{ lat: pin.lat, lng: pin.lng, radius_m: 20 }}
            constraints={[]}
            candidates={[]}
            driverPos={driverGps || undefined}
          />
        </div>
      )}

      {/* Error */}
      {error && <div className="card mt-16" style={{ borderColor: 'var(--red)', background: '#FEF2F2' }}><p style={{ color: 'var(--red)' }}>⚠️ {error}</p></div>}

      {/* Start / Steps */}
      {!started && pin && (
        <div className="mt-16">
          {!driverGps && !simMode && <p className="text-sm text-muted">Getting your GPS...</p>}
          <button
            className="btn btn-primary w-full btn-big mt-16"
            onClick={handleStart}
            disabled={loading || (!driverGps && !simMode)}
          >
            {loading ? '...' : 'कहाँ हैं? / Where to go?'}
          </button>
        </div>
      )}

      {started && !arrived && steps[currentStep] && (
        <div className="mt-16 flex flex-col gap-12">
          <div className="card" style={{ background: '#F0FDF4', borderColor: '#86EFAC' }}>
            <p style={{ fontSize: 20, fontWeight: 700 }}>{steps[currentStep].text}</p>
            <p className="text-sm text-muted mt-8">Step {currentStep + 1} of {steps.length}</p>
          </div>
          <div className="flex gap-12">
            <button className="btn btn-secondary" style={{ flex: 1 }} onClick={handleRepeat}>🔊 Repeat</button>
            <button className="btn btn-secondary" style={{ flex: 1 }} onClick={handleRephrase}>🔄 Rephrase</button>
            <button className="btn btn-secondary" style={{ flex: 1 }} onClick={handleVoiceCommand}>🎤</button>
          </div>
          <button className="btn btn-primary w-full" onClick={handleArrived}>✅ {t.arrived}</button>
        </div>
      )}

      {arrived && (
        <div className="card mt-16 text-center" style={{ background: '#F0FDF4' }}>
          <p style={{ fontSize: 32 }}>🎉</p>
          <h2 style={{ color: 'var(--green)' }}>{t.arrived}</h2>
        </div>
      )}

      <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
    </div>
  );
}
