import React, { useState, useEffect, useContext } from 'react';
import { LangContext } from '../App';
import { api } from '../api';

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
    window.open('/api/memory.geojson', '_blank');
  };

  return (
    <div className="container page">
      <div className="flex justify-between items-center" style={{ paddingTop: 16 }}>
        <h1>{t.memoryTitle}</h1>
        <button className="btn btn-secondary" style={{ padding: '8px 14px', fontSize: 13 }} onClick={handleExport}>
          📥 {t.exportGeoJSON}
        </button>
      </div>

      {loading && <div className="flex justify-center mt-16"><div className="spinner" /></div>}

      {!loading && aliases.length === 0 && (
        <div className="card mt-16 text-center">
          <p className="text-muted">📭 {t.memoryEmpty}</p>
          <p className="text-sm text-muted mt-8">When you confirm a location, it gets saved here to help others find the same place faster.</p>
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
              <div>
                <a
                  href={`https://maps.google.com/?q=${a.lat},${a.lng}`}
                  target="_blank"
                  rel="noreferrer"
                  className="btn btn-secondary"
                  style={{ padding: '6px 12px', fontSize: 12 }}
                >
                  🗺 Map
                </a>
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="card mt-16" style={{ background: '#F0F9FF', borderColor: '#7DD3FC' }}>
        <p className="text-sm" style={{ color: '#0C4A6E' }}>
          🌍 <strong>Help improve the map.</strong> Confirmed locations are saved locally (no personal data, no audio). 
          Export GeoJSON to contribute to OpenStreetMap.
        </p>
      </div>

      <p className="text-sm text-muted text-center mt-16">{t.footer}</p>
    </div>
  );
}
