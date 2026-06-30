"""Dodo Payments integration for SoundInked.

One-time Checkout for credit packs/plans (Dodo `checkout_sessions`, no
subscriptions). Replaces the prior Stripe integration. The `payments` table
uses provider-neutral columns: `payment_provider` ('dodo'),
`provider_session_id` (Dodo payment_id), `provider_event_id` (webhook-id).
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from dodopayments import DodoPayments

from app.config import settings
from app.middleware.auth import require_auth, enforce_browser_origin
from app.services.user_service import get_user_profile, update_user_profile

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

# ── Product IDs (per-environment; created in the Dodo dashboard) ──────
PRODUCT_IDS = {
    "basic":    settings.DODO_PRODUCT_BASIC,
    "pro":      settings.DODO_PRODUCT_PRO,
    "starter":  settings.DODO_PRODUCT_STARTER,
    "standard": settings.DODO_PRODUCT_STANDARD,
    "plus":     settings.DODO_PRODUCT_PLUS,
    "bulk":     settings.DODO_PRODUCT_BULK,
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
        "price": "$29.99",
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
        "price": "$45",
    },
}


PACK_AMOUNTS = {
    "basic": 9.99,
    "pro": 29.99,
    "starter": 3.00,
    "standard": 6.00,
    "plus": 10.00,
    "bulk": 45.00,
}


class CheckoutRequest(BaseModel):
    pack: str


class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str


class BundleCheckoutRequest(BaseModel):
    bundle: str  # "starter" | "standard" | "plus" | "bulk"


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
    Create a Dodo Checkout session for plan purchase.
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

    product_id = PRODUCT_IDS.get(pack_key)
    if not product_id:
        raise HTTPException(status_code=400, detail="Product not configured")

    profile = get_user_profile(user_id)
    user_email = profile.get("email", "")

    try:
        session = dodo.checkout_sessions.create(
            product_cart=[{"product_id": product_id, "quantity": 1}],
            customer={"email": user_email} if user_email else None,
            metadata={
                "user_id": user_id,
                "pack": pack_key,
            },
            return_url=f"{settings.FRONTEND_URL}/payment/success?pack={pack_key}",
        )

        logger.info(
            f"Created checkout session {session.session_id} "
            f"for user {user_id} pack={pack_key}"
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
    Create a Dodo Checkout session for credit bundle purchase.
    Only available to Basic and Pro subscribers.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Bundles are paid-only by operator decision (trial users CANNOT buy bundles
    # even though they're otherwise premium). The policy is centralized in
    # app.services.access_control.SERVICE_POLICY[Service.CREDIT_BUNDLES] —
    # never inline this check again.
    from app.services.access_control import can_access, Service

    profile = get_user_profile(user_id)
    if not can_access(profile, Service.CREDIT_BUNDLES):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "bundle_access_denied",
                "message": "Credit bundles are available for Basic and Pro members only.",
                "service": Service.CREDIT_BUNDLES.value,
                "upgrade_url": "/pricing",
            }
        )
    tier = profile.get("subscription_tier", "free")

    bundle_key = body.bundle.lower()
    bundle = PACKS.get(bundle_key)
    if not bundle or bundle["is_plan"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid bundle. Choose: starter, standard, plus, bulk."
        )

    product_id = PRODUCT_IDS.get(bundle_key)
    if not product_id:
        raise HTTPException(status_code=400, detail="Bundle product not configured")

    user_email = profile.get("email", "")

    try:
        session = dodo.checkout_sessions.create(
            product_cart=[{"product_id": product_id, "quantity": 1}],
            customer={"email": user_email} if user_email else None,
            metadata={
                "user_id": user_id,
                "bundle": bundle_key,
                "user_tier": tier,
            },
            return_url=f"{settings.FRONTEND_URL}/payment/success?bundle={bundle_key}",
        )

        return CheckoutSessionResponse(
            checkout_url=session.checkout_url,
            session_id=session.session_id,
        )

    except Exception as e:
        logger.error(f"Dodo bundle error: {e}")
        raise HTTPException(status_code=500, detail=f"Payment error: {str(e)}")


@router.post("/webhook")
async def dodo_webhook(request: Request):
    """
    Dodo Payments webhook — handles payment completion.
    Updates user credits and tier after a successful payment.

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

    if event.type == "payment.succeeded":
        await _handle_successful_payment(event.data, event_id)

    elif event.type == "payment.failed":
        await _handle_failed_payment(event.data, event.type, event_id)

    return {"status": "ok"}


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


def _payment_metadata(payment) -> dict:
    """Extract the metadata dict from a Dodo Payment object (or dict)."""
    md = getattr(payment, "metadata", None)
    if md is None and isinstance(payment, dict):
        md = payment.get("metadata")
    return md or {}


def _payment_id(payment) -> str:
    """Extract the payment_id from a Dodo Payment object (or dict)."""
    pid = getattr(payment, "payment_id", None)
    if pid is None and isinstance(payment, dict):
        pid = payment.get("payment_id")
    return pid or ""


async def _handle_failed_payment(payment, event_type: str, event_id: str = ""):
    """Record a failed payment — no credit changes."""
    metadata = _payment_metadata(payment)
    user_id = metadata.get("user_id")
    pack_key = metadata.get("pack") or metadata.get("bundle")

    if not user_id or not pack_key:
        logger.warning(f"Failed payment missing metadata: {event_type}")
        return

    pack = PACKS.get(pack_key)
    if not pack:
        logger.error(f"Unknown pack in failed payment: {pack_key}")
        return

    credit_column = pack.get("credit_column") or "basic_credits"

    _insert_payment_record(
        user_id=user_id,
        session_id=_payment_id(payment),
        event_id=event_id,
        pack_key=pack_key,
        pack=pack,
        credits_added=0,
        credit_column=credit_column,
        status="failed",
    )
    logger.info(f"Recorded failed payment: user={user_id} pack={pack_key}")


async def _handle_successful_payment(payment, event_id: str = ""):
    """Process successful payment — update user credits and tier."""
    metadata = _payment_metadata(payment)
    session_id = _payment_id(payment)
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
                session_id=session_id,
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
                session_id=session_id,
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
    this is a duplicate (unique violation on provider_event_id) or insert failed.

    The partial UNIQUE index on provider_event_id makes this the HARD idempotency
    gate: even if the Redis pre-check is bypassed (Redis down) and two duplicate
    webhooks race, only one insert wins — the caller adds credits only on True.
    """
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
            # A row already exists for this payment_id / event_id. Normally a
            # duplicate → block (don't re-credit). ONE exception: if we're now
            # recording a SUCCESS and the existing row for this payment_id is a
            # prior 'failed' record (same payment retried/settled under the same
            # id), upgrade it to succeeded so the legitimate credit isn't lost.
            # We NEVER upgrade a 'succeeded' row → no double-credit window.
            if status == "succeeded" and _upgrade_failed_to_succeeded(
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


@router.get("/config")
async def get_payment_config():
    """Return payment provider info to the frontend.

    Dodo uses a hosted-redirect checkout, so there is no publishable key.
    """
    return {"provider": "dodo"}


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
                "pack": metadata.get("pack"),
                "bundle": metadata.get("bundle"),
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