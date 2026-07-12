# Live Transcript AAI-6 Language Picker + Flag Fixes — Design

Date: 2026-07-12 · Branch: `feat/live-aai-multilingual` (off main)
Status: approved by user (scope: "AAI-6 only" for Live Transcript; "best national flag" for all 🌐 entries)

## Context

The dual-STT routing (AssemblyAI Universal-Streaming for en/es/fr/de/it/pt, chunked
Groq Whisper for everything else) already exists in `app/services/stt_routing.py`
and is live for the Live Translator and TTS Translator. The plain Live Transcript
mode is the gap: it is pinned to `universal-streaming-english` (.env) with no
language choice at all.

## A. Live Transcript language picker (AAI-6 only, no Whisper fallback)

**Backend — `app/routes/live.py`**
- New optional start-message field `transcript_lang_code`, honored when
  `coach_mode != "translator"`.
- If the code is in `TRANSLATOR_AAI_LANGS` and not `en`, pass
  `speech_model=universal-streaming-multilingual` to `AssemblyAIRealtimeSession`
  via the existing `aai_speech_model_for()` helper.
- Absent/invalid/unsupported codes → English default (backward compatible with
  old clients and the extension). No Whisper fallback in this mode by design.

**Frontend**
- `languages.ts`: export `AAI_LIVE_CODES = ['en','es','fr','de','it','pt']`.
- `LanguageSelect`: optional `codes` prop restricting the option list (no
  optgroups when restricted).
- `useLiveTranscription`: new `transcriptLangCode` start option; included in the
  resume-replay ref, `si_live_last_cfg` localStorage, and both `start` message
  send sites as `transcript_lang_code`.
- `LiveTranscription.tsx`: 6-language picker (default `en`) shown only when the
  AI mode is `off`; coach modes keep English.

**Caveat (accepted):** the AAI multilingual model auto-detects among the 6; the
picker selects the model, it does not pin the language.

## B. Flags

Replace all 12 🌐 entries in `frontend/src/lib/languages.ts`:
Bashkir 🇷🇺, Tatar 🇷🇺, Breton 🇫🇷, Occitan 🇫🇷, Basque 🇪🇸, Galician 🇪🇸,
Hawaiian 🇺🇸, Latin 🇻🇦, Sanskrit 🇮🇳, Tibetan 🇨🇳, Yiddish 🇮🇱.
(12th is the doc-comment convention line; Javanese already 🇮🇩.)

## Out of scope / unchanged

Billing, translator routing, WS auth/ticket flow, `.env`
(`ASSEMBLYAI_LIVE_MODEL` stays `universal-streaming-english`; overridden
per-session), coach behavior.

## Testing

- Unit: plain-mode start with `es` → multilingual speech model; `tl`/garbage/absent → default.
- Full pytest suite; `npm run build` with local API URL; local docker smoke +
  manual test steps for the user.
