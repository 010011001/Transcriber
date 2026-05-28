---
name: e2e-transcribe-testing
description: >-
  Run SoundInk/Transcriber E2E transcription tests (Playwright + API), hunt bugs
  in credits/cache/duration/UI, and deliver a structured findings report with
  recommended fixes. Use when the user asks for e2e transcribe testing, tier cache
  tests, production smoke tests, bug searching after transcription runs, or a
  test summary with fixes.
disable-model-invocation: true
---

# E2E Transcribe Testing (Bug Hunt + Report)

SoundInk production: `https://soundinked.com` · API: `https://api.soundinked.com`

## When invoked

1. Confirm **target** (production vs local) and **scope** (single tier, all tiers, custom URL, multi-user).
2. Run or analyze tests — do not only describe steps.
3. Produce the **mandatory report** (see [report-template.md](report-template.md)).
4. Separate **confirmed bugs** from **by-design** behavior unless the user asked to challenge design.

## Quick commands

### A. Tier + cache miss/hit (primary suite)

**Prepare account** (needs Supabase + API; usually in API container):

```bash
docker exec -w /app -e PYTHONPATH=/app \
  -e E2E_API_URL=https://api.soundinked.com \
  transcriber_api python3 scripts/e2e_prepare_tier_account.py <free|basic|pro> [RUN_ID]
```

Script writes `tests/e2e_accounts/<tier>.json`. Copy into Playwright dir if missing:

```bash
mkdir -p frontend/tests/e2e_accounts
cp tests/e2e_accounts/*.json frontend/tests/e2e_accounts/ 2>/dev/null || true
```

**Run Playwright** (from `frontend/`):

```bash
cd frontend
npm ci
npx playwright install chromium

E2E_TIER=free \
BASE_URL=https://soundinked.com \
E2E_API_URL=https://api.soundinked.com \
E2E_TEST_URL='https://www.youtube.com/watch?v=jNQXAC9IVRw' \
npx playwright test tests/e2e_tier_cache.spec.ts
```

Repeat for `basic` and `pro`. Reports: `frontend/tests/e2e_reports/<tier>_<timestamp>.json`.

### B. Multi-user concurrency

Requires `.env.test` with `USER1_*` and `USER2_*`:

```bash
cd frontend
npx playwright test tests/e2e_multi_user.spec.ts
```

### C. Ad-hoc URL via API (no browser)

```bash
# After login token from e2e account JSON
python3 scripts/transcribe_test_url.py  # if present; else curl POST /transcribe/url
```

Poll `GET /status/{task_id}` until `completed` or `failed`.

## Test matrix (default)

| Tier  | Pool        | Default credits (prepare script) |
|-------|-------------|----------------------------------|
| free  | free only   | 100 free                         |
| basic | basic       | 100 basic                        |
| pro   | pro         | 100 pro                          |

Per tier, each run should:

1. Login → read sidebar credits
2. **Cache miss** — first transcribe of `E2E_TEST_URL`
3. **Cache hit** — same URL again
4. Assert credits deducted on **both** (web bills cache hits by design)
5. Read `from_cache` from `/status/{task_id}`

## Automated bug signals (Playwright)

`e2e_tier_cache.spec.ts` appends to `runLog.bugs` when:

- Miss/hit did not complete
- First run has `from_cache=true`
- No credit deduction after success
- Hit duration ≥ 50% of miss duration (may be **false positive** — fake progress on cache hit is intentional; do not treat as bug unless user wants faster UX)

Read JSON reports and `test-results/**/error-context.md` on failure.

## Manual verification (always do for bug hunts)

After a run, cross-check:

| Check | How |
|-------|-----|
| Credits math | `estimate_transcription_credits()` in `app/services/user_service.py` vs before/after balances |
| `duration_seconds` | Supabase `transcriptions` or `/status` — must be **media length** (ffprobe), not worker wall time |
| `from_cache` | Redis/API status on hit; miss should be false for new global URL |
| Transcript scope | Full video 0→end; `t=` in URL is **not** start offset (see bug-checklist) |
| Sidebar UI | Credits widget matches tier pools (`AppLayout.tsx`) |
| Workers | Celery logs for pre-check vs `consume_transcription_credit` errors |

Credit formula (transcription):

- Free: `ceil(minutes / 10)` up to available free credits
- Remainder: `ceil(remaining_minutes / 30)` from basic then pro

## Bug hunt checklist

Use [bug-checklist.md](bug-checklist.md) for systematic code paths and known failure patterns.

## Mandatory output format

After testing, respond using [report-template.md](report-template.md) — same five sections as `CLAUDE.md`:

1. Findings  
2. Root Cause  
3. Fix (Production-Ready)  
4. Improvements  
5. Risks / Edge Cases  

Include: tier, URL, credits before/after, `from_cache`, durations, task IDs, report file paths.

## By-design (do not file as bugs unless user overrides)

- Cache hit on web **still deducts credits**
- Cache hit shows **fake progress** (~14s), not instant completion
- `t=XXXs` in YouTube URL does **not** clip audio — full video transcribed
- E2E “cache hit not faster” heuristic can false-positive

## Implementing fixes

Only change code when the user asks. For each confirmed bug:

- Minimal diff in `app/worker/tasks.py`, `app/services/user_service.py`, `app/routes/transcribe.py`, or `frontend/src/**`
- Note **restart Celery workers** after worker changes
- Do not commit unless asked

## Reference files

| Path | Purpose |
|------|---------|
| `frontend/tests/e2e_tier_cache.spec.ts` | Tier cache miss/hit |
| `frontend/tests/e2e_multi_user.spec.ts` | Concurrency / list UI |
| `scripts/e2e_prepare_tier_account.py` | Account + 100 credits |
| `frontend/playwright.config.ts` | 15 min timeout |
| `CLAUDE.md` | Architecture + billing |
