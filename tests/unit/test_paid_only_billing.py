"""Pool-based billing (2026-07-16 redesign).

One unit — 1 credit = 5 minutes — across four pools with a strict drain order:

    file/URL:            daily free -> trial -> sub -> addon
    live/TTS/Voice AI:   trial -> sub -> addon   (daily pool NEVER)

The daily pool is reserved for file/URL transcription; trial credits work on
every service while the 7-day trial is active.
"""
from datetime import datetime, timezone

import fakeredis
import pytest

import app.services.user_service as user_svc
import app.services.live_transcription_service as live_svc
from app.config import settings

TRIAL_ACTIVE = "2999-01-01T00:00:00+00:00"
TRIAL_EXPIRED = "2000-01-01T00:00:00+00:00"
TODAY = datetime.now(timezone.utc).isoformat()


def _profile(tier="starter", free=6.0, sub=0.0, addon=0.0, trial=0.0, trial_ends_at=None):
    return {
        "subscription_tier": tier,
        "free_credits": free,
        "sub_credits": sub,
        "addon_credits": addon,
        "trial_credits": trial,
        "trial_ends_at": trial_ends_at,
        "max_free_credits": 12.0,   # migration 26 moved every row 6 -> 12
        "last_reset_date": TODAY,  # suppress the daily free-credit reset
    }


def _patch_billing(monkeypatch, profile):
    """In-memory profile store + fakeredis for both billing modules."""
    import app.services.redis_service as redis_svc

    state = {"profile": dict(profile)}
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    monkeypatch.setattr(user_svc, "get_redis_client", lambda: r, raising=False)
    # The credit lock (redis_lock) resolves its client inside redis_service.
    monkeypatch.setattr(redis_svc, "get_redis_client", lambda: r)
    monkeypatch.setattr(user_svc, "get_user_profile", lambda uid: dict(state["profile"]))

    def _update(uid, data):
        state["profile"].update(data)
        return dict(state["profile"])

    monkeypatch.setattr(user_svc, "update_user_profile", _update)
    return state


# ── deduct_single_credit (live sessions) ───────────────────────────────

def test_live_paid_user_never_burns_daily_credits(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="starter", free=6, sub=3))
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "sub"
    assert result["minutes_per_credit"] == settings.CREDIT_UNIT_MINUTES
    assert state["profile"]["free_credits"] == 6
    assert state["profile"]["sub_credits"] == 2


def test_live_sub_pool_deducted_before_addon(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="pro", free=6, sub=2, addon=2))
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "sub"
    assert state["profile"]["free_credits"] == 6
    assert state["profile"]["sub_credits"] == 1
    assert state["profile"]["addon_credits"] == 2


def test_live_addon_pool_used_after_sub_exhausted(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="creator", free=6, sub=0, addon=2))
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "addon"
    assert state["profile"]["addon_credits"] == 1
    assert state["profile"]["free_credits"] == 6


def test_live_trial_user_rides_trial_credits(monkeypatch):
    state = _patch_billing(
        monkeypatch, _profile(tier="free", free=6, trial=30, trial_ends_at=TRIAL_ACTIVE)
    )
    result = live_svc.deduct_single_credit("u1")
    assert result["credit_type"] == "trial"
    assert state["profile"]["trial_credits"] == 29
    assert state["profile"]["free_credits"] == 6


def test_live_expired_trial_cannot_use_trial_or_daily_credits(monkeypatch):
    _patch_billing(
        monkeypatch, _profile(tier="free", free=6, trial=30, trial_ends_at=TRIAL_EXPIRED)
    )
    with pytest.raises(ValueError):
        live_svc.deduct_single_credit("u1")


# ── consume_transcription_credit(amount=...) (TTS capture / Voice AI) ──

def test_amount_path_skips_daily_pool(monkeypatch):
    state = _patch_billing(monkeypatch, _profile(tier="pro", free=6, sub=1, addon=2))
    user_svc.consume_transcription_credit("u1", amount=2.0)
    assert state["profile"]["free_credits"] == 6
    assert state["profile"]["sub_credits"] == 0
    assert state["profile"]["addon_credits"] == 1


def test_amount_path_raises_when_only_daily_credits_exist(monkeypatch):
    _patch_billing(monkeypatch, _profile(tier="free", free=6))
    with pytest.raises(ValueError):
        user_svc.consume_transcription_credit("u1", amount=1.0)


def test_amount_path_trial_credits_cover_premium_features(monkeypatch):
    state = _patch_billing(
        monkeypatch, _profile(tier="free", free=6, trial=30, trial_ends_at=TRIAL_ACTIVE)
    )
    user_svc.consume_transcription_credit("u1", amount=2.0)
    assert state["profile"]["trial_credits"] == 28
    assert state["profile"]["free_credits"] == 6


# ── consume_transcription_credit(duration_minutes=...) (file/URL) ──────
# Rev 4 (2026-07-30): file/URL bills 1 credit per started 5 minutes
# (FILE_CREDIT_UNIT_MINUTES 10 -> 5). Three separate units now exist:
# file 5 min · live 3 min (CREDIT_UNIT_MINUTES) · voice 2 cr / 5 min.
# These assertions are deliberately LITERAL — an accidental config change
# should fail here loudly rather than silently reprice the product.

def test_duration_path_uses_daily_pool_first(monkeypatch):
    # 12 minutes -> ceil(12/5) = 3 credits, daily pool covers it
    state = _patch_billing(monkeypatch, _profile(tier="starter", free=12, sub=10))
    _, cost = user_svc.consume_transcription_credit("u1", duration_minutes=12)
    assert cost == 3.0
    assert state["profile"]["free_credits"] == 9
    assert state["profile"]["sub_credits"] == 10


def test_duration_path_overflows_daily_into_sub(monkeypatch):
    # 75 minutes -> ceil(75/5) = 15 credits: 12 daily + 3 sub
    state = _patch_billing(monkeypatch, _profile(tier="starter", free=12, sub=10))
    _, cost = user_svc.consume_transcription_credit("u1", duration_minutes=75)
    assert cost == 15.0
    assert state["profile"]["free_credits"] == 0
    assert state["profile"]["sub_credits"] == 7


def test_insufficient_funds_never_persists_a_partial_drain(monkeypatch):
    # 120 minutes -> 24 credits, but only 12 daily + 2 sub exist -> ValueError
    state = _patch_billing(monkeypatch, _profile(tier="starter", free=12, sub=2))
    with pytest.raises(ValueError):
        user_svc.consume_transcription_credit("u1", duration_minutes=120)
    # nothing was deducted
    assert state["profile"]["free_credits"] == 12
    assert state["profile"]["sub_credits"] == 2


def test_estimate_is_ceil_per_5_minutes_for_file_url():
    assert user_svc.estimate_transcription_credits(1) == 1
    assert user_svc.estimate_transcription_credits(5) == 1
    assert user_svc.estimate_transcription_credits(5.1) == 2
    assert user_svc.estimate_transcription_credits(10) == 2
    assert user_svc.estimate_transcription_credits(30) == 6
    assert user_svc.estimate_transcription_credits(60) == 12
    assert user_svc.estimate_transcription_credits(0) == 1  # min charge
