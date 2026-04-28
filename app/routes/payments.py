"""Mock payments router to top up credits."""
import time
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.middleware.auth import require_auth
from app.services.supabase_client import get_supabase_client
from app.services.user_service import get_user_profile, update_user_profile

router = APIRouter(tags=["payments"])

class CheckoutRequest(BaseModel):
    pack: str  # "basic" or "pro"


class CheckoutResponse(BaseModel):
    status: str
    added_credits: float
    credit_type: str
    subscription_tier: str


PACKS = {
    "basic": {
        "credit_column": "basic_credits",
        "added_credits": 100.0,
        "tier": "basic",
    },
    "pro": {
        "credit_column": "pro_credits",
        "added_credits": 500.0,
        "tier": "pro",
    },
}


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(body: CheckoutRequest, payload: dict = Depends(require_auth)):
    """Mock checkout endpoint that deposits credits into the correct pool based on selected pack."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    pack = PACKS.get(body.pack)
    if not pack:
        raise HTTPException(status_code=400, detail="Invalid pack. Choose 'basic' or 'pro'.")

    profile = get_user_profile(user_id)
    current_pool = float(profile.get(pack["credit_column"], 0.0))

    update_data = {
        pack["credit_column"]: current_pool + pack["added_credits"],
        "subscription_tier": pack["tier"],
        "trial_ends_at": None,  # Clear trial on any purchase
    }

    updated = update_user_profile(user_id, update_data)

    return CheckoutResponse(
        status="success",
        added_credits=pack["added_credits"],
        credit_type=pack["credit_column"],
        subscription_tier=updated.get("subscription_tier", pack["tier"])
    )
