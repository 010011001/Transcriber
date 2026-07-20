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


def _capture_notices(monkeypatch):
    """Stub emit_subscription_ended_notice (avoids Redis/Celery in tests) and
    return the list it records into."""
    calls = []
    monkeypatch.setattr(us, "emit_subscription_ended_notice",
                        lambda *a, **k: calls.append((a, k)))
    return calls


def test_paid_tier_past_grace_lazily_downgrades(monkeypatch):
    notices = _capture_notices(monkeypatch)
    past = _iso(datetime.now(timezone.utc) - timedelta(days=10))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "creator", "sub_status": "cancelled",
        "sub_renews_at": past, "sub_credits": 500.0, "email": "c@example.com",
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert got["sub_status"] == "expired"
    assert got["sub_credits"] == 0.0
    assert any("subscription_tier" in u for u in store["updates"])
    # The user must be told their plan ended, with the cancelled reason.
    assert len(notices) == 1
    assert notices[0][0][4] == "cancelled"   # reason arg


def test_grandfathered_lapse_notifies_with_grandfathered_reason(monkeypatch):
    notices = _capture_notices(monkeypatch)
    past = _iso(datetime.now(timezone.utc) - timedelta(days=10))
    _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "pro", "sub_status": "grandfathered",
        "sub_renews_at": past, "sub_credits": 2000.0, "email": "g@example.com",
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert len(notices) == 1
    assert notices[0][0][4] == "grandfathered"


def test_cancelled_sub_reverts_at_period_end_without_grace(monkeypatch):
    """2026-07-20: NO grace for a known-ending plan — a cancelled sub goes free
    the moment its period ends (previously it kept the tier for 3 more days)."""
    notices = _capture_notices(monkeypatch)
    just_ended = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
    _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "starter", "sub_status": "cancelled",
        "sub_renews_at": just_ended, "sub_credits": 600.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert got["sub_credits"] == 0.0
    assert notices and notices[0][0][4] == "cancelled"


def test_past_due_sub_reverts_at_period_end_without_grace(monkeypatch):
    """A declined renewal (past_due) likewise reverts at period end."""
    notices = _capture_notices(monkeypatch)
    just_ended = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
    _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "creator", "sub_status": "past_due",
        "sub_renews_at": just_ended, "sub_credits": 1300.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "free"
    assert notices and notices[0][0][4] == "payment_failed"


def test_active_sub_keeps_the_webhook_lag_buffer(monkeypatch):
    """An ACTIVE sub whose renewal webhook is briefly late must NOT be flapped to
    free — the configurable buffer now applies to 'active' only."""
    notices = _capture_notices(monkeypatch)
    just_ended = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "starter", "sub_status": "active",
        "sub_renews_at": just_ended, "sub_credits": 600.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "starter"
    assert store["updates"] == []
    assert notices == []


def test_active_sub_within_period_no_downgrade_no_notice(monkeypatch):
    notices = _capture_notices(monkeypatch)
    future = _iso(datetime.now(timezone.utc) + timedelta(days=10))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "starter", "sub_status": "active",
        "sub_renews_at": future, "sub_credits": 600.0,
    })
    got = us.get_user_profile("u1")
    assert got["subscription_tier"] == "starter"
    assert store["updates"] == []
    assert notices == []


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


def test_expired_trial_zeroes_stale_trial_credits(monkeypatch):
    """A free account whose 7-day trial has ended must not keep DISPLAYING the
    welcome-pass credits it can no longer spend — get_user_profile zeroes them
    on read (and persists the zero)."""
    past = _iso(datetime.now(timezone.utc) - timedelta(days=1))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "free",
        "trial_ends_at": past, "trial_credits": 30.0,
    })
    got = us.get_user_profile("u1")
    assert got["trial_credits"] == 0.0
    assert {"trial_credits": 0.0} in store["updates"]


def test_active_trial_keeps_trial_credits(monkeypatch):
    """Inside the window the welcome-pass credits are untouched."""
    future = _iso(datetime.now(timezone.utc) + timedelta(days=3))
    store = _wire(monkeypatch, {
        "id": "u1", "subscription_tier": "free",
        "trial_ends_at": future, "trial_credits": 30.0,
    })
    got = us.get_user_profile("u1")
    assert got["trial_credits"] == 30.0
    assert store["updates"] == []
