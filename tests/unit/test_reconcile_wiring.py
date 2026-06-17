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
