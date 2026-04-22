"""Admin routes: authentication, stats, user management."""
import time
import redis
from datetime import datetime, timedelta, timezone
from typing import Optional
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel, EmailStr

from app.middleware.auth import require_auth  # User authentication
from app.middleware.admin_auth import require_admin_auth  # Admin authentication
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
    access_token: str

class AdminVerifyResponse(BaseModel):
    valid: bool
    allowed: bool

class CreditAdjustmentRequest(BaseModel):
    free_credits: float
    basic_credits: float
    pro_credits: float

class UserSuspensionRequest(BaseModel):
    suspended: bool

# Helper functions
def create_admin_token(email: str) -> str:
    """Create admin JWT token."""
    import jwt
    payload = {
        "sub": "admin",
        "email": email,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=24)
    }
    return jwt.encode(payload, settings.ADMIN_JWT_SECRET, algorithm="HS256")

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
@router.post("/auth/login", response_model=AdminAuthResponse)
async def admin_login(
    request: Request,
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

    # Check admin credentials
    if (body.username != settings.ADMIN_USERNAME or
        body.password != settings.ADMIN_PASSWORD):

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

    # Create admin token
    token = create_admin_token(settings.ADMIN_EMAIL)
    return AdminAuthResponse(access_token=token)

@router.post("/auth/logout")
async def admin_logout(admin_payload: dict = Depends(require_admin_auth)):
    """Admin logout."""
    # Currently no server-side state to clear
    return {"message": "Logged out successfully"}

@router.get("/auth/verify", response_model=AdminVerifyResponse)
async def admin_verify(admin_payload: dict = Depends(require_admin_auth)):
    """Verify admin JWT token and check if user is allowed admin access."""
    from app.config import settings
    import logging
    logger = logging.getLogger(__name__)

    email = admin_payload.get("email", "")
    allowed = email == settings.ADMIN_EMAIL

    # Debug logging
    logger.info(f"Admin verify - Token email: '{email}'")
    logger.info(f"Admin verify - Config ADMIN_EMAIL: '{settings.ADMIN_EMAIL}'")
    logger.info(f"Admin verify - Emails match: {email == settings.ADMIN_EMAIL}")
    logger.info(f"Admin verify - Allowed result: {allowed}")

    return AdminVerifyResponse(
        valid=True,
        allowed=allowed
    )

# Stats endpoints
@router.get("/stats/overview")
async def get_overview_stats(admin_payload: dict = Depends(require_admin_auth)):
    """Get overview statistics."""
    try:
        redis_client = get_redis_client()
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Service connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    # Time calculations (UTC)
    utc_now = datetime.now(timezone.utc)
    today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = utc_now - timedelta(days=7)
    today_start_ts = today_start.timestamp()
    week_start_ts = week_start.timestamp()

    # Initialize counters
    total_users = 0
    active_users_today = 0
    total_transcriptions_today = 0
    total_transcriptions_all_time = 0
    cache_hits_today = 0
    total_cache_hits = 0
    total_groq_requests_today = 0
    total_credits_consumed_today = 0.0

    # Get user stats from Supabase
    try:
        # Total users
        user_result = supabase.from_("profiles").select("count").execute()
        total_users = user_result.data[0]["count"] if user_result.data else 0

        # Active users today (with recent logins)
        active_result = supabase.from_("profiles").select(
            "count"
        ).gte(
            "last_login_at", today_start.isoformat()
        ).execute()
        active_users_today = active_result.data[0]["count"] if active_result.data else 0
    except Exception as e:
        logger.error(f"Failed to get user stats: {e}")

    # Get transcription stats from Redis
    try:
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            raw_data = redis_client.hgetall(key)
            if not raw_data:
                continue

            # Parse task data
            task = {}
            for k, v in raw_data.items():
                k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                task[k_str] = v_str if v_str and v_str != "None" else None

            status_val = task.get("status")
            completed_at_str = task.get("completed_at")
            from_cache_str = task.get("from_cache")
            groq_tokens_str = task.get("groq_tokens")

            # Count completed transcriptions
            if status_val == "completed":
                total_transcriptions_all_time += 1

                # Check if completed today
                if completed_at_str:
                    try:
                        completed_at = float(completed_at_str)
                        if completed_at >= today_start_ts:
                            total_transcriptions_today += 1

                            # Count Groq tokens
                            if groq_tokens_str:
                                try:
                                    total_groq_requests_today += int(groq_tokens_str)
                                except (ValueError, TypeError):
                                    pass

                            # Count cache hits
                            if from_cache_str and from_cache_str.lower() == "true":
                                cache_hits_today += 1
                                total_cache_hits += 1

                            # Count credits consumed (approximation)
                            if groq_tokens_str:
                                try:
                                    tokens = int(groq_tokens_str)
                                    # Approximate credits: 1 credit per 1000 tokens
                                    credits_consumed = tokens / 1000.0
                                    total_credits_consumed_today += credits_consumed
                                except (ValueError, TypeError):
                                    pass
                    except (ValueError, TypeError):
                        pass
    except Exception as e:
        logger.error(f"Failed to get transcription stats: {e}")

    # Cache hit rate
    cache_hit_rate_today = 0.0
    if total_transcriptions_today > 0:
        cache_hit_rate_today = (cache_hits_today / total_transcriptions_today) * 100

    # Revenue calculation (placeholder - would need actual payment data)
    revenue_today = total_credits_consumed_today * 0.01  # Assuming $0.01 per credit
    revenue_this_month = revenue_today * 30  # Simplified estimation

    return {
        "total_users": total_users,
        "active_users_today": active_users_today,
        "total_transcriptions_today": total_transcriptions_today,
        "total_transcriptions_all_time": total_transcriptions_all_time,
        "cache_hit_rate_today": round(cache_hit_rate_today, 2),
        "total_groq_requests_today": total_groq_requests_today,
        "total_credits_consumed_today": round(total_credits_consumed_today, 2),
        "revenue_today": round(revenue_today, 2),
        "revenue_this_month": round(revenue_this_month, 2)
    }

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

        # Enhance user data with transcription stats
        enhanced_users = []
        for user in users:
            # Get user transcription count and credits consumed
            transcription_count = 0
            credits_consumed = 0.0

            try:
                redis_client = get_redis_client()
                for key in redis_client.scan_iter("task:*"):
                    key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                    if "@" in key_str:
                        continue

                    raw_data = redis_client.hgetall(key)
                    if not raw_data:
                        continue

                    task_user_id = None
                    groq_tokens_str = None

                    for k, v in raw_data.items():
                        k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                        v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                        if k_str == "user_id":
                            task_user_id = v_str
                        elif k_str == "groq_tokens":
                            groq_tokens_str = v_str
                        elif k_str == "status":
                            status_val = v_str

                    if task_user_id == user["id"] and status_val == "completed":
                        transcription_count += 1
                        if groq_tokens_str:
                            try:
                                tokens = int(groq_tokens_str)
                                credits_consumed += tokens / 1000.0
                            except (ValueError, TypeError):
                                pass
            except Exception as e:
                logger.error(f"Failed to get user stats for {user['id']}: {e}")

            enhanced_user = {
                "id": user["id"],
                "email": user.get("email"),
                "full_name": user.get("full_name"),
                "subscription_tier": user.get("subscription_tier", "free"),
                "free_credits": user.get("free_credits", 5.0),
                "basic_credits": user.get("basic_credits", 0.0),
                "pro_credits": user.get("pro_credits", 0.0),
                "total_credits": (
                    user.get("free_credits", 5.0) +
                    user.get("basic_credits", 0.0) +
                    user.get("pro_credits", 0.0)
                ),
                "last_login_at": user.get("last_login_at"),
                "created_at": user.get("created_at"),
                "total_transcriptions": transcription_count,
                "total_credits_consumed": round(credits_consumed, 2)
            }
            enhanced_users.append(enhanced_user)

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

        # Get user transcriptions from Redis
        transcriptions = []
        try:
            redis_client = get_redis_client()
            for key in redis_client.scan_iter("task:*"):
                key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                if "@" in key_str:
                    continue

                raw_data = redis_client.hgetall(key)
                if not raw_data:
                    continue

                task = {}
                for k, v in raw_data.items():
                    k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                    v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                    task[k_str] = v_str if v_str and v_str != "None" else None

                task_user_id = task.get("user_id")
                if task_user_id == user_id:
                    transcriptions.append({
                        "task_id": key_str.replace("task:", ""),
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
        # Update user credits
        update_data = {
            "free_credits": body.free_credits,
            "basic_credits": body.basic_credits,
            "pro_credits": body.pro_credits,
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

        # Collect all transcriptions
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            raw_data = redis_client.hgetall(key)
            if not raw_data:
                continue

            task = {}
            for k, v in raw_data.items():
                k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                task[k_str] = v_str if v_str and v_str != "None" else None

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
                "id": key_str.replace("task:", ""),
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

            for key in redis_client.scan_iter("task:*"):
                key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                if "@" in key_str:
                    continue

                raw_data = redis_client.hgetall(key)
                if not raw_data:
                    continue

                task = {}
                for k, v in raw_data.items():
                    k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                    v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                    task[k_str] = v_str if v_str and v_str != "None" else None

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
async def get_revenue_stats(admin_payload: dict = Depends(require_admin_auth)):
    """Get revenue statistics."""
    # Placeholder implementation - would need actual payment data
    # For now, returning calculated estimates based on credits consumed

    try:
        redis_client = get_redis_client()
        supabase = get_supabase_client()
    except Exception as e:
        logger.error(f"Service connection failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable"
        )

    try:
        # Time calculations
        # Time calculations (UTC)
        utc_now = datetime.now(timezone.utc)
        today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = utc_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        today_start_ts = today_start.timestamp()
        month_start_ts = month_start.timestamp()

        # Initialize counters
        credits_consumed_today = 0.0
        credits_consumed_month = 0.0
        credits_issued_free_today = 0.0
        credits_purchased_today = 0.0

        # Get credits consumed from Redis
        try:
            for key in redis_client.scan_iter("task:*"):
                key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                if "@" in key_str:
                    continue

                raw_data = redis_client.hgetall(key)
                if not raw_data:
                    continue

                task = {}
                for k, v in raw_data.items():
                    k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                    v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                    task[k_str] = v_str if v_str and v_str != "None" else None

                if task.get("status") == "completed":
                    completed_at_str = task.get("completed_at")
                    groq_tokens_str = task.get("groq_tokens")

                    if completed_at_str and groq_tokens_str:
                        try:
                            completed_at = float(completed_at_str)
                            tokens = int(groq_tokens_str)
                            credits_consumed = tokens / 1000.0

                            if completed_at >= today_start_ts:
                                credits_consumed_today += credits_consumed
                                if completed_at >= month_start_ts:
                                    credits_consumed_month += credits_consumed
                        except (ValueError, TypeError):
                            pass
        except Exception as e:
            logger.error(f"Failed to get credits consumed: {e}")

        # Get user credits data from Supabase
        try:
            user_result = supabase.from_("profiles").select("free_credits,basic_credits,pro_credits").execute()
            for user in user_result.data:
                credits_issued_free_today += user.get("free_credits", 5.0)
                credits_purchased_today += user.get("basic_credits", 0.0) + user.get("pro_credits", 0.0)
        except Exception as e:
            logger.error(f"Failed to get user credits: {e}")

        # Calculate revenue (placeholder rates)
        basic_pack_sales_today = int(credits_purchased_today / 100)  # Assume 100 credits per pack
        pro_pack_sales_today = int(credits_purchased_today / 500)     # Assume 500 credits per pack
        revenue_today = credits_consumed_today * 0.01  # $0.01 per credit
        revenue_this_month = revenue_today * 30  # Simplified estimation

        return {
            "basic_pack_sales_today": basic_pack_sales_today,
            "pro_pack_sales_today": pro_pack_sales_today,
            "revenue_today": round(revenue_today, 2),
            "revenue_this_month": round(revenue_this_month, 2),
            "credits_issued_free_today": round(credits_issued_free_today, 2),
            "credits_purchased_today": round(credits_purchased_today, 2),
            "credits_consumed_today": round(credits_consumed_today, 2)
        }
    except Exception as e:
        logger.error(f"Failed to get revenue stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve revenue statistics"
        )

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
            for key in redis_client.scan_iter("task:*"):
                key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                if "@" in key_str:
                    continue
                total_tasks += 1

                # Check task status
                task_status = redis_client.hget(key, "status")
                if task_status:
                    s = task_status.decode('utf-8') if isinstance(task_status, bytes) else task_status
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

        # Disk usage (placeholder - would need actual disk monitoring)
        disk_usage_gb = 0.0
        disk_total_gb = 100.0
        disk_percent_used = 0.0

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
        return {"ollama_pool": pool.get_stats()}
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
        pool = OllamaKeyPool()
        results = pool.check_all_keys_health()
        return {"results": results}
    except Exception as e:
        logger.error(f"Ollama health check failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Health check failed"
        )