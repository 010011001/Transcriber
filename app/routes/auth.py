"""Auth routes: register, login, logout, me, forgot/reset/change password, delete account."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, BackgroundTasks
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


# ── Request / Response models ──────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    birthdate: str
    gender: str

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str



class ProfileUpdateRequest(BaseModel):
    full_name: str | None = None
    birthdate: str | None = None
    gender: str | None = None
    phone: str | None = None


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


class ProfileResponse(BaseModel):
    id: str
    email: str | None = None
    full_name: str | None = None
    avatar_url: str | None = None
    birthdate: str | None = None
    gender: str | None = None
    subscription_tier: str | None = None
    free_credits: float | None = None
    basic_credits: float | None = None
    pro_credits: float | None = None
    last_reset_date: str | None = None
    trial_ends_at: str | None = None  # only the free trial has an expiry
    ai_cards_used_today: int | None = None
    ai_cards_reset_date: str | None = None
    terms_accepted_at: str | None = None
    # {service_name: bool} for every gated service — populated by /auth/me
    # and /profile/me so the frontend can render upgrade prompts without
    # making one request per service. See app.services.access_control.
    access_summary: dict | None = None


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


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.post("/register", response_model=AuthResponse)
async def register(request: Request, body: RegisterRequest, response: Response):
    """Register a new user. Returns email_confirmation_required=True when confirm-on-signup is enabled."""
    _check_rate_limit("register_attempts", _get_client_ip(request), max_attempts=5, window_seconds=3600)

    if not _is_at_least_13(body.birthdate):
        raise HTTPException(status_code=400, detail="You must be at least 13 years old to register")

    try:
        result = get_auth_client().auth.sign_up(
            {
                "email": body.email,
                "password": body.password,
                "options": {
                    "data": {
                        "full_name": body.full_name,
                        "birthdate": body.birthdate,
                        "gender": body.gender,
                    }
                },
            }
        )
    except Exception as e:
        error_msg = str(e)
        print(f"[auth] Registration error: {error_msg}")
        err_lower = error_msg.lower()
        if any(c in error_msg for c in ["500", "502", "503", "504"]) or "timeout" in err_lower or "connect" in err_lower:
            raise HTTPException(status_code=503, detail="Registration service temporarily unavailable")
        elif any(c in error_msg for c in ["400", "401", "403", "422"]) or "invalid" in err_lower or "already" in err_lower:
            raise HTTPException(status_code=400, detail="Email already exists or invalid registration data")
        else:
            raise HTTPException(status_code=502, detail="An unexpected error occurred. Please try again.")

    if result.user is None:
        raise HTTPException(status_code=400, detail="Email already exists or invalid registration data")

    # Patch profile regardless of confirmation state.
    # Free credits are only granted immediately if Supabase returned a session
    # (i.e. email confirmation is disabled). Otherwise they're withheld until the
    # user's email is confirmed (granted on first /auth/me call after that).
    user_id = result.user.id
    email_confirmed_now = result.session is not None
    try:
        svc = get_supabase_client()
        trial_value = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        patch_result = svc.from_("profiles").update({
            "full_name": body.full_name,
            "birthdate": body.birthdate,
            "gender": body.gender,
            "subscription_tier": "free",
            "free_credits": 5.0 if email_confirmed_now else 0.0,
            "basic_credits": 0.0,
            "pro_credits": 0.0,
            "trial_ends_at": trial_value,
            "terms_accepted_at": datetime.now(timezone.utc).isoformat(),
            "signup_credits_granted": email_confirmed_now,
        }).eq("id", str(user_id)).execute()
        import sys
        sys.stderr.write(f"[auth] Profile patch OK for {user_id}, rows={len(patch_result.data or [])}\n")
    except Exception as e:
        import sys
        sys.stderr.write(f"[auth] Profile patch error: {e}\n")

    # If session is None, Supabase requires email confirmation before login
    if result.session is None:
        return AuthResponse(
            user=_user_to_dict(result.user),
            session=None,
            authenticated=False,
            email_confirmation_required=True,
        )

    session_dict = _session_to_dict(result.session)
    _set_auth_cookies(response, session_dict)
    return AuthResponse(
        user=_user_to_dict(result.user),
        session=_sanitize_session(session_dict),
        authenticated=bool(session_dict),
        email_confirmation_required=False,
    )


@router.post("/login", response_model=AuthResponse)
async def login(request: Request, body: LoginRequest, response: Response):
    """Login with email and password."""
    client_ip = _get_client_ip(request)
    _check_rate_limit("login_attempts", client_ip, max_attempts=10, window_seconds=900)
    try:
        result = get_auth_client().auth.sign_in_with_password(
            {"email": body.email, "password": body.password}
        )
    except Exception as e:
        error_msg = str(e)
        print(f"[auth] Login error: {error_msg}")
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
        print(f"[auth] Failed to update last_login_at: {e}")

    _set_auth_cookies(response, session_dict)
    return AuthResponse(
        user=_user_to_dict(result.user),
        session=_sanitize_session(session_dict),
        authenticated=bool(session_dict),
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(response: Response, payload: dict = Depends(require_auth)):
    try:
        get_auth_client().auth.sign_out()
    except Exception as e:
        print(f"[auth] Logout error: {e}")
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
        raise HTTPException(status_code=404, detail="Profile not found")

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
                "free_credits": 5.0,
                "signup_credits_granted": True,
            }).eq("id", user_id).execute()
            profile["free_credits"] = 5.0
        except Exception as e:
            print(f"[auth] Failed to grant signup credits: {e}")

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
                        print(f"[auth] Failed to mark welcome_email_sent: {e}")
            background_tasks.add_task(_send_and_mark)

    # Populate the access summary so the frontend can render upgrade prompts
    # without making one request per gated service. Pure-function, no I/O.
    try:
        from app.services.access_control import user_access_summary
        profile["access_summary"] = user_access_summary(profile)
    except Exception as e:
        # Non-fatal — omit the field rather than failing /auth/me.
        print(f"[auth] access_summary failed: {e}")
        profile["access_summary"] = None

    return ProfileResponse(**profile)


@router.put("/me", response_model=ProfileResponse)
async def update_me(body: ProfileUpdateRequest, payload: dict = Depends(require_auth)):
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    update_data = {k: v for k, v in body.model_dump().items() if v is not None}
    if not update_data:
        raise HTTPException(status_code=400, detail="No fields provided for update")

    try:
        result = get_supabase_client().from_("profiles").update(update_data).eq("id", user_id).execute()
        if not result.data:
            raise HTTPException(status_code=404, detail="Profile not found or update failed")
        return ProfileResponse(**result.data[0])
    except Exception as e:
        print(f"[auth] Update profile error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update profile")


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(body: ForgotPasswordRequest):
    """Send a password reset email via Supabase Auth."""
    try:
        get_auth_client().auth.reset_password_for_email(
            body.email,
            {"redirect_to": f"{settings.FRONTEND_URL}/reset-password"},
        )
    except Exception as e:
        print(f"[auth] Forgot password error: {e}")
    # Always return success to avoid email enumeration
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
        print(f"[auth] Change password error: {e}")
        raise HTTPException(status_code=500, detail="Failed to update password")

    return MessageResponse(message="Password updated successfully")


@router.delete("/me", response_model=MessageResponse)
async def delete_account(response: Response, payload: dict = Depends(require_auth)):
    """Permanently delete account and all associated data."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        get_supabase_client().auth.admin.delete_user(user_id)
    except Exception as e:
        print(f"[auth] Delete account error: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete account")

    # The deleted user's access JWT would otherwise stay valid in the cookie
    # until natural expiry (up to 1h) — expire both cookies with the account.
    _clear_auth_cookies(response)
    return MessageResponse(message="Account deleted successfully")
