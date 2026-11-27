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

interface MapPoint {
  lat: number;
  lng: number;
  label?: string;
}

interface MapViewProps {
  pin: { lat: number; lng: number; radius_m: number };
  constraints: Array<{ lat: number; lng: number; kind: string; landmark?: string }>;
  candidates: Array<{ name: string; lat: number; lng: number; score: number }>;
  driverPos?: { lat: number; lng: number };
  onDriverDrag?: (lat: number, lng: number) => void;
  routeCoords?: Array<[number, number]>;
  extraPins?: MapPoint[];
  onMapClick?: (lat: number, lng: number) => void;
}

const RELATION_ICONS: Record<string, string> = {
  front: '⬛',
  front_or_opposite: '⬛',
  opposite: '🔀',
  behind: '🔵',
  near: '🟡',
  above: '🔺',
  below: '🔻',
  inside: '🟢',
  after: '▶️',
};

export default function MapView({
  pin,
  constraints,
  candidates,
  driverPos,
  onDriverDrag,
  routeCoords,
  extraPins,
  onMapClick,
}: MapViewProps) {
  const mapRef = useRef<L.Map | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const driverMarkerRef = useRef<L.Marker | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    if (mapRef.current) {
      mapRef.current.remove();
      mapRef.current = null;
    }

    const map = L.map(containerRef.current, {
      center: [pin.lat, pin.lng],
      zoom: 17,
      zoomControl: true,
    });
    mapRef.current = map;

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);

    if (onMapClick) {
      map.on('click', (e: L.LeafletMouseEvent) => {
        onMapClick(e.latlng.lat, e.latlng.lng);
      });
    }

    // Route polyline
    if (routeCoords && routeCoords.length > 1) {
      L.polyline(routeCoords, { color: '#2563EB', weight: 4, opacity: 0.8 }).addTo(map);
    }

    // Pin marker
    L.circleMarker([pin.lat, pin.lng], {
      radius: 12,
      fillColor: '#FF6B35',
      color: '#fff',
      weight: 3,
      fillOpacity: 1,
    }).addTo(map).bindPopup('📍 Resolved Pin');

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

    // Constraint points + dashed explainer lines ("Why this pin")
    for (const c of constraints) {
      L.polyline([[c.lat, c.lng], [pin.lat, pin.lng]], {
        color: '#3B82F6',
        weight: 2,
        dashArray: '5, 5',
        opacity: 0.7,
      }).addTo(map);
      L.circleMarker([c.lat, c.lng], {
        radius: 7,
        fillColor: '#3B82F6',
        color: '#1D4ED8',
        weight: 2,
        fillOpacity: 0.8,
      }).addTo(map).bindPopup(`${c.landmark ? c.landmark + ': ' : ''}${c.kind}`);
    }

    // Top candidates
    for (const cand of candidates.slice(0, 3)) {
      L.marker([cand.lat, cand.lng], {
        icon: L.divIcon({
          html: `<div style="background:#fff;border:1.5px solid #6B7280;border-radius:4px;padding:2px 5px;font-size:11px;white-space:nowrap;box-shadow:0 1px 4px rgba(0,0,0,0.15);">${cand.name}</div>`,
          className: '',
        }),
      }).addTo(map).bindPopup(`${cand.name} (score: ${cand.score.toFixed(2)})`);
    }

    // Extra pins (e.g. memory map)
    if (extraPins) {
      for (const ep of extraPins) {
        L.circleMarker([ep.lat, ep.lng], {
          radius: 8,
          fillColor: '#10B981',
          color: '#047857',
          weight: 2,
          fillOpacity: 0.85,
        }).addTo(map).bindPopup(ep.label || 'Saved place');
      }
    }

    // Draggable driver marker
    if (driverPos) {
      const m = L.marker([driverPos.lat, driverPos.lng], {
        draggable: Boolean(onDriverDrag),
        icon: L.divIcon({
          html: '<div style="font-size:24px;line-height:1;">🚗</div>',
          className: '',
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        }),
      }).addTo(map).bindPopup('🚗 Driver (drag to simulate)');
      if (onDriverDrag) {
        m.on('dragend', () => {
          const ll = m.getLatLng();
          onDriverDrag(ll.lat, ll.lng);
        });
      }
      driverMarkerRef.current = m;
    }

    return () => {
      map.remove();
      mapRef.current = null;
      driverMarkerRef.current = null;
    };
  }, [pin.lat, pin.lng, pin.radius_m, JSON.stringify(constraints), JSON.stringify(candidates), JSON.stringify(routeCoords), JSON.stringify(extraPins)]);

  // Smoothly update driver marker position without rebuilding entire map
  useEffect(() => {
    if (driverPos && driverMarkerRef.current) {
      driverMarkerRef.current.setLatLng([driverPos.lat, driverPos.lng]);
    }
  }, [driverPos?.lat, driverPos?.lng]);

  return (
    <div>
      <div className="map-container" ref={containerRef} />
      {constraints.length > 0 && (
        <div className="mt-8">
          <p className="text-sm text-muted">Why this pin (±{pin.radius_m}m):</p>
          <div className="flex gap-8" style={{ flexWrap: 'wrap', marginTop: 4 }}>
            {constraints.map((c, i) => (
              <span key={i} className="chip">
                {RELATION_ICONS[c.kind] || '📌'} {c.landmark ? `${c.landmark} · ` : ''}{c.kind}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
