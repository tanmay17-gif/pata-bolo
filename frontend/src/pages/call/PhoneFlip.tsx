/** One phone, two faces. The hidden face is inert so focus and screen readers skip it. */
import { useRef, type PointerEvent, type ReactNode } from 'react';
import type { Party } from './types';

const SWIPE_PX = 70;

export default function PhoneFlip({
  active, customer, driver, onSwipe,
}: {
  active: Party;
  customer: ReactNode;
  driver: ReactNode;
  onSwipe: (to: Party) => void;
}) {
  const startX = useRef<number | null>(null);
  const down = (e: PointerEvent) => { startX.current = e.pointerType === 'touch' ? e.clientX : null; };
  const up = (e: PointerEvent) => {
    if (startX.current == null) return;
    if (Math.abs(e.clientX - startX.current) > SWIPE_PX) onSwipe(active === 'customer' ? 'driver' : 'customer');
    startX.current = null;
  };
  const face = (party: Party, content: ReactNode) => {
    const hidden = party !== active;
    return (
      <div
        className={`face face-${party}`}
        role="tabpanel"
        id={`call-panel-${party === 'customer' ? 'call' : 'driver'}`}
        aria-labelledby={`call-tab-${party === 'customer' ? 'call' : 'driver'}`}
        aria-hidden={hidden || undefined}
        {...(hidden ? { inert: '' } : {})}
      >
        {content}
      </div>
    );
  };
  return (
    <div className={`phone showing-${active}`} onPointerDown={down} onPointerUp={up}>
      <div className="phone-card">
        {face('customer', customer)}
        {face('driver', driver)}
      </div>
    </div>
  );
}
