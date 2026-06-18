# Hermes Bug-Report & Analysis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let signed-in users file a guided bug report (optional screenshot); a self-contained AI analyst named Hermes identifies the issue from the reporter's own data and reports it to the operator on Telegram with resolve/reply buttons.

**Architecture:** A FastAPI route stores the report and enqueues a Celery task on an isolated `hermes` queue. A dedicated `hermes-worker` runs the focused analysis through the self-contained `hermes/` module (its own model, key pool, settings file, and case diary), persists findings, and sends a Telegram message. An inbound Telegram webhook handles the resolve/reply buttons; replies fan out to email + in-app notification. RL data-capture seams (diary + `record_feedback`) are built; the trainer/autonomy is out of scope.

**Tech Stack:** FastAPI, Celery (threads pool), Redis (fakeredis in tests), Supabase Postgres (service-role client), Ollama Cloud (MiniMax M3), Telegram Bot HTTP API via `httpx`, local-disk screenshot storage (`hermes/screenshots/`, shared volume — NOT R2), React + Vite + TS + axios, pytest.

## Global Constraints

- Hermes is **read-only and analysis-only**. No code edits, no DB writes outside `bug_reports`/`hermes_episodes`, no server actions, no autonomy.
- Hermes tools are **reporter-scoped**: every data lookup is pinned to `report.user_id`. No cross-user data, no logs, no raw SQL, no source files.
- Hermes owns his own settings: **behavioral params in `hermes/config.yaml`**, **secrets in env** read by Hermes's own loader. The app's `app/config` stays Hermes-agnostic.
- Hermes model: **MiniMax M3** Ollama Cloud tag, configured only in `hermes/config.yaml`. Host: `https://ollama.com`.
- Hermes uses his **own** key pool (`HERMES_OLLAMA_KEY_*`) — never the shared `OllamaKeyPool` singleton.
- Celery isolation: `analyze_bug_report` runs only on the `hermes` queue; the 8 transcription workers never consume it.
- Auth: protected routes use `Depends(require_auth)`; `user["sub"]` is the user id, `user.get("email")` the email.
- Privileged DB writes use the service-role client (`app.services.supabase_client.get_supabase_client`), mirroring `notification_service`.
- Secrets are never sent to the LLM or to Telegram.
- Tests use pytest + fakeredis and mock all network (Ollama/Telegram/Resend/Supabase). Run: `./venv/bin/python -m pytest tests/unit -v`.
- Rate limit default: `BUG_REPORT_RATE_PER_HOUR=5` per user.
- **Screenshots are stored on local disk in `hermes/screenshots/<report_id>.png`, NEVER in R2.** The `hermes/` directory is volume-mounted into both the `api` and `hermes-worker` containers so the API can write the file and the worker can read it. Filename = report UUID (not user-controlled); uploads are image-only and size-capped.

---

## File Structure

**New (backend)**
- `app/migrations/add_bug_reports.sql` — `bug_reports` + `hermes_episodes` tables.
- `app/services/rate_limit_service.py` — generic Redis fixed-window limiter.
- `app/services/hermes_context.py` — builds the reporter-scoped activity bundle + read-only data tools.
- `app/services/telegram_service.py` — outbound Telegram (message, buttons, photo) + webhook helpers.
- `app/routes/report.py` — `POST /report/bug`, `GET /report/mine`.
- `app/routes/telegram.py` — `POST /telegram/webhook`.
- `hermes/__init__.py` — public interface: `analyze`, `record_feedback`.
- `hermes/config.py` + `hermes/config.yaml` — Hermes's own settings loader + file.
- `hermes/key_pool.py` — Hermes's own Ollama key pool.
- `hermes/agent.py` — focused analysis loop.
- `hermes/episodes.py` — case diary store.
- `hermes/storage.py` — local screenshot save/read under `hermes/screenshots/`.
- `scripts/register_telegram_webhook.py` — one-off webhook registration.

**Modified (backend)**
- `app/config/__init__.py` — app-side env (`BUG_REPORT_RATE_PER_HOUR`, Telegram secrets).
- `app/services/email_service.py` — add `send_bug_reply_email`.
- `app/services/notification_service.py` — reuse `create_notification` (no change).
- `app/worker/tasks.py` — `analyze_bug_report` task.
- `app/celery_app.py` — `task_routes` for the `hermes` queue.
- `app/main.py` — mount `report` + `telegram` routers.
- `docker-compose.yml` — add `hermes-worker` service + `./hermes:/app/hermes` mount on api + worker-base.
- `.gitignore` — ignore `hermes/screenshots/`.
- `.env.example` — new keys.

**New / modified (frontend)**
- `frontend/src/lib/consoleBuffer.ts` — global console-error ring buffer.
- `frontend/src/components/ReportProblemModal.tsx` — the modal.
- `frontend/src/lib/api.ts` — add `reportBug`.
- `frontend/src/components/common/Navbar.tsx` — "Report a problem" trigger.
- `frontend/src/main.tsx` — install the console buffer at startup.

**Tests**
- `tests/unit/test_rate_limit_service.py`
- `tests/unit/test_hermes_config.py`
- `tests/unit/test_hermes_key_pool.py`
- `tests/unit/test_hermes_episodes.py`
- `tests/unit/test_hermes_agent.py`
- `tests/unit/test_hermes_context.py`
- `tests/unit/test_telegram_service.py`
- `tests/unit/test_report_route.py`
- `tests/unit/test_analyze_bug_report_task.py`
- `tests/unit/test_telegram_webhook.py`
- `tests/unit/test_email_bug_reply.py`

---

## Task 1: Database migration — `bug_reports` + `hermes_episodes`

**Files:**
- Create: `app/migrations/add_bug_reports.sql`

**Interfaces:**
- Produces: tables `bug_reports` and `hermes_episodes` with the columns later tasks read/write.

- [ ] **Step 1: Write the migration SQL**

Create `app/migrations/add_bug_reports.sql`:

```sql
-- Hermes bug-report feature migration
-- Run this in the Supabase SQL editor.

CREATE TABLE bug_reports (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  user_email TEXT,
  category TEXT NOT NULL CHECK (category IN ('transcription','billing','live','ui','other')),
  what_doing TEXT NOT NULL,
  what_wrong TEXT NOT NULL,
  what_expected TEXT,
  page_url TEXT,
  user_agent TEXT,
  client_errors JSONB DEFAULT '[]'::jsonb,
  screenshot_path TEXT,            -- filename under hermes/screenshots/ (local disk, NOT R2)
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','analyzing','analyzed','resolved','failed')),
  severity TEXT CHECK (severity IN ('low','medium','high','critical')),
  hermes JSONB,
  hermes_episode_id UUID,
  telegram_message_id BIGINT,
  resolved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_bug_reports_user_id ON bug_reports(user_id);
CREATE INDEX idx_bug_reports_status ON bug_reports(status);

ALTER TABLE bug_reports ENABLE ROW LEVEL SECURITY;

-- Reporters may read only their own reports. All writes happen via the
-- service-role key (BYPASSRLS), mirroring the notifications table.
CREATE POLICY "Users can view own bug reports"
  ON bug_reports FOR SELECT
  TO authenticated
  USING (auth.uid() = user_id);

-- Hermes's case diary. Service-role only; no end-user access.
CREATE TABLE hermes_episodes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  report_id UUID REFERENCES bug_reports(id) ON DELETE CASCADE,
  user_id UUID,
  input JSONB NOT NULL,        -- context handed to Hermes
  steps JSONB DEFAULT '[]'::jsonb,  -- tool calls / reasoning trace
  findings JSONB,              -- the analysis Hermes produced
  outcome JSONB,               -- feedback signals appended later (RL data)
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_hermes_episodes_report_id ON hermes_episodes(report_id);

ALTER TABLE hermes_episodes ENABLE ROW LEVEL SECURITY;
-- No policies → only service_role (BYPASSRLS) can touch it.
```

- [ ] **Step 2: Apply and verify**

Run the SQL in the Supabase SQL editor for project `rlmvwqbnmqlqojdxrpzr`. Verify:

```sql
SELECT table_name FROM information_schema.tables
WHERE table_name IN ('bug_reports','hermes_episodes');
```
Expected: both rows returned.

- [ ] **Step 3: Commit**

```bash
git add app/migrations/add_bug_reports.sql
git commit -m "feat(db): add bug_reports and hermes_episodes tables"
```

---

## Task 2: Redis rate limiter

**Files:**
- Create: `app/services/rate_limit_service.py`
- Test: `tests/unit/test_rate_limit_service.py`

**Interfaces:**
- Produces: `check_rate_limit(user_id: str, action: str, limit: int, window_sec: int = 3600) -> bool` — returns `True` if allowed (and counts the hit), `False` if the limit is exceeded.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_rate_limit_service.py`:

```python
import fakeredis
import pytest
from app.services import rate_limit_service


@pytest.fixture
def fake_redis(monkeypatch):
    client = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(rate_limit_service, "get_redis_client", lambda: client)
    return client


def test_allows_up_to_limit_then_blocks(fake_redis):
    allowed = [rate_limit_service.check_rate_limit("u1", "bug", limit=3) for _ in range(3)]
    assert allowed == [True, True, True]
    assert rate_limit_service.check_rate_limit("u1", "bug", limit=3) is False


def test_separate_users_have_separate_counters(fake_redis):
    for _ in range(3):
        rate_limit_service.check_rate_limit("u1", "bug", limit=3)
    assert rate_limit_service.check_rate_limit("u2", "bug", limit=3) is True


def test_window_expiry_resets(fake_redis):
    rate_limit_service.check_rate_limit("u1", "bug", limit=1, window_sec=60)
    assert rate_limit_service.check_rate_limit("u1", "bug", limit=1, window_sec=60) is False
    # Simulate window passing by deleting the key fakeredis created.
    fake_redis.flushall()
    assert rate_limit_service.check_rate_limit("u1", "bug", limit=1, window_sec=60) is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_rate_limit_service.py -v`
Expected: FAIL with `ImportError`/`AttributeError` (module/function not defined).

- [ ] **Step 3: Write minimal implementation**

Create `app/services/rate_limit_service.py`:

```python
"""Generic Redis fixed-window rate limiter."""
import logging
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


def check_rate_limit(user_id: str, action: str, limit: int, window_sec: int = 3600) -> bool:
    """Increment the per-user/action counter; return True if still within `limit`.

    Fixed window: the first hit sets a TTL of `window_sec`; the counter resets
    when the key expires. Fails OPEN (returns True) if Redis is unavailable, so
    a Redis blip never blocks a user from reporting a bug.
    """
    key = f"ratelimit:{action}:{user_id}"
    try:
        client = get_redis_client()
        count = client.incr(key)
        if count == 1:
            client.expire(key, window_sec)
        return count <= limit
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Rate limit check failed open for {key}: {e}")
        return True
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_rate_limit_service.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add app/services/rate_limit_service.py tests/unit/test_rate_limit_service.py
git commit -m "feat(api): add Redis fixed-window rate limiter"
```

---

## Task 3: Hermes config loader + `config.yaml`

**Files:**
- Create: `hermes/__init__.py` (empty for now), `hermes/config.py`, `hermes/config.yaml`
- Test: `tests/unit/test_hermes_config.py`

**Interfaces:**
- Produces: `hermes.config.load_config() -> HermesConfig` dataclass with fields
  `model: str`, `rpm_limit: int`, `rpd_limit: int`, `cooldown_sec: int`,
  `max_steps: int`, `timeout_sec: int`, `persona_prompt: str`, and
  `ollama_keys: list[str]` (secrets, read from env `HERMES_OLLAMA_KEY_1..N`).

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_hermes_config.py`:

```python
import pytest
from hermes import config as hermes_config


def test_loads_behavioral_params_from_yaml():
    cfg = hermes_config.load_config()
    assert cfg.model  # non-empty model tag
    assert cfg.max_steps >= 1
    assert cfg.timeout_sec >= 1
    assert "persona" in cfg.persona_prompt.lower() or len(cfg.persona_prompt) > 0


def test_loads_secret_keys_from_env(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    monkeypatch.setenv("HERMES_OLLAMA_KEY_2", "k2")
    cfg = hermes_config.load_config()
    assert cfg.ollama_keys[:2] == ["k1", "k2"]


def test_missing_keys_yield_empty_list(monkeypatch):
    for i in range(1, 30):
        monkeypatch.delenv(f"HERMES_OLLAMA_KEY_{i}", raising=False)
    cfg = hermes_config.load_config()
    assert cfg.ollama_keys == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_config.py -v`
Expected: FAIL (`ModuleNotFoundError: hermes`).

- [ ] **Step 3: Write the config file and loader**

Create `hermes/__init__.py`:

```python
"""Hermes — self-contained bug-analysis agent. The app hooks in via analyze() and record_feedback()."""
```

Create `hermes/config.yaml`:

```yaml
# Hermes's own settings. Behavioral + learnable params live here (version-controlled,
# future-RL-rewritable). Secrets (HERMES_OLLAMA_KEY_*, Telegram token) live in env.
model: "minimax-m3:cloud"   # TODO at deploy: pin exact MiniMax M3 Ollama Cloud tag
rpm_limit: 60
rpd_limit: 1000
cooldown_sec: 60
max_steps: 2
timeout_sec: 60
persona_prompt: |
  You are Hermes, a focused support engineer for SoundInk, an audio transcription app.
  You receive a user's bug report plus a bundle of THAT user's own recent activity.
  Identify the most likely issue quickly. You may request at most one extra lookup if needed.
  You never guess wildly and you never claim certainty you don't have.
  Respond ONLY with a JSON object:
  {"category": "...", "severity": "low|medium|high|critical",
   "root_cause": "...", "suggestion": "...", "summary": "..."}
```

Create `hermes/config.py`:

```python
"""Hermes's own configuration loader. Independent of app.config."""
import os
from dataclasses import dataclass, field
from pathlib import Path
import yaml

_CONFIG_PATH = Path(__file__).parent / "config.yaml"


@dataclass
class HermesConfig:
    model: str
    rpm_limit: int
    rpd_limit: int
    cooldown_sec: int
    max_steps: int
    timeout_sec: int
    persona_prompt: str
    ollama_keys: list = field(default_factory=list)


def _load_keys_from_env() -> list:
    keys = []
    i = 1
    while True:
        val = os.getenv(f"HERMES_OLLAMA_KEY_{i}")
        if not val:
            break
        keys.append(val.strip())
        i += 1
    return keys


def load_config() -> HermesConfig:
    data = yaml.safe_load(_CONFIG_PATH.read_text())
    return HermesConfig(
        model=data["model"],
        rpm_limit=int(data.get("rpm_limit", 60)),
        rpd_limit=int(data.get("rpd_limit", 1000)),
        cooldown_sec=int(data.get("cooldown_sec", 60)),
        max_steps=int(data.get("max_steps", 2)),
        timeout_sec=int(data.get("timeout_sec", 60)),
        persona_prompt=data["persona_prompt"],
        ollama_keys=_load_keys_from_env(),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_config.py -v`
Expected: 3 passed. (If PyYAML is missing: `./venv/bin/pip install pyyaml` — it is already a transitive dep of the stack, but install if the import fails.)

- [ ] **Step 5: Commit**

```bash
git add hermes/__init__.py hermes/config.py hermes/config.yaml tests/unit/test_hermes_config.py
git commit -m "feat(hermes): self-contained config loader + config.yaml"
```

---

## Task 4: Hermes's own key pool

**Files:**
- Create: `hermes/key_pool.py`
- Test: `tests/unit/test_hermes_key_pool.py`

**Interfaces:**
- Consumes: `hermes.config.HermesConfig`.
- Produces: `HermesKeyPool(cfg)` with `next_key() -> str` (round-robin, skips keys in cooldown) and `report_rate_limited(key: str)` (puts a key in `cooldown_sec` cooldown). Independent of the app's `OllamaKeyPool` singleton.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_hermes_key_pool.py`:

```python
import pytest
from hermes.key_pool import HermesKeyPool
from hermes.config import HermesConfig


def make_cfg(keys):
    return HermesConfig(
        model="m", rpm_limit=60, rpd_limit=1000, cooldown_sec=60,
        max_steps=2, timeout_sec=60, persona_prompt="p", ollama_keys=keys,
    )


def test_round_robins_keys():
    pool = HermesKeyPool(make_cfg(["a", "b"]))
    assert [pool.next_key() for _ in range(4)] == ["a", "b", "a", "b"]


def test_skips_cooled_down_key():
    pool = HermesKeyPool(make_cfg(["a", "b"]))
    pool.report_rate_limited("a")
    assert pool.next_key() == "b"
    assert pool.next_key() == "b"


def test_raises_when_no_keys():
    pool = HermesKeyPool(make_cfg([]))
    with pytest.raises(RuntimeError):
        pool.next_key()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_key_pool.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write minimal implementation**

Create `hermes/key_pool.py`:

```python
"""Hermes's own Ollama key pool — independent of the app's OllamaKeyPool singleton."""
import threading
import time
from hermes.config import HermesConfig


class HermesKeyPool:
    def __init__(self, cfg: HermesConfig):
        self._cfg = cfg
        self._keys = list(cfg.ollama_keys)
        self._index = 0
        self._cooldown_until = {}  # key -> epoch seconds
        self._lock = threading.Lock()

    def next_key(self) -> str:
        with self._lock:
            if not self._keys:
                raise RuntimeError("Hermes has no Ollama keys configured (HERMES_OLLAMA_KEY_*).")
            now = time.time()
            for _ in range(len(self._keys)):
                key = self._keys[self._index % len(self._keys)]
                self._index += 1
                if self._cooldown_until.get(key, 0) <= now:
                    return key
            # All keys cooling — return the soonest-available one anyway.
            return min(self._keys, key=lambda k: self._cooldown_until.get(k, 0))

    def report_rate_limited(self, key: str) -> None:
        with self._lock:
            self._cooldown_until[key] = time.time() + self._cfg.cooldown_sec
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_key_pool.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add hermes/key_pool.py tests/unit/test_hermes_key_pool.py
git commit -m "feat(hermes): dedicated key pool with cooldown rotation"
```

---

## Task 5: Hermes case diary (episodes)

**Files:**
- Create: `hermes/episodes.py`
- Test: `tests/unit/test_hermes_episodes.py`

**Interfaces:**
- Produces:
  - `record_episode(report_id: str, user_id: str, input: dict, steps: list, findings: dict) -> str` (returns episode id).
  - `record_feedback(episode_id: str, signal: dict) -> bool` (merges `signal` into `outcome`).
- Both persist via the service-role Supabase client to `hermes_episodes`.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_hermes_episodes.py`:

```python
from unittest.mock import MagicMock
from hermes import episodes


class FakeTable:
    def __init__(self, store, name):
        self.store = store
        self.name = name
        self._payload = None
        self._match = {}

    def insert(self, payload):
        self._payload = dict(payload)
        return self

    def update(self, payload):
        self._payload = dict(payload)
        self._op = "update"
        return self

    def eq(self, col, val):
        self._match[col] = val
        return self

    def execute(self):
        if getattr(self, "_op", None) == "update":
            for row in self.store:
                if all(row.get(k) == v for k, v in self._match.items()):
                    row.update(self._payload)
            return MagicMock(data=self.store)
        row = {"id": "ep-1", **self._payload}
        self.store.append(row)
        return MagicMock(data=[row])


def make_client(store):
    client = MagicMock()
    client.table.side_effect = lambda name: FakeTable(store, name)
    return client


def test_record_episode_inserts_and_returns_id(monkeypatch):
    store = []
    monkeypatch.setattr(episodes, "get_supabase_client", lambda: make_client(store))
    ep_id = episodes.record_episode("r1", "u1", {"a": 1}, [], {"severity": "low"})
    assert ep_id == "ep-1"
    assert store[0]["report_id"] == "r1"
    assert store[0]["findings"] == {"severity": "low"}


def test_record_feedback_merges_outcome(monkeypatch):
    store = [{"id": "ep-1", "outcome": None}]
    monkeypatch.setattr(episodes, "get_supabase_client", lambda: make_client(store))
    ok = episodes.record_feedback("ep-1", {"resolved": True})
    assert ok is True
    assert store[0]["outcome"] == {"resolved": True}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_episodes.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write minimal implementation**

Create `hermes/episodes.py`:

```python
"""Hermes's case diary — append-only record of every analysis, for future RL."""
import logging
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


def record_episode(report_id: str, user_id: str, input: dict, steps: list, findings: dict) -> str:
    """Insert a diary episode; return its id (or '' on failure — never raises)."""
    try:
        client = get_supabase_client()
        res = client.table("hermes_episodes").insert({
            "report_id": report_id,
            "user_id": user_id,
            "input": input,
            "steps": steps,
            "findings": findings,
        }).execute()
        return (res.data or [{}])[0].get("id", "")
    except Exception as e:
        logger.warning(f"Hermes episode record failed for report {report_id}: {e}")
        return ""


def record_feedback(episode_id: str, signal: dict) -> bool:
    """Merge a feedback signal into the episode's outcome (RL training data)."""
    if not episode_id:
        return False
    try:
        client = get_supabase_client()
        existing = client.table("hermes_episodes").select("outcome").eq("id", episode_id).execute()
        current = (existing.data or [{}])[0].get("outcome") or {}
        current.update(signal)
        client.table("hermes_episodes").update({"outcome": current}).eq("id", episode_id).execute()
        return True
    except Exception as e:
        logger.warning(f"Hermes feedback record failed for episode {episode_id}: {e}")
        return False
```

> Note: the test's `FakeTable` does not implement `select`. The `record_feedback` test seeds `outcome=None` and the fake's `update` path is what's asserted; `select().eq().execute()` returns the store rows via the fake, so `current` resolves to `{}` then merges. Keep the implementation exactly as above.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_episodes.py -v`
Expected: 2 passed. If `select` raises in the fake, extend `FakeTable` with a `select` method returning `self` (add `def select(self, *a): return self`).

- [ ] **Step 5: Commit**

```bash
git add hermes/episodes.py tests/unit/test_hermes_episodes.py
git commit -m "feat(hermes): case diary (episodes) with feedback hook"
```

---

## Task 6: Reporter-scoped context bundle + data tools

**Files:**
- Create: `app/services/hermes_context.py`
- Test: `tests/unit/test_hermes_context.py`

**Interfaces:**
- Produces:
  - `build_context(report: dict) -> dict` — the bundle handed to Hermes: the report's guided fields + page + client_errors, plus `recent_tasks` and `account_state` for `report["user_id"]`.
  - `build_data_tools(user_id: str) -> dict[str, callable]` — read-only callbacks, each pinned to `user_id`: `get_task_detail(task_id)`. (Recent tasks + account state are pre-bundled; the single optional follow-up is `get_task_detail`.)

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_hermes_context.py`:

```python
from app.services import hermes_context


def test_build_context_includes_report_and_user_bundle(monkeypatch):
    monkeypatch.setattr(hermes_context, "get_recent_tasks_for_user",
                        lambda uid, limit=10: [{"task_id": "t1", "status": "failed"}])
    monkeypatch.setattr(hermes_context, "get_user_profile",
                        lambda uid: {"subscription_tier": "free", "free_credits": 0.0})
    report = {
        "user_id": "u1", "category": "transcription",
        "what_doing": "uploading", "what_wrong": "stuck at 50%",
        "what_expected": "a transcript", "page_url": "/processing",
        "client_errors": ["Boom"],
    }
    ctx = hermes_context.build_context(report)
    assert ctx["what_wrong"] == "stuck at 50%"
    assert ctx["recent_tasks"][0]["task_id"] == "t1"
    assert ctx["account_state"]["subscription_tier"] == "free"


def test_data_tools_are_user_scoped(monkeypatch):
    captured = {}
    monkeypatch.setattr(hermes_context, "get_task_for_user",
                        lambda uid, tid: captured.update({"uid": uid, "tid": tid}) or {"task_id": tid})
    tools = hermes_context.build_data_tools("u1")
    result = tools["get_task_detail"]("t9")
    assert captured == {"uid": "u1", "tid": "t9"}
    assert result["task_id"] == "t9"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_context.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write minimal implementation**

Create `app/services/hermes_context.py`:

```python
"""Builds the reporter-scoped, read-only context + data tools lent to Hermes."""
import logging
from app.services.user_service import get_user_profile
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


def get_recent_tasks_for_user(user_id: str, limit: int = 10) -> list:
    """Recent task summaries for this user from Redis task hashes (read-only)."""
    try:
        client = get_redis_client()
        out = []
        for key in client.scan_iter(match="task:*", count=200):
            task = client.hgetall(key)
            if task.get("user_id") == user_id:
                out.append({
                    "task_id": task.get("task_id") or key.split(":", 1)[-1],
                    "status": task.get("status"),
                    "error": task.get("error"),
                    "source_name": task.get("source_name"),
                })
            if len(out) >= limit:
                break
        return out
    except Exception as e:
        logger.warning(f"get_recent_tasks_for_user failed for {user_id}: {e}")
        return []


def get_task_for_user(user_id: str, task_id: str) -> dict:
    """Full task hash, only if it belongs to this user (read-only)."""
    try:
        client = get_redis_client()
        task = client.hgetall(f"task:{task_id}")
        if task.get("user_id") != user_id:
            return {}
        return task
    except Exception as e:
        logger.warning(f"get_task_for_user failed for {user_id}/{task_id}: {e}")
        return {}


def build_context(report: dict) -> dict:
    user_id = report["user_id"]
    try:
        account = get_user_profile(user_id)
        account_state = {
            "subscription_tier": account.get("subscription_tier"),
            "free_credits": account.get("free_credits"),
            "basic_credits": account.get("basic_credits"),
            "pro_credits": account.get("pro_credits"),
        }
    except Exception:
        account_state = {}
    return {
        "category": report.get("category"),
        "what_doing": report.get("what_doing"),
        "what_wrong": report.get("what_wrong"),
        "what_expected": report.get("what_expected"),
        "page_url": report.get("page_url"),
        "client_errors": report.get("client_errors") or [],
        "recent_tasks": get_recent_tasks_for_user(user_id),
        "account_state": account_state,
    }


def build_data_tools(user_id: str) -> dict:
    """Read-only callbacks pinned to user_id. The only follow-up Hermes can make."""
    return {
        "get_task_detail": lambda task_id: get_task_for_user(user_id, task_id),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_context.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add app/services/hermes_context.py tests/unit/test_hermes_context.py
git commit -m "feat(hermes): reporter-scoped read-only context + data tools"
```

---

## Task 7: Hermes agent (`analyze`) + public interface

**Files:**
- Create: `hermes/agent.py`
- Modify: `hermes/__init__.py`
- Test: `tests/unit/test_hermes_agent.py`

**Interfaces:**
- Consumes: `hermes.config.load_config`, `hermes.key_pool.HermesKeyPool`, `hermes.episodes.record_episode`.
- Produces (exported from `hermes/__init__.py`):
  - `analyze(context: dict, data_tools: dict, report_id: str = "", user_id: str = "", chat_fn=None) -> dict` returning `{category, severity, root_cause, suggestion, summary, episode_id, used_followup}`.
  - `record_feedback(episode_id, signal)` re-exported from `hermes.episodes`.
- `chat_fn(model, messages, keypool) -> dict` is injectable so tests mock the LLM. Default calls Ollama Cloud.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_hermes_agent.py`:

```python
import json
import hermes


def make_chat_fn(responses):
    calls = {"n": 0}
    def chat_fn(model, messages, keypool):
        i = calls["n"]
        calls["n"] += 1
        return responses[min(i, len(responses) - 1)]
    chat_fn.calls = calls
    return chat_fn


def test_single_pass_returns_findings(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    final = {"content": json.dumps({
        "category": "transcription", "severity": "high",
        "root_cause": "file too big", "suggestion": "raise limit", "summary": "stuck upload",
    })}
    chat_fn = make_chat_fn([final])
    out = hermes.analyze({"what_wrong": "stuck"}, {}, chat_fn=chat_fn)
    assert out["severity"] == "high"
    assert out["root_cause"] == "file too big"
    assert chat_fn.calls["n"] == 1


def test_respects_max_steps(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    # Model keeps asking for a tool; loop must stop and still return something.
    tool_req = {"content": '{"action": "get_task_detail", "task_id": "t1"}', "wants_tool": True}
    chat_fn = make_chat_fn([tool_req])
    tools = {"get_task_detail": lambda tid: {"task_id": tid, "status": "failed"}}
    out = hermes.analyze({"what_wrong": "x"}, tools, chat_fn=chat_fn)
    assert out["severity"] in ("low", "medium", "high", "critical")
    assert chat_fn.calls["n"] <= 3  # max_steps(2) + safety


def test_llm_failure_returns_degraded(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    def boom(model, messages, keypool):
        raise RuntimeError("ollama down")
    out = hermes.analyze({"what_wrong": "x"}, {}, chat_fn=boom)
    assert out["severity"]  # degraded default present
    assert out["root_cause"]  # non-empty explanation
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_agent.py -v`
Expected: FAIL (`AttributeError: module 'hermes' has no attribute 'analyze'`).

- [ ] **Step 3: Write minimal implementation**

Create `hermes/agent.py`:

```python
"""Hermes's focused analysis loop. Reads description + bundle; at most one follow-up."""
import json
import logging
import httpx

from hermes.config import load_config
from hermes.key_pool import HermesKeyPool
from hermes.episodes import record_episode

logger = logging.getLogger(__name__)
OLLAMA_CLOUD_HOST = "https://ollama.com"

_DEGRADED = {
    "category": "other", "severity": "medium",
    "root_cause": "Hermes could not complete analysis (model unavailable or unparseable response).",
    "suggestion": "Review the raw report manually.", "summary": "Automated analysis unavailable.",
}


def _default_chat_fn(model: str, messages: list, keypool: HermesKeyPool) -> dict:
    """Call Ollama Cloud chat with one of Hermes's own keys. Returns {'content': str}."""
    key = keypool.next_key()
    resp = httpx.post(
        f"{OLLAMA_CLOUD_HOST}/api/chat",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": messages, "stream": False},
        timeout=load_config().timeout_sec,
    )
    if resp.status_code == 429:
        keypool.report_rate_limited(key)
    resp.raise_for_status()
    data = resp.json()
    return {"content": data.get("message", {}).get("content", "")}


def _parse_findings(content: str) -> dict | None:
    try:
        start = content.index("{")
        end = content.rindex("}") + 1
        obj = json.loads(content[start:end])
        if "severity" in obj and "root_cause" in obj:
            return obj
    except (ValueError, json.JSONDecodeError):
        return None
    return None


def analyze(context: dict, data_tools: dict, report_id: str = "",
            user_id: str = "", chat_fn=None) -> dict:
    cfg = load_config()
    chat = chat_fn or _default_chat_fn
    keypool = HermesKeyPool(cfg)
    messages = [
        {"role": "system", "content": cfg.persona_prompt},
        {"role": "user", "content": json.dumps(context)},
    ]
    steps, used_followup, findings = [], False, None
    try:
        for _ in range(cfg.max_steps):
            resp = chat(cfg.model, messages, keypool)
            content = resp.get("content", "")
            findings = _parse_findings(content)
            if findings:
                break
            # Treat a non-findings response as an optional single follow-up request.
            if not used_followup and resp.get("wants_tool"):
                try:
                    req = json.loads(content[content.index("{"):content.rindex("}") + 1])
                    fn = data_tools.get(req.get("action"))
                    if fn:
                        result = fn(req.get("task_id"))
                        used_followup = True
                        steps.append({"action": req.get("action"), "result": result})
                        messages.append({"role": "tool", "content": json.dumps(result)})
                        continue
                except (ValueError, json.JSONDecodeError):
                    pass
            break
    except Exception as e:
        logger.warning(f"Hermes analyze failed for report {report_id}: {e}")
        findings = None

    if not findings:
        findings = dict(_DEGRADED)

    episode_id = record_episode(report_id, user_id, context, steps, findings) if report_id else ""
    return {**findings, "episode_id": episode_id, "used_followup": used_followup}
```

Replace `hermes/__init__.py` contents with:

```python
"""Hermes — self-contained bug-analysis agent. Hook in via analyze() and record_feedback()."""
from hermes.agent import analyze
from hermes.episodes import record_feedback

__all__ = ["analyze", "record_feedback"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_hermes_agent.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add hermes/agent.py hermes/__init__.py tests/unit/test_hermes_agent.py
git commit -m "feat(hermes): focused analysis loop + public analyze()/record_feedback()"
```

---

## Task 8: Email — `send_bug_reply_email`

**Files:**
- Modify: `app/services/email_service.py` (add one function, mirroring the existing Resend `httpx` pattern)
- Test: `tests/unit/test_email_bug_reply.py`

**Interfaces:**
- Produces: `async def send_bug_reply_email(to_email: str, reply_text: str) -> bool` — sends via Resend with subject "Update on your SoundInk report".

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_email_bug_reply.py`:

```python
import asyncio
from unittest.mock import AsyncMock, patch
from app.services import email_service


def test_send_bug_reply_email_posts_to_resend():
    with patch("app.services.email_service.httpx.AsyncClient") as MockClient:
        instance = MockClient.return_value.__aenter__.return_value
        instance.post = AsyncMock(return_value=type("R", (), {"status_code": 200})())
        ok = asyncio.run(email_service.send_bug_reply_email("u@x.com", "We raised your limit."))
        assert ok is True
        args, kwargs = instance.post.call_args
        body = kwargs.get("json") or {}
        assert body.get("subject") == "Update on your SoundInk report"
        assert "u@x.com" in (body.get("to") or [])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_email_bug_reply.py -v`
Expected: FAIL (`AttributeError: send_bug_reply_email`).

- [ ] **Step 3: Write minimal implementation**

Add to `app/services/email_service.py` (match the file's existing Resend constants/imports — it already imports `httpx` and reads `settings.RESEND_API_KEY` / `settings.RESEND_FROM_EMAIL`):

```python
async def send_bug_reply_email(to_email: str, reply_text: str) -> bool:
    """Send the operator's reply to a bug reporter via Resend."""
    safe = (reply_text or "").replace("<", "&lt;").replace(">", "&gt;")
    html = f"""
<!DOCTYPE html><html><body style="font-family:'Inter',Arial,sans-serif;color:#0f172a;">
<p>Hi,</p>
<p>Thanks for reporting an issue on SoundInk. Here's an update from our team:</p>
<blockquote style="border-left:3px solid #f97316;margin:16px 0;padding:8px 16px;color:#475569;">{safe}</blockquote>
<p style="color:#94a3b8;font-size:13px;">— The SoundInk team</p>
</body></html>
"""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
                json={
                    "from": settings.RESEND_FROM_EMAIL,
                    "to": [to_email],
                    "subject": "Update on your SoundInk report",
                    "html": html,
                },
            )
            return resp.status_code in (200, 201)
    except Exception as e:
        logger.warning(f"Failed to send bug reply email to {to_email}: {e}")
        return False
```

> If `email_service.py` uses a shared helper (e.g. `_send_resend(...)`), call that instead and keep only the subject/body here. Verify the module already defines `logger` and imports `httpx` and `settings`; it does (per `send_welcome_email`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_email_bug_reply.py -v`
Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add app/services/email_service.py tests/unit/test_email_bug_reply.py
git commit -m "feat(email): send_bug_reply_email via Resend"
```

---

## Task 9: Telegram service (send report, buttons, photo)

**Files:**
- Create: `app/services/telegram_service.py`
- Modify: `app/config/__init__.py` (add Telegram settings — see code)
- Test: `tests/unit/test_telegram_service.py`

**Interfaces:**
- Consumes: `settings.TELEGRAM_BOT_TOKEN`, `settings.TELEGRAM_ADMIN_CHAT_ID`.
- Produces:
  - `format_report_text(report: dict, findings: dict) -> str`
  - `send_report(report: dict, findings: dict, screenshot_bytes: bytes | None = None) -> int | None` (returns Telegram `message_id`)
  - `answer_callback(callback_id: str)`, `edit_message_resolved(message_id: int)`, `send_force_reply(prompt: str) -> int | None`

- [ ] **Step 1: Add settings fields**

In `app/config/__init__.py`, add to the `Settings` class (match existing field style — plain class attributes read from env via the existing config mechanism):

```python
    # Hermes bug-report feature
    BUG_REPORT_RATE_PER_HOUR: int = int(os.getenv("BUG_REPORT_RATE_PER_HOUR", "5"))
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_ADMIN_CHAT_ID: str = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")
    TELEGRAM_WEBHOOK_SECRET: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
```

> Confirm `os` is imported at the top of `app/config/__init__.py` (it is). If the file uses pydantic `BaseSettings` with typed fields instead of `os.getenv`, declare the four fields with the same typed style and defaults shown above.

- [ ] **Step 2: Write the failing test**

Create `tests/unit/test_telegram_service.py`:

```python
from unittest.mock import patch, MagicMock
from app.services import telegram_service


def test_format_report_text_includes_key_fields():
    report = {"user_email": "u@x.com", "category": "transcription",
              "page_url": "/processing", "what_doing": "uploading", "what_wrong": "stuck"}
    findings = {"severity": "high", "root_cause": "too big", "suggestion": "raise limit",
                "summary": "stuck upload"}
    text = telegram_service.format_report_text(report, findings)
    assert "u@x.com" in text
    assert "high" in text.lower()
    assert "too big" in text


def test_send_report_posts_and_returns_message_id():
    report = {"id": "r1", "user_email": "u@x.com", "category": "ui",
              "page_url": "/", "what_doing": "x", "what_wrong": "y"}
    findings = {"severity": "low", "root_cause": "c", "suggestion": "s", "summary": "m"}
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"ok": True, "result": {"message_id": 4242}}
    with patch("app.services.telegram_service.settings") as s, \
         patch("app.services.telegram_service.httpx.post", return_value=fake_resp) as post:
        s.TELEGRAM_BOT_TOKEN = "tok"
        s.TELEGRAM_ADMIN_CHAT_ID = "999"
        mid = telegram_service.send_report(report, findings)
        assert mid == 4242
        url = post.call_args[0][0]
        assert "sendMessage" in url
```

- [ ] **Step 3: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_telegram_service.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Write minimal implementation**

Create `app/services/telegram_service.py`:

```python
"""Outbound Telegram Bot API helpers for Hermes bug reports."""
import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

_SEV_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"}


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"


def format_report_text(report: dict, findings: dict) -> str:
    sev = (findings.get("severity") or "medium").lower()
    return (
        f"{_SEV_EMOJI.get(sev, '🟡')} Bug report · {sev}\n"
        f"From: {report.get('user_email','?')}   Page: {report.get('page_url','?')}\n"
        f"Category: {report.get('category','?')}\n\n"
        f"Doing: {report.get('what_doing','')}\n"
        f"Wrong: {report.get('what_wrong','')}\n"
        f"Expected: {report.get('what_expected','') or '—'}\n\n"
        f"🔎 Hermes\n"
        f"Root cause: {findings.get('root_cause','')}\n"
        f"Suggestion: {findings.get('suggestion','')}\n"
        f"{findings.get('summary','')}"
    )


def _report_keyboard(report_id: str) -> dict:
    return {"inline_keyboard": [[
        {"text": "✅ Mark resolved", "callback_data": f"resolve:{report_id}"},
        {"text": "✍️ Reply to user", "callback_data": f"reply:{report_id}"},
    ]]}


def send_report(report: dict, findings: dict, screenshot_bytes: bytes | None = None) -> int | None:
    chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
    text = format_report_text(report, findings)
    keyboard = _report_keyboard(report["id"])
    try:
        if screenshot_bytes:
            resp = httpx.post(
                _api("sendPhoto"),
                data={"chat_id": chat_id, "caption": text[:1024]},
                files={"photo": ("screenshot.png", screenshot_bytes, "image/png")},
                timeout=15,
            )
            # Buttons can't ride on a multipart sendPhoto cleanly; send them as a follow-up.
            httpx.post(_api("sendMessage"), json={
                "chat_id": chat_id, "text": "Actions:", "reply_markup": keyboard}, timeout=15)
        else:
            resp = httpx.post(_api("sendMessage"), json={
                "chat_id": chat_id, "text": text, "reply_markup": keyboard}, timeout=15)
        resp.raise_for_status()
        return resp.json().get("result", {}).get("message_id")
    except Exception as e:
        logger.warning(f"Telegram send_report failed for {report.get('id')}: {e}")
        return None


def answer_callback(callback_id: str) -> None:
    try:
        httpx.post(_api("answerCallbackQuery"), json={"callback_query_id": callback_id}, timeout=10)
    except Exception as e:
        logger.warning(f"answerCallbackQuery failed: {e}")


def edit_message_resolved(message_id: int) -> None:
    try:
        httpx.post(_api("editMessageReplyMarkup"), json={
            "chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "message_id": message_id,
            "reply_markup": {"inline_keyboard": [[{"text": "✅ Resolved", "callback_data": "noop"}]]},
        }, timeout=10)
    except Exception as e:
        logger.warning(f"editMessageReplyMarkup failed: {e}")


def send_force_reply(prompt: str) -> int | None:
    try:
        resp = httpx.post(_api("sendMessage"), json={
            "chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "text": prompt,
            "reply_markup": {"force_reply": True},
        }, timeout=10)
        return resp.json().get("result", {}).get("message_id")
    except Exception as e:
        logger.warning(f"send_force_reply failed: {e}")
        return None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_telegram_service.py -v`
Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add app/services/telegram_service.py app/config/__init__.py tests/unit/test_telegram_service.py
git commit -m "feat(telegram): outbound report message + buttons + settings"
```

---

## Task 10: Report API route (`/report/bug`, `/report/mine`)

**Files:**
- Create: `app/routes/report.py`
- Modify: `app/main.py` (mount router)
- Test: `tests/unit/test_report_route.py`

**Interfaces:**
- Consumes: `require_auth`, `rate_limit_service.check_rate_limit`, `get_supabase_client`, `analyze_bug_report` (Celery task — imported lazily and `.apply_async`), `hermes.storage.save_screenshot`.
- Produces: `POST /report/bug` (multipart/form-data) → `202 {"report_id": ...}`; `GET /report/mine` → `{"reports": [...]}`.

> Requires `python-multipart` (FastAPI `Form`/`File` dependency). If `./venv/bin/python -c "import multipart"` fails, run `./venv/bin/pip install python-multipart`.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_report_route.py`:

```python
import json
from unittest.mock import MagicMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import report as report_route
from app.middleware.auth import require_auth


def build_client(store, allowed=True):
    app = FastAPI()
    app.include_router(report_route.router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}

    fake_supabase = MagicMock()
    insert_chain = fake_supabase.table.return_value.insert.return_value
    insert_chain.execute.return_value = MagicMock(data=[{"id": "r1"}])

    save_mock = MagicMock(return_value="r1.png")
    patches = [
        patch.object(report_route, "get_supabase_client", return_value=fake_supabase),
        patch.object(report_route, "check_rate_limit", return_value=allowed),
        patch.object(report_route, "enqueue_analysis"),
        patch.object(report_route, "save_screenshot", save_mock),
    ]
    for p in patches:
        p.start()
        store.append(p)
    return TestClient(app), save_mock


def test_submit_creates_report_and_enqueues():
    store = []
    client, _ = build_client(store)
    resp = client.post("/report/bug", data={
        "category": "transcription", "what_doing": "uploading",
        "what_wrong": "stuck", "page_url": "/processing",
        "client_errors": json.dumps(["boom"]),
    })
    assert resp.status_code == 202
    assert resp.json()["report_id"] == "r1"
    for p in store:
        p.stop()


def test_submit_with_screenshot_saves_locally():
    store = []
    client, save_mock = build_client(store)
    resp = client.post(
        "/report/bug",
        data={"category": "ui", "what_doing": "x", "what_wrong": "y"},
        files={"screenshot": ("shot.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert resp.status_code == 202
    save_mock.assert_called_once()
    args = save_mock.call_args[0]
    assert args[0] == "r1.png" and args[1] == b"\x89PNG\r\n\x1a\nfake"
    for p in store:
        p.stop()


def test_rate_limited_returns_429():
    store = []
    client, _ = build_client(store, allowed=False)
    resp = client.post("/report/bug", data={
        "category": "ui", "what_doing": "x", "what_wrong": "y"})
    assert resp.status_code == 429
    for p in store:
        p.stop()


def test_missing_required_field_is_422():
    store = []
    client, _ = build_client(store)
    resp = client.post("/report/bug", data={"category": "ui", "what_doing": "x"})
    assert resp.status_code == 422
    for p in store:
        p.stop()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_report_route.py -v`
Expected: FAIL (`ModuleNotFoundError: app.routes.report`).

- [ ] **Step 3: Write minimal implementation**

First create `hermes/storage.py` (local screenshot store in Hermes's own dir — NOT R2):

```python
"""Local screenshot storage in Hermes's own directory. Never uses R2."""
from pathlib import Path

SCREENSHOT_DIR = Path(__file__).parent / "screenshots"


def save_screenshot(filename: str, data: bytes) -> str:
    """Write image bytes to hermes/screenshots/<filename>; return the filename."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    (SCREENSHOT_DIR / filename).write_bytes(data)
    return filename


def read_screenshot(filename: str):
    """Read image bytes back, or None if missing. Used by the worker for Telegram."""
    if not filename:
        return None
    path = SCREENSHOT_DIR / filename
    return path.read_bytes() if path.exists() else None
```

Then create `app/routes/report.py` (multipart; saves the screenshot to local disk):

```python
"""Bug-report submission routes (multipart so an optional screenshot can ride along)."""
import json
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Form, UploadFile, File

from app.middleware.auth import require_auth
from app.config import settings
from app.services.rate_limit_service import check_rate_limit
from app.services.supabase_client import get_supabase_client
from hermes.storage import save_screenshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/report", tags=["report"])

_CATEGORIES = {"transcription", "billing", "live", "ui", "other"}
_MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024  # 5 MB


def enqueue_analysis(report_id: str) -> None:
    """Enqueue Hermes analysis on the isolated `hermes` queue (lazy import avoids
    importing Celery/task graph at module load)."""
    from app.worker.tasks import analyze_bug_report
    analyze_bug_report.apply_async(args=[report_id], queue="hermes")


@router.post("/bug", status_code=202)
async def submit_bug_report(
    category: str = Form(...),
    what_doing: str = Form(..., min_length=1, max_length=4000),
    what_wrong: str = Form(..., min_length=1, max_length=4000),
    what_expected: Optional[str] = Form(None, max_length=4000),
    page_url: Optional[str] = Form(None, max_length=2000),
    user_agent: Optional[str] = Form(None, max_length=1000),
    client_errors: Optional[str] = Form(None),   # JSON-encoded array string
    screenshot: Optional[UploadFile] = File(None),
    user=Depends(require_auth),
):
    user_id = user["sub"]
    if category not in _CATEGORIES:
        raise HTTPException(status_code=422, detail="Invalid category")
    if not check_rate_limit(user_id, "bug_report", settings.BUG_REPORT_RATE_PER_HOUR):
        raise HTTPException(status_code=429, detail="Too many reports. Please try again later.")

    try:
        errors = json.loads(client_errors) if client_errors else []
    except (ValueError, TypeError):
        errors = []
    errors = [str(e)[:1000] for e in errors][:20]

    # Validate the screenshot (image-only, size-capped) BEFORE persisting anything.
    screenshot_bytes = None
    if screenshot is not None and screenshot.filename:
        if not (screenshot.content_type or "").startswith("image/"):
            raise HTTPException(status_code=422, detail="Screenshot must be an image")
        screenshot_bytes = await screenshot.read()
        if len(screenshot_bytes) > _MAX_SCREENSHOT_BYTES:
            raise HTTPException(status_code=413, detail="Screenshot too large (max 5 MB)")

    row = {
        "user_id": user_id,
        "user_email": user.get("email"),
        "category": category,
        "what_doing": what_doing,
        "what_wrong": what_wrong,
        "what_expected": what_expected,
        "page_url": page_url,
        "user_agent": user_agent,
        "client_errors": errors,
        "status": "queued",
    }
    try:
        res = get_supabase_client().table("bug_reports").insert(row).execute()
        report_id = res.data[0]["id"]
    except Exception as e:
        logger.error(f"Failed to insert bug report for {user_id}: {e}")
        raise HTTPException(status_code=503, detail="Could not file report")

    # Save the screenshot to local disk (hermes/screenshots/<report_id>.png), NOT R2.
    if screenshot_bytes is not None:
        try:
            filename = save_screenshot(f"{report_id}.png", screenshot_bytes)
            get_supabase_client().table("bug_reports").update(
                {"screenshot_path": filename}).eq("id", report_id).execute()
        except Exception as e:
            logger.warning(f"Failed to save screenshot for {report_id}: {e}")

    enqueue_analysis(report_id)
    return {"report_id": report_id}


@router.get("/mine")
async def my_reports(user=Depends(require_auth)):
    user_id = user["sub"]
    try:
        res = (get_supabase_client().table("bug_reports")
               .select("id, category, what_wrong, status, severity, created_at")
               .eq("user_id", user_id).order("created_at", desc=True).limit(20).execute())
        return {"reports": res.data or []}
    except Exception as e:
        logger.warning(f"Failed to list reports for {user_id}: {e}")
        return {"reports": []}
```

In `app/main.py`, add the import and mount (next to the other `include_router` calls around line 160):

```python
from app.routes.report import router as report_router
app.include_router(report_router)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_report_route.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add hermes/storage.py app/routes/report.py app/main.py tests/unit/test_report_route.py
git commit -m "feat(api): multipart POST /report/bug (local screenshot) + GET /report/mine"
```

---

## Task 11: Celery task `analyze_bug_report` + queue routing

**Files:**
- Modify: `app/worker/tasks.py` (add task), `app/celery_app.py` (task route)
- Test: `tests/unit/test_analyze_bug_report_task.py`

**Interfaces:**
- Consumes: `get_supabase_client`, `hermes_context.build_context`/`build_data_tools`, `hermes.analyze`, `telegram_service.send_report`, `hermes.storage.read_screenshot`.
- Produces: `analyze_bug_report(report_id: str)` Celery task that updates the row to `analyzing` → `analyzed`/`failed`, writes findings, and sends Telegram.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_analyze_bug_report_task.py`:

```python
from unittest.mock import MagicMock, patch
from app.worker import tasks


def test_analyze_updates_row_and_sends_telegram():
    report = {"id": "r1", "user_id": "u1", "user_email": "u@x.com",
              "category": "transcription", "what_doing": "x", "what_wrong": "y",
              "client_errors": [], "screenshot_path": None}
    fake_supabase = MagicMock()
    sel = fake_supabase.table.return_value.select.return_value.eq.return_value
    sel.execute.return_value = MagicMock(data=[report])
    findings = {"category": "transcription", "severity": "high", "root_cause": "c",
                "suggestion": "s", "summary": "m", "episode_id": "ep1", "used_followup": False}

    with patch.object(tasks, "get_supabase_client", return_value=fake_supabase), \
         patch.object(tasks, "build_context", return_value={"what_wrong": "y"}), \
         patch.object(tasks, "build_data_tools", return_value={}), \
         patch.object(tasks, "hermes_analyze", return_value=findings), \
         patch.object(tasks, "send_report", return_value=4242) as send:
        tasks._run_analyze_bug_report("r1")

    send.assert_called_once()
    # The final update sets status analyzed + telegram_message_id.
    update_calls = [c for c in fake_supabase.table.return_value.update.call_args_list]
    statuses = [c.args[0].get("status") for c in update_calls if c.args]
    assert "analyzed" in statuses
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_analyze_bug_report_task.py -v`
Expected: FAIL (`AttributeError: _run_analyze_bug_report`).

- [ ] **Step 3: Write minimal implementation**

Add to `app/worker/tasks.py` (use the same Celery app import / decorator the existing transcription tasks use — `from app.celery_app import celery_app` and `@celery_app.task`):

```python
from app.services.supabase_client import get_supabase_client
from app.services.hermes_context import build_context, build_data_tools
from app.services.telegram_service import send_report
from hermes import analyze as hermes_analyze
from hermes.storage import read_screenshot


def _run_analyze_bug_report(report_id: str) -> None:
    client = get_supabase_client()
    res = client.table("bug_reports").select("*").eq("id", report_id).execute()
    if not res.data:
        return
    report = res.data[0]
    client.table("bug_reports").update({"status": "analyzing"}).eq("id", report_id).execute()
    try:
        context = build_context(report)
        tools = build_data_tools(report["user_id"])
        findings = hermes_analyze(context, tools, report_id=report_id, user_id=report["user_id"])
        screenshot = read_screenshot(report.get("screenshot_path"))
        message_id = send_report(report, findings, screenshot)
        client.table("bug_reports").update({
            "status": "analyzed",
            "severity": findings.get("severity"),
            "hermes": findings,
            "hermes_episode_id": findings.get("episode_id") or None,
            "telegram_message_id": message_id,
        }).eq("id", report_id).execute()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"analyze_bug_report failed for {report_id}: {e}")
        client.table("bug_reports").update({"status": "failed"}).eq("id", report_id).execute()
        # Degraded notification so the operator is never blind.
        try:
            send_report(report, {"severity": "medium", "root_cause": "Hermes could not analyze.",
                                 "suggestion": "Review manually.", "summary": str(e)[:200]})
        except Exception:
            pass


@celery_app.task(name="app.worker.tasks.analyze_bug_report", queue="hermes")
def analyze_bug_report(report_id: str):
    _run_analyze_bug_report(report_id)
```

In `app/celery_app.py`, add the route to the Celery config (in the `conf.update(...)` / config block):

```python
    task_routes={
        "app.worker.tasks.analyze_bug_report": {"queue": "hermes"},
    },
```

> If `task_routes` already exists, add the entry to the existing dict rather than duplicating the key.

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_analyze_bug_report_task.py -v`
Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add app/worker/tasks.py app/celery_app.py tests/unit/test_analyze_bug_report_task.py
git commit -m "feat(worker): analyze_bug_report task on isolated hermes queue"
```

---

## Task 12: Telegram webhook (resolve / reply) + reply fan-out

**Files:**
- Create: `app/routes/telegram.py`
- Modify: `app/main.py` (mount router)
- Test: `tests/unit/test_telegram_webhook.py`

**Interfaces:**
- Consumes: `settings.TELEGRAM_WEBHOOK_SECRET`, `settings.TELEGRAM_ADMIN_CHAT_ID`, `telegram_service`, `get_supabase_client`, `email_service.send_bug_reply_email`, `notification_service.create_notification`, `hermes.record_feedback`, Redis (awaiting-reply state).
- Produces: `POST /telegram/webhook` (returns `{"ok": True}` always; acts only on authorized admin updates).

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_telegram_webhook.py`:

```python
from unittest.mock import MagicMock, patch
import fakeredis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routes import telegram as tg


def build_client(store):
    app = FastAPI()
    app.include_router(tg.router)
    fake_redis = fakeredis.FakeStrictRedis(decode_responses=True)
    fake_supabase = MagicMock()
    sel = fake_supabase.table.return_value.select.return_value.eq.return_value
    sel.execute.return_value = MagicMock(data=[{"id": "r1", "user_id": "u1",
                                                "user_email": "u@x.com",
                                                "telegram_message_id": 10,
                                                "hermes_episode_id": "ep1"}])
    for p in [
        patch.object(tg, "get_redis_client", return_value=fake_redis),
        patch.object(tg, "get_supabase_client", return_value=fake_supabase),
        patch.object(tg, "settings"),
    ]:
        m = p.start(); store.append(p)
    tg.settings.TELEGRAM_WEBHOOK_SECRET = "secret"
    tg.settings.TELEGRAM_ADMIN_CHAT_ID = "999"
    return TestClient(app), fake_supabase


def test_rejects_bad_secret():
    store = []
    client, _ = build_client(store)
    resp = client.post("/telegram/webhook",
                       headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                       json={"callback_query": {"id": "c", "data": "resolve:r1",
                                                "message": {"chat": {"id": 999}}}})
    assert resp.status_code == 200  # always 200, but no action
    for p in store: p.stop()


def test_resolve_callback_marks_resolved():
    store = []
    client, fake_supabase = build_client(store)
    with patch.object(tg, "answer_callback"), \
         patch.object(tg, "edit_message_resolved"), \
         patch.object(tg, "record_feedback") as fb:
        resp = client.post("/telegram/webhook",
                           headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
                           json={"callback_query": {"id": "c", "data": "resolve:r1",
                                                    "from": {"id": 999},
                                                    "message": {"chat": {"id": 999}}}})
    assert resp.status_code == 200
    updates = [c.args[0] for c in fake_supabase.table.return_value.update.call_args_list if c.args]
    assert any(u.get("status") == "resolved" for u in updates)
    fb.assert_called_once()
    for p in store: p.stop()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_telegram_webhook.py -v`
Expected: FAIL (`ModuleNotFoundError: app.routes.telegram`).

- [ ] **Step 3: Write minimal implementation**

Create `app/routes/telegram.py`:

```python
"""Inbound Telegram webhook for Hermes bug-report buttons. Public endpoint —
secured by secret-token header AND admin chat-id match. Always returns 200."""
import asyncio
import logging
from fastapi import APIRouter, Request, Header
from typing import Optional

from app.config import settings
from app.services.redis_service import get_redis_client
from app.services.supabase_client import get_supabase_client
from app.services.telegram_service import (
    answer_callback, edit_message_resolved, send_force_reply,
)
from app.services.notification_service import create_notification
from app.services.email_service import send_bug_reply_email
from hermes import record_feedback

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/telegram", tags=["telegram"])
_REPLY_TTL = 600  # seconds the bot waits for the operator's reply text


def _is_admin(chat_id) -> bool:
    return str(chat_id) == str(settings.TELEGRAM_ADMIN_CHAT_ID)


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: Optional[str] = Header(default=None),
):
    if x_telegram_bot_api_secret_token != settings.TELEGRAM_WEBHOOK_SECRET:
        return {"ok": True}
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}

    cb = update.get("callback_query")
    msg = update.get("message")

    if cb and _is_admin(cb.get("message", {}).get("chat", {}).get("id")):
        _handle_callback(cb)
    elif msg and _is_admin(msg.get("chat", {}).get("id")) and msg.get("reply_to_message"):
        await _handle_reply_text(msg)
    return {"ok": True}


def _handle_callback(cb: dict) -> None:
    data = cb.get("data", "")
    answer_callback(cb.get("id"))
    if data.startswith("resolve:"):
        report_id = data.split(":", 1)[1]
        client = get_supabase_client()
        res = client.table("bug_reports").select("*").eq("id", report_id).execute()
        report = (res.data or [None])[0]
        if not report:
            return
        client.table("bug_reports").update(
            {"status": "resolved"}).eq("id", report_id).execute()
        if report.get("telegram_message_id"):
            edit_message_resolved(report["telegram_message_id"])
        record_feedback(report.get("hermes_episode_id"), {"resolved": True})
    elif data.startswith("reply:"):
        report_id = data.split(":", 1)[1]
        prompt_mid = send_force_reply(f"Reply to user for report {report_id}:")
        if prompt_mid:
            get_redis_client().setex(f"tg:reply:{prompt_mid}", _REPLY_TTL, report_id)


async def _handle_reply_text(msg: dict) -> None:
    prompt_mid = msg.get("reply_to_message", {}).get("message_id")
    report_id = get_redis_client().get(f"tg:reply:{prompt_mid}")
    if not report_id:
        return
    reply_text = msg.get("text", "")
    client = get_supabase_client()
    res = client.table("bug_reports").select("*").eq("id", report_id).execute()
    report = (res.data or [None])[0]
    if not report:
        return
    # Fan out: in-app notification + email.
    create_notification(
        user_id=report["user_id"], type="bug_reply",
        title="Update on your report", message=reply_text, link=None,
    )
    if report.get("user_email"):
        try:
            await send_bug_reply_email(report["user_email"], reply_text)
        except Exception as e:
            logger.warning(f"reply email failed: {e}")
    record_feedback(report.get("hermes_episode_id"), {"replied": True})
    get_redis_client().delete(f"tg:reply:{prompt_mid}")
```

In `app/main.py`, mount it next to the report router:

```python
from app.routes.telegram import router as telegram_router
app.include_router(telegram_router)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_telegram_webhook.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add app/routes/telegram.py app/main.py tests/unit/test_telegram_webhook.py
git commit -m "feat(telegram): inbound webhook — resolve/reply + reply fan-out"
```

---

## Task 13: Webhook registration script

**Files:**
- Create: `scripts/register_telegram_webhook.py`

**Interfaces:**
- A standalone script (run once after deploy) that calls Telegram `setWebhook` with the secret token.

- [ ] **Step 1: Write the script**

Create `scripts/register_telegram_webhook.py`:

```python
"""One-off: register the Telegram webhook with the secret token.

Usage:
    ./venv/bin/python scripts/register_telegram_webhook.py https://soundinked.com
"""
import sys
import httpx
from app.config import settings


def main(base_url: str) -> None:
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/setWebhook"
    resp = httpx.post(url, json={
        "url": f"{base_url.rstrip('/')}/telegram/webhook",
        "secret_token": settings.TELEGRAM_WEBHOOK_SECRET,
        "allowed_updates": ["callback_query", "message"],
    }, timeout=15)
    print(resp.status_code, resp.text)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: register_telegram_webhook.py <https-base-url>")
        sys.exit(1)
    main(sys.argv[1])
```

- [ ] **Step 2: Verify it imports (no network)**

Run: `./venv/bin/python -c "import ast; ast.parse(open('scripts/register_telegram_webhook.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 3: Commit**

```bash
git add scripts/register_telegram_webhook.py
git commit -m "chore(telegram): webhook registration script"
```

---

## Task 14: Frontend — console-error ring buffer

**Files:**
- Create: `frontend/src/lib/consoleBuffer.ts`
- Modify: `frontend/src/main.tsx` (install at startup)
- Test: `frontend/src/lib/consoleBuffer.test.ts` (vitest, if configured; otherwise manual)

**Interfaces:**
- Produces: `installConsoleBuffer()` (call once at startup) and `getRecentErrors(): string[]` (last ≤20 error strings).

- [ ] **Step 1: Write the buffer**

Create `frontend/src/lib/consoleBuffer.ts`:

```ts
const MAX = 20;
const buffer: string[] = [];

function push(entry: string) {
  buffer.push(entry.slice(0, 1000));
  if (buffer.length > MAX) buffer.shift();
}

export function installConsoleBuffer(): void {
  const orig = console.error;
  console.error = (...args: unknown[]) => {
    try {
      push(args.map((a) => (a instanceof Error ? a.message : String(a))).join(' '));
    } catch {
      /* never let logging break logging */
    }
    orig(...args);
  };
  window.addEventListener('error', (e) => push(`window.onerror: ${e.message}`));
  window.addEventListener('unhandledrejection', (e) =>
    push(`unhandledrejection: ${String((e as PromiseRejectionEvent).reason)}`),
  );
}

export function getRecentErrors(): string[] {
  return [...buffer];
}
```

- [ ] **Step 2: Install at startup**

In `frontend/src/main.tsx`, near the top (before `ReactDOM.createRoot(...)`):

```ts
import { installConsoleBuffer } from './lib/consoleBuffer';
installConsoleBuffer();
```

- [ ] **Step 3: Verify build typechecks**

Run: `cd frontend && npx tsc --noEmit`
Expected: no errors from `consoleBuffer.ts` / `main.tsx`.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/lib/consoleBuffer.ts frontend/src/main.tsx
git commit -m "feat(web): global console-error ring buffer"
```

---

## Task 15: Frontend — API helper + report modal + nav trigger

**Files:**
- Modify: `frontend/src/lib/api.ts` (add `reportBug`)
- Create: `frontend/src/components/ReportProblemModal.tsx`
- Modify: `frontend/src/components/common/Navbar.tsx` (add trigger + render modal)

**Interfaces:**
- Consumes: the `api` axios instance, `getRecentErrors`.
- Produces: `reportBug(payload)`; a modal opened from the navbar.

- [ ] **Step 1: Add the API helper**

In `frontend/src/lib/api.ts`, add (after the `api` instance is defined):

```ts
export interface BugReportPayload {
  category: string;
  what_doing: string;
  what_wrong: string;
  what_expected?: string;
  page_url?: string;
  user_agent?: string;
  client_errors?: string[];
  screenshot?: File | null; // optional image; saved server-side to hermes/screenshots (NOT R2)
}

export async function reportBug(payload: BugReportPayload): Promise<{ report_id: string }> {
  // multipart/form-data so the optional screenshot rides along in one request.
  const form = new FormData();
  form.append('category', payload.category);
  form.append('what_doing', payload.what_doing);
  form.append('what_wrong', payload.what_wrong);
  if (payload.what_expected) form.append('what_expected', payload.what_expected);
  if (payload.page_url) form.append('page_url', payload.page_url);
  if (payload.user_agent) form.append('user_agent', payload.user_agent);
  form.append('client_errors', JSON.stringify(payload.client_errors ?? []));
  if (payload.screenshot) form.append('screenshot', payload.screenshot);
  const res = await api.post('/report/bug', form);
  return res.data;
}
```

- [ ] **Step 2: Create the modal**

Create `frontend/src/components/ReportProblemModal.tsx`:

```tsx
import { useState } from 'react';
import { reportBug } from '../lib/api';
import { getRecentErrors } from '../lib/consoleBuffer';

const CATEGORIES = ['transcription', 'billing', 'live', 'ui', 'other'];

export default function ReportProblemModal({ onClose }: { onClose: () => void }) {
  const [category, setCategory] = useState('transcription');
  const [whatDoing, setWhatDoing] = useState('');
  const [whatWrong, setWhatWrong] = useState('');
  const [whatExpected, setWhatExpected] = useState('');
  const [screenshot, setScreenshot] = useState<File | null>(null);
  const [status, setStatus] = useState<'idle' | 'sending' | 'done' | 'error'>('idle');
  const [error, setError] = useState('');

  const submit = async () => {
    if (!whatDoing.trim() || !whatWrong.trim()) {
      setError('Please fill in what you were doing and what went wrong.');
      return;
    }
    setStatus('sending');
    setError('');
    try {
      await reportBug({
        category,
        what_doing: whatDoing,
        what_wrong: whatWrong,
        what_expected: whatExpected || undefined,
        page_url: window.location.pathname,
        user_agent: navigator.userAgent,
        client_errors: getRecentErrors(),
        screenshot,
      });
      setStatus('done');
    } catch (e: any) {
      setStatus('error');
      setError(
        e?.response?.status === 429
          ? 'You have sent several reports recently. Please try again later.'
          : 'Could not send your report. Please try again.',
      );
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={onClose}>
      <div
        className="w-full max-w-md rounded-2xl bg-surface p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {status === 'done' ? (
          <div className="text-center">
            <p className="text-lg font-semibold text-on-surface">Thanks — Hermes is looking into it.</p>
            <button className="mt-4 rounded-full bg-primary px-5 py-2 text-white" onClick={onClose}>
              Close
            </button>
          </div>
        ) : (
          <>
            <h2 className="mb-4 text-lg font-bold text-on-surface">Report a problem</h2>
            <label className="mb-1 block text-sm text-on-surface-variant">Category</label>
            <select
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <label className="mb-1 block text-sm text-on-surface-variant">What were you doing?</label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={2}
              value={whatDoing}
              onChange={(e) => setWhatDoing(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">What went wrong?</label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={2}
              value={whatWrong}
              onChange={(e) => setWhatWrong(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">
              What did you expect? (optional)
            </label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={2}
              value={whatExpected}
              onChange={(e) => setWhatExpected(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">
              Attach a screenshot? (optional)
            </label>
            <input
              type="file"
              accept="image/*"
              className="mb-3 w-full text-sm text-on-surface-variant"
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null;
                if (file && file.size > 5 * 1024 * 1024) {
                  setError('Screenshot must be under 5 MB.');
                  return;
                }
                setError('');
                setScreenshot(file);
              }}
            />
            {error && <p className="mb-3 text-sm text-red-500">{error}</p>}
            <div className="flex justify-end gap-2">
              <button className="rounded-full px-4 py-2 text-on-surface-variant" onClick={onClose}>
                Cancel
              </button>
              <button
                className="rounded-full bg-primary px-5 py-2 text-white disabled:opacity-50"
                disabled={status === 'sending'}
                onClick={submit}
              >
                {status === 'sending' ? 'Sending…' : 'Send'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
```

> The optional screenshot is saved server-side to `hermes/screenshots/<report_id>.png`
> on local disk (never R2). The browser sends it as part of the multipart `reportBug`
> request; the worker reads it back from that local file to attach to Telegram.

- [ ] **Step 3: Add the nav trigger**

In `frontend/src/components/common/Navbar.tsx`: import `useState` and the modal, add state, render a trigger button near the existing logout button, and render the modal conditionally:

```tsx
import { useState } from 'react';
import ReportProblemModal from '../ReportProblemModal';
// ...inside the component:
const [showReport, setShowReport] = useState(false);
// ...near the logout button in the JSX:
<button
  onClick={() => setShowReport(true)}
  title="Report a problem"
  className="text-on-surface-variant hover:text-primary transition-colors text-sm font-semibold"
>
  Report a problem
</button>
// ...at the end of the returned fragment:
{showReport && <ReportProblemModal onClose={() => setShowReport(false)} />}
```

- [ ] **Step 4: Verify build typechecks**

Run: `cd frontend && npx tsc --noEmit`
Expected: no new type errors. (Tailwind class names like `bg-surface` follow the project's existing tokens — adjust to the real token names used in `Navbar.tsx` if they differ.)

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/components/ReportProblemModal.tsx frontend/src/components/common/Navbar.tsx
git commit -m "feat(web): report-a-problem modal + nav trigger + reportBug API"
```

---

## Task 16: Deployment — `hermes-worker` container + `hermes/` mount + env example

**Files:**
- Modify: `docker-compose.yml` (add the `hermes-worker` service + `./hermes:/app/hermes` mount on api + worker-base)
- Modify: `.gitignore` (ignore `hermes/screenshots/`)
- Modify: `.env.example` (document new keys)

**Interfaces:**
- A dedicated worker consuming only the `hermes` queue, sharing `hermes/` with the api.

- [ ] **Step 1: Add the worker service**

In `docker-compose.yml`, add a new service that inherits the worker template but consumes the `hermes` queue (the 8 transcription workers have no `-Q`, so they only consume the default `celery` queue):

```yaml
  hermes-worker:
    <<: *worker-base
    container_name: transcriber_hermes_worker
    environment:
      - WORKER_NAME=hermes-worker
    command: ["python", "-m", "celery", "-A", "app.celery_app", "worker",
              "--loglevel=info", "--hostname=hermes-worker",
              "--pool=threads", "--concurrency=2", "-Q", "hermes"]
```

> The transcription workers must stay on the default queue only. Do not add `-Q`
> to them. This keeps Hermes fully isolated from the 32 transcription slots.

- [ ] **Step 2: Mount the `hermes/` directory into api + workers**

The API container writes the screenshot; the `hermes-worker` reads it. They must
share the `hermes/` directory. Add the mount to the `worker-base` template (so
`hermes-worker`, which inherits it, gets it) and to the `api` service. In
`docker-compose.yml`, under `x-worker-base: &worker-base` → `volumes:` add:

```yaml
    - ./hermes:/app/hermes
```

And under the `api` service → `volumes:` add the same line:

```yaml
    - ./hermes:/app/hermes
```

> `hermes/` is then live-mounted too, so editing `hermes/config.yaml` takes effect
> on the next worker restart without an image rebuild. Imports stay `import hermes`
> because `/app` is on the container path (same as `app.*`).

- [ ] **Step 3: Ignore stored screenshots**

Append to `.gitignore` (these are user uploads on local disk, not source):

```gitignore
hermes/screenshots/
```

- [ ] **Step 4: Document env keys**

Add to `.env.example`:

```bash
# --- Hermes bug-report feature ---
BUG_REPORT_RATE_PER_HOUR=5
TELEGRAM_BOT_TOKEN=
TELEGRAM_ADMIN_CHAT_ID=
TELEGRAM_WEBHOOK_SECRET=
# Hermes's own Ollama key pool (separate from OLLAMA_KEY_*)
HERMES_OLLAMA_KEY_1=
HERMES_OLLAMA_KEY_2=
```

- [ ] **Step 5: Validate compose**

Run: `docker compose config >/dev/null && echo OK`
Expected: `OK` (YAML + anchors parse, both `hermes` mounts present).

- [ ] **Step 6: Commit**

```bash
git add docker-compose.yml .env.example .gitignore
git commit -m "chore(deploy): hermes-worker + hermes/ volume mount + env example"
```

---

## Task 17: Full suite + integration sanity

**Files:** none (verification task)

- [ ] **Step 1: Run the full unit suite**

Run: `./venv/bin/python -m pytest tests/unit -v`
Expected: all tests pass, including the 11 new test files.

- [ ] **Step 2: Import-sanity the app**

Run: `./venv/bin/python -c "import app.main; import hermes; print('imports ok')"`
Expected: `imports ok` (no import-time errors from the new routers/modules).

- [ ] **Step 3: Commit (if any fixups were needed)**

```bash
git add -A
git commit -m "test: green full unit suite for Hermes bug-report feature"
```

---

## Self-Review

**Spec coverage:**
- Report modal + guided prompts + auto-capture → Tasks 14, 15. ✅
- Screenshot (local disk, NOT R2) → `screenshot_path` column (Task 1), `hermes/storage.py` save/read (Task 10), multipart upload + local save in route (Task 10), read + sent to Telegram by worker (Tasks 11, 9), modal file input + multipart `reportBug` (Task 15), shared `hermes/` mount (Task 16). ✅ Fully covered.
- `bug_reports` table + RLS → Task 1. ✅
- Rate limit → Task 2 + Task 10. ✅
- Hermes self-contained (config file, own key pool, agent, diary, interface) → Tasks 3–7. ✅
- Reporter-scoped read-only tools → Task 6. ✅
- Telegram send + buttons → Task 9; webhook + resolve/reply → Task 12. ✅
- Reply fan-out (email + in-app) → Tasks 8, 12. ✅
- Celery isolation (hermes queue + dedicated worker) → Tasks 11, 16. ✅
- Config: secrets in env, behavior in `hermes/config.yaml` → Tasks 3, 9, 16. ✅
- Security (webhook auth, RLS, secrets withheld) → Tasks 1, 9, 12. ✅
- RL seams (diary + `record_feedback`) → Tasks 5, 7, 12. ✅
- Testing → every backend task is TDD; Task 17 runs the suite. ✅

**Placeholder scan:** The only `TODO` is the MiniMax M3 tag in `hermes/config.yaml`, which is the spec's named deploy-time open item (§12) and surfaced in the configuration guide — not a plan gap.

**Type consistency:** `analyze(context, data_tools, report_id, user_id, chat_fn)` is used consistently (Tasks 7, 11). `findings` dict keys (`category, severity, root_cause, suggestion, summary, episode_id, used_followup`) match across agent (7), task (11), telegram_service (9). `check_rate_limit(user_id, action, limit, window_sec)` matches (Tasks 2, 10). `send_report(report, findings, screenshot_bytes)` matches (Tasks 9, 11). `record_feedback(episode_id, signal)` matches (Tasks 5, 7, 12).

## Notes for the implementer

- Confirm the Celery decorator/app-name used by existing tasks in `app/worker/tasks.py` and mirror it exactly for `analyze_bug_report`.
- Confirm whether `app/config/__init__.py` uses pydantic `BaseSettings` (typed fields) or `os.getenv`; declare the four new settings in the matching style.
- Pin the exact MiniMax M3 Ollama Cloud tag in `hermes/config.yaml` and verify whether it supports native tool-calling. If it does, you may upgrade the single follow-up in `hermes/agent.py` to native `tools=`; the structured-prompt path already works without it.
- Verify the Tailwind token names in `Navbar.tsx`/the modal match the project's design tokens.
