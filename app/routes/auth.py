"""Auth routes: 2-step signin/signup, Google OAuth, onboarding, me, passwords, delete."""
import logging
import secrets
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, BackgroundTasks
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, field_validator

from app.middleware.auth import (
    ACCESS_TOKEN_COOKIE,
    REFRESH_TOKEN_COOKIE,
    enforce_browser_origin,
    require_auth,
)
from app.services.supabase_client import get_supabase_client, get_auth_client
from app.services.redis_service import get_redis_client
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip
    if request.client:
        return request.client.host
    return "unknown"


def _is_at_least_13(birthdate_str: str) -> bool:
    try:
        birthdate = datetime.strptime(birthdate_str, "%Y-%m-%d").date()
    except ValueError:
        return False
    today = datetime.now(timezone.utc).date()
    age = today.year - birthdate.year - ((today.month, today.day) < (birthdate.month, birthdate.day))
    return age >= 13


def _check_rate_limit(key_prefix: str, client_ip: str, max_attempts: int, window_seconds: int):
    """Raise 429 if max_attempts already recorded for this IP within window_seconds."""
    attempts_key = f"{key_prefix}:{client_ip}"
    try:
        redis_client = get_redis_client()
        attempts = redis_client.incr(attempts_key)
        if attempts == 1:
            redis_client.expire(attempts_key, window_seconds)
    except Exception:
        # Fail open if Redis is unavailable — auth is still enforced by
        # Supabase. Client creation is lazy, so connection errors surface on
        # the first command (incr), not on get_redis_client().
        return
    if attempts > max_attempts:
        ttl = redis_client.ttl(attempts_key)
        minutes_remaining = max(1, ttl // 60) if ttl > 0 else window_seconds // 60
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {minutes_remaining} minutes."
        )


# Terms acceptance travels through the Google OAuth redirect as an opaque
# Redis key (terms_pending:{state_token}) minted at /signup step 1 and
# consumed exactly once at /auth/callback.
TERMS_PENDING_TTL_SECONDS = 600


# ── Request / Response models ──────────────────────────────────────────────────

class SignupEmailStartRequest(BaseModel):
    email: EmailStr
    terms_accepted: bool

    @field_validator("terms_accepted")
    @classmethod
    def terms_must_be_accepted(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("You must accept the Terms of Service to sign up")
        return v


class SignupStartResponse(BaseModel):
    status: str  # "verification_sent"
    email: str
    state_token: str | None = None


class SigninEmailStartRequest(BaseModel):
    email: EmailStr


class SigninStartResponse(BaseModel):
    status: str  # "ok" | "needs_signup" | "use_google" | "needs_verification"
    email: str
    next: str | None = None


class SigninEmailCompleteRequest(BaseModel):
    email: EmailStr
    password: str


class OnboardingRequest(BaseModel):
    birthdate: str
    full_name: str | None = None
    password: str | None = None
    terms_accepted: bool = True
    # Sent by the browser as Intl.DateTimeFormat().resolvedOptions().timeZone.
    # Optional and never fatal: an old browser or a blocked API must not cost
    # someone their signup, and a missing value simply leaves the UTC default
    # in place for them to correct later.
    timezone: str | None = None

    @field_validator("terms_accepted")
    @classmethod
    def terms_must_be_accepted(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("You must accept the Terms of Service")
        return v


class CallbackRequest(BaseModel):
    code: str | None = None
    refresh_token: str | None = None
    state_token: str | None = None


class GoogleOAuthResponse(BaseModel):
    url: str
    state_token: str | None = None


class LinkGoogleRequest(BaseModel):
    code: str | None = None


class LinkGoogleResponse(BaseModel):
    url: str | None = None
    linked: bool | None = None
    providers: list[str] | None = None


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class RefreshRequest(BaseModel):
    refresh_token: str



class ProfileUpdateRequest(BaseModel):
    full_name: str | None = None
    birthdate: str | None = None
    phone: str | None = None
    # The business's timezone. Validated against the SAME zone database
    # ZoneInfo will use at booking time — a name that stored fine here and
    # raised there would surface as a 500 in the middle of someone's call.
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v):
        # The profile form PUTs its entire state, so an untouched timezone
        # arrives as "". Treating that as a bad value would 422 the whole
        # request and break Save for the name and phone fields too — over a
        # field the user never touched. Empty means "not provided".
        if v is None or not v.strip():
            return None
        from app.services import timezone_service as tzs
        v = v.strip()
        if not tzs.is_valid(v):
            raise ValueError(
                "Unknown timezone. Use an IANA name such as Asia/Dubai or America/New_York."
            )
        return v


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ChangePasswordRequest(BaseModel):
    password: str


class AuthResponse(BaseModel):
    # F-001 Phase 3: tokens live ONLY in the httpOnly cookies — they are never
    # included in the JSON body (a body copy would hand XSS the token back).
    # `authenticated` tells the SPA a session cookie was just set.
    user: dict
    session: dict | None = None  # sanitized: token fields stripped
    authenticated: bool = False
    email_confirmation_required: bool = False


class MessageResponse(BaseModel):
    message: str


# ProfileResponse is shared with /profile/me — single model, no drifting
# copies (app/models/user.py).
from app.models.user import ProfileResponse  # noqa: E402


# ── Helpers ────────────────────────────────────────────────────────────────────

def _user_to_dict(user):
    if user is None:
        return None
    if hasattr(user, "model_dump"):
        return user.model_dump()
    return vars(user)


def _session_to_dict(session):
    if session is None:
        return None
    if hasattr(session, "model_dump"):
        return session.model_dump()
    return vars(session)


# Token-bearing keys stripped from the session dict before it leaves the API.
_SESSION_TOKEN_KEYS = ("access_token", "refresh_token", "provider_token", "provider_refresh_token")


def _sanitize_session(session_dict: dict | None) -> dict | None:
    """Return the session metadata (expiry etc.) with every token removed."""
    if not session_dict:
        return session_dict
    return {k: v for k, v in session_dict.items() if k not in _SESSION_TOKEN_KEYS}


def _set_auth_cookies(response: Response, session_dict: dict | None) -> None:
    """F-001: mirror the Supabase session into httpOnly cookies.

    Phase 3: the cookies are the ONLY place the tokens travel — response
    bodies carry a sanitized session (see _sanitize_session) and an
    `authenticated` flag instead.
    """
    if not session_dict:
        return
    access = session_dict.get("access_token")
    refresh = session_dict.get("refresh_token")
    if access:
        response.set_cookie(
            ACCESS_TOKEN_COOKIE,
            access,
            max_age=int(session_dict.get("expires_in") or 3600),
            httponly=True,
            secure=settings.AUTH_COOKIE_SECURE,
            samesite="strict",
            path="/",
        )
    if refresh:
        response.set_cookie(
            REFRESH_TOKEN_COOKIE,
            refresh,
            max_age=settings.AUTH_REFRESH_COOKIE_MAX_AGE,
            httponly=True,
            secure=settings.AUTH_COOKIE_SECURE,
            samesite="strict",
            path="/auth",  # refresh token only ever travels to /auth/*
        )


def _clear_auth_cookies(response: Response) -> None:
    """Expire both auth cookies (Max-Age=0). Paths must match the set."""
    response.delete_cookie(
        ACCESS_TOKEN_COOKIE, path="/",
        httponly=True, secure=settings.AUTH_COOKIE_SECURE, samesite="strict",
    )
    response.delete_cookie(
        REFRESH_TOKEN_COOKIE, path="/auth",
        httponly=True, secure=settings.AUTH_COOKIE_SECURE, samesite="strict",
    )


def _mint_terms_state() -> str:
    """Mint the single-use state token that proves terms were accepted at /signup."""
    token = secrets.token_urlsafe(32)
    try:
        get_redis_client().set(
            f"terms_pending:{token}", "true", ex=TERMS_PENDING_TTL_SECONDS
        )
    except Exception as e:
        # Fail open for the email flow (which doesn't consume the token);
        # the Google callback fails CLOSED (missing key → 422), so a Redis
        # outage can never become a terms bypass.
        logger.warning(f"[auth] Failed to store terms state token: {e}")
    return token


def _consume_terms_state(token: str | None) -> bool:
    """Atomically redeem the terms state token (single use)."""
    if not token:
        return False
    try:
        value = get_redis_client().getdel(f"terms_pending:{token}")
    except Exception as e:
        logger.warning(f"[auth] Failed to consume terms state token: {e}")
        return False
    return value in (b"true", "true")


def _profile_by(field: str, value: str) -> dict | None:
    result = get_supabase_client().from_("profiles").select("*").eq(field, value).execute()
    if result and result.data:
        return result.data[0]
    return None


def _jwt_provider(payload: dict) -> str:
    return (payload.get("app_metadata") or {}).get("provider", "email")


def _jwt_providers(payload: dict) -> list[str]:
    """ALL linked auth providers from the JWT app_metadata.providers (no I/O).

    A user who signs up with email and later links Google keeps provider=="email"
    but gains "google" in providers — so linked-account UI must read THIS, not the
    singular provider. Falls back to [provider] for tokens minted before the
    providers claim existed. Snapshot-fresh: a just-linked provider appears after
    the next token refresh (<=20 min), which is fine for a profile display.
    """
    app_meta = payload.get("app_metadata") or {}
    providers = app_meta.get("providers")
    if isinstance(providers, list) and providers:
        return [str(p) for p in providers]
    return [app_meta.get("provider", "email")]


def _admin_user_status(user_id: str) -> tuple[list[str], bool]:
    """(identity providers, email confirmed?) for a user, via the GoTrue admin
    API — the same established pattern as change_password/delete_account.
    Fails open to the password step so an admin-API blip can't lock out logins."""
    try:
        res = get_supabase_client().auth.admin.get_user_by_id(user_id)
        user = getattr(res, "user", None)
    except Exception as e:
        logger.warning(f"[auth] admin user lookup failed: {e}")
        user = None
    if user is None:
        return ["email"], True
    app_meta = getattr(user, "app_metadata", None) or {}
    providers = list(app_meta.get("providers") or [])
    if not providers:
        providers = [i.provider for i in (getattr(user, "identities", None) or [])]
    if not providers:
        providers = [app_meta.get("provider", "email")]
    confirmed = bool(getattr(user, "email_confirmed_at", None))
    return providers, confirmed


def _enrich_user_dict(user, profile: dict | None) -> dict:
    """The redesign's AuthResponse user shape: + provider, profile_completed,
    terms_accepted so the SPA can route to /signup/onboarding without a
    second round-trip."""
    user_dict = _user_to_dict(user) or {}
    app_meta = getattr(user, "app_metadata", None) or {}
    user_dict["provider"] = app_meta.get("provider", "email")
    if profile is not None:
        user_dict["profile_completed"] = bool(profile.get("profile_completed"))
        user_dict["terms_accepted"] = bool(profile.get("terms_accepted"))
    return user_dict


def _ensure_profile(user_id: str, email: str | None) -> dict | None:
    """Create the profiles row that the on_auth_user_created trigger should have.

    The trigger (auth.users -> handle_new_user) normally makes this row, but three
    accounts reached 2026-08-11 with a confirmed email, a successful sign-in and no
    profiles row at all — 2026-04-18, 05-04 and 07-08, so intermittent rather than
    one outage. /auth/me answered 404 for them permanently, and since that endpoint
    is what the whole SPA loads first, those people could sign in and then do
    nothing. Self-healing here fixes them on their next visit and any future case,
    without needing to find the trigger's flaky edge first.

    signup_credits_granted is set False deliberately. The column DEFAULTS to true,
    so a bare insert would leave the user on the column-default 5 credits with no
    trial — silently worse off than a normal signup. False lets the existing grant
    block in /auth/me run and hand out the same credits everyone else gets.
    """
    svc = get_supabase_client()
    try:
        inserted = svc.from_("profiles").insert({
            "id": user_id,
            "email": email,
            "signup_credits_granted": False,
        }).execute()
        if inserted and inserted.data:
            logger.warning(
                "[auth] profiles row was MISSING for %s — created it on /me. "
                "The on_auth_user_created trigger did not fire or failed.", user_id)
            return inserted.data[0]
    except Exception as e:
        # Most likely a concurrent request just created it; re-read rather than fail.
        logger.warning("[auth] _ensure_profile insert failed for %s: %s", user_id, e)
    try:
        again = svc.from_("profiles").select("*").eq("id", user_id).execute()
        if again and again.data:
            return again.data[0]
    except Exception as e:
        logger.error("[auth] _ensure_profile re-read failed for %s: %s", user_id, e)
    return None


def _patch_profile(user_id: str, patch: dict, email: str | None = None) -> dict | None:
    """UPDATE the (trigger-created) profiles row; INSERT only if it's missing."""
    svc = get_supabase_client()
    result = svc.from_("profiles").update(patch).eq("id", user_id).execute()
    if result and result.data:
        return result.data[0]
    try:
        insert_payload = {"id": user_id, "email": email, **patch}
        inserted = svc.from_("profiles").insert(insert_payload).execute()
        if inserted and inserted.data:
            return inserted.data[0]
    except Exception as e:
        logger.warning(f"[auth] Profile insert fallback failed: {e}")
    return None


# ── Routes ─────────────────────────────────────────────────────────────────────

# Legacy shims (auth redesign): kept for 1 release, deleted in Phase 8.
# 307 preserves method + body, so pre-redesign clients keep working where the
# request shapes still line up.

@router.post("/register")
async def register_legacy():
    """Legacy /auth/register → the 2-step signup flow."""
    return RedirectResponse(url="/auth/signup/email/start", status_code=307)


@router.post("/login")
async def login_legacy():
    """Legacy /auth/login → the password step of the 2-step signin flow.

    Targets /complete (not /start): /auth/login carried {email, password},
    and its semantic replacement is the password check — a 307 there keeps
    every legacy client logging in unchanged during the transition release.
    """
    return RedirectResponse(url="/auth/signin/email/complete", status_code=307)


# ── Auth redesign: 2-step email signup ─────────────────────────────────────────

@router.post("/signup/email/start", response_model=SignupStartResponse)
async def signup_email_start(request: Request, body: SignupEmailStartRequest):
    """Step 1 of signup: email + terms. Sends the verification email.

    Credits are withheld (signup_credits_granted=False) until the first
    authenticated /auth/me after confirmation — the same race-fixed grant
    path the old /register used. Do not grant here.
    """
    _check_rate_limit("register_attempts", _get_client_ip(request), max_attempts=5, window_seconds=3600)

    if _profile_by("email", body.email):
        raise HTTPException(status_code=409, detail="An account with this email already exists. Try signing in instead.")

    # Supabase requires a password at sign_up; the user picks their real one
    # at /auth/signup/onboarding. Until then the account holds an unguessable
    # placeholder and can only be entered through the verification link.
    placeholder_password = secrets.token_urlsafe(24)
    try:
        result = get_auth_client().auth.sign_up(
            {"email": body.email, "password": placeholder_password}
        )
    except Exception as e:
        error_msg = str(e)
        logger.warning(f"[auth] Signup start error: {error_msg}")
        err_lower = error_msg.lower()
        if any(c in error_msg for c in ["500", "502", "503", "504"]) or "timeout" in err_lower or "connect" in err_lower:
            raise HTTPException(status_code=503, detail="Registration service temporarily unavailable")
        elif any(c in error_msg for c in ["400", "401", "403", "422"]) or "invalid" in err_lower or "already" in err_lower:
            raise HTTPException(status_code=409, detail="An account with this email already exists. Try signing in instead.")
        else:
            raise HTTPException(status_code=502, detail="An unexpected error occurred. Please try again.")

    if result.user is None:
        raise HTTPException(status_code=409, detail="An account with this email already exists. Try signing in instead.")

    now = datetime.now(timezone.utc)
    _patch_profile(str(result.user.id), {
        "terms_accepted": True,
        "terms_accepted_at": now.isoformat(),
        "subscription_tier": "free",
        "free_credits": 0.0,
        "sub_credits": 0.0,
        "addon_credits": 0.0,
        # Trial welcome pass withheld until email confirmation (same
        # race-fixed grant path as free_credits — see /auth/me).
        "trial_credits": 0.0,
        "sub_status": "none",
        "trial_ends_at": (now + timedelta(days=7)).isoformat(),
        "signup_credits_granted": False,
        "profile_completed": False,
    }, email=body.email)

    return SignupStartResponse(
        status="verification_sent",
        email=body.email,
        state_token=_mint_terms_state(),
    )


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification(request: Request, body: ResendVerificationRequest):
    """Resend the signup confirmation email (30s frontend cooldown on top)."""
    _check_rate_limit("resend_verification_attempts", _get_client_ip(request), max_attempts=5, window_seconds=3600)
    try:
        get_auth_client().auth.resend({"type": "signup", "email": body.email})
    except Exception as e:
        logger.warning(f"[auth] Resend verification error: {e}")
    # Uniform response — no email enumeration
    return MessageResponse(message="If the address needs verification, a new email has been sent.")


# ── Auth redesign: 2-step email signin ─────────────────────────────────────────

@router.post("/signin/email/start", response_model=SigninStartResponse)
async def signin_email_start(request: Request, body: SigninEmailStartRequest):
    """Step 1 of signin: email only. Tells the SPA which screen comes next."""
    _check_rate_limit("signin_start_attempts", _get_client_ip(request), max_attempts=10, window_seconds=900)

    profile = _profile_by("email", body.email)
    if not profile:
        return SigninStartResponse(status="needs_signup", email=body.email)

    providers, confirmed = _admin_user_status(str(profile["id"]))
    if "email" not in providers and "google" in providers:
        return SigninStartResponse(status="use_google", email=body.email)
    if not confirmed:
        return SigninStartResponse(status="needs_verification", email=body.email)
    return SigninStartResponse(status="ok", email=body.email, next="/auth/signin/email/complete")


@router.post("/signin/email/complete", response_model=AuthResponse)
async def signin_email_complete(request: Request, body: SigninEmailCompleteRequest, response: Response):
    """Step 2 of signin: email + password. Mints the F-001 cookies."""
    client_ip = _get_client_ip(request)
    _check_rate_limit("login_attempts", client_ip, max_attempts=10, window_seconds=900)
    try:
        result = get_auth_client().auth.sign_in_with_password(
            {"email": body.email, "password": body.password}
        )
    except Exception as e:
        error_msg = str(e)
        logger.warning(f"[auth] Login error: {error_msg}")
        err_lower = error_msg.lower()
        if any(c in error_msg for c in ["500", "502", "503", "504"]) or "timeout" in err_lower or "connect" in err_lower:
            raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable.\nPlease try again in a moment.")
        elif any(c in error_msg for c in ["400", "401", "403", "422"]) or "invalid" in err_lower or "credential" in err_lower:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        else:
            raise HTTPException(status_code=502, detail="An unexpected error occurred. Please try again.")

    if result.user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    try:
        get_redis_client().delete(f"login_attempts:{client_ip}")
    except Exception:
        pass

    session_dict = _session_to_dict(result.session)

    try:
        get_supabase_client().from_("profiles").update(
            {"last_login_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", str(result.user.id)).execute()
    except Exception as e:
        logger.warning(f"[auth] Failed to update last_login_at: {e}")

    # Enrich defensively: a profile-read hiccup must never fail a valid login.
    user_dict = _user_to_dict(result.user)
    try:
        user_dict = _enrich_user_dict(result.user, _profile_by("id", str(result.user.id)))
    except Exception as e:
        logger.warning(f"[auth] Login enrichment skipped: {e}")

    _set_auth_cookies(response, session_dict)
    return AuthResponse(
        user=user_dict,
        session=_sanitize_session(session_dict),
        authenticated=bool(session_dict),
    )


# ── Auth redesign: Google OAuth ────────────────────────────────────────────────

@router.get("/google", response_model=GoogleOAuthResponse)
async def google_oauth_url(flow: str = "signin", terms_accepted: bool = False):
    """Return the Supabase OAuth URL for Google. Signup requires terms first."""
    if flow == "signup" and not terms_accepted:
        raise HTTPException(status_code=422, detail="You must accept the Terms of Service to sign up")
    try:
        result = get_auth_client().auth.sign_in_with_oauth({
            "provider": "google",
            "options": {"redirect_to": f"{settings.FRONTEND_URL}/auth/callback"},
        })
    except Exception as e:
        logger.warning(f"[auth] Google OAuth URL error: {e}")
        raise HTTPException(status_code=503, detail="Google sign-in is temporarily unavailable")
    return GoogleOAuthResponse(
        url=result.url,
        state_token=_mint_terms_state() if terms_accepted else None,
    )


@router.post("/callback")
async def auth_callback(body: CallbackRequest, response: Response):
    """Complete an OAuth (or email-verification) redirect: exchange the code
    or hash refresh_token for a session, gate NEW Google users on the terms
    state token, patch the trigger-created profile, and mint the F-001 cookies.
    """
    if not body.code and not body.refresh_token:
        raise HTTPException(status_code=422, detail="code or refresh_token is required")

    try:
        client = get_auth_client()
        if body.code:
            result = client.auth.exchange_code_for_session({"auth_code": body.code})
        else:
            result = client.auth.refresh_session(body.refresh_token)
    except Exception as e:
        logger.warning(f"[auth] Callback exchange error: {e}")
        raise HTTPException(status_code=401, detail="Could not complete sign-in. Please try again.")

    if result.user is None or result.session is None:
        raise HTTPException(status_code=401, detail="Could not complete sign-in. Please try again.")

    user = result.user
    user_id = str(user.id)
    email = getattr(user, "email", None)
    provider = (getattr(user, "app_metadata", None) or {}).get("provider", "email")

    # A different account already owns this email → prompt to link instead of
    # silently creating a parallel identity. No cookies are minted here.
    if email:
        dup = get_supabase_client().from_("profiles").select("id").eq("email", email).execute()
        if dup and dup.data and any(str(r.get("id")) != user_id for r in dup.data):
            return {"action": "link_required", "email": email}

    profile = _profile_by("id", user_id)
    is_new = not (profile and profile.get("terms_accepted") is True)

    if is_new:
        # Google signups must present the terms state minted at /signup step 1.
        # (Email signups recorded terms directly at /signup/email/start.)
        if provider != "email" and not _consume_terms_state(body.state_token):
            raise HTTPException(
                status_code=422,
                detail="Terms acceptance required. Please restart sign-up from the signup page.",
            )
        now = datetime.now(timezone.utc)
        # OAuth emails arrive verified, so the signup credits are granted here —
        # the same amount and trial the old /register granted on a confirmed
        # email. The /auth/me grant (race fix) stays untouched as the email path.
        email_verified = provider != "email" or bool(getattr(user, "email_confirmed_at", None))
        user_meta = getattr(user, "user_metadata", None) or {}
        patch = {
            "terms_accepted": True,
            "terms_accepted_at": now.isoformat(),
            "subscription_tier": "free",
            "free_credits": settings.DAILY_FREE_CREDITS if email_verified else 0.0,
            "sub_credits": 0.0,
            "addon_credits": 0.0,
            # 7-day welcome pass (all services) — granted only once verified.
            "trial_credits": settings.TRIAL_CREDITS if email_verified else 0.0,
            "sub_status": "none",
            "trial_ends_at": (now + timedelta(days=7)).isoformat(),
            "signup_credits_granted": email_verified,
            "profile_completed": False,
        }
        full_name = user_meta.get("full_name") or user_meta.get("name")
        if full_name and not (profile or {}).get("full_name"):
            patch["full_name"] = full_name
        profile = _patch_profile(user_id, patch, email=email) or {**(profile or {}), **patch}
    else:
        try:
            get_supabase_client().from_("profiles").update(
                {"last_login_at": datetime.now(timezone.utc).isoformat()}
            ).eq("id", user_id).execute()
        except Exception as e:
            logger.warning(f"[auth] Failed to update last_login_at: {e}")

    session_dict = _session_to_dict(result.session)
    _set_auth_cookies(response, session_dict)
    return AuthResponse(
        user=_enrich_user_dict(user, profile),
        session=_sanitize_session(session_dict),
        authenticated=bool(session_dict),
    )


# ── Auth redesign: onboarding + account linking ────────────────────────────────

@router.post("/signup/onboarding", response_model=ProfileResponse)
async def signup_onboarding(body: OnboardingRequest, payload: dict = Depends(require_auth)):
    """Post-signup collection: birthdate for everyone; name + real password for
    email users. Flips profile_completed — the SPA route guard keys off it."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    if not _is_at_least_13(body.birthdate):
        raise HTTPException(status_code=422, detail="You must be at least 13 years old to use SoundInked")

    provider = _jwt_provider(payload)
    if provider == "email":
        if not body.full_name or not body.password:
            raise HTTPException(status_code=422, detail="Full name and password are required")
        if len(body.password) < 8:
            raise HTTPException(status_code=422, detail="Password must be at least 8 characters")
        try:
            get_supabase_client().auth.admin.update_user_by_id(
                user_id, {"password": body.password}
            )
        except Exception as e:
            logger.warning(f"[auth] Onboarding password set error: {e}")
            raise HTTPException(status_code=500, detail="Failed to set password")

    patch = {
        "birthdate": body.birthdate,
        "terms_accepted": True,
        "profile_completed": True,
    }
    if body.full_name:
        patch["full_name"] = body.full_name.strip()

    # The browser's own zone, which is right far more often than UTC is. Only
    # applied when it validates, and stamped as `browser` so a later Cal.com
    # sync — or the owner — still outranks it.
    if body.timezone:
        from app.services import timezone_service as tzs
        if tzs.is_valid(body.timezone):
            patch["timezone"] = body.timezone.strip()
            patch["timezone_source"] = tzs.SOURCE_BROWSER
        else:
            logger.info(f"[auth] ignoring unusable signup timezone {body.timezone!r}")

    result = get_supabase_client().from_("profiles").update(patch).eq("id", user_id).execute()
    if not result or not result.data:
        raise HTTPException(status_code=404, detail="Profile not found")
    profile = result.data[0]
    profile["provider"] = provider
    return ProfileResponse(**profile)


@router.post("/link/google", response_model=LinkGoogleResponse)
async def link_google(request: Request, body: LinkGoogleRequest, payload: dict = Depends(require_auth)):
    """Link a Google identity to the signed-in account (Settings → Linked
    accounts). Without a code: returns the consent URL to start the link.
    With a code (post-consent): reports the resulting provider list."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    if body.code is None:
        try:
            client = get_auth_client()
            access = request.cookies.get(ACCESS_TOKEN_COOKIE)
            refresh = request.cookies.get(REFRESH_TOKEN_COOKIE)
            if access and refresh:
                try:
                    client.auth.set_session(access, refresh)
                except Exception as e:
                    logger.warning(f"[auth] link set_session failed: {e}")
            result = client.auth.link_identity({
                "provider": "google",
                "options": {"redirect_to": f"{settings.FRONTEND_URL}/auth/callback?link=1"},
            })
        except Exception as e:
            logger.warning(f"[auth] link_identity error: {e}")
            raise HTTPException(status_code=503, detail="Account linking is temporarily unavailable")
        return LinkGoogleResponse(url=result.url)

    providers, _ = _admin_user_status(user_id)
    return LinkGoogleResponse(linked="google" in providers, providers=providers)


@router.post("/logout", response_model=MessageResponse)
async def logout(response: Response, payload: dict = Depends(require_auth)):
    try:
        get_auth_client().auth.sign_out()
    except Exception as e:
        logger.warning(f"[auth] Logout error: {e}")
    _clear_auth_cookies(response)
    return MessageResponse(message="Logged out successfully")


@router.post("/refresh", response_model=AuthResponse)
async def refresh_token(request: Request, response: Response, body: RefreshRequest | None = None):
    # F-001 seam: token from the JSON body (legacy localStorage frontend) or,
    # failing that, from the httpOnly si_refresh cookie (cookie frontend sends
    # a bare POST — the cookie rides automatically, Path=/auth).
    raw_refresh = (body.refresh_token if body else None) or request.cookies.get(REFRESH_TOKEN_COOKIE)
    if not raw_refresh:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    try:
        result = get_auth_client().auth.refresh_session(raw_refresh)
    except Exception as e:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")

    if result.session is None or result.user is None:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")

    session_dict = _session_to_dict(result.session)
    _set_auth_cookies(response, session_dict)
    return AuthResponse(
        user=_user_to_dict(result.user),
        session=_sanitize_session(session_dict),
        authenticated=bool(session_dict),
    )


class WsTicketResponse(BaseModel):
    ticket: str
    expires_in: int


@router.post(
    "/ws-ticket",
    response_model=WsTicketResponse,
    dependencies=[Depends(enforce_browser_origin)],
)
async def ws_ticket(payload: dict = Depends(require_auth)):
    """F-001: mint a single-use, 30s WebSocket auth ticket for the caller.

    The SPA calls this (cookie-authenticated) right before opening a WS and
    passes the ticket as ?ticket= — httpOnly cookies can't ride a WS URL and
    JWTs in query strings end up in access logs; tickets solve both.
    """
    from app.services.ws_ticket_service import WS_TICKET_TTL_SECONDS, mint_ws_ticket

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    try:
        ticket = mint_ws_ticket(user_id)
    except Exception:
        raise HTTPException(status_code=503, detail="Ticket service unavailable. Please retry.")
    return WsTicketResponse(ticket=ticket, expires_in=WS_TICKET_TTL_SECONDS)


@router.get("/me", response_model=ProfileResponse)
async def me(background_tasks: BackgroundTasks, payload: dict = Depends(require_auth)):
    """Get profile. Fires welcome email on first authenticated load after confirmation."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    result = get_supabase_client().from_("profiles").select("*").eq("id", user_id).execute()
    if not result or not result.data:
        # A 404 here used to be terminal: the SPA loads /auth/me first, so a user
        # whose profiles row was never created could sign in and then use nothing,
        # forever. Create it instead — see _ensure_profile.
        profile = _ensure_profile(user_id, payload.get("email"))
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
    else:
        profile = result.data[0]

    # Grant the signup free-credit trial once, on the first authenticated /me.
    # Confirmation gating already happened at register time (credits withheld
    # unless Supabase returned a session), and reaching /me at all requires a
    # real session — i.e. a confirmed email. Do NOT also gate on the JWT's
    # email_confirmed_at claim: the token minted during the confirmation
    # redirect exchange doesn't reliably carry it, which silently skipped the
    # grant (welcome_email_sent=True but 0 credits — 2026-07-10 prod bug).
    if not profile.get("signup_credits_granted", True):
        try:
            get_supabase_client().from_("profiles").update({
                "free_credits": settings.DAILY_FREE_CREDITS,
                # 7-day welcome pass: 30 credits, spendable on ALL services
                # while trial_ends_at is in the future.
                "trial_credits": settings.TRIAL_CREDITS,
                "signup_credits_granted": True,
            }).eq("id", user_id).execute()
            profile["free_credits"] = settings.DAILY_FREE_CREDITS
            profile["trial_credits"] = settings.TRIAL_CREDITS
        except Exception as e:
            logger.warning(f"[auth] Failed to grant signup credits: {e}")

    # Send welcome email once — on the first authenticated /me call
    if not profile.get("welcome_email_sent", True):
        email = profile.get("email") or payload.get("email")
        full_name = profile.get("full_name", "")
        if email:
            async def _send_and_mark():
                from app.services.email_service import send_welcome_email
                sent = await send_welcome_email(email, full_name)
                if sent:
                    try:
                        get_supabase_client().from_("profiles").update(
                            {"welcome_email_sent": True}
                        ).eq("id", user_id).execute()
                    except Exception as e:
                        logger.warning(f"[auth] Failed to mark welcome_email_sent: {e}")
            background_tasks.add_task(_send_and_mark)

    # /auth/me reads the profiles row DIRECTLY (not via get_user_profile), so run
    # the SAME read-time normalization here — legacy tier map, lazy subscription
    # expiry (+ the one-time 'ended' notice), and trial-credit expiry — BEFORE
    # computing access_summary. This closes the /auth/me drift: a lapsed sub now
    # downgrades + reflects in access_summary on the very next /auth/me instead of
    # lingering until some get_user_profile-backed endpoint runs.
    try:
        from app.services.user_service import normalize_profile_row
        normalize_profile_row(profile, user_id)
    except Exception as e:
        logger.warning(f"[auth] profile normalization failed: {e}")

    # Populate the access summary so the frontend can render upgrade prompts
    # without making one request per gated service. Pure-function, no I/O.
    try:
        from app.services.access_control import user_access_summary
        profile["access_summary"] = user_access_summary(profile)
    except Exception as e:
        # Non-fatal — omit the field rather than failing /auth/me.
        logger.warning(f"[auth] access_summary failed: {e}")
        profile["access_summary"] = None

    # Auth redesign: provider(s) come from the JWT app_metadata (no extra I/O);
    # terms_accepted / profile_completed / created_at ride along from the row.
    profile["provider"] = _jwt_provider(payload)
    profile["providers"] = _jwt_providers(payload)

    return ProfileResponse(**profile)


@router.put("/me", response_model=ProfileResponse)
async def update_me(body: ProfileUpdateRequest, payload: dict = Depends(require_auth)):
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    update_data = {k: v for k, v in body.model_dump().items() if v is not None}
    if not update_data:
        raise HTTPException(status_code=400, detail="No fields provided for update")

    # Timezone does NOT go in with the rest. It is the one field with a
    # precedence rule — Cal.com is the system of record and outranks a manual
    # value — and a plain UPDATE here would write straight past that, silently
    # replacing a connected calendar's timezone with a typed one. So it is
    # handed to record_timezone(), which applies the rule and no-ops when the
    # account has a calendar. Everything else is a straight field edit.
    requested_tz = update_data.pop("timezone", None)
    if requested_tz:
        from app.services.timezone_service import record_timezone, SOURCE_USER
        record_timezone(user_id, requested_tz, SOURCE_USER)
        if not update_data:
            # Timezone was the only thing sent. The write above already
            # happened (or was correctly refused), so return the current row
            # rather than failing the request as "no fields".
            rows = (get_supabase_client().from_("profiles").select("*")
                    .eq("id", user_id).limit(1).execute().data or [])
            if not rows:
                raise HTTPException(status_code=404, detail="Profile not found")
            return ProfileResponse(**{k: v for k, v in rows[0].items()
                                      if k in ProfileResponse.model_fields})

    try:
        result = get_supabase_client().from_("profiles").update(update_data).eq("id", user_id).execute()
        if not result.data:
            raise HTTPException(status_code=404, detail="Profile not found or update failed")
        return ProfileResponse(**result.data[0])
    except Exception as e:
        logger.warning(f"[auth] Update profile error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update profile")


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(body: ForgotPasswordRequest):
    """Trigger a password-reset email via Supabase Auth.

    F-5: the actual send runs in a Celery task, NOT inline. Doing the Supabase
    call here made the response time depend on whether the account existed
    (~680ms difference — a timing oracle for enumeration). We enqueue
    unconditionally with only the (already format-validated) email — no lookup
    on the request path — and return the generic message immediately, so both
    the existing- and nonexistent-email paths respond identically and fast.
    """
    redirect_to = f"{settings.FRONTEND_URL}/reset-password"
    try:
        from app.worker.tasks import send_password_reset_email
        send_password_reset_email.apply_async(args=[body.email, redirect_to], queue="hermes")
    except Exception as e:
        # Broker hiccup: never surface it (that itself could become a signal),
        # and never fall back to an inline send (that would reintroduce the
        # timing leak). The user still gets the generic reply below.
        logger.warning(f"[auth] Failed to enqueue password-reset email: {e}")
    # Always return the same message to avoid email enumeration (content + timing).
    return MessageResponse(message="If an account exists with that email, a reset link has been sent.")


@router.post("/change-password", response_model=MessageResponse)
async def change_password(body: ChangePasswordRequest, payload: dict = Depends(require_auth)):
    """Change password for the authenticated user."""
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        get_supabase_client().auth.admin.update_user_by_id(
            user_id, {"password": body.password}
        )
    except Exception as e:
        logger.warning(f"[auth] Change password error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update password")

    return MessageResponse(message="Password updated successfully")


@router.get("/me/export")
async def export_my_data(payload: dict = Depends(require_auth)):
    """Download everything we hold about this account, as structured JSON.

    Satisfies the access + portability rights promised in the Privacy Policy
    ("Profile -> Download my data"). Strictly own-data: every query is filtered
    by the caller's user_id from the verified JWT — there is no id parameter to
    tamper with.

    Deliberately EXCLUDES secrets that are ours rather than the user's: API key
    hashes and webhook signing material. A user can see that a key exists and
    when it was made, never the hash. Each table is best-effort so one failure
    can't deny the whole export.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    client = get_supabase_client()

    def _rows(table: str, column: str = "user_id", select: str = "*", order=("id",)):
        try:
            # Supabase caps a single response. Exports must also include records
            # beyond that cap, with deterministic ordering between pages.
            rows = []
            while True:
                query = client.from_(table).select(select).eq(column, user_id)
                for key in order:
                    query = query.order(key)
                page = query.range(len(rows), len(rows) + 499).execute().data or []
                rows.extend(page)
                if len(page) < 500:
                    return rows
        except Exception as e:
            logger.warning(f"[auth] export: {table} failed for {user_id}: {e}")
            return {"error": f"Could not export {table}. Contact support@soundinked.com."}

    # Assistant knowledge is keyed by profile, not user — collect via the profiles.
    assistant_profiles = _rows("assistant_profiles")
    knowledge = []
    knowledge_failed = False
    if isinstance(assistant_profiles, list):
        for prof in assistant_profiles:
            try:
                res = client.from_("assistant_knowledge").select("*").eq("profile_id", prof["id"]).execute()
                knowledge.extend(res.data or [])
            except Exception as e:
                logger.warning(f"[auth] export: knowledge for {prof.get('id')} failed: {e}")
                knowledge_failed = True
    else:
        knowledge_failed = True

    profile = _rows("profiles", column="id")

    return {
        "export_generated_at": datetime.now(timezone.utc).isoformat(),
        "account_id": user_id,
        "notice": (
            "This file contains the personal data SoundInked holds for your account. "
            "API key hashes and webhook secrets are intentionally omitted. "
            "Questions: support@soundinked.com"
        ),
        "profile": profile[0] if isinstance(profile, list) and profile else profile,
        # Explicit column list: keeps internal machinery (search index, engine
        # bookkeeping) out of a file a person is meant to read.
        "transcripts": _rows(
            "transcriptions",
            select=(
                "id,task_id,title,source_name,source_type,source_url,transcript,"
                "content_type,status,created_at,completed_at,duration_seconds,"
                "credits_cost,source_language,source_language_code,coach_mode,"
                "coach_qa,created_via"
            ),
        ),
        "assistant_profiles": assistant_profiles,
        "assistant_knowledge": knowledge if not knowledge_failed else {
            "error": "Could not export all assistant knowledge. Contact support@soundinked.com.",
            "exported_rows": knowledge,
        },
        # Full source text (including a staged replacement) is the user's data.
        # Search chunks duplicate that text; checksums and worker tokens are
        # internal machinery, so none are needed in the portable export.
        "knowledge_documents": _rows(
            "knowledge_documents",
            select=(
                "id,user_id,title,filename,tags,content,pending_content,revision,"
                "status,error_code,created_at,updated_at"
            ),
        ),
        "assistant_document_links": _rows(
            "assistant_document_links",
            select="document_id,profile_id,user_id,enabled",
            order=("document_id", "profile_id"),
        ),
        "private_chat_charges": _rows(
            'private_chat_charges',
            select='session_id,user_id,period,tier,credits,created_at',
            order=('session_id',),
        ),
        "credit_transactions": _rows("credit_transactions"),
        "payments": _rows("payments"),
        "notifications": _rows("notifications"),
        "recording_consent_logs": _rows("session_consent_logs"),
        "webhook_settings": _rows("user_webhooks", select="id,user_id,webhook_url,created_at"),
        "api_keys": _rows("api_keys", select="id,user_id,key_prefix,created_at,last_used_at"),
    }


@router.delete("/me", response_model=MessageResponse)
async def delete_account(response: Response, payload: dict = Depends(require_auth)):
    """Permanently delete account and all associated data."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        get_supabase_client().auth.admin.delete_user(user_id)
    except Exception as e:
        logger.warning(f"[auth] Delete account error: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete account")

    # The deleted user's access JWT would otherwise stay valid in the cookie
    # until natural expiry (up to 1h) — expire both cookies with the account.
    _clear_auth_cookies(response)
    return MessageResponse(message="Account deleted successfully")
