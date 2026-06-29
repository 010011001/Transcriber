"""F-010 guard: /api/payments/verify/{id} must NOT leak the raw Dodo upstream
error. F-009 guard: state-changing payment routes enforce a browser Origin check.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.routes.payments as payments
from app.routes.payments import router as payments_router
from app.middleware.auth import require_auth, enforce_browser_origin


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}
    # Real enforce_browser_origin kept (we want to exercise it for F-009).
    app.include_router(payments_router, prefix="/api/payments")
    return TestClient(app)


# ── F-010: upstream Dodo error is sanitized, never echoed to the client ──

def test_verify_payment_sanitizes_upstream_error(client, monkeypatch):
    """When Dodo retrieve() raises (e.g. 404), the response must contain a generic
    message — NOT the raw upstream string with provider name / 'code' / quoted JSON."""
    leaky = "Error code: 404 - {'code': 'NOT_FOUND', 'message': 'No such payment'}"

    class _FakePayments:
        def retrieve(self, _pid):
            raise RuntimeError(leaky)

    monkeypatch.setattr(payments.dodo, "payments", _FakePayments(), raising=True)

    resp = client.get("/api/payments/verify/some-id")
    body = resp.json()
    detail = body.get("detail", "")

    assert resp.status_code == 404
    assert detail == "Payment record not found or not accessible."
    # No leakage of the upstream string / provider internals.
    assert "code" not in detail
    assert "NOT_FOUND" not in detail
    assert "Error code" not in detail


# ── F-009: checkout (state-changing) enforces browser Origin ──

def test_checkout_rejects_foreign_origin(client):
    resp = client.post(
        "/api/payments/checkout/session",
        headers={"Origin": "https://evil.example"},
        json={},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Forbidden origin"


def test_checkout_allows_known_origin(client):
    """A request from the real SPA origin must pass the Origin gate (it may then
    fail validation/422 on the empty body — the point is it is NOT 403)."""
    resp = client.post(
        "/api/payments/checkout/session",
        headers={"Origin": "https://soundinked.com"},
        json={},
    )
    assert resp.status_code != 403


def test_checkout_allows_missing_origin(client):
    """No Origin header (curl / server-to-server) is allowed by the gate (RFC 6454)."""
    resp = client.post("/api/payments/checkout/session", json={})
    assert resp.status_code != 403
