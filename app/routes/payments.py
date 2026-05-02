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

    # Check user is basic or pro
    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")

    # Check subscription is active
    subscription_ends_at = profile.get("subscription_ends_at")
    if tier not in ("basic", "pro") or not _is_subscription_active(subscription_ends_at):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "bundle_access_denied",
                "message": "Credit bundles are available for active Basic and Pro subscribers only."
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
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid payload")
    except stripe.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        await _handle_successful_payment(session)

    return {"status": "ok"}


async def _handle_successful_payment(session: dict):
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
                "subscription_ends_at": (
                    now_utc + timedelta(days=30)
                ).isoformat(),
                "trial_ends_at": None,
            }

            logger.info(
                f"Plan purchase: user={user_id} pack={pack_key} "
                f"credits=+{pack['added_credits']}"
            )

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

        if update_data:
            update_user_profile(user_id, update_data)
            logger.info(f"Updated profile for user {user_id}: {update_data}")

    except Exception as e:
        logger.error(f"Failed to process payment for user {user_id}: {e}")


def _is_subscription_active(subscription_ends_at) -> bool:
    """Check if subscription is still active."""
    if not subscription_ends_at:
        return True  # No expiry set — legacy account, allow
    try:
        ends_dt = datetime.fromisoformat(
            str(subscription_ends_at).replace("Z", "+00:00")
        )
        return datetime.now(timezone.utc) < ends_dt
    except Exception:
        return True


@router.get("/config")
async def get_stripe_config():
    """Return Stripe publishable key to frontend."""
    return {
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY
    }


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
        if session.payment_status == "paid":
            metadata = session.metadata.to_dict() if session.metadata else {}
            return {
                "paid": True,
                "pack": metadata.get("pack"),
                "bundle": metadata.get("bundle"),
            }
        return {"paid": False}
    except stripe.StripeError as e:
        logger.error(f"Stripe verify error: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Verify error: {e}")
        raise HTTPException(status_code=500, detail=str(e))