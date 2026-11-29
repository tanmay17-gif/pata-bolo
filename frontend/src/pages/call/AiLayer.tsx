/** The layer between the two phones: the current turn as a timeline, with real values only. */
import { Check, Database, Ear, MapPin, MessageCircleQuestion, ScanSearch, Send, Sparkles } from 'lucide-react';
import type { LandmarkEstimate } from '../../api';
import type { Translations } from '../../i18n/translations';
import type { CallState } from './callReducer';
import { buildTimeline, type StepKey } from './timeline';

const ICONS: Record<StepKey, typeof Ear> = {
  heard: Ear, understood: Sparkles, found: ScanSearch, asked: MessageCircleQuestion,
  pinned: MapPin, sent: Send, learned: Database,
};

export default function AiLayer({
  state, t, onForget, onFocus,
}: {
  state: CallState;
  t: Translations['call'];
  onForget?: () => void;
  onFocus: (lat: number, lng: number) => void;
}) {
  const lines = buildTimeline(state, t);
  const estimate: LandmarkEstimate | undefined = state.landmarkEstimates.slice(-1)[0];

  return (
    <section className="ai-layer" aria-label={t.layerTitle}>
      <header className="ai-head">
        <h2>{t.layerTitle}</h2>
        <p>{t.layerSub}</p>
      </header>
      <ol className="timeline">
        {lines.map(line => {
          const Icon = line.status === 'done' ? Check : ICONS[line.key];
          return (
            <li key={line.key} className={`line line-${line.status}`} data-step={line.key}>
              <span className="line-icon" aria-hidden="true"><Icon size={16} strokeWidth={2} /></span>
              <div className="line-body">
                <div className="line-label">
                  <span>{line.label}</span>
                  {line.detail && <span className="line-detail">{line.detail}</span>}
                </div>
                {line.text && <p className="line-text" lang={line.lang}>{line.text}</p>}
                {line.source && <span className={`source source-${line.source.kind}`}>{line.source.label}</span>}
                {line.key === 'learned' && estimate && (
                  <button type="button" className="link-btn" onClick={() => onFocus(estimate.lat, estimate.lng)}>{t.showOnMap}</button>
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {state.learnNote && <p className="ai-note">{state.learnNote}</p>}
      {onForget && <button type="button" className="link-btn ai-forget" onClick={onForget}>{t.forgetData}</button>}
    </section>
  );
}
