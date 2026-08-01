"""The reconciliation heartbeat must heal missing payments WITHOUT ever
double-crediting one that arrives twice.

The double-credit risk is the whole reason this file exists. The protection is
the UNIQUE constraint on payments.provider_session_id, which holds Dodo's
payment_id — identical in the webhook payload and in payments.list(). Whichever
channel inserts first grants the credits; the loser's INSERT raises a unique
violation, `_insert_payment_record` turns that into False, and its caller skips
crediting.

That constraint already existed (as payments_stripe_session_id_key, renamed by
migration 29). These tests exist so it can never be dropped unnoticed: they
simulate the table's two unique indexes and drive BOTH race orders through the
real `_handle_successful_payment`, asserting on the resulting credit BALANCE
rather than on internal calls — the balance is what a customer would notice
being wrong. Remove the session-id uniqueness and these go red.
"""
import asyncio

import pytest

from app.routes import payments as pay
from app.services import payment_reconciliation_service as recon


# ── a payments table that enforces migration 29 ────────────────────────────

class FakePaymentsTable:
    """Mimics the two partial unique indexes on public.payments."""

    def __init__(self):
        self.rows = []

    def insert(self, row):
        for existing in self.rows:
            sid = row.get("provider_session_id")
            if sid is not None and existing.get("provider_session_id") == sid:
                raise RuntimeError('duplicate key value violates unique constraint '
                                   '"payments_provider_session_id_uniq" (23505)')
            eid = row.get("provider_event_id")
            if eid is not None and existing.get("provider_event_id") == eid:
                raise RuntimeError('duplicate key value violates unique constraint '
                                   '"payments_provider_event_id_uniq" (23505)')
        self.rows.append(dict(row))
        return self


class _Payment(dict):
    """Dodo returns objects; _obj_get falls back to dict access."""


@pytest.fixture
def ledger(monkeypatch):
    """Wire _insert_payment_record + credit granting to in-memory state."""
    table = FakePaymentsTable()
    balances = {"u1": 0.0}

    def _insert(user_id, session_id, event_id, pack_key, pack, credits_added,
                credit_column, status, record_type=None, amount_usd=None):
        try:
            table.insert({
                "user_id": user_id,
                "provider_session_id": session_id,
                "provider_event_id": event_id or None,
                "pack": pack_key, "status": status,
            })
            return True
        except RuntimeError as e:
            assert "duplicate" in str(e)
            return False

    def _grant(user_id, credits, tag):
        balances[user_id] = balances.get(user_id, 0.0) + float(credits)

    monkeypatch.setattr(pay, "_insert_payment_record", _insert)
    monkeypatch.setattr(pay, "_grant_addon_credits", _grant)
    return table, balances


def _addon_payment(pid="pay_ABC"):
    key = next(iter(pay.ADDONS))
    return _Payment(payment_id=pid, metadata={"user_id": "u1", "addon": key}), pay.ADDONS[key]["credits"]


# ── the two race orders ────────────────────────────────────────────────────

def test_webhook_then_heartbeat_credits_once(ledger):
    """Webhook lands first; the heartbeat sees the same payment_id and is
    refused by the index."""
    table, balances = ledger
    p, credits = _addon_payment()

    asyncio.run(pay._handle_successful_payment(p, event_id="msg_abc"))   # webhook
    asyncio.run(pay._handle_successful_payment(p, event_id=""))          # heartbeat

    assert balances["u1"] == credits
    assert len(table.rows) == 1


def test_heartbeat_then_delayed_webhook_credits_once(ledger):
    """The scenario this was built for: the webhook is lost, the heartbeat
    heals it, and the delayed webhook finally shows up."""
    table, balances = ledger
    p, credits = _addon_payment()

    asyncio.run(pay._handle_successful_payment(p, event_id=""))          # heartbeat
    asyncio.run(pay._handle_successful_payment(p, event_id="msg_late"))  # late webhook

    assert balances["u1"] == credits
    assert len(table.rows) == 1


def test_two_heartbeats_credit_once(ledger):
    """Both inserts carry a NULL event id — only the session-id index can
    separate them. This is exactly what the old schema could not do."""
    table, balances = ledger
    p, credits = _addon_payment()

    asyncio.run(pay._handle_successful_payment(p, event_id=""))
    asyncio.run(pay._handle_successful_payment(p, event_id=""))

    assert balances["u1"] == credits
    assert len(table.rows) == 1


def test_distinct_payments_both_credit(ledger):
    """The guard must not over-block: two real purchases still grant twice."""
    table, balances = ledger
    p1, credits = _addon_payment("pay_ONE")
    p2, _ = _addon_payment("pay_TWO")

    asyncio.run(pay._handle_successful_payment(p1, event_id="msg_1"))
    asyncio.run(pay._handle_successful_payment(p2, event_id="msg_2"))

    assert balances["u1"] == credits * 2
    assert len(table.rows) == 2


# ── the reconciler's own diffing ───────────────────────────────────────────

def test_only_unknown_payments_are_replayed(monkeypatch):
    """It must replay what is missing and leave what we already hold alone."""
    seen = []
    remote = [_Payment(payment_id="pay_KNOWN", metadata={}),
              _Payment(payment_id="pay_MISSING", metadata={})]

    monkeypatch.setattr(recon, "_iter_dodo", lambda pager, limit=500: remote)
    monkeypatch.setattr(recon, "_known_session_ids", lambda since: {"pay_KNOWN"})
    monkeypatch.setattr(pay.dodo.payments, "list", lambda **kw: None)

    async def _fake(p, event_id=""):
        seen.append(pay._payment_id(p))

    monkeypatch.setattr(pay, "_handle_successful_payment", _fake)
    out = recon.reconcile_payments(hours=48)

    assert seen == ["pay_MISSING"]
    assert out["healed"] == ["pay_MISSING"]
    assert out["already_recorded"] == 1


def test_one_bad_payment_does_not_abort_the_rest(monkeypatch):
    """A single unprocessable payment must not strand the others."""
    remote = [_Payment(payment_id="pay_BAD", metadata={}),
              _Payment(payment_id="pay_GOOD", metadata={})]
    monkeypatch.setattr(recon, "_iter_dodo", lambda pager, limit=500: remote)
    monkeypatch.setattr(recon, "_known_session_ids", lambda since: set())
    monkeypatch.setattr(pay.dodo.payments, "list", lambda **kw: None)

    async def _fake(p, event_id=""):
        if pay._payment_id(p) == "pay_BAD":
            raise RuntimeError("malformed")

    monkeypatch.setattr(pay, "_handle_successful_payment", _fake)
    out = recon.reconcile_payments(hours=48)

    assert out["healed"] == ["pay_GOOD"]
    assert out["failed"] == ["pay_BAD"]


# ── subscription repair ────────────────────────────────────────────────────

class _Sub(dict):
    pass


def _sub(plan="pro", user="u1", status="active"):
    return _Sub(subscription_id="sub_1", status=status,
                next_billing_date="2026-09-01T00:00:00Z",
                metadata={"user_id": user, "plan": plan})


def test_subscription_activated_when_we_think_the_user_is_free(monkeypatch):
    """The scarier miss: they paid for Pro and we still have them on free."""
    calls = []
    monkeypatch.setattr(recon, "_iter_dodo", lambda pager, limit=500: [_sub()])
    monkeypatch.setattr(pay.dodo.subscriptions, "list", lambda **kw: None)
    monkeypatch.setattr("app.services.user_service.get_user_profile",
                        lambda uid: {"subscription_tier": "free", "sub_status": "none"})
    monkeypatch.setattr("app.services.user_service.apply_subscription_activation",
                        lambda *a, **kw: calls.append(a))

    out = recon.reconcile_subscriptions()
    assert out["healed"] == ["u1"]
    assert calls and calls[0][1] == "pro"


def test_agreeing_subscription_is_left_alone(monkeypatch):
    """No churn: if we already agree with Dodo, do nothing."""
    calls = []
    monkeypatch.setattr(recon, "_iter_dodo", lambda pager, limit=500: [_sub()])
    monkeypatch.setattr(pay.dodo.subscriptions, "list", lambda **kw: None)
    monkeypatch.setattr("app.services.user_service.get_user_profile",
                        lambda uid: {"subscription_tier": "pro", "sub_status": "active"})
    monkeypatch.setattr("app.services.user_service.apply_subscription_activation",
                        lambda *a, **kw: calls.append(a))

    out = recon.reconcile_subscriptions()
    assert out["healed"] == []
    assert calls == []


def test_subscription_without_usable_metadata_is_skipped(monkeypatch):
    """A subscription we cannot attribute must never guess at a user."""
    calls = []
    monkeypatch.setattr(recon, "_iter_dodo", lambda pager, limit=500: [
        _Sub(subscription_id="s", status="active", metadata={}),
        _Sub(subscription_id="s2", status="active", metadata={"user_id": "u1", "plan": "nope"}),
    ])
    monkeypatch.setattr(pay.dodo.subscriptions, "list", lambda **kw: None)
    monkeypatch.setattr("app.services.user_service.apply_subscription_activation",
                        lambda *a, **kw: calls.append(a))

    out = recon.reconcile_subscriptions()
    assert out["skipped_no_metadata"] == 2
    assert calls == []


# ── the wrapper + what Hermes reads ────────────────────────────────────────

def test_run_reconciliation_publishes_state_and_survives_a_failing_half(monkeypatch):
    published = {}

    class _R:
        def set(self, k, v, ex=None):
            published[k] = v

    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: _R())
    monkeypatch.setattr(recon, "reconcile_payments",
                        lambda hours=48: (_ for _ in ()).throw(RuntimeError("dodo down")))
    monkeypatch.setattr(recon, "reconcile_subscriptions", lambda: {"checked": 0, "healed": ["u9"], "failed": []})

    out = recon.run_reconciliation()

    assert "error" in out["payments"]          # one half failed
    assert out["healed_total"] == 1            # the other still ran
    assert out["errored"] is True
    assert recon.REDIS_STATE_KEY in published  # Hermes has something to read


def test_healed_payments_raise_a_critical_incident(monkeypatch):
    """Money going missing must page, not sit in a log."""
    import json
    from hermes.sentry import checks

    monkeypatch.setattr(checks, "sentry_redis",
                        lambda: type("R", (), {"get": staticmethod(lambda k: json.dumps(
                            {"ts": __import__("time").time(), "healed_total": 2}))})())
    inc = checks._payment_reconciliation()
    assert inc is not None
    assert inc.severity == "critical"


def test_a_stopped_reconciler_raises_an_incident(monkeypatch):
    """A job that stops running reports nothing on its own — that silence is
    exactly what this catches."""
    import json
    import time as _t
    from hermes.sentry import checks

    monkeypatch.setattr(checks, "sentry_redis",
                        lambda: type("R", (), {"get": staticmethod(lambda k: json.dumps(
                            {"ts": _t.time() - 6 * 3600, "healed_total": 0}))})())
    inc = checks._payment_reconciliation()
    assert inc is not None and inc.severity == "high"
    assert "stopped running" in inc.title


def test_a_clean_recent_pass_is_silent(monkeypatch):
    import json
    import time as _t
    from hermes.sentry import checks

    monkeypatch.setattr(checks, "sentry_redis",
                        lambda: type("R", (), {"get": staticmethod(lambda k: json.dumps(
                            {"ts": _t.time() - 60, "healed_total": 0}))})())
    assert checks._payment_reconciliation() is None
