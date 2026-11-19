"""Single source of truth for subscription-tier facts (2026-07-16 model).

A LEAF module: imports nothing from app.* except config, so anything —
access_control, user_service, transcription_service, api_key_service,
live_transcription_service — can import it without circular-import risk.
(That risk is why access_control used to carry a documented copy of
has_active_trial; both now delegate here.)

Tiers: free | starter | creator | pro. The tier value itself is STORED
subscription state on profiles (written by the Dodo webhooks); this module
only answers "what does tier X get?".
"""
from datetime import datetime, timezone
from typing import Optional

PAID_TIERS = ("starter", "creator", "pro")
PRIVATE_CHAT_MONTHLY_LIMITS={'starter':50,'basic':50,'creator':200,'pro':None}

# Everything a tier grants numerically, in one table. Per-service ACCESS
# lives next to the gates in access_control.SERVICE_POLICY; keep quantities
# here and booleans there.
TIER_MATRIX = {
    #            concurrent  priority  live_fraction  cards/day  api_rpm  api_rpd
    # free gets NO complimentary Studio AI cards (2026-07-20 operator decision).
    # An ACTIVE 7-day trial still gets a daily allowance — see
    # user_service.card_daily_allowance / settings.TRIAL_CARDS_PER_DAY.
    "free":    {"concurrent": 1, "priority": 1, "live_fraction": 0.5, "cards_per_day": 0,   "api_rpm": 5,  "api_rpd": 50},
    "starter": {"concurrent": 2, "priority": 3, "live_fraction": 0.6, "cards_per_day": 20,  "api_rpm": 5,  "api_rpd": 50},
    "creator": {"concurrent": 3, "priority": 6, "live_fraction": 0.8, "cards_per_day": 50,  "api_rpm": 10, "api_rpd": 100},
    "pro":     {"concurrent": 7, "priority": 9, "live_fraction": 1.0, "cards_per_day": 100, "api_rpm": 20, "api_rpd": 200},
    # Legacy tier value (pre-migration rows) — treated as starter.
    "basic":   {"concurrent": 2, "priority": 3, "live_fraction": 0.6, "cards_per_day": 20,  "api_rpm": 5,  "api_rpd": 50},
}

# Active trial rides at Starter priority but keeps the free concurrency cap.
TRIAL_PRIORITY = 3


def tier_row(tier: str) -> dict:
    """The TIER_MATRIX row for a tier, falling back to free for unknowns."""
    return TIER_MATRIX.get(tier, TIER_MATRIX["free"])


def parse_iso_dt(value) -> Optional[datetime]:
    """Parse a Supabase timestamp (str or datetime) to aware UTC datetime."""
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def has_active_trial(profile: dict) -> bool:
    """True if the user is on free tier with an unexpired 7-day trial.

    THE trial predicate — every gate and billing path must agree with it.
    Paid tiers are never "on trial" even with a stale trial_ends_at.
    """
    if profile.get("subscription_tier") != "free":
        return False
    trial_dt = parse_iso_dt(profile.get("trial_ends_at"))
    return bool(trial_dt and trial_dt > datetime.now(timezone.utc))
