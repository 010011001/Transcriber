"""User and profile-related Pydantic models."""
from pydantic import BaseModel, Field


class CreditBalance(BaseModel):
    """Real-time credit balance response."""
    free_credits: float = Field(..., description="Available free daily credits")
    basic_credits: float = Field(..., description="Available purchased basic credits")
    pro_credits: float = Field(..., description="Available purchased pro credits")
    total_credits: float = Field(..., description="Sum of all available credits")
