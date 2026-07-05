"""Paid-only billing for premium voice/live features (2026-07-05 policy).

Live transcription, TTS Translator speak, and Voice AI deduct pro→basic and
NEVER touch free daily credits — those are reserved for file/URL
transcription. The one exception is an active free trial: trial users have
no paid pools, so they keep the old free-first order for the trial's
duration.
"""
from datetime import datetime, timezone

import fakeredis
import pytest

import app.services.user_service as user_svc
import app.services.live_transcription_service as live_svc

TRIAL_ACTIVE = "2999-01-01T00:00:00+00:00"
TRIAL_EXPIRED = "2000-01-01T00:00:00+00:00"
TODAY = datetime.now(timezone.utc).isoformat()


def _profile(tier="basic", free=5.0, basic=0.0, pro=0.0, trial_ends_at=None):
    return {
        "subscription_tier": tier,
        "free_credits": free,
        "basic_credits": basic,
        "pro_credits": pro,
        "trial_ends_at": trial_ends_at,
        "last_reset_date": TODAY,  # suppress the daily free-credit reset
    }


def _patch_billing(monkeypatch, profile):
    """In-memory profile store + fakeredis for both billing modules."""
    state = {"profile": dict(profile)}
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    monkeypatch.setattr(user_svc, "get_redis_client", lambda: r, raising=False)
    monkeypatch.setattr(user_svc, "get_user_profile", lambda uid: dict(state["profile"]))

    def _update(uid, data):
        state["profile"].update(data)
        return dict(state["profile"])

    monkeypatch.setattr(user_svc, "update_user_profile", _update)
    monkeypatch.setattr(user_svc, "recalculate_subscription_tier", lambda *a, **k: None)
    return state


# ── deduct_single_credit (live sessions) ───────────────────────────────

def test_live_paid_user_never_burns_free_credits(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="basic", free=5, basic=3))
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "basic"
    assert state["profile"]["free_credits"] == 5
    assert state["profile"]["basic_credits"] == 2


def test_live_pro_pool_deducted_before_basic(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="pro", free=5, basic=2, pro=2))
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "pro"
    assert state["profile"]["free_credits"] == 5
    assert state["profile"]["pro_credits"] == 1


def test_live_trial_user_still_rides_free_credits(monkeypatch):
    state = _patch_billing(
        monkeypatch, _profile(tier="free", free=5, trial_ends_at=TRIAL_ACTIVE)
    )
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "free"
    assert state["profile"]["free_credits"] == 4


def test_live_expired_trial_cannot_use_free_credits(monkeypatch):
    _patch_billing(
        monkeypatch, _profile(tier="free", free=5, trial_ends_at=TRIAL_EXPIRED)
    )
    with pytest.raises(ValueError):
        live_svc.deduct_single_credit("u1")


# ── consume_transcription_credit(paid_only=...) (TTS speak / Voice AI) ─

def test_paid_only_amount_skips_free_pool(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="pro", free=5, basic=1, pro=2))
    user_svc.consume_transcription_credit("u1", amount=0.5, paid_only=True)
    assert state["profile"]["free_credits"] == 5
    assert state["profile"]["pro_credits"] == 1.5
    assert state["profile"]["basic_credits"] == 1


def test_paid_only_raises_when_only_free_credits_exist(monkeypatch):
    _patch_billing(monkeypatch, _profile(tier="free", free=5))
    with pytest.raises(ValueError):
        user_svc.consume_transcription_credit("u1", amount=0.5, paid_only=True)


def test_default_amount_path_still_uses_free_first(monkeypatch):
    # file/URL + trial-user paths are unchanged: free pool goes first
    state = _patch_billing(monkeypatch, _profile(tier="basic", free=5, basic=3))
    user_svc.consume_transcription_credit("u1", amount=1.0)
    assert state["profile"]["free_credits"] == 4
    assert state["profile"]["basic_credits"] == 3
