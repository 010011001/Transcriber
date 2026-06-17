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
