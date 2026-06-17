# In-Flight Queue Counter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the O(N) Redis scan in `get_queue_size()` with an O(1) `SCARD` against a `queue:inflight` set kept in sync on every task state change, with a periodic reconciler so it can never drift.

**Architecture:** A Redis SET `queue:inflight` holds the IDs of tasks whose status is `pending` or `processing`. Membership is maintained by one idempotent helper (`sync_inflight`) called from every status writer and creator — `SADD` on pending/processing, `SREM` on completed/failed. `get_queue_size()` becomes `SCARD`. A `reconcile_inflight()` rebuilds the set from a full scan on startup and every 60s (inside the existing cleanup thread), so any missed update self-heals. We use a SET (not INCR/DECR) because `SADD`/`SREM` are idempotent — double-fires and missed-fires cannot permanently skew the count, unlike the live-session counter which needs a floor-at-0 hack.

**Tech Stack:** Python 3.12, redis-py (`redis>=5.0.0`, already a dep), Celery, FastAPI. Tests: pytest + fakeredis (new dev deps).

## Global Constraints

- Redis client returns **bytes** (no `decode_responses`) — decode `.decode("utf-8")` when reading hash/scan values, exactly as existing code does.
- All bookkeeping must be **fail-open**: a Redis hiccup must never block a real transcription or wrongly emit a 503. Wrap set ops in try/except and, on read failure, treat the queue as not-full.
- Task hashes already carry a 7-day TTL (`expire(key, 604800)`); the `queue:inflight` set itself has **no TTL** (it is reconciled, not expired).
- `TaskStatus` values are lowercase strings: `pending`, `processing`, `completed`, `failed` (`TaskStatus.PENDING.value` etc.).
- Do **not** change `get_queue_stats()` (admin dashboard, off the hot path) or `get_pending_task_ids()` / `get_queue_position()` (status-poll path) — out of scope for this plan; note as follow-up.
- Deploy model: code is volume-mounted; uvicorn has no `--reload`. Picking up changes = `docker compose restart` of `api` + the 8 workers (no rebuild).

---

### Task 1: Test harness (pytest + fakeredis)

**Files:**
- Create: `requirements-dev.txt`
- Create: `pytest.ini`
- Create: `tests/unit/conftest.py`
- Test: `tests/unit/test_harness.py`

**Interfaces:**
- Produces: a `fake_redis` pytest fixture that returns a `fakeredis.FakeStrictRedis()` instance AND monkeypatches `app.services.redis_service.get_redis_client`, `app.services.queue_monitor.get_redis_client`, and `redis.from_url` to all return that same instance. Every later task's tests consume this fixture.

- [ ] **Step 1: Add dev dependencies**

Create `requirements-dev.txt`:
```
-r requirements.txt
pytest>=8.0
fakeredis>=2.21
```

- [ ] **Step 2: Scope pytest to the new unit dir** (the existing `tests/` holds ad-hoc QA scripts that must not be collected)

Create `pytest.ini`:
```ini
[pytest]
testpaths = tests/unit
python_files = test_*.py
```

- [ ] **Step 3: Write the shared fixture**

Create `tests/unit/conftest.py`:
```python
import pytest
import fakeredis


@pytest.fixture
def fake_redis(monkeypatch):
    """One shared in-memory Redis for every layer the code reaches."""
    fake = fakeredis.FakeStrictRedis()

    import app.services.redis_service as rs
    monkeypatch.setattr(rs, "get_redis_client", lambda: fake)

    import app.services.queue_monitor as qm
    monkeypatch.setattr(qm, "get_redis_client", lambda: fake, raising=False)

    import redis as redis_lib
    monkeypatch.setattr(redis_lib, "from_url", lambda *a, **k: fake)

    return fake
```

- [ ] **Step 4: Write a smoke test for the harness**

Create `tests/unit/test_harness.py`:
```python
def test_fake_redis_roundtrips(fake_redis):
    fake_redis.sadd("queue:inflight", "abc")
    assert fake_redis.scard("queue:inflight") == 1
    fake_redis.srem("queue:inflight", "abc")
    assert fake_redis.scard("queue:inflight") == 0
```

- [ ] **Step 5: Install and run**

Run: `cd /mnt/external/Projects/Transcriber && python -m pip install -r requirements-dev.txt && python -m pytest tests/unit/test_harness.py -v`
Expected: PASS (1 passed)

- [ ] **Step 6: Commit**

```bash
git add requirements-dev.txt pytest.ini tests/unit/conftest.py tests/unit/test_harness.py
git commit -m "test: add pytest + fakeredis harness for queue tests"
```

---

### Task 2: `sync_inflight` helper + constant in redis_service

**Files:**
- Modify: `app/services/redis_service.py` (add constants + helper near top, after imports/`logger`)
- Test: `tests/unit/test_inflight_sync.py`

**Interfaces:**
- Produces: `INFLIGHT_SET_KEY = "queue:inflight"` and `sync_inflight(client, task_id: str, status: Optional[str]) -> None` — idempotent, fail-open. `pending`/`processing` → `SADD`; any other non-empty status → `SREM`; falsy status → no-op.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_inflight_sync.py`:
```python
from app.services.redis_service import sync_inflight, INFLIGHT_SET_KEY


def test_pending_adds_member(fake_redis):
    sync_inflight(fake_redis, "t1", "pending")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 1


def test_processing_keeps_member(fake_redis):
    sync_inflight(fake_redis, "t1", "pending")
    sync_inflight(fake_redis, "t1", "processing")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 1  # still one, no duplicate


def test_completed_removes_member(fake_redis):
    sync_inflight(fake_redis, "t1", "processing")
    sync_inflight(fake_redis, "t1", "completed")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0


def test_failed_removes_member(fake_redis):
    sync_inflight(fake_redis, "t1", "processing")
    sync_inflight(fake_redis, "t1", "failed")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0


def test_none_status_is_noop(fake_redis):
    sync_inflight(fake_redis, "t1", None)
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0


def test_double_remove_is_safe(fake_redis):
    sync_inflight(fake_redis, "t1", "completed")
    sync_inflight(fake_redis, "t1", "completed")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_inflight_sync.py -v`
Expected: FAIL with `ImportError: cannot import name 'sync_inflight'`

- [ ] **Step 3: Implement the helper**

In `app/services/redis_service.py`, immediately after the `logger = logging.getLogger(__name__)` line near the top, add:
```python
from app.models import TaskStatus

INFLIGHT_SET_KEY = "queue:inflight"
_INFLIGHT_STATUSES = {TaskStatus.PENDING.value, TaskStatus.PROCESSING.value}


def sync_inflight(client, task_id: str, status) -> None:
    """Keep the queue:inflight set in step with a task's status.

    Idempotent (SADD/SREM are no-ops on repeat) and fail-open — set
    bookkeeping must never break a real task. PENDING/PROCESSING => member;
    any other non-empty status (completed/failed) => removed.
    """
    if not status:
        return
    try:
        if status in _INFLIGHT_STATUSES:
            client.sadd(INFLIGHT_SET_KEY, task_id)
        else:
            client.srem(INFLIGHT_SET_KEY, task_id)
    except Exception:
        pass
```
(If `from app.models import TaskStatus` is already imported in this file, do not duplicate it — reuse the existing import and only add the constants + function.)

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_inflight_sync.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Commit**

```bash
git add app/services/redis_service.py tests/unit/test_inflight_sync.py
git commit -m "feat(queue): add idempotent sync_inflight set helper"
```

---

### Task 3: `get_queue_size` via SCARD + `reconcile_inflight`

**Files:**
- Modify: `app/services/queue_monitor.py` (replace body of `get_queue_size`; add `reconcile_inflight`; extend the redis_service import)
- Test: `tests/unit/test_queue_size.py`

**Interfaces:**
- Consumes: `INFLIGHT_SET_KEY` from `app.services.redis_service` (Task 2).
- Produces: `get_queue_size() -> int` (now `SCARD`, fail-open to 0); `reconcile_inflight() -> int` (rebuilds the set from a `task:*` scan, returns true count).

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_queue_size.py`:
```python
from app.services.redis_service import INFLIGHT_SET_KEY
from app.services import queue_monitor


def _seed_task(fake, task_id, status):
    fake.hset(f"task:{task_id}", mapping={"status": status})


def test_get_queue_size_reads_scard(fake_redis):
    fake_redis.sadd(INFLIGHT_SET_KEY, "a", "b", "c")
    assert queue_monitor.get_queue_size() == 3


def test_reconcile_rebuilds_from_scan(fake_redis):
    _seed_task(fake_redis, "p1", "pending")
    _seed_task(fake_redis, "r1", "processing")
    _seed_task(fake_redis, "done1", "completed")
    _seed_task(fake_redis, "fail1", "failed")
    # set starts wrong on purpose (drifted)
    fake_redis.sadd(INFLIGHT_SET_KEY, "ghost")

    count = queue_monitor.reconcile_inflight()

    members = {m.decode() if isinstance(m, bytes) else m
               for m in fake_redis.smembers(INFLIGHT_SET_KEY)}
    assert count == 2
    assert members == {"p1", "r1"}  # ghost dropped, terminals excluded


def test_reconcile_ignores_derived_keys(fake_redis):
    _seed_task(fake_redis, "p1", "pending")
    fake_redis.hset("task:p1:analysis", mapping={"status": "pending"})
    fake_redis.hset("task:p1:generated:summary", mapping={"status": "pending"})

    queue_monitor.reconcile_inflight()
    assert queue_monitor.get_queue_size() == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_queue_size.py -v`
Expected: FAIL with `AttributeError: module ... has no attribute 'reconcile_inflight'` (and the scard test fails because the old `get_queue_size` scans hashes, not the set)

- [ ] **Step 3: Extend the redis_service import in queue_monitor.py**

Find the existing import line in `app/services/queue_monitor.py` that brings in `get_redis_client` from `app.services.redis_service` and add `INFLIGHT_SET_KEY`. If the file imports it as:
```python
from app.services.redis_service import get_redis_client
```
change it to:
```python
from app.services.redis_service import get_redis_client, INFLIGHT_SET_KEY
```

- [ ] **Step 4: Replace `get_queue_size` body**

Replace the entire existing `get_queue_size` function (the one that does `for key in client.scan_iter("task:*")` and counts) with:
```python
def get_queue_size() -> int:
    """Number of in-flight tasks (pending + processing).

    O(1) read of the queue:inflight set (maintained by
    redis_service.sync_inflight and periodically reconciled). Fails open —
    returns 0 on any Redis error so an infra hiccup never wrongly 503s a
    submission.
    """
    try:
        client = get_redis_client()
        return int(client.scard(INFLIGHT_SET_KEY))
    except Exception as e:
        logger.warning(f"get_queue_size scard failed, treating as empty: {e}")
        return 0
```

- [ ] **Step 5: Add `reconcile_inflight`** (place directly below `get_queue_size`)

```python
def reconcile_inflight() -> int:
    """Rebuild queue:inflight from a full task:* scan so the O(1) counter
    cannot drift (missed SREM on crash/cancel, expired keys). Returns the
    true in-flight count after reconciliation. Runs on startup and on every
    cleanup-thread tick — NOT on the submit hot path.
    """
    client = get_redis_client()
    true_ids = set()
    for key in client.scan_iter("task:*"):
        key_str = key.decode("utf-8") if isinstance(key, bytes) else key
        if ":generated:" in key_str or ":analysis" in key_str:
            continue
        task_id = key_str.split(":", 1)[1] if ":" in key_str else key_str
        status_val = client.hget(key, "status")
        if status_val is None:
            continue
        status = status_val.decode("utf-8") if isinstance(status_val, bytes) else status_val
        if status in (TaskStatus.PENDING.value, TaskStatus.PROCESSING.value):
            true_ids.add(task_id)

    pipe = client.pipeline()
    pipe.delete(INFLIGHT_SET_KEY)
    if true_ids:
        pipe.sadd(INFLIGHT_SET_KEY, *true_ids)
    pipe.execute()
    return len(true_ids)
```
(`TaskStatus` is already imported in `queue_monitor.py` — it is used by `get_queue_stats`/`cleanup_stale_tasks`. Reuse it.)

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_queue_size.py -v`
Expected: PASS (3 passed)

- [ ] **Step 7: Commit**

```bash
git add app/services/queue_monitor.py tests/unit/test_queue_size.py
git commit -m "perf(queue): get_queue_size via O(1) SCARD + reconcile_inflight"
```

---

### Task 4: Hook `sync_inflight` into every creator and status writer

**Files:**
- Modify: `app/services/transcription_service.py` (`create_task_in_redis`, ~line 157-183)
- Modify: `app/services/redis_service.py` (`update_task`, ~line 128-133; `initialize_task`, ~line 190-205)
- Modify: `app/worker/tasks.py` (`update_task_status`, after its `hset`)
- Test: `tests/unit/test_inflight_lifecycle.py`

**Interfaces:**
- Consumes: `sync_inflight`, `INFLIGHT_SET_KEY` (Task 2).
- Produces: every task create/update now keeps the set in sync as a side effect.

- [ ] **Step 1: Write the failing lifecycle test**

Create `tests/unit/test_inflight_lifecycle.py`:
```python
from app.services.redis_service import INFLIGHT_SET_KEY, update_task
from app.services import transcription_service as ts


def test_create_then_complete_lifecycle(fake_redis):
    ts.create_task_in_redis("task-1", "demo.mp3", "user-1")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 1   # pending => in set

    update_task("task-1", status="processing", step="transcribing")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 1   # still in set

    update_task("task-1", status="completed")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0   # terminal => removed


def test_failed_path_removes(fake_redis):
    ts.create_task_in_redis("task-2", "demo.mp3", "user-1")
    update_task("task-2", status="failed", error="boom")
    assert fake_redis.scard(INFLIGHT_SET_KEY) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_inflight_lifecycle.py -v`
Expected: FAIL — `scard == 0` after create (hook not wired yet)

- [ ] **Step 3: Hook `create_task_in_redis`**

In `app/services/transcription_service.py`, the function `create_task_in_redis` ends with:
```python
    # Set expiry to 7 days
    redis_client.expire(task_key, 604800)
```
Add immediately after it:
```python
    from app.services.redis_service import sync_inflight
    sync_inflight(redis_client, task_id, TaskStatus.PENDING.value)
```
(`TaskStatus` is already imported in this file — it is used inside `create_task_in_redis`'s mapping.)

- [ ] **Step 4: Hook `update_task` in redis_service**

In `app/services/redis_service.py` `update_task`, find:
```python
        # Set expiry to 7 days
        client.expire(task_key, 604800)
        logger.info(f"Updated task {task_id} in Redis with {len(update_data)} fields")
        return True
```
Insert the sync call before the `logger.info` line:
```python
        # Set expiry to 7 days
        client.expire(task_key, 604800)
        sync_inflight(client, task_id, status)
        logger.info(f"Updated task {task_id} in Redis with {len(update_data)} fields")
        return True
```
(`sync_inflight` is defined in this same module — call it directly, no import.)

- [ ] **Step 5: Hook `initialize_task` in redis_service**

In `app/services/redis_service.py` `initialize_task`, find its trailing:
```python
        client.expire(task_key, 604800)
```
Add directly after it:
```python
        sync_inflight(client, task_id, TaskStatus.PENDING.value)
```

- [ ] **Step 6: Hook `update_task_status` in worker/tasks.py**

In `app/worker/tasks.py`, locate the `hset` inside `update_task_status` (the line `client.hset(key, mapping=update_data)`). Immediately after it add:
```python
            from app.services.redis_service import sync_inflight
            sync_inflight(client, task_id, status)
```
(Match the surrounding indentation. `status` is the function's required first-after-id parameter, always set.)

- [ ] **Step 7: Run the lifecycle test**

Run: `python -m pytest tests/unit/test_inflight_lifecycle.py -v`
Expected: PASS (2 passed)

- [ ] **Step 8: Commit**

```bash
git add app/services/transcription_service.py app/services/redis_service.py app/worker/tasks.py tests/unit/test_inflight_lifecycle.py
git commit -m "feat(queue): maintain inflight set on task create/update/terminal"
```

---

### Task 5: Reconcile on startup + every cleanup tick; SREM on stale-fail

**Files:**
- Modify: `app/services/queue_monitor.py` (`cleanup_stale_tasks` to SREM failed IDs; `start_cleanup_thread` loop to call `reconcile_inflight`)
- Test: `tests/unit/test_reconcile_wiring.py`

**Interfaces:**
- Consumes: `reconcile_inflight`, `INFLIGHT_SET_KEY` (Task 3).
- Produces: drift self-heals within one cleanup interval; stale-failed tasks leave the set immediately.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_reconcile_wiring.py`:
```python
from app.services.redis_service import INFLIGHT_SET_KEY
from app.services import queue_monitor


def test_reconcile_runs_on_thread_start(fake_redis, monkeypatch):
    # A drifted ghost member with no backing task hash.
    fake_redis.sadd(INFLIGHT_SET_KEY, "ghost")

    called = {"n": 0}
    real = queue_monitor.reconcile_inflight

    def spy():
        called["n"] += 1
        return real()

    monkeypatch.setattr(queue_monitor, "reconcile_inflight", spy)

    queue_monitor.startup_reconcile()  # new tiny entrypoint

    assert called["n"] == 1
    assert queue_monitor.get_queue_size() == 0  # ghost cleared
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_reconcile_wiring.py -v`
Expected: FAIL — `AttributeError: ... 'startup_reconcile'`

- [ ] **Step 3: Add a `startup_reconcile` entrypoint + call reconcile in the loop**

In `app/services/queue_monitor.py`, add above `start_cleanup_thread`:
```python
def startup_reconcile() -> int:
    """Reconcile the inflight set once, swallowing errors. Safe to call on
    process boot before serving traffic."""
    try:
        return reconcile_inflight()
    except Exception as e:
        logger.warning(f"startup_reconcile failed (non-fatal): {e}")
        return 0
```
Then in `start_cleanup_thread`'s `loop()`, call `reconcile_inflight()` each tick. Change:
```python
        while True:
            time.sleep(interval_seconds)
            try:
                cleaned = cleanup_stale_tasks()
                if cleaned:
                    logger.info(f"Periodic cleanup: {len(cleaned)} stale tasks removed")
            except Exception as e:
                logger.error(f"Error in cleanup thread: {e}")
```
to:
```python
        startup_reconcile()
        while True:
            time.sleep(interval_seconds)
            try:
                cleaned = cleanup_stale_tasks()
                if cleaned:
                    logger.info(f"Periodic cleanup: {len(cleaned)} stale tasks removed")
                reconcile_inflight()
            except Exception as e:
                logger.error(f"Error in cleanup thread: {e}")
```

- [ ] **Step 4: SREM stale/orphan tasks immediately in `cleanup_stale_tasks`**

In `cleanup_stale_tasks`, both branches that mark a task `FAILED` (`"status": TaskStatus.FAILED.value`) append the id to `cleaned`. Directly after each such `update`/`hset` that sets FAILED, add:
```python
                client.srem(INFLIGHT_SET_KEY, task_id)
```
(Use the existing `client` handle in that function and the loop's `task_id`. Match indentation. This is belt-and-suspenders; the `reconcile_inflight()` at the end of the tick would also fix it.)

- [ ] **Step 5: Run the test**

Run: `python -m pytest tests/unit/test_reconcile_wiring.py -v`
Expected: PASS (1 passed)

- [ ] **Step 6: Commit**

```bash
git add app/services/queue_monitor.py tests/unit/test_reconcile_wiring.py
git commit -m "feat(queue): reconcile inflight on startup + each cleanup tick"
```

---

### Task 6: Full suite, deploy, smoke test, push

**Files:** none (verification + deploy)

- [ ] **Step 1: Run the full unit suite**

Run: `cd /mnt/external/Projects/Transcriber && python -m pytest tests/unit -v`
Expected: PASS (all tests from Tasks 1-5 green)

- [ ] **Step 2: Restart the services that load the changed modules**

The `api` runs the cleanup thread (reconcile) + submit gate; the 8 workers run `update_task_status`. Code is volume-mounted, so restart (no rebuild):
```bash
cd /mnt/external/Projects/Transcriber
docker compose restart api worker-1 worker-2 worker-3 worker-4 worker-5 worker-6 worker-7 worker-8
```

- [ ] **Step 3: Confirm reconcile ran and the set exists**

Run (use the actual redis container name from `docker ps`):
```bash
docker exec transcriber_api python -c "from app.services.queue_monitor import get_queue_size, reconcile_inflight; print('reconciled:', reconcile_inflight(), 'size:', get_queue_size())"
```
Expected: prints a small integer matching current pending+processing tasks (e.g. `reconciled: 0 size: 0` on an idle system).

- [ ] **Step 4: Cross-check against the scan-based stats (must agree)**

```bash
docker exec transcriber_api python -c "from app.services.queue_monitor import get_queue_size, get_queue_stats; s=get_queue_stats(); print('scard:', get_queue_size(), 'scan pending+processing:', s['queue_size'])"
```
Expected: `scard` equals `scan pending+processing`.

- [ ] **Step 5: Push**

```bash
git push origin main
```

---

## Self-Review

**Spec coverage:**
- O(1) submit check → Task 3 (`get_queue_size` SCARD). ✅
- Counter maintained on every state change → Task 4 (create, update_task, update_task_status, initialize_task). ✅
- Cannot drift → Task 3 + 5 (reconcile on startup + 60s tick; idempotent SADD/SREM; SREM on stale-fail). ✅
- Fail-open → Task 2 (`sync_inflight` try/except), Task 3 (`get_queue_size` returns 0 on error). ✅
- Don't touch dashboard/poll scans → respected (`get_queue_stats`, `get_pending_task_ids` untouched). ✅
- Deploy now → Task 6. ✅

**Placeholder scan:** No TBDs; every code step has complete code. ✅

**Type consistency:** `sync_inflight(client, task_id, status)` signature identical across Tasks 2/4. `INFLIGHT_SET_KEY` single source in `redis_service`, imported by `queue_monitor` and tests. `reconcile_inflight() -> int` consistent Tasks 3/5. ✅

## Known follow-ups (out of scope)
- `get_pending_task_ids()` / `get_queue_position()` still full-scan on every status poll — same optimization could back them with the set + a sorted index. Separate plan.
- Queue *position* shown to users is FIFO-by-created_at, which disagrees with priority-based dispatch (pro/basic/free). Cosmetic; separate fix.
