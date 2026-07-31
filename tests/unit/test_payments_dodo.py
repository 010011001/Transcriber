"""Unit tests for the Dodo Payments webhook → subscription/credit flow.

2026-07-16 billing redesign coverage:
  - subscription.active/renewed/cancelled/expired drive tier + monthly pool
  - add-on packs grant never-expiring addon_credits
  - legacy pre-redesign packs still credit (×6 unit conversion, no tier grant)
  - subscription-cycle payment.succeeded records but does NOT grant credits
  - the idempotency gate (Redis SET-NX on the dodo webhook-id)
  - the payment-record insert is the HARD gate (returns False → no credit)

The Dodo SDK client is constructed at import time, so we set dummy env vars
and import the module once here.
"""
import asyncio
import os
import types

import pytest

os.environ.setdefault("DODO_PAYMENTS_API_KEY", "test_dummy")
os.environ.setdefault("DODO_PAYMENTS_WEBHOOK_KEY", "whsec_dummy")
os.environ.setdefault("DODO_ENVIRONMENT", "test_mode")

import app.routes.payments as pay  # noqa: E402
import app.services.user_service as user_svc  # noqa: E402


def run(coro):
    """Drive a coroutine to completion (no pytest-asyncio dependency)."""
    return asyncio.run(coro)


def _payment(metadata, payment_id="pay_123", subscription_id=None):
    """A stand-in for the Dodo Payment object (attribute access)."""
    return types.SimpleNamespace(
        metadata=dict(metadata), payment_id=payment_id,
        subscription_id=subscription_id, status="succeeded",
    )


def _subscription(metadata, subscription_id="sub_123", next_billing="2026-08-16T00:00:00Z"):
    """A stand-in for the Dodo Subscription object."""
    return types.SimpleNamespace(
        metadata=dict(metadata), subscription_id=subscription_id,
        next_billing_date=next_billing, status="active",
    )


@pytest.fixture
def profile_store(monkeypatch):
    """In-memory profile; capture profile writes in BOTH modules (payments
    reads/writes directly for add-ons; user_service applies subscriptions)."""
    state = {"profile": {"id": "u1", "subscription_tier": "free", "sub_status": "none",
                          "sub_credits": 0.0, "addon_credits": 0.0,
                          "trial_credits": 0.0, "free_credits": 6.0,
                          "dodo_subscription_id": None}}

    def _get(uid):
        return dict(state["profile"])

    def _update(uid, data):
        state["profile"].update(data)
        return dict(state["profile"])

    monkeypatch.setattr(pay, "get_user_profile", _get)
    monkeypatch.setattr(pay, "update_user_profile", _update)
    monkeypatch.setattr(user_svc, "get_user_profile", _get)
    monkeypatch.setattr(user_svc, "update_user_profile", _update)
    return state


@pytest.fixture
def capture_inserts(monkeypatch):
    """Replace _insert_payment_record with a recorder that emulates the
    idempotency gate: first call with a given event_id returns True, a
    repeat returns False (unique-violation behaviour)."""
    seen = set()
    rows = []

    def _fake_insert(*, user_id, session_id, event_id, pack_key, pack,
                     credits_added, credit_column, status,
                     record_type=None, amount_usd=None):
        rows.append({"user_id": user_id, "pack": pack_key, "status": status,
                     "credits_added": credits_added, "credit_column": credit_column,
                     "event_id": event_id, "type": record_type})
        if event_id in seen:
            return False
        seen.add(event_id)
        return True

    monkeypatch.setattr(pay, "_insert_payment_record", _fake_insert)
    # NOTE: record_transaction is imported lazily inside the handlers and wrapped
    # in try/except, so a missing Supabase client just no-ops — no patch needed.
    return rows


@pytest.fixture
def no_dodo_cancel(monkeypatch):
    """Capture best-effort cancels of replaced subscriptions."""
    cancelled = []
    monkeypatch.setattr(pay, "_cancel_dodo_subscription", lambda sid: cancelled.append(sid))
    return cancelled


# ── _payment_metadata / _payment_id helpers ─────────────────────────


def test_payment_metadata_from_object():
    p = _payment({"user_id": "u1", "addon": "mega"})
    assert pay._payment_metadata(p) == {"user_id": "u1", "addon": "mega"}
    assert pay._payment_id(p) == "pay_123"


def test_payment_metadata_from_dict():
    p = {"metadata": {"user_id": "u9"}, "payment_id": "pay_z"}
    assert pay._payment_metadata(p) == {"user_id": "u9"}
    assert pay._payment_id(p) == "pay_z"


def test_payment_metadata_missing_is_empty():
    assert pay._payment_metadata(types.SimpleNamespace()) == {}
    assert pay._payment_id(types.SimpleNamespace()) == ""


# ── subscription lifecycle ──────────────────────────────────────────


def test_subscription_active_sets_tier_and_full_pool(profile_store, capture_inserts, no_dodo_cancel):
    s = _subscription({"user_id": "u1", "plan": "creator"})
    run(pay._handle_subscription_event("subscription.active", s, "evt_sub_a"))
    prof = profile_store["profile"]
    assert prof["subscription_tier"] == "creator"
    assert prof["sub_status"] == "active"
    assert prof["sub_credits"] == pay.PLANS["creator"]["monthly_credits"]
    assert prof["dodo_subscription_id"] == "sub_123"
    # Activation grants credits/tier only — it must NOT write a payment-history
    # row (the separate payment.succeeded charge is the single money record).
    assert capture_inserts == []
    assert no_dodo_cancel == []  # no prior subscription to replace


def test_subscription_active_clears_leftover_trial(profile_store, capture_inserts, no_dodo_cancel):
    # A user who still had trial credits subscribes — the trial must end so the
    # credits can't linger (or resurrect if they later cancel back to free).
    profile_store["profile"].update({
        "trial_credits": 30.0, "trial_ends_at": "2026-07-25T00:00:00Z",
    })
    s = _subscription({"user_id": "u1", "plan": "creator"})
    run(pay._handle_subscription_event("subscription.active", s, "evt_sub_trial"))
    prof = profile_store["profile"]
    assert prof["subscription_tier"] == "creator"
    assert prof["trial_credits"] == 0.0
    assert prof["trial_ends_at"] is None


def test_subscription_active_notifies_and_emails(profile_store, capture_inserts,
                                                 no_dodo_cancel, monkeypatch):
    # Subscribing should tell the user: in-app notification + a confirmation email.
    profile_store["profile"]["email"] = "u1@example.com"
    profile_store["profile"]["full_name"] = "Rey Test"
    notifs = []
    monkeypatch.setattr("app.services.notification_service.create_notification",
                        lambda *a, **k: notifs.append((a, k)) or True)

    class BT:
        def __init__(self):
            self.tasks = []

        def add_task(self, fn, *a, **k):
            self.tasks.append((fn, a, k))

    bt = BT()
    s = _subscription({"user_id": "u1", "plan": "creator"})
    run(pay._handle_subscription_event("subscription.active", s, "evt_notif", bt))

    assert len(notifs) == 1
    n_args, _ = notifs[0]
    assert n_args[0] == "u1" and n_args[1] == "subscription"
    assert len(bt.tasks) == 1          # email scheduled, not blocking the webhook
    _, email_args, _ = bt.tasks[0]
    assert email_args[0] == "u1@example.com"
    assert email_args[2] == "Creator Plan"
    assert email_args[5] is False      # renewed=False on activation


def test_subscription_renewed_notifies_and_emails(profile_store, capture_inserts, monkeypatch):
    profile_store["profile"].update({"email": "u1@example.com", "full_name": "Rey",
                                     "subscription_tier": "pro", "sub_status": "active"})
    notifs = []
    monkeypatch.setattr("app.services.notification_service.create_notification",
                        lambda *a, **k: notifs.append((a, k)) or True)

    class BT:
        def __init__(self):
            self.tasks = []

        def add_task(self, fn, *a, **k):
            self.tasks.append((fn, a, k))

    bt = BT()
    s = _subscription({"user_id": "u1", "plan": "pro"})
    run(pay._handle_subscription_event("subscription.renewed", s, "evt_renew_notif", bt))
    assert len(notifs) == 1
    assert len(bt.tasks) == 1
    _, email_args, _ = bt.tasks[0]
    assert email_args[5] is True       # renewed=True on renewal


def test_subscription_active_replaces_old_subscription(profile_store, capture_inserts, no_dodo_cancel):
    profile_store["profile"].update({
        "subscription_tier": "starter", "sub_status": "active",
        "sub_credits": 100.0, "dodo_subscription_id": "sub_OLD",
    })
    s = _subscription({"user_id": "u1", "plan": "pro"}, subscription_id="sub_NEW")
    run(pay._handle_subscription_event("subscription.active", s, "evt_sub_b"))
    prof = profile_store["profile"]
    # Mid-cycle upgrade: full NEW pool immediately, old sub cancelled.
    assert prof["subscription_tier"] == "pro"
    assert prof["sub_credits"] == pay.PLANS["pro"]["monthly_credits"]
    assert prof["dodo_subscription_id"] == "sub_NEW"
    assert no_dodo_cancel == ["sub_OLD"]


def test_subscription_renewed_resets_pool_no_rollover(profile_store, capture_inserts):
    profile_store["profile"].update({
        "subscription_tier": "starter", "sub_status": "active",
        "sub_credits": 42.0,  # leftover — must NOT roll over
    })
    s = _subscription({"user_id": "u1", "plan": "starter"})
    run(pay._handle_subscription_event("subscription.renewed", s, "evt_renew"))
    prof = profile_store["profile"]
    assert prof["sub_credits"] == pay.PLANS["starter"]["monthly_credits"]  # RESET, no rollover
    assert prof["sub_status"] == "active"


def test_subscription_cancelled_keeps_tier_until_period_end(profile_store, capture_inserts):
    profile_store["profile"].update({
        "subscription_tier": "creator", "sub_status": "active", "sub_credits": 500.0,
    })
    s = _subscription({"user_id": "u1", "plan": "creator"})
    run(pay._handle_subscription_event("subscription.cancelled", s, "evt_cxl"))
    prof = profile_store["profile"]
    assert prof["subscription_tier"] == "creator"   # tier kept until expiry
    assert prof["sub_status"] == "cancelled"
    assert prof["sub_credits"] == 500.0             # remaining credits usable


def test_subscription_expired_downgrades_but_keeps_addons(profile_store, capture_inserts):
    profile_store["profile"].update({
        "subscription_tier": "pro", "sub_status": "active",
        "sub_credits": 900.0, "addon_credits": 150.0,
    })
    s = _subscription({"user_id": "u1", "plan": "pro"})
    run(pay._handle_subscription_event("subscription.expired", s, "evt_exp"))
    prof = profile_store["profile"]
    assert prof["subscription_tier"] == "free"
    assert prof["sub_credits"] == 0.0
    assert prof["addon_credits"] == 150.0   # add-ons are kept forever


def test_subscription_event_unknown_plan_is_noop(profile_store, capture_inserts):
    s = _subscription({"user_id": "u1", "plan": "platinum"})
    run(pay._handle_subscription_event("subscription.active", s, "evt_bad"))
    assert profile_store["profile"]["subscription_tier"] == "free"


# ── add-on purchases ────────────────────────────────────────────────


def test_addon_purchase_grants_addon_credits_no_tier_change(profile_store, capture_inserts):
    profile_store["profile"].update({"subscription_tier": "starter", "addon_credits": 10.0})
    p = _payment({"user_id": "u1", "addon": "mega"})
    run(pay._handle_successful_payment(p, event_id="evt_mega"))
    prof = profile_store["profile"]
    assert prof["addon_credits"] == 10.0 + pay.ADDONS["mega"]["credits"]   # existing + Mega
    assert prof["subscription_tier"] == "starter"   # add-ons never change tier


def test_legacy_pack_credits_addons_at_6x(profile_store, capture_inserts):
    # A checkout completed just before the redesign deploy: old "basic" plan
    # pack → 100 old credits × 6 = 600 new addon credits, NO tier grant.
    p = _payment({"user_id": "u1", "pack": "basic"})
    run(pay._handle_successful_payment(p, event_id="evt_legacy"))
    prof = profile_store["profile"]
    assert prof["addon_credits"] == 600.0
    assert prof["subscription_tier"] == "free"


def test_subscription_cycle_charge_records_but_does_not_credit(profile_store, capture_inserts):
    # Monthly renewal charge: payment.succeeded with plan metadata — the pool
    # reset happens on subscription.renewed, NOT here. This event writes the ONE
    # money row for the cycle; credits_added is display-only (the balance is
    # untouched here — see sub_credits stays 0).
    p = _payment({"user_id": "u1", "plan": "pro"}, subscription_id="sub_123")
    run(pay._handle_successful_payment(p, event_id="evt_cycle"))
    prof = profile_store["profile"]
    assert prof["sub_credits"] == 0.0     # balance NOT changed by the charge row
    assert prof["addon_credits"] == 0.0
    assert capture_inserts[0]["type"] == "subscription"
    assert capture_inserts[0]["credits_added"] == pay.PLANS["pro"]["monthly_credits"]  # display only


# ── idempotency: the insert gate blocks double-crediting ────────────


def test_duplicate_event_does_not_double_credit(profile_store, capture_inserts):
    p = _payment({"user_id": "u1", "addon": "boost"})
    run(pay._handle_successful_payment(p, event_id="evt_dup"))
    run(pay._handle_successful_payment(p, event_id="evt_dup"))   # retry
    # credited exactly once (second insert returns False → early return)
    assert profile_store["profile"]["addon_credits"] == pay.ADDONS["boost"]["credits"]


# ── missing user_id is a no-op (no crash) ───────────────────────────


def test_missing_user_id_noop(profile_store, capture_inserts):
    p = _payment({"addon": "boost"})  # no user_id
    run(pay._handle_successful_payment(p, event_id="evt_x"))
    assert profile_store["profile"]["addon_credits"] == 0.0
    assert capture_inserts == []


# ── _already_processed idempotency on the dodo webhook-id ───────────


def test_already_processed_first_then_dup(fake_redis):
    assert pay._already_processed("evt_a") is False   # first sighting
    assert pay._already_processed("evt_a") is True    # duplicate
    # key namespaced under dodo_event:
    assert fake_redis.exists("dodo_event:evt_a")


def test_already_processed_empty_id_lets_through(fake_redis):
    assert pay._already_processed("") is False


# ── _insert_payment_record: double-credit + failed→succeeded upgrade ─
#
# A tiny in-memory stand-in for the Supabase table builder, just expressive
# enough for _insert_payment_record / _upgrade_failed_to_succeeded. It enforces
# BOTH unique constraints (provider_session_id and provider_event_id) so the
# duplicate-blocking behaviour matches production.


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    def __init__(self, rows):
        self._rows = rows           # shared list of dict rows
        self._op = None
        self._payload = None
        self._filters = {}

    def insert(self, payload):
        self._op, self._payload = "insert", payload
        return self

    def select(self, *_a, **_k):
        self._op = "select"
        return self

    def update(self, payload):
        self._op, self._payload = "update", payload
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def limit(self, *_a, **_k):
        return self

    def _match(self, row):
        return all(row.get(k) == v for k, v in self._filters.items())

    def execute(self):
        if self._op == "insert":
            p = self._payload
            for r in self._rows:
                if p.get("provider_session_id") and r.get("provider_session_id") == p["provider_session_id"]:
                    raise Exception("duplicate key value violates unique constraint (23505)")
                if p.get("provider_event_id") and r.get("provider_event_id") == p["provider_event_id"]:
                    raise Exception("duplicate key value violates unique constraint (23505)")
            row = dict(p)
            row.setdefault("id", f"row-{len(self._rows)+1}")
            self._rows.append(row)
            return _FakeResult([row])
        if self._op == "select":
            return _FakeResult([r for r in self._rows if self._match(r)])
        if self._op == "update":
            changed = []
            for r in self._rows:
                if self._match(r):
                    r.update(self._payload)
                    changed.append(r)
            return _FakeResult(changed)
        return _FakeResult([])


class _FakeSB:
    def __init__(self, rows):
        self._rows = rows

    def table(self, _name):
        return _FakeTable(self._rows)


@pytest.fixture
def fake_payments_db(monkeypatch):
    rows = []
    monkeypatch.setattr(
        "app.services.supabase_client.get_supabase_client", lambda: _FakeSB(rows)
    )
    return rows


def _insert(pack="boost", status="succeeded", session_id="pay_1", event_id="evt_1", credits=150.0):
    return pay._insert_payment_record(
        user_id="u1", session_id=session_id, event_id=event_id,
        pack_key=pack, pack={"label": pay.ADDONS[pack]["label"], "is_plan": False},
        credits_added=credits, credit_column="addon_credits", status=status,
        record_type="addon", amount_usd=pay.ADDONS[pack]["amount_usd"],
    )


def test_insert_first_time_returns_true(fake_payments_db):
    assert _insert(event_id="evt_a", session_id="pay_a") is True
    assert len(fake_payments_db) == 1


def test_duplicate_event_id_blocked(fake_payments_db):
    assert _insert(event_id="evt_dup", session_id="pay_x") is True
    # same event_id, different payment_id → blocked (no 2nd row, no credit)
    assert _insert(event_id="evt_dup", session_id="pay_y") is False
    assert len(fake_payments_db) == 1


def test_duplicate_payment_id_blocked(fake_payments_db):
    assert _insert(event_id="evt_1", session_id="pay_same") is True
    # same payment_id, different event_id → blocked (no double credit)
    assert _insert(event_id="evt_2", session_id="pay_same") is False
    assert len(fake_payments_db) == 1


def test_succeeded_then_succeeded_not_upgraded(fake_payments_db):
    # A real duplicate success must NEVER re-credit.
    assert _insert(status="succeeded", event_id="evt_1", session_id="pay_s") is True
    assert _insert(status="succeeded", event_id="evt_2", session_id="pay_s") is False
    assert sum(1 for r in fake_payments_db if r["status"] == "succeeded") == 1


def test_failed_then_succeeded_same_id_upgrades_and_credits(fake_payments_db):
    # The edge case: failed row first, then a success for the SAME payment_id.
    assert _insert(status="failed", credits=0.0, event_id="evt_f", session_id="pay_fs") is True
    # success for the same payment_id should UPGRADE the failed row and credit.
    assert _insert(status="succeeded", credits=150.0, event_id="evt_s", session_id="pay_fs") is True
    # exactly ONE row, now succeeded with the credit recorded
    assert len(fake_payments_db) == 1
    row = fake_payments_db[0]
    assert row["status"] == "succeeded" and float(row["credits_added"]) == 150.0


def test_upgrade_then_duplicate_success_blocked(fake_payments_db):
    # After a failed→succeeded upgrade, a THIRD success for the same id must not
    # credit again (the row is now 'succeeded', not 'failed').
    _insert(status="failed", credits=0.0, event_id="evt_f", session_id="pay_fs2")
    assert _insert(status="succeeded", credits=150.0, event_id="evt_s1", session_id="pay_fs2") is True
    assert _insert(status="succeeded", credits=150.0, event_id="evt_s2", session_id="pay_fs2") is False
