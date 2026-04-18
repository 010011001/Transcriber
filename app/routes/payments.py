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


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(body: CheckoutRequest, payload: dict = Depends(require_auth)):
    """Mock checkout endpoint that deposits credits into the correct pool based on selected pack."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    profile = get_user_profile(user_id)

    if body.pack == "basic":
        credit_column = "basic_credits"
        added_credits = 100.0
        new_tier = "Basic Pack"
    elif body.pack == "pro":
        credit_column = "pro_credits"
        added_credits = 250.0
        new_tier = "Pro Pack"
    else:
        raise HTTPException(status_code=400, detail="Invalid pack requested.")

    current_pool = profile.get(credit_column, 0.0)
    new_pool = current_pool + added_credits

    # Update the specific credit pool and tier
    updated = update_user_profile(user_id, {
        credit_column: new_pool,
        "subscription_tier": new_tier
    })

    return CheckoutResponse(
        status="success",
        added_credits=added_credits,
        credit_type=credit_column,
        subscription_tier=updated.get("subscription_tier", new_tier)
    )
