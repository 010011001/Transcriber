"""API key generation, validation, and rate limiting."""
import hashlib
import logging
import secrets
import time
from typing import Optional, Dict, Any

from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)

# Rate limits per tier (2026-07-16: API access is Creator+; free covers
# active-trial users, who may hold a key during the 7-day trial).
# Quantities live in the tier matrix (app/services/tiers.py).
from app.services.tiers import TIER_MATRIX as _TIER_MATRIX

RATE_LIMITS = {
    tier: {"rpm": row["api_rpm"], "rpd": row["api_rpd"]}
    for tier, row in _TIER_MATRIX.items()
}


def _hash_key(raw_key: str) -> str:
    """SHA256 hash of the raw API key."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


def generate_api_key(user_id: str) -> Dict[str, str]:
    """
    Generate a new API key for a user.
    Deactivates any existing key first.
    Returns {"key": raw_key, "prefix": prefix}
    The raw key is shown ONCE — never stored.
    """
    client = get_supabase_client()

    # Delete existing keys
    client.table("api_keys").delete(
    ).eq("user_id", user_id).execute()

    # Generate new key — format: sk_live_{32 random hex chars}
    raw_key = f"sk_live_{secrets.token_hex(32)}"
    prefix = raw_key[:12]  # "sk_live_xxxx" — shown in UI for identification
    key_hash = _hash_key(raw_key)

    client.table("api_keys").insert({
        "user_id": user_id,
        "key_hash": key_hash,
        "key_prefix": prefix,
        "is_active": True,
    }).execute()

    logger.info(f"Generated new API key for user {user_id} (prefix: {prefix})")
    return {"key": raw_key, "prefix": prefix}


def get_api_key_info(user_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the active API key info for a user (prefix + metadata only, never raw key).
    Returns None if no active key exists.
    """
    client = get_supabase_client()
    result = client.table("api_keys").select(
        "id, key_prefix, created_at, last_used_at"
    ).eq("user_id", user_id).eq("is_active", True).limit(1).execute()

    if result.data:
        return result.data[0]
    return None


def revoke_api_key(user_id: str) -> bool:
    """Deactivate all API keys for a user."""
    client = get_supabase_client()
    result = client.table("api_keys").delete(
    ).eq("user_id", user_id).execute()
    return True


def validate_api_key(raw_key: str) -> Optional[Dict[str, Any]]:
    """
    Validate an API key and return the associated user profile.
    Returns None if invalid or inactive.
    Updates last_used_at on successful validation.
    """
    if not raw_key or not raw_key.startswith("sk_live_"):
        return None

    key_hash = _hash_key(raw_key)
    client = get_supabase_client()

    result = client.table("api_keys").select(
        "id, user_id, is_active"
    ).eq("key_hash", key_hash).eq("is_active", True).limit(1).execute()

    if not result.data:
        return None

    key_row = result.data[0]
    user_id = key_row["user_id"]

    # Update last_used_at (non-fatal)
    try:
        from datetime import datetime, timezone
        client.table("api_keys").update({
            "last_used_at": datetime.now(timezone.utc).isoformat()
        }).eq("id", key_row["id"]).execute()
    except Exception as e:
        logger.warning(f"Failed to update last_used_at: {e}")

    # Get user profile — NORMALIZED on read (legacy tier + lazy subscription /
    # trial expiry), the same treatment get_user_profile()/`/auth/me` apply.
    # Without this the API-key gate trusted the RAW stored tier, so a paid
    # subscription that lapsed with no Dodo 'expired' webhook (an API-only user
    # who never opens the web app) kept passing the API_ACCESS gate past its
    # period end. normalize_profile_row downgrades a past-due sub to free here.
    try:
        profile_result = client.table("profiles").select(
            "id, email, full_name, subscription_tier, sub_status, sub_renews_at, "
            "trial_ends_at, free_credits, sub_credits, addon_credits, trial_credits"
        ).eq("id", user_id).limit(1).execute()

        if not profile_result.data:
            return None

        # Local import avoids an import-time cycle (user_service is heavy).
        from app.services.user_service import normalize_profile_row
        return normalize_profile_row(profile_result.data[0], user_id, client)
    except Exception as e:
        logger.error(f"Failed to fetch profile for API key user: {e}")
        return None


def check_rate_limit(user_id: str, tier: str) -> Dict[str, Any]:
    """
    Check Redis rate limits for API key user.
    Returns {"allowed": bool, "rpm_remaining": int, "rpd_remaining": int}
    """
    limits = RATE_LIMITS.get(tier, {"rpm": 0, "rpd": 0})
    rpm_limit = limits["rpm"]
    rpd_limit = limits["rpd"]

    try:
        redis = get_redis_client()
        now = int(time.time())
        minute_key = f"api_rate:{user_id}:rpm:{now // 60}"
        day_key = f"api_rate:{user_id}:rpd:{now // 86400}"

        # Atomically increment the per-minute counter FIRST, then decide.
        # Incrementing before checking removes the check-then-increment race
        # where two concurrent requests both read an under-limit count and
        # both proceed.
        pipe = redis.pipeline()
        pipe.incr(minute_key)
        pipe.expire(minute_key, 120)  # 2 min TTL
        rpm_count = int(pipe.execute()[0])

        if rpm_count > rpm_limit:
            return {
                "allowed": False,
                "reason": "rpm",
                "rpm_remaining": 0,
                "rpd_remaining": max(0, rpd_limit - int(redis.get(day_key) or 0)),
                "retry_after": 60 - (now % 60),
            }

        # Within the per-minute limit — now count it against the daily limit.
        pipe = redis.pipeline()
        pipe.incr(day_key)
        pipe.expire(day_key, 172800)  # 2 day TTL
        rpd_count = int(pipe.execute()[0])

        if rpd_count > rpd_limit:
            return {
                "allowed": False,
                "reason": "rpd",
                "rpm_remaining": max(0, rpm_limit - rpm_count),
                "rpd_remaining": 0,
                "retry_after": 86400 - (now % 86400),
            }

        return {
            "allowed": True,
            "rpm_remaining": max(0, rpm_limit - rpm_count),
            "rpd_remaining": max(0, rpd_limit - rpd_count),
        }

    except Exception as e:
        logger.warning(f"Rate limit check failed (Redis error): {e}")
        # Fail open — allow request if Redis is down
        return {"allowed": True, "rpm_remaining": -1, "rpd_remaining": -1}
