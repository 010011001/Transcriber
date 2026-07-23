"""JWT authentication middleware using Supabase JWKS (ES256)."""
import logging
import time

import jwt
from fastapi import HTTPException, Request
from jose import jwt as jose_jwt
from jose.exceptions import JWTError

from app.config import settings

# F-001: name of the httpOnly cookie carrying the access JWT. The refresh
# token lives in REFRESH_TOKEN_COOKIE, scoped to Path=/auth so it only ever
# travels to the auth endpoints.
ACCESS_TOKEN_COOKIE = "si_access"
REFRESH_TOKEN_COOKIE = "si_refresh"

# In-memory JWKS cache
_jwks_cache: dict | None = None
_jwks_cache_ts: float = 0
_JWKS_CACHE_TTL_SECONDS = 3600  # Refresh JWKS every hour


def _fetch_jwks() -> dict:
    """Fetch the JWKS document from Supabase (network call)."""
    jwks_url = f"{settings.SUPABASE_URL}/auth/v1/.well-known/jwks.json"
    import httpx
    response = httpx.get(jwks_url, timeout=10)
    response.raise_for_status()
    return response.json()


def _get_jwks_cached(force_refresh: bool = False) -> dict:
    """Return the JWKS, refreshing from Supabase when the cache is empty or stale.

    NOTE: This deliberately does NOT use functools.lru_cache. lru_cache would
    pin the very first result forever (the function takes no cache-relevant
    args), so the TTL below would never re-run and a Supabase signing-key
    rotation would lock every user out until the process restarted.
    """
    global _jwks_cache, _jwks_cache_ts
    now = time.monotonic()
    if (
        not force_refresh
        and _jwks_cache is not None
        and (now - _jwks_cache_ts) < _JWKS_CACHE_TTL_SECONDS
    ):
        return _jwks_cache

    _jwks_cache = _fetch_jwks()
    _jwks_cache_ts = time.monotonic()
    return _jwks_cache


def decode_token(token: str) -> dict:
    """Decode and validate a Supabase JWT using the cached JWKS public keys."""
    jwks = _get_jwks_cached()

    try:
        # Jose's get_unverified_header does not need a key
        header = jose_jwt.get_unverified_header(token)
    except JWTError as e:
        raise jwt.InvalidTokenError(f"Invalid token header: {e}")

    kid = header.get("kid")
    if not kid:
        raise jwt.InvalidTokenError("Token header missing 'kid'")

    # Find the matching key in JWKS
    rsa_key = None
    for key in jwks.get("keys", []):
        if key.get("kid") == kid:
            rsa_key = key
            break

    if rsa_key is None:
        # Kid not found — force a fresh fetch (handles Supabase key rotation)
        jwks = _get_jwks_cached(force_refresh=True)
        for key in jwks.get("keys", []):
            if key.get("kid") == kid:
                rsa_key = key
                break

    if rsa_key is None:
        raise jwt.InvalidTokenError(f"No matching key found for kid '{kid}'")

    return jose_jwt.decode(
        token,
        rsa_key,
        algorithms=["ES256"],
        options={"verify_signature": True, "verify_aud": False},
    )


async def require_auth(request: Request) -> dict:
    """Dependency that verifies the access JWT and returns the user payload.

    F-001 Phase 3: the JWT is read EXCLUSIVELY from the httpOnly `si_access`
    cookie. The `Authorization: Bearer` seam is gone — browser JS can no
    longer see a token to attach, and the public API surface (/api/v1/*)
    authenticates with X-API-Key via require_api_key, not this dependency.
    """
    token = request.cookies.get(ACCESS_TOKEN_COOKIE)

    if not token:
        raise HTTPException(status_code=401, detail="Missing authorization token")

    try:
        payload = decode_token(token)
    except Exception as e:
        # Log the detail server-side; return a generic message so we don't leak
        # internal error specifics (JWKS fetch failures, parse errors) to clients.
        logging.getLogger(__name__).warning(f"Token validation failed: {e}")
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    request.state.user = payload

    # Mark recently-active presence (best-effort, for the admin "online now" view)
    try:
        from app.services.presence_service import mark_online
        if payload.get("sub"):
            mark_online(payload["sub"])
    except Exception:
        pass

    return payload


async def require_api_key(request: Request) -> dict:
    """
    Dependency that accepts an API key via X-API-Key header.
    Returns a dict with user info shaped like a JWT payload.
    Used exclusively for /api/v1/* routes.
    """
    from app.services.api_key_service import validate_api_key, check_rate_limit

    raw_key = request.headers.get("X-API-Key")
    if not raw_key:
        raise HTTPException(
            status_code=401,
            detail="Missing X-API-Key header"
        )

    profile = validate_api_key(raw_key)
    if not profile:
        raise HTTPException(
            status_code=401,
            detail="Invalid or inactive API key"
        )

    tier = profile.get("subscription_tier", "free")

    from app.services.access_control import can_access, Service, SERVICE_POLICY

    if not can_access(profile, Service.API_ACCESS):
        # Reuse the canonical policy (error_code/message/upgrade_url) so this
        # gate can never drift from require_service(Service.API_ACCESS). The old
        # hardcoded copy said "Basic or Pro" — a retired tier name.
        policy = SERVICE_POLICY[Service.API_ACCESS]
        raise HTTPException(
            status_code=403,
            detail={
                "error": policy["error_code"],
                "message": policy["message"],
                "service": Service.API_ACCESS.value,
                "upgrade_url": policy["upgrade_url"],
            }
        )

    # Rate limit check
    rate = check_rate_limit(profile["id"], tier)
    if not rate["allowed"]:
        raise HTTPException(
            status_code=429,
            detail={
                "error": "rate_limit_exceeded",
                "message": f"Rate limit exceeded. Retry after {rate.get('retry_after', 60)} seconds.",
                "retry_after": rate.get("retry_after", 60),
            }
        )

    # Return payload shaped like JWT payload so downstream
    # code can use user["sub"] consistently
    return {
        "sub": profile["id"],
        "subscription_tier": tier,
        "via_api": True,
    }


# Methods that mutate state and therefore warrant a cross-site Origin check.
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


async def enforce_browser_origin(request: Request) -> None:
    """Reject cross-site browser requests on state-changing methods (CSRF defense
    in depth, behind CORS).

    RFC 6454: browsers set the ``Origin`` header on POST/PUT/PATCH/DELETE. We
    reject only when ``Origin`` is PRESENT and NOT in ``settings.ALLOWED_ORIGINS``.
    A MISSING ``Origin`` (curl, server-to-server, API-key dev clients) is allowed —
    this keeps the public API and inbound webhooks working. ``OPTIONS`` preflight
    is never affected (not a state-changing method; handled by CORSMiddleware).

    Attach via ``dependencies=[Depends(enforce_browser_origin)]`` on authed,
    state-changing routers/routes. Never attach to /auth/* or inbound webhooks.
    """
    if request.method not in _STATE_CHANGING_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None:
        return  # non-browser / same-origin client without an Origin header: allow
    if origin not in settings.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Forbidden origin")

