"""Webhooks are gated on API access — at delivery, not just at config.

Regression net for the gap found on production 2026-08-01: a Creator/Pro
account that lapsed to free kept receiving webhooks indefinitely, because
nothing deletes the user_webhooks row on downgrade and deliver_webhook only
ever checked the URL and the per-event toggles. A never-paid free account
could configure one from scratch too, since /api/v1/settings/webhook took
bare require_auth.

These tests patch the two collaborators deliver_webhook reads (the config row
and the profile) and assert on whether an outbound POST is attempted at all —
that is the behaviour that leaked, so that is what is pinned.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import webhook_service


# ── helpers ────────────────────────────────────────────────────────────────

def _config(url="https://hooks.example.com/si", **toggles):
    row = {
        "webhook_url": url,
        "webhook_transcript_enabled": True,
        "webhook_live_enabled": True,
        "webhook_voice_chat_enabled": True,
    }
    row.update(toggles)
    return row


def _profile(tier, trial_days=None):
    trial = None
    if trial_days is not None:
        trial = (datetime.now(timezone.utc) + timedelta(days=trial_days)).isoformat()
    return {"id": "u1", "subscription_tier": tier, "trial_ends_at": trial}


@pytest.fixture
def posts(monkeypatch):
    """Record every outbound webhook POST without making one."""
    sent = []

    class _Resp:
        status_code = 200

    class _Client:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, **kw):
            sent.append(url)
            return _Resp()

    monkeypatch.setattr(webhook_service.httpx, "Client", _Client)
    # Neutralise the SSRF guard so a negative result can only mean the tier
    # gate. It is imported INSIDE deliver_webhook, so it has to be patched on
    # its own module — patching the webhook_service namespace does nothing.
    monkeypatch.setattr("app.services.url_security.validate_public_url", lambda u: None)
    return sent


def _arrange(monkeypatch, tier, config=None, trial_days=None):
    monkeypatch.setattr(webhook_service, "_get_user_webhook_config",
                        lambda uid: config if config is not None else _config())
    monkeypatch.setattr("app.services.user_service.get_user_profile",
                        lambda uid: _profile(tier, trial_days))


# ── the gate ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tier", ["creator", "pro"])
def test_paid_api_tiers_still_receive_webhooks(monkeypatch, posts, tier):
    _arrange(monkeypatch, tier)
    assert webhook_service.deliver_webhook("u1", "transcription.completed", {}) is True
    assert len(posts) == 1


@pytest.mark.parametrize("tier", ["free", "starter"])
def test_tiers_without_api_access_get_no_delivery(monkeypatch, posts, tier):
    """Free is the lapsed-subscriber case. Starter never had API access at all —
    it holds a paid plan but not this feature, so it must not slip through a
    naive 'is the user paying?' check."""
    _arrange(monkeypatch, tier)
    assert webhook_service.deliver_webhook("u1", "transcription.completed", {}) is False
    assert posts == []


def test_active_trial_receives_webhooks(monkeypatch, posts):
    """The 7-day trial unlocks everything, webhooks included — matching
    SERVICE_POLICY[API_ACCESS]['allow_trial']."""
    _arrange(monkeypatch, "free", trial_days=3)
    assert webhook_service.deliver_webhook("u1", "live.saved", {}) is True
    assert len(posts) == 1


def test_expired_trial_does_not(monkeypatch, posts):
    _arrange(monkeypatch, "free", trial_days=-1)
    assert webhook_service.deliver_webhook("u1", "live.saved", {}) is False
    assert posts == []


@pytest.mark.parametrize("event", [
    "transcription.completed", "transcription.failed", "live.saved", "voice_chat.saved",
])
def test_gate_covers_every_event_type(monkeypatch, posts, event):
    """The leak was per-user, not per-event — no event may bypass the check."""
    _arrange(monkeypatch, "free")
    assert webhook_service.deliver_webhook("u1", event, {}) is False
    assert posts == []


# ── ordering + failure modes ───────────────────────────────────────────────

def test_no_profile_read_when_no_webhook_configured(monkeypatch, posts):
    """Cost guard: the gate must sit AFTER the URL check, so the common case
    (no webhook at all) does not pay for a profile read on every transcript."""
    reads = []
    monkeypatch.setattr(webhook_service, "_get_user_webhook_config",
                        lambda uid: _config(url=None))
    monkeypatch.setattr("app.services.user_service.get_user_profile",
                        lambda uid: reads.append(uid) or _profile("pro"))
    assert webhook_service.deliver_webhook("u1", "transcription.completed", {}) is False
    assert reads == []


def test_unreadable_profile_fails_closed(monkeypatch, posts):
    """A DB hiccup must not hand out a paid feature."""
    monkeypatch.setattr(webhook_service, "_get_user_webhook_config", lambda uid: _config())

    def _boom(uid):
        raise RuntimeError("supabase down")

    monkeypatch.setattr("app.services.user_service.get_user_profile", _boom)
    assert webhook_service.deliver_webhook("u1", "transcription.completed", {}) is False
    assert posts == []


def test_disabled_event_toggle_still_wins(monkeypatch, posts):
    """Gate added, existing behaviour intact: a paid user who turned the event
    off receives nothing."""
    _arrange(monkeypatch, "pro", config=_config(webhook_transcript_enabled=False))
    assert webhook_service.deliver_webhook("u1", "transcription.completed", {}) is False
    assert posts == []


def test_delivery_gate_uses_the_same_policy_as_the_config_route():
    """Both halves must read one policy row, or they drift apart again."""
    from app.services.access_control import Service, SERVICE_POLICY

    policy = SERVICE_POLICY[Service.API_ACCESS]
    assert policy["allowed_tiers"] == ("creator", "pro")
    assert policy["allow_trial"] is True
