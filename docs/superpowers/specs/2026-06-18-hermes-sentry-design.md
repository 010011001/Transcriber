# Hermes Sentry — Design Spec

- **Date:** 2026-06-18
- **Status:** Approved (user delegated to recommendation), ready for implementation planning
- **Author:** Reymark + Claude (brainstorming session)
- **Builds on:** [[hermes-bug-report]] (the self-contained `hermes/` agent, its key pool, diary, Telegram service)

## 1. Summary

Give Hermes a **sentry** capability: he proactively watches the platform's
health and **silently reports issues to the operator (Telegram) even when no
user reported them**. A scheduled sweep runs a registry of cheap, deterministic
**checks** (rules) across four signal categories. When a check trips, an
**incident** is recorded to Hermes's memory; for high/critical incidents Hermes's
LLM adds a plain-language explanation enriched with **recall** of past similar
incidents, and an alert is sent to Telegram. Low/medium incidents are batched
into a periodic digest. Dedup/cooldown prevents repeat spam, and a recovery
sweep emits "resolved" updates.

This is the proactive ("push") counterpart to the existing reactive bug-report
flow. It would have caught both of the 2026-06-18 outages (stuck transcriptions,
502 login) automatically.

## 2. Goals & non-goals

**Goals**
- Proactively detect platform health problems and alert the operator on Telegram.
- Cover all four categories via a **pluggable check registry** (easy to extend).
- Rules detect; the LLM only *explains* high/critical incidents.
- Severity-routed alerts with dedup/cooldown and resolution notices.
- **Capture + recall**: store every incident; recall similar past incidents to
  enrich alerts (Hermes's visible "learning").
- Stay isolated: runs on the `hermes` Celery queue, uses Hermes's own key pool.

**Non-goals (this build)**
- No auto-fixing / no remediation actions (read-only/report-only; trust-ladder
  step 0, same as bug reports).
- No adaptive baseline learning (the "learn normal ranges" tier) — recall only.
- No new external monitoring stack (Prometheus/Grafana); self-contained.
- No two-way Telegram chat (separate future feature).

## 3. Key decisions

| Decision | Choice |
|---|---|
| Detection | **Rules detect, LLM explains** (hybrid). |
| Coverage | **All four** categories via a check registry; implement a meaningful set now, extend later. |
| Alert routing | **Severity-routed**: critical/high → immediate Telegram; low/medium → periodic digest. |
| Dedup | Redis per-incident state + cooldown; alert on new/state-change/resolution only. |
| Memory/learning | **Capture + recall** — `hermes_incidents` table; recall similar past incidents by `check_key` + recency, fed to the LLM. |
| Execution | Celery beat → `hermes_sentry_sweep` (every 2 min) + `hermes_sentry_digest` (every 60 min), routed to the `hermes` queue → hermes-worker. |
| Ownership | Lives in `hermes/sentry/` — part of the self-contained Hermes module; uses his own key pool + model. |

## 4. Architecture

```
Celery beat (every 2 min) ──> hermes_sentry_sweep  (queue=hermes)
                                      │
                                      ▼
                        ┌─ hermes/sentry/sweep.run_sweep() ─────────────┐
                        │  for each registered check():                 │
                        │     incident | None                           │
                        │  ── dedup (Redis state + cooldown) ──         │
                        │  new/changed incident?                        │
                        │    ├─ store to hermes_incidents (capture)     │
                        │    ├─ recall similar past incidents           │
                        │    ├─ severity high/critical?                 │
                        │    │     └─ Hermes LLM explains (+ recall)     │
                        │    │        └─ Telegram alert (immediate)      │
                        │    └─ severity low/medium? -> mark for digest  │
                        │  recovered checks -> "✅ resolved" + Telegram  │
                        └───────────────────────────────────────────────┘

Celery beat (every 60 min) ─> hermes_sentry_digest (queue=hermes)
                                  └─ summarize low/medium incidents
                                     since last digest -> one Telegram message
```

## 5. Components (all under `hermes/sentry/`, Hermes-owned)

### 5.1 Check registry — `hermes/sentry/checks.py`
- A `Check` = `{key: str, category: str, run: Callable[[], Optional[Incident]]}`.
- `Incident` dataclass: `check_key, category, severity (low|medium|high|critical),
  title, detail (str), metric (dict), fired_at`.
- A module-level `REGISTRY: list[Check]`, populated by decorator `@check(key, category)`.
- Initial checks (across all four categories):
  - **pipeline**
    - `stuck_pending_tasks` — Redis `task:*` with `status=pending` and age >
      `SENTRY_STUCK_PENDING_SEC` (default 900s). severity high. *(today's outage)*
    - `failed_task_spike` — failed tasks in the last hour > `SENTRY_FAILED_SPIKE`
      (default 10). severity medium.
    - `inflight_mismatch` — `SCARD queue:inflight` entries whose task hash isn't
      `processing` and age > 10 min (phantom inflight). severity medium.
  - **infra**
    - `external_health_probe` — GET `https://api.soundinked.com/health` and
      `https://soundinked.com/`; non-200 → severity critical. *(today's 502)*
    - `worker_liveness` — `celery_app.control.inspect().ping()`; fewer than
      `SENTRY_MIN_WORKERS` (default 8) transcription workers, or `hermes-worker`
      missing → severity critical.
    - `redis_reachable` — `get_redis_client().ping()`; failure → severity critical.
  - **resource**
    - `key_pool_health` — call internal `/api/workers/health` (or read Redis pool
      stats); many keys banned/cooling/exhausted → severity high/medium.
  - **business**
    - `payment_failures` — recent failed payments (Supabase) in last hour >
      `SENTRY_PAYMENT_FAILS` (default 3) → severity high. *(best-effort; degrades
      gracefully if schema differs)*
    - `upload_abuse` — a single user with > `SENTRY_ABUSE_TASKS` (default 50)
      tasks in 15 min → severity medium.
- Every check is wrapped so an exception inside one check never breaks the sweep
  (logged, treated as "no incident").

### 5.2 Sweep — `hermes/sentry/sweep.py`
- `run_sweep()`:
  1. For each `Check` in `REGISTRY`, call `run()` safely → incident or None.
  2. Dedup via `incidents.is_active/open/close` (Redis state per `check_key`).
  3. New or severity-changed incident → `incidents.record()` (store) + `recall()`
     + route: high/critical → `alerting.send_incident()` (LLM-explained);
     low/medium → `incidents.mark_for_digest()`.
  4. A previously-active check that now returns None → `incidents.resolve()` +
     `alerting.send_resolution()`.

### 5.3 Incidents store + recall — `hermes/sentry/incidents.py`
- Table **`hermes_incidents`** (new migration): `id, check_key, category, severity,
  title, detail, metric jsonb, status (open|resolved), llm_explanation, recall jsonb,
  fired_at, resolved_at, digested bool, created_at`.
- `record(incident) -> id` (Supabase service client insert).
- `recall(incident) -> list` — most recent N (default 3) past `hermes_incidents`
  with the same `check_key` (status resolved), returning their detail + resolution
  age. (Simple, no embeddings; semantic recall is a later upgrade.)
- Redis dedup state: `sentry:active:{check_key}` → severity + fired_at; cooldown
  `SENTRY_COOLDOWN_SEC` (default 1800) before re-alerting an already-open incident.
- `resolve(check_key)`, `pending_digest()`, `mark_digested()`.

### 5.4 Explanation — `hermes/sentry/explain.py`
- `explain(incident, recall) -> str` — calls Hermes's LLM (`hermes.agent`'s chat
  path / his key pool + `minimax-m3:cloud`) with a sentry persona: given the
  incident + recall, produce a 2–4 line "what's likely wrong + what to check".
  Reuses `HermesKeyPool` + `load_config()`. Failure → degraded (raw detail).

### 5.5 Alerting — `hermes/sentry/alerting.py`
- `send_incident(incident, explanation, recall)` — formats and sends via
  `app.services.telegram_service` (reuse `_api`, httpx) to `TELEGRAM_ADMIN_CHAT_ID`.
  Includes severity emoji, title, detail, Hermes's explanation, and recall line.
- `send_resolution(check_key, incident)` — "✅ resolved" update.
- `build_and_send_digest(incidents)` — one message summarizing low/medium incidents
  since the last digest.

### 5.6 Celery wiring — `app/worker/tasks.py` + `app/celery_app.py`
- `@celery_app.task(name="app.worker.tasks.hermes_sentry_sweep")` → `hermes.sentry.run_sweep()`.
- `@celery_app.task(name="app.worker.tasks.hermes_sentry_digest")` → `hermes.sentry.run_digest()`.
- `task_routes`: both → `{"queue": "hermes"}`.
- `celery_app.conf.beat_schedule`: add `hermes-sentry-sweep` (120s) and
  `hermes-sentry-digest` (3600s). (Beat already runs — the `celery-beat` service.)

### 5.7 Public interface — `hermes/sentry/__init__.py`
- `run_sweep()`, `run_digest()` — the only things the Celery tasks call.

## 6. Configuration

Behavioral thresholds live in **`hermes/config.yaml`** under a `sentry:` block
(Hermes owns his settings; future-tunable/RL-rewritable):
```yaml
sentry:
  sweep_interval_sec: 120
  digest_interval_sec: 3600
  cooldown_sec: 1800
  stuck_pending_sec: 900
  failed_spike: 10
  min_workers: 8
  payment_fails: 3
  abuse_tasks: 50
  recall_count: 3
  enabled: true            # master kill-switch
```
Secrets (Telegram, Hermes keys) already in `.env`. No new secrets.

## 7. Security & safety
- Read-only: checks only read Redis/DB/health endpoints; the sentry never mutates
  app state (no auto-fix). The only writes are to its own `hermes_incidents` table
  and Redis dedup keys.
- Runs on the isolated `hermes` queue — cannot starve transcription.
- `enabled: false` kill-switch in config (live-editable via the mounted `hermes/`).
- One check failing never breaks the sweep (each wrapped in try/except).
- Alerts only to `TELEGRAM_ADMIN_CHAT_ID`.
- LLM only sees incident metadata, never secrets.

## 8. Testing (pytest + fakeredis; mock network/DB)
- Each check: feed crafted Redis/DB/probe state → asserts incident or None at the
  right severity.
- Sweep: dedup (no repeat alert within cooldown), severity routing (high→immediate,
  low→digest), resolution path (active→None emits resolution), one check raising
  doesn't abort the sweep.
- Incidents store/recall: record + recall returns same-`check_key` past incidents.
- Digest: batches low/medium, marks digested.
- Explanation: mocked LLM; failure → degraded text.
- No live Telegram/Ollama/DB calls in tests.

## 9. Deployment
- Migration `app/migrations/add_hermes_incidents.sql` (Supabase).
- Config: add `sentry:` block to `hermes/config.yaml`.
- Beat schedule + tasks ship in `app/`/`hermes/` (already volume-mounted).
- Deploy: build + test in an **isolated git worktree**; only when green, merge to
  `main`, apply migration, `docker compose up -d` (restarts beat + hermes-worker +
  api; nginx hardening makes the api restart safe). Verify the sweep runs.

## 10. File inventory
**New**
- `hermes/sentry/__init__.py`, `checks.py`, `sweep.py`, `incidents.py`,
  `explain.py`, `alerting.py`
- `app/migrations/add_hermes_incidents.sql`
- tests: `tests/unit/test_sentry_checks.py`, `test_sentry_sweep.py`,
  `test_sentry_incidents.py`, `test_sentry_alerting.py`

**Changed**
- `hermes/config.yaml` — `sentry:` block
- `hermes/config.py` — load the `sentry` block
- `app/worker/tasks.py` — `hermes_sentry_sweep` + `hermes_sentry_digest` tasks
- `app/celery_app.py` — `task_routes` + `beat_schedule` entries

## 11. Future roadmap (NOT this build)
- Adaptive baselines (learn normal ranges per metric/time-of-day).
- Semantic recall (embeddings/pgvector) instead of `check_key` matching.
- Two-way Telegram chat to interrogate incidents ("why?", "show logs").
- Trust-ladder progression: from alert-only → suggested safe fixes → auto-fix
  (still gated by accuracy, far future).

## 12. Open items for implementation
- Confirm the `/api/workers/health` shape (or the Redis key) for `key_pool_health`.
- Confirm the payments table/columns for `payment_failures` (degrade gracefully if absent).
- Confirm Celery `inspect().ping()` worker hostnames for `worker_liveness`.
