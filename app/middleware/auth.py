"""JWT authentication middleware using Supabase JWKS (ES256)."""
import time
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt as jose_jwt
from jose.exceptions import JWTError

from app.config import settings

security = HTTPBearer(auto_error=False)

# In-memory JWKS cache
_jwks_cache: dict | None = None
_jwks_cache_ts: float = 0
_JWKS_CACHE_TTL_SECONDS = 3600  # Refresh JWKS every hour


@lru_cache(maxsize=1)
def _get_jwks_cached() -> dict:
    """Fetch and cache JWKS from Supabase (cached for JWKS_CACHE_TTL_SECONDS)."""
    global _jwks_cache, _jwks_cache_ts
    now = time.monotonic()
    if _jwks_cache is not None and (now - _jwks_cache_ts) < _JWKS_CACHE_TTL_SECONDS:
        return _jwks_cache

    jwks_url = f"{settings.SUPABASE_URL}/auth/v1/.well-known/jwks.json"
    import httpx
    response = httpx.get(jwks_url, timeout=10)
    response.raise_for_status()
    _jwks_cache = response.json()
    _jwks_cache_ts = now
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
        # Kid not found — invalidate cache and retry once
        global _jwks_cache, _jwks_cache_ts
        _jwks_cache = None
        _jwks_cache_ts = 0
        jwks = _get_jwks_cached()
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
    """Dependency that verifies the Bearer token and returns the user payload."""
    credentials: HTTPAuthorizationCredentials | None = await security(request)

    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing authorization token")

    try:
        payload = decode_token(credentials.credentials)
    except jose_jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

    request.state.user = payload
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

    from datetime import datetime, timezone

    def _has_tools_access(prof: dict) -> bool:
        tier = prof.get("subscription_tier", "free")
        if tier in ("basic", "pro"):
            subscription_ends_at = prof.get("subscription_ends_at")
            if not subscription_ends_at:
                return True  # No expiry set yet — allow (legacy accounts)
            try:
                ends_dt = datetime.fromisoformat(
                    str(subscription_ends_at).replace("Z", "+00:00")
                )
                return datetime.now(timezone.utc) < ends_dt
            except Exception:
                return True
        if tier == "free":
            trial_ends_at = prof.get("trial_ends_at")
            if not trial_ends_at:
                return False
            try:
                trial_dt = datetime.fromisoformat(
                    str(trial_ends_at).replace("Z", "+00:00")
                )
                return datetime.now(timezone.utc) < trial_dt
            except Exception:
                return False
        return False

    if not _has_tools_access(profile):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "api_access_denied",
                "message": "API access requires Basic or Pro plan."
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

