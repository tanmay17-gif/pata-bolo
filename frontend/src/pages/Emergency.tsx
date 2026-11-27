import React, { useState, useEffect, useContext } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import {
  PhoneCall, Share2, MessageSquare, MapPin, AlertTriangle, ArrowLeft, ExternalLink
} from 'lucide-react';
import { LangContext } from '../App';
import { api } from '../api';

export default function EmergencyPage() {
  const { t, lang } = useContext(LangContext);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const initialDigipin = searchParams.get('dp') || null;
  const landmarkPhrase = searchParams.get('t') || '';

  const [gps, setGps] = useState<{ lat: number; lng: number; acc: number } | null>(null);
  const [gpsError, setGpsError] = useState(false);
  const [digipin, setDigipin] = useState<string | null>(initialDigipin);

  useEffect(() => {
    if (!navigator.geolocation) {
      setGpsError(true);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      pos => {
        const { latitude: lat, longitude: lng, accuracy: acc } = pos.coords;
        setGps({ lat, lng, acc });
        api.encode(lat, lng)
          .then(res => setDigipin(res.digipin))
          .catch(() => {});
      },
      () => setGpsError(true),
      { enableHighAccuracy: true, timeout: 10000 }
    );
  }, []);

  const shareText = [
    'EMERGENCY LOCATION',
    landmarkPhrase ? `Landmark: ${landmarkPhrase}` : '',
    digipin ? `DIGIPIN: ${digipin}` : '',
    gps ? `Coords: ${gps.lat.toFixed(5)}, ${gps.lng.toFixed(5)}` : '',
    gps ? `https://maps.google.com/?q=${gps.lat},${gps.lng}` : '',
    digipin ? `Driver link: ${window.location.origin}/d/${encodeURIComponent(digipin)}?l=${lang}` : '',
  ].filter(Boolean).join('\n');

  const handleShare = () => {
    if (navigator.share) {
      navigator.share({ title: 'Emergency Location - Pata Bolo', text: shareText }).catch(() => {
        window.open(`https://wa.me/?text=${encodeURIComponent(shareText)}`, '_blank');
      });
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(shareText)}`, '_blank');
    }
  };

  const handleSMS = () => {
    window.open(`sms:?body=${encodeURIComponent(shareText)}`, '_blank');
  };

  return (
    <div className="emergency-bg p-4 flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <button
          className="btn btn-secondary"
          onClick={() => navigate('/')}
          aria-label="Back to home"
          style={{ minHeight: 44, padding: '8px 12px' }}
        >
          <ArrowLeft size={18} aria-hidden="true" />
          Back
        </button>
        <div className="flex items-center gap-2" style={{ color: 'var(--red)', fontWeight: 700 }}>
          <AlertTriangle size={20} strokeWidth={1.75} aria-hidden="true" />
          <span>{t.emergencyTitle}</span>
        </div>
        <div style={{ width: 64 }} />
      </div>

      {/* Primary Call 112 button */}
      <a
        href="tel:112"
        className="btn w-full"
        style={{
          background: 'var(--red)',
          color: '#FFFFFF',
          minHeight: 60,
          fontSize: 'var(--text-lg)',
          textDecoration: 'none',
        }}
      >
        <PhoneCall size={22} strokeWidth={1.75} aria-hidden="true" />
        {t.call112}
      </a>

      {/* Huge DIGIPIN */}
      {digipin && (
        <div className="card text-center" style={{ borderColor: 'var(--red)' }}>
          <p className="text-xs text-muted">{t.digipin}</p>
          <p
            className="font-mono font-bold mt-2"
            style={{
              fontSize: 36,
              letterSpacing: 5,
              color: 'var(--red)',
            }}
          >
            {digipin}
          </p>
        </div>
      )}

      {/* Landmark phrase */}
      {landmarkPhrase && (
        <div className="card text-center">
          <p className="text-xs text-muted">Landmark</p>
          <p className="font-semibold mt-1" style={{ fontSize: 18 }}>{landmarkPhrase}</p>
        </div>
      )}

      {/* Coordinates */}
      {gps && (
        <div className="card text-center">
          <p className="text-xs text-muted">Coordinates</p>
          <p className="font-mono font-bold mt-1" style={{ fontSize: 18 }}>
            {gps.lat.toFixed(5)}, {gps.lng.toFixed(5)}
          </p>
          <p className="text-xs text-muted mt-1">Accuracy: +/- {Math.round(gps.acc)} m</p>
          <a
            href={`https://maps.google.com/?q=${gps.lat},${gps.lng}`}
            target="_blank"
            rel="noreferrer"
            className="btn btn-secondary mt-3"
          >
            <ExternalLink size={16} aria-hidden="true" />
            Open in Maps
          </a>
        </div>
      )}

      {!gps && !gpsError && (
        <div className="card text-center flex flex-col items-center gap-2">
          <div className="spinner" />
          <p className="text-sm text-muted">Reading GPS position...</p>
        </div>
      )}

      {gpsError && !gps && (
        <div className="inline-notice" role="status">
          <MapPin size={16} aria-hidden="true" />
          <span>GPS unavailable. You can still call 112 or share your DIGIPIN or landmark below.</span>
        </div>
      )}

      {/* Share actions */}
      <button className="btn btn-primary w-full" onClick={handleShare}>
        <Share2 size={18} aria-hidden="true" />
        {t.shareLocation}
      </button>

      <div className="flex gap-2">
        <a
          href={`https://wa.me/?text=${encodeURIComponent(shareText)}`}
          target="_blank"
          rel="noreferrer"
          className="btn btn-secondary flex-1"
          style={{ textDecoration: 'none' }}
        >
          WhatsApp
        </a>
        <button className="btn btn-secondary flex-1" onClick={handleSMS}>
          <MessageSquare size={18} aria-hidden="true" />
          SMS
        </button>
      </div>

      {/* Plain disclaimer */}
      <p className="text-xs text-muted text-center" style={{ lineHeight: 1.6 }}>
        {t.disclaimer} Not connected to any official dispatch service. Always call 112 directly in an emergency.
      </p>
    </div>
  );
}
