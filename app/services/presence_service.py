"""Recently-active presence tracking via short-TTL Redis keys.

A user is considered "online now" if they've made an authenticated request
within PRESENCE_TTL seconds. Best-effort — never raises into request flow.
"""
import logging

from app.services.redis_service import get_redis_client

PRESENCE_TTL = 900  # 15 minutes
logger = logging.getLogger(__name__)


def mark_online(user_id: str) -> None:
    try:
        get_redis_client().set(f"online:{user_id}", "1", ex=PRESENCE_TTL)
    except Exception:
        pass  # presence is best-effort


def count_online() -> int:
    try:
        return sum(1 for _ in get_redis_client().scan_iter("online:*"))
    except Exception:
        return 0


def list_online_ids() -> set:
    try:
        out = set()
        for k in get_redis_client().scan_iter("online:*"):
            ks = k.decode() if isinstance(k, bytes) else k
            out.add(ks.split("online:", 1)[1])
        return out
    except Exception:
        return set()
