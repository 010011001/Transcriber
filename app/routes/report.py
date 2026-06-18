"""Bug-report submission routes (multipart so an optional screenshot can ride along)."""
import json
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Form, UploadFile, File

from app.middleware.auth import require_auth
from app.config import settings
from app.services.rate_limit_service import check_rate_limit
from app.services.supabase_client import get_supabase_client
from hermes.storage import save_screenshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/report", tags=["report"])

_CATEGORIES = {"transcription", "billing", "live", "ui", "other"}
_MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024  # 5 MB


def enqueue_analysis(report_id: str) -> None:
    """Enqueue Hermes analysis on the isolated `hermes` queue (lazy import avoids
    importing Celery/task graph at module load)."""
    from app.worker.tasks import analyze_bug_report
    analyze_bug_report.apply_async(args=[report_id], queue="hermes")


@router.post("/bug", status_code=202)
async def submit_bug_report(
    category: str = Form(...),
    what_doing: str = Form(..., min_length=1, max_length=4000),
    what_wrong: str = Form(..., min_length=1, max_length=4000),
    what_expected: Optional[str] = Form(None, max_length=4000),
    page_url: Optional[str] = Form(None, max_length=2000),
    user_agent: Optional[str] = Form(None, max_length=1000),
    client_errors: Optional[str] = Form(None),   # JSON-encoded array string
    screenshot: Optional[UploadFile] = File(None),
    user=Depends(require_auth),
):
    user_id = user["sub"]
    if category not in _CATEGORIES:
        raise HTTPException(status_code=422, detail="Invalid category")
    if not check_rate_limit(user_id, "bug_report", settings.BUG_REPORT_RATE_PER_HOUR):
        raise HTTPException(status_code=429, detail="Too many reports. Please try again later.")

    try:
        errors = json.loads(client_errors) if client_errors else []
    except (ValueError, TypeError):
        errors = []
    errors = [str(e)[:1000] for e in errors][:20]

    # Validate the screenshot (image-only, size-capped) BEFORE persisting anything.
    screenshot_bytes = None
    if screenshot is not None and screenshot.filename:
        if not (screenshot.content_type or "").startswith("image/"):
            raise HTTPException(status_code=422, detail="Screenshot must be an image")
        screenshot_bytes = await screenshot.read()
        if len(screenshot_bytes) > _MAX_SCREENSHOT_BYTES:
            raise HTTPException(status_code=413, detail="Screenshot too large (max 5 MB)")

    row = {
        "user_id": user_id,
        "user_email": user.get("email"),
        "category": category,
        "what_doing": what_doing,
        "what_wrong": what_wrong,
        "what_expected": what_expected,
        "page_url": page_url,
        "user_agent": user_agent,
        "client_errors": errors,
        "status": "queued",
    }
    try:
        res = get_supabase_client().table("bug_reports").insert(row).execute()
        report_id = res.data[0]["id"]
    except Exception as e:
        logger.error(f"Failed to insert bug report for {user_id}: {e}")
        raise HTTPException(status_code=503, detail="Could not file report")

    # Save the screenshot to local disk (hermes/screenshots/<report_id>.png), NOT R2.
    if screenshot_bytes is not None:
        try:
            filename = save_screenshot(f"{report_id}.png", screenshot_bytes)
            get_supabase_client().table("bug_reports").update(
                {"screenshot_path": filename}).eq("id", report_id).execute()
        except Exception as e:
            logger.warning(f"Failed to save screenshot for {report_id}: {e}")

    enqueue_analysis(report_id)
    return {"report_id": report_id}


@router.get("/mine")
async def my_reports(user=Depends(require_auth)):
    user_id = user["sub"]
    try:
        res = (get_supabase_client().table("bug_reports")
               .select("id, category, what_wrong, status, severity, created_at")
               .eq("user_id", user_id).order("created_at", desc=True).limit(20).execute())
        return {"reports": res.data or []}
    except Exception as e:
        logger.warning(f"Failed to list reports for {user_id}: {e}")
        return {"reports": []}
