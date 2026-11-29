import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Copy, ExternalLink, MapPin } from 'lucide-react';
import type { CallAlternative } from '../../api';
import type { LivePin } from './types';
import { confidenceLevel, confidencePercent, fmtDistance, formatDigipin } from './format';

export interface PinPopupStrings {
  sentToDriver: string;
  confirmLocation: string;
  notRight: string;
  secondPhone: string;
  linkPrivacy: string;
  copyDigipin: string;
  copied: string;
  confidence: string;
  confHigh: string;
  confMedium: string;
  confLow: string;
  alternativesTitle: string;
  dragHint: string;
}

export const DEFAULT_PIN_POPUP_STRINGS: PinPopupStrings = {
  sentToDriver: 'Sent to driver',
  confirmLocation: 'Confirm this location',
  notRight: 'Not right?',
  secondPhone: 'Use a real second phone',
  linkPrivacy: 'Anyone with this link can see this location.',
  copyDigipin: 'Copy DIGIPIN',
  copied: 'Copied',
  confidence: 'Confidence',
  confHigh: 'High',
  confMedium: 'Medium',
  confLow: 'Low',
  alternativesTitle: 'Did you mean',
  dragHint: 'Drag the pin to correct it.',
};

export interface PinPopupProps {
  pin: LivePin;
  alternatives: CallAlternative[];
  /** Disables actions while an utterance is in flight. */
  busy?: boolean;
  strings?: PinPopupStrings;
  onNotRight: () => void;
  onPickAlternative: (alt: CallAlternative) => void;
  onDriverLink?: () => void;
}

export function ConfidenceMeter({ value, s }: { value: number | null; s: PinPopupStrings }) {
  if (value == null) {
    return (
      <div className="pin-conf">
        <span className="pin-conf-text">{s.confidence}: —</span>
      </div>
    );
  }
  const pct = confidencePercent(value);
  const level = confidenceLevel(value);
  const label = level === 'high' ? s.confHigh : level === 'medium' ? s.confMedium : s.confLow;
  return (
    <div className={`pin-conf pin-conf-${level}`}>
      <span className="pin-conf-text">{s.confidence}: <strong>{label} {pct}%</strong></span>
      <span className="pin-conf-bar" aria-hidden="true">
        <span className="pin-conf-fill" style={{ width: `${pct}%` }} />
      </span>
    </div>
  );
}

export default function PinPopup({
  pin, alternatives, busy = false, strings = DEFAULT_PIN_POPUP_STRINGS,
  onNotRight, onPickAlternative, onDriverLink,
}: PinPopupProps) {
  const s = strings;
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const grouped = formatDigipin(pin.digipin);
  const handleCopy = useCallback(async () => {
    try { await navigator.clipboard?.writeText(grouped); } catch { /* clipboard blocked */ }
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 2000);
  }, [grouped]);

  const digits = grouped.split('-');

  return (
    <div className="pin-popup" aria-label="Pin details">
      <div className="pin-popup-head">
        <MapPin size={18} strokeWidth={1.75} aria-hidden="true" className="pin-popup-icon" />
        <div className="pin-popup-title">
          <div className="pin-popup-name">{pin.placeName || grouped}</div>
          {pin.relation && <div className="pin-popup-relation">{pin.relation.replace(/front_or_opposite/g, 'opposite').replace(/_/g, ' ')}</div>}
        </div>
      </div>

      <div className="pin-popup-digipin-row">
        <div className="pin-popup-digipin-block">
          <div className="pin-label">DIGIPIN</div>
          <div className="pin-digipin" aria-label={`DIGIPIN ${grouped.split('').join(' ')}`}>
            {digits.map((g, i) => (
              <span key={i} className="pin-digipin-group">{g}</span>
            ))}
          </div>
        </div>
        <button type="button" className="icon-btn" onClick={handleCopy} aria-label={copied ? s.copied : s.copyDigipin}>
          {copied ? <Check size={18} strokeWidth={1.75} aria-hidden="true" /> : <Copy size={18} strokeWidth={1.75} aria-hidden="true" />}
        </button>
      </div>

      <ConfidenceMeter value={pin.confidence} s={s} />

      <div className={`pin-popup-status${pin.confirmed ? ' sent' : ''}`}>
        {pin.confirmed ? s.sentToDriver : s.confirmLocation}
      </div>

      {alternatives.length > 0 && (
        <div className="pin-alts">
          <div className="pin-label">{s.alternativesTitle}</div>
          <div className="pin-alts-list">
            {alternatives.slice(0, 3).map((alt, i) => (
              <button
                type="button"
                key={`${alt.name}-${i}`}
                className="pin-alt-chip"
                disabled={busy}
                onClick={() => onPickAlternative(alt)}
              >
                <span className="pin-alt-name">{alt.name}</span>
                {fmtDistance(alt.distance_m) && <span className="pin-alt-dist">{fmtDistance(alt.distance_m)}</span>}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="pin-popup-actions">
        <button type="button" className="btn-quiet" onClick={onNotRight} disabled={busy}>{s.notRight}</button>
        {pin.confirmed && onDriverLink && (
          <button type="button" className="btn-quiet" onClick={onDriverLink}>
            <ExternalLink size={16} strokeWidth={1.75} aria-hidden="true" />
            {s.secondPhone}
          </button>
        )}
      </div>
      <p className="pin-popup-hint">{s.dragHint}</p>
      {pin.confirmed && <p className="pin-popup-hint">{s.linkPrivacy}</p>}
    </div>
  );
}
