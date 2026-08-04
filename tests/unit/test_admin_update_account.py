"""Admin tier changes must SURVIVE the next profile read.

Reported 2026-08-04: setting an account free -> pro in the admin panel appeared
to work — the write succeeded and the audit row was written — but the account
was free again before the page refreshed. The panel sends only tier + credit
balances, so it handed normalize_profile_row a lapsed subscription wearing a
pro label (sub_status='expired', sub_renews_at two days past), and the lazy
expiry correctly killed it.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import admin_user_service as A


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat()


# ── the coercion itself ────────────────────────────────────────────────────

def test_promoting_a_lapsed_account_repairs_the_subscription_state():
    """The exact reported bug."""
    allowed = {"subscription_tier": "pro", "sub_credits": 2000}
    before = {"sub_status": "expired", "sub_renews_at": _iso(_now() - timedelta(days=2))}

    A._coerce_subscription_state(allowed, before)

    assert allowed["sub_status"] == "active"
    renews = datetime.fromisoformat(allowed["sub_renews_at"])
    assert renews > _now(), "renewal must be in the FUTURE or the normalizer reverts it"


def test_promoting_a_never_subscribed_account_sets_a_renewal():
    allowed = {"subscription_tier": "creator"}
    before = {"sub_status": "none", "sub_renews_at": None}

    A._coerce_subscription_state(allowed, before)
    assert allowed["sub_status"] == "active"
    assert datetime.fromisoformat(allowed["sub_renews_at"]) > _now()


def test_an_explicit_renewal_date_from_the_admin_wins():
    """Filling gaps is help; overriding an explicit instruction is not."""
    chosen = _iso(_now() + timedelta(days=365))
    allowed = {"subscription_tier": "pro", "sub_renews_at": chosen}
    A._coerce_subscription_state(allowed, {"sub_status": "expired", "sub_renews_at": None})
    assert allowed["sub_renews_at"] == chosen


def test_an_explicit_status_from_the_admin_wins():
    allowed = {"subscription_tier": "pro", "sub_status": "cancelled"}
    A._coerce_subscription_state(allowed, {"sub_status": "expired", "sub_renews_at": None})
    assert allowed["sub_status"] == "cancelled"


def test_a_genuine_future_renewal_is_never_shortened():
    """Correcting someone's tier must not quietly cut their paid period."""
    far = _iso(_now() + timedelta(days=200))
    allowed = {"subscription_tier": "pro"}
    A._coerce_subscription_state(allowed, {"sub_status": "active", "sub_renews_at": far})
    assert "sub_renews_at" not in allowed          # left untouched
    assert "sub_status" not in allowed             # already active


def test_a_malformed_stored_date_is_treated_as_missing():
    allowed = {"subscription_tier": "pro"}
    A._coerce_subscription_state(allowed, {"sub_status": "expired", "sub_renews_at": "not-a-date"})
    assert datetime.fromisoformat(allowed["sub_renews_at"]) > _now()


def test_setting_free_is_left_completely_alone():
    """normalize_profile_row ignores non-paid tiers, so there is nothing to fix
    — and blanking a real subscriber's dates would destroy billing history."""
    allowed = {"subscription_tier": "free", "sub_credits": 0}
    before = {"sub_status": "active", "sub_renews_at": _iso(_now() + timedelta(days=10))}
    A._coerce_subscription_state(allowed, before)
    assert allowed == {"subscription_tier": "free", "sub_credits": 0}


def test_a_credits_only_edit_does_not_touch_the_subscription():
    allowed = {"free_credits": 50}
    before = {"sub_status": "expired", "sub_renews_at": _iso(_now() - timedelta(days=2))}
    A._coerce_subscription_state(allowed, before)
    assert allowed == {"free_credits": 50}


# ── end to end through update_account, and past the normalizer ─────────────

def test_update_account_writes_a_state_that_normalize_will_not_revert(monkeypatch):
    """The regression that matters: run the admin write, then feed the result
    to the REAL normalize_profile_row and assert it is still paid."""
    written = {}
    before = {
        "id": "u1", "subscription_tier": "free", "sub_status": "expired",
        "sub_renews_at": _iso(_now() - timedelta(days=2)),
        "sub_credits": 0, "addon_credits": 1000, "free_credits": 20,
        "trial_credits": 0, "trial_ends_at": None, "sub_period": "monthly",
        "email": "u@example.com",
    }

    class _Res:
        def __init__(self, data):
            self.data = data

    class _Table:
        def __init__(self):
            self._patch = None
        def select(self, *a, **kw):
            return self
        def update(self, patch):
            written.update(patch)
            self._patch = patch
            return self
        def eq(self, *a, **kw):
            return self
        def limit(self, *a, **kw):
            return self
        def execute(self):
            if self._patch is None:
                return _Res([before])
            merged = {**before, **self._patch}
            return _Res([merged])

    class _Client:
        def table(self, name):
            return _Table()
        def from_(self, name):
            return _Table()

    monkeypatch.setattr(A, "get_supabase_client", lambda: _Client())
    monkeypatch.setattr(A, "record_audit", lambda *a, **kw: None)

    after = A.update_account("admin@example.com", "u1",
                             {"subscription_tier": "pro", "sub_credits": 2000})

    assert written["subscription_tier"] == "pro"
    assert written["sub_status"] == "active"
    assert datetime.fromisoformat(written["sub_renews_at"]) > _now()

    # Now the real thing that used to undo it.
    from app.services.user_service import normalize_profile_row
    normalized = normalize_profile_row(dict(after), "u1", _Client())
    assert normalized["subscription_tier"] == "pro", \
        "admin-set tier was reverted by the lazy expiry — the original bug"
    assert normalized["sub_credits"] == 2000
