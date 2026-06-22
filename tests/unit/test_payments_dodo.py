"""Unit tests for the Dodo Payments webhook → credit flow.

Covers the parts that must never break in the Stripe→Dodo migration:
  - successful payment credits the right column + sets tier (plan vs bundle)
  - the idempotency gate (Redis SET-NX on the dodo webhook-id)
  - the payment-record insert is the HARD gate (returns False → no credit)
  - failed payments record a row but add no credits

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


def run(coro):
    """Drive a coroutine to completion (no pytest-asyncio dependency)."""
    return asyncio.run(coro)


def _payment(metadata, payment_id="pay_123"):
    """A stand-in for the Dodo Payment object (attribute access)."""
    return types.SimpleNamespace(metadata=dict(metadata), payment_id=payment_id, status="succeeded")


@pytest.fixture
def profile_store(monkeypatch):
    """In-memory profile; capture update_user_profile writes."""
    state = {"profile": {"id": "u1", "subscription_tier": "free",
                          "basic_credits": 0.0, "pro_credits": 0.0, "free_credits": 5.0}}

    monkeypatch.setattr(pay, "get_user_profile", lambda uid: dict(state["profile"]))

    def _update(uid, data):
        state["profile"].update(data)
        return state["profile"]

    monkeypatch.setattr(pay, "update_user_profile", _update)
    return state


@pytest.fixture
def capture_inserts(monkeypatch):
    """Replace _insert_payment_record with a recorder that emulates the
    idempotency gate: first call with a given event_id returns True, a
    repeat returns False (unique-violation behaviour)."""
    seen = set()
    rows = []

    def _fake_insert(*, user_id, session_id, event_id, pack_key, pack,
                     credits_added, credit_column, status):
        rows.append({"user_id": user_id, "pack": pack_key, "status": status,
                     "credits_added": credits_added, "credit_column": credit_column,
                     "event_id": event_id})
        if event_id in seen:
            return False
        seen.add(event_id)
        return True

    monkeypatch.setattr(pay, "_insert_payment_record", _fake_insert)
    # NOTE: record_transaction is imported lazily inside the handler and wrapped
    # in try/except, so a missing Supabase client just no-ops — no patch needed.
    return rows


# ── _payment_metadata / _payment_id helpers ─────────────────────────


def test_payment_metadata_from_object():
    p = _payment({"user_id": "u1", "pack": "pro"})
    assert pay._payment_metadata(p) == {"user_id": "u1", "pack": "pro"}
    assert pay._payment_id(p) == "pay_123"


def test_payment_metadata_from_dict():
    p = {"metadata": {"user_id": "u9"}, "payment_id": "pay_z"}
    assert pay._payment_metadata(p) == {"user_id": "u9"}
    assert pay._payment_id(p) == "pay_z"


def test_payment_metadata_missing_is_empty():
    assert pay._payment_metadata(types.SimpleNamespace()) == {}
    assert pay._payment_id(types.SimpleNamespace()) == ""


# ── successful plan purchase ────────────────────────────────────────


def test_plan_purchase_credits_pro_and_sets_tier(profile_store, capture_inserts):
    p = _payment({"user_id": "u1", "pack": "pro"})
    run(pay._handle_successful_payment(p, event_id="evt_pro"))

    prof = profile_store["profile"]
    assert prof["pro_credits"] == 300.0      # +300 from the Pro plan
    assert prof["subscription_tier"] == "pro"
    assert capture_inserts[0]["status"] == "succeeded"


def test_plan_purchase_basic(profile_store, capture_inserts):
    p = _payment({"user_id": "u1", "pack": "basic"})
    run(pay._handle_successful_payment(p, event_id="evt_basic"))
    prof = profile_store["profile"]
    assert prof["basic_credits"] == 100.0
    assert prof["subscription_tier"] == "basic"


# ── bundle purchase routes by tier, no tier change ──────────────────


def test_bundle_for_pro_user_credits_pro_pool(profile_store, capture_inserts):
    profile_store["profile"]["subscription_tier"] = "pro"
    p = _payment({"user_id": "u1", "bundle": "bulk", "user_tier": "pro"})
    run(pay._handle_successful_payment(p, event_id="evt_bulk"))
    prof = profile_store["profile"]
    assert prof["pro_credits"] == 500.0
    # bundle must NOT change tier
    assert prof["subscription_tier"] == "pro"


def test_bundle_for_basic_user_credits_basic_pool(profile_store, capture_inserts):
    p = _payment({"user_id": "u1", "bundle": "starter", "user_tier": "basic"})
    run(pay._handle_successful_payment(p, event_id="evt_starter"))
    assert profile_store["profile"]["basic_credits"] == 25.0


# ── idempotency: the insert gate blocks double-crediting ────────────


def test_duplicate_event_does_not_double_credit(profile_store, capture_inserts):
    p = _payment({"user_id": "u1", "pack": "basic"})
    run(pay._handle_successful_payment(p, event_id="evt_dup"))
    run(pay._handle_successful_payment(p, event_id="evt_dup"))   # retry
    # credited exactly once (second insert returns False → early return)
    assert profile_store["profile"]["basic_credits"] == 100.0


# ── missing user_id is a no-op (no crash) ───────────────────────────


def test_missing_user_id_noop(profile_store, capture_inserts):
    p = _payment({"pack": "basic"})  # no user_id
    run(pay._handle_successful_payment(p, event_id="evt_x"))
    assert profile_store["profile"]["basic_credits"] == 0.0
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


def _insert(pack="starter", status="succeeded", session_id="pay_1", event_id="evt_1", credits=25.0):
    return pay._insert_payment_record(
        user_id="u1", session_id=session_id, event_id=event_id,
        pack_key=pack, pack=pay.PACKS[pack], credits_added=credits,
        credit_column="pro_credits", status=status,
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
    assert _insert(status="succeeded", credits=25.0, event_id="evt_s", session_id="pay_fs") is True
    # exactly ONE row, now succeeded with the credit recorded
    assert len(fake_payments_db) == 1
    row = fake_payments_db[0]
    assert row["status"] == "succeeded" and float(row["credits_added"]) == 25.0


def test_upgrade_then_duplicate_success_blocked(fake_payments_db):
    # After a failed→succeeded upgrade, a THIRD success for the same id must not
    # credit again (the row is now 'succeeded', not 'failed').
    _insert(status="failed", credits=0.0, event_id="evt_f", session_id="pay_fs2")
    assert _insert(status="succeeded", credits=25.0, event_id="evt_s1", session_id="pay_fs2") is True
    assert _insert(status="succeeded", credits=25.0, event_id="evt_s2", session_id="pay_fs2") is False
