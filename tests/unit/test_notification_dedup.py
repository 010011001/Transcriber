"""create_notification dedup_key idempotency (used by transcription + payment
notifications so one failed task/payment can never produce two toasts)."""
from types import SimpleNamespace

import app.services.notification_service as ns


class _FakeTable:
    def __init__(self, store):
        self.store = store
        self._op = None
        self._filters = {}

    def select(self, *_a, **_k):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op, self._payload = "insert", payload
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def limit(self, *_a, **_k):
        return self

    def execute(self):
        if self._op == "select":
            # Return an existing row iff one was inserted with this exact link.
            match = [r for r in self.store["rows"]
                     if r.get("link") == self._filters.get("link")
                     and r.get("user_id") == self._filters.get("user_id")]
            return SimpleNamespace(data=match[:1])
        if self._op == "insert":
            self.store["rows"].append(self._payload)
            return SimpleNamespace(data=[self._payload])
        return SimpleNamespace(data=[])


def _wire(monkeypatch):
    store = {"rows": []}
    monkeypatch.setattr(ns, "get_supabase_client",
                        lambda: SimpleNamespace(table=lambda _n: _FakeTable(store)))
    return store


def test_same_dedup_key_inserts_once(monkeypatch):
    store = _wire(monkeypatch)
    for _ in range(4):  # e.g. 4 autoretry attempts firing the same failure
        ns.create_notification("u1", "transcription", "Transcription failed",
                               "Could not process.", link="/transcripts", dedup_key="task-abc")
    assert len(store["rows"]) == 1
    # the dedup anchor rode in the link column
    assert store["rows"][0]["link"] == "/transcripts?ref=task-abc"


def test_different_tasks_each_notify(monkeypatch):
    store = _wire(monkeypatch)
    ns.create_notification("u1", "transcription", "Transcription failed", "x",
                           link="/transcripts", dedup_key="task-1")
    ns.create_notification("u1", "transcription", "Transcription failed", "x",
                           link="/transcripts", dedup_key="task-2")
    assert len(store["rows"]) == 2  # distinct tasks → distinct notifications


def test_no_dedup_key_always_inserts(monkeypatch):
    store = _wire(monkeypatch)
    ns.create_notification("u1", "transcription", "t", "m", link="/x")
    ns.create_notification("u1", "transcription", "t", "m", link="/x")
    assert len(store["rows"]) == 2  # legacy behavior unchanged without a key


def test_dedup_is_per_user(monkeypatch):
    store = _wire(monkeypatch)
    ns.create_notification("u1", "transcription", "t", "m", link="/t", dedup_key="k")
    ns.create_notification("u2", "transcription", "t", "m", link="/t", dedup_key="k")
    assert len(store["rows"]) == 2  # same key, different users → both notify
