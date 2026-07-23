"""Regression: the API-key gate must honour lazy subscription expiry.

Before the fix, validate_api_key() returned the RAW profiles row, so a paid
subscription that had lapsed (period ended) WITHOUT a Dodo 'expired' webhook
kept passing the API_ACCESS gate — an API-only user could call past their paid
period until some other get_user_profile() call normalized the row. This is the
[[stale-consumer-bug-pattern]]: a consumer reading raw columns instead of the
canonical normalizer.

These tests drive the REAL validate_api_key() + normalize_profile_row() with
only the Supabase client I/O and the (redis/notification) ended-notice stubbed,
per the repo rule "prefer a test that drives the real function".
"""
from datetime import datetime, timezone, timedelta

import pytest

from app.services import api_key_service, user_service


class _Resp:
    def __init__(self, data):
        self.data = data


class _Table:
    """Minimal chainable stand-in for a supabase-py table/query builder."""

    def __init__(self, name, store):
        self.name = name
        self.store = store
        self.op = None

    def select(self, *a, **k):
        self.op = "select"; return self

    def update(self, *a, **k):
        self.op = "update"; return self

    def insert(self, *a, **k):
        self.op = "insert"; return self

    def eq(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def execute(self):
        if self.op == "select" and self.name == "api_keys":
            return _Resp(list(self.store["api_key_rows"]))
        if self.op == "select" and self.name == "profiles":
            return _Resp([dict(self.store["profile"])])  # copy: normalize mutates
        return _Resp([])  # updates / inserts


class _Client:
    def __init__(self, store):
        self.store = store

    def table(self, name):
        return _Table(name, self.store)

    def from_(self, name):
        return _Table(name, self.store)


def _profile(tier, renews_in_days, status):
    now = datetime.now(timezone.utc)
    return {
        "id": "u-1", "email": "qa@example.com", "full_name": "QA",
        "subscription_tier": tier, "sub_status": status,
        "sub_renews_at": (now + timedelta(days=renews_in_days)).isoformat(),
        "trial_ends_at": None,
        "free_credits": 0.0, "sub_credits": 100.0,
        "addon_credits": 0.0, "trial_credits": 0.0,
    }


def _run(monkeypatch, profile):
    store = {
        "api_key_rows": [{"id": "k1", "user_id": "u-1", "is_active": True}],
        "profile": profile,
    }
    fake = _Client(store)
    monkeypatch.setattr(api_key_service, "get_supabase_client", lambda: fake)
    monkeypatch.setattr(user_service, "get_supabase_client", lambda: fake)
    # silence the one-time 'subscription ended' notice (redis + notifications)
    monkeypatch.setattr(user_service, "emit_subscription_ended_notice", lambda *a, **k: None)
    return api_key_service.validate_api_key("sk_live_" + "a" * 64)


def test_lapsed_paid_sub_is_downgraded_at_the_api_gate(monkeypatch):
    """A cancelled Pro whose period ended (no 'expired' webhook) must present as
    free to the API gate — this is the fix for the lazy-expiry gap."""
    out = _run(monkeypatch, _profile("pro", renews_in_days=-2, status="cancelled"))
    assert out is not None
    assert out["subscription_tier"] == "free"  # was "pro" before the fix


def test_active_paid_sub_stays_paid(monkeypatch):
    """A healthy in-period subscription must NOT be flapped to free."""
    out = _run(monkeypatch, _profile("pro", renews_in_days=20, status="active"))
    assert out is not None
    assert out["subscription_tier"] == "pro"


def test_invalid_key_prefix_returns_none(monkeypatch):
    assert api_key_service.validate_api_key("not-a-key") is None
