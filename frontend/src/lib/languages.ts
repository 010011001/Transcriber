// Shared language list for Live Translator (Feature 1) and TTS Translator
// (Feature 2). `name` is the English language name we pass to Ollama for
// translation; `code` is the ISO-639-1-ish code Groq Whisper accepts; `flag`
// is a display emoji.
//
// Covers all 100 codes Groq's whisper-large-v3 actually accepts (verified
// 2026-07-28 against the API's own rejection message, which lists its full
// allow-list). Two corrections from that check:
//   - Javanese was 'jw' (the code OpenAI's own Whisper tokenizer uses) but
//     Groq's hosted API rejects it with HTTP 400 and wants 'jv' instead — so
//     every Javanese Live/TTS Translator session was silently capturing
//     NOTHING (the failure is swallowed; the UI just never updates). Fixed.
//   - Cantonese ('yue') was missing entirely — Groq supports it, we didn't
//     offer it. Added below.
// If Groq ever changes their allow-list, the failure mode is the same as the
// Javanese bug: a session that connects fine and captures zero text, with no
// error surfaced. Re-run the check (any code + language=<code> against
// /openai/v1/audio/transcriptions) after a Groq API upgrade.
//
// Flag convention: one representative national flag per language where a
// natural association exists (the convention major locale pickers use — e.g.
// Swahili 🇰🇪, Arabic 🇸🇦). Regional/historical languages use the flag of
// their main present-day region (Basque 🇪🇸, Breton 🇫🇷, Latin 🇻🇦, Sanskrit
// 🇮🇳, …) so every entry shows a flag.
//
// `orpheusVoice: true` marks languages Groq Orpheus TTS can SPEAK (currently
// English only) — used to enable/disable the voice button in Feature 2.

export interface LanguageOption {
  code: string;
  name: string;   // English name passed to the translator model
  flag: string;
  orpheusVoice?: boolean;  // true = Orpheus can synthesize speech in this language
}

// The most-used languages, surfaced at the top of pickers (original curated
// set). Order matters — it's the display order of the "Popular" group.
export const POPULAR_CODES: string[] = [
  'en', 'es', 'fr', 'de', 'it', 'pt', 'nl', 'ru', 'zh', 'ja',
  'ko', 'ar', 'hi', 'th', 'vi', 'id', 'tr', 'pl', 'uk', 'tl',
];

// Full Whisper-supported list, alphabetical by English name.
export const LANGUAGES: LanguageOption[] = [
  { code: 'af', name: 'Afrikaans', flag: '🇿🇦' },
  { code: 'sq', name: 'Albanian', flag: '🇦🇱' },
  { code: 'am', name: 'Amharic', flag: '🇪🇹' },
  { code: 'ar', name: 'Arabic', flag: '🇸🇦' },
  { code: 'hy', name: 'Armenian', flag: '🇦🇲' },
  { code: 'as', name: 'Assamese', flag: '🇮🇳' },
  { code: 'az', name: 'Azerbaijani', flag: '🇦🇿' },
  { code: 'ba', name: 'Bashkir', flag: '🇷🇺' },
  { code: 'eu', name: 'Basque', flag: '🇪🇸' },
  { code: 'be', name: 'Belarusian', flag: '🇧🇾' },
  { code: 'bn', name: 'Bengali', flag: '🇧🇩' },
  { code: 'bs', name: 'Bosnian', flag: '🇧🇦' },
  { code: 'br', name: 'Breton', flag: '🇫🇷' },
  { code: 'bg', name: 'Bulgarian', flag: '🇧🇬' },
  { code: 'my', name: 'Burmese', flag: '🇲🇲' },
  { code: 'yue', name: 'Cantonese', flag: '🇭🇰' },
  { code: 'ca', name: 'Catalan', flag: '🇦🇩' },
  { code: 'zh', name: 'Chinese', flag: '🇨🇳' },
  { code: 'hr', name: 'Croatian', flag: '🇭🇷' },
  { code: 'cs', name: 'Czech', flag: '🇨🇿' },
  { code: 'da', name: 'Danish', flag: '🇩🇰' },
  { code: 'nl', name: 'Dutch', flag: '🇳🇱' },
  { code: 'en', name: 'English', flag: '🇬🇧', orpheusVoice: true },
  { code: 'et', name: 'Estonian', flag: '🇪🇪' },
  { code: 'fo', name: 'Faroese', flag: '🇫🇴' },
  { code: 'tl', name: 'Filipino', flag: '🇵🇭' },
  { code: 'fi', name: 'Finnish', flag: '🇫🇮' },
  { code: 'fr', name: 'French', flag: '🇫🇷' },
  { code: 'gl', name: 'Galician', flag: '🇪🇸' },
  { code: 'ka', name: 'Georgian', flag: '🇬🇪' },
  { code: 'de', name: 'German', flag: '🇩🇪' },
  { code: 'el', name: 'Greek', flag: '🇬🇷' },
  { code: 'gu', name: 'Gujarati', flag: '🇮🇳' },
  { code: 'ht', name: 'Haitian Creole', flag: '🇭🇹' },
  { code: 'ha', name: 'Hausa', flag: '🇳🇬' },
  { code: 'haw', name: 'Hawaiian', flag: '🇺🇸' },
  { code: 'he', name: 'Hebrew', flag: '🇮🇱' },
  { code: 'hi', name: 'Hindi', flag: '🇮🇳' },
  { code: 'hu', name: 'Hungarian', flag: '🇭🇺' },
  { code: 'is', name: 'Icelandic', flag: '🇮🇸' },
  { code: 'id', name: 'Indonesian', flag: '🇮🇩' },
  { code: 'it', name: 'Italian', flag: '🇮🇹' },
  { code: 'ja', name: 'Japanese', flag: '🇯🇵' },
  { code: 'jv', name: 'Javanese', flag: '🇮🇩' },
  { code: 'kn', name: 'Kannada', flag: '🇮🇳' },
  { code: 'kk', name: 'Kazakh', flag: '🇰🇿' },
  { code: 'km', name: 'Khmer', flag: '🇰🇭' },
  { code: 'ko', name: 'Korean', flag: '🇰🇷' },
  { code: 'lo', name: 'Lao', flag: '🇱🇦' },
  { code: 'la', name: 'Latin', flag: '🇻🇦' },
  { code: 'lv', name: 'Latvian', flag: '🇱🇻' },
  { code: 'ln', name: 'Lingala', flag: '🇨🇩' },
  { code: 'lt', name: 'Lithuanian', flag: '🇱🇹' },
  { code: 'lb', name: 'Luxembourgish', flag: '🇱🇺' },
  { code: 'mk', name: 'Macedonian', flag: '🇲🇰' },
  { code: 'mg', name: 'Malagasy', flag: '🇲🇬' },
  { code: 'ms', name: 'Malay', flag: '🇲🇾' },
  { code: 'ml', name: 'Malayalam', flag: '🇮🇳' },
  { code: 'mt', name: 'Maltese', flag: '🇲🇹' },
  { code: 'mi', name: 'Māori', flag: '🇳🇿' },
  { code: 'mr', name: 'Marathi', flag: '🇮🇳' },
  { code: 'mn', name: 'Mongolian', flag: '🇲🇳' },
  { code: 'ne', name: 'Nepali', flag: '🇳🇵' },
  { code: 'no', name: 'Norwegian', flag: '🇳🇴' },
  { code: 'nn', name: 'Norwegian Nynorsk', flag: '🇳🇴' },
  { code: 'oc', name: 'Occitan', flag: '🇫🇷' },
  { code: 'ps', name: 'Pashto', flag: '🇦🇫' },
  { code: 'fa', name: 'Persian', flag: '🇮🇷' },
  { code: 'pl', name: 'Polish', flag: '🇵🇱' },
  { code: 'pt', name: 'Portuguese', flag: '🇵🇹' },
  { code: 'pa', name: 'Punjabi', flag: '🇮🇳' },
  { code: 'ro', name: 'Romanian', flag: '🇷🇴' },
  { code: 'ru', name: 'Russian', flag: '🇷🇺' },
  { code: 'sa', name: 'Sanskrit', flag: '🇮🇳' },
  { code: 'sr', name: 'Serbian', flag: '🇷🇸' },
  { code: 'sn', name: 'Shona', flag: '🇿🇼' },
  { code: 'sd', name: 'Sindhi', flag: '🇵🇰' },
  { code: 'si', name: 'Sinhala', flag: '🇱🇰' },
  { code: 'sk', name: 'Slovak', flag: '🇸🇰' },
  { code: 'sl', name: 'Slovenian', flag: '🇸🇮' },
  { code: 'so', name: 'Somali', flag: '🇸🇴' },
  { code: 'es', name: 'Spanish', flag: '🇪🇸' },
  { code: 'su', name: 'Sundanese', flag: '🇮🇩' },
  { code: 'sw', name: 'Swahili', flag: '🇰🇪' },
  { code: 'sv', name: 'Swedish', flag: '🇸🇪' },
  { code: 'tg', name: 'Tajik', flag: '🇹🇯' },
  { code: 'ta', name: 'Tamil', flag: '🇮🇳' },
  { code: 'tt', name: 'Tatar', flag: '🇷🇺' },
  { code: 'te', name: 'Telugu', flag: '🇮🇳' },
  { code: 'th', name: 'Thai', flag: '🇹🇭' },
  { code: 'bo', name: 'Tibetan', flag: '🇨🇳' },
  { code: 'tr', name: 'Turkish', flag: '🇹🇷' },
  { code: 'tk', name: 'Turkmen', flag: '🇹🇲' },
  { code: 'uk', name: 'Ukrainian', flag: '🇺🇦' },
  { code: 'ur', name: 'Urdu', flag: '🇵🇰' },
  { code: 'uz', name: 'Uzbek', flag: '🇺🇿' },
  { code: 'vi', name: 'Vietnamese', flag: '🇻🇳' },
  { code: 'cy', name: 'Welsh', flag: '🏴󠁧󠁢󠁷󠁬󠁳󠁿' },
  { code: 'yi', name: 'Yiddish', flag: '🇮🇱' },
  { code: 'yo', name: 'Yoruba', flag: '🇳🇬' },
];

export function languageByCode(code: string): LanguageOption | undefined {
  return LANGUAGES.find(l => l.code === code);
}

// Picker grouping: "Popular" on top (curated order), everything else A–Z.
export function popularLanguages(): LanguageOption[] {
  return POPULAR_CODES
    .map(languageByCode)
    .filter((l): l is LanguageOption => !!l);
}

export function otherLanguages(): LanguageOption[] {
  return LANGUAGES.filter(l => !POPULAR_CODES.includes(l.code));
}

// Languages AssemblyAI Universal-Streaming (multilingual) can stream for the
// plain Live Transcript mode. Keep in sync with TRANSLATOR_AAI_LANGS in
// app/services/stt_routing.py — the backend silently falls back to English
// for anything outside this set.
export const AAI_LIVE_CODES = ['en', 'es', 'fr', 'de', 'it', 'pt'];

export function aaiLiveLanguages(): LanguageOption[] {
  return AAI_LIVE_CODES
    .map(languageByCode)
    .filter((l): l is LanguageOption => !!l);
}

// Orpheus TTS currently speaks English only. Helper for the voice-button gate.
export function canSpeak(code: string): boolean {
  return !!languageByCode(code)?.orpheusVoice;
}

// The 6 Orpheus voices (canopylabs/orpheus-v1-english — all same price).
// Keep in sync with ORPHEUS_VOICES in app/services/orpheus_service.py.
export const ORPHEUS_VOICES = [
  { id: 'autumn', label: 'Autumn (female)' },
  { id: 'diana', label: 'Diana (female)' },
  { id: 'hannah', label: 'Hannah (female)' },
  { id: 'austin', label: 'Austin (male)' },
  { id: 'daniel', label: 'Daniel (male)' },
  { id: 'troy', label: 'Troy (male)' },
] as const;
export const DEFAULT_ORPHEUS_VOICE = 'troy';
