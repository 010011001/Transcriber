"""Generic Redis fixed-window rate limiter."""
import logging
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


def check_rate_limit(user_id: str, action: str, limit: int, window_sec: int = 3600) -> bool:
    """Increment the per-user/action counter; return True if still within `limit`.

    Fixed window: the first hit sets a TTL of `window_sec`; the counter resets
    when the key expires. Fails OPEN (returns True) if Redis is unavailable, so
    a Redis blip never blocks a user from reporting a bug.
    """
    key = f"ratelimit:{action}:{user_id}"
    try:
        client = get_redis_client()
        count = client.incr(key)
        if count == 1:
            client.expire(key, window_sec)
        return count <= limit
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Rate limit check failed open for {key}: {e}")
        return True
