"""GET /auth/me/export — the access/portability right the Privacy Policy promises.

Two things actually matter here and both are asserted:
  1. it exports the CALLER's data only (user_id comes from the verified JWT,
     there is no id parameter to tamper with), and
  2. it never leaks secrets that are ours rather than the user's — API key
     hashes and webhook signing material.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.middleware.auth as mw
import app.routes.auth as auth_routes
from app.middleware.auth import ACCESS_TOKEN_COOKIE


class _Res:
    def __init__(self, data):
        self.data = data


class _Table:
    def __init__(self, name, store):
        self.name, self.store = name, store
        self._cols = "*"
        self._eq = {}
        self._order = []
        self._range = None

    def select(self, cols="*"):
        self._cols = cols
        return self

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def order(self, col):
        self._order.append(col)
        return self

    def range(self, start, end):
        self._range = (start, end)
        return self

    def execute(self):
        rows = [r for r in self.store.get(self.name, [])
                if all(r.get(k) == v for k, v in self._eq.items())]
        for key in reversed(self._order):
            rows.sort(key=lambda row: row[key])
        if self._range:
            start, end = self._range
            rows = rows[start:end + 1]
        if self._cols != "*":
            keep = [c.strip() for c in self._cols.split(",")]
            rows = [{k: v for k, v in r.items() if k in keep} for r in rows]
        return _Res(rows)


class _Client:
    def __init__(self, store):
        self.store = store

    def from_(self, name):
        return _Table(name, self.store)


@pytest.fixture
def client(monkeypatch):
    store = {
        "profiles": [
            {"id": "me", "email": "me@example.com", "subscription_tier": "pro"},
            {"id": "other", "email": "other@example.com", "subscription_tier": "free"},
        ],
        "transcriptions": [
            {"id": "t1", "user_id": "me", "title": "Mine", "transcript": "hello",
             "from_cache": True, "search_vector": "'hello':1"},
            {"id": "t2", "user_id": "other", "title": "Theirs", "transcript": "OTHER_USER_PRIVATE_TEXT"},
        ],
        "assistant_profiles": [{"id": "p1", "user_id": "me", "name": "Mine", "mode": "interview"}],
        "assistant_knowledge": [{"id": "k1", "profile_id": "p1", "section": "about_me", "content": "x"}],
        "knowledge_documents": [
            {"id": f"doc-{i:04}", "user_id": "me", "title": f"Project {i}",
             "filename": f"project-{i}.txt", "tags": ["portfolio"],
             "content": f"My workflow {i}", "pending_content": "Pending replacement",
             "job_token": "INTERNAL_WORKER_TOKEN", "checksum": "INTERNAL_CHECKSUM"}
            for i in range(501)
        ] + [{"id": "private-other", "user_id": "other", "content": "OTHER_PRIVATE_CV"}],
        "assistant_document_links": [
            {"document_id": f"doc-{i:04}", "profile_id": "p1", "user_id": "me", "enabled": True}
            for i in range(501)
        ] + [{"document_id": "private-other", "profile_id": "other-profile", "user_id": "other", "enabled": True}],
        "credit_transactions": [{"id": "c1", "user_id": "me", "delta": -1}],
        "payments": [{"id": "pay1", "user_id": "me", "amount_usd": 9.99}],
        "notifications": [{"id": "n1", "user_id": "me", "title": "hi"}],
        "session_consent_logs": [{"id": "s1", "user_id": "me", "mode": "interview"}],
        "user_webhooks": [{"id": "w1", "user_id": "me", "webhook_url": "https://x.test",
                           "created_at": "2026-01-01"}],
        "api_keys": [{"id": "a1", "user_id": "me", "key_prefix": "sk_live_ab",
                      "key_hash": "SUPER_SECRET_HASH", "created_at": "2026-01-01",
                      "last_used_at": None}],
    }
    monkeypatch.setattr(auth_routes, "get_supabase_client", lambda: _Client(store))
    monkeypatch.setattr(mw, "decode_token", lambda tok: {"sub": "me", "email": "me@example.com"})

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")
    c = TestClient(app)
    c.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    return c


def test_export_returns_only_the_callers_data(client):
    r = client.get("/auth/me/export")
    assert r.status_code == 200
    body = r.json()

    assert body["account_id"] == "me"
    assert body["profile"]["email"] == "me@example.com"

    assert [t["title"] for t in body["transcripts"]] == ["Mine"]   # not the other user's row
    assert "OTHER_USER_PRIVATE_TEXT" not in r.text


def test_export_never_leaks_api_key_hashes(client):
    r = client.get("/auth/me/export")
    keys = r.json()["api_keys"]
    assert keys and keys[0]["key_prefix"] == "sk_live_ab"   # prefix is fine to show
    assert "key_hash" not in keys[0]
    assert "SUPER_SECRET_HASH" not in r.text


def test_export_omits_internal_machinery_from_transcripts(client):
    """The file is meant to be read by a person — no search index or engine
    bookkeeping columns."""
    t = client.get("/auth/me/export").json()["transcripts"][0]
    assert "search_vector" not in t
    assert "from_cache" not in t


def test_export_includes_the_sections_the_policy_promises(client):
    body = client.get("/auth/me/export").json()
    for key in ("profile", "transcripts", "assistant_profiles", "assistant_knowledge",
                "knowledge_documents", "assistant_document_links", "credit_transactions", "payments"):
        assert key in body, f"Privacy Policy promises {key} in the export"
    # knowledge is collected via the user's own profiles, not a user_id column
    assert [k["id"] for k in body["assistant_knowledge"]] == ["k1"]


def test_export_includes_full_library_beyond_one_page_without_leaking_other_users(client):
    response = client.get("/auth/me/export")
    docs = response.json()["knowledge_documents"]
    links = response.json()["assistant_document_links"]
    assert len(docs) == len(links) == 501
    assert docs[-1]["content"] == "My workflow 500"
    assert docs[-1]["pending_content"] == "Pending replacement"
    assert links[-1]["document_id"] == docs[-1]["id"]
    assert all(link["user_id"] == "me" and link["enabled"] for link in links)
    for private_value in ("OTHER_PRIVATE_CV", "other-profile", "INTERNAL_WORKER_TOKEN", "INTERNAL_CHECKSUM"):
        assert private_value not in response.text


def test_export_marks_failed_sections_instead_of_claiming_they_are_empty(client, monkeypatch):
    original = _Table.execute

    def fail_documents(self):
        if self.name == "knowledge_documents":
            raise RuntimeError("Database unavailable")
        return original(self)

    monkeypatch.setattr(_Table, "execute", fail_documents)
    body = client.get("/auth/me/export").json()
    assert body["knowledge_documents"]["error"]
    assert body["profile"]["id"] == "me"
