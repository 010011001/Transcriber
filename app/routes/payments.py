"""Stripe payment integration for SoundInked."""
import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from typing import Optional
import stripe

from app.config import settings
from app.middleware.auth import require_auth
from app.services.user_service import get_user_profile, update_user_profile

logger = logging.getLogger(__name__)
router = APIRouter(tags=["payments"])

# Initialize Stripe
stripe.api_key = settings.STRIPE_SECRET_KEY

# ── Price IDs ────────────────────────────────────────────────────────
PRICE_IDS = {
    "basic":    "price_1TSZBhQX44KEWFwSVKIjwpFj",
    "pro":      "price_1TSZHsQX44KEWFwSPKjji8nv",
    "starter":  "price_1TSZMXQX44KEWFwSb8VXk4GY",
    "standard": "price_1TSZONQX44KEWFwSwVDolIaw",
    "plus":     "price_1TSZR3QX44KEWFwSi4Ife5nZ",
    "bulk":     "price_1TSZRpQX44KEWFwSRbuHbyyn",
}

# ── Pack definitions ─────────────────────────────────────────────────
PACKS = {
    "basic": {
        "credit_column": "basic_credits",
        "added_credits": 100.0,
        "tier": "basic",
        "is_plan": True,
        "label": "Basic Plan",
        "price": "$9.99",
    },
    "pro": {
        "credit_column": "pro_credits",
        "added_credits": 300.0,
        "tier": "pro",
        "is_plan": True,
        "label": "Pro Plan",
        "price": "$24.99",
    },
    "starter": {
        "credit_column": None,  # determined by user tier
        "added_credits": 25.0,
        "tier": None,           # no tier change
        "is_plan": False,
        "label": "Starter Bundle",
        "price": "$3",
    },
    "standard": {
        "credit_column": None,
        "added_credits": 60.0,
        "tier": None,
        "is_plan": False,
        "label": "Standard Bundle",
        "price": "$6",
    },
    "plus": {
        "credit_column": None,
        "added_credits": 100.0,
        "tier": None,
        "is_plan": False,
        "label": "Plus Bundle",
        "price": "$10",
    },
    "bulk": {
        "credit_column": None,
        "added_credits": 500.0,
        "tier": None,
        "is_plan": False,
        "label": "Bulk Bundle",
        "price": "$40",
    },
}


PACK_AMOUNTS = {
    "basic": 9.99,
    "pro": 24.99,
    "starter": 3.00,
    "standard": 6.00,
    "plus": 10.00,
    "bulk": 40.00,
}


class CheckoutRequest(BaseModel):
    pack: str


class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str


class BundleCheckoutRequest(BaseModel):
    bundle: str  # "starter" | "standard" | "plus" | "bulk"


@router.post("/checkout/session", response_model=CheckoutSessionResponse)
async def create_checkout_session(
    body: CheckoutRequest,
    payload: dict = Depends(require_auth)
):
    """
    Create a Stripe Checkout session for plan purchase.
    Returns checkout_url — frontend redirects user there.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    pack_key = body.pack.lower()
    pack = PACKS.get(pack_key)
    if not pack or not pack["is_plan"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid plan. Choose 'basic' or 'pro'."
        )

    price_id = PRICE_IDS.get(pack_key)
    if not price_id:
        raise HTTPException(status_code=400, detail="Price not configured")

    profile = get_user_profile(user_id)
    user_email = profile.get("email", "")

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{
                "price": price_id,
                "quantity": 1,
            }],
            mode="payment",
            success_url=f"{settings.FRONTEND_URL}/payment/success?session_id={{CHECKOUT_SESSION_ID}}&pack={pack_key}",
            cancel_url=f"{settings.FRONTEND_URL}/pricing?cancelled=true",
            customer_email=user_email,
            metadata={
                "user_id": user_id,
                "pack": pack_key,
            },
            expires_at=int(
                (datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()
            ),
        )

        logger.info(
            f"Created checkout session {session.id} "
            f"for user {user_id} pack={pack_key}"
        )

        return CheckoutSessionResponse(
            checkout_url=session.url,
            session_id=session.id,
        )

    except stripe.StripeError as e:
        logger.error(f"Stripe error creating session: {e}")
        raise HTTPException(status_code=500, detail=f"Payment error: {str(e)}")


@router.post("/checkout/bundle", response_model=CheckoutSessionResponse)
async def create_bundle_checkout(
    body: BundleCheckoutRequest,
    payload: dict = Depends(require_auth)
):
    """
    Create Stripe Checkout session for credit bundle purchase.
    Only available to Basic and Pro subscribers.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Bundles require a paid tier. This product is credit-based — tier is derived
    # from credit balances by get_user_profile (self-healing) — and Stripe runs in
    # one-time `payment` mode, so there is no subscription period to expire.
    # (We previously also gated on subscription_ends_at, but that field is never
    # maintained; a stale past value wrongly 403'd legitimate Basic/Pro members.)
    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")
    if tier not in ("basic", "pro"):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "bundle_access_denied",
                "message": "Credit bundles are available for Basic and Pro members only."
            }
        )

    bundle_key = body.bundle.lower()
    bundle = PACKS.get(bundle_key)
    if not bundle or bundle["is_plan"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid bundle. Choose: starter, standard, plus, bulk."
        )

    price_id = PRICE_IDS.get(bundle_key)
    if not price_id:
        raise HTTPException(status_code=400, detail="Bundle price not configured")

    user_email = profile.get("email", "")

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{
                "price": price_id,
                "quantity": 1,
            }],
            mode="payment",
            success_url=f"{settings.FRONTEND_URL}/payment/success?session_id={{CHECKOUT_SESSION_ID}}&bundle={bundle_key}",
            cancel_url=f"{settings.FRONTEND_URL}/pricing?cancelled=true",
            customer_email=user_email,
            metadata={
                "user_id": user_id,
                "bundle": bundle_key,
                "user_tier": tier,
            },
            expires_at=int(
                (datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()
            ),
        )

        return CheckoutSessionResponse(
            checkout_url=session.url,
            session_id=session.id,
        )

    except stripe.StripeError as e:
        logger.error(f"Stripe bundle error: {e}")
        raise HTTPException(status_code=500, detail=f"Payment error: {str(e)}")


@router.post("/webhook")
async def stripe_webhook(request: Request):
    """
    Stripe webhook — handles payment completion.
    Updates user credits and tier after successful payment.
    """
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    try:
        event = stripe.Webhook.construct_event(
            payload,
            sig_header,
            settings.STRIPE_WEBHOOK_SECRET
        )
    except ValueError as e:
        logger.error(f"Webhook ValueError: {e}")
        raise HTTPException(status_code=400, detail="Invalid payload")
    except stripe.SignatureVerificationError as e:
        logger.error(f"Webhook SignatureVerificationError: {e}")
        raise HTTPException(status_code=400, detail="Invalid signature")

    # NOTE: stripe.Event (StripeObject, stripe-python 15.x) does NOT support
    # dict-style .get() — `event.get("id")` raises KeyError/AttributeError and
    # 500s the whole webhook. Use subscript access (works, like event["type"]).
    event_id = event["id"] if "id" in event else ""

    # Idempotency guard — Stripe can deliver the same event multiple times.
    # Without this, a retried "completed" event would credit the user again.
    if _already_processed(event_id):
        logger.info(f"Webhook event {event_id} already processed — skipping (idempotent)")
        return {"status": "ok", "idempotent": True}

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        await _handle_successful_payment(session, event_id)

    elif event["type"] in ("checkout.session.async_payment_failed", "checkout.session.expired"):
        session = event["data"]["object"]
        await _handle_failed_payment(session, event["type"], event_id)

    return {"status": "ok"}


def _already_processed(event_id: str) -> bool:
    """Return True if this Stripe event was already handled (idempotency).

    Primary mechanism: an atomic Redis SET-if-not-exists keyed on the Stripe
    event id. If the key already existed, this is a duplicate delivery.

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
        # Keep for 7 days, well beyond Stripe's retry window (~3 days).
        first_time = r.set(f"stripe_event:{event_id}", "1", nx=True, ex=604800)
        if first_time:
            return False  # we are the first to see it
        return True  # key already existed -> duplicate
    except Exception as e:
        logger.warning(f"Redis idempotency check failed ({e}); falling back to DB check")

    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        existing = sb.table("payments").select("id").eq(
            "stripe_event_id", event_id
        ).limit(1).execute()
        return bool(existing.data)
    except Exception as e:
        logger.error(f"DB idempotency check failed ({e}); processing event to avoid dropping payment")
        return False


async def _handle_failed_payment(session: dict, event_type: str, event_id: str = ""):
    """Record failed or expired payment — no credit changes."""
    session_dict = session.to_dict() if hasattr(session, "to_dict") else dict(session)
    metadata = session_dict.get("metadata", {})
    user_id = metadata.get("user_id")
    pack_key = metadata.get("pack") or metadata.get("bundle")

    if not user_id or not pack_key:
        logger.warning(f"Failed payment missing metadata: {event_type}")
        return

    pack = PACKS.get(pack_key)
    if not pack:
        logger.error(f"Unknown pack in failed payment: {pack_key}")
        return

    status = "expired" if event_type == "checkout.session.expired" else "failed"
    credit_column = pack.get("credit_column") or "basic_credits"

    _insert_payment_record(
        user_id=user_id,
        session_id=session_dict.get("id", ""),
        event_id=event_id,
        pack_key=pack_key,
        pack=pack,
        credits_added=0,
        credit_column=credit_column,
        status=status,
    )
    logger.info(f"Recorded {status} payment: user={user_id} pack={pack_key}")


async def _handle_successful_payment(session: dict, event_id: str = ""):
    """Process successful payment — update user credits and tier."""
    session_dict = session.to_dict() if hasattr(session, "to_dict") else dict(session)
    metadata = session_dict.get("metadata", {})
    user_id = metadata.get("user_id")
    pack_key = metadata.get("pack")
    bundle_key = metadata.get("bundle")
    user_tier = metadata.get("user_tier")

    if not user_id:
        logger.error("Webhook missing user_id in metadata")
        return

    try:
        profile = get_user_profile(user_id)
        update_data = {}
        now_utc = datetime.now(timezone.utc)

        # ── Plan purchase ─────────────────────────────────────────────
        if pack_key:
            pack = PACKS.get(pack_key)
            if not pack:
                logger.error(f"Unknown pack: {pack_key}")
                return

            credit_column = pack["credit_column"]
            current_credits = float(profile.get(credit_column, 0.0))

            update_data = {
                credit_column: current_credits + pack["added_credits"],
                "subscription_tier": pack["tier"],
            }

            logger.info(
                f"Plan purchase: user={user_id} pack={pack_key} "
                f"credits=+{pack['added_credits']}"
            )
            # Insert FIRST — this is the idempotency gate. If it returns False the
            # event is a duplicate (or insert failed); skip crediting entirely.
            if not _insert_payment_record(
                user_id=user_id,
                session_id=session_dict.get("id", ""),
                event_id=event_id,
                pack_key=pack_key,
                pack=pack,
                credits_added=pack["added_credits"],
                credit_column=credit_column,
                status="succeeded",
            ):
                return

        # ── Bundle purchase ───────────────────────────────────────────
        elif bundle_key:
            bundle = PACKS.get(bundle_key)
            if not bundle:
                logger.error(f"Unknown bundle: {bundle_key}")
                return

            # Add credits to the correct pool based on user tier
            tier = user_tier or profile.get("subscription_tier", "free")
            if tier == "pro":
                credit_column = "pro_credits"
            else:
                credit_column = "basic_credits"

            current_credits = float(profile.get(credit_column, 0.0))
            update_data = {
                credit_column: current_credits + bundle["added_credits"],
            }

            logger.info(
                f"Bundle purchase: user={user_id} bundle={bundle_key} "
                f"credits=+{bundle['added_credits']} column={credit_column}"
            )
            # Insert FIRST — idempotency gate (see plan branch above).
            if not _insert_payment_record(
                user_id=user_id,
                session_id=session_dict.get("id", ""),
                event_id=event_id,
                pack_key=bundle_key,
                pack=bundle,
                credits_added=bundle["added_credits"],
                credit_column=credit_column,
                status="succeeded",
            ):
                return

        if update_data:
            update_user_profile(user_id, update_data)
            logger.info(f"Updated profile for user {user_id}: {update_data}")

            # Ledger: record the credit grant from this purchase.
            try:
                from app.services.credit_ledger_service import record_transaction
                if pack_key and PACKS.get(pack_key):
                    added, tag = PACKS[pack_key]["added_credits"], pack_key
                elif bundle_key and PACKS.get(bundle_key):
                    added, tag = PACKS[bundle_key]["added_credits"], bundle_key
                else:
                    added, tag = 0, None
                if added:
                    record_transaction(user_id, float(added), "purchase", metadata={"pack": tag})
            except Exception:
                pass

    except Exception as e:
        logger.error(f"Failed to process payment for user {user_id}: {e}")


def _insert_payment_record(
    user_id: str,
    session_id: str,
    event_id: str,
    pack_key: str,
    pack: dict,
    credits_added: float,
    credit_column: str,
    status: str,
):
    """Insert a payment record. Returns True if a new row was inserted, False if
    this is a duplicate (unique violation on stripe_event_id) or insert failed.

    The partial UNIQUE index on stripe_event_id makes this the HARD idempotency
    gate: even if the Redis pre-check is bypassed (Redis down) and two duplicate
    webhooks race, only one insert wins — the caller adds credits only on True.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        sb.table("payments").insert({
            "user_id": user_id,
            "stripe_session_id": session_id,
            # Store NULL (not "") when there's no event id, so the partial unique
            # index on stripe_event_id never collides on blank strings.
            "stripe_event_id": event_id or None,
            "type": "plan" if pack.get("is_plan") else "bundle",
            "pack": pack_key,
            "label": pack.get("label", pack_key),
            "amount_usd": PACK_AMOUNTS.get(pack_key),
            "credits_added": credits_added,
            "credit_column": credit_column,
            "status": status,
        }).execute()
        logger.info(f"Payment record inserted: user={user_id} pack={pack_key} status={status}")
        return True
    except Exception as e:
        msg = str(e).lower()
        if "duplicate" in msg or "unique" in msg or "23505" in msg:
            logger.warning(f"Duplicate payment event {event_id} blocked by unique index — not re-crediting")
            return False
        logger.error(f"Failed to insert payment record: {e}")
        return False


@router.get("/config")
async def get_stripe_config():
    """Return Stripe publishable key to frontend."""
    return {
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY
    }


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


@router.get("/verify/{session_id}")
async def verify_payment(session_id: str, payload: dict = Depends(require_auth)):
    """
    Verify a completed Stripe session.
    Called from success page to confirm payment went through.
    """
    try:
        logger.info(f"Verifying session: {session_id}")
        session = stripe.checkout.Session.retrieve(session_id)
        logger.info(f"Session status: {session.payment_status}")
        metadata = session.metadata.to_dict() if session.metadata else {}
        # Ownership check: a user may only verify their OWN checkout session.
        # Without this, any authenticated user could read another user's pack /
        # paid status by guessing/observing a session id.
        if metadata.get("user_id") != payload.get("sub"):
            raise HTTPException(status_code=403, detail="Not your session")
        if session.payment_status == "paid":
            return {
                "paid": True,
                "pack": metadata.get("pack"),
                "bundle": metadata.get("bundle"),
            }
        return {"paid": False}
    except HTTPException:
        raise
    except stripe.StripeError as e:
        logger.error(f"Stripe verify error: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Verify error: {e}")
        raise HTTPException(status_code=500, detail=str(e))