"""Admin JWT authentication middleware using separate secret key."""
import hmac
import logging
import time
import bcrypt
import jwt
from fastapi import HTTPException, Request
from datetime import datetime, timedelta, timezone

from app.config import settings

logger = logging.getLogger(__name__)

# F-1: name of the httpOnly cookie carrying the admin access JWT. Mirrors the
# F-001 user-auth design (see app/middleware/auth.ACCESS_TOKEN_COOKIE): the
# admin token lives ONLY in this cookie — never in a readable response body or
# localStorage — so browser JS can't exfiltrate it via XSS.
ADMIN_SESSION_COOKIE = "si_admin_session"


def verify_admin_password(supplied: str) -> bool:
    """Verify a supplied admin password against the configured credential.

    Prefers a bcrypt hash (ADMIN_PASSWORD_HASH); falls back to a constant-time
    comparison against the legacy plaintext ADMIN_PASSWORD if no hash is set.
    Both paths are constant-time to avoid leaking length/content via timing.
    """
    if settings.ADMIN_PASSWORD_HASH:
        try:
            return bcrypt.checkpw(supplied.encode("utf-8"),
                                  settings.ADMIN_PASSWORD_HASH.encode("utf-8"))
        except (ValueError, TypeError) as e:
            # Malformed hash in env — fail closed rather than silently allowing.
            logger.error(f"ADMIN_PASSWORD_HASH is malformed: {e}")
            return False
    # Legacy fallback: constant-time plaintext compare.
    if settings.ADMIN_PASSWORD:
        return hmac.compare_digest(supplied, settings.ADMIN_PASSWORD)
    return False

def decode_admin_token(token: str) -> dict:
    """Decode and validate an admin JWT token."""
    try:
        # Decode token with ADMIN_JWT_SECRET
        payload = jwt.decode(
            token,
            settings.ADMIN_JWT_SECRET,
            algorithms=["HS256"],
            options={"verify_exp": True}
        )

        # Check email matches ADMIN_EMAIL
        if payload.get("email") != settings.ADMIN_EMAIL:
            raise jwt.InvalidTokenError("Invalid admin email")

        return payload
    except jwt.ExpiredSignatureError:
        raise jwt.InvalidTokenError("Token has expired")
    except jwt.InvalidTokenError:
        raise jwt.InvalidTokenError("Invalid token")

async def require_admin_auth(request: Request) -> dict:
    """Dependency that verifies the admin JWT and returns the admin payload.

    F-1: the JWT is read EXCLUSIVELY from the httpOnly ``si_admin_session``
    cookie. The ``Authorization: Bearer`` seam is gone — matching F-001's
    cookie-only user auth — so browser JS can no longer see a token to attach.
    No service-to-service caller uses the admin API, so nothing needs the header.
    """
    token = request.cookies.get(ADMIN_SESSION_COOKIE)

    if not token:
        raise HTTPException(status_code=401, detail="Missing admin authorization token")

    try:
        payload = decode_admin_token(token)
    except jwt.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=str(e))

    request.state.admin = payload
    return payload