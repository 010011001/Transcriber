"""Decoded Redis client for the sentry.

The shared app client (`app.services.redis_service.get_redis_client`) is created
with `decode_responses` OFF, so every read comes back as bytes. The sentry checks
and dedup/recall paths were all written assuming str keys/values — comparing
`hgetall(...).get("status") == "pending"` (silently never matched) and, fatally,
`key.split("sentry:active:")` on a bytes key (TypeError, crashed the whole sweep).

Rather than sprinkle `.decode()` at every call site or change the shared client's
blast radius, the sentry uses its own decoded view here.
"""
import redis
from app.config import settings

_client = None


def sentry_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _client
