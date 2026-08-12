"""User and profile-related Pydantic models."""
from pydantic import BaseModel, Field


class ProfileResponse(BaseModel):
    """The user profile as returned by /auth/me AND /profile/me.

    ONE model for both routes (they used to carry drifting copies — the
    2026-07-16 pool fields had to be patched twice). All fields optional:
    each route fills what it knows (e.g. `provider` comes from the JWT and
    only /auth/me sets it).
    """
    id: str
    email: str | None = None
    full_name: str | None = None
    avatar_url: str | None = None
    birthdate: str | None = None
    # The business's own timezone, and where it came from (user > calcom >
    # browser > default). Surfaced so the owner can see WHY it says what it
    # says — "detected from your Cal.com schedule" is actionable in a way that
    # a bare dropdown is not.
    timezone: str | None = None
    timezone_source: str | None = None
    subscription_tier: str | None = None
    free_credits: float | None = None
    # 2026-07-16 pool model: monthly subscription + never-expiring add-ons +
    # 7-day trial welcome pass. (basic/pro pools retired.)
    sub_credits: float | None = None
    addon_credits: float | None = None
    trial_credits: float | None = None
    sub_status: str | None = None       # none|active|cancelled|past_due|grandfathered|expired
    sub_renews_at: str | None = None    # current period end (subscription credits reset then)
    coach_previews_used: int | None = None   # Starter: assistant previews used this ISO week
    last_reset_date: str | None = None
    trial_ends_at: str | None = None  # only the free trial has an expiry
    ai_cards_used_today: int | None = None
    ai_cards_reset_date: str | None = None
    terms_accepted_at: str | None = None
    terms_accepted: bool | None = None
    profile_completed: bool | None = None
    provider: str | None = None  # PRIMARY provider ("email" | "google") — JWT app_metadata
    # ALL linked auth providers (e.g. ["email","google"]) from the JWT app_metadata.
    # "Google linked" is providers-contains-google, NOT provider==google — a user can
    # sign up with email and later link Google (primary stays "email").
    providers: list[str] | None = None
    created_at: str | None = None  # account creation timestamp (drives "Member since")
    # {service_name: bool} for every gated service — populated by /auth/me
    # and /profile/me so the frontend can render upgrade prompts without
    # making one request per service. See app.services.access_control.
    access_summary: dict | None = None


class CreditBalance(BaseModel):
    """Real-time credit balance response (2026-07-16 pool model)."""
    free_credits: float = Field(..., description="Daily free credits (file/URL only)")
    sub_credits: float = Field(0.0, description="Monthly subscription credits (reset on renewal)")
    addon_credits: float = Field(0.0, description="Add-on pack credits (never expire)")
    trial_credits: float = Field(0.0, description="7-day trial welcome-pass credits")
    total_credits: float = Field(..., description="Sum of all available credits")
