# "Server Busy" Waiting State — Design

**Date:** 2026-06-17
**Status:** Approved

## Goal

When a transcription is accepted but waiting for a free worker, show the user a clear "server is busy, please stay" message instead of nothing/a misleading progress bar. Keep subscription priority dispatch exactly as-is. Stop exposing (and computing) the numeric queue position, which the UI never used.

## Behavior

- **Waiting (`status === "pending"`):** show *"Server is busy right now. Your file is in the queue and will start automatically — please keep this page open."*
- **Running (`status === "processing"`):** switch to the existing live step progress (uploading → analyzing → transcribing → finalizing → done). Unchanged.
- **Completed / failed:** unchanged.
- Priority dispatch (pro=9, basic=5, free=1) is untouched — it lives in `apply_async(priority=...)` and is independent of this UI. Pro jobs still jump the queue; users simply don't see a position number.

## Key realization

The status API already returns a `status` field that distinguishes *waiting* (`pending`) from *running* (`processing`). So **no new API field is required.** The numeric `queue_position` was computed server-side but never rendered by the React app.

## Scope

### Backend — `app/routes/status.py`
- Remove `from app.services.queue_monitor import get_queue_position`.
- Remove the block (currently ~lines 124–127):
  ```python
  queue_position = None
  if status == TaskStatus.PENDING:
      queue_position = get_queue_position(task_id)
  ```
  Replace with `queue_position = None` (keep passing `queue_position=None` to `TaskStatusResponse` so the response model is unchanged — no contract break for the public `api_v1` consumers).

### Backend — `app/services/queue_monitor.py`
- Delete the now-dead `get_queue_position()` and `get_pending_task_ids()` functions (their only caller was `status.py`).
- **Bonus:** this removes the last O(N) `task:*` scan from the status-poll hot path, resolving the previously-noted follow-up by deletion rather than by building a sorted-set index.

### Frontend — `frontend/src/pages/Processing.tsx`
- In the polling-flow render block, add a branch: when not in `uploadPhase` and `task?.status === "pending"`, render the waiting message (calm "analyzing"-stage indicator + the busy copy) instead of the current `step === 'queued'` → "QUEUED 50%" path.
- Once `task?.status === "processing"`, the existing step logic runs unchanged.
- Copy lives inline (or a small local constant) in `Processing.tsx`.

## Data flow

`GET /status/{task_id}` → returns `{ status, step, ... , queue_position: null }`. Frontend polls and branches on `status`: `pending` → busy message; `processing` → step progress. No new fields, no new endpoints.

## Explicitly NOT changed

- The `server_busy` toast in `frontend/src/utils/errorMessages.ts` (*"Server is at capacity. Please try again shortly."*) — that is the **queue-full 503 rejection** (83rd+ submission), a different state. Left as-is.
- Priority logic, the `queue:inflight` counter, worker pool config, the `MAX_QUEUE_SIZE` admission gate.

## Testing

- **Backend (pytest, existing `tests/unit` + fakeredis harness):** assert `queue_monitor` no longer exposes `get_queue_position`/`get_pending_task_ids`, and that `app.routes.status` does not import them. Real verification via smoke test: a `pending` task's `/status` returns promptly with `queue_position == null`.
- **Frontend:** repo has no JS unit-test harness, so verification is `npm run build` succeeding (build emits into `static/`) plus a visual smoke check of the Processing page in the running app. This is build-and-eyeball, not unit-tested — accepted.

## Deploy

- Rebuild frontend into `static/`.
- Restart `api` (volume-mounted code picks up `status.py` / `queue_monitor.py`). Workers unaffected.

## Out of scope (noted, not doing now)

- Replacing FIFO-by-created_at ordering vs. true priority order in any position display — moot once position is removed.
