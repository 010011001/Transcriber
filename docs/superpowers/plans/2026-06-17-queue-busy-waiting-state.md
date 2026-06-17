# "Server Busy" Waiting State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show a clear "server busy, please stay" message while a transcription waits for a free worker, switch to live progress once it starts, and remove the unused server-side queue-position scan.

**Architecture:** The status API already returns `status` (`pending` = waiting, `processing` = running), so no API field is added. Backend stops computing `queue_position` and deletes the two dead scan functions. Frontend `Processing.tsx` branches on `status === "pending"` to render the busy copy. Priority dispatch is untouched.

**Tech Stack:** FastAPI (Python 3.12), Celery/Redis, React + Vite + TypeScript (frontend → built into `static/`). Backend tests: pytest + fakeredis (existing `tests/unit`).

## Global Constraints

- Waiting copy, verbatim: `Server is busy right now. Your file is in the queue and will start automatically — please keep this page open.`
- Keep the `queue_position` field on `TaskStatusResponse` (always `None`) — no public-API contract break.
- Do NOT touch: priority dispatch (`apply_async(priority=...)`), the `server_busy` 503 toast, the `queue:inflight` counter, `MAX_QUEUE_SIZE` gate, worker config.
- Backend changes are unit-tested; frontend is build-verified + visually smoke-checked (repo has no JS unit harness).
- Run backend tests with `./venv/bin/python -m pytest tests/unit`.

---

### Task 1: Backend — remove the unused queue-position scan

**Files:**
- Modify: `app/routes/status.py` (remove import line 7; replace lines 124-127)
- Modify: `app/services/queue_monitor.py` (delete `get_pending_task_ids` lines 109-142 and `get_queue_position` lines 143-158)
- Test: `tests/unit/test_no_queue_position_scan.py`

**Interfaces:**
- Produces: `queue_monitor` no longer exposes `get_pending_task_ids` / `get_queue_position`; `app.routes.status` no longer imports them. Status responses carry `queue_position=None`.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_no_queue_position_scan.py`:
```python
import app.services.queue_monitor as qm
import app.routes.status as status_mod


def test_scan_functions_deleted():
    assert not hasattr(qm, "get_queue_position")
    assert not hasattr(qm, "get_pending_task_ids")


def test_status_route_does_not_import_position():
    assert not hasattr(status_mod, "get_queue_position")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_no_queue_position_scan.py -v`
Expected: FAIL (both functions still exist / still imported)

- [ ] **Step 3: Remove the import in `app/routes/status.py`**

Delete this line (line 7):
```python
from app.services.queue_monitor import get_queue_position
```

- [ ] **Step 4: Replace the position block in `app/routes/status.py`**

Replace:
```python
    # Get queue position if task is still pending
    queue_position = None
    if status == TaskStatus.PENDING:
        queue_position = get_queue_position(task_id)
```
with:
```python
    # Queue position is no longer surfaced to clients (the UI shows a generic
    # "server busy" message keyed off status == pending). Kept as None so the
    # response model is unchanged.
    queue_position = None
```
(The `queue_position=queue_position` kwarg in the `TaskStatusResponse(...)` return stays as-is.)

- [ ] **Step 5: Delete the two dead functions in `app/services/queue_monitor.py`**

Delete the entire `get_pending_task_ids()` function (starts `def get_pending_task_ids() -> list:`, ends right before `def get_queue_position`) AND the entire `get_queue_position()` function (starts `def get_queue_position(task_id: str) -> Optional[int]:`, ends right before `def cleanup_stale_tasks`). Leave `cleanup_stale_tasks`, `get_queue_size`, `reconcile_inflight`, etc. intact.

- [ ] **Step 6: Run test + full suite to verify pass**

Run: `./venv/bin/python -m pytest tests/unit -v`
Expected: PASS (new test passes; all prior queue tests still pass)

- [ ] **Step 7: Verify the status module still imports cleanly**

Run: `./venv/bin/python -c "import app.routes.status; import app.services.queue_monitor; print('import OK')"`
Expected: `import OK`

- [ ] **Step 8: Commit**

```bash
git add app/routes/status.py app/services/queue_monitor.py tests/unit/test_no_queue_position_scan.py
git commit -m "perf(status): drop unused queue-position scan from status endpoint"
```

---

### Task 2: Frontend — "server busy" waiting state in Processing.tsx

**Files:**
- Modify: `frontend/src/pages/Processing.tsx` (derive block ~lines 150-198; title/subtitle ~lines 246-253)

**Interfaces:**
- Consumes: `task.status` (`"pending"` | `"processing"` | `"completed"` | `"failed"`) from the status API.
- Produces: a waiting UI state shown only while `status === "pending"`.

- [ ] **Step 1: Add the `isWaiting` flag + waiting copy in the derive block**

In `frontend/src/pages/Processing.tsx`, find (around line 150-154):
```tsx
  // Derive progress & step display
  let progress = 5;
  let activeStep = 0;
  let stepLabel = '';
```
Add directly after it:
```tsx
  const QUEUE_WAIT_MESSAGE =
    'Server is busy right now. Your file is in the queue and will start automatically — please keep this page open.';
  const isWaiting = !uploadPhase && task?.status === 'pending';
```

- [ ] **Step 2: Branch the progress derivation for the waiting state**

Find the `else` that begins the normal polling flow (around line 171):
```tsx
  } else {
    // Normal polling flow
    const step = task?.step || '';
```
Change the `} else {` to handle waiting first:
```tsx
  } else if (isWaiting) {
    // Accepted, waiting for a free worker — avoid a misleading progress bar.
    progress = 5;
    activeStep = 0;
    stepLabel = 'IN QUEUE';
  } else {
    // Normal polling flow
    const step = task?.step || '';
```
(The rest of the `else` body and the `if (task?.status === 'completed')` block inside it are unchanged.)

- [ ] **Step 3: Show the waiting title + message**

Find the title `<h2>` (around line 246-248):
```tsx
              <h2 className="text-2xl lg:text-3xl font-display font-bold text-on-surface mb-3">
                 {task?.status === 'completed' ? 'Transcription Complete!' : uploadPhase ? 'Preparing your file...' : 'Transcribing your file...'}
              </h2>
```
Replace the expression with:
```tsx
              <h2 className="text-2xl lg:text-3xl font-display font-bold text-on-surface mb-3">
                 {task?.status === 'completed' ? 'Transcription Complete!' : uploadPhase ? 'Preparing your file...' : isWaiting ? "You're in the queue" : 'Transcribing your file...'}
              </h2>
```
Then find the subtitle `<p>` (around line 249-253):
```tsx
              <p className="text-sm text-on-surface-variant max-w-sm mx-auto leading-relaxed">
                 {uploadPhase 
                   ? 'We are preparing your audio for transcription. This may take a moment for large files.'
                   : 'This may take a few moments. We are processing your audio through our high-fidelity architectural engine.'}
              </p>
```
Replace the expression with:
```tsx
              <p className="text-sm text-on-surface-variant max-w-sm mx-auto leading-relaxed">
                 {uploadPhase
                   ? 'We are preparing your audio for transcription. This may take a moment for large files.'
                   : isWaiting
                   ? QUEUE_WAIT_MESSAGE
                   : 'This may take a few moments. We are processing your audio through our high-fidelity architectural engine.'}
              </p>
```

- [ ] **Step 4: Type-check / build the frontend to verify it compiles**

Run: `cd frontend && npm run build`
Expected: build succeeds (no TypeScript errors), emits assets into the configured output (served from `static/`).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/Processing.tsx
git commit -m "feat(ui): show 'server busy' waiting state while transcription is queued"
```

(If `npm run build` writes built assets into `static/`, also `git add static/` and include the rebuilt bundle in this commit — match how prior frontend builds were committed; check `git status` after the build.)

---

### Task 3: Deploy, smoke test, push

**Files:** none (deploy + verification)

- [ ] **Step 1: Run the full backend unit suite**

Run: `./venv/bin/python -m pytest tests/unit -v`
Expected: all PASS.

- [ ] **Step 2: Restart the api (volume-mounted code; workers unaffected)**

```bash
cd /mnt/external/Projects/Transcriber
docker compose restart api
docker ps --filter name=transcriber_api --format '{{.Names}} {{.Status}}'
```
Expected: `transcriber_api ... (healthy)`.

- [ ] **Step 3: Smoke test — status path imports + no scan functions in the running container**

```bash
docker exec transcriber_api python -c "import app.routes.status as s, app.services.queue_monitor as q; print('status import OK'); print('has get_queue_position:', hasattr(q,'get_queue_position'))"
```
Expected: `status import OK` and `has get_queue_position: False`.

- [ ] **Step 4: Smoke test — frontend bundle served**

```bash
docker exec transcriber_api sh -c "ls -1 /app/static/assets/*.js 2>/dev/null | head" || true
```
Expected: built JS asset(s) present (confirms the rebuilt frontend is in place).

- [ ] **Step 5: Push**

```bash
git push origin main
```

---

## Self-Review

**Spec coverage:**
- Busy message while `pending` → Task 2 (isWaiting branch + copy). ✅
- Switch to live progress on `processing` → Task 2 (existing step logic untouched). ✅
- Stop computing/showing position + delete dead scan → Task 1. ✅
- Keep `queue_position` field (None) → Task 1 Step 4. ✅
- Priority / 503 toast / counter untouched → not in any task. ✅
- Backend unit-tested, frontend build-verified → Tasks 1 & 2. ✅
- Deploy + push → Task 3. ✅

**Placeholder scan:** No TBDs; every edit shows exact before/after code. ✅

**Type consistency:** `isWaiting` defined once (Task 2 Step 1) and used in Steps 2-3. `QUEUE_WAIT_MESSAGE` matches the Global Constraints verbatim copy. `queue_position` stays `Optional[int]=None`. ✅
