"""User service for profile-related operations."""
import os
import time
import redis
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional

from app.services.supabase_client import get_supabase_client, get_auth_client
from app.services.redis_service import get_redis_client
from app.services.exceptions import ValidationError, NotFoundError, ServiceUnavailableError, ProcessingError, StorageError


# ── 2026-07-16 billing redesign ──────────────────────────────────────────────
# Tiers are STORED subscription state (Dodo auto-renew), no longer derived from
# credit balances. Pools: free_credits (daily 6, file/URL only) · sub_credits
# (monthly, reset on renewal, no rollover) · addon_credits (never expire) ·
# trial_credits (7-day welcome pass, all services).
# See docs/superpowers/specs/2026-07-16-billing-redesign-subscriptions-design.md

PAID_TIERS = ("starter", "creator", "pro")

# Legacy tier values that may still be stored pre-migration.
_LEGACY_TIER_MAP = {"basic": "starter"}


def _parse_iso_dt(value) -> Optional[datetime]:
    """Parse a Supabase timestamp (str or datetime) to aware UTC datetime."""
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def has_active_trial(profile: dict) -> bool:
    """Return True if user is on free tier with an active trial."""
    if profile.get("subscription_tier") != "free":
        return False
    trial_dt = _parse_iso_dt(profile.get("trial_ends_at"))
    return bool(trial_dt and trial_dt > datetime.now(timezone.utc))


def trial_credits_available(profile: dict) -> float:
    """Trial welcome-pass credits, spendable on ALL services while the 7-day
    trial is active. 0 once trial_ends_at passes — no cron needed."""
    if not has_active_trial(profile):
        return 0.0
    return max(0.0, float(profile.get("trial_credits", 0.0)))


def is_premium_or_trial(profile: dict) -> bool:
    """Return True if user has access to premium features.

    Premium = any paid subscription tier, or free with active trial.
    """
    tier = profile.get("subscription_tier", "free")
    if tier in PAID_TIERS:
        return True
    return has_active_trial(profile)


def sub_credits_for_tier(tier: str) -> float:
    """Monthly subscription-credit allowance for a paid tier."""
    from app.config import settings
    return {
        "starter": settings.SUB_CREDITS_STARTER,
        "creator": settings.SUB_CREDITS_CREATOR,
        "pro": settings.SUB_CREDITS_PRO,
    }.get(tier, 0.0)


def get_user_profile(user_id: str) -> Dict[str, Any]:
    """Get user profile from Supabase."""
    client = get_supabase_client()
    try:
        result = client.from_("profiles").select("*").eq("id", user_id).execute()
        if result.data:
            profile = result.data[0]
            # Map any pre-migration legacy tier value to its new name.
            stored_tier = profile.get("subscription_tier", "free")
            if stored_tier in _LEGACY_TIER_MAP:
                stored_tier = _LEGACY_TIER_MAP[stored_tier]
                profile["subscription_tier"] = stored_tier
                try:
                    client.from_("profiles").update(
                        {"subscription_tier": stored_tier}
                    ).eq("id", user_id).execute()
                except Exception:
                    pass
            # Lazy subscription expiry (belt-and-braces behind Dodo webhooks):
            # a paid tier whose renewal date is > grace days past due drops to
            # free. Webhooks are the primary driver; this catches missed ones.
            if stored_tier in PAID_TIERS:
                from app.config import settings
                from datetime import timedelta
                renews_at = _parse_iso_dt(profile.get("sub_renews_at"))
                grace = timedelta(days=settings.SUB_EXPIRY_GRACE_DAYS)
                if renews_at and datetime.now(timezone.utc) > renews_at + grace:
                    downgrade = {
                        "subscription_tier": "free",
                        "sub_status": "expired",
                        "sub_credits": 0.0,
                    }
                    try:
                        client.from_("profiles").update(downgrade).eq("id", user_id).execute()
                    except Exception:
                        pass  # Non-blocking — returned profile is corrected anyway
                    profile.update(downgrade)
            return profile
    except Exception as e:
        import sys; sys.stderr.write(f"get_user_profile exception for {user_id}: {e}\n"); sys.stderr.flush()

    # Profile not found — dynamically create it to recover gracefully
    try:
        import sys; sys.stderr.write(f"Profile not found for user_id={user_id}. Attempting auto-creation...\n"); sys.stderr.flush()
        # Fallback values
        email = f"user_{user_id}@soundinked-test.com"
        full_name = "QA User"
        birthdate = "2000-01-01"
        tier = "free"
        
        try:
            auth_res = client.auth.admin.get_user_by_id(user_id)
            if auth_res and hasattr(auth_res, "user") and auth_res.user:
                email = getattr(auth_res.user, "email", email)
                meta = getattr(auth_res.user, "user_metadata", {}) or {}
                if meta:
                    full_name = meta.get("full_name", full_name)
                    birthdate = meta.get("birthdate", birthdate)
        except Exception as auth_err:
            import sys; sys.stderr.write(f"supabase auth fetch error: {auth_err}\n"); sys.stderr.flush()

        from datetime import datetime, timezone, timedelta
        from app.config import settings
        now = datetime.now(timezone.utc)
        insert_payload = {
            "id": user_id,
            "email": email,
            "full_name": full_name,
            "birthdate": birthdate,
            "subscription_tier": "free",
            "free_credits": settings.DAILY_FREE_CREDITS,
            "sub_credits": 0.0,
            "addon_credits": 0.0,
            # 7-day welcome pass: 30 credits, all services (mirrors signup).
            "trial_credits": settings.TRIAL_CREDITS,
            "trial_ends_at": (now + timedelta(days=7)).isoformat(),
            "sub_status": "none",
            "terms_accepted_at": now.isoformat()
        }
        insert_res = client.from_("profiles").insert(insert_payload).execute()
        if insert_res.data:
            import sys; sys.stderr.write(f"Successfully auto-created profile for {email}\n"); sys.stderr.flush()
            return insert_res.data[0]
    except Exception as create_err:
        import sys; sys.stderr.write(f"Failed to auto-create profile: {create_err}\n"); sys.stderr.flush()

    raise NotFoundError(f"Profile not found and auto-creation failed for user_id={user_id}")



def get_paid_credits(user_id: str) -> float:
    """Credits spendable on paid-only services (live, TTS Translator, Voice AI):
    subscription pool + add-on pool + active-trial welcome pass. The daily free
    pool is EXCLUDED — it is reserved for file/URL transcription.
    """
    profile = get_user_profile(user_id)
    return (
        float(profile.get("sub_credits", 0.0))
        + float(profile.get("addon_credits", 0.0))
        + trial_credits_available(profile)
    )


def get_available_credits(user_id: str) -> float:
    """Returns the total number of credits a user currently has available
    (daily + trial + subscription + add-on)."""
    from datetime import datetime, timezone
    from app.config import settings
    profile = get_user_profile(user_id)

    free_credits = float(profile.get("free_credits", 0.0))
    last_reset_str = profile.get("last_reset_date")
    now_utc = datetime.now(timezone.utc)

    # Simulate the daily free-credit reset just for the count (all tiers get
    # the daily pool as of 2026-07-16).
    needs_reset = False
    if not last_reset_str:
        needs_reset = True
    else:
        last_reset_date = _parse_iso_dt(last_reset_str)
        if last_reset_date is None or last_reset_date.date() < now_utc.date():
            needs_reset = True

    if needs_reset:
        free_credits = float(profile.get("max_free_credits", settings.DAILY_FREE_CREDITS))

    return (
        free_credits
        + trial_credits_available(profile)
        + float(profile.get("sub_credits", 0.0))
        + float(profile.get("addon_credits", 0.0))
    )


# ─── In-flight credit reservations ────────────────────────────────────────────
# A reservation is a short-lived Redis "hold" on credits while a job is being
# processed but before credits are actually consumed. Two jobs started at the
# same moment can no longer both pass the up-front affordability gate and then
# both deduct at the end. Reservations are advisory and FAIL OPEN: if Redis is
# unavailable, behaviour falls back to the previous (un-guarded) check so a real
# job is never blocked by an infrastructure hiccup.

_RESERVATION_TTL_SECONDS = 2 * 60 * 60  # 2h — longer than the Celery task time limit


def _sum_active_reservations(redis_client, user_id: str) -> float:
    """Sum the amounts of all currently-held reservations for a user."""
    total = 0.0
    for key in redis_client.scan_iter(f"credit_reservation:{user_id}:*"):
        raw = redis_client.get(key)
        if raw is None:
            continue
        try:
            total += float(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except (ValueError, TypeError):
            pass
    return total


def reserve_credits(user_id: str, amount: float) -> Optional[str]:
    """Atomically reserve `amount` credits for an in-flight job.

    Returns a reservation id on success, or None if the user cannot afford the
    amount once existing reservations are taken into account. If Redis is down,
    returns a sentinel id ("noredis:...") so the caller proceeds as before.
    """
    import uuid

    try:
        redis_client = get_redis_client()
    except Exception:
        return f"noredis:{uuid.uuid4().hex}"  # fail open

    lock_key = f"lock:user_credits:{user_id}"
    lock_acquired = False
    try:
        for _ in range(50):
            if redis_client.set(lock_key, "1", nx=True, ex=10):
                lock_acquired = True
                break
            time.sleep(0.1)

        available = get_available_credits(user_id)
        reserved = _sum_active_reservations(redis_client, user_id) if lock_acquired else 0.0

        if available - reserved < amount:
            return None

        reservation_id = uuid.uuid4().hex
        redis_client.set(
            f"credit_reservation:{user_id}:{reservation_id}",
            str(amount),
            ex=_RESERVATION_TTL_SECONDS,
        )
        return reservation_id
    except Exception:
        # Any Redis error -> fail open so we don't block a legitimate job.
        return f"noredis:{uuid.uuid4().hex}"
    finally:
        if lock_acquired:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def release_credits(user_id: str, reservation_id: Optional[str]) -> None:
    """Release a previously-held reservation. Safe to call with None/sentinel."""
    if not reservation_id or reservation_id.startswith("noredis:"):
        return
    try:
        redis_client = get_redis_client()
        redis_client.delete(f"credit_reservation:{user_id}:{reservation_id}")
    except Exception:
        pass  # TTL will clean it up anyway


def estimate_transcription_credits(
    duration_minutes: float,
    free_credits: float = 0.0,
    basic_credits: float = 0.0,
    pro_credits: float = 0.0,
) -> float:
    """
    Estimate credits required for a transcription (matches consume_transcription_credit).

    2026-07-16 redesign (rev 2): file/URL transcription bills 1 credit per
    started FILE_CREDIT_UNIT_MINUTES (10 min) — no matter which pool pays.
    The legacy pool args are accepted and ignored so old call sites don't
    break. (Live/voice features bill at the 5-min unit separately.)
    """
    import math
    from app.config import settings

    if duration_minutes <= 0:
        duration_minutes = 1.0
    return float(math.ceil(duration_minutes / settings.FILE_CREDIT_UNIT_MINUTES))


def estimate_transcription_credits_for_user(
    user_id: str, duration_minutes: float
) -> float:
    """Estimate credits for user_id (uniform rate — balances don't change cost)."""
    return estimate_transcription_credits(duration_minutes)


def consume_credits(
    user_id: str,
    amount: float,
    service: str = "generic",
    allow_daily: bool = False,
) -> tuple[Dict[str, Any], Dict[str, float]]:
    """Core deduction engine (2026-07-16 redesign). Single drain order:

        [daily free_credits — only if allow_daily (file/URL transcription)]
        → trial_credits (only while the 7-day trial is active)
        → sub_credits   (monthly subscription pool)
        → addon_credits (never-expiring add-on packs)

    The whole amount must be affordable across the eligible pools or nothing
    is deducted (ValueError). Serialized per-user via the Redis credit lock
    (fail closed — no lock, no spend).

    Returns (updated_profile, breakdown) where breakdown maps pool → amount
    drained, e.g. {"daily": 2.0, "sub": 3.0}.
    """
    import time as _time
    from datetime import datetime, timezone
    from app.config import settings

    if amount <= 0:
        return get_user_profile(user_id), {}

    redis_client = None
    lock_key = f"lock:user_credits:{user_id}"
    try:
        redis_client = get_redis_client()
        lock_acquired = False
        for _ in range(50):
            # TTL 30s covers multiple Supabase round-trips inside the lock so it
            # can't auto-expire mid-deduction and let a second request in (TOCTOU).
            if redis_client.set(lock_key, "1", nx=True, ex=30):
                lock_acquired = True
                break
            _time.sleep(0.1)
        if not lock_acquired:
            raise ServiceUnavailableError(
                "Could not acquire lock to consume credit. System busy."
            )
    except ServiceUnavailableError:
        raise
    except Exception:
        # FAIL CLOSED: if Redis is unreachable we cannot serialize the credit
        # deduction, so refuse rather than risk a double-spend.
        raise ServiceUnavailableError(
            "Credit system temporarily unavailable. Please try again."
        )

    try:
        # Re-fetch inside lock
        profile = get_user_profile(user_id)
        tier = profile.get("subscription_tier", "free")

        free_credits = float(profile.get("free_credits", 0.0))
        trial_credits = float(profile.get("trial_credits", 0.0))
        sub_credits = float(profile.get("sub_credits", 0.0))
        addon_credits = float(profile.get("addon_credits", 0.0))
        trial_active = has_active_trial(profile)

        now_utc = datetime.now(timezone.utc)
        update_data: Dict[str, Any] = {}

        # ── Daily free-credit reset (all tiers, noon-boundary by date) ──
        last_reset_dt = _parse_iso_dt(profile.get("last_reset_date"))
        needs_reset = last_reset_dt is None or last_reset_dt.date() != now_utc.date()

        reset_granted = 0.0
        if needs_reset:
            daily_max = float(profile.get("max_free_credits", settings.DAILY_FREE_CREDITS))
            reset_granted = max(0.0, daily_max - free_credits)
            free_credits = daily_max
            update_data["free_credits"] = free_credits
            update_data["last_reset_date"] = now_utc.isoformat()

        # ── Plan the drain (nothing persists unless fully affordable) ──
        remaining = float(amount)
        breakdown: Dict[str, float] = {}

        if allow_daily and free_credits > 0 and remaining > 0:
            take = min(free_credits, remaining)
            free_credits -= take
            remaining -= take
            breakdown["daily"] = take
            update_data["free_credits"] = free_credits

        if trial_active and trial_credits > 0 and remaining > 0:
            take = min(trial_credits, remaining)
            trial_credits -= take
            remaining -= take
            breakdown["trial"] = take
            update_data["trial_credits"] = trial_credits

        if sub_credits > 0 and remaining > 0:
            take = min(sub_credits, remaining)
            sub_credits -= take
            remaining -= take
            breakdown["sub"] = take
            update_data["sub_credits"] = sub_credits

        if addon_credits > 0 and remaining > 0:
            take = min(addon_credits, remaining)
            addon_credits -= take
            remaining -= take
            breakdown["addon"] = take
            update_data["addon_credits"] = addon_credits

        if remaining > 0:
            # Persist only the daily reset (a real grant), never the partial drain.
            if reset_granted:
                update_user_profile(user_id, {
                    "free_credits": float(profile.get("max_free_credits", settings.DAILY_FREE_CREDITS)),
                    "last_reset_date": now_utc.isoformat(),
                })
            if tier in PAID_TIERS:
                raise ValueError(
                    f"Not enough credits. You need {amount:g} credit(s) for this. "
                    f"Buy an add-on credit pack, or wait for your subscription "
                    f"credits to reset at renewal."
                )
            raise ValueError(
                "Not enough credits. Subscribe to a plan to get monthly credits, "
                "or wait for your daily free credits to reset at 12:00 PM UTC."
            )

        updated_profile = update_user_profile(user_id, update_data)

        # Ledger: record the daily reset grant (if any) then the deduction.
        try:
            from app.services.credit_ledger_service import record_transaction
            total_after = (
                float(updated_profile.get("free_credits", 0))
                + float(updated_profile.get("trial_credits", 0))
                + float(updated_profile.get("sub_credits", 0))
                + float(updated_profile.get("addon_credits", 0))
            )
            if reset_granted:
                record_transaction(user_id, reset_granted, "daily_free_reset",
                                   metadata={"note": "daily 12:00 UTC reset"})
            record_transaction(user_id, -float(amount), service,
                               balance_after=total_after,
                               metadata={"pools": breakdown})
        except Exception:
            pass

        return updated_profile, breakdown

    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def consume_transcription_credit(
    user_id: str,
    duration_minutes: float = 0,
    amount: Optional[float] = None,
    paid_only: bool = False,
) -> tuple[Dict[str, Any], float]:
    """Deduct credits for a transcription (or, via `amount`, any flat charge).

    2026-07-16 redesign (rev 2):
      - duration path (file/URL): cost = ceil(duration_minutes /
        FILE_CREDIT_UNIT_MINUTES) — 1 credit covers up to 10 minutes.
        Drains daily → trial → sub → addon (daily pool is file/URL-only,
        which is exactly this path).
      - amount path (voice/live/TTS flat charges): drains trial → sub → addon.
        The daily pool is NEVER eligible here, so the legacy `paid_only` flag
        is accepted but redundant (trial spending works for trial users by
        design — no caller-side branching needed anymore).

    Returns (updated_profile, credits_charged).
    """
    import math
    from app.config import settings

    if amount is not None:
        updated_profile, _ = consume_credits(
            user_id, float(amount), service="premium_feature", allow_daily=False
        )
        return updated_profile, float(amount)

    if duration_minutes <= 0:
        duration_minutes = 1.0
    cost = float(math.ceil(duration_minutes / settings.FILE_CREDIT_UNIT_MINUTES))
    updated_profile, _ = consume_credits(
        user_id, cost, service="transcription", allow_daily=True
    )
    return updated_profile, cost


# ── Subscription lifecycle (called by the Dodo webhook) ───────────────────

def apply_subscription_activation(
    user_id: str, tier: str, renews_at: Optional[str], subscription_id: Optional[str]
) -> Dict[str, Any]:
    """Activate (or switch to) a paid tier: full monthly pool, new period end.

    Mid-cycle plan changes go through here too — the pool is set to the NEW
    tier's full amount immediately (operator decision: upgrades feel instant).
    """
    if tier not in PAID_TIERS:
        raise ValidationError(f"Unknown subscription tier: {tier}")
    update = {
        "subscription_tier": tier,
        "sub_status": "active",
        "sub_credits": sub_credits_for_tier(tier),
        "sub_renews_at": renews_at,
        "dodo_subscription_id": subscription_id,
    }
    updated = update_user_profile(user_id, update)
    try:
        from app.services.credit_ledger_service import record_transaction
        record_transaction(user_id, sub_credits_for_tier(tier), "subscription_activation",
                           metadata={"tier": tier, "subscription_id": subscription_id})
    except Exception:
        pass
    return updated


def apply_subscription_renewal(user_id: str, tier: str, renews_at: Optional[str]) -> Dict[str, Any]:
    """Renewal: RESET the monthly pool to the tier amount (no rollover)."""
    if tier not in PAID_TIERS:
        raise ValidationError(f"Unknown subscription tier: {tier}")
    update = {
        "subscription_tier": tier,
        "sub_status": "active",
        "sub_credits": sub_credits_for_tier(tier),
        "sub_renews_at": renews_at,
    }
    updated = update_user_profile(user_id, update)
    try:
        from app.services.credit_ledger_service import record_transaction
        record_transaction(user_id, sub_credits_for_tier(tier), "subscription_renewal",
                           metadata={"tier": tier})
    except Exception:
        pass
    return updated


def apply_subscription_end(user_id: str, status: str = "expired") -> Dict[str, Any]:
    """Subscription over (expired/cancelled at period end): back to free.
    Add-on credits are kept forever — only the monthly pool dies."""
    return update_user_profile(user_id, {
        "subscription_tier": "free",
        "sub_status": status,
        "sub_credits": 0.0,
    })


def set_subscription_status(user_id: str, status: str) -> None:
    """Mark sub_status (e.g. 'past_due', 'cancelled') without changing tier —
    the lazy expiry in get_user_profile handles the eventual downgrade."""
    try:
        update_user_profile(user_id, {"sub_status": status})
    except Exception:
        pass


# ── Starter AI-assistant weekly previews ──────────────────────────────────

def _current_iso_week(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    iso = now.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def get_coach_preview_status(profile: dict) -> Dict[str, Any]:
    """Starter-tier weekly assistant-preview status (no writes)."""
    from app.config import settings
    limit = settings.STARTER_COACH_PREVIEWS_PER_WEEK
    week = _current_iso_week()
    used = int(profile.get("coach_previews_used", 0) or 0)
    if profile.get("coach_previews_week") != week:
        used = 0
    return {"limit": limit, "used": used, "remaining": max(0, limit - used), "week": week}


def use_coach_preview(user_id: str) -> Dict[str, Any]:
    """Consume one Starter assistant-preview session (5/week, ISO-week reset).

    Returns {"allowed": bool, "used": int, "limit": int, "remaining": int}.
    Serialized with a short Redis lock; fails OPEN on Redis trouble (a free
    preview is not worth blocking a session over).
    """
    import time as _time
    from app.config import settings

    limit = settings.STARTER_COACH_PREVIEWS_PER_WEEK
    lock_key = f"lock:coach_preview:{user_id}"
    redis_client = None
    try:
        redis_client = get_redis_client()
        for _ in range(30):
            if redis_client.set(lock_key, "1", nx=True, ex=10):
                break
            _time.sleep(0.1)
    except Exception:
        redis_client = None

    try:
        profile = get_user_profile(user_id)
        status = get_coach_preview_status(profile)
        if status["used"] >= limit:
            return {"allowed": False, **{k: status[k] for k in ("used", "limit", "remaining")}}
        update_user_profile(user_id, {
            "coach_previews_used": status["used"] + 1,
            "coach_previews_week": status["week"],
        })
        return {
            "allowed": True,
            "used": status["used"] + 1,
            "limit": limit,
            "remaining": max(0, limit - status["used"] - 1),
        }
    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


# Studio AI cards: free daily allowance per tier (2026-07-16 redesign), then
# AI_CARD_OVERFLOW_COST credits per extra card from trial → sub → addon pools.
AI_CARD_DAILY_ALLOWANCE = {
    "free": 3,
    "starter": 20,
    "creator": 50,
    "pro": 100,
}


def _ai_cards_used_after_reset(profile: dict) -> int:
    """Card count for today, honoring the noon-UTC reset boundary (read-only)."""
    from datetime import datetime, timezone
    ai_cards_used_today = int(profile.get("ai_cards_used_today", 0) or 0)
    reset_dt = _parse_iso_dt(profile.get("ai_cards_reset_date"))
    if reset_dt is None:
        return 0
    now_utc = datetime.now(timezone.utc)
    today_noon = now_utc.replace(hour=12, minute=0, second=0, microsecond=0)
    if reset_dt < today_noon and now_utc >= today_noon:
        return 0
    return ai_cards_used_today


def check_ai_card_limit(user_id: str) -> None:
    """
    Checks if the user has enough allowance or credits for one more AI card.
    Raises ValueError if insufficient, otherwise does nothing. (No deduction.)
    """
    from app.config import settings
    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")
    allowance = AI_CARD_DAILY_ALLOWANCE.get(tier, AI_CARD_DAILY_ALLOWANCE["free"])
    used_today = _ai_cards_used_after_reset(profile)

    if used_today < allowance:
        return

    # Over the daily allowance → overflow costs credits (trial → sub → addon).
    cost = float(settings.AI_CARD_OVERFLOW_COST)
    spendable = (
        trial_credits_available(profile)
        + float(profile.get("sub_credits", 0.0))
        + float(profile.get("addon_credits", 0.0))
    )
    if spendable < cost:
        if tier == "free":
            raise ValueError(
                f"You've used your {allowance} free Studio AI cards today. "
                f"Subscribe to a plan for a bigger daily allowance."
            )
        raise ValueError(
            f"You've used your {allowance} free Studio AI cards today. "
            f"Extra cards cost {cost:g} credits but you have {spendable:g} "
            f"spendable credit(s). Buy an add-on pack or wait for renewal."
        )


def consume_ai_card(user_id: str) -> Dict[str, Any]:
    """
    Handles AI card generation cost per user tier (2026-07-16 redesign).

    Every tier gets a free daily allowance (AI_CARD_DAILY_ALLOWANCE:
    free 3 / starter 20 / creator 50 / pro 100). Beyond the allowance a card
    costs AI_CARD_OVERFLOW_COST credits from trial -> sub -> addon (never the
    daily file/URL pool). Free tier without spendable pools is blocked at
    the allowance.

    Resets daily at 12:00 PM UTC (same as free credits).
    Unused free cards do NOT carry over.
    Returns updated profile dict.
    Raises ValueError if insufficient credits.
    """
    import time
    from datetime import datetime, timezone
    from app.config import settings

    # -- Redis lock -----------------------------------------------------
    redis_client = None
    lock_key = f"lock:user_ai_cards:{user_id}"
    try:
        redis_client = get_redis_client()
        lock_acquired = False
        for _ in range(50):
            if redis_client.set(lock_key, "1", nx=True, ex=10):
                lock_acquired = True
                break
            time.sleep(0.1)
        if not lock_acquired:
            raise ServiceUnavailableError(
                "Could not acquire lock. System busy."
            )
    except Exception as e:
        if isinstance(e, ServiceUnavailableError):
            raise
        redis_client = None

    try:
        # Re-fetch inside lock
        profile = get_user_profile(user_id)
        tier = profile.get("subscription_tier", "free")
        allowance = AI_CARD_DAILY_ALLOWANCE.get(tier, AI_CARD_DAILY_ALLOWANCE["free"])

        now_utc = datetime.now(timezone.utc)
        update_data: Dict[str, Any] = {}

        used_today = _ai_cards_used_after_reset(profile)
        if used_today != int(profile.get("ai_cards_used_today", 0) or 0):
            # Crossed the noon boundary - persist the reset alongside the use.
            update_data["ai_cards_reset_date"] = now_utc.isoformat()

        # -- Within the free daily allowance: no credit cost ------------
        if used_today < allowance:
            update_data["ai_cards_used_today"] = used_today + 1
            if "ai_cards_reset_date" not in update_data and used_today == 0:
                update_data["ai_cards_reset_date"] = now_utc.isoformat()
            return update_user_profile(user_id, update_data)

        # -- Overflow: charge credits (trial -> sub -> addon) -----------
        cost = float(settings.AI_CARD_OVERFLOW_COST)
        spendable = (
            trial_credits_available(profile)
            + float(profile.get("sub_credits", 0.0))
            + float(profile.get("addon_credits", 0.0))
        )
        if spendable < cost:
            if tier == "free":
                raise ValueError(
                    f"You've used your {allowance} free Studio AI cards today. "
                    f"Subscribe to a plan for a bigger daily allowance."
                )
            raise ValueError(
                f"You've used your {allowance} free Studio AI cards today. "
                f"Extra cards cost {cost:g} credits but you have {spendable:g} "
                f"spendable credit(s). Buy an add-on pack or wait for renewal."
            )

        # consume_credits uses its own lock (lock:user_credits) - distinct key
        # from ours (lock:user_ai_cards), consistent ordering, no deadlock.
        consume_credits(user_id, cost, service="studio_card_overflow", allow_daily=False)
        update_data["ai_cards_used_today"] = used_today + 1
        return update_user_profile(user_id, update_data)

    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def update_user_profile(user_id: str, update_data: Dict[str, Any]) -> Dict[str, Any]:
    """Update user profile in Supabase."""
    client = get_supabase_client()
    result = client.from_("profiles").update(update_data).eq("id", user_id).execute()

    if not result.data:
        raise NotFoundError("Profile not found")

    return result.data[0]


def upload_user_avatar(user_id: str, content: bytes, content_type: str, filename: str) -> str:
    """Upload user avatar to Supabase Storage."""
    ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
    AVATAR_BUCKET = "avatars"

    # Validate MIME type
    if content_type not in ALLOWED_MIME_TYPES:
        raise ValidationError(f"File type not allowed. Accepted: {', '.join(t.replace('image/', '') for t in ALLOWED_MIME_TYPES)}")

    # Validate size
    size_mb = len(content) / (1024 * 1024)
    MAX_AVATAR_SIZE_MB = 2
    if size_mb > MAX_AVATAR_SIZE_MB:
        raise ValidationError(f"File too large. Maximum size is {MAX_AVATAR_SIZE_MB}MB.")

    # Determine file extension
    ext = filename.split(".")[-1].lower() if filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp"):
        ext = "jpg"

    storage_path = f"{user_id}/avatar.{ext}"

    import logging
    import httpx
    from app.config import settings
    logger = logging.getLogger(__name__)
    logger.info(f"[AvatarUpload] user={user_id}, path={storage_path}, content_type={content_type}, size={len(content)} bytes")

    # Upload via direct REST API (bypasses supabase-py RLS issues)
    supabase_url = settings.SUPABASE_URL
    service_key = settings.SUPABASE_SERVICE_ROLE_KEY

    try:
        upload_url = f"{supabase_url}/storage/v1/object/avatars/{storage_path}"
        response = httpx.post(
            upload_url,
            content=content,
            headers={
                "Authorization": f"Bearer {service_key}",
                "apikey": service_key,
                "Content-Type": content_type,
                "x-upsert": "true",
            },
            timeout=30,
        )
        if response.status_code not in (200, 201):
            raise StorageError(f"Storage returned {response.status_code}: {response.text}")
        logger.info(f"[AvatarUpload] Upload succeeded for {storage_path}")
    except StorageError:
        raise
    except Exception as e:
        logger.error(f"[AvatarUpload] Upload FAILED: {type(e).__name__}: {e}")
        raise StorageError(f"Upload failed: {e}")

    # Build public URL
    public_url = f"{supabase_url}/storage/v1/object/public/avatars/{storage_path}"

    # Add cache-busting query param to force browser refresh
    avatar_url = f"{public_url}?t={int(time.time())}"

    # Update profile record
    try:
        client.from_("profiles").update({"avatar_url": avatar_url}).eq("id", user_id).execute()
    except Exception:
        pass  # Non-fatal: URL still returned

    return avatar_url


def change_user_password(user_id: str, email: str, current_password: str, new_password: str) -> None:
    """Change user password via Supabase Auth."""
    if len(new_password) < 6:
        raise ValidationError("New password must be at least 6 characters")

    if new_password != new_password.strip():
        raise ValidationError("Password cannot start or end with whitespace")

    client = get_supabase_client()

    # Verify current password by attempting to sign in
    try:
        verify = get_auth_client().auth.sign_in_with_password(
            {"email": email, "password": current_password}
        )
        if verify.user is None:
            raise ValidationError("Current password is incorrect")
    except Exception:
        raise ValidationError("Current password is incorrect")

    # Update password via Supabase admin
    try:
        client.auth.admin.update_user(user_id, {"password": new_password})
    except Exception as e:
        raise ProcessingError(f"Password update failed: {e}")


def get_user_stats(user_id: str) -> Dict[str, Any]:
    """Get usage statistics for the current user."""
    try:
        client = get_redis_client()
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    now_ts = time.time()
    day_start = _start_of_day(now_ts)
    month_start = _start_of_month(now_ts)

    groq_today = 0
    groq_month = 0
    dur_today = 0.0
    dur_month = 0.0
    total_completed = 0

    # Use SCAN (avoid KEYS which blocks Redis) to iterate task:* hashes
    for key_bytes in client.scan_iter(match="task:*", count=200):
        key = key_bytes.decode() if isinstance(key_bytes, bytes) else key_bytes
        # Skip generated/analysis sub-keys — only top-level task hashes
        if ":generated:" in key or ":analysis" in key:
            continue

        raw = client.hgetall(key)
        if not raw:
            continue

        fields = {}
        for k, v in raw.items():
            k_str = k.decode() if isinstance(k, bytes) else k
            v_str = v.decode() if isinstance(v, bytes) else v
            fields[k_str] = v_str

        # Check if this task belongs to the requesting user
        task_user_id = fields.get("user_id")
        if task_user_id and task_user_id != user_id:
            continue

        status = fields.get("status", "")
        if status != "completed":
            continue

        total_completed += 1

        completed_at_str = fields.get("completed_at", "")
        if completed_at_str:
            try:
                completed_at = float(completed_at_str)
            except ValueError:
                completed_at = 0.0
        else:
            completed_at = 0.0

        # groq_tokens
        gt_str = fields.get("groq_tokens", "")
        if gt_str:
            try:
                gt = int(gt_str)
            except ValueError:
                gt = 0
        else:
            gt = 0

        # duration_seconds
        dur_str = fields.get("duration_seconds", "")
        if dur_str:
            try:
                dur = float(dur_str)
            except ValueError:
                dur = 0.0
        else:
            dur = 0.0

        if completed_at >= day_start:
            groq_today += gt
            dur_today += dur
        if completed_at >= month_start:
            groq_month += gt
            dur_month += dur

    # Storage: walk /app/outputs directory
    storage_bytes = _total_output_size(Path("/app/outputs"))

    return {
        "groq_tokens_today": groq_today,
        "groq_tokens_month": groq_month,
        "audio_seconds_today": round(dur_today, 2),
        "audio_seconds_month": round(dur_month, 2),
        "total_transcriptions": total_completed,
        "storage_bytes": storage_bytes,
    }


def get_user_transcriptions(user_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Get the last N completed transcriptions sorted by completed_at desc."""
    try:
        client = get_redis_client()
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    tasks = []
    for key_bytes in client.scan_iter(match="task:*", count=200):
        key = key_bytes.decode() if isinstance(key_bytes, bytes) else key_bytes
        if ":generated:" in key or ":analysis" in key:
            continue

        raw = client.hgetall(key)
        if not raw:
            continue

        fields = {}
        for k, v in raw.items():
            k_str = k.decode() if isinstance(k, bytes) else k
            v_str = v.decode() if isinstance(v, bytes) else v
            fields[k_str] = v_str

        # Check if this task belongs to the requesting user
        task_user_id = fields.get("user_id")
        if task_user_id and task_user_id != user_id:
            continue

        if fields.get("status") != "completed":
            continue

        task_id = key.replace("task:", "")
        completed_at_str = fields.get("completed_at", "")
        completed_at = float(completed_at_str) if completed_at_str else None

        duration_str = fields.get("duration_seconds", "")
        duration_seconds = float(duration_str) if duration_str else None

        groq_str = fields.get("groq_tokens", "")
        groq_tokens = int(groq_str) if groq_str else None

        cost_str = fields.get("credits_cost", "")
        credits_cost = float(cost_str) if cost_str else 1.0

        created_via = fields.get("created_via", "webapp")

        tasks.append({
            "task_id": task_id,
            "source_name": fields.get("source_name"),
            "duration_seconds": duration_seconds,
            "groq_tokens": groq_tokens,
            "status": fields.get("status", "completed"),
            "completed_at": completed_at,
            "output_folder": fields.get("output_folder"),
            "credits_cost": credits_cost,
            "created_via": created_via,
        })

    # Sort by completed_at descending, take last N
    tasks.sort(key=lambda t: t["completed_at"] or 0, reverse=True)
    return tasks[:limit]


def _start_of_day(ts: float) -> float:
    """Return unix timestamp for start of today (UTC)."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return dt.timestamp()


def _start_of_month(ts: float) -> float:
    """Return unix timestamp for start of current calendar month (UTC)."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return dt.timestamp()


def _total_output_size(output_dir: Path) -> int:
    """Recursively sum bytes of all files under output_dir."""
    total = 0
    if not output_dir.exists():
        return 0
    for item in output_dir.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def reset_all_free_credits() -> int:
    """Reset free_credits to DAILY_FREE_CREDITS (6) for ALL users and reset
    ai_cards_used_today for ALL tiers (every tier has a daily card allowance
    as of 2026-07-16) daily at 12:00 PM UTC."""
    import logging
    from app.config import settings
    logger = logging.getLogger(__name__)
    client = get_supabase_client()
    now_utc = datetime.now(timezone.utc)
    today_start_utc = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    daily = float(settings.DAILY_FREE_CREDITS)

    try:
        # Pass 1: Reset free_credits for all users
        # with stale last_reset_date
        result1 = client.from_("profiles").update({
            "free_credits": daily,
            "last_reset_date": now_utc.isoformat(),
        }).lt(
            "last_reset_date", today_start_utc.isoformat()
        ).execute()
        count1 = len(result1.data) if result1.data else 0

        # Pass 2: Reset free_credits for users
        # with null last_reset_date
        result2 = client.from_("profiles").update({
            "free_credits": daily,
            "last_reset_date": now_utc.isoformat(),
        }).is_("last_reset_date", "null").execute()
        count2 = len(result2.data) if result2.data else 0

        # Pass 3: Reset ai_cards_used_today for ALL users (free tier now has
        # a 3-card daily allowance, so nobody is excluded from the reset)
        result3 = client.from_("profiles").update({
            "ai_cards_used_today": 0,
            "ai_cards_reset_date": now_utc.isoformat(),
        }).gt("ai_cards_used_today", 0).execute()
        cards_reset = len(result3.data) if result3.data else 0

        total = count1 + count2
        logger.info(
            f"[DailyReset] Reset free_credits for {total} users, "
            f"AI cards reset for {cards_reset} users"
        )
        return total

    except Exception as e:
        logger.error(f"[DailyReset] Failed: {e}")
        return 0
