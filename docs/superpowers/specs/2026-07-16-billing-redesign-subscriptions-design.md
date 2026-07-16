# Billing Redesign — Auto-Renewing Subscriptions, 5-Minute Credit Unit, 4-Tier Model (2026-07-16)

Operator-approved redesign (chat session 2026-07-15→16). Replaces the credit-pack
"tier = balance" model with real auto-renewing Dodo subscriptions.

## The new model in one page

**Credit unit: 1 credit = 5 minutes** (was: 1 free credit = 10 min, 1 paid credit = 30 min).

**Rev 2 (2026-07-16, operator):** file/URL transcription bills 1 credit per started
**10 minutes** (`FILE_CREDIT_UNIT_MINUTES=10`) — batch Groq Whisper is far cheaper
than live AssemblyAI, so file gets 2× the minutes per credit. The 5-min unit
(`CREDIT_UNIT_MINUTES`) stays for live/voice/TTS. Daily free 6 credits = 1 hr/day
of file transcription. Rate rows below updated accordingly.

### Tiers

| | Free | Starter $9.99/mo | Creator $19.99/mo | Pro $29.99/mo |
|---|---|---|---|---|
| Daily free credits (file/URL ONLY) | 6/day | 6/day | 6/day | 6/day |
| Monthly subscription credits | — | 600 | 1,300 | 2,000 |
| Reset behavior | daily noon UTC | resets to full on renewal, NO rollover | same | same |
| Studio AI cards/day | 3 | 20 | 50 | 100 |
| File/URL transcription | ✅ | ✅ | ✅ | ✅ |
| Live transcription (plain) | ❌ | ✅ | ✅ | ✅ |
| Live AI assistant (FREE, no surcharge) | ❌ | 5 preview sessions/week | ✅ | ✅ |
| TTS Translator | ❌ | ❌ | ✅ | ✅ |
| Public API + webhooks | ❌ | ❌ | ✅ (no Voice AI API) | ✅ full |
| Voice AI (API-only product) | ❌ | ❌ | ❌ | ✅ |
| Concurrent services | 1 | 2 | 3 | 7 |
| Celery queue priority | 1 | 3 | 6 | 9 |
| Can buy add-on packs | ❌ | ✅ | ✅ | ✅ |

### Deduction rates (all whole numbers now — no more 0.5 fractions)

| Service | Rate |
|---|---|
| File/URL transcription | ceil(minutes/10) credits (rev 2) |
| Live transcription | 1 credit per 5-min rolling block |
| Live AI assistant modes | FREE (0 surcharge — Ollama free cloud absorbs it) |
| TTS Translator | 1 credit per capture FLAT (Speak/TTS included, used or not) |
| Text translation | 1 credit |
| Voice AI | 2 credits per started 5-min block (empty sessions free) |
| Studio AI card | free within daily tier allowance, then 2 credits/card |

### Credit pools + drain order

Three pools on `profiles` (+ trial):
- `free_credits` — daily pool, resets to **6.0** daily noon UTC (repurposed column; `max_free_credits` default → 6). Spendable on **file/URL only**, all tiers.
- `sub_credits` (NEW) — monthly subscription pool. Set to tier amount on activation AND on every renewal (reset, no rollover).
- `addon_credits` (NEW) — add-on packs; **never expire**; kept across cancel/lapse.
- `trial_credits` (NEW) — 7-day welcome pass pool (see Trial).

**Drain order:**
- file/URL: `free_credits` → (trial: `trial_credits`) → `sub_credits` → `addon_credits`
- live / TTS / Voice AI / text translation / card overflow: (trial: `trial_credits`) → `sub_credits` → `addon_credits` (daily pool NEVER)

`basic_credits` / `pro_credits` columns remain only for migration; both zeroed after conversion.

### Tier is now STORED subscription state (not derived from balances)

- `subscription_tier`: 'free' | 'starter' | 'creator' | 'pro' — written by Dodo webhooks.
- NEW columns: `sub_status` ('none'|'active'|'cancelled'|'past_due'|'grandfathered'),
  `sub_renews_at` timestamptz, `dodo_subscription_id` text.
- `get_user_profile` self-heal changes: the old `_compute_tier`(balances) is REMOVED.
  New lazy expiry check: if tier != 'free' AND `sub_renews_at` + 3-day grace < now
  → downgrade to free, `sub_status`='expired', `sub_credits`=0. (Grace covers Dodo
  retry windows; webhooks are the primary driver, this is the belt-and-braces.)

### Trial (7 days, tight)

- On signup: `trial_ends_at` = now + 7d (existing), `trial_credits` = 30.0 (NEW).
- Trial unlocks ALL services (matrix column ~= Pro) but: concurrency 1, priority 3,
  cannot buy add-ons, Voice AI/API allowed.
- Day 8+ (or pool exhausted): falls to Free. Remaining `trial_credits` unusable
  once `trial_ends_at` passes (checked at spend time — no cron needed).

### Starter assistant previews — 5/week

- NEW columns: `coach_previews_used` int default 0, `coach_previews_week` text (ISO week e.g. '2026-W29').
- Starter user enabling an AI mode (interview/sales/discovery/translator) on the live WS:
  if week changed → reset counter; if `used < 5` → increment, allow (session fully
  functional); else → deny with `error_code=preview_exhausted`, upsell message.
- Creator/Pro/trial: unlimited, no counter. Assistant itself costs 0 credits for everyone.

### Concurrency limits (NEW service `app/services/concurrency_service.py`)

- Limits: free 1, trial 1, starter 2, creator 3, pro 7.
- Redis ZSET `conc_slots:{user_id}`: member=slot_id, score=expiry unix ts.
  acquire: prune expired (ZREMRANGEBYSCORE -inf now), ZCARD < limit → ZADD; else deny 429
  `concurrency_limit` with upsell. release: ZREM. refresh: re-ZADD with new expiry.
- TTLs: file/URL task slot 3h (released in worker finally); live/TTS WS slots 10 min,
  refreshed on audio heartbeat; Voice AI session slot 30 min refreshed per turn.
- FAIL OPEN on Redis errors (matches credit-reservation philosophy).
- Counted services: file/URL task, live WS session, TTS translator WS session, Voice AI session.

### Priority + live admission

- `_get_priority_for_user`: {'pro': 9, 'creator': 6, 'starter': 3, 'free': 1}, active trial → 3.
- `_TIER_LIVE_ALLOWANCE_FRACTION`: pro 1.0, creator 0.8, starter 0.6, free/trial 0.5.

### Payments — Dodo subscriptions + add-on packs

Products (env, per environment):
- Subscriptions (recurring): `DODO_PRODUCT_SUB_STARTER`, `DODO_PRODUCT_SUB_CREATOR`, `DODO_PRODUCT_SUB_PRO`.
- Add-ons (one-time; reuse existing bundle products): boost 150/$3, standard 360/$6,
  plus 600/$10, mega 3000/$45 → env `DODO_PRODUCT_ADDON_BOOST|STANDARD|PLUS|MEGA`
  (fallback to legacy `DODO_PRODUCT_STARTER|STANDARD|PLUS|BULK`).

Webhook handling (`/api/payments/webhook`, Standard Webhooks, idempotent on webhook-id):
- `subscription.active` → set tier/sub_status='active'/sub_credits=plan amount/
  sub_renews_at=next_billing_date/dodo_subscription_id. If user had a DIFFERENT active
  subscription id → mid-cycle plan change: overwrite (full new pool, new date) and
  best-effort cancel the old Dodo subscription via API.
- `subscription.renewed` → sub_credits = plan amount (RESET), sub_renews_at = new period end.
- `subscription.on_hold` / `payment.failed` (sub) → sub_status='past_due' (tier kept until grace).
- `subscription.cancelled` → sub_status='cancelled' (keep tier until period end; lazy expiry downgrades).
- `subscription.expired` → downgrade immediately.
- `payment.succeeded` with metadata.addon → addon_credits += pack credits. Subscription-cycle
  payment.succeeded (no addon metadata) → record payment row only.
- payments table `type`: 'subscription' | 'addon'.

### Migration (`db/migrations/12_billing_redesign_subscriptions.sql`)

1. Add columns: sub_credits, addon_credits, trial_credits, sub_status, sub_renews_at,
   dodo_subscription_id, coach_previews_used, coach_previews_week.
2. Convert balances: `addon_credits = (basic_credits + pro_credits) * 6` (old paid credit
   = 30 min = 6 new credits — nobody loses value); zero basic/pro columns.
3. Grandfather: users with old tier basic → 'starter', pro → 'pro',
   sub_status='grandfathered', sub_renews_at = now + 30 days, sub_credits = 0.
   (30-day window to subscribe; lazy expiry downgrades after. Their converted
   addon_credits remain forever.)
4. Active-trial users: trial_credits = 30.
5. max_free_credits default 6; free_credits topped to 6 on next daily reset.

### Access-control matrix (access_control.py)

- PAID = ("starter","creator","pro")
- STUDIO_AI_CARDS: ALL tiers (allowance logic gates; free = 3/day, no overflow spend for free-no-trial)
- LIVE_TRANSCRIPTION: PAID + trial
- LIVE_COACH (assistant): ("creator","pro") + trial; starter handled via preview counter at WS admission
- TTS_TRANSLATOR (NEW): ("creator","pro") + trial
- API_ACCESS: ("creator","pro") + trial
- VOICE_AGENT (NEW): ("pro",) + trial — enforced on BOTH web routes and /api/v1 voice endpoints
- CREDIT_BUNDLES (add-ons): PAID, allow_trial=False

### Frontend

- Pricing.tsx: 4 tier cards ($0/$9.99/$19.99/$29.99), "auto-renews monthly, cancel anytime",
  add-on packs section (paid-only), new rates table, tier feature matrix per this spec.
- Terms.tsx (+ Privacy if it mentions billing): monthly auto-renew subscription language —
  recurring charge on the same date each month via Dodo, cancel anytime effective at period
  end, no refunds for partial months, add-on credits never expire, subscription credits
  reset each cycle and do not roll over, price-change notice ≥30 days.
- PaymentSuccess: handle ?sub=starter|creator|pro and ?addon=... params.
- Profile/credit displays: show sub_credits + addon_credits (+ daily), tier badge names.

### Test impact

- tests/unit/test_paid_only_billing.py — rewrite to pool/drain-order semantics.
- Gating matrix tests — new tiers × services.
- New: preview counter weekly reset; concurrency service; webhook subscription lifecycle;
  card allowances 3/20/50/100 with 2-credit overflow; trial spend windows.

### Out of scope (this pass)

- Annual billing, Tier Pass, per-user assistant abuse caps (recommended follow-ups).
- Removing the Voice AI web page (backend gate makes it Pro-only; page shows lock).
- Dodo dashboard product creation (operator does this; env vars documented in .env.example).
