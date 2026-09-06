"""The nightly sweep that makes "a day after" literally true.

Lazy expiry alone only corrects a row when something READS it. On 2026-09-06 that
left 15 paid accounts stale in the database — one of them 35 days past renewal —
because those users had not returned since July. Access was gated correctly (the
API gate reads the profile), but every count, admin view and report built on
`profiles` overstated the paid base.

This sweep is the guarantee: it reads every lapsed row on a schedule, so the
stored state matches reality whether or not the user shows up.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.services.user_service as us


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    """Supports the sweep's list-then-update shape (the profile-read fake in
    test_get_user_profile.py only ever holds one row)."""

    def __init__(self, store):
        self.store = store
        self._op = None
        self._payload = None
        self._eq_id = None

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

    def eq(self, col, val):
        if col == "id":
            self._eq_id = val
        return self

    def in_(self, *_a, **_k):
        return self

    def lt(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def execute(self):
        if self._op == "select":
            if self._eq_id is not None:
                row = self.store["rows"].get(self._eq_id)
                return _FakeResult([dict(row)] if row else [])
            return _FakeResult([dict(r) for r in self.store["rows"].values()])
        if self._op == "update":
            self.store["updates"].append((self._eq_id, self._payload))
            if self._eq_id in self.store["rows"]:
                self.store["rows"][self._eq_id].update(self._payload)
            return _FakeResult([])
        return _FakeResult([])


class _FakeClient:
    def __init__(self, store):
        self.store = store

    def from_(self, _table):
        return _FakeTable(self.store)


def _iso(dt):
    return dt.isoformat()


def _ago(**kw):
    return _iso(datetime.now(timezone.utc) - timedelta(**kw))


def _ahead(**kw):
    return _iso(datetime.now(timezone.utc) + timedelta(**kw))


@pytest.fixture
def wire(monkeypatch):
    def _wire(rows):
        store = {"rows": {r["id"]: dict(r) for r in rows}, "updates": []}
        monkeypatch.setattr(us, "get_supabase_client", lambda: _FakeClient(store))
        return store
    return _wire


@pytest.fixture
def notices(monkeypatch):
    calls = []
    monkeypatch.setattr(us, "emit_subscription_ended_notice",
                        lambda *a, **k: calls.append((a, k)))
    return calls


def test_sweep_downgrades_a_dormant_lapsed_account(wire, notices):
    """The whole point: no login required. This is the case lazy expiry misses."""
    store = wire([{
        "id": "dormant", "subscription_tier": "pro", "sub_status": "grandfathered",
        "sub_renews_at": _ago(days=35), "sub_credits": 2000.0,
        "email": "d@example.com",
    }])

    result = us.expire_lapsed_subscriptions()

    assert result["expired"] == 1
    assert store["rows"]["dormant"]["subscription_tier"] == "free"
    assert store["rows"]["dormant"]["sub_status"] == "expired"
    assert store["rows"]["dormant"]["sub_credits"] == 0.0


def test_sweep_leaves_an_account_inside_its_period_alone(wire, notices):
    store = wire([{
        "id": "current", "subscription_tier": "creator", "sub_status": "active",
        "sub_renews_at": _ahead(days=12), "sub_credits": 1300.0,
    }])

    result = us.expire_lapsed_subscriptions()

    assert result["expired"] == 0
    assert store["rows"]["current"]["subscription_tier"] == "creator"
    assert store["updates"] == []
    assert notices == []


def test_sweep_leaves_an_account_inside_the_one_day_grace_alone(wire, notices):
    """12 hours past renewal is still inside the buffer — a briefly-late renewal
    webhook must not flap a paying customer to free."""
    store = wire([{
        "id": "justlate", "subscription_tier": "pro", "sub_status": "active",
        "sub_renews_at": _ago(hours=12), "sub_credits": 2000.0,
    }])

    result = us.expire_lapsed_subscriptions()

    assert result["expired"] == 0
    assert store["rows"]["justlate"]["subscription_tier"] == "pro"


def test_sweep_is_idempotent(wire, notices):
    """A second run must not re-downgrade or re-notify — beat will run this
    every night against the same table."""
    wire([{
        "id": "lapsed", "subscription_tier": "starter", "sub_status": "cancelled",
        "sub_renews_at": _ago(days=3), "sub_credits": 600.0,
    }])

    first = us.expire_lapsed_subscriptions()
    second = us.expire_lapsed_subscriptions()

    assert first["expired"] == 1
    assert second["expired"] == 0
    assert len(notices) == 1


def test_sweep_with_notify_false_downgrades_without_notifying(wire, notices):
    """The one-off backfill: correcting rows that lapsed weeks ago must not email
    people about a plan that ended a month back."""
    store = wire([{
        "id": "old", "subscription_tier": "pro", "sub_status": "grandfathered",
        "sub_renews_at": _ago(days=35), "sub_credits": 2000.0,
        "email": "o@example.com",
    }])

    result = us.expire_lapsed_subscriptions(notify=False)

    assert result["expired"] == 1
    assert store["rows"]["old"]["subscription_tier"] == "free"
    assert notices == []


def test_sweep_reports_how_many_it_looked_at(wire, notices):
    wire([
        {"id": "a", "subscription_tier": "pro", "sub_status": "active",
         "sub_renews_at": _ago(days=9), "sub_credits": 10.0},
        {"id": "b", "subscription_tier": "creator", "sub_status": "active",
         "sub_renews_at": _ahead(days=9), "sub_credits": 10.0},
    ])

    result = us.expire_lapsed_subscriptions()

    assert result["checked"] == 2
    assert result["expired"] == 1


def test_sweep_survives_one_bad_row(wire, notices):
    """A single unparseable row must not abort the whole nightly run."""
    store = wire([
        {"id": "broken", "subscription_tier": "pro", "sub_status": "active",
         "sub_renews_at": "not-a-date", "sub_credits": 10.0},
        {"id": "good", "subscription_tier": "pro", "sub_status": "active",
         "sub_renews_at": _ago(days=9), "sub_credits": 500.0},
    ])

    result = us.expire_lapsed_subscriptions()

    assert result["expired"] == 1
    assert store["rows"]["good"]["subscription_tier"] == "free"
    assert store["rows"]["broken"]["subscription_tier"] == "pro"


def test_sweep_is_registered_as_a_celery_task_and_scheduled():
    """A beat entry naming a task that does not exist fails SILENTLY — beat logs
    it and moves on, and the job simply never runs. Assert both halves line up."""
    import app.worker.tasks  # noqa: F401 - autodiscover_tasks is lazy; a worker
                             # imports this module, so the test must too.
    from app.celery_app import celery_app

    task_name = "app.worker.tasks.expire_lapsed_subscriptions"
    assert task_name in celery_app.tasks, f"{task_name} not registered"

    schedule = celery_app.conf.beat_schedule
    entry = next((v for v in schedule.values() if v.get("task") == task_name), None)
    assert entry is not None, "no beat_schedule entry points at the sweep"
