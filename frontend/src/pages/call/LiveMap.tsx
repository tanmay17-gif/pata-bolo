/**
 * The single Leaflet map of the call page. It is created once, never moves between
 * containers, and is resized with a ResizeObserver (and on `resizeKey` changes, e.g. tab
 * switches). Layers are updated imperatively from props.
 */
import { useEffect, useMemo, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import L from 'leaflet';
import { MapPin, X } from 'lucide-react';
import 'leaflet/dist/leaflet.css';
import type { CallAlternative, GPS } from '../../api';
import type { CommunityLandmark, ConstraintPoint, LandmarkEstimate, LivePin } from './types';

export interface LiveMapProps {
  provisional: GPS | null;
  pin: LivePin | null;
  alternatives: CallAlternative[];
  constraints?: ConstraintPoint[];
  communityLandmarks?: CommunityLandmark[];
  landmarkEstimates?: LandmarkEstimate[];
  driverPos: { lat: number; lng: number } | null;
  routeCoords?: Array<[number, number]>;
  onDriverDrag?: (lat: number, lng: number) => void;
  /** Customer drags the confirmed/candidate pin to correct it. */
  onPinDrag?: (lat: number, lng: number) => void;
  onPickAlternative?: (alt: CallAlternative) => void;
  /** Tap-to-place, only while `pickMode`. */
  pickMode?: boolean;
  onMapClick?: (lat: number, lng: number) => void;
  popup: ReactNode | null;
  popupOpen: boolean;
  onPopupClose?: () => void;
  onPopupOpen?: () => void;
  /** Phones: render the popup docked over the map bottom instead of a Leaflet popup. */
  docked?: boolean;
  reducedMotion?: boolean;
  resizeKey?: string;
  label?: string;
  emptyText?: string;
  closeLabel?: string;
  legend?: ReactNode;
  focusPoint?: { lat: number; lng: number; key: number } | null;
}

const INDIA_CENTER: [number, number] = [20.5937, 78.9629];

function esc(s: string): string {
  return s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] as string));
}

const DRIVER_ICON_HTML = '<div class="pb-driver-marker"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><path d="M9 17h6"/><circle cx="17" cy="17" r="2"/></svg></div>';

export default function LiveMap(props: LiveMapProps) {
  const {
    provisional, pin, alternatives, constraints = [], communityLandmarks = [], landmarkEstimates = [], driverPos, routeCoords,
    popup, popupOpen, docked = false, reducedMotion = false, resizeKey, pickMode = false,
    label = 'Live map', emptyText, closeLabel = 'Close', focusPoint, legend,
  } = props;

  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const provisionalRef = useRef<L.Marker | null>(null);
  const pinRef = useRef<L.Marker | null>(null);
  const circleRef = useRef<L.Circle | null>(null);
  const altLayerRef = useRef<L.LayerGroup | null>(null);
  const constraintLayerRef = useRef<L.LayerGroup | null>(null);
  const communityLayerRef = useRef<L.LayerGroup | null>(null);
  const estimateLayerRef = useRef<L.LayerGroup | null>(null);
  const driverRef = useRef<L.Marker | null>(null);
  const routeRef = useRef<L.Polyline | null>(null);
  const popupRef = useRef<L.Popup | null>(null);
  const dockedRef = useRef<HTMLDivElement>(null);
  const popupEl = useMemo(() => (typeof document !== 'undefined' ? document.createElement('div') : null), []);

  // Latest callbacks without re-binding Leaflet handlers.
  const cb = useRef(props);
  cb.current = props;

  // ── Create once ──────────────────────────────────────────────────────────
  useEffect(() => {
    const el = containerRef.current;
    if (!el || mapRef.current) return;
    const map = L.map(el, { center: INDIA_CENTER, zoom: 5, zoomControl: true, keyboard: true });
    mapRef.current = map;
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap',
      maxZoom: 19,
    }).addTo(map);
    altLayerRef.current = L.layerGroup().addTo(map);
    constraintLayerRef.current = L.layerGroup().addTo(map);
    communityLayerRef.current = L.layerGroup().addTo(map);
    estimateLayerRef.current = L.layerGroup().addTo(map);
    map.on('click', (e: L.LeafletMouseEvent) => {
      if (cb.current.pickMode) cb.current.onMapClick?.(e.latlng.lat, e.latlng.lng);
    });

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(() => map.invalidateSize());
      ro.observe(el);
    }
    return () => {
      ro?.disconnect();
      map.remove();
      mapRef.current = null;
      provisionalRef.current = null;
      pinRef.current = null;
      circleRef.current = null;
      driverRef.current = null;
      routeRef.current = null;
      popupRef.current = null;
    };
  }, []);

  useEffect(() => {
    mapRef.current?.invalidateSize();
  }, [resizeKey]);

  const flyingRef = useRef(false);
  const flyTo = (lat: number, lng: number, zoom: number, onDone?: () => void) => {
    const map = mapRef.current;
    if (!map) return;
    const target = Math.max(map.getZoom(), zoom);
    if (reducedMotion) {
      map.setView([lat, lng], target, { animate: false });
      onDone?.();
      return;
    }
    flyingRef.current = true;
    map.once('moveend', () => { flyingRef.current = false; onDone?.(); });
    map.flyTo([lat, lng], target, { duration: 0.6 });
  };

  useEffect(() => {
    if (focusPoint) flyTo(focusPoint.lat, focusPoint.lng, 18);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusPoint?.key]);

  // ── Provisional (pulsing best guess while resolving) ────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    provisionalRef.current?.remove();
    provisionalRef.current = null;
    if (!provisional || pin) return;
    provisionalRef.current = L.marker([provisional.lat, provisional.lng], {
      icon: L.divIcon({
        html: '<div class="pb-live-pin provisional"><span class="pb-live-pin-pulse"></span><span class="pb-live-pin-dot"></span></div>',
        className: 'pb-live-pin-wrap',
        iconSize: [36, 36],
        iconAnchor: [18, 18],
      }),
      keyboard: false,
      interactive: false,
      title: 'Approximate location',
    }).addTo(map);
    flyTo(provisional.lat, provisional.lng, 16);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provisional?.lat, provisional?.lng, Boolean(pin)]);

  // ── Pin (confirmed / candidate) ──────────────────────────────────────────
  const pinKey = pin ? `${pin.digipin}|${pin.lat}|${pin.lng}|${pin.confirmed}` : '';
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    // Detach handlers first so removing the old marker does not report a user "close".
    pinRef.current?.off();
    pinRef.current?.remove();
    pinRef.current = null;
    circleRef.current?.remove();
    circleRef.current = null;
    popupRef.current = null;
    if (!pin) return;

    const draggable = Boolean(cb.current.onPinDrag);
    const marker = L.marker([pin.lat, pin.lng], {
      icon: L.divIcon({
        html: `<div class="pb-live-pin ${pin.confirmed ? 'confirmed' : 'candidate'}"><span class="pb-live-pin-dot"></span></div>`,
        className: 'pb-live-pin-wrap',
        iconSize: [36, 36],
        iconAnchor: [18, 18],
      }),
      draggable,
      keyboard: true,
      title: pin.placeName ? `Pin: ${pin.placeName}` : 'Customer pin',
      alt: pin.placeName ? `Pin: ${pin.placeName}` : 'Customer pin',
      riseOnHover: true,
      zIndexOffset: 1000, // above landmark labels, so it can always be dragged
    }).addTo(map);
    marker.on('dragend', () => {
      const ll = marker.getLatLng();
      cb.current.onPinDrag?.(ll.lat, ll.lng);
    });
    pinRef.current = marker;

    if (pin.radius_m > 0) {
      circleRef.current = L.circle([pin.lat, pin.lng], {
        radius: pin.radius_m,
        color: '#C2410C',
        fillColor: '#C2410C',
        fillOpacity: 0.08,
        weight: 1.5,
        dashArray: '4',
        interactive: false,
      }).addTo(map);
    }

    if (!docked && popupEl) {
      const pp = L.popup({
        maxWidth: 320,
        minWidth: 240,
        autoPanPadding: L.point(16, 16),
        className: 'pb-pin-popup',
        closeButton: true,
      }).setContent(popupEl);
      marker.bindPopup(pp);
      marker.on('popupclose', () => cb.current.onPopupClose?.());
      marker.on('popupopen', () => cb.current.onPopupOpen?.());
      popupRef.current = pp;
    } else {
      marker.on('click', () => cb.current.onPopupOpen?.());
    }
    // Open the popup after the flight so auto-pan measures the final view.
    flyTo(pin.lat, pin.lng, 17, () => {
      if (pinRef.current !== marker || !cb.current.popupOpen) return;
      if (!docked) {
        if (!marker.isPopupOpen()) marker.openPopup();
        return;
      }
      // Docked card covers the lower map: shift the view so the pin sits above it.
      const h = dockedRef.current?.offsetHeight ?? 0;
      if (h > 0) map.panBy([0, h / 2], { animate: !reducedMotion });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinKey, pin?.radius_m, docked]);

  // Open/close + re-measure the Leaflet popup when content changes.
  useEffect(() => {
    const marker = pinRef.current;
    if (!marker || docked || flyingRef.current) return;
    if (popupOpen && !marker.isPopupOpen()) marker.openPopup();
    else if (!popupOpen && marker.isPopupOpen()) marker.closePopup();
    if (popupOpen) popupRef.current?.update();
  });

  // ── Alternatives as ghost markers ────────────────────────────────────────
  const altKey = JSON.stringify(alternatives.map(a => [a.name, a.lat, a.lng]));
  useEffect(() => {
    const layer = altLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    for (const alt of alternatives.slice(0, 3)) {
      const m = L.marker([alt.lat, alt.lng], {
        icon: L.divIcon({
          html: `<div class="pb-ghost-marker"><span class="pb-ghost-dot"></span><span class="pb-ghost-label">${esc(alt.name)}</span></div>`,
          className: 'pb-ghost-wrap',
          iconSize: [24, 24],
          iconAnchor: [12, 12],
        }),
        keyboard: true,
        title: `Choose ${alt.name}`,
        alt: `Choose ${alt.name}`,
      });
      m.on('click', () => cb.current.onPickAlternative?.(alt));
      m.addTo(layer);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [altKey]);

  // ── "Why this pin" constraint lines ─────────────────────────────────────
  const conKey = JSON.stringify(constraints) + pinKey;
  useEffect(() => {
    const layer = constraintLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!pin) return;
    for (const c of constraints) {
      L.polyline([[c.lat, c.lng], [pin.lat, pin.lng]], {
        color: '#566070', weight: 2, dashArray: '5, 5', opacity: 0.6, interactive: false,
      }).addTo(layer);
      L.circleMarker([c.lat, c.lng], {
        radius: 5, fillColor: '#0E1116', color: '#FFFFFF', weight: 2, fillOpacity: 0.9,
      }).addTo(layer).bindTooltip(`${c.landmark ? c.landmark + ': ' : ''}${c.kind.replace(/_/g, ' ')}`);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conKey]);

  // ── Community and newly estimated landmarks ──────────────────────────────
  const communityKey = JSON.stringify(communityLandmarks.map(item => [item.id, item.lat, item.lng, item.status]));
  useEffect(() => {
    const layer = communityLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    for (const landmark of communityLandmarks) {
      const marker = L.marker([landmark.lat, landmark.lng], {
        icon: L.divIcon({
          html: `<div class="pb-community-marker"><span></span><b>${esc(landmark.name)}</b></div>`,
          className: 'pb-community-wrap', iconSize: [20, 20], iconAnchor: [10, 10],
        }),
        keyboard: true, title: `${landmark.name}: community landmark`, alt: `${landmark.name}: community landmark`,
      });
      marker.bindTooltip(`${landmark.name} · ${landmark.status === 'trusted' ? 'community' : 'only you'}`);
      marker.addTo(layer);
    }
  }, [communityKey]);

  const estimateKey = JSON.stringify(landmarkEstimates.map(item => [item.id, item.lat, item.lng, item.radius_m, item.method]));
  useEffect(() => {
    const layer = estimateLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    for (const estimate of landmarkEstimates) {
      L.circle([estimate.lat, estimate.lng], {
        radius: estimate.radius_m, color: '#B45309', fillColor: '#F59E0B', fillOpacity: 0.08,
        weight: 2, dashArray: '5, 5', className: 'pb-estimate-circle', interactive: false,
      }).addTo(layer);
      const marker = L.marker([estimate.lat, estimate.lng], {
        icon: L.divIcon({
          html: `<div class="pb-estimated-marker"><span></span><b>${esc(estimate.name)} (estimated)</b></div>`,
          className: 'pb-estimated-wrap', iconSize: [26, 26], iconAnchor: [13, 13],
        }),
        keyboard: true, title: `${estimate.name}: estimated from your position`, alt: `${estimate.name}: estimated from your position`,
      });
      marker.bindTooltip(`${estimate.name} · estimated from your position`);
      marker.addTo(layer);
    }
  }, [estimateKey]);

  // ── Driver marker (draggable simulation) ────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!driverPos) {
      driverRef.current?.remove();
      driverRef.current = null;
      return;
    }
    if (driverRef.current) {
      driverRef.current.setLatLng([driverPos.lat, driverPos.lng]);
      return;
    }
    const m = L.marker([driverPos.lat, driverPos.lng], {
      draggable: true,
      keyboard: true,
      title: 'Simulated driver. Drag to move.',
      alt: 'Simulated driver',
      icon: L.divIcon({ html: DRIVER_ICON_HTML, className: 'pb-driver-wrap', iconSize: [32, 32], iconAnchor: [16, 16] }),
    }).addTo(map);
    m.on('dragend', () => {
      const ll = m.getLatLng();
      cb.current.onDriverDrag?.(ll.lat, ll.lng);
    });
    driverRef.current = m;
  }, [driverPos?.lat, driverPos?.lng]);

  // ── Route ────────────────────────────────────────────────────────────────
  const routeKey = JSON.stringify(routeCoords ?? []);
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    routeRef.current?.remove();
    routeRef.current = null;
    if (routeCoords && routeCoords.length > 1) {
      routeRef.current = L.polyline(routeCoords, { color: '#C2410C', weight: 4, opacity: 0.85, interactive: false }).addTo(map);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeKey]);

  const showEmpty = !pin && !provisional && emptyText;

  return (
    <div className={`live-map${pickMode ? ' pick-mode' : ''}`}>
      <div ref={containerRef} className="live-map-canvas" role="region" aria-label={label} />
      {showEmpty && <div className="live-map-empty">{emptyText}</div>}
      {docked && popupOpen && popup && (
        <div className="live-map-docked" ref={dockedRef}>
          <button type="button" className="icon-btn live-map-docked-close" onClick={() => cb.current.onPopupClose?.()} aria-label={closeLabel}>
            <X size={18} strokeWidth={1.75} aria-hidden="true" />
          </button>
          {popup}
        </div>
      )}
      {docked && !popupOpen && pin && popup && (
        <button type="button" className="live-map-reopen" onClick={() => cb.current.onPopupOpen?.()}>
          <MapPin size={16} strokeWidth={1.75} aria-hidden="true" />
          {pin.placeName || 'Pin details'}
        </button>
      )}
      {!docked && popup && popupEl && createPortal(popup, popupEl)}
      {legend && <div className="map-legend-slot">{legend}</div>}
    </div>
  );
}
