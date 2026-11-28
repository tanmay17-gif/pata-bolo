import { Pause, Play } from 'lucide-react';
import type { ReplayEvent } from './types';

export default function ReplayBar({
  events, idx, speed, replaying, onToggle, onSeek, onSpeed,
}: {
  events: ReplayEvent[];
  idx: number;
  speed: 1 | 2;
  replaying: boolean;
  onToggle: () => void;
  onSeek: (idx: number) => void;
  onSpeed: () => void;
}) {
  if (events.length === 0) return null;
  const current = events[Math.min(idx, events.length - 1)];
  return (
    <div className="replay-bar">
      <button type="button" className="icon-btn" onClick={onToggle} aria-label={replaying ? 'Pause replay' : 'Play replay'}>
        {replaying ? <Pause size={18} strokeWidth={1.75} aria-hidden="true" /> : <Play size={18} strokeWidth={1.75} aria-hidden="true" />}
      </button>
      <input
        type="range"
        min={0}
        max={Math.max(0, events.length - 1)}
        value={Math.min(idx, events.length - 1)}
        onChange={e => onSeek(Number(e.target.value))}
        className="replay-scrubber"
        aria-label="Call replay timeline"
        aria-valuetext={`Event ${idx + 1} of ${events.length}: ${current?.text ?? ''}`}
      />
      <button type="button" className="btn-quiet replay-speed" onClick={onSpeed} aria-label={`Playback speed ${speed}x`}>
        {speed}×
      </button>
      {current && (
        <p className="replay-caption">
          {idx + 1}/{events.length} · {current.intent?.toLowerCase().replace(/_/g, ' ') ?? ''} · {current.text}
        </p>
      )}
    </div>
  );
}
