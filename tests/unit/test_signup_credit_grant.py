"""Signup credit grant on /auth/me — regression for the confirmation race.

Production bug (2026-07-10): the grant was gated on the JWT's
`email_confirmed_at` claim, which is not reliably populated on the
access token issued during the email-confirmation redirect exchange
(AuthContext confirm → /auth/refresh). Result: welcome_email_sent=True
but signup_credits_granted=False and 0 credits.

The register handler already withholds the credit until confirmation
(`email_confirmed_now = result.session is not None`), and a user can
only ever call /auth/me with a real session — i.e. post-confirmation.
So the idempotent `signup_credits_granted` flag alone must gate the
grant; the JWT claim must be irrelevant.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.routes.auth as auth_routes
from app.config import settings
from app.middleware.auth import require_auth


class _FakeQuery:
    """Minimal supabase table stub: select returns the canned profile,
    update records what was written and mirrors it into the profile."""

    def __init__(self, store):
        self.store = store
        self._update_payload = None
        self._selecting = False

    def from_(self, table):
        return self

    def select(self, *a, **k):
        self._selecting = True
        return self

    def update(self, payload):
        self._update_payload = payload
        return self

    def eq(self, *a, **k):
        return self

    def execute(self):
        class R:
            data = []

        if self._update_payload is not None:
            self.store["updates"].append(self._update_payload)
            self.store["profile"].update(self._update_payload)
            R.data = [self.store["profile"]]
            self._update_payload = None
        elif self._selecting:
            self._selecting = False
            R.data = [dict(self.store["profile"])]
        return R()


@pytest.fixture
def me_client(monkeypatch):
    store = {
        "profile": {
            "id": "user-race",
            "email": "race@example.com",
            "full_name": "Race User",
            "subscription_tier": "free",
            "free_credits": 0.0,
            "sub_credits": 0.0,
            "addon_credits": 0.0,
            "trial_credits": 0.0,
            "signup_credits_granted": False,
            "welcome_email_sent": True,  # email path already ran (the bug's signature)
        },
        "updates": [],
    }
    fake = _FakeQuery(store)
    monkeypatch.setattr(auth_routes, "get_supabase_client", lambda: fake)

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")

    def make_client(jwt_payload):
        app.dependency_overrides[require_auth] = lambda: jwt_payload
        return TestClient(app)

    return make_client, store


def _assert_granted(response, store):
    assert response.status_code == 200
    assert response.json()["free_credits"] == settings.DAILY_FREE_CREDITS
    grant_updates = [u for u in store["updates"] if "signup_credits_granted" in u]
    # 2026-07-16: the grant now also seeds the 30-credit trial welcome pass.
    assert grant_updates == [{
        "free_credits": settings.DAILY_FREE_CREDITS,
        "trial_credits": settings.TRIAL_CREDITS,
        "signup_credits_granted": True,
    }]
    assert store["profile"]["signup_credits_granted"] is True


def test_grant_fires_without_email_confirmed_at_claim(me_client):
    """The race: token minted during the confirmation redirect exchange has
    no email_confirmed_at claim. The grant must fire anyway."""
    make_client, store = me_client
    client = make_client({"sub": "user-race"})  # no email_confirmed_at
    r = client.get("/auth/me")
    _assert_granted(r, store)


def test_grant_fires_with_email_confirmed_at_claim(me_client):
    """Happy path unchanged: claim present, grant fires."""
    make_client, store = me_client
    client = make_client({"sub": "user-race", "email_confirmed_at": "2026-07-10T00:00:00Z"})
    r = client.get("/auth/me")
    _assert_granted(r, store)


def test_grant_is_idempotent_once_flag_set(me_client):
    """Flag already true → no second grant, credits untouched."""
    make_client, store = me_client
    store["profile"]["signup_credits_granted"] = True
    store["profile"]["free_credits"] = 3.5  # partially spent
    client = make_client({"sub": "user-race"})
    r = client.get("/auth/me")
    assert r.status_code == 200
    assert r.json()["free_credits"] == 3.5
    assert [u for u in store["updates"] if "signup_credits_granted" in u] == []
