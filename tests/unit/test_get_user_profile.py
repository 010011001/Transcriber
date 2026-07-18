"""Regression tests for user_service.get_user_profile.

Born from a 2026-07-18 prod incident: a function-local
`from datetime import datetime` in the auto-create block shadowed the module
`datetime` for the WHOLE function scope, so the lazy-expiry branch (paid
tiers only) hit UnboundLocalError -> fell into auto-create -> duplicate-key
-> NotFoundError 500 for EVERY paid user. The suite never caught it because
every other test monkeypatches get_user_profile; these tests run the real
function against a fake Supabase client.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.services.user_service as us


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    def __init__(self, store):
        self.store = store
        self._payload = None

    def select(self, *_a, **_k):
        self._op = "select"
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def eq(self, *_a, **_k):
        return self

    def execute(self):
        if self._op == "select":
            return _FakeResult([dict(self.store["profile"])] if self.store["profile"] else [])
        if self._op == "update":
            self.store["updates"].append(self._payload)
            self.store["profile"].update(self._payload)
            return _FakeResult([dict(self.store["profile"])])
        if self._op == "insert":
            self.store["inserts"].append(self._payload)
            return _FakeResult([])  # emulate a failed/blocked insert
        return _FakeResult([])


class _FakeClient:
    def __init__(self, store):
        self.store = store

    def from_(self, _table):
        return _FakeTable(self.store)


def _wire(monkeypatch, profile):
    store = {"profile": profile, "updates": [], "inserts": []}
    monkeypatch.setattr(us, "get_supabase_client", lambda: _FakeClient(store))
    return store


def _iso(dt):
    return dt.isoformat()


def test_paid_tier_with_future_renewal_returns_profile(monkeypatch):
    """THE regression: a healthy grandfathered/active paid profile must come
    back untouched — before the fix this path raised NotFoundError."""
    future = _iso(datetime.now(timezone.utc) + timedelta(days=20))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "pro", "sub_status": "grandfathered",
        "sub_renews_at": future, "sub_credits": 0.0, "addon_credits": 2991.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "pro"
    assert store["inserts"] == []       # never fell into auto-create
    assert store["updates"] == []       # no downgrade written


def test_paid_tier_past_grace_lazily_downgrades(monkeypatch):
    past = _iso(datetime.now(timezone.utc) - timedelta(days=10))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "creator", "sub_status": "cancelled",
        "sub_renews_at": past, "sub_credits": 500.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert got["sub_status"] == "expired"
    assert got["sub_credits"] == 0.0
    assert any("subscription_tier" in u for u in store["updates"])


def test_paid_tier_without_renewal_date_is_left_alone(monkeypatch):
    """Grandfathered rows written before sub_renews_at existed: no date, no
    downgrade — never punish a paid user for a missing timestamp."""
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "starter", "sub_status": "grandfathered",
        "sub_renews_at": None,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "starter"
    assert store["updates"] == []


def test_legacy_basic_maps_to_starter(monkeypatch):
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "basic", "sub_renews_at": None,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "starter"
    assert {"subscription_tier": "starter"} in store["updates"]


def test_free_tier_returns_without_expiry_logic(monkeypatch):
    store = _wire(monkeypatch, {"id": "u1", "subscription_tier": "free"})
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert store["updates"] == []
