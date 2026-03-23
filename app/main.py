"""FastAPI application entry point."""
import logging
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
from app.routes.status import set_tasks_dict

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

    # Ensure upload directory exists
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # Set up tasks reference for status routes
    set_tasks_dict(transcribe.tasks)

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
app.include_router(transcribe.router)
app.include_router(transcribe.outputs_router)
app.include_router(status_routes.router)


@app.get("/", tags=["root"])
async def root():
    """Root endpoint redirecting to the web UI."""
    return RedirectResponse(url="/static/index.html")


@app.get("/health", tags=["health"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
    }


@app.get("/dashboard-stats", tags=["monitoring"])
async def dashboard_stats():
    """Get current active tasks and last transcription stats."""    # Get last transcription stats
    last_task = None
    last_duration = None
    last_tokens = None

    from app.routes.status import get_tasks_dict
    tasks = get_tasks_dict()
    
    active_tasks_info = []
    
    if tasks:
        # Find most recent completed task
        completed_tasks = [t for t in tasks.values() if t.get("status") in ("completed", TaskStatus.COMPLETED)]
        if completed_tasks:
            # Sort by completed_at timestamp
            completed_tasks.sort(key=lambda x: x.get("completed_at") or 0, reverse=True)
            last_task = completed_tasks[0]
            last_duration = last_task.get("duration_seconds")
            last_tokens = last_task.get("tokens_used")

        # Find active tasks
        for task_id, t in tasks.items():
            status_val = t.get("status")
            if status_val in ("pending", "processing", TaskStatus.PENDING, TaskStatus.PROCESSING):
                filename = str(t.get("url", "Audio Upload"))
                if filename and not filename.startswith("http"):
                    from pathlib import Path
                    filename = Path(filename).name
                
                active_tasks_info.append({
                    "id": task_id,
                    "filename": filename,
                    "status": status_val if isinstance(status_val, str) else status_val.value
                })

    return {
        "last_transcription": {
            "duration_seconds": last_duration,
            "tokens_used": last_tokens,
        } if last_task else None,
        "active_tasks": active_tasks_info
    }


@app.get("/transcriber-dashboard", tags=["monitoring"])
async def transcriber_dashboard_page():
    """Serve the Transcriber Dashboard."""
    return FileResponse("/app/static/dashboard.html")

@app.get("/usage-stats", tags=["monitoring"])
async def usage_stats():
    """Calculate and return daily (GST) and weekly usage statistics."""
    daily_duration = 0.0
    daily_tokens = 0
    week_duration = 0.0
    week_tokens = 0

    log_file = Path("transcription_logs.txt")
    if log_file.exists():
        try:
            # Determine "today" in GST (Gulf Standard Time, UTC+4)
            utc_now = datetime.now(timezone.utc)
            gst_offset = timedelta(hours=4)
            gst_now = utc_now + gst_offset
            
            # Start and end of today in GST
            gst_today_start = gst_now.replace(hour=0, minute=0, second=0, microsecond=0)
            gst_today_end = gst_today_start + timedelta(days=1, microseconds=-1)

            with open(log_file, "r") as f:
                for line in f:
                    try:
                        time_str = line.split("]")[0].strip("[")
                        # The container writes naive UTC datetime by default
                        log_time_naive = datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S")
                        log_time_utc = log_time_naive.replace(tzinfo=timezone.utc)
                        log_time_gst = log_time_utc + gst_offset

                        # Weekly check (last 7 days rolling)
                        if gst_now - log_time_gst <= timedelta(days=7):
                            parts = line.split("|")
                            dur_val = 0.0
                            tok_val = 0
                            for p in parts:
                                p = p.strip()
                                if p.startswith("Duration:"):
                                    dur_str = p.split("Duration:")[1].replace("s", "").strip()
                                    dur_val = float(dur_str)
                                elif p.startswith("Tokens:"):
                                    tok_str = p.split("Tokens:")[1].strip()
                                    tok_val = int(tok_str)
                            
                            week_duration += dur_val
                            week_tokens += tok_val

                            # Daily check (Strictly 12:00am to 11:59pm GST today)
                            if gst_today_start <= log_time_gst <= gst_today_end:
                                daily_duration += dur_val
                                daily_tokens += tok_val

                    except Exception:
                        continue
        except Exception as e:
            logger.error(f"Failed to read transcription logs: {e}")

    return {
        "daily": {
            "duration_seconds": round(daily_duration, 2),
            "tokens_used": daily_tokens
        },
        "week": {
            "duration_seconds": round(week_duration, 2),
            "tokens_used": week_tokens
        }
    }
