# Coaching-Tips Layer + Richer, Human-Sounding Answers

**Date:** 2026-06-21
**Status:** Approved
**Branch:** `feat/coaching-tips-layer`

## Problem

The live AI assistant (interview / sales / discovery modes in
`app/services/coach_service.py`) generates the words the user reads aloud
during a call. Today it draws **only** from the user's own profile knowledge
(`assistant_knowledge`). Two gaps:

1. It has no awareness of general *technique* — how good interviewers /
   salespeople / consultants actually phrase and structure answers.
2. Answers can read as generic / "AI-generated" rather than like a real
   person talking under pressure.

The user wants the assistant to get more "versed" by learning daily from
**public URL content** (interview tips, sales tips, client-closing tips) —
never from any user's personal transcripts — and wants answers that are
**rich and do not look AI-generated**.

## Design decisions (locked with user)

| Decision | Choice |
|----------|--------|
| How tips are used | **Style/technique layer only** — tips shape *how* the AI phrases answers; the AI still states facts ONLY from the user's profile. Preserves the no-hallucination guarantee. |
| Pipeline | **Curated URL list → distill → store**, run daily via Celery beat. |
| Source scope | **Public URLs/feeds only.** Never reads any user's transcripts. |
| Source storage | **Config file in repo** (`app/config/coaching_sources.json`). Versioned, auditable. |
| Source type | **YouTube/podcast URLs** — reuses the existing Groq Whisper URL-transcription pipeline. |
| Answer quality | **Stronger prompts + explicit anti-AI-tell rules**, keep the light `ministral-3:8b` model so latency stays ~1-2s. |

## Architecture

### Part A — Daily coaching-tips pipeline

- **`app/config/coaching_sources.json`** (new): `{ "interview": [urls], "sales": [urls], "discovery": [urls] }`. Seeded with starter coaching URLs; user swaps anytime. Editing requires redeploy (acceptable — the list rarely changes).
- **`app/services/coaching_tips_service.py`** (new):
  - `refresh_all()` — per category: transcribe each URL via the existing Groq Whisper URL pipeline, concatenate, then ONE heavy `gpt-oss:120b-cloud` Ollama call distills into 6-10 short imperative **technique** tips (not facts). Writes JSON to Redis `coaching:tips:{category}` (no TTL; refreshed daily). Per-URL try/except so one bad URL doesn't kill the batch. If distill fails, keep previous Redis tips (never wipe to empty).
  - `get_tips(category) -> list[str]` — fast Redis read for the live path. Returns `[]` on miss/error.
- **`app/celery_app.py`** — new beat schedule entry `refresh-coaching-tips`, daily 06:00 UTC, plus a task wrapper that calls `refresh_all()`.

### Part B — Live integration (latency-safe)

In `app/services/coach_service.py`:
- Read `coaching:tips:{mode}` from Redis (sub-ms, no DB) alongside the existing `_get_knowledge` profile fetch.
- Each mode's `build_prompt` gains a **"Technique reminders (style guidance, not facts)"** block in the SYSTEM prompt, placed ABOVE the existing `"use ONLY provided knowledge"` rule so technique never overrides factual grounding.
- Wrapped in try/except → `[]` on any failure → degrades to exactly today's behavior.

### Part C — Richer, non-AI-sounding answers

Rewrite the 3 mode system prompts (`_interview_prompt`, `_sales_prompt`,
`_discovery_prompt`) to add a shared **anti-AI-tell** constant (sibling to the
existing `_ANTI_INJECTION`):
- Ban AI tells / filler: "As an AI", "Furthermore", "Moreover", "In conclusion",
  "I'm excited to", "leverage", "utilize", "delve", "robust", "seamless".
- Demand: concrete specifics from the profile, varied sentence length,
  contractions, first-person, the way a real person actually talks.
- Keep `ministral-3:8b`; bump `num_predict` modestly if the 2-4 sentence
  answers need room.

## Data flow

```
daily beat (06:00) → transcribe URLs (Groq) → heavy Ollama distill
                   → Redis coaching:tips:{category}

live final segment → trigger (regex) → cooldown
                   → _get_knowledge (profile facts) + get_tips (Redis)
                   → build_prompt (facts + technique tips + anti-AI rules)
                   → light Ollama → WebSocket push
```

## Error handling

- **Beat job:** per-URL try/except; distill failure keeps previous tips; never wipes to empty.
- **Live path:** tips read try/except → `[]`. Zero new failure modes on the latency-critical path. If tips empty, prompt == today's prompt (backward-compatible).

## Testing

- **Unit (fakeredis, mirrors `tests/unit/`):** distiller caps/parses tips; `get_tips` returns `[]` on miss; prompt builders include tips + anti-AI block when tips present, omit cleanly when absent.
- **Smoke test (explicit user ask):** run each mode's prompt builder end-to-end against the real light model with a sample profile + sample tips; print generated answers; verify they read rich and human (no AI tells, concrete, natural). Show actual output to user.

## Files touched

1. `app/config/coaching_sources.json` (new)
2. `app/services/coaching_tips_service.py` (new)
3. `app/celery_app.py` (beat entry + task wrapper)
4. `app/services/coach_service.py` (tips read + prompt rewrites + anti-AI constant)
5. `tests/unit/test_coaching_tips.py` (new)

## Out of scope (YAGNI)

- Admin UI for editing sources (config file is enough for launch).
- DB audit table for tips (Redis is sufficient; can add later).
- Heavier live model / two-tier "expand" button (rejected — latency risk).
- Mining users' personal transcripts (explicitly excluded).
```
