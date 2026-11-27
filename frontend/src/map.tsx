import React, { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

// Fix default marker icons for bundlers
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

interface MapViewProps {
  pin: { lat: number; lng: number; radius_m: number };
  constraints: Array<{ lat: number; lng: number; kind: string }>;
  candidates: Array<{ name: string; lat: number; lng: number; score: number }>;
  driverPos?: { lat: number; lng: number };
}

const RELATION_ICONS: Record<string, string> = {
  front_or_opposite: '⬛',
  opposite: '⬛',
  behind: '🔵',
  near: '🟡',
  above: '🔺',
  below: '🔻',
  inside: '🟢',
  after: '▶️',
};

export default function MapView({ pin, constraints, candidates, driverPos }: MapViewProps) {
  const mapRef = useRef<L.Map | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    if (mapRef.current) {
      mapRef.current.remove();
      mapRef.current = null;
    }

    const map = L.map(containerRef.current, {
      center: [pin.lat, pin.lng],
      zoom: 16,
      zoomControl: true,
    });
    mapRef.current = map;

    // OSM tile layer
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);

    // Pin marker
    const pinMarker = L.circleMarker([pin.lat, pin.lng], {
      radius: 12,
      fillColor: '#FF6B35',
      color: '#fff',
      weight: 3,
      fillOpacity: 1,
    }).addTo(map).bindPopup('📍 You are here');

    // Accuracy circle
    if (pin.radius_m > 0) {
      L.circle([pin.lat, pin.lng], {
        radius: pin.radius_m,
        color: '#FF6B35',
        fillColor: '#FF6B35',
        fillOpacity: 0.1,
        weight: 1,
        dashArray: '4',
      }).addTo(map);
    }

    // Constraint points ("Why this pin")
    for (const c of constraints) {
      L.circleMarker([c.lat, c.lng], {
        radius: 7,
        fillColor: '#3B82F6',
        color: '#1D4ED8',
        weight: 2,
        fillOpacity: 0.7,
      }).addTo(map).bindPopup(`Constraint: ${c.kind}`);
    }

    // Top candidates
    for (const cand of candidates.slice(0, 3)) {
      L.marker([cand.lat, cand.lng], {
        icon: L.divIcon({
          html: `<div style="background:#fff;border:2px solid #6B7280;border-radius:4px;padding:2px 4px;font-size:11px;white-space:nowrap;">${cand.name}</div>`,
          className: '',
        }),
      }).addTo(map).bindPopup(`${cand.name} (score: ${cand.score.toFixed(2)})`);
    }

    // Driver position
    if (driverPos) {
      L.circleMarker([driverPos.lat, driverPos.lng], {
        radius: 10,
        fillColor: '#22C55E',
        color: '#16A34A',
        weight: 2,
        fillOpacity: 1,
      }).addTo(map).bindPopup('🚗 Driver');
    }

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, [pin.lat, pin.lng, pin.radius_m]);

  return (
    <div>
      <div className="map-container" ref={containerRef} />
      {constraints.length > 0 && (
        <div className="mt-8">
          <p className="text-sm text-muted">Why this pin:</p>
          <div className="flex gap-8" style={{ flexWrap: 'wrap', marginTop: 4 }}>
            {constraints.map((c, i) => (
              <span key={i} className="chip">
                {RELATION_ICONS[c.kind] || '📌'} {c.kind}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
