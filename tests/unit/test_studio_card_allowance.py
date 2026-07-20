"""Studio AI daily card allowance (2026-07-20: the free tier gets NONE).

The generate-route tests MOCK consume_ai_card/check_ai_card_limit, so nothing
exercised the real allowance rule — exactly the stale-consumer trap that shipped
500s before. These drive the REAL function.

Rule: free 0 · active 7-day trial TRIAL_CARDS_PER_DAY (3) · starter 20 ·
creator 50 · pro 100. Beyond the allowance a card costs AI_CARD_OVERFLOW_COST.
"""
from datetime import datetime, timedelta, timezone

import app.services.user_service as us
from app.config import settings


def _iso(dt):
    return dt.isoformat()


def test_free_tier_gets_no_complimentary_cards():
    assert us.card_daily_allowance({"subscription_tier": "free"}) == 0


def test_free_with_expired_trial_gets_none():
    past = _iso(datetime.now(timezone.utc) - timedelta(days=1))
    assert us.card_daily_allowance(
        {"subscription_tier": "free", "trial_ends_at": past}) == 0


def test_active_trial_keeps_its_daily_allowance():
    future = _iso(datetime.now(timezone.utc) + timedelta(days=3))
    assert us.card_daily_allowance(
        {"subscription_tier": "free", "trial_ends_at": future}
    ) == settings.TRIAL_CARDS_PER_DAY


def test_paid_tiers_keep_their_allowance():
    assert us.card_daily_allowance({"subscription_tier": "starter"}) == 20
    assert us.card_daily_allowance({"subscription_tier": "creator"}) == 50
    assert us.card_daily_allowance({"subscription_tier": "pro"}) == 100


def test_paid_tier_allowance_ignores_a_stale_trial_date():
    """A paid tier is never 'on trial', so its own allowance always wins."""
    future = _iso(datetime.now(timezone.utc) + timedelta(days=3))
    assert us.card_daily_allowance(
        {"subscription_tier": "pro", "trial_ends_at": future}) == 100
