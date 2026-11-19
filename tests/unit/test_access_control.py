"""Tests for app.services.access_control — the tier gating registry.

Pure-function tests. No DB, no Redis, no HTTP — we construct fake profile
dicts and exercise can_access() / user_access_summary() against the
canonical matrix. If you change SERVICE_POLICY, this file is the safety
net that catches regressions.

2026-07-16 redesign matrix (tier × service):

    free (no trial)  → STUDIO_AI_CARDS only (3-card daily allowance)
    free + trial     → everything EXCEPT CREDIT_BUNDLES (add-on farming guard)
    starter          → CARDS, LIVE, COACH-CRUD, BUNDLES (no API/TTS/VOICE)
    creator          → everything except VOICE_AGENT (Voice AI API is Pro)
    pro              → all 7
"""
from datetime import datetime, timezone, timedelta

import pytest

from app.services.access_control import (
    Service,
    SERVICE_POLICY,
    _has_access,
    _trial_is_active,
    assistant_session_access,
    can_access,
    user_access_summary,
    require_service,
)


# ── Profile fixtures ───────────────────────────────────────────────────────

def _profile(tier: str, trial_active: bool = False) -> dict:
    trial = None
    if trial_active:
        trial = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    return {
        "id": "u1",
        "subscription_tier": tier,
        "free_credits": 6.0,
        "sub_credits": 100.0 if tier != "free" else 0.0,
        "addon_credits": 0.0,
        "trial_credits": 30.0 if trial_active else 0.0,
        "trial_ends_at": trial,
    }


def _free_profile(trial_active: bool = False) -> dict:
    return _profile("free", trial_active)


def _expired_trial_profile() -> dict:
    """Free tier user whose trial has lapsed."""
    expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    p = _profile("free")
    p["trial_ends_at"] = expired
    return p


# ── _trial_is_active predicate ────────────────────────────────────────────

def test_trial_active_returns_false_when_no_trial_field():
    assert _trial_is_active(_free_profile(trial_active=False)) is False


def test_trial_active_returns_true_when_future():
    assert _trial_is_active(_free_profile(trial_active=True)) is True


def test_trial_active_returns_false_when_past():
    assert _trial_is_active(_expired_trial_profile()) is False


def test_trial_active_ignores_paid_users_even_with_trial_field():
    """A Pro user with a stale trial_ends_at should NOT be considered 'on trial'."""
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    p = {"subscription_tier": "pro", "trial_ends_at": future}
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
    assert _has_access(_profile("starter"), ("starter", "creator", "pro"), allow_trial=False) is True


def test_has_access_tier_mismatch_no_trial():
    assert _has_access(_free_profile(), ("starter", "creator", "pro"), allow_trial=False) is False


def test_has_access_trial_unlocks_when_allowed():
    assert _has_access(_free_profile(trial_active=True), ("creator", "pro"), allow_trial=True) is True


def test_has_access_trial_does_not_unlock_when_disallowed():
    """Bundles are the operator-policy case: trial is present but disallowed."""
    assert _has_access(_free_profile(trial_active=True), ("starter", "creator", "pro"), allow_trial=False) is False


def test_has_access_expired_trial_does_not_unlock():
    assert _has_access(_expired_trial_profile(), ("creator", "pro"), allow_trial=True) is False


# ── can_access: tier × service matrix (the heart of the test) ─────────────

# (tier, trial_active, service) → expected access
MATRIX = [
    # ── Free, no trial — Studio cards only (3/day allowance) ──
    ("free", False, Service.STUDIO_AI_CARDS,    True),
    ("free", False, Service.LIVE_TRANSCRIPTION, False),
    ("free", False, Service.API_ACCESS,         False),
    ("free", False, Service.CREDIT_BUNDLES,     False),
    ("free", False, Service.LIVE_COACH,         False),
    ("free", False, Service.TTS_TRANSLATOR,     False),
    ("free", False, Service.VOICE_AGENT,        False),
    # ── Free + trial — everything EXCEPT add-on packs (farming guard) ──
    ("free-trial", True, Service.STUDIO_AI_CARDS,    True),
    ("free-trial", True, Service.LIVE_TRANSCRIPTION, True),
    ("free-trial", True, Service.API_ACCESS,         True),
    ("free-trial", True, Service.CREDIT_BUNDLES,     False),  # by-design
    ("free-trial", True, Service.LIVE_COACH,         True),
    ("free-trial", True, Service.TTS_TRANSLATOR,     True),
    ("free-trial", True, Service.VOICE_AGENT,        True),
    # ── Starter — live + coach CRUD + bundles; no API/TTS/Voice AI ──
    ("starter", None, Service.STUDIO_AI_CARDS,    True),
    ("starter", None, Service.LIVE_TRANSCRIPTION, True),
    ("starter", None, Service.API_ACCESS,         False),
    ("starter", None, Service.CREDIT_BUNDLES,     True),
    ("starter", None, Service.LIVE_COACH,         True),   # CRUD; sessions preview-gated
    ("starter", None, Service.TTS_TRANSLATOR,     False),
    ("starter", None, Service.VOICE_AGENT,        False),
    # ── Creator — everything except the Voice AI API ──
    ("creator", None, Service.STUDIO_AI_CARDS,    True),
    ("creator", None, Service.LIVE_TRANSCRIPTION, True),
    ("creator", None, Service.API_ACCESS,         True),
    ("creator", None, Service.CREDIT_BUNDLES,     True),
    ("creator", None, Service.LIVE_COACH,         True),
    ("creator", None, Service.TTS_TRANSLATOR,     True),
    ("creator", None, Service.VOICE_AGENT,        False),  # Pro-only, API-first
    # ── Pro — everything ──
    ("pro", None, Service.STUDIO_AI_CARDS,    True),
    ("pro", None, Service.LIVE_TRANSCRIPTION, True),
    ("pro", None, Service.API_ACCESS,         True),
    ("pro", None, Service.CREDIT_BUNDLES,     True),
    ("pro", None, Service.LIVE_COACH,         True),
    ("pro", None, Service.TTS_TRANSLATOR,     True),
    ("pro", None, Service.VOICE_AGENT,        True),
]


@pytest.mark.parametrize("tier,trial_active,service,expected", MATRIX)
def test_can_access_matrix(tier, trial_active, service, expected):
    """The full tier × service matrix. If you change SERVICE_POLICY, this
    is the place that catches a policy regression."""
    builders = {
        "free":        lambda: _free_profile(trial_active=False),
        "free-trial":  lambda: _free_profile(trial_active=True),
        "starter":     lambda: _profile("starter"),
        "creator":     lambda: _profile("creator"),
        "pro":         lambda: _profile("pro"),
    }
    profile = builders[tier]()

    assert can_access(profile, service) is expected, (
        f"can_access({tier}, {service.value}) expected {expected}, "
        f"got {not expected}. SERVICE_POLICY may have regressed."
    )


# ── assistant_session_access (live WS admission) ───────────────────────────

def test_assistant_session_full_for_creator_and_pro():
    assert assistant_session_access(_profile("creator")) == "full"
    assert assistant_session_access(_profile("pro")) == "full"


def test_assistant_session_full_for_trial():
    assert assistant_session_access(_free_profile(trial_active=True)) == "full"


def test_assistant_session_preview_for_starter():
    assert assistant_session_access(_profile("starter")) == "preview"


def test_assistant_session_none_for_free_no_trial():
    assert assistant_session_access(_free_profile()) == "none"
    assert assistant_session_access(_expired_trial_profile()) == "none"


# ── user_access_summary — shape test ───────────────────────────────────────

def test_summary_keys_cover_every_service():
    """The summary must include every Service enum value so the frontend
    can index into it without checks."""
    summary = user_access_summary(_profile("pro"))
    for s in Service:
        assert s.value in summary, f"summary missing key for {s.value}"


def test_summary_for_pro_is_all_true():
    summary = user_access_summary(_profile("pro"))
    assert all(summary.values()), f"Pro should have everything: {summary}"


def test_summary_for_free_no_trial_has_only_cards():
    summary = user_access_summary(_free_profile(trial_active=False))
    assert summary["studio_ai_cards"] is True
    others = {k: v for k, v in summary.items() if k != "studio_ai_cards"}
    assert not any(others.values()), f"Free-no-trial should only have cards: {summary}"


def test_summary_for_starter():
    summary = user_access_summary(_profile("starter"))
    assert summary["studio_ai_cards"] is True
    assert summary["live_transcription"] is True
    assert summary["credit_bundles"] is True
    assert summary["live_coach"] is True       # CRUD; sessions preview-gated
    assert summary["api_access"] is False
    assert summary["tts_translator"] is False
    assert summary["voice_agent"] is False


def test_summary_for_creator_lacks_only_voice_agent():
    summary = user_access_summary(_profile("creator"))
    assert summary["voice_agent"] is False
    assert summary['chat_assistant'] is True
    assert not summary['website_assistant'] and not summary['business_actions'] and not summary['messenger']
    others = {k: v for k, v in summary.items() if k not in ("voice_agent", "website_assistant", "business_actions", "messenger")}
    assert all(others.values()), f"Creator should have everything but Voice AI: {summary}"


def test_summary_for_trial_lacks_only_bundles():
    summary = user_access_summary(_free_profile(trial_active=True))
    assert summary["credit_bundles"] is False   # by-design (purchase perk)
    others = {k: v for k, v in summary.items() if k != "credit_bundles"}
    assert all(others.values()), f"Trial should unlock everything but bundles: {summary}"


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
    """Catch typos like ('starters',) — should fail here, not in prod."""
    known = {"free", "starter", "creator", "pro"}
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
