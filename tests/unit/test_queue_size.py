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
