"""Public API v1 — for Basic and Pro users via API key."""
import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form, BackgroundTasks
from pydantic import BaseModel
from urllib.parse import unquote
from datetime import datetime, timezone

from app.config import settings
from app.middleware.auth import require_api_key, require_auth, enforce_browser_origin
from app.services.access_control import require_service, Service
from app.services.transcription_service import (
    transcribe_url as service_transcribe_url,
    transcribe_file as service_transcribe_file,
)
from app.services.redis_service import get_task
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["api-v1"])


def _clean_transcript(raw: str) -> str:
    """Strip timestamps from stored transcript and return plain text.
    
    Transcripts are stored as JSON: [{"start":0,"end":2,"text":"Hello"}, ...]
    This extracts just the text portions and joins them with spaces.
    Falls back to returning the raw string if it's not valid JSON.
    """
    if not raw:
        return ""
    import json
    try:
        segments = json.loads(raw)
        if isinstance(segments, list):
            return " ".join(seg["text"].strip() for seg in segments if seg.get("text"))
    except (json.JSONDecodeError, TypeError, KeyError):
        pass
    return raw


# ── Request / Response Models ─────────────────────────────────

class TranscribeUrlRequest(BaseModel):
    url: str
    source_name: Optional[str] = None


class TranscribeResponse(BaseModel):
    """Returned after a successful transcription."""
    transcript: Optional[str] = None
    source_name: Optional[str] = None
    duration_seconds: Optional[float] = None
    task_id: Optional[str] = None
    status: Optional[str] = None
    estimated_seconds: Optional[int] = None


class HistoryDetailResponse(BaseModel):
    """Full transcript for a specific history entry."""
    source_name: str
    transcript: str
    source_type: Optional[str] = None
    source_url: Optional[str] = None
    created_at: Optional[str] = None
    duration_seconds: Optional[float] = None


# ── 1. Transcribe URL ─────────────────────────────────────────

@router.post("/transcribe/url", response_model=TranscribeResponse)
async def api_transcribe_url(
    body: TranscribeUrlRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user=Depends(require_api_key),
):
    """
    Submit a YouTube or video URL for transcription.

    Queues the job and returns a task_id plus estimated_seconds. Poll
    GET /status/{task_id} until status is "completed" to retrieve the transcript.
    """
    # Feature flag: URL transcription can be temporarily disabled (file uploads unaffected).
    if not settings.URL_TRANSCRIPTION_ENABLED:
        raise HTTPException(status_code=503, detail=settings.URL_TRANSCRIPTION_DISABLED_MESSAGE)

    from urllib.parse import urlparse
    parsed = urlparse(body.url)
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid URL format")

    # SSRF guard — MUST run before yt_dlp.extract_info below, which fetches the
    # URL from inside the container (and unlike the download stage is NOT routed
    # through YTDLP_PROXY). Without this the route let any caller make the server
    # issue arbitrary GETs to internal addresses — the cloud metadata endpoint,
    # sibling containers, localhost. The browser route has always had this guard
    # (routes/transcribe.py::_validate_url_format); this one was missed, and API
    # access is granted to any active free trial, so it was reachable by signup.
    from app.services.url_security import validate_public_url, UnsafeURLError
    try:
        validate_public_url(body.url)
    except UnsafeURLError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Always queue through the transcription service, which handles the global
    # cache internally (a previously-transcribed URL is replayed as a normal
    # background task via simulate_processing_delay). The caller always receives
    # the same processing + task_id shape and polls /status/{task_id} — there is
    # no separate "served from cache" response path here.
    duration_seconds = None
    source_name = body.source_name or None

    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(body.url, download=False)
            duration_seconds = info.get("duration")
            if not source_name:
                source_name = info.get("title") or None
    except Exception:
        pass  # metadata fetch failed — queue anyway, estimated_seconds will be None

    # Calculate estimated processing time (Groq Whisper ≈ 10x realtime)
    estimated_seconds = None
    if duration_seconds:
        estimated_seconds = max(15, int(duration_seconds * 0.1))

    user_id = user["sub"]
    from app.services.user_service import get_user_profile
    from app.services.transcription_service import check_concurrent_limit

    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")
    try:
        check_concurrent_limit(user_id, tier)
    except ValueError as e:
        raise HTTPException(status_code=429, detail=str(e))

    try:
        result = service_transcribe_url(
            video_url=body.url,
            source_name=source_name,
            client_ip=request.client.host if request.client else "api",
            user_id=user["sub"],
            via_api=True,
            background_tasks=background_tasks,
        )
        task_id = result["task_id"]
    except ValueError as e:
        raise HTTPException(status_code=402, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return TranscribeResponse(
        status="processing",
        task_id=task_id,
        source_name=source_name,
        duration_seconds=float(duration_seconds) if duration_seconds else None,
        estimated_seconds=estimated_seconds,
    )


# ── 2. Transcribe File ────────────────────────────────────────

@router.post("/transcribe/file", response_model=TranscribeResponse)
async def api_transcribe_file(
    request: Request,
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
    user=Depends(require_api_key),
):
    """
    Upload an audio or video file for transcription.
    Waits for the transcription to complete and returns the transcript.
    Timeout: 10 minutes.
    """
    import asyncio

    try:
        result = service_transcribe_file(
            upload_file=file,
            source_name=source_name,
            client_ip=request.client.host if request.client else "api",
            user_id=user["sub"],
            via_api=True,
        )
        task_id = result["task_id"]
    except ValueError as e:
        raise HTTPException(status_code=402, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Poll until completed or failed (max 10 minutes)
    for _ in range(120):  # 120 × 5s = 600s
        await asyncio.sleep(5)
        task = get_task(task_id)
        if not task:
            continue
        status = task.get("status", "pending")
        if status == "completed":
            dur = task.get("duration_seconds")
            return TranscribeResponse(
                transcript=_clean_transcript(task.get("transcript", "")),
                source_name=task.get("source_name") or None,
                duration_seconds=float(dur) if dur is not None else None,
            )
        if status == "failed":
            raise HTTPException(
                status_code=500,
                detail=task.get("error", "Transcription failed"),
            )

    raise HTTPException(status_code=504, detail="Transcription timed out after 10 minutes")


# ── 3. Get Task Status ─────────────────────────────────────────────────────

@router.get("/status/{task_id}")
async def api_get_status(
    task_id: str,
    user=Depends(require_api_key),
):
    """
    Poll the status of a transcription task submitted via the API.
    Returns status, and transcript/source_name/duration when completed.
    """
    from app.routes.status import _get_task_from_supabase

    task = get_task(task_id)
    if task is None:
        task = _get_task_from_supabase(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    # IDOR guard: owner or in-flight dedup watcher only; deny is a 404 so the
    # endpoint cannot be used to probe which task_ids exist.
    from app.services.status_auth import authorize_task_read
    role = authorize_task_read(task, task_id, user.get("sub"))
    if role is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    status = task.get("status", "pending")
    if status == "completed":
        dur = task.get("duration_seconds")
        return {
            "task_id": task_id,
            "status": "completed",
            "transcript": _clean_transcript(task.get("transcript", "")),
            "source_name": task.get("source_name") or None,
            "duration_seconds": float(dur) if dur is not None else None,
        }
    if status == "failed":
        return {
            "task_id": task_id,
            "status": "failed",
            # Watchers get a generic message — the raw error is owner-only.
            "error": "Transcription failed" if role == "watcher" else task.get("error", "Transcription failed"),
        }
    return {
        "task_id": task_id,
        "status": status,
    }


# ── 4. Transcript History (titles only) ───────────────────────

@router.get("/transcribe/history")
async def api_transcribe_history(
    user=Depends(require_api_key),
    limit: int = 50,
):
    """
    Get transcription history — titles and dates only.
    Returns the last N transcriptions ordered by newest first.
    """
    if limit > 100:
        limit = 100

    client = get_supabase_client()
    result = client.table("transcriptions").select(
        "source_name, created_at"
    ).eq("user_id", user["sub"]).order(
        "created_at", desc=True
    ).limit(limit).execute()

    items = []
    for row in (result.data or []):
        name = row.get("source_name")
        if name:
            items.append({
                "source_name": name,
                "created_at": str(row.get("created_at", "")),
            })

    return {
        "titles": items,
        "count": len(items),
    }


# ── 4. Get transcript by title ────────────────────────────────

@router.get("/transcribe/history/{title:path}", response_model=HistoryDetailResponse)
async def api_transcribe_history_detail(
    title: str,
    user=Depends(require_api_key),
):
    """
    Get the full transcript for a specific title from history.
    The title should match the source_name exactly (URL-encoded if needed).
    If multiple transcripts share the same title, the most recent is returned.
    """
    decoded_title = unquote(title)

    client = get_supabase_client()
    result = client.table("transcriptions").select(
        "source_name, transcript, source_type, source_url, "
        "created_at, duration_seconds"
    ).eq("user_id", user["sub"]).eq(
        "source_name", decoded_title
    ).order(
        "created_at", desc=True
    ).limit(1).execute()

    if not result.data:
        raise HTTPException(
            status_code=404,
            detail=f"No transcript found with title: {decoded_title}",
        )

    row = result.data[0]
    return HistoryDetailResponse(
        source_name=row["source_name"],
        transcript=_clean_transcript(row.get("transcript", "")),
        source_type=row.get("source_type"),
        source_url=row.get("source_url"),
        created_at=str(row.get("created_at", "")),
        duration_seconds=float(row["duration_seconds"]) if row.get("duration_seconds") else None,
    )


# ── 5. Voice AI (turn-based conversational agent) ─────────────
#
# REST lifecycle over the SAME engine as the browser /ws/voice-agent flow:
# same persona (the account's 'voice' profile), same reply generation, same
# billing rate (VOICE_AGENT_CREDITS_PER_BLOCK per started
# VOICE_AGENT_BLOCK_MINUTES block of elapsed time), same
# transcript persistence (source_type='voice_ai'), same empty-session guard.
# Turn-based request/response — NOT real-time streaming (see docs).


def _require_voice_ai_access(user: dict) -> dict:
    """Voice AI is a Pro-tier, API-first product (Service.VOICE_AGENT). This
    gate sits on top of the API-key gate — Creator holds API access but NOT
    the Voice AI API (2026-07-16 tier matrix), so this must stay separate."""
    from app.services.user_service import get_user_profile
    from app.services.access_control import can_access, Service

    try:
        profile = get_user_profile(user["sub"])
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.VOICE_AGENT):
        raise HTTPException(status_code=403, detail={
            "error": "voice_ai_access_denied",
            "message": "Voice/Chat AI Assistant is available on the Pro plan or during your free trial.",
            "upgrade_url": "/pricing",
        })
    return profile


@router.post("/voice-ai/sessions")
async def api_voice_ai_start(user=Depends(require_api_key)):
    """Start a Voice AI conversation session.

    Uses the account's configured 'voice' assistant profile (same persona as
    the browser Voice AI). Returns a session_id for subsequent /turn and /end
    calls. Sessions idle for longer than idle_timeout_seconds are auto-ended
    (billed and saved) as if /end had been called at the last activity.
    """
    from app.services import voice_api_service
    from app.services.user_service import get_paid_credits
    from app.config import settings

    if not settings.ASSISTANT_VOICE_ENABLED:
        raise HTTPException(410,detail={'code':'voice_retired','message':'Use the text Chat Assistant API at /api/v1/chat/sessions.'},
                            headers={'Link':'</api/v1/chat/sessions>; rel="successor-version"',
                                     'Deprecation':'@'+str(int(datetime(2026,11,15,tzinfo=timezone.utc).timestamp()))})
    profile = _require_voice_ai_access(user)
    # Voice AI drains trial → sub → addon (never the daily file/URL pool).
    if get_paid_credits(user["sub"]) < settings.VOICE_AGENT_CREDITS_PER_BLOCK:
        raise HTTPException(status_code=402, detail="No credits available.")

    return await voice_api_service.start_session(user["sub"], profile)


@router.post("/voice-ai/sessions/{session_id}/turn")
async def api_voice_ai_turn(
    session_id: str,
    audio: Optional[UploadFile] = File(None),
    text: Optional[str] = Form(None),
    synthesize_audio: bool = Form(True),
    user=Depends(require_api_key),
):
    """One conversation turn: send the user's speech (audio file) or text,
    receive the agent's reply as text plus base64 WAV audio (unless
    synthesize_audio=false). Synchronous — expect several seconds per turn
    (STT -> LLM -> TTS)."""
    from app.services import voice_api_service
    from app.services.voice_api_service import VoiceApiError

    _require_voice_ai_access(user)

    audio_bytes = None
    filename = ""
    if audio is not None:
        audio_bytes = await audio.read()
        filename = audio.filename or ""
    if not audio_bytes and not (text or "").strip():
        raise HTTPException(status_code=400, detail="Provide 'audio' (file) or 'text'.")

    try:
        return await voice_api_service.run_turn(
            session_id=session_id,
            user_id=user["sub"],
            text=text,
            audio_bytes=audio_bytes,
            audio_filename=filename,
            synthesize_audio=synthesize_audio,
        )
    except VoiceApiError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


@router.post("/voice-ai/sessions/{session_id}/end")
async def api_voice_ai_end(session_id: str, user=Depends(require_api_key)):
    """End a Voice AI session: bills elapsed time (1 credit per
    VOICE_AGENT_BLOCK_MINUTES blocks, rounded up) and saves the conversation
    to your Transcripts as a 'voice_ai' transcript. A session with zero user
    turns is discarded free of charge."""
    import asyncio
    from app.services import voice_api_service
    from app.services.voice_api_service import VoiceApiError

    try:
        return await asyncio.get_event_loop().run_in_executor(
            None, voice_api_service.end_session, session_id, user["sub"]
        )
    except VoiceApiError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


# ── 6. Webhook Settings ───────────────────────────────────────
class ChatStartRequest(BaseModel):
    profile_id: Optional[str] = None


class ChatTurnRequest(BaseModel):
    message: str


@router.post('/chat/sessions')
async def api_chat_start(body:ChatStartRequest,user=Depends(require_api_key)):
    from app.routes.inapp_chat import _fail
    from app.services.inapp_chat_service import start_session,ChatError
    from app.services.private_chat_usage import ChatUsageError
    from app.services.voice_api_service import _get_active_voice_profile_id
    _require_voice_ai_access(user)
    try:
        return await start_session(user['sub'],body.profile_id or _get_active_voice_profile_id(user['sub']))
    except (ChatError,ChatUsageError) as exc: raise _fail(exc)


@router.post('/chat/sessions/{session_id}/turn')
async def api_chat_turn(session_id:str,body:ChatTurnRequest,user=Depends(require_api_key)):
    from app.routes.inapp_chat import _fail
    from app.services.inapp_chat_service import run_turn,ChatError
    from app.services.private_chat_usage import ChatUsageError
    profile=_require_voice_ai_access(user)
    try: return await run_turn(user['sub'],session_id,body.message,owner_profile=profile)
    except (ChatError,ChatUsageError) as exc: raise _fail(exc)


@router.post('/chat/sessions/{session_id}/end')
def api_chat_end(session_id:str,user=Depends(require_api_key)):
    from app.services.inapp_chat_service import end_session
    return end_session(session_id,user['sub'])


@router.get("/settings/webhook")
def get_webhook_settings(user=Depends(require_service(Service.API_ACCESS))):
    """Get current webhook configuration for the authenticated user.

    Gated on API_ACCESS like every other developer feature. These two routes
    used to take bare require_auth, so a free account could read and write a
    webhook config that the Integration page told them was locked — and
    webhook_service.deliver_webhook then honoured it forever (verified on prod
    2026-08-01: a lapsed subscriber, and a never-paid account, both still had
    deliveries fire). The gate belongs on BOTH the config and the delivery.
    """
    from app.services.supabase_client import get_supabase_client
    user_id = user["sub"]
    client = get_supabase_client()

    result = client.table("user_webhooks").select(
        "webhook_url, webhook_transcript_enabled, webhook_live_enabled, "
        "webhook_voice_chat_enabled"
    ).eq("user_id", user_id).limit(1).execute()

    if not result.data:
        raise HTTPException(status_code=404, detail="Profile not found")

    data = result.data[0]
    return {
        "webhook_url": data.get("webhook_url") or "",
        "webhook_transcript_enabled": data.get("webhook_transcript_enabled", False),
        "webhook_live_enabled": data.get("webhook_live_enabled", False),
        "webhook_voice_chat_enabled": data.get("webhook_voice_chat_enabled", False),
    }


@router.post("/settings/webhook", dependencies=[Depends(enforce_browser_origin)])
def update_webhook_settings(
    body: dict,
    user=Depends(require_service(Service.API_ACCESS)),
):
    """
    Update webhook configuration.

    Body fields (all optional):
        webhook_url: str — must be https:// URL or empty string to clear
        webhook_transcript_enabled: bool
        webhook_live_enabled: bool
        webhook_voice_chat_enabled: bool — Voice/Chat AI conversations
    """
    from app.services.supabase_client import get_supabase_client
    user_id = user["sub"]
    client = get_supabase_client()

    update_data = {}

    if "webhook_url" in body:
        url = body["webhook_url"].strip()
        if url and not url.startswith("https://"):
            raise HTTPException(
                status_code=400,
                detail="webhook_url must start with https://"
            )
        update_data["webhook_url"] = url or None

    if "webhook_transcript_enabled" in body:
        update_data["webhook_transcript_enabled"] = bool(body["webhook_transcript_enabled"])

    if "webhook_live_enabled" in body:
        update_data["webhook_live_enabled"] = bool(body["webhook_live_enabled"])

    if "webhook_voice_chat_enabled" in body:
        update_data["webhook_voice_chat_enabled"] = bool(body["webhook_voice_chat_enabled"])

    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields provided")

    # Fetch existing to ensure we have all fields for upsert
    existing = client.table("user_webhooks").select("*").eq("user_id", user_id).limit(1).execute()
    current = existing.data[0] if existing.data else {}

    webhook_url = update_data.get("webhook_url", current.get("webhook_url"))
    transcript_enabled = update_data.get("webhook_transcript_enabled", current.get("webhook_transcript_enabled", False))
    live_enabled = update_data.get("webhook_live_enabled", current.get("webhook_live_enabled", False))

    client.table("user_webhooks").upsert({
        "user_id": user_id,
        "webhook_url": webhook_url,
        "webhook_transcript_enabled": transcript_enabled,
        "webhook_live_enabled": live_enabled,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="user_id").execute()

    return {"status": "updated", **update_data}
