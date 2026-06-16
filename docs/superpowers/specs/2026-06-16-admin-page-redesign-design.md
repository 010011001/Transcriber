# Admin Page Redesign — Design Spec

**Date:** 2026-06-16
**Status:** Approved (pending spec review)
**Approach:** A — Enhance the existing React admin in place (keep auth/guards/routing; upgrade backend data layer and all pages).

## Goal

Redesign the SoundInk admin panel into a complete operations + financial command center. Replace placeholder/estimated numbers with real data, add full account management with dispute-resolution tooling, surface Groq/Ollama key health, and present a real profit-and-loss view — all on the existing React + FastAPI foundation.

## Context (current state)

- **Frontend:** React app at `frontend/src/pages/admin/` — pages: Overview, Users, Transcriptions, Cache, Revenue, SystemHealth, AdminLogin. Shared: `adminApi.ts`, `AdminContext.tsx`, `AdminLayout.tsx`, `AdminRoute.tsx`, `types/admin.ts`.
- **Backend:** `app/routes/admin.py` (~1000 lines) behind two-layer auth (`require_auth` user JWT + `require_admin_auth` admin JWT, `app/middleware/admin_auth.py`). Already has: user list, credit-adjust, suspend, Groq + Ollama pool status (`banned`/`is_cooling`/`rpm`/`rpd`), and `check_all_keys_health`.
- **Problems being fixed:** revenue is faked (`$0.01 × credits × 30`); usage stats come from full Redis `task:*` scans (7-day TTL, O(n), some nested per-user); disk usage is hard-coded; no "online now"; no expense/profit tracking; no audit trail; no complete credit ledger.

## Core architectural principle

**Durable data → Supabase (indexed SQL). Live data → Redis. Stop scanning Redis for things that should be SQL queries.**

| Data | Source after redesign |
|------|----------------------|
| Revenue | `payments` table (`status='succeeded'`), split plan vs bundle |
| Expenses | computed: Stripe fees + (groq/ollama tokens × configured rate) + monthly infra |
| Transcriptions / usage | `transcriptions` table (durable, indexed) |
| Credit ledger | new `credit_transactions` table |
| Online now | Redis `online:{user_id}` keys, ~15-min TTL |
| Pool health | existing `GroqKeyPool` / `OllamaKeyPool` (unchanged) |
| Queue / workers / cache | Redis (live) + `url_cache` table |

## Information architecture (6 sections)

1. **Overview** — command center: KPI tiles, P&L snapshot, online-now, pool alerts, recent signups/payments/errors, 30-day sparkline. Tiles link to full pages.
2. **Users** — account table + per-user dispute/edit panel.
3. **Finance** — real P&L (was "Revenue"): revenue, expenses, net profit, 30-day trends, refund warning.
4. **Transcriptions** — job history & filters, read from `transcriptions` table.
5. **Infrastructure** — merged System + Cache + Groq/Ollama pool health + queue/workers/disk.
6. **Settings** — editable cost rates, monthly infra cost, admin password, audit log.

## Page designs

### Overview
KPI tiles: Today revenue + job count, Online now (count), Net profit + margin, Alerts (banned keys / exhausted pool). Secondary: signups today, active users (24h), failed jobs.

**Definitions (to disambiguate):**
- **Online now** = users with a live `online:{user_id}` Redis key (active within ~15 min).
- **Active users (24h)** = distinct users with at least one durable activity (transcription created or login) in the last 24h, derived from `transcriptions`/`credit_transactions`/`last_login_at`. Widgets: 30-day revenue/profit sparkline, pool-health mini, recent signups/payments/errors lists. Each tile links to its detail page. Degrades gracefully per-card if a source is unavailable.

### Users
- Table columns: Email (with ● online / ⊘ suspended icon), Tier, Credits (total), Status, Last login, Joined. Search by email/name. Server-side pagination. ("Last login" = durable `last_login_at`; the ● online dot = live Redis presence — the two are distinct on purpose.)
- Row click → detail panel:
  - **Account edit:** tier dropdown (free/basic/pro), free/basic/pro credit inputs, Save.
  - **Actions:** Suspend/Unsuspend, Grant/extend trial (sets `trial_ends_at`), Reset password (Supabase service-role admin API), Delete account (confirm dialog).
  - **Payments** (dispute evidence): from `payments` — date, label, amount, status, Stripe event id.
  - **Credit ledger — last 30 days:** from `credit_transactions` — full timeline of `+/−` changes with reason (transcription deduction, purchase, trial grant, daily reset, admin adjustment) and `balance_after`.
- Every write hits prod Supabase immediately AND inserts an `admin_audit_log` row.

### Finance
- Window toggle: Today / This month / 30 days.
- Cards: Revenue (count of payments), Expenses (breakdown), Net Profit (margin %).
- Expense breakdown: Stripe fees, Ollama/LLM, Groq, Fixed infra, Total.
- Revenue breakdown: plans vs bundles. **Refunds/chargebacks shown as a separate warning number — NOT auto-subtracted from revenue.**
- 30-day trend line chart: revenue vs expenses vs profit (daily buckets).
- Recent payments list; MRR estimate; failed/expired count.
- **Math:**
  - Revenue = Σ `payments.amount_usd` where `status='succeeded'`.
  - Stripe fee per payment = `stripe_pct × amount + stripe_flat`.
  - Ollama cost = Σ `ollama_tokens` / 1000 × `ollama_usd_per_1k_tokens`.
  - Groq cost = Σ `groq_tokens` / 1000 × `groq_usd_per_1k_tokens`.
  - Fixed infra = `monthly_infra_usd` pro-rated to selected window.
  - Net profit = revenue − all expenses. All rates from `admin_cost_config`; missing rate → 0 + "rate not set" flag (never crashes).

### Infrastructure
- **Groq pool** + **Ollama pool** tables: per-key state (🟢 ok / 🟡 cooling / 🔴 rate-limited / 🔴 banned), RPM, RPD. Summary line per pool. Data from existing pools.
- **"Run health check"** button → existing `check_all_keys_health` (active ban probe).
- **Red top banner** when any key banned or pool exhausted.
- **System** card: API, Supabase, Redis status + **real disk usage** (replace hard-coded placeholder with actual `/app` + uploads/outputs usage).
- **Queue & Workers:** queued, processing, workers alive (live Redis).
- **Cache:** cached videos, hits, hit-rate today, est. savings, top-10 (from `url_cache`).
- **Note:** in-memory pool counters (RPM/RPD/cooling) reset on API restart — acceptable for a health view.

### Settings
- Editable cost rates → `admin_cost_config`: `stripe_pct`, `stripe_flat`, `groq_usd_per_1k_tokens`, `ollama_usd_per_1k_tokens`, `monthly_infra_usd`.
- Admin password change.
- **Audit log** viewer: `admin_email · action · target_user · before → after · timestamp`.

## New data infrastructure (all additive — no existing table altered)

1. **`admin_cost_config`** (single row): cost rates above. Editable from Settings; read by Finance.
2. **`admin_audit_log`**: `id, admin_email, action, target_user_id, before (jsonb), after (jsonb), created_at`. One row per admin write.
3. **`credit_transactions`**: `id, user_id, delta (numeric, +/−), reason, balance_after, metadata (jsonb), created_at`. Written at every balance change: transcription consume, payment webhook credit, trial grant, daily free reset, admin adjustment. Single source for the user ledger.
4. **Redis online presence:** a dependency on authenticated requests sets `online:{user_id}` with ~15-min TTL. "Active now" = count of those keys. No schema change.
5. **Indexes:** `payments(created_at)`, `transcriptions(user_id, created_at)`, `credit_transactions(user_id, created_at)`.

Migrations applied via the established psycopg2/pooler script pattern (same as the payments index), run against the session pooler.

## Backend code organization

Extract logic out of the 1000-line `admin.py` route file into focused, independently testable services:
- `app/services/admin_finance_service.py` — P&L, Stripe fees, trends.
- `app/services/admin_user_service.py` — account edits, ledger, payments, password reset, delete; writes audit rows.
- `app/services/admin_analytics_service.py` — overview KPIs, online count, signups, durable usage stats.

Route file (`admin.py`) becomes thin HTTP wiring. New endpoints:
`/admin/finance/pnl`, `/admin/finance/trends`, `/admin/users/{id}/ledger`, `/admin/users/{id}/payments`, `/admin/users/{id}/password`, `/admin/users/{id}` (DELETE), `/admin/online`, `/admin/settings/costs` (GET/PUT), `/admin/audit`. Existing `/admin/groq-pool/*` and `/admin/ollama-pool/*` retained. Delete the nested per-user Redis scan entirely.

## Cross-cutting concerns

- **Security:** all endpoints behind `require_admin_auth`. Destructive actions (delete, password reset) require in-UI confirm. Password reset via Supabase service-role admin API. Admin actions write to prod immediately and are audit-logged.
- **Error handling:** keep 503-on-outage; pages degrade per-card ("data unavailable") rather than blanking. Financial reads fall back to 0 + "rate not set" on missing config — never crash.
- **Testing:** service-layer unit tests for money math (P&L, Stripe fee, ledger) with known input→output; endpoint smoke tests (auth required, response shapes) run against the live container as in prior fixes.
- **Performance:** durable reads via indexed Supabase queries; new indexes added; Redis reserved for genuinely live data.

## Out of scope (YAGNI)

- True real-time websocket presence (recently-active is sufficient).
- Cohort/retention/churn/MRR-projection deep analytics.
- Auto-subtracting refunds from revenue (shown as warning only).
- Editing arbitrary profile fields beyond tier/credits/trial/suspension.

## Success criteria

- Revenue, expenses, and profit reflect real `payments` + `transcriptions` data and the admin's own cost rates.
- Admin can view any user's 30-day credit ledger and payment history for dispute resolution.
- Admin can change tier/credits, suspend, grant trial, reset password, and delete a user — all taking effect in prod and audit-logged.
- Groq/Ollama key bans and rate-limit exhaustion are visible at a glance with an active health-check button.
- "Online now" shows recently-active users.
- No admin page relies on a full Redis `task:*` scan; durable data comes from indexed SQL.
