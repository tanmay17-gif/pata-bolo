import { useEffect, useState } from 'react';
import type { Announcement } from './callReducer';

export const ANNOUNCE_DEBOUNCE_MS = 300;

/** The page's single status announcer; bursts of updates collapse into the last one. */
export default function Announcer({ announcement }: { announcement: Announcement | null }) {
  const [text, setText] = useState('');
  useEffect(() => {
    if (!announcement) return;
    const t = setTimeout(() => setText(announcement.text), ANNOUNCE_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [announcement?.id]);
  return (
    <div role="status" aria-atomic="true" className="sr-only" data-testid="call-announcer">
      {text}
    </div>
  );
}
