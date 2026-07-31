"""F-001: httpOnly auth cookies + single-use WS tickets (Phase 3 final state).

  - login/refresh set si_access / si_refresh with the right attributes
  - NO token ever appears in a JSON response body
  - require_auth: cookie only — the Bearer seam is closed
  - /auth/ws-ticket mints; tickets are single-use and TTL-bounded
  - WS handlers accept ?ticket= only; bad tickets and legacy ?token= rejected
  - logout expires both cookies
"""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import app.middleware.auth as mw
import app.routes.auth as auth_routes
from app.middleware.auth import ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE, require_auth
from app.services import ws_ticket_service as wst
from app.config import settings


# ── Fakes ──────────────────────────────────────────────────────────────────────

class _FakeSession:
    def model_dump(self):
        return {
            "access_token": "acc-tok",
            "refresh_token": "ref-tok",
            "expires_in": 3600,
        }


class _FakeUser:
    id = "user-1"

    def model_dump(self):
        return {"id": "user-1", "email": "u@example.com"}


class _FakeAuthResult:
    user = _FakeUser()
    session = _FakeSession()


class _FakeAuthAPI:
    def sign_in_with_password(self, creds):
        return _FakeAuthResult()

    def refresh_session(self, token):
        self.last_refresh_arg = token
        return _FakeAuthResult()

    def sign_out(self):
        pass


class _FakeAuthClient:
    def __init__(self):
        self.auth = _FakeAuthAPI()


class _FakeSupabase:
    def from_(self, table):
        return self

    def update(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def execute(self):
        class R:
            data = []
        return R()


@pytest.fixture
def auth_client(monkeypatch, fake_redis):
    fake_auth = _FakeAuthClient()
    monkeypatch.setattr(auth_routes, "get_auth_client", lambda: fake_auth)
    monkeypatch.setattr(auth_routes, "get_supabase_client", lambda: _FakeSupabase())
    # auth_routes imported get_redis_client by name — patch ITS reference too,
    # or _check_rate_limit hits real Redis (absent in CI → ConnectionError).
    monkeypatch.setattr(auth_routes, "get_redis_client", lambda: fake_redis)
    monkeypatch.setattr(mw, "decode_token", lambda tok: {"sub": "user-1"})

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")
    return TestClient(app), fake_auth


def _cookie_headers(response, name):
    for h in response.headers.get_list("set-cookie"):
        if h.startswith(f"{name}="):
            return h
    return None


# ── Cookies on login / refresh ─────────────────────────────────────────────────

def test_login_sets_both_cookies_with_correct_attributes(auth_client):
    client, _ = auth_client
    r = client.post("/auth/login", json={"email": "u@example.com", "password": "x"})
    assert r.status_code == 200

    access = _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    refresh = _cookie_headers(r, REFRESH_TOKEN_COOKIE)
    assert access and refresh

    low = access.lower()
    assert "httponly" in low and "secure" in low and "samesite=strict" in low
    assert "path=/;" in low or low.endswith("path=/")
    assert "max-age=3600" in low

    low_r = refresh.lower()
    assert "httponly" in low_r and "secure" in low_r and "samesite=strict" in low_r
    assert "path=/auth" in low_r


def test_login_returns_no_tokens_in_body_phase3(auth_client):
    """Phase 3: the cookies are the ONLY place tokens travel."""
    client, _ = auth_client
    r = client.post("/auth/login", json={"email": "u@example.com", "password": "x"})
    body = r.json()
    assert body.get("authenticated") is True
    assert "acc-tok" not in r.text and "ref-tok" not in r.text
    assert body.get("access_token") is None and body.get("refresh_token") is None
    assert (body.get("session") or {}).get("access_token") is None


def test_refresh_accepts_body_token(auth_client):
    client, fake_auth = auth_client
    r = client.post("/auth/refresh", json={"refresh_token": "from-body"})
    assert r.status_code == 200
    assert fake_auth.auth.last_refresh_arg == "from-body"
    assert _cookie_headers(r, ACCESS_TOKEN_COOKIE)


def test_refresh_falls_back_to_cookie_with_bare_post(auth_client):
    client, fake_auth = auth_client
    client.cookies.set(REFRESH_TOKEN_COOKIE, "from-cookie")
    r = client.post("/auth/refresh")
    assert r.status_code == 200
    assert fake_auth.auth.last_refresh_arg == "from-cookie"


def test_refresh_without_any_token_is_401(auth_client):
    client, _ = auth_client
    r = client.post("/auth/refresh")
    assert r.status_code == 401


# ── require_auth dual-read ─────────────────────────────────────────────────────

@pytest.fixture
def protected_client(monkeypatch):
    monkeypatch.setattr(mw, "decode_token", lambda tok: {"sub": f"user-of:{tok}"})
    app = FastAPI()

    @app.get("/protected")
    async def protected(payload: dict = Depends(require_auth)):
        return {"sub": payload["sub"]}

    return TestClient(app)


def test_require_auth_rejects_bearer_phase3(protected_client):
    """Phase 3: the Bearer seam is closed — cookie only."""
    r = protected_client.get("/protected", headers={"Authorization": "Bearer tok-b"})
    assert r.status_code == 401


def test_require_auth_accepts_cookie(protected_client):
    protected_client.cookies.set(ACCESS_TOKEN_COOKIE, "tok-c")
    r = protected_client.get("/protected")
    assert r.status_code == 200
    assert r.json()["sub"] == "user-of:tok-c"


def test_require_auth_cookie_wins_even_with_bearer(protected_client):
    protected_client.cookies.set(ACCESS_TOKEN_COOKIE, "tok-c")
    r = protected_client.get("/protected", headers={"Authorization": "Bearer tok-b"})
    assert r.json()["sub"] == "user-of:tok-c"


def test_require_auth_neither_is_401(protected_client):
    assert protected_client.get("/protected").status_code == 401


# ── WS tickets: service level ──────────────────────────────────────────────────

def test_ticket_mint_redeem_single_use(fake_redis):
    t = wst.mint_ws_ticket("user-9")
    ttl = fake_redis.ttl(f"ws_ticket:{t}")
    assert 0 < ttl <= wst.WS_TICKET_TTL_SECONDS

    assert wst.redeem_ws_ticket(t) == "user-9"
    assert wst.redeem_ws_ticket(t) is None  # single-use: second redemption fails


def test_ticket_unknown_or_empty_is_none(fake_redis):
    assert wst.redeem_ws_ticket("nope") is None
    assert wst.redeem_ws_ticket("") is None


def test_tickets_are_unique_and_opaque(fake_redis):
    a, b = wst.mint_ws_ticket("u"), wst.mint_ws_ticket("u")
    assert a != b and len(a) >= 40 and "u" != a


# ── /auth/ws-ticket endpoint ───────────────────────────────────────────────────

def test_ws_ticket_endpoint_mints_for_cookie_auth(auth_client, fake_redis):
    client, _ = auth_client
    client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = client.post("/auth/ws-ticket")
    assert r.status_code == 200
    body = r.json()
    assert body["expires_in"] == wst.WS_TICKET_TTL_SECONDS
    assert wst.redeem_ws_ticket(body["ticket"]) == "user-1"


def test_ws_ticket_endpoint_rejects_foreign_origin(auth_client):
    client, _ = auth_client
    client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = client.post("/auth/ws-ticket", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_ws_ticket_endpoint_requires_auth(auth_client):
    client, _ = auth_client
    assert client.post("/auth/ws-ticket").status_code == 401


# ── logout expires cookies ─────────────────────────────────────────────────────

def test_logout_expires_both_cookies(auth_client):
    client, _ = auth_client
    client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = client.post("/auth/logout")
    assert r.status_code == 200

    access = _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    refresh = _cookie_headers(r, REFRESH_TOKEN_COOKIE)
    assert access and refresh
    for h in (access, refresh):
        low = h.lower()
        assert "max-age=0" in low or "expires=" in low
    assert "path=/auth" in refresh.lower()


# ── WS handlers accept tickets ─────────────────────────────────────────────────

def _ws_app(module):
    app = FastAPI()
    app.include_router(module.router)
    return TestClient(app)


@pytest.mark.parametrize("modname,path", [
    ("app.routes.live", "/ws/live"),
    ("app.routes.voice_agent", "/ws/voice-agent"),
    ("app.routes.tts_translator_ws", "/ws/tts-translator"),
])
def test_ws_handlers_reject_bad_ticket(fake_redis, modname, path):
    import importlib
    module = importlib.import_module(modname)
    client = _ws_app(module)
    with pytest.raises(Exception):
        with client.websocket_connect(f"{path}?ticket=bogus") as ws:
            ws.receive_text()


class _FakeAAISession:
    """Accept-anything stand-in for AssemblyAIRealtimeSession (no network)."""

    def __init__(self, *a, **k):
        pass

    async def connect(self):
        return True

    async def send_audio(self, data):
        pass

    async def close(self):
        pass


class _FakeKeyPool:
    def acquire_key(self):
        return ("aai-key", "label-1")

    def release_key(self, label):
        pass

    def report_auth_failure(self, label):
        pass


@pytest.mark.parametrize("modname,path", [
    ("app.routes.live", "/ws/live"),
    ("app.routes.voice_agent", "/ws/voice-agent"),
    ("app.routes.tts_translator_ws", "/ws/tts-translator"),
])
def test_ws_handlers_reject_legacy_token_phase3(fake_redis, modname, path):
    """Phase 3: raw JWTs no longer authenticate a WS — only tickets do."""
    import importlib
    module = importlib.import_module(modname)
    client = _ws_app(module)
    with pytest.raises(Exception):
        with client.websocket_connect(f"{path}?token=some-jwt") as ws:
            ws.receive_text()


def test_voice_agent_ws_accepts_valid_ticket(monkeypatch, fake_redis):
    """Full handshake through the ticket path on /ws/voice-agent (heaviest gate)."""
    import app.routes.voice_agent as wsmod
    import app.services.user_service as us
    import app.services.assemblyai_service as aai
    import app.services.assemblyai_key_pool as pool

    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "pro"})
    # Must clear ONE voice block or the WS precheck closes with 4003.
    # Derived from config: the minimum to start a session moved 2 -> 12
    # credits when voice was repriced to GBP 0.03/min (2026-07-31).
    _bal = float(settings.VOICE_AGENT_CREDITS_PER_BLOCK) * 5
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: _bal)
    monkeypatch.setattr(us, "get_available_credits", lambda uid: _bal)
    monkeypatch.setattr(
        us, "consume_transcription_credit",
        lambda uid, amount=1.0, paid_only=False: None,
    )
    monkeypatch.setattr(aai, "AssemblyAIRealtimeSession", _FakeAAISession)
    monkeypatch.setattr(pool, "get_assemblyai_key_pool", lambda: _FakeKeyPool())

    async def fake_persona(profile_id):
        return "You are a test agent."

    monkeypatch.setattr(wsmod.va, "get_persona", fake_persona)

    ticket = wst.mint_ws_ticket("user-1")
    client = _ws_app(wsmod)

    with client.websocket_connect(f"/ws/voice-agent?ticket={ticket}") as ws:
        # Getting past auth means the ticket authenticated us; completing
        # the start handshake proves we reached the session protocol.
        ws.send_json({"type": "start"})
        msg = ws.receive_json()
        assert msg.get("type") in ("ready", "turn_state")
        # Ticket must be consumed by the successful handshake.
        assert wst.redeem_ws_ticket(ticket) is None
