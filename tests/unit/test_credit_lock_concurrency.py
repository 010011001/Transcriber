"""Every write to a credit column must be serialized against every other one.

THE BUG THESE GUARD (found 2026-08-18)
--------------------------------------
consume_credits has always held lock:user_credits. Nothing on the GRANT side
did — not the Dodo purchase webhook, not live-session refunds, not the
subscription pool reset. All of them are read-modify-writes across two Supabase
round-trips, so a grant landing while a charge was in flight silently kept
whichever write finished last:

    balance 100, buy 500, charge 3   ->  ended at 97, not 597
    (the customer paid for 500 credits and the row never showed them)

There is no error and no log when this happens; the number is just wrong, and
the credit_transactions ledger disagrees with the balance. The tests below
force the interleaving with a deliberate delay between read and write, which is
what a real Supabase round-trip is.
"""
import copy
import threading
import time

import pytest

from app.routes import payments as pay
from app.services import live_transcription_service as lts
from app.services import user_service as us


READ_DELAY = 0.25  # stands in for the Supabase round-trip between read & write


@pytest.fixture
def profile_store(monkeypatch):
    """An in-memory profiles row whose reads are slow enough to collide."""
    store = {
        "id": "u-1", "subscription_tier": "pro", "sub_status": "active",
        "free_credits": 0.0, "trial_credits": 0.0, "sub_credits": 0.0,
        "addon_credits": 100.0, "max_free_credits": 20.0,
        # far-future so the daily reset never fires and muddies the numbers
        "last_reset_date": "2999-01-01T00:00:00+00:00",
        "trial_ends_at": None, "sub_renews_at": None, "sub_period": "monthly",
    }

    def slow_get(user_id):
        snapshot = copy.deepcopy(store)
        time.sleep(READ_DELAY)
        return snapshot

    def write(user_id, update):
        store.update(update)
        return copy.deepcopy(store)

    monkeypatch.setattr(us, "get_user_profile", slow_get)
    monkeypatch.setattr(us, "update_user_profile", write)
    monkeypatch.setattr(
        "app.services.credit_ledger_service.record_transaction",
        lambda *a, **k: None,
    )
    return store


def _race(first, second, gap=0.05):
    """Run `first`, then `second` a hair later, and wait for both."""
    threads = [threading.Thread(target=first),
               threading.Thread(target=lambda: (time.sleep(gap), second()))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def test_a_purchase_landing_mid_charge_keeps_both(profile_store):
    """The one that cost real money: buy 500 while being charged 3."""
    _race(
        lambda: pay._grant_addon_credits("u-1", 500, "pack_500"),
        lambda: us.consume_credits("u-1", 3.0, service="transcription",
                                   allow_daily=False),
    )
    assert profile_store["addon_credits"] == 597.0, (
        "lost update: 100 + 500 purchased - 3 spent should be 597"
    )


def test_a_refund_landing_mid_charge_keeps_both(profile_store):
    """Live-session refunds run constantly, so this is the frequent one."""
    _race(
        lambda: us.consume_credits("u-1", 5.0, service="live", allow_daily=False),
        lambda: lts.refund_single_credit("u-1", "addon"),
    )
    assert profile_store["addon_credits"] == 96.0, (
        "lost update: 100 - 5 spent + 1 refunded should be 96"
    )


def test_subscription_pool_reset_does_not_swallow_a_charge(profile_store):
    """apply_subscription_activation SETS sub_credits, so unlocked it would
    overwrite a deduction that consume_credits was making at that moment."""
    profile_store["sub_credits"] = 50.0
    monthly = us.sub_credits_for_tier("pro")

    _race(
        lambda: us.consume_credits("u-1", 10.0, service="transcription",
                                   allow_daily=False),
        lambda: us.apply_subscription_activation("u-1", "pro", None, "sub_x"),
    )
    # Whichever order they land in, the pool must end at the fresh monthly
    # allowance — never the pre-charge value the loser had read.
    assert profile_store["sub_credits"] == monthly


def test_refund_of_many_credits_is_one_write(profile_store, monkeypatch):
    """The empty-session path used to loop `for _ in range(credits_consumed)`,
    which was N unlocked round-trips and N chances to collide."""
    writes = []
    real_write = us.update_user_profile

    def counting_write(user_id, update):
        writes.append(update)
        return real_write(user_id, update)

    monkeypatch.setattr(us, "update_user_profile", counting_write)

    lts.refund_single_credit("u-1", "addon", count=7)

    assert len(writes) == 1, "a 7-credit refund must be a single locked write"
    assert profile_store["addon_credits"] == 107.0


def test_add_credits_rejects_a_non_credit_column():
    """add_credits is the single entry point for grants — it must not become a
    generic profile writer."""
    from app.services.exceptions import ValidationError

    with pytest.raises(ValidationError):
        us.add_credits("u-1", "subscription_tier", 1)
