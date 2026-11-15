import pytest
import fakeredis


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """One shared in-memory Redis for every layer the code reaches.

    AUTOUSE, so a test that never asks for Redis still cannot reach a real one.
    Without this, any test whose code path caches through get_redis_client()
    writes into whatever Redis happens to listen on localhost:6379 — the entry
    then survives into later tests and the suite passes or fails depending on
    whether a Redis is running. That is how test_calcom_tools stopped
    exercising its own httpx stub: the first test cached the slots, and every
    later one was served from cache instead of calling the fake client.
    """
    from app.config import settings
    # Speech regression tests exercise the retained compatibility path. New
    # retirement tests explicitly disable it. No unit test queries real docs.
    monkeypatch.setattr(settings,'ASSISTANT_VOICE_ENABLED',True)
    monkeypatch.setattr(settings,'KNOWLEDGE_LIBRARY_ENABLED',False)
    fake = fakeredis.FakeStrictRedis()

    import app.services.redis_service as rs
    monkeypatch.setattr(rs, "get_redis_client", lambda: fake)

    import app.services.queue_monitor as qm
    monkeypatch.setattr(qm, "get_redis_client", lambda: fake, raising=False)

    import redis as redis_lib
    monkeypatch.setattr(redis_lib, "from_url", lambda *a, **k: fake)

    return fake
