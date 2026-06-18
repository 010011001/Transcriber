# Hermes Bug-Report & Analysis — Design Spec

- **Date:** 2026-06-18
- **Status:** Approved design, ready for implementation planning
- **Author:** Reymark + Claude (brainstorming session)

## 1. Summary

Add a "Report a problem" feature to SoundInk. A signed-in user files a brief,
guided bug report (optionally with a screenshot). The report is handed to
**Hermes** — a self-contained AI analyst that owns his own model, API keys,
settings, and case history. Hermes reads the report plus a bundle of *that
user's own* recent activity, identifies the likely issue, and sends a concise
report to the operator (Reymark) on **Telegram** with action buttons. The
operator can mark the report resolved or reply to the user (delivered by email
+ in-app notification).

Hermes is **read-only and analysis-only** in this build. Every report and every
analysis is logged to a **case diary** with a **feedback hook**, so future
reinforcement learning can climb a documented "trust ladder" (draft replies →
auto-reply → safe reversible fixes). The RL trainer and any autonomy are
**explicitly out of scope** for this build — only the data-capture seams are
built now.

## 2. Goals & non-goals

**Goals**
- A low-friction, guided way for users to report issues from inside the app.
- Fast, reliable *identification* of the reported issue (description-driven).
- A clean Telegram report to the operator, with one-tap resolve/reply.
- Hermes as an independent, portable module that owns his own configuration.
- Capture all data (case diary + feedback) needed for future RL.

**Non-goals (this build)**
- No reinforcement-learning trainer/algorithm.
- No autonomous replies and no autonomous fixes.
- No admin "bug reports" console page (Telegram is the operator surface).
- No screenshot *analysis* by Hermes (his model is text-only; screenshots are
  a human aid + stored for future vision-capable models).
- No access to other users' data, server logs, raw SQL, or source code.

## 3. Key decisions (from brainstorming)

| Decision | Choice |
|---|---|
| Analysis depth | **Focused** — read guided description + a pre-fetched bundle of the reporter's recent activity; **at most one** optional follow-up lookup. Not a long multi-step agent. |
| Investigation surface | **Reporter's own data only**, read-only, `user_id`-pinned. |
| Entry point | Item in the nav/profile dropdown → modal. |
| Report form | **Guided prompts**: category, "What were you doing?" (required), "What went wrong?" (required), "What did you expect?" (optional). |
| Screenshot | **Optional** upload, stored **on local disk in `hermes/screenshots/`** (NOT R2 — R2 is free-tier/size-capped), surfaced in Telegram + path saved on the report. |
| Persistence | New `bug_reports` table. |
| Operator delivery | Telegram message + inline buttons (Mark resolved / Reply to user). |
| Reply-to-user channel | **Email (Resend, proper subject) + in-app notification**, both. |
| Hermes ownership | Self-contained module owning his own model, key pool, settings file, and case diary. App hooks via `analyze()` + `record_feedback()`. |
| Hermes settings location | **Hermes-owned config file** for behavior/learnable params; **env only** for secrets (keys, Telegram token). |
| Model | **MiniMax M3** (Ollama Cloud; exact tag pinned during implementation). |
| Execution | Dedicated Celery `hermes-worker` on a `hermes` queue; never competes with the 8 transcription workers. |
| Autonomy / RL | **Foundation only now.** Diary + feedback hook built; trust ladder documented as roadmap. |

## 4. Architecture overview

```
┌─ THE APP (owns plumbing & data) ───────────────────────────────┐
│  Frontend: nav menu "Report a problem" → ReportProblemModal     │
│  API: POST /report/bug  (auth, rate-limit, store, enqueue)      │
│  Store: bug_reports table  +  screenshot on local disk         │
│         (hermes/screenshots/, shared volume — NOT R2)          │
│  Worker: hermes-worker (Celery, queue=hermes)                   │
│  Telegram: telegram_service (send) + /telegram/webhook (inbound)│
│  Reply fan-out: email_service + create_notification             │
│  Read-only reporter-scoped DATA CALLBACKS lent to Hermes        │
└───────────────┬───────────────────────────────▲────────────────┘
        analyze(context, data_tools)       findings │ record_feedback(signal)
                ▼                                   │
┌─ HERMES (self-contained module) ───────────────────────────────┐
│  hermes/config       his model, key list, rotation, bounds,     │
│                      persona/prompts, learning params           │
│  hermes/key_pool     his own Ollama pool + rotation             │
│  hermes/agent        focused analysis (1 read, ≤1 follow-up)    │
│  hermes/episodes     case diary: context → analysis → outcome   │
│  hermes/__init__     analyze() · record_feedback()              │
└─────────────────────────────────────────────────────────────────┘
```

**End-to-end flow**
1. User opens the modal, fills guided prompts, optionally attaches a screenshot, submits.
2. API authenticates, rate-limits, inserts a `bug_reports` row (`status=queued`), saves any screenshot to `hermes/screenshots/<report_id>.png` on local disk (shared volume, NOT R2), enqueues `analyze_bug_report` on the `hermes` queue, returns `202`. UI shows a "Thanks — Hermes is looking into it" toast.
3. `hermes-worker` runs `analyze_bug_report(report_id)`: builds the reporter-scoped context bundle, calls `hermes.analyze(...)`.
4. Hermes identifies the issue (category, severity, likely cause, suggestion, summary), records a diary episode, returns findings.
5. Worker writes findings + `status=analyzed` to the row and calls `telegram_service.send_report(...)`.
6. Operator receives the Telegram message with buttons. Tapping a button hits `/telegram/webhook`, which updates state (resolve) or runs the reply fan-out (email + in-app), recording feedback to Hermes's diary.

## 5. Components

### 5.1 Frontend — report modal

- New menu item **"Report a problem"** in `frontend/src/components/common/Navbar.tsx` dropdown.
- New `frontend/src/components/ReportProblemModal.tsx`:
  - **Category** dropdown: `transcription | billing | live | ui | other`.
  - **"What were you doing?"** — required textarea.
  - **"What went wrong?"** — required textarea.
  - **"What did you expect?"** — optional textarea.
  - **Attach screenshot** — optional file input (image only, size-capped client-side).
  - Auto-attached (no user action): `page_url` (current route), `user_agent`,
    last ~20 client console errors.
  - Submit → success toast; 429/invalid → inline error.
- New `frontend/src/lib/consoleBuffer.ts`: a small global ring buffer that patches
  `console.error` / `window.onerror` at app start to keep the last ~20 errors.
- `frontend/src/lib/api.ts`: add `reportBug(payload, screenshotFile?)`.

### 5.2 Backend — API & data model

**Table `bug_reports`** (`app/migrations/add_bug_reports_table.sql`):

```
id              uuid pk default gen_random_uuid()
user_id         uuid   -> auth.users
user_email      text                 -- denormalized for Telegram
category        text
what_doing      text not null
what_wrong      text not null
what_expected   text                 -- optional
page_url        text
user_agent      text
client_errors   jsonb                -- last N console errors
screenshot_path text                 -- filename under hermes/screenshots/, nullable (local disk, NOT R2)
status          text default 'queued'-- queued|analyzing|analyzed|resolved|failed
severity        text                 -- set by Hermes: low|medium|high|critical
hermes          jsonb                -- {root_cause, suggestion, summary, used_followup}
hermes_episode_id text               -- link into Hermes's diary
telegram_message_id bigint           -- to edit the message on callbacks
resolved_at     timestamptz
created_at      timestamptz default now()
updated_at      timestamptz default now()
```
- RLS: reporter can `INSERT`/`SELECT` own rows; service role full access (writes
  to `status`, `hermes`, etc. happen via service role, matching existing pattern).

**Routes — `app/routes/report.py`** (mounted at `/report` in `app/main.py`):
- `POST /report/bug` — **multipart/form-data** (guided fields + optional
  screenshot file); `require_auth`; Redis per-user rate limit
  (`BUG_REPORT_RATE_PER_HOUR`, default 5 → `429`); validate + length-cap fields
  and `client_errors`; insert row (`status=queued`); if a screenshot is present,
  save it to `hermes/screenshots/<report_id>.<ext>` on local disk (NOT R2) and
  record `screenshot_path`; `analyze_bug_report.apply_async(args=[report_id], queue="hermes")`; return `202 {report_id}`.
- `GET /report/mine` — reporter's own recent reports + status (small "your
  reports" list in the modal).

**Celery task — `app/worker/tasks.py`**: `analyze_bug_report(report_id)`
- Routed to the `hermes` queue (`app/celery_app.py` `task_routes`).
- Sets `status=analyzing`; builds the reporter-scoped context bundle; calls
  `hermes.analyze(context, data_tools)`; persists findings + `status=analyzed`;
  calls `telegram_service.send_report`. On any exception → `status=failed` and a
  **degraded** Telegram message (raw report + "Hermes couldn't complete
  analysis").

### 5.3 Hermes — self-contained module (`hermes/` package)

Hermes owns his own brain and settings. The app never injects his model or keys.

- `hermes/config.py` + `hermes/config.yaml` — Hermes's own settings loader and
  file. The **file** holds behavioral/learnable params (model id, rotation
  params, `max_steps`, `timeout_sec`, persona/prompt templates, learning knobs)
  so they're version-controlled and future-RL-rewritable. **Secrets** (the
  actual Ollama keys, read as `HERMES_OLLAMA_KEY_1..N`; Telegram token) come from
  env via Hermes's own loader — not the app's `app/config`.
- `hermes/key_pool.py` — Hermes's own Ollama key pool + rotation (may reuse the
  `OllamaKeyPool` class, but instantiated from Hermes's own config; never shares
  the transcription/coach pool).
- `hermes/agent.py` — the focused analysis:
  - Input: `BugReportContext` (the guided fields, page_url, client_errors,
    screenshot_path) + a pre-fetched **activity bundle** (recent tasks + statuses,
    account/credit state) + a small set of read-only, `user_id`-pinned
    **data callbacks** the app lends.
  - Behavior: one primary reasoning pass over description + bundle. May make
    **at most one** follow-up callback (e.g. fetch one failed task's detail).
    Bounded by `max_steps` (default 2) and `timeout_sec` (default ~60s).
  - Output: `{category, severity, root_cause, suggestion, summary, used_followup}`.
  - If the model lacks native Ollama tool-calling, the single optional follow-up
    is driven by a structured-prompt pattern (model emits a JSON action → app
    runs the callback → result fed back once). Verified during implementation.
- `hermes/episodes.py` — the **case diary**. Persists every episode
  (input context, the lookups made, the analysis, and later the outcome/feedback)
  to a Hermes-owned store (`hermes_episodes` table or files under the Hermes
  package). This is the future RL dataset.
- `hermes/__init__.py` — public interface:
  - `analyze(context, data_tools) -> HermesFindings`
  - `record_feedback(episode_id, signal)` — called by the app when the operator
    marks resolved, corrects severity, or replies. Appends the outcome to the
    diary episode.

**Data callbacks the app lends Hermes** (all read-only, `user_id`-pinned):
- recent tasks (+ statuses), one task's detail, account/credit state, the
  reporter's error rows, and the page/client-error context echo.

### 5.4 Telegram — `app/services/telegram_service.py` + `app/routes/telegram.py`

- `send_report(report)` — `httpx` call to the Telegram Bot API; sends to
  `TELEGRAM_ADMIN_CHAT_ID`; includes severity, who/where, the guided fields,
  Hermes's root cause + suggestion, a screenshot (read from local disk and
  uploaded to Telegram as a photo) if present,
  and inline buttons **[Mark resolved] [Reply to user]**. Stores returned
  `message_id` on the row.
- `POST /telegram/webhook` — **public endpoint**, secured by two checks:
  1. `X-Telegram-Bot-Api-Secret-Token` header equals `TELEGRAM_WEBHOOK_SECRET`.
  2. The `from`/chat id equals `TELEGRAM_ADMIN_CHAT_ID`.
  Anything else → `200`-and-ignore (no leak).
  Handles:
  - **Mark resolved** → `bug_reports.status=resolved`, `resolved_at=now()`, edit
    the message to "✅ Resolved", `hermes.record_feedback(..., resolved)`.
  - **Reply to user** → bot sends a `force_reply` prompt; the operator's reply
    text returns via webhook → run the **reply fan-out** (5.5) →
    `hermes.record_feedback(..., replied)`.
  - A short-TTL Redis key tracks the "awaiting reply" state per message.
- **Webhook registration**: an idempotent startup step / one-off script calls
  Telegram `setWebhook` to `https://soundinked.com/telegram/webhook` with the
  secret token.

### 5.5 Reply-to-user fan-out

When the operator replies, deliver **both**:
- **Email** via existing `app/services/email_service.py` — proper subject
  (e.g. "Update on your SoundInk report") from `RESEND_FROM_EMAIL`.
- **In-app** via `create_notification(report.user_id, type="bug_reply",
  title=..., message=<operator text>, link=...)`.

## 6. Configuration & settings

**App `.env` (secrets / credentials only):**
```
HERMES_OLLAMA_KEY_1..N      # Hermes's dedicated key pool (read by Hermes's loader)
TELEGRAM_BOT_TOKEN
TELEGRAM_ADMIN_CHAT_ID       # the only allowed Telegram recipient/sender
TELEGRAM_WEBHOOK_SECRET
BUG_REPORT_RATE_PER_HOUR=5   # app-side submit cap (app config, not Hermes)
```

**Hermes-owned config file (`hermes/config.yaml`) — behavior/learnable:**
```
model: <MiniMax M3 Ollama tag>
rotation: { rpm_limit: ..., rpd_limit: ..., cooldown_sec: ... }
max_steps: 2
timeout_sec: 60
persona_prompt: ...
learning: { ... future knobs ... }
```
Rationale: RL must be able to read and eventually rewrite behavioral params; a
file supports that and keeps Hermes self-contained, while `.env` holds only
secrets. The app's `app/config` stays Hermes-agnostic.

## 7. Security

- `POST /report/bug`: auth-gated, per-user Redis rate limit, field length caps,
  `client_errors` count cap, screenshot type/size validation.
- `POST /telegram/webhook`: public — secret-token header **and** admin chat id
  both required; otherwise silently ignored.
- Hermes tools: read-only, `user_id`-pinned. **No** raw SQL, server logs, files,
  or source code. No cross-user access.
- Secrets are never sent to Telegram or to the LLM.
- `bug_reports` RLS: reporter sees only their own rows.
- Screenshots stored on local disk under `hermes/screenshots/` (filename = the
  report's UUID, not user-controlled). Never sent to R2. Upload is type- and
  size-validated (images only, capped). Served to nobody over HTTP — only read
  by the worker to forward to Telegram.

## 8. Execution & deployment

- New `hermes-worker` service in `docker-compose.yml`: consumes `-Q hermes`
  with `--pool=threads --concurrency=2`. The 8 transcription workers have no
  `-Q`, so they never touch the `hermes` queue (and vice-versa) — full isolation
  from the 32 transcription slots.
- `app/celery_app.py`: `task_routes` maps `analyze_bug_report` → `hermes`.
- Per deploy model: after backend changes, restart api + workers (incl. the new
  `hermes-worker`); rebuild the frontend into `static/`.

## 9. Testing (pytest + fakeredis; Playwright optional)

- Rate limiter: allows N, blocks N+1.
- `POST /report/bug`: inserts row, enqueues with `queue="hermes"`, handles
  screenshot-present and screenshot-absent.
- Hermes agent with a **mocked** model/key-pool: asserts tools are
  reporter-scoped, `max_steps`/timeout respected, at most one follow-up,
  failure → degraded Telegram path, and an episode is written to the diary.
- Telegram webhook auth: rejects bad secret / wrong chat id; routes resolve and
  reply callbacks correctly.
- Reply fan-out: calls both email and `create_notification`.
- `record_feedback`: appends outcome to the diary episode.
- No live Telegram/Ollama/Resend/Supabase calls in tests.

## 10. Future roadmap — Hermes's "trust ladder" (NOT in this build)

Each rung is promoted only when the diary shows Hermes's per-category accuracy
crosses a high bar. RL = learning from the diary's feedback signals to improve
accuracy, which earns promotion.

- **Step 0 — Looks only (this build).** Analyze + report; operator does everything.
- **Step 1 — Draft replies.** Hermes drafts a reply; operator approves/edits/sends.
- **Step 2 — Auto-reply.** High-confidence, common cases auto-sent; confidence
  threshold + approved templates + full logging.
- **Step 3 — Safe reversible fixes.** A short allowlist of safe, reversible,
  audited operational actions (e.g. re-queue a stuck job, bounded credit refund).

**Hard line (permanent):** Hermes never edits code, never makes free-form DB
writes, never touches the server. "Auto-fix" always means *pick a safe,
reversible action from a known allowlist*, never *do whatever it decides*.

**Vision:** if Hermes is later given a vision-capable model, he can analyze the
stored screenshots; the storage/plumbing already exists.

## 11. File inventory

**New**
- `app/routes/report.py`
- `app/routes/telegram.py`
- `app/services/telegram_service.py`
- `app/migrations/add_bug_reports_table.sql`
- `hermes/__init__.py`, `hermes/config.py`, `hermes/config.yaml`,
  `hermes/key_pool.py`, `hermes/agent.py`, `hermes/episodes.py`,
  `hermes/storage.py` (local screenshot save/read — NOT R2)
- (diary store) `hermes_episodes` table migration, if DB-backed
- `frontend/src/components/ReportProblemModal.tsx`
- `frontend/src/lib/consoleBuffer.ts`

**Changed**
- `app/main.py` — mount `report` + `telegram` routers; init console/webhook as needed
- `app/celery_app.py` — `task_routes` for `analyze_bug_report`
- `app/worker/tasks.py` — `analyze_bug_report` task
- `app/config/__init__.py` — app-side env (`BUG_REPORT_RATE_PER_HOUR`, Telegram secrets)
- `docker-compose.yml` — add `hermes-worker` + `./hermes:/app/hermes` mount (api + workers)
- `.gitignore` — ignore `hermes/screenshots/`
- `.env` / `.env.example` — new secrets
- `frontend/src/components/common/Navbar.tsx` — menu item
- `frontend/src/lib/api.ts` — `reportBug`

## 12. Open items for implementation

- Pin the exact MiniMax M3 Ollama Cloud tag and verify native tool-calling
  support (choose tool-calling vs structured-prompt follow-up).
- Confirm whether the case diary is a DB table (`hermes_episodes`) or
  file-backed inside the Hermes package.
- Add the `./hermes:/app/hermes` volume mount to the api + hermes-worker so the
  screenshot saved by the API is readable by the worker (shared local dir).
- Consider an optional retention/cleanup for `hermes/screenshots/` if local disk
  growth becomes a concern (kept by default — it's your own disk, not metered).
