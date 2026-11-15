"""Application configuration settings."""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Application settings loaded from environment variables."""

    # "production" disables /docs, /redoc, /openapi.json. Anything else (e.g. "development") leaves them on.
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "production")
    KNOWLEDGE_LIBRARY_ENABLED: bool = os.getenv('KNOWLEDGE_LIBRARY_ENABLED', 'true').lower() == 'true'
    ASSISTANT_VOICE_ENABLED: bool = os.getenv('ASSISTANT_VOICE_ENABLED', 'false').lower() == 'true'

    # Browser origins allowed to make credentialed / state-changing requests.
    # Single source of truth for BOTH the CORS allow-list (app/main.py) and the
    # Origin-enforcement dependency (app/middleware/auth.enforce_browser_origin).
    # In production only the real domains are accepted; in dev we also accept
    # localhost so local browser testing against a dev backend works. A forged
    # localhost Origin can never impersonate https://soundinked.com in prod.
    #
    # Auto-detection: we treat the deployment as "local" — and add dev origins
    # — if ANY of these are true:
    #   - HOST is bound to localhost / 127.0.0.1
    #   - Supabase URL points to a localhost URL (local Supabase container)
    #   - ENVIRONMENT is set to something other than "production"
    # In a real prod deploy behind a public hostname the auto-detection never
    # fires (HOST=0.0.0.0, SUPABASE_URL=https://*.supabase.co), so prod is
    # unchanged. This means a dev running against the api on localhost:8002
    # doesn't need to edit `.env` to get past the CSRF gate.
    _PROD_ORIGINS = (
        "https://soundinked.com",
        "https://www.soundinked.com",
    )
    _DEV_ORIGINS = (
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
        "http://localhost:8002",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
        "http://127.0.0.1:8002",
    )
    # Built lazily in __init__ so we can read HOST and SUPABASE_URL from env.
    ALLOWED_ORIGINS: tuple = ()  # populated in __init__

    # Redis configuration for Celery
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB: int = int(os.getenv("REDIS_DB", "0"))
    REDIS_URL: str = os.getenv("REDIS_URL", f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}")

    # Celery configuration
    CELERY_BROKER_URL: str = os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0")
    CELERY_RESULT_BACKEND: str = os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/0")

    # LLM transport. Codex runs on the host, outside the application containers.
    # Keep Ollama available for rollback; activation is an explicit env change.
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "ollama")
    CODEX_MODEL: str = os.getenv("CODEX_MODEL", "gpt-6-luna")
    CODEX_BIN: str = os.getenv("CODEX_BIN", "codex")
    CODEX_WORKER_SOCKET: str = os.getenv("CODEX_WORKER_SOCKET", "./uploads/codex-worker.sock")
    CODEX_LIVE_TIMEOUT_SECONDS: float = float(os.getenv("CODEX_LIVE_TIMEOUT_SECONDS", "45"))
    CODEX_BATCH_TIMEOUT_SECONDS: float = float(os.getenv("CODEX_BATCH_TIMEOUT_SECONDS", "240"))
    CODEX_RUNNER: str = os.getenv("CODEX_RUNNER", "pool")
    CODEX_BATCH_MIN_WORKERS: int = int(os.getenv("CODEX_BATCH_MIN_WORKERS", "2"))
    CODEX_BATCH_MAX_WORKERS: int = int(os.getenv("CODEX_BATCH_MAX_WORKERS", "8"))
    CODEX_LIVE_WORKERS: int = int(os.getenv("CODEX_LIVE_WORKERS", "1"))
    CODEX_POOL_IDLE_SECONDS: float = float(os.getenv("CODEX_POOL_IDLE_SECONDS", "120"))
    CODEX_POOL_MIN_AVAILABLE_MB: int = int(os.getenv("CODEX_POOL_MIN_AVAILABLE_MB", "2048"))
    CODEX_QUEUE_MAX_JOBS: int = int(os.getenv("CODEX_QUEUE_MAX_JOBS", "100"))
    CODEX_QUEUE_REDIS_URL: str = os.getenv("CODEX_QUEUE_REDIS_URL", "")
    CODEX_QUEUE_PREFIX: str = os.getenv("CODEX_QUEUE_PREFIX", "codex:jobs:v1:")

    # Ollama cloud API (key pool managed by ollama_key_pool.py)
    # Ollama model (used for all processing: summarise, synthesis cards, chat, etc.)
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "gpt-oss:120b-cloud")

    # Light, fast Ollama cloud model used ONLY by the real-time interview
    # assistant (coach_service). The interview AI generates the answer the
    # user reads aloud, so latency is critical — a small instruct model
    # answers in ~1s vs 5-15s for the heavy summary model. This must NOT
    # be used for AI Studio summaries/synthesis (those stay on OLLAMA_MODEL).
    # 2026-07-28: was ministral-3:8b, which Ollama RETIRED on 2026-07-15. Every
    # coaching call had failed silently since — _call_ollama_sync swallows the
    # error and returns None, so users simply saw no suggestions for 13 days.
    # See _coaching_model_alive in hermes/sentry/checks.py, added so a retirement
    # pages instead of quietly deleting a paid feature.
    #
    # gemma4:31b chosen on measurement, not vibes (2026-07-28, 5 runs each):
    #   gemma4:31b          1.0s median · 5/5 answered · 39 words · 0 fabrications
    #   gpt-oss:20b         2.3s        · 0/5 answered — see below
    #   nemotron-3-nano:30b 1.5s        · 0/5 answered — see below
    # The gpt-oss/nemotron families are REASONING models: their thinking is
    # billed against num_predict, so the coach's tight 160-token budget is spent
    # before a single visible word is emitted. A non-reasoning model is the
    # right tool for a latency-critical, short-answer job.
    OLLAMA_INTERVIEW_MODEL: str = os.getenv("OLLAMA_INTERVIEW_MODEL", "gemma4:31b")

    # Ollama cloud key pool rate limits
    OLLAMA_RPM_LIMIT: int = int(os.getenv("OLLAMA_RPM_LIMIT", "10"))
    OLLAMA_RPD_LIMIT: int = int(os.getenv("OLLAMA_RPD_LIMIT", "1000"))

    # Groq API rate limits (per key, safety buffer below hard limits)
    GROQ_RPM_LIMIT: int = int(os.getenv("GROQ_RPM_LIMIT", "18"))
    GROQ_RPD_LIMIT: int = int(os.getenv("GROQ_RPD_LIMIT", "1900"))

    # R2 configuration
    R2_ACCOUNT_ID: str = os.getenv("R2_ACCOUNT_ID", "")
    R2_ACCESS_KEY_ID: str = os.getenv("R2_ACCESS_KEY_ID", "")
    R2_SECRET_ACCESS_KEY: str = os.getenv("R2_SECRET_ACCESS_KEY", "")
    R2_BUCKET_NAME: str = os.getenv("R2_BUCKET_NAME", "soundinked-uploads")
    R2_ENDPOINT_URL: str = os.getenv("R2_ENDPOINT_URL", f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com" if R2_ACCOUNT_ID else "")
    R2_MAX_UPLOAD_MB: int = int(os.getenv("R2_MAX_UPLOAD_MB", "1024"))  # 1 GB

    # Upload configuration
    UPLOAD_DIR: Path = Path(os.getenv("UPLOAD_DIR", "/app/uploads"))
    # How long a task may sit at step='uploading' before it is written off.
    #
    # A task is created when the browser STARTS uploading, so a closed tab or a
    # dropped connection strands it: the file never arrives, no worker ever sees
    # it, and it sat at "pending" for the Redis key's full ~7-day TTL. The user
    # watched a job that would never finish and never fail, and Hermes paged
    # stuck_pending_tasks every 30 minutes for the whole week (observed
    # 2026-08-05 — one abandoned screen recording, ~330 alerts pending).
    #
    # Generous on purpose: a 20 GB upload on a poor connection is legitimately
    # slow, and failing someone's genuine upload is far worse than a stale row.
    STRANDED_UPLOAD_TIMEOUT_SEC: int = int(os.getenv("STRANDED_UPLOAD_TIMEOUT_SEC", str(2 * 3600)))
    OUTPUT_DIR: Path = Path(os.getenv("OUTPUT_DIR", "/app/outputs"))
    MAX_FILE_SIZE_MB: int = int(os.getenv("MAX_FILE_SIZE_MB", "500"))
    MAX_FILE_SIZE_BYTES: int = MAX_FILE_SIZE_MB * 1024 * 1024

    # Groq API key for cloud Whisper transcription
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")

    # Supabase configuration
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "")

    # Admin configuration
    ADMIN_EMAIL: str = os.getenv("ADMIN_EMAIL", "")
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "")  # legacy plaintext fallback; prefer ADMIN_PASSWORD_HASH
    ADMIN_PASSWORD_HASH: str = os.getenv("ADMIN_PASSWORD_HASH", "")  # bcrypt hash; takes precedence over ADMIN_PASSWORD
    ADMIN_JWT_SECRET: str = os.getenv("ADMIN_JWT_SECRET", "")
    WEBHOOK_SIGNING_SECRET: str = os.getenv("WEBHOOK_SIGNING_SECRET") or os.getenv("ADMIN_JWT_SECRET", "")

    # Auth cookies (F-001: JWT moved from localStorage to httpOnly cookies).
    # AUTH_COOKIE_SECURE=false is for plain-http LAN dev only — prod stays true.
    AUTH_COOKIE_SECURE: bool = os.getenv("AUTH_COOKIE_SECURE", "true").strip().lower() not in ("false", "0", "no", "off")
    # Lifetime of the si_refresh cookie. Supabase refresh tokens are rotating and
    # long-lived; 30 days matches the practical "stay signed in" window.
    AUTH_REFRESH_COOKIE_MAX_AGE: int = int(os.getenv("AUTH_REFRESH_COOKIE_MAX_AGE", str(30 * 24 * 3600)))

    # Logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

    # Server configuration
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:5173")

    # Feature flag: URL (YouTube/link) transcription. Temporarily disable when the
    # download path is unavailable (e.g. YouTube 403s media on a cloud IP without a
    # proxy). Set URL_TRANSCRIPTION_ENABLED=false to reject URL jobs with a clear
    # message; file uploads are unaffected. Default enabled.
    URL_TRANSCRIPTION_ENABLED: bool = os.getenv("URL_TRANSCRIPTION_ENABLED", "true").strip().lower() not in ("false", "0", "no", "off")
    URL_TRANSCRIPTION_DISABLED_MESSAGE: str = os.getenv(
        "URL_TRANSCRIPTION_DISABLED_MESSAGE",
        "URL/link transcription is temporarily unavailable. Please upload an audio or video file instead — file transcription is working normally.",
    )

    # Dodo Payments configuration
    DODO_PAYMENTS_API_KEY: str = os.getenv("DODO_PAYMENTS_API_KEY", "")
    DODO_PAYMENTS_WEBHOOK_KEY: str = os.getenv("DODO_PAYMENTS_WEBHOOK_KEY", "")
    DODO_ENVIRONMENT: str = os.getenv("DODO_ENVIRONMENT", "test_mode")  # "test_mode" | "live_mode"
    # Product IDs (per-environment; created in the Dodo dashboard, set in .env)
    # ── Billing redesign 2026-07-16: auto-renewing subscription products ──
    # (recurring; created in the Dodo dashboard per environment)
    DODO_PRODUCT_SUB_STARTER: str = os.getenv("DODO_PRODUCT_SUB_STARTER", "")
    DODO_PRODUCT_SUB_CREATOR: str = os.getenv("DODO_PRODUCT_SUB_CREATOR", "")
    DODO_PRODUCT_SUB_PRO: str = os.getenv("DODO_PRODUCT_SUB_PRO", "")
    # 2026-07-31: annual variants (2 months free). SEPARATE Dodo products —
    # a Dodo subscription product carries its own billing interval, so yearly
    # cannot be a flag on the monthly one. Until these IDs are filled in, the
    # annual option is hidden rather than broken (see payments.available_periods).
    DODO_PRODUCT_SUB_STARTER_ANNUAL: str = os.getenv("DODO_PRODUCT_SUB_STARTER_ANNUAL", "")
    DODO_PRODUCT_SUB_CREATOR_ANNUAL: str = os.getenv("DODO_PRODUCT_SUB_CREATOR_ANNUAL", "")
    DODO_PRODUCT_SUB_PRO_ANNUAL: str = os.getenv("DODO_PRODUCT_SUB_PRO_ANNUAL", "")
    # Add-on credit packs (one-time; never-expiring credits). Fall back to the
    # legacy bundle product envs so existing Dodo products keep working.
    DODO_PRODUCT_ADDON_BOOST: str = os.getenv("DODO_PRODUCT_ADDON_BOOST", "") or os.getenv("DODO_PRODUCT_STARTER", "")
    DODO_PRODUCT_ADDON_STANDARD: str = os.getenv("DODO_PRODUCT_ADDON_STANDARD", "") or os.getenv("DODO_PRODUCT_STANDARD", "")
    DODO_PRODUCT_ADDON_PLUS: str = os.getenv("DODO_PRODUCT_ADDON_PLUS", "") or os.getenv("DODO_PRODUCT_PLUS", "")
    DODO_PRODUCT_ADDON_MEGA: str = os.getenv("DODO_PRODUCT_ADDON_MEGA", "") or os.getenv("DODO_PRODUCT_BULK", "")
    # Legacy one-time plan products (pre-2026-07-16 packs) — kept only so old
    # in-flight checkouts/webhooks can still be recognized by the webhook.
    DODO_PRODUCT_BASIC: str = os.getenv("DODO_PRODUCT_BASIC", "")
    DODO_PRODUCT_PRO: str = os.getenv("DODO_PRODUCT_PRO", "")

    # AssemblyAI configuration
    ASSEMBLYAI_API_KEY: str = os.getenv("ASSEMBLYAI_API_KEY", "")
    ASSEMBLYAI_LIVE_MODEL: str = os.getenv("ASSEMBLYAI_LIVE_MODEL", "universal-streaming-multilingual")

    # AssemblyAI v3 turn-detection tuning (Universal-streaming model only).
    # A turn (= one committed segment) only closes when AssemblyAI detects a
    # pause. The API defaults are tuned for conversational turn-taking (a person
    # waiting for a reply), so a CONTINUOUS audio source — e.g. a playing video —
    # never closes a turn until it is paused, making segments clump and only
    # flush on pause. Lowering these makes turns commit during steady speech.
    #   max_turn_silence — max silence (ms) inside a turn before end-of-turn fires
    #   min_eot_silence  — min silence (ms) to end a turn when confident
    #   eot_confidence   — 0.0-1.0 confidence to call end-of-turn (lower = readier)
    # All three are overridable via .env so the cadence can be retuned WITHOUT a
    # redeploy (app/ is bind-mounted; a container restart picks up new env).
    ASSEMBLYAI_MAX_TURN_SILENCE: int = int(os.getenv("ASSEMBLYAI_MAX_TURN_SILENCE", "2400"))
    ASSEMBLYAI_MIN_EOT_SILENCE: int = int(os.getenv("ASSEMBLYAI_MIN_EOT_SILENCE", "400"))
    ASSEMBLYAI_EOT_CONFIDENCE: float = float(os.getenv("ASSEMBLYAI_EOT_CONFIDENCE", "0.4"))

    # ── Turn detection for a CONVERSATION, which wants the opposite ────────
    #
    # The three settings above were tuned for Live Transcript, where the source
    # is often a playing video that never pauses: turns had to commit DURING
    # steady speech or lines would clump and only flush at the end. Committing
    # eagerly is right there.
    #
    # Talking to the agent is the reverse problem. At 400ms a caller who pauses
    # to think — "I'd like to book... an appointment" — has the first half sent
    # as a complete turn, and the agent answers a fragment. Reported live: the
    # caller never got to finish a sentence, and the reply loop was "Sorry, I
    # didn't catch that" because a fragment is exactly what the model returns
    # nothing for.
    #
    # 1100ms is roughly twice a natural mid-sentence breath and still well
    # inside the ~1.5s where a reply starts to feel slow. Raising the confidence
    # threshold matters as much: at 0.4 AssemblyAI decides a turn is over on
    # weak evidence, which is what makes a short pause enough.
    VOICE_EOT_SILENCE_MS: int = int(os.getenv("VOICE_EOT_SILENCE_MS", "1100"))
    VOICE_EOT_CONFIDENCE: float = float(os.getenv("VOICE_EOT_CONFIDENCE", "0.7"))
    # Hard ceiling: however unsure it is, a turn closes after this so the agent
    # cannot be left waiting on someone who has simply stopped talking.
    VOICE_MAX_TURN_SILENCE_MS: int = int(os.getenv("VOICE_MAX_TURN_SILENCE_MS", "2600"))

    # ── Reply token budget ────────────────────────────────────────────────
    #
    # VOICE_AGENT_MODEL is gpt-oss, a REASONING model, and Ollama bills its
    # thinking against num_predict. At 200 the thinking could consume the whole
    # budget before a single visible word — so the model returned an EMPTY
    # string and the caller heard "Sorry, I didn't catch that" on a perfectly
    # clear sentence, over and over. Replies that did survive arrived cut off
    # mid-sentence ("Could you please give me your full").
    #
    # This is the second time this exact failure has shipped here; the first
    # killed live coaching for 13 days. The tell is the same both times: empty
    # or truncated output from a reasoning model on a tight budget.
    #
    # Measured on the live model against a real 16-turn conversation, holding
    # everything else fixed:
    #
    #     200 -> 3/4 EMPTY, median 6.1s      800  -> 0/4, median 6.7s
    #     400 -> 0/4,       median 8.0s      1200 -> 0/4, median 7.3s
    #
    # Latency barely moves, because the thinking happens either way — a bigger
    # budget only leaves room for the answer. 500 takes the first value that
    # cleared, plus headroom for a longer conversation than the one measured.
    VOICE_REPLY_TOKENS: int = int(os.getenv("VOICE_REPLY_TOKENS", "500"))
    # Chat is the same model on the same failure mode, and its replies are read
    # rather than heard so they run longer.
    CHAT_REPLY_TOKENS: int = int(os.getenv("CHAT_REPLY_TOKENS", "700"))

    # Proactive per-key concurrency cap for the shared AssemblyAI streaming pool
    # (Live Transcript + Voice AI). Default 5 = AssemblyAI free-tier concurrent
    # streams. Global real-time ceiling = (number of AAI keys) × this value.
    # Counted in REDIS, so all uvicorn workers share one tally — see
    # assemblyai_key_pool. Budget MAX_LIVE_SESSIONS + MAX_VOICE_SESSIONS below
    # against safe_capacity(), which reserves one key's worth for cooldowns.
    ASSEMBLYAI_MAX_CONCURRENT_PER_KEY: int = int(os.getenv("ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", "5"))

    # ── Voice features (Feature 2 TTS Translator + Feature 3 Voice Agent) ──
    # Groq Orpheus TTS. English-only model; rides the existing GROQ_API_KEY pool
    # (no new vendor/key). See docs/superpowers/specs/2026-07-02-*-design.md.
    GROQ_ORPHEUS_MODEL: str = os.getenv("GROQ_ORPHEUS_MODEL", "canopylabs/orpheus-v1-english")
    GROQ_ORPHEUS_VOICE: str = os.getenv("GROQ_ORPHEUS_VOICE", "troy")
    # Cost guard: max characters per single TTS synthesis (bounds Orpheus $/press).
    MAX_TTS_CHARS: int = int(os.getenv("MAX_TTS_CHARS", "2000"))
    # Credits charged per on-demand voice press (Feature 2).
    # 2026-07-16 billing redesign: Speak is INCLUDED in the capture credit —
    # flat 1 credit per capture, TTS playback free.
    TTS_PRESS_CREDIT_COST: float = float(os.getenv("TTS_PRESS_CREDIT_COST", "0"))
    # Credits charged per successful capture (record -> transcribe -> translate).
    TTS_CAPTURE_CREDIT_COST: float = float(os.getenv("TTS_CAPTURE_CREDIT_COST", "1"))
    # Route the 6 AssemblyAI-streaming languages of the TTS Translator live
    # preview to AssemblyAI (parity with Live Translator). ⚠️ This costs per
    # connection-hour on an otherwise-free/unbilled path — set false to keep
    # everything on Groq Whisper. (Replaces TTS_LIVE_CHUNK/OVERLAP_SECONDS:
    # the Whisper path now uses the shared LiveTranslatorSTT VAD defaults,
    # tuned via the TRANSLATOR_VAD_* / TRANSLATOR_OVERLAP_SECONDS envs.)
    TTS_TRANSLATOR_AAI_ROUTING: bool = os.getenv("TTS_TRANSLATOR_AAI_ROUTING", "true").lower() == "true"
    # Feature 3 Voice Agent: brain model (heavy gpt-oss) + credit metering.
    VOICE_AGENT_MODEL: str = os.getenv("VOICE_AGENT_MODEL", "") or os.getenv("OLLAMA_MODEL", "gpt-oss:120b-cloud")
    # 2026-07-16 billing redesign: Voice AI bills 2 credits per started 5-min
    # block (it costs ~2× a plain transcription minute in LLM+TTS).
    #
    # 2026-07-31 (rev 5): block 5 -> 3 min. At 2cr/5min voice earned
    # $0.005558/min against a measured $0.008505/min (Orpheus TTS $0.005170 +
    # AssemblyAI streaming $0.003335) — **-53% margin, the only loss-making
    # feature on the platform**. Break-even needs >= 0.6121 credits/min;
    # 2cr/3min = 0.6667, giving +8.2% at Pro.
    #
    # Why the BLOCK shrank instead of raising CREDITS_PER_BLOCK to 4: billing is
    # per STARTED block, so a 3-min block leaves every call under 3 minutes
    # costing exactly what it did before (still 2 credits) while calls over 3
    # minutes — precisely the ones losing money — pay more. 4cr/5min would have
    # doubled the price for a 90-second caller too.
    VOICE_AGENT_BLOCK_MINUTES: int = int(os.getenv("VOICE_AGENT_BLOCK_MINUTES", "3"))
    # 2026-07-31 PHASE 2: 2 -> 3, which was NOT a price rise. The cent-credit
    # conversion drops a credit from ~$0.015 to $0.010, so holding 2cr/3min
    # would have CUT voice from $0.0100/min to $0.0067/min — back below the
    # $0.008505/min it costs. 3cr/3min restored exactly the old price.
    #
    # 2026-07-31 PHASE 3: 3 -> 12. THIS is the real reprice.
    #   12 cr / 3 min = 4.0 cr/min = $0.0400/min = GBP 0.0300/min
    #   cost $0.008505/min  ->  +78.7% margin
    # Voice AI had been the only loss-making feature on the platform (-53% at
    # the original 2cr/5min). Market context: Retell $0.07/min, Bland
    # $0.11-0.14, Vapi $0.14-0.33 for a basic setup — so this still lands 43%
    # under the cheapest credible competitor while finally paying for itself.
    #
    # Expressing an exact GBP-per-minute price is ONLY possible because of the
    # cent credit: before Phase 2 a credit was worth $0.01665 on Starter and
    # $0.01500 on Pro, so one per-minute price would have been three prices.
    VOICE_AGENT_CREDITS_PER_BLOCK: float = float(os.getenv("VOICE_AGENT_CREDITS_PER_BLOCK", "12"))
    # AI-assisted live modes (interview/sales/discovery/translator) are FREE as
    # of the 2026-07-16 redesign — the surcharge is retired (Ollama free cloud
    # models absorb the cost). Kept as a kill-switch: >0 re-enables a surcharge.
    LIVE_AI_MODE_CREDIT_COST: float = float(os.getenv("LIVE_AI_MODE_CREDIT_COST", "0"))
    # Starter tier: AI-assistant preview sessions per ISO week (Creator upsell).
    STARTER_COACH_PREVIEWS_PER_WEEK: int = int(os.getenv("STARTER_COACH_PREVIEWS_PER_WEEK", "5"))
    # ── 2026-07-16 credit redesign: 1 credit = 5 minutes (live/voice) ──
    # 2026-07-30 (rev 3): live is now 1 credit per 3 minutes. At the measured
    # AssemblyAI universal-streaming-multilingual rate (£0.15/hr = $0.003335/min)
    # the old 5-min unit sold live transcription BELOW cost on every tier
    # (-11% Starter … -20% Pro). 3 min restores roughly +28% gross margin.
    # NOTE: this is the LIVE unit only — Voice AI keeps its own separate
    # VOICE_AGENT_BLOCK_MINUTES / _CREDITS_PER_BLOCK pair below.
    # 2026-07-31 PHASE 2 (rev 6): 3 -> 2 min. Paired with the cent-credit
    # conversion this is REVENUE-NEUTRAL: 1cr/3min at $0.015 and 1cr/2min at
    # $0.010 are both $0.0050/min ($0.30/hr).
    CREDIT_UNIT_MINUTES: int = int(os.getenv("CREDIT_UNIT_MINUTES", "2"))
    # 2026-07-16 (rev 2): file/URL transcription is cheaper — 1 credit covers
    # up to 10 minutes (batch Groq Whisper costs far less than live AAI).
    # 2026-07-30 (rev 4): 10 -> 5. Batch Whisper v3 Turbo is $0.04/hr
    # ($0.000667/min), so this lifts file margin +52% -> +76% at Pro.
    # 2026-07-31 PHASE 2 (rev 6): 5 -> 3 min, with the cent credit. $0.0033/min
    # ($0.20/hr) vs $0.0030 before — a shade higher, and FAIRER: 3-min blocks
    # round a 9-minute file to 9 minutes where 5-min blocks charged for 10.
    FILE_CREDIT_UNIT_MINUTES: int = int(os.getenv("FILE_CREDIT_UNIT_MINUTES", "3"))
    # Daily free credits (file/URL transcription ONLY), all tiers.
    # 2026-07-30 (rev 4): 6 -> 12. Paired with the file unit halving above, so
    # the free allowance in MINUTES is unchanged (6 x 10 == 12 x 5 == 60 min/day)
    # and platform cost is flat at ~$0.04/day per fully-active free user.
    # ⚠️ The lazy reset in consume_credits reads profiles.max_free_credits FIRST
    # and only falls back to this. Migration 26 moves that column 6 -> 12; without
    # it, existing users would stay on 6 while the nightly bulk job wrote 12.
    # 2026-07-31 PHASE 2: 12 -> 20, again a re-denomination not a giveaway.
    # 12 x 5min and 20 x 3min are both 60 free minutes/day, same $0.04/day cost.
    # ⚠️ profiles.max_free_credits is read FIRST by the lazy reset — migration
    # 28 moves that column to 20 too. Changing this alone splits the two paths.
    DAILY_FREE_CREDITS: float = float(os.getenv("DAILY_FREE_CREDITS", "20"))
    # 7-day welcome-pass pool granted at signup (spendable on ALL services).
    # 2026-07-31 PHASE 2: 30 -> 50 to hold the welcome pass at roughly its old
    # dollar value (30 x $0.015 = $0.45; 50 x $0.010 = $0.50).
    TRIAL_CREDITS: float = float(os.getenv("TRIAL_CREDITS", "50"))
    # Monthly subscription credits per tier (reset in full on each renewal).
    # 2026-07-31 PHASE 2 — THE CENT CREDIT. Tiers are priced at round dollars
    # so 1 credit = $0.01 EXACTLY on every tier. Before this a credit was worth
    # $0.01665 on Starter but $0.01500 on Pro, which meant a fixed per-minute
    # price (e.g. GBP 0.03/min for voice) could not be expressed in credits at
    # all — it would have been three different prices. Credits are now cents
    # with a friendlier name.
    SUB_CREDITS_STARTER: float = float(os.getenv("SUB_CREDITS_STARTER", "1000"))
    SUB_CREDITS_CREATOR: float = float(os.getenv("SUB_CREDITS_CREATOR", "2000"))
    SUB_CREDITS_PRO: float = float(os.getenv("SUB_CREDITS_PRO", "3000"))
    # Credits per Studio AI card beyond the daily tier allowance (lowered 2 → 1
    # on 2026-07-20; the live EC2 .env already sets 1 — this keeps the code
    # default in sync so a fresh environment bills the same).
    AI_CARD_OVERFLOW_COST: float = float(os.getenv("AI_CARD_OVERFLOW_COST", "1"))

    # Free tier gets 0 complimentary Studio AI cards (see tiers.TIER_MATRIX);
    # an ACTIVE 7-day trial keeps this daily allowance so the trial still
    # showcases Studio AI instead of burning the 30 welcome credits.
    TRIAL_CARDS_PER_DAY: int = int(os.getenv("TRIAL_CARDS_PER_DAY", "3"))
    # Credits per standalone text translation.
    # VESTIGIAL: transcript translation is billed with a tiered price (3 cr under
    # 30 min / 6 cr over) computed inline in routes/generate.py — this flat knob
    # is NOT read anywhere. Kept only to avoid breaking any .env that still sets
    # it; do not wire new code to it (the tiered price is the source of truth).
    TEXT_TRANSLATION_CREDIT_COST: float = float(os.getenv("TEXT_TRANSLATION_CREDIT_COST", "1"))
    # Grace days past sub_renews_at before a lazy downgrade to free (covers
    # Dodo's payment-retry window and webhook delivery delays).
    SUB_EXPIRY_GRACE_DAYS: int = int(os.getenv("SUB_EXPIRY_GRACE_DAYS", "1"))

    # Hermes Sentry health-probe targets.
    #   SENTRY_ORIGIN_HEALTH_URL — the EC2 service itself, reached from INSIDE the
    #     Docker network (no Cloudflare, no internet hop, no TLS edge). This is the
    #     authoritative "is our app actually up?" signal and is what drives the
    #     critical page. Default targets the api container by its compose name.
    #   SENTRY_PUBLIC_HEALTH_URL — DEFAULTS TO EMPTY (disabled) since 2026-08-02.
    #     It used to probe the public Cloudflare URL from inside the box as a
    #     secondary "is the edge reaching us?" signal. Two things were wrong
    #     with that:
    #       1. You cannot test the edge from behind it. A request leaving the
    #          origin and coming back is not the path a user takes.
    #       2. Cloudflare 403s requests originating from the EC2 box's own IP
    #          (verified 2026-08-02: 403 from the box, 200 from everywhere else
    #          on any user-agent), so the probe could NEVER succeed.
    #     The result was a permanent false positive: 48 incidents in 24h, which
    #     was 100% of everything Hermes recorded that day. Alert fatigue like
    #     that is how a real page gets ignored.
    #     Edge reachability is now checked from OFF-BOX by
    #     .github/workflows/hermes-heartbeat.yml, which is the only vantage
    #     point that can actually answer the question. Set this to a URL only
    #     if you have an origin-IP allow rule in Cloudflare.
    SENTRY_ORIGIN_HEALTH_URL: str = os.getenv(
        "SENTRY_ORIGIN_HEALTH_URL", "http://api:8002/health")
    SENTRY_PUBLIC_HEALTH_URL: str = os.getenv("SENTRY_PUBLIC_HEALTH_URL", "")

    # ── Hermes dead-man's switch ──────────────────────────────────────────
    # Hermes watches the platform; NOTHING watched Hermes. If the hermes-worker
    # dies, or Ollama Cloud retires his model, alerting simply goes quiet — and
    # silence is indistinguishable from "all healthy". So the sweep now emits a
    # liveness beat, and something OUTSIDE this box has to notice it stopping
    # (anything inside dies with the box).
    #
    # HERMES_HEARTBEAT_MAX_AGE_SEC — how stale the last completed sweep may be
    #   before /health/hermes reports a failure. The sweep runs every 120s;
    #   600s tolerates several consecutive misses plus a deploy restart ripple.
    # HERMES_HEARTBEAT_URL — optional outbound ping (healthchecks.io, Cronitor,
    #   Better Uptime …) hit on every successful beat. Empty = disabled, in
    #   which case the GitHub Actions watcher is the only external observer.
    HERMES_HEARTBEAT_MAX_AGE_SEC: int = int(os.getenv("HERMES_HEARTBEAT_MAX_AGE_SEC", "600"))
    HERMES_HEARTBEAT_URL: str = os.getenv("HERMES_HEARTBEAT_URL", "")

    # Resend email configuration
    RESEND_API_KEY: str = os.getenv("RESEND_API_KEY", "")
    RESEND_FROM_EMAIL: str = os.getenv("RESEND_FROM_EMAIL", "support@soundinked.com")

    # ── Real-time session caps (Live Transcript + Voice AI) ───────────────
    # Both features draw from ONE shared AssemblyAI streaming key pool, so the
    # two caps below must be budgeted together against the pool's ceiling:
    #
    #   raw  ceiling = (AAI keys) × ASSEMBLYAI_MAX_CONCURRENT_PER_KEY
    #   SAFE ceiling = (AAI keys − 1) × ASSEMBLYAI_MAX_CONCURRENT_PER_KEY
    #
    # Budget against the SAFE number, not the raw one: an auth/limit failure
    # cools a whole key for 120s (assemblyai_key_pool.report_auth_failure),
    # removing MAX_CONCURRENT_PER_KEY slots at once. Sized to the raw ceiling,
    # that single failure puts the platform over capacity and overloads the
    # remaining keys in turn.
    #
    # At 5 keys × 5: raw 25, safe 20 — split 10/10 below.
    # Verify live occupancy with AssemblyAIKeyPool.stats().
    MAX_LIVE_SESSIONS: int = int(os.getenv("MAX_LIVE_SESSIONS", "10"))
    MAX_VOICE_SESSIONS: int = int(os.getenv("MAX_VOICE_SESSIONS", "10"))
    LIVE_CHUNK_DURATION_SEC: int = int(os.getenv("LIVE_CHUNK_DURATION_SEC", "5"))
    LIVE_MAX_DURATION_SEC: int = int(os.getenv("LIVE_MAX_DURATION_SEC", "7200"))  # 2 hours

    # ── Voice idle wind-down ──────────────────────────────────────────────
    # Silence on a voice call reads very differently from silence in a chat: it
    # sounds like the line dropped. It also COSTS — a voice session bills per
    # started block and holds an AssemblyAI streaming slot the whole time, so an
    # abandoned one charges the owner for nothing and starves the shared pool.
    # Hence a much shorter fuse than the chat widget's two minutes.
    VOICE_IDLE_SECONDS: int = int(os.getenv("VOICE_IDLE_SECONDS", "15"))
    # Spoken nudges before the session closes. Two, then goodbye — so a silent
    # caller is released after roughly 45s rather than billing indefinitely.
    VOICE_IDLE_NUDGES: int = int(os.getenv("VOICE_IDLE_NUDGES", "2"))

    # ── Assistant tool calling ────────────────────────────────────────────
    # Lets the assistant reach things it cannot know from its persona alone —
    # what a calendar actually says right now. Off-switch kept because the tool
    # path replaces a single-shot completion with a multi-round chat loop, and a
    # bad tool turns every conversation slow rather than just one feature.
    VOICE_TOOLS_ENABLED: bool = os.getenv("VOICE_TOOLS_ENABLED", "true").lower() == "true"
    # Rounds of tool calls before prose is forced. Two covers "check, then
    # answer" and "check, then book"; beyond that a confused model loops.
    VOICE_MAX_TOOL_ROUNDS: int = int(os.getenv("VOICE_MAX_TOOL_ROUNDS", "2"))
    # Hard per-tool HTTP timeout. Deliberately short and un-retried: a slow
    # calendar should become a spoken "I couldn't check", not a hung turn.
    VOICE_TOOL_TIMEOUT_SEC: int = int(os.getenv("VOICE_TOOL_TIMEOUT_SEC", "6"))

    # ── Cal.com reads: budget, and how long an answer stays usable ────────
    #
    # 6s was the generic interactive budget, and it is tighter than a calendar
    # read needs to be. The assistant SAYS "let me check the calendar" while it
    # waits, so the caller is not sitting in silence — a slow answer beats no
    # answer, and "no answer" is what ended a real booking on 2026-08-07 when
    # two 6s attempts both landed inside one Cal.com slowdown.
    #
    # Measured over 14 live calls: median 0.89s, p90 2.6s, max 3.9s. 10s covers
    # the tail several times over without the caller noticing on a good day.
    CALCOM_READ_TIMEOUT_SEC: float = float(os.getenv("CALCOM_READ_TIMEOUT_SEC", "10"))

    # A slot answer is reused for this long instead of asking again.
    CALCOM_SLOTS_FRESH_SEC: int = int(os.getenv("CALCOM_SLOTS_FRESH_SEC", "45"))
    # And if Cal.com then fails outright, the last answer is still served for
    # this long rather than telling the caller we cannot check.
    #
    # Serving a slightly old answer is SAFE, and that is the whole point:
    # book_appointment is the authority and already reports a taken slot
    # honestly ("JUST TAKEN — someone booked that moments ago"). So the worst a
    # stale read can cost is one extra exchange, while it saves the entire
    # conversation during a provider blip. Reads may be stale; writes never are.
    CALCOM_SLOTS_STALE_SEC: int = int(os.getenv("CALCOM_SLOTS_STALE_SEC", "900"))
    # Hard ceiling on ONE reply's speech synthesis. The reply TEXT is already on
    # the visitor's screen before TTS starts, so this only bounds how long the
    # audio may take — and the turn stays REPLYING for its whole duration, which
    # means user speech is discarded while it runs.
    #
    # 2026-07-30: orpheus_service retries across up to 10 keys, cooling each for
    # an hour. With most keys missing Groq's model-terms acceptance that took
    # tens of seconds, the turn never reopened, and THREE consecutive visitor
    # messages were silently dropped while the widget sat on "Speaking…". Losing
    # the audio is a far smaller failure than going deaf mid-conversation.
    VOICE_TTS_TIMEOUT_SEC: int = int(os.getenv("VOICE_TTS_TIMEOUT_SEC", "10"))
    # Consecutive TTS failures before a call gives up on speech and finishes as
    # a text conversation the visitor can still talk into.
    #
    # 2, not 1: a single blip is worth retrying, and dropping voice for the rest
    # of a call is not something to do on one bad turn. But every further
    # attempt costs a whole VOICE_TTS_TIMEOUT_SEC with the mic locked, so
    # persisting past that makes the call feel dead rather than merely quiet.
    VOICE_TTS_FAILURES_BEFORE_TEXT: int = int(os.getenv("VOICE_TTS_FAILURES_BEFORE_TEXT", "2"))
    # A tool turn is LLM + filler TTS + tool HTTP + LLM + TTS. The 30s budget in
    # voice_agent.py was sized for one LLM and one TTS, so tool turns get their
    # own, larger ceiling; the no-tools path keeps the original exactly.
    VOICE_REPLY_TIMEOUT_TOOLS_SEC: int = int(os.getenv("VOICE_REPLY_TIMEOUT_TOOLS_SEC", "45"))
    # Fernet key encrypting user_connections.secret_ciphertext (webhook URLs and
    # signing secrets, later API keys and OAuth tokens). No default: without it
    # secret_box fails CLOSED rather than storing credentials in plaintext.
    # Generate with secret_box.generate_key().
    CONNECTION_SECRET_KEY: str = os.getenv("CONNECTION_SECRET_KEY", "")

    # In-app text chat with your own assistant (the Chat tab on Voice/Chat AI).
    # Same rate as a website chat conversation, deliberately: it is the same
    # work, and two prices for one thing is impossible to explain on a pricing
    # page. Charged on the first assistant reply, so opening the tab is free.
    CHAT_CREDITS_PER_SESSION: float = float(os.getenv("CHAT_CREDITS_PER_SESSION", "1"))

    # ── Embeddable support widget (Web Assistant) ─────────────────────────
    # The widget serves ANONYMOUS visitors on a Pro customer's own website, so
    # every number here is an abuse ceiling, not a preference. See
    # docs/superpowers/specs/2026-07-26-support-widget-design.md.
    WIDGET_ENABLED: bool = os.getenv("WIDGET_ENABLED", "true").lower() == "true"
    # Visitor token + conversation history lifetime. History lives ONLY in
    # Redis under this TTL — nothing is written to Postgres unless the owner
    # has explicitly turned storage on for their widget.
    WIDGET_SESSION_TTL_SEC: int = int(os.getenv("WIDGET_SESSION_TTL_SEC", "1800"))
    # Knowledge budget for widget replies. Far above the in-app default: a real
    # business FAQ (hours, location, pricing, policies) does not fit in 2500
    # chars, and silent truncation reads to the owner as a broken product.
    WIDGET_PERSONA_MAX_CHARS: int = int(os.getenv("WIDGET_PERSONA_MAX_CHARS", "12000"))
    # Per-visitor message rate (fixed window, 60s).
    WIDGET_MSGS_PER_MIN: int = int(os.getenv("WIDGET_MSGS_PER_MIN", "10"))
    # Bound on one request so a single abusive payload can't blow up a prompt.
    WIDGET_MAX_MESSAGE_CHARS: int = int(os.getenv("WIDGET_MAX_MESSAGE_CHARS", "2000"))
    # Messages one visitor may send in a single conversation.
    WIDGET_MAX_MESSAGES_PER_SESSION: int = int(os.getenv("WIDGET_MAX_MESSAGES_PER_SESSION", "50"))
    # Default owner-facing spend ceiling, in conversations per UTC day.
    WIDGET_DEFAULT_DAILY_CAP: int = int(os.getenv("WIDGET_DEFAULT_DAILY_CAP", "200"))
    # Credits per chat conversation, charged on the FIRST assistant reply (not
    # on widget open) so an abandoned widget costs the owner nothing — the same
    # empty-session guard the voice path already applies.
    WIDGET_CHAT_CREDITS_PER_SESSION: float = float(os.getenv("WIDGET_CHAT_CREDITS_PER_SESSION", "1"))
    # HMAC key for visitor session tokens. Falls back to ADMIN_JWT_SECRET (the
    # same pattern WEBHOOK_SIGNING_SECRET uses) so a deploy is never left unable
    # to sign; set explicitly to rotate widget tokens independently.
    WIDGET_TOKEN_SECRET: str = os.getenv("WIDGET_TOKEN_SECRET", "") or os.getenv("ADMIN_JWT_SECRET", "")

    # ── Facebook Messenger ────────────────────────────────────────────────
    # A THIRD SURFACE for the same assistant, not a new product: the owner's
    # persona, guardrails, booking tools and credit ceilings are exactly the
    # ones the website widget already uses. What differs is only who delivers
    # the message.
    MESSENGER_ENABLED: bool = os.getenv("MESSENGER_ENABLED", "true").lower() == "true"
    # The Facebook App that owns the webhook subscription. One app serves every
    # customer; each Page grants it a token of its own.
    FACEBOOK_APP_ID: str = os.getenv("FACEBOOK_APP_ID", "")
    FACEBOOK_APP_SECRET: str = os.getenv("FACEBOOK_APP_SECRET", "")
    # Echoed back during Meta's webhook handshake. Any unguessable string; it
    # only proves the endpoint belongs to whoever configured the app.
    FACEBOOK_VERIFY_TOKEN: str = os.getenv("FACEBOOK_VERIFY_TOKEN", "")
    # PINNED deliberately. Meta retires Graph versions on a schedule and an
    # unversioned call starts failing the day the oldest one is dropped —
    # exactly the trap Cal.com's cal-api-version already sprang on us.
    FACEBOOK_GRAPH_VERSION: str = os.getenv("FACEBOOK_GRAPH_VERSION", "v21.0")
    # Conversation memory, Redis only, same as the widget. Meta's own rule is
    # that a business may reply freely for 24h after the visitor's last
    # message, so remembering longer than that has no use.
    MESSENGER_SESSION_TTL_SEC: int = int(os.getenv("MESSENGER_SESSION_TTL_SEC", "86400"))
    MESSENGER_PERSONA_MAX_CHARS: int = int(os.getenv("MESSENGER_PERSONA_MAX_CHARS", "12000"))
    MESSENGER_MSGS_PER_MIN: int = int(os.getenv("MESSENGER_MSGS_PER_MIN", "10"))
    MESSENGER_MAX_MESSAGE_CHARS: int = int(os.getenv("MESSENGER_MAX_MESSAGE_CHARS", "2000"))
    MESSENGER_MAX_MESSAGES_PER_SESSION: int = int(os.getenv("MESSENGER_MAX_MESSAGES_PER_SESSION", "50"))
    MESSENGER_DAILY_CAP: int = int(os.getenv("MESSENGER_DAILY_CAP", "200"))
    # Charged on the FIRST reply of a conversation, never on receipt, so a
    # message the assistant refuses to answer costs the owner nothing.
    MESSENGER_CREDITS_PER_CONVERSATION: float = float(
        os.getenv("MESSENGER_CREDITS_PER_CONVERSATION", "1"))
    # Messenger caps a single text message at 2000 characters.
    MESSENGER_SEND_LIMIT: int = 2000

    # Hermes bug-report feature
    BUG_REPORT_RATE_PER_HOUR: int = int(os.getenv("BUG_REPORT_RATE_PER_HOUR", "5"))
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_ADMIN_CHAT_ID: str = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")
    TELEGRAM_WEBHOOK_SECRET: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")

    def __init__(self):
        """Ensure upload and output directories exist; finalize computed config."""
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        # Finalize ALLOWED_ORIGINS now that all class attributes are set.
        # (Computed in __init__ so we can safely read HOST, SUPABASE_URL,
        # ENVIRONMENT and reference class constants without forward-ref issues.)
        host = os.getenv("HOST", "0.0.0.0").strip().lower()
        is_local_bind = host in ("localhost", "127.0.0.1", "::1")
        supabase_url = os.getenv("SUPABASE_URL", "").strip().lower()
        is_local_supabase = bool(supabase_url) and any(
            h in supabase_url for h in ("localhost", "127.0.0.1", "::1")
        )
        env = self.ENVIRONMENT.lower()
        is_local = is_local_bind or is_local_supabase or env != "production"
        self.ALLOWED_ORIGINS: tuple = (
            self._PROD_ORIGINS + self._DEV_ORIGINS if is_local else self._PROD_ORIGINS
        )


settings = Settings()
