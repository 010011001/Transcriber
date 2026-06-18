"""Admin JWT authentication middleware using separate secret key."""
import hmac
import logging
import time
import bcrypt
import jwt
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from datetime import datetime, timedelta, timezone

from app.config import settings

logger = logging.getLogger(__name__)

# Admin security scheme
admin_security = HTTPBearer(auto_error=False)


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
    """Dependency that verifies the admin Bearer token and returns the admin payload."""
    credentials: HTTPAuthorizationCredentials | None = await admin_security(request)

    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing admin authorization token")

    try:
        payload = decode_admin_token(credentials.credentials)
    except jwt.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=str(e))

    request.state.admin = payload
    return payload