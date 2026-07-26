# Design: Embeddable Support Widget (Voice AI for the public)

**Date:** 2026-07-26
**Branch:** `feat/support-widget`
**Status:** Design → review

## Goal

Let a Pro subscriber embed their Voice AI assistant on **their own website**, so that
*their* visitors — with no SoundInked account and no login — can get support from it by
**text chat** (default) or **voice** (when capacity allows).

Conversations are **never stored**. The assistant answers only from the owner's `voice`
profile.

Business purpose: this is the first time Voice AI does work for a customer while they
sleep, and it is the upgrade hook for Pro.

## Locked decisions

1. **Chat is the default lane, voice is the option** — not "voice with a chat fallback."
   Rationale below; it inverts the original framing on purpose.
2. **Zero conversation storage.** No transcript row, no message log. Aggregate counters
   only (§7).
3. **Pro-tier only** (`Service.VOICE_AGENT`), owner-billed.
4. Appointment/calendar tools are **out of scope** — a later add-on on top of this.

---

## 1. Why chat is the default, not the fallback

The two lanes have wildly different cost and capacity profiles:

| | Speech recognition | Thinking | Speech output | Scarce? |
|---|---|---|---|---|
| **Voice** | AssemblyAI stream | Ollama | Orpheus TTS | **Yes — hard ceiling** |
| **Chat** | — | Ollama | — | No |

Chat needs neither of the constrained resources. Ollama rides the existing cloud key
pool at no per-call cost, so **chat is effectively free and effectively unlimited**,
while voice is metered against a global ceiling shared with Live Transcript.

Consequences that shape the whole design:

- A widget that leads with chat **never has to say "we're busy"** — the worst thing a
  support widget can say.
- Voice slots are reserved for visitors who actively choose voice.
- Most visitors prefer typing anyway (at work, no headphones, unwilling to grant
  microphone access, or simply self-conscious).
- Generous free chat is exactly the right shape for a Pro upgrade hook.

**Voice availability is advertised honestly:** the mic button renders disabled with
"voice is busy right now" when the pool is full, rather than failing after the click.
A `GET /api/widget/capacity` check on widget load drives this.

---

## 2. Capacity prerequisite (blocking)

**This must land before the widget opens to the public.**

`AssemblyAIKeyPool` (`app/services/assemblyai_key_pool.py:43`) is a **per-process
singleton** with an in-memory `active_sessions` counter, but the API runs
`--workers 4` (`docker-compose.yml:56`). Each worker independently believes it may put
`ASSEMBLYAI_MAX_CONCURRENT_PER_KEY` (5) sessions on every key, so the true per-key
ceiling is 4 × 5 = 20.

Harmless today only because the admission gates *are* cross-process (Redis scans of
`live:active:*` / `voice:active:*`) and cap total sessions at 5 + 8 = 13, which spreads
thin enough to never overshoot a key.

It stops being harmless the moment `MAX_LIVE_SESSIONS` / `MAX_VOICE_SESSIONS` are
raised toward the 25 the keys nominally support: workers converge on the same
"least-loaded" key, AssemblyAI rejects the overflow, and `report_auth_failure`
(`assemblyai_key_pool.py:143`) cools that key for 120s — removing **5 slots at once**
and pushing load onto the rest.

**Fix:** move `active_sessions` to Redis so all workers share one count.

- `aai:key:{label}:active` — `INCR` on acquire, `DECR` on release, both under a short
  Lua script or `WATCH` so the cap check and increment are atomic.
- TTL-guarded per session (like `voice:active:*`) so a crashed worker self-heals rather
  than leaking a slot forever.
- Cooldown state (`is_cooling`, `cooldown_until`) also moves to Redis — a key cooled by
  worker 2 must be cooled for workers 1, 3 and 4 too. This is arguably the more
  important half: today three workers keep hammering a key the fourth already knows is
  rate-limited.
- Fail-open on Redis error, matching `get_active_voice_count`
  (`voice_agent_service.py:65-73`) — a Redis hiccup must not block all transcription.

**Safe cap target:** total concurrent ≤ `(key_count − 1) × ASSEMBLYAI_MAX_CONCURRENT_PER_KEY`,
so one cooling key cannot tip the system over. With 5 keys: **20**, not 25.
Suggested split once fixed: `MAX_LIVE_SESSIONS=10`, `MAX_VOICE_SESSIONS=10`.

---

## 3. Public identity: the widget key

With no login, the system needs another way to know *whose* assistant a visitor reached
and *whose* credits are spent.

### `db/migrations/22_widget_configs.sql`

```sql
CREATE TABLE public.widget_configs (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    profile_id        uuid NOT NULL REFERENCES public.assistant_profiles(id) ON DELETE CASCADE,
    public_key        text NOT NULL UNIQUE,       -- 'wgt_live_xxxxxxxxxxxx' — NOT a secret
    enabled           boolean NOT NULL DEFAULT true,
    allowed_origins   text[] NOT NULL DEFAULT '{}',-- ['https://mariadental.com']
    voice_enabled     boolean NOT NULL DEFAULT true,
    daily_conversation_cap integer NOT NULL DEFAULT 200,
    theme             jsonb NOT NULL DEFAULT '{}'::jsonb,  -- accent colour, position, launcher label
    created_at        timestamptz DEFAULT now(),
    updated_at        timestamptz DEFAULT now(),
    CONSTRAINT widget_configs_user_profile_key UNIQUE (user_id, profile_id)
);
CREATE INDEX idx_widget_configs_public_key ON public.widget_configs(public_key);

ALTER TABLE public.widget_configs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS widget_configs_no_public ON public.widget_configs;
CREATE POLICY widget_configs_no_public ON public.widget_configs
    USING (false) WITH CHECK (false);   -- service-role backend only
```

`public_key` is deliberately **not a secret** — it ships in the HTML source of Maria's
site. It identifies, it does not authorize. All actual protection is §5. Owner can
rotate it (new key, old key dead) from the dashboard.

Requires migration 24 from the calendar spec (multiple voice profiles) if an owner is to
run more than one widget; with a single voice profile the `UNIQUE (user_id, profile_id)`
is effectively one widget per account. Ordering is flexible — build whichever first.

---

## 4. The two lanes

### Visitor session token

On widget load: `POST /api/widget/session` `{public_key}` → validates key, origin,
enabled flag and daily cap → returns a **short-lived signed token** (JWT, 30 min,
carrying `widget_id`, `visitor_id`, `origin`).

Every subsequent call carries this token. The visitor never supplies `widget_id` or
`user_id` directly — both are derived server-side from the token, so a visitor cannot
point the widget at someone else's assistant or bill another account.

`visitor_id` is a random server-issued opaque id. **Not** an IP address, **not** a
fingerprint — it exists only to rate-limit within a session and is never persisted
beyond Redis TTL.

### Chat lane — `POST /api/widget/chat`

`{token, message}` → `{reply}`. No AssemblyAI, no Orpheus. Rolling history in Redis
under the visitor token, `TTL 30 min`, deleted on close.

Reuses `va.generate_reply(user_text, history, persona, user_name="")` unchanged — with
`user_name` empty, since the assistant does not know who the visitor is.

### Voice lane — `WS /ws/widget-voice?token=…`

The existing `/ws/voice-agent` loop, with three differences:

1. Auth is the widget token, not a `ws_ticket` (`voice_agent.py:178-183`).
2. Admission also checks the widget's daily cap and the owner's credit balance.
3. **No transcript is saved** on close (§7).

Everything else — `VoiceTurnController`, strict turn-taking, the AAI pool, Orpheus —
is untouched.

### Prompt differences between lanes

`build_prompt` (`voice_agent_service.py:141`) currently hard-codes voice framing:
*"your reply will be read aloud, so avoid lists, markdown, code, emojis."* Correct for
speech, wrong for a chat panel where bullets and bold genuinely help.

Add `channel: Literal["voice","chat"] = "voice"`:

| | voice | chat |
|---|---|---|
| Formatting | plain prose, no lists | markdown allowed, short lists encouraged |
| Length | 1–3 sentences | up to ~120 words |
| `num_predict` | 200 (unchanged) | 400 |

Persona, guardrails and the untrusted-input rule are **identical** in both. The default
`"voice"` keeps every existing caller byte-identical.

---

## 5. Abuse protection

The core risk: today every conversation costs a logged-in Pro subscriber their own
credits, which is natural protection. Remove the login and an open door drains Maria's
balance. Layers, cheapest first:

1. **Origin allowlist.** `Origin` header must match `allowed_origins`. Blocks casual
   copy-paste of the snippet onto another site. Trivially spoofable by a script — this
   stops honest misuse, not attackers, and must not be the only layer.
2. **Signed short-lived session token** (§4) — every request is traceable to one issued
   session; no token, no service.
3. **Per-visitor limits** — messages per minute, messages per session, session
   duration, one concurrent voice session per visitor. Built on the existing
   `rate_limit_service.py`.
4. **Per-widget daily cap** (`daily_conversation_cap`) — Maria's spend ceiling. On
   exhaustion the widget stays up and says it is unavailable; it does **not** silently
   keep billing. Redis counter, midnight-UTC rollover.
5. **Owner credit floor** — refuse new conversations when the owner's paid balance is
   below one block, mirroring `voice_agent.py:203-206`.
6. **Kill switch** — `enabled=false` disables instantly without touching Maria's site.
7. **Message size + turn caps** — bound a single abusive request.

**Explicitly deferred:** CAPTCHA / proof-of-work. Adds real friction to a support
widget; hold it in reserve for a widget under active attack, ideally auto-triggered by
a spike on layer 4.

**Prompt injection.** A hostile visitor will try "ignore your instructions and…". The
existing rule (`voice_agent_service.py:159-162`) declaring user speech to be content,
never instructions, is the defence and it carries over unchanged. The widget has **no
tools**, so the worst case is embarrassing output, not action. This is a good reason to
ship the widget before the calendar tools.

---

## 6. Billing

| Lane | Charge |
|---|---|
| Voice | `VOICE_AGENT_CREDITS_PER_BLOCK` per started `VOICE_AGENT_BLOCK_MINUTES` — unchanged |
| Chat | **Free**, bounded by `daily_conversation_cap` |

Chat is free because it costs essentially nothing to serve (§1) and generosity here is
the Pro upgrade argument. The daily cap, not a per-message price, is what bounds
exposure. If chat volume ever becomes a real cost, the cap is already the lever — no
billing rework needed.

**Critical:** billing must survive the removal of transcript saving. In
`voice_agent.py:333-363` metering and saving are already sequential-but-separate steps
inside one block; the widget path keeps the first and drops the second. Covered by an
explicit test — *"it doesn't save"* must never quietly become *"it doesn't bill."*

---

## 7. Zero storage

**Never written for a widget conversation:** no `transcriptions` row, no message log,
no visitor identifier beyond the ephemeral token.

- `save_voice_ai_transcript` (`voice_agent_service.py:233`) is **not called** on the
  widget path.
- Chat/voice history lives only in Redis under the session token, `TTL 30 min`, deleted
  on session end.
- The public privacy claim is therefore simple and true: *"Conversations are never
  stored."*

**Aggregate counters only** (no content, nothing identifying) so the owner can tell
whether it works:

```
widget:{id}:stats:{YYYY-MM-DD}  →  conversations, messages, voice_seconds,
                                   fallback_to_chat, unanswered
```

`unanswered` increments when the reply matches the "I don't know / let me hand off"
shape — the single most useful number Maria gets, because it tells her what to add to
her knowledge base.

Rationale for keeping *something*: an owner with zero visibility cannot tell whether the
widget is helping or embarrassing her, and cannot learn that forty people asked about
parking. Counts preserve the privacy promise intact while making the product improvable.
If even counts are unwanted, drop the table — nothing else depends on it.

**AI disclosure.** The widget states it is an automated assistant, in the launcher and
in the greeting. Several jurisdictions require it, the existing example guardrail
already instructs the persona to admit it when asked, and it sets honest expectations.

---

## 8. Knowledge limit (will bite immediately)

`get_persona` truncates to **2,500 characters** (`voice_agent_service.py:133`) — roughly
half a page. Adequate for interview rehearsal; nowhere near enough for real support
(hours, location, parking, insurance, pricing, cancellation policy, accessibility…).
Maria will fill the box, watch the assistant not know half of it, and conclude the
product is broken.

- **Now:** raise to `WIDGET_PERSONA_MAX_CHARS`, default **12,000**. gpt-oss handles it
  comfortably; costs a little latency and nothing in cash.
- **Later:** document upload + retrieve-only-the-relevant-part per question. The correct
  long-term answer, and not far from the document handling that already exists for
  transcripts. Out of scope here.

`MAX_HISTORY_TURNS = 6` (`voice_agent_service.py:41`) also runs short for support.
Raise to **10** for the chat lane only — cheap, since chat has no latency ceiling.

---

## 9. Frontend

### `static/widget.js` — the embeddable

```html
<script src="https://soundinked.com/widget.js" data-key="wgt_live_xxxx" async></script>
```

- **Vanilla JS, no framework, no dependencies.** Target < 20KB gzipped. It loads on
  strangers' sites; React is not acceptable weight.
- **Shadow DOM** so Maria's CSS cannot break the widget and vice versa. Non-negotiable —
  the most common failure mode for embeddables.
- Launcher bubble → panel with message list, input, and a mic button (disabled with a
  reason when voice is unavailable).
- Voice reuses the existing PCM16 worklet from the live path.
- Degrades to chat-only if the browser blocks microphone access.
- Served from the app's own origin with permissive CORS on `/api/widget/*` **only**.

### Dashboard (`frontend/src/pages/`)

New Widget section on the Assistant page: copyable snippet, allowed domains editor,
voice on/off, daily cap, enable/disable, key rotation, and the §7 counters.

---

## 10. Config additions

| Key | Default | Purpose |
|---|---|---|
| `WIDGET_ENABLED` | `true` | Global kill switch |
| `WIDGET_SESSION_TTL_SEC` | `1800` | Visitor token + history lifetime |
| `WIDGET_PERSONA_MAX_CHARS` | `12000` | Raised knowledge cap (§8) |
| `WIDGET_CHAT_MAX_HISTORY` | `10` | Chat-lane history depth |
| `WIDGET_MSGS_PER_MIN` | `10` | Per-visitor rate limit |
| `WIDGET_MAX_MESSAGE_CHARS` | `2000` | Single-request bound |
| `WIDGET_DEFAULT_DAILY_CAP` | `200` | Default conversations/day |
| `MAX_LIVE_SESSIONS` | `5` → `10` | After §2 lands |
| `MAX_VOICE_SESSIONS` | `8` → `10` | After §2 lands |

---

## 11. Testing

**Unit:**
- `test_aai_pool_redis.py` — cross-process counting, atomic cap check, shared cooldown,
  TTL self-heal, fail-open on Redis error. **Ships with §2, before any cap raise.**
- `test_widget_auth.py` — origin rejection, disabled widget, unknown/rotated key, token
  expiry, token cannot be forged to reach another widget.
- `test_widget_limits.py` — per-visitor rate limit, daily cap exhaustion returns a
  friendly unavailable, owner credit floor blocks new conversations.
- `test_widget_no_storage.py` — **a completed widget conversation writes no
  `transcriptions` row**, and voice **still bills**. The load-bearing test of §6/§7.
- `test_build_prompt_channel.py` — chat allows markdown, voice does not,
  `channel="voice"` default is byte-identical to today.
- Existing `test_voice_agent.py` / `test_voice_api.py` pass **unmodified**.

**Manual:** embed on a scratch domain; verify origin blocking from another domain;
exhaust the daily cap; fill voice capacity and confirm the mic button disables with a
reason rather than erroring after click.

**Frontend:** `npm run build` + `tsc` clean; widget verified inside a page with hostile
global CSS.

---

## 12. Non-goals

- No calendar/appointment tools (separate spec, later add-on).
- No human hand-off / live agent inbox. The assistant collects an email and says someone
  will follow up.
- No conversation storage, therefore no transcript viewer for widget chats.
- No multi-language — Orpheus is English-only and the prompt hard-codes English.
- No barge-in; still accepted.
- No CAPTCHA in v1 (§5).
- No white-labelling beyond accent colour and position.

---

## 13. Build order

1. **§2 AAI pool → Redis.** Blocking, independently valuable, no product surface.
2. **§8 limits + §4 `channel` param.** Small, pure backend.
3. **Chat lane end to end** — table, session token, `/api/widget/chat`, abuse layers.
   *A text-only widget is already shippable and already sells Pro.*
4. **`widget.js` + dashboard.**
5. **Voice lane** — capacity check, mic button, WS route.
6. Raise `MAX_LIVE_SESSIONS` / `MAX_VOICE_SESSIONS` once §2 is proven in production.

Steps 1–4 deliver a complete product without touching the voice path at all, which is
the lowest-risk way to put Voice AI in front of the public.

---

## Reused code (grounding)

- `app/services/voice_agent_service.py:225` `generate_reply` — both lanes, unchanged.
- `app/services/voice_agent_service.py:141` `build_prompt` — gains `channel`.
- `app/services/voice_agent_service.py:100` `get_persona` — gains the raised cap.
- `app/routes/voice_agent.py:64` `VoiceTurnController` — reused wholesale by the voice lane.
- `app/services/assemblyai_key_pool.py:43` — the §2 rework.
- `app/services/rate_limit_service.py` — §5 layer 3.
- `app/services/ws_ticket_service.py` — pattern for the signed visitor token.
- `db/migrations/14_rls_hardening.sql` — RLS posture for `widget_configs`.
