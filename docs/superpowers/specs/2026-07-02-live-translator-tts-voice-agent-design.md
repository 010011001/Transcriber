# Design: Live Translator, TTS Translator & Voice Agent

**Date:** 2026-07-02
**Branch:** `feat/live-translator-tts-voice-agent`
**Status:** Approved design → implementation

## Goal
Add three AI features to SoundInked, reusing existing vendors only (AssemblyAI + Ollama + Groq — **no new API keys/vendors**). Build all three fully with unit tests into the **main local docker-compose** stack for local testing.

## Vendor / service decisions (verified 2026-07-02 against live docs)
- **Ollama** (Cloud key pool, free/no per-call cost) — translation + Voice Agent brain. `OllamaProcessor.translate(transcript, language)` and `_generate_with_model(model, ...)` already exist.
- **AssemblyAI streaming** ($0.15/hr, existing `/ws/live` relay path) — STT for Features 1 & 3.
- **Groq Whisper** large-v3 ($0.111/hr, existing batch path) — STT for Feature 2.
- **Groq Orpheus TTS** (`canopylabs/orpheus-v1-english`, $22/1M chars, **English voice ONLY**) — voice for Features 2 & 3. Uses the existing `groq` SDK + `GROQ_API_KEY` pool (`client.audio.speech.create`).
- **AssemblyAI has no standalone TTS**; its Voice Agent product is a sealed loop — NOT used. Feature 3 is a self-built pipeline.

## Cost anchor
1 paid credit ≈ $0.10, buys 30 min of live/batch. User pays ~$0.0033/min. Orpheus ≈ $0.02–0.03/min of speech.

---

## Feature 1 — Live Translator (4th live mode)

**UX:** New `translator` option beside Off/Interview/Sales/Discovery on the Live page. When selected, show **source** + **target** language dropdowns (flag list). No profile. As live transcript produces each *final* segment, translate it and show in the existing AI Assistant pane (source→target chips in header).

**Backend:**
- New `app/services/translator_service.py`, entry `maybe_translate_segment(websocket, text, session_id, source_lang, target_lang)`:
  - Fire-and-forget, never raises (mirrors `coach_service` discipline).
  - **NO cooldown** — translates every final segment.
  - Calls `OllamaProcessor().translate(text, target_lang)`. Easy pairs use light model implicitly via `translate`; a `_HARD_LANGS` set routes to heavy `gpt-oss` via `_generate_with_model` for quality.
  - Pushes `{type: "translation", source_text, translated_text, source_lang, target_lang, elapsed_seconds}` via a `_safe_send`-style wrapper.
- `app/routes/live.py`:
  - Parse `translator` in the start message: `source_lang`, `target_lang` fields (alongside `coach_mode`). Store on session.
  - In `on_final`, when `coach_mode == "translator"`, call `translator_service.maybe_translate_segment(...)` instead of the coach. Extend the `coach_mode in (...)` guard set.
  - `create_session` / session Redis hash: persist `translator_source`/`translator_target`.
- Billing: none extra — part of the live session credit.

**Frontend:**
- `types/assistant.ts`: add `'translator'` to `AssistantMode`.
- `LiveTranscription.tsx`: add Translator button; when active, render two `<select>` language pickers (from a shared `languages.ts` list w/ flag emoji + code + Ollama-friendly English name); pass `source_lang`/`target_lang` in the start payload.
- `useLiveTranscription.ts`: thread `source_lang`/`target_lang` through `start()`; handle `translation` envelope into a `translations` array (parallel to `suggestions`).
- AI pane: render translations (source line dim, translated line prominent) when mode=translator.
- Gate: same Pro `live_coach` access as other modes (consistent with existing lock).

---

## Feature 2 — TTS Translator (new tab)

**UX:** New page `/tts-translator`. User picks source + target language, **records a mic clip** (record → stop), which is sent to Groq Whisper (record-then-process, NOT live). Transcribed → translated → **text shown**. A **voice button** appears; enabled ONLY when target language is English (Orpheus limit) with a tooltip otherwise. Pressing it calls Orpheus, plays the WAV, and charges **0.1 credit**.

**Backend:**
- New `app/services/orpheus_service.py`: `synthesize(text, voice="troy") -> bytes` (WAV) via `groq` SDK `client.audio.speech.create(model="canopylabs/orpheus-v1-english", ...)`, key from the Groq pool (`acquire_key`/`report_429`). Char cap (`MAX_TTS_CHARS`, default 2000) to bound cost.
- New `app/routes/tts_translator.py` (prefix `/api/tts-translator`, behind `_origin_guard`, `require_auth`):
  - `POST /process` — multipart audio upload → Groq Whisper transcribe → detect/translate via Ollama → returns `{source_text, translated_text, source_lang, target_lang}`. Charged as a normal translation (reuse existing credit model: 0.5cr <30min etc. — but these clips are short, so effectively 0.5cr; gate on `get_available_credits`).
  - `POST /speak` — `{text, voice?}` → charge 0.1 credit (`consume_transcription_credit(amount=0.1)`) AFTER successful synth; returns WAV (`audio/wav`). Reject if target not English at the route level is a frontend guard; backend only has English model anyway.
- Register router in `app/main.py`.

**Frontend:**
- New `pages/TtsTranslator.tsx` + route in `App.tsx` + nav entry (AppLayout nav).
- `lib/ttsTranslator.ts` API client.
- MediaRecorder capture → blob → `/process`; show text; voice button (disabled when target≠en) → `/speak` → play returned WAV via an `<audio>`/AudioContext.
- Access gate: premium (basic/pro or trial) — consistent with paid features.

---

## Feature 3 — Voice Agent (new tab + `voice` profile mode)

**UX:** New page `/voice-agent`. User picks a `voice` profile (persona/context). Speaks → AssemblyAI streaming STT → on end-of-turn, Ollama `gpt-oss` generates a reply shaped by the profile knowledge + conversation history → Orpheus speaks it (English) → plays back. Conversation transcript shown. Self-built turn-taking via AssemblyAI end-of-turn.

**Backend:**
- DB migration `db/migrations/15_voice_profile_mode.sql`: expand `assistant_profiles.mode` CHECK to include `'voice'` (and the section CHECK if a new section is needed; reuse existing sections — `about_me`, `experience`, `free_text`, etc.). Idempotent.
- `app/routes/assistant.py`: add `'voice'` to `VALID_MODES` + `ProfileCreate.mode` Literal. Add `voice` → sections mapping (reuse interview-like sections).
- New WS route `app/routes/voice_agent.py` `/ws/voice-agent` (parallels `/ws/live`):
  - Auth via token (same `decode_token` before-accept pattern).
  - Start message: `{type:"start", profile_id}`. Load profile knowledge.
  - Reuse `AssemblyAIRealtimeSession` for STT. On each final turn: build prompt (profile knowledge + rolling history) → `OllamaProcessor._generate_with_model(gpt-oss, ...)` → `orpheus_service.synthesize` → send `{type:"agent_reply", text}` + stream/deliver audio (base64 WAV in a `{type:"agent_audio"}` message) to the browser.
  - Turn-taking: AssemblyAI end-of-turn triggers a reply; ignore empty/very-short turns; simple "one reply per user turn" guard (no barge-in v1).
  - Billing: premium (Pro) gate; meter voice-agent minutes — implement `VOICE_AGENT_MIN_PER_CREDIT` (env, default 10) charged per elapsed interval like live; flag rate as configurable/TBD.
- Register router in `app/main.py`.

**Frontend:**
- New `pages/VoiceAgent.tsx` + route + nav entry.
- `hooks/useVoiceAgent.ts`: mic capture (PCM16 worklet, reuse the live worklet), WS to `/ws/voice-agent`, play `agent_audio` replies, render conversation.
- Profile selector filtered to `mode === 'voice'`.
- `types/assistant.ts`: add `'voice'` to `ProfileMode`, `MODE_LABELS`, `SECTIONS_BY_MODE`.
- Gate: Pro-only (premium tier), lock UI like live coach.

**Accepted tradeoffs (explicit):** ~4–6s/turn latency; English voice only; self-built turn detection (no interruption handling in v1).

---

## Config additions (`app/config/__init__.py` + `.env.example`)
- `GROQ_ORPHEUS_MODEL` = `canopylabs/orpheus-v1-english`
- `GROQ_ORPHEUS_VOICE` = `troy`
- `TTS_PRESS_CREDIT_COST` = `0.1`
- `MAX_TTS_CHARS` = `2000`
- `VOICE_AGENT_MIN_PER_CREDIT` = `10` (configurable; TBD final)
- `VOICE_AGENT_MODEL` = `settings.OLLAMA_MODEL` (gpt-oss)

## Testing
- **Unit (pytest + fakeredis):**
  - `test_translator_service.py` — translate called per segment, no cooldown, envelope shape, never raises.
  - `test_orpheus_service.py` — synth calls Groq with right model, char cap, key acquire/release.
  - `test_tts_translator_routes.py` — `/process` translate + credit gate; `/speak` charges 0.1cr, insufficient-credit 402, idempotency, mocked supabase/groq.
  - `test_voice_agent.py` — orchestrator: turn → prompt build (profile injected) → ollama → orpheus; empty-turn ignored; premium gate.
  - `test_voice_profile_mode.py` — `voice` accepted in ProfileCreate; sections mapping.
- **Frontend:** `npm run build` + `tsc` type-check clean.
- **Smoke:** python import of all new modules; route registration assert; `docker compose up` health; WS handshake sanity for `/ws/voice-agent`.

## Non-goals (YAGNI)
- No multilingual TTS (Orpheus English-only accepted).
- No barge-in/interruption in Voice Agent v1.
- No true streaming Whisper for Feature 2 (record-then-process).
- No new payment packs; reuse existing credit model + 0.1cr TTS press.
- No changes to existing Interview/Sales/Discovery behavior.

## Reused code (grounding)
- `app/routes/live.py:266` coach hook (extend guard for `translator`).
- `app/services/ollama_processor.py:397` `translate`, `:191` `_generate_with_model`.
- `app/services/groq_key_pool.py:92` `acquire_key`, `:147` `report_429`.
- `app/services/user_service.py:111` `get_available_credits`, `:273` `consume_transcription_credit`.
- `app/services/assemblyai_service.py` `AssemblyAIRealtimeSession`.
- `app/main.py:204-229` router registration block.
- `frontend/src/App.tsx:94-170` route table; nav in AppLayout.
