import { ChevronDown, ChevronUp } from 'lucide-react';
import { useState } from 'react';
import type { Translations } from '../../i18n/translations';

export default function MapLegend({ t }: { t: Translations['call'] }) {
  const [open, setOpen] = useState(false);
  const entries = [
    ['customer', t.legendCustomer], ['driver', t.legendDriver], ['osm', t.legendOsm],
    ['community', t.legendCommunity], ['estimated', t.legendEstimated], ['route', t.legendRoute],
  ];
  return (
    <section className={`map-legend${open ? ' open' : ''}`} aria-label={t.mapLegend}>
      <button type="button" className="map-legend-toggle" onClick={() => setOpen(value => !value)} aria-expanded={open}>
        <span>{t.mapLegend}</span>
        {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronUp size={16} aria-hidden="true" />}
      </button>
      {open && (
        <ul>
          {entries.map(([kind, label]) => (
            <li key={kind}><span className={`map-legend-symbol ${kind}`} aria-hidden="true" />{label}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
