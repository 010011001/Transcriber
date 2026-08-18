"""Reconcile Dodo against our own records — the safety net under the webhooks.

WHY THIS EXISTS
    Every credit a customer buys arrives via ONE channel: a Dodo webhook. Dodo
    retries, and duplicate deliveries are already blocked, but retries are not
    infinite. If our endpoint is down or broken for the whole retry window the
    event is gone for good, and the failure is SILENT in the worst possible
    way: the customer's money left their account, our database has no record
    that the transaction ever happened, and no dashboard can show a row that
    does not exist. Nobody finds out until they complain or charge back.

    Hermes' existing `payment_failures` check cannot see this either — it
    counts rows in OUR payments table with status='failed'. A payment that
    succeeded at Dodo and never reached us produces no row at all.

    So the only way to detect it is to ask Dodo what it thinks happened and
    diff. That is this module.

HOW IT STAYS SAFE
    It does NOT contain its own crediting logic. It re-enters the exact same
    `_handle_successful_payment` the webhook uses, so there is one code path
    for granting credits and it cannot drift.

    Double-crediting is prevented by the DATABASE, not by this module's checks:
    payments.provider_session_id carries a UNIQUE constraint
    (payments_provider_session_id_key) and holds Dodo's payment_id — the same
    value in the webhook payload, in payments.list() and in
    payments.retrieve(). Whichever channel inserts first grants the credits;
    the loser's INSERT raises a unique violation, `_insert_payment_record`
    returns False, and its caller skips crediting. Order does not matter and
    the two paths need no coordination. The pre-check below ("which ids do we
    already hold?") only avoids pointless work — it is NOT the guarantee,
    because two processes can both read 'no' and both proceed.

    That constraint predates this module (it was called
    payments_stripe_session_id_key until migration 29 renamed it). It is now
    load-bearing for reconciliation: do not drop it.
"""
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Where the heartbeat leaves its result for the Hermes check to read. The check
# itself must stay read-only, so the task writes and the check observes.
REDIS_STATE_KEY = "reconcile:payments:last"
STATE_TTL_SECONDS = 7 * 24 * 3600


def _known_session_ids(since_iso: str) -> set:
    """provider_session_id values we already hold for the window."""
    from app.services.supabase_client import get_supabase_client
    try:
        rows = (get_supabase_client().table("payments")
                .select("provider_session_id")
                .gte("created_at", since_iso).execute().data) or []
        return {r["provider_session_id"] for r in rows if r.get("provider_session_id")}
    except Exception as e:
        logger.error(f"[reconcile] could not read local payments: {e}")
        raise


def _iter_dodo(pager, limit: int = 500):
    """Flatten a Dodo pagination object, bounded so a bad window cannot spin."""
    out = []
    try:
        for item in pager:
            out.append(item)
            if len(out) >= limit:
                logger.warning(f"[reconcile] hit the {limit}-item cap; window may be too wide")
                break
    except Exception as e:
        logger.error(f"[reconcile] pagination failed after {len(out)} items: {e}")
    return out


def reconcile_payments(hours: int = 48) -> Dict[str, Any]:
    """Heal one-off payments Dodo succeeded but we never recorded.

    Subscription-cycle charges pass through the same handler, which records the
    money row; the TIER is repaired separately by reconcile_subscriptions,
    because activating a plan is driven by subscription.* events, not payment.*.
    """
    import asyncio

    from app.routes.payments import dodo, _handle_successful_payment, _payment_id

    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    since_iso = since.isoformat()

    remote = _iter_dodo(dodo.payments.list(created_at_gte=since, status="succeeded"))
    known = _known_session_ids(since_iso)

    missing: List[Any] = [p for p in remote if _payment_id(p) and _payment_id(p) not in known]
    healed, failed = [], []

    for p in missing:
        pid = _payment_id(p)
        try:
            # event_id="" -> stored as NULL. The unique index on
            # provider_session_id is what makes this safe to run against a
            # payment the webhook may deliver a second later.
            asyncio.run(_handle_successful_payment(p, event_id=""))
            healed.append(pid)
            logger.error(  # error-level ON PURPOSE: money nearly went missing
                f"[reconcile] HEALED a payment the webhook never delivered: {pid}"
            )
        except Exception as e:
            failed.append(pid)
            logger.error(f"[reconcile] failed to heal payment {pid}: {e}")

    return {
        "checked": len(remote),
        "already_recorded": len(remote) - len(missing),
        "healed": healed,
        "failed": failed,
    }


def _renewal_is_stale(ours, theirs) -> bool:
    """Is our stored sub_renews_at behind the period Dodo is now billing?

    True only when both dates parse AND ours is meaningfully earlier, so an
    unreadable or missing date never triggers a spurious re-activation. The
    one-hour slack absorbs clock skew and the gap between Dodo writing the new
    period and our webhook landing.
    """
    from app.services.tiers import parse_iso_dt

    a, b = parse_iso_dt(ours), parse_iso_dt(theirs)
    if a is None or b is None:
        return False
    return (b - a) > timedelta(hours=1)


def reconcile_subscriptions() -> Dict[str, Any]:
    """Repair accounts Dodo bills as active but we still treat as free.

    The scarier half. A lost `subscription.active` leaves someone who paid $30
    sitting on the free tier — recording the money row alone would report
    'reconciled' while the customer still has nothing. Only ever UPGRADES:
    ending a subscription is already handled by the expired/cancelled webhooks
    and by the lazy expiry in normalize_profile_row, and letting this job
    downgrade would put it in a fight with them.
    """
    from app.routes.payments import dodo, PLANS, plan_tier, plan_period, _subscription_fields
    from app.services.user_service import apply_subscription_activation, get_user_profile

    remote = _iter_dodo(dodo.subscriptions.list(status="active"))
    healed, skipped, failed = [], 0, []

    for sub in remote:
        fields = _subscription_fields(sub)
        user_id = (fields["metadata"] or {}).get("user_id")
        plan_key = ((fields["metadata"] or {}).get("plan") or "").lower()
        if not user_id or plan_key not in PLANS:
            skipped += 1
            continue

        tier = plan_tier(plan_key)
        try:
            profile = get_user_profile(user_id)
        except Exception as e:
            failed.append(user_id)
            logger.error(f"[reconcile] profile read failed for {user_id}: {e}")
            continue

        # Tier + status agreeing is NOT enough. A lost `subscription.renewed`
        # leaves both correct while sub_renews_at still points at the period
        # that just ended and sub_credits was never reset — so the customer is
        # billed, gets no fresh credits, and then the lazy expiry in
        # normalize_profile_row downgrades them to free once
        # SUB_EXPIRY_GRACE_DAYS passes and emails them that their plan ended.
        # Comparing the renewal date catches that while it is still invisible.
        if (
            profile.get("subscription_tier") == tier
            and profile.get("sub_status") == "active"
            and not _renewal_is_stale(profile.get("sub_renews_at"), fields["next_billing_date"])
        ):
            continue  # agrees with Dodo — nothing to do

        try:
            apply_subscription_activation(
                user_id, tier, fields["next_billing_date"],
                fields["subscription_id"], period=plan_period(plan_key),
            )
            healed.append(user_id)
            logger.error(  # error-level ON PURPOSE
                f"[reconcile] HEALED a subscription Dodo bills as active but we had as "
                f"{profile.get('subscription_tier')}/{profile.get('sub_status')}: "
                f"user={user_id} -> {tier}"
            )
        except Exception as e:
            failed.append(user_id)
            logger.error(f"[reconcile] failed to activate {user_id} -> {tier}: {e}")

    return {
        "checked": len(remote),
        "healed": healed,
        "skipped_no_metadata": skipped,
        "failed": failed,
    }


def run_reconciliation(hours: int = 48) -> Dict[str, Any]:
    """Both halves + publish the result for the Hermes check to observe."""
    started = time.time()
    result: Dict[str, Any] = {"ts": started, "hours": hours}

    try:
        result["payments"] = reconcile_payments(hours)
    except Exception as e:
        result["payments"] = {"error": str(e)[:200]}
        logger.error(f"[reconcile] payments pass failed: {e}")

    try:
        result["subscriptions"] = reconcile_subscriptions()
    except Exception as e:
        result["subscriptions"] = {"error": str(e)[:200]}
        logger.error(f"[reconcile] subscriptions pass failed: {e}")

    result["healed_total"] = (
        len(result.get("payments", {}).get("healed", []) or [])
        + len(result.get("subscriptions", {}).get("healed", []) or [])
    )
    result["errored"] = bool(
        result.get("payments", {}).get("error") or result.get("subscriptions", {}).get("error")
        or result.get("payments", {}).get("failed") or result.get("subscriptions", {}).get("failed")
    )
    result["duration_s"] = round(time.time() - started, 2)

    try:
        import json
        from app.services.redis_service import get_redis_client
        get_redis_client().set(REDIS_STATE_KEY, json.dumps(result), ex=STATE_TTL_SECONDS)
    except Exception as e:  # never fail the job over its own telemetry
        logger.warning(f"[reconcile] could not publish state: {e}")

    logger.info(f"[reconcile] done in {result['duration_s']}s — healed={result['healed_total']}")
    return result
