"""F-5: /auth/forgot-password sends the reset email OFF the request path.

The route used to call Supabase's reset_password_for_email inline, so the
response time depended on whether the account existed (~680ms delta — a timing
oracle for enumeration). It now enqueues a Celery task and returns immediately.
These assert:
  - the reset email is NOT sent inline (Supabase auth is never touched by the
    request handler)
  - a task is enqueued instead, with only the raw (format-validated) email and
    the reset redirect — no account lookup on the request path
  - the response is byte-identical for an existing vs a nonexistent email
  - a broker failure still yields the generic reply (never surfaced, never an
    inline fallback that would reintroduce the leak)
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.routes.auth as auth_routes


class _RecordingAuth:
    """Fails loudly if the route calls Supabase inline (it must not)."""
    def __init__(self):
        self.reset_calls = []

    @property
    def auth(self):
        outer = self

        class _A:
            def reset_password_for_email(self, email, opts):
                outer.reset_calls.append((email, opts))
        return _A()


@pytest.fixture
def client(monkeypatch, fake_redis):
    recording = _RecordingAuth()
    monkeypatch.setattr(auth_routes, "get_auth_client", lambda: recording)
    monkeypatch.setattr(auth_routes, "get_redis_client", lambda: fake_redis)

    enqueued = []

    class _FakeTask:
        def apply_async(self, args=None, queue=None, **kw):
            enqueued.append({"args": list(args or []), "queue": queue})

    # The route does `from app.worker.tasks import send_password_reset_email`.
    import app.worker.tasks as tasks
    monkeypatch.setattr(tasks, "send_password_reset_email", _FakeTask(), raising=False)

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")
    tc = TestClient(app)
    # Expose the capture lists on the client for the tests.
    tc._recording = recording
    tc._enqueued = enqueued
    return tc


GENERIC = "If an account exists with that email, a reset link has been sent."


def test_forgot_password_enqueues_and_does_not_send_inline(client):
    r = client.post("/auth/forgot-password", json={"email": "exists@example.com"})
    assert r.status_code == 200
    assert r.json()["message"] == GENERIC

    # Nothing sent inline …
    assert client._recording.reset_calls == []
    # … a task was enqueued instead, on the isolated hermes queue, with the
    # raw email + reset redirect and nothing else (no lookup result).
    assert len(client._enqueued) == 1
    job = client._enqueued[0]
    assert job["queue"] == "hermes"
    assert job["args"][0] == "exists@example.com"
    assert job["args"][1].endswith("/reset-password")


def test_forgot_password_identical_for_existing_and_nonexistent(client):
    r1 = client.post("/auth/forgot-password", json={"email": "exists@example.com"})
    r2 = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    # Same status, same body — no content oracle. (Timing parity follows from
    # both paths doing the identical enqueue-and-return with no per-email work.)
    assert r1.status_code == r2.status_code == 200
    assert r1.text == r2.text
    # Both enqueued the same shape of job; neither sent inline.
    assert len(client._enqueued) == 2
    assert client._recording.reset_calls == []


def test_forgot_password_bad_email_is_422_before_any_work(client):
    r = client.post("/auth/forgot-password", json={"email": "not-an-email"})
    assert r.status_code == 422  # EmailStr validation rejects before the handler
    assert client._enqueued == []
    assert client._recording.reset_calls == []


def test_forgot_password_broker_failure_still_generic(monkeypatch, fake_redis):
    # Enqueue raises (broker down) — the user must still get the generic reply,
    # and there must be NO inline Supabase fallback.
    recording = _RecordingAuth()
    monkeypatch.setattr(auth_routes, "get_auth_client", lambda: recording)
    monkeypatch.setattr(auth_routes, "get_redis_client", lambda: fake_redis)

    class _BoomTask:
        def apply_async(self, *a, **k):
            raise RuntimeError("broker unreachable")

    import app.worker.tasks as tasks
    monkeypatch.setattr(tasks, "send_password_reset_email", _BoomTask(), raising=False)

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")
    tc = TestClient(app)

    r = tc.post("/auth/forgot-password", json={"email": "exists@example.com"})
    assert r.status_code == 200
    assert r.json()["message"] == GENERIC
    assert recording.reset_calls == []  # no inline fallback
