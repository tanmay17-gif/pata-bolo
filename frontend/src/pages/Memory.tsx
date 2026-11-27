import React, { useState, useEffect, useContext } from 'react';
import { LangContext } from '../App';
import { api } from '../api';
import MapView from '../map';

interface Alias {
  id: number;
  alias_raw: string;
  lang: string;
  digipin: string;
  lat: number;
  lng: number;
  confirmations: number;
  last_seen: string;
}

export default function MemoryPage() {
  const { t } = useContext(LangContext);
  const [aliases, setAliases] = useState<Alias[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.memory()
      .then(res => setAliases(res.aliases as Alias[]))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const handleExport = () => {
    const base = import.meta.env.DEV ? 'http://localhost:8000' : '';
    window.open(`${base}/api/memory.geojson`, '_blank');
  };

  const center = aliases.length > 0
    ? { lat: aliases[0].lat, lng: aliases[0].lng, radius_m: 0 }
    : { lat: 19.0760, lng: 72.8777, radius_m: 0 };

  return (
    <div className="container page">
      <div className="flex justify-between items-center" style={{ paddingTop: 16 }}>
        <h1>{t.memoryTitle}</h1>
        <button className="btn btn-secondary" style={{ padding: '10px 14px', fontSize: 13, minHeight: 44 }} onClick={handleExport}>
          📥 {t.exportGeoJSON}
        </button>
      </div>

      {loading && <div className="flex justify-center mt-16"><div className="spinner" /></div>}

      {/* Map view of all remembered landmarks */}
      {!loading && aliases.length > 0 && (
        <div className="mt-16">
          <MapView
            pin={center}
            constraints={[]}
            candidates={[]}
            extraPins={aliases.map(a => ({
              lat: a.lat,
              lng: a.lng,
              label: `${a.alias_raw} (${a.confirmations}✓ · ${a.digipin})`,
            }))}
          />
        </div>
      )}

      {!loading && aliases.length === 0 && (
        <div className="card mt-16 text-center">
          <p className="text-muted">📭 {t.memoryEmpty}</p>
          <p className="text-sm text-muted mt-8">
            When you confirm a location or mark arrived, it is saved here (snapped to the DIGIPIN cell) to help resolve future trips faster.
          </p>
        </div>
      )}

      <div className="flex flex-col gap-12 mt-16">
        {aliases.map(a => (
          <div key={a.id} className="card">
            <div className="flex justify-between items-center">
              <div>
                <p style={{ fontWeight: 600 }}>{a.alias_raw}</p>
                <p className="text-sm text-muted">{a.digipin} · {a.lang} · {a.confirmations}✓</p>
                <p className="text-sm text-muted">{a.lat.toFixed(5)}, {a.lng.toFixed(5)}</p>
              </div>
              <a
                href={`https://maps.google.com/?q=${a.lat},${a.lng}`}
                target="_blank"
                rel="noreferrer"
                className="btn btn-secondary"
                style={{ padding: '8px 12px', fontSize: 12, minHeight: 40 }}
              >
                🗺 Map
              </a>
            </div>
          </div>
        ))}
      </div>

      <div className="card mt-16" style={{ background: '#F0F9FF', borderColor: '#7DD3FC' }}>
        <p className="text-sm" style={{ color: '#0C4A6E' }}>
          🌍 <strong>Help improve the map.</strong> Confirmed locations are snapped to the 4 m DIGIPIN cell (no personal data, no audio). Export GeoJSON to contribute to OpenStreetMap.
        </p>
      </div>

      <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
    </div>
  );
}
