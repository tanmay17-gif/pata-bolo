import { useRef, type KeyboardEvent } from 'react';
import type { Tab } from './types';

export interface TabDef { id: Tab; label: string }

/** WAI-ARIA tabs with roving tabindex and automatic activation (arrows, Home, End). */
export default function Tabs({
  tabs, active, onSelect, label, idPrefix = 'call',
}: {
  tabs: TabDef[];
  active: Tab;
  onSelect: (t: Tab) => void;
  label: string;
  idPrefix?: string;
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const activeIdx = Math.max(0, tabs.findIndex(t => t.id === active));

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, idx: number) => {
    let next = -1;
    if (e.key === 'ArrowRight') next = (idx + 1) % tabs.length;
    else if (e.key === 'ArrowLeft') next = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    onSelect(tabs[next].id);
    refs.current[next]?.focus();
  };

  return (
    <div className="call-tabs" role="tablist" aria-label={label}>
      {tabs.map((t, i) => {
        const selected = i === activeIdx;
        return (
          <button
            key={t.id}
            ref={el => { refs.current[i] = el; }}
            type="button"
            role="tab"
            id={`${idPrefix}-tab-${t.id}`}
            aria-controls={`${idPrefix}-panel-${t.id}`}
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            className={`call-tab${selected ? ' active' : ''}`}
            onClick={() => onSelect(t.id)}
            onKeyDown={e => onKeyDown(e, i)}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
}
