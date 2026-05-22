"""Auth routes: register, login, logout, me."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr

from app.middleware.auth import require_auth
from app.services.supabase_client import get_supabase_client, get_auth_client

router = APIRouter(tags=["auth"])


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    birthdate: str
    gender: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = None
    birthdate: str | None = None
    gender: str | None = None
    phone: str | None = None


class AuthResponse(BaseModel):
    user: dict
    session: dict | None = None
    access_token: str | None = None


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


@router.post("/register", response_model=AuthResponse)
async def register(body: RegisterRequest):
    """Register a new user with email and password."""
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
        if any(c in error_msg for c in ["500", "502", "503", "504"]) or "timeout" in err_lower or "connect" in err_lower or "network" in err_lower:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Registration service temporarily unavailable"
            )
        elif any(c in error_msg for c in ["400", "401", "403", "422"]) or "invalid" in err_lower or "already" in err_lower:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already exists or invalid registration data"
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="An unexpected error occurred. Please try again."
            )

    if result.user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already exists or invalid registration data",
        )

    # The trigger fires synchronously inside Postgres, so the profile row exists immediately.
    user_id = result.user.id
    try:
        svc = get_supabase_client()
        trial_value = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        update_payload = {
            "full_name": body.full_name,
            "birthdate": body.birthdate,
            "gender": body.gender,
            "subscription_tier": "free",
            "free_credits": 5.0,
            "basic_credits": 0.0,
            "pro_credits": 0.0,
            "trial_ends_at": trial_value,
            "terms_accepted_at": datetime.now(timezone.utc).isoformat(),
        }
        patch_result = svc.from_("profiles").update(update_payload).eq("id", str(user_id)).execute()
        import sys; sys.stderr.write(f"[auth] Profile patch OK for {user_id}: trial_ends_at={trial_value}, rows={len(patch_result.data or [])}\n"); sys.stderr.flush()
    except Exception as e:
        import sys; sys.stderr.write(f"[auth] Profile patch error: {e}\n"); sys.stderr.flush()

    return AuthResponse(
        user=_user_to_dict(result.user),
        session=_session_to_dict(result.session),
        access_token=_session_to_dict(result.session).get("access_token") if result.session else None,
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
        if any(c in error_msg for c in ["500", "502", "503", "504"]) or "timeout" in err_lower or "connect" in err_lower or "network" in err_lower:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service is temporarily unavailable. \n    Please try again in a moment.",
            )
        elif any(c in error_msg for c in ["400", "401", "403", "422"]) or "invalid" in err_lower or "credential" in err_lower:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="An unexpected error occurred. Please try again.",
            )

    if result.user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    session_dict = _session_to_dict(result.session)

    # Update last_login_at timestamp in profiles
    try:
        from datetime import datetime, timezone
        get_supabase_client().from_("profiles").update(
            {"last_login_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", str(result.user.id)).execute()
    except Exception as e:
        print(f"[auth] Failed to update last_login_at: {e}")

    return AuthResponse(
        user=_user_to_dict(result.user),
        session=session_dict,
        access_token=session_dict.get("access_token") if session_dict else None,
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(payload: dict = Depends(require_auth)):
    """Logout the current user (invalidate session)."""
    try:
        get_auth_client().auth.sign_out()
    except Exception as e:
        print(f"[auth] Logout error: {e}")
    return MessageResponse(message="Logged out successfully")


@router.get("/me", response_model=ProfileResponse)
async def me(payload: dict = Depends(require_auth)):
    """Get the current user's profile."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    result = get_supabase_client().from_("profiles").select("*").eq("id", user_id).execute()

    if not result or not result.data:
        raise HTTPException(status_code=404, detail="Profile not found")

    return ProfileResponse(**result.data[0])

@router.put("/me", response_model=ProfileResponse)
async def update_me(body: ProfileUpdateRequest, payload: dict = Depends(require_auth)):
    """Update the current user's profile."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    # Filter out None values to only update provided fields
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
