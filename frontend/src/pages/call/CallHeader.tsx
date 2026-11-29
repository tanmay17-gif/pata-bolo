import type { ReactNode } from 'react';
import { AlertTriangle, LocateFixed, LocateOff, MapPin, Navigation, Play, RotateCcw, Settings } from 'lucide-react';
import type { Translations } from '../../i18n/translations';
import type { GpsQuality } from './hooks';

export function GpsChip({ quality, t }: { quality: GpsQuality; t: Translations['call'] }) {
  const text = quality === 'precise' ? t.locationPrecise : quality === 'approximate' ? t.locationApproximate : t.locationOff;
  return (
    <span className={`gps-chip gps-${quality}`} title={text}>
      {quality === 'off' ? <LocateOff size={14} strokeWidth={1.75} aria-hidden="true" /> : <LocateFixed size={14} strokeWidth={1.75} aria-hidden="true" />}
      <span className="gps-text">{text}</span>
    </span>
  );
}

export default function CallHeader({
  t, notice, pitchMode, gpsQuality, demoRunning, busy,
  onRunDemo, onNewCall, onOpenMemory, onSOS, onOpenSettings,
}: {
  t: Translations['call'];
  notice: ReactNode;
  pitchMode: boolean;
  gpsQuality: GpsQuality;
  demoRunning: boolean;
  busy: boolean;
  onRunDemo: () => void;
  onNewCall: () => void;
  onOpenMemory?: () => void;
  onSOS?: () => void;
  onOpenSettings?: () => void;
}) {
  const actions = [
    { label: t.newCall, Icon: RotateCcw, onClick: onNewCall, show: true },
    { label: 'Saved landmarks', Icon: MapPin, onClick: onOpenMemory, show: Boolean(onOpenMemory) },
    { label: 'Emergency SOS', Icon: AlertTriangle, onClick: onSOS, show: Boolean(onSOS), sos: true },
    { label: 'Settings', Icon: Settings, onClick: onOpenSettings, show: Boolean(onOpenSettings) },
  ];
  return (
    <header className="call-header">
      <div className="call-header-main">
        <span className="call-brand">
          <span className="call-brand-mark" aria-hidden="true"><Navigation size={16} strokeWidth={2.25} /></span>
          <span className="call-brand-name">Pata Bolo</span>
        </span>
        <GpsChip quality={gpsQuality} t={t} />
      </div>
      {notice}
      <div className="call-header-actions">
        <button type="button" className="demo-btn" onClick={onRunDemo} disabled={demoRunning || busy}>
          <Play size={15} strokeWidth={2} aria-hidden="true" />
          <span className="demo-text">{pitchMode ? t.startDemo : t.runDemo}</span>
        </button>
        {!pitchMode && actions.filter(a => a.show).map(({ label, Icon, onClick, sos }) => (
          <button key={label} type="button" className={`icon-btn${sos ? ' icon-btn-sos' : ''}`} onClick={onClick} aria-label={label} title={label}>
            <Icon size={18} strokeWidth={1.75} aria-hidden="true" />
          </button>
        ))}
      </div>
    </header>
  );
}
