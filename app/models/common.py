"""Common models shared across domains."""
from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Response model for errors."""
    detail: str = Field(..., description="Error message")
