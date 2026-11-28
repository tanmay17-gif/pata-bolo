import type { Lang } from '../../i18n/translations';
import { LANGS, LANG_LABELS } from './format';

export default function LangSelect({
  value, onChange, label, dark = false,
}: {
  value: Lang;
  onChange: (l: Lang) => void;
  label: string;
  dark?: boolean;
}) {
  return (
    <select
      className={`lang-select${dark ? ' dark' : ''}`}
      value={value}
      onChange={e => onChange(e.target.value as Lang)}
      aria-label={label}
    >
      {LANGS.map(l => <option key={l} value={l}>{LANG_LABELS[l]}</option>)}
    </select>
  );
}
