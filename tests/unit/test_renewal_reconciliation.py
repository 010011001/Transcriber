"""A lost `subscription.renewed` must be healed before it hurts the customer.

THE BUG THESE GUARD (found 2026-08-18)
--------------------------------------
_handle_subscription_event catches every exception and logs it, so the webhook
still returns 200 and Dodo never retries. reconcile_subscriptions then skipped
the account because tier and status still agreed with Dodo — but sub_renews_at
still pointed at the period that had just ended and sub_credits was never
reset. Nothing else covers it: refresh_annual_monthly_pool returns early for
monthly plans by design.

So a paying monthly subscriber got no fresh credits, and once
SUB_EXPIRY_GRACE_DAYS passed the lazy expiry in normalize_profile_row
downgraded them to free, zeroed the pool, and emailed them that their plan had
ended — all while Dodo was still billing them.

Comparing the renewal DATE closes that. The convergence test matters as much as
the healing one: a stale-check that never settles would re-grant the monthly
pool every hour, which is an unlimited credit tap.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.routes import payments as pay
from app.services import payment_reconciliation_service as recon
from app.services import user_service as us


NOW = datetime.now(timezone.utc)
ENDED_PERIOD = (NOW - timedelta(days=1)).isoformat()
NEW_PERIOD = (NOW + timedelta(days=29)).isoformat()


@pytest.mark.parametrize("ours,theirs,expected,why", [
    (ENDED_PERIOD, NEW_PERIOD, True, "renewal webhook was lost"),
    (NEW_PERIOD, NEW_PERIOD, False, "already in sync — must not re-grant"),
    (None, NEW_PERIOD, False, "no stored date — stay safe rather than guess"),
    (ENDED_PERIOD, None, False, "Dodo gave no date — stay safe"),
    ("not-a-date", NEW_PERIOD, False, "unparseable — stay safe"),
    ((NOW + timedelta(minutes=20)).isoformat(), NEW_PERIOD, True, "clearly behind"),
    ((NOW + timedelta(days=29)).isoformat(), NEW_PERIOD, False,
     "within the one-hour slack — clock skew must not trigger a re-grant"),
])
def test_renewal_staleness(ours, theirs, expected, why):
    assert recon._renewal_is_stale(ours, theirs) is expected, why


@pytest.fixture
def subscriber(monkeypatch):
    """A pro account Dodo bills as active whose renewal we never recorded."""
    profile = {
        "id": "u-1", "subscription_tier": "pro", "sub_status": "active",
        "sub_renews_at": ENDED_PERIOD, "sub_credits": 0.0,
        "sub_period": "monthly", "addon_credits": 0.0,
        "free_credits": 0.0, "trial_credits": 0.0,
    }

    sub = dict(subscription_id="sub_123", status="active",
               next_billing_date=NEW_PERIOD,
               metadata={"user_id": "u-1", "plan": "pro"})

    fake_dodo = type("D", (), {
        "subscriptions": type("S", (), {
            "list": staticmethod(lambda **kw: [sub])
        })()
    })()

    monkeypatch.setattr(pay, "dodo", fake_dodo)
    monkeypatch.setattr(us, "get_user_profile", lambda uid: dict(profile))
    monkeypatch.setattr(us, "update_user_profile",
                        lambda uid, patch: (profile.update(patch), dict(profile))[1])
    monkeypatch.setattr(
        "app.services.credit_ledger_service.record_transaction", lambda *a, **k: None)
    return profile


def test_a_lost_renewal_is_healed(subscriber):
    result = recon.reconcile_subscriptions()

    assert result["healed"] == ["u-1"]
    assert subscriber["sub_credits"] == us.sub_credits_for_tier("pro"), (
        "the monthly pool must be restored, not just the dates"
    )
    assert subscriber["sub_renews_at"] == NEW_PERIOD, (
        "sub_renews_at must advance, or the lazy expiry still downgrades them"
    )


def test_healing_converges_and_does_not_re_grant_hourly(subscriber):
    """The job runs every hour. If the stale check never settled, this would be
    an unlimited credit tap."""
    recon.reconcile_subscriptions()
    spent = subscriber["sub_credits"] - 100
    subscriber["sub_credits"] = spent  # the customer uses some credits

    second = recon.reconcile_subscriptions()

    assert second["healed"] == []
    assert subscriber["sub_credits"] == spent, "must not top the pool back up"


def test_an_account_already_in_sync_is_untouched(subscriber):
    subscriber["sub_renews_at"] = NEW_PERIOD
    subscriber["sub_credits"] = 42.0

    result = recon.reconcile_subscriptions()

    assert result["healed"] == []
    assert subscriber["sub_credits"] == 42.0
