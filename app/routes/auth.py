"""Auth routes: register, login, logout, me, forgot/reset/change password, delete account."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from pydantic import BaseModel, EmailStr

from app.middleware.auth import require_auth
from app.services.supabase_client import get_supabase_client, get_auth_client
from app.config import settings

router = APIRouter(tags=["auth"])


# ── Request / Response models ──────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    birthdate: str
    gender: str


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
    user: dict
    session: dict | None = None
    access_token: str | None = None
    refresh_token: str | None = None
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
    trial_ends_at: str | None = None
    subscription_ends_at: str | None = None
    ai_cards_used_today: int | None = None
    ai_cards_reset_date: str | None = None
    terms_accepted_at: str | None = None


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


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.post("/register", response_model=AuthResponse)
async def register(body: RegisterRequest):
    """Register a new user. Returns email_confirmation_required=True when confirm-on-signup is enabled."""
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

    # Patch profile regardless of confirmation state
    user_id = result.user.id
    try:
        svc = get_supabase_client()
        trial_value = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        patch_result = svc.from_("profiles").update({
            "full_name": body.full_name,
            "birthdate": body.birthdate,
            "gender": body.gender,
            "subscription_tier": "free",
            "free_credits": 5.0,
            "basic_credits": 0.0,
            "pro_credits": 0.0,
            "trial_ends_at": trial_value,
            "terms_accepted_at": datetime.now(timezone.utc).isoformat(),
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
            access_token=None,
            email_confirmation_required=True,
        )

    session_dict = _session_to_dict(result.session)
    return AuthResponse(
        user=_user_to_dict(result.user),
        session=session_dict,
        access_token=session_dict.get("access_token") if session_dict else None,
        refresh_token=session_dict.get("refresh_token") if session_dict else None,
        email_confirmation_required=False,
    )


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest):
    """Login with email and password."""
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

    session_dict = _session_to_dict(result.session)

    try:
        get_supabase_client().from_("profiles").update(
            {"last_login_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", str(result.user.id)).execute()
    except Exception as e:
        print(f"[auth] Failed to update last_login_at: {e}")

    return AuthResponse(
        user=_user_to_dict(result.user),
        session=session_dict,
        access_token=session_dict.get("access_token") if session_dict else None,
        refresh_token=session_dict.get("refresh_token") if session_dict else None,
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(payload: dict = Depends(require_auth)):
    try:
        get_auth_client().auth.sign_out()
    except Exception as e:
        print(f"[auth] Logout error: {e}")
    return MessageResponse(message="Logged out successfully")


@router.post("/refresh", response_model=AuthResponse)
async def refresh_token(body: RefreshRequest):
    try:
        result = get_auth_client().auth.refresh_session(body.refresh_token)
    except Exception as e:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    
    if result.session is None or result.user is None:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    
    session_dict = _session_to_dict(result.session)
    return AuthResponse(
        user=_user_to_dict(result.user),
        session=session_dict,
        access_token=session_dict.get("access_token") if session_dict else None,
        refresh_token=session_dict.get("refresh_token") if session_dict else None,
    )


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
async def delete_account(payload: dict = Depends(require_auth)):
    """Permanently delete account and all associated data."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        get_supabase_client().auth.admin.delete_user(user_id)
    except Exception as e:
        print(f"[auth] Delete account error: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete account")

    return MessageResponse(message="Account deleted successfully")
