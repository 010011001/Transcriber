from unittest.mock import MagicMock
from hermes import episodes


class FakeTable:
    def __init__(self, store, name):
        self.store = store
        self.name = name
        self._payload = None
        self._match = {}
        self._op = None

    def insert(self, payload):
        self._payload = dict(payload)
        self._op = "insert"
        return self

    def update(self, payload):
        self._payload = dict(payload)
        self._op = "update"
        return self

    def select(self, *a):
        self._op = "select"
        return self

    def eq(self, col, val):
        self._match[col] = val
        return self

    def execute(self):
        if self._op == "update":
            for row in self.store:
                if all(row.get(k) == v for k, v in self._match.items()):
                    row.update(self._payload)
            return MagicMock(data=self.store)
        if self._op == "select":
            rows = [r for r in self.store
                    if all(r.get(k) == v for k, v in self._match.items())]
            return MagicMock(data=rows)
        row = {"id": "ep-1", **self._payload}
        self.store.append(row)
        return MagicMock(data=[row])


def make_client(store):
    client = MagicMock()
    client.table.side_effect = lambda name: FakeTable(store, name)
    return client


def test_record_episode_inserts_and_returns_id(monkeypatch):
    store = []
    monkeypatch.setattr(episodes, "get_supabase_client", lambda: make_client(store))
    ep_id = episodes.record_episode("r1", "u1", {"a": 1}, [], {"severity": "low"})
    assert ep_id == "ep-1"
    assert store[0]["report_id"] == "r1"
    assert store[0]["findings"] == {"severity": "low"}


def test_record_feedback_merges_outcome(monkeypatch):
    store = [{"id": "ep-1", "outcome": None}]
    monkeypatch.setattr(episodes, "get_supabase_client", lambda: make_client(store))
    ok = episodes.record_feedback("ep-1", {"resolved": True})
    assert ok is True
    assert store[0]["outcome"] == {"resolved": True}
