import { useEffect, useRef, type ReactNode } from 'react';
import type { Bubble } from './types';
import { LANG_LABELS } from './format';

/**
 * Final utterances only (role=log announces additions). Interim recognition text is shown
 * separately and hidden from assistive tech so it is not read out while it changes.
 */
export default function Transcript({
  bubbles, interim, empty, label = 'Conversation', reducedMotion,
}: {
  bubbles: Bubble[];
  interim?: string;
  empty?: ReactNode;
  label?: string;
  reducedMotion?: boolean;
}) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Scroll only the transcript: scrollIntoView would also drag the flipped card's parents.
    const box = endRef.current?.parentElement;
    box?.scrollTo?.({ top: box.scrollHeight, behavior: reducedMotion ? 'auto' : 'smooth' });
  }, [bubbles.length, interim, reducedMotion]);

  return (
    <div className="transcript">
      <div className="transcript-log" role="log" aria-live="polite" aria-relevant="additions" aria-label={label}>
        {bubbles.length === 0 && empty}
        {bubbles.map(b => {
          const who = b.speaker === 'assistant'
            ? `Pata Bolo to ${b.to === 'driver' ? 'driver' : 'customer'}`
            : b.speaker === 'customer' ? 'Customer' : 'Driver';
          return (
            <div key={b.id} className={`bubble bubble-${b.speaker}${b.to ? ` to-${b.to}` : ''}`}>
              <div className="bubble-who">{who}</div>
              <div className="bubble-text" lang={b.lang}>{b.text}</div>
              <div className="bubble-meta">
                <span>{LANG_LABELS[b.lang]}</span>
                {b.intent && b.intent !== 'OTHER' && <span>{b.intent.toLowerCase().replace(/_/g, ' ')}</span>}
              </div>
            </div>
          );
        })}
      </div>
      {interim && <p className="transcript-interim" aria-hidden="true">{interim}</p>}
      <div ref={endRef} />
    </div>
  );
}
