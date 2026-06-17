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
