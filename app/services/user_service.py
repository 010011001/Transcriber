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


def has_active_trial(profile: dict) -> bool:
    """Return True if user is on free tier with an active trial."""
    if profile.get("subscription_tier") != "free":
        return False
    trial_ends_at = profile.get("trial_ends_at")
    if not trial_ends_at:
        return False
    try:
        from datetime import datetime, timezone
        trial_dt = datetime.fromisoformat(
            str(trial_ends_at).replace("Z", "+00:00")
        )
        return trial_dt > datetime.now(timezone.utc)
    except Exception:
        return False

def is_premium_or_trial(profile: dict) -> bool:
    """Return True if user has access to premium features.
    
    Premium = basic, pro, or free with active trial.
    """
    tier = profile.get("subscription_tier", "free")
    if tier in ("basic", "pro"):
        return True
    return has_active_trial(profile)


def get_user_profile(user_id: str) -> Dict[str, Any]:
    """Get user profile from Supabase."""
    client = get_supabase_client()
    try:
        result = client.from_("profiles").select("*").eq("id", user_id).execute()
        if result.data:
            profile = result.data[0]
            # Compute real tier from credit balances — self-heal if stored tier is wrong
            computed_tier = _compute_tier(
                float(profile.get("pro_credits", 0.0)),
                float(profile.get("basic_credits", 0.0)),
            )
            if profile.get("subscription_tier") != computed_tier:
                try:
                    client.from_("profiles").update(
                        {"subscription_tier": computed_tier}
                    ).eq("id", user_id).execute()
                except Exception:
                    pass  # Non-blocking — computed tier still returned correctly
            profile["subscription_tier"] = computed_tier
            return profile
    except Exception as e:
        import sys; sys.stderr.write(f"get_user_profile exception for {user_id}: {e}\n"); sys.stderr.flush()

    # Profile not found — dynamically create it to recover gracefully
    try:
        import sys; sys.stderr.write(f"Profile not found for user_id={user_id}. Attempting auto-creation...\n"); sys.stderr.flush()
        # Fallback values
        email = f"user_{user_id}@soundinked-test.com"
        full_name = "QA User"
        gender = "Other"
        birthdate = "2000-01-01"
        tier = "free"
        
        try:
            auth_res = client.auth.admin.get_user_by_id(user_id)
            if auth_res and hasattr(auth_res, "user") and auth_res.user:
                email = getattr(auth_res.user, "email", email)
                meta = getattr(auth_res.user, "user_metadata", {}) or {}
                if meta:
                    full_name = meta.get("full_name", full_name)
                    gender = meta.get("gender", gender)
                    birthdate = meta.get("birthdate", birthdate)
        except Exception as auth_err:
            import sys; sys.stderr.write(f"supabase auth fetch error: {auth_err}\n"); sys.stderr.flush()

        from datetime import datetime, timezone
        insert_payload = {
            "id": user_id,
            "email": email,
            "full_name": full_name,
            "birthdate": birthdate,
            "gender": gender,
            "subscription_tier": "free",
            "free_credits": 5.0,
            "basic_credits": 0.0,
            "pro_credits": 0.0,
            "terms_accepted_at": datetime.now(timezone.utc).isoformat()
        }
        insert_res = client.from_("profiles").insert(insert_payload).execute()
        if insert_res.data:
            import sys; sys.stderr.write(f"Successfully auto-created profile for {email}\n"); sys.stderr.flush()
            return insert_res.data[0]
    except Exception as create_err:
        import sys; sys.stderr.write(f"Failed to auto-create profile: {create_err}\n"); sys.stderr.flush()

    raise NotFoundError(f"Profile not found and auto-creation failed for user_id={user_id}")



def get_paid_credits(user_id: str) -> float:
    """Paid pools only (pro + basic) — no free credits, no reset simulation.

    Precheck balance for premium voice/live features that bill paid_only
    (Live, TTS Translator speak, Voice AI). Trial users are exempt from
    paid_only billing, so callers should use get_available_credits for them.
    """
    profile = get_user_profile(user_id)
    return float(profile.get("basic_credits", 0.0)) + float(profile.get("pro_credits", 0.0))


def get_available_credits(user_id: str) -> float:
    """Returns the total number of credits a user currently has available."""
    from datetime import datetime, timezone
    profile = get_user_profile(user_id)
    
    tier = profile.get("subscription_tier", "free")
    free_credits = float(profile.get("free_credits", 0.0))
    basic_credits = float(profile.get("basic_credits", 0.0))
    pro_credits = float(profile.get("pro_credits", 0.0))
    last_reset_str = profile.get("last_reset_date")

    now_utc = datetime.now(timezone.utc)

    # Simulate free credit reset if necessary just for the count
    if tier == "free":
        needs_reset = False
        if not last_reset_str:
            needs_reset = True
        else:
            try:
                last_reset_date = datetime.fromisoformat(last_reset_str)
                if last_reset_date.date() < now_utc.date():
                    needs_reset = True
            except ValueError:
                pass

        if needs_reset:
            free_credits = float(profile.get("max_free_credits", 5.0))

    return free_credits + basic_credits + pro_credits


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
    free_credits: float,
    basic_credits: float,
    pro_credits: float,
) -> float:
    """
    Estimate credits required for a transcription (matches consume_transcription_credit).

    Free pool: ceil(duration_minutes / 10), each credit covers 10 minutes.
    Remainder: ceil(remaining_minutes / 30) from basic + pro pools.
    """
    import math

    if duration_minutes <= 0:
        duration_minutes = 1.0

    remaining_minutes = duration_minutes
    free_cost = 0.0

    if free_credits > 0:
        required_free = math.ceil(remaining_minutes / 10)
        if free_credits >= required_free:
            free_cost = float(required_free)
            remaining_minutes = 0.0
        else:
            free_cost = float(free_credits)
            minutes_covered = free_credits * 10
            remaining_minutes = max(0.0, duration_minutes - minutes_covered)

    paid_cost = math.ceil(remaining_minutes / 30) if remaining_minutes > 0 else 0
    return free_cost + float(paid_cost)


def estimate_transcription_credits_for_user(
    user_id: str, duration_minutes: float
) -> float:
    """Estimate credits for user_id using current profile balances."""
    profile = get_user_profile(user_id)
    return estimate_transcription_credits(
        duration_minutes,
        float(profile.get("free_credits", 0.0)),
        float(profile.get("basic_credits", 0.0)),
        float(profile.get("pro_credits", 0.0)),
    )


def consume_transcription_credit(
    user_id: str,
    duration_minutes: float = 0,
    amount: Optional[float] = None,
    paid_only: bool = False,
) -> tuple[Dict[str, Any], float]:
    """
    Consumes credits using split logic:

    Step 1 — Free credits (all users get 5/day):
        cost = ceil(duration_minutes / 10)
        Use as many free credits as available up to cost
        Track remaining_minutes after free deduction

    Step 2 — If remaining_minutes > 0:
        cost = ceil(remaining_minutes / 30)
        Deduct from basic_credits then pro_credits
        If not enough → raise ValueError

    If amount is passed directly (legacy path), use old cascade logic.

    paid_only=True (amount path only) skips the free pool entirely and
    deducts pro→basic. Used by premium voice/live features (Live, TTS
    Translator speak, Voice AI) so free daily credits stay reserved for
    file/URL transcription. Callers must pass paid_only=False for
    active-trial users — the trial rides on free credits by design.
    Returns updated profile dict.
    """
    import math
    from datetime import datetime, timezone
    import time

    profile = get_user_profile(user_id)

    # ── Redis lock ────────────────────────────────────────────────────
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
            time.sleep(0.1)
        if not lock_acquired:
            raise ServiceUnavailableError(
                "Could not acquire lock to consume credit. System busy."
            )
    except ServiceUnavailableError:
        raise
    except Exception as e:
        # FAIL CLOSED: if Redis is unreachable we cannot serialize the credit
        # deduction, so refuse rather than risk a double-spend by proceeding
        # lock-free. Surfaces as a transient "system busy" to the caller.
        raise ServiceUnavailableError(
            "Credit system temporarily unavailable. Please try again."
        )

    try:
        # Re-fetch inside lock
        profile = get_user_profile(user_id)

        tier = profile.get("subscription_tier", "free")
        free_credits = float(profile.get("free_credits", 5.0))
        basic_credits = float(profile.get("basic_credits", 0.0))
        pro_credits = float(profile.get("pro_credits", 0.0))
        last_reset = profile.get("last_reset_date")

        now_utc = datetime.now(timezone.utc)
        update_data: Dict[str, Any] = {}

        # ── Daily free credit reset ───────────────────────────────────
        needs_reset = True
        if last_reset:
            try:
                if isinstance(last_reset, str):
                    if last_reset.endswith("Z"):
                        last_reset = last_reset[:-1] + "+00:00"
                    last_reset_dt = datetime.fromisoformat(last_reset)
                else:
                    last_reset_dt = last_reset
                last_reset_utc = last_reset_dt.astimezone(timezone.utc)
                if last_reset_utc.date() == now_utc.date():
                    needs_reset = False
            except Exception as e:
                print(f"Time parse error: {e}")

        reset_granted = 0.0
        if needs_reset:
            reset_granted = 5.0 - float(free_credits)
            free_credits = 5.0
            update_data["free_credits"] = free_credits
            update_data["last_reset_date"] = now_utc.isoformat()

        # ── Legacy path: amount passed directly ───────────────────────
        if amount is not None:
            remaining = float(amount)
            while remaining > 0:
                if not paid_only and free_credits >= 1.0:
                    deduct = min(free_credits, remaining)
                    free_credits -= deduct
                    remaining -= deduct
                    update_data["free_credits"] = free_credits
                elif pro_credits >= 1.0:
                    deduct = min(pro_credits, remaining)
                    pro_credits -= deduct
                    remaining -= deduct
                    update_data["pro_credits"] = pro_credits
                elif basic_credits >= 1.0:
                    deduct = min(basic_credits, remaining)
                    basic_credits -= deduct
                    remaining -= deduct
                    update_data["basic_credits"] = basic_credits
                else:
                    raise ValueError(
                        f"Insufficient credits. Please purchase more credits "
                        f"or wait for your daily reset at 12:00 PM UTC."
                    )
            updated_profile = update_user_profile(user_id, update_data)
            recalculate_subscription_tier(user_id, {
                "pro_credits": pro_credits,
                "basic_credits": basic_credits,
                "subscription_tier": profile.get("subscription_tier", "free"),
            })
            return updated_profile, float(amount)

        # ── New split path: duration_minutes based ────────────────────
        if duration_minutes <= 0:
            duration_minutes = 1.0

        remaining_minutes = duration_minutes
        free_cost = 0.0
        paid_cost = 0.0

        # Step 1 — Deduct from free credits (ceil per 10min)
        if free_credits > 0:
            required_free = math.ceil(remaining_minutes / 10)
            if free_credits >= required_free:
                # Free credits cover the full cost
                free_cost = required_free
                free_credits -= required_free
                remaining_minutes = 0
                update_data["free_credits"] = free_credits
            else:
                # Use all available free credits
                # Each free credit covers 10 minutes
                free_cost = free_credits
                minutes_covered = free_credits * 10
                remaining_minutes = max(0, remaining_minutes - minutes_covered)
                free_credits = 0
                update_data["free_credits"] = 0.0

        # Step 2 — Deduct remaining from basic/pro (ceil per 30min)
        if remaining_minutes > 0:
            paid_cost = math.ceil(remaining_minutes / 30)
            paid_available = basic_credits + pro_credits

            if paid_available < paid_cost:
                # Check if it's because they have no paid credits at all
                if paid_available == 0:
                    raise ValueError(
                        f"Not enough credits. You have {int(free_credits)} free credit(s) remaining. "
                        f"Buy a subscription or credit bundle to continue."
                    )
                else:
                    raise ValueError(
                        f"Not enough credits. You need {paid_cost} credit(s) but have "
                        f"{int(paid_available)} remaining. "
                        f"Buy more credits to continue."
                    )

            # Deduct from pro first, then basic
            remaining_paid = float(paid_cost)
            if pro_credits > 0:
                deduct = min(pro_credits, remaining_paid)
                pro_credits -= deduct
                remaining_paid -= deduct
                update_data["pro_credits"] = pro_credits

            if remaining_paid > 0 and basic_credits > 0:
                deduct = min(basic_credits, remaining_paid)
                basic_credits -= deduct
                remaining_paid -= deduct
                update_data["basic_credits"] = basic_credits

        total_cost = free_cost + paid_cost

        updated_profile = update_user_profile(user_id, update_data)

        # Ledger: record the daily reset grant (if any) then the deduction.
        try:
            from app.services.credit_ledger_service import record_transaction
            total_after = (float(updated_profile.get("free_credits", 0)) +
                           float(updated_profile.get("basic_credits", 0)) +
                           float(updated_profile.get("pro_credits", 0)))
            if reset_granted:
                record_transaction(user_id, reset_granted, "daily_free_reset",
                                   metadata={"note": "daily 12:00 UTC reset"})
            record_transaction(user_id, -total_cost, "transcription",
                               balance_after=total_after,
                               metadata={"duration_minutes": duration_minutes})
        except Exception:
            pass

        # Recalculate tier based on remaining paid credit pools
        recalculate_subscription_tier(user_id, {
            "pro_credits": pro_credits,
            "basic_credits": basic_credits,
            "subscription_tier": profile.get("subscription_tier", "free"),
        })

        return updated_profile, float(total_cost)

    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def recalculate_subscription_tier(user_id: str, profile: Dict[str, Any]) -> None:
    """Recalculate and update subscription_tier based on remaining credit pools.

    Priority:
        pro_credits > 0              → tier = pro
        pro_credits = 0, basic > 0   → tier = basic
        both = 0                     → tier = free

    Free credits never affect tier — they're a daily bonus for all tiers.
    Only called after a credit deduction, not on every request.
    """
    import logging
    logger = logging.getLogger(__name__)

    pro = float(profile.get("pro_credits", 0.0))
    basic = float(profile.get("basic_credits", 0.0))
    current_tier = profile.get("subscription_tier", "free")

    if pro > 0:
        new_tier = "pro"
    elif basic > 0:
        new_tier = "basic"
    else:
        new_tier = "free"

    if new_tier != current_tier:
        update_user_profile(user_id, {"subscription_tier": new_tier})
        logger.info(
            f"Tier downgrade: user={user_id} {current_tier} → {new_tier} "
            f"(pro={pro}, basic={basic})"
        )


def check_ai_card_limit(user_id: str) -> None:
    """
    Checks if the user has enough credits or free daily cards to access AI cards.
    Raises ValueError if insufficient, otherwise does nothing. (No credits deducted)
    """
    from datetime import datetime, timezone
    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")
    free_credits = float(profile.get("free_credits", 0.0))
    basic_credits = float(profile.get("basic_credits", 0.0))
    pro_credits = float(profile.get("pro_credits", 0.0))
    ai_cards_used_today = int(profile.get("ai_cards_used_today", 0))
    ai_cards_reset_date = profile.get("ai_cards_reset_date")
    now_utc = datetime.now(timezone.utc)
    
    def _is_trial_active() -> bool:
        trial_ends_at = profile.get("trial_ends_at")
        if not trial_ends_at: return False
        try:
            trial_dt = datetime.fromisoformat(str(trial_ends_at).replace("Z", "+00:00"))
            return now_utc < trial_dt
        except Exception:
            return False

    needs_reset = False
    if not ai_cards_reset_date:
        needs_reset = True
    else:
        try:
            if isinstance(ai_cards_reset_date, str):
                reset_dt = datetime.fromisoformat(ai_cards_reset_date.replace("Z", "+00:00"))
            else:
                reset_dt = ai_cards_reset_date
            reset_utc = reset_dt.astimezone(timezone.utc)
            today_noon = now_utc.replace(hour=12, minute=0, second=0, microsecond=0)
            if reset_utc < today_noon and now_utc >= today_noon:
                needs_reset = True
        except Exception:
            needs_reset = True

    if needs_reset:
        ai_cards_used_today = 0

    total_credits = free_credits + basic_credits + pro_credits

    if tier == "free" and _is_trial_active():
        if total_credits < 1.0:
            raise ValueError(
                "Not enough credits. You have 0 credits remaining. "
                "Buy more credits or wait for your daily reset at 12:00 PM UTC."
            )
    elif tier == "basic":
        if ai_cards_used_today >= 10 and total_credits < 0.5:
            raise ValueError(
                f"You've used your 10 free AI cards today. "
                f"You need 0.5 credits per card but have {round(total_credits, 1)} credits remaining. "
                f"Buy more credits or wait for your daily reset at 12:00 PM UTC."
            )
    elif tier == "pro":
        if ai_cards_used_today >= 20 and total_credits < 0.5:
            raise ValueError(
                f"You've used your 20 free AI cards today. "
                f"You need 0.5 credits per card but have {round(total_credits, 1)} credits remaining. "
                f"Buy more credits or wait for your daily reset at 12:00 PM UTC."
            )
    elif tier == "free":
        raise ValueError("You must be on a trial or paid plan to generate AI cards.")


def consume_ai_card(user_id: str) -> Dict[str, Any]:
    """
    Handles AI card generation cost per user tier.

    Free trial: 1 credit per card (always, no free allowance)
    Basic: 10 free cards/day, then 0.5 credits per card
    Pro: 20 free cards/day, then 0.5 credits per card
    Free (no trial): blocked — should never reach here

    Resets daily at 12:00 PM UTC (same as free credits).
    Unused free cards do NOT carry over.
    Returns updated profile dict.
    Raises ValueError if insufficient credits.
    """
    import math
    from datetime import datetime, timezone
    import time

    profile = get_user_profile(user_id)

    # ── Redis lock ────────────────────────────────────────────────────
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
        free_credits = float(profile.get("free_credits", 0.0))
        basic_credits = float(profile.get("basic_credits", 0.0))
        pro_credits = float(profile.get("pro_credits", 0.0))
        ai_cards_used_today = int(profile.get("ai_cards_used_today", 0))
        ai_cards_reset_date = profile.get("ai_cards_reset_date")

        now_utc = datetime.now(timezone.utc)
        update_data: Dict[str, Any] = {}

        # ── Check if trial is active ──────────────────────────────────
        def _is_trial_active() -> bool:
            trial_ends_at = profile.get("trial_ends_at")
            if not trial_ends_at:
                return False
            try:
                trial_dt = datetime.fromisoformat(
                    str(trial_ends_at).replace("Z", "+00:00")
                )
                return now_utc < trial_dt
            except Exception:
                return False

        # ── Daily reset check ─────────────────────────────────────────
        needs_reset = False
        if not ai_cards_reset_date:
            needs_reset = True
        else:
            try:
                if isinstance(ai_cards_reset_date, str):
                    reset_dt = datetime.fromisoformat(
                        ai_cards_reset_date.replace("Z", "+00:00")
                    )
                else:
                    reset_dt = ai_cards_reset_date
                reset_utc = reset_dt.astimezone(timezone.utc)
                # Reset if last reset was before today's noon
                today_noon = now_utc.replace(
                    hour=12, minute=0, second=0, microsecond=0
                )
                if reset_utc < today_noon and now_utc >= today_noon:
                    needs_reset = True
            except Exception:
                needs_reset = True

        if needs_reset:
            ai_cards_used_today = 0
            update_data["ai_cards_used_today"] = 0
            update_data["ai_cards_reset_date"] = now_utc.isoformat()

        # ── Free trial: 1 credit per card always ─────────────────────
        if tier == "free" and _is_trial_active():
            total_credits = free_credits + basic_credits + pro_credits
            if total_credits < 1.0:
                raise ValueError(
                    "Not enough credits. You have 0 credits remaining. "
                    "Buy more credits or wait for your daily reset at 12:00 PM UTC."
                )
            # Deduct 1 credit (cascade free → basic → pro)
            remaining = 1.0
            if free_credits >= remaining:
                free_credits -= remaining
                update_data["free_credits"] = free_credits
            elif free_credits > 0:
                remaining -= free_credits
                free_credits = 0
                update_data["free_credits"] = 0.0
                if basic_credits >= remaining:
                    basic_credits -= remaining
                    update_data["basic_credits"] = basic_credits
                elif pro_credits >= remaining:
                    pro_credits -= remaining
                    update_data["pro_credits"] = pro_credits
            elif basic_credits >= remaining:
                basic_credits -= remaining
                update_data["basic_credits"] = basic_credits
            elif pro_credits >= remaining:
                pro_credits -= remaining
                update_data["pro_credits"] = pro_credits

            update_data["ai_cards_used_today"] = ai_cards_used_today + 1
            return update_user_profile(user_id, update_data)

        # ── Basic: 10 free/day then 0.5 credits ──────────────────────
        if tier == "basic":
            daily_limit = 10
            if ai_cards_used_today < daily_limit:
                # Within free allowance — no credit cost
                update_data["ai_cards_used_today"] = ai_cards_used_today + 1
                return update_user_profile(user_id, update_data)
            else:
                # Over free limit — charge 0.5 credits
                cost = 0.5
                total_credits = free_credits + basic_credits + pro_credits
                if total_credits < cost:
                    raise ValueError(
                        f"You've used your {daily_limit} free AI cards today. "
                        f"You need 0.5 credits per card but have "
                        f"{round(total_credits, 1)} credits remaining. "
                        f"Buy more credits or wait for your daily reset at 12:00 PM UTC."
                    )
                # Deduct 0.5 credits (cascade free → basic → pro)
                remaining = cost
                if free_credits >= remaining:
                    free_credits -= remaining
                    update_data["free_credits"] = round(free_credits, 2)
                    remaining = 0
                elif free_credits > 0:
                    remaining -= free_credits
                    free_credits = 0
                    update_data["free_credits"] = 0.0

                if remaining > 0 and basic_credits >= remaining:
                    basic_credits -= remaining
                    update_data["basic_credits"] = round(basic_credits, 2)
                    remaining = 0
                elif remaining > 0 and basic_credits > 0:
                    remaining -= basic_credits
                    basic_credits = 0
                    update_data["basic_credits"] = 0.0

                if remaining > 0 and pro_credits >= remaining:
                    pro_credits -= remaining
                    update_data["pro_credits"] = round(pro_credits, 2)

                update_data["ai_cards_used_today"] = ai_cards_used_today + 1
                return update_user_profile(user_id, update_data)

        # ── Pro: 20 free/day then 0.5 credits ────────────────────────
        if tier == "pro":
            daily_limit = 20
            if ai_cards_used_today < daily_limit:
                update_data["ai_cards_used_today"] = ai_cards_used_today + 1
                return update_user_profile(user_id, update_data)
            else:
                cost = 0.5
                total_credits = free_credits + basic_credits + pro_credits
                if total_credits < cost:
                    raise ValueError(
                        f"You've used your {daily_limit} free AI cards today. "
                        f"You need 0.5 credits per card but have "
                        f"{round(total_credits, 1)} credits remaining. "
                        f"Buy more credits or wait for your daily reset at 12:00 PM UTC."
                    )
                remaining = cost
                if free_credits >= remaining:
                    free_credits -= remaining
                    update_data["free_credits"] = round(free_credits, 2)
                    remaining = 0
                elif free_credits > 0:
                    remaining -= free_credits
                    free_credits = 0
                    update_data["free_credits"] = 0.0

                if remaining > 0 and basic_credits >= remaining:
                    basic_credits -= remaining
                    update_data["basic_credits"] = round(basic_credits, 2)
                    remaining = 0
                elif remaining > 0 and basic_credits > 0:
                    remaining -= basic_credits
                    basic_credits = 0
                    update_data["basic_credits"] = 0.0

                if remaining > 0 and pro_credits >= remaining:
                    pro_credits -= remaining
                    update_data["pro_credits"] = round(pro_credits, 2)

                update_data["ai_cards_used_today"] = ai_cards_used_today + 1
                return update_user_profile(user_id, update_data)

        # ── Fallback — free with no trial: blocked ────────────────────
        raise ValueError(
            "Studio AI cards require a Basic or Pro plan. Upgrade to unlock."
        )

    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def _compute_tier(pro_credits: float, basic_credits: float) -> str:
    """Derive subscription tier from credit balances. Source of truth."""
    if pro_credits > 0:
        return "pro"
    elif basic_credits > 0:
        return "basic"
    return "free"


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
    """Reset free_credits to 5.0 for ALL users and
    reset ai_cards_used_today for basic/pro users
    daily at 12:00 PM UTC."""
    import logging
    logger = logging.getLogger(__name__)
    client = get_supabase_client()
    now_utc = datetime.now(timezone.utc)
    today_start_utc = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

    try:
        # Pass 1: Reset free_credits for all users
        # with stale last_reset_date
        result1 = client.from_("profiles").update({
            "free_credits": 5.0,
            "last_reset_date": now_utc.isoformat(),
        }).lt(
            "last_reset_date", today_start_utc.isoformat()
        ).execute()
        count1 = len(result1.data) if result1.data else 0

        # Pass 2: Reset free_credits for users
        # with null last_reset_date
        result2 = client.from_("profiles").update({
            "free_credits": 5.0,
            "last_reset_date": now_utc.isoformat(),
        }).is_("last_reset_date", "null").execute()
        count2 = len(result2.data) if result2.data else 0

        # Pass 3: Reset ai_cards_used_today for
        # basic and pro users
        result3 = client.from_("profiles").update({
            "ai_cards_used_today": 0,
            "ai_cards_reset_date": now_utc.isoformat(),
        }).in_(
            "subscription_tier", ["basic", "pro"]
        ).execute()
        cards_reset = len(result3.data) if result3.data else 0

        total = count1 + count2
        logger.info(
            f"[DailyReset] Reset free_credits for {total} users, "
            f"AI cards reset for {cards_reset} basic/pro users"
        )
        return total

    except Exception as e:
        logger.error(f"[DailyReset] Failed: {e}")
        return 0