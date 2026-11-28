import { useEffect, useState, type ReactNode } from 'react';
import { AlertTriangle, LocateFixed, LocateOff, MapPin, Play, RotateCcw, Settings } from 'lucide-react';
import type { Translations } from '../../i18n/translations';
import type { GpsQuality } from './hooks';
import { fmtTimer } from './format';

function CallTimer() {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setSec(s => s + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <span className="call-timer" role="timer" aria-label={`Call duration ${fmtTimer(sec)}`}>
      {fmtTimer(sec)}
    </span>
  );
}

export function GpsChip({ quality, t }: { quality: GpsQuality; t: Translations['call'] }) {
  const text = quality === 'precise' ? t.locationPrecise : quality === 'approximate' ? t.locationApproximate : t.locationOff;
  return (
    <span className={`gps-chip gps-${quality}`}>
      {quality === 'off' ? <LocateOff size={14} strokeWidth={1.75} aria-hidden="true" /> : <LocateFixed size={14} strokeWidth={1.75} aria-hidden="true" />}
      {text}
    </span>
  );
}

export default function CallHeader({
  t, pitchMode, sessionKey, gpsQuality, autoFollow, onAutoFollowOn, demoRunning, busy,
  onRunDemo, onNewCall, onOpenMemory, onSOS, onOpenSettings, traceButton,
}: {
  t: Translations['call'];
  pitchMode: boolean;
  sessionKey: number;
  gpsQuality: GpsQuality;
  autoFollow: boolean;
  onAutoFollowOn: () => void;
  demoRunning: boolean;
  busy: boolean;
  onRunDemo: () => void;
  onNewCall: () => void;
  onOpenMemory?: () => void;
  onSOS?: () => void;
  onOpenSettings?: () => void;
  traceButton?: ReactNode;
}) {
  return (
    <header className="call-header">
      <div className="call-header-main">
        <span className="call-brand">Pata Bolo</span>
        <CallTimer key={sessionKey} />
        <GpsChip quality={gpsQuality} t={t} />
        {!autoFollow && !pitchMode && (
          <span className="call-autofollow-off">
            <span>{t.autoFollowOff}</span>
            <button type="button" className="btn-quiet" onClick={onAutoFollowOn}>{t.autoFollowOn}</button>
          </span>
        )}
      </div>
      <div className="call-header-actions">
        {traceButton}
        <button type="button" className="btn btn-primary call-demo-btn" onClick={onRunDemo} disabled={demoRunning || busy}>
          <Play size={16} strokeWidth={1.75} aria-hidden="true" />
          {pitchMode ? t.startDemo : t.runDemo}
        </button>
        {!pitchMode && (
          <>
            <button type="button" className="icon-btn" onClick={onNewCall} aria-label={t.newCall} title={t.newCall}>
              <RotateCcw size={18} strokeWidth={1.75} aria-hidden="true" />
            </button>
            {onOpenMemory && (
              <button type="button" className="icon-btn" onClick={onOpenMemory} aria-label="Saved landmarks" title="Saved landmarks">
                <MapPin size={18} strokeWidth={1.75} aria-hidden="true" />
              </button>
            )}
            {onSOS && (
              <button type="button" className="icon-btn icon-btn-sos" onClick={onSOS} aria-label="Emergency SOS" title="Emergency SOS">
                <AlertTriangle size={18} strokeWidth={1.75} aria-hidden="true" />
              </button>
            )}
            {onOpenSettings && (
              <button type="button" className="icon-btn" onClick={onOpenSettings} aria-label="Settings" title="Settings">
                <Settings size={18} strokeWidth={1.75} aria-hidden="true" />
              </button>
            )}
          </>
        )}
      </div>
    </header>
  );
}
