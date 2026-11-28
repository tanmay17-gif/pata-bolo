import React, { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

// Bundle Leaflet marker images locally (no CDN)
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png';
import markerIcon from 'leaflet/dist/images/marker-icon.png';
import markerShadow from 'leaflet/dist/images/marker-shadow.png';

delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: markerIcon2x,
  iconUrl: markerIcon,
  shadowUrl: markerShadow,
});

export interface MapPoint {
  lat: number;
  lng: number;
  label?: string;
}

interface MapViewProps {
  pin: { lat: number; lng: number; radius_m: number };
  constraints: Array<{ lat: number; lng: number; kind: string; landmark?: string }>;
  candidates: Array<{
    name: string;
    lat: number;
    lng: number;
    score: number;
    chosen?: boolean;
    source?: string;
  }>;
  driverPos?: { lat: number; lng: number };
  onDriverDrag?: (lat: number, lng: number) => void;
  routeCoords?: Array<[number, number]>;
  extraPins?: MapPoint[];
  faintLandmarks?: MapPoint[];
  onMapClick?: (lat: number, lng: number) => void;
  variant?: 'hero' | 'card';
}

export default function MapView({
  pin,
  constraints,
  candidates,
  driverPos,
  onDriverDrag,
  routeCoords,
  extraPins,
  faintLandmarks,
  onMapClick,
  variant = 'card',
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
      attribution: '&copy; OpenStreetMap',
      maxZoom: 19,
    }).addTo(map);

    if (onMapClick) {
      map.on('click', (e: L.LeafletMouseEvent) => {
        onMapClick(e.latlng.lat, e.latlng.lng);
      });
    }

    // Faint nearby landmarks on initial load
    if (faintLandmarks) {
      for (const fl of faintLandmarks) {
        L.circleMarker([fl.lat, fl.lng], {
          radius: 5,
          fillColor: '#566070',
          color: '#FFFFFF',
          weight: 1.5,
          fillOpacity: 0.45,
          opacity: 0.6,
        }).addTo(map).bindPopup(fl.label || 'Landmark');
      }
    }

    // Route polyline
    if (routeCoords && routeCoords.length > 1) {
      L.polyline(routeCoords, { color: '#C2410C', weight: 4, opacity: 0.85 }).addTo(map);
    }

    // Pin marker (accent #C2410C)
    L.circleMarker([pin.lat, pin.lng], {
      radius: 10,
      fillColor: '#C2410C',
      color: '#FFFFFF',
      weight: 3,
      fillOpacity: 1,
      className: 'pb-pin-drop',
    }).addTo(map).bindPopup('Pin');

    // Uncertainty / accuracy circle
    if (pin.radius_m > 0) {
      L.circle([pin.lat, pin.lng], {
        radius: pin.radius_m,
        color: '#C2410C',
        fillColor: '#C2410C',
        fillOpacity: 0.08,
        weight: 1.5,
        dashArray: '4',
        className: 'pb-uncertainty-circle',
      }).addTo(map);
    }

    // Constraint points + dashed explainer lines ("Why this pin")
    for (const c of constraints) {
      L.polyline([[c.lat, c.lng], [pin.lat, pin.lng]], {
        color: '#566070',
        weight: 2,
        dashArray: '5, 5',
        opacity: 0.75,
      }).addTo(map);
      L.circleMarker([c.lat, c.lng], {
        radius: 6,
        fillColor: '#0E1116',
        color: '#FFFFFF',
        weight: 2,
        fillOpacity: 0.9,
      }).addTo(map).bindPopup(`${c.landmark ? c.landmark + ': ' : ''}${c.kind.replace(/_/g, ' ')}`);
    }

    // All candidates considered by the resolver, with the selected match highlighted.
    for (const cand of candidates) {
      const label = document.createElement('div');
      label.textContent = `${cand.chosen ? 'Chosen: ' : ''}${cand.name}`;
      label.style.background = cand.chosen ? '#C2410C' : '#FFFFFF';
      label.style.color = cand.chosen ? '#FFFFFF' : '#0E1116';
      label.style.border = cand.chosen ? '1px solid #9A3412' : '1px solid #E3E6EB';
      label.style.borderRadius = '6px';
      label.style.padding = '2px 6px';
      label.style.fontSize = '11px';
      label.style.whiteSpace = 'nowrap';
      label.style.boxShadow = '0 1px 3px rgba(14,17,22,0.12)';
      L.marker([cand.lat, cand.lng], {
        icon: L.divIcon({
          html: label,
          className: '',
        }),
      }).addTo(map).bindPopup(`${cand.chosen ? 'Chosen: ' : ''}${cand.name} (${Math.round(cand.score * 100)}%)`);
    }

    // Extra pins (e.g. memory map)
    if (extraPins) {
      for (const ep of extraPins) {
        L.circleMarker([ep.lat, ep.lng], {
          radius: 7,
          fillColor: '#16A34A',
          color: '#FFFFFF',
          weight: 2,
          fillOpacity: 0.9,
        }).addTo(map).bindPopup(ep.label || 'Saved place');
      }
    }

    // Draggable driver marker (SVG badge, no emoji)
    if (driverPos) {
      const carSvg = `<div style="width:28px;height:28px;border-radius:50%;background:#0E1116;border:2px solid #FFFFFF;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,0.25);"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><path d="M9 17h6"/><circle cx="17" cy="17" r="2"/></svg></div>`;
      const m = L.marker([driverPos.lat, driverPos.lng], {
        draggable: Boolean(onDriverDrag),
        icon: L.divIcon({
          html: carSvg,
          className: '',
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        }),
      }).addTo(map).bindPopup('Driver position');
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
  }, [
    pin.lat,
    pin.lng,
    pin.radius_m,
    JSON.stringify(constraints),
    JSON.stringify(candidates),
    JSON.stringify(routeCoords),
    JSON.stringify(extraPins),
    JSON.stringify(faintLandmarks),
  ]);

  useEffect(() => {
    if (driverPos && driverMarkerRef.current) {
      driverMarkerRef.current.setLatLng([driverPos.lat, driverPos.lng]);
    }
  }, [driverPos?.lat, driverPos?.lng]);

  return (
    <div
      className={variant === 'hero' ? 'h-full w-full' : 'map-container'}
      ref={containerRef}
      style={variant === 'hero' ? { height: '100%', width: '100%' } : undefined}
    />
  );
}
