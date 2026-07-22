"""Dispute + refund capture (Dodo webhook -> disputes/refunds tables)."""
import asyncio
import types

import pytest

import app.services.dispute_service as ds
import app.routes.payments as pay


def run(coro):
    return asyncio.run(coro)


# ── a tiny in-memory stand-in for the supabase-py fluent client ──────────────

class _Res:
    def __init__(self, data):
        self.data = data


class _Q:
    def __init__(self, store, table):
        self.store = store
        self.table = table
        self._eq = {}
        self._mode = "select"
        self._payload = None

    def select(self, *a, **k):
        self._mode = "select"; return self

    def insert(self, row):
        self._mode = "insert"; self._payload = row; return self

    def update(self, row):
        self._mode = "update"; self._payload = row; return self

    def eq(self, col, val):
        self._eq[col] = val; return self

    @property
    def not_(self):
        return self

    def in_(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def limit(self, n):
        return self

    def execute(self):
        rows = self.store.setdefault(self.table, [])
        if self._mode == "insert":
            rows.append(dict(self._payload)); return _Res([dict(self._payload)])
        matched = [r for r in rows if all(r.get(k) == v for k, v in self._eq.items())]
        if self._mode == "update":
            for r in matched:
                r.update(self._payload)
            return _Res(matched)
        return _Res(matched)


class _FakeClient:
    def __init__(self, store):
        self.store = store

    def table(self, name):
        return _Q(self.store, name)


@pytest.fixture
def store(monkeypatch):
    s = {
        "payments": [{"provider_session_id": "pay_1", "user_id": "u1"}],
        "profiles": [{"id": "u1", "email": "u1@example.com"}],
        "disputes": [],
        "refunds": [],
    }
    monkeypatch.setattr(ds, "get_supabase_client", lambda: _FakeClient(s))
    return s


def _dispute(dispute_id="dsp_1", payment_id="pay_1", **kw):
    base = dict(dispute_id=dispute_id, payment_id=payment_id, amount="19.99",
                currency="USD", dispute_stage="dispute", dispute_status="challenged",
                remarks="customer says fraud")
    base.update(kw)
    return types.SimpleNamespace(**base)


# ── capture ──────────────────────────────────────────────────────────────────

def test_dispute_opened_records_and_links_user(store):
    ds.record_dispute("dispute.opened", _dispute())
    assert len(store["disputes"]) == 1
    d = store["disputes"][0]
    assert d["status"] == "opened"
    assert d["user_id"] == "u1" and d["user_email"] == "u1@example.com"
    assert d["amount"] == 19.99 and d["currency"] == "USD"
    assert d["reason"] == "customer says fraud"
    assert d.get("opened_at") and not d.get("resolved_at")   # opened is not terminal


def test_dispute_won_updates_same_row_and_resolves(store):
    ds.record_dispute("dispute.opened", _dispute())
    ds.record_dispute("dispute.won", _dispute())
    assert len(store["disputes"]) == 1                 # updated in place, not duplicated
    d = store["disputes"][0]
    assert d["status"] == "won"
    assert d.get("resolved_at")                        # terminal -> resolved timestamp


def test_dispute_unresolved_user_still_records(store):
    ds.record_dispute("dispute.opened", _dispute(payment_id="unknown_pay"))
    d = store["disputes"][0]
    assert d["user_id"] is None and d["status"] == "opened"   # never drop the record


def test_refund_succeeded_records(store):
    r = types.SimpleNamespace(refund_id="ref_1", payment_id="pay_1",
                              amount="9.99", currency="USD", reason="goodwill")
    ds.record_refund(r, status="succeeded")
    assert len(store["refunds"]) == 1
    assert store["refunds"][0]["status"] == "succeeded"
    assert store["refunds"][0]["user_email"] == "u1@example.com"


# ── webhook dispatch ─────────────────────────────────────────────────────────

def test_webhook_dispatch_routes_disputes_and_refunds(monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.dispute_service.record_dispute",
                        lambda *a, **k: calls.append(("dispute", a, k)))
    monkeypatch.setattr("app.services.dispute_service.record_refund",
                        lambda *a, **k: calls.append(("refund", a, k)))

    pay._handle_dispute_event("dispute.opened", _dispute(), "evt1")
    pay._handle_refund_event("refund.succeeded", types.SimpleNamespace(refund_id="r1"), "evt2")
    pay._handle_refund_event("refund.failed", types.SimpleNamespace(refund_id="r2"), "evt3")

    assert [c[0] for c in calls] == ["dispute", "refund", "refund"]
    assert calls[1][2]["status"] == "succeeded"
    assert calls[2][2]["status"] == "failed"
