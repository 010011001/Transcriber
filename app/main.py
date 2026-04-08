"""FastAPI application entry point."""
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.models import TaskStatus
from app.routes import transcribe, status as status_routes
from app.routes.auth import router as auth_router
from app.routes.generate import router as generate_router
from app.routes.profile import router as profile_router

# Configure logging
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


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

    yield

    # Shutdown
    logger.info("Shutting down Audio/Video Transcriber API")


# Create FastAPI application
app = FastAPI(
    title="Audio/Video Transcriber",
    description="API for transcribing audio from video URLs and file uploads using OpenAI Whisper",
    version="1.0.0",
    lifespan=lifespan,
)

# Configure CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:8000",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:8000",
        "*",  # Allow all origins in development
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = Path(__file__).parent.parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Include routers
app.include_router(auth_router, prefix="/auth")
app.include_router(profile_router, prefix="/profile")
app.include_router(transcribe.router)
app.include_router(transcribe.outputs_router)
app.include_router(status_routes.router)
app.include_router(generate_router)


@app.get("/", include_in_schema=False)
async def root():
    """Root endpoint serving the web UI."""
    return FileResponse("/app/static/index.html")


@app.get("/profile.html", include_in_schema=False)
async def serve_profile():
    """Profile page."""
    return FileResponse("/app/static/profile.html")


@app.get("/health", tags=["health"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
    }


@app.get("/dashboard-stats", tags=["monitoring"])
async def dashboard_stats():
    """Get current active tasks and last transcription stats."""
    import redis

    last_task = None
    last_duration = None
    last_groq_tokens = None
    last_ollama_tokens = None

    try:
        redis_client = redis.from_url(settings.REDIS_URL)
        active_tasks_info = []

        # Scan for all task keys (exclude Celery result keys with @ in them)
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key

            # Skip Celery internal keys (they have @ in the key name)
            if "@" in key_str:
                continue

            task_id = key_str.replace("task:", "")

            # Get task data as hash — skip keys that are not hashes
            task = {}
            try:
                raw_data = redis_client.hgetall(key)
                if raw_data:
                    for k, v in raw_data.items():
                        k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                        v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                        task[k_str] = None if v_str == "" or v_str == "None" else v_str
            except redis.ResponseError:
                # Key is not a hash (e.g., Celery result string key) — skip
                continue

            status_val = task.get("status")

            # Find most recent completed task
            if status_val == "completed":
                completed_at = task.get("completed_at")
                if completed_at:
                    if not last_task or completed_at > last_task.get("completed_at", ""):
                        last_task = task
                        last_duration = task.get("duration_seconds")
                        last_groq_tokens = task.get("groq_tokens")
                        last_ollama_tokens = task.get("ollama_tokens")

            # Find active tasks (only include tasks younger than 10 minutes)
            if status_val in ("pending", "processing"):
                created_at = task.get("created_at")
                age_seconds = 0
                has_created_at = False
                if created_at:
                    try:
                        age_seconds = time.time() - float(created_at)
                        has_created_at = True
                    except (ValueError, TypeError):
                        pass
                # Skip tasks older than 10 minutes OR with missing created_at (stale/orphaned)
                if not has_created_at or age_seconds > 600:
                    continue
                filename = str(task.get("source_name") or "Audio Upload")
                active_tasks_info.append({
                    "id": task_id,
                    "filename": filename,
                    "status": status_val,
                    "worker": task.get("worker")
                })

    except Exception as e:
        logger.error(f"Failed to get dashboard stats from Redis: {e}")
        active_tasks_info = []

    return {
        "last_transcription": {
            "source_name": last_task.get("source_name") if last_task else None,
            "worker": last_task.get("worker") if last_task else None,
            "status": "completed",
            "duration_seconds": last_duration,
            "groq_tokens": last_groq_tokens,
            "ollama_tokens": last_ollama_tokens,
        } if last_task else None,
        "active_tasks": active_tasks_info
    }


@app.get("/transcriber-dashboard", tags=["monitoring"])
async def transcriber_dashboard_page():
    """Serve the Transcriber Dashboard."""
    return FileResponse("/app/static/dashboard.html")

@app.get("/api/queue/status", tags=["monitoring"])
async def queue_status():
    """Get queue status by counting tasks in each status category."""
    import redis

    counts = {"pending": 0, "processing": 0, "completed": 0, "failed": 0}

    try:
        redis_client = redis.from_url(settings.REDIS_URL)
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue
            status = redis_client.hget(key, "status")
            if status:
                s = status.decode('utf-8') if isinstance(status, bytes) else status
                if s in counts:
                    counts[s] += 1
    except Exception as e:
        logger.error(f"Failed to get queue status: {e}")

    return counts


@app.get("/api/workers/health", tags=["monitoring"])
async def workers_health():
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
        import redis
        redis_client = redis.from_url(settings.REDIS_URL)

        # GST today start (midnight UTC+4)
        gst_offset = timedelta(hours=4)
        utc_now = datetime.now(timezone.utc)
        gst_now = utc_now + gst_offset
        gst_today_start = gst_now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_ts = gst_today_start.timestamp()

        # Track workers with active (processing) tasks
        workers_with_active_tasks = set()

        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            # Safely read hash data — skip keys that are not hashes
            task = {}
            try:
                raw_data = redis_client.hgetall(key)
                if raw_data:
                    for k, v in raw_data.items():
                        k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                        v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                        task[k_str] = v_str
            except redis.ResponseError:
                # Key is not a hash (e.g., Celery result string key) — skip
                continue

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
async def recent_transcriptions(limit: int = 10):
    """Get the most recent completed transcription tasks."""
    import redis

    tasks = []

    try:
        redis_client = redis.from_url(settings.REDIS_URL)
        all_tasks = []

        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            # Safely read hash — skip non-hash keys (e.g., Celery result string keys)
            task = {}
            try:
                raw_data = redis_client.hgetall(key)
                if raw_data:
                    for k, v in raw_data.items():
                        k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                        v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                        task[k_str] = v_str
            except redis.ResponseError:
                continue

            status_val = task.get("status")
            if status_val in ("completed", "failed"):
                completed_at = task.get("completed_at")
                created_at = task.get("created_at")
                try:
                    sort_ts = float(completed_at) if completed_at else (float(created_at) if created_at else 0)
                except (ValueError, TypeError):
                    sort_ts = 0
                all_tasks.append((sort_ts, task))

        # Sort by timestamp descending
        all_tasks.sort(key=lambda x: x[0], reverse=True)

        for _, task in all_tasks[:limit]:
            status_val = task.get("status")
            completed_at = task.get("completed_at")
            created_at = task.get("created_at")
            duration = task.get("duration_seconds")
            groq_tokens = task.get("groq_tokens")
            ollama_tokens = task.get("ollama_tokens")
            source_name = task.get("source_name") or "Audio Upload"
            worker = task.get("worker") or ""

            # Determine type
            output_folder = task.get("output_folder") or ""
            if output_folder:
                type_label = "File" if "/uploads/" not in output_folder else "URL"
            else:
                type_label = "--"

            # Format duration
            duration_str = "--"
            if duration:
                try:
                    secs = float(duration)
                    m = int(secs // 60)
                    s = int(secs % 60)
                    duration_str = f"{m}m {s}s" if m > 0 else f"{s}s"
                except (ValueError, TypeError):
                    duration_str = "--"

            tasks.append({
                "source_name": source_name,
                "type": type_label,
                "duration": duration_str,
                "groq_tokens": int(groq_tokens) if groq_tokens and groq_tokens != "None" else 0,
                "ollama_tokens": int(ollama_tokens) if ollama_tokens and ollama_tokens != "None" else 0,
                "worker": worker,
                "status": status_val,
                "time": completed_at,  # Return Unix timestamp for timeAgo()
            })

    except Exception as e:
        logger.error(f"Failed to get recent transcriptions: {e}")

    return {"tasks": tasks}


@app.get("/api/storage/usage", tags=["monitoring"])
async def storage_usage():
    """Get storage usage statistics for /app/outputs/ directory."""
    import shutil

    output_path = Path("/app/outputs")
    total_bytes = 0
    folder_count = 0
    oldest_folder = None
    newest_folder = None

    try:
        if output_path.exists():
            folders = sorted([d for d in output_path.iterdir() if d.is_dir()])
            folder_count = len(folders)

            for folder in folders:
                # Sum folder sizes
                folder_size = sum(f.stat().st_size for f in folder.rglob('*') if f.is_file())
                total_bytes += folder_size

                if oldest_folder is None:
                    oldest_folder = folder.name
                newest_folder = folder.name

    except Exception as e:
        logger.error(f"Failed to get storage usage: {e}")

    return {
        "total_bytes": total_bytes,
        "folder_count": folder_count,
        "oldest_folder": oldest_folder,
        "newest_folder": newest_folder,
    }


@app.get("/api/errors/rate", tags=["monitoring"])
async def error_rate():
    """Calculate error rate from today and last 7 days."""
    import redis

    gst_offset = timedelta(hours=4)
    utc_now = datetime.now(timezone.utc)
    gst_now = utc_now + gst_offset
    now_ts = gst_now.timestamp()

    # GST today start (midnight UTC+4)
    gst_today_start = gst_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_ts = gst_today_start.timestamp()
    week_start_ts = (gst_now - timedelta(days=7)).timestamp()

    today_total = 0
    today_failed = 0
    week_total = 0
    week_failed = 0

    try:
        redis_client = redis.from_url(settings.REDIS_URL)
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            status = redis_client.hget(key, "status")
            completed_at = redis_client.hget(key, "completed_at")
            if not status:
                continue

            s = status.decode('utf-8') if isinstance(status, bytes) else status
            completed_ts = None
            if completed_at:
                try:
                    completed_ts = float(completed_at.decode('utf-8') if isinstance(completed_at, bytes) else completed_at)
                except (ValueError, TypeError):
                    pass

            # Week stats
            if completed_ts and completed_ts >= week_start_ts:
                week_total += 1
                if s == "failed":
                    week_failed += 1

            # Today stats
            if completed_ts and completed_ts >= today_start_ts:
                today_total += 1
                if s == "failed":
                    today_failed += 1

    except Exception as e:
        logger.error(f"Failed to get error rate: {e}")

    def calc_rate(total, failed):
        if total == 0:
            return 0.0
        return round((total - failed) / total * 100, 1)

    return {
        "today": {"total": today_total, "failed": today_failed, "success_rate": calc_rate(today_total, today_failed)},
        "last_7_days": {"total": week_total, "failed": week_failed, "success_rate": calc_rate(week_total, week_failed)},
    }


@app.get("/api/recent-tasks", tags=["monitoring"])
async def recent_tasks(limit: int = 10):
    """Get the most recent tasks across all statuses."""
    import redis

    tasks = []
    try:
        redis_client = redis.from_url(settings.REDIS_URL)
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            task_data = redis_client.hgetall(key)
            if not task_data:
                continue

            task = {}
            for k, v in task_data.items():
                k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                task[k_str] = v_str if v_str and v_str != "None" else None

            # Use completed_at or created_at for sorting
            ts = task.get("completed_at") or task.get("created_at") or "0"
            try:
                ts = float(ts)
            except (ValueError, TypeError):
                ts = 0

            tasks.append({
                "task_id": key_str.replace("task:", ""),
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
async def usage_stats():
    """Calculate and return daily (GST) and weekly usage statistics from Redis."""
    import redis

    gst = timezone(timedelta(hours=4))
    gst_now = datetime.now(gst)
    today_start = gst_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    week_start = (gst_now - timedelta(days=7)).timestamp()

    daily = {"duration_seconds": 0.0, "groq_tokens": 0, "ollama_tokens": 0}
    week = {"duration_seconds": 0.0, "groq_tokens": 0, "ollama_tokens": 0}

    try:
        import redis
        r = redis.from_url(settings.REDIS_URL)
        for key in r.scan_iter("task:*"):
            key_str = key.decode("utf-8") if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            data = r.hgetall(key)
            status = data.get(b"status", b"").decode() if isinstance(data.get(b"status"), bytes) else data.get("status", "")
            if status != "completed":
                continue
            completed_at = data.get(b"completed_at", b"").decode() if isinstance(data.get(b"completed_at"), bytes) else data.get("completed_at", "")
            if not completed_at:
                continue
            try:
                ts = float(completed_at)
                duration = float(data.get(b"duration_seconds", b"0") or 0)
                groq = int(data.get(b"groq_tokens", b"0") or 0)
                ollama = int(data.get(b"ollama_tokens", b"0") or 0)

                if ts >= week_start:
                    week["duration_seconds"] += duration
                    week["groq_tokens"] += groq
                    week["ollama_tokens"] += ollama

                if ts >= today_start:
                    daily["duration_seconds"] += duration
                    daily["groq_tokens"] += groq
                    daily["ollama_tokens"] += ollama
            except (ValueError, TypeError):
                continue
    except Exception as e:
        logger.error(f"Failed to get usage stats from Redis: {e}")

    return {"daily": daily, "week": week}


# Serve standalone HTML pages (must be after all API routes)
@app.get("/login.html", tags=["root"])
async def login_page():
    return FileResponse("/app/static/login.html")


@app.get("/register.html", tags=["root"])
async def register_page():
    return FileResponse("/app/static/register.html")


@app.get("/dashboard.html", tags=["root"])
async def dashboard_page():
    return FileResponse("/app/static/dashboard.html")
