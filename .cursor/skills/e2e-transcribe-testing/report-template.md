# E2E Transcribe Test Report Template

Copy this structure into the final response. Fill every section; use "None" only when truly clean.

---

## Test run metadata

| Field | Value |
|-------|--------|
| Date (UTC) | |
| Environment | production / local |
| Tiers exercised | free / basic / pro |
| Test URL(s) | |
| Account emails | |
| Playwright reports | `frontend/tests/e2e_reports/...` |
| Playwright failures | `frontend/test-results/...` |

---

## 1. Findings

Bullet each **confirmed** issue with evidence:

- Symptom (what the user sees)
- Evidence (credits X→Y, `duration_seconds=N`, `from_cache`, logs, task_id)
- Severity: **P0** (data/billing wrong) / **P1** (broken flow) / **P2** (UX)

List **suspicious but unconfirmed** separately.

List **checked and OK** (brief).

---

## 2. Root Cause

Per bug, one paragraph tying symptom → exact code/config path. No speculation without log or API proof.

---

## 3. Fix (Production-Ready)

Per bug:

- File(s) and change summary
- Whether Celery/API restart required
- How to verify fix (repeat E2E step + expected numbers)

If no code change requested, write **recommended** patch only.

---

## 4. Improvements

Non-blocking: test gaps, better assertions, observability, script path fixes (e.g. `e2e_accounts` copy).

---

## 5. Risks / Edge Cases

Regression risks, false-positive E2E checks, production data impact, credit edge cases.

---

## By-design notes

Items tested that match intentional product behavior (cache billing, fake progress, full-video `t=`).

---

## Executive summary (2–3 sentences)

Pass/fail per tier + top action item.
