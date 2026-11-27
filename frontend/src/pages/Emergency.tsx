import React, { useState, useEffect, useContext } from 'react';
import { LangContext } from '../App';

export default function EmergencyPage() {
  const { t, lang } = useContext(LangContext);
  const [gps, setGps] = useState<{ lat: number; lng: number; acc: number } | null>(null);
  const [digipin, setDigipin] = useState<string | null>(null);

  useEffect(() => {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      pos => {
        const { latitude: lat, longitude: lng, accuracy: acc } = pos.coords;
        setGps({ lat, lng, acc });
        // Encode DIGIPIN
        fetch(`/api/decode?digipin=`)
          .catch(() => {});
        // We get digipin from resolve or encode endpoint
        fetch('/api/resolve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            transcript: 'GPS location',
            lang,
            gps: { lat, lng, acc },
            whisper: false,
          }),
        })
          .then(r => r.json())
          .then(r => { if (r.digipin) setDigipin(r.digipin); })
          .catch(() => {});
      },
      () => {}
    );
  }, [lang]);

  const handleShare = () => {
    if (!gps) return;
    const text = `🆘 EMERGENCY\nLocation: ${gps.lat.toFixed(5)}, ${gps.lng.toFixed(5)}\nDIGIPIN: ${digipin || 'N/A'}\nhttps://maps.google.com/?q=${gps.lat},${gps.lng}`;
    if (navigator.share) {
      navigator.share({ title: 'Emergency Location', text }).catch(() => {});
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank');
    }
  };

  const handleSMS = () => {
    if (!gps) return;
    const text = `Emergency. I am at ${gps.lat.toFixed(5)}, ${gps.lng.toFixed(5)}. DIGIPIN: ${digipin || 'N/A'}`;
    window.open(`sms:?body=${encodeURIComponent(text)}`, '_blank');
  };

  return (
    <div className="container page emergency-bg">
      <div style={{ paddingTop: 20 }}>
        {/* Title */}
        <div className="text-center">
          <div style={{ fontSize: 64 }}>🆘</div>
          <h1 className="emergency-title">{t.emergencyTitle}</h1>
        </div>

        {/* DIGIPIN big */}
        {digipin && (
          <div className="card text-center mt-16" style={{ background: '#FFF1F2', borderColor: 'var(--red)' }}>
            <p className="text-sm text-muted">{t.digipin}</p>
            <p style={{ fontSize: 36, fontWeight: 900, letterSpacing: 6, color: 'var(--red)' }}>{digipin}</p>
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
              style={{ display: 'inline-block', padding: '8px 16px', fontSize: 13 }}
            >
              🗺 Open in Maps
            </a>
          </div>
        )}

        {!gps && (
          <div className="card mt-16 text-center">
            <div className="spinner" style={{ margin: '0 auto' }} />
            <p className="text-sm text-muted mt-8">Getting your location...</p>
          </div>
        )}

        {/* Call 112 */}
        <a
          href="tel:112"
          className="btn btn-danger btn-big w-full mt-16"
          style={{ display: 'flex', textDecoration: 'none' }}
        >
          📞 {t.call112}
        </a>

        {/* Share */}
        <button className="btn btn-primary btn-big w-full mt-16" onClick={handleShare}>
          📤 {t.shareLocation}
        </button>

        {/* WhatsApp */}
        {gps && (
          <a
            href={`https://wa.me/?text=${encodeURIComponent(`🆘 Emergency! I am at ${gps.lat.toFixed(5)}, ${gps.lng.toFixed(5)}. DIGIPIN: ${digipin || 'N/A'}. https://maps.google.com/?q=${gps.lat},${gps.lng}`)}`}
            target="_blank"
            rel="noreferrer"
            className="btn btn-secondary w-full mt-16"
            style={{ display: 'flex', textDecoration: 'none' }}
          >
            💬 WhatsApp
          </a>
        )}

        {/* SMS */}
        <button className="btn btn-secondary w-full mt-16" onClick={handleSMS}>
          📱 SMS
        </button>

        {/* Disclaimer */}
        <div className="card mt-16" style={{ background: '#FEF9C3', borderColor: '#FDE047' }}>
          <p className="text-sm" style={{ color: '#854D0E' }}>
            ⚠️ <strong>{t.disclaimer}</strong> Please call 112 for official emergency services.
          </p>
        </div>

        <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
      </div>
    </div>
  );
}
