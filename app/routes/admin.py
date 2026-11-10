"""Admin routes: authentication, stats, user management."""
import hmac
import time
import redis
from datetime import datetime, timedelta, timezone
from typing import Optional
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, Query
from pydantic import BaseModel, EmailStr

from app.middleware.auth import require_auth  # User authentication
from app.middleware.admin_auth import (  # Admin authentication
    require_admin_auth,
    verify_admin_password,
    ADMIN_SESSION_COOKIE,
)
from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from app.services.groq_key_pool import GroqKeyPool
from app.services.ollama_key_pool import OllamaKeyPool
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

# Admin models
class AdminLoginRequest(BaseModel):
    username: str
    password: str

class AdminAuthResponse(BaseModel):
    # F-1: the admin JWT rides in the httpOnly si_admin_session cookie, never in
    # the body. Mirrors F-001's sanitized login response (an `authenticated`
    # flag, not a token).
    authenticated: bool


class AdminEligibilityResponse(BaseModel):
    allowed: bool

class AdminVerifyResponse(BaseModel):
    valid: bool
    allowed: bool
    email: str = ""

class CreditAdjustmentRequest(BaseModel):
    free_credits: float
    sub_credits: float
    addon_credits: float
    trial_credits: float = 0.0

class UserSuspensionRequest(BaseModel):
    suspended: bool

# Helper functions
# Admin JWT / cookie lifetime. Kept in sync: the JWT `exp` and the cookie
# Max-Age must agree so the browser drops the cookie exactly when the token
# stops verifying server-side.
ADMIN_TOKEN_TTL_HOURS = 24

def create_admin_token(email: str) -> str:
    """Create admin JWT token."""
    import jwt
    payload = {
        "sub": "admin",
        "email": email,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=ADMIN_TOKEN_TTL_HOURS)
    }
    return jwt.encode(payload, settings.ADMIN_JWT_SECRET, algorithm="HS256")


def _set_admin_cookie(response: Response, token: str) -> None:
    """F-1: mirror the admin JWT into an httpOnly cookie (the only place it lives).

    Same attributes as the F-001 user cookies (see app/routes/auth._set_auth_cookies):
    httpOnly + Secure + SameSite=Strict, host-only (no Domain) so it is scoped to
    the API host and travels same-site from the SPA. Path=/ so every /admin/* call
    carries it.
    """
    response.set_cookie(
        ADMIN_SESSION_COOKIE,
        token,
        max_age=ADMIN_TOKEN_TTL_HOURS * 3600,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite="strict",
        path="/",
    )


def _clear_admin_cookie(response: Response) -> None:
    """Expire the admin cookie (Max-Age=0). Attributes must match the set."""
    response.delete_cookie(
        ADMIN_SESSION_COOKIE, path="/",
        httponly=True, secure=settings.AUTH_COOKIE_SECURE, samesite="strict",
    )

def get_client_ip(request: Request) -> str:
    """Extract client IP from request."""
    # Try various headers for IP detection
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip
    if request.client:
        return request.client.host
    return "unknown"

# Admin auth endpoints
@router.get("/auth/eligibility", response_model=AdminEligibilityResponse)
async def admin_eligibility(user_payload: dict = Depends(require_auth)):
    """Tell a signed-in caller only whether their own account may log in.

    Keep the operator's identity in server configuration. This is a UI hint;
    admin_login still independently enforces the account and both credentials.
    """
    email = user_payload.get("email") or ""
    return AdminEligibilityResponse(
        allowed=bool(settings.ADMIN_EMAIL) and hmac.compare_digest(
            email.encode("utf-8"), settings.ADMIN_EMAIL.encode("utf-8"),
        ),
    )


@router.post("/auth/login", response_model=AdminAuthResponse)
async def admin_login(
    request: Request,
    response: Response,
    body: AdminLoginRequest,
    user_payload: dict = Depends(require_auth),  # First layer: user auth
):
    """Admin login with two-factor authentication."""
    client_ip = get_client_ip(request)

    # Redis for lockout tracking
    redis_client = None
    try:
        redis_client = get_redis_client()
    except Exception as e:
        logger.error(f"Redis connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable"
        )

    # Check lockout
    lockout_key = f"admin_lockout:{client_ip}"
    if redis_client.exists(lockout_key):
        ttl = redis_client.ttl(lockout_key)
        minutes_remaining = max(1, ttl // 60)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {minutes_remaining} minutes."
        )

    # Check user is admin
    if user_payload.get("email") != settings.ADMIN_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

    # Check admin credentials (username constant-time, password via bcrypt hash)
    username_ok = hmac.compare_digest(body.username, settings.ADMIN_USERNAME)
    if not (username_ok and verify_admin_password(body.password)):

        # Track failed attempts
        attempts_key = f"admin_attempts:{client_ip}"
        attempts = redis_client.incr(attempts_key)
        redis_client.expire(attempts_key, 900)  # 15 minutes expiry

        if attempts >= 3:
            # Set lockout for 15 minutes
            redis_client.setex(lockout_key, 900, "locked")
            # Reset attempts counter
            redis_client.delete(attempts_key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed attempts. Try again in 15 minutes."
            )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin credentials"
        )

    # Reset attempts on successful login
    attempts_key = f"admin_attempts:{client_ip}"
    redis_client.delete(attempts_key)

    # F-1: mint the admin JWT and hand it back ONLY as an httpOnly cookie.
    token = create_admin_token(settings.ADMIN_EMAIL)
    _set_admin_cookie(response, token)
    return AdminAuthResponse(authenticated=True)

@router.post("/auth/logout")
async def admin_logout(response: Response, admin_payload: dict = Depends(require_admin_auth)):
    """Admin logout. Expires the httpOnly admin cookie (the only session state)."""
    _clear_admin_cookie(response)
    return {"message": "Logged out successfully"}

@router.get("/auth/verify", response_model=AdminVerifyResponse)
async def admin_verify(admin_payload: dict = Depends(require_admin_auth)):
    """Verify admin JWT token and check if user is allowed admin access."""
    from app.config import settings

    email = admin_payload.get("email", "")
    allowed = email == settings.ADMIN_EMAIL

    return AdminVerifyResponse(
        valid=True,
        allowed=allowed,
        email=email,
    )

# Stats endpoints
@router.get("/stats/overview")
async def get_overview_stats(admin_payload: dict = Depends(require_admin_auth)):
    """Command-center overview KPIs (durable sources + live presence + pool alerts)."""
    from app.services.admin_analytics_service import get_overview
    base = get_overview()

    # Augment with total user + all-time transcription counts (durable, cheap).
    try:
        supabase = get_supabase_client()
        total_users = supabase.from_("profiles").select("count").execute()
        base["total_users"] = total_users.data[0]["count"] if total_users.data else 0
        all_time = supabase.from_("transcriptions").select("count").execute()
        base["total_transcriptions_all_time"] = all_time.data[0]["count"] if all_time.data else 0
    except Exception as e:
        logger.error(f"Failed to get overview augment counts: {e}")
        base.setdefault("total_users", 0)
        base.setdefault("total_transcriptions_all_time", 0)

    return base


@router.get("/finance/pnl")
async def finance_pnl(window: str = Query("month"), admin_payload: dict = Depends(require_admin_auth)):
    """Real profit & loss for the given window (today | month | 30d)."""
    from app.services.admin_finance_service import get_pnl
    return get_pnl(window)


@router.get("/finance/trends")
async def finance_trends(days: int = Query(30, ge=1, le=90), admin_payload: dict = Depends(require_admin_auth)):
    """Daily revenue / expenses / profit buckets for charting."""
    from app.services.admin_finance_service import get_trends
    return {"trends": get_trends(days)}

@router.get("/stats/users")
async def get_users_stats(
    page: int = Query(1, ge=1),
    limit: int = Query(10, le=100),
    search: Optional[str] = None,
    admin_payload: dict = Depends(require_admin_auth)
):
    """Get paginated user list with search."""
    try:
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    # Base query
    query = supabase.from_("profiles").select("*")

    # Apply search filter
    if search:
        query = query.ilike("email", f"%{search}%").or_(f"full_name.ilike.%{search}%")

    # Apply pagination
    offset = (page - 1) * limit
    query = query.range(offset, offset + limit - 1)

    try:
        result = query.execute()
        users = result.data if result.data else []

        # Get total count
        count_result = supabase.from_("profiles").select("count").execute()
        total = count_result.data[0]["count"] if count_result.data else 0

        # Enhance with durable transcription stats (single query) + live online flag.
        # Replaces the previous O(users × all-tasks) nested Redis scan.
        from app.services.presence_service import list_online_ids
        online_ids = list_online_ids()
        user_ids = [u["id"] for u in users]
        tx_count = {uid: 0 for uid in user_ids}
        tx_cost = {uid: 0.0 for uid in user_ids}
        if user_ids:
            try:
                tx = supabase.from_("transcriptions").select("user_id,credits_cost").in_("user_id", user_ids).execute()
                for row in (tx.data or []):
                    uid = row.get("user_id")
                    if uid in tx_count:
                        tx_count[uid] += 1
                        tx_cost[uid] += float(row.get("credits_cost") or 0)
            except Exception as e:
                logger.error(f"Failed to get transcription stats: {e}")

        enhanced_users = []
        for user in users:
            uid = user["id"]
            enhanced_users.append({
                "id": uid,
                "email": user.get("email"),
                "full_name": user.get("full_name"),
                "subscription_tier": user.get("subscription_tier", "free"),
                "sub_status": user.get("sub_status", "none"),
                "sub_renews_at": user.get("sub_renews_at"),
                "free_credits": user.get("free_credits", 0.0),
                "sub_credits": user.get("sub_credits", 0.0),
                "addon_credits": user.get("addon_credits", 0.0),
                "trial_credits": user.get("trial_credits", 0.0),
                "total_credits": (
                    (user.get("free_credits") or 0.0) +
                    (user.get("sub_credits") or 0.0) +
                    (user.get("addon_credits") or 0.0) +
                    (user.get("trial_credits") or 0.0)
                ),
                "suspended": user.get("suspended", False),
                "online": uid in online_ids,
                "last_login_at": user.get("last_login_at"),
                "created_at": user.get("created_at"),
                "total_transcriptions": tx_count.get(uid, 0),
                "total_credits_consumed": round(tx_cost.get(uid, 0.0), 2),
            })

        return {
            "users": enhanced_users,
            "total": total,
            "page": page,
            "pages": (total + limit - 1) // limit
        }
    except Exception as e:
        logger.error(f"Failed to get users: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve users"
        )

@router.get("/stats/users/{user_id}")
async def get_user_detail(
    user_id: str,
    admin_payload: dict = Depends(require_admin_auth)
):
    """Get detailed user information."""
    try:
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        # Get user profile
        user_result = supabase.from_("profiles").select("*").eq("id", user_id).execute()
        if not user_result.data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )

        user = user_result.data[0]

        # Get user transcriptions from Redis (per-user index, O(own tasks))
        transcriptions = []
        try:
            from app.services.redis_service import iter_user_task_hashes
            for task_id, fields in iter_user_task_hashes(user_id):
                task = {k: (v if v and v != "None" else None) for k, v in fields.items()}
                transcriptions.append({
                    "task_id": task_id,
                    "source_name": task.get("source_name"),
                    "status": task.get("status"),
                    "from_cache": task.get("from_cache", "false").lower() == "true",
                    "groq_tokens": int(task.get("groq_tokens", 0)) if task.get("groq_tokens") else 0,
                    "duration_seconds": float(task.get("duration_seconds")) if task.get("duration_seconds") else 0.0,
                    "created_at": float(task.get("created_at")) if task.get("created_at") else None,
                    "completed_at": float(task.get("completed_at")) if task.get("completed_at") else None,
                })
        except Exception as e:
            logger.error(f"Failed to get transcriptions for user {user_id}: {e}")

        # Sort by created_at descending
        transcriptions.sort(key=lambda x: x["created_at"] or 0, reverse=True)

        return {
            "user": user,
            "transcriptions": transcriptions
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get user detail: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve user details"
        )

@router.post("/users/{user_id}/credits")
async def adjust_user_credits(
    user_id: str,
    body: CreditAdjustmentRequest,
    admin_payload: dict = Depends(require_admin_auth)
):
    """Manually adjust user credits."""
    try:
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        # Update user credits (2026-07-16 pool model)
        update_data = {
            "free_credits": body.free_credits,
            "sub_credits": body.sub_credits,
            "addon_credits": body.addon_credits,
            "trial_credits": body.trial_credits,
        }

        result = supabase.from_("profiles").update(update_data).eq("id", user_id).execute()

        if not result.data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )

        return {
            "message": "Credits updated successfully",
            "user": result.data[0]
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to adjust credits for user {user_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update credits"
        )

@router.post("/users/{user_id}/suspend")
async def suspend_user(
    user_id: str,
    body: UserSuspensionRequest,
    admin_payload: dict = Depends(require_admin_auth)
):
    """Suspend or unsuspend a user account."""
    try:
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        # Update user suspension status
        update_data = {
            "suspended": body.suspended
        }

        result = supabase.from_("profiles").update(update_data).eq("id", user_id).execute()

        if not result.data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )

        action = "suspended" if body.suspended else "unsuspended"
        return {
            "message": f"User {action} successfully",
            "user": result.data[0]
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to suspend/unsuspend user {user_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update user suspension status"
        )

@router.get("/stats/transcriptions")
async def get_transcriptions_stats(
    page: int = Query(1, ge=1),
    limit: int = Query(10, le=100),
    status: Optional[str] = None,
    source_type: Optional[str] = None,
    from_cache: Optional[bool] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    admin_payload: dict = Depends(require_admin_auth)
):
    """Get paginated transcription list with filters."""
    try:
        redis_client = get_redis_client()
    except Exception as e:
        logger.error(f"Redis connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        transcriptions = []

        # Parse date filters
        date_from_ts = None
        date_to_ts = None
        if date_from:
            try:
                date_from_ts = datetime.fromisoformat(date_from).timestamp()
            except ValueError:
                pass
        if date_to:
            try:
                date_to_ts = datetime.fromisoformat(date_to).timestamp()
            except ValueError:
                pass

        # Collect all transcriptions (global admin view — shared iterator)
        from app.services.redis_service import iter_task_hashes
        for _key_task_id, fields in iter_task_hashes():
            task = {k: (v if v and v != "None" else None) for k, v in fields.items()}
            task["_task_id"] = _key_task_id

            # Apply filters
            if status and task.get("status") != status:
                continue
            if source_type and task.get("source_type") != source_type:
                continue
            if from_cache is not None:
                task_from_cache = task.get("from_cache", "false").lower() == "true"
                if task_from_cache != from_cache:
                    continue
            if date_from_ts:
                created_at_str = task.get("created_at")
                if created_at_str:
                    try:
                        created_at = float(created_at_str)
                        if created_at < date_from_ts:
                            continue
                    except (ValueError, TypeError):
                        pass
            if date_to_ts:
                created_at_str = task.get("created_at")
                if created_at_str:
                    try:
                        created_at = float(created_at_str)
                        if created_at > date_to_ts:
                            continue
                    except (ValueError, TypeError):
                        pass

            transcriptions.append({
                "id": task["_task_id"],
                "user_id": task.get("user_id"),
                "source_type": task.get("source_type"),
                "source_name": task.get("source_name"),
                "status": task.get("status"),
                "from_cache": task.get("from_cache", "false").lower() == "true",
                "groq_tokens": int(task.get("groq_tokens", 0)) if task.get("groq_tokens") else 0,
                "duration_seconds": float(task.get("duration_seconds")) if task.get("duration_seconds") else 0.0,
                "created_at": float(task.get("created_at")) if task.get("created_at") else None,
                "completed_at": float(task.get("completed_at")) if task.get("completed_at") else None,
            })

        # Sort by created_at descending
        transcriptions.sort(key=lambda x: x["created_at"] or 0, reverse=True)

        # Apply pagination
        total = len(transcriptions)
        offset = (page - 1) * limit
        paginated_transcriptions = transcriptions[offset:offset + limit]

        # Get user emails for display
        if paginated_transcriptions:
            try:
                user_ids = list(set(t["user_id"] for t in paginated_transcriptions if t["user_id"]))
                if user_ids:
                    supabase = get_supabase_client()
                    user_result = supabase.from_("profiles").select("id,email").in_("id", user_ids).execute()
                    user_emails = {user["id"]: user["email"] for user in user_result.data} if user_result.data else {}

                    # Add user emails to transcriptions
                    for transcription in paginated_transcriptions:
                        user_id = transcription["user_id"]
                        if user_id in user_emails:
                            transcription["user_email"] = user_emails[user_id]
                        else:
                            transcription["user_email"] = "Unknown"
            except Exception as e:
                logger.error(f"Failed to get user emails: {e}")

        return {
            "transcriptions": paginated_transcriptions,
            "total": total,
            "page": page,
            "pages": (total + limit - 1) // limit
        }
    except Exception as e:
        logger.error(f"Failed to get transcriptions: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve transcriptions"
        )

@router.get("/stats/cache")
async def get_cache_stats(admin_payload: dict = Depends(require_admin_auth)):
    """Get cache statistics."""
    try:
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        # Get cache data from Supabase
        cache_result = supabase.from_("url_cache").select("*").order("hit_count", desc=True).execute()
        cache_entries = cache_result.data if cache_result.data else []

        # Calculate stats
        total_cached_videos = len(cache_entries)
        cache_hits_today = 0
        cache_hits_all_time = sum(entry.get("hit_count", 0) for entry in cache_entries)

        # Get today's hits from Redis (if available)
        try:
            redis_client = get_redis_client()
            utc_now = datetime.now(timezone.utc)
            today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0)
            today_start_ts = today_start.timestamp()

            from app.services.redis_service import iter_task_hashes
            for _task_id, task in iter_task_hashes():
                if (task.get("status") == "completed" and
                    task.get("from_cache", "false").lower() == "true"):
                    completed_at_str = task.get("completed_at")
                    if completed_at_str:
                        try:
                            completed_at = float(completed_at_str)
                            if completed_at >= today_start_ts:
                                cache_hits_today += 1
                        except (ValueError, TypeError):
                            pass
        except Exception as e:
            logger.error(f"Failed to get today's cache hits: {e}")

        # Top 10 videos
        top_10_videos = []
        for entry in cache_entries[:10]:
            top_10_videos.append({
                "source_url": entry.get("source_url"),
                "source_name": entry.get("source_name"),
                "hit_count": entry.get("hit_count", 0),
                "created_at": entry.get("created_at"),
            })

        # Estimated savings (tokens and cost)
        estimated_tokens_saved = cache_hits_all_time * 1000  # Approx 1000 tokens per transcription
        estimated_cost_saved_usd = estimated_tokens_saved * 0.0001  # Approx $0.0001 per token

        return {
            "total_cached_videos": total_cached_videos,
            "cache_hits_today": cache_hits_today,
            "cache_hits_all_time": cache_hits_all_time,
            "top_10_videos": top_10_videos,
            "estimated_tokens_saved": estimated_tokens_saved,
            "estimated_cost_saved_usd": round(estimated_cost_saved_usd, 2)
        }
    except Exception as e:
        logger.error(f"Failed to get cache stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve cache statistics"
        )

@router.get("/stats/revenue")
async def get_revenue_stats(window: str = Query("month"), admin_payload: dict = Depends(require_admin_auth)):
    """Real revenue/expense/profit P&L (kept at the legacy path for compatibility)."""
    from app.services.admin_finance_service import get_pnl
    return get_pnl(window)

@router.get("/stats/system")
async def get_system_stats(admin_payload: dict = Depends(require_admin_auth)):
    """Get system health statistics."""
    try:
        redis_client = get_redis_client()
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Service connection failed: {e}")
        return {
            "api_status": "degraded",
            "redis_queue_size": 0,
            "active_tasks": 0,
            "worker_count": 0,
            "disk_usage_gb": 0.0,
            "disk_total_gb": 0.0,
            "disk_percent_used": 0.0,
            "supabase_status": "error"
        }

    try:
        # API status (assume healthy if we reached this point)
        api_status = "healthy"

        # Redis queue size
        queue_size = 0
        active_tasks = 0
        total_tasks = 0
        try:
            from app.services.redis_service import iter_task_hashes
            for _task_id, fields in iter_task_hashes():
                total_tasks += 1
                s = fields.get("status")
                if s == "processing":
                    active_tasks += 1
                elif s in ("pending", "queued", "uploading"):
                    queue_size += 1
        except Exception as e:
            logger.error(f"Failed to get Redis queue stats: {e}")

        # Worker count (from Groq pool)
        worker_count = 0
        try:
            pool = GroqKeyPool()
            pool_status = pool.get_pool_status()
            worker_count = pool_status.get("total_keys", 0)
        except Exception as e:
            logger.error(f"Failed to get worker count: {e}")

        # Real disk usage for the app volume
        try:
            import shutil
            du = shutil.disk_usage("/app")
            disk_total_gb = round(du.total / 1e9, 1)
            disk_usage_gb = round(du.used / 1e9, 1)
            disk_percent_used = round(du.used / du.total * 100, 1)
        except Exception as e:
            logger.error(f"Failed to get disk usage: {e}")
            disk_usage_gb, disk_total_gb, disk_percent_used = 0.0, 0.0, 0.0

        # Supabase status
        supabase_status = "connected"
        try:
            # Simple health check
            supabase.from_("profiles").select("count").limit(1).execute()
        except Exception as e:
            logger.error(f"Supabase health check failed: {e}")
            supabase_status = "error"

        return {
            "api_status": api_status,
            "redis_queue_size": queue_size,
            "active_tasks": active_tasks,
            "worker_count": worker_count,
            "disk_usage_gb": disk_usage_gb,
            "disk_total_gb": disk_total_gb,
            "disk_percent_used": disk_percent_used,
            "supabase_status": supabase_status
        }
    except Exception as e:
        logger.error(f"Failed to get system stats: {e}")
        return {
            "api_status": "degraded",
            "redis_queue_size": 0,
            "active_tasks": 0,
            "worker_count": 0,
            "disk_usage_gb": 0.0,
            "disk_total_gb": 0.0,
            "disk_percent_used": 0.0,
            "supabase_status": "error"
        }

# ─── Groq Pool ─────────────────────────────────────────

@router.get("/groq-pool/status")
async def groq_pool_status(admin_payload: dict = Depends(require_admin_auth)):
    """Get Groq API key pool status — per-key RPM, RPD, cooling, ban state."""
    try:
        pool = GroqKeyPool()
        return {"groq_pool": pool.get_pool_status()}
    except Exception as e:
        logger.error(f"Failed to get Groq pool status: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve Groq pool status"
        )

@router.post("/groq-pool/health-check")
async def groq_pool_health_check(admin_payload: dict = Depends(require_admin_auth)):
    """Run a health check on all Groq API keys to detect bans."""
    try:
        pool = GroqKeyPool()
        results = pool.check_all_keys_health()
        return {"results": results}
    except Exception as e:
        logger.error(f"Groq health check failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Health check failed"
        )

# ─── Ollama Pool ───────────────────────────────────────

@router.get("/ollama-pool/status")
async def ollama_pool_status(admin_payload: dict = Depends(require_admin_auth)):
    """Get Ollama API key pool status — per-key RPM, RPD, cooling, ban state."""
    try:
        pool = OllamaKeyPool()
        result = {"ollama_pool": pool.get_stats()}
        from app.services.codex_client import CodexClient, using_codex
        if using_codex():
            result["active_provider"] = "codex"
            result["codex_worker"] = CodexClient().status()
        else:
            result["active_provider"] = "ollama"
        return result
    except Exception as e:
        logger.error(f"Failed to get Ollama pool status: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve Ollama pool status"
        )

@router.post("/ollama-pool/health-check")
async def ollama_pool_health_check(admin_payload: dict = Depends(require_admin_auth)):
    """Run a health check on all Ollama API keys to detect bans."""
    try:
        from app.services.codex_client import CodexClient, using_codex
        if using_codex():
            return {"active_provider": "codex", "codex_worker": CodexClient().status(), "results": []}
        pool = OllamaKeyPool()
        results = pool.check_all_keys_health()
        return {"results": results}
    except Exception as e:
        logger.error(f"Ollama health check failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Health check failed"
        )


# ─── Account management (audited) ──────────────────────

@router.put("/users/{user_id}/account")
async def admin_update_account(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    """Update tier and/or credit balances. Audited."""
    from app.services.admin_user_service import update_account
    try:
        return {"user": update_account(admin_payload["email"], user_id, body)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/users/{user_id}/trial")
async def admin_grant_trial(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    """Grant or extend a free trial by N days. Audited."""
    from app.services.admin_user_service import grant_trial
    try:
        return {"user": grant_trial(admin_payload["email"], user_id, int(body.get("days", 7)))}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/users/{user_id}/password")
async def admin_reset_password(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    """Admin-set a user's password (min 8 chars). Audited."""
    from app.services.admin_user_service import reset_password
    pw = (body.get("password") or "").strip()
    if len(pw) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    reset_password(admin_payload["email"], user_id, pw)
    return {"status": "ok"}


@router.delete("/users/{user_id}")
async def admin_delete_user(user_id: str, admin_payload: dict = Depends(require_admin_auth)):
    """Hard-delete a user (auth + profile). Audited."""
    from app.services.admin_user_service import delete_user
    delete_user(admin_payload["email"], user_id)
    return {"status": "deleted"}


@router.get("/users/{user_id}/payments")
async def admin_user_payments(user_id: str, admin_payload: dict = Depends(require_admin_auth)):
    """A user's payment history (for dispute resolution)."""
    from app.services.admin_user_service import get_payments
    return {"payments": get_payments(user_id)}


@router.get("/users/{user_id}/ledger")
async def admin_user_ledger(user_id: str, days: int = Query(30, ge=1, le=90),
                            admin_payload: dict = Depends(require_admin_auth)):
    """A user's credit ledger for the last N days (for dispute resolution)."""
    from app.services.credit_ledger_service import get_user_ledger
    return {"ledger": get_user_ledger(user_id, days)}


# ─── Disputes (chargebacks) + refunds ───────────────────

@router.get("/disputes")
async def admin_disputes(status_filter: str = Query(None, alias="status"),
                         limit: int = Query(100, le=500),
                         admin_payload: dict = Depends(require_admin_auth)):
    """List disputes. `status` may be a specific state or 'open' (non-terminal)."""
    from app.services.dispute_service import list_disputes
    return {"disputes": list_disputes(status_filter, limit)}


@router.get("/disputes/summary")
async def admin_disputes_summary(admin_payload: dict = Depends(require_admin_auth)):
    """Dispute + refund headline numbers for the Overview alert tile."""
    from app.services.dispute_service import disputes_summary, refunds_summary
    return {"disputes": disputes_summary(), "refunds": refunds_summary()}


@router.get("/disputes/{dispute_id}")
async def admin_dispute_detail(dispute_id: str,
                               admin_payload: dict = Depends(require_admin_auth)):
    """One-screen investigation bundle: the dispute + the account behind it +
    that account's payments, 90-day credit ledger, refunds, and other disputes."""
    from app.services.dispute_service import get_dispute, user_refunds, user_disputes
    from app.services.admin_user_service import get_payments
    from app.services.credit_ledger_service import get_user_ledger

    dispute = get_dispute(dispute_id)
    if not dispute:
        raise HTTPException(status_code=404, detail="Dispute not found")
    uid = dispute.get("user_id")
    bundle = {"dispute": dispute, "user": None, "payments": [], "ledger": [],
              "refunds": [], "other_disputes": []}
    if uid:
        prof = (get_supabase_client().table("profiles")
                .select("id,email,full_name,subscription_tier,sub_status,suspended,"
                        "free_credits,sub_credits,addon_credits,trial_credits,"
                        "created_at,last_login_at")
                .eq("id", uid).limit(1).execute().data)
        bundle["user"] = prof[0] if prof else None
        try:
            bundle["payments"] = get_payments(uid)
        except Exception:
            pass
        try:
            bundle["ledger"] = get_user_ledger(uid, 90)
        except Exception:
            pass
        bundle["refunds"] = user_refunds(uid)
        bundle["other_disputes"] = [d for d in user_disputes(uid)
                                    if d.get("dispute_id") != dispute_id]
    return bundle


@router.get("/users/{user_id}/disputes")
async def admin_user_disputes(user_id: str,
                              admin_payload: dict = Depends(require_admin_auth)):
    """A user's disputes + refunds (for the per-user detail panel)."""
    from app.services.dispute_service import user_disputes, user_refunds
    return {"disputes": user_disputes(user_id), "refunds": user_refunds(user_id)}


# ─── Settings / audit / presence ───────────────────────

@router.get("/settings/costs")
async def admin_get_costs(admin_payload: dict = Depends(require_admin_auth)):
    """Get the editable cost rates used for P&L."""
    from app.services.admin_cost_service import get_costs
    return get_costs()


@router.put("/settings/costs")
async def admin_put_costs(body: dict, admin_payload: dict = Depends(require_admin_auth)):
    """Update the editable cost rates used for P&L."""
    from app.services.admin_cost_service import update_costs
    return update_costs(body)


@router.get("/audit")
async def admin_audit(limit: int = Query(100, le=500), admin_payload: dict = Depends(require_admin_auth)):
    """Recent admin actions (accountability + dispute backup)."""
    from app.services.admin_audit_service import get_audit_log
    return {"audit": get_audit_log(limit)}


@router.get("/online")
async def admin_online(admin_payload: dict = Depends(require_admin_auth)):
    """Recently-active (online now) users."""
    from app.services.presence_service import count_online, list_online_ids
    return {"count": count_online(), "user_ids": list(list_online_ids())}
