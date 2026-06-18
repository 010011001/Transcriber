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
    fake_redis.flushall()
    assert rate_limit_service.check_rate_limit("u1", "bug", limit=1, window_sec=60) is True
