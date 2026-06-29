"""F-005 guard: assistant routes validate UUID path params (422, not 500) and
the /profiles/active `mode` query param still rejects bad input with 422.

These exercise the *validation layer* (which runs before the handler body), so we
override require_auth with a fake user and don't need a live Supabase connection —
a malformed UUID / bad mode is rejected by FastAPI before any DB call.
"""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.assistant import router as assistant_router
from app.middleware.auth import require_auth, enforce_browser_origin


@pytest.fixture
def client():
    app = FastAPI()
    # Auth + origin gate satisfied so we reach the param-validation layer.
    app.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}
    app.dependency_overrides[enforce_browser_origin] = lambda: None
    app.include_router(assistant_router)
    return TestClient(app)


# ── F-005: malformed UUID path param → 422 (was 500 "Failed to fetch profile") ──

def test_list_knowledge_malformed_uuid_returns_422(client):
    resp = client.get("/api/assistant/profiles/not-a-uuid/knowledge")
    assert resp.status_code == 422
    # Pydantic v2 validation-error shape.
    assert "detail" in resp.json()


def test_update_profile_malformed_uuid_returns_422(client):
    resp = client.put(
        "/api/assistant/profiles/not-a-uuid",
        json={"name": "x"},
    )
    assert resp.status_code == 422


def test_update_knowledge_malformed_uuid_returns_422(client):
    resp = client.put(
        "/api/assistant/knowledge/not-a-uuid",
        json={"content": "x"},
    )
    assert resp.status_code == 422


def test_valid_uuid_is_not_rejected_at_validation_layer(client):
    """A well-formed (but non-existent) UUID must pass format validation — i.e.
    NOT 422. It will fail later (500/404 because there's no DB here); the point is
    the format gate accepts it, proving 422 above was format-only."""
    valid = str(uuid.uuid4())
    resp = client.get(f"/api/assistant/profiles/{valid}/knowledge")
    assert resp.status_code != 422


# ── F-005 regression: `mode` query param guard still returns 422 for bad input ──

def test_active_profile_bad_mode_returns_422(client):
    resp = client.get("/api/assistant/profiles/active", params={"mode": "bogus"})
    assert resp.status_code == 422


@pytest.mark.parametrize("mode", ["interview", "sales", "discovery"])
def test_active_profile_valid_mode_passes_validation(client, mode):
    """Valid modes must NOT be rejected by the regex (not 422)."""
    resp = client.get("/api/assistant/profiles/active", params={"mode": mode})
    assert resp.status_code != 422
