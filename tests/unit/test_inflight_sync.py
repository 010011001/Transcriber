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
