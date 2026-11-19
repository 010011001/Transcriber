# Pricing and package access — 2026-11-19

Prices remain USD $10 / $20 / $30 monthly before tax. Annual prices remain
$100 / $200 / $300. No Dodo products, checkout amounts or customer subscriptions
were changed. Personal, Professional and Business describe the existing Starter,
Creator and Pro packages; their plan names remain unchanged.

| Access | Free, outside trial | Starter | Creator | Pro | Active trial |
| --- | --- | --- | --- | --- | --- |
| Daily file/URL credits | 20 | 20 | 20 | 20 | 20 |
| Monthly shared credits | 0 | 1,000 | 2,000 | 3,000 | 50 trial credits, expire after 7 days |
| Private CV/project chat conversations/month | No | 50 | 200 | No extra cap | No extra cap |
| Live transcription / translator | No | Yes | Yes | Yes | Yes |
| Live Coach | No | 5 previews/week | No extra session cap | No extra session cap | Yes |
| Included Studio cards/day | 0 | 20 | 50 | 100 | 3 |
| TTS Translator | No | No | Yes | Yes | Yes |
| General API / result webhooks | No | No | Yes | Yes | Yes |
| Website chat, Messenger, bookings, business actions and Chat API | No | No | No | Yes | Yes |
| Concurrent services | 1 | 2 | 3 | 7 | Existing trial rules |

Each private conversation uses **one shared credit**, charged on its first
successful reply, and one allowance slot. Empty sessions and failed generation
use neither. Continuing an already billed conversation uses no further slots.
Live Coach has no separate coaching charge; live minutes still use credits.
Daily free credits cannot pay for private chat. Advertised file hours and live
hours are alternatives from the same credit pool, not additive allowances.

Private-chat caps reset at **00:00 UTC on the first of each calendar month**,
separately from monthly subscription-credit renewal dates. Annual credit pools
already reset by UTC calendar month. Upgrades retain this month's conversation
usage and increase the cap; downgrades apply the new cap to that same usage.
Lapsed subscriptions lose private chat even with an existing session or add-ons.

## Enforcement

Private dashboard chat uses `CHAT_ASSISTANT` (paid tiers/trial). Publishing,
Messenger and business actions use separate Pro entitlements. The public Chat
API explicitly retains its Pro check in addition to general API-key access:
a Creator API key must not inherit the expanded private-dashboard permission.

Lower-tier private replies retain knowledge retrieval and citations. Server-owned
tool context blocks booking/connection tools in discovery and execution; model
arguments cannot grant access. Widget create/update/key rotation require Pro;
anonymous admission and every turn check the owner's current plan. Messenger
management and incoming text/audio delivery recheck Pro before media processing
or outbound activity. Owner list/delete endpoints remain available for cleanup.

Migration **40** adds `private_chat_charges` and service-role-only usage/billing
RPCs. An owner row lock makes quota checks, credit deductions, usage and the
credit ledger one Postgres transaction. The caller also uses the existing Redis
credit-writer lock. Unique session IDs prevent duplicate billing on retries.
Billing failure withholds the reply without adding history, permitting retry.
Outages fail closed. Usage records contain identifiers/month/plan/credits, no
message text; Download my data filters them by owner and account deletion
cascades them. Deleting a transcript does not restore usage or spent credits.

Pricing, Help, Terms, Privacy and dashboard allowance feedback are aligned.
No forced terms-acceptance reset or customer messages form part of this change.

## Verification and rollout

- Backend: `venv/bin/python -m pytest tests/unit -q`.
- Real SQL, rollback-only: `venv/bin/python scripts/smoke_private_chat_database.py`.
- UI: `cd frontend && npx playwright test tests/tier_gating.spec.ts tests/chat_library.spec.ts tests/legal_pages.spec.ts tests/help_guides.spec.ts`.
- Build: `cd frontend && npm run build`.
- In the API runtime, run `scripts/smoke_pricing_accounts.py create`, then `check`,
  public-browser verification if desired, and **always `cleanup`**. Six synthetic
  confirmed accounts use real Supabase JWTs, real HTTP, real Luna, actual credit
  balances and Celery indexing. Fixture plans are assigned without purchases.
  The mode-0600 temporary credential file is deleted at cleanup. A synthetic
  lapse-notice dedup key prevents test-email delivery.

Apply migration 40 before restarting API. Preserve previous source/static index,
restart only API after checking active sessions, copy new assets before atomic
index replacement, and preserve old hashed assets. Celery indexing is unchanged.
Rollback restores source/index and restarts API; retain the additive billing
schema and ledger to preserve spent-credit history. Old code reverts private
chat to Pro only, so that rollback would change newly advertised access.

## Observed results

Backend regression: **1,835 passed**. Browser regressions: **31 passed** across
tier gates and pricing (12), chat/library, legal pages and video guides (19).
The production build passes; the existing large-bundle advisory remains.
Live API smoke: **49 checks passed** using six temporary confirmed accounts.
Public UI: **6 real-account browser checks passed** against soundinked.com for
Free, trial, Starter, Creator, Pro and lapsed access, without auth stubs.
Four final public legal-page checks also passed after deployment.
Real SQL smoke: **18 checks passed**, with its transaction rolled back.

Observed single-request latency: Luna CV extraction **4.93 s**, first grounded
private reply **12.56 s**, text translation **4.81 s**. These are individual
samples, not latency guarantees. Real Celery TXT indexing also passed.

Starter reached 50 and Creator reached 200; concurrent final-slot charges
allowed exactly one credit deduction. An existing billed chat continued at cap
without another charge. Cross-account document/session requests were rejected.
Creator general API worked while Chat API was refused. A Pro downgrade revoked
existing widget visitor tokens and management access; restoration reused its key.

All temporary accounts and credentials were deleted; cleanup verified profile
and charge-row removal. Synthetic lapse email was suppressed. No payments, Meta
messages, bookings or business webhooks were sent. Actual live speech sessions
and checkout were not exercised; live admission and plan policies were checked.

Migration 40 is applied. API and static frontend are deployed; public health is
healthy. API restart briefly returned 502 during the restart window. No live
speech/chat sessions or Celery jobs were active at preflight. Old hashed assets
are preserved. Full strict TypeScript checking still reports existing errors in
unrelated files (AuthContext, Home, Transcripts and unused imports); changed
components introduce no additional reported errors.

## Home-page correction — 2026-11-19

The first rollout updated `/pricing` but missed the separately authored home-page
summary and feature badges. Home still omitted Starter/Creator private chat,
showed the older combined file/live-hours wording and labeled Chat Assistant
as Pro-only. The separate home-page copy was missed; backend entitlements were already updated.

Home and Pricing now share package positioning, shared-credit descriptions and
private-chat allowance text from `frontend/src/lib/plans.ts`. Home includes the
50/200 conversation allowances, Pro publishing/Messenger/bookings/Chat API,
calendar-month reset, one-credit first successful reply and a full comparison
link. The demo and badges describe private text chat, and the obsolete claim
that data is purged after export is replaced by the actual user deletion controls.
Prices and backend access remain unchanged. Frontend smoke covers desktop/mobile,
matching descriptions on both pages, comparison navigation and the text-chat demo.

Verification: 12 existing tier UI checks passed; all three new home-page checks
passed locally and again against `https://soundinked.com` after deployment.
Production build passed. Assets were published before atomic index replacement,
with a private index backup and old hashed assets preserved. No API restart,
database changes, package changes or test accounts were needed for this copy fix.
