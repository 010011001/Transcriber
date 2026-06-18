# Hermes Sentry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Hermes a proactive sentry that sweeps platform health on a schedule, records incidents to his memory, and sends severity-routed Telegram alerts (with recall of past similar incidents) — report-only, no auto-fix.

**Architecture:** A pluggable check registry under `hermes/sentry/`; a Celery-beat sweep (on the isolated `hermes` queue) runs every check, dedups via Redis, stores incidents to `hermes_incidents`, LLM-explains high/critical ones, and routes alerts (immediate vs digest) to Telegram. Rules detect; the LLM only explains.

**Tech Stack:** Python, Celery (beat + `hermes` queue), Redis (fakeredis in tests), Supabase (service-role client), Hermes's own MiniMax M3 key pool, Telegram Bot API via httpx, pytest.

## Global Constraints
- Report-only: checks read Redis/DB/health endpoints; the only writes are to `hermes_incidents` + Redis dedup keys. No app-state mutation, no auto-fix.
- Runs ONLY on the `hermes` Celery queue (never competes with transcription).
- Lives in `hermes/sentry/` — part of the self-contained Hermes module; uses his own key pool + `minimax-m3:cloud`.
- One check raising must NEVER abort the sweep (each wrapped in try/except → treated as no-incident).
- Thresholds live in `hermes/config.yaml` under `sentry:`; `enabled: false` is a kill-switch.
- Tests: pytest + fakeredis; mock all network/DB. Run: `./venv/bin/python -m pytest tests/unit -v`.
- Severity values: exactly `low|medium|high|critical`. high/critical → immediate; low/medium → digest.

## File Structure
**New:** `hermes/sentry/__init__.py`, `settings.py`, `checks.py`, `incidents.py`, `explain.py`, `alerting.py`, `sweep.py`; `app/migrations/add_hermes_incidents.sql`; tests `tests/unit/test_sentry_{settings,checks,incidents,alerting,sweep}.py`.
**Changed:** `hermes/config.py` (load `sentry` block), `hermes/config.yaml` (`sentry:` block), `app/worker/tasks.py` (2 tasks), `app/celery_app.py` (routes + beat).

---

## Task 1: `hermes_incidents` migration

**Files:** Create `app/migrations/add_hermes_incidents.sql`

- [ ] **Step 1: Write the migration**

```sql
-- Hermes sentry incidents (his health-monitoring memory)
CREATE TABLE hermes_incidents (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  check_key TEXT NOT NULL,
  category TEXT NOT NULL,
  severity TEXT NOT NULL CHECK (severity IN ('low','medium','high','critical')),
  title TEXT NOT NULL,
  detail TEXT,
  metric JSONB DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
  llm_explanation TEXT,
  recall JSONB DEFAULT '[]'::jsonb,
  digested BOOLEAN DEFAULT FALSE,
  fired_at TIMESTAMPTZ DEFAULT now(),
  resolved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX idx_hermes_incidents_check_key ON hermes_incidents(check_key, created_at DESC);
CREATE INDEX idx_hermes_incidents_status ON hermes_incidents(status);
ALTER TABLE hermes_incidents ENABLE ROW LEVEL SECURITY;
-- service_role only (no policies) — internal ops data.
```

- [ ] **Step 2: Apply** (psql not installed; apply via psycopg2 from host, as in the bug-report deploy, OR Supabase SQL editor). Verify `hermes_incidents` exists.
- [ ] **Step 3: Commit** `git add app/migrations/add_hermes_incidents.sql && git commit -m "feat(db): hermes_incidents table"`

---

## Task 2: Sentry settings loader

**Files:** Modify `hermes/config.py`; Create `hermes/sentry/__init__.py` (empty), `hermes/sentry/settings.py`; Test `tests/unit/test_sentry_settings.py`

**Interfaces:** Produces `hermes.sentry.settings.scfg() -> dict` (thresholds with defaults merged over `hermes/config.yaml`'s `sentry:` block).

- [ ] **Step 1: Failing test** — `tests/unit/test_sentry_settings.py`

```python
from hermes.sentry import settings as s


def test_defaults_present():
    cfg = s.scfg()
    assert cfg["stuck_pending_sec"] >= 1
    assert cfg["min_workers"] >= 1
    assert cfg["enabled"] in (True, False)
    assert cfg["recall_count"] >= 1
```

- [ ] **Step 2: Run** `./venv/bin/python -m pytest tests/unit/test_sentry_settings.py -v` → FAIL (module missing).

- [ ] **Step 3: Implement.** In `hermes/config.py`, add `sentry: dict = field(default_factory=dict)` to `HermesConfig` and in `load_config()` add `sentry=data.get("sentry", {}) or {}` to the constructor. Create `hermes/sentry/__init__.py` (empty). Create `hermes/sentry/settings.py`:

```python
"""Sentry thresholds: defaults merged with hermes/config.yaml `sentry:` block."""
from hermes.config import load_config

_DEFAULTS = {
    "sweep_interval_sec": 120, "digest_interval_sec": 3600, "cooldown_sec": 1800,
    "stuck_pending_sec": 900, "failed_spike": 10, "min_workers": 8,
    "payment_fails": 3, "abuse_tasks": 50, "recall_count": 3, "enabled": True,
}


def scfg() -> dict:
    cfg = dict(_DEFAULTS)
    cfg.update(load_config().sentry or {})
    return cfg
```

- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git add hermes/config.py hermes/sentry/__init__.py hermes/sentry/settings.py tests/unit/test_sentry_settings.py && git commit -m "feat(sentry): settings loader"`

Also add the `sentry:` block to `hermes/config.yaml`:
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
  enabled: true
```

---

## Task 3: Check registry framework

**Files:** Create `hermes/sentry/checks.py` (framework only); Test `tests/unit/test_sentry_checks.py` (framework part)

**Interfaces:** Produces `Incident` dataclass (`check_key, category, severity, title, detail, metric`), `Check` dataclass (`key, category, run`), `REGISTRY: list[Check]`, decorator `@check(key, category)`, and `run_check_safely(chk) -> Optional[Incident]`.

- [ ] **Step 1: Failing test** — `tests/unit/test_sentry_checks.py`

```python
from hermes.sentry import checks


def test_registry_and_safe_run():
    @checks.check("dummy_ok", "pipeline")
    def _ok():
        return checks.Incident("dummy_ok", "pipeline", "low", "t", "d")

    @checks.check("dummy_boom", "pipeline")
    def _boom():
        raise RuntimeError("boom")

    by_key = {c.key: c for c in checks.REGISTRY}
    assert checks.run_check_safely(by_key["dummy_ok"]).severity == "low"
    assert checks.run_check_safely(by_key["dummy_boom"]) is None  # exception swallowed
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement** `hermes/sentry/checks.py` (framework at top; real checks appended in Task 5):

```python
"""Sentry check registry. Each check returns an Incident or None. Read-only."""
import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

logger = logging.getLogger(__name__)


@dataclass
class Incident:
    check_key: str
    category: str
    severity: str  # low|medium|high|critical
    title: str
    detail: str
    metric: dict = field(default_factory=dict)


@dataclass
class Check:
    key: str
    category: str
    run: Callable[[], Optional["Incident"]]


REGISTRY: list = []


def check(key: str, category: str):
    def deco(fn):
        REGISTRY.append(Check(key=key, category=category, run=fn))
        return fn
    return deco


def run_check_safely(chk: Check) -> Optional[Incident]:
    try:
        return chk.run()
    except Exception as e:
        logger.warning(f"sentry check '{chk.key}' raised: {e}")
        return None
```

- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git add hermes/sentry/checks.py tests/unit/test_sentry_checks.py && git commit -m "feat(sentry): check registry framework"`

---

## Task 4: Incidents store, recall, dedup

**Files:** Create `hermes/sentry/incidents.py`; Test `tests/unit/test_sentry_incidents.py`

**Interfaces:**
- Consumes: `Incident` (Task 3), `get_supabase_client`, `get_redis_client`, `scfg`.
- Produces:
  - `record(inc: Incident) -> str` (insert; returns id)
  - `recall(inc: Incident) -> list` (recent resolved same-check_key rows)
  - `should_alert(check_key: str, severity: str) -> bool`
  - `open_incident(check_key: str, severity: str) -> None`
  - `active_keys() -> list[str]`
  - `resolve(check_key: str) -> None`
  - `mark_for_digest(inc_id: str) -> None`, `pending_digest() -> list`, `mark_digested(ids: list) -> None`

- [ ] **Step 1: Failing test** — `tests/unit/test_sentry_incidents.py`

```python
import fakeredis
import pytest
from unittest.mock import MagicMock
from hermes.sentry import incidents
from hermes.sentry.checks import Incident


@pytest.fixture
def fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(incidents, "get_redis_client", lambda: r)
    return r


def test_should_alert_new_then_cooldown(fake_redis):
    assert incidents.should_alert("c1", "high") is True   # new
    incidents.open_incident("c1", "high")
    assert incidents.should_alert("c1", "high") is False  # within cooldown, same severity


def test_should_alert_on_escalation(fake_redis):
    incidents.open_incident("c1", "low")
    assert incidents.should_alert("c1", "critical") is True  # severity escalated


def test_active_keys_and_resolve(fake_redis, monkeypatch):
    monkeypatch.setattr(incidents, "get_supabase_client", lambda: MagicMock())
    incidents.open_incident("c1", "high")
    incidents.open_incident("c2", "low")
    assert set(incidents.active_keys()) == {"c1", "c2"}
    incidents.resolve("c1")
    assert set(incidents.active_keys()) == {"c2"}
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement** `hermes/sentry/incidents.py`:

```python
"""Incident persistence (hermes_incidents) + Redis dedup state + recall."""
import json
import logging
import time
from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from hermes.sentry.checks import Incident
from hermes.sentry.settings import scfg

logger = logging.getLogger(__name__)
_SEV_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_ACTIVE_PREFIX = "sentry:active:"


def record(inc: Incident) -> str:
    try:
        res = get_supabase_client().table("hermes_incidents").insert({
            "check_key": inc.check_key, "category": inc.category, "severity": inc.severity,
            "title": inc.title, "detail": inc.detail, "metric": inc.metric, "status": "open",
        }).execute()
        return (res.data or [{}])[0].get("id", "")
    except Exception as e:
        logger.warning(f"incident record failed for {inc.check_key}: {e}")
        return ""


def recall(inc: Incident) -> list:
    try:
        n = scfg()["recall_count"]
        res = (get_supabase_client().table("hermes_incidents")
               .select("detail, resolved_at, created_at, llm_explanation")
               .eq("check_key", inc.check_key).eq("status", "resolved")
               .order("created_at", desc=True).limit(n).execute())
        return res.data or []
    except Exception as e:
        logger.warning(f"recall failed for {inc.check_key}: {e}")
        return []


def _active(check_key: str):
    raw = get_redis_client().get(f"{_ACTIVE_PREFIX}{check_key}")
    return json.loads(raw) if raw else None


def should_alert(check_key: str, severity: str) -> bool:
    st = _active(check_key)
    if not st:
        return True  # brand-new incident
    if _SEV_RANK[severity] > _SEV_RANK.get(st.get("severity", "low"), 1):
        return True  # escalated
    cooldown = scfg()["cooldown_sec"]
    return (time.time() - st.get("last_alert", 0)) >= cooldown


def open_incident(check_key: str, severity: str) -> None:
    get_redis_client().set(f"{_ACTIVE_PREFIX}{check_key}",
                           json.dumps({"severity": severity, "last_alert": time.time()}))


def active_keys() -> list:
    client = get_redis_client()
    return [k.split(_ACTIVE_PREFIX, 1)[-1] for k in client.scan_iter(match=f"{_ACTIVE_PREFIX}*")]


def resolve(check_key: str) -> None:
    get_redis_client().delete(f"{_ACTIVE_PREFIX}{check_key}")
    try:
        from datetime import datetime, timezone
        (get_supabase_client().table("hermes_incidents")
         .update({"status": "resolved", "resolved_at": datetime.now(timezone.utc).isoformat()})
         .eq("check_key", check_key).eq("status", "open").execute())
    except Exception as e:
        logger.warning(f"resolve DB update failed for {check_key}: {e}")


def mark_for_digest(inc_id: str) -> None:
    if inc_id:
        get_redis_client().sadd("sentry:digest_pending", inc_id)


def pending_digest() -> list:
    return list(get_redis_client().smembers("sentry:digest_pending"))


def mark_digested(ids: list) -> None:
    if ids:
        get_redis_client().srem("sentry:digest_pending", *ids)
```

- [ ] **Step 4: Run** → PASS (3 tests).
- [ ] **Step 5: Commit** `git add hermes/sentry/incidents.py tests/unit/test_sentry_incidents.py && git commit -m "feat(sentry): incident store, recall, dedup state"`

---

## Task 5: The checks (all four categories)

**Files:** Modify `hermes/sentry/checks.py` (append checks); Test `tests/unit/test_sentry_checks.py` (append)

**Interfaces:** Consumes the framework (Task 3), `get_redis_client`, `get_supabase_client`, `celery_app`, `httpx`, `scfg`. Produces registered checks: `stuck_pending_tasks`, `failed_task_spike`, `inflight_mismatch`, `external_health_probe`, `worker_liveness`, `redis_reachable`, `key_pool_health`, `payment_failures`, `upload_abuse`.

- [ ] **Step 1: Failing tests** (append to `tests/unit/test_sentry_checks.py`)

```python
import time, json, fakeredis
from unittest.mock import patch
from hermes.sentry import checks as C


def _seed_task(r, tid, status, age_sec=0, user="u1"):
    r.hset(f"task:{tid}", mapping={"task_id": tid, "status": status,
           "user_id": user, "created_at": str(time.time() - age_sec)})


def test_stuck_pending_fires(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    _seed_task(r, "t1", "pending", age_sec=1200)   # > 900s
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    inc = C._stuck_pending_tasks()
    assert inc and inc.severity == "high" and "1" in inc.detail


def test_stuck_pending_quiet_when_fresh(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    _seed_task(r, "t1", "pending", age_sec=10)
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    assert C._stuck_pending_tasks() is None


def test_external_probe_fires_on_non200(monkeypatch):
    class R:  # fake response
        status_code = 502
    monkeypatch.setattr(C.httpx, "get", lambda *a, **k: R())
    inc = C._external_health_probe()
    assert inc and inc.severity == "critical"


def test_redis_reachable_fires_on_failure(monkeypatch):
    class Boom:
        def ping(self): raise RuntimeError("down")
    monkeypatch.setattr(C, "get_redis_client", lambda: Boom())
    inc = C._redis_reachable()
    assert inc and inc.severity == "critical"
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement** — append to `hermes/sentry/checks.py`:

```python
import time
import httpx
from typing import Optional
from app.services.redis_service import get_redis_client
from app.services.supabase_client import get_supabase_client
from hermes.sentry.settings import scfg


# ── pipeline ──────────────────────────────────────────────
@check("stuck_pending_tasks", "pipeline")
def _stuck_pending_tasks() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    limit = scfg()["stuck_pending_sec"]
    stuck = []
    for key in r.scan_iter(match="task:*", count=300):
        h = r.hgetall(key)
        if h.get("status") == "pending":
            try:
                if now - float(h.get("created_at") or now) > limit:
                    stuck.append(h.get("task_id") or key.split(":", 1)[-1])
            except (TypeError, ValueError):
                pass
    if stuck:
        return Incident("stuck_pending_tasks", "pipeline", "high",
                        "Transcriptions stuck pending",
                        f"{len(stuck)} task(s) pending > {limit}s and not processing.",
                        {"count": len(stuck), "task_ids": stuck[:10]})
    return None


@check("failed_task_spike", "pipeline")
def _failed_task_spike() -> Optional[Incident]:
    r = get_redis_client()
    n = 0
    for key in r.scan_iter(match="task:*", count=300):
        if r.hget(key, "status") == "failed":
            n += 1
    thresh = scfg()["failed_spike"]
    if n > thresh:
        return Incident("failed_task_spike", "pipeline", "medium",
                        "Elevated failed transcriptions",
                        f"{n} failed tasks present (> {thresh}).", {"count": n})
    return None


@check("inflight_mismatch", "pipeline")
def _inflight_mismatch() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    phantom = []
    for tid in r.smembers("queue:inflight"):
        h = r.hgetall(f"task:{tid}")
        st = h.get("status")
        age = now - float(h.get("created_at") or now) if h.get("created_at") else 1e9
        if st != "processing" and age > 600:
            phantom.append(tid)
    if phantom:
        return Incident("inflight_mismatch", "pipeline", "medium",
                        "Phantom inflight entries",
                        f"{len(phantom)} inflight task(s) not actually processing.",
                        {"count": len(phantom)})
    return None


# ── infra ─────────────────────────────────────────────────
@check("external_health_probe", "infra")
def _external_health_probe() -> Optional[Incident]:
    targets = ["https://api.soundinked.com/health", "https://soundinked.com/"]
    bad = []
    for url in targets:
        try:
            if httpx.get(url, timeout=10).status_code != 200:
                bad.append(url)
        except Exception:
            bad.append(url)
    if bad:
        return Incident("external_health_probe", "infra", "critical",
                        "Public endpoint unhealthy",
                        f"Non-200 / unreachable: {', '.join(bad)}", {"urls": bad})
    return None


@check("worker_liveness", "infra")
def _worker_liveness() -> Optional[Incident]:
    from app.celery_app import celery_app
    try:
        pong = celery_app.control.inspect(timeout=5).ping() or {}
    except Exception:
        pong = {}
    names = list(pong.keys())
    workers = [n for n in names if "worker-" in n and "hermes" not in n]
    hermes_up = any("hermes-worker" in n for n in names)
    min_w = scfg()["min_workers"]
    if len(workers) < min_w or not hermes_up:
        return Incident("worker_liveness", "infra", "critical", "Workers missing",
                        f"{len(workers)}/{min_w} transcription workers; hermes-worker={'up' if hermes_up else 'DOWN'}.",
                        {"workers": len(workers), "hermes_up": hermes_up})
    return None


@check("redis_reachable", "infra")
def _redis_reachable() -> Optional[Incident]:
    try:
        get_redis_client().ping()
        return None
    except Exception as e:
        return Incident("redis_reachable", "infra", "critical", "Redis unreachable",
                        f"Redis ping failed: {e}", {})


# ── resource ──────────────────────────────────────────────
@check("key_pool_health", "resource")
def _key_pool_health() -> Optional[Incident]:
    # Best-effort: hit internal workers health; degrade gracefully if shape differs.
    try:
        data = httpx.get("https://api.soundinked.com/api/workers/health", timeout=10).json()
    except Exception:
        return None
    banned = 0
    try:
        for w in (data.get("workers") or data.get("pools") or []):
            banned += int(w.get("banned_keys", 0) or 0)
    except Exception:
        return None
    if banned >= 3:
        return Incident("key_pool_health", "resource", "high", "Key pool degraded",
                        f"{banned} keys banned/exhausted across pools.", {"banned": banned})
    return None


# ── business ──────────────────────────────────────────────
@check("payment_failures", "business")
def _payment_failures() -> Optional[Incident]:
    from datetime import datetime, timezone, timedelta
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    try:
        res = (get_supabase_client().table("payments")
               .select("id", count="exact").eq("status", "failed")
               .gte("created_at", since).execute())
        n = res.count or 0
    except Exception:
        return None  # table/columns absent -> degrade silently
    thresh = scfg()["payment_fails"]
    if n > thresh:
        return Incident("payment_failures", "business", "high", "Payment failures",
                        f"{n} failed payments in the last hour (> {thresh}).", {"count": n})
    return None


@check("upload_abuse", "business")
def _upload_abuse() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    counts: dict = {}
    for key in r.scan_iter(match="task:*", count=300):
        h = r.hgetall(key)
        try:
            if now - float(h.get("created_at") or 0) < 900:  # last 15 min
                counts[h.get("user_id")] = counts.get(h.get("user_id"), 0) + 1
        except (TypeError, ValueError):
            pass
    thresh = scfg()["abuse_tasks"]
    hot = [(u, c) for u, c in counts.items() if u and c > thresh]
    if hot:
        u, c = max(hot, key=lambda x: x[1])
        return Incident("upload_abuse", "business", "medium", "Possible upload abuse",
                        f"User {u} submitted {c} tasks in 15 min (> {thresh}).",
                        {"user_id": u, "count": c})
    return None
```

- [ ] **Step 4: Run** `./venv/bin/python -m pytest tests/unit/test_sentry_checks.py -v` → all PASS.
- [ ] **Step 5: Commit** `git add hermes/sentry/checks.py tests/unit/test_sentry_checks.py && git commit -m "feat(sentry): checks across pipeline/infra/resource/business"`

---

## Task 6: LLM explanation

**Files:** Create `hermes/sentry/explain.py`; (tested via sweep with a mock)

**Interfaces:** Produces `explain(inc: Incident, recall: list, chat_fn=None) -> str`. Reuses `HermesKeyPool` + `load_config()`; `chat_fn(model, messages, keypool) -> {"content": str}` injectable for tests. Failure → returns the incident detail (degraded).

- [ ] **Step 1: Implement** `hermes/sentry/explain.py`:

```python
"""Hermes LLM explanation for high/critical incidents (his own key pool/model)."""
import json
import logging
from hermes.config import load_config
from hermes.key_pool import HermesKeyPool
from hermes.agent import _default_chat_fn
from hermes.sentry.checks import Incident

logger = logging.getLogger(__name__)
_PERSONA = ("You are Hermes, an SRE watching the SoundInk platform. Given an incident "
            "and any recall of past similar incidents, write 2-4 short lines: what is most "
            "likely wrong and what to check first. Be concrete. No fluff, no JSON.")


def explain(inc: Incident, recall: list, chat_fn=None) -> str:
    cfg = load_config()
    chat = chat_fn or _default_chat_fn
    try:
        keypool = HermesKeyPool(cfg)
        payload = {"incident": {"title": inc.title, "severity": inc.severity,
                                "detail": inc.detail, "metric": inc.metric},
                   "recall": recall}
        msgs = [{"role": "system", "content": _PERSONA},
                {"role": "user", "content": json.dumps(payload)}]
        out = chat(cfg.model, msgs, keypool).get("content", "").strip()
        return out or inc.detail
    except Exception as e:
        logger.warning(f"sentry explain failed for {inc.check_key}: {e}")
        return inc.detail
```

- [ ] **Step 2: Quick import check** `./venv/bin/python -c "from hermes.sentry.explain import explain; print('ok')"` → `ok`.
- [ ] **Step 3: Commit** `git add hermes/sentry/explain.py && git commit -m "feat(sentry): LLM incident explanation"`

---

## Task 7: Alerting (Telegram)

**Files:** Create `hermes/sentry/alerting.py`; Test `tests/unit/test_sentry_alerting.py`

**Interfaces:** Consumes `app.services.telegram_service` (`_api`), `settings`, `Incident`. Produces `send_incident(inc, explanation, recall)`, `send_resolution(check_key, title="")`, `send_digest(rows: list)`.

- [ ] **Step 1: Failing test** — `tests/unit/test_sentry_alerting.py`

```python
from unittest.mock import patch, MagicMock
from hermes.sentry import alerting
from hermes.sentry.checks import Incident


def test_send_incident_posts_to_telegram():
    inc = Incident("c1", "infra", "critical", "Public endpoint unhealthy", "502 on api", {})
    fake = MagicMock(status_code=200)
    with patch("hermes.sentry.alerting.settings") as s, \
         patch("hermes.sentry.alerting.httpx.post", return_value=fake) as post:
        s.TELEGRAM_BOT_TOKEN = "t"; s.TELEGRAM_ADMIN_CHAT_ID = "9"
        alerting.send_incident(inc, "Likely nginx upstream stale. Check api container.", [])
        body = post.call_args.kwargs["json"]
        assert "Public endpoint unhealthy" in body["text"]
        assert "nginx upstream" in body["text"]
        assert str(body["chat_id"]) == "9"
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement** `hermes/sentry/alerting.py`:

```python
"""Severity-routed Telegram alerts for sentry incidents."""
import logging
import httpx
from app.config import settings
from app.services.telegram_service import _api
from hermes.sentry.checks import Incident

logger = logging.getLogger(__name__)
_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"}


def _send(text: str) -> None:
    try:
        httpx.post(_api("sendMessage"),
                   json={"chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "text": text}, timeout=15)
    except Exception as e:
        logger.warning(f"sentry telegram send failed: {e}")


def send_incident(inc: Incident, explanation: str, recall: list) -> None:
    lines = [f"{_EMOJI.get(inc.severity, '🟡')} SENTRY · {inc.severity} · {inc.category}",
             inc.title, inc.detail, "", f"🔎 Hermes: {explanation}"]
    if recall:
        lines.append(f"🧠 Seen {len(recall)}× before (most recent: \"{(recall[0].get('detail') or '')[:80]}\").")
    _send("\n".join(lines))


def send_resolution(check_key: str, title: str = "") -> None:
    _send(f"✅ Resolved · {title or check_key}")


def send_digest(rows: list) -> None:
    if not rows:
        return
    lines = [f"🗒️ Sentry digest — {len(rows)} low/medium incident(s):"]
    for row in rows[:20]:
        lines.append(f" {_EMOJI.get(row.get('severity'), '🟡')} {row.get('title')} — {row.get('detail','')[:80]}")
    _send("\n".join(lines))
```

- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git add hermes/sentry/alerting.py tests/unit/test_sentry_alerting.py && git commit -m "feat(sentry): telegram alerting + digest"`

---

## Task 8: Sweep + digest orchestration

**Files:** Create `hermes/sentry/sweep.py`; Modify `hermes/sentry/__init__.py`; Test `tests/unit/test_sentry_sweep.py`

**Interfaces:** Produces (exported from `hermes/sentry/__init__.py`): `run_sweep() -> None`, `run_digest() -> None`.

- [ ] **Step 1: Failing test** — `tests/unit/test_sentry_sweep.py`

```python
from unittest.mock import patch, MagicMock
from hermes import sentry
from hermes.sentry import sweep, checks
from hermes.sentry.checks import Incident


def test_high_incident_alerts_immediately(monkeypatch):
    crit = Incident("x_crit", "infra", "critical", "T", "d")
    monkeypatch.setattr(sweep, "REGISTRY", [checks.Check("x_crit", "infra", lambda: crit)])
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "should_alert", return_value=True), \
         patch.object(sweep.incidents, "record", return_value="i1"), \
         patch.object(sweep.incidents, "recall", return_value=[]), \
         patch.object(sweep.incidents, "open_incident"), \
         patch.object(sweep.incidents, "active_keys", return_value=[]), \
         patch.object(sweep, "explain", return_value="because reasons"), \
         patch.object(sweep.alerting, "send_incident") as send, \
         patch.object(sweep.incidents, "mark_for_digest") as dig:
        sweep.run_sweep()
    send.assert_called_once()
    dig.assert_not_called()


def test_low_incident_goes_to_digest(monkeypatch):
    low = Incident("x_low", "pipeline", "low", "T", "d")
    monkeypatch.setattr(sweep, "REGISTRY", [checks.Check("x_low", "pipeline", lambda: low)])
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "should_alert", return_value=True), \
         patch.object(sweep.incidents, "record", return_value="i1"), \
         patch.object(sweep.incidents, "recall", return_value=[]), \
         patch.object(sweep.incidents, "open_incident"), \
         patch.object(sweep.incidents, "active_keys", return_value=[]), \
         patch.object(sweep.alerting, "send_incident") as send, \
         patch.object(sweep.incidents, "mark_for_digest") as dig:
        sweep.run_sweep()
    send.assert_not_called()
    dig.assert_called_once()


def test_resolution_emitted_for_cleared_check(monkeypatch):
    monkeypatch.setattr(sweep, "REGISTRY", [])  # no checks fire
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "active_keys", return_value=["was_open"]), \
         patch.object(sweep.incidents, "resolve") as res, \
         patch.object(sweep.alerting, "send_resolution") as sr:
        sweep.run_sweep()
    res.assert_called_once_with("was_open")
    sr.assert_called_once()


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(sweep, "REGISTRY", [checks.Check("x", "i", lambda: Incident("x","i","critical","T","d"))])
    with patch.object(sweep, "scfg", return_value={"enabled": False}), \
         patch.object(sweep.alerting, "send_incident") as send:
        sweep.run_sweep()
    send.assert_not_called()
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement** `hermes/sentry/sweep.py`:

```python
"""Sentry sweep: run checks, dedup, store, route alerts; plus the digest."""
import logging
from hermes.sentry.checks import REGISTRY, run_check_safely
from hermes.sentry import incidents, alerting
from hermes.sentry.explain import explain
from hermes.sentry.settings import scfg

logger = logging.getLogger(__name__)


def run_sweep() -> None:
    if not scfg().get("enabled", True):
        return
    seen = set()
    for chk in list(REGISTRY):
        inc = run_check_safely(chk)
        if not inc:
            continue
        seen.add(chk.key)
        if not incidents.should_alert(chk.key, inc.severity):
            continue
        inc_id = incidents.record(inc)
        rec = incidents.recall(inc)
        if inc.severity in ("high", "critical"):
            alerting.send_incident(inc, explain(inc, rec), rec)
        else:
            incidents.mark_for_digest(inc_id)
        incidents.open_incident(chk.key, inc.severity)
    # Resolutions: any previously-active check that did NOT fire this sweep.
    for key in incidents.active_keys():
        if key not in seen:
            incidents.resolve(key)
            alerting.send_resolution(key)


def run_digest() -> None:
    if not scfg().get("enabled", True):
        return
    ids = incidents.pending_digest()
    if not ids:
        return
    try:
        res = (incidents.get_supabase_client().table("hermes_incidents")
               .select("title, detail, severity").in_("id", ids).execute())
        alerting.send_digest(res.data or [])
    except Exception as e:
        logger.warning(f"digest fetch failed: {e}")
    incidents.mark_digested(ids)
```

Set `hermes/sentry/__init__.py`:
```python
"""Hermes sentry — proactive health monitoring."""
from hermes.sentry.sweep import run_sweep, run_digest
__all__ = ["run_sweep", "run_digest"]
```

- [ ] **Step 4: Run** `./venv/bin/python -m pytest tests/unit/test_sentry_sweep.py -v` → 4 PASS.
- [ ] **Step 5: Commit** `git add hermes/sentry/sweep.py hermes/sentry/__init__.py tests/unit/test_sentry_sweep.py && git commit -m "feat(sentry): sweep + digest orchestration"`

---

## Task 9: Celery tasks + beat schedule

**Files:** Modify `app/worker/tasks.py`, `app/celery_app.py`

**Interfaces:** Produces tasks `hermes_sentry_sweep`, `hermes_sentry_digest` on the `hermes` queue + beat entries.

- [ ] **Step 1: Add tasks** — append to `app/worker/tasks.py`:

```python
from hermes.sentry import run_sweep as _sentry_sweep, run_digest as _sentry_digest


@celery_app.task(name="app.worker.tasks.hermes_sentry_sweep")
def hermes_sentry_sweep():
    _sentry_sweep()


@celery_app.task(name="app.worker.tasks.hermes_sentry_digest")
def hermes_sentry_digest():
    _sentry_digest()
```

- [ ] **Step 2: Route + schedule** — in `app/celery_app.py` `task_routes` add:
```python
        "app.worker.tasks.hermes_sentry_sweep": {"queue": "hermes"},
        "app.worker.tasks.hermes_sentry_digest": {"queue": "hermes"},
```
and in `celery_app.conf.beat_schedule` add:
```python
    "hermes-sentry-sweep": {"task": "app.worker.tasks.hermes_sentry_sweep", "schedule": 120.0},
    "hermes-sentry-digest": {"task": "app.worker.tasks.hermes_sentry_digest", "schedule": 3600.0},
```

- [ ] **Step 3: Import sanity** `./venv/bin/python -c "import app.worker.tasks as t; print(t.hermes_sentry_sweep.name, t.hermes_sentry_digest.name)"` → prints both names.
- [ ] **Step 4: Commit** `git add app/worker/tasks.py app/celery_app.py && git commit -m "feat(sentry): celery beat sweep + digest on hermes queue"`

---

## Task 10: Full suite + import sanity

- [ ] **Step 1:** `./venv/bin/python -m pytest tests/unit -v` → all pass (existing + new sentry tests).
- [ ] **Step 2:** `./venv/bin/python -c "import app.main; import hermes; import hermes.sentry; from hermes.sentry.checks import REGISTRY; print('checks:', len(REGISTRY))"` → prints the registered check count (≥9).
- [ ] **Step 3: Commit** any fixups.

---

## Self-Review

**Spec coverage:** check registry (T3) ✅; all-4-category checks (T5) ✅; rules-detect/LLM-explain (T5 rules, T6 explain) ✅; severity routing + digest (T7, T8) ✅; dedup/cooldown + resolution (T4, T8) ✅; capture+recall (T4 record/recall) ✅; `hermes_incidents` (T1) ✅; config/thresholds + kill-switch (T2) ✅; Celery beat on hermes queue (T9) ✅; isolation/report-only (constraints + read-only checks) ✅; testing (every task TDD, T10 suite) ✅.

**Placeholder scan:** `key_pool_health`/`payment_failures` are intentionally best-effort with graceful degradation (spec §12 open items) — they return None on unknown shapes, not placeholders.

**Type consistency:** `Incident(check_key, category, severity, title, detail, metric)` consistent across checks (T5), incidents (T4), explain (T6), alerting (T7), sweep (T8). `should_alert(check_key, severity)`, `record(inc)->id`, `recall(inc)->list`, `active_keys()->list`, `resolve(check_key)`, `run_sweep()/run_digest()` consistent across T4/T8/T9.

## Notes for the implementer
- Mirror the existing Celery decorator/import (`from app.celery_app import celery_app`, already imported in tasks.py).
- `beat_schedule` already exists in `celery_app.py` (chunk cleanup) — add to the existing dict, don't redefine.
- Build in an isolated git worktree; deploy only when the full suite is green (merge to main → apply migration → `docker compose up -d`; nginx hardening makes the api restart safe).
