import React, { useState, useEffect, useContext } from 'react';
import { useSearchParams } from 'react-router-dom';
import { LangContext } from '../App';
import { api } from '../api';

export default function EmergencyPage() {
  const { t, lang } = useContext(LangContext);
  const [searchParams] = useSearchParams();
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
    '🆘 EMERGENCY',
    landmarkPhrase ? `Landmark: ${landmarkPhrase}` : '',
    digipin ? `DIGIPIN: ${digipin}` : '',
    gps ? `Coords: ${gps.lat.toFixed(5)}, ${gps.lng.toFixed(5)}` : '',
    gps ? `https://maps.google.com/?q=${gps.lat},${gps.lng}` : '',
    digipin ? `Driver: ${window.location.origin}/d/${encodeURIComponent(digipin)}?l=${lang}` : '',
  ].filter(Boolean).join('\n');

  const handleShare = () => {
    if (navigator.share) {
      navigator.share({ title: 'Emergency Location – Pata Bolo', text: shareText }).catch(() => {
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
    <div className="container page emergency-bg">
      <div style={{ paddingTop: 20 }}>
        <div className="text-center">
          <div style={{ fontSize: 56 }}>🆘</div>
          <h1 className="emergency-title">{t.emergencyTitle}</h1>
        </div>

        {/* Landmark phrase */}
        {landmarkPhrase && (
          <div className="card mt-16 text-center" style={{ borderColor: 'var(--red)' }}>
            <p className="text-sm text-muted">Landmark</p>
            <p style={{ fontSize: 18, fontWeight: 700 }}>{landmarkPhrase}</p>
          </div>
        )}

        {/* Huge DIGIPIN */}
        {digipin && (
          <div className="card text-center mt-16" style={{ background: '#FFF1F2', borderColor: 'var(--red)' }}>
            <p className="text-sm text-muted">{t.digipin}</p>
            <p style={{ fontSize: 36, fontWeight: 900, letterSpacing: 5, color: 'var(--red)' }}>{digipin}</p>
          </div>
        )}

        {/* Coordinates */}
        {gps && (
          <div className="card mt-16 text-center">
            <p className="text-sm text-muted">Coordinates</p>
            <p style={{ fontWeight: 700, fontSize: 18 }}>{gps.lat.toFixed(5)}, {gps.lng.toFixed(5)}</p>
            <p className="text-sm text-muted">Accuracy: ±{Math.round(gps.acc)}m</p>
            <a
              href={`https://maps.google.com/?q=${gps.lat},${gps.lng}`}
              target="_blank"
              rel="noreferrer"
              className="btn btn-secondary mt-8"
              style={{ display: 'inline-flex', padding: '10px 16px', fontSize: 13 }}
            >
              🗺 Open in Maps
            </a>
          </div>
        )}

        {!gps && !gpsError && (
          <div className="card mt-16 text-center">
            <div className="spinner" style={{ margin: '0 auto' }} />
            <p className="text-sm text-muted mt-8">Getting your GPS location...</p>
          </div>
        )}

        {gpsError && !gps && (
          <div className="card mt-16 text-center" style={{ borderColor: 'var(--amber)', background: '#FFFBEB' }}>
            <p className="text-sm">⚠️ GPS unavailable. You can still call 112 or share your landmark/DIGIPIN below.</p>
          </div>
        )}

        {/* Call 112 */}
        <a
          href="tel:112"
          className="btn btn-danger btn-big w-full mt-16"
          style={{ display: 'flex', textDecoration: 'none', minHeight: 56 }}
        >
          📞 {t.call112}
        </a>

        {/* Share */}
        <button className="btn btn-primary btn-big w-full mt-16" style={{ minHeight: 56 }} onClick={handleShare}>
          📤 {t.shareLocation}
        </button>

        {/* WhatsApp */}
        <a
          href={`https://wa.me/?text=${encodeURIComponent(shareText)}`}
          target="_blank"
          rel="noreferrer"
          className="btn btn-secondary w-full mt-16"
          style={{ display: 'flex', textDecoration: 'none', minHeight: 48 }}
        >
          💬 WhatsApp
        </a>

        {/* SMS */}
        <button className="btn btn-secondary w-full mt-16" style={{ minHeight: 48 }} onClick={handleSMS}>
          📱 SMS
        </button>

        {/* Plain disclaimer */}
        <div className="card mt-16" style={{ background: '#FEF9C3', borderColor: '#FDE047' }}>
          <p className="text-sm" style={{ color: '#854D0E' }}>
            ⚠️ <strong>{t.disclaimer}</strong> Not integrated with any official emergency system. Always call 112 directly.
          </p>
        </div>

        <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
      </div>
    </div>
  );
}
