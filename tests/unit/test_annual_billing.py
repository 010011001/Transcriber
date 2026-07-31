"""Annual billing — PHASE 1 of the 2026-07-31 pricing rework.

The load-bearing rule: paying YEARLY buys 12 monthly credit pools, not one
12x pool. Dodo fires subscription.renewed once a year for an annual plan, so
the monthly top-up is lazy (normalize_profile_row). These tests pin that a
year's credits can't be drawn in month one, and that the two refresh paths
never double-grant.
"""
from datetime import datetime, timedelta, timezone

import app.routes.payments as pay
import app.services.user_service as us


def _now():
    return datetime.now(timezone.utc)


# ── plan key -> tier/period mapping ───────────────────────────────────

def test_annual_plan_keys_map_to_real_tiers():
    """subscription_tier must NEVER be 'pro_annual' — every access check
    compares against starter/creator/pro."""
    assert pay.plan_tier("pro_annual") == "pro"
    assert pay.plan_tier("creator_annual") == "creator"
    assert pay.plan_tier("starter_annual") == "starter"
    assert pay.plan_tier("pro") == "pro"


def test_period_is_derived_from_the_plan_key():
    assert pay.plan_period("pro_annual") == "annual"
    assert pay.plan_period("pro") == "monthly"
    assert pay.plan_period("nonsense") == "monthly"   # safe default


def test_annual_grants_the_same_MONTHLY_pool_not_twelve_times_it():
    """The whole point: a year up front must not hand over a year of credits."""
    for tier in ("starter", "creator", "pro"):
        assert PLANS_credits(tier + "_annual") == PLANS_credits(tier)


def PLANS_credits(key):
    return pay.PLANS[key]["monthly_credits"]


def test_annual_is_two_months_free():
    for tier in ("starter", "creator", "pro"):
        monthly = pay.PLANS[tier]["amount_usd"]
        annual = pay.PLANS[tier + "_annual"]["amount_usd"]
        assert abs(annual - monthly * 10) < 0.01, tier
        assert annual < monthly * 12, "annual must be cheaper than 12 months"


def test_annual_hidden_until_every_product_is_configured(monkeypatch):
    """A toggle that 400s at checkout is worse than no toggle."""
    monkeypatch.setattr(pay.settings, "DODO_PRODUCT_SUB_STARTER_ANNUAL", "", raising=False)
    assert pay.annual_available() is False
    for k in ("STARTER", "CREATOR", "PRO"):
        monkeypatch.setattr(pay.settings, f"DODO_PRODUCT_SUB_{k}_ANNUAL", "prod_x", raising=False)
    assert pay.annual_available() is True


# ── lazy monthly refresh ──────────────────────────────────────────────

class _FakeClient:
    def __init__(self):
        self.updates = []

    def from_(self, _t):
        return self

    def update(self, payload):
        self.updates.append(payload)
        return self

    def eq(self, *_a):
        return self

    def execute(self):
        return type("R", (), {"data": []})()


def _profile(period="annual", tier="pro", refreshed=None, credits=5.0, status="active"):
    return {
        "subscription_tier": tier, "sub_period": period, "sub_status": status,
        "sub_credits": credits,
        "sub_credits_refreshed_at": refreshed.isoformat() if refreshed else None,
    }


def test_monthly_plan_is_never_touched():
    """The Dodo renewal webhook owns monthly plans; running both double-grants."""
    c = _FakeClient()
    p = _profile(period="monthly", refreshed=_now() - timedelta(days=90))
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert c.updates == []
    assert p["sub_credits"] == 5.0


def test_annual_tops_up_when_the_calendar_month_rolls_over():
    c = _FakeClient()
    last = _now().replace(day=1) - timedelta(days=1)      # previous month
    p = _profile(refreshed=last, credits=3.0)
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert len(c.updates) == 1
    assert p["sub_credits"] == us.sub_credits_for_tier("pro")


def test_annual_does_not_top_up_twice_in_one_month():
    c = _FakeClient()
    p = _profile(refreshed=_now(), credits=3.0)
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert c.updates == []
    assert p["sub_credits"] == 3.0, "must not re-grant inside the same month"


def test_annual_with_no_refresh_clock_gets_one_immediately():
    c = _FakeClient()
    p = _profile(refreshed=None, credits=0.0)
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert p["sub_credits"] == us.sub_credits_for_tier("pro")


def test_past_due_annual_is_not_handed_a_fresh_pool():
    """Non-payment must not be rewarded with credits."""
    c = _FakeClient()
    p = _profile(refreshed=_now() - timedelta(days=60), credits=0.0, status="past_due")
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert c.updates == []
    assert p["sub_credits"] == 0.0


def test_cancelled_annual_still_gets_its_paid_months():
    """They paid for the year; cancelling stops renewal, not the months owed."""
    c = _FakeClient()
    p = _profile(refreshed=_now() - timedelta(days=60), credits=0.0, status="cancelled")
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert p["sub_credits"] == us.sub_credits_for_tier("pro")


def test_free_tier_annual_flag_is_ignored():
    c = _FakeClient()
    p = _profile(tier="free", refreshed=_now() - timedelta(days=60))
    us.refresh_annual_monthly_pool(p, "u1", c)
    assert c.updates == []


def test_refresh_failure_never_blocks_a_profile_read():
    class Boom(_FakeClient):
        def execute(self):
            raise RuntimeError("supabase down")

    p = _profile(refreshed=_now() - timedelta(days=60))
    us.refresh_annual_monthly_pool(p, "u1", Boom())   # must not raise
