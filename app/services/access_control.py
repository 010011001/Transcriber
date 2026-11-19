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

Tier model (2026-07-16 billing redesign — STORED subscription state):
    pro     : active Pro subscription ($30/mo)
    creator : active Creator subscription ($20/mo)
    starter : active Starter subscription ($10/mo)
    free    : no subscription
        - If trial_ends_at > now → 7-day trial is active → ALL services unlocked
        - Else → free features only (file/URL via daily credits)

Tier is written by the Dodo subscription webhooks (payments.py) and lazily
expired by get_user_profile() (sub_renews_at + grace). This module reads the
already-validated tier and does not touch credits.
"""
from enum import Enum
from typing import Iterable, Optional

from fastapi import Depends, HTTPException

from app.middleware.auth import require_auth
from app.services.user_service import get_user_profile
from app.services.tiers import PAID_TIERS, has_active_trial  # single source of truth


class Service(str, Enum):
    """Catalog of gated services. Add a value here whenever you add a new
    gated feature so the registry stays the single source of truth.
    """
    STUDIO_AI_CARDS = "studio_ai_cards"        # /generate/card/* + custom + versions
    LIVE_TRANSCRIPTION = "live_transcription"  # /ws/live + /api/live/preflight (admission)
    API_ACCESS = "api_access"                  # /api/v1/* + API key generation
    CREDIT_BUNDLES = "credit_bundles"          # /api/payments/checkout/bundle (add-on packs)
    LIVE_COACH = "live_coach"                  # /api/assistant/* CRUD (profiles/knowledge)
    TTS_TRANSLATOR = "tts_translator"          # /api/tts-translator/* + its WS
    VOICE_AGENT = "voice_agent"                # Voice AI — API-only product, Pro tier
    CHAT_ASSISTANT = "chat_assistant"
    WEBSITE_ASSISTANT = "website_assistant"
    BUSINESS_ACTIONS = "business_actions"
    MESSENGER = "messenger"


# ── Core predicate ────────────────────────────────────────────────────────

def _trial_is_active(profile: dict) -> bool:
    """True if the user is on free tier with an unexpired trial.

    Delegates to tiers.has_active_trial — the ONE trial predicate. (This
    used to be a documented copy "to avoid a circular import"; the leaf
    tiers module removed that constraint.)
    """
    return has_active_trial(profile)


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
        # 2026-07-16: EVERY tier has a daily card allowance (free 3 / starter
        # 20 / creator 50 / pro 100) — the route gate passes everyone and the
        # allowance+overflow logic in user_service.consume_ai_card enforces.
        "allowed_tiers": ("free",) + PAID_TIERS,
        "allow_trial": True,
        "upgrade_url": "/pricing",
        "message": "Studio AI cards are available on every plan (daily allowance by tier).",
        "error_code": "free_tier_locked",
    },
    Service.LIVE_TRANSCRIPTION: {
        "allowed_tiers": PAID_TIERS,
        "allow_trial": True,  # matches live_transcription_service can_use_live
        "upgrade_url": "/pricing",
        "message": "Live Transcription is available on Starter, Creator, Pro, or during your free trial. Upgrade to unlock.",
        "error_code": "live_locked",
    },
    Service.API_ACCESS: {
        # Developer feature — Creator and up (Creator excludes the Voice AI
        # API, see Service.VOICE_AGENT).
        "allowed_tiers": ("creator", "pro"),
        "allow_trial": True,  # the 7-day trial unlocks everything
        "upgrade_url": "/pricing",
        "message": "API access requires Creator, Pro, or an active free trial. Upgrade to unlock.",
        "error_code": "api_access_denied",
    },
    Service.CREDIT_BUNDLES: {
        # Add-on packs are paid-subscriber-only (operator decision 2026-07-16,
        # continuing the 2026-06-30 policy). Trial users CANNOT buy add-ons —
        # never-expiring credits from throwaway trial accounts would be farmed.
        "allowed_tiers": PAID_TIERS,
        "allow_trial": False,
        "upgrade_url": "/pricing",
        "message": "Add-on credit packs are available for subscribers only. Subscribe to unlock.",
        "error_code": "bundle_access_denied",
    },
    Service.LIVE_COACH: {
        # /api/assistant/* CRUD (profiles + knowledge). All paid tiers may
        # PREPARE assistant profiles; Starter may only USE the assistant in
        # 5 preview sessions/week — that session admission is enforced in the
        # live WS via assistant_session_access(), not here.
        "allowed_tiers": PAID_TIERS,
        "allow_trial": True,
        "upgrade_url": "/pricing",
        "message": "The AI assistant is available on Creator and Pro (5 preview sessions/week on Starter), or during your free trial.",
        "error_code": "coach_locked",
    },
    Service.TTS_TRANSLATOR: {
        "allowed_tiers": ("creator", "pro"),
        "allow_trial": True,
        "upgrade_url": "/pricing",
        "message": "TTS Translator is available on Creator, Pro, or during your free trial. Upgrade to unlock.",
        "error_code": "tts_translator_locked",
    },
    Service.VOICE_AGENT: {
        # Voice AI is an API-only product on the Pro plan (2026-07-16). The
        # trial unlocks it so new users can feel the conversion feature.
        "allowed_tiers": ("pro",),
        "allow_trial": True,
        "upgrade_url": "/pricing",
        "message": "Voice/Chat AI Assistant is available on the Pro plan (via the public API) or during your free trial. Upgrade to unlock.",
        "error_code": "voice_agent_locked",
    },
}


# ── AI-assistant SESSION admission (live WS) ──────────────────────────────
# Distinct from Service.LIVE_COACH (CRUD): Creator/Pro/trial get unlimited
# assistant sessions; Starter gets STARTER_COACH_PREVIEWS_PER_WEEK previews
# (counter consumed by the caller via user_service.use_coach_preview).

def assistant_session_access(profile: dict) -> str:
    """Returns 'full' | 'preview' | 'none' for AI-assisted live modes."""
    tier = profile.get("subscription_tier", "free")
    if tier in ("creator", "pro"):
        return "full"
    if _trial_is_active(profile):
        return "full"
    if tier == "starter":
        return "preview"
    return "none"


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


SERVICE_POLICY[Service.CHAT_ASSISTANT] = {
    **SERVICE_POLICY[Service.VOICE_AGENT],
    'allowed_tiers': PAID_TIERS,
    'message': 'Private Chat Assistant is available on Starter, Creator, Pro or during your free trial.',
    'error_code': 'chat_assistant_locked',
}
for _service,_label in ((Service.WEBSITE_ASSISTANT,'Website Chat Assistant'),
                        (Service.BUSINESS_ACTIONS,'Business actions and bookings'),
                        (Service.MESSENGER,'Messenger')):
    SERVICE_POLICY[_service]={**SERVICE_POLICY[Service.VOICE_AGENT],
        'message':f'{_label} requires Pro or an active free trial.',
        'error_code':f'{_service.value}_locked'}


def user_access_summary(profile: dict) -> dict:
    """Returns {service_name: bool} for every gated service.

    Designed for /auth/me to expose to the frontend so the UI can render
    upgrade prompts without making 6 separate API calls. Cheap — O(N)
    where N = len(Service), no I/O.
    """
    return {s.value: can_access(profile, s) for s in Service}
