"""User and profile-related Pydantic models."""
from pydantic import BaseModel, Field


class CreditBalance(BaseModel):
    """Real-time credit balance response (2026-07-16 pool model)."""
    free_credits: float = Field(..., description="Daily free credits (file/URL only)")
    sub_credits: float = Field(0.0, description="Monthly subscription credits (reset on renewal)")
    addon_credits: float = Field(0.0, description="Add-on pack credits (never expire)")
    trial_credits: float = Field(0.0, description="7-day trial welcome-pass credits")
    total_credits: float = Field(..., description="Sum of all available credits")
