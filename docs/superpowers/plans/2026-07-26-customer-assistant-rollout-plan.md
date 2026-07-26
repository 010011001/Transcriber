# Plan: Customer Assistant (chat + voice widget) and Appointments

**Date:** 2026-07-26
**Status:** Phase 0 shipped; Phases 1+ awaiting decisions
**Specs:** `specs/2026-07-26-support-widget-design.md`, `specs/2026-07-26-voice-ai-appointment-setter-design.md`

---

## Phase 0 — Capacity foundation ✅ DONE

| Change | Result |
|---|---|
| `AssemblyAIKeyPool` counts occupancy in Redis (ZSET per key, member = lease, score = expiry) | All 4 uvicorn workers share ONE tally |
| Cooldown state moved to Redis | A key cooled by one worker is cooled for all |
| Leases expire and are purged on acquire | A crashed worker's slot self-heals |
| Claim-then-verify inside MULTI/EXEC | Two workers racing the last slot: one wins, one backs out — never overshoots |
| Redis outage → per-process fallback, sticky 30s | A Redis hiccup degrades concurrency accounting, never stops transcription |
| `global_capacity()` / `safe_capacity()` / `stats()` | Capacity math and live occupancy are inspectable |
| `MAX_LIVE_SESSIONS` 5 → **10**, `MAX_VOICE_SESSIONS` 8 → **10** | 13 → 20 concurrent real-time sessions |

Verified on the live key set: 5 keys × 5 = **25 raw**, **20 safe**, caps sum to exactly 20.
629 unit tests pass, including 8 new cross-process cases.

**Why 20 and not 25.** An auth/limit failure cools a whole key for 120s, removing 5
slots at once. Sized to 25, one failure puts the platform over capacity and overloads
the remaining keys in turn. `safe_capacity()` = `(keys − 1) × per_key` reserves exactly
one key's worth. A 6th key raises this to 25 automatically — no code change, just
`ASSEMBLYAI_KEY_6` and the two caps.

**Operational note:** `AssemblyAIKeyPool.stats()` returns live per-key occupancy and
whether the backend is `redis` or `local-fallback`. Worth surfacing on the admin page —
it is the fastest way to confirm workers are sharing one count in production.

---

## Decisions needed before Phase 1

### D1 — What gets saved? (currently contradictory)

Earlier: *"this customer support will never save data."* Now: *"we need to find a way to
save chat transcript."* These need reconciling. Options:

| | Behaviour | Trade |
|---|---|---|
| **A. Split by surface** | Dashboard conversations save (as today); widget conversations never do | Honours both statements; Maria gets no visibility into her widget |
| **B. Save everything** | Widget chats become transcripts Maria can read | Best for Maria; strangers' words land in your DB; kills the "never stored" promise |
| **C. Counts only for widget** | Aggregates, no content (support-widget spec §7) | Privacy intact, some visibility, no transcripts |
| **D. Owner-configurable** ⭐ | Maria toggles storage per widget; visitors see a notice when it is on; default OFF | Most flexible, and legally correct — Maria is the data controller, you are the processor. The storage decision is hers to make and disclose |

**Recommendation: D**, defaulting to off, with C's counters always on. It is the only
option that scales across customers with different privacy postures, and it puts the
disclosure obligation where it belongs. Implementation cost over A is one boolean, one
notice string, and a branch at session end.

### D2 — Chat billing

Your proposal: **1 credit per chat session.** I previously suggested free-within-a-cap;
after checking the real economics, **your version is better** and I'd adopt it.

At current pricing (add-on packs: 600cr/$10, 3000cr/$45), one credit ≈ **$0.015**.

- Pro includes 2,000 credits/mo ⇒ **~2,000 widget conversations included**, ~66/day.
- Overflow sells add-on packs — an existing, working mechanism.
- Consistent with every other feature; no new billing concept to explain.
- Credits running out is itself a natural abuse ceiling.
- For comparison, Intercom's AI charges ~$0.99 per resolution. $0.015 is not the
  expensive option.

**Definition required** (otherwise "session" is ambiguous and gameable):

> A chat session is charged **1 credit on the first assistant reply**, not on widget
> open. It ends on explicit close or 30 minutes idle. Opening the widget and typing
> nothing is free — the same empty-session guard the voice path already applies.

Voice stays at 2 credits per started 5-minute block, unchanged.

### D3 — The rename

"Voice AI" becomes wrong once it does chat. But the name is load-bearing in places
where renaming costs real money:

| Where | Renaming cost |
|---|---|
| UI label, nav, help copy | Free |
| `/voice-agent` frontend route | Cheap (redirect) |
| **`/api/v1/voice-ai/*`** | **Breaks live customer integrations** |
| **`transcriptions.source_type='voice_ai'`** | **Data migration over existing rows** |
| `access_summary.voice_agent` | Frontend + backend contract |
| `VOICE_AGENT_*` config, `Service.VOICE_AGENT`, filenames | Churn, no user benefit |

| | Approach | Trade |
|---|---|---|
| **A. Label-only rename** ⭐ | Change what users see; internals keep `voice_*` | Zero risk. Internal names need not match marketing names |
| **B. Full rename with aliases** | New API paths added, old ones kept working, deprecated over ~6 months | Clean eventually; months of dual maintenance |
| **C. Two products, two names** ⭐ | Dashboard feature stays "Voice AI"; the embeddable is a separate product ("Web Assistant") | No rename at all; they genuinely are different products with different audiences |

**Recommendation: C, plus A if the dashboard gains chat.** The widget and the dashboard
feature are not the same thing — one is Maria talking to her assistant, the other is
Maria's customers talking to it. Naming them separately is honest and free.

Candidate widget names: **Web Assistant**, **Site Assistant**, **Support Agent**.
Avoid "AI Assistant" — it collides with the existing Assistant (profiles) page.

### D4 — Appointment backend

| | Approach | Ships in | Best for | Cost |
|---|---|---|---|---|
| **A. Cal.com** ⭐ | User pastes API key + event type ID | Days | Non-technical owners | Free Cal.com tier exists; real slot logic (hours, buffers, durations) comes free; syncs to Google/Outlook |
| **B. Google Calendar OAuth** | Full OAuth per user | Weeks–months | Gmail users with no Cal.com | Sensitive-scope verification is the critical path; you must build business-hours/slot logic yourself, because `freeBusy` will happily call 2 AM Sunday "free" |
| **C. Bring-your-own webhook** ⭐ | Owner supplies a URL (n8n / Make / Zapier) | Days | Technical owners | Nearly free to build — it IS Vapi's custom-tool model. You don't control latency or uptime; support burden when their workflow breaks |
| **D. SoundInked native booking** | You store hours + bookings; no third party | Months | The least technical owners | Best UX, no external account — but you are building a scheduling product: recurring availability, timezones, buffers, cancellations, reminders, conflict handling |

**Recommendation: A + C together.** They share one tool interface, so the second is
mostly a different adapter behind the same contract. A serves normal users; C serves
everyone else and doubles as your escape hatch for any CRM or calendar you haven't
integrated. Add B once Google verification clears (start that submission early — it is
the long pole, not the code). Consider D only if Cal.com signup friction proves fatal.

---

## Phase 1 — Chat lane + widget (no voice, no calendar)

Ship a **text-only** widget. It is fully sellable on its own and touches none of the
real-time path.

1. `channel: "voice"|"chat"` on `build_prompt` — chat allows markdown/lists, longer
   replies (`num_predict` 400), 10 turns of history. Default `"voice"` keeps every
   existing caller byte-identical.
2. Raise `get_persona`'s 2,500-char cap to `WIDGET_PERSONA_MAX_CHARS` (12,000). Half a
   page cannot hold a real business's FAQ, and this will be the first complaint.
3. `widget_configs` table + `public_key` + RLS `USING (false)`.
4. `POST /api/widget/session` → signed 30-min visitor token. Origin allowlist, enabled
   flag, daily cap, owner credit floor all checked here.
5. `POST /api/widget/chat` → reuses `va.generate_reply` unchanged. History in Redis,
   TTL 30 min.
6. Billing per D2; storage per D1.
7. Abuse layers: origin allowlist → signed token → per-visitor rate limit → per-widget
   daily cap → owner credit floor → kill switch.
8. `static/widget.js` — vanilla JS, Shadow DOM, < 20KB gzipped.
9. Dashboard: snippet, domains, daily cap, on/off, key rotation, counters.

**Exit:** Maria pastes a snippet and her visitors get support. Nothing in the voice path
has been touched.

## Phase 2 — Voice lane in the widget

10. `GET /api/widget/capacity` — mic button renders disabled with a reason when the pool
    is full, rather than failing after the click.
11. `WS /ws/widget-voice` — the existing `VoiceTurnController` loop, widget-token auth,
    no transcript save.
12. Reuse the existing PCM16 worklet. Degrade to chat-only if mic permission is denied.

**Exit:** voice is available when capacity allows; chat always works.

## Phase 3 — Tool runtime

13. `OllamaProcessor.chat_with_tools()` via `client.chat(tools=[...])` — the current
    `client.generate()` completion API cannot call tools at all.
14. Tool loop in `generate_reply`, max 2 rounds, `on_tool_start` filler ("Let me check
    that for you") so a tool call is not silence the visitor cannot interrupt.
15. Date/time + timezone injection into `build_prompt`. Without it an appointment setter
    books into the wrong week — it is the single most common Vapi failure mode.

**Exit:** proven with one trivial tool under real latency, before any calendar exists.

## Phase 4 — Appointments

16. `user_connections` table, Fernet-encrypted secrets (`cryptography` already present
    via `python-jose[cryptography]` — no new dependency), RLS `USING (false)`.
17. Cal.com adapter + BYO-webhook adapter behind one tool interface (D4).
18. `check_availability` / `book_appointment`, returning **strings written for the LLM**
    — `"BUSY — 2 PM is taken. Nearest free: 3 PM, 4:30 PM"` outperforms
    `{"available": false}`.
19. New `voice_booking_rules` knowledge section.
20. Google Calendar adapter once verification clears.

---

## Sequencing rationale

Phases 1–2 need **no** decisions from D4 and no new vendors. Phase 3 is the only
genuinely novel engineering (the LLM call has never called a tool). Phase 4 is adapters
on top of a proven loop.

Shipping the widget before tools is also a security position: a widget with no tools has
prompt injection as an embarrassment risk, not an action risk. By the time strangers can
trigger a booking, the injection surface has been in production and observed.
