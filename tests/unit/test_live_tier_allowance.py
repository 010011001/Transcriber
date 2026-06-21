"""Tests for tier-priority live-session admission allowances."""
import app.services.live_transcription_service as live_svc


def _allowance(monkeypatch, cap, tier):
    monkeypatch.setattr(live_svc.settings, "MAX_LIVE_SESSIONS", cap, raising=False)
    return live_svc.get_tier_live_allowance(tier)


def test_pro_gets_full_cap(monkeypatch):
    assert _allowance(monkeypatch, 10, "pro") == 10


def test_basic_gets_eighty_percent(monkeypatch):
    assert _allowance(monkeypatch, 10, "basic") == 8


def test_free_gets_sixty_percent(monkeypatch):
    assert _allowance(monkeypatch, 10, "free") == 6


def test_priority_ordering_pro_ge_basic_ge_free(monkeypatch):
    pro = _allowance(monkeypatch, 10, "pro")
    basic = _allowance(monkeypatch, 10, "basic")
    free = _allowance(monkeypatch, 10, "free")
    assert pro >= basic >= free


def test_allowance_never_below_one(monkeypatch):
    # Even a tiny cap must not structurally lock an eligible tier out.
    assert _allowance(monkeypatch, 1, "free") == 1


def test_allowance_capped_at_max(monkeypatch):
    assert _allowance(monkeypatch, 10, "pro") <= 10


def test_unknown_tier_treated_as_lowest(monkeypatch):
    # Defensive: an unexpected tier string falls back to the free fraction.
    assert _allowance(monkeypatch, 10, "mystery") == 6
