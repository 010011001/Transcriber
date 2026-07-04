"""Tests for app.services.access_control — the tier gating registry.

Pure-function tests. No DB, no Redis, no HTTP — we construct fake profile
dicts and exercise can_access() / user_access_summary() against the
canonical matrix. If you change SERVICE_POLICY, this file is the safety
net that catches regressions.

Matrix coverage (tier × service):

    free (no trial)  → 0 of 5 services (everything locked except trial-ineligible)
    free + trial     → STUDIO_AI_CARDS, LIVE_TRANSCRIPTION, API_ACCESS (3)
                       CREDIT_BUNDLES: blocked by design (operator policy)
                       LIVE_COACH: blocked (Pro-only)
    basic            → STUDIO_AI_CARDS, LIVE_TRANSCRIPTION, API_ACCESS, CREDIT_BUNDLES (4)
                       LIVE_COACH: blocked (Pro-only)
    pro              → all 5 (full access)
"""
from datetime import datetime, timezone, timedelta

import pytest

from app.services.access_control import (
    Service,
    SERVICE_POLICY,
    _has_access,
    _trial_is_active,
    can_access,
    user_access_summary,
    require_service,
)


# ── Profile fixtures ───────────────────────────────────────────────────────

def _free_profile(trial_active: bool = False) -> dict:
    """Free tier user, with optional active trial."""
    trial = None
    if trial_active:
        trial = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    return {
        "id": "u1",
        "subscription_tier": "free",
        "free_credits": 5.0,
        "basic_credits": 0.0,
        "pro_credits": 0.0,
        "trial_ends_at": trial,
    }


def _basic_profile() -> dict:
    return {
        "id": "u2",
        "subscription_tier": "basic",
        "free_credits": 5.0,
        "basic_credits": 50.0,
        "pro_credits": 0.0,
        "trial_ends_at": None,
    }


def _pro_profile() -> dict:
    return {
        "id": "u3",
        "subscription_tier": "pro",
        "free_credits": 5.0,
        "basic_credits": 0.0,
        "pro_credits": 200.0,
        "trial_ends_at": None,
    }


def _expired_trial_profile() -> dict:
    """Free tier user whose trial has lapsed."""
    expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    return {
        "id": "u4",
        "subscription_tier": "free",
        "free_credits": 0.0,
        "basic_credits": 0.0,
        "pro_credits": 0.0,
        "trial_ends_at": expired,
    }


# ── _trial_is_active predicate ────────────────────────────────────────────

def test_trial_active_returns_false_when_no_trial_field():
    p = _free_profile(trial_active=False)
    assert _trial_is_active(p) is False


def test_trial_active_returns_true_when_future():
    p = _free_profile(trial_active=True)
    assert _trial_is_active(p) is True


def test_trial_active_returns_false_when_past():
    p = _expired_trial_profile()
    assert _trial_is_active(p) is False


def test_trial_active_ignores_paid_users_even_with_trial_field():
    """A Pro user with a stale trial_ends_at should NOT be considered 'on trial'."""
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    p = {
        "subscription_tier": "pro",
        "trial_ends_at": future,
    }
    assert _trial_is_active(p) is False


def test_trial_active_handles_z_suffix():
    """ISO strings with 'Z' suffix must parse correctly."""
    future = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    p = {"subscription_tier": "free", "trial_ends_at": future}
    assert _trial_is_active(p) is True


def test_trial_active_returns_false_on_garbage_value():
    """Malformed trial_ends_at → treat as no trial (fail-safe)."""
    p = {"subscription_tier": "free", "trial_ends_at": "not-a-date"}
    assert _trial_is_active(p) is False


# ── _has_access predicate ──────────────────────────────────────────────────

def test_has_access_tier_match():
    assert _has_access(_basic_profile(), ("basic", "pro"), allow_trial=False) is True


def test_has_access_tier_mismatch_no_trial():
    assert _has_access(_free_profile(), ("basic", "pro"), allow_trial=False) is False


def test_has_access_trial_unlocks_when_allowed():
    assert _has_access(_free_profile(trial_active=True), ("basic", "pro"), allow_trial=True) is True


def test_has_access_trial_does_not_unlock_when_disallowed():
    """Bundles are the operator-policy case: trial is present but disallowed."""
    assert _has_access(_free_profile(trial_active=True), ("basic", "pro"), allow_trial=False) is False


def test_has_access_expired_trial_does_not_unlock():
    assert _has_access(_expired_trial_profile(), ("basic", "pro"), allow_trial=True) is False


# ── can_access: tier × service matrix (the heart of the test) ─────────────

# (tier, trial_active, service) → expected access
MATRIX = [
    # ── Free, no trial — nothing unlocked ──
    ("free", False, Service.STUDIO_AI_CARDS,    False),
    ("free", False, Service.LIVE_TRANSCRIPTION,  False),
    ("free", False, Service.API_ACCESS,          False),
    ("free", False, Service.CREDIT_BUNDLES,      False),
    ("free", False, Service.LIVE_COACH,          False),
    # ── Free + trial — everything unlocked EXCEPT Bundles (purchase perk) ──
    # 2026-07-04 operator decision: the 7-day trial unlocks all services,
    # including Live Coach (previously Pro-only-no-trial).
    ("free-trial", True, Service.STUDIO_AI_CARDS,    True),
    ("free-trial", True, Service.LIVE_TRANSCRIPTION,  True),
    ("free-trial", True, Service.API_ACCESS,          True),
    ("free-trial", True, Service.CREDIT_BUNDLES,      False),  # by-design
    ("free-trial", True, Service.LIVE_COACH,          True),
    # ── Basic — all except Coach ──
    ("basic", None, Service.STUDIO_AI_CARDS,    True),
    ("basic", None, Service.LIVE_TRANSCRIPTION,  True),
    ("basic", None, Service.API_ACCESS,          True),
    ("basic", None, Service.CREDIT_BUNDLES,      True),
    ("basic", None, Service.LIVE_COACH,          False),
    # ── Pro — everything ──
    ("pro", None, Service.STUDIO_AI_CARDS,    True),
    ("pro", None, Service.LIVE_TRANSCRIPTION,  True),
    ("pro", None, Service.API_ACCESS,          True),
    ("pro", None, Service.CREDIT_BUNDLES,      True),
    ("pro", None, Service.LIVE_COACH,          True),
]


@pytest.mark.parametrize("tier,trial_active,service,expected", MATRIX)
def test_can_access_matrix(tier, trial_active, service, expected):
    """The full tier × service matrix. If you change SERVICE_POLICY, this
    is the place that catches a policy regression."""
    builders = {
        "free":        lambda: _free_profile(trial_active=False),
        "free-trial":  lambda: _free_profile(trial_active=True),
        "basic":       _basic_profile,
        "pro":         _pro_profile,
    }
    profile = builders[tier]()

    assert can_access(profile, service) is expected, (
        f"can_access({tier}, {service.value}) expected {expected}, "
        f"got {not expected}. SERVICE_POLICY may have regressed."
    )


# ── user_access_summary — shape test ───────────────────────────────────────

def test_summary_keys_cover_every_service():
    """The summary must include every Service enum value so the frontend
    can index into it without checks."""
    summary = user_access_summary(_pro_profile())
    for s in Service:
        assert s.value in summary, f"summary missing key for {s.value}"


def test_summary_for_pro_is_all_true():
    summary = user_access_summary(_pro_profile())
    assert all(summary.values()), f"Pro should have everything: {summary}"


def test_summary_for_free_no_trial_is_all_false():
    summary = user_access_summary(_free_profile(trial_active=False))
    assert not any(summary.values()), f"Free-no-trial should have nothing: {summary}"


def test_summary_for_basic_lacks_only_coach():
    summary = user_access_summary(_basic_profile())
    assert summary["studio_ai_cards"] is True
    assert summary["live_transcription"] is True
    assert summary["api_access"] is True
    assert summary["credit_bundles"] is True
    assert summary["live_coach"] is False


def test_summary_for_trial_lacks_only_bundles():
    summary = user_access_summary(_free_profile(trial_active=True))
    assert summary["studio_ai_cards"] is True
    assert summary["live_transcription"] is True
    assert summary["api_access"] is True
    assert summary["credit_bundles"] is False   # by-design (purchase perk)
    assert summary["live_coach"] is True        # trial unlocks all (2026-07-04)


# ── SERVICE_POLICY contract ────────────────────────────────────────────────

def test_every_service_has_a_policy_row():
    """Catches a regression where someone adds a Service enum value but
    forgets to add a row to SERVICE_POLICY."""
    for s in Service:
        assert s in SERVICE_POLICY, f"missing SERVICE_POLICY row for {s.value}"


def test_every_policy_row_has_required_keys():
    required = {"allowed_tiers", "allow_trial", "upgrade_url", "message", "error_code"}
    for s, policy in SERVICE_POLICY.items():
        missing = required - set(policy.keys())
        assert not missing, f"policy for {s.value} missing keys: {missing}"


def test_allowed_tiers_only_contains_known_tiers():
    """Catch typos like ('basics',) — should fail here, not in prod."""
    known = {"free", "basic", "pro"}
    for s, policy in SERVICE_POLICY.items():
        for t in policy["allowed_tiers"]:
            assert t in known, f"unknown tier '{t}' in {s.value} policy"


def test_error_codes_are_unique():
    """Two services sharing an error_code would confuse frontend consumers."""
    codes = [p["error_code"] for p in SERVICE_POLICY.values()]
    assert len(codes) == len(set(codes)), f"duplicate error_codes: {codes}"


# ── require_service dependency factory ─────────────────────────────────────

def test_require_service_returns_callable():
    """require_service(Service.X) must return a function usable as a FastAPI
    dependency. We don't drive the full FastAPI request flow here — that's
    the e2e/integration layer. We just confirm the factory works and the
    returned dep is named after the service for stack-trace clarity."""
    dep = require_service(Service.STUDIO_AI_CARDS)
    assert callable(dep)
    assert dep.__name__ == "require_studio_ai_cards"