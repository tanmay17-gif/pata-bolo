import React, { useState, useEffect, useContext } from 'react';
import { Download, MapPin, ExternalLink } from 'lucide-react';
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
    <div>
      {!loading && aliases.length > 0 && (
        <div className="map-top" aria-label="Remembered places map">
          <MapView
            variant="hero"
            pin={center}
            constraints={[]}
            candidates={[]}
            extraPins={aliases.map(a => ({
              lat: a.lat,
              lng: a.lng,
              label: `${a.alias_raw} (${a.confirmations}x · ${a.digipin})`,
            }))}
          />
        </div>
      )}

      <div className="p-4 flex flex-col gap-4">
        <div className="flex justify-between items-center gap-2">
          <h2>{t.memoryTitle}</h2>
          <button className="btn btn-secondary" onClick={handleExport}>
            <Download size={16} aria-hidden="true" />
            {t.exportGeoJSON}
          </button>
        </div>

        {loading && (
          <div className="flex justify-center mt-4">
            <div className="spinner" />
          </div>
        )}

        {!loading && aliases.length === 0 && (
          <div className="card text-center">
            <MapPin size={24} color="var(--muted)" style={{ margin: '0 auto 8px' }} aria-hidden="true" />
            <p className="text-muted">{t.memoryEmpty}</p>
            <p className="text-xs text-muted mt-2">
              Enable "Help improve the map" in Settings to save confirmed pins snapped to the DIGIPIN cell.
            </p>
          </div>
        )}

        <div className="flex flex-col gap-3">
          {aliases.map(a => (
            <div key={a.id} className="card">
              <div className="flex justify-between items-center gap-3">
                <div>
                  <p className="font-semibold">{a.alias_raw}</p>
                  <p className="text-xs text-muted font-mono mt-1">
                    {a.digipin} · {a.lang} · {a.confirmations} confirmations
                  </p>
                  <p className="text-xs text-muted font-mono">
                    {a.lat.toFixed(5)}, {a.lng.toFixed(5)}
                  </p>
                </div>
                <a
                  href={`https://maps.google.com/?q=${a.lat},${a.lng}`}
                  target="_blank"
                  rel="noreferrer"
                  className="btn btn-secondary"
                  aria-label={`Open ${a.alias_raw} on Google Maps`}
                >
                  <ExternalLink size={16} aria-hidden="true" />
                  Map
                </a>
              </div>
            </div>
          ))}
        </div>

        <p className="text-xs text-muted" style={{ lineHeight: 1.6 }}>
          Confirmed places are snapped to the 4 m DIGIPIN cell with no personal identifier or audio stored. Public GeoJSON exports include only landmarks confirmed 3 or more times, coarsened to DIGIPIN level 9.
        </p>
      </div>
    </div>
  );
}
