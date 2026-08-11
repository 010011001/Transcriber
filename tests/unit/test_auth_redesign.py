"""Auth redesign: 2-step email signin/signup, Google OAuth callback, onboarding.

Contract (auth-redesign master plan, Phase 3):
  - POST /auth/signup/email/start  — email + terms only; sends verification;
    mints a terms_pending state token; withholds credits (race-fix path reused)
  - POST /auth/signin/email/start  — email only; returns ok | needs_signup |
    use_google | needs_verification
  - POST /auth/signin/email/complete — email + password; mints F-001 cookies
  - GET  /auth/google              — returns the Supabase OAuth URL (+ state token
    when terms were accepted at /signup step 1)
  - POST /auth/callback            — exchanges tokens/code, enforces the
    terms_pending state for NEW Google users, mints cookies, patches profile
  - POST /auth/signup/onboarding   — birthdate (+ name/password for email users),
    flips profile_completed
  - POST /auth/link/google         — account linking for signed-in email users
  - POST /auth/resend-verification — resend the signup confirmation email
  - /auth/register and /auth/login — 307 redirects to the new flow (1 release)
  - GET /auth/me                   — adds profile_completed, terms_accepted, provider
  - gender is gone from every request model (column dropped in migration 17)

Do-not-touch invariants re-asserted here: F-001 cookie attributes, the credit
grant at /auth/me (signup_credits_granted), no tokens in response bodies.
"""
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.middleware.auth as mw
import app.routes.auth as auth_routes
from app.config import settings
from app.middleware.auth import ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE


# ── Fakes ──────────────────────────────────────────────────────────────────────

class _Obj:
    """Attribute bag standing in for supabase-py response objects."""
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _FakeSession:
    def model_dump(self):
        return {
            "access_token": "acc-tok",
            "refresh_token": "ref-tok",
            "expires_in": 3600,
        }


def _make_user(uid="user-1", email="u@example.com", provider="email",
               confirmed=True, providers=None, user_metadata=None):
    providers = providers or [provider]
    user = _Obj(
        id=uid,
        email=email,
        app_metadata={"provider": provider, "providers": providers},
        user_metadata=user_metadata or {},
        email_confirmed_at="2026-01-01T00:00:00+00:00" if confirmed else None,
        identities=[_Obj(provider=p) for p in providers],
    )
    # real supabase-py users are pydantic models — mirror the serializable shape
    user.model_dump = lambda: {
        "id": uid, "email": email,
        "app_metadata": user.app_metadata,
        "email_confirmed_at": user.email_confirmed_at,
    }
    return user


class _FakeAuthResult:
    def __init__(self, user=None, session=None):
        self.user = user
        self.session = session


class _FakeAdminAPI:
    """Shared by the auth-client fake and the service-client fake."""
    def __init__(self):
        self.users = {}
        self.calls = []

    def get_user_by_id(self, uid):
        return _Obj(user=self.users.get(uid))

    def update_user_by_id(self, uid, attrs):
        self.calls.append(("update_user_by_id", uid, attrs))
        return _Obj(user=self.users.get(uid))


class _FakeAuthAPI:
    def __init__(self, admin):
        self.admin = admin
        self.calls = []
        self.oauth_url = "https://accounts.google.com/o/oauth2/v2/auth?fake=1"
        # user handed back by exchange_code_for_session / refresh_session
        self.exchange_user = _make_user()
        self.password_ok = True

    def sign_up(self, creds):
        self.calls.append(("sign_up", creds))
        return _FakeAuthResult(
            user=_make_user(uid="new-user", email=creds["email"], confirmed=False),
            session=None,
        )

    def sign_in_with_password(self, creds):
        self.calls.append(("sign_in_with_password", creds))
        if not self.password_ok:
            raise Exception("400: Invalid login credentials")
        return _FakeAuthResult(user=self.exchange_user, session=_FakeSession())

    def sign_in_with_oauth(self, creds):
        self.calls.append(("sign_in_with_oauth", creds))
        return _Obj(url=self.oauth_url, provider="google")

    def exchange_code_for_session(self, params):
        self.calls.append(("exchange_code_for_session", params))
        return _FakeAuthResult(user=self.exchange_user, session=_FakeSession())

    def refresh_session(self, token):
        self.calls.append(("refresh_session", token))
        return _FakeAuthResult(user=self.exchange_user, session=_FakeSession())

    def set_session(self, access, refresh):
        self.calls.append(("set_session", access, refresh))

    def link_identity(self, creds):
        self.calls.append(("link_identity", creds))
        return _Obj(url=self.oauth_url)

    def resend(self, params):
        self.calls.append(("resend", params))

    def sign_out(self):
        pass


class _FakeAuthClient:
    def __init__(self, admin):
        self.auth = _FakeAuthAPI(admin)


class _FakeQuery:
    def __init__(self, store):
        self._store = store
        self._filters = []
        self._update = None
        self._insert = None

    def select(self, *a, **k):
        return self

    def update(self, data):
        self._update = data
        return self

    def insert(self, data):
        self._insert = data
        return self

    def eq(self, field, value):
        self._filters.append((field, value))
        return self

    def execute(self):
        if self._insert is not None:
            self._store.rows.append(dict(self._insert))
            return _Obj(data=[dict(self._insert)], count=1)
        rows = [r for r in self._store.rows
                if all(r.get(f) == v for f, v in self._filters)]
        if self._update is not None:
            for r in rows:
                r.update(self._update)
            self._store.updates.append((dict(self._filters), dict(self._update)))
        return _Obj(data=rows, count=len(rows))


class _FakeServiceClient:
    """Service-role client fake: profiles table + .auth.admin."""
    def __init__(self, admin):
        self.rows = []
        self.updates = []
        self.auth = _Obj(admin=admin)

    def from_(self, table):
        return _FakeQuery(self)


# ── Fixture ────────────────────────────────────────────────────────────────────

class _Ctx:
    def __init__(self, client, auth, svc, admin, jwt_payload, redis):
        self.client = client
        self.auth = auth          # _FakeAuthAPI
        self.svc = svc            # _FakeServiceClient
        self.admin = admin        # _FakeAdminAPI
        self.jwt = jwt_payload    # mutable dict returned by decode_token
        self.redis = redis


@pytest.fixture
def ctx(monkeypatch, fake_redis):
    admin = _FakeAdminAPI()
    fake_auth = _FakeAuthClient(admin)
    svc = _FakeServiceClient(admin)
    jwt_payload = {"sub": "user-1", "email": "u@example.com",
                   "app_metadata": {"provider": "email"}}

    monkeypatch.setattr(auth_routes, "get_auth_client", lambda: fake_auth)
    monkeypatch.setattr(auth_routes, "get_supabase_client", lambda: svc)
    monkeypatch.setattr(auth_routes, "get_redis_client", lambda: fake_redis)
    monkeypatch.setattr(mw, "decode_token", lambda tok: dict(jwt_payload))

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")
    client = TestClient(app)
    return _Ctx(client, fake_auth.auth, svc, admin, jwt_payload, fake_redis)


def _seed_profile(ctx, uid="user-1", email="u@example.com", **kw):
    row = {
        "id": uid, "email": email, "full_name": "Existing User",
        "birthdate": "1990-01-01", "subscription_tier": "free",
        "free_credits": 5.0, "sub_credits": 0.0, "addon_credits": 0.0, "trial_credits": 0.0,
        "signup_credits_granted": True, "welcome_email_sent": True,
        "terms_accepted": True, "profile_completed": True,
        "terms_accepted_at": "2026-01-01T00:00:00+00:00",
    }
    row.update(kw)
    ctx.svc.rows.append(row)
    return row


def _cookie_headers(response, name):
    for h in response.headers.get_list("set-cookie"):
        if h.startswith(f"{name}="):
            return h
    return None


# ── /auth/signup/email/start ───────────────────────────────────────────────────

def test_signup_email_start_sends_verification(ctx):
    r = ctx.client.post("/auth/signup/email/start",
                        json={"email": "new@example.com", "terms_accepted": True})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "verification_sent"
    assert body["state_token"]
    # the state token gates the Google path at /auth/callback
    assert ctx.redis.get(f"terms_pending:{body['state_token']}") is not None
    # a real Supabase sign_up ran (that's what sends the verification email)
    assert any(c[0] == "sign_up" for c in ctx.auth.calls)
    # credits withheld until first /auth/me after confirmation (race-fix path)
    patch = next(u for f, u in ctx.svc.updates if ("id", "new-user") in f.items())
    assert patch["terms_accepted"] is True
    assert patch["signup_credits_granted"] is False
    assert patch["free_credits"] == 0.0
    assert patch.get("profile_completed") is not True


def test_signup_email_start_without_terms_returns_422(ctx):
    r = ctx.client.post("/auth/signup/email/start",
                        json={"email": "new@example.com", "terms_accepted": False})
    assert r.status_code == 422
    assert not ctx.auth.calls  # no signup attempted


def test_signup_email_start_with_existing_email_returns_409(ctx):
    _seed_profile(ctx)
    r = ctx.client.post("/auth/signup/email/start",
                        json={"email": "u@example.com", "terms_accepted": True})
    assert r.status_code == 409


def test_signup_email_start_rate_limited(ctx):
    for i in range(5):
        r = ctx.client.post("/auth/signup/email/start",
                            json={"email": f"n{i}@example.com", "terms_accepted": True})
        assert r.status_code == 200
    r = ctx.client.post("/auth/signup/email/start",
                        json={"email": "n6@example.com", "terms_accepted": True})
    assert r.status_code == 429


# ── /auth/signin/email/start ───────────────────────────────────────────────────

def test_signin_email_start_for_existing_user_returns_ok(ctx):
    _seed_profile(ctx)
    ctx.admin.users["user-1"] = _make_user()
    r = ctx.client.post("/auth/signin/email/start", json={"email": "u@example.com"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["email"] == "u@example.com"
    assert body["next"] == "/auth/signin/email/complete"


def test_signin_email_start_for_new_email_returns_needs_signup(ctx):
    r = ctx.client.post("/auth/signin/email/start", json={"email": "ghost@example.com"})
    assert r.status_code == 200
    assert r.json()["status"] == "needs_signup"


def test_signin_email_start_for_google_only_user_returns_use_google(ctx):
    _seed_profile(ctx)
    ctx.admin.users["user-1"] = _make_user(provider="google", providers=["google"])
    r = ctx.client.post("/auth/signin/email/start", json={"email": "u@example.com"})
    assert r.status_code == 200
    assert r.json()["status"] == "use_google"


def test_signin_email_start_for_unverified_user_returns_needs_verification(ctx):
    _seed_profile(ctx)
    ctx.admin.users["user-1"] = _make_user(confirmed=False)
    r = ctx.client.post("/auth/signin/email/start", json={"email": "u@example.com"})
    assert r.status_code == 200
    assert r.json()["status"] == "needs_verification"


# ── /auth/signin/email/complete ────────────────────────────────────────────────

def test_signin_email_complete_with_correct_password_returns_cookies(ctx):
    _seed_profile(ctx)
    r = ctx.client.post("/auth/signin/email/complete",
                        json={"email": "u@example.com", "password": "correct"})
    assert r.status_code == 200
    access = _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    refresh = _cookie_headers(r, REFRESH_TOKEN_COOKIE)
    assert access and refresh
    # F-001 attributes preserved exactly
    low = access.lower()
    assert "httponly" in low and "secure" in low and "samesite=strict" in low
    assert "path=/auth" in refresh.lower()
    # Phase-3 invariant: no tokens in the body
    assert "acc-tok" not in r.text and "ref-tok" not in r.text
    body = r.json()
    assert body["authenticated"] is True
    # user dict enriched with the redesign fields
    assert body["user"]["profile_completed"] is True
    assert body["user"]["provider"] == "email"


def test_signin_email_complete_with_wrong_password_returns_401(ctx):
    ctx.auth.password_ok = False
    r = ctx.client.post("/auth/signin/email/complete",
                        json={"email": "u@example.com", "password": "wrong"})
    assert r.status_code == 401


# ── GET /auth/google ───────────────────────────────────────────────────────────

def test_google_url_endpoint_returns_oauth_url_and_state_token(ctx):
    r = ctx.client.get("/auth/google", params={"flow": "signup", "terms_accepted": "true"})
    assert r.status_code == 200
    body = r.json()
    assert body["url"].startswith("https://accounts.google.com/o/oauth2/")
    assert body["state_token"]
    assert ctx.redis.get(f"terms_pending:{body['state_token']}") is not None


def test_google_url_signup_without_terms_returns_422(ctx):
    r = ctx.client.get("/auth/google", params={"flow": "signup"})
    assert r.status_code == 422


def test_google_url_signin_needs_no_terms(ctx):
    r = ctx.client.get("/auth/google", params={"flow": "signin"})
    assert r.status_code == 200
    assert r.json()["url"].startswith("https://accounts.google.com/")


# ── POST /auth/callback ────────────────────────────────────────────────────────

def _state_token(ctx):
    r = ctx.client.get("/auth/google", params={"flow": "signup", "terms_accepted": "true"})
    return r.json()["state_token"]


def test_callback_with_valid_code_mints_cookies(ctx):
    # existing Google user who already accepted terms
    ctx.auth.exchange_user = _make_user(uid="g-user", email="g@example.com",
                                        provider="google", providers=["google"])
    _seed_profile(ctx, uid="g-user", email="g@example.com")
    r = ctx.client.post("/auth/callback", json={"code": "oauth-code"})
    assert r.status_code == 200
    assert _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    assert _cookie_headers(r, REFRESH_TOKEN_COOKIE)
    assert "acc-tok" not in r.text  # no token leaks in body
    assert r.json()["authenticated"] is True


def test_callback_accepts_hash_refresh_token(ctx):
    """Implicit-flow path: the SPA reads tokens from the redirect hash and
    posts the refresh token; the backend mints cookies from a fresh session."""
    ctx.auth.exchange_user = _make_user(uid="g-user", email="g@example.com",
                                        provider="google", providers=["google"])
    _seed_profile(ctx, uid="g-user", email="g@example.com")
    r = ctx.client.post("/auth/callback", json={"refresh_token": "hash-ref-tok"})
    assert r.status_code == 200
    assert _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    assert any(c[0] == "refresh_session" for c in ctx.auth.calls)


def test_callback_without_code_or_refresh_returns_422(ctx):
    r = ctx.client.post("/auth/callback", json={})
    assert r.status_code == 422


def test_callback_with_missing_terms_state_returns_422(ctx):
    # NEW google user (no terms on profile) and no state token → bypass attempt
    ctx.auth.exchange_user = _make_user(uid="g-new", email="gnew@example.com",
                                        provider="google", providers=["google"])
    _seed_profile(ctx, uid="g-new", email="gnew@example.com",
                  terms_accepted=False, profile_completed=False,
                  full_name=None, birthdate=None)
    r = ctx.client.post("/auth/callback", json={"code": "oauth-code"})
    assert r.status_code == 422
    assert not _cookie_headers(r, ACCESS_TOKEN_COOKIE)  # no session minted


def test_callback_for_new_user_creates_profile_with_terms_accepted(ctx):
    token = _state_token(ctx)
    ctx.auth.exchange_user = _make_user(uid="g-new", email="gnew@example.com",
                                        provider="google", providers=["google"],
                                        user_metadata={"full_name": "G New"})
    _seed_profile(ctx, uid="g-new", email="gnew@example.com",
                  terms_accepted=False, profile_completed=False,
                  full_name=None, birthdate=None,
                  free_credits=0.0, signup_credits_granted=True)
    r = ctx.client.post("/auth/callback", json={"code": "oauth-code", "state_token": token})
    assert r.status_code == 200
    patch = next(u for f, u in ctx.svc.updates if ("id", "g-new") in f.items())
    assert patch["terms_accepted"] is True
    # Google emails arrive verified → credits granted right away
    # Daily free pool + the trial welcome pass. BOTH have been re-denominated
    # more than once (free 6 -> 12 -> 20, trial 30 -> 50), so read them from
    # config rather than pinning literals that go stale on every reprice.
    assert patch["free_credits"] == settings.DAILY_FREE_CREDITS
    assert patch["trial_credits"] == settings.TRIAL_CREDITS
    assert patch["signup_credits_granted"] is True
    # onboarding still pending
    assert patch.get("profile_completed") is not True
    body = r.json()
    assert body["user"]["profile_completed"] is False
    assert body["user"]["provider"] == "google"
    # state token is single-use
    assert ctx.redis.get(f"terms_pending:{token}") is None


def test_callback_for_existing_user_preserves_profile_completed(ctx):
    ctx.auth.exchange_user = _make_user(uid="g-user", email="g@example.com",
                                        provider="google", providers=["google"])
    row = _seed_profile(ctx, uid="g-user", email="g@example.com")
    r = ctx.client.post("/auth/callback", json={"code": "oauth-code"})
    assert r.status_code == 200
    assert row["profile_completed"] is True
    assert r.json()["user"]["profile_completed"] is True


def test_callback_with_matching_existing_email_returns_link_required(ctx):
    # a DIFFERENT existing account owns this email → prompt to link, no cookies
    _seed_profile(ctx, uid="old-email-user", email="dup@example.com")
    ctx.auth.exchange_user = _make_user(uid="g-dup", email="dup@example.com",
                                        provider="google", providers=["google"])
    r = ctx.client.post("/auth/callback", json={"code": "oauth-code"})
    assert r.status_code == 200
    assert r.json()["action"] == "link_required"
    assert not _cookie_headers(r, ACCESS_TOKEN_COOKIE)


# ── POST /auth/signup/onboarding ───────────────────────────────────────────────

def test_signup_onboarding_for_google_user_completes_profile(ctx):
    ctx.jwt.update({"sub": "g-user", "app_metadata": {"provider": "google"}})
    row = _seed_profile(ctx, uid="g-user", email="g@example.com",
                        terms_accepted=True, profile_completed=False,
                        full_name=None, birthdate=None)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.post("/auth/signup/onboarding", json={"birthdate": "1990-05-05"})
    assert r.status_code == 200
    assert row["profile_completed"] is True
    assert row["birthdate"] == "1990-05-05"
    # google users never set a password here
    assert not any(c[0] == "update_user_by_id" for c in ctx.admin.calls)


def test_signup_onboarding_for_email_user_sets_password_and_completes(ctx):
    ctx.jwt.update({"sub": "e-user", "app_metadata": {"provider": "email"}})
    row = _seed_profile(ctx, uid="e-user", email="e@example.com",
                        terms_accepted=True, profile_completed=False,
                        full_name=None, birthdate=None)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.post("/auth/signup/onboarding", json={
        "full_name": "Email User", "password": "Str0ngPass!",
        "birthdate": "1990-05-05",
    })
    assert r.status_code == 200
    assert row["profile_completed"] is True
    assert row["full_name"] == "Email User"
    call = next(c for c in ctx.admin.calls if c[0] == "update_user_by_id")
    assert call[1] == "e-user"
    assert call[2]["password"] == "Str0ngPass!"


def test_signup_onboarding_email_user_without_password_returns_422(ctx):
    ctx.jwt.update({"sub": "e-user", "app_metadata": {"provider": "email"}})
    _seed_profile(ctx, uid="e-user", email="e@example.com",
                  terms_accepted=True, profile_completed=False)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.post("/auth/signup/onboarding", json={"birthdate": "1990-05-05"})
    assert r.status_code == 422


def test_signup_onboarding_without_auth_returns_401(ctx):
    r = ctx.client.post("/auth/signup/onboarding", json={"birthdate": "1990-05-05"})
    assert r.status_code == 401


def test_signup_onboarding_for_underage_returns_422(ctx):
    ctx.jwt.update({"sub": "g-user", "app_metadata": {"provider": "google"}})
    _seed_profile(ctx, uid="g-user", email="g@example.com", profile_completed=False)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    today = datetime.now(timezone.utc).date()
    r = ctx.client.post("/auth/signup/onboarding",
                        json={"birthdate": f"{today.year - 10}-01-01"})
    assert r.status_code == 422


# ── POST /auth/link/google ─────────────────────────────────────────────────────

def test_link_google_to_existing_user_works(ctx):
    _seed_profile(ctx)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.post("/auth/link/google", json={})
    assert r.status_code == 200
    assert r.json()["url"].startswith("https://accounts.google.com/")
    assert any(c[0] == "link_identity" for c in ctx.auth.calls)


def test_link_google_without_auth_returns_401(ctx):
    r = ctx.client.post("/auth/link/google", json={})
    assert r.status_code == 401


# ── POST /auth/resend-verification ─────────────────────────────────────────────

def test_resend_verification_returns_200_and_calls_resend(ctx):
    r = ctx.client.post("/auth/resend-verification", json={"email": "new@example.com"})
    assert r.status_code == 200
    assert any(c[0] == "resend" for c in ctx.auth.calls)


# ── GET /auth/me additions ─────────────────────────────────────────────────────

def test_auth_me_includes_profile_completed_and_provider(ctx):
    ctx.jwt.update({"app_metadata": {"provider": "google"}})
    _seed_profile(ctx)
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.get("/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["profile_completed"] is True
    assert body["terms_accepted"] is True
    assert body["provider"] == "google"
    assert "gender" not in body


def test_auth_me_exposes_providers_list_and_created_at(ctx):
    """An email-signup user who later linked Google keeps provider=='email' but
    gains 'google' in providers — the linked-account UI reads providers, so /me
    must expose the full list. created_at drives 'Member since'."""
    ctx.jwt.update({"app_metadata": {"provider": "email", "providers": ["email", "google"]}})
    _seed_profile(ctx, created_at="2026-04-18T13:09:03+00:00")
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.get("/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "email"
    assert body["providers"] == ["email", "google"]
    assert body["created_at"] == "2026-04-18T13:09:03+00:00"


# ── Legacy route redirects (1 release) ─────────────────────────────────────────

def test_register_redirects_to_signup_email_start(ctx):
    r = ctx.client.post("/auth/register", json={"email": "x@example.com"},
                        follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"].endswith("/auth/signup/email/start")


def test_login_redirects_to_signin_email_complete(ctx):
    """Deviation from the plan's /start target, documented in the EOD:
    /auth/login carries {email, password} — its semantic replacement is
    /complete. A 307 preserves method+body, so every legacy client (old SPA
    bundle, the 6 prod verification scripts) keeps logging in."""
    r = ctx.client.post("/auth/login",
                        json={"email": "u@example.com", "password": "x"},
                        follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"].endswith("/auth/signin/email/complete")


def test_login_redirect_preserves_end_to_end_login(ctx):
    """A legacy POST /auth/login must still end in a cookie session."""
    _seed_profile(ctx)
    r = ctx.client.post("/auth/login", json={"email": "u@example.com", "password": "x"})
    assert r.status_code == 200
    assert _cookie_headers(r, ACCESS_TOKEN_COOKIE)
    assert r.json()["authenticated"] is True


# ── gender is gone ─────────────────────────────────────────────────────────────

def test_profile_update_drops_gender(ctx):
    import app.routes.profile as profile_routes
    assert "gender" not in auth_routes.ProfileUpdateRequest.model_fields
    assert "gender" not in profile_routes.ProfileUpdateRequest.model_fields
    assert "gender" not in auth_routes.ProfileResponse.model_fields
    assert "gender" not in profile_routes.ProfileResponse.model_fields
    # a stray legacy payload sending only gender updates nothing → 400
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.put("/auth/me", json={"gender": "other"})
    assert r.status_code == 400


def test_user_service_autocreate_has_no_gender():
    """The gender column is dropped — an INSERT naming it would 500."""
    import inspect
    import app.services.user_service as us
    src = inspect.getsource(us.get_user_profile)
    assert "gender" not in src


# ── /auth/me self-heals a missing profiles row ─────────────────────────────────

def test_me_creates_the_profile_row_when_it_is_missing(ctx):
    """The on_auth_user_created trigger normally makes this row. When it didn't,
    /auth/me used to answer 404 forever — and since the SPA loads /auth/me first,
    those users could sign in and then use nothing at all. Three real accounts
    were in exactly that state (2026-04-18, 05-04, 07-08)."""
    ctx.svc.rows = []                       # no profile exists
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.get("/auth/me")

    assert r.status_code == 200, "a missing profile must be created, not 404'd"
    assert len(ctx.svc.rows) == 1
    assert ctx.svc.rows[0]["id"] == "user-1"


def test_self_healed_profile_still_gets_its_signup_credits(ctx):
    """signup_credits_granted DEFAULTS to true in the database, so inserting a
    bare row would silently leave the user on the column-default credits with no
    trial — worse off than a normal signup for a problem that was our fault.
    Inserting it false lets the existing grant block run."""
    ctx.svc.rows = []
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.get("/auth/me")

    assert r.status_code == 200
    row = ctx.svc.rows[0]
    granted = any("signup_credits_granted" in patch
                  for _f, patch in ctx.svc.updates)
    assert row.get("signup_credits_granted") is False or granted, (
        "a self-healed profile must end up with credits granted, not skipped")


def test_me_still_returns_the_existing_profile_untouched(ctx):
    """Self-healing must not fire when a profile is already there."""
    ctx.svc.rows = [{"id": "user-1", "email": "u@example.com",
                     "signup_credits_granted": True, "welcome_email_sent": True}]
    ctx.client.cookies.set(ACCESS_TOKEN_COOKIE, "tok")
    r = ctx.client.get("/auth/me")

    assert r.status_code == 200
    assert len(ctx.svc.rows) == 1, "must not insert a duplicate profile row"
