import { popularLanguages, otherLanguages } from '../../lib/languages';

// Shared language picker for Live Translator + TTS Translator. ONE component
// so the 99-language list is never maintained in two places.
//
// Native <select> on purpose: mobile browsers open their own searchable
// picker UI, and desktop native selects support type-ahead (focus the list
// and type "swa" → jumps to Swahili). Two optgroups keep 99 entries
// navigable: the curated "Popular" set on top, everything else A–Z.
interface LanguageSelectProps {
  value: string;
  onChange: (code: string) => void;
  disabled?: boolean;
  className?: string;
}

const DEFAULT_CLASS =
  'w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-md ' +
  'text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary/50';

export default function LanguageSelect({ value, onChange, disabled, className }: LanguageSelectProps) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
      className={className || DEFAULT_CLASS}
    >
      <optgroup label="Popular">
        {popularLanguages().map((l) => (
          <option key={l.code} value={l.code}>{l.flag} {l.name}</option>
        ))}
      </optgroup>
      <optgroup label="All languages (A–Z)">
        {otherLanguages().map((l) => (
          <option key={l.code} value={l.code}>{l.flag} {l.name}</option>
        ))}
      </optgroup>
    </select>
  );
}
