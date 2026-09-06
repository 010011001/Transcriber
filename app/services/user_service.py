"""User service for profile-related operations."""
import logging
import os
import time
import redis
from contextlib import contextmanager
# NOTE: timedelta must be imported HERE, not inside functions — a local
# `from datetime import datetime` anywhere in a function shadows the module
# `datetime` for the WHOLE function scope (caused the 2026-07-18 prod bug:
# UnboundLocalError in get_user_profile's lazy-expiry for every paid tier).
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional

from app.services.supabase_client import get_supabase_client, get_auth_client
from app.services.redis_service import get_redis_client
from app.services.exceptions import ValidationError, NotFoundError, ServiceUnavailableError, ProcessingError, StorageError

logger = logging.getLogger(__name__)


# ── 2026-07-16 billing redesign ──────────────────────────────────────────────
# Tiers are STORED subscription state (Dodo auto-renew), no longer derived from
# credit balances. Pools: free_credits (daily 20, file/URL only) · sub_credits
# (monthly, reset on renewal, no rollover) · addon_credits (never expire) ·
# trial_credits (7-day welcome pass, all services).
# See docs/superpowers/specs/2026-07-16-billing-redesign-subscriptions-design.md

# Tier facts + the trial predicate live in the leaf module app.services.tiers
# (single source of truth; re-exported here because most callers import them
# from user_service).
from app.services.tiers import (  # noqa: F401  (re-exports)
    PAID_TIERS,
    has_active_trial,
    parse_iso_dt as _parse_iso_dt,
)

# Legacy tier values that may still be stored pre-migration.
_LEGACY_TIER_MAP = {"basic": "starter"}

# The four columns that hold spendable balance. Every write to one of them —
# spend, grant, refund, pool reset — must happen under credit_lock() below.
CREDIT_COLUMNS = ("free_credits", "trial_credits", "sub_credits", "addon_credits")


@contextmanager
def credit_lock(user_id: str, busy_message: str = "Credit system busy. Please try again."):
    """THE lock that serializes every write to a profile's credit columns.

    Every credit mutation is a read-modify-write across two Supabase
    round-trips (read the row, write the new balance). consume_credits has
    always held this lock; the GRANT side never did, so a purchase landing
    while a transcription was being charged overwrote the deduction — or,
    in the other interleaving, destroyed the credits the customer had just
    paid for. Neither leaves a trace: no exception, no log, just a wrong
    number. See tests/unit/test_credit_lock_concurrency.py.

    Same KEY as consume_credits, so the two serialize against each other.
    Different FAILURE mode, deliberately:

      consume_credits  fail_open=False   — never spend unlocked (double-spend).
      grants/refunds   fail_open="outage" — fail closed on contention (a real
        concurrent writer: wait for it), but proceed on a Redis outage. A
        grant that refuses to run is a customer who paid and got nothing, and
        _handle_successful_payment inserts the payment row BEFORE crediting,
        so the hourly reconciler would consider that payment already handled
        and never heal it. Losing the lock must not lose the credits.
    """
    from app.services.redis_service import redis_lock

    with redis_lock(
        f"lock:user_credits:{user_id}", ttl=30, retries=250, interval=0.1,
        fail_open="outage", busy_message=busy_message,
    ) as held:
        yield held


def add_credits(user_id: str, field: str, amount: float) -> Dict[str, Any]:
    """Add `amount` to ONE credit column, serialized against every other
    credit write. The single entry point for grants and refunds.

    Returns the updated profile. `amount` may be negative (a correction), but
    spending goes through consume_credits, which understands pool ordering.
    """
    if field not in CREDIT_COLUMNS:
        raise ValidationError(f"Not a credit column: {field}")
    if not amount:
        return get_user_profile(user_id)

    with credit_lock(user_id):
        profile = get_user_profile(user_id)
        current = float(profile.get(field, 0.0) or 0.0)
        return update_user_profile(user_id, {field: current + float(amount)})


def trial_credits_available(profile: dict) -> float:
    """Trial welcome-pass credits, spendable on ALL services while the 7-day
    trial is active. 0 once trial_ends_at passes — no cron needed."""
    if not has_active_trial(profile):
        return 0.0
    return max(0.0, float(profile.get("trial_credits", 0.0)))


def expire_stale_trial_credits(profile: dict, user_id: str, client=None) -> dict:
    """Zero the stored trial_credits once the 7-day window has closed.

    trial_credits_available() and consume_credits() already treat expired trial
    credits as unspendable (both gate on has_active_trial), so this is NOT a
    credit leak — but the raw column lingered and inflated the DISPLAYED balance
    (/auth/me returns it verbatim), so an expired-trial account showed trial
    credits it could never spend. Write-on-read, idempotent, no cron — mirrors
    the lazy subscription-expiry in get_user_profile. Mutates + returns profile.
    """
    if float(profile.get("trial_credits", 0.0) or 0.0) > 0 and not has_active_trial(profile):
        client = client or get_supabase_client()
        try:
            client.from_("profiles").update({"trial_credits": 0.0}).eq("id", user_id).execute()
        except Exception as e:
            # Non-blocking — the returned profile is corrected regardless. But a
            # persistent failure leaves spendable trial credits on the row after
            # the trial has ended.
            from app.services.silent_errors import swallow
            swallow(e, "user_service.expire_trial_credits.write", user_id=user_id)
        profile["trial_credits"] = 0.0
    return profile


def sub_credits_for_tier(tier: str) -> float:
    """Monthly subscription-credit allowance for a paid tier."""
    from app.config import settings
    return {
        "starter": settings.SUB_CREDITS_STARTER,
        "creator": settings.SUB_CREDITS_CREATOR,
        "pro": settings.SUB_CREDITS_PRO,
    }.get(tier, 0.0)


def emit_subscription_ended_notice(user_id: str, email, name, plan_label: str, reason: str) -> None:
    """Best-effort: tell a user their paid plan ended (in-app + email), ONCE.

    reason: 'payment_failed' | 'cancelled' | 'grandfathered'. Fires from BOTH the
    Dodo expired/failed webhook and the lazy-expiry in normalize_profile_row; a
    Redis SETNX guard (`sub_ended_notified:{user_id}`, 14d) makes it at-most-once
    per lapse so the two paths — or concurrent reads at the exact expiry moment —
    never double-send. Every step is wrapped: a notice failure must never break a
    profile read or a webhook.
    """
    try:
        r = get_redis_client()
        if r is not None and not r.set(f"sub_ended_notified:{user_id}", reason, nx=True, ex=1209600):
            return  # already notified within the guard window
    except Exception as e:
        # Redis down — fall through; create_notification's dedup_key still
        # guards in-app dupes. Recorded because losing this guard is how a
        # customer gets told twice that their plan ended.
        from app.services.silent_errors import swallow
        swallow(e, "user_service.sub_ended_notice.dedup_guard", user_id=user_id)

    label = plan_label or "your plan"
    if reason == "payment_failed":
        title = "Subscription ended — payment failed"
        msg = f"We couldn't renew {label}, so your account is now on the Free plan. Add-on credits are kept."
    elif reason == "grandfathered":
        title = "Complimentary Pro access ended"
        msg = "Your free Pro pass ended — your account is now on the Free plan. Add-on credits are kept."
    else:  # cancelled (ran to period end)
        title = "Subscription ended"
        msg = f"{label} has ended and your account is now on the Free plan. Add-on credits are kept."
    try:
        from app.services.notification_service import create_notification
        create_notification(user_id, "subscription", title, msg,
                            link="/pricing", dedup_key=f"sub_ended:{user_id}")
    except Exception as e:
        logger.warning(f"[billing] subscription-ended notification failed for {user_id}: {e}")
    if email:
        try:
            from app.worker.tasks import send_subscription_ended_email as _task
            _task.apply_async(args=[email, name or "", label, reason], queue="hermes")
        except Exception as e:
            logger.warning(f"[billing] subscription-ended email enqueue failed for {user_id}: {e}")


def normalize_profile_row(profile: Dict[str, Any], user_id: str, client=None,
                          notify: bool = True) -> Dict[str, Any]:
    """Bring a freshly-read profiles row up to date ON READ (no cron):
      1. map legacy tier values (basic → starter)
      2. lazily expire a lapsed paid subscription (past sub_renews_at + grace)
         → free, and fire the one-time 'subscription ended' notice
      3. zero welcome-pass trial_credits once the 7-day trial window closes

    Idempotent + best-effort. THE single source of read-time truth — shared by
    get_user_profile AND the /auth/me handler (which reads the row directly), so
    the two readers can never diverge on tier / credits (the /auth/me drift the
    audit flagged). Mutates and returns `profile`.
    """
    client = client or get_supabase_client()

    # 1. Legacy tier rename (basic → starter).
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

    # 2. Lazy subscription expiry (belt-and-braces behind the Dodo webhooks):
    #    a paid tier whose renewal date is > grace days past due drops to free.
    if stored_tier in PAID_TIERS:
        from app.config import settings
        renews_at = _parse_iso_dt(profile.get("sub_renews_at"))
        prior_status = profile.get("sub_status")
        # ONE day for EVERY lapse, whatever the status (operator decision
        # 2026-09-06, superseding the 2026-07-20 "no grace for a known-ending
        # plan" split). Enough for a late renewal webhook or a card retry to
        # land; not enough to be free service. The uniform rule is also the one
        # the nightly sweep enforces, so read-time and sweep-time agree by
        # construction rather than by two copies of a conditional staying in step.
        grace_days = settings.SUB_EXPIRY_GRACE_DAYS
        if renews_at and datetime.now(timezone.utc) > renews_at + timedelta(days=grace_days):
            downgrade = {
                "subscription_tier": "free",
                "sub_status": "expired",
                "sub_credits": 0.0,
            }
            try:
                client.from_("profiles").update(downgrade).eq("id", user_id).execute()
            except Exception as e:
                # Non-blocking — the returned profile is corrected in memory, so
                # THIS request gates correctly. But the row still says paid: if
                # the write keeps failing, a lapsed subscriber keeps their tier
                # in the database indefinitely and nothing says so.
                from app.services.silent_errors import swallow
                swallow(e, "user_service.lazy_downgrade.write", user_id=user_id,
                        tier=stored_tier)
            profile.update(downgrade)
            # Tell the user their plan lapsed (once). A grandfathered pass, a
            # cancelled sub that ran out, and a past-due lapse read differently.
            reason = ("grandfathered" if prior_status == "grandfathered"
                      else "cancelled" if prior_status == "cancelled"
                      else "payment_failed")
            if notify:
                emit_subscription_ended_notice(
                    user_id, profile.get("email"), profile.get("full_name"),
                    f"{stored_tier.capitalize()} plan", reason)

    # 3. Lazy trial expiry: zero welcome-pass credits once trial_ends_at passes,
    #    so the stored/displayed balance agrees with trial_credits_available (0).
    expire_stale_trial_credits(profile, user_id, client)

    # 4. Annual plans: MONTHLY credit top-up (2026-07-31).
    #    Paying yearly buys 12 monthly pools, not one 12x pool. Dodo fires
    #    subscription.renewed once a YEAR for these, so the webhook cannot do
    #    it — this is the only thing that refreshes an annual subscriber's
    #    credits in months 2-12.
    refresh_annual_monthly_pool(profile, user_id, client)
    return profile


def expire_lapsed_subscriptions(notify: bool = True, client=None) -> Dict[str, int]:
    """Downgrade every paid tier whose renewal date is more than the grace period
    past due — WITHOUT waiting for the user to show up.

    Why this exists. normalize_profile_row is lazy: it corrects a row only when
    something reads it. Access is gated through that same read, so a lapsed user
    never gets free service — but the STORED row stays paid until they return. On
    2026-09-06 that left 15 accounts stale, one of them 35 days past renewal, and
    every count or admin view built on `profiles` overstated the paid base.

    Deliberately does NOT re-implement the expiry rule. It selects paid-tier rows
    and hands each to normalize_profile_row, which owns the date arithmetic, the
    downgrade payload and the lapse notice. One definition of "expired", used by
    both the read path and this sweep, so the two cannot drift apart.

    notify=False suppresses only the user-facing notice. Used for the one-off
    backfill, where telling someone their plan ended a month ago is noise rather
    than news. The downgrade itself always happens.
    """
    client = client or get_supabase_client()
    checked = expired = 0
    try:
        rows = (client.from_("profiles")
                .select("id, email, full_name, subscription_tier, sub_status, "
                        "sub_renews_at, sub_credits, trial_credits, trial_ends_at, "
                        "sub_period, sub_credits_refreshed_at")
                .in_("subscription_tier", list(PAID_TIERS))
                .execute()).data or []
    except Exception as e:
        from app.services.silent_errors import swallow
        swallow(e, "user_service.expire_lapsed_subscriptions.query")
        return {"checked": 0, "expired": 0}

    for row in rows:
        checked += 1
        user_id = row.get("id")
        if not user_id:
            continue
        before = row.get("subscription_tier")
        try:
            after = normalize_profile_row(dict(row), user_id, client, notify=notify)
        except Exception as e:
            # One malformed row must never abort the nightly run for everyone else.
            from app.services.silent_errors import swallow
            swallow(e, "user_service.expire_lapsed_subscriptions.row", user_id=user_id)
            continue
        if before in PAID_TIERS and after.get("subscription_tier") == "free":
            expired += 1
            logger.info(f"[expire-sweep] {user_id}: {before} -> free "
                        f"(renewed {row.get('sub_renews_at')}, notify={notify})")

    if expired:
        logger.info(f"[expire-sweep] checked {checked} paid rows, expired {expired}")
    return {"checked": checked, "expired": expired}


def refresh_annual_monthly_pool(profile: Dict[str, Any], user_id: str, client=None) -> None:
    """Top an ANNUAL subscriber's monthly pool up once per calendar month.

    Calendar month, not a 30-day window: that gives exactly 12 top-ups a year
    with no drift, and is trivial to reason about when a customer asks why
    their credits changed on the 1st.

    Monthly subscribers are untouched — the Dodo renewal webhook already
    resets their pool, and running both would double-grant.
    Idempotent and best-effort; a failure here must never block a profile read.
    """
    if profile.get("sub_period") != "annual":
        return
    tier = profile.get("subscription_tier")
    if tier not in PAID_TIERS:
        return
    if profile.get("sub_status") not in ("active", "cancelled"):
        # past_due / expired must NOT be handed a fresh pool.
        return

    now = datetime.now(timezone.utc)
    last = _parse_iso_dt(profile.get("sub_credits_refreshed_at"))
    if last is not None and (last.year, last.month) == (now.year, now.month):
        return  # already topped up this calendar month

    pool = sub_credits_for_tier(tier)
    update = {"sub_credits": pool, "sub_credits_refreshed_at": now.isoformat()}
    try:
        (client or get_supabase_client()).from_("profiles").update(
            update).eq("id", user_id).execute()
    except Exception as e:  # noqa: BLE001 — never block a profile read
        logger.warning(f"annual monthly refresh failed for {user_id}: {e}")
        return
    profile.update(update)
    try:
        from app.services.credit_ledger_service import record_transaction
        record_transaction(user_id, pool, "annual_monthly_refresh",
                           metadata={"tier": tier})
    except Exception as e:
        # The pool WAS topped up; only the audit row failed. An annual
        # subscriber's monthly grants vanishing from the ledger is the kind of
        # gap you discover during a billing dispute.
        from app.services.silent_errors import swallow
        swallow(e, "user_service.annual_refresh.ledger", user_id=user_id, tier=tier)
    logger.info(f"Annual monthly pool refreshed: user={user_id} tier={tier} -> {pool}")


def get_user_profile(user_id: str) -> Dict[str, Any]:
    """Get user profile from Supabase, normalized on read (legacy tier, lazy
    subscription + trial expiry — see normalize_profile_row)."""
    client = get_supabase_client()
    try:
        result = client.from_("profiles").select("*").eq("id", user_id).execute()
        if result.data:
            return normalize_profile_row(result.data[0], user_id, client)
    except Exception as e:
        logger.warning(f"get_user_profile exception for {user_id}: {e}")

    # Profile not found — dynamically create it to recover gracefully
    try:
        logger.info(f"Profile not found for user_id={user_id}. Attempting auto-creation...")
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
            logger.warning(f"supabase auth fetch error: {auth_err}")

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
            logger.info(f"Successfully auto-created profile for {email}")
            return insert_res.data[0]
    except Exception as create_err:
        logger.error(f"Failed to auto-create profile: {create_err}")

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


# One ZSET per user: member = "{reservation_id}:{amount}", score = expiry epoch.
#
# This used to be one Redis STRING per reservation, summed with
# scan_iter("credit_reservation:{user}:*"). SCAN walks the ENTIRE keyspace —
# MATCH filters server-side, it does not index — and with no `count` it does so
# 10 keys per round-trip. Measured: 5,001 round-trips against a 50k-key
# keyspace, to read the one or two keys that belong to this user, on every
# upload, while holding a lock with a 10s TTL. A ZSET makes the read O(this
# user's reservations) and keeps the self-healing property that mattered: an
# expired lease is purged by score, so a crashed worker releases its hold.
def _reservations_key(user_id: str) -> str:
    return f"credit_reservations:{user_id}"


def _sum_active_reservations(redis_client, user_id: str) -> float:
    """Sum this user's live reservations, dropping any whose lease has expired."""
    key = _reservations_key(user_id)
    now = time.time()
    total = 0.0
    try:
        redis_client.zremrangebyscore(key, "-inf", now)
        for member in redis_client.zrange(key, 0, -1):
            if isinstance(member, bytes):
                member = member.decode("utf-8", "ignore")
            try:
                total += float(member.rsplit(":", 1)[1])
            except (IndexError, ValueError):
                pass
    except Exception:
        return 0.0  # advisory gate — never block a real job on a Redis hiccup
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
        # Count existing holds even when the lock could not be taken. This used
        # to fall back to `0.0` — i.e. "nobody else has anything reserved" —
        # exactly when contention proved that they did. The gate then passed
        # every racing job, each one ran a full transcription we paid Groq for,
        # and only the deduction at the end failed. Reading the ZSET unlocked is
        # slightly stale; pretending it is empty is simply wrong.
        reserved = _sum_active_reservations(redis_client, user_id)

        if available - reserved < amount:
            return None

        reservation_id = uuid.uuid4().hex
        key = _reservations_key(user_id)
        redis_client.zadd(key, {f"{reservation_id}:{amount}": time.time() + _RESERVATION_TTL_SECONDS})
        redis_client.expire(key, _RESERVATION_TTL_SECONDS)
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
        key = _reservations_key(user_id)
        # Members carry their amount, so drop by id prefix. A user holds a
        # handful of reservations at most, so this stays trivial.
        for member in redis_client.zrange(key, 0, -1):
            raw = member.decode("utf-8", "ignore") if isinstance(member, bytes) else member
            if raw.rsplit(":", 1)[0] == reservation_id:
                redis_client.zrem(key, member)
                break
    except Exception:
        pass  # the lease score expires it anyway


def estimate_transcription_credits(
    duration_minutes: float,
    free_credits: float = 0.0,
    basic_credits: float = 0.0,
    pro_credits: float = 0.0,
) -> float:
    """
    Estimate credits required for a transcription (matches consume_transcription_credit).

    2026-07-31 (rev 6): file/URL transcription bills 1 credit per started
    FILE_CREDIT_UNIT_MINUTES (3 min) — no matter which pool pays. The legacy
    pool args are accepted and ignored so old call sites don't break.
    (Live bills at CREDIT_UNIT_MINUTES = 2 min; Voice AI at its own
    VOICE_AGENT_BLOCK_MINUTES = 3 min / 12 credits. Three separate units —
    do not assume one is derivable from another.)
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
    from app.config import settings
    from app.services.redis_service import redis_lock

    if amount <= 0:
        return get_user_profile(user_id), {}

    # FAIL CLOSED: no lock (contention OR Redis down) => no spend — never
    # risk a double-spend by proceeding unlocked. TTL 30s covers multiple
    # Supabase round-trips inside the lock so it can't auto-expire
    # mid-deduction and let a second request in (TOCTOU).
    #
    # retries=250 (25s) rather than the 5s default, because of WHERE this runs.
    # A load test on 2026-08-11 (50 concurrent uploads, 10 users) lost 4 of 49
    # jobs to "Credit system busy": the default 50x0.1s gave up while earlier
    # holders were still doing their two Supabase round-trips, which stretch
    # under load. Each waiter then failed a transcription that had ALREADY
    # been done and paid for.
    #
    # Waiting is the cheap side of this trade. The alternative — adding
    # ServiceUnavailableError to the task's autoretry_for — re-runs the whole
    # task body, re-downloading and re-transcribing a file that succeeded, and
    # paying Groq a second time. Waiting 25s costs nothing but a worker slot.
    #
    # The ceiling is the TTL: a holder cannot keep the lock beyond 30s, so
    # waiting 25s can never outlast a legitimate holder — it only ever queues
    # behind real work, never a stuck one.
    with redis_lock(
        f"lock:user_credits:{user_id}", ttl=30, retries=250, interval=0.1,
        busy_message="Credit system busy. Please try again.",
    ):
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
    user_id: str, tier: str, renews_at: Optional[str], subscription_id: Optional[str],
    period: str = "monthly",
) -> Dict[str, Any]:
    """Activate (or switch to) a paid tier: full monthly pool, new period end.

    Mid-cycle plan changes go through here too — the pool is set to the NEW
    tier's full amount immediately (operator decision: upgrades feel instant).

    `period` is the BILLING cadence ('monthly' | 'annual'), not the credit
    cadence — credits are monthly either way. On an annual plan Dodo only
    fires renewed once a year, so sub_credits_refreshed_at starts the clock
    that normalize_profile_row uses to top the pool up each month.
    """
    if tier not in PAID_TIERS:
        raise ValidationError(f"Unknown subscription tier: {tier}")
    update = {
        "subscription_tier": tier,
        "sub_status": "active",
        "sub_credits": sub_credits_for_tier(tier),
        "sub_renews_at": renews_at,
        "sub_period": period if period in ("monthly", "annual") else "monthly",
        "sub_credits_refreshed_at": datetime.now(timezone.utc).isoformat(),
        "dodo_subscription_id": subscription_id,
        # Subscribing ENDS the free trial: clear any leftover trial credits and
        # close the trial window (operator decision 2026-07-18). Trial credits
        # are already inert for a paid tier — this also stops them resurrecting
        # if the user later cancels back to free inside the old trial window.
        "trial_credits": 0.0,
        "trial_ends_at": None,
    }
    # Under credit_lock: this SETS sub_credits to the full pool, which would
    # otherwise overwrite a deduction that consume_credits was making at the
    # same moment (and lose that charge).
    with credit_lock(user_id):
        updated = update_user_profile(user_id, update)
    try:
        from app.services.credit_ledger_service import record_transaction
        record_transaction(user_id, sub_credits_for_tier(tier), "subscription_activation",
                           metadata={"tier": tier, "subscription_id": subscription_id})
    except Exception:
        pass
    # Clear the 'ended' de-dupe guard so a LATER lapse of this new subscription
    # notifies again (matters for the 1-day renewal test accounts that lapse and
    # re-subscribe repeatedly within the 14-day guard window).
    try:
        get_redis_client().delete(f"sub_ended_notified:{user_id}")
    except Exception:
        pass
    return updated


def apply_subscription_renewal(user_id: str, tier: str, renews_at: Optional[str],
                               period: str = "monthly") -> Dict[str, Any]:
    """Renewal: RESET the monthly pool to the tier amount (no rollover).

    Fires monthly for monthly plans and ANNUALLY for annual ones — which is
    exactly why annual plans also get the lazy monthly top-up in
    normalize_profile_row. Resetting the refresh clock here keeps the two
    paths from double-granting in the same month.
    """
    if tier not in PAID_TIERS:
        raise ValidationError(f"Unknown subscription tier: {tier}")
    update = {
        "subscription_tier": tier,
        "sub_status": "active",
        "sub_credits": sub_credits_for_tier(tier),
        "sub_renews_at": renews_at,
        "sub_period": period if period in ("monthly", "annual") else "monthly",
        "sub_credits_refreshed_at": datetime.now(timezone.utc).isoformat(),
    }
    # Under credit_lock: this SETS sub_credits to the full pool, which would
    # otherwise overwrite a deduction that consume_credits was making at the
    # same moment (and lose that charge).
    with credit_lock(user_id):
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
    from app.config import settings
    from app.services.redis_service import redis_lock

    limit = settings.STARTER_COACH_PREVIEWS_PER_WEEK
    with redis_lock(f"lock:coach_preview:{user_id}", retries=30, fail_open=True):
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


# Studio AI cards: free daily allowance per tier (2026-07-16 redesign), then
# AI_CARD_OVERFLOW_COST credits per extra card from trial → sub → addon pools.
# Quantities live in the tier matrix (app/services/tiers.py).
from app.services.tiers import TIER_MATRIX as _TIER_MATRIX

AI_CARD_DAILY_ALLOWANCE = {
    tier: row["cards_per_day"] for tier, row in _TIER_MATRIX.items()
}


def card_daily_allowance(profile: dict) -> int:
    """Complimentary Studio AI cards per day for THIS user.

    Free gets 0 (2026-07-20: the old 3/day freebie was removed) — but a free
    account with an ACTIVE 7-day trial keeps TRIAL_CARDS_PER_DAY so the trial
    still showcases Studio AI. Paid tiers use their tier-matrix allowance.
    Beyond the allowance, cards cost AI_CARD_OVERFLOW_COST from trial → sub →
    addon (never the daily file/URL pool).
    """
    from app.config import settings
    tier = profile.get("subscription_tier", "free")
    if tier == "free":
        return int(settings.TRIAL_CARDS_PER_DAY) if has_active_trial(profile) else 0
    return int(AI_CARD_DAILY_ALLOWANCE.get(tier, 0))


def _no_card_allowance_message(spendable: float, cost: float) -> str:
    """Copy for a user who gets NO complimentary cards and can't pay for one."""
    return (
        "Studio AI cards are available on a paid plan, or during your free trial. "
        f"You can also use credits ({cost:g} per card) — you have {spendable:g}."
    )


def _ai_cards_used_after_reset(profile: dict) -> int:
    """Card count for today, honoring the noon-UTC reset boundary (read-only)."""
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
    allowance = card_daily_allowance(profile)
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
        if allowance == 0:
            raise ValueError(_no_card_allowance_message(spendable, cost))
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

    Complimentary daily allowance per user (card_daily_allowance): free 0 /
    active trial TRIAL_CARDS_PER_DAY / starter 20 / creator 50 / pro 100.
    Beyond the allowance a card costs AI_CARD_OVERFLOW_COST credits from
    trial -> sub -> addon (never the daily file/URL pool). A free account with
    no spendable pools therefore gets no Studio AI cards at all (2026-07-20).

    Resets daily at 12:00 PM UTC (same as free credits).
    Unused free cards do NOT carry over.
    Returns updated profile dict.
    Raises ValueError if insufficient credits.
    """
    from app.config import settings
    from app.services.redis_service import redis_lock

    # Historic policy: fail CLOSED on contention (concurrent card requests
    # must serialize) but OPEN on a Redis outage — a duplicate free card is
    # cheaper than blocking generation, and the credit overflow path below
    # still goes through the fail-closed consume_credits lock.
    with redis_lock(f"lock:user_ai_cards:{user_id}", fail_open="outage",
                    busy_message="Could not acquire lock. System busy."):
        # Re-fetch inside lock
        profile = get_user_profile(user_id)
        tier = profile.get("subscription_tier", "free")
        allowance = card_daily_allowance(profile)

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
            if allowance == 0:
                raise ValueError(_no_card_allowance_message(spendable, cost))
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
    from app.services.redis_service import iter_user_task_hashes

    now_ts = time.time()
    day_start = _start_of_day(now_ts)
    month_start = _start_of_month(now_ts)

    groq_today = 0
    groq_month = 0
    dur_today = 0.0
    dur_month = 0.0
    total_completed = 0

    # Per-user index (O(own tasks)) — replaces the full task:* keyspace scan.
    try:
        user_tasks = list(iter_user_task_hashes(user_id))
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    for _task_id, fields in user_tasks:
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
    from app.services.redis_service import iter_user_task_hashes

    # Per-user index (O(own tasks)) — replaces the full task:* keyspace scan.
    try:
        user_tasks = list(iter_user_task_hashes(user_id))
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    tasks = []
    for task_id, fields in user_tasks:
        if fields.get("status") != "completed":
            continue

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
    """Reset free_credits to DAILY_FREE_CREDITS (12) for ALL users and reset
    ai_cards_used_today for ALL tiers (every tier has a daily card allowance
    as of 2026-07-16) daily at 12:00 PM UTC.

    KNOWN LIMITATION: this bulk reset writes the flat default (12); it does NOT
    honor a per-row `max_free_credits` (the lazy reset in consume_credits does).
    No divergence today — migration 26 moved every row's max_free_credits to 12
    to match, and nothing sets a custom value. That pairing is load-bearing: if
    the two ever drift, a user's daily pool depends on whether they transcribed
    before or after noon UTC. If a custom daily allowance is ever introduced,
    switch this to
    a raw `UPDATE ... SET free_credits = max_free_credits` (the supabase client
    can't do a column-to-column update) so the nightly job stops clobbering it."""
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
