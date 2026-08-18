"""Dodo Payments integration for SoundInked.

2026-07-16 billing redesign:
  - Subscription plans (Starter/Creator/Pro) are RECURRING Dodo subscription
    products — auto-renew monthly. The webhook drives tier + monthly credit
    pool (sub_credits resets in full each renewal, no rollover).
  - Add-on credit packs (Boost/Standard/Plus/Mega) stay one-time Checkout —
    their credits go to addon_credits and NEVER expire.

The `payments` table uses provider-neutral columns: `payment_provider`
('dodo'), `provider_session_id` (Dodo payment_id/subscription_id),
`provider_event_id` (webhook-id).
"""
import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from dodopayments import DodoPayments

from app.config import settings
from app.middleware.auth import require_auth, enforce_browser_origin
from app.services.user_service import get_user_profile, update_user_profile
from app.services.silent_errors import swallow

logger = logging.getLogger(__name__)
router = APIRouter(tags=["payments"])

# Initialize Dodo Payments client. webhook_key lets dodo.webhooks.unwrap()
# verify inbound webhook signatures (Standard Webhooks spec) without passing
# the key on every call.
dodo = DodoPayments(
    bearer_token=settings.DODO_PAYMENTS_API_KEY,
    webhook_key=settings.DODO_PAYMENTS_WEBHOOK_KEY,
    environment=settings.DODO_ENVIRONMENT,
)

# ── Subscription plans (recurring Dodo products) ──────────────────────
PLANS = {
    "starter": {
        "product_id_setting": "DODO_PRODUCT_SUB_STARTER",
        "monthly_credits": settings.SUB_CREDITS_STARTER,
        "label": "Starter Plan",
        "price": "$10/mo",
        "amount_usd": 10.00,
        "tier": "starter",
        "period": "monthly",
    },
    "creator": {
        "product_id_setting": "DODO_PRODUCT_SUB_CREATOR",
        "monthly_credits": settings.SUB_CREDITS_CREATOR,
        "label": "Creator Plan",
        "price": "$20/mo",
        "amount_usd": 20.00,
        "tier": "creator",
        "period": "monthly",
    },
    "pro": {
        "product_id_setting": "DODO_PRODUCT_SUB_PRO",
        "monthly_credits": settings.SUB_CREDITS_PRO,
        "label": "Pro Plan",
        "price": "$30/mo",
        "amount_usd": 30.00,
        "tier": "pro",
        "period": "monthly",
    },
    # ── Annual (2026-07-31): 2 months free ────────────────────────────
    # `monthly_credits` is deliberately the SAME as the monthly plan. Paying
    # yearly buys 12 monthly pools, not one 12x pool — otherwise a subscriber
    # could spend a year's allowance in week one and still hold the plan for
    # 11 months. Dodo fires subscription.renewed once a YEAR for these, so the
    # monthly top-up is done lazily on profile read (normalize_profile_row).
    "starter_annual": {
        "product_id_setting": "DODO_PRODUCT_SUB_STARTER_ANNUAL",
        "monthly_credits": settings.SUB_CREDITS_STARTER,
        "label": "Starter Plan (annual)",
        "price": "$100/yr",
        "amount_usd": 100.00,
        "tier": "starter",
        "period": "annual",
    },
    "creator_annual": {
        "product_id_setting": "DODO_PRODUCT_SUB_CREATOR_ANNUAL",
        "monthly_credits": settings.SUB_CREDITS_CREATOR,
        "label": "Creator Plan (annual)",
        "price": "$200/yr",
        "amount_usd": 200.00,
        "tier": "creator",
        "period": "annual",
    },
    "pro_annual": {
        "product_id_setting": "DODO_PRODUCT_SUB_PRO_ANNUAL",
        "monthly_credits": settings.SUB_CREDITS_PRO,
        "label": "Pro Plan (annual)",
        "price": "$300/yr",
        "amount_usd": 300.00,
        "tier": "pro",
        "period": "annual",
    },
}


def plan_tier(plan_key: str) -> str:
    """The TIER a plan key grants ('pro_annual' -> 'pro').

    The webhook must never write 'pro_annual' into subscription_tier — every
    access check compares against the three tier names.
    """
    return (PLANS.get(plan_key) or {}).get("tier", plan_key)


def plan_period(plan_key: str) -> str:
    return (PLANS.get(plan_key) or {}).get("period", "monthly")


def annual_available() -> bool:
    """True only when every annual Dodo product is configured. Showing an
    annual toggle that 400s at checkout is worse than not showing one."""
    return all(
        _product_id(PLANS[k]["product_id_setting"])
        for k in ("starter_annual", "creator_annual", "pro_annual")
    )

# ── Add-on credit packs (one-time; credits never expire) ──────────────
ADDONS = {
    # 2026-07-31 PHASE 2: rebuilt for the cent credit. The BIGGEST pack matches
    # the subscription rate exactly ($0.01/credit); smaller packs carry a
    # convenience premium. Dodo's flat $0.40 per transaction is why a $3 pack
    # no longer makes sense — it was 13% of the sale.
    "boost":    {"product_id_setting": "DODO_PRODUCT_ADDON_BOOST",    "credits": 400.0,  "label": "Boost Pack",    "amount_usd": 5.00},
    "standard": {"product_id_setting": "DODO_PRODUCT_ADDON_STANDARD", "credits": 900.0,  "label": "Standard Pack", "amount_usd": 10.00},
    "plus":     {"product_id_setting": "DODO_PRODUCT_ADDON_PLUS",     "credits": 2400.0, "label": "Plus Pack",     "amount_usd": 25.00},
    "mega":     {"product_id_setting": "DODO_PRODUCT_ADDON_MEGA",     "credits": 5000.0, "label": "Mega Pack",     "amount_usd": 50.00},
}

# Legacy bundle ids still accepted from older clients (pre-2026-07-16 UI).
_LEGACY_ADDON_ALIASES = {"bulk": "mega"}

# Legacy ONE-TIME plan packs (pre-redesign) — recognized in the webhook only,
# so a checkout completed right before deploy still credits correctly. Their
# credits land in addon_credits at the ×6 unit conversion (old paid credit
# = 30 min = 6 new 5-min credits); tier is NOT granted (tier now requires a
# subscription).
LEGACY_PACKS = {
    "basic": {"credits": 100.0 * 6, "label": "Basic Plan (legacy)", "amount_usd": 9.99},
    "pro":   {"credits": 300.0 * 6, "label": "Pro Plan (legacy)",   "amount_usd": 29.99},
    "starter":  {"credits": 25.0 * 6,  "label": "Starter Bundle (legacy)",  "amount_usd": 3.00},
    "standard": {"credits": 60.0 * 6,  "label": "Standard Bundle (legacy)", "amount_usd": 6.00},
    "plus":     {"credits": 100.0 * 6, "label": "Plus Bundle (legacy)",     "amount_usd": 10.00},
    "bulk":     {"credits": 500.0 * 6, "label": "Bulk Bundle (legacy)",     "amount_usd": 45.00},
}


def _product_id(setting_name: str) -> str:
    return getattr(settings, setting_name, "") or ""


class CheckoutRequest(BaseModel):
    # "starter" | "creator" | "pro", or the "_annual" variant of each
    pack: str


class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str


class BundleCheckoutRequest(BaseModel):
    bundle: str  # "boost" | "standard" | "plus" | "mega"


@router.post(
    "/checkout/session",
    response_model=CheckoutSessionResponse,
    dependencies=[Depends(enforce_browser_origin)],
)
async def create_checkout_session(
    body: CheckoutRequest,
    payload: dict = Depends(require_auth)
):
    """
    Create a Dodo Checkout session for a SUBSCRIPTION plan (auto-renews
    monthly). Returns checkout_url — frontend redirects user there.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Accepts 'starter' | 'creator' | 'pro' and their '_annual' variants.
    plan_key = body.pack.lower()
    plan = PLANS.get(plan_key)
    if not plan:
        raise HTTPException(
            status_code=400,
            detail="Invalid plan. Choose starter, creator or pro (optionally _annual)."
        )

    product_id = _product_id(plan["product_id_setting"])
    if not product_id:
        # An unconfigured ANNUAL product is the likely case — say so plainly
        # rather than leaving the buyer at a dead checkout.
        if plan_period(plan_key) == "annual":
            raise HTTPException(
                status_code=400,
                detail="Annual billing isn't available yet — please choose monthly.",
            )
        raise HTTPException(status_code=400, detail="Product not configured")

    profile = get_user_profile(user_id)
    user_email = profile.get("email", "")

    try:
        session = dodo.checkout_sessions.create(
            product_cart=[{"product_id": product_id, "quantity": 1}],
            customer={"email": user_email} if user_email else None,
            metadata={
                "user_id": user_id,
                "plan": plan_key,
            },
            return_url=f"{settings.FRONTEND_URL}/payment/success?sub={plan_key}",
        )

        logger.info(
            f"Created subscription checkout {session.session_id} "
            f"for user {user_id} plan={plan_key}"
        )

        return CheckoutSessionResponse(
            checkout_url=session.checkout_url,
            session_id=session.session_id,
        )

    except Exception as e:
        logger.error(f"Dodo error creating session: {e}")
        raise HTTPException(status_code=500, detail=f"Payment error: {str(e)}")


@router.post(
    "/checkout/bundle",
    response_model=CheckoutSessionResponse,
    dependencies=[Depends(enforce_browser_origin)],
)
async def create_bundle_checkout(
    body: BundleCheckoutRequest,
    payload: dict = Depends(require_auth)
):
    """
    Create a Dodo Checkout session for an ADD-ON credit pack (one-time;
    credits never expire). Subscribers only — trial users cannot buy add-ons.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Add-ons are subscriber-only by operator decision (trial users CANNOT buy
    # them even though they're otherwise premium). The policy is centralized in
    # app.services.access_control.SERVICE_POLICY[Service.CREDIT_BUNDLES] —
    # never inline this check again.
    from app.services.access_control import can_access, Service

    profile = get_user_profile(user_id)
    if not can_access(profile, Service.CREDIT_BUNDLES):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "bundle_access_denied",
                "message": "Add-on credit packs are available for subscribers only.",
                "service": Service.CREDIT_BUNDLES.value,
                "upgrade_url": "/pricing",
            }
        )
    tier = profile.get("subscription_tier", "free")

    addon_key = body.bundle.lower()
    addon_key = _LEGACY_ADDON_ALIASES.get(addon_key, addon_key)
    addon = ADDONS.get(addon_key)
    if not addon:
        raise HTTPException(
            status_code=400,
            detail="Invalid pack. Choose: boost, standard, plus, mega."
        )

    product_id = _product_id(addon["product_id_setting"])
    if not product_id:
        raise HTTPException(status_code=400, detail="Add-on product not configured")

    user_email = profile.get("email", "")

    try:
        session = dodo.checkout_sessions.create(
            product_cart=[{"product_id": product_id, "quantity": 1}],
            customer={"email": user_email} if user_email else None,
            metadata={
                "user_id": user_id,
                "addon": addon_key,
                "user_tier": tier,
            },
            return_url=f"{settings.FRONTEND_URL}/payment/success?addon={addon_key}",
        )

        return CheckoutSessionResponse(
            checkout_url=session.checkout_url,
            session_id=session.session_id,
        )

    except Exception as e:
        logger.error(f"Dodo add-on error: {e}")
        raise HTTPException(status_code=500, detail=f"Payment error: {str(e)}")


@router.post("/webhook")
async def dodo_webhook(request: Request, background_tasks: BackgroundTasks):
    """
    Dodo Payments webhook.

    Handles BOTH the subscription lifecycle (tier + monthly credit pool) and
    one-time payments (add-on packs, legacy packs):

        subscription.active     → activate/switch plan, full monthly pool
        subscription.renewed    → RESET monthly pool, new period end
        subscription.on_hold    → sub_status='past_due' (tier kept until grace)
        subscription.cancelled  → sub_status='cancelled' (tier until period end)
        subscription.expired/failed → downgrade to free now
        payment.succeeded       → add-on credits (or legacy pack credits);
                                  subscription-cycle charges are recorded only
        payment.failed          → recorded only

    Dodo follows the Standard Webhooks spec: the signature is verified with the
    webhook secret over (webhook-id, webhook-timestamp, webhook-signature)
    headers. Idempotency uses the unique `webhook-id` header.
    """
    payload = await request.body()
    headers = {
        "webhook-id": request.headers.get("webhook-id", ""),
        "webhook-signature": request.headers.get("webhook-signature", ""),
        "webhook-timestamp": request.headers.get("webhook-timestamp", ""),
    }

    try:
        # unwrap() verifies the signature (using the client's webhook_key) and
        # returns a typed event. Raises on bad/expired signature.
        event = dodo.webhooks.unwrap(payload.decode("utf-8"), headers=headers)
    except Exception as e:
        logger.error(f"Webhook verification failed: {e}")
        raise HTTPException(status_code=400, detail="Invalid signature")

    # Idempotency key is the unique webhook-id header (events may be retried
    # up to 8 times and can arrive out of order).
    event_id = headers["webhook-id"]

    if _already_processed(event_id):
        logger.info(f"Webhook event {event_id} already processed — skipping (idempotent)")
        return {"status": "ok", "idempotent": True}

    event_type = str(getattr(event, "type", "") or "")

    if event_type.startswith("subscription."):
        await _handle_subscription_event(event_type, event.data, event_id, background_tasks)
    elif event_type == "payment.succeeded":
        await _handle_successful_payment(event.data, event_id)
    elif event_type == "payment.failed":
        await _handle_failed_payment(event.data, event_type, event_id)
    elif event_type.startswith("dispute."):
        _handle_dispute_event(event_type, event.data, event_id)
    elif event_type.startswith("refund."):
        _handle_refund_event(event_type, event.data, event_id)

    return {"status": "ok"}


def _handle_dispute_event(event_type: str, data, event_id: str):
    """Record a Dodo dispute (chargeback) so the admin can investigate it.
    Best-effort — never fail the webhook over a bookkeeping insert."""
    try:
        from app.services.dispute_service import record_dispute
        record_dispute(event_type, data, event_id)
    except Exception as e:
        logger.error(f"Failed to record dispute event {event_type}: {e}")


def _handle_refund_event(event_type: str, data, event_id: str):
    """Record a Dodo refund (succeeded/failed) for admin visibility."""
    try:
        from app.services.dispute_service import record_refund
        status = "succeeded" if event_type.endswith("succeeded") else "failed"
        record_refund(data, event_id, status=status)
    except Exception as e:
        logger.error(f"Failed to record refund event {event_type}: {e}")


def _already_processed(event_id: str) -> bool:
    """Return True if this webhook event was already handled (idempotency).

    Primary mechanism: an atomic Redis SET-if-not-exists keyed on the Dodo
    webhook-id. If the key already existed, this is a duplicate delivery.

    Fallback (Redis down): check the payments table for the event id. If both
    Redis and the DB check fail, we fail OPEN (return False) so a genuine first
    delivery is never silently dropped.
    """
    if not event_id:
        # No id to dedup on — let it through rather than blocking a real payment.
        return False

    try:
        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        # nx=True -> only sets if absent. Returns truthy on first set, None on dupe.
        # Keep for 7 days, well beyond Dodo's retry window (~28h across 8 retries).
        first_time = r.set(f"dodo_event:{event_id}", "1", nx=True, ex=604800)
        if first_time:
            return False  # we are the first to see it
        return True  # key already existed -> duplicate
    except Exception as e:
        logger.warning(f"Redis idempotency check failed ({e}); falling back to DB check")

    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        existing = sb.table("payments").select("id").eq(
            "provider_event_id", event_id
        ).limit(1).execute()
        return bool(existing.data)
    except Exception as e:
        logger.error(f"DB idempotency check failed ({e}); processing event to avoid dropping payment")
        return False


def _obj_get(obj, key, default=None):
    """Read `key` from a Dodo SDK object OR a plain dict."""
    val = getattr(obj, key, None)
    if val is None and isinstance(obj, dict):
        val = obj.get(key)
    return default if val is None else val


def _payment_metadata(payment) -> dict:
    """Extract the metadata dict from a Dodo Payment/Subscription object."""
    md = _obj_get(payment, "metadata")
    return dict(md) if md else {}


def _payment_id(payment) -> str:
    """Extract the payment_id from a Dodo Payment object (or dict)."""
    return str(_obj_get(payment, "payment_id", "") or "")


# ── Subscription lifecycle ─────────────────────────────────────────────

def _subscription_fields(sub) -> dict:
    """Normalize the useful fields off a Dodo Subscription object/dict."""
    next_billing = _obj_get(sub, "next_billing_date") or _obj_get(sub, "current_period_end")
    return {
        "subscription_id": str(_obj_get(sub, "subscription_id", "") or ""),
        "next_billing_date": str(next_billing) if next_billing else None,
        "metadata": _payment_metadata(sub),
        "status": str(_obj_get(sub, "status", "") or ""),
    }


def _notify_subscription(background_tasks, profile, plan, renews_at, event_id, renewed):
    """Tell the subscriber their plan is active/renewed: in-app notification
    (fast, inline) + a confirmation email (scheduled, non-blocking). Both are
    best-effort — a failure here must never fail the webhook."""
    if not profile:
        return
    user_id = profile.get("id")
    email = profile.get("email")
    name = profile.get("full_name") or ""
    label = plan["label"]
    credits = plan["monthly_credits"]
    try:
        from app.services.notification_service import create_notification
        if renewed:
            title = "Plan renewed ✓"
            msg = f"Your {label} renewed — {credits:.0f} credits refreshed."
        else:
            title = "Subscription active 🎉"
            msg = f"You're on the {label} — {credits:.0f} credits added to your account."
        create_notification(user_id, "subscription", title, msg,
                            link="/profile", dedup_key=event_id)
    except Exception as e:
        logger.warning(f"Subscription notification failed for {user_id}: {e}")
    if email and background_tasks is not None:
        try:
            from app.services.email_service import send_subscription_email
            background_tasks.add_task(
                send_subscription_email, email, name, label, credits, renews_at, renewed)
        except Exception as e:
            logger.warning(f"Subscription email scheduling failed for {user_id}: {e}")


async def _handle_subscription_event(event_type: str, sub, event_id: str, background_tasks=None):
    """Drive tier + monthly credit pool from the Dodo subscription lifecycle."""
    from app.services.user_service import (
        apply_subscription_activation,
        apply_subscription_renewal,
        apply_subscription_end,
        set_subscription_status,
    )

    fields = _subscription_fields(sub)
    metadata = fields["metadata"]
    user_id = metadata.get("user_id")
    plan_key = (metadata.get("plan") or "").lower()

    if not user_id:
        logger.error(f"Subscription webhook {event_type} missing user_id in metadata")
        return
    if plan_key not in PLANS:
        logger.error(f"Subscription webhook {event_type} with unknown plan '{plan_key}'")
        return

    plan = PLANS[plan_key]
    sub_id = fields["subscription_id"]
    # 'pro_annual' is a PLAN key, not a tier. subscription_tier must always be
    # one of starter/creator/pro — every access check compares against those.
    tier = plan_tier(plan_key)
    period = plan_period(plan_key)

    try:
        if event_type == "subscription.active":
            # Mid-cycle plan change: if the user already has a DIFFERENT active
            # Dodo subscription, this activation replaces it — set the new
            # plan's full pool immediately and best-effort cancel the old one
            # so they aren't double-billed next cycle.
            old_sub_id = None
            try:
                profile = get_user_profile(user_id)
                old_sub_id = profile.get("dodo_subscription_id")
            except Exception as e:
                # Losing this means the OLD subscription is never cancelled and
                # the customer gets double-billed next cycle. Silent today.
                swallow(e, "payments.plan_change.read_old_sub", user_id=user_id)

            updated = apply_subscription_activation(
                user_id, tier, fields["next_billing_date"], sub_id, period=period
            )
            _notify_subscription(background_tasks, updated, plan,
                                 fields["next_billing_date"], event_id, renewed=False)
            # NOTE: do NOT write a payment-history row here. Dodo fires a
            # separate payment.succeeded for the charge, which _handle_
            # successful_payment records — writing one here too produced a
            # DUPLICATE $-row per subscription (one from activation, one from
            # the charge) even though the user is billed once. The charge event
            # is the single source of the money row (initial AND renewals).
            if old_sub_id and sub_id and old_sub_id != sub_id:
                _cancel_dodo_subscription(old_sub_id)
            logger.info(f"Subscription ACTIVE: user={user_id} plan={plan_key} sub={sub_id}")

        elif event_type == "subscription.renewed":
            updated = apply_subscription_renewal(
                user_id, tier, fields["next_billing_date"], period=period
            )
            _notify_subscription(background_tasks, updated, plan,
                                 fields["next_billing_date"], event_id, renewed=True)
            logger.info(f"Subscription RENEWED: user={user_id} plan={plan_key} "
                        f"pool reset to {plan['monthly_credits']}")

        elif event_type in ("subscription.on_hold", "subscription.past_due"):
            set_subscription_status(user_id, "past_due")
            logger.warning(f"Subscription PAST DUE: user={user_id} sub={sub_id}")

        elif event_type == "subscription.cancelled":
            # Keep the tier until the period end — the lazy expiry check in
            # get_user_profile downgrades after sub_renews_at + grace.
            set_subscription_status(user_id, "cancelled")
            logger.info(f"Subscription CANCELLED (runs to period end): user={user_id}")

        elif event_type in ("subscription.expired", "subscription.failed"):
            updated = apply_subscription_end(user_id, status="expired")
            # Tell the subscriber their plan ended + they're on Free. A failed
            # renewal charge reads differently from a cancel that ran to term.
            reason = "payment_failed" if event_type == "subscription.failed" else "cancelled"
            from app.services.user_service import emit_subscription_ended_notice
            emit_subscription_ended_notice(
                user_id, (updated or {}).get("email"), (updated or {}).get("full_name"),
                plan["label"], reason)
            logger.info(f"Subscription ENDED ({reason}): user={user_id} — downgraded to free")

        else:
            logger.info(f"Unhandled subscription event {event_type} for user {user_id}")
    except Exception as e:
        logger.error(f"Failed to process {event_type} for user {user_id}: {e}")


def _cancel_dodo_subscription(subscription_id: str) -> None:
    """Best-effort cancel of a replaced subscription (mid-cycle plan change)."""
    try:
        dodo.subscriptions.update(subscription_id, status="cancelled")
        logger.info(f"Cancelled replaced subscription {subscription_id}")
        return
    except Exception as e:
        logger.warning(f"subscriptions.update cancel failed for {subscription_id}: {e}")
    try:
        dodo.subscriptions.update(subscription_id, cancel_at_next_billing_date=True)
        logger.info(f"Flagged replaced subscription {subscription_id} to cancel at next cycle")
    except Exception as e:
        logger.error(
            f"Could not cancel replaced subscription {subscription_id}: {e} — "
            f"MANUAL ACTION: cancel it in the Dodo dashboard to avoid double-billing."
        )


# ── One-time payments (add-ons + legacy packs) ─────────────────────────

async def _handle_failed_payment(payment, event_type: str, event_id: str = ""):
    """Record a failed payment — no credit changes."""
    metadata = _payment_metadata(payment)
    user_id = metadata.get("user_id")
    pack_key = metadata.get("addon") or metadata.get("plan") or metadata.get("pack") or metadata.get("bundle")

    if not user_id or not pack_key:
        logger.warning(f"Failed payment missing metadata: {event_type}")
        return

    label = (ADDONS.get(pack_key) or LEGACY_PACKS.get(pack_key) or
             PLANS.get(pack_key) or {}).get("label", pack_key)

    _insert_payment_record(
        user_id=user_id,
        session_id=_payment_id(payment),
        event_id=event_id,
        pack_key=pack_key,
        pack={"label": label, "is_plan": pack_key in PLANS},
        credits_added=0,
        credit_column="addon_credits",
        status="failed",
    )
    logger.info(f"Recorded failed payment: user={user_id} pack={pack_key}")


async def _handle_successful_payment(payment, event_id: str = ""):
    """Process a successful one-time payment.

    - metadata.addon → grant never-expiring addon_credits.
    - metadata.pack/bundle (LEGACY, pre-redesign checkout) → grant the old
      pack's credits ×6 into addon_credits (unit conversion; no tier grant).
    - subscription-cycle charge (has subscription_id, plan metadata) → record
      the payment row only; the pool reset happens on subscription.renewed.
    """
    metadata = _payment_metadata(payment)
    session_id = _payment_id(payment)
    user_id = metadata.get("user_id")
    addon_key = (metadata.get("addon") or "").lower()
    legacy_key = metadata.get("pack") or metadata.get("bundle")
    plan_key = (metadata.get("plan") or "").lower()
    subscription_id = _obj_get(payment, "subscription_id")

    if not user_id:
        logger.error("Webhook missing user_id in metadata")
        return

    try:
        # ── Subscription-cycle charge: the SINGLE money row for a sub ──
        # (initial charge AND every renewal). subscription.active/renewed set
        # the credit pool; THIS records the charge. credits_added here is
        # display-only — _insert_payment_record never mutates the balance — so
        # the payment history shows "$X · +N credits" for each cycle.
        if plan_key in PLANS or subscription_id:
            plan = PLANS.get(plan_key)
            if plan is None and subscription_id:
                # Renewal charge whose metadata lacks `plan` — fall back to the
                # user's current tier so the row still shows plan + amount.
                try:
                    tier = get_user_profile(user_id).get("subscription_tier", "")
                    plan = PLANS.get(tier)
                except Exception:
                    plan = None
            _insert_payment_record(
                user_id=user_id,
                session_id=session_id,
                event_id=event_id,
                pack_key=plan_key or "subscription",
                pack={"label": (plan or {}).get("label", "Subscription charge"), "is_plan": True},
                credits_added=(plan or {}).get("monthly_credits", 0),
                credit_column="sub_credits",
                status="succeeded",
                record_type="subscription",
                amount_usd=(plan or {}).get("amount_usd"),
            )
            logger.info(f"Recorded subscription charge: user={user_id} plan={plan_key or '?'}")
            return

        # ── Add-on pack ───────────────────────────────────────────────
        if addon_key:
            addon = ADDONS.get(addon_key)
            if not addon:
                logger.error(f"Unknown addon: {addon_key}")
                return
            # Insert FIRST — this is the idempotency gate. If it returns False
            # the event is a duplicate (or insert failed); skip crediting.
            if not _insert_payment_record(
                user_id=user_id,
                session_id=session_id,
                event_id=event_id,
                pack_key=addon_key,
                pack={"label": addon["label"], "is_plan": False},
                credits_added=addon["credits"],
                credit_column="addon_credits",
                status="succeeded",
                record_type="addon",
                amount_usd=addon["amount_usd"],
            ):
                return
            _grant_addon_credits(user_id, addon["credits"], addon_key)
            return

        # ── Legacy pack/bundle (bought before the redesign deploy) ────
        if legacy_key:
            legacy = LEGACY_PACKS.get(legacy_key)
            if not legacy:
                logger.error(f"Unknown legacy pack: {legacy_key}")
                return
            if not _insert_payment_record(
                user_id=user_id,
                session_id=session_id,
                event_id=event_id,
                pack_key=legacy_key,
                pack={"label": legacy["label"], "is_plan": False},
                credits_added=legacy["credits"],
                credit_column="addon_credits",
                status="succeeded",
                record_type="addon",
                amount_usd=legacy["amount_usd"],
            ):
                return
            _grant_addon_credits(user_id, legacy["credits"], legacy_key)
            return

        logger.warning(f"payment.succeeded with no recognizable metadata for user {user_id}")

    except Exception as e:
        logger.error(f"Failed to process payment for user {user_id}: {e}")


def _grant_addon_credits(user_id: str, credits: float, tag: str) -> None:
    """Add never-expiring credits to addon_credits + ledger entry.

    Goes through add_credits (which holds lock:user_credits) rather than doing
    its own read-modify-write: unlocked, a purchase landing while the customer
    was being charged for a transcription silently destroyed the credits they
    had just bought.
    """
    from app.services.user_service import add_credits
    add_credits(user_id, "addon_credits", float(credits))
    logger.info(f"Add-on credits granted: user={user_id} +{credits} ({tag})")
    try:
        from app.services.credit_ledger_service import record_transaction
        record_transaction(user_id, float(credits), "purchase", metadata={"pack": tag})
    except Exception as e:
        # Credits ARE granted above; only the audit row failed. Worth knowing —
        # a ledger that has quietly stopped recording purchases is invisible
        # until someone disputes a balance and there is nothing to show them.
        swallow(e, "payments.grant_addon.ledger", user_id=user_id, pack=tag)


def _insert_payment_record(
    user_id: str,
    session_id: str,
    event_id: str,
    pack_key: str,
    pack: dict,
    credits_added: float,
    credit_column: str,
    status: str,
    record_type: str = None,
    amount_usd: float = None,
):
    """Insert a payment record. Returns True if a new row was inserted, False if
    this is a duplicate (unique violation on provider_event_id) or insert failed.

    The partial UNIQUE index on provider_event_id makes this the HARD idempotency
    gate: even if the Redis pre-check is bypassed (Redis down) and two duplicate
    webhooks race, only one insert wins — the caller adds credits only on True.
    """
    sb = None
    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        sb.table("payments").insert({
            "user_id": user_id,
            "payment_provider": "dodo",
            "provider_session_id": session_id,
            # Store NULL (not "") when there's no event id, so the partial unique
            # index on provider_event_id never collides on blank strings.
            "provider_event_id": event_id or None,
            "type": record_type or ("plan" if pack.get("is_plan") else "bundle"),
            "pack": pack_key,
            "label": pack.get("label", pack_key),
            "amount_usd": amount_usd,
            "credits_added": credits_added,
            "credit_column": credit_column,
            "status": status,
        }).execute()
        logger.info(f"Payment record inserted: user={user_id} pack={pack_key} status={status}")
        return True
    except Exception as e:
        msg = str(e).lower()
        if "duplicate" in msg or "unique" in msg or "23505" in msg:
            # A row already exists for this payment_id / event_id. Normally a
            # duplicate → block (don't re-credit). ONE exception: if we're now
            # recording a SUCCESS and the existing row for this payment_id is a
            # prior 'failed' record (same payment retried/settled under the same
            # id), upgrade it to succeeded so the legitimate credit isn't lost.
            # We NEVER upgrade a 'succeeded' row → no double-credit window.
            if status == "succeeded" and sb is not None and _upgrade_failed_to_succeeded(
                sb, session_id, event_id, credits_added, credit_column
            ):
                logger.info(f"Upgraded prior failed payment {session_id} → succeeded; crediting")
                return True
            logger.warning(f"Duplicate payment event {event_id} blocked by unique index — not re-crediting")
            return False
        logger.error(f"Failed to insert payment record: {e}")
        return False


def _upgrade_failed_to_succeeded(sb, session_id, event_id, credits_added, credit_column) -> bool:
    """If the existing row for this payment_id is 'failed', flip it to
    'succeeded' and return True (so the caller credits). Returns False if the
    existing row is anything else (e.g. already 'succeeded' = real duplicate),
    keeping the no-double-credit guarantee intact.
    """
    try:
        existing = (
            sb.table("payments")
            .select("id,status")
            .eq("provider_session_id", session_id)
            .limit(1)
            .execute()
        )
        if not existing.data or existing.data[0]["status"] != "failed":
            return False  # no row, or already succeeded → do NOT credit
        # Conditional update on status='failed' makes the flip atomic: if two
        # success events race, only the FIRST update matches a 'failed' row and
        # returns it; the second matches 0 rows → returns False → no 2nd credit.
        upd = (
            sb.table("payments").update({
                "status": "succeeded",
                "credits_added": credits_added,
                "credit_column": credit_column,
                "provider_event_id": event_id or None,
            })
            .eq("id", existing.data[0]["id"])
            .eq("status", "failed")
            .execute()
        )
        return bool(upd.data)  # True only if THIS update actually flipped the row
    except Exception as e:
        logger.error(f"Failed to upgrade failed→succeeded for {session_id}: {e}")
        return False


# ── Subscription self-service ──────────────────────────────────────────

@router.post("/subscription/cancel", dependencies=[Depends(enforce_browser_origin)])
async def cancel_subscription(payload: dict = Depends(require_auth)):
    """Cancel the user's auto-renewing subscription at the END of the current
    period. Tier + remaining monthly credits stay usable until sub_renews_at;
    add-on credits are kept forever."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    profile = get_user_profile(user_id)
    sub_id = profile.get("dodo_subscription_id")
    if profile.get("subscription_tier", "free") == "free" or not sub_id:
        raise HTTPException(status_code=400, detail="No active subscription to cancel.")

    try:
        dodo.subscriptions.update(sub_id, cancel_at_next_billing_date=True)
    except Exception as e:
        logger.warning(f"cancel_at_next_billing_date failed for {sub_id}: {e}; trying status update")
        try:
            dodo.subscriptions.update(sub_id, status="cancelled")
        except Exception as e2:
            logger.error(f"Failed to cancel subscription {sub_id}: {e2}")
            raise HTTPException(status_code=502, detail="Could not cancel the subscription. Please try again or contact support.")

    from app.services.user_service import set_subscription_status
    set_subscription_status(user_id, "cancelled")
    return {
        "status": "cancelled",
        "message": "Auto-renew is off. Your plan stays active until the end of the current period.",
        "active_until": profile.get("sub_renews_at"),
    }


@router.get("/config")
async def get_payment_config():
    """Return payment provider info to the frontend.

    Dodo uses a hosted-redirect checkout, so there is no publishable key.

    `annual_available` gates the monthly/annual toggle on the Pricing page:
    the annual Dodo products are created by hand in the dashboard, so until
    those IDs are in the environment the toggle stays hidden rather than
    sending buyers to a checkout that 400s.
    """
    return {"provider": "dodo", "annual_available": annual_available()}


@router.get("/history")
async def get_payment_history(payload: dict = Depends(require_auth)):
    """Return authenticated user's payment history."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        result = sb.table("payments") \
            .select("id,type,pack,label,amount_usd,credits_added,credit_column,status,created_at") \
            .eq("user_id", user_id) \
            .order("created_at", desc=True) \
            .limit(50) \
            .execute()
        return {"payments": result.data or []}
    except Exception as e:
        logger.error(f"Failed to fetch payment history: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch payment history")


@router.get("/verify/{payment_id}")
async def verify_payment(payment_id: str, payload: dict = Depends(require_auth)):
    """
    Verify a Dodo payment by its payment_id.
    Called from the success page to confirm the payment went through.
    Dodo appends ?payment_id=...&status=... to the checkout return_url.
    """
    try:
        logger.info(f"Verifying payment: {payment_id}")
        payment = dodo.payments.retrieve(payment_id)
        logger.info(f"Payment status: {payment.status}")
        metadata = dict(payment.metadata or {})
        # Ownership check: a user may only verify their OWN payment. Without
        # this, any authenticated user could read another user's pack / paid
        # status by guessing/observing a payment id.
        if metadata.get("user_id") != payload.get("sub"):
            raise HTTPException(status_code=403, detail="Not your payment")
        if payment.status == "succeeded":
            return {
                "paid": True,
                "plan": metadata.get("plan") or metadata.get("pack"),
                "addon": metadata.get("addon") or metadata.get("bundle"),
            }
        # Not paid — surface Dodo's specific reason so the UI can tell the user
        # WHY (e.g. "Your card was declined." / "...insufficient funds.") rather
        # than a generic failure. error_message/error_code are set on declines.
        return {
            "paid": False,
            "status": payment.status,
            "error_message": getattr(payment, "error_message", None),
            "error_code": getattr(payment, "error_code", None),
        }
    except HTTPException:
        raise
    except Exception as e:
        # Log the FULL upstream error server-side (provider name, status, body) for
        # debugging, but never echo it to the client — the raw Dodo message leaks the
        # payment provider and internal error structure (info disclosure).
        logger.error(f"Verify error for payment {payment_id}: {e}")
        raise HTTPException(
            status_code=404,
            detail="Payment record not found or not accessible.",
        )
