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
    inc = C._external_health_probe()
    assert inc and inc.severity == "critical"


def test_redis_reachable_fires_on_failure(monkeypatch):
    class Boom:
        def ping(self):
            raise RuntimeError("down")
    monkeypatch.setattr(C, "get_redis_client", lambda: Boom())
    inc = C._redis_reachable()
    assert inc and inc.severity == "critical"
