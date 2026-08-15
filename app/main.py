"""FastAPI application entry point."""
import asyncio
import logging
from fastapi import Depends
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.models import TaskStatus
from app.routes import transcribe, status as status_routes
from app.routes.auth import router as auth_router
from app.routes.generate import router as generate_router
from app.routes.profile import router as profile_router
from app.routes.payments import router as payments_router
from app.routes.api_keys import router as api_keys_router
from app.routes.api_v1 import router as api_v1_router
from app.routes.notifications import router as notifications_router
from app.routes.live import router as live_router
from app.routes.consent import router as consent_router
from app.routes.assistant import router as assistant_router
from app.routes.report import router as report_router
from app.routes.telegram import router as telegram_router
from app.routes.tts_translator import router as tts_translator_router
from app.routes.tts_translator_ws import router as tts_translator_ws_router
from app.routes.voice_agent import router as voice_agent_router
from app.middleware.auth import require_auth, enforce_browser_origin

# Configure logging
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


async def daily_credit_reset_loop():
    """Background loop that resets free credits at 12:00 UTC noon daily."""
    while True:
        try:
            utc_now = datetime.now(timezone.utc)

            # Calculate next 12:00 UTC noon
            today_noon = utc_now.replace(hour=12, minute=0, second=0, microsecond=0)
            if utc_now >= today_noon:
                # Already past noon today — target tomorrow's noon
                next_noon = today_noon + timedelta(days=1)
            else:
                # Not yet noon today — target today's noon
                next_noon = today_noon

            wait_seconds = (next_noon - utc_now).total_seconds()
            if wait_seconds > 0:
                logger.info(
                    f"[DailyReset] Next credit reset in {wait_seconds:.0f}s "
                    f"(at {next_noon.isoformat()} UTC)"
                )
                await asyncio.sleep(wait_seconds)

            # Run the reset
            from app.services.user_service import reset_all_free_credits
            count = reset_all_free_credits()
            logger.info(f"[DailyReset] Completed — {count} users reset at {datetime.now(timezone.utc).isoformat()}")

            # Sleep briefly to avoid double-trigger
            await asyncio.sleep(60)

        except asyncio.CancelledError:
            logger.info("[DailyReset] Scheduler cancelled")
            break
        except Exception as e:
            logger.error(f"[DailyReset] Error in scheduler: {e}")
            await asyncio.sleep(300)  # Retry in 5 minutes on error


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup and shutdown events."""
    # Startup
    logger.info("Starting Audio/Video Transcriber API")
    logger.info(f"Upload directory: {settings.UPLOAD_DIR}")
    logger.info(f"Max file size: {settings.MAX_FILE_SIZE_MB}MB")
    logger.info(f"Redis URL: {settings.REDIS_URL}")

    # Ensure upload directory exists
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # Start background stale task cleanup thread
    from app.services.queue_monitor import start_cleanup_thread
    start_cleanup_thread(interval_seconds=60)

    # Clean up old notifications (>30 days)
    from app.services.notification_service import cleanup_old_notifications
    cleanup_old_notifications()

    # Start daily credit reset scheduler
    reset_task = asyncio.create_task(daily_credit_reset_loop())

    yield

    # Shutdown
    reset_task.cancel()
    try:
        await reset_task
    except asyncio.CancelledError:
        pass
    logger.info("Shutting down Audio/Video Transcriber API")


_is_production = settings.ENVIRONMENT.lower() == "production"

# Create FastAPI application
app = FastAPI(
    title="Audio/Video Transcriber",
    description="API for transcribing audio from video URLs and file uploads using OpenAI Whisper",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _is_production else "/docs",
    redoc_url=None if _is_production else "/redoc",
    openapi_url=None if _is_production else "/openapi.json",
)

# Configure CORS middleware
app.add_middleware(
    CORSMiddleware,
    # Single source of truth shared with enforce_browser_origin (env-gated:
    # localhost only outside production). See app/config Settings.ALLOWED_ORIGINS.
    allow_origins=list(settings.ALLOWED_ORIGINS),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


# The embeddable widget is loaded on OTHER PEOPLE'S websites, so /api/widget/*
# must answer cross-origin requests that the global CORSMiddleware (locked to
# settings.ALLOWED_ORIGINS) would reject. Registered AFTER the CORS middleware
# so it sits further out in the stack and can answer preflights first.
#
# `*` is safe here ONLY because these endpoints are credential-free: the widget
# authenticates with a signed visitor token in the request BODY, never a cookie,
# so no browser will attach ambient credentials to them. Allow-Credentials is
# deliberately never set — pairing it with `*` is both invalid and dangerous.
# Which sites may actually USE a widget is enforced server-side against the
# owner's allowlist (widget_service.origin_allowed), not by CORS.
_WIDGET_CORS_PREFIX = "/api/widget/"


@app.middleware("http")
async def widget_cors(request, call_next):
    if not request.url.path.startswith(_WIDGET_CORS_PREFIX):
        return await call_next(request)

    if request.method == "OPTIONS":
        from starlette.responses import Response
        response = Response(status_code=204)
    else:
        response = await call_next(request)

    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Max-Age"] = "600"
    # The SPA's isolation headers would block a third-party page from reading
    # these responses at all; the widget endpoints must opt out of them.
    response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    # The global CORSMiddleware sets Allow-Credentials: true. Paired with
    # Allow-Origin: * that is an INVALID combination which browsers reject
    # outright, so every embed would fail CORS while curl still saw a 200.
    # These endpoints are cookie-free by design (the visitor token travels in
    # the body), so credentials must never be advertised on them.
    if "access-control-allow-credentials" in response.headers:
        del response.headers["access-control-allow-credentials"]
    return response


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if _is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    # The widget endpoints are DESIGNED to be read cross-origin from customers'
    # websites. This middleware is registered last and therefore runs outermost,
    # so without this guard it would overwrite widget_cors's headers on the way
    # back out and silently break every embed. Checked explicitly rather than by
    # middleware ordering, which is easy to break later without noticing.
    if request.url.path.startswith(_WIDGET_CORS_PREFIX):
        return response

    # Cross-origin isolation + capability lockdown (defense in depth — CSP for the
    # SPA shell is set at the nginx layer; the API host serves no HTML so CSP here
    # is unnecessary). microphone=(self) keeps live transcription working.
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), display-capture=(self), geolocation=()"
    return response


@app.exception_handler(Exception)
async def report_unhandled_exception(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception on {request.method} {request.url.path}")
    try:
        from hermes.sentry.checks import Incident
        from hermes.sentry.alerting import send_incident

        def _alert():
            send_incident(
                Incident(
                    check_key="unhandled_route_exception",
                    category="pipeline",
                    severity="high",
                    title=f"Unhandled {type(exc).__name__} on {request.method} {request.url.path}",
                    detail=str(exc)[:500],
                ),
                explanation="Uncaught exception in a route handler — no LLM analysis (fired directly from the global handler).",
                recall=[],
            )

        await asyncio.to_thread(_alert)
    except Exception:
        logger.exception("Failed to report unhandled exception to Hermes")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})

# Mount static files
static_dir = Path(__file__).parent.parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Include routers
#
# enforce_browser_origin (F-009): attached to authed, state-changing routers to
# reject cross-site browser writes (present-but-wrong Origin → 403; missing Origin
# → allowed for curl/API-key/server-to-server). Deliberately NOT attached to:
#   - auth_router       : login/register/refresh/logout/forgot-password are
#                         cross-origin by design (marketing site, password managers).
#   - generate_router   : intentionally-unauthenticated capability-token routes
#                         (see core doc "Known Security Gaps"); their internal/anon
#                         callers send no Origin and must not be blocked. Out of
#                         F-009's "authed state-changing" scope.
#   - status_routes     : read-only GET polling (no state change).
#   - report_router     : public unauthenticated bug report (not an authed write).
#   - telegram_router   : inbound Telegram webhook, verified by bot secret header.
#   - payments_router / api_v1_router : contain an exempt inbound webhook, so the
#                         Origin dep is attached PER-ROUTE on their browser-facing
#                         endpoints instead (see payments.py checkout routes and
#                         api_v1.py /settings/webhook).
_origin_guard = [Depends(enforce_browser_origin)]
app.include_router(auth_router, prefix="/auth")
app.include_router(profile_router, prefix="/profile", dependencies=_origin_guard)
app.include_router(transcribe.router, dependencies=_origin_guard)
app.include_router(status_routes.router)
app.include_router(generate_router)
app.include_router(payments_router, prefix="/api/payments")

# Include admin router
from app.routes.admin import router as admin_router
app.include_router(admin_router, dependencies=_origin_guard)

# Include API key management and public API v1
app.include_router(api_keys_router, prefix="/auth", dependencies=_origin_guard)
app.include_router(api_v1_router)
app.include_router(notifications_router, dependencies=_origin_guard)
# live_router carries a WebSocket route (/ws/live). enforce_browser_origin takes a
# `Request` and cannot be resolved for a WebSocket scope — a router-level guard here
# makes FastAPI call it with no arg → TypeError → 500 on the WS handshake (the live
# transcription connection fails). The origin guard is a no-op for WS anyway (only
# guards POST/PUT/PATCH/DELETE). So attach it PER-ROUTE on the state-changing HTTP
# route inside live.py instead (same pattern as payments.py / api_v1.py above).
app.include_router(live_router)
# Voice Agent WS route — registered bare like live_router. NEVER attach the
# origin guard here: enforce_browser_origin on a router carrying a WebSocket
# route breaks the WS handshake (see the live-transcription outage regression).
app.include_router(voice_agent_router)
# TTS Translator live-transcribe WS — bare (NO origin guard on a WS router).
app.include_router(tts_translator_ws_router)
app.include_router(consent_router, dependencies=_origin_guard)
app.include_router(assistant_router, dependencies=_origin_guard)
app.include_router(report_router)
app.include_router(telegram_router)
app.include_router(tts_translator_router, dependencies=_origin_guard)

# Embeddable support widget. The PUBLIC router is bare on purpose: it serves
# anonymous visitors on customers' own websites, so enforce_browser_origin
# (which only permits settings.ALLOWED_ORIGINS) would reject every legitimate
# request. Its protection is the signed visitor token + the owner's origin
# allowlist, applied inside widget_service. The OWNER router is a normal
# dashboard surface and keeps the standard guard.
from app.routes.widget import public_router as widget_public_router
from app.routes.widget import manage_router as widget_manage_router
app.include_router(widget_public_router)
app.include_router(widget_manage_router, dependencies=_origin_guard)
# Widget voice WS — bare router (enforce_browser_origin takes a Request and
# cannot resolve for a WebSocket scope; the token carries the origin instead).
from app.routes.widget_voice import router as widget_voice_router
app.include_router(widget_voice_router)

# Per-user connections to outside systems (tool webhooks, later calendars).
from app.routes.connections import router as connections_router
app.include_router(connections_router, dependencies=_origin_guard)

# Facebook Messenger. The webhook is called by META, so it gets NO browser
# origin guard — Meta sends no Origin header and every message would 403.
# Authenticity is the X-Hub-Signature-256 HMAC instead. The owner's Page
# management is a normal dashboard surface and keeps the guard.
from app.routes.messenger import public_router as messenger_public_router
from app.routes.messenger import manage_router as messenger_manage_router
app.include_router(messenger_public_router)
app.include_router(messenger_manage_router, dependencies=_origin_guard)

# Text chat with your own assistant (the Chat tab on Voice/Chat AI).
from app.routes.inapp_chat import router as inapp_chat_router
app.include_router(inapp_chat_router, dependencies=_origin_guard)


@app.get("/", include_in_schema=False)
async def root():
    """Root endpoint serving the web UI."""
    return FileResponse("/app/static/index.html")

@app.get("/health", tags=["health"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
    }


# TEMPORARY — remove after measuring. Answers one question: does Cloudflare's
# X-Forwarded-Proto actually survive the hop through nginx to this process?
# Everything else about the scheme fix depends on that, and guessing at it is
# how the messenger callback URL shipped broken in the first place.
@app.get("/health/__proto_probe", tags=["health"])
async def _proto_probe(request: Request):
    return {
        "scheme_app_sees": request.url.scheme,
        "x_forwarded_proto": request.headers.get("x-forwarded-proto", "<absent>"),
        "cf_visitor": request.headers.get("cf-visitor", "<absent>"),
    }


@app.get("/health/hermes", tags=["health"])
async def hermes_liveness(response: Response):
    """Dead-man's switch for the monitor itself.

    200 while Hermes is completing sweeps; 503 the moment he stops. Meant to be
    polled from OUTSIDE this machine (see .github/workflows/hermes-heartbeat.yml)
    — a watcher running here would die with the box and prove nothing.

    Unauthenticated on purpose: an external watchdog must be able to reach it
    with no credentials. It therefore returns liveness and nothing else — no
    check names, no thresholds, no incident detail.

    status values:
        ok                  — a full sweep completed recently
        stale               — Hermes has stopped completing sweeps
        monitoring_disabled — kill switch is on; reported as a FAILURE, since
                              an unmonitored platform is the thing to know about
        unknown             — no beat on record, or Redis unreachable
    """
    from hermes.sentry.heartbeat import status, is_healthy

    st = status()
    if not is_healthy(st):
        response.status_code = 503
    return st


@app.get("/api/groq-pool/status", tags=["monitoring"])
async def groq_pool_status(user=Depends(require_auth)):
    """Get Groq API key pool status — key counts, RPM, RPD, cooling state."""
    from app.services.groq_key_pool import GroqKeyPool
    pool = GroqKeyPool()
    return {"groq_pool": pool.get_pool_status()}


@app.get("/dashboard-stats", tags=["monitoring"])
async def dashboard_stats(user=Depends(require_auth)):
    """Get current active tasks and last transcription stats."""
    from app.services.stats_service import get_dashboard_stats
    return get_dashboard_stats(user_id=user["sub"])


@app.get("/transcriber-dashboard", tags=["monitoring"])
async def transcriber_dashboard_page():
    """Serve the Transcriber Dashboard."""
    return FileResponse("/app/static/index.html")

@app.get("/api/queue/status", tags=["monitoring"])
async def queue_status(user=Depends(require_auth)):
    """Get queue status by counting tasks in each status category."""
    from app.services.stats_service import get_queue_status
    return get_queue_status()


@app.get("/api/workers/health", tags=["monitoring"])
async def workers_health(user=Depends(require_auth)):
    """Get health status of all 8 Celery workers.

    Uses celery.control.inspect.stats() to directly query worker status via Redis.
    This correctly reports workers as ALIVE even when idle (no recent tasks).
    """
    from celery import Celery

    # Initialize 8 workers with default offline status
    workers = {}
    for i in range(1, 9):
        workers[f"worker-{i}"] = {"name": f"worker-{i}", "status": "offline", "last_active": None, "tasks_today": 0}

    try:
        # Create Celery app with same broker config as workers
        celery_app = Celery("transcriber")
        celery_app.conf.broker_url = settings.CELERY_BROKER_URL
        celery_app.conf.result_backend = settings.CELERY_RESULT_BACKEND

        # Query worker stats directly via Redis (ping-pong protocol)
        inspector = celery_app.control.inspect(timeout=3)
        stats = inspector.stats()

        if stats:
            for worker_name, worker_stats in stats.items():
                # worker_name is like "celery@worker-1", extract "worker-1"
                short_name = worker_name.split("@", 1)[-1] if "@" in worker_name else worker_name
                if short_name in workers:
                    workers[short_name]["status"] = "alive"
                    # Extract uptime as last_active (seconds since worker started)
                    uptime = worker_stats.get("uptime", 0)
                    if uptime:
                        # Convert uptime seconds to approximate start timestamp
                        utc_now = datetime.now(timezone.utc)
                        workers[short_name]["last_active"] = utc_now.timestamp() - uptime

        # Also get task counts from Redis for tasks_today
        # Also detect active tasks to determine working vs standby state
        from app.services.redis_service import iter_task_hashes

        # UTC today start (midnight UTC)
        utc_now = datetime.now(timezone.utc)
        today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_ts = today_start.timestamp()

        # Track workers with active (processing) tasks
        workers_with_active_tasks = set()

        for _task_id, task in iter_task_hashes():
            worker = task.get("worker")
            task_status = task.get("status")

            if worker:
                # Track workers currently processing (active tasks)
                if task_status == "processing":
                    workers_with_active_tasks.add(worker)

                # Count tasks today (completed only)
                if task_status == "completed":
                    created_at = task.get("created_at")
                    if created_at:
                        try:
                            if float(created_at) >= today_start_ts:
                                workers[worker]["tasks_today"] += 1
                        except (ValueError, TypeError):
                            pass

        # Determine stdby status: alive workers with no active tasks AND no completed tasks today
        for wname, wdata in workers.items():
            if wdata["status"] == "alive" and wname not in workers_with_active_tasks and wdata["tasks_today"] == 0:
                wdata["status"] = "stdby"

    except Exception as e:
        logger.error(f"Failed to get workers health: {e}")

    return {"workers": list(workers.values())}


@app.get("/api/recent", tags=["monitoring"])
async def recent_transcriptions(limit: int = 10, skip: int = 0, user=Depends(require_auth)):
    """Get the most recent completed transcription tasks."""
    from app.services.stats_service import get_recent_transcriptions
    return get_recent_transcriptions(user_id=user["sub"], limit=limit, skip=skip)

@app.post("/api/transcripts/{task_id}/cancel", tags=["monitoring"])
async def cancel_transcription(task_id: str, user=Depends(require_auth)):
    """Cancel a pending or processing transcription task.

    Marks the task as 'cancelled' in Redis so the worker will skip it
    when it picks it up (via the before_start guard). If the worker is
    already processing, it will finish the current chunk but the task
    will not be saved as completed.
    """
    from fastapi import HTTPException
    from app.services.redis_service import get_redis_client

    user_id = user["sub"]
    r = get_redis_client()
    task_key = f"task:{task_id}"

    # Verify the task exists and belongs to this user
    task_data = r.hgetall(task_key)
    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found.")

    task_user = task_data.get(b"user_id") or task_data.get("user_id")
    if task_user:
        task_user_str = task_user.decode("utf-8") if isinstance(task_user, bytes) else task_user
        if task_user_str != user_id:
            raise HTTPException(status_code=403, detail="Not your task.")

    status_raw = task_data.get(b"status") or task_data.get("status")
    status_str = status_raw.decode("utf-8") if isinstance(status_raw, bytes) else (status_raw or "")

    if status_str in ("completed", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail=f"Task already {status_str}.")

    # Mark as cancelled in Redis — worker will see this in before_start
    r.hset(task_key, mapping={
        "status": "cancelled",
        "error": "Cancelled by user",
        "completed_at": str(time.time()),
    })

    # Best-effort: update Supabase if a record exists
    try:
        from app.services.supabase_client import get_supabase_client
        sb = get_supabase_client()
        sb.table("transcriptions").update({
            "status": "failed",
        }).eq("task_id", task_id).eq("user_id", user_id).execute()
    except Exception:
        pass

    return {"status": "cancelled", "task_id": task_id}

@app.delete("/api/transcripts/{task_id}", tags=["monitoring"])
async def delete_transcription(task_id: str, user=Depends(require_auth)):
    """Delete a transcript permanently (Supabase + Redis).
    
    Only user-level AI cards (file/live uploads) are deleted.
    Global AI cards (URL-based, stored by cache_key) are never touched.
    """
    from fastapi import HTTPException
    from app.services.supabase_client import get_supabase_client
    from app.services.redis_service import get_redis_client

    user_id = user["sub"]
    client = get_supabase_client()

    # Verify ownership and get the DB primary key + source_type
    check = client.from_("transcriptions").select("id, source_type").eq("task_id", task_id).eq("user_id", user_id).execute()
    if not check.data:
        raise HTTPException(status_code=404, detail="Transcript not found or access denied.")

    db_id = check.data[0]["id"]
    source_type = check.data[0].get("source_type")

    # Only delete AI cards for user-level transcripts (file/live uploads)
    # Global cards (URL-based) use cache_key and live independently
    if source_type != "url":
        try:
            client.from_("generated_outputs").delete().eq("transcription_id", db_id).execute()
        except Exception:
            pass  # Non-critical — card cleanup is best-effort

    # Clean up user-level tracking data regardless of source type
    # For URL transcripts: clean by cache_key + user_id (preserves other users' data)
    # For file/live: clean by transcription_id + user_id
    try:
        if source_type == "url":
            # Get cache_key from Redis before the task key is deleted
            from app.repositories.task_repository import _get_redis_client, _task_key, _decode
            r = _get_redis_client()
            raw = r.hget(_task_key(task_id), "canonical_video_id")
            cache_key = _decode(raw) if raw else None

            if cache_key:
                client.from_("user_card_seen_versions").delete().eq("user_id", user_id).eq("cache_key", cache_key).execute()
                client.from_("user_card_preferences").delete().eq("user_id", user_id).eq("cache_key", cache_key).execute()
        else:
            client.from_("user_card_seen_versions").delete().eq("user_id", user_id).eq("transcription_id", db_id).execute()
            client.from_("user_card_preferences").delete().eq("user_id", user_id).eq("transcription_id", db_id).execute()
    except Exception:
        pass  # Non-critical — tracking cleanup is best-effort

    # Delete the transcript itself
    client.from_("transcriptions").delete().eq("task_id", task_id).eq("user_id", user_id).execute()

    # Clean up Redis cache
    try:
        r = get_redis_client()
        r.delete(f"task:{task_id}", f"task:{task_id}:watchers")
    except Exception:
        pass

    return {"status": "success", "message": f"Deleted transcript {task_id}"}


@app.patch("/api/transcripts/{task_id}", tags=["monitoring"])
async def rename_transcription(task_id: str, body: dict, user=Depends(require_auth)):
    """Rename a transcript's title/source_name."""
    from fastapi import HTTPException
    from app.services.supabase_client import get_supabase_client
    from app.services.redis_service import get_redis_client

    user_id = user["sub"]
    new_title = (body.get("title") or "").strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    client = get_supabase_client()

    # Verify ownership
    check = client.from_("transcriptions").select("id").eq("task_id", task_id).eq("user_id", user_id).execute()
    if not check.data:
        raise HTTPException(status_code=404, detail="Transcript not found or access denied.")

    # Update in Supabase
    client.from_("transcriptions").update({
        "title": new_title,
        "source_name": new_title,
    }).eq("task_id", task_id).eq("user_id", user_id).execute()

    # Update Redis cache if it exists
    try:
        r = get_redis_client()
        key = f"task:{task_id}"
        if r.exists(key):
            r.hset(key, mapping={"source_name": new_title})
    except Exception:
        pass

    return {"status": "success", "title": new_title}


@app.get("/api/errors/rate", tags=["monitoring"])
async def error_rate(user=Depends(require_auth)):
    """Calculate error rate from today and last 7 days."""
    from app.services.stats_service import get_error_rate
    return get_error_rate()


@app.get("/api/recent-tasks", tags=["monitoring"])
async def recent_tasks(limit: int = 10, user=Depends(require_auth)):
    """Get the most recent tasks across all statuses."""
    from app.services.redis_service import iter_task_hashes

    tasks = []
    try:
        for task_id, fields in iter_task_hashes():
            task = {k: (v if v and v != "None" else None) for k, v in fields.items()}

            tasks.append({
                "task_id": task_id,
                "source_name": task.get("source_name"),
                "status": task.get("status"),
                "duration_seconds": float(task["duration_seconds"]) if task.get("duration_seconds") else None,
                "groq_tokens": int(task["groq_tokens"]) if task.get("groq_tokens") else 0,
                "ollama_tokens": int(task["ollama_tokens"]) if task.get("ollama_tokens") else 0,
                "worker": task.get("worker"),
                "created_at": float(task["created_at"]) if task.get("created_at") else None,
                "completed_at": float(task["completed_at"]) if task.get("completed_at") else None,
                "transcript": task.get("transcript"),
                "error": task.get("error"),
            })
    except Exception as e:
        logger.error(f"Failed to get recent tasks: {e}")

    # Sort by completed_at desc (nulls last), then by created_at desc
    tasks.sort(key=lambda t: (t["completed_at"] or t["created_at"] or 0), reverse=True)
    return tasks[:limit]


@app.get("/usage-stats", tags=["monitoring"])
async def usage_stats(user=Depends(require_auth)):
    """Calculate and return daily (UTC) and weekly usage statistics from Redis."""
    from app.services.stats_service import get_usage_stats
    return get_usage_stats()


# Static asset routes — must be BEFORE the SPA catch-all
# These serve built JS/CSS bundles and WASM files directly from the static dir
@app.get("/assets/{file_path:path}", include_in_schema=False)
async def serve_assets(file_path: str):
    """Serve Vite-built assets (JS, CSS)."""
    asset = Path("/app/static/assets") / file_path
    if asset.exists() and asset.is_file():
        return FileResponse(str(asset))
    return FileResponse("/app/static/index.html")

@app.get("/wasm-audio/{file_path:path}", include_in_schema=False)
async def serve_wasm(file_path: str):
    """Serve FFmpeg WASM files for client-side audio extraction."""
    wasm_file = Path("/app/static/wasm-audio") / file_path
    if wasm_file.exists() and wasm_file.is_file():
        media_type = None
        if file_path.endswith(".wasm"):
            media_type = "application/wasm"
        elif file_path.endswith(".js"):
            media_type = "application/javascript"
        return FileResponse(str(wasm_file), media_type=media_type)
    from fastapi import HTTPException
    raise HTTPException(status_code=404, detail="WASM file not found")

# React Router Catch-All (must be after all API and asset routes)
@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    """Serve the React SPA for any unhandled path.

    F-2: never serve the SPA shell for an unmatched /api/* GET. `/api` is
    backend-only — the React router has NO route under it (all SPA routes are
    bare paths like /signin, /admin/overview, /live) — so a GET that reaches
    this catch-all under /api/ is a nonexistent API endpoint and must return a
    JSON 404, not a 200 HTML page. Returning the shell let a browser-UA GET to
    e.g. /api/transcripts/abc read back 200 HTML instead of a proper 404.

    Other backend prefixes (/auth, /admin, /profile, /live, ...) deliberately
    fall through to the shell: each also names a real client-side route, so a
    hard refresh / deep link on them must boot the SPA.
    """
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return FileResponse("/app/static/index.html")

