import time
import fakeredis
from hermes.sentry import checks
from hermes.sentry import checks as C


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
    class R:
        status_code = 502
    monkeypatch.setattr(C.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "critical"
    assert inc.metric["deploy_in_progress"] is False


def test_external_probe_recovers_on_retry(monkeypatch):
    calls = {"n": 0}

    class Ok:
        status_code = 200

    class Bad:
        status_code = 502

    def fake_get(*a, **k):
        calls["n"] += 1
        return Bad() if calls["n"] == 1 else Ok()

    monkeypatch.setattr(C.httpx, "get", fake_get)
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    inc = C._external_health_probe()
    assert inc is None


def test_external_probe_downgrades_during_deploy(monkeypatch):
    class R:
        status_code = 502
    monkeypatch.setattr(C.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set("sentry:deploy_in_progress", "1")
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "medium"
    assert inc.metric["deploy_in_progress"] is True


def test_redis_reachable_fires_on_failure(monkeypatch):
    class Boom:
        def ping(self):
            raise RuntimeError("down")
    monkeypatch.setattr(C, "get_redis_client", lambda: Boom())
    inc = C._redis_reachable()
    assert inc and inc.severity == "critical"


def test_worker_liveness_quiet_when_full(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (8, True))
    assert C._worker_liveness() is None


def test_worker_liveness_recovers_on_retry(monkeypatch):
    calls = {"n": 0}

    def fake_count():
        calls["n"] += 1
        return (0, False) if calls["n"] == 1 else (8, True)

    monkeypatch.setattr(C, "_count_live_workers", fake_count)
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    assert C._worker_liveness() is None


def test_worker_liveness_fires_critical_when_no_deploy(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (0, False))
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)  # no deploy flag set
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    inc = C._worker_liveness()
    assert inc and inc.severity == "critical"
    assert inc.metric["deploy_in_progress"] is False


def test_worker_liveness_downgrades_during_deploy(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (0, False))
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set("sentry:deploy_in_progress", "1")
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    inc = C._worker_liveness()
    assert inc and inc.severity == "medium"
    assert inc.metric["deploy_in_progress"] is True


def test_deploy_in_progress_helper(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "get_redis_client", lambda: r)
    assert C._deploy_in_progress() is False
    r.set("sentry:deploy_in_progress", "1")
    assert C._deploy_in_progress() is True
