// Shared language list for Live Translator (Feature 1) and TTS Translator
// (Feature 2). `name` is the English language name we pass to Ollama for
// translation; `code` is the ISO-ish short code; `flag` is a display emoji.
//
// `orpheusVoice: true` marks languages Groq Orpheus TTS can SPEAK (currently
// English only) — used to enable/disable the voice button in Feature 2.

export interface LanguageOption {
  code: string;
  name: string;   // English name passed to the translator model
  flag: string;
  orpheusVoice?: boolean;  // true = Orpheus can synthesize speech in this language
}

export const LANGUAGES: LanguageOption[] = [
  { code: 'en', name: 'English', flag: '🇬🇧', orpheusVoice: true },
  { code: 'es', name: 'Spanish', flag: '🇪🇸' },
  { code: 'fr', name: 'French', flag: '🇫🇷' },
  { code: 'de', name: 'German', flag: '🇩🇪' },
  { code: 'it', name: 'Italian', flag: '🇮🇹' },
  { code: 'pt', name: 'Portuguese', flag: '🇵🇹' },
  { code: 'nl', name: 'Dutch', flag: '🇳🇱' },
  { code: 'ru', name: 'Russian', flag: '🇷🇺' },
  { code: 'zh', name: 'Chinese', flag: '🇨🇳' },
  { code: 'ja', name: 'Japanese', flag: '🇯🇵' },
  { code: 'ko', name: 'Korean', flag: '🇰🇷' },
  { code: 'ar', name: 'Arabic', flag: '🇸🇦' },
  { code: 'hi', name: 'Hindi', flag: '🇮🇳' },
  { code: 'th', name: 'Thai', flag: '🇹🇭' },
  { code: 'vi', name: 'Vietnamese', flag: '🇻🇳' },
  { code: 'id', name: 'Indonesian', flag: '🇮🇩' },
  { code: 'tr', name: 'Turkish', flag: '🇹🇷' },
  { code: 'pl', name: 'Polish', flag: '🇵🇱' },
  { code: 'uk', name: 'Ukrainian', flag: '🇺🇦' },
  { code: 'tl', name: 'Filipino', flag: '🇵🇭' },
];

export function languageByCode(code: string): LanguageOption | undefined {
  return LANGUAGES.find(l => l.code === code);
}

// Orpheus TTS currently speaks English only. Helper for the voice-button gate.
export function canSpeak(code: string): boolean {
  return !!languageByCode(code)?.orpheusVoice;
}
