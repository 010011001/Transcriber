"""Single-use, short-lived WebSocket auth tickets (F-001).

Browser JS cannot read an httpOnly cookie, so it cannot put the JWT on a
WebSocket URL. Instead the SPA POSTs /auth/ws-ticket (a cookie-authenticated,
same-origin XHR), receives an opaque single-use ticket, and passes it as
?ticket= on the WS URL. Redemption is atomic (GETDEL) so a ticket can never
authenticate two connections, and the Redis TTL bounds its life to 30s.

Unlike the legacy ?token= path, a leaked/logged ticket is worthless within
seconds and grants nothing beyond one WS handshake.
"""
import logging
import secrets

# Module (not name) import: tests monkeypatch redis_service.get_redis_client,
# so the lookup must happen at call time.
from app.services import redis_service

logger = logging.getLogger(__name__)

WS_TICKET_TTL_SECONDS = 30
_KEY_PREFIX = "ws_ticket:"


def mint_ws_ticket(user_id: str) -> str:
    """Mint a single-use WS auth ticket for user_id. Raises if Redis is down
    (fail closed — an unmintable ticket must not silently degrade auth)."""
    ticket = secrets.token_urlsafe(32)
    redis_service.get_redis_client().set(
        f"{_KEY_PREFIX}{ticket}", str(user_id), ex=WS_TICKET_TTL_SECONDS
    )
    return ticket


def redeem_ws_ticket(ticket: str) -> str | None:
    """Atomically redeem a ticket. Returns the user_id it was minted for, or
    None if the ticket is unknown, expired, already used, or Redis errored."""
    if not ticket:
        return None
    try:
        value = redis_service.get_redis_client().getdel(f"{_KEY_PREFIX}{ticket}")
    except Exception as e:
        logger.warning(f"[WsTicket] redeem failed (redis): {e}")
        return None
    if value is None:
        return None
    return value.decode() if isinstance(value, bytes) else str(value)
