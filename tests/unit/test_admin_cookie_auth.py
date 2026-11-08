"""F-1: admin JWT lives in an httpOnly cookie, never in localStorage / the body.

Mirrors tests/unit/test_f001_cookie_auth.py (the user-auth equivalent):

  - require_admin_auth reads the JWT from the si_admin_session cookie ONLY;
    the Authorization: Bearer seam is closed.
  - /admin/auth/login sets si_admin_session (httpOnly + Secure + SameSite=Strict,
    Path=/) and returns NO token in the JSON body.
  - /admin/auth/logout expires the cookie (Max-Age=0).
"""
import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import app.routes.admin as admin_routes
import app.middleware.admin_auth as admin_mw
from app.middleware.admin_auth import ADMIN_SESSION_COOKIE, require_admin_auth
from app.middleware.auth import require_auth
from app.config import settings


# ── Helpers ─────────────────────────────────────────────────────────────────────

def _cookie_headers(response, name):
    for h in response.headers.get_list("set-cookie"):
        if h.startswith(f"{name}="):
            return h
    return None


# ── require_admin_auth: cookie only ─────────────────────────────────────────────

@pytest.fixture
def protected_admin_client(monkeypatch):
    # Decode any token to a fixed admin payload so we exercise the *transport*
    # (cookie vs header), not the JWT crypto.
    monkeypatch.setattr(
        admin_mw, "decode_admin_token",
        lambda tok: {"sub": "admin", "email": settings.ADMIN_EMAIL},
    )
    app = FastAPI()

    @app.get("/admin/protected")
    async def protected(admin: dict = Depends(require_admin_auth)):
        return {"email": admin["email"]}

    return TestClient(app)


def test_require_admin_auth_accepts_cookie(protected_admin_client):
    protected_admin_client.cookies.set(ADMIN_SESSION_COOKIE, "tok-c")
    r = protected_admin_client.get("/admin/protected")
    assert r.status_code == 200
    assert r.json()["email"] == settings.ADMIN_EMAIL


def test_require_admin_auth_rejects_bearer(protected_admin_client):
    """The Bearer seam is gone — a header-only request is unauthenticated."""
    r = protected_admin_client.get(
        "/admin/protected", headers={"Authorization": "Bearer tok-b"}
    )
    assert r.status_code == 401


def test_require_admin_auth_neither_is_401(protected_admin_client):
    assert protected_admin_client.get("/admin/protected").status_code == 401


def test_require_admin_auth_rejects_invalid_cookie(monkeypatch):
    def _boom(tok):
        raise jwt.InvalidTokenError("bad")
    monkeypatch.setattr(admin_mw, "decode_admin_token", _boom)
    app = FastAPI()

    @app.get("/admin/protected")
    async def protected(admin: dict = Depends(require_admin_auth)):
        return {"ok": True}

    client = TestClient(app)
    client.cookies.set(ADMIN_SESSION_COOKIE, "garbage")
    assert client.get("/admin/protected").status_code == 401


# ── /admin/auth/login sets the cookie, hides the token ──────────────────────────

@pytest.fixture
def admin_auth_client(monkeypatch, fake_redis):
    # Deterministic admin credentials for the test. ADMIN_JWT_SECRET must be
    # non-empty or create_admin_token's jwt.encode raises InvalidKeyError — CI
    # has no admin/Supabase env, so set it here rather than rely on a local .env.
    monkeypatch.setattr(settings, "ADMIN_JWT_SECRET", "test-admin-secret-key-at-least-32-bytes-long", raising=False)
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "admin@example.com", raising=False)
    monkeypatch.setattr(settings, "ADMIN_USERNAME", "root", raising=False)
    monkeypatch.setattr(admin_routes, "verify_admin_password", lambda pw: pw == "correct-horse")
    # admin.py imported get_redis_client by name — point that reference at the fake.
    monkeypatch.setattr(admin_routes, "get_redis_client", lambda: fake_redis, raising=False)

    app = FastAPI()
    app.include_router(admin_routes.router)

    # Bypass the first-factor user auth: pretend the caller already holds a valid
    # si_access cookie for the admin email.
    async def _fake_user_admin():
        return {"sub": "user-admin", "email": "admin@example.com"}
    app.dependency_overrides[require_auth] = _fake_user_admin

    return TestClient(app)


def test_login_sets_admin_cookie_with_correct_attributes(admin_auth_client):
    r = admin_auth_client.post(
        "/admin/auth/login", json={"username": "root", "password": "correct-horse"}
    )
    assert r.status_code == 200, r.text

    cookie = _cookie_headers(r, ADMIN_SESSION_COOKIE)
    assert cookie, "si_admin_session cookie must be set on login"
    low = cookie.lower()
    assert "httponly" in low
    assert "secure" in low
    assert "samesite=strict" in low
    assert "path=/;" in low or low.rstrip().endswith("path=/")
    # 24h lifetime, matching the JWT exp.
    assert "max-age=86400" in low


def test_login_returns_no_token_in_body(admin_auth_client):
    """The JWT must travel ONLY in the cookie — never the response body."""
    r = admin_auth_client.post(
        "/admin/auth/login", json={"username": "root", "password": "correct-horse"}
    )
    body = r.json()
    assert body.get("authenticated") is True
    assert "access_token" not in body
    # No JWT-looking value anywhere in the body text.
    assert "eyJ" not in r.text


def test_eligibility_only_reports_callers_own_access(admin_auth_client):
    response = admin_auth_client.get('/admin/auth/eligibility')
    assert response.status_code == 200
    assert response.json() == {'allowed': True}
    assert 'admin@example.com' not in response.text
    assert _cookie_headers(response, ADMIN_SESSION_COOKIE) is None


def test_eligibility_denies_another_account_even_if_target_email_is_supplied(monkeypatch):
    monkeypatch.setattr(settings, 'ADMIN_EMAIL', 'operator@example.com')
    app = FastAPI()
    app.include_router(admin_routes.router)
    app.dependency_overrides[require_auth] = lambda: {
        'sub': 'other-account', 'email': 'member@example.com',
        'user_metadata': {'email': 'operator@example.com', 'is_admin': True},
    }
    response = TestClient(app).get('/admin/auth/eligibility?email=operator@example.com')
    assert response.json() == {'allowed': False}


def test_eligibility_requires_user_authentication():
    app = FastAPI()
    app.include_router(admin_routes.router)
    response = TestClient(app).get('/admin/auth/eligibility')
    assert response.status_code == 401


def test_eligibility_is_closed_when_operator_is_unconfigured(monkeypatch):
    monkeypatch.setattr(settings, 'ADMIN_EMAIL', '')
    app = FastAPI()
    app.include_router(admin_routes.router)
    app.dependency_overrides[require_auth] = lambda: {'sub': 'member'}
    assert TestClient(app).get('/admin/auth/eligibility').json() == {'allowed': False}


def test_login_wrong_password_sets_no_cookie(admin_auth_client):
    r = admin_auth_client.post(
        "/admin/auth/login", json={"username": "root", "password": "wrong"}
    )
    assert r.status_code == 401
    assert _cookie_headers(r, ADMIN_SESSION_COOKIE) is None


def test_login_non_admin_user_is_403(monkeypatch, fake_redis):
    """A logged-in NON-admin user can't get an admin cookie."""
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "admin@example.com", raising=False)
    monkeypatch.setattr(settings, "ADMIN_USERNAME", "root", raising=False)
    monkeypatch.setattr(admin_routes, "verify_admin_password", lambda pw: True)
    monkeypatch.setattr(admin_routes, "get_redis_client", lambda: fake_redis, raising=False)

    app = FastAPI()
    app.include_router(admin_routes.router)

    async def _fake_other_user():
        return {"sub": "user-2", "email": "someone@else.com"}
    app.dependency_overrides[require_auth] = _fake_other_user

    client = TestClient(app)
    r = client.post("/admin/auth/login", json={"username": "root", "password": "x"})
    assert r.status_code == 403
    assert _cookie_headers(r, ADMIN_SESSION_COOKIE) is None


# ── /admin/auth/logout expires the cookie ───────────────────────────────────────

def test_logout_expires_admin_cookie(monkeypatch):
    monkeypatch.setattr(
        admin_mw, "decode_admin_token",
        lambda tok: {"sub": "admin", "email": settings.ADMIN_EMAIL},
    )
    app = FastAPI()
    app.include_router(admin_routes.router)
    client = TestClient(app)
    client.cookies.set(ADMIN_SESSION_COOKIE, "tok")

    r = client.post("/admin/auth/logout")
    assert r.status_code == 200

    cookie = _cookie_headers(r, ADMIN_SESSION_COOKIE)
    assert cookie, "logout must emit a Set-Cookie that clears si_admin_session"
    low = cookie.lower()
    assert "max-age=0" in low or "expires=" in low
