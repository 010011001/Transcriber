"""Tier-based access control for SoundInked services.

Single source of truth for which subscription tiers (and free-with-trial
users) may access each gated feature. Tier is the derived value already
returned by user_service.get_user_profile(): pro | basic | free, where
free + active trial counts as premium for the duration of trial_ends_at.

Why a registry:
    Adding a new gated service (Live Coach CV parser, bulk export, webhook
    config, etc.) becomes a 3-line change:
        1. Add a Service enum value below
        2. Add a policy row in SERVICE_POLICY
        3. Add `Depends(require_service(Service.YOUR_SERVICE))` to the route

No more duplicated `_has_tools_access` shims. No more inline
`tier not in ("basic","pro")` checks that disagree with the canonical
helper. One file, grep-able, testable.

Tier model (unchanged from prior behavior — credit-based, NOT subscription):
    pro   : user has pro_credits > 0  (bought Pro pack)
    basic : user has basic_credits > 0 (bought Basic pack), no pro
    free  : no paid credits
        - If trial_ends_at > now → trial is active → some services unlocked
        - Else → fully locked

Note on `payment.succeeded` webhook being the only credit-grant path:
    Tier is derived from credit balances on every get_user_profile(), so
    we don't store tier transitions explicitly. This module reads the
    already-recomputed tier and does not touch credits.
"""
from enum import Enum
from typing import Iterable, Optional

from fastapi import Depends, HTTPException

from app.middleware.auth import require_auth
from app.services.user_service import get_user_profile


class Service(str, Enum):
    """Catalog of gated services. Add a value here whenever you add a new
    gated feature so the registry stays the single source of truth.
    """
    STUDIO_AI_CARDS = "studio_ai_cards"        # /generate/card/* + custom + versions
    LIVE_TRANSCRIPTION = "live_transcription"  # /ws/live + /api/live/preflight (admission)
    API_ACCESS = "api_access"                  # /api/v1/* + API key generation
    CREDIT_BUNDLES = "credit_bundles"          # /api/payments/checkout/bundle
    LIVE_COACH = "live_coach"                  # /api/assistant/* (Pro tier per Pricing)


# ── Core predicate ────────────────────────────────────────────────────────

def _trial_is_active(profile: dict) -> bool:
    """True if the user is on free tier with an unexpired trial.

    Duplicated from user_service.has_active_trial to avoid a circular
    import. The check is intentionally identical (same fields, same
    parse). If you change one, change the other.
    """
    if profile.get("subscription_tier") != "free":
        return False
    trial_ends_at = profile.get("trial_ends_at")
    if not trial_ends_at:
        return False
    from datetime import datetime, timezone
    try:
        trial_dt = datetime.fromisoformat(str(trial_ends_at).replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < trial_dt
    except Exception:
        return False


def _has_access(profile: dict, allowed_tiers: Iterable[str], allow_trial: bool) -> bool:
    """Single access predicate used by every gate.

    Semantics:
        1. If the user's tier is in allowed_tiers  → ALLOW
        2. Else if allow_trial AND user has an active trial → ALLOW
        3. Else → DENY

    `allowed_tiers` should include "basic" and/or "pro" — these are the
    only tier values that grant paid access. ("free" is implicit via
    allow_trial.)
    """
    tier = profile.get("subscription_tier", "free")
    if tier in tuple(allowed_tiers):
        return True
    if allow_trial and _trial_is_active(profile):
        return True
    return False


# ── Policy table ──────────────────────────────────────────────────────────
# Add a row here when adding a new gated service.

SERVICE_POLICY: dict = {
    Service.STUDIO_AI_CARDS: {
        "allowed_tiers": ("basic", "pro"),
        "allow_trial": True,  # 7-day trial users get Studio AI cards (matches existing require_paid_tier)
        "upgrade_url": "/pricing",
        "message": "Studio AI cards are available on Basic, Pro, or during your free trial. Upgrade to unlock.",
        "error_code": "free_tier_locked",
    },
    Service.LIVE_TRANSCRIPTION: {
        "allowed_tiers": ("basic", "pro"),
        "allow_trial": True,  # matches live_transcription_service can_use_live
        "upgrade_url": "/pricing",
        "message": "Live Transcription is available on Basic, Pro, or during your free trial. Upgrade to unlock.",
        "error_code": "live_locked",
    },
    Service.API_ACCESS: {
        "allowed_tiers": ("basic", "pro"),
        "allow_trial": True,  # matches require_api_key's existing behavior
        "upgrade_url": "/pricing",
        "message": "API access requires Basic, Pro, or an active free trial. Upgrade to unlock.",
        "error_code": "api_access_denied",
    },
    Service.CREDIT_BUNDLES: {
        # Bundles are intentionally paid-only (operator decision 2026-06-30).
        # Trial users CANNOT buy bundles even though they're otherwise premium.
        "allowed_tiers": ("basic", "pro"),
        "allow_trial": False,
        "upgrade_url": "/pricing",
        "message": "Credit bundles are available for Basic and Pro members only. Upgrade to unlock.",
        "error_code": "bundle_access_denied",
    },
    Service.LIVE_COACH: {
        # Pro-only per Pricing.tsx (AI assistance — Interview, Sales, Discovery,
        # Voice AI). Trial INCLUDED as of 2026-07-04 (operator decision: the
        # 7-day trial unlocks everything) — supersedes the 2026-06-30 exclusion.
        "allowed_tiers": ("pro",),
        "allow_trial": True,
        "upgrade_url": "/pricing",
        "message": "Live Coach is available on the Pro plan or during your free trial. Upgrade to unlock.",
        "error_code": "coach_locked",
    },
}


# ── FastAPI dependency factory ────────────────────────────────────────────

def require_service(service: Service):
    """Build a FastAPI dependency that gates a route on a service policy.

    Usage:
        from app.services.access_control import require_service, Service

        @router.get("/some-route")
        def some_route(user=Depends(require_service(Service.STUDIO_AI_CARDS))):
            ...
    """
    policy = SERVICE_POLICY[service]

    def _dep(user: dict = Depends(require_auth)) -> dict:
        profile = get_user_profile(user["sub"])
        if not _has_access(profile, policy["allowed_tiers"], policy["allow_trial"]):
            raise HTTPException(
                status_code=403,
                detail={
                    "error": policy["error_code"],
                    "message": policy["message"],
                    "service": service.value,
                    "upgrade_url": policy["upgrade_url"],
                },
            )
        return user

    # Preserve the service name in stack traces / dep tree introspection
    _dep.__name__ = f"require_{service.value}"
    return _dep


# ── Helpers for non-route contexts (preflight, async admission, UI) ──────

def can_access(profile: dict, service: Service) -> bool:
    """Boolean check; same policy as the route dependency."""
    policy = SERVICE_POLICY[service]
    return _has_access(profile, policy["allowed_tiers"], policy["allow_trial"])


def user_access_summary(profile: dict) -> dict:
    """Returns {service_name: bool} for every gated service.

    Designed for /auth/me to expose to the frontend so the UI can render
    upgrade prompts without making 6 separate API calls. Cheap — O(N)
    where N = len(Service), no I/O.
    """
    return {s.value: can_access(profile, s) for s in Service}