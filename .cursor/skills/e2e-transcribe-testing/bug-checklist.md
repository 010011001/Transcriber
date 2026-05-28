# E2E Bug Hunt Checklist

Use while or after Playwright/API runs. Mark each item PASS / FAIL / N/A with evidence (task_id, API JSON snippet, screenshot path).

## Credits & billing

- [ ] **Deduction on miss** — balance decreases after successful first transcribe
- [ ] **Deduction on hit** — balance decreases again on same URL (web policy)
- [ ] **Formula match** — expected credits = `estimate_transcription_credits(duration_min, free, basic, pro)`
- [ ] **Split pools** — free consumed before basic/pro; pro before basic for paid remainder
- [ ] **402 preflight** — long URL rejected at API if insufficient (not mid-worker after download)
- [ ] **Worker pre-check** — uses duration estimate, not chunk count (`tasks.py`)
- [ ] **No double charge** — single `consume_transcription_credit` per completed job
- [ ] **Cache hit tokens** — charged per cached `duration_seconds` in `url_cache`, not zero

## Duration & metadata

- [ ] **`duration_seconds`** in DB/status = ffprobe media length, not `time.time() - start`
- [ ] **Short test video** — duration roughly matches known length (e.g. ~19s for `jNQXAC9IVRw`)
- [ ] **Long video** — duration hours, not ~100s processing time
- [ ] **Profile stats** — usage charts use corrected duration

## URL / cache / YouTube

- [ ] **Canonical ID** — `extract_video_id` → same cache for URL with/without `t=`
- [ ] **Full download** — no `download_sections`; transcript includes 0:00 onward
- [ ] **`t=` behavior** — user expectation vs full-video policy documented in report
- [ ] **Cache miss** — `from_cache: false`, Celery worker logs
- [ ] **Cache hit** — `from_cache: true`, no worker or fake progress task only
- [ ] **Global cache** — second user same video gets hit (optional cross-user test)

## Frontend UX

- [ ] **Login** — lands on `/transcripts`
- [ ] **Credits display** — sidebar matches API `/profile/me` totals for tier
- [ ] **Processing → transcript** — redirect completes within timeout
- [ ] **Recent list** — prior transcripts visible during processing (`e2e_multi_user`)
- [ ] **402 message** — clear insufficient-credits copy
- [ ] **Failed job** — error state + notification (if applicable)

## API / workers / infra

- [ ] **Queue full** — 503 when `MAX_QUEUE_SIZE` exceeded
- [ ] **Stale task** — 15 min timeout marks failed
- [ ] **Supabase `.execute()`** — no silent no-op updates
- [ ] **Redis task hash** — status progression uploading → … → completed
- [ ] **Worker crash** — task retries or fails visibly (not stuck processing forever)
- [ ] **CORS** — local frontend can call API if testing localhost

## Synthesis (optional scope)

- [ ] **Cards load** on transcript page after completion
- [ ] **detect-type** returns sensible `content_type`
- [ ] **Ollama errors** — cards fail gracefully, transcript still viewable

## Known code locations

| Symptom | Likely file |
|---------|-------------|
| Wrong duration stored | `app/worker/tasks.py` |
| Credit estimate mismatch | `app/services/user_service.py`, `app/routes/transcribe.py` |
| Cache / fake progress | `app/services/transcription_service.py` |
| Full vs clip download | `app/services/downloader.py` |
| Sidebar credits wrong | `frontend/src/components/common/AppLayout.tsx` |
| Status polling | `frontend/src/pages/ProcessingPage.tsx` or equivalent |
